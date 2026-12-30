"""Tests for scripts/card-hook.py (scope 13.2, Task 2.3): what an agent is told at its start and at every turn, and that a
failing hook never stops it. Runs in this process on the throwaway machine of test_card.py; the last class starts the script."""
import json
import os
import subprocess
import sys
import unittest

from _helpers import load, script
from test_card import AT, CARD, DRIVER, LANE, CardBase

HOOK = load("card-hook.py")


class Hook(CardBase):
    def hook(self, name="UserPromptSubmit", at=DRIVER, session=None):
        with self.as_(at, session):
            out = HOOK.reply({"hook_event_name": name, "session_id": session or "s-" + at})
        if name == "Stop":
            return (out or {}).get("reason", "")
        self.assertIn((out or {"hookSpecificOutput": {"hookEventName": name}})["hookSpecificOutput"]["hookEventName"], name)
        return out["hookSpecificOutput"]["additionalContext"] if out else ""


class Turn(Hook):
    def test_nothing_to_say(self):
        n = len(self.store.calls)
        self.assertEqual((self.hook(), self.hook("Stop"), len(self.store.calls)), ("", "", n))
        self.owned()
        self.assertEqual((self.hook("SessionStart"), self.hook()), ("", ""))

    def test_answered_until_decided_and_never_the_words(self):
        self.owned()
        cid, other = self.raised(), self.raised(door="one-way")
        self.store.alex(cid, words="SECRET")
        for _ in range(2):
            text = self.hook()
            self.assertRegex(text, rf"(?s)Alex answered.*{cid}.*wait for Alex.*{other}")
            self.assertNotIn("SECRET", text)
            self.card("read", cid)
        self.card("decide", cid, "Done")
        self.assertNotIn(cid, self.hook())

    def test_a_pressed_promotion_is_the_runs_not_the_drivers(self):
        self.owned()
        cid = self.promotion()
        self.store.press(cid, "promote")
        text = self.hook()
        self.assertRegex(text, rf"(?s)Alex pressed.*Wait: the ship.py run.*{cid}")
        self.assertNotIn("Alex answered", text)
        self.assertIn("the ship.py run takes it", self.card("list", self.SCOPE))

    def test_a_production_card_no_run_waits_at(self):  # 13.3-ship-r1-21, r1-20, r1-23
        self.owned()
        open_, pressed = self.promotion(), self.promotion(at=LANE)
        self.store.press(pressed, "promote")
        self.assertNotIn("No ship.py run waits", self.hook())
        self.card("expire", open_, "gone", rc=1)                      # its run is there: nobody else ends it
        for cid, at in ((open_, DRIVER), (pressed, LANE)):
            with self.as_(at):
                CARD.call("POST", f"/api/cards/{cid}/wait", {"by": AT[at], "promotion": self.store.cards[cid]["content"]["promotion"], "waits": False})
        self.card("expire", pressed, "gone", rc=1)                    # it took a press: it may be on its way to say so
        self.store.later()
        text = self.hook()
        self.assertRegex(text, r"(?s)prod-declined, a no too.*resume.*decide ID.*no decision:.*expire ID")
        self.assertRegex(text, rf"(?s)No ship.py run waits at these.*({open_}.*{pressed}|{pressed}.*{open_})")
        self.assertNotIn("Alex pressed", text)
        self.assertNotIn("wait for Alex", text)
        self.assertEqual(self.card("list", self.SCOPE).count("no run waits at it any more"), 2)
        self.card("expire", open_, "its run is gone")
        self.card("decide", pressed, "Production approved, as its journal says")
        self.assertEqual((self.stands(open_), self.stands(pressed)), ("expired", "decided"))
        self.assertEqual(self.hook(), "")

    def test_no_longer_the_owner(self):
        self.owned()
        self.raised()
        self.owned(at=LANE)
        self.assertEqual(self.hook(), f"You no longer own {self.SCOPE}: {AT[LANE]} has it. Stop work on it and tell Alex.")
        self.assertNotIn("no longer", self.hook(at=LANE))

    def test_after_a_clear(self):
        self.owned()
        self.assertIn(f"take-over {self.SCOPE}", self.hook(session="new"))
        self.owned(at=LANE)
        self.assertEqual((self.hook(session="new"), self.hook()), ("", ""))         # that conversation is over, and so is its turn

    def test_refused_writes_until_cleared(self):
        self.owned()
        self.store.down = True
        cid = self.raised()
        self.store.down = False
        self.store.handle = lambda path, body: (400, {"error": "invalid", "why": "no such thing"})
        self.card("send")
        del self.store.handle
        self.assertRegex(self.hook(), f"(?s)refused.*{cid}.*no such thing")
        self.card("clear", cid)
        self.assertEqual(self.hook(), "")

    def test_the_queue_is_down(self):
        self.owned()
        self.store.down = True
        self.assertEqual(self.hook(), HOOK.DOWN)

    def test_outside_a_scope(self):
        cid = self.raised(at=LANE, scope="app/0", phase=None)
        self.assertIn(cid, self.hook(at=LANE))
        self.assertEqual(self.hook(), "")


