"""Tests for scripts/answer-collector.py (scope 13.2, Task 2.2): the agent is told, once, and only the right one.

Approach: rounds of the collector in this process, on the throwaway machine of test_card.py: fake terminals, fake store. `later`
moves its clock. What was typed to an agent is `got` of its terminal.
"""
import contextlib
import io
import os
import plistlib
import time
import unittest
from unittest import mock

from _helpers import REPO, load
from test_card import AT, CARD, DRIVER, LANE, CardBase

COLLECTOR = load("answer-collector.py")
PROMPT = "Do you want to proceed?\n\u276f 1. Yes\n  2. No\n"


class Collect(CardBase):
    def setUp(self):
        super().setUp()
        self.due, self.later = {}, 0

    def round(self, later=0):
        """One round, `later` seconds after the last one."""
        self.later += later
        at, out = time.time() + self.later, io.StringIO()
        env = {k: v for k, v in self.env.items() if not k.startswith(("HERDR_", "HC_"))}       # started at login, in no terminal
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(COLLECTOR.time, "time", lambda: at), contextlib.redirect_stdout(out):
            self.up = COLLECTOR.round_(self.due)
        return out.getvalue()

    def got(self, terminal=DRIVER):
        return self.now(terminal)["got"]

    def answered(self, **more):
        self.owned()
        cid = self.raised(**more)
        self.store.alex(cid, words="SECRET words; rm -rf /")
        return cid

    def line(self, cid):
        return f"card {cid} was answered"

    def results(self):
        return [b["result"] for b in self.posts("/delivery")]


class Told(Collect):
    def test_one_line_and_nothing_of_the_answer(self):
        cid = self.answered()
        self.round()
        self.assertEqual(self.got(), [self.line(cid)])
        self.assertEqual((self.got(LANE), self.results()), ([], ["told"]))

    def test_again_after_two_minutes_then_every_ten_until_read(self):
        cid = self.answered()
        for later, times in ((0, 1), (5, 1), (110, 1), (10, 2), (300, 2), (290, 2), (15, 3), (605, 4)):
            self.round(later)
            self.assertEqual(self.got(), [self.line(cid)] * times)
        self.card("read", cid)
        self.round(1000)
        self.assertEqual(len(self.got()), 4)

    def test_an_open_card_is_not_told(self):
        self.owned()
        self.raised()
        self.round()
        self.assertEqual(self.got(), [])

    def test_two_answers_at_once(self):
        ids = [self.answered(), self.raised()]
        self.store.alex(ids[1], option="1")
        self.round()
        self.assertEqual(sorted(self.got()), sorted(map(self.line, ids)))
        for cid in ids:
            self.card("read", cid)
            self.card("decide", cid, "Done")
        self.assertEqual([self.stands(c) for c in ids], ["decided"] * 2)

    def test_the_mac_was_asleep(self):
        cid = self.answered()
        self.store.down = True                          # its network is not back yet
        self.round(8 * 3600)
        self.assertIs(self.up, False)
        self.store.down = False
        self.round(5)
        self.assertEqual(self.got(), [self.line(cid)])

    def test_raised_while_the_queue_was_down(self):
        self.owned()
        self.store.down = True
        self.card("raise", self.file())
        self.round()
        self.assertEqual(len(self.box()), 1)
        self.store.down = False
        self.round(5)
        self.assertEqual((len(self.store.cards), self.box()), (1, []))
        cid = list(self.store.cards)[0]
        self.store.alex(cid, option="1")
        self.round(5)
        self.assertEqual(self.got(), [self.line(cid)])

    def test_a_card_outside_a_scope_goes_to_who_asked(self):
        cid = self.raised(at=LANE, scope="app/0", phase=None)
        self.store.alex(cid, option="1")
        self.round()
        self.assertEqual((self.got(), self.got(LANE)), ([], [self.line(cid)]))

    def test_words_fetched_while_nobody_looked_are_told_again(self):
        """The reply to the agent's own `read` was lost and the collector sent it again: the store calls it read, the agent has not seen it."""
        cid = self.answered()
        self.store.down = True
        self.card("read", cid, "--scope", self.SCOPE, rc=1)
        self.store.down = False
        self.round()
        self.round(60)
        self.assertEqual(self.got(), [self.line(cid)])
        self.assertIn("SECRET words", self.card("read", cid))
        self.round(1000)
        self.assertEqual(len(self.got()), 1)


