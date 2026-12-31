#!/usr/bin/env python3
"""close_check.py: what a terminal would leave behind if it were closed now (scope 13.3).

Approach: op_left runs on the terminal's own machine (snapshot_lib.Host, so only this file and snapshot_lib may be used) and
returns every reason against closing it; open_cards asks the queue from here. Neither ever answers "probably fine": what cannot
be read is a reason like any other. herdr-ui.py puts them together and is the only caller; this is no command.

`finished` False (an abandoned lane, a helper) skips the done signal and the hand-back, and nothing else.
"""
import datetime
import json
import os
import re
import socket
import subprocess
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from snapshot_lib import serve  # noqa: E402

STORE = "~/.local/state/decision-queue"          # card.py's folders
UNSENT = {"outbox": "a card or answer that is not sent", "refused": "a write the queue refused", "unshown": "an answer it has not been shown"}
CLEAN_CLOSED = ("closed", "stale")               # packet.py: a packet nobody waits for any more


def git(folder, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    p = subprocess.run(["git", "--no-optional-locks", "-C", folder, *args], capture_output=True, text=True, timeout=60, errors="replace", env={**env, "LC_ALL": "C"})
    return p.returncode, p.stdout, p.stderr.strip()


def top_of(folder):
    """(the top of the folder's repo or '' when it is in none, why that is not known or ''). To git a damaged repo is none either,
    so "not a git repository" is believed only where no `.git` lies above."""
    rc, out, err = git(folder, "rev-parse", "--show-toplevel")
    if not rc and out.strip():
        return out.rstrip("\n"), ""
    at = os.path.realpath(folder)
    while not os.path.lexists(os.path.join(at, ".git")) and at != os.path.dirname(at):
        at = os.path.dirname(at)
    if rc and "not a git repository" in err and not os.path.lexists(os.path.join(at, ".git")):
        return "", ""
    return "", err[:150] or "it names no top folder"


def entries(folder):
    """The names in a folder, [] when there is none. OSError when it cannot be read, or is no folder: glob would call that empty."""
    try:
        return sorted(os.listdir(folder))
    except FileNotFoundError:
        return []


def is_repo(folder):
    try:
        os.lstat(os.path.join(folder, ".git"))
        return True
    except (FileNotFoundError, NotADirectoryError):
        return False


def dirty(folder):
    """Why the repo of `folder` may hold uncommitted work, '' when it holds none. A folder that is gone holds none. One that is in
    no repo is judged by the repos directly in it, as with a session started above several."""
    if not os.path.isdir(folder):
        return f"{folder} is no folder" if os.path.lexists(folder) else ""
    try:
        repo, unknown = top_of(folder)
        if unknown:
            return f"git does not say what is uncommitted in {folder}: {unknown}"
        tops = [folder] if repo else [x for x in (os.path.join(folder, name) for name in entries(folder)) if is_repo(x)]
        for top in tops:
            rc, out, err = git(top, "status", "--porcelain", "--untracked-files=normal", "--ignore-submodules=none", *([":/"] if top == folder else []))
            if rc or err:           # with exit 0 too: a folder it could not open is only a warning to git
                return f"git does not say what is uncommitted in {top}: {err[:150]}"
            if out.strip():
                rows = out.splitlines()
                return f"uncommitted work in {top}: {rows[0].strip()}" + (f" and {len(rows) - 1} more" if rows[1:] else "")
    except (OSError, subprocess.SubprocessError) as exc:
        return f"git does not say what is uncommitted in {folder}: {exc}"
    return ""


def packets(folder):
    """As dirty(), for the questions packet.py left open in this folder's outbox."""
    try:
        repo, unknown = top_of(folder) if os.path.isdir(folder) else ("", "")
    except (OSError, subprocess.SubprocessError) as exc:
        repo, unknown = "", str(exc)
    if unknown:
        return [f"which packets are open in {folder} is not known: {unknown}"]
    why = []
    for at in sorted({folder, repo or folder}):
        box = os.path.join(at, ".decision-queue", "outbox")
        try:
            names = entries(box)
        except OSError as exc:
            why.append(f"which packets are open in {box} is not known: {exc}")
            continue
        for path in [os.path.join(box, x) for x in names if x.endswith(".json")]:
            if path.endswith(".state.json") or os.path.basename(path).startswith("evt-"):      # an event asks nothing
                continue
            try:
                with open(path[:-5] + ".state.json", encoding="utf-8") as f:
                    status = json.load(f)["status"]
            except (OSError, ValueError, KeyError, TypeError) as exc:
                status = f"unknown ({type(exc).__name__})"
            name = os.path.basename(path)[:-5]
            if status not in CLEAN_CLOSED:
                why.append(f"packet {name} in {at} is {status}")
    return why


def unsent(address):
    """What card.py still holds here for `address` (<machine>/<terminal>)."""
    why = []
    for name, what in UNSENT.items():
        folder = os.path.expanduser(f"{STORE}/{name}")
        try:
            files = [os.path.join(folder, x) for x in sorted(os.listdir(folder)) if x.endswith(".json")]
        except FileNotFoundError:
            continue
        except OSError as exc:
            why.append(f"{folder} cannot be read: {exc}")
            continue
        for path in files:
            try:
                with open(path, encoding="utf-8") as f:
                    by = json.load(f)["by"]
                if not isinstance(by, str):
                    raise TypeError("`by` is no address")
            except FileNotFoundError:
                why.append(f"{path} went while it was read; ask again")
                continue
            except (OSError, ValueError, KeyError, TypeError) as exc:
                why.append(f"{path} cannot be read, so whose it is is not known: {type(exc).__name__}")
                continue
            if by.lower() == address.lower():
                why.append(f"{what}: {path}")
    return why


def when(ts):
    """The seconds of a dispatch log's time, None when it has none."""
    try:
        return datetime.datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


def run_name(scope):
    return os.path.basename(str(scope or "").rstrip("/"))


def written(path, since, what):
    """'' when `path` is a file with something in it from after `since`: a lane before this one may have had the same name. The log
    knows only whole seconds, so what was written within that second may be the earlier lane's."""
    try:
        if not os.path.isfile(path) or not os.path.getsize(path):
            return f"no {what}: {path}"
        with open(path, "rb") as f:
            if not f.read().strip():
                return f"no {what}: {path} is blank"
        return "" if os.path.getmtime(path) >= int(since) + 1 else f"the {what} is older than this lane: {path}"
    except OSError as exc:
        return f"the {what} cannot be read: {exc}"


def signalled(rec, handback):
    since, scope, task = when(rec.get("ts")), run_name(rec.get("scope")), rec.get("task")
    if not (since and scope and task):
        return ["its record does not say its scope, name and start, so whether it is finished is not known"]
    done = next((x for x in (os.path.expanduser(f"~/.cache/lanes/{run}/{task}.done") for run in (scope, number(scope))) if os.path.exists(x)),
                os.path.expanduser(f"~/.cache/lanes/{scope}/{task}.done"))
    why = [written(done, since, "done signal")]
    if not why[0]:
        try:
            with open(done, encoding="utf-8", errors="replace") as f:
                said = f.readline().strip()
        except OSError as exc:
            said = str(exc)
        if not re.match(r"exit=0(\s|$)", said):
            why = [f"its done signal says {said[:80]!r}"]
    return why + [written(os.path.expanduser(handback or f"~/.cache/lane-briefs/{scope}/handback-{task}.md"), since, "hand-back")]


def op_name():
    return socket.gethostname().split(".")[0].lower()


def op_left(address, folders, rec=None, handback=None, finished=True):
    """[reasons] of this machine. `address`: the terminal without its machine; `rec`: the record by which a lane has it."""
    here = sorted({os.path.expanduser(x) for x in folders if x})
    why = [] if here else ["which folder it works in is not known"]
    for folder in here:
        if not os.path.isabs(folder):
            why.append(f"{folder} is not a whole path, so what is uncommitted there is not known")
            continue
        why += [dirty(folder), *packets(folder)]
    why += unsent(f"{socket.gethostname().split('.')[0]}/{address}")
    if finished:
        why += signalled(rec or {}, handback)
    return list(dict.fromkeys(x for x in why if x))


def op_saved(path, scope, since=None):
    """[reasons] why this is not the scope's report, saved: written, committed, and in the scope's own folder of that repo."""
    path = os.path.expanduser(path)
    why = written(path, since or 0, "report")
    if why:
        return [why]
    folder, name = os.path.split(os.path.realpath(path))
    try:
        repo, unknown = top_of(folder)
        if not repo:
            return [f"git does not say whether the report is committed: {unknown}" if unknown else f"the report is in no repo, so it is not committed: {path}"]
        if number(scope) not in [number(x) for x in os.path.relpath(folder, os.path.realpath(repo)).split(os.sep)]:
            return [f"the report is not in a folder of scope {scope}: {path}"]
        if git(folder, "ls-files", "--error-unmatch", "--", name)[0]:
            return [f"the report is not committed: {path}"]
        rc, out, err = git(folder, "status", "--porcelain", "--", name)
    except (OSError, subprocess.SubprocessError) as exc:
        return [f"git does not say whether the report is committed: {exc}"]
    return [f"the report has uncommitted changes: {path}"] if rc or out.strip() else []


def number(scope):
    """The scope's number in whatever a record calls it: `13`, `13.3`, `docs/13`, `13-name`, a path to its plan. None: none."""
    for part in reversed(str(scope or "").rstrip("/").split("/")):
        m = re.match(r"0*(\d+)(?=[._-]|$)", part)
        if m:
            return m[1]
    return None


def one_scope(a, b):
    """Whether two records mean one scope. Two that name different repos (`docs/13`, `app/13`) do not; with no number, no."""
    repo = lambda s: m[1] if (m := re.fullmatch(r"([A-Za-z0-9][\w.-]*)/\d+", str(s or ""))) and m[1] != "plans" else None
    return number(a) is not None and number(a) == number(b) and (not (repo(a) and repo(b)) or repo(a) == repo(b))


def may_be_of(theirs, scope):
    """Whether a lane's record may mean `scope`. One that names no scope may; so may a name with the number anywhere in it."""
    if number(theirs) is None:
        return not str(theirs or "").strip() or number(scope) in [str(int(n)) for n in re.findall(r"\d+", str(theirs))]
    return one_scope(theirs, scope)


def used_one():
    """Whether card.py has used a queue on this machine, which leaves files. What waits in the outbox was not sent, and an empty folder
    is made by looking; so is a turn of null, by a card outside a scope that perhaps never left."""
    for name in ("queues", "asked", "refused", "unshown", "claims", "turns"):
        folder = os.path.expanduser(f"{STORE}/{name}")
        for path in [os.path.join(folder, x) for x in entries(folder) if x.endswith(".json")]:
            if name != "turns":
                return True
            try:
                with open(path, encoding="utf-8") as f:
                    if json.load(f)["turn"] is not None:
                        return True
            except FileNotFoundError:
                continue
            except (ValueError, KeyError, TypeError):
                return True
    return False


def no_queue():
    """Whether this machine has no queue, and so no cards: no address is set, or the file that would name it says `none`, and card.py
    never used one here: then its address is in some other program's settings. A blank or malformed address is not a missing one."""
    if (os.environ.get("DECISION_QUEUE_URL") or "").strip():
        return False
    try:
        with open(os.path.expanduser("~/.config/decision-queue/url"), encoding="utf-8", errors="replace") as f:
            if f.readline().strip() != "none":
                return False
    except FileNotFoundError:
        pass
    return not used_one()


def op_used(address):
    """The queues this machine sent the writes of a terminal to, whatever address its agent, the collector or this session has now.
    A record that cannot be read may be about any terminal, so it raises."""
    folder, by, urls = os.path.expanduser(STORE + "/queues"), f"{socket.gethostname().split('.')[0]}/{address}".lower(), set()
    for path in [os.path.join(folder, x) for x in entries(folder) if x.endswith(".json")]:
        with open(path, encoding="utf-8") as f:
            rec = json.load(f)
        if not (isinstance(rec, dict) and isinstance(rec.get("by"), str) and isinstance(rec.get("url"), str)):
            raise ValueError(f"{path} does not say who used which queue")
        if rec["by"].lower() == by:
            urls.add(rec["url"])
    return sorted(urls)


def op_queue():
    """The address of this machine's queue as card.py reads it, None when it has no queue, "" when that is not clear."""
    if no_queue():
        return None
    url = (os.environ.get("DECISION_QUEUE_URL") or "").strip()
    if not url:
        try:
            with open(os.path.expanduser("~/.config/decision-queue/url"), encoding="utf-8", errors="replace") as f:
                url = f.readline().strip()
        except FileNotFoundError:
            pass
    return url.rstrip("/") if url.startswith(("http://", "https://")) else ""


def one_queue(here, far):
    """Whether two machines' addresses are one queue. An address that means "this computer" is another one on each."""
    host = (urllib.parse.urlsplit(here).hostname or "").lower() if here else ""
    return bool(host) and here.rstrip("/") == (far or "").rstrip("/") and not (host == "localhost" or host == "::1" or host.startswith("127."))


ADDRESS = re.compile(r"[a-z0-9][a-z0-9.-]{0,62}/[A-Za-z0-9][A-Za-z0-9:_-]{0,63}", re.I)       # schemas/card.schema.json: address, scope
SCOPE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}/(?:0|[1-9][0-9]{0,3})")


