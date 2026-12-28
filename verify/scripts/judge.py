#!/usr/bin/env python3
"""judge.py — the deterministic half of /verify's judge step: render the prompt from
disk, validate and record whatever the judge answered, and write the report.

Approach: the judge (codex, or a fresh Claude subagent as fallback) only ever sees a
prompt rendered here from the finish table, the run's pending records and the unit's
revision range — never the author's narrative — and its answer only lands through
`record`, which checks every owned check_id got exactly one verdict and every finding
names a known check before handing the verdicts to verify-run.py (the sole verdict-log
writer). Both executors go through the same two calls, so the fallback cannot take a
shortcut the primary can't. `report` renders the final verdict, findings and lever
candidates for a human; a check that ends inconclusive or unreachable is always a lever
candidate, whether or not the judge named one.

Usage:
  judge.py prepare --scope DIR --unit N.P --run-id ID [--range REPO=BASE..HEAD ...] [--no-commits] [--lean] [--out-dir DIR]
    --lean    one self-contained bundle for a single Sonnet pass: every input inlined, the diff capped (plan 7)
  judge.py record  --scope DIR --unit N.P --run-id ID --judge LINE --input FILE [--prompt FILE]
    --prompt  on a refused answer, write <prompt>-retry.md naming what was wrong (printed `retry-prompt:`)
  judge.py report  --scope DIR --unit N.P --run-id ID [--mode LINE]
    --range   overrides the ledger's base for REPO (older scopes have no recorded base)
    --no-commits  the unit declares no commits (its stub has no Review task — /scope §5.9):
              a repo with no base is judged on runner evidence alone. Refused when any
              recorded base has commits in range, so it cannot hide an empty-range failure
Output: prepare prints `prompt: <path>` and `schema: <path>`; record/report print what they wrote.
Exit:   0 ok · 2 usage · 3 could not evaluate (no range, empty range, malformed judge output)
"""

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
SCRIPTS = os.path.join(os.path.dirname(SKILL), "scripts")
sys.path.insert(0, SCRIPTS)
import verify_lib as vl  # noqa: E402
import packet_emit  # noqa: E402

PROMPT = os.path.join(SKILL, "prompts", "judge.md")
LEAN_PROMPT = os.path.join(SKILL, "prompts", "judge-lean.md")
SCHEMA = os.path.join(SKILL, "schemas", "judge-output.schema.json")
DOCS = f"{vl.CONTRACT} §4.4 · verify/SKILL.md"
LENSES = ("conformance", "test-plan", "rejection-audit", "faithful-port", "over-build",
          "invented-reality", "evidence")


def progress_file(scope):
    """The scope's `progress.md`, else a standalone plan's `<stem>-PROGRESS.md`, else None."""
    own = os.path.join(scope, "progress.md")
    found = [own] if os.path.isfile(own) else sorted(glob.glob(os.path.join(scope, "*-PROGRESS.md")))
    return found[0] if found else None


def paths(scope, unit, projects=None):
    """Every file of a unit. `art` is the scope's own artifacts/ (review log, test plans);
    `evidence` holds what verify writes, and is a private repo's when the table declares one (§7.4)."""
    art, evidence = os.path.join(scope, "artifacts"), vl.evidence_dir(scope, projects)
    return {"progress": progress_file(scope), "table": os.path.join(scope, "finish-conditions.md"), "art": art,
            "evidence": evidence, "log": os.path.join(evidence, f"verify-{unit}.jsonl"), "ledger": os.path.join(scope, "closeout-prep.md"),
            "reviews": [p for p in (os.path.join(art, f"review-{unit}.jsonl"), *vl.lane_logs(scope, unit))
                        if os.path.exists(p)], "scope_md": os.path.join(scope, "scope.md")}


def err(what, expected, found, where, nxt, cause="tooling"):
    print(vl.message("ERROR", what, expected, found, where, cause, nxt, DOCS), file=sys.stderr)
    return vl.EXIT_EVAL


def nits_of(reviews):
    """The unit's accepted process nits from its review logs, its lanes' included (§6.6),
    [(finding, disposition)]; none without a log. Every one is spot-checked by the judge inside
    the run (§4.4)."""
    return [nit for log in reviews for nit in vl.accepted_nits(vl.read_jsonl(log))]


