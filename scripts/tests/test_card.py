"""Decision cards on the agent side (scope 13.2).

Approach: WaitingTime runs the real phase-clock.py in the throwaway projects root of
test_phase_clock.py and reads the hours back with `show`.
The card.py classes run it in one process with the fake Herdr of test_herdr_ui.py and fake_store.py, which follows the queue's
contract, or the queue itself (real_store.py): Life is every way a card ends, as Claude, and CodexAgent the same as Codex.
NoAnswerFromAnAgent searches every shipped script for the route and header only Alex's press uses.
"""
import contextlib
import datetime
import io
import json
import os
import re
import socket
import struct
import subprocess
import sys
import threading
import time
import unittest
import zlib
from unittest import mock

from _helpers import REPO, load
from real_store import store
from test_herdr_ui import Base as HerdrBase
from test_phase_clock import Base as ClockBase, H, T0

wait = load("card_wait.py")
ship_lib = load("ship_lib.py")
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


CARD = load("card.py")
SHA = "a" * 40
DRIVER, LANE = "w1:p1", "w1:p2"
AT = {t: f"ak-mba2025/{t}" for t in (DRIVER, LANE)}


class CardBase(HerdrBase):
    """A throwaway home with one repo, two agents at their input lines (fake Herdr), a fake GitHub and the fake store.
    `card(...)` is one command line of card.py, in this process."""
    AGENT, SESSION = "claude", "CLAUDE_CODE_SESSION_ID"
    SCOPE = "app/9"

    def setUp(self):
        super().setUp()
        self.env = self.world("tui")
        for t in (DRIVER, LANE):
            self.put(t, agent=self.AGENT, prog=self.AGENT, status="idle", screen="\u276f ", got=[])
        self.store = store()
        self.addCleanup(self.store.stop)
        self.env.update(DECISION_QUEUE_URL=self.store.url, VERIFY_LOCK_DIR=self.tmp + "/locks")
        self.repo = self.tmp + "/Projects/acme/app"
        os.makedirs(self.repo)
        for args in (["init", "-q", "-b", "main"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "x"]):
            subprocess.run(["git", "-C", self.repo, *args], check=True)
        self.github("OPEN")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.repo)
        projects = mock.patch.object(wait.vl, "PROJECTS", self.tmp + "/Projects")
        projects.start()
        self.addCleanup(projects.stop)

    def github(self, state):
        with open(self.tmp + "/gh", "w") as f:
            f.write("#!/bin/sh\n" + (f"""echo '{json.dumps({"state": state, "mergeCommit": {"oid": SHA} if state == "MERGED" else None})}'\n""" if state else "exit 1\n"))
        os.chmod(self.tmp + "/gh", 0o755)

    def as_(self, terminal, session=None):
        return mock.patch.dict(os.environ, {**self.env, "HERDR_PANE_ID": terminal, self.SESSION: session or "s-" + terminal}, clear=True)

    def card(self, *args, rc=0, at=DRIVER, session=None):
        out, err = io.StringIO(), io.StringIO()
        with self.as_(at, session), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                got = CARD.main(list(args))
            except SystemExit as exc:
                got = exc.code
        self.assertEqual(got, rc, out.getvalue() + err.getvalue())
        return out.getvalue() + err.getvalue()

    def file(self, **more):
        card = {"scope": self.SCOPE, "phase": "9.1", "environment": "none", "kind": "decision", "door": "two-way", "blocks_phase": False,
                "question": "Should the list show closed cards?", "consequence": "You see more rows, and older ones.",
                "options": [{"id": "1", "label": "Show them", "consequence": "The list gets longer."},
                            {"id": "2", "label": "Hide them", "consequence": "The list stays short."}],
                "detail": {"story": "The list grows."}, **more}
        with open(self.tmp + "/card.json", "w") as f:
            json.dump({k: v for k, v in card.items() if v is not None}, f)
        return f.name

    def raised(self, *args, at=DRIVER, **more):
        return re.search(r"cd-[0-9a-f]+", self.card("raise", self.file(**more), *args, at=at)).group()

    RELEASE = {"scopes": ["9-thing"], "repos": [{"repo": "app", "prs": [7]}], "migrations": [], "after": []}

    def promotion(self, at=DRIVER, waits=True):
        """A production card as ship.py raises it, with a run waiting on it."""
        made = ship_lib.intent_hash({**self.RELEASE, "prs": {"app": [7]}})
        cid = self.raised(at=at, kind="promotion", promotion=made, release=self.RELEASE, environment="production", door="one-way", options=None, phase=None,
                          question="Promote this release to production?", consequence="One pull request goes out.")
        if waits:
            with self.as_(at):
                self.assertEqual(CARD.call("POST", f"/api/cards/{cid}/wait", {"by": AT[at], "promotion": made, "waits": True})[0], 200)
        return cid

    def owned(self, at=DRIVER, session=None):
        self.card("take-over", self.SCOPE, at=at, session=session)

    def stands(self, cid):
        return self.store.state(cid)

    def posts(self, end=""):
        return [b for m, p, b in self.store.calls if m == "POST" and p.endswith(end)]

    def box(self, name="outbox"):
        with self.as_(DRIVER):
            return [i for _, i in CARD.files(name)]

    MERGE = {"kind": "merge", "pr": "acme/app#7"}
    ALARM = {"kind": "alarm", "options": None, "question": "The nightly copy fails"}


