"""Tests for ship.py / ship_lib.py — the /ship engine (scope 11 D50-D60).

Approach: real git everywhere it matters. Each repo is a bare remote with develop/staging/main
plus a clone as the "user checkout"; feature PRs are real merge commits on develop. GitHub is a
fake (FakeGH) that keeps PRs in a dict and merges with git plumbing inside the bare remote, so
the engine's picks, heals, containment and landed checks all run against real trees. The host
adapter is a fake that reports the level's tip as the serving image unless a test scripts it.
Test names carry the finish-table selectors: output_format, prod_gate, pr_block, deploy_proof.
"""
import contextlib
import io
import gc
import json
import time
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from _helpers import load

ship = load("ship.py")
sl = ship.sl  # the ship_lib ship.py imported: one Stop class for engine and tests
Stop = sl.Stop

LINE = re.compile(r"^(develop|staging|main) [\w-]+ #\d+ (pick|ci|rerun|update|approve|merge|cd|deploy|backmerge|downpick|script|after) "
                  r"(ok|fail|n/a)$")


def git(path, *args, inp=None):
    p = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True, input=inp)
    if p.returncode:
        raise AssertionError(f"git {args}: {p.stderr}")
    return p.stdout.strip()


def bare_merge(bare, base, head, msg, into=None):
    """Merge commit of `head` into `base` inside a bare repo (what GitHub does); None on conflict."""
    p = subprocess.run(["git", "-C", bare, "merge-tree", "--write-tree", base, head], capture_output=True, text=True)
    if p.returncode:
        return None
    tree = p.stdout.split()[0]
    c = git(bare, "commit-tree", tree, "-p", git(bare, "rev-parse", base), "-p", git(bare, "rev-parse", head),
            "-m", msg)
    git(bare, "update-ref", f"refs/heads/{into or base}", c)
    return c


def rec(tag, sync="converged", epoch=1766200000):
    """A D65 completion record as production-deploy.sh writes it."""
    return json.dumps({"tag": tag, "sync": sync, "epoch": epoch})


class Crash(Exception):
    """A kill between an external action and its record."""


class FakeGH:
    def __init__(self):
        self.remotes, self.paths, self.prs, self.n = {}, {}, {}, 100
        self.checks_of, self.mstate, self.rules = {}, {}, {}
        self.check_runs = {}
        self.merges, self.reruns, self.updates, self.calls = [], [], [], []
        self.approve_err, self.approvals = "", []
        self.cd, self.flake_log, self.merge_err, self.crash_on, self.on_merge = "success", "", None, None, None
        self.before_merge, self.rerun_rc = None, 0
        self.cd_runs = []

    # PR model
    def _view(self, slug, n):
        p = dict(self.prs[(slug, n)])
        bare = self.remotes[slug]
        if p["state"] == "OPEN":
            p["headRefOid"] = git(bare, "rev-parse", p["headRefName"])
            behind = subprocess.run(["git", "-C", bare, "merge-base", "--is-ancestor", p["baseRefName"],
                                     p["headRefName"]]).returncode
            p["mergeStateStatus"] = "BEHIND" if behind else self.mstate.get((slug, n), "CLEAN")
            p["reviewDecision"] = "REVIEW_REQUIRED" if p["mergeStateStatus"] == "BLOCKED" else "APPROVED"
        return p

    def pr_view(self, slug, n):
        return self._view(slug, n)

    def pr_find(self, slug, head):
        hits = sorted(n for (s, n), p in self.prs.items() if s == slug and p["headRefName"] == head)
        return self._view(slug, hits[-1]) if hits else None

    def pr_search(self, slug, text):
        return []

    def pr_create(self, slug, base, head, title, body):
        self.n += 1
        self.prs[(slug, self.n)] = {"number": self.n, "state": "OPEN", "headRefName": head, "baseRefName": base,
                                    "mergeCommit": None, "title": title, "headRefOid": None}
        return self.n

    def register(self, slug, n, head, base, merge, title):
        self.prs[(slug, n)] = {"number": n, "state": "MERGED", "headRefName": head, "baseRefName": base,
                               "mergeCommit": merge, "title": title, "headRefOid": None}

    def checks(self, slug, n):
        v = self.checks_of.get((slug, n)) or self.checks_of.get(slug)
        if callable(v):
            return v()
        return v if v is not None else [{"name": "test", "state": "SUCCESS", "run_id": "1"},
                                        {"name": "lint-report", "state": "PENDING", "run_id": "2"}]

    def failed_log(self, slug, run_id):
        return self.flake_log

    def run_attempt(self, slug, run_id):
        return 1 + self.reruns.count((slug, run_id))

    def rerun(self, slug, run_id):
        if self.rerun_rc:
            raise sl.Stop(f"gh run rerun {slug} {run_id}: denied")
        self.reruns.append((slug, run_id))

    def update_branch(self, slug, n):
        p = self.prs[(slug, n)]
        bare_merge(self.remotes[slug], p["headRefName"], p["baseRefName"], f"Merge {p['baseRefName']} into head")
        self.updates.append((slug, n))

    def approve(self, slug, n, token, sha=None):
        """GitHub's semantics for the real adapter: a review posted with commit_id=sha approves
        sha, and the adapter refuses a head that is not sha; without one gh approves whatever
        the head is at call time (11.1-r6-01)."""
        self.calls.append(("approve", slug, n))
        if self.approve_err:
            return False, self.approve_err
        head = self._view(slug, n)["headRefOid"]
        if sha is not None and head != sha:
            return False, f"the head moved to {head[:12]}, not the judged {sha[:12]}"
        self.approvals.append((slug, n, sha or head))
        if self.mstate.get((slug, n)) == "BLOCKED":
            self.mstate[(slug, n)] = "CLEAN"  # the bot's approval satisfies the review rule
        return True, ""

    def merge(self, slug, n, head=None):
        if self.before_merge:
            self.before_merge(slug, n)
        v = self._view(slug, n)
        self.calls.append(("merge", slug, n))
        if head and head != v["headRefOid"]:
            return False, "Head branch was modified"
        if v["mergeStateStatus"] not in ("CLEAN", "UNSTABLE"):
            return False, f"not mergeable: {v['mergeStateStatus']}"
        c = bare_merge(self.remotes[slug], v["baseRefName"], v["headRefName"],
                       f"Merge pull request #{n} from {v['headRefName']}")
        if not c:
            return False, "conflict"
        self.prs[(slug, n)].update(state="MERGED", mergeCommit=c, headRefOid=v["headRefOid"])
        self.merges.append((slug, v["baseRefName"], n))
        if self.on_merge:
            self.on_merge(slug, v["baseRefName"], n)
        if self.crash_on == (slug, v["baseRefName"]):
            self.crash_on = None
            raise Crash()
        if self.merge_err:
            return False, self.merge_err
        return True, ""

    def cd_run(self, slug, branch, sha, workflow):
        self.cd_runs.append((branch, workflow))
        return self.cd

    def pr_checks_green(self, slug, n):
        return True

    def login(self):
        return "alex"

    def gh(self, *args):
        path = args[-1]
        m = re.match(r"repos/([^/]+/[^/]+)/commits/([0-9a-f]+)/check-runs", path)
        if m:
            runs = self.check_runs.get(m.group(1))
            return (1, "", "HTTP 502") if runs is None else (0, json.dumps([{"check_runs": runs}]), "")
        m = re.match(r"repos/([^/]+/[^/]+)/(branches|rules/branches)/([^/?]+)", path)
        if not m:
            return 1, "", "unexpected"
        remote = self.remotes.get(m.group(1))
        if remote and subprocess.run(["git", "-C", remote, "rev-parse", "-q", "--verify", "refs/heads/" + m.group(3)],
                                     capture_output=True).returncode:
            return 1, "", "gh: Branch not found (HTTP 404)"
        prot, rules = self.rules.get((m.group(1), m.group(3)), (None, []))
        if m.group(2) == "branches":
            return (1, "", "gh: Branch not protected (HTTP 404)") if prot is None else (0, json.dumps(prot), "")
        return 0, json.dumps([rules]), ""


class FakeHost:
    def __init__(self, gh):
        self.gh, self.obs, self.reads = gh, None, []

    def serving(self, env, rc):
        self.reads.append((env, rc["slug"]))
        if self.obs:
            return self.obs(env, rc)
        tip = git(self.gh.remotes[rc["slug"]], "rev-parse", env)
        return {"flock": True, "complete": rec(f"sha-{tip[:7]}"), "upstreams": [
            {"name": "blue", "file_mtime": 1, "worker_start": 2, "image": f"r/x:sha-{tip[:7]}", "healthy": True}]}


class Fixture(unittest.TestCase):
    """Bare remotes + clones, a docs dir with ship.toml and scopes, the fakes."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.t = self.tmp.name
        env = {"HOME": self.t, "SHIP_HOME": os.path.join(self.t, "ship"), "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_CONFIG_GLOBAL": os.devnull, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", "SHIP_NOTIFY": "0"}
        self.env = mock.patch.dict(os.environ, env)
        self.env.start()
        self.gh = FakeGH()
        self.host = FakeHost(self.gh)
        self.docs = os.path.join(self.t, "docs")
        os.makedirs(self.docs)
        self.src, self.out, self.asked = {}, [], []
        self.answer = "yes"

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    # repos and PRs
    def repo(self, name, files=None):
        bare = os.path.join(self.t, "remotes", f"{name}.git")
        work = os.path.join(self.t, "src", name)
        subprocess.run(["git", "init", "-q", "--bare", "-b", "develop", bare], check=True)
        subprocess.run(["git", "clone", "-q", bare, work], check=True, capture_output=True)
        for f, text in (files or {"a.txt": "".join(f"line {i}\n" for i in range(30))}).items():
            self.write(name, f, text)
        git(work, "add", "-A")
        git(work, "commit", "-qm", "base")
        for b in ("develop", "staging", "main"):
            git(work, "push", "-q", "origin", f"HEAD:refs/heads/{b}")
        slug = f"org/{name}"
        self.gh.remotes[slug], self.gh.paths[os.path.realpath(work)] = bare, slug
        self.src[name] = work
        return work

    def write(self, repo, f, text):
        p = os.path.join(self.src[repo] if repo in self.src else os.path.join(self.t, "src", repo), f)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as fh:
            fh.write(text)

    def read(self, repo, ref, f):
        return git(self.gh.remotes[f"org/{repo}"], "show", f"{ref}:{f}")

    def edit(self, repo, f, old, new):
        p = os.path.join(self.src[repo], f)
        text = open(p).read() if os.path.exists(p) else ""
        self.write(repo, f, text.replace(old, new) if old else text + new)

    def feature(self, repo, n, commits, inner=None, resolve=None):
        """A PR #n of `commits` [(file, old, new)] branched off develop and merged into it.
        `inner`: after the first commit, call it (it advances develop) and merge develop into
        the feature; a conflict there is resolved with `resolve` {file: text}."""
        w = self.src[repo]
        git(w, "fetch", "-q", "origin")
        git(w, "checkout", "-q", "-B", f"f{n}", "origin/develop")
        for i, (f, old, new) in enumerate(commits):
            if inner and i == 1:
                git(w, "push", "-q", "-f", "origin", f"HEAD:refs/heads/f{n}")
                inner()
                git(w, "checkout", "-q", "-B", f"f{n}", f"origin/f{n}")
                git(w, "fetch", "-q", "origin")
                p = subprocess.run(["git", "-C", w, "merge", "-q", "--no-ff", "-m", "Merge develop into feature",
                                    "origin/develop"], capture_output=True, text=True)
                if p.returncode:
                    if not resolve:
                        raise AssertionError(f"inner merge conflicts and no resolution given: {p.stdout}")
                    for rf, text in resolve.items():
                        self.write(repo, rf, text)
                    git(w, "add", "-A")
                    git(w, "commit", "-q", "--no-edit")
            self.edit(repo, f, old, new)
            git(w, "add", "-A")
            git(w, "commit", "-qm", f"pr{n} commit {i}")
        git(w, "push", "-q", "-f", "origin", f"HEAD:refs/heads/f{n}")
        bare = self.gh.remotes[f"org/{repo}"]
        m = bare_merge(bare, "develop", f"f{n}", f"Merge pull request #{n} from org/f{n}")
        self.gh.register(f"org/{repo}", n, f"f{n}", "develop", m, f"pr {n}")
        return m

    def hotfix(self, repo, level, f, old, new, msg="hotfix"):
        w = self.src[repo]
        git(w, "fetch", "-q", "origin")
        git(w, "checkout", "-q", "--detach", f"origin/{level}")
        self.edit(repo, f, old, new)
        git(w, "commit", "-qam", msg)
        git(w, "push", "-q", "origin", f"HEAD:refs/heads/{level}")
        return git(w, "rev-parse", "HEAD")

    def config(self, repos, tiers=None, extra="", levels=None, deploy=True):
        """`deploy` adds an `app` host role on every env and points each repo at it (11.2 item 1)."""
        lines = ['ladder = ["develop", "staging", "main"]', 'flake_signatures = ["ECONNRESET"]',
                 'report_checks = ["lint-report"]', "poll_seconds = 0", "max_wait_minutes = 1",
                 'go_module_prefix = "example.com/kh/"',
                 "tiers = " + json.dumps(tiers if tiers is not None else [sorted(repos)]), extra]
        for r, more in sorted(repos.items()):
            lines += [f"[repos.{r}]", f'path = "../src/{r}"', f'slug = "org/{r}"', more]
            if deploy and not re.search(r"^host\s*=", more, re.M):
                lines.append('host = "app"')
            if deploy and not re.search(r"^(upstream_conf|serve_port)\s*=", more, re.M):
                lines.append(f'upstream_conf = "/opt/wellmed/nginx/upstream-{r}.conf"')
            if deploy and re.search(r"^migrates\s*=", more, re.M) and not re.search(r"^deploy_state\s*=", more, re.M):
                lines.append(f'deploy_state = "/wellmed/{{env}}/{r}/DEPLOY_STATE"')  # 11.2 item 6
            for lv in levels or ("develop", "staging", "main"):
                lines += [f"[repos.{r}.levels.{lv}]", 'gating = ["test"]']
        if deploy:
            lines += ["[deploy.roles.app]", 'flock = "/var/lock/wellmed-nginx-edit.lock"',
                      'nginx_pid = "/run/nginx.pid"']
            for env in ("develop", "staging", "main"):
                lines += [f"[deploy.hosts.{env}]", f'app = "i-{env}"']
        self.cfg = os.path.join(self.docs, "ship.toml")
        with open(self.cfg, "w") as fh:
            fh.write("\n".join(lines) + "\n")
        return self.cfg

    def scope(self, name, rows):
        d = os.path.join(self.docs, "plans", name)
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "progress.md")
        text = f"# {name}\n"
        for repo, pr in rows:
            text = sl.prblock_add(text, ["develop", "staging", "main"], repo, pr, "1.1", f"pr {pr}")
        with open(p, "w") as fh:
            fh.write(text)
        return p

    def ship(self, *argv):
        def ask(prompt):
            self.asked.append(prompt)
            return self.answer
        return ship.main(list(argv), gh=self.gh, host=self.host, ask=ask, out=self.out.append)

    def run_to(self, to, *scopes):
        return self.ship("run", "--config", self.cfg, "--to", to, *scopes)

    def steps(self):
        return [ln for ln in self.out if LINE.match(ln)]

    def stop(self):
        return next((ln for ln in self.out if ln.startswith("STOP")), "")


class Picks(Fixture):
    def test_m1_pick_of_pr_with_inner_develop_merge_carries_no_rider(self):
        """PR2 branches, then develop moves (#1 listed, touching PR2's line; #3 an unlisted rider)
        and PR2 merges develop in with a conflict resolution. The -m 1 pick of PR2 carries that
        resolution onto staging/main and never the rider (verify 11.1 ship-unit-tests)."""
        self.repo("svc")
        self.config({"svc": ""})
        lines = "".join(f"line {i}\n" for i in range(30))
        resolved = lines.replace("line 5\n", "line 5 pr1 + pr2\n")

        def advance():
            self.feature("svc", 1, [("a.txt", "line 5\n", "line 5 pr1\n")])
            self.feature("svc", 3, [("rider.txt", "", "unlisted\n")])
        self.feature("svc", 2, [("a.txt", "line 5\n", "line 5 pr2\n"), ("b.txt", "", "pr2\n")],
                     inner=advance, resolve={"a.txt": resolved})
        bare = self.gh.remotes["org/svc"]
        inner = git(bare, "rev-list", "--merges", "-n1", "--grep=Merge develop into feature", "f2")
        self.assertTrue(inner, "a real inner merge commit exists")
        self.assertEqual(len(git(bare, "rev-list", "--parents", "-n1", inner).split()), 3)
        self.assertIn("line 5 pr1 + pr2", git(bare, "show", f"{inner}:a.txt"), "the merge carries a resolution")
        self.scope("s1", [("svc", 1), ("svc", 2)])
        self.assertEqual(self.run_to("main", "s1"), 0, self.out)
        for lv in ("staging", "main"):
            self.assertEqual(self.read("svc", lv, "a.txt"), resolved.strip(), lv)
            self.assertEqual(self.read("svc", lv, "b.txt"), "pr2")
        pick2 = git(bare, "log", "-1", "--format=%H", "-F", "--grep=(#2)", "main")
        self.assertNotIn("rider.txt", git(bare, "diff", "--name-only", f"{pick2}^", pick2).split())
        tree = git(bare, "ls-tree", "--name-only", pick2)
        self.assertNotIn("rider.txt", tree.split(), "no rider on the target")
        msg = git(bare, "log", "-1", "--format=%B", pick2)
        self.assertIn("pr2 commit 0", msg)
        self.assertNotIn("Merge develop into feature", msg)
        self.assertIn("cherry picked from commit", msg)

    def resolved_pr(self):
        """#2 edits line 5, then merges a develop whose unlisted #3 edited it too: the resolution
        makes the -m 1 diff conflict on staging, where #2's own commits apply."""
        self.repo("svc")
        self.config({"svc": ""})
        self.feature("svc", 2, [("a.txt", "line 5\n", "line 5 pr2\n"), ("b.txt", "", "pr2\n")],
                     inner=lambda: self.feature("svc", 3, [("a.txt", "line 5\n", "line 5 rider\n"),
                                                           ("rider.txt", "", "unlisted\n")]),
                     resolve={"a.txt": "".join(f"line {i}\n" for i in range(30))
                              .replace("line 5\n", "line 5 rider + pr2\n")})
        self.scope("s1", [("svc", 2)])

    def resolve_by_hand(self, m):
        """What the STOP says to do: `cherry-pick -x -m 1` on staging, conflicts fixed, the -x line kept."""
        w = self.src["svc"]
        git(w, "fetch", "-q", "origin")
        git(w, "checkout", "-q", "--detach", "origin/staging")
        subprocess.run(["git", "-C", w, "cherry-pick", "-x", "-m", "1", m], capture_output=True)
        self.assertEqual(git(w, "diff", "--name-only", "--diff-filter=U").split(), ["a.txt"])
        with open(os.path.join(w, "a.txt"), "w") as f:
            f.write("resolved by hand\n")
        git(w, "add", "a.txt")
        git(w, "-c", "core.editor=true", "cherry-pick", "--continue")
        git(w, "push", "-q", "origin", "HEAD:refs/heads/staging")

    def test_a_conflicting_m1_pick_stops_and_is_never_retried_as_own_commits(self):  # 11.2-r13-01
        self.resolved_pr()
        self.assertEqual(self.run_to("staging", "s1"), 1, self.out)
        m = self.gh.prs[("org/svc", 2)]["mergeCommit"]
        self.assertIn("#2 does not pick cleanly onto staging (a.txt): possible prerequisite #3 (", self.stop())
        self.assertIn(f"on a branch off staging, `git cherry-pick -x -m 1 {m}`", self.stop())
        self.assertEqual(self.gh.merges, [])
        self.assertEqual(git(self.gh.remotes["org/svc"], "for-each-ref", "refs/heads/ship/"), "", "nothing pushed")
        self.resolve_by_hand(m)
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)  # the plan stopped: no run to resume
        self.assertEqual(self.read("svc", "staging", "a.txt"), "resolved by hand")
        self.assertEqual(self.read("svc", "staging", "b.txt"), "pr2")

    def test_a_pick_that_conflicts_mid_run_resumes_after_the_manual_resolution(self):  # 11.2-r13-01
        self.repo("svc")
        self.config({"svc": ""})
        m = self.feature("svc", 2, [("a.txt", "line 5\n", "line 5 pr2\n")])
        self.scope("s1", [("svc", 2)])
        real, moved = ship.make_plan, []

        def then_staging_moves(*a, **k):
            plan = real(*a, **k)
            if not moved:
                moved.append(self.hotfix("svc", "staging", "a.txt", "line 5\n", "line 5 hotfix\n"))
            return plan
        with mock.patch.object(ship, "make_plan", then_staging_moves):
            self.assertEqual(self.run_to("staging", "s1"), 1, self.out)
        self.assertIn("#2 does not pick cleanly onto staging (a.txt)", self.stop())
        run = self.stop().split()[1].rstrip(":")
        self.assertIn(f"then: ship.py resume {run}", self.stop())
        self.assertEqual(self.gh.merges, [])
        self.resolve_by_hand(m)
        self.assertEqual(self.ship("resume", run), 0, self.out)
        self.assertEqual(self.read("svc", "staging", "a.txt"), "resolved by hand")

    def test_already_landed_by_x_provenance_or_full_containment_is_skipped(self):
        self.repo("svc")
        self.config({"svc": ""})
        m1 = self.feature("svc", 1, [("a.txt", "line 3\n", "line 3 one\n")])
        m2 = self.feature("svc", 2, [("a.txt", "line 20\n", "line 20 two\n")])
        w = self.src["svc"]
        git(w, "fetch", "-q", "origin")
        git(w, "checkout", "-q", "--detach", "origin/staging")
        git(w, "cherry-pick", "-x", "-m", "1", m1)
        git(w, "push", "-q", "origin", "HEAD:refs/heads/staging")
        self.hotfix("svc", "staging", "a.txt", "line 20\n", "line 20 two\n", "same edit by hand")
        self.scope("s1", [("svc", 1), ("svc", 2)])
        self.assertEqual(self.ship("plan", "--config", self.cfg, "--to", "staging", "s1"), 0, self.out)
        self.assertIn("plan staging svc pick -  landed #1 #2", self.out)
        self.assertEqual(m2, self.gh.prs[("org/svc", 2)]["mergeCommit"])

    def test_partial_landing_stops(self):
        self.repo("svc")
        self.config({"svc": ""})
        self.feature("svc", 1, [("a.txt", "line 3\n", "line 3 one\n"), ("a.txt", "line 20\n", "line 20 one\n")])
        self.hotfix("svc", "staging", "a.txt", "line 3\n", "line 3 one\n", "half of #1")
        self.scope("s1", [("svc", 1)])
        self.assertEqual(self.ship("plan", "--config", self.cfg, "--to", "staging", "s1"), 1)
        self.assertIn("partly on origin/staging: 1 of 2", self.stop())

    def test_lockfile_line_already_on_target_does_not_make_a_partial_landing(self):
        # WellMed 247: consultation #418 shared one go.sum hash line with another PR already on
        # staging; 1 of 2458 edits "kept" stopped the plan although #418 was absent.
        base = "".join(f"line {i}\n" for i in range(30))
        self.repo("svc", {"a.txt": base, "go.sum": "dep/a v1 h1:aaa=\n"})
        self.config({"svc": ""})
        self.feature("svc", 1, [("a.txt", "line 3\n", "line 3 one\n"),
                                ("go.sum", "dep/a v1 h1:aaa=\n", "dep/a v1 h1:aaa=\ndep/b v2 h1:bbb=\n")])
        self.hotfix("svc", "staging", "go.sum", "dep/a v1 h1:aaa=\n", "dep/a v1 h1:aaa=\ndep/b v2 h1:bbb=\n",
                    "another PR bumped dep/b")
        self.scope("s1", [("svc", 1)])
        self.assertEqual(self.ship("plan", "--config", self.cfg, "--to", "staging", "s1"), 0, self.out)
        self.assertNotIn("landed #1", self.out)

    def test_punctuation_only_lines_never_decide_a_partial_landing(self):
        # WellMed 246: backbone #1200 "kept" 2 of 180 edits on staging — bare `}` lines another change
        # had put there — which stopped the plan although nothing of #1200 was on staging.
        real, brace, both = ("line 3\n", "line 3 one\n"), ("line 20\n", "line 20\n}\n"), "partly on origin/staging"
        real2 = ("line 10\n", "line 10 one\n")
        for name, pr, on_target, want in (
                ("real edit absent, brace there", [real, brace], [brace], "pick #1  landed -"),
                ("closing punctuation and brackets", [real, ("line 20\n", "line 20\n  });\n],\n")],
                 [("line 20\n", "line 20\n  });\n],\n")], "pick #1  landed -"),
                ("a removed brace", [real, ("line 25\n)\n", "line 25\n")], [("line 25\n)\n", "line 25\n")],
                 "pick #1  landed -"),
                ("every edit there", [real, brace], [real, brace], "pick -  landed #1"),
                ("one real edit of two", [real, real2, brace], [real, brace], both),
                ("every real edit there, its brace missing", [real, brace], [real], both),  # review adhoc-01
                ("only braces, there", [brace], [brace], "pick -  landed #1"),
                ("only braces, absent", [brace], [], "pick #1  landed -"),
                ("only braces, one of two", [brace, ("line 10\n", "line 10\n}\n")], [brace], both)):
            with self.subTest(name):
                self.tearDown()
                self.setUp()
                self.repo("svc", {"a.txt": "".join(f"line {i}\n" + (")\n" if i == 25 else "") for i in range(30))})
                self.config({"svc": ""})
                self.feature("svc", 1, [("a.txt", *e) for e in pr])
                for e in on_target:
                    self.hotfix("svc", "staging", "a.txt", *e, "another change")
                self.scope("s1", [("svc", 1)])
                rc = self.ship("plan", "--config", self.cfg, "--to", "staging", "s1")
                self.assertEqual(rc, int(want == both), self.out)
                self.assertIn(want, self.stop() if rc else "\n".join(self.out))

    def test_go_mod_requirements_never_decide_a_partial_landing(self):
        # WellMed 246: backbone #1185 "kept" 5 of 3151 edits on staging — go.mod requirements a separate
        # dependency bump had put there — which stopped the plan although nothing of #1185 was on staging.
        mod = ("module example.org/svc\n\ngo 1.22\n\nrequire (\n\tx.org/crypto v0.1.0\n\tx.org/keep v1.0.0\n"
               "\tx.org/net v0.1.0 // indirect\n)\n\nrequire x.org/one v0.1.0\n\nexclude (\n\tx.org/bad v0.1.0\n)\n")
        real, real2 = ("a.txt", "line 3\n", "line 3 one\n"), ("a.txt", "line 10\n", "line 10 one\n")
        crypto = ("go.mod", "crypto v0.1.0", "crypto v0.60.0")
        net = ("go.mod", "net v0.1.0 // indirect", "net v0.64.0 // indirect")
        one = ("go.mod", "require x.org/one v0.1.0", "require x.org/one v0.2.0")
        brace = ("a.txt", "line 20\n", "line 20\n}\n")
        repl = ("go.mod", "\nexclude (", "\nreplace x.org/keep => ../keep\n\nexclude (")
        excl = ("go.mod", "\tx.org/bad v0.1.0\n", "\tx.org/bad v0.1.0\n\tx.org/bad v0.2.0\n")
        absent, landed, part = "pick #1  landed -", "pick -  landed #1", "partly on origin/staging"
        for name, pr, on_target, want in (
                ("requirements there, real edit absent", [real, crypto, net, one], [crypto, net, one], absent),
                ("one requirement and a brace there", [real, crypto, net, brace], [crypto, brace], absent),
                ("every edit there", [real, crypto, net], [real, crypto, net], landed),
                ("one real edit of two", [real, real2, crypto], [real, crypto], part),
                ("real edit there, its requirement missing", [real, crypto], [real], part),
                ("only requirements, there", [crypto, net], [crypto, net], landed),
                ("only requirements, absent", [crypto, net], [], absent),
                ("only requirements, one of two", [crypto, net], [crypto], part),
                ("a replace there", [real, crypto, repl], [crypto, repl], part),
                ("an exclude there", [real, crypto, excl], [crypto, excl], part)):
            with self.subTest(name):
                self.tearDown()
                self.setUp()
                self.repo("svc", {"a.txt": "".join(f"line {i}\n" for i in range(30)), "go.mod": mod})
                self.config({"svc": ""})
                self.feature("svc", 1, pr)
                for e in on_target:
                    self.hotfix("svc", "staging", *e, "another change")
                self.scope("s1", [("svc", 1)])
                rc = self.ship("plan", "--config", self.cfg, "--to", "staging", "s1")
                self.assertEqual(rc, int(want == part), self.out)
                self.assertIn(want, self.stop() if rc else "\n".join(self.out))

    def test_lines_the_target_never_had_are_not_a_partial_landing(self):
        self.repo("svc")
        self.config({"svc": ""})
        self.feature("svc", 1, [("a.txt", "line 3\n", "line 3\nadded by one\n")])
        # removes a line staging never had, and adds one elsewhere
        self.feature("svc", 2, [("a.txt", "added by one\n", ""), ("a.txt", "line 20\n", "line 20 two\n")])
        self.scope("s1", [("svc", 1), ("svc", 2)])
        self.assertEqual(self.ship("plan", "--config", self.cfg, "--to", "staging", "s1"), 0, self.out)
        self.assertIn("plan staging svc pick #1 #2  landed -", self.out)

    def test_a_brace_beside_lines_the_target_never_had_is_not_a_partial_landing(self):
        self.repo("svc")
        self.config({"svc": ""})
        self.feature("svc", 1, [("a.txt", "line 3\n", "line 3\nadded by one\n")])
        self.feature("svc", 2, [("a.txt", "added by one\n", ""), ("a.txt", "line 10\n", "line 10 two\n"),
                                ("a.txt", "line 20\n", "line 20\n}\n")])
        self.hotfix("svc", "staging", "a.txt", "line 20\n", "line 20\n}\n", "another change")
        self.scope("s1", [("svc", 1), ("svc", 2)])
        self.assertEqual(self.ship("plan", "--config", self.cfg, "--to", "staging", "s1"), 0, self.out)
        self.assertIn("plan staging svc pick #1 #2  landed -", self.out)

    def test_partial_landing_on_an_unlisted_prerequisite_names_it(self):
        self.repo("svc")
        self.config({"svc": ""})
        self.feature("svc", 1, [("a.txt", "line 3\n", "line 3 one\n")])
        self.feature("svc", 2, [("a.txt", "line 3 one\n", "line 3 two\n"), ("a.txt", "line 20\n", "line 20 two\n")])
        self.hotfix("svc", "staging", "a.txt", "line 20\n", "line 20 two\n", "half of #2 by hand")
        self.scope("s0", [("svc", 1)])
        self.scope("s1", [("svc", 2)])
        self.assertEqual(self.ship("plan", "--config", self.cfg, "--to", "staging", "s1"), 1)
        self.assertIn("partly on origin/staging: 1 of 2 edits — a partial or reverted landing; resolve by hand "
                      "(possible prerequisite #1 (", self.stop())
        self.assertIn("not in this run, scope s0)", self.stop())
        self.assertNotIn("add scope", self.stop())  # adding it does not clear this stop (11.2-r7-01)

    def test_prerequisite_closure_stop_names_the_unlisted_pr_and_scope(self):
        self.repo("svc")
        self.config({"svc": ""})
        self.feature("svc", 1, [("new.txt", "", "x=1\n")])
        self.feature("svc", 2, [("new.txt", "x=1\n", "x=2\n")])
        self.scope("s0", [("svc", 1)])
        self.scope("s1", [("svc", 2)])
        self.assertEqual(self.ship("plan", "--config", self.cfg, "--to", "staging", "s1"), 1)
        self.assertIn("possible prerequisite #1 (", self.stop())
        self.assertIn("add scope s0 to the run, or resolve by hand", self.stop())

    def test_the_named_scope_is_the_one_of_that_repo(self):  # 11.2-r7-02
        self.repo("svc")
        self.repo("other")
        self.config({"svc": "", "other": ""})
        self.feature("svc", 1, [("new.txt", "", "x=1\n")])
        self.feature("svc", 2, [("new.txt", "x=1\n", "x=2\n")])
        self.scope("a-other", [("other", 1)])  # another repo's PR with the same number
        self.scope("s1", [("svc", 2)])
        self.assertEqual(self.ship("plan", "--config", self.cfg, "--to", "staging", "s1"), 1)
        self.assertIn("add its scope to the run", self.stop())
        self.scope("s0", [("svc", 1)])
        self.out.clear()
        self.assertEqual(self.ship("plan", "--config", self.cfg, "--to", "staging", "s1"), 1)
        self.assertIn("add scope s0 to the run", self.stop())

    def test_an_old_prerequisite_behind_hundreds_of_commits_is_found(self):  # 11.2-r7-04
        self.repo("svc")
        self.config({"svc": ""})
        self.feature("svc", 1, [("new.txt", "", "x=1\n")])
        w = self.src["svc"]
        git(w, "fetch", "-q", "origin")
        tip = git(w, "rev-parse", "origin/develop")
        stream = "".join(f"commit refs/heads/filler\ncommitter t <t@t> {1700000000 + i} +0000\ndata 1\nf\n"
                         + (f"from {tip}\n" if not i else "") + f"M 100644 inline z.txt\ndata {len(str(i))}\n{i}\n"
                         for i in range(520))
        subprocess.run(["git", "-C", w, "fast-import", "--quiet"], input=stream, text=True, check=True)
        git(w, "push", "-q", "origin", "filler:refs/heads/develop")
        self.feature("svc", 2, [("new.txt", "x=1\n", "x=2\n")])
        self.scope("s0", [("svc", 1)])
        self.scope("s1", [("svc", 2)])
        self.assertEqual(self.ship("plan", "--config", self.cfg, "--to", "staging", "s1"), 1)
        self.assertIn("possible prerequisite #1 (", self.stop())

    def test_go_mod_closure_stops_when_producer_commit_is_not_on_target(self):
        self.repo("lib", {"go.mod": "module example.com/kh/lib\n\ngo 1.22\n", "l.go": "package lib\n"})
        self.repo("svc", {"go.mod": "module example.com/kh/svc\n\ngo 1.22\n\nrequire example.com/kh/lib v0.1.0\n"})
        self.config({"lib": 'module = "example.com/kh/lib"', "svc": 'module = "example.com/kh/svc"'},
                    tiers=[["lib"], ["svc"]])
        lm = self.feature("lib", 1, [("l.go", "", "// new api\n")])
        ver = f"v0.0.0-20261220000000-{lm[:12]}"
        self.feature("svc", 2, [("go.mod", "lib v0.1.0", f"lib {ver}")])
        self.scope("s1", [("svc", 2)])
        self.assertEqual(self.ship("plan", "--config", self.cfg, "--to", "staging", "s1"), 1)
        self.assertIn("requires example.com/kh/lib", self.stop())

    def sub_module(self, push_tag):
        """lib's sdk/ module, tagged sdk/v0.2.0 on develop only, in a repo that has no staging level."""
        self.repo("lib", {"sdk/go.mod": "module example.com/kh/lib/sdk\n\ngo 1.22\n", "sdk/l.go": "package sdk\n"})
        self.repo("svc", {"go.mod": "module example.com/kh/svc\n\ngo 1.22\n\nrequire example.com/kh/lib/sdk v0.1.0\n"})
        self.config({"lib": 'modules = ["example.com/kh/lib/sdk"]', "svc": 'module = "example.com/kh/svc"'},
                    tiers=[["lib"], ["svc"]])
        text = open(self.cfg).read().replace('[repos.lib.levels.staging]\ngating = ["test"]\n', "")
        with open(self.cfg, "w") as fh:
            fh.write(text)
        lm = self.feature("lib", 1, [("sdk/l.go", "", "// new api\n")])
        if push_tag:
            git(self.gh.remotes["org/lib"], "tag", "sdk/v0.2.0", lm)
        self.feature("svc", 2, [("go.mod", "sdk v0.1.0", "sdk v0.2.0")])
        self.scope("s1", [("svc", 2)])
        return self.ship("plan", "--config", self.cfg, "--to", "staging", "s1")

    def test_go_mod_closure_accepts_a_pushed_subfolder_tag_on_develop_only(self):
        self.assertEqual(self.sub_module(push_tag=True), 0, self.out)

    def test_go_mod_closure_stops_on_a_tag_never_pushed(self):
        self.assertEqual(self.sub_module(push_tag=False), 1)
        self.assertIn("tag sdk/v0.2.0 is not pushed to lib", self.stop())

    def test_tiers_disagreeing_with_go_mod_fail_the_plan(self):
        self.repo("lib", {"go.mod": "module example.com/kh/lib\n"})
        self.repo("svc", {"go.mod": "module example.com/kh/svc\n\nrequire example.com/kh/lib v0.1.0\n"})
        self.config({"lib": 'module = "example.com/kh/lib"', "svc": 'module = "example.com/kh/svc"'},
                    tiers=[["svc"], ["lib"]])
        self.feature("svc", 2, [("go.mod", "", "// x\n")])
        self.scope("s1", [("svc", 2)])
        self.assertEqual(self.ship("plan", "--config", self.cfg, "--to", "staging", "s1"), 1)
        self.assertIn("tiers in ship.toml disagree with go.mod", self.stop())


