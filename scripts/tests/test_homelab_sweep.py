"""homelab-sweep.py and lane-teardown.py — what each may select. Both delete, so the selection rules
are the contract: age gate, owner gate, keep-list, exact scope prefix, plain-id refusal.
Approach: load the scripts as modules and point them at temp folders; no docker, no go, no /tmp.
"""
import os
import tempfile
import time
import unittest

from _helpers import load


class TestSweepTmpSelection(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sw = load("homelab-sweep.py")
        self.now = time.time()

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, name, age_days, inner=None):
        p = os.path.join(self.tmp.name, name)
        os.makedirs(p)
        f = os.path.join(p, inner or "x")
        open(f, "w").close()
        t = self.now - age_days * 86400
        os.utime(f, (t, t))
        os.utime(p, (t, t))
        return p

    def test_selection(self):
        cases = [
            # name, age days, selected when older than 2 days
            ("old-cache", 5, True),
            ("fresh-build", 0.1, False),
            ("tmux-1000", 30, False),        # live-session keep-list
            ("claude-1000", 30, False),
            ("ssh-agent123", 30, False),
            ("lane-briefs", 30, False),
        ]
        for name, age, _ in cases:
            self.make(name, age)
        got = {os.path.basename(p) for p in self.sw.tmp_candidates(self.tmp.name, os.getuid(), self.now - 2 * 86400)}
        for name, _, want in cases:
            with self.subTest(name=name):
                self.assertEqual(name in got, want)

    def test_a_fresh_file_inside_keeps_an_old_folder(self):
        p = self.make("mixed", 10)
        open(os.path.join(p, "new"), "w").close()  # touched now
        got = self.sw.tmp_candidates(self.tmp.name, os.getuid(), self.now - 2 * 86400)
        self.assertNotIn(p, got)

    def test_other_owner_never_selected(self):
        self.make("someone-elses", 10)
        got = self.sw.tmp_candidates(self.tmp.name, os.getuid() + 1, self.now)
        self.assertEqual(got, [])

    def test_go_cache_marker(self):
        p = self.make("gocache", 10, inner="README")
        with open(os.path.join(p, "README"), "w") as f:
            f.write("This directory holds cached build artifacts from the Go build system.\n")
        q = self.make("notgo", 10, inner="README")
        self.assertTrue(self.sw.is_go_cache(p))
        self.assertFalse(self.sw.is_go_cache(q))

    def test_lane_name_pattern(self):
        cases = [("216-backbone-pg", True), ("226wk-cifix-pg", True), ("a4-226-orgroles-pg", True),
                 ("231v-mm-cons2-pg", True), ("lane-218-22-fin", True),
                 ("homeassistant", False), ("homelab-db", False), ("iris-bench-console", False)]
        for name, want in cases:
            with self.subTest(name=name):
                self.assertEqual(bool(self.sw.LANE_NAME.match(name)), want)


class TestLaneTeardown(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.lt = load("lane-teardown.py")

    def tearDown(self):
        self.tmp.cleanup()

    def test_exact_scope_prefix(self):
        for n in ("216-backbone", "216-etude", "2160-other", "216.2-x", "backbone", "226-x"):
            os.makedirs(os.path.join(self.tmp.name, n))
        got = {os.path.basename(p) for p in self.lt.tmp_dirs("216", ["backbone"], self.tmp.name)}
        self.assertEqual(got, {"216-backbone", "216-etude", "backbone"})

    def test_scope_must_be_a_plain_id(self):
        for bad, ok in (("*", False), ("", False), ("216 rm", False), ("../x", False), ("216", True), ("216.2", True)):
            with self.subTest(scope=bad):
                self.assertEqual(bool(self.lt.SCOPE_RE.match(bad)), ok)

    def test_missing_root_is_empty(self):
        self.assertEqual(self.lt.tmp_dirs("216", [], os.path.join(self.tmp.name, "nope")), [])


if __name__ == "__main__":
    unittest.main()
