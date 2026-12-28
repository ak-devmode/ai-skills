"""A scope's declared private evidence home (templates/verify-contracts.md §7.4), end to end.

Approach: a public scope repo and a private docs repo under a fake projects root, with rows the
public repo may not hold (class A, and class B about another repo). Everything runs through the
real scripts as /verify calls them — log-path, run, prepare, record, finalize, report, gate — and
is judged by where files land and what the gate says.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from _helpers import SCRIPTS, run

sys.path.insert(0, SCRIPTS)
import verify_lib as vl  # noqa: E402

JUDGE = "verify/scripts/judge.py"
HEADER = ("| check_id | deliverable | owner | class | check | repo | dir | env | timeout | rung "
          "| unreachable_ok | evidence |\n|---|---|---|---|---|---|---|---|---|---|---|---|\n")
PRIVATE_ROWS = ("| live | live check | 9.1 | A | `echo SECRET-OUTPUT` | svc | . | - | - | 5 | no | ev |\n"
                "| jr | landed | 9.1 | B | judge | svc | . | - | - | 2 | no | ev |\n")
OWN_ROWS = ("| own | own content | 9.1 | B | `echo SECRET-OUTPUT` | pub | . | - | - | 4 | no | ev |\n"
            "| jr | landed | 9.1 | B | judge | pub | . | - | - | 2 | no | ev |\n")
HOME = "docs/verify-evidence/pub/9-x"
SUMMARY_FIELDS = {"run_id", "unit", "check_id", "class", "rung_required", "rung_reached", "result", "judge",
                  "ts", "sha"}


def git(path, *args):
    return subprocess.run(["git", "-C", path, "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


def read(path):
    with open(path) as fh:
        return fh.read()


def tree(root):
    return sorted(os.path.join(d, f) for d, _, fs in os.walk(root) for f in fs if ".git" not in d)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.projects = os.path.join(os.path.realpath(self.tmp.name), "projects")
        for name, origin in (("svc", "acme/svc"), ("docs", "acme/docs"), ("pub", "ak-devmode/ai-skills")):
            path = os.path.join(self.projects, name)
            os.makedirs(path)
            git(path, "init", "-q", "-b", "main")
            git(path, "remote", "add", "origin", f"git@github.com:{origin}.git")
            git(path, "commit", "-q", "--allow-empty", "-m", "base")
        self.scope = os.path.join(self.projects, "pub", "plans", "9-x")
        self.artifacts = os.path.join(self.scope, "artifacts")
        self.home = os.path.join(self.projects, HOME)
        self.table = os.path.join(self.scope, "finish-conditions.md")
        os.makedirs(self.artifacts)
        with open(os.path.join(self.scope, "scope.md"), "w") as fh:
            fh.write("# scope\n")
        with open(os.path.join(self.scope, "closeout-prep.md"), "w") as fh:
            fh.write("## Phase 1: x\n\n" + "".join(
                f"- base: 9.1 {r} {git(os.path.join(self.projects, r), 'rev-parse', 'HEAD')}\n" for r in ("svc", "pub")))
        for r in ("svc", "pub"):
            git(os.path.join(self.projects, r), "commit", "-q", "--allow-empty", "-m", "work")
        self.env = dict(os.environ, VERIFY_PROJECTS=self.projects)

    def write_table(self, rows, *evidence):
        with open(self.table, "w") as fh:
            fh.write("# t\n\n**Schema version:** verify/1\n**Revision:** 1\n"
                     + "".join(f"**Evidence:** {e}\n" for e in evidence) + f"\n{HEADER}{rows}")

    def sh(self, *args):
        return run(*args, env=self.env, cwd=self.tmp.name)

    def log_path(self):
        return self.sh("verify-run.py", "log-path", "--scope", self.scope, "--unit", "9.1")

    def start(self, log):
        return self.sh("verify-run.py", "run", "--table", self.table, "--log", log, "--owner", "9.1")

    def gate(self, *extra):
        return self.sh("verdict-gate.py", "--scope", self.scope, "--unit", "9.1", *extra)

    def verify(self, levers=()):
        """The whole /verify chain, taking the log from log-path. Returns (log, run id, report call)."""
        p = self.log_path()
        self.assertEqual(p.returncode, 0, p.stderr)
        log = p.stdout.strip()
        p = self.start(log)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        rid = p.stdout.split("run_id: ")[1].split()[0]
        unit = ("--scope", self.scope, "--unit", "9.1", "--run-id", rid)
        p = self.sh(JUDGE, "prepare", *unit, "--out-dir", os.path.join(self.tmp.name, "work"))
        self.assertEqual(p.returncode, 0, p.stderr)
        with open(p.stdout.split("prompt: ")[1].split()[0]) as fh:
            self.assertIn(log, fh.read())  # the judge is sent to the real log
        with open(log) as fh:
            ids = [r["check_id"] for r in map(json.loads, fh) if (r["run_id"], r["run_state"]) == (rid, "pending")]
        answer = os.path.join(self.tmp.name, "answer.json")
        with open(answer, "w") as fh:
            json.dump({"verdicts": [{"check_id": c, "verdict": "pass", "rung_reached": 5, "reason": "SECRET-REASON"}
                                    for c in ids],
                       "findings": [], "nit_checks": [], "lever_candidates": list(levers), "feature_map": "n/a"}, fh)
        p = self.sh(JUDGE, "record", *unit, "--judge", "codex gpt-test", "--input", answer)
        self.assertEqual(p.returncode, 0, p.stderr)
        p = self.sh("verify-run.py", "finalize", "--log", log, "--run-id", rid, "--table", self.table)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return log, rid, self.sh(JUDGE, "report", *unit)

    def assert_landed(self, directory, log, rid):
        self.assertEqual(os.path.realpath(log), os.path.join(directory, "verify-9.1.jsonl"))
        self.assertLessEqual({"verify-9.1.jsonl", f"verify-9.1-judge-{rid}.json", "verify-9.1-report.md"},
                             set(os.listdir(directory)))


class TestUndeclared(Base):
    def test_everything_stays_in_artifacts_and_there_is_no_summary(self):
        self.write_table(OWN_ROWS)
        log, rid, _ = self.verify()
        self.assert_landed(self.artifacts, log, rid)
        self.assertEqual(len(os.listdir(self.artifacts)), 3)
        with open(log) as fh:
            self.assertNotIn("evidence_home", fh.read())
        doc = json.loads(self.gate("--json", "--blocking").stdout)
        self.assertIn("pass   own", "\n".join(doc["report"]))
        self.assertNotIn("evidence-home", [b["id"] for b in doc["blocks"]])

    def test_private_rows_are_still_refused(self):
        self.write_table(PRIVATE_ROWS)
        p = self.start(self.log_path().stdout.strip())
        self.assertEqual(p.returncode, 1)
        self.assertIn("class-A evidence for `live` refused", p.stderr)
        self.assertEqual(os.listdir(self.artifacts), [])


class TestDeclared(Base):
    def test_evidence_lands_privately_and_the_gate_reads_it(self):
        self.write_table(PRIVATE_ROWS, HOME)
        log, rid, report = self.verify()
        self.assert_landed(self.home, log, rid)
        self.assertIn(os.path.join(self.home, "verify-9.1-report.md"), report.stdout)
        doc = json.loads(self.gate("--json", "--blocking").stdout)
        lines = "\n".join(doc["report"])
        self.assertIn("pass   live", lines)
        self.assertIn("pass   jr", lines)

    def test_the_public_repo_gets_only_the_summary_fields(self):
        self.write_table(PRIVATE_ROWS, HOME)
        self.verify()
        self.assertEqual(os.listdir(self.artifacts), ["verify-9.1-summary.jsonl"])
        with open(os.path.join(self.artifacts, "verify-9.1-summary.jsonl")) as fh:
            text = fh.read()
        recs = [json.loads(x) for x in text.splitlines()]
        self.assertEqual([(r["check_id"], r["class"], r["result"]) for r in recs],
                         [("live", "A", "pass"), ("jr", "B", "pass")])
        for r in recs:
            self.assertEqual(set(r), SUMMARY_FIELDS)
        self.assertNotIn("SECRET", text)

    def test_advisory_marker_names_the_real_report(self):
        self.write_table(PRIVATE_ROWS, HOME)
        self.verify()
        with open(self.table, "a") as fh:  # a row with no verdict, so the gate blocks
            fh.write("| new | later | 9.1 | B | `true` | svc | . | - | - | 4 | no | ev |\n")
        self.assertIn(f"see {HOME}/verify-9.1-report.md", self.gate("--advisory").stdout)

    def test_finalize_without_the_table_writes_no_final(self):
        self.write_table(PRIVATE_ROWS, HOME)
        log = self.log_path().stdout.strip()
        rid = self.start(log).stdout.split("run_id: ")[1].split()[0]
        p = self.sh("verify-run.py", "finalize", "--log", log, "--run-id", rid, "--judge", "none test")
        self.assertEqual(p.returncode, 3)
        self.assertIn("public summary", p.stderr)
        with open(log) as fh:
            self.assertNotIn('"run_state": "final"', fh.read())

    def test_run_refuses_a_log_outside_the_home(self):
        self.write_table(OWN_ROWS, HOME)
        p = self.start(os.path.join(self.artifacts, "verify-9.1.jsonl"))
        self.assertEqual(p.returncode, 3)
        self.assertIn("[BLOCK]", p.stderr)
        self.assertEqual(os.listdir(self.artifacts), [])

    def test_missing_home_blocks_on_read(self):
        self.write_table(PRIVATE_ROWS, HOME)
        p = self.gate("--json", "--blocking")
        self.assertEqual(p.returncode, 1)
        self.assertIn("evidence-home", [b["id"] for b in json.loads(p.stdout)["blocks"]])
        todo = os.path.join(self.tmp.name, "TO-DO.md")
        open(todo, "w").close()
        p = self.sh("lever-candidates.py", "--scope", self.scope, "--todo", todo)
        self.assertEqual(p.returncode, 3, p.stdout)
        self.assertIn("evidence home does not exist", p.stderr)

    def test_lever_candidates_read_the_home(self):
        self.write_table(PRIVATE_ROWS, HOME)
        _, rid, _ = self.verify()
        todo = os.path.join(self.tmp.name, "TO-DO.md")
        open(todo, "w").close()
        self.assertEqual(self.sh("lever-candidates.py", "--scope", self.scope, "--todo", todo).returncode, 0)
        os.remove(os.path.join(self.home, f"verify-9.1-judge-{rid}.json"))
        p = self.sh("lever-candidates.py", "--scope", self.scope, "--todo", todo)
        self.assertIn(f"judge output for run {rid} is missing", p.stderr)


class TestLeverText(Base):
    """Gap, lever and lever_id are judge text: the project's private TO-DO.md, and nothing public."""
    LEVER = {"lever_id": "secret-tenant-probe", "check_id": "live", "gap": "SECRET-GAP https://x.internal",
             "lever": "SECRET-LEVER"}

    def setUp(self):
        super().setUp()
        self.write_table(PRIVATE_ROWS, HOME)
        self.todo = os.path.join(self.projects, "pub", "plans", "TO-DO.md")
        self.private = os.path.join(os.path.dirname(self.home), "TO-DO.md")
        with open(self.todo, "w") as fh:
            fh.write("# TO-DO\n\n- [ ] unrelated\n")

    def lc(self, *extra):
        return self.sh("lever-candidates.py", "--scope", self.scope, "--todo", self.todo, *extra)

    def test_items_go_to_the_home_and_nothing_to_the_public_repo(self):
        before = read(self.todo)
        _, rid, _ = self.verify([self.LEVER])
        files = tree(os.path.join(self.projects, "pub"))
        p = self.lc()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn(f"private items: {self.private}", p.stdout)
        private = read(self.private)
        self.assertIn("- [ ] **`secret-tenant-probe`** — SECRET-LEVER · gap: SECRET-GAP", private)
        self.assertIn(f"      Sighting: pub/9-x · run {rid} · ", private)
        self.lc()  # a rerun changes nothing
        self.assertEqual(read(self.private), private)
        self.assertEqual(read(self.todo), before)
        self.assertEqual(tree(os.path.join(self.projects, "pub")), files)

    def test_a_second_scope_of_the_project_is_a_second_sighting(self):
        self.verify([self.LEVER])
        self.assertNotIn("SECOND SIGHTING", self.lc().stdout)
        other = os.path.join(os.path.dirname(self.scope), "10-y")
        shutil.copytree(self.scope, other, ignore=shutil.ignore_patterns("artifacts"))
        self.scope, self.table = other, os.path.join(other, "finish-conditions.md")
        self.write_table(PRIVATE_ROWS, os.path.join(os.path.dirname(HOME), "10-y"))
        self.verify([self.LEVER])
        p = self.lc()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("SECOND SIGHTING: secret-tenant-probe", p.stdout)
        private = read(self.private)
        self.assertEqual(private.count("**`secret-tenant-probe`**"), 1)
        self.assertIn("Sighting: pub/9-x", private)
        self.assertIn("Sighting: pub/10-y", private)

    def test_a_failed_check_goes_to_the_private_todo(self):
        self.verify()  # no lever named: the failed check alone
        before = read(self.todo)
        p = self.lc("--failed", "live", "9.1", "SECRET-REASON")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("## pub/9-x\n\n- [ ] verify failed: live (9.1) — SECRET-REASON\n", read(self.private))
        self.assertNotIn("## Lever candidates", read(self.private))
        self.assertEqual(read(self.todo), before)

    def test_an_unwritable_todo_is_a_diagnosed_error(self):
        self.verify([self.LEVER])
        with open(self.private, "w") as fh:
            fh.write("# TO-DO\n")
        os.chmod(self.private, 0o444)
        p = self.lc()
        self.assertEqual(p.returncode, 3, p.stderr)
        self.assertIn("did not land", p.stderr)

    def test_dry_run_writes_neither_file(self):
        self.verify([self.LEVER])
        before = read(self.todo)
        self.assertEqual(self.lc("--dry-run").returncode, 0)
        self.assertEqual(read(self.todo), before)
        self.assertFalse(os.path.exists(self.private))


