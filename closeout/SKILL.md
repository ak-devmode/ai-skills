---
name: closeout
version: 1.10.0
effort: high
description: |
  Local repo self-heal after a /plan run. Consumes closeout-prep.md and leaves the
  repo healthier than /plan found it: re-runs tests, spot-checks pattern references,
  triages new patterns, repairs doc drift in CLAUDE.md / README / ARCHITECTURE / docs,
  writes cross-cutting memory entries, and archives the scope via /plan's §11 code path.

  Scope is the local repo only — for recursive self-heal across CROSS-REPO.md neighbors,
  use /closeout-extended instead.

  Use when asked to "closeout", "close out the plan", "self-heal this repo",
  "finalize the scope", "wrap up the plan", or as the follow-up prompted by /plan §11.6
  after a plan completes. Also triggers when /plan reports "all tasks complete" and asks
  whether to run closeout now.
allowed-tools:
  - Bash
  - Read
  - Glob
  - Grep
  - Write
  - Edit
---

# /closeout — Local Repo Self-Heal

This skill is the per-repo engine for the closeout-skills framework. It reads the
closeout-prep.md ledger that /plan appended throughout execution and uses it to
self-heal the local repo: verify pattern references still resolve, apply documentation
drift fixes, run tests, archive the scope.

For cross-repo self-heal (Pattern Sources and Consumers from CROSS-REPO.md),
/closeout-extended wraps this skill — same engine, applied per repo across
the graph.

---

## 1. How It Works

`/closeout` runs twelve steps in order. Each step is conditional — if its inputs are
absent (e.g., no §3 entries in the ledger), the step logs "skipped, no input" and
moves on. The skill is **safe to re-run**: each step is idempotent on healthy state,
so running /closeout twice on a healed repo produces no diff on the second pass.

**Two steps are NOT conditional.** Step 11 (archive) always runs — it is what
"closeout" means, and skipping it leaves the scope indistinguishable from active work
(§13.0). Step 12 always runs the archive gate script before reporting anything
(§14.0). A missing ledger degrades the run (§3.1a); it never cancels these two.

```
  Step 1  Read closeout-prep.md → LEDGER-LESS MODE if absent (never halt)
  Step 2  Verify scope/plan branch is checked out
  Step 3  Run local test suite (--skip-tests bypasses, with loud flag)
  Step 3a Verification verdict: gate --all, /verify what's missing, levers, feature map (§5.6)
  Step 4  §3 spot-check: do referenced patterns still exist at file:line?
  Step 5  §4 triage: surface "fold into <source>" recommendations
  Step 6  §7 doc drift edits (two-pass: grep-all + LLM-review CLAUDE/ARCH)
            + §8.7a service-doc sweep when a contract was retired/renamed
  Step 7  ARCHITECTURE.md drift validation + edits
  Step 8  Trio sync via /cross-repo-init (CROSS-REPO.md + trio template drift; idempotent)
  Step 9  §10 coverage report (read-only — no auto-fix)
  Step 10 Memory writes for cross-cutting findings (auto-write, no prompt)
  Step 11 Invoke /plan §11 archive logic (DO NOT duplicate)  <-- MANDATORY, §13.0
  Step 12 verify-archive.sh gate, THEN summary                <-- gate first, §14.0
```

All edits land in the working tree. **/closeout never commits.** The user reviews
the diff and commits manually — this is the safety boundary.

## 2. Flags

Read flags from the user's invocation. Default to none if unspecified.

- `--skip-tests` — Step 3 test gate is bypassed. Loudly flagged in summary.
- `--skip-trio-sync` — Step 8 trio sync via /cross-repo-init is bypassed. Loudly
  flagged in summary. Use when you intend to run /cross-repo-init manually later
  or when you know the trio is fresh from a recent /cross-repo-init run.
- `--skip-memory` — Step 10 is skipped entirely, both the contradiction check (12.2)
  and the writes. Useful when running closeout
  in a dry-run context.
- `--dry-run` — All steps execute up to but not including any file write or
  `git` mutation. Output what *would* happen.

If a flag is set, log it in §1 of the summary.

## 3. Step 1 — Read closeout-prep.md, Verify Schema Version

3.1 Locate the ledger:
- If invoked from a scope folder (parent has `scope.md`): `{scope-folder}/closeout-prep.md`
- If invoked from a standalone plan folder: `{plan-folder}/closeout-prep.md`
- If neither exists, **DO NOT halt — run in LEDGER-LESS MODE** (§3.1a). A missing
  ledger must never leave the scope unarchived.

3.1a **LEDGER-LESS MODE.** `/plan` does not always write a ledger — a fast,
ops-heavy scope that lands several phases in one day can skip it entirely (observed:
scope 99, 2026-07-23, four phases in a day, no ledger). The old behaviour halted at
Step 1, which meant **Step 11 was never reached and the scope silently stayed
active** — that is the bug this mode exists to prevent. When no ledger is found:

1. Announce it plainly: "No `closeout-prep.md` — running ledger-less: doc-heal +
   archive only. Ledger-driven steps will be skipped."
2. **NEVER reconstruct or back-date a ledger.** It is an audit trail of what /plan
   actually did; fabricating one after the fact forges that record. Absent is
   absent — say so.
3. Skip the ledger-driven steps as `NO LEDGER` (§3 spot-check, §4 triage, §10
   coverage map, §11 risk flags). Log each as skipped-for-cause in the summary.
4. **Still run, in full:** Step 2 (branch), Step 3 (tests), Step 6 (doc drift —
   derive the doc list from `git diff` per §8.1 instead of ledger §7), Step 7
   (ARCHITECTURE), Step 8 (trio sync), Step 10 (memory), and **Step 11 (archive) —
   which is mandatory and never skipped, see §13.0**.
5. Record the absence in the archived `progress.md` so the gap is visible later, and
   note it in the scope's index row (`plans-index.py status`).

A ledger-less run is a **degraded** closeout, not a failed one. Say "HEALED
(ledger-less)" in the summary header — never plain "HEALED", which would overstate
the coverage.

3.2 Read the ledger header. Verify `**Schema version:**` is present. The canonical
template (used for schema reference) lives at `~/Projects/ai-skills/templates/closeout-prep.md.template` — shared across `/plan`, `/closeout`, and `/closeout-extended`.

3.3 Compare the ledger's schema version against the **template's**, read at run time
from `~/Projects/ai-skills/templates/closeout-prep.md.template` — never against a
version restated in this file (a number written in two places drifts).

