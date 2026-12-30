#!/usr/bin/env python3
"""dispatch-log.py — append one record to the /concurrency dispatch log.

Approach: build the record from flags (never from hand-typed JSON, which is where
quoting breaks), append it as one JSONL line, then read the file's last line back
and compare. A log line that didn't land is exit 1, because /concurrency's hard
rail 6 ("every dispatch and every outcome lands in the JSONL log") is only as good
as the write.

--status driver is the driver registering its OWN pane (Alex 86): a record of kind `driver`,
--task defaulting to `driver`, machine always this host (placement.this_host — `hostname -s`,
lowercased) and `session` = this agent session's id (packet.session_id: $CLAUDE_CODE_SESSION_ID,
$CLAUDE_SESSION_ID, $CODEX_SESSION_ID). packet.py's driver_identity reads it; `/plan` §5.8.2
says who needs one and what it allows. A registration is REFUSED
(exit 3, nothing written) when:
  * the pane is a lane's (lane_open, on this host or in a record naming no machine). Whatever
    opens a lane, helper, review or fix terminal claims it here before handing it out (op_lane,
    a record of kind `lane`), and only its release ends that: a task outcome (done, failed) says
    what became of the work, not that the lane has left the terminal
  * the terminal is one of the Herdr app that another terminal started, or the app does not
    say (packet.lane_refusal)
  * no session id is in the environment — an unbound registration could be inherited by
    whatever session herdr later puts in the pane id
  * the log cannot be read — an open lane record cannot be ruled out (fail closed)
  * the environment names both the Herdr app and the terminal version, whatever --pane says
A --machine naming another host is a usage error for a registration: a driver registers where
it runs; placement.py unloadable raises and writes nothing (fail closed — a registration under
a name packet.py would not match is no registration). Any later record for the pane id closes
the registration; the driver closes its own with --status done at scope end (/plan).

--pane, or --terminal in the Herdr app, is required (and non-blank) for every status. A --terminal
record has `terminal_id` and no `pane_id`. A driver in the app may leave both out: its own
$HC_TERMINAL_ID is used. With --map FOLDER, the scope's folder, it also gets its plan map in the app (herdr-ui.py,
App.plan_map): a failure is one line on stderr and changes nothing else; without --map only the log is written. In the
terminal version --map does nothing. Why a terminal is required: a `driver` record registers the driver,
and any later record for the pane id — a lane dispatched into it, the driver's `done` — closes
it; a record with no pane could do neither, so it is a usage error, not a write.

Usage:
  dispatch-log.py --scope S --status driver --pane "$HERDR_PANE_ID"   [--map FOLDER]   (the driver, /plan §5.8.2; in the app without --pane)
  dispatch-log.py --scope S --task T --status {dispatched,done,blocked,failed} (--pane P | --terminal T)
                  [--seat X] [--branch B] [--worktree W] [--tail TEXT]
                  [--machine HOST] [--account KEY]   (default this host; a box lane names the box:
                                                       pane ids are per server)
                  [--log PATH]          (default ~/.config/herdr/concurrency-log.jsonl)
Output: the written JSON line on stdout.
Exit:   0 written + verified · 1 write did not land · 2 usage · 3 driver registration refused
"""

import argparse
import datetime
import importlib.util
import json
import os
import pathlib
import re
import signal
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from snapshot_lib import Stop, host_name, serve  # noqa: E402

STATUSES = ("dispatched", "done", "blocked", "failed", "driver")
LOG = "~/.config/herdr/concurrency-log.jsonl"
OPEN = ("dispatched", "blocked")     # a task that has not reached done / failed
RELEASED = "released"
MAP_WAIT = 30            # seconds a plan map may take
TRIAL = re.compile(r"/tmp/herdr-ui-selftest-[0-9a-f]{8}\.jsonl")     # herdr-ui.py's selftest keeps out of the real log


def this_host():
    """The one normalization packet.py compares against (10.3-r4-03)."""
    return host_name()


def stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def append(rec, log):
    """Write the record and read it back: (its line, whether it is in the log)."""
    line = json.dumps(rec, ensure_ascii=False)
    os.makedirs(os.path.dirname(log) or ".", exist_ok=True)
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    # parallel lanes append to the same log, so ours may no longer be the last line
    with open(log, encoding="utf-8") as fh:
        return line, line in fh.read().splitlines()[-64:]


# ---------- whose terminal it is ------------------------------------------------------------------------------------------

