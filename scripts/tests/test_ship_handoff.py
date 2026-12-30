"""Tests for scripts/ship-handoff.py (scope 11 Task 2.3b, Alex 69).

Approach: a real temp git repo and ship.toml; only the outside programs (claude, herdr,
herdr-pane.sh, driver-merge) are faked, at the module's `sh` seam, with every call recorded.
"""
import contextlib
import io
import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

from _helpers import load

sho = load("ship-handoff.py")

TOML = '''ladder = ["develop", "staging", "main"]
tiers = [["lib"], ["app"]]
flake_signatures = ["dial tcp: i/o timeout"]
report_checks = ["coverage"]
project = "demo"
gh_account = "x"
[repos.app]
path = "app"
slug = "Owner/app"
[repos.app.levels.develop]
gating = ["unit", "coverage"]
[repos.app.levels.main]
ci = "none"
[repos.lib]
path = "lib"
slug = "Owner/lib"
'''


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True).stdout.strip()


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.toml = os.path.join(self.root, "ship.toml")
        with open(self.toml, "w") as f:
            f.write(TOML)
        self.wt = os.path.join(self.root, "app")
        os.makedirs(self.wt)
        git(self.wt, "init", "-q", "-b", "develop")
        git(self.wt, "config", "user.email", "t@example.com")
        git(self.wt, "config", "user.name", "t")
        git(self.wt, "remote", "add", "origin", "git@github.com:Owner/app.git")
        git(self.wt, "commit", "-q", "--allow-empty", "-m", "base")
        git(self.wt, "checkout", "-q", "-b", "feature/x")
        self.version, self.calls, self.front = "2.1.355 (Claude Code)", [], {"pid": 1, "name": "zsh"}
        self.agent, self.screen = None, "❯ \n"      # what runs in the pane once a line was typed there, and what it shows

    def fake_sh(self, cmd, cwd=None, timeout=120):
        if cmd[0] == "git":
            return REAL_SH(cmd, cwd=cwd, timeout=timeout)
        self.calls.append(cmd)
        if cmd[0] == "claude":
            return 0, self.version, ""
        if cmd[:2] == ["herdr", "pane"] and cmd[2] in ("get", "process-info"):
            return 0, json.dumps({"result": {"pane": {"pane_id": "w1:p9", "agent": self.agent}, "process_info": {"shell_pid": 1, "foreground_processes": [self.front]}}}), ""
        if cmd[:3] == ["herdr", "pane", "read"]:
            return 0, self.screen, ""
        if "claim" in cmd or cmd[:3] == ["herdr", "pane", "run"]:
            self.agent = None if "claim" in cmd else "claude"
        return 0, "w1:p9 a1 app lanes\n" if "claim" in cmd else "", ""

    def main(self, *argv):
        out = io.StringIO()
        with mock.patch.object(sho, "sh", self.fake_sh), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            rc = sho.main(list(argv))
        return rc, out.getvalue()

    def open(self, *more, repo="app"):
        return self.main("open", "--config", self.toml, "--repo", repo, "--pr", "7", "--worktree", self.wt, *more)


REAL_SH = sho.sh


class StewardTest(Base):
    def test_rules_come_from_ship_toml(self):
        rc, text = self.main("steward", "--config", self.toml, "--repo", "app", "--pr", "7")
        self.assertEqual(rc, 0)
        self.assertTrue(text.startswith("---\nname: steward\n"), text[:40])
        for want in ("`Owner/app`, pull request #7, base `develop`", "- `develop`: `unit`\n", "- `main`: no CI",
                     "Never push to `develop`, `staging`, `main`", "Never merge", "`dial tcp: i/o timeout`",
                     "Report only, never a reason to push: `coverage`", "`app` is in tier 2", "- Tier 1: `lib`"):
            self.assertIn(want, text)
        self.assertNotIn("- `staging`:", text)  # the repo has no such level

    def test_unknown_repo_is_usage(self):
        self.assertEqual(self.main("steward", "--config", self.toml, "--repo", "nope", "--pr", "7")[0], 2)