def nit_lines(nits):
    """The ACCEPTED_NITS prompt block: one line per accepted nit, or `none`."""
    return "\n".join(f"  - `{f.get('finding_id')}` · {f.get('severity', '?')} · {f.get('file', '?')}:"
                     f"{f.get('line', '?')} — {cell(f.get('text', ''))} · accepted as: {cell(d.get('reason', ''))}"
                     for f, d in nits) or "none"


def pending_of(log, run_id):
    """(the pending records the judge must answer, every record of the run). A row the runner
    decided itself (`auto: …`, e.g. zero rejections to audit) is never sent to the judge."""
    recs = [r for r in vl.read_jsonl(log) if r.get("run_id") == run_id]
    return [r for r in recs if r.get("run_state") == "pending"
            and not str(r.get("command", "")).startswith(vl.AUTO_PREFIX)], recs


def git_head(path):
    p = subprocess.run(["git", "-C", path, "rev-parse", "HEAD"], capture_output=True, text=True)
    return p.stdout.strip() if p.returncode == 0 else None


def cell(s):
    return str(s).replace("|", "\\|").replace("\n", " ")


# ---------- prepare ----------------------------------------------------------------

def cmd_prepare(a):
    p = paths(a.scope, a.unit, a.projects)
    table = vl.parse_table(p["table"])
    pend, _ = pending_of(p["log"], a.run_id)
    if not pend:
        return err(f"run {a.run_id} has no pending records", "a run started by verify-run.py run",
                   "none", p["log"], f"verify-run.py run --table {p['table']} --log {p['log']} --owner {a.unit}")
    overrides = dict(r.split("=", 1) for r in a.range)
    base = vl.scope_bases(a.scope, a.unit)
    # §4.3a: the judge reads up to the code this run's rows executed against — each runner
    # row's recorded `ran_at`, pinned or not — never a lookup a later review or checkout could
    # move. Only a repo where no row executed (judge rows alone) falls back: an explicit
    # --range, then the unit's reviewed head, then HEAD.
    reviewed = vl.unit_heads(a.scope, a.unit, a.projects)
    ran = {}
    for r in pend:
        if "ran_at" in r:
            sha = r["ran_at"]
        else:
            # a record from before ran_at (§4.3a): an executed row's `sha` is where it ran — the
            # pin when it was pinned — so a later review never moves it (review r4-02)
            ran_it = r.get("exit_code") is not None or str(r.get("reason", "")).startswith("timed out")
            sha = ((r.get("pin") or {}).get("sha") or r.get("sha")) if ran_it and r.get("command") != "judge" else None
        if sha and ran.setdefault(r["repo"], sha) != sha:
            return err(f"this run executed {r['repo']} at two heads", "one head per repo in a run",
                       f"{ran[r['repo']][:10]} and {sha[:10]}", p["log"], "re-run verify-run.py for one unit",
                       cause="tooling")
    repos = sorted({r["repo"] for r in pend})
    vl.require_at_matches(a.projects, repos)
    ranges, stats, judged = [], [], []   # judged: (repo, path, range) with commits, for a lean bundle
    for repo in repos:
        path = vl.repo_root(a.projects, repo, a.scope)
        head = git_head(path)
        if head is None:
            return err(f"cannot read repo {repo}", f"a git repo at {path}", "not readable", repo,
                       f"git -C {path} status", cause="environment")
        if repo in ran:
            want, source = ran[repo], "this run's rows"
        elif repo in overrides:
            want, source = None, None  # the operator's range decides
        elif vl.canonical_key(repo, a.projects) in vl.lane_reviewed(a.scope, a.unit, a.projects):
            return err(f"{repo} was reviewed in lanes and no head is named", "--range ending at the head that "
                       "holds every lane (verify-contracts.md §6.6)", "no --range, and no row ran there", p["log"],
                       f"judge.py prepare ... --range {repo}=<base>..<head>")
        else:
            want, source = reviewed.get(vl.canonical_key(repo, a.projects), (None, None))
        if want:
            got = subprocess.run(["git", "-C", path, "rev-parse", "--verify", "-q", f"{want}^{{commit}}"],
                                 capture_output=True, text=True)
            if got.returncode != 0:
                return err(f"the unit's head is not in {repo}", f"{want[:10]} ({source}) in the clone",
                           "missing", path, f"git -C {path} fetch, then re-run", cause="environment")
            head = got.stdout.strip()
        if repo in overrides and repo in ran:
            end = subprocess.run(["git", "-C", path, "rev-parse", "--verify", "-q",
                                  f"{overrides[repo].partition('..')[2] or 'HEAD'}^{{commit}}"],
                                 capture_output=True, text=True).stdout.strip()
            if end != head:
                return err(f"--range for {repo} ends where this run did not run", f"a range ending at {head[:10]}",
                           overrides[repo], "--range", f"judge.py prepare ... --range {repo}=<base>..{head}",
                           cause="tooling")
        if repo in overrides:
            rng = overrides[repo]
        elif repo in base:
            rng = f"{base[repo]}..{head}"
        elif a.no_commits:
            ranges.append(f"  - `{path}`: none — the unit declares no commits; judge from the runner "
                          f"evidence and the scope documents only")
            continue
        else:
            return err(f"no revision range for {repo}", "a base SHA in the ledger (ledger-init.sh --repo) or "
                       "--range REPO=BASE..HEAD", "neither", p["ledger"],
                       f"judge.py prepare ... --range {repo}=<base>..HEAD")
        b, _, h = rng.partition("..")
        n = subprocess.run(["git", "-C", path, "rev-list", "--count", rng], capture_output=True, text=True)
        if n.returncode != 0:
            return err(f"range {rng} is not valid in {repo}", "BASE..HEAD of real commits", n.stderr.strip()[:200],
                       repo, f"git -C {path} log --oneline {rng}")
        if a.no_commits and n.stdout.strip() != "0":
            return err("--no-commits contradicts the ledger", f"no commits in any recorded range for {a.unit}",
                       f"{rng} has {n.stdout.strip()} commits in {repo}", p["ledger"],
                       "drop --no-commits: this unit commits, so it is judged on its range", cause="code")
        if n.stdout.strip() == "0" and a.no_commits:
            ranges.append(f"  - `{path}`: `{rng}` (0 commits — the unit declares none)")
            continue
        if n.stdout.strip() == "0":
            return err(f"the unit's range is empty in {repo}", "at least one commit in the unit's range",
                       f"{rng} has 0 commits", repo,
                       "an empty range is a failure, not a clean pass — check the base SHA", cause="code")
        ranges.append(f"  - `{path}`: `{rng}` ({n.stdout.strip()} commits)")
        stats.append(vl.diff_stat(path, rng))
        judged.append((repo, path, rng))
    by_id = {r["check_id"]: r for r in table["rows"]}
    checks = []
    for r in pend:
        row = by_id.get(r["check_id"], {})
        kind = "judge" if r["command"] == "judge" else "runner"
        checks.append(f"| {r['check_id']} | {kind} | {row.get('rung', r['rung_required'])} | {cell(r['deliverable'])} "
                      f"| {r['result'] if kind == 'runner' else '—'} | {cell(r['reason'])} |")
    plans = sorted(glob.glob(os.path.join(p["art"], "*test-plan*.md")))
    fill = {"UNIT": a.unit, "RUN_ID": a.run_id, "SCOPE_MD": p["scope_md"], "TABLE": p["table"],
            "TABLE_REV": str(table["revision"]), "LOG": p["log"], "RANGES": "\n".join(ranges),
            "TEST_PLAN": ", ".join(f"`{x}`" for x in plans) or "none",
            "REVIEW_LOG": ", ".join(f"`{x}`" for x in p["reviews"]) or "none",
            "PROGRESS": f"`{p['progress']}`" if p["progress"] else "none",
            "ACCEPTED_NITS": nit_lines(nits_of(p["reviews"])),
            "CHECKS": "\n".join(checks)}
    with open(PROMPT, encoding="utf-8") as fh:
        text = fh.read()
    for k, v in fill.items():
        text = text.replace("{{" + k + "}}", v)
    out_dir = a.out_dir or tempfile.mkdtemp(prefix=f"verify-{a.unit}-")
    prompt = os.path.join(out_dir, f"judge-{a.run_id}{'-lean' if a.lean else ''}.md")
    vl.refuse_public_scratch(a.scope, prompt)
    os.makedirs(out_dir, exist_ok=True)
    missing = []
    if a.lean:
        try:
            text, missing = lean_bundle(text, p, a.unit, a.run_id, plans, judged)
        except vl.ContractError as exc:
            return err("git could not produce the lean diff", "a readable range", str(exc)[:200], "--lean",
                       "check the unit's ranges with git log", cause="environment")
    with open(prompt, "w", encoding="utf-8") as fh:
        fh.write(text)
    effort, why = ("n/a", "lean — one Sonnet pass") if a.lean else vl.effort_for(stats)
    print(f"prompt: {prompt}\nschema: {SCHEMA}\neffort: {effort} ({why})"
          + (f"\nnot inlined: {len(missing)} item(s)" if a.lean else ""))
    return vl.EXIT_PASS


