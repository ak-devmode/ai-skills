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
import contextlib
import fcntl
import fnmatch
import hashlib
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rules_lib  # noqa: E402 — the shared sanitizer (11.1-r3-01)

LOCK_REF = "refs/ship/lock"
PICKED = re.compile(r"\(cherry picked from commit ([0-9a-f]{40})\)")
PR_MERGE = re.compile(r"Merge pull request #(\d+)")
MIGRATION = re.compile(r"(^|/)migrations?/|\.sql$")


class Stop(Exception):
    """A condition the engine cannot proceed past; the message names the cause and the fix.
    Credentials git or gh echo (remote URLs, tokens) are redacted from it (11.1-r1-19)."""

    def __init__(self, msg=""):
        super().__init__(redact(str(msg)))


SECRET, redact = rules_lib.SECRET, rules_lib.redact


def clip(text, n):
    """Redact, THEN keep n chars (negative n keeps the tail). Truncating first can cut a
    credential's `://` or `@` marker and leave the secret readable (11.1-r2-06)."""
    t = redact((text or "").strip())
    return t[n:] if n < 0 else t[:n]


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
                 "`/promote` updates the level cells at each level boundary. Do not hand-edit.\n\n")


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
    sep = _cells(lines[1])
    if len(sep) != len(head) or not all(re.fullmatch(r":?-{3,}:?", c) for c in sep):
        raise ValueError(f"PR block separator {lines[1]!r} does not match its {len(head)}-column header")
    for ln in lines[2:]:
        c = _cells(ln)
        if len(c) != len(head) or not re.fullmatch(r"#\d+", c[1]):
            raise ValueError(f"PR block row malformed: {ln!r}")
        # every cell renders empty as "-", so every cell reads "-" back as empty (11.1-r1-32)
        rows.append({"repo": c[0], "pr": int(c[1][1:]), "unit": "" if c[2] == "-" else c[2],
                     "title": "" if c[3] == "-" else c[3],
                     "cells": {lv: ("" if v == "-" else v) for lv, v in zip(levels, c[4:])}})
    return levels, rows


def prblock_render(levels, rows):
    esc = lambda s: (s or "-").replace("|", "\\|")  # noqa: E731
    out = [BLOCK_BEGIN, "| " + " | ".join(BLOCK_HEAD + levels) + " |",
           "|" + "---|" * (len(BLOCK_HEAD) + len(levels))]  # parse checks this width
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


