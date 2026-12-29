#!/usr/bin/env python3
"""card_lint.py: refuses a decision card Alex could not read cold (scope 13.2, Task 2.1).

Approach: only the summary is read, the part shown before anything is unfolded: question,
consequence, option labels and their consequences. Three refusals:

  acronym      two or more capitals in a row, not explained in the summary itself as
               `Full Words (ACR)` or `ACR (full words)`, not an everyday one, not in the names file
  label        a name only an agent uses: task, finding and card numbers, commits, paths, flags,
               code names, `repo#12`, this card's own scope and phase numbers
  consequence  missing, a placeholder, under four words, or the question or label said again

It cannot judge whether a sentence is clear; it catches what is never clear. The names file
(products and machines Alex knows) lives outside this public repo, one name a line:
~/.config/decision-queue/words, or --words FILE. A missing file means no extra names.

`check(card)` first runs schemas/card.schema.json and the two rules it cannot hold: option ids are
unique, and `recommended` names one of them. The queue makes the same three checks.

Usage:  card_lint.py [--words FILE] CARD.json...      prints file names and reasons; a reason quotes the refused words only
Exit:   0 all read well · 1 a card is refused · 2 usage, or a file that cannot be read
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import schema_check  # noqa: E402

SCHEMA = schema_check.SCHEMA_PATH.with_name("card.schema.json")
WORDS = "~/.config/decision-queue/words"
EVERYDAY = set("AI AM PM OK ID IT PDF SMS USB VPN QR PR TV PC KB MB GB TB UK US EU".split())
ACRONYM = re.compile(r"(?<![\w-])[A-Za-z]*[A-Z]{2,}[A-Za-z]*\d*(?![\w])")
LABELS = [(what, re.compile(rx, flags)) for what, rx, flags in (
    ("a task, phase or finding number",
     r"\b(?:task|phase|scope|unit|finding|round|gate|step|stage|item|option)s? \d+(?:\.\w+)*", re.I),
    ("a finding or decision number", r"\b(?:r\d+-\d+|[A-Z]{1,8}-\d+|[A-Z]\d{1,3})\b", 0),
    ("a card number", r"\b(?:cd|ev|ru|pk|evt)-?[0-9a-f]{8,}|\bpk-\w+", 0),
    ("a commit", r"\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,40}\b", 0),
    ("a pull request reference", r"[\w.-]+#\d+", 0),
    ("a file or path", r"(?:[\w.~-]*/){2,}[\w.-]*|\b[\w-]+\.(?:py|js|ts|go|php|md|sql|sh|json|jsonl|ya?ml|toml|proto|html|css)\b", 0),
    ("a code name", r"`|\b[A-Za-z0-9]+_\w+|\w+\(\)|(?<!\S)--\w", 0),
    ("a section number", r"§", 0),
    ("a word only agents use",
     r"\b(?:floor path|verdict|reframe|worktree|idempoten\w+|convergence|closeout|driver-merge|dispatch log)\b", re.I),
)]
EMPTY = re.compile(r"(?:n/?a|none|nothing|tbd|todo|unknown|see (?:below|above|detail\w*)|as above|decision needed|"
                   r"needs? (?:a |your )?(?:decision|answer)|please (?:decide|choose)|\W*)[.!\s]*", re.I)


def parts(card):
    """[(field, text)] of the summary."""
    out = [("question", card.get("question") or ""), ("consequence", card.get("consequence") or "")]
    for o in card.get("options") or []:
        out += [(f"option {o['id']} label", o["label"]), (f"option {o['id']} consequence", o["consequence"])]
    return out


def explained(acronym, summary):
    """`Full Words (ACR)`, whose words start with its letters, or `ACR (two words or more)`."""
    a = re.escape(acronym)
    if re.search(rf"(?<!\w){a} \((?=[^)]*[a-z])[^)\s]+ [^)]+\)", summary):
        return True
    for m in re.finditer(rf"([^().!?\n]+)\({a}\)", summary):
        initials = "".join(w[0] for w in re.findall(r"\w+", m.group(1))).lower()
        if initials.endswith(re.sub(r"\W|\d", "", acronym).lower()):
            return True
    return False


def words(text):
    return re.findall(r"\w+", text.lower())


def lint(card, known=()):
    """Reasons this card's summary is refused; [] when it reads well. The card has passed the schema."""
    errs, fields = [], parts(card)
    summary = "\n".join(t for _, t in fields)
    known_rx = [re.compile(rf"(?<!\w){re.escape(k)}(?!\w)") for k in known if k.strip()]
    number = card["scope"].rsplit("/", 1)[1]
    own = [re.compile(rf"(?<![\w.]){re.escape(number)}\.\d+(?![\w%])")] if number != "0" else []
    if card.get("phase"):
        own.append(re.compile(rf"\[{re.escape(card['phase'])}\]"))
    for field, text in fields:
        for rx in known_rx:
            text = rx.sub("it", text)
        found = [(what, m.group(0)) for what, rx in LABELS for m in rx.finditer(text)]
        found += [("this card's own number", m.group(0)) for rx in own for m in rx.finditer(text)]
        errs += [f"{field}: {what} ({hit.strip()}): say what it is" for what, hit in found]
        for a in dict.fromkeys(ACRONYM.findall(text)):
            single = a[:-1] if a.endswith("s") else a
            if single not in EVERYDAY and not explained(a, summary) and not explained(single, summary) \
                    and not any(a in hit for _, hit in found):
                errs.append(f"{field}: {a} is not explained: write it out, or put a name Alex knows in {WORDS}")
    if card["kind"] in ("decision", "merge") and not card["question"].rstrip().endswith("?"):
        errs.append("question: ask it as a question, ending in ?")
    labels = {f"option {o['id']} consequence": o["label"] for o in card.get("options") or []}
    labels["consequence"] = card.get("question") or ""
    for field, text in fields:
        if field not in labels:
            continue
        if EMPTY.fullmatch(text.strip()):
            errs.append(f"{field}: no consequence: say what changes for Alex")
        elif len(words(text)) < 4:
            errs.append(f"{field}: too short to be a consequence: say what changes for Alex")
        elif set(words(text)) <= set(words(labels[field])):
            errs.append(f"{field}: only repeats the {'question' if field == 'consequence' else 'label'}")
    return errs


