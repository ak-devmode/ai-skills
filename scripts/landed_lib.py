"""landed_lib.py — did a commit reach what ships? Shared by verdict-gate.py. Not a CLI.

Approach (templates/verify-contracts.md §5.2.2), pure git, no forge API, never fetches. What
ships is the repo's HEAD — the branch the unit is on — or, when that does not hold it, the
repo's trunk (`trunk`): after a squash merge the lane's worktree is gone and the main checkout
can sit on any branch. A commit F has landed on a target when, in this order:
  1. F is an ancestor of the target (a true merge, or a fast-forward);
  2. F's `git patch-id --stable` matches a commit in merge-base(F, target)..target — a rebase
     merge or a cherry-pick, which copy the patch but not the ancestry;
  3. F's own change (F^..F) is contained in a commit S on the target's first-parent line after
     the fork point — a squash merge (`arrival`); or
  4. F^..L is contained in such an S, for a *known* commit L (one the review log names) that F
     is an ancestor of — F and what its lane did after it, up to L, so a fix whose lines a
     later lane commit reworked before the squash still lands. Never the lane before F: a
     commit pushed onto a lane after its squash finds its own change, 0% of it, and blocks.
     F is then in what was squashed by the same ancestry rule as 1; a fix reverted before L
     nets out of F^..L and does not land this way (ancestry would have passed it).

"Contained" is line-exact. A change's significant edits are its added lines, in the after
side's own line numbers, and its pure deletions, at their gap; significant = the line holds a
3-character word run, so `}`, blank lines and lone punctuation never decide. An edit is
*informative* when the fork point lacks it — diff(after, fork point) undoes it — so a change
the trunk already holds proves nothing. An edit is *undone* in a tree X when diff(after, X)
deletes that added line or re-adds that deleted line at its gap. A change is contained in S
when more than half of its informative edits are not undone in S; the first such S on the
first-parent line is the commit that brought it. Majority, not all: in scope 149.2 a squashed
lane kept 96–99% of its edits (later lane commits and trunk work reworked the rest) and a fix
42–99%, while an unmerged commit keeps ~0% in every trunk commit. With no informative edit
nothing is proved, and a git failure is never a landing.

Cost. Large git output (`log -p`, diffs) is streamed line by line through `_run_pipe`, never
held whole, and a range's patch-ids come from `git log -p | git patch-id` piped inside git.
A `landed` answer is fixed once the target tips are fixed, so answers are kept on disk in the
repo's git dir (`<git-common-dir>/ai-skills/landed-cache.json`, shared by its worktrees), keyed
by the commit, the known SHAs and the resolved tips: a re-run of /verify against an unmoved
trunk skips the search. A capped answer depends on the budget and is never kept.
VERIFY_LANDED_CACHE=0 turns the disk cache off.
"""

import hashlib
import json
import os
import re
import string
import subprocess
import threading
import time


SIG = re.compile(r"[A-Za-z0-9_]{3}")
ANY = re.compile(r"\S")  # kept_edits: every non-blank line is an edit
PUNCT = string.punctuation + string.whitespace
GO_MOD = {"go.mod", "go.work"}
GO_REQ = re.compile(r'"?[^\s"()]+"?\s+v\d[^\s/]*(?:\s*//\s*indirect)?')  # `path v1.2.3 // indirect`
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_CACHE = {}
# The squash search (rules 3 and 4) diffs the change against trunk commits, one git call each.
# For a commit that never merged it finds nothing and walks every candidate: kalpa-iris 13
# checked 62 lane fixes from a main checkout on another branch and grew to 6–7 GB. So one
# `landed` question may spend CALL_BUDGET git calls and TIME_BUDGET seconds past the ancestry
# check (one diff against a far trunk commit can take seconds: the count alone did not bound
# it), and after CAPPED_LIMIT capped searches in a repo the rest skip the search. A capped
# search answers None — not landed, a block — never a pass; `capped` says which.
CALL_BUDGET = 1500
TIME_BUDGET = 30.0
CAPPED_LIMIT = 3
_SPEND = {"left": None, "until": None}


