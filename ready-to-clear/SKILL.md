---
name: ready-to-clear
version: 1.1.2
description: |
  Independent clear-readiness validation. Spawns a FRESH subagent that checks disk
  truth (progress files, closeout-prep ledger, PLANS-INDEX) against git truth
  (commits, dirty trees, branches) and runs a cold-resume test before any /clear
  suggestion is allowed. Use when asked "is it safe to clear", "ready to clear",
  "validate resume state", or "can I clear now". Also invoked as a MANDATORY gate
  by /plan (§11.8.4/§11.8.5), /scope (Step 8.4), and after /closeout, before those
  skills suggest /clear. Catches the end-of-context failure mode where the executing
  session believes it is done but progress/ledger/index writes were dropped.
allowed-tools:
  - Bash
  - Read
  - Glob
  - Grep
  - Agent
---

# /ready-to-clear — Clear-Readiness Validator

## 1. Why This Skill Exists

The `/clear` suggestion is emitted by the **most degraded context in the session** —
the end-of-context executing agent assessing its own completeness. That
self-assessment is exactly what fails: progress.md not updated, side-path fixes
unlogged, closeout half-run, PLANS-INDEX stale. The fix is structural, not
motivational: **the verdict must come from a fresh context that reads disk and git
only.** If a cold reader can't reconstruct the resume from disk, the session is not
ready to clear — no matter what the executing context believes.

Two hard rules:

1.1 **The validator never receives conversation narrative.** It gets paths and the
claimed state — nothing else. Passing "what we did" would contaminate the one
property that makes the check valid.

1.2 **The verdict gates the `/clear` suggestion.** `NOT READY` means the calling
context must remediate and re-validate. It must not suggest `/clear` with an
open `NOT READY` verdict — surface the failure list to the user instead.

## 2. Invocation Contexts

- **Standalone** — user asks "ready to clear?" at any point. Run Steps 3–6.
- **From /plan** — at §11.8.4 (a stop at a gate) and §11.8.5 (scope complete),
  before the `/clear` suggestion is emitted.
- **From /scope** — at Step 8.4.3, before telling the user to run `/clear`.
- **After /closeout** — /closeout intentionally leaves an uncommitted working tree
  (its safety boundary). The validator treats that as a **declared exception**
  (§5.6), not a pass — the dirty files must be enumerated in the verdict.

## 3. Input Assembly (calling context does this)

Collect **paths only**:

3.1 The active scope folder or standalone plan folder (scope.md / *-PLAN.md,
progress file, closeout-prep.md, artifacts/).

🔴 **`scope.md` is supplied as CONTEXT ONLY — never as an audit target.** It is a
design record written once, and its value is being **comparable** against the
progress file when retracing why a decision was made. Auditing it for currency is
actively harmful: the validator reports it stale, and the obvious fix is to edit it,
which destroys the before/after contrast. That has happened (WellMed scope 87,
2026-08-11 — a validator flagged scope.md's resume pointer and completion boxes; the
calling context duly ticked them, erasing which premises evidence had overturned on a
scope that was redesigned three times).

The ONE thing that may be checked on scope.md is whether it carries an **additive**
banner pointing at the live resume location. Its body being "out of date" is correct
behaviour, not a finding.

3.2 The list of repos plausibly touched this session. Union of:
- repos named in closeout-prep.md §2 (Files Changed)
- repos named in the scope.md Repo Graph (if present)
- the CWD repo

🔴 **Stay in the lane: audit THIS scope's resumability, not the machine's.** One scope
runs per context. The question is *"can a fresh session resume this scope, and does it
know what to re-derive?"* — **not** *"is every branch in these repos tidy."*

Out of lane, and therefore **not findings**:
- other scopes' branches, commits, unpushed counts, or dirty files — including on the
  same trunk this scope writes to
- the trunk's push state generally (other sessions push it; any count you write down
  is stale on arrival — and a stale count is the same defect this skill exists to catch)
- work parked in the target repo by another session

The **one** thing worth a line about other work: whether it physically blocks the
resume — e.g. the target repo's tree is parked on another branch, so the resume must
not assume a checkout. State that as a **navigation note in the resume reconstruction**,
not as a numbered failure, and do not count its commits.

In lane: this scope's folder, its plan/progress/index rows, its artifacts, its
branches, and any file this scope changed. Git facts are in lane only where they
carry this scope's work.

