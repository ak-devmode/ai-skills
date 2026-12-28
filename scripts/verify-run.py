#!/usr/bin/env python3
"""verify-run.py — the deterministic runner, and the only writer of the verdict log.

Approach: one subcommand per run state (templates/verify-contracts.md §4).
`run` executes each owned finish-table row's command in its declared repo / dir / env
with its timeout and appends one `pending` record per row — resolved context, SHA, exit
code, output hash and tail — so the judge reads evidence instead of a claim. `judged`
records the judge's verdicts for that run from the judge's output file. `finalize`
applies the §5.1 authority rule (the judge may only downgrade a runner row; a judge row
takes the judge's verdict) and appends ONE `final` line for the whole run, so a run is
final entirely or not at all. Every append is read back before the script reports
success. Class-A evidence is refused into a public or non-git destination (§7).
Each repo's rows run at the head the unit was reviewed at — the latest `review` record's
range end, or an explicit `--range` end — in a throwaway detached worktree (§4.3a), so neither a
later commit on the trunk nor an uncommitted edit is ever the evidence. A long row that does not
need this machine runs through `heavy.py`'s queue (§4.3b).

Usage:
  verify-run.py run      --table FILE --log FILE [--owner UNIT] [--projects DIR] [--range REPO=BASE..REV ...]
  verify-run.py judged   --log FILE --run-id ID --judge LINE --input FILE [--projects DIR]
  verify-run.py finalize --log FILE --run-id ID [--judge LINE] [--table FILE] [--projects DIR]
  verify-run.py log-path --scope DIR --unit N.P [--projects DIR]
    log-path    prints the unit's --log: in the scope's declared evidence home, else its artifacts/ (§7.4)
    --table     finalize needs it when the run's scope declares a home: it also appends the public
                summary to <scope>/artifacts/verify-<unit>-summary.jsonl (§7.2 fields only)
    --owner     plan (`5.1`) or unit (`5.1/1.3`); omitted = every row (closeout)
    --input     JSON list (or JSONL) of {check_id, verdict, rung_reached, reason}
    --judge     `codex <model>` · `claude-fallback <reason>` · `claude-lean <reason>` · `none <reason>`; finalize
                needs it only when the run has no judged records (then it must be `none …`)
Output: one line per row, the run_id, §10 messages for anything that failed.
Exit:   0 every runner row passed / recorded · 1 a row failed, or refused · 2 usage
        · 3 could not evaluate (malformed table or judge input, write did not land)
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import secrets
import shlex
import socket
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import heavy  # noqa: E402
import verify_lib as vl  # noqa: E402

DOCS = f"{vl.CONTRACT} §4"
TAIL_LINES, TAIL_CHARS = 40, 4000


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def git(path, *args):
    p = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True)
    return p.returncode, p.stdout.strip()


# ---------- §7 destination check ---------------------------------------------------

def row_at(r):
    return f"finish table line {r['_line']}" if "_line" in r else f"pending record of run {r['run_id']}"


def refuse_placement(rows, log_path, projects, scope=None):
    """Return a §10 message if any row's evidence may not be written to log_path. `rows` are
    finish-table rows, or a run's pending records."""
    top, slug = vl.destination(log_path)
    public = slug in vl.PUBLIC_REMOTES  # class B: only a known public repo is limited (§7.2); no env output is at stake
    refused = vl.not_private(top, slug)
    for r in rows:
        if r["class"] == "A" and refused:
            return vl.message(
                "BLOCK", f"class-A evidence for `{r['check_id']}` refused", "class-A evidence written "
                "only to a private repo (kalpa-docs scope folder or the product test-suite)",
                f"destination {log_path} is {refused}", row_at(r), "code",
                "point --log at the product's private scope folder", f"{vl.CONTRACT} §7.1")
        if r["class"] == "B" and public:
            # same repo by git identity (common dir), whichever checkout of it each side is
            # (review adhoc-r2-02: a lane worktree and its main checkout are one repo)
            row_repo = vl.repo_identity(vl.repo_root(projects, r["repo"], scope))
            if row_repo is None or row_repo != vl.repo_identity(top):
                return vl.message(
                    "BLOCK", f"class-B evidence about another repo refused for `{r['check_id']}`",
                    f"a public repo holds verdicts on its own content only ({top})",
                    f"row targets {r['repo']}", row_at(r), "code",
                    "write this verdict log in the target repo's private scope folder",
                    f"{vl.CONTRACT} §7.2")
    return None


def require_home(home, log, projects, where):
    """Raise unless `log` is in the declared evidence home and both are private now (§7.4)."""
    evidence = vl.private_home(home, projects, where)
    if os.path.realpath(os.path.dirname(os.path.abspath(log))) != os.path.realpath(evidence):
        # the gate reads only the declared home: a log anywhere else would never count
        raise vl.ContractError(vl.message("BLOCK", "--log is not in the scope's declared evidence home",
                                          f"a file in {evidence}", log, where, "tooling",
                                          "take --log from `verify-run.py log-path`", f"{vl.CONTRACT} §7.4"))
    vl.private_file(log, where)


