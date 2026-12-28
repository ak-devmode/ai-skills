---
name: markdown-style
version: 1.5.0
description: "Use for creating, updating, or revising structured .md documents — strategy docs, PRDs, plans, playbooks, integration specs, or any markdown maintained over time and loaded into future context windows. Trigger on: 'create a plan', 'draft a PRD', 'update the doc', 'write this up as a document', or references to versioned documents. Do NOT use for READMEs, quick notes, or throwaway content."
allowed-tools:
  - Bash
  - Read
  - Glob
  - Grep
  - Write
  - Edit
---

# Markdown Document Style Guide

This skill is the base style guide for all structured markdown documents. Domain-specific skills inherit these rules and add their own. If a child skill contradicts this guide, the child skill wins for its domain.

---

## 1. Voice and Tone

1.1 **Conversational authority** — write like a smart operator explaining their business to another smart operator. Direct, no filler. Say what it is. No executive summary fluff, no hedging, no restating what the reader already knows.

1.2 No emoji — except the status markers `/plan` parses (🔲 ✅ ❌ ⏸️ ⏭️) in plan and
progress files. No "Conclusion" or "Summary" sections — the edit log is always last.

1.3 Use parenthetical asides for context that's not primary: "(corrected from v1)" or "(thesis — needs testing)".

---

## 2. Document Modes

Before creating a document, determine the mode. Both modes share the same structural rules.

**Mode selection rule:** If the document assigns, tracks, or hands off work, it's Mode B. If it aligns understanding, it's Mode A. Mixed documents default to Mode B — easier to ignore checkboxes in a strategy doc than to retrofit them later.

### 2.1 Mode A: Strategy / Architecture

For strategy docs, architecture overviews, position papers — **what and why**. Numbered prose items throughout. No checkboxes. Status and confidence tagging inline (see Section 5).

Standard sections — pick what fits: version header (always), priority stack, core definitions, target segments, operational sections, infrastructure/tools, future opportunities, assignments, templates, appendices, edit log (always).

### 2.2 Mode B: Implementation / Execution

For PRDs, migration plans, integration specs, operational playbooks — **what, when, and who**. Inherits all Mode A rules plus:

2.2.1 Version block includes a **Status** field (e.g., "Draft", "In Progress", "URGENT").

2.2.2 Top-level objectives are numbered items. Tasks use `[ ]` checkboxes with full hierarchical number, `@Owner`, and dependency notation:

```
2.2.2 Objective: Migrate WhatsApp to Chatwoot
  [ ] 2.2.2.1 Stand up Chatwoot instance on AWS — @Alex
  [ ] 2.2.2.2 Configure webhook routing — @Alex (depends on 2.2.2.1)
  [ ] 2.2.2.3 Test inbound message flow — @Fitri
  [ ] 2.2.2.4 Cutover production number — @Alex (blocks 2.2.3)
```

2.2.3 **Owner tags:** `@Name` on tasks whose owner differs from the document's
executor — a handoff, an external dependency, or a task waiting on someone
specific. Use `@TBD` when a task is genuinely unassigned. Do **not** tag every
task: in a plan executed end-to-end by one person, per-task tags restate the
header on every line and are the first thing to go stale.

> **Why narrowed (2026-08-07).** Mandatory per-task tags were obeyed nowhere; a rule
> nobody follows implies tracking that isn't happening.

2.2.4 **Acceptance criteria** follow each objective's task list: 1–3 concrete, testable conditions.

2.2.5 **Required diagram:** every Mode B document must include at least one ASCII diagram (in a fenced code block) in the first three sections showing the overall system, workflow, or dependency map. Implementation docs without a visual overview are consistently harder to onboard into. Never use Mermaid — it doesn't render in terminals, TextMate, or most plain-text contexts. **When editing an existing document that contains Mermaid blocks, convert them to ASCII as part of the edit.**

---

## 3. Structure and Formatting

### 3.1 Header and Version Block

Every document starts with:

```markdown
# Document Title

**Version:** X.Y
**Date:** DD Month YYYY
**Previous Version:** X.Y-1 (DD Month YYYY) — brief description
**Maintained by:** Names

### Key Changes vX.Y-1 → vX.Y
- Change 1
- Change 2
```

