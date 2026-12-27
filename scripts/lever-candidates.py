#!/usr/bin/env python3
"""lever-candidates.py — /closeout's writer for the `## Lever candidates` section of a
project's plans/TO-DO.md (templates/verify-contracts.md §4.9).

Approach: a lever (a tool that makes a class of gap checkable) is built on its second
sighting, never its first. Deciding "is this a second sighting" has one right answer, so
it is code. For every gated unit of the scope, take its latest final verdict run and the
candidates `verify_lib.levers()` derives from it (the judge's, plus one per
inconclusive / unreachable check), each keyed by `lever_id`. Upsert one TO-DO item per
lever_id; every sighting is a line naming scope + run. A sighting already recorded for
the same scope and run is a no-op, so re-running closeout changes nothing. A different run
of the *same* scope adds a line but never counts: re-verifying an unfixed gap would
otherwise manufacture its own second sighting. The same lever_id from a **different
scope** flips the item to BUILD NOW. The file is re-read after writing.

A scope with a declared evidence home (§7.4): a candidate's gap, lever and lever_id are evidence
text, so the item goes to the private TO-DO.md beside the home (shared by the scopes whose homes
sit there; in the home itself when that is its repo's root). --todo gets one reference item per
scope: that file's path, and a run_id + check_id line per candidate. Sightings already in --todo
from public scopes count toward the private item. The reverse is not seen: --todo cannot name a
private lever_id.

Usage:  lever-candidates.py --scope DIR --todo FILE [--dry-run]
Output: `private items: <file>` for a declared home, one line per candidate (`new` · `sighting` ·
        `already recorded`), then
        `SECOND SIGHTING: <lever_id> — build the lever now` for each item that just flipped.
Exit:   0 written (or nothing to write) · 2 usage · 3 malformed input / write did not land
"""

import argparse
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_lib as vl  # noqa: E402

HEAD = "## Lever candidates"
NOTE = ("<!-- Written by scripts/lever-candidates.py (verify-contracts.md §4.9). One item per\n"
        "     lever_id; a lever is built on its second sighting, from a different scope. -->")
ITEM = re.compile(r"^- \[[ x]\] \*\*`([a-z0-9-]+)`\*\*")
SIGHT = re.compile(r"^\s+Sighting: (\S+) · run (\S+)")
BUILD = "BUILD NOW (second sighting)"


def scope_label(scope):
    """`<docs repo>/<scope folder>` — unique across projects, stable across archiving."""
    parts = os.path.realpath(scope).split(os.sep)
    docs = parts[parts.index("plans") - 1] if "plans" in parts else "?"
    return f"{docs}/{parts[-1]}"


def collect(scope):
    table = vl.parse_table(os.path.join(scope, "finish-conditions.md"))
    by_id = {r["check_id"]: r for r in table["rows"]}
    units = sorted({r["owner"].split("/")[0] for r in table["rows"]})
    evidence = vl.evidence_dir(scope)
    if units and vl.evidence_home(scope) and not os.path.isdir(evidence):
        # reading none would report "no candidates" when there may be some
        raise vl.ContractError(vl.message(
            "BLOCK", "the declared evidence home does not exist", "the directory the **Evidence:** line names",
            f"no {evidence}", table["path"], "environment", "pull the repo that holds it", f"{vl.CONTRACT} §7.4"))
    out = []
    for u in units:
        recs = vl.read_jsonl(os.path.join(evidence, f"verify-{u}.jsonl"))
        finals = [r for r in recs if r.get("run_state") == "final"]
        if not finals:
            continue
        final = finals[-1]
        raw_path = os.path.join(evidence, f"verify-{u}-judge-{final['run_id']}.json")
        raw = {}
        if os.path.exists(raw_path):
            with open(raw_path, encoding="utf-8") as fh:
                raw = json.load(fh)
        elif not str(final.get("judge", "")).startswith("none "):
            # A model judged this run, so its named levers exist somewhere — reading none
            # would report "no candidates" when there are some (review 5.3-r1-06).
            raise vl.ContractError(vl.message(
                "ERROR", f"judge output for run {final['run_id']} is missing",
                "the raw judge answer judge.py record keeps beside the verdict log", "no such file",
                raw_path, "tooling", f"restore it from git, or re-run /verify {u}", f"{vl.CONTRACT} §4.9"))
        for c in vl.levers(final, raw):
            row = by_id.get(c["check_id"], {})
            c.update(run_id=final["run_id"], touches=f"{row.get('repo', '?')} · {c['check_id']}")
            out.append(c)
    return out


def parse_items(lines, start, end):
    """{lever_id: {"at": line index, "sightings": [(scope, run)], "last": last line index}}"""
    items, cur = {}, None
    for i in range(start, end):
        m = ITEM.match(lines[i])
        if m:
            cur = items.setdefault(m.group(1), {"at": i, "sightings": [], "last": i})
            continue
        if cur is not None and lines[i].startswith("  "):
            cur["last"] = i
            s = SIGHT.match(lines[i])
            if s:
                cur["sightings"].append((s.group(1), s.group(2)))
        elif lines[i].strip():
            cur = None
    return items


