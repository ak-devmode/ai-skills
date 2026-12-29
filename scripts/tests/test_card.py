"""Decision cards on the agent side (scope 13.2).

Approach: WaitingTime runs the real phase-clock.py in the throwaway projects root of
test_phase_clock.py, with the notes in the same folder, and reads the hours back with `show`.
NoAnswerFromAnAgent searches every shipped script for the route and header only Alex's press uses.
"""
import contextlib
import datetime
import io
import json
import os
import re
import subprocess
import unittest
from unittest import mock

from _helpers import REPO, load
from test_phase_clock import Base as ClockBase, H, T0

wait = load("card_wait.py")
ID, OTHER = "cd-0123456789ab", "cd-0123456789ac"


def iso(at):
    return datetime.datetime.fromtimestamp(at, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def card(at, id=ID, **more):
    return {"id": id, "created_at": iso(at), "blocks_phase": True, **more}


class WaitingTime(ClockBase):
    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, VERIFY_PROJECTS=self.top, DECISION_QUEUE_STATE=self.top + "/state",
                                VERIFY_LOCK_DIR=self.top + "/locks")
        patch.start()
        self.addCleanup(patch.stop)
        self.clock("start", self.plan, now=T0)

    def hours(self, at):
        return self.show(now=at)["waiting_hours"]

    def test_starts_when_raised_and_stops_when_answered(self):
        self.assertTrue(wait.start(card(T0 + H), self.plan))
        self.assertEqual(self.hours(T0 + 3 * H), 2)
        self.assertTrue(wait.stop(ID, iso(T0 + 4 * H).replace("Z", ".5Z")))
        self.assertEqual(self.hours(T0 + 9 * H), 3)
        self.assertEqual(wait.waiting(), [])

    def test_a_card_that_does_not_hold_up_its_phase_is_not_waiting(self):
        wait.start(dict(card(T0 + H), blocks_phase=False), self.plan)
        self.assertEqual((self.hours(T0 + 5 * H), wait.waiting()), (0, []))

    def test_two_cards_at_once_count_once(self):
        wait.start(card(T0 + H), self.plan)
        wait.start(card(T0 + 2 * H, OTHER), self.plan)
        wait.stop(ID, iso(T0 + 3 * H))
        self.assertEqual(self.hours(T0 + 4 * H), 3)
        wait.stop(OTHER, iso(T0 + 5 * H))
        self.assertEqual(self.hours(T0 + 9 * H), 4)

    def test_repeats_change_nothing(self):
        for _ in range(2):
            wait.start(card(T0 + H), self.plan)
        for _ in range(2):
            wait.stop(ID, iso(T0 + 2 * H))
        wait.start(card(T0 + H), self.plan)                   # once per phase
        wait.stop(ID, iso(T0 + 6 * H))
        self.assertEqual(self.hours(T0 + 9 * H), 1)
        self.assertEqual([r["event"] for r in self.records()], ["start", "wait", "resume"])

    def test_a_ruling_waits_only_once_undone(self):
        ruled = card(T0 + H, ruling="ru-0123456789ab")
        wait.start(ruled, self.plan)
        self.assertEqual(wait.waiting(), [])
        wait.start(ruled, self.plan, iso(T0 + 3 * H))
        self.assertEqual(self.hours(T0 + 5 * H), 2)

    def test_a_carried_card_waits_in_the_next_phase_once_that_runs(self):
        wait.start(card(T0 + H), self.plan)
        self.clock("finish", self.plan, now=T0 + 2 * H)
        following = self.make_plan("9.2", 2)
        wait.start(card(T0 + H), following)                   # phase-end: 9.2 has not started
        self.clock("start", following, now=T0 + 4 * H)
        [note] = wait.waiting()
        self.assertTrue(wait.again(note))                     # the collector's next round
        wait.stop(ID, iso(T0 + 5 * H))
        shown = {u: self.phase(u, T0 + 9 * H)["waiting_hours"] for u in ("9.1", "9.2")}
        self.assertEqual(shown, {"9.1": 1, "9.2": 1})

    def phase(self, unit, now):
        return json.loads(self.clock("show", "--scope", os.path.dirname(self.plan), "--unit", unit, "--json", now=now))[0]

    def test_a_clock_that_fails_is_one_line_and_the_stop_is_kept(self):
        wait.start(card(T0 + H), self.plan)
        for broken in (OSError("disk full"), subprocess.TimeoutExpired("clock", 60)):
            err = io.StringIO()
            with mock.patch.object(wait, "clock", side_effect=broken), contextlib.redirect_stderr(err):
                self.assertFalse(wait.stop(ID, iso(T0 + 2 * H)))
                self.assertFalse(wait.start(card(T0 + H, OTHER), self.plan))
            self.assertEqual(len(err.getvalue().splitlines()), 2)
        self.assertEqual([n["card"] for n in wait.waiting()], [ID, OTHER])
        self.assertTrue(wait.stop(ID, iso(T0 + 2 * H)))
        self.assertEqual(self.hours(T0 + 9 * H), 1)

    def test_a_damaged_record_or_note_never_raises(self):
        wait.start(card(T0 + H), self.plan)
        with open(os.path.join(self.top, "state/waits", OTHER + ".json"), "w") as fh:
            fh.write("{")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual([n["card"] for n in wait.waiting()], [ID])
            self.assertFalse(wait.stop("../x", iso(T0)))
            with open(os.path.join(self.plans, "9-thing/times.jsonl"), "a") as fh:
                fh.write("{\n")
            self.assertFalse(wait.stop(ID, iso(T0 + 2 * H)))


class NoAnswerFromAnAgent(unittest.TestCase):
    PRESS = re.compile(r"X-Pressed-In|/answer\b|undo-ruling|rulings/[^\s\"']*/undo", re.I)

    def test_no_script_can_answer_a_card(self):
        files = subprocess.run(["git", "-C", REPO, "ls-files", "--cached", "--others", "--exclude-standard"],
                               check=True, capture_output=True, text=True).stdout.splitlines()
        shipped = [f for f in files if "/tests/" not in f and re.search(r"\.(py|sh|js|ts|mjs)$|/bin/|/hooks/", f)
                   and os.path.isfile(os.path.join(REPO, f))]
        self.assertGreater(len(shipped), 50)
        hits = []
        for f in shipped:
            with open(os.path.join(REPO, f), encoding="utf-8", errors="replace") as fh:
                hits += [f"{f}:{n}" for n, line in enumerate(fh, 1) if self.PRESS.search(line)]
        self.assertEqual(hits, [])
        for bad in ('post(f"/api/cards/{id}/answer")', '"x-pressed-in: inbox"', "/api/rulings/ru-1/undo"):
            self.assertRegex(bad, self.PRESS)


if __name__ == "__main__":
    unittest.main()
