#!/usr/bin/env python3
"""driver-merge.py — may the /plan driver merge its own PR, and if so merge it (scope 10 §4.3,
plan 10.3 tasks 3.1 + 3.2).

Approach: every condition is evaluated and printed, one line each, then the verdict. A PR is
eligible only when ALL hold:
  * driver   — packet.py's driver_identity: --driver, and inside herdr only from a pane the
               driver registered as itself on this host in the dispatch log; every unregistered
               pane is a lane, and an unreadable log refuses (Alex 86). `check` reports it;
               `merge` refuses before any gh call
  * pr       — open, not a draft
  * base     — `main` for kalpa-docs / pmg-docs / ai-skills, `develop` for every other repo.
               Any other base is refused and never touched: a code repo's `main` is prod, and
               prod stays behind prod-merge-gate.py
  * checks   — every check finished green or skipped/neutral AND at least one real run is
               green. An empty list, or skipped/neutral only, is vacuous: WellMed staging PRs
               get zero checks, so "nothing failed" is not "green"
  * verdict  — the unit's latest review of this repo is SHIP, or an `acceptance` follows it
               (review.py accept); that review saw the PR head (later commits may touch only
               plans/); every non-plans/ commit in merge-base..head sits inside some review's
               base..head for this repo in the unit (10.3-r1-04: the latest review seeing the
               head says nothing about the PR's start); and verdict-gate.py --blocking reads `pass`. A reviewer other than codex (fallback /
               lean) still merges, flagged; a `none` reviewer is no review
  * floor    — door.py classifies merge-base..head with no floor path
  * ci       — merge-base..head touches no CI definition file (CI_DEFINITIONS: workflows,
               actions, CODEOWNERS, …). A PR editing one of those files never auto-merges; scripts
               the workflows invoke (`run: ./scripts/ci.sh`, `make test`) are not on the list —
               the review range covers those edits, not this condition. CI edits are reversible, so this is a two-way "CI change" packet — Alex
               reviews and merges by hand — not a floor path (10.3-r2-04)
  * mergeable — mergeStateStatus CLEAN / HAS_HOOKS merges. BLOCKED with reviewDecision
               REVIEW_REQUIRED and every required check satisfied (below) clears WITHOUT --admin
               where the promote GitHub App (D64, app_lib.py) is installed for the repo's owner
               (Alex 74 A, superseding 68 A): `merge` has the App approve the judged head (pinned:
               head read before and after posting commit_id), updates the branch when the base
               moved (develop requires up-to-date on every Kalpa repo and pmg-chatwoot), re-waits
               the required checks on the new head, and merges it — GitHub enforces everything
               else. App config missing on an org owner refuses: never --admin where the App
               reviews. Only where the App is not installed for the owner (ak-devmode personal
               repos), or no App is configured and the owner is a personal account, does BLOCKED
               merge with --admin (what Alex does by hand), and ONLY when GitHub says a review
               approval is missing (reviewDecision REVIEW_REQUIRED), the base's protection is
               EXACTLY the modelled shape (Alex 97 allowlist): required checks with strict off + required reviews,
               every other classic setting off or absent, no ruleset rule but a non-strict
               required_status_checks or a pull_request without thread resolution, no unknown
               key at any level — AND every required check of the base branch
               (classic protection AND rulesets) is satisfied on the head: present (a check
               bound to an app by a check run from that app, 10.3-r2-03) and EVERY entry of that
               name SUCCESS or SKIPPED/NEUTRAL (10.3-r2-05) — a failing status beside a green
               run is not satisfied (Alex 83, 10.3-r3-01). The rollup lists only checks that
               ran, so a required check that never reported is invisible to `checks` (10.3-r1-03).
               Any other BLOCKED, and DIRTY, BEHIND, UNSTABLE, DRAFT, UNKNOWN after retries,
               refuses: a two-way packet
`merge` on an eligible PR runs `gh pr merge --match-head-commit <head>` (never --auto: GitHub
auto-merge stays off), reads the PR back as MERGED with its merge commit, then posts
`packet.py event --kind merged` with repo, PR and merge sha (task 3.2). On any failed condition
it writes a packet instead — one-way with the matched paths for a floor hit, two-way otherwise —
and prints why.

Failure stances (fail closed: every one of these is "no merge" with the reason):
  * gh error (a transport error or 5xx is retried first; a mutation only after a read-back
    shows it did not land), unparseable gh JSON, unknown check type/state, mergeStateStatus still UNKNOWN
  * BLOCKED with reviewDecision other than REVIEW_REQUIRED (missing included) -> no --admin
  * BLOCKED, the base requires review threads resolved, and one is open or they are unreadable -> no merge
  * BLOCKED, App config missing and the owner an org or unreadable, or the App's installation
    lookup failing other than 404 -> no merge, never --admin (Alex 74 A)
  * App path: the head moved before or after the approval, base freshness unreadable,
    update-branch failed, a required check failed on the updated head, or the re-wait timed
    out (CHECK_WAIT) -> not merged, a packet
  * BLOCKED and the base's protection or rulesets unreadable -> no --admin, no merge
  * BLOCKED and the base's protection is not exactly the modelled shape — a setting on, strict
    checks, an unknown key or mistyped value at any level, another ruleset rule type, or no
    review / no required check read -> no --admin (a requirement it cannot evaluate is one
    --admin would bypass unread)
  * BLOCKED, a required check bound to an app, and the head's check runs unreadable -> the
    binding cannot be verified -> no --admin, no merge
  * origin remote unreadable, git error, PR commits not fetchable (door.py then fails closed;
    the ci condition too)
  * a PR commit outside every review range of this repo in the unit, an unparseable or
    unresolvable review range
  * review log missing / malformed, no review of this repo in the unit, verdict-gate exit != 0,
    a verdict other than `pass` (advisory included), or unparseable output
  * merge reported success but the read-back is not MERGED -> not merged, packet written
  * gh pr merge exited non-zero -> read back anyway: MERGED with a merge commit AT the checked
    head is merged (the gh error flagged on the event); anything else is not merged
  * read back MERGED at another (or an unreadable) headRefOid -> `MERGED-ELSEWHERE`: not this
    run's merge, no `merged` event, a two-way packet for Alex, exit 1 (10.3-r2-02)
  * packet.py fails to write the refusal packet -> still no merge; the reason is printed
  * merged but the `merged` event did not write -> exit 4: the merge stands (it landed and was
    read back), the ticker gap is reported rather than hidden

Usage:  driver-merge.py check|merge --repo PATH --pr N --scope DIR --unit N.P
                        [--driver --method squash|merge|rebase] [--handoff]
        --driver requires --method: no silent default (a squash drops the PR's history, and
        /promote's picks need develop's PR merge commits — 11.1-gfix item 2)
        --handoff (merge): a refusal routed ship / wait / review writes no packet — the caller
        (/promote §3.2) acts on it; without the flag every refusal writes one
Output: one `[ok]`/`[FAIL]` line per condition, then `verdict: ELIGIBLE|REFUSED …`, then on a
        refusal `next: alex|ship|wait|review — why` (ROUTES; check prints `next: merge` when eligible);
        merge adds `MERGED <owner/repo>#N <sha>` + the EVENT line, or the PACKET + `NOT MERGED`
Exit:   0 eligible (check) / merged and event written (merge) · 1 refused / not merged ·
        2 usage · 4 merged, event not written
"""
import argparse
import datetime
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import verify_lib as vl  # noqa: E402