def section(lines):
    at = next((i for i, l in enumerate(lines) if l.strip() == HEAD), None)
    if at is None:
        return None, None
    end = next((i for i in range(at + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    return at, end


def private_todo(scope):
    """The private TO-DO.md a declared evidence home's lever items go to, or None without a home."""
    if not vl.evidence_home(scope):
        return None
    home = os.path.realpath(vl.evidence_dir(scope))
    beside = os.path.join(os.path.dirname(home), "TO-DO.md")
    # beside the home only while that is still the repo evidence_dir just accepted
    same = vl.destination(beside)[0] == vl.destination(os.path.join(home, "x"))[0]
    return beside if same else os.path.join(home, "TO-DO.md")


def sightings(text):
    """{lever_id: [(scope, run)]} recorded in a TO-DO.md's lever section."""
    lines = text.splitlines()
    at, end = section(lines)
    return {} if at is None else {k: v["sightings"] for k, v in parse_items(lines, at + 1, end).items()}


def refer(text, cands, label, target):
    """--todo's text with one item for this scope that points at the private file. It holds the
    path, run_ids and check_ids only (§7.2): never the gap, the lever or the judge's lever_id."""
    lines = text.splitlines()
    if section(lines)[0] is None:
        lines += ["", HEAD, "", NOTE, ""]
    at, end = section(lines)
    head = f"Lever candidates of `{label}` — "
    item = next((i for i in range(at + 1, end) if re.match(r"- \[[ x]\] ", lines[i]) and lines[i][6:].startswith(head)), None)
    if item is None:
        while end > at + 1 and not lines[end - 1].strip():
            end -= 1
        lines.insert(end, f"- [ ] {head}text in the private `{target}`")
        item = end
    last = item
    while last + 1 < len(lines) and lines[last + 1].startswith("  "):
        last += 1
    have = set(lines[item + 1:last + 1])
    want = dict.fromkeys(f"      Run {c['run_id']} · check {c['check_id']}" for c in cands)
    lines[last + 1:last + 1] = [x for x in want if x not in have]
    return "\n".join(lines) + "\n"


def read_text(path):
    if not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def write_checked(path, text):
    """Write and read back; raises when the file does not hold what was written."""
    try:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        found = None if read_text(path) == text else "different content on read-back"
    except OSError as exc:
        found = str(exc)
    if found:
        raise vl.ContractError(vl.message(
            "ERROR", "lever-candidate write did not land", "every candidate's sighting in the file", found, path,
            "tooling", "check nothing else is writing the file, then re-run", f"{vl.CONTRACT} §4.9"))


def apply(text, cands, label, today, elsewhere=None):
    """`elsewhere`: {lever_id: [(scope, run)]} already sighted in another file; counted, not copied."""
    lines = text.splitlines()
    at, end = section(lines)
    if at is None:
        lines += ["", HEAD, "", NOTE, ""]
        at, end = section(lines)
    report, flipped = [], []
    for c in cands:
        at, end = section(lines)
        items = parse_items(lines, at + 1, end)
        sight = f"      Sighting: {label} · run {c['run_id']} · {today}"
        it = items.get(c["lever_id"])
        if it is None:
            new = [f"- [ ] **`{c['lever_id']}`** — {c['lever']} · gap: {c['gap']}",
                   f"      Touches: {c['touches']}", sight]
            ins = end
            while ins > at + 1 and not lines[ins - 1].strip():
                ins -= 1
            others = {s for s, _ in (elsewhere or {}).get(c["lever_id"], [])} - {label}
            if others:
                new[0] = new[0].replace("** — ", f"** — {BUILD} — ", 1)
                flipped.append(c["lever_id"])
            lines[ins:ins] = new
            report.append(f"new               {c['lever_id']}  ({c['check_id']}, run {c['run_id']})")
            continue
        if (label, c["run_id"]) in it["sightings"]:
            report.append(f"already recorded  {c['lever_id']}  (run {c['run_id']})")
            continue
        lines.insert(it["last"] + 1, sight)
        scopes = {s for s, _ in it["sightings"] + (elsewhere or {}).get(c["lever_id"], [])} | {label}
        report.append(f"sighting          {c['lever_id']}  ({len(scopes)} scope(s), run {c['run_id']})")
        if len(scopes) >= 2 and BUILD not in lines[it["at"]]:
            lines[it["at"]] = lines[it["at"]].replace("** — ", f"** — {BUILD} — ", 1)
            flipped.append(c["lever_id"])
    return "\n".join(lines) + "\n", report, flipped


def main(argv):
    ap = argparse.ArgumentParser(description="Record lever candidates in TO-DO.md (verify-contracts.md §4.9).")
    ap.add_argument("--scope", required=True)
    ap.add_argument("--todo", required=True)
    ap.add_argument("--dry-run", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as exc:
        return vl.EXIT_USAGE if exc.code else vl.EXIT_PASS
    try:
        cands = collect(a.scope)
        private = private_todo(a.scope)
        if private and os.path.realpath(a.todo) == os.path.realpath(private):
            private = None  # --todo already is the private file: one write, nothing to refer to
    except (vl.ContractError, ValueError, KeyError) as exc:
        print(getattr(exc, "msg", f"  [ERROR] cannot read the scope's verdicts: {exc}"), file=sys.stderr)
        return vl.EXIT_EVAL
    if not cands:
        print("lever candidates: none (no inconclusive or unreachable check, no judge-named lever)")
        return vl.EXIT_PASS
    label = scope_label(a.scope)
    items = private or a.todo  # the file that gets the text
    public, text = read_text(a.todo), read_text(items)
    out, report, flipped = apply(text, cands, label, datetime.date.today().isoformat(),
                                 sightings(public) if private else None)
    writes = [(items, text, out)]
    if private:
        print(f"private items: {private}")
        target = os.path.relpath(private, os.path.realpath(vl.PROJECTS))
        # after the private file, so a reference never names an item that is not there
        writes.append((a.todo, public, refer(public, cands, label, target)))
    print("\n".join(report))
    for lid in flipped:
        print(f"SECOND SIGHTING: {lid} — build the lever now")
    if a.dry_run:
        return vl.EXIT_PASS
    try:
        for path, before, after in writes:
            if after != before:
                write_checked(path, after)
    except vl.ContractError as exc:
        print(exc.msg, file=sys.stderr)
        return vl.EXIT_EVAL
    return vl.EXIT_PASS


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
