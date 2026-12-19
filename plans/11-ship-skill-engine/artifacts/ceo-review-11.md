# CEO Review — Scope 11 (/ship)

**Date:** 2026-12-19  **Mode:** HOLD SCOPE (Alex, answer 25)  **Depth:** implementation-ready
**Plan reviewed:** `ai-skills/plans/11-ship-skill-engine/scope.md` (amended in place — accepted
decisions only; scope.md stays the design record, status lives in progress.md)

## 1. Decision ledger

| ID | Decision | Status | Answer |
|---|---|---|---|
| D26 | Test-once via a cache in shared CI, not `--admin` merges | approved | 26 B |
| D27 | pmg-chatwoot wrapped: `/ship` calls `promote-chatwoot.sh` | approved | 27 A |
| D28 | Local test runner cut; a level without CI declares `ci = "none"` | approved | 28 |
| D29 | Local pre-run of long tests in fast mode | declined (skip) | 29 |
| D30 | Cache unforgeable by non-CI actors; only tree-pure results | approved | 30 |
| D31 | Cache opt-in per repo, proven on one repo first, own phase | approved | 31 |
| D32 | Run lock visible from every machine | approved | 32 |
| D33 | Idempotent / resumable steps list | approved | 33 |
| D34 | Ruleset reader extracted from driver-merge into a shared lib | approved | 34 |
| D36 | Pick unit = one `cherry-pick -m 1 -x` per develop PR merge commit | approved | 36 |
| D37 | Heal = `merge -X ours` + hotfix containment check; nightly backmerge aligned | approved | 37 |
| D38/D46 | One mechanism per level; picks always from develop | approved | 38, 46 |
| D39/D48 | Cache = per-package Go test cache (rolling GOCACHE, push-only save) | approved | 39, 48 |
| D40 | No CI skipping anywhere (fast mode only removes waits) | approved | 40 |
| D41 | First payload deployable; CD-path awareness (`deploy n/a`) | approved | 41 |
| D42 | Prod confirm on engine TTY; plan hash = intent | approved | 41 "ok on all the rest" |
| D43 | Repairs batch (driver-merge gates, explicit staging gates, phase-3 order, PMG hand config, PR-block fallback, lock shape, prerequisite closure, pane-only poller, Nuxt repos) | approved | 41 "ok on all the rest" |
| D44 | Re-run outside voice after model pin | done | 44 (pin applied) |
| D45 | Deploy proof = serving colour + health, read just before and after CD | approved | 45 + rolling-change note |
| D35 | Staging gate source | superseded by D43 (explicit in ship.toml) | — |

Approval readiness: PASS — every row above cites Alex's numbered answer.

## 2. Pre-review audit (verified)

