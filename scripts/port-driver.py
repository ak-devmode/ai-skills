#!/usr/bin/env python3
"""port-driver.py — move a Claude driver, its running lanes and their unsaved work to another machine.

Approach: a conversation is a JSONL file under the project folder Claude names after the working
folder, so it moves by copying that file to the folder named after the NEW path and resuming it
there. The work moves separately and exactly: per repo, two snapshot commits built from a scratch
index (the working tree, and the staged state) go machine to machine under refs/ported/, never to
GitHub, and are unpacked on the same branch. Each side then hashes its files into a git tree and
the two hashes must match. Nothing on the source is changed, so a failed move leaves the driver
usable where it was.

Every file and git step is an `op_*` function that runs on whichever machine holds the data (this
file is piped over ssh), so `--from` a remote machine is the same code as `--to` one. Only opening
panes differs between the Herdr terminal program (`herdr`) and the Herdr app (`herdr-app` + `hc`).

What never moves: .env and other secret-looking untracked files (listed), ignored files, scratch
folders, background jobs. A folder Claude has not been trusted in on the target is listed with the
command Alex runs: an agent never answers or edits trust itself (herdr skill §4).

Usage:
  port-driver.py plan  [--to HOST | --from HOST] [--session ID] [--repo PATH]... [--skip PATH]...
                       [--with PANE]... [--without PANE]... [--ui tui|app]
  port-driver.py stop-lanes ID [--timeout S]      ask working lanes to stop, wait until they have
  port-driver.py go    ID [--wait S]              copy, open, check. Run it LAST, in the background:
                                                  it waits for the driver's own turn to end
Exit: 0 ok · 1 blocked or failed (reason printed) · 2 usage · 5 Alex must trust folders first
"""

import argparse
import base64
import glob
import hashlib
import json
import os
import re
import secrets
import shlex
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

STATE = os.path.expanduser("~/.config/herdr/ports")
SECRET = re.compile(r"(^|/)(\.env(\..*)?|[^/]*(credential|secret)[^/]*|id_(rsa|ed25519)[^/]*|[^/]*\.(pem|key|p12|pfx))$", re.I)
SECRET_DIR = re.compile(r"(^|/)secrets/", re.I)
SHELL_JOB = re.compile(r"shell-snapshots/")
HOME = os.path.expanduser("~")


class Stop(Exception):
    pass


# ---------- ops: run on the machine that holds the data, JSON in, JSON out -----------------

def git(path, *args, env=None, check=True):
    p = subprocess.run(["git", "-C", path, "-c", "core.hooksPath=/dev/null", *args], capture_output=True,
                       text=True, env={**os.environ, **(env or {})})
    if check and p.returncode:
        raise Stop(f"git {args[0]} failed in {path}: {(p.stderr or p.stdout).strip()[:300]}")
    return p.stdout.strip("\n") if p.returncode == 0 else None


def encode(path):
    return re.sub(r"[^A-Za-z0-9]", "-", path)


def on_disk(path):
    """The path as the disk spells it: macOS opens WellMed and wellmed alike, Linux does not."""
    out = "/"
    for part in path.strip("/").split("/"):
        try:
            names = os.listdir(out)
        except OSError:
            names = []
        out = os.path.join(out, part if part in names else next((n for n in names if n.lower() == part.lower()), part))
    return out


def is_secret(rel):
    return bool(SECRET.search(rel) or SECRET_DIR.search(rel))


def untracked(path):
    return [f for f in (git(path, "ls-files", "-z", "--others", "--exclude-standard") or "").split("\0") if f]


def trees(path, leave=()):
    """(working-tree hash, staged hash) without touching the real index."""
    staged = git(path, "write-tree")
    tmp = os.path.join(git(path, "rev-parse", "--absolute-git-dir"), f"port-index-{os.getpid()}")
    env = {"GIT_INDEX_FILE": tmp}
    try:
        git(path, "read-tree", staged, env=env)
        git(path, "add", "-A", env=env)
        for f in leave:
            git(path, "update-index", "--force-remove", "--", f, env=env)
        return git(path, "write-tree", env=env), staged
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def repo_state(path):
    top = git(path, "rev-parse", "--show-toplevel", check=False)
    if not top:
        return None
    gitdir = git(top, "rev-parse", "--absolute-git-dir")
    common = os.path.realpath(os.path.join(top, git(top, "rev-parse", "--git-common-dir")))
    dirty = [x[3:] for x in (git(top, "status", "--porcelain", "-z", "-uall", "--no-renames") or "").split("\0") if x]
    busy = [n for n in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")
            if os.path.exists(os.path.join(gitdir, n))]
    return {"path": top, "main": os.path.dirname(common), "linked": os.path.realpath(gitdir) != common,
            "branch": git(top, "symbolic-ref", "--short", "-q", "HEAD", check=False) or None,
            "head": git(top, "rev-parse", "HEAD"), "dirty": dirty, "busy": busy,
            "unpushed": int(git(top, "rev-list", "--count", "HEAD", "--not", "--remotes") or 0),
            "secrets": [f for f in untracked(top) if is_secret(f)]}


def transcript_of(sid):
    hits = [f for d in glob.glob(HOME + "/.claude*") for f in glob.glob(f"{d}/projects/*/{sid}.jsonl")]
    hits = sorted({os.path.realpath(f) for f in hits}, key=os.path.getmtime)
    return hits[-1] if hits else None


