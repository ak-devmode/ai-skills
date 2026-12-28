"""Tests for scripts/app_lib.py's reviewer identity as both recovery callers use it (11.2-r5-06).

Approach: the reviews go through the real jq filter; /ship's GitHub.approve is driven over a fake
gh whose first approval POST loses its answer. driver-merge's side is in test_driver_merge.py.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from _helpers import load

sl = load("ship_lib.py")
al = sl.app_lib
SHA = "a" * 40
LOST = (1, "", "Post https://api.github.com: read tcp: connection reset by peer")


def review(login, sha=SHA, state="APPROVED"):
    return {"id": 9, "state": state, "commit_id": sha, "user": {"login": login, "type": "Bot"}}


class Identity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.meta({"app_id": 1, "slug": "promote-reviewer", "owner": "org"})
        for p in (mock.patch.object(al, "APP_DIR", self.dir), mock.patch.dict(al._TOKENS, clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def meta(self, doc, d=None):
        with open(os.path.join(d or self.dir, "app.json"), "w") as f:
            json.dump(doc, f)

    def test_bot_login(self):
        self.assertEqual(al.bot_login(), "promote-reviewer[bot]")
        with tempfile.TemporaryDirectory() as other:  # /ship's [reviewer] app_dir: the token names it
            self.meta({"app_id": 2, "slug": "other-app"}, other)
            al._TOKENS[(other, "org/svc")] = ("tok-2", 0)
            self.assertEqual(al.bot_login(token="tok-2"), "other-app[bot]")
            self.assertEqual(al.bot_login(token="unknown"), "promote-reviewer[bot]")

    def test_no_identity_raises(self):
        for doc in ({"app_id": 1}, {"app_id": 1, "slug": " "}, {"app_id": 1, "slug": 5}, {}):
            with self.subTest(doc):
                self.meta(doc)
                self.assertRaises(al.AppError, al.bot_login)

    def approve_twice(self, reviews):
        """(posts, result of the approve that follows one whose answer was lost)."""
        posts = []

        def fake(cmd, timeout=300, env=None):
            if cmd[1:3] == ["pr", "view"]:
                return 0, json.dumps({"number": 5, "state": "OPEN", "headRefOid": SHA}), ""
            if "--jq" in cmd:
                if not shutil.which("jq"):  # named skip, not FileNotFoundError (CLAUDE.md §6)
                    raise unittest.SkipTest("jq not installed: the gh --jq approval filter needs the real jq")
                p = subprocess.run(["jq", "-r", cmd[cmd.index("--jq") + 1]], input=json.dumps(reviews),
                                   capture_output=True, text=True, check=True)
                return 0, p.stdout, ""
            posts.append(cmd)
            return LOST if len(posts) == 1 else (0, "{}", "")
        gh = sl.GitHub()
        with mock.patch.object(sl, "sh", fake):
            self.assertRaises(sl.Lost, gh.approve, "org/svc", 5, "tok", SHA)
            return posts, gh.approve("org/svc", 5, "tok", SHA)

    def test_engine_recovery_takes_only_the_apps_approval_of_the_judged_commit(self):
        for name, reviews, want in (("the App's", [review("promote-reviewer[bot]")], 1),
                                    ("none", [], 2),
                                    ("another bot's", [review("dependabot[bot]")], 2),
                                    ("another commit's", [review("promote-reviewer[bot]", "b" * 40)], 2),
                                    ("dismissed", [review("promote-reviewer[bot]", state="DISMISSED")], 2)):
            with self.subTest(name):
                posts, got = self.approve_twice(reviews)
                self.assertEqual((len(posts), got), (want, (True, "")))

    def test_engine_recovery_without_an_identity_stops(self):
        self.meta({"app_id": 1})
        with self.assertRaises(sl.Stop) as cm:
            self.approve_twice([review("dependabot[bot]")])
        self.assertIn("no `slug`", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
