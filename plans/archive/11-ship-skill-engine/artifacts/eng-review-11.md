# Eng Review — Scope 11 (/ship)

**Date:** 2026-12-19  **Target:** `ai-skills/plans/11-ship-skill-engine/scope.md` (named by Alex)
**Inputs:** CEO review `artifacts/ceo-review-11.md` (D26–D48 binding)
**Scope Challenge result:** scope accepted as-is; smaller arrangement chosen (D50).

## 1. Decision ledger

| ID | Decision | Answer |
|---|---|---|
| D50 | Files: `ship.py`, `ship_lib.py`, `rules_lib.py`, `tests/test_ship.py` (repo convention) | 50 B |
| D51 | Engine = reconcile loop (observe → decide → act), journal is a log | 51 B |
| D52 | Design rules: tiers validated vs go.mod; gates ≥ rulesets; PR block owned by one module; `-m 1 -x --no-commit` pick; Go cache key/save rules; nginx + health proof; lock ref | 52 all |
| D53 | Already-landed = `-x` provenance, else full containment; partial STOPs | "all as recommended" |
| D54 | Hotfix preservation checked strictly on the heal's result tree | same |
| D55 | Done = every downward edge healed top-down, each heal deploy proven | same |
| D56 | Staging/main rulesets require up-to-date branches; `/ship` updates + re-waits | same (56 A) |
| D57 | Push CI on staging/main as cache writers; 11.4 does not gate 11.2 | same |
| D58 | Deploy proof under the nginx-edit flock, loaded upstream, every upstream, SYNC ok | same (58 A) |
| D59 | Parentless lock commits, expected-OID release, manual takeover, lock per touched repo | same |
| D60 | Extra real-git and crash/race tests; live proofs before first prod run | same |

Also recorded (factual requirement of D36/D37, no new choice): repos allow squash merges, so the
engine always merges promotion and heal PRs with a merge commit.

Delegation (Alex, 2026-12-19): implementation choices belong to Claude + codex from here;
recorded as progress.md Operating Contract rule 5.

Approval readiness: PASS — every row cites Alex's answer.

## 2. Findings by section

**Architecture**
- [CRITICAL] (9/10) `landed_lib.py:244` — `arrival()` accepts a majority of edits; skipping a pick on it can drop changes → D53.
- [CRITICAL] (9/10) `landed_lib.py:252` — after a merge the hotfix is an ancestor; `arrival()` returns None → D54.
- [CRITICAL] (8/10) heal order leaves main hotfixes short of develop; heal deploys unproven → D55.
- [CRITICAL] (8/10) base can move between last check and merge → D56.
- [CRITICAL] (9/10) `production-deploy.sh:1285-1296` — deploy reports success on failed tenant sync → D58.
- [CRITICAL] (8/10) nginx upstream files written before reload (`production-deploy.sh:1150-1160`); gateway has two upstreams → D58.
- [INFORMATIONAL] (8/10) lock creation not exclusive under fast-forward; nightly token is repo-scoped → D59.
- Design-twice: step executor vs reconcile loop → reconcile loop (D51), matching `footprint-promote.sh`.
- Red flags: hand-synced tiers (fixed: validated vs go.mod); PR-block format in two places (fixed: one owner).

**Code quality**
- [INFORMATIONAL] (9/10) ruleset reader trapped in `driver-merge.py:350-399` → `rules_lib.py` (D34/D50); `test_driver_merge.py` stays green.

**Tests** — test plan `artifacts/eng-review-test-plan.md` (also in gstack project dir). Pyramid:
real-git unit/integration fixtures for all git mechanics; faked gh/aws/host adapters for API
flows; two live proofs (cache per level, staging serving routing) before the first prod run.
Tests to retire: `test_promote_train.py` (11.2).

**Performance**
- [INFORMATIONAL] (7/10) each protected-branch push uploads a GOCACHE entry; measure on backbone; 10 GB per-repo cache cap with LRU eviction.
- [INFORMATIONAL] (8/10) `_reusable-ci.yml:207-219` — setup-go saves once per go.sum key, so test results never persist today.
- gh polling well inside API limits.

## 3. Failure modes

```
  CODEPATH        | FAILURE MODE                         | RESCUED? | TEST? | USER SEES? | LOGGED?
  ----------------|--------------------------------------|----------|-------|------------|--------
  landed check    | partial arrival treated as landed    | Y (D53)  | Y     | STOP line  | Y
  heal            | hotfix dropped by -X ours            | Y (D54)  | Y     | STOP line  | Y
  heal            | ladder not converged                 | Y (D55)  | Y     | run not done | Y
  merge           | base moved after CI                  | Y (D56)  | Y     | update line | Y
  deploy proof    | old colour serving / sync failed     | Y (D58)  | Y     | STOP line  | Y
  lock            | concurrent create / stale owner      | Y (D59)  | Y     | STOP line  | Y
  Go cache        | no writer for staging/main scope     | Y (D57)  | live  | n/a        | Y
```
CRITICAL GAPS: 0.

## 4. Worktree parallelization

11.1 (ai-skills) and 11.4 (wellmed-infrastructure) touch disjoint repos — two lanes. 11.2 needs
11.1 done; 11.3 needs 11.2. 11.4 no longer gates 11.2.

```
  lane A: 11.1 engine (ai-skills) --------> 11.2 live proof --> 11.3 retire workflow
  lane B: 11.4 Go cache (infra) ----------> (proven per level; independent)
```

## 5. NOT in scope

Build-SHA interceptor in go-sdk (TO-DO, D58); merge queue (56 B not chosen); automatic lock
takeover (v1 manual, D59); everything already listed in scope.md §9.

## 6. Outside voice

codex `gpt-6.1-sol`, eng phase, completed: 9 findings, all resolved (D53–D60).

```
  +====================================================================+
  |            ENG REVIEW — COMPLETION SUMMARY                         |
  +====================================================================+
  | Scope challenge      | accepted as-is; smaller arrangement (D50)   |
  | Architecture         | 7 findings, all resolved                    |
  | Code quality         | 1 finding, resolved                         |
  | Tests                | test plan written; 0 gaps                   |
  | Performance          | 2 informational                             |
  | Failure modes        | 7 rows, 0 CRITICAL GAPS                     |
  | Outside voice        | codex completed (9 findings)                |
  | Unresolved decisions | 0                                           |
  +====================================================================+
```

## GSTACK REVIEW REPORT

| Review | Trigger | Why | Runs | Status | Findings |
|--------|---------|-----|------|--------|----------|
| CEO Review | `/plan-ceo-review` | Scope & strategy | 1 | CLEAR | mode: HOLD_SCOPE, 0 critical gaps |
| Outside Review | codex exec (gpt-6.1-sol) | Independent 2nd opinion | 2 | completed | 16 findings; 16 resolved; 0 unresolved |
| Eng Review | `/plan-eng-review` | Architecture & tests (required) | 1 | CLEAR | 10 issues, 0 critical gaps |
| Design Review | `/plan-design-review` | UI/UX gaps | 0 | — | — |
| DX Review | `/plan-devex-review` | Developer experience gaps | 0 | — | — |

- **OUTSIDE COVERAGE:** codex, plan-review (CEO + eng), completed.
- **VERDICT:** CEO + ENG CLEARED — ready to implement.

NO UNRESOLVED DECISIONS
