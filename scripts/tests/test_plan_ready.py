"""plan-ready.py: an author's pushed Draft runs; anyone else's, or an unpushed one, does not."""
import os
import subprocess
import sys
import tempfile
import unittest

from _helpers import SCRIPTS


class PlanReady(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.repo = os.path.join(self.t.name, "r")
        origin = os.path.join(self.t.name, "o.git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", origin], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", self.repo], check=True)
        for a in (["config", "user.name", "Alex"], ["config", "user.email", "a@example.com"],
                  ["remote", "add", "origin", origin]):
            self.git(*a)
        self.plan = os.path.join(self.repo, "1.1-x-PLAN.md")

    def git(self, *a):
        subprocess.run(["git", "-C", self.repo, *a], check=True, capture_output=True)

    def write(self, author="Alex", status="Draft", push=True):
        with open(self.plan, "w") as f:
            f.write(f"# Plan\n\n**Created by:** {author}\n**Status:** {status}\n**Plan #:** 1.1\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "x")
        if push:
            self.git("push", "-q", "origin", "main")

    def run_it(self, *a):
        r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "plan-ready.py"), self.plan, *a],
                           capture_output=True, text=True)
        with open(self.plan) as f:
            return r.returncode, r.stdout, f.read()

    def test_draft(self):
        cases = [("Alex", True, 0), ("alex", True, 0), ("Alex Knecht", True, 0),
                 ("Alex (drafted by Claude)", True, 0), ("Alexander", True, 1),
                 ("hamzah", True, 1), ("Alex", False, 1)]
        for author, push, want in cases:
            with self.subTest(author=author, push=push):
                self.write(author=author + ("" if push else " "), push=push)
                code, out, text = self.run_it()
                self.assertEqual(code, want, out)
                self.assertEqual("**Status:** Ready to execute\n**Plan #:** 1.1" in text, want == 0)

    def test_uncommitted_edit_is_not_pushed(self):
        self.write()
        with open(self.plan, "a") as f:
            f.write("later edit\n")
        self.assertEqual(self.run_it()[0], 1)

    def test_check_writes_nothing(self):
        self.write()
        code, _, text = self.run_it("--check")
        self.assertEqual(code, 0)
        self.assertIn("**Status:** Draft", text)

    def test_other_statuses_run_whoever_wrote_them(self):
        self.write(author="hamzah", status="Ready to execute", push=False)
        self.assertEqual(self.run_it()[0], 0)


if __name__ == "__main__":
    unittest.main()