def paths_in(transcript):
    """(files the conversation edited, other paths it named in shell commands)."""
    written, named = set(), set()
    files = [transcript] + glob.glob(transcript[:-6] + "/subagents/**/*.jsonl", recursive=True)
    for f in files:
        with open(f, errors="replace") as fh:
            for line in fh:
                if '"tool_use"' not in line:
                    continue
                try:
                    content = (json.loads(line).get("message") or {}).get("content")
                except (ValueError, AttributeError):
                    continue
                for x in content if isinstance(content, list) else []:
                    if not isinstance(x, dict) or x.get("type") != "tool_use":
                        continue
                    i = x.get("input") or {}
                    if x.get("name") in ("Edit", "Write", "NotebookEdit"):
                        written.add(i.get("file_path") or i.get("notebook_path") or "")
                    elif x.get("name") == "Bash":
                        named |= set(re.findall(r"(?:~|\$HOME|" + re.escape(HOME) + r")/[\w./@+-]+", str(i.get("command", ""))))
    fix = lambda p: os.path.normpath(p.replace("$HOME", HOME, 1).replace("~", HOME, 1) if p[:1] in "~$" else p)
    return {fix(p) for p in written if p}, {fix(p) for p in named}


def top_of(path, seen):
    d = path
    while d and not os.path.isdir(d):
        d = os.path.dirname(d)
    if d not in seen:
        seen[d] = git(d, "rev-parse", "--show-toplevel", check=False) if d.startswith(HOME + "/") else None
    return seen[d]


def op_session(sid):
    """Everything about one conversation: process, folder, transcript, repos it touched."""
    proc = {}
    for f in glob.glob(HOME + "/.claude*/sessions/*.json"):
        try:
            d = json.load(open(f))
            if d.get("sessionId") == sid:
                os.kill(d["pid"], 0)
                proc = d
        except (OSError, ValueError, KeyError):
            continue
    t = transcript_of(sid)
    if not t:
        raise Stop(f"no transcript for conversation {sid} on {socket.gethostname()}")
    folder = None
    with open(t, errors="replace") as fh:
        for line in fh:
            m = re.search(r'"cwd":("(?:[^"\\]|\\.)*")', line)
            if m and encode(json.loads(m.group(1))).lower() == os.path.basename(os.path.dirname(t)).lower():
                folder = on_disk(json.loads(m.group(1)))
                break
    if not folder:
        raise Stop(f"{t}: cannot tell which folder this conversation started in")
    jobs, args = [], ""
    if proc:
        ps = lambda *a: subprocess.run(["ps", *a], capture_output=True, text=True).stdout
        args = ps("-o", "args=", "-p", str(proc["pid"])).strip()
        for line in ps("-axo", "pid=,ppid=,args=").splitlines():
            pid, ppid, cmd = (line.split(None, 2) + ["", ""])[:3]
            if ppid == str(proc["pid"]) and SHELL_JOB.search(cmd):
                jobs.append({"pid": int(pid), "cmd": cmd})
    written, named = paths_in(t)
    seen, repos = {}, {}
    for p in sorted(written) + sorted(named) + [folder]:
        top = top_of(p, seen)
        if top:
            r = repos.setdefault(top, {"written": []})
            if p in written:
                r["written"].append(os.path.relpath(os.path.realpath(p), os.path.realpath(top)))
    out = []
    for top, r in repos.items():
        st = repo_state(top)
        if st and (st["dirty"] or st["unpushed"] or top == top_of(folder, seen)):
            out.append({**st, "written": r["written"], "cwd": top == top_of(folder, seen)})
    return {"id": sid, "folder": folder, "transcript": t, "mb": round(os.path.getsize(t) / 1e6, 1), "jobs": jobs,
            "status": proc.get("status"), "pid": proc.get("pid"), "args": args, "repos": out, "home": HOME}


def op_status(ids):
    out = {}
    for f in glob.glob(HOME + "/.claude*/sessions/*.json"):
        try:
            d = json.load(open(f))
            os.kill(d["pid"], 0)
        except (OSError, ValueError, KeyError):
            continue
        if d.get("sessionId") in ids:
            out[d["sessionId"]] = d.get("status")
    return out


def op_snapshot(path, ref):
    leave = [f for f in untracked(path) if is_secret(f)]
    wip, staged = trees(path, leave)
    head = git(path, "rev-parse", "HEAD")
    for name, tree in (("wip", wip), ("staged", staged)):
        git(path, "update-ref", f"{ref}/{name}", git(path, "commit-tree", tree, "-p", head, "-m", f"port-driver {name}"))
    git(path, "update-ref", f"{ref}/head", head)
    return {"head": head, "wip": wip, "staged": staged}


def slug(branch, head):
    return re.sub(r"[/.]", "-", branch or f"detached-{head[:8]}")


def landed(path):
    """Refs that say: this exact state of `path` is also on the other machine. Written where a move lands
    and, once it is healthy, where it came from. Only a folder still in that state is ever replaced."""
    return "refs/ported-landed/" + hashlib.sha1(os.path.realpath(path).encode()).hexdigest()[:8]


def op_mark(path, wip=None):
    leave = [f for f in untracked(path) if is_secret(f)]
    for name, tree in (("wip", wip or trees(path, leave)[0]), ("all", trees(path)[0])):
        git(path, "update-ref", f"{landed(path)}/{name}", git(path, "commit-tree", tree, "-m", "port-driver landed"))
    return True


