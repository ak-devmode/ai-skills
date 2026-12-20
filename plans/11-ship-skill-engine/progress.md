# Progress: 11 — /ship: scope-tight promotion engine

## Index record

Script-owned (`plans-index.py`); PLANS-INDEX.md is rendered from it.

<!-- plans-index:begin -->
| # | Status | Folder | Description | Created by |
|---|---|---|---|---|
| 11 | 📝 Draft (2026-12-19) | `11-ship-skill-engine/` | Builds /ship: a deterministic Python engine plus a thin skill that takes a list of scopes and a destination level and promotes exactly those scopes' commits level by level, in producer-to-consumer order, proving every deploy by host image tag. It replaces whole-tip promotion with commit-by-commit picks at every boundary and heals history with a -s ours back-merge, stopping on any hotfix the lower level lacks. Works for any project with a ship.toml (WellMed and PMG at launch), prints one line per step, and retires promote-train.py plus the fleet's auto-promote workflow. | Alex |
| 11.1 | 📝 Draft (2026-12-19) | `11-ship-skill-engine/` | Phase 1 — engine (init/plan/run/resume), ship.toml + local.toml, progress.md PR block for /scope + /plan, prod gate token, /ship skill; dry runs reviewed by Alex. | Alex |
| 11.2 | 📝 Draft (2026-12-19) | `11-ship-skill-engine/` | Phase 2 — live proof: backbone lint-timeout fix to main, a multi-tier Kalpa run, one PMG run; then retire promote-train and flip the /ship N/A rule. | Alex |
| 11.3 | 📝 Draft (2026-12-19) | `11-ship-skill-engine/` | Phase 3 — delete the fleet promote workflow, 13 caller stubs, refactor-pause and the draft-promote CI skip, shipped via /ship. | Alex |
| 11.4 | 📝 Draft (2026-12-19) | `11-ship-skill-engine/` | Phase 4 — per-package Go test cache in the fleet's shared CI (rolling GOCACHE, saved only on protected-branch pushes), piloted on backbone; runs alongside 11.1, lands before 11.2. | Alex |
<!-- plans-index:end -->

## Operating Contract (pinned — survives compaction; re-read on every resume)
1. Scope↔code mismatch = STOP, investigate in-context, report before proceeding.
2. Re-validate each phase's surface against live code before entering it; raise
   gaps in batched blocks, not per-step.
3. Wrap + commit + check in at every phase boundary; progress updates land more
   frequently than boundaries (compaction defense). This file alone must be
   sufficient for a cold context to resume.
4. Prod (`main`) merges in live runs need Alex's explicit confirm per run — never carried.
5. Alex owns the END STATE (no babysitting; smarter than default CI across repos and envs;
   deterministic logic in code, context judgement in skill rules). Implementation choices are
   Claude + codex's to make — decide, record in the Decisions Log, and do not ask him (2026-12-19).
   Still ask on: prod merges, org/ruleset changes, anything that changes the end state.

## Resume Context
**Scope:** ai-skills/plans/11-ship-skill-engine/scope.md
**Last action:** CEO review done (2026-12-19) — scope amended, 11.4 added
**Next action:** supervise lanes 11.1 + 11.4 on homelab2026 (lane-signal watcher); then review panes, fetch-back, 11.1 task 1.6 dry runs
**Open blockers:** None
**Key files changed:** None yet

---

## Decisions Log
- (2026-12-19) Whole-tip promotion reversed: pick listed scopes' PRs at every boundary, commit by commit (`-x`, no squash), `--whole-tip` optional.
- (2026-12-19) Heal history with `merge -s ours` at each boundary; hotfix guard stops on any higher-level commit missing below.
- (2026-12-19) /ship starts at feature→develop; progress.md PR block is the scope→PR source of truth.
- (2026-12-19) Safe mode default (tiers + deploy verify); fast mode skips CI on patches already green on develop.
- (2026-12-19) Flake signatures rerun ≤2×; real failure stops at tier boundary, no rollback, `resume`.
- (2026-12-19) Output one line per step inline; poller in sibling pane / invisible agent.
- (2026-12-19) Config: `<docs-repo>/ship.toml` + `~/.config/ship/local.toml`; `init` heals drift.
- (2026-12-19) Fleet promote workflow, refactor-pause and draft-skip CI rule deleted (11.3). Padma not driven by /ship.
- (2026-12-19) CEO review (HOLD SCOPE) D26–D48: -m 1 picks from develop at every level; -X ours heal + hotfix containment; no CI skipping; per-package Go cache (11.4); TTY prod gate on intent hash; serving-colour + health deploy proof read just before/after CD; chatwoot wrapped; local runner cut. Report: artifacts/ceo-review-11.md.

- (2026-12-20) Skill name = `/promote` (dir `promote/`), not `/ship`: Claude Code reserves `/ship` as a built-in and refuses to load a custom skill of that name ("Not loaded: a custom /ship", seen on homelab2026). Engine stays `scripts/ship.py`. Implementation call under Operating Contract rule 5.

