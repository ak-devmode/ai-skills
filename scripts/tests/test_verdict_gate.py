"""verdict-gate.py, ledger-init.sh --repo, plans-index.py status/validate — end to end.

Approach: every verdict here is produced by the real runner (verify-run.py run → judged
→ finalize) against a throwaway repo, never hand-written, so the gate is tested against
exactly what it will read in use. Each test builds a plans dir with a PLANS-INDEX row,
a scope folder, a finish table and a ledger, under a fake projects root passed through
VERIFY_PROJECTS.
"""

import json
import os
import subprocess
import tempfile
import unittest

from _helpers import load, run, script

HEADER = ("| check_id | deliverable | owner | class | check | repo | dir | env | timeout | rung "
          "| unreachable_ok | evidence |\n|---|---|---|---|---|---|---|---|---|---|---|---|\n")
INDEX = ("# Plans\n\n## Active Plans\n\n| # | Status | Folder | Description | Created by |\n"
         "|---|---|---|---|---|\n| 5 | 🔄 In progress | `5-x/` | scope | t |\n"
         "| 5.1 | 🔄 In progress | `5-x/` | phase one | t |\n\n## Completed / Archived\n\n"
         "| # | Status | Folder | Description | Created by |\n|---|---|---|---|---|\n")
FIELDS = ("expected ·", "found    ·", "where    ·", "cause    ·", "next     ·", "docs     ·")