def op_target(repo, ref):
    """Where a repo can land here: {"path", "how": same|worktree, "note"} or {"blocked"}."""
    want, main, branch, head = repo["to"], repo["to_main"], repo["branch"], repo["head"]
    if not os.path.isdir(os.path.join(main, ".git")):
        return {"blocked": f"{main} is not cloned here"}
    has = lambda c: git(main, "cat-file", "-e", c + "^{commit}", check=False) is not None
    behind = lambda old: old == head or not has(head) or git(main, "merge-base", "--is-ancestor", old, head, check=False) is not None
    where = {}
    for block in (git(main, "worktree", "list", "--porcelain") or "").split("\n\n"):
        d = dict((x.split(" ", 1) + [""])[:2] for x in block.splitlines())
        if d.get("branch"):
            where[d["branch"].removeprefix("refs/heads/")] = d["worktree"]
    # A move left this folder here (or took it away) and nobody has touched it since: replace it.
    for path in {want, f"{HOME}/.herdr/worktrees/{os.path.basename(main)}/{slug(branch, head)}"}:
        ours = git(main, "rev-parse", "-q", "--verify", f"{landed(path)}/all^{{tree}}", check=False)
        if ours and os.path.isdir(path) and trees(path)[0] == ours and behind(git(path, "rev-parse", "HEAD")):
            return {"path": path, "how": "same", "again": True}
    if os.path.exists(want):
        st = repo_state(want)
        if not st or os.path.realpath(st["path"]) != os.path.realpath(want):
            return {"blocked": f"{want} exists here and is not this repo"}
        tracked = [f for f in st["dirty"] if f not in untracked(want)]
        if st["branch"] == branch and branch and not tracked and not st["busy"]:
            if behind(st["head"]):
                return {"path": want, "how": "same"}
            return {"blocked": f"{want}: {branch} here has commits this driver's copy does not have"}
        why = f"{want} is on {st['branch']}" + (" with uncommitted work" if tracked else "")
    else:
        why = None
    if branch in where:
        return {"blocked": f"{branch} is already checked out here in {where[branch]}" + (", with uncommitted work" if why else "")}
    old = git(main, "rev-parse", "-q", "--verify", f"refs/heads/{branch}", check=False) if branch else None
    if old and not behind(old):
        return {"blocked": f"{branch} here has commits this driver's copy does not have"}
    path = want
    if why:
        path = f"{HOME}/.herdr/worktrees/{os.path.basename(main)}/{slug(branch, head)}"
        if os.path.exists(path):
            return {"blocked": f"{why}, and {path} exists too"}
    return {"path": path, "how": "worktree", "note": why}


def op_unpack(repo, target, ref):
    path, branch, head = target["path"], repo["branch"], git(repo["to_main"], "rev-parse", f"{ref}/head")
    if target["how"] == "worktree" and not os.path.exists(path):
        main = repo["to_main"]
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if not branch:
            git(main, "worktree", "add", "-q", "--detach", path, head)
        elif git(main, "rev-parse", "-q", "--verify", f"refs/heads/{branch}", check=False):
            git(main, "worktree", "add", "-q", path, branch)
        else:
            git(main, "worktree", "add", "-q", "--no-track", "-b", branch, path, head)
            if git(main, "rev-parse", "-q", "--verify", f"refs/remotes/origin/{branch}", check=False):
                git(path, "branch", "-q", f"--set-upstream-to=origin/{branch}")
    if target.get("again"):                  # take out what the earlier try put here, and nothing else
        put = set((git(path, "ls-tree", "-r", "-z", "--name-only", f"{landed(path)}/wip") or "").split("\0"))
        git(path, "read-tree", "--reset", "-u", "HEAD")
        for f in put & set(untracked(path)):
            os.remove(os.path.join(path, f))
    here = untracked(path)
    if git(path, "rev-parse", "HEAD") != head:
        git(path, "merge", "-q", "--ff-only", head)
    git(path, "read-tree", "-m", "-u", "HEAD", f"{ref}/wip")     # refuses to overwrite a file already here
    git(path, "read-tree", f"{ref}/staged")
    git(path, "update-index", "-q", "--refresh", check=False)
    wip, staged = trees(path, here)
    op_mark(path, wip)
    return {"path": path, "head": git(path, "rev-parse", "HEAD"), "wip": wip, "staged": staged,
            "branch": git(path, "symbolic-ref", "--short", "-q", "HEAD", check=False) or None}


def op_forget(path, port):
    """Drop this move's refs once everything is up on the other side."""
    for r in (git(path, "for-each-ref", "--format=%(refname)", f"refs/ported/{port}", check=False) or "").split():
        git(path, "update-ref", "-d", r)
    return True


def op_trust(folders):
    try:
        known = json.load(open(HOME + "/.claude.json")).get("projects") or {}
    except (OSError, ValueError):
        known = {}
    return {f: {"exists": os.path.isdir(f), "trusted": bool((known.get(f) or {}).get("hasTrustDialogAccepted"))} for f in folders}


def op_host():
    return {"home": HOME, "host": socket.gethostname().split(".")[0].lower()}


def slurp(path):
    if not os.path.exists(path):
        return ""
    with open(path) as fh:
        return fh.read()


def op_conversation_in(folder, sid, memory_lines):
    """After the tar: check the file arrived, fold the source's memory index into the one here."""
    d = f"{HOME}/.claude/projects/{encode(folder)}"
    index = f"{d}/memory/MEMORY.md"
    if memory_lines:
        old = slurp(index)
        have = old.splitlines()
        links = {m for x in have for m in re.findall(r"\]\(([^)]+)\)", x)}
        add = [x for x in memory_lines if x not in have and not set(re.findall(r"\]\(([^)]+)\)", x)) & links]
        if add:
            os.makedirs(os.path.dirname(index), exist_ok=True)
            with open(index, "a") as fh:
                fh.write(("\n" if old and old[-1:] != "\n" else "") + "\n".join(add) + "\n")
    return {"bytes": os.path.getsize(f"{d}/{sid}.jsonl"), "dir": d}


def op_answered(folder, nonce):
    """Which conversation in this folder has an assistant message carrying the nonce."""
    for f in glob.glob(f"{HOME}/.claude/projects/{encode(folder)}/*.jsonl"):
        if time.time() - os.path.getmtime(f) > 3600:
            continue
        for line in open(f, errors="replace"):
            if nonce in line and '"type":"assistant"' in line:
                return {"id": os.path.basename(f)[:-6]}
    return {"id": None}


# ---------- machines -----------------------------------------------------------------------

class Host:
    def __init__(self, name):
        self.name = name               # None = this machine

    def argv(self, cmd):
        return ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", self.name, cmd] if self.name else ["bash", "-c", cmd]

    def op(self, fn, **kw):
        blob = base64.b64encode(json.dumps([fn, kw]).encode()).decode()
        with open(os.path.abspath(__file__), "rb") as src:
            p = subprocess.run(self.argv(f"python3 - _op {blob}"), stdin=src, capture_output=True, text=True, timeout=300)
        try:
            out = json.loads(p.stdout.splitlines()[-1])
        except (ValueError, IndexError):
            raise Stop(f"{self.name or 'this machine'}: {fn} gave no answer: {p.stderr.strip()[-300:]}") from None
        if "stop" in out:
            raise Stop(out["stop"])
        return out["ok"]