- All 15 WellMed service repos run CI on PRs to `staging` (each `ci.yml`); memory claim stale.
- Org rulesets only (no classic protection); `staging` requires no status checks (backbone).
- backbone today: 1 commit on `main` not in `staging` (`9257a1bf`), 3 on `staging` not in develop.
- 7 of the last 12 backbone develop PRs contain inner develop merges (#1127: 9 commits, 7 merges).
- `_reusable-nightly-backmerge.yml` exists and was missing from the plan.
- Lint timeout lives in `_reusable-ci.yml:192`; backbone `cd.yml` paths-ignore skips CI/lint edits.
- setup-go `cache: true` keys GOCACHE on go.sum and saves once per key (`_reusable-ci.yml:213-219`);
  Go 1.26 caches `-coverprofile -covermode=atomic` test runs (verified locally, backbone `cmd`).
- pmg-chatwoot: own promotion, CI required for admins, "Never add --admin", cron-window prod deploys.
- `promote-train.py:43` takes the first running container — not the serving colour.

## 3. Sections

| # | Section | Findings |
|---|---|---|
| 1 | Architecture | `--admin` test-once infeasible under rulesets (→ D26/D48); cache forgery surface (→ D30, solved by GitHub cache scoping); cross-machine lock (→ D32) |
| 2 | Error & rescue | resume not idempotent; tip drift; gh account; push hang (→ D33) |
| 3 | Security | cache forgery (High/High → D30/D48); prod token minted by the agent guards accidents only (→ D42) |
| 4 | Data flow / edges | per-commit picks drag riders or lose merge resolutions (→ D36); empty-pick on resume (→ D33) |
| 5 | Code quality | ruleset logic trapped in a 932-line CLI (→ D34) |
| 6 | Tests | fixture repos with bare remotes; gh/aws behind an adapter with recorded fixtures; rows in finish table rev 3 |
| 7 | Performance | no issues: CI dominates; polling far inside API limits |
| 8 | Observability | one line per step + journal + PR block; STOP lines carry reason + resume command |
| 9 | Deployment | fleet-wide CI change risk (→ D31 opt-in); phase-3 deletion order (→ D43); first payload undeployable (→ D41) |
| 10 | Trajectory | reversibility 4/5 (git ops reversible; prod deploy is not); debt: driver-merge extraction (in scope) |
| 11 | Design | SKIPPED (no UI scope) |

## 4. Error & rescue registry

| Codepath | Failure | Rescue | User sees |
|---|---|---|---|
| plan: PR resolve | scope without PR block | fallback search → Alex confirms | prompt |
| plan: prerequisite closure | pick needs unlisted PR / module | STOP | names scope to add |
| run: pick | conflict | STOP, skill diagnoses | line + suggested scope |
| run: lock | held by other host / expired | STOP / break procedure | owner, host, age |
| run: tip moved | branch changed since last read | re-read; intent unchanged → continue; else STOP | line |
| run: CI | known flake signature | rerun ≤2 | rerun line |
| run: CI | real failure / never reports | STOP at tier boundary | line + `resume` |
| run: merge | gh 502 / stuck job | re-read PR state, retry | retry line |
| run: push | hang (1Password agent) | timeout → STOP | hint |
| run: deploy | CD failed / not started / `deferred` | STOP | line |
| run: deploy | serving colour still old / unhealthy | STOP | line (rolled back) |
| run: deploy | path filters exclude change | `deploy n/a` | line |
| run: heal | conflict beyond `-X ours` / hotfix dropped | STOP | names hotfix commit |
| run: prod | no TTY yes / intent changed | refuse main | prompt |

## 5. Failure modes registry

```
  CODEPATH        | FAILURE MODE                 | RESCUED? | TEST? | USER SEES?     | LOGGED?
  ----------------|------------------------------|----------|-------|----------------|--------
  pick            | rider via inner merge        | Y (-m 1) | Y     | n/a            | Y
  heal            | hotfix silently dropped      | Y (check)| Y     | STOP line      | Y
  deploy proof    | new tag present, old serving | Y        | Y     | STOP line      | Y
  CI gate         | staging gate list empty      | Y (expl.)| Y     | init refuses   | Y
  Go cache        | stale green on changed pkg   | Y (Go)   | Y     | n/a            | Y
  lock            | two machines, one level      | Y        | Y     | STOP line      | Y
```
CRITICAL GAPS: 0.

## 6. Diagrams

```
  run state, per repo per level
  pending -> picked -> pr_open -> ci_wait -(flake)-> ci_wait
                                   |                  |
                                   +----> merged <----+
                                            |
                         deploy n/a <-------+-------> cd_wait -> serving+healthy -> healed
                                                         |            |
                                                       STOP         STOP (old colour)
  invalid: healed before merged; merged without gating checks; prod merge without TTY yes
```

```
  deployment sequence (safe mode)
  tier 1 (proto/backbone) -> verify -> tier 2 (services) -> verify -> tier 3 (gateway) -> tier 4 (FE)
  failure at tier N: tiers < N stay (producer-first is compatible); `resume` re-enters at N
```

Stale diagram audit: scope.md §5 updated in place for picks, CI and heal.

## 7. NOT in scope

- Local test runs of any kind (D28; D29 declined — a local pass must never stand in for CI).
- Whole-tree hash cache (replaced by the per-package Go cache, D48).
- Driving Padma; rollback of deployed tiers; a pause flag; cleaning hotfixes by hand-coded logic.

## 8. What already exists / dream-state delta

Reused: `promote-train.py` (absorbed, then deleted), `driver-merge.py` (ruleset lib + develop
gates), `landed_lib.py` (containment), `promote-chatwoot.sh`, setup-go cache (replaced),
nightly backmerge (aligned). Delta: from hand-babysat whole-tip PRs to one command with per-scope
picks, proven deploys and package-level test-once; the remaining gap to the ideal is Nuxt caching.

## 9. Outside voice

Codex (`gpt-6.1-sol`, after pinning `model_frontier_openai`) completed: 7 findings, all folded into
D36, D37, D40, D43, D45, D48. A first codex attempt failed (model not in account catalog); the
native fallback missed the 5-minute window — no credit; its claims were re-verified by hand (§2).

## Implementation Tasks

Carried into the plan stubs (11.1 tasks 1.1–1.5, 11.2 tasks 2.1–2.4, 11.3 tasks 3.1–3.2,
11.4 tasks 4.1–4.2). No separate list.

```
  +====================================================================+
  |            MEGA PLAN REVIEW — COMPLETION SUMMARY                   |
  +====================================================================+
  | Mode selected        | HOLD_SCOPE                                  |
  | System Audit         | 9 verified facts; 4 premises corrected      |
  | Step 0               | HOLD; D26-D28 approved                      |
  | Section 1  (Arch)    | 3 issues found                              |
  | Section 2  (Errors)  | 14 error paths mapped, 0 GAPS after D33     |
  | Section 3  (Security)| 2 issues found, 1 High severity             |
  | Section 4  (Data/UX) | 2 edge cases mapped, 0 unhandled            |
  | Section 5  (Quality) | 1 issue found                               |
  | Section 6  (Tests)   | Diagram produced, 0 gaps                    |
  | Section 7  (Perf)    | 0 issues found                              |
  | Section 8  (Observ)  | 0 gaps found                                |
  | Section 9  (Deploy)  | 3 risks flagged                             |
  | Section 10 (Future)  | Reversibility: 4/5, debt items: 1           |
  | Section 11 (Design)  | SKIPPED (no UI scope)                       |
  +--------------------------------------------------------------------+
  | NOT in scope         | written (5 items)                           |
  | What already exists  | written                                     |
  | Dream state delta    | written                                     |
  | Error/rescue registry| 14 rows, 0 CRITICAL GAPS                    |
  | Failure modes        | 6 total, 0 CRITICAL GAPS                    |
  | TODOS.md updates     | 0 items proposed                            |
  | Scope proposals      | 0 proposed, 0 accepted (HOLD)               |
  | CEO plan             | skipped by mode                             |
  | Outside voice        | codex completed (7 findings)                |
  | Lake Score           | N/A                                         |
  | Diagrams produced    | 2 (state machine, deployment sequence)      |
  | Stale diagrams found | 1 (scope.md §5, updated)                    |
  | Unresolved decisions | 0                                           |
  | Reality rows         | 7/7, 0 unverified                           |
  +====================================================================+
```

## GSTACK REVIEW REPORT

| Review | Trigger | Why | Runs | Status | Findings |
|--------|---------|-----|------|--------|----------|
| CEO Review | `/plan-ceo-review` | Scope & strategy | 1 | CLEAR | mode: HOLD_SCOPE, 0 critical gaps |
| Outside Review | codex exec (gpt-6.1-sol) | Independent 2nd opinion | 1 | completed | 7 findings; 7 resolved; 0 unresolved |
| Eng Review | `/plan-eng-review` | Architecture & tests (required) | 0 | — | — |
| Design Review | `/plan-design-review` | UI/UX gaps | 0 | — | — |
| DX Review | `/plan-devex-review` | Developer experience gaps | 0 | — | — |

- **OUTSIDE COVERAGE:** codex, plan-review, completed, 7 findings (first attempt unavailable: model not in account catalog; native fallback late, no credit).
- **VERDICT:** CEO CLEARED — eng review required.

NO UNRESOLVED DECISIONS
