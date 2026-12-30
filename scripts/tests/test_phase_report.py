"""phase-report.py (scope 10.5): one report per phase, composed from the records it already wrote.

Approach: build a throwaway scope with a finish table (written by finish-table.py init), a
verify report, a review log, a progress Decisions Log and a merge log; render it and check
each section reads its own source — rows from the table parser, the verify report and
verdict-gate.py's output embedded whole — and that a missing or damaged record says so,
never reads as zero (reframes 10.5-r1, 10.5-r2).
"""
import json
import os
import subprocess
import tempfile
import unittest

from _helpers import load, run

PUBLIC = sorted(load("verify_lib.py").PUBLIC_REMOTES)[0]


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def jl(*recs):
    return "".join(json.dumps(r) + "\n" for r in recs)


class PhaseReport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.projects = os.path.realpath(self.tmp.name)
        docs = os.path.join(self.projects, "team", "team-docs")
        self.scope = os.path.join(docs, "plans", "9-thing")
        os.makedirs(self.scope)
        subprocess.run(["git", "-C", docs, "init", "-q"], check=True)
        rows = os.path.join(self.tmp.name, "rows.jsonl")
        put(rows, json.dumps({"check_id": "p1-pipe", "deliverable": "accept A | B for every tenant",
                              "owner": "9.1", "check": "judge", "repo": "team/svc"}) + "\n")
        p = run("finish-table.py", "init", "--phase", "9.1=team/svc", "--rows", rows, "--scope", self.scope,
                "--projects", self.projects, "--by", "T")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.art = os.path.join(self.scope, "artifacts")

    def tearDown(self):
        self.tmp.cleanup()

    def report(self):
        p = run("phase-report.py", "--scope", self.scope, "--unit", "9.1", "--projects", self.projects, timeout=300)
        self.assertEqual(p.returncode, 0, p.stderr)
        with open(os.path.join(self.art, "phase-report-9.1.md"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), p.stdout)  # printed and kept are the same text
        return p.stdout

    def top(self, out):
        """What shows before anything is unfolded."""
        return out.split("<details>", 1)[0]

    def test_next_is_the_phase_that_can_run_once_this_one_is_done(self):
        """9.2 waits for 9.3; 9.3 needs only the phase being reported. next-work.py would take 9.3."""
        put(os.path.join(self.scope, "9.1-thing-PLAN.md"), "# P\n")
        put(os.path.join(self.scope, "9.2-thing-PLAN.md"), "# P\n**Depends on:** 9.3\n")
        put(os.path.join(self.scope, "9.3-thing-PLAN.md"), "# P\n**Depends on:** 9.1\n")
        put(os.path.join(self.scope, "progress.md"),
            "<!-- plans-index:begin -->\n| 9.1 | Ready | `9-thing/` | One | T |\n| 9.2 | Ready | `9-thing/` | Two | T |\n"
            "| 9.3 | Ready | `9-thing/` | Three | T |\n<!-- plans-index:end -->\n")
        self.assertIn("**Next:** 9.3 — Three", self.top(self.report()))

    def test_next_says_what_waits_and_a_damaged_record_never_stops_the_report(self):
        put(os.path.join(self.scope, "9.1-thing-PLAN.md"), "# P\n")
        put(os.path.join(self.scope, "9.2-thing-PLAN.md"), "# P\n**Depends on:** none\n")
        put(os.path.join(self.scope, "progress.md"),
            "<!-- plans-index:begin -->\n| 9.1 | Ready | `9-thing/` | One | T |\n"
            "| 9.2 | ⏸ Waiting — after the ✅ on the first | `9-thing/` | Two | T |\n<!-- plans-index:end -->\n")
        self.assertIn("**Next:** nothing can start yet: 9.2 WAITING.", self.top(self.report()))
        for bad in ("{\n", '{"unit": "9.2", "event": "wait", "at": "2026-01-01T00:00:00Z"}\n'):
            put(os.path.join(self.scope, "times.jsonl"), bad)
            self.assertIn("**Next:** ", self.top(self.report()), bad)

    def test_an_index_that_is_no_text_never_stops_the_report(self):  # 13-skills-r1-15
        put(os.path.join(self.scope, "9.1-thing-PLAN.md"), "# P\n")
        index = os.path.join(os.path.dirname(self.scope), "PLANS-INDEX.md")
        with open(index, "wb") as fh:
            fh.write(b"| 9.1 | \xff\xfe |\n")
        self.assertIn("**Next:** not known, a record could not be read", self.top(self.report()))

    def test_opens_with_outcome_then_gaps_then_next_and_folds_the_rest(self):  # scope 13.0
        put(os.path.join(self.scope, "9.1-thing-PLAN.md"),
            "# P\n\n### 🔲 CHECKPOINT: early\n**Gate**: E irreversible\n\n## Phase 2: x\n\n"
            "### 🔲 CHECKPOINT: end\n**Gate**: A human\n")
        put(os.path.join(self.scope, "9.2-thing-PLAN.md"), "# P2\n")
        put(os.path.join(self.scope, "progress.md"),
            "# P\n\n<!-- plans-index:begin -->\n| 9.1 | Ready | `9-thing/` | Phase 1 — One: a | T |\n"
            "| 9.2 | Draft | `9-thing/` | Phase 2 — Two: the next thing | T |\n<!-- plans-index:end -->\n\n"
            "| 9.2 | other | table | wrong text | x |\n")
        out = self.report()
        top = self.top(out)
        marks = [top.index(x) for x in ("**Outcome:** 9.1 ", "**Not covered:**", "**Next:** ")]
        self.assertEqual(marks, sorted(marks))
        self.assertIn("**Next:** 9.2 — Phase 2 — Two: the next thing. This phase ends at gate A (human).", top)
        self.assertEqual([l for l in out.splitlines() if l.startswith("<summary>")],
                         ["<summary>1. Checks</summary>", "<summary>2. Review</summary>",
                          "<summary>3. Decided without you</summary>"])
        self.assertEqual(out.count("<details>"), out.count("</details>"))

    def test_an_earlier_phase_of_one_file_keeps_its_own_report(self):  # 13.0-r1-11
        plan = os.path.join(self.scope, "thing-PLAN.md")  # no number: /plan §2.2 (13.0-r2-01)
        put(plan,
            "# P\n\n## Phase 1: Lay | out\n\n### 🔲 CHECKPOINT: one\n**Gate**: A human\n\n"
            "## Phase 2: Wire\n\n### 🔲 CHECKPOINT: two\n**Gate**: B concurrency\n\n"
            "## Phase 3: End\n\n### 🔲 CHECKPOINT: end\n**Gate**: C\n")

        def saved(*phase):
            p = run("phase-report.py", "--scope", self.scope, "--unit", "9.1", "--projects", self.projects,
                    "--plan", plan, *phase)
            return p.returncode, p.stdout, p.stderr
        texts = {}
        for args, name in ((("--phase", "1"), "9.1-p1"), (("--phase", "2"), "9.1-p2"), ((), "9.1")):
            code, out, err = saved(*args)
            self.assertEqual(code, 0, err)
            texts[name] = out
        for name, out in texts.items():  # each stays, none overwrites another
            with open(os.path.join(self.art, f"phase-report-{name}.md"), encoding="utf-8") as fh:
                self.assertEqual(fh.read(), out)
        one = self.top(texts["9.1-p1"])
        self.assertIn("9.1 phase 1 (Lay \\| out) has ended; nothing in it is reviewed or verified yet", one)
        self.assertIn("**Next:** phase 2 of the same plan — Wire. This phase ends at gate A (human).", one)
        self.assertNotIn("nothing left in this scope", one)
        self.assertNotIn("ends at gate", self.top(texts["9.1-p2"]))
        for n in ("3", "7"):  # the last phase is the unit's own report; no such phase
            code, out, err = saved("--phase", n)
            self.assertEqual((code, out), (2, ""), err)
            self.assertFalse(os.path.exists(os.path.join(self.art, f"phase-report-9.1-p{n}.md")))

    def test_changed_screens_data_and_contracts_are_listed(self):  # 13.6-cards-r1-08
        plan = os.path.join(self.scope, "thing-PLAN.md")
        put(plan, "# P\n\n## Phase 1: A\n\n### 🔲 CHECKPOINT: a\n\n## Phase 2: B\n\n### 🔲 CHECKPOINT: b\n")
        cmd = ("phase-report.py", "--scope", self.scope, "--unit", "9.1", "--projects", self.projects, "--plan", plan)
        named = ("--changed", "screen: the queue | list", "--changed", "data: visits.note rewritten")
        for phase in ((), ("--phase", "1")):
            with self.subTest(phase=phase):
                top = self.top(run(*cmd, *phase, *named).stdout)
                self.assertIn("- screen: the queue \\| list\n- data: visits.note rewritten\n", top)
                self.assertIn("- none named by the driver", self.top(run(*cmd, *phase).stdout))
        p = run(*cmd, "--changed", "a new screen")
        self.assertEqual((p.returncode, p.stdout), (2, ""))

    def test_no_plan_file_is_a_usage_error(self):
        for args, why in ((["--phase", "1"], "needs --plan"), (["--plan", "/nowhere-PLAN.md"], "no plan file")):
            p = run("phase-report.py", "--scope", self.scope, "--unit", "9.1", "--projects", self.projects, *args)
            self.assertEqual((p.returncode, p.stdout), (2, ""))
            self.assertIn(why, p.stderr)

    def test_a_waiting_phase_is_never_called_done(self):  # 13.0-r2-02
        mod = load("phase-report.py")
        for verdict in ("pass", "advisory", "blocked", "not-judged", "predates-gate", "?"):
            self.assertNotRegex(mod.outcome("9.1", {"verdict": verdict}, [], []), r"(?i)\b(done|finished|complete)")
        put(os.path.join(self.scope, "9.1-thing-PLAN.md"), "# P\n\n### 🔲 CHECKPOINT: end\n**Gate**: A human\n")
        top = self.top(self.report())
        self.assertIn("**Next:** no phase after this one. This phase ends at gate A (human).", top)
        self.assertNotIn("closed out", top)

    def test_last_phase_says_no_phase_is_left_and_judges_no_end(self):  # 13-skills-r1-11
        mod = load("phase-report.py")
        for verdict in ("pass", "not-judged", "predates-gate"):
            with self.subTest(verdict=verdict):
                mod.read_gate = lambda *_, v=verdict: {"verdict": v, "blocks": []}
                self.assertIn("**Next:** no phase left in this scope.",
                              self.top(mod.render(self.scope, "9.1", self.projects)))

    def test_open_problems_never_read_as_ready_to_close(self):  # 13.6-cards-r3-07
        mod = load("phase-report.py")
        block = {"id": "rereview:9.1-r3-01", "what": "fix not reviewed"}
        for gate in ({"verdict": "advisory", "blocks": [block]}, {"verdict": "blocked", "blocks": [block]},
                     {"verdict": "error", "error": "no answer"}, {"verdict": "?"}):
            with self.subTest(gate=gate["verdict"]):
                mod.read_gate = lambda *_, g=gate: g
                top = self.top(mod.render(self.scope, "9.1", self.projects))
                self.assertNotIn("closed out", top)
                self.assertIn("**Next:** no plan left in this scope, but the problems above are open.", top)

    def test_a_blocked_unit_names_what_blocks_it_and_nothing_after_it(self):  # 13.6-cards-r3-07
        plan = os.path.join(self.scope, "9.1-thing-PLAN.md")
        put(plan, "# P\n\n## Phase 1: A\n\n### 🔲 CHECKPOINT: a\n\n## Phase 2: B\n\n### 🔲 CHECKPOINT: b\n"
                  "**Gate**: A human\n")
        cmd = ("phase-report.py", "--scope", self.scope, "--unit", "9.1", "--projects", self.projects, "--plan", plan)
        for later in (False, True):
            if later:
                put(os.path.join(self.scope, "9.2-thing-PLAN.md"), "# P2\n")
            for phase in ((), ("--phase", "1")):
                with self.subTest(later=later, phase=phase):
                    p = run(*cmd, *phase, "--blocked", "review 9.1-r4 | no SHIP")
                    self.assertEqual(p.returncode, 0, p.stderr)
                    self.assertEqual([l for l in self.top(p.stdout).splitlines() if l.startswith("**Next:**")],
                                     ["**Next:** 9.1 stays open: review 9.1-r4 \\| no SHIP. Its line of work stops here."])
        p = run(*cmd, "--blocked", " ")
        self.assertEqual((p.returncode, p.stdout), (2, ""))

    def test_lane_review_logs_are_counted(self):  # main's lane logs, contract §6.6
        put(os.path.join(self.art, "review-9.1-lab.jsonl"), jl(
            {"record": "review", "review_id": "9.1-lab-r1", "reviewer": "codex x", "verdict": "SHIP"},
            {"record": "finding", "finding_id": "9.1-lab-r1-01", "severity": "note"},
            {"record": "disposition", "finding_id": "9.1-lab-r1-01", "disposition": "rejected", "reason": "not ours"}))
        out = self.report()
        self.assertIn("**9.1-lab**", out)
        self.assertIn("- rejected `9.1-lab-r1-01` — not ours", out)
        self.assertNotIn("No review log", out)

    def private_home(self, url):
        home = os.path.join(self.projects, "team", "private", "ev", "9-thing")
        put(os.path.join(home, "verify-9.1-report.md"), "# Verify 9.1\n\nprivate evidence text\n")
        repo = os.path.join(self.projects, "team", "private")
        subprocess.run(["git", "-C", repo, "init", "-q"], check=True)
        subprocess.run(["git", "-C", repo, "remote", "add", "origin", url], check=True)
        table = os.path.join(self.scope, "finish-conditions.md")
        with open(table, encoding="utf-8") as fh:
            text = fh.read()
        put(table, text.replace("**Revision:**", "**Evidence:** team/private/ev/9-thing\n**Revision:**", 1))
        return home

    def test_report_with_evidence_goes_to_the_private_home(self):  # contract §7.4
        home = self.private_home("git@github.com:someone/private.git")
        p = run("phase-report.py", "--scope", self.scope, "--unit", "9.1", "--projects", self.projects)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("private evidence text", p.stdout)
        with open(os.path.join(home, "phase-report-9.1.md"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), p.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.art, "phase-report-9.1.md")))

    def test_merges_are_read_from_the_private_home(self):  # 13.0-r1-14
        home = self.private_home("git@github.com:someone/private.git")
        put(os.path.join(home, "merges-9.1.jsonl"), jl({"slug": "team/svc", "pr": 7, "base": "develop", "sha": "f" * 40}))
        p = run("phase-report.py", "--scope", self.scope, "--unit", "9.1", "--projects", self.projects)
        self.assertIn("team/svc#7", p.stdout)

    def test_single_digit_decisions_are_found(self):  # 13.0-r1-13
        for cite in ("per Alex 1", "per 1 (Alex)"):
            with self.subTest(cite):
                put(os.path.join(self.scope, "progress.md"),
                    f"# P\n\n## Decisions Log\n- 1 (Alex) use a queue\n- 11 (Alex) no\n- 2 (Alex) other\n\n## Plan 9.1: x\n- built {cite}\n")
                sec = self.report().split("### 3.2 Decisions", 1)[1].split("###", 1)[0]
                self.assertEqual([l for l in sec.splitlines() if l.startswith("- ")], ["- 1 (Alex) use a queue"])

    def test_a_cited_decision_is_matched_by_its_own_number(self):  # 13.0-r3-03
        own = ["- (2026-10-28) 1 answered (Alex): use a queue", "- (2026-12-20) Alex 1 A: use a queue",
               "- (2026-12-22) Q1 (Alex, 7.3): use a queue", "- 2026-11-30 — two reframes (Alex 1): use a queue",
               "- (2026-10-29) finish table rev 4 (Alex, 1): use a queue", "- (2026-12-17) Answers 1–3: use a queue",
               "- Alex 1. Use a queue", "- Merge stop answered (Alex): 7 narrow it; 1 use a queue",  # 13.0-r4-07
               "- Cards too long (Alex, first card): 1 use a queue",
               "- Alex 5, 1: use a queue", "- (2026-12-20) Answers 5, 1 and 6: use a queue"]
        other = ["- (2026-10-28) 22 answered (Alex): unit 7.2 needs 1 worker", "- (2026-10-01) Alex 3 1: no",
                 "- 4 (Alex) keep 1 (one) queue", "- (2026-12-21) Finish table rev 1 (Alex): no",
                 "- Live run: (1) approval needs write; (2) flush", "- (2026-12-17) Answers 5–12: 1 more", "- Alex 2.9 done; 1 more", "- Alex 5, 1 worker is enough"]
        for line in own:
            with self.subTest(line):
                put(os.path.join(self.scope, "progress.md"), "# P\n\n## Decisions Log\n" + "\n".join(other + [line])
                    + "\n\n## Plan 9.1: x\n- built per Alex 1\n")
                sec = self.report().split("### 3.2 Decisions", 1)[1].split("###", 1)[0]
                self.assertEqual([l for l in sec.splitlines() if l.startswith("- ")], [line])

    def test_a_cited_decision_without_an_entry_is_named(self):  # verify 13.0, p3-phase-report
        put(os.path.join(self.scope, "progress.md"), "# P\n\n## Decisions Log\n- 1 (Alex) use a queue\n- D65 writer: no\n"
            "\n## Plan 9.1: x\n- built per Alex 1, then Alex 65 and Alex 7\n")
        sec = self.report().split("### 3.2 Decisions", 1)[1].split("###", 1)[0]
        self.assertIn("- 1 (Alex) use a queue", sec)
        self.assertIn("Cited, but no entry found with that number: 7, 65.", sec)

    def test_public_home_is_refused_and_nothing_is_saved(self):
        home = self.private_home(f"git@github.com:{PUBLIC}.git")
        p = run("phase-report.py", "--scope", self.scope, "--unit", "9.1", "--projects", self.projects)
        self.assertEqual(p.returncode, 3)
        self.assertIn("NOT saved", p.stderr)
        self.assertNotIn("private evidence text", p.stdout)
        for d in (home, self.art):
            self.assertFalse(os.path.exists(os.path.join(d, "phase-report-9.1.md")))

    def test_missing_records_say_so(self):
        out = self.report()
        self.assertIn("| p1-names-resolve |", out)
        self.assertIn("approved rev 1", out)  # standing policy, nobody asked (§3.1.1)
        for line in ("No review log.", "No verify report.", "None recorded by driver-merge.py.",
                     "No progress file"):
            self.assertIn(line, out)

    def test_rows_are_whole_and_pipes_escaped(self):  # 10.5-r1-06, r1-11
        out = self.report()
        row = next(l for l in out.splitlines() if l.startswith("| p1-pipe |"))
        self.assertIn("accept A \\| B for every tenant", row)
        self.assertEqual(row.replace("\\|", "").count("|"), 5)  # four cells, no shifted columns
        self.assertIn("`judge` (rung 2)", row)
        self.assertIn("team/svc/.", row)

    def test_damaged_log_is_reported_not_read_as_zero(self):  # 10.5-r1-04
        put(os.path.join(self.art, "review-9.1.jsonl"),
            jl({"record": "review", "review_id": "9.1-r1", "reviewer": "codex x", "verdict": "SHIP"}) + "{torn\n")
        out = self.report()
        self.assertIn("Review log damaged", out)
        self.assertNotIn("Findings: 0", out)
        gate = out.split("### 1.2 Gate", 1)[1].split("### 1.3", 1)[0]
        self.assertIn("verdict: error", gate)  # the gate's own error, never "accepted"  (10.5-r2-01)
        self.assertIn("has an unknown result", self.top(out))
        self.assertIn("review-9.1.jsonl", gate)

    def test_every_section_reads_its_record(self):
        put(os.path.join(self.art, "verify-9.1-report.md"),
            "# Verify 9.1\n\n**Run:** run-3 · table rev 1\n\n## 1. Checks\n\n| Check | Result |\n|---|---|\n| p1-names-resolve | pass |\n\n"
            "## 2. Findings\n\n- **medium** · weak-row · `p1-pipe` · t — existence only; call the route\n"
            "- **misfiled** `9.1-r1-02` — a missing tenant filter dismissed as a nit\n\n## 3. Lever candidates\n\nnone\n")
        put(os.path.join(self.art, "review-9.1.jsonl"), jl(
            {"record": "review", "review_id": "9.1-r1", "reviewer": "codex gpt-x", "verdict": "SHIP AFTER BLOCKING"},
            {"record": "finding", "finding_id": "9.1-r1-01", "severity": "blocking"},
            {"record": "finding", "finding_id": "9.1-r1-02", "severity": "note"},
            {"record": "finding", "finding_id": "9.1-r1-03", "severity": "should-fix"},
            {"record": "disposition", "finding_id": "9.1-r1-01", "disposition": "fixed", "sha": "abc"},
            {"record": "disposition", "finding_id": "9.1-r1-02", "disposition": "accepted", "reason": "wording"},
            {"record": "review", "review_id": "9.1-r2", "reviewer": "claude-fallback out", "verdict": "SHIP"}))
        put(os.path.join(self.scope, "progress.md"),
            "# P\n\n## Decisions Log\n- (2026-10-29) 9.1 uses a queue\n"
            "- (2026-10-29) 44 answered: drop the cache\n- (2026-10-29) 86 (Alex) invert it\n"
            "- (2026-10-29) 19.1 unrelated\n\n## Plan 9.1: x\n- built per Alex 44 and 86 (Alex)\n")
        put(os.path.join(self.art, "merges-9.1.jsonl"), jl(
            {"ts": "2026-10-29T01:00:00+00:00", "slug": "team/svc", "pr": 7, "base": "develop",
             "sha": "f" * 40, "flags": ["degraded review: lean"]}))
        out = self.report()
        self.assertIn("verdict: ", out)  # the gate's own text, whole (10.5-r2-03)
        self.assertIn("p1-pipe", out.split("### 1.2 Gate", 1)[1].split("### 1.3", 1)[0])
        self.assertIn("weak-row · `p1-pipe`", out)  # the verify report, whole
        self.assertIn("**misfiled** `9.1-r1-02`", out)
        self.assertIn("**Run:** run-3 · table rev 1", out)  # its header names the run (10.5-r2-02)
        self.assertIn("##### 1. Checks", out)  # headings sit below the section's
        self.assertIn("Lever candidates", out)
        self.assertIn("as of its own run; §1.2 is current", out)  # an older report never reads as current (10.5-r3-02)
        self.assertIn("- Rounds: 2 reviews (claude-fallback ×1, codex ×1)", out)
        self.assertIn("- Last: 9.1-r2 — SHIP", out)
        self.assertIn("- Findings: 3 (blocking 1, note 1, should-fix 1)", out)
        top = self.top(out)
        self.assertIn("`9.1-r1-03`: review finding with no outcome", top)
        self.assertIn("Weak check `p1-pipe` · t — existence only; call the route", top)
        self.assertIn("review SHIP; 1 PR(s) merged.", top)
        self.assertIn("- nit `9.1-r1-02` — wording", out)
        self.assertIn("9.1 uses a queue", out)
        self.assertIn("44 answered: drop the cache", out)  # cited by number in the unit's section
        self.assertIn("86 (Alex) invert it", out)
        self.assertNotIn("19.1 unrelated", out)
        self.assertIn("- team/svc#7 → develop @ ffffffffffff", out)
        self.assertIn("degraded review: lean", out)

    def test_standalone_progress_file_is_found(self):  # 10.5-r1-10
        put(os.path.join(self.scope, "thing-PROGRESS.md"), "# P\n\n## Decisions Log\n- (2026-10-29) 9.1 keeps it\n")
        self.assertIn("9.1 keeps it", self.report())


if __name__ == "__main__":
    unittest.main()
