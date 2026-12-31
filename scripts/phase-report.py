#!/usr/bin/env python3
"""phase-report.py — what a phase did, printed at its end and kept for later (scopes 10.5, 13.0).

Approach: compose, don't re-judge. It opens with what a reader needs — the outcome in one
sentence, what is not covered, what is next — and folds the evidence below: checks, review,
and what was decided without the user. The gate's state comes from one `verdict-gate.py
--json` call and the verify report is judge.py's own file; both are embedded whole, so
nothing they say is lost (reframes 10.5-r1, 10.5-r2). This script adds only what nothing else
renders: review rounds and outcomes (the unit's log and its lanes'), the unit's decisions and
the driver's merges. Nothing is asked and nothing is decided here: the user reads the rows
after the fact and amends one through `finish-table.py add --replace` (verify-contracts.md
§3.1.1).

  phase-report.py --scope DIR --unit N.P [--plan FILE [--phase N]] [--projects DIR] [--no-write]

`--phase N` is the end of an earlier `## Phase N` of a plan file with several (/plan §6.8): review
and verify run once, at the file's end, so that report says they are still to come and is saved
under its own name, phase-report-<unit>-p<N>.md. `--plan` is the unit's plan file, whatever its
name; `--phase` needs it, and without it only a `<unit>-…PLAN.md` is found for the "Next" line.

Writes phase-report-<unit>.md where the unit's verify report lives (unless --no-write): the
scope's artifacts/, or the private evidence home it declares, because the report quotes
evidence (§7.4). Reads it back and prints the same text. A missing or damaged record is
reported as such, never as zero.
Exit: 0 written/printed · 2 usage (no scope folder, no such plan or earlier phase) · 3 not saved: the report did not read
back, or its evidence home is refused.
"""
import argparse
import collections
import datetime
import importlib.util
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import verify_lib as vl  # noqa: E402

GATE = os.path.join(HERE, "verdict-gate.py")


def cell(text):
    """A markdown table cell: pipes escaped, newlines folded, nothing cut."""
    return " ".join(str(text if text is not None else "-").split()).replace("|", "\\|")


def records(path, what):
    """(records, problem) — strict: a malformed line is a problem to show, not a line to skip."""
    if not os.path.exists(path):
        return None, f"No {what}."
    try:
        return vl.read_jsonl(path), None
    except vl.ContractError as e:
        return None, f"{what.capitalize()} damaged — {str(e).splitlines()[0].strip()} ({path})"


def fenced(text):
    fence = "`" * max(3, max((len(m) for m in re.findall(r"`+", text)), default=0) + 1)
    return [fence, text.rstrip("\n"), fence]


def rows_section(scope, unit):
    out = ["### 1.1 Finish rows", ""]
    try:
        table = vl.parse_table(os.path.join(scope, "finish-conditions.md"))
    except (OSError, vl.ContractError) as e:
        return out + [f"No finish table read ({cell(str(e).splitlines()[0])})."]
    owned = [r for r in table["rows"] if r["owner"] == unit or r["owner"].startswith(unit + "/")]
    if not owned:
        return out + [f"No rows owned by {unit} (table rev {table['revision']})."]
    appr = table.get("approval")
    out += [f"Table rev {table['revision']} · " + ("no approval line (predates the contract)" if appr is None else
            f"approved rev {appr}" if isinstance(appr, int) else f"approval {cell(appr)}"), "",
            "| row | deliverable | proven by | where |", "|---|---|---|---|"]
    for r in owned:
        env = " ".join(f"{k}={v}" for k, v in r["env"].items()) if isinstance(r.get("env"), dict) else r.get("env")
        where = f"{r['repo']}/{r['dir']}" + (f" · env {env}" if env not in (None, "-", "") else "")
        out.append(f"| {cell(r['check_id'])} | {cell(r['deliverable'])} | `{cell(r['check'])}` (rung {r['rung']}) "
                   f"| {cell(where)} |")
    return out