PACKET = os.path.join(HERE, "packet.py")
VERDICT_GATE = os.path.join(HERE, "verdict-gate.py")
REVIEW_PY = os.path.join(os.path.dirname(HERE), "review", "scripts", "review.py")
DOCS_MAIN = {"kalpa-docs", "pmg-docs", "ai-skills"}
MERGE_OK = {"CLEAN", "HAS_HOOKS"}
FIELDS = ("number,state,isDraft,baseRefName,headRefName,baseRefOid,headRefOid,"
          "mergeStateStatus,reviewDecision,url,statusCheckRollup")
UNKNOWN_RETRIES, UNKNOWN_SLEEP = 3, 2.0
# Never auto-merged, in door.py's glob syntax (10.3-r2-04): a PR editing a CI definition file
# here rides a self-referential green. Scripts those files invoke are not listed: the review
# range covers them (10.3-r3-05). Root-anchored, as GitHub runs root workflows only. Reversible, so NOT on the one-way floor (that
# would park every lane that touches CI) — a two-way packet: Alex reviews and merges by hand.
CI_DEFINITIONS = """
.github/workflows/
.github/actions/
CODEOWNERS
.circleci/
.gitlab-ci.yml
Jenkinsfile
buildspec*.yml
buildspec*.yaml
"""
EXIT_OK, EXIT_REFUSED, EXIT_USAGE, EXIT_NO_EVENT = 0, 1, 2, 4


# Who acts on a refusal (Alex 69), most binding first: one floor hit outranks ten red checks.
#   alex   — a product decision, a setup step, or anything unclassified (the default: fail closed)
#   ship   — the built-in /ship can fix it on the PR branch: red check, behind, conflict, comments
#   wait   — checks or GitHub's mergeability still settling; nothing to fix yet
#   review — the head has commits no review saw (a /ship fix is one): re-run /review, then retry
ROUTES = ("alex", "ship", "wait", "review")
FIXABLE = {"FAILURE", "ERROR", "TIMED_OUT", "CANCELLED", "STARTUP_FAILURE", "STALE"}


class Why(str):
    """A refusal detail that names who acts on it. A plain str (or one rebuilt by formatting) has no
    route and reads as `alex`; `checks` defers to the checks row, which explains the merge state."""

    def __new__(cls, text, route):
        self = super().__new__(cls, text)
        self.route = route
        return self


def next_step(failed):
    """(route, reason) for the failed [(name, detail)] rows."""
    checks = next((getattr(d, "route", "alex") for n, d in failed if n == "checks"), "alex")
    routed = [(checks if getattr(d, "route", "alex") == "checks" else getattr(d, "route", "alex"), n, d)
              for n, d in failed]
    top = min((x[0] for x in routed), key=ROUTES.index)
    return top, "; ".join(f"{n}: {d}" for route, n, d in routed if route == top)


class Refuse(Exception):
    """A condition that cannot even be evaluated; the run stops with this reason."""


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def sh(cmd, cwd=None, timeout=120):
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return 127, "", str(e)
    return p.returncode, p.stdout, p.stderr


def gh(*args):
    """The one gh entry point (tests replace it). Returns (rc, stdout, stderr)."""
    return sh(["gh", *args])


def gh_read(*args):
    """A gh read, repeated on a transport error (rules_lib.retrying). Every read here goes through
    it; a mutation runs through rules_lib.reobserving instead (11.2-fix2 item 3)."""
    return rules_lib.retrying(lambda: gh(*args), lambda r: rules_lib.transport(r[0], r[2]))


def fetch(repo, n, base):
    return rules_lib.retrying(lambda: git(repo, "fetch", "--quiet", "--no-tags", "origin", f"pull/{n}/head", base),
                              lambda r: rules_lib.transport(r[0], r[2]))


def git(repo, *args):
    return sh(["git", "-C", repo, *args], timeout=60)


def first_err(err, rc):
    return rules_lib.first_err(err, rc)  # redacts before clipping (11.1-r3-01)


def repo_slug(repo):
    """owner/name from origin's URL, whatever the host alias (git@github-x:Owner/name.git)."""
    rc, out, err = git(repo, "remote", "get-url", "origin")
    if rc:
        raise Refuse(f"origin remote unreadable in {repo}: {first_err(err, rc)}")
    m = re.search(r"[:/]([^/:]+)/([^/]+?)(?:\.git)?/?$", out.strip())
    if not m:
        raise Refuse(f"origin URL of {repo} does not name owner/repo")  # never echo it: it may carry a credential (11.1-r4-06)
    return f"{m.group(1)}/{m.group(2)}", m.group(2)


def pr_view(slug, n, fields=FIELDS):
    rc, out, err = gh_read("pr", "view", str(n), "-R", slug, "--json", fields)
    if rc:
        raise Refuse(f"gh pr view {slug}#{n} failed: {first_err(err, rc)}")
    try:
        doc = json.loads(out)
    except ValueError:
        raise Refuse(f"gh pr view {slug}#{n}: output is not JSON")
    if not isinstance(doc, dict):
        raise Refuse(f"gh pr view {slug}#{n}: output is not an object")
    return doc


def pr_view_settled(slug, n):
    """GitHub computes mergeStateStatus lazily: UNKNOWN on a first read is normal. Re-read a
    few times; still UNKNOWN is a refusal (the mergeable condition fails), never a guess."""
    doc = pr_view(slug, n)
    for _ in range(UNKNOWN_RETRIES - 1):
        if doc.get("mergeStateStatus") != "UNKNOWN" or doc.get("state") != "OPEN":
            break
        time.sleep(UNKNOWN_SLEEP)
        doc = pr_view(slug, n)
    return doc


# ---------- conditions: each returns (ok, detail) ----------------------------------

def cond_driver(a, pk):
    """packet.py's driver_identity decides (Alex 86): --driver, and inside herdr an open driver
    registration for this pane on this host. One decision for the merge here and every POST
    packet.py makes."""
    ok, detail = pk.driver_identity(a)
    return ok, detail if ok else f"{detail} — lanes never merge"


def cond_pr(doc):
    if doc.get("state") != "OPEN":
        return False, f"PR is {doc.get('state') or 'in an unknown state'}, not OPEN"
    if doc.get("isDraft") is not False:
        return False, "PR is a draft" if doc.get("isDraft") else "draft flag unreadable"
    return True, "open, not a draft"


def cond_base(name, base):
    want = "main" if name.lower() in DOCS_MAIN else "develop"
    if base == want:
        return True, f"{base} ({'docs/skills repo' if want == 'main' else 'code repo'})"
    if base == "main":
        return False, (f"base `main` on code repo {name} is prod — refused, never touched; "
                       "prod merges go through prod-merge-gate.py")
    return False, f"base `{base}` is not this repo's merge target `{want}`"


def cond_checks(rollup):
    if not isinstance(rollup, list):
        return False, "check list unreadable"
    real, inert, bad, routes = 0, 0, [], []
    for c in rollup:
        if not isinstance(c, dict):
            bad.append("unreadable check entry")
            routes.append("alex")
            continue
        kind, name = c.get("__typename"), c.get("name") or c.get("context") or "?"
        if kind == "CheckRun":
            if c.get("status") != "COMPLETED":
                bad.append(f"{name}: {c.get('status') or 'no status'}")
                routes.append("wait" if c.get("status") else "alex")
                continue
            res = str(c.get("conclusion") or "").upper()
        elif kind == "StatusContext":
            res = str(c.get("state") or "").upper()
        else:
            bad.append(f"{name}: unknown check type {kind!r}")
            routes.append("alex")
            continue
        if res == "SUCCESS":
            real += 1
        elif res in INERT:
            inert += 1
        else:
            bad.append(f"{name}: {res or 'no result'}")
            routes.append("ship" if res in FIXABLE else "wait" if res in {"PENDING", "EXPECTED"} else "alex")
    if bad:
        return False, Why("not green — " + "; ".join(bad[:5]) + (f" (+{len(bad) - 5})" if len(bad) > 5 else ""),
                          min(routes, key=ROUTES.index))
    if not real:
        return False, ("vacuous green — no checks reported" if not inert else
                       f"vacuous green — {inert} check(s), all skipped/neutral, none ran")
    return True, f"{real} real run(s) green" + (f", {inert} skipped/neutral" if inert else "")