class Life(CardBase):
    """Every way a card ends, as Claude."""

    def test_raised_answered_read_and_decided(self):
        self.owned()
        cid = self.raised()
        self.store.alex(cid, words="Show them, but only\n  this month's.")
        out = self.card("read", cid)
        self.assertIn("Show them, but only\n  this month's.\n", out)
        self.assertNotIn("ALREADY READ", out)
        self.card("decide", cid, "The list shows this month's closed cards")
        self.assertEqual((self.stands(cid), self.store.cards[cid]["decision"]), ("decided", "The list shows this month's closed cards"))
        self.assertIn("settled", self.card("read", cid))

    def test_said_in_the_terminal(self):
        self.owned()
        cid = self.raised(at=LANE)
        self.card("decide", cid, "Hidden", "--words", "hide them", at=LANE)         # the lane that asked may, too
        self.assertEqual((self.stands(cid), self.store.cards[cid]["answer"]["words"]), ("decided", "hide them"))

    def test_his_words_from_stdin_stay_as_they_are(self):  # r2-09
        self.owned()
        words = "  - hide them\n      - all\n"
        for door, args in (("two-way", ("decide", "Hidden", "--words", "-")), ("one-way", ("said", "-"))):
            with mock.patch.object(sys, "stdin", io.StringIO(words)):
                self.card(args[0], self.raised(door=door), *args[1:])
            self.assertEqual(self.posts("/" + args[0])[-1]["words"], words)
        with mock.patch.object(sys, "stdin", io.StringIO(" Hidden\n")):
            cid = self.raised()
            self.store.alex(cid, option="2")
            self.card("decide", cid, "-")
        self.assertEqual(self.store.cards[cid]["decision"], "Hidden")

    def test_no_longer_needed_and_an_alarm_that_is_over(self):
        self.owned()
        cid, alarm = self.raised(), self.raised(at=LANE, **self.ALARM)
        self.card("expire", cid, "The list is gone")
        self.card("expire", alarm, "fixed 14:20", at=LANE)
        self.assertEqual([self.stands(c) for c in (cid, alarm)], ["expired", "expired"])

    def test_an_answered_card_does_not_expire(self):
        self.owned()
        cid = self.raised()
        self.store.alex(cid, option="1")
        self.assertIn("answered", self.card("expire", cid, "not needed", rc=1))
        self.assertEqual(self.stands(cid), "answered")

    def test_a_phase_ends(self):
        self.owned()
        two, one, alarm, done = self.raised(), self.raised(door="one-way"), self.raised(**self.ALARM), self.raised()
        self.store.alex(done, option="1")
        out = self.card("phase-end", self.SCOPE, "9.1", "9.2")
        self.assertEqual([self.stands(c) for c in (two, one, alarm, done)], ["expired", "carried", "open", "answered"])
        self.assertRegex(out, f"still waiting for Alex: {one}\n.*read and decide them: {done}")
        late = self.card("raise", self.file())
        self.assertIn("raise it again in the present phase", late)
        self.assertIn("carried", self.card("raise", self.file(door="one-way")))

    def test_the_agent_cannot_close_a_one_way_door(self):
        self.owned()
        cid = self.raised(door="one-way")
        self.assertIn("only Alex closes it", self.card("decide", cid, "Done", "--words", "yes", rc=1))
        self.assertEqual(self.stands(cid), "open")

    def test_merged(self):
        self.owned()
        cid = self.raised(**self.MERGE)
        self.github("MERGED")
        self.card("decide", cid, "--merged", at=LANE)
        self.assertEqual(self.stands(cid), "decided")


class CodexAgent(Life):
    """The same, as Codex: its conversation has another name in the environment."""
    AGENT, SESSION = "codex", "CODEX_THREAD_ID"


class OneWayDoor(CardBase):
    def test_nothing_an_agent_can_run_closes_it(self):
        self.owned()
        self.github("MERGED")
        for more in ({}, self.MERGE, {"environment": "production"}):
            cid = self.raised(door="one-way", **more)
            tries = [("decide", cid, "Done"), ("decide", cid, "Done", "--words", "yes"), ("expire", cid, "not needed"), ("read", cid)]
            for args in tries + ([("decide", cid, "--merged")] if "pr" in more else []):
                with self.subTest(args=args, more=more):
                    self.card(*args, rc=1)
                    self.assertEqual(self.stands(cid), "open")
            if "environment" in more:                              # his confirmed terminal words
                self.card("said", cid, "go ahead")
                self.store.alex(cid, said=True)
            else:
                self.store.alex(cid, option="1")
            self.card("read", cid)
            self.card("decide", cid, "Done")
            self.assertEqual(self.stands(cid), "decided")
        self.assertEqual(self.box() + self.box("refused"), [])

    def test_terminal_words_wait_for_his_press(self):
        self.owned()
        cid = self.raised(door="one-way")
        self.assertIn("not decided", self.card("said", cid, "go ahead"))
        self.assertEqual((self.stands(cid), self.store.cards[cid]["said"]["words"]), ("open", "go ahead"))

    def test_production_is_one_way_before_anything_leaves(self):
        self.card("raise", self.file(environment="production"), rc=1)
        self.assertEqual(self.posts(), [])

    def test_no_ruling_settles_it(self):
        self.assertIn("two-way", self.card("raise", self.file(door="one-way"), "--ruling", "ru-" + "0" * 16, rc=1))
        self.assertEqual(self.posts(), [])


class MergeCloses(CardBase):
    def test_only_when_github_says_so(self):
        self.owned()
        cid, other = self.raised(**self.MERGE), self.raised()
        for state in ("OPEN", "CLOSED", ""):
            self.github(state)
            self.card("decide", cid, "--merged", rc=1)
            self.assertEqual(self.stands(cid), "open")
        self.github("MERGED")
        self.card("decide", cid, "--merged")
        self.assertEqual([self.stands(c) for c in (cid, other)], ["decided", "open"])
        self.assertEqual(self.posts("/decide")[-1]["proof"], {"merged": "acme/app#7", "sha": SHA})
        self.assertIn("no pull request", self.card("decide", other, "--merged", rc=1))