def read_gate(scope, unit, projects):
    """verdict-gate.py's own answer, advisory; `error` is set when it could not evaluate."""
    cmd = [sys.executable, GATE, "--scope", scope, "--unit", unit, "--projects", projects, "--advisory", "--json"]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        doc = json.loads(p.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError) as e:
        return {"verdict": "error", "error": f"verdict-gate.py gave no answer: {e}"}
    return doc


def gate_section(gate):
    """Everything the gate said: each row's state, its messages, or its error."""
    text = "\n".join([*gate.get("report", []), *gate.get("messages", []), *filter(None, [gate.get("error")]),
                      f"verdict: {gate['verdict']}", *([gate["marker"]] if gate.get("marker") else [])])
    return ["### 1.2 Gate", "", "`verdict-gate.py --advisory`, now:", ""] + fenced(text)


def verify_text(scope, unit, projects):
    """(verify report text or None, its path, problem)."""
    try:
        path = os.path.join(vl.evidence_dir(scope, projects), f"verify-{unit}-report.md")
    except vl.ContractError as e:
        return None, None, cell(str(e).splitlines()[0])
    if not os.path.exists(path):
        return None, path, "No verify report."
    with open(path, encoding="utf-8") as fh:
        return fh.read(), path, None


def verify_section(text, path, problem):
    out = ["### 1.3 Verify report", ""]
    if problem:
        return out + [problem]
    # whole, headings pushed below this section's; its own header names the run and table revision
    body = re.sub(r"^(#{1,3}) ", lambda m: "#" * (len(m.group(1)) + 3) + " ", text.strip(), flags=re.M)
    return out + [f"From `{os.path.basename(path)}`, whole — as of its own run; §1.2 is current:", "", body]


def review_logs(scope, unit):
    """[(unit or lane unit, records, problem)] — the unit's own log, then each lane's (§6.6)."""
    own = os.path.join(scope, "artifacts", f"review-{unit}.jsonl")
    lanes = vl.lane_logs(scope, unit)
    # a phase reviewed only by its lanes has no log of its own, and that is no gap
    paths = ([own] if os.path.exists(own) or not lanes else []) + lanes
    return [(os.path.basename(p)[len("review-"):-len(".jsonl")], *records(p, "review log")) for p in paths]


def outcomes(review):
    """({finding_id: finding}, {finding_id: latest disposition}) of one log."""
    return ({r["finding_id"]: r for r in review if r.get("record") == "finding"},
            {r["finding_id"]: r for r in review if r.get("record") == "disposition"})


def review_section(logs):
    out = []
    for name, review, problem in logs:
        out += [f"**{name}**", ""]
        if problem:
            out += [problem, ""]
            continue
        reviews = [r for r in review if r.get("record") == "review"]
        findings, latest = outcomes(review)
        who = collections.Counter(("codex" if str(r.get("reviewer", "")).startswith("codex")
                                   else str(r.get("reviewer", "?")).split()[0]) for r in reviews)
        sev = collections.Counter(f.get("severity") for f in findings.values())
        kinds = collections.Counter(d.get("disposition") for d in latest.values())
        out.append(f"- Rounds: {len(reviews)} reviews ({', '.join(f'{k} ×{v}' for k, v in sorted(who.items()))})")
        if reviews:
            out.append(f"- Last: {reviews[-1].get('review_id')} — {reviews[-1].get('verdict')} "
                       f"({reviews[-1].get('reviewer')})")
        out.append(f"- Findings: {len(findings)} ({', '.join(f'{k} {v}' for k, v in sorted(sev.items())) or 'none'})")
        out += [f"- Outcomes: {', '.join(f'{k} {v}' for k, v in sorted(kinds.items())) or 'none'}",
                "- Accepted: see §1.2 (the gate checks it)", ""]
    return out


def rejections_section(logs):
    out = [f"- {'rejected' if d['disposition'] == 'rejected' else 'nit'} `{fid}` — {cell(d.get('reason'))}"
           for _, review, _ in logs for fid, d in outcomes(review or [])[1].items()
           if d.get("disposition") in ("rejected", "accepted")]
    return ["### 3.1 Review findings rejected or accepted as nits", ""] + (out or ["None."])


