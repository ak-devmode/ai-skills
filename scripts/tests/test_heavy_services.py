"""heavy.py's containers: each run gets its own Postgres and RabbitMQ, and none outlives it.

Approach: real Docker, through _heavy.py's fake second machine. On a Linux machine with systemd and
password-less sudo the same tests run under the real limit, and Limits forces it to act.
"""

import os
import signal
import subprocess
import sys
import unittest

from _heavy import Case, heavy

PG = "16-alpine"


def works(*cmd):
    """True when this command answers within ten seconds."""
    try:
        return subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


DOCKER = works("docker", "info")
SYSTEMD = sys.platform == "linux" and works("sudo", "-n", "systemctl", "show", "--property=Version")       # asks the running manager
# Logs in to a broker as a client would: header, "Start", our "StartOk", and "Tune" only if the password is right.
BROKER = """import re,socket,struct,sys
user,pw,host,port=re.match(r'amqp://(.*?):(.*?)@(.*?):(\\d+)/',sys.argv[1]).groups()
s=socket.create_connection((host,int(port)),10); f=s.makefile('rb'); s.sendall(b'AMQP\\0\\0\\x09\\x01')
def frame():
    kind,ch,n=struct.unpack('>BHI',f.read(7)); body=f.read(n); f.read(1); return struct.unpack('>HH',body[:4])
assert frame()==(10,10)
r=b'\\0'+user.encode()+b'\\0'+pw.encode()
b=struct.pack('>HHI',10,11,0)+b'\\x05PLAIN'+struct.pack('>I',len(r))+r+b'\\x05en_US'
s.sendall(struct.pack('>BHI',1,0,len(b))+b+b'\\xce')
assert frame()==(10,30)
print('broker ok')
"""


class WithDocker(Case):
    isolation, memory, total = "systemd" if SYSTEMD else "none", 1500, 3000

    def left(self, jid=None):
        """Containers of this test's jobs that still exist."""
        os.environ["HEAVY_STATE"] = self.box + "/state"
        self.addCleanup(os.environ.pop, "HEAVY_STATE", None)
        return heavy.containers(f"heavy.root={heavy.label_root()}", *([f"heavy.job={jid}"] if jid else []))

    def clean(self):
        for cid in self.left():
            subprocess.run(["docker", "rm", "-fv", cid], capture_output=True)
        if SYSTEMD:
            subprocess.run(["sudo", "-n", "systemctl", "stop", heavy.family() + ".slice"], capture_output=True)
        super().clean()


