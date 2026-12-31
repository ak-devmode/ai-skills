"""Tests for scripts/herdr-ui.py (scope 13, plan 13.1 Task 1.3).

Approach: one fake program stands in for `herdr`, `hc` and `herdr-app` on PATH, keeps its terminals in a JSON file and logs
every call, so one table of steps runs through the command line against both. LanesSurvive holds the --outlive-parent rule,
Replies the routing of an answer, NoDirectCalls the rule that no other script names the programs. HOME is a throwaway folder.
"""
import ast
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
import unittest
import unittest.mock
import warnings

from _helpers import REPO, SCRIPTS, far_machine, load, run

UI = load("herdr-ui.py")
FAKE = "#!" + sys.executable + r''' -IS
# What each answers is copied from the real programs (herdr --skill, hc --help, and calls tried on throwaway terminals).
import fcntl, json, os, re, shlex, sys, time
me, a = os.path.basename(sys.argv[0]), sys.argv[1:]
path = os.environ["FAKE_STATE"]
def load():
    with open(path) as f: return json.load(f)
turn = open(path + ".lock", "w")            # one call at a time, as the real programs' servers take them
fcntl.flock(turn, fcntl.LOCK_EX)
st = load()
st["calls"].append([me] + a)
T, S, HOST = st["t"], st["s"], "ak-mba2025"
out, rc = {}, 0
def save():
    if st.get("lag"): st.setdefault("past", []).append([time.time(), json.loads(json.dumps(st["s"]))])
    with open(path, "w") as f: json.dump(st, f)
def seen():
    """The spaces as the layout shows them: as they were `lag` seconds ago."""
    old = [s for at, s in st.get("past", []) if at <= time.time() - st.get("lag", 0)]
    return S if not st.get("lag") else old[-1] if old else st["past"][0][1]
def done():
    save()
    turn.close()                                # and the next one's turn begins
    print(out if isinstance(out, str) else json.dumps({"result": out} if me == "herdr" else out), end="")
    sys.exit(rc)
def fail(code, kind, text):
    global rc, out
    rc, out = code, {} if me == "herdr" else ""
    if me == "herdr": print(text, file=sys.stderr)
    elif me == "hc": print(json.dumps({"error": {"kind": kind, "message": text}}), file=sys.stderr)
    else: out = {"error": text}
    done()
def new(**more):
    return dict({"name": "", "cwd": "/x", "state": "live", "status": None, "agent": None, "prog": "", "screen": "", "ran": [], "got": [],
                 "labels": {}, "meta": {}, "agent_name": None, "ws": "w1", "tab": "w1:t1"}, **more)
def number():
    st["n"] += 1
    return st["n"]
def shell(t, line):
    """A shell runs the line: a cd that fails stops what follows it."""
    t["ran"].append(line)
    m = re.match(r"cd (\S+) && (.*)", line, re.S)
    if m:
        d = os.path.expanduser(m[1].strip("'"))
        if not os.path.isdir(d):
            t["screen"] += "cd: no such file or directory: " + d + "\n"
            return
        t["cwd"], line = d, m[2]
    if line.startswith("echo "): t["screen"] += line[5:].replace('"', "") + "\n"
    elif line.split()[:1] == ["claude"]: claude(t)
    else: t["prog"] = line
def claude(t):
    t.update(agent="claude", status="idle", prog="claude")
    t["screen"] += "\n\u276f \n"
def launch(t, argv):
    """The gate starts it, and says so in a label, or why it could not."""
    if argv[0] == "env": argv = [x for x in argv[1:] if "=" not in x]
    if not st["mum"]: t["labels"]["started"] = "no: nosuch: No such file or directory" if argv[0] == "nosuch" else "yes"
    if argv[0] == "claude": claude(t)
    elif argv[0] in ("true", "nosuch"): ended(t, {"true": 0, "nosuch": 127}[argv[0]])
    elif argv[:2] == ["sh", "-c"] and argv[2].startswith("exit "): ended(t, int(argv[2][5:]))
    else: t["prog"] = " ".join(argv)
def ended(t, code=None):
    """A program that ends takes its pane along; what it was stays readable."""
    t.update(state="finished", prog="", exit_code=code)
    for x in [x for x in T if T[x] is t]: gone(lambda c: c.get("terminal") == x)
def typed(t, text):
    if t.get("gate"):                           # sh -c GATE <word> argv...: that word starts the command, or one that comes behind it
        if st["deaf"]: return
        word, *argv = t.pop("gate")
        if text != word and not text.startswith(word + " "): return ended(t, 126)
        return launch(t, argv if text == word else shlex.split(text[len(word) + 1:]))
    t["screen"] += text + "\n"
    if t["agent"]:
        t["got"].append(text)
        t["screen"] += "\n\u276f \n"
    elif t["prog"]: t["screen"] += "LANE-REPORT " + text + "\n"
    else: shell(t, text)
def front(t):
    """The process in front: the shell, or what it runs. No real process has that number, so nothing can be ended by it."""
    if not t["prog"]: return {"pid": 1, "name": "zsh", "argv": ["-zsh"]}
    return {"pid": 99999999, "name": t["prog"].split()[0], "argv": ["sh", "-c", t["held"]] if t.get("gate") else t["prog"].split()}
def opt(k, d=None):
    return a[a.index(k) + 1] if k in a else d
# How the app divides a tab: a split in a row halves the pane's weight, and a pane that goes leaves its weight to its left neighbour.
def block(p, content): return {"type": "block", "id": p, "content": content, "size": {"weight": 1}}
def above(n, p):
    """The container of a pane, below n."""
    for c in n.get("children", []):
        got = n if c.get("id") == p else above(c, p)
        if got: return got
def split(t, p, way, new, content):
    kind, up = {"right": "row", "down": "column"}[way], above(t["root"], p)
    at = next(c for c in up["children"] if c.get("id") == p) if up else t["root"]
    if not up or up["type"] != kind:
        inner, size = dict(at, size={"weight": 1}), at["size"]
        at.clear()
        at.update(type=kind, children=[inner], size=size)
        up, at = at, inner
    half = at["size"]["weight"] / 2
    at["size"] = {"weight": half}
    up["children"].insert(up["children"].index(at) + 1, dict(block(new, content), size={"weight": half}))
def blocks(n): return [n] if n["type"] == "block" else [b for c in n["children"] for b in blocks(c)]
def gone(which):
    """Panes go, by what they show; the last of a tab takes the tab along."""
    for s in S.values():
        for k, t in list(s.get("tabs", {}).items()):
            for b in [b for b in blocks(t["root"]) if which(b["content"])] if t.get("root") else []:
                p = b["id"]
                t["terminals"] = [y for y in t["terminals"] if y["pane"] != p]
                up = above(t["root"], p)
                if not up:
                    del s["tabs"][k]
                    break
                i = next(i for i, c in enumerate(up["children"]) if c.get("id") == p)
                off = up["children"].pop(i)
                up["children"][max(i - 1, 0)]["size"]["weight"] += off["size"]["weight"]
                if len(up["children"]) == 1:
                    only, size = up["children"][0], up["size"]
                    up.clear()
                    up.update(only, size=size)
def where(p):
    """(space, tab, block) of a pane."""
    for s, v in S.items():
        for k, t in v["tabs"].items():
            for b in blocks(t["root"]) if t.get("root") else []:
                if b["id"] == p: return s, k, b
    fail(1, "", "no pane " + str(p))

if me == "herdr":
    if a[:1] == ["--machine"]:
        a = a[2:]
    pane = lambda p: {"pane_id": p, "tab_id": T[p]["tab"], "workspace_id": T[p]["ws"], "terminal_id": "term_" + p, "label": T[p]["name"], "cwd": T[p]["cwd"],
                      "foreground_cwd": T[p].get("now") or T[p]["cwd"], "agent_session": {"value": "s-" + p}, "revision": T[p].get("turn", 0),
                      "agent": T[p]["agent"], "agent_status": T[p]["status"] or "unknown"}
    agent = lambda p: dict(pane(p), **({"name": T[p]["agent_name"]} if T[p]["agent_name"] else {}))
    two, p = a[:2], a[2] if len(a) > 2 else ""
    p = st["moved"].get(p, p)                   # a moved pane still answers to its old id
    if two == ["machine", "list"]: out = json.dumps(st["machines"])       # a bare list, unlike every other answer
    elif two == ["workspace", "list"]: out = {"workspaces": [{"workspace_id": k, "label": v["name"]} for k, v in S.items()]}
    elif two == ["workspace", "create"]:
        w = "w%d" % number()
        S[w] = {"name": opt("--label")}
        T[w + ":p1"] = new(cwd=opt("--cwd"), ws=w, tab=w + ":t1")
        out = {"workspace": {"workspace_id": w}, "tab": {"tab_id": w + ":t1"}, "root_pane": pane(w + ":p1")}
    elif two == ["workspace", "close"]:
        if st["stuck"] or p not in S: fail(1, "", "workspace_not_closed")
        del S[p]
    elif two == ["tab", "list"]: out = {"tabs": [{"tab_id": "w1:t1", "workspace_id": "w1", "label": st["lanes"]}]}
    elif two == ["tab", "rename"]: pass
    elif two == ["pane", "list"]: out = {"panes": [pane(x) for x in T if ":" in x]}
    elif two == ["pane", "process-info"]: out = {"process_info": {"shell_pid": 1, "foreground_processes": [front(T[opt("--pane")])]}}
    elif two == ["pane", "layout"]: out = {"layout": {"panes": [{"pane_id": x, "rect": {"x": 0, "y": 0, "width": 9, "height": 9}} for x in T]}}
    elif two == ["agent", "start"]:
        extra = [x for x in a[3:a.index("--")] if x.startswith("--") and x not in ("--kind", "--pane", "--timeout")]
        if extra: fail(2, "", "unknown option " + extra[0])
        t = T[opt("--pane")]
        if t["agent"] or t["prog"]: fail(1, "", "pane is not at a shell prompt")
        claude(t)
        t["agent_name"] = p
    elif p not in T: fail(1, "", '{"error":{"code":"pane_not_found","message":"no such pane"},"id":"cli:pane:get"}')
    elif two == ["pane", "get"]: out = {"pane": pane(p)}
    elif two == ["agent", "get"]:
        if not T[p]["agent"]: fail(1, "", "agent_not_found")
        out = {"agent": agent(p)}
    elif two == ["pane", "read"]: out = T[p]["screen"]
    elif two == ["pane", "split"]:
        x = "%s:p%d" % (T[p]["ws"], number())
        T[x] = new(cwd=opt("--cwd"), ws=T[p]["ws"], tab=T[p]["tab"])
        out = {"pane": pane(x)}
    elif two == ["pane", "rename"]: T[p]["name"] = "" if a[3] == "--clear" else a[3]
    elif two == ["pane", "report-metadata"]:
        if "--clear-display-agent" in a: T[p]["meta"].pop(opt("--source"), None)
        else: T[p]["meta"][opt("--source")] = opt("--display-agent")
    elif two == ["pane", "run"]: typed(T[p], a[3])
    elif two == ["agent", "prompt"]:
        if st["dies"]: T[p].update(agent=None, status=None, prog="")        # it looks at the process in front as it types
        if not T[p]["agent"]: fail(1, "", '{"error":{"code":"agent_not_found","message":"agent target not found"}}')
        if T[p]["status"] == "blocked": fail(1, "", '{"error":{"code":"agent_blocked","message":"agent is blocked"}}')
        typed(T[p], a[3])
    else: fail(2, "", "unknown command " + " ".join(two))
elif me == "hc":
    a = [x for x in a[:a.index("--")] if x != "--json"] + a[a.index("--"):] if "--" in a else [x for x in a if x != "--json"]
    def find(word):
        """An address, this machine's name before it or not, else a terminal's name."""
        host, _, t = word.rpartition("/")
        if host.lower() == HOST: word = t
        return word if word in T else next((k for k, v in T.items() if v["name"] == word), None)
    def row(t):
        x = T[t]
        r = {"address": t, "cwd": x["cwd"], "state": x["state"], "agent": x["prog"].split(" ")[0] or "zsh", "turn": x.get("turn", 0)}
        if x["name"]: r["name"] = x["name"]
        return r
    status = lambda x: {"app": "claude-code" if x["agent"] == "claude" else x["agent"], "state": x["status"]} if x["agent"] else None
    if a[0] == "ls":
        words = [y.split("=", 1) for x, y in zip(a, a[1:]) if x == "--label"]
        out = {"terminals": [dict(row(x), **({"status": T[x]["status"]} if T[x]["agent"] else {})) for x in T
                             if (T[x]["state"] == "live" or "--all" in a) and all(T[x]["labels"].get(k) == v for k, v in words)]}
    elif a[0] == "connect":
        json.loads(sys.stdin.readline())
        out = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"value": {"spaces": [{"id": s, "tabs": [
            {"id": k, "name": t["name"], "root": t["root"]} for k, t in v["tabs"].items() if t.get("root")]} for s, v in seen().items()]}}}) + "\n"
    elif a[0] == "machine": out = {"machines": st["machines"]}
    elif a[0] == "run":
        far = opt("--on") + "/" if "--on" in a else ""
        t = far + ("t%d" % number() if far in st["runs"] else "t9")
        st["runs"].append(far)
        prog = a[a.index("--") + 1:]
        T[t] = new(name=opt("--name", ""), cwd=opt("--cwd"), parent=os.environ.get("HC_TERMINAL_ID"),
                   labels=dict(a[i + 1].split("=", 1) for i in range(a.index("--")) if a[i] == "--label"))
        if prog[:2] == ["sh", "-c"] and "read -r go" in prog[2]: T[t].update(prog="sh", gate=prog[3:], held=prog[2])
        else: launch(T[t], prog)
        k = S.get(T[t]["labels"].get("herdr.space"), {"tabs": {}})["tabs"].get(T[t]["labels"].get("herdr.tab"))
        if k and not st["blind"]:                # the window takes it in: a pane beside the last one, wherever that is
            split(k, blocks(k["root"])[-1]["id"], "down", "adopt:p:" + t, {"terminal": t})
            k["terminals"].append({"terminal": t, "pane": "adopt:p:" + t, "app": None, "status": None})
        out = row(t)
    else:
        t = find(a[-2] if a[0] == "send" else a[1])
        if not t: fail(3, "not_found", "no terminal")
        x = T[t]
        if a[0] == "send":
            if st["dies"]: x.update(agent=None, status=None, prog="")
            if x.get("draft"):                      # held by a person's draft, during which the terminal may change
                x.update(x.pop("draft"))
                save()
                fcntl.flock(turn, fcntl.LOCK_UN)
                time.sleep(st["hold"])
                fcntl.flock(turn, fcntl.LOCK_EX)
                st = load()
                T, x = st["t"], st["t"][t]
            if x["state"] != "live": fail(11, "finished", t + " has finished")
            word = x["status"] if x["agent"] else None
            if word == "blocked" and "--force" not in a: fail(9, "blocked", t + " is blocked (waiting)")
            if "--if" in a and word != opt("--if"): fail(10, "status_mismatch", "%s is %s, not %s" % (t, word or "silent", opt("--if")))
            if st["late"]: x.update(agent=None, status=None, prog="")          # it has ended, and the app has not noticed yet
            typed(x, a[-1])
            save()
            fcntl.flock(turn, fcntl.LOCK_UN)
            time.sleep(st["linger"])                # having typed, it stays to see whether a turn starts
            fcntl.flock(turn, fcntl.LOCK_EX)
            st = load()
            out = {"started": None if word is None else word == "working", "status": word, "turn": 0}
        elif a[0] == "get": out = dict({k: v for k, v in row(t).items() if k != "state" or not st["nostate"]}, status=status(x), **({} if st["mute"] else {"labels": x["labels"], "parent": x.get("parent")}), pid=1, exit_code=x.get("exit_code"),
                                          foreground=dict(front(x if time.time() > st["behind"] else {"prog": ""}), cwd=x.get("now") or x["cwd"]))   # what is in front shows late
        elif a[0] == "read": out = x["screen"]
        elif a[0] == "label":
            if st["nolabel"] and any(y.startswith(st["nolabel"] + "=") for y in a[2:]): fail(1, "label", "label refused")
            x["labels"].update(y.split("=", 1) for y in a[2:])
        elif a[0] == "kill":
            if st["immortal"]: fail(1, "kill", "it does not end")
            ended(x)
        elif a[0] == "rm":
            if x["state"] == "live": fail(1, "live", "still running")
            gone(lambda c: c.get("terminal") == t)
            T.pop(t, None)
        else: fail(2, "usage", "unknown command " + a[0])
else:
    def term(cwd):
        t = "t%d" % number()
        T[t] = new(cwd=cwd)
        return t
    def show(sp, tab, cwd, beside=None):
        t, p = term(cwd), "pn%d" % number()
        k = S[sp]["tabs"][tab]
        if beside: split(k, beside, opt("--direction"), p, {"terminal": t})
        elif k.get("root"): split(k, blocks(k["root"])[-1]["id"], "down", p, {"terminal": t})
        else: k["root"] = block(p, {"terminal": t})
        S[sp]["tabs"][tab]["terminals"].append({"terminal": t, "pane": p, "app": None, "status": None})
        return t, p
    def tab(sp, name, cwd):
        k = "tb%d" % number()
        S[sp]["tabs"][k] = {"name": name, "terminals": []}
        return k, show(sp, k, cwd)[0]
    def space(name, cwd):
        k = "sp%d" % number()
        S[k] = {"name": name, "folder": cwd, "tabs": {}}
        return (k,) + tab(k, "1", cwd)
    if a[0] == "ls" and st["window"]:            # [exit code, stdout, stderr] in its place
        rc, out, err = st["window"]
        print(err, end="", file=sys.stderr)
    elif a[0] == "ls":
        out = {"spaces": [dict(v, id=k, machine=None, tabs=[dict(x, id=i) for i, x in v["tabs"].items()]) for k, v in S.items()]}
    elif a[1] == "space.new":
        if st["busy"]: space("someone else's", "/theirs")       # other sessions open things in the same moment
        out = dict(zip(("space", "tab", "terminal"), space(opt("--name"), opt("--folder"))))
        if st["busy"]: space("someone else's", "/theirs")
    elif a[1] == "space.close":
        if st["stuck"] or opt("--id") not in S or opt("--confirmed") != "true": fail(1, "", "no space")
        del S[opt("--id")]
        out = {"ok": True}
    elif a[1] == st["breaks"] and not st.update(skip=st["skip"] - 1) and st["skip"] < 0: fail(1, "", a[1] + " refused")
    elif a[1] == st.get("noop"): out = {"ok": True}         # it says yes and does nothing
    elif a[1] == "tab.new" and opt("--mod"):
        k, p = "tb%d" % number(), "pn%d" % number()
        S[opt("--space")]["tabs"][k] = {"name": opt("--name"), "terminals": [], "root": block(p, {"mod": st.get("othermod") or opt("--mod"), "props": json.loads(opt("--props"))})}
        out = {"space": opt("--space"), "tab": k, "pane": p}
    elif a[1] == "tab.new":
        if st["busy"]: tab(opt("--space"), "someone else's", "/theirs")
        out = dict(zip(("tab", "terminal"), tab(opt("--space"), opt("--name"), opt("--folder"))), space=opt("--space"))
        if st["busy"]: tab(opt("--space"), "someone else's", "/theirs")
    elif a[1] == "tab.move":                    # 1 = first
        s = next(s for s in S.values() if opt("--id") in s["tabs"])
        ids = [k for k in s["tabs"] if k != opt("--id")]
        ids.insert(int(opt("--index")) - 1, opt("--id"))
        s["tabs"] = {k: s["tabs"][k] for k in ids}
        out = {"ok": True}
    elif a[1] == "tab.close":
        for s in S.values(): s["tabs"].pop(opt("--id"), None)
        out = {"ok": True}
    elif a[1] == "pane.split":
        sp, k, _ = where(opt("--pane"))
        if opt("--mod"):
            out = {"pane": "pn%d" % number()}
            split(S[sp]["tabs"][k], opt("--pane"), opt("--direction"), out["pane"], {"mod": opt("--mod"), "props": json.loads(opt("--props"))})
            done()
        if st["busy"]: show(sp, k, "/theirs")
        t, p = show(sp, k, "/x", opt("--pane"))
        if opt("--argv"): T[t]["prog"] = " ".join(json.loads(opt("--argv")))
        out = {"pane": p, "terminal": t}
        if st["busy"]: show(sp, k, "/theirs")
    elif a[1] == "pane.close":
        _, _, b = where(opt("--pane"))
        t = b["content"].get("terminal")
        gone(lambda c: c is b["content"])
        T.pop(t, None)
        out = {"ok": True}
    elif a[1] == "pane.swap":
        (_, k, b), (_, other, c) = where(opt("--pane")), where(opt("--target"))
        if k != other: fail(1, "", "not in one tab")
        for x in ("id", "content"): b[x], c[x] = c[x], b[x]
        out = {"ok": True}
    elif a[1] == "pane.rename": st["shown"][opt("--pane")] = opt("--name")
    else: fail(1, "", "unknown command " + a[1])
done()
'''
def in_process(cmd, timeout=60, text=None, real=UI.sh, code=compile(FAKE, "fake", "exec")):
    """UI.sh with the fake run right here: a grid takes dozens of calls, and a process for each made its tests take minutes."""
    if cmd[0] not in ("hc", "herdr-app"):
        return real(cmd, timeout, text)
    out, err, rc = io.StringIO(), io.StringIO(), 0
    space = {"__name__": "fake"}
    with warnings.catch_warnings(), unittest.mock.patch.multiple(sys, argv=list(cmd), stdin=io.StringIO(text or ""), stdout=out, stderr=err):
        warnings.simplefilter("ignore")
        try:
            exec(code, space)
        except SystemExit as exc:
            rc = exc.code or 0
        finally:
            if "turn" in space:         # left open, it warns at any later moment, into the output of another call
                space["turn"].close()
    return rc, out.getvalue(), err.getvalue()


