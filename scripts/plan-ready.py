#!/usr/bin/env python3
"""Decide whether a plan may run, and mark it ready when its author is the one running it (/plan §5.3).

Approach: "Draft" used to stop every run until someone edited the header by hand. For a plan its
own author runs, pushing it is the go signal, so this flips `Draft` to `Ready to execute` when
  1. `Created by` names the current git user, and
  2. the file is on origin exactly as it is on disk (its trunk, or the branch's upstream).
Anyone else's Draft stays a Draft: its author marks it ready. Any other Status is left alone.

Usage:  plan-ready.py <plan-file> [--check]     (--check decides without writing)
Exit:   0 may run · 1 may not, reason on stdout · 2 usage or no Status line
"""
import re
import subprocess
import sys
from pathlib import Path

STATUS = re.compile(r"^(\*\*Status:\*\*[ \t]*)(.*?)[ \t]*$", re.M)


def git(d, *a):
    r = subprocess.run(["git", "-C", str(d), *a], capture_output=True)
    return r.stdout if r.returncode == 0 else None


def same_person(a, b):
    """"Alex", "alex", "Alex Knecht" and "Alex (drafted by Claude)" are one author."""
    a, b = (re.sub(r"\s*\(.*", "", x).strip().lower() for x in (a, b))
    return bool(a and b) and (a == b or a.startswith(b + " ") or b.startswith(a + " "))


def published(plan):
    d = plan.parent
    git(d, "fetch", "-q", "origin")  # offline: the last known origin still answers
    head = (git(d, "symbolic-ref", "-q", "refs/remotes/origin/HEAD") or b"").decode().strip()
    refs = [head, "origin/main", "origin/develop", "@{u}"]
    disk = plan.read_bytes()
    return any(git(d, "show", f"{r}:./{plan.name}") == disk for r in refs if r)


def main(argv):
    check = "--check" in argv
    args = [a for a in argv if a != "--check"]
    if len(args) != 1 or not Path(args[0]).is_file():
        print("usage: plan-ready.py <plan-file> [--check]", file=sys.stderr)
        return 2
    plan = Path(args[0]).resolve()
    text = plan.read_text()
    m = STATUS.search(text)
    if not m:
        print("no **Status:** line in the header", file=sys.stderr)
        return 2
    if not m.group(2).lower().startswith("draft"):
        print(f"ready: Status is {m.group(2)}")
        return 0
    made = re.search(r"^\*\*Created by:\*\*[ \t]*(.+)$", text, re.M)
    author = made.group(1).strip() if made else ""
    me = (git(plan.parent, "config", "user.name") or b"").decode().strip()
    if not same_person(author, me):
        print(f"not ready: Draft by {author or 'an unnamed author'}, and you are {me or 'unnamed in git'}. "
              "Its author marks it ready.")
        return 1
    if not published(plan):
        print("not ready: this version is not pushed. Push it and run again.")
        return 1
    if not check:
        plan.write_text(text[:m.start()] + m.group(1) + "Ready to execute" + text[m.end():])
        if not STATUS.search(plan.read_text()).group(2) == "Ready to execute":
            print("not ready: the Status write did not land")
            return 1
    print(f"ready: pushed by its author ({me})" + (", not written (--check)" if check else ", Status set"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
