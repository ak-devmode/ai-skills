"""snapshot_lib.py — a repo's exact files, on another machine. Not a CLI; port-driver.py and heavy.py are.

Approach: the working tree is hashed into a git tree through a scratch index, so nothing in the repo
changes and both sides can compare one hash. Commits travel machine to machine over ssh, never through
GitHub. Work on the far side is an `op_*` function of the calling script: `Host.op` sends that script and
this library over ssh as one program on stdin, so the far machine needs only Python and git.
"""

import base64
import json
import os
import re
import shutil
import socket
import subprocess
import sys

SECRET = re.compile(r"(^|/)(\.env(\..*)?|[^/]*(credential|secret)[^/]*|id_(rsa|ed25519)[^/]*|[^/]*\.(pem|key|p12|pfx))$", re.I)
SECRET_DIR = re.compile(r"(^|/)secrets/", re.I)


class Stop(Exception):
    pass


class Unreachable(Stop):
    """ssh itself failed (its own exit code, 255): nothing is known about the far side."""


# ---------- files --------------------------------------------------------------------------

def git(path, *args, env=None, check=True):
    p = subprocess.run(["git", "-C", path, "-c", "core.hooksPath=/dev/null", *args], capture_output=True,
                       text=True, env={**os.environ, **(env or {})})
    if check and p.returncode:
        raise Stop(f"git {args[0]} failed in {path}: {(p.stderr or p.stdout).strip()[:300]}")
    return p.stdout.strip("\n") if p.returncode == 0 else None


def is_secret(rel):
    return bool(SECRET.search(rel) or SECRET_DIR.search(rel))


def untracked(path):
    return [f for f in (git(path, "ls-files", "-z", "--others", "--exclude-standard") or "").split("\0") if f]


def secrets_in(path):
    """Untracked files that look like secrets: they never travel."""
    return [f for f in untracked(path) if is_secret(f)]


def trees(path, leave=()):
    """(working-tree hash, staged hash) without touching the real index, or its lock: other git commands may be running."""
    real = os.path.join(git(path, "rev-parse", "--absolute-git-dir"), "index")
    tmp = f"{os.path.dirname(real)}/port-index-{os.getpid()}"
    env = {"GIT_INDEX_FILE": tmp}
    try:
        if os.path.exists(real):
            shutil.copyfile(real, tmp)
        staged = git(path, "write-tree", env=env)
        git(path, "read-tree", staged, env=env)
        git(path, "add", "-A", env=env)
        for f in leave:
            git(path, "update-index", "--force-remove", "--", f, env=env)
        return git(path, "write-tree", env=env), staged
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


# ---------- machines -----------------------------------------------------------------------

def host_name():
    """This machine as the accounts map, the launchers and the dispatch log name it: `hostname -s`, in lower case."""
    try:
        p = subprocess.run(["hostname", "-s"], capture_output=True, text=True, timeout=5)
        name = p.stdout.strip() if p.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        name = ""
    return (name or socket.gethostname().split(".")[0]).lower()


def sources(main):
    """{file name: source} of the calling script and this library, on disk or as sent by Host."""
    sent = sys.modules.get("_sent")
    if sent:
        return sent.files
    out = {}
    for f in (os.path.abspath(__file__), main):
        with open(f, encoding="utf-8") as fh:
            out[os.path.basename(f)] = fh.read()
    return out


def program(main, argv):
    """One Python program that is `main` with this library, started with argv."""
    files, name = sources(main), os.path.basename(main)
    return f"""import sys, types
files, name = {files!r}, {name!r}
sent = types.ModuleType("_sent"); sent.files = files; sys.modules["_sent"] = sent
lib = types.ModuleType("snapshot_lib"); lib.__file__ = "snapshot_lib.py"; sys.modules["snapshot_lib"] = lib
exec(compile(files["snapshot_lib.py"], "snapshot_lib.py", "exec"), lib.__dict__)
sys.argv = [name] + {list(argv)!r}
exec(compile(files[name], name, "exec"), {{"__name__": "__main__", "__file__": name}})
"""


TARGET = re.compile(r"((?:[A-Za-z0-9._][A-Za-z0-9._-]*@)?[A-Za-z0-9._][A-Za-z0-9._-]*)(:[0-9]+)?")


def ssh_argv(target, cmd):
    """The one way to run a command on a machine by what Herdr or a person calls it for ssh: `name`, `login@name` or
    `login@name:port`. Anything else, an option above all, is refused before ssh sees it."""
    return ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=15", ssh_place(target), cmd]


def ssh_place(target):
    """ssh takes a port only in a URL."""
    m = TARGET.fullmatch(target)
    if not m:
        raise Stop(f"{target!r} is not a machine's name for ssh")
    return f"ssh://{target}" if m[2] else target


class Host:
    """A machine that runs op_* functions of the script `main` (set by the calling script)."""
    main = None

    def __init__(self, name):
        self.name = name               # None = this machine

    def argv(self, cmd):
        return ssh_argv(self.name, cmd) if self.name else ["bash", "-c", cmd]

    def url(self, path):
        """For git, whose short form has no room for a port."""
        place = ssh_place(self.name) if self.name else ""
        return place + path if place.startswith("ssh://") else f"{place}:{path}" if place else path

    def program(self, mode, fn, kw):
        return program(self.main, [mode, base64.b64encode(json.dumps([fn, kw]).encode()).decode()]).encode()

    def op(self, fn, **kw):
        p = subprocess.run(self.argv("python3 -"), input=self.program("_op", fn, kw), capture_output=True, timeout=300)
        err = p.stderr.decode(errors="replace").strip()[-300:]
        try:
            out = json.loads(p.stdout.decode(errors="replace").splitlines()[-1])      # a login shell may print before it
            if not isinstance(out, dict) or len(out) != 1 or not {"ok", "stop"} & set(out):
                raise ValueError("not serve()'s answer")
        except (ValueError, IndexError):
            kind = Unreachable if self.name and p.returncode == 255 else Stop
            raise kind(f"{self.name or 'this machine'}: {fn} gave no answer: {err}") from None
        if "stop" in out:
            raise Stop(out["stop"])
        return out["ok"]


def serve(argv, functions):
    """The far side of Host.op: run one function, print its answer as JSON. None when argv is not an op."""
    if argv[:1] != ["_op"]:
        return None
    fn, kw = json.loads(base64.b64decode(argv[1]))
    try:
        print(json.dumps({"ok": functions[fn](**kw)}))
    except (Stop, OSError) as exc:
        print(json.dumps({"stop": str(exc)}))
    return 0


def move_refs(src, dst, repo, ref):
    """Copy refs under `ref` from repo["path"] on src to repo["to_main"] on dst. One of the two is this machine."""
    if dst.name:
        cmd = ["git", "-C", repo["path"], "-c", "core.hooksPath=/dev/null", "push", "-q", "--no-verify", "-f",
               dst.url(repo["to_main"]), f"{ref}/*:{ref}/*"]
    else:
        cmd = ["git", "-C", repo["to_main"], "fetch", "-q", "--no-tags", src.url(repo["path"]), f"+{ref}/*:{ref}/*"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode:
        cut = re.search(r"Could not read from remote|disconnect|hung up|Broken pipe|early EOF|Connection ", p.stderr)
        raise (Unreachable if cut else Stop)(f"{repo['path']}: sending commits failed: {p.stderr.strip()[:300]}")
