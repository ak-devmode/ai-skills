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
the progress.md PR block, and the lock (a parentless commit at refs/ship/locks/<level> in the repo
whose level a run is writing, D59: creation is exclusive because any update of it is non-fast-forward).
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
import app_lib  # noqa: E402 — the promote App, shared with driver-merge (Alex 74 A)

LOCK_REF = "refs/ship/lock"  # an older engine's whole-repo lock: read and honoured, never taken
LEVEL_LOCKS = "refs/ship/locks/"  # + the level a run is writing
PICKED = re.compile(r"\(cherry picked from commit ([0-9a-f]{40})\)")
PR_MERGE = re.compile(r"Merge pull request #(\d+)")
MIGRATION = re.compile(r"(^|/)migrations?/|\.sql$")


class Stop(Exception):
    """A condition the engine cannot proceed past; the message names the cause and the fix.
    Credentials git or gh echo (remote URLs, tokens) are redacted from it (11.1-r1-19)."""

    def __init__(self, msg=""):
        super().__init__(redact(str(msg)))


class Lost(Stop):
    """A mutation whose answer was lost to a transport error: it may have landed. Never repeated
    blindly — Engine.tick observes GitHub again and acts only if it did not land."""

    def __init__(self, msg="", op=""):
        super().__init__(msg)
        self.op = op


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
    """git against one checkout. run() raises Stop on failure unless check=False. raw: the output as it is, for paths, and
    a byte that is no UTF-8 is again that byte in the next git call."""

    def __init__(self, path, push_timeout=120):
        self.path, self.push_timeout = path, push_timeout

    def run(self, *args, check=True, timeout=300, inp=None, raw=False):
        try:
            p = subprocess.run(["git", "-C", self.path, *args], capture_output=True, text=not raw,
                               input=inp, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise Stop(f"git {args[0]} in {self.path} hung over {timeout}s") from None
        if raw:
            p.stdout, p.stderr = (b.decode("utf-8", "surrogateescape") for b in (p.stdout, p.stderr))
        if check and p.returncode:
            raise Stop(f"git {' '.join(args[:3])} failed in {self.path}: {clip(p.stderr or p.stdout, 300)}")
        return p if not check else p.stdout if raw else p.stdout.strip()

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
        """Another run (or Alex) may be fetching into the same clone: a ref it has locked is retried."""
        args = ("fetch", "-q", "--prune", "origin", "+refs/heads/*:refs/remotes/origin/*")
        p = retrying(lambda: self.run(*args, check=False),
                     lambda p: p.returncode and re.search(r"cannot lock ref|unable to (create|update)", p.stderr, re.I))
        if p.returncode:
            raise Stop(f"git fetch failed in {self.path}: {clip(p.stderr or p.stdout, 300)}")

    def tip(self, ref):
        p = self.run("rev-parse", "-q", "--verify", f"{ref}^{{commit}}", check=False)
        return p.stdout.strip() if p.returncode == 0 else None


# ---------------------------------------------------------------- lock (D59)


class Busy(Stop):
    """Another live run holds the level: its turn first. `run` is the holder."""

    def __init__(self, why, run):
        super().__init__(why)
        self.run = run


def lock_ref(lv):
    return LEVEL_LOCKS + lv if lv else LOCK_REF


def lock_name(repo, lv):
    """How a lock is written for people and for `ship.py unlock`: `repo/level`."""
    return f"{repo}/{lv}" if lv else f"{repo} (whole repo)"


def lock_list(g, *levels):
    """{level: (oid, {run, owner, host, expires})} of the remote locks held; level None is an older
    engine's whole-repo lock. With `levels`, only those are read."""
    out = g.run("ls-remote", "origin", *([lock_ref(lv) for lv in levels] or [LOCK_REF, LEVEL_LOCKS + "*"]), timeout=120)
    refs = {ref: oid for oid, ref in (ln.split() for ln in out.splitlines())}
    got = {}
    for ref, oid in refs.items():
        if ref != LOCK_REF and not ref.startswith(LEVEL_LOCKS):
            continue
        for _ in range(5):  # the holder can change between the read and the fetch: read again
            if not oid or g.ok("cat-file", "-e", oid):
                break
            g.run("fetch", "-q", "origin", ref, check=False, timeout=120)  # no local ref: runs share this clone's
            if not g.ok("cat-file", "-e", oid):
                oid = (g.run("ls-remote", "origin", ref, timeout=120).split() or [None])[0]
        if not oid:
            continue  # released since the first read
        try:
            info = json.loads(g.run("log", "-1", "--format=%B", oid))
        except ValueError:
            info = {"run": "?", "owner": "?", "host": "?", "expires": 0}
        got[None if ref == LOCK_REF else ref[len(LEVEL_LOCKS):]] = (oid, info)
    return got


def lock_read(g, lv):
    """(oid, info) of one level's lock (None: the whole-repo one), or (None, None) when free."""
    return lock_list(g, lv).get(lv, (None, None))


def lock_held(repo, lv, info, now=None):
    """The Stop that names who holds `lv` of `repo`."""
    exp = info.get("expires", 0)
    age = ("expired" if not lock_live(info, now)
           else f"expires {time.strftime('%Y-%m-%d %H:%M', time.localtime(exp))}")
    return Stop(f"{lock_name(repo, lv)} is locked by run {info.get('run')} ({info.get('owner')} on {info.get('host')}, "
                f"{age}) — wait, resume it on {info.get('host')}, or break it with "
                f"ship.py unlock --force {repo}{'/' + lv if lv else ''}")


def lock_live(info, now=None):
    return info.get("expires", 0) >= (now or time.time())


def lock_mine(info, run):
    return (info.get("run"), info.get("host")) == (run, socket.gethostname())


def lock_take(g, lv, run, owner, hours, now=None):
    """Take one level's lock for `run`, or adopt it when this run on this host holds it. A
    whole-repo lock of another run blocks every level. Returns the lock's oid, or raises naming
    the holder: Busy for a live run, a plain Stop for an expired one or this run on another host."""
    now, repo = now or time.time(), os.path.basename(g.path)
    me = {"run": run, "owner": owner, "host": socket.gethostname(), "expires": int(now + hours * 3600)}
    for last in (False, False, False, True):  # each refused push is followed by a read naming its winner
        held = lock_list(g, None, lv)
        for k, (oid, info) in sorted(held.items(), key=lambda x: x[0] is not None):
            if not lock_mine(info, run):
                why = lock_held(repo, k, info, now)
                raise Busy(str(why), info["run"]) if lock_live(info, now) and info.get("run") != run else why
        if lv in held:
            return held[lv][0]
        if last:
            break
        empty = g.run("hash-object", "-t", "tree", "-w", "--stdin", inp="")
        oid = g.run("commit-tree", empty, "-m", json.dumps(me, sort_keys=True))
        if g.push(f"{oid}:{lock_ref(lv)}")[0]:
            return oid
    raise Stop(f"lock push to {lock_name(repo, lv)} refused and no lock is held — retry")


def lock_release(g, lv, oid):
    """Delete the lock only if it is still `oid` (expected-OID release)."""
    ref = lock_ref(lv)
    ok, _ = retrying(lambda: g.push(f"--force-with-lease={ref}:{oid}", f":{ref}"),
                     lambda r: not r[0] and transport(1, r[1]))  # the lease makes a repeat harmless
    return ok


# ---------------------------------------------------------------- intent (prod gate, D42)


def intent_hash(intent):
    """sha256 over the canonical intent: scopes, PRs per repo, repos, migrations, and the scripts that run
    after production, when there are any (so a list without one keeps its hash) — not tips."""
    canon = {"scopes": sorted(intent["scopes"]), "repos": sorted(intent["prs"]),
             "prs": {r: sorted(p) for r, p in sorted(intent["prs"].items())},
             "migrations": sorted(intent["migrations"])}
    if intent.get("after"):
        canon["after"] = sorted(intent["after"])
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


SHA_TAG = re.compile(r"sha-([0-9a-f]{7,40})")


def image_tag(image):
    """The tag of an image reference ("" when it has none): a registry port or a digest is not one."""
    last = (image or "").split("@", 1)[0].rsplit("/", 1)[-1]
    return last.split(":", 1)[1] if ":" in last else ""


def tag_hex(tag):
    m = SHA_TAG.fullmatch(tag or "")
    return m.group(1) if m else None


HEX_VERSION = re.compile(r"[0-9a-f]{7,40}")


def served_of(u):
    """[(shown, hex or None)] for one upstream: the commit its health JSON reports (`version`,
    11.2 item 3: bare 7-40 hex) or each distinct image behind its port (a `sha-<hex>` tag)."""
    if "version" in u:
        v = u["version"]
        return [(str(v), v if isinstance(v, str) and HEX_VERSION.fullmatch(v) else None)]
    imgs = sorted(set(u.get("images") or ([u["image"]] if u.get("image") else [])))
    return [(i, tag_hex(image_tag(i))) for i in imgs]


def tag_proves(tag, sha):
    """11.2 item 2: `sha-<hex>`, 7-40 lowercase hex, a prefix of `sha` — the short length varies by
    repo (`git rev-parse --short`: backbone 8, finance 7), so neither a fixed slice nor startswith."""
    h = tag_hex(tag)
    return bool(h and sha and sha.startswith(h))


MIGRATE_PROVES = {"sync": "converged", "self": "none"}  # the one record sync value that proves each mode


def migrate_mode(m):
    """`[repos.X] migrates` -> "sync" | "self" | None (11.2 item 6). true is "sync": the service's
    tenants are migrated by backbone's fan-out; "self" migrates in a gating deploy step (backbone)."""
    if m is True or m == "sync":
        return "sync"
    if m == "self":
        return "self"
    if m in (None, False):
        return None
    raise ValueError(f"migrates must be true, \"sync\" or \"self\", not {json.dumps(m)}")


def judge_proof(obs, merge_sha, migrates, nginx=True):
    """(ok, reason, code) for a serving-state observation:
      {"flock": bool, "upstreams": [{"name", "port", "file_mtime", "worker_start", "images",
       "healthy"}], "complete": str|None, "complete_err": str}
    Proven only when read under the nginx-edit flock, every upstream's file is loaded (the
    oldest live nginx worker started after the file's mtime), and exactly one container behind
    its port runs a `sha-<hex>` tag of the merge commit (tag_proves) and is healthy. A migrating service also needs
    the deploy's completion record (D65): production-deploy.sh writes `<deploy_state>_COMPLETE`
    = {"tag", "sync", "epoch"} in one atomic put after its tenant sync and fails the deploy if
    that write fails, so one read binds the sync result to the deploy that produced it — `tag` the
    served image and `sync` the value that proves the mode (11.2 item 6): `converged` for
    `migrates = "sync"` (or true), `none` for `"self"`; deferred | timeout | failed |
    backbone_unreachable | skipped_override or any other value is code `sync`. An absent or malformed record is code `record`,
    which the engine STOPs on at once: no wait makes a deploy that never writes one prove itself.
    It is checked right after the flock, before any upstream: an old image must not turn it into a wait.
    `nginx=False` (a `serve_port` service, 11.2 item 3) skips the loaded-upstream check: no nginx.
    code (11.1-r1-09) names what is missing:
    flock | mid-swap | image | unhealthy | sync | record | none — every one but `record` waits
    until its deadline and only then STOPs; `image` may also be a later deploy that superseded
    this one."""
    want = f"sha-{merge_sha[:7]}"  # shown only: the match is tag_proves' >= 7-hex prefix
    if not obs or not obs.get("flock"):
        return False, "serving state not read under the nginx-edit flock (a deploy is mid-swap)", "flock"
    rec, migrates = None, migrate_mode(migrates)
    if migrates:  # first: an absent record STOPs even while an old image is served (verify 11.1)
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
    ups = obs.get("upstreams") or []
    if not ups:
        return False, "no upstream read", "none"
    for u in ups:
        if nginx and (u.get("worker_start") is None or u.get("file_mtime") is None or
                      not u["worker_start"] > u["file_mtime"]):
            return False, f"upstream {u.get('name')}: file newer than the live nginx workers (not loaded — mid-swap)", \
                "mid-swap"
        served = served_of(u)
        imgs = [x for x, _ in served]
        if len(served) != 1 or not (served[0][1] and merge_sha.startswith(served[0][1])):
            return False, f"upstream {u.get('name')} serves {', '.join(imgs) or 'nothing'}, want {want} (rollback?)", \
                "image"
        if not u.get("healthy"):
            return False, f"upstream {u.get('name')} ({want}) fails its health check", "unhealthy"
    if migrates:
        need = MIGRATE_PROVES[migrates]
        if rec["sync"] != need:
            return False, (f"deploy completion record sync is {clip(rec['sync'], 40)}, not {need} "
                           f"(migrates = \"{migrates}\")"), "sync"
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
    # servers and always raises; elsewhere it raises unless ship.toml names the upstreams to read
    # (`[repos.X] upstreams` -> `outer_include`) — nginx refuses a duplicate upstream name, so an outer include cannot add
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


def fetch(port, path):
    # (status 200, body): a refused or failed GET is (False, "")
    try:
        r = urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5)
        return r.status == 200, r.read(65536).decode("utf-8", "replace")
    except Exception:
        return False, ""