3.3 The **claimed state**, as a single factual sentence with no narrative, e.g.:
- "Claim: plan 96.2 tasks 1–4 complete, checkpoint at gate D reached."
- "Claim: scope 92 fully complete and archived."
- "Claim: /closeout ran; user has not yet committed."

3.4 The plans directory root (for PLANS-INDEX.md and TO-DO.md).

## 4. Spawn the Validator

**Dispatch is pre-authorized and non-negotiable — this skill has no degraded mode.**
Recent Claude Code versions default to not launching subagents unprompted. That
default does not apply here: this skill declares `Agent`, and a caller invoking it is
requesting exactly one thing — a verdict from a context that is not this one
(`~/.claude/CLAUDE.md`, "Subagent dispatch inside skills is pre-authorized").

4.0 **If the subagent cannot be spawned, return no verdict.** Do not self-assess, do
not fall back to checking §5 inline, do not return `READY` with a caveat. Emit:

```
VERDICT: UNAVAILABLE — validator could not be spawned ({reason})
Resume reconstruction: NOT ATTEMPTED
```

The calling skill treats `UNAVAILABLE` exactly as it treats `NOT READY`: **it must not
suggest `/clear`.** It says the gate could not run and why, and lets the user decide.

> **Why this fails closed instead of degrading.** §1's premise is that the `/clear`
> suggestion is emitted by the most degraded context in the session, assessing its own
> completeness — and that self-assessment is precisely what fails. A validator running
> *in* that context is not a weaker check, it is the failure being audited wearing the
> auditor's name. A missing verdict is honest; a self-issued one is worse than nothing,
> because the caller will quote it as independent.

4.1 Launch ONE fresh subagent (general-purpose, read-only mandate) with this prompt
shape — paths substituted, nothing added:

```
You are a cold-context auditor. You have NO knowledge of the session that
produced this state — that is deliberate. Read only what is on disk and in git.

Claimed state: {claim sentence}
Scope/plan folder: {path}
Repos to audit: {list of repo paths}
Plans dir: {path}

Run checks A–E below. Do not fix anything. Return the verdict contract in §6.
{paste §5 checks + §6 contract verbatim}
```

Do not summarize the session for the agent. Do not pre-answer any check.

## 5. The Checks

### 5.A Git truth

Per §3.2, git is examined **only where it carries this scope's work**. Classify first,
then check — a file or commit belonging to another scope is not a finding, and its
counts are not this skill's business.

- `git status --porcelain`, filtered to paths this scope touches — uncommitted work
  that belongs to THIS scope?
- `git log --oneline -10` + branch vs the plan's `**Branch:**` field — do commits exist
  for the tasks the claim says are done? Is the named branch real and at the stated ref?
- Unpushed commits **carrying this scope's work** at a phase boundary
  (`git rev-list @{u}..HEAD`) — /plan §8.5 requires push at phase end.