DECISION_REF = re.compile(r"\bAlex,? (\d{1,4})\b|\b(\d{1,4}) \(Alex\)")


def decision_refs(text, review):
    """Decision numbers the unit cites — `Alex 98` / `86 (Alex)` in its progress section or a
    review disposition — so a Decisions Log line that never names the unit still belongs to it."""
    found = DECISION_REF.findall(text) + [m for r in review or []
                                          for m in DECISION_REF.findall(str(r.get("reason") or ""))]
    return {a or b for a, b in found}


SPAN = r"(\d{1,4})(?:[–-](\d{1,4}))?(?!\.?\d|[–-])"
OWN_FIRST = re.compile(rf"(?:Alex,? |Answers? |Q){SPAN}|{SPAN}(?= \(Alex| answered)")
OWN_MANY = re.compile(r"(?:Alex,? |Answers? )(\d{1,4}(?:(?:, | and )\d{1,4})+)(?=:)")  # `Alex 5, 6: …`
OWN_LABEL = re.compile(rf"\(Alex,? {SPAN}[^)]*\)|\((?:decision )?(\d\d\d?)()\)|; {SPAN} \(Alex|\bD{SPAN} \(Alex")
OWN_LIST = re.compile(rf"(?:\(Alex[^)]*\):|;) {SPAN}(?= [a-z])")  # `(Alex): 83 narrow …; 84 take …`


def own_numbers(line):
    """The number(s) a Decisions Log entry was given, `63–65` as three: the one it opens with, else
    each one labelled as an answer (`(Alex 97)`, `(83)`, `; 86 (Alex)`), else the list after `(Alex):`. Any other number is text."""
    text = re.sub(r"^- (?:\(\d{4}-\d\d-\d\d\)|\d{4}-\d\d-\d\d)?[\s—*]*", "", line)
    many = OWN_MANY.match(text)
    if many:
        return {str(int(n)) for n in re.findall(r"\d+", many.group(1))}
    first = OWN_FIRST.match(text)
    found = [first] if first else list(OWN_LABEL.finditer(text))
    listed = [] if found else list(OWN_LIST.finditer(text))
    if listed and listed[0].group().startswith("("):
        found = listed
    spans = [[int(x) for x in m.groups() if x] for m in found]
    return {str(n) for s in spans for n in range(s[0], s[-1] + 1)}


def decisions_section(scope, unit, logs):
    out = ["### 3.2 Decisions", ""]
    path = vl.progress_file(scope)
    if not path:
        return out + ["No progress file (progress.md or *-PROGRESS.md)."]
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    m = re.search(r"^## Decisions Log\s*$(.*?)(?=^## |\Z)", text, re.M | re.S)
    if not m:
        return out + [f"No Decisions Log section in {os.path.basename(path)}."]
    sec = re.search(rf"^## Plan {re.escape(unit)}:.*?(?=^## |\Z)", text, re.M | re.S)
    review = [r for _, recs, _ in logs for r in recs or []]
    # a standalone plan's progress file is the unit's own section
    refs = decision_refs(sec.group(0) if sec else ("" if path.endswith("progress.md") else text), review)
    pat = re.compile(rf"(?<![\d.]){re.escape(unit)}(?![\d])")
    entries = [l for l in m.group(1).splitlines() if l.startswith("- ")]
    hits = [l for l in entries if pat.search(l) or refs & own_numbers(l)]
    # own_numbers cannot know every way to write an entry, so what it misses is named, never dropped
    lost = sorted((int(n) for n in refs - set().union(*map(own_numbers, entries))))
    return out + ([f"- {cell(l[2:])}" for l in hits] or [f"None mention {unit}."]) + (
        ["", f"Cited, but no entry found with that number: {', '.join(map(str, lost))}."] if lost else [])