# The ruleset reader lives in rules_lib.py (scope 11 D34), shared with /ship. These wrappers send
# its gh calls through this module's `gh` — the seam the tests replace — at call time.
rules_lib = _load("rules_lib", os.path.join(HERE, "rules_lib.py"))
# The promote GitHub App (scope 11 D64; Alex 74 A) is app_lib.py, shared with /ship's engine.
app_lib = _load("app_lib", os.path.join(HERE, "app_lib.py"))
APP_DIR = app_lib.APP_DIR
CHECK_WAIT, CHECK_POLL = 1800, 20  # the re-wait on an updated head (seconds)


def gh_as(token, *args):
    """gh as the promote App: the token rides only in gh's env (GH_TOKEN wins over the stored
    login), never argv. Tests replace this seam."""
    try:
        p = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=120,
                           env=dict(os.environ, GH_TOKEN=token))
    except (OSError, subprocess.SubprocessError) as e:
        return 127, "", str(e)
    return p.returncode, p.stdout, p.stderr
(CLASSIC_OFF, CLASSIC_CHECKS, CLASSIC_REVIEWS, RULE_KEYS, RULE_CHECKS, RULE_REVIEWS, URLS) = (
    rules_lib.CLASSIC_OFF, rules_lib.CLASSIC_CHECKS, rules_lib.CLASSIC_REVIEWS, rules_lib.RULE_KEYS,
    rules_lib.RULE_CHECKS, rules_lib.RULE_REVIEWS, rules_lib.URLS)
app_binding, typed, off, required_checks = (rules_lib.app_binding, rules_lib.typed, rules_lib.off,
                                            rules_lib.required_checks)
satisfied, entry_ok = rules_lib.satisfied, rules_lib.entry_ok
INERT = rules_lib.INERT  # one definition (11.1-r1-35)


def gh_json(path):
    return rules_lib.gh_json(gh_read, path)


def gh_pages(path, key=None):
    return rules_lib.gh_pages(gh_read, path, key)


def protection(slug, base):
    """rules_lib.protection through this module's gh: (required, outside, '') or (None, None, why)."""
    return rules_lib.protection(gh_read, slug, base)


def reviewer_mode(slug):
    """Who clears a BLOCKED-on-review PR (Alex 74 A): ("app", '') when the promote GitHub App is
    configured and installed for the repo's owner — it approves and the merge runs WITHOUT
    --admin; ("admin", why) when the App is not installed for the owner (404 — ak-devmode
    personal repos) or no App is configured and the owner is a personal account — today's --admin
    allowlist; (None, why) otherwise. A missing App config on an org owner, or an installation
    lookup that fails any other way, refuses: never --admin where the App reviews."""
    owner = slug.split("/", 1)[0]
    try:
        app_lib.load_meta(APP_DIR)
    except app_lib.AppError:
        doc, why = gh_json(f"users/{owner}")
        kind = doc.get("type") if isinstance(doc, dict) else None
        if kind == "User":
            return "admin", f"no promote App configured and {owner} is a personal account"
        return None, (f"no promote App config at {APP_DIR}/app.json (app_id, slug, owner — a setup step) and "
                      f"{owner} is {kind or 'unreadable (' + (why or 'no type') + ')'}; "
                      f"driver-merge {app_lib.NO_ADMIN} where the App reviews")
    try:
        app_lib.installation(APP_DIR, slug, http=app_lib.steady())
    except app_lib.AppError as e:
        if e.status == 404:
            return "admin", f"the promote App is not installed for {owner}"
        return None, f"{e}; driver-merge {app_lib.NO_ADMIN} where the App reviews"
    return "app", ""


def pending(c, rollup=True):
    """A check entry still running (or expected), as opposed to finished and failed."""
    if rollup and c.get("__typename") == "StatusContext":
        return str(c.get("state") or "").upper() in {"PENDING", "EXPECTED"}
    return str(c.get("status") or "").upper() != "COMPLETED"


def required_unmet(slug, req, rollup, head):
    """(unmet, waiting, why) for the base's required (check, app) set on `head`. A required check
    is met when at least one entry exists — for a check bound to an app, a check run FROM that app,
    read from the head's check-runs since the rollup carries no app (10.3-r2-03) — and EVERY entry
    of that name, rollup or check run, any source, is satisfied (Alex 83, 10.3-r3-01). `waiting`:
    every unmet one is absent or still running, none failed. `why` set: unreadable."""
    if not (isinstance(rollup, list) and all(isinstance(c, dict) for c in rollup)):
        return None, False, "the head's check list unreadable"
    runs = []
    if any(app for _, app in req):
        runs, why = gh_pages(f"repos/{slug}/commits/{head}/check-runs?per_page=100", key="check_runs")
        if runs is None or not all(isinstance(r, dict) for r in runs):
            return None, False, (f"the head's check runs unreadable ({why or 'bad entry'}) — a required "
                                 "check's app binding cannot be verified")
    unmet, waiting = [], True
    for ctx, app in sorted(req, key=lambda x: (x[0], x[1] or 0)):
        rolled = [c for c in rollup if (c.get("name") or c.get("context")) == ctx]
        mine = [r for r in runs if r.get("name") == ctx]
        named = [entry_ok(c) for c in rolled] + [entry_ok(r, rollup=False) for r in mine]
        present = (any(entry_ok(r, rollup=False) for r in mine if (r.get("app") or {}).get("id") == app)
                   if app else bool(named))
        if not (present and all(named)):
            unmet.append(f"{ctx} (app {app})" if app else ctx)
            waiting = waiting and all(entry_ok(c) or pending(c) for c in rolled) and \
                all(entry_ok(r, rollup=False) or pending(r, rollup=False) for r in mine)
    return unmet, waiting, ""


def unresolved_threads(slug, n):
    """(open review threads on the PR, '') or (None, why unreadable). Read for a BLOCKED PR."""
    owner, _, name = slug.partition("/")
    rc, out, err = gh_read("api", "graphql", "-F", f"n={n}", "-f", f"o={owner}", "-f", f"r={name}", "-f",
                    "query=query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){pullRequest(number:$n)"
                    "{reviewThreads(first:100){pageInfo{hasNextPage} nodes{isResolved}}}}}")
    if rc:
        return None, first_err(err, rc)
    try:
        t = json.loads(out)["data"]["repository"]["pullRequest"]["reviewThreads"]
        count = sum(1 for x in t["nodes"] if x["isResolved"] is False)
        more = t["pageInfo"]["hasNextPage"]
    except (ValueError, KeyError, TypeError) as e:
        return None, f"unexpected answer ({type(e).__name__})"
    return (None, "none open in the first 100, and there are more") if more and not count else (count, "")


# protection()'s names for a base that wants conversations resolved, or whose pull_request rule it
# could not model (that rule is where the setting lives)
THREADS_REQUIRED = ("required_conversation_resolution", "required_review_thread_resolution", "ruleset pull_request")