class Raise(CardBase):
    def test_the_machine_fills_in_what_it_knows(self):
        cid = self.raised()
        k = self.store.cards[cid]["content"]
        self.assertEqual((k["business"], k["asked_by"], k["code"]["repo"], k["code"]["branch"]), ("acme", AT[DRIVER], "app", "main"))
        tree = self.tmp + "/elsewhere"
        subprocess.run(["git", "-C", self.repo, "worktree", "add", "-q", tree, "-b", "x"], check=True)
        os.chdir(tree)                                  # a worktree is its main checkout's
        cid = self.raised()
        k = self.store.cards[cid]["content"]
        self.assertEqual((k["business"], k["code"]["repo"], k["code"]["branch"]), ("acme", "app", "x"))

    def test_another_business_is_refused_before_anything_is_asked(self):  # r1-10
        n = len(self.store.calls)
        self.assertIn("belongs to acme, not other", self.card("raise", self.file(business="other"), rc=1))
        self.assertEqual((len(self.store.calls), self.box()), (n, []))
        self.raised(business="acme")

    def test_an_image_from_a_file(self):
        chunk = lambda kind, data: struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0))
               + chunk(b"IDAT", zlib.compress(b"\0\xff")) + chunk(b"IEND", b""))          # one white pixel
        name = self.tmp + "/a.png"
        self.env["DQ_UI_DEMO_TENANT"] = "demo"
        card = {"detail": {"story": "s", "images": [{"caption": "Now", "png": name, "tenant": "demo"}]}}
        for cut in (png[:-1], png[:20], b""):                                      # r1-15: a file that is still being written
            with open(name, "wb") as f:
                f.write(cut)
            self.card("raise", self.file(**card), rc=1)
        self.assertEqual((self.posts(), self.box()), ([], []))
        with open(name, "wb") as f:
            f.write(png)
        cid = self.raised(**card)
        self.assertTrue(self.store.cards[cid]["content"]["detail"]["images"][0]["png"].startswith("data:image/png;base64,iVBOR"))
        n = len(self.posts())
        for tenant, demo in (("real", "demo"), (None, "demo"), ("demo", ""), ("", ""), (None, None)):     # 13.2-switch-r1-13
            with self.subTest(tenant=tenant, demo=demo):
                self.env.pop("DQ_UI_DEMO_TENANT", None)
                if demo is not None:
                    self.env["DQ_UI_DEMO_TENANT"] = demo
                image = {"caption": "Now", "png": name, **({} if tenant is None else {"tenant": tenant})}
                self.assertIn("demo tenant", self.card("raise", self.file(detail={"story": "s", "images": [image]}), rc=1))
        self.assertEqual((len(self.posts()), self.box()), (n, []))

    def test_what_alex_cannot_read_cold_never_leaves(self):
        for more in ({"question": "Is QZX done?"}, {"consequence": "tbd"}, {"options": None}, {"scope": "9"}, {"ruling": "ru-" + "0" * 16}):
            with self.subTest(more=more):
                self.card("raise", self.file(**more), rc=1)
        self.assertEqual((self.posts(), self.box()), ([], []))

    def test_it_says_that_nobody_drives_the_scope(self):
        self.assertIn("Nobody drives", self.card("raise", self.file()))
        self.owned()
        self.assertNotIn("Nobody drives", self.card("raise", self.file()))

    def test_outside_a_scope_the_asker_owns_it(self):
        cid = self.raised(at=LANE, scope="app/0", phase=None)
        self.store.alex(cid, option="2")
        self.card("read", cid, rc=1)
        self.assertIn("Hide them", self.card("read", cid, at=LANE))
        self.card("decide", cid, "Hidden", at=LANE)
        self.assertEqual(self.stands(cid), "decided")
        self.assertIn("not taken over", self.card("take-over", "app/0", rc=1))

    def test_no_terminal_no_card(self):
        with mock.patch.dict(self.env, HC_TERMINAL_ID="t1"):
            self.card("raise", self.file(), rc=1)          # both versions' names at once
        self.env.pop("HERDR_PANE_ID")
        with mock.patch.dict(os.environ, self.env, clear=True), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(CARD.main(["raise", self.file()]), 1)


