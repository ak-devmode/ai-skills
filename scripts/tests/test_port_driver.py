"""port-driver.py: the unsaved work arrives exactly, nothing on either side is overwritten.

Approach: two clones in a temp folder stand in for the two machines; the ops run in-process and
refs move with a local fetch, as `--from` does over ssh.
"""

import json
import os
import subprocess
import tempfile
import unittest
import unittest.mock

from _helpers import load

pd = load("port-driver.py")
ui = load("herdr-ui.py")
REF = "refs/ported/t/r1"


def g(path, *a):
    return subprocess.run(["git", "-C", path, *a], check=True, capture_output=True, text=True).stdout.strip()


def put(path, rel, text):
    p = os.path.join(path, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)


class Move(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.t = os.path.realpath(t.name)
        self.old_home, pd.HOME = pd.HOME, os.path.join(self.t, "home")
        self.addCleanup(lambda: setattr(pd, "HOME", self.old_home))
        for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}.items():
            os.environ[k] = v
        self.origin, self.a, self.b = (os.path.join(self.t, x) for x in ("o.git", "a/r", "b/r"))
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", self.origin], check=True)
        subprocess.run(["git", "clone", "-q", self.origin, self.a], check=True, capture_output=True)
        g(self.a, "checkout", "-q", "-b", "main")
        for n in "1234":
            put(self.a, f"f{n}", n)
        put(self.a, ".gitignore", "junk/\n")
        g(self.a, "add", "-A"), g(self.a, "commit", "-qm", "one"), g(self.a, "push", "-q", "origin", "main")
        subprocess.run(["git", "clone", "-q", self.origin, self.b], check=True, capture_output=True)

    def mess(self, path):
        put(path, "f1", "committed"), g(path, "commit", "-qam", "unpushed")
        put(path, "f2", "staged"), g(path, "add", "f2"), put(path, "f2", "staged then edited")
        os.remove(os.path.join(path, "f3")), g(path, "rm", "-q", "--cached", "f4")
        put(path, "new dir/näw file", "x"), os.chmod(os.path.join(path, "f1"), 0o755)
        put(path, ".env.local", "KEY=1"), put(path, "secrets/x", "1"), put(path, "junk/y", "1")

    def move(self, src=None, to=None, prep=True):
        src = src or self.a
        r = pd.repo_state(src)
        r.update(to=to or self.b, to_main=self.b)
        now = pd.op_snapshot(src, REF)
        r["head"] = now["head"]
        g(self.b, "fetch", "-q", "--no-tags", src, f"+{REF}/*:{REF}/*")
        t = pd.op_target(r, REF)
        return now, t, None if "blocked" in t else pd.op_unpack(r, t, REF)

    def same(self, now, got, branch):
        self.assertEqual({k: got[k] for k in ("head", "wip", "staged", "branch")}, {**now, "branch": branch})

    def test_everything_arrives_in_a_clean_checkout_and_the_source_is_untouched(self):
        self.mess(self.a)
        before = g(self.a, "status", "--porcelain", "-uall")
        now, t, got = self.move()
        self.same(now, got, "main")
        self.assertEqual(t["how"], "same")
        self.assertEqual(g(self.a, "status", "--porcelain", "-uall"), before)
        there = [x for x in before.splitlines() if ".env" not in x and "secrets/" not in x]
        self.assertEqual(g(self.b, "status", "--porcelain", "-uall").splitlines(), there)
        self.assertFalse(os.path.exists(self.b + "/.env.local") or os.path.exists(self.b + "/secrets") or os.path.exists(self.b + "/junk"))
        self.assertTrue(os.access(self.b + "/f1", os.X_OK))

    def test_a_linked_worktree_is_recreated(self):
        wt = self.t + "/a/wt"
        g(self.a, "worktree", "add", "-q", "-b", "feature/x", wt)
        self.mess(wt)
        now, t, got = self.move(wt, self.t + "/b/wt")
        self.same(now, got, "feature/x")
        self.assertEqual((t["how"], got["path"]), ("worktree", self.t + "/b/wt"))

    def test_detached_head(self):
        g(self.a, "checkout", "-q", "--detach")
        self.mess(self.a)
        now, t, got = self.move(to=self.t + "/b/wt")
        self.same(now, got, None)

    def test_a_busy_checkout_there_gets_a_worktree_and_is_left_alone(self):
        g(self.b, "checkout", "-q", "-b", "other"), put(self.b, "f1", "someone's work")
        self.mess(self.a)
        now, t, got = self.move()
        self.same(now, got, "main")
        self.assertIn("/.herdr/worktrees/r/main", got["path"])
        self.assertEqual(open(self.b + "/f1").read(), "someone's work")

    def test_commits_only_there_block_the_move(self):
        put(self.b, "f9", "x"), g(self.b, "add", "-A"), g(self.b, "commit", "-qm", "only here")
        head = g(self.b, "rev-parse", "HEAD")
        self.mess(self.a)
        _, t, _ = self.move()
        self.assertIn("commits this driver's copy does not have", t["blocked"])
        self.assertEqual(g(self.b, "rev-parse", "HEAD"), head)

    def test_a_stray_file_there_survives_and_a_colliding_one_is_never_overwritten(self):
        put(self.b, "stray", "keep")
        self.mess(self.a)
        now, _, got = self.move()
        self.same(now, got, "main")
        self.assertEqual(open(self.b + "/stray").read(), "keep")

    def test_collision(self):
        put(self.b, "new dir/näw file", "theirs")
        self.mess(self.a)
        with self.assertRaises(pd.Stop):
            self.move()
        self.assertEqual(open(self.b + "/new dir/näw file").read(), "theirs")

    def test_a_second_try_after_more_edits(self):
        self.mess(self.a)
        self.move()
        put(self.a, "f2", "later"), os.remove(self.a + "/new dir/näw file"), put(self.a, "late", "x")
        now, t, got = self.move()
        self.same(now, got, "main")
        self.assertEqual((t.get("again"), got["path"]), (True, self.b))
        self.assertFalse(os.path.exists(self.b + "/new dir/näw file"))
        pd.op_forget(self.b, "t")
        self.assertEqual(g(self.b, "for-each-ref", "refs/ported"), "")

    def test_the_way_back_replaces_the_copy_that_was_left_behind(self):
        self.mess(self.a)
        self.move()
        pd.op_mark(self.a)
        put(self.b, "f2", "continued there"), os.remove(self.b + "/new dir/näw file")
        g(self.b, "commit", "-qam", "done there")
        self.a, self.b = self.b, self.a
        now, t, got = self.move()
        self.same(now, got, "main")
        self.assertEqual((got["path"], open(self.b + "/f2").read()), (self.b, "continued there"))
        self.assertEqual(open(self.b + "/.env.local").read(), "KEY=1")

    def test_the_way_back_stops_if_the_copy_left_behind_was_edited(self):
        self.mess(self.a)
        self.move()
        pd.op_mark(self.a)
        put(self.a, "f2", "edited after the move"), put(self.b, "f1", "x")
        self.a, self.b = self.b, self.a
        _, t, _ = self.move()
        self.assertIn("blocked", t)
        self.assertEqual(open(self.b + "/f2").read(), "edited after the move")

    def test_a_second_try_keeps_a_file_that_was_there_before(self):
        put(self.b, "stray", "keep")
        self.mess(self.a)
        self.move()
        put(self.a, "f2", "later")
        now, t, got = self.move()
        self.same(now, got, "main")
        self.assertEqual(open(self.b + "/stray").read(), "keep")

    def test_work_done_there_since_is_not_thrown_away_by_a_second_try(self):
        self.mess(self.a)
        self.move()
        put(self.b, "f2", "work done after the move")
        _, t, _ = self.move()
        self.assertEqual(open(self.b + "/f2").read(), "work done after the move")
        self.assertTrue("blocked" in t or t["path"] != self.b)


