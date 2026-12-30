#!/usr/bin/env python3
"""card.py: an agent's side of a decision card (scope 13.2, Task 2.3).

Approach: `docs/card-contract.md` of the queue decides; this is its agent half. Every write but a
take-over is first a file in this machine's outbox, and `deliver` is the one way out of it: it holds
the outbox lock and sends oldest first, for this command and for answer-collector.py alike. So a write
survives a queue that is down, and a write whose reply was lost goes again with the same id.

A driver owns a scope by a take-over and keeps its turn in turns/, tied to its terminal and its
conversation; it sends that one, never one it looks up. Alex's words are printed from the reply to
`read` alone. A read that was sent while nobody was looking keeps its file in unshown/ until its words
have been printed, and the collector goes on telling the agent. Nothing here can answer a card.

Usage:
  card.py raise CARD.json|- [--ruling ID | --ask]   ids, times, addresses, business (in a checkout under ~/Projects; else
                                                    the card names it) and code are filled in; an image's
                                                    `png` may be a file. When Alex has rulings for this business and
                                                    environment it lists them first (exit 3) and wants one of the two
  card.py read ID                                   his exact words. The line "card ID was answered" means: run this
  card.py decide ID "DECISION"                      after acting on his answer
  card.py decide ID "DECISION" --words "HIS WORDS"  he said it in the terminal; two-way cards only
  card.py decide ID --merged                        its pull request is merged (GitHub is asked); two-way merge cards only
  card.py said ID "HIS WORDS"                       one-way: puts his terminal words on the card for him to confirm
  card.py expire ID "WHY"                           no longer needed; an alarm: how it ended
  card.py take-over REPO/N                          this terminal now drives the scope
  card.py phase-end REPO/N PHASE NEXT|none          before the plan is marked Done; exit 1 until it is known there
  card.py list [REPO/N]                             waiting and answered cards, unsent and refused writes
  card.py send [--wait SECONDS]                     send the outbox; with --wait until nothing of this terminal's scope is left.
                                                    Exit 0 says only that: a refused write is printed, and stays in `list`
  card.py clear ID                                  drop a refused write, once dealt with
  card.py selftest --live [--wait SECONDS]          a test card goes to the live inbox, Alex presses, and this terminal is told, reads it and
                                                    closes it. Exit 0 only then; else the step that failed, and whether the test card
                                                    is closed. Without --live: the same on a stand-in, nothing leaves this process
  `-` for any text reads it from stdin. Without the queue, --scope REPO/N says whose card it is when you drive several.
Exit: 0 done, or waiting in the outbox (it says so) · 1 refused or failed · 2 usage · 3 rulings to look at first
      4 this machine has no queue (close_check.no_queue): nothing was written, ask in the terminal.
        take-over, phase-end and list then have nothing to do: one line, exit 0
"""
import argparse
import base64
import contextlib
import datetime
import fcntl
import glob
import hashlib
import http.client
import io
import json
import os
import re
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import card_lint  # noqa: E402

SCOPE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*/(0|[1-9][0-9]*)")
CARD = re.compile(r"cd-[0-9a-f]{12,40}")
DAY = 86400
TIMEOUT = 15
WAITING = "open,carried,answered"
# The contract's tables: the fields of each route's success, and what a refusal is called. A reply that is in neither, as a
# proxy's, does not say what became of the write, so it is sent again.
DONE = {"cards": "id state phase owner turn", "said": "said", "delivery": "delivery", "read": "state answer read_before", "decide": "state",
        "expire": "state", "owner": "owner turn cards", "phase-end": "expired carried answered"}
ENDS = {"decide": "decided", "expire": "expired"}        # any other state is no receipt for it
REFUSED = {400: "invalid too_large not_json", 403: "not_a_press cross_site", 404: "no_ruling not_found",
           409: "id_reused already_answered said_changed not_owner owner_changed wrong_state needs_alex ruling_invalid"}
REFUSED[413] = REFUSED[415] = REFUSED[400]


class Refuse(Exception):
    """Said to the agent; exit 1."""


