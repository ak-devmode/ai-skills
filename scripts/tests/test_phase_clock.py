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
            self.git(repo, "remote", "add", "origin", f"https://example.invalid/biz/{os.path.basename(repo)}.git")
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

    def records(self, folder="9-thing"):
        path = os.path.join(self.plans, folder, "times.jsonl")
        if not os.path.exists(path):
            return []
        with open(path) as fh:
            return [json.loads(line) for line in fh]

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

    def test_waiting_before_the_first_commit_is_not_work(self):
        self.clock("start", self.plan)
        self.clock("wait", self.plan, now=T0 + 600)
        self.clock("resume", self.plan, now=T0 + 1500)
        self.commits("9.1", T0 + 1800)
        got = self.show(T0 + 1800)
        self.assertEqual((got["worked_hours"], got["waiting_hours"], got["paused_hours"]), (0.25, 0.25, 0.0))

    def test_finishing_changes_no_hours(self):
        end = T0 + 1800 + H
        self.clock("start", self.plan)
        self.commits("9.1", T0 + 1800, T0 + 3600)
        hours = lambda: {k: v for k, v in self.show(end).items() if k.endswith("_hours")}
        running = hours()
        self.assertEqual(running["worked_hours"], 1.0)       # the time since the last commit is not work yet
        self.clock("finish", self.plan, now=end)
        self.assertEqual(hours(), running)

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

    def test_an_empty_git_folder_is_no_repo(self):
        os.makedirs(os.path.join(self.top, "biz/.git/info"))
        self.clock("start", self.plan)
        self.commits("9.1", T0 + 1800)
        self.assertEqual(self.show(T0 + 1800)["worked_hours"], 0.5)

    def test_a_failed_git_log_saves_nothing(self):
        self.clock("start", self.plan)
        self.commits("9.1", T0 + 1800)
        with open(os.path.join(self.app, ".git/packed-refs"), "w") as fh:
            fh.write("broken\n")
        for cmd in (("finish", self.plan), ("show", "--scope", os.path.dirname(self.plan))):
            p = run("phase-clock.py", *cmd, "--now", str(T0 + H), env=self.env)
            self.assertEqual(p.returncode, 3, p.stdout)
            self.assertIn(self.app, p.stderr)
        self.assertEqual(len(self.records()), 1)


