"""heavy_vm.py: nothing in AWS without the private config and a person's yes, and nothing that AWS will not end.

Approach: AWS is fake_aws.py on PATH, one JSON file with real conditional writes and a fault to force at any call; the
machine is _heavy.py's stand-in ssh. Each AWS row of the design's failure table is forced here or was in the live run.
"""

import datetime
import json
import os
import pty
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from _heavy import CONFIG, HERE, Case, side_by_side
from _helpers import load, script

vm = load("heavy_vm.py")
gate = load("heavy-vm-gate.py")
VM = script("heavy_vm.py")
AWS = """
[aws]
profile = "testing"
region = "nowhere-1"
machine = "m1.test"
network = "vpc-test"
nat = "nat-test"
range = "10.9.0.0/27"
zone = "z1"
disk_gb = 10
usd_per_100_hours = 60
cap_usd_month = 6
max_hours = 4
idle_min = 30
slots = 1
memory_mb = 1000
total_mb = 1000
cores = 1
isolation = "none"
tools = ["go@1"]
ssh_keys = ["ssh-ed25519 AAAAkey someone@example.com"]
"""
CONF = CONFIG.format(slots=1, memory=100, total=100, isolation="none") + AWS
RESERVE = 260                                                          # minutes: four hours and the margin


def alone(what):
    """For what changes this process, its environment or a module: it may not run beside other tests."""
    what.alone = True
    return what


