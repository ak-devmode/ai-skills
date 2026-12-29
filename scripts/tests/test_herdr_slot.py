"""herdr-slot.py + herdr-grid-gate.py. Approach: a fake herdr server that really splits
rectangles, so a test can close a pane and check that the grid comes back as 3x2."""
import contextlib
import io
import itertools
import json
import os
import tempfile
import unittest
from unittest import mock

from _helpers import load


class Server:
    """The herdr calls the script makes, over in-memory tabs. `run` marks a pane busy."""

    def __init__(self):
        self.ids = itertools.count(1)
        self.tabs, self.panes, self.ran, self.moved = [], {}, [], {}
        self.tab("w1", "main")

    def tab(self, ws, label):
        t = f"{ws}:t{next(self.ids)}"
        self.tabs.append({"tab_id": t, "workspace_id": ws, "label": label})
        return self.pane(t, [0, 0, 300, 80])

    def pane(self, tab, rect):
        p = f"w1:p{next(self.ids)}"
        self.panes[p] = {"pane_id": p, "tab_id": tab, "workspace_id": tab.split(":")[0], "rect": rect,
                         "agent_status": "unknown", "cwd": "/old", "busy": False, "terminal_id": f"term_{p}", "meta": {}}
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

    def sh(self, cmd):
        if cmd[0].endswith("herdr-pane.sh"):
            if cmd[1] == "name":
                self.panes[cmd[2]].update(label=cmd[3], meta={**self.panes[cmd[2]]["meta"], cmd[cmd.index("--source") + 1] if "--source" in cmd else "concurrency": cmd[3]})
                return 0, "", ""
            a1 = self.tab(cmd[cmd.index("--workspace") + 1], cmd[2])
            a3 = self.split(a1, "right", 0.333)
            a5 = self.split(a3, "right", 0.5)
            return 0, " ".join([a1, self.split(a1, "down", .5), a3, self.split(a3, "down", .5),
                                a5, self.split(a5, "down", .5)]), ""
        if cmd[0] != "herdr":
            return 1, "", "unexpected " + cmd[0]
        a = cmd[3:] if cmd[1] == "--machine" else cmd[1:]
        res = {}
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
            self.ran.append(a[3])
        elif a[:2] == ["pane", "rename"]:
            self.panes[a[2]].pop("label", None)
        return 0, json.dumps({"result": res}), ""


class TestSlot(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = mock.patch.dict(os.environ, {"HOME": self.tmp.name, "HERDR_WORKSPACE_ID": "w1"})
        env.start()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(env.stop)
        self.s, self.m = Server(), load("herdr-slot.py")
        self.m.sh = self.s.sh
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
        self.assertEqual(self.s.ran, ["cd '/a b'", "cd ~/Projects/x"])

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
        self.m.sh = lambda cmd: (1, "", "no") if "report-metadata" in cmd else real(cmd)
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


if __name__ == "__main__":
    unittest.main()
