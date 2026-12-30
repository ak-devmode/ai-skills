"""Tests for whether a terminal may be closed (scope 13.3 Task 3.9): scripts/close_check.py and the ownership rules of
herdr-ui.py `finished`, `close` and `close-self`, and herdr-slot.py `free`.

Approach: World (test_herdr_ui.py, beside CloseFinished, the acceptance itself) makes one finished lane that may be closed; each
test here spoils one thing and must see the refusal, its reason, and the terminal still there.
"""
import json
import os
import subprocess
import time
import unittest
import unittest.mock
from pathlib import Path

from _helpers import far_machine, load, run
from test_herdr_ui import UI, World, git

CC = load("close_check.py")
KINDS = ("app", "tui")


class Lanes(World):
    def test_no_queue_is_a_no(self):
        env, lane = self.finished("app")
        self.refused({k: v for k, v in env.items() if k != "DECISION_QUEUE_URL"}, lane, "no queue is set", "--force")

    def test_a_lane_that_is_not_finished_closes_only_by_force(self):
        done, back = ".cache/lanes/9/fix-a.done", ".cache/lane-briefs/9/handback-fix-a.md"
        old = lambda path: os.utime(Path(self.tmp, path), (1, 1))
        cases = [("no signal", lambda: Path(self.tmp, done).unlink(), "no done signal"), ("no hand-back", lambda: Path(self.tmp, back).unlink(), "no hand-back"),
                 ("an empty one", lambda: Path(self.tmp, back).write_text(""), "no hand-back"),
                 ("it failed", lambda: Path(self.tmp, done).write_text("exit=1 stuck\n"), "exit=1"),
                 ("a signal of an earlier lane", lambda: old(done), "older than this lane"), ("its hand-back too", lambda: old(back), "older than this lane"),
                 ("background work", lambda: self.put(self.at, screen="> \n  2 shells still running"), "left running")]
        for name, act, reason in cases:
            with self.subTest(name=name):
                env, self.at = self.finished("app")
                if name == "background work" and not load("lane-signal.py").waiting_on_shells("> \n  2 shells still running"):
                    self.fail("the sample screen is not what lane-signal.py looks for")
                act()
                self.refused(env, self.at, reason)
                self.ui(env, "close", self.at, "--force")
                self.assertNotIn(self.at, self.now()["t"])

    def test_the_handback_may_be_elsewhere(self):
        env, lane = self.finished("app")
        Path(self.tmp, ".cache/lane-briefs/9/handback-fix-a.md").unlink()
        Path(self.tmp, "other.md").write_text("x")
        self.refused(env, lane, "no hand-back")
        self.ui(env, "close", lane, "--handback", os.path.join(self.tmp, "other.md"))

    def test_only_its_own_driver(self):
        env, lane = self.finished("tui")
        self.refused({**env, "CLAUDE_CODE_SESSION_ID": "sess-other"}, lane, "only its driver")
        env, lane = self.finished("tui")
        self.assertEqual(run("dispatch-log.py", "--scope", "8", "--task", "driver", "--status", "driver", "--pane", "w1:p1", env=env).returncode, 0)
        log = Path(self.tmp, ".config/herdr/concurrency-log.jsonl")
        self.assertIn("does not drive", self.ui(env, "close", lane, "--force", rc=1))
        self.assertEqual(json.loads(log.read_text().splitlines()[-1])["kind"], "driver", "nothing was released")
        env, lane = self.finished("app")
        self.put("t1", labels={"lane": "1"})                                                    # the caller is itself a lane
        self.refused(env, lane, "only its driver", "--force")
        env, lane = self.finished("app")
        self.put(lane, labels={**self.now(lane)["labels"], "driver": "ak-mba2025/t55"})          # made by another driver
        self.refused(env, lane, "does not drive", "--force")

    def test_a_terminal_no_lane_has_is_left_alone(self):
        env, lane = self.finished("app")
        self.put("t1", x=1)
        st = self.now()
        st["t"]["t44"] = {**st["t"]["t1"], "agent": None, "prog": ""}
        Path(self.state).write_text(json.dumps(st))
        self.assertIn("no lane in the dispatch log", self.ui(env, "close", "t44", "--force", rc=1))
        self.assertIn("t44", self.now()["t"])

    def test_a_lane_on_another_machine_is_judged_there(self):
        far_machine(self.tmp)
        env = self.finished("app")[0]
        there = Path(self.tmp, "box", "work")
        there.mkdir()
        git(there, "init", "-q")
        git(there, "commit", "-q", "--allow-empty", "-m", "x")
        lane = self.ui(env, "--machine", "box", "start", "far-a", "--scope", "9", "--cwd", str(there), "--", "claude")
        self.put(lane, status="idle", cwd=str(there))
        self.assertIn("no done signal", self.ui(env, "close", lane, rc=1))
        self.done("9", "far-a", home="box")
        (there / "f").write_text("x")
        self.assertIn("uncommitted work", self.ui(env, "close", lane, "--force", rc=1))
        (there / "f").unlink()
        self.ui(env, "close", lane)
        self.assertNotIn(lane, self.now()["t"])