LEAN_FILE_CAP = 40_000  # bytes of one input file a lean judge bundle inlines; larger is listed, not cut
LOGGED = re.compile(r"(?i)decision|^#{2,6}\s+unplanned:")


def md_sections(text, want):
    """The markdown sections whose heading line matches `want`, each with its body up to the next
    heading of the same or a higher level, in file order."""
    lines, out, i = text.splitlines(True), [], 0
    while i < len(lines):
        m = re.match(r"^(#{1,6})\s", lines[i])
        if m and want(lines[i]):
            level, j = len(m.group(1)), i + 1
            while j < len(lines) and not (re.match(r"^(#{1,6})\s", lines[j])
                                          and len(re.match(r"^(#{1,6})", lines[j]).group(1)) <= level):
                j += 1
            out.append("".join(lines[i:j]).rstrip())
            i = j
        else:
            i += 1
    return out


def logged_scope(text):
    """A progress file's recorded scope changes: decision entries and `#### Unplanned:` ones."""
    return "\n\n".join(md_sections(text, lambda h: bool(LOGGED.search(h)))) or "(no decision or unplanned entries)"


def lean_bundle(full, p, unit, run_id, plans, judged):
    """(text, [not inlined]) — the full prompt unchanged, a preamble that takes away the judge's
    tools, and every input inlined: the scope, the table, this run's pending records, the
    review log, the test plans, and per repo a diff stat plus the diff under one shared cap."""
    missing, parts = [], []

    def inline(title, path, only=None, keep=None):
        if not os.path.isfile(path):
            return
        with open(path, encoding="utf-8") as fh:
            body = fh.read()
        if keep:
            body = keep(body)
        if only:   # filter first: the limit is on what is inlined, not the whole log (7.1-r1-07)
            body = "".join(ln for ln in body.splitlines(True) if only(ln))
        size = len(body.encode("utf-8"))
        if size > LEAN_FILE_CAP:
            missing.append(f"{title} `{path}` ({size:,} bytes, over the {LEAN_FILE_CAP:,}-byte "
                           "lean limit) — not inlined")
            return
        parts.append(f"### {title} — `{path}`\n\n````\n{body.rstrip()}\n````")

    if os.path.isfile(p["scope_md"]) and os.path.getsize(p["scope_md"]) > LEAN_FILE_CAP:
        # too big whole: the unit's own phase section and the decisions log are what the
        # conformance lens needs (dev-workbench 3.1: scope-deliverables went inconclusive)
        phase = unit.split(".")[1] if "." in unit else unit
        want = re.compile(rf"(?i)^#{{2,6}}\s+(.*\bphase\s+{re.escape(phase)}\b|.*\b{re.escape(unit)}\b|key decisions)")
        inline(f"Scope — phase {phase} and Key Decisions only", p["scope_md"],
               keep=lambda t: "\n\n".join(md_sections(t, want.match)) or "(no matching section)")
        missing.append(f"the rest of the scope `{p['scope_md']}` ({os.path.getsize(p['scope_md']):,} bytes) — only "
                       f"its phase {phase} section and Key Decisions are inlined")
    else:
        inline("Scope", p["scope_md"])
    # the unit's own plan carries its tasks and acceptance lines; a standalone plan's scope.md
    # may only point at it, and a lean judge cannot follow a pointer (7.1-r1-02)
    scope_dir = os.path.dirname(p["table"])
    plan_files = sorted(glob.glob(os.path.join(scope_dir, f"{unit}-*-PLAN.md"))) or \
        sorted(glob.glob(os.path.join(scope_dir, f"{unit.split('.')[0]}-*-PLAN.md")))
    for plan_file in plan_files:
        inline("Plan", plan_file)
    inline("Finish-condition table", p["table"])
    inline("Verdict log — this run's records", p["log"], lambda ln: f'"{run_id}"' in ln)
    if p["progress"]:
        inline("Progress — decisions and unplanned entries", p["progress"], keep=logged_scope)
    for log in p["reviews"]:
        inline("Review disposition log", log)
    for plan in plans:
        inline("Test plan", plan)
    budget = vl.LEAN_CAP
    for repo, path, rng in judged:
        stat = subprocess.run(["git", "-C", path, "diff", "--stat", rng], capture_output=True, text=True).stdout
        diff, _, uncovered, _, used = vl.capped_diff(path, rng, budget)
        budget -= used
        missing += [f"{repo}: {u}" for u in uncovered]
        parts.append(f"### {repo} `{rng}`\n\n```\n{stat.rstrip()}\n```\n\n````diff\n{diff.rstrip()}\n````")
    with open(LEAN_PROMPT, encoding="utf-8") as fh:
        pre = fh.read()
    listed = "\n".join(f"- {m}" for m in missing) or "- (nothing — every input is inlined)"
    return (pre.replace("{{NOT_INLINED}}", listed) + "\n\n" + full.rstrip()
            + "\n\n## Inlined inputs\n\n" + "\n\n".join(parts) + "\n"), missing


