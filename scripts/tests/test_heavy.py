"""heavy.py: the same command, the exact files, another machine, one honest answer.

Approach: _heavy.py's fake second machine. Each row of the design's failure table that needs no container
is forced here; containers and the real memory limit are in test_heavy_services.py.
"""

import fcntl
import http.server
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import unittest
import zipfile
from unittest import mock

from _heavy import Case, heavy, side_by_side
from _helpers import script

ONCE = "echo x >> $COUNT; "


class Run(Case):
    def test_exact_files_output_and_exit_code(self):
        self.put("a", "edited\n"), self.put("new file", "n"), os.remove(self.repo + "/gone")
        self.put("sub/b", "staged\n"), self.git("add", "sub/b"), self.put("sub/b", "then edited\n")
        before = self.git("status", "--porcelain")
        code, out, err = self.run_("--", "cat a 'new file' sub/b; ls; pwd; echo oops >&2; exit 7")
        self.assertEqual(code, 7, err)
        self.assertEqual(out.splitlines()[:3], ["edited", "nthen edited", "a"])
        self.assertNotIn("gone", out)
        self.assertIn(self.box + "/state/work/r-", out)
        self.assertIn("oops", out)
        self.assertEqual(self.git("status", "--porcelain"), before)
        self.assertEqual(self.git("for-each-ref", "refs/heavy/"), "")

    def test_folder_arguments_and_variables(self):
        _, out, _ = self.run_("--", "sh", "-c", 'pwd; echo "$1|$CI_FLAG|$OTHER"', "x", "a  b", cwd=self.repo + "/sub", CI_FLAG="yes", OTHER="laptop")
        self.assertTrue(out.splitlines()[0].endswith("/sub"))
        self.assertEqual(out.splitlines()[1], "a  b|yes|")

    def test_what_stays_behind_is_named(self):
        self.put(".env", "K=1"), self.put("conf.local", "x"), self.put("quiet.local", "x"), self.put("junk/y", "x"), self.put("a", "reads conf.local\n")
        _, out, err = self.run_("--", "ls -a")
        self.assertNotIn(".env", out)
        self.assertIn(".env (looks secret)", err)
        self.assertIn("conf.local (ignored", err)
        self.assertNotIn("quiet.local", err)
        self.put(".gitignore", "junk/\n*.local\n.env\nnode_modules/\n")                  # ignored, and no tracked file names them
        self.put("junk/deep/key.pem", "x"), self.put("node_modules/p/test.pem", "x")
        _, out, err = self.run_("--", "ls -a")
        self.assertNotIn(".env", out)
        self.assertIn(".env (looks secret)", err)
        self.assertIn("junk/deep/key.pem (looks secret)", err)
        self.assertNotIn("node_modules", err)

    def test_bring_and_history(self):
        code, out, err = self.run_("--bring", "out", "--bring", "nope", "--", "git log --oneline | wc -l; mkdir -p out/d; echo r > out/d/f")
        self.assertEqual((code, out.strip()), (0, "1"))
        self.assertEqual(self.text(self.repo + "/out/d/f"), "r\n")
        self.assertIn("not brought back, the job did not make it: nope", err)
        shutil.rmtree(self.repo + "/out")
        self.git("commit", "-q", "--allow-empty", "-m", "two")
        self.assertEqual(self.run_("--history", "--", "git log --format=%H | head -1")[1].strip(), self.git("rev-parse", "HEAD"))
        self.assertEqual(self.run_("--bring", "../x", "--", "true")[0], 75)

    def test_a_command_that_exits_75_is_told_apart(self):
        code, _, err = self.run_("--", "exit 75")
        self.assertEqual(code, 75)
        self.assertIn("the command exited 75", err)
        self.assertNotIn("THE QUEUE FAILED", err)

    def test_files_that_would_not_arrive_are_refused(self):
        self.put(".gitattributes", "*.big filter=lfs\n"), self.put("x.big", "content")
        code, _, err = self.run_("--", "true")
        self.assertEqual(code, 75)
        self.assertIn("x.big is in Git LFS", err)
        os.remove(self.repo + "/x.big")
        self.assertEqual(self.run_("--", "true")[0], 0)
        os.makedirs(self.repo + "/inner")
        for a in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "x"]):
            subprocess.run(["git", "-C", self.repo + "/inner", *a], check=True, env=self.env, capture_output=True)
        code, _, err = self.run_("--", "true")
        self.assertEqual(code, 75)
        self.assertIn("inner is a repo of its own", err)

    def test_brought_files_survive_a_lost_connection_and_a_lost_caller(self):
        self.faults("before raw_brought")
        self.assertEqual(self.run_("--bring", "out", "--", "echo 1 > out")[0], 0)
        self.assertEqual(self.text(self.repo + "/out"), "1\n")
        os.remove(self.repo + "/out")
        self.assertEqual(self.run_("result", self.records()[0]["id"], cwd=self.repo + "/sub")[0], 0)
        self.assertEqual(self.text(self.repo + "/sub/out"), "1\n")
        os.remove(f"{self.box}/state/jobs/{self.records()[0]['id']}/bring.tar")
        self.assertEqual(self.run_("result", self.records()[0]["id"])[0], 75)

    def test_brought_files_never_land_outside_the_folder(self):
        code, _, err = self.run_("--bring", "out", "--", "ln -s /etc/hosts out")
        self.assertEqual(code, 75)
        self.assertIn("cannot be unpacked", err)
        with mock.patch.object(heavy, "tarfile", mock.Mock(spec=[])), self.assertRaisesRegex(heavy.Stop, "needs a Python"):
            heavy.can_bring()

    def test_folders_keep_their_cache_but_not_leftovers(self):
        self.put(".gitignore", "junk/\nnode_modules/\n*.local\n.env\n")
        self.run_("--", "mkdir -p junk/secrets node_modules/@x/credential-provider; touch node_modules/@x/credential-provider/credentials.js; "
                        "touch junk/.env junk/secrets/s.json junk/cache stray .env sub/.env; echo changed > a")
        self.assertEqual(self.run_("--", "find junk node_modules -type f | sort")[1].split(), ["junk/cache", "node_modules/@x/credential-provider/credentials.js"])
        self.assertEqual(self.run_("--", "ls -d .env sub/.env")[1], "ls: .env: No such file or directory\nls: sub/.env: No such file or directory\n"
                         if sys.platform == "darwin" else "ls: cannot access '.env': No such file or directory\nls: cannot access 'sub/.env': No such file or directory\n")
        self.assertEqual(self.run_("--", "ls junk; ls; cat a")[1].split(), ["cache", "secrets", "a", "gone", "junk", "node_modules", "sub", "one"])

    def test_no_config_runs_in_place(self):
        code, out, err = self.run_("--", "pwd; exit 3", HEAVY_CONFIG=self.t + "/none")
        self.assertEqual((code, out.strip(), err), (3, self.repo, ""))
        self.assertFalse(os.path.exists(self.box + "/state"))

    def test_a_job_that_calls_heavy_does_not_wait_for_itself(self):
        self.assertEqual(self.run_("--", "sh", "-c", f"HEAVY_CONFIG={self.t}/heavy.toml {heavy.__file__} -- 'exit 4'")[0], 4)