class CountTasks(Base):
    def count(self, text):
        with open(self.plan, "w") as fh:
            fh.write(text)
        return clock.tasks_in(self.plan)

    def test_every_published_task_format(self):
        fields = "- **Type**: AI\n- **Action**: x\n\n"
        phase, end = "## Phase 1: the Task engine\n\n", "### 🔲 CHECKPOINT: Task 1 done\n**Gate**: C\n"
        for name, text, want in (
                ("task headings", phase + "### Task 1.1: a\n" + fields + "### Task 1.R — Review\n" + end, 2),
                ("numbered headings", phase + "### 1.1 First change\n" + fields + "### 1.2 Second\n" + fields + "### 1.3 Third\n" + fields + end, 3),
                ("both", phase + "### 1.1 First\n" + fields + "### Task 1.V: Verify\n" + fields + end, 2),
                ("numbered prose is no task", "## 1. Context\n\ntext\n\n" + phase + "### 1.1 First\n" + fields, 1),
                ("checkboxes", "# x\n\n- [ ] a\n- [x] b\n", 2)):
            with self.subTest(name):
                self.assertEqual(self.count(text), want)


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
        clone = shutil.copytree(docs, os.path.join(self.top, "biz/docs-second"))
        self.git(os.path.join(self.top, "biz"), "init", "-q")
        self.commits("8.1", T0, T0 + H, T0 + 2 * H)
        self.assertIn("1 past phases filled", self.clock("history"))
        self.assertTrue(os.path.exists(os.path.join(self.plans, "archive/8-old/times.jsonl")))
        self.assertFalse(os.path.exists(os.path.join(clone, "plans/archive/8-old/times.jsonl")))

    def test_a_version_number_is_not_a_phase(self):
        self.make_plan("8.1", 2, "archive/8-old")
        for n, text in enumerate(("v1.94.8.1 fix(review): x (#3466)", "fix(ci): v8.1 image")):
            self.git(self.app, "commit", "-q", "--allow-empty", "-m", text, at=T0 + (90 + n) * 24 * H)
        self.commits("8.1", T0, T0 + H, T0 + 2 * H)
        self.assertIn("1 past phases filled", self.clock("history"))
        rec = self.records("archive/8-old")[0]
        self.assertEqual((rec["commits"], rec["worked_hours"], rec["paused_hours"]), (3, 2.5, 0.0))

    def test_a_scope_open_in_the_second_clone_still_finds_its_commits(self):
        docs = os.path.dirname(self.plans)
        clone = shutil.copytree(docs, os.path.join(self.top, "biz/docs-second"))
        plan = os.path.join(clone, "plans/9-thing/9.1-thing-PLAN.md")
        self.clock("start", plan)
        self.commits("9.1", T0 + 1800, T0 + 1800 + H)
        self.assertIn("worked 1.5 h", self.clock("finish", plan, now=T0 + 1800 + H))

    def test_commits_only_a_second_clone_has_are_counted(self):
        docs, second = os.path.dirname(self.plans), {}
        for repo in (docs, self.app):
            second[repo] = shutil.copytree(repo, os.path.join(self.top, "biz", "z-second-" + os.path.basename(repo)))
        plan = os.path.join(second[docs], "plans/9-thing/9.7-new-PLAN.md")   # a plan the first clone lacks
        shutil.copy(self.plan, plan)
        self.clock("start", plan)
        self.git(second[docs], "commit", "-q", "--allow-empty", "-m", "docs: [9.7 Task 1] x", at=T0 + 1800)
        self.git(second[self.app], "commit", "-q", "--allow-empty", "-m", "fix: [9.7 Task 2] x", at=T0 + 3600)
        self.commits("9.7", T0 + 5400)
        self.assertIn("worked 1.5 h", self.clock("finish", plan, now=T0 + 5400))

    def test_a_filled_in_phase_can_be_reopened(self):
        self.make_plan("8.1", 2, "archive/8-old")
        plan = os.path.join(self.plans, "archive/8-old/8.1-thing-PLAN.md")
        self.commits("8.1", T0, T0 + H, T0 + 2 * H)
        self.clock("history")
        self.assertIn("clock started, expected 2.5 h", self.clock("start", plan, now=T0 + 20 * H))
        self.assertIn("already running, expected 2.5 h", self.clock("start", plan, now=T0 + 20 * H))
        self.assertIn("expected 2.5 h, fixed", self.clock("estimate", plan, now=T0 + 20 * H))
        self.commits("8.1", T0 + 21 * H)
        self.assertIn("worked 2.5 h", self.clock("finish", plan, now=T0 + 21 * H))
        self.assertEqual(self.records("archive/8-old")[-1]["began"], T0 - 1800)

    def test_nothing_is_saved_in_a_public_or_unknown_repo(self):
        docs = os.path.dirname(self.plans)
        self.make_plan("8.1", 2, "archive/8-old")
        self.commits("8.1", T0, T0 + H, T0 + 2 * H)
        public = sorted(clock.vl.PUBLIC_REMOTES)[0]
        for url, code in ((f"git@github-alias:{public}.git", 0), (f"https://example.invalid/{public.upper()}", 0),
                          ("nonsense", 3), (None, 3)):
            if url:
                self.git(docs, "remote", "set-url", "origin", url)
            else:
                self.git(docs, "remote", "remove", "origin")
            for cmd in (("start", self.plan), ("estimate", self.plan), ("history",), ("history", "--dry-run")):
                with self.subTest(url=url, cmd=cmd[0]):
                    p = run("phase-clock.py", *cmd, "--now", str(T0), env=self.env)
                    self.assertEqual(p.returncode, code, p.stdout + p.stderr)
                    self.assertIn("not saved", p.stdout + p.stderr)
                    self.assertEqual(self.records() + self.records("archive/8-old"), [])

    def test_a_link_into_a_public_repo_is_judged_by_its_target(self):
        public = os.path.join(self.top, "pub")
        os.makedirs(public)
        self.git(public, "init", "-q")
        self.git(public, "remote", "add", "origin", f"https://example.invalid/{sorted(clock.vl.PUBLIC_REMOTES)[0]}")
        os.symlink(os.path.join(public, "times.jsonl"), os.path.join(self.plans, "9-thing/times.jsonl"))
        self.assertIn("not saved", self.clock("start", self.plan))
        self.assertEqual(os.listdir(public), [".git"])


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

    def test_a_clock_that_hangs_is_cut_off(self):
        d = os.path.join(self.top, "scripts")
        os.makedirs(d)
        with open(os.path.join(REPO, "scripts/stamp-executed-by.sh")) as fh:
            text = fh.read()
        self.assertEqual(text.count("CLOCK_LIMIT=120"), 1, "the script has no time limit on the clock")
        with open(os.path.join(d, "stamp-executed-by.sh"), "w") as fh:
            fh.write(text.replace("CLOCK_LIMIT=120", "CLOCK_LIMIT=1"))
        with open(os.path.join(d, "phase-clock.py"), "w") as fh:
            fh.write("import subprocess\nsubprocess.run(['sleep', '20'])\n")   # its child holds stderr open too
        self.git(os.path.dirname(self.plans), "config", "user.name", "Ann")
        t0 = time.time()
        p = subprocess.run(["bash", os.path.join(d, "stamp-executed-by.sh"), self.plan], capture_output=True, text=True)
        self.assertLess(time.time() - t0, 10)
        self.assertEqual((p.returncode, p.stdout[:8]), (0, "stamped:"), p.stderr)
        self.assertIn("WARN the phase clock did not start", p.stderr)
        self.assertNotIn("Traceback", p.stderr)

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
