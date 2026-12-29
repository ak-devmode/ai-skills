"""When Alex gets a card (scope 13.6, finish rows p2-door-table and p2-staging-free).

Approach: driver-merge.py on test_driver_merge.py's throwaway repos, one commit per kind of change, reading back what it merged
and what landed in the outbox; packet.py's own answer to the same change; review.py's outcomes; and the skill texts, because the rule that no agent
starts a promotion lives only there.
"""
import glob
import os
import re
import unittest

from test_driver_merge import DriverMergeTest
from test_packet import PacketBase, load, put
from test_review_packets import TestReviewPackets

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Task 6.2's table. What was a floor path or a CI definition before scope 13 is an ordinary change now.
CHANGES = [
    ("a new screen", "web/src/pages/Queue.tsx"),
    ("a new column", "db/migrations/002_add_column.sql"),
    ("rewritten rows", "migration/003_backfill.up.sql"),
    ("a changed contract", "proto/visit.proto"),
    ("a changed CI job", ".github/workflows/ci.yml"),
    ("the old floor list", ".one-way-doors"),
]


class KindsOfChange(PacketBase):
    def test_no_kind_of_change_turns_a_card_into_a_one_way_one(self):
        for name, path in CHANGES:
            with self.subTest(name):
                os.makedirs(os.path.dirname(os.path.join(self.repo, path)) or self.repo, exist_ok=True)
                put(os.path.join(self.repo, path), "x")
                self.g("add", "-A")
                self.g("commit", "-q", "-m", name)
                pid, _ = self.new("--range", "HEAD~1..HEAD")
                self.assertEqual(load(os.path.join(self.outbox(), f"{pid}.json"))["door"], "two-way")


class WhoAsks(unittest.TestCase):
    """The shipped steps that could ask, by what they leave in the outbox: an open choice does, a limit or a refusal does not."""
    setUp, tearDown, mkrepo, rng, answer, record, records, judged, run_env, packets = (
        getattr(TestReviewPackets, n) for n in ("setUp", "tearDown", "mkrepo", "rng", "answer", "record", "records", "judged",
                                                "run_env", "packets"))
    REFRAME = TestReviewPackets.REFRAME

    def test_only_a_decision_the_judge_may_not_take_raises_one(self):
        self.run_env()
        for _ in range(3):  # the loop limit, and a rejected idea proposed again
            self.assertEqual(self.record(reframe=self.REFRAME, verdict="DO NOT SHIP").returncode, 0)
            self.judged("9.1-r1", "reject", reason="no")
        self.assertEqual(self.packets(), [])
        self.record(reframe=dict(self.REFRAME, proposal="drop the retry loop and fail fast on the first error"))
        self.judged("9.1-r4", overturns="D7: one writer for the log")
        self.assertEqual([p["door"] for p in self.packets()], ["one-way"])


class NothingBeforeStaging(DriverMergeTest):
    def test_no_change_holds_a_merge_to_development(self):
        for name, path in CHANGES:
            with self.subTest(name):
                rc, out, _, packets, _ = self.run_case("merge", {"path": path})
                self.assertEqual((rc, packets), (0, []), out)
                self.assertIn("MERGED ", out)

    def test_no_skill_lets_an_agent_start_a_promotion(self):
        with open(os.path.join(ROOT, "promote", "SKILL.md")) as fh:
            rule = " ".join(fh.read().split("## 2.")[0].split())
        for part in ("No agent starts `/promote` by itself, to staging either", "Alex's own words that name the target",
                     '"Should I run /promote to staging?" and waits'):
            self.assertIn(part, rule)
        # every other skill: a command that starts one stands beside "ask Alex"
        starts = re.compile(r"/promote <scope>|/promote[^.\n]*--to (?:staging|main)|(?:run|invoke|start)s? `?/promote", re.I)
        found = 0
        for path in sorted(glob.glob(os.path.join(ROOT, "*", "SKILL.md"))):
            if os.path.basename(os.path.dirname(path)) == "promote":
                continue
            with open(path) as fh:
                for block in re.split(r"\n(?=\s*(?:- |\n|\d+\. ))", fh.read()):
                    if starts.search(block):
                        found += 1
                        self.assertRegex(" ".join(block.split()), r"(?i)ask(s)? Alex", path)
        self.assertTrue(found, "the pattern matches nothing: it no longer guards")


# the borrowed fixture's own tests run in test_driver_merge.py
for _name in [n for n in dir(DriverMergeTest) if n.startswith("test")]:
    setattr(NothingBeforeStaging, _name, None)
del DriverMergeTest, PacketBase, TestReviewPackets

if __name__ == "__main__":
    unittest.main()
