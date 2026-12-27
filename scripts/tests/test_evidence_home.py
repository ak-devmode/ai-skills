"""A scope's declared private evidence home (templates/verify-contracts.md §7.4), end to end.

Approach: a public scope repo and a private docs repo under a fake projects root, with rows the
public repo may not hold (class A, and class B about another repo). Everything runs through the
real scripts as /verify calls them — log-path, run, prepare, record, finalize, report, gate — and
is judged by where files land and what the gate says.
"""

import json
import os
import subprocess
import tempfile
import unittest

from _helpers import run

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
    """Gap, lever and lever_id are judge text: private file only, with a public reference."""
    LEVER = {"lever_id": "secret-tenant-probe", "check_id": "live", "gap": "SECRET-GAP https://x.internal",
             "lever": "SECRET-LEVER"}

    def setUp(self):
        super().setUp()
        self.write_table(PRIVATE_ROWS, HOME)
        self.todo = os.path.join(self.projects, "pub", "plans", "TO-DO.md")
        self.private = os.path.join(os.path.dirname(self.home), "TO-DO.md")
        self.write_todo("# TO-DO\n\n- [ ] unrelated\n")

    def write_todo(self, text):
        with open(self.todo, "w") as fh:
            fh.write(text)

    def read(self, path):
        with open(path) as fh:
            return fh.read()

    def lc(self, *extra, todo=None):
        p = self.sh("lever-candidates.py", "--scope", self.scope, "--todo", todo or self.todo, *extra)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p

    def test_text_goes_private_and_the_public_file_gets_a_reference(self):
        _, rid, _ = self.verify([self.LEVER])
        self.lc()
        private, public = self.read(self.private), self.read(self.todo)
        self.assertIn("**`secret-tenant-probe`** — SECRET-LEVER · gap: SECRET-GAP", private)
        self.assertIn("- [ ] unrelated", public)
        self.assertIn("- [ ] Lever candidates of `pub/9-x` — text in the private "
                      "`docs/verify-evidence/pub/TO-DO.md`", public)
        self.assertIn(f"      Run {rid} · check live", public)
        for text in ("SECRET", "internal", "secret-tenant-probe"):
            self.assertNotIn(text, public)
        self.lc()  # a rerun changes neither file
        self.assertEqual((self.read(self.private), self.read(self.todo)), (private, public))
        _, again, _ = self.verify([self.LEVER])
        self.lc()
        public = self.read(self.todo)
        self.assertEqual(public.count("Lever candidates of"), 1)
        self.assertIn(f"Run {again} · check live", public)

    def test_dry_run_writes_neither_file(self):
        self.verify([self.LEVER])
        before = self.read(self.todo)
        self.lc("--dry-run")
        self.assertEqual(self.read(self.todo), before)
        self.assertFalse(os.path.exists(self.private))

    def test_a_public_sighting_from_another_scope_counts(self):
        self.verify([self.LEVER])
        self.write_todo("## Lever candidates\n\n- [ ] **`secret-tenant-probe`** — x · gap: y\n"
                        "      Touches: pub · c\n      Sighting: pub/8-y · run 8.1-z · 2026-01-01\n")
        self.assertIn("SECOND SIGHTING: secret-tenant-probe", self.lc().stdout)
        self.assertIn("BUILD NOW", self.read(self.private))

    def test_a_todo_that_is_the_private_file_keeps_the_items(self):
        self.verify([self.LEVER])
        self.lc(todo=self.private)
        self.assertIn("SECRET-LEVER", self.read(self.private))
        self.assertNotIn("Lever candidates of", self.read(self.private))

    def test_a_home_that_is_its_repo_root_keeps_the_file_inside(self):
        self.write_table(PRIVATE_ROWS, "docs")
        self.verify([self.LEVER])
        self.lc()
        self.assertIn("SECRET-LEVER", self.read(os.path.join(self.projects, "docs", "TO-DO.md")))
        self.assertFalse(os.path.exists(os.path.join(self.projects, "TO-DO.md")))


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
