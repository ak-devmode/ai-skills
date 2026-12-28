#!/usr/bin/env python3
"""herdr-ui.py — the one way scripts reach Herdr: the app (`hc`, `herdr-app`) or the terminal version (`herdr`).

Approach: two classes with the same methods, `Tui` and `App`, so a caller starts, names, reads, sends to, waits for,
lists and closes a lane without knowing which program runs it. No other script may name the programs: a script that
needs a command only the terminal version has (panes, tabs, the lanes grid) takes its command line from `Tui.cmd`,
or runs `herdr-ui.py terminal ...`, which becomes `herdr ...` with the same output and exit code.
`test_herdr_ui.py NoDirectCalls` fails when a new direct call appears.

Which program: `pick` reads the environment and refuses when it names neither or both. Scripts older than the app
also run where no variable is set (cron, ssh) and always meant the terminal version there: they use `pick_or_terminal`.
An address says which program it belongs to: `w1:p2` is a pane, `t7` or `machine/t7` a terminal in the app.

App lanes start with --outlive-parent: without it the app ends a lane, unsaved work included, when its driver ends.
A lane on another machine cannot send to its driver (the driver's short address means nothing there), so drivers read.

Usage: herdr-ui.py [--ui app|tui] [--machine HOST] COMMAND
  start NAME [--cwd DIR] [--pane P] [--scope S] [--workspace W] -- CMD...   prints the lane's address. Terminal
                         version: in pane P, else in a claimed slot of the lanes grid (herdr-slot.py)
  name  LANE LABEL       read LANE [--lines N]        list
  send  LANE TEXT        reply LANE TEXT              reply refuses when TEXT's lane tag is another terminal's
  wait  LANE [--output TEXT] [--timeout S]            until the lane stops working, or has TEXT on its screen
  close LANE [--force]   ends what runs in it. Terminal version: the pane goes back to the grid
  terminal [--machine HOST] ARGS...                   the terminal version, as is
  selftest [--machines local,HOST]                    one throwaway lane per machine under a throwaway driver (in the
                         app unless --ui tui); closes only what it started
Exit: 0 ok · 1 refused or failed, or wait timed out · 2 usage · 3 the environment does not say which Herdr
"""

import argparse
import json
import os
import re
import secrets
import shlex
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from snapshot_lib import Stop  # noqa: E402

TERMINAL = re.compile(r"(?:([\w.-]+)/)?(t[0-9a-z]{1,8})")
LANE_TAG = re.compile(r"\s*\[lane ([^/\]\[\n]+)/([^/\]\[\n]+)/([^/\]\[\n]+) [A-Za-z0-9_-]{8,64}\]")


class Unclear(Stop):
    """The environment does not say which Herdr this is."""


# ---------- which program ------------------------------------------------------------------

def marks(env=None):
    env = os.environ if env is None else env
    return (any(env.get(k) for k in ("HERDR_ENV", "HERDR_PANE_ID", "HERDR_WORKSPACE_ID")), bool(env.get("HC_TERMINAL_ID")))


def pick(env=None):
    tui, app = marks(env)
    if tui == app:
        raise Unclear("this session has the marks of both the Herdr app (HC_TERMINAL_ID) and the terminal version (HERDR_*)" if app else
                      "neither HC_TERMINAL_ID (the Herdr app) nor HERDR_PANE_ID (the terminal version) is set")
    return "app" if app else "tui"


def pick_or_terminal(env=None):
    """For scripts older than the app: the terminal version unless the environment clearly says app."""
    return "app" if marks(env) == (False, True) else "tui"


def use(kind, machine=None, run=None):
    return {"app": App, "tui": Tui}[kind](machine, run)


def for_address(address, machine=None, run=None):
    return use("app" if TERMINAL.fullmatch(address) else "tui", machine, run)


def this_machine():
    return socket.gethostname().split(".")[0].lower()


# ---------- running them -------------------------------------------------------------------

