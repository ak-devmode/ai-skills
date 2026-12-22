"""rules_lib.py — read a branch's protection + rulesets into the modelled shape. Not a CLI.

Approach (scope 11 D34): extracted from driver-merge.py so driver-merge's `--admin` rule and
/ship's gating floor and `--admin` decision read GitHub's rules through one reader. Every gh
call goes through the `gh` callable the caller passes — `gh(*args) -> (rc, stdout, stderr)` —
so each caller keeps its own seam (driver-merge's tests replace `driver-merge.gh`; ship's
tests hand in a fake). Pure reads; nothing here merges, and unreadable is never "nothing
required".
"""
import json
import re
import time
import urllib.parse

INERT = {"SKIPPED", "NEUTRAL"}

# Credentials git and gh echo: a URL's userinfo (`://user:pass@`) and GitHub token shapes. The
# one sanitizer for rules_lib, driver-merge and /ship (11.1-r1-19, r3-01).
SECRET = re.compile(r"(?<=://)[^/@\s]+@|\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")


def redact(text):
    return SECRET.sub(lambda m: "***@" if m.group(0).endswith("@") else "***", text)


def first_err(err, rc):
    """The last non-blank stderr line, redacted, THEN clipped to 200: clipping first can cut a
    credential's closing `@` and leave the secret readable (11.1-r3-01)."""
    return redact(next((x.strip() for x in reversed((err or "").splitlines()) if x.strip()), f"exit {rc}"))[:200]


# ---------------------------------------------------------------- transport errors (11.2-fix1)

RETRY_DELAYS = (2, 5, 15)  # seconds before each retry of a call the network lost
_TRANSPORT = re.compile(
    r"time(?:d )?-?out|tls: |deadline exceeded|connection (?:was )?(?:reset|refused|closed|aborted)|broken pipe|\bEOF\b"
    r"|no such host|could not resolve|temporary failure in name resolution|network is unreachable|no route to host"
    r"|error connecting to|could not connect to the endpoint|(?:HTTP|status code:?) 5\d\d\b"
    r"|\((?:5\d\d|InternalServerError|ServiceUnavailable(?:Exception)?)\)", re.I)


def transport(rc, err):
    """Did a failed gh/aws/git call die in transport (or on a 5xx)? A 4xx is an answer, never
    retried. rc 127 is `sh`'s own: a hang past its limit counts, a command that never started
    does not — and its text quotes the arguments, so only its ending is read."""
    if rc == 0:
        return False
    if rc == 127:
        return bool(re.search(r"timed out after [\d.]+ seconds$", err or ""))
    return not re.search(r"HTTP 4\d\d\b", err or "") and bool(_TRANSPORT.search(err or ""))


def retrying(call, lost):
    """call(), repeated after each RETRY_DELAYS while lost(result). Only for calls safe to repeat."""
    r = call()
    for delay in RETRY_DELAYS:
        if not lost(r):
            break
        time.sleep(delay)
        r = call()
    return r


def reobserving(call, landed):
    """A mutation over a network that loses answers: call() -> (rc, out, err), run once. After a
    transport error landed() reads the target back, and only a plain False (it did not take effect)
    repeats the call after the next RETRY_DELAYS; None (unreadable) never does. A repeat that is
    refused is read back too: the lost try can land late. (last result, True when landed() saw it)."""
    for delay in (*RETRY_DELAYS, None):
        r = call()
        lost = transport(r[0], r[2])
        if not r[0] or not lost and delay == RETRY_DELAYS[0]:
            return r, False
        seen = landed()
        if seen or not lost or seen is None or delay is None:
            return r, bool(seen)
        time.sleep(delay)


def gh_json(gh, path):
    rc, out, err = gh("api", path)
    if rc:
        return None, first_err(err, rc)
    try:
        return json.loads(out), ""
    except ValueError:
        return None, "output is not JSON"