def prblock_edit(path, fn):
    """Apply fn(text) -> text to a progress.md under an exclusive lock, written by atomic rename:
    concurrent /plan lanes and a running /promote never lose each other's rows, and a kill
    never truncates the file (11.1-r1-20)."""
    if not os.path.isfile(path):
        raise Stop(f"{path}: no such progress.md")
    path = os.path.realpath(path)
    lk = os.path.join(os.path.expanduser(os.environ.get("SHIP_HOME") or "~/.cache/ship"), "locks",
                      hashlib.sha256(path.encode()).hexdigest()[:16] + ".lock")
    os.makedirs(os.path.dirname(lk), exist_ok=True)
    with open(lk, "a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        with open(path) as fh:
            new = fn(fh.read())
        fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".progress.")
        try:
            with os.fdopen(fd, "w") as fh:
                fh.write(new)
            os.chmod(tmp, os.stat(path).st_mode & 0o777)
            os.replace(tmp, path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise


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
            raise Stop(f"git {' '.join(args[:3])} failed in {self.path}: {clip(p.stderr or p.stdout, 300)}")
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


PUSH_KEYS = ("branches", "branches-ignore", "paths", "paths-ignore", "tags", "tags-ignore")


def _push_unreadable(why):
    return Stop(f"CD workflow push trigger unreadable ({why}) — rewrite it in a plain shape or fix "
                "cd_workflow in ship.toml")


def _flow_list(v):
    """`[a, 'b']` or a bare scalar -> ['a', 'b']; anything else (anchors, tags, maps) raises."""
    v = v.strip()
    if v.startswith("[") and v.endswith("]"):
        items = [x.strip().strip("'\"") for x in v[1:-1].split(",") if x.strip()]
    elif len(v) >= 2 and v[0] in "'\"" and v[-1] == v[0]:
        items = [v[1:-1]]
    elif re.fullmatch(r"[^\s&*!|>{}\[\]'\"#%@`][^\s{}\[\]]*", v):
        items = [v]
    else:
        raise _push_unreadable(f"value {v[:40]!r}")
    if any(x.startswith("!") or not x for x in items):
        raise _push_unreadable(f"negated or empty pattern in {v[:40]!r}")
    return items


def cd_filters(workflow_text):
    """{branches, branches-ignore, paths, paths-ignore, tags, tags-ignore} of a workflow's
    `on: push` trigger read from its text, or None when the workflow has no push trigger.
    Shapes read: `on: push`, `on: [push, ...]`, `on:` as a list or a block whose `push:` is
    empty, a flow map, or a block of the six filter keys (flow lists or `- item` lines). Any
    other shape raises Stop: a push trigger this reader cannot read is never "no deploy"
    (11.1-r1-10)."""
    lines = []
    for ln in workflow_text.splitlines():
        if ln.lstrip().startswith("#"):
            ln = ""
        lines.append(re.sub(r"\s+#.*$", "", ln).rstrip())
    on = next((i for i, ln in enumerate(lines) if re.match(r"""^(?:on|'on'|"on"|true):""", ln)), None)
    if on is None:
        raise _push_unreadable("no top-level on: key")
    out = {k: [] for k in PUSH_KEYS}
    inline = lines[on].split(":", 1)[1].strip()
    if inline:
        if inline.startswith("{"):
            raise _push_unreadable("on: as a flow map")
        return out if "push" in _flow_list(inline) else None
    body = []
    for ln in lines[on + 1:]:
        # an indentationless sequence (`on:` then `- push` at column 0) is still on:'s value (11.1-r2-03)
        flat_item = re.match(r"-(\s|$)", ln) and all(not b.strip() or b.startswith("-") for b in body)
        if ln and not ln[0].isspace() and not flat_item:
            break
        body.append(ln)
    kids = [ln for ln in body if ln.strip()]
    if not kids:
        raise _push_unreadable("on: with no events")
    if kids and kids[0].lstrip().startswith("- "):
        return out if "push" in [k.lstrip()[2:].strip().strip("'\"") for k in kids] else None
    ind = lambda ln: len(ln) - len(ln.lstrip())  # noqa: E731
    at = next((i for i, ln in enumerate(body) if re.match(r"""\s*(?:push|'push'|"push"):""", ln)), None)
    if at is None:  # "no push" only when every event key at the top of on: reads as a plain key
        top = min(ind(ln) for ln in kids)
        odd = [ln for ln in kids if ind(ln) == top and not re.match(r"""\s*['"]?[\w-]+['"]?:(\s|$)""", ln)]
        if odd:
            raise _push_unreadable(f"event line {odd[0].strip()[:40]!r}")
        return None
    pind, v = ind(body[at]), body[at].split(":", 1)[1].strip()
    if v.startswith("{") and v.endswith("}"):
        for part in re.split(r",\s*(?![^\[]*\])", v[1:-1]):
            if not part.strip():
                continue
            k, _, val = part.partition(":")
            if k.strip() not in out:
                raise _push_unreadable(f"push key {k.strip()!r}")
            out[k.strip()] += _flow_list(val)
        return out
    if v not in ("", "null", "~"):
        raise _push_unreadable(f"push: {v[:40]!r}")
    key = None
    for ln in body[at + 1:]:
        if not ln.strip():
            continue
        if ind(ln) <= pind:
            break
        m = re.match(r"\s*([\w-]+):\s*(.*)$", ln)
        if m:
            if m.group(1) not in out:
                raise _push_unreadable(f"push key {m.group(1)!r}")
            key = m.group(1)
            if m.group(2):
                out[key] += _flow_list(m.group(2))
                key = None
            continue
        m = re.match(r"\s*-\s+(.*)$", ln)
        if not (m and key):
            raise _push_unreadable(f"line {ln.strip()[:40]!r}")
        out[key] += _flow_list(m.group(1))
    return out


def deploy_expected(filters, branch, files):
    """Does a push of `files` to `branch` trigger CD? filters is cd_filters() output."""
    if filters is None:
        return False
    f = filters
    if (f["tags"] or f["tags-ignore"]) and not (f["branches"] or f["branches-ignore"]):
        return False  # a tag-only trigger never runs for a branch push
    if f["branches"] and not any(fnmatch.fnmatchcase(branch, b) for b in f["branches"]):
        return False
    if f["branches-ignore"] and any(fnmatch.fnmatchcase(branch, b) for b in f["branches-ignore"]):
        return False
    if f["paths"]:
        return any(_glob_rx(p).match(x) for x in files for p in f["paths"])
    if f["paths-ignore"]:
        return any(not any(_glob_rx(p).match(x) for p in f["paths-ignore"]) for x in files)
    return bool(files)


# ---------------------------------------------------------------- deploy proof (D45, D58)


def judge_proof(obs, merge_sha, migrates):
    """(ok, reason, code) for a serving-state observation:
      {"flock": bool, "upstreams": [{"name", "port", "file_mtime", "worker_start", "images",
       "healthy"}], "complete": str|None, "complete_err": str}
    Proven only when read under the nginx-edit flock, every upstream's file is loaded (the
    oldest live nginx worker started after the file's mtime), and exactly one container behind
    its port runs the merge commit's `sha-<7>` tag and is healthy. A migrating service also needs
    the deploy's completion record (D65): production-deploy.sh writes `<deploy_state>_COMPLETE`
    = {"tag", "sync", "epoch"} in one atomic put after its tenant sync and fails the deploy if
    that write fails, so one read binds the sync result to the deploy that produced it — `sync`
    `converged` and `tag` the served image. An absent or malformed record is code `record`,
    which the engine STOPs on at once: no wait makes a deploy that never writes one prove itself.
    code (11.1-r1-09) names what is missing:
    flock | mid-swap | image | unhealthy | sync | record | none — every one but `record` waits
    until its deadline and only then STOPs; `image` may also be a later deploy that superseded
    this one."""
    want = f"sha-{merge_sha[:7]}"
    if not obs or not obs.get("flock"):
        return False, "serving state not read under the nginx-edit flock (a deploy is mid-swap)", "flock"
    ups = obs.get("upstreams") or []
    if not ups:
        return False, "no upstream read", "none"
    for u in ups:
        if u.get("worker_start") is None or u.get("file_mtime") is None or \
                not u["worker_start"] > u["file_mtime"]:
            return False, f"upstream {u.get('name')}: file newer than the live nginx workers (not loaded — mid-swap)", \
                "mid-swap"
        imgs = sorted(set(u.get("images") or ([u["image"]] if u.get("image") else [])))
        if len(imgs) != 1 or not imgs[0].split(":")[-1].startswith(want):
            return False, f"upstream {u.get('name')} serves {', '.join(imgs) or 'nothing'}, want {want} (rollback?)", \
                "image"
        if not u.get("healthy"):
            return False, f"upstream {u.get('name')} ({want}) fails its health check", "unhealthy"
    if migrates:
        raw = obs.get("complete")
        if raw is None:
            return False, (f"no deploy completion record ({clip(obs.get('complete_err') or 'absent', 120)}) — "
                           "production-deploy.sh must write <deploy_state>_COMPLETE (D65)"), "record"
        try:
            rec = json.loads(raw)
            ok = isinstance(rec, dict) and isinstance(rec.get("tag"), str) and rec["tag"] and \
                isinstance(rec.get("sync"), str) and isinstance(rec.get("epoch"), int) and \
                not isinstance(rec.get("epoch"), bool)
        except (TypeError, ValueError):
            ok = False
        if not ok:
            return False, "deploy completion record is not {tag, sync, epoch} JSON (D65)", "record"
        if rec["sync"] != "converged":
            return False, f"deploy completion record sync is {clip(rec['sync'], 40)}, not converged (tenant migration sync)", \
                "sync"
        served, tag = imgs[0], rec["tag"]
        if not (tag == served.split(":")[-1] or served.endswith("@" + tag)):
            return False, f"deploy completion record tag {clip(tag, 80)} is not the served {served} (another deploy's record)", \
                "sync"
    return True, f"{len(ups)} upstream(s) serve {want}, healthy", ""


# Runs on the host via SSM, under the deploy's shared flock: `python3 - '<args json>'`. Pure
# functions first so tests exec this text and call them (11.1-r1-03/08/11); main() prints one
# JSON object. Process start is /proc/<pid>/stat starttime (field 22) + btime, never the
# /proc/<pid> inode mtime; draining (`shutting down`) workers are not the serving config.
HOST_PY = r"""
import glob, json, os, re, shlex, subprocess, sys, time, urllib.request


def tokens(conf):
    # nginx's lexer, reduced: [(kind, text)], kind "p" for { } ; and "w" for a word. Quoted strings
    # are one word, `${var}` stays inside its word, `#` opens a comment only at a token start.
    # Anything it cannot close raises ValueError: never a partial inventory (11.1-r3-03).
    out, i, n = [], 0, len(conf)
    while i < n:
        c = conf[i]
        if c.isspace():
            i += 1
        elif c == "#":
            j = conf.find("\n", i)
            i = n if j < 0 else j
        elif c in "{};":
            out.append(("p", c))
            i += 1
        elif c in "\"'":
            j = i + 1
            while j < n and conf[j] != c:
                j += 2 if conf[j] == "\\" else 1
            if j >= n:
                raise ValueError(f"unterminated quote at offset {i}")
            out.append(("w", conf[i + 1:j]))
            i = j + 1
        else:
            j = i
            while j < n and not conf[j].isspace() and conf[j] not in "{};":
                if conf.startswith("${", j):
                    k = conf.find("}", j)
                    if k < 0:
                        raise ValueError(f"unterminated ${{ at offset {j}")
                    j = k + 1
                else:
                    j += 2 if conf[j] == "\\" else 1
            out.append(("w", conf[i:j]))
            i = j
    return out


def servers_of(conf, default, outer_include=False):
    # [(upstream, port)] of every active `server host:port` directive: inside `upstream NAME {}`,
    # or at top level of an include file (named `default`, the file's basename). A server
    # directive anywhere else, one whose address is not host:port, or unbalanced braces raise
    # ValueError. `down` and `backup` servers do not serve. An `include` inside an upstream hides
    # servers and always raises; elsewhere it raises unless the caller names its upstreams
    # (`outer_include`) — nginx refuses a duplicate upstream name, so an outer include cannot add
    # servers to a named one (11.1-r4-03).
    stack, stmt, out = [], [], []
    for kind, t in tokens(conf):
        if kind == "w":
            stmt.append(t)
        elif t == ";":
            if stmt[:1] == ["include"]:
                where = stack[-1] if stack else ("upstream", default)
                if where[0] == "upstream" or not outer_include:
                    raise ValueError(f"include {' '.join(stmt[1:2])} in {where[1]}: the inventory would miss its "
                                     "servers — point upstream_conf at the server-bearing files")
            if stmt and stmt[0] == "server":
                where = stack[-1] if stack else ("upstream", default)
                if where[0] != "upstream":
                    raise ValueError(f"server {' '.join(stmt[1:2])} inside `{where[1]}`, not an upstream block")
                m = re.fullmatch(r"(?:\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9_.-]+):(\d+)", stmt[1] if len(stmt) > 1 else "")
                if not m:
                    raise ValueError(f"server {' '.join(stmt[1:2]) or '(none)'} in {where[1]}: not host:port")
                if not {"down", "backup"} & set(stmt[2:]):
                    out.append((where[1], int(m.group(1))))
            stmt = []
        elif t == "{":
            stack.append(("upstream", stmt[1]) if stmt[:1] == ["upstream"] and len(stmt) == 2
                         else ("block", " ".join(stmt) or "{"))
            stmt = []
        else:
            if stmt or not stack:
                raise ValueError("unbalanced `}`")
            stack.pop()
    if stack or stmt:
        raise ValueError("unterminated block or directive at end of file")
    return out


def probe(port, how):
    if how == "grpc":
        return subprocess.run(["grpc_health_probe", f"-addr=127.0.0.1:{port}"], capture_output=True).returncode == 0
    try:
        return urllib.request.urlopen(f"http://127.0.0.1:{port}{how}", timeout=5).status == 200
    except Exception:
        return False


def read_complete(name, region):
    # D65: the deploy's one atomic completion record, in ONE get-parameter call. (value, "") or
    # (None, why): a missing or unreadable record is evidence of nothing, never a default
    c = ["aws", "ssm", "get-parameter", "--name", name, "--query", "Parameter.Value", "--output", "text"]
    p = subprocess.run(c + (["--region", region] if region else []), capture_output=True, text=True)
    if p.returncode:
        return None, ((p.stderr or "").strip().splitlines() or ["exit %d" % p.returncode])[-1][:200]
    return p.stdout.strip(), ""


def proc_start(stat, btime, hz):
    return btime + int(stat.rsplit(")", 1)[1].split()[19]) / hz


def serving_since(procs):
    live = [start for cmd, start in procs.values() if "shutting down" not in cmd]
    return min(live) if live else None


def images_on(ps_lines, port):
    out = []
    for ln in ps_lines:
        img, _, ports = ln.partition("|")
        for mp in ports.split(","):
            m = re.search(r":(\d+)->", mp)
            if m and int(m.group(1)) == port and img not in out:
                out.append(img)
    return out


def sh(c):
    return subprocess.run(c, shell=True, capture_output=True, text=True).stdout.strip()


def read(path):
    try:
        with open(path) as fh:
            return fh.read()
    except OSError:
        return ""


def boot_epoch():
    # wall-clock time of boot to sub-second precision: /proc/stat btime is whole seconds, so a
    # worker started in the same second as a config write would read older than it (11.1-r2-07)
    return time.clock_gettime(time.CLOCK_REALTIME) - time.clock_gettime(time.CLOCK_BOOTTIME)


def main(a):
    btime = boot_epoch()
    hz = os.sysconf("SC_CLK_TCK")
    pid = read(a["pidfile"]).strip()
    procs = {}
    for w in (sh(f"pgrep -P {pid}").split() if pid.isdigit() else []):
        stat = read(f"/proc/{w}/stat")
        if stat:
            procs[w] = (read(f"/proc/{w}/cmdline").replace("\0", " "), proc_start(stat, btime, hz))
    wstart = serving_since(procs)
    ps = sh("docker ps --format '{{.Image}}|{{.Ports}}'").splitlines()
    health = a["health"]  # one probe for every upstream, or {upstream: "grpc" | "/path"} (11.1-r3-08)
    files = sorted(glob.glob(a["conf"]))
    if not files:
        raise ValueError(f"upstream_conf {a['conf']} matches no file")
    found = []
    for f in files:
        with open(f) as fh:  # unreadable upstream config aborts the read, never "no ports" (11.1-r2-05)
            conf = fh.read()
        found += [(f, name, port) for name, port in servers_of(conf, os.path.basename(f), isinstance(health, dict))]
    if isinstance(health, dict):  # the table selects: legacy nginx.conf holds other services' upstreams
        missing = sorted(u for u in health if not any(nm == u for _, nm, _ in found))
        if missing:
            raise ValueError(f"no active server for upstream(s) {', '.join(missing)} in {a['conf']}")
        found = [x for x in found if x[1] in health]
    if not found:
        raise ValueError(f"no active upstream server in {a['conf']}")
    ups = []
    for f, name, port in found:
        ups.append({"name": f"{name}:{port}", "port": port, "file_mtime": os.stat(f).st_mtime,
                    "worker_start": wstart, "images": images_on(ps, port),
                    "healthy": probe(port, health[name] if isinstance(health, dict) else health)})
    obs = {"flock": True, "upstreams": ups}
    if a.get("complete"):
        obs["complete"], obs["complete_err"] = read_complete(a["complete"]["name"], a["complete"].get("region"))
    print(json.dumps(obs))


if __name__ == "__main__":
    try:
        main(json.loads(sys.argv[1]))
    except (OSError, ValueError) as e:  # an incomplete read is an error, never a partial inventory
        print(json.dumps({"error": f"{type(e).__name__}: {e}"}))
"""

HOST_SCRIPT = """exec 9>__LOCK__
flock -w 120 9 || { echo '{"flock": false}'; exit 0; }
python3 - __ARGS__ <<'SHIP_PY'
__PY__
SHIP_PY
"""


def sh(cmd, timeout=300, env=None):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError) as e:
        return 127, "", str(e)
    return p.returncode, p.stdout, p.stderr


