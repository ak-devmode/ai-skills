---
name: verify
version: 0.12.0
description: |
  Independent verification of a unit of scoped work. A deterministic runner executes
  every finish-condition row the unit owns and records evidence; a judge from the
  opposing model family (codex, headless, fresh context, read-only) reads that evidence
  plus git and decides — one-way: it can confirm or downgrade a runner result, never
  upgrade one. Reports the evidence rung per check, never a score, then runs the
  verdict gate that decides whether the unit may be marked Done.

  Use when asked to "verify", "/verify", "verify this phase", "verify plan 5.1",
  "check this was built as scoped", "run the finish conditions", or at a /plan
  checkpoint and at /closeout. Never asks the author for data: disk, git and the
  running app only. `/verify --demo` runs a fixture with six planted defects and a
  clean control (~2 minutes) — the first thing to run after setup.

  **Lean is the default** (plan 7): the runner and gate are unchanged, and the judge is
  one Sonnet subagent reading one packed bundle (every input inlined, the diff capped at
  1,500 lines), with no codex. `AI_SKILLS_REVIEW_MODE=full` or `--full` restores the codex
  judge. A unit's fix loop runs to 2 runs on its own; past that it asks, unless only
  process nits are left (noted as accepted).
allowed-tools:
  - Bash
  - Read
  - Glob
  - Grep
  - Agent
---

# /verify — Independent Verification

## 1. Why This Skill Exists

Two scopes closed on "it said so" while shortcutting what the scope asked for, and the
retro found the instruction was never the gap — an independent loop was. So: a script
runs the checks (it cannot be talked out of a red result), and a judge that did not
write the work reads the evidence. The contracts are in `templates/verify-contracts.md`;
this skill is the procedure. Every step with one right answer is a script call below —
do not re-implement one in prose.

1.1 **The judge never receives narrative.** It gets the prompt `judge.py prepare`
renders from disk — finish table, the run's records, the revision range. Never paste
what the session did, why, or what it believes. That is the one property that makes
the verdict worth having (same rule as `/ready-to-clear` §1.1).

1.2 **Never ask the author for data.** If a fact is not on disk, in git, or observable
in the running app, the check is `inconclusive` and becomes a lever candidate.

1.3 **Report the rung, never a score.** 1 said so · 2 pointed at the line · 3 showed the
bad case can't happen · 4 ran a script that fails loud · 5 reproduced in the running app.

---

## 2. Inputs

2.0 **`--demo`** — run `python3 ~/Projects/ai-skills/verify/scripts/demo.py` (Bash timeout
≥ 900 s) and present its output as-is: six planted defects (`verify/tests/fixtures/notes/README.md`),
each caught by name, and a clean control that passes. Nothing else in this skill runs. If it
prints `No judge ran`, say so first and give its fix line; the deterministic half still ran.

2.0.1 **Stale clone.** First, run `python3 ~/Projects/ai-skills/scripts/clone-behind.py`.
Show every line it prints to the user before anything else. It never blocks.

2.1 **Unit** — a plan number (`5.1`). The scope folder holds `finish-conditions.md`,
`closeout-prep.md` (base SHAs) and `artifacts/`. Resolve the plans dir with
`~/Projects/ai-skills/scripts/resolve-plans-dir.sh`; the scope folder is
`<plans>/<N>-<slug>/`. A scope folder inside a herdr worktree is checked against that
worktree, not the main checkout (`verify-contracts.md` §3.2.1) — no `--projects` override.

2.2 **No `finish-conditions.md`** — stop. Report that the scope predates the gate and
that `/plan` drafts and writes a table (no approval, `verify-contracts.md` §3.1.1). Do not invent rows here.

2.3 **Revision range** — per repo, `base..HEAD`, base from the ledger
(`ledger-init.sh --repo`). An older phase with no recorded base: pass
`--range REPO=BASE..HEAD` explicitly and say where the base came from. A repo reviewed in lanes
(`verify-contracts.md` §6.6) always needs it, ending at the head that holds every lane. **An empty range
is a failure**, never a clean pass — on a direct-to-main repo a branch diff is empty by
construction, which is why the range is explicit. A **commit-less unit** (its plan stub
has no Review task, `/scope` §5.9: wiring inside a third-party app, a human-only step)
passes `--no-commits` to `judge.py prepare`: the judge works from the runner evidence
and the scope. The flag is refused when the ledger shows commits in the unit's range.

Set once for the steps below:

```bash
S=~/Projects/ai-skills/scripts; V=~/Projects/ai-skills/verify/scripts
SCOPE=<scope folder>; UNIT=<N.P>
TABLE=$SCOPE/finish-conditions.md
LOG=$($S/verify-run.py log-path --scope $SCOPE --unit $UNIT)   # non-zero exit = stop, report it
MODE=$($S/review-mode.py [--full|--lean])   # pass the user's flag through, if any
```

`LOG` sits in `$SCOPE/artifacts/` unless the table's `**Evidence:**` line names a private home
(`verify-contracts.md` §7.4). Never build the path by hand.