class CriticalPath(Fixture):
    """eng-review-test-plan Critical Paths: producer -> service -> gateway in three tiers, two
    scopes, develop -> staging -> main in safe (tiered) mode over real git + FakeGH/FakeHost."""

    CD = ".github/workflows/cd.yml"

    def setUp(self):
        super().setUp()
        cd = {self.CD: "on:\n  push:\n    branches: [staging, main]\njobs: {}\n"}
        self.repo("lib", dict(cd, **{"go.mod": "module example.com/kh/lib\n\ngo 1.22\n", "l.go": "package lib\n"}))
        self.repo("svc", dict(cd, **{"go.mod": "module example.com/kh/svc\n\ngo 1.22\n\n"
                                               "require example.com/kh/lib v0.1.0\n", "s.go": "package svc\n"}))
        self.repo("gw", dict(cd, **{"go.mod": "module example.com/kh/gw\n\ngo 1.22\n\n"
                                              "require example.com/kh/svc v0.1.0\n", "g.go": "package gw\n"}))
        self.config({r: f'module = "example.com/kh/{r}"\ncd_workflow = "{self.CD}"' for r in ("lib", "svc", "gw")},
                    tiers=[["lib"], ["svc"], ["gw"]])
        lm = self.feature("lib", 1, [("l.go", "", "// new api\n")])
        self.feature("svc", 2, [("go.mod", "lib v0.1.0", f"lib v0.0.0-20261220000000-{lm[:12]}"),
                                ("s.go", "", "// uses the new api\n")])
        self.feature("gw", 3, [("g.go", "", "// gateway route\n")])
        self.feature("svc", 4, [("t.go", "", "package svc\n// second scope\n")])
        self.p1 = self.scope("s1", [("lib", 1), ("svc", 2)])
        self.p2 = self.scope("s2", [("gw", 3), ("svc", 4)])

    def test_three_repos_two_scopes_develop_to_main_in_safe_mode(self):
        self.assertEqual(self.run_to("main", "s1", "s2"), 0, self.out)
        self.assertEqual(len(self.asked), 1, "one prod yes for the whole run")
        steps = self.steps()
        self.assertEqual(len(steps), len(set(steps)), "exactly one line per step")
        for ln in self.out:
            self.assertTrue(LINE.match(ln) or re.match(r"^(plan |run |DONE )", ln), ln)
        at = {ln: i for i, ln in enumerate(self.out)}

        def line(lv, repo, step):
            hits = [ln for ln in steps if ln.startswith(f"{lv} {repo} #") and ln.endswith(f" {step} ok")
                    and "backmerge" not in ln]
            self.assertEqual(len(hits), 1, (lv, repo, step, steps))
            return at[hits[0]]
        for lv in ("staging", "main"):  # each tier's deploy is proven before the next tier merges
            self.assertLess(line(lv, "lib", "deploy"), line(lv, "svc", "merge"), lv)
            self.assertLess(line(lv, "svc", "deploy"), line(lv, "gw", "merge"), lv)
            self.assertIn(f"{lv} svc #2 pick ok", steps)
            self.assertIn(f"{lv} svc #4 pick ok", steps)
        self.assertLess(line("staging", "gw", "deploy"), line("main", "lib", "merge"), "staging done before main")
        for r in ("lib", "svc", "gw"):  # heals land: main -> staging -> develop
            bare = self.gh.remotes[f"org/{r}"]
            for hi, lo in (("main", "staging"), ("staging", "develop")):
                self.assertEqual(subprocess.run(["git", "-C", bare, "merge-base", "--is-ancestor", hi, lo]).returncode,
                                 0, (r, hi, lo))
            self.assertTrue([ln for ln in steps if ln.startswith(f"develop {r} #") and ln.endswith("backmerge ok")], r)
        self.assertIn("// second scope", self.read("svc", "main", "t.go"))
        self.assertIn("// gateway route", self.read("gw", "main", "g.go"))
        for path, rows in ((self.p1, {("lib", 1), ("svc", 2)}), (self.p2, {("gw", 3), ("svc", 4)})):
            parsed = sl.prblock_parse(open(path).read())[1]
            self.assertEqual({(r["repo"], r["pr"]) for r in parsed}, rows)
            for r in parsed:
                for lv in ("staging", "main"):
                    self.assertRegex(r["cells"][lv], r"^ok [0-9a-f]{7}$", (path, r["repo"], lv))
        merged = {(b, r) for (slug, b, n) in self.gh.merges for r in [slug.split("/")[1]]}
        self.assertTrue({(lv, r) for lv in ("staging", "main") for r in ("lib", "svc", "gw")} <= merged)


class Heals(Fixture):
    def setUp(self):
        super().setUp()
        self.repo("svc")
        self.config({"svc": ""})
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("svc", 1)])

    def test_top_down_convergence_carries_main_hotfix_to_develop(self):
        self.hotfix("svc", "main", "a.txt", "line 25\n", "line 25 hot\n")
        self.assertEqual(self.run_to("main", "s1"), 0, self.out)
        for lv in ("staging", "develop"):
            self.assertIn("line 25 hot", self.read("svc", lv, "a.txt"))
        bare = self.gh.remotes["org/svc"]
        for hi, lo in (("main", "staging"), ("staging", "develop")):
            self.assertEqual(subprocess.run(["git", "-C", bare, "merge-base", "--is-ancestor", hi, lo]).returncode, 0)
        order = [b for _, b, _ in self.gh.merges]
        self.assertEqual(order, ["staging", "main", "staging", "develop"])
        self.assertTrue(any(" backmerge ok" in s for s in self.steps()))

    def test_hotfix_dropped_by_x_ours_stops_naming_the_commit(self):
        hot = self.hotfix("svc", "main", "a.txt", "line 25\n", "line 25 main\n", "main hotfix")
        self.hotfix("svc", "staging", "a.txt", "line 25\n", "line 25 staging\n", "staging fix")
        self.assertEqual(self.run_to("main", "s1"), 1)
        self.assertIn(f"heal would drop hotfix {hot[:10]}", self.stop())

    def test_merge_resolution_only_hotfix_is_checked(self):
        w = self.src["svc"]
        git(w, "fetch", "-q", "origin")
        git(w, "checkout", "-q", "-B", "side", "origin/main")
        self.edit("svc", "side.txt", "", "side\n")
        git(w, "add", "-A")
        git(w, "commit", "-qm", "side")
        git(w, "checkout", "-q", "--detach", "origin/main")
        git(w, "merge", "-q", "--no-ff", "--no-commit", "side")
        self.edit("svc", "a.txt", "line 25\n", "line 25 evil\n")
        git(w, "commit", "-qam", "merge side with a resolution edit")
        evil = git(w, "rev-parse", "HEAD")
        git(w, "push", "-q", "origin", "HEAD:refs/heads/main")
        self.hotfix("svc", "staging", "a.txt", "line 25\n", "line 25 staging\n")
        self.assertEqual(self.run_to("main", "s1"), 1)
        self.assertIn(f"heal would drop hotfix {evil[:10]}", self.stop())

    # 11.2-fix2 item 1: a hotfix the heal would drop is carried down in its own PR
    BLOCK = "".join(f"block {i}\n" for i in range(9))

    def stranded(self, *edits, dev=("block 1\n", "block 1 pr2\n"), own=lambda: None):
        """staging holds a pick of #7 (a new file) plus hotfix `edits` develop never got; develop's
        #8 edits the same file, so `-X ours` drops the hotfix though it applies there alone."""
        m = self.feature("svc", 7, [("n.txt", "", self.BLOCK)])
        own()
        w = self.src["svc"]
        for lv in ("staging", "main"):
            git(w, "fetch", "-q", "origin")
            git(w, "checkout", "-q", "--detach", f"origin/{lv}")
            git(w, "cherry-pick", "-x", "-m", "1", m)
            git(w, "push", "-q", "origin", f"HEAD:refs/heads/{lv}")
        self.feature("svc", 8, [("n.txt", *dev)])
        return [self.hotfix("svc", "staging", "n.txt", old, new, f"hot {i}") for i, (old, new) in enumerate(edits)]

    def downs(self):
        return [p for p in self.gh.prs.values() if "/down-" in p["headRefName"]]

    def test_main_hotfix_and_its_follow_up_reach_develop_through_staging(self):
        """staging -> develop then sees each hotfix twice, the original and staging's pick of it."""
        self.stranded(own=lambda: self.hotfix("svc", "staging", "a.txt", "line 20\n", "line 20 stg\n", "stg only"))
        for i, (old, new) in enumerate((("block 6\n", "block 6 hot\n"), ("block 6 hot\n", "block 6 hotter\n"))):
            self.hotfix("svc", "main", "n.txt", old, new, f"hot {i}")
        self.assertEqual(self.run_to("main", "s1"), 0, self.out)
        self.assertEqual({p["baseRefName"] for p in self.downs()}, {"staging", "develop"})
        for lv in ("staging", "develop"):
            self.assertIn("block 6 hotter", self.read("svc", lv, "n.txt"))
        self.assertIn("block 1 pr2", self.read("svc", "develop", "n.txt"))

    def test_dropped_hotfix_is_down_picked_in_a_pr_then_healed(self):
        hot, = self.stranded(("block 6\n", "block 6 hot\n"))
        self.assertEqual(self.run_to("main", "s1"), 0, self.out)
        text = self.read("svc", "develop", "n.txt")
        self.assertIn("block 6 hot", text)
        self.assertIn("block 1 pr2", text)
        down, = self.downs()
        self.assertEqual((down["baseRefName"], down["state"]), ("develop", "MERGED"))
        bare, n = self.gh.remotes["org/svc"], down["number"]
        self.assertTrue(git(bare, "log", "develop", "-F", f"--grep=cherry picked from commit {hot}", "--format=%H"))
        git(bare, "merge-base", "--is-ancestor", "staging", "develop")
        steps = self.steps()
        for st in ("ci ok", "downpick ok"):
            self.assertEqual(steps.count(f"develop svc #{n} {st}"), 1, steps)
        self.assertLess(steps.index(f"develop svc #{n} downpick ok"),
                        next(i for i, s in enumerate(steps) if re.match(r"develop svc #\d+ backmerge ok", s)))

    def test_down_pick_survives_a_kill_after_each_action(self):
        for name in ("pr_create", "merge"):
            with self.subTest(name):
                self.tearDown()
                self.setUp()
                self.stranded(("block 6\n", "block 6 hot\n"))
                real, hit = getattr(self.gh, name), []

                def call(*a, real=real, hit=hit):
                    r = real(*a)
                    if not hit and any("/down-" in p["headRefName"] and (name == "pr_create" or p["state"] == "MERGED")
                                       for p in self.gh.prs.values()):
                        hit.append(1)
                        raise Crash()
                    return r
                setattr(self.gh, name, call)
                with self.assertRaises(Crash):
                    self.run_to("main", "s1")
                run = os.listdir(os.path.join(self.t, "ship", "runs"))[0]
                self.assertEqual(self.ship("resume", run), 0, self.out)
                self.assertEqual(len(self.downs()), 1)
                self.assertIn("block 6 hot", self.read("svc", "develop", "n.txt"))
                self.assertEqual(self.steps().count(f"develop svc #{self.downs()[0]['number']} downpick ok"), 1)

    def test_hotfix_landing_after_a_killed_down_pick_push_joins_its_branch(self):
        self.stranded(("block 6\n", "block 6 hot\n"))
        real = self.gh.pr_create

        def call(slug, base, head, *a):
            if "/down-" in head:
                raise Crash()
            return real(slug, base, head, *a)
        self.gh.pr_create = call
        with self.assertRaises(Crash):
            self.run_to("main", "s1")
        self.gh.pr_create = real
        self.hotfix("svc", "staging", "n.txt", "block 6 hot\n", "block 6 hotter\n", "late")
        run = os.listdir(os.path.join(self.t, "ship", "runs"))[0]
        self.assertEqual(self.ship("resume", run), 0, self.out)
        self.assertEqual(len(self.downs()), 1)
        self.assertIn("block 6 hotter", self.read("svc", "develop", "n.txt"))

    def test_down_pick_of_a_hotfix_amended_on_the_higher_level(self):
        """The lost edit builds on an earlier hotfix commit: the pair is carried, in order."""
        self.stranded(("block 6\n", "block 6 hot\n"), ("block 6 hot\n", "block 6 hotter\n"))
        self.assertEqual(self.run_to("main", "s1"), 0, self.out)
        self.assertIn("block 6 hotter\n", self.read("svc", "develop", "n.txt"))
        self.assertEqual(len(self.downs()), 1)

    def test_down_pick_never_brings_back_what_the_higher_level_reverted(self):
        """The hotfix also wrote block 4, reverted since: develop must not get that edit."""
        self.stranded(("block 4\nblock 5\nblock 6\n", "block 4 bad\nblock 5\nblock 6 hot\n"),
                      ("block 4 bad\n", "block 4\n"))
        self.assertEqual(self.run_to("main", "s1"), 0, self.out)
        text = self.read("svc", "develop", "n.txt")
        self.assertIn("block 6 hot", text)
        self.assertNotIn("bad", text)

    def test_an_open_down_pick_the_higher_level_reverted_since_is_not_merged(self):
        """11.2-r5-02: the run dies with the down PR open, then staging drops the hotfix."""
        hot, = self.stranded(("block 6\n", "block 6 hot\n"))
        real = self.gh.pr_create

        def call(slug, base, head, *a):
            n = real(slug, base, head, *a)
            if "/down-" in head:
                raise Crash()
            return n
        self.gh.pr_create = call
        with self.assertRaises(Crash):
            self.run_to("main", "s1")
        self.gh.pr_create = real
        self.hotfix("svc", "staging", "n.txt", "block 6 hot\n", "block 6\n", "drop it")
        run = os.listdir(os.path.join(self.t, "ship", "runs"))[0]
        self.assertEqual(self.ship("resume", run), 1)
        self.assertIn("is stale: it would bring back 1 edit(s) of " + hot[:10] + " in n.txt", self.stop())
        self.assertEqual(self.downs()[0]["state"], "OPEN")
        self.assertNotIn("block 6 hot", self.read("svc", "develop", "n.txt"))

    def test_a_revert_during_the_down_picks_checks_refuses_its_merge(self):
        """staging drops the hotfix after the down PR was judged fresh, before it merges."""
        self.stranded(("block 6\n", "block 6 hot\n"))
        real, moved = self.gh.checks, []

        def checks(slug, n):
            if "/down-" in self.gh.prs[(slug, n)]["headRefName"] and not moved:
                moved.append(n)
                self.hotfix("svc", "staging", "n.txt", "block 6 hot\n", "block 6\n", "drop it")
            return real(slug, n)
        self.gh.checks = checks
        self.assertEqual(self.run_to("main", "s1"), 1)
        self.assertTrue(moved)
        self.assertIn("is stale: it would bring back", self.stop())
        self.assertEqual(self.downs()[0]["state"], "OPEN")
        self.assertNotIn("block 6 hot", self.read("svc", "develop", "n.txt"))

    def test_a_revert_as_the_down_pick_merges_is_not_called_healed(self):
        self.stranded(("block 6\n", "block 6 hot\n"))

        def hook(slug, base, n):
            if "/down-" in self.gh.prs[(slug, n)]["headRefName"]:
                self.gh.on_merge = None
                self.hotfix("svc", "staging", "n.txt", "block 6 hot\n", "block 6\n", "drop it")
        self.gh.on_merge = hook
        self.assertEqual(self.run_to("main", "s1"), 1)
        self.assertIn("merged into develop, but staging has changed since", self.stop())
        self.hotfix("svc", "develop", "n.txt", "block 6 hot\n", "block 6\n", "drop it here too")
        run = os.listdir(os.path.join(self.t, "ship", "runs"))[0]
        self.assertEqual(self.ship("resume", run), 0, self.out)
        self.assertNotIn("block 6 hot", self.read("svc", "develop", "n.txt"))

    def test_a_locked_branch_only_a_heal_writes_stops_the_plan(self):
        self.config({"svc": ""}, levels=("develop", "main"))
        with mock.patch.object(ship.rules_lib, "branch_locked", lambda gh, slug, lv: (lv == "develop", "")):
            self.assertEqual(self.ship("plan", "--config", self.cfg, "--to", "main", "s1"), 1)
        self.assertIn("svc: branch develop is locked", self.stop())

    def closed(self, *edges):
        bare = self.gh.remotes["org/svc"]
        for hi, lo in edges:
            self.assertEqual(subprocess.run(["git", "-C", bare, "merge-base", "--is-ancestor", hi, lo]).returncode, 0,
                             (hi, lo))

    def advance(self, when, level="main"):
        """Push one hotfix to `level` inside the first merge into `when` that comes from a heal."""
        def hook(slug, base, n):
            if base == when and "/heal-" in self.gh.prs[(slug, n)]["headRefName"]:
                self.gh.on_merge = None
                self.hotfix("svc", level, "a.txt", "line 9\n", "line 9 late\n", "late")
        self.gh.on_merge = hook

    def test_a_higher_tip_that_moves_during_its_heal_is_healed_again(self):  # 11.2-r5-03
        for when in ("staging", "develop"):  # during its own heal, and during the edge below
            with self.subTest(when):
                self.tearDown()
                self.setUp()
                self.advance(when)
                self.assertEqual(self.run_to("main", "s1"), 0, self.out)
                self.assertIsNone(self.gh.on_merge)
                self.closed(("main", "staging"), ("staging", "develop"))
                self.assertIn("line 9 late", self.read("svc", "develop", "a.txt"))

    def test_a_resume_after_a_merged_heal_observes_the_higher_tip_again(self):  # 11.2-r6-02
        self.gh.crash_on = None

        def hook(slug, base, n):
            if "/heal-main-" in self.gh.prs[(slug, n)]["headRefName"]:
                self.gh.on_merge = None
                raise Crash()
        self.gh.on_merge = hook
        with self.assertRaises(Crash):
            self.run_to("main", "s1")
        self.hotfix("svc", "main", "a.txt", "line 9\n", "line 9 late\n", "late")
        run = os.listdir(os.path.join(self.t, "ship", "runs"))[0]
        self.assertEqual(self.ship("resume", run), 0, self.out)
        self.closed(("main", "staging"), ("staging", "develop"))

    def test_a_repo_without_staging_heals_main_into_develop(self):  # 11.2-r8-01
        self.config({"svc": ""}, levels=("develop", "main"))
        self.hotfix("svc", "main", "a.txt", "line 25\n", "line 25 hot\n")
        self.assertEqual(self.run_to("main", "s1"), 0, self.out)
        self.closed(("main", "develop"))
        self.assertIn("line 25 hot", self.read("svc", "develop", "a.txt"))

    def test_down_pick_conflict_stops_naming_commit_and_files(self):
        hot, = self.stranded(("block 1\n", "block 1 hot\n"))
        self.assertEqual(self.run_to("main", "s1"), 1)
        self.assertIn(f"heal would drop hotfix {hot[:10]} (hot 0)", self.stop())
        self.assertIn("down-pick onto develop conflicts in n.txt", self.stop())
        self.assertEqual(self.downs(), [])

    def test_down_pick_with_red_ci_stops_naming_commit_and_files(self):
        hot, = self.stranded(("block 6\n", "block 6 hot\n"))
        real = self.gh.checks

        def checks(slug, n):
            rows = real(slug, n)
            if "/down-" in self.gh.prs[(slug, n)]["headRefName"]:
                rows = [dict(r, state="FAILURE") for r in rows]
            return rows
        self.gh.checks = checks
        self.assertEqual(self.run_to("main", "s1"), 1)
        self.assertIn("gating check(s) failed", self.stop())
        self.assertIn(hot[:10], self.stop())
        self.assertIn("n.txt", self.stop())
        self.assertNotIn("hot", self.read("svc", "develop", "n.txt"))

    def test_hotfix_merge_resolution_is_down_picked_with_m1(self):
        """Only the merge commit holds the edit: it goes down as a `-m 1` pick."""
        self.stranded()
        w = self.src["svc"]
        git(w, "fetch", "-q", "origin")
        git(w, "checkout", "-q", "-B", "side", "origin/staging")
        self.edit("svc", "side.txt", "", "side\n")
        git(w, "add", "-A")
        git(w, "commit", "-qm", "side")
        git(w, "checkout", "-q", "--detach", "origin/staging")
        git(w, "merge", "-q", "--no-ff", "--no-commit", "side")
        self.edit("svc", "n.txt", "block 6\n", "block 6 evil\n")
        git(w, "commit", "-qam", "merge side with an edit")
        evil = git(w, "rev-parse", "HEAD")
        git(w, "push", "-q", "origin", "HEAD:refs/heads/staging")
        self.assertEqual(self.run_to("main", "s1"), 0, self.out)
        self.assertIn("block 6 evil", self.read("svc", "develop", "n.txt"))
        self.assertTrue(git(self.gh.remotes["org/svc"], "log", "develop", "-F",
                            f"--grep=cherry picked from commit {evil}", "--format=%H"))

    def test_content_changing_heal_waits_for_and_proves_its_deploy(self):  # 11.1-efix item 3
        self.tearDown()
        self.setUp_cd()
        self.hotfix("svc", "main", "a.txt", "line 25\n", "line 25 hot\n")
        cd, real_cd = [], self.gh.cd_run

        def cd_run(slug, branch, sha, workflow):  # each CD is pending once: the run must wait for it
            cd.append((branch, sha))
            return "pending" if cd.count((branch, sha)) == 1 else real_cd(slug, branch, sha, workflow)
        self.gh.cd_run = cd_run
        served, real_serving = [], self.host.serving

        def serving(env, rc):
            o = real_serving(env, rc)
            served.append((env, o["upstreams"][0]["image"]))
            return o
        self.host.serving = serving
        self.assertEqual(self.run_to("main", "s1"), 0, self.out)
        heals = {p["baseRefName"]: p for (_, n), p in self.gh.prs.items() if p["headRefName"].startswith("ship/")
                 and "/heal-" in p["headRefName"]}
        self.assertEqual(set(heals), {"staging", "develop"}, heals)
        steps = self.steps()
        for lv, pr in heals.items():
            sha, n = pr["mergeCommit"], pr["number"]
            self.assertTrue(git(self.gh.remotes["org/svc"], "diff", "--name-only", f"{sha}^1", sha),
                            f"the {lv} heal must change content")
            self.assertGreaterEqual(cd.count((lv, sha)), 2, f"{lv} heal CD not waited on: {cd}")
            self.assertIn((lv, f"r/x:sha-{sha[:7]}"), served, f"{lv} heal deploy not proven on its merge sha")
            for st in ("backmerge ok", "cd ok", "deploy ok"):
                self.assertIn(f"{lv} svc #{n} {st}", steps)
        # staging's heal deploy is proven before the develop heal starts
        self.assertLess(steps.index(f"staging svc #{heals['staging']['number']} deploy ok"),
                        steps.index(f"develop svc #{heals['develop']['number']} ci ok"), steps)

    def test_heal_landed_inside_another_pr_is_proven_by_the_outer_merge(self):  # consultation #443 in #448
        self.tearDown()
        self.setUp_cd()
        self.hotfix("svc", "main", "a.txt", "line 25\n", "line 25 hot\n")
        bare, red = self.gh.remotes["org/svc"], [True]

        def checks():
            p = [v for v in self.gh.prs.values() if v["state"] == "OPEN" and v["baseRefName"] == "develop"]
            return [{"name": "test", "state": "FAILURE" if p and red[0] else "SUCCESS", "run_id": "1"}]
        self.gh.checks_of["org/svc"] = checks
        self.assertNotEqual(self.run_to("main", "s1"), 0)  # the develop heal is red
        run = next(ln.split()[1] for ln in self.out if ln.startswith("run "))
        heal = next(p for p in self.gh.prs.values() if p["baseRefName"] == "develop" and p["state"] == "OPEN")
        # someone's own PR carries the heal's branch plus a fix, while develop moves on both sides of it
        git(bare, "branch", "own", "develop")
        inner = bare_merge(bare, "own", heal["headRefName"], "carry the heal")
        fix = git(bare, "commit-tree", f"{inner}^{{tree}}", "-p", inner, "-m", "the fix")
        git(bare, "update-ref", "refs/heads/own", fix)
        self.hotfix("svc", "develop", "a.txt", "line 3\n", "line 3 before\n")
        outer = bare_merge(bare, "develop", "own", "Merge pull request #900 from own")
        self.hotfix("svc", "develop", "a.txt", "line 3 before\n", "line 3 after\n")
        heal.update(state="MERGED", mergeCommit=inner, headRefOid=git(bare, "rev-parse", heal["headRefName"]))
        red[0], asked = False, []

        def cd_run(slug, branch, sha, workflow):  # a push run exists for a pushed tip only
            asked.append((branch, sha))
            line = git(bare, "rev-list", "--first-parent", branch).split()
            return "success" if sha in line else None
        self.gh.cd_run = cd_run
        self.assertEqual(self.ship("resume", run), 0, self.out)
        dev = {s for b, s in asked if b == "develop"}  # later #0 proofs of the level tip (11.2-r6-01) may ask more
        self.assertIn(outer, dev)
        self.assertNotIn(inner, dev)  # no push carried it, so no CD run names it
        self.assertIn(f"develop svc #{heal['number']} deploy ok", self.steps())

    def setUp_cd(self):
        Fixture.setUp(self)
        self.repo("svc", {"a.txt": "".join(f"line {i}\n" for i in range(30)),
                          ".github/workflows/cd.yml": "on:\n  push:\n    branches: [develop, staging, main]\njobs: {}\n"})
        self.config({"svc": 'cd_workflow = ".github/workflows/cd.yml"'})
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("svc", 1)])

    def test_reverted_hotfix_on_higher_is_not_a_stop(self):
        self.hotfix("svc", "main", "a.txt", "line 25\n", "line 25 main\n")
        self.hotfix("svc", "main", "a.txt", "line 25 main\n", "line 25\n", "revert")
        self.hotfix("svc", "staging", "a.txt", "line 25\n", "line 25 staging\n")
        self.assertEqual(self.run_to("main", "s1"), 0, self.out)