# ---------- record -----------------------------------------------------------------

def validate(doc, check_ids, nit_ids=()):
    with open(SCHEMA, encoding="utf-8") as fh:
        problems = vl.schema_problems(doc, json.load(fh))
    if problems:
        return problems
    seen = [v.get("check_id") for v in doc["verdicts"] if isinstance(v, dict)]
    for cid in sorted(set(check_ids) - set(seen)):
        problems.append(f"no verdict for `{cid}`")
    for cid in sorted(set(seen) - set(check_ids)):
        problems.append(f"verdict for unknown check `{cid}`")
    for cid in sorted({c for c in seen if seen.count(c) > 1}):
        problems.append(f"{seen.count(cid)} verdicts for `{cid}`")
    for v in doc["verdicts"]:
        if v.get("verdict") not in ("pass", "fail", "inconclusive"):
            problems.append(f"verdict {v.get('verdict')!r} for `{v.get('check_id')}`")
        if not isinstance(v.get("rung_reached"), int) or not 0 <= v["rung_reached"] <= 5:
            problems.append(f"rung_reached {v.get('rung_reached')!r} for `{v.get('check_id')}`")
        if not str(v.get("reason", "")).strip():
            problems.append(f"empty reason for `{v.get('check_id')}`")
    for f in doc["findings"]:
        if f.get("check_id") not in set(check_ids) | {"unowned"}:
            problems.append(f"finding names unknown check `{f.get('check_id')}`")
        if f.get("lens") not in LENSES:
            problems.append(f"finding lens {f.get('lens')!r}")
        if f.get("severity") not in ("high", "medium", "low"):
            problems.append(f"finding severity {f.get('severity')!r}")
    for c in doc["lever_candidates"]:
        if not vl.KEBAB.match(str(c.get("lever_id", ""))):
            problems.append(f"lever_id {c.get('lever_id')!r} is not kebab-case")
        if c.get("check_id") not in set(check_ids):
            # an invented check would enter TO-DO.md as `Touches: ?` and count later (5.3-r1-07)
            problems.append(f"lever candidate names unknown check `{c.get('check_id')}`")
    if doc["feature_map"] not in ("clean", "changed", "blocked", "n/a"):
        problems.append(f"feature_map {doc['feature_map']!r}")
    # §4.4: one spot-check line per accepted process nit — none skipped, none invented
    checked = [n.get("finding_id") for n in doc["nit_checks"]]
    for fid in sorted(set(nit_ids) - set(checked)):
        problems.append(f"no nit_check for accepted nit `{fid}`")
    for fid in sorted(set(checked) - set(nit_ids)):
        problems.append(f"nit_check for `{fid}`, which is not an accepted nit")
    for fid in sorted({c for c in checked if checked.count(c) > 1}):
        problems.append(f"{checked.count(fid)} nit_checks for `{fid}`")
    for n in doc["nit_checks"]:
        if not str(n.get("reason", "")).strip():
            problems.append(f"empty reason for nit_check `{n.get('finding_id')}`")
    return problems


