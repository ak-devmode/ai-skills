"""phase-clock.py: expected time, waiting, restarts, and the two scripts that drive it.

Approach: a throwaway projects root with real git repos: `biz/docs` holds the plans, `biz/app` the
code. Commits carry fixed dates and `--now` fixes the clock. The arithmetic is held through the
command line; the hooks run through stamp-executed-by.sh and plans-index.py status themselves.
"""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest

from _helpers import REPO, load, run

T0 = 1_790_000_000
H = 3600
clock = load("phase-clock.py")


class Base(unittest.TestCase):
    def setUp(self):
        self.top = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.top)
        self.plans = os.path.join(self.top, "biz/docs/plans")
        os.makedirs(self.plans)
        self.app = os.path.join(self.top, "biz/app")
        os.makedirs(self.app)
        for repo in (self.app, os.path.dirname(self.plans)):
            self.git(repo, "init", "-q")
        with open(os.path.join(self.plans, "PLANS-INDEX.md"), "w") as fh:
            fh.write("# Index\n\n## Active\n\n| # | Status | Folder | Description | Created by |\n"
                     "|---|--------|--------|-------------|------------|\n"
                     "| 9 | 🔲 Draft | `9-thing/` | the scope | t |\n"
                     "| 9.1 | 🔲 Draft | `9-thing/` | a phase | t |\n")
        self.plan = self.make_plan("9.1", 4)
        self.env = dict(os.environ, VERIFY_PROJECTS=self.top)

    def git(self, repo, *args, at=None):
        env = dict(os.environ)
        if at:
            env.update(GIT_AUTHOR_DATE=f"{at} +0000", GIT_COMMITTER_DATE=f"{at} +0000")
        subprocess.run(["git", "-C", repo, "-c", "user.name=T", "-c", "user.email=t@example.invalid", *args],
                       check=True, capture_output=True, env=env)

    def make_plan(self, unit, tasks, folder="9-thing"):
        os.makedirs(os.path.join(self.plans, folder), exist_ok=True)
        path = os.path.join(self.plans, folder, f"{unit}-thing-PLAN.md")
        with open(path, "w") as fh:
            fh.write(f"# {unit}\n\n**Created by:** T\n\n" + "".join(f"### Task {i}: x\n" for i in range(tasks)))
        return path

    def commits(self, unit, *ats):
        for at in ats:
            self.git(self.app, "commit", "-q", "--allow-empty", "-m", f"fix: [{unit} Task 1] x", at=at)

    def clock(self, cmd, *args, now=T0):
        p = run("phase-clock.py", cmd, *args, "--now", str(now), env=self.env)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout

    def show(self, now=T0):
        return json.loads(self.clock("show", "--scope", os.path.dirname(self.plan), "--unit", "9.1", "--json", now=now))[0]

    def past(self, n, per_task, began, folder="1-past"):
        """n finished phases of 2 tasks each, in the record of another scope."""
        os.makedirs(os.path.join(self.plans, folder), exist_ok=True)
        with open(os.path.join(self.plans, folder, "times.jsonl"), "a") as fh:
            for i in range(n):
                fh.write(json.dumps({"event": "finish", "unit": f"1.{i}", "at": began + i * 10 + 5, "began": began + i * 10,
                                     "tasks": 2, "commits": 5, "worked_hours": 2 * per_task, "waiting_hours": 0,
                                     "paused_hours": 0, "source": "from history"}) + "\n")