def records(address, path, host):
    """Every record of a pane or app terminal (None: of each of them) on `host`, or naming no machine, oldest first. ValueError when a line is not a
    record. A missing log has none. Ids are per herdr server, so another machine's records never count."""
    try:
        with open(path, encoding="utf-8") as fh:
            for n, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                rec = json.loads(line)
                if not isinstance(rec, dict):
                    raise ValueError(f"line {n} is not a record")
                if address in (None, rec.get("pane_id"), rec.get("terminal_id")) and str(rec.get("machine") or "").strip().lower() in ("", host):
                    yield rec
    except FileNotFoundError:
        return


def open_lanes(log=None, address=None):
    """{terminal: the record by which a lane has it}, in one reading of the log. A terminal claimed as a lane (kind `lane`) stays
    one until it is released, whatever else is written about it. One dispatched without a claim, as before 13.1, is a lane until
    its task ends."""
    lanes = {}
    for rec in records(address, os.path.expanduser(log or LOG), this_host()):
        for own in {rec.get("pane_id"), rec.get("terminal_id")} - {None}:
            lane = lanes.get(own)
            if rec.get("kind") == "lane":
                lanes[own] = None if rec.get("status") == RELEASED else rec
            elif not (lane and lane.get("kind") == "lane"):
                lanes[own] = rec if rec.get("kind") != "driver" and rec.get("status") in OPEN else None
    return {own: rec for own, rec in lanes.items() if rec}


def lane_open(address, log=None):
    """The record by which a lane has this terminal, or None."""
    return open_lanes(log, address).get(address)


# ---------- run on the machine the terminal is on (snapshot_lib.Host), by whatever opens or closes one -------------------

def op_lane(address, task, scope, status, cwd=None, log=None):
    """Claim a terminal for a lane (status `dispatched`), when it is created, or release it, when nothing of the lane runs in it
    any more. `address`: a pane, or a terminal of the app without its machine. The caller hands it out only when this returns."""
    where = {"pane_id": address} if ":" in address else {"pane_id": None, "terminal_id": address}
    path = os.path.expanduser(log or LOG)
    line, landed = append({"ts": stamp(), "kind": "lane", "scope": scope, "task": task, "worktree": cwd, "status": status, **where, "machine": this_host()}, path)
    if not landed:
        raise Stop(f"the lane record did not land in {path}")
    return line


def op_lane_open(address, log=None):
    try:
        return lane_open(address, log)
    except ValueError as exc:
        raise Stop(f"dispatch log unreadable: {exc}")


def op_open_lanes(log=None):
    try:
        return sorted(open_lanes(log))
    except ValueError as exc:
        raise Stop(f"dispatch log unreadable: {exc}")


def op_lanes(log=None):
    """{terminal: the record by which a lane has it}, for a driver that asks which of them are its scope's."""
    try:
        return open_lanes(log)
    except ValueError as exc:
        raise Stop(f"dispatch log unreadable: {exc}")


def op_release(addresses, log=None):
    """Release whichever of these terminals, all closed now, a lane still has."""
    for address in addresses:
        rec = op_lane_open(address, log)
        if rec:
            op_lane(address, rec.get("task"), rec.get("scope"), RELEASED, rec.get("worktree"), log)


def op_drop_trial(log):
    if TRIAL.fullmatch(log) and os.path.exists(log):
        os.remove(log)


def beside(name):
    """A script beside this one, as a module."""
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), pathlib.Path(__file__).resolve().parent / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def packet():
    """packet.py, for session_id and lane_refusal, the one rule packet.py also decides by."""
    return beside("packet")


def refuse_registration(pane, log, app):
    """'' when `pane` may register as the driver, else why not (module docstring). The message
    a lane sees names no way through: a lane stops."""
    pk = packet()
    if not pk.session_id():
        return ("no session id in the environment ($CLAUDE_CODE_SESSION_ID / $CLAUDE_SESSION_ID / "
                "$CODEX_SESSION_ID) — a registration binds to the session")
    why = pk.lane_refusal(pane, path=log, app=app)
    return f"{why}. A lane never registers, merges or posts: stop." if why else ""


class Late(Exception):
    """Not an OSError, as TimeoutError is: those are caught on the way and taken for a program's failure."""