**Version increment rule:** Same-day or same-week edits are minor (1.1 → 1.2). Revisited in a new month, increment major (1.2 → 2.0). Never overwrite — always increment.

### 3.2 Numbering System

Use hierarchical decimal numbering throughout. Every section, subsection, and item gets a number tracing back to its parent.

```
# 1. Top Level Section
## 1.1 Subsection
### 1.1.1 Sub-subsection
1.1.1.1 Individual item — description on the same line
1.1.1.2 Next item
```

3.2.1 `#` headers: `# 4. Target Audiences`

3.2.2 `##` headers: `## 4.1 Segment 1: Relocating Families`

3.2.3 `###` headers: `### 4.1.1 Profile`

3.2.4 Body items: full hierarchical number followed by content on the same line.

3.2.5 **Numbering stops at 4 levels (X.Y.Z.N).** Below the 4th level, use plain prose, inline lists, or checkboxes (Mode B).

3.2.6 **Never use bullet points for body content.** Bullets are acceptable only inside tables, in the version change log, or in Mode B checkbox task lists.

### 3.3 Numbering Audit

**Run after every edit that adds or reorganizes content.** This is the most commonly skipped step — numbering errors compound across edits and make the document unreliable as a reference.

3.3.1 Every `X.Y.Z.N` item sits under a `### X.Y.Z` or `## X.Y` header.

3.3.2 No duplicate numbers anywhere in the document.

3.3.3 Section numbers are sequential with no gaps.

3.3.4 Cross-references (e.g., "see Section 5.2") still point to the right place.

### 3.4 Formatting Rules

3.4.1 `---` horizontal rule between top-level sections only. Not between subsections.

3.4.2 `**Bold**` for key terms on first introduction and status labels. Do not over-bold.

3.4.3 No italic for emphasis.

3.4.4 `~~Strikethrough~~` to preserve stale content without deleting it. Group stale items at the end of their section.

---

## 4. Visual Information Hierarchy

**Diagrams over tables over prose** for showing how things relate.

### 4.1 Diagrams

4.1.1 Default to ASCII art diagrams (inside fenced code blocks) for any section describing relationships between 3 or more elements. Never use Mermaid. Diagram conventions by use case:

```
Process flows / decision trees:
    [Start] --> [Validate] --> [Process]
                    |
                    v (fail)
                [Error Handler] --> [Notify]

System architecture / data flow:
    [Client] --> [API Gateway] --> [Auth Service]
                      |                 |
                      v                 v
                 [App Server] --> [Database]

Timelines / phases:
    Phase 1          Phase 2          Phase 3
    |--- Setup ------|--- Build ------|--- Ship ---|
    Jan              Mar              Jun

Entity relationships:
    [User] 1--* [Order] *--1 [Product]
                  |
                  1--* [LineItem]
```

### 4.2 Tables

4.2.1 Tables are for direct comparisons and structured reference data (API endpoints, error codes, parameter lists). If the data has relationships or hierarchy, use a diagram instead.

---

## 5. Status and Confidence Tagging

Tag claims and plans by confidence level inline:

5.1 Facts and decisions: stated plainly with no qualifier.

5.2 Hypotheses: "(thesis — needs testing)" or "(thesis — needs validation)".

5.3 Open questions: "Open question: [the question]" as its own item or inline.

5.4 Corrections from previous versions: "(corrected from vX where Y was stated)".

5.5 Dependencies: stated explicitly — "this blocks X" or "depends on Y".

---

## 6. Editing Existing Documents

6.1 Increment version number and add a Key Changes entry at the top.

6.2 Make edits in place — don't append to the bottom.

6.3 Run the numbering audit (Section 3.3).

6.4 Update the edit log.

---

## 7. Edit Log

Always the final section. Table format. Entries should not exceed 2-3 sentences.

```markdown
# Edit Log

| Version | Date | Author | Changes |
|---------|------|--------|---------|
| 1.0 | 30 Sep 2025 | Author | Initial version — brief description |
| 2.0 | 24 Feb 2026 | Author | Description of changes. Keep to 2-3 sentences max. |
```

---

## 8. Plan Documents (Mode B Extension)

