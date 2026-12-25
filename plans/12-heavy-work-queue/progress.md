# Progress: Heavy work queue

## Index record

Script-owned (`plans-index.py`); PLANS-INDEX.md is rendered from it.

<!-- plans-index:begin -->
| # | Status | Folder | Description | Created by |
|---|---|---|---|---|
| 12 | 📝 Draft (2026-12-25) | `12-heavy-work-queue/` | Adds one command, `heavy`, that runs any big test or build on homelab2026 with the caller's exact files and returns its output and exit code, so the MBA stops slowing down when several agents work at once. Each run gets its own throwaway Postgres and RabbitMQ. When Alex asks, or homelab is full or unreachable, an AWS machine starts after a yes, deletes itself when idle, and stays under a monthly cap kept in private config. `/verify` then runs its checks through the same queue. It starts by fixing the `verdict-gate.py` memory growth that once starved homelab. | Alex |
| 12.1 | 📝 Draft (2026-12-25) | `12-heavy-work-queue/` | Phase 1 — verdict-gate.py stops eating memory: cause, bound and a regression test. | Alex |
| 12.2 | 📝 Draft (2026-12-25) | `12-heavy-work-queue/` | Phase 2 — heavy on homelab: queue, limits, reattach, own database per run, MBA fallback; sessions told to use it, then measured. | Alex |
| 12.3 | 📝 Draft (2026-12-25) | `12-heavy-work-queue/` | Phase 3 — AWS on demand: ask first, delete when idle, monthly cap, settings in private config. | Alex |
| 12.4 | 📝 Draft (2026-12-25) | `12-heavy-work-queue/` | Phase 4 — /verify through the queue, always on a clean copy of the reviewed commit. | Alex |
<!-- plans-index:end -->

## Operating Contract (pinned — survives compaction; re-read on every resume)
1. Scope↔code mismatch = STOP, investigate in-context, report before proceeding.
2. Re-validate each phase's surface against live code before entering it; raise
   gaps in batched blocks, not per-step.
3. Wrap + commit + check in at every phase boundary; progress updates land more
   frequently than boundaries (compaction defense). This file alone must be
   sufficient for a cold context to resume.
4. This repo is public: no AWS account, region, budget, host address or credential in it.
5. AWS writes (roles, machines) need Alex: hand over the command, never work around a refusal.
6. Tests of this tool use throwaway repos and folders, never real project memory or databases
   (2026-12-25: a test move restored notes Alex had deleted).

## Resume Context
**Scope:** ~/Projects/ai-skills/plans/12-heavy-work-queue/scope.md
**Last action:** Engineering review done; finish table revised (2026-12-25)
**Next action:** Alex approves finish table revision 3, then `/plan` 12.1
**Open blockers:** Finish-table approval, revision 3
**Key files changed:** None yet

---

## Decisions Log
- (2026-12-25) One `heavy` command for every caller, because `/verify` is under a tenth of the measured non-Codex work.
- (2026-12-25) Phase 1 is the `verdict-gate.py` fix: homelab must be safe before it takes more.
- (2026-12-25) CEO review, Alex: AWS stays, it is the point of the scope; moved to phase 3, right after the queue.
- (2026-12-25) CEO review, Alex: a throwaway Postgres and RabbitMQ per run, not shared servers.
- (2026-12-25) CEO review, Alex: all queue safeguards added; phase 1 limited to one session.
- (2026-12-25) AWS settings live in dev-workbench; without them the tool never touches AWS.

---

## Progress Log

| Date | Skill/Action | Status | Notes |
|------|--------------|--------|-------|
| 2026-12-25 | /scope | Done | Scope created — four phases, homelab queue then databases then AWS |
| 2026-12-25 | Finish table | Approved | Revision 1, by Alex |
| 2026-12-25 | /plan-ceo-review | Done | 10 findings, all settled; Codex agreed on 8; `artifacts/ceo-review.md` |
| 2026-12-25 | /plan-eng-review | Done | 10 Codex findings accepted; design in `artifacts/design.md`; limits, clean-up and private modules tested on real machines |

---

## Human Steps

| Step | Status | Notes |
|------|--------|-------|
| Approve the finish table | [x] Done | Alex, 2026-12-25, revision 2 |
| Run the one-time AWS setup script | [ ] Pending | Phase 3 start; command handed over then |

---

## Plans
| # | Plan File | Phase | Status | Notes |
|---|-----------|-------|--------|-------|
| 12.1 | 12.1-heavy-work-queue-PLAN.md | Phase 1 — `verdict-gate.py` memory | Draft | |
| 12.2 | 12.2-heavy-work-queue-PLAN.md | Phase 2 — `heavy` on homelab | Draft | |
| 12.3 | 12.3-heavy-work-queue-PLAN.md | Phase 3 — AWS on demand | Draft | |
| 12.4 | 12.4-heavy-work-queue-PLAN.md | Phase 4 — `/verify` through the queue | Draft | |

---

## PR block

Script-owned (`ship.py prblock`): `/plan` adds a row per PR it opens, `/promote` updates the
level cells at each level boundary. Do not hand-edit rows. The level columns must match the
project's ship.toml `ladder`; for a ladder other than develop/staging/main, change the header and
separator before the first row (`/promote` refuses a block missing a ladder level).

<!-- ship:prblock:begin -->
| Repo | PR | Unit | Title | develop | staging | main |
|---|---|---|---|---|---|---|
<!-- ship:prblock:end -->

---

## Artifacts
(none yet)
