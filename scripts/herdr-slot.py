#!/usr/bin/env python3
"""herdr-slot.py — hand out panes of the 3x2 lanes grid, so nobody has to split one by hand.

Approach: the grid (`herdr` skill §5) kept breaking because the driver had to remember which of
its six panes was free, helpers split a lane's own pane, and teardown closed panes, after which
the neighbours grow into the hole. Here herdr itself is the record: every claim reads the live
panes, under a lock, and takes, tab by tab (`<scope> lanes`, `<scope> lanes 2` …):
  1. an empty pane (never-named ones first)
  2. a hole left by a closed pane, where the grid can be put back: a column that is one pane
     high in a three-column tab, or a tab down to its last pane
or, when no tab has room, a new lanes tab of six.
A pane is empty when its foreground process is the shell itself, no agent is attached, and nobody
claimed it in the last CLAIM_S seconds (the time between a claim and its launch). Claims are kept
in ~/.config/herdr/slots.json for that window only. `free` empties a pane and keeps it, which is
what teardown runs instead of `herdr pane close`.

A pane is handed out only once its shell is proved to be in --cwd and its lane record is in the dispatch log of the machine
it is on, so what runs there can never register as a driver; `free` closes that record. A slot on another machine is refused
while that machine's ai-skills clone is behind origin/main (placement.clone_refusal).

LIMITS (Alex, 2026-12-24) counts agents that are working or blocked in every lanes tab of the
machine: 4-6 is normal, 7-8 warns, past that `claim` exits 4 until the driver has asked Alex and
passes --over. `helper` only ever warns, so a lane is never stuck. Other machines have no limit.

Usage:
  herdr-slot.py claim  [--name TASK] [--scope S] [--workspace ID] [--cwd DIR] [--machine HOST]
                       [--over] [--source SKILL]      prints `<pane> <slot a1..a6> <tab label>`
  herdr-slot.py helper [--cwd DIR] [--name TASK]      prints the pane id only
  herdr-slot.py free   <pane> [--machine HOST] [--force]
  herdr-slot.py status [--machine HOST]
    --scope      tab label is `<scope> lanes`; default: the lanes tab the caller sits in, else
                 the workspace's name
    --workspace  default $HERDR_WORKSPACE_ID (required with --machine)
    --force      free a pane whose agent is still working, or that runs some other program
Exit: 0 ok · 1 herdr call failed, or refused · 2 usage · 3 no herdr server · 4 over the limit
"""

import argparse
import fcntl
import importlib.util
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LIMITS = {"ak-mba2025": (6, 8)}   # host: (normal up to, ask past)
CLAIM_S = 120
LANES = re.compile(r"^(?P<base>.+ lanes)(?: (?P<n>\d+))?$")
SHELLS = {"zsh", "bash", "sh", "fish", "dash"}


class Refused(Exception):
    pass


def is_own(h, p):
    """Whether pane `p` is the one this runs in, however the caller spelled it: naming this very machine with --machine, or
    a pane that moved and got a new id. Both ends show the same terminal then; with no answer to compare, an equal id counts."""
    me = os.environ.get("HERDR_PANE_ID")
    if not me:
        return False
    own = (Herdr().call("pane", "get", me, soft=True) or {}).get("pane") or {}
    if own.get("terminal_id") and p.get("terminal_id"):
        return own["terminal_id"] == p["terminal_id"]
    return p["pane_id"] == me


def state_dir():
    return os.path.expanduser("~/.config/herdr")


