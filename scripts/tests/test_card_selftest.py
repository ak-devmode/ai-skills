"""Tests for `card.py selftest` (scope 13.2): one test card, there and back, and closed however the run ends.

Approach: the throwaway machine and collector rounds of test_answer_collector.py. The command looks at its card again and again;
`does` is what happens between two looks: Alex presses, the collector makes a round. So --live runs whole here, against the stand-in
queue and fake terminals, and never against a real one.
"""
import contextlib
import io
import os
import re
import signal
import unittest
from unittest import mock

from test_answer_collector import Collect
from test_card import AT, CARD, DRIVER


class SelfTest(Collect):
    def live(self, *does, rc=1, wait="60", told=0):
        """Run it, one of `does` at each pause; the last one goes on. (what it printed, its card)"""
        todo = list(does)

        def pause(cid, want):
            (todo.pop(0) if len(todo) > 1 else todo[0])(cid, want)
        with mock.patch.object(CARD, "nap", pause), mock.patch.object(CARD, "TOLD", told):
            out = self.card("selftest", "--live", "--wait", wait, rc=rc)
        cid = next(iter(self.store.cards), None)
        for box in ("outbox", "refused", "unshown", "turns", "asked"):
            self.left = getattr(self, "left", {})
            self.left[box] = self.box(box)
        return out, cid

    def press(self, cid, want):
        self.store.alex(cid, option=want)

    def collect(self, cid, want):
        self.round(40)

    def nothing(self, cid, want):
        pass

    def failed(self, out, step, cid, state):
        self.assertRegex(out, f"FAILED at: {step}")
        self.assertIn(f"The test card {cid} is closed", out)
        self.assertEqual(self.stands(cid), state)
        self.assertNotIn("PASSED", out)

    def test_there_and_back(self):
        self.owned()
        mine = self.raised()                                    # a real card that waits stays as it is
        out = self.card_of(self.live(self.press, self.collect, rc=0, told=60)[0])
        self.assertEqual(self.got(), [self.line(out)])
        self.assertEqual((self.stands(out), self.stands(mine)), ("decided", "open"))
        self.assertEqual([len(self.left[b]) for b in ("outbox", "refused", "unshown")], [0, 0, 0])
        self.assertEqual([h["scope"] for h in self.left["turns"]], [self.SCOPE])
        self.assertEqual([i["card"] for i in self.left["asked"]], [mine])
        k = self.store.cards[out]["content"]
        self.assertEqual((k["environment"], k["kind"], k["door"], k["asked_by"]), ("none", "decision", "two-way", AT[DRIVER]))
        want = {"1": "Green", "2": "Blue"}[self.store.cards[out]["answer"]["option"]]
        self.assertEqual(k["question"], f"Test only: please press {want}. Will you?")   # so he can do it from the phone
        self.assertFalse(k.get("pattern"))                          # so he cannot keep the answer as a ruling

    def card_of(self, out):
        self.assertIn("PASSED", out)
        return re.search(r"Test card (cd-\w+)", out).group(1)

    def test_the_told_agent_reads_it_first(self):
        out, cid = self.live(self.press, lambda c, w: (self.collect(c, w), CARD.quietly("read", c)), rc=0, told=2)
        self.assertEqual((self.card_of(out), self.stands(cid)), (cid, "decided"))

    def test_a_read_that_nobody_was_told_of(self):
        out, cid = self.live(self.press, lambda c, w: CARD.quietly("read", c))
        self.failed(out, "tell this terminal", cid, "decided")

    def views(self, change):
        """From now on the queue's reply about one card goes through `change`."""
        real = CARD.get
        return mock.patch.object(CARD, "get", lambda path, *a, **q: change(real(path, *a, **q)) if path.startswith("/api/cards/") else real(path, *a, **q))

    def test_typed_words_are_no_press(self):
        words = lambda c, want: self.store.alex(c, words=f"No, option {want}. His exact words:\n{ {'1': 'Green', '2': 'Blue'}[want] }\n")
        out, cid = self.live(words, self.collect, told=60)
        self.failed(out, "read the answer", cid, "decided")

    def test_a_reply_that_is_not_this_card(self):
        for change in (lambda v: {**v, "id": "cd-0000000000000000", "state": "decided"}, lambda v: {"turn": v["turn"]},
                       lambda v: {**v, "scope": "other/0", "state": "decided"}):
            with self.subTest(), self.views(change):
                out, _ = self.live(self.nothing, wait="0")
                self.assertRegex(out, "(?s)FAILED at: his press.*NOT known to be closed")

    def test_a_broken_reply_still_closes(self):
        with self.views(lambda v: {**v, "delivery": "odd"} if v["state"] == "answered" else v):
            out, cid = self.live(self.press, self.nothing)
        self.failed(out, "tell this terminal", cid, "decided")

    def test_the_raise_breaks_after_the_queue_has_it(self):
        with mock.patch.object(CARD, "remember", side_effect=[OSError("disk full")] + [None] * 9):
            out, cid = self.live(self.nothing)
        self.failed(out, "raise the card.*disk full", cid, "expired")

    def test_the_queue_goes_down_after_the_press(self):
        out, cid = self.live(self.press, lambda c, w: setattr(self.store, "down", True), told=1)
        self.assertRegex(out, "(?s)FAILED at: tell this terminal.*NOT known to be closed: QUEUED")
        self.store.down = False
        self.card("send")
        self.assertEqual((self.stands(cid), self.box("refused")), ("decided", []))

    def test_two_runs_do_not_share_a_scope(self):
        for _ in "12":
            self.live(self.nothing, wait="0")
        self.assertEqual(len({c["scope"] for c in self.store.cards.values()}), 2)

    def test_a_wait_without_an_end_and_an_address_that_is_wrong(self):
        for wait in ("nan", "inf", "-1"):
            self.assertIn("--wait", self.card("selftest", "--live", f"--wait={wait}", rc=1))
        self.env["DECISION_QUEUE_URL"] = "localhost:1"
        self.assertRegex(self.live(self.nothing)[0], "FAILED at: reach the queue")
        self.assertEqual(self.posts(), [])

    def test_nobody_presses(self):
        out, cid = self.live(self.nothing, wait="0")
        self.failed(out, "his press. nobody pressed", cid, "expired")
        self.assertEqual(self.left, {b: [] for b in self.left})

    def test_the_other_button(self):
        out, cid = self.live(lambda c, want: self.press(c, {"1": "2", "2": "1"}[want]), self.collect, told=60)
        self.failed(out, "read the answer", cid, "decided")

    def test_the_collector_does_not_run(self):
        out, cid = self.live(self.press, self.nothing)
        self.failed(out, "tell this terminal.*reported nothing", cid, "decided")

    def test_the_collector_cannot_tell(self):
        self.put(DRIVER, agent=None, prog=None, status="unknown", screen="$ ", got=[])
        out, cid = self.live(lambda c, w: (self.press(c, w), self.collect(c, w)), self.nothing)
        self.failed(out, "tell this terminal.*blocked .*no agent runs there", cid, "decided")

    def test_something_else_closed_it(self):
        out, cid = self.live(lambda c, w: CARD.quietly("expire", c, "x"))
        self.failed(out, "his press. the card is expired", cid, "expired")

    def test_he_presses_while_it_gives_up(self):
        real, late = CARD.quietly, []

        def quietly(*argv):
            if argv[0] == "expire" and not late:
                late.append(self.store.alex(argv[1], option="1"))
            return real(*argv)
        with mock.patch.object(CARD, "quietly", quietly):
            out, cid = self.live(self.nothing, wait="0")
        self.failed(out, "his press", cid, "decided")

    def test_the_queue_goes_down_and_the_close_follows_by_itself(self):
        out, cid = self.live(lambda c, w: setattr(self.store, "down", True), wait="2")
        self.assertRegex(out, "(?s)FAILED at: his press. the queue does not answer.*NOT known to be closed: QUEUED")
        self.store.down = False
        self.card("send")
        self.assertEqual(self.stands(cid), "expired")

    def test_the_raise_reply_is_lost(self):
        self.store.lose = 1
        out, cid = self.live(self.nothing)
        self.failed(out, "raise the card. QUEUED", cid, "expired")

    def test_the_close_is_not_what_the_queue_shows(self):
        real = CARD.quietly
        with mock.patch.object(CARD, "quietly", lambda *a: (0, f"DECIDED {a[1]}") if a[0] == "decide" else real(*a)):
            out, cid = self.live(self.press, self.collect, told=60)
        self.assertRegex(out, f"(?s)FAILED at: read back.*answered.*{cid} is NOT known to be closed")

    def test_the_close_itself_breaks(self):
        with mock.patch.object(CARD, "drop", side_effect=OSError("disk full")):
            out, cid = self.live(self.nothing, wait="0")
        self.assertRegex(out, f"(?s)FAILED at: his press.*{cid} is NOT known to be closed: disk full")

    def test_stopped(self):
        before = signal.getsignal(signal.SIGTERM)
        out, cid = self.live(lambda c, w: (self.press(c, w), os.kill(os.getpid(), signal.SIGTERM)))
        self.failed(out, "his press. this run was stopped", cid, "decided")
        self.assertIs(signal.getsignal(signal.SIGTERM), before)

    def test_no_queue_and_a_queue_that_is_down(self):
        self.store.down = True
        self.assertRegex(self.live(self.nothing)[0], "FAILED at: reach the queue")
        self.env.pop("DECISION_QUEUE_URL")
        out = self.live(self.nothing, rc=4)[0]
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertEqual((self.left, self.posts()), ({b: [] for b in self.left}, []))

    def test_the_rehearsal_meets_nothing_real(self):
        self.env.pop("DECISION_QUEUE_URL")
        with self.as_(DRIVER):
            before = dict(os.environ)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(CARD.main(["selftest"]), 0)
            self.assertEqual(dict(os.environ), before)
        self.assertIn("PASSED", self.card("selftest", rc=0))
        self.assertEqual((self.got(), self.store.calls), ([], []))
        self.assertFalse(os.path.exists(self.env["HOME"] + "/.local/state/decision-queue"))


if __name__ == "__main__":
    unittest.main()
