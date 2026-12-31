"""Alex is not asked twice (scope 13.6, finish row p2-rulings): "do not ask me this again" answers the repeat, and nothing else.

Approach: card.py on test_card.py's throwaway machine, against the fake store or the real one (real_store.py). Which rulings are
shown, and what happens when two disagree, is test_card.py's Rulings."""
import os
import subprocess
import unittest

from real_store import ask
from test_card import CardBase

SAME = {"pattern": "Show closed cards in a list?"}


class AskedOnce(CardBase):
    def setUp(self):
        super().setUp()
        self.owned()
        self.rid = self.store.alex(self.raised(environment="development", **SAME), words="Always hide them", keep=True)

    def again(self, *args, rc=0, **more):
        return self.card("raise", self.file(**{"environment": "development", **SAME, **more}), *args, rc=rc)

    def test_the_repeat_is_answered_and_not_raised(self):
        n = len(self.store.cards)
        self.assertIn(self.rid, self.again(rc=3))                # looked up before anything is asked
        self.assertEqual(len(self.store.cards), n)
        out = self.again("--ruling", self.rid)
        self.assertRegex(out, r"SETTLED cd-\w+ .*\nAlways hide them")
        (kept,) = [c for c in self.store.cards.values() if c.get("ruling")]
        self.assertEqual((kept["state"], kept["ruling"]), ("decided", self.rid))       # listed under Settled, to be taken back

    def test_not_for_another_business(self):
        other = self.tmp + "/Projects/other/web"
        os.makedirs(other)
        for args in (["init", "-q", "-b", "main"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "x"]):
            subprocess.run(["git", "-C", other, *args], check=True)
        os.chdir(other)
        self.assertIn(": open", self.again(scope="web/3", phase="3.1"))
        self.assertIn(": open", self.again("--ruling", self.rid, scope="web/3", phase="3.1"))
        self.assertEqual({c["business"] for c in self.posts("/cards")}, {"acme", "other"})

    def test_not_for_another_environment(self):
        self.assertIn(": open", self.again(environment="staging"))
        self.assertIn(": open", self.again("--ruling", self.rid, environment="staging"))

    def test_one_that_was_taken_back_is_asked_again(self):
        self.store.undo(self.rid)
        self.assertIn(": open", self.again())
        self.assertIn(": open", self.again("--ruling", self.rid))

    def test_never_for_a_one_way_door(self):
        self.assertIn(": open", self.again(door="one-way"))      # not even shown one
        self.again("--ruling", self.rid, door="one-way", rc=1)
        card = {**self.posts("/cards")[-1], "id": "cd-" + "7" * 16, "ruling": self.rid}
        self.assertEqual(card["door"], "one-way")
        status, reply = ask(self.store.url, "/api/cards", card)  # and the queue itself refuses it
        self.assertIn((status, reply["error"]), ((400, "invalid"), (409, "ruling_invalid")))
        self.assertIn("two-way", str(reply))


if __name__ == "__main__":
    unittest.main()