Plan documents drive autonomous task execution via `/plan`. They inherit all Mode B rules plus the following.

### 8.1 Naming Convention

8.1.1 All plan files use the suffix convention: `[topic]-PLAN.md` (e.g., `ci-hardening-PLAN.md`, `consultation-extraction-PLAN.md`). The prefix `PLAN-*.md` is legacy and should not be used for new documents.

8.1.2 Plain `PLAN.md` (no prefix or suffix) is acceptable only for single-plan repositories where there is no ambiguity.

8.1.3 Plans live in the project's central plans directory, resolved by
`~/Projects/ai-skills/scripts/resolve-plans-dir.sh` — never hardcode one project's
path. A child plan of a scope sits in that scope's folder as
`{N}-{slug}/{N}.{P}-{slug}-PLAN.md` (§8.9); a standalone plan gets its own
`{plans_dir}/{stem}/` folder. Plans do not live in a source repo's `docs/`.

### 8.2 Required Header Fields

8.2.1 Plan documents require these additional header fields beyond the standard version block:

```markdown
**Created by:** Name
**Executed by:** Name / Claude  (or "TBD" until execution starts)
**ADR:** path/to/adr.md  (or "N/A")
**Status:** Draft | Ready to execute | In Progress | Complete
```

8.2.1.1 **Both names are derived from `git config user.name`, never typed and
never copied from an example.** `Created by` is written once at creation;
`Executed by` is stamped by `/plan` at phase start (`/plan` §3.1) and may differ
per sibling plan. Supersedes `**Author:**`, which could not hold both roles;
existing documents keep theirs until touched.

8.2.2 A plan runs from Status "Ready to execute". When the author runs their own plan, pushing it is the go signal and `/plan` §5.3 sets the Status. A "Draft" run by anyone else is rejected; its author marks it ready.

8.2.3 **PLANS-INDEX row status** uses a compact taxonomy distinct from document Status: `Draft | Active | Done ({date})`. The index tracks the row's lifecycle in the project; the document's Status field tracks internal execution state. Both can be true at once (e.g., a plan with internal Status "In Progress" and index status "Active").

### 8.3 Related Docs Section (Required)

8.3.1 Every plan document must include a `## Related Docs` section immediately after the header block, before Phase 1. This scopes the authoring cross-check (8.3.2) and `/plan`'s pre-flight validation.

```markdown
## Related Docs
- `path/to/architecture-overview.md`
- `path/to/adrs/ADR-001-decision.md`
- `path/to/relevant-readme.md`
```

8.3.2 **Authoring cross-check (required before marking status "Ready to execute").** After drafting the plan, read each document listed in Related Docs and verify the plan's task list covers all specified requirements, constraints, and acceptance criteria mentioned in those docs. Flag any gaps as tasks or notes in the plan before proceeding. This is the correct moment to catch dropped features — not at execution time.

### 8.4 Closing Cleanup (Required on Completion)

8.4.1 **A child plan never archives on its own.** It stays in its scope folder; the
whole folder moves when every sibling is done (`/plan` §11.3.0). Completion is
recorded by status only — the scope's `progress.md` subsection, its Plans table, and
the index row.

8.4.2 **A standalone plan** archives as a folder: `{plans_dir}/{stem}/` →
`{plans_dir}/archive/{stem}/`, carrying its progress file, artifacts, and any swept
PRDs with it.

8.4.3 **A program-member scope** archives into its program's own
`{program-slug}/archive/`, not the repo-wide `archive/` (`/scope` §7.1).

8.4.4 The index row moves in the same commit as the folder (§11.7.3), via
`scripts/plans-index.py move`. A row whose table disagrees with the folder's location
on disk is the drift a hygiene pass will later report.

### 8.5 Optional Header Fields

8.5.1 `**Branch:**` — feature branch the plan executes on. If omitted, `/plan` derives `feature/<plan-stem>` from the filename.

8.5.2 `**Parent scope:**` — path to parent `scope.md` when the plan is a child of a /scope. Triggers parent-scope context loading at pre-flight.

8.5.3 `**Plan #:**` — explicit plan number when the filename doesn't encode one. For child plans of a scope, use sub-numbering format `{N}.{P}` (scope number . phase number). `/plan` prefers this field over filename-derived numbers.

