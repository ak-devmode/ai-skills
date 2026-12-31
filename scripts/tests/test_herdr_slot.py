"""herdr-slot.py + herdr-grid-gate.py. Approach: a fake herdr server that really splits
rectangles, so a test can close a pane and check that the grid comes back as 3x2."""
import contextlib
import io
import itertools
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from _helpers import far_machine, load, run, script


class Server:
    """The herdr calls the script makes, over in-memory tabs. `run` marks a pane busy."""

    def __init__(self):
        self.ids = itertools.count(1)
        self.tabs, self.panes, self.ran, self.moved, self.gone, self.screen = [], {}, [], {}, set(), ""
        self.machines, self.sshed, self.during = [{"id": "m1", "label": "homelab2026", "target": "homelab2026"}], [], {}
        self.app = 0, '{"terminals": []}', ""                   # what hc answers
        self.tab("w1", "main")

    def tab(self, ws, label):
        t = f"{ws}:t{next(self.ids)}"
        self.tabs.append({"tab_id": t, "workspace_id": ws, "label": label})
        return self.pane(t, [0, 0, 300, 80])

    def pane(self, tab, rect):
        p = f"w1:p{next(self.ids)}"
        self.panes[p] = {"pane_id": p, "tab_id": tab, "workspace_id": tab.split(":")[0], "rect": rect,
                         "agent_status": "unknown", "agent_session": {"value": "s"}, "revision": 1, "cwd": "/old", "foreground_cwd": "/old", "busy": False, "terminal_id": f"term_{p}", "meta": {}}
        return p

    def split(self, pane, direction, ratio):
        x, y, w, h = self.panes[pane]["rect"]
        if direction == "right":
            keep = round(w * ratio)
            self.panes[pane]["rect"], new = [x, y, keep, h], [x + keep, y, w - keep, h]
        else:
            keep = round(h * ratio)
            self.panes[pane]["rect"], new = [x, y, w, keep], [x, y + keep, w, h - keep]
        return self.pane(self.panes[pane]["tab_id"], new)

    def close(self, pane):
        """The neighbour above or below grows into the hole, as herdr does."""
        x, y, w, h = self.panes.pop(pane)["rect"]
        for p in self.panes.values():
            r = p["rect"]
            if r[0] == x and r[2] == w and r[1] in (y + h, y - r[3]):
                p["rect"] = [x, min(y, r[1]), w, h + r[3]]
                return

    def sh(self, cmd, timeout=None):
        if cmd[0].endswith("herdr-pane.sh"):
            if cmd[1] == "name":
                self.panes[cmd[2]].update(label=cmd[3], meta={**self.panes[cmd[2]]["meta"], cmd[cmd.index("--source") + 1] if "--source" in cmd else "concurrency": cmd[3]})
                return 0, "", ""
            a1 = self.tab(cmd[cmd.index("--workspace") + 1], cmd[2])
            a3 = self.split(a1, "right", 0.333)
            a5 = self.split(a3, "right", 0.5)
            return 0, " ".join([a1, self.split(a1, "down", .5), a3, self.split(a3, "down", .5),
                                a5, self.split(a5, "down", .5)]), ""
        if cmd[0] == "ssh":
            self.sshed.append(cmd[-2])
            for p in self.panes.values():
                p.update(busy=False, agent=None)
            return 0, "", ""
        if cmd[0] == "hc":
            return self.app
        if cmd[0] != "herdr":
            return 1, "", "unexpected " + cmd[0]
        a = cmd[3:] if cmd[1] == "--machine" else cmd[1:]
        res = {}
        if a[:2] in map(list, self.during):                     # what somebody else does while this call is made
            self.during.pop(tuple(a[:2]))(a[2])
        if a[:2] == ["machine", "list"]:
            return 0, json.dumps(self.machines), ""
        if a[:2] == ["tab", "list"]:
            res = {"tabs": self.tabs}
        elif a[:2] == ["pane", "list"]:
            res = {"panes": list(self.panes.values())}
        elif a[:2] == ["workspace", "list"]:
            res = {"workspaces": [{"workspace_id": "w1", "label": "Iris"}]}
        elif a[:2] == ["pane", "get"]:
            p = self.moved.get(a[2], a[2])
            if p not in self.panes:
                return 1, "", "pane_not_found"
            res = {"pane": self.panes[p]}
        elif a[:2] == ["pane", "report-metadata"]:
            if "--clear-display-agent" in a:
                self.panes[a[2]]["meta"].pop(a[a.index("--source") + 1], None)
        elif a[:2] == ["pane", "layout"]:
            tab = self.panes[a[3]]["tab_id"]
            res = {"layout": {"panes": [{"pane_id": p["pane_id"], "rect": dict(zip(("x", "y", "width", "height"), p["rect"]))}
                                        for p in self.panes.values() if p["tab_id"] == tab]}}
        elif a[:2] == ["pane", "process-info"]:
            busy = self.panes[a[3]]["busy"]
            res = {"process_info": {"shell_pid": 1, "foreground_processes": [
                {"pid": 2, "name": "node"} if busy else {"pid": 1, "name": "-zsh"}]}}
        elif a[:2] == ["pane", "split"]:
            res = {"pane": {"pane_id": self.split(a[2], a[4], float(a[6]))}}
        elif a[:2] == ["pane", "run"]:
            folder, said = re.fullmatch(r'(cd .+) && echo "in-folder"-(\w+)', a[3]).groups()
            self.ran.append(folder)
            self.screen += a[3] + "\n" + ("no such folder" if folder in self.gone else "in-folder-" + said) + "\n"
        elif a[:2] == ["pane", "read"]:
            return 0, self.screen, ""
        elif a[:2] == ["pane", "rename"]:
            self.panes[a[2]].pop("label", None)
        return 0, json.dumps({"result": res}), ""