def sh(cmd, timeout=60):
    """(exit code, stdout, stderr); 127 when it could not run or did not end in time."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, "", str(exc)
    return p.returncode, p.stdout, p.stderr


def plain(name):
    """A name both programs accept: a-z 0-9 - _, starting with a letter, up to 32 long."""
    n = re.sub(r"[^a-z0-9_]+", "-", name.lower()).strip("-_") or "lane"
    return (n if n[0].isalpha() else "l-" + n)[:32]


def run_json(cmd, timeout=60):
    rc, out, err = sh(cmd, timeout)
    if rc:
        raise Stop(f"{' '.join(cmd[:5])} failed: {(err or out).strip()[:300]}")
    try:
        d = json.loads(out)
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


class Ui:
    """What both programs do the same way."""

    def __init__(self, machine=None, run=None):
        self.m, self.run = machine, run or sh

    def screen(self, pane):
        return self.look(pane)[1].strip()

    def wait(self, lane, output=None, timeout=180, poll=1.0):
        """True once the lane has `output` on its screen or, without it, has stopped working; False when time is up."""
        end = time.time() + timeout
        while True:
            if output:
                if output in self.read(lane):
                    return True
            else:
                st = self.status(lane)
                if st == "unreachable":
                    raise Stop(f"{lane} cannot be read")
                if st not in ("working", "unknown"):
                    return True
            if time.time() >= end:
                return False
            time.sleep(poll)

    def reply(self, lane, text):
        """Deliver an answer to a card, only to the terminal that asked."""
        tag = LANE_TAG.match(text)
        if not tag:
            raise Stop("reply refused: it does not open with a lane tag [lane <machine>/<workspace>/<agent> <packet-id>]")
        host, _, agent = tag.groups()
        there, _, own = lane.rpartition("/")
        there = (there or self.m or this_machine()).split(".")[0].lower()
        if (host.split(".")[0].lower(), agent) != (there, own):
            raise Stop(f"reply refused: the card is from {agent} on {host}, not {own} on {there}")
        self.send(lane, text)


class Tui(Ui):
    kind = "tui"

    def __init__(self, machine=None, run=None):
        super().__init__(machine, run)
        self.h = self.cmd(machine)

    @staticmethod
    def cmd(machine, *args):
        """A command line of the terminal version."""
        return ["herdr"] + (["--machine", machine] if machine else []) + list(args)

    def reachable(self, timeout=60):
        """(whether the program answers for this machine, why)"""
        rc = self.run(self.h + ["workspace", "list"], timeout=timeout)[0]
        return rc == 0, "herdr server answers" if rc == 0 else f"{' '.join(self.h)} failed (rc {rc})"

    def look(self, pane, *lines):
        return self.run(self.h + ["pane", "read", pane, *(lines or ("--source", "visible"))])

    def read(self, lane, lines=200):
        rc, out, err = self.look(lane, "--source", "recent-unwrapped", "--lines", str(lines))
        if rc:
            raise Stop(f"cannot read {lane}: {(err or out).strip()[:200]}")
        return out

    def get(self, lane):
        return run_json(self.h + ["pane", "get", lane])["pane"]

    def status(self, lane):
        """idle, working, blocked, done or unknown; "unreachable" when the program gives no answer."""
        try:
            return json.loads(self.run(self.h + ["pane", "get", lane], timeout=30)[1])["result"]["pane"].get("agent_status") or "unknown"
        except (ValueError, KeyError):
            return "unreachable"

    def exists(self, lane):
        return self.run(self.h + ["pane", "get", lane])[0] == 0

    def type(self, pane, line):
        """Type a shell line into the pane: (exit code, stdout, stderr)."""
        return self.run(self.h + ["pane", "run", pane, line])

    def list(self):
        return [{"lane": p["pane_id"], "name": p.get("label") or "", "status": p.get("agent_status") or "unknown", "cwd": p.get("cwd") or "",
                 "machine": self.m or this_machine()} for p in run_json(self.h + ["pane", "list"])["panes"]]

    def start(self, name, argv, cwd=None, pane=None, scope=None, workspace=None, labels=None):
        cwd = cwd or os.getcwd()
        if not pane:
            cmd = [os.path.join(HERE, "herdr-slot.py"), "claim", "--name", name, "--cwd", cwd]
            for flag, value in (("--scope", scope), ("--workspace", workspace), ("--machine", self.m)):
                cmd += [flag, value] if value else []
            rc, out, err = self.run(cmd, timeout=120)
            if rc or not out.split():
                raise Stop(f"no lane slot: {err.strip()[:300]}")
            pane = out.split()[0]
        else:
            self.name(pane, name)
        go = f"cd {shlex.quote(cwd)}"
        if argv[0] != "claude":
            rc, out, err = self.type(pane, f"{go} && {shlex.join(argv)}")
        else:
            rc, out, err = self.type(pane, go)
            err = err if rc else self.start_in(pane, name, argv[1:])
            rc = rc or bool(err)
        if rc:
            raise Stop(f"{pane} is open but {argv[0]} is not ready: {(err or out).strip()[:200]}")
        return pane

    def send(self, lane, text):
        if self.get(lane).get("agent"):
            return self.tell(lane, text)
        rc, out, err = self.type(lane, text)      # a plain program, not an agent
        if rc:
            raise Stop(f"cannot send to {lane}: {(err or out).strip()[:200]}")

    def close(self, lane, force=False):
        rc, out, err = self.run([os.path.join(HERE, "herdr-slot.py"), "free", lane] + (["--machine", self.m] if self.m else [])
                                + (["--force"] if force else []))
        if rc:
            raise Stop(f"{lane} not closed: {(err or out).strip()[:200]}")

    def find(self, sid, pids=None):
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

    def close_space(self, ws):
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
        cmd = [os.path.join(HERE, "herdr-slot.py"), "claim", "--name", lane["label"] or "lane",
               "--scope", scope, "--workspace", d["ws"], "--cwd", folder] + (["--machine", self.m] if self.m else [])
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if p.returncode:
            raise Stop(f"no lane slot: {p.stderr.strip()[:300]}")
        return p.stdout.split()[0]

    def name(self, pane, label):
        if label:
            run_json(self.h + ["pane", "rename", pane, label])
            run_json(self.h + ["pane", "report-metadata", pane, "--source", "port", "--display-agent", label])

    def start_in(self, pane, label, argv, folder=None):
        """"" once Claude is ready for text in an open terminal, else why not."""
        p = subprocess.run(self.h + ["agent", "start", agent_name(label), "--kind", "claude", "--pane", pane, "--timeout", "90000", "--", *argv],
                           capture_output=True, text=True, timeout=120)
        if p.returncode:
            return (p.stderr or p.stdout).strip()[:200]
        return wait_ready(lambda: self.screen(pane))

    def ask(self, pane, text, seconds):
        p = subprocess.run(self.h + ["agent", "prompt", pane, text, "--wait", "--timeout", str(seconds * 1000)], capture_output=True, text=True)
        return "" if p.returncode == 0 else (p.stderr or p.stdout).strip()[:200]


class App(Ui):
    kind = "app"
    STATES = {"idle": "idle", "working": "working", "blocked": "blocked", "done": "done", "error": "blocked"}  # an error needs someone

    def reachable(self, timeout=60):
        rc, out, _ = self.run(["hc", "machine", "ls", "--json"], timeout=timeout)
        try:
            state = "connected" if rc == 0 and not self.m else next(m["state"] for m in json.loads(out)["machines"] if m["name"] == self.m)
        except (ValueError, KeyError, StopIteration):
            state = "not known to the app"
        return state == "connected", f"Herdr app: {state}"

    def look(self, lane, lines=40):
        return self.run(["hc", "read", self.at(lane), "--lines", str(lines)])

    def read(self, lane, lines=200):
        rc, out, err = self.look(lane, lines)
        if rc:
            raise Stop(f"cannot read {lane}: {(err or out).strip()[:200]}")
        return out

    def get(self, lane):
        return run_json(["hc", "get", "--json", self.at(lane)])

    def status(self, lane):
        """As Tui.status. A lane whose program has ended is done."""
        try:
            g = json.loads(self.run(["hc", "get", "--json", self.at(lane)], timeout=30)[1])
            return "done" if g["state"] != "live" else self.STATES.get((g.get("status") or {}).get("state"), "unknown")
        except (ValueError, KeyError):
            return "unreachable"

    def exists(self, lane):
        return self.status(lane) != "unreachable"

    def list(self):
        rows = run_json(["hc", "ls", "--json"])["terminals"]
        cut = lambda t: (t["address"].rpartition("/")[0] or None)
        return [{"lane": t["address"], "name": t.get("name") or "", "status": self.STATES.get(t.get("status"), "unknown"), "cwd": t.get("cwd") or "",
                 "machine": cut(t) or this_machine()} for t in rows if cut(t) == self.m]

    def start(self, name, argv, cwd=None, pane=None, scope=None, workspace=None, labels=None):
        if pane or workspace:
            raise Stop("--pane and --workspace belong to the terminal version")
        if self.m and not cwd:
            raise Stop("name the folder on the other machine (--cwd)")
        labels = {"port.name": name, **({"scope": scope} if scope else {}), **(labels or {})}
        g = run_json(["hc", "run", "--json", "--bg", "--outlive-parent", "--name", plain(name), "--cwd", cwd or os.getcwd()]
                     + (["--on", self.m] if self.m else []) + [x for k, v in labels.items() for x in ("--label", f"{k}={v}")] + ["--", *argv])
        lane = self.at(g["address"])
        if argv[0] == "claude":
            err = self.ready(lane)
            if err:
                raise Stop(f"{lane} is open but claude is not ready: {err}")
        return lane

    def name(self, lane, label):
        """Rename it in the app window, when there is one here and it shows the lane, and in this tool's own label."""
        run_json(["hc", "label", "--json", self.at(lane), f"port.name={label}"])
        try:
            spaces = json.loads(self.run(["herdr-app", "ls"])[1])["spaces"]
        except (ValueError, KeyError):
            return
        for pane in [x["pane"] for s in spaces for t in s["tabs"] for x in t["terminals"] if x["terminal"] == self.at(lane)]:
            run_json(["herdr-app", "do", "pane.rename", "--pane", pane, "--name", label])

    def send(self, lane, text):
        self.tell(self.at(lane), text)

    def close(self, lane, force=False):
        lane = self.at(lane)
        if lane == os.environ.get("HC_TERMINAL_ID"):
            raise Stop("that is this session's own terminal")
        if not force and self.status(lane) in ("working", "blocked"):
            raise Stop(f"{lane} is {self.status(lane)}; --force to end it")
        if self.get(lane)["state"] == "live":
            run_json(["hc", "kill", "--json", lane])
        run_json(["hc", "rm", "--json", lane])

    @staticmethod
    def label(g):
        """The app shows a pane's name but never reports it, so this tool keeps its own; else the title."""
        title = g.get("title") or ""
        return (g.get("labels") or {}).get("port.name") or g.get("name") or ("" if title == "Claude Code" else title)

    def at(self, t):
        return f"{self.m}/{t}" if self.m and "/" not in t else t

    def find(self, sid, pids):
        """As Tui.find. The app does not know conversations: `pids` is {process id: conversation}."""
        spaces = run_json(["herdr-app", "ls"])["spaces"]
        me, others = None, []
        for s in spaces:
            if (s.get("machine") or None) != self.m:
                continue
            rows = []
            for t in s["tabs"]:
                for i, x in enumerate(t["terminals"]):
                    if not x.get("app"):
                        continue
                    g = run_json(["hc", "get", x["terminal"]])
                    rows.append({"pane": x["terminal"], "agent": "claude" if x["app"] == "claude-code" else x["app"], "status": x["status"],
                                 "sid": pids.get((g.get("foreground") or {}).get("pid")), "label": self.label(g), "tab": t["name"] or "",
                                 "space": s["name"] or os.path.basename(s["folder"]), "ws": s["id"]})
            hit = next((r for r in rows if r["sid"] == sid), None)
            if hit:
                me, others = hit, [r for r in rows if r is not hit]
        if not me:
            raise Stop(f"no terminal in the Herdr app runs conversation {sid}")
        return me, others

    def close_space(self, ws):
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
        self.call_it(term, pane, d["label"])
        return self.at(term)

    def call_it(self, term, pane, label):
        if label:
            run_json(["herdr-app", "do", "pane.rename", "--pane", pane, "--name", label])
            run_json(["hc", "label", "--json", self.at(term), f"port.name={label}"])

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
        self.call_it(term, pane, lane["label"] or "lane")
        return self.at(term)

    def start_in(self, pane, label, argv, folder=None):
        p = subprocess.run(["hc", "send", "--json", pane, (f"cd {shlex.quote(folder)} && " if folder else "") + shlex.join(["claude", *argv])],
                           capture_output=True, text=True, timeout=60)
        if p.returncode:
            return (p.stderr or p.stdout).strip()[:200]
        return self.ready(pane)

    def ready(self, pane):
        for _ in range(180):
            st = (run_json(["hc", "get", pane]).get("status") or {})
            if st.get("app") == "claude-code" and st.get("state") in ("idle", "blocked"):
                return wait_ready(lambda: self.screen(pane))
            time.sleep(0.5)
        return "did not become ready in 90 s"

    def ask(self, pane, text, seconds):
        p = subprocess.run(["hc", "send", "--json", "--wait", "--timeout", str(seconds), pane, text], capture_output=True, text=True)
        return "" if p.returncode == 0 else (p.stderr or p.stdout).strip()[:200]