OWN = {"tui": {"HERDR_ENV": "1", "HERDR_PANE_ID": "w1:p1", "HERDR_WORKSPACE_ID": "w1"}, "app": {"HC_TERMINAL_ID": "t1"}}


class Base(unittest.TestCase):
    MECHANICS = True        # how a terminal is ended, once it may be: test_close_check.py has whether it may

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.state = os.path.join(self.tmp, "state.json")
        for name in ("herdr", "hc", "herdr-app", "hostname"):
            with open(os.path.join(self.tmp, name), "w") as f:
                f.write(FAKE if name != "hostname" else "#!/bin/sh\necho ak-mba2025\n")       # wherever this runs, homelab2026 included
            os.chmod(f.name, 0o755)
        host = unittest.mock.patch.object(UI.socket, "gethostname", return_value="ak-mba2025.local")
        pin = Path(self.tmp, "pin", "sitecustomize.py")      # the same name for the scripts a test starts: Python reads this file first
        pin.parent.mkdir()
        pin.write_text('import socket\nsocket.gethostname = lambda: "ak-mba2025.local"\n')
        path = unittest.mock.patch.dict(os.environ, PATH=os.pathsep.join([self.tmp, os.environ["PATH"]]), PYTHONPATH=str(pin.parent))
        for p in (host, path) + ((unittest.mock.patch.object(UI.Ui, "unfinished", lambda *a, **k: []),) if self.MECHANICS else ()):
            p.start()
            self.addCleanup(p.stop)

    def world(self, kind):
        """A fresh fake: the caller's own terminal and, in the terminal version, one empty slot of the grid beside it."""
        Path(self.tmp, ".config/herdr/slots.json").unlink(missing_ok=True)
        row = lambda: {"name": "", "cwd": "/x", "state": "live", "status": None, "agent": None, "prog": "", "screen": "", "ran": [], "got": [],
                       "labels": {}, "meta": {}, "agent_name": None, "ws": "w1", "tab": "w1:t1"}
        with open(self.state, "w") as f:
            json.dump({"calls": [], "n": 20, "busy": False, "stuck": False, "dies": False, "behind": 0, "late": False, "linger": 0, "hold": 0, "moved": {}, "shown": {}, "lanes": "x lanes", "mute": False, "nostate": False, "nolabel": "",
                       "runs": [], "deaf": False, "mum": False, "blind": False, "immortal": False, "breaks": "", "skip": 0, "window": None,
                       "machines": [{"id": "m1", "label": "box", "name": "box", "target": "box", "state": "connected"}], "s": {"w1": {"name": "x"}} if kind == "tui" else {},
                       "t": {"w1:p1": {**row(), "prog": "claude", "agent": "claude", "status": "idle"}, "w1:p2": row()} if kind == "tui" else {"t1": row()}}, f)
        base = {k: v for k, v in os.environ.items() if not k.startswith(("HERDR_", "HC_"))}
        return {**base, **OWN[kind], "HOME": self.tmp, "FAKE_STATE": self.state, "PATH": os.pathsep.join([self.tmp, os.path.join(self.tmp, "box-bin"), os.environ["PATH"]])}

    def queue(self):
        from fake_store import FakeStore
        q = FakeStore()
        self.addCleanup(q.stop)
        return q

    def driver(self, env, scope):
        """The caller's own terminal drives `scope`; what a lane must have done to be closed goes to done()."""
        p = run("dispatch-log.py", "--scope", scope, "--task", "driver", "--status", "driver", "--pane", env.get("HERDR_PANE_ID") or env["HC_TERMINAL_ID"],
                env={**env, "CLAUDE_CODE_SESSION_ID": "sess-driver"})
        self.assertEqual(p.returncode, 0, p.stderr)
        return {**env, "CLAUDE_CODE_SESSION_ID": "sess-driver", "DECISION_QUEUE_URL": self.queue().url}

    def done(self, scope, task, home=""):
        for path, text in ((f".cache/lanes/{scope}/{task}.done", "exit=0 fine\n"), (f".cache/lane-briefs/{scope}/handback-{task}.md", "# Hand-back\n")):
            f = Path(self.tmp, home, path)
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(text)
            os.utime(f, (time.time() + 2,) * 2)         # a real lane takes longer than the second it was started in

    def calls(self, program=None):
        with open(self.state) as f:
            return [c for c in json.load(f)["calls"] if program in (None, c[0])]

    def now(self, lane=None):
        """The fake's state, or one terminal of it."""
        with open(self.state) as f:
            st = json.load(f)
        return st["t"][lane] if lane else st

    def put(self, lane=None, **more):
        st = self.now()
        (st["t"][lane] if lane else st).update(more)
        with open(self.state, "w") as f:
            json.dump(st, f)

    def ui(self, env, *args, rc=0):
        """One command line of the adapter, in this process: the fakes are the only programs started."""
        out, err = io.StringIO(), io.StringIO()
        with unittest.mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                got = UI.main(list(args))
            except SystemExit as exc:          # argparse
                got = exc.code
        self.warned = err.getvalue()
        self.assertEqual(got, rc, out.getvalue() + err.getvalue())
        return (out if rc == 0 else err).getvalue().strip()


class BothPrograms(Base):
    def lane(self, kind, env, *argv):
        return self.ui(env, "start", "fix-a", "--scope", "9", "--cwd", self.tmp, "--", *argv)

    def test_the_same_steps_in_both(self):
        for kind, other in (("tui", "hc"), ("app", "herdr")):
            for argv in (["cat"], ["claude", "--model", "x"]):
                with self.subTest(kind=kind, argv=argv):
                    env = self.driver(self.world(kind), "9") if kind == "tui" else self.world(kind)      # its close is another process
                    self.put(lanes="9 lanes")
                    lane = self.lane(kind, env, *argv)
                    self.done("9", "fix-a")
                    self.assertEqual(lane, {"tui": "w1:p2", "app": "t9"}[kind])
                    names = lambda: {r.split("\t")[0]: r.split("\t")[2] for r in self.ui(env, "list").splitlines()}
                    self.assertEqual(names()[lane], "fix-a")
                    self.ui(env, "name", lane, "fix-b")
                    self.assertEqual(names()[lane], "fix-b")
                    self.ui(env, "send", lane, "hello")
                    says = "hello" if argv[0] == "claude" else "LANE-REPORT hello"
                    self.assertIn(says, self.ui(env, "read", lane))
                    self.ui(env, "wait", lane, "--output", says, "--timeout", "5")
                    self.ui(env, "wait", lane, "--output", "never", "--timeout", "0", rc=1)
                    self.ui(env, "wait", lane, "--output", "[helo]+", "--timeout", "0", rc=1)      # text, not a pattern
                    self.ui(env, "wait", lane, "--regex", "^nope|[helo]{5}", "--timeout", "5")
                    self.assertIn("--regex", self.ui(env, "wait", lane, "--regex", "[", rc=2))
                    if kind == "tui":
                        self.put(lane, agent=None, status=None, prog="")       # it has ended; ending one is test_herdr_slot's
                    self.ui(env, "close", lane, *["--force"] * (argv == ["cat"] and kind == "app"))
                    self.assertFalse(names().get(lane))
                    if kind == "tui":
                        self.assertEqual(self.now(lane)["meta"], {}, "no name of the last lane stays on the freed pane")
                    count = (["hc", "ls", "--json", "--label", "lane=1"], ["herdr", "tab", "list"], ["herdr", "pane", "list"])     # the limit is for both
                    self.assertFalse([c for c in self.calls(other) if c not in count], "only the program the environment names is run")

    def test_refuses_when_the_environment_does_not_say(self):
        env = self.world("app")
        self.assertIn("both", self.ui({**env, **OWN["tui"]}, "list", rc=3))
        self.assertIn("neither", self.ui({k: v for k, v in env.items() if k != "HC_TERMINAL_ID"}, "list", rc=3))
        self.assertFalse(self.calls())
        self.ui({**env, **OWN["tui"]}, "--ui", "app", "list")

    def test_refuses_an_address_of_the_other_program(self):
        for kind, wrong in (("tui", "t9"), ("app", "w1:p2")):
            self.assertIn("not an address", self.ui(self.world(kind), "read", wrong, rc=1))

    def test_a_missing_lane_is_an_error(self):
        for kind, gone in (("tui", "w9:p9"), ("app", "t8")):
            for step in (["read", gone], ["send", gone, "x"], ["wait", gone], ["close", gone]):
                with self.subTest(kind=kind, step=step):
                    self.ui(self.world(kind), *step, rc=1)

    def test_never_closes_itself(self):
        for kind, own in (("tui", "w1:p1"), ("app", "t1")):
            self.assertIn("own", self.ui(self.world(kind), "close", own, "--force", rc=1))

    def test_other_machine(self):
        far_machine(self.tmp)
        env = self.world("app")
        self.assertEqual(self.ui(env, "--machine", "box", "start", "a", "--cwd", "/x", "--", "cat"), "box/t9")
        self.ui(env, "--machine", "box", "send", "t9", "hi")
        self.assertEqual(self.calls("hc")[-1][-2:], ["box/t9", "hi"])
        env = self.world("tui")
        self.ui(env, "--machine", "box", "read", "w1:p2")
        self.assertEqual(self.calls("herdr")[-1][:5], ["herdr", "--machine", "box", "pane", "read"])

    def test_terminal_passes_everything_through(self):
        env = self.world("tui")
        p = run("herdr-ui.py", "terminal", "--machine", "box", "pane", "get", "nope", env=env)
        self.assertEqual((p.returncode, p.stdout.strip()), (1, '{"result": {}}'))
        self.assertIn("no such pane", p.stderr)
        self.assertEqual(self.calls(), [["herdr", "--machine", "box", "pane", "get", "nope"]])