class LeftBehind(World):
    """Each of these keeps a lane open, with --force too."""

    def left(self, kind, half):
        def dirt(lane): (self.repo / "new.txt").write_text("x")
        def staged(lane): dirt(lane), git(self.repo, "add", ".")
        def elsewhere(lane):
            other = Path(self.tmp, "other-" + os.urandom(4).hex())
            other.mkdir(), git(other, "init", "-q"), (other / "f").write_text("x")
            self.put(lane, cwd=str(other))
        def broken(lane): (self.repo / ".git" / "HEAD").write_text("nonsense")
        def packet(lane):
            box = self.repo / ".decision-queue" / "outbox"
            box.mkdir(parents=True), (self.repo / ".git/info").mkdir(exist_ok=True), (self.repo / ".git/info/exclude").write_text(".decision-queue\n")
            (box / "pk-1.json").write_text("{}"), (box / "pk-1.state.json").write_text('{"status": "open"}')
        def badpacket(lane): packet(lane), (self.repo / ".decision-queue/outbox/pk-1.state.json").write_text("{")
        def held(name, text):
            def act(lane):
                box = Path(self.tmp, ".local/state/decision-queue", name)
                box.mkdir(parents=True, exist_ok=True)
                (box / "1.json").write_text(text or json.dumps({"by": "AK-MBA2025/" + lane}))
            return act
        def asks(**more): return lambda lane: self.card(**more, owner="ak-mba2025/" + lane)
        cases = [("an untracked file", dirt, "uncommitted work"), ("a staged file", staged, "uncommitted work"),
                 ("the folder it moved to", elsewhere, "uncommitted work"), ("git fails", broken, "git does not say"),
                 ("an open packet", packet, "packet pk-1"), ("a packet without a state", badpacket, "unknown"),
                 ("a card not sent", held("outbox", ""), "not sent"), ("a write refused", held("refused", ""), "refused"),
                 ("an answer not shown", held("unshown", ""), "not been shown"), ("a file nobody can read", held("outbox", "{"), "cannot be read"),
                 ("a card it asked", lambda lane: self.card(content={"asked_by": "ak-mba2025/" + lane}), "card c-1 is open"),
                 ("a card it owns", asks(state="answered"), "card c-1 is answered"),
                 ("a carried card", asks(state="carried"), "card c-1 is carried"),
                 ("the queue is down", lambda lane: setattr(self.store, "down", True), "not known")]
        for name, act, reason in cases[half::2]:
            with self.subTest(name=name):
                env, lane = self.finished(kind)
                for box in ("outbox", "refused", "unshown"):
                    Path(self.tmp, ".local/state/decision-queue", box, "1.json").unlink(missing_ok=True)
                act(lane)
                self.refused(env, lane, reason)
                self.refused(env, lane, reason, "--force")

    def test_app_1(self): self.left("app", 0)
    def test_app_2(self): self.left("app", 1)
    def test_terminal_1(self): self.left("tui", 0)
    def test_terminal_2(self): self.left("tui", 1)