@unittest.skipUnless(DOCKER, "needs Docker")
class Services(WithDocker):
    def test_own_servers_for_two_runs_at_once_and_gone_after_pass_and_fail(self):
        self.put("broker.py", BROKER)
        # A container on the Mac reaches the Mac itself under another name.
        net, dsn = ("", "$(echo $R_DSN | sed s/127.0.0.1/host.docker.internal/)") if sys.platform == "darwin" else ("--network host", "$R_DSN")
        cmd = ('set -e; test "$R_DSN" = "$TEST_PG_DSN"; echo "$TEST_RABBITMQ_URL $R_DSN"; '
               f'docker run --rm {net} postgres:{PG} psql "{dsn}" -Atc "select 40+2"; python3 broker.py "$TEST_RABBITMQ_URL"; exit ')
        ps = [self.start("--db", PG, "--mq", "--", cmd + str(n)) for n in (0, 3)]
        got = [p.communicate(timeout=200) for p in ps]
        self.assertEqual([p.returncode for p in ps], [0, 3], got)
        for out, _ in got:
            self.assertEqual(out.splitlines()[1:], ["42", "broker ok"])
        urls = [g[0].split()[:2] for g in got]
        self.assertEqual(len({u for pair in urls for u in pair}), 4, urls)
        self.assertTrue(urls[0][0].startswith("amqp://guest:guest@127.0.0.1:") and urls[0][1].startswith("postgres://postgres:postgres@127.0.0.1:"))
        self.assertEqual(self.left(), [])

    def test_containers_the_job_starts_itself_are_its_own_and_go_with_it(self):
        api = ("import http.client,json,os,socket\n"
               "c=http.client.HTTPConnection('d'); c.sock=socket.socket(socket.AF_UNIX); c.sock.connect(os.environ['DOCKER_HOST'][7:])\n"
               "c.putrequest('POST','/containers/create'); c.putheader('Transfer-Encoding','chunked'); c.putheader('Content-Type','application/json'); c.endheaders()\n"
               f"b=json.dumps({{'Image':'postgres:{PG}','Cmd':['sleep','600'],'Labels':{{'mine':'1'}}}}).encode()\n"
               "c.send(b'%x\\r\\n'%len(b)+b+b'\\r\\n0\\r\\n\\r\\n'); print(json.load(c.getresponse())['Id'])\n")
        self.put("api.py", api)                                        # as testcontainers does: no docker command involved
        code, out, err = self.run_("--", f"python3 api.py; docker run -d postgres:{PG} sleep 600; echo hi | docker run -i --rm postgres:{PG} cat; "
                                   "docker ps -aq --no-trunc --filter label=heavy.job=$HEAVY_JOB; sleep 1")
        lines = out.split()
        self.assertEqual((code, lines[2]), (0, "hi"), out + err)
        self.assertEqual(sorted(lines[:2]), sorted(lines[3:]))
        self.assertEqual(self.left(), [])

    def test_killed_with_a_database(self):
        p = self.start("--db", PG, "--", "sleep 600")
        jid = self.running(0)["id"]
        self.assertEqual(len(self.left(jid)), 1)
        self.assertIn("stopped: cancelled", self.run_("cancel", jid)[1])
        p.communicate()
        self.assertEqual((p.returncode, self.left()), (75, []))

    def test_docker_still_works_when_the_supervisor_dies(self):
        p = self.start("--", self.WAIT + f"docker run --rm postgres:{PG} echo alive; docker run -d postgres:{PG} sleep 600 >/dev/null; "
                       "docker ps -q --filter label=heavy.job=$HEAVY_JOB | wc -l")
        self.kill_supervisor(self.running(0)["id"])
        self.go()
        out, err = p.communicate(timeout=60)
        self.assertEqual((p.returncode, out.split()), (0, ["alive", "1"]), err)
        self.assertEqual(self.left(), [])

    def test_killed_supervisor_with_a_database(self):
        p = self.start("--db", PG, "--", "sleep 600")
        jid = self.running(0)["id"]
        self.kill_supervisor(jid)
        self.assertIn("stopped: cancelled", self.run_("cancel", jid)[1])
        p.communicate()
        self.assertEqual((p.returncode, self.left()), (75, []))

    def test_one_that_appears_after_the_clean_up_goes_before_the_next_job(self):
        self.run_("--", "true")
        done = self.state(0, "done")
        os.environ["HEAVY_STATE"] = self.box + "/state"
        subprocess.run(["docker", "run", "-d", "--label", f"heavy.root={heavy.label_root()}", "--label", f"heavy.job={done['id']}", f"postgres:{PG}", "sleep", "600"],
                       check=True, capture_output=True)
        self.assertEqual(len(self.left()), 1)
        self.assertEqual(self.run_("--", "docker ps -q --filter label=heavy.job=" + done["id"])[:2], (0, ""))

    def test_a_server_that_does_not_start_is_a_queue_failure(self):
        code, _, err = self.run_("--db", "no-such-version", "--", "touch " + self.t + "/ran")
        self.assertEqual((code, os.path.exists(self.t + "/ran"), self.left()), (75, False, []))
        self.assertIn("THE QUEUE FAILED", err)

    def test_without_config_the_server_still_comes_and_goes(self):
        none = {"HEAVY_CONFIG": self.t + "/none"}
        code, out, _ = self.run_("--db", PG, "--", "echo $TEST_PG_DSN; exit 4", **none)
        self.assertEqual((code, out[:11]), (4, "postgres://"))
        p = self.start("--db", PG, "--", f"touch {self.t}/up; sleep 600", **none)
        self.until(lambda: os.path.exists(self.t + "/up"), 60)
        mine = lambda: [c for f in os.listdir(self.t + "/mine/direct") for c in heavy.containers("heavy.root=direct", f"heavy.job={f}")]
        self.assertEqual(len(mine()), 1)
        self.assertEqual(self.run_("--db", PG, "--", "true", **none)[0], 0)
        self.assertEqual(len(mine()), 1, "another run leaves a living one alone")
        p.send_signal(signal.SIGTERM)
        p.communicate(timeout=30)
        self.assertEqual(mine(), [])
        p = self.start("--db", PG, "--", f"touch {self.t}/up2; sleep 600", **none)
        self.until(lambda: os.path.exists(self.t + "/up2"), 60)
        os.killpg(p.pid, signal.SIGKILL), p.communicate()
        self.assertEqual(len(mine()), 1)
        self.assertEqual(self.run_("--db", PG, "--", "true", **none)[0], 0)
        self.assertEqual(mine(), [], "a killed one's servers go with the next run")


