"""/plan asks about closeout only when the scope ends (scope 13.0, Task 0.2).

Approach: the rule is prose, so hold the prose: §11.6 names the scope's end as the only time to
ask, and no longer asks, or records a deferral, at a phase end.
"""
import os
import re
import unittest

from _helpers import REPO


class CloseoutQuestion(unittest.TestCase):
    def test_a_phase_end_asks_nothing_about_closeout(self):
        with open(os.path.join(REPO, "plan/SKILL.md"), encoding="utf-8") as fh:
            text = re.sub(r"[\s*]+", " ", fh.read())
        sec = text[text.index("### 11.6 "):text.index("### 11.7 ")]
        self.assertIn("Ask about closeout only when the scope ends", sec)
        self.assertNotIn("or the Gate stops it (§11.8.4)", sec)
        self.assertNotIn("record the deferral durably as below, and go on", sec)

    def test_the_clear_check_wants_closeout_only_then(self):  # 13.0-r1-12
        with open(os.path.join(REPO, "ready-to-clear/SKILL.md"), encoding="utf-8") as fh:
            text = re.sub(r"[\s*]+", " ", fh.read())
        self.assertIn("Only when the claim is that the scope, or a standalone plan, is complete", text)


if __name__ == "__main__":
    unittest.main()
