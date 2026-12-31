#!/usr/bin/env python3
"""Refuse a scope that does not name its end (scope 13.3, /scope §5.4).

Approach: one header line decides, `**Target end:**` in scope.md, before the first `## ` heading.
It holds one of the four ends, word for word, and may add ` — <where, or why>`. A missing line, two
lines, the template's placeholder or any other word is refused. It checks a scope being written; one
from before the rule is not asked for it. Naming an end starts nothing: it is no yes to /promote.

Usage:  scope-end.py <scope.md>
Exit:   0 the end is named (it is printed) · 1 refused, with the four ends · 2 usage or unreadable
"""
import re
import sys

ENDS = ("development", "staging", "production", "merged and installed")


def end_of(text):
    """(end, None) or (None, what is wrong)."""
    head = re.split(r"^## ", text, maxsplit=1, flags=re.M)[0]
    lines = re.findall(r"^\*\*Target end:\*\*[ \t]*(.*?)[ \t]*$", head, re.M)
    if len(lines) != 1:
        return None, "it has no `**Target end:**` line" if not lines else "it has two `**Target end:**` lines"
    said = re.split(r"\s+—\s+", lines[0], maxsplit=1)[0].strip().rstrip(".").lower()
    return (said, None) if said in ENDS else (None, f"its `**Target end:**` reads {lines[0]!r}")


def main(argv):
    if len(argv) != 1 or argv[0].startswith("-"):
        print(__doc__, file=sys.stderr)
        return 2
    try:
        with open(argv[0], encoding="utf-8") as fh:
            end, wrong = end_of(fh.read())
    except (OSError, UnicodeDecodeError) as e:
        print(f"scope-end: {e}", file=sys.stderr)
        return 2
    if wrong:
        print(f"REFUSED: {argv[0]}: {wrong}. Name one end: {' · '.join(ENDS)}")
        return 1
    print(f"END {end}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