class Rulings(CardBase):
    P = {"pattern": "Show closed cards in a list?"}

    def ruling(self, words="Always hide them", **more):
        return self.store.alex(self.raised("--ask", **self.P, **more), words=words, keep=True)

    def test_shown_first_then_used(self):
        rid = self.ruling()
        n = len(self.store.cards)
        out = self.card("raise", self.file(**self.P), rc=3)
        self.assertIn(rid, out)
        self.assertIn("Always hide them", out)
        self.assertEqual(len(self.store.cards), n)
        out = self.card("raise", self.file(**self.P), "--ruling", rid)
        self.assertRegex(out, r"SETTLED cd-\w+ .*\nAlways hide them")
        self.assertEqual(self.stands(self.raised("--ask")), "open")

    def test_two_that_disagree_are_asked(self):
        rid = self.ruling()
        self.ruling("Show them")
        self.assertEqual(self.stands(self.raised("--ruling", rid, **self.P)), "open")
        self.assertNotIn("ruling", self.posts("/cards")[-1])

    def test_any_other_word_disagrees(self):  # r1-09
        rid = self.ruling("+1")
        self.ruling("-1")
        self.assertEqual(self.stands(self.raised("--ruling", rid, **self.P)), "open")

    def test_only_for_the_same_use(self):
        self.ruling()
        self.assertEqual(self.stands(self.raised(environment="staging")), "open")       # none there: not even shown

    def test_undone_in_between_it_asks_with_a_new_id(self):
        rid = self.ruling()
        real = CARD.settle

        def undone(*args):
            got = real(*args)
            self.store.undo(rid)
            return got
        with mock.patch.object(CARD, "settle", undone):
            out = self.card("raise", self.file(**self.P), "--ruling", rid)
        first, second = self.posts("/cards")[-2:]
        self.assertNotEqual(first["id"], second["id"])
        self.assertNotIn("ruling", second)
        self.assertIn(f"RAISED {second['id']}: open", out)
        self.assertEqual(self.box() + self.box("refused"), [])

    def test_undone_and_the_reply_to_the_new_one_is_lost(self):  # r1-07
        rid = self.ruling()
        real, posts = CARD.call, []

        def undone(method, path, body=None, timeout=15, url=None):
            if method == "POST":
                posts.append(body)
                if len(posts) == 1:
                    self.store.undo(rid)
                else:
                    self.store.lose = 1
            return real(method, path, body, timeout)
        with mock.patch.object(CARD, "call", undone):
            out = self.card("raise", self.file(**self.P), "--ruling", rid)
        new = posts[1]["id"]
        self.assertRegex(out, f"(?s)QUEUED.*card {new}.*no longer counts")
        self.assertNotIn(posts[0]["id"], out)
        self.card("send")
        self.assertEqual((self.stands(new), self.box() + self.box("refused")), ("open", []))

    def test_undone_and_the_reply_to_the_new_one_names_no_card(self):  # r2-01
        real = self.store.handle
        for id in ({}, {"id": OTHER}):
            with self.subTest(id=id):
                rid = self.ruling()
                bare = {"state": "open", "phase": "9.1", "owner": None, "turn": None, **id}

                def handle(path, body):
                    if path == "/api/cards" and body and "ruling" in body:
                        self.store.undo(rid)                     # taken back in between
                    elif path == "/api/cards" and body:
                        return 201, bare                         # and what comes back is not the queue's receipt for this card
                    return real(path, body)
                self.store.handle = handle
                out = self.card("raise", self.file(**self.P), "--ruling", rid)
                self.store.handle = real
                new = self.posts("/cards")[-1]["id"]
                self.assertRegex(out, f"(?s)QUEUED.*card {new}")
                self.assertEqual([i["card"] for i in self.box()], [new])
                self.card("send")
                self.assertEqual((self.stands(new), self.box()), ("open", []))

    def test_ask_does_not_look_for_rulings(self):  # r2-11
        self.ruling()
        self.store.calls.clear()
        self.assertIn("RAISED", self.card("raise", self.file(**self.P), "--ask"))
        self.assertEqual([p for m, p, _ in self.store.calls if "rulings" in p], [])

    def test_undone_while_the_raise_waited(self):  # r1-07
        """Its id is known already, so what became of it is said, and a run that is stopped half way asks Alex once,
        whichever of the two files comes first after that."""
        for digit in "0f":
            for stops in ("before it is noted", "after"):
                with self.subTest(digit=digit, stops=stops):
                    self.undone_while_it_waited("cd-" + digit * 15 + str(len(stops) % 10), stops)

    def undone_while_it_waited(self, cid, stops):
        for old in {i["card"] for i in self.box("refused")}:
            self.card("clear", old)
        self.owned()
        rid = self.ruling()
        n = len(self.store.cards)
        got = {"rulings": [dict(self.store.rulings[rid])]}
        real = CARD.get
        self.store.down = True
        with mock.patch.object(CARD, "get", lambda path, *a, **k: got if path == "/api/rulings" else real(path, *a, **k)), \
                mock.patch.object(CARD, "new_id", lambda kind: cid):
            old = re.search(r"cd-\w+", self.card("raise", self.file(**self.P), "--ruling", rid)).group()
        self.card("decide", old, "Hidden", "--words", "hide them")
        self.store.down = False
        self.store.undo(rid)
        write = CARD.write

        def stop(path, doc):
            if "/refused/" in path:
                raise KeyboardInterrupt
            write(path, doc)
        with mock.patch.object(CARD.os, "unlink", side_effect=KeyboardInterrupt) if stops == "after" else mock.patch.object(CARD, "write", stop), \
                self.assertRaises(KeyboardInterrupt):
            self.card("send")
        out = self.card("send")
        new = list(self.store.cards)[-1]
        self.assertEqual((len(self.store.cards), self.stands(new), self.box()), (n + 1, "open", []))
        self.assertIn("REFUSED", out)
        self.assertEqual([i["card"] for i in self.box("refused")], [old, old])
        self.assertIn(f"asked as {new}", out)
        self.assertIn(f"asked as {new}", self.box("refused")[0]["why"])


