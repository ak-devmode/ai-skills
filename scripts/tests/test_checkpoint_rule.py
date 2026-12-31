"""Which checkpoint ends a phase (finding 10.5-r5-01): every guide states the same rule.

Approach: the rule lives in prose — no script parses a plan's checkpoints — so the test holds
the prose. /plan §6.5 says which checkpoint ends a phase (position decides) and §6.8 what happens
then; a phase-ending checkpoint's Gate always applies, also in a one-file plan with several `## Phase` headings, where the old
text called every checkpoint but the last a save point and ignored its Gate. The other guides
must point there and never restate the old rule.
"""
import os
import re
import unittest

from _helpers import REPO

GUIDES = ("plan/SKILL.md", "plan/AGENTS.md", "scope/SKILL.md", "scope/templates/plan-stub.md.template",
          "markdown-style/SKILL.md", "ready-to-clear/SKILL.md", "README.md", "ARCHITECTURE.md")


def flat(rel):
    with open(os.path.join(REPO, rel), encoding="utf-8") as fh:
        return re.sub(r"[\s*]+", " ", fh.read())


class CheckpointRule(unittest.TestCase):
    def section(self):
        text = flat("plan/SKILL.md")
        return text[text.index(" 6.5 "):text.index(" 6.6 If a task fails")]

    def ending(self):
        text = flat("plan/SKILL.md")
        return text[text.index(" 6.8 "):text.index(" 6.9 When Alex gets a card")]

    def test_no_guide_says_a_gate_is_ignored(self):
        for rel in GUIDES:
            self.assertNotRegex(flat(rel), r"(?i)gate on it is ignored", rel)

    def test_a_checkpoint_before_a_phase_heading_or_at_the_end_ends_a_phase(self):
        sec = self.section()
        self.assertIn("next heading after it is a `## Phase` heading, or nothing follows it", sec)
        self.assertIn("its Gate included", sec)

    def test_the_unit_closes_once_at_the_last_checkpoint(self):
        sec = self.ending()
        self.assertIn("At the file's last checkpoint , in a child or a standalone plan: steps 1–8", sec)
        self.assertIn("At an earlier phase end in the file : steps 4, 5, 7 and 8", sec)

    def test_every_phase_end_saves_a_report(self):  # 13.0-r1-11
        sec = self.ending()
        self.assertIn('phase-report.py --scope <scope folder> --unit {N}.{P} --plan "$PLAN_FILE"`', sec)
        self.assertIn("At an earlier phase end add `--phase <n>`", sec)

    def test_the_gate_is_settled_before_done(self):  # 13.0-r1-09: Done stops the clock
        sec = self.ending()
        marks = [sec.find(x) for x in ("1. Review", "2. Verify", "3. Merge your own PR", "4. Phase report",
                                       "5. The Gate —", "6. Mark Done only through",
                                       "7. Parent scope and Resume Contexts", "8. Next phase")]
        self.assertNotIn(-1, marks)
        self.assertEqual(marks, sorted(marks))

    def test_a_settled_deploy_gate_is_verified_again_without_a_new_commit(self):  # 13.0-r3-01
        sec = self.ending()
        self.assertNotIn("steps 1–4 are not repeated unless commits were added", sec)
        self.assertIn("a deploy row covers Gate D, or a row failed for want of what the Gate asked for: again from step 2, "
                      "also with no new commit", sec)

    def test_a_waiting_gate_has_one_way_on(self):  # 13.0-r4-01, r4-02, r4-03, r4-05, r4-06
        sec = self.ending()
        self.assertIn("When the go comes (the user did it, said yes, or the deploy is out)", sec)
        self.assertIn("Commits were added , other than bookkeeping (plan files, the evidence home): again", sec)
        self.assertIn("E, and D without a deploy row, are asked again only if such commits were added", sec)
        self.assertIn('resume at §6.8 step 5, "When the go comes"', flat("plan/SKILL.md"))
        guide = flat("plan/AGENTS.md")
        self.assertLess(guide.index("mark the plan done with"), guide.index("Extract deferred TODOs"))

    def test_nothing_marks_the_parent_done_while_the_gate_waits(self):  # 13.0-r3-02
        text, sec = flat("plan/SKILL.md"), self.ending()
        self.assertIn("not the plan, not its row in the parent scope", sec)
        self.assertIn("At the last checkpoint, never before step 6:", sec)
        self.assertEqual(text.count("| {date} | /plan | Done |"), 1)  # the parent's writes, listed once
        self.assertIn("| {date} | /plan | Done |", sec)

    def test_no_guide_stops_at_every_checkpoint(self):  # 13.0-r1-10
        for rel in GUIDES:
            with self.subTest(rel):
                self.assertNotRegex(flat(rel), r"(?i)stop(s|ping)? at (a HUMAN task or CHECKPOINT|human checkpoints)"
                                    r"|when all tasks in the current phase are complete|until a checkpoint, human")

    def test_a_save_point_carries_no_gate_in_the_format_guide(self):
        md = flat("markdown-style/SKILL.md")
        sec = md[md.index("8.7.1 "):md.index("### 8.8 ") if "### 8.8 " in md else md.index("8.8.1 ")]
        self.assertIn("carries no Gate", sec)
        self.assertNotIn("any natural human-review point", sec)

    def test_scope_does_not_claim_to_insert_save_points(self):
        for rel in ("plan/SKILL.md", "scope/SKILL.md"):
            self.assertNotRegex(flat(rel), r"§5\.9 inserts them|gets intra-phase resume checkpoints inside", rel)


if __name__ == "__main__":
    unittest.main()