class Contain(Fixture):
    def test_contain_excludes_x_picks_and_passes_a_kept_hotfix(self):
        self.repo("svc")
        m = self.feature("svc", 1, [("a.txt", "line 3\n", "line 3 one\n")])
        w = self.src["svc"]
        git(w, "fetch", "-q", "origin")
        git(w, "checkout", "-q", "--detach", "origin/main")
        git(w, "cherry-pick", "-x", "-m", "1", m)
        self.edit("svc", "a.txt", "line 9\n", "line 9 hot\n")
        git(w, "commit", "-qam", "hot")
        hot = git(w, "rev-parse", "HEAD")
        self.hotfix("svc", "staging", "a.txt", "line 3\n", "line 3 staging\n")  # conflicts with the pick only
        git(w, "merge", "-q", "--no-ff", "-X", "ours", "-m", "heal", hot)
        ship.contain(sl.Git(w), "origin/staging", hot, "HEAD", "origin/develop")  # pick lost under -X ours: excluded, no STOP
        self.assertIn("line 9 hot", open(os.path.join(w, "a.txt")).read())


    def test_criss_cross_bases_stop(self):  # r2-12
        w = tempfile.mkdtemp()
        git(w, "init", "-q", "-b", "x")
        for k, v in (("user.email", "t@t"), ("user.name", "t")):
            git(w, "config", k, v)
        open(os.path.join(w, "f"), "w").write("0\n")
        git(w, "add", "f")
        git(w, "commit", "-qm", "base")
        git(w, "branch", "y")
        for br, name in (("x", "fx"), ("y", "fy")):
            git(w, "checkout", "-q", br)
            open(os.path.join(w, name), "w").write(br + "\n")
            git(w, "add", name)
            git(w, "commit", "-qm", br)
        x1, y1 = git(w, "rev-parse", "x"), git(w, "rev-parse", "y")
        git(w, "checkout", "-q", "x")
        git(w, "merge", "-q", "--no-ff", "-m", "mx", y1)
        git(w, "checkout", "-q", "y")
        git(w, "merge", "-q", "--no-ff", "-m", "my", x1)
        with self.assertRaises(sl.Stop) as cm:
            ship.contain(sl.Git(w), "x", "y", "x", "x")
        self.assertIn("merge bases", str(cm.exception))

    def test_clean_clears_a_killed_merge(self):  # r1-27, r2-11 (heal and build both call it)
        w = tempfile.mkdtemp()
        git(w, "init", "-q", "-b", "a")
        for k, v in (("user.email", "t@t"), ("user.name", "t")):
            git(w, "config", k, v)
        for br, txt in (("a", "0\n"), ("b", "b\n"), ("a", "a\n")):
            if br == "b":
                git(w, "checkout", "-q", "-b", "b")
            elif txt == "a\n":
                git(w, "checkout", "-q", "a")
            open(os.path.join(w, "f"), "w").write(txt)
            git(w, "add", "f")
            git(w, "commit", "-qm", txt.strip())
        subprocess.run(["git", "-C", w, "merge", "-q", "b"], capture_output=True)  # conflicts, left half-done
        self.assertTrue(os.path.exists(os.path.join(w, ".git", "MERGE_HEAD")))
        ship.Engine.clean(sl.Git(w))
        self.assertFalse(os.path.exists(os.path.join(w, ".git", "MERGE_HEAD")))
        self.assertEqual(git(w, "status", "--porcelain"), "")


class Gates(Fixture):
    def setUp(self):
        super().setUp()
        self.repo("svc")
        self.config({"svc": ""})
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("svc", 1)])

    def test_output_format_one_line_per_step(self):
        self.assertEqual(self.run_to("main", "s1"), 0, self.out)
        steps = self.steps()
        self.assertEqual(len(steps), len(set(steps)), steps)
        for ln in self.out:
            self.assertTrue(LINE.match(ln) or re.match(r"^(plan |run |DONE )", ln), ln)
        self.assertIn("staging svc #1 pick ok", steps)
        self.assertIn("staging svc #101 ci ok", steps)
        self.assertIn("staging svc #101 merge ok", steps)
        self.assertIn("staging svc #101 deploy n/a", steps)
        self.assertTrue(self.out[-1].startswith("DONE "))

    def test_gating_checks_only_wait_and_report_checks_never_block(self):
        self.gh.checks_of["org/svc"] = [{"name": "test", "state": "SUCCESS", "run_id": "1"},
                                       {"name": "lint-report", "state": "FAILURE", "run_id": "2"}]
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)

    def test_flake_signature_reruns_then_unknown_failure_stops(self):
        state = {"n": 0}

        def checks():
            state["n"] += 1
            return [{"name": "test", "state": "FAILURE" if state["n"] == 1 else "SUCCESS", "run_id": "7"}]
        self.gh.checks_of["org/svc"] = checks
        self.gh.flake_log = "dial tcp: ECONNRESET"
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
        self.assertIn("staging svc #101 rerun ok", self.steps())
        self.assertEqual(self.gh.reruns, [("org/svc", "7")])

    def test_unknown_failure_stops_without_rerun(self):
        self.gh.checks_of["org/svc"] = [{"name": "test", "state": "FAILURE", "run_id": "7"}]
        self.gh.flake_log = "assertion failed"
        self.assertEqual(self.run_to("staging", "s1"), 1)
        self.assertIn("staging svc #101 ci fail", self.steps())
        self.assertEqual(self.gh.reruns, [])

    def test_flake_reruns_capped_at_two(self):
        self.gh.checks_of["org/svc"] = [{"name": "test", "state": "FAILURE", "run_id": "7"}]
        self.gh.flake_log = "ECONNRESET"
        self.assertEqual(self.run_to("staging", "s1"), 1)
        self.assertEqual(len(self.gh.reruns), 2)
        self.assertIn("flake reruns used up", self.stop())

    def test_a_rerun_batch_cut_off_half_way_is_still_charged(self):
        """11.2-r5-07: run 7 is re-run, run 8's answer is lost; each resume does the same again."""
        self.gh.checks_of["org/svc"] = [{"name": "test", "state": "FAILURE", "run_id": r} for r in ("7", "8")]
        self.gh.flake_log, real = "ECONNRESET", self.gh.rerun

        def rerun(slug, rid):
            if rid == "8":
                raise sl.Stop("gh run rerun: denied")
            real(slug, rid)
        self.gh.rerun = rerun
        self.assertEqual(self.run_to("staging", "s1"), 1)
        run = next(ln.split()[1] for ln in self.out if ln.startswith("run "))
        for _ in range(3):
            self.out.clear()
            self.assertEqual(self.ship("resume", run), 1)
        self.assertEqual(self.gh.reruns, [("org/svc", "7")] * 2)
        self.assertIn("flake reruns used up", self.stop())

    def test_moved_pr_base_updates_branch_and_rewaits(self):
        moved = {"done": False}

        def checks():
            if not moved["done"]:
                moved["done"] = True
                self.hotfix("svc", "staging", "a.txt", "line 28\n", "line 28 moved\n")
            return [{"name": "test", "state": "SUCCESS", "run_id": "1"}]
        self.gh.checks_of["org/svc"] = checks
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
        self.assertEqual(self.gh.updates, [("org/svc", 101)])
        self.assertIn("staging svc #101 update ok", self.steps())

    # D64: no --admin, ever. A review-only bot identity approves; GitHub enforces checks + freshness.
    def blocked_on_review(self, token="tok-S3CRET"):
        self.gh.mstate[("org/svc", 101)] = "BLOCKED"
        app_dir = tempfile.mkdtemp()  # empty: the real reviewer_token STOPs on the missing app.json
        with open(self.cfg, "a") as fh:
            fh.write(f'[reviewer]\napp_dir = "{app_dir}"\n')
        if token is not None:
            p = mock.patch.object(sl, "reviewer_token", lambda cfg, slug: token)
            p.start()
            self.addCleanup(p.stop)

    def test_review_required_is_approved_by_the_reviewer_identity_never_admin(self):
        self.blocked_on_review()
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
        self.assertIn(("approve", "org/svc", 101), self.gh.calls)
        self.assertIn(("merge", "org/svc", 101), self.gh.calls)
        self.assertIn("staging svc #101 approve ok", self.steps())

    def test_a_push_after_judging_is_never_approved(self):  # 11.1-r6-01
        self.blocked_on_review(token=None)
        moved = []

        def token_then_push(cfg, slug):  # a push lands while the token is minted
            bare, p = self.gh.remotes["org/svc"], self.gh.prs[("org/svc", 101)]
            tip = git(bare, "rev-parse", p["headRefName"])
            c = git(bare, "commit-tree", tip + "^{tree}", "-p", tip, "-m", "late push")
            git(bare, "update-ref", "refs/heads/" + p["headRefName"], c)
            moved.append(c)
            return "tok"
        with mock.patch.object(sl, "reviewer_token", token_then_push):
            self.assertEqual(self.run_to("staging", "s1"), 1, self.out)
        self.assertTrue(moved)
        self.assertNotIn(moved[0], [sha for _, _, sha in self.gh.approvals], "approved an unjudged head")
        self.assertIn("could not approve", self.stop())
        self.assertFalse([c for c in self.gh.calls if c[0] == "merge"])

    def test_no_reviewer_identity_stops_cleanly(self):
        self.blocked_on_review(token=None)
        self.assertEqual(self.run_to("staging", "s1"), 1)
        self.assertIn("no reviewer identity", self.stop())
        self.assertFalse([c for c in self.gh.calls if c[0] in ("approve", "merge")])

    def test_reviewer_identity_failure_stops_before_any_merge(self):
        self.blocked_on_review(token=None)
        def boom(cfg, slug):
            raise sl.Stop("reviewer identity: the promote App is not installed on org (HTTP 404) — install it there")
        with mock.patch.object(sl, "reviewer_token", boom):
            self.assertEqual(self.run_to("staging", "s1"), 1)
        self.assertIn("not installed on org", self.stop())
        self.assertFalse([c for c in self.gh.calls if c[0] in ("approve", "merge")])

    def test_failed_approval_stops_and_never_prints_the_token(self):
        self.blocked_on_review()
        self.gh.approve_err = "HTTP 422: Can not approve your own pull request"
        self.assertEqual(self.run_to("staging", "s1"), 1)
        self.assertIn("could not approve", self.stop())
        self.assertNotIn("S3CRET", "\n".join(self.out))
        self.assertFalse([c for c in self.gh.calls if c[0] == "merge"])

    def test_blocked_for_another_reason_stops_without_admin(self):
        self.gh.mstate[("org/svc", 101)] = "DIRTY"
        self.assertEqual(self.run_to("staging", "s1"), 1)
        self.assertIn("never uses --admin", self.stop())
        self.assertFalse([c for c in self.gh.calls if c[0] == "merge"])

    @staticmethod
    def approve_adapter(heads, post_rc=0, post_err=""):
        """The real GitHub.approve over a fake gh: `heads` are the PR heads successive views
        return; the review POST answers post_rc/post_err. (ok, err, posts)."""
        posts, heads = [], list(heads)

        def fake(cmd, timeout=300, env=None):
            if cmd[1:3] == ["pr", "view"]:
                return 0, json.dumps({"number": 5, "state": "OPEN", "headRefOid": heads.pop(0)}), ""
            posts.append((cmd, env))
            return post_rc, "", post_err
        with mock.patch.object(sl, "sh", fake):
            ok, err = sl.GitHub().approve("org/svc", 5, "tok-S3CRET", "a" * 40)
        return ok, err, posts

    def test_approve_puts_the_token_only_in_gh_env(self):
        ok, err, posts = self.approve_adapter(["a" * 40], 1, "bad credentials for tok-S3CRET")
        self.assertFalse(ok)
        (cmd, env), = posts
        self.assertNotIn("tok-S3CRET", " ".join(cmd) + err)
        self.assertEqual(env["GH_TOKEN"], "tok-S3CRET")
        self.assertIn("event=APPROVE", cmd)

    def test_approve_is_pinned_to_the_judged_sha(self):  # 11.1-r6-01
        ok, err, posts = self.approve_adapter(["a" * 40, "a" * 40])
        self.assertEqual((ok, err), (True, ""))
        (cmd, _), = posts
        self.assertIn("commit_id=" + "a" * 40, cmd)
        self.assertIn("repos/org/svc/pulls/5/reviews", cmd)

    def test_approve_refuses_a_head_that_moved_before_posting(self):  # 11.1-r6-01
        ok, err, posts = self.approve_adapter(["b" * 40])
        self.assertFalse(ok)
        self.assertIn("nothing approved", err)
        self.assertEqual(posts, [])

    def test_approve_refuses_a_head_that_moved_while_posting(self):  # 11.1-r6-01
        ok, err, posts = self.approve_adapter(["a" * 40, "b" * 40])
        self.assertFalse(ok)
        self.assertIn("moved to bbbbbbbbbbbb", err)
        self.assertEqual(len(posts), 1)

    def test_merge_502_rereads_the_pr_and_continues(self):
        self.gh.merge_err = "HTTP 502"
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
        self.assertEqual(len([c for c in self.gh.calls if c[0] == "merge"]), 2)  # promotion + heal

    def test_merges_are_always_merge_commits(self):
        gh = sl.GitHub()
        seen = []
        gh._act = lambda *a: seen.append(a) or (0, "", "")
        gh.merge("org/svc", 5)
        self.assertIn("--merge", seen[0])
        self.assertNotIn("--squash", seen[0])

    def test_push_hang_stops_with_agent_hint(self):
        w = self.src["svc"]
        git(w, "remote", "set-url", "origin", "ext::sleep 5")
        with mock.patch.dict(os.environ, {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "protocol.ext.allow",
                                          "GIT_CONFIG_VALUE_0": "always"}):
            with self.assertRaises(Stop) as cm:
                sl.Git(w, push_timeout=1).push("HEAD:refs/heads/x")
        self.assertIn("1Password SSH agent", str(cm.exception))

    def test_ci_none_level_proceeds_on_green_source_prs(self):
        with open(self.cfg) as fh:
            text = fh.read()
        text = text.replace('[repos.svc.levels.staging]\ngating = ["test"]', '[repos.svc.levels.staging]\nci = "none"')
        with open(self.cfg, "w") as fh:
            fh.write(text)
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
        self.assertIn("staging svc #101 ci n/a", self.steps())


class ProdGate(Fixture):
    def setUp(self):
        super().setUp()
        self.repo("svc")
        self.config({"svc": ""})
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.feature("svc", 2, [("c.txt", "", "pr2\n")])
        self.p = self.scope("s1", [("svc", 1)])

    def test_prod_gate_refuses_main_without_a_tty_yes(self):
        self.answer = None
        self.assertEqual(self.run_to("main", "s1"), 1)
        self.assertIn("needs Alex's yes on the engine's TTY", self.stop())
        self.assertEqual(self.gh.merges, [], "no yes, nothing written: not even staging")

    def test_prod_gate_refuses_a_no(self):
        self.answer = "no"
        self.assertEqual(self.run_to("main", "s1"), 1)
        self.assertIn("prod merge declined", self.stop())
        self.assertEqual(self.gh.merges, [])

    def test_prod_yes_is_asked_once_before_the_first_merge(self):
        seen = []
        self.gh.before_merge = lambda slug, n: seen.append(len(self.asked))
        self.assertEqual(self.run_to("main", "s1"), 0, self.out)
        self.assertEqual(len(self.asked), 1)
        self.assertTrue(seen and all(x == 1 for x in seen), seen)

    def test_prod_yes_is_asked_before_the_engine_reads_anything(self):  # Alex 2026-12-29
        seen = []
        real = ship.Engine.preflight
        with mock.patch.object(ship.Engine, "preflight", lambda eng, r: (seen.append(len(self.asked)), real(eng, r))):
            self.assertEqual(self.run_to("main", "s1"), 0, self.out)
        self.assertTrue(seen and all(x == 1 for x in seen), seen)
        self.assertEqual(len(self.asked), 1)

    def test_a_resume_keeps_the_yes_for_the_same_intent(self):  # Alex 2026-12-29
        rid_out = []
        real = ship.Engine.level

        def stop_once(eng, lv):
            if lv == "main" and not rid_out:
                rid_out.append(eng.run_id)
                raise Stop("simulated")
            return real(eng, lv)
        with mock.patch.object(ship.Engine, "level", stop_once):
            self.assertEqual(self.run_to("main", "s1"), 1)
            self.assertEqual(len(self.asked), 1)
            self.answer = None  # no TTY now: a resume that asked would STOP
            self.assertEqual(self.ship("resume", rid_out[0]), 0, self.out)
        self.assertEqual(len(self.asked), 1, "the resume did not ask again")
        self.assertIn("main", [b for _, b, _ in self.gh.merges])

    def test_a_kept_yes_is_for_one_intent_only(self):  # Alex 2026-12-29
        self.answer = None
        self.assertEqual(self.run_to("main", "s1"), 1)
        rid = next(ln.split()[1] for ln in self.out if ln.startswith("run "))
        with open(os.path.join(self.t, "ship", "runs", rid, "journal.jsonl"), "a") as fh:
            fh.write(json.dumps({"event": "prod-confirm", "hash": "0" * 64}) + "\n")
        self.assertEqual(self.ship("resume", rid), 1)
        self.assertIn("needs Alex's yes", self.out[-1])
        self.assertNotIn("main", [b for _, b, _ in self.gh.merges])

    def test_the_run_is_locked_while_it_asks(self):  # 13.3-ship-r1-04
        """A resume of it in another terminal neither asks nor takes it over: here it gets in while the prompt stands."""
        inner = []

        def ask(prompt):
            rid = next(ln.split()[1] for ln in self.out if ln.startswith("run "))
            if not inner:
                inner.append(None)
                inner[0] = ship.main(["resume", rid], gh=self.gh, host=self.host, ask=ask, out=self.out.append)
            self.asked.append(prompt)
            return "no"
        self.assertEqual(ship.main(["run", "--config", self.cfg, "--to", "main", "s1"], gh=self.gh, host=self.host, ask=ask, out=self.out.append), 1)
        self.assertEqual((inner, len(self.asked)), ([1], 1))
        self.assertIn("another ship.py process is driving this run", self.stop())

    def test_a_resume_refuses_another_repo_under_the_same_name(self):  # 13.3-ship-r1-06
        self.answer = None
        self.assertEqual(self.run_to("main", "s1"), 1)
        rid = next(ln.split()[1] for ln in self.out if ln.startswith("run "))
        with open(self.cfg) as fh:
            was = fh.read()
        with open(self.cfg, "w") as fh:
            fh.write(was.replace('slug = "org/svc"', 'slug = "org/else"'))
        self.assertEqual(self.ship("resume", rid), 1)
        self.assertIn("svc was org/svc when this run was planned and is org/else", self.out[-1])
        self.assertEqual(self.gh.merges, [])
        path = os.path.join(self.t, "ship", "runs", rid, "run.json")
        with open(path) as fh:
            spec = json.load(fh)
        del spec["slugs"]  # a run planned before this was kept: nothing to compare, it resumes as it always did
        with open(path, "w") as fh:
            json.dump(spec, fh)
        with open(self.cfg, "w") as fh:
            fh.write(was)
        self.answer = "yes"
        self.assertEqual(self.ship("resume", rid), 0, self.out)

    def test_a_resume_refuses_a_repo_that_goes_out_another_way(self):  # 13.3-ship-r2-01
        """After the yes the repo gets a script of its own, or loses a level: the kept yes was not for that."""
        def boom(eng, lv):
            raise Stop("simulated")
        with mock.patch.object(ship.Engine, "level", boom):
            self.assertEqual(self.run_to("main", "s1"), 1)
        rid = next(ln.split()[1] for ln in self.out if ln.startswith("run "))
        real = ship.load_config

        def scripted(path):
            cfg = real(path)
            cfg["repos"]["svc"]["script"] = "/bin/echo"
            return cfg

        def short(path):
            cfg = real(path)
            del cfg["repos"]["svc"]["levels"]["main"]
            return cfg
        for changed in (scripted, short):
            with self.subTest(changed.__name__), mock.patch.object(ship, "load_config", changed), \
                    mock.patch.object(ship.Engine, "run", side_effect=AssertionError("it went on")):
                self.assertEqual(self.ship("resume", rid), 1)
                self.assertIn("svc is promoted another way", self.out[-1])
        self.assertEqual(self.ship("resume", rid), 0, self.out)
        self.assertEqual(len(self.asked), 1)

    def test_the_after_script_is_in_the_hash_with_the_card_way_on(self):  # 13.1; off, the hash and the words are the ones before
        gh, spec, seen = self.gh, {"scopes": ["s1"], "to": "main"}, {}
        for on in ("", "1"):
            for script in ("", "/bin/echo"):
                self.config({"svc": ""}, extra="")
                if script:
                    with open(self.cfg, "a") as fh:
                        fh.write(f'[after.main]\nscript = "{script}"\n')
                with mock.patch.dict(os.environ, SHIP_PROD_CARD=on):
                    seen[on, script] = ship.make_intent_hash(ship.load_config(self.cfg), gh, spec["scopes"], None, spec)
                    self.assertEqual("after script" in str(ship.IntentChanged("yes")), bool(on))
        self.assertEqual(seen["", "/bin/echo"], seen["", ""])
        self.assertEqual(seen["1", ""], seen["", ""])
        self.assertNotEqual(seen["1", "/bin/echo"], seen["1", ""])

    def test_a_run_is_locked_before_its_id_can_be_seen(self):  # 13.3-ship-r2-11
        inner = []

        def out(line):
            self.out.append(line)
            if line.startswith("run ") and not inner:
                inner.append(None)
                inner[0] = self.ship("resume", line.split()[1])
        self.answer = "no"
        self.assertEqual(ship.main(["run", "--config", self.cfg, "--to", "main", "s1"], gh=self.gh, host=self.host, ask=lambda p: self.asked.append(p) or "no", out=out), 1)
        self.assertEqual((inner, len(self.asked)), ([1], 1))
        self.assertIn("another ship.py process is driving this run", self.stop())

    def test_a_resume_says_what_was_decided_before_it_can_stop(self):  # 13.3-ship-r2-10
        self.answer = "no"
        self.assertEqual(self.run_to("main", "s1"), 1)
        rid = next(ln.split()[1] for ln in self.out if ln.startswith("run "))
        for name in ("validate", "scope_rows"):
            told = []
            gc.collect()                                              # the run before let go of its lock, as its process would
            with self.subTest(name), mock.patch.object(ship.prod_yes, "settle", lambda eng, es: told.append(eng._held is not None)), \
                    mock.patch.object(ship, name, side_effect=Stop("GitHub is away")):
                self.assertEqual(self.ship("resume", rid), 1)
                self.assertEqual(told, [True])

    def test_a_path_that_starts_with_a_space(self):  # 13.3-ship-r2-03
        """The first of the list, so nothing but the raw output has its space."""
        self.feature("svc", 5, [(" a/migrations/1.sql", "", "select 1;\n")])
        g = ship.sl.Git(ship.load_config(self.cfg)["repos"]["svc"]["path"])
        g.run("fetch", "-q", "origin")
        tip = g.run("log", "--all", "-1", "--no-merges", "--format=%H", "--", " a/migrations/1.sql")
        self.assertEqual(ship.changed(g, f"{tip}^1", tip), [" a/migrations/1.sql"])

    def test_two_scopes_that_name_one_pr_name_it_once(self):  # 13.3-ship-r1-19
        self.scope("s2", [("svc", 1), ("svc", 2)])
        self.answer = "no"
        self.assertEqual(self.run_to("main", "s1", "s2"), 1)
        self.assertIn("svc [1, 2]", self.asked[0])

    def test_a_migration_whose_name_holds_a_space_or_an_accent(self):  # 13.3-ship-r1-07
        for n, name in ((3, "migrations/2 add é.sql"), (4, "migrations/3 plain.sql")):
            self.feature("svc", n, [(name, "", "select 1;\n")])
        self.scope("s3", [("svc", 3), ("svc", 4)])
        self.answer = "no"
        self.assertEqual(self.run_to("main", "s3"), 1)
        self.assertIn("migrations ['svc:migrations/2 add é.sql', 'svc:migrations/3 plain.sql']", self.asked[0])

    def test_a_path_that_is_no_text_stays_the_same_bytes(self):  # 13.3-yes-r1-18, r2-10
        g = ship.sl.Git(ship.load_config(self.cfg)["repos"]["svc"]["path"])
        put = lambda *a, inp: subprocess.run(["git", "-C", g.path, *a], input=inp, check=True, capture_output=True).stdout.decode().strip()
        names = [b"a\rb.sql", b"\xff.sql"]
        blob = put("hash-object", "-w", "--stdin", inp=b"select 1;\n")
        tree = put("mktree", "-z", inp=b"".join(b"100644 blob %s\t%s\0" % (blob.encode(), n) for n in names))
        empty = put("mktree", inp=b"")
        self.assertEqual(ship.changed(g, empty, tree), ["a\rb.sql", "\udcff.sql"])
        self.assertEqual(g.run("rev-parse", tree + ":\udcff.sql"), blob)          # and git finds it again by that name
        ship.sl.intent_hash({"scopes": ["s1"], "prs": {"svc": [1]}, "migrations": ["svc:\udcff.sql"], "after": []})
        with open(self.t + "/out", "w", encoding="utf-8") as fh, contextlib.redirect_stdout(fh):
            ship.say("plan: migrations svc:\udcff.sql")
        self.assertEqual(open(self.t + "/out").read(), "plan: migrations svc:\\udcff.sql\n")

    def test_a_stop_and_a_done_notify(self):  # Alex 2026-12-29
        calls = []

        def boom(eng, lv):
            raise Stop("simulated")
        with mock.patch.object(ship, "notify", lambda t, b: calls.append((t, b))):
            self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
            with mock.patch.object(ship.Engine, "level", boom):
                self.assertEqual(self.run_to("staging", "s1"), 1)
        self.assertTrue(calls[0][0].startswith("ship DONE "), calls)
        self.assertTrue(calls[1][0].startswith("ship STOP ") and "simulated" in calls[1][1], calls)

    def test_a_staging_run_never_asks(self):
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
        self.assertEqual(self.asked, [])

    def after_script(self, rc):
        log, path = os.path.join(self.tmp.name, "after.log"), os.path.join(self.tmp.name, "after.sh")
        with open(path, "w") as fh:
            fh.write(f"#!/bin/sh\necho \"$@\" >> {log}\nexit {rc}\n")
        os.chmod(path, 0o755)
        with open(self.cfg, "a") as fh:
            fh.write(f'\n[after.main]\nscript = "{path}"\n')
        return log, path

    def test_after_script_runs_once_main_is_done_and_is_named_in_the_prompt(self):
        log, path = self.after_script(0)
        self.assertEqual(self.run_to("main", "s1"), 0, self.out)
        with open(log) as fh:
            self.assertEqual(fh.read(), "svc\n")
        self.assertIn(f"then runs {path}", self.asked[0])
        self.assertIn("main svc #0 after ok", self.out)

    def test_after_script_is_not_run_by_a_staging_run(self):
        log, _ = self.after_script(0)
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
        self.assertFalse(os.path.exists(log))

    def test_an_after_script_that_cannot_run_stops_before_anything_moves(self):
        _, path = self.after_script(0)
        os.chmod(path, 0o644)
        self.assertEqual(self.run_to("main", "s1"), 1)
        self.assertIn("is missing or not executable", self.stop())
        self.assertEqual((self.gh.merges, self.asked), ([], []))

    def test_the_after_script_gets_its_own_time_limit(self):
        _, path = self.after_script(0)
        real, seen = sl.sh, []

        def spy(cmd, timeout=300, env=None):
            if cmd[0] == path:
                seen.append(timeout)
            return real(cmd, timeout=timeout, env=env)
        with mock.patch.object(sl, "sh", spy):
            self.assertEqual(self.run_to("main", "s1"), 0, self.out)
        self.assertEqual(seen, [480 * 60])  # footprint-deploy alone may take 230 + 20 min, plus its queue

    def test_a_failing_after_script_stops(self):
        self.after_script(3)
        self.assertEqual(self.run_to("main", "s1"), 1)
        self.assertIn("exited 3", self.stop())
        self.assertIn("main", [b for _, b, _ in self.gh.merges])

    def test_prod_gate_refuses_after_intent_changed(self):
        def grow(slug, base, n):
            if base == "staging":
                with open(self.p) as fh:
                    text = fh.read()
                with open(self.p, "w") as fh:
                    fh.write(sl.prblock_add(text, ["develop", "staging", "main"], "svc", 2, "1.2", "pr 2"))
        self.gh.on_merge = grow
        self.assertEqual(self.run_to("main", "s1"), 1)
        self.assertIn("intent (scopes, PRs, repos, migrations) changed", self.stop())
        self.assertEqual(len(self.asked), 1)
        self.assertNotIn("main", [b for _, b, _ in self.gh.merges])

    def test_intent_stop_names_a_next_step_that_works(self):  # WellMed run 20261228-155627-0477
        """`resume` compares with the hash `run` stored, so it can only STOP again; the printed
        command must be a new run that finishes, with the stopped run's flags."""
        def grow(slug, base, n):
            self.gh.on_merge = None
            with open(self.p) as fh:
                text = fh.read()
            with open(self.p, "w") as fh:
                fh.write(sl.prblock_add(text, ["develop", "staging", "main"], "svc", 2, "1.2", "pr 2"))
        self.gh.on_merge = grow
        self.assertEqual(self.ship("run", "--config", self.cfg, "--to", "main", "--fast", "s1"), 1, self.out)
        old = self.stop().split()[1].rstrip(":")
        for _ in range(2):  # the old run stays refused, and says the same each time
            self.assertIn("intent (scopes, PRs, repos, migrations) changed", self.stop())
            self.assertNotIn("ship.py resume", self.stop())
            step = shlex.split(self.stop().split(" — then: ship.py ")[1])
            self.assertEqual(step, ["run", "--config", self.cfg, "--to", "main", "--fast", "s1"])
            self.out.clear()
            self.assertEqual(self.ship("resume", old), 1, self.out)
        self.out.clear()
        self.assertEqual(self.ship(*step), 0, self.out)
        self.assertEqual(len(self.asked), 2)  # the new intent got its own yes

    def test_prod_gate_rechecks_intent_after_the_yes(self):  # verify 11.1 prod-gate-token
        def ask(prompt):  # the block grows while the confirmation waits on the TTY
            self.asked.append(prompt)
            with open(self.p) as fh:
                text = fh.read()
            with open(self.p, "w") as fh:
                fh.write(sl.prblock_add(text, ["develop", "staging", "main"], "svc", 2, "1.2", "pr 2"))
            return "yes"
        main_merges = []
        self.gh.before_merge = lambda slug, n: main_merges.append(n) \
            if self.gh.prs[(slug, n)]["baseRefName"] == "main" else None
        rc = ship.main(["run", "--config", self.cfg, "--to", "main", "s1"], gh=self.gh, host=self.host, ask=ask,
                       out=self.out.append)
        self.assertEqual(rc, 1, self.out)
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(main_merges, [], "gh.merge must never be called for main")
        self.assertNotIn("main", [b for _, b, _ in self.gh.merges])
        self.assertIn("intent (scopes, PRs, repos, migrations) changed", self.stop())
        self.assertEqual(sum(1 for ln in self.out if ln.startswith("STOP")), 1)

    def test_intent_change_after_the_yes_and_before_the_main_merge_refuses(self):  # verify 11.1
        real = ship.Engine.baseline

        def baseline(eng, lv, repo, pr):  # the last read before the merge: the block grows here
            if lv == "main":
                with open(self.p) as fh:
                    text = fh.read()
                with open(self.p, "w") as fh:
                    fh.write(sl.prblock_add(text, ["develop", "staging", "main"], "svc", 2, "1.2", "pr 2"))
            return real(eng, lv, repo, pr)
        with mock.patch.object(ship.Engine, "baseline", baseline):
            self.assertEqual(self.run_to("main", "s1"), 1, self.out)
        self.assertEqual(len(self.asked), 1)
        self.assertNotIn("main", [b for _, b, _ in self.gh.merges])
        self.assertIn("changed since the yes", self.stop())

    def test_prod_gate_yes_merges_main_once_and_tip_move_continues(self):
        def move(slug, base, n):
            if base == "staging" and n == 101:  # the promotion, not the later heal into staging
                self.hotfix("svc", "main", "a.txt", "line 27\n", "line 27 hot\n")
        self.gh.on_merge = move
        self.assertEqual(self.run_to("main", "s1"), 0, self.out)
        self.assertEqual(len(self.asked), 1)
        self.assertIn("intent", self.asked[0])
        self.assertIn("main", [b for _, b, _ in self.gh.merges])

    def test_prod_gate_intent_hash_ignores_tips(self):
        a = sl.intent_hash({"scopes": ["s1"], "prs": {"svc": [2, 1]}, "migrations": []})
        b = sl.intent_hash({"scopes": ["s1"], "prs": {"svc": [1, 2]}, "migrations": []})
        c = sl.intent_hash({"scopes": ["s1"], "prs": {"svc": [1, 2]}, "migrations": ["svc:migrations/1.sql"]})
        none, script = (sl.intent_hash({"scopes": ["s1"], "prs": {"svc": [1, 2]}, "migrations": [], "after": x}) for x in ([], ["a.sh"]))
        self.assertEqual(a, none)
        self.assertNotEqual(a, script)
        self.assertEqual(a, b)
        self.assertNotEqual(b, c)


