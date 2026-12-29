#!/usr/bin/env python3
"""Expected, worked, waiting and paused time of each phase, kept by scripts (scope 13.0, Task 0.3).

Approach: `times.jsonl` in the scope's folder holds events; hours are always worked out from them
and from the commits labelled with the phase, never typed by an agent.

  expected  tasks x median hours-per-task of the last 40 phases finished by then, to the nearest
            half hour. Set by `estimate`, worked out again by the first `start`, then fixed.
            No history: 2 hours, and it says so.
  worked    the half hour before the first labelled commit and each gap up to the next one, with
            waiting taken out; a stretch that is still 90 minutes or more is not work. The time
            since the last commit counts once the next one lands, so finishing changes no hours.
  waiting   a card the phase cannot continue without is open (`wait` .. `resume`; overlaps count once).
  paused    the rest of the time since the start: asleep, out of credit.

`history` fills past phases in once from commits, marked "from history". History and live phases
use the same arithmetic. Times are written into a private repo only (`verify_lib.not_private`):
a public one is skipped and said, one whose origin cannot be read is an error. A git command that
fails is an error too: hours counted from half the commits are never saved.

A label is `13.0` in a subject with a `[` or `(`. It belongs to the plan of that number in the
commit's own repo, else to one in its group: repos in one business folder, or the standalone repos
that sit directly under the projects root.

Usage:  phase-clock.py estimate|start|finish <plan> [--now EPOCH]
        phase-clock.py wait|resume <plan> [--card ID]
        phase-clock.py finish|show --scope DIR [--unit N.P] [--json]
        phase-clock.py history [--dry-run]
        all: [--projects DIR]   (default $VERIFY_PROJECTS, else ~/Projects)
Exit:   0 ok, or nothing to time (said on stdout) · 2 usage · 3 not saved / unreadable record
"""
import argparse
import glob
import json
import os
import re
import statistics
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_lib as vl  # noqa: E402

GAP, LEAD, LAST, ENOUGH, DEFAULT_HOURS = 5400, 1800, 40, 3, 2.0   # ENOUGH: commits to count as history
SINCE = "2026-08-01"
LABEL = re.compile(r"(?<![\w.])(\d{1,3}\.\d{1,2})\b(?!\.\d)")   # not the end of a version, `v1.94.13.0`
WHOLE = re.compile(r"\[(\d{1,3})(?![\d.])")          # a standalone plan's `[42 Task 1]`
UNIT = re.compile(r"^(\d{1,3}(?:\.\d{1,2})?)-.*PLAN\.md$")


# ---------- where things are ---------------------------------------------------------

def git(path, *args, may_be_unset=False):
    """git's output. A failure raises, since an empty answer would read as "no commits"; only a
    config key may be unset (exit 1), which is ''."""
    p = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True, timeout=80)
    if p.returncode and not (may_be_unset and p.returncode == 1):
        raise vl.ContractError(f"phase-clock: not saved, git {args[0]} failed in {path}: "
                               f"{p.stderr.strip() or 'exit ' + str(p.returncode)}")
    return p.stdout.strip()


def main_repo(path):
    """The main checkout holding `path` (a worktree maps to its main one), or '' outside any repo."""
    top, _ = vl.destination(os.path.join(path, "x"))
    if top is None:
        return ""
    return os.path.realpath(os.path.dirname(git(top, "rev-parse", "--path-format=absolute", "--git-common-dir")))


def plan_files(root):
    """{unit: plan file} below a plans or scope folder. An active plan wins over an archived one."""
    found = sorted(glob.glob(os.path.join(root, "**", "*PLAN.md"), recursive=True),
                   key=lambda p: (os.sep + "archive" + os.sep in p, p))
    out = {}
    for p in found:
        m = UNIT.match(os.path.basename(p))
        if m:
            out.setdefault(m.group(1), p)
    return out


