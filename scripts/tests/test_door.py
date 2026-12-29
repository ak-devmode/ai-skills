"""When Alex gets a card (scope 13.6, finish rows p2-door-table and p2-staging-free).

Approach: driver-merge.py on test_driver_merge.py's throwaway repos, one commit per kind of change, reading back what it merged
and what landed in the outbox; packet.py's own answer to the same change; and the skill texts, because the rule that no agent
starts a promotion lives only there.
"""
import glob
import os
import re
import unittest

from test_driver_merge import DriverMergeTest
from test_packet import PacketBase, load, put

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

    def test_an_open_choice_and_an_act_outside_the_code_raise_one(self):
        for title in ("Which of the two layouts?", "Send the message to all patients?"):
            with self.subTest(title):
                p = self.pk("new", "--door", "one-way", "--title", title, "--unit", "9.1", "--context", "The scope is silent.",
                            "--option", "Yes::it goes out", "--option", "No::nothing changes", "--recommended", "2")
                self.assertEqual(p.returncode, 0, p.stderr)
                pid = p.stdout.split("PACKET ")[1].split()[0]
                self.assertEqual(load(os.path.join(self.outbox(), f"{pid}.json"))["door"], "one-way")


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
del DriverMergeTest, PacketBase

if __name__ == "__main__":
    unittest.main()