class Queue(Case):
    slots = 1

    def test_one_slot_first_come_first_served_and_status(self):
        ps = []
        for n in "123":
            ps.append(self.start("--", f"echo b{n} >> {self.t}/log; {self.WAIT} echo e{n} >> {self.t}/log"))
            self.until(lambda: len(self.records()) == int(n))
        code, out, _ = self.run_("status")
        self.assertIn("box: 1 of 1 slots, 2 waiting", out)
        while "waiting, 2 ahead" not in ps[2].stderr.readline():
            self.assertIsNone(ps[2].poll())
        self.go()
        for p in ps:
            p.communicate(timeout=60)
        self.assertEqual(self.text(self.t + "/log").split(), ["b1", "e1", "b2", "e2", "b3", "e3"])

    def test_the_same_job_twice_at_once_runs_once(self):
        cmd = ONCE.replace("$COUNT", self.t + "/count") + self.WAIT + "echo done; exit 5"
        ps = [self.start("--", cmd) for _ in range(2)]
        self.until(lambda: self.records() and len(self.records()[0]["tokens"]) == 2)
        bare = self.box + "/state/repos/" + os.listdir(self.box + "/state/repos")[0]
        refs = subprocess.run(["git", "-C", bare, "for-each-ref", "--format=%(refname)"], capture_output=True, text=True).stdout.split()
        self.assertEqual(refs, [self.records()[0]["ref"] + "/snap"], "the second caller's copy is not kept")
        self.go()
        got = [p.communicate(timeout=60) for p in ps]
        self.assertEqual([(p.returncode, g[0]) for p, g in zip(ps, got)], [(5, "done\n")] * 2)
        self.assertEqual(self.count(), 1)
        self.assertEqual(self.run_("--", cmd)[0], 5)
        self.assertEqual(self.count(), 2, "a finished job runs again")

    def test_the_same_command_with_other_settings_is_another_job(self):
        a = self.start("--", self.WAIT)
        self.state(0, "running")
        self.put(self.t + "/heavy.toml", self.text(self.t + "/heavy.toml").replace("R_DSN", "OTHER_DSN"))
        b = self.start("--", self.WAIT)
        self.until(lambda: len(self.records()) == 2)
        self.put(self.t + "/heavy.toml", self.text(self.t + "/heavy.toml").replace("memory_mb = 1000", "memory_mb = 900"))
        c = self.start("--", self.WAIT)
        self.until(lambda: len(self.records()) == 3)
        self.go()
        self.assertEqual([p.communicate(timeout=60) and p.returncode for p in (a, b, c)], [0, 0, 0])

    def test_files_nobody_submitted_are_dropped_after_a_day(self):
        self.run_("--", "true")
        bare = self.box + "/state/repos/" + os.listdir(self.box + "/state/repos")[0]
        snap, new = self.records()[0]["snap"], f"refs/heavy/{int(time.time())}-aa/snap"
        for ref in ("refs/heavy/1000-aa/snap", new):
            subprocess.run(["git", "-C", bare, "update-ref", ref, snap], check=True)
        self.run_("--", "true")
        refs = lambda: subprocess.run(["git", "-C", bare, "for-each-ref", "--format=%(refname)"], capture_output=True, text=True).stdout.split()
        self.until(lambda: "refs/heavy/1000-aa/snap" not in refs())
        self.assertEqual(set(refs()), {new, *(j["ref"] + "/snap" for j in self.records())})

    def test_every_dropped_connection_ends_in_the_same_answer(self):
        cmd = ONCE.replace("$COUNT", self.t + "/count") + "echo first; sleep 1.5; echo last; exit 6"
        for fault in ("before git-receive-pack", "before op_submit", "after op_submit", "before raw_follow", "mid raw_follow", "before op_job"):
            with self.subTest(fault):
                before = self.count()
                self.faults(fault)
                code, out, err = self.run_("--", cmd)
                self.assertEqual((code, out), (6, "first\nlast\n"), err)
                self.assertEqual(self.count(), before + 1)
                self.assertEqual(self.text(self.box + "/faults"), "", "the fault was used")

    def test_a_connection_lost_while_waiting_keeps_the_place(self):
        a = self.start("--", self.WAIT)
        self.state(0, "running")
        self.faults("before raw_follow", "before raw_follow")
        b = self.start("--", "echo second")
        self.until(lambda: self.text(self.box + "/faults") == "")
        self.go()
        self.assertEqual((b.communicate(timeout=60)[0], b.returncode), ("second\n", 0))
        a.communicate()

    def test_a_lost_acknowledgement_after_the_job_finished_returns_its_result(self):
        self.faults("after op_submit", "before op_submit", "before op_submit")       # resent only after about 3 s
        code, out, _ = self.run_("--", ONCE.replace("$COUNT", self.t + "/count") + "echo quick; exit 8")
        self.assertEqual((code, out, self.count(), len(self.records())), (8, "quick\n", 1, 1))

    def test_a_killed_caller_does_not_stop_the_job(self):
        p = self.start("--", self.WAIT + "echo survived; exit 9")
        jid = self.state(0, "running")["id"]
        p.kill(), self.go(), p.communicate()
        code, out, _ = self.run_("result", jid)
        self.assertEqual((code, out), (9, "survived\n"))
        self.assertIn('"code": 9', self.run_("result", jid, "--json")[1])

    def test_cancel_waiting_starting_running_and_finished(self):
        a = self.start("--", "sleep 30 & sleep 30")
        first = self.running(0)["id"]
        b = self.start("--", "echo never")
        self.state(1, "waiting")
        self.assertIn("stopped: cancelled", self.run_("cancel", self.records()[1]["id"])[1])
        self.assertEqual((b.communicate()[0], b.returncode), ("", 75))
        self.assertIn("stopped: cancelled", self.run_("cancel", first)[1])
        out, err = a.communicate()
        self.assertEqual(a.returncode, 75)
        self.assertIn("THE QUEUE FAILED, this is not a test result", err)
        self.assertEqual(subprocess.run(["pgrep", "-g", str(self.pid(self.box + "/state", first, "exec.lock"))], capture_output=True).stdout, b"")
        # starting: the job's files are held back until the cancel is in
        self.put(self.t + "/bin/git", f"""#!/bin/sh
case " $* " in *" checkout -q -f "*|*" worktree add "*) while [ ! -e {self.t}/files ]; do sleep 0.05; done;; esac
exec {shutil.which("git")} "$@"
""")
        os.chmod(self.t + "/bin/git", 0o755)
        c = self.start("--", f"touch {self.t}/ran")
        jid = self.state(2, "starting")["id"]
        flag = f"{self.box}/state/jobs/{jid}/cancel"
        d = self.start("cancel", jid)
        self.until(lambda: os.path.exists(flag))
        self.assertEqual(self.records()[2]["state"], "starting")
        self.put(self.t + "/files", "")
        self.assertIn("stopped: cancelled", d.communicate()[0])
        self.assertEqual((c.communicate()[0], c.returncode, os.path.exists(self.t + "/ran")), ("", 75, False))
        # finishing: the command has ended, its supervisor cannot record that before the cancel is in
        e = self.start("--", self.WAIT + "echo made it; exit 4")
        jid = self.running(3)["id"]
        with open(self.box + "/state/lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.go()
            self.until(lambda: os.path.exists(f"{self.box}/state/jobs/{jid}/rc.json"))
            self.put(f"{self.box}/state/jobs/{jid}/cancel", "")        # the command itself would wait for the lock
            self.assertEqual(self.records()[3]["state"], "running")
        self.assertEqual((e.communicate()[0], e.returncode), ("made it\n", 4))
        ended = self.state(3, "done")
        self.run_("cancel", jid)
        self.assertEqual(self.records()[3], ended, "a finished job never changes")
        self.assertEqual(self.run_("--", "echo free")[1], "free\n")
        self.assertEqual(len(self.text(self.box + "/state/log.jsonl").splitlines()), 5, "each job ended once")

    def test_timeout(self):
        self.put(self.t + "/heavy.toml", self.text(self.t + "/heavy.toml").replace("timeout_min = 5", "timeout_min = 0"))
        code, _, err = self.run_("--", "sleep 30")
        self.assertEqual(code, 75)
        self.assertIn("timed out", err)

    def test_a_dead_supervisor_loses_neither_the_job_nor_its_slot(self):
        a = self.start("--", self.WAIT + "echo mine; exit 3")
        self.kill_supervisor(self.running(0)["id"])
        b = self.start("--", "echo next")
        while "waiting, 1 ahead" not in b.stderr.readline():
            self.assertIsNone(b.poll())
        self.go()
        self.assertEqual((b.communicate(timeout=60)[0], b.returncode), ("next\n", 0))
        first, second = self.records()
        self.assertGreaterEqual(second["started"], first["ended"])
        self.assertEqual((a.communicate()[0], a.returncode), ("mine\n", 3))

    def test_a_dead_supervisor_of_a_waiting_job_is_replaced(self):
        a = self.start("--", self.WAIT)
        self.state(0, "running")
        b = self.start("--", "echo waited")
        jid = self.state(1, "waiting")["id"]
        old = self.until(lambda: self.pid(self.box + "/state", jid, "super.lock"))
        self.kill_supervisor(jid)
        self.until(lambda: self.pid(self.box + "/state", jid, "super.lock") not in (None, old))
        self.go()
        self.assertEqual((b.communicate(timeout=60)[0], b.returncode), ("waited\n", 0))
        a.communicate()

    def test_a_saved_number_is_never_used_to_stop_anything(self):
        other = subprocess.Popen(["sleep", "60"], start_new_session=True)
        self.addCleanup(other.wait), self.addCleanup(other.kill)
        a = self.start("--", "sleep 30")
        job = self.running(0)
        own = self.pid(self.box + "/state", job["id"], "exec.lock")
        self.kill_supervisor(job["id"])
        os.killpg(own, 9)
        for f in ("pid", "exec.lock"):                                 # as if the system had given the number to another program
            self.put(f"{self.box}/state/jobs/{job['id']}/{f}", str(other.pid))
        self.put(f"{self.box}/bin-no-ps/ps", "#!/bin/sh\nexit 1\n"), os.chmod(f"{self.box}/bin-no-ps/ps", 0o755)
        os.killpg(a.pid, 9), a.communicate()                           # nobody watches: polling alone must settle it
        path = f"{self.box}/bin-no-ps{os.pathsep}{self.env['PATH']}"   # and nobody can tell when a process started
        self.until(lambda: '"state": "lost"' in self.run_("result", job["id"], "--json", PATH=path)[1])
        self.assertIsNone(other.poll())

    def test_a_job_without_supervisor_still_ends_on_cancel_and_timeout(self):
        for n, (minutes, how) in enumerate(((5, "cancelled"), (0.05, "timed out"))):
            self.put(self.t + "/heavy.toml", self.text(self.t + "/heavy.toml").replace("timeout_min = 5", f"timeout_min = {minutes}"))
            a = self.start("--", f"trap '' TERM; sleep 60 & echo $! > {self.t}/child; wait; sleep 60")
            job = self.running(n)
            group = self.pid(self.box + "/state", job["id"], "exec.lock")
            child = self.until(lambda: os.path.exists(self.t + "/child") and self.text(self.t + "/child").strip())
            self.kill_supervisor(job["id"])
            if how == "cancelled":
                self.assertIn("stopped: cancelled", self.run_("cancel", job["id"])[1])
            err = a.communicate(timeout=60)[1]
            self.assertIn(how, err)
            self.assertEqual(subprocess.run(["pgrep", "-g", str(group)], capture_output=True).stdout, b"", child)

    def test_a_job_that_ended_before_its_process_began_never_runs(self):
        self.run_("--", "true")
        job = self.state(0, "done")
        self.put(f"{self.box}/state/jobs/{job['id']}/job.json", json.dumps({**job, "state": "lost", "command": [f"touch {self.t}/ran"]}))
        code = subprocess.run([sys.executable, script("heavy.py"), "_exec", self.box + "/state", job["id"]], env=self.env, capture_output=True).returncode
        self.assertEqual((code, os.path.exists(self.t + "/ran")), (0, False))

    def test_a_restarted_machine_reports_lost(self):
        a = self.start("--", "sleep 30")
        job = self.running(0)
        self.kill_supervisor(job["id"])
        os.killpg(self.pid(self.box + "/state", job["id"], "exec.lock"), 9)
        heavy.write(f"{self.box}/state/jobs/{job['id']}/job.json", {**job, "boot": "before"})
        self.assertEqual(self.run_("--", "echo on")[1], "on\n")
        _, err = a.communicate()
        self.assertEqual(a.returncode, 75)
        self.assertIn("lost: the machine restarted", err)

    def test_folders_are_dropped_by_size(self):
        self.run_("--", "mkdir junk; head -c 3000000 /dev/zero > junk/x")
        self.put(self.t + "/heavy.toml", "folders_gb = 0\n" + self.text(self.t + "/heavy.toml"))
        self.run_("--", "true")
        self.until(lambda: not os.listdir(self.box + "/state/work"))


class Faults(Case):
    def test_altered_files_never_run(self):
        self.run_("--", "true")
        bare = self.box + "/state/repos/" + os.listdir(self.box + "/state/repos")[0]
        self.put(bare + "/info/attributes", "a filter=bad\n")
        subprocess.run(["git", "-C", bare, "config", "filter.bad.smudge", "sed s/one/uno/"], check=True)
        shutil.rmtree(self.box + "/state/work")
        code, out, err = self.run_("--", ONCE.replace("$COUNT", self.t + "/count"))
        self.assertEqual((code, self.count()), (75, 0))
        self.assertIn("files here differ", err)

    def test_a_queue_that_cannot_write_is_an_error_not_a_local_run(self):
        self.run_("--", "true")
        self.until(lambda: self.records()[0]["state"] == "done")
        os.chmod(self.box + "/state/jobs", 0o500)
        code, _, err = self.run_("--", ONCE.replace("$COUNT", self.t + "/count"))
        self.assertEqual((code, self.count()), (75, 0))
        self.assertIn("THE QUEUE FAILED", err)

    def test_unreachable_means_here_one_at_a_time(self):
        self.put(self.box + "/down", "")
        ps = [self.start("--", f"echo b >> {self.t}/log; sleep 0.7; echo e >> {self.t}/log; exit {n}") for n in (1, 2)]
        errs = [p.communicate(timeout=60)[1] for p in ps]
        self.assertEqual([p.returncode for p in ps], [1, 2])
        self.assertIn("box is unreachable, using this machine", errs[0])
        self.assertEqual(self.text(self.t + "/log").split(), ["b", "e", "b", "e"])
        os.remove(self.box + "/down")
        self.assertIn(self.t + "/mine/", self.run_("--here", "--", "pwd")[1])

    def test_losing_the_machine_after_it_may_have_the_job_does_not_run_it_here(self):
        calls = []

        def dead():
            calls.append(1)
            raise heavy.Unreachable("gone")
        with self.assertRaises(heavy.Stop) as e:
            heavy.again(dead, "submitting the job", seconds=1)
        self.assertNotIsInstance(e.exception, heavy.Unreachable)
        self.assertGreater(len(calls), 1)

    def test_a_bad_config_is_an_error(self):
        good = self.text(self.t + "/heavy.toml")
        self.put(self.t + "/heavy.toml", "[runner.box]\nslots = 0\n")
        self.assertEqual(self.run_("--", "true")[0], 75)
        self.put(self.t + "/heavy.toml", good.replace('isolation = "none"', 'isolation = "none"\ncores = 2'))      # a limit nothing would keep
        code, _, err = self.run_("--", "true")
        self.assertEqual(code, 75)
        self.assertIn("runner.box.cores", err)


@unittest.skipUnless(shutil.which("go"), "needs go")
class PrivateModules(Case):
    MOD = "github.com/heavy-test-private/lib"

    def setUp(self):
        super().setUp()
        asked = self.asked = []

        class Public(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                asked.append(self.path)
                self.send_error(404)

            def log_message(self, *_):
                pass
        web = http.server.HTTPServer(("127.0.0.1", 0), Public)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        self.addCleanup(web.server_close), self.addCleanup(web.shutdown)
        # The caller's Go has the module; the box's Go has never seen it.
        proxy = f"{self.t}/proxy/{self.MOD}/@v"
        self.put(proxy + "/v1.0.0.mod", f"module {self.MOD}\n"), self.put(proxy + "/v1.0.0.info", '{"Version":"v1.0.0"}'), self.put(proxy + "/list", "v1.0.0\n")
        with zipfile.ZipFile(proxy + "/v1.0.0.zip", "w") as z:
            z.writestr(f"{self.MOD}@v1.0.0/go.mod", f"module {self.MOD}\n"), z.writestr(f"{self.MOD}@v1.0.0/l.go", "package lib\nconst V = 42\n")
        self.env.update(GOMODCACHE=self.t + "/gomod", GOFLAGS="-modcacherw", GONOSUMDB="*", GOPROXY=f"file://{self.t}/proxy", GOTOOLCHAIN="local")
        self.put("go.mod", f"module example.test/app\n\nrequire {self.MOD} v1.0.0\n")
        self.put("main.go", f'package main\nimport "{self.MOD}"\nfunc main() {{ println(lib.V) }}\n')
        subprocess.run(["go", "mod", "tidy"], cwd=self.repo, env=self.env, check=True, capture_output=True)
        self.env.update(GOPRIVATE="github.com/heavy-test-private/*", GOPROXY=f"http://127.0.0.1:{web.server_port}")
        self.put(self.t + "/heavy.toml", self.text(self.t + "/heavy.toml").replace('["CI_FLAG"]', '["GOPROXY", "GOFLAGS", "GOTOOLCHAIN"]'))
        fake = self.text(self.t + "/bin/ssh").replace('env = {**os.environ,', 'env = {**{k: v for k, v in os.environ.items() if k != "GOMODCACHE"},')
        os.remove(self.t + "/bin/ssh")
        self.put(self.t + "/bin/ssh", fake), os.chmod(self.t + "/bin/ssh", 0o755)

    def test_the_callers_module_files_are_not_touched(self):
        os.remove(self.repo + "/go.sum")
        self.put("go.mod", f"module example.test/app\n\ngo 1.16\n\nrequire {self.MOD} v1.0.0\n")      # Go writes go.sum for these
        before = self.git("status", "--porcelain")
        self.assertEqual(self.run_("--", "true")[0], 0)
        self.assertEqual(self.git("status", "--porcelain"), before)

    def test_the_callers_go_workspace_elsewhere_is_not_touched(self):
        away = self.t + "/away"
        self.put(away + "/go.work", f"go 1.21\n\nuse {self.repo}\n")
        before = {f: self.text(f"{away}/{f}") for f in os.listdir(away)}
        code, out, err = self.run_("--", "go run .", GOWORK=away + "/go.work")
        self.assertEqual((code, out.strip()), (0, "42"), err)
        self.assertEqual({f: self.text(f"{away}/{f}") for f in os.listdir(away)}, before)

    def test_they_travel_and_a_missing_one_fails_without_a_public_lookup(self):
        code, out, err = self.run_("--", "go run .")
        self.assertEqual((code, out.strip()), (0, "42"), err)
        cache = self.box + "/home/go/pkg/mod"
        subprocess.run(["chmod", "-R", "u+w", cache]), shutil.rmtree(cache)
        self.assertEqual(self.run_("--", "true")[0], 0)                  # sends them again
        subprocess.run(["chmod", "-R", "u+w", cache]), shutil.rmtree(cache)
        shutil.rmtree(self.t + "/gomod/cache/download/github.com")     # withheld: the caller has none to send
        self.asked.clear()
        code, out, _ = self.run_("--", "go run . 2>&1")
        self.assertNotEqual(code, 0)
        self.assertIn("GOVCS", out)
        self.assertEqual([p for p in self.asked if "private" in p], [])


def load_tests(loader, tests, pattern):
    return side_by_side(tests)


if __name__ == "__main__":
    unittest.main()