class World:
    """The repos under the projects root and the plans folders they hold. Worktrees (`.git` is a
    file) are left out: they share their main checkout's refs. Clones of one origin count as one
    repo: the first holds its plans, and the commits of all of them are read, since any may hold
    some it has not pushed (a commit two clones share has one time, so it counts once)."""

    def __init__(self, projects):
        self.projects = os.path.realpath(projects)
        found = [os.path.dirname(g) for pat in ("*/.git", "*/*/.git")
                 for g in glob.glob(os.path.join(self.projects, pat)) if os.path.isdir(g)]
        # a `.git` folder git itself calls no repo has no commits; any other trouble with one raises
        found = [r for r in found if vl.destination(os.path.join(r, "x"))[0] == os.path.realpath(r)]
        self.first, self.clones = {}, {}      # origin (or path) -> the clone that counts -> all of them
        for r in sorted(found, key=lambda r: (len(r), r)):
            self.clones.setdefault(self.first.setdefault(self.origin(r), r), []).append(r)
        self.repos = sorted(self.first.values())
        self.plans, self.roots = {}, []
        for r in self.repos:
            for pat in ("plans", "*/plans"):
                for d in glob.glob(os.path.join(r, pat)):
                    if os.path.isfile(os.path.join(d, "PLANS-INDEX.md")) and \
                            not (os.path.dirname(d) != r and os.path.exists(os.path.join(os.path.dirname(d), ".git"))):
                        self.roots.append(d)
                        self.plans.setdefault(r, {}).update(plan_files(d))

    @staticmethod
    def origin(repo):
        return git(repo, "config", "--get", "remote.origin.url", may_be_unset=True) or repo

    def home(self, path):
        """The counted repo that holds `path`, or ''. The checkout `path` is in joins its clones."""
        repo = main_repo(path)
        if not repo:
            return ""
        first = self.first.setdefault(self.origin(repo), repo)
        clones = self.clones.setdefault(first, [])
        if repo not in clones:
            clones.append(repo)
        return first

    def owners(self, repo, unit):
        """The repos whose plan a `unit` label in `repo` can mean."""
        if unit in self.plans.get(repo, {}):
            return [repo]
        return [r for r in self.plans if os.path.dirname(r) == os.path.dirname(repo) and unit in self.plans[r]]

    def commits(self, home=None, unit=None):
        """{(repo holding the plan, unit): set of commit times}, for one phase or for all."""
        repos = [(first, r) for first, clones in self.clones.items() for r in clones
                 if home is None or os.path.dirname(first) == os.path.dirname(home)]
        out = {}
        with ThreadPoolExecutor(6) as ex:
            logs = ex.map(lambda r: git(r[1], "log", "--all", "--no-merges", f"--since={SINCE}",
                                        "--format=%at%x09%s"), repos)
            for (repo, _), log in zip(repos, logs):
                for line in log.splitlines():
                    at, _, subject = line.partition("\t")
                    if "[" not in subject and "(" not in subject:
                        continue
                    for u in set(LABEL.findall(subject)) | set(WHOLE.findall(subject)):
                        if unit and u != unit:
                            continue
                        for owner in self.owners(repo, u):
                            out.setdefault((owner, u), set()).add(int(at))
        return out


def tasks_in(plan):
    """The plan's tasks: headings that say `Task `, or hold the `**Type**:` field of
    /markdown-style §8.6.1 (`### 1.1 First change`). Phase and checkpoint headings are not tasks.
    A plan with neither counts its checkboxes."""
    with open(plan, encoding="utf-8", errors="ignore") as fh:
        text = fh.read()
    n = 0
    for part in re.split(r"^(?=#+ )", text, flags=re.M):
        head, _, body = part.partition("\n")
        if not head.startswith("#") or re.match(r"#+ (Phase\b|\W*CHECKPOINT\b)", head):
            continue
        n += bool("Task " in head or re.search(r"^\s*- \*\*Type(\*\*:|:\*\*)", body, re.M))
    return n or len(re.findall(r"^\s*- \[[ x]\]", text, re.M))


# ---------- the arithmetic -----------------------------------------------------------

def overlap(a, b, spans):
    """Seconds of a..b covered by the spans, overlaps counted once."""
    total, reach = 0, a
    for s, e in sorted(spans):
        s, e = max(s, reach), min(e, b)
        if e > s:
            total, reach = total + e - s, e
    return total