def cond_mergeable(state, slug=None, base=None, rollup=None, head=None, review=None, pr=None):
    """(ok, detail, mode). mode is False, "admin" or "app". BLOCKED clears ONLY when GitHub says
    a review approval is missing (reviewDecision REVIEW_REQUIRED) AND every required (check, app)
    of the base (classic protection and rulesets) is satisfied on the head (required_unmet). Then
    reviewer_mode decides who clears it (Alex 74 A, superseding 68 A):
      * "app" — the promote App approves the judged head and the merge runs WITHOUT --admin, so
        GitHub enforces everything else itself (strict up-to-date included: merge updates the
        branch and re-waits the checks); the modelled-shape allowlist is not needed
      * "admin" — the App is not installed for the owner: --admin, and only when the base's
        protection is exactly the modelled shape (Alex 97 allowlist — REVIEW_REQUIRED does not say
        the review is the ONLY thing missing: strict checks, an unresolved conversation or a
        signature rule also hold BLOCKED)
    Review threads are read in every BLOCKED review state. Where the base requires them resolved
    the approval is not the only thing missing: an open one refuses (route ship), and so does an
    unreadable count. Where it does not, they hold nothing up and only show in the detail.
    Any other BLOCKED (reviewDecision APPROVED / none / unreadable) is something this script cannot
    see: refused. Protection, rulesets, the rollup or the check runs unreadable -> refused."""
    if state in MERGE_OK:
        return True, state, False
    if state != "BLOCKED":
        route = {"BEHIND": "ship", "DIRTY": "ship", "UNSTABLE": "checks", "UNKNOWN": "wait"}.get(state, "alex")
        return False, Why(f"mergeStateStatus {state or 'missing'} — not mergeable as is", route), False
    threads, twhy = unresolved_threads(slug, pr) if pr else (None, "no PR number")
    tnote = f"; {threads} unresolved review thread(s)" if threads else f"; review threads unreadable ({twhy})" if twhy else ""
    if review != "REVIEW_REQUIRED":
        return False, Why(f"BLOCKED with reviewDecision {review or 'none'} — something other than a missing "
                          "review approval blocks; no --admin" + tnote,
                          "ship" if review == "CHANGES_REQUESTED" or threads else "checks"), False
    mode, mwhy = reviewer_mode(slug)
    if mode is None:
        return False, f"BLOCKED on a missing review and {mwhy}", False
    req, outside, why = protection(slug, base)
    if req is None:
        return False, f"BLOCKED and {why} — no --admin without the base's protection", False
    if outside and mode == "admin":
        return False, (f"BLOCKED and the base's protection is not the modelled shape: {', '.join(outside[:6])}"
                       " — --admin would bypass it unread; no --admin"), False
    if tnote and any(k in x for x in outside for k in THREADS_REQUIRED):
        return False, Why(f"BLOCKED and {base} requires review threads resolved{tnote}", "ship" if threads else "alex"), False
    unmet, waiting, why = required_unmet(slug, req, rollup, head)
    if why:
        return False, f"BLOCKED and {why}; no --admin", False
    if unmet:
        return False, Why(f"BLOCKED and required check(s) not satisfied on the head: {', '.join(unmet[:6])}"
                          " — missing, pending, failed, not from the bound app, or one entry of that name"
                          " not satisfied; no --admin", "wait" if waiting else "checks"), False
    if mode == "app":
        return True, (f"BLOCKED only on a missing review approval — {len(req)} required check(s) satisfied; "
                      "the promote App approves the head and it merges without --admin (Alex 74 A)" + tnote), "app"
    return True, (f"BLOCKED only on a missing review approval — {len(req)} required check(s) satisfied; "
                  f"merges with --admin when every other condition holds ({mwhy})" + tnote), "admin"


def ensure_commits(repo, n, base_ref, shas):
    """Fetch the PR head and base when they are not local. A failed fetch is not fatal here:
    door.py and the coverage check fail closed on an unresolved sha."""
    missing = [s for s in shas if git(repo, "cat-file", "-e", f"{s}^{{commit}}")[0]]
    if missing:
        fetch(repo, n, base_ref)


def cond_floor(repo, base_oid, head_oid):
    """(ok, detail, hits, range). Fails closed: no merge-base is a one-way result."""
    rc, out, err = git(repo, "merge-base", base_oid, head_oid)
    if rc or not out.strip():
        return False, f"fail-closed: no merge-base for {base_oid[:12]}..{head_oid[:12]} ({first_err(err, rc)})", [], None
    rng = f"{out.strip()}..{head_oid}"
    res = _load("door", os.path.join(HERE, "door.py")).classify(repo, rng)
    if res.get("door") == "two-way":
        return True, res.get("reason", "no floor path touched"), [], rng
    hits = res.get("paths") or []
    shown = ", ".join(f"{h['path']} ({h['pattern']})" for h in hits[:6]) + (f" (+{len(hits) - 6})" if len(hits) > 6 else "")
    return False, f"{res.get('reason')}" + (f": {shown}" if shown else ""), hits, rng


def cond_ci(repo, rng):
    """(ok, detail). merge-base..head touches no CI definition. Fails closed: no range, or a git
    error reading the touched paths, is a CI change for this purpose (Alex merges by hand)."""
    if not rng:
        return False, "fail-closed: no merge-base range to read for CI definitions"
    door = _load("door", os.path.join(HERE, "door.py"))
    try:
        rules = door.compile_rules(CI_DEFINITIONS)
        base, head = door.parse_range(rng)
        paths = door.touched(repo, door.resolve(repo, base), door.resolve(repo, head))
    except door.Failed as e:
        return False, f"fail-closed: CI definitions unreadable ({e})"
    hits = [f"{p} ({t})" for _, p in paths for t, rx in rules if rx.match(p)]
    if hits:
        return False, (f"CI change — Alex reviews and merges by hand: {', '.join(hits[:6])}"
                       + (f" (+{len(hits) - 6})" if len(hits) > 6 else ""))
    return True, "no CI definition touched"


def run_gate(scope, unit, repo, pr_head):
    """verdict-gate.py in --blocking mode, and its JSON verdict must be `pass` with exit 0.
    The gate reads git from a checkout (verify-contracts §3.2.2), so it is bound to `repo`
    with --at, and `repo`'s HEAD must be the PR head: otherwise a lane holding a fix the PR
    lacks would pass for the PR (review adhoc-r3-01).
    Its exit code alone means "reported", not "passed": advisory mode exits 0 on every block
    (10.3-r1-01). So any other verdict — advisory, not-judged, skipped, predates-gate (a unit
    Done before the gate existed has no verdict to merge on), or one this script does not
    know — is no merge."""
    hrc, head, herr = git(repo, "rev-parse", "HEAD")
    if hrc or head.strip() != pr_head:
        return False, (f"the gate's checkout {repo} is at {(head.strip() or '?')[:12]}, not the PR head "
                       f"{pr_head[:12]}: check the PR head out there and run again"), ""
    rc, out, err = sh([sys.executable, VERDICT_GATE, "--scope", scope, "--unit", unit, "--blocking", "--json",
                       "--at", repo])
    line = next((x for x in reversed(out.splitlines()) if x.strip().startswith("{")), "")
    try:
        doc = json.loads(line)
    except ValueError:
        return False, f"verdict-gate.py output unreadable (exit {rc}): {first_err(err, rc)}", ""
    verdict = doc.get("verdict") if isinstance(doc, dict) else None
    if rc != 0 or verdict != "pass":
        return False, f"verdict-gate.py --blocking: {verdict or 'no verdict'} (exit {rc}) — only `pass` merges", ""
    return True, "gate pass", doc.get("marker") or ""