APP_DIR = os.path.expanduser("~/.config/promote")
KEYCHAIN = ("promote-github-app", "promote")  # (service, account) on darwin
_TOKENS = {}  # (app_dir, slug) -> (token, expires_epoch); in memory only, never on disk


def _b64url(data):
    import base64
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _github_http(method, url, bearer, body=None):
    """(status, json) from api.github.com. The bearer rides in a header, never argv or a log."""
    import urllib.error
    import urllib.request
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {bearer}", "Accept": "application/vnd.github+json",
                                          "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "promote-engine"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}
    except (OSError, ValueError) as e:
        return 0, {"message": type(e).__name__}


def _app_key(app_dir, platform):
    """The App's PEM private key: the macOS keychain (service promote-github-app, account promote)
    on darwin, else `<app_dir>/app.pem`, which must be mode 600."""
    if platform == "darwin":
        rc, out, _ = sh(["security", "find-generic-password", "-s", KEYCHAIN[0], "-a", KEYCHAIN[1], "-w"], timeout=30)
        pem = out.strip() if rc == 0 else ""
        if pem and not pem.startswith("-----"):  # `security -w` hex-encodes a multi-line secret
            try:
                pem = bytes.fromhex(pem).decode("utf-8", "replace")
            except ValueError:
                pem = ""
        where = f"keychain service {KEYCHAIN[0]} account {KEYCHAIN[1]}"
    else:
        path = os.path.join(app_dir, "app.pem")
        where = path
        try:
            if os.stat(path).st_mode & 0o077:
                raise Stop(f"reviewer identity: {path} must be mode 600 (chmod 600 {path})")
            with open(path) as fh:
                pem = fh.read()
        except OSError:
            pem = ""
    if "PRIVATE KEY-----" not in pem:
        raise Stop(f"reviewer identity: no GitHub App private key in {where} — install the promote App's key "
                   "(a setup step); /promote never falls back to --admin")
    return pem