def pipe(src, a, dst, b):
    p = subprocess.Popen(src.argv(a), stdout=subprocess.PIPE)
    q = subprocess.run(dst.argv(b), stdin=p.stdout, capture_output=True, text=True)
    p.stdout.close()
    if p.wait() or q.returncode:
        raise Stop(f"copy failed: {q.stderr.strip()[:300]}")


def ref_of(port, repo):
    return f"refs/ported/{port}/{hashlib.sha1(repo['path'].encode()).hexdigest()[:8]}"


def move_refs(src, dst, repo, ref):
    if dst.name:
        cmd = ["git", "-C", repo["path"], "-c", "core.hooksPath=/dev/null", "push", "-q", "--no-verify", "-f",
               f"{dst.name}:{repo['to_main']}", f"{ref}/*:{ref}/*"]
    else:
        cmd = ["git", "-C", repo["to_main"], "fetch", "-q", "--no-tags", f"{src.name}:{repo['path']}", f"+{ref}/*:{ref}/*"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode:
        raise Stop(f"{repo['path']}: sending commits failed: {p.stderr.strip()[:300]}")


# ---------- the two Herdrs -----------------------------------------------------------------

def run_json(cmd, timeout=60):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if p.returncode:
        raise Stop(f"{' '.join(cmd[:5])} failed: {(p.stderr or p.stdout).strip()[:300]}")
    try:
        d = json.loads(p.stdout)
    except ValueError:
        return {}
    return d.get("result", d) if isinstance(d, dict) else d


QUESTION = re.compile(r"enter to confirm|esc to (exit|cancel)|then enter", re.I)
READY = re.compile(r"^\s*(?:│\s*)?❯(?!\s*(No|Yes|Exit|\d+\.)\b)", re.M)


def wait_ready(screen, seconds=60):
    """"" once Claude's input line has been on screen twice in a row, else why not. Both Herdrs call a
    terminal idle while Claude asks a startup question, and text typed then would answer it."""
    end, good, seen = time.time() + seconds, 0, ""
    while time.time() < end:
        seen = screen()
        if QUESTION.search(seen):
            time.sleep(1)
            if QUESTION.search(screen()):
                return "Claude is asking something before it starts; Alex answers it"
        good = good + 1 if READY.search(seen) and not QUESTION.search(seen) else 0
        if good == 2:
            return ""
        time.sleep(0.7)
    return "Claude's input line did not appear"


def agent_name(label):
    n = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:24] or "driver"
    return (n if n[0].isalpha() else "d-" + n) + "-" + secrets.token_hex(2)


class Tui:
    kind = "tui"

    def __init__(self, machine):
        self.m = machine
        self.h = ["herdr"] + (["--machine", machine] if machine else [])

    def find(self, sid):
        """The conversation's pane plus every other agent of its workspace."""
        panes = run_json(self.h + ["pane", "list"])["panes"]
        tabs = {t["tab_id"]: t["label"] for t in run_json(self.h + ["tab", "list"])["tabs"]}
        spaces = {w["workspace_id"]: w["label"] for w in run_json(self.h + ["workspace", "list"])["workspaces"]}
        row = lambda p: {"pane": p["pane_id"], "agent": p.get("agent"), "status": p.get("agent_status"),
                         "sid": (p.get("agent_session") or {}).get("value"), "label": p.get("label") or p.get("terminal_title_stripped") or "",
                         "tab": tabs.get(p["tab_id"], ""), "space": spaces.get(p["workspace_id"], ""), "ws": p["workspace_id"]}
        rows = [row(p) for p in panes if p.get("agent")]
        me = next((r for r in rows if r["sid"] == sid), None)
        if not me:
            raise Stop(f"no Herdr pane runs conversation {sid}")
        return me, [r for r in rows if r["ws"] == me["ws"] and r is not me]

    def close(self, ws):
        subprocess.run(self.h + ["workspace", "close", ws], capture_output=True)

    def tell(self, pane, text):
        run_json(self.h + ["agent", "prompt", pane, text])

    def open_driver(self, d, folder):
        r = run_json(self.h + ["workspace", "create", "--cwd", folder, "--label", d["space"], "--no-focus"])
        pane = r["root_pane"]["pane_id"]
        d["ws"] = r["workspace"]["workspace_id"]
        run_json(self.h + ["tab", "rename", r["tab"]["tab_id"], d["tab"] or "1"])
        run_json(self.h + ["pane", "split", pane, "--direction", "down", "--ratio", "0.67", "--cwd", folder, "--no-focus"])
        self.name(pane, d["label"])
        return pane

    def open_lane(self, d, lane, folder):
        scope = re.sub(r" lanes( \d+)?$", "", lane["tab"]) or d["space"]
        cmd = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "herdr-slot.py"), "claim", "--name", lane["label"] or "lane",
               "--scope", scope, "--workspace", d["ws"], "--cwd", folder] + (["--machine", self.m] if self.m else [])
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if p.returncode:
            raise Stop(f"no lane slot: {p.stderr.strip()[:300]}")
        return p.stdout.split()[0]

    def name(self, pane, label):
        if label:
            run_json(self.h + ["pane", "rename", pane, label])
            run_json(self.h + ["pane", "report-metadata", pane, "--source", "port", "--display-agent", label])

    def start(self, pane, label, argv):
        p = subprocess.run(self.h + ["agent", "start", agent_name(label), "--kind", "claude", "--pane", pane, "--timeout", "90000", "--", *argv],
                           capture_output=True, text=True, timeout=120)
        if p.returncode:
            return (p.stderr or p.stdout).strip()[:200]
        return wait_ready(lambda: self.screen(pane))

    def ask(self, pane, text, seconds):
        p = subprocess.run(self.h + ["agent", "prompt", pane, text, "--wait", "--timeout", str(seconds * 1000)], capture_output=True, text=True)
        return "" if p.returncode == 0 else (p.stderr or p.stdout).strip()[:200]

    def screen(self, pane):
        return subprocess.run(self.h + ["pane", "read", pane, "--source", "visible"], capture_output=True, text=True).stdout.strip()