def merges_section(merges, problem):
    out = ["### 3.3 Merges", ""]
    if problem:
        return out + [problem if merges is None and not problem.startswith("No ") else "None recorded by driver-merge.py."]
    return out + ([f"- {r.get('slug')}#{r.get('pr')} → {r.get('base')} @ {str(r.get('sha'))[:12]} "
                   f"({str(r.get('ts', ''))[:16]}){' · ' + ', '.join(r['flags']) if r.get('flags') else ''}"
                   for r in merges] or ["None recorded by driver-merge.py."])


def outcome(unit, gate, logs, merges):
    """The one sentence. `gate` decides it; nothing here upgrades what the gate said, or says the
    unit is done: its checkpoint's Gate comes after this report (/plan §6.8)."""
    blocks, unjudged = gate.get("blocks", []), gate.get("not_judged", [])
    said = {"pass": "passes every check it owns",
            "advisory": f"has {len(blocks)} problem(s) the gate would stop on",
            "blocked": f"has {len(blocks)} problem(s) that block it",
            "not-judged": f"has {len(unjudged)} check(s) nobody judged",
            "predates-gate": "has no checks: it is older than the gate",
            }.get(gate["verdict"], "has an unknown result: the gate could not evaluate it")
    last = [next((r for r in reversed(recs or []) if r.get("record") == "review"), None) for _, recs, _ in logs]
    said += "; review " + (", ".join(dict.fromkeys(str(r.get("verdict")) for r in last if r)) or "not recorded")
    return f"**Outcome:** {unit} {said}" + (f"; {len(merges)} PR(s) merged" if merges else "") + "."


WEAK = re.compile(r"^- \*\*\w+\*\* · weak-row · (.+)$", re.M)  # judge.py cmd_report's finding line


def gaps(gate, logs, verify, verify_problem, rows, merges_problem):
    """What the reader must not assume is covered, most serious first."""
    out = [f"The gate could not evaluate this phase: {cell(str(gate['error']).splitlines()[0])}"] \
        if gate.get("error") else []
    out += [f"`{b['id']}`: {cell(b['what'])}" for b in gate.get("blocks", [])]
    out += [f"`{c}`: not judged" for c in gate.get("not_judged", [])]
    out += [rows[2]] if len(rows) == 3 else []  # no table, or no row owned: rows_section's one line
    out += [verify_problem] if verify_problem else []
    out += [f"Weak check {cell(w)}" for w in WEAK.findall(verify or "")]
    for name, review, problem in logs:
        if problem:
            out.append(f"{name}: {problem}")
            continue
        findings, latest = outcomes(review)
        out += [f"`{f}`: review finding with no outcome" for f in findings if f not in latest]
        out += [f"`{f}`: put off to `TO-DO.md` — {cell(d.get('reason'))}"
                for f, d in latest.items() if d.get("disposition") == "deferred"]
    if merges_problem and not merges_problem.startswith("No "):
        out.append(merges_problem)
    return [f"- {x}" for x in dict.fromkeys(out)] or ["Nothing known."]


def index_rows(scope):
    """{N.P: (status, description)} from the scope's index record, else PLANS-INDEX.md beside it."""
    out = {}
    for path in (os.path.join(os.path.dirname(scope), "PLANS-INDEX.md"), vl.progress_file(scope)):
        if path and os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            if not path.endswith("PLANS-INDEX.md"):  # only the script-owned block, not other tables
                text = "".join(re.findall(r"^<!-- plans-index:begin -->$(.*?)^<!-- plans-index:end -->$", text,
                                          re.M | re.S))
            for line in text.splitlines():
                c = [x.strip() for x in re.split(r"(?<!\\)\|", line)[1:-1]]
                if len(c) == 5 and re.fullmatch(r"\d+\.\d+", c[0]):
                    out[c[0]] = (c[1], c[3].replace("\\|", "|"))
    return out


PHASE = re.compile(r"^## Phase (\d+)\b[ \t:—–-]*(.*)$", re.M)


def stop_gate(text):
    """`. This phase ends at gate A (…)` when the last checkpoint in `text` holds a stopping Gate."""
    stops = re.findall(r"^\*\*Gate\*\*: *([ADE])\b *(.*)$", text.split("🔲 CHECKPOINT")[-1], re.M)
    return f". This phase ends at gate {stops[0][0]} ({stops[0][1].strip() or 'see its plan'})" if stops else ""