def probe(port, how):
    if how == "grpc":
        return subprocess.run(["grpc_health_probe", f"-addr=127.0.0.1:{port}"], capture_output=True).returncode == 0
    return fetch(port, how)[0]


def version_of(body, field):
    # the served commit from a health JSON body (`field` may be dotted), or None: never a guess
    try:
        v = json.loads(body)
    except ValueError:
        return None
    for k in field.split("."):
        if not isinstance(v, dict):
            return None
        v = v.get(k)
    return v if isinstance(v, str) else None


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


def report(a, ups):
    # every read ends here: a fixed port owes its completion record like an nginx upstream (11.2-r5-05)
    obs = {"flock": True, "upstreams": ups}
    if a.get("complete"):
        obs["complete"], obs["complete_err"] = read_complete(a["complete"]["name"], a["complete"].get("region"))
    print(json.dumps(obs))


def main(a):
    health = a["health"]  # one probe for every upstream, or {upstream: "grpc" | "/path"} (11.1-r3-08)
    ver = a.get("version")  # version_from health: the JSON field naming the served commit (11.2 item 3)
    if a.get("port"):  # serve_port: one fixed port, no nginx in front — no pidfile, no upstream file
        ups, port = [], a["port"]
        u = {"name": f"port:{port}", "port": port, "file_mtime": None, "worker_start": None}
        if ver:
            u["healthy"], body = fetch(port, health)
            u["version"] = version_of(body, ver)
        else:
            u["images"] = images_on(sh("docker ps --format '{{.Image}}|{{.Ports}}'").splitlines(), port)
            u["healthy"] = probe(port, health)
        ups.append(u)
        return report(a, ups)
    btime = boot_epoch()
    hz = os.sysconf("SC_CLK_TCK")
    pid = read(a["pidfile"]).strip()
    procs = {}
    for w in (sh(f"pgrep -P {pid}").split() if pid.isdigit() else []):
        stat = read(f"/proc/{w}/stat")
        if stat:
            procs[w] = (read(f"/proc/{w}/cmdline").replace("\0", " "), proc_start(stat, btime, hz))
    wstart = serving_since(procs)
    ps = [] if ver else sh("docker ps --format '{{.Image}}|{{.Ports}}'").splitlines()
    names = a.get("upstreams")  # only these are read, and an include outside any upstream is allowed
    files = sorted(glob.glob(a["conf"]))
    if not files:
        raise ValueError(f"upstream_conf {a['conf']} matches no file")
    found = []
    for f in files:
        with open(f) as fh:  # unreadable upstream config aborts the read, never "no ports" (11.1-r2-05)
            conf = fh.read()
        found += [(f, name, port) for name, port in servers_of(conf, os.path.basename(f), bool(names))]
    select = names or (list(health) if isinstance(health, dict) else None)
    if select:  # the named upstreams (11.2 item 4), else a health table, select this repo's servers
        missing = sorted(u for u in select if not any(nm == u for _, nm, _ in found))
        if missing:
            raise ValueError(f"no active server for upstream(s) {', '.join(missing)} in {a['conf']}")
        found = [x for x in found if x[1] in select]
    if isinstance(health, dict):
        unprobed = sorted({nm for _, nm, _ in found if nm not in health})
        if unprobed:
            raise ValueError(f"no health probe for upstream(s) {', '.join(unprobed)}")
    if not found:
        raise ValueError(f"no active upstream server in {a['conf']}")
    ups = []
    for f, name, port in found:
        how = health[name] if isinstance(health, dict) else health
        u = {"name": f"{name}:{port}", "port": port, "file_mtime": os.stat(f).st_mtime, "worker_start": wstart}
        if ver:
            u["healthy"], body = fetch(port, how)
            u["version"] = version_of(body, ver)
        else:
            u["images"], u["healthy"] = images_on(ps, port), probe(port, how)
        ups.append(u)
    report(a, ups)