def git(folder, *args):
    subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@example.com", *args], check=True, capture_output=True)


class World(Base):
    MECHANICS = False

    def setUp(self):
        super().setUp()
        for name, value in (("APP_LAG", 0.02), ("LAUNCH_WAIT", 1), ("sh", in_process)):
            p = unittest.mock.patch.object(UI, name, value)
            p.start()
            self.addCleanup(p.stop)

    def finished(self, kind, scope="9", **start):
        """(env, lane): a lane of this driver with everything done, in a repo of its own with nothing uncommitted."""
        for old in (".config/herdr/concurrency-log.jsonl",):
            Path(self.tmp, old).unlink(missing_ok=True)
        env = self.world(kind)
        self.put(lanes=f"{scope} lanes")
        self.repo = Path(self.tmp, "repo-" + os.urandom(4).hex())
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "x")
        self.store = self.queue()
        env = {**env, "CLAUDE_CODE_SESSION_ID": "sess-driver", "DECISION_QUEUE_URL": self.store.url}
        if kind == "tui":
            self.assertEqual(run("dispatch-log.py", "--scope", scope, "--task", "driver", "--status", "driver", "--pane", "w1:p1", env=env).returncode, 0)
        lane = self.ui(env, "start", "fix-a", "--scope", scope, "--cwd", str(self.repo), "--", "claude")
        self.done(scope, "fix-a")
        self.put(lane, status="idle", cwd=str(self.repo))
        return env, lane

    def refused(self, env, lane, reason, *args):
        """`finished` and `close` both refuse for `reason`, and the terminal and its record stay."""
        self.assertIn(reason, self.ui(env, "finished", lane, *args, rc=1))
        self.assertIn(reason, self.ui(env, "close", lane, *args, rc=1))
        t = self.now()["t"]
        self.assertTrue(lane in t and t[lane]["state"] == "live" and t[lane]["agent"] == "claude", "it still runs")
        self.assertEqual(json.loads(Path(self.tmp, ".config/herdr/concurrency-log.jsonl").read_text().splitlines()[-1])["status"], "dispatched")

    def card(self, **more):
        c = {"id": "c-1", "scope": "docs/77", "phase": None, "state": "open", "owner": "far/t77", "decision": None, "answer": None, "said": None,
             "waits": [], "ruling": None, "reads": [], "delivery": None, "delivery_turn": None, "content": {"asked_by": "far/t77"}, **more}
        self.store.cards[c["id"]] = c


class CloseFinished(World):
    """Task 3.9's acceptance: a finished lane closes; one with uncommitted work, an open card or an undelivered answer does not."""

    def test_a_finished_lane_closes(self):
        for kind in ("app", "tui"):
            with self.subTest(kind=kind):
                env, lane = self.finished(kind)
                self.assertIn("may be closed", self.ui(env, "finished", lane))
                if kind == "app":
                    self.ui(env, "close", lane)
                    self.assertNotIn(lane, self.now()["t"])
                else:                                  # ending its program needs a real one: test_herdr_slot has that
                    self.put(lane, agent=None, status=None, prog="")
                    self.ui(env, "close", lane)
                    self.assertIn(lane, self.now()["t"], "its place stays")

    def test_one_that_would_leave_something_behind_does_not(self):
        def answer(lane):
            f = Path(self.tmp, ".local/state/decision-queue/unshown/1.json")
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps({"by": "ak-mba2025/" + lane}))
        for kind in ("app", "tui"):
            for act, reason in ((lambda lane: (self.repo / "new.txt").write_text("x"), "uncommitted work"),
                                (lambda lane: self.card(owner="ak-mba2025/" + lane), "card c-1 is open"), (answer, "not been shown")):
                with self.subTest(kind=kind, reason=reason):
                    env, lane = self.finished(kind)
                    act(lane)
                    self.refused(env, lane, reason, "--force")
            Path(self.tmp, ".local/state/decision-queue/unshown/1.json").unlink()


