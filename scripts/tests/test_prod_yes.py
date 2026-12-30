"""Tests for scripts/prod_yes.py and ship.py's production question (scope 13.3, Task 3.8).

Approach: the real prod_gate of an Engine whose GitHub answers are given (`self.now` is the list's hash as GitHub shows it now),
on test_card.py's throwaway machine and store (the fake one, or the queue itself with CARD_STORE_QUEUE), and on a real terminal
device: a pty whose far end the test types on. EndToEnd runs whole promotions over test_ship.py's repos.
"""
import contextlib
import fcntl
import gc
import os
import select
import subprocess
import threading
import time
import unittest
from unittest import mock

import test_card
import test_ship
from real_store import QUEUE
from test_card import AT, DRIVER, LANE, CardBase

ship, sl = test_ship.ship, test_ship.sl
py = ship.prod_yes
INTENT = {"scopes": ["9-thing"], "prs": {"app": [12, 7], "web": [3]}, "migrations": ["app:migrations/1.sql"], "after": []}
SAME = sl.intent_hash(INTENT)
OTHER = sl.intent_hash({**INTENT, "scopes": ["9-other"]})


class Terminal:
    """A terminal the test types on: `name` is the device the code opens."""

    def __init__(self):
        self.far, self.near = os.openpty()
        self.name, self.seen, self.end = os.ttyname(self.near), "", False
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        while not self.end:
            try:
                if select.select([self.far], [], [], 0.05)[0]:
                    self.seen += os.read(self.far, 4096).decode()
            except (OSError, ValueError):  # the test closed it
                return

    def type(self, text):
        os.write(self.far, text.encode())

    def close(self):
        self.end = True
        time.sleep(0.06)
        os.close(self.near)
        os.close(self.far)