class Resume(Fixture):
    def test_crash_after_merge_before_record_resumes_without_double_merge(self):
        self.repo("svc")
        self.config({"svc": ""})
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("svc", 1)])
        self.gh.crash_on = ("org/svc", "staging")
        with self.assertRaises(Crash):
            self.run_to("main", "s1")
        run = next(ln.split()[1] for ln in self.out if ln.startswith("run "))
        self.assertNotIn("staging svc #101 merge ok", self.out)
        self.assertEqual(self.ship("resume", run), 0, self.out)
        self.assertEqual([b for _, b, _ in self.gh.merges].count("main"), 1)
        self.assertEqual([(s, b) for s, b, n in self.gh.merges if n == 101], [("org/svc", "staging")])
        self.assertIn("staging svc #101 merge ok", self.out)
        self.assertEqual(len(self.steps()), len(set(self.steps())))

    def test_resume_after_stop_does_not_reprint_done_steps(self):
        self.repo("svc")
        self.config({"svc": ""})
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("svc", 1)])
        self.answer = "no"
        self.assertEqual(self.run_to("main", "s1"), 1)
        run = next(ln.split()[1] for ln in self.out if ln.startswith("run "))
        first = list(self.steps())
        self.out.clear()
        self.answer = "yes"
        self.assertEqual(self.ship("resume", run), 0, self.out)
        self.assertFalse(set(first) & set(self.steps()), self.steps())


class Locks(Fixture):
    def setUp(self):
        super().setUp()
        self.w = self.repo("svc")

    def test_competing_lock_owners_one_wins(self):
        g = sl.Git(self.w)
        oid = sl.lock_take(g, "staging", "run-a", "alex", 12)
        with self.assertRaises(Stop) as cm:
            sl.lock_take(g, "staging", "run-b", "alex", 12)
        self.assertIn("locked by run run-a", str(cm.exception))
        self.assertIn("unlock --force", str(cm.exception))
        self.assertEqual(sl.lock_take(g, "staging", "run-a", "alex", 12), oid)  # same run, same host: adopt

    def test_expired_lock_is_reported_and_unlock_force_breaks_it(self):
        g = sl.Git(self.w)
        sl.lock_take(g, "staging", "old", "alex", 1, now=1000)
        with self.assertRaises(Stop) as cm:
            sl.lock_take(g, "staging", "new", "alex", 1)
        self.assertIn("expired", str(cm.exception))
        self.config({"svc": ""})
        self.assertEqual(self.ship("unlock", "--config", self.cfg, "--force"), 0)
        self.assertIn("unlock svc/staging: released run old", self.out[-1])
        sl.lock_take(g, "staging", "new", "alex", 1)

    def test_release_only_by_expected_oid(self):
        g = sl.Git(self.w)
        sl.lock_take(g, "staging", "run-a", "alex", 12)
        self.assertFalse(sl.lock_release(g, "staging", "0" * 40))
        self.assertEqual(sl.lock_read(g, "staging")[1]["run"], "run-a")

    def test_plan_names_a_held_level_and_refuses_only_an_expired_holder(self):
        self.config({"svc": ""})
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("svc", 1)])
        g = sl.Git(self.w)
        oid = sl.lock_take(g, "staging", "other", "alex", 12)
        self.assertEqual(self.ship("plan", "--config", self.cfg, "--to", "staging", "s1"), 0, self.out)
        self.assertIn("plan staging svc held by run other", "\n".join(self.out))
        sl.lock_release(g, "staging", oid)
        sl.lock_take(g, "staging", "dead", "alex", 1, now=1000)
        self.assertEqual(self.ship("plan", "--config", self.cfg, "--to", "staging", "s1"), 1)
        self.assertIn("locked by run dead", self.stop())


class LocksFreedOnStop(Fixture):
    """11.2-fix1 item 1: a run holds its locks only while its process drives it — a STOP, a crash or
    a signal releases every one, and resume takes them again or refuses naming the new holder."""

    def setUp(self):
        super().setUp()
        for r in ("gw", "svc"):
            self.repo(r)
        self.config({"gw": "", "svc": ""})
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.feature("svc", 2, [("c.txt", "", "pr2\n")])
        self.feature("gw", 3, [("d.txt", "", "pr3\n")])
        self.scope("s1", [("svc", 1), ("gw", 3)])
        self.scope("s2", [("svc", 2)])

    def holder(self, repo):
        """The run holding any lock of `repo`, whatever the level."""
        return next((info["run"] for _, info in sl.lock_list(sl.Git(self.src[repo])).values()), None)

    def stop_at_main(self):
        """STOP inside the first main merge: past the `yes`, main's locks held."""
        def refuse(slug, n):
            if self.gh.prs[(slug, n)]["baseRefName"] == "main":
                self.gh.before_merge = None
                raise ship.Stop("main merge refused by the test")
        self.gh.before_merge = refuse

    def stopped(self):
        self.stop_at_main()
        self.assertEqual(self.run_to("main", "s1"), 1)
        self.assertIn("main merge refused by the test", self.stop())
        return next(ln.split()[1] for ln in self.out if ln.startswith("run "))

    def test_stop_frees_the_repo_for_another_run_and_resume_finishes(self):
        run = self.stopped()
        self.assertEqual((self.holder("svc"), self.holder("gw")), (None, None))
        self.assertEqual(self.ship("plan", "--config", self.cfg, "--to", "staging", "s2"), 0, self.out)
        self.assertEqual(self.ship("resume", run), 0, self.out)
        self.assertEqual((self.holder("svc"), self.holder("gw")), (None, None))

    def test_resume_refuses_a_foreign_lock_and_leaves_only_that_one(self):
        run = self.stopped()
        sl.lock_take(sl.Git(self.src["svc"]), "main", "other", "bob", 12)
        with open(self.cfg) as fh:
            text = fh.read()
        with open(self.cfg, "w") as fh:
            fh.write("lock_wait_minutes = 0\n" + text)
        merges = list(self.gh.merges)
        self.out.clear()
        self.assertEqual(self.ship("resume", run), 1)
        self.assertIn("svc/main is locked by run other (bob on", self.stop())
        self.assertNotIn(("org/svc", "main"), [m[:2] for m in self.gh.merges[len(merges):]])  # gw may go on
        self.assertEqual((self.holder("gw"), self.holder("svc")), (None, "other"))  # gw was taken first, then freed

    def test_unhandled_exit_frees_every_lock(self):
        self.gh.crash_on = ("org/svc", "staging")
        with self.assertRaises(Crash):
            self.run_to("staging", "s1")
        self.assertEqual((self.holder("svc"), self.holder("gw")), (None, None))

    def test_terminate_signal_frees_every_lock(self):
        for sig in (signal.SIGTERM, signal.SIGHUP):
            self.addCleanup(signal.signal, sig, signal.signal(sig, signal.SIG_DFL))
        ship.exit_on_signals()
        held = []

        def die(slug, base, n):
            held.append(self.holder(slug.split("/")[1]))
            os.kill(os.getpid(), signal.SIGTERM)
        self.gh.on_merge = die
        with self.assertRaises(SystemExit) as cm:
            self.run_to("staging", "s1")
        self.assertEqual(cm.exception.code, 128 + signal.SIGTERM)
        self.assertTrue(held[0])
        self.assertEqual((self.holder("svc"), self.holder("gw")), (None, None))

    def test_a_signal_during_the_stop_release_still_frees_the_rest(self):
        real, hits = sl.lock_release, []

        def release(g, lv, oid):
            if lv != "main":  # the staging locks went before the main leg
                return real(g, lv, oid)
            hits.append(oid)
            if len(hits) == 1:
                raise SystemExit(143)
            return real(g, lv, oid)
        self.stop_at_main()
        with mock.patch.object(sl, "lock_release", release), self.assertRaises(SystemExit):
            self.run_to("main", "s1")
        self.assertTrue(hits)
        self.assertEqual((self.holder("svc"), self.holder("gw")), (None, None))

    def test_a_lock_that_will_not_release_is_named_beside_the_stop_reason(self):
        real = sl.lock_release
        with mock.patch.object(sl, "lock_release", lambda g, lv, oid: lv != "main" and real(g, lv, oid)):
            self.stop_at_main()
            self.assertEqual(self.run_to("main", "s1"), 1)
        self.assertIn("main merge refused by the test", self.stop())
        self.assertIn(f"ship.py unlock --config {self.cfg} --force gw/main", self.stop())


class LockFixture(Fixture):
    def setUp(self):
        super().setUp()
        self.w = self.repo("svc")
        self.config({"svc": ""})
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.feature("svc", 2, [("c.txt", "", "pr2\n")])
        self.scope("s1", [("svc", 1)])
        self.scope("s2", [("svc", 2)])
        self.g = sl.Git(self.w)

    def held(self):
        """{level: run} on the remote; None is an older engine's whole-repo lock."""
        return {lv: info["run"] for lv, (_, info) in sl.lock_list(self.g).items()}

    def old_lock(self, run="old-run", host="elsewhere", expires=4102444800):
        bare = self.gh.remotes["org/svc"]
        msg = json.dumps({"run": run, "owner": "bob", "host": host, "expires": expires})
        oid = git(bare, "commit-tree", git(bare, "hash-object", "-t", "tree", "-w", "--stdin", inp=""), "-m", msg)
        git(bare, "update-ref", "refs/ship/lock", oid)
        return oid

    def at_merge(self, level, act):
        """Run act() once, inside the first merge into `level`."""
        def hook(slug, base, n):
            if base == level:
                self.gh.on_merge = None
                act()
        self.gh.on_merge = hook

    def second(self, *argv):
        out = []
        rc = ship.main(list(argv), gh=self.gh, host=self.host, ask=lambda p: "yes", out=out.append)
        return rc, out

class PerLevelLocks(LockFixture):
    """11.2-locks item 1: a run holds `<repo>/<level>` only while it writes that level, so two runs
    on one repo pipeline: one on its main leg while the other does develop -> staging."""

    def test_staging_leg_runs_while_another_run_holds_main(self):
        got = []

        def other():
            got.append(set(self.held()))
            got.append(self.second("run", "--config", self.cfg, "--to", "staging", "s2"))
            got.append(set(self.held()))
        self.at_merge("main", other)
        self.assertEqual(self.run_to("main", "s1"), 0, self.out)
        before, (rc, out), after = got
        self.assertEqual((before, after), ({"main"}, {"main"}))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.read("svc", "staging", "c.txt"), "pr2")
        self.assertEqual(self.read("svc", "main", "b.txt"), "pr1")
        self.assertNotIn("c.txt", git(self.gh.remotes["org/svc"], "ls-tree", "--name-only", "main").split())
        self.assertEqual(self.held(), {})

    def test_each_merge_happens_under_its_own_levels_lock_only(self):
        seen = []
        self.gh.on_merge = lambda slug, base, n: seen.append((base, set(self.held())))
        self.assertEqual(self.run_to("main", "s1"), 0, self.out)
        self.assertEqual({b for b, _ in seen}, {"develop", "staging", "main"})
        self.assertEqual([(b, h) for b, h in seen if h != {b}], [])

    def test_the_lock_covers_the_deploy_proof(self):
        self.config({"svc": 'cd_workflow = ".github/workflows/cd.yml"'})
        real, seen = self.host.serving, []
        cd = "on:\n  push:\n    branches: [develop, staging, main]\n"
        self.feature("svc", 3, [(".github/workflows/cd.yml", "", cd)])
        self.scope("s1", [("svc", 3), ("svc", 1)])

        def serving(env, rc):
            seen.append((env, set(self.held())))
            return real(env, rc)
        self.host.serving = serving
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
        self.assertIn(("staging", {"staging"}), seen)
        self.assertEqual([x for x in seen if x[1] != {x[0]}], [])

    def test_an_old_repo_lock_blocks_every_level_until_released(self):
        self.old_lock()
        for lv in ("develop", "staging", "main"):
            with self.assertRaises(Stop) as cm:
                sl.lock_take(self.g, lv, "new", "alex", 12)
            self.assertIn("old-run", str(cm.exception))
            self.assertIn("whole repo", str(cm.exception))
        self.assertEqual(self.held(), {None: "old-run"})
        self.assertEqual(self.ship("unlock", "--config", self.cfg, "--force"), 0)
        self.assertEqual(self.out[-1], "unlock svc (whole repo): released run old-run (elsewhere)")
        sl.lock_take(self.g, "staging", "new", "alex", 12)

    def test_an_old_repo_lock_taken_mid_run_stops_the_next_mutation(self):
        real = self.gh.pr_create
        self.gh.pr_create = lambda *a: (self.old_lock(), real(*a))[1]
        self.assertEqual(self.run_to("staging", "s1"), 1)
        self.assertIn("old-run", self.stop())
        self.assertEqual(self.gh.merges, [])
        self.assertEqual(self.held(), {None: "old-run"})

    def test_resume_adopts_and_frees_what_a_killed_process_left(self):
        self.answer = "no"
        self.assertEqual(self.run_to("main", "s1"), 1)
        run = next(ln.split()[1] for ln in self.out if ln.startswith("run "))
        sl.lock_take(self.g, "staging", run, "alex", 12)  # SIGKILLed: nothing released it
        self.old_lock(run=run, host=ship.socket.gethostname())
        self.answer = "yes"
        self.assertEqual(self.ship("resume", run), 0, self.out)
        self.assertEqual(self.held(), {})

    def test_unlock_takes_a_repo_or_one_of_its_levels(self):
        for lv in ("staging", "main"):
            sl.lock_take(self.g, lv, f"r-{lv}", "alex", 12)
        self.assertEqual(self.ship("unlock", "--config", self.cfg, "--force", "svc/main"), 0)
        self.assertIn("unlock svc/main: released run r-main", self.out[-1])
        self.assertEqual(self.held(), {"staging": "r-staging"})
        self.assertEqual(self.ship("unlock", "--config", self.cfg, "--force", "svc/nope"), 1)
        self.assertIn("svc/nope not in", self.out[-1])
        sl.lock_take(self.g, "main", "r-main", "alex", 12)
        self.assertEqual(self.ship("unlock", "--config", self.cfg, "--force", "svc"), 0)
        self.assertEqual(self.held(), {})
        self.old_lock()  # freeing one level cannot free it from a whole-repo lock: say so, not exit 0
        self.assertEqual(self.ship("unlock", "--config", self.cfg, "--force", "svc/main"), 1)
        self.assertIn("whole repo", self.out[-1])
        self.assertEqual(self.held(), {None: "old-run"})

    def test_whole_tip_reads_the_lower_level_only_when_no_run_is_writing_it(self):
        """A main leg that merges staging's tip must not carry another run's unproven staging merge."""
        self.assertEqual(self.ship("run", "--config", self.cfg, "--to", "staging", "--whole-tip", "s1"), 0, self.out)
        sl.lock_take(self.g, "staging", "other", "bob", 12)
        eng = ship.Engine(ship.load_config(self.cfg), {"run": "r", "whole_tip": True, "owner": "a", "scopes": ["s1"]},
                          self.gh, self.host, out=self.out.append)
        with self.assertRaises(Stop) as cm:
            eng.unit("main", "svc")
        self.assertIn("locked by run other", str(cm.exception))
        self.assertEqual(self.held(), {"staging": "other"})

    def test_a_heal_judges_the_higher_tip_it_merged(self):
        """Another run's fetch moves the shared origin/main ref while a heal is being built."""
        self.hotfix("svc", "main", "a.txt", "line 3\n", "line 3 hot\n")
        moved = []

        def contain(g, *a, _real=ship.contain):
            if not moved:
                moved.append(self.hotfix("svc", "main", "a.txt", "line 9\n", "line 9 later\n"))
                git(self.w, "fetch", "-q", "origin")
            return _real(g, *a)
        with mock.patch.object(ship, "contain", contain):
            self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
        self.assertNotIn(" downpick ", "\n".join(self.out))
        self.assertIn("line 3 hot", self.read("svc", "staging", "a.txt"))

    def test_fetch_survives_another_runs_ref_lock(self):
        self.g.fetch()
        self.hotfix("svc", "main", "a.txt", "line 3\n", "line 3 hot\n")
        git(self.w, "update-ref", "refs/remotes/origin/main", "origin/develop")
        lk = os.path.join(self.w, ".git", "refs", "remotes", "origin", "main.lock")
        open(lk, "w").close()
        with mock.patch.object(sl.time, "sleep", lambda s: os.path.exists(lk) and os.unlink(lk)):
            self.g.fetch()
        self.assertEqual(self.g.tip("origin/main"), git(self.gh.remotes["org/svc"], "rev-parse", "main"))


class LockQueue(LockFixture):
    """11.2-locks item 2: a level another live run holds is waited for, not a STOP."""

    def setUp(self):
        super().setUp()
        self.now = 1000.0

    def engine(self, run="r", **spec):
        cfg = ship.load_config(self.cfg)
        cfg.update(poll_seconds=30, lock_wait_minutes=60)
        eng = ship.Engine(cfg, dict({"run": run, "owner": "a", "scopes": ["s1"]}, **spec), self.gh, self.host,
                          out=self.out.append, sleep=lambda s: None)
        eng.clock = lambda: self.now
        return eng

    def wants(self, eng, *levels):
        return eng.tick(lambda *u: "ok" if eng.claim("svc", *levels) or True else "", levels[-1], "svc")

    def test_two_live_runs_take_turns_on_staging(self):
        import threading
        out, rc, waiting = [], [], threading.Event()

        def emit(ln):
            out.append(ln)
            if " wait " in ln:
                waiting.set()

        def second():
            rc.append(ship.main(["run", "--config", self.cfg, "--to", "staging", "s2"], gh=self.gh, host=self.host,
                                ask=lambda p: "yes", out=emit))
        t = threading.Thread(target=second, daemon=True)

        def hold():
            t.start()
            self.assertTrue(waiting.wait(60), out)
            self.assertNotIn(" merge ", "\n".join(out))
        self.at_merge("staging", hold)
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
        t.join(60)
        self.assertEqual(rc, [0], out)
        first = next(ln.split()[1] for ln in self.out if ln.startswith("run "))
        self.assertEqual(out.count(f"staging svc wait {first}"), 1, out)
        self.assertEqual((self.read("svc", "staging", "b.txt"), self.read("svc", "staging", "c.txt")), ("pr1", "pr2"))
        self.assertEqual(self.held(), {})

    def test_an_old_repo_lock_is_waited_for_too(self):
        self.old_lock()
        eng = self.engine()
        self.assertEqual(self.wants(eng, "main"), "wait")
        self.assertEqual(self.out, ["main svc wait old-run"])
        self.assertEqual(self.ship("unlock", "--config", self.cfg, "--force"), 0)
        self.now += 60
        self.assertEqual(self.wants(eng, "main"), "ok")

    def test_the_cap_stops_naming_the_holder_and_a_resume_waits_afresh(self):
        sl.lock_take(self.g, "staging", "other", "bob", 12)
        eng = self.engine()
        self.assertEqual(self.wants(eng, "staging"), "wait")
        self.now += 60 * 60 + 1
        with self.assertRaises(Stop) as cm:
            self.wants(eng, "staging")
        self.assertIn("60 min", str(cm.exception))
        self.assertIn("run other (bob on", str(cm.exception))
        eng.release()
        self.assertEqual(self.wants(self.engine(), "staging"), "wait")
        self.assertEqual(self.held(), {"staging": "other"})

    def test_a_holder_that_expires_while_waited_for_stops(self):
        sl.lock_take(self.g, "staging", "other", "bob", 1, now=time.time() - 3595)
        eng = self.engine()
        self.assertEqual(self.wants(eng, "staging"), "wait")
        self.now += 60
        with mock.patch.object(sl.time, "time", return_value=time.time() + 10), self.assertRaises(Stop) as cm:
            self.wants(eng, "staging")
        self.assertIn("other", str(cm.exception))
        self.assertIn("expired", str(cm.exception))
        self.assertEqual(self.held(), {"staging": "other"})

    def test_polls_back_off(self):
        sl.lock_take(self.g, "staging", "other", "bob", 12)
        eng, tries = self.engine(), []
        real = sl.lock_take
        with mock.patch.object(sl, "lock_take", lambda *a, **k: (tries.append(self.now - 1000), real(*a, **k))[1]):
            for _ in range(30):
                self.wants(eng, "staging")
                self.now += 30
        self.assertEqual(tries, [0, 30, 90, 210, 330, 450, 570, 690, 810])
        self.assertEqual(self.out, ["staging svc wait other"])

    def test_a_killed_wait_keeps_its_clock_and_its_line(self):
        oid = sl.lock_take(self.g, "staging", "other", "bob", 12)
        eng = self.engine()
        self.assertTrue(eng.hold())
        self.wants(eng, "staging")
        eng._held.close()  # SIGKILL: no release ran
        again = self.engine()
        self.assertTrue(again.hold())  # it reads what is left of the run under its lock
        self.now += 300
        self.assertEqual(self.wants(again, "staging"), "wait")
        self.assertEqual((again.deadline, self.out), (eng.deadline, ["staging svc wait other"]))
        sl.lock_release(self.g, "staging", oid)
        self.now += 300
        self.assertEqual(self.wants(again, "staging"), "ok")
        self.assertEqual(again.deadline, {})
        with open(again.jpath) as fh:
            self.assertEqual([json.loads(ln).get("event") for ln in fh], ["lock-wait", "lock-taken"])

    def test_a_holder_that_changes_mid_read_is_still_waited_for(self):
        other = os.path.join(tempfile.mkdtemp(dir=self.t), "svc")  # another machine: it has no lock objects yet
        git(self.w, "clone", "-q", git(self.w, "remote", "get-url", "origin"), other)
        oid, real, turned = sl.lock_take(self.g, "staging", "first", "bob", 12), sl.Git.run, []

        def run(g, *a, **k):
            if g.path == other and a[0] == "fetch" and not turned:
                turned.append(1)
                sl.lock_release(self.g, "staging", oid)
                sl.lock_take(self.g, "staging", "second", "bob", 12)
            return real(g, *a, **k)
        with mock.patch.object(sl.Git, "run", run), self.assertRaises(sl.Busy) as cm:
            sl.lock_take(sl.Git(other), "staging", "r", "a", 12)
        self.assertEqual((turned, cm.exception.run), ([1], "second"))

    def test_losing_every_push_race_still_waits_for_the_last_winner(self):
        real, held = sl.Git.push, []

        def push(g, *a, **k):
            """Before each of run r's pushes another run gets in first; all but the last let go at once."""
            if any(":refs/ship/locks/" in x for x in a) and not getattr(self, "inner", 0):
                self.inner = 1
                try:
                    held.append(sl.lock_take(self.g, "staging", f"w{len(held)}", "bob", 12))
                finally:
                    self.inner = 0
                out = real(g, *a, **k)
                self.assertFalse(out[0])
                if len(held) < 3:  # gone again before r reads it
                    sl.Git.push = real
                    sl.lock_release(self.g, "staging", held.pop())
                    held.append(None)
                    sl.Git.push = push
                return out
            return real(g, *a, **k)
        with mock.patch.object(sl.Git, "push", push), self.assertRaises(sl.Busy) as cm:
            sl.lock_take(self.g, "staging", "r", "a", 12)
        self.assertEqual(cm.exception.run, "w2")

    def test_a_level_never_ends_with_its_lock_still_held(self):
        eng = self.engine()
        eng.claim("svc", "staging")
        with mock.patch.object(sl, "lock_release", lambda *a: False), self.assertRaises(Stop) as cm:
            eng.tick(lambda *u: "done", "staging", "svc")
        self.assertIn("svc/staging", str(cm.exception))
        self.assertEqual(eng.tick(lambda *u: "done", "staging", "svc"), "done")
        self.assertEqual(self.held(), {})

    def test_a_wait_that_cannot_let_go_of_a_lock_stops(self):  # 11.2-r6-03
        eng = self.engine()
        sl.lock_take(self.g, "main", "other", "bob", 12)  # staging is taken, then main is refused
        with mock.patch.object(sl, "lock_release", lambda *a: False), self.assertRaises(Stop) as cm:
            self.wants(eng, "staging", "main")
        self.assertIn("svc/staging", str(cm.exception))
        self.assertIn("would not release", str(cm.exception))

    def test_a_refused_second_resume_leaves_the_runs_wait_clock(self):  # 11.2-r6-04
        sl.lock_take(self.g, "staging", "other", "bob", 12)
        eng = self.engine()
        self.wants(eng, "staging")
        with open(eng.dpath) as fh:
            before = fh.read()
        self.assertIn("staging", before)
        import fcntl
        with open(os.path.join(eng.dir, ".lock"), "a") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            self.assertEqual(self.engine().run(), 1)
        self.assertIn("another ship.py process is driving this run", self.stop())
        with open(eng.dpath) as fh:
            self.assertEqual(fh.read(), before)

    def test_a_waiting_unit_holds_nothing(self):
        sl.lock_take(self.g, "main", "other", "bob", 12)
        self.assertEqual(self.wants(self.engine(), "staging", "main"), "wait")
        self.assertEqual(self.held(), {"main": "other"})


class Clocked(Fixture):
    """A fake monotonic clock for the engine's wait deadlines (each read advances 10 s)."""

    def setUp(self):
        super().setUp()
        t = {"now": 0.0}

        def clock():
            t["now"] += 10
            return t["now"]
        p = mock.patch.object(ship.Engine, "clock", staticmethod(clock), create=True)
        p.start()
        self.addCleanup(p.stop)


class DeployProof(Clocked):
    UP = {"name": "blue", "file_mtime": 10, "worker_start": 20, "image": "r/svc:sha-abcdef1", "healthy": True}

    def obs(self, sync="converged", **kw):
        up = dict(self.UP, **kw.pop("up", {}))
        return dict({"flock": True, "upstreams": [up], "complete": rec("sha-abcdef1", sync) if sync else None}, **kw)

    def test_deploy_proof_accepts_loaded_healthy_merge_commit(self):
        self.assertTrue(sl.judge_proof(self.obs(), "abcdef1234", migrates=True)[0])

    def test_deploy_proof_rejects_rollback_mid_swap_unhealthy_sync_and_no_flock(self):
        cases = {"rollback": (self.obs(up={"image": "r/svc:sha-0000000"}), "want sha-abcdef1"),
                 "mid-swap": (self.obs(up={"file_mtime": 30}), "mid-swap"),
                 "unhealthy": (self.obs(up={"healthy": False}), "health"),
                 "sync": (self.obs(sync="failed"), "not converged"),
                 "no flock": ({"flock": False}, "flock")}
        for name, (o, why) in cases.items():
            ok, reason, _ = sl.judge_proof(o, "abcdef1234", migrates=True)
            self.assertFalse(ok, name)
            self.assertIn(why, reason, name)
        self.assertTrue(sl.judge_proof(self.obs(sync=None), "abcdef1234", migrates=False)[0])

    def test_deploy_proof_every_upstream_must_serve_the_merge(self):
        o = self.obs()
        o["upstreams"].append(dict(self.UP, name="green", image="r/svc:sha-0000000"))
        self.assertFalse(sl.judge_proof(o, "abcdef1234", migrates=False)[0])

    def cd_repo(self):
        self.repo("svc", {"a.txt": "".join(f"line {i}\n" for i in range(30)),
                          ".github/workflows/cd.yml": "on:\n  push:\n    branches: [staging, main]\n"
                                                      "    paths-ignore:\n      - 'docs/**'\njobs: {}\n"})
        self.config({"svc": 'cd_workflow = ".github/workflows/cd.yml"'})

    def test_deploy_proof_engine_reads_before_merge_and_after_cd(self):
        self.cd_repo()
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("svc", 1)])
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
        self.assertIn("staging svc #101 cd ok", self.steps())
        self.assertIn("staging svc #101 deploy ok", self.steps())
        self.assertGreaterEqual(self.host.reads.count(("staging", "org/svc")), 2)

    def test_deploy_proof_silent_rollback_after_cd_success_stops(self):
        self.cd_repo()
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("svc", 1)])
        self.host.obs = lambda env, rc: self.obs(up={"image": "r/svc:sha-0000000"})
        self.assertEqual(self.run_to("staging", "s1"), 1)
        self.assertIn("staging svc #101 deploy fail", self.steps())
        self.assertIn("rollback", self.stop())

    def test_missing_completion_record_stops_without_waiting(self):  # D65
        self.repo("svc", {"a.txt": "".join(f"line {i}\n" for i in range(30)),
                          ".github/workflows/cd.yml": "on:\n  push:\n    branches: [staging, main]\njobs: {}\n"})
        self.config({"svc": 'cd_workflow = ".github/workflows/cd.yml"\nmigrates = true'})
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("svc", 1)])
        real = self.host.serving
        reads = []

        def serving(env, rc):
            o = real(env, rc)
            reads.append(1)
            return dict(o, complete=None, complete_err="ParameterNotFound") if len(reads) > 1 else o
        self.host.serving = serving
        self.assertEqual(self.run_to("staging", "s1"), 1, self.out)
        self.assertIn("completion record", self.stop())
        self.assertIn("staging svc #101 deploy fail", self.steps())
        self.assertEqual(len(reads), 2, "no polling until the deadline")

    def test_missing_record_stops_even_when_the_image_is_old(self):  # verify 11.1 deploy-proof-serving-colour
        o = self.obs(sync=None, up={"image": "r/svc:sha-0000000"})
        self.assertEqual(sl.judge_proof(o, "abcdef1234", migrates=True)[::2], (False, "record"))
        o = self.obs(up={"image": "r/svc:sha-0000000"}, complete="not json")
        self.assertEqual(sl.judge_proof(o, "abcdef1234", migrates=True)[::2], (False, "record"))
        self.assertEqual(sl.judge_proof(self.obs(up={"image": "r/svc:sha-0000000"}), "abcdef1234", True)[2], "image")
        self.repo("svc", {"a.txt": "".join(f"line {i}\n" for i in range(30)),
                          ".github/workflows/cd.yml": "on:\n  push:\n    branches: [staging, main]\njobs: {}\n"})
        self.config({"svc": 'cd_workflow = ".github/workflows/cd.yml"\nmigrates = true'})
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("svc", 1)])
        real = self.host.serving
        reads = []

        def serving(env, rc):  # before the merge: the honest baseline; after CD: old image, no record
            o = real(env, rc)
            reads.append(1)
            if len(reads) == 1:
                return o
            return dict(o, complete=None, complete_err="ParameterNotFound",
                        upstreams=[dict(u, image="r/svc:sha-0000000") for u in o["upstreams"]])
        self.host.serving = serving
        self.assertEqual(self.run_to("staging", "s1"), 1, self.out)
        self.assertIn("completion record", self.stop())
        self.assertIn("staging svc #101 deploy fail", self.steps())
        self.assertEqual(len(reads), 2, "an absent record STOPs at once, never polls on the old image")

    def test_deploy_proof_paths_ignore_change_is_deploy_na(self):
        self.cd_repo()
        self.feature("svc", 1, [("docs/x.md", "", "doc\n")])
        self.scope("s1", [("svc", 1)])
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
        self.assertIn("staging svc #101 deploy n/a", self.steps())
        self.assertNotIn(("staging", "org/svc"), self.host.reads)

    def test_workflow_run_cd_waits_and_proves(self):  # 11.1-efix item 2: never "deploy n/a"
        for name, trig, staging in [("branches", "    branches: [main]\n", False), ("any branch", "", True),
                                    ("flow map", None, True)]:
            with self.subTest(name):
                self.tearDown()
                self.setUp()
                wf = ("on:\n  workflow_run: {workflows: [CI], types: [completed]}\njobs: {}\n" if trig is None else
                      "on:\n  workflow_run:\n    workflows: [CI]\n    types: [completed]\n" + trig + "jobs: {}\n")
                self.repo("svc", {"a.txt": "".join(f"line {i}\n" for i in range(30)), ".github/workflows/cd.yml": wf})
                self.config({"svc": 'cd_workflow = ".github/workflows/cd.yml"'})
                self.feature("svc", 1, [("b.txt", "", "pr1\n")])
                self.scope("s1", [("svc", 1)])
                self.assertEqual(self.run_to("main", "s1"), 0, self.out)
                steps = self.steps()
                self.assertTrue(any(re.match(r"main svc #\d+ cd ok", x) for x in steps), steps)
                self.assertTrue(any(re.match(r"main svc #\d+ deploy ok", x) for x in steps), steps)
                self.assertFalse(any(re.match(r"main svc #\d+ deploy n/a", x) for x in steps), steps)
                self.assertIn(("main", ".github/workflows/cd.yml"), self.gh.cd_runs)
                self.assertEqual(("staging", ".github/workflows/cd.yml") in self.gh.cd_runs, staging, self.gh.cd_runs)

    def test_workflow_run_trigger_reader(self):  # 11.1-efix item 2: "no" only when provably not fired
        wr = "on:\n  workflow_run:\n    workflows: [CI]\n"
        self.assertFalse(ship.workflow_run_fires(wr + "    branches: [main]\n", "staging"))
        self.assertTrue(ship.workflow_run_fires(wr + "    branches:\n    - 'ma*'\n", "main"))
        self.assertFalse(ship.workflow_run_fires(wr + "    branches-ignore:\n      - staging\n", "staging"))
        self.assertTrue(ship.workflow_run_fires(wr, "staging"))
        self.assertEqual(ship.on_events("on: [push, workflow_dispatch]\n"), {"push", "workflow_dispatch"})
        self.assertEqual(ship.on_events("on:\n- workflow_run\njobs: {}\n"), {"workflow_run"})
        self.assertEqual(ship.on_events(wr + "  workflow_dispatch:\njobs: {}\n"), {"workflow_run", "workflow_dispatch"})
        self.assertIsNone(ship.on_events("on: {workflow_run: {}}\n"))
        self.assertIsNone(ship.on_events("on:\n  <<: *t\n"))

    def test_deploy_proof_cd_filters(self):
        f = sl.cd_filters("on:\n  push:\n    branches:\n      - main\n    paths:\n      - 'src/**'\n")
        self.assertTrue(sl.deploy_expected(f, "main", ["src/a/b.go"]))
        self.assertFalse(sl.deploy_expected(f, "main", ["README.md"]))
        self.assertFalse(sl.deploy_expected(f, "staging", ["src/a.go"]))
        self.assertIsNone(sl.cd_filters("on:\n  workflow_dispatch:\n"))

    def test_cd_filters_indentationless_lists_and_odd_events(self):  # r2-03
        self.assertIsNotNone(sl.cd_filters("on:\n- push\n- pull_request\njobs:\n  a: {}\n"))
        self.assertIsNone(sl.cd_filters("on:\n- pull_request\njobs:\n  a: {}\n"))
        f = sl.cd_filters("on:\n  push:\n    branches:\n    - main\n")
        self.assertEqual(f["branches"], ["main"])
        for odd in ("on:\njobs:\n  a: {}\n", "on:\n  <<: *triggers\n", "on:\n  ? push\n"):
            with self.assertRaises(sl.Stop, msg=odd):
                sl.cd_filters(odd)