def git(path, *args):
    return subprocess.run(["git", "-C", path, "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


def row(cid, check, owner="5.1", rung="4", ok="no"):
    return f"| {cid} | d | {owner} | B | `{check}` | svc | . | - | - | {rung} | {ok} | ev |\n"


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = self.tmp.name
        self.projects = os.path.join(root, "projects")
        self.svc = os.path.join(self.projects, "svc")
        os.makedirs(self.svc)
        git(self.svc, "init", "-q", "-b", "main")
        git(self.svc, "commit", "-q", "--allow-empty", "-m", "a")
        self.plans = os.path.join(self.projects, "plans")  # private: no origin → not public
        self.scope = os.path.join(self.plans, "5-x")
        os.makedirs(os.path.join(self.scope, "artifacts"))
        git(self.projects, "init", "-q", "-b", "main")  # the log's destination is a git repo
        self.index = os.path.join(self.plans, "PLANS-INDEX.md")
        with open(self.index, "w") as fh:
            fh.write(INDEX)
        self.plan = os.path.join(self.scope, "5.1-x-PLAN.md")
        open(self.plan, "w").close()
        self.env = dict(os.environ, VERIFY_PROJECTS=self.projects)
        self.log = os.path.join(self.scope, "artifacts", "verify-5.1.jsonl")
        self.set_table([row("ok", "true")])

    def tearDown(self):
        self.tmp.cleanup()

    # ---- helpers
    def set_table(self, rows, rev=1):
        self.table = os.path.join(self.scope, "finish-conditions.md")
        with open(self.table, "w") as fh:
            fh.write(f"# t\n\n**Schema version:** verify/1\n**Revision:** {rev}\n\n{HEADER}{''.join(rows)}\n")

    def ledger(self, *extra):
        p = subprocess.run(["bash", script("ledger-init.sh"), self.scope, "--plan", self.plan,
                            "--phase", "1: x", "--repo", self.svc, *extra],
                           capture_output=True, text=True, env=self.env)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p

    def verify(self, judge=None, items=None, extra=()):
        """run → (judged) → finalize; returns run_id."""
        p = run("verify-run.py", "run", "--table", self.table, "--log", self.log, "--owner", "5.1", *extra,
                env=self.env)
        rid = p.stdout.split("run_id: ")[1].split()[0]
        if items is not None:
            path = os.path.join(self.tmp.name, "j.json")
            with open(path, "w") as fh:
                json.dump(items, fh)
            j = run("verify-run.py", "judged", "--log", self.log, "--run-id", rid, "--judge", judge,
                    "--input", path, env=self.env)
            self.assertEqual(j.returncode, 0, j.stderr)
            run("verify-run.py", "finalize", "--log", self.log, "--run-id", rid, env=self.env)
        else:
            run("verify-run.py", "finalize", "--log", self.log, "--run-id", rid, "--judge",
                judge or "none not configured", env=self.env)
        return rid

    def gate(self, *extra):
        return run("verdict-gate.py", "--scope", self.scope, "--unit", "5.1", *extra, env=self.env)

    def gate_json(self, *extra):
        p = self.gate("--json", *extra)
        return p.returncode, json.loads(p.stdout)

    def v(self, cid, verdict, rung=4):
        return {"check_id": cid, "verdict": verdict, "rung_reached": rung, "reason": f"judge: {verdict}"}


class TestGate(Fixture):
    def test_pass(self):
        self.ledger()
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        code, doc = self.gate_json("--blocking")
        self.assertEqual((code, doc["verdict"], doc["marker"]), (0, "pass", ""))

    def test_missing_verdict_blocks(self):
        p = self.gate("--blocking")
        self.assertEqual(p.returncode, 1)
        self.assertIn("no final verdict", p.stdout)
        for f in FIELDS:
            self.assertIn(f, p.stdout)

    def test_under_rung_blocks(self):
        self.set_table([row("ok", "true", rung="5")])
        self.ledger()
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        code, doc = self.gate_json("--blocking")
        self.assertEqual(code, 1)
        self.assertIn("under the required rung", doc["report"][0])

    def test_fail_then_fixed_clears(self):
        flag = os.path.join(self.tmp.name, "ok.flag")                  # outside the repo: a row never sees uncommitted files
        self.set_table([row("flag", f"test -f {flag}")])
        self.ledger()
        self.verify()
        self.assertEqual(self.gate("--blocking").returncode, 1)
        open(flag, "w").close()
        self.verify()
        self.assertEqual(self.gate("--blocking").returncode, 0)

    def test_block_message_carries_the_output_line(self):
        self.set_table([row("bad", "echo '  [FAIL] env `X` does not resolve'; exit 1")])
        self.ledger()
        self.verify()
        p = self.gate("--blocking")
        self.assertIn("output: [FAIL] env `X` does not resolve", p.stdout)

    def test_runner_row_downgraded_by_judge_blocks(self):
        self.ledger()
        self.verify("codex gpt-test", [self.v("ok", "fail")])
        code, doc = self.gate_json("--blocking")
        self.assertEqual(code, 1)
        self.assertIn("verdict is fail", doc["report"][0])

    def test_judge_row_passes_on_judge_verdict(self):
        self.set_table([row("jr", "judge", rung="2")])
        self.ledger()
        self.verify("codex gpt-test", [self.v("jr", "pass", 2)])
        self.assertEqual(self.gate("--blocking").returncode, 0)

    def test_pending_run_blocks(self):
        self.ledger()
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        run("verify-run.py", "run", "--table", self.table, "--log", self.log, "--owner", "5.1", env=self.env)
        code, doc = self.gate_json("--blocking")
        self.assertEqual(code, 1)
        self.assertIn("unfinished run", doc["report"][0])

    def test_unreachable(self):
        for ok, code in (("no", 1), ("yes: dev VPN flaps", 0)):
            with self.subTest(unreachable_ok=ok):
                self.set_table([row("away", "exit 3", ok=ok)])
                self.ledger()
                self.verify()
                self.assertEqual(self.gate("--blocking").returncode, code)

    def test_declared_unreachable_survives_the_judge(self):
        # kalpa-iris scope 1: a row with Alex's `unreachable_ok` reason exited 3, the judge said
        # inconclusive, and the gate blocked. The exemption is a human decision; the judge's
        # verdict is kept in the reason (flagged), never applied. Undeclared rows still block.
        for ok, code in (("yes: docs unit, nothing to scan", 0), ("no", 1)):
            for verdict in ("inconclusive", "fail"):
                with self.subTest(unreachable_ok=ok, judge=verdict):
                    self.set_table([row("away", "exit 3", ok=ok)])
                    self.ledger()
                    self.verify("codex gpt-test", [self.v("away", verdict, rung=0)])
                    gate_code, doc = self.gate_json("--blocking")
                    self.assertEqual(gate_code, code, doc)
                    if code == 0:
                        with open(self.log) as fh:
                            final = [json.loads(x) for x in fh if '"final"' in x][-1]
                        self.assertIn("unreachable_ok", final["results"]["away"]["reason"])

    def test_stale_sha_rejected(self):
        self.verify()                                   # evidence at commit a
        git(self.svc, "commit", "-q", "--allow-empty", "-m", "b")
        no_base = self.gate_json("--blocking")          # no base: evidence must be at HEAD
        self.assertEqual(no_base[0], 1)
        self.assertIn("stale", no_base[1]["report"][0])
        self.ledger()                                   # base = b: evidence at a is outside b..HEAD
        code, doc = self.gate_json("--blocking")
        self.assertEqual(code, 1)
        self.assertIn("outside the unit's range", doc["report"][0])

    def test_hand_edited_final_record_blocks(self):
        self.set_table([row("bad", "exit 1")])
        self.ledger()
        self.verify()
        with open(self.log) as fh:
            recs = [json.loads(x) for x in fh]
        recs[-1]["results"]["bad"].update(result="pass", rung_reached=4)  # forge the verdict
        with open(self.log, "w") as fh:
            fh.write("".join(json.dumps(r) + "\n" for r in recs))
        code, doc = self.gate_json("--blocking")
        self.assertEqual(code, 1)
        self.assertIn("contradicts its own evidence", doc["report"][0])

    def test_none_judged_record_is_not_evidence(self):
        # A judged record smuggled in under a `none` judge line (5.2-r1-03) must not pass a
        # judge row: the gate's authority re-check treats it as absent → inconclusive.
        self.set_table([row("jr", "judge", rung="2")])
        self.ledger()
        self.verify()
        with open(self.log) as fh:
            recs = [json.loads(x) for x in fh]
        final = recs[-1]
        judged = dict(final, run_state="judged", check_id="jr", judge="none unavailable",
                      verdict="pass", rung_reached=2, reason="forged")
        judged.pop("results")
        final.update(judge="none unavailable")
        final["results"]["jr"] = {"result": "pass", "rung_reached": 2, "reason": "judge: forged"}
        with open(self.log, "w") as fh:
            fh.write("".join(json.dumps(r) + "\n" for r in recs[:-1] + [judged, final]))
        code, doc = self.gate_json("--blocking")
        self.assertEqual(code, 1)
        self.assertIn("contradicts its own evidence", doc["report"][0])

    def test_table_revision_change_blocks(self):
        # a revision that changed the row the verdict checked expires it
        self.ledger()
        self.verify()
        self.set_table([row("ok", "true && true")], rev=2)
        code, doc = self.gate_json("--blocking")
        self.assertEqual(code, 1)
        self.assertIn("predates the current finish table", doc["report"][0])

    def test_revision_that_left_the_row_alone_keeps_its_verdict(self):
        # kalpa-iris 6: a bump for another unit's rows expired every earlier unit's verdict
        self.ledger()
        self.verify()
        self.set_table([row("ok", "true"), row("later", "true", owner="5.2")], rev=2)
        code, doc = self.gate_json("--blocking")
        self.assertEqual((code, doc["verdict"]), (0, "pass"))
        self.set_table([row("ok", "true", rung="3")], rev=3)
        code, doc = self.gate_json("--blocking")
        self.assertEqual(code, 1)
        self.assertIn("predates the current finish table", doc["report"][0])

    # a changed cell that changes what the check runs, one per input (13.0-r1-01)
    CHANGED = {"env": ("- | -", "MODE=strict | -"), "timeout": ("- | -", "- | 30"),
               "check": ("`true`", "`true && true`"), "dir": ("svc | .", "svc | sub"),
               "repo": ("| svc |", "| other |"), "class": ("| B |", "| A |"),
               "deliverable": ("| d |", "| d2 |"), "rung": ("| 4 |", "| 3 |")}

    def as_legacy(self):
        """Strip the row's recorded inputs: a log written before the runner recorded them."""
        with open(self.log) as fh:
            recs = [json.loads(x) for x in fh]
        for r in recs:
            r.pop("row", None)
        with open(self.log, "w") as fh:
            fh.write("".join(json.dumps(r) + "\n" for r in recs))

    def test_a_revision_that_changed_any_input_expires_the_verdict(self):
        self.ledger()
        self.verify()
        for legacy in (False, True):
            if legacy:
                self.as_legacy()
            for col, (old, new) in self.CHANGED.items():
                if legacy and col == "timeout":
                    continue  # its own test below: an old record holds only how long it ran
                with self.subTest(col, legacy=legacy):
                    self.assertIn(old, row("ok", "true"))
                    self.set_table([row("ok", "true").replace(old, new, 1)], rev=2)
                    code, doc = self.gate_json("--blocking")
                    self.assertEqual(code, 1, doc)
                    self.assertIn("predates the current finish table", doc["report"][0])
            self.set_table([row("ok", "true")], rev=3)
            self.assertEqual(self.gate_json("--blocking")[0], 0)

    def test_an_old_record_keeps_its_verdict_only_under_a_limit_it_met(self):
        self.ledger()
        self.set_table([row("ok", "sleep 1.2")])
        self.verify()
        self.as_legacy()
        for limit, want in (("1", 1), ("30", 0)):
            with self.subTest(limit):
                self.set_table([row("ok", "sleep 1.2").replace("- | -", f"- | {limit}")], rev=2)
                self.assertEqual(self.gate_json("--blocking")[0], want)

    def test_an_env_the_runner_set_is_not_a_change(self):
        # VERIFY_UNIT and VERIFY_BASE are the runner's, on top of the row's own env
        self.ledger()
        declared = row("ok", "true").replace("- | -", "MODE=x | 9")
        self.set_table([declared])
        self.verify()
        for legacy in (False, True):
            if legacy:
                self.as_legacy()
            self.set_table([declared, row("later", "true", owner="5.2")], rev=2)
            self.assertEqual(self.gate_json("--blocking")[0], 0)

    def test_fallback_marker_set_then_cleared(self):
        self.ledger()
        self.verify("claude-fallback codex not authed", [self.v("ok", "pass")])
        code, doc = self.gate_json("--blocking")
        self.assertEqual((code, doc["marker"]), (0, "⚠ judge: claude-fallback codex not authed"))
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        self.assertEqual(self.gate_json("--blocking")[1]["marker"], "")

    def test_lean_judge_is_marked_never_codex(self):
        # plan 7: a lean Sonnet judge is recorded like a fallback — the marker stays until codex
        self.ledger()
        self.verify("claude-lean mode lean (default)", [self.v("ok", "pass")])
        code, doc = self.gate_json("--blocking")
        self.assertEqual((code, doc["marker"]), (0, "⚠ judge: claude-lean mode lean (default)"))
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        self.assertEqual(self.gate_json("--blocking")[1]["marker"], "")

    def test_unjudged_judge_row_is_not_judged_never_blocked(self):
        # plan 7.1-12: nobody judging is a tooling failure, reported apart from blocks
        self.set_table([row("ok", "true"), row("jr", "judge", rung="2")])
        self.ledger()
        self.verify()                                            # judge line `none not configured`
        code, doc = self.gate_json("--advisory")
        self.assertEqual((code, doc["verdict"], doc["blocks"], doc["not_judged"]), (0, "not-judged", [], ["jr"]))
        self.assertIn("⚠ verify not judged: 1 (jr)", doc["marker"])
        self.assertNotIn("⚠ verify advisory", doc["marker"])
        code, doc = self.gate_json("--blocking")
        self.assertEqual((code, doc["verdict"]), (1, "not-judged"))   # blocking: an unjudged unit is not Done
        self.assertIn("NOT-JUDGED — refuses Done", self.gate("--blocking").stdout)
        # a runner failure still blocks, and wins the verdict
        self.set_table([row("bad", "false"), row("jr", "judge", rung="2")])
        self.verify()
        code, doc = self.gate_json("--blocking")
        self.assertEqual((code, doc["verdict"], [b["id"] for b in doc["blocks"]], doc["not_judged"]),
                         (1, "blocked", ["bad"], ["jr"]))

    def test_zero_rejections_is_decided_by_the_runner(self):
        # plan 7.1-12: nothing to audit is not a judge's job
        self.set_table([row("ok", "true"), row("p1-rejections-justified", "judge", rung="2")])
        self.ledger()
        self.verify()
        code, doc = self.gate_json("--blocking")
        self.assertEqual((code, doc["verdict"], doc["not_judged"]), (0, "pass", []))
        pend = [r for r in map(json.loads, open(self.log)) if r.get("check_id") == "p1-rejections-justified"]
        self.assertTrue(pend[0]["command"].startswith("auto: "))
        # one standing rejection: the row goes to the judge again
        with open(os.path.join(self.scope, "artifacts", "review-5.1.jsonl"), "w") as fh:
            fh.write(json.dumps({"record": "disposition", "finding_id": "5.1-r1-01", "disposition": "rejected"}) + "\n")
        rid = self.verify()
        rec = [r for r in map(json.loads, open(self.log)) if r.get("run_id") == rid
               and r.get("check_id") == "p1-rejections-justified" and r["run_state"] == "pending"][0]
        self.assertEqual((rec["command"], rec["result"]), ("judge", "inconclusive"))

    def test_advisory_warns_without_blocking(self):
        self.set_table([row("bad", "exit 1")])
        self.ledger()
        self.verify()
        p = self.gate("--advisory")
        self.assertEqual(p.returncode, 0)
        self.assertIn("[WARN]", p.stdout)
        self.assertIn("ADVISORY", p.stdout)
        self.assertIn("marker: ⚠ judge: none not configured ⚠ verify advisory: 1 blocked — see verdict-gate.py --unit 5.1", p.stdout)

    def test_index_gate_mode_line_makes_the_default_blocking(self):
        self.set_table([row("bad", "exit 1")])
        self.ledger()
        self.verify()
        self.assertEqual(self.gate().returncode, 0)  # fleet default: advisory
        with open(self.index, "a") as fh:
            fh.write("\n**Gate mode:** blocking\n")
        p = self.gate()
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertIn("BLOCKED", p.stdout)
        self.assertEqual(self.gate("--advisory").returncode, 0)  # an explicit flag still wins

    def test_readme_gate_mode_line_wins_once_the_index_is_generated(self):
        # kalpa-iris: graph prose moves to plans/README.md when PLANS-INDEX.md is rendered (scope 9)
        self.set_table([row("bad", "exit 1")])
        self.ledger()
        self.verify()
        with open(os.path.join(os.path.dirname(self.index), "README.md"), "w") as fh:
            fh.write("# Plans\n\n**Index render:** bot\n**Gate mode:** blocking\n")
        p = self.gate()
        self.assertEqual(p.returncode, 1, p.stdout)
        os.remove(self.index)  # records mode: a not-yet-rendered index still resolves the mode
        self.assertEqual(self.gate().returncode, 1)

    def test_table_approval_never_blocks(self):  # scope 10.5: no human approval of the table
        self.ledger()
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        self.assertEqual(self.gate("--blocking").returncode, 0)  # no **Approved:** line: predates §3.5
        with open(self.table) as fh:
            text = fh.read()
        with open(self.table, "w") as fh:
            fh.write(text.replace("**Revision:** 1\n", "**Revision:** 1\n**Approved:** pending\n"))
        self.assertEqual(self.gate("--blocking").returncode, 0)  # an old pending table no longer stops
        with open(self.table, "w") as fh:
            fh.write(text.replace("**Revision:** 1\n", "**Revision:** 2\n**Approved:** rev 1 — Alex, 2026-09-29\n"))
        self.assertEqual(self.gate("--blocking").returncode, 0)  # nor does an older revision's approval

    def test_skip_verify_needs_a_reason(self):
        self.assertEqual(self.gate("--skip-verify", "  ").returncode, 2)
        code, doc = self.gate_json("--skip-verify", "codex down for the day")
        self.assertEqual((code, doc["verdict"], doc["marker"]), (0, "skipped", "⚠ verify skipped: codex down for the day"))

    def test_disposition_coverage(self):
        self.ledger()
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        review = os.path.join(self.scope, "artifacts", "review-5.1.jsonl")
        f = {"schema": "verify/1", "record": "finding", "review_id": "5.1-r1", "file": "a.py", "line": 1,
             "range": {"svc": "0000000..0000000"}}
        with open(review, "w") as fh:
            fh.write(json.dumps(dict(f, finding_id="5.1-r1-01")) + "\n")
            fh.write(json.dumps(dict(f, finding_id="5.1-r1-02")) + "\n")
            fh.write(json.dumps({"schema": "verify/1", "record": "disposition", "finding_id": "5.1-r1-01",
                                 "disposition": "rejected", "sha": None, "reason": ""}) + "\n")
        code, doc = self.gate_json("--blocking")
        self.assertEqual(code, 1)
        self.assertEqual({b["id"] for b in doc["blocks"]}, {"5.1-r1-01", "5.1-r1-02"})
        with open(review, "a") as fh:
            for fid, extra in (("5.1-r1-01", {"disposition": "rejected", "reason": "misread"}),
                               ("5.1-r1-02", {"disposition": "fixed", "sha": git(self.svc, "rev-parse", "HEAD")})):
                fh.write(json.dumps(dict({"schema": "verify/1", "record": "disposition", "finding_id": fid}, **extra)) + "\n")
        self.assertEqual(self.gate("--blocking").returncode, 0)

    def test_malformed_table_is_exit_3(self):
        with open(self.table, "a") as fh:
            fh.write("| broken |\n")
        self.set_table([row("ok", "true").replace("| B |", "| Z |")])
        p = self.gate()
        self.assertEqual(p.returncode, 3)


class TestReviewRequired(Fixture):
    """5.3-r1-03: a unit with commits in range cannot pass without a /review covering it."""

    def review_record(self, base, head, review_id="5.1-r1"):
        rec = {"schema": "verify/1", "ts": "t", "record": "review", "review_id": review_id,
               "reviewer": "codex gpt-test", "range": {"svc": f"{base}..{head}"},
               "shas": {"base": base, "head": head}, "passes": "p", "findings": 0, "verdict": "SHIP"}
        with open(os.path.join(self.scope, "artifacts", "review-5.1.jsonl"), "a") as fh:
            fh.write(json.dumps(rec) + "\n")

    def setUp(self):
        super().setUp()
        self.ledger()
        self.b = git(self.svc, "rev-parse", "HEAD")
        git(self.svc, "commit", "-q", "--allow-empty", "-m", "unit work")
        self.h = git(self.svc, "rev-parse", "HEAD")

    def test_unreviewed_commits_block(self):
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        code, doc = self.gate_json("--blocking")
        self.assertEqual(code, 1)
        self.assertIn("review:svc", [b["id"] for b in doc["blocks"]])

    def test_covering_review_passes_even_after_later_commits(self):
        self.review_record(self.b, self.h)
        git(self.svc, "commit", "-q", "--allow-empty", "-m", "progress note")
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        code, doc = self.gate_json("--blocking")
        self.assertEqual((code, doc["verdict"]), (0, "pass"), doc)

    def test_legacy_log_with_findings_only_still_counts(self):
        rec = {"schema": "verify/1", "ts": "t", "record": "finding", "review_id": "5.1-r1", "finding_id": "5.1-r1-01",
               "reviewer": "codex gpt-test", "range": {"svc": f"{self.b}..{self.h}"}, "file": "a", "line": 1}
        disp = {"schema": "verify/1", "ts": "t", "record": "disposition", "finding_id": "5.1-r1-01",
                "disposition": "rejected", "reason": "fine", "by": "t"}
        with open(os.path.join(self.scope, "artifacts", "review-5.1.jsonl"), "w") as fh:
            fh.write(json.dumps(rec) + "\n" + json.dumps(disp) + "\n")
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        code, doc = self.gate_json("--blocking")
        self.assertEqual(code, 0, doc)

    def test_review_of_a_discarded_branch_does_not_cover(self):
        # 5.3-r2-03: the reviewed head must be on the current branch
        git(self.svc, "checkout", "-q", "-b", "side")
        git(self.svc, "commit", "-q", "--allow-empty", "-m", "side work")
        side = git(self.svc, "rev-parse", "HEAD")
        git(self.svc, "checkout", "-q", "main")
        self.review_record(self.b, side)
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        code, doc = self.gate_json("--blocking")
        self.assertIn("review:svc", [b["id"] for b in doc["blocks"]])

    def blocking_finding_fixed(self):
        self.review_record(self.b, self.h)
        git(self.svc, "commit", "-q", "--allow-empty", "-m", "fix r1-01")
        fix = git(self.svc, "rev-parse", "HEAD")
        recs = [{"schema": "verify/1", "ts": "t", "record": "finding", "review_id": "5.1-r1", "finding_id": "5.1-r1-01",
                 "reviewer": "codex gpt-test", "range": {"svc": f"{self.b}..{self.h}"}, "file": "a", "line": 1,
                 "severity": "blocking"},
                {"schema": "verify/1", "ts": "t", "record": "disposition", "finding_id": "5.1-r1-01",
                 "disposition": "fixed", "sha": fix, "by": "t"}]
        with open(os.path.join(self.scope, "artifacts", "review-5.1.jsonl"), "a") as fh:
            fh.writelines(json.dumps(r) + "\n" for r in recs)
        return fix

    def test_blocking_fix_needs_a_later_review(self):
        # 5.3-r2-03: /plan §6.8 "review the fixes again", enforced
        fix = self.blocking_finding_fixed()
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        code, doc = self.gate_json("--blocking")
        self.assertIn("rereview:5.1-r1-01", [b["id"] for b in doc["blocks"]])
        self.review_record(self.b, fix)            # r1 again: a review minted no later never saw the fix
        code, doc = self.gate_json("--blocking")
        self.assertIn("rereview:5.1-r1-01", [b["id"] for b in doc["blocks"]])
        self.review_record(self.h, fix, "5.1-r2")  # r2 covers the fix
        code, doc = self.gate_json("--blocking")
        self.assertEqual((code, doc["verdict"]), (0, "pass"), doc)

    def test_an_unreadable_later_review_does_not_hide_one_that_covers_the_fix(self):
        # kalpa-iris 16: a history rewrite lost r2's head; r3 covers the fix. The unreadable
        # review alone blocks, and stops blocking once a readable one covers the fix.
        fix = self.blocking_finding_fixed()
        self.review_record(self.h, "0123456789abcdef0123456789abcdef01234567", "5.1-r2")
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        code, doc = self.gate_json("--blocking")
        found = [b for b in doc["blocks"] if b["id"] == "rereview:5.1-r1-01"]
        self.assertTrue(found and "cannot read" in json.dumps(found), doc["blocks"])
        self.review_record(self.h, fix, "5.1-r3")
        code, doc = self.gate_json("--blocking")
        self.assertNotIn("rereview:5.1-r1-01", [b["id"] for b in doc["blocks"]], doc["blocks"])

    def test_unreadable_repo_blocks_instead_of_counting_zero(self):
        # 5.3-r2-02: a git failure is never "no commits"
        with open(os.path.join(self.scope, "closeout-prep.md"), "a") as fh:
            fh.write("\n- base: 5.1 gone 0123456789abcdef0123456789abcdef01234567\n")
        self.review_record(self.b, self.h)
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        code, doc = self.gate_json("--blocking")
        self.assertIn("review:gone", [b["id"] for b in doc["blocks"]])

    def lane_with_the_trunk_merged_in(self):
        """The unit's work moves to a lane; the trunk (main) goes back to the base, takes
        another unit's commit — dated before the unit's, as a long-lived lane meets — and is
        merged into the lane. Returns the other unit's commit."""
        git(self.svc, "checkout", "-q", "-b", "lane")
        git(self.svc, "branch", "-f", "main", self.b)
        git(self.svc, "checkout", "-q", "main")
        subprocess.run(["git", "-C", self.svc, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                        "--allow-empty", "-m", "another unit's work"], check=True,
                       env=dict(os.environ, GIT_AUTHOR_DATE="2000-01-01T00:00:00", GIT_COMMITTER_DATE="2000-01-01T00:00:00"))
        other = git(self.svc, "rev-parse", "HEAD")
        git(self.svc, "checkout", "-q", "lane")
        git(self.svc, "merge", "-q", "--no-ff", "-m", "merge the trunk into the lane", "main")
        return other

    def test_trunk_merged_into_the_lane_is_not_the_units_first_commit(self):
        # kalpa-iris 5.2: another unit's commits arrive by a merge of the trunk into the lane;
        # the review is taken from that merge-in on. The unit's own first commit is in its range.
        other = self.lane_with_the_trunk_merged_in()
        git(self.svc, "commit", "-q", "--allow-empty", "-m", "more unit work")
        self.review_record(other, git(self.svc, "rev-parse", "HEAD"))
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        code, doc = self.gate_json("--blocking")
        self.assertEqual((code, doc["verdict"]), (0, "pass"), doc)

    def test_review_from_a_trunk_merge_does_not_cover_what_it_did_not_read(self):
        # the same history, but the review starts after the unit's later commit: the unit's
        # first commit is in no review's range, and the merge does not hide that
        self.lane_with_the_trunk_merged_in()
        merged = git(self.svc, "rev-parse", "HEAD")
        git(self.svc, "commit", "-q", "--allow-empty", "-m", "more unit work")
        self.review_record(merged, git(self.svc, "rev-parse", "HEAD"))
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        code, doc = self.gate_json("--blocking")
        self.assertIn("review:svc", [b["id"] for b in doc["blocks"]])

    def trunk_with_another_unit_landed_first(self):
        """The unit works on a lane and merges the trunk in; meanwhile another unit lands on the
        shared trunk first. The lane is merged back (a PR merge commit) and HEAD is the clean
        trunk. Returns (the other unit's commit, the lane's tip)."""
        git(self.svc, "checkout", "-q", "-b", "lane")                 # unit work = self.h
        git(self.svc, "branch", "-f", "main", self.b)
        git(self.svc, "checkout", "-q", "-b", "other", self.b)
        subprocess.run(["git", "-C", self.svc, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                        "--allow-empty", "-m", "another unit's work"], check=True,  # older than the unit's work
                       env=dict(os.environ, GIT_AUTHOR_DATE="2000-01-01T00:00:00", GIT_COMMITTER_DATE="2000-01-01T00:00:00"))
        other = git(self.svc, "rev-parse", "HEAD")
        git(self.svc, "checkout", "-q", "main")
        git(self.svc, "merge", "-q", "--no-ff", "-m", "merge the other unit's PR", "other")
        git(self.svc, "checkout", "-q", "lane")
        git(self.svc, "merge", "-q", "--no-ff", "-m", "merge the trunk into the lane", "main")
        git(self.svc, "commit", "-q", "--allow-empty", "-m", "more unit work")
        tip = git(self.svc, "rev-parse", "HEAD")
        git(self.svc, "checkout", "-q", "main")
        git(self.svc, "merge", "-q", "--no-ff", "-m", "merge the unit's PR", "lane")
        return other, tip

    def test_another_units_earlier_landing_is_not_the_units_first_commit(self):
        # 164.2: on a shared trunk the oldest commit since the unit's base was another scope's
        # (backbone 163.2, infra 158.3), so a fully reviewed unit read "never reviewed"
        # reviews split at the trunk merge-in, as there: the first ends before it, the next
        # starts after it, so neither range holds the other unit's commit
        _, tip = self.trunk_with_another_unit_landed_first()
        self.review_record(self.b, self.h)
        self.review_record(git(self.svc, "rev-parse", f"{tip}^"), tip, "5.1-r2")
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        code, doc = self.gate_json("--blocking")
        self.assertEqual((code, doc["verdict"]), (0, "pass"), doc)

    def test_another_units_landing_does_not_hide_an_unreviewed_first_commit(self):
        # the same history, reviewed only from the trunk merge-in on: the unit's own first
        # commit is still in no review's range
        _, tip = self.trunk_with_another_unit_landed_first()
        merge_in = git(self.svc, "rev-parse", f"{tip}^")
        self.review_record(merge_in, tip)
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        code, doc = self.gate_json("--blocking")
        self.assertIn("review:svc", [b["id"] for b in doc["blocks"]])

    def test_a_lane_whose_base_merged_the_trunk_in_is_not_blocked_by_the_trunk(self):
        # kalpa-iris 8.3: the unit's lane began by merging the trunk in, and that merge is its
        # base; the lane landed by a PR into the lane it branched from. The PR merge's side holds
        # the trunk's commits too — reachable from the base, older than the unit's — so a reviewed
        # unit read "never reviewed".
        parent = self.h
        git(self.svc, "checkout", "-q", "-b", "trunk", self.b)
        subprocess.run(["git", "-C", self.svc, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                        "--allow-empty", "-m", "the trunk's work"], check=True,
                       env=dict(os.environ, GIT_AUTHOR_DATE="2000-01-01T00:00:00", GIT_COMMITTER_DATE="2000-01-01T00:00:00"))
        git(self.svc, "checkout", "-q", "-b", "feature/8-u", parent)
        git(self.svc, "merge", "-q", "--no-ff", "-m", "merge the trunk into the lane", "trunk")
        base = git(self.svc, "rev-parse", "HEAD")
        git(self.svc, "commit", "-q", "--allow-empty", "-m", "the unit's work")
        head = git(self.svc, "rev-parse", "HEAD")
        git(self.svc, "checkout", "-q", "main")
        git(self.svc, "merge", "-q", "--no-ff", "-m", "Merge pull request #54 from org/feature/8-u", "feature/8-u")
        prep = os.path.join(self.scope, "closeout-prep.md")
        with open(prep) as fh:
            text = fh.read()
        self.assertIn(self.b, text)
        with open(prep, "w") as fh:
            fh.write(text.replace(self.b, base))
        self.review_record(base, head)
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        code, doc = self.gate_json("--blocking")
        self.assertEqual((code, doc["verdict"]), (0, "pass"), doc)

    def test_an_unreviewed_first_pr_of_the_unit_still_blocks(self):
        # review of the gate fix, finding 1: the unit lands U through M1 and V through M2, and only
        # V is reviewed. M1's side holds no reviewed head, but its branch names the unit, so U is
        # the unit's first commit and it was never reviewed.
        git(self.svc, "checkout", "-q", "-b", "feature/5.1-u")   # U = self.h
        git(self.svc, "checkout", "-q", "main")
        git(self.svc, "reset", "-q", "--hard", self.b)
        git(self.svc, "merge", "-q", "--no-ff", "-m", "Merge pull request #1 from org/feature/5.1-u", "feature/5.1-u")
        m1 = git(self.svc, "rev-parse", "HEAD")
        git(self.svc, "checkout", "-q", "-b", "fix/5.1-v")
        git(self.svc, "commit", "-q", "--allow-empty", "-m", "V")
        v = git(self.svc, "rev-parse", "HEAD")
        git(self.svc, "checkout", "-q", "main")
        git(self.svc, "merge", "-q", "--no-ff", "-m", "Merge pull request #2 from org/fix/5.1-v", "fix/5.1-v")
        self.review_record(m1, v)
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        code, doc = self.gate_json("--blocking")
        self.assertIn("review:svc", [b["id"] for b in doc["blocks"]])

    def test_a_failed_history_query_blocks_instead_of_guessing(self):
        # review of the gate fix, finding 2: a git failure is never "not a merge"
        self.trunk_with_another_unit_landed_first()
        self.review_record(self.b, "0123456789abcdef0123456789abcdef01234567")  # a head git cannot read
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        code, doc = self.gate_json("--blocking")
        found = [b for b in doc["blocks"] if b["id"] == "review:svc"]
        self.assertTrue(found and "cannot determine" in json.dumps(found), doc["blocks"])

    def test_an_unreadable_review_base_blocks(self):
        # review round 2, finding 1: a git error on the base read as "not an ancestor", so a
        # nonexistent base made every commit "inside" the review
        self.review_record("0123456789abcdef0123456789abcdef01234567", self.h)
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        code, doc = self.gate_json("--blocking")
        found = [b for b in doc["blocks"] if b["id"] == "review:svc"]
        self.assertTrue(found and "cannot determine" in json.dumps(found), doc["blocks"])

    def test_a_later_squash_does_not_clear_an_unreviewed_first_pr(self):
        # review round 2, finding 2: the unit lands U by a named merge, then V by squash; a
        # review of only M1..V matched the squash landing and cleared U
        # (a two-commit lane editing an existing file, so it lands by squash arrival, not patch-id)
        git(self.svc, "checkout", "-q", "-b", "feature/5.1-u")   # U = self.h
        git(self.svc, "checkout", "-q", "main")
        git(self.svc, "reset", "-q", "--hard", self.b)
        app = os.path.join(self.svc, "app.go")
        with open(app, "w") as fh:
            fh.write(APP)
        git(self.svc, "add", "app.go")
        git(self.svc, "commit", "-q", "-m", "seed")
        git(self.svc, "merge", "-q", "--no-ff", "-m", "Merge pull request #1 from org/feature/5.1-u", "feature/5.1-u")
        m1 = git(self.svc, "rev-parse", "HEAD")
        git(self.svc, "checkout", "-q", "-b", "fix/5.1-v")
        for n, word in ((2, "offsetTwo"), (7, "offsetSeven")):
            with open(app) as fh:
                text = fh.read()
            with open(app, "w") as fh:
                fh.write(text.replace(f"\treturn value{n}\n", f"\treturn value{n} + {word}\n"))
            git(self.svc, "commit", "-q", "-am", f"V{n}")
        v = git(self.svc, "rev-parse", "HEAD")
        git(self.svc, "checkout", "-q", "main")
        git(self.svc, "merge", "-q", "--squash", "fix/5.1-v")
        git(self.svc, "commit", "-q", "-m", "V (#2)")
        self.review_record(m1, v)
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        code, doc = self.gate_json("--blocking")
        self.assertIn("review:svc", [b["id"] for b in doc["blocks"]])

    def test_review_that_starts_after_the_base_does_not_cover(self):
        git(self.svc, "commit", "-q", "--allow-empty", "-m", "more")
        self.review_record(self.h, git(self.svc, "rev-parse", "HEAD"))
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        code, doc = self.gate_json("--blocking")
        self.assertIn("review:svc", [b["id"] for b in doc["blocks"]])


APP = "".join(f"func f{i}() int {{\n\treturn value{i}\n}}\n\n" for i in range(10))


class TestLaneUnitReviews(Fixture):
    """WellMed 246.4: a phase run as lanes logs each /review under `<phase>-<lane>`; the gate reads
    those logs as the phase's own — for coverage AND for what each log still owes."""

    def setUp(self):
        super().setUp()
        self.ledger()
        self.b = git(self.svc, "rev-parse", "HEAD")
        git(self.svc, "commit", "-q", "--allow-empty", "-m", "lane work")
        self.h = git(self.svc, "rev-parse", "HEAD")

    def log_for(self, unit, *recs):
        with open(os.path.join(self.scope, "artifacts", f"review-{unit}.jsonl"), "a") as fh:
            fh.writelines(json.dumps({"schema": "verify/1", "ts": "t", **r}) + "\n" for r in recs)

    def review(self, unit, base, head, n=1, reviewer="codex gpt-test", ts="t"):
        self.log_for(unit, {"record": "review", "review_id": f"{unit}-r{n}", "reviewer": reviewer,
                            "range": {"svc": f"{base}..{head}"}, "shas": {"base": base, "head": head},
                            "passes": "p", "findings": 0, "verdict": "SHIP", "ts": ts})

    def finding(self, unit, severity="should-fix"):
        self.log_for(unit, {"record": "finding", "review_id": f"{unit}-r1", "finding_id": f"{unit}-r1-01",
                            "reviewer": "codex gpt-test", "range": {"svc": f"{self.b}..{self.h}"},
                            "file": "a", "line": 1, "severity": severity})

    def checked(self):  # a phase run as lanes names its head (§6.6)
        head = git(self.svc, "rev-parse", "HEAD")
        self.verify("codex gpt-test", [self.v("ok", "pass")], ("--range", f"svc={self.b}..{head}"))

    def blocks(self):
        self.checked()
        code, doc = self.gate_json("--blocking")
        self.assertEqual(code, 1 if doc["blocks"] else 0, doc)
        return [b["id"] for b in doc["blocks"]]

    def test_lane_reviews_cover_the_phase(self):
        self.review("5.1-lab", self.b, self.h)
        self.review("5.1-w2-bpjs", self.h, self.h)
        self.assertEqual(self.blocks(), [])

    def test_a_commit_outside_every_lane_review_still_blocks(self):
        git(self.svc, "commit", "-q", "--allow-empty", "-m", "second lane")
        self.review("5.1-lab", self.h, git(self.svc, "rev-parse", "HEAD"))
        self.assertEqual(self.blocks(), ["review:svc"])

    def test_another_phases_lane_never_counts(self):
        for unit in ("5.10-x", "5.2-x", "5.1x-lab", "15.1-x", "5.1.2-x"):
            self.review(unit, self.b, self.h)
        self.assertEqual(self.blocks(), ["review:svc"])

    def test_a_lane_finding_without_a_disposition_blocks(self):
        self.review("5.1-lab", self.b, self.h)
        self.finding("5.1-lab")
        self.assertEqual(self.blocks(), ["5.1-lab-r1-01"])

    def test_a_lanes_blocking_fix_needs_a_later_review_of_that_lane(self):
        self.review("5.1-lab", self.b, self.h)
        self.finding("5.1-lab", "blocking")
        git(self.svc, "commit", "-q", "--allow-empty", "-m", "the fix")
        fix = git(self.svc, "rev-parse", "HEAD")
        self.log_for("5.1-lab", {"record": "disposition", "finding_id": "5.1-lab-r1-01", "disposition": "fixed",
                                 "sha": fix, "via": "anchor", "by": "t"})
        self.review("5.1-jurnal", self.b, fix, n=2)  # round numbers of two lanes are not comparable
        self.assertEqual(self.blocks(), ["rereview:5.1-lab-r1-01"])
        self.review("5.1-lab", self.h, fix, n=2)
        self.assertEqual(self.blocks(), [])

    def test_an_approved_table_wants_each_lanes_outcomes_accepted(self):
        with open(self.table) as fh:
            text = fh.read()
        with open(self.table, "w") as fh:
            fh.write(text.replace("**Revision:** 1\n", "**Revision:** 1\n**Approved:** rev 1 — t, 2026-12-28\n"))
        self.review("5.1-lab", self.b, self.h)
        self.finding("5.1-lab")
        self.log_for("5.1-lab", {"record": "disposition", "finding_id": "5.1-lab-r1-01", "disposition": "rejected",
                                 "reason": "fine", "by": "t"})
        self.assertEqual(self.blocks(), ["review-acceptance:5.1-lab"])
        self.log_for("5.1-lab", {"record": "acceptance", "by": "t"})
        self.assertEqual(self.blocks(), [])

    def test_a_lanes_fallback_reviewer_is_marked(self):
        self.review("5.1-lab", self.b, self.h, reviewer="claude-lean sonnet", ts="2026-12-28T02:00:00Z")
        # a codex review elsewhere clears it only when it is later AND covers it (§5.3)
        self.review("5.1", self.b, self.h, ts="2026-12-28T01:00:00Z")
        self.review("5.1", self.h, self.h, n=2, ts="2026-12-28T03:00:00Z")
        self.checked()
        code, doc = self.gate_json("--blocking")
        self.assertEqual((code, doc["marker"]), (0, "⚠ judge: review claude-lean sonnet"), doc)
        self.review("5.1", self.b, self.h, n=3, ts="2026-12-28T04:00:00Z")
        code, doc = self.gate_json("--blocking")
        self.assertEqual((code, doc["marker"]), (0, ""), doc)

    def test_a_lane_reviewed_repo_runs_only_at_a_named_head(self):
        # review adhoc-01: an older phase review pinned the run to code from before the lane's fix
        self.review("5.1", self.b, self.h)
        git(self.svc, "commit", "-q", "--allow-empty", "-m", "lane fix")
        fix = git(self.svc, "rev-parse", "HEAD")
        self.review("5.1-lab", self.h, fix)
        args = ("run", "--table", self.table, "--log", self.log, "--owner", "5.1")
        p = run("verify-run.py", *args, env=self.env)
        self.assertEqual(p.returncode, 3, p.stdout)
        self.assertIn("--range svc=", p.stderr)
        self.assertFalse(os.path.exists(self.log))
        self.assertEqual(run("verify-run.py", *args, "--range", f"svc={self.b}..{fix}", env=self.env).returncode, 0)
        self.assertEqual(json.loads(open(self.log).readline())["ran_at"], fix)

    def test_a_lanes_rejection_is_audited(self):
        self.set_table([row("ok", "true"), row("p1-rejections-justified", "judge", rung="2")])
        self.log_for("5.10-x", {"record": "disposition", "finding_id": "5.10-x-r1-01", "disposition": "rejected"})
        self.log_for("5.1-lab", {"record": "disposition", "finding_id": "5.1-lab-r1-01", "disposition": "fixed"})

        def command():
            rid = self.verify()
            return [r["command"] for r in map(json.loads, open(self.log)) if r.get("run_id") == rid
                    and r.get("check_id") == "p1-rejections-justified" and r["run_state"] == "pending"]
        self.assertEqual(command(), ["auto: no rejected disposition in review-5.1.jsonl or its 1 lane log(s)"])
        self.log_for("5.1-lab", {"record": "disposition", "finding_id": "5.1-lab-r1-02", "disposition": "rejected"})
        self.assertEqual(command(), ["judge"])


class TestLandedThroughSquash(Fixture):
    """§5.2.2: a lane's fix that reached the trunk by squash or rebase counts as merged, and so
    does a review of that lane; a fix that never reached it still blocks.

    Each row: the unit's lane holds L (reviewed in r1, one blocking finding), F (its fix,
    reviewed in r2) and, when `follow` is set, F2 — a fix for an r2 finding pushed after the
    lane was squashed, never merged. Verification ran on the lane; then the lane lands on main
    as `land` says and is deleted, so its commits are reachable from nothing but the logs."""

    def write(self, old, new):
        path = os.path.join(self.svc, "app.go")
        text = ""
        if old:
            with open(path) as fh:
                text = fh.read()
            self.assertEqual(text.count(old), 1, old)
        with open(path, "w") as fh:
            fh.write(text.replace(old, new) if old else new)
        git(self.svc, "add", "-A")

    def commit(self, msg):
        git(self.svc, "commit", "-q", "-m", msg)
        return git(self.svc, "rev-parse", "HEAD")

    def append(self, *recs):
        with open(os.path.join(self.scope, "artifacts", "review-5.1.jsonl"), "a") as fh:
            fh.writelines(json.dumps(dict({"schema": "verify/1", "ts": "t"}, **r)) + "\n" for r in recs)

    def review(self, rid, base, head, key="svc"):
        return {"record": "review", "review_id": rid, "reviewer": "codex gpt-test", "range": {key: f"{base}..{head}"},
                "shas": {"base": base, "head": head}, "passes": "p", "findings": 1, "verdict": "FIX"}

    def finding(self, rid, n, base, head, key="svc"):
        return {"record": "finding", "review_id": rid, "finding_id": f"{rid}-0{n}", "reviewer": "codex gpt-test",
                "range": {key: f"{base}..{head}"}, "file": "app.go", "line": 1, "severity": "blocking"}

    def fixed(self, fid, sha):
        return {"record": "disposition", "finding_id": fid, "disposition": "fixed", "sha": sha, "repo": "svc",
                "via": "anchor", "by": "t"}

    def build(self, land, follow=False, key="svc"):
        self.write(None, APP)
        self.commit("app")
        self.ledger()
        b = git(self.svc, "rev-parse", "HEAD")
        git(self.svc, "checkout", "-q", "-b", "lane")
        self.write("\treturn value3\n", "\tif value3 < 0 {\n\t\tlog.Print(\"negative value3\")\n\t}\n\treturn value3\n")
        lc = self.commit("L handler")
        self.write('\t\tlog.Print("negative value3")\n', '\t\treturn fmt.Errorf("negative value3: %d", value3)\n')
        fc = self.commit("F fail loud")
        self.append(self.review("5.1-r1", b, lc, key), self.finding("5.1-r1", 1, b, lc, key), self.fixed("5.1-r1-01", fc),
                 self.review("5.1-r2", lc, fc, key))
        self.verify("codex gpt-test", [self.v("ok", "pass")])  # evidence at the lane's head
        git(self.svc, "checkout", "-q", "main")
        self.write("\treturn value0\n", "\treturn value0 + trunkOffset\n")
        self.commit("unrelated trunk work")
        if land == "squash":
            git(self.svc, "merge", "-q", "--squash", "lane")
            self.commit("lane (#1)")
        elif land == "rebase":
            for c in (lc, fc):
                git(self.svc, "cherry-pick", c)
        if follow:
            git(self.svc, "checkout", "-q", "lane")
            self.write("\treturn value7\n", "\tif value7 > limitSeven {\n\t\treturn clampSeven(value7)\n\t}\n"
                       "\treturn value7\n")
            f2 = self.commit("F2 follow-up, never merged")
            self.append(self.finding("5.1-r2", 1, lc, fc, key), self.fixed("5.1-r2-01", f2))
            git(self.svc, "checkout", "-q", "main")
        git(self.svc, "branch", "-q", "-D", "lane")

    def test_landings(self):
        # (name, how the lane lands, follow-up F2, review-log repo key, block ids that must
        #  appear, block ids that must not)
        gone = "svc.worktrees/fix-5"  # a review run in a worktree since removed
        cases = [
            ("squash merge", "squash", False, "svc", [], ["unmerged:5.1-r1-01", "review:svc", "ok"]),
            ("rebase merge", "rebase", False, "svc", [], ["unmerged:5.1-r1-01", "review:svc", "ok"]),
            ("squash merge, logged under a gone worktree's key", "squash", False, gone, [],
             ["unmerged:5.1-r1-01", "review:svc", "rereview:5.1-r1-01"]),
            ("lane never merged", None, False, "svc", ["unmerged:5.1-r1-01", "ok"], []),
            ("follow-up pushed after the squash", "squash", True, "svc", ["unmerged:5.1-r2-01"],
             ["unmerged:5.1-r1-01", "review:svc"]),
        ]
        for name, land, follow, key, must, mustnt in cases:
            with self.subTest(name):
                self.tearDown()
                self.setUp()
                self.build(land, follow, key)
                code, doc = self.gate_json("--blocking")
                ids = [b["id"] for b in doc["blocks"]]
                for i in must:
                    self.assertIn(i, ids, doc["messages"])
                for i in mustnt:
                    self.assertNotIn(i, ids, doc["messages"])
                self.assertEqual(code, 1 if must else 0, ids)


class TestActiveCheckout(TestLandedThroughSquash):
    """The gate reads git from the checkout it runs in (verify_lib.repo_root rule 3) or the one
    --at names. A lane records its reviews in the driver's scope folder, in the main checkout,
    while its fixes sit only on its own worktree's branch (kalpa-iris 13: read from the main
    checkout's branch, each unmerged fix sent the gate into a squash search that grew to GBs)."""

    test_landings = None  # the parent's table; this class borrows only its builders

    def build_lane(self):
        self.write(None, APP)
        self.commit("app")
        self.ledger()
        b = git(self.svc, "rev-parse", "HEAD")
        self.lane = os.path.join(self.projects, "svc.lane")
        git(self.svc, "worktree", "add", "-q", "-b", "lane", self.lane)
        os.makedirs(os.path.join(self.lane, "sub"))
        main_svc, self.svc = self.svc, self.lane   # write/commit act on the lane worktree
        self.write("\treturn value3\n", "\tif value3 < 0 {\n\t\tlog.Print(\"negative value3\")\n\t}\n\treturn value3\n")
        lc = self.commit("L handler")
        self.write('\t\tlog.Print("negative value3")\n', '\t\treturn fmt.Errorf("negative value3: %d", value3)\n')
        fc = self.commit("F fail loud")
        self.svc = main_svc
        self.append(self.review("5.1-r1", b, lc), self.finding("5.1-r1", 1, b, lc), self.fixed("5.1-r1-01", fc),
                    self.review("5.1-r2", lc, fc))
        self.verify("codex gpt-test", [self.v("ok", "pass")])

    def gate_in(self, cwd, *extra):
        p = run("verdict-gate.py", "--scope", self.scope, "--unit", "5.1", "--json", "--blocking", *extra,
                cwd=cwd, env=self.env)
        doc = json.loads(p.stdout)
        return p.returncode, [b["id"] for b in doc["blocks"]], doc

    def test_lane_checkout_answers_for_the_lane(self):
        self.build_lane()
        elsewhere = self.tmp.name  # not a checkout of svc: the main checkout decides
        cases = [  # (name, cwd, extra args, fix block expected, checkout the report names)
            ("run from the lane worktree", self.lane, (), False, self.lane),
            ("run from a lane subdirectory", os.path.join(self.lane, "sub"), (), False, self.lane),
            ("run from outside any checkout", elsewhere, (), True, self.svc),
            ("--at the lane from outside", elsewhere, ("--at", self.lane), False, self.lane),
            ("run from the main checkout", self.svc, (), True, self.svc),
        ]
        for name, cwd, extra, blocked, where in cases:
            with self.subTest(name):
                code, ids, doc = self.gate_in(cwd, *extra)
                (self.assertIn if blocked else self.assertNotIn)("unmerged:5.1-r1-01", ids, doc["messages"])
                self.assertEqual(code, 1 if blocked else 0, ids)
                reads = [r for r in doc["report"] if r.startswith("read   svc: ")]
                self.assertEqual(len(reads), 1, doc["report"])
                path = reads[0].split(": ", 1)[1].rsplit(" (", 1)[0]
                self.assertEqual(os.path.realpath(path), os.path.realpath(where))
                self.assertIn("(lane)" if where == self.lane else "(main)", reads[0])

    def test_all_mode_names_the_checkouts_it_read(self):
        self.build_lane()
        p = run("verdict-gate.py", "--scope", self.scope, "--all", "--json", cwd=self.lane, env=self.env)
        reads = json.loads(p.stdout)["reads"]
        self.assertEqual(len(reads), 1, reads)
        self.assertIn(os.path.realpath(self.lane), reads[0])
        text = run("verdict-gate.py", "--scope", self.scope, "--all", cwd=self.lane, env=self.env).stdout
        self.assertIn("read   svc: ", text)

    def test_verify_at_names_a_checkout_per_repo(self):
        # a unit with open PRs in two repos: --at shows one of them, $VERIFY_AT the other
        self.build_lane()
        web = os.path.join(self.projects, "web")
        os.makedirs(web)
        git(web, "init", "-q", "-b", "main")
        git(web, "commit", "-q", "--allow-empty", "-m", "web")
        web_lane = os.path.join(self.projects, "web.lane")
        git(web, "worktree", "add", "-q", "-b", "lane", web_lane)
        with open(os.path.join(self.scope, "closeout-prep.md"), "a") as fh:
            fh.write(f"\n- base: 5.1 web {git(web, 'rev-parse', 'HEAD')}\n")
        for name, at, env in (("--at one, VERIFY_AT the other", web_lane, self.lane),
                              ("VERIFY_AT both", None, os.pathsep.join((web_lane, self.lane)))):
            with self.subTest(name):
                p = run("verdict-gate.py", "--scope", self.scope, "--unit", "5.1", "--json", "--blocking",
                        *(("--at", at) if at else ()), cwd=self.tmp.name, env=dict(self.env, VERIFY_AT=env))
                doc = json.loads(p.stdout)
                reads = "\n".join(r for r in doc["report"] if r.startswith("read "))
                self.assertIn(os.path.realpath(self.lane) + " (lane)", reads)
                self.assertIn(os.path.realpath(web_lane) + " (lane)", reads)
                self.assertNotIn("unmerged:5.1-r1-01", [b["id"] for b in doc["blocks"]])
        # one bad path among good ones is still an error, never skipped
        p = run("verdict-gate.py", "--scope", self.scope, "--unit", "5.1", "--at", web_lane, cwd=self.tmp.name,
                env=dict(self.env, VERIFY_AT=os.pathsep.join((self.lane, os.path.join(self.lane, "gone")))))
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)
        self.assertIn("not a git checkout", p.stderr)

    def test_a_missing_explicit_checkout_is_an_error_not_a_fallback(self):
        # review adhoc-r2-01: a typo or a removed worktree must not verify main instead
        self.build_lane()
        gone = os.path.join(self.lane, "no-such-dir")
        p = run("verdict-gate.py", "--scope", self.scope, "--unit", "5.1", "--at", gone, cwd=self.tmp.name,
                env=self.env)
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)
        self.assertIn("not a git checkout", p.stderr)
        p = run("verify-run.py", "run", "--table", self.table, "--log", self.log, "--owner", "5.1",
                cwd=self.tmp.name, env=dict(self.env, VERIFY_AT=gone))
        self.assertNotEqual(p.returncode, 0, p.stdout)
        self.assertIn("not a git checkout", p.stdout + p.stderr)

    def test_an_explicit_checkout_of_another_repo_is_an_error(self):
        # review adhoc-r3-02: --at an existing checkout of an unrelated repo must not verify main
        self.build_lane()
        other = os.path.join(self.tmp.name, "other")
        os.makedirs(other)
        git(other, "init", "-q", "-b", "main")
        p = run("verdict-gate.py", "--scope", self.scope, "--unit", "5.1", "--at", other, cwd=self.tmp.name,
                env=self.env)
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)
        self.assertIn("not one of this run's repos", p.stderr)
        p = run("verify-run.py", "run", "--table", self.table, "--log", self.log, "--owner", "5.1",
                cwd=self.tmp.name, env=dict(self.env, VERIFY_AT=other))
        self.assertIn("not one of this run's repos", p.stdout + p.stderr)

    def test_runner_and_gate_read_the_same_checkout(self):
        # review adhoc-01: a check that passes on main but fails on the lane must fail when
        # the runner runs from the lane, or main's evidence would clear the lane's code
        self.write(None, APP)
        self.commit("app")
        self.ledger()
        self.lane = os.path.join(self.projects, "svc.lane")
        git(self.svc, "worktree", "add", "-q", "-b", "lane", self.lane)
        with open(os.path.join(self.svc, "main-only.txt"), "w") as fh:
            fh.write("x\n")
        git(self.svc, "add", "-A")
        git(self.svc, "commit", "-q", "-m", "main only")
        self.set_table([row("ok", "test -f main-only.txt")])
        for name, cwd, env, want in (("from main", self.svc, self.env, "pass"),
                                     ("from the lane", self.lane, self.env, "fail"),
                                     ("VERIFY_AT the lane", self.tmp.name, dict(self.env, VERIFY_AT=self.lane), "fail")):
            with self.subTest(name):
                p = run("verify-run.py", "run", "--table", self.table, "--log", self.log, "--owner", "5.1",
                        cwd=cwd, env=env)
                line = next(x for x in p.stdout.splitlines() if " ok " in f" {x} " or x.split()[1:2] == ["ok"])
                self.assertEqual(line.split()[0], want, p.stdout)


