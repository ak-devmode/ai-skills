"""verify/scripts/judge.py — the judge only sees disk, and only well-formed answers land.

Approach: a real runner run over a throwaway repo with a runner row, a judge row and a
declared-unreachable row, then prepare / record / report exactly as /verify calls them.
The judge's answer is a fixture file — the executor (codex or the Claude fallback) is
not what is under test here; the plumbing both of them share is.
"""

import glob
import json
import os
import subprocess
import tempfile
import unittest

from _helpers import load, run, script

JUDGE = "verify/scripts/judge.py"
HEADER = ("| check_id | deliverable | owner | class | check | repo | dir | env | timeout | rung "
          "| unreachable_ok | evidence |\n|---|---|---|---|---|---|---|---|---|---|---|---|\n")
ROWS = ("| ok | builds | 9.1 | B | `true` | svc | . | - | - | 4 | no | ev |\n"
        "| jr | scope deliverables landed | 9.1 | B | judge | svc | . | - | - | 2 | no | ev |\n"
        "| away | live check | 9.1 | B | `exit 3` | svc | . | - | - | 4 | yes: env flaps | ev |\n")


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def git(path, *args):
    return subprocess.run(["git", "-C", path, "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


class TestJudge(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.projects = os.path.join(self.tmp.name, "projects")
        self.svc = os.path.join(self.projects, "svc")
        os.makedirs(self.svc)
        git(self.projects, "init", "-q", "-b", "main")
        git(self.svc, "init", "-q", "-b", "main")
        git(self.svc, "commit", "-q", "--allow-empty", "-m", "base")
        self.base = git(self.svc, "rev-parse", "HEAD")
        git(self.svc, "commit", "-q", "--allow-empty", "-m", "work")
        self.scope = os.path.join(self.projects, "plans", "9-x")
        os.makedirs(os.path.join(self.scope, "artifacts"))
        with open(os.path.join(self.scope, "finish-conditions.md"), "w") as fh:
            fh.write(f"**Schema version:** verify/1\n**Revision:** 1\n\n{HEADER}{ROWS}")
        with open(os.path.join(self.scope, "scope.md"), "w") as fh:
            fh.write("# scope\n")
        self.env = dict(os.environ, VERIFY_PROJECTS=self.projects)
        self.log = os.path.join(self.scope, "artifacts", "verify-9.1.jsonl")
        p = run("verify-run.py", "run", "--table", os.path.join(self.scope, "finish-conditions.md"),
                "--log", self.log, "--owner", "9.1", env=self.env)
        self.rid = p.stdout.split("run_id: ")[1].split()[0]

    def tearDown(self):
        self.tmp.cleanup()

    def ledger(self, sha):
        with open(os.path.join(self.scope, "closeout-prep.md"), "w") as fh:
            fh.write(f"## Phase 1: x\n\n- base: 9.1 svc {sha}\n")

    def judge(self, cmd, *extra):
        # cwd = the temp dir: judge.py writes its run-cap packet into the cwd's outbox, and a test
        # run from a real checkout left one-way "verify run cap reached" cards there (2026-10-28)
        return run(JUDGE, cmd, "--scope", self.scope, "--unit", "9.1", "--run-id", self.rid, *extra,
                   env=self.env, cwd=self.tmp.name)

    def answer(self, **over):
        doc = {"verdicts": [{"check_id": c, "verdict": "pass", "rung_reached": r, "reason": f"checked {c}"}
                            for c, r in (("ok", 4), ("jr", 2), ("away", 4))],
               "findings": [{"check_id": "jr", "lens": "over-build", "severity": "low", "where": "a.py:1",
                             "text": "registry for one caller"}],
               "nit_checks": [], "lever_candidates": [], "feature_map": "n/a"}
        doc.update(over)
        path = os.path.join(self.tmp.name, "answer.json")
        with open(path, "w") as fh:
            json.dump(doc, fh)
        return path

    def records(self, state):
        with open(self.log) as fh:
            return [r for r in map(json.loads, fh) if r["run_state"] == state]

    # ---- prepare
    def test_prepare_renders_from_disk(self):
        self.ledger(self.base)
        out = os.path.join(self.tmp.name, "work")
        p = self.judge("prepare", "--out-dir", out)
        self.assertEqual(p.returncode, 0, p.stderr)
        prompt = read(p.stdout.split("prompt: ")[1].split()[0])
        self.assertNotIn("{{", prompt)
        for cid in ("| ok | runner | 4 |", "| jr | judge | 2 |", "| away | runner | 4 |"):
            self.assertIn(cid, prompt)
        self.assertIn(f"`{self.base}..", prompt)
        self.assertIn("(1 commits)", prompt)
        self.assertIn(self.rid, prompt)

    def strip_ran_at(self):
        # as if no runner row executed in svc: the judge rows-only case
        with open(self.log) as fh:
            recs = [json.loads(x) for x in fh]
        for r in recs:
            r["ran_at"] = None
        with open(self.log, "w") as fh:
            fh.writelines(json.dumps(r) + "\n" for r in recs)

    def review(self, rng):
        with open(os.path.join(self.scope, "artifacts", "review-9.1.jsonl"), "w") as fh:
            fh.write(json.dumps({"record": "review", "review_id": "9.1-r1", "range": {"svc": rng}}) + "\n")

    def prepare(self, name, *extra):
        p = self.judge("prepare", "--out-dir", os.path.join(self.tmp.name, name.replace(" ", "-")), *extra)
        return p, (read(p.stdout.split("prompt: ")[1].split()[0]) if p.returncode == 0 else p.stdout + p.stderr)

    def test_prepare_reads_up_to_where_the_rows_ran(self):
        # §4.3a: the judge's range ends where this run's rows executed (`ran_at`), pinned or not;
        # a review recorded later, or a --range ending elsewhere, never moves it (r2-02, r3-01)
        self.ledger(self.base)
        work = git(self.svc, "rev-parse", "HEAD")  # setUp's run executed here, unpinned
        git(self.svc, "commit", "-q", "--allow-empty", "-m", "later work")
        later = git(self.svc, "rev-parse", "HEAD")
        self.review(f"{work}..{later}")
        cases = [("executed head wins", (), 0, f"`{self.base}..{work}` (1 commits)"),
                 ("conflicting --range refused", ("--range", f"svc={self.base}..{later}"), 3, "ends where this run")]
        for name, extra, code, want in cases:
            with self.subTest(case=name):
                p, got = self.prepare(name, *extra)
                self.assertEqual(p.returncode, code, p.stdout + p.stderr)
                self.assertIn(want, got)

    def test_prepare_reads_legacy_records_where_they_ran(self):
        # records written before ran_at: an executed row's pin, else its sha, ends the range;
        # the latest review never does (review r4-02)
        self.ledger(self.base)
        work = git(self.svc, "rev-parse", "HEAD")
        git(self.svc, "commit", "-q", "--allow-empty", "-m", "later")
        later = git(self.svc, "rev-parse", "HEAD")
        self.review(f"{work}..{later}")
        for name, pin in (("pinned legacy", {"sha": work, "source": "review 9.1-r0 (detached worktree)"}),
                          ("unpinned legacy", None)):
            with self.subTest(case=name):
                with open(self.log) as fh:
                    recs = [json.loads(x) for x in fh]
                for r in recs:
                    r.pop("ran_at", None)
                    r["pin"] = pin if r["command"] != "judge" else None
                with open(self.log, "w") as fh:
                    fh.writelines(json.dumps(r) + "\n" for r in recs)
                p, got = self.prepare(name)
                self.assertEqual(p.returncode, 0, got)
                self.assertIn(f"`{self.base}..{work}` (1 commits)", got)

    def test_prepare_without_executed_rows_falls_back(self):
        # judge rows alone: an explicit --range, else the reviewed head, else HEAD (r3-05)
        self.ledger(self.base)
        work = git(self.svc, "rev-parse", "HEAD")
        git(self.svc, "commit", "-q", "--allow-empty", "-m", "another unit")
        self.strip_ran_at()
        cases = [("reviewed head", f"{self.base}..{work}", (), 0, f"`{self.base}..{work}` (1 commits)"),
                 ("reviewed head not in the clone", f"{self.base}..{'f' * 40}", (), 3, "head is not in svc"),
                 ("explicit --range wins over a missing reviewed head", f"{self.base}..{'f' * 40}",
                  ("--range", f"svc={self.base}..{work}"), 0, f"`{self.base}..{work}` (1 commits)")]
        for name, rng, extra, code, want in cases:
            with self.subTest(case=name):
                self.review(rng)
                p, got = self.prepare(name, *extra)
                self.assertEqual(p.returncode, code, p.stdout + p.stderr)
                self.assertIn(want, got)

    # ---- prepare --lean (plan 7)
    def commit_file(self, name, lines):
        with open(os.path.join(self.svc, name), "w") as fh:
            fh.write("".join(f"{x}\n" for x in lines))
        git(self.svc, "add", "-A")
        git(self.svc, "commit", "-q", "-m", name)
        # the runner runs after the unit's commits, as /verify does: its rows' ran_at ends the
        # judge's range (§4.3a), so a run taken before this commit would not show it
        p = run("verify-run.py", "run", "--table", os.path.join(self.scope, "finish-conditions.md"),
                "--log", self.log, "--owner", "9.1", env=self.env)
        self.rid = p.stdout.split("run_id: ")[1].split()[0]

    def prepared(self, *flags):
        p = self.judge("prepare", "--out-dir", os.path.join(self.tmp.name, "w"), *flags)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout, read(p.stdout.split("prompt: ")[1].split()[0])

    def test_lean_bundle_is_the_full_prompt_plus_inlined_inputs(self):
        self.ledger(self.base)
        self.commit_file("app.sh", ["echo lean-marker"])
        _, full = self.prepared()
        out, lean = self.prepared("--lean")
        self.assertIn(full.rstrip(), lean)                         # the full rules, unchanged
        self.assertNotIn("You have no tools", full)
        self.assertNotRegex(lean, r"\{\{[A-Z_]+\}\}")
        self.assertIn("You have no tools for this run", lean.split("# You are the verification judge")[0])
        inlined = lean.split("## Inlined inputs")[1]
        self.assertIn("# scope", inlined)
        self.assertIn("| jr |", inlined)                           # the table
        self.assertIn(self.rid, inlined)                           # this run's records
        self.assertIn("+echo lean-marker", inlined)                # the diff
        self.assertIn("app.sh", inlined)                           # and its stat
        self.assertIn("not inlined: 0 item(s)", out)
        self.assertIn("effort: n/a", out)

    def test_lean_bundle_inlines_the_units_plan(self):
        # review 7.1-r1-02: a standalone plan's scope.md may only point at the plan
        self.ledger(self.base)
        self.commit_file("app.sh", ["echo x"])
        for name, text in (("9.1-thing-PLAN.md", "unit-plan-marker"), ("9.2-other-PLAN.md", "sibling-marker")):
            with open(os.path.join(self.scope, name), "w") as fh:
                fh.write(text + "\n")
        _, lean = self.prepared("--lean")
        self.assertIn("unit-plan-marker", lean)
        self.assertNotIn("sibling-marker", lean)

    def test_lean_verdict_log_limit_applies_to_this_run_only(self):
        # review 7.1-r1-07: a long log of earlier runs must not push this run's records out
        self.ledger(self.base)
        self.commit_file("app.sh", ["echo x"])
        with open(self.log, "a") as fh:
            fh.write(("{\"run_id\": \"old\", \"pad\": \"" + "x" * 1000 + "\"}\n") * 60)
        out, lean = self.prepared("--lean")
        self.assertIn(self.rid, lean.split("## Inlined inputs")[1])
        self.assertNotIn("Verdict log", lean.split("# You are the verification judge")[0])

    def test_logged_decisions_reach_the_judge(self):
        # plan 7.1-11: a user decision or an `#### Unplanned:` entry is recorded scope
        self.ledger(self.base)
        self.commit_file("app.sh", ["echo x"])
        with open(os.path.join(self.scope, "progress.md"), "w") as fh:
            fh.write("# progress\n\n## Session\n\nchatty-session-marker\n\n"
                     "### Decision (Alex) — dates are dd/mm\n\ndecision-marker\n\n"
                     "#### Unplanned: daemon fix\n\nunplanned-marker\n\n### Task 1.2\n\ntask-marker\n")
        _, full = self.prepared()
        self.assertIn(f"- Progress: `{os.path.join(self.scope, 'progress.md')}`", full)
        self.assertIn("never flag it as unplanned", full)
        _, lean = self.prepared("--lean")
        inlined = lean.split("## Inlined inputs")[1]
        self.assertIn("decision-marker", inlined)
        self.assertIn("unplanned-marker", inlined)
        self.assertNotIn("chatty-session-marker", inlined)     # only recorded scope, not the whole log
        self.assertNotIn("task-marker", inlined)

    def test_refused_answer_writes_a_retry_prompt(self):
        # plan 7.1-12(a): one retry naming what was missing, before NOT-JUDGED
        self.ledger(self.base)
        _, _ = self.prepared()
        prompt = os.path.join(self.tmp.name, "w", f"judge-{self.rid}.md")
        short = self.answer(verdicts=[{"check_id": "ok", "verdict": "pass", "rung_reached": 4, "reason": "r"}])
        p = self.judge("record", "--judge", "codex gpt-test", "--input", short, "--prompt", prompt)
        self.assertEqual(p.returncode, 3)
        retry = p.stdout.split("retry-prompt: ")[1].split()[0]
        text = read(retry)
        self.assertTrue(text.startswith(read(prompt).rstrip()))           # the original prompt, intact
        self.assertIn("- no verdict for `jr`", text)
        self.assertIn("- no verdict for `away`", text)
        self.assertIn("NOT-JUDGED, never blocked", p.stderr)
        self.assertEqual(self.records("judged"), [])                      # still nothing recorded

    def test_lean_big_scope_inlines_only_the_units_phase(self):
        # plan 7.1-12(b): a scope over 40 KB is not dropped whole
        self.ledger(self.base)
        self.commit_file("app.sh", ["echo x"])
        with open(os.path.join(self.scope, "scope.md"), "w") as fh:
            fh.write("# scope\n\n## Context\n\n" + "filler " * 8000 + "\n\n## Phases\n\n"
                     "### Phase 1 — the work\n\nphase-one-marker\n\n### Phase 2 — later\n\nphase-two-marker\n\n"
                     "## Key Decisions Captured\n\ndecision-marker\n")
        out, lean = self.prepared("--lean")
        inlined = lean.split("## Inlined inputs")[1]
        self.assertIn("phase-one-marker", inlined)
        self.assertIn("decision-marker", inlined)
        self.assertNotIn("phase-two-marker", inlined)
        self.assertNotIn("filler filler", inlined)
        self.assertIn("only its phase 1 section and Key Decisions are inlined", lean.split("# You are")[0])

    def test_auto_decided_row_never_reaches_the_judge(self):
        # plan 7.1-12(c): a runner-decided row is not in the prompt and not a required verdict
        with open(os.path.join(self.scope, "finish-conditions.md"), "w") as fh:
            fh.write(f"**Schema version:** verify/1\n**Revision:** 1\n\n{HEADER}{ROWS}"
                     "| p1-rejections-justified | rejections right | 9.1 | B | judge | svc | . | - | - | 2 | no | ev |\n")
        p = run("verify-run.py", "run", "--table", os.path.join(self.scope, "finish-conditions.md"),
                "--log", self.log, "--owner", "9.1", env=self.env)
        self.rid = p.stdout.split("run_id: ")[1].split()[0]
        self.ledger(self.base)
        _, prompt = self.prepared()
        self.assertNotIn("p1-rejections-justified", prompt)
        p = self.judge("record", "--judge", "codex gpt-test", "--input", self.answer())   # ok/jr/away only
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_lean_bundle_past_the_cap_lists_never_cuts(self):
        self.ledger(self.base)
        self.commit_file("big.txt", [f"line {i}" for i in range(1600)])
        self.commit_file("small.sh", ["echo small"])
        out, lean = self.prepared("--lean")
        self.assertIn("not inlined: 1 item(s)", out)
        self.assertIn("svc: `big.txt` — 1,600 changed lines", lean.split("# You are the verification judge")[0])
        self.assertNotIn("line 1599", lean)
        self.assertIn("+echo small", lean)

    def test_prepare_refuses_empty_range(self):
        self.ledger(git(self.svc, "rev-parse", "HEAD"))
        p = self.judge("prepare")
        self.assertEqual(p.returncode, 3)
        self.assertIn("range is empty", p.stderr)
        self.assertIn("cause    · code", p.stderr)

    def test_prepare_needs_a_range(self):
        p = self.judge("prepare")
        self.assertEqual(p.returncode, 3)
        self.assertIn("no revision range for svc", p.stderr)
        ok = self.judge("prepare", "--range", f"svc={self.base}..HEAD")
        self.assertEqual(ok.returncode, 0, ok.stderr)

    def test_prepare_commitless_unit(self):
        # 5.3-r1-02: a unit that declares no commits is judged on evidence, not refused
        p = self.judge("prepare", "--no-commits")
        self.assertEqual(p.returncode, 0, p.stderr)
        prompt = read(p.stdout.split("prompt: ")[1].split()[0])
        self.assertIn("none — the unit declares no commits", prompt)
        self.ledger(git(self.svc, "rev-parse", "HEAD"))          # a base with 0 commits: fine
        self.assertEqual(self.judge("prepare", "--no-commits").returncode, 0)

    def test_no_commits_cannot_hide_real_commits(self):
        self.ledger(self.base)                                  # 1 commit in range
        p = self.judge("prepare", "--no-commits")
        self.assertEqual(p.returncode, 3)
        self.assertIn("--no-commits contradicts the ledger", p.stderr)

    # ---- record
    def test_record_lands_verdicts_and_raw_output(self):
        p = self.judge("record", "--judge", "codex gpt-test", "--input", self.answer())
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual({r["check_id"] for r in self.records("judged")}, {"ok", "jr", "away"})
        raw = os.path.join(self.scope, "artifacts", f"verify-9.1-judge-{self.rid}.json")
        self.assertEqual(json.loads(read(raw))["judge"], "codex gpt-test")

    def test_record_rejects_malformed_answers(self):
        cases = {
            "missing check": dict(verdicts=[{"check_id": "ok", "verdict": "pass", "rung_reached": 4, "reason": "x"}]),
            "unknown check": dict(verdicts=[{"check_id": c, "verdict": "pass", "rung_reached": 4, "reason": "x"}
                                            for c in ("ok", "jr", "away", "zzz")]),
            "bad lens": dict(findings=[{"check_id": "ok", "lens": "vibes", "severity": "low", "where": "x", "text": "y"}]),
            "finding on unknown check": dict(findings=[{"check_id": "nope", "lens": "evidence", "severity": "low",
                                                        "where": "x", "text": "y"}]),
            "bad feature_map": dict(feature_map="fine"),
            # 5.2-r1-06: shape is enforced from the schema file, before anything lands
            "finding missing where/text": dict(findings=[{"check_id": "jr", "lens": "evidence", "severity": "low"}]),
            "malformed lever candidate": dict(lever_candidates=[{"check_id": "away"}]),
            "lever on unknown check": dict(lever_candidates=[{"lever_id": "x-gap", "check_id": "zzz",
                                                              "gap": "g", "lever": "l"}]),
            "lever_id not kebab": dict(lever_candidates=[{"lever_id": "Pinned SHA", "check_id": "away",
                                                          "gap": "g", "lever": "l"}]),
            "findings is null": dict(findings=None),
            "verdicts is an object": dict(verdicts={}),
        }
        for name, over in cases.items():
            with self.subTest(case=name):
                p = self.judge("record", "--judge", "codex gpt-test", "--input", self.answer(**over))
                self.assertEqual(p.returncode, 3, p.stdout)
                self.assertIn("nothing recorded", p.stderr)
                self.assertIn("none malformed judge output", p.stderr)
        self.assertEqual(self.records("judged"), [])

    # ---- report
    def test_weak_row_never_keeps_an_unproved_pass(self):  # 10.5-r1-01
        with open(os.path.join(os.path.dirname(script(JUDGE)), "..", "prompts", "judge.md")) as fh:
            prompt = fh.read()
        self.assertIn("`weak-row` never keeps a `pass` the evidence does\n  not support", prompt)

    def test_weak_row_is_a_lens_and_reported_without_failing_the_check(self):  # scope 10.5
        self.ledger(self.base)
        weak = {"check_id": "ok", "lens": "weak-row", "severity": "medium", "where": "finish-conditions.md",
                "text": "existence check for a behaviour deliverable; run the endpoint instead"}
        p = self.judge("record", "--judge", "claude-fallback x", "--input", self.answer(findings=[weak]))
        self.assertEqual(p.returncode, 0, p.stderr)
        run("verify-run.py", "finalize", "--log", self.log, "--run-id", self.rid, env=self.env)
        self.judge("report")
        text = read(os.path.join(self.scope, "artifacts", "verify-9.1-report.md"))
        self.assertIn("**medium** · weak-row · `ok`", text)

    def test_report(self):
        self.ledger(self.base)
        self.judge("record", "--judge", "claude-fallback codex not authed", "--input", self.answer())
        run("verify-run.py", "finalize", "--log", self.log, "--run-id", self.rid, env=self.env)
        p = self.judge("report", "--mode", "mode: full (env)")
        self.assertEqual(p.returncode, 0, p.stderr)
        text = read(os.path.join(self.scope, "artifacts", "verify-9.1-report.md"))
        self.assertIn("**mode: full (env)**", text.split("**Run:**")[0])   # plan 7 §2.1: the header names the mode
        self.assertIn("**Judge:** claude-fallback codex not authed", text)
        self.assertIn("| jr | pass | 2/2 |", text)
        self.assertIn("**low** · over-build · `jr`", text)
        # an unreachable row is always a lever candidate, keyed for a cross-scope match
        self.assertIn("- `away` — `away-verified-unreachable` · gap:", text)
        self.assertIn("⚠ judge: claude-fallback codex not authed", text)
        # the block list lives in the report; the marker carries a count and a pointer (§5.4)
        self.assertIn("## 5. Gate blocks\n\n- `review:svc` — commits in range were never reviewed", text)
        self.assertIn("⚠ verify advisory: 1 blocked — see verdict-gate.py --unit 9.1", text)
        p = self.judge("report")  # a second run finds the report and points at it
        self.assertIn("⚠ verify advisory: 1 blocked — see artifacts/verify-9.1-report.md", p.stdout)
        self.assertNotIn("(review:svc", p.stdout)

    def test_a_lanes_review_log_reaches_the_judge(self):
        # WellMed 246.4: the phase's rejections and nits sit in its lanes' logs (§6.6)
        self.ledger(self.base)
        for unit in ("9.1-lab", "9.10-x"):
            with open(os.path.join(self.scope, "artifacts", f"review-{unit}.jsonl"), "w") as fh:
                for r in ({"record": "finding", "finding_id": f"{unit}-r1-01", "severity": "note", "file": "a.py",
                           "line": 3, "text": "comment drift"},
                          {"record": "disposition", "finding_id": f"{unit}-r1-01", "disposition": "accepted",
                           "reason": "wording"}):
                    fh.write(json.dumps(r) + "\n")
        _, prompt = self.prepared()
        self.assertIn("review-9.1-lab.jsonl`", prompt)
        self.assertIn("`9.1-lab-r1-01` · note · a.py:3", prompt)
        self.assertNotIn("9.10-x", prompt)

    def test_a_judge_only_repo_reviewed_in_a_lane_needs_a_named_head(self):
        # review adhoc-01: no row ran there, so only --range says which head is the phase's
        self.ledger(self.base)
        self.prepared()
        recs = [json.loads(x) for x in read(self.log).splitlines()]
        with open(self.log, "w") as fh:
            fh.writelines(json.dumps(dict(r, command="judge", ran_at=None)) + "\n" for r in recs)
        with open(os.path.join(self.scope, "artifacts", "review-9.1-lab.jsonl"), "w") as fh:
            fh.write(json.dumps({"record": "review", "review_id": "9.1-lab-r1", "range": {"svc": "a..b"}}) + "\n")
        p = self.judge("prepare")
        self.assertEqual(p.returncode, 3, p.stdout)
        self.assertIn("reviewed in lanes", p.stderr)

    def test_accepted_nits_are_spot_checked_inside_the_run(self):
        # Alex 2026-10-18 (verify-contracts §4.4.1): one judge line per accepted nit, in the same
        # run; only `misfiled` surfaces, as a finding of the run — no gate block, no new run
        self.ledger(self.base)
        review = os.path.join(self.scope, "artifacts", "review-9.1.jsonl")
        with open(review, "w") as fh:
            for r in ({"record": "finding", "finding_id": "9.1-r1-01", "severity": "note", "file": "a.py", "line": 3,
                       "text": "comment says retries 3"},
                      {"record": "finding", "finding_id": "9.1-r1-02", "severity": "should-fix", "file": "b.py",
                       "line": 9, "text": "no tenant filter"},
                      {"record": "disposition", "finding_id": "9.1-r1-01", "disposition": "accepted",
                       "reason": "comment drift"},
                      {"record": "disposition", "finding_id": "9.1-r1-02", "disposition": "accepted",
                       "reason": "wording"}):
                fh.write(json.dumps(r) + "\n")
        _, prompt = self.prepared()
        self.assertIn("`9.1-r1-02` · should-fix · b.py:9 — no tenant filter · accepted as: wording", prompt)
        nit = lambda fid, v: {"finding_id": fid, "verdict": v, "reason": f"looked at {fid}"}
        for name, checks, problem in (
                ("one skipped", [nit("9.1-r1-01", "nit")], "no nit_check for accepted nit `9.1-r1-02`"),
                ("one invented", [nit("9.1-r1-01", "nit"), nit("9.1-r1-02", "nit"), nit("9.1-r1-09", "nit")],
                 "`9.1-r1-09`, which is not an accepted nit")):
            with self.subTest(case=name):
                p = self.judge("record", "--judge", "codex gpt-test", "--input", self.answer(nit_checks=checks))
                self.assertEqual(p.returncode, 3, p.stdout)
                self.assertIn(problem, p.stderr)
        both = [nit("9.1-r1-01", "nit"), nit("9.1-r1-02", "misfiled")]
        p = self.judge("record", "--judge", "codex gpt-test", "--input", self.answer(nit_checks=both))
        self.assertEqual(p.returncode, 0, p.stderr)
        run("verify-run.py", "finalize", "--log", self.log, "--run-id", self.rid, env=self.env)
        p = self.judge("report")
        text = read(os.path.join(self.scope, "artifacts", "verify-9.1-report.md"))
        self.assertIn("- **medium** · nit-check · `9.1-r1-02` — misfiled: this is a defect", text)
        self.assertNotIn("`9.1-r1-01` — misfiled", text)
        self.assertIn("Accepted nits spot-checked: 2, 1 misfiled.", text)
        self.assertNotIn("9.1-r1-0", text.split("## 5. Gate blocks")[1])   # no gate block of its own
        self.assertNotIn("[CONVERGENCE]", p.stdout)                          # and no extra run

    def test_lean_judge_line_is_accepted_and_marked(self):
        self.ledger(self.base)
        p = self.judge("record", "--judge", "claude-lean mode lean (default)", "--input", self.answer())
        self.assertEqual(p.returncode, 0, p.stderr)
        run("verify-run.py", "finalize", "--log", self.log, "--run-id", self.rid, env=self.env)
        self.judge("report")
        text = read(os.path.join(self.scope, "artifacts", "verify-9.1-report.md"))
        self.assertIn("**Judge:** claude-lean mode lean (default)", text)
        self.assertIn("⚠ judge: claude-lean mode lean (default)", text)

    def test_run_cap_stops_from_the_second_run(self):
        # plan 7: the fix loop stops at 2 finalized runs, lean and full alike
        self.ledger(self.base)
        table = os.path.join(self.scope, "finish-conditions.md")
        for n, judge_line in ((1, "codex gpt-test"), (2, "claude-lean mode lean (default)"), (3, "codex gpt-test")):
            if n > 1:
                p = run("verify-run.py", "run", "--table", table, "--log", self.log, "--owner", "9.1", env=self.env)
                self.rid = p.stdout.split("run_id: ")[1].split()[0]
            self.judge("record", "--judge", judge_line, "--input", self.answer())
            run("verify-run.py", "finalize", "--log", self.log, "--run-id", self.rid, env=self.env)
            p = self.judge("report")
            text = read(os.path.join(self.scope, "artifacts", "verify-9.1-report.md"))
            with self.subTest(run=n):
                stop = f"[CONVERGENCE] verify 9.1 run {n} of 2: STOP"
                self.assertEqual(stop in p.stdout, n >= 2, p.stdout)
                self.assertEqual(stop in text.split("## 1. Checks")[0], n >= 2)

    def test_run_cap_stop_writes_a_packet(self):
        # scope 10 §4.2 / plan 10.2 Task 2.5: the STOP with a gate that is not a clean PASS emits one
        # one-way packet into the outbox of the repo the report runs in; run 1 emits none
        env = dict(self.env, CLAUDE_CODE_SESSION_ID="t-sess")
        env.pop("DECISION_QUEUE_URL", None)
        self.ledger(self.base)
        table = os.path.join(self.scope, "finish-conditions.md")
        seen = []
        for n in (1, 2):
            if n > 1:
                p = run("verify-run.py", "run", "--table", table, "--log", self.log, "--owner", "9.1", env=self.env)
                self.rid = p.stdout.split("run_id: ")[1].split()[0]
            self.judge("record", "--judge", "codex gpt-test", "--input", self.answer(verdicts=[
                {"check_id": c, "verdict": "fail", "rung_reached": 1, "reason": "x"} for c in ("ok", "jr", "away")]))
            run("verify-run.py", "finalize", "--log", self.log, "--run-id", self.rid, env=self.env)
            p = run(JUDGE, "report", "--scope", self.scope, "--unit", "9.1", "--run-id", self.rid,
                    cwd=self.svc, env=env)
            seen.append((p.stdout, sorted(glob.glob(os.path.join(self.svc, ".decision-queue", "outbox", "pk-*.json")))))
        self.assertEqual(seen[0][1], [])
        self.assertIn("PACKET pk-vf-9-1-", seen[1][0])
        (path,) = [f for f in seen[1][1] if not f.endswith(".state.json")]
        doc = json.load(open(path))
        schema_check = load("schema_check.py")
        self.assertEqual(schema_check.validate(doc), [])
        self.assertEqual((doc["door"], doc["type"]), ("one-way", "generic"))
        self.assertIn("run 2 of 2: STOP", doc["payload"]["body"])

    def test_report_propagates_a_gate_error(self):
        # 5.2-r1-05: a gate that errors must not become a successful report.
        self.ledger(self.base)
        self.judge("record", "--judge", "codex gpt-test", "--input", self.answer())
        run("verify-run.py", "finalize", "--log", self.log, "--run-id", self.rid, env=self.env)
        with open(os.path.join(self.scope, "finish-conditions.md"), "w") as fh:
            fh.write(f"**Schema version:** verify/1\n**Revision:** 1\n\n{HEADER}"
                     "| ok | builds | 9.1 | B |  | svc | . | - | - | 4 | no | ev |\n")  # blank check cell
        p = self.judge("report")
        self.assertEqual(p.returncode, 3, p.stdout)
        self.assertIn("[ERROR]", p.stderr)
        text = read(os.path.join(self.scope, "artifacts", "verify-9.1-report.md"))
        self.assertIn("GATE ERROR (exit 3)", text)


if __name__ == "__main__":
    unittest.main()