class Estimate(Base):
    def test_same_input_gives_the_same_estimate(self):
        self.past(5, 1.0, T0 - 90 * H)
        first = self.clock("estimate", self.plan)
        self.assertIn("expected 4.0 h (4 tasks, last 5 phases)", first)
        self.assertEqual({first}, {self.clock("estimate", self.plan) for _ in range(3)})

    def test_estimate_follows_faster_recent_phases(self):
        self.past(40, 1.0, T0 - 90 * H)
        self.assertIn("expected 4.0 h", self.clock("estimate", self.plan))
        self.past(40, 0.5, T0 - 50 * H, "2-faster")
        self.assertIn("expected 2.0 h", self.clock("estimate", self.plan))

    def test_estimate_is_fixed_once_the_phase_starts(self):
        self.past(5, 1.0, T0 - 90 * H)
        self.clock("estimate", self.plan)
        self.past(40, 0.5, T0 - 50 * H, "2-faster")
        self.assertIn("expected 2.0 h", self.clock("start", self.plan))     # worked out again at the start
        self.past(40, 3.0, T0 + 10, "3-slower")
        self.assertIn("expected 2.0 h, fixed", self.clock("estimate", self.plan, now=T0 + 9 * H))
        self.assertEqual(self.show(T0 + 9 * H)["expected_hours"], 2.0)

    def test_no_history_is_two_hours_and_says_so(self):
        self.assertIn("expected 2.0 h (4 tasks, no history)", self.clock("estimate", self.plan))

    def test_nearest_half_hour(self):
        for per_task, hours in ((0.31, 1.0), (0.32, 1.5), (0.01, 0.5)):
            past = [{"began": 1, "ended": 2, "tasks": 1, "worked_hours": per_task}]
            self.assertEqual(clock.expected(4, past, 9)[0], hours)


class Working(Base):
    def test_waiting_is_not_counted_as_work(self):
        self.clock("start", self.plan)
        self.commits("9.1", T0 + 1800, T0 + 1800 + H)
        self.clock("wait", self.plan, "--card", "a", now=T0 + 1800 + 600)
        self.clock("wait", self.plan, "--card", "b", now=T0 + 1800 + 900)      # overlaps, counts once
        self.clock("resume", self.plan, "--card", "a", now=T0 + 1800 + 1800)
        self.clock("resume", self.plan, "--card", "b", now=T0 + 1800 + 2400)
        self.clock("finish", self.plan, now=T0 + 1800 + H)
        got = self.show()
        self.assertEqual((got["worked_hours"], got["waiting_hours"], got["paused_hours"]), (1.0, 0.5, 0.0))

    def test_an_open_card_shows_as_waiting(self):
        self.clock("start", self.plan)
        self.commits("9.1", T0 + 1800)
        self.clock("wait", self.plan, now=T0 + 1800)
        got = self.show(T0 + 1800 + 5 * H)
        self.assertEqual((got["state"], got["worked_hours"], got["waiting_hours"]), ("waiting", 0.5, 5.0))

    def test_a_long_gap_is_paused_not_work(self):
        self.clock("start", self.plan)
        self.commits("9.1", T0 + 1800, T0 + 1800 + 8 * H)
        self.clock("finish", self.plan, now=T0 + 1800 + 8 * H)
        got = self.show()
        self.assertEqual((got["worked_hours"], got["paused_hours"]), (0.5, 8.0))

    def test_a_restart_keeps_earlier_time(self):
        self.clock("start", self.plan)
        self.commits("9.1", T0 + 1800, T0 + 1800 + H)
        self.clock("finish", self.plan, now=T0 + 1800 + H)
        self.assertEqual(self.show()["worked_hours"], 1.5)
        self.assertIn("continues", self.clock("start", self.plan, now=T0 + 20 * H))
        self.commits("9.1", T0 + 20 * H, T0 + 21 * H)
        self.clock("finish", self.plan, now=T0 + 21 * H)
        got = self.show()
        self.assertEqual((got["worked_hours"], got["began"]), (2.5, T0))

    def test_same_number_in_another_business_is_not_counted(self):
        other = os.path.join(self.top, "else/app")
        os.makedirs(other)
        self.git(other, "init", "-q")
        self.git(other, "commit", "-q", "--allow-empty", "-m", "fix: [9.1] x", at=T0 + 3000)
        self.clock("start", self.plan)
        self.assertEqual(self.show(T0 + 9 * H)["worked_hours"], 0)