class PrBlock(Fixture):
    def test_pr_block_roundtrip_add_set_parse(self):
        p = os.path.join(self.t, "progress.md")
        with open(p, "w") as fh:
            fh.write("# s1\n\nnotes\n")
        self.assertEqual(self.ship("prblock", "add", p, "--repo", "svc", "--pr", "12", "--unit", "1.1",
                                   "--title", "a | b"), 0)
        self.ship("prblock", "add", p, "--repo", "gw", "--pr", "3", "--unit", "1.2", "--title", "gw")
        self.ship("prblock", "add", p, "--repo", "svc", "--pr", "12", "--unit", "1.1", "--title", "dup")
        self.ship("prblock", "set", p, "--repo", "svc", "--pr", "12", "--level", "staging", "--value", "ok abc1234")
        text = open(p).read()
        self.assertTrue(text.startswith("# s1\n\nnotes\n"))
        levels, rows = sl.prblock_parse(text)
        self.assertEqual(levels, ["develop", "staging", "main"])
        self.assertEqual([(r["repo"], r["pr"], r["title"]) for r in rows], [("svc", 12, "a | b"), ("gw", 3, "gw")])
        self.assertEqual(rows[0]["cells"], {"develop": "", "staging": "ok abc1234", "main": ""})
        self.assertEqual(sl.prblock_write(text, levels, rows), text)

    def test_pr_block_malformed_is_an_error_not_empty(self):
        bad = f"{sl.BLOCK_BEGIN}\n| Repo | PR | Unit | Title | develop |\n|---|---|---|---|---|\n| svc | 12 | 1 | t | - |\n{sl.BLOCK_END}"
        with self.assertRaises(ValueError):
            sl.prblock_parse(bad)
        self.assertIsNone(sl.prblock_parse("no block"))

    def test_pr_block_cells_updated_by_ship_at_level_boundary(self):
        self.repo("svc")
        self.config({"svc": ""})
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        p = self.scope("s1", [("svc", 1)])
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
        row = sl.prblock_parse(open(p).read())[1][0]
        self.assertRegex(row["cells"]["staging"], r"^ok [0-9a-f]{7}$")
        self.assertEqual(row["cells"]["main"], "")

    def test_pr_block_missing_scope_block_stops_with_fallback(self):
        self.repo("svc")
        self.config({"svc": ""})
        d = os.path.join(self.docs, "plans", "s9")
        os.makedirs(d)
        with open(os.path.join(d, "progress.md"), "w") as fh:
            fh.write("# s9\n")
        self.assertEqual(self.ship("plan", "--config", self.cfg, "--to", "staging", "s9"), 1)
        self.assertIn("has no PR block", self.stop())

    def test_prblock_candidates_name_the_scope_not_the_pr_number(self):  # dfix 3
        self.repo("svc")
        self.config({"svc": ""})
        d = os.path.join(self.docs, "plans", "245-refunds")
        os.makedirs(d)
        with open(os.path.join(d, "progress.md"), "w") as fh:
            fh.write("# 245\n")
        prs = [{"number": 245, "title": "optional refund note", "body": "", "baseRefName": "develop"},
               {"number": 494, "title": "scope 245 poli-aware billing", "body": "", "baseRefName": "develop"},
               {"number": 500, "title": "unit", "body": "does 245.3 and more", "baseRefName": "develop"},
               {"number": 501, "title": "[245.1] thing", "body": "", "baseRefName": "develop"},
               {"number": 502, "title": "fix 1245 totals", "body": "", "baseRefName": "develop"},
               {"number": 503, "title": "other", "body": "", "baseRefName": "develop"}]
        self.gh.pr_search = lambda slug, text: prs
        self.assertEqual(self.ship("plan", "--config", self.cfg, "--to", "staging", "245-refunds"), 1)
        stop = self.stop()
        for n in ("494", "500", "501"):
            self.assertIn(f"--pr {n} ", stop)
        for n in ("245", "502", "503"):
            self.assertNotIn(f"--pr {n} ", stop)

    def test_fallback_commands_are_shell_quoted(self):  # r2-01
        self.repo("svc")
        self.config({"svc": ""})
        d = os.path.join(self.docs, "plans", "s9")
        os.makedirs(d)
        with open(os.path.join(d, "progress.md"), "w") as fh:
            fh.write("# s9\n")
        title = 'scope s9 x $(echo INJECTED) `echo TICK` "q"'
        self.gh.pr_search = lambda slug, text: [{"number": 7, "title": title, "baseRefName": "develop"}]
        self.assertEqual(self.ship("plan", "--config", self.cfg, "--to", "staging", "s9"), 1)
        line = next(ln.strip() for ln in self.stop().splitlines() if "prblock add" in ln)
        # what a shell actually passes when /promote runs the line (shlex.split never substitutes)
        argv = subprocess.run(["bash", "-c", "printf '%s\\n' " + line.split(" ", 1)[1]],
                              capture_output=True, text=True).stdout.split("\n")
        self.assertEqual(argv[argv.index("--title") + 1], title)
        self.assertEqual(argv[2], os.path.join(d, "progress.md"))


class TomlAndInit(Fixture):
    def test_toml_subset_roundtrip(self):
        doc = {"ladder": ["develop", "main"], "tiers": [["a"], ["b", "c"]], "n": 3, "f": False,
               "repos": {"svc": {"path": "../svc", "levels": {"main": {"gating": ["test \"q\""]}}}}}
        self.assertEqual(sl.toml_loads(sl.toml_dumps(doc, "# hi\n")), doc)
        with self.assertRaises(ValueError):
            sl.toml_loads("a = 1\na = 2\n")

    def ci_repo(self):
        self.repo("svc", {"a.txt": "x\n", ".github/workflows/ci.yml": "on: [pull_request]\njobs: {}\n",
                          ".github/workflows/cd.yml": "on:\n  push:\n    branches: [develop, staging, main]\n"})
        rules = [{"type": "required_status_checks", "parameters": {
            "required_status_checks": [{"context": "test"}, {"context": "build"}],
            "strict_required_status_checks_policy": False}}]
        self.gh.rules[("org/svc", "staging")] = (None, rules)

    def test_init_gating_never_below_ruleset_and_never_removed(self):
        self.ci_repo()
        with open(os.path.join(self.docs, "ship.toml"), "w") as fh:
            fh.write('report_checks = ["lint-report"]\n[repos.svc.levels.staging]\ngating = ["e2e"]\n')
        self.assertEqual(ship.init(self.docs, "kalpa", [self.src["svc"]], self.gh, org="org",
                                   out=self.out.append), 0, self.out)
        cfg = sl.toml_loads(open(os.path.join(self.docs, "ship.toml")).read())
        self.assertEqual(cfg["repos"]["svc"]["levels"]["staging"]["gating"], ["e2e", "build", "test"])
        self.assertEqual(cfg["repos"]["svc"]["cd_workflow"], ".github/workflows/cd.yml")
        self.assertEqual(cfg["tiers"], [["svc"]])
        self.assertTrue(any(ln.startswith("drift svc") for ln in self.out))
        self.out.clear()  # healed: only the deploy proof keys init never writes remain (11.2 item 5)
        self.assertEqual(ship.init(self.docs, "kalpa", [self.src["svc"]], self.gh, org="org", check=True,
                                   out=self.out.append), 1, self.out)
        self.assertTrue(all(ln.startswith("drift deploy proof unconfigured: svc ") for ln in self.out[:-1]), self.out)
        self.assertIn("ship.toml unchanged", self.out[-1])

    def test_init_stops_on_the_wrong_gh_account_before_any_read(self):  # dfix 2
        self.ci_repo()
        self.gh.login = lambda: "alex"
        reads = []
        self.gh.gh = lambda *a: reads.append(a) or (1, "", "404")
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("GH_TOKEN", None)
            with self.assertRaises(Stop) as cm:
                ship.init(self.docs, "pmg", [self.src["svc"]], self.gh, org="org", account="ak-padma",
                          out=self.out.append)
        self.assertIn("gh is logged in as alex, pmg needs ak-padma — gh auth switch -u ak-padma", str(cm.exception))
        self.assertEqual(reads, [])
        with mock.patch.dict(os.environ, {"GH_TOKEN": "t"}):  # the caller's choice: no check
            self.gh.login = lambda: self.fail("login read with GH_TOKEN set")
            try:
                ship.init(self.docs, "pmg", [self.src["svc"]], self.gh, org="org", check=True, account="ak-padma",
                          out=self.out.append)
            except Stop as e:
                self.assertNotIn("logged in as", str(e))

    def test_init_refuses_a_ruleset_required_report_check(self):
        self.ci_repo()
        with open(os.path.join(self.docs, "ship.toml"), "w") as fh:
            fh.write('report_checks = ["build"]\n')
        with self.assertRaises(Stop) as cm:
            ship.init(self.docs, "kalpa", [self.src["svc"]], self.gh, org="org", out=self.out.append)
        self.assertIn("report check", str(cm.exception))

    def test_validate_refuses_gating_shorter_than_ruleset(self):
        self.ci_repo()
        self.config({"svc": ""})
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("svc", 1)])
        self.assertEqual(self.ship("plan", "--config", self.cfg, "--to", "staging", "s1"), 1)
        self.assertIn("lacks ruleset-required build", self.stop())


class FailClosed(Clocked):
    """11.1 fix: every tri-state / unreadable read refuses (the path audit in HANDBACK-11.1-fix.md)."""

    def cd_repo(self, wf="on:\n  push:\n    branches: [staging, main]\njobs: {}\n", files=None):
        fs = {"a.txt": "".join(f"line {i}\n" for i in range(30)), ".github/workflows/cd.yml": wf}
        fs.update(files or {})
        self.repo("svc", fs)
        self.config({"svc": 'cd_workflow = ".github/workflows/cd.yml"'})

    def test_unreadable_branch_lock_stops_the_plan(self):  # r1-01
        self.repo("svc")
        self.config({"svc": ""})
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("svc", 1)])
        with mock.patch.object(ship.rules_lib, "branch_locked", return_value=(None, "HTTP 403")):
            self.assertEqual(self.ship("plan", "--config", self.cfg, "--to", "staging", "s1"), 1)
        self.assertIn("HTTP 403", self.stop())

    def test_prod_gate_covers_a_scripted_repo(self):  # r1-02
        self.repo("chat")
        marker = os.path.join(self.t, "promoted")
        script = os.path.join(self.t, "promote.sh")
        with open(script, "w") as fh:
            fh.write(f'#!/bin/sh\necho "$*" >> {marker}\n')
        os.chmod(script, 0o755)
        self.config({"chat": f'script = "{script}"'})
        self.feature("chat", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("chat", 1)])
        self.answer = None
        self.assertEqual(self.run_to("main", "s1"), 1)
        self.assertIn("needs Alex's yes", self.stop())
        self.assertFalse(os.path.exists(marker), "no yes, no script: not even staging's")
        # promote-chatwoot.sh takes `--to <level>`; develop has no script leg (11.1-dfix 1)
        self.answer = "yes"
        self.assertEqual(self.run_to("main", "s1"), 0, self.out)
        with open(marker) as fh:
            self.assertEqual(fh.read().split(), ["--to", "staging", "--to", "main"])

    def test_kept_edits_failure_stops_containment_and_landed(self):  # r1-06
        w = self.repo("svc")
        m = self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        hot = self.hotfix("svc", "main", "a.txt", "line 25\n", "line 25 hot\n")
        g = sl.Git(w)
        g.fetch()
        with mock.patch.object(ship.ll, "kept_edits", return_value=None):
            with self.assertRaises(Stop):
                ship.contain(g, "origin/staging", "origin/main", "origin/staging", "origin/develop")
            with self.assertRaises(Stop):
                ship.landed_state(g, {"pr": 1, "merge": m}, "origin/staging")
        self.assertTrue(hot)

    def test_merge_tree_failure_stops_containment(self):  # r1-06 (merge-tree)
        w = self.repo("svc")
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        git(w, "fetch", "-q", "origin")
        git(w, "checkout", "-q", "--detach", "origin/main")
        git(w, "merge", "-q", "--no-ff", "-m", "merge develop into main", "origin/develop")
        git(w, "push", "-q", "origin", "HEAD:refs/heads/main")

        class Old(sl.Git):
            def run(self, *args, **kw):
                if args[:2] == ("merge-tree", "--write-tree"):
                    return subprocess.CompletedProcess(args, 129, "", "usage: git merge-tree")
                return super().run(*args, **kw)
        g = Old(w)
        g.fetch()
        with self.assertRaises(Stop) as cm:
            ship.contain(g, "origin/staging", "origin/main", "origin/main", "origin/develop")
        self.assertIn("merge-tree", str(cm.exception))

    def test_short_line_hotfix_dropped_by_heal_stops(self):  # r1-07
        self.repo("svc", {"a.txt": "".join(f"line {i}\n" for i in range(30)), "n.txt": "x\n9,\ny\n"})
        self.config({"svc": ""})
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("svc", 1)])
        hot = self.hotfix("svc", "main", "n.txt", "9,\n", "10,\n", "main short hotfix")
        self.hotfix("svc", "staging", "n.txt", "9,\n", "8,\n", "staging short fix")
        self.assertEqual(self.run_to("main", "s1"), 1, self.out)
        self.assertIn(f"heal would drop hotfix {hot[:10]}", self.stop())

    def test_cd_filters_read_every_push_shape(self):  # r1-10
        shapes = ["on: [push]\n", "on: push\n", "on:\n  push: {branches: [main]}\n",
                  "on:\n  push: # deploy\n    branches: [main]\n", "on:\n  push:\n  workflow_dispatch:\n",
                  "'on':\n  push:\n    branches: [main]\n"]
        for wf in shapes:
            f = sl.cd_filters(wf)
            self.assertIsNotNone(f, wf)
            self.assertTrue(sl.deploy_expected(f, "main", ["a.go"]), wf)
        self.assertIsNone(sl.cd_filters("on:\n  pull_request:\n  workflow_dispatch:\n"))
        with self.assertRaises(Stop):
            sl.cd_filters("on:\n  push:\n    branches: !!seq [main]\n    tags: *x\n")

    def test_missing_cd_workflow_file_stops(self):  # r1-10 sibling: unreadable workflow is not "n/a"
        self.repo("svc")
        self.config({"svc": 'cd_workflow = ".github/workflows/cd.yml"'})
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("svc", 1)])
        self.assertEqual(self.run_to("staging", "s1"), 1)
        self.assertIn("cd.yml", self.stop())

    def test_required_contexts_refuses_an_unmodelled_entry(self):  # r1-13
        self.gh.rules[("org/svc", "staging")] = (None, [{"type": "required_status_checks", "parameters": {
            "strict_required_status_checks_policy": False,
            "required_status_checks": [{"context": "ci", "integration_id": 1, "extra": True}]}}])
        req, why = ship.rules_lib.required_contexts(self.gh.gh, "org/svc", "staging")
        self.assertIsNone(req)
        self.assertTrue(why)

    # gh api repos/kalpa-health/wellmed-assistant/rules/branches/develop, 2026-12-20: the org's
    # non_fast_forward and deletion rules carry no parameters at all (driver item 6)
    LIVE_KALPA_RULES = json.loads("""[{"type":"required_status_checks","parameters":{"strict_required_status_checks_policy":true,"do_not_enforce_on_create":false,"required_status_checks":[{"context":"ci / Lint","integration_id":15368},{"context":"ci / Unit Test","integration_id":15368},{"context":"ci / govulncheck","integration_id":15368},{"context":"gitleaks / Gitleaks","integration_id":15368}]},"ruleset_source_type":"Organization","ruleset_source":"Kalpa-Health","ruleset_id":26825895},{"type":"pull_request","parameters":{"required_approving_review_count":1,"dismiss_stale_reviews_on_push":false,"required_reviewers":[],"require_code_owner_review":true,"require_last_push_approval":false,"required_review_thread_resolution":false,"require_extra_approval_for_unattributed_changes":true,"allowed_merge_methods":["merge","squash","rebase"]},"ruleset_source_type":"Organization","ruleset_source":"Kalpa-Health","ruleset_id":26825890},{"type":"non_fast_forward","ruleset_source_type":"Organization","ruleset_source":"Kalpa-Health","ruleset_id":20640804},{"type":"deletion","ruleset_source_type":"Organization","ruleset_source":"Kalpa-Health","ruleset_id":20640804}]""")

    def test_parameterless_non_fast_forward_and_deletion_rules_are_modelled(self):  # driver item 6
        slug = "Kalpa-Health/wellmed-assistant"
        self.gh.rules[(slug, "develop")] = (None, self.LIVE_KALPA_RULES)
        req, why = ship.rules_lib.required_contexts(self.gh.gh, slug, "develop")
        self.assertEqual((req, why), (["ci / Lint", "ci / Unit Test", "ci / govulncheck", "gitleaks / Gitleaks"], ""))
        _, outside, _ = ship.rules_lib.protection(self.gh.gh, slug, "develop", strict_ok=True)
        self.assertEqual([o for o in outside if "non_fast_forward" in o or "deletion" in o], [],
                         "neither rule is outside the --admin allowlist")
        for r in ({"type": "non_fast_forward", "parameters": None}, {"type": "deletion", "parameters": None}):
            self.gh.rules[(slug, "develop")] = (None, self.LIVE_KALPA_RULES[:2] + [dict(r, ruleset_id=1)])
            self.assertEqual(ship.rules_lib.required_contexts(self.gh.gh, slug, "develop")[1], "", r)
        for r in ({"type": "creation"}, {"type": "update", "parameters": None}, {"type": "mystery"},
                  {"type": "deletion", "parameters": None, "extra": 1}):  # any other parameterless rule stays outside
            self.gh.rules[(slug, "develop")] = (None, self.LIVE_KALPA_RULES[:2] + [r])
            _, outside, _ = ship.rules_lib.protection(self.gh.gh, slug, "develop", strict_ok=True)
            self.assertTrue([o for o in outside if r["type"] in o], r)

    def test_no_serving_read_after_cd_waits_then_stops(self):  # r1-34
        self.cd_repo()
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("svc", 1)])
        reads = {"n": 0}

        def obs(env, rc):
            reads["n"] += 1
            return FakeHost.serving(FakeHost(self.gh), env, rc) if reads["n"] == 1 else None
        self.host.obs = obs
        self.assertEqual(self.run_to("staging", "s1"), 1)
        self.assertIn("deploy not proven within", self.stop())

    def test_unhealthy_during_boot_waits_then_proves(self):  # r1-09
        self.cd_repo()
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("svc", 1)])
        reads = {"n": 0}

        def obs(env, rc):
            reads["n"] += 1
            o = FakeHost.serving(FakeHost(self.gh), env, rc)
            o["upstreams"][0]["healthy"] = reads["n"] != 2
            return o
        self.host.obs = obs
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
        self.assertIn("staging svc #101 deploy ok", self.steps())

    def test_superseded_deploy_is_not_a_rollback(self):  # r1-09
        self.cd_repo()
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("svc", 1)])

        def later(slug, base, n):
            if base == "staging" and n == 101:
                self.hotfix("svc", "staging", "a.txt", "line 3\n", "line 3 later\n", "later deploy")
        self.gh.on_merge = later
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
        self.assertIn("staging svc #101 deploy ok", self.steps())

    def test_sync_must_belong_to_the_served_deploy(self):  # r1-12, r2-04
        up = dict(DeployProof.UP)
        o = {"flock": True, "upstreams": [up], "complete": rec("sha-abcdef1")}
        self.assertTrue(sl.judge_proof(o, "abcdef1234", True)[0])
        for bad in (rec("sha-0000000"), rec("sha-abcdef1", "pending"), rec("sha-abcdef1", "ok")):
            ok, why, code = sl.judge_proof(dict(o, complete=bad), "abcdef1234", True)
            self.assertEqual((ok, code), (False, "sync"), bad)
        d = dict(up, image="r/svc@sha256:" + "a" * 64)
        self.assertFalse(sl.judge_proof(dict(o, upstreams=[d], complete=rec("sha256:" + "a" * 64)), "abcdef1234", True)[0])


class Robust(Clocked):
    """11.1 fix: engine robustness — merge pinning, waits with deadlines, locks, redaction, PR block IO."""

    def one(self, files=None):
        self.repo("svc", files)
        self.config({"svc": ""})
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        return self.scope("s1", [("svc", 1)])

    def run_id(self):
        return next(ln.split()[1] for ln in self.out if ln.startswith("run "))

    def test_push_after_ci_is_judged_before_merge(self):  # r1-05
        self.one()
        late = []

        def push(slug, n):
            if not late:
                late.append(self.hotfix("svc", self.gh.prs[(slug, n)]["headRefName"], "a.txt", "line 29\n", "line 29 late\n"))
        self.gh.before_merge = push
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
        self.assertEqual(sum(1 for ln in self.out if ln == "staging svc #101 ci ok"), 2, self.out)

    def test_unknown_merge_state_waits(self):  # r1-16
        self.one()

        class Flip(dict):
            n = 0

            def get(s, k, d=None):
                s.n += 1
                return "UNKNOWN" if s.n <= 3 else d
        self.gh.mstate = Flip()
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)

    def test_update_branch_that_never_catches_up_stops(self):  # r1-17
        self.one()
        made, calls = self.gh.pr_create, []

        def pc(*a):
            n = made(*a)
            self.hotfix("svc", "staging", "a.txt", "line 0\n", "line 0 moved\n")
            return n

        def upd(slug, n):
            calls.append(n)
            if len(calls) > 40:
                raise Crash("update loop has no deadline")
        self.gh.pr_create, self.gh.update_branch = pc, upd
        self.assertEqual(self.run_to("staging", "s1"), 1)
        self.assertIn("catching up with staging still pending", self.stop())

    def test_wait_deadline_survives_resume(self):  # r2-13
        self.one()
        made, calls = self.gh.pr_create, []

        def pc(*a):
            n = made(*a)
            self.hotfix("svc", "staging", "a.txt", "line 0\n", "line 0 moved\n")
            return n

        def upd(slug, n):
            calls.append(n)
            if len(calls) == 2:
                raise Crash("killed mid-wait")
            if len(calls) > 20:
                raise Crash("resume restarted the wait's clock")
        now = {"t": 1000.0}  # a still clock: only the gap across the restart moves it
        p = mock.patch.object(ship.Engine, "clock", staticmethod(lambda: now["t"]))
        p.start()
        self.addCleanup(p.stop)
        self.gh.pr_create, self.gh.update_branch = pc, upd
        with self.assertRaises(Crash):
            self.run_to("staging", "s1")
        now["t"] += 120  # the process was down longer than max_wait_minutes
        self.assertEqual(self.ship("resume", self.run_id()), 1)
        self.assertIn("still pending", self.stop())
        self.assertLessEqual(len(calls), 3)

    def test_no_promotion_pr_when_every_pick_is_empty(self):  # r2-10: a net-empty source PR
        self.repo("svc")
        self.config({"svc": ""})
        self.feature("svc", 1, [("a.txt", "line 3\n", "line 3 x\n"), ("a.txt", "line 3 x\n", "line 3\n")])
        self.scope("s1", [("svc", 1)])
        made = []
        orig = self.gh.pr_create
        self.gh.pr_create = lambda *a: made.append(a[1]) or orig(*a)
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
        self.assertNotIn("staging", made)

    def test_lost_lock_stops_before_a_mutation(self):  # r2-14
        self.one()
        made = self.gh.pr_create

        def pc(*a):  # another run force-takes the lock while this one builds its PR
            w = self.src["svc"]
            git(w, "fetch", "-q", "origin")
            held, _ = sl.lock_read(sl.Git(w), "staging")
            self.assertTrue(held and sl.lock_release(sl.Git(w), "staging", held))
            self.assertTrue(sl.lock_take(sl.Git(w), "staging", "other", "bob", 1)[0])
            return made(*a)
        self.gh.pr_create = pc
        self.assertEqual(self.run_to("staging", "s1"), 1)
        self.assertIn("no longer this run's", self.stop())
        self.assertEqual([c for c in self.gh.calls if c[0] == "merge"], [])

    def test_tty_ask_without_a_terminal_is_none(self):  # r2-14
        with mock.patch("builtins.open", side_effect=OSError("no tty")):
            self.assertIsNone(ship.tty_ask("ship to prod? "))

    def test_failed_lock_release_is_a_stop(self):  # r1-14
        self.one()
        with mock.patch.object(sl, "lock_release", return_value=False):
            self.assertEqual(self.run_to("staging", "s1"), 1)
        self.assertIn("did not release", self.stop())
        self.assertNotIn("DONE", " ".join(self.out))

    def test_unlock_reports_failure_unknown_and_free(self):  # r1-15
        w = self.repo("svc")
        self.config({"svc": ""})
        self.assertEqual(self.ship("unlock", "--config", self.cfg, "--force"), 0)
        self.assertEqual(self.out[-1], "unlock svc: no lock")
        self.assertEqual(self.ship("unlock", "--config", self.cfg, "--force", "nope"), 1)
        self.assertIn("nope not in", self.out[-1])
        sl.lock_take(sl.Git(w), "staging", "r", "alex", 1)
        with mock.patch.object(sl, "lock_release", return_value=False):
            self.assertEqual(self.ship("unlock", "--config", self.cfg, "--force"), 1)

    def test_second_engine_on_a_run_refuses(self):  # r1-18
        self.one()
        self.gh.checks_of["org/svc"] = [{"name": "test", "state": "FAILURE", "run_id": "1"}]
        self.assertEqual(self.run_to("staging", "s1"), 1)
        rid = self.run_id()
        import fcntl
        held = open(os.path.join(self.t, "ship", "runs", rid, ".lock"), "a")
        self.addCleanup(held.close)
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertEqual(self.ship("resume", rid), 1)
        self.assertIn("another ship.py process", self.out[-1])

    def test_truncation_never_cuts_a_credential_loose(self):  # r2-06
        tok = "ghp_" + "A" * 36
        err = "x" * 290 + f"fatal: https://user:{tok}@github.com/o/r"
        g = sl.Git(tempfile.mkdtemp())
        with mock.patch.object(sl.subprocess, "run", return_value=subprocess.CompletedProcess([], 1, "", err)):
            with self.assertRaises(sl.Stop) as cm:
                g.run("fetch", "origin")
        self.assertNotIn("AAAAAAAA", str(cm.exception))
        self.assertNotIn("AAAAAAAA", sl.clip("x" * 10 + "https://u:" + "A" * 30 + "@h", -25))

    def test_credentials_are_redacted_and_run_dir_private(self):  # r1-19
        e = Stop("fatal: https://x-access-token:ghp_" + "a" * 36 + "@github.com/o/r.git denied")
        self.assertNotIn("ghp_", str(e))
        self.assertNotIn("x-access-token", str(e))
        self.one()
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
        d = os.path.join(self.t, "ship", "runs", self.run_id())
        self.assertEqual(os.stat(d).st_mode & 0o777, 0o700)

    def test_prblock_writes_are_locked_and_atomic(self):  # r1-20
        import threading
        p = os.path.join(self.t, "progress.md")
        with open(p, "w") as fh:
            fh.write("# s\n")
        ts = [threading.Thread(target=self.ship, args=("prblock", "add", p, "--repo", "svc", "--pr", str(i)))
              for i in range(1, 13)]
        with mock.patch.object(sl, "prblock_add", side_effect=lambda *a, _f=sl.prblock_add: (time.sleep(0.01),
                                                                                            _f(*a))[1]):
            [t.start() for t in ts]
            [t.join() for t in ts]
        self.assertEqual(sorted(r["pr"] for r in sl.prblock_parse(open(p).read())[1]), list(range(1, 13)))
        before = open(p).read()
        with self.assertRaises(RuntimeError):
            sl.prblock_edit(p, lambda t: (_ for _ in ()).throw(RuntimeError("killed")))
        self.assertEqual(open(p).read(), before)

    def test_prblock_on_a_missing_file_creates_nothing(self):  # r1-21
        p = os.path.join(self.t, "typo", "progress.md")
        os.makedirs(os.path.dirname(p))
        self.assertEqual(self.ship("prblock", "add", p, "--repo", "svc", "--pr", "1"), 1)
        self.assertFalse(os.path.exists(p))

    def test_prblock_exit_codes(self):  # r1-22
        p = os.path.join(self.t, "progress.md")
        with open(p, "w") as fh:
            fh.write(f"# s\n{sl.BLOCK_BEGIN}\n| Repo | PR |\n{sl.BLOCK_END}\n")
        self.assertEqual(self.ship("prblock", "set", p, "--repo", "svc", "--pr", "1"), 2)
        self.assertEqual(self.ship("prblock", "show", p), 1)
        self.assertTrue(self.out[-1].startswith("STOP"))

    def test_block_section_names_promote(self):  # r1-23
        self.assertIn("`/promote`", sl.BLOCK_SECTION)
        self.assertNotIn("/ship", sl.BLOCK_SECTION)

    def test_publish_skips_a_level_the_repo_lacks(self):  # r1-24
        self.repo("svc")
        self.repo("lib")
        self.config({"svc": "", "lib": ""}, levels=("develop", "staging"))
        with open(self.cfg, "a") as fh:
            fh.write('[repos.svc.levels.main]\ngating = ["test"]\n')
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.feature("lib", 2, [("c.txt", "", "pr2\n")])
        p = self.scope("s1", [("svc", 1), ("lib", 2)])
        git(self.gh.remotes["org/lib"], "branch", "-D", "main")  # really absent on the remote (r2-08)
        self.assertEqual(self.run_to("main", "s1"), 0, self.out)
        cells = {r["repo"]: r["cells"] for r in sl.prblock_parse(open(p).read())[1]}
        self.assertRegex(cells["svc"]["main"], r"^ok ")
        self.assertEqual(cells["lib"]["main"], "")

    def test_prod_token_file_cannot_stand_in_for_yes(self):  # r1-28
        self.one()
        self.answer = None
        self.assertEqual(self.run_to("main", "s1"), 1)
        rid = self.run_id()
        d = os.path.join(self.t, "ship", "runs", rid)
        with open(os.path.join(d, "prod-token"), "w") as fh:
            fh.write(json.load(open(os.path.join(d, "run.json")))["hash"])
        self.assertEqual(self.ship("resume", rid), 1)
        self.assertIn("needs Alex's yes", self.out[-1])

    def test_failed_rerun_is_a_stop(self):  # r1-30
        class G(sl.GitHub):
            def gh(self, *a):
                return 1, "", "HTTP 403"
        with self.assertRaises(Stop):
            G().rerun("o/r", "1")

    def test_worktrees_are_removed_after_done(self):  # r1-31
        self.one()
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
        self.assertFalse(os.path.exists(os.path.join(self.t, "ship", "wt", self.run_id(), "svc")))

    def test_block_missing_a_ladder_level_stops_before_anything_moves(self):  # r1-24
        self.repo("svc")
        self.config({"svc": ""})
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        p = self.scope("s1", [])
        with open(p, "w") as fh:
            fh.write(sl.prblock_add("# s1\n", ["develop", "staging"], "svc", 1, "1.1", "pr 1"))
        self.assertEqual(self.run_to("staging", "s1"), 1)
        self.assertIn("ladder needs main", self.stop())
        self.assertEqual(self.gh.merges, [])

    def test_dash_unit_reads_back_empty(self):  # r1-32
        t = sl.prblock_add("# s\n", ["develop"], "svc", 1, "", "")
        self.assertEqual(sl.prblock_parse(t)[1][0]["unit"], "")

    def test_malformed_separator_is_rejected(self):  # r1-33
        bad = f"{sl.BLOCK_BEGIN}\n| Repo | PR | Unit | Title | develop |\n|---|\n| svc | #12 | 1 | t | - |\n{sl.BLOCK_END}"
        with self.assertRaises(ValueError):
            sl.prblock_parse(bad)