def until(what, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        got = what()
        if got:
            return got
        time.sleep(0.02)
    raise AssertionError("it did not happen in time")


def quiet():
    """No thread of a run is left: one that outlives its test would work in the next one's home, or in the real one."""
    for t in threading.enumerate():
        if t.name.startswith("prod-yes"):
            t.join(30)
            assert not t.is_alive(), t.name


class World(CardBase):
    """CardBase plus a terminal and runs that ask."""

    def setUp(self):
        super().setUp()
        self.env["SHIP_PROD_CARD"] = "1"
        home = mock.patch.dict(os.environ, self.env)
        home.start()
        self.addCleanup(home.stop)
        self.addCleanup(quiet)
        self.tty = Terminal()
        self.addCleanup(self.tty.close)
        self.now, self.out, self.n = SAME, [], 0
        docs = self.tmp + "/Projects/acme/docs"
        subprocess.run(["git", "init", "-q", docs], check=True)
        self.docs = docs
        rows = [("9-thing", "", {"repo": r, "pr": n, "title": f"feature: number {n} \x1b[31m"}) for r, p in INTENT["prs"].items() for n in p]
        for patch in (mock.patch.object(py, "TTY", self.tty.name), mock.patch.object(py, "EVERY", 0.1), mock.patch.object(py, "LAST", 1), mock.patch.object(py, "SAVE", 15),
                      mock.patch.object(ship, "make_intent_hash", self.look), mock.patch.object(ship, "scope_rows", lambda *a: rows)):
            patch.start()
            self.addCleanup(patch.stop)

    def look(self, *a):
        if isinstance(self.now, Exception):
            raise self.now
        return self.now

    def engine(self, run="r1", intent=INTENT, ask=None):
        cfg = {"ladder": ["develop", "main"], "envs": {}, "repos": {r: {"levels": {"main": {}}} for r in ("app", "web")}, "after": {}, "_docs": self.docs}
        eng = ship.Engine(cfg, {"run": run, "scopes": intent["scopes"], "to": "main", "hash": sl.intent_hash(intent),
                                 "slugs": {}, "ways": {}, "ladder": cfg["ladder"]}, None, None, ask=ask, out=self.out.append)
        eng.plan = {"intent": intent}
        return eng

    def journal(self, run="r1", event=None):
        return [e for e in py.history(f"{self.tmp}/ship/runs/{run}/journal.jsonl")[0] if event in (None, e.get("event"))]

    def asks(self, act=None, at=DRIVER, **run):
        """prod_gate, with `act` done by Alex once it asks. None when the yes counted, else why the run stopped."""
        wrong = []

        def alex():
            try:
                until(lambda: "Type yes: " in self.tty.seen)
                act()
            except BaseException as exc:
                wrong.append(exc)
                self.tty.type("the test failed\n")
        self.tty.seen = ""
        self.env["SHIP_HOME"] = self.tmp + "/ship"
        with self.as_(at):
            eng = self.engine(**run)
            self.assertTrue(eng.hold())
            t = threading.Thread(target=alex if act else str, daemon=True)
            t.start()
            try:
                eng.prod_gate(eng.spec["hash"])
                said = None
            except ship.Stop as exc:
                said = str(exc)
            finally:
                eng._held.close()
            t.join(20)
        if wrong:
            raise wrong[0]
        return said

    @contextlib.contextmanager
    def loaded(self, **changed):
        """The card tool as the run loads it, with some of it `changed`."""
        real = py.load_card

        def load_card():
            card = real()
            for name, value in changed.items():
                setattr(card, name, value)
            return card
        with mock.patch.object(py, "load_card", load_card):
            yield

    card_tool = staticmethod(py.load_card)

    def shown(self):
        """The newest card, once it can be pressed."""
        return until(lambda: next((c for c, v in reversed(list(self.store.cards.items())) if self.waits(c)), None))

    def waits(self, cid):
        with self.as_(DRIVER):
            return test_card.CARD.call("GET", f"/api/cards/{cid}")[1].get("waited")

    def pressing(self, option, **more):
        return lambda: self.store.press(self.shown(), option, **more)

    def typing(self, text, when=lambda: None):
        return lambda: (when(), self.tty.type(text))

    def only(self):
        (cid, card), = self.store.cards.items()
        return cid, card


class OneYes(World):
    """The hand-back's path audit, as far as ship.py takes part."""

    def test_a_press_starts_exactly_what_the_card_shows(self):
        self.assertIsNone(self.asks(self.pressing("promote")))
        cid, card = self.only()
        self.assertEqual((card["state"], card["decision"]), ("decided", py.APPROVED))
        self.assertEqual((card["content"]["promotion"], card["content"]["asked_by"], card["scope"]), (SAME, AT[DRIVER], "docs/9"))
        self.assertEqual(card["content"]["release"], {"scopes": ["9-thing"], "repos": [{"repo": "app", "prs": [7, 12]}, {"repo": "web", "prs": [3]}],
                                                      "migrations": ["app:migrations/1.sql"], "after": []})
        yes, = self.journal(event="prod-confirm")
        self.assertEqual((yes["hash"], yes["card"], yes["pressed"], yes["from"]), (SAME, cid, card["answer"]["id"], "inbox"))
        self.assertEqual(self.posts("/decide")[-1]["proof"], {"promotion": SAME, "pressed": yes["pressed"]})
        self.assertNotIn(False, [b["waits"] for b in self.posts("/wait")])
        self.assertIn("Pressed on the card: Promote", self.tty.seen)
        self.assertEqual(self.posts("/cards")[0]["detail"]["story"].split("\n")[0], "app #7 feature: number 7 [31m")
        self.assertEqual((self.out, self.box()), ([], []))

    def test_a_resume_asks_nobody_again(self):
        self.asks(self.pressing("promote"))
        n = len(self.store.calls)
        self.assertIsNone(self.asks())
        self.assertEqual((len(self.store.calls), len(self.store.cards)), (n, 1))

    def test_typed_first(self):
        self.assertIsNone(self.asks(self.typing("yes\n", self.shown)))
        cid, card = self.only()
        self.assertEqual((card["state"], card["decision"], card["answer"]), ("decided", py.APPROVED, None))
        self.assertEqual([p.rsplit("/", 1)[1] for m, p, b in self.store.calls if b and (p.endswith("/decide") or b.get("waits") is False)], ["wait", "decide"])
        self.assertIn("typed_at", self.journal(event="prod-confirm")[0])

    def test_not_now(self):
        for act in (self.pressing("not_now"), self.typing("no\n", self.shown), self.typing("\n", self.shown)):
            with self.subTest(act):
                self.assertEqual(self.asks(act), "prod merge declined")
                card = list(self.store.cards.values())[-1]
                self.assertEqual((card["state"], card["decision"]), ("decided", py.NOT_NOW))
        self.assertEqual(self.journal(event="prod-confirm"), [])

    def test_a_press_and_a_typed_line_at_once(self):
        """The press got in just before the run said it stops: the press counts, whatever was typed."""
        for option, line, said in (("promote", "no\n", None), ("not_now", "yes\n", "prod merge declined")):
            with self.subTest(option), mock.patch.object(py, "EVERY", 60):      # the run has not seen the press when he types
                run = option
                self.assertEqual(self.asks(lambda: (self.pressing(option)(), self.tty.type(line)), run=run), said)
                card = list(self.store.cards.values())[-1]
                self.assertEqual(card["state"], "decided")
                self.assertIn("pressed", self.posts("/decide")[-1]["proof"])

    def test_a_press_after_the_typed_line_is_refused(self):
        from fake_store import No
        late = []
        real = py.Ask.stop

        def stop(card):
            got = real(card)
            try:
                self.store.press(card.id, "promote")
            except No as exc:
                late.append(exc.args)
            return got
        with mock.patch.object(py.Ask, "stop", stop):
            self.assertEqual(self.asks(self.typing("no\n", self.shown)), "prod merge declined")
        self.assertIn("not_waiting", str(late))

    def test_a_press_for_another_list_is_none(self):
        from fake_store import No

        def act():
            with self.assertRaises(No):
                self.store.press(self.shown(), "promote", promotion=OTHER)
            time.sleep(0.4)
            self.tty.type("no\n")
        self.assertEqual(self.asks(act), "prod merge declined")

    def test_the_list_changes_after_the_yes(self):
        for change, why in ((OTHER, "this run cannot resume"), (ship.Stop("GitHub is away"), "GitHub is away")):
            for n, act in enumerate((self.pressing("promote"), self.typing("yes\n", self.shown))):
                with self.subTest(why, n=n):
                    self.now = SAME
                    self.assertIn(why, self.asks(lambda: (setattr(self, "now", change), act()), run=f"r{n}"))
                    card = list(self.store.cards.values())[-1]
                    self.assertEqual((card["state"], card["decision"]), ("decided", py.CHANGED))
                    self.assertEqual(self.journal(f"r{n}", "prod-confirm"), [])

    def test_an_agent_and_a_ruling_give_no_yes(self):
        def act():
            cid = self.shown()
            for args in (("decide", cid, "Done"), ("decide", cid, "Done", "--words", "yes"), ("said", cid, "yes"), ("read", cid), ("expire", cid, "x")):
                self.card(*args, rc=1)
            time.sleep(0.3)
            self.tty.type("no\n")
        self.owned()
        self.assertEqual(self.asks(act), "prod merge declined")

    def test_no_terminal_no_card(self):
        with mock.patch.object(py, "TTY", self.tmp + "/none/tty"), self.as_(DRIVER):
            with self.assertRaisesRegex(ship.Stop, "needs Alex's yes on the engine's TTY"):
                self.engine().prod_gate(SAME)
        self.assertEqual(self.store.calls, [])


class OneRunsCard(World):
    """A card belongs to one run for good, and ends with it. No run reads, closes or waits for anything of another."""

    def crash(self, act=lambda: None, **run):
        """A run that dies while it asks, after `act`: nothing of it says goodbye."""
        with mock.patch.object(py.Ask, "stop", lambda card: card.over.set()), self.assertRaises(KeyboardInterrupt):
            def listen(card, inp, out):
                act()
                raise KeyboardInterrupt
            with mock.patch.object(py.Ask, "listen", listen):
                self.asks(**run)
        return list(self.store.cards)[-1]

    def fresh(self, old):
        """The card of this wait, not the one of a run that died just now."""
        return until(lambda: self.shown() != old and self.shown())

    def test_a_crash_without_a_press(self):
        """Resumed: a card of its own. The old one is left alone and is over by itself."""
        old = self.crash(self.shown)
        self.assertIsNone(self.asks(lambda: self.store.press(self.fresh(old), "promote")))
        self.assertEqual(self.stands(old), "open")
        self.store.later()
        self.assertEqual(sorted(self.stands(c) for c in self.store.cards), ["decided", "expired"])
        self.assertEqual((self.posts("/expire"), len(self.posts("/decide"))), ([], 1))

    def test_a_card_is_over_once_its_run_is_silent(self):
        from fake_store import No
        with mock.patch.object(py, "EVERY", 60):
            old = self.crash(self.shown)
        self.store.later()
        self.assertEqual((self.stands(old), self.card("list", "docs/9")), ("expired", "docs/9: 0 undecided\n"))
        with self.assertRaises(No):
            self.store.press(old, "promote")

    def test_no_run_touches_another_runs_card_or_journal(self):  # 13.3-yes-r1-04 to 06, r2-01 to 05
        """r1 was told of a press and died before its card said so. Another run, in its terminal or elsewhere, does nothing about it."""
        with mock.patch.object(py.Ask, "close", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.asks(self.pressing("promote"))
        old, real, read = self.only()[0], py.history, []
        with mock.patch.object(py, "history", lambda path: read.append(path) or real(path)):
            for run, at in (("r2", DRIVER), ("r3", LANE)):
                n = len(self.store.calls)
                self.assertEqual(self.asks(lambda: (self.fresh(old), self.tty.type("no\n")), run=run, at=at), "prod merge declined")
                self.assertEqual([p for _, p, b in self.store.calls[n:] if old in p and b], [])
        self.assertEqual([p for p in read if "/r1/" in p], [])
        self.assertEqual(self.stands(old), "answered")
        self.store.later()                                            # r1 is silent: its card is over, with the press on it
        self.assertEqual((self.stands(old), self.store.cards[old]["answer"]["option"]), ("expired", "promote"))
        self.assertIsNone(self.asks())                                # and r1, resumed, says it, however late
        self.assertEqual((self.stands(old), self.store.cards[old]["decision"]), ("decided", py.APPROVED))

    def test_a_journal_that_is_not_whole_stops_its_run(self):  # 13.3-yes-r1-06
        """It holds a yes that its card does not say, and a line that nobody can read: no yes, and nothing is sent."""
        for n, line in enumerate((b'{"event": "prod-decl', b"[]\n", b"\xff\n")):
            run = f"r{n}"
            with mock.patch.object(py.Ask, "close", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                self.asks(self.pressing("promote"), run=run)
            path = f"{self.tmp}/ship/runs/{run}/journal.jsonl"
            with open(path, "ab") as fh:
                fh.write(line)
            sent = len(self.store.calls)
            with self.subTest(line), self.as_(DRIVER), self.assertRaisesRegex(ship.Stop, f"{path} cannot be read whole"):
                self.engine(run=run).hold()
            self.assertEqual(len(self.store.calls), sent)

    def test_a_yes_from_a_card_needs_the_record_of_its_run(self):  # 13.3-yes-r1-09
        """An older record does not say how the run goes out, so nothing holds it against ship.toml: ask again. A typed yes stays."""
        def kept(run, spec):
            eng = self.engine(run=run)
            eng.spec = {k: v for k, v in eng.spec.items() if k != spec}
            return eng.confirmed(SAME)
        self.assertIsNone(self.asks(self.pressing("promote"), run="card"))
        self.env["DECISION_QUEUE_URL"] = ""
        with mock.patch.object(ship, "tty_ask", lambda prompt: "yes\n"), self.as_(DRIVER):
            self.engine(run="typed").prod_gate(SAME)
            for spec in ("slugs", "ways", "ladder"):
                with self.subTest(spec):
                    self.assertEqual((kept("card", spec), kept("typed", spec)), (False, True))
            self.assertTrue(kept("card", None))

    def test_a_crash_after_the_press_asks_again(self):
        with mock.patch.object(py, "EVERY", 60):
            old = self.crash(self.pressing("promote"))
        self.assertEqual(self.stands(old), "answered")
        self.assertEqual(self.asks(lambda: (self.fresh(old), self.tty.type("no\n"))), "prod merge declined")

    def test_a_crash_between_the_yes_and_the_card(self):
        with mock.patch.object(py.Ask, "close", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.asks(self.pressing("promote"))
        cid, card = self.only()
        self.assertEqual(card["state"], "answered")
        with self.loaded(address=mock.Mock(side_effect=OSError("no terminal of its own"))):
            self.assertIsNone(self.asks())                            # resumed: the yes is kept, the card says so
        self.assertEqual((self.stands(cid), len(self.store.cards)), ("decided", 1))
        n = len(self.store.calls)
        self.asks()
        self.assertEqual(len(self.store.calls), n)

    def test_a_crash_between_a_no_and_the_card(self):
        for act in (self.pressing("not_now"), self.typing("no\n", self.shown)):
            with mock.patch.object(py.Ask, "close", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                self.asks(act)
            old = list(self.store.cards)[-1]
            self.assertNotEqual(self.stands(old), "decided")
            self.assertEqual(self.asks(lambda: (self.shown(), self.tty.type("no\n"))), "prod merge declined")
            self.assertEqual((self.stands(old), self.store.cards[old]["decision"]), ("decided", py.NOT_NOW))

    def test_cards_of_others_stay(self):
        self.owned()
        theirs, plain = self.promotion(at=LANE), self.raised()
        self.asks(lambda: (self.shown(), time.sleep(0.4), self.tty.type("no\n")))
        self.assertEqual((self.stands(theirs), self.stands(plain)), ("open", "open"))


class Stopped(World):
    def test_ctrl_c_and_a_closed_pane_end_the_presses(self):
        for exc in (KeyboardInterrupt, SystemExit):
            with self.subTest(exc), self.assertRaises(exc):
                real = py.Ask.listen

                def listen(card, inp, out):
                    self.shown()
                    raise exc
                with mock.patch.object(py.Ask, "listen", listen):
                    self.asks()
            self.assertIs(self.posts("/wait")[-1]["waits"], False)
            self.assertFalse(self.waits(list(self.store.cards)[-1]))
            self.assertEqual(self.journal(event="prod-confirm"), [])

    def test_the_terminal_goes_away(self):
        def listen(card, inp, out):
            self.shown()
            raise OSError("gone")
        with mock.patch.object(py.Ask, "listen", listen):
            self.assertIn("needs Alex's yes", self.asks())
        self.assertIs(self.posts("/wait")[-1]["waits"], False)

    def test_the_end_of_the_terminal_is_no_typed_line(self):
        """Ctrl-D on an empty line. An empty line itself is a no, see test_not_now."""
        self.assertIn("needs Alex's yes", self.asks(self.typing("\x04", self.shown)))
        self.assertEqual((self.only()[1]["state"], self.posts("/decide"), self.journal(event="prod-declined")), ("open", [], []))
        self.assertIs(self.posts("/wait")[-1]["waits"], False)

    def test_a_terminal_that_cannot_be_written_to(self):
        real = open
        with mock.patch.object(py, "open", lambda p, *a, **k: real(self.tmp + "/none/x") if a == ("w",) and p == py.TTY else real(p, *a, **k), create=True), \
                self.as_(DRIVER), self.assertRaisesRegex(ship.Stop, "needs Alex's yes on the engine's TTY"):
            self.engine().prod_gate(SAME)
        self.assertEqual(self.store.calls, [])


class QueueTrouble(World):
    """No yes from it, one line, and the typed yes counts."""

    def types(self, act=lambda: None, line="yes\n", needle="so type here"):
        def do():
            act()
            until(lambda: needle in self.tty.seen)
            time.sleep(0.4)
            self.assertEqual(self.tty.seen.count(needle), 1, self.tty.seen)
            self.tty.type(line)
        return self.asks(do)

    def test_down_from_the_start(self):
        self.store.down = True
        self.assertIsNone(self.types())
        self.assertEqual(self.store.cards, {})
        self.assertEqual(len(self.box()), 2)                          # the card and what became of it, in that order
        self.store.down = False
        self.card("send")
        self.assertEqual((self.only()[1]["decision"], self.box()), (py.APPROVED, []))

    def test_the_card_arrives_but_no_reply_ever_does(self):
        """The raise is stored, its reply lost, and the queue gone: the typed yes still names the card, and closes it later."""
        real = self.store.handle

        def handle(path, body):
            if path == "/api/cards" and body and not self.store.cards:
                real(path, body)
            return 503, {"error": "unavailable"}
        self.store.handle = handle
        self.assertIsNone(self.types(lambda: until(lambda: self.store.cards)))
        self.store.handle = real
        self.assertEqual(self.journal(event="prod-confirm")[0]["card"], self.only()[0])
        self.card("send")
        self.assertEqual(self.only()[1]["state"], "decided")

    def test_a_late_press_changes_nothing(self):
        """A heartbeat on its way when he types, answered with a press only after the typed line counted."""
        real, go, late = self.store.handle, threading.Event(), []

        def handle(path, body):
            if path.endswith("/wait"):
                return 503, {"error": "unavailable"}
            return real(path, body)
        call = self.card_tool().call

        def slow(method, path, body=None, timeout=15, url=None):
            if path.endswith("/wait") and body["waits"] and go.is_set():
                until(lambda: self.journal(event="prod-confirm"))
                late.append(1)
                return 200, {"id": path.split("/")[3], "promotion": SAME, "state": "answered", "waited": True,
                             "answer": {"id": "ev-" + "a" * 16, "option": "not_now", "at": "2027-01-01T00:00:00Z", "from": "inbox"}}
            return call(method, path, body, timeout, url)
        self.store.handle = handle
        with self.loaded(call=slow):
            self.assertIsNone(self.asks(lambda: (until(lambda: self.posts("/wait")), go.set(), time.sleep(0.3), self.tty.type("yes\n"))))
            until(lambda: late)
        self.store.handle = real
        self.card("send")
        self.assertIn("typed_at", self.journal(event="prod-confirm")[0])
        self.assertIn("typed_at", self.posts("/decide")[-1]["proof"])

    def test_a_last_reply_that_says_nothing_is_no_last_word(self):
        real, n = self.store.handle, []

        def handle(path, body):
            if path.endswith("/wait") and not body["waits"] and not n:
                n.append(1)
                self.store.press(path.split("/")[3], "not_now")
                return 200, {}
            return real(path, body)
        self.store.handle = handle
        with mock.patch.object(py, "EVERY", 60):
            self.assertEqual(self.asks(self.typing("yes\n", self.shown)), "prod merge declined")

    def test_a_broken_press_does_not_end_the_wait(self):
        real, n = self.store.handle, []

        def handle(path, body):
            s, r = real(path, body)
            if path.endswith("/wait") and r["state"] == "answered" and len(n) < 2:
                n.append(1)
                r = {**r, "answer": {}}
            return s, r
        self.store.handle = handle
        self.assertIsNone(self.asks(self.pressing("promote")))
        self.assertEqual(len(n), 2)

    def test_queued_is_said_only_once_it_is(self):
        """Another process holds the outbox: the run goes on, and the word is on disk."""
        lock = os.path.join(self.tmp, ".local/state/decision-queue/lock")

        def act():
            self.shown()
            self.held = open(lock, "a")
            fcntl.flock(self.held, fcntl.LOCK_EX)
            self.tty.type("no\n")
        with mock.patch.object(py, "SAVE", 0.3):
            self.assertEqual(self.asks(act), "prod merge declined")
        self.assertEqual((len(self.box()), len(self.out), self.journal(event="prod-card-closed")), (1, 1, []))
        self.assertIn("(queued)", self.out[0])
        self.held.close()
        until(lambda: self.only()[1]["state"] == "decided")

    def test_a_receipt_for_something_else_is_none(self):
        real = self.store.handle
        for reply, event in (((200, {"state": "open"}), None), ((409, {"error": "wrong_state", "state": "decided"}), "prod-card-refused")):
            self.store.handle = lambda path, body: reply if path.endswith("/decide") else real(path, body)
            with self.subTest(event):
                self.assertIsNone(self.asks(self.pressing("promote"), run=str(event)))
                self.assertEqual([e["event"] for e in self.journal(str(event)) if e["event"].startswith("prod-card-")], [event] if event else [])
            self.store.handle = real
            self.card("send")

    def test_down_then_back(self):
        self.store.down = True

        def act():
            until(lambda: "so type here" in self.tty.seen)
            self.store.down = False
            self.pressing("promote")()
        self.assertIsNone(self.asks(act))
        self.assertEqual(self.only()[1]["state"], "decided")

    def test_down_while_it_waits(self):
        self.assertIsNone(self.types(lambda: (self.shown(), setattr(self.store, "down", True))))
        self.assertEqual(len(self.box()), 1)                          # what became of the card goes out later
        self.store.down = False
        self.card("send")
        self.assertEqual(self.only()[1]["state"], "decided")

    def test_the_first_reply_is_lost(self):
        self.store.lose = 1
        self.assertIsNone(self.asks(self.pressing("promote")))
        self.assertEqual(len(self.store.cards), 1)

    def test_a_wait_that_was_not_stored_is_sent_again(self):
        real, failed = self.store.handle, []

        def handle(path, body):
            if path.endswith("/wait") and body["waits"] not in failed:
                failed.append(body["waits"])                          # the first "I wait" and the first "no longer"
                if not body["waits"]:
                    self.store.press(path.split("/")[3], "not_now")   # and Alex pressed just before it
                return 503, {"error": "unavailable"}
            return real(path, body)
        self.store.handle = handle
        with mock.patch.object(py, "EVERY", 1):
            self.assertEqual(self.asks(self.typing("yes\n", lambda: self.waits(self.shown()))), "prod merge declined")
        self.assertEqual(failed, [True, False])

    def test_replies_that_are_no_press(self):
        good = {"id": "ev-" + "a" * 16, "words": "Promote to production", "option": "promote", "at": "2027-01-01T00:00:00Z", "from": "inbox"}
        whole = lambda cid, **more: {"id": cid, "promotion": SAME, "state": "answered", "waited": True, "answer": good, **more}
        bad = [lambda c: (200, whole("cd-" + "0" * 16)), lambda c: (200, whole(c, promotion=OTHER)), lambda c: (200, whole(c, state="open", waited=0)),
               lambda c: (500, whole(c)), lambda c: (200, {}), lambda c: (200, whole(c, state="decided")), lambda c: (201, whole(c))]
        bad += [lambda c, k=k, v=v: (200, whole(c, answer={**good, k: v})) for k, v in
                (("option", "yes"), ("option", None), ("option", "promote\n"), ("from", "terminal"), ("from", "ruling"), ("id", "ru-1"), ("id", "ev-1"), ("at", "now"),
                 ("at", 5), ("at", "2027-02-30T00:00:00Z"), ("at", "2027-01-01T00:00:00.1234567Z"), ("at", "2027-01-01T25:00:00Z"))]
        bad += [lambda c: (200, whole(c, answer=None)), lambda c: (200, whole(c, answer="promote")), lambda c: (200, whole(c, answer=[]))]
        for n, reply in enumerate(bad):
            with self.subTest(n):
                self.assertIsNone(py.press(reply("cd-1"), "cd-1", SAME))
        self.assertTrue(py.press((200, whole("cd-1")), "cd-1", SAME))
        real = self.store.handle
        for n in (0, 4, 8):                                           # and through the whole prompt
            self.store.handle = lambda path, body: bad[n](path.split("/")[3]) if path.endswith("/wait") else real(path, body)
            with self.subTest(whole=n):
                self.assertEqual(self.types(line="no\n"), "prod merge declined")

    def test_a_reply_that_is_not_whole_says_nothing(self):  # 13.3-ship-r2-04
        good = {"id": "ev-" + "a" * 16, "words": "Not now", "option": "not_now", "at": "2027-01-01T00:00:00Z", "from": "inbox"}
        whole = {"id": "cd-1", "promotion": SAME, "state": "open", "waited": False, "answer": None}
        for ok in ({}, {"waited": True}, {"state": "carried"}, {"state": "expired"}, {"state": "decided"}, {"state": "decided", "answer": good},
                   {"state": "answered", "answer": good}):
            with self.subTest(ok=ok):
                self.assertTrue(py.said((200, {**whole, **ok}), "cd-1", SAME))
        for bad in ({"answer": good}, {"state": "expired", "answer": good}, {"state": "answered"}, {"state": "expired", "waited": True}, {"state": "decided", "waited": True},
                    {"state": "gone"}, {"state": "decided", "answer": {}}, {"state": "decided", "answer": {**good, "option": "yes"}}, {"state": "decided", "answer": "promote"}, {"waited": None}, {"id": "cd-2"}, {"promotion": OTHER}):
            with self.subTest(bad=bad):
                self.assertIsNone(py.said((200, {**whole, **bad}), "cd-1", SAME))
        for missing in whole:
            with self.subTest(missing=missing):
                self.assertIsNone(py.said((200, {k: v for k, v in whole.items() if k != missing}), "cd-1", SAME))

    def test_a_half_last_reply_is_asked_again(self):  # 13.3-ship-r2-04
        """It says "open" and leaves the answer out, while a press is there: not a last word."""
        real, n = self.store.handle, []

        def handle(path, body):
            if path.endswith("/wait") and not body["waits"] and not n:
                n.append(1)
                self.store.press(path.split("/")[3], "not_now")
                return 200, {"id": path.split("/")[3], "promotion": SAME, "state": "open", "waited": False}
            return real(path, body)
        self.store.handle = handle
        with mock.patch.object(py, "EVERY", 60):
            self.assertEqual(self.asks(self.typing("yes\n", self.shown)), "prod merge declined")

    def test_the_last_reply_decides_over_a_promote_heard_before(self):  # 13.3-ship-r2-05, 13.3-yes-r2-01
        """Only without a whole last reply does a "Promote" heard before count. A "Not now" stands, whatever comes after it."""
        yes = {"id": "ev-" + "a" * 16, "option": "promote", "at": "2027-01-01T00:00:00Z", "from": "inbox"}
        no, whole = {**yes, "option": "not_now"}, {"promotion": SAME, "waited": False, "answer": None}
        for reply, press, counts in ((lambda c: (200, {**whole, "id": c, "state": "expired"}), yes, None), (lambda c: (200, {**whole, "id": c, "state": "open"}), no, no),
                                     (lambda c: (200, {**whole, "id": c, "state": "decided", "answer": {"option": "promote"}}), no, no),
                                     (lambda c: (200, {**whole, "id": c, "state": "answered", "answer": yes}), no, no),
                                     (lambda c: (503, {"error": "unavailable"}), yes, yes), (lambda c: (200, {}), no, no)):
            card = mock.Mock(**{"call.side_effect": lambda m, path, *a: reply(path.split("/")[3]), "new_id.return_value": "cd-1", "verdict.return_value": "scope"})
            ask = py.Ask(card, SAME, None, None, None, None)
            ask.waited, ask.heard = True, press
            with self.subTest(press=press, counts=counts):
                self.assertEqual(ask.stop(), counts)

    def test_a_write_without_a_trace_is_no_receipt(self):  # 13.3-ship-r2-09, 13.3-yes-r2-06
        """The close vanishes from the outbox unsent, by another hand: it is put there again, and `queued` is said only of what is there."""
        real = self.card_tool()
        for times in (1, 9):
            left = [1] * times

            def lost(own=None):
                for path, it in real.files("outbox"):
                    if it["path"].endswith("/decide") and left:
                        left.pop()
                        os.unlink(path)
                return real.deliver(own)
            run = f"r{times}"
            with self.subTest(times), self.loaded(deliver=lost):
                self.assertIsNone(self.asks(self.pressing("promote"), run=run))
            closed = times == 1
            self.assertEqual((len(self.box()), len(self.out), len(self.journal(run, "prod-card-closed"))), (0, 0, 1) if closed else (1, 1, 0))
            self.assertIsNone(self.asks(run=run))                     # a resume says it, with the same id
            self.assertEqual((self.stands(list(self.store.cards)[-1]), self.box(), len(self.journal(run, "prod-card-closed"))), ("decided", [], 1))

    def test_a_slow_queue(self):
        real = self.store.handle
        busy = []

        def handle(path, body):
            busy.append(path)                                         # it does what it was asked, 3 seconds later
            try:
                time.sleep(3)
                return real(path, body)
            finally:
                busy.pop()
        self.store.handle = handle
        self.addCleanup(until, lambda: not busy)                      # a late raise is not for the next test's store
        with mock.patch.object(py, "LAST", 0.5), mock.patch.object(py, "SAVE", 0.5):
            at = []
            self.assertIsNone(self.asks(lambda: (time.sleep(0.3), at.append(time.monotonic()), self.tty.type("yes\n"))))
            self.assertLess(time.monotonic() - at[0], 4)

    def test_a_card_that_cannot_be_raised(self):
        for wrong in ({**INTENT, "scopes": ["9-thing", "9-thing"]}, {**INTENT, "migrations": ["app:\u202e.sql"]}):
            self.now = sl.intent_hash(wrong)
            self.tty.seen = ""
            with self.subTest(wrong):
                self.assertIsNone(self.asks(lambda: (until(lambda: "No card" in self.tty.seen), self.tty.type("yes\n")), run=self.now[:8], intent=wrong))
        self.assertEqual(self.store.cards, {})

    def test_git_cannot_say_which_repo(self):
        self.docs = self.tmp + "/Projects/acme/none"
        self.assertIsNone(self.asks(lambda: (until(lambda: "git does not say which repo" in self.tty.seen), self.tty.type("yes\n"))))
        self.assertEqual(self.store.calls, [])

    def test_a_worktree_is_its_main_checkout(self):
        git = lambda *a: subprocess.run(["git", "-C", self.docs, "-c", "user.name=t", "-c", "user.email=t@example.com", *a], check=True, capture_output=True)
        git("commit", "-q", "--allow-empty", "-m", "x")
        git("worktree", "add", "-q", self.tmp + "/elsewhere/lane")
        self.assertEqual(py.place(self.tmp + "/elsewhere/lane", "9-thing"), ("acme", "docs/9"))

    def test_a_run_that_brings_more_than_its_list(self):
        up = {"levels": {"develop": {}, "main": {}}}
        for repos, spec, needle in (({"app": {**up, "script": "x.sh"}, "web": up}, {}, "app goes out by its own script"), ({"app": up, "web": up}, {"whole_tip": True}, "--whole-tip"),
                                    ({"app": up, "web": {"levels": {"develop": {}}}}, {}, "web has no production level")):    # 13.3-ship-r2-02
            asked, eng = [], self.engine(run=needle[:3])
            eng.cfg["repos"], eng.spec = repos, {**eng.spec, **spec}
            with self.subTest(needle), mock.patch.object(ship, "tty_ask", lambda prompt: asked.append(prompt) or "yes\n"), self.as_(DRIVER):
                eng.ask = ship.tty_ask
                eng.prod_gate(SAME)
                self.assertIn(needle, self.out[-1])
                self.assertEqual(len(asked), 1)
        self.assertEqual(self.store.calls, [])

    def test_outside_herdr(self):
        self.env["HERDR_PANE_ID"] = ""
        with mock.patch.object(test_card, "DRIVER", ""):
            self.assertIsNone(self.asks(lambda: (until(lambda: "No card" in self.tty.seen), self.tty.type("yes\n")), at=""))
        self.assertEqual(self.store.calls, [])


class WithoutAQueue(World):
    def test_the_same_bytes_as_ever(self):
        """No address: tty_ask itself, on the same prompt, and nothing of the card in the journal."""
        self.env["DECISION_QUEUE_URL"] = ""
        asked = []
        with mock.patch.object(ship, "tty_ask", lambda prompt: asked.append(prompt) or "yes\n"):
            with self.as_(DRIVER):
                os.environ["SHIP_HOME"] = self.tmp + "/ship"
                self.engine().prod_gate(SAME)
        self.assertEqual(asked, [f"PROD main: scopes 9-thing; PRs app [7, 12], web [3]; migrations ['app:migrations/1.sql']; intent {SAME[:12]}. Type yes: "])
        self.assertEqual([sorted(e) for e in self.journal()], [["event", "hash", "t"]])
        self.assertEqual((self.store.calls, self.out), ([], []))

    def test_an_address_that_cannot_be_read(self):
        self.env["DECISION_QUEUE_URL"] = ""
        os.makedirs(self.tmp + "/.config/decision-queue/url")
        with mock.patch.object(ship, "tty_ask", lambda prompt: "yes\n"), self.as_(DRIVER):
            os.environ["SHIP_HOME"] = self.tmp + "/ship"
            self.engine().prod_gate(SAME)
        self.assertEqual(len(self.out), 1)


class SwitchedOff(World):
    """A queue address, and SHIP_PROD_CARD not "1": the way without a queue, whatever the address says."""

    def gate(self, line, **env):
        """What a person and the disk see of one question answered with `line`."""
        asked, before = [], len(self.out)
        self.tty.type("a card asked\n")                                # on the terminal only a card's question reads
        with mock.patch.object(ship, "tty_ask", lambda prompt: asked.append(prompt) or line), self.as_(DRIVER), mock.patch.dict(os.environ, env):
            os.environ["SHIP_HOME"] = self.tmp + "/ship"
            self.n += 1
            eng = self.engine(run=f"r{self.n}")
            self.assertTrue(eng.hold())
            try:
                eng.prod_gate(SAME)
                end = None
            except ship.Stop as exc:
                end = str(exc)
        kept = [{k: v for k, v in e.items() if k != "t"} for e in self.journal(f"r{self.n}")]
        return asked, end, self.out[before:], kept, sorted(os.listdir(f"{self.tmp}/ship/runs/r{self.n}"))

    def test_it_is_the_way_without_a_queue(self):
        for line in ("yes\n", "no\n", "", None):
            want = self.gate(line, DECISION_QUEUE_URL="none", SHIP_PROD_CARD="1")
            for value in ("", "0", "yes", "true", " 1"):
                with self.subTest(line=line, value=value):
                    self.assertEqual(self.gate(line, SHIP_PROD_CARD=value), want)
        self.assertEqual((self.store.calls, self.store.cards), ([], {}))
        self.assertEqual([f for d, _, fs in os.walk(self.tmp + "/.cache") for f in fs], [])

    def test_a_resume_sends_nothing_of_an_earlier_card(self):
        """Turned off between a press and its resume: the kept yes counts, and the card's end stays in the journal for later."""
        with mock.patch.object(py.Ask, "close", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.asks(lambda: self.store.press(until(lambda: next(iter(self.store.waits_at), None)), "promote"))
        quiet()
        gc.collect()                                                  # the dead run lets go of its lock
        calls, asked = len(self.store.calls), []
        for value, sent in (("", False), ("1", True)):
            with self.subTest(value), self.as_(DRIVER), mock.patch.object(ship, "tty_ask", asked.append), mock.patch.dict(os.environ, SHIP_PROD_CARD=value):
                eng = self.engine()
                self.assertTrue(eng.hold())
                eng.prod_gate(SAME)
                eng._held.close()
                self.assertEqual(len(self.store.calls) > calls, sent)
        self.assertEqual(asked, [])


LADDER = 'ladder = ["develop", "staging", "main"]'            # as test_ship.py's config writes it


class EndToEnd(test_ship.Fixture):
    """Whole promotions over real repos (test_ship.py's), with the prompt on a pty and the fake store."""

    def setUp(self):
        super().setUp()
        from fake_store import FakeStore
        self.repo("svc")
        self.config({"svc": ""})
        self.feature("svc", 1, [("b.txt", "", "pr1\n")])
        self.p = self.scope("1-first", [("svc", 1)])
        self.store = FakeStore()
        self.tty = Terminal()
        for end in (self.store.stop, self.tty.close):
            self.addCleanup(end)
        os.makedirs(self.t + "/home")
        os.symlink(self.t, self.t + "/home/Projects")
        for patch in (mock.patch.object(py, "TTY", self.tty.name), mock.patch.object(py, "EVERY", 0.1),
                      mock.patch.dict(os.environ, SHIP_PROD_CARD="1", DECISION_QUEUE_URL=self.store.url, HOME=self.t + "/home", HERDR_PANE_ID=DRIVER)):
            patch.start()
            self.addCleanup(patch.stop)
        real = py.load_card

        def load_card():
            card = real()
            card.address = lambda: AT[DRIVER]
            return card
        patch = mock.patch.object(py, "load_card", load_card)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(quiet)
        subprocess.run(["git", "init", "-q", self.docs], check=True)

    def promote(self, to, option=None):
        wrong = []

        def alex():
            try:
                cid = until(lambda: next(iter(self.store.waits_at), None), 60)
                self.merged_before = list(self.gh.merges)
                self.store.press(cid, option)
            except BaseException as exc:
                wrong.append(exc)
                self.tty.type("the test failed\n")
        t = threading.Thread(target=alex if option else str, daemon=True)
        t.start()
        rc = ship.main(["run", "--config", self.cfg, "--to", to, "1-first"], gh=self.gh, host=test_ship.FakeHost(self.gh), out=self.out.append)
        t.join(5)
        if wrong:
            raise wrong[0]
        return rc

    def test_a_press_promotes(self):
        self.assertEqual(self.promote("main", "promote"), 0, self.out)
        self.assertEqual(self.merged_before, [])
        self.assertIn("main", [b for _, b, _ in self.gh.merges])
        card, = self.store.cards.values()
        self.assertEqual((card["state"], card["content"]["detail"]["story"][:12]), ("decided", "org/svc #1 p"))

    def test_not_now_merges_nothing(self):
        self.assertEqual(self.promote("main", "not_now"), 1)
        self.assertEqual(self.gh.merges, [])
        self.assertIn("STOP: prod merge declined", self.out)

    def dies_after_the_press(self):
        """A run to main that took the press and died before its card said so. Its id and its card."""
        with mock.patch.object(py.Ask, "close", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.promote("main", "promote")
        cid, = self.store.cards
        self.assertEqual((self.store.state(cid), self.gh.merges), ("answered", []))
        run, = os.listdir(ship.home() + "/runs")
        return run, cid

    def resume(self, run):
        return ship.main(["resume", run], gh=self.gh, host=test_ship.FakeHost(self.gh), out=self.out.append)

    def test_a_resume_tells_its_card_before_anything_stops_it(self):  # 13.3-yes-r2-07, 08
        for spoil in ("ship.toml", "deadlines.json"):
            with self.subTest(spoil):
                self.store.cards.clear()
                self.store.waits_at.clear()
                run, cid = self.dies_after_the_press()
                path = self.cfg if spoil == "ship.toml" else f"{ship.home()}/runs/{run}/{spoil}"
                was = open(path).read() if os.path.exists(path) else None
                with open(path, "w") as fh:
                    fh.write("[]")
                self.assertEqual(self.resume(run), 1, self.out)
                self.assertEqual((self.store.state(cid), self.gh.merges), ("decided", []))
                if was:
                    with open(path, "w") as fh:
                        fh.write(was)
                os.rename(ship.home() + "/runs", ship.home() + "/runs-" + spoil)

    def test_a_changed_ladder_ends_the_run(self):  # 13.3-yes-r2-09
        run, _ = self.dies_after_the_press()
        text = open(self.cfg).read()
        self.assertIn(LADDER, text)
        with open(self.cfg, "w") as fh:
            fh.write(text.replace(LADDER, 'ladder = ["develop", "main"]'))
        self.assertEqual(self.resume(run), 1)
        self.assertIn("the ladder was develop > staging > main", self.out[-1])
        self.assertEqual(self.gh.merges, [])

    def test_switched_off_a_whole_run_asks_the_queue_nothing(self):
        os.environ["SHIP_PROD_CARD"] = ""
        self.tty.type("a card asked\n")
        asked = []
        with mock.patch.object(ship, "tty_ask", lambda prompt: asked.append(prompt) or "yes\n"):
            self.assertEqual(self.promote("main"), 0, self.out)
        self.assertEqual((len(asked), self.store.calls), (1, []))
        self.assertNotIn("Type yes", self.tty.seen)
        self.assertIn("main", [b for _, b, _ in self.gh.merges])

    def test_staging_raises_no_card(self):
        self.assertEqual(self.promote("staging"), 0, self.out)
        self.assertEqual((self.store.calls, self.tty.seen), ([], ""))


if __name__ == "__main__":
    unittest.main()
