"""Tests for scripts/plan_map.py (scope 13.4 Task 4.3): the map tab a driver gets when it registers in the Herdr app.

Approach: the fake app of test_herdr_ui.py with the driver's terminal in a space, a home of its own with a plans folder and an
installed mod, and the real dispatch-log.py as the driver calls it. What counts is what the app shows afterwards.
"""
import json
import os
import subprocess
import unittest
import unittest.mock
from pathlib import Path

from _helpers import load, run
from test_herdr_ui import OWN, Base

PM = load("plan_map.py")


def tab(name, content, pane):
    return {"name": name, "root": {"type": "block", "id": pane, "content": content, "size": {"weight": 1}},
            "terminals": [{"terminal": content["terminal"], "pane": pane, "app": None, "status": None}] if "terminal" in content else []}


class Home(Base):
    def setUp(self):
        super().setUp()
        self.repo = Path(self.tmp, "Projects/ai-skills")
        self.folder = self.repo / "plans/90-garden"
        self.folder.mkdir(parents=True)
        (self.repo / "plans/PLANS-INDEX.md").write_text("x")
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.mod = Path(self.tmp, ".config/herdr-app/mods/planmap")
        self.mod.mkdir(parents=True)

    def app(self, *more):
        """The driver's terminal t1 in the first tab of a space, `more` tabs behind it."""
        env = self.world("app")
        env.pop("HERDR_APP_HOME", None)
        self.put(s={"sp1": {"name": "garden", "folder": "/x", "tabs": {f"tb{n}": t for n, t in enumerate([tab("1", {"terminal": "t1"}, "pn1"), *more], 1)}}})
        return {**env, "CLAUDE_CODE_SESSION_ID": "sess-driver"}

    def register(self, env, scope="90", *more, rc=0, cwd=None):
        """The one line on stderr, or "", of a registration; its record is on stdout whatever becomes of the map."""
        p = run("dispatch-log.py", "--scope", scope, "--status", "driver", *more, env=env, cwd=cwd or str(self.repo))
        self.assertEqual(p.returncode, rc, p.stderr)
        if not rc:
            self.assertEqual(json.loads(p.stdout)["scope"], scope)
            self.assertLessEqual(len(p.stderr.splitlines()), 1, p.stderr)
        return p.stderr.strip()

    def tabs(self):
        return [t["name"] for t in self.now()["s"]["sp1"]["tabs"].values()]

    def label(self, t="t1"):
        return self.now()["t"][t]["labels"].get("planmap")

    NAME = "Plan map t1 90-garden"


class Map(Home):
    def test_a_driver_gets_the_label_and_the_map_beside_its_terminal(self):
        env = self.app(tab("90 lanes", {"mod": "toast", "props": {}}, "pn2"))
        self.assertEqual(self.register(env), "")
        self.assertEqual(self.label(), str(self.folder))
        self.assertEqual(self.tabs(), ["1", self.NAME, "90 lanes"])
        made = self.now()["s"]["sp1"]["tabs"]
        self.assertEqual(next(t for t in made.values() if t["name"] == self.NAME)["root"]["content"],
                         {"mod": "planmap", "props": {"driver": "t1", "scope": str(self.folder)}})
        new = [c for c in self.calls("herdr-app") if c[2:3] == ["tab.new"]]
        self.assertEqual((len(new), new[0][-2:]), (1, ["--focus", "false"]))
        self.assertFalse([c for c in self.calls("herdr-app") if c[2:3] == ["tab.select"]])

    def test_a_driver_started_again_gets_no_second_tab(self):
        env = self.app()
        for _ in range(2):
            self.assertEqual(self.register(env), "")
            self.assertEqual(self.tabs(), ["1", self.NAME])
        st = self.now()["s"]                                    # renamed by hand: what it shows still says whose it is
        next(t for t in st["sp1"]["tabs"].values() if t["name"] == self.NAME)["name"] = "my map"
        self.put(s=st)
        self.assertEqual(self.register(env), "")
        self.assertEqual(self.tabs(), ["1", "my map"])

    def test_in_another_terminal_its_map_takes_the_place_of_the_one_whose_driver_is_gone(self):
        old = lambda driver, scope: tab(f"Plan map {driver} x", {"mod": "planmap", "props": {"driver": driver, "scope": scope}}, "pn-" + driver)
        folder = str(self.folder)
        env = self.app(old("t99", folder), old("t98", "/other/91-x"), tab("3", {"terminal": "t5"}, "pn5"), old("t5", folder))
        st = self.now()
        self.put(t={**st["t"], "t5": dict(st["t"]["t1"])})
        self.assertEqual(self.register(env), "")
        self.assertEqual(self.tabs(), ["1", self.NAME, "Plan map t98 x", "3", "Plan map t5 x"])

    def test_nothing_for_whoever_is_no_driver_in_the_app(self):
        env = self.app()
        self.put("t1", labels={"lane": "1"})
        self.assertIn("refused", self.register(env, rc=3))
        self.put("t1", labels={})
        p = run("dispatch-log.py", "--scope", "90", "--task", "driver", "--status", "done", env=env, cwd=str(self.repo))
        self.assertEqual(p.returncode, 0, p.stderr)
        log = os.path.join(self.tmp, "trial.jsonl")
        self.assertEqual(self.register(env, "90", "--log", log), "", "a trial in a log of its own")
        tui = {**{k: v for k, v in env.items() if k not in OWN["app"]}, **OWN["tui"]}
        self.assertEqual(self.register(tui, "90", "--pane", "w1:p1"), "")
        self.assertEqual((self.tabs(), self.label()), (["1"], None))

    def test_a_lane_that_asks_by_hand_gets_none(self):
        env = self.app()
        self.put("t1", labels={"lane": "1"})
        p = run("plan_map.py", "--scope", "90", env=env, cwd=str(self.repo))
        self.assertEqual((p.returncode, "a lane" in p.stderr), (1, True), p.stderr)
        self.assertEqual((self.tabs(), self.label()), (["1"], None))

    def test_what_cannot_be_done_is_one_line_and_the_driver_goes_on(self):
        def no_mod():
            self.mod.rmdir()

        for name, spoil, scope, why, labelled in (
                ("no such scope", lambda: None, "77", "no folder of scope 77", False),
                ("no window", lambda: self.put(window=[1, "", "Error: no Herdr window at /x: No such file or directory (os error 2)"]), "90", "no space", False),
                ("a window that does not answer", lambda: self.put(window=[1, "", "boom\nbang"]), "90", "did not say", False),
                ("in no space", lambda: self.put(s={}), "90", "no space", False),
                ("no label", lambda: self.put(nolabel="planmap"), "90", "label", False),
                ("no tab", lambda: self.put(breaks="tab.new"), "90", "tab.new refused", True),
                ("not moved", lambda: self.put(breaks="tab.move"), "90", "last", True),
                ("no mod", no_mod, "90", "planmap", False)):
            with self.subTest(name=name):
                env = self.app()
                spoil()
                self.assertIn(why, self.register(env, scope))
                self.assertEqual(self.label(), str(self.folder) if labelled else None)
                if self.now()["s"]:
                    self.assertEqual(self.tabs(), ["1", self.NAME] if name == "not moved" else ["1"])
        Path(self.tmp, "hc").write_text("#!/bin/sh\nexit 1\n")
        self.mod.mkdir()
        self.assertTrue(self.register(self.app(), rc=3), "a broken hc cannot say it is no lane: that refusal is the registration's own")

    def test_a_map_that_hangs_does_not_hold_the_driver(self):
        DL = load("dispatch-log.py")
        with unittest.mock.patch.object(DL.subprocess, "run", side_effect=subprocess.TimeoutExpired("x", 60)):
            self.assertIn("no answer", DL.plan_map("90"))


