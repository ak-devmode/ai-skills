"""next-work.py, and the two ruled tables it leans on (scope 13.3 Tasks 3.2, 3.3, 3.7).

Approach: a throwaway plans folder with real index rows (written by plans-index.py), plan stubs, a
times.jsonl; the script runs as a driver runs it. The build-ahead and stopped-promotion
tables are skill text, so their tests read the tables where they live and compare each example with the
ruling, and check that every quoted STOP is one ship.py can really print.
"""

import json
import os
import re
import tempfile
import unittest
from unittest import mock

from _helpers import REPO, SCRIPTS, run


def section(path, start, end):
    with open(os.path.join(REPO, path), encoding="utf-8") as fh:
        text = fh.read()
    begin = text.index(start)
    return text[begin:text.index(end, begin + len(start))]


def table(text):
    """The first markdown table's body rows, as lists of cells."""
    rows = [[c.strip() for c in line.strip().strip("|").split("|")]
            for line in text.splitlines() if line.strip().startswith("|")]
    return rows[2:]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.realpath(self.tmp.name)
        self.plans = os.path.join(self.root, "plans")
        self.scope = os.path.join(self.plans, "7-demo")
        self.box, own = os.path.join(self.root, "outbox"), os.path.join(self.root, "own")
        for d in (self.scope, self.box, own):
            os.makedirs(d)
        env = mock.patch.dict(os.environ, {"PACKET_OUTBOX": own})
        env.start()
        self.addCleanup(env.stop)
        self.own = own
        self.put("README.md", "# Plans\n\n**Index render:** local\n", self.plans)

    def put(self, name, text, folder=None):
        with open(os.path.join(folder or self.scope, name), "w", encoding="utf-8") as fh:
            fh.write(text)

    def phase(self, unit, status, needs="nothing", row=True):
        line = f"**Depends on:** {needs}\n" if needs is not None else ""
        self.put(f"{unit}-demo-PLAN.md", f"# Plan {unit}: Demo\n\n**Status:** Draft\n{line}\n## Phase 1: x\n")
        if row:
            p = run("plans-index.py", "add", self.plans, "--num", unit, "--status", status,
                    "--folder", "7-demo", "--desc", f"Phase {unit} — Demo: d", "--creator", "t")
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def card(self, pid, unit, status="open", door="one-way", box=None):
        box = box or self.box
        self.put(f"{pid}.json", json.dumps({"id": pid, "unit": unit, "title": f"title {pid}", "door": door}), box)
        self.put(f"{pid}.state.json", json.dumps({"status": status}), box)

    def go(self, code):
        p = run("next-work.py", "--scope", self.scope, "--outbox", self.box, "--json")
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        return json.loads(p.stdout)

    def states(self, code):
        return {u: p["state"] for u, p in self.go(code)["phases"].items()}