- (2026-12-20) Alex 64 A: no `--admin` anywhere — a review-only bot identity approves /promote's PRs so GitHub enforces checks and up-to-date (supersedes the self-approval `--admin` rule; closes r4-01/04/05).
- (2026-12-20) Alex 65 A: `production-deploy.sh` writes one atomic completion record (tag + sync + epoch) and fails the deploy if the write fails — wellmed-infrastructure lane; /promote gates on it (closes r4-02).
- (2026-12-20) Driver: 11.1 review cap raised past 3 (convergence 35→14→9); fresh review lineage for the rebuilt engine after round 4 (reviewer's recommendation).
- (2026-12-20) Alex 66 A: 11.1 gets one more review round (r6, `9d972f2..HEAD`, the unreviewed r5 fixes) plus a read-only probe on backbone's real history: one fix landed as three unrelated squash PRs, #1148 develop / #1146 staging / #1147 main. Not SHIP → no round 7; the driver brings Alex an engine-surface assessment.
- (2026-12-20) 11.1 r6: DO NOT SHIP (r6-01 approval not pinned to the judged SHA; r6-02 relative PACKET_OUTBOX); backbone probe correct (landed by containment, heal keeps the fix). All findings since r4 sit in `ship.py sources` + approval.
- (2026-12-20) Alex 67 A: the engine stops merging source PRs into develop; the /promote skill runs the driver-merge CLI per OPEN source PR, then hands develop→staging→main to the engine. End state unchanged (one command, starts at branch→develop). `ship.py sources` deleted.
- (2026-12-20) Alex 68 A: develop merges go through driver-merge as today, incl. its narrow `--admin` (self-review only block). 64 A's no-`--admin` now covers the engine's staging/main merges only. Skill name stays `/promote` (Alex confirmed).
- (2026-12-20) Alex 69: /promote invokes the built-in /ship on red source PRs, then merges with driver-merge; steward SKILL.md generated from ship.toml (11.2 Task 2.3b). /ship floor = Claude Code 2.1.333; MBA 2.1.296, box 2.1.332 — Alex upgrades.
- (2026-12-20) 11.1 r7: DO NOT SHIP — r7-01 the cut reverted driver-merge's reviewed redaction (driver's brief error: 'restore pre-11.1'), r7-02 skill passes the primary checkout as --repo. r6-01/02 clear.
- (2026-12-20) Alex 71 A: fix lane restores redaction + fixes --repo; review of only the fix commits, red-then-green on restored tests; no full round 8.
- (2026-12-20) Alex 72: no auto-mode rule changes. Alex runs prod merges himself in a terminal; /promote hands him the one `ship.py run … --to main` line (engine TTY confirm = prod gate). The GitHub App solves branch protection only, not auto-mode prompts.
- (2026-12-20) /verify 11.1 run 1: advisory, 6 blocks — codex judge found prod gate not re-hashed after the yes, and D65 record checked after the image (both fixed b60c6f0/41cb836); inner-merge fixture + 3-repo critical path added; init STOPped on org ruleset types non_fast_forward/deletion (fixed f3f5df8). Branch pushed to origin (Alex OK) so MBA and box share it.
- (2026-12-20) Alex 74 A (re-opens 68 — its premise 'develop has no up-to-date rule' was wrong: every Kalpa develop + pmg-chatwoot develop is strict): no --admin on develop; driver-merge approves through the promote App pinned to the judged SHA, updates the branch, merges without --admin. 68 A superseded.
- (2026-12-20) Alex 75: Kalpa tiers T0 infrastructure · T1 assistant bpjs cashier catalog consultation finance hq lab pharmacy radiology satu-sehat supply-chain · T2 backbone · T3 gateway-go · T4 fe hq-fe (written to kalpa-docs/ship.toml). Live init gaps → lane 11.1-cfix: per-level cd_workflow (fe), empty go_module_prefix disables tier check, multi-module infra.
- (2026-12-20) 11.4: SHIP at review round 4 (0 findings); branch `concurrency/11-11.4` @ `dd54f67` fetched back to the MBA. `/verify 11.4` waits for 11.1 (finish-conditions.md lives on the 11.1 branch).

---

## Progress Log

| Date | Skill/Action | Status | Notes |
|------|--------------|--------|-------|
| 2026-12-20 | /concurrency | In progress | 11.1 (opus, homelab2026/int, herdr worktree concurrency/11-11.1) + 11.4 (sonnet, homelab2026/int, slot a4 concurrency/11-11.4) dispatched; box workspace "11 run", tab "11 lanes" |
| 2026-12-19 | /plan-ceo-review | Done | HOLD SCOPE; 23 decisions; outside voice codex gpt-6.1-sol completed |
| 2026-12-19 | /scope | Done | Scope created — engine + skill (11.1), live proof (11.2), retire fleet promote workflow (11.3) |

---

## Human Steps

| Step | Status | Notes |
|------|--------|-------|
| Review `ship init` output for Kalpa + PMG and the dry-run plans | [ ] Pending | 11.1 exit |
| Confirm each live prod run | [ ] Pending | 11.2 |
| Create the review-only bot identity (GitHub machine user or App) with approve rights on wellmed repos + PMG; token into each machine's keychain | [x] Done 2026-12-20 | GitHub App `kalpa-promote-reviewer` (id 6308190, public, PR write + contents read); installed Kalpa-Health (195115876) + Padma-Medical-Group (195116353), all repos; key: MBA keychain `promote-github-app` (hex on read), homelab `~/.config/promote/app.pem` 600. Approval-counts check rides 11.2's first live PR; fallback = contents write |

---

## Plans

| # | Plan File | Phase | Status | Notes |
|---|-----------|-------|--------|-------|
| 11.1 | 11.1-ship-skill-engine-PLAN.md | Phase 1 — Engine, config, skill | Draft | |
| 11.2 | 11.2-ship-skill-engine-PLAN.md | Phase 2 — Live proof | Draft | |
| 11.3 | 11.3-ship-skill-engine-PLAN.md | Phase 3 — Retire fleet promote workflow | Draft | |
| 11.4 | 11.4-ship-skill-engine-PLAN.md | Phase 4 — Per-package Go test cache | Draft | alongside 11.1; before 11.2 |

---

## Artifacts
(none yet)