class Folder(Home):
    def find(self, scope, cwd=None):
        with unittest.mock.patch.dict(os.environ, HOME=self.tmp), unittest.mock.patch.object(PM.card_wait.vl, "PROJECTS", os.path.join(self.tmp, "Projects")):
            return PM.scope_folder(scope, str(cwd or self.repo))

    def test_every_way_a_scope_is_named(self):
        here = str(self.folder)
        (self.folder / "plan-1.md").write_text("x")
        for scope in ("90", "90.4", "90-garden", "ai-skills/90", here, here + "/", here + "/plan-1.md", "plans/90-garden", "~/Projects/ai-skills/plans/90-garden"):
            self.assertEqual(self.find(scope), here, scope)
        other = Path(self.tmp, "Projects/garden-tools/plans/91-shed")
        other.mkdir(parents=True)
        (other.parent / "PLANS-INDEX.md").write_text("x")
        subprocess.run(["git", "init", "-q", str(other.parents[1])], check=True)
        self.assertEqual(self.find("91", other.parents[1]), str(other), "a repo that resolve-plans-dir.sh does not know")
        self.assertEqual(self.find("garden-tools/91"), str(other))
        program = self.repo / "plans/big-program/92-pond"
        program.mkdir(parents=True)
        self.assertEqual(self.find("92"), str(program))

    def test_from_a_worktree_it_is_the_main_checkouts(self):
        git = lambda *a: subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=x", "-c", "user.email=x@x", *a], check=True, capture_output=True)
        (self.folder / "progress.md").write_text("x")
        git("add", "-A"), git("commit", "-qm", "x"), git("worktree", "add", "-q", os.path.join(self.tmp, "lane"))
        self.assertEqual(self.find("90", os.path.join(self.tmp, "lane")), str(self.folder))

    def test_what_is_not_known_is_not_guessed(self):
        (self.repo / "plans/90-fence").mkdir()
        (self.repo / "plans/90-garden/92-inner").mkdir()
        (self.repo / "plans/archive/93-old").mkdir(parents=True)
        for scope, why in (("90", "more than one"), ("92", "no folder"), ("93", "no folder"), ("90-hedge", "no folder"), ("elsewhere/90", "no folder"),
                           (self.tmp, "no scope's folder"), (str(self.repo / "plans"), "no scope's folder"), ("adhoc", "no folder")):
            with self.assertRaises(PM.UI.Stop, msg=scope) as got:
                self.find(scope)
            self.assertIn(why, str(got.exception), scope)
        self.assertEqual(self.find("90-garden"), str(self.folder))


if __name__ == "__main__":
    unittest.main()
