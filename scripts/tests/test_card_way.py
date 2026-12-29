"""A decision card's whole way, on the queue's real store (scope 13.2): raised, answered on the page, told, read, closed.

Approach: the throwaway machine and collector rounds of test_answer_collector.py, with real_store.py behind them. Alex answers with
the page's own request (`press`), through the same door as the agent's, so a reply to him can be lost too. Runs only with
CARD_STORE_QUEUE=<a queue folder>: the fake has no route for him.
"""
import unittest

from real_store import QUEUE, press
from test_answer_collector import Collect
from test_card import AT, DRIVER, LANE

WORDS = "Show them, but only\n  this month's: \"closed\" & paid.  "
PRESS = "ev-" + "5" * 24


@unittest.skipUnless(QUEUE, "the real store: set CARD_STORE_QUEUE=<a queue folder>")
class WholeWay(Collect):
    def answer(self, cid, **body):
        return press(self.store.url, f"/api/cards/{cid}/answer", **body)

    def closes(self, cid, at=DRIVER, before=()):
        """Told in one line, read once, decided; then nothing more is typed."""
        self.round()
        self.round(5)
        self.assertEqual(self.got(at), [*before, self.line(cid)])
        out = self.card("read", cid, at=at)
        self.assertEqual(out.count(WORDS), 1, out)
        self.assertNotIn("ALREADY READ", out)
        self.round(1000)
        self.card("decide", cid, "This month's", at=at)
        self.round(1000)
        self.assertEqual(self.got(at), [*before, self.line(cid)])
        self.assertEqual((self.stands(cid), self.box(), self.box("refused"), self.box("unshown")), ("decided", [], [], []))

    def test_answered_told_read_decided(self):
        self.owned()
        cid = self.raised()
        self.round()
        self.assertEqual(self.got(), [])
        status, reply = self.answer(cid, words=WORDS)
        self.assertEqual((status, reply["state"], reply["answer"]["words"]), (201, "answered", WORDS))
        self.closes(cid)

    def test_no_longer_needed(self):
        self.owned()
        cid = self.raised()
        self.card("expire", cid, "The list is gone")
        status, reply = self.answer(cid, words=WORDS)
        self.assertEqual((status, reply["error"], reply["state"]), (409, "wrong_state", "expired"))
        self.round()
        self.assertEqual(self.got(), [])

    def test_the_reply_to_his_answer_is_lost(self):
        self.owned()
        cid = self.raised()
        self.store.lose = 1
        with self.assertRaises(OSError):
            self.answer(cid, id=PRESS, words=WORDS)
        status, reply = self.answer(cid, id=PRESS, words=WORDS)                 # "Try again": the same press
        self.assertEqual((status, reply["duplicate"], reply["answer"]["words"]), (200, True, WORDS))
        status, reply = self.answer(cid, words="Hide them")                     # another place, later
        self.assertEqual((status, reply["error"], reply["answer"]["words"]), (409, "already_answered", WORDS))
        self.closes(cid)

    def test_he_takes_back_what_a_ruling_settled(self):
        self.owned()
        again = {"pattern": "Show closed cards in a list?"}
        first = self.raised("--ask", **again)
        self.answer(first, id=PRESS, words=WORDS, keep=True)
        self.closes(first)
        rid = "ru-" + PRESS[3:]
        cid = self.raised("--ruling", rid, **again)
        self.assertEqual(self.stands(cid), "decided")
        self.assertEqual(press(self.store.url, f"/api/cards/{cid}/undo-ruling")[0], 201)
        self.assertEqual(self.stands(cid), "open")
        self.answer(cid, words=WORDS)
        self.closes(cid, before=[self.line(first)])
        self.assertEqual(press(self.store.url, f"/api/rulings/{rid}/undo")[0], 201)
        self.assertEqual(self.stands(self.raised("--ruling", rid, **again)), "open")        # asked after all

    def test_taken_over_before_the_read(self):
        self.owned()
        cid = self.raised()
        self.answer(cid, words=WORDS)
        self.round()
        self.owned(at=LANE)
        out = self.card("read", cid, rc=1)
        self.assertIn(AT[LANE], out)
        self.assertNotIn(WORDS, out)
        self.closes(cid, at=LANE)
        self.assertEqual(self.got(), [self.line(cid)])

    def test_taken_over_after_the_read(self):
        self.owned()
        cid = self.raised()
        self.answer(cid, words=WORDS)
        self.card("read", cid)
        self.owned(at=LANE)
        self.round()
        self.assertEqual((self.got(), self.got(LANE)), ([], [self.line(cid)]))
        self.assertRegex(self.card("read", cid, at=LANE), f"(?is)already read.*{AT[DRIVER]}")

    def test_the_phase_ends(self):
        self.owned()
        two, one, done = self.raised(), self.raised(door="one-way"), self.raised()
        self.answer(done, words=WORDS)
        self.card("phase-end", self.SCOPE, "9.1", "9.2")
        self.assertEqual([self.stands(c) for c in (two, one, done)], ["expired", "carried", "answered"])
        self.assertEqual(self.answer(two, words=WORDS)[1]["error"], "wrong_state")
        self.closes(done)
        self.assertEqual(self.answer(one, words=WORDS)[0], 201)
        self.closes(one, before=[self.line(done)])

    def test_his_terminal_words_for_production(self):
        self.owned()
        cid = self.raised(door="one-way", environment="production")
        self.assertEqual(self.answer(cid, words=WORDS)[1]["error"], "use_terminal")
        self.card("said", cid, "go ahead")
        old = self.store.cards[cid]["said"]["id"]
        self.card("said", cid, WORDS)
        self.assertEqual(self.answer(cid, said_id=old)[1]["error"], "said_changed")
        self.assertEqual(self.answer(cid, said_id=self.store.cards[cid]["said"]["id"])[0], 201)
        self.closes(cid)


if __name__ == "__main__":
    unittest.main()