def cond_verdict(repo, scope, unit, pr_base, pr_head, quick=False):
    """(ok, detail, degraded label or '', gate marker). `quick` (--quick-fix): a PR with no scope
    has no finish table, so the verify gate has nothing to read and is skipped; the review half
    (SHIP, saw the head, covers every commit) is unchanged. Refused where a table exists."""
    if quick and os.path.exists(os.path.join(scope, "finish-conditions.md")):
        return False, "--quick-fix refused: this scope has a finish-conditions.md, so its verify gate applies", "", ""
    rv = _load("review_py", REVIEW_PY)
    log = os.path.join(scope, "artifacts", f"review-{unit}.jsonl")
    if not os.path.exists(log):
        return False, f"no review log for {unit} ({log})", "", ""
    try:
        recs = rv.vl.read_jsonl(log)
    except rv.vl.ContractError as e:
        return False, f"review log malformed: {str(e.msg).splitlines()[0][:160]}", "", ""
    key = rv.repo_key(rv.main_worktree(repo))
    mine = [(i, r) for i, r in enumerate(recs)
            if r.get("record") == "review" and key in (r.get("range") or {})]
    if not mine:
        return False, f"no review of {key} in unit {unit}", "", ""
    at, last = mine[-1]
    reviewer = str(last.get("reviewer") or "")
    if not reviewer or reviewer.startswith("none"):
        return False, f"review {last.get('review_id')} had no reviewer ({reviewer or 'unrecorded'})", "", ""
    verdict = str(last.get("verdict") or "").strip()
    accepted = any(r.get("record") == "acceptance" and str(r.get("by") or "").strip() for r in recs[at + 1:])
    if verdict == "SHIP":
        how = "SHIP"
    elif accepted:
        how = f"{verdict or 'no verdict'}, accepted"
    else:
        return False, f"review {last.get('review_id')} is {verdict or 'unrecorded'} and not accepted", "", ""
    seen = str((last.get("shas") or {}).get("head") or "")
    ok, cover = covered(repo, seen, pr_head, last.get("review_id"))
    if not ok:
        return False, cover, "", ""
    uncovered, why = unreviewed(repo, key, [r for _, r in mine], pr_base, pr_head)
    if why:
        return False, why, "", ""
    if uncovered:
        return False, Why(f"unreviewed commits: {len(uncovered)} in merge-base..{pr_head[:12]} sit in no review of "
                          f"{key} in unit {unit}: {', '.join(c[:12] for c in uncovered[:6])}"
                          + (f" (+{len(uncovered) - 6})" if len(uncovered) > 6 else ""), "review"), "", ""
    degraded = "" if reviewer.startswith("codex ") else reviewer.split()[0]
    gok, gdetail, marker = (True, "quick fix: no finish table, verify gate n/a", "") if quick else \
        run_gate(scope, unit, repo, pr_head)
    if not gok:
        return False, gdetail, "", ""
    detail = f"{last.get('review_id')} {how}{cover}; {gdetail}" + (f" · degraded review: {degraded}" if degraded else "")
    return True, detail, degraded, marker


def rev_list(repo, rng):
    rc, out, err = git(repo, "rev-list", rng, "--")
    return (out.split(), "") if not rc else (None, first_err(err, rc))


def commit_paths(repo, c):
    """Paths a commit changes against its first parent (all of them for a root commit), or None."""
    rc, out, _ = git(repo, "rev-list", "--parents", "-n", "1", c)
    if rc or not out.split():
        return None
    parents = out.split()[1:]
    args = ["diff", "--name-only", "--no-renames", parents[0], c, "--"] if parents else \
        ["diff-tree", "--root", "-r", "--name-only", "--no-commit-id", "--no-renames", c]
    rc, out, _ = git(repo, *args)
    return None if rc else [p for p in out.splitlines() if p]


def unreviewed(repo, key, reviews, base_oid, head):
    """(uncovered shas, '') or ([], why it could not be decided). Every commit of the PR
    (merge-base..head) must sit inside some review record's base..head for this repo; a commit
    touching plans/ only is bookkeeping and exempt. An empty commit, or one whose paths
    cannot be read, is not exempt. Any git failure or unparseable review range refuses."""
    rc, mb, err = git(repo, "merge-base", base_oid, head)
    if rc or not mb.strip():
        return [], f"coverage: no merge-base for {base_oid[:12]}..{head[:12]} ({first_err(err, rc)})"
    pr, why = rev_list(repo, f"{mb.strip()}..{head}")
    if pr is None:
        return [], f"coverage: git rev-list of the PR failed ({why})"
    seen = set()
    for r in reviews:
        rng = str((r.get("range") or {}).get(key) or "")
        if not re.fullmatch(r"[0-9a-fA-F]{7,64}\.\.[0-9a-fA-F]{7,64}", rng):
            return [], f"coverage: review {r.get('review_id')} range {rng!r} is not base..head"
        shas, why = rev_list(repo, rng)
        if shas is None:
            return [], f"coverage: review {r.get('review_id')} range {rng} unresolvable ({why})"
        seen.update(shas)
    out = []
    for c in pr:
        if c in seen:
            continue
        paths = commit_paths(repo, c)
        if not paths or any(not p.startswith("plans/") for p in paths):
            out.append(c)
    return out, ""


def covered(repo, seen, head, rid):
    """The review saw the PR head, or the commits after it touch plans/ only (bookkeeping)."""
    if not seen:
        return False, f"review {rid} recorded no head sha"
    rc1, a, _ = git(repo, "rev-parse", "--verify", "--quiet", f"{seen}^{{commit}}")
    rc2, b, _ = git(repo, "rev-parse", "--verify", "--quiet", f"{head}^{{commit}}")
    if rc1 or rc2:
        return False, f"cannot resolve review head {seen[:12]} / PR head {head[:12]} locally"
    a, b = a.strip(), b.strip()
    if a == b:
        return True, ""
    if git(repo, "merge-base", "--is-ancestor", a, b)[0]:
        return False, Why(f"PR head {b[:12]} does not contain review {rid}'s head {a[:12]} — review the PR head",
                          "review")
    rc, out, err = git(repo, "diff", "--name-only", "--no-renames", a, b, "--")
    if rc:
        return False, f"git diff {a[:12]}..{b[:12]} failed: {first_err(err, rc)}"
    code = [p for p in out.splitlines() if p and not p.startswith("plans/")]
    if code:
        return False, Why(f"PR head {b[:12]} has commits past review {rid} ({a[:12]}) touching "
                          f"{', '.join(code[:4])} — review them first", "review")
    return True, f" (+ plans/-only commits past {a[:12]})"


# ---------- packet / event ---------------------------------------------------------