class Stop(Hook):
    def test_a_lane_waits_for_its_outbox(self):
        self.owned()
        with self.as_(DRIVER):
            CARD.load("dispatch-log").op_lane(LANE, "t", "9-x", "dispatched")
        self.assertEqual(self.hook("Stop", at=LANE), "")
        self.store.down = True
        self.raised(at=LANE)
        self.assertIn("card.py send --wait", self.hook("Stop", at=LANE))
        self.assertEqual(self.hook("Stop"), "")                                      # a driver is not a lane
        self.store.down = False
        self.card("send", at=LANE)
        self.assertEqual(self.hook("Stop", at=LANE), "")

    def test_only_its_own_scopes_writes(self):  # r1-16
        self.raised(at=LANE, scope="app/0", phase=None)
        self.store.down = True
        for scope, phase in (("other/9", "9.1"), ("app/0", None)):
            self.raised(at=DRIVER, scope=scope, phase=phase)
        for name, held in (("app/9", False), ("other/9", True), ("9-x", True), ("plans/9", True), ("8-x", False)):
            with self.as_(DRIVER):
                CARD.load("dispatch-log").op_lane(LANE, "t", name, "dispatched")
            self.assertEqual("1 of your" in self.hook("Stop", at=LANE), held, name)

    def test_a_log_that_cannot_be_read_lets_no_lane_go(self):  # r1-12
        self.store.down = True
        self.raised(at=DRIVER)
        os.makedirs(self.tmp + "/.config/herdr", exist_ok=True)
        with open(self.tmp + "/.config/herdr/concurrency-log.jsonl", "a") as f:
            f.write("{\n")
        self.assertIn("card.py send --wait", self.hook("Stop", at=LANE))
        self.store.down = False
        self.card("send", at=LANE)
        self.assertEqual(self.hook("Stop", at=LANE), "")                             # nothing left to lose

    def test_a_write_that_cannot_be_read_still_counts(self):  # r1-11
        with self.as_(DRIVER):
            CARD.load("dispatch-log").op_lane(LANE, "t", "9-x", "dispatched")
            box = CARD.folder("outbox")
        self.raised(at=LANE)
        whole = json.loads(open(self.raised_unsent(box)).read())
        less = [{k: v for k, v in whole.items() if k != gone} for gone in whole]                           # r2-05
        odd = [{**whole, "path": "delivery"}, {**whole, "path": "/api/cards/cd-other/delivery"}, {**whole, "card": None},         # r3-03
               {**whole, "path": "/api/x"}, {**whole, "body": {}}, {**whole, "scope": "9"}, {**whole, "body": {"id": "cd-x"}}]
        for text in ("{", "[]", "{}", *map(json.dumps, less + odd)):
            with open(box + "/1-cd-x.json", "w") as f:
                f.write(text)
            self.assertRegex(self.hook("Stop", at=LANE), "not done: 1 of(?s:.*)1-cd-x.json cannot be read")
            self.raised(at=LANE)                                                     # it holds up no other
            self.assertRegex(self.card("send", rc=1, at=LANE), "1-cd-x.json cannot be read(?s:.*)1 writes of yours still wait")
        self.assertEqual(len(self.store.cards), 1 + 3 + len(less + odd))

    def raised_unsent(self, box):
        """The file of a raise that waits, moved out of the way."""
        self.store.down = True
        self.raised(at=LANE)
        self.store.down = False
        name, = os.listdir(box)
        os.rename(os.path.join(box, name), self.tmp + "/whole")
        return self.tmp + "/whole"


class NeverStopsAnAgent(Hook):
    def test_whatever_it_is_given(self):
        env = {**self.env, "HERDR_PANE_ID": DRIVER}
        self.owned()
        self.store.stop()
        for text in ("", "[]", "{", '{"hook_event_name": "Stop"}', '{"hook_event_name": "Else"}'):
            got = subprocess.run([sys.executable, script("card-hook.py")], capture_output=True, text=True, input=text, env=env)
            self.assertEqual((got.returncode, got.stdout, got.stderr), (0, "", ""), text)

    def test_as_a_program(self):
        self.owned()
        cid = self.raised()
        got = subprocess.run([sys.executable, script("card-hook.py")], capture_output=True, text=True, input=json.dumps({"hook_event_name": "SessionStart", "session_id": "s-" + DRIVER}),
                  env={**self.env, "HERDR_PANE_ID": DRIVER})
        self.assertIn(cid, json.loads(got.stdout)["hookSpecificOutput"]["additionalContext"])


if __name__ == "__main__":
    unittest.main()