# ---------- selftest -----------------------------------------------------------------------

# The quotes keep the typed command itself, which the terminal version shows, from looking like the lane's answer.
LANE = ["sh", "-c", 'echo LANE-""READY; read x; echo "LANE-REPORT $x"; exec cat']


def try_lane(ui, nonce, start):
    """Start a lane, send it a word and wait for it to report that word back. Closes it whatever happens."""
    lane = None
    try:
        lane = start()
        if ui.kind == "app":
            g, me = ui.get(lane), os.environ["HC_TERMINAL_ID"]
            if g.get("parent") != me or g.get("die_with_parent") is not False:
                raise Stop(f"{lane}: parent {g.get('parent')} (want {me}), die_with_parent {g.get('die_with_parent')}")
        if not ui.wait(lane, output="LANE-READY", timeout=15, poll=0.5):
            raise Stop(f"{lane} did not start in 15 s")
        ui.send(lane, nonce)
        if not ui.wait(lane, output=f"LANE-REPORT {nonce}", timeout=15, poll=0.5):
            raise Stop(f"{lane} did not report in 15 s")
        return lane
    finally:
        if lane and ui.kind == "app":
            ui.close(lane, force=True)


def selftest_app(machines, nonce):
    """The driver's half, run inside a terminal of the app."""
    bad = 0
    for m in machines:
        ui = use(pick(), m)
        try:
            lane = try_lane(ui, nonce, lambda: ui.start(f"selftest-{nonce}", LANE, cwd="/tmp", labels={"selftest": nonce}))
            print(f"SELFTEST ok {m or 'local'}: {lane} started under {os.environ['HC_TERMINAL_ID']}, reported, closed", flush=True)
        except (Stop, KeyError) as exc:
            bad += 1
            print(f"SELFTEST FAILED {m or 'local'}: {exc}", flush=True)
    print(f"SELFTEST-END {bad}", flush=True)
    return min(bad, 1)