class _Spent(Exception):
    """The current `landed` question used its CALL_BUDGET."""


def reset():
    """Forget every memoized answer. Callers run it once per evaluation: refs move between
    evaluations (a test merging a branch, a long-lived importer), never during one."""
    _CACHE.clear()


def _git(path, *args, inp=None, memo=True):
    """(returncode, stdout), memoized until reset(): every call here is a read. `memo=False`
    for outputs the caller parses and caches itself (diffs, `log -p`): holding their raw
    text as well is what grew the cache to gigabytes. Each uncached call spends one unit of
    the current `landed` question's budget, when one is set."""
    key = ("git", path, args, inp)
    if memo and key in _CACHE:
        return _CACHE[key]
    limit = _budget()
    try:
        # a slow call is cut at the deadline, not after it (review adhoc-02)
        p = subprocess.run(["git", "-C", path, "-c", "core.quotePath=false", *args], input=inp,
                           capture_output=True, text=True, errors="replace", timeout=limit)
    except subprocess.TimeoutExpired:
        raise _Spent() from None
    if memo:
        _CACHE[key] = (p.returncode, p.stdout)
    return p.returncode, p.stdout


def _budget(n=1):
    """Charge n git calls to the current `landed` question; the seconds it has left, or None
    when no question is bounded. Raises _Spent when either budget is gone."""
    if _SPEND["left"] is None:
        return None
    limit = _SPEND["until"] - time.monotonic()
    if _SPEND["left"] < n or limit <= 0:
        raise _Spent()
    _SPEND["left"] -= n
    return limit


def _run_pipe(path, argvs, consume, calls=None):
    """Run git commands as a pipeline (each one's stdout feeds the next) and hand the last
    one's stdout to `consume` a line at a time, newline stripped. Nothing is held whole, so a
    `log -p` over a long trunk range costs one line of memory, not its full text. Charges one
    budget unit per command (or `calls`) and kills the pipeline at the deadline (raises
    _Spent). Returns 0, or 1 when any command failed."""
    limit = _budget(calls or len(argvs))
    procs, stdin = [], None
    try:
        for i, a in enumerate(argvs):
            last = i == len(argvs) - 1
            p = subprocess.Popen(["git", "-C", path, "-c", "core.quotePath=false", *a], stdin=stdin,
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 **({"text": True, "errors": "replace"} if last else {}))
            if stdin is not None:
                stdin.close()  # the parent's copy: the reader owns it now
            stdin = p.stdout
            procs.append(p)
    except OSError:
        for p in procs:
            p.kill()
            p.wait()
        return 1
    killed = threading.Event()
    timer = None
    if limit is not None:
        def stop():
            killed.set()
            for p in procs:
                p.kill()
        timer = threading.Timer(limit, stop)
        timer.daemon = True
        timer.start()
    try:
        for line in procs[-1].stdout:
            consume(line[:-1] if line.endswith("\n") else line)
    finally:
        if timer:
            timer.cancel()
        procs[-1].stdout.close()
        for p in procs:
            p.wait()
    if killed.is_set():
        raise _Spent()
    return 0 if all(p.returncode == 0 for p in procs) else 1


def _ok(path, *args):
    return _git(path, *args)[0] == 0


def _name(s):
    """A diff header path without its a/ b/ prefix (C-quoted names unquoted)."""
    if s.startswith('"') and s.endswith('"'):
        s = s[1:-1].encode("latin-1", "backslashreplace").decode("unicode_escape").encode("latin-1").decode(
            "utf-8", "replace")
    return s[2:] if s[:2] in ("a/", "b/") else s


def hunks(path, a, b, files=(), memo=True):
    """({file: [(old_start, old_len, new_start, new_len, removed, added)]}, {binary files}) for
    `git diff -U0 a b`, or None when git fails. The parsed result is memoized (never the text)
    unless `memo` is False: the squash search's one-off diffs against trunk commits."""
    key = ("hunks", path, a, b, tuple(files))
    if key in _CACHE:
        return _CACHE[key]
    res = _hunks(path, a, b, files)
    if memo:
        _CACHE[key] = res
    return res


