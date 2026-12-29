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
        for patch in (mock.patch.dict(os.environ, VERIFY_PROJECTS=self.top), mock.patch.object(wait.vl, "PROJECTS", self.top)):
            patch.start()
            self.addCleanup(patch.stop)
        self.clock("start", self.plan, now=T0)

    def hours(self, at, unit="9.1"):
        shown = self.clock("show", "--scope", os.path.dirname(self.plan), "--unit", unit, "--json", now=at)
        return json.loads(shown)[0]["waiting_hours"]

    def events(self, folder="9-thing"):
        return [r["event"] for r in self.records(folder)]

    def said(self, *cards):
        """The lines `record` prints. It returns nothing and never raises, so no card waits for it."""
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertIsNone(wait.record(cards))
        return err.getvalue().splitlines()

    def test_it_starts_when_raised_and_stops_when_answered(self):
        self.said(view(("9.1", T0 + H, None)))                      # still open: the map draws it from the queue
        self.assertEqual(self.events(), ["start"])
        answered = view(("9.1", T0 + H, T0 + 4 * H))
        answered["waits"][0]["to"] = iso(T0 + 4 * H).replace("Z", ".5Z")
        self.assertEqual(self.said(answered), [])
        self.assertEqual(self.hours(T0 + 9 * H), 3)

    def test_a_card_without_waits_is_not_waiting(self):
        self.assertEqual(self.said(view()), [])
        self.assertEqual(self.events(), ["start"])

    def test_two_cards_at_once_count_once(self):
        self.said(view(("9.1", T0 + H, T0 + 3 * H)), view(("9.1", T0 + 2 * H, T0 + 5 * H), id=OTHER))
        self.assertEqual(self.hours(T0 + 9 * H), 4)

    def test_repeats_and_an_old_list_change_nothing(self):
        for to in (T0 + 2 * H, T0 + 2 * H, None):
            self.said(view(("9.1", T0 + H, to)))
        self.assertEqual(self.events(), ["start", "wait", "resume"])
        self.assertEqual(self.hours(T0 + 9 * H), 1)

    def test_saved_twice_still_counts_once(self):
        self.said(view(("9.1", T0 + H, T0 + 2 * H)))
        path = os.path.join(self.plans, "9-thing/times.jsonl")      # as when two machines' records are merged by git
        with open(path) as fh:
            both = fh.readlines()[1:]
        with open(path, "a") as fh:
            fh.writelines(both)
        self.assertEqual(self.hours(T0 + 9 * H), 1)

    def test_a_carried_card_waits_in_each_phase(self):
        following = self.make_plan("9.2", 2)
        self.clock("start", following, now=T0 + 4 * H)
        self.said(view(("9.1", T0 + H, T0 + 2 * H), ("9.2", T0 + 2 * H, T0 + 5 * H)))
        self.assertEqual([self.hours(T0 + 9 * H, u) for u in ("9.1", "9.2")], [1, 1])      # 9.2 from its start on

    def test_a_wait_over_before_the_phase_began_is_none(self):
        self.said(view(("9.1", T0 - 3 * H, T0 - H)))
        self.assertEqual(self.events(), ["start"])

    def test_a_finished_phase_stays_as_it_was(self):
        self.clock("finish", self.plan, now=T0 + 4 * H)
        self.said(view(("9.1", T0 + H, T0 + 2 * H)))
        self.assertEqual(self.events(), ["start", "finish"])

    def test_a_plan_without_phases(self):
        self.clock("start", self.make_plan("8", 2, "8-alone"), now=T0)
        self.said(view(("8", T0 + H, T0 + 2 * H), scope="docs/8"))
        self.assertEqual(self.events("8-alone"), ["start", "wait", "resume"])

    def test_no_plan_and_no_clock_are_nothing_to_do(self):
        self.make_plan("9.2", 2)
        self.assertEqual(self.said(view(("9.1", T0, T0 + H), scope="elsewhere/9"), view(("9.2", T0, T0 + H))), [])
        self.assertEqual(self.events(), ["start"])

    def test_a_checkout_inside_the_plans_repo_is_another_repo(self):
        inner = os.path.join(os.path.dirname(self.plans), "aaa")
        os.makedirs(os.path.join(inner, "plans/9-other"))
        self.git(inner, "init", "-q")
        for name in ("PLANS-INDEX.md", "9-other/9.2-x-PLAN.md"):
            open(os.path.join(inner, "plans", name), "w").close()
        self.assertIsNone(wait.plan_of("docs/9", "9.2"))

    def test_a_damaged_view_does_not_stop_the_others(self):
        self.assertEqual(len(self.said({}, None, view(("9.1", T0 + H, T0 + 2 * H)))), 2)
        self.assertEqual(self.hours(T0 + 9 * H), 1)

    def test_a_failure_is_one_line_and_the_next_call_saves_it(self):
        card = view(("9.1", T0 + H, T0 + 3 * H))
        with mock.patch.object(wait.pc, "save", side_effect=OSError("disk full")):
            self.assertEqual(len(self.said(card)), 1)
        path = os.path.join(self.plans, "9-thing/times.jsonl")
        with open(path) as fh:
            good = fh.read()
        with open(path, "a") as fh:
            fh.write("{\n")
        self.assertEqual(len(self.said(card)), 1)
        with open(path, "w") as fh:
            fh.write(good)
        self.assertEqual(self.said(card), [])
        self.assertEqual(self.hours(T0 + 9 * H), 2)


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