def gh_pages(gh, path, key=None):
    """Every item of a paginated list endpoint (10.3-r2-06): `--paginate --slurp` wraps each page
    in an outer array. (items, '') or (None, why). Incomplete is unreadable: a gh error mid-way,
    or any page that is not a list (or, with `key`, an object carrying a list under it)."""
    rc, out, err = gh("api", "--paginate", "--slurp", path)
    if rc:
        return None, first_err(err, rc)
    try:
        pages = json.loads(out)
    except ValueError:
        return None, "output is not JSON"
    if not isinstance(pages, list) or not pages:
        return None, "no pages read"
    items = []
    for i, page in enumerate(pages):
        page = page.get(key) if key and isinstance(page, dict) else page
        if not isinstance(page, list):
            return None, f"page {i + 1} of {len(pages)} unreadable — read incomplete"
        items += page
    return items, ""


def app_binding(v):
    """A required check's app binding: None = any source (unset, null, or -1, GitHub's explicit
    "any app"), an int = only that GitHub App's check run counts. Anything else is unreadable."""
    if v is None or v == -1:
        return None, True
    return (v, True) if isinstance(v, int) and not isinstance(v, bool) and v > 0 else (None, False)


# --admin ALLOWLIST (Alex 97, replaces the 10.3-r4-01 denylist): --admin passes only when the
# base's protection is exactly the modelled shape — required checks (not strict) + required
# reviews, every other classic setting off or absent, and any ruleset rule exactly a
# non-strict required_status_checks rule or a pull_request rule without thread resolution.
# Every key at every level is named here with the value it must have; an unknown key, an
# unexpected value or a malformed shape is outside the shape and refuses --admin. Nothing is
# inferred from a key's name: a setting GitHub adds tomorrow refuses until it is modelled.
#
# Classic settings that must be off: absent, null, or {"enabled": false} (+ url).
CLASSIC_OFF = {"required_signatures", "enforce_admins", "required_linear_history", "allow_force_pushes",
               "allow_deletions", "block_creations", "required_conversation_resolution", "lock_branch",
               "allow_fork_syncing", "required_deployments", "restrictions"}
URLS = {"url", "contexts_url"}
# required_status_checks: strict (require the head up to date with the base) is a requirement
# --admin would bypass unread (10.3-r6-01), so it must be present and false
CLASSIC_CHECKS = {"strict", "contexts", "checks"} | URLS
# required_pull_request_reviews: every key is part of the one requirement --admin is for (the
# missing approval), so any well-typed value passes; the value types are the modelled part
CLASSIC_REVIEWS = {"url": str, "dismiss_stale_reviews": bool, "require_code_owner_reviews": bool,
                   "require_last_push_approval": bool, "required_approving_review_count": int,
                   "dismissal_restrictions": dict, "bypass_pull_request_allowances": dict}
RULE_KEYS = {"type", "parameters", "ruleset_source_type", "ruleset_source", "ruleset_id"}
# Rules GitHub sends with no parameters (absent, or null) that forbid only a force push or a branch
# deletion: they neither gate a merge nor require a check, so they are inside the shape. Any other
# parameterless type stays outside (Kalpa-Health's org rulesets, 11.1 driver item 6).
BARE_RULES = {"non_fast_forward", "deletion"}
# required_status_checks rule: strict policy must be present and false; do_not_enforce_on_create
# only relaxes the rule when the branch is created, never a merge into it
RULE_CHECKS = {"required_status_checks": list, "strict_required_status_checks_policy": bool,
               "do_not_enforce_on_create": bool}
# pull_request rule: review settings (the requirement --admin is for) plus thread resolution, which
# must be present and false — an unresolved conversation also holds BLOCKED; allowed_merge_methods
# only narrows how GitHub lets the merge land (a refused method fails the merge, read back as not merged)
RULE_REVIEWS = {"required_approving_review_count": int, "dismiss_stale_reviews_on_push": bool,
                "require_code_owner_review": bool, "require_last_push_approval": bool,
                "required_review_thread_resolution": bool, "allowed_merge_methods": list,
                "automatic_copilot_code_review_enabled": bool, "required_reviewers": list}