def retry_prompt(prompt, problems, scope):
    """The original prompt plus exactly what the refused answer got wrong, written beside it, or
    None when no prompt was given. One retry turns a missing verdict into a judged check
    instead of a tooling failure (dev-workbench 3.1: 3 runner rows unanswered)."""
    if not prompt or not os.path.isfile(prompt):
        return None
    with open(prompt, encoding="utf-8") as fh:
        text = fh.read()
    out = os.path.splitext(prompt)[0] + "-retry.md"
    vl.refuse_public_scratch(scope, out)
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(text.rstrip() + "\n\n## Your previous answer was refused — answer again, in full\n\n"
                 "It was not recorded. Fix every item below and return the complete JSON object, "
                 "one verdict for every check_id in the Checks table:\n\n"
                 + "".join(f"- {x}\n" for x in problems))
    return out


def cmd_record(a):
    p = paths(a.scope, a.unit, a.projects)
    pend, _ = pending_of(p["log"], a.run_id)
    ids = [r["check_id"] for r in pend]
    try:
        with open(a.input, encoding="utf-8") as fh:
            doc = json.load(fh)
        problems = validate(doc, ids, [d.get("finding_id") for _, d in nits_of(p["reviews"])])
    except (OSError, ValueError) as exc:
        problems = [str(exc)]
    if problems:
        retry = retry_prompt(a.prompt, problems, a.scope)
        if retry:
            print(f"retry-prompt: {retry}")
        return err("judge output is malformed — nothing recorded", "one verdict per owned check, findings on "
                   "known checks, per verify/schemas/judge-output.schema.json", "; ".join(problems[:6]), a.input,
                   (f"re-run the judge once on {retry} (verify/SKILL.md §3.6); if it is refused again: " if retry
                    else "") +
                   f"verify-run.py finalize --log {p['log']} --run-id {a.run_id} --table {p['table']} --judge 'none malformed judge output'"
                   " — the gate then reports the judge rows NOT-JUDGED, never blocked")
    raw = vl.evidence_file(a.scope, f"verify-{a.unit}-judge-{a.run_id}.json", a.projects)  # refused before any record lands
    verdicts = os.path.join(tempfile.mkdtemp(prefix="verify-judged-"), "verdicts.json")
    with open(verdicts, "w", encoding="utf-8") as fh:
        json.dump(doc["verdicts"], fh)
    r = subprocess.run([sys.executable, os.path.join(SCRIPTS, "verify-run.py"), "judged", "--log", p["log"],
                        "--run-id", a.run_id, "--judge", a.judge, "--input", verdicts,
                        "--projects", a.projects],
                       capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    sys.stderr.write(r.stderr)
    if r.returncode != 0:
        return r.returncode
    with open(raw, "w", encoding="utf-8") as fh:
        json.dump(dict(doc, judge=a.judge, run_id=a.run_id), fh, indent=2, ensure_ascii=False)
    with open(raw, encoding="utf-8") as fh:
        if json.load(fh).get("run_id") != a.run_id:
            return err("raw judge output did not land", "the file just written", "different content", raw,
                       "re-run record")
    print(f"raw judge output: {raw}")
    return vl.EXIT_PASS


# ---------- report -----------------------------------------------------------------

def run_cap_line(log, unit, run_id):
    """The run-cap stop for `run_id`, or "". The count is this unit's finalized runs up to and
    including this one, read from the verdict log, so it cannot be forgotten between
    sessions. Every mode counts toward one cap (plan 7, Alex 2026-10-02)."""
    finals = [r["run_id"] for r in vl.read_jsonl(log) if r.get("run_state") == "final"]
    if run_id not in finals:
        return ""
    n = finals.index(run_id) + 1
    if n < vl.VERIFY_RUN_CAP:
        return ""
    return (f"[CONVERGENCE] verify {unit} run {n} of {vl.VERIFY_RUN_CAP}: STOP — ask the user: one more "
            "run, or stop here (verify/SKILL.md §3.9)")


def stop_packet(a, stop, gate_line, report):
    """Scope 10 §4.2: the run-cap STOP with a gate that is not a clean PASS needs Alex, so it
    writes a packet (outbox in the repo this runs in; the driver POSTs; the inline question
    stands without a queue URL). One-way: nothing else can decide it. A clean PASS is the
    nit-only case §3.9 settles without asking. Never raises: a harness error only warns."""
    try:
        pid = packet_emit.emit(
            os.getcwd(), a.unit, f"{a.unit}: verify run cap reached",
            ["Stop here and accept the gate as reported", "One more run", "Propose a reframe of the failing check"],
            f"{stop}\n\nGate: {gate_line.replace('verdict: ', '')}\nReport: {report}\n\n"
            "Lineage: verify runs of this unit, counted from the verdict log.\n"
            "Recommendation: stop here unless the failure is a new defect rather than a repeat — a repeat means a reframe.",
            pid=packet_emit.stable_id("vf", a.unit, a.run_id))
    except Exception as exc:  # noqa: BLE001
        print(f"judge.py: warning: packet not written ({exc}); ask the question inline", file=sys.stderr)
        return None
    return pid


def cmd_report(a):
    p = paths(a.scope, a.unit, a.projects)
    pend, recs = pending_of(p["log"], a.run_id)
    final = next((r for r in recs if r.get("run_state") == "final"), None)
    if final is None:
        return err(f"run {a.run_id} is not final", "a finalized run", "no final record", p["log"],
                   f"verify-run.py finalize --log {p['log']} --run-id {a.run_id} ...")
    raw_path = os.path.join(p["evidence"], f"verify-{a.unit}-judge-{a.run_id}.json")
    raw = {}
    if os.path.exists(raw_path):
        with open(raw_path, encoding="utf-8") as fh:
            raw = json.load(fh)
    gate = subprocess.run([sys.executable, os.path.join(SCRIPTS, "verdict-gate.py"), "--scope", a.scope,
                           "--unit", a.unit, "--projects", a.projects], capture_output=True, text=True)
    gate_line = next((x for x in gate.stdout.splitlines() if x.startswith("verdict:")), None)
    if gate_line is None:
        why = next((x.strip() for x in gate.stderr.splitlines() if x.strip()), f"exit {gate.returncode}")
        gate_line = f"verdict: GATE ERROR (exit {gate.returncode}) — {why}"
    marker = next((x for x in gate.stdout.splitlines() if x.startswith("marker:")), "")
    # the checkout(s) the gate read git from (verdict-gate.py READ_PREFIX lines)
    reads = [x[len("read   "):] for x in gate.stdout.splitlines() if x.startswith("read   ")]
    stop = run_cap_line(p["log"], a.unit, a.run_id)
    out = vl.evidence_file(a.scope, f"verify-{a.unit}-report.md", a.projects)
    if stop and not gate_line.startswith("verdict: PASS"):
        stop_packet(a, stop, gate_line, out)
    by_pend = {r["check_id"]: r for r in recs if r.get("run_state") == "pending"}   # auto rows too
    lines = [f"# Verify report — unit {a.unit}", "", *([f"**{a.mode}**", ""] if a.mode else []),
             f"**Run:** `{a.run_id}` · **Judge:** {final['judge']} · **Table revision:** {final['table_rev']}",
             f"**Gate:** {gate_line.replace('verdict: ', '')}" + (f" · {marker.replace('marker: ', '')}" if marker else ""),
             *([f"**Gate read git from:** {' · '.join(reads)}"] if reads else []),
             *(["", f"**{stop}**"] if stop else []),
             "", "## 1. Checks", "", "| Check | Result | Rung | Reason |", "|---|---|---|---|"]
    for cid, res in final["results"].items():
        need = by_pend.get(cid, {}).get("rung_required", "?")
        lines.append(f"| {cid} | {res['result']} | {res['rung_reached']}/{need} | {cell(res['reason'])} |")
    lines += ["", "## 2. Findings", ""]
    findings = raw.get("findings", [])
    # §4.4: a misfiled accepted nit is a finding of this run, nothing more — never another run
    misfiled = [n for n in raw.get("nit_checks", []) if n.get("verdict") == "misfiled"]
    if not findings and not misfiled:
        lines.append("None." if raw else "No judge output (judge line: " + final["judge"] + ").")
    for sev in ("high", "medium", "low"):
        for f in [f for f in findings if f["severity"] == sev]:
            lines.append(f"- **{sev}** · {f['lens']} · `{f['check_id']}` · {f['where']} — {f['text']}")
        lines += [f"- **medium** · nit-check · `{n['finding_id']}` — misfiled: this is a defect, not a process "
                  f"nit — {n['reason']}" for n in misfiled if sev == "medium"]
    if raw.get("nit_checks"):
        lines += ["", f"Accepted nits spot-checked: {len(raw['nit_checks'])}, {len(misfiled)} misfiled."]
    lines += ["", "## 3. Lever candidates", "",
              "Recorded, not built: a lever is built on the second sighting (verify-contracts.md §4.9)."]
    lines += [f"- `{c['check_id']}` — `{c['lever_id']}` · gap: {c['gap']} · lever: {c['lever']} · run `{a.run_id}`"
              for c in vl.levers(final, raw)] or ["None."]
    lines += ["", "## 4. Feature map", "", f"`{raw.get('feature_map', 'n/a')}`", ""]
    # the gate's block list lives here, not in the marker the index status carries (§5.4)
    blocked = [x.split(None, 2)[1:] for x in gate.stdout.splitlines() if x.startswith("BLOCK  ")]
    lines += ["## 5. Gate blocks", ""] + ([f"- `{b[0]}` — {b[1] if len(b) > 1 else ''}" for b in blocked]
                                         or ["None."]) + [""]
    with open(out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    print(f"report: {out}\n{gate_line}" + (f"\n{marker}" if marker else "") + (f"\n{stop}" if stop else ""))
    # The report is written either way; the gate's diagnostics and exit status pass through
    # (1 blocked, 3 gate error) rather than being flattened to success (review 5.2-r1-05).
    sys.stderr.write(gate.stderr)
    return gate.returncode


def main(argv):
    ap = argparse.ArgumentParser(description="/verify judge plumbing (prepare | record | report).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("prepare", "record", "report"):
        s = sub.add_parser(name)
        s.add_argument("--scope", required=True)
        s.add_argument("--unit", required=True)
        s.add_argument("--run-id", required=True)
        s.add_argument("--projects", default=vl.PROJECTS)
        if name == "prepare":
            s.add_argument("--range", action="append", default=[])
            s.add_argument("--no-commits", action="store_true")
            s.add_argument("--lean", action="store_true")
            s.add_argument("--out-dir")
        if name == "record":
            s.add_argument("--judge", required=True)
            s.add_argument("--input", required=True)
            s.add_argument("--prompt", help="the prompt the judge answered; a refused answer gets a retry prompt")
        if name == "report":
            s.add_argument("--mode", help="review-mode.py's line, first in the report header (plan 7 §2.1)")
    try:
        a = ap.parse_args(argv)
    except SystemExit as exc:
        return vl.EXIT_USAGE if exc.code else vl.EXIT_PASS
    if getattr(a, "judge", None) and not vl.JUDGE_LINE.match(a.judge):
        return err("judge line is malformed", "`codex <model>` / `claude-fallback <reason>` / `claude-lean <reason>` / `none <reason>`",
                   a.judge, "--judge", "pass the line codex-exec.py printed")
    try:
        return {"prepare": cmd_prepare, "record": cmd_record, "report": cmd_report}[a.cmd](a)
    except vl.ContractError as exc:
        print(exc.msg, file=sys.stderr)
        return vl.EXIT_EVAL


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
