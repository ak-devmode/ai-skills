#!/usr/bin/env python3
"""plan_map.py: a driver's plan map beside its terminal in the Herdr app (scope 13.4, Task 4.3).

Approach: dispatch-log.py runs this when a driver registers. The app's mods `nightglass` (the switch above the terminal) and
`planmap` (the map) decide what is needed: the label `planmap=<scope folder>` on the terminal, and in its space a tab named
`Plan map <terminal> <folder's name>` with the mod and its props. Which map is whose is read from the props, so a tab that a person
renamed is found again. A map of the same scope whose driver has ended gives way to the new one.

Usage: plan_map.py --scope S      (in the driver's own terminal)
Exit: 0 it is there, 1 it is not, or not in its place: one line on stderr says why.
"""
import argparse
import importlib.util
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import card_wait  # noqa: E402

_spec = importlib.util.spec_from_file_location("herdr_ui", os.path.join(os.path.dirname(os.path.abspath(__file__)), "herdr-ui.py"))
UI = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(UI)
MOD = "planmap"


def plans_here(cwd):
    """The plans folder of the repo this is in: resolve-plans-dir.sh's, asked for the main checkout, else the repo's own."""
    p = subprocess.run(["git", "-C", cwd, "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True, text=True, timeout=30)
    main = os.path.dirname(p.stdout.strip()) if p.returncode == 0 else cwd
    p = subprocess.run(["bash", os.path.join(UI.HERE, "resolve-plans-dir.sh"), main], capture_output=True, text=True, timeout=30)
    home = p.stdout.strip() if p.returncode == 0 else os.path.join(main, "plans") if p.returncode == 3 else ""
    return [home] if os.path.isdir(home) else []


def scope_folder(scope, cwd):
    """The folder of a scope as a driver names it: `13`, `13.4`, `13-name`, `<repo>/13`, or a path to it or to a plan in it."""
    number = UI.load("close_check").number
    path = os.path.realpath(os.path.join(cwd, os.path.expanduser(scope)))
    if "/" in scope and os.path.exists(path):
        path = path if os.path.isdir(path) else os.path.dirname(path)
        up = os.path.dirname(path)
        if not any(os.path.isfile(os.path.join(d, "PLANS-INDEX.md")) for d in (up, os.path.dirname(up))):
            raise UI.Stop(f"{path} is no scope's folder")
        return path
    repo, _, name = scope.strip("/").rpartition("/")
    found = set()
    for home in card_wait.plans_of(repo) if repo else plans_here(cwd):
        dirs = lambda d: [e for e in os.scandir(d) if e.is_dir() and e.name != "archive" and not e.name.startswith(".")]
        top = dirs(home)
        all_ = top + [e for d in top if not number(d.name) for e in dirs(d.path)]       # a program's folder holds scopes too
        bare = re.fullmatch(r"\d+(\.\d+)*", name)
        found |= {os.path.realpath(e.path) for e in all_ if e.name == name or bare and number(e.name) == number(name)}
    if len(found) != 1:
        raise UI.Stop(f"more than one folder of scope {scope}: {', '.join(sorted(found))}" if found else f"no folder of scope {scope} in the plans of this repo: name it by its path")
    return found.pop()


def maps(ui, space):
    """[(tab, its driver, its scope folder)] of the maps in a space, and where each terminal of it is: {terminal: place, 1 = first}."""
    got, at = [], {}
    for n, (tab, panes) in enumerate(ui.layout(space), 1):
        for _, c in panes:
            if c.get("terminal"):
                at[c["terminal"]] = n
            elif c.get("mod") == MOD and len(panes) == 1:
                props = c.get("props") or {}
                got.append((tab["id"], props.get("driver"), props.get("scope")))
    return got, at


def ended(ui, term):
    """Whether a map's driver is known to have ended. No answer is not that."""
    if not isinstance(term, str) or not UI.TERMINAL.fullmatch(term):
        return False
    return ui.gone(term) or ui.get(term)["state"] != "live"


def show(scope):
    me = (os.environ.get("HC_TERMINAL_ID") or "").strip()
    if UI.clash() or not me or os.environ.get("HERDR_PANE_ID"):
        raise UI.Stop(UI.clash() or "this is no terminal of the Herdr app")
    home = os.environ.get("HERDR_APP_HOME") or os.path.expanduser("~/.config/herdr-app")
    if not os.path.isdir(os.path.join(home, "mods", MOD)):
        raise UI.Stop(f"the Herdr app here has no mod {MOD}")
    folder, ui = scope_folder(scope, os.getcwd()), UI.App()
    if (ui.get(me).get("labels") or {}).get(UI.LANE_LABEL):
        raise UI.Stop(f"{me} is a lane, and only a driver has a map")
    space = ui.space(None, UI.full(me))
    if not space:
        raise UI.Stop("no space of a Herdr window here shows this terminal")
    with UI.slots().Lock():             # two registrations at once make one map
        UI.run_json(["hc", "label", "--json", me, f"{MOD}={folder}"])       # first: with it the switch makes the tab at a press, should this fail
        there, at = maps(ui, space["id"])
        if any((driver, of) == (me, folder) for _, driver, of in there):
            return
        old = [tab for tab, driver, of in there if of == folder and driver != me and ended(ui, driver)]
        made = ui.made("tab.new", ("tab", "pane"), "--name", f"Plan map {me} {os.path.basename(folder)}", "--space", space["id"], "--mod", MOD,
                       "--props", UI.json.dumps({"driver": me, "scope": folder}), "--focus", "false")
        try:
            ui.do("tab.move", "--id", made["tab"], "--index", str(at[me] + 1))
            for tab in old:
                ui.do("tab.close", "--id", tab)
        except (UI.Stop, KeyError) as exc:
            raise UI.Stop(f"the plan map is there, but last in its space or beside an old one: {exc}")


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--scope", required=True)
    try:
        show(ap.parse_args(argv).scope)
    except (UI.Stop, OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError, card_wait.vl.ContractError) as exc:
        said = " ".join((str(exc) if isinstance(exc, UI.Stop) else f"{type(exc).__name__}: {exc}").split())
        print(said if said.startswith("the plan map") else f"no plan map: {said}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
