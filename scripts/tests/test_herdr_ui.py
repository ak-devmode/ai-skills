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
from pathlib import Path
import unittest
import unittest.mock

from _helpers import REPO, SCRIPTS, load, run

UI = load("herdr-ui.py")
FAKE = "#!" + sys.executable + r''' -IS
import json, os, sys
me, a = os.path.basename(sys.argv[0]), sys.argv[1:]
path = os.environ["FAKE_STATE"]
st = json.load(open(path))
st["calls"].append([me] + a)
T = st["t"]
out, rc = {}, 0
def done():
    json.dump(st, open(path, "w"))
    print(out if isinstance(out, str) else json.dumps({"result": out} if me == "herdr" else out), end="")
    sys.exit(rc)
def typed(t, text):
    T[t]["screen"] += text + "\n" + ("LANE-REPORT " + text + "\n" if "claude" not in text else "\n\u276f \n")
def opt(k, d=None):
    return a[a.index(k) + 1] if k in a else d
if me == "herdr":
    if a[:1] == ["--machine"]:
        a = a[2:]
    pane = lambda p: {"pane_id": p, "tab_id": "w1:t1", "workspace_id": "w1", "label": T[p]["name"], "cwd": T[p]["cwd"],
                      "agent": T[p]["agent"], "agent_status": T[p]["status"]}
    two, p = a[:2], a[2] if len(a) > 2 else ""
    if two == ["workspace", "list"]: out = {"workspaces": [{"workspace_id": "w1", "label": "x"}]}
    elif two == ["tab", "list"]: out = {"tabs": [{"tab_id": "w1:t1", "workspace_id": "w1", "label": "x lanes"}]}
    elif two == ["pane", "list"]: out = {"panes": [pane(x) for x in T]}
    elif two == ["pane", "process-info"]: out = {"process_info": {"shell_pid": 1, "foreground_processes": [{"pid": 1, "name": "zsh"}]}}
    elif two == ["pane", "layout"]: out = {"layout": {"panes": [{"pane_id": x, "rect": {"x": 0, "y": 0, "width": 9, "height": 9}} for x in T]}}
    elif two[0] == "agent" and two[1] == "start":
        T[opt("--pane")].update(agent="claude", status="idle"); typed(opt("--pane"), "claude")
    elif p not in T: rc = 1; print("no such pane", file=sys.stderr)
    elif two == ["pane", "get"]: out = {"pane": pane(p)}
    elif two == ["pane", "read"]: out = T[p]["screen"]
    elif two == ["pane", "rename"]: T[p]["name"] = "" if a[3] == "--clear" else a[3]
    elif two in (["pane", "run"], ["agent", "prompt"]): typed(p, a[3])
elif me == "hc":
    a = [x for x in a if x != "--json"]
    t = a[1] if len(a) > 1 else ""
    view = lambda t: {"address": t, "name": T[t]["name"], "cwd": T[t]["cwd"], "state": T[t]["state"], "parent": "t1"}
    if a[0] == "ls": out = {"terminals": [dict(view(x), status=T[x]["status"]) for x in T]}
    elif a[0] == "machine": out = {"machines": [{"name": "box", "state": "connected"}]}
    elif a[0] == "run":
        new = (opt("--on") + "/" if "--on" in a else "") + "t9"
        claude = a[a.index("--") + 1] == "claude"
        T[new] = {"name": opt("--name"), "cwd": opt("--cwd"), "state": "live", "status": "idle" if claude else None, "agent": claude and "claude-code",
                  "screen": "\u276f \n" if claude else ""}
        out = view(new)
    elif a[0] == "send" or t in T:
        if a[0] == "send": t = a[-2]
        if t not in T: rc = 3; print("no terminal", file=sys.stderr); done()
        if a[0] == "send": typed(t, a[-1])
        elif a[0] == "get": out = dict(view(t), status={"app": T[t]["agent"], "state": T[t]["status"]} if T[t]["agent"] else None)
        elif a[0] == "read": out = T[t]["screen"]
        elif a[0] == "label": T[t]["name"] = a[2].partition("=")[2]
        elif a[0] == "kill": T[t]["state"] = "finished"
        elif a[0] == "rm":
            if T[t]["state"] == "live": rc = 1
            else: del T[t]
    else: rc = 3; print("no terminal", file=sys.stderr)
else:
    out = {"spaces": []}
done()
'''
OWN = {"tui": {"HERDR_ENV": "1", "HERDR_PANE_ID": "w1:p1", "HERDR_WORKSPACE_ID": "w1"}, "app": {"HC_TERMINAL_ID": "t1"}}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.state = os.path.join(self.tmp, "state.json")
        for name in ("herdr", "hc", "herdr-app"):
            with open(os.path.join(self.tmp, name), "w") as f:
                f.write(FAKE)
            os.chmod(f.name, 0o755)

    def world(self, kind):
        """A fresh fake: the caller's own terminal and, in the terminal version, one empty slot of the grid."""
        row = lambda: {"name": "", "cwd": "/x", "state": "live", "status": "unknown", "agent": None, "screen": ""}
        with open(self.state, "w") as f:
            json.dump({"calls": [], "t": {"w1:p1": row(), "w1:p2": row()} if kind == "tui" else {"t1": row()}}, f)
        base = {k: v for k, v in os.environ.items() if not k.startswith(("HERDR_", "HC_"))}
        return {**base, **OWN[kind], "HOME": self.tmp, "FAKE_STATE": self.state, "PATH": self.tmp + os.pathsep + os.environ["PATH"]}

    def calls(self, program=None):
        with open(self.state) as f:
            return [c for c in json.load(f)["calls"] if program in (None, c[0])]

    def ui(self, env, *args, rc=0):
        """One command line of the adapter, in this process: the fakes are the only programs started."""
        out, err = io.StringIO(), io.StringIO()
        with unittest.mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            got = UI.main(list(args))
        self.assertEqual(got, rc, out.getvalue() + err.getvalue())
        return (out if rc == 0 else err).getvalue().strip()