class Grid(Base):
    """The app's lanes grid: three columns of two in tabs of the driver's space, never in the driver's own tab."""

    def setUp(self):
        super().setUp()
        for name, value in (("APP_LAG", 0.02), ("LAUNCH_WAIT", 1), ("sh", in_process)):       # the fake shows at once what is in front
            lag = unittest.mock.patch.object(UI, name, value, create=True)
            lag.start()
            self.addCleanup(lag.stop)

    def cockpit(self, **state):
        """The caller's terminal in the first tab of a space."""
        env = self.world("app")
        self.put(s={"sp1": {"name": "cockpit", "folder": "/x", "tabs": {"tb1": {
            "name": "1", "root": {"type": "block", "id": "pn1", "content": {"terminal": "t1"}, "size": {"weight": 1}},
            "terminals": [{"terminal": "t1", "pane": "pn1", "app": None, "status": None}]}}}}, **state)
        return env

    def lane(self, env, name, *more, rc=0, argv=("sleep", "9")):
        return self.ui(env, "start", name, "--scope", "13", "--cwd", self.tmp, *more, "--", *argv, rc=rc)

    def hc(self, env, *args):
        subprocess.run([os.path.join(self.tmp, "hc"), *args], env=env, check=True, capture_output=True)

    def tree(self, name, change=None):
        """The root of a tab; `change` may alter it."""
        s = self.now()["s"]
        t = next(t for t in s["sp1"]["tabs"].values() if t["name"] == name)
        if change:
            change(t)
            self.put(s=s)
        return t["root"]

    def tabs(self):
        """{tab: what its places show, column by column}: a terminal, or None for an empty place."""
        leaves = lambda n: [n["content"].get("terminal")] if n["type"] == "block" else [x for c in n["children"] for x in leaves(c)]
        return {t["name"]: leaves(t["root"]) for t in self.now()["s"]["sp1"]["tabs"].values()}

    def shape(self, name):
        """The tab's columns as (share of the width, shares of the height)."""
        root = self.tree(name)
        while len(root["children"]) == 1:
            root = root["children"][0]
        share = lambda n: [c["size"]["weight"] / sum(x["size"]["weight"] for x in n["children"]) for c in n["children"]]
        return [(w, share(c)) for w, c in zip(share(root), root["children"])]

    EVEN = [(0.34375, [0.5, 0.5]), (0.34375, [0.5, 0.5]), (0.3125, [0.5, 0.5])]

    def said(self, env, *args):
        """A command's warnings."""
        err = io.StringIO()
        with contextlib.redirect_stderr(err), unittest.mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(UI.main(list(args)), 0, err.getvalue())
        return err.getvalue()

    def test_the_ship_handoff_opens_its_lane_in_the_grid(self):
        """With its own command runner, which the grid's readings go through too."""
        env, sho = self.cockpit(), load("ship-handoff.py")
        with unittest.mock.patch.dict(os.environ, env, clear=True):
            lane = UI.use("app", run=sho.sh).start("ship app #7", ["env", "sleep", "9"], self.tmp, over=True)
        self.assertIn(lane, [x for name, ts in self.tabs().items() if name.endswith(" lanes") for x in ts])

    def test_seven_lanes(self):
        env = self.cockpit()
        lanes = [self.lane(env, f"l{i}") for i in range(7)]
        self.assertEqual(self.tabs(), {"1": ["t1"], "13 lanes": lanes[:6], "13 lanes 2": [lanes[6]] + [None] * 5}, "the driver's tab is never split")
        self.assertEqual((self.shape("13 lanes"), self.shape("13 lanes 2")), (self.EVEN, self.EVEN))
        self.assertEqual(set(self.now()["t"]), {"t1", *lanes}, "an empty place has no terminal, so nothing can be typed or started in it")
        shown = self.now()["shown"]
        for i, lane in enumerate(lanes):
            t = self.now(lane)
            self.assertEqual({k: t["labels"].get(k) for k in ("lane", "driver", "scope", "port.name")},
                             {"lane": "1", "driver": "ak-mba2025/t1", "scope": "13", "port.name": f"l{i}"})
            self.assertEqual((t["cwd"], t["prog"]), (self.tmp, "sleep 9"))
            self.assertIn(f"l{i}", shown.values())
        log = [json.loads(x) for x in Path(self.tmp, ".config/herdr/concurrency-log.jsonl").read_text().splitlines()]
        self.assertEqual([(r["terminal_id"], r["task"], r["scope"]) for r in log], [(x, f"l{i}", "13") for i, x in enumerate(lanes)])
        self.assertFalse([c for c in self.calls("herdr-app") if c[2:3] in (["tab.new"], ["space.new"]) and c[-2:] != ["--focus", "false"]])

    def test_a_closed_lane_leaves_an_empty_place_and_no_tab_closes_by_itself(self):
        env = self.cockpit()
        lanes = [self.lane(env, f"l{i}") for i in range(7)]
        self.ui(env, "close", lanes[2], "--force")
        self.assertEqual(self.tabs()["13 lanes"], [None if x == lanes[2] else x for x in lanes[:6]])
        self.assertEqual((lanes[2] in self.now()["t"], self.shape("13 lanes")), (False, self.EVEN))
        new = self.lane(env, "again")
        self.assertEqual(self.tabs()["13 lanes"], [new if x == lanes[2] else x for x in lanes[:6]], "a free place comes before the second tab's")
        self.ui(env, "close", lanes[6], "--force")
        self.assertEqual((self.tabs()["13 lanes 2"], self.shape("13 lanes 2")), ([None] * 6, self.EVEN))
        self.assertEqual(self.ui(env, "close-tabs", "--scope", "13").splitlines(), ["open\t13 lanes\tit has 6 lanes", "closed\t13 lanes 2"])
        self.assertEqual(list(self.tabs()), ["1", "13 lanes"])

    def test_a_grid_with_holes_is_put_right(self):
        """Whatever lanes ended by themselves, the others keep running, in their order, and the next one opens beside them."""
        env = self.cockpit()
        lanes = [self.lane(env, f"l{i}") for i in range(6)]
        full = self.now()
        for ended in ([3], [2, 3], [0, 1, 2, 3], [0, 1, 2, 4, 5], [5]):
            with self.subTest(ended=ended):
                self.put(**full)
                for i in ended:
                    self.hc(env, "kill", lanes[i])
                left = [x for i, x in enumerate(lanes) if i not in ended]
                self.assertEqual(self.tabs()["13 lanes"], left)
                new = self.lane(env, "new")
                self.assertEqual(self.tabs(), {"1": ["t1"], "13 lanes": left + [new] + [None] * (5 - len(left))})
                self.assertEqual(self.shape("13 lanes"), self.EVEN)
                self.assertEqual({self.now(x)["prog"] for x in left}, {"sleep 9"})

    def test_an_uneven_tab_is_left_as_it_is(self):
        """A person made one bigger. Wide or high, it is not used, and not changed; a 32nd is as even as the app can be."""
        def wide(t, by): t["root"]["children"][0]["size"]["weight"] += by
        def high(t, by): t["root"]["children"][1]["children"][0]["size"]["weight"] += by
        def bare(t, by): del t["root"]["children"][1]["children"][0]["size"]["weight"]
        env = self.cockpit()
        self.lane(env, "l0")
        even = self.now()
        for change, by, fits in ((wide, 0.1, False), (high, 0.2, False), (high, 0.02, True), (bare, 0, False)):
            with self.subTest(change=change.__name__, by=by):
                self.put(**even)
                before = self.tree("13 lanes", lambda t: change(t, by))
                said = self.said(env, "start", "l1", "--scope", "13", "--cwd", self.tmp, "--", "sleep", "9")
                self.assertEqual("13 lanes 2" in self.tabs(), not fits)
                if not fits:
                    self.assertEqual(self.tree("13 lanes"), before)
                    self.assertIn("'13 lanes'", said)

    def test_sizes_in_pixels_are_not_even(self):
        for sizes, even in (([None, None], True), ([{"weight": 1}, {"weight": 1}], True), ([{"px": 300}, {"px": 800}], False), ([{"px": 300}, None], False)):
            self.assertEqual(UI.Grid.fair([{"size": s} for s in sizes]), even, sizes)

    def test_a_tab_sized_in_pixels_is_not_rebuilt(self):
        """With a hole in it, it was put right, and the sizes a person gave it were gone."""
        env = self.cockpit()
        lanes = [self.lane(env, f"l{i}") for i in range(6)]
        self.hc(env, "kill", lanes[5])
        def px(t):
            for col, n in zip(t["root"]["children"], (300, 800, 300)):
                col["size"] = {"px": n}
        before = self.tree("13 lanes", px)
        new = self.lane(env, "new")
        self.assertEqual((self.tree("13 lanes"), self.tabs()["13 lanes 2"][0]), (before, new))

    def test_a_tab_with_anything_else_in_it_is_never_used_or_closed(self):
        env = self.cockpit()
        first = self.lane(env, "l0")
        place = self.tree("13 lanes")["children"][2]["children"][1]["id"]
        subprocess.run([os.path.join(self.tmp, "herdr-app"), "do", "pane.split", "--pane", place, "--direction", "down"], env=env, check=True, capture_output=True)
        (theirs,) = set(self.now()["t"]) - {"t1", first}
        self.tree("13 lanes", lambda t: t.update(name="theirs"))
        second = self.lane(env, "l1")
        self.assertIn(second, self.tabs()["13 lanes"])
        for lane in (first, second):
            self.ui(env, "close", lane, "--force")
        self.assertEqual(self.ui(env, "close-tabs", "--scope", "13"), "closed\t13 lanes")
        self.assertIn(theirs, self.tabs()["theirs"])
        self.assertEqual(self.now(theirs)["ran"], [])

    def test_a_tab_somebody_moved_into_while_it_closed_is_not_called_closed(self):
        env = self.cockpit()
        self.ui(env, "close", self.lane(env, "l0"), "--force")
        real, went = UI.App.do, []

        def do(ui, what, *args):
            if what == "pane.close" and not went:
                went.append(subprocess.run([os.path.join(self.tmp, "herdr-app"), "do", "pane.split", "--pane", args[1], "--direction", "down"],
                                           env=env, check=True, capture_output=True))
            return real(ui, what, *args)
        with unittest.mock.patch.object(UI.App, "do", do):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), unittest.mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(UI.main(["close-tabs", "--scope", "13"]), 1, "it should have closed, and did not")
            said = out.getvalue()
        (theirs,) = set(self.now()["t"]) - {"t1"}
        self.assertEqual(self.tabs()["13 lanes"], [theirs])
        self.assertRegex(said, f"^open\t13 lanes\t.*{theirs}")

    def test_the_mark_makes_a_grid_and_not_the_name(self):
        env = self.cockpit()
        self.tree("1", lambda t: t.update(name="13 lanes"))                 # a person's tab with that very name
        first = self.lane(env, "l0")
        self.tree("13 lanes", lambda t: t.update(name="mine"))
        self.assertEqual(self.tabs()["mine"], ["t1"])
        s = self.now()["s"]
        name = next(t for t in s["sp1"]["tabs"].values() if t["name"] != "mine")
        name["name"] = "renamed"
        self.put(s=s)
        second = self.lane(env, "l1")
        self.assertEqual(self.tabs(), {"mine": ["t1"], "renamed": [first, second] + [None] * 4})
        other = self.ui({**env}, "start", "x", "--scope", "14", "--cwd", self.tmp, "--", "sleep", "9")
        self.assertEqual((other in self.tabs()["14 lanes"], self.tabs()["renamed"]), (True, [first, second] + [None] * 4), "another scope's lane")

    def test_a_window_that_cannot_be_read_is_not_an_absent_one(self):
        """The lane would open with no pane, unseen by its driver, and be called started."""
        for window, starts in (([2, "", "herdr-app: no Herdr window at /tmp/x.sock: No such file or directory (os error 2)"], True),
                               ([2, "", "herdr-app: no Herdr window at /tmp/x.sock: Connection refused (os error 61)"], True),
                               ([2, "", "herdr-app: no Herdr window at /tmp/x.sock: Operation not permitted (os error 1)"], False), ([1, "", "herdr-app: it broke"], False),
                               ([0, "", ""], False), ([0, "[]", ""], False), ([0, '{"spaces": null}', ""], False), ([0, '{"spaces": {}}', ""], False), ([0, '{"spaces": [{"id": "sp1"}]}', ""], False),
                               ([1, '{"spaces": []}', ""], False)):
            with self.subTest(window=window):
                env = self.cockpit(window=window)
                said = self.lane(env, "l0", rc=0 if starts else 1)
                self.assertEqual(len(self.now()["t"]), 1 + starts)
                if not starts:
                    self.assertIn("was not started: the Herdr app did not say what its window shows", said)
        self.assertTrue(UI.missing("herdr-app", UI.sh(["herdr-app-that-is-not-here"])[2].replace("-that-is-not-here", "")))
        self.assertFalse(UI.missing("sleep", UI.sh(["sleep", "9"], timeout=0.1)[2]))

    def test_a_tab_that_cannot_be_made(self):
        for what, skip, left in (("tab.new", 0, 0), ("pane.split", 0, 0), ("pane.split", 6, 0), ("pane.close", 1, 1)):
            with self.subTest(what=what, skip=skip):
                env = self.cockpit(breaks=what, skip=skip)
                said = self.lane(env, "l0", rc=1)
                self.assertIn("was not started", said)
                self.assertEqual((list(self.now()["t"]), len(self.tabs())), (["t1"], 1 + left))
                if left:                    # and what is left is named, each place of it
                    tab, t = next((k, t) for k, t in self.now()["s"]["sp1"]["tabs"].items() if t["name"] == "13 lanes")
                    for word in (tab, *re.findall(r'"id": "(pn\d+)"', json.dumps(t["root"]))):
                        self.assertIn(word, said)

    def test_a_lane_that_does_not_get_its_place_never_runs(self):
        env = self.cockpit()
        self.lane(env, "l0")
        one = self.now()
        for state, says in (({"breaks": "pane.swap"}, "was ended"), ({"blind": True}, "was ended"), ({"breaks": "pane.swap", "immortal": True}, "STILL OPEN")):
            with self.subTest(state=state):
                self.put(**{**one, **state})
                with unittest.mock.patch.object(UI, "SHOW_WAIT", 0.3, create=True):
                    said = self.lane(env, "l1", rc=1)
                self.assertIn("was not started", said)
                self.assertIn(says, said)
                rest = [t for k, t in self.now()["t"].items() if t["name"] != "" or k not in ("t1", "t9")]
                self.assertEqual([t["prog"] for t in rest], ["sh"] if says == "STILL OPEN" else [], "it waits at its gate, or is gone")
                self.put(breaks="", blind=False, immortal=False)
                self.lane(env, "l2")

    def test_a_launch_is_what_the_gate_says_it_is(self):
        """Never the program in front or an exit code: a program that ends with 126 or 127 was started. Whatever is said, a lane let go is never ended."""
        for argv, state, says, now in (
                (["sleep", "9"], {}, "", "live"), (["true"], {}, "", "finished"), (["sh", "-c", "exit 127"], {}, "", "finished"), (["sh", "-c", "exit 126"], {}, "", "finished"),
                (["nosuch"], {}, "was not started: nosuch: No such file or directory", "finished"), (["env", "A=1", "nosuch"], {}, "was not started: nosuch", "finished"),
                (["sleep", "9"], {"deaf": True}, "is not known", "live"), (["sleep", "9"], {"mum": True}, "is not known", "live"),
                (["sh", "-c", "exit 127"], {"mum": True}, "is not known", "finished"), (["sleep", "9"], {"mute": True}, "is not known", "live")):
            with self.subTest(argv=argv, state=state):
                env = self.cockpit(**state)
                said = self.lane(env, "l0", rc=1 if says else 0, argv=argv)
                (lane,) = set(self.now()["t"]) - {"t1"}
                self.assertIn(says, said)
                self.assertIn(lane, said, "its address")
                self.assertEqual(self.now(lane)["state"], now)
                self.assertFalse([c for c in self.calls("hc") if c[1] in ("kill", "rm")])

    def test_only_the_gates_own_words_say_whether_it_started(self):  # 13.1-app-lanes-r4-05
        """Anything else in the label is no proof that nothing ran, so it must not be NotStarted: that gives a /ship attempt back."""
        for label, kind, says in (("yes", None, ""), ("no: x: No such file", UI.NotStarted, "started: x: No such file"), ("pending", UI.Stop, "is not known.*pending"),
                                  ("no", UI.Stop, "is not known"), ("no: ", UI.Stop, "is not known"), ("nothing", UI.Stop, "is not known"), ("", UI.Stop, "is not known")):
            with self.subTest(label=label), unittest.mock.patch.dict(os.environ, self.cockpit(mum=True), clear=True), \
                    unittest.mock.patch.object(UI, "LAUNCH_WAIT", 0.1):
                self.put("t1", labels={"started": label})
                ui = UI.App()
                ui.gates["t1"] = "w0rd"
                if not kind:
                    ui.launch("t1", "l0")
                    continue
                with self.assertRaisesRegex(UI.Stop, says) as got:
                    ui.launch("t1", "l0")
                self.assertIs(type(got.exception), kind)

    def test_the_gates_time_begins_when_its_word_is_sent(self):  # 13.1-app-lanes-r4-07
        """The send first waits for a person's draft, longer than the gate gets."""
        env, clock, looks = self.cockpit(), [1000.0], []

        def run(cmd, **kw):
            if cmd[1] == "send":
                clock[0] += UI.LAUNCH_WAIT + 1
            return {}

        def get(ui, lane):
            looks.append(lane)
            return {"labels": {"started": "yes"} if len(looks) > 1 else {}}
        with unittest.mock.patch.dict(os.environ, env, clear=True), unittest.mock.patch.object(UI, "run_json", run), unittest.mock.patch.object(UI.App, "get", get), \
                unittest.mock.patch.object(UI.time, "time", lambda: clock[0]), unittest.mock.patch.object(UI.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s)):
            ui = UI.App()
            ui.gates["t9"] = "w0rd"
            ui.launch("t9", "l0")
        self.assertEqual(len(looks), 2)

    def test_one_failed_look_is_not_the_answer(self):
        env, looks, real = self.cockpit(), [], UI.App.get

        def get(ui, lane):
            if ui.gates.get(lane) is None and lane != "t1" and not looks:
                looks.append(lane)
                raise UI.Stop("timed out")
            return real(ui, lane)
        with unittest.mock.patch.object(UI.App, "get", get):
            self.lane(env, "l0")
        self.assertTrue(looks)

    def test_env_with_options_is_refused_before_anything_is_made(self):
        """The gate sets the variables itself, so that what it reports on is the program and not `env`."""
        for argv in (["env", "-i", "sleep", "9"], ["env", "A=1", "-u", "B", "sleep", "9"], ["env", "A=1"], ["env"]):
            with self.subTest(argv=argv):
                env = self.cockpit()
                self.assertIn("was not started", self.lane(env, "l0", rc=1, argv=argv))
                self.assertEqual(list(self.now()["t"]), ["t1"])

    def test_a_command_of_two_lines_stays_at_the_gate(self):
        with unittest.mock.patch.dict(os.environ, self.cockpit(), clear=True):
            ui = UI.App()
            ui.gates["t1"] = "w0rd"
            with self.assertRaisesRegex(UI.NotStarted, "more than one line.*t1"):
                ui.launch("t1", "claude", ["claude", "a\nb"])
        self.assertFalse([c for c in self.calls("hc") if c[1] in ("send", "kill", "rm")])

    def test_a_lane_that_ended_can_still_be_read_and_closed(self):
        env = self.cockpit()
        lane = self.lane(env, "l0")
        self.assertIn(f"{lane}\tunknown\tl0", self.ui(env, "list"))
        self.hc(env, "kill", lane)
        self.ui(env, "wait", lane, "--timeout", "1")
        self.ui(env, "read", lane)
        self.ui(env, "close", lane)
        self.assertNotIn(lane, self.now()["t"])

    def test_a_terminal_without_a_state_gives_a_plain_message(self):
        env = self.cockpit()
        lane = self.lane(env, "l0")
        self.put(nostate=True)
        for step in (["send", lane, "x"], ["reply", lane, "[lane ak-mba2025/w1/t9 pk-12345678] x"], ["close", lane, "--force"], ["name", lane, "x"]):
            with self.subTest(step=step):
                self.assertIn("does not say whether", self.ui(env, *step, rc=1))
        self.assertIn(lane, self.now()["t"])

    def test_only_what_has_nothing_to_lose_ends_without_force(self):
        """An editor, a program without an agent, an agent of which nothing is known: each may hold unsaved work."""
        env = self.cockpit()
        lane = self.lane(env, "l0")
        one = self.now()
        claude = {"prog": "claude", "agent": "claude"}
        for now, ends in (({"prog": "vim notes.md"}, False), ({"prog": "sleep 9"}, False), ({**claude, "status": None}, False), ({**claude, "status": "working"}, False),
                          ({**claude, "status": "blocked"}, False), ({**claude, "status": "idle"}, True), ({**claude, "status": "done"}, True), ({"prog": ""}, True),
                          ({**claude, "status": "idle", "prog": "vim claude.md"}, False), ({**claude, "status": "done", "prog": "vim /work/claude.js"}, False), ({**claude, "status": "done", "prog": "node /x/claude.js"}, True), ({**claude, "status": "done", "prog": "vim notes.md"}, False), ({**claude, "status": "idle", "prog": "bash /x/claude-int"}, True)):
            with self.subTest(now=now):
                self.put(**one)
                self.put(lane, **now)
                before = self.now()
                said = self.ui(env, "close", lane, rc=0 if ends else 1)
                self.assertEqual(lane in self.now()["t"], not ends)
                if not ends:
                    self.assertIn("--force", said)
                    self.assertEqual((self.now()["t"], self.now()["s"]), (before["t"], before["s"]))
        for argv, idle in ((["-zsh"], True), (["/bin/sh", "-l"], True), (["sh", "-c", "cat"], False), (["sh", "deploy.sh"], False), (None, False)):
            g = {"state": "live", "pid": 7, "foreground": {"pid": 7, "name": "sh", "argv": argv}}
            self.assertEqual(UI.App.shell(g), idle, argv)

    def test_work_begun_while_a_lane_is_being_closed(self):
        env = self.cockpit()
        lane = self.lane(env, "l0")
        self.put(lane, prog="")
        spare = lambda ui, *a, real=UI.App.spare: (real(ui, *a), self.put(lane, prog="vim notes.md"))[0]
        with unittest.mock.patch.object(UI.App, "spare", spare):
            self.assertIn("--force", self.ui(env, "close", lane, rc=1))
        self.assertEqual((self.now(lane)["state"], self.tabs()["13 lanes"], self.shape("13 lanes")), ("live", [lane] + [None] * 5, self.EVEN))

    def test_a_lane_elsewhere_changes_no_tab_here(self):
        """Terminal t9 of another machine is not this machine's t9."""
        far_machine(self.tmp)
        env = self.cockpit()
        here = self.lane(env, "l0")
        far = self.ui(env, "--machine", "box", "start", "far", "--scope", "13", "--cwd", "/x", "--", "sleep", "9")
        self.assertEqual((here, far), ("t9", "box/t9"))
        before = self.tree("13 lanes")
        self.ui(env, "close", far, "--force")
        self.assertEqual(self.tree("13 lanes"), before)

    def test_a_layout_that_shows_late_is_waited_for(self):
        """The app answers a command before its layout shows what it did (seen live, 2026-12-29)."""
        env = self.cockpit(lag=0.3)
        lanes = [self.lane(env, f"l{i}").strip() for i in range(3)]
        self.assertEqual(self.tabs(), {"1": ["t1"], "13 lanes": lanes + [None] * 3})
        self.ui(env, "close", lanes[1], "--force")
        lanes[1] = self.lane(env, "again").strip()
        self.assertEqual(self.tabs(), {"1": ["t1"], "13 lanes": lanes + [None] * 3})
        self.hc(env, "kill", lanes.pop(0))
        time.sleep(0.4)
        lanes.append(self.lane(env, "more").strip())
        self.assertEqual(self.tabs(), {"1": ["t1"], "13 lanes": lanes + [None] * 3})
        self.assertEqual(self.shape("13 lanes"), self.EVEN)
        for t in lanes:
            self.ui(env, "close", t, "--force")
        self.assertEqual(self.ui(env, "close-tabs", "--scope", "13").split(), ["closed", "13", "lanes"])
        self.assertEqual(self.tabs(), {"1": ["t1"]})

    def test_two_starts_at_once_take_two_places(self):
        """Two processes, one place left: each gets a place, its own command and its own record."""
        env = self.cockpit()
        for i in range(5):
            self.lane(env, f"l{i}")
        two = [subprocess.Popen([sys.executable, os.path.join(SCRIPTS, "herdr-ui.py"), "start", name, "--scope", "13", "--over", "--cwd", self.tmp, "--", "sleep", n],
                                env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for name, n in (("a", "7"), ("b", "8"))]
        said = [p.communicate(timeout=60) for p in two]
        self.assertEqual([p.returncode for p in two], [0, 0], said)
        a, b = (out.strip() for out, _ in said)
        self.assertNotEqual(a, b)
        self.assertEqual([(self.now(t)["prog"], self.now(t)["labels"]["port.name"]) for t in (a, b)], [("sleep 7", "a"), ("sleep 8", "b")])
        rows = [json.loads(x) for x in Path(self.tmp, ".config/herdr/concurrency-log.jsonl").read_text().splitlines()]
        self.assertEqual({(r["terminal_id"], r["task"]) for r in rows} & {(t, n) for t in (a, b) for n in "ab"}, {(a, "a"), (b, "b")})
        tabs = self.tabs()
        self.assertEqual(sorted(t in tabs["13 lanes"] for t in (a, b)), [False, True])
        self.assertEqual(sorted(t in tabs["13 lanes 2"] for t in (a, b)), [False, True])
        self.assertEqual([self.shape(n) for n in ("13 lanes", "13 lanes 2")], [self.EVEN] * 2)

    def test_a_title_that_cannot_be_set_is_said_and_the_lane_kept(self):
        env = self.cockpit(breaks="pane.rename")
        self.assertIn("without its title", self.said(env, "start", "a", "--scope", "13", "--cwd", self.tmp, "--", "sleep", "9"))
        self.assertEqual((self.now("t9")["prog"], self.now("t9")["labels"]["driver"]), ("sleep 9", "ak-mba2025/t1"))

    def test_what_a_lane_starts_belongs_to_its_driver(self):
        env = self.cockpit()
        lane = self.lane(env, "l0")
        review = self.ui({**env, "HC_TERMINAL_ID": lane}, "start", "l0 review", "--cwd", self.tmp, "--", "sleep", "9")
        self.assertEqual((self.now(review)["labels"]["driver"], self.now(review)["labels"]["scope"]), ("ak-mba2025/t1", "13"))
        self.assertIn(review, self.tabs()["13 lanes"])

    def test_a_count_that_cannot_be_read_is_not_zero(self):
        slot = UI.slots()
        app, tui = (0, '{"terminals": []}', ""), (0, '{"result": {"tabs": [], "panes": []}}', "")
        gone = lambda p: (1, "", f"[Errno 2] No such file or directory: '{p}'")
        for hc, herdr, fits in ((app, tui, True), (gone("hc"), tui, True), (app, gone("herdr"), True), (app, (1, '{"error":{"code":"server_not_running"}}', ""), True),
                                ((1, "", "timed out"), tui, False), ((0, "{}", ""), tui, False), ((0, '{"terminals": null}', ""), tui, False), ((0, '{"terminals": {}}', ""), tui, False),
                                (app, (0, '{"result": {"tabs": {}, "panes": {}}}', ""), False), ((0, "[]", ""), tui, False), ((0, '{"terminals": [{"address": "t5", "status": []}]}', ""), tui, False),
                                ((0, '{"terminals": [{"address": "t5", "status": ""}]}', ""), tui, False), ((0, '{"terminals": [{"address": "t5", "status": " "}]}', ""), tui, False),
                                ((0, '{"terminals": [{"address": "t5", "status": null}, {"address": "t6"}]}', ""), tui, True),
                                (app, (1, "", "timed out"), False), (app, (0, "", ""), False), (app, (0, '{"result": {"tabs": null}}', ""), False)):
            with self.subTest(hc=hc, herdr=herdr), unittest.mock.patch.object(slot, "sh", lambda cmd, **kw: hc if cmd[0] == "hc" else herdr), \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(slot.room("ak-mba2025", None, {}), fits)
                self.assertEqual("not known" in err.getvalue(), not fits)
                self.assertTrue(slot.room("ak-mba2025", None, {}, over=True))
                self.assertTrue(slot.room("ak-mba2025", None, {}, ask=False))
                self.assertTrue(slot.room("homelab2026", None, {}))

    def test_a_lane_that_does_not_know_its_driver_is_not_one(self):
        env = self.cockpit()
        lane = self.lane(env, "l0")
        self.put(lane, labels={k: v for k, v in self.now(lane)["labels"].items() if k != "driver"})
        tabs = self.tabs()
        helper = self.now(self.lane({**env, "HC_TERMINAL_ID": lane}, "l0 review", "--over"))
        self.assertIn("driver is not known", self.warned)
        self.assertEqual((helper["labels"].get("driver"), helper["labels"]["lane"], helper["labels"]["scope"], self.tabs()), (None, "1", "13", tabs))
        self.assertIn("is not known", self.lane({**env, "HC_TERMINAL_ID": lane}, "l0 fix", "--over", "--workspace", "sp1", rc=1))

    def test_a_lane_no_space_here_can_show(self):
        """On another machine, or from a terminal that is in no space: nested by its driver label alone."""
        far_machine(self.tmp)
        env = self.cockpit()
        self.assertEqual(self.ui(env, "--machine", "box", "start", "far", "--scope", "13", "--cwd", "/x", "--", "sleep", "9"), "box/t9")
        self.assertEqual((self.now("box/t9")["labels"]["driver"], list(self.tabs())), ("ak-mba2025/t1", ["1"]))
        self.assertIn("no space", self.ui(env, "start", "a", "--workspace", "sp9", "--cwd", self.tmp, "--", "sleep", "9", rc=1))
        env = self.world("app")
        self.assertEqual(self.now(self.lane(env, "a"))["labels"]["driver"], "ak-mba2025/t1")

    def test_the_limit_counts_both_programs(self):
        env = self.cockpit()
        st = self.now()
        busy = {**st["t"]["t1"], "agent": "claude", "status": "working", "prog": "claude"}
        app = {f"t{50 + i}": {**busy, "labels": {"lane": "1"}} for i in range(5)}
        tui = {f"w1:p{i}": dict(busy) for i in range(3)}
        self.put(t={**st["t"], **app, "t70": {**busy, "labels": {}}, **tui})
        self.assertIn("past 8 place it on the other machine or queue it", self.ui(env, "start", "a", "--scope", "13", "--cwd", self.tmp, "--", "sleep", "9", rc=4))
        self.assertEqual(list(self.tabs()), ["1"])
        first = self.lane(env, "a", "--over")
        self.assertIn("agent 10 working", self.ui(env, "start", "b", "--scope", "13", "--cwd", self.tmp, "--", "sleep", "9", rc=4), "one just started counts")
        self.ui({**env, "HC_TERMINAL_ID": first}, "start", "a review", "--cwd", self.tmp, "--", "sleep", "9")       # a lane's helper is never stuck


class Callers(Base):
    """The scripts that used to name the programs, run in each."""

    def test_lane_signal_status(self):
        ls = load("lane-signal.py")
        for kind, lane in (("tui", "w1:p2"), ("app", "t1")):
            env = self.world(kind)
            with unittest.mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(ls.pane_status(None, lane), "unknown")
                self.assertEqual(ls.pane_status(None, "w9:p9" if kind == "tui" else "t8"), "unreachable")

    def test_a_state_nobody_knows_is_not_done(self):                # 13-skills-r1-09
        with unittest.mock.patch.dict(os.environ, self.world("app"), clear=True):
            app = UI.App()
            for state in ("paused", None):
                answer = json.dumps({"address": app.at("t1"), "state": state})
                with unittest.mock.patch.object(app, "run", lambda *a, **k: (0, answer, "")):
                    self.assertEqual(app.status("t1"), "unreachable")

    def test_a_folder_on_another_machine_is_a_whole_path(self):     # 13-skills-r1-17
        far_machine(self.tmp)
        env = self.world("app")
        for folder in ("repo", "./repo", "~/repo"):
            self.assertIn("whole path", self.ui(env, "--machine", "box", "start", "a", "--cwd", folder, "--", "cat", rc=1))
        self.assertEqual([c for c in self.calls("hc") if c[1] == "run"], [])

    def test_placement_asks_the_program_in_use(self):
        pl = load("placement.py")
        for kind, says in (("tui", "herdr server answers"), ("app", "Herdr app: connected")):
            with unittest.mock.patch.dict(os.environ, self.world(kind), clear=True):
                self.assertEqual(pl.reachable("box", "here", 20), (True, says))
        with unittest.mock.patch.dict(os.environ, self.world("app"), clear=True):
            self.assertFalse(pl.reachable("elsewhere", "here", 20)[0])

    def test_pane_script_names_a_pane(self):
        env = self.world("tui")
        p = run("herdr-pane.sh", "name", "w1:p2", "fix", "--machine", "box", env=env)
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "named w1:p2: fix (source concurrency, machine box)"), p.stderr)