def recheck_placement(pending, a):
    """`run`'s placement checks again, before a later append to its log: an origin, a symlink or the
    log itself can have changed since. Reads the pending records, so it needs no finish table."""
    for home in {r["evidence_home"] for r in pending if r.get("evidence_home")}:
        require_home(home, a.log, a.projects, a.log)
    refusal = refuse_placement(pending, a.log, a.projects)
    if refusal:
        raise vl.ContractError(refusal)


# ---------- run --------------------------------------------------------------------

def result_for(exit_code):
    """§4.7 exit-code mapping for a command that ran to completion."""
    if exit_code == 0:
        return "pass", "exit 0"
    if exit_code == 1:
        return "fail", "exit 1"
    if exit_code == 2:
        return "inconclusive", "exit 2 (usage/config)"
    if exit_code == 3:
        return "verified-unreachable", "exit 3 (unreachable)"
    if exit_code in (126, 127):
        return "inconclusive", f"not executable: exit {exit_code}"
    return "fail", f"exit {exit_code}"


def deployed_version(stdout):
    """§9: a class-A verb's JSON output may report the deployed version; else None."""
    try:
        doc = json.loads(stdout)
    except ValueError:
        return None
    v = doc.get("deployed_version") if isinstance(doc, dict) else None
    return str(v) if v else None


def evidence_of(out):
    return {"output_sha256": hashlib.sha256(out.encode()).hexdigest(),
            "output_tail": "\n".join(out.splitlines()[-TAIL_LINES:])[-TAIL_CHARS:]}


def decode(b):
    return b.decode("utf-8", "replace") if isinstance(b, bytes) else (b or "")


REJECTIONS_ROW = re.compile(r"(^|-)rejections-justified$")  # the standard row (verify/SKILL.md §4)


def rejections(scope, unit):
    """How many of the unit's findings currently stand `rejected` (latest disposition wins), from
    `artifacts/review-<unit>.jsonl` and its lanes' logs (`vl.lane_logs`); 0 with no review log —
    there is nothing to audit."""
    latest = {}
    for log in [os.path.join(scope or "", "artifacts", f"review-{unit}.jsonl"), *vl.lane_logs(scope, unit)]:
        for r in vl.read_jsonl(log):
            if r.get("record") == "disposition":
                latest[r.get("finding_id")] = r.get("disposition")
    return sum(1 for d in latest.values() if d == "rejected")


# ---------- §4.3a pinning: run at the head the unit was reviewed at --------------------

# How a pinned worktree gets its own installed deps (Alex 2026-12-21): installed fresh from
# the pin's lockfile, never borrowed — a borrowed dir can hold another lockfile's packages or
# link back into the checkout's later source (review adhoc r1-02, r2-01, r2-03). pnpm and uv
# clone from their store (wellmed-fe: 6 s, ~0 MB); npm ci copies, and is removed with the run.
# First match per directory wins; a lockfile with no installer here blocks the rows under it.
INSTALLERS = (("pnpm-lock.yaml", "node_modules", ["pnpm", "install", "--frozen-lockfile", "--prefer-offline"]),
              ("package-lock.json", "node_modules", ["npm", "ci", "--prefer-offline", "--no-audit", "--no-fund"]),
              ("npm-shrinkwrap.json", "node_modules", ["npm", "ci", "--prefer-offline", "--no-audit", "--no-fund"]),
              ("uv.lock", ".venv", ["uv", "sync", "--frozen"]))
UNSUPPORTED = (("yarn.lock", "node_modules"), ("bun.lock", "node_modules"), ("bun.lockb", "node_modules"),
               ("poetry.lock", ".venv"))
INSTALL_TIMEOUT = 900


UNPINNED = "unpinned: no review record names this repo; run at the checkout's HEAD"


def at_head(pin):
    return f"at pinned head {pin['sha'][:10]}" if pin["sha"] else "at the checkout's HEAD"