class NotTold(Collect):
    """Nothing is typed into what is not the right agent at its input line, and the card says why, once per reason."""

    def blocked(self, cid, why, terminal=DRIVER):
        self.round()
        self.round(60)
        self.round(60)
        self.assertEqual((self.got(terminal), self.results()), ([], ["blocked"]))
        self.assertRegex(self.store.cards[cid]["delivery"]["why"], why)

    def test_at_a_permission_prompt(self):
        cid = self.answered()
        self.put(DRIVER, screen=PROMPT)
        self.blocked(cid, "not at its input line")
        self.put(DRIVER, screen="\u276f ")
        self.round(60)
        self.assertEqual((self.got(), self.results()), ([self.line(cid)], ["blocked", "told"]))

    def test_the_agent_is_gone(self):
        cid = self.answered()
        self.put(DRIVER, agent=None, status=None, prog="")
        self.blocked(cid, "no agent runs there")

    def test_the_terminal_is_a_lane_now(self):
        cid = self.answered()
        with self.as_(DRIVER):
            CARD.load("dispatch-log").op_lane(DRIVER, "t", "9-x", "dispatched")
        self.blocked(cid, ".")

    def test_the_terminal_drives_another_scope_now(self):
        cid = self.answered()
        with self.as_(DRIVER, "another"):
            CARD.register("app/8")
        self.blocked(cid, "no driver of app/9")

    def test_the_same_number_of_another_repo(self):  # r1-04
        cid = self.answered()
        with self.as_(DRIVER, "another"):
            CARD.register("second/9")
        self.blocked(cid, "no driver of app/9")

    def test_a_driver_that_only_registered(self):  # r1-05
        """It is in the dispatch log for this scope, in a new conversation, but did not take over: the turn is an earlier one's."""
        cid = self.answered()
        with self.as_(DRIVER, "another"):
            CARD.register(self.SCOPE)
        self.blocked(cid, "no driver of app/9")

    def test_taken_over_elsewhere_since_the_round_began(self):  # r1-05
        cid = self.answered()
        real = COLLECTOR.not_its_driver

        def late(view, term):
            why = real(view, term)
            s = self.store.scope(self.SCOPE)
            s["owner"], s["turn"] = "other-box/w1:p1", "ev-" + "0" * 16
            self.store.cards[cid]["owner"] = s["owner"]
            return why
        with mock.patch.object(COLLECTOR, "not_its_driver", late):
            self.round()
        self.assertEqual((self.got(), self.results()), ([], []))

    def test_read_since_the_round_began(self):  # r2-10
        cid, real = self.answered(), COLLECTOR.not_its_driver

        def late(view, term):
            self.card("read", cid)
            return real(view, term)
        with mock.patch.object(COLLECTOR, "not_its_driver", late):
            self.round()
        self.assertEqual((self.got(), self.results(), self.store.cards[cid]["delivery"]["result"]), ([], [], "read"))

    def test_printed_since_the_round_began(self):  # r3-07
        cid, real = self.answered(), COLLECTOR.not_its_driver
        self.store.down = True
        self.card("read", cid, "--scope", self.SCOPE, rc=1)
        self.store.down = False
        self.round()

        def late(view, term):
            self.assertIn("SECRET words", self.card("read", cid))
            return real(view, term)
        with mock.patch.object(COLLECTOR, "not_its_driver", late):
            self.round(60)
        self.assertEqual((self.got(), self.results()), ([], []))

    def test_the_card_moves_on_while_a_draft_holds_the_line(self):  # r2-02
        """The adapter asks again during the wait (test_herdr_ui.py); here, what the collector answers it then."""
        real, typed, moved = COLLECTOR.card.load, [], []
        for moves in (lambda cid: self.card("decide", cid, "done"), lambda cid: self.owned(at=LANE)):
            ui = real("herdr-ui")
            cid = self.answered()

            def nudge(term, text, stale=lambda: ""):
                why = stale()
                if not why:
                    moved.append(moves(cid))
                    why = stale()
                if why:
                    raise ui.Stop(why)
                typed.append(text)
            here = mock.Mock(Stop=ui.Stop, this_machine=ui.this_machine, for_address=lambda term: mock.Mock(nudge=nudge))
            with self.subTest(moves=moves), mock.patch.object(COLLECTOR.card, "load", lambda name: here if name == "herdr-ui" else real(name)):
                self.round()
                self.assertEqual((typed, self.results()), ([], []))
            self.assertEqual(len(moved), 1)
            moved.clear()
            self.due.clear()

    def test_nobody_drives_the_scope(self):
        cid = self.raised()
        self.store.alex(cid, option="1")
        self.round()
        self.assertEqual((self.got(), self.results()), ([], []))
        self.owned(at=LANE)
        self.round(5)
        self.assertEqual((self.got(), self.got(LANE)), ([], [self.line(cid)]))

    def test_a_refused_report_is_made_again(self):  # r1-19
        """Refused at once, or later out of the outbox, where it goes to refused/ like any other write."""
        cid = self.answered()
        self.put(DRIVER, screen=PROMPT)
        real = self.store.handle
        no = lambda status, error: lambda path, body: (status, {"error": error, "why": "x"}) if path.endswith("/delivery") else real(path, body)
        for answers, kept in (([(400, "invalid")], 0), ([(503, "unavailable"), (400, "invalid")], 1)):
            self.due.clear()
            for a in answers:
                self.store.handle = no(*a)
                self.round(5 if a[0] == 400 else 60)
            self.assertEqual((len(self.box()), len(self.box("refused"))), (0, kept))
            self.assertIsNone(self.store.cards[cid]["delivery"])
        self.store.handle = real
        self.round(60)
        self.assertEqual(self.store.cards[cid]["delivery"]["result"], "blocked")

    def test_a_report_that_another_run_sends_and_is_refused_is_made_again(self):  # r2-07
        cid = self.answered()
        self.put(DRIVER, screen=PROMPT)
        real, status = self.store.handle, 503
        self.store.handle = lambda path, body: (status, {"error": {503: "unavailable", 400: "invalid"}[status], "why": "x"}) if path.endswith("/delivery") else real(path, body)
        self.round()
        self.due.clear()                                          # a collector that starts again
        self.round(60)
        self.assertEqual(len(self.box()), 1)                      # still on its way, so not said twice
        status = 400
        self.assertIn("REFUSED", self.card("send"))
        self.store.handle = real
        self.round(60)
        self.assertEqual(self.store.cards[cid]["delivery"]["result"], "blocked")

    def test_an_odd_file_in_unshown_does_not_keep_the_others(self):  # r3-03
        cid = self.answered()
        body = {"id": "ev-" + "1" * 16, "by": AT[DRIVER], "result": "told"}
        with self.as_(DRIVER):
            CARD.write(CARD.folder("unshown") + "/1.json", {**CARD.item(f"/api/cards/{cid}/delivery", body, self.SCOPE, cid, AT[DRIVER]), "at": 0})
        self.round()
        self.assertEqual(self.got(), [self.line(cid)])

    def test_a_report_that_another_run_sends_meanwhile_is_not_made_again(self):  # r3-05
        cid = self.answered()
        self.put(DRIVER, screen=PROMPT)
        handle, tell = self.store.handle, COLLECTOR.tell
        self.store.handle = lambda path, body: (503, {"error": "unavailable"}) if path.endswith("/delivery") else handle(path, body)
        self.round()
        self.due.clear()

        def late(view):
            self.store.handle = handle
            self.card("send")
            return tell(view)
        with mock.patch.object(COLLECTOR, "tell", late):
            self.round(60)
        self.assertEqual(self.store.cards[cid]["delivery"]["result"], "blocked")
        self.assertEqual(len({b["id"] for b in self.posts("/delivery")}), 1)

    def test_an_odd_card_does_not_keep_the_others(self):
        ids = [self.answered(), self.raised()]
        self.store.alex(ids[1], option="1")
        real = COLLECTOR.tell

        def odd(view):
            if view["id"] == ids[1]:
                raise KeyError("x")
            return real(view)
        with mock.patch.object(COLLECTOR, "tell", odd):
            self.round()
        self.assertEqual((self.got(), sorted(self.results())), ([self.line(ids[0])], ["blocked", "told"]))