class LanesSurvive(Base):
    def test_every_app_lane_outlives_its_driver(self):
        far_machine(self.tmp)
        for extra in ([], ["--machine", "box"]):
            env = self.world("app")
            self.ui(env, *extra, "start", "a", "--cwd", "/x", "--", "cat", "--outlive-parent-is-not-this-word")
            (call,) = [c for c in self.calls("hc") if c[1] == "run"]
            self.assertIn("--outlive-parent", call[:call.index("--")])

    def test_no_other_way_to_start_one(self):
        """Every `hc run` in the adapter outlives its parent or has none."""
        with open(os.path.join(SCRIPTS, "herdr-ui.py")) as f:
            lists = [n for n in ast.walk(ast.parse(f.read())) if isinstance(n, ast.List)]
        words = [[e.value for e in n.elts if isinstance(e, ast.Constant)] for n in lists]
        runs = [w for w in words if w[:2] == ["hc", "run"]]
        self.assertTrue(runs)
        for w in runs:
            self.assertTrue({"--outlive-parent", "--no-parent"} & set(w), w)


class Identity(Base):
    """Nothing is typed into, renamed or closed unless the program confirms that it is the very terminal named."""

    def quiet(self, env, *step, says=""):
        """Refused, with every terminal as it was."""
        before = self.now()["t"]
        self.assertIn(says, self.ui(env, *step, rc=1))
        self.assertEqual(self.now()["t"], before, step)

    def test_a_name_is_not_an_address(self):
        env = self.world("app")
        self.ui(env, "start", "triage", "--cwd", self.tmp, "--", "cat")          # `triage` has the form of an address
        for step in (["send", "triage", "x"], ["name", "triage", "y"], ["close", "triage"], ["close", "triage", "--force"]):
            self.quiet(env, *step, says="not a terminal's address")

    def test_a_moved_panes_old_id_is_refused(self):
        env = self.world("tui")
        self.put(moved={"w7:p1": "w1:p2"})
        for step in (["send", "w7:p1", "x"], ["name", "w7:p1", "y"], ["close", "w7:p1"]):
            self.quiet(env, *step)

    def test_own_terminal_however_it_is_spelled(self):
        here = UI.this_machine()
        for kind, step in (("app", ["close", f"{here}/t1"]), ("app", ["close", f"{here.upper()}/t1"]), ("app", ["--machine", here, "close", "t1"]),
                           ("tui", ["--machine", here, "close", "w1:p1"])):
            with self.subTest(step=step):
                self.quiet(self.world(kind), *step, "--force", says="own")

    def test_an_address_on_another_machine_than_the_one_named(self):
        far_machine(self.tmp)
        env = self.world("app")
        self.ui(env, "--machine", "box", "start", "a", "--cwd", "/x", "--", "cat")
        self.quiet(env, "--machine", "other", "send", "box/t9", "x", says="not on other")

    def test_claude_never_starts_outside_its_folder(self):
        ui = self.open("tui")
        with unittest.mock.patch.object(UI, "FOLDER_WAIT", 1), self.assertRaisesRegex(UI.Stop, "did not get into"):
            ui.launch("w1:p2", "a", ["claude"], "/no/such/folder")
        self.assertIsNone(self.now("w1:p2")["agent"])
        ui.launch("w1:p2", "a", ["claude"], self.tmp)
        self.assertEqual((self.now("w1:p2")["agent"], self.now("w1:p2")["cwd"]), ("claude", self.tmp))

    def test_a_relative_folder_is_the_callers(self):
        """The claim went into it, and the launch looked for it once more from there."""
        ui, went = self.open("tui"), []
        with unittest.mock.patch.object(ui, "claim", lambda name, cwd, *a: went.append(cwd) or "w1:p2"), \
                unittest.mock.patch.object(ui, "launch", lambda pane, name, argv, cwd: went.append(cwd)):
            ui.start("a", ["cat"], cwd="sub/dir")
        self.assertEqual(went, [os.path.join(os.getcwd(), "sub/dir")] * 2)

    def test_nothing_is_started_on_top_of_an_agent(self):
        for argv in (["claude"], ["cat"]):
            ui = self.open("tui")
            self.put("w1:p2", agent="claude", status="idle", prog="claude")
            before = self.now("w1:p2")
            with self.assertRaisesRegex(UI.Stop, "already runs"):
                ui.launch("w1:p2", "a", argv, self.tmp)
            self.assertEqual(self.now("w1:p2"), before)

    def test_nothing_is_started_on_top_of_a_program(self):
        with unittest.mock.patch.object(UI, "SHELL_WAIT", 0.5, create=True):
            for argv in (["claude"], ["cat"]):
                ui = self.open("tui")
                self.put("w1:p2", prog="python3")
                before = self.now("w1:p2")
                with self.assertRaisesRegex(UI.Stop, "not at an idle shell"):
                    ui.launch("w1:p2", "a", argv, self.tmp)
                self.assertEqual(self.now("w1:p2"), before)
            ui = self.open("app")
            self.put("t1", prog="python3")
            before = self.now("t1")
            self.assertIn("not at an idle shell", ui.start_in("t1", "a", ["claude"], self.tmp))
            self.assertEqual(self.now("t1"), before)
            self.put("t1", prog="", draft={"prog": "vim"})            # hc holds the line for a person's draft, and that opens an editor
            self.put(hold=30)
            with unittest.mock.patch.object(UI, "HELD_AFTER", 1):
                self.assertIn("not known", ui.start_in("t1", "a", ["claude"], self.tmp))
            self.assertEqual(self.now("t1")["screen"], "")

    def test_the_app_is_given_time_to_notice_a_program(self):
        ui = self.open("app")
        self.put("t1", prog="python3")
        self.put(behind=time.time() + 0.6)
        with unittest.mock.patch.object(UI, "SHELL_WAIT", 0.2):
            self.assertIn("not at an idle shell", ui.start_in("t1", "a", ["claude"], self.tmp))
        self.put("t1", prog="claude", agent="claude-code", status="working")
        self.put(behind=time.time() + 0.6)
        ui.tell("t1", "hello")
        self.assertEqual(self.now("t1")["got"], ["hello"])

    def test_a_shell_that_is_still_starting_is_waited_for(self):
        for kind, lane in (("tui", "w1:p2"), ("app", "t1")):
            ui = self.open(kind)
            self.put(lane, prog="starship")
            sleep = lambda s, real=time.sleep: (self.put(lane, prog=""), real(0.01))
            with unittest.mock.patch.object(UI.time, "sleep", sleep):
                ui.empty(lane)

    def open(self, kind, **state):
        env = self.world(kind)
        self.put(**state)
        patch = unittest.mock.patch.dict(os.environ, env, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        return UI.use(kind)

    def test_what_was_opened_is_what_the_program_says_it_opened(self):
        ui = self.open("app", busy=True)
        d = {"space": "Port", "tab": "main", "label": "driver"}
        got = [ui.open_driver(d, self.tmp)] + [ui.open_lane(d, {"tab": "13 lanes", "label": f"l{i}"}, self.tmp) for i in range(8)]
        st = self.now()
        self.assertEqual(st["s"][d["ws"]]["name"], "Port")
        self.assertEqual([st["t"][t]["labels"].get("port.name") for t in got], ["driver"] + [f"l{i}" for i in range(8)])
        self.assertFalse([t for t in got if st["t"][t]["cwd"] == "/theirs"])
        theirs = [x["pane"] for s in st["s"].values() for t in s["tabs"].values() for x in t["terminals"] if st["t"][x["terminal"]]["cwd"] == "/theirs"]
        self.assertFalse(set(theirs) & set(st["shown"]), "someone else's pane was renamed")

    def test_a_space_that_does_not_close_is_an_error(self):
        for kind in ("tui", "app"):
            with self.subTest(kind=kind):
                ui = self.open(kind)
                d = {"space": "Port", "tab": "main", "label": "driver"}
                ui.open_driver(d, self.tmp)
                self.put(stuck=True)
                with self.assertRaises(UI.Stop):
                    ui.close_space(d["ws"])
                self.put(stuck=False)
                ui.close_space(d["ws"])
                self.assertNotIn(d["ws"], self.now()["s"])
                ui.close_space(d["ws"])                                # already gone: closed

    def test_the_port_keeps_what_it_still_has_to_clean_up(self):
        """`go` after a try that failed: the half-open space is forgotten only once it is closed, and a new one is noted even when opening fails."""
        pd = load("port-driver.py")
        saved, m = [], {"sid": "s", "pane": "p", "label": "d", "space": "Port", "tab": "1", "to": self.tmp, "ws": "source"}
        for fails, want in (("close", "old"), ("open", "new"), ("early", None)):
            class Fake:
                def lanes_in(self, ws):
                    return []

                def close_space(self, ws, before):
                    if fails == "close":
                        raise pd.Stop("still open")

                def open_driver(self, d, folder):
                    if fails == "open":
                        d["ws"] = "new"
                    raise pd.Stop("no terminal")
            st = {"port": "x", "ui": "app", "src": "a", "dst": "b", "driver": dict(m), "lanes": [], "repos": [], "maps": [], "opened": "old", "dst_host": "b", "src_host": "a"}
            host = unittest.mock.Mock()
            host.op.return_value = {self.tmp: {"trusted": True}}
            args = unittest.mock.Mock(port="x", wait=0)
            with unittest.mock.patch.multiple(pd, load=lambda p: st, save=lambda s: saved.append(s.get("opened")), Host=lambda n: host, settle=lambda *a: None,
                                              copy_conversation=lambda *a: None, herdr=lambda *a: Fake()), contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaises(pd.Stop):
                    pd.cmd_go(args)
            at = lambda o: o["ws"] if isinstance(o, dict) else o
            self.assertEqual(at(st["opened"]), want, fails)
            if fails != "close":
                self.assertEqual(at(saved[-1]), want, fails)

    def test_a_new_plan_closes_the_old_space_where_it_is(self):
        """The space of a failed try is on the old target. A plan for another target must not close the same id there."""
        pd = load("port-driver.py")
        me = {"sid": "s1", "pane": "p", "label": "d", "space": "Port", "tab": "1", "agent": "claude", "status": "idle", "ws": "source"}
        saved = {"port": "s1", "ui": "tui", "dst": "a", "opened": "w2", "lanes": []}          # as go left it before 13.1
        closed = []

        class Fake:
            def __init__(self, kind, machine):
                self.kind, self.machine = kind, machine

            def find(self, *a):
                return dict(me), []

            def lanes_in(self, ws):
                return []

            def close_space(self, ws, before):
                closed.append((self.kind, self.machine, ws))

            def open_driver(self, d, folder):
                d["ws"] = "w2"
                raise pd.Stop("no terminal")

        class Host:
            def __init__(self, name):
                self.name = name

            def op(self, what, **kw):
                return {"op_host": {"host": self.name or "here", "home": "/h"}, "op_pids": {},
                        "op_session": {"folder": "/h/x", "repos": [], "status": "idle", "mb": 1, "args": []},
                        "op_trust": {"/h/x": {"exists": True, "trusted": True}}}[what]

        def save(st):
            saved.clear()
            saved.update(json.loads(json.dumps(st)))
        with unittest.mock.patch.multiple(pd, load=lambda p: json.loads(json.dumps(saved)), save=save, Host=Host, settle=lambda *a: None,
                                          copy_conversation=lambda *a: None, herdr=lambda kind, m: Fake(kind or "tui", m)), \
                contextlib.redirect_stdout(io.StringIO()):
            for target, kind in (("b", "tui"), ("c", "app"), ("c", "app")):
                pd.cmd_plan(unittest.mock.Mock(from_=None, to=target, session="s1", ui=kind, without=[], with_=[], skip=[], repo=[]))
                with self.assertRaises(pd.Stop):
                    pd.cmd_go(unittest.mock.Mock(port="s1", wait=0))
        self.assertEqual(closed, [("tui", "a", "w2"), ("tui", "b", "w2"), ("app", "c", "w2")])


class BothMarks(Base):
    """With the marks of both programs in the environment no script picks one."""

    def setUp(self):
        super().setUp()
        self.env = {**self.world("app"), **OWN["tui"], "CLAUDE_CODE_SESSION_ID": "s1"}

    def test_the_adapter_and_its_callers(self):
        with unittest.mock.patch.dict(os.environ, self.env, clear=True):
            with self.assertRaises(UI.Unclear):
                UI.pick_or_terminal()
            ok, why = load("placement.py").reachable("box", "here", 20)
            self.assertEqual((ok, "both" in why), (False, True), why)
            with self.assertRaises(Exception) as got:
                load("port-driver.py").herdr(None, None)
            self.assertIn("both", str(got.exception))
        self.assertFalse(self.calls())
        with unittest.mock.patch.dict(os.environ, {"PATH": ""}, clear=True):
            self.assertEqual(UI.pick_or_terminal(), "tui")                       # cron and ssh, as before

    def test_nobody_is_the_driver(self):
        log = Path(self.tmp, ".config/herdr/concurrency-log.jsonl")
        p = run("dispatch-log.py", "--scope", "9", "--status", "driver", "--pane", "w1:p1", env={**self.world("tui"), "CLAUDE_CODE_SESSION_ID": "s1"})
        self.assertEqual(p.returncode, 0, p.stderr)
        with unittest.mock.patch.dict(os.environ, self.env, clear=True):
            ok, why = load("packet.py").driver_identity(type("A", (), {"driver": True}))
        self.assertEqual((ok, "both" in why), (False, True), why)
        before = log.read_text()
        for args in (["--status", "driver", "--pane", "w1:p1"], ["--status", "driver", "--pane", ""], ["--status", "done", "--task", "driver", "--pane", ""]):
            p = run("dispatch-log.py", "--scope", "9", *args, env=self.env)
            self.assertEqual((p.returncode, "both" in p.stderr), (3, True), (args, p.stderr))
        self.assertEqual(log.read_text(), before)

    def test_no_card_is_made_or_answered(self):
        for args in (["check-reply", "--reply", f"[lane {UI.this_machine()}/w1/w1:p1 pk-12345678] 1"], ["touch", "pk-12345678"]):
            p = run("packet.py", *args, cwd=self.tmp, env=self.env)
            self.assertNotEqual(p.returncode, 0)
            self.assertIn("both", p.stderr, args)

    def test_the_paid_machine_asks_nobody_in_a_lane_of_either(self):
        gate, pk = load("heavy-vm-gate.py"), load("packet.py")
        log = Path(self.tmp, ".config/herdr/concurrency-log.jsonl")
        log.parent.mkdir(parents=True)
        for lane, want in (("w1:p1", "deny"), ("t1", "deny"), ("t2", "ask")):
            log.write_text(json.dumps({"kind": "lane", "status": "dispatched", "machine": UI.this_machine(), "terminal_id": lane}) + "\n")
            with unittest.mock.patch.dict(sys.modules, packet=pk), unittest.mock.patch.dict(os.environ, self.env, clear=True):
                got = gate.decide({"tool_input": {"command": "heavy.py vm up"}, "permission_mode": "auto"})
            self.assertEqual(got["permissionDecision"], want, lane)


class Replies(Base):
    TAG = "[lane {}/{}/{} pk-12345678] 1"

    def asker(self, kind):
        """A Claude that asked, at its input line: (env, address, its card's lane tag)."""
        env = self.world(kind)
        Path(self.tmp, ".config/herdr/concurrency-log.jsonl").unlink(missing_ok=True)      # new terminals, so no lane has one yet
        lane = self.ui(env, "start", "a", "--cwd", self.tmp, "--", "claude")
        self.put(lane, ran=[])
        return env, lane, self.TAG.format(UI.this_machine(), "w1" if kind == "tui" else "cwd-repo-abc123", lane)

    def test_reply_goes_only_to_the_terminal_that_asked(self):
        here = UI.this_machine()
        for kind in ("tui", "app"):
            with self.subTest(kind=kind):
                env, lane, tag = self.asker(kind)
                self.ui(env, "reply", lane, tag)
                self.assertEqual(self.now(lane)["got"], [tag])
                bad = [self.TAG.format(here, "w1", "t7"), self.TAG.format(here, "w1", "w1:p1"), self.TAG.format("box", "w1", lane), "1"]
                for text in bad + ([self.TAG.format(here, "w2", lane)] if kind == "tui" else []):
                    self.assertIn("reply refused", self.ui(env, "reply", lane, text, rc=1))
                self.assertEqual(self.now(lane)["got"], [tag], "nothing is typed on a refusal")

    def test_a_card_from_a_machine_named_almost_like_this_one(self):
        for kind in ("tui", "app"):
            env, lane, _ = self.asker(kind)
            self.assertIn("reply refused", self.ui(env, "reply", lane, self.TAG.format(UI.this_machine() + ".example.net", "w1", lane), rc=1))
            self.assertEqual(self.now(lane)["got"], [])

    def test_no_machine_is_known_from_a_list_that_cannot_be_read(self):
        bad = lambda cmd, timeout=None: (0, "sorry", "")
        for ui in (UI.Tui, UI.App):
            for name in ("box", UI.this_machine()):
                with self.assertRaisesRegex(UI.Stop, "which machines it knows"):
                    ui(run=bad).ssh(name)

    def test_a_card_that_names_its_agent(self):
        env, lane, _ = self.asker("tui")
        name = self.now(lane)["agent_name"]
        self.ui(env, "reply", lane, self.TAG.format(UI.this_machine(), "w1", name))
        self.assertEqual(len(self.now(lane)["got"]), 1)
        self.ui(env, "reply", lane, self.TAG.format(UI.this_machine(), "w1", name + "x"), rc=1)

    def test_no_answer_away_from_the_input_line(self):
        """The agent ended and a shell is there, it waits for a permission, or Claude asks something of its own."""
        for kind in ("tui", "app"):
            for state in ({"agent": None, "status": None, "prog": ""}, {"status": "blocked"}, {"status": None},
                          {"screen": "Do you trust this folder?\n\u276f 1. Yes\nEnter to confirm"}, {"screen": "starting"},
                          {"screen": "Do you want to proceed?\n\u276f 1. Yes\n  2. No"}):
                with self.subTest(kind=kind, state=state):
                    env, lane, tag = self.asker(kind)
                    self.put(lane, **state)
                    before = self.now(lane)
                    self.assertIn("not sent", self.ui(env, "reply", lane, tag, rc=1))
                    self.assertEqual(self.now(lane), before)

    def refused(self, env, lane, tag, says="not sent"):
        """Neither an answer nor a plain send is typed anywhere."""
        for step in ("reply", "send"):
            before = self.now()
            self.assertIn(says, self.ui(env, step, lane, tag, rc=1))
            self.assertEqual(self.now(lane)["ran"], [], "a shell ran the text")
            self.assertEqual(self.now(lane)["got"], [])
            self.put(t=before["t"])

    def test_the_agent_ends_between_the_check_and_the_typing(self):
        for kind in ("tui", "app"):
            for state in ("idle", "working"):
                with self.subTest(kind=kind, state=state):
                    env, lane, tag = self.asker(kind)
                    self.put(lane, status=state)
                    self.put(dies=True)
                    self.put(lane, ran=[])
                    self.refused(env, lane, tag)

    def test_a_text_that_went_to_a_shell_is_never_called_unsent(self):
        for state, how in (("done", "dies"), ("done", "late"), ("idle", "late"), ("working", "late")):
            with self.subTest(state=state, how=how):
                env, lane, tag = self.asker("app")
                self.put(lane, status=state, ran=[])
                self.put(linger=2, **{how: True})
                said = self.ui(env, "send", lane, tag, rc=1)
                self.assertEqual(self.now(lane)["ran"], [tag])
                self.assertIn("no agent", said)
                self.assertNotRegex(said, "not sent|withdrawn|before it was typed")

    def test_a_send_that_was_ended_is_never_called_unsent(self):
        """It had typed already, and the screen cannot be read."""
        env, lane, tag = self.asker("app")
        self.put(lane, status="done", ran=[])
        self.put(late=True, linger=3)
        look = lambda ui, *a: (1, "", "no answer")
        with unittest.mock.patch.object(UI, "HELD_AFTER", 1), unittest.mock.patch.object(UI.App, "look", look):
            said = self.ui(env, "send", lane, tag, rc=1)
        self.assertEqual(self.now(lane)["ran"], [tag])
        self.assertIn("not known", said)
        self.assertNotRegex(said, "not sent|withdrawn")

    def test_the_agent_changes_while_a_draft_holds_the_text(self):
        gone = {"agent": None, "status": None, "prog": ""}
        held = unittest.mock.patch.object(UI, "HELD_AFTER", 1)
        held.start()
        self.addCleanup(held.stop)
        for state, then, hold in (("idle", gone, 0), ("idle", {"status": "blocked"}, 0), ("idle", {"status": "done"}, 0),
                                  ("done", {"status": "blocked"}, 0), ("done", gone, 30)):
            with self.subTest(state=state, then=then):
                env, lane, tag = self.asker("app")
                self.put(lane, status=state, draft=then)
                self.put(hold=hold)
                self.refused(env, lane, tag, "not known" if hold else "not sent")

    def test_a_nudge_looks_again_after_a_draft_and_waits_for_other_agents(self):  # 13.2-agent-r1-06
        ask = "Do you want to proceed?\n\u276f 1. Yes\n  2. No"
        with unittest.mock.patch.object(UI, "HELD_AFTER", 1):
            for kind, state, says in (("app", {"status": "done", "draft": {"screen": ask}}, "input line is not on"),
                                      ("app", {"agent": "codex", "status": "working"}, "is working"),
                                      ("tui", {"agent": "codex", "status": "working"}, "is working"),
                                      ("app", {"agent": "codex", "status": "idle"}, ""), ("tui", {"agent": "codex", "status": "done"}, "")):
                with self.subTest(kind=kind, state=state):
                    env, lane, _ = self.asker(kind)
                    self.put(lane, **state)
                    self.put(hold=30 if "draft" in state else 0)
                    with unittest.mock.patch.dict(os.environ, env, clear=True):
                        ui = UI.for_address(lane)
                        if says:
                            self.assertRaisesRegex(UI.Stop, says, ui.nudge, lane, "card x was answered", lambda: "")
                        else:
                            ui.nudge(lane, "card x was answered", lambda: "")
                    self.assertEqual(self.now(lane)["got"], [] if says else ["card x was answered"])

    def test_a_nudge_asks_again_whether_it_is_stale(self):  # 13.2-agent-r2-02
        def odd():
            raise KeyError("odd")
        with unittest.mock.patch.object(UI, "HELD_AFTER", 1):
            for then, says in ((lambda: "taken over", "taken over"), (odd, "odd")):
                with self.subTest(says=says):
                    env, lane, _ = self.asker("app")
                    self.put(lane, status="done", draft={"status": "done"})
                    self.put(hold=30)
                    asked = iter([lambda: "", then])
                    with unittest.mock.patch.dict(os.environ, env, clear=True):
                        self.assertRaisesRegex(UI.Stop, says, UI.for_address(lane).nudge, lane, "card x was answered", lambda: next(asked)())
                    self.assertEqual(self.now(lane)["got"], [])

    def test_an_agent_that_is_done_gets_its_answer(self):
        """Claude is `done` after every turn. hc has no condition for that word, so a miss can only be reported."""
        for kind in ("tui", "app"):
            env, lane, tag = self.asker(kind)
            self.put(lane, status="done")
            self.ui(env, "reply", lane, tag)
            self.assertEqual(self.now(lane)["got"], [tag])
        self.put(dies=True)
        self.assertIn("no agent", self.ui(env, "send", lane, tag, rc=1))

    def test_a_card_made_in_the_app_is_delivered(self):
        repo, env, doc = self.card("t9")
        self.ui({**env, "HC_TERMINAL_ID": "t1"}, "start", "a", "--cwd", repo, "--", "claude")
        self.ui(env, "reply", "t9", doc["reply"])
        self.assertEqual(self.now("t9")["got"], [doc["reply"]])

    def card(self, term, sid="sess-abcdefghijkl"):
        """An old question of app terminal `term`: (repo, env, its packet)."""
        from test_packet import old_item
        repo = os.path.join(self.tmp, "repo")
        if not os.path.isdir(repo):
            subprocess.run(["git", "init", "-q", repo], check=True)
            subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "x"], check=True)
        env = {**self.world("app"), "HC_TERMINAL_ID": term, "CLAUDE_CODE_SESSION_ID": sid}
        return repo, env, old_item(repo, env)

    def check(self, repo, env, doc, *extra):
        return run("packet.py", "check-reply", "--reply", doc["reply"], *extra, cwd=repo, env=env)

    def test_a_card_belongs_to_its_terminal(self):
        repo, env, doc = self.card("t7")
        self.assertEqual(doc["agent"], "t7")
        self.assertEqual(self.check(repo, env, doc).returncode, 0)
        other = {**env, "HC_TERMINAL_ID": "t8"}
        for extra in ([], ["--lane", f"{doc['machine']}/{doc['workspace']}/t7"]):
            p = self.check(repo, other, doc, *extra)
            self.assertEqual(p.returncode, 1, p.stdout)
            self.assertIn("this is terminal t8", p.stderr)
        gone = {k: v for k, v in env.items() if k != "HC_TERMINAL_ID"}            # and nowhere that is not known to be the terminal
        for e in (gone, {**gone, **OWN["tui"]}, {**env, **OWN["tui"]}):
            p = self.check(repo, e, doc, "--lane", f"{doc['machine']}/{doc['workspace']}/t7")
            self.assertEqual(p.returncode, 1, p.stdout)

    def test_a_card_from_before_terminal_ids_is_still_answered(self):
        repo, env, doc = self.card("")          # no terminal id: the old session-<id> identity
        self.assertTrue(doc["agent"].startswith("session-"))
        self.assertEqual(self.check(repo, {**env, "HC_TERMINAL_ID": "t7"}, doc).returncode, 0)
        p = self.check(repo, {**env, "HC_TERMINAL_ID": "t7", "CLAUDE_CODE_SESSION_ID": "sess-other-one"}, doc)
        self.assertEqual(p.returncode, 1)


