# Plans — Accumulated TODOs

Items extracted from completed plans during archive, plus deferred design
items surfaced mid-execution. Each item references its source plan or
session. Pick up during sprint planning or task sorting.

---

## Closeout Skills (Plan 1) — v1.1 deferred items

Items surfaced mid-execution (Phase 5 §8.1 dogfood on pmg-integrations).
Not blocking v1.0 ship but worth capturing while context is fresh.

- [ ] **Separate "pattern-grep candidate pool" from "contract-traversal graph".**
      CROSS-REPO.md currently conflates two things: (1) repos /plan greps for
      patterns under the pattern-first rule, and (2) repos /closeout-extended
      walks for outward contract updates. These are different concerns:
      pattern-grep should be willing to pull from a wider pool (e.g., look at
      wellmed-infrastructure for "what does a good Notion adapter look like"
      even though pmg-integrations has no code dependency), while contract
      traversal must stay within a project's graph (PMG ↔ WellMed boundary
      is a hard wall). Proposed v1.1 schema: split into `## Pattern Sources
      (grep-only)` and `## Pattern Sources (traversed)` sections, or a single
      Pattern Sources section with a `grep-only: true` flag per entry.
      User quote: "the cross consumer repo thing shouldn't traverse between
      them, but the pattern matching could/should — perhaps that v1.1 or
      something, but that would be ideal."

- [ ] **Loosen "never auto-generate diagrams" rule for unambiguous happy
      paths.** /cross-repo-init §7.4 currently bans Data Flow diagram
      generation entirely (rationale: "wrong diagram is worse than missing").
      In practice for hub repos like pmg-integrations the happy path is
      unambiguous (webhook → middleware → routes → integrations/<flow> →
      lib/<adapter> → external service → response) and Claude can sketch it
      accurately. Proposal: allow Claude to propose a diagram and ask user to
      confirm/edit rather than forcing user to author from scratch.
      Surfaced when user asked "not sure what that is and why I need to do it
      manually."

- [ ] **Update Phase 5 §8 dogfood checklist** in plan to reflect actual
      sequencing decisions made during §8.1: external dependents go in a
      dedicated sub-section under Consumers; CROSS-REPO.md.examples.md was
      updated to use three archetypes (self-trunk hub, trunk, leaf) instead
      of two (hub-consumer, trunk).

- [ ] **Fix stale CROSS-REPO.md.examples.md before §8.4** — DONE 2026-05-11,
      see closeout-skills progress.md for context.

Source: `closeout-skills/closeout-skills-PROGRESS.md` §8.1

---

## Closeout Skills (Plan 1) — v1.1 deferred items (added §8.2 WellMed side)

Surfaced during the kalpa-docs dogfood (Phase 5 §8.2 WellMed side,
2026-05-11). Not blocking v1.0 ship.