if __name__ == "__main__":
    try:
        main(json.loads(sys.argv[1]))
    except (OSError, ValueError) as e:  # an incomplete read is an error, never a partial inventory
        print(json.dumps({"error": f"{type(e).__name__}: {e}"}))
"""

# Read-only open: the lock lives in a sticky world-writable dir (/var/lock) and belongs to the deploy
# user, so an O_CREAT open as root is refused by fs.protected_regular (seen live on staging, 11.2).
# flock(2) needs no write mode; the deploy script creates the file, a missing one is an error.
HOST_LOCK = """[ -e __LOCK__ ] || { echo '{"error": "nginx-edit lock file missing - check flock in ship.toml"}'; exit 0; }
exec 9<__LOCK__
flock -w 120 9 || { echo '{"flock": false}'; exit 0; }
"""
# no lock lines for a serve_port service with no flock configured (11.2 item 3): nothing swaps under it
HOST_SCRIPT = """__LOCKLINES__python3 - __ARGS__ <<'SHIP_PY'
__PY__
SHIP_PY
"""


# Transport errors (11.2-fix1): one definition, shared with driver-merge.py (11.2-fix2 item 3).
RETRY_DELAYS, transport, retrying = rules_lib.RETRY_DELAYS, rules_lib.transport, rules_lib.retrying


def sh(cmd, timeout=300, env=None):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError) as e:
        return 127, "", str(e)
    return p.returncode, p.stdout, p.stderr


# The promote App (D64) lives in app_lib.py, shared with driver-merge.py (Alex 74 A). These
# wrappers send its subprocess calls through this module's `sh` (the tests' seam) and map its
# AppError to a STOP.
APP_DIR, KEYCHAIN, _TOKENS = app_lib.APP_DIR, app_lib.KEYCHAIN, app_lib._TOKENS


def reviewer_token(cfg, slug, platform=None, http=None, now=None):
    """D64: a short-lived installation token for the review-only GitHub App, scoped to one repo
    and pull_requests:write (app_lib.reviewer_token). Metadata in `<app_dir>/app.json` (app_id,
    slug, owner; app_dir defaults to ~/.config/promote, `[reviewer] app_dir` overrides). Anything
    missing is a STOP, never --admin."""
    try:
        return app_lib.reviewer_token(os.path.expanduser(cfg.get("app_dir") or APP_DIR), slug, platform, app_lib.steady(http), now,
                                      run=lambda *a, **k: sh(*a, **k))
    except app_lib.AppError as e:
        raise Stop(str(e))


# A deploy target (11.2 item 1): `[deploy.hosts.<env>]` maps a host role to an instance id,
# `[repos.X] host` names the role and `[repos.X.levels.<lv>]` may override it (wellmed-hq: the app
# host in staging, the webhost in prod), `[deploy.roles.<role>]` holds the nginx settings. Every
# key a proof needs is read from ship.toml or named as missing — never a default host or lock.
DEPLOY_KEYS = ("host", "flock", "upstream_conf", "serve_port", "health", "version_from", "version_field", "upstreams")


def _deploy_cfg(cfg, repo, lv):
    rc = cfg["repos"][repo]
    lvc = (rc.get("levels") or {}).get(lv) or {}
    return dict(rc, **{k: v for k, v in lvc.items() if k in DEPLOY_KEYS}), lvc


def deploy_host(cfg, repo, lv):
    """(role, instance id, [missing keys]) for `repo`'s deploy at ladder level `lv`."""
    eff, lvc = _deploy_cfg(cfg, repo, lv)
    env = (cfg.get("envs") or {}).get(lv, lv)
    role = eff.get("host")
    if not role:
        return None, None, [f"[repos.{repo}] host"]
    table = ((cfg.get("deploy") or {}).get("hosts") or {}).get(env)
    if table is not None and not isinstance(table, dict):
        raise Stop(f"[deploy.hosts.{env}] must be a role -> instance-id table (e.g. app = \"i-...\"), "
                   f"not {json.dumps(table)}")
    inst = (table or {}).get(role)
    return role, inst, [] if inst else [f"[deploy.hosts.{env}] {role}"]


