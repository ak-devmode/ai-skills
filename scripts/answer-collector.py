#!/usr/bin/env python3
"""answer-collector.py: tells this machine's agents that Alex answered, and sends what they could not (scope 13.2, Task 2.2).

Approach: started at login (scripts/login/), it loops every 5 seconds over three things:
  1. the outbox, by the same function card.py uses;
  2. the answered, unread cards whose owner is a terminal of this machine, and those whose words a
     `read` fetched while nobody was looking (unshown/);
  3. for each, one line typed to that terminal: `card <id> was answered`. Never the question or the
     answer: the agent gets the words from `card.py read`.
Before typing, and again while a person's draft holds the line back, it makes sure whose terminal it is
(dispatch log, and the take-over kept in turns/), that the card is still its driver's, and that the agent
is at its input line (herdr-ui.py). If not, nothing is typed and the card shows why. The line is said again
after 2 minutes, then every 10.
What was said when is kept in memory: a restart says it once more, which does no harm.

Usage: answer-collector.py [--once]        --once: one round, then exit
Exit:  only by a signal; a round that fails is printed and the next one tries again
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import card  # noqa: E402

EVERY, FIRST, THEN, LOOK = 5, 120, 600, 30        # seconds: a round, the second telling, later ones, and a look at a blocked one


def not_its_driver(view, term):
    """'' when this terminal belongs to the driver of the card's scope, else why not."""
    if card.number(view["scope"]) == "0":
        return "" if view["asked_by"] == view["owner"] else "this terminal did not ask it"
    why = card.load("packet").lane_refusal(term)
    if why:
        return why
    log, own = card.load("dispatch-log"), []
    try:
        for rec in log.records(term, os.path.expanduser(log.LOG), log.this_host()):
            own = own + [rec] if rec.get("kind") == "driver" else []
    except (OSError, ValueError) as exc:
        return f"the dispatch log cannot be read ({exc})"
    last = own[-1].get("session") if own else None
    drives = any(r.get("scope") == view["scope"] and r.get("session") == last for r in own)
    took = any((h["terminal"], h["scope"], h["session"], h["turn"]) == (term, view["scope"], last, view["turn"]) for _, h in card.files("turns"))
    return "" if drives and took else f"no driver of {view['scope']} is known in terminal {term}"


def tell(view):
    """Type the line. '' or why not; None when the card has moved on, or the queue is gone: the next round sees what is so then."""
    term = view["owner"].split("/", 1)[1]
    ui, moved = card.load("herdr-ui"), []

    def stale():
        why = not_its_driver(view, term)
        now = card.get(f"/api/cards/{view['id']}")
        read = lambda v: (v["delivery"] or {}).get("result") == "read"          # one from unshown() was read before this round
        printed = "file" in view and not os.path.exists(view["file"])
        if printed or not now or any(now[k] != view[k] for k in ("state", "owner", "turn")) or read(now) and not read(view):
            moved.append(now)
            return "the card has moved on"
        return why
    try:
        ui.for_address(term).nudge(term, f"card {view['id']} was answered", stale)
    except ui.Stop as exc:
        return None if moved else " ".join(str(exc).split())[:200]
    return ""


def unshown(machine):
    """Cards whose `read` went out but whose words no agent has seen yet."""
    out = []
    for path, i in card.files("unshown"):
        if time.time() - i["at"] < LOOK:
            continue                              # card.py is about to print them
        view = card.get(f"/api/cards/{i['card']}")
        if view and view["state"] == "answered" and view["turn"] == i["body"]["turn"]:
            out.append({**view, "file": path})    # card.py drops it once it has printed the words
        elif view:
            card.drop(path)                       # settled, or another driver's now
    return [v for v in out if (v["owner"] or "").startswith(machine + "/")]


def round_(due):
    """One round. `due`: {(card, turn): [next time, times told]}. False when the queue does not answer."""
    card.deliver()
    machine, now = card.load("herdr-ui").this_machine(), time.time()
    got = card.get("/api/cards", machine=machine, unread=1)
    if got is None:
        return False
    waiting = {(v["id"], v["turn"]): v for v in [*got["cards"], *unshown(machine)]}
    for key in set(due) - set(waiting):
        del due[key]
    for key, view in waiting.items():
        seen = due.setdefault(key, [0, 0])
        if now < seen[0]:
            continue
        try:
            why = tell(view)
        except Exception as exc:                  # one odd card must not keep the others from being told
            why = f"the collector failed: {type(exc).__name__}: {exc}"[:200].replace("\n", " ")
        if why is None:
            continue
        if why:
            seen[0] = now + LOOK
        else:
            seen[1] += 1
            seen[0] = now + (FIRST if seen[1] == 1 else THEN)
        if why:           # Said already? A report still on its way decides, whoever sends it, else what the card shows now: in this order,
                          # for it may arrive in between.
            last = [i["body"] for _, i in card.files("outbox") if i["path"].endswith("/delivery") and (i["card"], i["body"].get("turn")) == key]
            if why == (last[-1] if last else (card.get(f"/api/cards/{view['id']}") or view)["delivery"] or {}).get("why"):
                continue
        print(f"{card.utc()} {view['id']} {view['owner']}: {why or 'told'}", flush=True)
        body = {"id": card.new_id("ev-"), "by": view["owner"], "turn": view["turn"], "result": "blocked" if why else "told", **({"why": why} if why else {})}
        card.deliver(card.item(f"/api/cards/{view['id']}/delivery", body, view["scope"], view["id"], view["owner"]))
    return True


def main(argv):
    if argv not in ([], ["--once"]):
        print(__doc__, file=sys.stderr)
        return 2
    due, up = {}, None
    while True:
        try:
            now_up = round_(due)
            if now_up != up:
                print(f"{card.utc()} the queue {'answers' if now_up else 'does not answer'}", flush=True)
            up = now_up
        except Exception as exc:
            print(f"{card.utc()} {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        if argv:
            return 0
        time.sleep(EVERY)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