class TakeOver(CardBase):
    def test_the_old_driver_stops(self):
        self.owned()
        cid = self.raised()
        self.store.alex(cid, option="1")
        self.card("read", cid)
        self.owned(at=LANE)
        for args in (("read", cid), ("decide", cid, "Shown"), ("phase-end", self.SCOPE, "9.1", "none")):
            out = self.card(*args, rc=1)
            self.assertIn(f"no longer own this scope: {AT[LANE]} has it", out)
            self.assertNotIn("Show them", out)
        out = self.card("read", cid, at=LANE)
        self.assertIn(f"ALREADY READ by {AT[DRIVER]}", out)
        self.assertIn("DO NOT ACT YET", out)

    def test_an_earlier_conversation_in_this_terminal_is_another_driver(self):
        self.owned()
        cid = self.raised()
        self.store.alex(cid, option="1")
        self.card("read", cid)
        self.assertIn("take-over app/9", self.card("read", cid, rc=1, session="after-clear"))
        self.owned(session="after-clear")
        self.assertIn(f"ALREADY READ by {AT[DRIVER]}", self.card("read", cid, session="after-clear"))

    def test_twice_is_once(self):
        self.owned()
        self.assertIn("already drive", self.card("take-over", self.SCOPE))
        self.assertEqual(len(self.posts("/owner")), 1)

    def test_a_lost_reply(self):
        self.store.lose = 1
        self.owned()
        self.assertEqual(len({b["id"] for b in self.posts("/owner")}), 1)
        self.card("phase-end", self.SCOPE, "9.1", "none")

    def test_an_unclear_reply_is_the_same_claim_again(self):  # r1-08
        real, unclear = self.store.handle, [(False, 503), (False, 408)]                # (whether it arrives, what comes back)

        def handle(path, body):
            if body is None or not unclear:
                return real(path, body)
            arrives, status = unclear.pop(0)
            if arrives:
                real(path, body)
            return status, {}
        self.store.handle = handle
        self.owned()                                              # twice unclear, and then it is known
        self.assertEqual(len({b["id"] for b in self.posts("/owner")}), 1)
        unclear[:] = [(True, 500), (False, 503), (False, 503)]     # it did arrive, but this terminal never hears of it
        self.assertIn("not known whether", self.card("take-over", self.SCOPE, rc=1, at=LANE))
        self.assertIn("card.py take-over", self.card("phase-end", self.SCOPE, "9.1", "none", rc=1, at=LANE))
        self.owned(session="later")                               # the driver takes it back meanwhile
        self.assertIn("do not force it", self.card("take-over", self.SCOPE, rc=1, at=LANE))
        self.assertEqual(self.store.scope(self.SCOPE)["owner"], AT[DRIVER])
        self.owned(at=LANE)                                       # asked for again, knowing that: a new claim

    def test_stopped_half_way(self):  # r2-04
        """Wherever a run is stopped, the next one sends the same claim, and so hears who came between."""
        real = CARD.write

        def stop(path, doc):
            if "/turns/" in path:
                raise KeyboardInterrupt
            real(path, doc)
        with mock.patch.object(CARD, "write", stop):
            self.assertRaises(KeyboardInterrupt, self.owned)
        self.owned(at=LANE)
        self.assertIn(f"{AT[LANE]} has app/9 now", self.card("take-over", self.SCOPE, rc=1))
        self.assertEqual(self.store.scope(self.SCOPE)["owner"], AT[LANE])
        with mock.patch.object(CARD, "drop", side_effect=KeyboardInterrupt):
            self.assertRaises(KeyboardInterrupt, self.owned)
        self.assertIn("already drive", self.card("take-over", self.SCOPE))
        self.assertEqual(self.box("claims"), [])

    def test_another_runs_claim_outlives_already_drive(self):  # r3-02
        self.owned()
        with self.as_(DRIVER):
            path = CARD.turn_file(self.SCOPE, "claims")
            CARD.write(path, {"id": "ev-" + "1" * 16, "by": AT[DRIVER], "from": None})
        self.assertIn("already drive", self.card("take-over", self.SCOPE))
        self.assertTrue(os.path.exists(path))

    def test_a_claim_that_cannot_be_read_is_not_made_anew(self):  # r2-05
        with self.as_(DRIVER):
            path = CARD.turn_file(self.SCOPE, "claims")
        with open(path, "w") as f:
            f.write("{}")
        self.assertIn("cannot be read", self.card("take-over", self.SCOPE, rc=1))
        self.assertEqual((self.posts("/owner"), os.path.exists(path)), ([], True))

    def test_somebody_else_was_faster(self):
        """Also when the lost first try had worked: only a turn that is its own makes it the owner."""
        real = CARD.call
        for lost in (False, True):
            def other(method, path, body=None, timeout=15, url=None):
                if method != "POST":
                    return real(method, path, body, timeout)
                if lost:
                    real(method, path, body)
                turn = self.store.scope(self.SCOPE)["turn"]
                real(method, path, {"id": CARD.new_id("ev-"), "by": AT[LANE], "from": turn})
                return real(method, path, body)
            with mock.patch.object(CARD, "call", other):
                self.assertIn("do not force it", self.card("take-over", self.SCOPE, rc=1))
            self.assertIn("card.py take-over", self.card("phase-end", self.SCOPE, "9.1", "none", rc=1))

    def test_a_lane_never_does(self):
        with self.as_(DRIVER):
            CARD.load("dispatch-log").op_lane(LANE, "t", "9-x", "dispatched")
        self.assertIn("is a lane", self.card("take-over", self.SCOPE, rc=1, at=LANE))
        self.assertEqual(self.posts(), [])

    def test_sent_at_once_or_not_at_all(self):
        self.store.down = True
        self.card("take-over", self.SCOPE, rc=1)
        self.assertEqual(self.box(), [])