def worked(times, waits=()):
    """Seconds of work: the lead-in and the gaps between commits, each without its waiting, that
    are under 90 minutes."""
    pts = sorted(times)
    spans = [(pts[0] - LEAD, pts[0]), *zip(pts, pts[1:])] if pts else []
    net = [b - a - overlap(a, b, waits) for a, b in spans]
    return sum(n for n in net if n < GAP)


def expected(tasks, past, now):
    """(hours, basis). `past`: finished phases as {began, ended, tasks, worked_hours}."""
    use = sorted((p for p in past if p["ended"] < now and p["tasks"]), key=lambda p: p["began"])[-LAST:]
    if not use or not tasks:
        return DEFAULT_HOURS, "no history" if tasks else "no tasks in the plan"
    raw = tasks * statistics.median(p["worked_hours"] / p["tasks"] for p in use)
    return max(0.5, int(raw * 2 + 0.5) / 2), f"last {len(use)} phases"


def state(records, unit):
    """One phase's events folded into {expected_hours, basis, began, ended, waits, ...}, or None."""
    st = {"unit": unit, "began": None, "ended": None, "waits": [], "open": {}, "last": None, "fixed": False}
    seen = False
    for r in records:
        if r["unit"] != unit:
            continue
        seen, ev = True, r["event"]
        if "expected_hours" in r:      # an estimate, or the first start: one filled in from history has none
            st.update({k: r[k] for k in ("expected_hours", "basis", "tasks")}, fixed=ev == "start")
        if ev == "start":
            st["began"], st["ended"] = st["began"] or r["at"], None
        elif ev == "wait":
            st["open"].setdefault(r["card"], r["at"])
        elif ev == "resume":
            for card in [r["card"]] if r["card"] else list(st["open"]):
                if card in st["open"]:
                    st["waits"].append((st["open"].pop(card), r["at"]))
        elif ev == "finish":
            st["waits"] += [(at, r["at"]) for at in st["open"].values()]
            st.update(open={}, began=r["began"], ended=r["at"], last=r)
    return st if seen else None


def measure(st, times, now):
    """{worked,waiting,paused}_hours of a phase up to `now` (its end, once finished)."""
    waits = st["waits"] + [(at, now) for at in st["open"].values()]
    work = worked(times, waits)
    began = min([st["began"] or now] + [t - LEAD for t in times])
    wait = overlap(began, now, waits)
    return {"worked_hours": round(work / 3600, 2), "waiting_hours": round(wait / 3600, 2),
            "paused_hours": round(max(0, now - began - wait - work) / 3600, 2)}, int(began)


# ---------- the record ---------------------------------------------------------------

def read(scope):
    """times.jsonl's records. Raises ContractError on a damaged one."""
    path = os.path.join(scope, "times.jsonl")
    recs = vl.read_jsonl(path)
    if any(not isinstance(r, dict) or not {"unit", "event", "at"} <= set(r) for r in recs):
        raise vl.ContractError(f"phase-clock: a record in {path} has no unit, event or at")
    return recs


def past_phases(world):
    out = []
    for path in sorted(f for d in world.roots for f in glob.glob(os.path.join(d, "**", "times.jsonl"), recursive=True)):
        try:
            recs = read(os.path.dirname(path))
        except vl.ContractError as exc:
            print(f"phase-clock: WARN {path} left out of the history: {exc.msg}",
                  file=sys.stderr)
            continue
        for unit in {r["unit"] for r in recs}:
            st = state(recs, unit)
            if st["ended"] and st["last"]["commits"] >= ENOUGH:
                out.append(dict(st["last"], ended=st["ended"]))
    return out


def target(scope):
    """The real path of a scope's times.jsonl, or None (and said) in a public repo. Raises when the
    repo it is in cannot be told to be private."""
    path = os.path.realpath(os.path.join(scope, "times.jsonl"))
    top, slug = vl.destination(path)
    why = vl.not_private(top, slug)
    if why and slug in vl.PUBLIC_REMOTES:
        print(f"phase-clock: not saved, {scope} is {why}")
        return None
    if why:
        raise vl.ContractError(f"phase-clock: not saved, {path} is {why}")
    return path


def save(scope, recs):
    """Append, read back. False (and said) in a public repo."""
    path = target(scope)
    if path is None:
        return False
    vl.append_verified(path, recs)
    return True