class KeepGoing(Base):
    def test_one_parked_phase_does_not_stop_the_others(self):
        self.phase("7.1", "✅ Done (2026-01-01)")
        self.phase("7.2", "⏸ Waiting (2026-01-02) — gate E: a choice", "7.1")
        self.phase("7.3", "📝 Draft (2026-01-01)", "7.1")
        self.phase("7.4", "📝 Draft (2026-01-01)", "7.2 — it reads what 7.2 writes")
        self.phase("7.5", "📝 Draft (2026-01-01)", "7.3, 7.4")
        self.assertEqual(self.states(0), {"7.1": "DONE", "7.2": "WAITING", "7.3": "RUN", "7.4": "AHEAD", "7.5": "BLOCKED"})

    def test_an_open_wait_on_the_clock_parks_a_phase_whose_row_says_in_progress(self):
        self.phase("7.1", "🔄 In Progress (2026-01-01)")
        self.phase("7.2", "📝 Draft (2026-01-01)")
        self.put("times.jsonl", "".join(json.dumps(r) + "\n" for r in (
            {"unit": "7.1", "event": "start", "at": "2026-01-01T00:00:00Z"},
            {"unit": "7.1", "event": "wait", "at": "2026-01-01T01:00:00Z", "card": "pk-aaaaaaaa"})))
        got = self.go(0)["phases"]
        self.assertEqual((got["7.1"]["state"], got["7.2"]["state"]), ("WAITING", "RUN"))
        self.assertIn("pk-aaaaaaaa", got["7.1"]["why"])

    def test_nothing_left_without_alex_names_what_waits(self):
        self.phase("7.1", "✅ Done (2026-01-01)")
        self.phase("7.2", "⏸ Waiting (2026-01-02) — gate E: a choice")
        got = self.go(1)
        self.assertIn("NOTHING LEFT WITHOUT ALEX", got["next"])
        self.assertIn("gate E: a choice", got["phases"]["7.2"]["why"])

    def test_open_packets_of_the_scope_come_from_the_own_box_and_the_lanes(self):
        self.phase("7.2", "⏸ Waiting (2026-01-02) — gate E: a choice")
        self.card("pk-own00000", "7.2", box=self.own)
        self.card("pk-two00000", "7.1-lane", door="two-way")
        self.card("pk-closed00", "7.2", status="closed")
        self.card("pk-other000", "70.2")
        self.card("pk-nounit00", "adhoc")
        got = self.go(1)
        self.assertEqual([c["id"] for c in got["cards"]], ["pk-own00000", "pk-two00000"])
        self.assertEqual([c["id"] for c in got["unplaced_cards"]], ["pk-nounit00"])
        self.card("pk-odd00000", "7.2", status="opne")
        self.assertEqual(run("next-work.py", "--scope", self.scope, "--outbox", self.box).returncode, 2)
        self.assertEqual(run("next-work.py", "--scope", self.scope, "--outbox", self.box + "x").returncode, 2)
        self.card("pk-odd00000", "7.2")
        with mock.patch.dict(os.environ, {"PACKET_OUTBOX": self.own + "x"}):
            self.assertEqual(run("next-work.py", "--scope", self.scope, "--outbox", self.box).returncode, 2)

    def test_only_a_phase_behind_a_parked_one_is_nothing_to_take(self):
        self.phase("7.1", "⏸ Waiting (2026-01-02) — gate E: production")
        self.phase("7.2", "📝 Draft (2026-01-01)", "7.1")
        got = self.go(1)
        self.assertEqual(got["phases"]["7.2"]["state"], "AHEAD")
        self.assertIn("NOTHING LEFT WITHOUT ALEX", got["next"])
        self.assertIn("§6.11", got["next"])

    def test_a_mark_inside_the_reason_does_not_change_the_state(self):
        self.phase("7.1", "⏸ Waiting (2026-01-02) — gate E: 7.0 is ✅, the go is not")
        self.phase("7.2", "📝 Draft (2026-01-01)", "7.1")
        self.phase("7.3", "🔄 In Progress (2026-01-02) — the ⏸ from yesterday is over, ⛔ none")
        self.assertEqual(self.states(1), {"7.1": "WAITING", "7.2": "AHEAD", "7.3": "RUNNING"})

    def test_what_the_records_do_not_say_is_unknown_never_guessed(self):
        self.phase("7.1", "📝 Draft (2026-01-01)", None)                       # no line
        self.phase("7.2", "📝 Draft (2026-01-01)", "{nothing | phase numbers}")  # not filled in
        self.phase("7.3", "📝 Draft (2026-01-01)", "the adapter work")
        self.phase("7.4", "📝 Draft (2026-01-01)", "7.9")                      # no such phase
        self.phase("7.5", "📝 Draft (2026-01-01)", "7.5")                      # itself
        self.phase("7.6", "❌ FAILED (2026-01-01)")
        self.phase("7.7", "", row=False)
        self.assertEqual(set(self.states(0).values()), {"UNKNOWN"})

    def test_a_dependency_that_ended_without_done_is_not_met(self):
        self.phase("7.1", "⛔ Superseded (2026-01-01)")
        self.phase("7.2", "📝 Draft (2026-01-01)", "7.1")
        self.assertEqual(self.states(0), {"7.1": "ENDED", "7.2": "UNKNOWN"})

    def test_running_only_all_done_and_a_circle_each_say_so(self):
        self.phase("7.1", "✅ Done (2026-01-01)")
        self.assertIn("ALL DONE", self.go(3)["next"])
        self.phase("7.2", "🔄 In Progress (2026-01-01)")
        self.assertIn("RUNNING ONLY", self.go(1)["next"])

    def test_a_circle_is_stuck_not_waiting_for_alex(self):
        self.phase("7.1", "📝 Draft (2026-01-01)", "7.2")
        self.phase("7.2", "📝 Draft (2026-01-01)", "7.1")
        self.assertIn("STUCK", self.go(1)["next"])

    def test_a_damaged_record_and_a_missing_folder_are_errors(self):
        self.phase("7.1", "📝 Draft (2026-01-01)")
        self.put("times.jsonl", "{\n")
        self.assertEqual(run("next-work.py", "--scope", self.scope).returncode, 2)
        self.assertEqual(run("next-work.py", "--scope", self.scope + "x").returncode, 2)

    def test_the_stub_template_carries_the_line_and_unfilled_it_is_unknown(self):
        with open(os.path.join(REPO, "scope", "templates", "plan-stub.md.template"), encoding="utf-8") as fh:
            line = re.search(r"^\*\*Depends on:\*\* (.*)$", fh.read(), re.M)
        self.assertTrue(line)
        self.phase("7.1", "📝 Draft (2026-01-01)", line[1])
        self.assertEqual(self.states(0), {"7.1": "UNKNOWN"})


