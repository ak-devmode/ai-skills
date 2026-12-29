"""Tests for scripts/driver-merge.py (scope 10 §4.3, plan 10.3 tasks 3.1 + 3.2).

Approach: table-driven over a stubbed `gh` — the module is loaded by path and its one gh
entry point replaced with a fake that serves a scenario's PR JSON and records every call, so
nothing touches the network. Everything else is real: a temp git repo (origin URL set, never
contacted), a temp scope with a review log, door.py on the real diff, and packet.py writing the
refusal packet / merged event into the temp repo's outbox. verdict-gate.py's subprocess is
stubbed to a (exit, JSON) answer — `pass` unless a case says otherwise (its own suite covers
it) — so run_gate's own reading of that answer is what the table exercises.
"""
import contextlib
import io
import json
import re
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from _helpers import dispatch_env, load

dm = load("driver-merge.py")
dm.UNKNOWN_SLEEP = 0
dm.rules_lib.RETRY_DELAYS = (0, 0, 0)  # transport retries, without the wait
LOST = "Post https://api.github.com/graphql: read tcp: connection reset by peer"


def review(rid, login, sha, state="APPROVED"):
    return {"id": rid, "state": state, "commit_id": sha, "user": {"login": login, "type": "Bot"}}


def jq(expr, doc):
    """The real jq, as `gh --jq` runs it: the filter itself is what these tests are about. No jq
    installed skips the test, named, rather than failing on FileNotFoundError (CLAUDE.md §6)."""
    if not shutil.which("jq"):
        raise unittest.SkipTest("jq not installed: the gh --jq approval filter needs the real jq")
    return subprocess.run(["jq", "-r", expr], input=json.dumps(doc), capture_output=True, text=True, check=True).stdout


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, check=True).stdout.strip()


def readj(path):
    with open(path) as f:
        return json.load(f)