⚠ **Do not write a commit count, an ahead/behind number, or a dirty-file list into a
finding as something to be recorded in the docs.** Shared trunks move under you; a
number written to a progress file is stale before the fix commits, and you will have
manufactured exactly the drift you are auditing for. When push state genuinely matters,
the durable fix is an **instruction** ("verify with `git status -sb` before relying on
another clone"), never a number.

### 5.B Progress truth

**Scope of this check: the progress file, PLANS-INDEX.md and TO-DO.md ONLY.**
`scope.md` is excluded by §3.1 — do not report its contents as stale, and do not
count it when looking for entry points that disagree. What matters is that the
*status-bearing* documents agree with each other and with git.

- Resume Context (scope-level AND active plan subsection) — do "Last action" /
  "Next action" match what git says just happened? A Resume Context pointing at a
  task whose commit already exists = stale.
- Every task the claim says is complete has a ✅ entry in the resolved progress
  file (per /plan §2.3 — child plans write to the scope progress.md subsection,
  NOT a `<plan-stem>-PROGRESS.md`; the presence of an unmigrated stub file is
  itself a FAIL).
- Timestamps are plausible (a "complete" claim with a Resume Context untouched
  for the whole session is a red flag).

### 5.C Side-path capture (dropped-work detector)

Diff the set of files changed in git this session (committed + dirty) against the
union of files listed in the progress entries and closeout-prep.md §2. **Any file
changed on disk but logged nowhere is presumptively dropped side-path work** —
FAIL with the file list. This is the check that catches "I fixed something I
found along the way and it never made it into the record."

🔴 **This check is about WORK THAT HAPPENED, not about observations that could be
made again.** Do not extend it into "this data exists only in the session context,
therefore clearing destroys it, therefore write it down." Most measurement is
**re-derivable** — a read-only survey, a query, a `df` sweep — and the correct
durable record is **the method plus where to look**, not a snapshot.

A copied-in snapshot is actively worse than a pointer, on two counts: it goes stale
the moment the system moves (a fleet table captured at scoping is wrong by the time
the scope executes, and a stale table in an artifacts folder gets *trusted*), and it
teaches the next session to trust the copy instead of re-reading the source. Reading
current state into context at execution time is the right call; duplicating it at
scoping time is not.

So, when a referenced artifact does not exist on disk, ask **which kind** it is:
- **Re-derivable** (survey output, query result, a measurement) → NOT a failure.
  The check is whether the scope records **how to re-derive it and where the source
  of truth lives**. If it does, pass. If it doesn't, the fix is a pointer + method,
  never a pasted result.
- **Not re-derivable** (a decision and its rationale, a user's answer, an
  irreversible action's before-state, something observed in a system that has since
  changed) → FAIL as normal. This is what the check is for.

Conclusions drawn from re-derivable data are themselves not re-derivable — those
belong in the progress file's decision log, and that is where to check for them.

### 5.D Completion integrity (only when the claim says complete/archived)

- TODOs extracted to TO-DO.md with a section for this plan (/plan §11.2).
- PLANS-INDEX.md row status matches the claim (plan → Done; scope archival
  repointed paths per /scope Step 7.2).
- Parent scope progress.md: Plans table row updated + scope-level Resume Context
  repointed (/plan §6.8 step 7).
- Only when the claim is that the scope, or a standalone plan, is complete — closeout is due
  then and not at any other phase's end (/plan §11.6.2), so its absence there is no failure:
  closeout state is explicit. Either /closeout ran (evidence: doc-drift edits,
  summary, archive) or the deferral is durable (TO-DO.md entry + Resume Context
  "Open blockers" line — /plan §11.6). A closeout that is neither run nor
  durably deferred = FAIL.

### 5.E Cold-resume test (the sharpest check)

From disk alone, write the exact resume: the command a fresh session would run
(e.g., `/plan 96.3`) and the first concrete action it would take. If the
validator cannot produce this unambiguously — conflicting Resume Contexts, a
"next action" pointing at a completed task, no obvious entry point — FAIL,
regardless of how the other checks scored.

### 5.6 Declared exceptions

A dirty tree passes ONLY when it is declared: /closeout's intentionally
uncommitted edits, or WIP the user explicitly chose to leave (must appear in the
Resume Context "Open blockers" line). Exceptions are enumerated file-by-file in
the verdict — never silently absorbed.

## 6. Verdict Contract

The validator returns exactly:

```
VERDICT: READY | NOT READY | UNAVAILABLE
Resume reconstruction: {command + first action, or "COULD NOT RECONSTRUCT"}
Failures (numbered, empty if READY):
  1. [{check letter}] {what is wrong} → {the specific write/commit that fixes it}
Declared exceptions: {file list + reason, or "none"}
```

## 7. Remediation Loop (calling context)

7.1 On `NOT READY`: perform the listed fixes (these are exactly the writes the
skills already mandate — progress entries, ledger appends, commits, index rows),
then re-run the validator with the same inputs. The fix list is a to-do, not a
debate — do not argue with the cold reader from the degraded context.

7.2 Maximum 3 validation cycles. Still `NOT READY` after 3 → stop, present the
remaining numbered failures to the user inline, and do NOT suggest `/clear`.

7.2a On `UNAVAILABLE` there is nothing to remediate — the gate did not run. Do not
retry in-context, and do not suggest `/clear`. Report that the validator could not be
spawned, name the reason, and hand the decision to the user.

7.3 On `READY`: the calling skill may emit its `/clear` suggestion, quoting the
resume reconstruction line so the user sees what the next session will do:

> Validated ready to clear — cold-resume: `{command}` → {first action}.
