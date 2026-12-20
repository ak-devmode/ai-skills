"""ship_lib.py — /ship's adapters and formats (scope 11 D50). Not a CLI; ship.py is.

Approach: everything the engine (ship.py) observes or mutates outside its own process goes
through one of three adapters, so the tests run the engine over real git with fakes for the
rest:
  * Git      — git subprocesses against a repo checkout; pushes carry a timeout (a hung
               1Password SSH agent stalls a push silently) and fetches are explicit.
  * GitHub   — the gh CLI: PRs, checks, reruns, update-branch, merge, CD runs, rulesets
               (rulesets through rules_lib, D34). Merges are always merge commits: the `-x`
               trailers and the heal's ancestry depend on it.
  * Host     — the serving state of a service on an env, read over SSM under the deploy's
               nginx-edit flock (D58); `judge_proof` decides on it, pure.
It also owns three formats, one module each (D52): ship.toml (a TOML subset — tables, dotted
headers, strings, ints, bools, nested arrays — parsed here so Python 3.9 needs no tomllib),
the progress.md PR block, and the run lock (a parentless commit at refs/ship/lock in each repo
the run touches, D59: creation is exclusive because any update of it is non-fast-forward).
"""
import fnmatch
import hashlib
import json
import os
import re
import socket
import subprocess
import time

LOCK_REF = "refs/ship/lock"
PICKED = re.compile(r"\(cherry picked from commit ([0-9a-f]{40})\)")
PR_MERGE = re.compile(r"Merge pull request #(\d+)")
MIGRATION = re.compile(r"(^|/)migrations?/|\.sql$")


class Stop(Exception):
    """A condition the engine cannot proceed past; the message names the cause and the fix."""


# ---------------------------------------------------------------- TOML subset


def _skip(t, i, nl=True):
    while i < len(t):
        c = t[i]
        if c in " \t\r" or (nl and c == "\n"):
            i += 1
        elif c == "#":
            j = t.find("\n", i)
            i = len(t) if j < 0 else j
        else:
            break
    return i


def _keypath(s):
    out = []
    for part in re.findall(r'"[^"]*"|[^.]+', s.strip()):
        part = part.strip()
        out.append(part[1:-1] if part.startswith('"') else part)
    if not out or not all(out):
        raise ValueError(f"bad key {s!r}")
    return out


def _val(t, i):
    i = _skip(t, i, nl=False)
    c = t[i:i + 1]
    if c == '"':
        return json.JSONDecoder().raw_decode(t, i)
    if c == "'":
        j = t.index("'", i + 1)
        return t[i + 1:j], j + 1
    if c == "[":
        arr, i = [], i + 1
        while True:
            i = _skip(t, i)
            if t[i:i + 1] == "]":
                return arr, i + 1
            v, i = _val(t, i)
            arr.append(v)
            i = _skip(t, i)
            if t[i:i + 1] == ",":
                i += 1
            elif t[i:i + 1] != "]":
                raise ValueError(f"bad array at {i}")
    m = re.compile(r"true|false|[+-]?\d+").match(t, i)
    if not m:
        raise ValueError(f"bad value at {i}: {t[i:i + 20]!r}")
    v = m.group(0)
    return (v == "true") if v in ("true", "false") else int(v), m.end()


def toml_loads(text):
    """The TOML subset ship.toml uses. Raises ValueError on anything outside it."""
    root, cur, i = {}, None, 0
    cur = root
    while True:
        i = _skip(text, i)
        if i >= len(text):
            return root
        if text[i] == "[":
            j = text.index("]", i)
            cur = root
            for k in _keypath(text[i + 1:j]):
                cur = cur.setdefault(k, {})
            i = j + 1
            continue
        j = text.index("=", i)
        path = _keypath(text[i:j])
        v, i = _val(text, j + 1)
        tbl = cur
        for k in path[:-1]:
            tbl = tbl.setdefault(k, {})
        if path[-1] in tbl:
            raise ValueError(f"duplicate key {'.'.join(path)}")
        tbl[path[-1]] = v