class OpenTest(Base):
    def test_prepares_the_pane_and_leaves_the_line_to_alex(self):
        rc, out = self.open()
        self.assertEqual((rc, out), (0, "PANE w1:p9\nTYPE /ship 7\n"))
        runs = [c for c in self.calls if c[:3] == ["herdr", "pane", "run"]]
        self.assertEqual(runs, [["herdr", "pane", "run", "w1:p9", f"cd {self.wt} && env claude --permission-mode auto"]])
        self.assertFalse([c for c in self.calls if any("/ship" in x for x in c)], "never types /ship itself")
        self.assertFalse([c for c in self.calls if {"send-text", "send-keys"} & set(c)])
        with open(os.path.join(self.wt, sho.STEWARD)) as f:
            self.assertIn(sho.MARK, f.read())
        self.assertEqual(git(self.wt, "status", "--porcelain"), "", "/ship must not commit the steward file")

    def test_types_nothing_unless_the_shell_is_in_front(self):
        self.front = {"pid": 2, "name": "vim"}
        with mock.patch.object(sho, "herdr_ui", lambda real=sho.herdr_ui: mock.patch.object(ui := real(), "SHELL_WAIT", 0).start() or ui):
            self.assertEqual(self.open()[0], 3)
        self.assertFalse([c for c in self.calls if c[:3] == ["herdr", "pane", "run"]])
        self.assertEqual(self.count(), {"7": 0}, "nothing was launched, so the attempt is returned")

    def test_in_the_app_it_opens_a_terminal_of_the_app(self):
        ui, started = sho.herdr_ui(), []
        with mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t1"}), mock.patch.object(sho, "herdr_ui", lambda: ui), \
                mock.patch.object(ui.App, "start", lambda _, *a, **k: started.append((a, k)) or "t7"), mock.patch.object(ui.App, "ready", lambda *_: ""):
            os.environ.pop("HERDR_PANE_ID", None)
            for more in (["--scope", "/x/plans/13-herdr-cockpit/"], ["--scope", "~/cc/promote-fix"]):
                self.assertEqual(self.open(*more), (0, "PANE t7\nTYPE /ship 7\n"))
        self.assertEqual([a for a, _ in started], [("ship app #7", ["env", "claude", "--permission-mode", "auto"], self.wt)] * 2)
        self.assertEqual([k for _, k in started], [{"scope": s, "over": True} for s in ("13", None)])

    def test_in_the_app_only_a_start_that_never_was_is_returned(self):
        ui = sho.herdr_ui()
        for exc, want in ((ui.NotStarted("no place"), {"7": 0}), (ui.Full("eight already"), {"7": 0}), (ui.Stop("t7 did not show it"), {"7": 1})):
            with mock.patch.dict(os.environ, {"HC_TERMINAL_ID": "t1"}), mock.patch.object(sho, "herdr_ui", lambda: ui), \
                    mock.patch.object(ui.App, "start", side_effect=exc), contextlib.redirect_stderr(io.StringIO()):
                os.environ.pop("HERDR_PANE_ID", None)
                self.assertEqual(self.open()[0], 3)
            self.assertEqual(self.count(), want, exc)

    def test_no_line_to_type_before_claude_is_ready(self):  # 13.1-app-lanes-r4-04
        """A fresh worktree asks whether to trust the folder, and /ship typed there would answer it."""
        self.screen = "Do you trust the files in this folder?\n❯ 1. Yes, proceed\n  2. No, exit\nEnter to confirm · Esc to exit\n"
        ui = sho.herdr_ui()
        for env, pane, ready in (({}, "w1:p9", {}), ({"HC_TERMINAL_ID": "t1"}, "t7", {"return_value": "Claude is asking something"}),
                                 ({"HC_TERMINAL_ID": "t1"}, "t7", {"side_effect": ui.Stop("timed out")})):
            with self.subTest(env=env, ready=ready), mock.patch.dict(os.environ, env), mock.patch.object(sho, "herdr_ui", lambda: ui), \
                    mock.patch.object(ui.App, "start", lambda *a, **k: "t7"), mock.patch.object(ui.App, "ready", **(ready or {"return_value": ""})):
                if env:
                    os.environ.pop("HERDR_PANE_ID", None)
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(os.path.join(self.wt, ".git", "ship-handoff.json"))
                rc, out = self.open()
                self.assertEqual(rc, 3, out)
                self.assertNotIn("TYPE", out)
                self.assertIn(f"open in {pane}", out)
                self.assertIn("timed out" if "side_effect" in ready else "asking something", out)
                self.assertEqual(self.count(), {"7": 1}, "Claude runs, so the attempt stays spent")

    def test_third_handoff_is_refused(self):
        self.assertEqual([self.open()[0] for _ in range(3)], [0, 0, 3])

    def count(self):
        with open(os.path.join(self.wt, ".git", "ship-handoff.json")) as f:
            return json.load(f)

    def test_the_attempt_is_reserved_before_the_pane_opens(self):  # 11.2-r5-08
        seen, real = [], self.fake_sh

        def spy(cmd, **k):
            if "claim" in cmd:
                seen.append(self.count())
            return real(cmd, **k)
        with mock.patch.object(self, "fake_sh", spy):
            self.assertEqual(self.open()[0], 0)
        self.assertEqual((seen, self.count()), ([{"7": 1}], {"7": 1}))

    def test_an_overlapping_call_cannot_take_the_same_attempt(self):  # 11.2-r5-08
        self.assertEqual(self.open()[0], 0)
        inner, real = [], self.fake_sh

        def overlap(cmd, **k):  # a second `open` runs while the first is opening its pane
            if "claim" in cmd and not inner:
                inner.append(None)
                inner[0] = self.open()[0]
            return real(cmd, **k)
        with mock.patch.object(self, "fake_sh", overlap):
            self.assertEqual((self.open()[0], inner), (0, [3]))
        self.assertEqual(self.count(), {"7": 2})

    def test_concurrent_reservations_stop_at_the_limit(self):  # 11.2-r5-08
        """Every reservation is held between its read and its write: only the lock keeps them apart."""
        got, load_ = [], json.load
        sho.count_handoff(self.wt, 7, +1)

        def slow(f):
            doc = load_(f)
            time.sleep(0.3)
            return doc

        def reserve():
            try:
                sho.count_handoff(self.wt, 7, +1)
                got.append(0)
            except sho.Refused:
                got.append(3)
        with mock.patch.object(sho.json, "load", slow):
            ts = [threading.Thread(target=reserve) for _ in range(4)]
            for x in ts:
                x.start()
            for x in ts:
                x.join(60)
        self.assertEqual((sorted(got), self.count()), ([0, 3, 3, 3], {"7": 2}))

    def test_a_crash_while_saving_keeps_the_old_count(self):  # 11.2-r5-08
        self.assertEqual(self.open()[0], 0)
        self.calls.clear()
        with mock.patch.object(sho.json, "dump", side_effect=OSError("disk full")):
            rc, out = self.open()
        self.assertEqual(rc, 3, out)
        self.assertIn("disk full", out)
        self.assertFalse([c for c in self.calls if c[0] != "claude"], "nothing opens on an unrecorded attempt")
        self.assertEqual(self.count(), {"7": 1})
        self.assertEqual([f for f in os.listdir(os.path.join(self.wt, ".git")) if f.startswith("ship-handoff.")
                          and not f.endswith((".json", ".lock"))], [])

    def test_only_an_attempt_that_launched_nothing_is_returned(self):
        real = self.fake_sh
        for hit, want in ((lambda c: "claim" in c, {"7": 0}), (lambda c: c[:3] == ["herdr", "pane", "run"], {"7": 1})):
            with mock.patch.object(self, "fake_sh", lambda cmd, hit=hit, **k: (1, "", "boom") if hit(cmd) else real(cmd, **k)):
                self.assertEqual(self.open()[0], 3)
            self.assertEqual(self.count(), want)

    def test_refusals_open_nothing(self):
        def dirty():
            with open(os.path.join(self.wt, "wip.txt"), "w") as f:
                f.write("x")

        def own_file():
            os.makedirs(os.path.join(self.wt, ".claude/skills/steward"))
            with open(os.path.join(self.wt, sho.STEWARD), "w") as f:
                f.write("house rules\n")
            git(self.wt, "add", "-A")
            git(self.wt, "commit", "-q", "-m", "steward")

        def bad_count():
            with open(os.path.join(self.wt, ".git", "ship-handoff.json"), "w") as f:
                f.write("{")
        for name, change, why in (
                ("old claude", lambda: setattr(self, "version", "2.1.332 (Claude Code)"), "2.1.333"),
                ("detached", lambda: git(self.wt, "checkout", "-q", "--detach"), "detached"),
                ("on a trunk", lambda: git(self.wt, "checkout", "-q", "develop"), "protected"),
                ("uncommitted work", dirty, "uncommitted"),
                ("another repo", lambda: git(self.wt, "remote", "set-url", "origin", "git@github.com:Owner/xapp.git"),
                 "origin"),
                ("repo owns the file", own_file, "own steward file"),
                ("count unreadable", bad_count, "unreadable")):
            with self.subTest(name):
                self.setUp()
                change()
                rc, out = self.open()
                self.assertEqual(rc, 3, out)
                self.assertIn(why, out)
                self.assertFalse([c for c in self.calls if c[0] != "claude"], self.calls)

    def test_works_in_a_linked_worktree(self):
        linked = os.path.join(self.root, "linked")
        git(self.wt, "worktree", "add", "-q", "-b", "feature/y", linked)
        self.wt = linked
        self.assertEqual(self.open()[0], 0)
        self.assertEqual(git(linked, "status", "--porcelain"), "")