class TestSlot(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        path = far_machine(self.tmp.name, "homelab2026") + os.pathsep + os.environ["PATH"]
        env = mock.patch.dict(os.environ, {"HOME": self.tmp.name, "HERDR_WORKSPACE_ID": "w1", "PATH": path})
        env.start()
        with open(path.split(os.pathsep)[0] + "/hostname", "w") as f:      # wherever this runs, homelab2026 included
            f.write("#!/bin/sh\necho ak-mba2025\n")
        os.chmod(f.name, 0o755)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(env.stop)
        self.s, self.m = Server(), load("herdr-slot.py")
        self.m.sh = self.s.sh
        real = self.m.herdr_ui

        def ui():
            """How a pane is emptied, once it may be: test_close_check.py has whether it may."""
            mod = real()
            mod.Ui.unfinished = lambda *a, **k: []
            return mod
        self.m.herdr_ui = ui
        host = mock.patch.object(self.m.socket, "gethostname", return_value="ak-mba2025.local")
        host.start()
        self.addCleanup(host.stop)

    def go(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = self.m.main(list(argv))
        return rc, out.getvalue().strip(), err.getvalue()

    def claim(self, *extra, status="idle"):
        rc, out, err = self.go("claim", "--scope", "9", *extra)
        if rc == 0:
            self.s.panes[out.split()[0]].update(agent="claude", agent_status=status, busy=True)
            self.m.write_claims({})
        return rc, out, err

    def log(self, home=""):
        path = os.path.join(self.tmp.name, home, ".config/herdr/concurrency-log.jsonl")
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return [json.loads(x) for x in f]

    def grid(self, label="9 lanes"):
        tab = next(t["tab_id"] for t in self.s.tabs if t["label"] == label)
        return sorted(tuple(p["rect"]) for p in self.s.panes.values() if p["tab_id"] == tab)

    def test_seventh_opens_a_second_grid(self):
        got = [self.claim()[1].split(" ", 1)[1] for _ in range(8)]
        self.assertEqual(got, [f"a{i} 9 lanes" for i in range(1, 7)] + ["a1 9 lanes 2", "a2 9 lanes 2"])
        self.assertEqual(len(self.grid()), 6)

    def test_closed_pane_is_refilled_before_the_next_tab(self):
        panes = [self.claim()[1].split()[0] for _ in range(7)]
        before = self.grid()
        for i in (2, 5):  # a top and a bottom pane
            self.s.close(panes[i])
            _, out, _ = self.claim()
            self.assertTrue(out.endswith(" 9 lanes"), out)
            self.assertEqual(self.grid(), before)

    def test_single_leftover_pane_is_rebuilt(self):
        first = self.claim()[1].split()[0]
        tab = self.s.panes[first]["tab_id"]
        for p in [p for p, v in self.s.panes.items() if v["tab_id"] == tab and p != first]:
            del self.s.panes[p]
        self.s.panes[first]["rect"] = [0, 0, 300, 80]
        self.claim()
        self.assertEqual(len({r[0] for r in self.grid()}), 3)
        self.assertEqual(len(self.grid()), 6)

    def test_claim_in_flight_is_not_handed_out_twice(self):
        a, b = (self.go("claim", "--scope", "9")[1].split()[0] for _ in range(2))
        self.assertNotEqual(a, b)

    def test_limit_warns_then_asks_and_helper_is_never_refused(self):
        rcs = [self.claim(status="working") for _ in range(8)]
        self.assertEqual([r[0] for r in rcs], [0] * 8)
        self.assertEqual(["warning" in r[2] for r in rcs], [False] * 6 + [True] * 2)
        self.assertEqual(self.claim(status="working")[0], 4)
        self.assertEqual(self.go("helper")[0], 0)
        self.assertEqual(self.claim("--over", status="working")[0], 0)

    def test_status_says_the_count_or_that_it_is_not_known(self):
        for got, rc, says in (((3, ""), 0, "3 working on "), ((3, "hc: timed out"), 1, "is not known (hc: timed out)")):
            with mock.patch.object(self.m, "working", lambda *a: got):
                code, out, err = self.go("status")
            self.assertEqual(code, rc, out + err)
            self.assertIn(says, "\n" + out + err)
            self.assertEqual("\n3 working on" in "\n" + out, not rc, out)

    def test_idle_agents_do_not_count(self):
        self.assertTrue(all(self.claim()[0] == 0 for _ in range(12)))

    def test_no_limit_on_another_machine(self):
        for _ in range(9):
            rc, _, err = self.claim("--machine", "homelab2026", "--workspace", "w1", status="working")
            self.assertEqual((rc, err), (0, ""))

    def test_helper_from_a_lane_stays_in_its_grid(self):
        lane = self.claim()[1].split()[0]
        with mock.patch.dict(os.environ, {"HERDR_PANE_ID": lane}):
            rc, pane, _ = self.go("helper", "--name", "x review")
        self.assertEqual(rc, 0)
        self.assertEqual(self.s.panes[pane]["tab_id"], self.s.panes[lane]["tab_id"])
        self.assertEqual(self.s.panes[pane]["label"], "x review")

    def test_helper_from_the_main_tab_never_splits_it(self):
        main = next(iter(self.s.panes))
        with mock.patch.dict(os.environ, {"HERDR_PANE_ID": main}):
            pane = self.go("helper")[1]
        self.assertNotEqual(self.s.panes[pane]["tab_id"], self.s.panes[main]["tab_id"])
        self.assertEqual(self.s.panes[main]["rect"], [0, 0, 300, 80])
        self.assertIn("Iris lanes", [t["label"] for t in self.s.tabs])

    def test_reused_pane_gets_the_new_folder(self):
        self.claim("--cwd", "/x")
        self.claim("--cwd", "/a b")
        self.claim("--machine", "homelab2026", "--workspace", "w1", "--cwd", "~/Projects/x")
        self.assertEqual(self.s.ran, ["cd /x", "cd '/a b'", "cd ~/Projects/x"])
        self.go("claim", "--scope", "9", "--cwd", "here")
        self.assertEqual(self.s.ran[-1], "cd " + os.path.abspath("here"), "the pane's shell is somewhere else")
        self.assertIn("whole path", self.go("claim", "--machine", "homelab2026", "--workspace", "w1", "--cwd", "here")[2])

    def test_a_pane_that_did_not_get_into_its_folder_is_not_handed_out(self):
        self.s.gone.add("cd /gone")
        with mock.patch.object(self.m, "herdr_ui", lambda real=self.m.herdr_ui: mock.patch.object(ui := real(), "FOLDER_WAIT", 0).start() or ui):
            for cmd in ("claim", "helper"):
                rc, out, err = self.go(cmd, "--cwd", "/gone")
                self.assertEqual((rc, out, "did not get into /gone" in err), (1, "", True), err)
        self.assertEqual((self.m.read_claims(), self.log()), ({}, []), "it is free for the next claim, and no lane")

    def test_every_pane_is_recorded_as_a_lane_until_it_is_freed(self):
        driver = lambda: run("dispatch-log.py", "--scope", "9", "--status", "driver", "--pane", lane,
                             env={**os.environ, "HERDR_PANE_ID": lane, "CLAUDE_CODE_SESSION_ID": "s1"}).returncode
        for cmd in ("claim", "helper"):
            lane = self.go(cmd, "--scope", "9", "--name", "t review", "--cwd", "/x")[1].split()[0]
            r = self.log()[-1]
            self.assertEqual((r["pane_id"], r["task"], r["scope"], r["worktree"], r["status"]), (lane, "t review", "9", "/x", "dispatched"))
            self.assertEqual(driver(), 3, "a lane may not register")
            run("dispatch-log.py", "--scope", "9", "--task", "t", "--pane", lane, "--status", "dispatched")     # /concurrency step 2
            self.assertEqual(driver(), 3, "nor after the dispatching skill's own record")
            run("dispatch-log.py", "--scope", "9", "--task", "t", "--pane", lane, "--status", "done")
            self.assertEqual(driver(), 3, "nor once its task is done: the agent is still there")
            self.assertEqual(self.go("free", lane)[0], 0)
            self.assertEqual(self.log()[-1]["status"], "released")
            self.assertEqual(driver(), 0, "a driver started later in the same pane can")

    def test_the_record_is_on_the_panes_own_machine(self):
        at = ("--machine", "homelab2026")
        lane = self.go("claim", *at, "--workspace", "w1", "--name", "t", "--cwd", "~/x")[1].split()[0]
        self.assertEqual(self.go("free", lane, *at)[0], 0)
        self.assertEqual([(r["pane_id"], r["status"], r["machine"]) for r in self.log("homelab2026")],
                         [(lane, "dispatched", "homelab2026"), (lane, "released", "homelab2026")])
        self.assertEqual(self.log(), [])

    def test_a_lanes_pane_is_handed_out_again_only_when_freed(self):
        """However long ago it was claimed: its caller has yet to launch something there, or what ran there has ended."""
        def claims(n, *at):
            got = []
            os.makedirs(self.m.state_dir(), exist_ok=True)
            for _ in range(n):
                self.m.write_claims({})                               # as after CLAIM_S
                got.append(self.go("claim", "--scope", "9", *at)[1].split()[0])
            return got
        for at in ((), ("--machine", "homelab2026", "--workspace", "w1")):
            with self.subTest(at=at):
                got = claims(7, *at)
                self.assertEqual(len(set(got)), 7, got)
                self.m.write_claims({})
                self.assertRegex(self.go("status", *at[:2])[1], got[0] + r" +in use")
                self.assertEqual(self.go("free", got[0], *at[:2])[0], 0)
                self.assertRegex(self.go("status", *at[:2])[1], got[0] + r" +free")
                self.assertEqual(claims(1, *at), got[:1])
            for p in self.s.panes.values():
                p.update(busy=True)

    def test_one_claim_reads_the_records_once(self):
        """Over ssh each reading costs a connection, and there may be many panes to ask about."""
        at, asked = ("claim", "--scope", "9", "--machine", "homelab2026", "--workspace", "w1"), []
        for _ in range(3):
            self.go(*at)
        ui = self.m.herdr_ui()
        with mock.patch.object(self.m, "herdr_ui", return_value=ui), \
                mock.patch.object(ui, "on_log", lambda ssh, fn, real=ui.on_log, **kw: asked.append(fn) or real(ssh, fn, **kw)):
            self.assertEqual(self.go(*at)[0], 0)
        self.assertEqual(asked, ["op_open_lanes", "op_lane"])

    def test_no_pane_while_the_records_cannot_be_read(self):
        path = os.path.join(self.tmp.name, ".config/herdr/concurrency-log.jsonl")
        self.claim()
        before = len(self.s.panes)
        for bad in ("{not json\n", "7\n"):
            with open(path, "a") as f:
                f.write(bad)
            for cmd in ("claim", "helper"):
                rc, out, err = self.go(cmd, "--scope", "9")
                self.assertEqual((rc, out, "unreadable" in err), (1, "", True), err)
            self.assertEqual((len(self.s.panes), self.go("status")[0]), (before, 1), "none is made, and none is called free")

    def test_no_record_no_pane(self):
        path = os.path.join(self.tmp.name, ".config/herdr/concurrency-log.jsonl")
        os.makedirs(os.path.dirname(path))
        os.symlink("/gone/log", path)                         # it has no records, and nothing can be written there
        rc, out, err = self.go("claim", "--name", "t")
        self.assertEqual((rc, out, "not handed out" in err), (1, "", True), err)
        self.assertEqual(self.m.read_claims(), {})
        os.remove(path)
        lane = self.go("claim", "--name", "t")[1].split()[0]
        os.rename(path, path + ".old")
        os.makedirs(path)
        rc, out, err = self.go("free", lane)
        self.assertEqual((rc, out, "still a lane's" in err), (1, "", True), err)
        self.assertTrue(self.m.read_claims(), "a slot that is still a lane's stays claimed")

    def test_no_slot_on_a_machine_with_an_old_clone(self):
        git = lambda *a: subprocess.run(["git", "-C", self.tmp.name + "/seed", "-c", "user.name=t", "-c", "user.email=t@example.com", *a], check=True, capture_output=True)
        git("commit", "-q", "--allow-empty", "-m", "two")
        git("push", "-q", "origin", "HEAD:main")
        rc, out, err = self.go("claim", "--machine", "homelab2026", "--workspace", "w1")
        self.assertEqual((rc, out, "is behind" in err), (1, "", True), err)
        self.assertEqual(len(self.s.panes), 1, "no tab was opened for it")
        self.assertEqual(self.go("claim")[0], 0)

    def test_a_machine_whose_ssh_name_is_another(self):
        self.s.machines = [{"id": "m1", "label": "big", "target": "homelab2026"}]
        lane = self.claim("--machine", "big", "--workspace", "w1", "--name", "t")[1].split()[0]
        self.assertEqual(self.go("free", lane, "--machine", "big")[0], 0)
        self.assertEqual((self.s.sshed, [r["status"] for r in self.log("homelab2026")]), (["homelab2026"], ["dispatched", "released"]))

    def test_a_machine_reached_with_a_login_and_a_port(self):
        self.s.machines = [{"id": "m1", "label": "big", "target": "alex@homelab2026:2222"}]
        rc, out, err = self.claim("--machine", "big", "--workspace", "w1")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.go("free", out.split()[0], "--machine", "big")[0], 0)
        self.assertEqual((self.s.sshed, [r["status"] for r in self.log("homelab2026")]), (["ssh://alex@homelab2026:2222"], ["dispatched", "released"]))

    def test_a_machine_named_almost_like_this_one_is_another(self):
        """Its lanes are recorded there, and what runs in them is ended there: the same process id here is somebody else's."""
        name = "ak-mba2025.example.net"
        at = ("--machine", name, "--workspace", "w1")
        rc, _, err = self.go("claim", "--scope", "9", *at)
        self.assertEqual((rc, "is not one machine" in err, len(self.s.panes)), (1, True, 1), err)
        self.s.machines = [{"id": "m1", "label": name, "target": "homelab2026"}]
        lane = self.claim(*at)[1].split()[0]
        self.assertEqual([len(self.log(x)) for x in ("homelab2026", "")], [1, 0])
        with mock.patch.object(self.m.os, "kill", side_effect=AssertionError("ended a process of this machine")):
            self.assertEqual(self.go("free", lane, "--machine", name)[0], 0)
        self.assertEqual(self.s.sshed, ["homelab2026"])

    def test_two_names_of_one_machine_share_its_locks_and_claims(self):
        self.s.machines = [{"id": "m1", "label": "Big", "target": "homelab2026"}]
        at = lambda name: ("claim", "--scope", "9", "--machine", name, "--workspace", "w1")
        lane, other = (self.go(*at(name))[1].split()[0] for name in ("m1", "big"))
        self.assertNotEqual(lane, other)
        self.assertEqual({k.partition(":")[0] for k in self.m.read_claims()}, {"homelab2026"})
        with self.m.PaneLock(self.m.Herdr("m1"), lane):
            rc, _, err = self.go("free", lane, "--machine", "BIG")
        self.assertEqual((rc, "claimed or freed by someone else" in err), (1, True), err)
        self.s.machines[0]["target"] = "alex@homelab2026:2222"
        self.assertEqual((self.m.Herdr("m1").host, self.m.Herdr().host), ("homelab2026", "ak-mba2025"))

    def test_a_claim_beside_a_free_takes_another_pane(self):
        """`free` has emptied the pane and has yet to release it: a lane claimed there now would be released with the last one."""
        lane = self.claim("--name", "t")[1].split()[0]
        self.s.panes[lane].update(busy=False, agent=None)
        got = []

        def another(pane):
            self.m.write_claims({})                                   # its own claim is older than CLAIM_S by now
            got.append(self.go("claim", "--scope", "9", "--name", "u")[1].split()[0])
        self.s.during = {("pane", "report-metadata"): another}
        self.assertEqual(self.go("free", lane)[0], 0)
        self.assertNotEqual(got[0], lane)
        self.assertEqual({p: [r["status"] for r in self.log() if r["pane_id"] == p][-1] for p in (lane, got[0])}, {lane: "released", got[0]: "dispatched"})

    def test_a_claim_that_takes_long_keeps_its_pane(self):
        got = []

        def others(pane):
            self.m.write_claims({})                                   # as after CLAIM_S
            got.append(self.go("free", pane))
            got.append(self.go("claim", "--name", "u")[1].split()[0])
        self.s.during = {("pane", "run"): others}
        lane = self.go("claim", "--name", "t")[1].split()[0]
        self.assertEqual((got[0][0], "someone else" in got[0][2]), (1, True), got[0])
        self.assertNotEqual(got[1], lane)
        self.assertEqual({r["pane_id"]: r["status"] for r in self.log()}, {lane: "dispatched", got[1]: "dispatched"})

    def test_free_refuses_main_tab_and_working_agents(self):
        self.assertEqual(self.go("free", next(iter(self.s.panes)))[0], 1)
        lane = self.claim(status="working")[1].split()[0]
        with mock.patch.object(self.m.os, "kill") as kill:
            self.assertEqual(self.go("free", lane)[0], 1)
            kill.assert_not_called()

    def test_free_keeps_the_pane(self):
        lane = self.claim("--name", "t")[1].split()[0]
        self.s.panes[lane]["meta"]["port"] = "old"                      # a name given before 13.1
        done = lambda *_: self.s.panes[lane].update(busy=False, agent=None)
        with mock.patch.object(self.m.os, "kill", side_effect=done), mock.patch.object(self.m.time, "sleep"):
            self.assertEqual(self.go("free", lane)[0], 0)
        self.assertIn(lane, self.s.panes)
        self.assertNotIn("label", self.s.panes[lane])
        self.assertEqual(self.s.panes[lane]["meta"], {})
        self.assertEqual(self.claim()[1].split()[0], lane)


    def test_a_label_that_does_not_clear_is_an_error(self):
        lane = self.claim("--name", "t")[1].split()[0]
        self.s.panes[lane].update(busy=False, agent=None)
        self.m.write_claims({f"{self.m.Herdr().host}:{lane}": self.m.time.time()})
        real = self.s.sh
        self.m.sh = lambda cmd, **k: (1, "", "no") if "report-metadata" in cmd else real(cmd)
        rc, out, err = self.go("free", lane)
        self.assertEqual((rc, out, "report-metadata failed" in err), (1, "", True), err)
        self.assertTrue(self.m.read_claims(), "the slot is still claimed")
        self.m.sh = real
        self.assertEqual(self.go("free", lane)[0], 0, "and can be freed again")

    def test_never_frees_its_own_pane(self):
        lane = self.claim("--name", "t")[1].split()[0]
        self.s.moved["w8:p1"] = lane                                  # this pane before it was moved here
        with mock.patch.object(self.m.os, "kill", side_effect=AssertionError("killed itself")):
            for own, extra in ((lane, []), (lane, ["--machine", self.m.socket.gethostname().split(".")[0]]), ("w8:p1", [])):
                with mock.patch.dict(os.environ, HERDR_PANE_ID=own):
                    rc, _, err = self.go("free", lane, "--force", *extra)
                self.assertEqual((rc, "own pane" in err), (1, True), (own, extra, err))


class TestGate(unittest.TestCase):
    def test_decisions(self):
        d = load("herdr-grid-gate.py").decide
        for cmd in ("herdr pane split w1:p1 --direction right", "X=1 herdr --machine homelab2026 tab create --label x",
                    "ws=$(herdr workspace create --label x)", "cd /x && herdr  pane  split --current",
                    "for i in 1 2; do herdr pane split; done", "/opt/homebrew/bin/herdr tab create", "a=\"$(herdr tab create)\""):
            self.assertIn("herdr-slot.py", d(cmd) or "", cmd)
        for cmd in ("herdr pane list", "herdr worktree create --cwd x", "herdr pane split --help",
                    "git commit -m 'no herdr pane split'", "grep -rn \"herdr pane split\" .", "cat > f <<'E'\nherdr pane split\nE",
                    "~/Projects/ai-skills/scripts/herdr-pane.sh grid x", "herdr pane run w1:p1 'ls'"):
            self.assertIsNone(d(cmd), cmd)
        for cmd in ("herdr pane close w1:p2", "herdr --machine homelab2026 workspace close w3", "cd /x && hc kill t9", "hc rm --json t9", "x=$(hc --json kill t9)",
                    "herdr-app do space.close --id sp1", "herdr-app do pane.close --pane pn1", "~/Projects/ai-skills/scripts/herdr-ui.py terminal pane close w1:p2",
                    "herdr-ui.py --ui tui terminal --machine box pane close w1:p2", "herdr tab close w1:t3", "herdr pane close w1:p2; ls --help",
                    "herdr --session side pane close w1:p2", "herdr --session=side --machine box tab close w1:t3",
                    "herdr pane close --help; hc kill t9"):
            self.assertIn("herdr-ui.py close", d(cmd) or "", cmd)
        for cmd in ("herdr-ui.py close t9", "herdr-slot.py free w1:p2", "herdr pane close --help", "hc get t9", "docker rm -fv x", "echo 'hc kill t9'", "herdr-app do pane.rename --pane x"):
            self.assertIsNone(d(cmd), cmd)

    def test_what_cannot_be_read_may_split_but_not_close(self):
        for text, refused in (('{"tool_input": {"command": "herdr pane close w1:p2"', True), ('{"tool_input": {"command": "herdr pane split"', False),
                              ('{"tool_input": "hc kill t9"}', True), ("", False)):
            p = subprocess.run([sys.executable, script("herdr-grid-gate.py")], input=text, capture_output=True, text=True)
            self.assertEqual((p.returncode, '"deny"' in p.stdout), (0, refused), text)


if __name__ == "__main__":
    unittest.main()