class Myself(World):
    def mine(self, kind):
        """A driver whose lanes are closed and whose report is saved, outside any repo."""
        env, lane = self.finished(kind)
        self.put(lane, agent=None, status=None, prog="")
        self.ui(env, "close", lane)
        me = {"app": "t1", "tui": "w1:p1"}[kind]
        self.put(me, cwd=str(self.repo), agent="claude", prog="claude", status="idle")
        self.put(machines=[])
        report = Path(self.tmp, "report.md")
        report.write_text("# Report\n")
        return env, me, str(report)

    def left(self, env, me, report, scope="9"):
        kind = "tui" if ":" in me else "app"
        with unittest.mock.patch.dict(os.environ, env, clear=True), unittest.mock.patch.object(os, "getcwd", lambda: str(self.repo)):
            return "; ".join(UI.ADAPTERS[kind]().self_unfinished(me, scope, report) if hasattr(UI, "ADAPTERS") else
                             {"tui": UI.Tui, "app": UI.App}[kind]().self_unfinished(me, scope, report))

    def test_a_driver_that_is_done_and_each_thing_that_keeps_it(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                env, me, report = self.mine(kind)
                self.assertEqual(self.left(env, me, report), "")
                self.assertIn("no report", self.left(env, me, report + ".not"))
                self.assertIn("names no scope", self.left(env, me, report, "cockpit"))
                (self.repo / "f").write_text("x")
                self.assertIn("uncommitted work", self.left(env, me, report))
                self.assertIn("not committed", self.left(env, me, str(self.repo / "f")))
                (self.repo / "f").unlink()
                self.card(scope="docs/9")
                self.assertIn("card c-1", self.left(env, me, report))
                self.store.cards.clear()
                self.ui(env, "start", "late", "--scope", "9", "--cwd", str(self.repo), "--", "claude")
                self.assertIn("lane late", self.left(env, me, report))

    def test_a_lane_whose_terminal_is_gone_counts_only_for_its_folder(self):
        """The log is full of lanes nobody released: without this no driver could ever close itself."""
        for kind, own in (("app", "t99"), ("tui", "w9:p9")):
            with self.subTest(kind=kind):
                env, me, report = self.mine(kind)
                def lane(scope):
                    UI.on_log(None, "op_lane", address=own, task="old", scope=scope, status="dispatched", cwd=str(self.repo), log=str(Path(self.tmp, ".config/herdr/concurrency-log.jsonl")))
                lane("9")
                self.assertEqual(self.left(env, me, report), "")
                with unittest.mock.patch.object(UI, "sh", lambda cmd, real=UI.sh, **k: (1, "", "no server") if own in cmd else real(cmd, **k)):
                    self.assertIn("lane old", self.left(env, me, report), "no answer is not gone")
                (self.repo / "f").write_text("x")
                self.assertIn("is gone and left something: uncommitted work", self.left(env, me, report))
                (self.repo / "f").unlink()

    def test_a_lane_never_closes_itself_so(self):
        env, me, report = self.mine("app")
        self.put("t1", labels={"lane": "1"})
        self.assertIn("only a driver", self.left(env, me, report))
        env, me, report = self.mine("tui")
        self.assertIn("only a driver", self.left({**env, "CLAUDE_CODE_SESSION_ID": "sess-other"}, me, report))
        env, me, report = self.mine("tui")
        self.assertIn("does not drive", self.left(env, me, report, "8"))

    def closer(self, env, step=lambda n: None, **how):
        """close_self() with `step` called at each of its looks at the agent; whether it ended the terminal."""
        looks, ended = [], []
        def status(ui, lane, real=UI.App.status):
            looks.append(1)
            step(len(looks))
            return real(ui, lane)
        with unittest.mock.patch.dict(os.environ, env, clear=True), unittest.mock.patch.object(os, "getcwd", lambda: str(self.repo)), \
                unittest.mock.patch.object(UI.App, "status", status), unittest.mock.patch.object(UI.App, "end_self", lambda *a: ended.append(a[1])):
            try:
                UI.App().close_self("9", os.path.join(self.tmp, "report.md"), **{"quiet": 0.2, "limit": 3, "poll": 0.02, **how})
            except UI.Stop as exc:
                return ended, str(exc)
        return ended, ""

    def test_it_ends_after_the_turn_and_only_when_nothing_begins(self):
        env, me, _ = self.mine("app")
        self.put(me, status="working")
        self.assertEqual(self.closer(env, lambda n: self.put(me, status="idle") if n == 3 else None), ([me], ""))
        for name, act, how, why in (("a new turn", lambda n: self.put(me, status="working") if n == 3 else None, {}, "its agent is working"),
                                    ("a question", lambda n: self.put(me, status="blocked") if n == 3 else None, {}, "its agent is blocked"),
                                    ("no end", lambda n: self.put(me, status="working"), {"limit": 0.2}, "did not end"),
                                    ("dirt", lambda n: (self.repo / "f").write_text("x"), {}, "uncommitted")):
            with self.subTest(name=name):
                env, me, _ = self.mine("app")
                ended, said = self.closer(env, act, **how)
                self.assertEqual(ended, [])
                self.assertIn(why, said)

    def test_the_command_refuses_at_once_and_starts_nothing(self):
        env, me, report = self.mine("app")
        (self.repo / "f").write_text("x")
        with unittest.mock.patch.object(UI.subprocess, "Popen", side_effect=AssertionError("started")) as p, \
                unittest.mock.patch.object(UI.Ui, "self_unfinished", lambda *a: ["uncommitted work in x"]):
            self.assertIn("uncommitted work", self.ui(env, "close-self", "--scope", "9", "--report", report, rc=1))
            self.assertFalse(p.called)
        self.assertIn("own machine", self.ui(env, "--machine", "box", "close-self", "--scope", "9", "--report", report, rc=1))


class Parts(unittest.TestCase):
    def test_numbers_and_scopes(self):
        for scope, n in (("13", "13"), ("13.3", "13"), ("docs/13", "13"), ("013-name", "13"), ("/a/plans/13-x/", "13"), ("name", None), (None, None), ("", None)):
            self.assertEqual(CC.number(scope), n, scope)
        for a, b, same in (("13", "docs/13", True), ("docs/13", "app/13", False), ("13.1", "13.3", True), ("x", "x", False), ("1", "13", False)):
            self.assertEqual(CC.one_scope(a, b), same, (a, b))

    def test_whose_lane_an_odd_name_may_be(self):
        for theirs, may in (("9.1", True), ("x/9", True), (None, True), (" ", True), ("GoLive 9", True), ("GoLive 90", False), ("name-3", False),
                            ("odds & ends", False), ("19", False)):
            self.assertEqual(CC.may_be_of(theirs, "9"), may, theirs)

    def test_it_is_no_command(self):
        self.assertEqual(run("close_check.py").returncode, 2)


if __name__ == "__main__":
    unittest.main()