def migrate_mode_ok(m):
    try:
        return migrate_mode(m)
    except ValueError:
        return None  # named once, by deploy_missing's migrates check


# What a host proof reads: with any of these set, the repo has a host to prove and no opt-out.
HOST_PROOF_KEYS = (*DEPLOY_KEYS, "migrates", "deploy_state")


def workflow_proof(cfg, repo):
    """`[repos.X] proof = "workflow"` (scope 4.1, Alex 78 A): the repo has no deploy host, and the CD
    run of the merge commit is its proof. Explicit only: a missing host is never read as this."""
    return cfg["repos"][repo].get("proof") == "workflow"


def deploy_missing(cfg, repo, lv):
    """Every ship.toml key the deploy proof of `repo` at `lv` needs and does not have."""
    eff, lvc = _deploy_cfg(cfg, repo, lv)
    if "proof" in lvc:
        return [f"[repos.{repo}] proof (it is per repo, not per level)"]
    if workflow_proof(cfg, repo):
        return [f"[repos.{repo}] proof = \"workflow\" or {k}, not both" for k in HOST_PROOF_KEYS if eff.get(k)]
    if "proof" in eff:
        return [f"[repos.{repo}] proof (\"workflow\" for a repo with no deploy host, else leave it out — not "
                f"{json.dumps(eff['proof'])})"]
    role, _, missing = deploy_host(cfg, repo, lv)
    rs = ((cfg.get("deploy") or {}).get("roles") or {}).get(role) or {} if role else {}
    port, health = eff.get("serve_port"), eff.get("health", "/health")
    if port is not None:  # a fixed port, no nginx: no upstream file, pidfile or role lock (11.2 item 3)
        if not isinstance(port, int) or isinstance(port, bool) or not 0 < port < 65536:
            missing.append(f"[repos.{repo}] serve_port (an integer port, not {json.dumps(port)})")
        if eff.get("upstream_conf") or eff.get("upstreams"):
            missing.append(f"[repos.{repo}] serve_port or upstream_conf, not both")
        if isinstance(health, dict):
            missing.append(f"[repos.{repo}] health (one probe: a serve_port has no named upstreams)")
    else:
        if role and not (eff.get("flock") or rs.get("flock")):
            missing.append(f"[deploy.roles.{role}] flock")
        if role and not rs.get("nginx_pid"):
            missing.append(f"[deploy.roles.{role}] nginx_pid")
        if not eff.get("upstream_conf"):
            missing.append(f"[repos.{repo}] upstream_conf or serve_port")
    try:
        if migrate_mode(eff.get("migrates")) and not eff.get("deploy_state"):
            missing.append(f"[repos.{repo}] deploy_state (the D65 record prefix of a migrating repo)")
    except ValueError as e:
        missing.append(f"[repos.{repo}] migrates ({e})")
    ups = eff.get("upstreams")  # 11.2 item 4: the upstreams to inventory, past an outer include
    if ups is not None and (not isinstance(ups, list) or not ups or not all(isinstance(x, str) and x for x in ups)):
        missing.append(f"[repos.{repo}] upstreams (a non-empty list of upstream names, not {json.dumps(ups)})")
    elif ups and isinstance(health, dict) and set(health) != set(ups):
        missing.append(f"[repos.{repo}] health (a table names exactly the upstreams {', '.join(ups)})")
    vf = eff.get("version_from", "image")
    if vf not in ("image", "health"):
        missing.append(f"[repos.{repo}] version_from (\"image\" or \"health\", not {json.dumps(vf)})")
    elif vf == "health":
        if not isinstance(eff.get("version_field"), str) or not eff["version_field"]:
            missing.append(f"[repos.{repo}] version_field")
        if any(not (isinstance(h, str) and h.startswith("/")) for h in
               (health.values() if isinstance(health, dict) else [health])):
            missing.append(f"[repos.{repo}] health (an HTTP path: the served commit is read from its JSON)")
        if migrate_mode_ok(eff.get("migrates")):
            missing.append(f"[repos.{repo}] version_from = \"image\" (a migrating repo's D65 record names the "
                           "served image)")
    return missing


