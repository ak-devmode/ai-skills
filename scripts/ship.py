#!/usr/bin/env python3
"""ship.py — promote exactly a list of scopes' PRs develop -> staging -> main (scope 11).

Approach: a reconcile loop (D51). Each tick observes the world — git refs (fetched), the PRs
on GitHub found by their head branch, the serving state of a host — decides the one next
action for a unit (a repo at a level), and takes it. Nothing is trusted from the journal but
what was printed and which deploys were proven; so a run killed after any action and before
recording it re-observes and continues without doing it twice. One mechanism per level
(D38/D46): pick each of develop's PR merge commits the scopes name (`-m 1`, one commit per PR,
message lists the PR's commits, D36; one that conflicts is a STOP, resolved by
hand) onto a `ship/<run>/<level>` branch off the level, PR it,
wait on the gating checks ship.toml names (D52; a known flake reruns <= 2), merge with a merge
commit (never `--admin`: a review-only bot identity approves, D64), prove the deploy on the
serving colour (D45/D58), then converge every downward edge top-down with `merge -X ours`
heals whose hotfix edits must survive on the result tree (D37/D54/D55); a hotfix `-X ours`
would drop is first cherry-picked down in its own PR (`downpick`). A run to main asks Alex's
`yes` for the plan's intent hash (D42) ONCE, typed on this process's TTY or, with
SHIP_PROD_CARD=1 and a decision queue, pressed on its card (prod_yes.py), where a typed line counts only once the store says that no
press came before it, or gives no whole answer; a list the card cannot show whole has none; and before it writes anything, so
nothing waits on a person mid-run; every main merge re-checks that hash and refuses a changed one.
`[after.<level>] script` in ship.toml runs once a level is proven, given the repos it moved. A lock commit at
refs/ship/locks/<level> in a repo (D59) is held only while the run writes that level there: its
picks' merge, that merge's deploy proof, or a heal into it. So two runs on one repo pipeline. A
STOP or any other exit releases what is held, and `resume` takes it again. A level another live
run holds is queued for: the unit waits its turn (up to `lock_wait_minutes`) while the run's
other repos go on; an expired holder is a STOP. An older engine's whole-repo lock
(refs/ship/lock) blocks every level until it is released.

Usage:
  ship.py init --docs DIR --project NAME [--org ORG] [--gh-account LOGIN] REPO_PATH... [--check]
  ship.py plan  --config FILE --to LEVEL [--fast] [--whole-tip] SCOPE...
  ship.py run   --config FILE --to LEVEL [--fast] [--whole-tip] SCOPE...
  ship.py resume RUN
  ship.py prblock add|set|show PROGRESS.md [--repo R --pr N --unit U --title T | --level L --value V]
  ship.py unlock --config FILE --force [REPO | REPO/LEVEL ...]
Output: run prints one line per step: `<env> <repo> #<pr> <step> ok|fail|n/a` (step: pick,
  ci, rerun, update, approve, merge, cd, deploy, backmerge, downpick, script, after; #0 is
  no PR of this run, e.g. the deploy of a level that already held it all), or
  `<env> <repo> wait <run>` once when a level's lock is held by that run, then `DONE <run>` or
  `STOP <run>: <reason> — then: ship.py resume <run>` (a changed intent names a new `run` instead).
Exit:   0 done / plan ok · 1 STOP · 2 usage
State:  $SHIP_HOME (default ~/.cache/ship): runs/<run>/{run.json,journal.jsonl (holds the prod yes)}, wt/<run>/<repo>.
"""
import argparse
import contextlib
import fcntl
import fnmatch
import glob
import json
import shlex
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import landed_lib as ll  # noqa: E402
import prod_yes  # noqa: E402
import rules_lib  # noqa: E402
import ship_lib as sl  # noqa: E402
from ship_lib import Stop  # noqa: E402



class IntentChanged(Stop):
    """The scopes' PRs, repos or migrations are not the ones this run was planned for. A run keeps
    the intent hash it was launched with (the prod yes binds to it), so `resume` can only STOP
    here again (WellMed run 20261228-155627-0477, twice): the way on is a new run, which sees
    what already landed. Engine.next_step prints that command."""

    def __init__(self, since, effect=""):
        what = "scopes, PRs, repos, migrations" + (", after script" if prod_yes.on() else "")
        super().__init__(f"intent ({what}) changed since the {since}{effect}; "
                         "this run cannot resume, start a new one")


class Red(Stop):
    """Gating checks failed for good, flake reruns included."""


MERGE_OK = {"CLEAN", "HAS_HOOKS", "UNSTABLE"}
GREEN = {"SUCCESS", "SKIPPED", "NEUTRAL"}
PENDING = {"PENDING", "QUEUED", "IN_PROGRESS", "EXPECTED", "WAITING", "REQUESTED", ""}
DEFAULTS = {"ladder": ["develop", "staging", "main"], "flake_signatures": [], "report_checks": [], "tiers": [],
            "plans": "plans", "lock_hours": 12, "lock_wait_minutes": 180, "poll_seconds": 30, "max_wait_minutes": 90,
            "push_timeout": 120, "envs": {}, "after": {}, "after_minutes": 480, "go_module_prefix": "", "repos": {}, "deploy": {}, "reviewer": {}}
HEADER = ("# ship.toml — /ship config (scope 11). Written by `ship.py init`; hand edits survive:\n"
          "# init adds what the live repos show and never removes a gate or a tier (D43).\n")


def say(line):
    """The default output: flushed per line, so a file, tee or pipe sees each step as it happens. A path that is no text shows its bytes."""
    print(line.encode("utf-8", "backslashreplace").decode(), flush=True)


def home():
    return os.path.expanduser(os.environ.get("SHIP_HOME") or "~/.cache/ship")


# ---------------------------------------------------------------- config


def load_config(path):
    with open(path) as fh:
        cfg = sl.toml_loads(fh.read())
    for k, v in DEFAULTS.items():
        cfg.setdefault(k, v)
    local = os.path.expanduser("~/.config/ship/local.toml")
    over = sl.toml_loads(open(local).read()).get("paths", {}) if os.path.exists(local) else {}
    base = os.path.dirname(os.path.abspath(path))
    for name, rc in cfg["repos"].items():
        rc["path"] = os.path.normpath(os.path.join(base, os.path.expanduser(over.get(name, rc.get("path", name)))))
        rc.setdefault("levels", {})
    cfg["_path"], cfg["_docs"] = os.path.abspath(path), base
    return cfg


def after_script(cfg, lv):
    """The path of `[after.<lv>] script`, or None. A STOP when it cannot run: the plan asks, so a
    missing setup shows before any level moves and not once main is live."""
    script = (cfg["after"].get(lv) or {}).get("script")
    if not script:
        return None
    path = os.path.join(cfg["_docs"], os.path.expanduser(script))
    if not (os.path.isfile(path) and os.access(path, os.X_OK)):
        raise Stop(f"[after.{lv}] script {path} is missing or not executable — fix it, then re-plan")
    return path


def tier_of(cfg, repo):
    return next((i for i, t in enumerate(cfg["tiers"]) if repo in t), len(cfg["tiers"]))


def gating(cfg, repo, level):
    """The gating check names for `repo` at `level`, or None when the level has no CI."""
    lv = cfg["repos"][repo]["levels"].get(level, {})
    if lv.get("ci") == "none":
        return None
    return [c for c in lv.get("gating", []) if c not in cfg["report_checks"]]


def validate(cfg, gh, repos):
    """STOP when a gating list names fewer checks than the level's rulesets require, a report
    check gates, or a level has CI but no gating list (D43/D52)."""
    for r in repos:
        rc = cfg["repos"][r]
        for lv in cfg["ladder"]:
            if lv not in rc["levels"]:
                continue  # the repo has no such level (11.1-r1-24): nothing gates there
            spec = rc["levels"][lv]
            bad = set(spec.get("gating", [])) & set(cfg["report_checks"])
            if bad:
                raise Stop(f"{r} {lv}: report check(s) {', '.join(sorted(bad))} listed as gating")
            if spec.get("ci") != "none" and not spec.get("gating") and not rc.get("script"):
                raise Stop(f"{r} {lv}: CI level with an empty gating list — name the checks or set ci = \"none\"")
            req, why = rules_lib.required_contexts(gh.gh, rc["slug"], lv)
            if req is None:
                raise Stop(f"{r} {lv}: rulesets unreadable ({why})")
            short = sorted(set(req) - set(spec.get("gating", [])))
            if short:
                raise Stop(f"{r} {lv}: gating list lacks ruleset-required {', '.join(short)} — run ship.py init")


# ---------------------------------------------------------------- scopes -> PRs


def progress_file(cfg, scope):
    if os.path.isfile(scope):
        return os.path.abspath(scope)
    if os.path.isdir(scope):
        return os.path.join(os.path.abspath(scope), "progress.md")
    hits = sorted(glob.glob(os.path.join(cfg["_docs"], cfg["plans"], f"{scope}*", "progress.md")))
    hits = [h for h in hits if os.path.basename(os.path.dirname(h)) in (scope,) or
            re.match(re.escape(scope) + r"(-|$)", os.path.basename(os.path.dirname(h)))]
    if len(hits) != 1:
        raise Stop(f"scope {scope!r}: {'no' if not hits else len(hits)} progress.md under {cfg['plans']}/")
    return hits[0]


def scope_rows(cfg, gh, scopes):
    """[(scope, progress path, row)] from each scope's PR block. A scope with none STOPs with
    candidate PRs and the commands that write its block (the fallback, Alex confirms)."""
    out = []
    for s in scopes:
        p = progress_file(cfg, s)
        parsed = sl.prblock_parse(open(p).read())
        if not parsed:
            name = os.path.basename(os.path.dirname(p))
            cands = []
            num = re.escape(name.split("-")[0])
            # a PR names the scope in words or by unit id; its own number proves nothing (11.1-dfix)
            names = re.compile(rf"(?i)\bscope\s+{num}\b|[\[(]{num}\.|(?<![\w.]){num}\.\d+\b")
            for r, rc in sorted(cfg["repos"].items()):
                for c in gh.pr_search(rc["slug"], name.split("-")[0]) or []:
                    if c.get("baseRefName") == cfg["ladder"][0] and \
                            names.search(f"{c.get('title') or ''}\n{c.get('body') or ''}"):
                        # shell-quoted whole: /promote runs the confirmed line, and a title can carry $(..) (11.1-r2-01)
                        cands.append(shlex.join(["ship.py", "prblock", "add", p, "--repo", r, "--pr",
                                                 str(c["number"]), "--unit", "?", "--title", c["title"]]))
            raise Stop(f"scope {name} has no PR block — confirm its PRs and write them:\n  " +
                       ("\n  ".join(cands) or "(no candidate PRs found; add rows by hand with ship.py prblock add)"))
        short = [lv for lv in cfg["ladder"] if lv not in parsed[0]]
        if short:  # checked before anything moves, not at the first publish (11.1-r1-24)
            raise Stop(f"{p}: PR block has levels {', '.join(parsed[0])}, ladder needs {', '.join(short)} too — "
                       "fix the block's header row")
        for row in parsed[1]:
            if row["repo"] not in cfg["repos"]:
                raise Stop(f"scope {s}: PR block names repo {row['repo']}, not in ship.toml")
            out.append((os.path.basename(os.path.dirname(p)), p, row))
    return out


def intent_of(cfg, spec, plan_rows, migrations):
    """What Alex's yes is for. `after`, with the card way on: production's script as ship.toml writes it, so the same on every
    machine. Off, the hash is the one it always was; a run planned one way and resumed the other STOPs as changed."""
    prs, top = {}, cfg["ladder"][-1]
    for scope, _, row in plan_rows:
        have = prs.setdefault(row["repo"], [])
        if row["pr"] not in have:  # two scopes may name the same PR
            have.append(row["pr"])
    script = (cfg["after"].get(top) or {}).get("script") if prod_yes.on() and spec["to"] == top else None
    return {"scopes": sorted({s for s, _, _ in plan_rows}), "prs": prs, "migrations": migrations, "after": [script] if script else []}


# ---------------------------------------------------------------- engine