def plan_map(folder):
    """The driver's plan map beside its terminal in the Herdr app (herdr-ui.py, App.plan_map): "" or, in one line, what is wrong
    with it. Whatever happens to it, within MAP_WAIT seconds, the driver is registered and goes on."""
    def late(*_):
        raise Late(f"no answer in {MAP_WAIT} s")
    before = signal.signal(signal.SIGALRM, late)
    signal.setitimer(signal.ITIMER_REAL, MAP_WAIT)      # it also ends a wait for the lock of the slots, and the program being run
    try:
        beside("herdr-ui").App().plan_map(folder)
        return ""
    except Exception as exc:                            # a map is never worth a driver
        said = " ".join((str(exc) if isinstance(exc, (Stop, Late)) else f"{type(exc).__name__}: {exc}").split())
        return said if said.startswith("the plan map") else f"no plan map: {said}"
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


def main(argv):
    served = serve(argv, globals())
    if served is not None:
        return served
    ap = argparse.ArgumentParser(description="Append a /concurrency dispatch-log record.")
    ap.add_argument("--scope", required=True)
    ap.add_argument("--task")
    ap.add_argument("--status", required=True, choices=STATUSES)
    ap.add_argument("--pane", default="")
    ap.add_argument("--terminal", default="")
    for opt in ("seat", "branch", "worktree", "machine", "account", "tail"):
        ap.add_argument(f"--{opt}")
    ap.add_argument("--map", metavar="FOLDER", help="with --status driver in the Herdr app: show this scope's plan map beside the terminal")
    ap.add_argument("--log", default=os.path.expanduser(LOG))
    a = ap.parse_args(argv)
    if a.map is not None and a.status != "driver":
        ap.error("--map goes with --status driver: only a driver has a plan map")
    unnamed = not a.pane.strip() and not a.terminal.strip()
    if a.status == "driver" or a.task == "driver" and unnamed:                # both speak for this very terminal
        clash = packet().herdr_clash()
        if clash:
            print(f"dispatch-log: driver registration refused: {clash}", file=sys.stderr)
            return 3
    if (a.status == "driver" or a.task == "driver") and unnamed and not os.environ.get("HERDR_PANE_ID"):
        a.terminal = a.terminal or os.environ.get("HC_TERMINAL_ID", "")   # a driver registers its own terminal
    host_part, _, a.terminal = a.terminal.strip().rpartition("/")         # `machine/t7` is t7 on that machine
    if bool(a.pane.strip()) == bool(a.terminal):
        ap.error("name the herdr pane (--pane) or the Herdr app's terminal (--terminal), one of them")
    if host_part and a.machine and a.machine.strip().lower() != host_part.lower():
        ap.error(f"--terminal is on {host_part}, --machine says {a.machine}")
    a.machine = a.machine or host_part.lower() or None
    if a.status == "driver":
        host = this_host()
        if a.machine and a.machine.strip().lower() != host:
            ap.error(f"--status driver registers this host ({host}); --machine {a.machine} is another")
        a.machine, a.task = host, a.task or "driver"
        why = refuse_registration(a.pane.strip() and a.pane or a.terminal, a.log, not a.pane.strip())
        if why:
            print(f"dispatch-log: driver registration refused: {why}", file=sys.stderr)
            return 3
    elif not a.task:
        ap.error("--task is required for a lane record")
    else:  # a record with no machine is invisible to packet.py, so it would close no registration
        a.machine = a.machine or this_host()

    rec = {"ts": stamp(),
           **({"kind": "driver"} if a.status == "driver" else {}), "scope": a.scope, "task": a.task, "seat": a.seat, "branch": a.branch,
           "worktree": a.worktree, "pane_id": a.pane or None, "status": a.status}
    if a.terminal:
        rec["terminal_id"] = a.terminal
    # pane ids are per herdr server, so a box lane's record says which machine (scope 3, plan 3.4)
    if a.status == "driver":
        rec["session"] = packet().session_id()
    for key in ("machine", "account"):
        if getattr(a, key):
            rec[key] = getattr(a, key)
    if a.tail:
        rec["tail"] = a.tail
    line, landed = append(rec, a.log)
    if not landed:
        print(f"dispatch-log: record did not land in {a.log}", file=sys.stderr)
        return 1
    print(line, flush=True)
    own = os.environ.get("HC_TERMINAL_ID", "").strip()
    # A log of its own is a trial, and no trial changes the window. In the terminal version there is no map.
    if a.map is not None and own and own in (a.terminal, a.pane.strip()) and os.path.abspath(a.log) == os.path.expanduser(LOG):
        why = plan_map(a.map)
        if why:
            print(why, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