def host_ns():
    """ship_lib.HOST_PY as a namespace. It runs on the Linux hosts; on a test machine without the
    Linux-only CLOCK_BOOTTIME (macOS) boot_epoch is stubbed, so every other host function still runs."""
    ns = {"__name__": "host"}
    exec(sl.HOST_PY, ns)
    if not hasattr(time, "CLOCK_BOOTTIME"):
        ns["boot_epoch"] = lambda: time.time() - time.monotonic()
    return ns


class HostRead(unittest.TestCase):
    """The host-side reader (ship_lib.HOST_PY) as pure functions: r1-03, r1-08, r1-11."""

    def setUp(self):
        self.ns = host_ns()

    def test_unreadable_upstream_conf_aborts_the_read(self):  # r2-05
        d = tempfile.mkdtemp()
        ok, bad = os.path.join(d, "a.conf"), os.path.join(d, "b.conf")
        with open(ok, "w") as fh:
            fh.write("upstream a { server 127.0.0.1:8001; }\n")
        os.symlink(os.path.join(d, "missing"), bad)  # matched by the glob, unreadable
        self.ns["sh"] = lambda c: ""
        with self.assertRaises(OSError):
            self.ns["main"]({"pidfile": "/nonexistent", "conf": os.path.join(d, "*.conf"), "health": "/h"})

    @unittest.skipUnless(hasattr(time, "CLOCK_BOOTTIME"), "Linux-only boot clock; the hosts are Linux")
    def test_boot_epoch_keeps_the_fraction(self):  # r2-07
        b = self.ns["boot_epoch"]()
        self.assertLess(abs(b - (time.time() - time.clock_gettime(time.CLOCK_BOOTTIME))), 0.5)
        stat = "4242 (nginx) S 1 " + " ".join(["0"] * 17) + " 250 0 0"
        self.assertEqual(self.ns["proc_start"](stat, 1000.5, 100), 1003.0)

    def test_process_start_is_stat_starttime_not_proc_mtime(self):
        stat = "4242 (nginx: worker (x)) S 1 " + " ".join(["0"] * 17) + " 500 0 0"
        self.assertEqual(self.ns["proc_start"](stat, btime=1000, hz=100), 1005.0)

    def test_draining_workers_are_ignored(self):
        procs = {11: ("nginx: worker process is shutting down", 50.0), 12: ("nginx: worker process", 90.0),
                 13: ("nginx: worker process", 95.0)}
        self.assertEqual(self.ns["serving_since"](procs), 90.0)
        self.assertIsNone(self.ns["serving_since"]({11: ("nginx: worker process is shutting down", 5.0)}))

    def test_images_match_the_exact_host_port(self):
        ps = ["r/a:sha-1111111|0.0.0.0:18001->80/tcp", "r/b:sha-2222222|0.0.0.0:8001->80/tcp, :::8001->80/tcp",
              "r/c:sha-3333333|127.0.0.1:8001->81/tcp"]
        self.assertEqual(self.ns["images_on"](ps, 8001), ["r/b:sha-2222222", "r/c:sha-3333333"])
        self.assertEqual(self.ns["images_on"](ps, 1800), [])


class Round3(Clocked):
    """11.1 fix4: the r3 findings — redaction before clipping, lock-bound SYNC/TAG, admin merges
    against a moved base or an ungated required check, lock ownership before every mutation."""

    def setUp(self):
        super().setUp()
        self.one(cd="during_baseline" in self._testMethodName)  # that test needs a deploying repo

    def one(self, cd=False):
        files = {"a.txt": "".join(f"line {i}\n" for i in range(30))}
        if cd:
            files[".github/workflows/cd.yml"] = "on:\n  push:\n    branches: [staging, main]\njobs: {}\n"
        self.repo("svc", files)
        self.config({"svc": 'cd_workflow = ".github/workflows/cd.yml"' if cd else ""})
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("svc", 1)])

    def steal(self):
        bare = self.gh.remotes["org/svc"]
        git(bare, "update-ref", "refs/ship/locks/staging", git(bare, "rev-parse", "develop"))

    def stolen_after_take(self):
        real = sl.lock_take

        def take(g, *a, **k):
            oid = real(g, *a, **k)
            self.steal()
            return oid
        return mock.patch.object(sl, "lock_take", take)

    # r3-01
    def test_first_err_redacts_before_clipping(self):
        err = "fatal: https://user:" + "p" * 300 + "@github.com/org/x\n"
        got = ship.rules_lib.first_err(err, 1)
        self.assertNotIn("ppppp", got)
        self.assertLessEqual(len(got), 200)

    def test_value_error_stop_is_redacted(self):
        bad = ValueError("remote https://u:tok123secretvalue@github.com/org/x is malformed")
        with mock.patch.object(ship, "load_config", side_effect=bad):
            self.assertEqual(self.run_to("staging", "s1"), 1)
        self.assertIn("STOP", "\n".join(self.out))
        self.assertNotIn("tok123secretvalue", "\n".join(self.out))

    # Alex 67/68: the engine never merges a source PR; /promote runs driver-merge for each first
    def test_engine_with_an_unmerged_source_pr_stops_and_names_driver_merge(self):
        self.gh.prs[("org/svc", 1)]["state"] = "OPEN"
        self.assertEqual(self.run_to("staging", "s1"), 1, self.out)
        self.assertIn("merge it with driver-merge (promote SKILL §3) first", self.stop())
        self.assertEqual([c for c in self.gh.calls if c[0] == "merge"], [])

    def test_build_push_after_lock_takeover_stops(self):
        with self.stolen_after_take():
            self.assertEqual(self.run_to("staging", "s1"), 1, self.out)
        self.assertIn("no longer this run's", self.stop())
        bare = self.gh.remotes["org/svc"]
        self.assertEqual(git(bare, "for-each-ref", "refs/heads/ship/"), "")

    def test_lock_takeover_during_baseline_stops_before_merge(self):
        real = self.host.serving

        def serving(env, rc):
            self.steal()
            return real(env, rc)
        self.host.serving = serving
        self.assertEqual(self.run_to("staging", "s1"), 1, self.out)
        self.assertIn("no longer this run's", self.stop())
        self.assertEqual([c for c in self.gh.calls if c[0] == "merge"], [])

class CompletionRecord(unittest.TestCase):
    """D65: a migrating service is proven by production-deploy.sh's one atomic completion record
    `<deploy_state>_COMPLETE` = {tag, sync, epoch}, read on the host in one call; no deploy lock."""

    OBS = {"flock": True, "upstreams": [{"name": "blue", "file_mtime": 10, "worker_start": 20,
                                         "image": "r/svc:sha-abcdef1", "healthy": True}],
           "complete": rec("sha-abcdef1")}

    def test_absent_or_malformed_record_is_code_record(self):
        self.assertTrue(sl.judge_proof(dict(self.OBS), "abcdef1234", True)[0])
        for bad in (None, "", "not json", "[]", json.dumps({"tag": "sha-abcdef1", "sync": "converged"}),
                    json.dumps({"tag": "sha-abcdef1", "sync": "converged", "epoch": "1"}),
                    json.dumps({"tag": "sha-abcdef1", "sync": "converged", "epoch": True}),
                    json.dumps({"tag": "", "sync": "converged", "epoch": 1})):
            with self.subTest(bad):
                o = dict(self.OBS, complete=bad, complete_err="ParameterNotFound" if bad is None else "")
                self.assertEqual(sl.judge_proof(o, "abcdef1234", True)[::2], (False, "record"))
        self.assertIn("ParameterNotFound", sl.judge_proof(dict(self.OBS, complete=None, complete_err="ParameterNotFound"),
                                                          "abcdef1234", True)[1])
        self.assertTrue(sl.judge_proof(dict(self.OBS, complete=None), "abcdef1234", False)[0])

    def ssm(self, rc_cfg, deploy=None):
        sent, other = [], []

        def fake(cmd, **kw):
            if "send-command" in cmd:
                sent.append(json.loads(cmd[cmd.index("--parameters") + 1])["commands"][0])
                return 0, "cid\n", ""
            if "get-command-invocation" in cmd:
                return 0, json.dumps(["Success", json.dumps(self.OBS)]), ""
            other.append(cmd)
            return 1, "", "unexpected"
        h = sl.Host(dict(deploy or {}))
        target = dict(rc_cfg, instance="i-1", flock="/var/lock/wellmed-nginx-edit.lock", nginx_pid="/run/nginx.pid")
        with mock.patch.object(sl, "sh", fake), mock.patch.object(sl.time, "sleep", lambda s: None):
            obs = h.serving("staging", target)
        return obs, sent, other

    def test_record_is_read_on_the_host_without_a_deploy_lock(self):  # also resolves 11.1-r4-07
        rc = {"upstream_conf": "/opt/wellmed/nginx/upstream-svc.conf", "health": "/health", "migrates": True,
              "deploy_state": "/wellmed/{env}/svc/DEPLOY_STATE"}
        obs, sent, other = self.ssm(rc, {"region": "ap-southeast-3"})
        self.assertEqual(other, [])
        script = sent[0]
        self.assertIn("/wellmed/staging/svc/DEPLOY_STATE_COMPLETE", script)
        self.assertNotIn("flock -s", script)  # no shared wait on the deploy's lock
        self.assertEqual(script.count("flock -w"), 1)  # only nginx-edit, within the poll budget
        self.assertEqual(obs["complete"], self.OBS["complete"])

    def test_migrating_repo_without_deploy_state_stops(self):
        with self.assertRaises(sl.Stop) as cm:
            self.ssm({"upstream_conf": "/x/*.conf", "migrates": True})
        self.assertIn("deploy_state", str(cm.exception))

    def test_host_reads_the_record_in_one_call(self):
        ns = host_ns()
        calls = []

        class P:
            def __init__(self, rc, out, err):
                self.returncode, self.stdout, self.stderr = rc, out, err

        def run(c, **kw):
            calls.append(c)
            if "missing" in c[c.index("--name") + 1]:
                return P(254, "", "An error occurred (ParameterNotFound) when calling the GetParameter operation\n")
            return P(0, rec("sha-abcdef1") + "\n", "")
        with mock.patch.object(ns["subprocess"], "run", run):
            self.assertEqual(ns["read_complete"]("/w/staging/svc/DEPLOY_STATE_COMPLETE", "ap-southeast-3"),
                             (rec("sha-abcdef1"), ""))
            val, why = ns["read_complete"]("/w/missing_COMPLETE", None)
        self.assertIsNone(val)
        self.assertIn("ParameterNotFound", why)
        self.assertEqual(sum("get-parameter" in c for c in calls), 2)
        self.assertIn("--region", calls[0])


class Round3Upstreams(unittest.TestCase):
    """r3-03 / r3-08: every server directive parses or the read aborts; health per upstream."""

    def setUp(self):
        self.ns = host_ns()

    def servers(self, conf, default="upstream-svc.conf"):
        return self.ns["servers_of"](conf, default)

    def test_compact_and_multi_server_lines(self):
        conf = ("upstream gateway_grpc { server 127.0.0.1:9001; }\n"
                "upstream gateway_http {\n  server 127.0.0.1:8001; server 127.0.0.1:8002 max_fails=3;\n}\n")
        self.assertEqual(self.servers(conf), [("gateway_grpc", 9001), ("gateway_http", 8001), ("gateway_http", 8002)])

    def test_include_directives_are_refused(self):  # 11.1-r4-03: an include hides servers from the inventory
        for conf in ("upstream svc { server 127.0.0.1:8001; include /etc/nginx/svc-extra.conf; }",
                     "include /opt/wellmed/nginx/upstream-*.conf;\n",
                     "http { include upstreams.conf; }"):
            with self.subTest(conf=conf), self.assertRaises(ValueError):
                self.servers(conf)

    def test_outer_include_is_allowed_when_health_names_the_upstreams(self):  # 11.1-r4-03
        conf = "http { include mime.types; upstream svc { server 127.0.0.1:8001; } }"
        self.assertEqual(self.ns["servers_of"](conf, "nginx.conf", True), [("svc", 8001)])
        with self.assertRaises(ValueError):
            self.ns["servers_of"]("upstream svc { include x.conf; }", "nginx.conf", True)

    def test_include_mode_bare_server_takes_the_file_name(self):
        self.assertEqual(self.servers("server 127.0.0.1:8001;\n"), [("upstream-svc.conf", 8001)])

    def test_down_backup_comments_and_quoted_braces(self):
        conf = ('http {\n  log_format x \'{"a": "$x"; }\';\n  upstream x {\n    server 127.0.0.1:8001;\n'
                "    # server 127.0.0.1:8002;\n    server 127.0.0.1:8003 down;\n    server 127.0.0.1:8004 backup;\n"
                "    server 127.0.0.1:8005 max_fails=3; # was 8006\n  }\n"
                "  server {\n    listen 80;\n    server_name a.example;\n    location / { proxy_pass http://x; }\n  }\n}\n")
        self.assertEqual(self.servers(conf, "nginx.conf"), [("x", 8001), ("x", 8005)])

    def test_unparsed_or_misplaced_server_aborts(self):
        for conf in ("upstream x { server unix:/run/x.sock; }\n", "upstream x { server 127.0.0.1:8001\n",
                     "upstream x { server 127.0.0.1:8001; }}\n", "http { server 127.0.0.1:8001; }\n",
                     "upstream x { server '127.0.0.1:8001; }\n"):
            with self.subTest(conf):
                with self.assertRaises(ValueError):
                    self.servers(conf)

    def run_main(self, files, health):
        d = tempfile.mkdtemp()
        for name, text in files.items():
            with open(os.path.join(d, name), "w") as fh:
                fh.write(text)
        probes = []
        self.ns["sh"] = lambda c: ""
        self.ns["probe"] = lambda port, how: probes.append((port, how)) or True
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.ns["main"]({"pidfile": "/nonexistent", "conf": os.path.join(d, "*.conf"), "health": health})
        return json.loads(buf.getvalue()), probes

    def test_health_per_upstream(self):
        obs, probes = self.run_main({"gateway-go.conf": "upstream gateway_http { server 127.0.0.1:8001; }\n"
                                                        "upstream gateway_grpc { server 127.0.0.1:9001; }\n"},
                                    {"gateway_http": "/health", "gateway_grpc": "grpc"})
        self.assertEqual(sorted(probes), [(8001, "/health"), (9001, "grpc")])
        self.assertEqual(len(obs["upstreams"]), 2)

    def test_health_table_naming_a_missing_upstream_aborts(self):
        with self.assertRaises(ValueError):
            self.run_main({"a.conf": "upstream a { server 127.0.0.1:8001; }\n"}, {"a": "/h", "b": "grpc"})

    def test_no_active_server_aborts(self):
        with self.assertRaises(ValueError):
            self.run_main({"a.conf": "upstream a { server 127.0.0.1:8001 down; }\n"}, "/h")


def fleet():
    """The Kalpa fleet as read from the repos on 2026-12-21 (lane 11.2 brief) — instance ids,
    nginx layout and locks; no AWS is contacted. nginx_pid values are this fixture's, the driver
    fills the real ones."""
    return {
        "ladder": ["develop", "staging", "main"], "envs": {"staging": "staging", "main": "prod"},
        "deploy": {
            "region": "ap-southeast-3",
            "hosts": {"staging": {"app": "i-0a52f9a2780aaf5fb", "fe": "i-05ec70f5ace28410a"},
                      "prod": {"app": "i-0f9b27db3e35d4c98", "fe": "i-0d9ed74d870f96048",
                               "webhost": "i-0163828b80f03e8a5"}},
            "roles": {"app": {"flock": "/var/lock/wellmed-nginx-edit.lock", "nginx_pid": "/run/nginx.pid"},
                      "fe": {"flock": "/opt/wellmed/.host.lock", "nginx_pid": "/run/nginx.pid"},
                      "webhost": {"nginx_pid": "/run/nginx.pid"}}},
        "repos": {
            "backbone": {"slug": "kalpa-health/backbone", "host": "app", "cd_workflow": ".github/workflows/cd.yml",
                         "upstream_conf": "/opt/wellmed/nginx/upstream-backbone.conf", "health": "grpc",
                         "levels": {"develop": {"cd_workflow": "none"}, "staging": {}, "main": {}}},
            "gateway-go": {"slug": "kalpa-health/gateway-go", "host": "fe", "cd_workflow": ".github/workflows/cd.yml",
                           "flock": "/var/lock/wellmed-nginx-edit.lock",  # not the fe host's (Alex, live 2026-12-21)
                           "upstream_conf": "/etc/nginx/conf.d/gateway-go.conf",
                           "upstreams": ["gateway_http", "gateway_grpc"],
                           "health": {"gateway_http": "/health", "gateway_grpc": "grpc"},
                           "levels": {"develop": {"cd_workflow": "none"}, "staging": {}, "main": {}}},
            "wellmed-fe": {"slug": "kalpa-health/wellmed-fe", "host": "fe", "cd_workflow": ".github/workflows/cd.yml",
                           "upstream_conf": "/opt/wellmed/nginx/upstream.conf", "health": "/api/health",
                           "version_from": "health", "version_field": "version",
                           "levels": {"develop": {"cd_workflow": "none"}, "staging": {}, "main": {}}},
            "wellmed-hq": {"slug": "kalpa-health/wellmed-hq", "host": "app", "cd_workflow": ".github/workflows/cd.yml",
                           "serve_port": 8082, "health": "/health", "version_from": "health",
                           "version_field": "version",
                           "levels": {"develop": {"cd_workflow": "none"}, "staging": {}, "main": {"host": "webhost"}}},
        }}


class HostByRole(unittest.TestCase):
    """11.2 item 1: `[deploy.hosts.<env>]` is a role -> instance table, `[repos.X] host` names the
    role (a level may override it), `[deploy.roles.<role>]` holds flock and nginx_pid. A missing
    key on a deploying repo/level is a STOP naming that key — never a default host."""

    def test_role_resolves_per_env_and_a_level_overrides_it(self):
        cfg = fleet()
        self.assertEqual(sl.deploy_host(cfg, "backbone", "staging")[:2], ("app", "i-0a52f9a2780aaf5fb"))
        self.assertEqual(sl.deploy_host(cfg, "backbone", "main")[:2], ("app", "i-0f9b27db3e35d4c98"))
        self.assertEqual(sl.deploy_host(cfg, "gateway-go", "main")[:2], ("fe", "i-0d9ed74d870f96048"))
        # wellmed-hq runs on the app host in staging and on the webhost in prod
        self.assertEqual(sl.deploy_host(cfg, "wellmed-hq", "staging")[:2], ("app", "i-0a52f9a2780aaf5fb"))
        self.assertEqual(sl.deploy_host(cfg, "wellmed-hq", "main")[:2], ("webhost", "i-0163828b80f03e8a5"))

    def test_target_carries_the_roles_lock_and_pidfile(self):
        t = sl.deploy_target(fleet(), "backbone", "staging")
        self.assertEqual((t["instance"], t["flock"], t["nginx_pid"], t["env"]),
                         ("i-0a52f9a2780aaf5fb", "/var/lock/wellmed-nginx-edit.lock", "/run/nginx.pid", "staging"))
        # one host, two locks: gateway-go's deploy uses wellmed-nginx-edit, wellmed-fe's the host lock
        self.assertEqual(sl.deploy_target(fleet(), "gateway-go", "staging")["flock"], "/var/lock/wellmed-nginx-edit.lock")
        cfg = fleet()
        cfg["repos"]["wellmed-fe"]["levels"]["staging"]["flock"] = "/opt/wellmed/.host.lock"
        self.assertEqual(sl.deploy_missing(cfg, "wellmed-fe", "staging"), [])
        self.assertEqual(sl.deploy_target(cfg, "wellmed-fe", "staging")["flock"], "/opt/wellmed/.host.lock")
        cfg["deploy"]["roles"]["fe"].pop("flock")
        self.assertEqual(sl.deploy_target(cfg, "gateway-go", "main")["flock"], "/var/lock/wellmed-nginx-edit.lock")
        self.assertIn("[deploy.roles.fe] flock", sl.deploy_missing(cfg, "wellmed-fe", "main"))

    def test_a_container_is_found_by_any_published_port(self):  # backbone-blue publishes HTTP and gRPC
        ps = ["kalpa/backbone:sha-46124bd0|0.0.0.0:62051->9090/tcp, :::62051->9090/tcp, 0.0.0.0:52051->8080/tcp"]
        ns = host_ns()
        self.assertEqual(ns["images_on"](ps, 52051), ["kalpa/backbone:sha-46124bd0"])
        self.assertEqual(ns["images_on"](ps, 62051), ["kalpa/backbone:sha-46124bd0"])


    def test_every_missing_key_is_named(self):
        cases = [
            (lambda c: c["repos"]["backbone"].pop("host"), "[repos.backbone] host"),
            (lambda c: c["deploy"]["hosts"]["prod"].pop("app"), "[deploy.hosts.prod] app"),
            (lambda c: c["deploy"]["hosts"].pop("prod"), "[deploy.hosts.prod] app"),
            (lambda c: c["deploy"]["roles"]["app"].pop("flock"), "[deploy.roles.app] flock"),
            (lambda c: c["deploy"]["roles"]["app"].pop("nginx_pid"), "[deploy.roles.app] nginx_pid"),
            (lambda c: c["deploy"].pop("roles"), "[deploy.roles.app] flock"),
            (lambda c: c["repos"]["backbone"].pop("upstream_conf"), "[repos.backbone] upstream_conf or serve_port"),
        ]
        for mutate, key in cases:
            with self.subTest(key):
                cfg = fleet()
                mutate(cfg)
                self.assertIn(key, sl.deploy_missing(cfg, "backbone", "main"))
                with self.assertRaises(Stop) as cm:
                    sl.deploy_target(cfg, "backbone", "main")
                self.assertIn(key, str(cm.exception))

    def test_a_level_override_naming_an_unknown_role_is_named(self):
        cfg = fleet()
        cfg["deploy"]["hosts"]["prod"].pop("webhost")
        self.assertIn("[deploy.hosts.prod] webhost", sl.deploy_missing(cfg, "wellmed-hq", "main"))

    def test_the_old_env_to_instance_string_is_refused(self):
        cfg = fleet()
        cfg["deploy"]["hosts"]["prod"] = "i-0f9b27db3e35d4c98"
        with self.assertRaises(Stop) as cm:
            sl.deploy_target(cfg, "backbone", "main")
        self.assertIn("[deploy.hosts.prod]", str(cm.exception))

    def test_host_reads_the_resolved_instance_lock_and_pidfile(self):
        sent, targets = [], []

        def fake(cmd, **kw):
            if "send-command" in cmd:
                targets.append(cmd[cmd.index("--instance-ids") + 1])
                sent.append(json.loads(cmd[cmd.index("--parameters") + 1])["commands"][0])
                return 0, "cid\n", ""
            return 0, json.dumps(["Success", json.dumps(CompletionRecord.OBS)]), ""
        t = sl.deploy_target(fleet(), "backbone", "main")
        with mock.patch.object(sl, "sh", fake), mock.patch.object(sl.time, "sleep", lambda s: None):
            sl.Host(fleet()["deploy"]).serving("prod", t)
        self.assertEqual(targets, ["i-0f9b27db3e35d4c98"])
        self.assertIn("exec 9</var/lock/wellmed-nginx-edit.lock", sent[0])
        self.assertNotIn("exec 9>", sent[0])  # no O_CREAT: protected_regular refuses root in /var/lock
        self.assertIn("[ -e /var/lock/wellmed-nginx-edit.lock ] ||", sent[0])
        self.assertNotIn("/var/lock/nginx-edit.lock", sent[0])
        self.assertIn('"pidfile": "/run/nginx.pid"', sent[0])

    def test_host_never_reads_an_unresolved_target(self):
        with self.assertRaises(Stop):
            sl.Host(fleet()["deploy"]).serving("prod", fleet()["repos"]["backbone"])


class DeployConfigEngine(Fixture):
    def test_a_missing_key_on_any_reached_level_stops_before_anything_moves(self):  # 11.2 item 1
        self.repo("svc", {"a.txt": "".join(f"line {i}\n" for i in range(30)),
                          ".github/workflows/cd.yml": "on:\n  push:\n    branches: [staging, main]\njobs: {}\n"})
        self.feature("svc", 7, [("b.txt", "", "pr7\n")])
        self.config({"svc": 'cd_workflow = ".github/workflows/cd.yml"\nhost = "app"\n'
                            'upstream_conf = "/opt/wellmed/nginx/upstream-svc.conf"'}, deploy=False,
                    extra='[deploy.roles.app]\nflock = "/var/lock/wellmed-nginx-edit.lock"\nnginx_pid = "/run/nginx.pid"\n'
                          '[deploy.hosts.develop]\napp = "i-0c1d2e3f4a5b6c7d8"\n'
                          '[deploy.hosts.staging]\napp = "i-0a52f9a2780aaf5fb"')
        self.scope("1-a", [("svc", 7)])
        self.answer = "yes"
        self.assertEqual(self.ship("plan", "--config", self.cfg, "--to", "main", "1-a"), 0, self.out)
        before = git(self.gh.remotes["org/svc"], "rev-parse", "staging")
        self.assertEqual(self.run_to("main", "1-a"), 1)
        self.assertIn("[deploy.hosts.main] app", self.stop())
        self.assertEqual(git(self.gh.remotes["org/svc"], "rev-parse", "staging"), before)
        self.assertEqual(self.host.reads, [])


class HealTargets(Fixture):
    """11.2-r5-04: a heal writes every level below the top, so each needs its deploy config."""

    def test_a_heal_only_level_without_deploy_config_stops_before_anything_moves(self):
        self.repo("svc", {"a.txt": "a\n", ".github/workflows/cd.yml":
                          "on:\n  push:\n    branches: [develop, staging, main]\njobs: {}\n"})
        self.feature("svc", 7, [("b.txt", "", "pr7\n")])
        self.config({"svc": 'cd_workflow = ".github/workflows/cd.yml"\nhost = "app"\n'
                            'upstream_conf = "/opt/wellmed/nginx/upstream-svc.conf"'}, deploy=False,
                    extra='[deploy.roles.app]\nflock = "/var/lock/wellmed-nginx-edit.lock"\nnginx_pid = "/run/nginx.pid"\n'
                          '[deploy.hosts.staging]\napp = "i-0a52f9a2780aaf5fb"\n'
                          '[deploy.hosts.main]\napp = "i-0d9ed74d870f96048"')
        self.scope("1-a", [("svc", 7)])
        self.assertEqual(self.run_to("main", "1-a"), 1)
        self.assertIn("[deploy.hosts.develop] app", self.stop())
        self.assertEqual((self.gh.merges, self.host.reads), ([], []))

    def test_the_levels_a_run_writes(self):
        cfg = {"ladder": ["develop", "staging", "uat", "main"]}
        self.assertEqual(ship.written_levels(cfg, "staging"), ["develop", "staging", "uat"])
        self.assertEqual(ship.written_levels(cfg, "main"), cfg["ladder"])