### 8.6 Task Structure

8.6.1 Each task uses this block:

```markdown
### {N}.{T} {Task Title}
- **Type**: AI | HUMAN | AI+HUMAN_REVIEW
- **Input**: files/context this task needs (workspace-relative paths)
- **Action**: what to do
- **Output**: files/artifacts produced
- **Acceptance**: how to verify success
- **Notes**: (optional) additional context
```

8.6.2 Task types:
- **AI** — Claude executes autonomously
- **HUMAN** — Claude stops and waits for human action
- **AI+HUMAN_REVIEW** — Claude executes, then stops for human review before marking complete

### 8.7 Checkpoint Format

8.7.1 Every phase ends in a checkpoint: right before the next `## Phase` heading, or last in
the file. It carries a Gate:

```markdown
---
### 🔲 CHECKPOINT: {Description}
**Gate**: A human | B concurrency | C review/merge | D deploy/verify | E irreversible | F compliance
**Review**: what the human should check before continuing
**Resume**: what to tell Claude to continue (e.g., "continue the {slug} plan")
---
```

A long phase may also hold save points, so a fresh session can resume mid-phase. A save point
carries no Gate and stops nobody:

```markdown
---
### 🔲 CHECKPOINT: {Description}
**Resume**: what to tell Claude to continue
---
```

A person's look inside a phase is not a checkpoint: write a `HUMAN` or `AI+HUMAN_REVIEW` task
(§8.6.2).

8.7.2 What `/plan` does at a CHECKPOINT — stop or continue — is stated once, in `/plan`
§6.5 and §6.8. This section defines only the fields.

8.7.3 The **Gate** field classifies the phase boundary (the six types are defined in
/scope "Phase Boundaries"). It is set by /scope when generating phase stubs and read by
/plan (§6.5, §6.8 step 5).

### 8.8 Workspace-Relative File References

8.8.1 All file paths in plans and their paired progress files use paths relative to the workspace root (e.g., `padma-integrations/lib/xendit.js`, not `lib/xendit.js`).

8.8.2 This is required when plans live outside the source repo (e.g., in `pmg-docs/plans/`) to avoid ambiguity about which repo a path refers to.

### 8.9 Plan Stubs (Child Plans of Scopes)

8.9.1 When /scope generates plan files for a phased scope, each plan is a child of the scope and uses sub-numbered filenames: `{N}.{P}-{slug}-PLAN.md` where `{N}` is the scope number and `{P}` is the phase number.

8.9.2 Stub-level detail is acceptable at scope-generation time. A stub ships with Status "Draft" and shallow task descriptions. The go signal is the author's push when they run it themselves, and their "Ready to execute" when someone else will (§8.2.2). The executing session deepens task detail at start of run **in the plan's section of the scope `progress.md`** (a `### Task Detail` block under `## Plan {N}.{P}`), never in the plan file — `/plan` §8.1 treats the plan as read-only apart from the `Executed by` stamp. A deepening that contradicts the plan (new task, changed acceptance) is a scope↔plan mismatch: stop and ask, don't absorb it silently.

8.9.3 Child plans must include `**Parent scope:**` in the header (see 8.5.2).

8.9.4 Child plans do not archive individually. They remain in the scope folder until the entire scope is archived. `/plan` enforces this.

---

## 9. PRD Documents (Mode B Extension)

PRDs define what to build and why. They are the authoring step before a Plan — a PRD answers the product question, a Plan answers the execution question. Author them with `/prd`, which runs the assumption-reduction rounds and writes the file; `/scope` then turns an approved PRD into phases.

### 9.1 Naming and Storage

9.1.1 All PRD files use the suffix convention: `[feature]-PRD.md` (e.g., `consultation-booking-PRD.md`, `satu-sehat-sync-PRD.md`).

9.1.2 PRDs live in the project's plans directory (`scripts/resolve-plans-dir.sh`), and are swept into a scope folder when one is created from them (`/scope` §5.7).

9.1.3 Status field in the header block: `Draft | In Review | Approved`. A PRD must be **Approved** before a Plan is created from it.

### 9.2 Required Sections

Every PRD must include these sections in this order. All follow Mode B formatting (numbered items, `[ ]` tasks, `@Owner` tags where applicable).