def _tv(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    return "[" + ", ".join(_tv(x) for x in v) + "]"


def _key(k):
    return k if re.fullmatch(r"[A-Za-z0-9_-]+", k) else json.dumps(k)


def toml_dumps(doc, header=""):
    """ship.toml text: scalars and arrays first, then each table under a dotted header."""
    out = [header.rstrip("\n")] if header else []

    def emit(tbl, path):
        scal = [(k, v) for k, v in tbl.items() if not isinstance(v, dict)]
        if path and (scal or not any(isinstance(v, dict) for v in tbl.values())):
            out.append(f"\n[{'.'.join(_key(p) for p in path)}]")
        out.extend(f"{_key(k)} = {_tv(v)}" for k, v in scal)
        for k, v in tbl.items():
            if isinstance(v, dict):
                emit(v, path + [k])

    emit(doc, [])
    return "\n".join(out).lstrip("\n") + "\n"


# ---------------------------------------------------------------- PR block (progress.md)

BLOCK_BEGIN = "<!-- ship:prblock:begin -->"
BLOCK_END = "<!-- ship:prblock:end -->"
BLOCK_HEAD = ["Repo", "PR", "Unit", "Title"]
BLOCK_SECTION = ("## PR block\n\nScript-owned (`ship.py prblock`): `/plan` adds a row per PR it opens, "
                 "`/ship` updates the level cells at each level boundary. Do not hand-edit.\n\n")


def _cells(line):
    s = line.strip()
    if not (s.startswith("|") and s.endswith("|")):
        raise ValueError(f"PR block row is not a table row: {line!r}")
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", s[1:-1])]


def prblock_parse(text):
    """(levels, rows) from the block in a progress.md; rows are dicts with repo, pr (int), unit,
    title, cells {level: text}. None when the file has no block. ValueError on a malformed one."""
    if BLOCK_BEGIN not in text:
        return None
    body = text.split(BLOCK_BEGIN, 1)[1]
    if BLOCK_END not in body:
        raise ValueError("PR block has no end marker")
    lines = [ln for ln in body.split(BLOCK_END, 1)[0].splitlines() if ln.strip()]
    if len(lines) < 2:
        raise ValueError("PR block has no header")
    head = _cells(lines[0])
    if head[:4] != BLOCK_HEAD or len(head) < 5:
        raise ValueError(f"PR block header {head} is not {BLOCK_HEAD} + levels")
    levels, rows = head[4:], []
    for ln in lines[2:]:
        c = _cells(ln)
        if len(c) != len(head) or not re.fullmatch(r"#\d+", c[1]):
            raise ValueError(f"PR block row malformed: {ln!r}")
        rows.append({"repo": c[0], "pr": int(c[1][1:]), "unit": c[2], "title": c[3],
                     "cells": {lv: ("" if v == "-" else v) for lv, v in zip(levels, c[4:])}})
    return levels, rows


def prblock_render(levels, rows):
    esc = lambda s: (s or "-").replace("|", "\\|")  # noqa: E731
    out = [BLOCK_BEGIN, "| " + " | ".join(BLOCK_HEAD + levels) + " |",
           "|" + "---|" * (len(BLOCK_HEAD) + len(levels))]
    for r in rows:
        out.append("| " + " | ".join([esc(r["repo"]), f"#{r['pr']}", esc(r["unit"]), esc(r["title"])]
                                     + [esc(r["cells"].get(lv, "")) for lv in levels]) + " |")
    return "\n".join(out + [BLOCK_END])


def prblock_write(text, levels, rows):
    """text with its block replaced by (levels, rows), or the section appended when absent."""
    block = prblock_render(levels, rows)
    if BLOCK_BEGIN not in text:
        return text.rstrip("\n") + "\n\n" + BLOCK_SECTION + block + "\n"
    pre, rest = text.split(BLOCK_BEGIN, 1)
    return pre + block + rest.split(BLOCK_END, 1)[1]


def prblock_add(text, levels, repo, pr, unit, title):
    parsed = prblock_parse(text)
    have, rows = parsed if parsed else (levels, [])
    if any(r["repo"] == repo and r["pr"] == pr for r in rows):
        return text
    rows.append({"repo": repo, "pr": pr, "unit": unit, "title": title, "cells": {}})
    return prblock_write(text, have, rows)


def prblock_set(text, repo, pr, level, value):
    parsed = prblock_parse(text)
    if not parsed:
        raise ValueError("no PR block")
    levels, rows = parsed
    if level not in levels:
        raise ValueError(f"level {level} not in the block ({', '.join(levels)})")
    row = next((r for r in rows if r["repo"] == repo and r["pr"] == pr), None)
    if row is None:
        raise ValueError(f"no row {repo} #{pr}")
    row["cells"][level] = value
    return prblock_write(text, levels, rows)


# ---------------------------------------------------------------- git


class Git:
    """git against one checkout. run() raises Stop on failure unless check=False."""

    def __init__(self, path, push_timeout=120):
        self.path, self.push_timeout = path, push_timeout

    def run(self, *args, check=True, timeout=300, inp=None):
        try:
            p = subprocess.run(["git", "-C", self.path, *args], capture_output=True, text=True,
                               input=inp, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise Stop(f"git {args[0]} in {self.path} hung over {timeout}s") from None
        if check and p.returncode:
            raise Stop(f"git {' '.join(args[:3])} failed in {self.path}: {(p.stderr or p.stdout).strip()[:300]}")
        return p if not check else p.stdout.strip()

    def ok(self, *args):
        return self.run(*args, check=False).returncode == 0

    def push(self, *args):
        """git push origin <args>; a hang past push_timeout STOPs with the usual cause."""
        try:
            p = subprocess.run(["git", "-C", self.path, "push", "-q", "origin", *args], capture_output=True,
                               text=True, timeout=self.push_timeout)
        except subprocess.TimeoutExpired:
            raise Stop(f"push to {os.path.basename(self.path)} hung over {self.push_timeout}s — unlock the "
                       "1Password SSH agent (or fix the remote), then resume") from None
        return p.returncode == 0, (p.stderr or p.stdout).strip()

    def fetch(self):
        self.run("fetch", "-q", "--prune", "origin", "+refs/heads/*:refs/remotes/origin/*", timeout=300)

    def tip(self, ref):
        p = self.run("rev-parse", "-q", "--verify", f"{ref}^{{commit}}", check=False)
        return p.stdout.strip() if p.returncode == 0 else None


# ---------------------------------------------------------------- lock (D59)


def lock_read(g):
    """(oid, {run, owner, host, expires}) of the remote lock, or (None, None) when free."""
    out = g.run("ls-remote", "origin", LOCK_REF, timeout=120)
    if not out:
        return None, None
    oid = out.split()[0]
    g.run("fetch", "-q", "origin", f"+{LOCK_REF}:refs/ship/remote-lock", timeout=120)
    try:
        return oid, json.loads(g.run("log", "-1", "--format=%B", oid))
    except ValueError:
        return oid, {"run": "?", "owner": "?", "host": "?", "expires": 0}


def lock_take(g, run, owner, hours, now=None):
    """Take the repo's lock for `run`, or adopt it when this run on this host holds it.
    Raises Stop naming the holder otherwise. Returns the lock's oid."""
    now = now or time.time()
    me = {"run": run, "owner": owner, "host": socket.gethostname(), "expires": int(now + hours * 3600)}
    empty = g.run("hash-object", "-t", "tree", "-w", "--stdin", inp="")
    oid = g.run("commit-tree", empty, "-m", json.dumps(me, sort_keys=True))
    ok, _ = g.push(f"{oid}:{LOCK_REF}")
    if ok:
        return oid
    held, info = lock_read(g)
    if held and info.get("run") == run and info.get("host") == me["host"]:
        return held
    if held is None:
        raise Stop(f"lock push to {os.path.basename(g.path)} refused and no lock is held — retry")
    age = "expired" if info.get("expires", 0) < now else f"expires {time.strftime('%Y-%m-%d %H:%M', time.localtime(info.get('expires', 0)))}"
    raise Stop(f"{os.path.basename(g.path)} is locked by run {info.get('run')} ({info.get('owner')} on "
               f"{info.get('host')}, {age}) — wait, resume it on {info.get('host')}, or break it with "
               f"ship.py unlock --force")


def lock_release(g, oid):
    """Delete the lock only if it is still `oid` (expected-OID release)."""
    ok, err = g.push(f"--force-with-lease={LOCK_REF}:{oid}", f":{LOCK_REF}")
    return ok


# ---------------------------------------------------------------- intent (prod gate, D42)


def intent_hash(intent):
    """sha256 over the canonical intent: scopes, PRs per repo, repos, migrations — not tips."""
    canon = {"scopes": sorted(intent["scopes"]), "repos": sorted(intent["prs"]),
             "prs": {r: sorted(p) for r, p in sorted(intent["prs"].items())},
             "migrations": sorted(intent["migrations"])}
    return hashlib.sha256(json.dumps(canon, sort_keys=True).encode()).hexdigest()


# ---------------------------------------------------------------- CD paths (D41)


def _glob_rx(g):
    rx, i = "", 0
    while i < len(g):
        if g.startswith("**", i):
            rx, i = rx + ".*", i + 2
            if g[i:i + 1] == "/":
                rx, i = rx[:-2] + "(?:.*/)?", i + 1
        elif g[i] == "*":
            rx, i = rx + "[^/]*", i + 1
        elif g[i] == "?":
            rx, i = rx + "[^/]", i + 1
        else:
            rx, i = rx + re.escape(g[i]), i + 1
    return re.compile(rx + r"\Z")


def cd_filters(workflow_text):
    """({branches}, [paths], [paths-ignore]) of a workflow's `on: push:` trigger, from its text
    (the few shapes the fleet uses); None when it has no push trigger."""
    lines = workflow_text.splitlines()
    try:
        start = next(i for i, ln in enumerate(lines) if re.match(r"\s*push:\s*$", ln))
    except StopIteration:
        return None
    ind = len(lines[start]) - len(lines[start].lstrip())
    out, key = {"branches": [], "paths": [], "paths-ignore": []}, None
    for ln in lines[start + 1:]:
        if not ln.strip() or ln.strip().startswith("#"):
            continue
        if len(ln) - len(ln.lstrip()) <= ind:
            break
        m = re.match(r"\s*(branches|paths|paths-ignore):\s*(\[.*\])?\s*$", ln)
        if m:
            key = m.group(1)
            if m.group(2):
                out[key] += [x.strip().strip("'\"") for x in m.group(2)[1:-1].split(",") if x.strip()]
            continue
        m = re.match(r"\s*-\s*['\"]?([^'\"]+)['\"]?\s*$", ln)
        if m and key:
            out[key].append(m.group(1))
        elif re.match(r"\s*[\w-]+:", ln):
            key = None
    return set(out["branches"]), out["paths"], out["paths-ignore"]


def deploy_expected(filters, branch, files):
    """Does a push of `files` to `branch` trigger CD? filters is cd_filters() output."""
    if filters is None:
        return False
    branches, paths, ignore = filters
    if branches and not any(fnmatch.fnmatchcase(branch, b) for b in branches):
        return False
    if paths:
        return any(_glob_rx(p).match(f) for f in files for p in paths)
    if ignore:
        return any(not any(_glob_rx(p).match(f) for p in ignore) for f in files)
    return bool(files)


# ---------------------------------------------------------------- deploy proof (D45, D58)


def judge_proof(obs, merge_sha, migrates):
    """(ok, reason) for a serving-state observation:
      {"flock": bool, "upstreams": [{"name", "port", "file_mtime", "worker_start", "image",
       "healthy"}], "sync": "ok"|other|None}
    Proven only when read under the nginx-edit flock, every upstream's file is loaded (the
    nginx worker started after the file's mtime), and its container runs the merge commit's
    `sha-<7>` tag and is healthy; a migrating service also needs DEPLOY_STATE SYNC ok."""
    want = f"sha-{merge_sha[:7]}"
    if not obs or not obs.get("flock"):
        return False, "serving state not read under the nginx-edit flock (a deploy is mid-swap)"
    ups = obs.get("upstreams") or []
    if not ups:
        return False, "no upstream read"
    for u in ups:
        if not (u.get("worker_start") or 0) > (u.get("file_mtime") or 0):
            return False, f"upstream {u.get('name')}: file newer than the nginx workers (not loaded — mid-swap)"
        if not str(u.get("image") or "").split(":")[-1].startswith(want):
            return False, f"upstream {u.get('name')} serves {u.get('image') or 'nothing'}, want {want} (rollback?)"
        if not u.get("healthy"):
            return False, f"upstream {u.get('name')} ({want}) fails its health check"
    if migrates and obs.get("sync") != "ok":
        return False, f"DEPLOY_STATE SYNC is {obs.get('sync') or 'unread'}, not ok (tenant migration sync)"
    return True, f"{len(ups)} upstream(s) serve {want}, healthy"


# Runs on the host via SSM, under the deploy's shared flock. Prints one JSON object.
HOST_SCRIPT = r"""
exec 9>{lock}
flock -w 120 9 || {{ echo '{{"flock": false}}'; exit 0; }}
python3 - <<'PY'
import glob, json, os, re, subprocess, urllib.request
def sh(c):
    return subprocess.run(c, shell=True, capture_output=True, text=True).stdout.strip()
pid = sh("cat {pidfile}")
workers = [int(p) for p in sh(f"pgrep -P {{pid}}").split()] if pid else []
wstart = min((os.stat(f"/proc/{{w}}").st_mtime for w in workers), default=0)
ps = sh("docker ps --format '{{{{.Image}}}}|{{{{.Ports}}}}'").splitlines()
ups = []
for f in glob.glob("{conf}"):
    for port in re.findall(r"server\s+[\w.]+:(\d+)", open(f).read()):
        img = next((l.split("|")[0] for l in ps if f":{{port}}->" in l), "")
        if "{health}" == "grpc":
            ok = subprocess.run(["grpc_health_probe", f"-addr=127.0.0.1:{{port}}"], capture_output=True).returncode == 0
        else:
            try:
                ok = urllib.request.urlopen(f"http://127.0.0.1:{{port}}{health}", timeout=5).status == 200
            except Exception:
                ok = False
        ups.append({{"name": f"{{os.path.basename(f)}}:{{port}}", "port": int(port), "file_mtime": os.stat(f).st_mtime,
                    "worker_start": wstart, "image": img, "healthy": ok}})
print(json.dumps({{"flock": True, "upstreams": ups}}))
PY
"""


def sh(cmd, timeout=300):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return 127, "", str(e)
    return p.returncode, p.stdout, p.stderr


class Host:
    """Serving state over SSM (the real adapter; tests use a fake with the same `serving`)."""

    def __init__(self, deploy_cfg):
        self.cfg = deploy_cfg

    def serving(self, env, repo_cfg):
        host = (self.cfg.get("hosts") or {}).get(env)
        if not host:
            raise Stop(f"no deploy host for {env} in ship.toml [deploy.hosts]")
        script = HOST_SCRIPT.format(lock=self.cfg.get("flock", "/var/lock/nginx-edit.lock"),
                                    pidfile=self.cfg.get("nginx_pid", "/run/nginx.pid"),
                                    conf=repo_cfg.get("upstream_conf", ""), health=repo_cfg.get("health", "/health"))
        rc, cid, err = sh(["aws", "ssm", "send-command", "--instance-ids", host, "--document-name",
                           "AWS-RunShellScript", "--parameters", json.dumps({"commands": [script]}),
                           "--query", "Command.CommandId", "--output", "text"])
        if rc:
            raise Stop(f"ssm send-command to {host}: {err.strip()[:200]}")
        for _ in range(60):
            time.sleep(3)
            rc, out, _ = sh(["aws", "ssm", "get-command-invocation", "--command-id", cid.strip(), "--instance-id",
                             host, "--query", "[Status,StandardOutputContent]", "--output", "json"])
            if rc == 0:
                status, text = json.loads(out)
                if status in ("Success", "Failed", "Cancelled", "TimedOut"):
                    try:
                        obs = json.loads(text.strip().splitlines()[-1])
                    except (ValueError, IndexError):
                        raise Stop(f"serving read on {host} returned no JSON ({status})") from None
                    obs["sync"] = self.sync(env, repo_cfg)
                    return obs
        raise Stop(f"serving read on {host} did not finish")

    def sync(self, env, repo_cfg):
        name = repo_cfg.get("sync_param")
        if not name:
            return None
        rc, out, _ = sh(["aws", "ssm", "get-parameter", "--name", name.format(env=env), "--query",
                         "Parameter.Value", "--output", "text"])
        m = re.search(r"SYNC=(\w+)", out) if rc == 0 else None
        return m.group(1).lower() if m else None


# ---------------------------------------------------------------- GitHub


class GitHub:
    """The gh CLI. Every method returns plain data; a gh failure raises Stop unless noted."""

    PR = "number,state,headRefName,headRefOid,baseRefName,mergeCommit,mergeStateStatus,reviewDecision,title"

    def gh(self, *args):
        return sh(["gh", *args], timeout=300)

    def _json(self, *args):
        rc, out, err = self.gh(*args)
        if rc:
            raise Stop(f"gh {' '.join(args[:3])}: {err.strip()[:200]}")
        return json.loads(out or "null")

    def login(self):
        rc, out, _ = self.gh("api", "user", "--jq", ".login")
        return out.strip() if rc == 0 else None

    @staticmethod
    def _pr(d):
        if not d:
            return None
        d = dict(d)
        d["mergeCommit"] = (d.get("mergeCommit") or {}).get("oid")
        return d

    def pr_view(self, slug, n):
        return self._pr(self._json("pr", "view", str(n), "-R", slug, "--json", self.PR))

    def pr_find(self, slug, head):
        rows = self._json("pr", "list", "-R", slug, "--head", head, "--state", "all", "--json", self.PR, "-L", "5")
        return self._pr(rows[0]) if rows else None

    def pr_search(self, slug, text):
        return self._json("pr", "list", "-R", slug, "--state", "merged", "--search", text, "--json",
                          "number,title,baseRefName", "-L", "20")

    def pr_create(self, slug, base, head, title, body):
        rc, out, err = self.gh("pr", "create", "-R", slug, "--base", base, "--head", head, "--title", title,
                               "--body", body)
        if rc:
            raise Stop(f"PR create {slug} {head}->{base}: {err.strip()[:200]}")
        return int(out.strip().rstrip("/").rsplit("/", 1)[-1])

    def checks(self, slug, n):
        """[{name, state, run_id}] — state SUCCESS / FAILURE / PENDING / SKIPPED / ..."""
        rc, out, err = self.gh("pr", "checks", str(n), "-R", slug, "--json", "name,state,link")
        if rc and not out.strip().startswith("["):
            if "no checks reported" in err:
                return []
            raise Stop(f"gh pr checks {slug}#{n}: {err.strip()[:200]}")
        rows = json.loads(out or "[]")
        for r in rows:
            m = re.search(r"/actions/runs/(\d+)", r.get("link") or "")
            r["run_id"] = m.group(1) if m else None
        return rows

    def failed_log(self, slug, run_id):
        rc, out, _ = self.gh("run", "view", str(run_id), "-R", slug, "--log-failed")
        return out[-20000:] if rc == 0 else ""

    def rerun(self, slug, run_id):
        self.gh("run", "rerun", str(run_id), "-R", slug, "--failed")

    def update_branch(self, slug, n):
        rc, _, err = self.gh("api", "-X", "PUT", f"repos/{slug}/pulls/{n}/update-branch")
        if rc:
            raise Stop(f"update-branch {slug}#{n}: {err.strip()[:200]}")

    def merge(self, slug, n, admin):
        rc, _, err = self.gh("pr", "merge", str(n), "-R", slug, "--merge", *(["--admin"] if admin else []))
        return rc == 0, err.strip()[:200]

    def cd_run(self, slug, branch, sha, workflow):
        rows = self._json("run", "list", "-R", slug, "--branch", branch, "-w", os.path.basename(workflow), "-L", "20",
                          "--json", "headSha,status,conclusion")
        run = next((r for r in rows if r.get("headSha") == sha), None)
        if not run:
            return None
        if run.get("status") != "completed":
            return "pending"
        return "success" if run.get("conclusion") == "success" else "failure"

    def pr_checks_green(self, slug, n):
        rows = self.checks(slug, n)
        return bool(rows) and all(r["state"] in ("SUCCESS", "SKIPPED", "NEUTRAL") for r in rows)

    def develop_merge(self, repo_path, pr, scope, unit):
        """feature->develop through driver-merge.py's gates (D43); (ok, last line)."""
        here = os.path.dirname(os.path.abspath(__file__))
        rc, out, err = sh(["python3", os.path.join(here, "driver-merge.py"), "merge", "--repo", repo_path,
                           "--pr", str(pr), "--scope", scope, "--unit", unit, "--driver", "--method", "merge"],
                          timeout=1800)
        tail = (out.strip().splitlines() or [err.strip()])[-1:]
        return rc == 0, (tail[0] if tail else "")