class TestRealDestination(Base):
    """A file in the home that is a symlink out of it is judged by its target, before any write."""

    def setUp(self):
        super().setUp()
        self.write_table(PRIVATE_ROWS, HOME)
        os.makedirs(self.home)
        outside = os.path.join(self.tmp.name, "outside")
        os.makedirs(outside)
        self.targets = {"in public repo": os.path.join(self.projects, "pub", "leak"),
                        "outside any git repo": os.path.join(os.path.realpath(outside), "leak")}

    def each_target(self, name):
        link = os.path.join(os.path.dirname(self.home) if name == "TO-DO.md" else self.home, name)
        for why, target in self.targets.items():
            with self.subTest(name=name, why=why):
                os.symlink(target, link)
                yield why, target
                self.assertFalse(os.path.exists(target))
                os.remove(link)

    def assert_refused(self, p, why):
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)
        self.assertIn("[BLOCK]", p.stderr)
        self.assertIn(why, p.stderr)

    def test_todo(self):
        self.verify([TestLeverText.LEVER])
        for why, _ in self.each_target("TO-DO.md"):
            self.assert_refused(self.sh("lever-candidates.py", "--scope", self.scope, "--todo",
                                        os.path.join(self.tmp.name, "t.md")), why)

    def test_log_at_run(self):
        self.write_table(OWN_ROWS, HOME)  # class B on the public repo's own content: still evidence text
        for why, _ in self.each_target("verify-9.1.jsonl"):
            self.assert_refused(self.start(os.path.join(self.home, "verify-9.1.jsonl")), why)

    def test_judge_answer_and_report(self):
        log, rid, _ = self.verify()
        unit = ("--scope", self.scope, "--unit", "9.1", "--run-id", rid)
        for name, args in ((f"verify-9.1-judge-{rid}.json",
                            ("record", *unit, "--judge", "codex gpt-test", "--input",
                             os.path.join(self.tmp.name, "answer.json"))),
                           ("verify-9.1-report.md", ("report", *unit))):
            os.remove(os.path.join(self.home, name))
            for why, _ in self.each_target(name):
                self.assert_refused(self.sh(JUDGE, *args), why)

    def test_log_path_refuses_what_closeout_writes_by_hand(self):
        for why, _ in self.each_target("feature-map-handoff-9.1.md"):
            self.assert_refused(self.log_path(), why)

    def test_judge_prompt_and_retry(self):
        log, rid, _ = self.verify()
        unit = ("--scope", self.scope, "--unit", "9.1", "--run-id", rid)
        public = os.path.join(self.projects, "pub", "work")
        self.assert_refused(self.sh(JUDGE, "prepare", *unit, "--out-dir", public), "in public repo")
        self.assertFalse(os.path.exists(public))
        rid = self.start(log).stdout.split("run_id: ")[1].split()[0]
        os.makedirs(public)
        prompt, bad = os.path.join(public, "p.md"), os.path.join(self.tmp.name, "bad.json")
        for path, text in ((prompt, "x"), (bad, "{}")):
            with open(path, "w") as fh:
                fh.write(text)
        self.assert_refused(self.sh(JUDGE, "record", "--scope", self.scope, "--unit", "9.1", "--run-id", rid,
                                    "--judge", "codex gpt-test", "--input", bad, "--prompt", prompt), "in public repo")
        self.assertEqual(os.listdir(public), ["p.md"])

    def test_a_git_failure_is_not_the_absence_of_a_repo(self):
        log, rid, _ = self.verify()  # its prompt went to a plain directory outside git
        unit = ("--scope", self.scope, "--unit", "9.1", "--run-id", rid)
        rid = self.start(log).stdout.split("run_id: ")[1].split()[0]
        bad = os.path.join(self.tmp.name, "bad.json")
        with open(bad, "w") as fh:
            fh.write("{}")
        config, lost = (os.path.join(self.tmp.name, n) for n in ("config", "lost"))
        for path in (config, lost):
            os.makedirs(path)
            with open(os.path.join(path, "p.md"), "w") as fh:
                fh.write("x")
        git(config, "init", "-q")
        with open(os.path.join(config, ".git", "config"), "w") as fh:
            fh.write("[broken\n")
        with open(os.path.join(lost, ".git"), "w") as fh:  # a worktree whose gitdir is gone
            fh.write("gitdir: /nonexistent/gitdir\n")
        for path in (config, lost):
            with self.subTest(path=path):
                why = "git could not tell which repo"
                self.assert_refused(self.sh(JUDGE, "prepare", *unit, "--out-dir", path), why)
                self.assert_refused(self.sh(JUDGE, "record", "--scope", self.scope, "--unit", "9.1", "--run-id", rid,
                                            "--judge", "codex gpt-test", "--input", bad, "--prompt",
                                            os.path.join(path, "p.md")), why)
                self.assertEqual(sorted(os.listdir(path)), [".git", "p.md"])
                with self.assertRaises(vl.ContractError):  # the evidence destination itself
                    vl.private_file(os.path.join(path, "x"), "t")
        with mock.patch.dict(os.environ, PATH="/nonexistent"), self.assertRaises(vl.ContractError):
            vl.destination(bad)  # no git at all

    def test_a_link_inside_the_private_repo_is_fine(self):
        os.symlink(os.path.join(self.projects, "docs", "real.jsonl"), os.path.join(self.home, "verify-9.1.jsonl"))
        self.verify()
        self.assertIn('"final"', read(os.path.join(self.projects, "docs", "real.jsonl")))