class Engine:
    def __init__(self, cfg, run, gh, host, ask=None, out=say, sleep=time.sleep):
        self.cfg, self.run_id, self.gh, self.host = cfg, run["run"], gh, host
        self.spec, self.ask, self.out, self.sleep = run, ask or tty_ask, out, sleep
        self.dir = os.path.join(home(), "runs", self.run_id)
        os.makedirs(self.dir, mode=0o700, exist_ok=True)
        os.chmod(self.dir, 0o700)  # 11.1-r1-19: script output and errors live here
        self.jpath = os.path.join(self.dir, "journal.jsonl")
        self.seen = set()
        self.approved = set()  # (level, repo, pr, head) the reviewer identity approved this run (D64)
        self.lost = {}  # (unit, operation, its steps so far) -> answers lost to transport (tick)
        self.locks = {}  # (repo, level) -> lock oid; None while the take is in flight. Level None: an older whole-repo lock
        self._deploying = {}  # (level, repo, tip, since) -> its deploying commits (deploying)
        self.queue = {}  # repo -> (next try, gap, the Busy last seen) while another run holds its level
        self.dpath, self.deadline = os.path.join(self.dir, "deadlines.json"), {}
        self.rows, self._held = [], None  # what an earlier process of this run left is read under the lock: hold()

    # -- output + journal
    def journal(self, **e):
        e["t"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        with open(self.jpath, "a") as fh:
            fh.write(sl.redact(json.dumps(e)) + "\n")

    def emit(self, level, repo, pr, step, status, ref=""):
        line = f"{self.cfg['envs'].get(level, level)} {repo} #{pr} {step} {status}"
        key = f"{line}@{ref}"
        if key not in self.seen:
            self.seen.add(key)
            self.journal(key=key, line=line, level=level, repo=repo, pr=pr, step=step, status=status, ref=ref)
            self.out(line)

    def proven(self, level, repo, sha):
        return any(k.endswith(f"@{sha}") and f" {repo} " in k and (" deploy ok" in k or " deploy n/a" in k)
                   and k.startswith(f"{self.cfg['envs'].get(level, level)} ") for k in self.seen)

    # -- helpers
    def rc(self, repo):
        return self.cfg["repos"][repo]

    def git(self, repo):
        """The run's own worktree of the repo (never the user's checkout)."""
        wt = os.path.join(home(), "wt", self.run_id, repo)
        if not os.path.isdir(wt):
            base = sl.Git(self.rc(repo)["path"])
            base.fetch()
            os.makedirs(os.path.dirname(wt), exist_ok=True)
            base.run("worktree", "add", "-q", "--detach", wt, f"origin/{self.cfg['ladder'][0]}")
        return sl.Git(wt, self.cfg["push_timeout"])

    clock = staticmethod(time.time)  # wall clock: deadlines outlive the process (and a reboot)

    def save_deadlines(self):
        tmp = self.dpath + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(self.deadline, fh)
        os.replace(tmp, self.dpath)

    def wait(self, key, what):
        k = "|".join(map(str, key))
        if k not in self.deadline:
            self.deadline[k] = self.clock() + 60 * self.cfg["max_wait_minutes"]
            self.save_deadlines()
        dl = self.deadline[k]
        if self.clock() > dl:
            raise Stop(f"{what} still pending after {self.cfg['max_wait_minutes']} min")
        return "wait"

    def repos(self):
        rs = sorted({row["repo"] for _, _, row in self.rows})
        return sorted(rs, key=lambda r: (tier_of(self.cfg, r), r))

    # -- run
    def hold(self):
        """One engine per run on this host, from its first question on: a second `resume` must neither
        adopt (11.1-r1-18) nor ask again. False, and said, when another process has it."""
        if self._held:
            return True
        fh = open(os.path.join(self.dir, ".lock"), "a")
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:  # the run's state is the other process's: nothing after this may write it (11.2-r6-04)
            fh.close()
            self.out(f"STOP {self.run_id}: another ship.py process is driving this run — let it finish "
                     "or stop it first")
            return False
        self._held = fh
        es, whole = prod_yes.history(self.jpath) if os.path.exists(self.jpath) else ([], True)
        if not whole:  # a yes or a no may stand in the part that is lost
            raise Stop(f"{self.jpath} cannot be read whole, so what this run did and was told is not known — look at it, and start a new run")
        prod_yes.settle(self, es)  # what an earlier try decided, before anything can stop this one
        self.seen |= {e["key"] for e in es if "line" in e}
        try:  # a resume keeps the first deadline of every wait (11.1-r2-13)
            with open(self.dpath) as fh:
                self.deadline = json.load(fh)
        except FileNotFoundError:
            pass
        if not isinstance(self.deadline, dict):
            raise Stop(f"{self.dpath} is not a JSON object — delete it to restart every wait's clock")
        return True

    def run(self):
        if not self.hold():
            return 1
        try:
            self.journal(event="start", host=socket.gethostname())
            self.rows = scope_rows(self.cfg, self.gh, self.spec["scopes"])
            for r in sorted({row["repo"] for _, _, row in self.rows}):
                self.preflight(r)
                for lv, (oid, info) in sl.lock_list(self.git(r)).items():
                    if sl.lock_mine(info, self.run_id):  # a SIGKILL left it: adopt, so it is freed
                        self.locks[(r, lv)] = oid
            self.deploy_configured()
            self.develop_merges()
            self.plan = make_plan(self.cfg, self.gh, self.spec, self.rows, self.git)
            if self.plan["hash"] != self.spec["hash"]:
                raise IntentChanged("plan")
            levels = self.cfg["ladder"][1:self.cfg["ladder"].index(self.spec["to"]) + 1]
            if self.spec["to"] == self.cfg["ladder"][-1]:
                self.prod_gate()  # first, while Alex is here: the rest of the run is unattended
            for lv in levels:
                self.level(lv)
                self.publish(lv)
                self.after(lv)
            self.converge()
            self.release()
            if self.locks:  # 11.1-r1-14
                raise Stop("promotion complete")  # the handler names the locks still held
            for r in self.repos():
                self.git(r)  # 11.1-r1-31: the run's worktrees go with it
                sl.Git(self.rc(r)["path"]).run("worktree", "remove", "--force",
                                                os.path.join(home(), "wt", self.run_id, r), check=False)
            self.journal(event="done")
            self.out(f"DONE {self.run_id}")
            notify(f"ship DONE {self.run_id}", " ".join(os.path.basename(x) for x in self.spec["scopes"]))
            return 0
        except Stop as e:
            self.release()  # before the line prints: a STOP on screen means the repos are free
            why = str(e) + self.unreleased()
            self.journal(event="stop", reason=why)
            self.out(f"STOP {self.run_id}: {why} — then: {self.next_step(e)}")
            notify(f"ship STOP {self.run_id}", why)
            return 1
        except BaseException as e:  # a bug, Ctrl-C or a signal: free the repos, then let it out
            self.release()
            self.journal(event="exit", reason=type(e).__name__ + self.unreleased())
            if self.locks:
                self.out(f"{self.run_id}: {type(e).__name__}{self.unreleased()}")
            raise
        finally:
            self.release()  # a signal can land inside either handler's release: free what is left

    def next_step(self, stop):
        """The command that gets past `stop`: this run again, or a new one with the same flags."""
        if not isinstance(stop, IntentChanged):
            return f"ship.py resume {self.run_id}"
        flags = [f for f, on in (("--fast", self.spec.get("fast")), ("--whole-tip", self.spec.get("whole_tip"))) if on]
        return "ship.py " + shlex.join(["run", "--config", self.spec["config"], "--to", self.spec["to"], *flags,
                                        *self.spec["scopes"]])

    def claim(self, repo, *levels):
        """Hold the lock of each level this unit is about to write. False when one was just taken:
        the world may have moved before it was, so the caller observes again. Raises Busy (tick
        turns it into a wait) while another live run holds one; a waiting unit keeps none of the
        locks it asked for, so two runs never wait on each other."""
        levels = sorted(levels, key=self.cfg["ladder"].index)
        need = [lv for lv in levels if self.locks.get((repo, lv)) is None]
        if not need:
            return True
        k = f"lock|{repo}|{levels[-1]}"
        due, _, busy = self.queue.get(repo, (0, 0, None))
        if busy and self.clock() < min(due, self.deadline.get(k, 0)):
            raise busy
        try:
            for lv in need:
                self.locks[(repo, lv)] = None
                self.locks[(repo, lv)] = sl.lock_take(self.git(repo), lv, self.run_id, self.spec["owner"],
                                                      self.cfg["lock_hours"])
        except sl.Busy as e:
            self.free(repo, need)
            self.queued(k, levels[-1], repo, e)
            raise
        self.queue.pop(repo, None)
        if self.deadline.pop(k, None) is not None:
            self.save_deadlines()
            self.journal(event="lock-taken", level=levels[-1], repo=repo)
        return False

    def queued(self, k, lv, repo, busy):
        """Record one refused take: the wait's clock (kept over a kill), its line (once per wait and
        holder) and when to try again. STOPs once the wait has lasted lock_wait_minutes."""
        cap, now = self.cfg["lock_wait_minutes"], self.clock()
        if k not in self.deadline:
            self.deadline[k] = now + 60 * cap
            self.save_deadlines()
        if now >= self.deadline[k]:
            raise Stop(f"waited {cap} min for its turn: {busy}")
        gap = min(2 * self.queue[repo][1], 4 * self.cfg["poll_seconds"]) if repo in self.queue else self.cfg["poll_seconds"]
        self.queue[repo] = (now + gap, gap, busy)
        line = f"{self.cfg['envs'].get(lv, lv)} {repo} wait {busy.run}"
        key = f"{line}@{self.deadline[k]}"
        if key not in self.seen:
            self.seen.add(key)
            self.journal(event="lock-wait", key=key, line=line, level=lv, repo=repo, holder=busy.run)
            self.out(line)

    def release(self, repo=None, levels=None):
        """Release every lock this run holds (or only `repo`'s, or its `levels`); self.locks keeps
        only those still held after it. A lock another run took over is not ours to touch and drops
        out. One lock's failure never skips the next."""
        for k, oid in sorted(self.locks.items(), key=lambda x: (x[0][0], x[0][1] or "")):
            if repo and k[0] != repo or levels and k[1] not in levels:
                continue
            try:
                r, lv = k
                g = self.git(r)
                if oid is None:  # the take was refused or cut off: ours only if the remote says so
                    held, info = sl.lock_read(g, lv)
                    oid = held if held and sl.lock_mine(info, self.run_id) else None
                if oid is None or sl.lock_release(g, lv, oid) or sl.lock_read(g, lv)[0] != oid:
                    del self.locks[k]
            except Exception:  # unreadable or hung: still listed as held; the next one must be freed
                continue
        if not repo and any(k.startswith("lock|") for k in self.deadline):  # a stopped run leaves the queue
            self.deadline = {k: v for k, v in self.deadline.items() if not k.startswith("lock|")}
            with contextlib.suppress(OSError):
                self.save_deadlines()

    def free(self, repo, levels=None):
        """release() that must work: a lock still held after it is a STOP naming it, since a unit that
        waited or moved on would keep it from every other run (11.2-r6-03)."""
        self.release(repo, levels)
        held = [sl.lock_name(*k) for k in self.locks if k[0] == repo and (not levels or k[1] in levels)]
        if held:
            raise Stop(f"{', '.join(held)}: this run is done with the lock but it would not release")

    def unreleased(self):
        ks = sorted(f"{r}/{lv}" if lv else r for r, lv in self.locks)
        return (f"; the lock on {', '.join(ks)} did not release — ship.py unlock --config {self.cfg['_path']} "
                f"--force {' '.join(ks)}") if ks else ""

    def preflight(self, repo):
        want = self.rc(repo).get("gh_account") or self.cfg.get("gh_account")
        if want:
            got = self.gh.login()
            if got != want:
                raise Stop(f"gh is logged in as {got or 'nobody'}, {repo} needs {want} — gh auth switch -u {want}")

    def deploy_configured(self):
        """11.2 item 1: every level this run writes, by promotion or by a heal, where a repo deploys
        (cd_workflow not "none") has its full deploy-proof config before anything moves — a missing
        key STOPs naming it."""
        for r in sorted({row["repo"] for _, _, row in self.rows}):
            if self.rc(r).get("script"):
                continue  # a scripted repo proves its own deploy (D27)
            for lv in written_levels(self.cfg, self.spec["to"]):
                if lv in self.rc(r)["levels"] and self.cd_workflow(r, lv):
                    sl.deploy_target(self.cfg, r, lv)

    def check_locks(self):
        """Tip re-check before a mutation: every lock held is still this run's, and no older engine
        has taken the whole repo since."""
        for r in sorted({r for r, _ in self.locks}):
            want = {lv: oid for (x, lv), oid in self.locks.items() if x == r}
            now = sl.lock_list(self.git(r), None, *[lv for lv in want if lv])
            for lv in {None, *want}:
                oid, info = now.get(lv, (None, {}))
                if oid != want.get(lv):
                    raise Stop(f"lock on {sl.lock_name(r, lv)} is no longer this run's (now {info.get('run')}) — "
                               "another run took over")

    def develop_merges(self):
        """The engine never merges a source PR (D43): /promote's driver runs the driver-merge CLI
        for each one before the engine is launched (Alex 67/68). Here every row must be MERGED."""
        first = self.cfg["ladder"][0]
        for scope, path, row in self.rows:
            pr = self.gh.pr_view(self.rc(row["repo"])["slug"], row["pr"])
            if pr["state"] == "MERGED":
                continue
            if pr["state"] != "OPEN" or pr["baseRefName"] != first:
                raise Stop(f"{row['repo']} #{row['pr']} is {pr['state']} on {pr['baseRefName']} — fix the PR block")
            raise Stop(f"{row['repo']} #{row['pr']} is not merged into {first} — merge it with driver-merge "
                       "(promote SKILL §3) first")

    def level(self, lv):
        groups = [[r for r in self.repos() if tier_of(self.cfg, r) == t]
                  for t in sorted({tier_of(self.cfg, r) for r in self.repos()})]
        if self.spec.get("fast"):
            groups = [self.repos()]
        for g in groups:
            g = [r for r in g if lv in self.cfg["ladder"] and lv in self.rc(r)["levels"]]
            while True:
                states = [self.tick(self.unit, lv, r) for r in g]
                if all(s == "done" for s in states):
                    break
                self.sleep(self.cfg["poll_seconds"])

    def tick(self, act, *unit):
        """One step of a unit. A mutation whose answer was lost waits, then the next tick observes
        GitHub and re-checks the locks before it acts again: landed is seen, not repeated."""
        try:
            st = act(*unit)
            if st == "done":  # merged, proven, or nothing to write: the next run may write this level
                self.free(unit[-1])  # never move up still holding this level
            return st
        except sl.Busy:
            return "wait"
        except sl.Lost as e:
            own = tuple(f"{self.cfg['envs'].get(lv, lv)} {unit[-1]} #" for lv in unit[:-1])
            k = (unit, e.op, sum(x.startswith(own) for x in self.seen))  # its own new step line restarts the budget
            n = self.lost[k] = self.lost.get(k, 0) + 1
            if n > len(sl.RETRY_DELAYS):
                raise
            self.journal(event="lost", unit=unit, reason=str(e), attempt=n)
            self.sleep(sl.RETRY_DELAYS[n - 1])
            return "wait"

    def below(self, repo, lv):
        """The next level under `lv` that `repo` has, or None."""
        lad = self.cfg["ladder"]
        return next((x for x in reversed(lad[:lad.index(lv)]) if x in self.rc(repo)["levels"]), None)

    def converge(self):
        """Heal every downward edge, top first. An edge joins two neighbours among the levels a repo
        has: one without staging heals main straight into develop (11.2-r8-01). An upper level can
        advance while a lower edge heals, so passes repeat until one finds every edge closed (r5-03)."""
        edges = [(hi, self.below(r, hi), r) for hi in reversed(self.cfg["ladder"])
                 for r in self.repos() if hi in self.rc(r)["levels"]]
        edges = [e for e in edges if e[1]]
        while True:
            for top in reversed(self.cfg["ladder"]):  # repos side by side, levels in turn
                while not all([self.tick(self.heal, *e) == "done" for e in edges if e[0] == top]):
                    self.sleep(self.cfg["poll_seconds"])
            if all(self.contained(*e) for e in edges):
                return

    def contained(self, hi, lo, repo):
        g = self.git(repo)
        g.fetch()
        return g.ok("merge-base", "--is-ancestor", f"origin/{hi}", f"origin/{lo}")

    def publish(self, lv):
        """PR block cells at a level boundary: `ok <merge sha7>` or `landed`."""
        by_file = {}
        for scope, path, row in self.rows:
            sha = self.done.get((lv, row["repo"]), "landed") if hasattr(self, "done") else "landed"
            by_file.setdefault(path, []).append((row, sha))
        for path, rows in by_file.items():
            def put(text, rows=rows):
                for row, sha in rows:
                    if lv not in self.rc(row["repo"])["levels"]:
                        continue  # the repo has no such level: no cell to claim (11.1-r1-24)
                    text = sl.prblock_set(text, row["repo"], row["pr"], lv,
                                          sha if sha == "landed" else f"ok {sha[:7]}")
                return text
            sl.prblock_edit(path, put)

    # -- one unit: a repo at a level
    def unit(self, lv, repo):
        rc, run = self.rc(repo), self.run_id
        if rc.get("script"):
            return self.scripted(lv, repo)
        head = f"ship/{run}/{lv}"
        pr = self.gh.pr_find(rc["slug"], head)
        if pr and pr["state"] == "CLOSED":
            raise Stop(f"{repo} promotion PR #{pr['number']} was closed by hand")
        if pr and pr["state"] == "MERGED":  # merged before a crash recorded it: observe, don't redo
            self.emit(lv, repo, pr["number"], "merge", "ok", ref=pr["mergeCommit"])
            if not self.proven(lv, repo, pr["mergeCommit"]) and not self.claim(repo, lv):
                return self.unit(lv, repo)
            return self.after_merge(lv, repo, pr, "promote")
        g = self.git(repo)
        g.fetch()
        ll.reset()
        if not pr:
            todo = self.todo(repo, lv)
            if todo is None:
                return self.landed(lv, repo, self.unit, lv, repo)
            below = self.below(repo, lv)
            tip = [below] if self.spec.get("whole_tip") and below != self.cfg["ladder"][0] else []
            if not self.claim(repo, lv, *tip):  # a whole tip is read while no other run is part-way through it
                return self.unit(lv, repo)
            self.build(repo, lv, head, todo)
            if g.run("rev-list", "--count", f"origin/{lv}..HEAD").strip() == "0":
                # every pick was net-empty: no PR GitHub would refuse (11.1-r2-10)
                return self.landed(lv, repo, self.unit, lv, repo)
            self.check_locks()  # every remote mutation re-checks ownership first (11.1-r3-06)
            n = self.gh.pr_create(rc["slug"], lv, head, f"ship: {', '.join(self.spec['scopes'])} -> {lv} ({run})",
                                  self.pr_body(repo, lv))
            if tip:
                self.free(repo, tip)
            pr = self.gh.pr_view(rc["slug"], n)
        elif not self.claim(repo, lv):
            return self.unit(lv, repo)
        return self.drive(lv, repo, pr, "merge", "promote")

    def landed(self, lv, repo, again, *unit, since=None):
        """Nothing left to write on `lv`: "done" only once what is there is deployed. The commits may
        be another run's, still deploying (11.2-r6-01), so this waits for the level's lock, observes
        again (`again(*unit)`), and proves the newest deploying commit. `since` is the commit that
        brought the content in, when known: then any deploy from it on is proof, and it owes none
        if it did not itself deploy."""
        g = self.git(repo)
        cands = self.deploying(g, lv, repo, since)
        if not cands or any(self.proven(lv, repo, c) for c in (cands if since else cands[:1])):
            return "done"
        if not self.claim(repo, lv):
            return again(*unit)
        wf, slug = self.cd_workflow(repo, lv), self.rc(repo)["slug"]
        if since:  # commits land on `lo` without this lock (driver-merge): one that has deployed is enough
            sha = next((c for c in cands if self.gh.cd_run(slug, lv, c, wf) == "success"), cands[0])
        else:
            sha = cands[0]
            if self.gh.cd_run(slug, lv, sha, wf) is None:  # pushed under later commits: their run carried it
                over = g.run("rev-list", "--first-parent", "-n", "20", f"{sha}..origin/{lv}").split()
                sha = next((c for c in over if self.gh.cd_run(slug, lv, c, wf)), sha)
        return self.prove(lv, repo, 0, sha)

    def deploying(self, g, lv, repo, since=None):
        """First-parent commits of `lv` that trigger its CD, newest first, no older than `since`; [] when
        there is none to prove. Without `since` only the newest is returned; with it at most 20, all
        `gh run list` shows. The walk has no other cut-off: "not found yet" must never read as "none
        owed". A commit without the CD workflow did not deploy, and an older one still may have."""
        if not self.cd_workflow(repo, lv):
            return []
        tip = g.tip(f"origin/{lv}")
        key = (lv, repo, tip, since)
        if key in self._deploying:
            return self._deploying[key]
        out, wf = [], self.cd_workflow(repo, lv)
        if not since or self.deploys(g, lv, repo, f"{since}^1", since):
            for ln in g.run("rev-list", "--first-parent", "--parents", tip,
                            *([f"^{since}^1"] if since else [])).splitlines():
                c, *parents = ln.split()
                if not parents:
                    break  # the branch's root
                if c != tip and not g.run("ls-tree", c, "--", wf):
                    continue
                if self.deploys(g, lv, repo, f"{c}^1", c):
                    out.append(c)
                    if not since or len(out) == 20:
                        break
        self._deploying[key] = out
        return out

    def todo(self, repo, lv):
        """Plan rows of `repo` not yet on `lv` (None: nothing to ship), develop merge order."""
        if self.spec.get("whole_tip"):
            g = self.git(repo)
            prev = self.below(repo, lv)
            if not prev:
                raise Stop(f"{repo} has no level below {lv}: there is no whole tip to promote")
            return None if g.ok("merge-base", "--is-ancestor", f"origin/{prev}", f"origin/{lv}") else []
        rows = [u for u in self.plan["units"].get(repo, [])]
        left = [u for u in rows if landed_state(self.git(repo), u, f"origin/{lv}", self.cfg, self.plan) == "absent"]
        return left or None

    @staticmethod
    def clean(g):
        """A killed run leaves a half-op and staged files in the run's worktree (11.1-r1-27, r2-11)."""
        for op in ("cherry-pick", "merge"):
            g.run(op, "--abort", check=False)
        g.run("reset", "-q", "--hard", check=False)

    def build(self, repo, lv, head, todo):
        g = self.git(repo)
        self.clean(g)
        if g.tip(f"origin/{head}"):
            g.run("checkout", "-q", "--no-track", "-B", head, f"origin/{head}")
            todo = [u for u in todo if landed_state(g, u, "HEAD", self.cfg, self.plan) == "absent"]
        else:
            g.run("checkout", "-q", "--no-track", "-B", head, f"origin/{lv}")
        if self.spec.get("whole_tip"):
            prev = self.below(repo, lv)
            g.run("merge", "-q", "--no-ff", "-m", f"ship: {prev} -> {lv} whole tip ({self.run_id})", f"origin/{prev}")
        for u in todo:
            got = pick(g, u, lv, self.cfg, self.plan)
            self.emit(lv, repo, u["pr"], "pick", "ok" if got else "n/a", ref=u["merge"])
        self.check_locks()
        ok, err = g.push(f"HEAD:refs/heads/{head}")
        if not ok:
            raise Stop(f"push {repo} {head}: {sl.clip(err, 200)}")

    def pr_body(self, repo, lv):
        lines = [f"- #{u['pr']} {u['title']} ({u['scope']})" for u in self.plan["units"].get(repo, [])]
        return (f"/ship run {self.run_id}: {', '.join(self.spec['scopes'])} -> {lv}.\n\n" + "\n".join(lines) +
                "\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)")

    def drive(self, lv, repo, pr, step, kind, last=None):
        """An open PR into `lv`: keep it current, wait on gating checks, merge. `last()` runs right
        before the merge and refuses it by raising Stop."""
        rc, n = self.rc(repo), pr["number"]
        g = self.git(repo)
        g.fetch()
        if g.tip(f"origin/{lv}") and not g.ok("merge-base", "--is-ancestor", f"origin/{lv}", pr["headRefOid"]):
            self.check_locks()
            self.gh.update_branch(rc["slug"], n)
            tip = g.tip(f"origin/{lv}")
            self.emit(lv, repo, n, "update", "ok", ref=tip)
            # keyed by the tip: a later update (a resume, a moved level) gets its own clock, not the first one's
            return self.wait(("update", lv, repo, n, tip), f"{repo} #{n} catching up with {lv}")  # 11.1-r1-17
        judged = pr["headRefOid"]
        need = gating(self.cfg, repo, lv)
        if need is None:
            if kind == "promote" and not all(self.gh.pr_checks_green(rc["slug"], u["pr"])
                                             for u in self.plan["units"].get(repo, [])):
                raise Stop(f"{repo} {lv} has no CI (ci = \"none\") and a picked PR was not green on develop")
            self.emit(lv, repo, n, "ci", "n/a", ref=pr["headRefOid"])
        else:
            st = self.ci(lv, repo, pr, need)
            if st != "ok":
                return st
        if lv == self.cfg["ladder"][-1]:
            self.prod_gate()
        pr = self.gh.pr_view(rc["slug"], n)
        if pr["state"] == "MERGED":
            return self.after_merge(lv, repo, pr, kind)
        if pr["headRefOid"] != judged:  # pushed after CI was judged: judge the new head (11.1-r1-05)
            return "wait"
        if pr.get("mergeStateStatus") == "BEHIND":
            self.check_locks()
            self.gh.update_branch(rc["slug"], n)
            self.emit(lv, repo, n, "update", "ok", ref=pr["headRefOid"])
            return self.wait(("update", lv, repo, n, pr["headRefOid"]), f"{repo} #{n} catching up with {lv}")
        if pr.get("mergeStateStatus") == "UNKNOWN":  # GitHub still computing (11.1-r1-16)
            return self.wait(("mergeable", lv, repo, n), f"{repo} #{n} mergeability")
        if pr.get("mergeStateStatus") not in MERGE_OK:  # no --admin, ever (D64): GitHub enforces checks
            if pr.get("mergeStateStatus") == "BLOCKED" and pr.get("reviewDecision") == "REVIEW_REQUIRED":
                return self.approve(lv, repo, pr, judged)  # and freshness; the reviewer identity approves
            raise Stop(f"{repo} #{n} into {lv} is {pr.get('mergeStateStatus') or 'unreadable'} (review "
                       f"{pr.get('reviewDecision') or 'none'}) — GitHub refuses the merge and /ship never uses --admin")
        if not self.baseline(lv, repo, pr):
            return self.wait(("baseline", lv, repo, n), f"{repo} serving state before the merge")
        if lv == self.cfg["ladder"][-1]:  # the yes covers only the intent it was given (verify 11.1)
            self.intent_still(self._prod_yes)
        if last:
            last()
        self.check_locks()  # last, after the host read (11.1-r3-06)
        ok, err = self.gh.merge(rc["slug"], n, judged)
        pr = self.gh.pr_view(rc["slug"], n)  # read back: a 502 can follow a merge that landed
        if pr["state"] != "MERGED" and pr["headRefOid"] != judged:
            return "wait"  # refused by --match-head-commit: judge the new head first
        if pr["state"] != "MERGED":
            self.emit(lv, repo, n, step, "fail", ref=pr["headRefOid"])
            raise Stop(f"{repo} #{n} did not merge: {err or pr.get('mergeStateStatus')}")
        self.emit(lv, repo, n, step, "ok", ref=pr["mergeCommit"])
        return self.after_merge(lv, repo, pr, kind)

    def ci(self, lv, repo, pr, need):
        rc, n, head = self.rc(repo), pr["number"], pr["headRefOid"]
        rows = self.gh.checks(rc["slug"], n)
        by = {}
        for r in rows:
            by.setdefault(r["name"], []).append(r)
        if any(c not in by or any(r["state"] in PENDING for r in by[c]) for c in need):
            return self.wait(("ci", lv, repo, head), f"{repo} #{n} gating checks")
        bad = [r for c in need for r in by[c] if r["state"] not in GREEN]
        if not bad:
            self.emit(lv, repo, n, "ci", "ok", ref=head)
            return "ok"
        log = "\n".join(self.gh.failed_log(rc["slug"], r["run_id"]) for r in bad if r.get("run_id"))
        flake = any(re.search(s, log) for s in self.cfg["flake_signatures"])
        if flake and all(r.get("run_id") for r in bad):
            # GitHub's own attempt number per workflow run: a batch cut off half-way is still charged (11.2-r5-07)
            at = {rid: self.gh.run_attempt(rc["slug"], rid) for rid in sorted({r["run_id"] for r in bad})}
            if max(at.values()) <= 2:
                self.check_locks()
                for rid in at:
                    self.gh.rerun(rc["slug"], rid)
                self.emit(lv, repo, n, "rerun", "ok", ref=f"{head}#{max(at.values())}")
                return "wait"
        self.emit(lv, repo, n, "ci", "fail", ref=head)
        raise Red(f"{repo} #{n} gating check(s) failed: {', '.join(sorted({r['name'] for r in bad}))}"
                  + (" (flake reruns used up)" if flake else ""))

    def approve(self, lv, repo, pr, judged):
        """D64: a review-only bot identity approves /promote's PR once per judged head, then the
        merge waits for GitHub to count it. The approval is pinned to `judged` (commit_id) and the
        adapter refuses a head that moved before or while it posts (11.1-r6-01). The token is read
        here, lives only in gh's env, and is never printed; no reviewer configured is a clean STOP."""
        rc, n, head = self.rc(repo), pr["number"], judged
        if (lv, repo, n, head) not in self.approved:
            token = sl.reviewer_token(self.cfg.get("reviewer") or {}, rc["slug"])
            self.check_locks()
            ok, err = self.gh.approve(rc["slug"], n, token, head)
            if not ok:
                self.emit(lv, repo, n, "approve", "fail", ref=head)
                raise Stop(f"{repo} #{n}: the reviewer identity could not approve: {err}")
            self.approved.add((lv, repo, n, head))
            self.emit(lv, repo, n, "approve", "ok", ref=head)
        return self.wait(("approve", lv, repo, n, head), f"{repo} #{n} review approval")

    def confirmed(self, cur):
        """A `yes` already given for exactly this intent: in this process, or journaled by an
        earlier `run`/`resume` of the run. Alex, 2026-12-29: ask once, up front, and keep it, so a
        resume never waits on him again. This reverses 11.1-r1-28's in-process-only rule: a
        same-user process could forge the journal line, and the agent rule is never to write it.
        One that came by a card counts only while the run's record says how it goes out, as `resume` holds that against ship.toml."""
        if getattr(self, "_prod_yes", None) == cur:
            return True
        if not os.path.exists(self.jpath):
            return False
        for ln in open(self.jpath):
            e = json.loads(ln)
            if e.get("event") == "prod-confirm" and e.get("hash") == cur and (not e.get("card") or {"slugs", "ways", "ladder"} <= set(self.spec)):
                self._prod_yes = cur  # the merge's own re-check (intent_still) reads it
                return True
        return False

    def prod_gate(self, cur=None):
        """D42: Alex's `yes` for exactly the plan's intent, asked once per run: typed on the TTY or, with SHIP_PROD_CARD=1
        and a decision queue, pressed on its card (prod_yes.py; which of the two counts: the queue's contract, section 13). `cur` is the hash the CLI just planned (the
        up-front ask); otherwise it is re-observed here."""
        cur = cur or make_intent_hash(self.cfg, self.gh, self.spec["scopes"], self.git, self.spec)
        if cur != self.spec["hash"]:
            raise IntentChanged("plan", " — prod merge refused")
        if self.confirmed(cur):
            return
        summary = ", ".join(f"{r} {sorted(p)}" for r, p in sorted(self.plan["intent"]["prs"].items()))
        then = (self.cfg["after"].get(self.cfg["ladder"][-1]) or {}).get("script")
        summary += f"; then runs {then}" if then else ""
        card = prod_yes.start(self, cur) if self.ask is tty_ask else None
        ans = (card or self).ask(f"PROD {self.cfg['ladder'][-1]}: scopes {', '.join(self.spec['scopes'])}; PRs {summary}; "
                       f"migrations {self.plan['intent']['migrations'] or 'none'}; intent {cur[:12]}. Type yes: ")
        if ans is None:
            raise Stop("prod merge needs Alex's yes on the engine's TTY — run it in a herdr pane, not headless")
        if ans.strip() != "yes":
            if card:
                card.decline(prod_yes.NOT_NOW)
            raise Stop("prod merge declined")
        try:
            self.intent_still(cur)  # the block can change while the prompt waits
        except Exception:
            if card:
                card.decline(prod_yes.CHANGED)
            raise
        self._prod_yes = cur
        self.journal(event="prod-confirm", hash=cur, **(card.result(prod_yes.APPROVED) if card else {}))
        if card:
            card.close()

    def unlisted(self):
        """Why the list does not say all that this run brings to production, or None. Such a run gets no card."""
        listed = sorted(self.plan["intent"]["prs"])
        own = [r for r in listed if (self.cfg["repos"].get(r) or {}).get("script")]
        short = [r for r in listed if self.cfg["ladder"][-1] not in (self.cfg["repos"].get(r) or {}).get("levels", {})]
        return "--whole-tip merges whole branches, more than the list says" if self.spec.get("whole_tip") else \
            f"{', '.join(own)} goes out by its own script, which is not given the list" if own else \
            f"{', '.join(short)} has no production level, so not all of the list goes there" if short else None

    def titles(self):
        """{(repo, pr): title}, for the production card."""
        return {(row["repo"], row["pr"]): row.get("title") or "" for _, _, row in scope_rows(self.cfg, self.gh, self.spec["scopes"])}

    def after(self, lv):
        """`[after.<lv>] script`: what follows a proven level outside the ladder (Kalpa: the Padma
        footprint). Called as `<script> <repo>...`; it must be safe to repeat, since a resume after
        a failure runs it again. Its success is journalled, so a later resume does not."""
        script = after_script(self.cfg, lv)
        repos = [r for r in self.repos() if lv in self.rc(r)["levels"]]
        if not script or not repos:
            return
        env = self.cfg["envs"].get(lv, lv)
        if all(f"{env} {r} #0 after ok@{lv}" in self.seen for r in repos):
            return
        if lv == self.cfg["ladder"][-1]:
            self.prod_gate()
        rc, out, err = sl.sh([script, *repos], timeout=self.cfg["after_minutes"] * 60)
        self.journal(event="after", level=lv, rc=rc, out=sl.clip(out, -4000), err=sl.clip(err, -2000))
        for r in repos:
            self.emit(lv, r, 0, "after", "ok" if rc == 0 else "fail", ref=lv)
        if rc:
            raise Stop(f"{lv} is done, but its after script {script} exited {rc}: {sl.clip(err or out, -300)}")

    def intent_still(self, want):
        """Re-observe and re-hash the intent; anything but `want` refuses the prod mutation."""
        if make_intent_hash(self.cfg, self.gh, self.spec["scopes"], self.git, self.spec) != want:
            raise IntentChanged("yes", " — prod merge refused")

    def cd_workflow(self, repo, lv):
        """The workflow that deploys `repo` at `lv`: `[repos.X.levels.<lv>] cd_workflow` over the
        repo's own (11.1-cfix: wellmed-fe deploys each level from its own file); "none" is no CD."""
        rc = self.rc(repo)
        wf = (rc["levels"].get(lv) or {}).get("cd_workflow", rc.get("cd_workflow"))
        return None if wf in (None, "", "none") else wf

    def deploys(self, g, lv, repo, a, b):
        """Does merging a..b into `lv` trigger CD (the workflow's push filters, D41)? Fail-closed
        past push (11.1-efix item 2): a `workflow_run` trigger not provably excluded for `lv`, an
        `on:` shape not read, or any event that may fire on a merge is a deploy — "no" only when
        the workflow provably does not fire. A tree-equal merge stays "no", as it is for push."""
        wf = self.cd_workflow(repo, lv)
        if not wf:
            return False
        p = g.run("show", f"{b}:{wf}", check=False)
        if p.returncode:  # configured but unreadable is never "no deploy" (11.1-r1-10)
            raise Stop(f"{repo}: cd_workflow {wf} is not readable at {b[:10]} — fix ship.toml (ship.py init)")
        files = changed(g, a, b)
        if sl.deploy_expected(sl.cd_filters(p.stdout), lv, files):
            return True
        if not files:
            return False
        ev = on_events(p.stdout)
        if ev is None:
            return True
        return ("workflow_run" in ev and workflow_run_fires(p.stdout, lv)) or bool(ev - QUIET_EVENTS)

    def baseline(self, lv, repo, pr):
        """D58: read the serving state just before a deploying merge; a mid-swap host waits."""
        g = self.git(repo)
        if not self.deploys(g, lv, repo, f"origin/{lv}", pr["headRefOid"]):
            return True
        target = sl.deploy_target(self.cfg, repo, lv)
        if sl.workflow_proof(self.cfg, repo):
            return True  # no host: nothing serving to read, before or after
        obs = self.host.serving(self.cfg["envs"].get(lv, lv), target)
        self.journal(event="baseline", repo=repo, level=lv, pr=pr["number"], obs=obs)
        return bool(obs and obs.get("flock"))

    def after_merge(self, lv, repo, pr, kind):
        """CD wait + deploy proof for a merge into `lv` (D41/D45/D58)."""
        n, sha = pr["number"], pr["mergeCommit"]
        self.done = getattr(self, "done", {})
        if kind == "promote":
            self.done[(lv, repo)] = sha
        if self.proven(lv, repo, sha):
            return "done"
        g = self.git(repo)
        g.fetch()
        merged, sha = sha, self.pushed_by(g, lv, sha)  # events keep GitHub's sha, which proven() is asked for
        if not self.deploys(g, lv, repo, f"{sha}^1", sha):
            self.emit(lv, repo, n, "deploy", "n/a", ref=merged)
            return "done"
        return self.prove(lv, repo, n, sha, merged)

    def prove(self, lv, repo, n, sha, merged=None):
        """"done" once the CD run of `sha` on `lv` succeeded and the level serves it; #0 is no PR of this run.
        Events carry `merged` (GitHub's merge sha) when the push that deployed it was another commit's."""
        merged = merged or sha
        if self.proven(lv, repo, sha):
            return "done"
        rc, g, wf = self.rc(repo), self.git(repo), self.cd_workflow(repo, lv)
        st, proof = self.gh.cd_run(rc["slug"], lv, sha, wf), sha
        if st in (None, "pending"):
            return self.wait(("cd", lv, repo, sha), f"{repo} CD for {sha[:8]}")
        if st == "cancelled":  # a later push's run cancelled it; that run deployed `sha` too
            later = self.carried(g, rc["slug"], lv, sha, wf)
            if later == "pending":
                return self.wait(("cd", lv, repo, sha), f"{repo} CD for {sha[:8]} (cancelled; a later run carries it)")
            if later:
                self.journal(event="cd-carried", repo=repo, level=lv, sha=sha, by=later)
                st, proof = "success", later
        self.emit(lv, repo, n, "cd", "ok" if st == "success" else "fail", ref=merged)
        if st == "cancelled":
            raise Stop(f"{repo} {lv} CD failed for {sha[:8]}: cancelled, and no later run on {lv} succeeded")
        if st != "success":
            raise Stop(f"{repo} {lv} CD failed for {sha[:8]}")
        t = sl.deploy_target(self.cfg, repo, lv)
        if sl.workflow_proof(self.cfg, repo):
            self.journal(event="proof", repo=repo, level=lv, sha=sha,
                         why=f'proof = "workflow": {os.path.basename(wf)} succeeded for {proof[:8]}, no host read')
            self.emit(lv, repo, n, "deploy", "ok", ref=merged)
            return "done"
        nginx = t.get("serve_port") is None
        obs = self.host.serving(self.cfg["envs"].get(lv, lv), t)
        ok, why, code = sl.judge_proof(obs, proof, rc.get("migrates", False), nginx=nginx)
        if not ok and code == "image":
            later = self.superseded(g, obs, proof)
            if later:
                ok, why, code = sl.judge_proof(obs, later, rc.get("migrates", False), nginx=nginx)
                why = f"superseded by {later[:8]}: {why}"
        if not ok and code == "record":  # D65: no wait makes a missing completion record appear
            self.emit(lv, repo, n, "deploy", "fail", ref=merged)
            raise Stop(f"{repo} {lv} deploy not proven: {why}")
        if not ok:  # every other gap waits to its deadline, then STOPs (11.1-r1-09)
            try:
                return self.wait(("deploy", lv, repo, sha), f"{repo} {lv} deploy proof ({why})")
            except Stop:
                self.emit(lv, repo, n, "deploy", "fail", ref=merged)
                raise Stop(f"{repo} {lv} deploy not proven within {self.cfg['max_wait_minutes']} min: {why}") from None
        self.journal(event="proof", repo=repo, level=lv, sha=sha, why=why)
        self.emit(lv, repo, n, "deploy", "ok", ref=merged)
        return "done"

    @staticmethod
    def pushed_by(g, lv, sha):
        """The commit whose push brought `sha` to `lv`: `sha` itself when it is on the level's
        first-parent line. A PR whose commits landed inside another PR reads MERGED at an inner
        commit, which no push ever carried and so no CD run names (246+250: consultation #443
        inside #448 waited out its 90 min); its deploy is the outer merge's."""
        for c in g.run("rev-list", "--first-parent", "--reverse", f"{sha}..origin/{lv}").split():
            if g.ok("merge-base", "--is-ancestor", sha, c):
                return sha if g.tip(f"{c}^1") == sha else c
        return sha

    @staticmethod
    def superseded(g, obs, sha):
        """The later commit every upstream serves when it descends from `sha` (a deploy that
        followed this one), else None."""
        served = {x for u in (obs or {}).get("upstreams") or [] for x in sl.served_of(u) or [("", None)]}
        if len(served) != 1:
            return None
        h = served.pop()[1]  # the tag_proves rule (11.2 items 2-3): image tag or health commit
        c = g.tip(h) if h else None
        if c and not c.startswith(h):
            return None
        return c if c and c != sha and g.ok("merge-base", "--is-ancestor", sha, c) else None

    def carried(self, g, slug, lv, sha, wf):
        """For `sha` whose CD run on `lv` was cancelled: the newest later first-parent commit of `lv`
        whose run succeeded (it deployed `sha` with it), "pending" while a later run is still going,
        else None. A cancelled run is a later push taking its place, not a failed deploy."""
        pending = False
        for c in g.run("rev-list", "--first-parent", "-n", "20", f"{sha}..origin/{lv}").split():
            st = self.gh.cd_run(slug, lv, c, wf)
            if st == "success":
                return c
            pending = pending or st == "pending"
        return "pending" if pending else None

    def heal(self, hi, lo, repo):
        """One downward edge: `merge -X ours origin/hi` into lo via a PR, hotfixes contained. Done only
        when `hi`'s tip as fetched now is contained in `lo` and that deploy is proven (D55): `hi` can
        advance while a heal lands or the run is stopped, and then the next round heals the rest
        (11.2-r5-03, r6-02). Round 2 on have a numbered branch, since a merged PR keeps its head."""
        rc, rnd = self.rc(repo), 1
        while True:
            name = f"{hi}-{lo}" + (f"-{rnd}" if rnd > 1 else "")
            head = f"ship/{self.run_id}/heal-{name}"
            pr = self.gh.pr_find(rc["slug"], head)
            if not pr or pr["state"] != "MERGED":
                break
            self.emit(lo, repo, pr["number"], "backmerge", "ok", ref=pr["mergeCommit"])
            if not self.proven(lo, repo, pr["mergeCommit"]):
                if not self.claim(repo, lo):
                    return self.heal(hi, lo, repo)
                st = self.after_merge(lo, repo, pr, "heal")
                if st != "done":
                    return st
            rnd += 1
        if pr and pr["state"] == "CLOSED":
            raise Stop(f"{repo} heal PR #{pr['number']} was closed by hand")
        g = self.git(repo)
        g.fetch()
        ll.reset()
        if not pr:
            top = g.tip(f"origin/{hi}")  # pinned: another run may move the shared ref while this one judges
            if g.ok("merge-base", "--is-ancestor", top, f"origin/{lo}"):
                by = self.brought(g, top, lo)  # another run's heal, or this one's: its deploy is owed (D55)
                return self.landed(lo, repo, self.heal, hi, lo, repo, since=by) if by else "done"
            if not self.claim(repo, lo):
                return self.heal(hi, lo, repo)
            self.clean(g)
            down = self.gh.pr_find(rc["slug"], f"ship/{self.run_id}/down-{name}")
            if down:  # an earlier tick or run opened it: carry it before the heal is judged again
                self.fresh(g, hi, lo, repo, down)
                st = self.downpick(hi, lo, repo, down)
                if st != "done":
                    return st
            g.run("checkout", "-q", "--no-track", "-B", head, f"origin/{head}" if g.tip(f"origin/{head}") else f"origin/{lo}")
            lost = self.heal_merge(g, hi, top, lo, repo)
            if lost and down:
                raise Stop(f"{repo}: {lost_reason(g, lost)} even after down-pick #{down['number']} — merge that "
                           "edge by hand, then resume")
            if lost:
                return self.downpick(hi, lo, repo, self.open_downpick(g, hi, top, lo, repo, lost, name))
            self.check_locks()
            ok, err = g.push(f"HEAD:refs/heads/{head}")
            if not ok:
                raise Stop(f"push {repo} {head}: {sl.clip(err, 200)}")
            self.check_locks()
            n = self.gh.pr_create(rc["slug"], lo, head, f"ship: heal {hi} into {lo} ({self.run_id})",
                                  f"/ship run {self.run_id}: `merge -X ours {hi}` into {lo}; hotfix edits checked "
                                  "on the result tree.\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)")
            pr = self.gh.pr_view(rc["slug"], n)
        elif not self.claim(repo, lo):
            return self.heal(hi, lo, repo)
        st = self.drive(lo, repo, pr, "backmerge", "heal")
        return self.heal(hi, lo, repo) if st == "done" else st  # merged and proven: observe `hi` again

    @staticmethod
    def brought(g, top, lo):
        """The commit on `lo`'s own line that merged `top` in; None when `top` is on that line itself."""
        line = g.run("rev-list", "--first-parent", "--reverse", f"origin/{lo}", f"^{top}").split()
        # first-parent history can leave `top` by a side: the first commit there that contains it
        lo_i, hi_i = 0, len(line)
        while lo_i < hi_i:  # containment never ends once begun, so it can be bisected
            mid = (lo_i + hi_i) // 2
            lo_i, hi_i = (lo_i, mid) if g.ok("merge-base", "--is-ancestor", top, line[mid]) else (mid + 1, hi_i)
        c = line[lo_i] if lo_i < len(line) else None
        return None if c and g.ok("merge-base", "--is-ancestor", top, f"{c}^1") else c

    def heal_merge(self, g, hi, top, lo, repo):
        """Merge `hi` at `top` into HEAD with -X ours; the hotfixes that merge would drop (contain)."""
        if not g.ok("merge-base", "--is-ancestor", top, "HEAD"):
            p = g.run("merge", "-q", "--no-ff", "-X", "ours", "-m", f"ship: heal {hi} into {lo} ({self.run_id})",
                      top, check=False)
            if p.returncode:
                g.run("merge", "--abort", check=False)
                raise Stop(f"{repo} heal {hi} -> {lo} does not merge even with -X ours: "
                           f"{sl.clip(p.stdout + p.stderr, 200)}")
        return contain(g, f"origin/{lo}", top, g.tip("HEAD"), f"origin/{self.cfg['ladder'][0]}")

    def open_downpick(self, g, hi, high, lo, repo, lost, name):
        """The PR that cherry-picks the hotfixes the heal would drop onto `lo` (11.2-fix2 item 1).
        First the lost commits alone, then with the other hotfixes on their files (a hotfix amended
        or partly reverted later needs its neighbours). A set is taken only when it picks cleanly,
        brings back nothing `hi` has since dropped, and makes the heal lossless; else STOP. A branch
        already pushed (killed before its PR existed) is built on, so a later hotfix joins it."""
        rc, head = self.rc(repo), f"ship/{self.run_id}/down-{name}"
        low, first = f"origin/{lo}", f"origin/{self.cfg['ladder'][0]}"
        base, why = f"origin/{head}" if g.tip(f"origin/{head}") else low, []
        for shas in down_sets(g, low, high, first, [c for c, _ in lost]):
            g.run("checkout", "-q", "--no-track", "-B", head, base)
            bad = down_pick(g, shas, low, high)
            if not bad:
                tip = g.tip("HEAD")
                g.run("checkout", "-q", "--detach", "HEAD")
                left = self.heal_merge(g, hi, high, lo, repo)
                if not left:
                    break
                bad = f"still leaves {left[0][0][:10]} dropped"
            why += [bad] if bad not in why else []
        else:
            raise Stop(f"{repo}: {lost_reason(g, lost)}, and its down-pick onto {lo} {'; with its neighbours: '.join(why)}"
                       " — merge that edge by hand, then resume")
        if tip != g.tip(base) or base == low:
            self.journal(event="downpick", repo=repo, level=lo, source=hi, commits=shas, head=tip)
            self.check_locks()
            ok, err = g.push(f"{tip}:refs/heads/{head}")
            if not ok:
                raise Stop(f"push {repo} {head}: {sl.clip(err, 200)}")
            g.fetch()
        self.check_locks()
        n = self.gh.pr_create(rc["slug"], lo, head, f"ship: down-pick {hi} hotfixes into {lo} ({self.run_id})",
                              f"/ship run {self.run_id}: hotfixes on {hi} that `merge -X ours` into {lo} would drop.\n\n"
                              + "\n".join(f"- {x}" for x in carried(g, f"{low}..origin/{head}")) +
                              "\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)")
        return self.gh.pr_view(rc["slug"], n)

    @staticmethod
    def fresh(g, hi, lo, repo, pr):
        """STOP when `hi` has dropped a hotfix since down-pick `pr` was built (11.2-r5-02). `hi` moves
        without our locks (a revert merged on GitHub), so this is judged when the PR is found, right
        before its merge, and once merged too: the heal would keep the edit and call it contained."""
        low, high = f"origin/{lo}", f"origin/{hi}"
        if pr["state"] == "OPEN":
            back = resurrects(g, pr["headRefOid"], low, high)
            if back:
                raise Stop(f"{repo}: down-pick #{pr['number']} is stale: it would {back} — close it, merge that "
                           "edge by hand, then resume")
        elif pr["state"] == "MERGED":
            back = resurrects(g, pr["mergeCommit"], f"{pr['mergeCommit']}^1", high, now=low)
            if back:
                raise Stop(f"{repo}: down-pick #{pr['number']} merged into {lo}, but {hi} has changed since: it did "
                           f"{back} — revert that on {lo} by hand, then resume")

    def downpick(self, hi, lo, repo, pr):
        """Carry a down-pick PR like any other; "done" once it is merged and its deploy proven.
        `lo` is always below the top level, so this never merges to main."""
        n = pr["number"]
        if pr["state"] == "CLOSED":
            raise Stop(f"{repo} down-pick PR #{n} was closed by hand")
        if pr["state"] == "MERGED":
            self.emit(lo, repo, n, "downpick", "ok", ref=pr["mergeCommit"])
            return self.after_merge(lo, repo, pr, "heal")
        def last():
            g = self.git(repo)
            g.fetch()
            self.fresh(g, hi, lo, repo, pr)
        try:
            st = self.drive(lo, repo, pr, "downpick", "heal", last)
        except Red as e:
            rows = carried(self.git(repo), f"origin/{lo}..{pr['headRefOid']}")
            raise Stop(f"{e} — down-pick from {hi} of {'; '.join(rows)}") from None
        return "wait" if st == "done" else st  # merged: the next tick re-runs the heal on the new tip

    def scripted(self, lv, repo):
        """A repo with its own promotion (pmg-chatwoot, D27): run its script, report one line."""
        key = f"{self.cfg['envs'].get(lv, lv)} {repo} #0 script ok@{lv}"
        if key in self.seen:
            return "done"
        if lv not in ("staging", "main"):  # the script has no develop leg: source PRs reach develop by driver-merge
            return "done"
        lad = self.cfg["ladder"]  # what the script writes on its way to `lv` is its own business: hold it all
        self.claim(repo, *[x for x in lad[:lad.index(lv) + 1] if x in self.rc(repo)["levels"]])
        if lv == lad[-1]:  # a script's prod promotion is a prod merge (11.1-r1-02)
            self.prod_gate()  # rechecks after the yes, right before the script runs
        self.check_locks()
        rc, out, err = sl.sh([os.path.expanduser(self.rc(repo)["script"]), "--to", lv], timeout=7200)
        self.journal(event="script", repo=repo, level=lv, rc=rc, out=sl.clip(out, -4000), err=sl.clip(err, -2000))
        self.emit(lv, repo, 0, "script", "ok" if rc == 0 else "fail", ref=lv)
        if rc:
            raise Stop(f"{repo} {self.rc(repo)['script']} {lv} exited {rc}: {sl.clip(err or out, -200)}")
        return "done"


# ---------------------------------------------------------------- git decisions


def written_levels(cfg, to):
    """The levels a run to `to` can write: promotions up to it, and heals into every level below the top."""
    lad = cfg["ladder"]
    return lad[:max(lad.index(to) + 1, len(lad) - 1)]


LOCKFILES = {"go.sum", "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "bun.lock", "bun.lockb",
             "composer.lock", "Cargo.lock", "poetry.lock", "uv.lock", "Gemfile.lock"}


def is_lockfile(path):
    return os.path.basename(path) in LOCKFILES


def landed_state(g, u, target, cfg=None, plan=None):
    """D53: 'landed' when M is an ancestor of target, or a `-x` pick of it is on target, or
    every significant edit of M^1..M is in target's tree; 'absent' when none is; a partial
    match STOPs. Never arrival()'s majority rule. Another change on target can share an edit
    by coincidence. A lockfile line (a go.sum hash is the same in every PR that pulls the
    dependency; WellMed 247 #418: 1 of 2458 "kept") decides only when the change has nothing else.
    A punctuation-only line (a bare `}`; WellMed 246 #1200: 2 of 180 "kept") or a go.mod
    requirement (the same in every PR that bumps the dependency; #1185: 5 of 3151) is no sign of a
    landing while a real edit is missing, but a missing one still counts: real edits on target
    without their `}` are a partial landing, not a landed one. A partial
    match whose files an unlisted develop PR touched first names that PR (2026-12-23: satu-sehat
    #124 read "partly on staging" when it needed scope 246's unpromoted commits)."""
    m = u["merge"]
    if g.ok("merge-base", "--is-ancestor", m, target):
        return "landed"
    if g.run("log", target, "-F", f"--grep=cherry picked from commit {m}", "--format=%H", "-n1"):
        return "landed"
    ke = ll.kept_edits(g.path, f"{m}^1", m, target)
    if ke is None:  # a git failure is never "absent" (11.1-r1-06)
        raise Stop(f"#{u['pr']} ({m[:10]}): its edits could not be read against {target} (git failed)")
    # Lockfile edits decide only when the change has nothing else (docstring).
    src = tuple({e for e in s if not is_lockfile(e[0])} for s in ke)
    if src[0] or src[1]:
        ke = src
    if not ke[0]:
        return "absent"  # none kept, or no edit to prove: picking it is the safe side
    if not ke[1]:
        return "landed"
    # An edit the target's side already held where the two lines parted cannot be this PR landing
    # (2026-12-25: satu-sehat #124 removes lines of #123, which staging never had: 19 of 5021).
    mb = g.run("merge-base", f"{m}^1", target)
    before = ll.kept_edits(g.path, f"{m}^1", m, mb)
    if before is None:
        raise Stop(f"#{u['pr']} ({m[:10]}): its edits could not be read against {mb[:10]} (git failed)")
    shared = ll.shared_edits(g.path, f"{m}^1", m)
    if shared is None:
        raise Stop(f"#{u['pr']} ({m[:10]}): its edits could not be read (git failed)")
    new = ke[0] - before[0]
    # nothing kept but lines any change can share, and a real edit missing: not this PR (docstring)
    if not new or (new <= shared and ke[1] - shared):
        return "absent"
    part = f"{len(ke[0])} of {len(ke[0]) + len(ke[1])} edits"
    pre = prereq_of(g, u, target, files_of(g, m), cfg, plan) if cfg else None
    # adding that scope does not clear this STOP: every PR is judged against the target first (11.2-r7-01)
    raise Stop(f"#{u['pr']} ({m[:10]}) is partly on {target}: {part} — a partial or reverted landing; resolve by hand"
               + (f" ({pre[0]}{', scope ' + pre[1] if pre[1] else ''})" if pre else ""))


def pick(g, u, lv, cfg, plan):
    """One `cherry-pick -m 1 --no-commit` of the PR's merge commit + a composed message (D36).
    True, or False when HEAD already holds it. A conflict is a STOP, never retried another way: only a
    person can say what a resolution kept (11.2-r13-01)."""
    m = u["merge"]
    parents = g.run("rev-list", "--parents", "-n1", m).split()[1:]
    p = g.run("cherry-pick", "--no-commit", *(["-m", "1"] if len(parents) > 1 else []), m, check=False)
    if p.returncode:
        files = changed(g, "--diff-filter=U")
        g.run("reset", "-q", "--hard", "HEAD")
        g.run("cherry-pick", "--quit", check=False)
        raise Stop(prereq_reason(g, u, lv, files, cfg, plan, "-x -m 1" if len(parents) > 1 else "-x"))
    if g.ok("diff", "--cached", "--quiet"):
        return False
    subs = (g.run("log", "--no-merges", "--format=%s", f"{m}^1..{m}^2").splitlines() if len(parents) > 1
            else [g.run("log", "-1", "--format=%s", m)])
    msg = (f"{u['title']} (#{u['pr']})\n\nPR commits:\n" + "\n".join(f"- {s}" for s in reversed(subs)) +
           f"\n\n(cherry picked from commit {m})\n")
    g.run("commit", "-q", "--no-verify", "--author", g.run("log", "-1", "--format=%an <%ae>", m), "-m", msg)
    return True


def cherry(g, c, *opts):
    """`cherry-pick -x` of c as a commit on HEAD: True, or False when HEAD already holds it. A
    conflict returns its text naming the files, HEAD and tree as they were."""
    p = g.run("-c", "core.hooksPath=/dev/null", "cherry-pick", "-x", *opts, c, check=False)
    if not p.returncode:
        return True
    files = changed(g, "--diff-filter=U")
    if not files and g.ok("diff", "--quiet", "HEAD"):
        g.run("cherry-pick", "--skip")
        return False
    g.run("cherry-pick", "--abort", check=False)
    g.run("reset", "-q", "--hard")
    return ", ".join(files) or sl.clip(p.stderr, 160)


def prereq_of(g, u, base, files, cfg, plan):
    """(`possible prerequisite #N (<subject>) from develop, not in this run`, its scope or None) for the
    latest unlisted develop PR in base..M^1 touching `files`, or None. Possible: sharing a file does
    not prove the PR is needed."""
    files = {f for f in files if f}
    if not files:
        return None
    listed = {x["merge"] for xs in plan["units"].values() for x in xs}
    # One log of the whole range, each commit against its first parent. No pathspec: `log -- <files>`
    # hides a PR merge that is TREESAME to its feature side. No cut-off: the PR may be old (11.2-r7-04).
    log = g.run("log", "--first-parent", "--diff-merges=first-parent", "--name-only", "--format=%x00%H %s",
                f"{base}..{u['merge']}^1")
    for entry in log.split("\0")[1:]:
        top, *names = entry.split("\n")
        sha, subj = top.split(" ", 1)
        if sha in listed or not files & set(names):
            continue
        num = sl.PR_MERGE.search(subj)
        return (f"possible prerequisite {'#' + num.group(1) if num else sha[:10]} ({subj[:60]}) from "
                f"{cfg['ladder'][0]}, not in this run", find_scope(cfg, u["repo"], num.group(1)) if num else None)
    return None


def prereq_reason(g, u, lv, files, cfg, plan, opts):
    """A failed pick: the PR, the level, the conflicting files, the unlisted develop PR it may need
    (prerequisite closure), and the manual way out: a pick on `lv` whose -x line reads as landed."""
    named = ", ".join(files[:4]) + (f" and {len(files) - 4} more" if len(files) > 4 else "")
    why = f"#{u['pr']} does not pick cleanly onto {lv} ({named or 'no file named'})"
    hand = (f"resolve by hand: on a branch off {lv}, `git cherry-pick {opts} {u['merge']}`, fix the conflicts, "
            f"and merge it into {lv} by PR with its `cherry picked from` line kept")
    pre = prereq_of(g, u, "HEAD", files, cfg, plan)
    if pre:
        return f"{why}: {pre[0]} — add {'scope ' + pre[1] if pre[1] else 'its scope'} to the run, or {hand}"
    return f"{why} — {hand}"


def find_scope(cfg, repo, num):
    """The scope whose PR block lists `repo` #num: a PR number alone repeats across repos (11.2-r7-02)."""
    for p in sorted(glob.glob(os.path.join(cfg["_docs"], cfg["plans"], "*", "progress.md"))):
        parsed = sl.prblock_parse(open(p).read())
        if parsed and any(r["repo"] == repo and r["pr"] == int(num) for r in parsed[1]):
            return os.path.basename(os.path.dirname(p))
    return None


def subject(g, c):
    return g.run("log", "-1", "--format=%s", c)[:60]


def changed(g, *args):
    """The paths of a `git diff`, each as it is: names may hold spaces, and without -z git quotes some."""
    return [f for f in g.run("diff", "--name-only", "-z", *args, raw=True).split("\0") if f]


def files_of(g, c):
    return changed(g, f"{c}^1", c)


def lost_reason(g, lost):
    c, n = lost[0]
    more = f" (and {len(lost) - 1} more)" if len(lost) > 1 else ""
    return f"heal would drop hotfix {c[:10]} ({subject(g, c)}): {n} edit(s) lost under -X ours{more}"


def carried(g, rng):
    """`<source sha10> (<subject>): <files>` for each `-x` pick in `rng`, oldest first."""
    out = []
    for c in g.run("rev-list", "--reverse", "--no-merges", rng).split():
        src = sl.PICKED.findall(g.run("log", "-1", "--format=%B", c))
        if src:
            out.append(f"{src[-1][:10]} ({subject(g, c)}): {', '.join(files_of(g, c))}")
    return out


def down_sets(g, lower, higher, first, lost):
    """The commit sets a down-pick tries, oldest commit first: the lost ones, then those plus
    every other hotfix on `higher` touching their files. A commit that a lost merge's own
    `-m 1` pick already brings is left out, so nothing is picked twice; so is an original whose
    pick is on `higher` too (an upper edge's down-pick): the pick, made to fit there, stands in."""
    order = g.run("rev-list", "--reverse", "--topo-order", f"{lower}..{higher}").split()
    stand = {src: c for c in order for src in sl.PICKED.findall(g.run("log", "-1", "--format=%B", c))}

    def last(c):
        while c in stand:
            c = stand[c]
        return c
    files = {f for c in lost for f in files_of(g, c)}
    wide = set(lost) | {c for c in hotfixes(g, lower, higher, first) if files & set(files_of(g, c))}
    within = {x for c in lost if g.ok("rev-parse", "-q", "--verify", f"{c}^2")
              for x in g.run("rev-list", f"{c}^1..{c}^2").split()}
    sets = [[c for c in order if c in s and c not in within] for s in ({last(c) for c in lost}, set(map(last, wide)))]
    return sets[:1] if sets[0] == sets[1] else sets


def down_pick(g, shas, lower, higher):
    """`cherry-pick -x` each commit onto HEAD (merges `-m 1`), one already there skipped (by its
    trailer, or an empty pick). None when
    the result holds; else why not: a conflict (commit and files), or an edit `higher` no longer
    has and `lower` never had, which the heal would then keep forever."""
    there = set(sl.PICKED.findall(g.run("log", "--format=%B", f"{lower}..HEAD")))
    for c in shas:
        if c in there:
            continue
        got = cherry(g, c, *(["-m", "1"] if g.ok("rev-parse", "-q", "--verify", f"{c}^2") else []))
        if isinstance(got, str):
            return f"conflicts in {got} (picking {c[:10]}, {subject(g, c)})"
    back = resurrects(g, g.tip("HEAD"), lower, higher)
    return f"would {back}" if back else None


def resurrects(g, tip, lower, higher, now=None):
    """What the picks in lower..tip would bring back onto `lower` though `higher` no longer has it, or
    None. Judged on what the branch holds, so picks an earlier run pushed count too. `now`: the tree
    that must still hold the edit, when that is not `tip` (picks merged a while ago)."""
    now = g.run("rev-parse", "--verify", f"{now or tip}^{{commit}}")
    tip, lower, higher = (g.run("rev-parse", "--verify", f"{x}^{{commit}}") for x in (tip, lower, higher))
    # by sha: landed_lib may cache by the name it is given
    picked = [sl.PICKED.findall(g.run("log", "-1", "--format=%B", x))
              for x in g.run("rev-list", "--reverse", "--no-merges", f"{lower}..{tip}").split()]
    for c in dict.fromkeys(src[-1] for src in picked if src):
        got, hi, lo = (ll.kept_edits(g.path, f"{c}^1", c, x) for x in (now, higher, lower))
        if got is None or hi is None or lo is None:
            raise Stop(f"hotfix {c[:10]}: its edits could not be read against the down-pick (git failed)")
        back = got[0] - hi[0] - lo[0]
        if back:
            return (f"bring back {len(back)} edit(s) of {c[:10]} in {', '.join(files_of(g, c))} "
                    f"that the level above dropped")
    return None


def hotfixes(g, lower, higher, first):
    """Non-merge commits in lower..higher, except `-x` picks of a commit on `first`: the ladder
    carries those (11.1-r1-29: only then)."""
    out = []
    for c in g.run("rev-list", "--no-merges", f"{lower}..{higher}").split():
        src = sl.PICKED.search(g.run("log", "-1", "--format=%B", c))
        if not (src and g.ok("merge-base", "--is-ancestor", src.group(1), first)):
            out.append(c)
    return out


def contain(g, lower, higher, result, first):
    """D37/D54: every hotfix edit on `higher` not on `lower` survives in `result`'s tree: the
    hotfixes that do not, as [(commit, edits lost)]; STOPs when that cannot be judged.
    Hotfixes: non-merge commits in lower..higher, except `-x` picks of a commit on `first` (the
    ladder's first level, whose flow carries it), plus each merge's
    own resolution (its tree against git's automatic merge of its parents). Edits the higher
    tip itself no longer holds (a later revert) are not required."""
    bases = g.run("merge-base", "--all", lower, higher).split()
    if len(bases) != 1:  # criss-cross: which base's edits are "already there" is ambiguous (11.1-r2-12)
        raise Stop(f"heal {higher} -> {lower}: {len(bases)} merge bases (criss-cross history) — containment "
                   "cannot be judged; heal by hand")
    base = bases[0]
    lost = [(c, _check(g, f"{c}^", c, higher, result, c, base)) for c in hotfixes(g, lower, higher, first)]
    for mc in g.run("rev-list", "--merges", f"{lower}..{higher}").split():
        # rc 1 = the parents conflict: the tree carries marker blobs and the merge's resolution
        # is judged against it, i.e. owed in full. Anything else (rc > 1, no tree — git < 2.38
        # has no --write-tree) is unreadable and STOPs, never a skipped check (11.1-r1-06).
        p = g.run("merge-tree", "--write-tree", f"{mc}^1", f"{mc}^2", check=False)
        auto = p.stdout.split()[0] if p.returncode in (0, 1) and p.stdout.split() else None
        if not auto:
            raise Stop(f"git merge-tree --write-tree failed on {mc[:10]} (needs git >= 2.38): "
                       f"{sl.clip(p.stderr or p.stdout, 160)}")
        lost.append((mc, _check(g, auto, mc, higher, result, mc, base)))
    return [(c, n) for c, n in lost if n]


def _check(g, a, b, higher, result, c, base):
    """How many edits are lost in `result`, yet still on `higher` and not already on `base` (the edge's merge base):
    a reverted hotfix (gone from higher) or a revert restoring base content owes nothing."""
    ke = ll.kept_edits(g.path, a, b, result)
    if ke is None:  # git failed: containment unproven is a STOP, not a pass (11.1-r1-06)
        raise Stop(f"hotfix {c[:10]}: its edits could not be read against the heal result (git failed)")
    if not ke[1]:
        return 0
    hk = ll.kept_edits(g.path, a, b, higher)
    bk = ll.kept_edits(g.path, a, b, base)
    if hk is None or bk is None:
        raise Stop(f"hotfix {c[:10]}: its edits could not be read against {higher} / the merge base (git failed)")
    return len(ke[1] - hk[1] - bk[0])


def go_requires(text, prefix):
    out = {}
    for m in re.finditer(r"^\s*(?:require\s+)?(\S+)\s+(v[^\s/]+)", text, re.M):
        if prefix and m.group(1).startswith(prefix):
            out[m.group(1)] = m.group(2)
    return out


# ---------------------------------------------------------------- plan


def make_intent_hash(cfg, gh, scopes, gitf, spec):
    rows = scope_rows(cfg, gh, scopes)
    return sl.intent_hash(intent_of(cfg, spec, rows, [m for m in spec.get("migrations", [])
                                                      if m.split(":")[0] in {r["repo"] for _, _, r in rows}]))


def make_plan(cfg, gh, spec, rows, gitf, out=None):
    """Resolve PR merge commits, validate tiers against go.mod, run the guards, and per level
    and repo list the picks; trial-pick them on a scratch branch (prerequisite closure)."""
    say = out or (lambda s: None)
    first = cfg["ladder"][0]
    units, pending, migrations = {}, [], set()
    for scope, path, row in rows:
        rc = cfg["repos"][row["repo"]]
        pr = gh.pr_view(rc["slug"], row["pr"])
        if pr["state"] != "MERGED":
            pending.append(row)
            continue
        if pr["baseRefName"] != first:
            raise Stop(f"{row['repo']} #{row['pr']} merged into {pr['baseRefName']}, not {first}")
        u = {"repo": row["repo"], "pr": row["pr"], "merge": pr["mergeCommit"], "scope": scope, "title": row["title"] or pr.get("title", "")}
        units.setdefault(row["repo"], []).append(u)
    repos = sorted({r["repo"] for _, _, r in rows}, key=lambda r: (tier_of(cfg, r), r))
    for r in repos:
        g = gitf(r)
        g.fetch()
        order = g.run("rev-list", "--first-parent", f"origin/{first}").split()
        pos = {s: i for i, s in enumerate(order)}
        for u in units.get(r, []):
            if u["merge"] not in pos:
                raise Stop(f"{r} #{u['pr']}: merge commit {u['merge'][:10]} is not on {first}'s first-parent line")
            for f in changed(g, f"{u['merge']}^1", u["merge"]):
                if sl.MIGRATION.search(f):
                    migrations.add(f"{r}:{f}")
        units.get(r, []).sort(key=lambda u: -pos[u["merge"]])
    check_tiers(cfg, repos, gitf)
    intent = intent_of(cfg, spec, rows, sorted(migrations))
    plan = {"units": units, "pending": pending, "intent": intent, "hash": sl.intent_hash(intent), "repos": repos}
    levels = cfg["ladder"][1:cfg["ladder"].index(spec["to"]) + 1]
    for lv in levels:
        after_script(cfg, lv)
    for r in repos:
        # heals write below the target too; a repo may lack a level (11.1-r2-08)
        for lv in (x for x in written_levels(cfg, spec["to"]) if x in cfg["repos"][r]["levels"]):
            locked, why = rules_lib.branch_locked(gh.gh, cfg["repos"][r]["slug"], lv)
            if locked is None:  # unreadable is never "not locked" (11.1-r1-01)
                raise Stop(f"{r} {lv}: lock state unreadable ({why}) — fix gh access, then re-plan")
            if locked:
                raise Stop(f"{r}: branch {lv} is locked — unlock it on GitHub first")
        writes = [None, *written_levels(cfg, spec["to"])]
        for lv, (_, info) in sl.lock_list(gitf(r)).items():
            if lv in writes and info.get("run") != spec.get("run"):
                if not sl.lock_live(info):
                    raise sl.lock_held(r, lv, info)
                say(f"{lv or 'every level'} {r} held by run {info['run']} ({info.get('owner')} on {info.get('host')})"
                    " — the run waits its turn")
    for lv in levels:
        for r in repos:
            if lv not in cfg["repos"][r]["levels"] or cfg["repos"][r].get("script") or spec.get("whole_tip"):
                continue
            g = gitf(r)
            todo = [u for u in units.get(r, []) if landed_state(g, u, f"origin/{lv}", cfg, plan) == "absent"]
            say(f"{lv} {r} pick {' '.join('#' + str(u['pr']) for u in todo) or '-'}"
                f"  landed {' '.join('#' + str(u['pr']) for u in units.get(r, []) if u not in todo) or '-'}")
            with scratch(g, f"origin/{lv}") as s:
                for u in todo:
                    pick(s, u, lv, cfg, plan)
            go_closure(cfg, r, lv, todo, units, gitf)
    return plan


@contextlib.contextmanager
def scratch(g, ref):
    d = tempfile.mkdtemp(prefix="ship-trial-")
    g.run("worktree", "add", "-q", "--detach", d, ref)
    try:
        yield sl.Git(d)
    finally:
        g.run("worktree", "remove", "--force", d, check=False)


def repo_modules(rc):
    """Every Go module a repo declares: `module` (the root go.mod) and `modules` (a multi-module
    repo, e.g. wellmed-infrastructure's go/, go-sdk/ — 11.1-cfix)."""
    return ([rc["module"]] if rc.get("module") else []) + [m for m in rc.get("modules") or [] if m != rc.get("module")]


def module_map(cfg):
    """module path -> repo name, so a requirement maps to the repo that declares that module."""
    return {m: name for name, rc in cfg["repos"].items() for m in repo_modules(rc)}


def gomods(g, ref):
    """{path: text} of every go.mod in `ref`'s tree, testdata/ fixtures excluded."""
    names = g.run("ls-tree", "-r", "--name-only", ref, check=False).stdout.split("\n")
    return {n: g.run("show", f"{ref}:{n}", check=False).stdout for n in names
            if os.path.basename(n) == "go.mod" and "testdata" not in n.split("/")[:-1]}


def check_tiers(cfg, repos, gitf):
    """D52: a repo whose go.mod requires another configured repo's module must sit in a later tier.
    An empty go_module_prefix would read no requirement at all, so it STOPs when any repo is Go."""
    mods = module_map(cfg)
    texts = {r: gomods(gitf(r), f"origin/{cfg['ladder'][0]}") for r in repos}
    if not cfg["go_module_prefix"] and (mods or any(texts.values())):
        raise Stop("go_module_prefix is empty but a repo has a go.mod — the tier check would read no requirement; "
                   "set it in ship.toml (ship.py init --org ORG writes github.com/<org>/)")
    for r in repos:
        for mod in go_requires("\n".join(texts[r].values()), cfg["go_module_prefix"]):
            dep = mods.get(mod)
            if dep and dep != r and tier_of(cfg, dep) >= tier_of(cfg, r):
                raise Stop(f"tiers in ship.toml disagree with go.mod: {r} requires {dep} but is not in a later tier")


def module_dir(g, cfg, mod):
    """`go-sdk/` for a module in a subfolder, whose version tags Go names `go-sdk/v1.2.3`; '' at the root."""
    for path, text in gomods(g, f"origin/{cfg['ladder'][0]}").items():
        if re.search(rf"^module\s+{re.escape(mod)}\s*$", text, re.M):
            return path[:-len("go.mod")]
    return ""


def go_closure(cfg, repo, lv, todo, units, gitf):
    """Cross-repo prerequisite: a pick that raises a kalpa module require needs that module's
    commit on `lv` already, or shipped earlier in this run."""
    mods = module_map(cfg)
    g = gitf(repo)
    for u in todo:
        diff = g.run("diff", f"{u['merge']}^1", u["merge"], "--", ":(glob)**/go.mod", ":(exclude,glob)**/testdata/**")
        added = go_requires("\n".join(ln[1:] for ln in diff.splitlines() if ln.startswith("+")),
                            cfg["go_module_prefix"] or "\0")
        for mod, ver in added.items():
            dep = mods.get(mod)
            if not dep:
                continue
            dg = gitf(dep)
            dg.fetch()
            m = re.search(r"-([0-9a-f]{12})$", ver)
            if not m:
                # A released tag: Go fetches it from the module proxy whatever the producer's branches
                # hold, so a pushed tag is enough (Alex, 2026-12-25). Only a pseudo-version is read by level.
                tag = f"{module_dir(dg, cfg, mod)}{ver}"
                ls = dg.run("ls-remote", "--tags", "origin", f"refs/tags/{tag}", check=False)
                if ls.returncode:
                    raise Stop(f"{repo} #{u['pr']} requires {mod} {ver}: the tags of {dep} could not be read from origin")
                if ls.stdout.strip():
                    continue
                raise Stop(f"{repo} #{u['pr']} requires {mod} {ver}, but tag {tag} is not pushed to {dep}")
            c = dg.tip(m.group(1))
            if c and (dg.ok("merge-base", "--is-ancestor", c, f"origin/{lv}") or
                      any(dg.ok("merge-base", "--is-ancestor", c, x["merge"]) for x in units.get(dep, []))):
                continue
            raise Stop(f"{repo} #{u['pr']} requires {mod} {ver}, not on {dep} {lv} and not in this run — "
                       f"add the scope that ships it")


# ---------------------------------------------------------------- init (D43)


# events that never fire on a merge, or that deploys() evaluates itself (push, workflow_run)
QUIET_EVENTS = {"push", "workflow_run", "workflow_dispatch", "schedule", "pull_request", "pull_request_target",
                "pull_request_review", "pull_request_review_comment", "issues", "issue_comment"}


def _workflow_lines(text):
    return [re.sub(r"\s+#.*$", "", "" if ln.lstrip().startswith("#") else ln).rstrip() for ln in text.splitlines()]


def on_events(text):
    """The event names under a workflow's top-level `on:`, or None when the shape is not read."""
    lines = _workflow_lines(text)
    on = next((i for i, ln in enumerate(lines) if re.match(r"""^(?:on|'on'|"on"|true):""", ln)), None)
    if on is None:
        return None
    inline = lines[on].split(":", 1)[1].strip()
    if inline:
        if inline.startswith("{"):
            return None
        return {x.strip().strip("'\"") for x in inline.strip("[] ").split(",") if x.strip()}
    kids = []
    for ln in lines[on + 1:]:
        if ln and not ln[0].isspace() and not ln.startswith("-"):
            break
        if ln.strip():
            kids.append(ln)
    if not kids:
        return None
    ind = len(kids[0]) - len(kids[0].lstrip())
    top = [ln.strip() for ln in kids if len(ln) - len(ln.lstrip()) == ind]
    if all(t.startswith("- ") for t in top):
        return {t[2:].strip().strip("'\"") for t in top}
    if any(not re.match(r"""^['"]?[\w-]+['"]?:""", t) for t in top):
        return None
    return {t.split(":", 1)[0].strip("'\"") for t in top}


def workflow_run_fires(text, lv):
    """Can this workflow's `workflow_run` trigger fire for a run on `lv`? False only when its
    `branches:` provably omits `lv` or its `branches-ignore:` names it; any shape not read is True."""
    lines = _workflow_lines(text)
    i = next((k for k, ln in enumerate(lines) if re.match(r"^\s+['\"]?workflow_run['\"]?:", ln)), None)
    if i is None:
        return True
    if lines[i].split(":", 1)[1].strip():  # a flow map or anything inline
        return True
    ind = len(lines[i]) - len(lines[i].lstrip())
    body = []
    for ln in lines[i + 1:]:
        if ln.strip() and len(ln) - len(ln.lstrip()) <= ind:
            break
        body.append(ln)

    def items(key):
        k = next((j for j, ln in enumerate(body) if re.match(rf"^\s+{key}:", ln)), None)
        if k is None:
            return None
        v = body[k].split(":", 1)[1].strip()
        if v:
            return [x.strip().strip("'\"") for x in v.strip("[] ").split(",") if x.strip()] if v.startswith("[") else [v.strip("'\"")]
        kind = len(body[k]) - len(body[k].lstrip())
        out = []
        for ln in body[k + 1:]:
            if ln.strip() and len(ln) - len(ln.lstrip()) <= kind and not ln.strip().startswith("- "):
                break
            if ln.strip().startswith("- "):
                out.append(ln.strip()[2:].strip().strip("'\""))
        return out
    inc, exc = items("branches"), items("branches-ignore")
    if inc:
        return any(fnmatch.fnmatchcase(lv, b) for b in inc)
    if exc:
        return not any(fnmatch.fnmatchcase(lv, b) for b in exc)
    return True


def deploys_level(text, lv):
    """Does this workflow's trigger name `lv`: an `on: push` branch filter, or a `workflow_run`
    `branches:` list? An unreadable trigger reads as no — init then reports the level, never guesses."""
    try:
        f = sl.cd_filters(text)
    except Stop:
        f = None
    if f is not None and f["branches"] and sl.deploy_expected(f, lv, ["x"]):
        return True
    m = re.search(r"^\s+workflow_run:\s*\n((?:\s{3,}.*\n?)*)", text, re.M)
    br = re.search(r"^\s+branches:\s*(\[.*\]|\S.*)?\s*$((?:\n\s+-\s+.*)*)", m.group(1), re.M) if m else None
    if not br:
        return False
    items = [x.strip().strip("'\"") for x in (br.group(1) or "").strip("[] ").split(",") if x.strip()]
    items += [x.split("-", 1)[1].strip().strip("'\"") for x in br.group(2).splitlines() if x.strip()]
    return any(fnmatch.fnmatchcase(lv, b) for b in items)


def init(docs, project, paths, gh, org=None, account=None, check=False, out=print):
    """Write or heal <docs>/ship.toml from the live repos; report every drift. Never removes a
    gate or a tier: gating lists only grow (ruleset-required checks are added), tiers keep
    their members and new repos join by go.mod depth. --check reports without writing."""
    if account and not os.environ.get("GH_TOKEN"):  # same check as Engine.preflight, before any read (11.1-dfix)
        got = gh.login()
        if got != account:
            raise Stop(f"gh is logged in as {got or 'nobody'}, {project} needs {account} — gh auth switch -u {account}")
    path = os.path.join(docs, "ship.toml")
    cur = sl.toml_loads(open(path).read()) if os.path.exists(path) else {}
    cfg = {k: cur.get(k, v) for k, v in DEFAULTS.items() if k not in ("repos", "deploy", "envs")}
    cfg.update({k: v for k, v in cur.items() if k not in cfg})
    cfg["project"] = project
    cfg.setdefault("repos", {})
    if account:
        cfg["gh_account"] = account
    drift = []
    if org and not cfg.get("go_module_prefix"):  # an empty prefix reads no requirement (11.1-cfix)
        cfg["go_module_prefix"] = f"github.com/{org.lower()}/"
        drift.append(f"drift go_module_prefix: \"\" -> {json.dumps(cfg['go_module_prefix'])}")
    for p in paths:
        p = os.path.abspath(os.path.expanduser(p))
        name = os.path.basename(p)
        g = sl.Git(p)
        g.fetch()
        m = re.search(r"[:/]([^/:]+)/([^/]+?)(?:\.git)?/?$", g.run("remote", "get-url", "origin"))
        slug = f"{org or m.group(1)}/{m.group(2)}"
        old = cfg["repos"].get(name, {})
        rc = dict(old)
        rc.update({"path": os.path.relpath(p, docs), "slug": slug})
        levels = {lv: dict((old.get("levels") or {}).get(lv, {})) for lv in cfg["ladder"] if g.tip(f"origin/{lv}")}
        deployer = {}
        for lv, spec in levels.items():
            wfs = g.run("ls-tree", "--name-only", f"origin/{lv}", ".github/workflows/", check=False).stdout.split()
            texts = {w: g.run("show", f"origin/{lv}:{w}", check=False).stdout for w in wfs}
            has_ci = any("pull_request" in t for t in texts.values())
            req, why = rules_lib.required_contexts(gh.gh, slug, lv)
            if req is None:
                raise Stop(f"{name} {lv}: rulesets unreadable ({why}) — init cannot set the gating floor")
            bad = set(req) & set(cfg["report_checks"])
            if bad:
                raise Stop(f"{name} {lv}: ruleset requires report check(s) {', '.join(sorted(bad))} — fix report_checks")
            gate = list(spec.get("gating", []))
            seed = req or (levels.get(cfg["ladder"][0], {}).get("gating", []) if has_ci else [])
            gate += [c for c in seed if c not in gate]
            if has_ci or gate:
                spec.pop("ci", None)
                spec["gating"] = gate
            elif spec.get("ci") != "none" and not gate:
                spec["ci"] = "none"
                spec.pop("gating", None)
            if "cd_workflow" in spec:
                continue  # set by hand or by an earlier init: kept (D43)
            hits = [w for w in wfs if re.search(r"(^|/)(cd|deploy)[^/]*\.ya?ml$", w) and deploys_level(texts[w], lv)]
            if len(hits) == 1 or rc.get("cd_workflow") in hits:  # the repo's own workflow settles a tie
                deployer[lv] = hits[0] if len(hits) == 1 else rc["cd_workflow"]
            elif has_ci:
                why = f"ambiguous ({', '.join(hits)})" if hits else f"no workflow deploys {lv}"
                drift.append(f"drift {name} levels.{lv}.cd_workflow: {why} — set [repos.{name}.levels.{lv}] "
                             "cd_workflow by hand (a workflow path, or \"none\")")
        if deployer and not rc.get("cd_workflow"):
            rc["cd_workflow"] = deployer.get(cfg["ladder"][0]) or deployer[next(lv for lv in cfg["ladder"] if lv in deployer)]
        for lv, wf in deployer.items():
            if wf != rc.get("cd_workflow"):
                levels[lv]["cd_workflow"] = wf
        rc["levels"] = levels
        found = {}
        for f, text in gomods(g, f"origin/{cfg['ladder'][0]}").items():
            mm = re.search(r"^module\s+(\S+)", text, re.M)
            if mm:
                found[f] = mm.group(1)
        if "go.mod" in found:
            rc.setdefault("module", found["go.mod"])
        nested = {v for f, v in found.items() if f != "go.mod"}
        if nested:
            rc["modules"] = sorted(set(rc.get("modules") or []) | nested)
        for k in sorted(set(rc) | set(old)):
            if rc.get(k) != old.get(k) and k != "path":
                drift.append(f"drift {name} {k}: {json.dumps(old.get(k))} -> {json.dumps(rc.get(k))}")
        cfg["repos"][name] = rc
    tiers = [list(t) for t in cfg.get("tiers", [])]
    placed = {r for t in tiers for r in t}
    mods = module_map(cfg)
    prefix = cfg.get("go_module_prefix") or "\0"
    texts = {n: "\n".join(gomods(sl.Git(os.path.join(docs, cfg["repos"][n]["path"])), f"origin/{cfg['ladder'][0]}")
                          .values()) for n in cfg["repos"] if n not in placed}
    pending = sorted(texts)
    while pending:  # place a repo once every repo it requires has its tier (multi-module producers too)
        ready = [n for n in pending if all(mods[m] in placed or mods[m] == n or mods[m] not in pending
                                           for m in go_requires(texts[n], prefix) if m in mods)] or pending[:1]
        name = ready[0]
        pending.remove(name)
        deps = [mods[m] for m in go_requires(texts[name], prefix) if m in mods and mods[m] != name]
        depth = max([next(i for i, t in enumerate(tiers) if d in t) for d in deps if d in placed] + [-1]) + 1
        while len(tiers) <= depth:
            tiers.append([])
        tiers[depth].append(name)
        placed.add(name)
        drift.append(f"drift tiers: {name} joins tier {depth + 1}")
    cfg["tiers"] = tiers
    for name in sorted(cfg["repos"]):  # 11.2 item 5: reported, never written — the driver fills deploy keys
        rc = cfg["repos"][name]
        if rc.get("script"):
            continue  # a scripted repo proves its own deploy (D27)
        for lv in written_levels(cfg, cfg["ladder"][-1]):  # what Engine.deploy_configured requires
            lvc = (rc.get("levels") or {}).get(lv)
            if lvc is None or lvc.get("cd_workflow", rc.get("cd_workflow")) in (None, "", "none"):
                continue
            try:
                missing = sl.deploy_missing(cfg, name, lv)
            except Stop as e:
                missing = [str(e)]
            if missing:
                drift.append(f"drift deploy proof unconfigured: {name} {lv} ({', '.join(missing)})")
    for d in drift:
        out(d)
    heal = [d for d in drift if not d.startswith("drift deploy proof unconfigured:")]
    if check:
        out(f"init --check: {len(drift)} drift(s); ship.toml {'unchanged' if not heal else 'would change'}")
        return 1 if drift else 0
    with open(path, "w") as fh:
        fh.write(sl.toml_dumps(cfg, HEADER))
    out(f"init: wrote {path} ({len(heal)} drift(s) healed"
        + (f", {len(drift) - len(heal)} deploy proof(s) unconfigured — fill by hand" if len(drift) > len(heal) else "")
        + ")")
    return 0


# ---------------------------------------------------------------- CLI


def tty_ask(prompt):
    # Separate read and write handles: Python refuses a read-write TEXT handle on a terminal
    # ("File or stream is not seekable", an OSError), which made every prod gate read as
    # headless (first live run, 248.4). None only when there is no controlling terminal.
    try:
        with open("/dev/tty", "w") as out, open("/dev/tty") as inp:
            out.write(prompt)
            out.flush()
            return inp.readline()
    except OSError:
        return None


def new_run(cfg, a, gh):
    rows = scope_rows(cfg, gh, a.scopes)
    run = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)
    spec = {"run": run, "config": cfg["_path"], "scopes": a.scopes, "to": a.to, "fast": a.fast,
            "whole_tip": a.whole_tip, "owner": os.environ.get("USER", "?"), "host": socket.gethostname()}
    return spec, rows