class Outbox(CardBase):
    def test_everything_waits_and_goes_in_order(self):
        self.owned()
        self.store.down = True
        out = self.card("raise", self.file())
        self.assertIn("QUEUED, not sent yet", out)
        cid = re.search(r"cd-\w+", out).group()
        self.assertIn("QUEUED", self.card("decide", cid, "Hidden", "--words", "hide them"))
        for _ in range(2):                                             # 13.2-switch-r1-09: not ended, so no Done; asked for once
            self.assertIn("has not ended yet", self.card("phase-end", self.SCOPE, "9.1", "none", rc=1))
        self.assertEqual(sum(i["path"].endswith("/phase-end") for i in self.box()), 1)
        self.assertIn("still wait", self.card("send", rc=1))
        self.store.down = False
        self.card("send")
        self.assertEqual((self.stands(cid), self.box()), ("decided", []))
        self.assertEqual(self.store.scope(self.SCOPE)["ended"], ["9.1"])
        self.assertIn("has ended already", self.card("phase-end", self.SCOPE, "9.1", "none"))         # r1-10
        self.assertEqual(len(self.posts("/phase-end")), 1)
        self.assertEqual(os.stat(self.tmp + "/.local/state/decision-queue/outbox").st_mode & 0o777, 0o700)

    def test_one_lock_whatever_the_environment_says(self):  # r1-13
        out = []
        with self.as_(DRIVER):
            with CARD.locked():
                os.environ["VERIFY_LOCK_DIR"] = self.tmp + "/other-locks"
                t = threading.Thread(target=lambda: out.append(CARD.deliver()))
                t.start()
                t.join(0.5)
                self.assertEqual(out, [])
            t.join(10)
        self.assertEqual(out, [{}])

    def test_who_asked_can_write_while_the_queue_is_down(self):  # r1-14
        early = self.raised(at=LANE)                                # nobody drives it yet: no turn was seen
        self.owned()
        cid, door = self.raised(at=LANE), self.raised(at=LANE, door="one-way")
        self.store.down = True
        self.assertIn("nor saw who does", self.card("decide", early, "Hidden", "--words", "hide", "--scope", self.SCOPE, rc=1, at=LANE))
        self.assertIn("QUEUED", self.card("said", door, "go ahead", at=LANE))
        self.assertIn("QUEUED", self.card("decide", cid, "Hidden", "--words", "hide them", at=LANE))
        self.store.down = False
        self.card("send", at=LANE)
        self.assertEqual((self.stands(cid), self.store.cards[door]["said"]["words"]), ("decided", "go ahead"))
        self.owned(at=DRIVER, session="later")
        self.store.down = True
        self.card("said", door, "stop", at=LANE)
        self.store.down = False
        self.card("send", at=LANE)
        self.assertEqual((self.store.cards[door]["said"]["words"], len(self.box("refused"))), ("go ahead", 1))   # an old turn stays an old turn

    def test_a_lost_reply_is_the_same_write_again(self):
        self.store.lose = 1
        cid = self.raised()
        self.assertEqual(len(self.box()), 1)
        self.card("send")
        a, b = self.posts("/cards")
        self.assertEqual((a, list(self.store.cards), self.box()), (b, [cid], []))

    def test_only_its_own_scope_is_held_up(self):
        self.store.down = True
        self.raised()
        self.raised(scope="app/8", phase="8.1")
        self.store.down, self.store.lose = False, 1
        self.card("send", rc=1)
        self.assertEqual([i["scope"] for i in self.box()], [self.SCOPE])

    def test_the_error_table(self):
        E = {"refused": [(400, "invalid"), (413, "too_large"), (415, "not_json"), (403, "not_a_press"), (404, "no_ruling"), (404, "not_found"), (409, "id_reused"),
                         (409, "not_owner"), (409, "wrong_state"), (409, "needs_alex")],
             "card": [(404, "no_card")],
             "scope": [(0, None), (408, None), (500, None), (503, "unavailable"), (404, None), (403, None), (302, None), (429, "slow"),
                       (403, "forbidden"), (400, "bad request"), (409, "conflict"), (200, None), (201, None)]}
        for want, rows in E.items():
            for status, error in rows:
                with self.subTest(status=status, error=error):
                    self.assertEqual(CARD.verdict("/api/cards", status, {"error": error}), want)

    def test_only_the_queues_own_reply_is_a_receipt(self):  # r1-01
        self.owned()
        cid = self.raised()
        self.store.alex(cid, option="1")
        real = self.store.handle
        self.store.handle = lambda path, body: real(path, body) if body is None else (200, {})
        self.assertIn("QUEUED", self.card("raise", self.file()))
        self.card("send", rc=1)
        self.assertEqual(len(self.box()), 1)
        self.assertIn("not known whether", self.card("take-over", self.SCOPE, rc=1, at=LANE))
        self.store.handle = lambda path, body: (200, {})                    # not a view either
        for args in (("list", self.SCOPE), ("read", cid, "--scope", self.SCOPE), ("take-over", self.SCOPE)):
            self.assertIn("does not answer", self.card(*args, rc=1))
        del self.store.handle
        self.card("send")
        self.assertEqual((len(self.store.cards), self.box()), (2, []))

    def test_a_receipt_for_another_card_is_none(self):  # r2-01
        real = self.store.handle
        self.store.handle = lambda path, body: real(path, body) if body is None else (201, {"id": OTHER, "state": "open", "phase": "9.1", "owner": None, "turn": None})
        out = self.card("raise", self.file())
        self.store.handle = real
        cid = self.box()[0]["card"]
        self.assertRegex(out, f"(?s)QUEUED.*card {cid}")
        self.assertNotRegex(out, f"{OTHER}|ruling")
        self.card("send")
        self.assertEqual((self.stands(cid), self.box()), ("open", []))

    def test_a_card_that_never_came_holds_up_only_itself(self):
        self.owned()
        gone = "cd-" + "0" * 16
        self.assertIn("QUEUED", self.card("expire", gone, "x", "--scope", self.SCOPE))
        self.card("expire", self.raised(), "not needed")
        self.assertEqual([i["card"] for i in self.box()], [gone])
        with mock.patch.object(CARD.time, "time", return_value=CARD.time.time() + 86401):
            self.card("send")
        self.assertEqual((self.box(), [i["card"] for i in self.box("refused")]), ([], [gone]))

    def test_a_refused_raise_takes_the_later_acts_with_it(self):
        self.owned()
        self.store.down = True
        cid = self.raised()
        self.card("expire", cid, "not needed")
        self.store.down = False
        real = self.store.handle
        self.store.handle = lambda path, body: (400, {"error": "invalid", "why": "no"}) if path == "/api/cards" else real(path, body)
        self.card("send")
        self.assertEqual((self.box(), len(self.box("refused"))), ([], 2))
        self.assertIn("no", self.card("list"))
        self.card("clear", cid)
        self.assertEqual(self.box("refused"), [])

    def test_the_command_that_is_refused_says_so_itself(self):
        self.owned()
        cid = self.raised()
        self.card("decide", cid, "Done", rc=1)
        self.assertEqual(self.box() + self.box("refused"), [])

    def test_a_redirect_is_not_followed(self):
        real = self.store.handle
        self.store.handle = lambda path, body: (302, {}) if body else real(path, body)
        self.raised()
        self.assertEqual(len(self.box()), 1)

    def test_a_reply_that_drips_does_not_hold_the_outbox(self):  # r1-17
        with socket.create_server(("127.0.0.1", 0)) as server:
            def drip():
                with contextlib.suppress(OSError):
                    s = server.accept()[0]
                    s.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 99\r\n\r\n")
                    for _ in range(40):
                        s.sendall(b" ")
                        time.sleep(0.1)
                    s.close()
            threading.Thread(target=drip, daemon=True).start()
            self.env["DECISION_QUEUE_URL"] = f"http://127.0.0.1:{server.getsockname()[1]}"
            t0 = time.time()
            before = set(threading.enumerate())
            with self.as_(DRIVER):
                self.assertEqual(CARD.call("GET", "/api/cards", timeout=0.5)[0], 0)
            self.assertLess(time.time() - t0, 2)
            for t in set(threading.enumerate()) - before:                         # r2-08: nothing goes on behind it
                t.join(1)
                self.assertFalse(t.is_alive())

    def test_an_address_that_cannot_be_used(self):  # r1-18
        self.env["DECISION_QUEUE_URL"] = "http://localhost:bad"
        self.assertRegex(self.card("raise", self.file(pattern="Show closed cards in a list?")), "QUEUED.*address cannot be used.*bad")
        del self.env["DECISION_QUEUE_URL"]
        os.makedirs(self.tmp + "/.config/decision-queue/url")                 # there, and not readable as a file
        self.assertRegex(self.card("raise", self.file()), "QUEUED")
        self.assertRegex(self.card("send", rc=1), "waits.*address cannot be used.*directory")
        self.assertEqual(len(self.box()), 2)

    def test_the_address_from_the_file(self):
        self.owned()                                             # a machine that has a queue, and no address for it here
        url = self.env.pop("DECISION_QUEUE_URL")
        self.assertIn("QUEUED", self.card("raise", self.file()))
        os.makedirs(self.tmp + "/.config/decision-queue")
        with open(self.tmp + "/.config/decision-queue/url", "w") as f:
            f.write(url + "\n")
        self.card("send")
        self.assertEqual(len(self.store.cards), 1)

    def test_without_a_queue_the_question_goes_to_the_terminal(self):  # 13.2-switch
        self.env.pop("DECISION_QUEUE_URL")
        for text in (None, "none\n"):
            if text:
                os.makedirs(self.tmp + "/.config/decision-queue")
                with open(self.tmp + "/.config/decision-queue/url", "w") as f:
                    f.write(text)
            for card in (self.file(), self.tmp + "/no-such-file"):      # said before the card is looked at
                out = self.card("raise", card, rc=4)
                self.assertRegex(out, r"\A[^\n]*no decision queue[^\n]*ask[^\n]*terminal[^\n]*\n\Z")
        self.assertEqual((self.box(), self.store.cards), ([], {}))

    def test_without_a_queue_a_driver_has_no_card_work(self):  # 13.2-switch: every driver runs these
        self.env.pop("DECISION_QUEUE_URL")
        for cmd in (("take-over", self.SCOPE), ("phase-end", self.SCOPE, "9.1", "none"), ("list", self.SCOPE)):
            self.assertRegex(self.card(*cmd), r"\A[^\n]*no decision queue[^\n]*\n\Z")
        self.assertEqual(self.box(), [])
        self.assertFalse(os.path.exists(self.tmp + "/.local/state/decision-queue/turns"))
        # what waits here is never hidden behind it
        self.env["DECISION_QUEUE_URL"] = "http://127.0.0.1:9"
        self.card("raise", self.file())
        self.env.pop("DECISION_QUEUE_URL")
        self.assertIn("Not sent yet", self.card("list", self.SCOPE, rc=1))

    def test_without_a_queue_nothing_is_made(self):  # 13-skills-r1-19
        self.env.pop("DECISION_QUEUE_URL")
        self.card("list", self.SCOPE)
        self.assertFalse(os.path.exists(self.tmp + "/.local/state/decision-queue"))

    def test_a_write_goes_to_the_queue_it_was_noted_for(self):  # 13-skills-r1-06
        noted, sent = [], []
        with mock.patch.multiple(CARD, queue_url=lambda: f"http://q{len(noted)}", folder=lambda name: self.tmp,
                                          write=lambda path, doc: noted.append(doc["url"]),
                                          ask=lambda *a: sent.append(a[-1] if isinstance(a[-1], str) else CARD.queue_url()) or (201, {})):
            CARD.send("/api/cards", {"id": "c"}, "m/t1")
        self.assertEqual((noted, sent), (["http://q0"], ["http://q0"]))

    def test_a_list_of_one_scope_holds_no_other(self):  # 13-skills-r1-14
        self.store.down = True
        self.card("raise", self.file())
        self.assertIn("Not sent yet", self.card("list", self.SCOPE, rc=1))
        self.assertNotIn("Not sent yet", self.card("list", "docs/77", rc=1))

    def test_a_phase_end_without_its_phase_is_not_readable(self):  # 13.2-switch-r2-15: it was a KeyError
        self.card("take-over", self.SCOPE)
        self.store.down = True
        self.card("phase-end", self.SCOPE, "9.1", "none", rc=1)
        box = f"{self.tmp}/.local/state/decision-queue/outbox"
        name, = os.listdir(box)
        with open(f"{box}/{name}") as f:
            doc = json.load(f)
        del doc["body"]["phase"]
        with open(f"{box}/{name}", "w") as f:
            json.dump(doc, f)
        self.assertIn("cannot be read", self.card("phase-end", self.SCOPE, "9.1", "none", rc=1))

    def test_what_is_left_here_is_not_hidden_without_a_queue(self):  # 13.2-switch-r1-12
        self.env.pop("DECISION_QUEUE_URL")
        for box in ("outbox", "refused", "unshown"):
            with self.subTest(box):
                folder = f"{self.tmp}/.local/state/decision-queue/{box}"
                os.makedirs(folder, exist_ok=True)
                with open(folder + "/1.json", "w") as f:
                    f.write("not json")
                self.assertIn("cannot be read", self.card("list", self.SCOPE, rc=1))
                self.assertIn("cannot be read", self.card("list", rc=1))        # r2-10: with no scope, too
                for cmd in (("take-over", self.SCOPE), ("phase-end", self.SCOPE, "9.1", "none")):
                    self.assertNotIn("nothing to do", self.card(*cmd, rc=1))
                os.unlink(folder + "/1.json")

    def test_an_address_nobody_can_read_is_not_a_missing_queue(self):  # 13.2-switch-r1-16
        self.env.pop("DECISION_QUEUE_URL")
        os.makedirs(self.tmp + "/.config/decision-queue")
        with open(self.tmp + "/.config/decision-queue/url", "wb") as f:
            f.write(b"\xff\xfehttp")
        self.assertIn("QUEUED, not sent yet", self.card("raise", self.file()))
        self.assertEqual(len(self.box()), 1)
        out = self.card("list", self.SCOPE, rc=1)
        self.assertIn("does not answer", out)
        self.assertNotIn("Traceback", out)


