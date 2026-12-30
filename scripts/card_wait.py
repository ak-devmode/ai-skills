#!/usr/bin/env python3
"""card_wait.py: a card its phase cannot go on without counts as waiting time (scope 13.2, Task 2.1).

Approach: the queue says when a card waited (`waits` in its view: [{"phase", "from", "to"}], `to`
null while it lasts). `record(cards)` writes each wait that is over into the phase's times.jsonl
beside its plan, start and end in one append, in the form phase-clock.py reads. What is already
there is not written again, and one saved twice still counts once, as the clock counts overlaps once.

It is a rough figure on a chart. So `record` returns nothing and never raises: a failure is one
printed line, and the next call tries again. A phase whose clock has not started on this machine,
or has finished, is left alone. Called by `card.py`: queue contract, section 9.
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

_spec = importlib.util.spec_from_file_location("phase_clock", os.path.join(HERE, "phase-clock.py"))
pc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pc)


def epoch(at):
    t = datetime.datetime.fromisoformat(re.sub(r"\.\d+", "", at).replace("Z", "+00:00"))     # 3.9 reads no short fraction
    if t.tzinfo is None:
        raise ValueError("a time without its zone")
    return int(t.timestamp())


def plans_of(repo):
    """The plans folders of a repo's main checkouts on this machine."""
    found = [r for pat in ("", "*/") for r in glob.glob(os.path.join(glob.escape(vl.PROJECTS), pat + glob.escape(repo)))
             if os.path.isdir(os.path.join(r, ".git"))]
    for r in sorted(found, key=lambda r: (len(r), r)):
        for index in sorted(glob.glob(os.path.join(glob.escape(r), "plans", "PLANS-INDEX.md"))
                            + glob.glob(os.path.join(glob.escape(r), "*", "plans", "PLANS-INDEX.md"))):
            home = os.path.dirname(os.path.dirname(index))
            if home != r and os.path.exists(os.path.join(home, ".git")):
                continue                     # a checkout of another repo that lies inside this one
            yield os.path.dirname(index)


def plan_of(scope, phase):
    """The plan file of `<plans repo>/<number>`'s phase in this machine's main checkout, or None."""
    for plans in plans_of(scope.rsplit("/", 1)[0]):
        plan = pc.plan_files(plans).get(phase)
        if plan:
            return os.path.realpath(plan)
    return None


def one(card_id, plan, wait):
    scope, phase = os.path.dirname(plan), wait["phase"]
    recs = pc.read(scope)
    st = pc.state(recs, phase)
    if not st or not st["began"] or st["ended"] \
            or any(r["unit"] == phase and r["event"] == "wait" and r.get("card") == card_id for r in recs):
        return
    begin, end = max(epoch(wait["from"]), st["began"]), epoch(wait["to"])
    if begin < end:
        pc.save(scope, [{"event": ev, "unit": phase, "at": at, "card": card_id} for ev, at in (("wait", begin), ("resume", end))])


def record(cards):
    for n, card in enumerate(cards, 1):
        try:
            for wait in card["waits"]:
                plan = wait["to"] and plan_of(card["scope"], wait["phase"])
                if plan:
                    one(card["id"], plan, wait)
        except (vl.ContractError, OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as exc:
            print(f"card_wait: waiting time of card {n} of {len(cards)} not saved: {' '.join(str(exc).split())}", file=sys.stderr)