def load(name):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), os.path.join(HERE, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------- who and where ------------------------------------------------------------------

def terminal():
    ui = load("herdr-ui")
    if ui.clash():
        raise Refuse(f"{ui.clash()}, so whose card this is is unknown")
    t = (os.environ.get("HC_TERMINAL_ID") or os.environ.get("HERDR_PANE_ID") or "").strip()
    if not t:
        raise Refuse("this is not a Herdr terminal, so no answer could reach it")
    return t


def address():
    return f"{load('herdr-ui').this_machine()}/{terminal()}"


def session():
    return load("packet").session_id()


def queue_url():
    """The address, '' when none is set. OSError when the file that names it cannot be read."""
    url = (os.environ.get("DECISION_QUEUE_URL") or "").strip()
    if not url:
        try:
            with open(os.path.expanduser("~/.config/decision-queue/url"), encoding="utf-8", errors="replace") as fh:
                url = fh.readline().strip()
        except FileNotFoundError:
            pass
    return url.rstrip("/") if url.startswith(("http://", "https://")) else ""


def number(scope):
    return scope.rsplit("/", 1)[1]


def check_scope(scope):
    if not SCOPE.fullmatch(scope or ""):
        raise Refuse(f"{scope!r} is not a scope: write <plans repo>/<number>, as docs/13")
    return scope


# ---------- files --------------------------------------------------------------------------

def folder(name):
    """~/.local/state/decision-queue/<name>, for its owner only: outbox, refused, unshown, turns, claims, asked, queues."""
    top = os.path.expanduser("~/.local/state/decision-queue")
    path = os.path.join(top, name)
    for d in (top, path):
        os.makedirs(d, mode=0o700, exist_ok=True)
        os.chmod(d, 0o700)
    return path


@contextlib.contextmanager
def locked():
    """One at a time over the outbox. The lock lies beside it, so whoever shares the one shares the other."""
    with open(os.path.join(os.path.dirname(folder("outbox")), "lock"), "a") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        yield


def write(path, doc):
    tmp = os.path.join(os.path.dirname(path), "." + os.path.basename(path))
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


NONE = type(None)
ITEM = {"at": (int, float), "path": str, "body": dict, "scope": str, "card": (str, NONE), "by": str}
KEPT = {"outbox": ITEM, "refused": {**ITEM, "why": str}, "unshown": ITEM, "claims": {"id": str, "by": str, "from": (str, NONE)},
        "turns": {"scope": str, "terminal": str, "session": str, "turn": (str, NONE)},
        "queues": {"by": str, "url": str}, "asked": {"card": str, "scope": str, "turn": (str, NONE), "by": str}}


def whole(name, doc):
    """Whether a file of this folder holds all that its readers take from it."""
    has = lambda d, shape: isinstance(d, dict) and all(k in d and isinstance(d[k], t) for k, t in shape.items())
    if not has(doc, KEPT[name]) or not SCOPE.fullmatch(doc.get("scope", "x/0")):
        return False
    if "body" not in KEPT[name]:
        return True
    what, card = doc["path"].rsplit("/", 1)[-1], doc["card"]
    at = {"cards": "/api/cards", "phase-end": f"/api/scopes/{doc['scope']}/phase-end"}.get(what, f"/api/cards/{card}/{what}")
    if what not in DONE or doc["path"] != at or not card and what != "phase-end" or name == "unshown" and what != "read":
        return False
    more = {"cards": {"question": str}, "read": {"turn": (str, NONE)}, "phase-end": {"turn": str, "phase": str, "next_phase": (str, NONE)}}
    return has(doc["body"], {"id": str, **more.get(what, {})})


def files(name, bad=None):
    """[(path, its content)] of a folder, oldest first. One that cannot be read is named, left alone and added to `bad`."""
    out = []
    for path in sorted(glob.glob(os.path.join(glob.escape(folder(name)), "*.json"))):
        try:
            with open(path, encoding="utf-8") as fh:
                doc = json.load(fh)
            if not whole(name, doc):
                raise ValueError("not what belongs there")
            out.append((path, doc))
        except FileNotFoundError:
            continue                                     # sent meanwhile
        except (OSError, ValueError) as exc:
            print(f"card.py: {path} cannot be read ({exc})", file=sys.stderr)
            if bad is not None:
                bad.append(path)
    return out


def turn_file(scope, name="turns"):
    return os.path.join(folder(name), f"{terminal()}__{scope}.json".replace("/", "__").replace(":", "-"))


def held():
    """What this terminal took over, in this conversation or an earlier one: [{scope, terminal, session, turn}]."""
    me = terminal()
    return [h for _, h in files("turns") if h["terminal"] == me]


def turn_of(scope):
    """The turn this conversation holds, or None. An earlier conversation in this terminal is another driver."""
    me = session()
    return next((h["turn"] for h in held() if h["scope"] == scope and me and h["session"] == me), None)


def drop(path):
    """Delete a file another run may have deleted first."""
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


# ---------- the queue ----------------------------------------------------------------------

def call(method, path, body=None, timeout=TIMEOUT, url=None):
    """(status, reply). Status 0: no usable reply, so whether it arrived is unknown. `timeout` is for all of it: a socket's own
    starts again at every byte, and the outbox is locked meanwhile. `url`: the queue, where the caller has read which one it is."""
    box, line, late = [(0, {"why": f"no whole reply within {timeout:g} seconds"})], [], threading.Event()
    t = threading.Thread(target=lambda: box.append(ask(method, path, body, timeout, line, late, url)), daemon=True)
    t.start()
    t.join(timeout)
    out = box[-1]
    late.set()
    for s in line if t.is_alive() else []:
        with contextlib.suppress(OSError):
            socket.socket.shutdown(s, socket.SHUT_RDWR)      # ends its read, and so the thread; the plain one, also under TLS
    return out


def ask(method, path, body, timeout, line, late, url=None):
    """One request, as `call` wants it: its socket goes into `line`, and once it is `late` nothing is sent. A redirect is not followed."""
    try:
        url = urllib.parse.urlsplit(queue_url() if url is None else url)
        if not url.hostname:
            return 0, {"why": "its address is not set, or is not one"}
        kind = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
        conn = kind(url.hostname, url.port, timeout=timeout)
    except (OSError, ValueError) as exc:
        return 0, {"why": f"its address cannot be used: {exc}"}
    try:
        conn.connect()
        line.append(conn.sock)
        if late.is_set():
            return 0, {"why": "too late"}
        conn.request(method, url.path + path, None if body is None else json.dumps(body).encode(), {"Content-Type": "application/json"})
        r = conn.getresponse()
        reply = json.loads(r.read())
        return (r.status, reply) if isinstance(reply, dict) else (0, {"why": "not the queue's reply"})
    except (OSError, ValueError, http.client.HTTPException) as exc:
        return 0, {"why": f"no reply ({exc})"}
    finally:
        conn.close()


def get(path, timeout=TIMEOUT, **query):
    """The reply, or None when the queue did not give one."""
    status, reply = call("GET", path + ("?" + urllib.parse.urlencode(query) if query else ""), timeout=timeout)
    return reply if status == 200 and {"/api/cards": "cards", "/api/rulings": "rulings"}.get(path, "turn") in reply else None


def verdict(path, status, reply):
    """What the reply to a POST means for an outbox: ok, refused, card (hold this card's later writes) or scope (hold the scope's)."""
    if status in (200, 201):
        act = path.rsplit("/", 1)[1]
        return "ok" if set(DONE[act].split()) <= set(reply) and reply.get("state") == ENDS.get(act, reply.get("state")) else "scope"
    error = reply.get("error")
    if status == 404 and error == "no_card":
        return "card"
    if error and error in REFUSED.get(status, "").split():
        return "refused"
    return "scope"


def note(by, url):
    """Keep that `by` writes to this queue, before the first write: closing its terminal asks this very queue about its cards, as
    another program's settings may name another one or none (close_check.py)."""
    path = os.path.join(folder("queues"), hashlib.sha256(f"{by}\n{url}".encode()).hexdigest()[:16] + ".json")
    if not os.path.exists(path):
        write(path, {"by": by, "url": url})


def send(path, body, by):
    """One POST for the terminal `by`: (its verdict, the reply). It goes to the very queue that is noted, whatever the settings say by
    then. A reply about another card than the one raised is no receipt for it."""
    try:
        url = queue_url()
    except OSError as exc:
        return "scope", {"why": f"its address cannot be used: {exc}"}
    if url:
        note(by, url)
    status, reply = call("POST", path, body, url=url)
    how = verdict(path, status, reply)
    if how == "ok" and path == "/api/cards" and reply["id"] != body["id"]:
        return "scope", {"why": "its reply is about another card"}
    return how, reply


def new_id(kind):
    return kind + secrets.token_hex(8)


def utc():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def item(path, body, scope, card, by):
    return {"at": time.time(), "path": path, "body": body, "scope": scope, "card": card, "by": by}


def keep(it):
    """Put a write in the outbox without waiting for its lock: from here on it goes out, whoever sends it. Once, however often it is said."""
    first = it["body"]["id"]
    if not any(i["body"]["id"] == first for _, i in files("outbox")):
        write(os.path.join(folder("outbox"), f"{time.time_ns():020d}-{first}.json"), it)


def kept(it):
    """Send the outbox: what became of the write that `keep` put there, (ok|refused|queued, reply). Without a trace of it another
    process sent it, or it is lost: it is put there again, as the store takes one id once. Only a receipt is `ok`."""
    first = it["body"]["id"]
    for _ in range(2):
        got = deliver().get(first)
        for name, how in (("outbox", "queued"), ("refused", "refused")):
            got = got or next(((how, {"why": i.get("why", "it waits behind another")}) for _, i in files(name) if i["body"]["id"] == first), None)
        if got:
            return got
        keep(it)
    return "queued", {"why": "it left no trace, so it is there again"}


def deliver(own=None):
    """Send the outbox, oldest first, `own` (just written) included: {id: (ok|refused|queued, reply)}. What is missing there was
    not tried: it waits behind another.
    A refused write goes to refused/, except `own`: its command says so at once, and the collector reports anew.
    A raise whose ruling no longer counts goes again without it, as a new card: `own` finds its id in the reply, for any other
    the old one is in refused/ and names it."""
    out, scopes, cards = {}, set(), set()

    def refuse(path, it, reply):
        write(os.path.join(folder("refused"), os.path.basename(path)), {**it, "why": explain(reply)})
        os.unlink(path)
        if it["path"] == "/api/cards":
            dead[it["card"]] = explain(reply)
    with locked():
        if own:
            keep(own)
        dead = {i["card"]: i["why"] for _, i in files("refused") if i["path"] == "/api/cards"}
        for path, it in files("outbox"):
            first = it["body"]["id"]
            if first in out or it["scope"] in scopes or it["card"] and it["card"] in cards:     # in out: sent just now, for its old one
                continue
            if it["card"] in dead:
                how, reply = "refused", {"why": dead[it["card"]] if it["path"] == "/api/cards" else "its card was refused"}
            else:
                how, reply = send(it["path"], it["body"], it["by"])
            if how == "refused" and reply.get("error") == "ruling_invalid" and "ruling" in it["body"]:
                # Its id is made from the old one, so a run that is stopped in here and starts over asks Alex once. Same place in the row.
                new, was, old = "cd-" + hashlib.sha256(first.encode()).hexdigest()[:16], path, it
                it = {**old, "card": new, "body": {**{k: v for k, v in old["body"].items() if k != "ruling"}, "id": new}}
                path = was.replace(first, new)
                write(path, it)
                if own and first == own["body"]["id"]:
                    os.unlink(was)
                else:
                    out[first] = "refused", {"why": f"the ruling no longer counts, so Alex is asked as {new}. What you wrote about {first} did not count"}
                    refuse(was, old, out[first][1])
                    first = new
                how, reply = send(it["path"], it["body"], it["by"])
                reply = {**reply, "id": new}                 # for the caller, whatever became of it
            if how == "card" and time.time() - it["at"] > DAY:
                how, reply = "refused", {"error": "no_card", "why": "its card did not arrive within 24 hours"}
            if how in ("scope", "card"):
                (scopes.add(it["scope"]) if how == "scope" else cards.add(it["card"]))
                out[first] = "queued", reply
                continue
            out[first] = how, reply
            name = os.path.basename(path)
            if how == "ok" and it["path"].endswith("/read"):
                os.replace(path, os.path.join(folder("unshown"), name))
            elif how == "ok" or own and first == own["body"]["id"]:
                os.unlink(path)
            else:
                refuse(path, it, reply)
    return out


def explain(reply):
    error, who = reply.get("error"), reply.get("owner") or "nobody"
    return {"not_owner": f"you no longer own this scope: {who} has it. Stop work on it and tell Alex",
            "needs_alex": "this is a one-way door: only Alex closes it, on the card itself",
            "wrong_state": f"the card is {reply.get('state')}, so this is not allowed" + (f": {reply['why']}" if reply.get("why") else ""),
            }.get(error, " ".join(filter(None, [str(error or ""), str(reply.get("why") or "")])) or "no reason given")


def unsent(reply):
    """Why a write still waits."""
    if reply.get("error") == "no_card":
        return "its card has not reached the queue"
    return "the queue does not answer" + (f" ({reply['why']})" if reply.get("why") else "")


def post(name, path, scope, card, **body):
    """Check a body, send it by way of the outbox: (ok|refused|queued, reply)."""
    me = body.get("by") or address()
    body = {"id": new_id("ev-"), "by": me, **body}
    errs = card_lint.valid_body(name, body)
    if errs:
        raise Refuse("; ".join(errs))
    return deliver(item(path, body, scope, card, me)).get(body["id"], ("queued", {}))


def told(result, done):
    """Print how a write ended; its exit code."""
    how, reply = result
    if how == "refused":
        raise Refuse(explain(reply))
    print(done if how == "ok" else f"QUEUED, not sent yet: {unsent(reply)}. It goes out by itself; you are not done until it has")
    return 0


# ---------- a card and whose turn it is ----------------------------------------------------

def find(card, scope=None):
    """(its view or None, its scope). Without the queue the scope comes from the outbox, --scope, or the one scope driven here."""
    if not CARD.fullmatch(card):
        raise Refuse(f"{card!r} is not a card's id")
    status, view = call("GET", f"/api/cards/{card}")
    if status == 200 and "turn" in view:
        remember(view, view["asked_by"])
        return view, view["scope"]
    if scope:
        return None, check_scope(scope)
    mine = [i["scope"] for box in ("outbox", "asked") for _, i in files(box) if i["card"] == card] or [h["scope"] for h in held()]
    if len(set(mine)) == 1:
        return None, mine[0]
    raise Refuse(f"no such card: {card}" if view.get("error") == "no_card" else
                 "the queue does not answer, so whose card this is is unknown: add --scope, or try again later. Nothing was saved")


def remember(view, asker):
    """Keep the turn a card shows for the terminal that asked it: it sends that one while the queue is down (contract 7.7)."""
    path = os.path.join(folder("asked"), view["id"] + ".json")
    if view["state"] in ("decided", "expired"):
        drop(path)
    elif asker == address() and view["turn"] and view.get("scope"):
        write(path, {"card": view["id"], "scope": view["scope"], "turn": view["turn"], "by": asker})


def turn_for(view, card, scope, reading=False):
    if number(scope) == "0":
        return card
    turn = turn_of(scope)
    if turn:
        return turn
    if any(h["scope"] == scope for h in held()):
        raise Refuse(f"this terminal drove {scope} in an earlier conversation. If you drive it now: card.py take-over {scope}")
    if reading:
        raise Refuse(f"only the driver of {scope} reads its answers; it passes them on")
    if view and view["asked_by"] == address():
        if view["turn"]:
            return view["turn"]
        raise Refuse(f"nobody drives {scope} yet, so this cannot be saved")
    seen = None if view else next((i for _, i in files("asked") if i["card"] == card and i["by"] == address()), None)
    if seen:
        return seen["turn"]
    raise Refuse(f"only the driver of {scope} or the terminal that asked may do this" if view else
                 "the queue does not answer, and this terminal neither drives the scope nor saw who does. Nothing was saved: try again later")


def save_waits(scope):
    """The waiting time that is over, into the plan's clock, which only the owner writes. False when the queue did not say what it is."""
    sys.stdout.flush()
    if not turn_of(scope):
        return True
    got = get("/api/cards", scope=scope)
    if not got:
        print(f"card.py: waiting time of {scope} not saved: the queue does not answer. `card.py send` saves it, before the plan is marked Done", file=sys.stderr)
    else:
        try:
            load("card_wait").record(got["cards"])
        except Exception as exc:  # it promises not to raise; a card must not fail on a chart
            print(f"card.py: waiting time not saved: {exc}", file=sys.stderr)
    return bool(got)


# ---------- commands -----------------------------------------------------------------------

def text(value):
    return his(value).strip() if value == "-" else value


def his(value):
    """Alex's words: from stdin, too, as they are."""
    return sys.stdin.read() if value == "-" else value


def fill(card):
    """What the machine knows better than the agent."""
    card.update(schema_version=3, id=new_id("cd-"), created_at=utc(), asked_by=address())

    def git(*args):
        return subprocess.run(["git", *args], check=True, capture_output=True, text=True, timeout=30).stdout.strip()
    try:
        main = os.path.realpath(os.path.dirname(git("rev-parse", "--path-format=absolute", "--git-common-dir")))
        inside = os.path.relpath(main, os.path.realpath(os.path.expanduser("~/Projects")))
        if not inside.startswith(".."):
            known = inside.split(os.sep)[0]
            if card.setdefault("business", known) != known:
                raise Refuse(f"this checkout belongs to {known}, not {card['business']}: leave `business` out, or raise it from the right checkout")
        card.setdefault("code", {"repo": os.path.basename(main), "branch": git("rev-parse", "--abbrev-ref", "HEAD"), "head_sha": git("rev-parse", "HEAD")})
    except (OSError, subprocess.SubprocessError):
        pass                                             # no repo here: the schema asks for what must be there
    images, demo = (card.get("detail") or {}).get("images") or [], os.environ.get("DQ_UI_DEMO_TENANT")
    if [i for i in images if not demo or i.pop("tenant", None) != demo]:
        raise Refuse("an image is refused unless its `tenant` is this machine's demo tenant, $DQ_UI_DEMO_TENANT: a real one shows patients")
    for image in images:
        if not image["png"].startswith("data:"):
            with open(os.path.expanduser(image["png"]), "rb") as fh:
                image["png"] = "data:image/png;base64," + base64.b64encode(fh.read()).decode()


def settle(card, chosen, ask):
    """Alex's ruling that answers this card, or None: ask him. SystemExit(3) after listing the ones the agent has to look at."""
    if ask:
        return None
    got = get("/api/rulings", business=card["business"], environment=card["environment"])
    rulings = got["rulings"] if got else []
    if chosen:
        it = next((r for r in rulings if r["id"] == chosen), None)
        plain = lambda t: " ".join(re.findall(r"\w+", t.lower()))
        if it and all(r["answer"] == it["answer"] for r in rulings if plain(r["pattern"]) == plain(it["pattern"])):
            return it
        print("That ruling does not settle it (gone, or another one disagrees, or the queue does not answer): Alex is asked")
    elif rulings:
        print("Alex has ruled before. If one of these answers your question, raise it again with --ruling ID. If none does, or two disagree: --ask")
        for r in rulings:
            print(f"  {r['id']}  {r['created_at'][:10]}  {r['pattern']}\n      {r['answer']}")
        raise SystemExit(3)
    return None


def no_queue():
    """close_check decides. A setting nobody can read is not a missing queue: the card waits in the outbox."""
    try:
        return load("close_check").no_queue()
    except OSError:
        return False


def cmd_raise(a):
    if no_queue():
        print("card.py: this machine has no decision queue, nothing was written: ask your question in this terminal", file=sys.stderr)
        return 4
    try:
        with (sys.stdin if a.card == "-" else open(a.card, encoding="utf-8")) as fh:
            card = json.load(fh)
        if not isinstance(card, dict) or "ruling" in card:
            raise Refuse("a card is one JSON object, and its ruling is given with --ruling")
        fill(card)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise Refuse(f"the card cannot be read: {type(exc).__name__}: {exc}")
    errs = card_lint.check(card, card_lint.names())
    if errs:
        raise Refuse("the card is refused, nothing was sent:\n  " + "\n  ".join(errs))
    asks = card["door"] == "two-way" and card["kind"] in ("decision", "merge")
    if a.ruling and not asks:
        raise Refuse("a ruling settles only a two-way decision or merge")
    ruling = settle(card, a.ruling, a.ask) if asks else None
    if ruling:
        card["ruling"] = ruling["id"]
    if number(card["scope"]) == "0":                     # nobody takes over work outside a scope: the asker owns its card
        write(turn_file(card["scope"]), {"scope": card["scope"], "terminal": terminal(), "session": session(), "turn": None})
    how, reply = deliver(item("/api/cards", card, card["scope"], card["id"], card["asked_by"])).get(card["id"], ("queued", {}))
    cid, state = reply.get("id", card["id"]), reply.get("state")
    if how != "ok":
        return told((how, reply), "") or print(f"card {cid}" + (". The ruling no longer counts, so Alex is asked" if cid != card["id"] else "")) or 0
    if state == "decided":
        print(f"SETTLED {cid} by Alex's ruling of {ruling['created_at'][:10]}. His words:\n{ruling['answer']}")
        return 0
    remember({**reply, "scope": card["scope"]}, card["asked_by"])
    print(f"RAISED {cid}: {state}" + (". The ruling no longer counts, so Alex is asked" if ruling else ""))
    if state == "expired":
        print("Its phase is over. If you still need the answer, raise it again in the present phase")
    elif not reply.get("owner"):
        print(f"Nobody drives {card['scope']} yet: the answer waits for a driver")
    return 0


def first_look(eid):
    """Whether the words of this `read` are printed now for the first time. Noted before printing: a run that stops in between makes
    the next one careful for nothing, never careless."""
    with locked():
        for path, i in files("unshown"):
            if i["body"]["id"] == eid and not i.get("shown"):
                write(path, {**i, "shown": True})
                return True
    return False


def cmd_read(a):
    view, scope = find(a.id, a.scope)
    turn, me = turn_for(view, a.id, scope, reading=True), address()
    path = f"/api/cards/{a.id}/read"
    mine = lambda i: i["path"] == path and i["by"] == me and i["body"]["turn"] == turn
    body = next((i["body"] for box in ("unshown", "outbox") for _, i in files(box) if mine(i)), None)
    if body:
        how, reply = deliver().get(body["id"], ("queued", {}))
    else:
        body = {"id": new_id("ev-"), "by": me, "turn": turn}
        how, reply = deliver(item(path, body, scope, a.id, me)).get(body["id"], ("queued", {}))
    kept = [p for p, i in files("unshown") if i["body"]["id"] == body["id"]]
    if how == "queued" and kept:                         # sent earlier, by the collector, or its words never printed: the same again
        how, reply = send(path, body, me)
    if how == "refused":
        for p in kept:
            drop(p)
        raise Refuse(explain(reply))
    if how != "ok":
        raise Refuse("the queue does not answer, so his words are not known. Do not guess; run this again later")
    if reply["state"] != "answered":
        print(f"card {a.id} is settled ({reply['state']}). Nothing to do")
    else:
        answer = reply["answer"]
        before = reply["read_before"] or (None if first_look(body["id"]) else {"by": me, "at": "about the same time as this one"})
        if view:
            print(f"card {a.id}: {view['summary']['question']}\nAsked by {view['asked_by']}"
                  + (", about {repo} {branch} at {head_sha}".format(**view["code"]) if view.get("code") else ""))
        if before:
            print(f"ALREADY READ by {before['by']} at {before['at']}. DO NOT ACT YET.\n"
                  "Make sure that agent is closed or has stopped (if you cannot tell, ask Alex), look at what was done, then do only what is "
                  "missing. If it was you, you may have acted on it already.")
        print(f"Alex answered at {answer['at']}" + (f", option {answer['option']}" if answer.get("option") else "") + ". His exact words:")
        print(answer["words"])
        print(f"Then, whoever drives the scope: card.py decide {a.id} \"<what was decided>\". If his words are unclear, raise a new card and decide this one "
              "as \"Asked again: <new id>\"")
    sys.stdout.flush()
    for p in kept:
        drop(p)
    save_waits(scope)
    return 0


def merged(pr):
    """GitHub's word for it: the merge commit, or Refuse."""
    repo, _, n = pr.partition("#")
    try:
        p = subprocess.run(["gh", "pr", "view", n, "--repo", repo, "--json", "state,mergeCommit"], capture_output=True, text=True, timeout=60)
        got = json.loads(p.stdout) if p.returncode == 0 else {}
    except (OSError, ValueError, subprocess.SubprocessError):
        got = {}
    if got.get("state") != "MERGED" or not (got.get("mergeCommit") or {}).get("oid"):
        raise Refuse(f"GitHub does not say that {pr} is merged ({got.get('state') or 'no answer'})")
    return got["mergeCommit"]["oid"]


def cmd_decide(a):
    view, scope = find(a.id, a.scope)
    if a.merged:
        if not view or not view["pr"]:
            raise Refuse("this card names no pull request" if view else "the queue does not answer, so its pull request is unknown")
        body = {"decision": text(a.decision or "Merged"), "proof": {"merged": view["pr"], "sha": merged(view["pr"])}}
    else:
        if not a.decision:
            raise Refuse("say what was decided")
        body = {"decision": text(a.decision), "turn": turn_for(view, a.id, scope)}
        if a.words is not None:
            body["words"] = his(a.words)
    told(post("decide", f"/api/cards/{a.id}/decide", scope, a.id, **body), f"DECIDED {a.id}")
    save_waits(scope)
    return 0


def cmd_said(a):
    view, scope = find(a.id, a.scope)
    return told(post("said", f"/api/cards/{a.id}/said", scope, a.id, turn=turn_for(view, a.id, scope), words=his(a.words)),
                f"His words are on card {a.id}. It is not decided: he confirms them there")


def cmd_expire(a):
    view, scope = find(a.id, a.scope)
    return told(post("expire", f"/api/cards/{a.id}/expire", scope, a.id, turn=turn_for(view, a.id, scope), why=text(a.why)), f"CLOSED {a.id}")


def register(scope):
    """Say in the dispatch log that this terminal drives the scope: the collector looks there. A lane is refused."""
    where = "--terminal" if os.environ.get("HC_TERMINAL_ID") else "--pane"
    p = subprocess.run([sys.executable, os.path.join(HERE, "dispatch-log.py"), "--scope", scope, "--status", "driver", where, terminal()],
                       capture_output=True, text=True, timeout=60)
    if p.returncode:
        raise Refuse(f"no take-over: {p.stderr.strip()}")


def cmd_take_over(a):
    scope = check_scope(a.scope)
    if number(scope) == "0":
        raise Refuse("work outside a scope is not taken over: whoever asked owns the card")
    if not session():
        raise Refuse("no take-over: this conversation has no id, so a later one in this terminal could not be told from it")
    seen = get(f"/api/scopes/{scope}")
    if seen is None:
        raise Refuse("no take-over: the queue does not answer. Try again")
    register(scope)
    claim, path = turn_file(scope, "claims"), f"/api/scopes/{scope}/owner"
    bad = []
    kept = next((c for p, c in files("claims", bad) if p == claim), None)
    if seen["turn"] and seen["turn"] == turn_of(scope):
        if kept and kept["id"] == seen["turn"]:
            drop(claim)                                  # of a run that was stopped just before it did this itself; any other is not known yet
        print(f"You already drive {scope}")
        return 0
    # The same body again until it is known what became of it, by the next take-over too: a new one would push out whoever came between.
    body = kept or {"id": new_id("ev-"), "by": address(), "from": seen["turn"]}
    if claim in bad:
        raise Refuse(f"no take-over: an earlier try is kept in {claim}, which cannot be read. Tell Alex: a new one could push out who came since")
    write(claim, body)
    for _ in range(3):
        how, reply = send(path, body, body["by"])
        if how in ("ok", "refused"):
            break
    else:
        raise Refuse(f"not known whether you took {scope} over: {unsent(reply)}. Do not go on with it; run this again")
    if how == "ok" and reply["turn"] == body["id"]:       # kept before the claim goes, so a run stopped in between loses neither
        write(turn_file(scope), {"scope": scope, "terminal": terminal(), "session": session(), "turn": body["id"]})
    drop(claim)
    if reply.get("error") == "owner_changed":
        raise Refuse(f"no take-over: {reply.get('owner')} took {scope} over just now. Tell Alex; do not force it")
    if how == "refused":
        raise Refuse(f"no take-over: {explain(reply)}")
    if reply["turn"] != body["id"]:
        raise Refuse(f"no take-over: {reply['owner']} has {scope} now. Tell Alex; do not force it")
    print(f"You drive {scope}. {reply['cards']} of its cards are undecided" + (f": card.py list {scope}" if reply["cards"] else ""))
    return 0


def cmd_phase_end(a):
    scope = check_scope(a.scope)
    turn = turn_of(scope)
    if not turn:
        raise Refuse(f"you do not drive {scope}: card.py take-over {scope}")
    if a.phase.split(".")[0] != number(scope):
        raise Refuse(f"{a.phase} is not a phase of {scope}")
    path = f"/api/scopes/{scope}/phase-end"
    deliver()                                            # an earlier try, if it still waits here
    now = get(f"/api/scopes/{scope}")
    if now and now["turn"] == turn and a.phase in now.get("ended", []):
        print(f"PHASE {a.phase} has ended already. What is left: card.py list {scope}")
        return 0 if save_waits(scope) else 1
    if any(i["path"] == path and i["body"]["phase"] == a.phase for _, i in files("outbox")):
        how, reply = "queued", {}
    else:
        how, reply = post("phase_end", path, scope, None, turn=turn, phase=a.phase, next_phase=None if a.next == "none" else a.next)
    if how == "queued":
        raise Refuse(f"phase {a.phase} has not ended yet: {unsent(reply)}. It goes out by itself; run this again before you mark it Done")
    told((how, reply), f"PHASE {a.phase} ended")
    for what, say in (("expired", "no longer asked"), ("carried", "still waiting for Alex"), ("answered", "answered (a production card is for its ship.py run, see card.py list); the others: read and decide them")):
        if reply.get(what):
            print(f"  {say}: {' '.join(reply[what])}")
    return 0 if save_waits(scope) else 1


UNKNOWN = {"scope": None}


def lane():
    """The record by which this terminal is a lane, None, or UNKNOWN: the log cannot be read, so it may be one, of any scope."""
    try:
        return load("dispatch-log").lane_open(terminal())
    except (OSError, ValueError):
        return UNKNOWN


def of_lane(scope, name):
    """Whether a card's scope is the one a lane's record names, which it does freely: `docs/13`, or only `13`, `13-name`, a path.
    With the number alone another repo's counts too: held up once too often, never let go too early."""
    name = str(name or "").rstrip("/")
    if SCOPE.fullmatch(name) and not name.startswith("plans/"):
        return scope == name
    m = re.match(r"0*(\d+)", os.path.basename(name))
    return bool(m) and m.group(1) == number(scope)


def mine(name):
    """What a folder (outbox or refused) holds that this terminal has to do with: its own writes, its scopes', its lane's scope's.
    One that cannot be read may be any of those: {"broken": its path}."""
    bad = []
    items = [i for _, i in files(name, bad)]
    broken = [{"broken": p} for p in bad]
    if not items:
        return broken
    rec = lane()
    if rec is UNKNOWN:
        return broken + items
    me, scopes = address(), {h["scope"] for h in held()}
    ours = lambda s: number(s) != "0" and (s in scopes or rec and of_lane(s, rec.get("scope")))     # outside a scope each has its own
    return broken + [i for i in items if i["by"] == me or ours(i["scope"])]


def line(i):
    if "broken" in i:
        return f"{i['broken']} cannot be read. Look at it, repair or delete it, and make sure that what it was for is done"
    what = i["path"].rsplit("/", 1)[1]
    what = f"raise \"{i['body']['question']}\"" if what == "cards" else f"{what} {i['card'] or i['scope']}"
    return f"{i['body']['id']}  {what}" + (f": {i['why']}" if i.get("why") else "")


def cmd_list(a):
    scopes = [check_scope(a.scope)] if a.scope else sorted({h["scope"] for h in held()})
    lost, bad = False, []
    for scope in scopes:
        got = get("/api/cards", scope=scope, state=WAITING)
        lost = lost or got is None
        print(f"{scope}: " + ("the queue does not answer, so its cards are not known" if got is None else f"{len(got['cards'])} undecided"))
        for v in got["cards"] if got else []:
            stuck = (v["delivery"] or {}).get("why")
            print(f"  {v['state']:<8}  {v['id']}  [{v['phase'] or number(scope)}] {v['summary']['question']}" + (f"  (agent not told: {stuck})" if stuck else "")
                  + ("" if v["kind"] != "promotion" else "  (no run waits at it any more)" if not v.get("waited") else
                     "  (pressed: the ship.py run takes it, not you)" if v["state"] == "answered" else ""))
    if not scopes:
        print("This terminal drives no scope; name one")
    for name, head in (("outbox", "Not sent yet"), ("refused", "Refused; deal with it, then card.py clear ID"),
                       ("unshown", "His words may not have been shown; card.py read ID")):
        for n, i in enumerate(i for _, i in files(name, bad) if not a.scope or i["scope"] == scopes[0]):
            print((f"{head}:\n" if not n else "") + f"  {line(i)}")
    return 1 if lost or bad else 0


def cmd_send(a):
    end = time.time() + a.wait
    while True:
        out = deliver()
        for i, (how, reply) in out.items():
            print(f"{i}  " + ("sent" if how == "ok" else f"waits: {unsent(reply)}" if how == "queued" else f"REFUSED: {explain(reply)}"))
        left = mine("outbox")
        if not left or time.time() >= end:
            break
        time.sleep(min(10, max(0, end - time.time())))
    for i in left:
        if "broken" in i:
            print(line(i))
    if not left:                                         # what the collector sent, too: it saves no time
        for scope in sorted({h["scope"] for h in held()}):
            save_waits(scope)
    print(f"{len(left)} writes of yours still wait" if left else "Nothing of yours is waiting")
    return 1 if left else 0


def cmd_clear(a):
    hit = [(p, i) for p, i in files("refused") if a.id in (i["body"]["id"], i["card"])]
    for path, i in hit:
        drop(path)
        print(f"dropped: {line(i)}")
    if not hit:
        raise Refuse(f"nothing refused is called {a.id}")
    return 0


# ---------- the test of the whole way ------------------------------------------------------

BUTTONS = {"1": "Green", "2": "Blue"}
TOLD = 90                                                # seconds from his press to the collector's line: it looks at a busy terminal every 30


def quietly(*argv):
    """One command line of this script, as an agent runs it: (exit code, all it printed)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = main(list(argv))
    return code, out.getvalue().strip()


def look(cid, scope):
    """The queue's view of this very card, or None."""
    view = get(f"/api/cards/{cid}")
    if not view or (view.get("id"), view.get("scope")) != (cid, scope) or "state" not in view:
        return None
    remember(view, view["asked_by"])
    return view


def close_test(cid, scope, state, said):
    """End the test card: '' once the queue shows it closed, else why not. `state` is the last one seen, for a queue that is down;
    `said` what a close already tried has printed. He may press at the same moment, so it is tried again."""
    for _ in range(3):
        view = look(cid, scope)
        state = view["state"] if view else state
        if view and state in ("decided", "expired"):
            drop(turn_file(scope))
            return ""
        if "QUEUED" in said:
            break
        said = quietly(*(("decide", cid, "The test failed") if state == "answered" else ("expire", cid, "The test is over")), "--scope", scope)[1]
    return said or "the queue does not say so"


def round_trip(wait, pause, stop=(), **more):
    """The steps in order. `pause(card, button)` runs between two looks at the card; `stop` is filled when the run is to end."""
    cid, step, want, me = None, "reach the queue", secrets.choice(sorted(BUTTONS)), address()
    question = f"Test only: please press {BUTTONS[want]}"
    scope = f"card-selftest-{secrets.token_hex(4)}/0"    # of this run only; outside any scope, so who asked owns the card
    state, closing = "open", ""

    def until(done, seconds, late):
        nonlocal state
        end, last = time.monotonic() + seconds, None
        while True:
            view = look(cid, scope)
            last, state = view or last, view["state"] if view else state
            if stop:
                raise Refuse("this run was stopped")
            if view and done(view):
                return view
            if time.monotonic() >= end:
                raise Refuse(late(last) if view else "the queue does not answer, or not about this card")
            pause(cid, want)
    try:
        if get("/api/cards", scope=scope) is None:
            raise Refuse("it does not answer, or does not take cards yet. Nothing was written")
        if stop:
            raise Refuse("this run was stopped. Nothing was written")
        step = "raise the card"
        with tempfile.NamedTemporaryFile("w", suffix=".json") as fh:
            json.dump({"scope": scope, "environment": "none", "kind": "decision", "door": "two-way", "blocks_phase": False, "patient_details": False,
                       "question": question + ". Will you?", "consequence": "Nothing real waits for this. The test closes the card by itself.",
                       "options": [{"id": i, "label": b, "consequence": "The test passes." if i == want else "The test fails: it is the wrong button."} for i, b in BUTTONS.items()],
                       "detail": {"story": "A test of the way from an agent to you and back. Press " + BUTTONS[want] + "."}, **more}, fh)
            fh.flush()
            code, said = quietly("raise", fh.name, "--ask")
        cid = (re.search(r"^(?:RAISED|card) (cd-[0-9a-f]+)", said, re.M) or [None, None])[1]
        if code or f"RAISED {cid}: open" not in said:
            raise Refuse(said)
        print(f'Test card {cid} is raised. In the inbox, {queue_url()}, open "{question}" and do so. '
              f"This waits {wait:g} seconds.\nWhen this terminal is told \"card {cid} was answered\", leave it: this command reads it.", flush=True)
        step = "his press"
        view = until(lambda v: v["state"] != "open", wait, lambda v: f"nobody pressed within {wait:g} seconds")
        if view["state"] != "answered":
            raise Refuse(f"the card is {view['state']}: something else closed it")
        step = "tell this terminal"
        print("Pressed. Waiting for the collector to tell this terminal", flush=True)
        view = until(lambda v: any(e.get("kind") == "told" for e in v["events"]), TOLD, lambda v: f"the collector did not within {TOLD} seconds: " + (
            f"{v['delivery']['result']} {v['delivery']['why'] or ''}".strip() if v["delivery"] else "it reported nothing. Does it run?"))
        step = "read the answer"
        got = view["answer"]
        code, said = quietly("read", cid)
        if code or f"card {cid}: {question}. Will you?\n" not in said or f", option {want}. His exact words:\n{BUTTONS[want]}\n" not in said \
                or (got["option"], got["words"], view["asked_by"], view["owner"]) != (want, BUTTONS[want], me, me):
            raise Refuse(f"not card {cid} with {BUTTONS[want]} for {me}, but for {view['owner']}:\n{said}")
        step = "close the card"
        code, closing = quietly("decide", cid, "The test worked", "--scope", scope)
        if code or f"DECIDED {cid}" not in closing:
            raise Refuse(closing)
        step = "read back that it is closed"
        view = look(cid, scope)
        if not view or view["state"] != "decided":
            raise Refuse(f"the queue shows it as {view['state']}" if view else "the queue does not answer")
    except Exception as exc:                             # whatever it is, a card that is out there must be closed, or named
        print(f"FAILED at: {step}. {exc if isinstance(exc, (Refuse, OSError)) else repr(exc)}")
        if step == "raise the card" and not cid:         # the queue may have it although the raise broke before it could say so
            there = get("/api/cards", scope=scope)
            if there is None:
                print("Whether the test card is there is unknown: look in the inbox")
            cid = next((c["id"] for c in (there or {"cards": []})["cards"]), None)
        if cid:
            try:
                left = close_test(cid, scope, state, closing)
            except Exception as why:
                left = str(why) or repr(why)
            print(f"The test card {cid} is " + (f"NOT known to be closed: {left}" if left else "closed"))
        return 1
    drop(turn_file(scope))
    print(f"PASSED: {cid} was raised by {me}, pressed ({BUTTONS[want]}), told to {me}, read there and closed")
    return 0


def rehearse(wait):
    """The same on the tests' stand-in queue: a press and a round of the collector at each pause. Its own home, so that nothing here meets the
    real outbox, and nothing is typed anywhere."""
    sys.path.insert(0, os.path.join(HERE, "tests"))
    before = dict(os.environ)
    try:
        import fake_store                                # its helpers take the queue out of the environment, too
        collector, store = load("answer-collector"), fake_store.FakeStore()
        collector.tell = lambda view: ""

        def pause(cid, want):
            if store.state(cid) == "open":
                store.alex(cid, option=want)
            else:
                collector.round_({})
        with tempfile.TemporaryDirectory() as home:
            for k in [k for k in os.environ if k.startswith(("HERDR_", "HC_"))]:
                del os.environ[k]
            os.environ.update(HOME=home, DECISION_QUEUE_URL=store.url, HERDR_PANE_ID="stand-in", CLAUDE_CODE_SESSION_ID="stand-in")
            try:
                return round_trip(wait, pause, business="test")
            finally:
                store.stop()
    finally:
        os.environ.clear()
        os.environ.update(before)


def nap(cid, want):
    time.sleep(2)


def cmd_selftest(a):
    if not 0 <= a.wait < float("inf"):
        raise Refuse("--wait is a number of seconds, 0 or more")
    if not a.live:
        print("A rehearsal on a stand-in: no real card, no real press. The real one: --live")
        return rehearse(a.wait)
    if no_queue():
        print("card.py: this machine has no decision queue, so there is nothing to test. Nothing was written", file=sys.stderr)
        return 4
    stop, ends = [], (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
    was = [signal.signal(s, lambda *_: stop.append(1)) for s in ends]       # noted, not raised: a card on its way must still get closed
    try:
        return round_trip(a.wait, nap, stop)
    finally:
        for s, old in zip(ends, was):
            signal.signal(s, old)


def main(argv):
    ap = argparse.ArgumentParser(prog="card.py", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, *args):
        p = sub.add_parser(name)
        p.set_defaults(fn=fn)
        for arg in args:
            p.add_argument(arg)
        return p
    p = add("raise", cmd_raise, "card").add_mutually_exclusive_group()
    p.add_argument("--ruling")
    p.add_argument("--ask", action="store_true")
    decide = add("decide", cmd_decide, "id")
    decide.add_argument("decision", nargs="?")
    how = decide.add_mutually_exclusive_group()
    how.add_argument("--words")
    how.add_argument("--merged", action="store_true")
    for p in (decide, add("read", cmd_read, "id"), add("said", cmd_said, "id", "words"), add("expire", cmd_expire, "id", "why")):
        p.add_argument("--scope")
    add("take-over", cmd_take_over, "scope")
    add("phase-end", cmd_phase_end, "scope", "phase", "next")
    add("list", cmd_list).add_argument("scope", nargs="?")
    add("send", cmd_send).add_argument("--wait", type=float, default=0)
    add("clear", cmd_clear, "id")
    p = add("selftest", cmd_selftest)
    p.add_argument("--live", action="store_true")
    p.add_argument("--wait", type=float, default=600)
    a = ap.parse_args(argv)
    try:
        # What every driver runs, queue or not. What is left here from before, readable or not, is no "nothing to do". Looking makes no folder.
        if a.cmd in ("take-over", "phase-end", "list") and no_queue() and not any(n.endswith(".json") for box in ("outbox", "refused", "unshown")
                for n in load("close_check").entries(os.path.join(os.path.expanduser("~/.local/state/decision-queue"), box))):
            print("This machine has no decision queue, so there are no cards: nothing to do")
            return 0
        return a.fn(a)
    except (Refuse, OSError, subprocess.SubprocessError) as exc:
        print(f"card.py: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