def _hunks(path, a, b, files):
    res, binary, st = {}, set(), {"old": None, "cur": None, "h": None}

    def eat(line):
        h = st["h"]
        if line.startswith("diff --git "):
            st.update(old=None, cur=None, h=None)
        elif line.startswith("--- ") and h is None:
            st["old"] = None if line == "--- /dev/null" else _name(line[4:])
        elif line.startswith("+++ ") and h is None:
            st["cur"] = st["old"] if line == "+++ /dev/null" else _name(line[4:])
        elif line.startswith("Binary files "):
            m = re.match(r"Binary files (.*) and (.*) differ$", line)
            if m:
                binary.add(_name(m.group(2)) if m.group(2) != "/dev/null" else _name(m.group(1)))
        elif HUNK.match(line):
            m = HUNK.match(line)
            st["h"] = (int(m[1]), int(m[2] if m[2] is not None else 1), int(m[3]),
                       int(m[4] if m[4] is not None else 1), [], [])
            res.setdefault(st["cur"], []).append(st["h"])
        elif h is not None and line[:1] == "-":
            h[4].append(line[1:])
        elif h is not None and line[:1] == "+":
            h[5].append(line[1:])

    rc = _run_pipe(path, [["diff", "-U0", "--no-renames", "--no-color", "--no-ext-diff", a, b,
                           *(["--", *files] if files else [])]], eat)
    return None if rc else (res, binary)


def _undone(path, after, x, change, files, sig=SIG):
    """Keys of the change's significant edits (lines `sig` matches) that diff(after, x) undoes;
    None when git fails."""
    h1, b1 = change
    d2 = hunks(path, after, x, files, memo=False)
    if d2 is None:
        return None
    h2, _ = d2
    out = set()
    for f in b1:
        if _git(path, "rev-parse", "-q", "--verify", f"{after}:{f}")[1] != \
                _git(path, "rev-parse", "-q", "--verify", f"{x}:{f}")[1]:
            out.add((f, "bin"))
    for f, hs in h1.items():
        if f in b1:
            continue
        added, gaps = {}, {}
        for _, _, ns, nl, rem, add in hs:
            added.update((ns + i, t) for i, t in enumerate(add) if sig.search(t))
            if not nl:
                gaps[ns] = {t for t in rem if sig.search(t)}
        for os_, ol, _, _, _, add in h2.get(f, []):
            if ol:
                out.update((f, "+", i) for i in set(added) & set(range(os_, os_ + ol)))
            back = set(add)
            for gp, dl in gaps.items():
                if dl & back and (os_ - 1 <= gp <= os_ + ol - 1 if ol else os_ == gp):
                    out.update((f, "-", gp, t) for t in dl & back)
    return out


def _mb(path, sha, target):
    rc, out = _git(path, "merge-base", sha, target)
    return out.strip() if rc == 0 and out.strip() else None


def arrival(path, a, b, target="HEAD"):
    """The first commit on target's first-parent line after merge-base(b, target) that contains
    the change a..b (module docstring), or None. a = b^ asks about one commit, a = F^ with a
    later b about F and what followed it, a = a review's base about what that review read."""
    key = ("arrival", path, a, b, target)
    if key in _CACHE:
        return _CACHE[key]
    _CACHE[key] = None
    mb = _mb(path, b, target)
    change = hunks(path, a, b) if mb else None
    if change is None:
        return None
    files = sorted(set(change[0]) | change[1])
    informative = _undone(path, b, mb, change, files) if files else None
    if not informative:
        return None
    rc, revs = _git(path, "rev-list", "--first-parent", "--reverse", f"{mb}..{target}", "--", *files)
    # the first commit to contain the change turns at least one of its edits from undone to
    # kept, so it adds one of its added lines or deletes one of its deleted ones (a speed-up:
    # skipping the real S could only block, never pass)
    plus = {t for hs in change[0].values() for h in hs for t in h[5] if SIG.search(t)}
    minus = {t for hs in change[0].values() for h in hs if not h[3] for t in h[4] if SIG.search(t)}
    log = _trunk_lines(path, mb, target)
    for s in revs.split() if rc == 0 else []:
        if s in log and not change[1] and not (log[s][0] & plus or log[s][1] & minus):
            continue
        gone = _undone(path, b, s, change, files)
        if gone is not None and 2 * len(informative - gone) > len(informative):
            _CACHE[key] = s
            return s
    return None


