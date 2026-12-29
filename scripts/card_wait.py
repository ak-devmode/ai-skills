#!/usr/bin/env python3
"""card_wait.py: a card its phase cannot go on without counts as waiting time (scope 13.2, Task 2.1).

Approach: the queue says when a card waited (`waits` in its view: [{"phase", "from", "to"}], `to`
null while it lasts). This finds the phase's plan and calls phase-clock.py's `wait` and `resume`,
then reads the clock's file back. Nothing is kept here: every call works from what the clock
already has, so any call may be repeated, on any machine, in any order.

  record(view)     every wait of a card as the queue shows it. The collector calls it for each card
                   that waits or has changed; card-contract.md section 9
  start(card)      when raised, before the queue has it
  stop(card, at)   when the queue refused the raise

All return True when there is nothing left to do, False (and one printed line) when the same call
has to be made again. They never raise for a clock or a file that fails. A phase whose clock does
not run on this machine is skipped: another machine times it, or it has not started, and a card
that still waits comes round again. A wait counts from the clock's start at the earliest.
"""
import datetime
import glob
import importlib.util
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import verify_lib as vl  # noqa: E402

CLOCK = os.path.join(HERE, "phase-clock.py")
_spec = importlib.util.spec_from_file_location("phase_clock", CLOCK)
pc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pc)


def epoch(at):
    t = datetime.datetime.fromisoformat(re.sub(r"\.\d+", "", at).replace("Z", "+00:00"))     # 3.9 reads no short fraction
    if t.tzinfo is None:
        raise ValueError("a time without its zone")
    return int(t.timestamp())


def plan_of(scope, phase):
    """The plan file of `<plans repo>/<number>`'s phase in this machine's main checkout, or None."""
    repo = scope.rsplit("/", 1)[0]
    found = [r for pat in ("", "*/") for r in glob.glob(os.path.join(glob.escape(vl.PROJECTS), pat + glob.escape(repo)))
             if os.path.isdir(os.path.join(r, ".git"))]
    for r in sorted(found, key=lambda r: (len(r), r)):
        for index in sorted(glob.glob(os.path.join(glob.escape(r), "plans", "PLANS-INDEX.md"))
                            + glob.glob(os.path.join(glob.escape(r), "*", "plans", "PLANS-INDEX.md"))):
            plan = pc.plan_files(os.path.dirname(index)).get(phase)
            if plan:
                return os.path.realpath(plan)
    return None


def records(plan, phase):
    return [r for r in pc.read(os.path.dirname(plan)) if r["unit"] == phase]


def clock(cmd, plan, phase, card_id, at):
    """Run the clock and read back that it saved: it also exits 0 when it did not."""
    def count():
        return sum(r["event"] == cmd and r.get("card") == card_id for r in records(plan, phase))
    before = count()
    p = subprocess.run([sys.executable, CLOCK, cmd, plan, "--card", card_id, "--now", str(at)],
                       capture_output=True, text=True, timeout=60)
    if p.returncode or count() == before:
        raise OSError((p.stderr.strip() or p.stdout.strip() or f"exit {p.returncode}").splitlines()[-1])


def one(card_id, plan, wait):
    phase, begin, end = wait["phase"], epoch(wait["from"]), wait["to"] and epoch(wait["to"])
    recs = records(plan, phase)
    st = pc.state(recs, phase)
    if not st or not st["began"]:
        return
    had = any(r["event"] == "wait" and r.get("card") == card_id for r in recs)
    begin = max([begin] + [r["at"] for r in recs if r["event"] == "start"])
    if st["ended"]:            # finishing closed what was open; its hours are written and stay
        if not had and begin < min(end or st["ended"], st["ended"]):
            print(f"card_wait: {card_id} waited in {phase}, which finished before that was recorded: not counted",
                  file=sys.stderr)
        return
    if card_id not in st["open"]:
        if end is not None and (had or end <= begin):
            return
        clock("wait", plan, phase, card_id, begin)      # also again, when the phase was finished and started again
        st = pc.state(records(plan, phase), phase)
    if end is not None:
        clock("resume", plan, phase, card_id, max(end, st["open"][card_id]))


def record(view):
    ok = True
    for wait in view["waits"]:
        try:
            plan = plan_of(view["scope"], wait["phase"])
            if plan:
                with vl.locked(os.path.join(os.path.dirname(plan), "card_wait")):     # agent and collector at once
                    one(view["id"], plan, wait)
        except (vl.ContractError, OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as exc:
            print(f"card_wait: waiting time not saved for {view['id']}: {' '.join(str(exc).split())}", file=sys.stderr)
            ok = False
    return ok


def start(card, to=None):
    waiting = card["blocks_phase"] and "ruling" not in card        # a ruling answers it at once
    return record({"id": card["id"], "scope": card["scope"],
                   "waits": [{"phase": card["phase"], "from": card["created_at"], "to": to}] if waiting else []})


def stop(card, at):
    return start(card, at)