class Pins:
    """Where each repo's rows run (§4.3a): one detached worktree at the unit's head (the checkout's
    HEAD, marked unpinned, when no head is known), shared by the run's rows there and removed by
    close(). Only a class A row runs in place, and only in a checkout at that head with no
    uncommitted change: it checks a product env and may need ignored files such as logins. A head
    that cannot be checked out blocks the row rather than run it on other code. Deps are installed
    in the worktree only for a directory a row runs under, once per run."""

    def __init__(self):
        self.made, self.trees, self.installed = {}, [], {}

    def resolve(self, repo_path, want, source, in_place=False, away=False):
        """(path to run in, pin record, block reason or None). Queued rows (`away`) share a worktree
        that no row runs in, so what they send is the commit and nothing a row here left behind."""
        now_sha = git(repo_path, "rev-parse", "HEAD")[1]
        head = git(repo_path, "rev-parse", "--verify", "-q", f"{want or 'HEAD'}^{{commit}}")[1]
        if in_place and head and head == now_sha and git(repo_path, "status", "--porcelain") == (0, ""):
            source = f"{source} (checkout already at it)" if want else UNPINNED
            return repo_path, {"sha": want and head, "source": source}, None
        if not want:
            path, pin, block = self.resolve(repo_path, now_sha, "HEAD", away=away) if now_sha else (repo_path, {}, None)
            return path, {**pin, "sha": None, "source": UNPINNED}, block
        key = (repo_path, want, away)
        path, pin, _ = self.made.get(key) or (None, {}, None)
        if not pin or pin.get("repo_path") and (git(path, "rev-parse", "HEAD"), git(path, "status", "--porcelain")) != ((0, pin["sha"]), (0, "")):
            # the first row there, or an earlier row changed its files or commit: a new worktree
            self.made[key] = self._resolve(repo_path, want, source)
        return self.made[key]

    def _resolve(self, repo_path, want, source):
        try:
            return self._provision(repo_path, want, source)
        except OSError as exc:
            # a filesystem failure making the worktree blocks the row, never the run; a worktree
            # already added is in self.trees and still removed by close()
            pin = {"sha": None, "source": f"{source} head {want[:10]}: provisioning failed"}
            return repo_path, pin, f"not executable: provisioning a worktree at {want[:10]} failed ({exc})"

    def _provision(self, repo_path, want, source):
        ok, full = git(repo_path, "rev-parse", "--verify", "-q", f"{want}^{{commit}}")
        if ok != 0:
            pin = {"sha": None, "source": f"{source} head {want[:10]} is not in this clone"}
            return repo_path, pin, (f"not executable: {source} head {want[:10]} is not in this clone — "
                                    f"fetch it, then re-run")
        wt = tempfile.mkdtemp(prefix="verify-pin-")
        rc, err = git(repo_path, "worktree", "add", "--detach", "-q", wt, full)
        if rc != 0:
            os.rmdir(wt)
            pin = {"sha": None, "source": f"{source} head {full[:10]}: worktree failed"}
            return repo_path, pin, f"not executable: a worktree at {full[:10]} failed ({err[:160]})"
        self.trees.append((repo_path, wt))  # removed by close() whatever happens next
        return wt, {"sha": full, "source": f"{source} (detached worktree)", "repo_path": repo_path}, None

    def needs(self, pin, wt, cwd):
        """(directory, {dep dir: install command}, block reason or None) for a row at `cwd`: the nearest
        directory from cwd up to the worktree root holding a lockfile the pin tracks whose checkout has
        that dep dir installed (a project run with deps there), every dep kind found there — node and
        Python side by side."""
        repo_path = pin["repo_path"]
        d = cwd
        while True:
            rel = os.path.relpath(d, wt)
            rel = "" if rel == "." else rel
            used = lambda lock, dep: os.path.isfile(os.path.join(d, lock)) and \
                os.path.isdir(os.path.join(repo_path, rel, dep))  # noqa: E731
            found = {}
            for lock, dep, cmd in INSTALLERS:  # first lockfile per kind wins
                if dep not in found and used(lock, dep):
                    found[dep] = cmd
            for lock, dep in UNSUPPORTED:
                if dep not in found and used(lock, dep):
                    return d, {}, f"not executable {at_head(pin)}: no installer for {rel or '.'}/{lock}"
            if found or os.path.normpath(d) == os.path.normpath(wt) or not d.startswith(wt):
                return d, found, None
            d = os.path.dirname(d)

    def deps(self, pin, wt, cwd, env, overlay):
        """Install what `needs` names, with the row's env. Returns a block reason, or None. Once per
        directory, kind and env."""
        d, found, block = self.needs(pin, wt, cwd)
        rel = os.path.relpath(d, wt)
        want = tuple(sorted(overlay.items()))
        for dep, cmd in found.items():
            # one physical dir per kind: remember the env it now holds, and reinstall
            # whenever a row wants another — a cache per env would reuse a dir a later
            # install overwrote (review r4-01)
            key = (wt, rel, dep)
            if self.installed.get(key, (None,))[0] != want:
                self.installed[key] = (want, self._install(cmd, d, rel, pin, env))
            block = block or self.installed[key][1]
        return block

    def _install(self, cmd, d, rel, pin, env):
        where = f"{rel} {at_head(pin)}"
        try:
            p = subprocess.run(cmd, cwd=d, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                               timeout=INSTALL_TIMEOUT)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return f"not executable: `{' '.join(cmd)}` in {where} did not run ({exc})"
        if p.returncode != 0:
            tail = " / ".join((p.stdout or "").strip().splitlines()[-3:])[-400:]
            return f"not executable: `{' '.join(cmd)}` in {where} exited {p.returncode} ({tail})"
        pin.setdefault("installed", []).append(f"{rel}: {' '.join(cmd[:2])}")
        return None

    def close(self):
        for repo_path, wt in self.trees:
            rc, err = git(repo_path, "worktree", "remove", "--force", wt)
            if rc != 0:
                print(f"[WARN] pinned worktree {wt} of {repo_path} was not removed ({err[:200]}) — "
                      f"git -C {repo_path} worktree remove --force {wt}", file=sys.stderr)


# ---------- §4.3b the queue ------------------------------------------------------------

# What only this machine has: its home folders, its own servers, its logins, its browsers. A row the pattern
# misses says so itself, with VERIFY_HERE=1 in its env cell.
THIS_MACHINE = re.compile(r"~/|\$\{?HOME\b|/Users/|/home/|\blocalhost\b|127\.0\.0\.1|\b(aws|ssh|gh|herdr)\s|playwright|\be2e\b")


def queued(row):
    """Whether a row goes through the queue: long enough to be worth a slot, and able to run elsewhere."""
    text = " ".join([row["check"], *row["env"].values()])
    return (row["class"] == "B" and row["timeout"] > vl.DEFAULT_TIMEOUT and "VERIFY_HERE" not in row["env"]
            and not THIS_MACHINE.search(text) and os.path.exists(heavy.CONFIG) and not os.environ.get("HEAVY_JOB"))