class App:
    kind = "app"

    def __init__(self, machine):
        self.m = machine

    def at(self, t):
        return f"{self.m}/{t}" if self.m and "/" not in t else t

    def find(self, sid):
        spaces = run_json(["herdr-app", "ls"])["spaces"]
        me, others = None, []
        pids = {}
        for f in glob.glob(HOME + "/.claude*/sessions/*.json"):
            try:
                d = json.load(open(f))
                pids[d["pid"]] = d["sessionId"]
            except (OSError, ValueError, KeyError):
                continue
        for s in spaces:
            rows = []
            for t in s["tabs"]:
                for i, x in enumerate(t["terminals"]):
                    if not x.get("app"):
                        continue
                    g = run_json(["hc", "get", x["terminal"]])
                    rows.append({"pane": x["terminal"], "agent": "claude" if x["app"] == "claude-code" else x["app"], "status": x["status"],
                                 "sid": pids.get((g.get("foreground") or {}).get("pid")), "label": x.get("name") or "", "tab": t["name"] or "",
                                 "space": s["name"] or os.path.basename(s["folder"]), "ws": s["id"]})
            hit = next((r for r in rows if r["sid"] == sid), None)
            if hit:
                me, others = hit, [r for r in rows if r is not hit]
        if not me:
            raise Stop(f"no terminal in the Herdr app runs conversation {sid}")
        return me, others

    def close(self, ws):
        subprocess.run(["herdr-app", "do", "space.close", "--id", ws, "--confirmed", "true"], capture_output=True)

    def tell(self, pane, text):
        run_json(["hc", "send", "--json", pane, text])

    def _terminals(self, space):
        s = next(x for x in run_json(["herdr-app", "ls"])["spaces"] if x["id"] == space)
        return [(t["id"], x["terminal"], x["pane"]) for t in s["tabs"] for x in t["terminals"]]

    def _new(self, before, space):
        for _ in range(40):
            new = [x for x in self._terminals(space) if x[1] not in before]
            if new:
                return new[0]
            time.sleep(0.25)
        raise Stop("the Herdr app did not show the new terminal")

    def open_driver(self, d, folder):
        before = {s["id"] for s in run_json(["herdr-app", "ls"])["spaces"]}
        run_json(["herdr-app", "do", "space.new", "--name", d["space"], "--tab", d["tab"] or "1", "--folder", folder,
                  "--machine", self.m or "", "--focus", "false"])
        for _ in range(40):
            new = [s["id"] for s in run_json(["herdr-app", "ls"])["spaces"] if s["id"] not in before]
            if new and self._terminals(new[0]):
                break
            time.sleep(0.25)
        else:
            raise Stop("the Herdr app did not open the space")
        d["ws"] = new[0]
        _, term, pane = self._terminals(d["ws"])[0]
        run_json(["herdr-app", "do", "pane.split", "--direction", "down", "--pane", pane])
        if d["label"]:
            run_json(["herdr-app", "do", "pane.rename", "--pane", pane, "--name", d["label"]])
        return self.at(term)

    def open_lane(self, d, lane, folder):
        """Tabs of six, filled three columns wide then a second row, like the terminal grid."""
        tabs = {}
        for tab, term, pane in self._terminals(d["ws"]):
            tabs.setdefault(tab, []).append(pane)
        label = re.sub(r" lanes( \d+)?$", "", lane["tab"]) + " lanes"
        grids = d.setdefault("grids", {}).setdefault(label, [])
        before = {x[1] for x in self._terminals(d["ws"])}
        if not grids or len(grids[-1]["panes"]) >= 6:
            run_json(["herdr-app", "do", "tab.new", "--name", label + (f" {len(grids) + 1}" if grids else ""), "--space", d["ws"],
                      "--folder", folder, "--focus", "false"])
            tab, term, pane = self._new(before, d["ws"])
            grids.append({"tab": tab, "panes": [pane]})
        else:
            g = grids[-1]["panes"]
            at, way = (g[-1], "right") if len(g) < 3 else (g[len(g) - 3], "down")
            run_json(["herdr-app", "do", "pane.split", "--direction", way, "--pane", at])
            _, term, pane = self._new(before, d["ws"])
            g.append(pane)
        run_json(["herdr-app", "do", "pane.rename", "--pane", pane, "--name", lane["label"] or "lane"])
        lane["cd"] = folder
        return self.at(term)

    def name(self, pane, label):
        pass

    def start(self, pane, label, argv, folder=None):
        p = subprocess.run(["hc", "send", "--json", pane, (f"cd {shlex.quote(folder)} && " if folder else "") + shlex.join(["claude", *argv])],
                           capture_output=True, text=True, timeout=60)
        if p.returncode:
            return (p.stderr or p.stdout).strip()[:200]
        for _ in range(180):
            st = (run_json(["hc", "get", pane]).get("status") or {})
            if st.get("app") == "claude-code" and st.get("state") in ("idle", "blocked"):
                return wait_ready(lambda: self.screen(pane))
            time.sleep(0.5)
        return "did not become ready in 90 s"

    def ask(self, pane, text, seconds):
        p = subprocess.run(["hc", "send", "--json", "--wait", "--timeout", str(seconds), pane, text], capture_output=True, text=True)
        return "" if p.returncode == 0 else (p.stderr or p.stdout).strip()[:200]

    def screen(self, pane):
        return subprocess.run(["hc", "read", pane, "--lines", "40"], capture_output=True, text=True).stdout.strip()


# ---------- plan ---------------------------------------------------------------------------

def remap(path, maps):
    for a, b in sorted(maps, key=lambda m: -len(m[0])):
        if path == a or path.startswith(a + "/"):
            return b + path[len(a):]
    return path


