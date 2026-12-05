#!/usr/bin/env python3
"""homelab-sweep.py — monthly housekeeping for an agent box (homelab2026): remove only what rebuilds
itself or is provably abandoned, and report the rest.

Approach: lanes are meant to clean up after themselves (`lane-teardown.py`); this is the backstop for
what slips through. Every action is age-gated and class-gated:
  1. Go build caches — `~/.cache/go-build` and any Go cache folder under /tmp — emptied with
     `go clean -cache` (Go rebuilds on demand). A /tmp cache folder untouched for --tmp-days is
     then removed.
  2. /tmp entries owned by this user and untouched (newest file inside) for --tmp-days, minus a
     keep-list of live-session names (tmux, ssh agents, systemd, Claude's own tmp, herdr).
     /tmp here is a RAM tmpfs with a per-user quota, so what sits there costs memory too.
  3. Docker — build cache, stopped containers and dangling images older than --docker-hours;
     unused ANONYMOUS volumes (`docker volume prune` without -a). Named volumes are never removed.
  4. Report only, never acted on: running containers with a lane-style name up for more than
     --lane-days, and lane slots (`~/Projects/*/*.lanes/a*`) clean and parked on a branch already
     merged into origin's trunk.
Dry run by default; `--apply` acts. Writes `<report-dir>/<YYYY-MM-DD>.md` and prints a summary.
Exit 0 ok · 1 an action failed · 2 usage. Stdlib only.
"""
import argparse
import datetime as dt
import os
import re
import shutil
import stat
import subprocess
import sys
import time

HOME = os.path.expanduser("~")
KEEP_TMP = re.compile(r"^(tmux-|ssh-|systemd-|\.X|\.ICE|\.font|claude-|herdr|snap-|pulse-|lane-briefs)")
LANE_NAME = re.compile(r"^(\d{2,4}[a-z]*[-.]|a[1-6]-|lane[-_]|\d{3}v-)")
GO_CACHE_MARK = "README"  # Go writes README ("This directory holds cached build artifacts …") at a cache root


def run(cmd, env=None, timeout=900):
    return subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout)


def newest_mtime(path: str, cap: int = 20000) -> float:
    """Newest mtime of path or anything under it (bounded walk; unreadable entries skipped)."""
    try:
        newest = os.lstat(path).st_mtime
    except OSError:
        return 0.0
    if not os.path.isdir(path) or os.path.islink(path):
        return newest
    seen = 0
    for root, dirs, files in os.walk(path, onerror=lambda e: None):
        for n in dirs + files:
            seen += 1
            try:
                newest = max(newest, os.lstat(os.path.join(root, n)).st_mtime)
            except OSError:
                pass
            if seen >= cap:
                return newest
    return newest


def size_of(path: str) -> int:
    r = run(["du", "-sb", path], timeout=300)
    try:
        return int(r.stdout.split()[0])
    except (IndexError, ValueError):
        return 0


def human(n: int) -> str:
    for unit in ("B", "K", "M", "G", "T"):
        if n < 1024:
            return f"{n:.0f}{unit}"
        n /= 1024
    return f"{n:.0f}P"


def is_go_cache(path: str) -> bool:
    readme = os.path.join(path, GO_CACHE_MARK)
    try:
        with open(readme, encoding="utf-8", errors="ignore") as f:
            return "Go build system" in f.read(300)
    except OSError:
        return False


def tmp_candidates(tmp: str, uid: int, older_than: float) -> list[str]:
    """Top-level /tmp entries owned by uid, not on the keep-list, untouched since older_than."""
    out = []
    try:
        names = os.listdir(tmp)
    except OSError:
        return out
    for n in sorted(names):
        p = os.path.join(tmp, n)
        try:
            st = os.lstat(p)
        except OSError:
            continue
        if st.st_uid != uid or KEEP_TMP.match(n) or os.path.islink(p):
            continue
        if stat.S_ISSOCK(st.st_mode) or stat.S_ISFIFO(st.st_mode):
            continue  # a live socket or pipe (SSM, agents) is never swept
        if newest_mtime(p) < older_than:
            out.append(p)
    return out