2.4 **Mode.** `MODE` is one line, `mode: <lean|full> (<flag|env|default>)`. Exit 2 (both
flags, or a bad `AI_SKILLS_REVIEW_MODE`) is a stop: report it and don't pick a mode
yourself. `full` runs §3 as written. `lean` adds `--lean` to §3.2 and replaces §3.3–§3.5
with §3.5.1.

---

## 3. Procedure

3.1 **Run the checks.** `$S/verify-run.py run --table $TABLE --log $LOG --owner $UNIT`
— note the `run_id:` it prints. A non-zero exit here is information, not a stop: the
failed rows are recorded as evidence. Exit 3 (malformed table) or a class-A placement
refusal *is* a stop — report it with its message. Each repo's rows run at the head the unit
was reviewed at, in a throwaway worktree, so uncommitted edits are never tested; `--range
REPO=BASE..REV` names another (`verify-contracts.md` §4.3a). Never pin one by hand. Long rows go
through the `heavy` queue (§4.3b there) and may wait for a slot: run this step in the background.

3.2 **Render the judge prompt.** `$V/judge.py prepare --scope $SCOPE --unit $UNIT
--run-id $RUN [--range …] [--lean]` → prints `prompt:` and `schema:` paths and an `effort:` line
(`$EFFORT`, scaled to the unit's diff); the prompt's directory
is the scratch `$WORK` for this run (`OUT=$WORK/answer-$RUN.json`). Exit 3 (no range,
empty range) is a stop.

3.3 **Probe codex — fresh, every call.** `$S/codex-exec.py probe`. The last stdout line
is the judge line: `codex <model>` means proceed with §3.4; `none <reason>` means §3.5.
Never reuse an earlier probe result, and never use gstack's probe (it caches failures).

3.4 **codex judges.**
```bash
$S/codex-exec.py exec --prompt $PROMPT --schema $SCHEMA --out $OUT --cd $SCOPE --timeout 600 --effort $EFFORT
```
Bash tool timeout above 600 s. Last stdout line `codex <model>` → record with that exact
line (§3.6). `none <reason>` → §3.5 with that reason.

3.5 **Fallback: a fresh Claude subagent.** Dispatch is pre-authorized — this skill
declares `Agent`. Spawn one subagent whose entire prompt is: "Read `<PROMPT>` and follow
it exactly. Write only the JSON object it asks for, matching `<SCHEMA>`, to `<OUT>`. Do
not modify any other file." Nothing else — no narrative. Its judge line is
`claude-fallback <the reason codex could not judge>`. If the subagent cannot be spawned
or writes nothing usable, the judge line is `none <reason>`: skip §3.6 and finalize with
`--judge 'none <reason>'`. A fallback or `none` judge is not a failure of this skill; it
is recorded, and the index shows `⚠ judge:` until a codex verdict clears it.

3.5.1 **Lean: one Sonnet subagent, no codex probe.** Spawn it with `model: sonnet` and
the §3.5 prompt, adding: "Read no other file and run no command." The lean bundle
already inlines every input and lists what it couldn't fit, and the judge marks a check
it can't decide `inconclusive`. The judge line is `claude-lean $MODE`. If the subagent
writes nothing usable, the judge line is `none <reason>`, as in §3.5. Never escalate to
`full` on your own: that is the user's `--full`.

3.6 **Record the verdict.** `$V/judge.py record --scope $SCOPE --unit $UNIT --run-id $RUN
--judge "<judge line>" --input <OUT> --prompt <PROMPT>`. Exit 3 (malformed answer — a check
missing, an unknown lens, an accepted nit with no `nit_checks` line) records nothing and prints `retry-prompt: <path>`: the prompt plus
exactly what was wrong. Re-run the same judge once on that path and record again. Refused
twice → finalize with `--judge 'none malformed judge output'`. The gate then reports those
judge rows **NOT-JUDGED**, which is never a block (`verify-contracts.md` §5.4.3).

3.7 **Finalize.** `$S/verify-run.py finalize --log $LOG --run-id $RUN --table $TABLE` (add
`--judge 'none <reason>'` when §3.6 did not record). This applies the authority rule and
writes the one `final` line, plus the public summary when the table declares an evidence home. If
only the summary write failed, run the same command again: it rewrites the summary, not the verdict.

3.8 **Gate and report.** `$V/judge.py report --scope $SCOPE --unit $UNIT --run-id $RUN --mode "$MODE"`
writes `verify-$UNIT-report.md` beside `$LOG` and prints the gate verdict. A declared home is in
another repo: commit the evidence there, and the summary with the scope. Nothing you write in the
public repo (`progress.md`, a commit message, a PR) quotes it: name the check, the run and the
report's path (`verify-contracts.md` §7.4). Advisory mode is
the default until five scopes pass cleanly: blocks are reported, the unit is not held.
Its exit status is the gate's — `1` blocked, `3` the gate itself errored (the report says
`GATE ERROR` and stderr carries the cause); report a `3`, never read it as a pass.

