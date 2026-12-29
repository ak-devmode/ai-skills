"""Decision cards on the agent side (scope 13.2).

Approach: WaitingTime runs the real phase-clock.py in the throwaway projects root of
test_phase_clock.py and reads the hours back with `show`.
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


def view(*waits, id=ID, scope="docs/9"):
    """A card as the queue shows it; a wait is (phase, from, to or None)."""
    return {"id": id, "scope": scope, "waits": [{"phase": p, "from": iso(a), "to": b and iso(b)} for p, a, b in waits]}


class WaitingTime(ClockBase):
    def setUp(self):
        super().setUp()
        for patch in (mock.patch.dict(os.environ, VERIFY_PROJECTS=self.top, VERIFY_LOCK_DIR=self.top + "/locks"),
                      mock.patch.object(wait.vl, "PROJECTS", self.top)):
            patch.start()
            self.addCleanup(patch.stop)
        self.clock("start", self.plan, now=T0)

    def hours(self, at, unit="9.1"):
        shown = self.clock("show", "--scope", os.path.dirname(self.plan), "--unit", unit, "--json", now=at)
        return json.loads(shown)[0]["waiting_hours"]

    def said(self, step, ok):
        """The lines `step` prints; it must return `ok`."""
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertIs(step(), ok)
        return err.getvalue().splitlines()

    def test_starts_when_raised_and_stops_when_answered(self):
        card = {"id": ID, "scope": "docs/9", "phase": "9.1", "blocks_phase": True, "created_at": iso(T0 + H)}
        self.assertTrue(wait.start(card))
        self.assertEqual(self.hours(T0 + 3 * H), 2)                 # while it is still open
        answered = view(("9.1", T0 + H, T0 + 4 * H))
        answered["waits"][0]["to"] = iso(T0 + 4 * H).replace("Z", ".5Z")
        self.assertTrue(wait.record(answered))
        self.assertEqual(self.hours(T0 + 9 * H), 3)

    def test_a_card_that_does_not_hold_up_its_phase_is_not_waiting(self):
        card = {"id": ID, "scope": "docs/9", "phase": "9.1", "created_at": iso(T0 + H)}
        self.assertTrue(wait.start(dict(card, blocks_phase=False)))
        self.assertTrue(wait.start(dict(card, blocks_phase=True, ruling="ru-0123456789ab")))
        self.assertEqual(self.hours(T0 + 5 * H), 0)

    def test_a_refused_raise_stops_it(self):
        card = {"id": ID, "scope": "docs/9", "phase": "9.1", "blocks_phase": True, "created_at": iso(T0 + H)}
        wait.start(card)
        self.assertTrue(wait.stop(card, iso(T0 + 2 * H)))
        self.assertEqual(self.hours(T0 + 9 * H), 1)

    def test_two_cards_at_once_count_once(self):
        wait.record(view(("9.1", T0 + H, None)))
        wait.record(view(("9.1", T0 + 2 * H, None), id=OTHER))
        wait.record(view(("9.1", T0 + H, T0 + 3 * H)))
        self.assertEqual(self.hours(T0 + 4 * H), 3)
        wait.record(view(("9.1", T0 + 2 * H, T0 + 5 * H), id=OTHER))
        self.assertEqual(self.hours(T0 + 9 * H), 4)

    def test_repeats_change_nothing(self):
        for seen in ((None,) * 2 + (T0 + 2 * H,) * 2):
            wait.record(view(("9.1", T0 + H, seen)))
        self.assertEqual(self.hours(T0 + 9 * H), 1)
        self.assertEqual([r["event"] for r in self.records()], ["start", "wait", "resume"])

    def test_a_wait_first_seen_when_it_was_over_counts(self):
        self.assertTrue(wait.record(view(("9.1", T0 + H, T0 + 3 * H))))
        self.assertEqual(self.hours(T0 + 9 * H), 2)

    def test_a_carried_card_waits_in_the_next_phase_once_that_runs(self):
        wait.record(view(("9.1", T0 + H, None)))
        self.clock("finish", self.plan, now=T0 + 2 * H)
        following = self.make_plan("9.2", 2)
        carried = view(("9.1", T0 + H, T0 + 2 * H), ("9.2", T0 + 2 * H, None))
        self.assertTrue(wait.record(carried))                       # 9.2 has not started
        self.clock("start", following, now=T0 + 4 * H)
        self.commits("9.2", T0 + 4 * H + 60)                        # its lead-in reaches back before the start
        self.assertTrue(wait.record(carried))
        carried["waits"][1]["to"] = iso(T0 + 5 * H)
        self.assertTrue(wait.record(carried))
        self.assertEqual([self.hours(T0 + 9 * H, u) for u in ("9.1", "9.2")], [1, 1])

    def test_a_wait_over_before_the_phase_began_is_none(self):
        self.assertTrue(wait.record(view(("9.1", T0 - 3 * H, T0 - H))))
        self.assertEqual([r["event"] for r in self.records()], ["start"])

    def test_a_phase_started_again_goes_on_waiting(self):
        still = view(("9.1", T0 + H, None))
        wait.record(still)
        self.clock("finish", self.plan, now=T0 + 2 * H)
        self.assertEqual(self.said(lambda: wait.record(still), True), [])
        self.clock("start", self.plan, now=T0 + 5 * H)
        wait.record(still)
        self.assertEqual(self.hours(T0 + 6 * H), 2)

    def test_a_phase_that_finished_first_stays_as_it_was_and_says_so(self):
        self.clock("finish", self.plan, now=T0 + 4 * H)
        [line] = self.said(lambda: wait.record(view(("9.1", T0 + H, T0 + 2 * H))), True)
        self.assertIn("not counted", line)
        self.assertEqual(self.records()[-1]["event"], "finish")

    def test_a_plan_without_phases(self):
        self.clock("start", self.make_plan("8", 2, "8-alone"), now=T0)
        self.assertTrue(wait.record(view(("8", T0 + H, T0 + 2 * H), scope="docs/8")))
        self.assertEqual([r["event"] for r in self.records("8-alone")], ["start", "wait", "resume"])

    def test_no_plan_on_this_machine_is_nothing_to_do(self):
        self.assertEqual(self.said(lambda: wait.record(view(("9.1", T0, None), scope="elsewhere/9")), True), [])

    def test_a_clock_that_did_not_save_is_one_line_and_asked_again(self):
        again = lambda: wait.record(view(("9.1", T0 + H, None)))  # noqa: E731
        silent = subprocess.CompletedProcess([], 0, "9.1: the clock is not running, nothing to do\n", "")
        for broken in ({"return_value": silent}, {"side_effect": OSError("disk full")},
                       {"side_effect": subprocess.TimeoutExpired("clock", 60)}):
            with self.subTest(broken), mock.patch.object(wait.subprocess, "run", **broken), \
                    mock.patch.object(wait, "plan_of", return_value=self.plan):
                self.assertEqual(len(self.said(again, False)), 1)
        self.assertTrue(again())
        self.assertEqual(self.hours(T0 + 3 * H), 2)

    def test_a_damaged_or_unreadable_record_is_asked_again(self):
        path = os.path.join(self.plans, "9-thing/times.jsonl")
        with open(path, "a") as fh:
            fh.write("{\n")
        self.assertEqual(len(self.said(lambda: wait.record(view(("9.1", T0, None))), False)), 1)
        os.chmod(path, 0)
        self.addCleanup(os.chmod, path, 0o600)
        self.assertEqual(len(self.said(lambda: wait.record(view(("9.1", T0, None))), False)), 1)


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