def typed(params, model):
    """Keys of `params` outside `model`, or whose value is not the modelled type (bool is not int)."""
    return [k for k, v in params.items()
            if k not in model or not isinstance(v, model[k]) or (model[k] is int and isinstance(v, bool))]


def off(v):
    """A classic setting that must be off: absent / null, or {"enabled": false} with only a url."""
    return v is None or (isinstance(v, dict) and v.get("enabled") is False and set(v) <= {"enabled", "url"})


def required_checks(entries, app_key):
    """{(context, app)} from a list of required-check entries, or None when any entry is outside
    {context, app_key} or unreadable."""
    out = set()
    for c in entries if isinstance(entries, list) else [None]:
        if not (isinstance(c, dict) and set(c) <= {"context", app_key} and isinstance(c.get("context"), str)
                and c["context"]):
            return None
        app, ok = app_binding(c.get(app_key))
        if not ok:
            return None
        out.add((c["context"], app))
    return out


def protection(gh, slug, base, strict_ok=False):
    """(required, outside, '') or (None, None, why unreadable).

    required = {(context, app id or None)} from both sources: classic branch protection
    (`checks[].app_id`; `contexts` is its unbound legacy mirror) and repository rulesets
    (`integration_id`). The app is GitHub's binding of a required check to who must report it,
    and --admin bypasses GitHub enforcing it, so it is carried (10.3-r2-03).
    outside = every way the base differs from the modelled shape (Alex 97 allowlist, above): a
    classic setting on or not modelled, strict checks, an unknown key or a mistyped value at any
    level, a ruleset rule of another type, thread resolution, and no review requirement or no
    required check at all (the shape is checks AND reviews; REVIEW_REQUIRED from anything else is
    a requirement this script did not read). --admin would bypass any of them unread.
    Classic protection answering "not protected" is a readable empty document; any other error is
    unreadable, and unreadable is never read as "nothing required".
    strict_ok: a caller that itself proved the head up to date with the base (/ship updates its
    branch first, D56) reads strict checks as modelled, not outside."""
    b = urllib.parse.quote(base, safe="")
    req, outside, reviews = set(), [], False
    doc, why = gh_json(gh, f"repos/{slug}/branches/{b}/protection")
    if doc is None:
        if "Branch not protected" not in why:
            return None, None, f"branch protection unreadable ({why})"
        doc = {}
    if not isinstance(doc, dict):
        return None, None, "branch protection: output is not an object"
    for k in sorted(doc):
        v = doc[k]
        if k == "url":
            continue
        if k in CLASSIC_OFF:
            if not off(v):
                outside.append(f"{k} on")
        elif k == "required_status_checks":
            got = required_checks((v.get("checks") or []) if isinstance(v, dict) else None, "app_id")
            if not isinstance(v, dict) or got is None or set(v) - CLASSIC_CHECKS:
                outside.append(f"{k} not the modelled shape")
                continue
            if v.get("strict") is not False and not (strict_ok and v.get("strict") is True):
                outside.append(f"{k}.strict {v.get('strict')!r} (head must be up to date)")
            ctx = v.get("contexts") or []
            if not (isinstance(ctx, list) and all(isinstance(c, str) for c in ctx)):
                outside.append(f"{k}.contexts unreadable")
                continue
            named = {c for c, _ in got}
            req |= got | {(c, None) for c in ctx if c not in named}
        elif k == "required_pull_request_reviews":
            bad = typed(v, CLASSIC_REVIEWS) if isinstance(v, dict) else [k]
            outside += [f"{k}.{x} not modelled" for x in bad]
            reviews = reviews or not bad
        else:
            outside.append(f"{k} not modelled")
    rules, why = gh_pages(gh, f"repos/{slug}/rules/branches/{b}?per_page=100")
    if rules is None:
        return None, None, f"rulesets unreadable ({why})"
    for r in rules:
        kind = r.get("type") if isinstance(r, dict) else None
        params = r.get("parameters") if isinstance(r, dict) else None
        if kind in BARE_RULES and params is None and not set(r) - RULE_KEYS:
            continue
        if not isinstance(params, dict) or set(r) - RULE_KEYS:
            outside.append(f"ruleset {kind or 'rule'} not the modelled shape")
        elif kind == "required_status_checks":
            got = required_checks(params.get("required_status_checks"), "integration_id")
            bad = typed(params, RULE_CHECKS)
            if bad or got is None:
                outside.append(f"ruleset required_status_checks: {', '.join(bad) or 'a required check'} not modelled")
            elif params.get("strict_required_status_checks_policy") is not False and not (
                    strict_ok and params.get("strict_required_status_checks_policy") is True):
                outside.append("ruleset strict_required_status_checks_policy not false (head must be up to date)")
            else:
                req |= got
        elif kind == "pull_request":
            bad = typed(params, RULE_REVIEWS)
            if bad:
                outside.append(f"ruleset pull_request: {', '.join(bad)} not modelled")
            elif params.get("required_review_thread_resolution") is not False:
                outside.append("ruleset required_review_thread_resolution not false")
            else:
                reviews = True
        else:
            outside.append(f"ruleset {kind}")
    if not outside and not reviews:
        outside.append("no review requirement read (REVIEW_REQUIRED from something not modelled)")
    if not outside and not req:
        outside.append("no required check read (the modelled shape is checks and reviews)")
    return req, outside, ""


