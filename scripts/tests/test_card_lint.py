"""card.schema.json and card_lint.py (scope 13.2, Task 2.1).

Approach: fixtures/cards/cases.json holds one good card and named changes to it, plus the bodies
sent about a card; each says whether it is valid. The queue runs the same file through its own
validator, so the two sides cannot drift. The lint is held on invented summaries.
"""
import json
import os
import tempfile
import unittest

from _helpers import load, run

lint = load("card_lint.py")
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures/cards/cases.json")) as fh:
    CASES = json.load(fh)
BASE = CASES["base"]


def card(**change):
    return {k: v for k, v in {**BASE, **change}.items() if v is not None}


def built(case):
    if case["def"]:
        return case["set"]
    return {k: v for k, v in {**BASE, **case["set"]}.items() if k not in case["drop"]}


class Schema(unittest.TestCase):
    def test_every_case(self):
        for case in CASES["cases"]:
            with self.subTest(case["name"]):
                errs = lint.valid_body(case["def"], built(case)) if case["def"] else lint.valid(built(case))
                self.assertEqual(not errs, case["valid"], errs)


class Lint(unittest.TestCase):
    def refused(self, needle, known=(), **change):
        errs = lint.lint(card(**change), known)
        self.assertTrue(any(needle in e for e in errs), errs)

    def passes(self, known=(), **change):
        self.assertEqual(lint.lint(card(**change), known), [])

    def test_the_base_card_reads_well(self):
        self.passes()

    def test_acronyms(self):
        for q in ("Should the HMAC change?", "Drop the gRPC route?", "Which RPCs stay?", "Keep the SKU2 list?",
                  "Keep the HMAC (old format)?", "Keep the HMAC (for now)?", "Drop the pre-HMAC check?", "Keep the F.D.Q.?", "Keep the I.D.X?"):
            with self.subTest(q):
                self.refused("not explained", question=q)
        self.passes(question="Send the summary as a PDF?")
        self.passes(question="Send it to the U.S. list?")
        self.passes(question="Keep the Front Desk Queue (FDQ)?")
        self.passes(question="Keep the FDQ (front desk queue)?")
        self.passes(question="Keep the FDQ?", consequence="The front desk queue (FDQ) stays as it is.")
        self.refused("FDQ", question="Keep the old list (FDQ)?")
        self.refused("FDQ", question="Keep the FDQ (staging)?")

    def test_names_alex_knows(self):
        self.refused("ACME", question="Load the ACME list again?")
        self.passes(("ACME LAB",), question="Load the ACME LAB list again?")
        self.refused("ACMEX", ("ACME",), question="Load the ACMEX list again?")

    def test_an_acronym_in_an_option_is_seen(self):
        self.refused("option 2 consequence: HMAC", options=[
            BASE["options"][0], {"id": "2", "label": "Show it", "consequence": "The HMAC has to change as well."}])

    def test_internal_labels(self):
        for q in ("Accept finding 3 as it is?", "Start Task 2.1 now?", "Accept r2-03 as it is?", "Follow ADR-007 here?",
                  "Take H1 or not?", "Go back to 0123abcd?", "Merge repo#56 by hand?", "Change queue/decision/app.py?",
                  "Change app.py?", "Rename visit_note?", "Pass --force?",
                  "Rework it off the floor path?", "Close cd-0123456789ab?", "Follow § 4?",
                  "Is phase 13.2 done?", "Change ~/.config by hand?"):
            with self.subTest(q):
                self.refused("say what it is", question=q)
        for q in ("Wait 7.5% longer?", "Spend 1.5 hours more?", "Charge 7.50 for a visit?", "Move 2026 visits to the new list?", "Keep the and/or wording?",
                  "Send it to 1234567 patients?", "Start phase 2 of enrollment?"):
            with self.subTest(q):
                self.passes(question=q)

    def test_a_price_that_looks_like_the_phase(self):
        self.passes(phase="7.50", question="Charge 7.50 for a visit?")
        self.refused("own number", question="[7.2] Keep the list?")

    def test_consequence(self):
        for text in ("TBD", "n/a", "None.", "See below", "Needs a decision", "..."):
            with self.subTest(text):
                self.refused("consequence", consequence=text)
        self.refused("repeats the question", consequence="Should the visit summary show the doctor's phone number.")
        self.passes(consequence="Patients pay less.")
        self.refused("repeats the label", options=[
            {"id": "1", "label": "Hide the number for all patients", "consequence": "Hide the number for all patients."}, BASE["options"][1]])

    def test_a_question_asks(self):
        self.refused("ending in ?", question="Phone number on the visit summary")
        alarm = card(kind="alarm", question="Nobody can sign in", options=None, recommended=None)
        self.assertEqual(lint.lint(alarm), [])

    def test_only_the_summary_is_read(self):
        self.passes(detail={"story": "Finding r2-03 in app.py: HMAC."})


class Command(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = d.name
        self.env = dict(os.environ, HOME=self.d)

    def file(self, name, text):
        path = os.path.join(self.d, name)
        with open(path, "w") as fh:
            fh.write(text)
        return path

    def test_exit_codes(self):
        good = self.file("good.json", json.dumps(BASE))
        bad = self.file("bad.json", json.dumps(card(question="Load the ACME list again?")))
        p = run("card_lint.py", good, env=self.env)
        self.assertEqual((p.returncode, p.stdout.splitlines()[-1]), (0, "1 of 1 read well"))
        p = run("card_lint.py", good, bad, env=self.env)
        self.assertEqual((p.returncode, p.stdout.splitlines()[-1]), (1, "1 of 2 read well"))
        words = self.file("words", "# names\nACME\n")
        self.assertEqual(run("card_lint.py", "--words", words, bad, env=self.env).returncode, 0)
        for args in (["--words", words + "x", bad], [self.file("broken.json", "{")], [good + "x"]):
            with self.subTest(args):
                self.assertEqual(run("card_lint.py", *args, env=self.env).returncode, 2)


if __name__ == "__main__":
    unittest.main()
