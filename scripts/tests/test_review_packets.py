"""What review.py asks (scope 10 §4.2, plan 10.2 Task 2.5; scope 13.2: it prints the question, the agent raises the card).

Approach: reuse test_review.TestReview's throwaway-repo fixture (borrowed method by method, so
none of its tests re-run here) and drive review.py record / reframe-record. Every case asserts that
nothing is left in an outbox, the old one or card.py's.
"""
import glob
import json
import os
import unittest

from _helpers import load
import test_review as tr


vl = load("verify_lib.py")


class TestReviewPackets(unittest.TestCase):
    # borrowed fixture helpers
    setUp, tearDown, mkrepo, rng, answer, record, records, judged = (
        tr.TestReview.setUp, tr.TestReview.tearDown, tr.TestReview.mkrepo, tr.TestReview.rng, tr.TestReview.answer,
        tr.TestReview.record, tr.TestReview.records, tr.TestReview.judged)
    REFRAME = tr.TestReview.REFRAME

    def run_env(self):
        env = dict(self.env, CLAUDE_CODE_SESSION_ID="t-sess")
        env.update(DECISION_QUEUE_URL="http://127.0.0.1:9", HOME=os.path.join(self.tmp.name, "home"))
        self.env = env

    def raised(self):
        return [p for box in (os.path.join(self.repo, ".decision-queue"), os.path.join(self.env["HOME"], ".local/state/decision-queue"))
                for p in glob.glob(box + "/**/*.json", recursive=True)]

    def prepare(self, rid):
        return tr.run(tr.REVIEW, "reframe-prepare", "--scope", self.scope, "--unit", "9.1", "--review", rid,
                      "--objective", "every fix lands reviewed", "--out-dir", os.path.join(self.tmp.name, "rf"),
                      env=self.env)

    def test_an_accepted_reframe_that_overturns_a_decision_is_the_users_call(self):
        # 10.2-r3-01: the call is decided before any output: stdout must not say "build it"
        self.run_env()
        self.assertEqual(self.record(reframe=self.REFRAME).returncode, 0)
        p = self.judged("9.1-r1", overturns="D7: one writer for the log")
        self.assertHeld(p)
        self.assertIn("D7: one writer", p.stdout)
        self.assertIn("/plan §6.9", p.stdout)
        self.assertNotIn("PACKET", p.stdout)
        self.assertEqual((self.raised(), p.stderr), ([], ""))

    def assertHeld(self, p):
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("do not build until answered", p.stdout)
        self.assertNotIn("build it, then record", p.stdout)
        self.assertNotIn("dispose --reframed", p.stdout)

    def test_case1_an_accepted_reframe_that_overturns_nothing_asks_nothing(self):
        self.run_env()
        self.record(reframe=self.REFRAME)
        self.assertEqual(self.judged("9.1-r1").returncode, 0)
        self.assertEqual(self.raised(), [])

    def test_a_loop_limit_alone_asks_nothing(self):  # scope 13.6
        self.run_env()
        for _ in range(3):
            p = self.record()
            self.assertEqual((p.returncode, self.raised()), (0, []), p.stdout + p.stderr)
        self.assertIn("round 3 of 3: STOP", p.stdout)
        self.assertNotIn("PACKET", p.stdout)

    def test_a_rejected_reframe_proposed_again_stays_rejected(self):  # 13.6-cards-r1-05
        self.run_env()
        self.record(reframe=self.REFRAME)
        self.judged("9.1-r1", "reject", reason="it moves the scanner")
        p = self.record(reframe=dict(self.REFRAME, proposal="Replace the per-line scanner with one allowlist table."))
        self.assertEqual(self.raised(), [])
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
        self.assertEqual(self.raised(), [])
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
        self.assertEqual(self.raised(), [])
        self.assertIn("9.1-r1: it moves the scanner", p.stdout)
        rv = load("review/scripts/review.py")
        recs = vl.read_jsonl(self.log)
        why = vl.judge_took(recs, "9.1-r2-01", rv.rounds(recs, "9.1")[1])
        self.assertIn("repeats one this lineage rejected", why)
        d = tr.run(tr.REVIEW, "dispose", "--scope", self.scope, "--unit", "9.1", "--finding", "9.1-r2-01",
                   "--reframed", "one table", "--commit", "HEAD", "--by", "judge", env=self.env)
        self.assertEqual(d.returncode, 1, d.stdout + d.stderr)
        self.assertIn("repeats one this lineage rejected", d.stderr)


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
