#!/usr/bin/env python3
"""card-hook.py: what an agent must know about its cards, at its start and at every turn (scope 13.2, Task 2.3).

Approach: one script for Claude and Codex, as both send the event as JSON on stdin and take the same reply.
  SessionStart, UserPromptSubmit   adds to the agent's context: a scope it no longer owns, cards that are answered but not
                                   decided, cards that wait for Alex, refused writes. Nothing to say: no output, and an
                                   agent without a scope or a refused write costs no call to the queue
  Stop                             a lane is not done while the outbox holds anything for its scope: it is sent back to work
It never prints an answer: the words come from `card.py read`. Any failure is silence and exit 0, so it cannot stop an agent.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
TOOL = "~/Projects/ai-skills/scripts/card.py"
QUICK = 2                                         # seconds for the queue: the agent waits meanwhile
DOWN = "The decision queue does not answer, so whether cards were answered, or somebody else took over your scope, is not known."


def scope_lines(card, h, sessions):
    """What to say about one scope this terminal took over; None when the queue does not answer."""
    scope = h["scope"]
    outside = card.number(scope) == "0"
    if not outside:
        seen = card.get(f"/api/scopes/{scope}", QUICK)
        if seen is None:
            return None
        if seen["turn"] != h["turn"]:
            if h["session"] in sessions:
                return [f"You no longer own {scope}: {seen['owner'] or 'nobody'} has it. Stop work on it and tell Alex."]
            card.drop(card.turn_file(scope))      # an earlier conversation's, and over
            return []
        if h["session"] not in sessions:
            return [f"An earlier conversation in this terminal drove {scope}. If you drive it now: {TOOL} take-over {scope}"]
    got = card.get("/api/cards", QUICK, scope=scope, state=card.WAITING)
    if got is None:
        return None
    me = card.address()
    cards = [v for v in got["cards"] if not outside or v["asked_by"] == me]
    if outside and not cards:
        if not any(i["scope"] == scope and i["by"] == me for _, i in card.files("outbox")):
            card.drop(card.turn_file(scope))      # nothing left to remind of
        return []
    say = lambda v: f"  {v['id']}  {v['summary']['question']}"
    gone = [v for v in cards if v["kind"] == "promotion" and not v.get("waited")]
    pressed = [v for v in cards if v["state"] == "answered" and v["kind"] == "promotion" and v not in gone]
    answered = [v for v in cards if v["state"] == "answered" and v["kind"] != "promotion"]
    waiting = [v for v in cards if v["state"] != "answered" and v not in gone]
    out = []
    if answered:
        out += [f"Alex answered these cards of {scope}, and they are not decided yet. For each: {TOOL} read ID, act on his words, then "
                f"{TOOL} decide ID \"...\""] + [say(v) for v in answered]
    if pressed:
        out += [f"Alex pressed on these production cards of {scope}. Wait: the ship.py run that asked takes the press and closes the card:"]
        out += [say(v) for v in pressed]
    if gone:
        out += [f"No ship.py run waits at these production cards of {scope}, so a press there does nothing. Look in the journal of the run that asked. "
                f"A decision there (prod-confirm or prod-declined, a no too) belongs on its card: `ship.py resume` of that run sends it, and where that cannot be, "
                f"{TOOL} decide ID \"what it says\". Only when that run is over and its journal has no decision: {TOOL} expire ID \"...\", and tell Alex:"] + [say(v) for v in gone]
    if waiting:
        out += [f"Cards of {scope} that wait for Alex (go on with other work):"] + [say(v) for v in waiting]
    return out


def reminder(card, sessions):
    out = []
    for h in card.held():
        lines = scope_lines(card, h, sessions)
        if lines is None:
            out.append(DOWN)
            break
        out += lines
    refused = card.mine("refused")
    if refused:
        out += [f"The queue refused these. Deal with each, then {TOOL} clear ID:"] + [f"  {card.line(i)}" for i in refused]
    return "\n".join(out)


def reply(event):
    """The hook's answer as an object, or None."""
    import card
    name = event.get("hook_event_name")
    if name == "Stop":
        left = card.mine("outbox")
        if left and card.lane():
            return {"decision": "block", "reason": f"You are not done: {len(left)} of your scope's writes to the decision queue are not sent yet. "
                                                   f"Run {TOOL} send --wait 540" + "".join(f"\n  {card.line(i)}" for i in left if "broken" in i)}
    elif name in ("SessionStart", "UserPromptSubmit"):
        text = reminder(card, {event.get("session_id"), card.session()} - {None, ""})
        if text:
            return {"hookSpecificOutput": {"hookEventName": name, "additionalContext": text}}
    return None


def main():
    try:
        out = reply(json.load(sys.stdin))
        if out:
            print(json.dumps(out))
    except (Exception, SystemExit):
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
