"""Alex's one yes for production (scope 13.3): a press on the queue's card, or typed where ship.py waits. The first counts.

Approach: ship.py's prod_gate makes one Ask per question, only when a queue address is set and it would ask in the terminal.
The main thread reads the terminal. One other thread does all the talking to the queue: it raises the card, says every few
seconds that this run waits, and looks in the reply for a press. So a queue that is down, slow or talking nonsense costs a
line on the terminal and never the typing. The store decides which came first: before a typed line counts, the run tells it
to stop taking presses, and a press in that reply wins. The rules are the queue's contract, section 13.

A yes is only what `press` accepts: this card, this list, pressed by Alex, in the reply to this run's own wait.
"""
import contextlib
import glob
import importlib.util
import json
import os
import queue
import re
import select
import subprocess
import termios
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
TTY = "/dev/tty"
EVERY = 5         # seconds between two "this run waits"; the store forgets a run after 30
LAST = 4          # seconds for each of the two tries to stop the presses
SAVE = 20         # seconds for what became of the card; after that the outbox has it
PRESSED = {"promote": "yes", "not_now": "not now"}
STANDS = ("open", "carried")


def load_card():
    spec = importlib.util.spec_from_file_location("card", os.path.join(HERE, "card.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def plain(text, limit):
    """One printable line: what comes from GitHub or the queue goes to a terminal and onto a card."""
    text = " ".join("".join(c if c.isprintable() else " " for c in str(text)).split())
    return text if len(text) <= limit else text[:limit - 3] + "..."


def press(reply, card_id, promotion):
    """Alex's press in the reply to this run's own wait, or None. Anything not exactly that is no press."""
    status, r = reply
    a = r.get("answer")
    if status != 200 or r.get("id") != card_id or r.get("promotion") != promotion or r.get("state") != "answered" or not isinstance(a, dict):
        return None
    good = {"id": r"ev-[0-9a-f]+", "option": "promote|not_now", "from": "inbox|page|phone", "at": r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z"}
    return {k: a[k] for k in good} if all(isinstance(a.get(k), str) and re.fullmatch(p, a[k], re.ASCII) for k, p in good.items()) else None


def place(docs, scope):
    """(business, <plans repo>/<number>) of a scope folder's name, from the repo ship.toml lies in."""
    try:
        out = subprocess.run(["git", "-C", docs, "rev-parse", "--path-format=absolute", "--git-common-dir"], check=True, capture_output=True,
                             text=True, timeout=30).stdout.strip()
        docs = os.path.dirname(out)
    except (OSError, subprocess.SubprocessError):
        pass
    docs = os.path.realpath(docs)
    inside = os.path.relpath(docs, os.path.realpath(os.path.expanduser("~/Projects")))
    number = re.match(r"\d+", scope)
    return "" if inside.startswith("..") else inside.split(os.sep)[0], f"{os.path.basename(docs)}/{int(number.group()) if number else 0}"


def many(n, one):
    return f"{n} {one}" + ("" if n == 1 else "s")


def content(intent, promotion, docs, titles):
    """What the card says. `titles` is {(repo, pr): its title}."""
    prs = sum(len(p) for p in intent["prs"].values())
    business, scope = place(docs, intent["scopes"][0])
    does = f"{many(prs, 'pull request')} in {many(len(intent['prs']), 'repo')} go live"
    does += f", with {many(len(intent['migrations']), 'database change')}" if intent["migrations"] else ""
    does += ", then a script runs" if intent["after"] else ""
    story = "\n".join(f"{r} #{n} {plain(titles.get((r, n), ''), 200)}".rstrip() for r, p in sorted(intent["prs"].items()) for n in sorted(p))
    return {"business": business, "scope": scope, "environment": "production", "kind": "promotion", "door": "one-way", "blocks_phase": False,
            "question": "Promote this release to production?", "consequence": does + ".", "promotion": promotion,
            "release": {"scopes": sorted(intent["scopes"]), "repos": [{"repo": r, "prs": sorted(p)} for r, p in sorted(intent["prs"].items())],
                        "migrations": sorted(intent["migrations"]), "after": sorted(intent["after"])},
            "detail": {"story": story[:8000]}}


def events(path):
    """The journal's lines that can be read."""
    out = []
    with contextlib.suppress(OSError), open(path, encoding="utf-8") as fh:
        for line in fh:
            with contextlib.suppress(ValueError):
                e = json.loads(line)
                out += [e] if isinstance(e, dict) else []
    return out


def approved(path):
    """{card: its prod-confirm} of a journal: the yes was taken, whatever the card shows."""
    return {e["card"]: e for e in events(path) if e.get("event") == "prod-confirm" and e.get("card")}


def proof_of(confirm):
    return {"promotion": confirm["hash"], **({"pressed": confirm["pressed"]} if confirm.get("pressed") else {"typed_at": confirm["typed_at"]})}


APPROVED = "Production approved, the run goes on"
NOT_NOW = "Not now. Nothing went out"
CHANGED = "Nothing went out: the list changed or could not be checked again"


class Ask:
    """One question. `ask` returns the line that counts, as ship.py's tty_ask does; `confirm` is what the journal keeps of it;
    `close` says on the card what became of it."""

    def __init__(self, card, promotion, make, journal, jpath, out):
        self.card, self.promotion, self.make, self.journal, self.jpath, self.out = card, promotion, make, journal, jpath, out
        self.id, self.me, self.scope = card.new_id("cd-"), None, None
        self.over, self.notes, self.taken = threading.Event(), queue.Queue(), None
        self.raised = self.waited = False
        self.older, self.typed_at, self.last = None, None, None

    # ---- the terminal

    def ask(self, prompt):
        try:
            inp = open(TTY)
        except OSError:
            return None                                      # no terminal: ship.py stops, and no card is raised
        with inp, open(TTY, "w") as out:
            out.write(prompt)
            out.flush()
            self.talk = threading.Thread(target=self.work, daemon=True)
            self.talk.start()
            try:
                line = self.listen(inp, out)
            except OSError:                                  # the terminal went away: nobody answers here any more
                self.stop()
                return None
            except BaseException:                            # Ctrl-C, a closed pane: the card must not look pressable
                self.stop()
                raise
            if line is not None:
                self.typed_at = self.card.utc()
                got = self.stop()
                if not got:
                    return line
                self.taken = got                             # it was pressed before the line was typed
            self.typed_at = None
            self.over.set()
            with contextlib.suppress(OSError, termios.error):
                termios.tcflush(inp, termios.TCIFLUSH)       # half a word typed meanwhile is not for the shell
            with contextlib.suppress(OSError):
                out.write(f"\nPressed on the card: {'Promote' if self.taken['option'] == 'promote' else 'Not now'}\n")
                out.flush()
            return PRESSED[self.taken["option"]] + "\n"

    def listen(self, inp, out):
        """The typed line, or None once a press is there."""
        while True:
            if self.taken:
                return None
            with contextlib.suppress(queue.Empty):
                while True:
                    note = self.notes.get_nowait()
                    out.write(f"\n{note}\nType yes: ")
                    out.flush()
            if select.select([inp], [], [], 0.2)[0]:
                return inp.readline()

    def stop(self):
        """This run waits no longer. The press the store took before it heard so, or None."""
        self.over.set()
        if not self.waited:
            return None                                      # it was never told that a run waits, so it takes no press
        for _ in range(2):
            reply = self.say_waits(False, LAST)
            if reply[0] in (200, 404, 409):
                break
        return self.taken or press(reply, self.id, self.promotion)

    # ---- the queue

    def note(self, line):
        if line != self.last:                                # once, not every few seconds
            self.last = line
            self.notes.put(plain(line, 300))

    def say_waits(self, waits, timeout):
        return self.card.call("POST", f"/api/cards/{self.id}/wait", {"by": self.me, "promotion": self.promotion, "waits": waits}, timeout)

    def work(self):
        try:
            self.me = self.card.address()
            doc = {"schema_version": 3, "id": self.id, "created_at": self.card.utc(), "asked_by": self.me, **self.make()}
            errs = self.card.card_lint.check(doc, self.card.card_lint.names())
            if errs:
                return self.note(f"No card for this release, so type here: {'; '.join(errs)}")
            self.scope = doc["scope"]
            self.journal(event="prod-card", card=self.id, hash=self.promotion, by=self.me, scope=self.scope)
            while not self.over.is_set() and self.turn(doc):
                self.over.wait(EVERY)
        except (Exception, SystemExit) as exc:               # nothing here may keep the typed yes from counting
            self.note(f"No card for this release, so type here: {type(exc).__name__}: {exc}")

    def turn(self, doc):
        """One round. False when there is nothing more to wait for."""
        if not self.raised:
            how, reply = self.card.send("/api/cards", doc)
            if how == "refused":
                self.note(f"The queue refused the card, so type here: {self.card.explain(reply)}")
                return False
            if how != "ok":
                return self.down()
            self.raised = True
        self.waited = True                                   # before the look at `over`: `ask` sets that first and reads this after
        if self.over.is_set():
            return False
        reply = self.say_waits(True, EVERY)
        got = press(reply, self.id, self.promotion)
        if got:
            self.taken = self.taken or got
            return False
        status, r = reply
        if status in (404, 409) and r.get("error"):
            self.note(f"The card takes no press, so type here: {self.card.explain(r)}")
            return False
        if status != 200 or r.get("id") != self.id or r.get("promotion") != self.promotion or not isinstance(r.get("waited"), bool):
            return self.down()
        if r.get("state") not in STANDS or not r["waited"]:
            self.note("The card takes no press any more, so type here")
            return False
        self.note("Or press on the card in the queue")
        self.clear_older()
        return True

    def down(self):
        self.note("The queue does not answer properly, so type here. A card may follow when it does")
        return True

    def clear_older(self):
        """This run's or terminal's earlier questions of the scope: this card replaces them. One whose yes was taken says so instead."""
        if self.older is None:
            got = self.card.get("/api/cards", EVERY, scope=self.scope, state=self.card.WAITING)
            if not got:
                return
            mine = {e.get("card") for e in events(self.jpath) if e.get("event") == "prod-card"}
            self.older = [v for v in got["cards"] if v["kind"] == "promotion" and v["id"] != self.id and (v["asked_by"] == self.me or v["id"] in mine)]
        left, yes = [], None
        for v in self.older:
            if self.over.is_set():
                return
            if yes is None:
                yes = {}
                for path in glob.glob(os.path.join(glob.escape(os.path.dirname(os.path.dirname(self.jpath))), "*", "journal.jsonl")):
                    yes.update(approved(path))
            if v["id"] in yes:                               # by the outbox, which may hold the same word already and sends that first
                self.card.post("decide", f"/api/cards/{v['id']}/decide", self.scope, v["id"], by=v["asked_by"], decision=APPROVED, proof=proof_of(yes[v["id"]]))
                continue
            how, reply = self.card.send(f"/api/cards/{v['id']}/expire", {"id": self.card.new_id("ev-"), "by": self.me,
                                                                        "why": "Asked again on a newer card", "replaced_by": self.id})
            if how != "ok" and (how != "refused" or reply.get("error") == "wrong_state" and reply.get("state") in (*STANDS, "answered")):
                left.append(v)                               # another terminal may still wait on it: next round
        self.older = left

    # ---- afterwards

    def confirm(self):
        """For the journal's prod-confirm: which card, and what closes it."""
        if self.taken:
            return {"card": self.id, "pressed": self.taken["id"], "from": self.taken["from"], "at": self.taken["at"]}
        return {"card": self.id, "typed_at": self.typed_at} if self.raised else {}

    def close(self, decision):
        """Never stops the run: what fails is one line, and the outbox tries again."""
        if self.taken is None and self.me:
            self.talk.join(LAST)                             # a raise on its way decides whether there is a card to close
        if not self.me or not self.scope:
            return
        proof = {"promotion": self.promotion, **({"pressed": self.taken["id"]} if self.taken else {"typed_at": self.typed_at})}
        if self.raised:
            finish(self.card, self.id, self.me, self.scope, decision, proof, self.journal, self.out)
        else:                                                # it may not be there, and an outbox would wait for it: one try
            self.card.call("POST", f"/api/cards/{self.id}/decide", {"id": self.card.new_id("ev-"), "by": self.me, "decision": decision, "proof": proof}, LAST)


def finish(card, cid, by, scope, decision, proof, journal, out):
    end = []

    def save():
        try:
            end.append(card.post("decide", f"/api/cards/{cid}/decide", scope, cid, by=by, decision=decision, proof=proof))
        except (Exception, SystemExit) as exc:
            end.append(("failed", {"why": f"{type(exc).__name__}: {exc}"}))
    t = threading.Thread(target=save, daemon=True)
    t.start()
    t.join(SAVE)
    how, reply = end[0] if end else ("queued", {})
    if how == "refused" and reply.get("state") == "decided":
        how = "ok"                                           # said before, by an earlier try
    if how in ("ok", "refused"):
        journal(event="prod-card-closed", card=cid, how=how)
    if how != "ok":
        out(f"card {cid}: not closed yet ({how}{': ' + plain(card.explain(reply), 200) if reply else ''}); the run goes on")


def start(eng, promotion):
    """The Ask for this run's question, or None: no queue address, so the terminal alone, as ever."""
    try:
        card = load_card()
        if not card.queue_url():
            return None
    except Exception as exc:
        eng.out(f"no production card: {type(exc).__name__}: {exc}")
        return None
    return Ask(card, promotion, lambda: content(eng.plan["intent"], promotion, eng.cfg["_docs"], eng.titles()), eng.journal, eng.jpath, eng.out)


def settle(eng):
    """The yes is in the journal, but the run ended before its card said so."""
    try:
        yes = approved(eng.jpath)
        for e in events(eng.jpath):
            if e.get("event") == "prod-card-closed":
                yes.pop(e.get("card"), None)
        made = {e["card"]: e for e in events(eng.jpath) if e.get("event") == "prod-card"}
        card = load_card() if yes else None
        for cid, e in yes.items():
            if cid in made and card.queue_url():
                finish(card, cid, made[cid]["by"], made[cid]["scope"], APPROVED, proof_of(e), eng.journal, eng.out)
    except Exception as exc:
        eng.out(f"production card not closed: {type(exc).__name__}: {exc}")