def _modes(path, a, b):
    """{file: new mode} for a..b's mode flips, adds and deletions — a deletion's mode is "" (the
    file absent), so deleting an empty file, which no hunk carries, is still an edit (11.1-r2-09);
    None when git fails."""
    rc, out = _git(path, "diff", "--raw", "--no-renames", "--no-abbrev", a, b)
    if rc:
        return None
    res = {}
    for ln in out.splitlines():
        meta, _, f = ln.partition("\t")
        parts = meta.split()
        if len(parts) >= 5 and parts[0] != ":" + parts[1]:
            res[_name(f) if f.startswith('"') else f] = "" if parts[1] == "000000" else parts[1]
    return res


def _mode_at(path, x, f):
    rc, out = _git(path, "ls-tree", x, "--", f)
    return out.split()[0] if rc == 0 and out.strip() else ("" if rc == 0 else None)


def kept_edits(path, a, b, x):
    """Strict preservation (scope 11 D53/D54): (kept, lost) — every edit of the change a..b that
    tree-ish x holds, and the ones it lacks — or None when git fails. An edit is any non-blank
    added or removed line (no word-character threshold: `}` and `9,` count, 11.1-r1-07) and any
    mode flip (key (file, "mode", mode)). A change with no edit gives (set(), set()): nothing to
    prove, which callers must not read as a failure, and a failure (None) must never be read as
    nothing to prove (11.1-r1-06). This is not `arrival`'s majority rule, and x is read as a tree,
    not by ancestry, so a heal's result or a target tip is judged by what it holds. Callers
    decide on `lost` alone: empty = preserved, all = absent, anything between = partial."""
    change = hunks(path, a, b)
    modes = _modes(path, a, b)
    if change is None or modes is None:
        return None
    files = sorted(set(change[0]) | change[1])
    every = _undone(path, b, a, change, files, ANY) if files else set()
    lost = _undone(path, b, x, change, files, ANY) if files else set()
    if every is None or lost is None:
        return None
    # A file the change edits but x does not hold at all holds none of its edits. Without this a
    # removed line reads as kept there (x lacks it because x lacks the file): radiology #43 on
    # staging, whose file an earlier PR of the same scope adds (WellMed 246, 2026-12-25).
    for f in files:
        if _git(path, "rev-parse", "-q", "--verify", f"{a}:{f}")[0] == 0                 and _git(path, "rev-parse", "-q", "--verify", f"{x}:{f}")[0] != 0:
            lost |= {k for k in every if k[0] == f}
    for f, mode in modes.items():
        have = _mode_at(path, x, f)
        if have is None:
            return None
        every.add((f, "mode", mode))
        if have != mode:
            lost.add((f, "mode", mode))
    return every - lost, every & lost


def _go_requires(text):
    """Line numbers (from 1) of a go.mod's requirements: `path version`, with or without `// indirect`,
    after `require` or inside its block, and the `require (` that opens one. The block is tracked because
    an `exclude (` block holds lines of the same shape, and those are decisions, not shared bumps."""
    out, block = set(), None
    for i, line in enumerate(text.split("\n"), 1):
        t = line.strip()
        code = t.split("//")[0].strip()
        if block:
            if code == ")":
                block = None
            elif block == "require" and GO_REQ.fullmatch(t):
                out.add(i)
            continue
        opens = re.fullmatch(r"(\w+)\s*\(", code)
        if opens:
            block = opens[1]
        one = re.fullmatch(r"require\s+(.+)", t)
        if block == "require" or (one and GO_REQ.fullmatch(one[1])):
            out.add(i)
    return out