class LaneRecords(Base):
    """Whatever starts a lane records it on the lane's own machine before anyone hears its address."""

    def log(self, home=""):
        path = Path(self.tmp, home, ".config/herdr/concurrency-log.jsonl")
        return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []

    def test_from_its_start_to_its_close(self):
        for kind, key in (("app", "terminal_id"), ("tui", "pane_id")):
            with self.subTest(kind=kind):
                env = self.driver(self.world(kind), "9") if kind == "tui" else self.world(kind)
                self.put(lanes="9 lanes")
                lane = self.ui(env, "start", "fix-a", "--scope", "9", "--cwd", self.tmp, "--", "claude")
                self.done("9", "fix-a")
                r = self.log()[-1]
                self.assertEqual((r[key], r["task"], r["scope"], r["worktree"], r["status"]), (lane, "fix-a", "9", self.tmp, "dispatched"))
                if kind == "tui":
                    self.put(lane, agent=None, status=None, prog="")
                self.ui(env, "close", lane)
                self.assertEqual((self.log()[-1][key], self.log()[-1]["status"]), (lane, "released"))

    def test_on_the_lanes_own_machine(self):
        far_machine(self.tmp)
        env = self.world("app")
        self.ui(env, "--machine", "box", "start", "a", "--cwd", "/x", "--", "cat")
        self.ui(env, "close", "box/t9", "--force")
        self.assertEqual([(r["terminal_id"], r["machine"], r["status"]) for r in self.log("box")], [("t9", "box", "dispatched"), ("t9", "box", "released")])
        self.assertEqual(self.log(), [])

    def test_a_machine_whose_ssh_name_is_another(self):
        far_machine(self.tmp)
        env = self.world("app")
        self.put(machines=[{"name": "big", "target": "box", "state": "connected"}, {"name": "small", "state": "connected"}])
        self.ui(env, "--machine", "big", "start", "a", "--cwd", "/x", "--", "cat")
        self.ui(env, "close", "big/t9", "--force")
        self.assertEqual([r["status"] for r in self.log("box")], ["dispatched", "released"])
        for other in ("small", "nobody"):
            self.assertIn("ssh name", self.ui(env, "--machine", other, "start", "a", "--cwd", "/x", "--", "cat", rc=1))
        self.assertEqual(list(self.now()["t"]), ["t1"])

    def test_nothing_runs_in_an_app_lane_before_it_is_claimed(self):
        env, seen = self.world("app"), []
        record = lambda ui, lane, *a, real=UI.App.record: (seen.append((self.now(lane)["prog"], self.now(lane)["labels"].get("lane"))), real(ui, lane, *a))
        with unittest.mock.patch.object(UI.App, "record", record):
            lane = self.ui(env, "start", "a", "--cwd", self.tmp, "--", "claude")
        self.assertEqual((seen, self.now(lane)["agent"]), ([("sh", "1")], "claude"))
        (call,) = [c for c in self.calls("hc") if c[1] == "run"]
        self.assertIn("lane=1", call[:call.index("--")], "from its first moment")

    def gate(self, said, argv):
        """What the real gate does in a real terminal, which is what stty needs: (its output, its exit code, what it said of the start)."""
        import pty
        box = tempfile.mkdtemp(dir=self.tmp)
        with open(os.path.join(box, "hc"), "w") as f:
            f.write('#!/bin/sh\nprintf "%s|" "$@" > "$SAID.part"; mv "$SAID.part" "$SAID"\n')
        os.chmod(os.path.join(box, "hc"), 0o755)
        note = os.path.join(box, "said")
        pid, fd = pty.fork()
        if not pid:
            os.environ.update(PATH=box + os.pathsep + os.environ["PATH"], SAID=note, HC_TERMINAL_ID="t9")
            os.execvp("sh", ["sh", "-c", UI.App.GATE, "w0rd", *argv])
        time.sleep(0.3)
        os.write(fd, said.encode() + b"\n")
        out = b""
        with contextlib.suppress(OSError):               # how Linux says that the other end is closed
            while part := os.read(fd, 4096):
                out += part
        code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
        os.close(fd)
        end = time.time() + (5 if said.startswith("w0rd") else 0.5)
        while not os.path.exists(note) and time.time() < end:
            time.sleep(0.05)
        return out, code, Path(note).read_text() if os.path.exists(note) else None

    def test_the_gate_runs_the_command_for_its_word_only(self):
        for said, want in (("w0rd", True), ("other", False), ("", False)):
            out, _, told = self.gate(said, ["sh", "-c", 'echo ran "$0"; stty -a', "a b"])
            self.assertEqual((b"ran a b" in out, b"w0rd" in out), (want, False), (said, out))
            self.assertEqual(bool(re.search(rb"(?<!-)\becho\b", out.replace(b"ran", b""))), want, out)
            self.assertEqual(told, "label|t9|started=yes|" if want else None)

    def test_the_gate_says_whether_it_started_the_program(self):
        flat = os.path.join(self.tmp, "flat")
        Path(flat).write_text("no program\n")
        os.chmod(flat, 0o644)
        for argv, code, told, shown in (
                (["sh", "-c", "echo out; exit 127"], 127, "started=yes", b"out"), (["sh", "-c", "exit 126"], 126, "started=yes", b""),
                (["env", "A=b  c", "B=x=y", "sh", "-c", 'echo "$A,$B"'], 0, "started=yes", b"b  c,x=y"),
                (["nosuch-program"], 127, "started=no: nosuch-program: No such file or directory", b"nosuch-program: No such file"),
                (["env", "A=1", "nosuch-program"], 127, "started=no: nosuch-program: No such file or directory", b"nosuch-program"),
                ([flat], 127, f"started=no: {flat}: Permission denied", b"Permission denied")):
            for word, behind in (("w0rd", argv), ("w0rd " + UI.shlex.join(argv), [])):
                with self.subTest(argv=argv, word=word):
                    out, rc, said = self.gate(word, behind)
                    self.assertEqual((rc, said), (code, f"label|t9|{told}|"), out)
                    self.assertIn(shown, out)

    def test_a_closed_space_releases_its_lanes(self):
        for kind in ("app", "tui"):
            with self.subTest(kind=kind), unittest.mock.patch.dict(os.environ, self.world(kind), clear=True):
                ui, d = UI.use(kind), {"space": "Port", "tab": "main", "label": "driver"}
                driver = ui.open_driver(d, self.tmp)
                if kind == "app":
                    lane = ui.open_lane(d, {"tab": "13 lanes", "label": "l1"}, self.tmp)
                else:
                    lane = next(p for p, t in self.now()["t"].items() if t["ws"] == d["ws"] and p != driver)
                    ui.record(lane, "l1", "13", self.tmp)
                before = len(self.log())
                ui.close_space(d["ws"])
                self.assertEqual([(r.get("terminal_id") or r["pane_id"], r["status"]) for r in self.log()[before:]], [(lane, "released")])

    def test_a_space_closed_without_its_releases_is_released_by_the_next_go(self):
        pd = load("port-driver.py")
        for kind in ("app", "tui"):
            with self.subTest(kind=kind), unittest.mock.patch.dict(os.environ, self.world(kind), clear=True):
                ui, d = UI.use(kind), {"space": "Port", "tab": "main", "label": "driver"}
                driver = ui.open_driver(d, self.tmp)
                lane = next(p for p, t in self.now()["t"].items() if p != driver and p not in ("t1", "w1:p1", "w1:p2"))
                ui.record(lane, "l1", "13", self.tmp)
                saved = {"port": "x", "ui": kind, "src": "a", "dst": None, "driver": {"sid": "s", "pane": "p", "to": self.tmp}, "lanes": [], "repos": [],
                         "maps": [], "opened": {"ws": d["ws"], "ui": kind, "dst": None}, "dst_host": "b", "src_host": "a"}

                def save(st):
                    saved.clear()
                    saved.update(json.loads(json.dumps(st)))
                host = unittest.mock.Mock()
                host.op.return_value = {self.tmp: {"trusted": True}}
                go = lambda: pd.cmd_go(unittest.mock.Mock(port="x", wait=0))
                status = lambda: [r["status"] for r in self.log() if lane in (r["pane_id"], r.get("terminal_id"))]
                with unittest.mock.patch.multiple(pd, load=lambda p: json.loads(json.dumps(saved)), save=save, Host=lambda n: host, settle=lambda *a: None,
                                                  copy_conversation=lambda *a: None, herdr=lambda *a: ui), contextlib.redirect_stdout(io.StringIO()), \
                        unittest.mock.patch.object(ui, "open_driver", side_effect=UI.Stop("far enough")):
                    with unittest.mock.patch.object(ui, "release", side_effect=UI.Stop("the log is full")), self.assertRaisesRegex(UI.Stop, "log is full"):
                        go()
                    self.assertEqual((d["ws"] in self.now()["s"], saved["opened"]["ws"], status()), (False, d["ws"], ["dispatched"]))
                    with self.assertRaisesRegex(UI.Stop, "far enough"):
                        go()
                self.assertEqual((status(), saved["opened"]), (["dispatched", "released"], None))

    def test_a_lane_that_cannot_be_recorded_is_ended(self):
        log = Path(self.tmp, ".config/herdr/concurrency-log.jsonl")
        log.mkdir(parents=True)                       # nothing can be written there
        env = self.world("app")
        self.assertIn("was ended", self.ui(env, "start", "a", "--cwd", self.tmp, "--", "claude", rc=1))
        self.assertEqual((list(self.now()["t"]), [c for c in self.calls("hc") if c[1] == "send"]), (["t1"], []))
        env = self.world("tui")
        self.assertIn("no pane can be handed out", self.ui(env, "start", "a", "--cwd", self.tmp, "--", "claude", rc=1))
        self.assertIsNone(self.now("w1:p2")["agent"], "nothing was started in it")

    def test_a_ported_lane_is_recorded_and_its_driver_is_not(self):
        env, d = self.world("app"), {"space": "Port", "tab": "main", "label": "driver"}
        with unittest.mock.patch.dict(os.environ, env, clear=True):
            ui = UI.App()
            ui.open_driver(d, self.tmp)
            lane = ui.open_lane(d, {"tab": "13 lanes 2", "label": "l1"}, self.tmp)
            self.assertEqual([(r["terminal_id"], r["task"], r["scope"]) for r in self.log()], [(lane, "l1", "13")])
            self.assertEqual((self.now(lane)["prog"], self.now(lane)["cwd"]), ("sh", self.tmp), "at its gate until it gets its conversation")
            self.assertEqual(ui.start_in(lane, "l1", ["--resume", "s 1"], self.tmp), "")
            self.assertEqual((self.now(lane)["agent"], self.now(lane)["ran"]), ("claude", []), "and no shell ran a line")

    def test_a_ported_lane_is_claimed_before_it_is_named(self):
        for claimed in (True, False):
            with self.subTest(claimed=claimed), unittest.mock.patch.dict(os.environ, self.world("app"), clear=True):
                ui, d = UI.App(), {"space": "Port", "tab": "main", "label": "driver"}
                ui.open_driver(d, self.tmp)
                one = ui.open_lane(d, {"tab": "13 lanes", "label": "l0"}, self.tmp)
                at = len(self.log())
                no = unittest.mock.patch.object(ui, "record", side_effect=UI.Stop("the log is full")) if not claimed else contextlib.nullcontext()
                self.put(breaks="pane.rename")
                err = io.StringIO()
                with no, contextlib.redirect_stderr(err):
                    with contextlib.nullcontext() if claimed else self.assertRaisesRegex(UI.Stop, "was ended"):
                        ui.open_lane(d, {"tab": "13 lanes", "label": "l1"}, self.tmp)
                lanes = {k for k, t in self.now()["t"].items() if t["labels"].get("lane") == "1"} - {one}
                self.assertEqual((len(lanes), {r["terminal_id"] for r in self.log()[at:]}), (int(claimed), lanes))
                self.assertEqual("without its title" in err.getvalue(), claimed)

    def test_no_lane_on_a_machine_with_an_old_clone(self):
        far_machine(self.tmp)
        git = lambda *a: subprocess.run(["git", "-C", self.tmp + "/seed", "-c", "user.name=t", "-c", "user.email=t@example.com", *a], check=True, capture_output=True)
        git("commit", "-q", "--allow-empty", "-m", "two")
        git("push", "-q", "origin", "HEAD:main")
        for kind, pane in (("app", []), ("tui", ["--workspace", "w1"])):
            env = self.world(kind)
            before = self.now()["t"]
            self.assertIn("behind", self.ui(env, "--machine", "box", "start", "a", "--cwd", "/x", *pane, "--", "cat", rc=1))
            self.assertEqual(self.now()["t"], before)

    def test_who_may_be_a_driver_in_the_app(self):
        pk, args = load("packet.py"), type("A", (), {"driver": True})
        claim, driver = {"kind": "lane", "status": "dispatched"}, {"kind": "driver", "status": "driver"}
        cases = [("a person's own new terminal", {}, [], True), ("started by another terminal, no record", {"parent": "t1"}, [], False),
                 ("started by one on another machine", {"parent": "far/t1"}, [], False), ("an open lane", {}, [{"status": "dispatched"}], False),
                 ("a lane whose task has ended", {"parent": "t1"}, [{"status": "done"}], False), ("the app does not answer", None, [], False),
                 ("the app does not say who started it", {"mute": True}, [], False), ("a parent that is not a name", {"parent": ""}, [], False),
                 ("labels that are a list", {"labels": []}, [], False), ("labels that are text", {"labels": ""}, [], False),
                 ("labels that are nothing", {"labels": None}, [], False), ("made as a lane, not recorded", {"labels": {"lane": "1"}}, [], False),
                 ("a driver's record on a terminal another one started", {"parent": "t1"}, [driver], False),
                 ("claimed, and its task is done", {}, [claim, {"status": "done"}], False), ("claimed, and its task failed", {}, [claim, {"status": "failed"}], False),
                 ("claimed, then a driver's record", {}, [claim, driver], False), ("released", {}, [claim, {**claim, "status": "released"}], True)]
        for name, terminal, records, want in cases:
            with self.subTest(name):
                env = {**self.world("app"), "HC_TERMINAL_ID": "t5", "CLAUDE_CODE_SESSION_ID": "s1"}
                if terminal is not None:
                    st = self.now()
                    st["t"]["t5"] = {**st["t"]["t1"], **terminal}
                    self.put(t=st["t"], mute="mute" in terminal)
                log = Path(self.tmp, ".config/herdr/concurrency-log.jsonl")
                log.parent.mkdir(parents=True, exist_ok=True)
                log.write_text("".join(json.dumps({"terminal_id": "t5", "machine": UI.this_machine(), **r}) + "\n" for r in records))
                with unittest.mock.patch.dict(os.environ, env, clear=True):
                    self.assertEqual(pk.driver_identity(args)[0], want, pk.driver_identity(args)[1])
                self.assertEqual(run("dispatch-log.py", "--scope", "9", "--status", "driver", "--pane", "", env=env).returncode, 0 if want else 3)

    def test_the_selftests_lanes_stay_out_of_the_real_log(self):
        run_id = os.urandom(4).hex()             # another run of this test may share the machine
        trial = UI.trial_log(run_id)
        env = self.world("app")
        with unittest.mock.patch.dict(os.environ, env, clear=True):
            ui = UI.App()
            ui.trial = trial
            try:
                ui.close(ui.start("a", ["cat"], self.tmp), force=True)
                self.assertEqual((len(Path(trial).read_text().splitlines()), self.log()), (2, []))
            finally:
                self.assertEqual(UI.drop_trials(ui, [None], run_id), 0)
        self.assertFalse(os.path.exists(trial))


    def test_lanes_answered_in_another_shape_are_not_no_lanes(self):
        self.world("tui")
        ui = UI.Tui()
        for answer in ({"lanes": ["w1:p2"]}, {}, None, "w1:p2", [["w1:p2"]], [None], [""], 0):
            with self.subTest(answer=answer), unittest.mock.patch.object(UI, "on_log", return_value=answer), self.assertRaisesRegex(UI.Stop, "did not list"):
                ui.open_lanes()
        with unittest.mock.patch.object(UI, "on_log", return_value=["w1:p2"]):
            self.assertEqual(ui.open_lanes(), {"w1:p2"})

    def test_the_selftest_leaves_a_real_outbox_alone(self):
        box = Path(self.tmp, "real")
        box.mkdir()
        for name, doc in (("pk-real", {"id": "pk-real"}), ("pk-real.state", {"status": "open"})):
            (box / f"{name}.json").write_text(json.dumps(doc))
        before = sorted(os.listdir(box))
        with unittest.mock.patch.dict(os.environ, {**self.world("app"), "PACKET_OUTBOX": str(box)}, clear=True):
            with contextlib.suppress(UI.Stop):
                UI.try_post("0123abcd")
        self.assertEqual(sorted(os.listdir(box)), before)

    def test_a_drivers_card_reaches_the_queue(self):
        """The selftest runs the same step in a real terminal of the app."""
        for parent, sent in ((None, True), ("t1", False)):
            env = {**self.world("app"), "HC_TERMINAL_ID": "t5"}
            st = self.now()
            self.put(t={**st["t"], "t5": {**st["t"]["t1"], "parent": parent}})
            with self.subTest(parent=parent), unittest.mock.patch.dict(os.environ, env, clear=True):
                with contextlib.nullcontext() if sent else self.assertRaisesRegex(UI.Stop, "started by terminal t1"):
                    UI.try_post("0123abcd")

    def test_an_answer_of_another_shape_makes_nobody_a_driver(self):
        pk, right = load("packet.py"), {"address": "t5", "state": "live", "parent": None, "labels": {}}
        for answer, want in ((right, True), ([right], False), ([], False), ("t5", False), (None, False), (7, False), ({"terminal": right}, False),
                             ({**right, "address": "t6"}, False), ({**right, "address": ["t5"]}, False), ({**right, "address": None}, False)):
            with self.subTest(answer=answer):
                env = {**self.world("app"), "HC_TERMINAL_ID": "t5"}
                hc = Path(self.tmp, "hc")
                hc.write_text("#!/bin/sh\ncat <<'X'\n" + json.dumps(answer) + "\nX\n")
                with unittest.mock.patch.dict(os.environ, env, clear=True):
                    got, why = pk.driver_identity(type("A", (), {"driver": True}))
                self.assertEqual(got, want, why)


    def test_the_reason_that_stopped_a_send_is_the_one_told(self):
        """The app fails to answer once, then answers: what is printed is that failure, not the second answer."""
        from test_packet import Stub, old_item
        repo, box = os.path.join(self.tmp, "repo"), os.path.join(self.tmp, "box")
        subprocess.run(["git", "init", "-q", repo], check=True)
        subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "x"], check=True)
        q, calls = Stub(), Path(self.tmp, "calls")
        self.addCleanup(q.stop)
        env = {**self.world("app"), "HC_TERMINAL_ID": "t5", "DECISION_QUEUE_URL": q.url}
        old_item(repo, env, box=box, pid="pk-0123abcd")
        for args, fails, rc in ((["flush"], 1, 1), (["flush"], 2, 1), (["close", "pk-0123abcd"], 1, 0)):      # flush, its own second look, an event
            with self.subTest(args=args[0]):
                calls.write_text("")
                Path(self.tmp, "hc").write_text(f"""#!/bin/sh
echo >> '{calls}'
[ $(wc -l < '{calls}') -eq {fails} ] && {{ echo the app is restarting >&2; exit 1; }}
echo '{{"address": "t5", "state": "live", "parent": null, "labels": {{}}}}'
""")
                p = run("packet.py", *args, "--driver", "--outbox", box, cwd=repo, env=env)
                self.assertEqual((p.returncode, q.posts), (rc, []), p.stderr)
                self.assertIn("the app is restarting", p.stdout + p.stderr)
                self.assertEqual(len(calls.read_text()), fails, "asked again only to say why")


