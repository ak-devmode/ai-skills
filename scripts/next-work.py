#!/usr/bin/env python3
"""What a driver can take next in a scope, and what waits for Alex (scope 13.3, /plan §6.10).

Approach: records only, never a guess. A phase's state is its index row; what it needs first is its
plan's `**Depends on:**` line (`nothing`, or phase numbers of this scope, an optional ` — why` after
them); what waits for Alex is a `⏸` row or an open wait in times.jsonl. RUN means only that nothing
before the phase is open: /plan §5.3 still says whether its plan may run. A phase whose records do not
say is UNKNOWN with the reason: read its plan and decide, never skip it. AHEAD means every unfinished
phase it needs is parked: it is not work to take unless /plan §6.11 lets the driver build ahead. Open
packets are read from this checkout's outbox and each lane's; cards in the inbox are `card.py list`'s.

Usage:  next-work.py --scope DIR [--outbox DIR]... [--json]
          --outbox: a lane's outbox, repeatable, read beside the own one ($PACKET_OUTBOX, else this checkout's)
Exit:   0 something to take: RUN or UNKNOWN · 1 nothing left without Alex, or only phases
        already running: the last line says which · 2 usage or an unreadable record · 3 every phase is Done
"""
import argparse
import glob
import importlib.util
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import verify_lib as vl  # noqa: E402

