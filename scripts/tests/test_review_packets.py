"""Packets from review (scope 10 §4.2, plan 10.2 Task 2.5): one fixture per case.

Approach: reuse test_review.TestReview's throwaway-repo fixture (borrowed method by method, so
none of its tests re-run here), drive review.py record / reframe-record, and read the packet
JSON back from the repo's outbox; each must validate against schemas/packet.schema.json. The
negative cases assert NO packet; the harness-error case asserts the review still succeeds.
"""
import glob
import json
import os
import unittest

from _helpers import load
import test_review as tr


schema_check = load("schema_check.py")
vl = load("verify_lib.py")
packet_emit = load("packet_emit.py")


class TestReviewPackets(unittest.TestCase):
    # borrowed fixture helpers
    setUp, tearDown, mkrepo, rng, answer, record, records, judged = (
        tr.TestReview.setUp, tr.TestReview.tearDown, tr.TestReview.mkrepo, tr.TestReview.rng, tr.TestReview.answer,
        tr.TestReview.record, tr.TestReview.records, tr.TestReview.judged)
    REFRAME = tr.TestReview.REFRAME

    def run_env(self):
        env = dict(self.env, CLAUDE_CODE_SESSION_ID="t-sess")
        env.pop("DECISION_QUEUE_URL", None)
        env.pop("HERDR_AGENT_NAME", None)
        self.env = env

    def packets(self, repo=None):
        out = []
        for f in sorted(glob.glob(os.path.join(repo or self.repo, ".decision-queue", "outbox", "pk-*.json"))):
            if f.endswith(".state.json"):
                continue
            with open(f) as fh:
                out.append(json.load(fh))
        return out

    def prepare(self, rid):
        return tr.run(tr.REVIEW, "reframe-prepare", "--scope", self.scope, "--unit", "9.1", "--review", rid,
                      "--objective", "every fix lands reviewed", "--out-dir", os.path.join(self.tmp.name, "rf"),
                      env=self.env)

    def assertValid(self, doc):
        self.assertEqual(schema_check.validate(doc), [])
        self.assertEqual(doc["door"], "one-way")
        self.assertEqual(doc["type"], "generic")
        self.assertIn("Lineage:", doc["payload"]["body"])
        self.assertEqual(sum(o["recommended"] for o in doc["options"]), 1)

    def test_case1_an_accepted_reframe_that_overturns_a_decision(self):
        self.run_env()
        self.assertEqual(self.record(reframe=self.REFRAME).returncode, 0)
        self.assertEqual(self.packets(), [])
        p = self.judged("9.1-r1", overturns="D7: one writer for the log")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertRegex(p.stdout, r"PACKET pk-rv-9-1-9-1-r1-overturn")
        self.assertRegex(p.stdout, r"reply:.*\[.*pk-rv-9-1-9-1-r1-overturn\]")  # 13.6-cards-r2-04: the card itself
        (doc,) = self.packets()
        self.assertValid(doc)
        self.assertIn("D7: one writer", doc["payload"]["body"])
        self.assertIn("9.1-r1-", doc["payload"]["body"])     # names the finding ids it would replace
        self.judged("9.1-r1", overturns="D7: one writer for the log")   # again: idempotent on id
        self.assertEqual(len(self.packets()), 1)

    def assertHeld(self, p):
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("do not build until answered", p.stdout)
        self.assertNotIn("build it, then record", p.stdout)
        self.assertNotIn("dispose --reframed", p.stdout)

    def test_case1_the_hold_prints_even_when_the_packet_cannot_be_written(self):
        # review 10.2-r3-01: the call is decided before any output; an emission failure
        # loses the packet, never the hold — stdout must not say "build it"
        self.run_env()
        self.record(reframe=self.REFRAME)
        with open(os.path.join(self.repo, ".decision-queue"), "w") as fh:
            fh.write("in the way\n")
        p = self.judged("9.1-r1", overturns="D7: one writer for the log")
        self.assertHeld(p)
        self.assertIn("D7: one writer", p.stdout)
        self.assertIn("packet not written", p.stderr)
        self.assertNotIn("PACKET pk-", p.stdout)

    def test_with_the_user_in_the_session_the_hold_prints_and_no_card_is_written(self):  # 13.6-cards-r2-05
        self.run_env()
        self.record(reframe=self.REFRAME)
        ans = os.path.join(self.tmp.name, "judge.json")
        with open(ans, "w") as fh:
            json.dump({"verdict": "accept", "meets_objective": True, "simplifies": True, "deletes": "the scanner",
                       "reason": "one table", "overturns": "D7", "reopened_decisions": []}, fh)
        p = tr.run(tr.REVIEW, "reframe-record", "--scope", self.scope, "--unit", "9.1", "--review", "9.1-r1",
                   "--judge", "codex gpt-test", "--input", ans, "--inline", env=self.env)
        self.assertHeld(p)
        self.assertEqual(self.packets(), [])

    def test_case1_an_accepted_reframe_that_overturns_nothing_is_no_packet(self):
        self.run_env()
        self.record(reframe=self.REFRAME)
        self.assertEqual(self.judged("9.1-r1").returncode, 0)
        self.assertEqual(self.packets(), [])

    def test_a_loop_limit_alone_is_no_packet(self):  # scope 13.6
        self.run_env()
        for _ in range(3):
            p = self.record()
            self.assertEqual((p.returncode, self.packets()), (0, []), p.stdout + p.stderr)
        self.assertIn("round 3 of 3: STOP", p.stdout)
        self.assertNotIn("PACKET", p.stdout)

    def test_a_packet_lands_in_the_reviewed_worktree_not_the_primary_checkout(self):
        # review 10.2-r3-02: a herdr lane reviews a linked worktree outside ~/Projects; its packet
        # belongs in that tree's outbox, on the lane's branch and head, never the primary checkout's
        self.run_env()
        wt = os.path.join(self.tmp.name, "lane")
        tr.git(self.repo, "worktree", "add", "-q", "-b", "lane", wt)
        with open(os.path.join(wt, "a.sh"), "a") as fh:
            fh.write("curl y || true\n")
        tr.git(wt, "commit", "-q", "-am", "lane work")
        self.assertEqual(self.record(repo=wt, reframe=self.REFRAME).returncode, 0)
        p = self.judged("9.1-r1", overturns="D7")
        self.assertRegex(p.stdout, r"PACKET pk-rv-9-1-9-1-r1-overturn")
        self.assertEqual(self.packets(), [])
        (doc,) = self.packets(wt)
        self.assertValid(doc)
        self.assertEqual((doc["branch"], doc["head_sha"]), ("lane", tr.git(wt, "rev-parse", "HEAD")))
        self.assertIn(f"Reviewed range: {self.rng(wt)}", doc["payload"]["body"])

    def test_a_rejected_reframe_proposed_again_stays_rejected(self):  # 13.6-cards-r1-05
        self.run_env()
        self.record(reframe=self.REFRAME)
        self.judged("9.1-r1", "reject", reason="it moves the scanner")
        p = self.record(reframe=dict(self.REFRAME, proposal="Replace the per-line scanner with one allowlist table."))
        self.assertEqual(self.packets(), [])
        self.assertIn("that rejection stands", p.stdout)
        self.assertNotIn("user's call", p.stdout)
        self.assertNotIn("judge it before fixing", p.stdout)
        q = self.prepare("9.1-r2")  # review 10.2-r3-03: never judged a second time
        self.assertEqual(q.returncode, 1, q.stdout + q.stderr)
        self.assertIn("9.1-r1: it moves the scanner", q.stderr)

    def test_a_different_reframe_goes_to_the_judge(self):
        self.run_env()
        self.record(reframe=self.REFRAME)
        self.judged("9.1-r1", "reject", reason="it moves the scanner")
        p = self.record(reframe=dict(self.REFRAME, proposal="drop the retry loop and fail fast on the first error"))
        self.assertEqual(self.packets(), [])
        self.assertIn("judge it before fixing", p.stdout)
        self.assertEqual(self.prepare("9.1-r2").returncode, 0)

    def test_r4_01_an_accept_recorded_on_a_repeat_is_not_taken(self):
        # review 10.2-r4-01: reframe-prepare refuses a repeat, but reframe-record could still accept
        # it, print "build it" and back `dispose --by judge` — the rejection must survive any later verdict
        self.run_env()
        self.record(reframe=self.REFRAME)
        self.judged("9.1-r1", "reject", reason="it moves the scanner")
        self.record(reframe=dict(self.REFRAME, proposal="Replace the per-line scanner with one allowlist table."))
        p = self.judged("9.1-r2")   # the judge run anyway, accepting
        self.assertIn("rejected: repeats one this lineage rejected", p.stdout)
        self.assertNotIn("build it", p.stdout)
        self.assertEqual(self.packets(), [])
        self.assertIn("9.1-r1: it moves the scanner", p.stdout)
        rv = load("review/scripts/review.py")
        recs = vl.read_jsonl(self.log)
        why = vl.judge_took(recs, "9.1-r2-01", rv.rounds(recs, "9.1")[1])
        self.assertIn("repeats one this lineage rejected", why)
        d = tr.run(tr.REVIEW, "dispose", "--scope", self.scope, "--unit", "9.1", "--finding", "9.1-r2-01",
                   "--reframed", "one table", "--commit", "HEAD", "--by", "judge", env=self.env)
        self.assertEqual(d.returncode, 1, d.stdout + d.stderr)
        self.assertIn("repeats one this lineage rejected", d.stderr)

    def test_an_emission_failure_never_stops_the_review(self):
        # the outbox cannot be created (`.decision-queue` is a file): packet.py fails, the review
        # still succeeds, warns, and the inline question stands
        self.run_env()
        with open(os.path.join(self.repo, ".decision-queue"), "w") as fh:
            fh.write("in the way\n")
        self.record(reframe=self.REFRAME)
        p = self.judged("9.1-r1", overturns="D7: one writer for the log")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("packet not written", p.stderr)
        self.assertNotIn("Traceback (most recent call last):\n", p.stderr)
        self.assertNotIn("PACKET pk-", p.stdout)
        self.assertIsNone(packet_emit.emit(os.path.join(self.tmp.name, "nowhere"), "9.1", "t", ["a"], "b"))