class LogRecords(Base):
    def test_terminal_ids_and_old_records(self):
        log = os.path.join(self.tmp, ".config/herdr/concurrency-log.jsonl")
        env = {**self.world("app"), "CLAUDE_CODE_SESSION_ID": "s1"}
        add = lambda *a, rc=0, e=env: self.assertEqual(run("dispatch-log.py", "--scope", "9", *a, env=e).returncode, rc, a)
        add("--task", "old", "--status", "dispatched", "--pane", "w1:p2")
        add("--task", "new", "--status", "dispatched", "--terminal", "t9")
        add("--task", "far", "--status", "dispatched", "--terminal", "box/t9")
        add("--task", "x", "--status", "dispatched", rc=2)
        add("--task", "x", "--status", "dispatched", "--pane", "w1:p2", "--terminal", "t9", rc=2)
        rows = [json.loads(x) for x in Path(log).read_text().splitlines()]
        self.assertEqual([(r["pane_id"], r.get("terminal_id")) for r in rows], [("w1:p2", None), (None, "t9"), (None, "t9")])
        self.assertEqual(rows[2]["machine"], "box")
        pk = load("packet.py")
        self.assertEqual(pk.latest_record("w1:p2", path=log)[0]["task"], "old")
        self.assertEqual(pk.latest_record("t9", path=log)[0]["task"], "new")
        args = type("A", (), {"driver": True})
        for term, want in (("t9", False), ("t1", True)):
            with unittest.mock.patch.dict(os.environ, {**env, "HC_TERMINAL_ID": term}, clear=True):
                self.assertEqual(pk.driver_identity(args)[0], want, term)
        add("--status", "driver", "--pane", "")                                   # the skills' own command, in the app
        add("--status", "driver", "--pane", "", rc=3, e={**env, "HC_TERMINAL_ID": "t9"})   # a lane may not register
        self.assertEqual(pk.latest_record("t1", path=log)[0]["kind"], "driver")