class TestRecheckBeforeAppend(Base):
    """`judged` and `finalize` look at the destination again: it was private when the run started."""

    def begin(self, *evidence):
        self.write_table(PRIVATE_ROWS, *evidence)
        log = self.log_path().stdout.strip() if evidence else os.path.join(self.projects, "docs", "verify-9.1.jsonl")
        rid = self.start(log).stdout.split("run_id: ")[1].split()[0]
        verdicts = os.path.join(self.tmp.name, "v.json")
        with open(verdicts, "w") as fh:
            json.dump([{"check_id": "jr", "verdict": "pass", "rung_reached": 5, "reason": "SECRET"}], fh)
        return log, {"judged": ("--judge", "codex gpt-test", "--input", verdicts),
                     "finalize": ("--judge", "none test", "--table", self.table)}, rid

    def assert_nothing_appended(self, log, calls, rid, why):
        before = read(log)
        for cmd, extra in calls.items():
            p = self.sh("verify-run.py", cmd, "--log", log, "--run-id", rid, *extra)
            self.assertEqual(p.returncode, 3, f"{cmd}: {p.stdout}{p.stderr}")
            self.assertIn(why, p.stderr, cmd)
        self.assertEqual(read(log), before)
        self.assertEqual(os.listdir(self.artifacts), [])

    def test_the_repo_is_no_longer_private(self):
        docs = os.path.join(self.projects, "docs")
        for evidence in ((HOME,), ()):  # a declared home, and class A in an undeclared scope's log
            for url, why in (("git@github.com:ak-devmode/ai-skills.git", "in public repo"),
                             ("nonsense", "could not be resolved")):
                with self.subTest(evidence=evidence, url=url):
                    git(docs, "remote", "set-url", "origin", "git@github.com:acme/docs.git")
                    run_ = self.begin(*evidence)
                    git(docs, "remote", "set-url", "origin", url)
                    self.assert_nothing_appended(*run_, why)

    def test_the_log_became_a_link_into_the_public_repo(self):
        log, calls, rid = self.begin(HOME)
        target = os.path.join(self.projects, "pub", "moved.jsonl")
        os.rename(log, target)
        os.symlink(target, log)
        self.assert_nothing_appended(log, calls, rid, "in public repo")

    def test_a_copy_of_the_log_outside_the_home(self):
        log, calls, rid = self.begin(HOME)
        copy = os.path.join(self.projects, "docs", "verify-9.1.jsonl")
        with open(copy, "w") as fh:
            fh.write(read(log))
        self.assert_nothing_appended(copy, calls, rid, "not in the scope's declared evidence home")