def selftest(machines, kind):
    nonce = secrets.token_hex(4)
    if kind == "tui":
        bad = 0
        for m in machines:
            ui, ws = Tui(m), None
            try:
                r = run_json(ui.h + ["workspace", "create", "--cwd", "/tmp", "--label", f"selftest-{nonce}", "--no-focus"])
                ws = r["workspace"]["workspace_id"]
                lane = try_lane(ui, nonce, lambda: ui.start(f"selftest-{nonce}", LANE, cwd="/tmp", pane=r["root_pane"]["pane_id"]))
                print(f"ok {m or 'local'}: {lane} reported")
            except (Stop, KeyError) as exc:
                bad += 1
                print(f"FAILED {m or 'local'}: {exc}")
            finally:
                if ws:
                    ui.close_space(ws)
        return min(bad, 1)
    ui, driver, out = App(), None, ""
    try:
        driver = run_json(["hc", "run", "--json", "--bg", "--no-parent", "--name", f"selftest-driver-{nonce}", "--label", f"selftest={nonce}",
                           "--cwd", HERE, "--", "sh", "-c", shlex.join([sys.executable, os.path.abspath(__file__), "_selftest", nonce,
                                                                        ",".join(m or "local" for m in machines)]) + "; exec cat"])["address"]
        ui.wait(driver, output="SELFTEST-END", timeout=40 * len(machines) + 10)
        out = ui.read(driver)
    finally:
        # Found by this run's own label, so a driver that died half-way leaves nothing behind.
        rows = run_json(["hc", "ls", "--all", "--json", "--label", f"selftest={nonce}"])["terminals"]
        for t in sorted(rows, key=lambda t: t["address"] == driver):
            ui.close(t["address"], force=True)
    print("\n".join(x for x in out.splitlines() if x.startswith("SELFTEST ")) or "FAILED: the driver printed nothing")
    left = [t["address"] for t in rows if t["address"] != driver]
    if left:
        print(f"FAILED: closed for the driver, which had left them open: {' '.join(left)}")
    return 0 if "SELFTEST-END 0" in out and not left else 1