class BuildAhead(Base):
    RULED = [("already approved", "decide"), ("ruling", "build ahead"), ("clear favourite", "build ahead"),
             ("differ a lot", "park"), ("close", "park"), ("more than one PR", "park"), ("production", "wait"),
             ("live data", "wait"), ("another repo already uses", "wait"), ("already built ahead", "wait")]

    def test_the_example_table_is_as_ruled(self):
        rows = table(section("plan/SKILL.md", "6.11 **Building ahead", "6.12 **"))
        self.assertEqual(len(rows), len(self.RULED))
        for (words, verdict), row in zip(self.RULED, rows):
            self.assertIn(words, row[0])
            self.assertTrue(row[1].lower().startswith(verdict), row)

    def test_work_on_top_of_a_phase_built_ahead_is_not_offered(self):
        self.phase("7.1", "⏸ Waiting (2026-01-02) — gate E: a choice")
        self.phase("7.2", "🔄 In Progress (2026-01-02) — built ahead of 7.1", "7.1")
        self.phase("7.3", "📝 Draft (2026-01-01)", "7.2")
        self.assertEqual(self.states(1), {"7.1": "WAITING", "7.2": "RUNNING", "7.3": "BLOCKED"})

    def test_the_rule_is_stated_once_and_pointed_to(self):
        with open(os.path.join(REPO, "concurrency", "SKILL.md"), encoding="utf-8") as fh:
            self.assertIn("/plan` §6.11", fh.read())


class StoppedPromotion(unittest.TestCase):
    RULED = {"gating check(s) failed": "fix", "does not merge even with": "fix", "edit(s) lost under": "fix",
             "still pending after": "fix", "git fetch failed": "fix", "was closed by hand": "card",
             "not in this run": "card", "CD failed for": "card at once, and fix",
             "prod merge declined": "nothing"}

    def test_each_example_stop_goes_where_it_was_ruled(self):
        rows = {r[0]: r[2].lower() for r in table(section("promote/SKILL.md", "### 4.1 ", "### 4.2 "))}
        for stop, verdict in self.RULED.items():
            hit = [v for k, v in rows.items() if stop in k and (stop != "CD failed for" or "production" in k)]
            self.assertEqual(len(hit), 1, stop)
            self.assertTrue(hit[0].startswith(verdict), (stop, hit[0]))

    def test_every_quoted_stop_is_one_the_engine_prints(self):
        engine = ""
        for name in ("ship.py", "ship_lib.py"):
            with open(os.path.join(SCRIPTS, name), encoding="utf-8") as fh:
                engine += fh.read()
        for row in table(section("promote/SKILL.md", "### 4.1 ", "### 4.2 ")):
            quoted = re.findall(r"`([^`]+)`", row[0])
            self.assertTrue(quoted, row[0])
            for q in quoted:
                self.assertIn(q, engine)


if __name__ == "__main__":
    unittest.main()