NOT_READY = ("verify: the folder is not clean", "verify: the install failed")


def through_queue(row, cwd, install, head):
    """Run a row with heavy.py: the fields of its record. The job's own record decides, not the exit
    code: a queue failure is never the row's result. The runner reuses a folder of its own per repo, and an
    earlier job's ignored files (dist/, node_modules/) are still in it, so the job removes them first."""
    prep = f"""git -C "$(git rev-parse --show-toplevel)" clean -ffdxq || {{ echo '{NOT_READY[0]}'; exit 126; }}\n"""
    prep += "".join(f"(cd {shlex.quote(d)} && {shlex.join(cmd)}) || {{ echo '{NOT_READY[1]}'; exit 126; }}\n"
                   for d, cmd in install)
    limit = row["timeout"] + (INSTALL_TIMEOUT if install else 0)
    argv = [sys.executable, os.path.abspath(heavy.__file__)]
    with tempfile.TemporaryFile() as captured:
        p = subprocess.Popen([*argv, "--history", "--timeout", str(-(-limit // 60)), "--", "env",
                              *(f"{k}={v}" for k, v in row["env"].items()), "bash", "-o", "pipefail", "-c", prep + row["check"]],
                             cwd=cwd, stdout=captured, stderr=subprocess.PIPE, text=True)
        said = []
        for line in p.stderr:                                          # heavy's own lines: the command's are in stdout
            said.append(line.strip())
            print(line, end="", file=sys.stderr)
        p.wait()
        captured.seek(0)
        out = decode(captured.read())
    jid = next((m[1] for m in (re.match(r"heavy: job (\w+) on ", x) for x in said) if m), None)
    got = subprocess.run([*argv, "result", jid, "--json"], capture_output=True, text=True) if jid else None
    try:
        job = json.loads(got.stdout) if got and got.returncode == 0 else {}
    except ValueError:
        job = {}
    ran = bool(job.get("started"))
    rec = {"machine": job.get("machine") if ran else None, "ran_at": job.get("snap") if ran else None, "job": jid,
           "duration_s": round(job.get("run_s") or 0, 3), "output": out}
    if job.get("code") == 126 and out.rstrip().endswith(NOT_READY):    # the row's command never started
        return {**rec, "machine": None, "ran_at": None, "code": None, "result": "inconclusive",
                "reason": f"not executable: {out.rstrip().splitlines()[-1]}"}
    if ran and job["snap"] != head:
        return {**rec, "code": None, "result": "inconclusive", "reason": f"the queue ran {job['snap'][:10]}, not {head[:10]}"}
    if job.get("state") == "done":
        result, reason = result_for(job["code"])
        return {**rec, "code": job["code"], "result": result, "reason": reason}
    why = job.get("reason") or (said[-1] if said else f"heavy.py exited {p.returncode}")
    return {**rec, "code": None, "result": "inconclusive",
            "reason": why if why.startswith("timed out") else f"the queue failed, not the check: {why}"}


def execute(row, projects, run_id, unit, rev, bases=None, scope=None, pins=None, head=(None, None)):
    # §4.3: the unit's base SHA for this repo (from the ledger) is exported as VERIFY_BASE, so a
    # static command can name the unit's range — `resolve-identifiers.py --range $VERIFY_BASE..HEAD`.
    overlay = dict(row["env"], VERIFY_UNIT=row["owner"].split("/")[0] or unit)  # its own unit (§4.3a)
    if (bases or {}).get(row["repo"]):
        overlay["VERIFY_BASE"] = bases[row["repo"]]
    row = dict(row, env=overlay)
    rec = {"schema": vl.SCHEMA, "ts": now(), "run_id": run_id, "run_state": "pending", "unit": unit,
           "check_id": row["check_id"], "deliverable": row["deliverable"], "class": row["class"],
           "rung_required": row["rung"], "rung_reached": 0, "table_rev": rev, "repo": row["repo"],
           "unreachable_ok": row["unreachable_ok"], "pin": None, "ran_at": None,
           "dir": row["dir"], "env": row["env"], "sha": None, "dirty": None, "machine": None, "job": None,
           "deployed_version": None, "command": row["check"], "exit_code": None,
           "duration_s": 0, "output_sha256": None, "output_tail": None}
    repo_path = vl.repo_root(projects, row["repo"], scope)
    blocked, pin = None, None
    away = not row["is_judge"] and queued(row)
    install = []
    if pins and not row["is_judge"] and os.path.isdir(repo_path):
        run_path, pin, blocked = pins.resolve(repo_path, *head, in_place=row["class"] == "A", away=away)
    else:
        run_path = repo_path
    cwd = os.path.normpath(os.path.join(run_path, row["dir"]))
    rec["cwd"] = cwd
    if not (os.path.realpath(cwd) + os.sep).startswith(os.path.realpath(run_path) + os.sep):
        blocked = blocked or f"not executable: dir `{row['dir']}` leaves the repo"
    if pin and pin.get("repo_path") and not blocked and os.path.isdir(cwd):
        # deps installed at the pin with the row's env, before dirty is read
        if away:
            d, found, blocked = pins.needs(pin, run_path, cwd)
            install = [(os.path.relpath(d, cwd), cmd) for cmd in found.values()]
        else:
            blocked = pins.deps(pin, run_path, cwd, dict(os.environ, **row["env"]), row["env"])
    if pin:
        rec["pin"] = {k: (list(v) if isinstance(v, list) else v) for k, v in pin.items() if k != "repo_path"}
    rc, sha = git(run_path, "rev-parse", "HEAD") if os.path.isdir(run_path) else (1, "")
    if rc == 0:
        rec["sha"] = sha
        st, out = git(run_path, "status", "--porcelain")
        rec["dirty"] = bool(out) if st == 0 else None  # unknown, never "clean", when git cannot tell
    if row["is_judge"]:
        # the row's own unit, not the run's: an all-row run spans phases (review 7.1-r4-03)
        own = row["owner"].split("/")[0]
        n = rejections(scope, own) if REJECTIONS_ROW.search(row["check_id"]) else None
        if n == 0:
            # nothing to audit: decided here from the review log, never sent to a judge (Alex, 2026-10-02)
            lanes = len(vl.lane_logs(scope, own))
            rec.update(command=f"{vl.AUTO_PREFIX}no rejected disposition in review-{own}.jsonl"
                       + (f" or its {lanes} lane log(s)" if lanes else ""), result="pass",
                       rung_reached=4, reason="0 rejected dispositions in the review log — nothing to audit")
            return rec
        rec.update(result="inconclusive", reason="judge row: awaiting judge")
        return rec
    if blocked:
        rec.update(result="inconclusive", reason=blocked)
        return rec
    if rc != 0 or not os.path.isdir(cwd):
        rec.update(result="inconclusive",
                   reason=f"not executable: {'repo' if rc != 0 else 'dir'} missing or not a git repo ({cwd})")
        return rec
    env = dict(os.environ, **row["env"])
    rec["machine"] = socket.gethostname().split(".")[0].lower()
    rec["ran_at"] = sha  # the code this row's command executed against; the judge reads up to it (§4.3a)
    if away:
        try:
            ran = through_queue(row, cwd, install, sha)
        except OSError as exc:
            ran = {"machine": None, "ran_at": None, "output": "", "code": None, "result": "inconclusive",
                   "reason": f"the queue failed, not the check: {exc}"}
        out = ran.pop("output")
        code = rec["exit_code"] = ran.pop("code")
        rec.update(ran, rung_reached=0 if code is None else 4)
        rec.update(evidence_of(out))
        return rec
    t0 = datetime.datetime.now()
    stdout = ""
    # A class B row's output is kept as it was written, stderr interleaved with stdout, so the
    # tail ends where the command ended: appended after stdout, a build's warnings on stderr
    # hid a failing test's lines (IRIS verify 16, runs 2 and 3). A class A row keeps stdout
    # apart, because its stdout is the deployed version's JSON.
    merge = row["class"] != "A"
    try:
        p = subprocess.run(["bash", "-o", "pipefail", "-c", row["check"]], cwd=cwd, env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT if merge else subprocess.PIPE,
                           text=True, timeout=row["timeout"])
        stdout, code = p.stdout or "", p.returncode
        out = stdout + ("" if merge else (p.stderr or ""))
        result, reason = result_for(code)
    except subprocess.TimeoutExpired as exc:
        out = decode(exc.stdout) + decode(exc.stderr)
        code, result, reason = None, "inconclusive", f"timed out after {row['timeout']}s"
    except OSError as exc:
        out, code, result, reason = "", None, "inconclusive", f"not executable: {exc}"
    rec["duration_s"] = round((datetime.datetime.now() - t0).total_seconds(), 3)
    rec["exit_code"] = code
    rec.update(evidence_of(out))
    if code is not None:
        rec["rung_reached"] = 5 if row["class"] == "A" else 4
    if row["class"] == "A":
        rec["deployed_version"] = deployed_version(stdout)
    rec.update(result=result, reason=reason)
    return rec


def retry(rec, a):
    """The §10 `next` line: this run's own runner invocation — same table, log, owner filter and
    ranges — so env, pipefail, deps and pinning are rebuilt exactly. A pinned row's repo gets
    its --range end set to the pin, so the retry runs that code even if the review log moves."""
    ranges = list(a.range or [])
    pin = rec.get("pin") or {}
    owner = a.owner
    if pin.get("sha"):
        # the range applies to every selected unit, so an unfiltered run's retry narrows to the
        # failed row's unit; an explicit --owner is kept as given (review r4-03)
        owner = owner or rec["env"].get("VERIFY_UNIT")
        key = vl.canonical_key(rec["repo"], a.projects)
        ranges = [x for x in ranges if vl.canonical_key(x.partition("=")[0], a.projects) != key]
        ranges.append(f"{rec['repo']}={rec['env'].get('VERIFY_BASE', '')}..{pin['sha']}")
    argv = [os.path.abspath(__file__), "run", "--table", a.table, "--log", a.log, "--projects", a.projects]
    argv += ["--owner", owner] if owner else []
    for x in ranges:
        argv += ["--range", x]
    return " ".join(shlex.quote(x) for x in argv)


def cmd_run(a):
    table = vl.parse_table(a.table)
    rows = vl.select(table["rows"], a.owner)
    if not rows:
        print(vl.message("ERROR", "no finish-table rows selected", f"at least one row owned by {a.owner}",
                         "0 rows", a.table, "code", "check the owner column, or pass --owner",
                         f"{vl.CONTRACT} §3.4"), file=sys.stderr)
        return vl.EXIT_EVAL
    scope = os.path.dirname(os.path.abspath(a.table))
    vl.require_at_matches(a.projects, [r["repo"] for r in rows])
    home = vl.evidence_home(scope)
    if home is not None:
        require_home(home, a.log, a.projects, a.table)
    refusal = refuse_placement(rows, a.log, a.projects, scope)
    if refusal:
        print(refusal, file=sys.stderr)
        return vl.EXIT_FAIL
    unit = a.owner.split("/")[0] if a.owner else rows[0]["owner"].split("/")[0]
    run_id = f"{unit}-{datetime.datetime.now(datetime.timezone.utc):%Y%m%dT%H%M%S}-{secrets.token_hex(2)}"
    # Per row, its own unit's base and reviewed head: a run with no --owner spans units (§4.3a).
    # An explicit --range (verify §2.3) is the operator's word for its repo: base and head both.
    explicit = {}
    for spec in a.range or []:
        repo, _, rng = spec.partition("=")
        if repo and ".." in rng:
            explicit[repo] = rng.split("..", 1)
    named = {vl.canonical_key(repo, a.projects) for repo, (_, h) in explicit.items() if h}
    unnamed = sorted({r["repo"] for r in rows if not r["is_judge"] and vl.canonical_key(r["repo"], a.projects)
                      in vl.lane_reviewed(scope, r["owner"].split("/")[0], a.projects) - named})
    if unnamed:
        print(vl.message("ERROR", "a repo reviewed in lanes has no named head", "--range for each, ending at the "
                         "head that holds every lane", ", ".join(unnamed), a.table, "tooling",
                         "add " + " ".join(f"--range {r}=<base>..<head>" for r in unnamed),
                         f"{vl.CONTRACT} §6.6"), file=sys.stderr)
        return vl.EXIT_EVAL
    ctx = {}

    def context(row):
        own = row["owner"].split("/")[0]
        if own not in ctx:
            bases = vl.scope_bases(scope, own)
            heads = vl.unit_heads(scope, own, a.projects)
            for repo, (b, h) in explicit.items():
                bases[repo] = b
                if h:
                    heads[vl.canonical_key(repo, a.projects)] = (h, "--range")
            ctx[own] = (bases, heads)
        bases, heads = ctx[own]
        return bases, heads.get(vl.canonical_key(row["repo"], a.projects), (None, None))

    pins = Pins()
    try:
        recs = []
        for r in rows:
            bases, head = context(r)
            recs.append(execute(r, a.projects, run_id, unit, table["revision"], bases, scope, pins, head))
    finally:
        pins.close()
    if home:
        for r in recs:
            r["evidence_home"] = home  # finalize owes this run a public summary (§7.4)
    recheck_placement(recs, a)  # the rows ran for minutes, and may have changed the destination
    os.makedirs(os.path.dirname(os.path.abspath(a.log)), exist_ok=True)
    with vl.locked(a.log):
        recheck_placement(recs, a)  # and again: the wait for the lock can be long
        vl.append_verified(a.log, recs)
    failed = False
    for r in recs:
        pin = r.get("pin") or {}
        at = f"  @ {pin['sha'][:10]} — {pin['source']}" if pin.get("sha") else (f"  · {pin['source']}" if pin else "")
        print(f"{r['result']:<21} {r['check_id']}  ({r['reason']}){at}" + (f"  on {r['machine']}" if r["job"] else ""))
        if r["command"] != "judge" and r["result"] != "pass":
            failed = True
            cause = "environment" if r["result"] in ("inconclusive", "verified-unreachable") else "code"
            print(vl.message("FAIL", f"`{r['check_id']}` did not pass", "exit 0 from the row's command",
                             f"{r['result']}: {r['reason']}", f"{r['repo']}/{r['dir']} @ {r['sha']} — "
                             f"`{r['command']}`", cause,
                             retry(r, a), DOCS))
    print(f"run_id: {run_id}  ({len(recs)} pending record(s) -> {a.log}; not a verdict until finalize + gate)")
    return vl.EXIT_FAIL if failed else vl.EXIT_PASS


# ---------- judged / finalize ------------------------------------------------------

def run_records(log, run_id):
    recs = [r for r in vl.read_jsonl(log) if r.get("run_id") == run_id]
    if not any(r["run_state"] == "pending" for r in recs):
        raise vl.ContractError(vl.message("ERROR", f"run `{run_id}` has no pending records",
                                          "a run started by `verify-run.py run`", "no such run",
                                          log, "tooling", f"verify-run.py run --log {log} ...", DOCS))
    return recs


def cmd_judged(a):
    recs = run_records(a.log, a.run_id)
    if any(r["run_state"] == "final" for r in recs):
        raise vl.ContractError(vl.message("ERROR", "run is already final", "a pending run",
                                          f"run {a.run_id} has a final record", a.log, "tooling",
                                          "start a new run", DOCS))
    if a.judge.startswith("none "):
        raise vl.ContractError(vl.message("ERROR", "a `none` judge cannot record verdicts",
                                          "`codex <model>`, `claude-fallback <reason>` or `claude-lean <reason>`", a.judge, "--judge",
                                          "tooling", f"verify-run.py finalize --log {a.log} --run-id {a.run_id} "
                                          f"--judge '{a.judge}'", f"{vl.CONTRACT} §4.6, §5.1"))
    pending = {r["check_id"] for r in recs if r["run_state"] == "pending"}
    try:
        with open(a.input, encoding="utf-8") as fh:
            text = fh.read()
        items = json.loads(text) if text.lstrip().startswith("[") else \
            [json.loads(x) for x in text.splitlines() if x.strip()]
        problems = []
        for it in items:
            if it.get("check_id") not in pending:
                problems.append(f"unknown check_id {it.get('check_id')!r}")
            if it.get("verdict") not in ("pass", "fail", "inconclusive"):
                problems.append(f"verdict {it.get('verdict')!r}")
            if not isinstance(it.get("rung_reached"), int) or not 0 <= it["rung_reached"] <= 5:
                problems.append(f"rung_reached {it.get('rung_reached')!r}")
            if not str(it.get("reason", "")).strip():
                problems.append(f"empty reason for {it.get('check_id')!r}")
        if not items:
            problems.append("no verdicts")
    except (OSError, ValueError, AttributeError) as exc:
        problems = [str(exc)]
    if problems:
        raise vl.ContractError(vl.message(
            "ERROR", "judge output is malformed — no judged records written",
            "{check_id, verdict: pass|fail|inconclusive, rung_reached: 0-5, reason} per owned check",
            "; ".join(problems[:5]), a.input, "tooling",
            f"finalize without a judge: verify-run.py finalize --log {a.log} --run-id {a.run_id} "
            f"--judge 'none malformed judge output'", f"{vl.CONTRACT} §4.4, §4.6"))
    recheck_placement([r for r in recs if r["run_state"] == "pending"], a)
    out = [{"schema": vl.SCHEMA, "ts": now(), "run_id": a.run_id, "run_state": "judged",
            "unit": recs[0]["unit"], "check_id": it["check_id"], "judge": a.judge,
            "verdict": it["verdict"], "rung_reached": it["rung_reached"], "reason": it["reason"]}
           for it in items]
    vl.append_verified(a.log, out)
    print(f"judged: {len(out)} record(s) for {a.run_id} (judge: {a.judge})")
    return vl.EXIT_PASS


def write_summary(path, final, pending):
    """This run's lines in the public summary (§7.4), replaced whole: safe to repeat, so a failed
    write is repaired by finalizing again. Every other line is kept as it is. Under the file's lock,
    so a concurrent finalize keeps its lines too. Atomic, so a failed write leaves the old file,
    then read back."""
    path = os.path.realpath(path)
    ours = [json.dumps(
        {"run_id": final["run_id"], "unit": final["unit"], "check_id": cid, "class": pending[cid]["class"],
         "rung_required": pending[cid]["rung_required"], "rung_reached": res["rung_reached"],
         "result": res["result"], "judge": final["judge"], "ts": final["ts"], "sha": pending[cid]["sha"]},
        ensure_ascii=False, sort_keys=True)
        for cid, res in final["results"].items()]  # §7.2: these fields and no others

    def is_ours(line):
        try:
            return json.loads(line).get("run_id") == final["run_id"]
        except (ValueError, AttributeError):
            return False  # not a record of any run: kept, never destroyed

    def merge():
        old = []
        if os.path.exists(path):
            with open(path, encoding="utf-8") as fh:
                old = [x for x in fh.read().split("\n") if x.strip()]
        text = "".join(x + "\n" for x in [x for x in old if not is_ours(x)] + ours)
        tmp = f"{path}.{secrets.token_hex(4)}.tmp"  # unique: no other writer can hold or replace it
        try:
            with open(tmp, "x", encoding="utf-8") as fh:
                fh.write(text)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        with open(path, encoding="utf-8") as fh:
            return None if fh.read() == text else "different content on read-back"

    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with vl.locked(path):
            found = merge()
    except (OSError, ValueError) as exc:
        found = str(exc)
    if found:
        raise vl.ContractError(vl.message(
            "ERROR", "the public summary was not written", f"run {final['run_id']}'s §7.2 lines in the file",
            found, path, "environment", "fix the cause, then run the same finalize again: the run is final and "
            "keeps its verdict, only the summary is rewritten", f"{vl.CONTRACT} §7.4"))
    print(f"public summary: {path}")


def cmd_finalize(a):
    recs = run_records(a.log, a.run_id)
    done = next((r for r in recs if r["run_state"] == "final"), None)
    if done and not any(r.get("evidence_home") for r in recs):
        raise vl.ContractError(vl.message("ERROR", "run is already final", "one final record per run",
                                          f"run {a.run_id} already finalized", a.log, "tooling",
                                          "start a new run to change the verdict", f"{vl.CONTRACT} §4.1"))
    pending = {}
    for r in recs:
        if r["run_state"] == "pending":
            pending[r["check_id"]] = r
    judged = {}
    for r in recs:
        if r["run_state"] == "judged":
            judged[r["check_id"]] = r  # latest judged record per check wins
    lines = {r["judge"] for r in judged.values()}
    if done:
        judge = done["judge"]
    elif len(lines) > 1:
        raise vl.ContractError(vl.message("ERROR", "judged records disagree on the judge", "one judge per run",
                                          ", ".join(sorted(lines)), a.log, "tooling", "start a new run", DOCS))
    elif lines:
        judge = lines.pop()
    elif a.judge and a.judge.startswith("none "):
        judge = a.judge
    else:
        raise vl.ContractError(vl.message("ERROR", "no judge verdicts and no `--judge 'none <reason>'`",
                                          "judged records, or an explicit `none <reason>` judge line",
                                          a.judge or "nothing", a.log, "tooling",
                                          f"verify-run.py finalize --log {a.log} --run-id {a.run_id} "
                                          "--judge 'none <why the judge did not run>'", f"{vl.CONTRACT} §4.6"))
    recorded = next((p["evidence_home"] for p in pending.values() if p.get("evidence_home")), None)
    scope = os.path.dirname(os.path.abspath(a.table)) if a.table else None
    if recorded != (vl.evidence_home(scope) if scope else None):
        raise vl.ContractError(vl.message(
            "ERROR", "finalize cannot place this run's public summary", "--table naming the finish table whose "
            f"**Evidence:** line the run used ({recorded or 'none'})", a.table or "no --table", a.log, "tooling",
            "pass the --table the run was given; if its **Evidence:** line changed since, start a new run",
            f"{vl.CONTRACT} §7.4"))
    recheck_placement(pending.values(), a)
    results = done["results"] if done else {cid: vl.authority(p, judged.get(cid)) for cid, p in pending.items()}
    revs = {p["table_rev"] for p in pending.values()}
    final = done or {"schema": vl.SCHEMA, "ts": now(), "run_id": a.run_id, "run_state": "final",
             "unit": next(iter(pending.values()))["unit"], "judge": judge, "table_rev": max(revs),
             "results": results}
    if done:
        print(f"already final: {a.run_id} keeps its verdict; rewriting its public summary only")
    else:
        vl.append_verified(a.log, [final])
    if recorded:
        write_summary(os.path.join(scope, "artifacts", f"verify-{final['unit']}-summary.jsonl"), final, pending)
    for cid, res in results.items():
        print(f"{res['result']:<21} {cid}  rung {res['rung_reached']}  ({res['reason']})")
    print(f"final: {a.run_id}  judge: {judge}")
    return vl.EXIT_FAIL if any(r["result"] != "pass" for r in results.values()) else vl.EXIT_PASS


def cmd_log_path(a):
    # /closeout writes the handoff by hand after this call, so it is refused here
    vl.evidence_file(a.scope, f"feature-map-handoff-{a.unit}.md", a.projects)
    log = f"verify-{a.unit}.jsonl"
    vl.evidence_file(a.scope, log, a.projects)
    print(os.path.join(vl.evidence_dir(a.scope, a.projects), log))
    return vl.EXIT_PASS


# ---------- entry ------------------------------------------------------------------

def main(argv):
    ap = argparse.ArgumentParser(description="Verification runner (templates/verify-contracts.md §4).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--table", required=True)
    r.add_argument("--log", required=True)
    r.add_argument("--owner")
    r.add_argument("--projects", default=vl.PROJECTS)
    r.add_argument("--range", action="append", help="REPO=BASE..REV: the unit's base for REPO over the ledger, and REV the head its rows run at (§4.3a)")
    j = sub.add_parser("judged")
    j.add_argument("--log", required=True)
    j.add_argument("--run-id", required=True)
    j.add_argument("--judge", required=True)
    j.add_argument("--input", required=True)
    j.add_argument("--projects", default=vl.PROJECTS)
    f = sub.add_parser("finalize")
    f.add_argument("--log", required=True)
    f.add_argument("--run-id", required=True)
    f.add_argument("--judge")
    f.add_argument("--table")
    f.add_argument("--projects", default=vl.PROJECTS)
    g = sub.add_parser("log-path")
    g.add_argument("--scope", required=True)
    g.add_argument("--unit", required=True)
    g.add_argument("--projects", default=vl.PROJECTS)
    try:
        a = ap.parse_args(argv)
    except SystemExit as exc:
        return vl.EXIT_USAGE if exc.code else vl.EXIT_PASS
    if getattr(a, "judge", None) and not vl.JUDGE_LINE.match(a.judge):
        print(vl.message("ERROR", "judge line is malformed", "`codex <model>`, `claude-fallback <reason>`, "
                         "`claude-lean <reason>` or `none <reason>`", a.judge, "--judge", "tooling", "pass a well-formed judge line",
                         f"{vl.CONTRACT} §4.6"), file=sys.stderr)
        return vl.EXIT_USAGE
    try:
        if a.cmd in ("judged", "finalize"):
            # each reads the run's records, then appends: one at a time, or a read-back sees another's line
            with vl.locked(a.log):
                return {"judged": cmd_judged, "finalize": cmd_finalize}[a.cmd](a)
        return {"run": cmd_run, "log-path": cmd_log_path}[a.cmd](a)
    except vl.ContractError as exc:
        print(exc.msg, file=sys.stderr)
        return vl.EXIT_EVAL


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