class BothPrograms(Base):
    def lane(self, kind, env, *argv):
        return self.ui(env, "start", "fix-a", "--cwd", self.tmp, *(["--pane", "w1:p2"] if kind == "tui" else []), "--", *argv)

    def test_the_same_steps_in_both(self):
        for kind, other in (("tui", "hc"), ("app", "herdr")):
            for argv in (["cat"], ["claude", "--model", "x"]):
                with self.subTest(kind=kind, argv=argv):
                    env = self.world(kind)
                    lane = self.lane(kind, env, *argv)
                    self.assertEqual(lane, {"tui": "w1:p2", "app": "t9"}[kind])
                    names = lambda: {r.split("\t")[0]: r.split("\t")[2] for r in self.ui(env, "list").splitlines()}
                    self.assertEqual(names()[lane], "fix-a")
                    self.ui(env, "name", lane, "fix-b")
                    self.assertEqual(names()[lane], "fix-b")
                    self.ui(env, "send", lane, "hello")
                    self.assertIn("LANE-REPORT hello", self.ui(env, "read", lane))
                    self.ui(env, "wait", lane, "--output", "LANE-REPORT hello", "--timeout", "5")
                    self.ui(env, "wait", lane, "--output", "never", "--timeout", "0", rc=1)
                    self.ui(env, "close", lane)
                    self.assertFalse(names().get(lane))
                    self.assertFalse(self.calls(other), "only the program the environment names is run")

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
        self.assertEqual((p.returncode, p.stdout.strip(), p.stderr.strip()), (1, '{"result": {}}', "no such pane"))
        self.assertEqual(self.calls(), [["herdr", "--machine", "box", "pane", "get", "nope"]])


class Callers(Base):
    """The scripts that used to name the programs, run in each."""

    def test_lane_signal_status(self):
        ls = load("lane-signal.py")
        for kind, lane in (("tui", "w1:p2"), ("app", "t1")):
            env = self.world(kind)
            with unittest.mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(ls.pane_status(None, lane), "unknown")
                self.assertEqual(ls.pane_status(None, "w9:p9" if kind == "tui" else "t8"), "unreachable")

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


class Replies(Base):
    TAG = "[lane {}/ws/{} pk-12345678] 1"

    def test_reply_goes_only_to_the_terminal_that_asked(self):
        here = UI.this_machine()
        for kind, lane in (("tui", "w1:p2"), ("app", "t9")):
            with self.subTest(kind=kind):
                env = self.world(kind)
                if kind == "app":
                    self.ui(env, "start", "a", "--cwd", "/x", "--", "cat")
                self.ui(env, "reply", lane, self.TAG.format(here, lane))
                sent = len(self.calls())
                for bad in (self.TAG.format(here, "t7"), self.TAG.format(here, "w1:p1"), self.TAG.format("box", lane), "1"):
                    self.assertIn("reply refused", self.ui(env, "reply", lane, bad, rc=1))
                self.assertEqual(len(self.calls()), sent, "nothing is typed anywhere on a refusal")

    def card(self, term, sid="sess-abcdefghijkl"):
        """Make a card in app terminal `term` with packet.py; (env, its reply text)."""
        repo = os.path.join(self.tmp, "repo")
        if not os.path.isdir(repo):
            subprocess.run(["git", "init", "-q", repo], check=True)
            subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "x"], check=True)
        env = {**self.world("app"), "HC_TERMINAL_ID": term, "CLAUDE_CODE_SESSION_ID": sid}
        p = run("packet.py", "new", "--door", "two-way", "--type", "generic", "--title", "Which?", "--unit", "1.1", "--context", "plain words",
                "--option", "a::one", "--option", "b::two", "--recommended", "1", "--blocks", "x", "--range", "HEAD..HEAD", cwd=repo, env=env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        box = os.path.join(repo, ".decision-queue", "outbox")
        docs = [json.loads(Path(box, f).read_text()) for f in os.listdir(box) if not f.endswith(".state.json")]
        return repo, env, next(d for d in docs if d["agent"] in (term, f"session-{sid[:12]}"))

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

    def test_a_card_from_before_terminal_ids_is_still_answered(self):
        repo, env, doc = self.card("")          # no terminal id: the old session-<id> identity
        self.assertTrue(doc["agent"].startswith("session-"))
        self.assertEqual(self.check(repo, {**env, "HC_TERMINAL_ID": "t7"}, doc).returncode, 0)
        p = self.check(repo, {**env, "HC_TERMINAL_ID": "t7", "CLAUDE_CODE_SESSION_ID": "sess-other-one"}, doc)
        self.assertEqual(p.returncode, 1)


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
