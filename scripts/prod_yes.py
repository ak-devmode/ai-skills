"""Alex's one yes for production (scope 13.3): a press on the queue's card, or typed where ship.py waits.

Off unless SHIP_PROD_CARD is "1" (`on`): then nothing here opens the queue, the card's code or the terminal, and ship.py asks as
it did before there were cards. It stays off until the ways to a wrong release or a lost "Not now" that the last review found are closed.

Approach: ship.py's prod_gate makes one Ask per question, only when it is on, a queue address is set and it would ask in the terminal.
The main thread reads the terminal. A second thread talks to the queue: it raises the card, says every few seconds that this
run waits, and looks in the reply for a press. A card belongs to its run for good: nothing here reads or closes another run's.
A queue that is down, slow or talking nonsense costs a line on the terminal and never the typing. A typed line counts only
after a last "I no longer wait", sent at once. What counts when both are there, and every way to a yes, is the queue's
contract, sections 13.3, 13.4 and 13.7.

A yes is only what `press` accepts: this card, this list, pressed by Alex, in the reply to this run's own wait. The main thread
alone decides what counted, once. What it writes to the queue about that is in the journal first, then in the outbox, then
sent, each time with the same id: a run that dies anywhere in between says it when it is resumed, and once. The release
follows the journal; the card is only the record of it.
"""
import contextlib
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
SAVE = 5          # seconds for what became of the card to arrive; it is in the outbox before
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


def said(reply, card_id, promotion):
    """The store's whole reply to this run's wait, or None: an empty, foreign, half or contradictory one says nothing."""
    status, r = reply
    if status != 200 or r.get("id") != card_id or r.get("promotion") != promotion or not isinstance(r.get("waited"), bool) or "answer" not in r:
        return None
    state, none = r.get("state"), r["answer"] is None
    agrees = state == "answered" and given(r["answer"]) or state in STANDS and none \
        or not r["waited"] and (state == "expired" and none or state == "decided" and (none or given(r["answer"])))
    return r if agrees else None


def press(reply, card_id, promotion):
    """Alex's press in the reply to this run's own wait, or None. Anything not exactly that is no press."""
    r = said(reply, card_id, promotion)
    return given(r["answer"]) if r and r["state"] == "answered" else None


def given(a):
    """What a press says, or None if this is not one that the store can have written."""
    if not isinstance(a, dict):
        return None
    lint = load_card().card_lint
    schema = lint.schema_check.load_schema(lint.SCHEMA)
    good = {"id": "event_id", "at": "timestamp", "from": "place"}
    if any(lint.schema_check.validate(a.get(k), name, schema) for k, name in good.items()) or not lint.exists(a["at"]):
        return None
    return {k: a[k] for k in (*good, "option")} if isinstance(a.get("option"), str) and a["option"] in PRESSED else None


