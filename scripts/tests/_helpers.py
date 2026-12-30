"""Shared helpers for scripts/tests.

Approach: the scripts under test are hyphenated executables (`verify-run.py`), which
`import` cannot name, so tests either run them as subprocesses — the way skills call
them, exit code and stdout included — or load one by path when a unit test needs a
function directly. Stdlib only: the tests must run on a fresh clone with Python >= 3.9
and nothing installed.
"""

import importlib.util
import json
import os
import subprocess
import sys
import tempfile

SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(SCRIPTS)

# Tests never reach the live decision queue. A session that runs the suite may carry
# DECISION_QUEUE_URL (settings env) and sit in a registered driver pane, and a test that
# calls packet.py in-process would then POST its fixtures to Alex's real queue (it did,
# 2026-10-28: five test cards). Scrub both at import; a test that wants a queue or a pane
# sets its own (dispatch_env, a stub server URL).
for _k in [k for k in os.environ if k == "DECISION_QUEUE_URL" or k.startswith(("HERDR_", "HC_")) or k == "PACKET_OUTBOX"]:
    del os.environ[_k]

# Nor a real queue: a test that wants one brings its own config (_heavy.py).
os.environ["HEAVY_CONFIG"] = os.path.join(os.sep, "nonexistent", "heavy.toml")

# Nor the user's lock directory: verify_lib.locked keeps its files there for good.
_locks = tempfile.TemporaryDirectory()
os.environ["VERIFY_LOCK_DIR"] = _locks.name


def script(name):
    """Absolute path of scripts/<name>, or of a repo-relative path like verify/scripts/x.py."""
    return os.path.join(REPO if "/" in name else SCRIPTS, name)


def run(name, *args, cwd=None, env=None, timeout=60):
    """Run scripts/<name> with the current interpreter; return CompletedProcess (text)."""
    path = script(name)
    cmd = [sys.executable, path] if name.endswith(".py") else [path]
    return subprocess.run(cmd + list(args), cwd=cwd, env=env, timeout=timeout,
                          capture_output=True, text=True)


def far_machine(home, name="box", clone=True):
    """A folder for PATH whose `ssh` reaches one machine, `name`, also with a login or a port: the command runs here,
    with its own home, <home>/<name>.
    With `clone`, that home has an ai-skills clone that is level with its origin, <home>/origin.git."""
    far, bin_ = os.path.join(home, name), os.path.join(home, name + "-bin")
    os.makedirs(far)
    os.makedirs(os.path.join(bin_, "far"))
    for path, body in (("ssh", f'for a in "$@"; do last=$a; case "$a" in {name}|*@{name}|ssh://*{name}:*) known=1;; esac; done\n[ "$known" ] || {{ echo no such host >&2; exit 255; }}\nHOME="{far}" PATH="{bin_}/far:$PATH" exec env -u DECISION_QUEUE_URL bash -c "$last"'), ("far/hostname", f"echo {name}")):
        with open(os.path.join(bin_, path), "w") as f:
            f.write("#!/bin/sh\n" + body + "\n")
        os.chmod(f.name, 0o755)
    if clone:
        git = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *a], check=True, capture_output=True)
        git("init", "-q", "--bare", "-b", "main", os.path.join(home, "origin.git"))
        git("clone", "-q", os.path.join(home, "origin.git"), os.path.join(home, "seed"))
        git("-C", os.path.join(home, "seed"), "commit", "-q", "--allow-empty", "-m", "one")
        git("-C", os.path.join(home, "seed"), "push", "-q", "origin", "HEAD:main")
        git("clone", "-q", os.path.join(home, "origin.git"), os.path.join(far, "Projects", "ai-skills"))
    return bin_


def load(name):
    """Import scripts/<name> as a module by path, for direct unit tests."""
    mod_name = os.path.splitext(name)[0].replace("-", "_")
    spec = importlib.util.spec_from_file_location(mod_name, script(name))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SESSION = "sess-driver"  # the agent session dispatch_env runs as


def dispatch_env(tmp, mode, pane="w9:p2"):
    """Env that puts this process in herdr pane `pane` with a fresh $HOME whose dispatch log
    (~/.config/herdr/concurrency-log.jsonl) holds, for the inverted rule (Alex 86) —
    "driver": this pane registered as the driver on this host; "lane": this pane dispatched as a
    lane; "unregistered": records for other panes only (a helper / review pane); "reused": this
    pane registered, then a lane dispatched into the same id; "alias": this pane registered under
    this host's FQDN form, not the normalized name (10.3-r4-03); "blank-host": registered with no machine;
    "other-host": registered on another server; "other-pane": another pane registered; "none":
    no log; "unreadable": a log line that is not JSON; "new-session": this pane registered by
    another session, never closed — herdr reused the id (Alex 97, 10.3-r6-03); "no-session": a
    registration that carries no session id. The env is session SESSION."""
    home = tempfile.mkdtemp(dir=tmp)
    me = load("placement.py").this_host()
    lane = lambda pane_id, status="dispatched", machine=me: json.dumps(
        {"scope": "10", "task": "t", "pane_id": pane_id, "status": status, "machine": machine})
    drv = lambda pane_id, machine=me, session=SESSION: json.dumps(
        {"kind": "driver", "scope": "10", "task": "driver", "pane_id": pane_id, "status": "driver",
         **({"machine": machine} if machine is not None else {}),
         **({"session": session} if session is not None else {})})
    lines = {"driver": [lane("w9:p1"), drv(pane)],
             "lane": [drv("w9:p1"), lane(pane)],
             "unregistered": [drv("w9:p1"), lane("w9:p3"), lane("w9:p4", "done")],
             "reused": [drv(pane), lane(pane)],
             "alias": [drv(pane, me + ".lan")],
             "blank-host": [drv(pane, None)],
             "other-host": [drv(pane, "elsewhere-box")],
             "other-pane": [drv("w9:p1")],
             "unreadable": [drv(pane), "{not json"],
             "new-session": [drv(pane, session="sess-gone")],
             "no-session": [drv(pane, session=None)]}.get(mode)
    if lines is not None:
        os.makedirs(os.path.join(home, ".config", "herdr"))
        with open(os.path.join(home, ".config", "herdr", "concurrency-log.jsonl"), "w") as f:
            f.write("\n".join(lines) + "\n")
    return {"HOME": home, "HERDR_PANE_ID": pane, "HERDR_WORKSPACE_ID": "w9", "CLAUDE_CODE_SESSION_ID": SESSION}