class History(Base):
    def test_fill_marks_finished_phases_once_and_leaves_running_ones(self):
        self.make_plan("8.1", 2, "archive/8-old")
        self.commits("8.1", T0, T0 + H, T0 + 2 * H)
        self.commits("9.1", T0, T0 + H, T0 + 2 * H)      # its row says Draft
        self.assertIn("1 past phases filled", self.clock("history"))
        with open(os.path.join(self.plans, "archive/8-old/times.jsonl")) as fh:
            rec = json.loads(fh.read())
        self.assertEqual((rec["source"], rec["worked_hours"], rec["tasks"]), ("from history", 2.5, 2))
        self.assertFalse(os.path.exists(os.path.join(self.plans, "9-thing/times.jsonl")))
        self.assertIn("0 past phases filled", self.clock("history"))

    def test_a_second_clone_and_an_enclosing_repo_claim_no_plans(self):
        docs = os.path.dirname(self.plans)
        self.make_plan("8.1", 2, "archive/8-old")
        self.git(docs, "add", "-A")
        self.git(docs, "commit", "-qm", "docs: plans", at=T0)
        self.git(docs, "remote", "add", "origin", "https://example.invalid/docs.git")
        clone = shutil.copytree(docs, os.path.join(self.top, "biz/docs-second"))
        self.git(os.path.join(self.top, "biz"), "init", "-q")
        self.commits("8.1", T0, T0 + H, T0 + 2 * H)
        self.assertIn("1 past phases filled", self.clock("history"))
        self.assertTrue(os.path.exists(os.path.join(self.plans, "archive/8-old/times.jsonl")))
        self.assertFalse(os.path.exists(os.path.join(clone, "plans/archive/8-old/times.jsonl")))

    def test_a_scope_open_in_the_second_clone_still_finds_its_commits(self):
        docs = os.path.dirname(self.plans)
        self.git(docs, "remote", "add", "origin", "https://example.invalid/docs.git")
        clone = shutil.copytree(docs, os.path.join(self.top, "biz/docs-second"))
        plan = os.path.join(clone, "plans/9-thing/9.1-thing-PLAN.md")
        self.clock("start", plan)
        self.commits("9.1", T0 + 1800, T0 + 1800 + H)
        self.assertIn("worked 1.5 h", self.clock("finish", plan, now=T0 + 1800 + H))

    def test_nothing_is_saved_inside_ai_skills(self):
        d = tempfile.mkdtemp(dir=REPO, prefix=".clock-test-")
        self.addCleanup(shutil.rmtree, d)
        plan = shutil.copy(self.plan, d)
        self.assertIn("never go into ai-skills", self.clock("start", plan))
        self.assertEqual(os.listdir(d), [os.path.basename(plan)])


class StartsAndStopsItself(Base):
    def stamp(self):
        self.git(os.path.dirname(self.plans), "config", "user.name", "Ann")
        return run("stamp-executed-by.sh", self.plan, env=self.env)

    def done(self, status="✅ Done"):
        return run("plans-index.py", "status", os.path.join(self.plans, "PLANS-INDEX.md"), "--num", "9.1",
                   "--status", status, env=self.env)

    def events(self):
        path = os.path.join(self.plans, "9-thing/times.jsonl")
        if not os.path.exists(path):
            return []
        with open(path) as fh:
            return [json.loads(line)["event"] for line in fh]

    def test_the_stamp_starts_it_and_done_stops_it(self):
        p = self.stamp()
        self.assertEqual((p.returncode, p.stdout[:8]), (0, "stamped:"), p.stderr)
        self.assertEqual(self.events(), ["start"])
        self.commits("9.1", int(time.time()))
        p = self.done("🟡 In progress")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.events(), ["start"])
        self.assertEqual(self.done().returncode, 0)
        self.assertEqual(self.events(), ["start", "finish"])

    def test_a_name_already_there_still_starts_it(self):
        self.stamp()
        os.remove(os.path.join(self.plans, "9-thing/times.jsonl"))
        p = self.stamp()
        self.assertTrue(p.stdout.startswith("unchanged:"), p.stdout)
        self.assertEqual(self.events(), ["start"])

    def test_a_broken_clock_warns_and_stops_neither_script(self):
        with open(os.path.join(self.plans, "9-thing/times.jsonl"), "w") as fh:
            fh.write("not json\n")
        p = self.stamp()
        self.assertEqual((p.returncode, p.stdout[:8]), (0, "stamped:"))
        self.assertIn("WARN the phase clock did not start", p.stderr)
        p = self.done()
        self.assertEqual(p.returncode, 0)
        self.assertIn("WARN the phase clock did not stop", p.stderr)
        with open(os.path.join(self.plans, "PLANS-INDEX.md")) as fh:
            self.assertIn("| 9.1 | ✅ Done |", fh.read())


if __name__ == "__main__":
    unittest.main()
