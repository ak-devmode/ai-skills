#!/usr/bin/env python3
"""card_wait.py: a card its phase cannot go on without counts as waiting time (scope 13.2, Task 2.1).

Approach: phase-clock.py already has `wait` and `resume`; this only calls them at the right moment.
A note per waiting card in ~/.local/state/decision-queue/waits/ keeps its plan file, so the machine
that raised it can stop the clock later, whoever owns the scope by then.

  start(card, plan)      when raised, from created_at; and again at phase-end with the next plan
  start(card, plan, at)  when Alex undoes a ruling's use, from that moment
  stop(card_id, at)      when it has left `open` or `carried`; `at` is that event's time
  waiting()              the notes, [{"card", "plan", "at"}]: the cards the collector looks up

Both calls may be repeated. The collector calls `again(note)` for each card still open, because the
next phase's clock may not run yet when phase-end starts the wait; the clock counts from its own start.
A card counts once per phase. A clock that fails prints a line; neither call ever raises for it.
"""
import datetime
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CARD = re.compile(r"cd-[0-9a-f]{12,}")
UNIT = re.compile(r"(\d+\.\d+)")


def folder():
    return os.path.join(os.path.expanduser(os.environ.get("DECISION_QUEUE_STATE")
                                           or "~/.local/state/decision-queue"), "waits")


def note_path(card_id):
    if not CARD.fullmatch(card_id):
        raise ValueError("not a card id")
    return os.path.join(folder(), card_id + ".json")


def epoch(at):
    t = datetime.datetime.fromisoformat(re.sub(r"\.\d+", "", at).replace("Z", "+00:00"))     # 3.9 reads no short fraction
    if t.tzinfo is None:
        raise ValueError("a time without its zone")
    return int(t.timestamp())


def waits(plan, card_id):
    """(this card waits now, it has waited before) in the plan's phase."""
    unit, now, before = UNIT.match(os.path.basename(plan)), False, False
    path = os.path.join(os.path.dirname(os.path.realpath(plan)), "times.jsonl")
    if not unit or not os.path.exists(path):
        return now, before
    with open(path, encoding="utf-8") as fh:
        for r in map(json.loads, filter(str.strip, fh)):
            if r.get("unit") != unit.group(1):
                continue
            if r["event"] == "wait" and r.get("card") == card_id:
                now = before = True
            elif r["event"] == "finish" or r["event"] == "resume" and r.get("card") in (None, card_id):
                now = False
    return now, before


def clock(cmd, plan, card_id, at):
    p = subprocess.run([sys.executable, os.path.join(HERE, "phase-clock.py"), cmd, plan, "--card", card_id,
                        "--now", str(epoch(at))], capture_output=True, text=True, timeout=60)
    if p.returncode:
        raise OSError((p.stderr.strip().splitlines() or [f"exit {p.returncode}"])[-1])


def quietly(card_id, step):
    """Run `step`; a failure is one printed line and False."""
    try:
        step()
        return True
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as exc:
        print(f"card_wait: waiting time not saved for {card_id}: {exc}", file=sys.stderr)
        return False


def again(note):
    """Start the clock for a card that still waits, unless this phase counted it already."""
    def step():
        if not waits(note["plan"], note["card"])[1]:
            clock("wait", note["plan"], note["card"], note["at"])
    return quietly(note.get("card"), step)


def start(card, plan, at=None):
    if not card.get("blocks_phase") or card.get("ruling") and at is None:     # a ruling answered it at once
        return True
    note = {"card": card["id"], "plan": os.path.realpath(plan), "at": at or card["created_at"]}

    def step():
        path = note_path(note["card"])
        os.makedirs(folder(), mode=0o700, exist_ok=True)
        with open(path + ".new", "w", encoding="utf-8") as fh:
            json.dump(note, fh)
        os.replace(path + ".new", path)
    return quietly(note["card"], step) and again(note)


def stop(card_id, at):
    """The note goes only once the clock has it, so a failed stop is tried again with the same `at`."""
    def step():
        path = note_path(card_id)
        if not os.path.exists(path):
            return
        with open(path, encoding="utf-8") as fh:
            plan = json.load(fh)["plan"]
        if waits(plan, card_id)[0]:
            clock("resume", plan, card_id, at)
        os.remove(path)
    return quietly(card_id, step)


def waiting():
    out = []
    try:
        found = sorted(n for n in os.listdir(folder()) if n.endswith(".json"))
    except FileNotFoundError:
        return out
    for name in found:
        def step(path=os.path.join(folder(), name)):
            with open(path, encoding="utf-8") as fh:
                note = json.load(fh)
            out.append({k: note[k] for k in ("card", "plan", "at")})
        quietly(name[:-5], step)
    return out
