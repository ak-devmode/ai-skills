"""Tests for landed_lib.kept_edits — the strict preservation helper /ship uses (scope 11 D53/D54).

Approach: real git repos in a temp dir. One change (a..b) is judged against trees that hold all,
none, or part of its edits; every edit counts, so a partial tree reports both kept and lost.
"""
import os
import subprocess
import tempfile
import unittest

from _helpers import load

ll = load("landed_lib.py")


def git(path, *args):
    return subprocess.run(["git", "-C", path, *args], capture_output=True, text=True, check=True).stdout.strip()


class KeptEdits(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.r = self.tmp.name
        git(self.r, "init", "-q", "-b", "main")
        git(self.r, "config", "user.email", "t@t")
        git(self.r, "config", "user.name", "t")
        self.write("a.txt", "".join(f"base line {i}\n" for i in range(20)))
        self.base = self.commit("base")
        ll.reset()

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, text):
        with open(os.path.join(self.r, name), "w") as fh:
            fh.write(text)

    def commit(self, msg):
        git(self.r, "add", "-A")
        git(self.r, "commit", "-qm", msg)
        return git(self.r, "rev-parse", "HEAD")

    def change(self):
        """b = base + two added lines in different places; returns b."""
        git(self.r, "checkout", "-q", "-b", "feat", self.base)
        lines = [f"base line {i}\n" for i in range(20)]
        lines.insert(3, "feature alpha added\n")
        lines.insert(15, "feature beta added\n")
        self.write("a.txt", "".join(lines))
        return self.commit("feat")

    def test_shared_edits_names_punctuation_lines(self):
        git(self.r, "checkout", "-q", "-b", "p", self.base)
        self.write("a.txt", "".join(f"base line {i}\n" for i in range(20)) + "}\n\t});\n\nx}\n→\n9,\n")
        self.write("empty.txt", "")
        a = self.commit("p")
        added = {("a.txt", "+", 21), ("a.txt", "+", 22), ("a.txt", "+", 23)}
        self.assertEqual(ll.shared_edits(self.r, self.base, a), added)
        self.assertEqual({k for k in ll.kept_edits(self.r, self.base, a, a)[0]} & added,
                         added - {("a.txt", "+", 23)})  # a blank line is no edit at all
        self.assertEqual(ll.shared_edits(self.r, a, self.base),
                         {("a.txt", "-", 20, t) for t in ("}", "\t});", "")})
        self.assertIsNone(ll.shared_edits(self.r, self.base, "0" * 40))

    def test_shared_edits_names_go_mod_requirements_and_no_other_directive(self):
        shared = ("require (", "\tx.org/a v0.60.0", "\tx.org/b v0.0.0-20261220000000-abcdef123456 // indirect",
                  "\tx.org/c v2.0.0+incompatible //indirect", ")", "require x.org/d v1.2.3",
                  "require x.org/e v1.2.3 // indirect")
        own = ("module x.org/m", "go 1.25", "toolchain go1.25.1", "exclude x.org/a v0.1.0", "exclude (",
               "\tx.org/a v0.2.0", "replace x.org/a => ../a", "replace (", "\tx.org/b v1.0.0 => x.org/b v1.0.1",
               "retract v1.0.0", "require x.org/f v1.0.0 // pinned: see ADR", "// x.org/g v1.0.0")
        order = own[:4] + shared + own[4:6] + (")",) + own[6:9] + (")",) + own[9:]
        for f in ("go.mod", "sdk/go.mod", "go.work", "notes.txt"):
            with self.subTest(f):
                git(self.r, "checkout", "-q", "-B", "p", self.base)
                os.makedirs(os.path.join(self.r, "sdk"), exist_ok=True)
                self.write(f, "keep\n")
                a = self.commit("a")
                self.write(f, "keep\n" + "".join(t + "\n" for t in order))
                b = self.commit("b")
                want = {t for t in order if t == ")" or (t in shared and f != "notes.txt")}
                self.assertEqual({order[k[2] - 2] for k in ll.shared_edits(self.r, a, b)}, want)
                self.assertEqual({k[3] for k in ll.shared_edits(self.r, b, a)}, want)  # the same lines removed

    def test_all_present_none_present_partial(self):
        b = self.change()
        git(self.r, "checkout", "-q", "main")
        absent = self.base
        git(self.r, "cherry-pick", b)
        full = git(self.r, "rev-parse", "HEAD")
        kept, lost = ll.kept_edits(self.r, self.base, b, full)
        self.assertEqual((len(kept), len(lost)), (2, 0))
        kept, lost = ll.kept_edits(self.r, self.base, b, absent)
        self.assertEqual((len(kept), len(lost)), (0, 2))
        text = open(os.path.join(self.r, "a.txt")).read().replace("feature beta added\n", "")
        self.write("a.txt", text)
        partial = self.commit("drop beta")
        kept, lost = ll.kept_edits(self.r, self.base, b, partial)
        self.assertEqual((len(kept), len(lost)), (1, 1))

    def test_judged_by_tree_not_ancestry(self):
        b = self.change()
        text = open(os.path.join(self.r, "a.txt")).read().replace("feature alpha added\n", "")
        self.write("a.txt", text)
        reverted = self.commit("revert alpha")  # b is an ancestor, yet alpha is gone
        kept, lost = ll.kept_edits(self.r, self.base, b, reverted)
        self.assertEqual((len(kept), len(lost)), (1, 1))

    def test_a_tree_sha_is_a_valid_x(self):
        b = self.change()
        tree = git(self.r, "rev-parse", f"{b}^{{tree}}")
        self.assertEqual(len(ll.kept_edits(self.r, self.base, b, tree)[1]), 0)

    def test_short_and_punctuation_lines_are_edits(self):
        # r1-07: D54 is every edit — `}` and `9,` count, not only lines with 3 word characters
        git(self.r, "checkout", "-q", "-b", "punct", self.base)
        self.write("a.txt", open(os.path.join(self.r, "a.txt")).read() + "}\n9,\n")
        b = self.commit("punct")
        kept, lost = ll.kept_edits(self.r, self.base, b, self.base)
        self.assertEqual((len(kept), len(lost)), (0, 2))
        self.assertEqual(len(ll.kept_edits(self.r, self.base, b, b)[1]), 0)

    def test_mode_only_change_is_an_edit(self):
        # r1-07: an exec-bit flip has no hunks but is an edit a heal can drop
        git(self.r, "checkout", "-q", "-b", "mode", self.base)
        git(self.r, "update-index", "--chmod=+x", "a.txt")
        b = git(self.r, "commit", "-qm", "chmod") or git(self.r, "rev-parse", "HEAD")
        b = git(self.r, "rev-parse", "HEAD")
        self.assertEqual(ll.kept_edits(self.r, self.base, b, self.base)[1], {("a.txt", "mode", "100755")})
        self.assertEqual(ll.kept_edits(self.r, self.base, b, b), ({("a.txt", "mode", "100755")}, set()))

    def test_deleting_an_empty_file_is_an_edit(self):
        # r2-09: an empty file's deletion has no hunk; a result that still holds it lost the edit
        git(self.r, "checkout", "-q", "-b", "empty", self.base)
        open(os.path.join(self.r, "py.typed"), "w").close()
        git(self.r, "add", "py.typed")
        git(self.r, "commit", "-qm", "marker")
        a = git(self.r, "rev-parse", "HEAD")
        git(self.r, "rm", "-q", "py.typed")
        git(self.r, "commit", "-qm", "drop marker")
        b = git(self.r, "rev-parse", "HEAD")
        self.assertEqual(ll.kept_edits(self.r, a, b, a)[1], {("py.typed", "mode", "")})
        self.assertEqual(ll.kept_edits(self.r, a, b, b), ({("py.typed", "mode", "")}, set()))

    def test_blank_only_change_is_empty_not_none(self):
        # r1-06: "nothing to prove" is ((), ()), distinct from a git failure (None)
        git(self.r, "checkout", "-q", "-b", "blank", self.base)
        self.write("a.txt", open(os.path.join(self.r, "a.txt")).read() + "\n\n")
        b = self.commit("blank")
        self.assertEqual(ll.kept_edits(self.r, self.base, b, self.base), (set(), set()))

    def test_edits_to_a_file_the_target_lacks_are_lost(self):
        # The file arrives with an earlier change the target does not hold yet; this change only
        # removes a line from it. The target holds none of it, so nothing may count as kept.
        self.write("b.txt", "keep one\ndrop me\nkeep two\n")
        a = self.commit("add b")
        self.write("b.txt", "keep one\nkeep two\n")
        b = self.commit("drop a line")
        kept, lost = ll.kept_edits(self.r, a, b, self.base)
        self.assertEqual((len(kept), len(lost)), (0, 1))

    def test_git_failure_is_none(self):
        self.assertIsNone(ll.kept_edits(self.r, self.base, "0" * 40, self.base))


if __name__ == "__main__":
    unittest.main()
