# 14 — /hotfix: one-service fix at staging or main, stamped back at once

**Project:** ai-skills  **Branch:** TBD  **Date:** 2026-12-29
**Created by:** Alex
**Scope folder:** ai-skills/plans/14-hotfix-skill/
**Source repo(s):** `~/Projects/ai-skills`, `~/Projects/wellmed/kalpa-docs` (`ship.toml`), `~/Projects/wellmed/wellmed-infrastructure` (footprint workflows, read only)
**Primary repo (worktree):** ai-skills
**Backlog:** none

Split out of scope 11 (§4.5, plan 11.5) on 2026-12-29 so scope 11 could close once the
promotion engine was proven (Alex: "yes sure"). The design below is §4.5 as written there,
unchanged. It builds on scope 11's engine (`scripts/ship.py`: `heal`, `downpick`, `contain`).

## 1. Context

Alex, 2026-12-27/28. Fixes opened straight against staging or main are a main cause of branch
drift, which was the most common reason promotion runs stopped. The team can't be required to use
`/promote`, so the hotfix path has to be as fast as a direct PR and leave the branches in step.

## 2. Design

- A separate skill, `/hotfix`, on scope 11's engine code. It accepts a fix at **staging or main**.
- It tests once, on the exact commit that lands, then merges and proves the deploy.
- **Stamp back at once, same commit:** main → staging → develop, or staging → develop. A staging
  fix reaches production only through a normal promotion.
- A stamp-back conflict goes to an agent; it does not undo the live fix.
- **Limits:** one service, no database change. Anything larger goes through `/promote`.
- **Footprints: land on the trunks, then footprint by hand** (Alex, 2026-12-28). A hotfix a
  footprint customer needs goes to our trunks first, then a person with the operator login deploys
  it to that footprint straight away. The skill prepares the exact by-hand step and never runs it.
  A hotfix no footprint is waiting for rides the existing overnight job. The footprint list is
  config in the private `ship.toml`.
- **No approvals, production included** (Alex, 2026-12-28: "slowing that down with approvals ruins
  the speed element which is the key. its a risk and we know it is"). The person starting it is the
  go-ahead, and the required checks on the exact commit are the only gate. This is an exception to
  Operating Contract 4 for `/hotfix` only; `/promote` still needs its yes. Alex is told afterwards,
  never asked first.
- **Senior developers only** (Alex, 2026-12-28), in the Kalpa environments: the GitHub team is named
  in the private `ship.toml`, and the skill checks membership before doing anything. The release
  branch rules already let that team merge its own PR without a review, so the merge runs under the
  person's own GitHub login. It never uses the promote App's approval, which would let anyone
  through. That same bypass also covers red checks, so the skill must refuse red or missing checks
  itself; GitHub will not.

## 3. Phases

### 3.1 Phase 1 (14.1) — Hotfix skill

One plan: `14.1-hotfix-skill-PLAN.md`. Open design points are its Task 1.1. Proposed finish
conditions wait in `artifacts/finish-rows-p1.jsonl`; `finish-table.py init` writes this scope's
`finish-conditions.md` when 14.1 starts.