def shared_edits(path, a, b):
    """The `kept_edits` keys of a..b that another change can hold by coincidence, or None when git
    fails: a line of only ASCII punctuation and whitespace (`}`, `});`, `],`), and a go.mod/go.work
    requirement (every PR that bumps the dependency writes the same line). Mode flips and binary
    files are never among them."""
    change = hunks(path, a, b)
    if change is None:
        return None
    out = set()
    for f, hs in change[0].items():
        old = new = frozenset()
        if os.path.basename(f) in GO_MOD:
            sides = []
            for rev, used in ((a, any(h[4] for h in hs)), (b, any(h[5] for h in hs))):
                rc, text = _git(path, "show", f"{rev}:{f}") if used else (0, "")
                if rc:
                    return None
                sides.append(_go_requires(text))
            old, new = sides
        for os_, _, ns, nl, rem, add in hs:
            out |= {(f, "+", ns + i) for i, t in enumerate(add) if not t.strip(PUNCT) or ns + i in new}
            if not nl:  # removed lines are keyed by text: shared only when every copy is
                own = {t for i, t in enumerate(rem) if t.strip(PUNCT) and os_ + i not in old}
                out |= {(f, "-", ns, t) for t in rem if t not in own}
    return out


def _trunk_lines(path, mb, target):
    """{commit: (added texts, removed texts)} for target's first-parent line after mb, each
    commit against its first parent (a merge's own diff included)."""
    key = ("lines", path, mb, target)
    if key not in _CACHE:
        res, cur = {}, [None]

        def eat(line):
            if line.startswith("commit ") and len(line) == 47:
                cur[0] = res.setdefault(line[7:], (set(), set()))
            elif cur[0] is not None and line[:1] in "+-" and line[:4] not in ("+++ ", "--- ") \
                    and SIG.search(line):
                cur[0][0 if line[0] == "+" else 1].add(line[1:])

        rc = _run_pipe(path, [["log", "--first-parent", "--diff-merges=first-parent", "-p", "-U0", "--no-color",
                               "--no-ext-diff", "--format=commit %H", f"{mb}..{target}"]], eat)
        _CACHE[key] = res if rc == 0 else {}
    return _CACHE[key]


def _patch_ids(path, *log_args):
    """{patch_id: commit} for `git log -p <log_args> | git patch-id --stable`, piped inside git
    (the patch text never reaches Python); {} when git fails."""
    out = {}

    def eat(line):
        parts = line.split()
        if len(parts) == 2:
            out[parts[0]] = parts[1]

    rc = _run_pipe(path, [["log", "-p", "--no-color", "--no-ext-diff", "--format=commit %H", *log_args],
                          ["patch-id", "--stable"]], eat)
    return out if rc == 0 else {}


def patch_match(path, sha, target="HEAD"):
    """A commit in merge-base(sha, target)..target with sha's patch-id, or None."""
    # never --no-merges here: with -1 it would walk past a merge to another commit's patch
    mine = _patch_ids(path, "-1", sha)
    mb = _mb(path, sha, target)
    if not mine or not mb:
        return None
    key = ("pids", path, mb, target)
    if key not in _CACHE:
        _CACHE[key] = _patch_ids(path, "--no-merges", f"{mb}..{target}")
    pid = next(iter(mine))
    hit = _CACHE[key].get(pid)
    return hit if hit and hit != sha else None


