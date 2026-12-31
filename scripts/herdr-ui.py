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
No lane without its record: whatever is started here is claimed as a lane in the dispatch log of the machine it runs on before
its command starts, so it can never register as a driver, and stays one until it is closed. A lane on another machine is refused
while that machine's ai-skills clone is behind (placement.clone_refusal).
A lane on another machine cannot send to its driver (the driver's short address means nothing there), so drivers read.

Where a lane opens. Terminal version: a slot of the lanes grid (herdr-slot.py). App: the same grid, in tabs `<scope> lanes`,
`<scope> lanes 2` of the driver's space, never in the driver's own tab. An empty place of it is a notice, not a shell: nothing
can be typed into it or started in it. It carries a mark with its driver and scope, and that mark, not the tab's name, makes a
tab a driver's grid; a tab with anything else in it is left alone. A lane is a fresh terminal that waits at a gate until it is
labelled, claimed and in the place of a notice, and that says itself, in the label `started`, whether it could start the
command. Once let go, a lane is never ended here for how its start looked. Closing one puts a notice back; `close-tabs` alone closes the tabs with no lane
left. A grid with a hole (a lane that ended by itself takes its pane along) is put right by the next start.
The app shows no other machine's terminal in a tab of this one, so a lane there has no pane: its driver label nests it under
its driver in the sidebar, which opens it. The same goes for a caller that no space shows.

Usage: herdr-ui.py [--ui app|tui] [--machine HOST] COMMAND
  start NAME [--cwd DIR] [--scope S] [--workspace W] [--over] -- CMD...   prints the lane's address. A shell gets CMD: put
                         variables behind `env`. --workspace: default the caller's; the app calls it a space
  name  LANE LABEL       read LANE [--lines N]        list
  send  LANE TEXT        reply LANE TEXT              reply refuses when TEXT's lane tag is another terminal's
  wait  LANE [--output TEXT | --regex PATTERN] [--timeout S]     until the lane stops working, or has that on its screen
  finished LANE [--handback FILE] [--force]           whether it may be closed now, by this driver: exit 1 with every reason
                         why not. Finished: nothing uncommitted in its folders, no open card or packet, no answer still to be
                         delivered, its hand-back written (default ~/.cache/lane-briefs/SCOPE/handback-NAME.md on its machine)
                         and `lane-signal.py done` run. What cannot be read counts as a reason
  close LANE [--handback FILE] [--force]              the same check, then ends what runs in it and gives its place back to
                         the grid. --force, for a helper or an abandoned lane, does without the hand-back and the done signal
                         and ends a program that still runs; nothing makes it pass over uncommitted work, a card or an answer
  close-self --scope S --report FILE                  a driver ends its own terminal, once this turn is over: the report is
                         saved, nothing is uncommitted, no lane of the scope is open, no card waits. Refused to a lane
  close-tabs [--scope S] [--workspace W]              app: closes this driver's lanes tabs that have no lane in them
  terminal [--machine HOST] ARGS...                   the terminal version, as is
  selftest [--machines local,HOST]                    one throwaway lane per machine under a throwaway driver (in the
                         app unless --ui tui); closes only what it started
Exit: 0 ok · 1 refused or failed, or wait timed out · 2 usage · 3 the environment does not say which Herdr ·
      4 start: too many agents work there (herdr-slot.py LIMITS); place it elsewhere or queue it
"""

import argparse
import contextlib
import importlib.util
import json
import os
import re
import secrets
import shlex
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from snapshot_lib import Host, Stop  # noqa: E402

TERMINAL = re.compile(r"(?:([\w.-]+)/)?(t[0-9a-z]{1,8})")
MAP = "planmap"          # the app's mod that shows a plan as a map, and the label by which its switch finds the scope's folder
LANE_LABEL = "lane"      # on every terminal of the app made for a lane; packet.lane_refusal looks for it
PLACES = 6               # a lanes tab is three columns of two
SHOW_WAIT = 10           # seconds the app gets to show in its layout what was done; it answers a command before that
LAUNCH_WAIT = 10         # seconds a gate gets to say whether it started its command
LANE_TAG = re.compile(r"\s*\[lane ([^/\]\[\n]+)/([^/\]\[\n]+)/([^/\]\[\n]+) [A-Za-z0-9_-]{8,64}\]")


class Unclear(Stop):
    """The environment does not say which Herdr this is."""


class NotStarted(Stop):
    """No lane was started: its command was never let go, or its gate could not start it."""


class Full(NotStarted):
    """Past the number of agents that may work on this machine without a yes."""


# ---------- which program ------------------------------------------------------------------

def marks(env=None):
    env = os.environ if env is None else env
    has = lambda *keys: any((env.get(k) or "").strip() for k in keys)
    return has("HERDR_ENV", "HERDR_PANE_ID", "HERDR_WORKSPACE_ID"), has("HC_TERMINAL_ID")


def clash(env=None):
    """Why this session cannot say which Herdr it is in, "" when it can. One rule for every script: with the marks of
    both programs nothing is chosen, because either could be left over from the terminal this one was started in."""
    return "this session has the marks of both the Herdr app (HC_TERMINAL_ID) and the terminal version (HERDR_*)" if marks(env) == (True, True) else ""


def pick(env=None):
    tui, app = marks(env)
    if tui == app:
        raise Unclear(clash(env) or "neither HC_TERMINAL_ID (the Herdr app) nor HERDR_PANE_ID (the terminal version) is set")
    return "app" if app else "tui"


def pick_or_terminal(env=None):
    """For scripts older than the app: the terminal version when neither program is named. Both is still Unclear."""
    return "tui" if marks(env) == (False, False) else pick(env)


def use(kind, machine=None, run=None):
    return {"app": App, "tui": Tui}[kind](machine, run)


def for_address(address, machine=None, run=None):
    return use("app" if TERMINAL.fullmatch(address) else "tui", machine, run)


def this_machine():
    return socket.gethostname().split(".")[0].lower()


# ---------- running them -------------------------------------------------------------------

def sh(cmd, timeout=60, text=None):
    """(exit code, stdout, stderr); 127 when it could not run or did not end in time. `text` goes to its stdin."""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=text)
    except (OSError, subprocess.SubprocessError) as exc:
        return 127, "", str(exc)
    return p.returncode, p.stdout, p.stderr


def missing(program, said):
    """Whether a call failed because the program is not on this machine at all: sh()'s own words, and no other failure's."""
    return f"No such file or directory: '{program}'" in said


def listed(answer, key):
    """The list under `key`. An empty dict or text there would pass for "none"."""
    if not isinstance(answer[key], list):
        raise TypeError(f"{key} is no list")
    return answer[key]


def plain(name):
    """A name both programs accept: a-z 0-9 - _, starting with a letter, up to 32 long."""
    n = re.sub(r"[^a-z0-9_]+", "-", name.lower()).strip("-_") or "lane"
    return (n if n[0].isalpha() else "l-" + n)[:32]


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), os.path.join(HERE, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def on_log(ssh, fn, **kw):
    """A function of dispatch-log.py, run on another machine (its ssh name) or here (None) with this copy of it: the clone there
    may be older."""
    host = Host(ssh)
    host.main = os.path.join(HERE, "dispatch-log.py")
    try:
        return host.op(fn, **kw)
    except (OSError, subprocess.SubprocessError) as exc:
        raise Stop(f"{ssh or 'this machine'}: the dispatch log was not reached: {exc}")


def on_check(ssh, fn, **kw):
    """As on_log, for close_check.py."""
    host = Host(ssh)
    host.main = os.path.join(HERE, "close_check.py")
    try:
        return host.op(fn, **kw)
    except (OSError, subprocess.SubprocessError) as exc:
        raise Stop(f"{ssh or 'this machine'}: what would be lost was not found out: {exc}")


def run_json(cmd, timeout=60, run=None):
    rc, out, err = (run or sh)(cmd, timeout=timeout)
    if rc:
        raise Stop(f"{' '.join(cmd[:5])} failed: {(err or out).strip()[:300]}")
    try:
        d = json.loads(out)
    except ValueError:
        return {}
    return d.get("result", d) if isinstance(d, dict) else d


FOLDER_WAIT = 15        # seconds a shell gets to report that it is in its folder
SHELL_WAIT = 15         # and to come back to its prompt: one that has just opened runs its startup programs first
APP_LAG = 1             # the app shows what is in front, and that an agent has ended, up to 0.6 s late
HELD_AFTER = 7          # seconds after which a send still running is held by a draft: one that has typed watches 5 s for a turn
SEND_WAIT = 60          # seconds a person's draft may hold back a text in the app
QUESTION = re.compile(r"enter to confirm|esc to (exit|cancel)|then enter", re.I)
READY = re.compile(r"^\s*(?:│\s*)?❯(?!\s*(?:(?:No|Yes|Exit)\b|\d+\.))", re.M)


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


def slots():
    """herdr-slot.py: what counts as a shell, and which process is in front of a pane."""
    return load("herdr-slot")


def agent_name(label):
    n = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:24] or "driver"
    return (n if n[0].isalpha() else "d-" + n) + "-" + secrets.token_hex(2)


def folder_word(folder):
    """The folder as a shell word; a leading ~ stays the other machine's home."""
    head, _, rest = folder.partition("/")
    return "~" + ("/" + shlex.quote(rest) if rest else "") if head == "~" else shlex.quote(folder)


class Ui:
    """What both programs do the same way.

    Whatever types into, renames or closes a terminal first asks the program for it with get(), which refuses unless the
    answer is the very terminal named: both programs also accept other words (a name, an old id) and act on whatever has them.
    """

    trial = None        # selftest only: the log its throwaway lanes are recorded in. They run no agent, so no clone is checked

    def __init__(self, machine=None, run=None):
        self.m, self.run, self.said = machine, run or sh, set()

    def say(self, line):
        """Once per command: close() asks everything twice."""
        if line not in self.said:
            self.said.add(line)
            print(line, file=sys.stderr)

    def ssh(self, machine):
        """What ssh calls a machine the program knows by `machine`: its own name for one need not be that. None: this one, which is
        meant only by no name, or by its very own where the program gives that to no other: `<this one>.example.net` is another."""
        if not machine:
            return None
        hits = {m.get("target") for m in self.machines() if machine.lower() in [str(m.get(k) or "").lower() for k in ("id", "label", "name")]}
        if not hits and machine.lower() == this_machine():
            return None
        if len(hits) != 1 or not all(hits):
            raise Stop(f"{machine} is not one machine this Herdr has an ssh name for")
        return hits.pop()

    def may_place(self):
        """Raise unless a lane may be put on this machine. Asked before anything is made there."""
        there = self.ssh(self.m)
        why = "" if self.trial else load("placement").clone_refusal(there)
        if why:
            raise Stop(why)

    def record(self, lane, task, scope, cwd):
        """Claim a terminal for a lane in the dispatch log of the machine it is on, or raise: unclaimed, what runs there could
        register as a driver."""
        host, _, own = lane.rpartition("/")
        on_log(self.ssh(host or self.m), "op_lane", address=own, task=task, scope=scope or "", status="dispatched", cwd=cwd, log=self.trial)

    def open_lanes(self):
        """Every terminal of this machine that a lane has, or raise when the log cannot say."""
        got = on_log(self.ssh(self.m), "op_open_lanes", log=self.trial)
        if not isinstance(got, list) or not all(isinstance(x, str) and x for x in got):
            raise Stop(f"the dispatch log's machine did not list its lanes: {str(got)[:80]}")
        return set(got)

    def release(self, lanes):
        """The other end of record(): for terminals in which nothing of the lane runs any more."""
        there = {}
        for host, _, own in (x.rpartition("/") for x in lanes):
            there.setdefault(host or self.m, []).append(own)
        for host, own in there.items():
            on_log(self.ssh(host), "op_release", addresses=own, log=self.trial)

    def close_space(self, ws, before=()):
        """Close a workspace and release its lanes, or raise. One that is already gone is closed, and `before`, what lanes_in() gave
        when it was still there, is released: an earlier try may have closed it and then not reached the log."""
        lanes = self.lanes_in(ws)
        if lanes is not None:
            self.shut(ws)
        self.release(before if lanes is None else lanes)

    def unfinished(self, lane, handback=None, force=False):
        """Every reason against closing this lane now, [] when it may be closed. Whatever does not answer is a reason. `force` does
        without the hand-back, the done signal and the end of its background work."""
        if self.trial:          # a selftest's own throwaway lanes, in this process only: no command line sets it
            return []
        why = []

        def ask(what):
            try:
                return what()
            except (Stop, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                why.append(str(exc) if isinstance(exc, Stop) else f"{type(exc).__name__}: {exc}")
        g = ask(lambda: self.get(lane))
        if g is None:
            return why
        host, _, own = lane.rpartition("/")
        there = []
        ask(lambda: there.append(self.ssh(host or self.m)))
        if not there:
            return why
        busy, here = ask(lambda: "" if force else self.runs(g)), ask(lambda: self.folders(g)) or []
        why += [f"it still runs {busy}"] if busy else []
        said = len(why)
        rec = ask(lambda: on_log(there[0], "op_lane_open", address=own))
        if len(why) > said:
            return why
        if not rec and not self.let_go_before(g):
            return [f"{lane} is no lane in the dispatch log of its machine, so whose it is and what it was for is not known"]
        why += ask(lambda: self.not_mine(g, rec)) or []
        if not force:
            if ask(lambda: load("lane-signal").waiting_on_shells(self.read(lane, 40))):
                why.append("its agent waits for work it left running")
        # Its own files before the queue: what is sent in between is then in the queue's list.
        why += ask(lambda: on_check(there[0], "op_left", address=own, folders=[(rec or {}).get("worktree"), *here],
                                    rec=rec, handback=handback, finished=not force and bool(rec))) or []
        why += ask(lambda: load("close_check").open_cards(load("card"), [f"{self.host_of(there[0], host or self.m)}/{own}"],
                                                             far=on_check(there[0], "op_queue") if there[0] else None,
                                                             used=on_check(there[0], "op_used", address=own), say=self.say)) or []
        return why

    def host_of(self, ssh, machine):
        """What a machine calls itself, as the cards of its terminals do."""
        return on_check(ssh, "op_name") if ssh else this_machine()

    def let_go_before(self, g):
        """Whether an earlier close() released this lane and then could not remove what is left of it."""
        return False

    def not_mine(self, g, rec):
        """[] when the lane belongs to the driver that asks: made by it, or of the scope it drives."""
        me = (os.environ.get("HERDR_PANE_ID") or os.environ.get("HC_TERMINAL_ID") or "").strip()
        if not me:
            return ["this session is in no terminal of Herdr, so whether the lane is its own is not known"]
        is_driver, detail = load("packet").driver_identity(argparse.Namespace(driver=True))
        if not is_driver:
            return [f"only its driver closes a lane: {detail}"]
        scope, check, other = (rec or {}).get("scope"), load("close_check"), self.other_driver(g)
        if self.made_by(g, me):
            turns = [still for s, still in self.takeovers(earlier=True).items() if check.one_scope(scope, s)]
            return [f"it is a lane of scope {scope}, which another driver took over"] if turns and not any(turns) else []
        # While the driver that made it is there, only the queue can have given the scope to this conversation, and a number alone is
        # not enough: `13` may be another repo's. A registration is this terminal's own word and takes nothing from another.
        if scope in self.taken() if other else any(check.one_scope(scope, s) for s in self.scopes(me)):
            return []
        if other:
            return [f"it is a lane of the driver in {other}, which does not drive this terminal's scope but its own"]
        return [f"it is a lane of scope {scope or '(none named)'}, which this terminal does not drive"]

    def made_by(self, g, me):
        return False

    def other_driver(self, g):
        """The driver that made this lane, while its terminal is still there; "" when that is not recorded or it is gone."""
        return ""

    @staticmethod
    def folders(g):
        """Where a terminal was started and where what is in front of it works now. The two programs name the second differently."""
        now = g.get("foreground_cwd") or (g.get("foreground") or {}).get("cwd")
        if not now and g.get("state") != "finished":
            raise Stop("which folder it works in now is not known")
        return [g.get("cwd"), now]

    @staticmethod
    def takeovers(earlier=False):
        """{scope: whether it is still so} of the scopes this conversation took over, or also an `earlier` one in this terminal. The file says it once was: only the queue knows
        whether somebody else has the scope by now."""
        card, out = load("card"), {}
        for h in card.held():
            if h["turn"] and h["session"] and (earlier or h["session"] == card.session()):
                now = card.get(f"/api/scopes/{h['scope']}")
                if now is None:
                    raise Stop(f"the queue does not say who drives {h['scope']} now")
                out[h["scope"]] = now["turn"] == h["turn"] and str(now.get("owner")).lower() == card.address().lower()
        return out

    def taken(self):
        return [s for s, still in self.takeovers().items() if still]

    def scopes(self, me):
        """The scopes this conversation drives: those it took over, and the one it registered for unless somebody took that over since."""
        packet, one_scope, took = load("packet"), load("close_check").one_scope, self.takeovers()
        rec, _ = packet.driver_registration(me)
        mine = rec and rec.get("scope") and rec.get("session") and rec["session"] == packet.session_id()
        lost = mine and any(one_scope(rec["scope"], s) for s, still in took.items() if not still)
        return [s for s, still in took.items() if still] + ([rec["scope"]] if mine and not lost else [])

    def may_close(self, lane, handback=None, force=False):
        why = self.unfinished(lane, handback, force)
        if why:
            raise Stop(f"{lane} stays open: " + "; ".join(why))

    # ---------- a driver's own terminal ----------

    def self_unfinished(self, me, scope, report):
        """As unfinished(), for the driver in this terminal."""
        why = []

        def ask(what):
            try:
                why.extend(what() or [])
            except (Stop, OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                why.append(str(exc) if isinstance(exc, Stop) else f"{type(exc).__name__}: {exc}")
        check, packet = load("close_check"), load("packet")
        is_driver, detail = packet.driver_identity(argparse.Namespace(driver=True))
        if not is_driver:
            return [f"only a driver closes itself: {detail}"]
        rec, _ = packet.driver_registration(me)
        ask(lambda: [] if check.number(scope) else [f"{scope!r} names no scope"])

        def driven():
            drives = self.scopes(me)
            took = any(check.one_scope(scope, s) for s in self.takeovers())
            return [] if any(check.one_scope(scope, s) for s in drives) or not drives and not took and self.kind == "app" else [f"this terminal does not drive scope {scope}"]
        ask(driven)
        ask(lambda: check.op_saved(report, scope, check.when((rec or {}).get("ts"))))
        g = self.get(me)
        ask(lambda: check.op_left(me, [*self.folders(g), os.getcwd()], finished=False))
        ask(lambda: self.lanes_left(scope, me))
        ask(lambda: check.open_cards(load("card"), [f"{this_machine()}/{me}"], scope, used=check.op_used(me), say=self.say))
        return why

    def lanes_left(self, scope, me):
        """[reasons]: lanes of the scope that are open on any machine this Herdr knows. One whose terminal is gone runs nothing any
        more, so only what its folder still holds counts."""
        check, why, at, logged, seen = load("close_check"), [], {None: None}, {}, set()
        for m in self.machines():
            if not m.get("target"):
                raise Stop("a machine this Herdr knows has no ssh name, so whether a lane is open there is not known")
            at.setdefault(m["target"], m.get("name") or m.get("label") or m.get("id"))
        for ssh, machine in at.items():
            for own, rec in on_log(ssh, "op_lanes").items():
                address = f"{machine or this_machine()}/{own}".lower()
                logged[address] = rec.get("scope")
                if not check.may_be_of(rec.get("scope"), scope):
                    continue
                seen.add(address)
                lane = f"lane {rec.get('task') or own} ({ssh or this_machine()}, {own})"
                if not for_address(own, machine, self.run).gone(own):
                    why.append(f"{lane} is still open")
                    continue
                left = on_check(ssh, "op_left", address=own, folders=[rec.get("worktree")], finished=False)
                why += [f"{lane} is gone and left something: {x}" for x in left]
        for x, own in self.shown_lanes(scope, me):
            if x.lower() not in logged:
                why.append(f"lane {x} is still open, and no dispatch log has it")
            elif own and x.lower() not in seen:             # its own lane goes with it, whatever scope that is of
                why.append(f"lane {x} of this driver, of scope {logged[x.lower()]}, is still open")
        return why

    def shown_lanes(self, scope, me):
        """[(address with machine, whether this driver made it)]: its open lanes and the scope's, as the program itself shows them. The terminal version marks none; there a
        missing log leaves no driver registration either, so this machine's is not taken for an empty one."""
        return []

    def gone(self, lane):
        """True only when the program itself says it has no such terminal; no answer, or no such machine, is not that."""
        rc, *said = self.run(self.asks(lane), timeout=60)
        for text in said if rc else []:
            with contextlib.suppress(ValueError, KeyError, TypeError, AttributeError):
                error = json.loads(text)["error"]
                if (error.get("code") or error.get("kind")) == self.GONE:
                    return True
        return False

    def close_self(self, scope, report, quiet=20, limit=900, poll=2):
        """Runs beside the driver, in a process of its own: ends its terminal once its turn is over and it has been still for `quiet`
        seconds. If it begins anything else, or anything cannot be read, it stays open."""
        me = self.get(self.mine())
        me = me.get("pane_id") or me["address"].rpartition("/")[2]
        first, end, still, turn = self.pids(me), time.time() + limit, None, None
        began = self.turn(me)
        while still is None or time.time() - still < quiet:
            turn = self.turn(me) if still is None else turn         # before the look: a turn that begins in between counts as new
            st = self.status(me)
            if st not in ("idle", "done"):
                if still is not None or st != "working":
                    raise Stop(f"{me} stays open: its agent is {st}")
                if time.time() >= end:
                    raise Stop(f"{me} stays open: its turn did not end")
            elif still is None and self.turn(me) == turn:           # else the turn ended just now: look once more
                still = time.time()
            time.sleep(poll)
        # The app counts turns: this one's end, and a whole other between two looks. The terminal version names only the conversation.
        if turn > began + 1 if isinstance(turn, int) else turn[0] != began[0]:
            raise Stop(f"{me} stays open: it had another turn")
        why = self.self_unfinished(me, scope, report)
        if load("lane-signal").waiting_on_shells(self.read(me, 40)):
            why.append("its agent waits for work it left running")
        if why:
            raise Stop(f"{me} stays open: " + "; ".join(why))
        if not first or self.pids(me) != first or self.status(me) not in ("idle", "done") or self.turn(me) != turn:
            raise Stop(f"{me} stays open: something else began in it")
        self.end_self(me, scope, first)

    def mine(self):
        """The driver's own terminal, for closing it: process numbers and its registration mean nothing on another machine."""
        if self.m:
            raise Stop("a driver closes itself on its own machine: no --machine")
        me = (os.environ.get("HERDR_PANE_ID") or os.environ.get("HC_TERMINAL_ID") or "").strip()
        if not me:
            raise Stop("this session is in no terminal of Herdr")
        return me

    def screen(self, pane):
        return self.look(pane)[1].strip()

    def wait(self, lane, output=None, timeout=180, poll=1.0, regex=None):
        """True once the lane has the text `output`, or a match of `regex`, on its screen or, without either, has stopped working; False
        when time is up."""
        regex = re.escape(output) if output else regex
        end = time.time() + timeout
        while True:
            if regex:
                if re.search(regex, self.read(lane), re.M):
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

    def empty(self, lane):
        """Raise unless an idle shell is in front. Any other program would read what is typed for the shell as its own input."""
        end = time.time() + SHELL_WAIT
        while True:
            agent, shell = self.front(lane)
            if agent:
                raise Stop(f"an agent already runs in {lane}")
            if shell:
                return
            if time.time() >= end:
                raise Stop(f"{lane} is not at an idle shell; nothing was typed")
            time.sleep(0.3)

    def reply(self, lane, text):
        """Deliver an answer to a card: only to the terminal that asked, and only to an agent at its input line.
        Anywhere else the text would be run by a shell or answer some other question."""
        tag = LANE_TAG.match(text)
        if not tag:
            raise Stop("reply refused: it does not open with a lane tag [lane <machine>/<workspace>/<agent> <packet-id>]")
        host, space, agent = tag.groups()
        w = self.who(lane)
        if host.lower() != w["host"] or agent not in w["names"] or w["space"] not in (None, space):
            raise Stop(f"reply refused: the card is from {agent} in {space} on {host}, not {' or '.join(w['names'])}"
                       + (f" in {w['space']}" if w["space"] else "") + f" on {w['host']}")
        why = self.away(lane, w)
        if why:
            raise Stop(f"reply refused: {lane} is not at its input line ({why}); the answer was not sent")
        self.tell(lane, text)

    def nudge(self, lane, text, stale):
        """One line for the agent that runs there, only at its input line, also after waiting for a person's draft. Only Claude's is
        known by its screen: any other agent must have ended its turn. `stale` is answer-collector.py's own question, whose terminal
        it is: why the line is no longer for it, or ''. Asked at the same moments."""
        def away():
            why = stale()
            if why:
                return why
            w = self.who(lane)
            return self.away(lane, w) or ("its agent is working" if w["agent"] != "claude" and w["state"] == "working" else "")
        why = away()
        if why:
            raise Stop(f"not told: {lane} is not at its input line ({why}); it was not sent")
        self.tell(lane, text, away)

    def away(self, lane, w):
        """Why the agent there is not at its input line, or ''."""
        if not w["agent"]:
            return "no agent runs there"
        if w["state"] not in ("idle", "done", "working"):
            return f"its agent is {w['state']}"
        if w["agent"] == "claude":
            seen = self.screen(lane)
            return "Claude is asking something" if QUESTION.search(seen) else "" if READY.search(seen) else "Claude's input line is not on its screen"
        return ""


class Tui(Ui):
    kind, PROGRAM, GONE = "tui", "herdr", "pane_not_found"

    def __init__(self, machine=None, run=None):
        super().__init__(machine, run)
        self.h = self.cmd(machine)

    @staticmethod
    def cmd(machine, *args):
        """A command line of the terminal version."""
        return ["herdr"] + (["--machine", machine] if machine else []) + list(args)

    def machines(self):
        rows = run_json(self.cmd(None, "machine", "list", "--json"), run=self.run)
        if not isinstance(rows, list):
            raise Stop("the terminal version did not say which machines it knows")
        return rows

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

    def asks(self, lane):
        return self.h + ["pane", "get", lane]

    def get(self, lane):
        d = run_json(self.asks(lane), run=self.run)
        p = d.get("pane") if isinstance(d, dict) else None
        p = p if isinstance(p, dict) else {}
        if p.get("pane_id") != lane:
            raise Stop(f"{lane} is not that pane's own id: the terminal version answers with {p.get('pane_id') or 'nothing'}")
        return p

    def who(self, lane):
        """Whose cards this pane answers, and what runs in it. A card names its agent by pane id, or by the agent's own name."""
        p = self.get(lane)
        name = run_json(self.h + ["agent", "get", lane]).get("agent", {}).get("name") if p.get("agent") else None
        return {"host": (self.m or this_machine()).lower(), "space": p["workspace_id"], "names": [lane] + [name] * bool(name),
                "agent": p.get("agent"), "state": p.get("agent_status") or "unknown"}

    def status(self, lane):
        """idle, working, blocked, done or unknown; "unreachable" when the program gives no answer."""
        try:
            return json.loads(self.run(self.h + ["pane", "get", lane], timeout=30)[1])["result"]["pane"].get("agent_status") or "unknown"
        except (ValueError, KeyError):
            return "unreachable"

    def type(self, pane, line):
        """Type a shell line into the pane: (exit code, stdout, stderr)."""
        return self.run(self.h + ["pane", "run", pane, line])

    def list(self):
        return [{"lane": p["pane_id"], "name": p.get("label") or "", "status": p.get("agent_status") or "unknown", "cwd": p.get("cwd") or "",
                 "machine": self.m or this_machine()} for p in run_json(self.h + ["pane", "list"])["panes"]]

    def start(self, name, argv, cwd=None, scope=None, workspace=None, labels=None, over=False):
        cwd = cwd or os.getcwd()
        cwd = cwd if self.m else os.path.abspath(os.path.expanduser(cwd))       # the claim goes there, and the launch once more
        return self.launch(self.claim(name, cwd, scope, workspace, over), name, argv, cwd)

    def claim(self, name, cwd, scope, workspace, over=False):
        """A slot of the lanes grid: the only way a pane becomes a lane's."""
        cmd = [os.path.join(HERE, "herdr-slot.py"), "claim", "--name", name, "--cwd", cwd] + ["--over"] * over
        for flag, value in (("--scope", scope), ("--workspace", workspace), ("--machine", self.m)):
            cmd += [flag, value] if value else []
        rc, out, err = self.run(cmd, timeout=180)
        if rc or not out.split():
            raise (Full if rc == 4 else NotStarted)(f"no lane slot: {err.strip()[:300]}")
        if err.strip():
            print(err.strip(), file=sys.stderr)
        return out.split()[0]

    def launch(self, pane, name, argv, cwd):
        """Start a lane's command in its claimed pane."""
        if argv[0] != "claude":
            try:
                self.empty(pane)
            except Stop as exc:
                raise NotStarted(f"{pane} is open, and {argv[0]} was not started in it: {exc}")
            rc, out, err = self.type(pane, f"cd {folder_word(cwd)} && {shlex.join(argv)}")
        else:
            out, err = "", self.start_in(pane, name, argv[1:], cwd)
            rc = bool(err)
        if rc:
            raise Stop(f"{pane} is open but {argv[0]} is not ready: {(err or out).strip()[:200]}")
        return pane

    def send(self, lane, text):
        if self.get(lane).get("agent"):
            return self.tell(lane, text)
        rc, out, err = self.type(lane, text)      # a plain program, not an agent
        if rc:
            raise Stop(f"cannot send to {lane}: {(err or out).strip()[:200]}")

    def close(self, lane, force=False, handback=None):
        """herdr-slot.py asks may_close() itself, so that `free` is no way around it."""
        rc, out, err = self.run([os.path.join(HERE, "herdr-slot.py"), "free", lane] + (["--machine", self.m] if self.m else [])
                                + (["--force"] if force else []) + (["--handback", handback] if handback else []), timeout=600)
        if rc:
            raise Stop(f"{lane} not closed: {(err or out).strip()[:2000]}")
        if err.strip():
            self.say(err.strip())

    def pids(self, pane):
        info = run_json(self.h + ["pane", "process-info", "--pane", pane], run=self.run).get("process_info") or {}
        if not info.get("shell_pid") or not isinstance(info.get("foreground_processes"), list):
            raise Stop(f"what runs in {pane} is not known")
        return [p["pid"] for p in info["foreground_processes"] if p["pid"] != info["shell_pid"]]

    def runs(self, g):
        """As App.runs."""
        state = g.get("agent_status") or "unknown"
        idle = self.front(g["pane_id"])[1]          # Stop when what is in front cannot be read, whatever the agent's status says
        if g.get("agent"):
            return "" if state in ("idle", "done") else f"{g['agent']} ({state})"
        return "" if idle else "a program that is no agent"

    def turn(self, pane):
        """What changes whenever its agent begins or ends a turn."""
        p = self.get(pane)
        now = (p.get("agent_session") or {}).get("value"), p.get("revision")
        if not now[0] or not isinstance(now[1], int):
            raise Stop(f"{pane} does not say which turn it is in")
        return now

    def end_self(self, pane, scope, pids):
        """The agent ends and its registration with it; the pane stays, as an empty shell."""
        for pid in pids:
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGTERM)
        end = time.time() + 10
        while not self.front(pane)[1]:
            if time.time() >= end:
                raise Stop(f"{pane} stays open: its agent did not end")
            time.sleep(0.5)
        rc, out, err = self.run([os.path.join(HERE, "dispatch-log.py"), "--scope", scope, "--task", "driver", "--status", "done", "--pane", pane])
        if rc:
            raise Stop(f"{pane} is empty, but still registered as a driver: {(err or out).strip()[:200]}")
        rc, out, err = self.run(self.h + ["pane", "rename", pane, "--clear"])
        if rc:
            raise Stop(f"{pane} is empty and no driver's any more, but keeps its old name: {(err or out).strip()[:200]}")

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

    def lanes_in(self, ws):
        """Every pane of a workspace; None when it is gone. release() skips those that are no lane's."""
        rows = run_json(self.h + ["workspace", "list"]).get("workspaces")
        if rows is None:
            raise Stop(f"cannot tell whether workspace {ws} is still open")
        if ws in [w["workspace_id"] for w in rows]:
            return [p["pane_id"] for p in run_json(self.h + ["pane", "list"])["panes"] if p["workspace_id"] == ws]

    def shut(self, ws):
        run_json(self.h + ["workspace", "close", ws])

    def tell(self, pane, text, away=None):
        """Say it to the agent there; never to a shell. It does not wait for a draft, so `away` is not needed. `agent prompt` looks at the process in front again as it types."""
        if not self.get(pane).get("agent"):
            raise Stop(f"no agent runs in {pane}; nothing was sent")
        try:
            run_json(self.h + ["agent", "prompt", pane, text])
        except Stop as exc:
            raise Stop(f"{exc}; the text was not sent") if re.search(r"agent_(not_found|not_ready|blocked)", str(exc)) else exc

    def open_driver(self, d, folder):
        r = run_json(self.h + ["workspace", "create", "--cwd", folder, "--label", d["space"], "--no-focus"])
        d["ws"] = r["workspace"]["workspace_id"]      # first: whoever cleans up after a failure below needs it
        pane = r["root_pane"]["pane_id"]
        run_json(self.h + ["tab", "rename", r["tab"]["tab_id"], d["tab"] or "1"])
        run_json(self.h + ["pane", "split", pane, "--direction", "down", "--ratio", "0.67", "--cwd", folder, "--no-focus"])
        self.name(pane, d["label"])
        return pane

    def open_lane(self, d, lane, folder):
        scope = re.sub(r" lanes( \d+)?$", "", lane["tab"]) or d["space"]
        return self.claim(lane["label"] or "lane", folder, scope, d["ws"])

    def name(self, pane, label):
        if label:
            self.get(pane)
            run_json(self.h + ["pane", "rename", pane, label])
            # herdr-pane.sh's own source, so that freeing the slot clears it
            run_json(self.h + ["pane", "report-metadata", pane, "--source", "concurrency", "--display-agent", label])

    def front(self, pane):
        """(whether an agent runs there, whether an idle shell is in front)"""
        s = slots()
        s.sh = self.run
        try:
            return bool(self.get(pane).get("agent")), s.Herdr(self.m).foreground(pane)[2]
        except s.Refused as exc:
            raise Stop(str(exc))

    def enter(self, pane, folder):
        """Put the pane's shell in `folder`, or raise. Typing a cd says nothing about where the shell ended up, so the shell
        reports back; the quotes keep the typed command itself from looking like that report."""
        nonce = secrets.token_hex(4)
        rc, out, err = self.type(pane, f'cd {folder_word(folder)} && echo "in-folder"-{nonce}')
        if rc:
            raise Stop(f"cannot type into {pane}: {(err or out).strip()[:200]}")
        if not self.wait(pane, output=f"in-folder-{nonce}", timeout=FOLDER_WAIT, poll=0.3):
            raise Stop(f"its shell did not get into {folder}; nothing was started")

    def start_in(self, pane, label, argv, folder=None):
        """"" once Claude is ready for text in an open terminal, else why not. Never started outside `folder`."""
        try:
            self.empty(pane)
            if folder:
                self.enter(pane, folder)
        except Stop as exc:
            return str(exc)
        p = subprocess.run(self.h + ["agent", "start", agent_name(label), "--kind", "claude", "--pane", pane, "--timeout", "90000", "--", *argv],
                           capture_output=True, text=True, timeout=120)
        if p.returncode:
            return (p.stderr or p.stdout).strip()[:200]
        return wait_ready(lambda: self.screen(pane))

    def ready(self, pane):
        """As start_in, for a Claude typed as a shell line behind `env`. Until it is seen there the screen is the shell's, whose prompt can look the same."""
        for _ in range(180):
            if self.get(pane).get("agent") == "claude":
                return wait_ready(lambda: self.screen(pane))
            time.sleep(0.5)
        return "did not become ready in 90 s"

    def ask(self, pane, text, seconds):
        try:
            self.get(pane)
        except Stop as exc:
            return str(exc)
        p = subprocess.run(self.h + ["agent", "prompt", pane, text, "--wait", "--timeout", str(seconds * 1000)], capture_output=True, text=True)
        return "" if p.returncode == 0 else (p.stderr or p.stdout).strip()[:200]


class Grid:
    """A lanes tab of the app: only lanes and empty places of one driver and scope. `panes` is [(pane, terminal or None)], column by
    column. `whole`: three columns of two. `even`: whole, and every place within a 32nd of its share: the app halves, and thirds
    made of halves are 11, 11 and 10 of 32."""

    def __init__(self, tab, name, root, panes):
        self.tab, self.name, self.panes = tab, name, panes
        while root["type"] == "row" and len(root["children"]) == 1 and root["children"][0]["type"] == "row":
            root = root["children"][0]          # a repair leaves its row inside another, which shows nothing of itself
        cols = root["children"] if root["type"] == "row" else []
        self.whole = len(cols) == 3 and all(c["type"] == "column" and [b["type"] for b in c["children"]] == ["block"] * 2 for c in cols)
        self.even = self.whole and self.fair(cols) and all(self.fair(c["children"]) for c in cols)
        self.fixed = self.pixels(root)

    @classmethod
    def pixels(cls, node):
        """Whether anything in it has a size in pixels, which only a person gives."""
        return "px" in (node.get("size") or {}) or any(cls.pixels(c) for c in node.get("children") or [])

    @staticmethod
    def fair(nodes):
        """Whether the nodes share their room evenly. No size on any means equal; on some only, or in pixels, nobody can say."""
        sizes = [n.get("size") or {} for n in nodes]
        if not any(sizes):
            return True
        w = [s.get("weight") for s in sizes]
        return all(type(x) in (int, float) and x > 0 for x in w) and all(abs(x / sum(w) - 1 / len(w)) <= 1 / 32 for x in w)

    @property
    def lanes(self):
        return [p for p, term in self.panes if term]

    @property
    def empty(self):
        return [p for p, term in self.panes if not term]


def full(t):
    """An app address with its machine, as it is known from every machine."""
    return t if "/" in t else f"{this_machine()}/{t}"


class App(Ui):
    kind, PROGRAM, GONE = "app", "hc", "not_found"
    # Holds a new lane's command until it is claimed: it waits for one word, and runs nothing when it reads another. A command
    # that is not known yet comes behind the word. -icanon: a terminal cuts a longer line at 1024 characters without it.
    # Then it says itself whether the command took its place, in the label `started`: a process of its own, no child of the command,
    # reads a pipe that closes by itself when the command starts, and gets the reason when it cannot start. `env NAME=value` in front
    # is done here, so that what is reported on is the command. A shell cannot do this: bash 3.2 tells no trap of a failed exec.
    LAUNCH = r'''use POSIX (); pipe my $r, my $w; my $kid = fork;
if (defined $kid && !$kid) {
  POSIX::setsid(); POSIX::_exit(0) if fork; close $w;
  open STDIN, "<", "/dev/null"; open STDOUT, ">", "/dev/null"; open STDERR, ">", "/dev/null";
  local $/; my $said = <$r>; $said =~ s/^go// or POSIX::_exit(1);
  exec "hc", "label", $ENV{HC_TERMINAL_ID}, "started=" . ($said || "yes"); POSIX::_exit(1) }
waitpid $kid, 0 if $kid; close $r;
if ($ARGV[0] eq "env") { shift; while (@ARGV && $ARGV[0] =~ /^([^=]+)=(.*)$/s) { $ENV{$1} = $2; shift } }
syswrite $w, "go"; exec { $ARGV[0] } @ARGV;
my $why = substr($ARGV[0], 0, 200) . ": $!"; syswrite $w, "no: $why"; print STDERR "$why\n"; exit 127'''
    GATE = ('stty -echo -icanon; IFS= read -r go; stty echo icanon; case "$go" in "$0");; "$0 "*) eval "set -- ${go#* }";; *) exit 126;; esac; '
            f"exec perl -e '{LAUNCH}' -- \"$@\"")
    STATES = {"idle": "idle", "working": "working", "blocked": "blocked", "done": "done", "error": "blocked"}  # an error needs someone

    def __init__(self, machine=None, run=None):
        super().__init__(None if (machine or "").lower() == this_machine() else machine, run)   # the app knows its own machine by no name
        self.gates = {}         # lane: the word its gate waits for

    @staticmethod
    def same(a, b):
        """Whether two addresses are one terminal: `<this machine>/t7` is `t7`, in any case."""
        def cut(x):
            host, _, t = (x if isinstance(x, str) else "").rpartition("/")
            return ("" if host.lower() == this_machine() else host.lower()), t
        return cut(a) == cut(b)

    def machines(self):
        d = run_json(["hc", "machine", "ls", "--json"], run=self.run)
        if not isinstance(d, dict) or not isinstance(d.get("machines"), list):
            raise Stop("the Herdr app did not say which machines it knows")
        return d["machines"]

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

    def asks(self, lane):
        return ["hc", "get", "--json", self.at(lane)]

    def get(self, lane):
        g = run_json(self.asks(lane), run=self.run)
        if not isinstance(g, dict):
            raise Stop(f"the Herdr app does not describe {lane}: {str(g)[:80]}")
        if not self.same(g.get("address"), self.at(lane)):
            raise Stop(f"{lane} is not a terminal's address: the Herdr app answers with {g.get('address') or 'nothing'}")
        if g.get("state") not in ("live", "finished"):
            raise Stop(f"the Herdr app does not say whether {lane} is live or has ended")
        return g

    def who(self, lane):
        """As Tui.who. No workspace: a card made in the app carries the folder its agent was working in, which the app does not
        know, and needs none, as a machine never gives a terminal id twice."""
        g = self.get(lane)
        host, _, t = g["address"].rpartition("/")
        app = self.agent(g)
        return {"host": (host or this_machine()).lower(), "space": None, "names": [t],
                "agent": "claude" if app == "claude-code" else app, "state": self.state(g)}

    @staticmethod
    def agent(g):
        return (g.get("status") or {}).get("app") if g["state"] == "live" else None

    def state(self, g):
        if g["state"] != "live":
            return "done"
        return self.STATES.get((g.get("status") or {}).get("state"), "unknown")

    @staticmethod
    def shell(g):
        """Whether an idle shell is in front. The terminal's own process is its shell, unless a program was started in it directly:
        a shell that was given anything but options runs that (`sh -c ...`, `sh file`)."""
        f = g.get("foreground") or {}
        argv = f.get("argv")
        return (g["state"] == "live" and f.get("pid") == g.get("pid") and (f.get("name") or "").lstrip("-") in slots().SHELLS
                and isinstance(argv, list) and bool(argv) and all(isinstance(x, str) and x.startswith("-") and x != "-c" for x in argv[1:]))

    def runs(self, g):
        """What would be lost if this terminal were ended now, "" for nothing: as in the terminal version, only an agent known to be
        between turns, an idle shell and what has ended need no --force."""
        f = g.get("foreground") or {}
        # Started by a wrapper, an agent keeps its last status while the wrapper runs something else, so it must be in front itself.
        front = [f.get("name") or "", *(os.path.basename(x) for x in (f.get("argv") or [])[:2])]
        if front[1:] and front[1].lstrip("-") not in {*slots().SHELLS, "node", "bun"}:
            del front[2:]           # only what runs a script is known by its first argument: `vim claude.js` is no agent
        agent = (self.agent(g) or "").split("-")[0]
        there = agent and any(re.fullmatch(re.escape(agent) + r"(-\w+)*(\.exe|\.js)?", x) for x in front)
        if g["state"] != "live" or self.shell(g) or there and self.state(g) in ("idle", "done"):
            return ""
        return f"{there and self.agent(g) or front[0] or 'an unknown program'} ({self.state(g)})"

    def busy(self, claimed):
        """How many lanes of this machine are at work, those just started (`claimed`) included, or raise when that cannot be said."""
        rows = run_json(["hc", "ls", "--json", "--label", LANE_LABEL + "=1"], run=self.run)
        try:
            here = [(t["address"].rpartition("/"), t.get("status")) for t in listed(rows, "terminals")]
            if not all(st is None or isinstance(st, str) and st.strip() for _, st in here):
                raise TypeError("a status that is no word")
        except (KeyError, TypeError, AttributeError) as exc:
            raise Stop(f"the Herdr app did not list its lanes ({exc!r}): {str(rows)[:80]}")
        return sum(1 for (host, _, t), st in here if (host or None) == self.m and (st and self.STATES.get(st) not in ("idle", "done") or not st and t in claimed))

    def status(self, lane):
        """As Tui.status. A lane whose program has ended is done; an answer that says neither that nor "live" is none."""
        try:
            return self.state(self.get(lane))
        except Stop:
            return "unreachable"

    def list(self):
        rows = run_json(["hc", "ls", "--json"])["terminals"]
        cut = lambda t: (t["address"].rpartition("/")[0] or None)
        return [{"lane": t["address"], **self.called(t), "cwd": t.get("cwd") or "", "machine": cut(t) or this_machine()} for t in rows if cut(t) == self.m]

    def called(self, t):
        """A listed terminal's label and state. `hc ls` leaves labels out, so each is asked for; one that has just gone keeps what the list said."""
        try:
            g = self.get(t["address"])
            return {"name": self.label(g), "status": self.state(g)}
        except Stop:
            return {"name": t.get("name") or "", "status": self.STATES.get(t.get("status"), "unknown")}

    def start(self, name, argv, cwd=None, scope=None, workspace=None, labels=None, over=False):
        """Made as a lane, claimed, and only then told to run its command. Until then nothing was started: NotStarted."""
        try:
            lane = self.prepare(name, argv, cwd, scope, workspace, labels, over)
        except NotStarted:
            raise
        except Stop as exc:
            raise NotStarted(f"{name} was not started: {exc}")
        self.launch(lane, name)
        if argv[0] == "claude":
            err = self.ready(lane)
            if err:
                raise Stop(f"{lane} is open but claude is not ready: {err}")
        return lane

    def prepare(self, name, argv, cwd, scope, workspace, labels, over):
        cwd = self.folder(cwd)
        if argv[0] == "env" and next((x for x in argv[1:] if "=" not in x), "-").startswith("-"):
            raise Stop("behind `env` come variables and then a program, no options")
        s = slots()
        self.may_place()
        driver, up, space, scope = self.whose(scope, workspace)
        labels = {**({"scope": scope} if scope else {}), **({"driver": driver} if driver else {}), **(labels or {})}
        host = (self.m or this_machine()).lower()
        with s.Lock():              # from the counting to the claim: two starts at once take two places, and count each other
            if not s.room(host, self.m, s.read_claims(), over, ask=up.get(LANE_LABEL) != "1"):     # a lane's helper never waits for a yes
                raise Full(f"{name} was not started")
            lane = self.gated(name, argv, cwd, labels, space and space["id"])
            s.write_claims({**s.read_claims(), f"{host}:{lane.rpartition('/')[2]}": time.time()})
        return lane

    def whose(self, scope, workspace):
        """(driver, this terminal's own labels, the space whose lanes tabs take its lanes, scope): one scope for label, tab and record."""
        driver, up = self.driver()
        scope, space = scope or up.get("scope"), self.space(workspace, driver)
        if space and not driver:
            raise Stop("whose lanes tab this would be is not known")
        return driver, up, space, scope or space and (space.get("name") or os.path.basename((space.get("folder") or "").rstrip("/")) or "driver")

    def folder(self, cwd):
        """The app takes a folder as it is written, so ~ is this machine's home or nothing, and a relative one is nobody's."""
        if self.m and not (cwd or "").startswith("/"):
            raise Stop("name the whole path of the folder on the other machine (--cwd)")
        return os.path.abspath(os.path.expanduser(cwd or ".")) if not self.m else cwd

    def gated(self, name, argv, cwd, labels, ws=None):
        """A lane's terminal with all its labels, claimed, in its place in the grid of space `ws`, and still at its gate. The caller
        holds herdr-slot.py's Lock. One that does not get that far is ended."""
        mine = {k: labels[k] for k in ("driver", "scope")} if ws else None
        spot = self.take(ws, mine) if ws else None
        word, labels = secrets.token_hex(8), {LANE_LABEL: "1", "port.name": name, **labels}
        if spot:
            labels.update({"herdr.space": self.own(ws), "herdr.tab": spot[0]})
        g = run_json(["hc", "run", "--json", "--bg", "--outlive-parent", *([] if spot else ["--name", plain(name)]), "--cwd", cwd]
                     + (["--on", self.m] if self.m else []) + [x for k, v in labels.items() for x in ("--label", f"{k}={v}")] + ["--", "sh", "-c", self.GATE, word, *argv])
        if not isinstance(g, dict) or not g.get("address"):
            raise Stop("the Herdr app did not say which terminal it made; whatever it is waits at its gate and runs nothing")
        lane, claimed = self.at(g["address"]), []
        try:
            self.record(lane, name, labels.get("scope"), cwd)
            claimed.append(lane)
            if spot:
                self.put(ws, mine, spot, lane, name)
        except Stop as exc:
            try:
                self.end(lane, between=lambda: self.release(claimed))
            except Stop as left:
                raise Stop(f"{exc}. Its terminal {lane} is STILL OPEN, waiting at its gate: end it by hand ({left})")
            raise Stop(f"{exc}. Its terminal {lane} was ended")
        self.gates[lane] = word
        return lane

    def launch(self, lane, what, argv=()):
        """Let a gated lane go, and return only when its gate says that it started the command. `argv`: the command, when the gate was
        made without one. The lane stays, whatever comes of it: what it shows may be needed, and what is not known may be running."""
        line = " ".join([self.gates.pop(lane), *([shlex.join(argv)] if argv else [])])
        if "\n" in line:
            raise NotStarted(f"{what} was not started: its command has more than one line. Its terminal {lane} waits at its gate: close it")
        unclear = ""
        try:
            run_json(["hc", "send", "--json", lane, line])
        except Stop as exc:         # it may have gone in all the same
            unclear = f"{exc}; "
        end = time.time() + LAUNCH_WAIT         # only now: the send first waits for a person's draft
        while True:
            try:
                said, why = (self.get(lane).get("labels") or {}).get("started"), "its gate has not said so"
            except Stop as exc:
                said, why = None, str(exc)
            if said == "yes":
                return
            no = re.fullmatch(r"no: (.*\S.*)", said or "", re.S)
            if no:
                raise NotStarted(f"{what} was not started: {no[1]}. Its terminal {lane} is still there: look at it, then close it")
            why = f"its gate says {said!r}" if said else why        # not its words, so no proof that nothing ran
            if time.time() >= end:
                raise Stop(f"whether {what} started is not known ({unclear}{why}). Its terminal {lane} is STILL OPEN: look at it, then close it")
            time.sleep(0.2)

    def driver(self):
        """(full address of the driver a lane started here belongs to, this terminal's own labels). What a lane starts, its
        review for one, belongs to the lane's driver."""
        own = (os.environ.get("HC_TERMINAL_ID") or "").strip()
        if not own:
            print("herdr-ui: no HC_TERMINAL_ID here, so the lane is nested under no driver", file=sys.stderr)
            return None, {}
        labels = App(None, self.run).get(own).get("labels") or {}
        if labels.get(LANE_LABEL) != "1":
            return full(own), labels
        if not labels.get("driver"):
            print(f"herdr-ui: {own} is a lane whose driver is not known, so what it starts is nested under no driver", file=sys.stderr)
        return labels.get("driver") or None, labels

    def shown(self):
        """Every (space, tab, pane) of the window. Nothing where there is known to be none, as on homelab2026; raise when that cannot be said."""
        rc, out, err = self.run(["herdr-app", "ls"])
        if rc and (missing("herdr-app", err) or re.search(r"no Herdr window at .*\(os error (2|61|111)\)", err)):      # no socket, or nobody behind it
            return []
        try:
            if rc:
                raise ValueError(f"exit code {rc}")
            return [(s, t, x) for s in listed(json.loads(out), "spaces") if s["id"] for t in listed(s, "tabs") for x in listed(t, "terminals") if x["terminal"] and x["pane"]]
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise Stop(f"the Herdr app did not say what its window shows ({exc!r}): {(err or out).strip()[:200]}")

    def space(self, named, driver):
        """The space whose lanes tabs take a lane: the one named, else the driver's. None when none here can show it."""
        hit = next((s for s, _, x in self.shown() if (s["id"] == named if named else driver and self.same(x["terminal"], driver))), None)
        fits = hit and (hit.get("machine") or None) == self.m
        if named and not fits:
            raise Stop(f"no space {named} for {self.m or 'this machine'} in the Herdr app")
        return hit if fits else None

    def name(self, lane, label):
        """Rename it in the app window, when there is one here and it shows the lane, and in this tool's own label."""
        lane = self.get(lane)["address"]
        run_json(["hc", "label", "--json", lane, f"port.name={label}"])
        for pane in [x["pane"] for _, _, x in self.shown() if self.same(x["terminal"], lane)]:
            run_json(["herdr-app", "do", "pane.rename", "--pane", pane, "--name", label])

    def send(self, lane, text):
        g = self.get(lane)
        if self.agent(g):
            return self.tell(lane, text)
        run_json(["hc", "send", "--json", g["address"], text])      # a plain program, not an agent

    def let_go_before(self, g):
        return g["state"] != "live" and (g.get("labels") or {}).get(LANE_LABEL) == "1"

    def made_by(self, g, me):
        driver = (g.get("labels") or {}).get("driver")
        return bool(driver and TERMINAL.fullmatch(me)) and self.same(driver, full(me))

    def other_driver(self, g):
        driver = (g.get("labels") or {}).get("driver")
        return driver if driver and not self.gone(driver) else ""

    def shown_lanes(self, scope, me):
        may_be_of, out = load("close_check").may_be_of, []
        for t in run_json(["hc", "ls", "--json", "--label", LANE_LABEL + "=1"], run=self.run)["terminals"]:
            up = t.get("labels") or self.get(t["address"]).get("labels") or {}
            own = bool(up.get("driver")) and self.same(up["driver"], full(me))
            if own or not up.get("driver") and may_be_of(up.get("scope"), scope):
                out.append((full(t["address"]), own))
        return out

    def turn(self, lane):
        now = self.get(lane).get("turn")
        if not isinstance(now, int):
            raise Stop(f"{lane} does not say which turn it is in")
        return now

    def pids(self, lane):
        pid = (self.get(lane).get("foreground") or {}).get("pid")
        return [pid] if pid else []

    def end_self(self, lane, scope, pids):
        """The terminal goes, and then its registration, if it had one: a driver whose terminal does not end is still one."""
        rec, why = load("packet").driver_registration(lane)
        if rec is None:
            raise Stop(f"{lane} stays open: whether it is registered as a driver is not known: {why}")
        self.end(lane)
        if rec:
            rc, out, err = self.run([os.path.join(HERE, "dispatch-log.py"), "--scope", scope, "--task", "driver", "--status", "done", "--terminal", lane])
            if rc:
                raise Stop(f"{lane} is closed, but still registered as a driver: {(err or out).strip()[:200]}")

    def close(self, lane, force=False, handback=None):
        g = self.get(lane)
        lane, own = g["address"], (os.environ.get("HC_TERMINAL_ID") or "").strip()
        if own and self.same(lane, own):
            raise Stop("that is this session's own terminal")
        def idle(g):
            if not force and self.runs(g):
                raise Stop(f"{lane} still runs {self.runs(g)}; --force to end it")
            return g
        idle(g)
        turn = self.turn(lane)
        self.may_close(lane, handback, force)
        with slots().Lock():
            spare = None
            with contextlib.suppress(Stop):         # without one the lane leaves a hole, which the next start puts right
                spare = App(lane.rpartition("/")[0] or None, self.run).spare(lane, g)       # its own machine's tabs, whichever was named
            try:
                self.may_close(lane, handback, force)       # it may have begun something since
                live = idle(self.get(lane))["state"] == "live"
                if self.turn(lane) != turn:                 # begun and ended while the checks ran, so they may have looked too early
                    raise Stop(f"{lane} stays open: it had another turn meanwhile. Try again")
                self.end(lane, live, lambda: self.release([lane]))
            except Stop as exc:
                try:
                    if spare:
                        self.do("pane.close", "--pane", spare[0])
                except Stop as left:
                    raise Stop(f"{exc}. An empty place too many, {spare[0]}, is left beside it: {left}")
                raise
            with contextlib.suppress(Stop):
                spare and spare[1]()

    @staticmethod
    def end(lane, live=True, between=lambda: None):
        if live:
            run_json(["hc", "kill", "--json", lane])
        between()             # after the kill: a lane that is released must not still run. Before the rm: a retry can still find it
        run_json(["hc", "rm", "--json", lane])

    def label_it(self, term, key, value):
        """One label on a terminal of this machine."""
        run_json(["hc", "label", "--json", self.at(term), f"{key}={value}"])

    # A driver's plan map: a pane with the mod MAP, whose props say whose it is ({"driver": terminal, "scope": folder}), whatever its
    # tab is called and however a person divided it.

    def maps(self, ws):
        """[(pane, props)] of every map in a space, or (None) in all of them."""
        return [(pane, c.get("props") or {}) for _, panes in self.layout(ws) for pane, c in panes if c.get("mod") == MAP]

    def ended(self, term):
        """Whether a map's driver is known to have ended: gone, finished, or back at its shell. No answer is not that."""
        with contextlib.suppress(Stop):
            if isinstance(term, str) and TERMINAL.fullmatch(term):
                if self.gone(term):
                    return True
                g = self.get(term)
                return g["state"] != "live" or self.shell(g)
        return False

    @staticmethod
    def map_of(props):
        """(driver, folder) a map is for, the folder by its one real name."""
        driver, scope = props.get("driver"), props.get("scope")
        return driver, os.path.realpath(scope) if isinstance(scope, str) and scope else None

    def beside(self, ws, me, pane, mine, closed):
        """Put the map's tab right behind the driver's, and see in the window that all is as it should be: the map in its place, `mine`
        in it, the `closed` ones gone. One that shares its tab stays where a person put it."""
        end, moved = time.time() + SHOW_WAIT, False
        while True:
            tabs = self.layout(ws)
            own = next((n for n, (_, ps) in enumerate(tabs) if any(c.get("terminal") and self.same(c["terminal"], me) for _, c in ps)), None)
            at = next((n for n, (_, ps) in enumerate(tabs) if any(p == pane for p, _ in ps)), None)
            maps = dict(self.maps(None))
            wrong = [f"the old map {p} is still there" for p in closed if p in maps]
            if pane not in maps or self.map_of(maps[pane]) != mine:
                wrong.append("the window does not show it")
            if None not in (own, at):
                if at != own + 1 and len(tabs[at][1]) == 1:
                    wrong.append("it is not beside this terminal")
                elif not wrong:
                    return
                if not moved and at != own + 1 and len(tabs[at][1]) == 1:                           # the place counts from 1, without the tab itself
                    self.do("tab.move", "--id", tabs[at][0]["id"], "--index", str(own + 2 - (at < own)))
                    moved = True
                    continue
            if time.time() >= end:
                raise Stop("; ".join(wrong) or "it is not beside this terminal")
            time.sleep(0.1)

    def plan_map(self, folder):
        """The plan map of a scope beside the driver's own terminal, made once and without changing what is in front. Run again, it
        puts right what is missing. A scope has one map: that of a driver that has ended goes, its pane only, as a person may have opened
        something beside it, and that of any other driver stays the only one."""
        me = (os.environ.get("HC_TERMINAL_ID") or "").strip()
        if clash() or not me:
            raise Stop(clash() or "this is no terminal of the Herdr app")
        folder = os.path.realpath(os.path.expanduser(folder))
        if not os.path.isdir(folder):
            raise Stop(f"no folder {folder}")
        if not os.path.isdir(os.path.join(os.environ.get("HERDR_APP_HOME") or os.path.expanduser("~/.config/herdr-app"), "mods", MAP)):
            raise Stop(f"the Herdr app here has no mod {MAP}")
        if (self.get(me).get("labels") or {}).get(LANE_LABEL):
            raise Stop(f"{me} is a lane, and only a driver has a map")
        space = self.space(None, full(me))
        if not space:
            raise Stop("no space of a Herdr window here shows this terminal")
        mine = (me, folder)
        with slots().Lock():                    # two registrations at once make one map
            of_it = [(p, self.map_of(props)) for p, props in self.maps(None) if self.map_of(props)[1] == folder]
            old = [p for p, who in of_it if who != mine and self.ended(who[0])]
            other = next((who[0] for p, who in of_it if who != mine and p not in old), None)
            if other:                           # no label either: with it the switch would make a second
                raise Stop(f"{other} has the map of this scope")
            self.label_it(me, MAP, folder)      # first: with it the switch makes the map at a press, should the rest fail
            if (self.get(me).get("labels") or {}).get(MAP) != folder:
                raise Stop(f"the label {MAP} is not on {me}")
            here = [p for p, _ in self.maps(space["id"])]
            pane = next((p for p, who in of_it if who == mine and p in here), None)
            if not pane and any(who == mine for _, who in of_it):
                raise Stop("the plan map is there, but in another space")
            pane = pane or self.made("tab.new", ("tab", "pane"), "--name", f"Plan map {me} {os.path.basename(folder)}", "--space", space["id"],
                                     "--mod", MAP, "--props", json.dumps({"driver": me, "scope": folder}), "--focus", "false")["pane"]
            wrong, closed = [], []
            for p in old:
                try:
                    self.do("pane.close", "--pane", p)
                    closed.append(p)
                except Stop as exc:
                    wrong.append(str(exc))
            try:
                self.beside(space["id"], me, pane, mine, closed)
            except Stop as exc:
                wrong.append(str(exc))
            if wrong:
                raise Stop("the plan map is there, but " + "; ".join(wrong))

    @staticmethod
    def label(g):
        """The app shows a pane's name but never reports it, so this tool keeps its own; else the title."""
        title = g.get("title") or ""
        return (g.get("labels") or {}).get("port.name") or g.get("name") or ("" if title == "Claude Code" else title)

    def at(self, t):
        host, _, _ = t.rpartition("/")
        if self.m and host and host.lower() != self.m.lower():
            raise Stop(f"{t} is not on {self.m}")
        return f"{self.m}/{t}" if self.m and not host else t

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

    def lanes_in(self, ws):
        """As Tui.lanes_in."""
        rows = run_json(["herdr-app", "ls"]).get("spaces")
        if rows is None:
            raise Stop(f"cannot tell whether space {ws} is still open")
        for s in rows:
            if s["id"] == ws:
                return [x["terminal"] for t in s["tabs"] for x in t["terminals"]]

    def shut(self, ws):
        run_json(["herdr-app", "do", "space.close", "--id", ws, "--confirmed", "true"])

    def front(self, lane):
        """As Tui.front."""
        g = self.get(lane)
        return bool(self.agent(g)), self.shell(g)

    def empty(self, lane):
        """Looked at twice: the first look may still show the shell from before a program started."""
        super().empty(lane)
        time.sleep(APP_LAG)
        super().empty(lane)

    def tell(self, pane, text, away=None):
        """Say it to the agent there. `away` says, during the wait, why it must not go in any more. The app types only while the agent is still idle, or still working, and looks again after
        waiting for a person's draft. It has no such condition for `done`, which Claude is after every turn, and it notices an
        ended agent up to about 0.6 s late: a text that arrives then still reaches the shell. That can only be reported, so look again."""
        g = self.get(pane)
        if not self.agent(g):
            raise Stop(f"no agent runs in {pane}; nothing was sent")
        word = g["status"].get("state")

        def fits():
            why = away() if away else ""
            if why:
                raise Stop(why)
            return self.agent(self.get(pane))
        got = self.deliver(g["address"], text, fits, *(["--if", word] if word in ("idle", "working") else []))
        time.sleep(APP_LAG)
        try:
            agent, shell = self.front(pane)
        except Stop:
            agent, shell = False, False
        if not got.get("status") or not agent or shell:
            raise Stop(f"the text went in, but no agent runs in {pane} now: a shell or another program may have got it")

    def deliver(self, lane, text, fits, *flags):
        """`hc send`, which first waits for a person's unfinished draft. When `fits` stops holding during that wait, the send is
        ended: that stops the client. Whether the text went in is not known, and nothing here says it did not."""
        p = subprocess.Popen(["hc", "send", "--json", *flags, lane, text], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        end, pause = time.time() + SEND_WAIT, HELD_AFTER
        while True:
            try:
                out, err = p.communicate(timeout=pause)
                break
            except subprocess.TimeoutExpired:
                pause = 0.5
                try:
                    why = "" if fits() else "another program is in front now"
                except Exception as exc:         # whatever went wrong: a send nobody watches is not left running
                    why = str(exc) or type(exc).__name__
                if not why and time.time() >= end:
                    why = "a person's draft is still there"
                if why:
                    p.kill()
                    p.communicate()
                    raise Stop(f"the send to {lane} was ended while it waited: {why}. It is not known whether the text went in: look before sending it again")
        if p.returncode:         # 9 blocked, 10 not the status asked for, 11 finished: refused before typing
            raise Stop(f"hc send to {lane} failed: {(err or out).strip()[:300]}" + ("; the text was not sent" if p.returncode in (9, 10, 11) else ""))
        try:
            return json.loads(out)
        except ValueError:
            return {}

    @staticmethod
    def made(what, need, *args):
        """Run a command of the window that makes something, and return the ids it says it made. Those are the only proof of what
        is ours: other sessions open spaces, tabs and terminals at the same time."""
        r = run_json(["herdr-app", "do", what, *args])
        if not all(r.get(k) for k in need):
            raise Stop(f"the Herdr app did not say what {what} made")
        return r

    def pane_of(self, term):
        """The pane showing a terminal: space.new and tab.new name only the terminal."""
        for _ in range(40):
            for _, _, x in self.shown():
                if self.same(x["terminal"], self.at(term)):
                    return x["pane"]
            time.sleep(0.25)
        raise Stop(f"the Herdr app does not show terminal {term}")

    def open_driver(self, d, folder):
        r = self.made("space.new", ("space",), "--name", d["space"], "--tab", d["tab"] or "1", "--folder", folder,
                      "--machine", self.m or "", "--focus", "false")
        d["ws"] = r["space"]                          # first: whoever cleans up after a failure below needs it
        if not r.get("terminal"):
            raise Stop("the Herdr app did not say which terminal the new space has")
        pane = self.pane_of(r["terminal"])
        self.made("pane.split", ("pane",), "--direction", "down", "--pane", pane)
        self.call_it(r["terminal"], pane, d["label"])
        d["address"] = full(self.at(r["terminal"]))
        return self.at(r["terminal"])

    def call_it(self, term, pane, label):
        if label:
            run_json(["herdr-app", "do", "pane.rename", "--pane", pane, "--name", label])
            run_json(["hc", "label", "--json", self.at(term), f"port.name={label}"])

    def open_lane(self, d, lane, folder):
        """A ported lane in the lanes grid of its driver's new space, at its gate: start_in() gives it its command."""
        self.may_place()
        scope = re.sub(r" lanes( \d+)?$", "", lane["tab"]) or d["space"]
        with slots().Lock():
            return self.gated(lane["label"] or "lane", [], folder, {"scope": scope, "driver": d["address"]}, d["ws"])

    # The lanes grid. `mine` is {"driver": ..., "scope": ...}: the mark on an empty place, and two of a lane's labels. Whoever
    # changes a grid holds herdr-slot.py's Lock.

    own = staticmethod(lambda x: x.rpartition("/")[2])      # the app names a thing of another machine <machine>/<id>, and keeps <id>

    def do(self, what, *args):
        return run_json(["herdr-app", "do", what, *args])

    def grids(self, ws, mine):
        """The Grids of this driver and scope, in space `ws` or (None) in any. `herdr-app ls` shows no sizes and no empty places."""
        rows = run_json(["hc", "ls", "--all", "--json", *(x for k, v in {LANE_LABEL: "1", **mine}.items() for x in ("--label", f"{k}={v}"))])
        found = []
        try:
            lanes = {self.own(t["address"]) for t in listed(rows, "terminals") if (t["address"].rpartition("/")[0] or None) == self.m}
            for t, all_ in self.layout(ws):
                panes = [(p, c.get("terminal")) for p, c in all_ if c.get("terminal") in lanes
                         or not c.get("terminal") and (c.get("props") or {}).get("lanes") == mine]
                if panes and len(panes) == len(all_):
                    found.append(Grid(t["id"], t.get("name") or "", t["root"], panes))
        except (KeyError, TypeError, AttributeError) as exc:
            raise Stop(f"the Herdr app did not list its lanes ({exc!r}): {str(rows)[:80]}")
        return found

    def layout(self, ws):
        """[(tab, [(pane, content)])] of space `ws`, or (None) of all, whoever's they are."""
        ask = {"jsonrpc": "2.0", "id": 1, "method": "doc.get", "params": {"name": "herdr-app", **({"on": self.m} if self.m else {})}}
        rc, out, err = self.run(["hc", "connect"], text=json.dumps(ask) + "\n")
        pre = self.m + "/" if self.m else ""

        def blocks(node):
            return [node] if node["type"] == "block" else [b for c in node["children"] for b in blocks(c)]
        try:
            got = next(d for d in map(json.loads, out.splitlines()) if d.get("id") == 1)
            return [(t, [(pre + b["id"], b.get("content") or {}) for b in blocks(t["root"])])
                    for s in listed(got["result"]["value"], "spaces") if ws is None or s["id"] == self.own(ws) for t in listed(s, "tabs")]
        except (ValueError, KeyError, TypeError, AttributeError, StopIteration) as exc:
            raise Stop(f"the Herdr app did not say how its tabs are divided ({exc!r}): {(err or out).strip()[:200]}")

    def settled(self, ws, mine, tab, fits):
        """The tab's Grid, None when it is gone, once `fits` is true of it, else as it is after SHOW_WAIT."""
        end = time.time() + SHOW_WAIT
        while True:
            g = next((g for g in self.grids(ws, mine) if g.tab == self.own(tab)), None)
            if fits(g) or time.time() >= end:
                return g
            time.sleep(0.1)

    def checked(self, ws, mine, tab, there=lambda g: True):
        """The tab's Grid once it is an even one with everything `there`, or raise."""
        fits = lambda g: bool(g and g.even and there(g))
        g = self.settled(ws, mine, tab, fits)
        if not fits(g):
            raise Stop("it did not get to its place in the lanes tab" if g and g.even else "it is not three even columns of two places")
        return g

    def take(self, ws, mine):
        """(tab, empty place, how many places come before it) in the first of this driver's tabs with room, else in a new one."""
        tabs = self.grids(ws, mine)
        for g in tabs:
            if len(g.lanes) >= PLACES:
                continue
            try:
                if g.fixed or g.whole and not g.even:
                    raise Stop("its places are not even, as after a resize by hand")
                g = g if g.whole else self.repair(ws, mine, g)
                return g.tab, g.empty[0], [p for p, _ in g.panes].index(g.empty[0])
            except Stop as exc:
                print(f"herdr-ui: warning: tab '{g.name}' ({g.tab}) is left alone: {exc}. It holds {self.holds(ws, mine, g.tab)}", file=sys.stderr)
        base, n = f"{mine['scope']} lanes", 1
        while (base if n == 1 else f"{base} {n}") in [g.name for g in tabs]:
            n += 1
        g = self.new_tab(ws, mine, base if n == 1 else f"{base} {n}")
        return g.tab, g.empty[0], 0

    def notice(self, mine):
        """What an empty place is: a pane with a text, and with whose it is."""
        return ["--mod", "toast", "--props", json.dumps({"title": "Empty place", "body": "The next lane opens here", "lanes": mine})]

    def split(self, pane, way, mine):
        return self.made("pane.split", ("pane",), "--direction", way, "--pane", pane, *self.notice(mine))["pane"]

    def six(self, first, mine):
        """Divide an empty place into three columns of two. A split only halves, and a tab that is not on screen cannot be resized,
        so the thirds are made of 32nds (11, 11, 10): cut finer, then close what lies between, whose room goes to its left."""
        def cut(pane, halves):
            for right in halves:
                extra.append(self.split(pane, "right", mine))
                pane = extra[-1] if right else pane
            return self.split(pane, "right", mine)
        extra = [self.split(first, "right", mine)]
        third = cut(extra[0], [0, 1])
        second = cut(first, [1, 0, 1])
        for pane in extra:
            self.do("pane.close", "--pane", pane)
        return [x for pane in (first, second, third) for x in (pane, self.split(pane, "down", mine))]

    def new_tab(self, ws, mine, label):
        r = self.made("tab.new", ("tab", "pane"), "--name", label, "--space", ws, *self.notice(mine), "--focus", "false")
        try:
            self.six(r["pane"], mine)
            return self.checked(ws, mine, r["tab"])
        except Stop as exc:
            left = self.clear(ws, mine, r["tab"])
            raise Stop(f"no lanes tab could be made: {exc}. " + (f"Tab '{label}' ({r['tab']}) is still open: {left}" if left else "It was closed again"))

    def repair(self, ws, mine, g):
        """Six new places inside the tab, the lanes moved into them in their order, and what was there before closed. Downwards, so
        that the six always get a row of their own: beside others in a row their widths would be shares of those others too."""
        new = self.six(self.split(g.panes[-1][0], "down", mine), mine)
        for pane, place in zip(g.lanes, new):
            self.do("pane.swap", "--pane", pane, "--target", place)
        for pane in g.empty + new[:len(g.lanes)]:
            self.do("pane.close", "--pane", pane)
        return self.checked(ws, mine, g.tab, lambda now: now.lanes == g.lanes)

    def put(self, ws, mine, spot, lane, name):
        """Move a new lane, which the app shows somewhere in the tab, to its empty place, and see that it is there."""
        tab, place, nth = spot
        shown = lambda g: next((p for p, term in g.panes if term == self.own(lane)), None) if g else None
        pane = shown(self.settled(ws, mine, tab, shown))
        if not pane:
            raise Stop("the Herdr app did not show it in the lanes tab")
        self.do("pane.swap", "--pane", pane, "--target", place)
        self.do("pane.close", "--pane", place)
        self.checked(ws, mine, tab, lambda g: g.panes[nth] == (pane, self.own(lane)))
        try:
            self.do("pane.rename", "--pane", pane, "--name", name)
        except Stop as exc:
            print(f"herdr-ui: warning: {lane} keeps running without its title: {exc}", file=sys.stderr)

    def spare(self, lane, g):
        """An empty place beside a lane that is about to end, whose room it gets, and how to wait until it has it. None when the
        lane is in no whole grid."""
        up = g.get("labels") or {}
        if g["state"] == "live" and up.get("driver") and up.get("scope"):
            mine = {k: up[k] for k in ("driver", "scope")}
            for tab, pane in ((x.tab, p) for x in self.grids(None, mine) if x.whole for p, term in x.panes if term == self.own(lane)):
                return self.split(pane, "right", mine), lambda: self.settled(None, mine, tab, lambda g: g and g.whole and pane not in g.lanes)

    def clear(self, ws, mine, tab):
        """Close the empty places of a tab with nothing else in it; the last takes the tab along. What is left, "" for nothing."""
        try:
            for g in self.grids(ws, mine):
                if g.tab == self.own(tab) and not g.lanes:
                    for pane in g.empty:
                        self.do("pane.close", "--pane", pane)
                    self.settled(ws, mine, tab, lambda now: not now)
        except Stop as exc:
            return f"{exc}; it holds {self.holds(ws, mine, tab)}"
        return self.holds(ws, mine, tab)

    def holds(self, ws, mine, tab):
        """Every pane of a tab, whoever's it is, for a person to act on; "" once the tab is gone."""
        try:
            return " ".join(f"{p} ({c.get('terminal') or 'empty'})" for t, panes in self.layout(ws) if t["id"] == self.own(tab) for p, c in panes)
        except Stop as exc:
            return f"what nobody can say now ({exc})"

    def close_tabs(self, scope=None, workspace=None):
        """Close this driver's lanes tabs that hold nothing but empty places: [(name, how many lanes keep it, else "" or why it did
        not close)]. The app has dropped a tab by itself when its last terminal ended with no empty place beside it."""
        driver, _, space, scope = self.whose(scope, workspace)
        if not space:
            raise Stop("no space here shows this driver, so it has no lanes tabs")
        mine = {"driver": driver, "scope": scope}
        with slots().Lock():
            return [(g.name, len(g.lanes), "" if g.lanes else self.clear(space["id"], mine, g.tab)) for g in self.grids(space["id"], mine)]

    def start_in(self, pane, label, argv, folder=None):
        try:
            if pane in self.gates:          # open_lane() made it, in its folder
                self.launch(pane, "claude", ["claude", *argv])
                return self.ready(pane)
            self.empty(pane)
            self.deliver(pane, (f"cd {folder_word(folder)} && " if folder else "") + shlex.join(["claude", *argv]), lambda: self.front(pane)[1])
        except Stop as exc:
            return str(exc)
        return self.ready(pane)

    def ready(self, pane):
        for _ in range(180):
            st = (run_json(["hc", "get", pane]).get("status") or {})
            if st.get("app") == "claude-code" and st.get("state") in ("idle", "blocked"):
                return wait_ready(lambda: self.screen(pane))
            time.sleep(0.5)
        return "did not become ready in 90 s"

    def ask(self, pane, text, seconds):
        try:
            if not self.agent(self.get(pane)):
                return "no agent runs there"
        except Stop as exc:
            return str(exc)
        # Asked of a Claude that ready() has just seen, which is idle until its first turn.
        p = subprocess.run(["hc", "send", "--json", "--if", "idle", "--wait", "--timeout", str(seconds), pane, text], capture_output=True, text=True)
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


def try_post(nonce):
    """The terminal this runs in may speak as a driver: packet.py, here, sends one question in the form from before the cards to a receiver of this test's own."""
    got, card = [], f"pk-{nonce}"

    class Queue(BaseHTTPRequestHandler):
        def do_POST(self):
            got.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"]))).get("id")))
            self.send_response(201)
            self.end_headers()

        def log_message(self, *a):
            pass

    with tempfile.TemporaryDirectory() as box, HTTPServer(("127.0.0.1", 0), Queue) as srv:
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        for name, doc in ((card, {"id": card}), (card + ".state", {"status": "open"})):
            with open(os.path.join(box, name + ".json"), "w") as f:
                json.dump(doc, f)
        p = subprocess.run([sys.executable, os.path.join(HERE, "packet.py"), "flush", "--driver", "--outbox", box], capture_output=True, text=True,
                           timeout=30, env={**{k: v for k, v in os.environ.items() if k != "PACKET_OUTBOX"},     # flush would send that one's cards too
                                            "DECISION_QUEUE_URL": f"http://127.0.0.1:{srv.server_port}"})
        srv.shutdown()
    if got != [("/packets", card)]:
        raise Stop(f"this terminal's card did not reach the queue ({got}): {(p.stderr or p.stdout).strip()[:300]}")


def trial_log(nonce):
    return f"/tmp/herdr-ui-selftest-{nonce}.jsonl"


def drop_trials(ui, machines, nonce):
    """How many machines still have the selftest's own log."""
    bad = 0
    for m in machines:
        try:
            on_log(ui.ssh(m), "op_drop_trial", log=trial_log(nonce))
        except Stop as exc:
            bad += 1
            print(f"FAILED {m or 'local'}: {trial_log(nonce)} is still there: {exc}")
    return bad


def selftest_app(machines, nonce):
    """The driver's half, run inside a terminal of the app."""
    bad = 0
    try:
        try_post(nonce)
        print(f"SELFTEST ok local: {os.environ['HC_TERMINAL_ID']} sent a question from before the cards (packet.py) as a driver", flush=True)
    except (Stop, OSError, KeyError, subprocess.SubprocessError) as exc:
        bad += 1
        print(f"SELFTEST FAILED local: {exc}", flush=True)
    for m in machines:
        ui = use(pick(), m)
        ui.trial = trial_log(nonce)
        try:
            lane = try_lane(ui, nonce, lambda: ui.start(f"selftest-{nonce}", LANE, cwd="/tmp", labels={"selftest": nonce}, over=True))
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
            ui.trial = trial_log(nonce)
            try:
                r = run_json(ui.h + ["workspace", "create", "--cwd", "/tmp", "--label", f"selftest-{nonce}", "--no-focus"])
                ws, pane = r["workspace"]["workspace_id"], r["root_pane"]["pane_id"]
                ui.empty(pane)                      # its own workspace, not the lanes grid, so there is no slot to claim
                ui.record(pane, f"selftest-{nonce}", None, "/tmp")
                lane = try_lane(ui, nonce, lambda: ui.launch(pane, f"selftest-{nonce}", LANE, "/tmp"))
                print(f"ok {m or 'local'}: {lane} reported")
            except (Stop, KeyError) as exc:
                bad += 1
                print(f"FAILED {m or 'local'}: {exc}")
            finally:
                try:
                    if ws:
                        ui.close_space(ws)
                except Stop as exc:
                    bad += 1
                    print(f"FAILED {m or 'local'}: workspace {ws} is still open: {exc}")
        return min(bad + drop_trials(Tui(), machines, nonce), 1)
    ui, driver, out = App(), None, ""
    ui.trial = trial_log(nonce)
    try:
        driver = run_json(["hc", "run", "--json", "--bg", "--no-parent", "--name", f"selftest-driver-{nonce}", "--label", f"selftest={nonce}",
                           "--cwd", HERE, "--", "sh", "-c", shlex.join([sys.executable, os.path.abspath(__file__), "_selftest", nonce,
                                                                        ",".join(m or "local" for m in machines)]) + "; exec cat"])["address"]
        ui.wait(driver, output="SELFTEST-END", timeout=40 * len(machines) + 10)
        out = ui.read(driver)
    finally:
        # Found by this run's own label, so a driver that died half-way leaves nothing behind.
        rows = run_json(["hc", "ls", "--all", "--json", "--label", f"selftest={nonce}"])["terminals"]
        try:
            for t in sorted(rows, key=lambda t: t["address"] == driver):
                ui.close(t["address"], force=True)
        finally:
            logs = drop_trials(ui, [*machines, None], nonce)
    print("\n".join(x for x in out.splitlines() if x.startswith("SELFTEST ")) or "FAILED: the driver printed nothing")
    left = [t["address"] for t in rows if t["address"] != driver]
    if left:
        print(f"FAILED: closed for the driver, which had left them open: {' '.join(left)}")
    return 0 if "SELFTEST-END 0" in out and not left and not logs else 1


# ---------- command line -------------------------------------------------------------------

def begin_close_self(ui, scope, report):
    """Refuse now, where the driver can read why, or leave a process behind that waits for this turn to end."""
    me = ui.mine()
    why = ui.self_unfinished(me, scope, report)
    if why:
        raise Stop(f"{me} stays open: " + "; ".join(why))
    path = os.path.expanduser(f"~/.cache/lanes/close-self-{me.replace(':', '-')}.log")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as log:
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "--ui", ui.kind, "_close-self", "--scope", scope, "--report", report],
                         stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    print(f"{me} closes about 20 seconds after this turn ends, if nothing else begins in it. If it is still open then, {path} says why")
    return 0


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
    for flag in ("--cwd", "--scope", "--workspace"):
        s.add_argument(flag)
    s.add_argument("--over", action="store_true")
    s = sub.add_parser("close-tabs")
    s.add_argument("--scope")
    s.add_argument("--workspace")
    sub.add_parser("list")
    for name, extra in (("name", "label"), ("read", None), ("send", "text"), ("reply", "text"), ("wait", None), ("close", None), ("finished", None)):
        s = sub.add_parser(name)
        s.add_argument("lane")
        if extra:
            s.add_argument(extra)
        if name == "read":
            s.add_argument("--lines", type=int, default=200)
        if name == "wait":
            what = s.add_mutually_exclusive_group()
            what.add_argument("--output")
            what.add_argument("--regex")
            s.add_argument("--timeout", type=float, default=180)
        if name in ("close", "finished"):
            s.add_argument("--force", action="store_true")
            s.add_argument("--handback")
    for name in ("close-self", "_close-self"):
        s = sub.add_parser(name)
        s.add_argument("--scope", required=True)
        s.add_argument("--report", required=True)
    sub.add_parser("selftest").add_argument("--machines", default="local")
    cut = argv.index("--") if "start" in argv and "--" in argv else len(argv)    # the rest is the lane's own command
    a = ap.parse_args(argv[:cut])
    if a.cmd == "wait" and a.regex:
        try:
            re.compile(a.regex, re.M)
        except re.error as exc:
            ap.error(f"--regex {a.regex!r}: {exc}")
    try:
        if a.cmd == "selftest":
            return selftest([None if m == "local" else m for m in a.machines.split(",") if m], a.ui or "app")
        ui = use(a.ui or pick(), a.machine)
        if a.cmd == "start":
            cmd = argv[cut + 1:]
            if not cmd:
                ap.error("start needs a command after --")
            print(ui.start(a.name, cmd, a.cwd, a.scope, a.workspace, over=a.over))
            return 0
        if a.cmd == "list":
            for r in ui.list():
                print("\t".join((r["lane"], r["status"], r["name"], r["cwd"])))
            return 0
        if a.cmd == "_close-self":
            ui.close_self(a.scope, a.report)
            return 0
        if a.cmd == "close-self":
            return begin_close_self(ui, a.scope, os.path.abspath(os.path.expanduser(a.report)))
        if a.cmd == "close-tabs":
            if ui.kind != "app":
                raise Stop("the terminal version keeps its lanes tabs")
            rows = ui.close_tabs(a.scope, a.workspace)
            for name, lanes, left in rows:
                print(f"{'open' if lanes or left else 'closed'}\t{name}\t{f'it has {lanes} lanes' if lanes else left}")
            return 1 if any(left for _, _, left in rows) else 0
        if bool(TERMINAL.fullmatch(a.lane)) != (ui.kind == "app"):
            raise Stop(f"{a.lane} is not an address of {'the Herdr app' if ui.kind == 'app' else 'the terminal version'}")
        if a.cmd == "read":
            print(ui.read(a.lane, a.lines), end="")
        elif a.cmd == "wait":
            return 0 if ui.wait(a.lane, a.output, a.timeout, regex=a.regex) else 1
        elif a.cmd == "close":
            ui.close(a.lane, a.force, a.handback)
        elif a.cmd == "finished":
            why = ui.unfinished(a.lane, a.handback, a.force)
            print("\n".join(why) or f"{a.lane} may be closed", file=sys.stderr if why else sys.stdout)
            return 1 if why else 0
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
        return 4 if isinstance(exc, Full) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