class TestReframeCall(unittest.TestCase):
    """verify_lib.reframe_call, the one owner of "is this reframe the user's call?" (review 10.2-r4),
    table-driven over in-memory logs: each row is (name, extra records after r1's reframe and r2's
    repeat proposal, review asked about, call, kind, a fragment of why)."""
    LIN = {"9.1-r1": ("9.1-r1", 1), "9.1-r2": ("9.1-r1", 2), "9.1-r9": ("9.1-r9", 1)}
    BASE = [{"record": "finding", "review_id": "9.1-r1", "finding_id": "9.1-r1-01", "file": "migrations/001.sql"},
            {"record": "finding", "review_id": "9.1-r9", "finding_id": "9.1-r9-01", "file": "/abs/out/x.sql"},
            {"record": "reframe", "review_id": "9.1-r1", "proposal": "one allowlist table", "removes": ["9.1-r1-01"]},
            {"record": "reframe", "review_id": "9.1-r2", "proposal": "One allowlist table!", "removes": ["9.1-r1-01"]},
            {"record": "reframe", "review_id": "9.1-r9", "proposal": "x", "removes": ["9.1-r9-01"]}]

    @staticmethod
    def v(rid, verdict="accepted", **kw):
        return dict({"record": "reframe-verdict", "review_id": rid, "verdict": verdict, "overturns": None,
                     "reason": f"{verdict} reason"}, **kw)

    def test_table(self):
        rows = [
            ("no verdict yet", [], "9.1-r1", "unjudged", "unjudged", "no judge verdict"),
            ("no reframe", [], "9.1-r5", "user", "unknown", "no reframe record"),
            ("accepted", [self.v("9.1-r1")], "9.1-r1",
             "judge", "accepted", "accepted reason"),
            ("held for the user before scope 13", [self.v("9.1-r1", user_call="touches m")], "9.1-r1",
             "user", "door", "touches m"),
            ("and a later accept without the hold leaves it his", [self.v("9.1-r1", user_call="touches m"), self.v("9.1-r1")],
             "9.1-r1", "user", "door", "touches m"),
            ("overturns", [self.v("9.1-r1", overturns="D7")], "9.1-r1",
             "user", "overturn", "D7"),
            # 13.6-cards-r2-02
            ("and a later accept that leaves the decision out", [self.v("9.1-r1", overturns="D7"), self.v("9.1-r1")],
             "9.1-r1", "user", "overturn", "D7"),
            ("rejected", [self.v("9.1-r1", "rejected")], "9.1-r1", "rejected", "rejected", "rejected"),
            ("not judged", [self.v("9.1-r1", "not-judged")], "9.1-r1", "rejected", "not-judged", ""),
            ("unknown verdict value", [self.v("9.1-r1", "maybe")], "9.1-r1", "user", "unknown", "maybe"),
            # 10.2-r4-03: the latest verdict decides, both ways
            ("accept superseded by reject", [self.v("9.1-r1"), self.v("9.1-r1", "rejected")],
             "9.1-r1", "rejected", "rejected", ""),
            ("reject superseded by accept", [self.v("9.1-r9", "rejected"), self.v("9.1-r9")],
             "9.1-r9", "judge", "accepted", ""),
            # 10.2-r4-01: a repeat of a rejection stays rejected, whatever its own verdict says
            ("repeat, unjudged", [self.v("9.1-r1", "rejected")], "9.1-r2", "rejected", "repeat",
             "9.1-r1: rejected reason"),
            ("repeat, accepted", [self.v("9.1-r1", "rejected"), self.v("9.1-r2")],
             "9.1-r2", "rejected", "repeat", "repeats one this lineage rejected"),
            ("rejection superseded is no repeat", [self.v("9.1-r1", "rejected"), self.v("9.1-r1")],
             "9.1-r2", "unjudged", "unjudged", ""),
            # 10.2-r5-01: only an EARLIER rejection is a repeat; a later similar one leaves r1's accept alone
            ("later similar rejection leaves an earlier accept", [self.v("9.1-r1"),
             self.v("9.1-r2", "rejected")], "9.1-r1", "judge", "accepted", "accepted reason"),
            ("another lineage's rejection is no repeat", [self.v("9.1-r9", "rejected")], "9.1-r2",
             "unjudged", "unjudged", ""),
        ]
        for name, extra, rid, call, kind, why in rows:
            with self.subTest(name):
                got = vl.reframe_call(self.BASE + extra, rid, self.LIN)
                self.assertEqual(got[:2], (call, kind), got)
                self.assertIn(why, got[2])
                self.assertIn(got[0], vl.REFRAME_CALLS)

    def test_any_failure_is_the_users_call(self):
        orig = vl.repeated_reframe
        self.addCleanup(setattr, vl, "repeated_reframe", orig)

        def boom(*_):
            raise RuntimeError("log unreadable")
        vl.repeated_reframe = boom
        self.assertEqual(vl.reframe_call(self.BASE, "9.1-r2", self.LIN),
                         ("user", "unknown", "could not decide (log unreadable): treated as the user's call"))
        vl.repeated_reframe = orig
        self.assertEqual(vl.reframe_call(None, "9.1-r1", self.LIN)[:2], ("user", "unknown"))


if __name__ == "__main__":
    unittest.main()
