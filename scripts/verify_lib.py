"""verify_lib.py — shared by verify-run.py and verdict-gate.py (and resolve-identifiers.py
for messages). Not a CLI.

Approach: one parser for finish-conditions.md, one message formatter, one verified JSONL
appender — so the runner and the gate cannot disagree about what a row or a record is.
Every rule here is from templates/verify-contracts.md; section numbers are cited inline.
"""

import contextlib
import fcntl
import glob
import hashlib
import json
import os
import re
import shlex
import sys

SCHEMA = "verify/1"
CONTRACT = "templates/verify-contracts.md"
COLUMNS = ("check_id", "deliverable", "owner", "class", "check", "repo", "dir", "env",
           "timeout", "rung", "unreachable_ok", "evidence")
DEFAULT_TIMEOUT = 120
RESULTS = ("pass", "fail", "inconclusive", "verified-unreachable")
ORDER = {"fail": 0, "inconclusive": 1, "verified-unreachable": 2, "pass": 3}  # §5.1
EXIT_PASS, EXIT_FAIL, EXIT_USAGE, EXIT_EVAL = 0, 1, 2, 3                     # §5.5
JUDGE_LINE = re.compile(r"^(codex|claude-fallback|claude-lean|none) \S.*$")               # §4.6
# §5.4: advisory until BLOCKING_AFTER real scopes pass cleanly — then Alex flips this to
# "blocking". `plans-index.py gate-count` (printed by /closeout) is the reminder.
GATE_MODE = "advisory"
BLOCKING_AFTER = 5
# §5.4.2: a graph can run blocking ahead of the fleet flip with a `**Gate mode:** blocking`
# line in its plans/README.md or PLANS-INDEX.md (kalpa-iris, 2026-09-29 — code nobody reads
# needs a gate that stops).
GATE_MODE_LINE = re.compile(r"^\*\*Gate mode:\*\*[ \t]*(.*?)[ \t]*$", re.M)
# Finish-table `repo` cells are paths under this root (§3.2). Tests point it elsewhere.
PROJECTS = os.environ.get("VERIFY_PROJECTS", os.path.expanduser("~/Projects"))


def _git_lines(path, *args):
    import subprocess
    p = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True)
    return p.stdout.splitlines() if p.returncode == 0 else []


# a worktree beside its repo: `<repo>.worktrees/<name>` (149.2 logged supply-chain's 4 rounds so)
WORKTREE_KEY = re.compile(r"\.worktrees/.+$")


# The columns that do not change what a check runs or what a pass means: the row's name, the
# artifact it leaves behind, and `unreachable_ok`, which the gate reads from the current row.
NOT_INPUTS = ("check_id", "evidence", "unreachable_ok")


def row_inputs(row):
    """A parsed row's inputs, as `verify-run.py` records them and `verdict-gate.py` compares them
    (§4.3, §5.2). Every column counts unless NOT_INPUTS names it, so a new one is compared from
    the start. The owner counts as its unit: that picks VERIFY_UNIT, the base and the head."""
    return {c: row[c].split("/")[0] if c == "owner" else row[c] for c in COLUMNS if c not in NOT_INPUTS}