def way(cfg, repo):
    """How a repo goes up: by its own script or by the ladder, and through which levels. A kept yes was for that way."""
    return [cfg["repos"][repo].get("script"), sorted(cfg["repos"][repo]["levels"])]


def exit_on_signals():
    """A closed pane (SIGHUP) or a kill (SIGTERM) exits through Engine.run's handler, so its locks
    are released. Once: a second signal must not cut the release short. nohup's ignore is kept."""
    sigs = [s for s in (signal.SIGTERM, signal.SIGHUP) if signal.getsignal(s) != signal.SIG_IGN]

    def leave(signum, frame):
        for s in sigs:
            signal.signal(s, signal.SIG_IGN)
        sys.exit(128 + signum)
    for s in sigs:
        signal.signal(s, leave)


def notify(title, body):
    """A macOS notification for a run's DONE or STOP (Alex, 2026-12-29: a STOP sat unseen
    overnight). Best effort: off macOS, without osascript, or under SHIP_NOTIFY=0 it does nothing,
    and it never raises."""
    if os.environ.get("SHIP_NOTIFY", "1") == "0" or sys.platform != "darwin" or not shutil.which("osascript"):
        return
    script = f'display notification {json.dumps(sl.clip(body, 200))} with title {json.dumps(title)} sound name "Glass"'
    try:
        subprocess.run(["osascript", "-e", script], capture_output=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass


def stay_awake(out=say):
    """Keep a Mac from idle-sleeping while a run or resume drives (2026-12-23: scope 179's
    backmerge merged on GitHub at 21:48, but the MBA idle-slept on battery and the engine's gh
    call came back at 22:50 — subprocess timeouts run on a clock that stops during sleep).
    caffeinate -w exits with this process; a lid close still sleeps. No-op off macOS. Without it the
    run goes on, since a sleep only delays it, but says so; caffeinate's own errors reach stderr."""
    if sys.platform != "darwin":
        return
    try:
        if not shutil.which("caffeinate"):
            raise OSError("caffeinate is not on PATH")
        subprocess.Popen(["caffeinate", "-is", "-w", str(os.getpid())], stdout=subprocess.DEVNULL)
    except OSError as e:
        out(f"warning: this Mac may idle-sleep during the run and stall it: {e}")


def main(argv=None, gh=None, host=None, ask=None, out=say):
    ap = argparse.ArgumentParser(prog="ship.py", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init")
    i.add_argument("--docs", required=True)
    i.add_argument("--project", required=True)
    i.add_argument("--org")
    i.add_argument("--gh-account")
    i.add_argument("--check", action="store_true")
    i.add_argument("paths", nargs="+")
    for name in ("plan", "run"):
        s = sub.add_parser(name)
        s.add_argument("--config", required=True)
        s.add_argument("--to", required=True)
        s.add_argument("--fast", action="store_true")
        s.add_argument("--whole-tip", action="store_true")
        s.add_argument("scopes", nargs="+")
    r = sub.add_parser("resume")
    r.add_argument("run")
    b = sub.add_parser("prblock")
    b.add_argument("op", choices=["add", "set", "show"])
    b.add_argument("file")
    for k in ("--repo", "--unit", "--title", "--level", "--value", "--levels"):
        b.add_argument(k)
    b.add_argument("--pr", type=int)
    u = sub.add_parser("unlock")
    u.add_argument("--config", required=True)
    u.add_argument("--force", action="store_true", required=True)
    u.add_argument("repos", nargs="*")
    a = ap.parse_args(argv)
    gh = gh or sl.GitHub()
    try:
        if a.cmd == "prblock":
            return prblock_cmd(a, out)
        if a.cmd == "init":
            return init(a.docs, a.project, a.paths, gh, a.org, a.gh_account, a.check, out)
        if a.cmd == "resume":
            spec = json.load(open(os.path.join(home(), "runs", a.run, "run.json")))
            eng = Engine(None, spec, gh, host, ask=ask, out=out)
            if not eng.hold():  # first, as it sends what an earlier try decided, whatever stops this one
                return 1
            cfg = eng.cfg = load_config(spec["config"])
            eng.host = host or sl.Host(cfg["deploy"])
            if "ladder" in spec and spec["ladder"] != cfg["ladder"]:  # its last level is production
                raise Stop(f"the ladder was {' > '.join(spec['ladder'])} when this run was planned and is {' > '.join(cfg['ladder'])} "
                           f"in {cfg['_path']} now — start a new run, or put it back and resume")
            for r, was in sorted((spec.get("slugs") or {}).items()):  # an older record has none, and resumes as it always did
                now = (cfg["repos"].get(r) or {}).get("slug")
                if now != was:  # PR numbers mean another PR in another repo, and a kept yes would cover it
                    raise Stop(f"{r} was {was} when this run was planned and is {now} in {cfg['_path']} now — "
                               "start a new run, or put it back and resume")
            for r, was in sorted((spec.get("ways") or {}).items()):  # the same for how it goes out
                if r in cfg["repos"] and way(cfg, r) != was:
                    raise Stop(f"{r} is promoted another way in {cfg['_path']} now (its script or its levels) than when this run "
                               "was planned — start a new run, or put it back and resume")
            validate(cfg, gh, sorted({row["repo"] for _, _, row in scope_rows(cfg, gh, spec["scopes"])}))
        else:
            cfg = load_config(a.config)
        if a.cmd == "unlock":  # 11.1-r1-15: a failed or unknown unlock is never exit 0
            want, bad = [], []
            for x in a.repos or sorted(cfg["repos"]):
                name, _, lv = (x, "", "") if x in cfg["repos"] else x.partition("/")
                ok = name in cfg["repos"] and (not lv or lv in cfg["ladder"])
                (want if ok else bad).append((name, lv) if ok else x)
            if bad:
                raise Stop(f"unlock: {', '.join(bad)} not in {cfg['_path']} ({', '.join(sorted(cfg['repos']))}; "
                           f"levels {', '.join(cfg['ladder'])})")
            rc = 0
            for name, only in want:
                g = sl.Git(cfg["repos"][name]["path"])
                locks = sl.lock_list(g)
                mine = {lv: x for lv, x in locks.items() if not only or lv == only}
                if not mine:
                    out(f"unlock {name}{'/' + only if only else ''}: no lock")
                for lv, (oid, info) in sorted(mine.items(), key=lambda x: x[0] or ""):
                    ok = sl.lock_release(g, lv, oid)
                    rc |= 0 if ok else 1
                    out(f"unlock {sl.lock_name(name, lv)}: {'released' if ok else 'FAILED'} run {info.get('run')} "
                        f"({info.get('host')})")
                if only and None in locks:  # every level stays blocked: never exit 0 on that
                    rc = 1
                    out(f"unlock {name}/{only}: still blocked by {sl.lock_name(name, None)} of run "
                        f"{locks[None][1].get('run')} — unlock --force {name}")
            return rc
        host = host or sl.Host(cfg["deploy"])
        if a.cmd in ("plan", "run"):
            if a.to not in cfg["ladder"][1:]:
                raise Stop(f"--to {a.to}: not a level above {cfg['ladder'][0]} in {cfg['ladder']}")
            # a scope given as a path is stored absolute so `resume` works from any cwd (11.1-r1-31)
            a.scopes = [os.path.abspath(x) if os.path.exists(x) else x for x in a.scopes]
            spec, rows = new_run(cfg, a, gh)
            validate(cfg, gh, sorted({row["repo"] for _, _, row in rows}))
            gits = {}

            def gitf(repo):
                if repo not in gits:
                    gits[repo] = sl.Git(cfg["repos"][repo]["path"], cfg["push_timeout"])
                return gits[repo]
            plan = make_plan(cfg, gh, spec, rows, gitf, out=lambda s: out(f"plan {s}"))
            for row in plan["pending"]:
                out(f"plan develop {row['repo']} #{row['pr']} needs its {cfg['ladder'][0]} merge — "
                    "merge it with driver-merge (promote SKILL §3) first")
            spec["hash"], spec["migrations"] = plan["hash"], plan["intent"]["migrations"]
            spec["slugs"] = {r: cfg["repos"][r]["slug"] for r in plan["repos"]}
            out(f"plan tiers {' > '.join(','.join(t) for t in cfg['tiers'] if set(t) & set(plan['repos'])) or '-'}")
            out(f"plan intent {spec['hash'][:12]} scopes {' '.join(spec['scopes'])} migrations "
                f"{' '.join(spec['migrations']) or 'none'}")
            if a.cmd == "plan":
                return 0
            spec["ways"], spec["ladder"] = {r: way(cfg, r) for r in plan["repos"]}, cfg["ladder"]
            os.makedirs(os.path.join(home(), "runs", spec["run"]), exist_ok=True)
            eng = Engine(cfg, spec, gh, host, ask=ask, out=out)
            if not eng.hold():  # before its id can be seen: a second ship.py must not take the run over
                return 1
            with open(os.path.join(home(), "runs", spec["run"], "run.json"), "w") as fh:
                json.dump(spec, fh, indent=1)
            out(f"run {spec['run']}")
        stay_awake(out)
        if a.cmd == "run" and spec["to"] == cfg["ladder"][-1]:
            eng.plan = plan  # Alex 2026-12-29: the yes comes first, before preflight and the develop merges
            try:
                eng.prod_gate(spec["hash"])
            except Stop as e:
                eng.journal(event="stop", reason=str(e))
                raise
        return eng.run()
    except Stop as e:
        out(f"STOP: {e}")
        return 1
    except ValueError as e:  # a malformed PR block or config value: a STOP, not a traceback (11.1-r1-22)
        out(f"STOP: {sl.redact(str(e))}")  # same sanitizer as Stop (11.1-r3-01)
        return 1


def prblock_cmd(a, out):
    """Exit 0 done, 1 STOP (missing file, no block on show/set, malformed block), 2 usage."""
    if not os.path.isfile(a.file):  # never create a stray progress.md (11.1-r1-21)
        raise Stop(f"{a.file}: no such progress.md")
    if a.op == "show":
        parsed = sl.prblock_parse(open(a.file).read())
        if not parsed:
            raise Stop(f"{a.file}: no PR block")
        out(json.dumps({"levels": parsed[0], "rows": parsed[1]}, indent=1))
        return 0
    need = ("repo", "pr") if a.op == "add" else ("repo", "pr", "level", "value")
    if any(getattr(a, k) in (None, "") for k in need):
        out(f"usage: prblock {a.op} needs {' '.join('--' + k for k in need)}")
        return 2
    if a.op == "add":
        levels = (a.levels or "develop,staging,main").split(",")
        sl.prblock_edit(a.file, lambda t: sl.prblock_add(t, levels, a.repo, a.pr, a.unit or "", a.title or ""))
    else:
        sl.prblock_edit(a.file, lambda t: sl.prblock_set(t, a.repo, a.pr, a.level, a.value))
    return 0


if __name__ == "__main__":
    exit_on_signals()
    sys.exit(main())