# ---------- the commands -------------------------------------------------------------

def cmd_estimate(a, world, st):
    """Set the expected time; once the phase has started it only repeats the fixed one."""
    if st and st["fixed"]:
        print(f"{a.unit}: expected {st['expected_hours']} h, fixed when the phase started")
        return
    n = tasks_in(a.plan)
    hours, basis = expected(n, past_phases(world), a.now)
    print(f"{a.unit}: expected {hours} h ({n} tasks, {basis})")
    if not st or st.get("tasks") != n or st.get("expected_hours") != hours:
        save(a.scope, [{"event": "estimate", "unit": a.unit, "at": a.now, "tasks": n,
                        "expected_hours": hours, "basis": basis}])


def cmd_start(a, world, st):
    if target(a.scope) is None:
        return
    if st and st["began"] and not st["ended"]:
        print(f"{a.unit}: clock already running, expected {st['expected_hours']} h")
        return
    rec = {"event": "start", "unit": a.unit, "at": a.now}
    if st and st["fixed"]:
        print(f"{a.unit}: clock continues, earlier time kept")
    else:
        n = tasks_in(a.plan)
        hours, basis = expected(n, past_phases(world), a.now)
        rec.update(tasks=n, expected_hours=hours, basis=basis)
        print(f"{a.unit}: clock started, expected {hours} h ({n} tasks, {basis})")
    save(a.scope, [rec])


def cmd_wait(a, world, st):
    if not st or not st["began"] or st["ended"]:
        print(f"{a.unit}: the clock is not running, nothing to do")
        return
    if a.cmd == "wait" and (a.card or "card") in st["open"] or a.cmd == "resume" and not st["open"]:
        print(f"{a.unit}: already {'waiting' if st['open'] else 'working'}")
        return
    card = (a.card or "card") if a.cmd == "wait" else a.card
    if save(a.scope, [{"event": a.cmd, "unit": a.unit, "at": a.now, "card": card}]):
        print(f"{a.unit}: {'waiting' if a.cmd == 'wait' else 'answered'}")


def times_of(a, world):
    """The times of the phase's commits up to now."""
    home = world.home(a.scope)
    if not home:
        return set()
    world.plans.setdefault(home, {}).setdefault(a.unit, a.plan)     # the first clone may not have it yet
    return {t for t in world.commits(home, a.unit).get((home, a.unit), ()) if t <= a.now}


def cmd_finish(a, world, st):
    if st and st["ended"]:
        print(f"{a.unit}: clock already finished")
        return
    times = times_of(a, world)
    if not (st and st["began"]) and (not a.plan or len(times) < ENOUGH):
        print(f"{a.unit}: the clock never started and too few commits carry its label, not timed")
        return
    rec = finished(a.unit, tasks_in(a.plan) if a.plan else 0, st, times, a.now,
                   "clock" if st and st["began"] else "from history")
    if save(a.scope, [rec]):
        print(f"{a.unit}: worked {rec['worked_hours']} h, waited {rec['waiting_hours']} h, "
              f"paused {rec['paused_hours']} h")


def finished(unit, tasks, st, times, at, source):
    st = dict(st or {"began": None, "waits": [], "open": {}}, ended=at)
    hours, began = measure(st, times, at)
    return dict(hours, event="finish", unit=unit, at=at, began=began, tasks=tasks, commits=len(times), source=source)


def cmd_show(a, world, records):
    out = []
    for unit in [a.unit] if a.unit else sorted({r["unit"] for r in records}, key=lambda u: [int(x) for x in u.split(".")]):
        st = state(records, unit)
        if not st:
            continue
        a.unit = unit
        hours = {k: 0 for k in ("worked_hours", "waiting_hours", "paused_hours")}
        if st["ended"]:
            hours = {k: st["last"][k] for k in hours}
        elif st["began"]:
            hours = measure(st, times_of(a, world), a.now)[0]
        phase = "finished" if st["ended"] else "waiting" if st["open"] else "running" if st["began"] else "not started"
        out.append({"unit": unit, "state": phase, "expected_hours": st.get("expected_hours"), "basis": st.get("basis"),
                    "source": (st["last"] or {}).get("source", "clock"), "began": st["began"], "ended": st["ended"], **hours})
    if a.json:
        print(json.dumps(out))
        return
    for r in out:
        note = ", from history" if r["source"] == "from history" else ""
        exp = "not set" if r["expected_hours"] is None else f"{r['expected_hours']} h ({r['basis']})"
        print(f"{r['unit']}: {r['state']}{note} · expected {exp} · worked {r['worked_hours']} h · "
              f"waited {r['waiting_hours']} h · paused {r['paused_hours']} h")
    if not out:
        print("no times recorded")