NEEDS = re.compile(r"^\*\*Depends on:\*\*[ \t]*(.*?)[ \t]*$", re.M)
PLAN = re.compile(r"(\d+\.\d+)-.*PLAN\.md$")
# The status is the start of the cell; what follows is a free-text reason, which may hold any mark.
DONE = re.compile(r"^[\s*]*✅|^[\s*]*done\b", re.I)
WAITS = re.compile(r"^[\s*]*⏸|^[\s*]*(waiting|parked)\b", re.I)
RUNNING = re.compile(r"^[\s*]*[🔄🚧]|^[\s*]*in progress\b", re.I)
READY = re.compile(r"^\W*(draft|stub|ready|scoped)\b", re.I)
ENDED = re.compile(r"^[\s*]*[⛔↪]|^\W*(superseded|cancelled|dropped|carried)\b", re.I)
ORDER = ("RUN", "AHEAD", "UNKNOWN", "RUNNING", "BLOCKED", "WAITING")


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), os.path.join(HERE, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def key(unit):
    return tuple(int(x) for x in unit.split("."))


def needs(text, unit, units):
    """(phase numbers it needs first, None) or (None, why its plan does not say)."""
    lines = NEEDS.findall(text)
    if len(lines) != 1:
        return None, "its plan has no `**Depends on:**` line" if not lines else "its plan has two `**Depends on:**` lines"
    said = re.split(r"\s+—\s+", lines[0], maxsplit=1)[0].strip().rstrip(".")
    if said.lower() == "nothing":
        return [], None
    found = re.split(r"\s*,\s*|\s+and\s+", said)
    if not all(re.fullmatch(r"\d+\.\d+", f) for f in found):
        return None, f"its `**Depends on:**` line reads {said!r}, not `nothing` or phase numbers"
    wrong = [f for f in found if f not in units or f == unit]
    return (None, f"it depends on {', '.join(wrong)}, no other phase of this scope") if wrong else (found, None)


def phases(scope):
    """{unit: {state, why, needs}} for every phase with an index row or a plan file."""
    rows, clock = load("phase-report").index_rows(scope), load("phase-clock")
    times, number = clock.read(scope), re.match(r"\d+", os.path.basename(scope))
    plans = {m[1]: n for n in sorted(os.listdir(scope)) for m in [PLAN.match(n)] if m}
    rows = {u: r for u, r in rows.items() if number and u.split(".")[0] == number[0] or u in plans}
    units, out = set(rows) | set(plans), {}
    for u in sorted(units, key=key):
        status = rows.get(u, ("",))[0]
        waits = sorted((clock.state(times, u) or {"open": {}})["open"])
        if DONE.search(status) or ENDED.search(status):
            state, why = ("DONE" if DONE.search(status) else "ENDED"), status
        elif WAITS.search(status) or waits:
            state, why = "WAITING", status + "".join(f" · card {c}" for c in waits if c)
        elif RUNNING.search(status):
            state, why = "RUNNING", status
        elif READY.search(status):
            state, why = "READY", status
        else:
            state, why = "UNKNOWN", f"its index row reads {status!r}" if u in rows else "it has no index row"
        first, unsaid = [], None
        if state == "READY":
            if u in plans:
                with open(os.path.join(scope, plans[u]), encoding="utf-8") as fh:
                    first, unsaid = needs(fh.read(), u, units)
            else:
                unsaid = "it has no plan file"
        out[u] = {"state": "UNKNOWN" if unsaid else state, "why": unsaid or why, "needs": first or []}
    for u, p in out.items():
        if p["state"] != "READY":
            continue
        left = {n: out[n]["state"] for n in p["needs"] if out[n]["state"] != "DONE"}
        if not left:
            p.update(state="RUN", why="nothing before it is open")
        elif "ENDED" in left.values():
            p.update(state="UNKNOWN", why="it depends on a phase that ended without Done: "
                     + ", ".join(n for n in left if left[n] == "ENDED"))
        elif set(left.values()) == {"WAITING"}:
            p.update(state="AHEAD", why="waits only for parked " + ", ".join(left))
        else:
            p.update(state="BLOCKED", why="after " + ", ".join(left))
    return out


def cards(number, boxes):
    """(open cards of this scope, open cards that name no phase of any scope)."""
    mine, other = [], []
    for box in boxes:
        for path in sorted(glob.glob(os.path.join(box, "*.state.json"))):
            with open(path, encoding="utf-8") as fh:
                status = json.load(fh).get("status")
            if status not in ("open", "closed", "stale"):
                raise ValueError(f"{path} has status {status!r}")
            if status != "open":
                continue
            with open(path[:-len(".state.json")] + ".json", encoding="utf-8") as fh:
                doc = json.load(fh)
            m = re.match(r"(\d+)(?=[.\-]|$)", str(doc.get("unit") or ""))
            card = {"id": os.path.basename(path)[:-len(".state.json")], "unit": doc.get("unit"),
                    "door": doc.get("door"), "title": doc.get("title")}
            if not m:
                other.append(card)
            elif m[1] == number:
                mine.append(card)
    return mine, other


def default_boxes():
    if os.environ.get("PACKET_OUTBOX"):
        return [os.environ["PACKET_OUTBOX"]]
    p = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return [os.path.join(p.stdout.strip(), ".decision-queue", "outbox")] if p.returncode == 0 else []


def verdict(states):
    """(exit code, the last line)."""
    if "RUN" in states or "UNKNOWN" in states:
        return 0, "NEXT: take a RUN phase; for UNKNOWN read its plan; AHEAD only as /plan §6.11 allows"
    if set(states) <= {"DONE", "ENDED"}:
        return 3, "ALL DONE: no phase is left in this scope"
    if "RUNNING" in states:
        return 1, "RUNNING ONLY: nothing new to take; carry on with what is running"
    if "WAITING" in states:
        return 1, "NOTHING LEFT WITHOUT ALEX: show him everything that waits, together (/plan §6.10)" + (
            "; first see whether /plan §6.11 lets you build an AHEAD phase" if "AHEAD" in states else "")
    return 1, "STUCK: these phases wait for each other; their `**Depends on:**` lines are wrong"


def main(argv):
    ap = argparse.ArgumentParser(prog="next-work.py")
    ap.add_argument("--scope", required=True)
    ap.add_argument("--outbox", action="append", default=[])
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    scope = os.path.realpath(os.path.expanduser(a.scope))
    if not os.path.isdir(scope):
        print(f"next-work: no scope folder at {scope}", file=sys.stderr)
        return 2
    named = a.outbox + [b for b in [os.environ.get("PACKET_OUTBOX")] if b]
    missing = [b for b in named if not os.path.isdir(b)]
    if missing:
        print(f"next-work: no outbox at {', '.join(missing)}", file=sys.stderr)
        return 2
    try:
        found = phases(scope)
        number = re.match(r"\d+", os.path.basename(scope))
        boxes = dict.fromkeys(os.path.realpath(b) for b in default_boxes() + a.outbox)
        mine, other = cards(number[0] if number else "", boxes)
    except (OSError, ValueError, AttributeError, KeyError, TypeError, vl.ContractError) as e:
        print(f"next-work: a record could not be read: {e}", file=sys.stderr)
        return 2
    if not found:
        print(f"next-work: no phase in {scope}: no index row and no plan file", file=sys.stderr)
        return 2
    code, last = verdict([p["state"] for p in found.values()])
    if a.json:
        print(json.dumps({"phases": found, "cards": mine, "unplaced_cards": other, "exit": code, "next": last},
                         ensure_ascii=False, indent=1))
        return code
    for state in ORDER:
        for u, p in found.items():
            if p["state"] == state:
                print(f"{state:<8} {u}  {p['why']}")
    for c in mine:
        print(f"CARD     {c['id']}  {c['unit']} ({c['door']}): {c['title']}")
    for c in other:
        print(f"CARD?    {c['id']}  names no phase ({c['unit']}): {c['title']}")
    print(last)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