def keep_args(args):
    """The launch flags worth repeating: permission mode, model, effort."""
    try:
        w = shlex.split(args)[1:]
    except ValueError:
        return []
    out = []
    for i, x in enumerate(w):
        if x == "--dangerously-skip-permissions" or re.match(r"--(permission-mode|model|effort)=", x):
            out.append(x)
        elif x in ("--permission-mode", "--model", "--effort") and i + 1 < len(w):
            out += [x, w[i + 1]]
    return out


def save(st):
    os.makedirs(STATE, exist_ok=True)
    p = os.path.join(STATE, st["port"] + ".json")
    with open(p + ".tmp", "w") as f:
        json.dump(st, f, indent=1)
    os.replace(p + ".tmp", p)


def load(port):
    try:
        with open(os.path.join(STATE, port + ".json")) as f:
            return json.load(f)
    except OSError:
        raise Stop(f"no plan {port}: run `port-driver.py plan` first") from None


def cmd_plan(a):
    src, dst = Host(a.from_), Host(None if a.from_ else a.to)
    sid = a.session or os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not sid:
        raise Stop("not inside a Claude conversation: pass --session ID")
    kind = a.ui or ("app" if os.environ.get("HC_TERMINAL_ID") else "tui")
    UI = App if kind == "app" else Tui
    me, others = UI(src.name).find(sid)
    lanes, left = [], []
    for o in others:
        is_lane = bool(re.search(r" lanes( \d+)?$", o["tab"]))
        if o["pane"] in a.without or not (is_lane or o["pane"] in a.with_):
            left.append(o)
        else:
            lanes.append(o)
    here, there = src.op("op_host"), dst.op("op_host")
    if here["host"] == there["host"]:
        raise Stop(f"source and target are both {here['host']}")
    port, blocked, repos, elsewhere = sid[:8], [], {}, {}
    for m in [me] + lanes:
        if m["agent"] != "claude" or not m["sid"]:
            blocked.append(f"{m['pane']} ({m['label'] or m['agent']}): only Claude conversations can move; finish it, or leave it with --without {m['pane']}")
            continue
        m["s"] = src.op("op_session", sid=m["sid"])
        for r in m["s"].pop("repos"):
            mine = r["cwd"] or r["linked"] and r["written"] or r["path"] in a.repo
            known = repos.get(r["path"])
            if known:
                known["written"] = sorted(set(known["written"]) | set(r["written"]))
                known["mine"] = known["mine"] or mine
            else:
                repos[r["path"]] = {**r, "mine": mine}
    move = []
    for p, r in sorted(repos.items()):
        if p in a.skip:
            continue
        if r["mine"] or r["written"] and (r["unpushed"] or set(r["dirty"]) & set(r["written"])):
            other = sorted(set(r["dirty"]) - set(r["written"]))
            if not r["linked"] and other and not r["cwd"] and p not in a.repo:
                blocked.append(f"{p}: {len(other)} changed file(s) this driver did not edit ({', '.join(other[:4])}). Take them all with --repo {p}, or leave the repo with --skip {p}")
            if r["busy"]:
                blocked.append(f"{p}: a merge or rebase is in progress")
            move.append(r)
        else:
            elsewhere[p] = r
    maps = [(here["home"], there["home"])]
    for r in move:
        r["to"], r["to_main"] = remap(r["path"], maps[:1]), remap(r["main"], maps[:1])
        r["target"] = dst.op("op_target", repo=r, ref=ref_of(port, r))
        if "blocked" in r["target"]:
            blocked.append(f"{r['path']}: {r['target']['blocked']}")
        elif r["target"]["path"] != r["to"]:
            maps.append((r["path"], r["target"]["path"]))
    for m in [me] + lanes:
        if "s" in m:
            m["to"] = remap(m["s"]["folder"], maps)
    folders = sorted({m["to"] for m in [me] + lanes if "to" in m})
    trust = dst.op("op_trust", folders=folders)
    coming = {r["target"].get("path") for r in move}
    for f, t in trust.items():
        if not t["exists"] and not any(f == c or f.startswith(str(c) + "/") for c in coming):
            blocked.append(f"{f} does not exist on {there['host']}")
    st = {"port": port, "ui": kind, "src": src.name, "dst": dst.name, "src_host": here["host"], "dst_host": there["host"],
          "driver": me, "lanes": lanes, "repos": move, "maps": maps}
    try:
        old = load(port)
        st["opened"] = old.get("opened")
        was = {m["sid"] for m in old["lanes"] if m.get("was_working")}
        for m in lanes:
            m["was_working"] = m["sid"] in was
    except Stop:
        pass
    save(st)

    say = print
    say(f"port {port}: {here['host']} -> {there['host']} ({'Herdr app' if kind == 'app' else 'Herdr terminal'})")
    for m in [me] + lanes:
        s = m.get("s") or {}
        say(f"  {'driver' if m is me else 'lane  '}  {m['label'] or '(no name)'}  [{m['space']} / {m['tab']}]  {s.get('status') or m['status']}, {s.get('mb', '?')} MB  ->  {m.get('to', '?')}")
        for j in s.get("jobs", []) if m is not me else []:
            say(f"          background job still running (pid {j['pid']})")
    for r in move:
        t = r["target"].get("path") or "BLOCKED"
        say(f"  repo    {r['path']}  {r['branch'] or 'detached'}  {len(r['dirty'])} uncommitted, {r['unpushed']} unpushed  ->  {t}")
        if r["target"].get("note"):
            say(f"          new worktree, because {r['target']['note']}")
        for f in r["secrets"]:
            say(f"          stays behind (looks secret): {f}")
    for p, r in elsewhere.items():
        say(f"  stays   {p}: {len(r['dirty'])} uncommitted, {r['unpushed']} unpushed; the driver named this repo but did not edit it with its file tools. Add --repo {p} if the work is its own")
    for o in left:
        say(f"  stays   {o['pane']} {o['label']} [{o['tab']}]  (add with --with {o['pane']})")
    for b in blocked:
        say(f"BLOCKED {b}")
    if any((m.get("s") or {}).get("status") != "idle" for m in lanes):
        say(f"NEXT    lanes are still working: port-driver.py stop-lanes {port}")
    say("ready" if not blocked else f"{len(blocked)} thing(s) to settle first")
    return 1 if blocked else 0


