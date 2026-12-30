"""Tests for the plan map (scope 13.4 Task 4.3): the tab a driver gets when /plan registers it in the Herdr app with
`dispatch-log.py --status driver --map FOLDER`; the map itself is App.plan_map in herdr-ui.py.

Approach: the fake app of test_herdr_ui.py with the driver's terminal in a space, a home of its own with a scope's folder and an
installed mod, and the real dispatch-log.py as the driver calls it. What counts is what the app shows afterwards.
"""
import json
import os
import time
import unittest
import unittest.mock
from pathlib import Path

from _helpers import load, run
from test_herdr_ui import OWN, UI, Base


def block(pane, content):
    return {"type": "block", "id": pane, "content": content, "size": {"weight": 1}}


def tab(name, content, pane, *more):
    """A tab with one pane, or with `more` (content, pane) beside it."""
    panes = [(content, pane), *more]
    root = block(pane, content) if not more else {"type": "row", "size": {"weight": 1}, "children": [block(p, c) for c, p in panes]}
    return {"name": name, "root": root, "terminals": [{"terminal": c["terminal"], "pane": p, "app": None, "status": None} for c, p in panes if "terminal" in c]}


class Map(Base):
    NAME = "Plan map t1 90-garden"

    def setUp(self):
        super().setUp()
        self.folder = Path(os.path.realpath(self.tmp), "plans/90-garden")
        self.folder.mkdir(parents=True)
        self.mod = Path(self.tmp, ".config/herdr-app/mods/planmap")
        self.mod.mkdir(parents=True)

    def app(self, *more, before=(), own=None):
        """The driver's terminal t1 in a tab of a space, with tabs before and behind it."""
        env = self.world("app")
        env.pop("HERDR_APP_HOME", None)
        self.put(s={"sp1": {"name": "garden", "folder": "/x", "tabs": {f"tb{n}": t for n, t in enumerate([*before, own or tab("1", {"terminal": "t1"}, "pn1"), *more], 1)}}})
        return {**env, "CLAUDE_CODE_SESSION_ID": "sess-driver"}

    def register(self, env, *more, rc=0, folder=None):
        """The one line on stderr, or "", of a registration; its record is on stdout whatever becomes of the map."""
        p = run("dispatch-log.py", "--scope", "90", "--status", "driver", "--map", str(folder or self.folder), *more, env=env)
        self.assertEqual(p.returncode, rc, p.stderr)
        if not rc:
            self.assertEqual(json.loads(p.stdout)["scope"], "90")
            self.assertLessEqual(len(p.stderr.splitlines()), 1, p.stderr)
        return p.stderr.strip()

    def tabs(self):
        return [t["name"] for t in self.now()["s"]["sp1"]["tabs"].values()]

    def label(self, t="t1"):
        return self.now()["t"][t]["labels"].get("planmap")

    def mapped(self, driver, scope=None):
        return {"mod": "planmap", "props": {"driver": driver, "scope": scope or str(self.folder)}}

    def more(self, **terms):
        """More terminals, each as the driver's own with these changes."""
        st = self.now()["t"]
        self.put(t={**st, **{t: {**st["t1"], **x} for t, x in terms.items()}})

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

    def test_a_retry_puts_a_map_in_its_place(self):                  # 13.4-start-r1-12
        env = self.app(tab("lanes", {"mod": "toast"}, "pn2"))
        self.put(breaks="tab.move")
        self.assertIn("the plan map is there, but", self.register(env))
        self.assertEqual(self.tabs(), ["1", "lanes", self.NAME])
        self.put(breaks="")
        self.assertEqual(self.register(env), "")
        self.assertEqual(self.tabs(), ["1", self.NAME, "lanes"])
        env = self.app(tab("lanes", {"mod": "toast"}, "pn2"), before=[tab("map", self.mapped("t1"), "pn3"), tab("0", {"mod": "toast"}, "pn4")])
        self.assertEqual(self.register(env), "")
        self.assertEqual(self.tabs(), ["0", "1", "map", "lanes"], "also from before its terminal")

    def test_an_answer_that_was_no_move_or_no_label_is_said(self):
        env = self.app(tab("lanes", {"mod": "toast"}, "pn2"))
        self.put(noop="tab.move")
        with unittest.mock.patch.dict(os.environ, env, clear=True), unittest.mock.patch.object(UI, "SHOW_WAIT", 0.3):
            with self.assertRaisesRegex(UI.Stop, "the plan map is there, but .*not beside"):
                UI.App().plan_map(str(self.folder))
            with unittest.mock.patch.object(UI.App, "label_it", lambda *a: None), self.assertRaisesRegex(UI.Stop, "label"):
                self.put("t1", labels={})
                UI.App().plan_map(str(self.folder))

    def test_a_map_is_known_however_its_tab_is_divided(self):       # 13.4-start-r1-11
        for name, env in (("beside a terminal somebody opened", lambda: self.app(tab("x", {"mod": "toast"}, "pn5"), tab("both", self.mapped("t1"), "pn2", ({"terminal": "t7"}, "pn3")))),
                          ("in the driver's own tab", lambda: self.app(own=tab("1", {"terminal": "t1"}, "pn1", (self.mapped("t1"), "pn2"))))):
            with self.subTest(name=name):
                env = env()
                before = self.tabs()
                self.assertEqual(self.register(env), "")
                self.assertEqual(self.tabs(), before, "a person divided it so, and it stays where it is")

    def test_a_map_whose_driver_has_ended_gives_way(self):
        """Gone, finished, or a shell with nothing in it. A map of another scope stays."""
        env = self.app(tab("gone", self.mapped("t99"), "pn2"), tab("other scope", self.mapped("t98", "/other/91-x"), "pn3"),
                       tab("finished", self.mapped("t6"), "pn5"), tab("shell", self.mapped("t7"), "pn6"))
        self.more(t6={"state": "finished"}, t7={})
        self.assertEqual(self.register(env), "")
        self.assertEqual(self.tabs(), ["1", self.NAME, "other scope"])

    def test_a_scope_has_one_map(self):                              # 13.4-start-r2-07
        """Its other driver is at work, or nobody can tell: that map stays and is the only one."""
        for name, driver in (("at work", "t5"), ("odd", "t1;x")):
            for there in (True, False):
                with self.subTest(name=name, there=there):
                    env = self.app(*([tab(name, self.mapped(driver), "pn4")] if there else []))
                    self.more(t5={"prog": "claude", "agent": "claude", "status": "idle"})
                    if not there:
                        self.put(s={**self.now()["s"], "sp2": {"name": "y", "folder": "/y", "tabs": {"tb9": tab(name, self.mapped(driver), "pn9")}}})
                    self.assertIn("has the map of this scope", self.register(env))
                    self.assertEqual((self.tabs(), self.label()), (["1", name] if there else ["1"], None), "with the label the switch would make a second")

    def test_a_folder_has_one_name(self):                            # 13.4-start-r2-08
        env = self.app()
        Path(self.tmp, "link").symlink_to(self.folder.parent)
        for folder in (Path(self.tmp, "link/90-garden"), self.folder):
            self.assertEqual(self.register(env, folder=folder), "")
            self.assertEqual((self.label(), self.tabs()), (str(self.folder), ["1", self.NAME]))
        self.assertEqual(self.now()["s"]["sp1"]["tabs"][next(k for k, t in self.now()["s"]["sp1"]["tabs"].items() if t["name"] == self.NAME)]["root"]["content"],
                         self.mapped("t1"))

    def test_what_the_window_shows_in_the_end_counts(self):          # 13.4-start-r2-09
        for name, state, old, why in (("the old map is still there", {"noop": "pane.close"}, [tab("gone", self.mapped("t99"), "pn2")], "old map"),
                                      ("another mod came up", {"othermod": "toast"}, [], "does not show")):
            with self.subTest(name=name):
                env = self.app(*old)
                self.put(**state)
                with unittest.mock.patch.dict(os.environ, env, clear=True), unittest.mock.patch.object(UI, "SHOW_WAIT", 0.3), \
                        self.assertRaisesRegex(UI.Stop, "the plan map is there, but .*" + why):
                    UI.App().plan_map(str(self.folder))
                self.put(noop="", othermod="")

    def test_a_terminal_beside_an_old_map_stays(self):               # 13.4-start-r1-06
        env = self.app(tab("both", self.mapped("t99"), "pn2", ({"terminal": "t7"}, "pn3")))
        self.more(t7={"prog": "vim"})
        self.assertEqual(self.register(env), "")
        self.assertEqual(self.tabs(), ["1", self.NAME, "both"])
        self.assertIn("t7", self.now()["t"])
        self.assertFalse([c for c in self.calls("herdr-app") if "tab.close" in c], "between the look and a tab.close somebody can open a terminal in it")

    def test_a_map_in_another_space_is_no_reason_for_a_second(self):
        env = self.app()
        st = self.now()["s"]
        self.put(s={**st, "sp2": {"name": "y", "folder": "/y", "tabs": {"tb9": tab("map", self.mapped("t1"), "pn9")}}})
        self.assertIn("another space", self.register(env))
        self.assertEqual(self.tabs(), ["1"])

    def test_nothing_for_whoever_is_no_driver_in_the_app(self):
        env = self.app()
        self.put("t1", labels={"lane": "1"})
        self.assertIn("refused", self.register(env, rc=3))
        self.put("t1", labels={})
        for args in (["--task", "driver", "--status", "done"], ["--task", "x", "--status", "dispatched", "--terminal", "t1"]):
            self.assertEqual(run("dispatch-log.py", "--scope", "90", *args, "--map", str(self.folder), env=env).returncode, 2, "only a registration has a map")
        self.assertEqual(self.register(env, "--log", os.path.join(self.tmp, "trial.jsonl")), "", "a trial in a log of its own")
        tui = {**{k: v for k, v in env.items() if k not in OWN["app"]}, **OWN["tui"]}
        self.assertEqual(self.register(tui, "--pane", "w1:p1"), "")
        self.assertEqual((self.tabs(), self.label()), (["1"], None))

    def test_a_registration_without_a_folder_only_writes_the_log(self):       # 13.4-start-r1-07 to 10, 16, 17
        env = self.app()
        p = run("dispatch-log.py", "--scope", "90", "--status", "driver", env=env)
        self.assertEqual((p.returncode, p.stderr), (0, ""))
        self.assertEqual(self.calls("herdr-app"), [])

    def test_a_take_over_saves_its_turn_and_leaves_the_window_alone(self):
        env, store = self.app(), self.queue()
        p = run("card.py", "take-over", "docs/90", env={**env, "DECISION_QUEUE_URL": store.url})
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(store.scopes["docs/90"]["owner"].rpartition("/")[2], "t1")
        self.assertEqual(len(list(Path(self.tmp, ".local/state/decision-queue/turns").glob("*.json"))), 1)
        self.assertEqual((self.calls("herdr-app"), self.label()), ([], None))

    def test_what_cannot_be_done_is_one_line_and_the_driver_goes_on(self):
        for name, spoil, folder, why, labelled in (
                ("no such folder", lambda: None, self.tmp + "/none", "no folder", False),
                ("no window", lambda: self.put(window=[1, "", "Error: no Herdr window at /x: No such file or directory (os error 2)"]), None, "no space", False),
                ("a window that does not answer", lambda: self.put(window=[1, "", "boom\nbang"]), None, "did not say", False),
                ("in no space", lambda: self.put(s={}), None, "no space", False),
                ("no label", lambda: self.put(nolabel="planmap"), None, "label", False),
                ("no tab", lambda: self.put(breaks="tab.new"), None, "tab.new refused", True),
                ("no mod", self.mod.rmdir, None, "planmap", False)):
            with self.subTest(name=name):
                env = self.app()
                spoil()
                self.assertIn(why, self.register(env, folder=folder))
                self.assertEqual(self.label(), str(self.folder) if labelled else None)
                if self.now()["s"]:
                    self.assertEqual(self.tabs(), ["1"])

    def test_a_map_that_hangs_does_not_hold_the_driver(self):
        """Another program has the lock of the slots and keeps it."""
        DL, env = load("dispatch-log.py"), self.app()
        with unittest.mock.patch.dict(os.environ, env, clear=True), unittest.mock.patch.object(DL, "MAP_WAIT", 1), UI.slots().Lock():
            began = time.time()
            self.assertIn("no plan map: no answer in 1 s", DL.plan_map(str(self.folder)))
            self.assertLess(time.time() - began, 20)


if __name__ == "__main__":
    unittest.main()