class Read(CardBase):
    def answered(self, **more):
        self.owned()
        cid = self.raised(**more)
        self.store.alex(cid, option="2")
        return cid

    def test_it_says_who_asked_and_about_which_code(self):  # 13.2-switch-r1-02, -05
        self.owned()
        cid = self.raised(at=LANE, code={"repo": "app", "branch": "feature/x", "head_sha": "a" * 40})
        self.store.alex(cid, option="2")
        self.assertIn(f"Asked by {AT[LANE]}, about app feature/x at {'a' * 40}", self.card("read", cid))

    def test_a_lost_reply_is_not_an_earlier_read(self):
        cid = self.answered()
        self.store.lose = 1
        self.assertNotIn("Hide them", self.card("read", cid, rc=1))
        again = self.card("read", cid)
        self.assertIn("Hide them", again)
        self.assertNotIn("ALREADY READ", again)
        self.assertEqual(self.box() + self.box("unshown"), [])
        self.assertIn("ALREADY READ", self.card("read", cid))          # on purpose, a second time

    def test_a_read_sent_by_the_collector_is_not_lost(self):
        cid = self.answered()
        self.store.down = True
        self.card("read", cid, "--scope", self.SCOPE, rc=1)
        self.store.down = False
        with self.as_(DRIVER):
            CARD.deliver()                                       # what the collector runs
        self.assertEqual([i["card"] for i in self.box("unshown")], [cid])
        out = self.card("read", cid)
        self.assertIn("Hide them", out)
        self.assertNotIn("ALREADY READ", out)
        self.assertEqual(self.box("unshown"), [])
        self.assertEqual(len({b["id"] for b in self.posts("/read")}), 1)

    AGAIN = f"(?s)ALREADY READ by {AT[DRIVER]}.*DO NOT ACT YET.*Hide them"

    def test_stopped_after_printing(self):  # r1-03
        cid = self.answered()
        with mock.patch.object(CARD, "drop", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.card("read", cid)
        self.assertRegex(self.card("read", cid), self.AGAIN)
        self.assertEqual(self.box("unshown"), [])

    def test_two_readers_of_the_same_words(self):  # r1-03
        cid, real = self.answered(), CARD.first_look

        def other(eid):
            self.assertTrue(real(eid))                           # the other one was a moment faster
            return real(eid)
        with mock.patch.object(CARD, "first_look", other):
            self.assertRegex(self.card("read", cid), self.AGAIN)

    def test_its_own_earlier_read_counts(self):
        cid = self.answered()
        self.card("read", cid)
        self.assertIn(f"ALREADY READ by {AT[DRIVER]}", self.card("read", cid))

    def test_words_come_from_read_alone(self):
        cid = self.answered()
        self.assertNotIn("Hide them", self.card("list"))
        self.assertIn("only the driver", self.card("read", cid, at=LANE, rc=1))
        real = CARD.call

        def other_view(method, path, body=None, timeout=15, url=None):
            status, reply = real(method, path, body, timeout)
            if method == "GET" and reply.get("answer"):
                reply["answer"]["words"] = "Delete everything"
            return status, reply
        with mock.patch.object(CARD, "call", other_view):
            out = self.card("read", cid)
        self.assertIn("Hide them", out)
        self.assertNotIn("Delete everything", out)

    def test_waiting_time_is_saved_after_the_work(self):
        cid = self.answered(blocks_phase=True)
        seen = []
        fake = mock.Mock(record=lambda cards: seen.append([c["id"] for c in cards]))
        real = CARD.load
        with mock.patch.object(CARD, "load", lambda name: fake if name == "card_wait" else real(name)):
            self.card("read", cid)
            self.card("decide", cid, "Hidden")
            self.card("phase-end", self.SCOPE, "9.1", "none")
            fake.record = mock.Mock(side_effect=RuntimeError("no"))
            self.card("read", cid)
        self.assertEqual(seen, [[cid]] * 3)

    def test_waiting_time_that_was_not_saved(self):  # r1-22
        """Said, and `send` saves it: also when the collector sent the phase's end."""
        cid = self.answered(blocks_phase=True)
        self.store.down = True
        self.assertIn("has not ended yet", self.card("phase-end", self.SCOPE, "9.1", "none", rc=1))
        self.store.down = False
        with self.as_(DRIVER):
            CARD.deliver()
        fake, real = mock.Mock(), CARD.load
        with mock.patch.object(CARD, "load", lambda name: fake if name == "card_wait" else real(name)):
            self.card("send")
            up = CARD.get                                  # 13.2-switch-r1-09: the end is known, the list is not: no Done yet
            with mock.patch.object(CARD, "get", lambda path, **q: None if path == "/api/cards" else up(path, **q)):
                self.assertIn("waiting time of app/9 not saved", self.card("phase-end", self.SCOPE, "9.1", "none", rc=1))
            self.card("phase-end", self.SCOPE, "9.1", "none")
        self.assertEqual([[c["id"] for c in call.args[0]] for call in fake.record.call_args_list], [[cid]] * 2)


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