def commit(repo, path, text, msg):
    full = os.path.join(repo, path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w") as f:
        f.write(text)
    git(repo, "add", path)
    git(repo, "commit", "-q", "-m", msg)
    return git(repo, "rev-parse", "HEAD")


GREEN = [{"__typename": "CheckRun", "name": "ci", "status": "COMPLETED", "conclusion": "SUCCESS"}]
APP = 15368


def run(name, app, conclusion="success"):
    return {"name": name, "status": "completed", "conclusion": conclusion, "app": {"id": app, "slug": "a"}}


BOUND_CI = {"contexts": ["ci"], "checks": [{"context": "ci", "app_id": APP}]}
BOUND_E2E = {"contexts": ["ci", "e2e"], "checks": [{"context": "ci", "app_id": None}, {"context": "e2e", "app_id": APP}]}
RULE_CI_BOUND = {"type": "required_status_checks", "parameters": {
    "required_status_checks": [{"context": "ci", "integration_id": APP}], "strict_required_status_checks_policy": False}}
RULE_LINT = {"type": "required_status_checks", "parameters": {
    "required_status_checks": [{"context": "lint"}], "strict_required_status_checks_policy": False}}
RULE_REVIEW = {"type": "pull_request", "ruleset_source_type": "Repository", "ruleset_id": 1, "parameters": {
    "required_approving_review_count": 1, "required_review_thread_resolution": False}}
# the classic protection document as GitHub serves it for wellmed-backbone `develop` (2026-10-28);
# its required_status_checks comes from the case (strict false unless the case says otherwise)
LIVE_CLASSIC = {"url": "u", "required_pull_request_reviews": {
                    "url": "u", "dismiss_stale_reviews": False, "require_code_owner_reviews": False,
                    "require_last_push_approval": False, "required_approving_review_count": 0},
                "required_signatures": {"url": "u", "enabled": False}, "enforce_admins": {"enabled": False},
                "required_linear_history": {"enabled": False}, "allow_force_pushes": {"enabled": False},
                "allow_deletions": {"enabled": False}, "block_creations": {"enabled": False},
                "required_conversation_resolution": {"enabled": False}, "lock_branch": {"enabled": False},
                "allow_fork_syncing": {"enabled": False}}
NOT_PROTECTED = (1, "Branch not protected (HTTP 404)")
PENDING = [{"__typename": "CheckRun", "name": "ci", "status": "IN_PROGRESS"}]
FAILED = [{"__typename": "CheckRun", "name": "ci", "status": "COMPLETED", "conclusion": "FAILURE"}]
# placeholders; a case with "behind" builds them as real commits (11.1-gfix item 1: the tree is checked)
SHAS = {"new": "d" * 40,  # the head update-branch makes
        "pushed": "e" * 40,  # a head someone pushes after update-branch (11.1-efix item 1)
        "tip": "9" * 40}  # develop's tip as the branches API serves it
SKIPPED = [{"__typename": "CheckRun", "name": "ci", "status": "COMPLETED", "conclusion": "SKIPPED"},
           {"__typename": "StatusContext", "context": "x", "state": "NEUTRAL"}]

# name, overrides — defaults: code repo, develop base, green, CLEAN, codex SHIP, driver, app change
CASES = [
    ("eligible clean merge", {}, 0, {"merged": True, "admin": False}),
    # review adhoc-r3-01: the gate reads the checkout, so the checkout must be the PR head
    ("checkout ahead of the PR head", {"lane_ahead": True}, 1, {"merged": False, "says": "not the PR head"}),
    ("vacuous green: no checks", {"checks": []}, 1, {"merged": False, "says": "vacuous green — no checks"}),
    ("skipped/neutral only", {"checks": SKIPPED}, 1, {"merged": False, "says": "all skipped/neutral"}),
    ("pending check", {"checks": [{"__typename": "CheckRun", "name": "ci", "status": "IN_PROGRESS"}]}, 1,
     {"merged": False, "says": "ci: IN_PROGRESS"}),
    ("failed status context", {"checks": GREEN + [{"__typename": "StatusContext", "context": "d", "state": "FAILURE"}]},
     1, {"merged": False, "says": "d: FAILURE"}),
    ("unknown check type", {"checks": [{"__typename": "Mystery", "name": "m"}]}, 1, {"merged": False}),
    ("prod base on code repo", {"base": "main"}, 1, {"merged": False, "says": "is prod"}),
    ("odd base on code repo", {"base": "release"}, 1, {"merged": False, "says": "not this repo's merge target"}),
    ("docs repo merges to main", {"name": "kalpa-docs", "base": "main"}, 0, {"merged": True}),
    ("docs repo refuses develop", {"name": "kalpa-docs", "base": "develop"}, 1, {"merged": False}),
    ("floor hit -> one-way packet", {"floor": True}, 1, {"merged": False, "packet": "one-way", "says": "proto"}),
    # CI definitions never auto-merge, but a CI edit is reversible: a two-way "CI change" packet,
    # not the one-way floor (10.3-r2-04; the floor rows moved here from test_door)
    *[(f"PR edits CI {p} -> two-way", {"path": p}, 1, {"merged": False, "packet": "two-way", "says": pat})
      for p, pat in [(".github/workflows/ci.yml", ".github/workflows/"),
                     (".github/actions/setup/action.yml", ".github/actions/"),
                     (".github/CODEOWNERS", "CODEOWNERS"), (".circleci/config.yml", ".circleci/"),
                     (".gitlab-ci.yml", ".gitlab-ci.yml"), ("Jenkinsfile", "Jenkinsfile"),
                     ("buildspec-dev.yml", "buildspec*.yml")]],
    # --quick-fix: no scope, so no finish table for the gate to read; the review half still holds
    ("quick fix merges on review alone", {"quick": True, "gate": (1, {"verdict": "blocked"})}, 0,
     {"merged": True, "says": "verify gate n/a"}),
    ("quick fix still needs SHIP", {"quick": True, "verdict": "DO NOT SHIP"}, 1, {"merged": False}),
    ("quick fix refused where a finish table exists", {"quick": True, "finish_table": True}, 1,
     {"merged": False, "says": "--quick-fix refused"}),
    ("degraded review merges, flagged", {"reviewer": "claude-lean subscription"}, 0,
     {"merged": True, "event": "degraded review: claude-lean"}),
    ("no reviewer is no review", {"reviewer": "none codex down"}, 1, {"merged": False}),
    ("DO NOT SHIP not accepted", {"verdict": "DO NOT SHIP"}, 1, {"merged": False, "packet": "two-way"}),
    ("non-SHIP accepted merges", {"verdict": "SHIP AFTER BLOCKING", "accepted": True}, 0, {"merged": True}),
    ("gate blocked", {"gate": (1, {"verdict": "blocked"})}, 1, {"merged": False, "says": "blocked (exit 1)"}),
    # advisory exits 0 on every block: "reported" is not "passed" (10.3-r1-01)
    ("gate advisory refused", {"gate": (0, {"verdict": "advisory", "marker": "⚠ verify advisory: 1 blocked"})}, 1,
     {"merged": False, "says": "advisory (exit 0)"}),
    ("gate predates refused", {"gate": (0, {"verdict": "predates-gate"})}, 1, {"merged": False}),
    ("gate unknown verdict refused", {"gate": (0, {"verdict": "mystery"})}, 1, {"merged": False}),
    ("gate output unreadable", {"gate": (0, "not json")}, 1, {"merged": False, "says": "unreadable"}),
    ("gate pass marker flagged", {"gate": (0, {"verdict": "pass", "marker": "⚠ judge: claude"})}, 0,
     {"merged": True, "event": "⚠ judge: claude"}),
    ("code commit after review", {"after_review": "app/late.go"}, 1, {"merged": False, "says": "past review"}),
    ("plans-only commit after review", {"after_review": "plans/progress.md"}, 0, {"merged": True}),
    # every PR commit must sit in some review range of this repo in THIS unit (10.3-r1-04)
    ("code commit before review base", {"pre_base": "app/early.go"}, 1, {"merged": False, "says": "unreviewed commits: 1"}),
    ("stacked branch: other unit's commit", {"pre_base": "app/other.go", "stacked": True}, 1,
     {"merged": False, "says": "unreviewed commits: 1"}),
    ("plans-only commit before review base", {"pre_base": "plans/notes.md"}, 0, {"merged": True}),
    ("two reviews cover the range", {"split_review": True}, 0, {"merged": True}),
    # --admin only when GitHub says a review approval is what is missing (Alex 83, 10.3-r3-01)
    ("admin: only review missing, checks green", {"state": "BLOCKED"}, 0, {"merged": True, "admin": True}),
    ("BLOCKED but approved: something else blocks", {"state": "BLOCKED", "review": "APPROVED"}, 1,
     {"merged": False, "packet": "two-way", "says": "reviewDecision APPROVED"}),
    ("BLOCKED, no review required", {"state": "BLOCKED", "review": None}, 1,
     {"merged": False, "says": "reviewDecision none"}),
    # every entry of a required name must be satisfied: GitHub requires a same-named status AND run
    ("BLOCKED: green run + failing status, same context", {"state": "BLOCKED", "checks": GREEN + [
        {"__typename": "StatusContext", "context": "ci", "state": "FAILURE"}]}, 1,
     {"merged": False, "says": "not satisfied on the head: ci"}),
    ("BLOCKED: two same-app runs, one failing", {"state": "BLOCKED", "protection": (0, BOUND_CI),
                                                 "check_runs": (0, [run("ci", APP), run("ci", APP, "failure")])}, 1,
     {"merged": False, "says": f"not satisfied on the head: ci (app {APP})"}),
    ("BLOCKED: bound run pending beside a green one", {"state": "BLOCKED", "protection": (0, BOUND_CI),
                                                       "check_runs": (0, [run("ci", APP), dict(run("ci", APP), status="in_progress", conclusion=None)])}, 1,
     {"merged": False, "says": f"ci (app {APP})"}),
    # --admin bypasses required checks too: each one must be SUCCESS on the head (10.3-r1-03)
    ("BLOCKED: required check never reported", {"state": "BLOCKED", "protection": (0, {"contexts": ["ci", "e2e"]})},
     1, {"merged": False, "says": "e2e"}),
    ("BLOCKED: protection unreadable", {"state": "BLOCKED", "protection": (1, "HTTP 403: Forbidden")}, 1,
     {"merged": False, "says": "branch protection unreadable"}),
    ("BLOCKED: ruleset check missing", {"state": "BLOCKED", "protection": (1, "Branch not protected (HTTP 404)"),
                                        "rulesets": (0, [RULE_REVIEW, RULE_LINT])}, 1, {"merged": False, "says": "lint"}),
    ("BLOCKED: rulesets unreadable", {"state": "BLOCKED", "rulesets": (1, "HTTP 500")}, 1,
     {"merged": False, "says": "rulesets unreadable"}),
    # a required check on a later rulesets page is still required; an unreadable page refuses (10.3-r2-06)
    ("BLOCKED: ruleset check on page 2", {"state": "BLOCKED", "protection": (1, "Branch not protected (HTTP 404)"),
                                          "rulesets": (0, [[RULE_REVIEW], [RULE_LINT]]), "paged": True}, 1,
     {"merged": False, "says": "lint"}),
    ("BLOCKED: rulesets page unreadable", {"state": "BLOCKED", "rulesets": (0, [[], {"message": "x"}]), "paged": True},
     1, {"merged": False, "says": "read incomplete"}),
    # GitHub counts a required check skipped by `if:` (SKIPPED/NEUTRAL) as passing; absent still refuses (10.3-r2-05)
    ("BLOCKED: required check skipped, admin", {"state": "BLOCKED", "protection": (0, {"contexts": ["ci", "e2e"]}),
                                                "checks": GREEN + [{"__typename": "CheckRun", "name": "e2e",
                                                                    "status": "COMPLETED", "conclusion": "SKIPPED"}]},
     0, {"merged": True, "admin": True}),
    # a required check bound to an app (classic app_id, ruleset integration_id) is satisfied only by a
    # check run from THAT app — a same-named commit status anyone can post is not it (10.3-r2-03)
    ("BLOCKED: bound check from its app, admin", {"state": "BLOCKED", "protection": (0, BOUND_CI),
                                                  "check_runs": (0, [run("ci", APP)])},
     0, {"merged": True, "admin": True}),
    ("BLOCKED: bound check posted as a status", {"state": "BLOCKED", "protection": (0, BOUND_E2E),
                                                 "checks": GREEN + [{"__typename": "StatusContext", "context": "e2e",
                                                                     "state": "SUCCESS"}],
                                                 "check_runs": (0, [run("ci", APP)])},
     1, {"merged": False, "says": f"e2e (app {APP})"}),
    ("BLOCKED: bound check from another app", {"state": "BLOCKED", "protection": (0, BOUND_CI),
                                               "check_runs": (0, [run("ci", 999)])},
     1, {"merged": False, "says": f"ci (app {APP})"}),
    ("BLOCKED: ruleset integration_id bound", {"state": "BLOCKED", "protection": (1, "Branch not protected (HTTP 404)"),
                                               "rulesets": (0, [RULE_REVIEW, RULE_CI_BOUND]), "check_runs": (0, [run("ci", 999)])},
     1, {"merged": False, "says": f"ci (app {APP})"}),
    ("BLOCKED: check runs unreadable, bound", {"state": "BLOCKED", "protection": (0, BOUND_CI),
                                               "check_runs": (1, "HTTP 502")},
     1, {"merged": False, "says": "binding cannot be verified"}),
    ("BLOCKED: app_id -1 is any source, admin", {"state": "BLOCKED",
                                                 "protection": (0, {"checks": [{"context": "ci", "app_id": -1}]})},
     0, {"merged": True, "admin": True}),
    # --admin is an ALLOWLIST (Alex 97): only the modelled shape — non-strict required checks +
    # required reviews, every other setting off — earns it. Anything else, a new key GitHub adds
    # included, refuses (the r4-01 denylist leaked a field per round; r6-01 was `strict`)
    ("BLOCKED: live develop shape, strict off, admin", {"state": "BLOCKED", "protection": (0, BOUND_CI),
                                                        "check_runs": (0, [run("ci", APP)])},
     0, {"merged": True, "admin": True}),
    ("BLOCKED: live develop as served (strict on)", {"state": "BLOCKED",
                                                     "protection": (0, dict(BOUND_CI, strict=True)),
                                                     "check_runs": (0, [run("ci", APP)])},
     1, {"merged": False, "says": "required_status_checks.strict True"}),
    *[(f"BLOCKED: classic {k} on", {"state": "BLOCKED", "classic": {k: {"enabled": True}}}, 1,
       {"merged": False, "says": f"not the modelled shape: {k} on"})
      for k in ("required_signatures", "required_conversation_resolution", "lock_branch", "required_linear_history",
                "enforce_admins", "allow_force_pushes", "allow_deletions", "block_creations", "allow_fork_syncing")],
    ("BLOCKED: classic restrictions set", {"state": "BLOCKED", "classic": {"restrictions": {"users": [], "teams": []}}},
     1, {"merged": False, "says": "restrictions on"}),
    ("BLOCKED: classic required_deployments", {"state": "BLOCKED", "classic": {"required_deployments":
                                                                              {"required_deployment_environments": ["staging"]}}},
     1, {"merged": False, "says": "required_deployments on"}),
    ("BLOCKED: classic unknown new key", {"state": "BLOCKED", "classic": {"required_merge_queue": {"enabled": False}}},
     1, {"merged": False, "says": "required_merge_queue not modelled"}),
    ("BLOCKED: classic flag mistyped", {"state": "BLOCKED", "classic": {"lock_branch": {"enabled": "no"}}},
     1, {"merged": False, "says": "lock_branch on"}),
    ("BLOCKED: unknown key in required_status_checks", {"state": "BLOCKED",
                                                       "protection": (0, {"contexts": ["ci"], "enforcement_level": "x"})},
     1, {"merged": False, "says": "required_status_checks not the modelled shape"}),
    ("BLOCKED: strict missing", {"state": "BLOCKED", "protection": (0, {"contexts": ["ci"], "strict": None})},
     1, {"merged": False, "says": "strict None"}),
    ("BLOCKED: unknown key in reviews", {"state": "BLOCKED", "classic": {"required_pull_request_reviews": {
        "required_approving_review_count": 1, "require_signed_reviews": True}}},
     1, {"merged": False, "says": "required_pull_request_reviews.require_signed_reviews not modelled"}),
    ("BLOCKED: no review requirement read", {"state": "BLOCKED", "protection": NOT_PROTECTED,
                                             "rulesets": (0, [RULE_LINT])},
     1, {"merged": False, "says": "no review requirement read"}),
    ("BLOCKED: nothing required", {"state": "BLOCKED", "protection": NOT_PROTECTED},
     1, {"merged": False, "says": "no review requirement read"}),
    ("BLOCKED: reviews but no required check", {"state": "BLOCKED", "protection": NOT_PROTECTED,
                                                "rulesets": (0, [RULE_REVIEW])},
     1, {"merged": False, "says": "no required check read"}),
    *[(f"BLOCKED: ruleset {t}", {"state": "BLOCKED", "protection": NOT_PROTECTED,
                                 "rulesets": (0, [RULE_REVIEW, RULE_LINT, {"type": t, "parameters": {}}])}, 1,
       {"merged": False, "says": f"ruleset {t}"})
      for t in ("required_signatures", "code_scanning", "workflows", "merge_queue", "required_deployments", "deletion")],
    ("BLOCKED: ruleset rule without parameters", {"state": "BLOCKED", "rulesets": (0, [{"type": "creation"}])},
     1, {"merged": False, "says": "ruleset creation not the modelled shape"}),
    ("BLOCKED: ruleset rule unknown key", {"state": "BLOCKED", "rulesets": (0, [dict(RULE_REVIEW, bypass="x")])},
     1, {"merged": False, "says": "ruleset pull_request not the modelled shape"}),
    ("BLOCKED: ruleset strict checks", {"state": "BLOCKED", "rulesets": (0, [
        {"type": "required_status_checks", "parameters": dict(RULE_LINT["parameters"], strict_required_status_checks_policy=True)}])},
     1, {"merged": False, "says": "strict_required_status_checks_policy not false"}),
    ("BLOCKED: ruleset checks param unknown", {"state": "BLOCKED", "rulesets": (0, [
        {"type": "required_status_checks", "parameters": dict(RULE_LINT["parameters"], merge_queue=True)}])},
     1, {"merged": False, "says": "merge_queue not modelled"}),
    ("BLOCKED: ruleset thread resolution", {"state": "BLOCKED", "protection": NOT_PROTECTED, "rulesets": (0, [
        {"type": "pull_request", "parameters": {"required_approving_review_count": 1,
                                                "required_review_thread_resolution": True}}])},
     1, {"merged": False, "says": "ruleset required_review_thread_resolution not false"}),
    ("BLOCKED: ruleset review param unknown", {"state": "BLOCKED", "rulesets": (0, [
        {"type": "pull_request", "parameters": dict(RULE_REVIEW["parameters"], require_signed=True)}])},
     1, {"merged": False, "says": "ruleset pull_request: require_signed not modelled"}),
    ("BLOCKED: ruleset review + checks only, admin", {"state": "BLOCKED", "protection": NOT_PROTECTED, "rulesets": (0, [
        RULE_REVIEW, {"type": "required_status_checks", "parameters": dict(RULE_LINT["parameters"],
                                                                          required_status_checks=[{"context": "ci"}])}])},
     0, {"merged": True, "admin": True}),
    ("dirty refused", {"state": "DIRTY"}, 1, {"merged": False}),
    ("unknown state after retries", {"state": "UNKNOWN"}, 1, {"merged": False}),
    ("draft refused", {"draft": True}, 1, {"merged": False}),
    ("non-driver refused before gh", {"driver": False}, 1, {"merged": False, "no_gh": True, "packet": None}),
    # inside herdr only a pane registered as the driver on this host merges; every other pane is a
    # lane, refused before any gh call; an unreadable log refuses (Alex 86, 10.3-r4-03)
    ("registered driver pane merges", {"herdr": "driver"}, 0, {"merged": True}),
    *[(f"herdr pane {m} refused", {"herdr": m}, 1,
       {"merged": False, "no_gh": True, "packet": None, "says": "no driver registration on this host"})
      for m in ("lane", "unregistered", "reused", "none", "alias", "blank-host", "other-host")],
    # the registration is bound to the session that made it: a reused pane id is not the driver (Alex 97)
    *[(f"herdr pane {m} refused", {"herdr": m}, 1,
       {"merged": False, "no_gh": True, "packet": None, "says": "a reused pane is not the driver"})
      for m in ("new-session", "no-session")],
    ("dispatch log unreadable refused", {"herdr": "unreadable"}, 1,
     {"merged": False, "no_gh": True, "packet": None, "says": "fail closed"}),
    ("herdr pane without --driver refused", {"herdr": "none", "driver": False}, 1,
     {"merged": False, "no_gh": True, "packet": None, "says": "no --driver"}),
    ("gh error -> no merge", {"gh_view_rc": 1}, 1, {"merged": False, "says": "could not evaluate"}),
    ("merge call fails", {"merge_rc": 1, "readback": "OPEN"}, 1, {"merged": False, "packet": "two-way",
                                                                  "says": "gh pr merge failed"}),
    # gh can exit non-zero after GitHub merged: the read-back decides (10.3-r1-06)
    ("merge rc!=0 but landed", {"merge_rc": 1}, 0, {"merged": True, "event": "gh pr merge failed"}),
    ("merge not read back", {"readback": "OPEN"}, 1, {"merged": False, "says": "reads back OPEN"}),
    # only a read-back AT the checked head is this run's merge: a failed gh may mean the head moved
    # and someone merged it there — no `merged` event for commits no condition checked (10.3-r2-02)
    ("merge rc!=0, landed at another head", {"merge_rc": 1, "readback_head": "e" * 40}, 1,
     {"merged": False, "packet": "two-way", "says": "MERGED-ELSEWHERE"}),
    ("merge rc=0, read back at another head", {"readback_head": "e" * 40}, 1,
     {"merged": False, "packet": "two-way", "says": "not the checked head"}),
    ("read-back head unreadable", {"merge_rc": 1, "readback_head": None}, 1,
     {"merged": False, "packet": "two-way", "says": "an unreadable head"}),
    # Alex 74 A (11.1-cfix item 4): no --admin where the promote App is installed for the owner —
    # the App approves the judged head, the branch is updated when the base moved, the required
    # checks are re-waited on the new head, and the merge runs without --admin
    ("app: review missing -> App approves, no --admin", {"state": "BLOCKED", "app": "installed"}, 0,
     {"merged": True, "admin": False, "approved": True, "event": "promote App approval"}),
    ("app: strict develop is not refused, no --admin", {"state": "BLOCKED", "app": "installed",
                                                     "protection": (0, dict(BOUND_CI, strict=True)),
                                                     "check_runs": (0, [run("ci", APP)])},
     0, {"merged": True, "admin": False, "approved": True}),
    ("app: base moved -> update, re-wait, merge the new head", {"state": "BLOCKED", "app": "installed", "behind": 2,
                                                             "wait": [[], PENDING, GREEN]},
     0, {"merged": True, "admin": False, "approved": True, "updated": True, "event": "branch updated"}),
    ("app: check fails on the updated head", {"state": "BLOCKED", "app": "installed", "behind": 1, "merge_only": True,
                                            "wait": [FAILED]},
     1, {"merged": False, "approved": True, "updated": True, "says": "not satisfied on the updated head"}),
    ("app: head moved before approval", {"state": "BLOCKED", "app": "installed", "merge_only": True,
                                       "head_moves": True},
     1, {"merged": False, "says": "nothing approved"}),
    # 11.1-efix item 1: only update-branch's own result is taken — a merge commit (judged, base tip)
    # carrying nothing but base-side files; any other head refuses at once, whatever CI says
    *[(f"app: {why} after update -> refuse", {"state": "BLOCKED", "app": "installed", "behind": 1,
                                              "merge_only": True, "pushed": pushed},
       1, {"merged": False, "approved": True, "updated": True, "says": "after the gate judged",
           "why": f"re-run driver-merge ({says}"})
      for why, pushed, says in [("commit pushed atop", "atop", "not a merge"), ("unrelated head", "replace", "not a merge"),
                                ("merge carrying PR-side content", "smuggle", "its content is not the merge"),
                                ("second parent off the base", "offbase", "its second parent"),
                                # 11.1-gfix item 1 — verify run 3's probe: parents [judged, base] plus an extra
                                # CI-definition edit inside a file the base also changed (same filenames)
                                ("merge with an extra edit in a base-changed file", "content", "its content is not the merge"),
                                ("conflicting merge resolved by hand", "conflict", "merging the judged head with"),
                                ("head not fetchable", "unfetchable", "its commits could not be fetched")]],
    # 11.1-gfix item 2: --driver without --method is refused — no silent squash
    ("driver without --method -> usage refusal", {"method": None}, 2,
     {"merged": False, "no_gh": True, "packet": None, "says": "needs an explicit --method"}),
    ("explicit --method squash still honoured", {"method": "squash"}, 0, {"merged": True, "squash": True}),
    ("app: config missing on an org -> refuse, never --admin", {"state": "BLOCKED", "owner_type": "Organization"},
     1, {"merged": False, "says": "never falls back to --admin"}),
    ("app: config missing, owner unreadable -> refuse", {"state": "BLOCKED", "owner_type": None},
     1, {"merged": False, "says": "never falls back to --admin"}),
    ("app: lookup fails -> refuse", {"state": "BLOCKED", "app": "error"}, 1, {"merged": False, "says": "HTTP 500"}),
    # not installed for the owner (ak-devmode personal repos): today's --admin allowlist
    ("app: not installed for the owner -> today's --admin", {"state": "BLOCKED", "app": "not-installed"}, 0,
     {"merged": True, "admin": True}),
    ("app: config missing, personal owner -> today's --admin", {"state": "BLOCKED", "owner_type": "User"}, 0,
     {"merged": True, "admin": True}),
]


# Who acts on a refusal (Alex 69): name, scenario, route on the `next:` line.
RED = [dict(GREEN[0], conclusion="FAILURE")]
RUNNING = [dict(GREEN[0], status="IN_PROGRESS", conclusion=None)]
APP_THREADS = {"state": "BLOCKED", "app": "installed"}
THREAD_BASES = [
    ("classic", {"classic": {"required_conversation_resolution": {"enabled": True}}}),
    ("ruleset", {"rulesets": (0, [{"type": "pull_request", "parameters": dict(
        RULE_REVIEW["parameters"], required_review_thread_resolution=True)}])}),
    ("ruleset not modelled", {"rulesets": (0, [{"type": "pull_request", "parameters": dict(
        RULE_REVIEW["parameters"], required_review_thread_resolution=True, new_key=1)}])})]
ROUTES = [
    ("red check", {"checks": RED, "state": "UNSTABLE"}, "ship"),
    ("red and pending", {"checks": RED + [dict(RUNNING[0], name="e2e")]}, "ship"),
    ("cancelled check", {"checks": [dict(GREEN[0], conclusion="CANCELLED")]}, "ship"),
    ("behind", {"state": "BEHIND"}, "ship"),
    ("conflicts", {"state": "DIRTY"}, "ship"),
    ("changes requested", {"state": "BLOCKED", "review": "CHANGES_REQUESTED"}, "ship"),
    ("unresolved review thread", {"state": "BLOCKED", "review": "APPROVED", "threads": [True, False]}, "ship"),
    ("blocked, threads resolved", {"state": "BLOCKED", "review": "APPROVED", "threads": [True]}, "alex"),
    ("blocked, threads unreadable", {"state": "BLOCKED", "review": "APPROVED"}, "alex"),
    ("unresolved review thread, first read lost", {"state": "BLOCKED", "review": "APPROVED", "threads": [False],
                                                   "flaky": {"read": True}}, "ship"),  # 11.2-r5-10
    # 11.2-r5-09: a missing approval does not hide an open thread the base wants resolved
    *[(f"approval missing, thread open, {why}", dict(APP_THREADS, threads=[True, False], **base), "ship")
      for why, base in THREAD_BASES],
    *[(f"approval missing, threads unreadable, {why}", dict(APP_THREADS, **base), "alex") for why, base in THREAD_BASES],
    ("pending", {"checks": RUNNING}, "wait"),
    ("mergeability unknown", {"state": "UNKNOWN"}, "wait"),
    ("fixes past the review", {"after_review": "app/fix.go"}, "review"),
    ("fixes past the review, red again", {"after_review": "app/fix.go", "checks": RED}, "ship"),
    ("fixes past the review, still running", {"after_review": "app/fix.go", "checks": RUNNING}, "wait"),
    ("no checks at all", {"checks": []}, "alex"),
    ("needs a manual approval", {"checks": [dict(GREEN[0], conclusion="ACTION_REQUIRED")]}, "alex"),
    ("draft", {"draft": True}, "alex"),
    ("review not SHIP", {"verdict": "DO NOT SHIP"}, "alex"),
    ("verdict gate says no", {"gate": (0, {"verdict": "advisory"})}, "alex"),
    ("floor path beats a red check", {"floor": True, "checks": RED}, "alex"),
    ("CI change beats a red check", {"path": ".github/workflows/ci.yml", "checks": RED}, "alex"),
    ("prod base beats a red check", {"base": "main", "checks": RED}, "alex"),
    ("gh unreadable", {"gh_view_rc": 1}, "alex"),
]


class MergeLogTest(unittest.TestCase):  # 10.5-r1-12
    def test_log_reads_back_and_a_failed_write_says_how_to_recover(self):
        with tempfile.TemporaryDirectory() as t:
            rec = {"slug": "o/r", "pr": 7, "sha": "f" * 40, "base": "develop", "flags": []}
            dm.log_merge(t, "9.1", rec)
            with open(os.path.join(t, "artifacts", "merges-9.1.jsonl")) as fh:
                self.assertEqual(json.loads(fh.read())["pr"], 7)
            blocked = os.path.join(t, "blocked")
            open(blocked, "w").close()  # a file where the artifacts folder must go
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                dm.log_merge(blocked, "9.1", rec)
            self.assertIn("MERGE-UNLOGGED o/r#7", err.getvalue())
            self.assertIn("never re-merge", err.getvalue())

    def test_another_repos_merge_never_lands_in_a_public_folder(self):  # 13.0-r1-14
        public = sorted(dm.vl.PUBLIC_REMOTES)[0]
        rec = {"slug": "o/r", "pr": 7, "sha": "f" * 40, "base": "develop", "flags": []}
        for name, origin, home, slug, where in (
                ("no home declared", public, None, "o/r", None),
                ("origin unreadable", None, None, "o/r", None),
                ("home that is public itself", public, "pub/ev", "o/r", None),
                ("private home", public, "priv/ev", "o/r", "priv/ev"),
                ("the public repo's own merge", public, None, public, "pub/plans/9-x/artifacts"),
                ("private scope", "o/docs", None, "o/r", "pub/plans/9-x/artifacts")):
            with self.subTest(name), tempfile.TemporaryDirectory() as t:
                t = os.path.realpath(t)
                for d, url in (("pub", origin), ("priv", "o/private")):
                    subprocess.run(["git", "init", "-q", os.path.join(t, d)], check=True)
                    if url:
                        subprocess.run(["git", "-C", os.path.join(t, d), "remote", "add", "origin",
                                        f"git@github.com:{url}.git"], check=True)
                scope = os.path.join(t, "pub", "plans", "9-x")
                os.makedirs(scope)
                if home:
                    with open(os.path.join(scope, "finish-conditions.md"), "w") as fh:
                        fh.write(f"# F\n\n**Evidence:** {home}\n")
                err = io.StringIO()
                with mock.patch.object(dm.vl, "PROJECTS", t), contextlib.redirect_stderr(err):
                    dm.log_merge(scope, "9.1", dict(rec, slug=slug))
                found = [os.path.relpath(d, t) for d, _, fs in os.walk(t) if "merges-9.1.jsonl" in fs]
                self.assertEqual(found, [where] if where else [], err.getvalue())
                self.assertEqual("MERGE-UNLOGGED" in err.getvalue(), where is None)
                if where is None:  # 13.0-r2-03: a refused place is never offered for a hand-made line
                    self.assertNotIn("add this line", err.getvalue())
                    self.assertIn("Never re-merge", err.getvalue())


class DriverMergeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def build(self, o):
        name = o.get("name", "wellmed-demo")
        root = tempfile.mkdtemp(dir=self.tmp.name)
        repo = os.path.join(root, name)
        os.makedirs(repo)
        git(repo, "init", "-q", "-b", "develop")
        git(repo, "config", "user.email", "t@example.invalid")
        git(repo, "config", "user.name", "t")
        git(repo, "remote", "add", "origin", f"git@github-alias:Owner/{name}.git")
        base = commit(repo, "README.md", "x\n", "base")
        git(repo, "checkout", "-q", "-b", "feature/x")
        rbase = commit(repo, o["pre_base"], "p\n", "before the review base") if o.get("pre_base") else base
        head = commit(repo, o.get("path") or ("proto/a.proto" if o.get("floor") else "app/a.go"), "y\n", "change")
        mid = head
        if o.get("split_review"):
            head = commit(repo, "app/b.go", "b\n", "fix round")
        reviewed = head
        if o.get("after_review"):
            head = commit(repo, o["after_review"], "z\n", "later")
        scope = os.path.join(root, "scope")
        os.makedirs(os.path.join(scope, "artifacts"))
        if o.get("finish_table"):
            with open(os.path.join(scope, "finish-conditions.md"), "w") as f:
                f.write("| check_id |\n")
        rv = {"record": "review", "reviewer": o.get("reviewer", "codex sol"), "verdict": o.get("verdict", "SHIP")}
        recs = ([dict(rv, review_id="10.3-r1", verdict="SHIP AFTER BLOCKING", range={name: f"{rbase}..{mid}"},
                      shas={"base": rbase, "head": mid})] if o.get("split_review") else []) + \
            [dict(rv, review_id="10.3-r" + ("2" if o.get("split_review") else "1"),
                  range={name: f"{mid if o.get('split_review') else rbase}..{reviewed}"},
                  shas={"base": mid if o.get("split_review") else rbase, "head": reviewed})]
        if o.get("stacked"):  # the pre-base commit was reviewed — in ANOTHER unit's log
            with open(os.path.join(scope, "artifacts", "review-10.2.jsonl"), "w") as f:
                f.write(json.dumps(dict(rv, review_id="10.2-r1", range={name: f"{base}..{rbase}"})) + "\n")
        if o.get("accepted"):
            recs.append({"record": "acceptance", "by": "Alex (standing policy)"})
        with open(os.path.join(scope, "artifacts", "review-10.3.jsonl"), "w") as f:
            f.write("".join(json.dumps(r) + "\n" for r in recs))
        self.shas = dict(SHAS)
        if o.get("behind"):  # update-branch's world as real commits: update_result merges them locally
            pushed = o.get("pushed")
            git(repo, "checkout", "-q", "develop")
            commit(repo, ".github/workflows/ci.yml", "on: push\n", "base: ci")
            tip = commit(repo, ".github/workflows/ci.yml", "on: push\njobs: {}\n", "base moves")
            if pushed == "conflict":
                tip = commit(repo, "app/a.go", "w\n", "base edits the PR's file")
            git(repo, "checkout", "-q", "--detach", head)
            if pushed == "conflict":  # a merge commit GitHub's update-branch could not have made
                new = git(repo, "commit-tree", f"{head}^{{tree}}", "-p", head, "-p", tip, "-m", "hand merge")
            else:
                git(repo, "merge", "-q", "--no-edit", tip)
                new = git(repo, "rev-parse", "HEAD")
            p = new
            if pushed == "atop":
                p = commit(repo, "app/late.go", "l\n", "pushed atop")
            elif pushed == "replace":
                git(repo, "checkout", "-q", "--detach", base)
                p = commit(repo, "app/other.go", "o\n", "unrelated")
            elif pushed == "smuggle":
                p = commit(repo, "app/evil.go", "e\n", "smuggled")
                p = git(repo, "commit-tree", f"{p}^{{tree}}", "-p", head, "-p", tip, "-m", "merge + PR-side file")
            elif pushed == "content":
                p = commit(repo, ".github/workflows/ci.yml", "on: push\njobs: {evil: {}}\n", "extra CI edit")
                p = git(repo, "commit-tree", f"{p}^{{tree}}", "-p", head, "-p", tip, "-m", "merge + CI edit")
            elif pushed == "unfetchable":
                p = "e" * 40
            git(repo, "checkout", "-q", "feature/x")
            self.shas = {"new": new, "pushed": p, "tip": tip}
        if o.get("lane_ahead"):  # the checkout holds a commit the PR head lacks
            commit(repo, "app/c.go", "c\n", "unpushed fix")
        return repo, scope, base, head

    def fake_gh(self, o, base, head, calls, repo=None):
        pr = {"number": 7, "state": "OPEN", "isDraft": o.get("draft", False), "baseRefName": o.get("base", "develop"),
              "headRefName": "feature/x", "baseRefOid": base, "headRefOid": head,
              "mergeStateStatus": o.get("state", "CLEAN"), "reviewDecision": o.get("review", "REVIEW_REQUIRED"), "url": "u", "statusCheckRollup": o.get("checks", GREEN)}

        now = {"head": head, "wait": list(o.get("wait", [GREEN]))}
        NEW_HEAD, PUSHED, BASE_TIP = self.shas["new"], self.shas["pushed"], self.shas["tip"]

        def gh(*args):
            calls.append(args)
            if args[:2] == ("pr", "view"):
                if o.get("gh_view_rc"):
                    return 1, "", "HTTP 502: bad gateway"
                if "state,mergeCommit,headRefOid" in args:
                    st = o.get("readback", "MERGED")
                    return 0, json.dumps({"state": st, "mergeCommit": {"oid": "f" * 40} if st == "MERGED" else None,
                                          "headRefOid": o.get("readback_head", now["head"])}), ""
                if "headRefOid" in args:  # the App path's head reads
                    return 0, json.dumps({"headRefOid": "c" * 40 if o.get("head_moves") else now["head"]}), ""
                if "headRefOid,statusCheckRollup" in args:  # the re-wait on the updated head
                    rollup = now["wait"].pop(0) if len(now["wait"]) > 1 else now["wait"][0]
                    return 0, json.dumps({"headRefOid": now["head"], "statusCheckRollup": rollup}), ""
                return 0, json.dumps(pr), ""
            if args[:2] == ("api", "graphql"):
                if "threads" not in o:
                    return 1, "", "HTTP 502"
                return 0, json.dumps({"data": {"repository": {"pullRequest": {"reviewThreads": {
                    "pageInfo": {"hasNextPage": False}, "nodes": [{"isResolved": x} for x in o["threads"]]}}}}}), ""
            if args[0] == "api":
                path = next((x for x in reversed(args) if x.startswith(("repos/", "users/"))), args[-1])
                if path.startswith("users/"):
                    t = o.get("owner_type", "User")
                    return (0, json.dumps({"login": "Owner", "type": t}), "") if t else (1, "", "HTTP 502")
                if "/compare/" in path:
                    rng = path.rsplit("/compare/", 1)[1]
                    if rng.startswith(f"{head}...") and o.get("behind"):  # files changed, from the real commits
                        r = subprocess.run(["git", "-C", repo, "diff", "--name-only", rng], capture_output=True, text=True)
                        if r.returncode:
                            return 1, "", "HTTP 404: No common ancestor"
                        return 0, json.dumps({"files": [{"filename": f} for f in r.stdout.split()]}), ""
                    if rng.endswith(f"...{BASE_TIP}"):  # is the second parent on the base?
                        on = o.get("pushed") != "offbase"
                        return 0, json.dumps({"status": "ahead" if on else "diverged", "behind_by": 0 if on else 1}), ""
                    return 0, json.dumps({"behind_by": o.get("behind", 0), "ahead_by": 1}), ""
                if path.endswith("/branches/develop"):  # the base tip
                    return 0, json.dumps({"name": "develop", "commit": {"sha": BASE_TIP}}), ""
                if "/commits/" in path and "/check-runs" not in path:
                    sha = path.rsplit("/", 1)[1]
                    parents = {NEW_HEAD: [head, BASE_TIP],
                               PUSHED: {"atop": [NEW_HEAD], "replace": [base]}.get(o.get("pushed"), [head, BASE_TIP])}
                    if o.get("pushed") == "offbase" and sha == PUSHED:
                        parents[PUSHED] = [head, "8" * 40]
                    return 0, json.dumps({"sha": sha, "parents": [{"sha": x} for x in parents.get(sha, [])]}), ""
                if path.endswith("/update-branch"):
                    now["head"] = PUSHED if o.get("pushed") else NEW_HEAD
                    return 0, json.dumps({"message": "Updating pull request branch."}), ""
                if "/check-runs" in path:  # one page, as --paginate --slurp serves it
                    crc, runs = o.get("check_runs", (0, []))
                    if crc:
                        return crc, "", runs
                    return 0, json.dumps([{"total_count": len(runs), "check_runs": runs}]), ""
                key = "protection" if path.endswith("/protection") else "rulesets"
                arc, body = o.get(key, (0, {"contexts": ["ci"], "checks": [{"context": "ci"}]} if key == "protection" else []))
                if arc:
                    return arc, "", body
                if key == "protection":  # the full classic document: o["protection"] is its checks part
                    body = dict(LIVE_CLASSIC, required_status_checks=dict({"url": "u", "contexts_url": "u", "strict": False}, **body),
                                **o.get("classic", {}))
                if key == "rulesets":  # served as pages: o["rulesets"] is one page unless "paged"
                    pages = body if o.get("paged") else [body]
                    if "--paginate" not in args:
                        return 0, json.dumps(pages[0]), ""
                    return 0, json.dumps(pages if "--slurp" in args else pages[0]), ""
                return 0, json.dumps(body), ""
            if args[:2] == ("pr", "merge"):
                return o.get("merge_rc", 0), "", "merge failed" if o.get("merge_rc") else ""
            return 1, "", "unexpected gh call"
        return gh

    def flaky(self, plan, gh):
        """`gh` over a network that drops answers. plan["read"]: the first try of every distinct read is
        lost. plan["merge"|"update"|"approve"]: per try, "lost" never arrived, "landed" took effect
        but its answer was lost, "ok" (then for good) went through."""
        seen, landed = set(), set()

        def call(*args):
            kind = "approve" if args[0] == "AS" and "-X" in args else "merge" if args[:2] == ("pr", "merge") else \
                "update" if any(str(x).endswith("/update-branch") for x in args) else "read"
            if kind == "read":
                if plan.get("read") and args not in seen:
                    seen.add(args)
                    return 1, "", LOST
                if args[-1:] and any(str(x).endswith("/reviews") for x in args):
                    if plan.get("reviews_err"):
                        return 1, "", plan["reviews_err"]
                    mine = [review(91, "promote-reviewer[bot]", self.head)] if "approve" in landed else []
                    return 0, jq(args[args.index("--jq") + 1], plan.get("reviews", lambda h: [])(self.head) + mine), ""
                rc, out, err = gh(*args)
                if "state,mergeCommit,headRefOid" in args and "merge" in plan and "merge" not in landed:
                    out = json.dumps(dict(json.loads(out), state="OPEN", mergeCommit=None))
                return rc, out, err
            todo = plan.get(kind) or ["ok"]
            how = todo.pop(0) if len(todo) > 1 else todo[0]
            if how == "lost":
                return 1, "", LOST
            landed.add(kind)
            got = gh(*args)
            return (1, "", LOST) if how == "landed" else got
        return call

    def run_case(self, cmd, o):
        repo, scope, base, head = self.build(o)
        self.head = head
        calls = []
        env = {k: v for k, v in os.environ.items() if k != "DECISION_QUEUE_URL" and not k.startswith("HERDR_")}
        env["CLAUDE_CODE_SESSION_ID"] = "test-session"
        if o.get("herdr"):
            env.update(dispatch_env(self.tmp.name, o["herdr"]))
        argv = [cmd, "--repo", repo, "--pr", "7", "--scope", scope, "--unit", "10.3"]
        if o.get("driver", True):
            argv.append("--driver")
        if o.get("method", "merge"):
            argv += ["--method", o.get("method", "merge")]
        if o.get("handoff"):
            argv.append("--handoff")
        if o.get("quick"):
            argv.append("--quick-fix")
        out = io.StringIO()
        real_sh, gates = dm.sh, []
        app_dir = os.path.join(repo + "-app")  # absent: the App config is missing unless the case installs it
        if o.get("app"):
            os.makedirs(app_dir)
            with open(os.path.join(app_dir, "app.json"), "w") as f:
                json.dump({"app_id": 4242, "slug": "promote-reviewer", "owner": "Owner"}, f)

        def installation(d, slug, **kw):
            st = {"installed": 200, "not-installed": 404, "error": 500}[o["app"]]
            if st != 200:
                raise dm.app_lib.AppError(f"reviewer identity: the promote App is not installed on Owner (HTTP {st})", st)
            return 77

        def app_gh(*args):
            calls.append(args)
            return 0, "{}", ""
        fake = self.fake_gh(o, base, head, calls, repo)
        if "flaky" in o:
            net = self.flaky({k: list(v) if isinstance(v, list) else v for k, v in o["flaky"].items()},
                             lambda *a: (app_gh if a[0] == "AS" else fake)(*a))
        else:
            net = lambda *a: (app_gh if a[0] == "AS" else fake)(*a)

        def gh_as(token, *args):
            return net("AS", token, *args)

        def fake_sh(cmd, cwd=None, timeout=120):
            if cmd[:1] == ["git"] and "fetch" in cmd:
                return 1, "", "fatal: Could not read from remote repository."
            if dm.VERDICT_GATE not in cmd:
                return real_sh(cmd, cwd=cwd, timeout=timeout)
            gates.append(cmd)
            grc, gdoc = o.get("gate", (0, {"verdict": "pass", "marker": ""}))
            return grc, gdoc if isinstance(gdoc, str) else json.dumps(gdoc) + "\n", ""
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(dm, "gh", net), \
                mock.patch.object(dm, "sh", fake_sh), mock.patch.object(dm, "APP_DIR", app_dir), \
                mock.patch.object(dm, "CHECK_POLL", 0), mock.patch.object(dm, "CHECK_WAIT", 2), mock.patch.object(dm, "gh_as", gh_as), \
                mock.patch.object(dm.app_lib, "installation", installation), \
                mock.patch.object(dm.app_lib, "reviewer_token", lambda d, slug, **kw: "ghs_TOKEN"), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            rc = dm.main(argv)
        self.assertTrue(all("ghs_TOKEN" not in " ".join(map(str, c)) for c in calls if c[0] != "AS"), calls)
        self.assertNotIn("ghs_TOKEN", out.getvalue())
        self.assertTrue(all("--blocking" in g for g in gates), gates)
        outbox = os.path.join(repo, ".decision-queue", "outbox")
        files = sorted(os.listdir(outbox)) if os.path.isdir(outbox) else []
        packets = [readj(os.path.join(outbox, f)) for f in files
                   if f.startswith("pk") and f.endswith(".json") and not f.endswith(".state.json")]
        events = [readj(os.path.join(outbox, f)) for f in files if f.startswith("evt-")]
        log = os.path.join(scope, "artifacts", "merges-10.3.jsonl")  # scope 10.5: the phase report reads it
        self.merge_log = [json.loads(l) for l in open(log)] if os.path.exists(log) else []
        return rc, out.getvalue(), calls, packets, events

    def test_first_err_redacts_before_clipping(self):  # 11.1-r3-01
        got = dm.first_err("fatal: https://user:" + "p" * 300 + "@github.com/o/x\n", 1)
        self.assertNotIn("ppppp", got)

    def test_malformed_credentialed_origin_is_not_echoed(self):  # 11.1-r4-06
        with mock.patch.object(dm, "git", return_value=(0, "https://u:s3cretpw@github.com\n", "")):
            with self.assertRaises(dm.Refuse) as cm:
                dm.repo_slug("/r")
        self.assertNotIn("s3cretpw", str(cm.exception))

    def test_merge_table(self):
        for name, o, want_rc, want in CASES:
            with self.subTest(name):
                rc, out, calls, packets, events = self.run_case("merge", o)
                merges = [c for c in calls if c[:2] == ("pr", "merge")]
                approvals = [c for c in calls if c[0] == "AS"]
                updates = [c for c in calls if c[0] == "api" and any(str(x).endswith("/update-branch") for x in c)]
                self.assertEqual(rc, want_rc, out)
                self.assertEqual(bool(approvals), bool(want.get("approved")), approvals)
                if approvals:  # pinned to the judged head, by the App's token only
                    (approval,) = approvals
                    self.assertEqual(approval[1], "ghs_TOKEN")
                    self.assertIn("event=APPROVE", approval)
                    self.assertTrue(any(str(x).startswith("commit_id=") and len(x) == 50 for x in approval), approval)
                self.assertEqual(bool(updates), bool(want.get("updated")), updates)
                if updates:
                    self.assertTrue(any(str(x).startswith("expected_head_sha=") for x in updates[0]), updates)
                    if want["merged"]:
                        self.assertIn(self.shas["new"], merges[0])
                self.assertTrue(all("--auto" not in c for c in calls), "auto-merge must never be set")
                if want.get("says"):
                    self.assertIn(want["says"], out)
                if want.get("why"):
                    self.assertIn(want["why"], out)
                if want.get("no_gh"):
                    self.assertEqual(calls, [])
                if want["merged"]:
                    self.assertEqual(len(merges), 1, out)
                    self.assertIn("--match-head-commit", merges[0])
                    self.assertIn("--squash" if want.get("squash") else "--merge", merges[0])  # 11.1-gfix item 2
                    self.assertEqual("--admin" in merges[0], bool(want.get("admin")), merges[0])
                    self.assertIn("MERGED Owner/", out)
                    self.assertEqual([e["kind"] for e in events], ["merged"], out)
                    self.assertIn("pr=7", events[0]["body"])
                    self.assertIn("sha=" + "f" * 40, events[0]["body"])
                    self.assertEqual([(m["pr"], m["sha"]) for m in self.merge_log], [(7, "f" * 40)])
                    self.assertEqual(packets, [])
                    if want.get("event"):
                        self.assertIn(want["event"], events[0]["body"])
                else:
                    self.assertIn("refused" if want.get("no_gh") else
                                  "MERGED-ELSEWHERE" if "readback_head" in o else "NOT MERGED", out)
                    self.assertEqual(events, [])
                    self.assertEqual(self.merge_log, [])
                    if not o.get("merge_rc") and not o.get("readback") and "readback_head" not in o:
                        self.assertEqual(merges, [], "a refused PR must never reach gh pr merge")
                    door = want.get("packet", "two-way") if "packet" in want else "two-way"
                    if door is None:
                        self.assertEqual(packets, [])
                    else:
                        self.assertEqual([p["door"] for p in packets], [door], out)
                        if door == "one-way":
                            self.assertIn(o.get("path") or "proto/a.proto", packets[0]["evidence"])
                        if o.get("path"):  # a CI change: Alex reviews and merges by hand
                            self.assertIn(o["path"], packets[0]["evidence"])
                            self.assertIn("CI change", json.dumps(packets[0]))

    def test_skill_commands_merge_with_merge_commits(self):  # 11.1-gfix item 2
        """The commands /promote §3.2 and /plan run parse to --method merge — the CLI path itself,
        not the engine adapter (which always passes --merge)."""
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        for skill in ("promote", "plan"):
            with self.subTest(skill), open(os.path.join(root, skill, "SKILL.md")) as f:
                text = re.sub(r"\s*\n\s*", " ", f.read())  # commands wrap across lines in prose
            cmds = re.findall(r"driver-merge\.py merge [^`\n]*?--driver[^`\n]*?(?=`|$|\s\()", text)
            self.assertTrue(cmds, skill)
            for cmd in cmds:
                argv = re.sub(r"<[^>]+>|\{N\}\.\{P\}", "1", cmd).split()[1:]
                a = dm.arg_parser().parse_args(argv)
                self.assertTrue(a.driver, cmd)
                self.assertEqual(a.method, "merge", cmd)

    def test_routes(self):
        for name, o, want in ROUTES:
            with self.subTest(name):
                rc, out, _, packets, _ = self.run_case("check", o)
                self.assertEqual(rc, 1, out)
                self.assertRegex(out, rf"(?m)^next: {want} — ")
                self.assertEqual(packets, [])

    def test_eligible_check_routes_to_merge_and_a_merge_prints_no_route(self):
        self.assertRegex(self.run_case("check", {})[1], r"(?m)^next: merge\b")
        self.assertNotIn("next:", self.run_case("merge", {})[1])

    def test_handoff_writes_a_packet_only_for_alex(self):
        for o, packets_want, route in (({"checks": RED}, 0, "ship"), ({"checks": RUNNING}, 0, "wait"),
                                       ({"after_review": "app/fix.go"}, 0, "review"),
                                       ({"floor": True, "checks": RED}, 1, "alex"), ({"gh_view_rc": 1}, 1, "alex")):
            with self.subTest(route=route, o=o):
                rc, out, calls, packets, _ = self.run_case("merge", dict(o, handoff=True))
                self.assertEqual(rc, 1, out)
                self.assertRegex(out, rf"(?m)^next: {route} — ")
                self.assertIn("NOT MERGED", out)
                self.assertEqual(len(packets), packets_want, out)
                self.assertEqual([c for c in calls if c[:2] == ("pr", "merge")], [])

    def test_handoff_routes_a_failure_after_the_branch_update(self):
        base = {"state": "BLOCKED", "app": "installed", "behind": 1, "handoff": True}
        for wait, route in ((RED, "ship"), (RUNNING, "wait")):
            with self.subTest(route):
                _, out, _, packets, _ = self.run_case("merge", dict(base, wait=[wait]))
                self.assertRegex(out, rf"(?m)^next: {route} — ")
                self.assertEqual(packets, [])

    def test_check_never_merges_or_writes(self):
        for name, o, want_rc, _ in CASES:
            if o.get("merge_rc") or o.get("readback") or "readback_head" in o or o.get("merge_only"):
                continue  # merge-only failures: check is eligible there
            with self.subTest(name):
                rc, out, calls, packets, events = self.run_case("check", o)
                want = want_rc if want_rc in (0, 2) else 1
                self.assertEqual(rc, want, out)
                self.assertEqual([c for c in calls if c[:2] == ("pr", "merge") or c[0] == "AS"
                                  or "-X" in c], [], "check approves, updates and merges nothing")
                self.assertEqual((packets, events), ([], []))

    def test_refusal_then_merged_elsewhere_is_a_second_packet(self):  # 10.3-r3-03
        # a re-run after a two-way refusal on head H finds the PR merged past H: the old card
        # must not be re-sent in place of "Merged past the checked head"
        built = self.build({})
        with mock.patch.object(self, "build", lambda o: built):
            rc1, out1, _, p1, _ = self.run_case("merge", {"checks": []})
            rc2, out2, _, p2, _ = self.run_case("merge", {"merge_rc": 1, "readback_head": "e" * 40})
        self.assertEqual((rc1, rc2), (1, 1), out2)
        self.assertIn("MERGED-ELSEWHERE", out2)
        self.assertEqual(len(p1), 1)
        self.assertEqual(len(p2), 2, out2)
        new = [p for p in p2 if p["id"] != p1[0]["id"]][0]
        self.assertIn("merge past the checked head", new["title"])
        self.assertIn("was merged at", new["context"])  # 10.3-r5-01: not "did not merge"
        self.assertIn("f" * 12, new["id"])  # keyed on the merge commit that landed

    def test_refusal_id_tracks_the_case(self):  # 10.3-r3-03 siblings: what differs must reach the id
        repo = self.build({})[0]
        label = "Some-Long-Organisation/a-rather-long-repository-name#1234"
        cases = [([("checks", "pending")], "a" * 40), ([("checks", "x")], "a" * 40),
                 ([("mergeable", "UNSTABLE")], "a" * 40), ([("checks", "pending")], "b" * 40)]
        with contextlib.redirect_stdout(io.StringIO()):
            ids = [dm.emit_packet(repo, "10.3", label, failed, [], None, head) for failed, head in cases]
        self.assertTrue(all(ids), ids)
        self.assertEqual(ids[0], ids[1], "same failed conditions, same head: idempotent")
        self.assertEqual(len({ids[0], ids[2], ids[3]}), 3, ids)  # another condition / head: a new card
        # 10.3-r4-06: the new card for the same head supersedes the open one; another head's stays open
        outbox = os.path.join(repo, ".decision-queue", "outbox")
        status = lambda pid: readj(os.path.join(outbox, f"{pid}.state.json"))["status"]
        self.assertEqual([status(i) for i in (ids[0], ids[2], ids[3])], ["stale", "open", "open"])
        stale_ev = [readj(os.path.join(outbox, f)) for f in os.listdir(outbox) if f.startswith("evt-")]
        self.assertIn(f"superseded by {ids[2]}", [e["body"] for e in stale_ev if e.get("packet_id") == ids[0]])
        with contextlib.redirect_stdout(io.StringIO()):  # another PR on the same head is not superseded
            other = dm.emit_packet(repo, "10.3", label + "5", [("checks", "y")], [], None, "b" * 40)
        self.assertEqual((status(ids[3]), status(other)), ("open", "open"))
        with contextlib.redirect_stdout(io.StringIO()):  # the first case comes back: a fresh open card
            back = dm.emit_packet(repo, "10.3", label, [("checks", "pending")], [], None, "a" * 40)
        self.assertNotIn(back, ids)
        self.assertEqual((status(back), status(ids[2])), ("open", "stale"))

    def test_card_fields_stay_within_caps(self):  # 10.3-r5-02/03
        repo = self.build({})[0]
        label = "Some-Very-Long-Organisation-Name/an-exceptionally-long-repository-name-for-caps#123456"
        failed = [(f"cond{i}", "x" * 1500) for i in range(4)]
        hits = [{"path": "db/migration/001_floor.sql", "pattern": "migration/", "change": "M"}]
        with contextlib.redirect_stdout(io.StringIO()):
            pid = dm.emit_packet(repo, "10.3", label, failed, hits, None, "c" * 40)
        self.assertTrue(pid, "a capped card must still be written, not refused by packet.py")
        outbox = os.path.join(repo, ".decision-queue", "outbox")
        card = readj(os.path.join(outbox, f"{pid}.json"))
        self.assertLessEqual(len(card["title"]), 100)
        self.assertLessEqual(len(card["context"]), 400)
        self.assertLessEqual(len(card["evidence"]), 4000)
        self.assertIn("db/migration/001_floor.sql", card["evidence"])  # floor paths survive the cut
        self.assertTrue(card["evidence"].endswith("(truncated)"))
        self.assertFalse([f for f in os.listdir(outbox) if f.endswith(".sent")],
                         "a test must never POST: _helpers scrubs DECISION_QUEUE_URL and HERDR_*")
        # the question leads, the label goes last and takes the cut (10.3-r7-03)
        self.assertTrue(card["title"].startswith("Merge by hand? It touches a floor path: Some-Very"), card["title"])
        self.assertTrue(card["title"].endswith("…"), card["title"])

    def test_context_cap_cuts_a_long_caller_context(self):  # 10.3-r7-01
        # the merged-elsewhere path passes its own context with a free-text `why`: nothing else bounds it
        repo = self.build({})[0]
        with contextlib.redirect_stdout(io.StringIO()):
            pid = dm.emit_packet(repo, "10.3", "o/r#1", [("merged-elsewhere", "x")], [], None, "c" * 40,
                                 kind="merge-elsewhere", context="o/r#1 was merged elsewhere: " + "y" * 1000)
        self.assertTrue(pid, "a long context is cut, not refused by packet.py")
        card = readj(os.path.join(repo, ".decision-queue", "outbox", f"{pid}.json"))
        self.assertEqual(len(card["context"]), 400)
        self.assertTrue(card["context"].startswith("o/r#1 was merged elsewhere: ") and card["context"].endswith("…"))

    def test_transport_errors_are_ridden_out(self):  # 11.2-fix2 item 3
        """A lost read is repeated. A lost mutation is read back first, and repeated only if it did
        not land: `n` is how often each one took effect or was refused at the fake's far side."""
        app = {"state": "BLOCKED", "app": "installed"}
        for name, o, n in (
                ("every read lost once", {"flaky": {"read": True}}, {"merge": 1}),
                ("every read lost once, App path", dict(app, behind=1, flaky={"read": True}),
                 {"merge": 1, "update": 1, "approve": 1}),
                ("merge lost before GitHub", {"flaky": {"merge": ["lost", "lost", "ok"]}}, {"merge": 1}),
                ("merge landed, answer lost", {"flaky": {"merge": ["landed"]}}, {"merge": 1}),
                ("approval lost", dict(app, flaky={"approve": ["lost", "ok"]}), {"merge": 1, "approve": 1}),
                ("approval landed, answer lost", dict(app, flaky={"approve": ["landed"]}), {"merge": 1, "approve": 1}),
                ("update lost", dict(app, behind=1, flaky={"update": ["lost", "ok"]}),
                 {"merge": 1, "update": 1, "approve": 1}),
                ("update landed, answer lost", dict(app, behind=1, flaky={"update": ["landed"]}),
                 {"merge": 1, "update": 1, "approve": 1})):
            with self.subTest(name):
                rc, out, calls, packets, events = self.run_case("merge", o)
                self.assertEqual(rc, 0, out)
                self.assertIn("MERGED Owner/", out)
                self.assertEqual((packets, [e["kind"] for e in events]), ([], ["merged"]))
                got = {"merge": sum(c[:2] == ("pr", "merge") for c in calls),
                       "update": sum(any(str(x).endswith("/update-branch") for x in c) for c in calls),
                       "approve": sum(c[0] == "AS" and "-X" in c for c in calls)}
                self.assertEqual({k: v for k, v in got.items() if v}, n)

    def test_a_refused_repeat_is_read_back(self):
        """The lost try can land after its read-back: the repeat's 4xx is then no failure."""
        lost, refused = (1, "", LOST), (1, "", "HTTP 422: expected head sha didn't match")
        for name, answers, landed, want in (("landed late", [lost, refused], [False, True], (refused, True)),
                                            ("refused for good", [lost, refused], [False, False], (refused, False)),
                                            ("refused at once", [refused], [], (refused, False)),
                                            ("read-back unreadable", [lost], [None], (lost, False))):
            with self.subTest(name):
                a, b = list(answers), list(landed)
                self.assertEqual(dm.rules_lib.reobserving(lambda: a.pop(0), lambda: b.pop(0)), want)
                self.assertEqual((a, b), ([], []))

    def test_only_the_apps_own_approval_counts_as_landed(self):  # 11.2-r5-06
        """The App's approval was lost before GitHub: an approval by another bot, or the App's of
        another commit, or its dismissed one, must not stand in for it."""
        for name, reviews in (("another bot", lambda h: [review(5, "dependabot[bot]", h)]),
                              ("another commit", lambda h: [review(5, "promote-reviewer[bot]", "d" * 40)]),
                              ("dismissed", lambda h: [review(5, "promote-reviewer[bot]", h, "DISMISSED")])):
            with self.subTest(name):
                rc, out, calls, _, _ = self.run_case("merge", {
                    "state": "BLOCKED", "app": "installed", "flaky": {"approve": ["lost", "ok"], "reviews": reviews}})
                self.assertEqual(rc, 0, out)
                self.assertEqual(sum(c[0] == "AS" and "-X" in c for c in calls), 1, "the App's approval was never posted")

    def test_lost_approval_with_unreadable_reviews_refuses_with_the_reason(self):
        rc, out, calls, _, _ = self.run_case("merge", {"state": "BLOCKED", "app": "installed",
                                                       "flaky": {"approve": ["lost"], "reviews_err": "HTTP 403: no scope"}})
        self.assertEqual(rc, 1, out)
        self.assertIn("its reviews unreadable (HTTP 403: no scope)", out)
        self.assertEqual([c for c in calls if c[:2] == ("pr", "merge")], [])

    def test_app_without_a_slug_approves_nothing(self):
        with mock.patch.object(dm.app_lib, "load_meta", lambda d: {"app_id": 1}):
            rc, out, calls, _, _ = self.run_case("merge", {"state": "BLOCKED", "app": "installed"})
        self.assertEqual(rc, 1, out)
        self.assertIn("no `slug`", out)
        self.assertEqual([c for c in calls if c[0] == "AS" or c[:2] == ("pr", "merge")], [])

    def test_threads_are_read_in_every_blocked_review_state(self):  # 11.2-r5-09, -10
        for o, says in (({"review": "APPROVED"}, "review threads unreadable (HTTP 502)"),
                        (dict(THREAD_BASES[0][1], app="installed"), "review threads unreadable (HTTP 502)"),
                        ({"app": "installed", "threads": [False]}, "1 unresolved review thread(s)")):
            with self.subTest(o):
                _, out, calls, _, _ = self.run_case("check", dict(o, state="BLOCKED"))
                self.assertTrue([c for c in calls if c[:2] == ("api", "graphql")])
                self.assertIn(says, out)

    def test_an_open_thread_the_base_does_not_require_resolved_still_merges(self):
        for o in ({"app": "installed"}, {"app": "not-installed"}):
            with self.subTest(o):
                self.assertEqual(self.run_case("merge", dict(o, state="BLOCKED", threads=[False]))[0], 0)

    def test_a_lasting_outage_still_refuses(self):
        rc, out, calls, packets, events = self.run_case("merge", {"flaky": {"merge": ["lost"]}})
        self.assertEqual((rc, events, len(packets)), (1, [], 1), out)
        self.assertIn("NOT MERGED", out)
        self.assertIn("connection reset", out)

    def test_an_answer_is_never_retried(self):
        tries = []
        with mock.patch.object(dm, "gh", lambda *a: tries.append(a) or (1, "", "HTTP 404: Not Found")):
            self.assertRaises(dm.Refuse, dm.pr_view, "o/r", 7)
        self.assertEqual(len(tries), 1)

    def test_app_lookups_retry_and_a_4xx_does_not(self):
        for answers, want in (([(0, {}), (502, {}), (200, {"id": 5})], 3), ([(404, {})], 1)):
            with self.subTest(answers), mock.patch.object(dm.time, "sleep"):
                got, left = [], list(answers)
                http = dm.app_lib.steady(lambda *a: got.append(a) or left.pop(0))
                self.assertEqual(http("GET", "u", "jwt"), answers[-1])
                self.assertEqual(len(got), want)

    def test_event_failure_exits_4(self):
        o = {}
        with mock.patch.object(dm, "post_event", lambda repo, body: False):
            rc, out, calls, _, _ = self.run_case("merge", o)
        self.assertEqual(rc, 4, out)
        self.assertIn("MERGED", out)


if __name__ == "__main__":
    unittest.main()