class ANewDriver(Collect):
    def test_the_old_one_gets_nothing_more(self):
        cid = self.answered()
        self.owned(at=LANE)
        self.round()
        self.assertEqual((self.got(), self.got(LANE)), ([], [self.line(cid)]))

    def test_told_again_when_the_old_one_had_read_it(self):
        cid = self.answered()
        self.round()
        self.card("read", cid)
        self.owned(at=LANE)
        self.round(5)
        self.assertEqual((len(self.got()), self.got(LANE)), (1, [self.line(cid)]))
        self.assertIn(f"ALREADY READ by {AT[DRIVER]}", self.card("read", cid, at=LANE))

    def test_restarted_in_the_same_terminal(self):
        cid = self.answered()
        self.round()
        self.owned(session="after-clear")
        self.round(5)
        self.assertEqual(self.got(), [self.line(cid)] * 2)
        self.assertIn("SECRET words", self.card("read", cid, session="after-clear"))

    def test_another_machine_is_not_this_ones_business(self):
        cid = self.answered()
        self.store.scope(self.SCOPE)["owner"] = self.store.cards[cid]["owner"] = f"other-box/{DRIVER}"
        self.round()
        self.assertEqual((self.got(), self.results()), ([], []))


class TheLoop(Collect):
    def test_once_and_a_failure(self):
        with mock.patch.object(COLLECTOR, "round_", side_effect=RuntimeError("x")), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(COLLECTOR.main(["--once"]), 0)
            self.assertEqual(COLLECTOR.main(["--what"]), 2)
        self.assertIn("RuntimeError: x", err.getvalue())

    def test_the_login_items_start_it(self):
        with open(os.path.join(REPO, "scripts/login/answer-collector.plist"), "rb") as f:
            mac = plistlib.load(f)
        with open(os.path.join(REPO, "scripts/login/answer-collector.service")) as f:
            linux = f.read()
        self.assertTrue(mac["KeepAlive"] and mac["RunAtLoad"])
        self.assertIn("Restart=always", linux)
        for text in (" ".join(mac["ProgramArguments"]), linux):
            self.assertIn("Projects/ai-skills/scripts/answer-collector.py", text)


if __name__ == "__main__":
    unittest.main()