def lane_slots_parked() -> list[str]:
    """Lane slots that are clean and sit on a branch merged into origin's trunk (release candidates)."""
    out = []
    projects = os.path.join(HOME, "Projects")
    for org in sorted(os.listdir(projects)) if os.path.isdir(projects) else []:
        od = os.path.join(projects, org)
        if not os.path.isdir(od):
            continue
        for lanes in sorted(n for n in os.listdir(od) if n.endswith(".lanes")):
            for slot in sorted(os.listdir(os.path.join(od, lanes))):
                d = os.path.join(od, lanes, slot)
                br = run(["git", "-C", d, "branch", "--show-current"]).stdout.strip()
                if not br or run(["git", "-C", d, "status", "--porcelain"]).stdout.strip():
                    continue
                trunk = "origin/develop" if run(["git", "-C", d, "rev-parse", "-q", "--verify", "origin/develop"]).returncode == 0 else "origin/main"
                if run(["git", "-C", d, "merge-base", "--is-ancestor", "HEAD", trunk]).returncode == 0:
                    out.append(f"{d} ({br}, merged into {trunk})")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--tmp", default="/tmp")
    ap.add_argument("--tmp-days", type=float, default=2)
    ap.add_argument("--docker-hours", type=int, default=168)
    ap.add_argument("--lane-days", type=float, default=7)
    ap.add_argument("--report-dir", default=os.path.join(HOME, ".cache", "homelab-sweep"))
    a = ap.parse_args()
    verb = "removed" if a.apply else "would remove"
    lines, failed = [], 0
    now = time.time()
    go = shutil.which("go") or "/usr/local/go/bin/go"

    def note(s):
        lines.append(s)

    # 1. Go caches
    note("## 1. Go build caches")
    # A cache in use by a running build must not be emptied under it: the home cache is skipped while
    # any Go toolchain process runs; a /tmp cache only goes once untouched for --tmp-days.
    busy = run(["pgrep", "-u", str(os.getuid()), "-x", "go|compile|link|gopls"]).returncode == 0
    tmp_old = now - a.tmp_days * 86400
    tmp_caches = [p for p in tmp_candidates(a.tmp, os.getuid(), tmp_old) if is_go_cache(p)]
    for c in [os.path.join(HOME, ".cache", "go-build")] + tmp_caches:
        if not os.path.isdir(c):
            continue
        if c not in tmp_caches and busy:
            note(f"- skipped `{c}`: a Go build is running now")
            continue
        sz = size_of(c)
        if a.apply:
            r = run([go, "clean", "-cache"], env={**os.environ, "GOCACHE": c})
            if r.returncode:
                failed += 1
                note(f"- FAILED {c}: {r.stderr.strip()[:200]}")
                continue
            if c in tmp_caches:
                shutil.rmtree(c, ignore_errors=True)
        note(f"- {verb} {human(sz)} of Go cache in `{c}`")

    # 2. stale /tmp entries
    note(f"\n## 2. /tmp entries untouched for {a.tmp_days:g}+ days")
    stale = [(size_of(p), p) for p in tmp_candidates(a.tmp, os.getuid(), tmp_old) if p not in tmp_caches]
    stale.sort(reverse=True)
    done_bytes = 0
    for sz, p in stale:
        if a.apply:
            try:
                shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
            except OSError as e:
                failed += 1
                note(f"- FAILED `{p}`: {e}")
                continue
        done_bytes += sz
    note(f"- {verb} {len(stale)} entries, {human(done_bytes)} in all; largest:")
    for sz, p in stale[:15]:
        note(f"  - `{p}` ({human(sz)})")

    # 3. Docker
    note(f"\n## 3. Docker (older than {a.docker_hours} h; named volumes never touched)")
    if shutil.which("docker"):
        until = f"until={a.docker_hours}h"
        stopped = run(["docker", "ps", "-a", "--filter", "status=exited", "--filter", "status=created",
                       "--format", "{{.Names}}\t{{.CreatedAt}}"]).stdout.strip().splitlines()
        anon = [v for v in run(["docker", "volume", "ls", "-qf", "dangling=true"]).stdout.split()
                if re.fullmatch(r"[0-9a-f]{64}", v)]
        note(f"- stopped containers: {len(stopped)} (pruned when older than {a.docker_hours} h)")
        note(f"- unused anonymous volumes: {len(anon)}")
        df = run(["docker", "system", "df"]).stdout.strip()
        note("```\n" + df + "\n```")
        if a.apply:
            for cmd in (["docker", "container", "prune", "-f", "--filter", until],
                        ["docker", "image", "prune", "-f", "--filter", until],
                        ["docker", "builder", "prune", "-f", "--filter", until],
                        ["docker", "volume", "prune", "-f"]):
                r = run(cmd)
                tail = (r.stdout.strip().splitlines() or [""])[-1]
                if r.returncode:
                    failed += 1
                    note(f"- FAILED `{' '.join(cmd)}`: {r.stderr.strip()[:200]}")
                else:
                    note(f"- `{' '.join(cmd[1:3])}`: {tail}")
        # 4a. report-only: long-running lane-style containers
        note(f"\n## 4. Report only — review by hand")
        note(f"### 4.1 Running lane-style containers up more than {a.lane_days:g} days")
        for row in run(["docker", "ps", "--format", "{{.Names}}\t{{.RunningFor}}"]).stdout.splitlines():
            name, _, age = row.partition("\t")
            m = re.match(r"(\d+) (days|weeks|months)", age)
            days = int(m.group(1)) * {"days": 1, "weeks": 7, "months": 30}[m.group(2)] if m else 0
            if LANE_NAME.match(name) and days > a.lane_days:
                note(f"- `{name}` up {age} — stop it with `lane-teardown.py --scope <its scope> --apply` if its scope is done")
    else:
        note("- docker not installed")
        note("\n## 4. Report only — review by hand")

    # 4b. report-only: parked lane slots
    note("### 4.2 Lane slots clean and parked on a merged branch (release with `lane-slot.py release`)")
    for s in lane_slots_parked():
        note(f"- {s}")

    stamp = dt.date.today().isoformat()
    head = f"# homelab sweep {stamp} — {'APPLIED' if a.apply else 'DRY RUN'}\n"
    os.makedirs(a.report_dir, exist_ok=True)
    report = os.path.join(a.report_dir, f"{stamp}{'' if a.apply else '-dry'}.md")
    with open(report, "w", encoding="utf-8") as f:
        f.write(head + "\n" + "\n".join(lines) + "\n")
    print(head + "\n".join(lines))
    print(f"\nreport: {report}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