def emit_packet(repo, unit, label, failed, hits, rng, head, title=None, options=None, kind="merge",
                context=None):
    """Write the refusal packet. Its id must change whenever the case does, or packet.py `new
    --id` re-sends the OLD card (10.3-r3-03): it carries the kind (`merge-elsewhere` is keyed on
    the merge commit that landed, passed as `head`), the head, the door and the failed condition
    names. Those lead the id because stable_id cuts at 64 chars and a long owner/repo label
    would otherwise cut them off; the label goes last. A new id for a kind + head + label that
    already has an open card marks that card stale (supersede, 10.3-r4-06); a case whose card
    supersede already made stale (pending -> UNSTABLE -> pending) bumps a generation into the
    id, or the re-send would revive nothing and leave no open card."""
    one_way = bool(hits) or any(name == "floor" for name, _ in failed)
    door = "one-way" if one_way else "two-way"
    names, dirs = "+".join(sorted({n for n, _ in failed})), outbox_dirs(repo)
    stable_id = _load("packet_emit", os.path.join(HERE, "packet_emit.py")).stable_id
    for gen in range(32):  # a case that comes back after supersede made its card stale gets a new id
        conds = hashlib.sha1((names + (f"#{gen}" if gen else "")).encode()).hexdigest()[:6]
        pid = stable_id(kind, head[:12], door, conds, label.replace("/", "-").replace("#", "-"))
        if packet_status(dirs, pid) != "stale":
            break
    # floor paths first: a one-way card rests on them, so a cut never drops them before the detail
    body = "\n".join([f"driver-merge.py on {label}:"]
                     + [f"- floor path: {h['path']} ({h['pattern']}, {h['change']})" for h in hits]
                     + [f"- {n}: {d}" for n, d in failed])
    if len(body) > 4000:
        body = body[:4000 - len("\n… (truncated)")] + "\n… (truncated)"
    ci = any(name == "ci" for name, _ in failed)
    # Cards v2 (10.4 cards lane): title = the question, short context, option label + one-line why,
    # the per-condition detail goes to evidence (collapsed on the card).
    options = options or ([("Merge it by hand after review", "You review the floor change and merge it yourself."),
                           ("Rework the PR off the floor", "The lane moves the change off the floor path; the driver re-runs.")]
                          if one_way else
                          [("Merge it by hand after review", "You review the CI change and merge it yourself."),
                           ("Driver fixes the rest, re-runs", "Other failed conditions get fixed first; the CI change still needs you.")]
                          if ci else
                          [("Driver fixes it and re-runs", "The driver fixes the failed condition and re-runs driver-merge."),
                           ("Merge it by hand", "You merge it yourself now.")])
    # question first, label last: a clip at 100 chars cuts the label, never the question
    title = title or (f"Merge by hand? It touches a floor path: {label}" if one_way
                      else f"Merge by hand? It edits CI: {label}" if ci
                      else f"Fix and re-run, or merge by hand? Not merged: {label}")
    context = context or (f"driver-merge did not merge {label}. Failed: " + ", ".join(n for n, _ in failed) + ".")
    clip = lambda s, n: s if len(s) <= n else s[:n - 1] + "…"
    cmd = [sys.executable, PACKET, "new", "--door", door, "--type", "generic", "--title",
           clip(title, 100), "--unit", unit, "--recommended", "1",
           "--context", clip(context, 400), "--evidence", body, "--id", pid, "--driver"]
    for lbl, why in options:
        cmd += ["--option", f"{lbl}::{why}"]
    if one_way and rng:
        cmd += ["--range", rng]
    rc, out, err = sh(cmd, cwd=repo, timeout=60)
    first = next((x for x in out.splitlines() if x.startswith("PACKET ")), "")
    if rc or not first:
        print(f"driver-merge: warning: refusal packet not written ({first_err(err, rc)})", file=sys.stderr)
        return None
    print(out.rstrip())
    pid = first.split()[1]
    supersede(repo, kind, head, label, pid)
    return pid


def outbox_dirs(repo):
    """Where packet.py writes for `repo`: $PACKET_OUTBOX, else <toplevel>/.decision-queue/outbox."""
    rc, top, _ = sh(["git", "-C", repo, "rev-parse", "--show-toplevel"], timeout=30)
    return [d for d in (os.environ.get("PACKET_OUTBOX"),
                        os.path.join(top.strip(), ".decision-queue", "outbox") if rc == 0 else None) if d]


def packet_status(dirs, pid):
    """The outbox status of `pid` — None when absent, 'unreadable' when its state cannot be read."""
    for d in dirs:
        if os.path.exists(os.path.join(d, f"{pid}.json")):
            try:
                with open(os.path.join(d, f"{pid}.state.json"), encoding="utf-8") as fh:
                    return json.load(fh).get("status")
            except (OSError, ValueError, AttributeError):
                return "unreadable"
    return None


def supersede(repo, kind, head, label, pid):
    """Mark stale every OPEN outbox packet for the same kind + head + label under another id
    (10.3-r4-06): a new failure set on the same head mints a new card, and the earlier one is
    superseded, not a second open card for one PR. Matched on the id's `pk-<kind>-<head12>-`
    prefix and the evidence's first line `driver-merge.py on <label>:` (the title is clipped at
    100 chars and the id at 64, so neither holds the whole label).
    Fail-open on purpose, warned on stderr: marking stale discards a pending decision, so an
    unreadable outbox, packet or a failed `stale` leaves the earlier card open — an extra card
    is the safe failure, a wrongly closed one is not."""
    d = next((x for x in outbox_dirs(repo) if os.path.exists(os.path.join(x, f"{pid}.json"))), None)
    if d is None:
        print(f"driver-merge: warning: outbox of {pid} not found; earlier cards not superseded", file=sys.stderr)
        return
    prefix = f"pk-{kind}-{head[:12]}-"
    for f in sorted(os.listdir(d)):
        old = f[:-len(".json")]
        if not (f.startswith(prefix) and f.endswith(".json")) or f.endswith(".state.json") or old == pid:
            continue
        try:
            with open(os.path.join(d, f), encoding="utf-8") as fh:
                doc = json.load(fh)
            with open(os.path.join(d, f"{old}.state.json"), encoding="utf-8") as fh:
                status = json.load(fh).get("status")
        except (OSError, ValueError, AttributeError) as e:
            print(f"driver-merge: warning: {old} unreadable ({e}); not superseded", file=sys.stderr)
            continue
        # evidence's first line is the only marker: no title is ever `driver-merge.py on <label>:`
        first = str(doc.get("evidence") or "").split("\n", 1)[0]
        if status != "open" or first != f"driver-merge.py on {label}:":
            continue
        src, out, err = sh([sys.executable, PACKET, "stale", old, "--force", "--reason", f"superseded by {pid}",
                            "--outbox", d, "--driver"], cwd=repo, timeout=60)
        print(out.rstrip() if src == 0 else
              f"driver-merge: warning: {old} not marked stale ({first_err(err, src)})", file=sys.stdout if src == 0 else sys.stderr)


def log_merge(scope, unit, rec):
    """Append the merge to merges-<unit>.jsonl beside the scope's other evidence, for phase-report.py
    (scope 10.5). It names a repo, so a scope folder that is not private gets only merges of its own
    repo; another repo's needs the scope's declared home (contract §7.4). The merge already landed: a
    failed or refused write is a warning, never a refusal of the merge. The line may be added by hand
    only where this would have written it, so a refused place is never named for that."""
    try:
        path = vl.evidence_file(scope, f"merges-{unit}.jsonl")
        top, own = vl.destination(path)
        why = top and vl.not_private(top, own)
        why = f"{path} is {why}, and the merge is another repo's" if why and own != rec["slug"].lower() else None
    except (OSError, vl.ContractError) as e:
        why = str(e)
    if why:
        print(f"driver-merge: MERGE-UNLOGGED {rec['slug']}#{rec['pr']} {rec['sha']} — merged, but not written: "
              f"{why}\nDeclare or repair the scope's private evidence home (verify-contracts.md §7.4). Never "
              "re-merge, and never add this merge to a public folder", file=sys.stderr)
        return
    try:
        vl.append_verified(path, [rec])  # written, then read back (ARCHITECTURE §3.9)
    except (OSError, vl.ContractError) as e:
        print(f"driver-merge: MERGE-UNLOGGED {rec['slug']}#{rec['pr']} {rec['sha']} — merged, but {path} "
              f"did not read back ({str(e).splitlines()[0]}); add this line to it by hand, never re-merge: "
              f"{json.dumps(rec)}", file=sys.stderr)


def post_event(repo, body):
    rc, out, err = sh([sys.executable, PACKET, "event", "--kind", "merged", "--body", body, "--driver"],
                      cwd=repo, timeout=60)
    if rc or not out.startswith("EVENT "):
        print(f"driver-merge: merged, but the `merged` event was not written ({first_err(err, rc)})",
              file=sys.stderr)
        return False
    print(out.rstrip())
    return True


# ---------- main --------------------------------------------------------------------