@unittest.skipUnless(DOCKER and SYSTEMD, "the memory limit needs Linux with systemd and sudo")
class Limits(WithDocker):
    memory, total = 300, 600
    EAT = "python3 -c 'import time; x=bytearray(%d<<20); time.sleep(3)'"

    def test_the_limit_stops_the_job_and_its_database_together(self):
        code, _, err = self.run_("--db", PG, "--", self.EAT % 400)
        self.assertEqual(code, 75)
        self.assertIn("stopped at the memory limit of 300 MB", err)
        self.assertEqual(self.left(), [])
        code, _, err = self.run_("--", self.EAT % 100)                 # the next job is not affected
        self.assertEqual(code, 0)
        self.assertGreaterEqual(self.records()[1]["peak_mb"], 100)

    def test_two_jobs_that_start_at_once_on_an_idle_machine(self):
        self.assertEqual(self.left(), [])                              # (this also points heavy.family() at the test's queue)
        for _ in range(4):                                             # both find the shared slice missing
            subprocess.run(["sudo", "-n", "systemctl", "stop", heavy.family() + ".slice"], capture_output=True)
            ps = [self.start("--", f"exit {n}") for n in (0, 3)]
            got = [p.communicate(timeout=60) for p in ps]
            self.assertEqual([p.returncode for p in ps], [0, 3], got)

    def test_each_job_gets_processors_of_its_own_and_so_do_its_containers(self):
        self.put(self.t + "/heavy.toml", self.text(self.t + "/heavy.toml").replace("memory_mb", "cores = 2\nmemory_mb", 1))
        mine = "python3 -c 'import os; print(*sorted(os.sched_getaffinity(0)))'; "
        a = self.start("--", mine + f"docker run --rm postgres:{PG} nproc; " + self.WAIT)
        self.running(0)
        b = self.start("--", mine)
        got = b.communicate(timeout=60)[0].split()
        self.go()
        first = a.communicate(timeout=60)[0].split()
        self.assertEqual((len(got), len(first)), (2, 3), (got, first))
        self.assertEqual(first[2], "2")
        self.assertEqual(set(got) & set(first[:2]), set(), "two jobs share no processor")
        self.assertEqual(self.run_("--", mine)[1].split(), first[:2], "a free place is used again")

    def test_the_limit_for_all_jobs_together_is_named(self):
        self.put(self.t + "/heavy.toml", self.text(self.t + "/heavy.toml").replace("total_mb = 600", "total_mb = 200"))
        code, _, err = self.run_("--", self.EAT % 250)
        self.assertEqual(code, 75)
        self.assertIn("the limit of 200 MB for all jobs together", err)

    def test_a_container_of_the_job_counts_against_its_limit(self):
        code, _, err = self.run_("--", f"docker run --rm --tmpfs /x:size=600m postgres:{PG} sh -c 'head -c 400000000 /dev/zero > /x/f; sleep 3'")
        self.assertEqual(code, 75, err)
        self.assertIn("memory limit", err)

    def test_children_that_detach_end_with_the_job(self):
        # pgrep sees every process on the machine, so a fixed sleep made two suites running side by side fail
        # each other. This one's length is this process's own, and the pattern is the whole command line.
        nap = f"sleep {700000 + os.getpid()}"
        self.assertEqual(self.run_("--", f"setsid nohup {nap} >/dev/null 2>&1 & sleep 0.5")[0], 0)
        self.assertEqual(subprocess.run(["pgrep", "-f", f"^{nap}$"], capture_output=True).stdout, b"")


if __name__ == "__main__":
    unittest.main()