class NothingLeftToWrite(LockFixture):
    """11.2-r6-01: the content is on the level, by another run's merge. That is not a deploy."""
    CD = "on:\n  push:\n    branches: [develop, staging, main]\njobs: {}\n"

    def setUp(self):
        super().setUp()
        self.config({"svc": 'cd_workflow = ".github/workflows/cd.yml"'})
        w = self.w
        git(w, "fetch", "-q", "origin")
        git(w, "checkout", "-q", "--detach", "origin/main")
        self.write("svc", ".github/workflows/cd.yml", self.CD)
        git(w, "add", "-A")
        git(w, "commit", "-qm", "cd")
        for lv in ("staging", "main"):
            git(w, "push", "-q", "origin", f"HEAD:refs/heads/{lv}")
        bare_merge(self.gh.remotes["org/svc"], "develop", "main", "Merge main into develop")
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)  # the other run: it lands #1
        self.out.clear()
        self.gh.merges.clear()
        self.tip = git(self.gh.remotes["org/svc"], "rev-parse", "staging")

    def test_a_deployed_level_is_proven_and_done(self):
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
        self.assertEqual(self.gh.merges, [])
        self.assertIn("staging svc #0 cd ok", self.steps())
        self.assertIn("staging svc #0 deploy ok", self.steps())

    def test_a_failed_deploy_of_it_stops(self):
        self.gh.cd = "failure"
        self.assertEqual(self.run_to("staging", "s1"), 1)
        self.assertIn(f"svc staging CD failed for {self.tip[:8]}", self.stop())

    def cancelled_then(self, later):
        """The tip's CD run was cancelled by a later push onto staging, whose run ends `later`."""
        old, bare = self.tip, self.gh.remotes["org/svc"]
        new = git(bare, "commit-tree", f"{old}^{{tree}}", "-p", old, "-m", "release")
        git(bare, "update-ref", "refs/heads/staging", new)
        self.gh.cd_run = lambda slug, branch, sha, wf: "cancelled" if sha == old else later
        eng = ship.Engine(ship.load_config(self.cfg), {"run": "r", "owner": "a", "scopes": ["s1"]}, self.gh,
                          self.host, out=self.out.append, sleep=lambda s: None)
        eng.git("svc").fetch()
        eng.claim("svc", "staging")
        return eng, old

    def test_a_cancelled_cd_is_proven_by_the_later_run_that_carried_it(self):
        eng, old = self.cancelled_then("success")
        self.assertEqual(eng.prove("staging", "svc", 7, old), "done")
        eng.release()
        self.assertIn("staging svc #7 cd ok", self.steps())
        self.assertIn("staging svc #7 deploy ok", self.steps())

    def test_a_cancelled_cd_with_no_later_success_stops(self):
        eng, old = self.cancelled_then("failure")
        with self.assertRaises(ship.Stop) as e:
            eng.prove("staging", "svc", 7, old)
        eng.release()
        self.assertIn(f"CD failed for {old[:8]}: cancelled", str(e.exception))
        self.assertIn("staging svc #7 cd fail", self.steps())

    def test_a_level_serving_something_else_is_not_done(self):
        self.host.obs = lambda env, rc: {"flock": True, "complete": rec("sha-0000000"), "upstreams": [
            {"name": "blue", "file_mtime": 1, "worker_start": 2, "image": "r/x:sha-0000000", "healthy": True}]}
        cfg = ship.load_config(self.cfg)
        eng = ship.Engine(cfg, {"run": "r", "owner": "a", "scopes": ["s1"]}, self.gh, self.host,
                          out=self.out.append, sleep=lambda s: None)
        eng.claim("svc", "staging")
        self.assertEqual(eng.landed("staging", "svc", self.fail), "wait")
        eng.release()

    def test_it_waits_for_the_run_that_holds_the_level(self):
        oid = sl.lock_take(self.g, "staging", "other", "bob", 12)
        cfg = ship.load_config(self.cfg)
        eng = ship.Engine(cfg, {"run": "r", "owner": "a", "scopes": ["s1"]}, self.gh, self.host,
                          out=self.out.append, sleep=lambda s: None)

        def act(lv, repo):
            return eng.landed(lv, repo, act, lv, repo)
        self.assertEqual(eng.tick(act, "staging", "svc"), "wait")
        self.assertIn("staging svc wait other", self.out)
        sl.lock_release(self.g, "staging", oid)
        eng.queue.clear()
        self.assertEqual(eng.tick(act, "staging", "svc"), "done")
        self.assertEqual(self.held(), {})

    def test_a_deploy_under_hundreds_of_quiet_commits_or_a_workflow_gap_is_still_owed(self):
        bare = self.gh.remotes["org/svc"]
        tree = git(bare, "rev-parse", "staging^{tree}")
        rows = [x for x in git(bare, "ls-tree", tree).split("\n") if not x.endswith("\t.github")]
        gap = subprocess.run(["git", "-C", bare, "mktree"], input="\n".join(rows) + "\n", text=True,
                             capture_output=True, check=True).stdout.strip()
        for name, trees in (("quiet", [tree] * 205), ("gap", [gap])):
            with self.subTest(name):
                # quiet: tree-equal commits; gap: the workflow is removed, then the tip restores it alone
                tip = self.tip
                for i, t in enumerate(trees):
                    tip = git(bare, "commit-tree", t, "-p", tip, "-m", f"{name} {i}")
                git(bare, "update-ref", "refs/heads/staging", tip)
                eng = ship.Engine(ship.load_config(self.cfg), {"run": "r", "owner": "a", "scopes": ["s1"]}, self.gh,
                                  self.host, out=self.out.append, sleep=lambda s: None)
                g = eng.git("svc")
                g.fetch()
                quiet = git(bare, "commit-tree", tree, "-p", tip, "-m", "back")
                git(bare, "update-ref", "refs/heads/staging", quiet)
                g.fetch()
                real = eng.deploys
                with mock.patch.object(eng, "deploys", lambda g, lv, repo, a, b: b != quiet and real(g, lv, repo, a, b)):
                    self.assertEqual(eng.deploying(g, "staging", "svc"), [self.tip])

    def test_a_commit_pushed_under_later_ones_is_proven_by_their_run(self):
        w = self.w
        git(w, "fetch", "-q", "origin")
        git(w, "checkout", "-q", "--detach", "origin/staging")
        for i in range(2):
            self.edit("svc", "a.txt", f"line {i}\n", f"line {i} x\n")
            git(w, "commit", "-qam", f"c{i}")
        git(w, "push", "-q", "origin", "HEAD:refs/heads/staging")
        tip = git(w, "rev-parse", "HEAD")
        g = sl.Git(w)
        g.fetch()
        eng = ship.Engine(ship.load_config(self.cfg), {"run": "r", "owner": "a", "scopes": ["s1"]}, self.gh, self.host,
                          out=self.out.append, sleep=lambda s: None)
        with mock.patch.object(eng, "deploying", lambda *a: [git(w, "rev-parse", "HEAD^")]), \
                mock.patch.object(self.gh, "cd_run", lambda slug, lv, sha, wf: "success" if sha == tip else None):
            eng.claim("svc", "staging")
            self.assertEqual(eng.landed("staging", "svc", self.fail), "done")
            eng.release()
        self.assertIn("staging svc #0 deploy ok", self.steps())


class WorkflowProof(Fixture):
    """11.2-fix2 item 5 (Alex 78 A): `proof = "workflow"` on a repo with no deploy host — the CD run
    for the merge commit is the proof. Opt-in only: a missing host without it still STOPs."""

    def start(self, more="", deploy=False, extra=""):
        self.repo("svc", {"a.txt": "a\n", ".github/workflows/cd.yml":
                          "on:\n  push:\n    branches: [staging, main]\njobs: {}\n"})
        self.feature("svc", 7, [("b.txt", "", "pr7\n")])
        self.config({"svc": f'cd_workflow = ".github/workflows/cd.yml"\n{more}'}, deploy=deploy, extra=extra)
        self.scope("1-a", [("svc", 7)])
        self.answer = "yes"

    def test_the_cd_run_of_each_merge_is_the_proof_and_no_host_is_read(self):
        self.start('proof = "workflow"')
        self.assertEqual(self.run_to("main", "1-a"), 0, self.out)
        self.assertEqual(self.host.reads, [])
        for lv in ("staging", "main"):
            self.assertTrue(any(re.match(rf"{lv} svc #\d+ cd ok", o) for o in self.out), self.out)
            self.assertTrue(any(re.match(rf"{lv} svc #\d+ deploy ok", o) for o in self.out), self.out)
        runs = os.path.join(self.t, "ship", "runs")
        (run,) = os.listdir(runs)
        with open(os.path.join(runs, run, "journal.jsonl")) as fh:
            proofs = [e for e in map(json.loads, fh) if e.get("event") == "proof"]
        self.assertEqual(len(proofs), 2)
        self.assertTrue(all("workflow" in p["why"] and "no host read" in p["why"] for p in proofs), proofs)

    def test_a_failed_cd_run_stops(self):
        self.start('proof = "workflow"')
        with mock.patch.object(type(self.gh), "cd_run", lambda *a: "failure"):
            self.assertEqual(self.run_to("main", "1-a"), 1)
        self.assertIn("svc staging CD failed", self.stop())

    def test_without_the_opt_in_a_missing_host_still_stops(self):
        self.start()
        self.assertEqual(self.run_to("main", "1-a"), 1)
        self.assertIn("[repos.svc] host", self.stop())
        self.assertEqual(self.gh.merges, [])

    def test_config_rule(self):
        def missing(level=None, **repo):
            return sl.deploy_missing({"repos": {"svc": dict(repo, levels={"staging": level or {}})}}, "svc", "staging")
        self.assertEqual(missing(proof="workflow"), [])
        for bad in ("none", "Workflow", "", True, "host"):
            with self.subTest(bad):
                self.assertTrue(any(m.startswith("[repos.svc] proof (") for m in missing(proof=bad)), bad)
        for key, val in (("host", "app"), ("serve_port", 80), ("upstream_conf", "/x"), ("migrates", True),
                         ("deploy_state", "/x")):  # a repo a host proof can judge never downgrades
            with self.subTest(key):
                (m,) = missing(proof="workflow", **{key: val})
                self.assertIn(f'proof = "workflow" or {key}, not both', m)
        self.assertIn('proof = "workflow" or host, not both', missing(level={"host": "app"}, proof="workflow")[0])
        self.assertTrue(any("per repo, not per level" in m for m in missing(level={"proof": "workflow"})))


class TagMatch(unittest.TestCase):
    """11.2 item 2: a served tag proves the merge only as `sha-<hex>`, >= 7 hex, a prefix of the
    merge sha. `git rev-parse --short` length varies by repo (backbone 8, finance 7)."""

    BACKBONE = "46124bd0" + "9" * 32
    FINANCE = "0f60711" + "c" * 33

    @staticmethod
    def obs(image):
        return {"flock": True, "upstreams": [{"name": "upstream-svc.conf:52051", "port": 52051, "file_mtime": 10,
                                              "worker_start": 20, "images": [image], "healthy": True}]}

    def test_rule(self):
        for tag, sha, ok in (("sha-46124bd0", self.BACKBONE, True), ("sha-0f60711", self.FINANCE, True),
                             ("sha-" + self.BACKBONE, self.BACKBONE, True),
                             ("sha-46124bd9", self.BACKBONE, False),     # 8th char differs: not this commit
                             ("sha-46124b", self.BACKBONE, False),       # 6 hex: too short to name a commit
                             ("sha-46124bd0-dirty", self.BACKBONE, False), ("46124bd0", self.BACKBONE, False),
                             ("sha-46124BD0", self.BACKBONE, False), ("latest", self.BACKBONE, False)):
            with self.subTest(tag):
                self.assertEqual(sl.tag_proves(tag, sha), ok)
                self.assertEqual(sl.judge_proof(self.obs(f"kalpa/backbone:{tag}"), sha, False)[0], ok)

    def test_tag_is_read_from_the_image_reference(self):
        self.assertEqual(sl.image_tag("kalpa/backbone:sha-46124bd0"), "sha-46124bd0")
        self.assertEqual(sl.image_tag("reg:5000/kalpa/backbone:sha-46124bd0"), "sha-46124bd0")
        self.assertEqual(sl.image_tag("reg:5000/kalpa/backbone"), "")
        self.assertEqual(sl.image_tag("kalpa/backbone:sha-46124bd0@sha256:" + "a" * 64), "sha-46124bd0")

    def test_superseded_reads_the_same_rule(self):
        d = tempfile.mkdtemp()
        for c in (["init", "-q", "-b", "staging"], ["commit", "-q", "--allow-empty", "-m", "merge"]):
            subprocess.run(["git", "-C", d, *c], check=True, capture_output=True,
                           env=dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                                    GIT_COMMITTER_EMAIL="t@t"))
        merge = git(d, "rev-parse", "HEAD")
        git(d, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "later")
        later = git(d, "rev-parse", "HEAD")
        g = sl.Git(d)
        self.assertEqual(ship.Engine.superseded(g, self.obs(f"k/b:sha-{later[:8]}"), merge), later)
        self.assertIsNone(ship.Engine.superseded(g, self.obs(f"k/b:sha-{later[:6]}"), merge))
        self.assertIsNone(ship.Engine.superseded(g, self.obs(f"k/b:sha-{later[:8]}-rc"), merge))


class CommitFromHealth(unittest.TestCase):
    """11.2 item 3: `version_from = "health"` reads the served commit from the health JSON
    (`version_field`) on each upstream port, by the tag_proves prefix rule on bare hex; flock,
    loaded-upstream and health checks stay. `serve_port` is a fixed port with no nginx: no
    upstream file, no worker-start check, no flock unless configured (wellmed-hq)."""

    SHA = "3f9c2e1d" + "a" * 32

    def setUp(self):
        self.ns = host_ns()

    def test_fleet_config_resolves(self):
        cfg = fleet()
        cfg["repos"]["wellmed-fe"]["flock"] = "/opt/wellmed/.host.lock"
        for repo in ("wellmed-fe", "wellmed-hq"):
            for lv in ("staging", "main"):
                with self.subTest(repo=repo, lv=lv):
                    self.assertEqual(sl.deploy_missing(cfg, repo, lv), [])
        hq = sl.deploy_target(cfg, "wellmed-hq", "staging")
        self.assertIsNone(hq["flock"])  # the app role's nginx lock is not hq's: no nginx in front of it
        self.assertEqual(hq["serve_port"], 8082)
        self.assertEqual(sl.deploy_target(cfg, "wellmed-hq", "main")["instance"], "i-0163828b80f03e8a5")

    def test_bad_version_settings_are_named(self):
        cases = [
            (lambda r: r.pop("version_field"), "wellmed-fe", "[repos.wellmed-fe] version_field"),
            (lambda r: r.update(version_from="tag"), "wellmed-fe", "[repos.wellmed-fe] version_from"),
            (lambda r: r.update(health="grpc"), "wellmed-fe", "[repos.wellmed-fe] health"),
            (lambda r: r.update(migrates=True, deploy_state="/w/{env}/fe/DEPLOY_STATE"), "wellmed-fe",
             "[repos.wellmed-fe] version_from"),
            (lambda r: r.update(upstream_conf="/opt/x.conf"), "wellmed-hq", "[repos.wellmed-hq] serve_port"),
            (lambda r: r.update(serve_port="8082"), "wellmed-hq", "[repos.wellmed-hq] serve_port"),
            (lambda r: r.pop("serve_port"), "wellmed-hq", "[repos.wellmed-hq] upstream_conf"),
        ]
        for mutate, repo, key in cases:
            with self.subTest(key=key, repo=repo):
                cfg = fleet()
                cfg["repos"]["wellmed-fe"]["flock"] = "/opt/wellmed/.host.lock"
                mutate(cfg["repos"][repo])
                self.assertTrue(any(key in m for m in sl.deploy_missing(cfg, repo, "main")),
                                sl.deploy_missing(cfg, repo, "main"))

    def test_judge_reads_the_health_commit_by_the_prefix_rule(self):
        def obs(version, **kw):
            return {"flock": True, "upstreams": [dict({"name": "upstream.conf:3001", "port": 3001, "file_mtime": 10,
                                                       "worker_start": 20, "version": version, "healthy": True}, **kw)]}
        for v, ok in ((self.SHA, True), (self.SHA[:7], True), (self.SHA[:8], True), (self.SHA[:6], False),
                      ("3f9c2e1e", False), ("sha-" + self.SHA[:7], False), (None, False), (7, False)):
            with self.subTest(v):
                self.assertEqual(sl.judge_proof(obs(v), self.SHA, False)[0], ok)
        self.assertEqual(sl.judge_proof(obs(self.SHA, healthy=False), self.SHA, False)[2], "unhealthy")
        self.assertEqual(sl.judge_proof(obs(self.SHA, worker_start=5), self.SHA, False)[2], "mid-swap")
        fixed = obs(self.SHA[:7], file_mtime=None, worker_start=None)
        self.assertEqual(sl.judge_proof(fixed, self.SHA, False)[2], "mid-swap")  # nginx proofs keep the check
        self.assertTrue(sl.judge_proof(fixed, self.SHA, False, nginx=False)[0])

    def run_main(self, args, files=None, body='{"version": "3f9c2e1"}'):
        d = tempfile.mkdtemp()
        for name, text in (files or {}).items():
            with open(os.path.join(d, name), "w") as fh:
                fh.write(text)
        calls = []
        self.ns["sh"] = lambda c: calls.append(c) or ""
        self.ns["fetch"] = lambda port, path: calls.append((port, path)) or (True, body)
        self.ns["probe"] = lambda port, how: self.fail("version mode reads health through fetch")
        if files:
            args = dict(args, conf=os.path.join(d, "*.conf"))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.ns["main"](args)
        return json.loads(buf.getvalue()), calls

    def test_host_serve_port_reads_one_fixed_port(self):  # wellmed-hq: systemd on 127.0.0.1:8082
        obs, calls = self.run_main({"port": 8082, "health": "/health", "version": "version"})
        self.assertEqual(obs["upstreams"], [{"name": "port:8082", "port": 8082, "file_mtime": None,
                                             "worker_start": None, "version": "3f9c2e1", "healthy": True}])
        self.assertEqual(calls, [(8082, "/health")])  # no pgrep, no docker ps
        self.assertTrue(sl.judge_proof(obs, self.SHA, False, nginx=False)[0])

    def test_host_serve_port_reads_the_completion_record_too(self):  # 11.2-r5-05
        asked = []
        self.ns["read_complete"] = lambda name, region: asked.append((name, region)) or ({"tag": "x"}, "")
        obs, _ = self.run_main({"port": 8082, "health": "/health", "version": "version",
                                "complete": {"name": "/w/hq/DEPLOY_STATE", "region": "r1"}})
        self.assertEqual((obs["complete"], obs["complete_err"]), ({"tag": "x"}, ""))
        self.assertEqual(asked, [("/w/hq/DEPLOY_STATE", "r1")])

    def test_host_version_behind_the_nginx_upstream(self):  # wellmed-fe: PM2 behind upstream.conf
        obs, calls = self.run_main({"pidfile": "/nonexistent", "health": "/api/health", "version": "version"},
                                   {"upstream.conf": "server 127.0.0.1:3001;\n"}, body=json.dumps({"version": self.SHA}))
        u = obs["upstreams"][0]
        self.assertEqual((u["port"], u["version"], u["healthy"]), (3001, self.SHA, True))
        self.assertNotIn("images", u)
        self.assertIn((3001, "/api/health"), calls)

    def test_serve_port_in_image_mode_reads_the_container_on_that_port(self):
        self.ns["sh"] = lambda c: "kalpa/hq:sha-3f9c2e1|0.0.0.0:8082->8082/tcp" if "docker" in c else ""
        self.ns["probe"] = lambda port, how: True
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.ns["main"]({"port": 8082, "health": "/health"})
        obs = json.loads(buf.getvalue())
        self.assertEqual(obs["upstreams"][0]["images"], ["kalpa/hq:sha-3f9c2e1"])
        self.assertTrue(sl.judge_proof(obs, self.SHA, False, nginx=False)[0])

    def test_unreadable_health_json_serves_no_commit(self):
        for body in ("not json", "[]", "{}", '{"version": {"sha": "x"}}'):
            with self.subTest(body):
                obs, _ = self.run_main({"port": 8082, "health": "/health", "version": "version"}, body=body)
                self.assertIsNone(obs["upstreams"][0]["version"])
                self.assertEqual(sl.judge_proof(obs, self.SHA, False, nginx=False)[2], "image")
        obs, _ = self.run_main({"port": 8082, "health": "/health", "version": "build.sha"},
                               body='{"build": {"sha": "3f9c2e1"}}')
        self.assertEqual(obs["upstreams"][0]["version"], "3f9c2e1")

    def test_serve_port_host_script_takes_no_lock_and_no_pidfile(self):
        sent = []

        def fake(cmd, **kw):
            if "send-command" in cmd:
                sent.append(json.loads(cmd[cmd.index("--parameters") + 1])["commands"][0])
                return 0, "cid\n", ""
            return 0, json.dumps(["Success", json.dumps({"flock": True, "upstreams": []})]), ""
        cfg = fleet()
        with mock.patch.object(sl, "sh", fake), mock.patch.object(sl.time, "sleep", lambda s: None):
            sl.Host(cfg["deploy"]).serving("prod", sl.deploy_target(cfg, "wellmed-hq", "main"))
            cfg["repos"]["wellmed-hq"]["flock"] = "/opt/wellmed/hq.lock"
            sl.Host(cfg["deploy"]).serving("prod", sl.deploy_target(cfg, "wellmed-hq", "main"))
        self.assertNotIn("flock", sent[0].split("python3 -")[0])
        self.assertIn('"port": 8082', sent[0])
        self.assertNotIn("pidfile", sent[0].split("<<'SHIP_PY'")[0])
        self.assertIn("exec 9</opt/wellmed/hq.lock", sent[1])


class CommitFromHealthEngine(Clocked):
    def test_serve_port_health_version_proves_and_follows_a_later_deploy(self):
        self.repo("hq", {"a.txt": "".join(f"line {i}\n" for i in range(30)),
                         ".github/workflows/cd.yml": "on:\n  push:\n    branches: [staging, main]\njobs: {}\n"})
        self.config({"hq": 'cd_workflow = ".github/workflows/cd.yml"\nserve_port = 8082\nversion_from = "health"\n'
                           'version_field = "version"'})
        self.feature("hq", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("hq", 1)])

        def obs(env, rc):
            self.assertEqual(rc["serve_port"], 8082)
            tip = git(self.gh.remotes["org/hq"], "rev-parse", env)
            return {"flock": True, "upstreams": [{"name": "port:8082", "port": 8082, "file_mtime": None,
                                                  "worker_start": None, "version": tip[:7], "healthy": True}]}
        self.host.obs = obs

        def later(slug, base, n):
            if base == "staging" and n == 101:
                self.hotfix("hq", "staging", "a.txt", "line 3\n", "line 3 later\n", "later deploy")
        self.gh.on_merge = later
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
        self.assertIn("staging hq #101 deploy ok", self.steps())


GATEWAY_CONF = """# /etc/nginx/conf.d/gateway-go.conf (shape read 2026-12-21)
upstream gateway_http {
    server 127.0.0.1:18080;
}
upstream gateway_grpc {
    server 127.0.0.1:19090;
}
server {
    listen 443 ssl http2;
    server_name api.example;
    include /etc/nginx/gateway-extra.d/*.conf;
    location / { proxy_pass http://gateway_http; }
    location /grpc { grpc_pass grpc://gateway_grpc; }
}
"""


class OuterInclude(unittest.TestCase):
    """11.2 item 4: `[repos.X] upstreams` names the upstreams to inventory; with it, an include
    outside any upstream is allowed and only the named upstreams are read. Without it the refusal
    stays — a health table alone no longer licenses an outer include."""

    def setUp(self):
        self.ns = host_ns()

    def run_main(self, args, conf=GATEWAY_CONF):
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "gateway-go.conf"), "w") as fh:
            fh.write(conf)
        probes = []
        self.ns["sh"] = lambda c: ""
        self.ns["probe"] = lambda port, how: probes.append((port, how)) or True
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.ns["main"](dict({"pidfile": "/nonexistent", "conf": os.path.join(d, "gateway-go.conf")}, **args))
        return json.loads(buf.getvalue()), probes

    HEALTH = {"gateway_http": "/health", "gateway_grpc": "grpc"}

    def test_named_upstreams_read_past_a_server_level_include(self):
        obs, probes = self.run_main({"health": self.HEALTH, "upstreams": ["gateway_http", "gateway_grpc"]})
        self.assertEqual(sorted(probes), [(18080, "/health"), (19090, "grpc")])
        self.assertEqual(sorted(u["name"] for u in obs["upstreams"]), ["gateway_grpc:19090", "gateway_http:18080"])

    def test_only_the_named_upstreams_are_read(self):
        obs, probes = self.run_main({"health": "/health", "upstreams": ["gateway_http"]})
        self.assertEqual(probes, [(18080, "/health")])

    def test_without_upstreams_the_outer_include_is_refused(self):
        for health in (self.HEALTH, "/health"):
            with self.subTest(health=health), self.assertRaises(ValueError):
                self.run_main({"health": health})

    def test_a_named_upstream_that_is_absent_aborts(self):
        with self.assertRaises(ValueError):
            self.run_main({"health": "/health", "upstreams": ["gateway_http", "gateway_ws"]})

    def test_an_include_inside_an_upstream_still_aborts(self):
        conf = GATEWAY_CONF.replace("server 127.0.0.1:18080;", "server 127.0.0.1:18080; include /etc/x.conf;")
        with self.assertRaises(ValueError):
            self.run_main({"health": "/health", "upstreams": ["gateway_http"]}, conf)

    def test_host_passes_the_named_upstreams(self):
        sent = []

        def fake(cmd, **kw):
            if "send-command" in cmd:
                sent.append(json.loads(cmd[cmd.index("--parameters") + 1])["commands"][0])
                return 0, "cid\n", ""
            return 0, json.dumps(["Success", json.dumps({"flock": True, "upstreams": []})]), ""
        cfg = fleet()
        with mock.patch.object(sl, "sh", fake), mock.patch.object(sl.time, "sleep", lambda s: None):
            sl.Host(cfg["deploy"]).serving("staging", sl.deploy_target(cfg, "gateway-go", "staging"))
        self.assertIn('"upstreams": ["gateway_http", "gateway_grpc"]', sent[0])

    def test_bad_upstreams_config_is_named(self):
        for mutate, key in ((lambda r: r.update(upstreams="gateway_http"), "[repos.gateway-go] upstreams"),
                            (lambda r: r.update(upstreams=[]), "[repos.gateway-go] upstreams"),
                            (lambda r: r["health"].pop("gateway_grpc"), "[repos.gateway-go] health"),
                            (lambda r: r["health"].update(gateway_ws="/h"), "[repos.gateway-go] health")):
            with self.subTest(key):
                cfg = fleet()
                mutate(cfg["repos"]["gateway-go"])
                self.assertTrue(any(key in m for m in sl.deploy_missing(cfg, "gateway-go", "main")),
                                sl.deploy_missing(cfg, "gateway-go", "main"))
        self.assertEqual(sl.deploy_missing(fleet(), "gateway-go", "main"), [])


class ReviewerApp(unittest.TestCase):
    """D64 reviewer identity contract: app.json metadata, a PEM key (keychain on darwin, app.pem
    mode 600 elsewhere), the installation looked up per org with the App JWT, an in-memory
    installation token scoped to one repo — never printed, never --admin."""

    @classmethod
    def setUpClass(cls):
        cls.keydir = tempfile.mkdtemp()
        cls.key = os.path.join(cls.keydir, "k.pem")
        subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048",
                        "-out", cls.key], check=True, capture_output=True)
        subprocess.run(["openssl", "pkey", "-in", cls.key, "-pubout", "-out", cls.key + ".pub"],
                       check=True, capture_output=True)
        cls.pem = open(cls.key).read()

    def setUp(self):
        sl._TOKENS.clear()
        self.dir = tempfile.mkdtemp()
        self.cfg = {"app_dir": self.dir}
        self.calls = []

    def app(self, meta=None, pem=True, mode=0o600):
        with open(os.path.join(self.dir, "app.json"), "w") as fh:
            json.dump(meta or {"app_id": 4242, "slug": "promote-reviewer", "owner": "org"}, fh)
        if pem:
            path = os.path.join(self.dir, "app.pem")
            with open(path, "w") as fh:
                fh.write(self.pem)
            os.chmod(path, mode)

    def http(self, inst=(200, {"id": 77}), tok=(201, {"token": "ghs_" + "T" * 36, "expires_at": "2099-01-01T00:00:00Z"})):
        def fake(method, url, bearer, body=None):
            self.calls.append((method, url, bearer, body))
            return inst if method == "GET" else tok
        return fake

    def stop(self, **kw):
        with self.assertRaises(sl.Stop) as cm:
            sl.reviewer_token(self.cfg, "org/svc", platform="linux", **kw)
        return str(cm.exception)

    def test_missing_app_json_stops_with_a_setup_hint(self):
        msg = self.stop(http=self.http())
        self.assertIn("app.json", msg)
        self.assertIn("never falls back to --admin", msg)
        self.assertEqual(self.calls, [])

    def test_missing_key_stops(self):
        self.app(pem=False)
        self.assertIn("no GitHub App private key", self.stop(http=self.http()))

    def test_group_readable_key_is_refused(self):
        self.app(mode=0o640)
        self.assertIn("must be mode 600", self.stop(http=self.http()))
        self.assertEqual(self.calls, [])

    def test_mints_a_repo_scoped_installation_token_with_a_valid_app_jwt(self):
        self.app()
        tok = sl.reviewer_token(self.cfg, "org/svc", platform="linux", http=self.http())
        self.assertEqual(tok, "ghs_" + "T" * 36)
        (m1, u1, jwt, _), (m2, u2, jwt2, body) = self.calls
        self.assertEqual((m1, u1), ("GET", "https://api.github.com/repos/org/svc/installation"))
        self.assertEqual((m2, u2), ("POST", "https://api.github.com/app/installations/77/access_tokens"))
        self.assertEqual(body, {"repositories": ["svc"], "permissions": {"pull_requests": "write"}})
        self.assertEqual(jwt, jwt2)
        import base64
        h, p, sig = jwt.split(".")
        pad = lambda x: base64.urlsafe_b64decode(x + "=" * (-len(x) % 4))
        claims = json.loads(pad(p))
        self.assertEqual(claims["iss"], "4242")
        self.assertLessEqual(claims["exp"] - claims["iat"], 600)
        with tempfile.NamedTemporaryFile() as d, tempfile.NamedTemporaryFile() as s:
            d.write(f"{h}.{p}".encode()); d.flush(); s.write(pad(sig)); s.flush()
            v = subprocess.run(["openssl", "dgst", "-sha256", "-verify", self.key + ".pub", "-signature", s.name,
                                d.name], capture_output=True, text=True)
        self.assertEqual(v.returncode, 0, v.stdout + v.stderr)
        # cached in memory: a second call makes no request
        sl.reviewer_token(self.cfg, "org/svc", platform="linux", http=self.http())
        self.assertEqual(len(self.calls), 2)

    def test_app_not_installed_on_the_org_stops(self):
        self.app()
        self.assertIn("not installed on org", self.stop(http=self.http(inst=(404, {"message": "Not Found"}))))

    def test_token_refusal_stops_without_echoing_secrets(self):
        self.app()
        msg = self.stop(http=self.http(tok=(422, {"message": "bad ghs_" + "X" * 36})))
        self.assertIn("HTTP 422", msg)
        self.assertNotIn("X" * 36, msg)
        self.assertNotIn("PRIVATE KEY", msg)
        self.assertNotIn(self.calls[0][2], msg)  # the JWT

    def test_darwin_reads_the_keychain_hex_or_plain(self):
        for form, value in (("hex", self.pem.encode().hex()), ("plain", self.pem.strip())):
            with self.subTest(form):
                sl._TOKENS.clear()
                self.calls.clear()
                self.app(pem=False)
                seen = {}
                real = sl.sh

                def fake(cmd, timeout=300, env=None):
                    if cmd[0] == "security":
                        seen["cmd"] = cmd
                        return 0, value + "\n", ""
                    return real(cmd, timeout, env)
                with mock.patch.object(sl, "sh", fake):
                    tok = sl.reviewer_token(self.cfg, "org/svc", platform="darwin", http=self.http())
                self.assertTrue(tok.startswith("ghs_"))
                self.assertEqual(seen["cmd"][1:6], ["find-generic-password", "-s", "promote-github-app", "-a", "promote"])

    def test_darwin_garbage_keychain_value_stops_without_echo(self):
        self.app(pem=False)
        with mock.patch.object(sl, "sh", lambda cmd, timeout=300, env=None: (0, "zz-not-a-key-zz\n", "")):
            with self.assertRaises(sl.Stop) as cm:
                sl.reviewer_token(self.cfg, "org/svc", platform="darwin", http=self.http())
        self.assertIn("no GitHub App private key", str(cm.exception))
        self.assertNotIn("zz-not-a-key", str(cm.exception))