def evaluate(a):
    """[(name, ok, detail)], plus the facts merge needs. Raises Refuse when the PR cannot be read."""
    slug, name = repo_slug(a.repo)
    doc = pr_view_settled(slug, a.pr)
    base, base_oid, head_oid = doc.get("baseRefName"), doc.get("baseRefOid"), doc.get("headRefOid")
    if not (isinstance(base, str) and isinstance(base_oid, str) and isinstance(head_oid, str) and head_oid):
        raise Refuse(f"gh pr view {slug}#{a.pr}: base/head refs missing")
    pk = _load("packet", PACKET)
    rows = [("driver",) + cond_driver(a, pk)]
    rows.append(("pr",) + cond_pr(doc))
    rows.append(("base",) + cond_base(name, base))
    rows.append(("checks",) + cond_checks(doc.get("statusCheckRollup")))
    ensure_commits(a.repo, a.pr, base, (base_oid, head_oid))
    vok, vdetail, degraded, marker = cond_verdict(a.repo, a.scope, a.unit, base_oid, head_oid, a.quick_fix)
    rows.append(("verdict", vok, vdetail))
    fok, fdetail, hits, rng = cond_floor(a.repo, base_oid, head_oid)
    rows.append(("floor", fok, fdetail))
    rows.append(("ci",) + cond_ci(a.repo, rng))
    mok, mdetail, mode = cond_mergeable(doc.get("mergeStateStatus"), slug, base, doc.get("statusCheckRollup"),
                                         head_oid, doc.get("reviewDecision"), a.pr)
    rows.append(("mergeable", mok, mdetail))
    facts = {"slug": slug, "label": f"{slug}#{a.pr}", "base": base, "head": head_oid, "admin": mode == "admin",
             "app": mode == "app", "pr": a.pr, "updated": "",
             "degraded": degraded, "marker": marker, "hits": hits, "range": rng}
    return rows, facts


def update_result(repo, slug, n, base, judged, head):
    """11.1-efix item 1 / 11.1-gfix item 1 — is `head` update-branch's own result for `judged`?
    (ok, why). Only a merge commit whose first parent is the judged head, whose second parent is
    the base tip (or an ancestor of it, both read from the API), and whose TREE is exactly the
    tree of merging the judged head with that second parent — computed locally with
    `git merge-tree --write-tree` after fetching what is missing. Comparing filenames let an extra
    edit inside a base-modified file through (verify run 3). A conflict, a fetch failure or any
    other tree refuses: that head carries content no gate judged."""
    c, why = gh_json(f"repos/{slug}/commits/{head}")
    parents = [p.get("sha") for p in (c or {}).get("parents") or [] if isinstance(p, dict)] \
        if isinstance(c, dict) else None
    if parents is None:
        return False, f"its parents are unreadable ({why or 'no parents'})"
    if len(parents) != 2 or parents[0] != judged:
        return False, "not a merge of the judged head"
    side = parents[1]
    b, why = gh_json(f"repos/{slug}/branches/{base}")
    tip = ((b or {}).get("commit") or {}).get("sha") if isinstance(b, dict) else None
    if not isinstance(tip, str) or not tip:
        return False, f"the {base} tip is unreadable ({why or 'no commit'})"
    if side != tip:
        cmp, why = gh_json(f"repos/{slug}/compare/{side}...{tip}")
        if not (isinstance(cmp, dict) and cmp.get("status") in ("ahead", "identical") and cmp.get("behind_by") == 0):
            return False, f"its second parent {str(side)[:12]} is not on {base}" + (f" ({why})" if why else "")

    def missing():
        return [s for s in (judged, side, head) if git(repo, "cat-file", "-e", f"{s}^{{commit}}")[0]]
    if missing():
        rc, _, err = fetch(repo, n, base)
        if rc:
            return False, f"its commits could not be fetched ({first_err(err, rc)})"
        if missing():
            return False, f"{', '.join(s[:12] for s in missing())} not fetchable"
    rc, out, err = git(repo, "merge-tree", "--write-tree", judged, side)
    if rc == 1:
        return False, f"merging the judged head with {side[:12]} conflicts — its resolution was never judged"
    want = out.split()[0] if not rc and out.split() else ""
    if not want:
        return False, f"the merge of the judged head with {side[:12]} is uncomputable ({first_err(err, rc)})"
    rc, out, err = git(repo, "rev-parse", "--verify", "--quiet", f"{head}^{{tree}}")
    if rc or out.strip() != want:
        return False, f"its content is not the merge of the judged head with {base} {side[:12]}"
    return True, ""


def app_clear(a, facts):
    """Alex 74 A — clear a BLOCKED-on-review PR without --admin. (ok, why). The promote App
    approves the judged head (app_lib.approve_pinned: head read before and after posting
    commit_id=head). If the base moved (compare behind_by > 0 — develop requires up-to-date on every
    Kalpa repo and pmg-chatwoot) the branch is updated (expected_head_sha pins it to the judged head)
    and every required check is re-waited on the NEW head (required_unmet; a failed one refuses at
    once, CHECK_WAIT bounds the rest). facts["head"] becomes the head the merge pins. An approval
    GitHub dismisses on the update (dismiss_stale_reviews) leaves the merge blocked: the read-back
    reports it, never --admin. The new head must be the update's own result (update_result):
    any other movement refuses at once — the gates judged only `judged` (11.1-efix item 1)."""
    slug, n, judged = facts["slug"], a.pr, facts["head"]
    try:
        token = app_lib.reviewer_token(APP_DIR, slug, http=app_lib.steady())
        bot = app_lib.bot_login(APP_DIR)  # before posting: a lost approval is recognised by it
    except app_lib.AppError as e:
        return False, f"{e}; driver-merge {app_lib.NO_ADMIN}"

    def head_of():
        try:
            return pr_view(slug, n, "headRefOid").get("headRefOid")
        except Refuse:
            return None

    unread = []

    def approved():
        rc, out, err = gh_read(*app_lib.approvals_args(slug, n, judged, bot))
        if rc:
            unread.append(f"; its reviews unreadable ({first_err(err, rc)})")
        return None if rc else bool(out.strip())

    def post(args):
        r, landed = rules_lib.reobserving(lambda: gh_as(token, *args), approved)
        return (0, "", "") if landed else r
    ok, why = app_lib.approve_pinned(post, head_of, slug, n, token, judged,
                                     body="driver-merge: the gate judged this head; review-only approval (Alex 74 A)")
    if not ok:
        return False, f"promote App approval: {why}{''.join(unread[-1:])}"
    cmp, why = gh_json(f"repos/{slug}/compare/{facts['base']}...{judged}")
    if not (isinstance(cmp, dict) and isinstance(cmp.get("behind_by"), int)):
        return False, f"approved, but whether {facts['base']} moved is unreadable ({why or 'no behind_by'})"
    if cmp["behind_by"] == 0:
        return True, ""

    def moved():
        head = head_of()
        return head != judged if head else None
    (rc, _, err), landed = rules_lib.reobserving(  # a repeat is pinned to the judged head
        lambda: gh("api", "-X", "PUT", f"repos/{slug}/pulls/{n}/update-branch", "-f", f"expected_head_sha={judged}"),
        moved)
    if rc and not landed:
        return False, f"approved, but update-branch failed: {first_err(err, rc)}"
    req, _, why = protection(slug, facts["base"])
    if req is None:
        return False, f"branch updated, but {why}"
    deadline, proven = time.time() + CHECK_WAIT, None
    while True:
        try:
            doc = pr_view(slug, n, "headRefOid,statusCheckRollup")
        except Refuse as e:
            return False, f"branch updated, but the PR is unreadable: {e}"
        head = doc.get("headRefOid")
        if isinstance(head, str) and head and head != judged:
            if head != proven:
                ok, why = update_result(a.repo, slug, n, facts["base"], judged, head)
                if not ok:
                    return False, Why(f"head moved to {head[:12]} after the gate judged {judged[:12]} — "
                                      f"re-run driver-merge ({why})", "review")
                proven = head
            unmet, waiting, why = required_unmet(slug, req, doc.get("statusCheckRollup"), head)
            if why:
                return False, f"{why} on the updated head {head[:12]}"
            if not unmet:
                facts["head"] = facts["updated"] = head
                return True, ""
            if not waiting:
                return False, Why(f"required check(s) not satisfied on the updated head {head[:12]}: "
                                  f"{', '.join(unmet[:6])}", "ship")
        if time.time() >= deadline:
            return False, Why("branch updated, but the required checks did not finish on the new head within "
                              f"{CHECK_WAIT}s", "wait")
        time.sleep(CHECK_POLL)