def _app_jwt(app_id, pem, now):
    """RS256 App JWT signed by openssl with the key on stdin, so the key never touches disk or argv."""
    head = _b64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    body = _b64url(json.dumps({"iat": int(now) - 60, "exp": int(now) + 540, "iss": str(app_id)}).encode())
    signing = f"{head}.{body}".encode()
    with tempfile.NamedTemporaryFile() as data:
        data.write(signing)
        data.flush()
        try:
            p = subprocess.run(["openssl", "dgst", "-sha256", "-binary", "-sign", "/dev/stdin", data.name],
                               input=pem.encode(), capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as e:
            raise Stop(f"reviewer identity: openssl could not sign the App JWT ({type(e).__name__})")
    if p.returncode or not p.stdout:
        raise Stop("reviewer identity: openssl could not sign the App JWT with the configured key")
    return f"{head}.{body}.{_b64url(p.stdout)}"


def reviewer_token(cfg, slug, platform=None, http=None, now=None):
    """D64: a short-lived installation token for the review-only GitHub App, scoped to one repo
    and pull_requests:write. Metadata in `<app_dir>/app.json` (app_id, slug, owner; app_dir
    defaults to ~/.config/promote, `[reviewer] app_dir` overrides); the installation id is looked
    up per org with the App JWT (`GET /orgs/{org}/installation`), never stored. Tokens live in
    memory only and never reach a message; anything missing is a STOP, never --admin."""
    app_dir = os.path.expanduser(cfg.get("app_dir") or APP_DIR)
    platform, http, now = platform or sys.platform, http or _github_http, now or time.time()
    hit = _TOKENS.get((app_dir, slug))
    if hit and hit[1] - now > 300:
        return hit[0]
    try:
        with open(os.path.join(app_dir, "app.json")) as fh:
            meta = json.load(fh)
        app_id = meta["app_id"]
    except (OSError, ValueError, KeyError, TypeError):
        raise Stop(f"no reviewer identity: {app_dir}/app.json (app_id, slug, owner) is missing or unreadable — "
                   "the promote GitHub App is a setup step; /promote never falls back to --admin")
    org, repo = slug.split("/", 1)
    jwt = _app_jwt(app_id, _app_key(app_dir, platform), now)
    st, inst = http("GET", f"https://api.github.com/orgs/{org}/installation", jwt)
    if st != 200 or not isinstance(inst, dict) or not inst.get("id"):
        raise Stop(f"reviewer identity: the promote App is not installed on {org} (HTTP {st}) — install it there")
    st, tok = http("POST", f"https://api.github.com/app/installations/{int(inst['id'])}/access_tokens", jwt,
                   {"repositories": [repo], "permissions": {"pull_requests": "write"}})
    token = tok.get("token") if isinstance(tok, dict) else None
    if st != 201 or not token:
        msg = clip(redact(str((tok or {}).get("message", ""))), 120) if isinstance(tok, dict) else ""
        raise Stop(f"reviewer identity: no installation token for {slug} (HTTP {st}{': ' + msg if msg else ''})")
    exp = now + 3000
    with contextlib.suppress(Exception):
        import calendar
        exp = calendar.timegm(time.strptime(tok["expires_at"], "%Y-%m-%dT%H:%M:%SZ"))
    _TOKENS[(app_dir, slug)] = (token, exp)
    return token


def load_driver_merge():
    """driver-merge.py (hyphenated, so not importable by name) loaded by path."""
    import importlib.util
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "driver-merge.py")
    spec = importlib.util.spec_from_file_location("driver_merge", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Host:
    """Serving state over SSM (the real adapter; tests use a fake with the same `serving`)."""

    def __init__(self, deploy_cfg):
        self.cfg = deploy_cfg

    def serving(self, env, repo_cfg):
        host = (self.cfg.get("hosts") or {}).get(env)
        if not host:
            raise Stop(f"no deploy host for {env} in ship.toml [deploy.hosts]")
        args = {"pidfile": self.cfg.get("nginx_pid", "/run/nginx.pid"), "conf": repo_cfg.get("upstream_conf", ""),
                "health": repo_cfg.get("health", "/health")}
        prefix = repo_cfg.get("deploy_state")
        if repo_cfg.get("migrates") and not prefix:
            raise Stop("a migrating repo needs deploy_state in ship.toml [repos.<name>] — its "
                       "<deploy_state>_COMPLETE record is the migration proof (D65)")
        if prefix:
            args["complete"] = {"name": f"{prefix.format(env=env)}_COMPLETE", "region": self.cfg.get("region")}
        script = (HOST_SCRIPT.replace("__LOCK__", shlex.quote(self.cfg.get("flock", "/var/lock/nginx-edit.lock")))
                  .replace("__ARGS__", shlex.quote(json.dumps(args))).replace("__PY__", HOST_PY.strip("\n")))
        rc, cid, err = sh(["aws", "ssm", "send-command", "--instance-ids", host, "--document-name",
                           "AWS-RunShellScript", "--parameters", json.dumps({"commands": [script]}),
                           "--query", "Command.CommandId", "--output", "text"])
        if rc:
            raise Stop(f"ssm send-command to {host}: {clip(err, 200)}")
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
                    if not isinstance(obs, dict):
                        raise Stop(f"serving read on {host} returned {clip(text, -80)!r} ({status})")
                    if obs.get("error"):
                        raise Stop(f"serving read on {host}: {clip(str(obs['error']), 300)} — fix upstream_conf / "
                                   "health in ship.toml [repos.<name>]")
                    return obs
        raise Stop(f"serving read on {host} did not finish")


def _epoch(v):
    if isinstance(v, (int, float)):
        return float(v)
    try:
        import datetime
        return datetime.datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


# ---------------------------------------------------------------- GitHub


class GitHub:
    """The gh CLI. Every method returns plain data; a gh failure raises Stop unless noted."""

    PR = "number,state,headRefName,headRefOid,baseRefName,mergeCommit,mergeStateStatus,reviewDecision,title"

    def gh(self, *args):
        return sh(["gh", *args], timeout=300)

    def _json(self, *args):
        rc, out, err = self.gh(*args)
        if rc:
            raise Stop(f"gh {' '.join(args[:3])}: {clip(err, 200)}")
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
            raise Stop(f"PR create {slug} {head}->{base}: {clip(err, 200)}")
        return int(out.strip().rstrip("/").rsplit("/", 1)[-1])

    def checks(self, slug, n):
        """[{name, state, run_id}] — state SUCCESS / FAILURE / PENDING / SKIPPED / ..."""
        rc, out, err = self.gh("pr", "checks", str(n), "-R", slug, "--json", "name,state,link")
        if rc and not out.strip().startswith("["):
            if "no checks reported" in err:
                return []
            raise Stop(f"gh pr checks {slug}#{n}: {clip(err, 200)}")
        rows = json.loads(out or "[]")
        for r in rows:
            m = re.search(r"/actions/runs/(\d+)", r.get("link") or "")
            r["run_id"] = m.group(1) if m else None
        return rows

    def failed_log(self, slug, run_id):
        rc, out, _ = self.gh("run", "view", str(run_id), "-R", slug, "--log-failed")
        return out[-20000:] if rc == 0 else ""

    def rerun(self, slug, run_id):
        rc, _, err = self.gh("run", "rerun", str(run_id), "-R", slug, "--failed")
        if rc:  # 11.1-r1-30: a failed rerun is not a spent try that "ran"
            raise Stop(f"gh run rerun {slug} {run_id}: {clip(err, 200)}")

    def update_branch(self, slug, n):
        rc, _, err = self.gh("api", "-X", "PUT", f"repos/{slug}/pulls/{n}/update-branch")
        if rc:
            raise Stop(f"update-branch {slug}#{n}: {clip(err, 200)}")

    def merge(self, slug, n, head=None):
        """--match-head-commit pins the merge to the head CI was judged on (11.1-r1-05). Never
        --admin (D64): GitHub enforces the base's checks and freshness."""
        rc, _, err = self.gh("pr", "merge", str(n), "-R", slug, "--merge",
                             *(["--match-head-commit", head] if head else []))
        return rc == 0, clip(err, 200)

    def approve(self, slug, n, token):
        """The reviewer identity's approval (D64). The token goes only into gh's env (GH_TOKEN
        wins over the stored login) and is scrubbed from any error before it is returned."""
        rc, _, err = sh(["gh", "pr", "review", str(n), "-R", slug, "--approve", "--body",
                         "/ship: CI judged this head; review-only approval (D64)"],
                        env=dict(os.environ, GH_TOKEN=token))
        return rc == 0, clip(redact((err or "").replace(token, "[token]")), 200)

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

    def develop_precheck(self, repo_path, pr, scope, unit):
        """driver-merge's gates minus mergeability, side-effect free — run before the reviewer
        App approves (11.1-r5-01). (ok, last line); a crash is a refusal (fail closed)."""
        try:
            ok, text = load_driver_merge().engine_precheck(repo_path, pr, scope, unit)
        except Exception as e:
            return False, f"driver-merge raised {type(e).__name__}: {clip(str(e), 200)}"
        tail = (text or "").strip().splitlines()[-1:]
        return bool(ok), (clip(tail[0], 300) if tail else "no output")

    def develop_merge(self, repo_path, pr, scope, unit, before_merge=None):
        """feature->develop through driver-merge.py's gates (D43) as a library call from
        `ship.py sources` in the registered driver pane: the driver row is the pane's own
        registration (11.1-r4-05), `before_merge` re-reads the locks immediately before gh pr
        merge (11.1-r4-04). (ok, last line). A Stop from before_merge propagates; anything else
        raised is a refusal (fail closed)."""
        try:
            rc, text = load_driver_merge().engine_merge(repo_path, pr, scope, unit, "merge", before_merge)
        except Stop:
            raise
        except Exception as e:  # fail closed: an engine_merge crash is never a merge
            return False, f"driver-merge raised {type(e).__name__}: {clip(str(e), 200)}"
        tail = (text or "").strip().splitlines()[-1:]
        return rc == 0, (clip(tail[0], 300) if tail else f"exit {rc}")