def check(card, known=()):
    """Schema, then what the schema cannot say, then the lint. [] when the card may be raised."""
    errs = schema_check.validate(card, schema=schema_check.load_schema(SCHEMA))
    if errs:
        return errs
    ids = [o["id"] for o in card.get("options", [])]
    if len(set(ids)) != len(ids):
        errs.append("/options: two options share an id")
    if "recommended" in card and card["recommended"] not in ids:
        errs.append("/recommended: names no option of this card")
    return errs or lint(card, known)


def names(path=None):
    """The names file's lines. A missing default file is no names; a file asked for by name must be there."""
    try:
        with open(os.path.expanduser(path or WORDS), encoding="utf-8") as fh:
            return [ln.strip() for ln in fh if ln.strip() and not ln.startswith("#")]
    except FileNotFoundError:
        if path:
            raise
        return []


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--words")
    ap.add_argument("cards", nargs="+")
    a = ap.parse_args()
    bad = 0
    try:
        known = names(a.words)
        for path in a.cards:
            with open(path, encoding="utf-8") as fh:
                card = json.load(fh)
            errs = check(card, known)
            bad += bool(errs)
            print(f"{'refused' if errs else 'ok'}  {os.path.basename(path)}")
            for e in errs:
                print(f"    {e}")
    except (OSError, ValueError) as e:
        print(f"card_lint.py: {e}", file=sys.stderr)
        return 2
    print(f"{len(a.cards) - bad} of {len(a.cards)} read well")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