# ---------- command line -------------------------------------------------------------------

def main(argv):
    if argv[:1] == ["terminal"]:
        rest = argv[1:]
        machine = rest[1] if rest[:1] == ["--machine"] and len(rest) > 1 else None
        cmd = Tui.cmd(machine, *(rest[2:] if machine else rest))
        try:
            os.execvp(cmd[0], cmd)
        except OSError as exc:
            print(f"herdr-ui: {cmd[0]}: {exc}", file=sys.stderr)
            return 127
    if argv[:1] == ["_selftest"]:
        return selftest_app([None if m == "local" else m for m in argv[2].split(",")], argv[1])
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--ui", choices=("app", "tui"))
    ap.add_argument("--machine")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start")
    s.add_argument("name")
    for flag in ("--cwd", "--pane", "--scope", "--workspace"):
        s.add_argument(flag)
    sub.add_parser("list")
    for name, extra in (("name", "label"), ("read", None), ("send", "text"), ("reply", "text"), ("wait", None), ("close", None)):
        s = sub.add_parser(name)
        s.add_argument("lane")
        if extra:
            s.add_argument(extra)
        if name == "read":
            s.add_argument("--lines", type=int, default=200)
        if name == "wait":
            s.add_argument("--output")
            s.add_argument("--timeout", type=float, default=180)
        if name == "close":
            s.add_argument("--force", action="store_true")
    sub.add_parser("selftest").add_argument("--machines", default="local")
    cut = argv.index("--") if "start" in argv and "--" in argv else len(argv)    # the rest is the lane's own command
    a = ap.parse_args(argv[:cut])
    try:
        if a.cmd == "selftest":
            return selftest([None if m == "local" else m for m in a.machines.split(",") if m], a.ui or "app")
        ui = use(a.ui or pick(), a.machine)
        if a.cmd == "start":
            cmd = argv[cut + 1:]
            if not cmd:
                ap.error("start needs a command after --")
            print(ui.start(a.name, cmd, a.cwd, a.pane, a.scope, a.workspace))
            return 0
        if a.cmd == "list":
            for r in ui.list():
                print("\t".join((r["lane"], r["status"], r["name"], r["cwd"])))
            return 0
        if bool(TERMINAL.fullmatch(a.lane)) != (ui.kind == "app"):
            raise Stop(f"{a.lane} is not an address of {'the Herdr app' if ui.kind == 'app' else 'the terminal version'}")
        if a.cmd == "read":
            print(ui.read(a.lane, a.lines), end="")
        elif a.cmd == "wait":
            return 0 if ui.wait(a.lane, a.output, a.timeout) else 1
        elif a.cmd == "close":
            ui.close(a.lane, a.force)
        elif a.cmd == "name":
            ui.name(a.lane, a.label)
        else:
            {"send": ui.send, "reply": ui.reply}[a.cmd](a.lane, a.text)
        return 0
    except Unclear as exc:
        print(f"herdr-ui: {exc}. Pass --ui app or --ui tui", file=sys.stderr)
        return 3
    except Stop as exc:
        print(f"herdr-ui: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