# ---------- no direct calls ----------------------------------------------------------------

PROGRAMS = {"herdr", "hc", "herdr-app"}
SHELL = re.compile(r"(?:^|[;&|(`]|\$\(|\b(?:exec|env|then|do|else|if|!|xargs|nohup|command)\s)\s*(?:\S*/)?(herdr|hc|herdr-app)(?=\s+[a-z-]|\s*$|\))", re.M)
PRINTS = {"print", "error", "Refused", "Stop", "add_argument", "ArgumentParser", "compile", "search", "sub", "match", "findall"}


def python_calls(text):
    """Lines of Python that name a program: as a word on its own, or first in a shell command given to a call."""
    tree, found = ast.parse(text), []
    base = lambda v: isinstance(v, ast.Constant) and isinstance(v.value, str) and os.path.basename(v.value) in PROGRAMS \
        and "/.config/" not in v.value        # a settings folder, not a program
    pattern = lambda v: isinstance(v, ast.Call) and getattr(v.func, "attr", "") == "compile"
    for n in ast.walk(tree):
        if isinstance(n, (ast.List, ast.Tuple)) and n.elts and base(n.elts[0]) and not any(map(pattern, n.elts[1:])):
            found.append(n.lineno)
        elif isinstance(n, (ast.Assign, ast.Return, ast.AnnAssign, ast.NamedExpr)) and n.value is not None and base(n.value):
            found.append(n.lineno)
        elif isinstance(n, ast.Call):
            name = getattr(n.func, "attr", getattr(n.func, "id", ""))
            if name in PRINTS:
                continue
            for arg in list(n.args) + [k.value for k in n.keywords]:
                parts = arg.elts if isinstance(arg, (ast.List, ast.Tuple)) else [arg]
                for x in parts:
                    s = x.values[0] if isinstance(x, ast.JoinedStr) and x.values else x
                    if base(x) and x is arg or isinstance(s, ast.Constant) and isinstance(s.value, str) and SHELL.search(re.sub(r"\S*/\.config/\S*", "", s.value)):
                        found.append(n.lineno)
    return sorted(set(found))


def shell_calls(text):
    out = []
    for i, line in enumerate(text.splitlines(), 1):
        code = re.sub(r"(^|\s)#.*", "", line)
        code = re.sub(r"\bcommand -v \S+", "", code)
        code = re.sub(r"\b(echo|printf)\b[^;|&]*", "", code)
        if SHELL.search(code) or re.search(r"=\s*[\"'(]?\s*(?:\S*/)?(herdr|hc|herdr-app)[\"')\s]", code + "\n"):
            out.append(i)
    return out


def direct_calls(name, text):
    first = text.split("\n", 1)[0]
    if name.endswith(".py") or "python" in first:
        return python_calls(text)
    if name.endswith((".sh", ".template")) or re.match(r"#!.*sh\b", first):
        return shell_calls(text)
    if name.endswith((".js", ".mjs", ".ts")):
        return [i for i, x in enumerate(text.splitlines(), 1) if re.search(r"[\"'`](herdr|hc|herdr-app)(?=[\"'`]| [a-z-])", x)]
    return []


def scan(root):
    names = subprocess.run(["git", "-C", root, "ls-files", "-co", "--exclude-standard"], capture_output=True, text=True, check=True).stdout.split("\n")
    found = []
    for n in names:
        if not n or n.startswith(("plans/", "scripts/tests/")) or n == "scripts/herdr-ui.py" or not os.path.isfile(os.path.join(root, n)):
            continue
        try:
            with open(os.path.join(root, n), encoding="utf-8") as f:
                text = f.read()
        except UnicodeDecodeError:
            continue
        found += [f"{n}:{i}" for i in direct_calls(n, text)]
    return found


class NoDirectCalls(unittest.TestCase):
    def test_every_script_goes_through_the_adapter(self):
        self.assertEqual(scan(REPO), [], "use herdr-ui.py: Tui / App / for_address, or `herdr-ui.py terminal ...` from a shell script")

    def test_the_scan_sees_a_new_call(self):
        for name, text in (("a.py", 'import subprocess\nsubprocess.run(["herdr", "pane", "list"])'),
                           ("a.py", 'h = ["herdr"] + x'), ("a.py", 'HC = "hc"'), ("a.py", 'sh("sh", "-c", "cd /x && hc ls --json")'),
                           ("a.py", 'sh(["ssh", host, f"herdr pane get {p}"])'), ("a.py", 'run(["/opt/bin/herdr-app", "ls"])'),
                           ("a.py", 'def f():\n    return shutil.which("hc")'),
                           ("a.sh", "herdr pane list"), ("a.sh", 'x="$(herdr pane get "$p")"'), ("a.sh", "H=(herdr --machine x)"),
                           ("a.sh", "true && hc ls"), ("tool", "#!/usr/bin/env bash\nif herdr pane get x; then :; fi"), ("a.js", 'spawn("hc", ["ls"])')):
            with self.subTest(text=text):
                self.assertTrue(direct_calls(name, text))

    def test_text_about_herdr_is_not_a_call(self):
        for name, text in (("a.py", '"""herdr pane list"""\nprint("herdr --machine x failed")'), ("a.py", 'D = {"herdr": 1}\nx = "herdr" in y'),
                           ("a.py", 'R = [("herdr", re.compile(r"herdr\\s+x"))]\ndef f():\n    return expand("~/.config/herdr")'),
                           ("a.sh", "# herdr pane list"), ("a.sh", 'echo "herdr pane: not installed" >&2'), ("a.sh", "command -v herdr >/dev/null")):
            with self.subTest(text=text):
                self.assertFalse(direct_calls(name, text))

    def test_the_scan_reads_new_files_in_any_folder(self):
        with tempfile.TemporaryDirectory() as t:
            subprocess.run(["git", "init", "-q", t], check=True)
            os.makedirs(t + "/skill/scripts")
            with open(t + "/skill/scripts/new.py", "w") as f:
                f.write('import os\nos.system("herdr pane list")\n')
            self.assertEqual(scan(t), ["skill/scripts/new.py:2"])


if __name__ == "__main__":
    unittest.main()