3.9 **Run cap — standing policy at 2 runs.** From a unit's second finalized run on, `report`
prints `[CONVERGENCE] verify <unit> run <n> of 2: STOP` (`verify-contracts.md` §4.10). Run 2
follows run 1 without asking: fix what the first run found, then run again. At the STOP:

- **Only process nits left** — a comment that doesn't match, a stale table, a timestamp more
  than an hour old, doc wording: note each as accepted in the unit's closing summary and
  accept the gate as reported. Never another run for a nit.
- **Anything else** — a failed or downgraded check that is not a nit, a design decision, the
  same check failing in both runs, or a fix that raised a new edge case (propose the reframe):
  bring it to the user, inline: `1.` one more run, or `2.` stop here and accept the gate as
  reported. Ask again before each further run.

At the STOP, when the gate is not a clean PASS, `report` also writes one one-way `generic`
packet (`scripts/packet_emit.py`, outbox in the repo it runs in, `PACKET <id>` printed, stable
id per run): options stop-and-accept, one more run, propose a reframe. The inline question
above still applies when `DECISION_QUEUE_URL` is unset; a packet that cannot be written only
warns. A clean PASS at the cap is the nit-only case and writes none.

Lean and full runs count toward the same cap.

**Accepted nits are spot-checked inside the run, never in one of their own.** The judge gives
every `accepted` disposition one `nit_checks` line (`verify-contracts.md` §4.4.1). Only a
`misfiled` line — "this is a defect" — surfaces, as a finding of that run in its report; treat it
like any other finding at the stop above. It never triggers another run on its own.

> **Why (Alex, 2026-10-18, WellMed scope 171).** A per-run check-in stopped every unit for
> a yes that was always given, and nits drew whole extra runs. The loop now runs on its own
> and stops only where the user's judgment is the input (`review/SKILL.md` §5.1).

---

## 4. Standard Rows

These make the lenses checkable. `scripts/finish-table.py init` writes them for each
phase (`/scope` Step 5.10, and `/plan`'s self-heal), with check_ids prefixed `p<P>-`.
Owner = the unit. A row that runs a live-model eval tier sets that tier's env flag
(`VERIFY_EVAL=1` for this repo's fixtures), or the tier is skipped and the row ends
inconclusive (5.2's `p2-fixtures`).

Nobody approves the table (`verify-contracts.md` §3.1.1), so the judge also reads the rows
themselves: its `weak-row` lens flags a row too weak for its deliverable, and a deliverable
no row covers. Advisory: it appears in the report and the phase report. It never replaces the
`evidence` downgrade: a row whose check does not prove its deliverable is still downgraded.

| check_id | check | rung | when |
|---|---|---|---|
| `names-resolve` | `python3 ~/Projects/ai-skills/scripts/resolve-identifiers.py --repo . --range $VERIFY_BASE..HEAD` | 4 | every unit that commits code |
| `scope-deliverables` | `judge` | 2 | always |
| `no-overbuild` | `judge` | 2 | every unit that commits code |
| `test-plan-followed` | `judge` | 2 | a `/plan-eng-review` test plan exists |
| `rejections-justified` | `judge` (the runner passes it when there is no standing rejection) | 2 | `/review` ran on the unit |
| `faithful-port` | a source-vs-destination diff command, or `judge` | 4 / 2 | the scope ports or follows a source artifact |

`$VERIFY_BASE` is exported by the runner from the ledger's base for that row's repo.
On a docs-only range `names-resolve` prints `not applicable: …` and exits 0 — a clean pass,
which the judge confirms from the diff rather than refusing as vacuous. Keep the standard
command: no exit-3 wrapper and no `unreachable_ok` for it.
Disposition *coverage* (every finding dispositioned) is the gate's job, not a row.

**Faithful-port rule.** Where a scope says to port or follow a source: read the source →
produce → read the result back *from the destination* → diff per unit → done only on an
empty diff or differences all on a pre-approved exceptions list. A port verified any
other way is at most rung 1, whatever it claims.

For a printed report, form or any PDF, the diff command is
`uv run ~/Projects/ai-skills/verify/scripts/pdf-layout-diff.py diff REF OUT --exceptions FILE.json`. It
compares every text run's face, weight, size, colour, position and width, and every box and rule. The
exceptions file is the approved list. Render REF from the source with the same data as OUT: a reference
built by hand, or one holding other data, measures nothing. IRIS plan 17 is the worked example
(`infra/verify/report-format/`).

---

## 5. Reporting

5.1 Lead with the mode line, the gate verdict and the judge line, then one line per check: result,
rung reached / required, reason. Then findings, highest severity first, each naming its
check. Then lever candidates — recorded, not built; a lever is built on the second
sighting from a different scope or run.

5.2 **Never soften a block.** An `inconclusive` is not "probably fine". A fallback judge
is stated as a fallback, in the first line.

5.3 **Public repos hold class-B verdicts on their own content only.** Class-A evidence
stays in the product's private scope folder; the runner enforces this and a refusal is
reported, never worked around. A public scope that needs such rows declares a private home
(`verify-contracts.md` §7.4); that is the user's call, so propose the line and stop.