class WaitTest(Base):
    def wait(self, routes, state="live", timeout="1"):
        seq = iter(routes)
        clock = iter(range(0, 10000, 10))
        with mock.patch.object(sho, "driver_check", lambda a: (next(seq), "why")), \
                mock.patch.object(sho, "pane_state", lambda p: state), \
                mock.patch.object(sho.time, "sleep", lambda s: None), \
                mock.patch.object(sho.time, "time", lambda: next(clock)):
            return self.main("wait", "--pane", "p", "--worktree", self.wt, "--pr", "7", "--scope", "s", "--unit",
                             "1.1", "--timeout", timeout)

    def test_results(self):
        for name, routes, state, want_rc, want in (
                ("fixed, needs review", ["ship", "wait", "review", "review"], "live", 0, "review"),
                ("green", ["wait", "merge", "merge"], "live", 0, "merge"),
                ("green though the watch ended", ["merge", "merge"], "stopped", 0, "merge"),
                ("one odd answer mid-push", ["alex", "wait", "review", "review"], "live", 0, "review"),
                ("needs Alex", ["alex", "alex"], "live", 1, "alex"),
                ("watch ended, still red", ["ship", "ship"], "stopped", 1, "gave-up"),
                ("pane closed, still red", ["ship", "ship"], "gone", 1, "gave-up"),
                ("never ends", ["ship"] * 50, "live", 1, "timeout"),
                ("a watch that cannot be looked at", ["ship", "ship", "merge", "merge"], "unknown", 0, "merge"),
                ("check unreadable", [None] * 50, "live", 1, "timeout")):
            with self.subTest(name):
                rc, out = self.wait(routes, state)
                self.assertEqual(rc, want_rc, out)
                self.assertTrue(out.startswith(f"result: {want} — "), out)

    def test_quick_fix_reaches_driver_merge(self):  # without it a scopeless PR never leaves `alex`
        for flags, want in (((), False), (("--quick-fix",), True)):
            seen = []

            def fake(cmd, **k):
                seen.append(cmd)
                return 0, "next: merge\n", ""
            with mock.patch.object(self, "fake_sh", fake), mock.patch.object(sho.time, "sleep", lambda s: None):
                rc, out = self.main("wait", "--pane", "p", "--worktree", self.wt, "--pr", "7", "--scope", "s",
                                    "--unit", "adhoc", *flags)
            self.assertEqual(rc, 0, out)
            self.assertTrue(seen)
            self.assertEqual({"--quick-fix" in c for c in seen}, {want})

    def test_reads_driver_merge_and_the_pane(self):
        a = mock.Mock(worktree=self.wt, pr=7, scope="s", unit="1.1", quick_fix=False)
        for text, want in (("x\nnext: ship — checks: red\n", ("ship", "checks: red")), ("next: merge\n", ("merge", "eligible")),
                           ("boom", (None, "boom"))):
            with mock.patch.object(sho, "sh", lambda *b, **k: (1, text, "")):
                self.assertEqual(sho.driver_check(a), want)
        pane = json.dumps({"result": {"pane": {"pane_id": "p"}}})
        for look, text, want in ((( 1, "", '{"error":{"code":"pane_not_found"}}'), "", "gone"), ((127, "", "timed out"), "", "unknown"), ((0, "{}", ""), "", "unknown"),
                                 ((0, pane, ""), "● Stopped watching #7: error\n", "stopped"), ((0, pane, ""), "watching\n", "live"),
                                 ((0, pane, ""), "it says when it has Stopped watching\n", "live")):
            with mock.patch.object(sho, "sh", lambda cmd, **k: look if "get" in cmd else (0, text, "")):
                self.assertEqual(sho.pane_state("p"), want)
        for look, want in (((3, "", '{"error":{"kind":"not_found"}}'), "gone"), ((127, "", "timed out"), "unknown"), ((0, "[]", ""), "unknown")):
            with mock.patch.object(sho, "sh", lambda cmd, **k: look):
                self.assertEqual(sho.pane_state("t5"), want)
        for state, want in (({"state": "finished"}, "stopped"), ({"state": "live"}, "live"),      # the app keeps a terminal whose program has crashed
                            ({}, "unknown"), ({"state": None}, "unknown"), ({"state": ""}, "unknown"), ({"state": "new"}, "unknown")):      # 13.1-app-lanes-r4-06
            got = lambda cmd, **k: (0, json.dumps({"address": "t5", **state}) if cmd[1] == "get" else "watching\n", "")
            with mock.patch.object(sho, "sh", got):
                self.assertEqual(sho.pane_state("t5"), want)


if __name__ == "__main__":
    unittest.main()