def place(docs, scope):
    """(business, <plans repo>/<number>) of a scope folder's name, from the repo ship.toml lies in. From a worktree it is the
    main checkout's: a guess would put the card in a scope nobody looks at, so without git's answer there is no card."""
    try:
        out = subprocess.run(["git", "-C", docs, "rev-parse", "--path-format=absolute", "--git-common-dir"], check=True, capture_output=True,
                             text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(f"git does not say which repo {docs} is") from exc
    docs = os.path.realpath(os.path.dirname(out))
    inside = os.path.relpath(docs, os.path.realpath(os.path.expanduser("~/Projects")))
    number = re.match(r"\d+", scope)
    return "" if inside.startswith("..") else inside.split(os.sep)[0], f"{os.path.basename(docs)}/{int(number.group()) if number else 0}"


def many(n, one):
    return f"{n} {one}" + ("" if n == 1 else "s")


def content(intent, promotion, docs, titles, slugs):
    """What the card says. `titles` is {(repo, pr): its title}, `slugs` {repo: its name on GitHub}."""
    prs = sum(len(p) for p in intent["prs"].values())
    business, scope = place(docs, intent["scopes"][0])
    does = f"{many(prs, 'pull request')} in {many(len(intent['prs']), 'repo')} go live"
    does += f", with {many(len(intent['migrations']), 'database change')}" if intent["migrations"] else ""
    does += ", then a script runs" if intent["after"] else ""
    story = "\n".join(f"{slugs.get(r, r)} #{n} {plain(titles.get((r, n), ''), 200)}".rstrip() for r, p in sorted(intent["prs"].items()) for n in sorted(p))
    return {"business": business, "scope": scope, "environment": "production", "kind": "promotion", "door": "one-way", "blocks_phase": False,
            "question": "Promote this release to production?", "consequence": does + ".", "promotion": promotion,
            "release": {"scopes": sorted(intent["scopes"]), "repos": [{"repo": r, "prs": sorted(p)} for r, p in sorted(intent["prs"].items())],
                        "migrations": sorted(intent["migrations"]), "after": sorted(intent["after"])},
            "detail": {"story": story[:8000]}}


def history(path):
    """(the journal's lines that can be read, whether that is all of them)."""
    out, all_of_it = [], True
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    e = json.loads(line)
                except ValueError:
                    e = None
                if isinstance(e, dict):
                    out.append(e)
                else:
                    all_of_it = False
    except (OSError, ValueError):                            # ValueError: not UTF-8
        all_of_it = False
    return out, all_of_it


def closing(es):
    """{card: (its scope, the write that says what became of it)} for what this run's journal decided and its card did not say yet."""
    over = {e.get("card") for e in es if e.get("event") in ("prod-card-closed", "prod-card-refused")}
    return {e["card"]: (e["scope"], e["close"]) for e in es
            if e.get("event") in ("prod-confirm", "prod-declined") and e.get("close") and e["card"] not in over}


def write_of(card, cid, scope, body):
    """The outbox's item for a journaled write, once it is one that the store can take."""
    errs = card.card_lint.valid_body("decide", body)
    if errs:
        raise ValueError("; ".join(errs))
    return card.item(f"/api/cards/{cid}/decide", body, scope, cid, body["by"])


APPROVED = "Production approved, the run goes on"
NOT_NOW = "Not now. Nothing went out"
CHANGED = "Nothing went out: the list changed or could not be checked again"


class Ask:
    """One question. `ask` returns the line that counts, as ship.py's tty_ask does; `result` is what the journal keeps of it;
    `close` says on the card what became of it."""

    def __init__(self, card, promotion, make, journal, jpath, out):
        self.card, self.promotion, self.make, self.journal, self.jpath, self.out = card, promotion, make, journal, jpath, out
        self.id, self.me, self.scope = card.new_id("cd-"), None, None
        self.over, self.gate, self.notes = threading.Event(), threading.Lock(), queue.Queue()
        self.sent = self.raised = self.waited = False
        self.heard = None                                    # a press the queue thread saw
        self.proof = self.took = None                        # what counted: set once, by the main thread
        self.last = None

    # ---- the terminal

    def ask(self, prompt):
        with contextlib.ExitStack() as files:
            try:
                inp = files.enter_context(open(TTY))
                out = files.enter_context(open(TTY, "w"))
                out.write(prompt)
                out.flush()
            except OSError:
                return None                                  # no terminal: ship.py stops, and no card is raised
            threading.Thread(target=self.work, name="prod-yes wait", daemon=True).start()
            try:
                line = self.listen(inp, out)
            except OSError:                                  # the terminal went away: nobody answers here any more
                line = ""
            except BaseException:                            # Ctrl-C, a closed pane: the card must not look pressable
                self.stop()
                raise
            if line == "":                                   # its end, not an empty line: nobody typed
                self.stop()
                return None
            typed_at = self.card.utc()
            took = self.heard if line is None else self.stop()
            self.end()
            self.say(out)                                    # what the last reply told, too
            if not took:
                self.proof = {"promotion": self.promotion, "typed_at": typed_at}
                return line
            self.took, self.proof = took, {"promotion": self.promotion, "pressed": took["id"]}
            with contextlib.suppress(OSError, termios.error):
                termios.tcflush(inp, termios.TCIFLUSH)       # half a word typed meanwhile is not for the shell
            with contextlib.suppress(OSError):
                out.write(f"\nPressed on the card: {'Promote' if took['option'] == 'promote' else 'Not now'}\n")
                out.flush()
            return PRESSED[took["option"]] + "\n"

    def listen(self, inp, out):
        """The typed line, "" at the terminal's end, or None once a press is there."""
        while True:
            if self.heard:
                return None
            self.say(out, "Type yes: ")
            if select.select([inp], [], [], 0.2)[0]:
                return inp.readline()

    def say(self, out, again=""):
        with contextlib.suppress(queue.Empty, OSError):
            while True:
                note = self.notes.get_nowait()
                out.write(f"\n{note}\n{again}")
                out.flush()

    def end(self):
        with self.gate:                                      # after this no card is raised and no wait begins
            self.over.set()

    def stop(self):
        """This run waits no longer. The press the store took before it heard so, or None: its first whole reply decides, but a
        "Not now" once heard stands, whatever comes after it."""
        self.end()
        if not self.waited:
            return None                                      # it was never told that a run waits, so it takes no press
        for _ in range(2):
            reply = self.say_waits(False, LAST)
            r = said(reply, self.id, self.promotion)
            if r and not r["waited"]:
                return self.heard if self.heard and self.heard["option"] == "not_now" else press(reply, self.id, self.promotion)
            if self.no_more(reply):
                break
        return self.heard                                    # looked at once: what the other thread hears later counts for nothing

    # ---- the queue

    def note(self, line):
        if line != self.last:                                # once, not every few seconds
            self.last = line
            self.notes.put(plain(line, 300))

    def say_waits(self, waits, timeout):
        return self.card.call("POST", f"/api/cards/{self.id}/wait", {"by": self.me, "promotion": self.promotion, "waits": waits}, timeout)

    def no_more(self, reply):
        return reply[0] in (404, 409) and self.card.verdict("/wait", *reply) in ("refused", "card")

    def work(self):
        try:
            self.me = self.card.address()
            doc = {"schema_version": 3, "id": self.id, "created_at": self.card.utc(), "asked_by": self.me, **self.make()}
            errs = self.card.card_lint.check(doc, self.card.card_lint.names())
            if errs:
                return self.note(f"No card for this release, so type here: {'; '.join(errs)}")
            self.scope = doc["scope"]
            with self.gate:
                if self.over.is_set():
                    return
                self.journal(event="prod-card", card=self.id, hash=self.promotion, by=self.me, scope=self.scope)
                self.first = self.card.item("/api/cards", doc, self.scope, self.id, self.me)
                self.card.keep(self.first)
                self.sent = True
            while not self.over.is_set() and self.turn():
                self.over.wait(EVERY)
        except (Exception, SystemExit) as exc:               # nothing here may keep the typed yes from counting
            self.note(f"No card for this release, so type here: {type(exc).__name__}: {exc}")

    def turn(self):
        """One round. False when there is nothing more to wait for."""
        if not self.raised:
            how, reply = self.card.kept(self.first)
            if how == "refused":
                self.note(f"The queue refused the card, so type here: {self.card.explain(reply)}")
                return False
            if how != "ok":
                return self.down()
            self.raised = True
        with self.gate:
            if self.over.is_set():
                return False
            self.waited = True
        reply = self.say_waits(True, EVERY)
        if self.no_more(reply):
            self.note(f"The card takes no press, so type here: {self.card.explain(reply[1])}")
            return False
        r = said(reply, self.id, self.promotion)
        if not r:
            return self.down()
        got = press(reply, self.id, self.promotion)
        if got:
            self.heard = got
            return False
        if r["state"] not in STANDS or not r["waited"]:
            self.note("The card takes no press any more, so type here")
            return False
        self.note("Or press on the card in the queue")
        return True

    def down(self):
        self.note("The queue does not answer properly, so type here. A card may follow when it does")
        return True

    # ---- afterwards

    def result(self, decision):
        """For the journal, before anything is sent: what counted, and the write that closes the card."""
        if not self.sent:
            return {}
        self.body = {"id": self.card.new_id("ev-"), "by": self.me, "decision": decision, "proof": self.proof}
        how = {"pressed": self.took["id"], "from": self.took["from"], "at": self.took["at"]} if self.took else {"typed_at": self.proof["typed_at"]}
        return {"card": self.id, "scope": self.scope, **how, "close": self.body}

    def close(self):
        if self.sent:
            finish(self.card, self.id, self.scope, self.body, self.journal, self.out)

    def decline(self, decision):
        """The run ends here, with nothing gone out."""
        if self.sent:
            self.journal(event="prod-declined", hash=self.promotion, **self.result(decision))
            self.close()


def finish(card, cid, scope, body, journal, out):
    """Never stops the run: what fails is one line. The write is in the outbox before anybody waits, so `queued` is true."""
    end = []

    def save(it):
        try:
            end.append(card.kept(it))
        except (Exception, SystemExit) as exc:
            end.append(("not known", {"why": f"{type(exc).__name__}: {exc}"}))
    try:
        it = write_of(card, cid, scope, body)
        card.keep(it)
    except (Exception, SystemExit) as exc:
        return out(f"card {cid}: not closed, and not in the outbox ({plain(f'{type(exc).__name__}: {exc}', 200)}); a resume tries again")
    t = threading.Thread(target=save, args=(it,), name="prod-yes close", daemon=True)
    t.start()
    t.join(SAVE)
    how, reply = end[0] if end else ("queued", {})
    if how in ("ok", "refused"):
        journal(event="prod-card-closed" if how == "ok" else "prod-card-refused", card=cid)
    if how != "ok":
        out(f"card {cid}: not closed ({how}{': ' + plain(card.explain(reply), 200) if reply else ''}); what counted here stays as it is")


def on():
    """The one switch of the card way: raising a card, telling one what an earlier try decided, the after script in the intent hash."""
    return os.environ.get("SHIP_PROD_CARD") == "1"


def start(eng, promotion):
    """The Ask for this run's question, or None: switched off or no queue address, so the terminal alone, as ever."""
    if not on():
        return None
    try:
        card = load_card()
        if not card.queue_url():
            return None
        why = eng.unlisted()
    except Exception as exc:
        eng.out(f"no production card: {type(exc).__name__}: {exc}")
        return None
    if why:                                                  # a press would approve less than what goes out
        eng.out(f"no production card, so type here: {why}")
        return None
    slugs = {r: c["slug"] for r, c in eng.cfg["repos"].items() if c.get("slug")}
    return Ask(card, promotion, lambda: content(eng.plan["intent"], promotion, eng.cfg["_docs"], eng.titles(), slugs), eng.journal, eng.jpath, eng.out)


def settle(eng, es):
    """What this very run decided before, by its journal `es`, and ended before its card said so. Whatever stops it next, its
    card says it. The caller holds the run's lock. Switched off it stays in the journal, for a resume with the card on."""
    if not on():
        return
    try:
        left = closing(es)
        card = load_card() if left else None
        if card and card.queue_url():
            for cid, (scope, body) in left.items():
                finish(card, cid, scope, body, eng.journal, eng.out)
    except Exception as exc:
        eng.out(f"production card not closed: {type(exc).__name__}: {exc}")