- [x] **/cross-repo-init must survey active branches, not just the
      checked-out branch.** ✅ DONE 2026-05-11. Updated `cross-repo-init/SKILL.md`:
      added §2.2 Branch survey (cascade: CROSS-REPO trunk-branch field →
      origin/develop if ≥5 commits ahead → origin/HEAD default), §2.3 Drift
      signal capture, branch-aware semantics in §3.2.3 / §3.2.4 / §4.1
      (all auto-detection runs `git show origin/$SURVEY_BRANCH:<path>`
      / `git ls-tree -r origin/$SURVEY_BRANCH` rather than `cat` / `ls`),
      and new behavior rule §7.4a explicitly forbidding single-branch
      auto-detection. Feature-branch heuristic surfaces names matching
      `*adapter*`, `*restructure*`, `*architecture*`, `*shared*`, `*sdk*`,
      `*infra*` for user review.
      Still open as a separate item: /closeout-extended worktree-base
      detection probably needs the same treatment (probe origin/develop
      when CROSS-REPO doesn't pin a trunk-branch). Not part of this
      session's fix.
      **§8.3 verification 2026-05-11:** cascade ran clean on
      wellmed-infrastructure (origin/develop +10 vs main with ~19k LOC
      of canonical SDK + adapter code absent from main). No manual
      override needed. Closed as verified.

- [x] **ARCHITECTURE.md template should include a Drift section by
      default.** ✅ DONE 2026-05-11. Updated
      `cross-repo-init/templates/ARCHITECTURE.md.template` to add §6
      "Current Code State vs Target Architecture" with `{{CODE_STATE_DRIFT}}`
      placeholder. Skill §4.1 has assembly logic; §7.4b makes the section's
      presence mandatory (empty table → render the green-check line, not
      omit the section).
      Still open: retro-add §6 to pmg-integrations/ARCHITECTURE.md
      (commit on develop) and pmg-docs/ARCHITECTURE.md (commit on main) —
      small follow-up commits per repo, not skill work.

- [ ] **/cross-repo-init could audit ADR numbering for collisions.** The
      kalpa-docs adrs/ directory had two files numbered ADR-004
      (Tenant Isolation since Jan 2025; Secret Management added Apr 2026).
      Outstanding for ~5 weeks before this commit caught + resolved it.
      Heuristic: regex `ADR-(\d{3})-` over `adrs/*.md`, group by number,
      flag any duplicate. Low-priority polish, not a v1.0 blocker.

- [ ] **wellmed-fe/docs/15-cicd-plan.md:78** — references "ADR-004" in
      SSM/CI-CD context (i.e., the renumbered Secret Management ADR,
      now ADR-015). Needs a separate commit on wellmed-fe to update.
      Cross-repo follow-up; not part of kalpa-docs commit.

Source: `closeout-skills/closeout-skills-PROGRESS.md` §8.2 WellMed side

---

## Closeout Skills (Plan 1) — v1.1 deferred items (added §8.3 WellMed trunk)

Surfaced during the wellmed-infrastructure dogfood (Phase 5 §8.3,
2026-05-11). Not blocking v1.0 ship.

- [ ] **/cross-repo-init should detect stale `.claude/CLAUDE.md` collisions.**
      wellmed-infrastructure had an existing `.claude/CLAUDE.md` from 2026-03
      that described the repo as "infrastructure-as-code, NOT application
      code." That was true for the `main` branch at the time and remains
      true for `main` today, but is wrong for `develop` (the active trunk
      since the 2026-04-15 architecture refactor brought in the Go SDK +
      adapter library + installpb). The skill silently created a fresh
      `CLAUDE.md` at repo root without surfacing the collision. Proposed
      v1.1 polish: during Step 2 ARCH/CLAUDE handling, scan for
      `.claude/CLAUDE.md`; if present AND contradicts proposed root
      content, surface as drift with numbered reconciliation options
      (1: delete .claude/ copy, 2: keep both with explicit scope split
      in headers, 3: merge into root and delete .claude/).

- [ ] **Feature-branch surfacing could note "merged" status inline.**
      The new feature-branch heuristic in /cross-repo-init §2.2
      correctly surfaced `feat/sdk-restructure-opsi3`,
      `feature/shared-go-sdk`, and `feat/pharmacy-ssm-parameters` for
      review. All three turned out to be fully merged into develop
      (`git rev-list --right-only --count develop...<branch>` returned 0).
      Skill should still surface them (transparency > silence), but
      could compute the merged-status check inline and note "merged
      into develop, safe to delete" rather than treating all matched
      branches as potentially-live drift. Minor polish.

- [ ] **`.bak` files in `go/adapter/*/repository/`** are leftovers from
      the 2026-04-21 Phase 2 extraction in wellmed-infrastructure.
      Tracked in that repo's CLAUDE.md §8.3 as cleanup candidates.
      Not a /cross-repo-init concern but worth flagging for the
      eventual /closeout dogfood pass on that repo.

Source: `closeout-skills/closeout-skills-PROGRESS.md` §8.3

---

## Closeout Skills (Plan 1) — v1.1 deferred items (added §8.4 WellMed leaves)

Surfaced during the WellMed-leaves cascade (Phase 5 §8.4, 2026-05-11).
Not blocking v1.0 ship.

- [ ] **Assess-first principle, not sidecar-by-default.** /cross-repo-init
      should, when an existing CLAUDE.md / ARCHITECTURE.md is present,
      produce a delta proposal (sections to add to the existing file)
      before creating any new file. Currently the §3 ARCH/CLAUDE handling
      treats "file exists" as "do drift-audit" but drift-audit isn't
      strong enough to detect "this file already covers what the trio
      needs — propose targeted additions instead of a parallel file."
      The fold pattern that worked across all wellmed code repos (read
      `.claude/CLAUDE.md` content + read root CLAUDE.md content +
      author single canonical root that combines both + delete the
      `.claude/` copy) is the right default for the assess-first redo.

- [ ] **Single canonical CLAUDE.md / ARCHITECTURE.md per repo; archive
      previous versions in-place.** "We don't need two — 1 will just get
      stale" (Alex, 2026-05-11). Applied: stale `.claude/CLAUDE.md` files
      folded + deleted across wellmed code repos; wellmed-system-architecture.md
      (kalpa-docs) folded into ARCHITECTURE.md + moved to
      `archive/wellmed-system-architecture-v2.0.md`. Don't archive old
      CLAUDE.md files — only preserve freshest thinking; CLAUDE.md
      versions don't carry historical weight the way long-form ARCH docs
      do.

- [ ] **Two-trunk-archetype support** for WellMed-shaped systems.
      wellmed-backbone is the application trunk; wellmed-infrastructure is
      the pattern trunk. They have different roles in /closeout-extended
      fan-out: contract changes terminate in the application trunk;
      pattern changes terminate in the pattern trunk. CROSS-REPO.md
      template might benefit from an explicit `application-trunk` /
      `pattern-trunk` field for clarity.

- [ ] **Bootstrap-repo.sh `.gitignore` audit.** wellmed-backbone had
      `*.md` + `*.sh` + `!README.md` in its .gitignore — blocked the
      trio commit until force-added (commit acf2a2d removed those
      rules). /cross-repo-init should scan `.gitignore` for `*.md` rules
      and propose removal — markdown files should be tracked by default.

- [ ] **Branch-naming consolidation findings:**
      - `wellmed-fe` has both `develop` and `development` pointing at
        identical commits — recommend deleting `development`.
      - `wellmed-hq-fe` has no `develop` yet, only `main` — recommend
        creating `develop` to match the wellmed-* convention.
      These surfaced as calibration notes in those repos' trios; team
      action item, not skill action.

- [ ] **Stub-trio convention** (used for wellmed-catalog). When a repo
      is intentionally a stub (work-in-progress on someone's uncommitted
      local), the trio should mark it explicitly: ARCHITECTURE.md §
      "Current Code State" lists what's NOT there; CLAUDE.md leads with
      a STUB warning. /cross-repo-init could detect "stub-like" repos
      (only README.md, only `main` branch, minimal commit history) and
      offer to scaffold a stub trio with these markers.

- [ ] **Port-assignment audit.** Many `.claude/CLAUDE.md` files had
      cashier/pharmacy ports swapped. Authoritative source for ports is
      each service's own `env.example` — /cross-repo-init's port survey
      should grep `env.example` (or the SSM manifest in
      wellmed-infrastructure) rather than trusting `.claude/CLAUDE.md`
      assertions.

Source: `closeout-skills/closeout-skills-PROGRESS.md` §8.4

---

## Closeout Skills (Plan 1) — v1.1 deferred items (added §8.5 PMG-side assessment + ai-skills leaf)

Surfaced during the PMG-side assessment-pass redo + ai-skills bootstrap
(Phase 5 §8.5, 2026-05-11). Not blocking v1.0 ship.

- [ ] **/closeout: synthesize ledger from PROGRESS.md when closeout-prep.md
      absent.** Real cold-start gap surfaced when running /closeout on the
      closeout-skills scope itself: /plan §8.9 was added in Phase 2 of this
      scope, but Phases 3-5 were driven conversationally rather than through
      a fresh /plan invocation, so no closeout-prep.md was ever written. The
      framework's own meta-scope can't close out under strict ledger-required
      rules. Proposal: /closeout Step 1 should check for closeout-prep.md;
      if absent but PROGRESS.md exists, offer a "ledger-bypass mode" that
      derives §1/§2/§7/§10/§11 fields from PROGRESS.md content, with a
      loud flag in the summary header noting the synthesis. Schema-strict
      mode stays the default for plans run under newer /plan.

- [ ] **/cross-repo-init: assess-first detection of symlinked CLAUDE.md.**
      pmg-chatwoot had CLAUDE.md as a symlink to AGENTS.md, with AGENTS.md
      itself heavily PMG-customized (Sidekiq topology, PMG flag positions,
      2026-05-05 staging-Redis incident). The earlier bootstrap incorrectly
      treated both as "pristine upstream — do not modify" and created a
      sidecar. v1.1 detection: when CLAUDE.md is a symlink, follow it;
      if the target file contains repo-project-specific content (grep for
      org-name markers — PMG, WellMed, Kalpa, etc.), surface the symlink
      arrangement as a question rather than defaulting to sidecar creation.

- [ ] **/cross-repo-init: recognize parallel agent docs (CLAUDE.md +
      AGENTS.md).** Some repos use CLAUDE.md for Claude Code and AGENTS.md
      for non-Claude agents (Codex, Cursor). They are independent files,
      may diverge in detail, and both may be PMG-customized. The skill
      should detect when both exist (or when one is a symlink to the
      other) and ask whether they should remain separate, be re-symlinked,
      or merged. Currently the skill has no concept of AGENTS.md as a
      sibling doc.

- [ ] **Update memory `feedback_pr_titles.md`: pmg-chatwoot vs
      pmg-integrations commitlint asymmetry.** Memory currently says
      "Chatwoot's commitlint enforces `feature:` (spelled out)." That is
      WRONG for pmg-chatwoot: its `amannn/action-semantic-pull-request`
      Action uses standard Conventional Commits short forms (`feat`,
      `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`,
      `chore`, `revert`). pmg-integrations may still use `feature:`
      long-form (confirm). Surfaced when PR #115 title `feature(docs):`
      failed Validate PR title check; fixed to `docs:`.

- [ ] **WellMed/Kalpa branch protection follow-up.** During §8.4 and the
      prior session's batch, every WellMed/Kalpa repo accepted direct
      pushes to develop or main without resistance — no branch protection
      rules were enforced. If the team wants the same PR-gated workflow
      as pmg-chatwoot (which has husky pre-push + the Validate-PR-title
      Action), enable Branch Protection Rules on origin/develop in each
      Kalpa-Health repo (require PR, require CI pass, optionally require
      review). Operational task, not skill work.

- [ ] **/closeout: surface "ledger-bypass mode" as a flag.** Pair with
      the first item above: `--ledger-from-progress` flag explicitly opts
      into PROGRESS.md synthesis. Useful for meta-scopes and for legacy
      plans that pre-date the ledger feature.

Source: `closeout-skills/closeout-skills-PROGRESS.md` §8.5 (PMG-side
assessment + ai-skills leaf)

## Herdr Agent Workflow (Plan 4)
Source: plans/4-herdr-agent-workflow/progress.md
Touches: ai-skills · concurrency/SKILL.md · herdr/SKILL.md · scope + plan + closeout SKILL.md · ~/.claude/CLAUDE.md

- [x] **Dedup the `/concurrency` §3 routing table.** Done 2026-09-23 (v0.3.1) — §3 is now a pointer to `herdr` §6.
- [x] **Ratify the CLAUDE.md wording.** Kept as written (Alex, 2026-09-23) — the enforcement-hook item filed alongside it was dropped as a misdiagnosis (8ad8305); the rule's research carve-out landed in scope 6.
- [x] **Dogfood the new `/concurrency` flow (Phase 1 gate A).** Met 2026-09-23 by the 137.2 / 137.2w2 runs (09-07) in the dispatch log.
- [ ] **Re-test codex idle-vs-done after the herdr v9 hook.** `/concurrency`
      §10 has codex completion mapping to `idle`, never `done`. Once Alex runs
      `herdr integration install claude` (v8 → v9; codex already current),
      check whether `agent wait --until done` fires for codex. If it does,
      simplify the §7.1 marker-wait.
- [ ] **Integrate the friend's bars/diff tool** (follow-up scope). Attach points
      in `plans/4-herdr-agent-workflow/artifacts/friend-tool-seams.md`. Do NOT
      build bars / model-token / space-level-limit before his repo lands.

## skills-relook — fleet CLAUDE.md memory pointers (Scope 2, Plan 2.3)
Source: plans/archive/2-skills-relook/progress.md (Plan 2.3)
Touches: cross-repo-init/templates/CLAUDE.md.template · 13 repo CLAUDE.md files (§8.2 + §9 "Plans and memory")
- [ ] **Strip the pmg memory path from 13 repos' CLAUDE.md** — the trio template wrote
      `~/.claude/projects/-Users-alexknecht-Projects-pmg/memory/` (+ `memory/…` citations) into
      every scaffolded CLAUDE.md; it dead-ends outside the pmg store (ai-skills CLAUDE.md §9.3).
      Template fixed 2026-09-25 (cross-repo-init 1.4.0). Repos: wellmed/{kalpa-company-profile,
      wellmed-fe, wellmed-backbone, wellmed-cashier, wellmed-hq, wellmed-consultation,
      wellmed-supply-chain, wellmed-hq-fe, wellmed-gateway-go, wellmed-pharmacy},
      pmg/{pmg-docs, pmg-chatwoot, pmg-integrations}. Inline any rule a pointer carried before
      deleting it. Next `/closeout` trio sync per repo will propose it, or do a sweep.

## skills-relook — follow-ups (Scope 2, Plan 2.3)
Source: plans/archive/2-skills-relook/progress.md (Plan 2.3)
Touches: scripts/lint-skill.py · all SKILL.md
- [ ] **Paraphrased cross-skill duplicates** are invisible to the linter (e.g. GLM traps /concurrency vs
      herdr were found by reading). Second sighting of a drift from one → build the deferred eval pass.

## research-lanes — /research pane mode (Scope 6, Plan 6.1)
Source: plans/archive/6-research-lanes/progress.md (Plan 6.1)
Touches: research/SKILL.md · research/scripts/lanes.py · templates/closeout-prep.md.template · scripts/ledger-init.sh
- [x] **Done 2026-09-29 (plan 5.3 Task 3.3a, `4037593`).** **Closeout ledger template ships fake example entries.** `templates/closeout-prep.md.template`
      carries worked examples (Chatwoot webhook, `validateWebhookSignature`, SSM token assumptions)
      as section *bodies*, not inside HTML comments, and `scripts/ledger-init.sh` copies it whole —
      so every new ledger opens with invented §3/§4/§5/§8/§10/§11 entries a /closeout could read as
      real. Scope 6's ledger had them (only its phase blocks were real). Fix: move examples into
      comments or `_(none)_` placeholders; have ledger-init fail if an example marker survives.
- [x] **Moot 2026-12-13: `/research` removed.** **X pages yield nothing to research lanes** (first sighting, 2026-09-26): a2 found poteto's
      "Complete Guide to pstack" X articles but WebFetch extracted no claims. On a second sighting,
      add to research/SKILL.md §3.3 brief: X/paywalled pages → record the URL as missing coverage and
      ask the driver to request a paste.
- [x] **Moot 2026-12-13: `/research` removed.** **Lane-inferred dates** (first sighting, 2026-09-26): a2 dated an X article "after 2026-09-21"
      by guessing from its status ID and got the comparison backwards (it was 2026-09-01). On a
      second sighting, tell lanes to report only dates read on the page and leave `publishDate` null
      otherwise.

## plan §11 archive — stale paths inside archived scopes (seen at scope 6 closeout)
Source: plans/5-verify-lever/progress.md (ready-to-clear audit, 2026-09-26)
Touches: plan/SKILL.md §11.3 · closeout/SKILL.md §13 · plans/archive/{2,4,6}-*/
- [ ] **Archiving leaves pre-archive paths inside the moved docs.** After `mv` to `archive/`,
      progress.md `**Scope:**`, the plan's `**Parent scope:**`, and closeout-prep's `**Plan:**`
      still point at `plans/<N>-<slug>/`, and closeout-prep's header still reads
      `Status: in-progress`. Seen in archived scopes 2, 4 and 6. Not a resume blocker (closed
      scopes aren't resumed), but a cold reader following those lines hits nothing. Fix in
      /plan §11.3: repoint the three lines and flip the ledger status in the same commit as the move.

## Contracts + deterministic scripts (Plan 5.1)
Source: plans/5-verify-lever/progress.md (## Plan 5.1)
Touches: scripts/{resolve-identifiers,verify-run,verdict-gate,plans-index}.py · scripts/ledger-init.sh · templates/verify-contracts.md
- [x] Run /closeout for plan 5.1 — deferred at completion on 2026-09-26 (Alex: straight into
      5.2); fold into the scope-level closeout after 5.3. **Done 2026-09-29 (scope closeout).**
Nothing else deferred: the pending wiring (`ledger-init.sh --repo` from /plan §5.13,
advisory → blocking flip) is planned work in 5.3 Tasks 3.2/3.4, not a residual.

## /verify skill + /review on codex (Plan 5.2)
Source: plans/5-verify-lever/progress.md (## Plan 5.2)
Touches: verify/ · review/ · scripts/{codex-exec,verify-run,verdict-gate,verify_lib}.py · templates/verify-contracts.md · plans/5-verify-lever/finish-conditions.md
- [x] **Done 2026-09-29 (5.3: `/verify` §4 + `/scope` §5.10 rule; `p3-fixtures-live` uses it).** Fixture/eval finish rows set `VERIFY_EVAL=1` in their `env` cell so the live-judge tier runs
      under the runner — `/verify` 5.2 found `p2-fixtures` inconclusive without it (Alex: skip now,
      use from now on). Natural home: 5.3's standard rows that `/scope` emits (`verify/SKILL.md` §4).
- [ ] Class-A browser driving (`/browse`) is a T2 WellMed-adapter deliverable, not `/verify`'s
      (Alex, 2026-09-29) — add it to kalpa-docs `plans/test-suite-program/T2-wellmed-adapter/NOT-YET-SCOPED.md`
      when T2 is scoped.
- [x] Run /closeout for plan 5.2 — deferred to scope end (fold into the scope-level closeout after 5.3). **Done 2026-09-29 (scope closeout).**

## repo-graph-check.py false DRIFT — found by WellMed scope 149 (2026-09-29)
Source: ~/Projects/wellmed/kalpa-docs/plans/149-fail-loud-sweep/closeout-prep.md §11
Touches: scripts/repo-graph-check.py · /plan §5.6.1 · /scope Repo Graph snapshot

- [ ] **VERIFIED STILL TRUE 2026-09-29:** **`repo-graph-check.py` compares the snapshot SHA to local `HEAD`, but `/scope` records `origin/<trunk>`** (the WellMed Repo Graph column is literally "HEAD SHA (origin/develop)"). A local checkout a few commits behind its remote reads every repo as `diverged` → exit 3 → /plan STOPs. Scope 149's Phase 0 reported all 14 repos diverged; checked against `origin/<trunk>`, every recorded SHA was an ancestor (9 unchanged, 4 advanced). Fix: resolve the snapshot's column (origin/trunk) — `git fetch` then compare to `origin/<trunk>` — and keep local-HEAD/dirty as a separate advisory line.
      **Correction (2026-09-29, scope 5 review 5.3-r3-03, checked against the code):** the writer,
      `scripts/repo-graph-snapshot.sh:34`, records local `HEAD` (`git rev-parse --short HEAD`), not
      `origin/<trunk>`. The WellMed table's "HEAD SHA (origin/develop)" column label is what claims origin.
      So the snapshot and the checker agree on local HEAD. The defect is the label, or the local checkouts
      scope 149 snapshotted differing from those its /plan later read. Before fixing, decide which ref
      the contract means, then make the writer, the column label and `repo-graph-check.py` all use it.

## Wiring + self-heal + rollout (Plan 5.3)
Source: plans/5-verify-lever/progress.md (## Plan 5.3)
Touches: scripts/{resolve-identifiers,verdict-gate,finish-table,lever-candidates,clone-behind,plans-index,verify_lib}.py · review/ · verify/ · scope/ · plan/ · closeout/
- [ ] **Shell env scan: false alarm on a backgrounding line** (review 5.3-r12-01, rejected; `/verify 5.3` judged the rejection wrong).
      `A=1; sleep 0 & echo $A` reports `A` as undeclared, because a line that backgrounds anything binds nothing
      (`resolve-identifiers.py` `shell_commands`). Fix: exclude only the backgrounded AND/OR list (back to the previous
      `;`/newline), and keep continued lines fail-closed. Needs one codex re-review. Deferred: Alex's codex quota was out (2026-09-29).
- [x] **Dropped 2026-09-29 (Alex: "if we're done we're done").** **Commits after review r12 were not codex-reviewed**: effort scaling (`2963216`) and the 5.3 closeout commits.
      Codex quota was out; Alex said move on. Run `/review --scope plans/5-verify-lever --unit 5.3` on `01af243..<closeout HEAD>` when quota allows.
- [ ] **15 undeclared env reads in older ai-skills shell scripts**, surfaced by the new shell scan over all history: `grafana-remediate/`
      (`GRAFANA_BASE/FROM/TO/TOKEN/TOKEN_SSM`, `ALARM_CW_HEARTBEAT/CW_NAMESPACE/HEARTBEAT_LOG/WT_MAX_AGE_S/WT_ROOT`, `FROM`),
      `GEMINI_API_KEY`, and herdr's `HERDR_ENV`/`HERDR_WORKSPACE_ID`. Declare them in `.env.example`, or mark them as
      provided by the platform. `python3 scripts/resolve-identifiers.py --repo . --range <root>..HEAD` lists them.
- [ ] **Shell env scan: eight false alarms on kalpa-iris 9.1** (`/verify 9.1` run `9.1-20261028T123251-e451`, `p1-names-resolve`
      red; Alex 2026-10-28: accept at the gate, fix here). Each name is set inside its own script or by the platform:
      `BASH_REMATCH` (bash builtin, missing from `SH_BUILTIN`); `PGPASSFILE` (libpq's, exported by the same script and read
      by an inline Python heredoc via `os.environ`); `IRIS_DB_MASTER` (same: exported, then read by Python); `APP_HOST`,
      `CHECK_ENV` (assigned in a function or a sourced `lib.sh`, read in another); `IRIS_TEST_WORK` (passed to a child of
      the same script as an env prefix, `X=1 "$@"`); `IP` (assigned and read inside an escaped `\$` remote-command string);
      `IRIS_SMOKE_PROJECT` (an optional override read as `${X:-default}`). Fix the first two outright (builtin and libpq
      lists); for the rest decide what counts as "the script's own": a sourced file's assignments, an exported name read by
      its own heredoc, a `${X:-default}` override. Repro: `python3 scripts/resolve-identifiers.py --repo <kalpa-iris> --range 7727665c..70954536`.

## Lever candidates

<!-- Written by scripts/lever-candidates.py (verify-contracts.md §4.9). One item per
     lever_id; a lever is built on its second sighting, from a different scope. -->
- [ ] **`scripts-tests-green-inconclusive`** — Run the unittest entrypoint in an isolated disposable checkout of e3b74ec and retain its exit code and output. · gap: The available test run used a later, dirty revision.
      Touches: ai-skills · scripts-tests-green
      Sighting: ai-skills/5-verify-lever · run 5.1-20260926T100859-79e8 · 2026-09-29
- [ ] **`fixtures-inconclusive`** — Run the existing fixture test entrypoint with VERIFY_EVAL=1 and retain its exit status and output against ac3869d. · gap: The recorded fixture run skipped the live-judge cases, leaving two planted defects and their repaired copies unverified at the final SHA.
      Touches: ai-skills · p2-fixtures
      Sighting: ai-skills/5-verify-lever · run 5.2-20260929T031136-b3a2 · 2026-09-29
- [ ] **`external-announcement-receipt`** — Attach a dated link or delivery receipt for the sent team announcement to the scope artifacts. · gap: The rollout announcement's delivery cannot be checked from the repository artifacts.
      Touches: ai-skills · p3-scope-deliverables
      Sighting: ai-skills/5-verify-lever · run 5.3-20260929T065028-d319 · 2026-09-29
- [ ] **`reproducible-usage-report`** — Retain the bounded queue/session inputs and an aggregation script reproducing the report's window, totals and classifications. · gap: Only the local queue portion could be independently checked.
      Touches: ai-skills · heavy-week-1
      Sighting: ai-skills/12-heavy-work-queue · run 12.2-20261228T122710-a249 · 2026-12-28
- [ ] **`service-cleanup-kill-matrix`** — Run a --db --mq job, cancel or kill it, and assert both labeled services are absent. · gap: No kill test starts RabbitMQ.
      Touches: ai-skills · heavy-db-tests
      Sighting: ai-skills/12-heavy-work-queue · run 12.2-20261228T122710-a249 · 2026-12-28
- [ ] **`retained-suite-receipts`** — Attach both heavy job records with start/end times, reviewed commits, exit codes and suite output. · gap: Successful results and concurrent execution are supported only by a summary.
      Touches: ai-skills · database-trial
      Sighting: ai-skills/12-heavy-work-queue · run 12.2-20261228T122710-a249 · 2026-12-28
- [ ] **`retained-capacity-receipts`** — Retain each round's runner configuration, job records and timestamped resource/probe samples. · gap: The three-slot and four-slot measurements lack inspectable underlying records.
      Touches: ai-skills · slots-measured
      Sighting: ai-skills/12-heavy-work-queue · run 12.2-20261228T122710-a249 · 2026-12-28


## /verify + the verification lever — scope closeout (Scope 5)
Source: plans/archive/5-verify-lever/progress.md · `verdict-gate.py --scope plans/archive/5-verify-lever --all`
Touches: scripts/verdict-gate.py · scripts/verify_lib.py · scripts/finish-table.py · templates/verify-contracts.md §5.2
- [x] (fixed 2026-10-17: a verdict now stands across a revision that left its row unchanged — `row_unchanged` in `verdict-gate.py`; second sighting, kalpa-iris scope 6) **A finish-table revision bump invalidates every unit's verdict** (`verdict-gate.py`: "verdict predates the current
      finish table"). Adding 5.3's rows (rev 5, 6) made 15 complete 5.1/5.2 checks read as failed at closeout. Fix: bind a
      verdict to the revision of the rows *it owns* (e.g. a per-row revision, or the changelog's last change touching that
      owner), so appending a later phase's rows doesn't expire earlier phases. This is the main reason scope 5 archived `⚠ verify failed`.
- [ ] verify failed at closeout (all complete verdicts; none re-run, per closeout §5.6.2):
      - 15 × "verdict predates the current finish table" — 5.1: scripts-tests-green, names-resolve, contracts-generate-clean,
        gate-semantics-tested, scope-deliverables, no-overbuild · 5.2: p2-tests-green, p2-names-resolve, p2-skills-lint,
        p2-codex-failure-modes, p2-review-log, p2-fixtures, p2-scope-deliverables, p2-no-overbuild, p2-rejections-justified (item above)
      - `review:ai-skills` (5.1): 5.1's commits were never codex-reviewed (the owned miss in the Decisions Log, 2026-09-29)
      - `p3-scope-deliverables` (5.3): inconclusive, no delivery receipt for the announcement (Alex: his word is the evidence; accepted)
      - `p3-rejections-justified` (5.3): the r12-01 rejection (see "Shell env scan: false alarm" under Plan 5.3 above)
- [x] Run /closeout for plans 5.1 and 5.2 — folded into this scope closeout (2026-09-29)

## Verify judge downgrades a check it has itself confirmed (kalpa-iris scope 1)
Source: ~/.herdr/worktrees/kalpa-iris/feature/1-code-inventory/iris-docs/plans/1-code-inventory/artifacts/verify-1.1.jsonl (run 1.1-20261002T024158-e106)
Touches: ai-skills · verify/scripts/judge.py prompt · scripts/verify_lib.py authority rule · templates/verify-contracts.md

- [ ] The judge downgraded runner pass `c0-demand-exists` (rung 4, `test -s demand.md`) to inconclusive while stating that git shows demand.md was committed before the lanes — i.e. it verified the row's deliverable ("written before the lanes run") and still marked it down because the command is weaker than the row's wording. A judge that confirms the deliverable from evidence should pass the row at the rung it established (or raise a low "command weaker than deliverable" finding), not block. Seventh item after the six fixed in d23aee8. Owner: Alex.

## Lean /review and /verify (Plan 7)
Source: plans/archive/7-lean-review-verify/7-lean-review-verify-PROGRESS.md
Touches: ai-skills · review/scripts/review.py · verify/scripts/judge.py · scripts/verify-run.py · scripts/verdict-gate.py · scripts/resolve-identifiers.py · scripts/ledger-init.sh

- [ ] Announce plan 7 to the team (CLAUDE.md §2.1): `git pull` the ai-skills clone. `/review` and `/verify` now default to lean (one Sonnet pass; ~163k tokens per unit, measured); `--full` or `AI_SKILLS_REVIEW_MODE=full` restores codex. Scaffolding findings never block, a judge failure is NOT-JUDGED rather than blocked, and `/verify` stops after 2 runs per unit. Owner: Alex.
- [ ] Land `AI_SKILLS_REVIEW_MODE=full` on `dev-workbench`'s `origin/main`. Local `main` holds it as `34fc320`, but `origin/main` has since moved (feature/3-multi-account-agents merged as PR #3 without the line), so a plain push of `main` is rejected. In dev-workbench: `git fetch`, rebase (or cherry-pick) `34fc320` onto `origin/main` — settings.json is unchanged upstream, so it applies cleanly — and push `main`. Then move the checkout off the merged `feature/3-multi-account-agents` onto `main` and pull; the uncommitted settings.json line becomes the committed content. Check `git status -sb` first rather than trusting this note's picture of the branches. Owner: Alex.
  Touches: dev-workbench · config/claude-code/settings.json
- [ ] `resolve-identifiers.py` ENV_USE matches `process.env.X` / `os.getenv("X")` inside Python docstrings and trailing `#` comments, which reads them as env references (hit on its own source during plan 7's dry run; the two instances were reworded in `ca44e9a`, but the scanner is not fixed). Skip docstring bodies and text after an unquoted `#` in `.py` files.
  Touches: ai-skills · scripts/resolve-identifiers.py
- [ ] `ledger-init.sh` labels a standalone plan's base after the plan filename (`- base: 7-lean-review-verify-PLAN …`) because unit detection only parses `N.P-…-PLAN.md`. `/verify` and the runner look the base up by `N.P`, so plan 7 needed a hand-added `- base: 7.1 …` line. Read the plan's `**Plan #:**` field and default a standalone plan to `<N>.1`.
  Touches: ai-skills · scripts/ledger-init.sh
- [ ] `judge.py` assumes a `scope.md`. A standalone plan has none, so plan 7 added a pointer file. The lean bundle now inlines the unit's own `*-PLAN.md`, but the full prompt's `Scope:` input still names the missing file. Fall back to the plan file when there is no `scope.md`.
  Touches: ai-skills · verify/scripts/judge.py · verify/prompts/judge.md
- [ ] Two notes from plan 7's lean dry-run review of the resolver fixes (never dispositioned: it was a measurement, not a review of record). (1) `is_comment(sh=True)` treats only `#` as a comment in `.sh`, so a `// process.env.X` line inside a `node -e` body now counts as an env read. That's a false-positive risk, not fail-open. (2) A `case` nested on the same line as an arm pattern isn't counted, so the depth drifts; it falls back to fail-closed.
  Touches: ai-skills · scripts/resolve-identifiers.py
- [ ] Follow-ups from PR #14 (fix/verify-squash-merge, written by kalpa-docs-f1's 149 driver, reported 2026-10-03). (1) The closeout view's marker `⚠ verify failed <ids>` still lists every ID (`scripts/verdict-gate.py` closeout_view; only the advisory marker became a count and pointer). Confirmed on trunk. (2) resolve-identifiers still fails on pharmacy's 4 proto fields (`MigrateResponse.Success` etc.) and satu-sehat's `PG_PROBE_*`. (3) Three fail-open edge cases Alex accepted as risk, recorded in the PR #14 body: `landed_lib.py:163` majority-containment credits a partially squashed fix; `landed_lib.py:270` the descendant fallback can credit a reverted fix; `resolve-identifiers.py:738` accepts a worktree folder name as a service identity. (4) The live-codex eval tier (`VERIFY_EVAL=1`) wasn't run on that PR.
  Touches: ai-skills · scripts/verdict-gate.py · scripts/landed_lib.py · scripts/resolve-identifiers.py

## verify: resolve-identifiers.py ignores .vue (sighted in WellMed 153.2 verify)
Source: kalpa-docs plans/153-fe-fail-loud-sweep/artifacts/verify-153.2-report.md (codex judge, run 153.2-20261003T090643-7ec2)
Touches: ai-skills · scripts/resolve-identifiers.py
- [ ] `SRC_EXT` excludes `.vue`, so on a Nuxt FE the names-resolve row says "nothing to resolve" while SFCs add env/route references (153.2: `autolist/payment-method-list` in two pages). Scan `<script>` blocks of `.vue` files.

- [ ] **resolve-identifiers.py: false fails on runner-provided and shell-defaulted env names (WellMed /verify 153.3, 2026-10-06).** It failed `GITHUB_STEP_SUMMARY` (set by the GitHub Actions runner), `SENTRY_READ_TOKEN` (exported into `GITHUB_ENV` by the calling workflow) and, in a bash deploy script, `NGINX_CONF` / `STANDBY_HTTP_PORT` (assigned with `${X:-default}` or in both branches before use). The judge confirmed each is supplied. Teach it the GitHub Actions default env list, names written to `$GITHUB_ENV` by a workflow step, and shell variables assigned in the same script before use. Touches: scripts/resolve-identifiers.py (+ tests).

- [x] **verdict-gate.py memory blowup (2026-10-06, homelab).** Done: fixed by #34/#35 (2026-11-28/29), regression test in plan 12.1 (2026-12-25). `plans-index.py validate` on a kalpa-docs worktree (`plan/158-kalpa-testsuite-core`) spawned `verdict-gate.py --scope …/plans/test-suite-program/archive/…`, which reached 7.5 GB RSS in under 2 minutes and starved the 15 GB box (Claude Code reaped background shells). Find the unbounded read/accumulation (likely a whole archive scope or ledger loaded per scope); bound it and add a memory regression test. Touches: scripts/verdict-gate.py, scripts/plans-index.py.

## /plan: the closeout question is asked at every phase end (2026-10-11)
Source: kalpa-docs plans/test-suite-program/archive/162-testsuite-wellmed-adapter/progress.md ("Closeout (2026-10-11)"); Alex, 2026-10-11: "closeout doesnt run on phases - why do you keep offering that? we should be moving on unless this is the end of scope"
Touches: ai-skills · plan/SKILL.md §11.6, §11.8
- [ ] **`/plan` §11.6 asks "run /closeout now?" after every plan, child plans included.** For a child plan whose scope still has plans open, the answer is always no, and the skill then makes that no durable: a "closeout deferred" item in `TO-DO.md` and an "Open blockers" line in the resume context, once per phase (scope 162 wrote both at 162.1 and carried them through 162.3). Wanted: for a child plan, run sibling discovery (§11.8) first; ask the closeout question only when no sibling is pending, and write no deferral before then.

## verify: three gaps sighted in WellMed scope 162 (2026-10-09)
Source: kalpa-docs plans/test-suite-program/archive/162-testsuite-wellmed-adapter/artifacts/verify-162.1-report.md, verify-162.3-report.md, closeout-prep.md §11 (codex judge, runs 162.1-20261009T115052-8c50 and 162.3-20261009T120830-7ea6)
Touches: ai-skills · scripts/verdict-gate.py · scripts/verify-run.py · scripts/resolve-identifiers.py · templates/verify-contracts.md
- [ ] **A class-A row whose evidence lives in a shared docs trunk has no stable passing state.** With no ledger base for that repo, `verdict-gate.py` wants the evidence commit to be the trunk's HEAD ("evidence is stale and no base SHA is recorded") — any other session committing in the same checkout breaks it, and so does publishing the verify log. With a base recorded, the gate instead demands a review of the whole trunk range ("commits in range were never reviewed"). Sighted on 162.1 `readonly-lane-parity`. A base that marks "evidence only, no review owed" would do.
- [ ] **The runner executes a row in `~/Projects/<repo>` whatever branch that checkout is on.** For wellmed-infrastructure it was on `main`, 82 commits behind its remote, while the unit's work sat in a herdr worktree. 162.3 was run with `VERIFY_PROJECTS` pointed at a scratch projects root of symlinks. The runner could refuse a checkout that does not contain the unit's head, or take the worktree from the ledger.
- [ ] **`resolve-identifiers.py` reads a shell parameter expansion as an SSM path.** `/wellmed/${pair#*:}/backbone/DEPLOY_STATE_TAG` in a `for pair in dev:develop …` loop is reported as the undeclared path `/wellmed/${pair`. Sighted on 162.3 `p3-names-resolve` (the judge called it the scanner's fault; the runner failure stayed binding).
- [ ] **Operator captures are downgraded every time.** A class-A row whose evidence is a file captured over SSM by the user is marked inconclusive by a judge that cannot reach the host (162.3 `image-label-confirmed`, `tag-series-live`). Second sighting of the report's lever candidate `authenticated-monitoring-readback` would justify building it: keep the SSM command id beside the capture so the judge can cite it.

## verdict-gate — shared-trunk first-commit fix, round 3 residual (2026-10-13)
Source: branch fix/verdict-gate-shared-trunk (dc258cc, 3a63eb8, 17cb4d9); codex review round 3 (SHIP)
Touches: scripts/verdict-gate.py · scripts/landed_lib.py · verify-contracts.md §5.2.2

- [ ] Round 3 should-fix: a fully reviewed multi-commit **rebase** merge (lane B→U1→U2 landed as R1→R2, R1 naming the unit) can report "never reviewed": `found` is R1, which is outside the review's ancestry, while `arrival(B, U2)` returns R2. Fails closed (a false block, never a false pass). Fix: when the unit's first landing is a rebase copy, accept a review whose base..head maps onto the landed run R1..Rn by patch-id. **P3.**
- [ ] Accepted residual (documented in `first_unit_commit`): a unit PR whose subject omits the unit number and whose side holds no reviewed head is not counted. Branch naming carries the number by convention.

## /verify on a shared direct-to-main docs repo — unit path scope (WellMed 171.1, 2026-10-17)
Source: ~/Projects/wellmed/kalpa-docs/plans/171-etude-catalogue-areas/artifacts/verify-171.1-report.md (run 171.1-20261017T123505-c3fc)
Touches: scripts/resolve-identifiers.py · scripts/verify-run.py · scripts/ledger-init.sh · scripts/finish-table.py · review/scripts/review.py · verify/scripts/judge.py · templates/verify-contracts.md

- [ ] **A unit on a shared trunk has no way to say which paths are its own.** kalpa-docs is direct-to-main and written by many sessions, so 171.1's `base..HEAD` held 207–247 commits, almost all other scopes'. `p1-names-resolve` (`resolve-identifiers.py --range $VERIFY_BASE..HEAD`) failed on `JOB`/`USER`/`PW` in scopes 166 and 163's scripts while 171.1's diff was markdown only; the judge agreed the failure is the runner's scope, not the unit's. `review.py prepare` and `judge.py prepare` have the same gap — both prompts were hand-scoped to the unit's 11 paths that session. Fix: the ledger records a unit's paths (`ledger-init.sh --paths`, or derived from `closeout-prep.md` §2), `verify-run.py` exports `VERIFY_PATHS`, `resolve-identifiers.py` takes `--paths`, and `review.py` / `judge.py prepare` restrict the diff they render. Alex, 2026-10-17: "i thought this already happened". **P2.**
  - Second repo, second shape (WellMed 158.7, 2026-10-18, run `158.7-20261018T041907-e9a7`): a feature branch that merged `develop` in. The ledger base `1eeaefe` is the branch point, so on `develop` after the PR merge `base..HEAD` held 84 commits, 56 of them 158.4's and 158.6's; `p7-names-resolve` failed on 16 names in their scripts, none in a file 158.7 touched. 158.7's own range (`d670a4c^1..d670a4c`, the PR merge's first parent) resolved 1 of 1. For a merged unit the range is the merge's first parent to the merge, which needs no path list. Alex accepted the gate with the block noted: "the names resolve thing is constantly an issue". **Raise to P1.**
  - Third sighting (kalpa-iris scope 8, 2026-11-01): both 8.2 (run 6) and 8.4 (run 2) failed `pN-names-resolve` only on scope 9.1's `db-roles.sh`, merged in from develop. Over 8.2's own range (`072eed04..d9d2a1a6`) 288/288 resolve; 8.4's own range left one false positive (`IP` bound inside a quoted remote command, `alerts-drill.sh:186`). Alex accepted both gates as reported. Smallest fix the judge proposed: the runner exports the range end (`VERIFY_HEAD`) and the standard row scans `$VERIFY_BASE..$VERIFY_HEAD`.


## verdict-gate — review coverage read from a closeout branch (kalpa-iris scope 6, 2026-10-18)

- [ ] `first_unit_commit` treats every non-merge first-parent commit after the base as the unit's own when `tip == "HEAD"`, assuming HEAD is the unit's lane. Run from a closeout branch off the trunk (kalpa-iris `fix/6-closeout`), it picks the scope's draft commit (`a87db943`, made on develop before any lane) as the first commit of 6.1–6.4, which no review can cover, so all four units read "commits in range were never reviewed" although each has accepted reviews. Treat HEAD as a lane only when it is not a descendant of the trunk's merge of the unit, or skip commits that only touch the scope's plan folder.

## Review lineage counts the next unit as a re-review (PR #15 follow-up) (2026-10-19)
Source: WellMed scope 171 reviews 171.2-r15 (backbone u2) and 171.3-r5 (etude 3.3)
Touches: scripts/verify_lib.py (review_lineage) · scripts/tests/test_review.py

- [x] **`review_lineage` continues a lineage whenever a range starts at a previous review's head** — but the next unit of a lane starts there too (u2 right after u1's fix range), so a first review of new code was counted round 4/5 and told to stop and defer. Continue a lineage only when the range contains a fix commit named by a disposition of the earlier review's findings (or the session passes `--continues <review id>`); otherwise start at round 1. Test: unit u2 after u1's fix range → round 1; a fix re-review → previous + 1. **P1** — it makes the standing policy fire wrongly on every multi-unit lane. Done: dc48248 (continue only on a fix re-review; versioned so pre-cutover logs keep the old rule, f65d635/aaf63aa), shipped in scope 10.


## `review.py dispose` has no disposition for a user-chosen reframe (WellMed 158.3, 2026-10-22)
Source: WellMed scope 158.3 reviews 158.3-r21-02, r23-01, r23-02 (kalpa-docs plans/158-terraform-footprint-factory/artifacts/review-158.3.jsonl)
Touches: review/scripts/review.py (dispose) · scripts/verify_lib.py · review/SKILL.md §5.1 (the [CASCADE] stop)

- [x] **A `[CASCADE]` stop has no way to record its outcome.** §5.1 says stop and bring the user a reframe; when the user takes it, the cascading fix is reverted and its findings move to a TO-DO, but `dispose --deferred` refuses any finding before round 4 of its lineage, `--accepted` is for process nits, and a stale `--fixed` points at a reverted commit. 158.3 had to record three such findings as `--rejected` with a reason saying they were not wrong (Alex's call). Add `--reframed "<TO-DO item>" --by <user>`: allowed at any round when the finding's file carries a `[CASCADE]`, it needs an open item carrying the ID like `--deferred`, the gate treats it like a deferral, and `/verify` never audits it as a rejection. Also have `dispose` warn when a `--fixed` SHA has since been reverted on HEAD. Done (narrowed): 8358edc `dispose --reframed "<what changed>" --commit <sha> --by judge|user`, judge provenance checked in dispose and the gate (75609c8); the reverted-`--fixed` warning was not built.

## Generated PLANS-INDEX — deferred at CEO review (2026-10-24)
Source: plans/9-generated-plans-index/scope.md (GSTACK REVIEW REPORT, D4)
Touches: scripts/plans-index.py · kalpa-docs .github/workflows/plans-index-render.yml
- [ ] **Render bot imports hand edits instead of overwriting them.** When a push edits the rendered PLANS-INDEX.md, write the changed cells back into that scope's `progress.md` record, then re-render, so no edit is lost. Deferred (Alex): the PR check (9.3) catches most hand edits before merge. Medium effort.
- [ ] **Live-test the bot's hand-edit comment.** The gated comment path (comment only when the render overwrote a hand edit, kalpa-docs `plans-index-render.yml`) was never exercised live: the overwrite test ran via workflow_dispatch, which has no `before` sha. Confirm on the next real hand edit; the first, pre-gate run did post a comment (on aca6e43a, a false positive — the cutover commit).
- [ ] **Bump `AI_SKILLS_REF` deliberately.** kalpa-docs' render bot pins ai-skills `ef0fce3`. When plans-index.py changes, bump the pin in `.github/workflows/plans-index-render.yml`, or kalpa-docs renders with old code.
- [ ] **Loose rows in kalpa-docs `plans/index-loose.md`.** Migration parked stale phase rows (47.x, 48.x, 75.x pointing at live paths of archived scopes) and folderless rows (60, 92.1, 100, 124, 47, 62) there. Repoint or drop them in a sweep.

## resolve-identifiers protobuf exemption too broad (found by scope 10 review 10.4-r3-01, 2026-10-27)
Source: plans/10-decision-queue-harness/artifacts/review-10.4-r3.md (finding 10.4-r3-01; outside scope 10's unit)
Touches: scripts/resolve-identifiers.py · scripts/tests/test_resolve_identifiers.py
- [ ] **c1cdafc exempts every `google.golang.org/protobuf/` package, generated messages included.** `timestamppb.Timestamp{NonexistentField: 1}` and `descriptorpb.FieldDescriptorProto{NonexistentField: 1}` now resolve as zero references, so `/verify`'s names-resolve rows pass invalid field references. Fix: exempt only runtime packages/structs (e.g. `proto.MarshalOptions`), keep scanning `types/known/*pb`, `descriptorpb`, `pluginpb`; add negative message-field cases beside the runtime-options test. Owner: whoever landed c1cdafc (another session, 2026-10-27).


## Finish-table placement guard (scope 10 verify, 2026-10-28)
Source: plans/10-decision-queue-harness/progress.md (verify 10.1)
Touches: scripts/finish-table.py · templates/verify-contracts.md §7.2
- [ ] **`finish-table.py init/add` accepts a row targeting a private repo in a public scope.** Scope 10's table (ai-skills, public) carried five dev-workbench (private) rows; `verify-run.py` refused them only at /verify time (§7.2). Refuse at write time, naming the row and offering the pointer-row + private-evidence shape (rev 4 of scope 10's table).

## Worktree and plans-dir blind spots (kalpa-iris scope 10 closeout, 2026-11-10)
Source: ~/Projects/wellmed/kalpa-iris/iris-docs/plans/archive/10-satu-sehat/progress.md (closeout)
Touches: scripts/repo-graph-check.py · scripts/packet.py · /plan §5.6.1
- [ ] **`repo-graph-check.py` reads the main checkout, not the herdr worktree the scope runs in.** `main()` defaults `projects` to `~/Projects` (line 125), so a scope built in `~/.herdr/worktrees/<repo>/<branch>` is classified against the primary checkout's HEAD — a different branch — and reads as drifted or unchanged for the wrong reason. Fix: resolve each repo to the worktree the scope folder sits in (same rule as `/verify` `verify-contracts.md` §3.2.1), falling back to `~/Projects`.
- [ ] **`packet.py`'s one-way staleness check hard-codes `plans/` as the bookkeeping path** (line 811). In kalpa-iris the plans dir is `iris-docs/plans/`, so every progress or index commit while a lane is parked counts as "paths outside plans/ moved" and refuses the packet as stale. Fix: take the plans dir from `resolve-plans-dir.sh` (relative to the repo root) instead of the literal.

## heavy work queue (Plan 12.2)
Source: plans/archive/12-heavy-work-queue/progress.md
Touches: ai-skills, dev-workbench · scripts/heavy.py · config/heavy/heavy.toml

- [x] About 2026-12-31: measure the first days of `heavy` and run `/verify 12.2`. — Done 2026-12-28: artifacts/heavy-week-1.md; final check accepted by Alex. What is left is in "Heavy work queue (Plan 12.2)" below.

## /promote engine — deferred at 11.2 review round 3 (Alex, 2026-12-27)
Source: plans/11-ship-skill-engine/artifacts/review-11.2-r13.md
Touches: scripts/ship.py · scripts/tests/test_ship.py
- [x] **11.2-r13-01 (blocking, fail-open): cut the own-commit fallback (`pick-own`).** Third round of the same class (r5-01 → r10-01 → r13-01): a conflict resolution that discarded an edit can be replayed by `pick_own` and stamped as landed (r13: blank lines count as replacement work). It fired in 0 of 14 live runs. Proposed: a conflicting `-m 1` pick STOPs and names the conflict (D36 net change), instead of another patch. — Done: pick-own cut in 1f1ec15 (ai-skills #63).
- [ ] **11.2-r13-02: the `since` deploy path lacks the descendant-run fallback.** A heal M pushed together with a docs-only Q gets CD on Q only; `deploying(..., since=M)` waits for M's run until timeout.
- [ ] **11.2-r13-03: `test_ship.py:4224` reads the real `~/.config/promote/app.json` through `bot_login()`.** Fails on a fresh clone; stub `bot_login()` beside the gh stub.

## names-resolve flags script inputs every unit (scope 11 verify, 2026-12-28)
Source: verify 11.2 / 11.4 runs (evidence in kalpa-docs verify-evidence/ai-skills/11-ship-skill-engine)
Touches: scripts/resolve-identifiers.py · templates/verify-contracts.md
- [ ] **Script and CI inputs have no declaration home, so `names-resolve` fails on them in every unit that touches an ops script.** 11.2: `FOLLOW_SLEEP`, `HC_TERMINAL_ID` (ai-skills); `RENDER_ENV_DIR`, `DEPLOY_USER`, `TEST_PKGS`, `SYNC_OUTCOME`, `SWAP_EPOCH` (infra). 11.4: `GO_BIN`, `COVER_OUT`, `COUNT1_PKGS`, `TEST_PKGS`, set by `_reusable-ci.yml` steps. The flags are correct by design: a default doesn't make a name safe, since a misspelt read silently takes the default. Function reads assigned later at top level aren't traced, also on purpose. Fix: give scripts a declaration form the tool accepts, such as a `# env: NAME — purpose` header in the script or a workflow `env:` key naming it. Then declare these names once.
- [ ] **/verify can't isolate a unit merged to main alongside other scopes.** The judge takes one `base..head` per repo. 11.2 merged through #59 and #63 between scope 12, `pha-handover` and #54, so every range that holds 11.2's work also holds theirs. The judge then failed `p2-no-overbuild` and `p2-scope-deliverables` on #54's footprint follow, and the gate wanted reviews of other PRs' commits. Fix: let a unit's range be the union of its review lineages' ranges from `review-<unit>.jsonl`, not a span on trunk.

## /promote after the 11.3 run and verify (2026-12-29)
Source: verify 11.3 run 11.3-20261228T032009-48f9 (kalpa-docs verify-evidence/ai-skills/11-ship-skill-engine/verify-11.3-report.md); promote run 20261228-193456-b0d5
Touches: scripts/ship.py · wellmed-infrastructure .github/workflows · wellmed-hq cd-prod.yml
Fleet workflow items ride the next real promote of that repo, never a run of their own (value bar).
- [ ] **HQ prod CD skips on a push to main.** infra #728 runs unit tests on push only for develop or `go_test_cache`; HQ `cd-prod.yml` has `deploy-production: needs: ci`, so the deploy is skipped. Fix: `go_test_cache: true` in HQ cd-prod. Until then an HQ main merge needs `gh workflow run cd-prod.yml --ref main`.
- [ ] **Nightly back-merge containment differs from the engine's.** `_reusable-nightly-backmerge.yml:165` checks each historical change against the lower tree; `ship.py` `contain` checks the hotfix edit still exists on the higher tip and whether a revert restored the merge base. A reverted hotfix is judged differently by the two.
- [ ] **No fixture checks a workflow-only payload against the fleet's CD path filters.** 11.3's workflow edits deployed fe and HQ to prod for nothing; a plan line could say which repos a payload will redeploy.
- [ ] **After-main script gets every moved repo**, not only those that deployed; heal PRs could auto-rerun once on any red; a false "heal would drop hotfix"; no build check of `-X ours` heal results.
- [ ] **Two weak 11.3 rows.** `promote-workflow-gone` greps a mutable `origin/develop` and `!` turns a git error into a pass; `no-standing-promote-prs` is one open-PR snapshot (record the push SHA, wait for its runs, read reopen events).

## Heavy work queue (Plan 12.2)
Source: plans/archive/12-heavy-work-queue/progress.md
Touches: ai-skills, dev-workbench · scripts/snapshot_lib.py, scripts/heavy.py, scripts/port-driver.py

- [ ] [review 12.2-r8-01] `is_secret` in scripts/snapshot_lib.py treats only `secrets/` as a secret folder, so `credentials/token.json` is not recognized. Ignored: `heavy` leaves it behind without naming it. Not ignored: `heavy` and `port-driver.py` send it to homelab2026. Widen the shared rule and test both tools. Alex, 2026-12-28: later, not a blocker.
- [ ] `heavy` leaves a file inside an ignored folder behind without naming it, even when a tracked file names it (`fixtures/needed.json` with `fixtures/` ignored). `left_behind()` in scripts/heavy.py lists ignored folders as one entry and skips them. Only the warning is missing: a test that needs the file fails on homelab2026 with no hint why. (/verify 12.2, 2026-12-28.)
- [ ] Test that a killed `heavy` job's RabbitMQ is cleaned up. `test_killed_with_a_database` and `test_killed_supervisor_with_a_database` in scripts/tests/test_heavy_services.py start Postgres only. (/verify 12.2, 2026-12-28.)
- [ ] `port-driver.py` moves a repo with submodules or Git LFS without their contents and does not say so. `heavy.py` refuses such a repo (`refuse_partial()`); use the same check.
- [ ] In a `heavy` job, `docker build` runs in Docker's own process group, outside the job's memory limit, and networks and volumes that the job creates are not removed.
- [ ] `test_large_scope_stays_under_the_ceilings` (scripts/tests/test_verdict_gate_limits.py) fails in a full run on homelab2026 (155 MB, ceiling 150) and passes alone, 3 of 3. The gate is not the cause: on Linux `ru_maxrss` of a child starts from the memory of the process that launched it, here the whole test runner (`true` launched from a 200 MB runner reports 412 MB). Launch the gate from a small fresh process, or read its own peak. (Closeout, 2026-12-28.)
- [ ] `test_slow_drip_server_cannot_hold_the_caller_past_the_deadline` (scripts/tests/test_packet.py, scope 10) failed once in a full run on homelab2026: no `Blocked` note in the output. Passes alone, 3 of 3; cause not found. (Closeout, 2026-12-28.)
- [ ] Tell the team to `git pull` ai-skills: `/verify` now checks committed work only, so commit before running it. Owner: Alex. (Closeout, 2026-12-29.)
- [ ] wellmed-backbone: `TestSetPatientPhotos_AuditsEveryWriteCall` can fail by chance. It orders audit rows by an ID that is random within a millisecond. Order by something stable, or compare without order. Owner: WellMed. (Seen in scope 12's trial runs; closeout, 2026-12-29.)

## Lanes in the Herdr app (Plan 13.1)
Source: dev-workbench plans/13-herdr-cockpit/artifacts/review-13.1-app-lanes-r4.md
Touches: scripts/herdr-ui.py · scripts/tests/test_herdr_ui.py
Alex, 2026-12-30: accepted, does not happen in normal use. Take one up only when it is seen.

- [ ] [review 13.1-app-lanes-r4-01] `close` without `--force` ends `node /x/claude.js`, a script that only has Claude's name, in a terminal where Claude ran before and left the status "done". Fix: ask for `--force` when the program in front cannot be tied to the agent that gave the status.
- [ ] [review 13.1-app-lanes-r4-02] The limit on working lanes is looked up by the app's name for a machine. A machine the app knows by another name than its own has no limit. Fix: look up the limit and the claims by the machine's own name.
- [ ] [review 13.1-app-lanes-r4-08] `close` says nothing when it cannot put a notice in the closed lane's place. The hole stays until the next start repairs the tab. Fix: name the lane and the reason.
- [ ] [review 13.1-app-lanes-r4-09] When `slots.json` cannot be written (disk full), a new lane's terminal waits at its gate, runs nothing and is not named. Fix: write the claim inside the part of `gated` that cleans up.

## ai-skills/12-heavy-work-queue

- [ ] verify failed: p2-scope-deliverables (12.2) — one missing warning; the `left_behind()` item under "Heavy work queue (Plan 12.2)" is the fix
- [ ] verify failed: heavy-tests (12.2) — same cause: no test for a named file inside an ignored folder; all 36 tests pass
- [ ] verify failed: heavy-db-tests (12.2) — no RabbitMQ kill test; the item under "Heavy work queue (Plan 12.2)" is the fix
- [ ] verify failed: heavy-week-1 (12.2) — evidence only: the second judge could not reach homelab2026; the first read the records and passed it
- [ ] verify failed: database-trial (12.2) — evidence only, as heavy-week-1
- [ ] verify failed: slots-measured (12.2) — evidence only, as heavy-week-1
- [ ] verify failed: p3-scope-deliverables (12.3) — accepted by Alex 2026-12-28: a machine frozen within seconds of a job ending loses that result; reopen only if it happens


## Card rule — four review findings accepted for now (Alex, 2026-12-30)
Source: scope 13.6, review 13.6-cards-r3
Touches: scripts/verify_lib.py · scripts/verdict-gate.py · scripts/driver-merge.py · verify/SKILL.md · review/SKILL.md
- [ ] **13.6-cards-r3-01: a session can type the user's yes.** `user_accepted` trusts the name given to `review.py accept --by`, so an agent that writes `user: …` or `Alex` waives a re-review or a verdict that is not SHIP, and the log cannot show who typed it. Smallest fix: `accept` only records outcomes; the waiver needs a recorded reply from the user.
- [ ] **13.6-cards-r3-02: a hold for the user is lost in the next round.** When a reframe was held because it overturns a recorded decision, and the same reframe comes back in the next review round, a verdict there without `overturns` makes it the judge's to take. Smallest fix: in `_reframe_call`, carry an earlier hold forward with the comparison `repeated_reframe` already uses for rejections.
- [ ] **13.6-cards-r3-03: a verify retry can check the revision before the fix.** A failed row's printed retry holds the old `--range`; run after the fix was reviewed, it checks the old commit, and the gate can accept that result. Smallest fix: `verify/SKILL.md` §3.9 says to rebuild the range from the newly reviewed head and to compare the pin the runner reports with it.
- [ ] **13.6-cards-r3-06: an unattended review pane may ask where nobody looks.** `review/SKILL.md` §5.2 says to ask inline when `DECISION_QUEUE_URL` is unset, but lane panes leave it unset on purpose because the driver posts their cards, so the question can appear twice, once in a pane nobody attends. Smallest fix: choose by who is in the session: `--inline` with the user present, otherwise only the packet.

---

## Closing finished lanes: what the check does not see

Source: review of the closing check (`scripts/close_check.py`, `herdr-ui.py close` and `close-self`), 2026-12-30.
Touches: `scripts/dispatch-log.py`, `scripts/packet.py`, `scripts/herdr-ui.py`, `concurrency/SKILL.md`.

- [ ] [review 13.3-close-r1-03] The terminal version records no driver with a lane, so a driver of `13` counts as the driver of a
      lane of `docs/13`. Record the driver's address in the lane's dispatch record and compare that. (The app does: label `driver`.)
- [ ] [review 13.3-close-r1-06] A packet written with `--outbox` or `PACKET_OUTBOX` to a folder outside the lane's own is not found.
      Have `packet.py` record where it wrote.
- [ ] [review 13.3-close-r1-13] In the terminal version a dispatch log that is missing on another machine reads as "no lanes there"
      when a driver closes itself. Tell a missing log from an empty one in `dispatch-log.py lanes`.
- [ ] [review 13.3-close-r2-04] In the terminal version a short turn that begins and ends before the first idle look goes unseen when a
      driver closes itself: its `revision` is no count of turns. Needs one from Herdr.
- [ ] [review 13.3-close-r2-05] The report check compares the scope's number only, and any committed file of that folder passes.
- [ ] [review 13.3-close-r2-07] The done signal is looked for under the scope's name and number, not under a run named otherwise
      (`/concurrency` `<run>`); `/promote` §3.2.1 closes a helper that writes neither file and needs `--force`.
- [x] [review 13.3-close-r2-08] Where no queue is used, every lane stayed open without `none` in `~/.config/decision-queue/url`.
      Done: no address is no queue, and nothing has to be set up.
- [ ] A machine whose queue address is only in one program's settings, and that never sent a card or took a scope over, looks to another program
      like one without a queue, so an open card there does not keep its lane. Put the address in `~/.config/decision-queue/url` too.
      The same for a lane whose cards went to another queue before `card.py` kept `queues/` (13.4-start-r2-04): only lanes from before that.
- [ ] [review 13.3-close-r2-12] In the terminal version an agent that reports idle while another program is in front counts as idle.
- [ ] One record would settle most of these: the dispatch record of a lane holds its driver's session, repository, scope, run,
      hand-back and outbox, and closing reads only that.
- [x] [review 13.3-close-r1-17] `/concurrency` §8 describes another moment for closing a lane than `herdr` §5. Point it there.
- [ ] [review 13.2-switch-r2-07] A phase's end is recorded between the gate's dry run and Done. If Done then fails, the two-way
      cards of that phase have expired although it is still open. Fix: Done first, and the clock takes later waits.
- [ ] `test_verdict_gate_limits` reads a child's peak memory, which on Linux counts its parent's: it can fail under a large parent.
- [ ] The card contract §7.7 still says the driver hands Alex's words on to a lane; the lane gets a task instead (13.2-switch round 2).
- [ ] [review 13-skills-r2-02] A lane started under a scope's bare number (`13`) is not seen as the lane of a driver who took it over as
      `<repo>/13` where two repositories have a 13. It refuses, so the lane stays open. The dispatch record above settles it.
- [ ] [review 13-skills-r2-04] A lane whose record holds two queue addresses can never be closed by the driver, only by hand. It refuses.
- [ ] [review 13-skills-r2-03] `close --force` looks at the helper's folder first and ends its program after. What the program writes in
      between is in the folder, uncommitted and unsaid. End the program first, then look, then close.
- [ ] [review 13-skills-r2-13] Replacing the map of a driver that ended leaves two maps when the old terminal does not close.

## The production yes of ship.py — found by the last review of scope 13's Task 3.8

Source: plans/13-herdr-cockpit in dev-workbench, artifacts/review-13.3-yes-r3.md and -r4.md
Touches: scripts/ship.py · scripts/prod_yes.py · scripts/card.py · scripts/card-hook.py · scripts/tests/test_ship.py

These hit the **typed** yes as it was before scope 13 too, card or no card. The first four were reproduced on that code, the other two read in it:

- [ ] **13.3-yes-r3-03: a commit somebody pushes onto the run's open `ship/<run>/main` PR goes to production unlisted.** The new head is
      judged for CI and merged; the list's hash does not see it. The likeliest of the four: resolving a conflict by hand on that branch is
      normal work. Smallest fix: right before the merge into the last level, compare the branch's commits with the planned picks (the
      `cherry picked from` lines, merges of the level aside) and STOP naming any other.
- [ ] **13.3-yes-r3-04: two runs waiting at one terminal share its input.** One typed `yes` went to the first run, 8 of 8 times, though
      the second had asked last. Unlikely: it takes two `ship.py run … --to main` in the foreground of one terminal, by a pipe or a script.
      Smallest fix: a non-blocking `flock` on the terminal device for as long as the prompt stands; the second run STOPs.
- [ ] **13.3-yes-r3-01: a level added above `main` in `ship.toml` after a "no" lets `resume` merge into `main` without asking.**
      `main` is then a level like any other. Rare: a ladder change between a "no" and a resume. The run now records its ladder and refuses
      a changed one; still open for a run planned before that. Smallest fix: `resume` refuses a run to production without a recorded `ladder`.
- [ ] **13.3-yes-r3-02: a new run that draws the id of an older one reads that run's journal, and its yes.** Very rare: the same second,
      the same four hex digits and the same list. Smallest fix: create the run folder with `exist_ok=False` and draw again if it exists.
- [ ] **13.3-yes-r4-03: the prompt and the hash name a repo as `ship.toml` does, not by its GitHub name.** Two configs that map one name to
      different repositories ask the same question. Very rare: it takes such a second config, and the same PR number and scope in both.
      (A `resume` after a repo's `slug` changed now refuses.) Smallest fix: print the slug in the prompt and put it in the hash.
- [ ] **The `[after.<level>]` script can change between the yes and its run, and the yes does not see it** (found while building the switch).
      Low: `ship.toml` edited in the 5 to 40 minutes of a run. With the card way on it is in the hash. Smallest fix: do that always.

These need the card, which is off unless `SHIP_PROD_CARD=1`. Close them, and the open ones in the card contract's 13.8, before turning it on:

- [ ] 13.3-yes-r3-05: a "Not now" that arrives in the last reply after Ctrl-C or end of input is not journaled or said. Nothing is released.
- [ ] 13.3-yes-r3-06, r4-01: the queue's address is read anew for each request; if it changes while a run waits, a "Not now" on the old
      queue is not seen and a typed yes counts. Bind the address when the card is raised.
- [ ] 13.3-yes-r3-07, r3-08: a production card's writes share the outbox with all others: one run can send or hold back another's, and an
      undelivered one blocks an unrelated lane's Stop hook. The review's reframe: each production card its own stream, bound to its queue.
- [ ] 13.3-yes-r3-09: the prompt can wait for a disk write of the card's thread before it counts a typed line.