def earlier_phase(plan, n):
    """(label, next line) of phase `n` of a plan file. Raises unless a later phase follows
    it: the last one ends the unit, whose report takes no --phase."""
    with open(plan, encoding="utf-8") as fh:
        text = fh.read()
    heads = list(PHASE.finditer(text))
    at = [i for i, h in enumerate(heads) if int(h[1]) == n]
    if len(at) != 1:
        raise ValueError(f"{plan} has {len(at)} headings `## Phase {n}`")
    if at[0] + 1 == len(heads):
        raise ValueError(f"{plan} has no phase after {n}; report the unit without --phase")
    this, after = heads[at[0]], heads[at[0] + 1]
    return (f"phase {n}" + (f" ({cell(this[2])})" if this[2].strip() else ""),
            f"**Next:** phase {after[1]} of the same plan" + (f" — {cell(after[2])}" if after[2].strip() else "")
            + stop_gate(text[this.end():after.start()]) + ".")


def next_line(scope, unit, plan=None, blocked=None, gate_open=False):
    """The plan of this scope to take next, and the gate this phase ends at if it waits
    for a person, a deploy or a one-way step (/plan §6.8 step 5). `blocked`: the driver's reason the
    unit stays open, so nothing comes next. `gate_open`: the gate has open problems, which the driver
    may go past (advisory), but the scope is not called ready to close (13.6-cards-r3-07)."""
    if blocked:
        return f"**Next:** {unit} stays open: {cell(blocked)}. Its line of work stops here."
    own = plan or next((os.path.join(scope, n) for n in sorted(os.listdir(scope)) if re.match(re.escape(unit) + r"-.*PLAN\.md$", n)), None)
    spec = importlib.util.spec_from_file_location("next_work", os.path.join(HERE, "next-work.py"))
    nw = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(nw)
    after = ""
    try:  # next-work.py's answer, with this unit counted as done
        rows, found = index_rows(scope), nw.phases(scope)
        left = {u: p["state"] for u, p in found.items() if u != unit and p["state"] not in ("DONE", "ENDED")}
        can = [u for u, s in left.items() if s in ("RUN", "BLOCKED", "AHEAD")
               and all(n == unit or found[n]["state"] == "DONE" for n in found[u]["needs"])]
        can += [u for u, s in left.items() if s == "UNKNOWN"]
        if can:
            after = f"{can[0]} — {cell(rows[can[0]][1]) if can[0] in rows else 'no index row'}"
        elif left:
            after = "nothing can start yet: " + ", ".join(f"{u} {s}" for u, s in left.items())
    except Exception as e:  # whatever a damaged record raises, the report is still written
        after = f"not known, a record could not be read ({cell(str(e) or type(e).__name__)})"
    gate = ""
    if own:
        try:
            with open(own, encoding="utf-8") as fh:
                gate = stop_gate(fh.read())
        except (OSError, ValueError) as e:
            gate = f". Whether this phase ends at a gate is not known: its plan could not be read ({cell(str(e))})"
    last = ("no phase after this one" if gate else "no plan left in this scope, but the problems above are open"
            if gate_open else "no phase left in this scope")
    return "**Next:** " + (after or last) + gate + "."


def folded(title, *sections):
    out = ["<details>", f"<summary>{title}</summary>", ""]
    for sec in sections:
        out += [*sec, ""]
    return out + ["</details>", ""]


CHANGED = re.compile(r"(screen|data|contract):\s*\S")


def changed_section(changed):
    """What the user would want to know changed: a list to read, never a card (/plan §6.9)."""
    return ["**Changed screens, data and contracts:**", "",
            *([f"- {cell(c)}" for c in changed] or ["- none named by the driver"]), ""]