def deploy_target(cfg, repo, lv):
    """The resolved repo config Host.serving reads: the repo's keys with the level's deploy keys
    over them, plus env, role, instance, flock and nginx_pid. Any missing key is a STOP naming it.
    A `workflow_proof` repo has no host: only its keys and env."""
    missing = deploy_missing(cfg, repo, lv)
    if missing:
        raise Stop(f"{repo} {lv} deploy proof unconfigured: set {', '.join(missing)} in ship.toml")
    eff, _ = _deploy_cfg(cfg, repo, lv)
    if workflow_proof(cfg, repo):
        return dict(eff, env=(cfg.get("envs") or {}).get(lv, lv))
    role, inst, _ = deploy_host(cfg, repo, lv)
    rs = ((cfg.get("deploy") or {}).get("roles") or {}).get(role) or {}
    fixed = eff.get("serve_port") is not None
    return dict(eff, env=(cfg.get("envs") or {}).get(lv, lv), role=role, instance=inst,
                flock=eff.get("flock") if fixed else eff.get("flock") or rs.get("flock"),
                nginx_pid=None if fixed else rs.get("nginx_pid"))


SSM_WAIT = re.compile(r"\((?:InvocationDoesNotExist|Throttl\w*|TooManyRequests\w*|RequestLimitExceeded)\)|Rate exceeded")