**9.2.1 Problem Statement.** One to three numbered items. State the problem, who experiences it, and why solving it now matters. No solution language here — this section is about the gap, not the fix.

**9.2.2 Users and Goals.** Identify the specific user types this feature serves. For each, state what they need to accomplish and what currently blocks them. If a user type is out of scope, name them explicitly and say so.

**9.2.3 Requirements.** Two subsections:
- *Functional* — what the system must do. Write as testable statements: "The system must X when Y." No ambiguous language ("should", "could", "might").
- *Non-functional* — performance, security, compliance constraints. For any feature touching patient data: add a SATU SEHAT compliance item if applicable, and a data-at-rest/in-transit requirement.

**9.2.4 Acceptance Criteria.** Numbered list of boolean conditions. Each condition can be verified without ambiguity. "Works correctly" is not acceptable — "Returns HTTP 200 with a valid FHIR Bundle when given a valid NIK" is.

**9.2.5 Out of Scope.** Explicit list. If you don't write this section, reviewers will assume everything not listed in Requirements is in scope. Name the things that are tempting but excluded, and briefly state why.

**9.2.6 Dependencies.** Systems, services, ADRs, or external decisions this feature depends on. State whether each dependency is already resolved or is a blocker. Format:

```markdown
- `ADR-003-queue-strategy.md` — resolved, SQS confirmed
- Satu Sehat IHS ID lookup API — unresolved, needed before implementation
```

**9.2.7 Open Questions.** Numbered list. Each question has an owner (`@Name`) and a resolution deadline if known. Unresolved questions with no owner block Approved status.

**9.2.8 Feeds Into.** State the Plan file this PRD will generate. If the Plan doesn't exist yet, state the intended path:

```markdown
**Plan:** `kalpa-docs/plans/{N}-consultation-booking/{N}.1-consultation-booking-PLAN.md` (to be created)
```

### 9.3 Authoring Guidance

9.3.1 Write requirements in the voice of the system, not the user. "The user can filter by date" is a user story — fine for discovery, but requirements should read: "The system must return appointments filtered by date range when `date_from` and `date_to` are provided."

9.3.2 Every requirement must map to at least one acceptance criterion. If you can't write a criterion for it, the requirement is too vague.