def render(scope, unit, projects, plan=None, phase=None, changed=(), blocked=None):
    gate = read_gate(scope, unit, projects)
    gate_open = bool(gate.get("blocks")) or gate["verdict"] not in ("pass", "advisory", "not-judged", "predates-gate")
    verify, path, problem = verify_text(scope, unit, projects)
    logs = review_logs(scope, unit)
    try:  # where driver-merge.py's log_merge writes it
        merges, merge_problem = records(os.path.join(vl.evidence_dir(scope, projects), f"merges-{unit}.jsonl"),
                                        "merge log")
    except vl.ContractError as e:
        merges, merge_problem = None, f"Merge log not read: {cell(str(e).splitlines()[0])}"
    rows = rows_section(scope, unit)
    head = [f"# Phase report — {unit}", "", outcome(unit, gate, logs, merges), "", "**Not covered:**", "",
            *gaps(gate, logs, verify, problem, rows, merge_problem), "",
            *changed_section(changed), next_line(scope, unit, plan, blocked, gate_open), ""]
    if phase is not None:
        label, after = earlier_phase(plan, phase)
        after = next_line(scope, unit, plan, blocked) if blocked else after
        head = [f"# Phase report — {unit}, {label}", "",
                f"**Outcome:** {unit} {label} has ended; nothing in it is reviewed or verified yet.", "",
                "**Not covered:**", "",
                f"- Review and verify: both run once for {unit}, at the end of its last phase",
                *[f"- {name}: {why}" for name, _, why in logs if why and not why.startswith("No ")],
                *([f"- {merge_problem}"] if merge_problem and not merge_problem.startswith("No ") else []),
                "", *changed_section(changed), after, ""]
    lines = [*head,
             *folded("1. Checks", rows, gate_section(gate), verify_section(verify, path, problem)),
             *folded("2. Review", review_section(logs)),
             *folded("3. Decided without you", rejections_section(logs), decisions_section(scope, unit, logs),
                     merges_section(merges, merge_problem)),
             f"Generated {datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%MZ')} from {scope}"]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--scope", required=True)
    ap.add_argument("--unit", required=True)
    ap.add_argument("--plan")
    ap.add_argument("--phase", type=int)
    ap.add_argument("--projects", default=vl.PROJECTS)
    ap.add_argument("--changed", action="append", default=[], metavar="screen|data|contract: WHAT")
    ap.add_argument("--blocked", metavar="WHY", help="what keeps the unit open; its line of work stops here")
    ap.add_argument("--no-write", action="store_true")
    a = ap.parse_args(argv)
    scope = os.path.abspath(os.path.expanduser(a.scope))
    if not os.path.isdir(scope):
        print(f"phase-report: no scope folder {scope}", file=sys.stderr)
        return 2
    if a.phase is not None and not a.plan or a.plan and not os.path.isfile(a.plan):
        print(f"phase-report: {f'no plan file {a.plan}' if a.plan else '--phase needs --plan <plan file>'}", file=sys.stderr)
        return 2
    bad = [c for c in a.changed if not CHANGED.match(c)]
    if bad:
        print(f"phase-report: --changed wants `screen: …`, `data: …` or `contract: …`, got {bad[0]!r}", file=sys.stderr)
        return 2
    if a.blocked is not None and not a.blocked.strip():
        print("phase-report: --blocked wants what blocks the unit, got nothing", file=sys.stderr)
        return 2
    try:
        text = render(scope, a.unit, a.projects, a.plan, a.phase, a.changed, a.blocked)
    except ValueError as e:  # earlier_phase's; a ContractError is handled where it is raised
        print(f"phase-report: {e}", file=sys.stderr)
        return 2
    sys.stdout.write(text)
    if a.no_write:
        return 0
    try:
        name = a.unit if a.phase is None else f"{a.unit}-p{a.phase}"
        path = vl.evidence_file(scope, f"phase-report-{name}.md", a.projects)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        with open(path, encoding="utf-8") as fh:
            why = None if fh.read() == text else f"{path} did not read back"  # ARCHITECTURE §3.9
    except (OSError, vl.ContractError) as e:
        why = str(e)
    if why:
        print(f"phase-report: the report above is NOT saved — {why}", file=sys.stderr)
        return 3
    print(f"report: {path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