class Small(unittest.TestCase):
    def test_no_lane_goes_to_a_machine_with_an_old_clone(self):
        """Asked again by each step that stops or moves something: before a lane is told to stop, and before anything is copied."""
        asked = unittest.mock.Mock()
        asked.may_place.side_effect = pd.Stop("box is behind")
        st = {"port": "x", "ui": "tui", "src": None, "dst": "box", "driver": {}, "lanes": [{"sid": "a"}]}
        touched = unittest.mock.Mock(side_effect=AssertionError("something was touched"))
        order = unittest.mock.Mock()
        order.attach_mock(asked.may_place, "asked")
        host = lambda name: unittest.mock.Mock(op=touched)
        with unittest.mock.patch.multiple(pd, herdr=lambda kind, machine: asked, load=lambda p: st, Host=host, settle=order.settled, save=touched):
            self.assertEqual([pd.lanes_refused(x, "tui", "box") for x in ([{}], [])], [["box is behind"], []])
            for step in (pd.cmd_stop, pd.cmd_go):
                with self.assertRaisesRegex(pd.Stop, "nothing was stopped or moved: box is behind"):
                    step(unittest.mock.Mock(port="x", wait=0))
        self.assertEqual([c[0] for c in order.mock_calls][-2:], ["settled", "asked"], "the wait can be long: go asks after it")

    def test_remap_prefers_the_longest_path(self):
        maps = [("/Users/a", "/home/a"), ("/Users/a/p/r", "/home/a/w/r-x")]
        self.assertEqual(pd.remap("/Users/a/p/r/sub", maps), "/home/a/w/r-x/sub")
        self.assertEqual(pd.remap("/Users/a/p/r2", maps), "/home/a/p/r2")

    def test_an_answer_that_is_not_serves_own_is_none(self):
        for said in ('["ok"]', '"ok"', "7", "null", "{}", '{"ok": 1, "stop": "x"}', '{"okay": 1}', ""):
            got = unittest.mock.Mock(stdout=said.encode(), stderr=b"", returncode=0)
            with unittest.mock.patch.object(pd.snapshot_lib.subprocess, "run", return_value=got):
                with self.assertRaisesRegex(pd.Stop, "gave no answer", msg=said):
                    pd.Host("box").op("op_facts")

    def test_git_reaches_a_machine_with_a_port(self):
        url = lambda name: pd.Host(name).url("/w/r")
        self.assertEqual([url(x) for x in (None, "box", "me@box", "me@box:2222")], ["/w/r", "box:/w/r", "me@box:/w/r", "ssh://me@box:2222/w/r"])

    def test_keep_args(self):
        self.assertEqual(pd.keep_args("claude --resume abc --dangerously-skip-permissions --model opus fix it"),
                         ["--dangerously-skip-permissions", "--model", "opus"])

    def test_secrets(self):
        for f, want in {".env": 1, "a/.env.prod": 1, "x/credentials.json": 1, "k.pem": 1, "secrets/a": 1, "env.go": 0, "monkey.ts": 0}.items():
            self.assertEqual(pd.is_secret(f), bool(want), f)

    def test_encode_matches_claude(self):
        self.assertEqual(pd.encode("/home/a/.herdr/w_t/x"), "-home-a--herdr-w-t-x")

    def test_never_ready_while_claude_asks_something(self):
        ask = "This session belongs to another account\n ❯ Exit Claude Code\n   Change login\n enter to confirm · esc to exit"
        self.assertIn("asking", ui.wait_ready(lambda: ask, 5))
        self.assertIn("did not appear", ui.wait_ready(lambda: "Loading", 1))
        self.assertEqual(ui.wait_ready(lambda: "────\n❯ \n────\n ⏵⏵ accept edits on", 5), "")

    def test_on_disk_spelling(self):
        with tempfile.TemporaryDirectory() as t:
            t = os.path.realpath(t)
            os.makedirs(t + "/wellmed/x")
            self.assertEqual(pd.on_disk(t + "/WellMed/x/new"), t + "/wellmed/x/new")

    def test_project_memory_is_never_copied(self):
        with tempfile.TemporaryDirectory() as t:
            src, to = f"{t}/.claude/projects/-src", f"{t}/.claude/projects/-dst"
            put(src, "s.jsonl", "{}"), put(src, "memory/deleted-there.md", "x"), put(to, "memory/MEMORY.md", "theirs")

            class Fake(pd.Host):
                def op(self, fn, **kw):
                    return {"bytes": os.path.getsize(f"{to}/{kw['sid']}.jsonl")}

                def argv(self, cmd):
                    return ["env", f"HOME={t}", "bash", "-c", cmd]
            pd.copy_conversation(Fake(None), Fake(None), {"sid": "s", "to": "/dst", "s": {"transcript": src + "/s.jsonl"}})
            self.assertEqual(os.listdir(to + "/memory"), ["MEMORY.md"])
            self.assertEqual(sorted(os.listdir(to)), ["memory", "s.jsonl"])

    def test_paths_in(self):
        with tempfile.TemporaryDirectory() as t:
            rows = [{"message": {"content": [{"type": "tool_use", "name": "Write", "input": {"file_path": "/r/a"}}]}},
                    {"message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "git -C ~/p/x status"}}]}}]
            put(t, "s.jsonl", "\n".join(json.dumps(r) for r in rows))
            self.assertEqual(pd.paths_in(t + "/s.jsonl"), ({"/r/a"}, {pd.HOME + "/p/x"}))


if __name__ == "__main__":
    unittest.main()