def fits(pattern, text):
    return isinstance(text, str) and bool(pattern.fullmatch(text))


STATS = {"machines_seen": int, "machines": list, "open": int, "parked": int}


def older(card, url, status, reply):
    """Whether this is the decision queue as it was before it had cards. A bare 404 is not that: a wrong path in the address gives one,
    and so does any other service. It said "not found", where one with cards says `not_found`; it has none of the other new routes
    either, so nothing hides the cards alone; it is healthy at this very address and counts packets as only the queue does."""
    said = (404, "not found")
    if (status, reply.get("error")) != said:
        return False
    status, rulings = card.call("GET", "/api/rulings", url=url)
    if (status, rulings.get("error")) != said:
        return False
    status, well = card.call("GET", "/healthz", url=url)
    if status != 200 or well.get("ok") is not True:
        return False
    status, stats = card.call("GET", "/api/stats", url=url)
    return status == 200 and "error" not in stats and all(type(stats.get(k)) is t for k, t in STATS.items())


def open_cards(card, addresses, scope=None, far=None, used=(), say=lambda line: print(line, file=sys.stderr)):
    """[reasons] from the queue: cards that wait, or whose answer nobody has acted on, asked or owned by one of `addresses`
    (<machine>/<terminal>), or of `scope`. `card`: card.py. `far`: op_queue() of the lane's machine when that is another one: its
    agent raised its cards there, so another queue's answer says nothing about them. `used`: op_used() of the terminal, for the same reason."""
    try:
        unknown = "whether it has an open card is not known: "
        url = card.queue_url()                           # read once: what is compared is what is asked
        if far is not None and not one_queue(url, far):
            return [unknown + "the lane's machine has a queue, and this one's is another, or is not set"]
        if any(url != u for u in used):
            return [unknown + "it wrote to another queue than this session's: " + ", ".join(used)]
        if not url:
            return [] if no_queue() else [unknown + "the queue's address is blank or not an address, or this machine has used one that is not set here"]
        status, reply = card.call("GET", "/api/cards?" + urllib.parse.urlencode({"state": card.WAITING}), url=url)
        if older(card, url, status, reply):
            say("the queue is older than the cards, so there are none")
            return []
        if status != 200 or "cards" not in reply or "error" in reply or "more" in reply or not (isinstance(reply.get("now"), str) and reply["now"]):
            return [unknown + "the queue gave no list of cards"]
        want, why = {a.lower() for a in addresses}, []
        if not isinstance(reply["cards"], list):
            raise TypeError("the cards are no list")
        for c in reply["cards"]:
            if not all(isinstance(c[k], str) and c[k].strip() for k in ("id", "state")) or not fits(SCOPE, c["scope"]) \
                    or not fits(ADDRESS, c["asked_by"]) or not (c["owner"] is None or fits(ADDRESS, c["owner"])):
                raise TypeError("a card does not say whose it is")
            if c["state"] not in card.WAITING.split(","):
                raise TypeError(f"a card is {c['state'][:20]}, which was not asked for")
            theirs = {(c[k] or "").lower() for k in ("asked_by", "owner")}
            if theirs & want or scope and one_scope(c["scope"], scope):
                why.append(f"card {c['id']} is {c['state']}")
        return why
    except (OSError, KeyError, TypeError, AttributeError) as exc:
        return [f"whether it has an open card is not known: {type(exc).__name__}: {exc}"]


if __name__ == "__main__":
    served = serve(sys.argv[1:], globals())
    if served is None:
        print("close_check.py is not a command: use herdr-ui.py finished LANE", file=sys.stderr)
        served = 2
    sys.exit(served)
