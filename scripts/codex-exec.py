#!/usr/bin/env python3
"""codex-exec.py — run codex headless as the opposing voice, and say honestly when it
could not run. Shared by /verify (judge) and /review (gate).

Approach: `probe` answers "can codex judge right now?" fresh on every call — never a
cached result — with `codex --version` and a one-line `codex exec` ping. `exec` runs a
prompt in a read-only sandbox with an output schema and a timeout, and checks the answer
is JSON. Both print exactly one judge line on their last stdout line (verify-contracts.md
§4.6): `codex <model codex reported>` on success, `none <reason>` on every failure mode —
not installed, not authed, model unusable, timeout, empty, refusal, malformed. None of
those can come out as a codex line, so none can pass. The model is a *family* (`sol`,
like Claude's `opus`), resolved on every call from codex's own model list to its current
slug, following any retirement `upgrade`. Unresolvable is `none …`, never codex's default
(which drifted to a frontier model once, unnoticed). The model that actually ran is read
from the banner codex prints on stderr and must be the one requested.
stdin is always closed: codex otherwise waits for more input and a headless run hangs.

Usage:
  codex-exec.py probe [--timeout S]
  codex-exec.py exec --prompt FILE --out FILE [--schema FILE] [--cd DIR] [--timeout S]
                     [--effort LEVEL]
  env VERIFY_CODEX_BIN overrides the codex binary (tests use fakes).
  env VERIFY_CODEX_MODEL is a family (default `sol`) or an exact slug; CODEX_HOME locates
      codex's model cache (default ~/.codex).
  Account (Alex, 2026-11-16): an explicit CODEX_HOME always wins. Otherwise homelab2026 runs on
      the integrations account (~/.codex-int), and elsewhere codex-alex is used until its 5h or
      7d window reaches CODEX_ALEX_SWITCH_PCT (default 60) per placement.py, then ~/.codex-int.
      The choice is printed on stderr. Skipped when VERIFY_CODEX_BIN is set (tests).
  Fallback (Alex, 2026-11-20): when the chosen account answers `out of credits` or `not authed`,
      the same call is retried ONCE under the next existing account home (~/.codex, ~/.codex-int,
      ~/.codex-alex; env CODEX_EXEC_ALT_HOMES, colon-separated, overrides the list) and the switch is
      printed on stderr. Only those two reasons switch: any other failure is about the prompt or
      codex itself and would fail the same way. CODEX_EXEC_NO_FALLBACK=1 turns it off.
Output: diagnostics on stderr (§10 messages); the judge line as the last stdout line.
Exit:   0 codex ran and answered · 1 a failure mode (judge line is `none …`) · 2 usage
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_lib as vl  # noqa: E402

DOCS = f"{vl.CONTRACT} §4.6"
QUOTA = re.compile(r"(?i)out of credits|insufficient[_ ]quota|quota exceeded|usage limit|billing")
AUTH = re.compile(r"(?i)not logged in|login|unauthori[sz]ed|401|api key|authenticat")
CAPACITY = re.compile(r"(?i)at capacity|try a different model|overloaded")
MODEL_ERR = re.compile(r"(?i)model .*(not (found|supported|available)|does not exist|unsupported)|"
                       r"unknown model|invalid model|upgrade")


def codex_bin():
    return os.environ.get("VERIFY_CODEX_BIN") or shutil.which("codex")


def model_from(stderr):
    m = re.search(r"^model:\s*(\S+)", stderr, re.M)
    return m.group(1) if m else None


def resolve_model():
    """(slug, None) or (None, fail-args). An exact slug is used as given, never upgraded (an
    override means exactly that — review 5.2-r2-03); a family resolves to the best-priority
    listed `*-<family>` model in codex's cache, then follows `upgrade`."""
    want = os.environ.get("VERIFY_CODEX_MODEL") or "sol"
    cache = os.path.join(os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex"), "models_cache.json")
    why = f"{cache}: no models listed"
    try:
        with open(cache, encoding="utf-8") as fh:
            models = {m["slug"]: m for m in json.load(fh)["models"]}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        models, why = {}, f"{cache}: {exc}"
    if want in models or re.search(r"\d", want):
        return want, None  # an explicit slug, used as given even if the cache doesn't know it
    slug = min(
        (s for s, m in models.items() if s.endswith(f"-{want}") and m.get("visibility") == "list"),
        key=lambda s: models[s].get("priority", 99), default=None)
    for _ in range(5):
        up = (models.get(slug) or {}).get("upgrade") or {}
        if not up.get("model"):
            break
        slug = up["model"]
    if slug:
        return slug, None
    return None, (f"codex model family {want} unresolved", why if not models else f"no listed `*-{want}` model",
                  "run codex once to refresh its model cache, or set VERIFY_CODEX_MODEL to a slug", "tooling")


def ran(err, slug):
    """fail-args when the banner is missing or names a model other than the one requested."""
    model = model_from(err)
    if not model:
        return None, ("codex did not report its model", "no `model:` line on stderr", "check codex version output",
                      "tooling")
    if model != slug:
        return None, ("codex ran a different model", f"asked for {slug}, banner says {model}",
                      "check VERIFY_CODEX_MODEL and ~/.codex/config.toml", "tooling")
    return model, None


LAST_FAIL = [None]  # the reason of the last `none …` line, read by the account fallback
ACCOUNT_REASONS = ("codex out of credits", "codex not authed")


def fail(reason, found, nxt, cause="environment"):
    LAST_FAIL[0] = reason
    print(vl.message("WARN", f"codex cannot judge: {reason}", "codex installed, logged in, and answering",
                     found, "codex-exec.py", cause, nxt, DOCS), file=sys.stderr)
    print(f"none {reason}")
    return vl.EXIT_FAIL


ERROR_LINE = re.compile(r"^\s*(?:ERROR|Error|error)\b\s*:")


def last_error_line(text):
    """codex's own failure line: the LAST `ERROR:` / `Error:` line of a stream, "" when none."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ERROR_LINE.match(ln)]
    return lines[-1] if lines else ""


def classify(rc, stderr, stdout=""):
    """Reason for a non-zero codex exit, read ONLY from codex's own last error line on each
    stream (codex prints some errors on stdout). Never the whole output: it carries the
    session transcript — the files codex read — and a repo whose text says "billing" or
    "usage limit" (wellmed-finance's CLAUDE.md, 2026-12-17) turned every failure there into
    `out of credits`. Quota is checked first — an out-of-credits workspace once read as
    `not authed`."""
    both = f"{stdout}\n{stderr}"
    tail = " ".join(both.strip().splitlines()[-3:])[:300] or f"exit {rc}"
    errs = "\n".join(e for e in (last_error_line(stdout), last_error_line(stderr)) if e)
    if QUOTA.search(errs):
        return "codex out of credits", errs[:300], "add credits or wait for the usage reset, then codex-exec.py probe"
    if CAPACITY.search(errs):  # OpenAI-side, per model: the account is fine, another model may answer
        return "codex model at capacity", errs[:300], "retry later, or set VERIFY_CODEX_MODEL to another family"
    if AUTH.search(errs):
        return "codex not authed", errs[:300], "codex login"
    if MODEL_ERR.search(errs):
        return "codex model unusable", errs[:300], "npm i -g @openai/codex@latest, then codex-exec.py probe"
    return f"codex exited {rc}", errs[:300] or tail, "run the same codex exec by hand and read ~/.codex/logs/"


def run_codex(args, timeout):
    """(rc or None on timeout, stdout, stderr)."""
    try:
        p = subprocess.run([codex_bin(), *args], stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired as exc:
        err = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
        return None, "", err


def check_installed():
    b = codex_bin()
    if not b or not os.path.exists(b):
        return "codex not installed", "no `codex` on PATH", "npm i -g @openai/codex && codex login"
    try:
        v = subprocess.run([b, "--version"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "codex not runnable", str(exc), "reinstall: npm i -g @openai/codex"
    if v.returncode != 0:
        return "codex not runnable", (v.stderr or v.stdout).strip()[:200], "reinstall: npm i -g @openai/codex"
    return None


def cmd_probe(a):
    bad = check_installed()
    if bad:
        return fail(*bad)
    slug, why = resolve_model()
    if why:
        return fail(*why)
    rc, out, err = run_codex(["exec", "-s", "read-only", "--ephemeral", "--skip-git-repo-check",
                              "--color", "never", "-m", slug, "Reply with exactly: pong"], a.timeout)
    if rc is None:
        return fail("codex probe timed out", f"no answer in {a.timeout}s", "retry; check network and ~/.codex/logs/")
    if rc != 0:
        return fail(*classify(rc, err, out))
    if "pong" not in out.lower():
        return fail("codex probe answered unexpectedly", repr(out.strip()[:120]), "run `codex exec 'say pong'` by hand")
    model, why = ran(err, slug)
    if why:
        return fail(*why)
    print(f"codex {model}")
    return vl.EXIT_PASS


def cmd_exec(a):
    bad = check_installed()
    if bad:
        return fail(*bad)
    try:
        with open(a.prompt, encoding="utf-8") as fh:
            prompt = fh.read()
    except OSError as exc:
        print(vl.message("ERROR", "cannot read the prompt", "a readable prompt file", str(exc), a.prompt,
                         "tooling", "re-render the prompt", DOCS), file=sys.stderr)
        return vl.EXIT_USAGE
    slug, why = resolve_model()
    if why:
        return fail(*why)
    if os.path.exists(a.out):
        os.remove(a.out)  # a stale answer must never be read as this run's
    args = ["exec", "-s", "read-only", "--ephemeral", "--skip-git-repo-check", "--color", "never",
            "-m", slug, "-c", f'model_reasoning_effort="{a.effort}"', "-o", a.out]
    if a.schema:
        args += ["--output-schema", a.schema]
    if a.cd:
        args += ["-C", a.cd]
    rc, out, err = run_codex(args + [prompt], a.timeout)
    if rc is None:
        return fail("codex timed out", f"no answer in {a.timeout}s", "split the prompt or raise --timeout")
    if rc != 0:
        return fail(*classify(rc, err, out))
    text = open(a.out, encoding="utf-8").read().strip() if os.path.exists(a.out) else ""
    if not text:
        return fail("codex returned an empty answer", "empty last message", "re-run; check the prompt size",
                    cause="tooling")
    try:
        doc = json.loads(text)
    except ValueError:
        if re.search(r"(?i)\b(i can(no|')t|i'm unable|i won't|cannot help)\b", text[:400]):
            return fail("codex refused", text[:160].replace("\n", " "), "reword the prompt", cause="tooling")
        return fail("codex answer is malformed", f"not JSON: {text[:120]!r}", "check --schema is passed",
                    cause="tooling")
    if not isinstance(doc, dict):
        return fail("codex answer is malformed", f"JSON {type(doc).__name__}, not an object", "check --schema",
                    cause="tooling")
    model, why = ran(err, slug)
    if why:
        return fail(*why)
    print(f"codex {model}")
    return vl.EXIT_PASS


def pick_codex_home():
    """Choose the codex account when the caller did not (see the module docstring)."""
    if os.environ.get("CODEX_HOME") or os.environ.get("VERIFY_CODEX_BIN"):
        return
    alt = os.path.expanduser("~/.codex-int")
    if not os.path.isdir(alt):
        return
    if os.uname().nodename.split(".")[0] == "homelab2026":
        os.environ["CODEX_HOME"] = alt
        print("codex-exec: account int (homelab2026 default)", file=sys.stderr)
        return
    limit = int(os.environ.get("CODEX_ALEX_SWITCH_PCT") or 60)
    placement = os.path.join(os.path.dirname(os.path.abspath(__file__)), "placement.py")
    try:
        out = subprocess.run([sys.executable, placement, "recommend", "--json"], stdin=subprocess.DEVNULL,
                             capture_output=True, text=True, timeout=60).stdout
        d = json.loads(out)
        me = next(c for c in d["candidates"] if c.get("machine") == d.get("local")
                  and c.get("account") == "alex" and c.get("seat") == "codex")
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, StopIteration) as exc:
        print(f"codex-exec: account alex (usage unreadable: {type(exc).__name__})", file=sys.stderr)
        return
    used = max(me.get("used_5h") or 0, me.get("used_7d") or 0)
    if used >= limit:
        os.environ["CODEX_HOME"] = alt
        print(f"codex-exec: account int (codex-alex at {used}% >= {limit}%)", file=sys.stderr)
    else:
        print(f"codex-exec: account alex ({used}% used)", file=sys.stderr)


def alt_homes():
    """Account homes to fall back to, in order, excluding the one just used."""
    raw = os.environ.get("CODEX_EXEC_ALT_HOMES")
    homes = raw.split(":") if raw else [os.path.expanduser(h) for h in ("~/.codex", "~/.codex-int", "~/.codex-alex")]
    cur = os.path.realpath(os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex"))
    return [h for h in homes if h and os.path.isdir(h) and os.path.realpath(h) != cur]


def with_fallback(run, a):
    """Run once; on an account failure, run once more under the next account home."""
    rc = run(a)
    if rc != vl.EXIT_FAIL or LAST_FAIL[0] not in ACCOUNT_REASONS or os.environ.get("CODEX_EXEC_NO_FALLBACK") == "1":
        return rc
    alts = alt_homes()
    if not alts:
        return rc
    was = os.environ.get("CODEX_HOME") or "~/.codex"
    os.environ["CODEX_HOME"] = alts[0]
    print(f"codex-exec: {LAST_FAIL[0]} under {was}; retrying once under {alts[0]}", file=sys.stderr)
    return run(a)


def main(argv):
    ap = argparse.ArgumentParser(description="Run codex headless (probe | exec).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("probe")
    p.add_argument("--timeout", type=int, default=90)
    e = sub.add_parser("exec")
    e.add_argument("--prompt", required=True)
    e.add_argument("--out", required=True)
    e.add_argument("--schema")
    e.add_argument("--cd")
    e.add_argument("--timeout", type=int, default=600)
    e.add_argument("--effort", default="high", choices=("low", "medium", "high", "xhigh"))
    try:
        a = ap.parse_args(argv)
    except SystemExit as exc:
        return vl.EXIT_USAGE if exc.code else vl.EXIT_PASS
    pick_codex_home()
    return with_fallback(cmd_probe if a.cmd == "probe" else cmd_exec, a)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