```bash
grep -m1 '^\*\*Schema version:\*\*' ~/Projects/ai-skills/templates/closeout-prep.md.template
```

Then:
- **Match:** proceed.
- **Older minor (e.g., `1.0` when skill expects `1.1`):** proceed with a warning logged
  to §1 of the summary — "ledger written by older /plan; some fields may be missing.
  Closeout will skip steps for absent sections."
- **Older major or unknown:** halt with: "Ledger schema version `{seen}` is incompatible
  with /closeout schema `{expected}`. Either upgrade /plan and re-run, or run `/review`
  to do an ad-hoc review." Do NOT auto-migrate the ledger — schema bumps are
  load-bearing and silent migration would mask real problems.

3.4 Parse the ledger into sections §1–§11 plus any timestamped phase-block headers.
If a section is empty (only the template's HTML comment + `_(none)_` markers),
mark it `EMPTY` in working memory and skip its corresponding step.

3.5 Log to the summary's preamble: "Read ledger from `{path}` — N file entries, M patterns
followed, K patterns created, T cross-repo touchpoints, D docs likely affected."

## 4. Step 2 — Verify Branch

4.1 Read the plan's `**Branch:**` field. If absent, derive `feature/<plan-stem>`
(same rule as /plan §5.7).

4.2 Compare against current git branch (`git rev-parse --abbrev-ref HEAD`).

4.3 Mismatch handling:
- **On the expected branch:** log and proceed.
- **On a different feature branch:** present a numbered inline prompt:
  ```
  Plan branch: <expected>
  Current branch: <current>

  /closeout normally runs on the plan's branch so its edits land where the plan
  work landed. Options:
    1. Checkout <expected> and proceed
    2. Stay on <current> — edits land here (use if you've intentionally moved work)
    3. Abort

  Answer by number.
  ```
- **On main/master:** present the same prompt with option 1 default-highlighted as
  recommended. Do not silently switch — confirm with the user.

4.4 If git is not initialized, log "no git — branch step skipped" and proceed.

## 5. Step 3 — Run Test Suite with Gating

5.1 If `--skip-tests` was passed, log "tests skipped per flag — gap flagged in summary"
and proceed. The summary's §1 will surface this prominently.

5.2 Detect the test command. Order of detection:
- Repo's `CLAUDE.md` has a `Test:` field or `go test` / `npm test` line → use it.
- `package.json` has `"scripts": { "test": ... }` → `npm test`.
- `go.mod` exists → `go test ./...`.
- `pyproject.toml` or `requirements.txt` with pytest installed → `pytest`.
- `Cargo.toml` → `cargo test`.
- Otherwise: log "no test command detected — gap flagged in summary" and proceed.

5.3 Run the detected command. Capture stdout, stderr, exit code.

5.4 Gate logic:
- **Exit 0 (pass):** log "tests passed" and proceed.
- **Non-zero exit (fail):** record failure detail in working memory. Closeout
  **continues** through subsequent steps (doc fixes are still valuable) but the
  final summary will flag "NOT HEALED — tests failing" and step 11 marks the
  scope status as `Tests failing — needs manual fix` rather than `Done`. Do NOT
  modify failing tests — surface and stop.

5.5 If `--dry-run`, skip command execution and log "test command detected: `{cmd}` —
not run in dry-run."

5.6 **Step 3a — Verification verdict** (scope 5). Runs in ledger-less mode too: the
verdict lives in `finish-conditions.md` and `artifacts/verify-*.jsonl`
(or the table's declared `**Evidence:**` home, `verify-contracts.md` §7.4), not in the ledger.

**With a declared home, no evidence text goes into a public file** — not the scope folder, the
public `TO-DO.md`, the index row, or a proposed commit message. The directory (`$SCOPE/artifacts` without a
declared home) is resolved, never built by hand. `log-path` also refuses a handoff file
that links out of the private repo, so run it for each unit before writing; a non-zero exit is a stop:
```bash
LOG=$(~/Projects/ai-skills/scripts/verify-run.py log-path --scope "$SCOPE" --unit <unit>) && HOME_DIR=$(dirname "$LOG")
```

5.6.1 **No `finish-conditions.md`:** the scope predates the gate. Log
`verify: n/a — no finish table` and move on. Do not self-heal at closeout: every phase
has already started, so a drafted table would list them all as predating the gate and
check nothing.

5.6.2 **Whole-scope view, every row:**
```bash
S=~/Projects/ai-skills/scripts
$S/verdict-gate.py --scope "$SCOPE" --all --json
```
Each unit in the JSON carries `blocks` (`id`, `what`, `cause`) and `needs_verify`, which
is true when a verdict is missing or a run is unfinished. For each unit with
`needs_verify`, run `/verify <unit>` now, then run `--all` again. Never
re-run `/verify` on a unit that has a complete failing verdict just to get a different
answer. The verdict of record is the one that exists.

5.6.3 **Failed** (exit 1, in any mode, including advisory): the run cannot report HEALED.
- Health line: `NOT HEALED — verify failed <check_ids>`.
- **The scope still archives** (§13.0). The index row's status is `✅ Done ({date})`
  followed by the `marker:` that `--all` printed (`⚠ verify failed <ids>`, plus any
  `⚠ judge:` marker).
- Each failed check, verified against the trunk first like every residual (§13.0a), goes to
  `TO-DO.md` (with a declared home, the project's private one) through the script, never a hand
  edit, whether the scope is public or private; one `--failed` per check, reason from the report:
  ```bash
  $S/lever-candidates.py --scope "$SCOPE" --todo "$PLANS_DIR/TO-DO.md" --failed '<check_id>' '<unit>' '<reason>'
  ```
Exit 3 means the gate could not evaluate. Report it in the header and treat it as failed.

5.6.4 **Lever candidates** — every scope, pass or fail:
```bash
$S/lever-candidates.py --scope "$SCOPE" --todo "$PLANS_DIR/TO-DO.md"
```
It dedupes by `lever_id` and counts a second sighting only from a different scope, so
re-running closeout adds nothing. Relay each `SECOND SIGHTING: … — build the lever now`
line into the summary's Flags: that is when a lever gets scoped. With a declared home the script
writes the items only to the project's private TO-DO, shared by its scopes, and leaves `--todo` alone;
list the file it prints as `private items:` as the edit.

5.6.5 **Feature-map handoff** — only when the scope's product has a feature map, i.e. a
judge answer's `feature_map` is not `n/a`. Write
`$HOME_DIR/feature-map-handoff-<unit>.md` (the scope's own home, unlike the shared TO-DO) from `templates/feature-map-handoff.md.template`:
the result (`clean | changed | blocked`, from the judge) and the change list (the judge's
`unowned` findings). **Never edit the private test-suite repo from here.** The handoff is
applied there, or by `/closeout-extended`. For a scope with no feature map, log
`feature map: n/a`.

## 6. Step 4 — §3 Spot-Check

6.1 Read §3 (Patterns Followed) entries from the ledger. Each entry has the form:
`method-name() in file:line ← pattern-source-file:line`.

6.2 For each entry, verify two things:
1. The new method still exists at `file:line` in the local repo. If the file was
   subsequently moved or the line numbers shifted, grep for `method-name` in the
   file and use the closest occurrence. If not found at all, flag as **stale §3
   entry — method may have been removed or renamed**.
2. The pattern source still exists at `pattern-source-file:line`. The source
   may be in a different repo (per CROSS-REPO.md's declared Pattern Sources) —
   if so, look up the repo path and grep there. If the source method is gone
   (renamed, deleted, refactored), flag as **stale pattern reference — source
   pattern may have moved**.

6.3 Spot-check budget: by default, verify ALL §3 entries. For large scopes (>50
entries), sample the first 50 entries plus a random 10 from the remainder and
log the sampling decision in the summary. The point is detecting drift, not
exhaustive verification.

6.4 Flagged entries get listed in step 11's summary under "§3 stale references"
with workspace-relative paths to investigate. /closeout does NOT auto-fix these
— renames are user decisions.

## 7. Step 5 — §4 Triage

7.1 Read §4 (Patterns Created) entries from the ledger. Entry format is owned by
/plan §7.7 (example in the ledger template): method + `file:line`,
`alternatives-considered`, `recommendation`.

7.2 For each entry, route on `recommendation:` field:

- **`extend <source>`** — this is upward traversal territory. /closeout (local-only)
  does NOT walk to the source repo. Surface in step 11 with: "Pattern `<name>`
  recommends extending `<source>`. Run /closeout-extended to walk to the trunk,
  or open the source repo manually." Mark in summary as **deferred to /closeout-extended**.

- **`accept as new`** — the user (via /plan halt-and-ask) accepted this as a
  legitimate new pattern in the local repo. /closeout's action: add a §3-style
  entry to this repo's `ARCHITECTURE.md` §3 "Key Decisions" if not already present,
  noting the new pattern's location and intent. This makes the pattern discoverable
  by future /plan runs. Apply as proposed edit to ARCHITECTURE.md (user reviews).

- **`fold into <doc>`** — the recommendation specifies a doc to update with the new
  pattern's existence (e.g., "fold into pmg-integrations/README.md adapters section").
  /closeout reads the target doc, finds the appropriate section, proposes an edit
  inserting a one-line reference to the new pattern. Apply as proposed edit.

- **`write TODO in <repo>'s TO-DO.md`** — append to the named repo's TO-DO.md (resolve
  per plans-dir convention). If the named repo is not the local repo, surface in
  step 11 as **deferred to /closeout-extended**.

  Carry a `Touches:` line, per /plan §11.2 — and here it costs nothing, because the §4
  entry already carries `file:line` for the pattern and the repo name is in the
  recommendation itself. This is closeout's **own** TO-DO writer; the archive path at
  §13.1 inherits `Touches:` automatically by following /plan §11.2 verbatim, so it needs
  no separate rule. Without the line, pattern TODOs — the ones most likely to be relevant
  to a future scope in the same code — are the ones /scope Step 0.9 cannot match.

7.3 Malformed §4 entries (missing `alternatives-considered` or `recommendation`)
get flagged in step 11's summary under "Malformed §4 entries — /plan may have a
bug or the entry was edited manually." Do not auto-fix.

## 8. Step 6 — Doc Drift (Two-Pass)

8.1 Read §7 (Docs Likely Affected) entries from the ledger. The ledger ranks docs
by agent-load-bearing weight: CLAUDE.md > README > ARCHITECTURE.md > docs/*. If
§7 is empty, derive a doc list from `git diff` against the scope's base branch:
any markdown file in the repo whose nearest code-change-by-file is referenced in
that doc (best-effort grep). If still empty, skip step 6.

8.2 **Pass 1 — Deterministic grep (all docs in §7).** For each doc:
- Extract candidate stale references: function names, file paths, env var names,
  CLI flag names, struct/class names mentioned in the doc.
- For each candidate, verify it still exists in the code. Use `Grep` against the
  repo (case-sensitive, word-boundary where appropriate).
- Candidates that no longer exist → drift-flag list with `(doc-file:line) "<text
  context>"` → `<best guess: renamed to X / removed in commit Y / unclear>`.

8.3 **Pass 2 — LLM-review (CLAUDE.md + ARCHITECTURE.md only).** For each of these
two docs:
- Re-read the doc cold (do not anchor on Pass 1 findings).
- Compare narrative claims against the current state of the repo: are the
  described workflows still the workflows the code does? Are example outputs
  still representative? Are referenced sub-systems still named the same? Is
  there a major new component that the doc doesn't acknowledge?
- Surface narrative drift as edit proposals — not just symbol drift.
- Other docs (README, docs/*) do NOT get Pass 2. Narrative-drift review on the
  long tail is expensive and lower-value; the trade-off is intentional.

8.4 **Apply edits in priority order:** CLAUDE.md first, then README, then
ARCHITECTURE.md (handled in step 7 separately), then docs/*. Use Edit tool with
narrow `old_string` / `new_string` to avoid unintended changes. Each edit lands
in the working tree.

8.5 If a doc has >10 candidate edits, batch them — propose them all in one Edit
sequence and log "doc <name> had N edits applied" in the summary, rather than
prompting per-edit. /closeout is not interactive on doc fixes; the user reviews
the diff at the end.

8.6 If `--dry-run`, log proposed edits to working memory and don't write.

8.7 **Fleet/topology doc freshness.** If the scope touched cloud infrastructure
(EC2 instances, security groups, ALB/target groups, SSM namespaces, DNS), add the
project's canonical fleet doc (WellMed: `kalpa-docs/FLEET.md`) to the Pass 1 doc
list even if the ledger's §7 omits it, refresh its inventory tables, and bump its
`Last verified` stamp.

8.7b **Fleet-list drift (gated on a `fleet-list:`).** If the repo's CROSS-REPO.md
Traversal Config declares `fleet-list: <repo path> <rev>:<path>` (kalpa-docs:
`~/Projects/wellmed/wellmed-infrastructure origin/develop:operations/fleet.txt`), run it
on **every** closeout, not only infra-touching ones — it is one script call:

```bash
~/Projects/ai-skills/scripts/fleet-drift.py --arch ARCHITECTURE.md --fleet-git <repo path> <rev>:<path>
```

It compares every repo in ARCHITECTURE.md's port-allocation table against the fleet list
and its dated exclusions (`EXCLUDED, dated (… YYYY-MM-DD)` header, `#   <repo> — excluded`
rows). Exit 0 → log the `ok:` line. Exit 1 → each `missing:` repo is a deployed service
that every fleet-wide sync silently skips: health line `NOT HEALED — fleet drift <repos>`,
and propose the fleet-list row (or a dated exclusion) as a cross-repo edit — never commit
it from here. Exit 3 → the check could not evaluate: report it in the header and treat it
as failed. Fetch the fleet repo first (`git -C <repo path> fetch -q`) so `<rev>` is current.

> **Why.** WellMed scope 149 found bpjs and finance in neither `fleet.txt` nor the
> Prometheus scrape map: two live services skipped by every fleet-wide CI sync, found by
> reading, not by any check. Decided as a /closeout check, not CI (Alex, 2026-09-26).

8.7a **Service-doc sweep for retired/renamed contracts (the docs-hub blind spot).**
Fires whenever the scope **retired, renamed, or replaced a cross-MS contract** — a
proto, RPC, service, table, saga, or env var. Repo trios (`CLAUDE.md` /
`ARCHITECTURE.md` / `CROSS-REPO.md`) are not the only place a contract is described:
the docs hub carries per-service narrative docs (WellMed: `kalpa-docs/services/*.md`)
that **no repo-scoped pass ever looks at**.

Procedure — for each retired/renamed symbol:

1. `grep -rn "<symbol>" <docs-hub>/services/` plus the hub's `ARCHITECTURE.md`.
2. For each hit, **verify against the repo on trunk before editing** — `ls` the
   client dir, grep the symbol in `internal/`. Trust neither doc; the code decides.
3. **Retire in place, don't delete:** strike the stale claim, state what actually
   happens now, and keep a one-line note that it was retired and by which scope. A
   silently-deleted section leaves the next reader with no explanation.
4. Bump that doc's Edit Log with the correction and the verification you ran.

> **Why this exists.** Scope 57 retired `CanonicalVisitService`. `/closeout-extended`
> swept 14/14 repos green and even fixed the consultation *repo's* trio for this exact
> error — while `kalpa-docs/services/consultation.md` still documented the service as
> live in four places, including an entire §7 describing a client stub against a
> service that never had a live Go impl. Found eight days later. A "N/N repos swept"
> exit code is not evidence the service docs are right, because service docs are not
> repos. A doc that confidently describes a retired contract is worse than a missing
> one.

8.8 **API-surface delta (gated on an `api/` dictionary).** Fires only when the
workspace has an `api/` dictionary (marker: `api/README.md` with the generated+annotated
convention header) AND this scope touched an FE-facing route or payload shape (scan
closeout-prep §2 Files Changed + §5 Cross-Repo Touchpoints for gateway route files,
backbone RPC/DTO changes, or infra adapter DTO changes). Else skip with a one-line note.
Presence-activated + generic (any repo that adopts an `api/` dict opts in).

This is the **semantic** freshness layer — the mechanical layer (routes/schema
regenerated, pins current) is CI's job via the generators + staleness check. Here:

1. **Regenerate the generated regions** — re-run the dict's generators (WellMed:
   `apidoc-routes` in the gateway repo, `apidoc-schema` in the infra repo) and update the
   `<!-- gen:routes -->` / `<!-- gen:payload:<DTO> -->` regions of the affected
   `api/<domain>.md`. Never hand-edit inside the markers.
2. **Refresh hand annotations OUTSIDE the markers** for anything the schema can't express
   that this scope changed: a new tag divergence, a "send Y not X" gotcha, a canonical-DTO
   change, a new known-gap.
3. **New route with no dict entry?** Add its `api/<domain>.md` (route region + payload per
   its contract-source category) + a route→DTO registry row.
4. **Category shift?** If a route moved contract categories (e.g. passthrough → typed
   proto), update its registry row and note it.
5. Record the api/ delta in the Step 12 summary. (An FE-facing change that shipped without
   a dict update is exactly the drift the staleness check would later flag — cheaper here.)

## 9. Step 7 — ARCHITECTURE.md Drift Validation

9.1 If `ARCHITECTURE.md` doesn't exist in the repo root, log "no ARCHITECTURE.md
— consider running /cross-repo-init" and skip this step.

9.2 Read ARCHITECTURE.md cold. Walk its sections per the template's structure:
Components, Data Flow, Key Decisions, External Integrations, Cross-Repo Position.

9.3 For each section, audit against current repo state:
- **Components:** does every named component still exist as a top-level dir or
  service? Are there new top-level dirs not listed?
- **Data Flow:** flag stale references in the ASCII diagram if any of the named
  services/components have been renamed or removed. Do NOT auto-regenerate the
  diagram — wrong diagrams are worse than missing ones (per /cross-repo-init §7.4).
- **Key Decisions:** scan for decisions that contradict current code (e.g., "we
  use NAMED template parameters" — verify code actually does). LLM-judge here
  since it's narrative.
- **External Integrations:** for each named integration, verify SSM parameter
  paths still exist (best-effort — call out as advisory, not blocker), and
  client imports/packages still match.
- **Cross-Repo Position:** cross-check against CROSS-REPO.md. If ARCHITECTURE says
  this is a Pattern Source but CROSS-REPO.md says no Consumers, flag inconsistency.

9.4 Surface drift as proposed edits to ARCHITECTURE.md. Apply to working tree.

9.5 Step 5 may have added an "accept as new" pattern entry to ARCHITECTURE.md
§3 Key Decisions — coordinate so the same line isn't proposed twice.

## 10. Step 8 — Trio Sync via /cross-repo-init

10.1 The trio is `CROSS-REPO.md`, `ARCHITECTURE.md`, and `CLAUDE.md`. If the
repo's CROSS-REPO.md Traversal Config declares a `fleet-doc:` (kalpa-docs:
`FLEET.md`), the trio is a **quartet** — include the fleet doc in the sync
(freshness stamp + inventory drift; content refresh on infra-touching scopes is
Step 6 §8.7's job). Steps 6 and
7 above touched CLAUDE.md and ARCHITECTURE.md via grep + LLM doc-drift logic,
but `CROSS-REPO.md` is not in their scope. This step fills that gap by invoking
`/cross-repo-init`'s idempotent trio-sync procedure for the local repo.

10.2 **Invoke /cross-repo-init.** Read `~/.claude/skills/cross-repo-init/SKILL.md`
and execute its steps in-place (same convention as Step 11's reuse of /plan §11 —
do NOT duplicate the logic, follow the source skill verbatim). /cross-repo-init:
- Audits `CROSS-REPO.md` for drift — declared Pattern Source paths still exist,
  declared Consumers still reference claimed contracts, optional
  `max-depth-override` and `trunk-branch` fields are consistent with current state.
- Re-audits `CLAUDE.md` and `ARCHITECTURE.md` against its templates — typically
  a no-op when Step 6/7 already cleaned them, but catches **template-shaped drift**
  (missing canonical sections, sidecar duplicates at `.claude/CLAUDE.md`, archive
  candidates) that the grep+LLM passes do not look for.
- Writes proposed edits to the working tree; user reviews alongside the rest of
  /closeout's diff.

10.3 If `CROSS-REPO.md` is absent, /cross-repo-init scaffolds it from its template
and surfaces a proposal. Per /cross-repo-init's contract, scaffolds require user
confirmation before write. /closeout does not halt on a missing CROSS-REPO.md —
it lets /cross-repo-init handle the on-ramp.

10.4 **Idempotency:** if the trio is healthy, /cross-repo-init produces no diff.
Cost on healthy repos is one read pass.

10.5 **Coordination with Steps 6 and 7:** /cross-repo-init runs AFTER the doc-drift
steps so it sees CLAUDE.md and ARCHITECTURE.md in their post-drift-repair state.
This order minimizes redundant edit proposals — by the time /cross-repo-init looks,
Step 6/7's narrative-drift fixes are already in the working tree, and
/cross-repo-init only adds what the grep+LLM passes don't cover.

10.6 If `--skip-trio-sync` was passed, skip this step and log "trio sync skipped
per flag — CROSS-REPO.md drift not validated this run" in §1 of the summary.

10.7 If `--dry-run` was passed, skip the /cross-repo-init invocation and log
"would invoke /cross-repo-init for trio sync." /cross-repo-init has no
--dry-run flag of its own; rather than partially honoring dry-run inside it,
/closeout opts to skip the invocation entirely under --dry-run.

10.8 Log to the summary's Step 8 line: `Trio sync: {N} edits proposed across
{CROSS-REPO.md | ARCHITECTURE.md | CLAUDE.md | <declared fleet-doc>}` or `Trio
sync: no drift (idempotent no-op)` or `Trio sync: SKIPPED (--skip-trio-sync |
--dry-run)`. Where a fleet-doc is declared, say "Quartet sync" instead.

## 11. Step 9 — Coverage Map (Read-Only)

11.1 Read §10 (Coverage Map) entries from the ledger. If empty, derive a coverage
report from §2 (Files Changed) — for each modified `.go`/`.js`/`.ts`/`.py` file,
check whether a corresponding `_test.go`/`.test.js`/`.test.ts`/`test_*.py` was
also modified or created in §2.

11.2 Categorize:
- **Covered:** code change has corresponding test change.
- **Uncovered:** code change with no test change.
- **Test-only:** test change with no code change.

11.3 Surface in summary under "Coverage Map" — counts plus an inline list of
uncovered files (up to 20, then summarize). Do NOT auto-write tests. The output
is informational; the user decides whether to backfill tests, accept the gap,
or open a follow-up plan.

11.4 If §10 entries reference business nodes from the PRD (e.g., "User Story 3.2 —
covered by `test/sla_escalation_test.go`"), include those mappings in the summary
to give the user a feature-level view in addition to file-level.

## 12. Step 10 — Memory: Contradiction Check, then Writes

12.1 If `--skip-memory` was passed, skip this step (both the contradiction check
and the writes).

12.2 **Contradiction check — runs BEFORE any writes.** A new entry that contradicts
an existing one leaves both on disk, and the stale one keeps getting loaded every
session. Closeout is the only step in the workflow that knows exactly what this
scope changed, which is the only thing that makes this check cheap.

12.2.1 Build a token set from the scope's own diff, **deletions and renames first**:
deleted/renamed files · removed env vars, flags, feature toggles · deleted infra
resources (Lambda, alarm, SSM param, queue, IAM role) · renamed tables/columns ·
changed default values · retired branches · retired workflows.

12.2.2 `grep` the memory dir for each token — `{memory-dir}/*.md`, **including
`MEMORY.md` and `MEMORY-ARCHIVE.md`**.

12.2.3 **Classify every hit before acting. This step is load-bearing.**
- **INSTRUCTION** — tells a reader to use/read/restart/search the thing ("X is the
  sole publisher", "search all three", "override via X") ⇒ **CONTRADICTED**.
- **HISTORY** — records that it existed or caused something ("X was the root cause",
  "authored on branch X") ⇒ **leave alone.**
Grep hits alone cannot separate these. Measured false-positive rate when this
classification is skipped: **~80%** (2026-08-10 sweep — 15 flagged, 3 real). Never
batch-edit straight off grep output.

12.2.4 For each CONTRADICTED entry, correct **in place**: prepend a dated
`🔴 CORRECTION <YYYY-MM-DD>` line to the affected section saying what changed, what
is now false, and what to do instead. **Do not silently rewrite or delete the stale
claim** — leaving it visible beside the correction is what tells a future reader the
correction is real, rather than the file appearing to have always said this.

12.2.5 Two mechanical checks, one grep each, run unconditionally:
- **Dead wikilinks** — any `[[name]]` in a touched memory with no matching file. A
  missing target is a defect only if it's a *typo* (the file exists under a different
  prefix); an unwritten target is a valid forward marker — leave it.
- **Stale `file:line` citations** — any memory citing a path this scope deleted or
  renamed.

12.2.6 If the scope deleted something that an entry in `MEMORY-ARCHIVE.md` presents
as live, correct it there too. **Archived entries are still read** — and they are
where live open items go to die unnoticed.

12.3 Scan §4 (Patterns Created) for entries with `fold into <source>` recommendations
where the source is a different repo from the local repo. These are the
"newly-discovered pattern source" findings worth remembering across sessions.

12.4 Scan §11 (Risk Flags) for entries that look like recurring failure modes —
indicators are: phrases like "discovered that X always fails when Y", "third time
seeing this in <repo>", or risk flags that reference systemic issues (auth
flakiness, deploy ordering, contract drift).

12.5 For each cross-cutting finding, write a memory entry per the harness's memory
conventions — `reference` for a pointer to a place, `feedback` for a rule to apply —
and add its one-line pointer to `MEMORY.md`.

12.6 Auto-write — no prompt. Check for an existing entry that already covers the
finding and update it rather than adding a duplicate. (12.2 handles *contradiction*,
a different problem: two entries can be non-duplicate and still disagree.)

12.7 Log memory results in step 12's summary, **split three ways**, so that a
recorded-but-unfixed contradiction cannot read as a fixed one:
- `Memory writes` — new entries, with paths.
- `Memory corrected` — entries given a dated correction, with paths and what changed.
- `Memory contradictions NOT fixed` — each with the reason it was left (needs a live
  query, ambiguous which side is right, owner decision). **Never leave this silent.**

## 13. Step 11 — Archive Scope via /plan §11 Code Path

13.0 **ARCHIVE IS THE POINT OF CLOSEOUT — IT IS MANDATORY.** Moving the scope into
`archive/` is the act that signifies everything is done; it is the one step whose
omission makes the whole run worthless, because the scope stays indistinguishable
from active work. Rules:

- **Never skip, defer, or "leave for the user."** If earlier steps found problems,
  archive anyway and record the problems in the row + `progress.md`. A scope with
  known residuals is still a completed scope — residuals live in `TO-DO.md`
  (that is the standing convention: a scope closes on delivery).
- **The only thing that blocks archival is unfinished plan work** — a plan still
  `❌ FAILED` or `⏸️ WAITING_HUMAN` per /plan §11. Failing tests do NOT block it;
  they downgrade the status text, per §5.4.
- **Runs in LEDGER-LESS MODE too** (§3.1a). No ledger is not a reason to skip.
- **Reaching Step 12 without having archived is a defect.** §14.0's gate catches it.

Two real misses this rule exists to prevent (both 2026-07): scope 99 — /closeout
halted at Step 1 on a missing ledger, so Step 11 never ran; scope 57 — the work was
done via /closeout-extended, whose neighbor passes all skip Step 11, so no pass in
the run owned archival. Both sat "active" in PLANS-INDEX for days after completion,
and in both cases a stale index row meant later hygiene passes read them as live
work and left them alone.

13.0a **VERIFY EVERY RESIDUAL AGAINST `origin/<trunk>` BEFORE EXTRACTING IT** — /plan
§11.1 owns the procedure; run it before §13.1's extraction, never after. The progress
file records what a session *believed*; the trunk is what is *true*. Closeout is the
last checkpoint that can catch the difference, and every unverified residual it copies
forward feeds the ~61% measured drift in unswept `TO-DO.md` items.

13.1 **Do NOT duplicate /plan's archive logic.** Read /plan/SKILL.md §11 (Plan
Completion & Archive) and follow that procedure verbatim:
- §11.1 Extract deferred TODOs
- §11.2 Append to TO-DO.md
- §11.3 Archive the plan (child plans stay in scope folder; standalone plans
  move to `archive/`)
- §11.4 Update the plans index — **`plans-index.py move --to archived` in the same
  commit as the folder move**, never a hand edit (in a rendered graph the move makes the
  folder move and the index is regenerated from the records; per-plan `{N}.{P}` rows
  are fine — `/markdown-style` §11.7.5). This is the step that keeps the index from
  accumulating stale Active rows (37 of 61 on 2026-08-07) and headerless
  fragments; see `/markdown-style` §11.7.
- §11.5 Update parent scope (if applicable)
- §11.7 Print completion summary
- §11.8 Sibling plan discovery

13.2 Skip §11.6 (the "prompt for /closeout") since /closeout is what's running.

13.3 If the scope is at the scope level (not a single plan), invoke /scope §7
archive procedure additionally — when ALL plans in a scope are complete, archive
the scope folder itself. /scope §7.1 routes the destination: standalone scopes →
repo-wide `archive/`; **program-member scopes → the program's own
`{program-slug}/archive/` + a `{slug}-brief.md` member-row update** (ADR-002
§2.3.4 / ADR-029). Inherited automatically — do not re-implement here.

13.4 If `--dry-run`, log "would archive scope folder to `{archive-path}`" and
don't move files.

13.5 **Reuse, do not re-implement.** If /plan §11 changes shape in a future
version, /closeout follows automatically. The point of factoring archive logic
into /plan §11 is exactly to avoid two skills having drifting implementations.

13.6 **herdr worktree teardown (when the scope had one).** If this scope's work
ran in a herdr worktree-workspace (`/plan` §5.8.1, terminal version only), tear it down once
the branch has merged and the scope is archived, so nothing dangles:
- `herdr worktree remove --workspace <id>` (find it via `herdr workspace list`);
- then `git -C <primary-repo> branch -D <scope-branch>` and
  `git -C <primary-repo> worktree prune`;
- then bring the local trunk up to what just merged —
  `~/Projects/ai-skills/scripts/ff-local-trunk.sh <primary-repo>`. Fast-forward only.
  Exit 3 (local trunk ahead/diverged, or a dirty file in the way) changed nothing:
  report it in the summary and never force it. Exit 4 (fetch failed) or 2 (origin/HEAD
  unset — pass the trunk): report it.
  Otherwise the disk Alex works from silently lacks the merged work.
- then stop the scope's own test containers by literal name (`docker stop <name>`; one started
  without `--rm` goes with `docker rm -fv <name>`, which takes its unnamed volume too). Leave
  containers other scopes or lanes started;
- then `docker volume prune -f` — removes unnamed volumes only (named ones are kept) and
  skips any still attached to a container, so it is safe while other lanes run. Killed test
  runs leak one per Postgres container; 244 (28 GB) had piled up by 2026-12-17. If auto mode
  refuses it, put it in the hand-off script.
**Guard:** only after the branch is merged — never remove a worktree holding
unmerged commits. If the scope used no worktree (docs-only, or Primary repo
"none"), skip. Under `--dry-run`, log the teardown commands without running them.
Full lifecycle: `herdr` skill §3.

13.6a **Anything more than one worktree → a teardown script, from the template.** When the
scope leaves more behind than its own worktree — lane worktrees, local branches across repos,
remote lane branches, local DBs, containers, Claude trust entries — write one
`~/cc/<scope>-teardown.sh` from `~/Projects/ai-skills/templates/teardown.sh.template` and hand
Alex the single `bash ~/cc/<scope>-teardown.sh` line (auto mode refuses most of it to the agent).
Keep the template's shape: a `== N. step` header per step, one line per thing done, idempotent,
guarded deletes (merged-only branches, exact name patterns), never closing a pane from inside, a
final read-back with the expected values. Alex (2026-10-04): "exactly the verbosity that i want …
all scopes run it." Read the read-back he pastes; a non-zero count is a finding, not a pass.

## 14. Step 12 — Summary

14.0 **RUN THE ARCHIVE GATE FIRST — before printing anything.** Prose cannot enforce
itself: an agent can believe it archived and be wrong, or can have exited early and
never reached Step 11. So assert the end state with a script, not with confidence:

```bash
~/.claude/skills/closeout/scripts/verify-archive.sh <plans-dir> <scope-number>
```

It checks that the live scope folder is gone from the plans root, that
`archive/<N>-<slug>/` exists (or the program's `archive/` for a program member), that
the PLANS-INDEX row reads done AND points into `archive/`, and that no
`closeout-prep.md` is stranded outside `archive/`.

- **Exit 0** — proceed to 14.1 and report complete.
- **Exit 1** — **you are not done.** Do NOT print the success summary. Fix exactly
  what it names (it prints the fix for each failure), then re-run it. Only report
  complete once it passes.
- **Exit 2** — bad arguments; resolve the plans dir and scope number and retry.

Never report `/closeout complete` on a non-zero gate, and never paraphrase a failure
as a warning. If the gate cannot pass — e.g. a plan is genuinely still
`WAITING_HUMAN` so §13.0 forbids archiving — say so explicitly in the header:
"NOT ARCHIVED — {reason}", and state what has to happen first. Under `--dry-run`,
skip the gate and note "archive gate not run (dry-run)."

14.1 Then print:

```
✅ /closeout complete — {repo-name}

📋 Scope: {plan-or-scope-name} (Plan {N})
🌿 Branch: {branch}
🏥 Health: HEALED | NOT HEALED ({reason})

📊 Steps:
  [✓] 1  Ledger read: {N} files, {M} patterns followed, {K} patterns created
  [✓] 2  Branch: {branch}
  [✓] 3  Tests: PASSED | FAILED ({N} failing) | SKIPPED (--skip-tests)
  [✓] 3a Verify: PASS | FAILED ({check_ids}) | n/a (no finish table) · levers: {N} new, {S} second sighting
  [✓] 4  §3 spot-check: {N} verified, {S} stale references flagged
  [✓] 5  §4 triage: {A} accepted, {F} fold-into edits proposed, {D} deferred to /closeout-extended
  [✓] 6  Doc drift: {N} docs edited ({L} CLAUDE/README/docs)
  [✓] 7  ARCHITECTURE.md: {edits or "no drift"}
  [✓] 8  Trio sync: {N edits across CROSS-REPO/ARCH/CLAUDE} | no drift | SKIPPED
  [✓] 9  Coverage: {C} covered, {U} uncovered, {T} test-only
  [✓] 10 Memory: {M} written · {C} corrected · {U} contradictions NOT fixed
  [✓] 11 Archived: {archive-path} — residuals verified vs trunk: {V} checked, {D} already-shipped dropped
  [✓] 12 Summary (this)

📝 Edits in working tree (review before commit):
  - {file} — {one-line intent}
  - {file} — {one-line intent}
  ... ({N} more)

⚠ Flags:
  - {stale §3 reference}
  - {malformed §4 entry}
  - {uncovered code path}

🔗 Deferred to /closeout-extended:
  - {pattern <name>} — extend wellmed-infrastructure/adapters/event.go:42
  - {repo <name>} — TODO write-up

📋 TODOs extracted: {N} items → {plans_dir}/TO-DO.md
📊 PLANS-INDEX: Plan {N} → Done
🔎 {output of `plans-index.py gate-count --discover`: "clean gated scopes: N/5 …", and its REMINDER line when present}

Next:
  - Review the diff: `git diff`
  - Commit when satisfied — plans-dir files via
    `~/Projects/ai-skills/scripts/plans-publish.sh <plans-dir> -m "<msg>" -- <paths>`,
    so a docs trunk gets pushed and read back, not left ahead
  - For cross-repo healing: `/closeout-extended`
```

14.2 If any step had a failure (e.g., tests failing), make the failure prominent
in the header. Don't bury it.

14.2a **Clear-readiness note.** /closeout intentionally leaves an uncommitted
working tree (§17.2) — that dirty state is a **declared exception**, not
clear-ready state. If the user (or a calling skill) wants to `/clear` after
closeout, run the `/ready-to-clear` validation first; it will enumerate the
closeout-produced edits as declared exceptions and verify everything else
(progress truth, archive integrity, cold-resume reconstruction). Never present
"closeout complete" as implying "safe to clear" — the user's commit is still
pending, and the validator's verdict quotes exactly what remains.

14.3 If `--dry-run`, header changes to "🔍 /closeout dry-run complete — no files
written" and the "Edits in working tree" section becomes "Edits that WOULD be applied"
with the same content.

14.4 **The driver then closes its own terminal** (inside Herdr, not under `--dry-run`, and only when 14.0 passed). A `/closeout`
run by a lane, for one plan of a running scope, or inside another workflow (`/closeout-extended`) skips this: the workflow that
started it does it as its own last step. In this order: have the edits of this run committed (§17.2: by the user, or by the
caller that has their word); follow `/plan` §11.6.1 to its end: the last merge if it waited for this closeout, the end
reached, `/ready-to-clear` passed (without its `READY` close nothing); close the lanes (`herdr` §5); in the app, close the tabs that leaves empty (`~/Projects/ai-skills/scripts/herdr-ui.py
close-tabs --scope <scope>`, once for each way the lanes were started with it: `9`, `docs/9`); print the whole summary. Then, as the last command of the turn:

```bash
~/Projects/ai-skills/scripts/herdr-ui.py close-self --scope <N> --report <file>
```

`<file>` is the scope's archived `progress.md`, committed. A standalone plan in a folder without a number has none that
the command takes: leave the terminal open and say so. In the
terminal version closing the lanes and this command need the pane's driver registration, so leave out `/plan` §11.9 in the
archive step, as it says itself: `close-self` ends the registration. If it was ended all the same, leave the terminals open and say so: a new
registration is later than the report, which is then refused. The command refuses, with each
reason, while the report is not saved and committed, the terminal's folder holds uncommitted work, a lane of the scope is
open, or a card or an answer waits, and when any of that cannot be read. Do what it names and run it again; if that is not
yours to do (the user's commit is still pending), leave the terminal open and say why in one line. It never has a `--force`.
Accepted, it ends the terminal about 20 seconds after the turn, unless something new begins in it. In the terminal version
the pane stays, as an empty shell.

## 15. Resumability

/closeout is not multi-session by design — one run, one summary. If a run fails
mid-way (e.g., tests hang and user kills it), there's no "resume from step 7"
state file. Re-running /closeout from the top is safe because:

- Step 1 reads the same ledger.
- Step 6/7 doc edits use Edit with exact `old_string` match — if a prior partial
  run already applied an edit, the second run's Edit will fail-clean (no match)
  and log "already applied" rather than corrupt.
- Step 8 trio sync is idempotent (re-running /cross-repo-init on a healthy trio
  produces no diff).
- Step 10 memory writes check for existing entry by file path before writing.
- Step 10's contradiction check (12.2) is read-then-correct-in-place and idempotent:
  a re-run finds the dated `🔴 CORRECTION` line already present and makes no edit.
- Step 11 archive checks PLANS-INDEX status before mutating (skips if already Done).

For genuinely long runs where re-running is wasteful, /closeout-extended (which
wraps this skill) provides resumability via `closeout-extended-progress.md`.
For a single repo, just re-run /closeout from the top.

## 16. Failure Modes & Recovery

16.1 **Ledger missing or unreadable:** do **NOT** halt — run LEDGER-LESS MODE
(§3.1a) and still reach Step 11. Announce the degradation, skip the ledger-driven
steps as `NO LEDGER`, and title the summary "HEALED (ledger-less)".

16.2 **Ledger schema mismatch:** halt at **Step 1** (§3.3 — the schema gate lives
in Step 1, not Step 3). Only a major-version or unknown mismatch halts; an older
minor proceeds with a warning. User options: upgrade /plan and re-run, or run
`/review` for an ad-hoc review. Never auto-migrate the ledger.

16.3 **Tests fail:** continue but mark NOT HEALED. User fixes tests then re-runs
/closeout (or skips with `--skip-tests` for a doc-only closeout).

16.4 **Pattern source path missing during §3 spot-check:** flag in summary, do
not halt. The pattern source may be in a Pattern Source repo that the local repo
doesn't have checked out. /closeout-extended (which walks Pattern Sources) is the
right place to verify these — local /closeout just flags.

16.5 **Doc edit conflict** (Edit's `old_string` doesn't match): log "skipped
edit on `{doc}:{line}` — content changed since /plan ran" in summary. User
manually applies or re-runs after fixing.

16.6 **/cross-repo-init halts or errors during Step 8:** log the diagnostic,
mark trio sync as `INCOMPLETE` in the summary, and continue to Step 9. Trio
sync drift is not blocking — the rest of /closeout's work (memory writes,
archive) should still complete. User can re-run /cross-repo-init manually.

16.7 **Archive step fails** (e.g., target archive dir already exists): halt at
step 11 with diagnostic. /plan §11 archive is the load-bearing operation — better
to surface and let user resolve than to half-archive.

## 17. Important Behaviors

17.1 **Never modify the ledger.** closeout-prep.md is read-only to /closeout.
The ledger is the audit trail of what /plan did; /closeout records its own work
in the final summary and in commit messages (when the user commits), not in the
ledger.

17.2 **Never commit.** /closeout writes to working tree only. The user reviews
the diff and commits manually. This is the safety boundary that distinguishes
"healed" from "auto-pushed and broken."

17.3 **Never auto-fix tests.** Test failures are surfaced, not patched.
Auto-test-fixing is too easy to get wrong and easy to mask real bugs.

17.4 **Workspace-relative paths everywhere.** Every file reference in the summary
uses paths relative to the repo root.

17.5 **Be loud about flags.** `--skip-tests`, `--skip-trio-sync`, and `--skip-memory`
always appear in the summary header. The user should never have to hunt for
"did I run with skip-tests?"

17.6 **Stay local.** If the ledger or any step would require touching another
repo (Pattern Source updates, Consumer code mods), defer to /closeout-extended.
/closeout is the local-scope skill; cross-repo is /closeout-extended's job.

17.7 **Trio sync is the local repo's CROSS-REPO.md gate.** /closeout owns
CROSS-REPO.md drift for the local repo (Step 8); /closeout-extended owns it for
each neighbor by virtue of invoking /closeout per neighbor. Do not add a separate
CROSS-REPO.md pass anywhere else — there should be exactly one path.

17.8 **Numbered inline questions only.** Per the closeout-skills framework rules,
AskUserQuestion is banned. Step 2 branch confirmation and any other interactive
moments use numbered options answered by number.

## 18. Recipe — First Run

Manual end-to-end verification on a real scope.

1. cd into a repo that has a completed /plan with populated closeout-prep.md.
2. `/closeout`
3. Observe Step 1 reads the ledger and reports counts.
4. Observe Step 2 confirms branch (or prompts if mismatch).
5. Observe Step 3 runs the test suite and reports pass/fail.
6. Observe Steps 4-7 surface drift, propose edits to CLAUDE/README/ARCHITECTURE/docs.
7. Observe Step 8 invokes /cross-repo-init — on a healthy trio, no diff; on
   drift (missing Pattern Source path, stale Consumer claim, missing canonical
   trio section), proposes edits to working tree.
8. Observe Steps 9-10 surface coverage and write memory entries.
9. Observe Step 11 invokes /plan §11 — scope folder moves to `archive/`,
   PLANS-INDEX status flips to Done, TO-DO.md is appended.
10. Observe Step 12 summary lists all edits with workspace-relative paths,
    including Step 8 trio-sync edits.
11. `git diff` — verify edits are sensible. `git status` — verify scope folder
    is in archive.
12. Re-run `/closeout` — observe idempotency: no new edits proposed on healthy
    state (Step 8 trio sync is no-op), summary reports "no changes needed."

Failure modes to test:
- Delete closeout-prep.md and re-run — expect **LEDGER-LESS MODE**, not a halt:
  the announcement in §3.1a, ledger-driven steps marked `NO LEDGER`, Step 11
  archive **still runs**, and the summary header reads "HEALED (ledger-less)".
  (A halt here is the scope-99 regression.)
- Edit the ledger to set schema version `99.0` — expect halt at Step 1 (major
  mismatch). Set it to one minor behind — expect a warning and a completed run.
- Break a §3 pattern source reference (move the source file) — expect flag in
  summary, no halt.
- Exit before Step 11 somehow — expect Step 12's `verify-archive.sh` gate to fail
  and the summary to say "NOT ARCHIVED", never "complete".
