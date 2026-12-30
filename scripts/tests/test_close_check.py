"""Tests for whether a terminal may be closed (scope 13.3 Task 3.9): scripts/close_check.py and the ownership rules of
herdr-ui.py `finished`, `close` and `close-self`, and herdr-slot.py `free`.

Approach: World (test_herdr_ui.py, beside CloseFinished, the acceptance itself) makes one finished lane that may be closed; each
test here spoils one thing and must see the refusal, its reason, and the terminal still there.
"""
import contextlib
import io
import json
import os
import subprocess
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

from _helpers import far_machine, load, run
from test_herdr_ui import UI, World, git

CC = load("close_check.py")
KINDS = ("app", "tui")
LOG = ".config/herdr/concurrency-log.jsonl"
STATS = {"machines_seen": 1, "machines": [], "open": 0, "parked": 0, "time_to_answer_s": None, "time_parked_s": None}


class Clock:
    """Time that passes only while somebody waits: how long a look takes on a busy machine changes nothing."""
    def __init__(self):
        self.now = 1000.0

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Lanes(World):
    def test_a_machine_without_a_queue_closes_its_lanes(self):          # 13.3-close-r2-08
        for kind in KINDS:
            with self.subTest(kind=kind):
                env, lane = self.finished(kind)
                env.pop("DECISION_QUEUE_URL")
                self.assertIn("may be closed", self.ui(env, "finished", lane))
                if kind == "app":
                    self.ui(env, "close", lane)
                    self.assertNotIn(lane, self.now()["t"])
        env, lane = self.finished("app")
        self.refused({**env, "DECISION_QUEUE_URL": "not an address"}, lane, "not an address", "--force")

    def test_a_queue_older_than_the_cards_has_none_and_says_so(self):
        env, lane = self.finished("app")
        self.older()
        self.assertIn("may be closed", self.ui(env, "finished", lane))
        self.once()
        self.ui(env, "close", lane)
        self.assertNotIn(lane, self.now()["t"])
        self.once()
        for step in ("close", "free"):                  # 13.4-start-r1-13: the terminal version asks in a process of its own
            env, lane = self.finished("tui")
            self.older()
            self.put(lane, agent=None, status=None, prog="")
            if step == "close":
                self.ui(env, "close", lane)
            else:
                p = run("herdr-slot.py", "free", lane, env=env)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.warned = p.stderr
            self.once()

    def older(self):
        """The queue as it was before it had cards."""
        old = {"/healthz": (200, {"ok": True}), "/api/stats": (200, STATS)}
        self.store.handle = lambda path, body: old.get(path, (404, {"error": "not found"}))

    def once(self):
        self.assertEqual((len(self.warned.splitlines()), "older than the cards" in self.warned), (1, True), self.warned)

    def test_a_lane_that_is_not_finished_closes_only_by_force(self):
        done, back = ".cache/lanes/9/fix-a.done", ".cache/lane-briefs/9/handback-fix-a.md"
        old = lambda path: os.utime(Path(self.tmp, path), (1, 1))
        cases = [("no signal", lambda: Path(self.tmp, done).unlink(), "no done signal"), ("no hand-back", lambda: Path(self.tmp, back).unlink(), "no hand-back"),
                 ("an empty one", lambda: Path(self.tmp, back).write_text(""), "no hand-back"),
                 ("it failed", lambda: (Path(self.tmp, done).write_text("exit=1 stuck\n"), os.utime(Path(self.tmp, done), (time.time() + 2,) * 2)), "exit=1"),
                 ("a signal of an earlier lane", lambda: old(done), "older than this lane"), ("its hand-back too", lambda: old(back), "older than this lane"),
                 ("a signal from the second it was started in", lambda: os.utime(Path(self.tmp, done), (int(time.time()) - 60,) * 2), "older than this lane"),
                 ("a blank one", lambda: Path(self.tmp, back).write_text(" \n"), "no hand-back"),
                 ("it works", lambda: self.put(self.at, status="working"), "still runs"), ("nobody knows", lambda: self.put(self.at, status=None), "still runs"),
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
        os.utime(Path(self.tmp, "other.md"), (time.time() + 2,) * 2)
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
        self.put(lane, labels={**self.now(lane)["labels"], "driver": "ak-mba2025/t55"})          # made by another driver, now gone
        self.refused(env, lane, "does not drive", "--force")

    def test_a_turn_during_the_checks_keeps_it_open(self):
        env, lane = self.finished("app")
        ended = []
        def checks(ui, *a, **k): self.put(lane, turn=self.now(lane).get("turn", 0) + 1)       # a whole turn, idle again when they are done
        with unittest.mock.patch.dict(os.environ, env, clear=True), unittest.mock.patch.object(UI.App, "may_close", checks), \
                unittest.mock.patch.object(UI.App, "end", lambda *a, **k: ended.append(a)):
            with self.assertRaisesRegex(UI.Stop, "another turn"):
                UI.App().close(lane)
        self.assertEqual(ended, [])

    def test_the_terminal_version_reads_what_is_in_front(self):
        def unread(*a): raise UI.Stop("cannot read what runs in it")
        with unittest.mock.patch.object(UI.Tui, "front", unread), self.assertRaisesRegex(UI.Stop, "cannot read"):
            UI.Tui().runs({"pane_id": "w1:p2", "agent": "claude", "agent_status": "idle"})

    def test_free_too_keeps_a_pane_that_had_another_turn(self):
        env, lane = self.finished("tui")
        slot, ui, turns = UI.slots(), UI, iter([("s", 1), ("s", 3)])
        with unittest.mock.patch.dict(os.environ, env, clear=True), unittest.mock.patch.object(slot, "herdr_ui", lambda: ui), \
                unittest.mock.patch.object(ui.Tui, "may_close", lambda *a: None), unittest.mock.patch.object(ui.Tui, "turn", lambda *a: next(turns)), \
                unittest.mock.patch.object(slot, "is_own", lambda *a: False), unittest.mock.patch.object(slot, "LANES", unittest.mock.Mock()):
            h = unittest.mock.Mock(there=None)
            h.panes.return_value = [{"pane_id": lane, "tab_id": "t", "agent": "claude", "agent_status": "idle"}]
            h.tabs.return_value = [{"tab_id": "t", "label": "lanes"}]
            h.foreground.return_value = (["zsh"], [], True)
            with self.assertRaisesRegex(slot.Refused, "something else began"):
                slot.let_go(unittest.mock.Mock(pane=lane, machine=None, handback=None, force=False), h)

    def held(self, scope, session):
        """t1 takes a scope over in the queue, and card.py keeps its turn."""
        self.store.take(scope, "ak-mba2025/t1")
        f = Path(self.tmp, ".local/state/decision-queue/turns", session + ".json")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"scope": scope, "terminal": "t1", "session": session, "turn": self.store.scopes[scope]["turn"]}))

    def test_a_scope_taken_over(self):
        """The driver that made the lane is gone or not, and this terminal took the scope over in this conversation or an earlier one."""
        for name, scope, session, there, may in (("gone", "docs/9", "sess-driver", False, True), ("an earlier conversation", "docs/9", "sess-old", False, False),
                                                 ("the other still drives", "docs/9", "sess-driver", True, False)):
            with self.subTest(name=name):
                env, lane = self.finished("app")
                self.held(scope, session)
                self.put(lane, labels={**self.now(lane)["labels"], "driver": "ak-mba2025/t55"})
                if there:
                    st = self.now()
                    st["t"]["t55"] = {**st["t"]["t1"]}
                    self.put(t=st["t"])
                self.ui(env, "finished", lane, rc=0 if may else 1)
                Path(self.tmp, ".local/state/decision-queue/turns", session + ".json").unlink()

    def test_a_registration_takes_no_lane_from_a_driver_that_is_there(self):         # 13.4-start-r1-01
        for name, session, there, may in (("its driver is there", "sess-driver", True, False), ("it is gone", "sess-driver", False, True),
                                          ("an earlier conversation's registration", "sess-old", False, False)):
            with self.subTest(name=name):
                env, lane = self.finished("app")
                p = run("dispatch-log.py", "--scope", "9", "--status", "driver", "--terminal", "t1", env={**env, "CLAUDE_CODE_SESSION_ID": session})
                self.assertEqual(p.returncode, 0, p.stderr)
                self.put(lane, labels={**self.now(lane)["labels"], "driver": "ak-mba2025/t55"})
                if there:
                    st = self.now()
                    self.put(t={**st["t"], "t55": {**st["t"]["t1"]}})
                self.ui(env, "finished", lane, rc=0 if may else 1)
                self.ui(env, "close", lane, "--force", rc=0 if may else 1)
                self.assertEqual(lane in self.now()["t"], not may)
                self.assertEqual(json.loads(Path(self.tmp, LOG).read_text().splitlines()[-1])["status"], "released" if may else "driver")

    def test_a_take_over_of_that_very_scope_does(self):
        env, lane = self.finished("app")
        UI.on_log(None, "op_lane", address=lane, task="fix-a", scope="docs/9", status="dispatched", cwd=str(self.repo), log=str(Path(self.tmp, LOG)))
        st = self.now()
        self.put(t={**st["t"], "t55": {**st["t"]["t1"]}})
        self.put(lane, labels={**self.now(lane)["labels"], "driver": "ak-mba2025/t55"})
        self.assertIn("does not drive", self.ui(env, "finished", lane, "--force", rc=1))
        self.held("docs/9", "sess-driver")
        self.ui(env, "finished", lane, "--force")
        self.store.take("docs/9", "ak-mba2025/t55")                  # 13.4-start-r2-01: and the other took it back
        self.assertIn("does not drive", self.ui(env, "finished", lane, "--force", rc=1))
        self.held("docs/9", "sess-driver")
        self.store.down = True
        self.assertIn("who drives docs/9", self.ui(env, "finished", lane, "--force", rc=1))

    def test_a_scope_that_was_lost_is_not_driven_by_its_registration(self):      # 13.4-start-r2-01, its sibling
        env, lane = self.finished("app")
        self.put(lane, labels={**self.now(lane)["labels"], "driver": "ak-mba2025/t55"})          # made by a driver that is gone
        p = run("card.py", "take-over", "docs/9", env=env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.ui(env, "finished", lane, "--force")
        self.store.take("docs/9", "ak-mba2025/t77")
        self.assertIn("does not drive", self.ui(env, "finished", lane, "--force", rc=1))

    def test_the_driver_that_made_a_lane_loses_it_with_the_scope(self):         # 13-skills-r1-02
        env, lane = self.finished("app")
        p = run("card.py", "take-over", "docs/9", env=env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.ui(env, "finished", lane, "--force")
        self.store.take("docs/9", "ak-mba2025/t77")
        self.assertIn("another driver took over", self.ui(env, "finished", lane, "--force", rc=1))
        self.assertIn("another driver took over", self.ui(env, "close", lane, "--force", rc=1))
        self.assertIn(lane, self.now()["t"])
        later = {**env, "CLAUDE_CODE_SESSION_ID": "sess-later"}                 # its terminal in a new conversation: 13-skills-r2-01
        p = run("dispatch-log.py", "--scope", "9", "--status", "driver", "--terminal", "t1", env=later)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("another driver took over", self.ui(later, "finished", lane, "--force", rc=1))
        p = run("card.py", "take-over", "docs/9", env=env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.ui(env, "close", lane, "--force")

    def test_the_queue_a_lane_wrote_to_is_the_one_asked(self):       # 13.4-start-r2-04
        """Its agent had another address than this session, or than a login to its machine has."""
        env, lane = self.finished("app")
        other = self.queue()
        card = load("card.py")
        with unittest.mock.patch.dict(os.environ, {**env, "HC_TERMINAL_ID": lane, "DECISION_QUEUE_URL": other.url}, clear=True):
            card.post("said", "/api/cards/cd-0000000000000000/said", "docs/9", "cd-0000000000000000", turn="ev-0000000000000000", words="x")      # refused or not: it was sent
        for box in ("outbox", "refused"):
            for f in Path(self.tmp, ".local/state/decision-queue", box).glob("*.json"):
                f.unlink()
        self.refused(env, lane, "another queue", "--force")
        self.assertNotIn("another queue", self.ui({**env, "DECISION_QUEUE_URL": other.url}, "finished", lane, "--force"))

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
        url = Path(self.tmp, "box/.config/decision-queue/url")          # 13.4-start-r1-03: its cards are in the queue it uses
        url.parent.mkdir(parents=True)
        for text in ("https://other.example", env["DECISION_QUEUE_URL"], "nonsense"):       # each computer's 127.0.0.1 is another one
            url.write_text(text + "\n")
            for step in ("finished", "close"):
                self.assertIn("queue", self.ui(env, step, lane, "--force", rc=1), text)
            self.assertIn(lane, self.now()["t"])
        url.unlink()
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
            self.put(lane, now=str(other))          # where it was started never changes
        def shut(*path):
            def act(lane):
                at = self.repo.joinpath(*path)
                at.mkdir(parents=True), (at / "x").write_text("x"), (self.repo / ".git/info").mkdir(exist_ok=True)
                (self.repo / ".git/info/exclude").write_text(".decision-queue\n")
                at.chmod(0), self.addCleanup(at.chmod, 0o700)
            return act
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
                 ("an open packet", packet, "packet pk-1"),
                 ("an outbox nobody can read", shut(".decision-queue", "outbox"), "is not known"), ("a folder git cannot open", shut("sub"), "git does not say"),
                 ("an outbox that is no folder", lambda lane: (self.repo / ".decision-queue").write_text("x"), "is not known"), ("a packet without a state", badpacket, "unknown"),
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
        """A driver whose lanes are closed and whose report is saved."""
        env, lane = self.finished(kind)
        self.put(lane, agent=None, status=None, prog="")
        self.ui(env, "close", lane)
        me = {"app": "t1", "tui": "w1:p1"}[kind]
        self.put(me, cwd=str(self.repo), agent="claude", prog="claude", status="idle")
        self.put(machines=[])
        self.docs = Path(self.tmp, "docs-" + os.urandom(4).hex())
        self.report = self.docs / "plans" / "9-name" / "report.md"
        self.report.parent.mkdir(parents=True)
        for path in (self.report, self.docs / "README.md"):
            path.write_text("# Report\n")
            os.utime(path, (time.time() + 2,) * 2)
        git(self.docs, "init", "-q"), git(self.docs, "add", "."), git(self.docs, "commit", "-q", "-m", "x")
        return env, me, str(self.report)

    def test_only_the_scopes_own_committed_report(self):
        env, me, report = self.mine("app")
        Path(self.tmp, "loose.md").write_text("x")
        self.assertIn("in no repo", self.left(env, me, str(Path(self.tmp, "loose.md"))))
        self.assertIn("not in a folder of scope", self.left(env, me, str(self.docs / "README.md")))
        self.report.write_text("changed")
        self.assertIn("uncommitted changes", self.left(env, me, report))

    def test_a_lane_the_app_shows_and_no_log_has(self):
        env, me, report = self.mine("app")
        self.ui(env, "start", "late", "--scope", "9", "--cwd", str(self.repo), "--", "claude")
        Path(self.tmp, ".config/herdr/concurrency-log.jsonl").unlink()
        self.assertIn("no dispatch log has it", self.left(env, me, report))

    def test_its_own_lane_of_another_scope_keeps_it(self):          # 13-skills-r1-04
        env, me, report = self.mine("app")
        self.ui(env, "start", "late", "--scope", "14", "--cwd", str(self.repo), "--", "claude")
        self.assertIn("scope 14", self.left(env, me, report))

    def test_another_drivers_lane_of_another_scope_does_not(self):
        env, me, report = self.mine("app")
        lane = self.ui(env, "start", "late", "--scope", "14", "--cwd", str(self.repo), "--", "claude")
        self.put(lane, labels={**self.now(lane)["labels"], "driver": "ak-mba2025/t55"})
        self.assertEqual(self.left(env, me, report), "")

    def test_the_worker_too_stays_on_this_machine(self):
        for kind in KINDS:
            env, me, report = self.mine(kind)
            with unittest.mock.patch.object(UI.os, "kill", side_effect=AssertionError("killed")):
                self.assertIn("own machine", self.ui(env, "--ui", kind, "--machine", "box", "_close-self", "--scope", "9", "--report", report, rc=1))

    def test_the_terminal_version_ends_only_what_it_can_see(self):
        env, me, _ = self.mine("tui")
        with unittest.mock.patch.dict(os.environ, env, clear=True), unittest.mock.patch.object(UI, "run_json", lambda *a, **k: {}):
            with self.assertRaisesRegex(UI.Stop, "not known"):
                UI.Tui().pids(me)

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
                late = self.report.with_name("late.md")
                late.write_text("x"), os.utime(late, (time.time() + 2,) * 2)
                self.assertIn("not committed", self.left(env, me, str(late)))
                late.unlink()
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
                unittest.mock.patch.object(UI.App, "status", status), unittest.mock.patch.object(UI.App, "end_self", lambda *a: ended.append(a[1])), \
                unittest.mock.patch.object(UI, "time", Clock()):
            try:
                UI.App().close_self("9", str(self.report), **{"quiet": 2, "limit": 9, "poll": 0.25, **how})
            except UI.Stop as exc:
                return ended, str(exc)
        return ended, ""

    def test_another_conversation_is_another_turn(self):
        env, me, _ = self.mine("tui")
        ended, turns = [], iter([("old", 1)] + [("new", 5)] * 50)
        with unittest.mock.patch.dict(os.environ, env, clear=True), unittest.mock.patch.object(UI.Tui, "turn", lambda *a: next(turns)), \
                unittest.mock.patch.object(UI.Tui, "self_unfinished", lambda *a: []), unittest.mock.patch.object(UI.Tui, "pids", lambda *a: [7]), \
                unittest.mock.patch.object(UI.Tui, "end_self", lambda *a: ended.append(a)), unittest.mock.patch.object(UI, "time", Clock()):
            with self.assertRaisesRegex(UI.Stop, "another turn"):
                UI.Tui().close_self("9", "x", quiet=0.05, limit=3, poll=0.01)
        self.assertEqual(ended, [])

    def test_it_ends_after_the_turn_and_only_when_nothing_begins(self):
        env, me, _ = self.mine("app")
        self.put(me, status="working")
        self.assertEqual(self.closer(env, lambda n: self.put(me, status="idle") if n == 3 else None), ([me], ""))
        for name, act, how, why in (("a new turn", lambda n: self.put(me, status="working") if n == 3 else None, {}, "its agent is working"),
                                    ("a short turn nobody saw", lambda n: self.put(me, turn=1) if n == 4 else None, {}, "something else began"),
                                    ("two turns between two looks", lambda n: self.put(me, turn=2, status="working") if n == 1 else self.put(me, status="idle"),
                                     {}, "another turn"),
                                    ("a question", lambda n: self.put(me, status="blocked") if n == 3 else None, {}, "its agent is blocked"),
                                    ("no end", lambda n: self.put(me, status="working"), {"limit": 1}, "did not end"),
                                    ("dirt", lambda n: (self.repo / "f").write_text("x"), {}, "uncommitted")):
            with self.subTest(name=name):
                env, me, _ = self.mine("app")
                ended, said = self.closer(env, act, **how)
                self.assertEqual(ended, [])
                self.assertIn(why, said)

    def test_an_app_driver_that_ends_is_registered_no_more(self):          # 13.4-start-r1-14
        for registered in (True, False):
            with self.subTest(registered=registered):
                env, me, _ = self.mine("app")
                if registered:
                    self.assertEqual(run("dispatch-log.py", "--scope", "9", "--status", "driver", env=env).returncode, 0)
                log = Path(self.tmp, LOG)
                before = log.read_text().splitlines()
                with unittest.mock.patch.dict(os.environ, env, clear=True):
                    UI.App().end_self(me, "9", [])
                self.assertNotIn(me, self.now()["t"])
                new = [json.loads(x) for x in log.read_text().splitlines()[len(before):]]
                self.assertEqual([(r["task"], r["status"], r["terminal_id"]) for r in new], [("driver", "done", me)] * registered)

    def test_an_app_driver_that_does_not_end_stays_registered(self):
        env, me, _ = self.mine("app")
        run("dispatch-log.py", "--scope", "9", "--status", "driver", env=env)
        self.put(immortal=True)
        with unittest.mock.patch.dict(os.environ, env, clear=True), self.assertRaises(UI.Stop):
            UI.App().end_self(me, "9", [])
        self.assertEqual(json.loads(Path(self.tmp, LOG).read_text().splitlines()[-1])["status"], "driver")

    def test_the_command_refuses_at_once_and_starts_nothing(self):
        env, me, report = self.mine("app")
        (self.repo / "f").write_text("x")
        with unittest.mock.patch.object(UI.subprocess, "Popen", side_effect=AssertionError("started")) as p, \
                unittest.mock.patch.object(UI.Ui, "self_unfinished", lambda *a: ["uncommitted work in x"]):
            self.assertIn("uncommitted work", self.ui(env, "close-self", "--scope", "9", "--report", report, rc=1))
            self.assertFalse(p.called)
        self.assertIn("own machine", self.ui(env, "--machine", "box", "close-self", "--scope", "9", "--report", report, rc=1))


class Queue(unittest.TestCase):
    """What the queue answers, taken literally."""

    def ask(self, cards, url="http://q", scope=None, reply=None, healthy=(200, {"ok": True}), stats=(200, STATS), rulings=None, **more):
        """What open_cards says when the cards route answers `reply`, or 200 with `cards`."""
        answer = lambda method, path, url=None: self.asked.append(url) or (healthy if path == "/healthz" else stats if path == "/api/stats" \
            else (rulings or reply or (200, {"rulings": []})) if path == "/api/rulings" else reply or (200, {"now": "2026-01-01T00:00:00Z", "cards": cards}))
        card = unittest.mock.Mock(WAITING="open", queue_url=lambda: url, call=answer)
        self.asked = []
        with unittest.mock.patch.dict(os.environ, {"HOME": self.home}), contextlib.redirect_stderr(io.StringIO()) as self.err:
            os.environ.pop("DECISION_QUEUE_URL", None)
            return "; ".join(CC.open_cards(card, ["m/t1"], scope, **more))

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name

    def test_only_a_list_of_whole_cards_counts(self):
        good = {"id": "c", "state": "open", "scope": "docs/1", "asked_by": "m/t2", "owner": None}
        self.assertEqual((self.ask([]), self.ask([good])), ("", ""))
        self.assertIn("card c is open", self.ask([{**good, "owner": "M/t1"}]))
        for bad in ({}, "", None, ["x"], [{}], [{**good, "asked_by": None}], [{**good, "asked_by": ["m/t1"]}], [{**good, "owner": 5}], [{**good, "scope": None}],
                    [{**good, "owner": ""}], [{**good, "asked_by": " "}], [{**good, "asked_by": "t1"}], [{**good, "scope": "1"}],
                    [{**good, "state": "decided"}], [{**good, "state": "opened"}]):
            self.assertIn("not known", self.ask(bad), bad)

    def test_the_queue_that_is_asked_is_the_one_that_was_compared(self):  # 13-skills-r1-06
        self.ask([], used=["http://q"])
        self.assertEqual(self.asked, ["http://q"])
        self.ask([], reply=(404, {"error": "not found"}))
        self.assertEqual(set(self.asked), {"http://q"})

    def none(self, text=None, env=None):
        """no_queue() with `text` in the file that names the queue (None: no file), and `env` as the variable."""
        f = Path(self.home, ".config/decision-queue/url")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.unlink(missing_ok=True)
        if text is not None:
            f.write_text(text)
        with unittest.mock.patch.dict(os.environ, {"HOME": self.home, "DECISION_QUEUE_URL": env or ""}):
            return CC.no_queue()

    def test_which_machine_has_no_queue(self):
        for text, env, none in ((None, None, True), ("none\n", None, True), (None, "http://q", False), ("none\n", "http://q", False), ("http://q\n", None, False),
                                ("", None, False), ("\n", None, False), ("queue.example\n", None, False), (None, "queue.example", False)):
            self.assertEqual(self.none(text, env), none, (text, env))

    def test_no_address_is_no_card_and_a_bad_one_is_not_known(self):
        self.assertEqual(self.ask([], url=""), "")
        self.assertIn("the lane's machine", self.ask([], url="", far="https://q.example"), "this one says nothing about another machine's lane")
        self.none("queue.example\n")
        self.assertIn("not an address", self.ask([], url=""))

    def test_a_file_nobody_can_read_is_not_a_missing_one(self):
        f = Path(self.home, ".config/decision-queue/url")
        f.mkdir(parents=True)
        self.assertIn("not known", self.ask([], url=""))

    def test_a_machine_that_took_a_scope_over_has_a_queue(self):
        """The address may be in the settings of one program only: a session of another does not see it."""
        turns = Path(self.home, ".local/state/decision-queue/turns")
        turns.mkdir(parents=True)
        self.assertEqual(self.ask([], url=""), "", "an empty folder is made by looking")
        (turns / "t1__docs__13.json").write_text("{}")
        self.assertIn("has used one", self.ask([], url=""))
        self.none("none\n")
        self.assertIn("has used one", self.ask([], url=""), "13.4-start-r2-03: the word does not undo what was sent")
        (turns / "t1__docs__13.json").write_text('{"turn": null}')
        self.assertEqual(self.ask([], url=""), "", "a card outside a scope that never left")

    def test_a_card_that_was_sent_from_here_means_a_queue(self):       # 13.4-start-r1-02
        card = load("card.py")
        env = {k: v for k, v in os.environ.items() if k != "DECISION_QUEUE_URL"}
        with unittest.mock.patch.dict(os.environ, {**env, "HOME": self.home, "HC_TERMINAL_ID": "t1"}, clear=True):
            self.assertEqual(card.held(), [])
            self.assertTrue(CC.no_queue(), "looking for take-overs is no use of a queue")
            self.assertEqual((card.files("outbox"), card.deliver()), ([], {}))
            self.assertTrue(CC.no_queue(), "13.4-start-r2-02: nor is what the Stop hook and an empty delivery make")
            it = card.item("/api/cards/cd-1/decide", {"id": "ev-1", "turn": None}, "docs/9", "cd-1", CC.op_name() + "/t1")
            card.deliver(it)
            self.assertTrue(CC.no_queue(), "without an address nothing is sent")
            with unittest.mock.patch.dict(os.environ, {"DECISION_QUEUE_URL": "http://127.0.0.1:9"}):
                card.deliver()
            for path, _ in card.files("outbox"):
                os.unlink(path)
            self.assertFalse(CC.no_queue())
            self.assertEqual((CC.op_used("T1"), CC.op_used("t2")), (["http://127.0.0.1:9"], []))
            next(Path(self.home, ".local/state/decision-queue/queues").glob("*.json")).write_text("{")
            with self.assertRaises(ValueError):
                CC.op_used("t2")
        self.assertIn("has used one", self.ask([], url=""))
        self.none("none\n")
        self.assertIn("has used one", self.ask([], url=""), "13.4-start-r2-03")

    def test_the_other_machines_queue_must_be_this_one(self):          # 13.4-start-r1-03
        for here, far, same in (("https://q.example", None, True), ("https://q.example", "https://q.example/", True), ("https://q.example", "https://r.example", False),
                                ("https://q.example", "", False), ("http://127.0.0.1:1", "http://127.0.0.1:1", False), ("http://localhost:1", "http://localhost:1", False),
                                ("http://[::1]:1", "http://[::1]:1", False)):
            self.assertEqual(self.ask([], url=here, far=far) == "", same, (here, far))

    def test_what_a_machine_says_of_its_queue(self):
        for text, env, said in ((None, None, None), ("none\n", None, None), ("https://q\n", None, "https://q"), (None, "https://e", "https://e"), ("", None, ""), ("q.example", None, "")):
            self.none(text)
            with unittest.mock.patch.dict(os.environ, {"HOME": self.home, "DECISION_QUEUE_URL": env or ""}):
                self.assertEqual(CC.op_queue(), said, (text, env))

    def test_only_a_queue_that_says_not_found_is_older_than_the_cards(self):
        self.assertEqual(self.ask([], reply=(404, {"error": "not found"})), "")
        self.assertEqual(len(self.err.getvalue().splitlines()), 1)
        # 13.4-start-r2-05: one with cards says not_found, and has its other routes when something hides this one
        self.assertIn("gave no list", self.ask([], reply=(404, {"error": "not_found"})))
        for rulings in ((200, {"rulings": []}), (0, {}), (404, {"error": "not_found"}), (503, {"error": "unavailable"})):
            self.assertIn("gave no list", self.ask([], reply=(404, {"error": "not found"}), rulings=rulings), rulings)
        for more in ({"more": True}, {"more": False}, {"now": None}, {"now": ""}):       # 13.4-start-r2-06: a part of the list
            self.assertIn("gave no list", self.ask([], reply=(200, {"now": "2026-01-01T00:00:00Z", "cards": [], **more})), more)
        self.assertIn("gave no list", self.ask([], reply=(200, {"cards": []})))
        for reply in ((0, {"why": "no reply"}), (404, {}), (404, {"error": "no_card"}), (404, {"error": ["not found"]}), (403, {"error": "not found"}), (503, {"error": "unavailable"}),
                      (200, {}), (200, {"error": "not found"}), (200, {"cards": [], "error": "unavailable"})):
            self.assertIn("gave no list", self.ask([], reply=reply), reply)
        for healthy in ((404, {"error": "not found"}), (0, {}), (200, {}), (200, {"ok": False}), (200, {"ok": 1}), (503, {"ok": True})):       # a wrong path, or something else at that address
            self.assertIn("gave no list", self.ask([], reply=(404, {"error": "not found"}), healthy=healthy), healthy)
        for stats in ((404, {"error": "not found"}), (0, {}), (200, {}), (200, {**STATS, "open": "0"}), (200, {**STATS, "open": True}), (200, {**STATS, "machines": {}}),
                      (200, {k: v for k, v in STATS.items() if k != "parked"}), (200, {**STATS, "error": "x"})):        # healthy, and not this queue
            self.assertIn("gave no list", self.ask([], reply=(404, {"error": "not found"}), stats=stats), stats)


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