# ---------- stop-lanes ---------------------------------------------------------------------

STOP_TEXT = ("Alex is moving this work to another machine. Stop at the next safe point: do not start anything new, end background jobs you "
             "started, leave files as they are (no need to commit), say in one line what you were doing and what comes next, then end your turn. "
             "You will be told to carry on once you have moved.")


def cmd_stop(a):
    st = load(a.port)
    src = Host(st["src"])
    ui = (App if st["ui"] == "app" else Tui)(st["src"])
    ids = [m["sid"] for m in st["lanes"]]
    now = src.op("op_status", ids=ids)
    for m in st["lanes"]:
        m["was_working"] = m.get("was_working") or now.get(m["sid"]) != "idle"
        if now.get(m["sid"]) != "idle":
            ui.tell(m["pane"], STOP_TEXT)
            print(f"asked {m['label'] or m['pane']} to stop")
    save(st)
    end = time.time() + a.timeout
    while True:
        now = src.op("op_status", ids=ids)
        busy = [m for m in st["lanes"] if now.get(m["sid"]) != "idle"]
        if not busy:
            print("all lanes stopped")
            return 0
        if time.time() > end:
            for m in busy:
                print(f"BLOCKED {m['label'] or m['pane']} is still {now.get(m['sid']) or 'not answering'}")
            return 1
        time.sleep(3)


# ---------- go -----------------------------------------------------------------------------