class TestConcurrentWriters(Base):
    """Each read-merge-write holds its file's lock, so no writer drops another's lines."""
    N = 6

    def together(self, calls):
        ps = [subprocess.Popen([sys.executable, os.path.join(SCRIPTS, c[0]), *c[1:]], env=self.env,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for c in calls]
        return [(*p.communicate(timeout=60), p.returncode) for p in ps]

    def blocked_until_released(self, path, call):
        """Hold path's lock: the call must wait, then see what was written meanwhile."""
        with vl.locked(path):
            p = subprocess.Popen([sys.executable, os.path.join(SCRIPTS, call[0]), *call[1:]], env=self.env,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            with self.assertRaises(subprocess.TimeoutExpired):
                p.wait(timeout=3)
            with open(path, "a") as fh:
                fh.write('{"run_id": "other"}\n')
        out, err = p.communicate(timeout=60)
        self.assertIn('{"run_id": "other"}', read(path), out + err)
        self.assertFalse(os.path.exists(path + ".lock"))  # the lock is not in the repo
        return p.returncode, err

    def pending(self):
        self.write_table(PRIVATE_ROWS, HOME)
        log = self.log_path().stdout.strip()
        rid = self.start(log).stdout.split("run_id: ")[1].split()[0]
        return log, rid, ("verify-run.py", "finalize", "--log", log, "--run-id", rid, "--table", self.table,
                          "--judge", "none test")

    def test_finalizers_keep_each_others_summary_lines(self):
        runs = [self.pending() for _ in range(self.N)]
        for out, err, code in self.together([c for _, _, c in runs]):
            self.assertEqual(code, 1, out + err)  # `jr` was not judged
        got = [json.loads(x)["run_id"] for x in read(os.path.join(self.artifacts, "verify-9.1-summary.jsonl")).splitlines()]
        self.assertEqual(sorted(got), sorted([r for _, r, _ in runs] * 2))
        self.assertEqual(os.listdir(self.artifacts), ["verify-9.1-summary.jsonl"])  # no lock, no temp file

    def test_origin_made_public_while_waiting_for_the_lock(self):
        docs = os.path.join(self.projects, "docs")
        self.write_table(PRIVATE_ROWS, HOME)
        log, _, _ = self.verify([TestLeverText.LEVER])
        todo = os.path.join(os.path.dirname(self.home), "TO-DO.md")
        for path, call in ((todo, ("lever-candidates.py", "--scope", self.scope, "--todo", os.path.join(self.tmp.name, "t"))),
                           (log, ("verify-run.py", "run", "--table", self.table, "--log", log, "--owner", "9.1"))):
            with self.subTest(call=call[0]):
                git(docs, "remote", "set-url", "origin", "git@github.com:acme/docs.git")
                before = read(path) if os.path.exists(path) else None
                with vl.locked(path):
                    p = subprocess.Popen([sys.executable, os.path.join(SCRIPTS, call[0]), *call[1:]], env=self.env,
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                    with self.assertRaises(subprocess.TimeoutExpired):
                        p.wait(timeout=6)
                    git(docs, "remote", "set-url", "origin", "git@github.com:ak-devmode/ai-skills.git")
                _, err = p.communicate(timeout=60)
                self.assertEqual(p.returncode, 3, err)
                self.assertIn("in public repo", err)
                self.assertEqual(read(path) if os.path.exists(path) else None, before)

    def test_two_finalizers_of_one_run_write_one_final(self):
        log, _, call = self.pending()
        self.together([call] * self.N)
        self.assertEqual(read(log).count('"run_state": "final"'), 1)

    def test_the_summary_merge_waits_for_the_lock(self):
        summary = os.path.join(self.artifacts, "verify-9.1-summary.jsonl")
        _, rid, call = self.pending()
        code, err = self.blocked_until_released(summary, call)
        self.assertEqual(code, 1, err)
        self.assertEqual(read(summary).count(rid), 2)

    def test_the_todo_merge_waits_for_the_lock(self):
        for evidence in ((HOME,), ()):  # the private file and a public scope's
            with self.subTest(evidence=evidence):
                self.write_table(PRIVATE_ROWS if evidence else OWN_ROWS, *evidence)
                self.verify([dict(TestLeverText.LEVER, check_id="live" if evidence else "own")])
                todo = os.path.join(self.projects, "pub", "plans", "TO-DO.md")
                failed = ("--failed", "live", "9.1", "why")
                code, err = self.blocked_until_released(
                    os.path.join(os.path.dirname(self.home), "TO-DO.md") if evidence else todo,
                    ("lever-candidates.py", "--scope", self.scope, "--todo", todo, *failed))
                self.assertEqual(code, 0, err)


class TestSummaryRepair(Base):
    def test_a_failed_summary_write_is_repaired_by_finalizing_again(self):
        self.write_table(PRIVATE_ROWS, HOME)
        self.verify()  # an earlier run, whose lines must survive the repair
        summary = os.path.join(self.artifacts, "verify-9.1-summary.jsonl")
        with open(summary) as fh:
            earlier = fh.read()
        os.remove(summary)
        os.makedirs(summary)  # a directory in its place: the summary write fails, the log's does not
        log = self.log_path().stdout.strip()
        rid = self.start(log).stdout.split("run_id: ")[1].split()[0]
        args = ("verify-run.py", "finalize", "--log", log, "--run-id", rid, "--table", self.table,
                "--judge", "none test")
        p = self.sh(*args)
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)
        self.assertIn("public summary was not written", p.stderr)
        with open(log) as fh:
            before = fh.read()
        self.assertIn('"run_state": "final"', before.splitlines()[-1])
        os.rmdir(summary)
        with open(summary, "w") as fh:
            fh.write(earlier)
        p = self.sh(*args)
        self.assertEqual(p.returncode, 1, p.stderr)  # the verdict's own exit: `jr` was not judged
        self.assertIn("already final", p.stdout)
        with open(summary) as fh:
            text = fh.read()
        self.assertTrue(text.startswith(earlier))
        mine = [json.loads(x) for x in text[len(earlier):].splitlines()]
        final = json.loads(before.splitlines()[-1])
        self.assertEqual({r["check_id"]: r["result"] for r in mine},
                         {c: r["result"] for c, r in final["results"].items()})
        for r in mine:
            self.assertEqual((set(r), r["run_id"], r["ts"]), (SUMMARY_FIELDS, rid, final["ts"]))
        self.sh(*args)  # and again: nothing changes
        with open(summary) as fh:
            self.assertEqual(fh.read(), text)
        with open(log) as fh:
            self.assertEqual(fh.read(), before)  # no second final, no rerun


class TestUnresolvedOrigin(Base):
    ORIGINS = (("no origin", None), ("unparseable", "nonsense"),
               ("public in another case", "git@github.com:AK-devmode/AI-Skills.git"))

    def set_origin(self, repo, url):
        path = os.path.join(self.projects, repo)
        if git(path, "remote"):
            git(path, "remote", "remove", "origin")
        if url:
            git(path, "remote", "add", "origin", url)

    def test_refused_as_a_home_and_for_class_a(self):
        for name, url in self.ORIGINS:
            with self.subTest(name):
                self.set_origin("docs", url)
                self.write_table(PRIVATE_ROWS, HOME)
                p = self.log_path()
                self.assertEqual(p.returncode, 3, p.stdout)
                self.assertIn("in public repo" if "public" in name else "could not be resolved", p.stderr)
                self.write_table(PRIVATE_ROWS)
                log = os.path.join(self.projects, "docs", "verify-9.1.jsonl")
                p = self.start(log)
                self.assertEqual(p.returncode, 1, p.stdout)
                self.assertIn("class-A evidence for `live` refused", p.stderr)
                self.assertFalse(os.path.exists(log))
                self.set_origin("docs", "git@github.com:acme/docs.git")


class TestRefusedHomes(Base):
    CASES = (("public repo", ("pub/evidence",)), ("outside git", ("nowhere/evidence",)), ("empty", ("",)),
             ("parent path", ("docs/../pub/x",)), ("absolute", ("/tmp/x",)), ("declared twice", (HOME, HOME)))

    def test_run_gate_and_judge_block(self):
        for name, evidence in self.CASES:
            with self.subTest(name):
                self.write_table(OWN_ROWS, *evidence)
                calls = {"log-path": self.log_path(),
                         "run": self.start(os.path.join(self.artifacts, "verify-9.1.jsonl")),
                         "gate": self.gate("--advisory"),
                         "judge": self.sh(JUDGE, "report", "--scope", self.scope, "--unit", "9.1", "--run-id", "r")}
                for what, p in calls.items():
                    self.assertEqual(p.returncode, 3, f"{what}: {p.stdout}{p.stderr}")
                    self.assertIn("[BLOCK]", p.stderr, what)
                    self.assertIn("evidence home", p.stderr, what)
                self.assertEqual(os.listdir(self.artifacts), [])

    def test_init_writes_a_valid_home_and_refuses_a_public_one(self):
        def init(home):
            return self.sh("finish-table.py", "init", "--scope", self.scope, "--phase", "9.1=svc",
                           "--evidence", home, "--by", "t")
        self.assertEqual(init("pub/evidence").returncode, 3)
        self.assertFalse(os.path.exists(self.table))
        p = init(HOME)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.log_path().stdout.strip(), os.path.join(self.home, "verify-9.1.jsonl"))


if __name__ == "__main__":
    unittest.main()