def sh(cmd, timeout=40):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", str(exc)
    return p.returncode, p.stdout, p.stderr


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), os.path.join(HERE, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def herdr_ui():
    """herdr-ui.py, the one script that names the herdr programs."""
    return load("herdr-ui")


def clone_refusal(machine):
    return load("placement").clone_refusal(machine)


def drop_claim(h, pane):
    with Lock():
        claims = read_claims()
        claims.pop(f"{h.host}:{pane}", None)
        write_claims(claims)


class Herdr:
    def __init__(self, machine=None):
        self.machine = machine
        self.base = herdr_ui().Tui.cmd(machine)
        self.host = (machine or socket.gethostname()).split(".")[0].lower()

    def call(self, *args, soft=False):
        rc, out, err = sh(self.base + list(args))
        if rc:
            if soft:
                return None
            raise Refused(f"herdr {' '.join(args[:2])} failed: {(err or out).strip()[:200]}")
        try:
            return json.loads(out).get("result") or {}
        except ValueError:
            return {}

    def tabs(self):
        return self.call("tab", "list")["tabs"]

    def panes(self):
        return self.call("pane", "list")["panes"]

    def rects(self, pane):
        return self.call("pane", "layout", "--pane", pane)["layout"]["panes"]

    def foreground(self, pane):
        """(process names, pids, True when only the shell runs)."""
        info = (self.call("pane", "process-info", "--pane", pane, soft=True) or {}).get("process_info")
        if not info:
            return [], [], False
        procs = info.get("foreground_processes") or []
        idle = bool(procs) and all(p["pid"] == info.get("shell_pid") and p["name"].lstrip("-") in SHELLS for p in procs)
        return [p["name"] for p in procs], [p["pid"] for p in procs], idle


# ---------- claims in flight ---------------------------------------------------------

def read_claims():
    try:
        with open(os.path.join(state_dir(), "slots.json")) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return {k: t for k, t in data.items() if time.time() - t < CLAIM_S}


def write_claims(claims):
    path = os.path.join(state_dir(), "slots.json")
    with open(path + ".tmp", "w") as f:
        json.dump(claims, f)
    os.replace(path + ".tmp", path)


class Lock:
    def __enter__(self):
        os.makedirs(state_dir(), exist_ok=True)
        self.f = open(os.path.join(state_dir(), "slots.lock"), "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)

    def __exit__(self, *_):
        self.f.close()


# ---------- the grid -----------------------------------------------------------------

def ordered(rects):
    """Rects column by column, top to bottom: the a1..a6 order."""
    return sorted(rects, key=lambda r: (r["rect"]["x"], r["rect"]["y"]))


def columns(rects):
    cols = {}
    for r in ordered(rects):
        cols.setdefault(r["rect"]["x"], []).append(r)
    return list(cols.values())


def split(h, pane, direction, ratio, cwd):
    r = h.call("pane", "split", pane, "--direction", direction, "--ratio", str(ratio), "--cwd", cwd, "--no-focus")
    return r["pane"]["pane_id"]


def refill(h, rects, cwd):
    """Put a pane back into a broken grid; its id, or None when the shape cannot be restored."""
    if len(rects) == 1:
        a1 = rects[0]["pane_id"]
        a3 = split(h, a1, "right", 0.333, cwd)
        a5 = split(h, a3, "right", 0.5, cwd)
        a2 = split(h, a1, "down", 0.5, cwd)
        split(h, a3, "down", 0.5, cwd)
        split(h, a5, "down", 0.5, cwd)
        return a2
    cols = columns(rects)
    if len(cols) == 3:
        for col in cols:
            if len(col) == 1:
                return split(h, col[0]["pane_id"], "down", 0.5, cwd)
    return None


def slot_name(h, pane):
    ids = [r["pane_id"] for r in ordered(h.rects(pane))]
    return f"a{ids.index(pane) + 1}"


def is_free(h, p, claims):
    if p.get("agent") or f"{h.host}:{p['pane_id']}" in claims:
        return False
    return h.foreground(p["pane_id"])[2]


def busy_count(h, tabs, panes, claims):
    lanes = {t["tab_id"] for t in tabs if LANES.match(t["label"])}
    return sum(1 for p in panes if p["tab_id"] in lanes and (
        p.get("agent_status") in ("working", "blocked")
        or (not p.get("agent") and f"{h.host}:{p['pane_id']}" in claims)))


def resolve(h, a, tabs, panes):
    """(workspace id, `<scope> lanes`) this caller's panes belong to."""
    clash = herdr_ui().clash()
    if clash and not a.workspace:
        raise Refused(f"{clash}; name the --workspace")
    me = None if a.machine else os.environ.get("HERDR_PANE_ID")
    mine = next((p for p in panes if p["pane_id"] == me), None)
    ws = a.workspace or (mine or {}).get("workspace_id") or (None if a.machine else os.environ.get("HERDR_WORKSPACE_ID"))
    if not ws:
        raise SystemExit("herdr-slot: needs --workspace (no herdr pane here, or --machine given)")
    if a.scope:
        return ws, f"{a.scope} lanes"
    tab = next((t for t in tabs if mine and t["tab_id"] == mine["tab_id"]), None)
    m = LANES.match(tab["label"]) if tab and tab["workspace_id"] == ws else None
    if m:
        return ws, m["base"]
    label = next((w["label"] for w in h.call("workspace", "list")["workspaces"] if w["workspace_id"] == ws), None)
    if not label:
        raise Refused(f"no workspace {ws} on {h.host}")
    return ws, f"{label} lanes"


def find(h, ws, base, cwd, tabs, panes, claims):
    ours = []
    for t in tabs:
        m = LANES.match(t["label"])
        if t["workspace_id"] == ws and m and m["base"] == base:
            ours.append((int(m["n"] or 1), t))
    ours.sort(key=lambda x: x[0])
    for _, t in ours:  # the first tab with room, so the grids fill up in order
        inside = {p["pane_id"]: p for p in panes if p["tab_id"] == t["tab_id"]}
        if not inside:
            continue
        rects = ordered(h.rects(next(iter(inside))))
        free = [(bool(inside[r["pane_id"]].get("label")), i, r["pane_id"]) for i, r in enumerate(rects)
                if r["pane_id"] in inside and is_free(h, inside[r["pane_id"]], claims)]
        pane = min(free)[2] if free else refill(h, rects, cwd)
        if pane:
            return pane, t["label"]
    n = max([n for n, _ in ours], default=0) + 1
    label = base if n == 1 else f"{base} {n}"
    cmd = [os.path.join(HERE, "herdr-pane.sh"), "grid", label, "--workspace", ws, "--cwd", cwd]
    rc, out, err = sh(cmd + (["--machine", h.machine] if h.machine else []))
    if rc or len(out.split()) != 6:
        raise Refused(f"new lanes tab failed: {(err or out).strip()[:200]}")
    return out.split()[0], label


def cmd_claim(a, helper=False):
    h = Herdr(a.machine)
    cwd = a.cwd or ("~" if a.machine else os.getcwd())
    if not cwd.startswith(("/", "~")):
        if a.machine:
            raise Refused(f"--cwd {cwd}: name the whole path on {h.host}")
        cwd = os.path.abspath(cwd)
    behind = clone_refusal(a.machine)
    if behind:
        raise Refused(behind)
    with Lock():
        claims = read_claims()
        tabs, panes = h.tabs(), h.panes()
        ws, base = resolve(h, a, tabs, panes)
        normal, most = LIMITS.get(h.host, (None, None))
        n = busy_count(h, tabs, panes, claims) + 1
        if most and n > most and not helper and not a.over:
            print(f"herdr-slot: this would be agent {n} working on {h.host}; past {most} ask Alex, "
                  "then rerun with --over (or place it on homelab2026)", file=sys.stderr)
            return 4
        if normal and n > normal:
            print(f"herdr-slot: warning — agent {n} working on {h.host} (normal is up to {normal})", file=sys.stderr)
        pane, label = find(h, ws, base, cwd, tabs, panes, claims)
        claims[f"{h.host}:{pane}"] = time.time()
        write_claims(claims)
    ui = herdr_ui()
    try:
        tui, slot = ui.Tui(a.machine, run=sh), slot_name(h, pane)
        tui.empty(pane)
        tui.enter(pane, cwd)
        ui.lane_record(a.machine, pane, a.name or a.cmd, base[:-len(" lanes")], cwd)
    except (Refused, ui.Stop) as exc:
        drop_claim(h, pane)
        raise Refused(f"{pane} was not handed out: {exc}")
    if a.name:
        cmd = [os.path.join(HERE, "herdr-pane.sh"), "name", pane, a.name, "--source", a.source]
        rc, _, err = sh(cmd + (["--machine", h.machine] if h.machine else []))
        if rc:
            print(err.strip(), file=sys.stderr)
    print(pane if helper else f"{pane} {slot} {label}")
    return 0


def cmd_free(a):
    h = Herdr(a.machine)
    p = next((p for p in h.panes() if p["pane_id"] == a.pane), None)
    if not p:
        raise Refused(f"no pane {a.pane} on {h.host}")
    tab = next(t for t in h.tabs() if t["tab_id"] == p["tab_id"])
    if not LANES.match(tab["label"]):
        raise Refused(f"{a.pane} is in tab '{tab['label']}', not a lanes tab")
    if is_own(h, p):
        raise Refused("that is this session's own pane")
    names, pids, idle = h.foreground(a.pane)
    if not idle:
        if not pids:
            raise Refused(f"cannot read what runs in {a.pane}")
        if not a.force and (p.get("agent_status") in ("working", "blocked") or not p.get("agent")):
            raise Refused(f"{a.pane} still runs {', '.join(names)} ({p.get('agent_status')}); --force to end it")
        if h.machine:
            sh(["ssh", "-o", "BatchMode=yes", h.machine, "kill " + " ".join(map(str, pids))])
        else:
            for pid in pids:
                try:
                    os.kill(pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
        for _ in range(20):
            time.sleep(0.5)
            if h.foreground(a.pane)[2]:
                break
        else:
            raise Refused(f"{', '.join(names)} did not exit; {a.pane} left as it is")
    h.call("pane", "rename", a.pane, "--clear")
    for source in ("concurrency", "promote", "review", "herdr", "port"):      # port: panes named before 13.1 changed it
        h.call("pane", "report-metadata", a.pane, "--source", source, "--clear-display-agent")
    ui = herdr_ui()
    try:      # whatever comes here next, a driver included, is not the lane that has ended
        ui.lane_record(a.machine, a.pane, p.get("label") or "slot", LANES.match(tab["label"])["base"][:-len(" lanes")], None, "done")
    except ui.Stop as exc:
        raise Refused(f"{a.pane} is empty, but its lane record is still open, so the slot stays claimed; free it again: {exc}")
    drop_claim(h, a.pane)
    print(f"{a.pane} free ({tab['label']} {slot_name(h, a.pane)})")
    return 0


def cmd_status(a):
    h = Herdr(a.machine)
    claims, tabs, panes = read_claims(), h.tabs(), h.panes()
    for t in tabs:
        inside = {p["pane_id"]: p for p in panes if p["tab_id"] == t["tab_id"]}
        if not LANES.match(t["label"]) or not inside:
            continue
        rects = ordered(h.rects(next(iter(inside))))
        print(f"{t['label']}  ({t['workspace_id']}, {len(rects)} of 6 panes)")
        for i, r in enumerate(rects, 1):
            p = inside[r["pane_id"]]
            state = "free" if is_free(h, p, claims) else (p["agent_status"] if p.get("agent") else "in use")
            print(f"  a{i}  {p['pane_id']:<9} {state:<8} {p.get('label') or ''}")
    n, most = busy_count(h, tabs, panes, claims), LIMITS.get(h.host)
    print(f"{n} working on {h.host}" + (f" (normal to {most[0]}, ask past {most[1]})" if most else ""))
    return 0


def main(argv):
    ap = argparse.ArgumentParser(description="Claim, free and list panes of the 3x2 lanes grid.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("claim", "helper"):
        s = sub.add_parser(name)
        for flag in ("--name", "--scope", "--workspace", "--cwd", "--machine"):
            s.add_argument(flag)
        s.add_argument("--source", default="concurrency")
        s.add_argument("--over", action="store_true")
    s = sub.add_parser("free")
    s.add_argument("pane")
    s.add_argument("--machine")
    s.add_argument("--force", action="store_true")
    sub.add_parser("status").add_argument("--machine")
    try:
        a = ap.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    if sh(herdr_ui().Tui.cmd(a.machine, "workspace", "list"))[0]:
        print("herdr-slot: herdr server not answering — report and stop (never start it mid-skill)", file=sys.stderr)
        return 3
    try:
        if a.cmd == "free":
            return cmd_free(a)
        if a.cmd == "status":
            return cmd_status(a)
        return cmd_claim(a, helper=a.cmd == "helper")
    except Refused as exc:
        print(f"herdr-slot: {exc}", file=sys.stderr)
        return 1
    except SystemExit as exc:
        print(exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
