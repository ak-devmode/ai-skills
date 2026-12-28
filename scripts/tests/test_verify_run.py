"""verify-run.py — the runner records evidence, never a claim; the judge may only downgrade.

Approach: each test builds a fake ~/Projects (a target repo plus a private and a public
destination repo), writes a finish-condition table, and runs the script as /verify will.
Read-back failure is simulated in-process by swapping verify_lib's tail reader, the one
place a test reaches inside the script.
"""

import io
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import _heavy
from _helpers import load, run, script

HEADER = ("| check_id | deliverable | owner | class | check | repo | dir | env | timeout | rung "
          "| unreachable_ok | evidence |\n|---|---|---|---|---|---|---|---|---|---|---|---|\n")
FIELDS = ("expected ·", "found    ·", "where    ·", "cause    ·", "next     ·", "docs     ·")


def git(path, *args):
    return subprocess.run(["git", "-C", path, "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


def mkrepo(path, origin=None):
    os.makedirs(os.path.join(path, "sub"), exist_ok=True)
    git(path, "init", "-q", "-b", "main")
    with open(os.path.join(path, "sub", "f.txt"), "w") as fh:
        fh.write("x\n")
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", "init")
    if origin:
        git(path, "remote", "add", "origin", origin)
    return git(path, "rev-parse", "HEAD")


def row(cid, check, cls="B", owner="5.1", repo="svc", d="sub", env="-", timeout="-", rung="4", ok="no"):
    check = check.replace("|", "\\|")
    return f"| {cid} | deliverable {cid} | {owner} | {cls} | `{check}` | {repo} | {d} | {env} | {timeout} | {rung} | {ok} | ev |\n"


class Env:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.projects = os.path.join(self.tmp.name, "projects")
        self.svc_sha = mkrepo(os.path.join(self.projects, "svc"))
        mkrepo(os.path.join(self.projects, "priv"), "git@github.com:acme/priv.git")
        mkrepo(os.path.join(self.projects, "pub"), "git@github.com:ak-devmode/ai-skills.git")
        self.priv_log = os.path.join(self.projects, "priv", "artifacts", "verify-5.1.jsonl")
        self.pub_log = os.path.join(self.projects, "pub", "artifacts", "verify-5.1.jsonl")

    def table(self, rows, rev=1):
        path = os.path.join(self.tmp.name, "finish-conditions.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(f"# t\n\n**Schema version:** verify/1\n**Revision:** {rev}\n\n{HEADER}{''.join(rows)}\n")
        return path

    def run(self, rows, log=None, owner="5.1", cwd=None):
        args = ["run", "--table", self.table(rows), "--log", log or self.priv_log, "--projects", self.projects]
        if owner:
            args += ["--owner", owner]
        return run("verify-run.py", *args, cwd=cwd)

    def records(self, log=None):
        with open(log or self.priv_log, encoding="utf-8") as fh:
            return [json.loads(x) for x in fh if x.strip()]

    def close(self):
        self.tmp.cleanup()


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self.env = Env()

    def tearDown(self):
        self.env.close()

    def pending(self, cid):
        return [r for r in self.env.records() if r["check_id"] == cid and r["run_state"] == "pending"][-1]


class TestRun(RunnerTest):
    def test_exit_code_mapping(self):
        cases = [("ok", "true", "pass", 4), ("bad", "exit 1", "fail", 4), ("usage", "exit 2", "inconclusive", 4),
                 ("away", "exit 3", "verified-unreachable", 4), ("odd", "exit 9", "fail", 4),
                 ("nope", "./does-not-exist.sh", "inconclusive", 4)]
        p = self.env.run([row(c, cmd) for c, cmd, _, _ in cases])
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        for cid, _, result, rung in cases:
            with self.subTest(check=cid):
                rec = self.pending(cid)
                self.assertEqual(rec["result"], result)
                self.assertEqual(rec["rung_reached"], rung)
        self.assertIn("not executable", self.pending("nope")["reason"])

    def test_tail_keeps_the_order_output_was_written(self):
        # stderr noise first, the failure last on stdout: the tail must end on the failure.
        p = self.env.run([row("late", "echo noise >&2; echo FAILED-HERE; exit 1")])
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertTrue(self.pending("late")["output_tail"].endswith("FAILED-HERE"),
                        self.pending("late")["output_tail"])

    def test_all_pass_exits_zero(self):
        p = self.env.run([row("ok", "true"), row("jr", "judge", rung="2")])
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.pending("jr")["result"], "inconclusive")
        self.assertEqual(self.pending("jr")["rung_reached"], 0)

    def test_timeout_is_inconclusive(self):
        p = self.env.run([row("slow", "sleep 5", timeout="1")])
        self.assertEqual(p.returncode, 1)
        rec = self.pending("slow")
        self.assertEqual((rec["result"], rec["reason"]), ("inconclusive", "timed out after 1s"))
        self.assertIn("cause    · environment", p.stdout)

    def test_resolved_context_recorded(self):
        # Run from a different cwd: the row's repo/dir/env must be what executes and what is recorded.
        p = self.env.run([row("ctx", "pwd; echo FOO=$FOO; git rev-parse HEAD", env="FOO=bar")])
        self.assertEqual(p.returncode, 0, p.stderr)
        rec = self.pending("ctx")
        want_cwd = "sub"
        self.assertEqual(os.path.basename(rec["cwd"]), want_cwd)
        self.assertEqual(os.path.basename(rec["output_tail"].splitlines()[0]), want_cwd)
        self.assertIn("FOO=bar", rec["output_tail"])
        self.assertIn(self.env.svc_sha, rec["output_tail"])
        self.assertEqual(rec["sha"], self.env.svc_sha)
        self.assertEqual(rec["env"], {"FOO": "bar", "VERIFY_UNIT": "5.1"})
        self.assertEqual(len(rec["output_sha256"]), 64)

    def test_base_sha_exported(self):
        # The unit's base reaches the row as VERIFY_BASE from whichever ledger holds it, or from an
        # explicit --range. progress.md counts as the ledger (Alex 2026-11-19); scope 230 verify run 1
        # ran every names-resolve row with no base because only closeout-prep.md was read.
        cases = [("closeout-prep", "closeout-prep.md", []), ("progress is the ledger", "progress.md", []),
                 ("explicit range", None, ["--range", "svc={sha}..HEAD"])]
        for name, ledger, extra in cases:
            with self.subTest(case=name):
                self.env.close()
                self.env = Env()
                table = self.env.table([row("base", "test \"$VERIFY_BASE\" = \"$(git rev-parse HEAD)\"")])
                if ledger:
                    with open(os.path.join(os.path.dirname(table), ledger), "w") as fh:
                        fh.write(f"- base: 5.1 svc {self.env.svc_sha}\n")
                p = run("verify-run.py", "run", "--table", table, "--log", self.env.priv_log, "--projects",
                        self.env.projects, "--owner", "5.1", *[x.format(sha=self.env.svc_sha) for x in extra])
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                self.assertEqual(self.pending("base")["env"]["VERIFY_BASE"], self.env.svc_sha)

    def test_missing_repo_is_inconclusive(self):
        p = self.env.run([row("ghost", "true", repo="no-such-repo")])
        self.assertEqual(p.returncode, 1)
        self.assertIn("not executable", self.pending("ghost")["reason"])

    def test_escaped_pipe_runs_as_pipe(self):
        p = self.env.run([row("pipe", "echo hi | grep -q hi")])
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_failure_message_carries_contract_fields(self):
        p = self.env.run([row("bad", "exit 1")])
        for f in FIELDS:
            self.assertIn(f, p.stdout)
        self.assertIn("cause    · code", p.stdout)

    def test_owner_selection(self):
        rows = [row("a", "true", owner="5.1"), row("b", "true", owner="5.1/1.3"), row("c", "true", owner="5.2")]
        self.env.run(rows, owner="5.1")
        self.assertEqual({r["check_id"] for r in self.env.records()}, {"a", "b"})

    def test_class_a_deployed_version(self):
        p = self.env.run([row("live", "echo '{\"deployed_version\": \"v1.2.3\"}'", cls="A", rung="5")])
        self.assertEqual(p.returncode, 0, p.stderr)
        rec = self.pending("live")
        self.assertEqual((rec["deployed_version"], rec["rung_reached"]), ("v1.2.3", 5))


class TestPlacement(RunnerTest):
    def test_class_a_refused_in_public_repo(self):
        p = self.env.run([row("live", "true", cls="A")], log=self.env.pub_log)
        self.assertEqual(p.returncode, 1)
        self.assertIn("class-A evidence for `live` refused", p.stderr)
        for f in FIELDS:
            self.assertIn(f, p.stderr)
        self.assertFalse(os.path.exists(self.env.pub_log), "nothing may be written on refusal")

    def test_class_a_refused_outside_git(self):
        log = os.path.join(self.env.tmp.name, "loose", "verify.jsonl")
        os.makedirs(os.path.dirname(log))
        p = self.env.run([row("live", "true", cls="A")], log=log)
        self.assertEqual(p.returncode, 1)
        self.assertIn("outside any git repo", p.stderr)

    def test_public_repo_holds_class_b_on_itself_only(self):
        other = self.env.run([row("b1", "true", repo="svc")], log=self.env.pub_log)
        self.assertEqual(other.returncode, 1)
        self.assertIn("another repo refused", other.stderr)
        own = self.env.run([row("b2", "true", repo="pub")], log=self.env.pub_log)
        self.assertEqual(own.returncode, 0, own.stderr)

    def test_a_worktree_of_the_public_repo_is_the_same_repo(self):
        # review adhoc-r2-02: placement compares repo identity, not checkout paths, so a run
        # from a worktree (verify_lib.repo_root rule 3) still holds class B on its own repo
        pub = os.path.join(self.env.projects, "pub")
        wt = os.path.join(self.env.tmp.name, "pub-wt")
        git(pub, "worktree", "add", "-q", "-b", "lane", wt)
        wt_log = os.path.join(wt, "artifacts", "verify-5.1.jsonl")
        for name, cwd, log in (("from the worktree, log in main", wt, self.env.pub_log),
                               ("from main, log in the worktree", pub, wt_log)):
            with self.subTest(name):
                p = self.env.run([row("b3", "true", repo="pub")], log=log, cwd=cwd)
                self.assertEqual(p.returncode, 0, p.stderr)
        other = self.env.run([row("b4", "true", repo="svc")], log=wt_log, cwd=wt)
        self.assertIn("another repo refused", other.stderr)


class TestWorktree(RunnerTest):
    """A scope folder inside a linked worktree of the row's repo checks that worktree, not
    the main checkout under --projects (verify_lib.repo_root; kalpa-iris scope 1)."""

    def test_scope_in_worktree_checks_the_worktree(self):
        svc = os.path.join(self.env.projects, "svc")
        wt = os.path.join(self.env.tmp.name, "wt")
        git(svc, "worktree", "add", "-q", "-b", "feature/x", wt)
        with open(os.path.join(wt, "sub", "only-here.txt"), "w") as fh:
            fh.write("y\n")
        git(wt, "add", "-A")
        git(wt, "commit", "-q", "-m", "worktree commit")
        scope = os.path.join(wt, "plans", "1-x")
        os.makedirs(scope)
        table = os.path.join(scope, "finish-conditions.md")
        with open(table, "w", encoding="utf-8") as fh:
            fh.write(f"# t\n\n**Schema version:** verify/1\n**Revision:** 1\n\n{HEADER}{row('wt', 'test -f only-here.txt')}\n")
        p = run("verify-run.py", "run", "--table", table, "--log", self.env.priv_log, "--projects",
                self.env.projects, "--owner", "5.1")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.pending("wt")["sha"], git(wt, "rev-parse", "HEAD"))
        lib = load("verify-run.py").vl
        self.assertEqual(os.path.realpath(lib.repo_root(self.env.projects, "svc", scope)), os.path.realpath(wt))
        # no scope, a scope outside git, or another repo's row: <projects>/<repo> as before
        self.assertEqual(lib.repo_root(self.env.projects, "svc"), svc)
        self.assertEqual(lib.repo_root(self.env.projects, "svc", self.env.tmp.name), svc)
        self.assertEqual(lib.repo_root(self.env.projects, "priv", scope), os.path.join(self.env.projects, "priv"))


class TestPin(RunnerTest):
    """§4.3a: rows run at the head the unit was reviewed at, not at a trunk that moved on
    (lever pinned-sha-runner: WellMed 211.9 and 243.5 ran suites at later SHAs)."""

    def setUp(self):
        super().setUp()
        self.svc = os.path.join(self.env.projects, "svc")
        self.reviewed = self.env.svc_sha
        with open(os.path.join(self.svc, "sub", "later.txt"), "w") as fh:
            fh.write("later\n")
        git(self.svc, "add", "-A")
        git(self.svc, "commit", "-q", "-m", "another unit's commit")
        self.later = git(self.svc, "rev-parse", "HEAD")

    def review_log(self, table, head, repo="svc"):
        os.makedirs(os.path.join(os.path.dirname(table), "artifacts"), exist_ok=True)
        with open(os.path.join(os.path.dirname(table), "artifacts", "review-5.1.jsonl"), "w") as fh:
            for rid, h in (("5.1-r1", "0" * 40), ("5.1-r2", head)):  # the latest round wins
                fh.write(json.dumps({"record": "review", "review_id": rid, "range": {repo: f"{'1' * 40}..{h}"},
                                     "shas": {"base": "1" * 40, "head": h}}) + "\n")

    def go(self, rows, head=None, extra=()):
        table = self.env.table(rows)
        log = os.path.join(os.path.dirname(table), "artifacts", "review-5.1.jsonl")
        if head:
            self.review_log(table, head)
        elif os.path.exists(log):
            os.remove(log)
        return run("verify-run.py", "run", "--table", table, "--log", self.env.priv_log, "--projects",
                   self.env.projects, "--owner", "5.1", *extra)

    def worktrees(self):
        return git(self.svc, "worktree", "list", "--porcelain").count("worktree ")

    def test_where_rows_run(self):
        cases = [  # (name, review head, extra args, want sha, source contains, later.txt present)
            ("moved checkout pins to the reviewed head", "reviewed", (), "reviewed", "review 5.1-r2 (detached", False),
            ("checkout already at the head", "later", (), "later", "review 5.1-r2 (detached", True),
            ("no review record", None, (), "later", "unpinned: no review record", True),
            ("explicit --range end wins", "later", ("--range", "svc={base}..{reviewed}"), "reviewed", "--range", False),
            ("explicit --range ..HEAD stays put", "reviewed", ("--range", "svc={base}..HEAD"), "later", "--range", True),
        ]
        for name, head, extra, want, source, present in cases:
            with self.subTest(case=name):
                sha = {"reviewed": self.reviewed, "later": self.later}
                extra = [x.format(base=self.reviewed, reviewed=self.reviewed) for x in extra]
                p = self.go([row("at", "git rev-parse HEAD; test -f later.txt && echo PRESENT || echo ABSENT")],
                            sha.get(head, head), extra)
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                rec = self.pending("at")
                self.assertEqual(rec["sha"], sha[want])
                self.assertIn(source, rec["pin"]["source"])
                self.assertEqual(rec["pin"]["sha"], None if rec["pin"]["source"].startswith("unpinned") else sha[want])
                self.assertIn("PRESENT" if present else "ABSENT", rec["output_tail"])
                self.assertIs(rec["dirty"], False)
                self.assertEqual(self.worktrees(), 1, "the pinned worktree outlived the run")
                self.assertEqual(git(self.svc, "rev-parse", "HEAD"), self.later, "the checkout itself moved")

    def test_an_uncommitted_edit_is_never_the_evidence(self):
        # a clean class A checkout runs in place (its logins are ignored files); any other row gets a copy
        rows = [row("a", "pwd; cat f.txt", cls="A"), row("b", "pwd; cat f.txt")]
        self.go(rows, self.later)
        self.assertEqual([self.pending(c)["cwd"].startswith(self.env.projects) for c in "ab"], [True, False])
        with open(os.path.join(self.svc, "sub", "f.txt"), "w") as fh:
            fh.write("nobody committed this\n")
        for head in (self.later, None):
            with self.subTest(head=head):
                self.go(rows, head)
                for c in "ab":
                    self.assertEqual(self.pending(c)["output_tail"].splitlines()[1:], ["x"])
                    self.assertIs(self.pending(c)["dirty"], False)

    def test_a_dir_outside_the_repo_is_refused(self):
        os.symlink(self.svc, os.path.join(self.svc, "out"))
        git(self.svc, "add", "-A"), git(self.svc, "commit", "-qm", "a link out")
        for d in (self.svc, "../svc", "out"):
            with self.subTest(dir=d):
                self.go([row("at", "true", d=d)])
                self.assertEqual((self.pending("at")["result"], self.pending("at")["exit_code"]), ("inconclusive", None))
                self.assertIn("leaves the repo", self.pending("at")["reason"])

    def test_unusable_head_blocks_the_row(self):
        # fail closed: a named head the runner cannot check out never falls back to other code
        p = self.go([row("at", "true")], "f" * 40)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        rec = self.pending("at")
        self.assertEqual((rec["result"], rec["exit_code"]), ("inconclusive", None))
        self.assertIn("is not in this clone", rec["reason"])
        self.assertIsNone(rec["pin"]["sha"])

    def test_each_unit_gets_its_own_head(self):
        # a run with no --owner spans units: each row pins to its own unit's review, and its
        # own unit's ledger base (review adhoc-04)
        table = self.env.table([row("a", "git rev-parse HEAD; echo B=$VERIFY_BASE", owner="5.1"),
                                row("b", "git rev-parse HEAD; echo B=$VERIFY_BASE", owner="5.2")])
        self.review_log(table, self.reviewed)
        with open(os.path.join(os.path.dirname(table), "artifacts", "review-5.2.jsonl"), "w") as fh:
            fh.write(json.dumps({"record": "review", "review_id": "5.2-r1",
                                 "range": {"svc": f"{self.reviewed}..{self.later}"}}) + "\n")
        with open(os.path.join(os.path.dirname(table), "closeout-prep.md"), "w") as fh:
            fh.write(f"- base: 5.1 svc {'a' * 40}\n- base: 5.2 svc {self.reviewed}\n")
        p = run("verify-run.py", "run", "--table", table, "--log", self.env.priv_log, "--projects",
                self.env.projects)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        recs = {r["check_id"]: r for r in self.env.records()}
        self.assertEqual(recs["a"]["sha"], self.reviewed)
        self.assertEqual(recs["b"]["sha"], self.later)
        self.assertIn("B=" + "a" * 40, recs["a"]["output_tail"])
        self.assertIn("B=" + self.reviewed, recs["b"]["output_tail"])
        self.assertEqual((recs["a"]["env"]["VERIFY_UNIT"], recs["b"]["env"]["VERIFY_UNIT"]), ("5.1", "5.2"))

    def test_a_row_never_sees_what_an_earlier_row_left(self):
        with open(os.path.join(self.svc, ".gitignore"), "w") as fh:
            fh.write("dist/\n")
        git(self.svc, "add", "-A"), git(self.svc, "commit", "-qm", "ignore")
        head = git(self.svc, "rev-parse", "HEAD")
        for name, change in (("a tracked file", "echo changed > f.txt"), ("a new file", "touch new"), ("an ignored file", "mkdir dist"),
                             ("the index", 'echo not an index > "$(git rev-parse --git-dir)/index"'), ("the commit", "git checkout -q HEAD~1")):
            with self.subTest(name):
                p = self.go([row("change", change), row("after", "cat f.txt; ls; git rev-parse HEAD")], head)
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                self.assertEqual(self.pending("after")["output_tail"].split(), ["x", "f.txt", "later.txt", head])
                self.assertIs(self.pending("after")["dirty"], False)
                self.assertEqual(self.worktrees(), 1)

    def test_retry_line_reruns_the_runner_at_the_pin(self):
        # the run's worktree is gone by the time anyone reads the failure: the next line re-runs
        # the runner pinned by --range, rebuilding worktree, deps and env (review adhoc-05, r2-06)
        table = self.env.table([row("bad", "test \"$VERIFY_BASE\" = BASE-OK")])
        self.review_log(table, self.reviewed)
        with open(os.path.join(os.path.dirname(table), "closeout-prep.md"), "w") as fh:
            fh.write(f"- base: 5.1 svc {self.reviewed}\n")
        p = run("verify-run.py", "run", "--table", table, "--log", self.env.priv_log, "--projects",
                self.env.projects, "--owner", "5.1")
        self.assertEqual(p.returncode, 1)
        line = [ln for ln in p.stdout.splitlines() if "next" in ln and "verify-run.py" in ln][0]
        self.assertIn(f"--range svc={self.reviewed}..{self.reviewed}", line)
        argv = shlex.split(line.split("·", 1)[1])
        again = subprocess.run([sys.executable, *argv], capture_output=True, text=True)
        self.assertEqual(again.returncode, 1, again.stdout + again.stderr)
        rec = self.pending("bad")
        self.assertEqual((rec["sha"], rec["env"]["VERIFY_BASE"]), (self.reviewed, self.reviewed))

    def test_retry_line_keeps_the_invocation(self):
        # every failure's retry is this run's own invocation — owner filter and other repos'
        # ranges kept — in place or pinned, never a bare `cd && cmd` that drops env and pipefail
        # (review r3-06, r3-07)
        table = self.env.table([row("bad", "false | true", owner="5.1/1.3")])
        log = os.path.join(os.path.dirname(table), "artifacts", "review-5.1.jsonl")
        cases = [("pinned worktree", self.reviewed, f"svc=..{self.reviewed}"),
                 ("checkout at the head", self.later, f"svc=..{self.later}"),
                 ("unpinned: no svc range added", None, None)]
        for name, head, pinned_range in cases:
            with self.subTest(case=name):
                if head:
                    self.review_log(table, head)
                elif os.path.exists(log):
                    os.remove(log)
                p = run("verify-run.py", "run", "--table", table, "--log", self.env.priv_log, "--projects",
                        self.env.projects, "--owner", "5.1/1.3", "--range", f"priv=abc..HEAD")
                self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
                line = [ln for ln in p.stdout.splitlines() if "next" in ln][0]
                argv = shlex.split(line.split("·", 1)[1])
                self.assertEqual(argv[argv.index("--owner") + 1], "5.1/1.3")
                self.assertIn("priv=abc..HEAD", argv)
                self.assertEqual(pinned_range in argv if pinned_range else
                                 not any(x.startswith("svc=") for x in argv), True, argv)

    def test_retry_from_an_unfiltered_run_narrows_to_the_unit(self):
        # with no --owner the pinned range would apply to every unit: the retry selects the
        # failed row's unit only (review r4-03)
        table = self.env.table([row("a", "true", owner="5.1"), row("b", "false", owner="5.2")])
        self.review_log(table, self.reviewed)
        with open(os.path.join(os.path.dirname(table), "artifacts", "review-5.2.jsonl"), "w") as fh:
            fh.write(json.dumps({"record": "review", "review_id": "5.2-r1",
                                 "range": {"svc": f"{self.reviewed}..{self.reviewed}"}}) + "\n")
        p = run("verify-run.py", "run", "--table", table, "--log", self.env.priv_log, "--projects", self.env.projects)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        argv = shlex.split([ln for ln in p.stdout.splitlines() if "next" in ln][0].split("·", 1)[1])
        self.assertEqual(argv[argv.index("--owner") + 1], "5.2")

    def test_provisioning_error_blocks_the_row_not_the_run(self):
        # an OSError making the worktree is a blocked row, never an aborted run (review r2-05)
        mod = load("verify-run.py")
        pins = mod.Pins()
        real, mod.tempfile.mkdtemp = mod.tempfile.mkdtemp, lambda **k: (_ for _ in ()).throw(PermissionError("no"))
        try:
            path, pin, blocked = pins.resolve(self.svc, self.reviewed, "review 5.1-r2")
        finally:
            mod.tempfile.mkdtemp = real
            pins.close()
        self.assertEqual((path, pin["sha"]), (self.svc, None))
        self.assertIn("provisioning a worktree", blocked)

    def test_cleanup_failure_is_reported(self):
        # a worktree git will not remove is named on stderr, never dropped silently (adhoc-07)
        p = self.go([row("lock", "git worktree lock \"$(git rev-parse --show-toplevel)\"")], self.reviewed)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("[WARN] pinned worktree", p.stderr)
        wt = [ln.split(" ", 1)[1] for ln in git(self.svc, "worktree", "list", "--porcelain").splitlines()
              if ln.startswith("worktree ") and "verify-pin-" in ln]
        self.assertEqual(len(wt), 1)
        git(self.svc, "worktree", "remove", "-f", "-f", wt[0])

    def test_judge_rows_are_not_pinned(self):
        p = self.go([row("jr", "judge", rung="2")], self.reviewed)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIsNone(self.pending("jr")["pin"])

    def test_deps_installed_fresh_at_the_pin(self):
        # Alex 2026-12-21: a pinned worktree installs its own deps from the pin's lockfile, only
        # for the directory the row runs under — never borrowed from the checkout,
        # which may hold another lockfile's packages or link back into later source (r1-02, r2-01/03)
        bin_dir = os.path.join(self.env.tmp.name, "bin")
        os.makedirs(bin_dir)
        calls = os.path.join(self.env.tmp.name, "calls")
        with open(os.path.join(bin_dir, "pnpm"), "w") as fh:  # stands in for pnpm: records where it ran
            fh.write(f"#!/bin/sh\necho \"$PWD\" >> {calls}\nmkdir -p node_modules\n"
                     "git rev-parse HEAD > node_modules/installed-at\necho \"$NODE_ENV\" > node_modules/env\n"
                     "exit ${FAKE_RC:-0}\n")
        with open(os.path.join(bin_dir, "uv"), "w") as fh:  # and uv, beside it in the same dir
            fh.write(f"#!/bin/sh\necho \"$PWD\" >> {calls}\nmkdir -p .venv\ntouch .venv/synced\n")
        for tool in ("pnpm", "uv"):
            os.chmod(os.path.join(bin_dir, tool), 0o755)
        with open(os.path.join(self.svc, "sub", "pnpm-lock.yaml"), "w") as fh:
            fh.write("lock\n")
        with open(os.path.join(self.svc, ".gitignore"), "w") as fh:
            fh.write("node_modules/\n")
        git(self.svc, "add", "-A")
        git(self.svc, "commit", "-q", "-m", "lockfile")
        reviewed = git(self.svc, "rev-parse", "HEAD")
        git(self.svc, "commit", "-q", "--allow-empty", "-m", "later")
        os.makedirs(os.path.join(self.svc, "sub", "node_modules"))  # the checkout runs with deps here
        read = "cat node_modules/installed-at"
        # (name, rows, review head, FAKE_RC, extra setup, {check: (result, text in tail or reason)}, installs)
        cases = [
            ("installed at the pin, for each row", [row("a", read + "; echo spoilt > node_modules/installed-at"), row("b", read)], reviewed, "0", None,
             {"a": ("pass", reviewed), "b": ("pass", reviewed)}, 2),
            ("installed with the row's env", [row("a", "cat node_modules/env", env="NODE_ENV=test")], reviewed,
             "0", None, {"a": ("pass", "test")}, 1),
            ("each row its own env", [row("a", "cat node_modules/env", env="NODE_ENV=test"),
                                                        row("b", "cat node_modules/env", env="NODE_ENV=production"),
                                                        row("c", "cat node_modules/env", env="NODE_ENV=test")],
             reviewed, "0", None, {"a": ("pass", "test"), "b": ("pass", "production"), "c": ("pass", "test")}, 3),
            ("row outside the dep dir installs nothing", [row("root", "true", d=".")], reviewed, "0", None,
             {"root": ("pass", "")}, 0),
            ("install fails: not run", [row("a", read)], reviewed, "1", None,
             {"a": ("inconclusive", "exited 1")}, 1),
            ("checkout at the head: a copy of its own too", [row("a", read)], None, "0", None,
             {"a": ("pass", "")}, 1),
            ("no installer for the lockfile", [row("a", "true")], reviewed, "0", "yarn",
             {"a": ("inconclusive", "no installer for sub/yarn.lock")}, 0),
        ]
        for name, rows, head, rc, setup, want, installs in cases:
            with self.subTest(case=name):
                if os.path.exists(calls):
                    os.remove(calls)
                at = reviewed
                if setup == "yarn":
                    os.rename(os.path.join(self.svc, "sub", "pnpm-lock.yaml"), os.path.join(self.svc, "sub", "yarn.lock"))
                    git(self.svc, "add", "-A")
                    git(self.svc, "commit", "-q", "-m", "yarn")
                    at = git(self.svc, "rev-parse", "HEAD")
                    git(self.svc, "commit", "-q", "--allow-empty", "-m", "later still")
                table = self.env.table(rows)
                self.review_log(table, at if head else git(self.svc, "rev-parse", "HEAD"))
                env = dict(os.environ, PATH=bin_dir + os.pathsep + os.environ["PATH"], FAKE_RC=rc)
                run("verify-run.py", "run", "--table", table, "--log", self.env.priv_log, "--projects",
                    self.env.projects, "--owner", "5.1", env=env)
                for cid, (result, text) in want.items():
                    rec = self.pending(cid)
                    self.assertEqual(rec["result"], result, rec["reason"])
                    self.assertIn(text, rec["output_tail"] if result == "pass" else rec["reason"])
                n = len(open(calls).read().splitlines()) if os.path.exists(calls) else 0
                self.assertEqual(n, installs)
                if installs and rc == "0":
                    self.assertEqual(self.pending("a")["pin"]["installed"], ["sub: pnpm install"])
                    self.assertIs(self.pending("a")["dirty"], False)
                self.assertFalse(os.path.exists(os.path.join(self.svc, "sub", "node_modules", "installed-at")),
                                 "installed into the checkout, not the worktree")
                self.assertEqual(self.worktrees(), 1)


    def test_node_and_python_side_by_side_both_install(self):
        # pnpm-lock.yaml and uv.lock in one dir: each kind installs (review r3-03)
        bin_dir = os.path.join(self.env.tmp.name, "bin")
        os.makedirs(bin_dir)
        for tool, made in (("pnpm", "node_modules"), ("uv", ".venv")):
            with open(os.path.join(bin_dir, tool), "w") as fh:
                fh.write(f"#!/bin/sh\nmkdir -p {made}\ntouch {made}/done\n")
            os.chmod(os.path.join(bin_dir, tool), 0o755)
        for f in ("pnpm-lock.yaml", "uv.lock"):
            with open(os.path.join(self.svc, "sub", f), "w") as fh:
                fh.write("x\n")
        with open(os.path.join(self.svc, ".gitignore"), "w") as fh:
            fh.write("node_modules/\n.venv/\n")
        git(self.svc, "add", "-A")
        git(self.svc, "commit", "-q", "-m", "locks")
        reviewed = git(self.svc, "rev-parse", "HEAD")
        git(self.svc, "commit", "-q", "--allow-empty", "-m", "later")
        for d in ("node_modules", ".venv"):
            os.makedirs(os.path.join(self.svc, "sub", d))
        table = self.env.table([row("both", "test -f node_modules/done && test -f .venv/done")])
        self.review_log(table, reviewed)
        env = dict(os.environ, PATH=bin_dir + os.pathsep + os.environ["PATH"])
        p = run("verify-run.py", "run", "--table", table, "--log", self.env.priv_log, "--projects",
                self.env.projects, "--owner", "5.1", env=env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(sorted(self.pending("both")["pin"]["installed"]), ["sub: pnpm install", "sub: uv sync"])


class TestQueue(_heavy.Case):
    """§4.3b, with the real heavy.py: "box" is a second machine behind a stand-in ssh."""

    def setUp(self):
        super().setUp()
        self.v = Env()
        self.addCleanup(self.v.close)
        self.svc = os.path.join(self.v.projects, "svc")

    def argv(self, rows):
        return [sys.executable, script("verify-run.py"), "run", "--table", self.v.table(rows), "--log", self.v.priv_log,
                "--projects", self.v.projects, "--owner", "5.1"]

    def go_(self, rows, **env):
        p = subprocess.run(self.argv(rows), env={**self.env, **env}, capture_output=True, text=True, timeout=120)
        self.said = p.stdout + p.stderr
        return {r["check_id"]: r for r in self.v.records()}

    def test_which_rows_go(self):
        with open(os.path.join(self.svc, "sub", "f.txt"), "w") as fh:
            fh.write("nobody committed this\n")
        with open(os.path.join(os.path.dirname(self.v.table([])), "closeout-prep.md"), "w") as fh:
            fh.write(f"- base: 5.1 svc {self.v.svc_sha}\n")
        got = self.go_([row("long", "cat f.txt; git rev-list --count $VERIFY_BASE..HEAD; echo $MODE", timeout="300", env="MODE=ci"),
                        row("short", "cat f.txt"), row("product", "true", cls="A", timeout="300"),
                        row("home", "ls ~/ >/dev/null", timeout="300"), row("server", "true || curl localhost:1", timeout="300"),
                        row("told", "true", timeout="300", env="VERIFY_HERE=1")])
        self.assertEqual({c for c, r in got.items() if r["job"]}, {"long"}, self.said)
        self.assertEqual({r["result"] for r in got.values()}, {"pass"}, self.said)
        long = got["long"]
        self.assertEqual((long["machine"], long["output_tail"], long["rung_reached"]), ("box", "x\n0\nci", 4))
        self.assertEqual(long["ran_at"], self.v.svc_sha)
        self.assertNotIn(got["short"]["machine"], ("box", None))

    def test_a_row_here_never_changes_what_a_queued_row_gets(self):
        got = self.go_([row("spoil", "echo changed > f.txt"), row("after", "cat f.txt", timeout="300")])
        self.assertEqual(got["after"]["output_tail"], "x", self.said)

    def test_what_an_earlier_job_left_is_gone(self):
        self.put(self.svc + "/.gitignore", "dist/\n")
        git(self.svc, "add", "-A"), git(self.svc, "commit", "-qm", "ignore")
        git(self.svc, "remote", "add", "origin", "git@github.com:acme/svc.git")               # one folder per repo, by its origin
        got = self.go_([row(c, "pwd; test -e ../dist && echo STALE; mkdir ../dist", timeout="300") for c in ("one", "two")])
        self.assertEqual(got["one"]["output_tail"], got["two"]["output_tail"], "the same folder, and nothing stale: " + self.said)
        self.assertEqual({r["result"] for r in got.values()}, {"pass"}, self.said)

    def test_the_result_is_the_commands_own(self):
        got = self.go_([row(f"e{n}", f"exit {n}", timeout="300") for n in (1, 3, 75, 127)])
        self.assertEqual([(r["result"], r["exit_code"]) for r in got.values()],
                         [("fail", 1), ("verified-unreachable", 3), ("fail", 75), ("inconclusive", 127)], self.said)

    def test_a_queue_failure_is_inconclusive(self):
        p = subprocess.Popen(self.argv([row("cut", f"touch {self.t}/began; sleep 60", timeout="300")]), env=self.env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.until(lambda: os.path.exists(self.t + "/began"))
        self.run_("cancel", self.records()[0]["id"])
        p.communicate(timeout=60)
        with open(self.t + "/heavy.toml", "w") as fh:
            fh.write("not toml [")
        got = {**{r["check_id"]: r for r in self.v.records()}, **self.go_([row("never", "true", timeout="300")])}
        for cid, why in (("cut", "cancelled"), ("never", "heavy.toml")):
            r = got[cid]
            self.assertEqual((r["result"], r["exit_code"], r["rung_reached"]), ("inconclusive", None, 0), r)
            self.assertEqual((bool(r["ran_at"]), bool(r["machine"])), (cid == "cut",) * 2, "never started: ran nowhere")
            self.assertIn("the queue failed, not the check", r["reason"])
            self.assertIn(why, r["reason"])

    def test_other_code_or_no_disk_is_inconclusive_too(self):
        mod = load("verify-run.py")
        table = self.v.table([row("a", "true", timeout="300"), row("b", "true")])
        args = ["run", "--table", table, "--log", self.v.priv_log, "--projects", self.v.projects, "--owner", "5.1"]
        real = mod.through_queue
        for name, fake, why in (("other commit", lambda r, c, i, h: real(r, c, i, "f" * 40), "not ffffffffff"),
                                ("no disk", mock.Mock(side_effect=PermissionError("no room")), "no room")):
            with self.subTest(name), mock.patch.dict(os.environ, self.env), mock.patch.object(mod.heavy, "CONFIG", self.t + "/heavy.toml"), \
                    mock.patch.object(mod, "through_queue", fake), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                mod.main(args)
            last = {r["check_id"]: r for r in self.v.records()}
            self.assertEqual([last[c]["result"] for c in "ab"], ["inconclusive", "pass"])
            self.assertIn(why, last["a"]["reason"])

    def test_deps_install_inside_the_job(self):
        self.put(self.t + "/bin/pnpm", f"#!/bin/sh\npwd >> {self.t}/calls\nmkdir -p node_modules; echo here > node_modules/x\n[ x$CI_FLAG != xslow ] || exec sleep 60\nexit ${{CI_FLAG:-0}}\n")
        os.chmod(self.t + "/bin/pnpm", 0o755)
        self.put(self.svc + "/pnpm-lock.yaml", "lock\n"), self.put(self.svc + "/.gitignore", "node_modules/\n")
        git(self.svc, "add", "-A"), git(self.svc, "commit", "-qm", "lock")
        os.makedirs(self.svc + "/node_modules")
        for flag, want in (("0", ("pass", "here")), ("1", ("inconclusive", ""))):
            with self.subTest(exit=flag):
                r = self.go_([row("deps", "cat ../node_modules/x", timeout="300")], CI_FLAG=flag)["deps"]
                self.assertEqual((r["result"], want[1] in r["output_tail"]), (want[0], True), r)
                self.assertEqual((r["rung_reached"], bool(r["machine"]), bool(r["ran_at"])), (4, True, True) if flag == "0" else (0, False, False), r)
        os.remove(self.t + "/calls")
        p = subprocess.Popen(self.argv([row("slow", "true", timeout="300")]), env={**self.env, "CI_FLAG": "slow"},
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.until(lambda: os.path.exists(self.t + "/calls"))
        self.run_("cancel", self.records()[-1]["id"])
        p.communicate(timeout=60)
        r = {r["check_id"]: r for r in self.v.records()}["slow"]
        self.assertEqual((r["result"], r["rung_reached"], r["machine"], r["ran_at"]), ("inconclusive", 0, None, None), r)
        self.assertTrue(all(x.startswith(os.path.realpath(self.box)) for x in self.text(self.t + "/calls").split()))


class TestReadBack(RunnerTest):
    def test_write_that_did_not_land_exits_3(self):
        mod = load("verify-run.py")
        lib = mod.vl
        saved = lib._tail
        lib._tail = lambda path, n: []
        out, err = io.StringIO(), io.StringIO()
        try:
            with redirect_stdout(out), redirect_stderr(err):
                code = mod.main(["run", "--table", self.env.table([row("ok", "true")]), "--log",
                                 self.env.priv_log, "--projects", self.env.projects, "--owner", "5.1"])
        finally:
            lib._tail = saved
        self.assertEqual(code, 3)
        self.assertIn("write did not land", err.getvalue())


class TestJudgeAndFinalize(RunnerTest):
    def start(self, rows):
        p = self.env.run(rows)
        return p.stdout.split("run_id: ")[1].split()[0]

    def judge(self, run_id, items, line="codex gpt-test"):
        path = os.path.join(self.env.tmp.name, "judge.json")
        with open(path, "w") as fh:
            json.dump(items, fh)
        return run("verify-run.py", "judged", "--log", self.env.priv_log, "--run-id", run_id,
                   "--judge", line, "--input", path)

    def finalize(self, run_id, *extra):
        return run("verify-run.py", "finalize", "--log", self.env.priv_log, "--run-id", run_id, *extra)

    def final(self):
        return [r for r in self.env.records() if r["run_state"] == "final"][-1]

    def v(self, cid, verdict, rung=4):
        return {"check_id": cid, "verdict": verdict, "rung_reached": rung, "reason": f"judge says {verdict}"}

    def test_authority_rule(self):
        rid = self.start([row("up", "true"), row("down", "exit 1"), row("jr", "judge", rung="2"),
                          row("keep", "true")])
        j = self.judge(rid, [self.v("up", "fail"), self.v("down", "pass"), self.v("jr", "pass", 2),
                             self.v("keep", "pass", 3)])
        self.assertEqual(j.returncode, 0, j.stderr)
        f = self.finalize(rid)
        self.assertEqual(f.returncode, 1)
        res = self.final()["results"]
        self.assertEqual(res["up"]["result"], "fail")          # judge downgrades a runner pass
        self.assertEqual(res["down"]["result"], "fail")        # judge cannot upgrade a runner fail
        self.assertEqual(res["jr"]["result"], "pass")          # judge row takes the judge verdict
        self.assertEqual((res["keep"]["result"], res["keep"]["rung_reached"]), ("pass", 3))  # lower rung
        self.assertEqual(self.final()["judge"], "codex gpt-test")
        self.assertEqual(len([r for r in self.env.records() if r["run_state"] == "final"]), 1)

    def test_no_judge(self):
        rid = self.start([row("ok", "true"), row("jr", "judge", rung="2")])
        refused = self.finalize(rid)
        self.assertEqual(refused.returncode, 3)
        self.assertIn("no judge verdicts", refused.stderr)
        f = self.finalize(rid, "--judge", "none codex not installed")
        res = self.final()["results"]
        self.assertEqual(res["ok"]["result"], "pass")          # runner result stands
        self.assertEqual(res["jr"]["result"], "inconclusive")  # judge row cannot pass without a judge
        self.assertEqual(f.returncode, 1)

    def test_none_judge_cannot_record_verdicts(self):
        rid = self.start([row("jr", "judge", rung="2")])
        before = len(self.env.records())
        j = self.judge(rid, [self.v("jr", "pass", 2)], line="none unavailable")
        self.assertEqual(j.returncode, 3)
        self.assertIn("a `none` judge cannot record verdicts", j.stderr)
        self.assertEqual(len(self.env.records()), before)

    def test_malformed_judge_output_writes_nothing(self):
        rid = self.start([row("ok", "true")])
        before = len(self.env.records())
        for items in ([{"check_id": "ok", "verdict": "great", "rung_reached": 4, "reason": "x"}],
                      [{"check_id": "zzz", "verdict": "pass", "rung_reached": 4, "reason": "x"}],
                      [{"check_id": "ok", "verdict": "pass", "rung_reached": 4, "reason": ""}], []):
            with self.subTest(items=items):
                j = self.judge(rid, items)
                self.assertEqual(j.returncode, 3, j.stdout)
                self.assertIn("none malformed judge output", j.stderr)
        self.assertEqual(len(self.env.records()), before)

    def test_double_finalize_refused(self):
        rid = self.start([row("ok", "true")])
        self.assertEqual(self.finalize(rid, "--judge", "none skipped").returncode, 0)
        again = self.finalize(rid, "--judge", "none skipped")
        self.assertEqual(again.returncode, 3)
        self.assertIn("already final", again.stderr)

    def test_malformed_judge_line_is_usage(self):
        rid = self.start([row("ok", "true")])
        self.assertEqual(self.finalize(rid, "--judge", "codex").returncode, 2)


class TestTable(RunnerTest):
    def test_malformed_tables(self):
        cases = [
            ("unescaped pipe", row("ok", "true").replace("`true`", "echo a | cat"), "unescaped"),
            ("empty cell", row("ok", "true").replace("| ev |", "|  |"), "`evidence`"),
            ("bad class", row("ok", "true", cls="C"), "`class`"),
            ("bad unreachable_ok", row("ok", "true", ok="yes"), "`unreachable_ok`"),
            ("duplicate id", row("ok", "true") + row("ok", "false"), "unique check_id"),
        ]
        for name, rows, needle in cases:
            with self.subTest(case=name):
                p = self.env.run([rows])
                self.assertEqual(p.returncode, 3, p.stdout + p.stderr)
                self.assertIn(needle, p.stderr)
                self.assertIn("cause    · code", p.stderr)


if __name__ == "__main__":
    unittest.main()