def merge(a, facts):
    """(sha or None, why-not, flag, elsewhere). The read-back decides, not gh's exit code: gh can
    exit non-zero after GitHub merged (a dropped connection after the mutation, a post-merge
    step) — that is the merged path with the gh error flagged (10.3-r1-06). It is THIS merge only
    when the read-back headRefOid is the head every condition checked: a failed gh can also mean
    the head moved and someone else merged it there (10.3-r2-02). MERGED at another or an
    unreadable head is `elsewhere` (no `merged` event); unreadable or not MERGED with a merge
    commit is not merged, whatever gh said."""
    if facts["app"]:
        ok, why = app_clear(a, facts)
        if not ok:
            return None, why, "", ""
    cmd = ["pr", "merge", str(a.pr), "-R", facts["slug"], f"--{a.method}", "--match-head-commit", facts["head"]]
    if facts["admin"]:
        cmd.append("--admin")

    def merged():
        try:
            return pr_view(facts["slug"], a.pr, "state,mergeCommit,headRefOid").get("state") == "MERGED"
        except Refuse:
            return None
    (rc, _, err), _ = rules_lib.reobserving(lambda: gh(*cmd), merged)  # the read-back below decides
    gh_err = f"gh pr merge failed: {first_err(err, rc)}" if rc else ""
    try:
        back = pr_view(facts["slug"], a.pr, "state,mergeCommit,headRefOid")
    except Refuse as e:
        return None, (gh_err + "; " if gh_err else "") + f"merge not read back: {e}", "", ""
    sha = (back.get("mergeCommit") or {}).get("oid") if isinstance(back.get("mergeCommit"), dict) else None
    if back.get("state") != "MERGED" or not sha:
        return None, (gh_err or f"gh pr merge exited 0 but the PR reads back {back.get('state')}"
                      f" (merge commit {sha or 'none'})"), "", ""
    at = back.get("headRefOid")
    if at != facts["head"]:
        at = at[:12] if isinstance(at, str) and at else "an unreadable head"
        return None, (f"{facts['label']} reads back MERGED as {sha} at {at}, not the checked head "
                      f"{facts['head'][:12]} — not this run's merge" + (f" ({gh_err})" if gh_err else "")), "", sha
    return sha, "", (f"⚠ {gh_err} — read back MERGED" if gh_err else ""), ""


def arg_parser():
    ap = argparse.ArgumentParser(prog="driver-merge.py")
    ap.add_argument("cmd", choices=["check", "merge"])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--pr", required=True, type=int)
    ap.add_argument("--scope", required=True)
    ap.add_argument("--unit", required=True)
    ap.add_argument("--driver", action="store_true")
    ap.add_argument("--quick-fix", action="store_true",
                    help="a PR with no scope: review still required, the verify gate is skipped")
    ap.add_argument("--handoff", action="store_true",
                    help="merge: write a packet only when the route is `alex`; the caller acts on ship/wait/review")
    ap.add_argument("--method", choices=["squash", "merge", "rebase"])  # no default (11.1-gfix item 2)
    return ap


def main(argv):
    try:
        a = arg_parser().parse_args(argv)
    except SystemExit as e:
        return EXIT_USAGE if e.code else EXIT_OK
    if a.driver and not a.method:
        print("driver-merge: refused — --driver needs an explicit --method squash|merge|rebase "
              "(no default: a silent squash drops the PR's history)")
        return EXIT_USAGE
    a.repo = os.path.abspath(os.path.expanduser(a.repo))
    pk = _load("packet", PACKET)
    dok, ddetail = cond_driver(a, pk)
    if a.cmd == "merge" and not dok:
        print(f"driver-merge: refused — merge is driver-only: {ddetail}")
        return EXIT_REFUSED
    try:
        rows, facts = evaluate(a)
    except Refuse as e:
        print(f"driver-merge: {a.cmd} #{a.pr}: could not evaluate — {e}")
        print("verdict: REFUSED (fail-closed)")
        print(f"next: alex — could not evaluate: {e}")
        if a.cmd == "merge":
            emit_packet(a.repo, a.unit, f"{os.path.basename(a.repo)}#{a.pr}", [("evaluate", str(e))],
                        [], None, "unread")
            print("NOT MERGED")
        return EXIT_REFUSED
    print(f"driver-merge {a.cmd}: {facts['label']} -> {facts['base']} @ {facts['head'][:12]}")
    for name, ok, detail in rows:
        print(f"  [{'ok' if ok else 'FAIL'}] {name}: {detail}")
    failed = [(n, d) for n, ok, d in rows if not ok]
    flags = ([f"degraded review: {facts['degraded']}"] if facts["degraded"] else []) + \
        (["admin: branch protection"] if facts["admin"] and not failed else []) + \
        (["promote App approval (no --admin)"] if facts["app"] and not failed else []) + ([facts["marker"]] if facts["marker"] else [])
    print(f"verdict: {'ELIGIBLE' if not failed else f'REFUSED ({len(failed)} failed)'}"
          + "".join(f" · {f}" for f in flags))
    if a.cmd == "check":
        print("next: " + (" — ".join(next_step(failed)) if failed else "merge"))
        return EXIT_REFUSED if failed else EXIT_OK
    if not failed:
        sha, why, gh_flag, elsewhere = merge(a, facts)
        if elsewhere:
            print(f"MERGED-ELSEWHERE {facts['label']} {elsewhere} — {why}; no `merged` event")
            emit_packet(a.repo, a.unit, facts["label"], [("merge", why)], [], None, elsewhere,
                        title=f"Keep a merge past the checked head? {facts['label']}",
                        context=f"{facts['label']} was merged at {elsewhere}, past the head the gate checked: {why}",
                        options=[("Review the unchecked commits", "You read what merged past the checked head and keep it."),
                                 ("Revert and re-run the unit", "The merge is reverted and the unit goes through the gate again.")],
                        kind="merge-elsewhere")
            return EXIT_REFUSED
        if sha:
            flags += [gh_flag] if gh_flag else []
            flags += [f"branch updated to {facts['updated'][:12]}"] if facts["updated"] else []
            print(f"MERGED {facts['label']} {sha}" + (f" · {gh_flag}" if gh_flag else ""))
            body = f"repo={facts['slug']} pr={a.pr} base={facts['base']} sha={sha}" + "".join(f" · {f}" for f in flags)
            log_merge(a.scope, a.unit, {"ts": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                                        "slug": facts["slug"], "pr": a.pr, "base": facts["base"], "sha": sha,
                                        "flags": flags})
            return EXIT_OK if post_event(a.repo, body) else EXIT_NO_EVENT
        failed = [("merge", why)]
        print(f"  [FAIL] merge: {why}")
    route, reason = next_step(failed)
    print(f"next: {route} — {reason}")
    if route == "alex" or not a.handoff:
        emit_packet(a.repo, a.unit, facts["label"], failed, facts["hits"], facts["range"], facts["head"])
    print("NOT MERGED — " + "; ".join(f"{n}: {d}" for n, d in failed))
    return EXIT_REFUSED


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