def satisfied(res):
    return str(res or "").upper() in {"SUCCESS"} | INERT


def entry_ok(c, rollup=True):
    """One check entry satisfied: a completed check run whose conclusion is SUCCESS or
    SKIPPED/NEUTRAL (GitHub's rule for a required job skipped by `if:`, 10.3-r2-05), or a commit
    status in those states. Rollup entries are typed (`__typename`, UPPER case); REST check runs
    are not (lower case). An unknown shape is not satisfied."""
    if not isinstance(c, dict):
        return False
    if rollup and c.get("__typename") == "StatusContext":
        return satisfied(c.get("state"))
    if rollup and c.get("__typename") != "CheckRun":
        return False
    return str(c.get("status") or "").upper() == "COMPLETED" and satisfied(c.get("conclusion"))



# Ruleset rule types that cannot require a status check; any other unmodelled type might.
CHECKLESS_RULES = {"deletion", "non_fast_forward", "creation", "update", "required_linear_history",
                   "required_signatures"}


def required_contexts(gh, slug, base):
    """(sorted required check names, '') for `base` from classic protection and rulesets, or
    (None, why) when unreadable — /ship's gating floor: a gating list never names fewer. A
    required-check entry or rule this reader does not model is unreadable, not "requires
    nothing" (11.1-r1-13): its checks would otherwise drop out of the floor silently."""
    req, outside, why = protection(gh, slug, base, strict_ok=True)
    if req is None:
        return None, why
    hid = [o for o in outside if "required_status_checks" in o or "not the modelled shape" in o
           or (re.fullmatch(r"ruleset (\S+)", o) and o.split()[1] not in CHECKLESS_RULES)]
    if hid:
        return None, "required checks not fully readable: " + "; ".join(hid[:3])
    return sorted({c for c, _ in req}), ""


def branch_locked(gh, slug, base):
    """(True|False, '') when the base is (not) locked by classic `lock_branch` or an `update`
    ruleset rule, or (None, why) when unreadable — /ship STOPs before touching a locked branch."""
    b = urllib.parse.quote(base, safe="")
    doc, why = gh_json(gh, f"repos/{slug}/branches/{b}/protection")
    if doc is None and "Branch not protected" not in why:
        return None, f"branch protection unreadable ({why})"
    lock = isinstance(doc, dict) and not off(doc.get("lock_branch"))
    rules, why = gh_pages(gh, f"repos/{slug}/rules/branches/{b}?per_page=100")
    if rules is None:
        return None, f"rulesets unreadable ({why})"
    return lock or any(isinstance(r, dict) and r.get("type") == "update" for r in rules), ""
