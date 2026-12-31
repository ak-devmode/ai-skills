"""scope-end.py: a scope must name its end (scope 13.3 Task 3.4).

Approach: write a scope.md in a throwaway folder and run the script the way /scope does. The
template itself is checked too: unfilled it is refused, and filled with each of the four ends it passes.
"""

import os
import tempfile
import unittest

from _helpers import REPO, run

TEMPLATE = os.path.join(REPO, "scope", "templates", "scope.md.template")
PLACEHOLDER = "{development | staging | production | merged and installed}"


class ScopeEnd(unittest.TestCase):
    def check(self, text):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "scope.md")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
            return run("scope-end.py", path)

    def template(self, end):
        with open(TEMPLATE, encoding="utf-8") as fh:
            text = fh.read()
        self.assertEqual(text.count(PLACEHOLDER), 1)
        return text.replace(PLACEHOLDER, end)

    def test_each_end_is_accepted_in_the_template(self):
        for end in ("development", "staging", "production", "merged and installed"):
            p = self.check(self.template(end))
            self.assertEqual((p.returncode, p.stdout), (0, f"END {end}\n"))

    def test_a_note_after_the_end_is_fine(self):
        p = self.check("# T\n**Target end:** Merged and installed — on both machines\n\n## Context\n")
        self.assertEqual((p.returncode, p.stdout), (0, "END merged and installed\n"))

    def test_a_new_scope_without_an_end_is_refused(self):
        for text in ("# T\n**Project:** x\n\n## Context\n",                    # no line
                     self.template(PLACEHOLDER),                                # not filled in
                     "# T\n**Target end:**\n\n## Context\n",                    # empty
                     "# T\n**Target end:** done when it works\n",               # no known end
                     "# T\n**Target end:** staging or production\n",            # not one end
                     "# T\n**Target end:** staging\n**Target end:** production\n",
                     "# T\n\n## Context\n**Target end:** staging\n"):           # not in the header
            p = self.check(text)
            self.assertEqual(p.returncode, 1, text[:80] + p.stdout)
            self.assertIn("REFUSED", p.stdout)
            self.assertIn("merged and installed", p.stdout)

    def test_no_file_is_a_usage_error_not_a_pass(self):
        self.assertEqual(run("scope-end.py", "/nonexistent/scope.md").returncode, 2)
        self.assertEqual(run("scope-end.py").returncode, 2)

    def test_scope_runs_it_before_the_number_is_registered(self):
        with open(os.path.join(REPO, "scope", "SKILL.md"), encoding="utf-8") as fh:
            text = fh.read()
        step = text[text.index("### 5.8 Register the scope"):]
        command = step[step.index("```bash"):step.index("```\n")]
        self.assertRegex(command, r'scope-end\.py "[^"]+" && \\\n.*plans-index\.py add')  # any nonzero exit stops it


if __name__ == "__main__":
    unittest.main()
