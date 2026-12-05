#!/usr/bin/env python3
"""lane-teardown.py — a lane run cleans up after itself: its containers and its temp folders.

Approach: everything a lane creates outside its git worktree carries the scope as a name prefix —
containers `<scope>-<task>-<what>` (e.g. `216-backbone-pg`) and temp folders
`~/.cache/lane-tmp/<scope>-<task>` (/concurrency §6, "Placed on the box"). So teardown needs no
inventory: it matches the exact `<scope>-` prefix, removes those containers (and their anonymous
volumes, `docker rm -v`) and those folders, and reports one line per thing. Named volumes are
never touched. Dry run by default; `--apply` acts. Run it on the machine the lanes ran on (for the
box: `ssh homelab2026 ~/Projects/ai-skills/scripts/lane-teardown.py --scope 216 --apply`).
`--task NAME` adds a temp folder named by task alone (runs before the `<scope>-<task>` convention).

Refuses a scope that is not a plain id (digits, dots, letters, dashes), so a stray `*` or empty
value can never widen the match. Exit 0 ok · 1 a removal failed · 2 usage.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys

SCOPE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-]{0,40}$")


def containers(scope: str) -> list[str]:
    """Every container (running or stopped) whose name starts with `<scope>-`."""
    out = subprocess.run(["docker", "ps", "-a", "--format", "{{.Names}}"],
                         capture_output=True, text=True, check=True).stdout.split()
    return sorted(n for n in out if n.startswith(scope + "-"))


def tmp_dirs(scope: str, tasks: list[str], root: str) -> list[str]:
    """`<root>/<scope>-*` plus `<root>/<task>` for each --task, existing directories only."""
    if not os.path.isdir(root):
        return []
    names = {n for n in os.listdir(root) if n.startswith(scope + "-")} | set(tasks)
    return sorted(os.path.join(root, n) for n in names if os.path.isdir(os.path.join(root, n)))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--scope", required=True)
    ap.add_argument("--task", action="append", default=[], help="a temp folder named by task alone")
    ap.add_argument("--tmp-root", default=os.path.expanduser("~/.cache/lane-tmp"))
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    if not SCOPE_RE.match(a.scope) or any(not SCOPE_RE.match(t) for t in a.task):
        print("lane-teardown: --scope / --task must be a plain id", file=sys.stderr)
        return 2
    verb = "removed" if a.apply else "would remove"
    failed = 0

    print("== containers")
    try:
        found = containers(a.scope)
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"  docker unavailable: {e}")
        found = []
    for c in found:
        if a.apply:
            r = subprocess.run(["docker", "rm", "-f", "-v", c], capture_output=True, text=True)
            if r.returncode:
                failed += 1
                print(f"  FAILED {c}: {r.stderr.strip()[:200]}")
                continue
        print(f"  {verb} container {c}")

    print("== temp folders")
    for d in tmp_dirs(a.scope, a.task, a.tmp_root):
        if a.apply:
            try:
                shutil.rmtree(d)
            except OSError as e:
                failed += 1
                print(f"  FAILED {d}: {e}")
                continue
        print(f"  {verb} {d}")

    # Read-back: what is still there now (after --apply, expect 0 · 0).
    try:
        left_c = str(len(containers(a.scope)))
    except (OSError, subprocess.CalledProcessError):
        left_c = "?"
    print(f"== present now: containers {left_c} · temp folders {len(tmp_dirs(a.scope, a.task, a.tmp_root))}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