class ConfigFix(Clocked):
    """11.1-cfix: the live-config gaps `ship.py init` left on kalpa-docs (per-level CD workflow,
    an empty go_module_prefix, multi-module repos)."""

    FE = {"a.txt": "x\n", ".github/workflows/ci.yml": "on: [pull_request]\njobs: {}\n",
          ".github/workflows/deploy-dev.yml": "on:\n  push:\n    branches: [develop]\njobs: {}\n",
          ".github/workflows/deploy-staging.yml": "on:\n  push:\n    branches: [staging]\njobs: {}\n",
          ".github/workflows/deploy-production.yml": "on:\n  push:\n    branches: [main]\njobs: {}\n",
          ".github/workflows/deploy-footprint.yml": "on:\n  workflow_call: {}\njobs: {}\n"}

    def init(self, *names, org="org", check=False):
        return ship.init(self.docs, "kalpa", [self.src[n] for n in names], self.gh, org=org, check=check,
                         out=self.out.append)

    def written(self):
        return sl.toml_loads(open(os.path.join(self.docs, "ship.toml")).read())

    # 1. per-level CD workflow
    def test_level_cd_workflow_overrides_the_repo_one_for_deploy_and_cd_wait(self):
        self.repo("fe", dict(self.FE))
        self.config({"fe": 'cd_workflow = ".github/workflows/deploy-dev.yml"'})
        with open(self.cfg, "a") as fh:
            fh.write('[repos.fe.levels.staging]\ncd_workflow = ".github/workflows/deploy-staging.yml"\n')
        self.feature("fe", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("fe", 1)])
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
        self.assertIn("staging fe #101 cd ok", self.steps())
        self.assertIn(("staging", ".github/workflows/deploy-staging.yml"), self.gh.cd_runs)
        self.assertNotIn(("staging", ".github/workflows/deploy-dev.yml"), self.gh.cd_runs)

    def test_level_cd_workflow_none_means_no_deploy(self):
        self.repo("fe", dict(self.FE))
        self.config({"fe": 'cd_workflow = ".github/workflows/deploy-staging.yml"'})
        with open(self.cfg, "a") as fh:
            fh.write('[repos.fe.levels.staging]\ncd_workflow = "none"\n')
        self.feature("fe", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("fe", 1)])
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
        self.assertIn("staging fe #101 deploy n/a", self.steps())
        self.assertEqual(self.gh.cd_runs, [])

    def test_init_writes_the_workflow_that_deploys_each_level(self):
        self.repo("fe", dict(self.FE))
        self.assertEqual(self.init("fe"), 0, self.out)
        rc = self.written()["repos"]["fe"]
        self.assertEqual(rc["cd_workflow"], ".github/workflows/deploy-dev.yml")
        self.assertNotIn("cd_workflow", rc["levels"]["develop"])
        self.assertEqual(rc["levels"]["staging"]["cd_workflow"], ".github/workflows/deploy-staging.yml")
        self.assertEqual(rc["levels"]["main"]["cd_workflow"], ".github/workflows/deploy-production.yml")
        self.out.clear()  # healed: only the deploy proof keys init never writes remain (11.2 item 5)
        self.assertEqual(self.init("fe", check=True), 1, self.out)
        self.assertTrue(all(ln.startswith("drift deploy proof unconfigured: fe ") for ln in self.out[:-1]), self.out)
        self.assertIn("ship.toml unchanged", self.out[-1])

    def test_init_reports_an_ambiguous_or_missing_level_workflow_and_never_guesses(self):
        files = {"a.txt": "x\n", ".github/workflows/ci.yml": "on: [pull_request]\njobs: {}\n",
                 ".github/workflows/cd.yml": "on:\n  push:\n    branches: [develop]\njobs: {}\n",
                 ".github/workflows/deploy-x.yml": "on:\n  workflow_run:\n    workflows: [ci]\n"
                                                   "    branches: [develop]\njobs: {}\n"}
        self.repo("hq", files)
        self.assertEqual(self.init("hq"), 0, self.out)
        rc = self.written()["repos"]["hq"]
        self.assertNotIn("cd_workflow", rc)
        for lv in ("develop", "staging", "main"):
            self.assertNotIn("cd_workflow", rc["levels"][lv])
        text = "\n".join(self.out)
        self.assertRegex(text, r"drift hq levels\.develop\.cd_workflow: ambiguous")
        self.assertRegex(text, r"drift hq levels\.staging\.cd_workflow: no workflow deploys staging")
        self.out.clear()
        self.assertEqual(self.init("hq", check=True), 1, self.out)  # reported until Alex sets it by hand
        with open(os.path.join(self.docs, "ship.toml"), "a") as fh:
            fh.write('[repos.hq]\ncd_workflow = ".github/workflows/cd.yml"\nhost = "hq"\nserve_port = 8082\n'
                     '[deploy.hosts.develop]\nhq = "i-0a52f9a2780aaf5fb"\n'
                     '[repos.hq.levels.staging]\ncd_workflow = "none"\n[repos.hq.levels.main]\ncd_workflow = "none"\n')
        self.out.clear()
        self.assertEqual(self.init("hq", check=True), 0, self.out)

    # 2. tier check fails closed
    def test_init_sets_go_module_prefix_from_the_org(self):
        self.repo("svc", {"go.mod": "module github.com/kalpa-health/svc\n"})
        self.assertEqual(self.init("svc", org="Kalpa-Health"), 0, self.out)
        self.assertEqual(self.written()["go_module_prefix"], "github.com/kalpa-health/")

    def test_plan_stops_on_an_empty_go_module_prefix_when_a_repo_has_go_mod(self):
        self.repo("svc", {"go.mod": "module example.com/kh/svc\n"})
        self.config({"svc": 'module = "example.com/kh/svc"'})
        with open(self.cfg) as fh:
            text = fh.read().replace('go_module_prefix = "example.com/kh/"', 'go_module_prefix = ""')
        with open(self.cfg, "w") as fh:
            fh.write(text)
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("svc", 1)])
        self.assertEqual(self.ship("plan", "--config", self.cfg, "--to", "staging", "s1"), 1)
        self.assertIn("go_module_prefix is empty", self.stop())

    # 3. multi-module repos
    INFRA = {"README": "x\n", "go/go.mod": "module example.com/kh/infra/go\n",
             "go-sdk/go.mod": "module example.com/kh/infra/go-sdk\n",
             "go/testdata/fix/go.mod": "module example.com/kh/fake\n"}

    def test_init_records_every_module_a_repo_declares_but_testdata(self):
        self.repo("infra", dict(self.INFRA))
        self.repo("svc", {"go.mod": "module example.com/kh/svc\n\nrequire example.com/kh/infra/go v0.1.0\n"})
        with open(os.path.join(self.docs, "ship.toml"), "w") as fh:
            fh.write('go_module_prefix = "example.com/kh/"\n')
        self.assertEqual(self.init("svc", "infra"), 0, self.out)
        cfg = self.written()
        self.assertEqual(cfg["repos"]["infra"]["modules"], ["example.com/kh/infra/go", "example.com/kh/infra/go-sdk"])
        self.assertNotIn("module", cfg["repos"]["infra"])
        self.assertEqual(cfg["tiers"], [["infra"], ["svc"]])

    def test_tier_check_maps_a_requirement_to_a_multi_module_repo(self):
        self.repo("infra", dict(self.INFRA))
        self.repo("svc", {"go.mod": "module example.com/kh/svc\n\nrequire example.com/kh/infra/go v0.1.0\n"})
        self.config({"infra": 'modules = ["example.com/kh/infra/go", "example.com/kh/infra/go-sdk"]',
                     "svc": 'module = "example.com/kh/svc"'}, tiers=[["svc"], ["infra"]])
        self.feature("svc", 2, [("b.txt", "", "x\n")])
        self.scope("s1", [("svc", 2)])
        self.assertEqual(self.ship("plan", "--config", self.cfg, "--to", "staging", "s1"), 1)
        self.assertIn("svc requires infra but is not in a later tier", self.stop())


class InitDeployDrift(Clocked):
    """11.2 item 5: init reports every deploying repo/level (cd_workflow not "none") whose deploy proof is unconfigured,
    and never writes deploy config itself."""

    FE, init, written = ConfigFix.FE, ConfigFix.init, ConfigFix.written

    def unconfigured(self):
        return [o for o in self.out if o.startswith("drift deploy proof unconfigured:")]

    def configure(self, **repo):
        cfg = self.written()
        cfg["repos"]["fe"].update(repo)
        cfg["deploy"] = {"hosts": {"develop": {"fe": "i-0c1d2e3f4a5b6c7d8"}, "staging": {"fe": "i-05ec70f5ace28410a"}, "main": {"fe": "i-0d9ed74d870f96048"}},
                         "roles": {"fe": {"flock": "/opt/wellmed/.host.lock", "nginx_pid": "/run/nginx.pid"}}}
        with open(os.path.join(self.docs, "ship.toml"), "w") as fh:
            fh.write(sl.toml_dumps(cfg, ship.HEADER))

    def test_unconfigured_levels_are_reported_and_nothing_deploy_is_written(self):
        self.repo("fe", dict(self.FE))
        self.assertEqual(self.init("fe"), 0, self.out)
        self.assertEqual(self.unconfigured(), [
            "drift deploy proof unconfigured: fe develop ([repos.fe] host, [repos.fe] upstream_conf or serve_port)",
            "drift deploy proof unconfigured: fe staging ([repos.fe] host, [repos.fe] upstream_conf or serve_port)",
            "drift deploy proof unconfigured: fe main ([repos.fe] host, [repos.fe] upstream_conf or serve_port)"])
        w = self.written()
        self.assertNotIn("deploy", w)
        self.assertNotIn("host", w["repos"]["fe"])
        self.out.clear()
        self.assertEqual(self.init("fe", check=True), 1, self.out)
        self.assertEqual(len(self.unconfigured()), 3, self.out)

    def test_workflow_proof_is_quiet_and_kept(self):  # 11.2-fix2 item 5
        self.repo("fe", dict(self.FE))
        self.init("fe")
        self.configure(proof="workflow")
        for check in (True, False, True):
            self.out.clear()
            self.assertEqual(self.init("fe", check=check), 0, self.out)
            self.assertEqual(self.unconfigured(), [])
        self.assertEqual(self.written()["repos"]["fe"]["proof"], "workflow")

    def test_configured_levels_are_quiet_and_a_missing_role_entry_is_named(self):
        self.repo("fe", dict(self.FE))
        self.init("fe")
        self.configure(host="fe", upstream_conf="/opt/wellmed/nginx/upstream.conf")
        self.out.clear()
        self.assertEqual(self.init("fe", check=True), 0, self.out)
        self.assertEqual(self.unconfigured(), [])
        cfg = self.written()
        del cfg["deploy"]["hosts"]["main"]
        with open(os.path.join(self.docs, "ship.toml"), "w") as fh:
            fh.write(sl.toml_dumps(cfg, ship.HEADER))
        self.out.clear()
        self.assertEqual(self.init("fe", check=True), 1, self.out)
        self.assertEqual(self.unconfigured(), ["drift deploy proof unconfigured: fe main ([deploy.hosts.main] fe)"])

    def test_a_level_with_cd_none_or_a_scripted_repo_is_not_reported(self):
        self.repo("fe", dict(self.FE))
        self.init("fe")
        cfg = self.written()
        cfg["repos"]["fe"]["levels"]["main"]["cd_workflow"] = "none"
        with open(os.path.join(self.docs, "ship.toml"), "w") as fh:
            fh.write(sl.toml_dumps(cfg, ship.HEADER))
        self.out.clear()
        self.init("fe", check=True)
        self.assertEqual([u.split(" (")[0] for u in self.unconfigured()],
                         [f"drift deploy proof unconfigured: fe {lv}" for lv in ("develop", "staging")])
        cfg["repos"]["fe"]["script"] = "./deploy.sh"
        with open(os.path.join(self.docs, "ship.toml"), "w") as fh:
            fh.write(sl.toml_dumps(cfg, ship.HEADER))
        self.out.clear()
        self.init("fe", check=True)
        self.assertEqual(self.unconfigured(), [])


class MigratesModes(Clocked):
    """11.2 item 6: `[repos.X] migrates = "sync" | "self"` (true = "sync"). "sync" (consultation,
    cashier, pharmacy, supply-chain, catalog, lab, radiology: migrated by backbone's tenant fan-out)
    proves only with record sync == converged; "self" (backbone: a gating deploy step migrates and
    fails the deploy on error) proves with the record present, its tag the served image, and sync ==
    none. Every other sync value is code `sync`: it waits to the deadline, then STOPs naming it."""

    SHA = "46124bd0aa11223344556677889900aabbccddee"
    SYNC = ("converged", "deferred", "timeout", "failed", "backbone_unreachable", "skipped_override", "none")

    def obs(self, sync, tag="sha-46124bd0"):
        return {"flock": True, "complete": rec(tag, sync), "upstreams": [
            {"name": "backbone:52051", "file_mtime": 1, "worker_start": 2,
             "images": ["kalpa/backbone:sha-46124bd0"], "healthy": True}]}

    def test_mode_names(self):
        for raw, mode in ((True, "sync"), ("sync", "sync"), ("self", "self"), (False, None), (None, None)):
            with self.subTest(raw=raw):
                self.assertEqual(sl.migrate_mode(raw), mode)
        with self.assertRaises(ValueError):
            sl.migrate_mode("yes")

    def test_rule_table(self):
        for migrates in (True, "sync", "self"):
            proves = "none" if migrates == "self" else "converged"
            for sync in self.SYNC + ("weird",):
                with self.subTest(migrates=migrates, sync=sync):
                    ok, why, code = sl.judge_proof(self.obs(sync), self.SHA, migrates)
                    if sync == proves:
                        self.assertTrue(ok, why)
                    else:
                        self.assertEqual((ok, code), (False, "sync"))
                        self.assertIn(sync, why)

    def test_self_still_needs_the_record_and_its_tag(self):
        o = dict(self.obs("none"), complete=None, complete_err="ParameterNotFound")
        self.assertEqual(sl.judge_proof(o, self.SHA, "self")[::2], (False, "record"))
        ok, why, code = sl.judge_proof(self.obs("none", tag="sha-0f60711"), self.SHA, "self")
        self.assertEqual((ok, code), (False, "sync"))
        self.assertIn("sha-0f60711", why)

    def test_bad_value_and_missing_deploy_state_are_named(self):
        cfg = fleet()
        cfg["repos"]["backbone"].update(migrates="yes", deploy_state="/wellmed/{env}/backbone/DEPLOY_STATE")
        self.assertTrue(any("[repos.backbone] migrates" in m for m in sl.deploy_missing(cfg, "backbone", "staging")))
        cfg["repos"]["backbone"].update(migrates="self")
        self.assertEqual(sl.deploy_missing(cfg, "backbone", "staging"), [])
        del cfg["repos"]["backbone"]["deploy_state"]
        self.assertTrue(any(m.startswith("[repos.backbone] deploy_state")
                            for m in sl.deploy_missing(cfg, "backbone", "staging")))

    def run_with(self, migrates, sync):
        self.repo("svc", {"a.txt": "x\n",
                          ".github/workflows/cd.yml": "on:\n  push:\n    branches: [staging, main]\njobs: {}\n"})
        self.config({"svc": f'cd_workflow = ".github/workflows/cd.yml"\nmigrates = {json.dumps(migrates)}\n'
                            'deploy_state = "/wellmed/{env}/svc/DEPLOY_STATE"'})
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("svc", 1)])
        real = self.host.serving
        self.host.serving = lambda env, rc: dict(real(env, rc), complete=rec(json.loads(real(env, rc)["complete"])["tag"],
                                                                             sync))
        return self.run_to("staging", "s1")

    def test_engine_self_proves_on_sync_none(self):
        self.assertEqual(self.run_with("self", "none"), 0, self.out)
        self.assertIn("staging svc #101 deploy ok", self.steps())

    def test_engine_self_with_a_fanout_value_waits_then_stops_naming_it(self):
        self.assertEqual(self.run_with("self", "backbone_unreachable"), 1, self.out)
        self.assertIn("backbone_unreachable", self.stop())
        self.assertIn("within", self.stop())


TRANSPORT = ['Post "https://api.github.com/graphql": net/http: TLS handshake timeout',
             "read tcp 10.0.0.2:51234->140.82.112.6:443: read: connection reset by peer",
             "dial tcp 140.82.112.6:443: connect: connection refused",
             'Get "https://api.github.com/user": unexpected EOF',
             "dial tcp 140.82.112.6:443: i/o timeout",
             "error connecting to api.github.com\ncheck your internet connection or https://githubstatus.com",
             "remote error: tls: handshake failure",
             "HTTP 502: Bad Gateway (https://api.github.com/graphql)"]


class TransportRetryAdapters(unittest.TestCase):
    """11.2-fix1 item 2: a read lost to transport is retried after 2, 5 and 15 s; nothing else is."""

    def setUp(self):
        self.slept, self.cmds = [], []
        p = mock.patch.object(sl.time, "sleep", self.slept.append)
        p.start()
        self.addCleanup(p.stop)

    def fake(self, *answers):
        """sh answers in turn, the last one repeating."""
        left = list(answers)

        def sh(cmd, timeout=300, env=None):
            self.cmds.append(cmd)
            return left.pop(0) if len(left) > 1 else left[0]
        return mock.patch.object(sl, "sh", sh)

    def test_read_fails_twice_then_succeeds_for_every_transport_message(self):
        for msg in TRANSPORT:
            with self.subTest(msg):
                self.slept.clear()
                with self.fake((1, "", msg), (1, "", msg), (0, "alex\n", "")):
                    self.assertEqual(sl.GitHub().login(), "alex")
                self.assertEqual(self.slept, [2, 5])

    def test_read_stops_after_three_retries(self):
        with self.fake((1, "", TRANSPORT[0])), self.assertRaises(Stop) as cm:
            sl.GitHub().pr_view("org/svc", 1)
        self.assertIn("TLS handshake timeout", str(cm.exception))
        self.assertEqual((self.slept, len(self.cmds)), ([2, 5, 15], 4))

    def test_other_failures_are_never_retried(self):
        for rc, err in ((1, "gh: Not Found (HTTP 404)"), (1, "HTTP 403: rate limit, connection reset by peer"),
                        (127, "[Errno 2] No such file or directory: 'gh'"), (1, "no checks reported on the 'x' branch")):
            with self.subTest(err):
                self.cmds.clear()
                with self.fake((rc, "", err)):
                    self.assertEqual(sl.GitHub().gh("api", "x")[0], rc)
                self.assertEqual((self.slept, len(self.cmds)), ([], 1))

    def test_a_hung_command_is_transport_whatever_its_arguments_say(self):
        hung = str(subprocess.TimeoutExpired(["gh", "api", "HTTP 404"], 300))
        self.assertTrue(sl.transport(127, hung))
        self.assertFalse(sl.transport(127, "[Errno 7] Argument list too long: 'connection reset by peer'"))

    TARGET = {"instance": "i-1", "serve_port": 8080}
    AWS = "\nAn error occurred (%s) when calling the %s operation%s: %s"

    def test_ssm_poll_stops_on_a_refusal_naming_the_call(self):  # 11.2-fix2 item 4
        for code in ("AccessDeniedException", "InvalidInstanceId", "ExpiredTokenException"):
            err = self.AWS % (code, "GetCommandInvocation", "", "User is not authorized; HTTP 400")
            with self.subTest(code):
                self.cmds.clear()
                with self.fake((0, "cmd-1\n", ""), (254, "", err)), self.assertRaises(Stop) as cm:
                    sl.Host({}).serving("staging", self.TARGET)
                self.assertIn("ssm get-command-invocation on i-1", str(cm.exception))
                self.assertIn(code, str(cm.exception))
                self.assertEqual(len(self.cmds), 2, "one send, one poll")

    def test_ssm_poll_rides_out_not_yet_throttling_and_transport(self):
        done = (0, json.dumps(["Success", '{"flock": true, "upstreams": []}']), "")
        op = "GetCommandInvocation"
        waits = [self.AWS % ("InvocationDoesNotExist", op, "", ""),
                 self.AWS % ("ThrottlingException", op, " (reached max retries: 2)", "Rate exceeded"),
                 self.AWS % ("TooManyRequestsException", op, "", "slow down"), TRANSPORT[0]]
        with self.fake((0, "cmd-1\n", ""), *((254, "", e) for e in waits), done):
            self.assertEqual(sl.Host({}).serving("staging", self.TARGET), {"flock": True, "upstreams": []})
        self.assertEqual(len(self.cmds), 6)

    def test_ssm_send_refused_stops_and_throttled_is_retried(self):
        denied = self.AWS % ("AccessDeniedException", "SendCommand", "", "no")
        with self.fake((254, "", denied)), self.assertRaises(Stop) as cm:
            sl.Host({}).serving("staging", self.TARGET)
        self.assertIn("ssm send-command to i-1", str(cm.exception))
        self.assertEqual((len(self.cmds), self.slept), (1, []))
        self.cmds.clear()
        done = (0, json.dumps(["Success", '{"flock": true}']), "")
        with self.fake((254, "", self.AWS % ("ThrottlingException", "SendCommand", "", "Rate exceeded")),
                       (0, "cmd-1\n", ""), done):
            self.assertEqual(sl.Host({}).serving("staging", self.TARGET), {"flock": True})
        self.assertEqual(len(self.cmds), 3)

    def test_mutations_run_once_and_report_the_lost_answer(self):
        gh = sl.GitHub()
        for name, call in (("create", lambda: gh.pr_create("o/r", "staging", "h", "t", "b")),
                           ("update", lambda: gh.update_branch("o/r", 1)),
                           ("merge", lambda: gh.merge("o/r", 1, "abc"))):
            with self.subTest(name):
                self.cmds.clear()
                with self.fake((1, "", TRANSPORT[1])), self.assertRaises(sl.Lost):
                    call()
                self.assertEqual((self.slept, len(self.cmds)), ([], 1))

    def test_approval_lost_to_transport_is_lost_and_a_refusal_is_not(self):
        view = json.dumps({"headRefOid": "abc"})
        with self.fake((0, view, ""), (1, "", TRANSPORT[1])), self.assertRaises(sl.Lost):
            sl.GitHub().approve("o/r", 1, "tok", "abc")
        with self.fake((0, view, ""), (1, "", "HTTP 422")):
            self.assertFalse(sl.GitHub().approve("o/r", 1, "tok", "abc")[0])

    def test_lost_approval_that_landed_is_not_posted_again(self):
        view, posts = json.dumps({"headRefOid": "abc"}), []
        for reviews, want in (("77\n", 1), ("", 2)):  # landed; not landed
            posts.clear()

            def sh(cmd, timeout=300, env=None):
                if "POST" in cmd:
                    posts.append(cmd)
                    return (1, "", TRANSPORT[1]) if len(posts) == 1 else (0, "", "")
                return (0, reviews, "") if any("/reviews" in c for c in cmd) else (0, view, "")
            with self.subTest(reviews), mock.patch.object(sl, "sh", sh):
                gh = sl.GitHub()
                with self.assertRaises(sl.Lost):
                    gh.approve("o/r", 1, "tok", "abc")
                self.assertEqual(gh.approve("o/r", 1, "tok", "abc"), (True, ""))
                self.assertEqual(len(posts), want)

    def test_lost_rerun_is_repeated_only_if_the_attempt_did_not_move(self):
        for landed, want in ((True, 1), (False, 2)):
            state = {"attempt": 1, "posts": 0}

            def sh(cmd, timeout=300, env=None):
                if cmd[1:3] == ["run", "view"]:
                    return 0, f"{state['attempt']}\n", ""
                state["posts"] += 1
                state["attempt"] += landed or state["posts"] > 1
                return (1, "", TRANSPORT[1]) if state["posts"] == 1 else (0, "", "")
            with self.subTest(landed=landed), mock.patch.object(sl, "sh", sh):
                gh = sl.GitHub()
                with self.assertRaises(sl.Lost):
                    gh.rerun("o/r", "7")
                gh.rerun("o/r", "7")
                self.assertEqual(state["posts"], want)
                gh.rerun("o/r", "7")  # settled: a later flake gets its own rerun
                self.assertEqual(state["posts"], want + 1)

    def test_ssm_send_is_retried(self):
        target = {"instance": "i-1", "serve_port": 80}
        done = json.dumps(["Success", json.dumps({"flock": True, "upstreams": []})])
        msg = 'Could not connect to the endpoint URL: "https://ssm.ap-southeast-3.amazonaws.com/"'
        with self.fake((255, "", msg), (255, "", msg), (0, "cid", ""), (0, done, "")):
            self.assertTrue(sl.Host({}).serving("staging", target)["flock"])
        self.assertEqual(self.slept, [2, 5, 3])


class TransportRetryEngine(Fixture):
    """A mutation whose answer was lost is never blindly repeated: the next tick observes GitHub
    (the engine's own read-back) and acts only if it did not land."""

    def setUp(self):
        super().setUp()
        self.repo("svc")
        self.config({"svc": ""})
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.scope("s1", [("svc", 1)])
        self.slept = []
        p = self.engine_sleep(self.slept.append)
        p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def engine_sleep(fn):  # Engine binds its default sleep at definition; subprocess uses time.sleep too
        init = ship.Engine.__init__
        return mock.patch.object(init, "__defaults__", init.__defaults__[:-1] + (fn,))

    def lose(self, name, times, landed):
        real, calls = getattr(self.gh, name), []

        def call(*a):
            calls.append(a)
            if len(calls) <= times:
                if landed:
                    real(*a)
                raise sl.Lost("connection reset by peer")
            return real(*a)
        setattr(self.gh, name, call)
        return calls

    def test_lost_merge_and_create_that_landed_are_not_repeated(self):
        for name in ("merge", "pr_create"):
            with self.subTest(name):
                self.tearDown()
                self.setUp()
                calls = self.lose(name, 1, landed=True)
                self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
                to_staging = [n for _, b, n in self.gh.merges if b == "staging"]
                self.assertEqual(to_staging, [101])
                self.assertEqual(len([p for p in self.gh.prs.values() if p["baseRefName"] == "staging"]), 1)
                self.assertEqual(len([c for c in calls if 101 in c or "staging" in c]), 1)
                self.assertIn("staging svc #101 merge ok", self.out)
                self.assertIn(2, self.slept)

    def test_lost_merge_that_did_not_land_is_done_again(self):
        self.lose("merge", 2, landed=False)
        self.assertEqual(self.run_to("staging", "s1"), 0, self.out)
        self.assertEqual([x for x in self.slept if x], [2, 5])
        self.assertNotIn("staging svc #101 merge fail", self.out)

    def test_merge_lost_four_times_stops(self):
        calls = self.lose("merge", 99, landed=False)
        self.assertEqual(self.run_to("staging", "s1"), 1)
        self.assertEqual(([x for x in self.slept if x], len(calls)), ([2, 5, 15], 4))
        self.assertIn("connection reset by peer", self.stop())

    def test_retry_budget_starts_over_after_progress(self):
        gh, cfg = self.gh, ship.load_config(self.cfg)
        eng = ship.Engine(cfg, {"run": "r"}, gh, self.host, out=self.out.append)

        def lose(*unit):
            raise sl.Lost("connection reset by peer", "api -X")
        for ref in ("a", "b"):
            for _ in range(3):
                self.assertEqual(eng.tick(lose, "staging", "svc"), "wait")
            eng.emit("staging", "svc", 101, "update", "ok", ref=ref)
        for _ in range(3):
            eng.tick(lose, "staging", "svc")
        with self.assertRaises(sl.Lost):
            eng.tick(lose, "staging", "svc")

    def test_another_repos_progress_leaves_the_budget_alone(self):
        eng = ship.Engine(ship.load_config(self.cfg), {"run": "r"}, self.gh, self.host, out=self.out.append)

        def lose(*unit):
            raise sl.Lost("connection reset by peer", "pr merge")
        for i in range(3):
            eng.tick(lose, "staging", "svc")
            eng.emit("staging", "gw", 7, "ci", "ok", ref=str(i))
        with self.assertRaises(sl.Lost):
            eng.tick(lose, "staging", "svc")

    def test_lost_merge_rechecks_the_lock_before_repeating(self):
        calls = self.lose("merge", 1, landed=False)
        bare = self.gh.remotes["org/svc"]

        def steal(seconds):
            if seconds:
                git(bare, "update-ref", "refs/ship/locks/staging", git(bare, "rev-parse", "develop"))
        with self.engine_sleep(steal):
            self.assertEqual(self.run_to("staging", "s1"), 1)
        self.assertIn("no longer this run's", self.stop())
        self.assertEqual(len(calls), 1)


class LinesFlushOffTty(unittest.TestCase):
    """11.2-fix1 item 3: with stdout on a pipe, a step line is readable while the run still goes on."""

    CHILD = """
import sys
from unittest import mock
sys.path.insert(0, sys.argv[1])
from _helpers import load
ship = load("ship.py")

def run(eng):
    eng.emit("staging", "svc", 101, "ci", "ok")
    sys.stdin.readline()  # the run goes on until the parent has read the line
    return 0
cfg = {"envs": {}, "deploy": {}, "repos": {}}
with mock.patch.object(ship.Engine, "run", run), mock.patch.object(ship, "load_config", return_value=cfg), \\
        mock.patch.object(ship, "scope_rows", return_value=[]):
    sys.exit(ship.main(["resume", "r1"]))
"""

    def test_first_step_line_arrives_before_the_run_exits(self):
        import select
        with tempfile.TemporaryDirectory() as t:
            os.makedirs(os.path.join(t, "runs", "r1"))
            with open(os.path.join(t, "runs", "r1", "run.json"), "w") as fh:
                json.dump({"run": "r1", "config": "x", "scopes": []}, fh)
            env = {k: v for k, v in os.environ.items() if k != "PYTHONUNBUFFERED"}
            p = subprocess.Popen([sys.executable, "-c", self.CHILD, os.path.dirname(os.path.abspath(__file__))],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=dict(env, SHIP_HOME=t))
            try:
                ready, _, _ = select.select([p.stdout], [], [], 10)
                self.assertTrue(ready, "no line while the run was still going")
                self.assertEqual(p.stdout.readline(), "staging svc #101 ci ok\n")
                self.assertIsNone(p.poll())
            finally:
                p.communicate("\n", timeout=30)
            self.assertEqual(p.returncode, 0)


class TtyAskOnARealTerminal(unittest.TestCase):
    """The prod gate reads a real terminal: a pty child runs tty_ask and the parent answers (248.4 live run)."""

    def ask_on_a_pty(self, ask):
        """Exit code of a pty child that runs ask() after the parent answered yes. Every wait is bounded,
        and the child is killed and reaped whatever fails."""
        import pty, select, signal
        pid, fd = pty.fork()
        if pid == 0:  # child: the pty is its controlling terminal
            try:
                os._exit(0 if ask("Type yes: ") == "yes\n" else 3)
            except BaseException:
                os._exit(4)
        status, deadline = None, time.monotonic() + 20

        def read():
            """What the child wrote; "" once it closed its end (EOF on macOS, EIO on Linux)."""
            try:
                return os.read(fd, 1024)
            except OSError:
                return b""
        try:
            buf = b""
            while b"Type yes:" not in buf:
                self.assertTrue(select.select([fd], [], [], max(0, deadline - time.monotonic()))[0],
                                "no prompt on the pty")
                got = read()
                self.assertTrue(got, f"the child ended before it asked: {buf!r}")
                buf += got
            os.write(fd, b"yes\n")
            # Read what is left before waiting: on macOS the child cannot exit until its pty output is read.
            while status is None and time.monotonic() < deadline:
                if select.select([fd], [], [], 0.05)[0] and not read():
                    time.sleep(0.05)
                done, st = os.waitpid(pid, os.WNOHANG)
                status = st if done else None
            self.assertIsNotNone(status, "the child did not exit after the answer")
            return os.waitstatus_to_exitcode(status)
        finally:
            os.close(fd)
            if status is None:
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)
                os.waitpid(pid, 0)

    def test_reads_the_answer_from_a_real_tty(self):
        self.assertEqual(self.ask_on_a_pty(ship.tty_ask), 0)

    def test_a_child_that_dies_before_asking_fails_instead_of_hanging(self):  # 11.2-r5-11
        with self.assertRaises(AssertionError) as cm:
            self.ask_on_a_pty(lambda prompt: os._exit(5))
        self.assertIn("ended before it asked", str(cm.exception))


class StayAwake(unittest.TestCase):
    """A run on a Mac holds caffeinate tied to its own pid; elsewhere nothing is spawned."""

    def test_mac_spawns_caffeinate_bound_to_this_process(self):
        with mock.patch.object(ship.sys, "platform", "darwin"), \
                mock.patch.object(ship.shutil, "which", return_value="/usr/bin/caffeinate"), \
                mock.patch.object(ship.subprocess, "Popen") as po:
            ship.stay_awake(self.fail)
        self.assertEqual(po.call_args[0][0], ["caffeinate", "-is", "-w", str(os.getpid())])

    def test_a_mac_that_cannot_hold_off_sleep_says_so_and_goes_on(self):  # 11.2-r7-03
        for which, err in ((None, None), ("/usr/bin/caffeinate", OSError("no processes left"))):
            out = []
            with self.subTest(which), mock.patch.object(ship.sys, "platform", "darwin"), \
                    mock.patch.object(ship.shutil, "which", return_value=which), \
                    mock.patch.object(ship.subprocess, "Popen", side_effect=err):
                ship.stay_awake(out.append)
            self.assertEqual(len(out), 1)
            self.assertIn("may idle-sleep", out[0])
            self.assertIn("not on PATH" if err is None else "no processes left", out[0])

    def test_linux_spawns_nothing(self):
        with mock.patch.object(ship.sys, "platform", "linux"), mock.patch.object(ship.subprocess, "Popen") as po:
            ship.stay_awake(self.fail)
        po.assert_not_called()


if __name__ == "__main__":
    unittest.main()
