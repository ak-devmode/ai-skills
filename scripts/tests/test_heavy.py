"""heavy.py: the same command, the exact files, another machine, one honest answer.

Approach: _heavy.py's fake second machine. Each row of the design's failure table that needs no container
is forced here; containers and the real memory limit are in test_heavy_services.py.
"""

import http.server
import os
import shutil
import subprocess
import threading
import unittest
import zipfile

from _heavy import Case, heavy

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

    def test_bring_and_history(self):
        code, out, err = self.run_("--bring", "out", "--bring", "nope", "--", "git log --oneline | wc -l; mkdir -p out/d; echo r > out/d/f")
        self.assertEqual((code, out.strip()), (0, "1"))
        self.assertEqual(self.text(self.repo + "/out/d/f"), "r\n")
        self.assertIn("not brought back, the job did not make it: nope", err)
        shutil.rmtree(self.repo + "/out")
        self.git("commit", "-q", "--allow-empty", "-m", "two")
        self.assertEqual(self.run_("--history", "--", "git log --format=%H | head -1")[1].strip(), self.git("rev-parse", "HEAD"))
        self.assertEqual(self.run_("--bring", "../x", "--", "true")[0], 75)

    def test_folders_keep_their_cache_but_not_leftovers(self):
        self.run_("--", "mkdir junk; touch junk/cache stray; echo changed > a")
        self.assertEqual(self.run_("--", "ls junk; ls; cat a")[1].split(), ["cache", "a", "gone", "junk", "sub", "one"])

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
            ps.append(self.start("--", f"echo b{n} >> {self.t}/log; while [ ! -e {self.t}/go ]; do sleep 0.1; done; sleep 0.3; echo e{n} >> {self.t}/log"))
            self.until(lambda: len(self.records()) == int(n))
        code, out, _ = self.run_("status")
        self.assertIn("box: 1 of 1 slots, 2 waiting", out)
        self.put(self.t + "/go", "")
        errs = [p.communicate(timeout=60)[1] for p in ps]
        self.assertEqual(self.text(self.t + "/log").split(), ["b1", "e1", "b2", "e2", "b3", "e3"])
        self.assertIn("waiting, ", errs[2])
        self.assertGreater(self.records()[2]["started"] - self.records()[2]["submitted"], 1)

    def test_the_same_job_twice_at_once_runs_once(self):
        cmd = ONCE.replace("$COUNT", self.t + "/count") + "sleep 1; echo done; exit 5"
        ps = [self.start("--", cmd) for _ in range(2)]
        got = [p.communicate(timeout=60) for p in ps]
        self.assertEqual([(p.returncode, g[0]) for p, g in zip(ps, got)], [(5, "done\n")] * 2)
        self.assertEqual(self.count(), 1)
        self.assertEqual(self.run_("--", cmd)[0], 5)
        self.assertEqual(self.count(), 2, "a finished job runs again")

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
        a = self.start("--", "sleep 2")
        self.state(0, "running")
        self.faults("before raw_follow", "before raw_follow")
        code, out, _ = self.run_("--", "echo second")
        self.assertEqual((code, out), (0, "second\n"))
        a.communicate()

    def test_a_lost_acknowledgement_after_the_job_finished_returns_its_result(self):
        self.faults("after op_submit", "before op_submit", "before op_submit")       # resent only after about 3 s
        code, out, _ = self.run_("--", ONCE.replace("$COUNT", self.t + "/count") + "echo quick; exit 8")
        self.assertEqual((code, out, self.count(), len(self.records())), (8, "quick\n", 1, 1))

    def test_a_killed_caller_does_not_stop_the_job(self):
        p = self.start("--", "sleep 1; echo survived; exit 9")
        jid = self.state(0, "running")["id"]
        p.kill(), p.communicate()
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
        self.assertEqual(subprocess.run(["pgrep", "-g", str(heavy.read(f"{self.box}/state/jobs/{first}/pid"))], capture_output=True).stdout, b"")
        # starting: the flag is there before the supervisor gets to it
        c = self.start("--", "echo late")
        jid = self.until(lambda: self.records()[2:] and self.records()[2]["id"])
        self.put(f"{self.box}/state/jobs/{jid}/cancel", "")
        c.communicate()
        ended = self.state(2, "stopped", "done")
        self.assertIn("done" if ended["code"] == 0 else "stopped", self.run_("cancel", jid)[1])
        self.assertEqual(self.records()[2], ended, "a finished job never changes")
        self.assertEqual(self.run_("--", "echo free")[1], "free\n")
        self.assertEqual(len(self.text(self.box + "/state/log.jsonl").splitlines()), 4, "each job ended once")

    def test_timeout(self):
        self.put(self.t + "/heavy.toml", self.text(self.t + "/heavy.toml").replace("timeout_min = 5", "timeout_min = 0"))
        code, _, err = self.run_("--", "sleep 30")
        self.assertEqual(code, 75)
        self.assertIn("timed out", err)

    def test_a_dead_supervisor_loses_neither_the_job_nor_its_slot(self):
        a = self.start("--", "sleep 7; echo mine; exit 3")
        self.kill_supervisor(self.running(0)["id"])
        code, out, _ = self.run_("--", "echo next")
        first, second = self.records()
        self.assertEqual((code, out), (0, "next\n"))
        self.assertGreaterEqual(second["started"], first["ended"])
        self.assertEqual((a.communicate()[0], a.returncode), ("mine\n", 3))

    def test_a_dead_supervisor_of_a_waiting_job_is_replaced(self):
        a = self.start("--", "sleep 7")
        self.state(0, "running")
        b = self.start("--", "echo waited")
        self.kill_supervisor(self.state(1, "waiting")["id"])
        self.assertEqual((b.communicate(timeout=60)[0], b.returncode), ("waited\n", 0))
        a.communicate()

    def test_a_restarted_machine_reports_lost(self):
        a = self.start("--", "sleep 30")
        job = self.running(0)
        self.kill_supervisor(job["id"])
        os.killpg(heavy.read(f"{self.box}/state/jobs/{job['id']}/pid"), 9)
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
        self.put(self.t + "/heavy.toml", "[runner.box]\nslots = 0\n")
        self.assertEqual(self.run_("--", "true")[0], 75)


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


if __name__ == "__main__":
    unittest.main()