class TestLedgerBase(Fixture):
    def test_base_recorded_once(self):
        first = self.ledger()
        self.assertEqual(first.returncode, 0, first.stderr)
        sha_a = git(self.svc, "rev-parse", "HEAD")
        self.assertIn(f"base: 5.1 svc {sha_a}", first.stdout)
        git(self.svc, "commit", "-q", "--allow-empty", "-m", "b")
        again = self.ledger("--resumed")
        self.assertIn(f"base: kept 5.1 svc {sha_a}", again.stdout)
        with open(os.path.join(self.scope, "closeout-prep.md")) as fh:
            self.assertEqual(fh.read().count("- base: 5.1 svc "), 1)

    def test_two_repos_in_one_call(self):
        # The joined base block once went to awk via -v; BSD awk rejects a newline there.
        svc2 = os.path.join(self.projects, "svc2")
        os.makedirs(svc2)
        git(svc2, "init", "-q", "-b", "main")
        git(svc2, "commit", "-q", "--allow-empty", "-m", "a")
        p = self.ledger("--repo", svc2)
        with open(os.path.join(self.scope, "closeout-prep.md")) as fh:
            lines = fh.read().splitlines()
        for name, path in (("svc", self.svc), ("svc2", svc2)):
            line = f"- base: 5.1 {name} {git(path, 'rev-parse', 'HEAD')}"
            self.assertIn(line, lines, p.stdout)
        header = next(i for i, l in enumerate(lines) if l.startswith("## Phase 1: x"))
        self.assertEqual(lines[header + 2:header + 4],
                         [l for l in lines if l.startswith("- base: 5.1 ")])

    def test_worktree_named_by_main_checkout_and_explicit_base(self):
        # kalpa-iris scope 1 recorded `1-code-inventory <HEAD>` — the worktree's basename and
        # a HEAD that already carried the scope's doc commits.
        agreed = git(self.svc, "rev-parse", "HEAD")
        wt = os.path.join(self.tmp.name, "wt", "1-x")
        git(self.svc, "worktree", "add", "-q", "-b", "feature/x", wt)
        git(wt, "commit", "-q", "--allow-empty", "-m", "scope docs")
        p = subprocess.run(["bash", script("ledger-init.sh"), self.scope, "--plan", self.plan, "--phase", "1: x",
                            "--repo", wt, "--base", "main"], capture_output=True, text=True, env=self.env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn(f"base: 5.1 svc {agreed}", p.stdout)
        bad = subprocess.run(["bash", script("ledger-init.sh"), self.scope, "--plan", self.plan, "--phase", "1: x",
                              "--repo", wt, "--base", "no-such-rev"], capture_output=True, text=True, env=self.env)
        self.assertEqual(bad.returncode, 1)
        self.assertIn("cannot record base SHA", bad.stderr)

    def test_non_repo_fails_loud(self):
        p = subprocess.run(["bash", script("ledger-init.sh"), self.scope, "--plan", self.plan,
                            "--phase", "1: x", "--repo", self.tmp.name], capture_output=True, text=True, env=self.env)
        self.assertEqual(p.returncode, 1)
        self.assertIn("cannot record base SHA", p.stderr)


class TestIndexEnforcement(Fixture):
    def status(self, *extra):
        return run("plans-index.py", "status", self.index, "--num", "5.1", "--status", "✅ Done (2026-09-26)",
                   *extra, env=self.env)

    def validate(self):
        return run("plans-index.py", "validate", self.index, env=self.env)

    def row51(self):
        with open(self.index) as fh:
            return next(line for line in fh if line.startswith("| 5.1 "))

    def test_malformed_gate_mode_refuses_done_instead_of_going_advisory(self):
        self.set_table([row("bad", "exit 1")])
        self.ledger()
        self.verify()
        with open(self.index, "a") as fh:
            fh.write("\n**Gate mode:** blockng\n")
        before = self.row51()
        p = self.status()
        self.assertNotEqual(p.returncode, 0, p.stdout)
        self.assertIn("unknown gate mode", p.stderr)
        self.assertEqual(self.row51(), before)

    def test_blocking_refuses_done(self):
        self.set_table([row("bad", "exit 1")])
        self.ledger()
        self.verify()
        before = self.row51()
        p = self.status("--blocking")
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("[BLOCK] refusing Done for 5.1", p.stderr)
        refusal = p.stderr[p.stderr.index("[BLOCK] refusing Done"):]
        for f in FIELDS:
            self.assertIn(f, refusal)
        self.assertEqual(self.row51(), before)

    def test_not_judged_refuses_in_blocking_and_marks_in_advisory(self):
        self.set_table([row("ok", "true"), row("jr", "judge", rung="2")])
        self.ledger()
        self.verify()
        before = self.row51()
        p = self.status("--blocking")
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("refusing Done for 5.1 — not judged (blocking mode)", p.stderr)
        self.assertEqual(self.row51(), before)
        p = self.status("--advisory")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("⚠ verify not judged: 1 (jr)", self.row51())
        v = run("plans-index.py", "validate", self.index, env=self.env)
        self.assertNotIn("without a passing verdict", v.stdout + v.stderr)

    def test_not_judged_done_row_fails_validate_once_blocking(self):
        # review 7.1-r4-02: an advisory not-judged Done is not conformant under a blocking gate
        self.set_table([row("ok", "true"), row("jr", "judge", rung="2")])
        self.ledger()
        self.verify()
        self.assertEqual(self.status("--advisory").returncode, 0)
        self.assertNotIn("without a passing verdict", self.validate().stdout)
        with open(self.index, "a") as fh:
            fh.write("\n**Gate mode:** blocking\n")
        v = self.validate()
        self.assertIn("without a passing verdict", v.stdout + v.stderr)

    def test_closeout_view_reports_not_judged_without_crashing(self):
        # review 7.1-r4-01: `not-judged` is not a §10 cause; --all crashed on it
        self.set_table([row("ok", "true"), row("jr", "judge", rung="2")])
        self.ledger()
        self.verify()
        text = run("verdict-gate.py", "--scope", self.scope, "--all", env=self.env)
        self.assertEqual(text.returncode, 0, text.stderr)
        self.assertIn("verdict: NOT-JUDGED", text.stdout)
        self.assertIn("⚠ verify not judged jr", text.stdout)
        js = run("verdict-gate.py", "--scope", self.scope, "--all", "--json", env=self.env)
        doc = json.loads(js.stdout)
        self.assertEqual((doc["verdict"], doc["failed"]), ("not-judged", []))

    def test_all_row_run_audits_each_phases_own_rejections(self):
        # review 7.1-r4-03: without --owner, a 5.2 row must not read review-5.1.jsonl
        self.set_table([row("ok", "true"), row("p1-rejections-justified", "judge", rung="2"),
                        row("p2-rejections-justified", "judge", owner="5.2", rung="2")])
        with open(os.path.join(self.scope, "artifacts", "review-5.2.jsonl"), "w") as fh:
            fh.write(json.dumps({"record": "disposition", "finding_id": "5.2-r1-01", "disposition": "rejected"}) + "\n")
        p = run("verify-run.py", "run", "--table", self.table, "--log", self.log, env=self.env)
        rid = p.stdout.split("run_id: ")[1].split()[0]
        got = {r["check_id"]: r["command"] for r in map(json.loads, open(self.log))
               if r.get("run_id") == rid and r["run_state"] == "pending"}
        self.assertEqual(got["p1-rejections-justified"], "auto: no rejected disposition in review-5.1.jsonl")
        self.assertEqual(got["p2-rejections-justified"], "judge")

    def test_pass_writes_done_clean(self):
        self.ledger()
        self.verify("codex gpt-test", [self.v("ok", "pass")])
        p = self.status("--blocking")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("| ✅ Done (2026-09-26) |", self.row51())
        self.assertEqual(self.validate().returncode, 0)

    def test_advisory_marks_and_validate_accepts(self):
        self.set_table([row("bad", "exit 1")])
        self.ledger()
        self.verify()
        p = self.status("--advisory")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("⚠ verify advisory: 1 blocked — see verdict-gate.py --unit 5.1", self.row51())
        self.assertNotIn("(bad)", self.row51())  # a count, never the ID list (149.2: 9,400 chars)
        self.assertEqual(self.validate().returncode, 0)

    def test_hand_edited_done_caught_by_validate(self):
        self.set_table([row("bad", "exit 1")])
        self.ledger()
        self.verify()
        with open(self.index) as fh:
            text = fh.read()
        with open(self.index, "w") as fh:
            fh.write(text.replace("| 5.1 | 🔄 In progress |", "| 5.1 | ✅ Done (by hand) |"))
        p = self.validate()
        self.assertEqual(p.returncode, 1, p.stdout)
        self.assertIn("phase 5.1", p.stdout)
        self.assertIn("written by hand", p.stdout)

    def test_skip_is_loud_in_the_index(self):
        self.set_table([row("bad", "exit 1")])
        p = self.status("--blocking", "--skip-verify", "env down")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("⚠ verify skipped: env down", self.row51())
        self.assertEqual(self.validate().returncode, 0)

    def test_move_with_plans_brings_the_phase_rows(self):
        # 5.3 closeout: child rows follow the scope row and are repointed
        os.makedirs(os.path.join(self.plans, "archive", "5-x"))
        p = run("plans-index.py", "move", self.index, "--num", "5", "--to", "archived",
                "--folder", "archive/5-x/", "--with-plans", env=self.env)
        self.assertEqual(p.returncode, 0, p.stderr)
        with open(self.index) as fh:
            text = fh.read()
        archived = text.split("## Completed / Archived")[1]
        self.assertIn("| 5 |", archived)
        self.assertIn("| 5.1 | 🔄 In progress | archive/5-x/ |", archived)
        self.assertNotIn("| 5.1 ", text.split("## Completed / Archived")[0])

    def test_scope_without_table_is_exempt(self):
        os.remove(self.table)
        p = self.status()
        self.assertEqual(p.returncode, 0)
        self.assertIn("gate not run", p.stderr)


class TestPredatesAndCloseout(Fixture):
    """Scope 5.3: running scopes never reconcile verify (Predates gate), /closeout's --all
    view, and the clean-scope count toward the blocking flip."""

    def table_with(self, rows, predates=None):
        head = f"**Predates gate:** {predates}\n" if predates else ""
        with open(self.table, "w") as fh:
            fh.write(f"# t\n\n**Schema version:** verify/1\n**Revision:** 1\n{head}\n{HEADER}{''.join(rows)}\n")

    def verify_unit(self, unit, judge_items):
        log = os.path.join(self.scope, "artifacts", f"verify-{unit}.jsonl")
        p = run("verify-run.py", "run", "--table", self.table, "--log", log, "--owner", unit, env=self.env)
        rid = p.stdout.split("run_id: ")[1].split()[0]
        path = os.path.join(self.tmp.name, f"j-{unit}.json")
        with open(path, "w") as fh:
            json.dump(judge_items, fh)
        run("verify-run.py", "judged", "--log", log, "--run-id", rid, "--judge", "codex gpt-test",
            "--input", path, env=self.env)
        run("verify-run.py", "finalize", "--log", log, "--run-id", rid, env=self.env)

    def test_predating_phase_is_exempt_and_validate_accepts_its_done(self):
        self.table_with([row("later", "true", owner="5.2")], predates="5.1")
        code, doc = self.gate_json("--blocking")
        self.assertEqual((code, doc["verdict"]), (0, "predates-gate"))
        with open(self.index) as fh:
            text = fh.read()
        with open(self.index, "w") as fh:
            fh.write(text.replace("| 5.1 | 🔄 In progress |", "| 5.1 | ✅ Done (before the gate) |"))
        self.assertEqual(run("plans-index.py", "validate", self.index, env=self.env).returncode, 0)

    def test_predating_phase_that_owns_rows_is_malformed(self):
        self.table_with([row("ok", "true")], predates="5.1")
        p = self.gate()
        self.assertEqual(p.returncode, 3)
        self.assertIn("predates the gate owns rows", p.stderr)

    def closeout(self, *extra):
        return run("verdict-gate.py", "--scope", self.scope, "--all", *extra, env=self.env)

    def test_all_fails_on_any_block_even_in_advisory(self):
        self.table_with([row("ok", "true"), row("bad", "exit 1", owner="5.2")], predates="5.0")
        self.ledger()
        self.verify_unit("5.1", [self.v("ok", "pass")])
        self.verify_unit("5.2", [self.v("bad", "fail")])
        p = self.closeout("--advisory")
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("marker: ⚠ verify failed bad", p.stdout)
        self.assertIn("n/a   5.0  predates the gate", p.stdout)

    def test_all_json_says_which_units_need_verify(self):
        # 5.3-r1-04: closeout must be able to tell "missing verdict" from "failed verdict"
        self.table_with([row("ok", "true"), row("bad", "exit 1", owner="5.2")])
        self.ledger()
        self.verify_unit("5.2", [self.v("bad", "fail")])
        doc = json.loads(self.closeout("--json").stdout)
        units = {u["unit"]: u for u in doc["units"]}
        self.assertTrue(units["5.1"]["needs_verify"])
        self.assertEqual(units["5.1"]["blocks"][0]["what"], "no final verdict")
        self.assertFalse(units["5.2"]["needs_verify"])
        self.assertEqual(units["5.2"]["blocks"][0]["id"], "bad")

    def test_all_passes_clean_with_codex(self):
        self.table_with([row("ok", "true")])
        self.ledger()
        self.verify_unit("5.1", [self.v("ok", "pass")])
        p = self.closeout("--json")
        doc = json.loads(p.stdout)
        self.assertEqual((p.returncode, doc["verdict"], doc["marker"]), (0, "pass", ""))

    def archived_scope(self, n, passing=True):
        folder = os.path.join(self.plans, "archive", f"{n}-s")
        os.makedirs(os.path.join(folder, "artifacts"))
        unit = f"{n}.1"
        with open(os.path.join(folder, "finish-conditions.md"), "w") as fh:
            fh.write(f"# t\n\n**Schema version:** verify/1\n**Revision:** 1\n\n{HEADER}"
                     + row("ok", "true" if passing else "exit 1", owner=unit))
        log = os.path.join(folder, "artifacts", f"verify-{unit}.jsonl")
        p = run("verify-run.py", "run", "--table", os.path.join(folder, "finish-conditions.md"), "--log", log,
                "--owner", unit, env=self.env)
        rid = p.stdout.split("run_id: ")[1].split()[0]
        path = os.path.join(self.tmp.name, f"j{n}.json")
        with open(path, "w") as fh:
            json.dump([self.v("ok", "pass")], fh)
        run("verify-run.py", "judged", "--log", log, "--run-id", rid, "--judge", "codex gpt-test", "--input", path,
            env=self.env)
        run("verify-run.py", "finalize", "--log", log, "--run-id", rid, env=self.env)

    def test_gate_count_needs_a_passing_gated_scope(self):
        # 5.3-r1-05: no ⚠ is not enough — an ungated or failing table never counts
        ungated = os.path.join(self.plans, "archive", "7-s")
        os.makedirs(ungated)
        with open(os.path.join(ungated, "finish-conditions.md"), "w") as fh:
            fh.write(f"# t\n\n**Schema version:** verify/1\n**Revision:** 1\n**Predates gate:** 7.1\n\n{HEADER}")
        self.archived_scope(8, passing=False)
        with open(self.index, "a") as fh:
            fh.write("| 7 | ✅ Done | `archive/7-s/` | s | t |\n| 8 | ✅ Done | `archive/8-s/` | s | t |\n")
        p = run("plans-index.py", "gate-count", self.index, "--discover", env=self.env)
        self.assertIn("clean gated scopes: 0/5", p.stdout)
        self.assertIn("with ⚠: projects 8", p.stdout)
        self.assertEqual(p.stdout.count("projects 8"), 1)  # explicit + --discover counted once

    def test_gate_count_and_reminder_at_five(self):
        rows = ""
        for n in range(1, 7):
            self.archived_scope(n)
            mark = " ⚠ verify advisory: 1 blocked — see artifacts/verify-x-report.md" if n == 6 else ""
            rows += (f"| {n} | ✅ Done | `archive/{n}-s/` | s | t |\n"
                     f"| {n}.1 | ✅ Done{mark} | `archive/{n}-s/` | p | t |\n")
        with open(self.index, "a") as fh:
            fh.write(rows)
        p = run("plans-index.py", "gate-count", self.index, env=self.env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("clean gated scopes: 5/5", p.stdout)
        self.assertIn("with ⚠: projects 6", p.stdout)
        self.assertIn("REMINDER", p.stdout)
        with open(self.index, "w") as fh:
            fh.write(INDEX + rows.replace("| 2.1 | ✅ Done |", "| 2.1 | ✅ Done ⚠ judge: none x |"))
        p = run("plans-index.py", "gate-count", self.index, env=self.env)
        self.assertIn("clean gated scopes: 4/5", p.stdout)
        self.assertNotIn("REMINDER", p.stdout)
        # --discover finds the index under VERIFY_PROJECTS by itself
        p = run("plans-index.py", "gate-count", "--discover", env=self.env)
        self.assertIn("clean gated scopes: 4/5", p.stdout)


class TestStandalonePlan(Fixture):
    """A standalone plan has a bare number (`7`, /plan §2.3): its rows are owned by `7`, its
    ledger base is recorded under `7`, and marking its index row Done runs the gate — a
    whole-number row was never gated, so a standalone plan's Done went unchecked."""

    def setUp(self):
        super().setUp()
        self.scope = os.path.join(self.plans, "7-solo")
        os.makedirs(os.path.join(self.scope, "artifacts"))
        self.plan = os.path.join(self.scope, "7-solo-PLAN.md")
        open(self.plan, "w").close()
        self.log = os.path.join(self.scope, "artifacts", "verify-7.jsonl")
        with open(self.index, "w") as fh:
            fh.write(INDEX.replace("| 5.1 | 🔄 In progress | `5-x/` | phase one | t |\n",
                                   "| 7 | 🔄 In progress | `7-solo/` | standalone | t |\n"))

    def row7(self):
        with open(self.index) as fh:
            return next(line for line in fh if line.startswith("| 7 "))

    def done(self, *extra):
        return run("plans-index.py", "status", self.index, "--num", "7", "--status", "✅ Done (2026-11-30)",
                   *extra, env=self.env)

    def run_owner_7(self):
        p = run("verify-run.py", "run", "--table", self.table, "--log", self.log, "--owner", "7", env=self.env)
        self.assertIn("run_id: ", p.stdout, p.stderr)
        rid = p.stdout.split("run_id: ")[1].split()[0]
        run("verify-run.py", "finalize", "--log", self.log, "--run-id", rid, "--judge", "none not configured",
            env=self.env)

    def test_bare_owner_parses_and_ledger_records_unit(self):
        self.set_table([row("ok", "true", owner="7")])
        self.assertEqual([r["owner"] for r in load("verify_lib.py").parse_table(self.table)["rows"]], ["7"])
        self.ledger()
        with open(os.path.join(self.scope, "closeout-prep.md")) as fh:
            self.assertRegex(fh.read(), r"- base: 7 svc [0-9a-f]{7,40}")

    def test_done_is_gated_and_passes_once_verified(self):
        self.set_table([row("bad", "exit 1", owner="7")])
        self.ledger()
        self.run_owner_7()
        before = self.row7()
        p = self.done("--blocking")
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn("refusing Done for 7", p.stderr)
        self.assertEqual(self.row7(), before)
        self.set_table([row("ok", "true", owner="7")])
        self.run_owner_7()
        p = self.done("--blocking")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("✅ Done (2026-11-30)", self.row7())

    def test_scope_row_with_phase_rows_stays_ungated(self):
        self.set_table([row("bad", "exit 1", owner="7.1")])
        p = self.done("--blocking")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main()