def is_done(plan, unit):
    """Archived, or its index row says Done."""
    if os.sep + "archive" + os.sep in plan:
        return True
    folder = os.path.dirname(plan)
    while folder != os.path.dirname(folder) and not os.path.isfile(os.path.join(folder, "PLANS-INDEX.md")):
        folder = os.path.dirname(folder)
    try:
        with open(os.path.join(folder, "PLANS-INDEX.md"), encoding="utf-8") as fh:
            rows = [[c.strip() for c in line.split("|")] for line in fh if line.startswith("|")]
    except FileNotFoundError:
        return False
    return any(len(r) > 2 and r[1].strip("*") == unit and re.search(r"✅|\bdone\b", r[2], re.I) for r in rows)


def cmd_history(a, world):
    """The one-time fill: every finished phase with enough commits and no clock record yet."""
    filled, targets, refused = 0, {}, []
    for (repo, unit), times in sorted(world.commits().items()):
        plan = world.plans.get(repo, {}).get(unit)
        if not plan or len(times) < ENOUGH or not is_done(plan, unit):
            continue
        scope = os.path.dirname(plan)
        if scope not in targets:
            try:
                targets[scope] = target(scope)
            except vl.ContractError as exc:      # one unreadable repo must not hold back the others
                targets[scope] = None
                refused.append(exc.msg)
        if targets[scope] is None:
            continue
        st = state(read(scope), unit)
        if st and st["began"]:
            continue
        rec = finished(unit, tasks_in(plan), None, times, max(times), "from history")
        if not a.dry_run and not save(scope, [rec]):
            continue
        filled += 1
    print(f"history: {filled} past phases {'would be ' if a.dry_run else ''}filled in from commits")
    if refused:
        raise vl.ContractError("\n".join(refused))


def main():
    ap = argparse.ArgumentParser(description="Expected, worked, waiting and paused time per phase.")
    ap.add_argument("cmd", choices=["estimate", "start", "wait", "resume", "finish", "show", "history"])
    ap.add_argument("plan", nargs="?")
    ap.add_argument("--scope")
    ap.add_argument("--unit")
    ap.add_argument("--card")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--now", type=int, default=None)
    ap.add_argument("--projects", default=vl.PROJECTS)
    a = ap.parse_args()
    a.now = int(time.time()) if a.now is None else a.now
    if a.plan:
        m = UNIT.match(os.path.basename(a.plan))
        if not os.path.isfile(a.plan):
            ap.error(f"no plan file {a.plan}")
        if not m:
            print("phase-clock: the plan's file name has no phase number, not timed")
            return 0
        a.scope, a.unit = os.path.dirname(os.path.realpath(a.plan)), m.group(1)
    elif a.cmd in ("finish", "show") and a.scope and os.path.isdir(a.scope) and (a.unit or a.cmd == "show"):
        a.scope = os.path.realpath(a.scope)
        a.plan = plan_files(a.scope).get(a.unit)
    elif a.cmd != "history":
        ap.error(f"{a.cmd} needs a plan file" + (", or --scope" if a.cmd in ("finish", "show") else ""))
    try:
        world = World(a.projects)
        if a.cmd == "history":
            cmd_history(a, world)
        elif a.cmd == "show":
            cmd_show(a, world, read(a.scope))
        else:
            run = {"estimate": cmd_estimate, "start": cmd_start, "finish": cmd_finish}.get(a.cmd, cmd_wait)
            run(a, world, state(read(a.scope), a.unit))
    except vl.ContractError as exc:
        print(exc.msg, file=sys.stderr)
        return 3
    except (OSError, subprocess.SubprocessError, KeyError, TypeError) as exc:
        print(f"phase-clock: WARN not saved: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