def ssm_wait(rc, err):
    """A failed aws ssm call worth repeating: transport, throttling, or an invocation not registered
    yet. Any other error is an answer (AccessDenied, a bad id, an expired token): no poll changes it."""
    return rc != 0 and (transport(rc, err) or bool(SSM_WAIT.search(err or "")))


class Host:
    """Serving state over SSM (the real adapter; tests use a fake with the same `serving`)."""

    def __init__(self, deploy_cfg):
        self.cfg = deploy_cfg

    def serving(self, env, repo_cfg):
        """`repo_cfg` is a deploy_target(): the instance, lock and pidfile are already resolved."""
        host, fixed = repo_cfg.get("instance"), repo_cfg.get("serve_port") is not None
        if not host or not fixed and not (repo_cfg.get("flock") and repo_cfg.get("nginx_pid")):
            raise Stop(f"unresolved deploy target for {env} (no instance/flock/nginx_pid) — ship_lib.deploy_target")
        args = {"port": repo_cfg["serve_port"]} if fixed else \
            {"pidfile": repo_cfg["nginx_pid"], "conf": repo_cfg.get("upstream_conf", "")}
        args["health"] = repo_cfg.get("health", "/health")
        if repo_cfg.get("version_from") == "health":
            args["version"] = repo_cfg["version_field"]
        if repo_cfg.get("upstreams"):
            args["upstreams"] = list(repo_cfg["upstreams"])
        prefix = repo_cfg.get("deploy_state")
        if migrate_mode_ok(repo_cfg.get("migrates")) and not prefix:
            raise Stop("a migrating repo needs deploy_state in ship.toml [repos.<name>] — its "
                       "<deploy_state>_COMPLETE record is the migration proof (D65)")
        if prefix:
            args["complete"] = {"name": f"{prefix.format(env=env)}_COMPLETE", "region": self.cfg.get("region")}
        lock = HOST_LOCK.replace("__LOCK__", shlex.quote(repo_cfg["flock"])) if repo_cfg.get("flock") else ""
        script = (HOST_SCRIPT.replace("__LOCKLINES__", lock)
                  .replace("__ARGS__", shlex.quote(json.dumps(args))).replace("__PY__", HOST_PY.strip("\n")))
        rc, cid, err = retrying(  # the script only reads, so sending it twice is harmless
            lambda: sh(["aws", "ssm", "send-command", "--instance-ids", host, "--document-name",
                        "AWS-RunShellScript", "--parameters", json.dumps({"commands": [script]}),
                        "--query", "Command.CommandId", "--output", "text"]), lambda r: ssm_wait(r[0], r[2]))
        if rc:
            raise Stop(f"ssm send-command to {host}: {clip(err, 200)}")
        for _ in range(60):
            time.sleep(3)
            rc, out, err = sh(["aws", "ssm", "get-command-invocation", "--command-id", cid.strip(), "--instance-id",
                             host, "--query", "[Status,StandardOutputContent]", "--output", "json"])
            if rc and not ssm_wait(rc, err):
                raise Stop(f"ssm get-command-invocation on {host}: {clip(err, 200)}")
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
        raise Stop(f"serving read on {host} did not finish" + (f" (last poll: {clip(err, 160)})" if rc else ""))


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
    """The gh CLI. Every method returns plain data; a gh failure raises Stop unless noted. Reads
    (`gh`) retry a transport error; mutations (`_act`) run once and raise Lost on one."""

    PR = "number,state,headRefName,headRefOid,baseRefName,mergeCommit,mergeStateStatus,reviewDecision,title"

    def gh(self, *args):
        return retrying(lambda: sh(["gh", *args], timeout=300), lambda r: transport(r[0], r[2]))

    def __init__(self):
        self.lost_reruns = {}  # (slug, run id) -> its attempt number before a rerun whose answer was lost
        self.unsure = set()  # (slug, pr, sha) whose approval was posted: read back before a repeat

    def _act(self, *args):
        r = sh(["gh", *args], timeout=300)
        self._lost(r, " ".join(args[:2]))
        return r

    @staticmethod
    def _lost(r, op):
        if transport(r[0], r[2]):
            raise Lost(f"gh {op}: {clip(r[2], -200)}", op)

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
                          "number,title,body,baseRefName", "-L", "20")

    def pr_create(self, slug, base, head, title, body):
        rc, out, err = self._act("pr", "create", "-R", slug, "--base", base, "--head", head, "--title", title,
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

    def run_attempt(self, slug, run_id):
        """Which attempt a workflow run is on, from 1; unreadable is a STOP, never "no reruns yet"."""
        rc, out, err = self.gh("run", "view", str(run_id), "-R", slug, "--json", "attempt", "--jq", ".attempt")
        if rc or not out.strip().isdigit():
            raise Stop(f"gh run view {slug} {run_id}: {clip(err or f'no attempt number in {out!r}', 200)}")
        return int(out)

    def rerun(self, slug, run_id):
        key, attempt = (slug, run_id), self.run_attempt(slug, run_id)
        if self.lost_reruns.pop(key, attempt) != attempt:
            return  # the lost rerun landed: GitHub is already on a newer attempt
        try:
            rc, _, err = self._act("run", "rerun", str(run_id), "-R", slug, "--failed")
        except Lost:
            self.lost_reruns[key] = attempt
            raise
        if rc:  # 11.1-r1-30: a failed rerun is not a spent try that "ran"
            raise Stop(f"gh run rerun {slug} {run_id}: {clip(err, 200)}")

    def update_branch(self, slug, n):
        rc, _, err = self._act("api", "-X", "PUT", f"repos/{slug}/pulls/{n}/update-branch")
        if rc:
            raise Stop(f"update-branch {slug}#{n}: {clip(err, 200)}")

    def merge(self, slug, n, head=None):
        """--match-head-commit pins the merge to the head CI was judged on (11.1-r1-05). Never
        --admin (D64): GitHub enforces the base's checks and freshness."""
        rc, _, err = self._act("pr", "merge", str(n), "-R", slug, "--merge",
                             *(["--match-head-commit", head] if head else []))
        return rc == 0, clip(err, 200)

    def approve(self, slug, n, token, sha):
        """The reviewer identity's approval (D64), pinned to the judged head `sha`
        (app_lib.approve_pinned): head read before and after posting commit_id=sha; the token
        goes only into gh's env and is scrubbed from any error returned."""
        key = (slug, n, sha)
        if key in self.unsure:  # an earlier post's answer was lost: did it land?
            try:
                rc, out, err = self.gh(*app_lib.approvals_args(slug, n, sha, app_lib.bot_login(token=token)))
            except app_lib.AppError as e:
                raise Stop(f"{e}; an approval of {slug}#{n} was lost and cannot be read back")
            if rc:
                raise Stop(f"reviews of {slug}#{n} unreadable after a lost approval: {clip(err, 200)}")
            if out.strip():
                return True, ""

        def post(args):
            self.unsure.add(key)
            rc, out, err = sh(["gh", *args], env=dict(os.environ, GH_TOKEN=token))
            err = (err or "").replace(token, "[token]")
            self._lost((rc, out, err), "approve")
            return rc, out, err
        return app_lib.approve_pinned(
            post,
            lambda: (self.pr_view(slug, n) or {}).get("headRefOid"), slug, n, token, sha,
            body="/ship: CI judged this head; review-only approval (D64)")

    def cd_run(self, slug, branch, sha, workflow):
        """The CD run for `sha` on `branch`: None (none yet), "pending", "success", "cancelled" or "failure". A
        workflow_run-triggered run carries its triggering run's head_sha and head_branch (the
        merge commit and the level), so the same match finds it; no match keeps the wait going
        to its deadline — never "no deploy" (11.1-efix item 2)."""
        rows = self._json("run", "list", "-R", slug, "--branch", branch, "-w", os.path.basename(workflow), "-L", "20",
                          "--json", "headSha,status,conclusion")
        run = next((r for r in rows if r.get("headSha") == sha), None)
        if not run:
            return None
        if run.get("status") != "completed":
            return "pending"
        c = run.get("conclusion")
        return c if c in ("success", "cancelled") else "failure"

    def pr_checks_green(self, slug, n):
        rows = self.checks(slug, n)
        return bool(rows) and all(r["state"] in ("SUCCESS", "SKIPPED", "NEUTRAL") for r in rows)