def trunk(path):
    """The repo's trunk ref, the cascade of scripts/repo-survey.sh: CROSS-REPO.md
    `trunk-branch:`, else origin/develop, else origin/HEAD's branch, else local develop/main.
    None when none resolves. Read-only: never fetches."""
    if ("trunk", path) in _CACHE:
        return _CACHE[("trunk", path)]
    names = []
    try:
        with open(os.path.join(path, "CROSS-REPO.md")) as fh:
            m = re.search(r"trunk-branch: *([A-Za-z0-9._/-]+)", fh.read())
        if m:
            names += [f"origin/{m[1]}", m[1]]
    except OSError:
        pass
    rc, head = _git(path, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD")
    names += ["origin/develop", *([head.strip()] if rc == 0 and head.strip() else []), "origin/main",
              "develop", "main"]
    _CACHE[("trunk", path)] = next((n for n in names if _ok(path, "rev-parse", "-q", "--verify",
                                                            f"refs/remotes/{n}" if n.startswith("origin/")
                                                            else f"refs/heads/{n}")), None)
    return _CACHE[("trunk", path)]


def targets(path):
    """What ships: [HEAD, trunk] — the branch the unit is on, or the trunk it merged into. Just
    [trunk] when HEAD is an ancestor of it (a stale or clean main checkout: whatever HEAD holds,
    trunk holds), just [HEAD] when there is no trunk."""
    t = trunk(path)
    if not t:
        return ["HEAD"]
    return [t] if _ok(path, "merge-base", "--is-ancestor", "HEAD", t) else ["HEAD", t]


def landed(path, sha, known=(), target=None):
    """How `sha` reached target (default: HEAD, else the trunk) in repo `path`: ("ancestor",
    None), ("patch-id", S), ("squash", S), or ("squash", S, L) when it rode in with its lane
    up to L — or None (not landed, or git cannot tell). `known` is every SHA the caller's
    records name; ones not in this repo are skipped."""
    if not sha or not os.path.isdir(path):
        return None
    if target is None:
        key = ("landed", path, sha, tuple(sorted(set(known))))
        if key not in _CACHE:
            dkey = _disk_key(path, sha, key[3])
            hit = _disk_get(path, dkey)
            if hit is not _MISS:
                _CACHE[key] = hit
            else:
                _CACHE[key] = _landed_bounded(path, sha, known)
                if not capped(path, sha):
                    _disk_put(path, dkey, _CACHE[key])
        return _CACHE[key]
    if _ok(path, "merge-base", "--is-ancestor", sha, target):
        return ("ancestor", None)
    if not _ok(path, "cat-file", "-e", f"{sha}^{{commit}}"):
        return None
    s = patch_match(path, sha, target)
    if s:
        return ("patch-id", s)
    s = arrival(path, f"{sha}^", sha, target)
    if s:
        return ("squash", s)
    for L in _descendants(path, sha, tuple(sorted(set(known))), target):
        s = arrival(path, f"{sha}^", L, target)
        if s:
            return ("squash", s, L)
    return None


_MISS = object()
DISK_VERSION = 1   # bump when what `landed` answers changes, so old answers are not reused
DISK_MAX = 20000   # entries kept per repo; the oldest go first


def _disk_on():
    return os.environ.get("VERIFY_LANDED_CACHE", "1") != "0"


def _disk_file(path):
    rc, out = _git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return os.path.join(out.strip(), "ai-skills", "landed-cache.json") if rc == 0 and out.strip() else None


def _disk_key(path, sha, known):
    """The answer's identity: the commit, the known SHAs this repo holds, and every target
    resolved to its commit — a moved trunk or HEAD, or a fetch that brings in a known SHA, is a
    different question. None (never kept) when sha is absent or a target won't resolve: a
    commit fetched later could still prove a landing."""
    rc, out = _git(path, "cat-file", "--batch-check", inp="".join(f"{s}\n" for s in (sha, *known)))
    if rc:
        return None
    lines = out.splitlines()
    if not lines or lines[0].split()[1:2] != ["commit"]:
        return None
    known = sorted(ln.split()[0] for ln in lines[1:] if ln.split()[1:2] == ["commit"])
    tips = []
    for t in targets(path):
        rc, out = _git(path, "rev-parse", "-q", "--verify", f"{t}^{{commit}}")
        if rc or not out.strip():
            return None
        tips.append(out.strip())
    k = hashlib.sha1("\n".join(known).encode()).hexdigest()[:16]
    return f"v{DISK_VERSION}|{sha}|{k}|{','.join(tips)}"


def _disk_load(path):
    ck = ("disk", path)
    if ck not in _CACHE:
        data = {}
        f = _disk_file(path) if _disk_on() else None
        if f:
            try:
                with open(f) as fh:
                    data = json.load(fh)
                if not isinstance(data, dict):
                    data = {}
            except (OSError, ValueError):
                data = {}
        _CACHE[ck] = data
    return _CACHE[ck]


def _disk_get(path, dkey):
    if dkey is None or not _disk_on():
        return _MISS
    v = _disk_load(path).get(dkey, _MISS)
    return tuple(v) if isinstance(v, list) else v


def _disk_put(path, dkey, answer):
    """Merge one answer into the file: re-read, add, trim, write to a temp file, rename. Two
    lanes writing at once can lose an entry, never corrupt the file; losing one costs a search."""
    f = _disk_file(path) if dkey is not None and _disk_on() else None
    if not f:
        return
    data = _disk_load(path)
    try:
        with open(f) as fh:
            disk = json.load(fh)
        if isinstance(disk, dict):
            data.update({k: v for k, v in disk.items() if k not in data})
    except (OSError, ValueError):
        pass
    data[dkey] = answer
    while len(data) > DISK_MAX:
        del data[next(iter(data))]
    try:
        os.makedirs(os.path.dirname(f), exist_ok=True)
        tmp = f"{f}.{os.getpid()}.tmp"
        with open(tmp, "w") as fh:
            json.dump(data, fh)
        os.replace(tmp, f)
    except OSError:
        pass  # a cache that cannot be written only costs the next run a search


def _landed_bounded(path, sha, known):
    """`landed` over every target, the squash search held to CALL_BUDGET git calls (above)."""
    ts = targets(path)
    if any(_ok(path, "merge-base", "--is-ancestor", sha, t) for t in ts):
        return ("ancestor", None)
    return _bounded(path, sha, lambda: next((h for t in ts for h in [landed(path, sha, known, t)] if h), None))


def arrival_bounded(path, a, b, target="HEAD"):
    """`arrival` under the same budget as `landed`: None when the search is cut short. An answer
    already found in this evaluation is returned first: the cap charges searches, not proofs
    (review adhoc-r3-03)."""
    key = ("arrival", path, a, b, target)
    if key in _CACHE:
        return _CACHE[key]
    return _bounded(path, f"{a}..{b}", lambda: arrival(path, a, b, target))


def _bounded(path, tag, search):
    """Run a squash search under CALL_BUDGET / TIME_BUDGET; None (and `tag` capped) when it runs
    out, or when the repo already has CAPPED_LIMIT capped searches. A search nested in one
    already bounded spends the outer budget."""
    if _SPEND["left"] is not None:
        return search()
    capped = _CACHE.setdefault(("capped", path), set())
    if len(capped) >= CAPPED_LIMIT:
        capped.add(tag)
        return None
    _SPEND.update(left=CALL_BUDGET, until=time.monotonic() + TIME_BUDGET)
    try:
        return search()
    except _Spent:
        capped.add(tag)
        return None
    finally:
        _SPEND.update(left=None, until=None)


def capped(path, sha):
    """True when `landed(path, sha)` answered None because its squash search was cut short."""
    return sha in _CACHE.get(("capped", path), set())


def _descendants(path, sha, known, target):
    """The known commits of this repo that sha is an ancestor of, off target, nearest first."""
    rc, out = _git(path, "cat-file", "--batch-check", inp="".join(f"{k}\n" for k in known))
    here = {ln.split()[0] for ln in out.splitlines() if ln.split()[1:2] == ["commit"]} if rc == 0 else set()
    near = []
    for L in here:
        if not L.startswith(sha) and _ok(path, "merge-base", "--is-ancestor", sha, L) \
                and not _ok(path, "merge-base", "--is-ancestor", L, target):
            rc, n = _git(path, "rev-list", "--count", f"{sha}..{L}")
            near.append((int(n) if rc == 0 else 1 << 30, L))
    return [L for _, L in sorted(near)]


def describe(how):
    """One phrase for a landing, for gate output."""
    if how is None:
        return "not landed"
    if how[0] == "ancestor":
        return "an ancestor"
    if how[0] == "patch-id":
        return f"rebase-merged as {how[1][:10]} (same patch-id)"
    return f"squash-merged in {how[1][:10]}" + (f" (with its lane up to {how[2][:10]})" if len(how) > 2 else "")