9.3.3 After drafting, read the relevant architecture docs (the docs repo's `ARCHITECTURE.md`, service READMEs, ADRs) and verify no known constraints are violated. Flag any conflicts as Open Questions — don't silently design around constraints.

9.3.4 For WellMed features: always explicitly address multi-clinic data isolation. If a feature only applies to a single clinic context, state that. If it crosses clinic boundaries, flag it — that's an architectural decision that needs an ADR.

9.3.5 Before changing status to Approved: confirm all Open Questions are resolved or explicitly deferred with a documented reason. An unresolved question in an Approved PRD means the plan will hit it mid-execution.

### 9.4 Handoff to Plan

9.4.1 When the PRD is Approved, the Plan author (in Claude Code) reads the PRD and builds a `[feature]-PLAN.md` per Section 8. The PRD is the primary Related Doc for that Plan.

9.4.2 The Plan should trace each Phase back to a requirement or acceptance criterion in the PRD. If a task in the Plan has no traceable PRD requirement, it either shouldn't be there or the PRD is missing a requirement.

---

## 10. Progress Files

Progress files pair with plans and scopes to track execution state across sessions. They are the resume mechanism — paste the first 20 lines into a new conversation and the next session is oriented.

### 10.1 Naming and Pairing

10.1.1 **Standalone** plan progress file: `{plan-stem}-PROGRESS.md` next to its plan file (`ci-hardening-PLAN.md` ↔ `ci-hardening-PROGRESS.md`); plain `PROGRESS.md` for a plan named `PLAN.md`. A **child plan of a scope has no progress file of its own** — its progress is a `## Plan {N}.{P}: {Title}` section inside the scope's `progress.md` (`/plan` §2.3, §4).

10.1.2 Scope progress file: `progress.md` inside the scope folder (`{N}-{slug}/progress.md`).

10.1.3 Always co-located with the parent document. Never separate.

### 10.2 Append-Only Rule

10.2.1 Never delete or overwrite previous Progress Log entries. The log is an audit trail.

10.2.2 The **Resume Context block is the only section that gets overwritten**. It always reflects current state.

10.2.3 The **Decisions Log** is append-only with date-stamped entries.

### 10.3 Required Sections

Every progress file includes these sections in this order:

```markdown
# Progress: {Plan or Scope Title}

## Operating Contract (scope progress only — pinned, re-read on resume)
{Numbered ground rules agreed at kickoff; /scope §5.5}

## Resume Context
{Block with Last action / Next action / Open blockers / Key files changed}

## Decisions Log
{Append-only list of non-obvious decisions with date and rationale}

## Progress Log
{Table: Date | Skill/Action | Status | Notes}

## Human Steps
{Table: Step | Status | Notes — for tracking required human actions}

## Plans (scope progress only)
{Table: # | Plan File | Phase | Status | Notes — omit for plan progress}

## Artifacts (scope progress only)
{List of non-code artifacts produced — dashboards, configs, templates}

## Plan {N}.{P}: {Title}  (scope progress only — one per child plan)
{Its own Resume Context block, then append-only Session blocks — /plan §4}
```

### 10.4 Resume Context Block

10.4.1 The block is the single highest-leverage piece of the progress file. It must be re-readable cold.

```markdown
**Plan/Scope:** {path to parent doc}
**Last action:** {what just happened, with date}
**Next action:** {what to do next — name the specific task or skill}
**Open blockers:** {human steps, external deps, or "None"}
**Key files changed:** {workspace-relative paths, most recent first, or "None yet"}
```

10.4.2 Update the Resume Context block every time you append to the Progress Log. Never let it drift from current state.

### 10.5 Decisions Log Dual-Entry Rule

10.5.1 Non-obvious execution decisions go in two places:
1. The **Decisions Log** section with date and full rationale
2. The **Progress Log** table with a brief note in the Notes column

10.5.2 Decisions that change the scope itself (reframes, additions, cuts) also propagate to the parent scope.md or plan file under "Key Decisions Captured."

### 10.6 File References

10.6.1 All file paths in progress files use workspace-relative paths (see 8.8).

10.6.2 List Key Files Changed in the Resume Context most-recent-first so the block remains short and scannable.

---

## 11. Scope Documents

Scope documents orchestrate multi-skill, multi-phase work. They are the parent of plan stubs and the source of truth for a task's overall plan, decisions, and progress.

### 11.1 Naming and Folder

11.1.1 Scope folder name: `{N}-{slug}/` where `{N}` is the sequential scope number assigned in `PLANS-INDEX.md` and `slug` is lowercase, hyphenated, 3–5 words derived from the task title. Matches the wellmed/PMG convention (e.g. `32-pmg-testsuite/`, `47-kalpa-grafana-dashboard/`). Legacy `scope-<slug>/` folders exist in archives — preserved in place, not renamed.

11.1.2 The folder lives in the project's central plans directory, not in the source repo — resolved by `scripts/resolve-plans-dir.sh` (§8.1.3), never from a hardcoded list.

11.1.3 Inside the scope folder: `scope.md`, `progress.md`, `artifacts/`, and (for phased scopes) sub-numbered plan stubs `{N}.{P}-{slug}-PLAN.md`.

### 11.2 Required Header

```markdown
# {Task title}
**Project:** {detected project}  **Branch:** {branch}  **Date:** {today's date}
**Created by:** {derived from git config user.name — never a literal}
**Scope folder:** {plans_dir}/{N}-{slug}/
**Source repo(s):** {list of repos this task touches, with absolute paths}
```

11.2.1 `Created by` records who conceived the scope. There is deliberately no
scope-level `Executed by`: a scope's phases run in different hands, so execution
attribution belongs on each plan file (§8.2), not on the parent. The index carries
`Created by` as a column so attribution is visible without opening the folder.

### 11.3 Required Sections

Every scope.md includes these sections in this order:

```markdown
## Context
{1–3 sentences: what this is, why it's being done, what triggered it}

## Phases
{For phased scopes only — omit for atomic single-phase tasks.
 Per phase: ### Phase N — {name}, description of deliverables, what "done" looks like}

## Architecture
{Include only if the task involves non-trivial system design. ASCII diagrams in fenced
 code blocks, never Mermaid. Omit for simple bug fixes or single-file changes.}

## What Already Exists
{Relevant existing code, infrastructure, and patterns this task builds on.
 Workspace-relative file paths. Helps future sessions understand what NOT to rebuild.}

## NOT in Scope
{Explicit exclusions — things related but deliberately deferred. Prevents scope creep.}

## Skill Sequence
{Tables grouping skills by workflow phase. Each marked YES / OPTIONAL / N/A with reason.
 See /scope §4 for the canonical 18-skill checklist.}

## Key Decisions Captured
{Bullet list of decisions from scoping rounds that shaped this scope}
```

### 11.4 Pairing with progress.md

11.4.1 Every scope.md has a `progress.md` sibling in the same folder (see §10 for progress file conventions).

11.4.2 The scope's progress.md is the living document — read first on every resume.

### 11.5 Plan Stub Generation

11.5.1 Phased scopes generate one plan stub per phase using sub-numbered filenames (see §8.9).

11.5.2 Each stub references the scope as parent via `**Parent scope:**` header field.

11.5.3 Stub depth: name, type, brief action sketch per task. Detail is filled at execution time by the running /plan session, in `progress.md` (see §8.9.2).

### 11.6 File References

11.6.1 All paths in scope.md use workspace-relative paths (see §8.8).

11.6.2 Source repo paths in the header use absolute paths so the user can navigate to them directly.

### 11.7 PLANS-INDEX Conventions

`PLANS-INDEX.md` is long by design and **grepped, not read** (`/plan` §1.1). Six rules
keep it well-formed.

11.7.1 **Two tables, one shape.** Active Plans and Completed / Archived both use
`| # | Status | Folder | Description | Created by |`. A row that does not match
that shape does not belong in the file — see `/plan` §11.4 for what a headerless
append does over time.

11.7.2 **Table membership follows disk state, never scope number.** A scope whose
folder sits under `archive/` belongs in Completed / Archived; one with a live
folder at `plans/` root belongs in Active. Never archive index rows by cutting
below a number — "old" and "done" are unrelated, and a number-based sweep removes
live low-numbered scopes while leaving finished high-numbered ones in place.

11.7.3 **The row moves with the folder, in the same commit.** Archiving is
event-driven at `/closeout`, not a periodic tidy-up, so a backlog never forms. Any
drift detector is a backstop, not the mechanism.

11.7.4 **The Description cell is a status surface — 3–4 sentences is the intended
use, not bloat.** Alex reads this column from the console to see what has been
going on across the project; it is the fastest high-level tracker he has. Write it
to be read that way. Past roughly 900 characters, ask whether what you are adding
is *status* (belongs here) or *rationale* (belongs in the scope's `progress.md`
Decisions Log) — but never truncate an existing cell to hit a number.

> **Why no cap (2026-08-09).** A ~300-character cap was violated 80 times in WellMed;
> the long cells are load-bearing for the one reader who uses them. The rule was wrong.

11.7.5 **Per-plan rows are allowed, and normal for a phased scope.** A `{N}.{P}`
row per phase is how progress stays visible from the index without opening the
folder. The scope's `progress.md` remains the authoritative, detailed record — the
index row is the glance.

> **Why allowed (2026-08-09).** The defect was a *headerless* append, not per-plan rows;
> `scripts/plans-index.py` now enforces the header.

11.7.6 **Every write goes through `scripts/plans-index.py`, never a hand edit.** In a
graph whose `plans/README.md` carries `**Index render:** bot|local`, `PLANS-INDEX.md`
and `archive/INDEX.md` are generated views: each scope's rows live in a
`<!-- plans-index:begin -->` block in its own `progress.md`, loose rows in
`plans/index-loose.md`. `add`, `status` and `move` write the records; `render`
rebuilds the views; `check` fails on a hand edit or a stale render.

---

*Keywords (for skill-trigger matching):* strategy document, marketing plan, PRD, product requirements, working document, plan, update the doc, revise the plan, add to the document, versioned document, structured markdown, operational playbook, migration plan, integration spec, code documentation, implementation plan, architecture doc, PLAN.md, task runner, execution plan