class Setup(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.t = t.name
        os.mkdir(self.t + "/bin")
        os.symlink(HERE + "/fake_aws.py", self.t + "/bin/aws")
        self.config(CONF)
        self.env = {**os.environ, "PATH": f"{self.t}/bin:{os.environ['PATH']}", "HEAVY_CONFIG": self.t + "/heavy.toml", "AWS_FAKE": self.t}

    def config(self, text):
        with open(self.t + "/heavy.toml", "w") as f:
            f.write(text)

    def calls(self):
        if not os.path.exists(self.t + "/calls"):
            return []
        with open(self.t + "/calls") as f:
            return [json.loads(line) for line in f]

    def in_terminal(self, answer):
        main, side = pty.openpty()
        self.addCleanup(os.close, main)
        p = subprocess.Popen([sys.executable, VM, "setup"], stdin=side, stdout=side, stderr=side, env=self.env)
        os.close(side)
        os.write(main, answer.encode() + b"\n")
        out = b""
        while True:
            try:
                data = os.read(main, 4096)
            except OSError:
                break
            if not data:
                break
            out += data
        return p.wait(30), out.decode()

    def test_a_session_cannot_run_it(self):
        p = subprocess.run([sys.executable, VM, "setup"], input="yes\n", capture_output=True, text=True, env=self.env)
        self.assertEqual((p.returncode, self.calls()), (1, []))
        self.assertIn("terminal", p.stderr)

    def test_without_aws_settings_nothing_touches_aws(self):
        self.config(CONF.split("[aws]")[0])
        code, out = self.in_terminal("yes")
        self.assertEqual((code, self.calls()), (1, []))
        self.assertIn("no [aws]", out)

    def test_a_bad_setting_is_refused(self):
        for bad in (("cap_usd_month = 6", "cap_usd_month = 0"), ("cap_usd_month = 6\n", ""), ('machine = "m1.test"', 'machine = ""'),
                    ('network = "vpc-test"\n', ''), ('zone = "z1"\n', ''), ('nat = "nat-test"\n', '')):
            self.config(CONF.replace(*bad))
            self.assertEqual((self.in_terminal("yes")[0], self.calls()), (1, []), bad)

    def test_anything_but_yes_changes_nothing(self):
        code, out = self.in_terminal("y")
        self.assertEqual((code, [c[0] for c in self.calls()]), (1, ["sts", "ec2"]))
        self.assertIn("Shared (vpc-test)", out)
        self.assertIn("nothing changed", out)

    def test_yes_deploys_to_the_configured_account(self):
        code, out = self.in_terminal("yes")
        self.assertEqual(code, 0, out)
        self.assertIn("Account 000 ", out)
        call = self.calls()[-1]
        self.assertEqual(call[:2], ["cloudformation", "deploy"])
        self.assertEqual(call[call.index("--profile") + 1], "testing")
        self.assertEqual(call[call.index("--region") + 1], "nowhere-1")
        self.assertIn("Machine=m1.test", call)
        self.assertIn("Network=vpc-test", call)
        self.assertIn("Nat=nat-test", call)
        self.assertIn("Range=10.9.0.0/27", call)
        self.assertIn("Zone=z1", call)
        self.assertIn('SshKeys=["ssh-ed25519 AAAAkey"]', call, "the comment names a person and stays behind")


    def test_a_network_outside_the_blocked_range_is_refused(self):
        with open(self.t + "/aws.json", "w") as f:
            json.dump({"cidrs": ["10.1.0.0/20", "172.31.0.0/16"]}, f)
        code, out = self.in_terminal("yes")
        self.assertEqual((code, [c[0] for c in self.calls()]), (1, ["sts", "ec2"]))
        self.assertIn("outside 10.0.0.0/8", out)

    def test_the_networks_other_servers_are_out_of_reach(self):
        with open(os.path.join(os.path.dirname(VM), "heavy-vm.yaml")) as f:
            text = f.read()
        out = re.findall(r"RuleNumber: (\d+), Protocol: -1, RuleAction: (\w+), Egress: true, CidrBlock: ([0-9./]+)", text)
        self.assertEqual(sorted(out, key=lambda r: int(r[0])), [("10", "deny", "10.0.0.0/8"), ("100", "allow", "0.0.0.0/0")])
        self.assertIn("SecurityGroupIngress: []", text)
        self.assertIn("AssociatePublicIpAddress: false", text)


class Machine(Case):
    slots = 1

    def setUp(self):
        super().setUp()
        os.symlink(HERE + "/fake_aws.py", self.t + "/bin/aws")
        os.makedirs(self.t + "/aws/home")
        self.put(self.t + "/heavy.toml", self.text(self.t + "/heavy.toml") + AWS)
        self.env.update(AWS_FAKE=self.t, HOME=self.t + "/home")
        self.yes = 0

    def aws(self, **change):
        """What the stand-in AWS holds, after changing it."""
        path = self.t + "/aws.json"
        now = json.loads(self.text(path)) if os.path.exists(path) else {}
        if change:
            now.update(change)
            self.put(path, json.dumps(now))
        return now

    def hours(self):
        return json.loads(self.aws()["store"]["hours.json"][0])["starts"]

    def up(self, **env):
        self.yes += 1
        return self.run_("vm", "up", **{"HEAVY_YES": f"yes{self.yes}", **env})

    def ended(self):
        """The arranged end that AWS holds."""
        return self.aws().get("scheduled", {}).get("heavy-end")

    # ---------- starting

    def test_up_arranges_the_end_first_and_makes_the_machine_ready(self):
        code, out, err = self.up()
        self.assertEqual(code, 0, err)
        self.assertIn("$2.60 of $6", out)
        did = [c for c in self.aws()["calls"] if c in ("put-object", "put-scheduled-update-group-action", "describe-scheduled-actions", "set-desired-capacity")]
        self.assertEqual(did, ["put-object", "put-scheduled-update-group-action", "describe-scheduled-actions", "set-desired-capacity"])
        s, = self.hours()
        self.assertEqual((s["open"], s["minutes"], s["approval"], s["ends"]), (True, RESERVE, "yes1", self.ended()[0].replace("Z", "+00:00")))
        self.assertIn("heavy-runner-000-nowhere-1 nowhere-1 30 go@1", self.text(self.t + "/aws/setup"))
        self.assertIn("aws: on, at most until", self.run_("vm", "status")[1])

    def test_no_yes_or_a_used_one_starts_nothing(self):
        code, _, err = self.run_("vm", "up")
        self.assertEqual((code, "no yes from a person" in err), (1, True), err)
        self.assertEqual(self.up()[0], 0)
        self.assertEqual(self.run_("vm", "down", "--now")[0], 0)
        code, _, err = self.up(HEAVY_YES="yes1")
        self.assertEqual((code, "already used" in err, self.aws()["desired"]), (1, True, 0), err)

    def test_a_crash_at_any_step_leaves_no_machine_without_an_end(self):
        for n in range(1, 40):
            for f in ("aws.json", "aws/state"):
                shutil.rmtree(f"{self.t}/{f}", ignore_errors=True) if f == "aws/state" else self.put(f"{self.t}/{f}", "{}")
            code, _, err = self.up(AWS_KILL=str(n))
            if self.aws().get("desired"):
                self.assertTrue(self.ended(), f"after call {n}")
                self.assertTrue(self.hours()[-1]["open"], f"after call {n}")
            if code == 0:
                break
            self.assertEqual(code, -9, err)
        self.assertGreater(n, 8)
        self.assertEqual(code, 0, err)

    def test_an_end_that_aws_refuses_or_does_not_hold_starts_nothing(self):
        for fault in ("put-scheduled-update-group-action fail", "put-scheduled-update-group-action lie", "describe-scheduled-actions fail"):
            self.put(self.t + "/aws.json", json.dumps({"fault": fault}))
            code, _, _ = self.up()
            self.assertEqual((code, self.aws().get("desired", 0)), (1, 0), fault)

    def test_a_machine_that_cannot_be_prepared_is_ended(self):
        self.put(self.t + "/aws/broken", "")
        code, _, err = self.up()
        self.assertEqual((code, self.aws()["desired"]), (1, 0))
        self.assertIn("no tools today", err)

    def test_two_starts_at_once_one_wins(self):
        both = [self.start("vm", "up", HEAVY_YES=f"y{n}", AWS_MEET="put-object") for n in (1, 2)]
        ends = [p.communicate(timeout=60) for p in both]
        self.assertEqual(sorted(p.returncode for p in both), [0, 1], ends)
        self.assertIn("another session changed the hours record", ends[0][1] + ends[1][1])
        self.assertEqual(len(self.hours()), 1)

    def test_a_second_start_is_refused_while_one_is_on_or_starting(self):
        self.assertEqual(self.up()[0], 0)
        self.assertIn("already on", self.up()[2])
        self.aws(desired=0, instances=[], activities=[])               # reserved a moment ago, no machine yet
        self.assertIn("already on, or being started", self.up()[2])

    def test_the_cap_counts_this_month_only(self):
        month = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m")
        old = {"approval": "a", "ends": "2020-01-01T04:00:00+00:00", "open": False}
        full = 600 - RESERVE                                           # 6 dollars at 60 cents an hour are 600 minutes
        for at, minutes, code in ((month, full + 1, 1), (month, full, 0), ("2020-01", 9999, 0)):
            self.put(self.t + "/aws.json", json.dumps({"store": {"hours.json": [json.dumps({"starts": [{**old, "at": at + "-01T00:00:00+00:00", "minutes": minutes}]}), "1"]}}))
            got, _, err = self.up()
            self.assertEqual((got, self.aws().get("desired", 0)), (code, 1 - code), err)
            self.assertEqual("monthly cap" in err, bool(code))

    @alone
    def test_a_start_over_the_end_of_a_month_counts_in_both(self):
        rec = {"starts": [{"at": "2026-12-31T23:59:00+00:00", "minutes": 260}, {"at": "2026-12-30T00:00:00+00:00", "minutes": 100}]}
        for now, minutes in (("2027-01-02", 259), ("2026-12-31", 360), ("2027-02-01", 0)):
            with mock.patch.object(vm, "now", lambda: vm.when(now + "T12:00:00+00:00")):
                self.assertEqual(vm.spent({}, rec), minutes, now)

    def test_an_unreadable_record_starts_nothing(self):
        good = {"approval": "a", "at": "2020-01-01T00:00:00+00:00", "ends": "2020-01-01T04:00:00+00:00", "minutes": 5, "open": False}
        bad = [json.dumps({"starts": [{**good, **b}]}) for b in ({"minutes": -1000}, {"minutes": "5"}, {"minutes": True}, {"open": 0}, {"approval": None})]
        for text in ("not json", "{}", '{"starts": [{"at": "2020"}]}', *bad):
            self.put(self.t + "/aws.json", json.dumps({"store": {"hours.json": [text, "1"]}}))
            code, _, err = self.up()
            self.assertEqual((code, self.aws().get("desired", 0), "cannot read the hours record" in err), (1, 0, True), err)
        self.put(self.t + "/aws.json", json.dumps({"fault": "get-object fail"}))
        self.assertIn("cannot read the hours record", self.up()[2])

    def test_an_expired_login_says_which(self):
        self.put(self.t + "/aws.json", json.dumps({"fault": "get-caller-identity expired"}))
        self.assertIn("the AWS login for profile testing does not work", self.up()[2])

    # ---------- the hours

    def test_a_reservation_becomes_the_minutes_really_used(self):
        self.assertEqual(self.up()[0], 0)
        launch, = self.aws()["activities"]
        begun = vm.when(launch["StartTime"])
        gone = {"Description": f"Terminating EC2 instance: {launch['Description'].split()[-1]}", "StartTime": launch["StartTime"], "EndTime": (begun + datetime.timedelta(minutes=70)).isoformat()}
        self.aws(desired=0, instances=[], activities=[gone, launch])
        self.assertIn("off. $0.71 of $6", self.run_("vm", "status")[1])
        self.assertEqual(self.up()[0], 0)
        self.assertEqual([(s["open"], s["minutes"]) for s in self.hours()], [(False, 71), (True, RESERVE)])

    @alone
    def test_a_late_launch_counts_in_the_month_it_ran_in(self):
        rec = {"starts": [{"approval": "a", "at": "2026-12-31T23:50:00+00:00", "ends": "2027-01-01T03:50:00+00:00", "minutes": RESERVE, "open": True}]}
        self.put(self.t + "/aws.json", json.dumps({"activities": [
            {"Description": "Terminating EC2 instance: i-1", "StartTime": "2027-01-01T01:04:00+00:00", "EndTime": "2027-01-01T01:04:59+00:00"},
            {"Description": "Launching a new EC2 instance: i-1", "StartTime": "2027-01-01T00:05:00+00:00"}]}))
        with mock.patch.dict(os.environ, self.env), mock.patch.object(vm, "now", lambda: vm.when("2027-01-02T00:00:00+00:00")):
            vm.settle({"profile": "testing", "region": "nowhere-1"}, rec)
            self.assertEqual(vm.spent({}, rec), 60)

    @alone
    def test_a_replaced_machine_never_counts_too_little(self):
        rec = {"starts": [{"approval": "a", "at": "2026-12-31T23:50:00+00:00", "ends": "2027-01-01T03:50:00+00:00", "minutes": RESERVE, "open": True}]}
        self.put(self.t + "/aws.json", json.dumps({"activities": [
            {"Description": f"{what} EC2 instance: {i}", "StartTime": f"{at}:00+00:00", "EndTime": f"{at}:59+00:00"} for what, i, at in (
                ("Terminating", "i-2", "2027-01-01T01:04"), ("Launching a new", "i-2", "2027-01-01T00:05"),
                ("Terminating", "i-1", "2026-12-31T23:54"), ("Launching a new", "i-1", "2026-12-31T23:50"))]}))
        with mock.patch.dict(os.environ, self.env), mock.patch.object(vm, "now", lambda: vm.when("2027-01-02T00:00:00+00:00")):
            vm.settle({"profile": "testing", "region": "nowhere-1"}, rec)
            self.assertEqual((vm.spent({}, rec), rec["starts"][0]["minutes"]), (65, 75), "60 of them really used in January")

    @alone
    def test_unknown_use_keeps_the_whole_reservation_and_a_start_that_never_was_costs_nothing(self):
        at = (vm.now() - datetime.timedelta(minutes=30)).isoformat()
        for activities, minutes in (([{"Description": "Launching a new EC2 instance: i-9", "StartTime": vm.now().isoformat()}], RESERVE), ([], 0)):
            rec = {"starts": [{"approval": "a", "at": at, "ends": at, "minutes": RESERVE, "open": True}]}
            self.put(self.t + "/aws.json", json.dumps({"activities": activities}))
            with mock.patch.dict(os.environ, self.env):
                conf = {"profile": "testing", "region": "nowhere-1"}
                self.assertIsNone(vm.settle(conf, rec))
            self.assertEqual((rec["starts"][0]["minutes"], rec["starts"][0]["open"]), (minutes, False))

    # ---------- jobs on it

    def watch(self, since=None):
        """One look by the machine's watcher, as if it was last busy at `since`."""
        code = "import sys, heavy_vm; print(heavy_vm.watch_once('heavy-runner-000-nowhere-1', 'nowhere-1', 30, float(sys.argv[1])))"
        p = subprocess.run([sys.executable, "-c", code, str(since or time.time())], capture_output=True, text=True,
                           env={**self.env, "HEAVY_STATE": self.t + "/aws/state", "PYTHONPATH": os.path.dirname(VM)})
        self.assertEqual(p.returncode, 0, p.stderr)
        return float(p.stdout)

    def busy(self):
        """Fill the box's one slot."""
        p = self.start("--", self.WAIT + "echo box")
        self.running(0)
        return p

    def test_jobs_go_there_only_while_the_queue_is_full_and_down_waits_for_them(self):
        self.assertEqual(self.up()[0], 0)
        self.assertIn("on box", self.run_("--", "true")[2])
        first = self.start("--", self.WAIT + "echo box")
        self.running(1)
        second = self.start("--", self.WAIT + "cat a")
        self.until(lambda: [j for j in self.records(self.t + "/aws/state") if j["state"] == "running"])
        code, _, err = self.run_("vm", "down")
        self.assertEqual((code, self.aws()["desired"]), (1, 1), err)
        self.go()
        out, err = second.communicate(timeout=60)
        self.assertEqual((second.returncode, out), (0, "one\n"), err)
        self.assertIn("on aws", err)
        first.communicate(timeout=60)
        ending = self.start("vm", "down")
        time.sleep(3)
        self.assertEqual((ending.poll(), self.aws()["desired"]), (None, 1), "the result is not in the bucket yet")
        self.watch()
        code, out, err = ending.wait(60), *ending.communicate()
        self.assertEqual((code, self.aws()["desired"], self.hours()[0]["open"]), (0, 0, False), err)

    def there(self, *states):
        """Wait for the AWS machine's one job to be in one of these states."""
        return self.until(lambda: [j for j in self.records(self.t + "/aws/state") if j["state"] in states])

    def test_the_same_command_finds_its_job_wherever_it_runs(self):
        self.assertEqual(self.up()[0], 0)
        cmd = ("--", self.WAIT + "echo run >> " + self.t + "/count")
        here = [self.start(*cmd)]
        self.running(0)                                                # it fills the box, and AWS has room
        here.append(self.start(*cmd))
        self.until(lambda: len(self.records()[0]["tokens"]) == 2)
        there = [self.start("--", self.WAIT + "echo two >> " + self.t + "/count")]
        self.there("running")
        there[0].kill()                                                # like a tool call that timed out
        self.run_("cancel", self.records()[0]["id"])                   # the box is free again, the second job is on AWS
        there.append(self.start("--", self.WAIT + "echo two >> " + self.t + "/count"))
        self.until(lambda: len(self.records(self.t + "/aws/state")[0]["tokens"]) == 2)
        self.go()
        for p in here + there:
            p.communicate(timeout=60)
        self.assertEqual((self.count(), len(self.records()), [p.returncode for p in there]), (1, 1, [-9, 0]))

    def test_a_silent_aws_machine_is_not_taken_for_an_empty_one_or_for_the_box(self):
        self.assertEqual(self.up()[0], 0)
        self.put(self.t + "/aws/down", "")
        code, _, err = self.run_("vm", "down")
        self.assertEqual((code, self.aws()["desired"], "its jobs are unknown" in err), (1, 1, True), err)
        first = self.busy()
        second = self.start("--", "true")
        self.state(1, "waiting")
        self.go()
        first.communicate(timeout=60)
        out, err = second.communicate(timeout=60)
        self.assertEqual((second.returncode, "on box" in err, "unreachable" in err), (0, True, False), err)
        self.assertEqual(self.run_("vm", "down", "--now")[0], 0)

    def test_a_machine_that_is_ending_takes_no_job(self):
        self.put(self.box + "/down", "")
        self.assertEqual(self.up()[0], 0)
        self.watch(time.time() - 9999)
        self.aws(desired=1, instances=["i-1"])                         # AWS has not removed it yet
        code, _, err = self.run_("--", "true")
        self.assertEqual((code, "already ending" in err, "on aws" in err), (0, True, False), err)

    def test_a_broken_aws_command_does_not_stop_the_queue(self):
        code, _, err = self.run_("--", "echo hello")
        self.assertEqual(code, 0, err)
        os.remove(self.t + "/bin/aws")
        path = f"{self.t}/bin:{os.path.dirname(sys.executable)}:/usr/bin:/bin"
        self.assertEqual(self.run_("result", self.records()[0]["id"], PATH=path)[:2], (0, "hello\n"))
        code, out, _ = self.run_("status", PATH=path)
        self.assertEqual((code, "box: 0 of 1" in out), (0, True), out)

    def test_an_unreachable_box_uses_it_and_without_it_says_what_to_ask(self):
        self.put(self.box + "/down", "")
        code, _, err = self.run_("--", "true")
        self.assertEqual(code, 0, err)
        self.assertIn("ask your person whether to start the AWS machine ($0.00 of $6 this month)", err)
        self.assertEqual(self.aws().get("desired", 0), 0)
        self.assertEqual(self.up()[0], 0)
        self.assertIn("box is unreachable, using the AWS machine", self.run_("--", "true")[2])

    def test_ten_minutes_of_waiting_says_what_to_ask(self):
        first = self.busy()
        second = self.start("--", "true", HEAVY_ASK_AFTER="1")
        err = second.stderr.readline()
        while "minutes. To run it sooner" not in err:
            self.assertTrue(err)
            err = second.stderr.readline()
        self.assertIn("$0.00 of $6 this month", err)
        third, begun = self.start("--", "true", HEAVY_ASK_AFTER="3"), time.time()     # the same job, joined when it has waited already
        while "minutes. To run it sooner" not in third.stderr.readline():
            self.assertLess(time.time() - begun, 30)
        self.go()
        third.communicate(timeout=60)
        first.communicate(timeout=60), second.communicate(timeout=60)
        self.assertEqual(self.aws().get("desired", 0), 0)

    def test_results_outlive_the_machine_and_idle_ends_it(self):
        self.put(self.box + "/down", "")
        self.assertEqual(self.up()[0], 0)
        code, _, err = self.run_("--bring", "made", "--", "echo hello; printf 'x\\r\\n\\377' > made; exit 3")
        self.assertEqual(code, 3, err)
        os.remove(self.repo + "/made")
        since = self.watch()
        self.assertEqual(self.aws()["desired"], 1, "it was busy a moment ago")
        job, = self.records(self.t + "/aws/state")
        self.put(f"{self.t}/aws/state/jobs/{job['id']}/job.json", json.dumps({**job, "ended": time.time() - 1900}))
        self.watch(since - 1900)
        self.assertEqual(self.aws()["desired"], 0)
        shutil.rmtree(self.t + "/aws")
        self.aws(instances=[])
        code, out, err = self.run_("result", job["id"])
        with open(self.repo + "/made", "rb") as f:
            self.assertEqual((code, out, f.read()), (3, "hello\n", b"x\r\n\xff"), err)
        self.assertEqual(json.loads(self.run_("result", job["id"], "--json")[1])["machine"], "aws")
        self.assertEqual(self.run_("result", "00000000")[0], 75)

    def test_a_waiting_or_running_job_keeps_it_on(self):
        self.put(self.t + "/aws/state/jobs/00000001/job.json", json.dumps({"id": "00000001", "seq": 1, "state": "running"}))
        self.put(self.t + "/aws.json", json.dumps({"desired": 1}))
        self.watch(time.time() - 9999)
        self.assertEqual(self.aws()["desired"], 1)


@alone
class Gate(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ)
        p.start()
        self.addCleanup(p.stop)
        os.environ.pop("HERDR_PANE_ID", None)                          # the person running these tests may sit in a lane

    def ask(self, cmd, **more):
        return gate.decide({"tool_input": {"command": cmd, "timeout": 5}, "permission_mode": "auto", **more})

    def test_a_start_is_put_to_the_person_with_a_new_yes_each_time(self):
        for cmd in ("heavy.py vm up", "cd /x && python3 ~/Projects/ai-skills/scripts/heavy.py  vm up", "scripts/heavy_vm.py up"):
            a, b = self.ask(cmd), self.ask(cmd)
            self.assertEqual((a["permissionDecision"], a["updatedInput"]["timeout"]), ("ask", 5))
            self.assertRegex(a["updatedInput"]["command"], "^export HEAVY_YES=[0-9a-f]{16}; " + re.escape(cmd))
            self.assertNotEqual(a, b)

    def test_lanes_and_subagents_are_refused(self):
        for more in ({"permission_mode": "bypassPermissions"}, {"permission_mode": "dontAsk"}, {"agent_id": "a"}):
            self.assertEqual(self.ask("heavy.py vm up", **more)["permissionDecision"], "deny")

    def test_a_dispatched_lane_is_refused_whatever_its_mode(self):
        import packet
        claim, task = {"kind": "lane", "status": "dispatched"}, lambda s: {"status": s}
        with tempfile.TemporaryDirectory() as home, mock.patch.dict(os.environ, HOME=home, HERDR_PANE_ID="w1:p1"):
            os.makedirs(home + "/.config/herdr")
            for records, verdict in (([claim], "deny"), ([claim, task("done")], "deny"), ([claim, task("failed")], "deny"),
                                     ([claim, {**claim, "status": "released"}], "ask"), ([task("dispatched")], "deny"), ([task("done")], "ask"),
                                     ([{"kind": "driver", "status": "driver"}], "ask"), ([], "ask"), (["not a record"], "deny")):
                with open(home + "/.config/herdr/concurrency-log.jsonl", "w") as f:
                    f.writelines(json.dumps({**r, "pane_id": "w1:p1", "machine": packet.this_machine()} if isinstance(r, dict) else r) + "\n" for r in records)
                self.assertEqual(self.ask("heavy.py vm up")["permissionDecision"], verdict, records)

    def test_other_commands_pass(self):
        for cmd in ("heavy.py vm status", "heavy.py -- 'heavy.py vm up'", "echo 'heavy.py vm up'", "heavy.py vm down", "cat <<E\nheavy.py vm up\nE"):
            self.assertIsNone(self.ask(cmd), cmd)


def load_tests(loader, tests, _):
    first, rest = unittest.TestSuite(), unittest.TestSuite()
    for case in tests:
        for t in case:
            by_itself = getattr(t, "alone", False) or getattr(getattr(t, t._testMethodName), "alone", False)
            (first if by_itself else rest).addTest(t)
    return unittest.TestSuite([first, side_by_side(rest)])


if __name__ == "__main__":
    unittest.main()