def canonical_key(key, projects=None):
    """A logged repo key as its primary checkout's key, so one repo's records count together
    however a review reached it (review adhoc-06). A live path resolves through git (its common
    dir's owner); a gone worktree by its `<repo>.worktrees/<name>` name. Older logs keyed a
    worktree by its path. Shared by review.py and verdict-gate.py."""
    if not key:
        return key
    projects = projects or PROJECTS
    path = os.path.join(projects, key)
    if not os.path.isdir(path):
        return WORKTREE_KEY.sub("", key)
    common = _git_lines(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
    main = os.path.dirname(common[0]) if common else path
    rel = os.path.relpath(os.path.realpath(main), os.path.realpath(projects))
    return os.path.basename(os.path.realpath(main)) if rel.startswith("..") else rel


def repo_identity(path):
    """The realpath of the repo's common git dir for any checkout of it, or None."""
    out = _git_lines(path, "rev-parse", "--path-format=absolute", "--git-common-dir") if path and \
        os.path.isdir(path) else []
    return os.path.realpath(out[0]) if len(out) == 1 else None


def checkout_of(path, main):
    """(toplevel, linked) when `path` sits in a checkout of the repo whose main checkout is
    `main` — the main checkout itself (linked False) or a linked worktree of it (linked True) —
    else None. Matched by git identity (the common dir), never by name."""
    d = os.path.abspath(path)
    while d != os.path.dirname(d) and not os.path.isdir(d):
        d = os.path.dirname(d)
    out = _git_lines(d, "rev-parse", "--path-format=absolute", "--show-toplevel", "--git-common-dir")
    if len(out) != 2:
        return None
    top, common = os.path.realpath(out[0]), os.path.realpath(out[1])
    owner = os.path.dirname(common) if os.path.basename(common) == ".git" else None
    if not owner or owner != os.path.realpath(main):
        return None
    return top, owner != top


_CURRENT = object()  # repo_root's cwd default: the directory the command runs in


def explicit_checkouts(at=None):
    """`at`, then every path in $VERIFY_AT (os.pathsep between them): a unit whose PRs are open
    in several repos names one checkout per repo. The first that is of a repo is its checkout."""
    return ([at] if at else []) + [p for p in os.environ.get("VERIFY_AT", "").split(os.pathsep) if p]


def require_at_matches(projects, repos, at=None):
    """Every explicit checkout (`at` and $VERIFY_AT) must be a checkout of one of the run's
    repos: one that matches none would quietly verify every repo from its main checkout
    (review adhoc-r3-02). In a multi-repo run each applies to its own repo and the rest fall
    through. Raises ContractError; no explicit checkout is no check."""
    repos = sorted({r for r in repos if r})
    for path in explicit_checkouts(at):
        if not any(checkout_of(path, os.path.join(projects, r)) for r in repos):
            raise ContractError(message("ERROR", "the checkout to verify from is not one of this run's repos",
                                        f"a checkout of {', '.join(repos) or 'a repo the run reads'}", str(path),
                                        "--at / VERIFY_AT", "environment",
                                        "point --at or VERIFY_AT at a checkout of the unit's repo, or unset it",
                                        f"{CONTRACT} §3.2.2"))


def repo_root(projects, repo, scope=None, at=None, cwd=_CURRENT):
    """Where a `repo` is read from (§3.2.1) — the first of these that applies:
    1. an explicit checkout (the gate's --at, then $VERIFY_AT's), when it is one of that repo;
    2. the linked git worktree the scope folder sits in, when it is one of that repo — a herdr
       scope lives under ~/.herdr/worktrees/, and its main checkout is usually on another
       branch (kalpa-iris scope 1: an empty range and 45 phantom blocks);
    3. `cwd`, the checkout the command runs in, when it is one of that repo: a lane records its
       reviews in the driver's scope folder, in the main checkout, while its commits sit on its
       own worktree's branch (kalpa-iris 13: read from the main checkout's branch, every fix
       sent the gate into a squash search that grew to 6–7 GB);
    4. `<projects>/<repo>`, the main checkout.
    Every match is by git identity (the common dir), never by name. An `at` or `cwd` that is
    not a checkout of the repo falls through: the caller asked about a different repo.
    $VERIFY_AT is always read and `cwd` defaults to the current directory, so verify-run.py, judge.py
    and verdict-gate.py pick the same checkout from the same place (review adhoc-01: a runner
    reading main while the gate read the lane passed main's evidence for the lane's code).
    `cwd=None` turns rule 3 off."""
    main = os.path.join(projects, repo)
    if cwd is _CURRENT:
        cwd = os.getcwd()
    named = explicit_checkouts(at)
    for path in named:
        # an explicit checkout is never guessed at: a typo or a removed worktree must not
        # quietly verify another checkout (review adhoc-r2-01)
        if not os.path.isdir(path) or len(_git_lines(path, "rev-parse", "--show-toplevel")) != 1:
            raise ContractError(message("ERROR", "the checkout to verify from is not a git checkout",
                                        "an existing git checkout (--at or $VERIFY_AT)", str(path),
                                        "--at / VERIFY_AT", "environment",
                                        "point --at or VERIFY_AT at the lane's worktree, or unset it",
                                        f"{CONTRACT} §3.2.2"))
    for path in named:
        hit = checkout_of(path, main)
        if hit:
            return hit[0]
    if scope:
        hit = checkout_of(scope, main)
        if hit and hit[1]:
            return hit[0]
    if cwd:
        hit = checkout_of(cwd, main)
        if hit:
            return hit[0]
    return main


def gate_mode(scope_dir):
    """The mode the gate runs in for this scope: the nearest plans dir's `**Gate mode:**`
    line — in plans/README.md (where graph prose lives once the index is generated, scope
    9), else in PLANS-INDEX.md — else GATE_MODE. Walks up at most three levels, which covers
    plans/{N}/, plans/archive/{N}/ and plans/{program}/archive/{N}/. A plans dir is one with
    a PLANS-INDEX.md or a README.md declaring `**Index render:**`."""
    d = os.path.realpath(scope_dir)
    for _ in range(3):
        d = os.path.dirname(d)
        texts = {}
        for name in ("README.md", "PLANS-INDEX.md"):
            path = os.path.join(d, name)
            if os.path.isfile(path):
                with open(path, encoding="utf-8") as fh:
                    texts[path] = fh.read()
        readme = texts.get(os.path.join(d, "README.md"), "")
        if os.path.join(d, "PLANS-INDEX.md") not in texts and "**Index render:**" not in readme:
            continue
        for path, text in texts.items():
            m = GATE_MODE_LINE.search(text)
            if m is None:
                continue
            if m.group(1) not in ("blocking", "advisory"):
                # a typo must never quietly downgrade a blocking graph (review adhoc-02)
                raise ContractError(message(
                    "ERROR", "the plans dir declares an unknown gate mode", "**Gate mode:** blocking | advisory",
                    repr(m.group(1)), path, "code", "fix the **Gate mode:** line", f"{CONTRACT} §5.4.2"))
            return m.group(1)
        return GATE_MODE
    return GATE_MODE


# ---------- §7 where a unit's verify evidence lives ----------------------------------

PUBLIC_REMOTES = {"ak-devmode/ai-skills", "garrytan/gstack"}  # §7.1 denylist, lower case
EVIDENCE_LINE = re.compile(r"^\*\*Evidence:\*\*[ \t]*(.*?)[ \t]*$", re.M)
EVIDENCE_PATH = re.compile(r"^[\w-][\w.-]*(/[\w-][\w.-]*)*/?$")  # relative, no `.`-led part, so no `..`


def destination(file_path):
    """(toplevel or None, 'owner/repo' or None) of the repo a file is, or would be, written into:
    the file's real path, so a symlink is judged by its target.
    No toplevel means git said there is no repo; any other git failure raises, since the file may
    well be in one. A toplevel with None is a repo whose origin could not be read or parsed: unknown, never
    private. Callers go through not_private(), which refuses it. Lower case: GitHub ignores case."""
    d = os.path.dirname(os.path.realpath(file_path))
    while not os.path.isdir(d):
        d = os.path.dirname(d)
    import subprocess
    try:
        p = subprocess.run(["git", "-C", d, "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                           env=dict(os.environ, LC_ALL="C"))
        code, out, err = p.returncode, p.stdout.splitlines(), p.stderr.strip()
    except OSError as exc:
        code, out, err = None, [], str(exc)
    # "(or any": the discovery found nothing. A `.git` file naming a lost gitdir says only "not a git repository: X"
    if code == 128 and err.startswith("fatal: not a git repository (or any"):
        return None, None
    if code != 0 or len(out) != 1:
        raise ContractError(message(
            "BLOCK", "git could not tell which repo a file is in", "a toplevel, or a clean `not a git repository`",
            err or f"exit {code}, {len(out)} lines", d, "environment",
            "fix what git reports there, then re-run", f"{CONTRACT} §7.4"))
    url = (_git_lines(out[0], "remote", "get-url", "origin") or [""])[0]
    m = re.search(r"[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", url)
    return os.path.realpath(out[0]), (m.group(1).lower() if m else None)


def not_private(top, slug):
    """Why a destination() may not hold private evidence, or None when it may. Fails closed: no
    repo and an unresolved origin are refusals, distinct from a resolved public one."""
    if top is None:
        return "outside any git repo"
    if slug is None:
        return f"in {top}, whose `origin` remote could not be resolved to an owner/repo"
    return f"in public repo {slug}" if slug in PUBLIC_REMOTES else None


def evidence_home(scope):
    """The path finish-conditions.md's `**Evidence:**` line declares (§7.4), or None without one.
    A repeated line raises; an empty value is returned as declared, and evidence_dir refuses it."""
    table = os.path.join(scope, "finish-conditions.md")
    if not os.path.isfile(table):
        return None
    with open(table, encoding="utf-8") as fh:
        found = EVIDENCE_LINE.findall(fh.read())
    if not found:
        return None
    if len(found) != 1:
        raise ContractError(message(
            "BLOCK", "the scope declares more than one evidence home", "one line `**Evidence:** <path relative to "
            "the projects root>`", " · ".join(found), table, "code",
            "fix the **Evidence:** line", f"{CONTRACT} §7.4"))
    return found[0].rstrip("/")


def private_home(home, projects, where):
    """The directory a declared `home` names under the projects root; raises unless it is a plain
    relative path inside a git repo whose origin resolves and is not public. `where` is the file
    that declares it."""
    path = os.path.join(projects or PROJECTS, home)
    if EVIDENCE_PATH.match(home):
        why = not_private(*destination(os.path.join(path, "x")))
        why = why and f"{path} is {why}"
    else:
        why = "not a plain relative path"
    if why:
        raise ContractError(message(
            "BLOCK", "the scope's evidence home is not a private repo", "a directory inside a private git repo, "
            "as a path relative to the projects root", why if home else "empty", where, "code",
            "point **Evidence:** at a private repo that is cloned here, with an `origin` remote", f"{CONTRACT} §7.4"))
    return path


def evidence_dir(scope, projects=None):
    """The one resolver of where a scope's verdict logs, judge answers and verify reports live
    (§7.4): the declared private home, else `<scope>/artifacts`. A home outside any git repo, in a
    public one or in one whose origin is unresolved raises — never a fallback to artifacts/. The directory may not exist yet."""
    home = evidence_home(scope)
    if home is None:
        return os.path.join(scope, "artifacts")
    return private_home(home, projects, os.path.join(scope, "finish-conditions.md"))


def private_file(path, where):
    """The real path of a file about to receive evidence text; raises unless that target is in a
    private repo (§7.4). Write to the returned path: it no longer goes through a symlink."""
    real = os.path.realpath(path)
    why = not_private(*destination(real))
    if why:
        raise ContractError(message(
            "BLOCK", "evidence text refused: its real destination is not a private repo", "a file inside a private "
            "git repo, symlinks resolved", f"{path} is {real}, {why}", where, "code",
            "replace the symlink with a real file in the evidence home, or fix the repo's origin",
            f"{CONTRACT} §7.4"))
    return real


def evidence_file(scope, name, projects=None):
    """Where to write the evidence file `name` of a scope: checked by private_file when the scope
    declares a home, else a plain path in artifacts/."""
    path = os.path.join(evidence_dir(scope, projects), name)
    return private_file(path, os.path.join(scope, "finish-conditions.md")) if evidence_home(scope) else path


def private_todo(scope, projects=None):
    """The project's private TO-DO.md (§7.4), checked by private_file, or None for a scope with no
    declared home. It sits beside the homes, one per project, so a lever's second sighting is
    counted across scopes."""
    if evidence_home(scope) is None:
        return None
    parent = os.path.dirname(evidence_dir(scope, projects))
    return private_file(os.path.join(parent, "TO-DO.md"), os.path.join(scope, "finish-conditions.md"))


def refuse_public_scratch(scope, path):
    """Raise when scratch that quotes evidence (a judge prompt) would land in a repo that is not
    private, for a scope with a declared home. Outside any git repo is fine: nothing commits it."""
    if evidence_home(scope) and destination(path)[0]:
        private_file(path, os.path.join(scope, "finish-conditions.md"))


@contextlib.contextmanager
def locked(path):
    """Hold the exclusive lock of `path` across a read-merge-write. One lock file per real
    destination, however it is spelled, in $VERIFY_LOCK_DIR (default ~/.cache/verify/locks): outside
    every repo, so it is never removed (the ship_lib.prblock_edit pattern). A lock that cannot be
    taken raises: nothing is written without it. Not re-entrant."""
    name = hashlib.sha256(os.path.realpath(path).encode()).hexdigest()[:16] + ".lock"
    try:
        locks = os.path.expanduser(os.environ.get("VERIFY_LOCK_DIR") or "~/.cache/verify/locks")
        os.makedirs(locks, exist_ok=True)
        fh = open(os.path.join(locks, name), "a")
    except OSError as exc:
        raise ContractError(message("ERROR", "the file's lock could not be taken, nothing was written to it",
                                    "a writable lock directory", str(exc), path, "environment",
                                    "fix the cause, then run the same command again", f"{CONTRACT} §7.4"))
    with fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        yield


def todo_has_item(scope, finding_id, open_only):
    """True when a TO-DO item line (`- [ ] …`, or also `- [x] …` unless open_only) opens
    with the marker `[review <finding_id>]` followed by the work left, in the project's TO-DO.md — or, when not open_only, its
    archive, where a closed item moves. The file is beside PLANS-INDEX.md, at most three
    levels above the scope. The ID is the link: free text can't tie an item to a finding,
    a substring matched an unrelated task and prose matched nothing real (review adhoc
    r1-03 → r2-01 → r3-01, the §5.1 three-rounds stop — Alex chose the ID link)."""
    finding_id = finding_id.strip()
    if not finding_id:
        return False
    box = r"\[ \]" if open_only else r"\[[ xX]\]"
    # the marker leads the item and text follows it: an ID merely mentioned in another
    # task, or a bare marker with no work described, is not a follow-up (review adhoc-r4-01)
    item = re.compile(rf"^\s*[-*] {box} (?:\*\*)?\[review {re.escape(finding_id)}\](?:\*\*)?[ \t]+\S", re.M)
    d = os.path.realpath(scope)
    for _ in range(3):
        d = os.path.dirname(d)
        todo = os.path.join(d, "TO-DO.md")
        if os.path.isfile(todo):
            files = [todo] + ([] if open_only else [os.path.join(d, "archive", "TO-DO-archive.md")])
            for f in files:
                if os.path.isfile(f):
                    with open(f, encoding="utf-8") as fh:
                        if item.search(fh.read()):
                            return True
            return False
    return False


# ---------- §10 message contract ---------------------------------------------------

def message(level, what, expected, found, where, cause, nxt, docs):
    assert cause in ("code", "environment", "tooling"), cause
    return (f"  [{level}] {what}\n"
            f"      expected · {expected}\n"
            f"      found    · {found}\n"
            f"      where    · {where}\n"
            f"      cause    · {cause}\n"
            f"      next     · {nxt}\n"
            f"      docs     · {docs}")


class ContractError(Exception):
    """A malformed contract file or record: exit 3, cause tooling (or code, if the
    author's table is wrong). Carries a ready §10 message."""

    def __init__(self, msg):
        super().__init__(msg)
        self.msg = msg


# ---------- answer schemas -----------------------------------------------------------

_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool}


def schema_problems(doc, schema, path="answer"):
    """Problems with `doc` against the JSON Schema subset our answer schemas use — type (one, or
    one plus "null"), required, additionalProperties: false, enum, items. A type outside the
    subset is a problem, never a pass: an unchecked field would be fail-open. Both answer writers (review.py,
    judge.py) run this before any semantic check, so a wrong container or a missing field
    is exit 3 and never a crash or a partial write (review 5.2-r1-06)."""
    t = schema.get("type")
    if isinstance(t, list):
        # a nullable field (`["string", "null"]`): codex's strict output schemas require every
        # property, so an optional one is written as required-or-null (review-output `reopens`)
        if doc is None and "null" in t:
            return []
        rest = [x for x in t if x != "null"]
        if len(rest) != 1:
            return [f"{path}: schema type {t!r} is not supported"]  # fail closed on a schema we can't read
        return schema_problems(doc, dict(schema, type=rest[0]), path)
    if t is not None and t != "integer" and t not in _TYPES:
        return [f"{path}: schema type {t!r} is not supported"]
    if t == "integer":
        if not isinstance(doc, int) or isinstance(doc, bool):
            return [f"{path} is not an integer"]
    elif t in _TYPES and not isinstance(doc, _TYPES[t]):
        return [f"{path} is not a{'n' if t[0] in 'ao' else ''} {t}"]
    if "enum" in schema and doc not in schema["enum"]:
        return [f"{path} {doc!r} is not one of {schema['enum']}"]
    out = []
    if t == "object":
        props = schema.get("properties", {})
        out += [f"{path} is missing `{k}`" for k in schema.get("required", []) if k not in doc]
        if schema.get("additionalProperties") is False:
            out += [f"{path} has unknown field `{k}`" for k in doc if k not in props]
        for k, sub in props.items():
            if k in doc:
                out += schema_problems(doc[k], sub, f"{path}.{k}")
    elif t == "array" and "items" in schema:
        for i, item in enumerate(doc):
            out += schema_problems(item, schema["items"], f"{path}[{i}]")
    return out


# ---------- §3 finish-condition table ----------------------------------------------

def _cells(line):
    parts = re.split(r"(?<!\\)\|", line.strip())
    cells = []
    for c in parts[1:-1]:
        c = c.strip().replace("\\|", "|")
        if len(c) >= 2 and c.startswith("`") and c.endswith("`"):
            c = c[1:-1]
        cells.append(c)
    return cells


def parse_table(path):
    """Return {"revision": int, "predates": [unit], "rows": [dict], "path": path}.
    Raises ContractError."""
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError as exc:
        raise ContractError(message("ERROR", "cannot read the finish-condition table",
                                    "a readable finish-conditions.md", str(exc), path, "tooling",
                                    "create it with scripts/finish-table.py init", f"{CONTRACT} §3"))
    return parse_table_text(text, path)


def parse_table_text(text, path):
    docs = f"{CONTRACT} §3"
    lines = text.splitlines()
    schema = rev = approved = None
    predates = []
    for line in lines:
        m = re.match(r"^\*\*Schema version:\*\*\s*(\S+)", line)
        if m:
            schema = m.group(1)
        m = re.match(r"^\*\*Revision:\*\*\s*(\S+)", line)
        if m:
            rev = m.group(1)
        m = re.match(r"^\*\*Predates gate:\*\*\s*(.*)$", line)
        if m:
            predates = [u.strip() for u in m.group(1).split(",") if u.strip()]
        m = re.match(r"^\*\*Approved:\*\*\s*(.*)$", line)
        if m:
            approved = m.group(1).strip()
    errors = []
    # The approval line (§3.1.1): `pending`, or `rev N — <who>, <date>`. No line = a table that
    # predates the checkpoint (exempt).
    approved_rev = None
    if approved is not None and approved != "pending":
        m = re.match(r"^rev (\d+) — \S.*$", approved)
        if m:
            approved_rev = int(m.group(1))
        else:
            errors.append(("header", "**Approved:** pending | rev <N> — <who>, <date>", approved))
    if schema != SCHEMA:
        errors.append(("header", f"**Schema version:** {SCHEMA}", schema or "missing"))
    if not (rev or "").isdigit():
        errors.append(("header", "**Revision:** <integer>", rev or "missing"))
    for u in predates:
        if not re.match(r"^\d+(\.\d+)?$", u):
            errors.append(("header", "**Predates gate:** plan numbers `N.P` (`N` standalone), comma-separated", u))

    rows, header_at = [], None
    for i, line in enumerate(lines):
        if header_at is None:
            if line.strip().startswith("|") and _cells(line)[:1] == ["check_id"]:
                header_at = i
                if tuple(_cells(line)) != COLUMNS:
                    errors.append((f"line {i + 1}", " | ".join(COLUMNS), " | ".join(_cells(line))))
            continue
        if i == header_at + 1:
            continue  # separator
        if not line.strip().startswith("|"):
            break
        cells = _cells(line)
        where = f"line {i + 1}"
        if len(cells) != len(COLUMNS):
            errors.append((where, f"{len(COLUMNS)} cells", f"{len(cells)} (an unescaped `|`? write `\\|`)"))
            continue
        row = dict(zip(COLUMNS, cells))
        row["_line"] = i + 1
        errors.extend(_validate_row(row, where))
        rows.append(row)
    if header_at is None:
        errors.append(("table", "a table whose first column is `check_id`", "none"))
    ids = [r["check_id"] for r in rows]
    for dup in sorted({x for x in ids if ids.count(x) > 1}):
        errors.append(("table", "unique check_id values", f"`{dup}` appears {ids.count(dup)} times"))
    if errors:
        where, expected, found = errors[0]
        more = f" (+{len(errors) - 1} more)" if len(errors) > 1 else ""
        raise ContractError(message("ERROR", f"finish-condition table is malformed{more}", expected,
                                    found, f"{path} {where}", "code",
                                    f"fix the row, bump **Revision:**, add a Changelog line", docs))
    for r in rows:
        r["timeout"] = DEFAULT_TIMEOUT if r["timeout"] == "-" else int(r["timeout"])
        r["rung"] = int(r["rung"])
        r["env"] = {} if r["env"] == "-" else dict(kv.split("=", 1) for kv in shlex.split(r["env"]))
        r["unreachable_ok"] = r["unreachable_ok"].startswith("yes")
        r["is_judge"] = r["check"] == "judge"
    owned = [u for u in predates if select(rows, u)]
    if owned:
        raise ContractError(message("ERROR", "a phase that predates the gate owns rows",
                                    "no rows owned by a **Predates gate:** phase", ", ".join(owned),
                                    path, "code", "drop the rows or the phase from **Predates gate:**", docs))
    return {"revision": int(rev), "predates": predates, "rows": rows, "path": path,
            "approval": None if approved is None else ("pending" if approved_rev is None else approved_rev)}


def _validate_row(r, where):
    errs = []

    def bad(col, expected):
        errs.append((f"{where} `{col}`", expected, r[col] or "empty"))

    for col in COLUMNS:
        if r[col] == "":
            bad(col, "a value (use `-` where the column allows it)")
    if errs:
        return errs
    if not re.match(r"^[a-z0-9]+(-[a-z0-9]+)*$", r["check_id"]):
        bad("check_id", "kebab-case")
    if not re.match(r"^\d+(\.\d+)?(/[\w.-]+)?$", r["owner"]):
        bad("owner", "a plan number `5.1` (`15` for a standalone plan) or unit `5.1/1.3`")
    if r["class"] not in ("A", "B"):
        bad("class", "`A` or `B`")
    if r["timeout"] != "-" and not r["timeout"].isdigit():
        bad("timeout", "seconds, or `-`")
    if r["rung"] not in ("1", "2", "3", "4", "5"):
        bad("rung", "1–5")
    if not (r["unreachable_ok"] == "no" or re.match(r"^yes:\s*\S", r["unreachable_ok"])):
        bad("unreachable_ok", "`no` or `yes: <reason>`")
    if r["env"] != "-":
        try:
            if not all(re.match(r"^[A-Za-z_]\w*=", kv) for kv in shlex.split(r["env"])):
                bad("env", "`KEY=value` pairs or `-`")
        except ValueError:
            bad("env", "`KEY=value` pairs or `-`")
    return errs


def bases(ledger, unit):
    """{repo: sha} from closeout-prep.md — the FIRST `- base: <unit> <repo> <sha>` per repo,
    written by ledger-init.sh --repo (§5.2). First, because a resumed phase must not shrink
    the range."""
    out = {}
    if not os.path.exists(ledger):
        return out
    with open(ledger, encoding="utf-8") as fh:
        for line in fh:
            m = re.match(r"^\s*-\s*base:\s*(\S+)\s+(\S+)\s+([0-9a-f]{7,40})\s*$", line)
            if m and m.group(1) == unit:
                out.setdefault(m.group(2), m.group(3))
    return out


def ledger_files(scope):
    """The scope's ledgers, in precedence order: closeout-prep.md, then its progress file
    (progress.md, else *-PROGRESS.md). Alex 2026-11-19: progress.md is the ledger — a scope
    without closeout-prep.md records its `- base:` lines there."""
    files = [os.path.join(scope, "closeout-prep.md")]
    own = os.path.join(scope, "progress.md")
    files += [own] if os.path.isfile(own) else sorted(glob.glob(os.path.join(scope, "*-PROGRESS.md")))
    return files


def scope_bases(scope, unit):
    """{repo: sha} for a unit across the scope's ledgers; the first base per repo wins (§5.2)."""
    out = {}
    for f in ledger_files(scope):
        for repo, sha in bases(f, unit).items():
            out.setdefault(repo, sha)
    return out


def lane_logs(scope, unit):
    """The review logs of the unit's lanes, sorted: `artifacts/review-<unit>-<lane>.jsonl`. A phase
    run as lanes (/concurrency) logs each lane's /review under its own unit, `246.4-lab` for phase
    246.4 (verify-contracts.md §6.6). The dash is part of the match, so 246.40-x and 246.3-x are
    never 246.4's; only a plan number has lanes."""
    art = os.path.join(scope or "", "artifacts")
    if not re.fullmatch(r"\d+(\.\d+)*", str(unit)) or not os.path.isdir(art):
        return []
    return [os.path.join(art, f) for f in sorted(os.listdir(art))
            if f.startswith(f"review-{unit}-") and f.endswith(".jsonl")]


def lane_reviewed(scope, unit, projects=None):
    """{repo key} a lane of the unit reviewed. No one log's head is the phase's there — a lane's
    holds that lane only, the phase's own may predate it — so `--range` must name it (§6.6)."""
    return {canonical_key(key, projects) for log in lane_logs(scope, unit) for r in read_jsonl(log)
            if r.get("record") == "review" for key in (r.get("range") or {})}


def unit_heads(scope, unit, projects=None):
    """{repo key: (sha, source)} — per repo, the head the unit was reviewed at: the range end of
    the latest `review` record naming it in `artifacts/review-<unit>.jsonl` (file order; later
    rounds win). The runner runs its rows there and the judge reads the diff up to it (§4.3a)."""
    log = os.path.join(scope or "", "artifacts", f"review-{unit}.jsonl")
    out = {}
    for r in read_jsonl(log):
        if r.get("record") != "review":
            continue
        for key, rng in (r.get("range") or {}).items():
            head = rng.split("..", 1)[1] if ".." in rng else ""
            if head:
                out[canonical_key(key, projects)] = (head, f"review {r.get('review_id')}")
    return out


def select(rows, owner):
    """§3.4: `5.1` selects `5.1` and every `5.1/…` row; `None` selects all (closeout)."""
    if owner is None:
        return list(rows)
    return [r for r in rows if r["owner"] == owner or r["owner"].startswith(owner + "/")]


# ---------- §4 verdict log ---------------------------------------------------------

def progress_file(scope):
    """The scope's `progress.md`, else a standalone plan's `<stem>-PROGRESS.md` or `PROGRESS.md`
    (/plan §2.3), else None."""
    own = os.path.join(scope, "progress.md")
    found = [own] if os.path.isfile(own) else sorted(
        glob.glob(os.path.join(scope, "*-PROGRESS.md")) + glob.glob(os.path.join(scope, "PROGRESS.md")))
    return found[0] if found else None


def read_jsonl(path):
    """Records in file order. Raises ContractError on a malformed line."""
    if not os.path.exists(path):
        return []
    out = []
    with open(path, encoding="utf-8") as fh:
        for i, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                out.append(json.loads(line))
            except ValueError as exc:
                raise ContractError(message(
                    "ERROR", "verdict log has a malformed line", "one JSON object per line",
                    f"{exc}", f"{path}:{i}", "tooling",
                    "inspect the line — a partial write means the run never landed; re-run it",
                    f"{CONTRACT} §4"))
    return out


def authority(p, j):
    """§5.1 — final {result, rung_reached, reason} for one check, from its pending record `p`
    and its judged record `j` (or None). One implementation: verify-run.py finalizes with it
    and verdict-gate.py re-checks every final result against it. A judged record from a
    `none …` judge is not evidence — the judge did not run — so it counts as absent
    (review 5.2-r1-03)."""
    if j is not None and str(j.get("judge", "")).startswith("none "):
        j = None
    if p["command"] == "judge":
        if j is None:
            return {"result": "inconclusive", "rung_reached": 0, "reason": "judge row: no judge verdict"}
        return {"result": j["verdict"], "rung_reached": j["rung_reached"], "reason": f"judge: {j['reason']}"}
    if j is None:
        return {"result": p["result"], "rung_reached": p["rung_reached"], "reason": f"runner: {p['reason']}"}
    if p["result"] == "verified-unreachable" and p.get("unreachable_ok"):
        # §5.1: a row whose table declares `unreachable_ok: yes: <reason>` carries a human
        # exemption — the judge's verdict is recorded, never applied (kalpa-iris scope 1:
        # a declared exemption was downgraded to inconclusive and blocked anyway)
        return {"result": p["result"], "rung_reached": p["rung_reached"],
                "reason": f"runner: {p['reason']}; declared unreachable_ok — judge said {j['verdict']} "
                          f"(flagged, not applied): {j['reason']}"}
    if ORDER[j["verdict"]] < ORDER[p["result"]]:
        return {"result": j["verdict"], "rung_reached": min(p["rung_reached"], j["rung_reached"]),
                "reason": f"judge downgraded runner {p['result']}: {j['reason']}"}
    return {"result": p["result"], "rung_reached": min(p["rung_reached"], j["rung_reached"]),
            "reason": f"runner: {p['reason']}; judge concurs"}


KEBAB = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
# review/SKILL.md §5.1: rounds of one review lineage before a loop without SHIP stops and asks
# the user. review.py's deferral rule and verdict-gate.py's re-review waiver read the same number.
ROUND_CAP = 3


def _ranges_share(path, a, b):
    """Do the ranges a=(base, head) and b share a commit, as git reads them? Reachable from both
    heads (their merge bases), from neither base. None when git cannot tell."""
    bases = _git_lines(path, "merge-base", "--all", a[1], b[1])
    if not bases:
        return None
    out = _git_lines(path, "rev-list", "--count", *bases, f"^{a[0]}", f"^{b[0]}")
    return int(out[0]) > 0 if out and out[0].isdigit() else None


def _range_holds(path, base, head, shas, cache):
    """Does base..head contain one of `shas` (full or abbreviated)? None when git cannot tell."""
    import subprocess
    if (path, base, head) not in cache:
        out = subprocess.run(["git", "-C", path, "rev-list", f"{base}..{head}"], capture_output=True, text=True)
        cache[(path, base, head)] = out.stdout.split() if out.returncode == 0 else None
    commits = cache[(path, base, head)]
    if commits is None:
        return None
    return any(c.startswith(s) for c in commits for s in shas if s)


def lineage_links(recs):
    """({review_id: {fix shas}}, {review_id: continued review_id}, {stamped review_id}) from
    review-log records: the commits named by a `fixed` disposition of each review's findings,
    each review record's explicit `continues` (review.py --continues), and the reviews recorded
    under rules 2+ (an int `rules_version` >= 2). review_lineage's inputs."""
    of = {r.get("finding_id"): r.get("review_id") for r in recs if r.get("record") == "finding"}
    fixes, continues = {}, {}
    stamped = {r.get("review_id") for r in recs if r.get("record") == "review"
               and isinstance(r.get("rules_version"), int) and r["rules_version"] >= 2}
    for r in recs:
        if r.get("record") == "disposition" and r.get("disposition") == "fixed" and r.get("sha") \
                and of.get(r.get("finding_id")):
            fixes.setdefault(of[r["finding_id"]], set()).add(r["sha"])
        elif r.get("record") == "review" and r.get("continues"):
            continues[r.get("review_id")] = r["continues"]
    return fixes, continues, stamped


def review_lineage(reviews, path_of, fixes=None, continues=None, stamped=None):
    """{review_id: (root review_id, round)} for `reviews`, [(review_id, repo, base, head)] in
    review order (repo a canonical key; `path_of(repo)` is where git reads it). Rounds follow
    the code, not the repo (WellMed 171.2: two lanes in one repo hit the round cap on a first
    review of new code). A review continues an earlier review of the same repo when its range
    shares a commit with it (the same code, read again), or when it starts at that review's head
    AND contains a commit a `fixed` disposition named for a finding of that review's lineage
    (`fixes`, {review_id: {sha}} — a fix re-review) — the highest-round one when several do.
    Starting at a head alone is not enough: a lane's next unit starts there too, and was counted
    round 4–5 (WellMed 171.2-r15, 171.3-r5). `continues` ({review_id: earlier review_id}, from
    `--continues`) names the parent outright. Anything else starts a lineage at round 1. When git
    cannot tell, it fails closed: the review continues the repo's highest round in the unit,
    with a warning on stderr — a silent round 1 would disable the round-3 STOP.
    The fix-commit test is versioned like the loop rules (decision 65, review 10.2-r1-02): only a
    lineage whose ROOT is in `stamped` (recorded under rules 2+) needs it, root-scoped like
    lineage_rules. A lineage rooted unstamped keeps the rule it was recorded under — starting at a head continues, decided without git — so a closed unit's
    round-cap stop stands (kalpa-docs 194.1: r6 continued r5, r7 was round 3 and its `accept`
    stood in for the re-review; under the new rule r7 was round 2 and the gate blocked)."""
    fixes, continues, stamped = fixes or {}, continues or {}, stamped or set()
    out, seen, cache = {}, [], {}
    for rid, repo, base, head in reviews:
        parent, unsure = None, False
        if continues.get(rid) in out:
            parent = continues[rid]
        for prid, prepo, pbase, phead in reversed(seen if parent is None else []):
            if prepo != repo or not (base and head and pbase and phead):
                continue
            if base == phead and out[prid][0] not in stamped:
                share = True   # rules 1 (the parent lineage's root predates the stamp): old continuation, never re-decided by git
            elif base == phead:
                shas = set().union(*(fixes.get(x, ()) for x, (rt, _) in out.items() if rt == out[prid][0]))
                held = _range_holds(path_of(repo), base, head, shas, cache) if shas else False
                # git cannot tell (pruned history, a gone checkout): continue prid, the old rule's
                # answer. `base == phead` is read without git, so prid is the one review this can
                # continue, at its round + 1. A restart at round 1 could disable the round-3 STOP;
                # the `unsure` fallback below (the repo's highest round) could merge an unrelated
                # lineage into this one and inflate the round (149.2-r36 went 2 -> 8).
                if held is None:
                    print(f"[WARN] lineage of {rid}: git cannot tell whether it holds a fix of {prid}'s lineage; "
                          f"continuing {prid} (round {out[prid][1] + 1}) rather than restarting at round 1",
                          file=sys.stderr)
                share = True if held is None else held
            else:
                share = (base, head) == (pbase, phead) or \
                    _ranges_share(path_of(repo), (base, head), (pbase, phead))
            unsure = unsure or share is None
            if share:
                parent = prid if parent is None or out[prid][1] > out[parent][1] else parent
        if parent is None and unsure:
            parent = max((p for p, prepo, *_ in seen if prepo == repo), key=lambda p: out[p][1])
            print(f"[WARN] lineage of {rid}: git cannot tell whether its range overlaps an earlier {repo} review; "
                  f"continuing {parent} (round {out[parent][1]}) rather than restarting at round 1",
                  file=sys.stderr)
        out[rid] = (out[parent][0], out[parent][1] + 1) if parent else (rid, 1)
        seen.append((rid, repo, base, head))
    return out


# review/SKILL.md §5.1 rules a review lineage runs under, stamped on every `review` record (scope 10,
# decision 65). Skills symlink into the live checkout, so sessions mid-review see new scripts at
# cutover: a lineage finishes under the version its root was recorded with. 1 = before scope 10
# (no stamp); 2 = scope 10's findings budget (notes from round 2 log, at most one batch fix, never
# re-reviewed), `reopens` chain stop, and effort trial.
RULES_VERSION = 2


def lineage_rules(recs, lineage):
    """{review_id: rules version of its lineage's root} — `lineage` from review_lineage, `recs`
    the review log. A root without a stamp is version 1; a stamp that is not an int is version
    1 too (the older, stricter rules), never the newer ones by default."""
    stamp = {r.get("review_id"): r.get("rules_version") for r in recs if r.get("record") == "review"}
    v = lambda rid: stamp.get(rid) if isinstance(stamp.get(rid), int) else 1
    return {rid: v(root) for rid, (root, _) in lineage.items()}


def accepted_nits(recs):
    """[(finding, disposition)] for every finding in review-log records `recs` whose latest
    disposition is `accepted` — a process nit (review/SKILL.md §5.1). The gate lists them apart
    from rejections; the /verify judge spot-checks each, inside its run (verify-contracts.md §4.4)."""
    latest, found = {}, {}
    for r in recs:
        if r.get("record") == "disposition":
            latest[r.get("finding_id")] = r
        elif r.get("record") == "finding":
            found[r.get("finding_id")] = r
    return [(found.get(fid, {"finding_id": fid}), d) for fid, d in sorted(latest.items())
            if d.get("disposition") == "accepted"]


# who took a reframe (review/SKILL.md §5.1): `judge` (the fresh judge's accepted verdict, §5.2)
# or `user` (the user's call at a stop) — the first word of a `reframed` disposition's `by`
REFRAMED_BY = re.compile(r"^(judge|user)\b")


# ---------- is this reframe the user's call? (review/SKILL.md §5.2, scope 10 §4.2) ----------
# ONE owner (review 10.2-r4: rounds 3 and 4 each found a consumer deciding it on its own and
# disagreeing — the [REFRAME] line, reframe-prepare, `dispose --by judge`, the gate, case 2).
# Every consumer asks reframe_call and keeps no logic of its own. The decision reads the log:
#   - the latest `reframe` and the latest `reframe-verdict` per review — an older verdict is
#     superseded, never consulted (10.2-r4-03);
#   - a reframe repeating one this lineage's judge rejected is the user's, whatever any later
#     verdict says (10.2-r4-01) — recomputed from the log on every call;
#   - an accept that overturns a recorded decision is the user's;
#   - an accept touching a one-way door is the user's. The door needs the reviewed checkout, so
#     it is classified once, by reframe-record (`classify_at`), with the finding anchors made
#     relative to that checkout first (10.2-r4-02), and stamped on the verdict as `user_call`;
#     every later call reads the stamp. A verdict with no stamp was never classified: the user's.
# Fails closed: any exception, unknown verdict value, unresolvable anchor or missing checkout is
# "user" — a wrong hold costs the user one glance; a wrong "judge" builds through a door, or
# against an answer, nobody looked at.
REFRAME_CALLS = ("user", "judge", "rejected", "unjudged")
REPEAT_SIMILARITY = 0.85


def _latest(recs, kind):
    out = {}
    for r in recs:
        if r.get("record") == kind:
            out[r.get("review_id")] = r
    return out


def _root(lineage, rid):
    return (lineage.get(rid) or (rid,))[0]


def norm_text(t):
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", str(t).lower()).split())


def _precedes(recs, lineage, rid, review_id):
    """Did `rid`'s reframe come before `review_id`'s in one lineage: a lower round, or on a tie the
    earlier reframe record in the log. Review 10.2-r5-01: "earlier" must look only backwards, or a
    LATER rejection flips an already-built accept to a repeat. Fails closed: when the order cannot
    be told (no round, no reframe record) it counts as earlier, so it can only hold, never free."""
    rounds = [(lineage.get(x) or (None, None))[1] for x in (rid, review_id)]
    if None not in rounds and rounds[0] != rounds[1]:
        return rounds[0] < rounds[1]
    at = {}
    for i, r in enumerate(recs):
        if r.get("record") == "reframe":
            at[r.get("review_id")] = i
    return at.get(rid, -1) < at.get(review_id, len(recs))


def judged_reframes(recs, review_id, lineage, verdict):
    """[(review_id, proposal, reason)] of the reframes in `review_id`'s lineage that came BEFORE its
    own (never a later one, never itself) whose LATEST judge verdict is `verdict`."""
    reframes, root = _latest(recs, "reframe"), _root(lineage, review_id)
    return [(rid, (reframes.get(rid) or {}).get("proposal", "?"), v.get("reason", ""))
            for rid, v in _latest(recs, "reframe-verdict").items()
            if rid != review_id and v.get("verdict") == verdict and _root(lineage, rid) == root
            and _precedes(recs, lineage, rid, review_id)]


def repeated_reframe(recs, review_id, lineage):
    """[(review_id, proposal, reason)] earlier rejected reframes of this lineage that `review_id`'s
    reframe proposes again: the same proposal after normalizing case/punctuation, or one that
    differs only slightly. Not a repeat (no hold) when the proposal has no text — empty text would
    match every other empty proposal, and `record` refuses an empty one as malformed — or when
    nothing was rejected, because then there is no answer being repeated."""
    import difflib
    me = norm_text((_latest(recs, "reframe").get(review_id) or {}).get("proposal", ""))
    return [x for x in judged_reframes(recs, review_id, lineage, "rejected")
            if me and difflib.SequenceMatcher(None, me, norm_text(x[1])).ratio() >= REPEAT_SIMILARITY]


def door_classify(path, rng):
    """scripts/door.py's classify, loaded by path (a module beside this one)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("door", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                                       "door.py"))
    door = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(door)
    return door.classify(path, rng)


def repo_relative(file, checkout):
    """A finding's `file` as a path relative to the reviewed `checkout` — door.py's form — or None
    when it cannot be placed there: empty, leading out of the repo, or absolute outside both the
    checkout and its primary checkout (the same repo, so the same relative path)."""
    if not file or not str(file).strip():
        return None
    file = str(file).strip()
    if os.path.isabs(file):
        roots = [os.path.realpath(checkout)]
        common = _git_lines(checkout, "rev-parse", "--path-format=absolute", "--git-common-dir")
        if common:
            roots.append(os.path.realpath(os.path.dirname(common[0])))
        rels = [os.path.relpath(os.path.realpath(file), root) for root in roots]
        file = next((r for r in rels if r != "." and not r.startswith("..")), None)
        if file is None:
            return None
    rel = os.path.normpath(file)
    return None if rel in (".", "") or rel.startswith("..") else rel.replace(os.sep, "/")


def door_hold(recs, review_id, checkout, rng):
    """None when `review_id`'s reframe touches no one-way door in `checkout` over `rng`, else why
    it does (or why that cannot be told). The paths are the files of the findings the reframe
    removes (the code it replaces); a door.py hit on one of them counts, and so does door.py
    failing closed (one-way with no paths)."""
    if not checkout or not rng:
        return "door unknown (no repo or range to classify): treated as one-way"
    removes = (_latest(recs, "reframe").get(review_id) or {}).get("removes") or []
    found = {r.get("finding_id"): r for r in recs if r.get("record") == "finding"}
    files, lost = set(), []
    for fid in removes:
        rel = repo_relative((found.get(fid) or {}).get("file"), checkout)
        (files.add(rel) if rel else lost.append(f"{fid} ({(found.get(fid) or {}).get('file') or 'no file'})"))
    if lost:
        return (f"door unknown (finding anchor not in the reviewed checkout: {', '.join(lost)}): "
                "treated as one-way")
    res = door_classify(checkout, rng)
    if res["door"] == "one-way" and not res["paths"]:
        return res["reason"]
    hit = sorted(h["path"] for h in res["paths"] if h["path"] in files)
    return "touches " + ", ".join(hit) if hit else None


def reframe_call(recs, review_id, lineage, classify_at=None):
    """(call, kind, why) for `review_id`'s reframe. call is one of REFRAME_CALLS:
    `user` (the user's call — hold: do not build, do not re-judge), `judge` (accepted and the
    judge's to take — build it, `dispose --by judge`), `rejected` (not taken: the judge rejected
    it, or no judge ran), `unjudged` (no verdict yet: send it to the fresh judge). kind says why
    in one word (repeat, overturn, door, unknown, rejected, not-judged, unjudged, accepted) and
    why in a line. `lineage` is {review_id: (root, round)}. `classify_at` = (checkout, range)
    classifies the door now (reframe-record only); without it the verdict's stamp is read."""
    try:
        return _reframe_call(recs, review_id, lineage, classify_at)
    except Exception as exc:  # noqa: BLE001 — any failure is "cannot tell", held for the user
        return "user", "unknown", (f"could not decide ({' '.join(str(exc).split())[:160]}): "
                                   "treated as the user's call")


def _reframe_call(recs, review_id, lineage, classify_at):
    if review_id not in _latest(recs, "reframe"):
        return "user", "unknown", f"{review_id} has no reframe record: treated as the user's call"
    again = repeated_reframe(recs, review_id, lineage)
    if again:
        return "user", "repeat", ("repeats one this lineage rejected — "
                                  + "; ".join(f"{rid}: {why}" for rid, _, why in again))
    v = _latest(recs, "reframe-verdict").get(review_id)
    if v is None:
        return "unjudged", "unjudged", "no judge verdict yet"
    verdict = v.get("verdict")
    if verdict in ("rejected", "not-judged"):
        return "rejected", verdict, v.get("reason") or verdict
    if verdict != "accepted":
        return "user", "unknown", f"unknown verdict {verdict!r}: treated as the user's call"
    if v.get("overturns"):
        return "user", "overturn", f"overturns a recorded decision: {v['overturns']}"
    if classify_at is not None:
        why = door_hold(recs, review_id, *classify_at)
    elif "user_call" not in v:
        why = "no door classification on the verdict: treated as the user's call"
    else:
        why = v["user_call"]
    return ("user", "door", why) if why else ("judge", "accepted", v.get("reason", ""))


def judge_took(recs, finding_id, lineage):
    """None when a `reframed --by judge` of `finding_id` is backed by the log, else why not.
    Backed = a review in the finding's lineage (`lineage` from review_lineage) proposed a reframe
    whose `removes` names the finding, and reframe_call says that reframe is the judge's to take.
    Review 10.2-r1-01: `--by judge` was the driver's word, so a driver could clear any finding,
    blocking included, without a judge ever running. Fails closed: a finding whose review has no
    lineage (unknown, or a log without review records) has nothing to back it."""
    f = next((r for r in recs if r.get("record") == "finding" and r.get("finding_id") == finding_id), None)
    froot = (lineage.get((f or {}).get("review_id")) or (None,))[0]
    if froot is None:
        return f"{finding_id}'s review has no lineage to find the judge's verdict in"
    mine = [rid for rid, r in _latest(recs, "reframe").items() if finding_id in (r.get("removes") or [])
            and (lineage.get(rid) or (None,))[0] == froot]
    if not mine:
        return f"no reframe in {finding_id}'s review lineage removes it"
    calls = {rid: reframe_call(recs, rid, lineage) for rid in mine}
    if any(c[0] == "judge" for c in calls.values()):
        return None
    return "not the judge's to take — " + "; ".join(f"{rid}: {c[0]} ({c[2]})" for rid, c in calls.items())


# a judge row the runner decided itself (verify-run.py: zero rejections to audit); the judge never sees it
AUTO_PREFIX = "auto: "
# verify/SKILL.md §3.9: finalized /verify runs of one unit before the fix loop stops and asks.
VERIFY_RUN_CAP = 2

# codex reasoning effort scales with the size of what it reads (Alex, 2026-09-29): a one-commit
# re-review at `high` is what drained a 5-hour window in scope 5.3 (12 review rounds, all high).
EFFORT_TIERS = ((80, 4, "low"), (500, 15, "medium"))   # (max changed lines, max files, effort)


def effort_for(stats):
    """`(effort, why)` for a list of (files, lines) diffs — one per repo range. Past every
    tier, `high`. An empty list (a commit-less unit) is `medium`: it reads evidence, not a diff."""
    if not stats:
        return "medium", "no diff (commit-less unit)"
    files, lines = sum(f for f, _ in stats), sum(n for _, n in stats)
    why = f"{files} file(s), {lines} changed line(s)"
    for max_lines, max_files, level in EFFORT_TIERS:
        if lines <= max_lines and files <= max_files:
            return level, why
    return "high", why


EFFORT_LEVELS = ("low", "medium", "high", "xhigh")   # codex-exec.py's --effort choices, lowest first
# The review effort trial (scope 10 §4.2, eng review 2026-10-26): every round of a lineage rooted
# under rules 2+ runs one tier above effort_for, and the review record keeps tier + round so the
# scorecard can compare round 1 with fix rounds. False ends the trial; nothing else changes.
EFFORT_TRIAL = True


def review_effort(stats, rules):
    """(effort, base, why) for a codex review: `base` is effort_for's tier, `effort` the one to
    run — a tier higher under the trial when the lineage's rules (`rules`, from lineage_rules)
    are 2+, capped at the top tier. An older lineage keeps its own effort (decision 65)."""
    base, why = effort_for(stats)
    if not (EFFORT_TRIAL and rules >= 2):
        return base, base, why
    up = EFFORT_LEVELS[min(EFFORT_LEVELS.index(base) + 1, len(EFFORT_LEVELS) - 1)]
    return up, base, f"{why}; effort trial: {base} → {up}"


LEAN_CAP = 1500  # changed lines a lean bundle inlines, across every repo (plan 7, Alex 2026-10-02)


def capped_diff(path, rng, budget=LEAN_CAP):
    """(diff text, inlined, [not-covered lines], total files, lines used) for `rng` in the repo
    at `path`. Files go in whole, in diff order, while they fit in `budget` changed lines; one
    that doesn't is listed by name and size, never cut. Shared by /review's and /verify's lean
    bundles so the two cap the same way. Raises ContractError when git cannot read the range."""
    import subprocess

    def g(*args):
        p = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True)
        if p.returncode != 0:
            raise ContractError(p.stderr.strip() or f"git {args[0]} exit {p.returncode}")
        return p.stdout

    # -z: names unquoted and NUL-terminated, so a name git would quote (spaces, non-ASCII) is
    # read as-is; `:(literal)` keeps it from acting as a glob (review 7.1-r1-06)
    rows = [r.split("\t", 2) for r in g("diff", "--numstat", "-z", "--no-renames", rng).split("\0") if r]
    parts, used, uncovered = [], 0, []
    for added, deleted, name in rows:
        n = (int(added) if added.isdigit() else 0) + (int(deleted) if deleted.isdigit() else 0)
        if used + n > budget:
            uncovered.append(f"`{name}` — {n:,} changed lines; the bundle had {budget - used:,} of its "
                             f"{LEAN_CAP:,}-line lean cap left, so this file was not reviewed")
            continue
        body = g("diff", "--no-color", "--no-ext-diff", "--no-renames", rng, "--", f":(literal){name}")
        if n and not body.strip():
            raise ContractError(f"git produced no patch for `{name}` ({n} changed lines)")
        parts.append(body)
        used += n
    return "\n".join(parts), len(parts), uncovered, len(rows), used


def diff_stat(path, rng):
    """(files, changed lines) for `rng` in the repo at `path`, from `git diff --shortstat`."""
    import subprocess
    p = subprocess.run(["git", "-C", path, "diff", "--shortstat", rng], capture_output=True, text=True)
    nums = [int(x) for x in re.findall(r"(\d+) (?:files? changed|insertions?|deletions?)", p.stdout)]
    files = nums[0] if nums else 0
    return files, sum(nums[1:])


def levers(final, raw):
    """§4.9 lever candidates for one final run: the judge's (from its raw output `raw`),
    plus one automatic candidate per inconclusive / unreachable check the judge left
    unnamed — keyed `<check_id minus its p<P>- phase prefix>-<result>`, so the same
    standard row failing the same way in another scope matches. One implementation:
    judge.py report renders it, lever-candidates.py records it."""
    def key(cid):
        res = final["results"].get(cid, {}).get("result", "judged")
        return f"{re.sub(r'^p[0-9]+-', '', cid)}-{res}"

    # A judge answer recorded before `lever_id` was required (scope 5.3) gets the automatic key.
    out = {c["check_id"]: {"lever_id": key(c["check_id"]), **c} for c in raw.get("lever_candidates", [])}
    for cid, res in final["results"].items():
        if res["result"] in ("inconclusive", "verified-unreachable") and cid not in out:
            out[cid] = {"lever_id": key(cid), "check_id": cid, "gap": res["reason"],
                        "lever": "(judge named none — decide at /closeout)"}
    return list(out.values())


def _tail(path, n):
    with open(path, encoding="utf-8") as fh:
        return [json.loads(x) for x in fh.read().splitlines() if x.strip()][-n:]


def append_verified(path, records, tail=None):
    """Append records as JSONL in one write, then read the last len(records) lines back
    and compare (the dispatch-log.py pattern). Raises ContractError if they differ."""
    tail = tail or _tail
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    lines = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in records)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(lines)
    try:
        back = tail(path, len(records))
    except (OSError, ValueError) as exc:
        back = f"unreadable: {exc}"
    if back != [json.loads(json.dumps(r, ensure_ascii=False)) for r in records]:
        raise ContractError(message(
            "ERROR", "verdict-log write did not land", f"the last {len(records)} line(s) of the log "
            "equal what was written", f"read back {back if isinstance(back, str) else len(back)} "
            "differing record(s)", path, "tooling",
            "check disk space and that nothing else writes this file, then re-run", f"{CONTRACT} §4"))