def ancestors():
    out, pid = set(), os.getpid()
    while pid > 1:
        out.add(pid)
        r = subprocess.run(["ps", "-o", "ppid=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        pid = int(r or 0)
    return out


def settle(st, src, wait):
    """Wait for the driver's own turn to end; refuse if anything else is still running."""
    end, me = time.time() + wait, st["driver"]
    while True:
        s = src.op("op_session", sid=me["sid"])
        if s["status"] in ("idle", "shell", None):
            break
        if time.time() > end:
            raise Stop(f"the driver is still {s['status']} after {wait} s: end its turn, then run go again")
        time.sleep(2)
    mine = ancestors() if not src.name else set()
    other = [j for j in s["jobs"] if j["pid"] not in mine]
    if other:
        raise Stop(f"the driver still has {len(other)} background job(s) running (pid {', '.join(str(j['pid']) for j in other)})")
    now = src.op("op_status", ids=[m["sid"] for m in st["lanes"]])
    busy = [m["label"] or m["pane"] for m in st["lanes"] if now.get(m["sid"]) not in ("idle", None)]
    if busy:
        raise Stop(f"lanes still running: {', '.join(busy)}. Run stop-lanes {st['port']}")


def copy_conversation(src, dst, m):
    s = m["s"]
    d, sid = os.path.dirname(s["transcript"]), m["sid"]
    q = shlex.quote
    to = f"$HOME/.claude/projects/{encode(m['to'])}"
    pipe(src, f"cd {q(d)} && tar cf - {q(sid + '.jsonl')} $(ls -d {q(sid)} 2>/dev/null)", dst, f"mkdir -p {to} && tar xf - -C {to}")
    has = subprocess.run(src.argv(f"cat {q(d)}/memory/MEMORY.md 2>/dev/null"), capture_output=True, text=True).stdout.splitlines()
    if has:            # notes missing there are added; a note that exists on both sides is left alone
        pipe(src, f"cd {q(d)} && tar cf - --exclude MEMORY.md memory", dst, f"tar xkf - -C {to} 2>/dev/null; true")
    got = dst.op("op_conversation_in", folder=m["to"], sid=sid, memory_lines=has)
    size = subprocess.run(src.argv(f"wc -c < {q(s['transcript'])}"), capture_output=True, text=True).stdout.strip()
    if str(got["bytes"]) != size:
        raise Stop(f"conversation {sid}: {got['bytes']} bytes arrived of {size}")


def adopt(dst, m, text):
    """Continue the conversation as a copy with its own id, owned by the target's sign-in. A terminal
    resume stops at "This session belongs to another account"; Alex settled that both accounts are one
    organisation and may share (2026-12-25), and -p with --fork-session is Claude's own way to say so."""
    cmd = shlex.join(["claude", "-p", "--output-format", "json", "--resume", m["sid"], "--fork-session", *keep_args(m["s"]["args"]), text])
    p = subprocess.run(dst.argv(f"cd {shlex.quote(m['to'])} && {cmd} < /dev/null"), capture_output=True, text=True, timeout=400)
    try:
        out = json.loads(p.stdout)
        out = out[-1] if isinstance(out, list) else out
        if not out.get("is_error"):
            return out["session_id"], ""
    except (ValueError, KeyError, IndexError):
        pass
    return None, (p.stderr or p.stdout).strip()[-300:] or "claude gave no answer"


def note(st, m, paths, panes):
    who = "driver" if m is st["driver"] else "lane"
    lines = [f"You ({who}) have been moved from {st['src_host']} to {st['dst_host']}. This conversation continues here.",
             "Paths changed: " + "; ".join(f"{a} is now {b}" for a, b in paths) + ".",
             "Every repo listed in the move has its branch, commits, staged and uncommitted files here. Secret files, ignored files (such as node_modules), "
             "scratch folders and background jobs did not move, and local ports and containers belong to the old machine."]
    if m is st["driver"] and st["lanes"]:
        lines.append("Your lanes moved too; their pane ids changed: " + "; ".join(f"{x['label'] or 'lane'}: {x['pane']} is now {panes[x['pane']]}" for x in st["lanes"]) + ".")
    lines.append("Do no work and use no tools yet. Reply with exactly: MOVED")
    return " ".join(lines)


def cmd_go(a):
    st = load(a.port)
    src, dst = Host(st["src"]), Host(st["dst"])
    members = [st["driver"]] + st["lanes"]
    settle(st, src, a.wait)
    maps = [tuple(m) for m in st["maps"]]
    for r in st["repos"]:
        ref = ref_of(st["port"], r)
        now = src.op("op_snapshot", path=r["path"], ref=ref)
        r["head"] = now["head"]
        move_refs(src, dst, r, ref)
        r["target"] = dst.op("op_target", repo=r, ref=ref)
        if "blocked" in r["target"]:
            raise Stop(f"{r['path']}: {r['target']['blocked']}")
        got = dst.op("op_unpack", repo=r, target=r["target"], ref=ref)
        want = {**now, "branch": r["branch"]}
        bad = [k for k in ("branch", "head", "wip", "staged") if got[k] != want[k]]
        if bad:
            raise Stop(f"{r['path']}: {', '.join(bad)} differ on {st['dst_host']} after the copy")
        print(f"ok    {r['path']} -> {got['path']} ({r['branch'] or 'detached'} {now['head'][:8]}, files identical)", flush=True)
    trust = dst.op("op_trust", folders=sorted({m["to"] for m in members}))
    unknown = [f for f, t in trust.items() if not t["trusted"]]
    if unknown:
        mains = sorted({r["to_main"] for r in st["repos"] for f in unknown if f.startswith(r["target"]["path"])}) or unknown
        cmd = "~/Projects/ai-skills/scripts/pretrust.py " + " ".join(shlex.quote(x) for x in mains)
        print("TRUST Claude has not been approved in: " + ", ".join(unknown))
        print("TRUST Alex runs: " + (f"ssh {st['dst']} '{cmd}'" if st["dst"] else cmd))
        print(f"TRUST then run go {st['port']} again")
        return 5
    for m in members:
        copy_conversation(src, dst, m)
    print(f"ok    {len(members)} conversation(s) copied", flush=True)

    ui = (App if st["ui"] == "app" else Tui)(st["dst"])
    d, panes = st["driver"], {}
    if st.get("opened"):                 # half-open from a try that never reached READY
        ui.close(st["opened"])
    d.pop("grids", None)
    panes[d["pane"]] = ui.open_driver(d, d["to"])
    st["opened"] = d["ws"]
    save(st)
    for m in st["lanes"]:
        panes[m["pane"]] = ui.open_lane(d, m, m["to"])
    st["panes"] = panes
    save(st)

    def bring_up(m):
        pane, nonce = panes[m["pane"]], "PORTED-" + secrets.token_hex(3)
        new, err = adopt(dst, m, note(st, m, maps, panes))
        if new:
            argv = ["--resume", new, *keep_args(m["s"]["args"])]
            err = ui.start(pane, m["label"], argv, m["to"]) if ui.kind == "app" else ui.start(pane, m["label"], argv)
        if not err:
            err = ui.ask(pane, f"Check that this terminal reaches you. Use no tools. Reply with exactly: {nonce}", 240)
        m["new_sid"] = dst.op("op_answered", folder=m["to"], nonce=nonce)["id"]
        if m["new_sid"]:
            print(f"ok    {m['label'] or 'driver'} answered in {pane} (conversation {m['new_sid'][:8]})", flush=True)
            return None
        print(f"SICK  {m['label'] or pane} ({pane}): {err or 'did not answer'}. Its screen:\n"
              + "\n".join("      | " + x for x in ui.screen(pane).splitlines()[-14:]), flush=True)
        return m

    with ThreadPoolExecutor(4) as pool:
        sick = [m for m in pool.map(bring_up, members) if m]
    save(st)
    if sick:
        print(f"NOT READY: {len(sick)} of {len(members)} did not come up on {st['dst_host']}. Keep the originals on {st['src_host']} open. "
              f"\"{d['space']}\" on {st['dst_host']} stays as it is for a look; running go again replaces it.")
        return 1
    for m in st["lanes"]:
        if m.get("was_working"):
            ui.tell(panes[m["pane"]], "The move is done and checked. Carry on with what you were doing.")
            print(f"ok    {m['label'] or 'lane'} told to carry on")
    st["opened"] = None
    save(st)
    for r in st["repos"]:
        src.op("op_forget", path=r["path"], port=st["port"])
        src.op("op_mark", path=r["path"])
        dst.op("op_forget", path=r["target"]["path"], port=st["port"])
    print(f"READY: the driver and {len(st['lanes'])} lane(s) are open and healthy on {st['dst_host']}, in \"{d['space']}\". "
          f"The originals on {st['src_host']} are safe to close; don't type in them.")
    return 0


def main(argv):
    if argv[:1] == ["_op"]:
        fn, kw = json.loads(base64.b64decode(argv[1]))
        try:
            print(json.dumps({"ok": globals()[fn](**kw)}))
        except (Stop, OSError) as exc:
            print(json.dumps({"stop": str(exc)}))
        return 0
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--to", default="homelab2026")
    g.add_argument("--from", dest="from_")
    p.add_argument("--session")
    p.add_argument("--ui", choices=("tui", "app"))
    full = lambda x: os.path.abspath(os.path.expanduser(x))
    p.add_argument("--repo", action="append", default=[], type=full)
    p.add_argument("--skip", action="append", default=[], type=full)
    p.add_argument("--with", dest="with_", action="append", default=[])
    p.add_argument("--without", action="append", default=[])
    p = sub.add_parser("stop-lanes")
    p.add_argument("port")
    p.add_argument("--timeout", type=int, default=300)
    p = sub.add_parser("go")
    p.add_argument("port")
    p.add_argument("--wait", type=int, default=300)
    a = ap.parse_args(argv)
    try:
        return {"plan": cmd_plan, "stop-lanes": cmd_stop, "go": cmd_go}[a.cmd](a)
    except Stop as exc:
        print(f"STOPPED: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
