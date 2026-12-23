# Handback 11.2-complete

## 1. What changed
- `operations/production-deploy.sh`: new `write_deploy_complete`, called as the LAST statement
  (after swap, step 7.5 sync, step 11 record/prune), only when not `--rollback`. `SYNC_OUTCOME`
  is set at each step-7.5 branch and defaults to `none` (service with no tenant fan-out, incl.
  backbone: the record is final, `pending` would read as unfinished).
- Failed put: logs ERROR, best-effort `OUTCOME=failed`, returns 1 -> script `exit 1`.
- Rollback / any earlier failure: never reaches it, old record stays.
- `operations/test-deploy-swap.sh`: 5 new cases.

- Correction 1 (deferral): when the sync exits 0, `sync_outcome_from_log` reads the summary line
  `N tenant(s): X converged, Y deferred, Z failed` in `$SYNC_LOG`. 0 deferred + 0 failed ->
  `converged`; Y>0 or no summary line -> `deferred`; Z>0 with exit 0 -> `failed` (my call; not
  converged). `DEPLOY_STATE_SYNC` is unchanged (still `converged` on exit 0).
- Correction 2: no-fan-out services record `"sync": "none"`.

## 2. Parameter written
`/wellmed/<env>/<svc>/DEPLOY_STATE_COMPLETE` (String, `--overwrite`, one put), value
`{"tag": "<IMAGE_STATE_VALUE>", "sync": "<SYNC_OUTCOME>", "epoch": <SWAP_EPOCH>}`
(epoch = same value as DEPLOY_STATE_EPOCH).

## 3. Evidence
- `bash operations/test-deploy-swap.sh`: all cases pass (real `flock`, whole-script dry runs run).
- Red first: against the previous script the harness fails/aborts (no `sync_outcome_from_log`, `pending` where `none` expected).
- New cases: 4 verdict cases (converged/deferred/failed/no summary); whole-script `none` for backbone, `deferred` for a sync service's dry run.
- Cases: one put with the 3 fields; failing put -> rc 1 + OUTCOME=failed; whole-script deploy
  emits exactly one record, rollback emits none.
- shellcheck NOT run: mise shim has no version installed on this machine.

## 4. Notes
- Record is written after "deploy complete" log; a failed put exits 1 after the old container
  is already stopped (traffic is on the new slot) - deliberate, avoids leaving two containers.
- Nothing reaches hosts until develop -> main promotion.

## Review
- Verdict: **SHIP** (round 2 of 2, codex gpt-6.1-sol, effort high, mode full — codex ran both rounds, no fallback).
  Range `origin/develop..HEAD` (9c3271a4..7e3e4b0a). Passes: engine ✓ · domain ✓ (wellmed) · lenses ✓.
- Reports: `~/.herdr/worktrees/ai-skills/concurrency-11-11-2/plans/11-ship-skill-engine/artifacts/review-11.2-r1.md`,
  `…/review-11.2-r2.md`; log `…/artifacts/review-11.2.jsonl`; outcomes accepted (standing policy).
- `11.2-r1-01 rejected` — codex said the digest record needs `@sha256:…`; judge_proof's tag clause is
  `served.endswith("@" + tag)`, so the bare `sha256:…` matches and the `@` prefix would break it (clause evaluated).
  Round 2, given the contract source, returned SHIP with no findings.
- No code changed in review; no `<id> fixed <sha>` lines.
- shellcheck 0.11.0 (direct binary; the mise shim has no version set, which is why `.review-checks`' shellcheck row
  and one etude-send-selected case show ✗): `-S warning` 0 → 0 on both changed files; test-deploy-swap.sh +10 info-only
  notes (subshell pattern). `bash operations/test-deploy-swap.sh` all pass; other `.review-checks` rows ✓.
- Not done here (lane rules): progress.md Artifacts entry, `/verify` rows for 11.2 (gate shows "no final verdict").
- Open note, not a finding: step 7.5 still logs "tenant-schema sync converged" and `DEPLOY_STATE_SYNC=converged` on a
  sync that exited 0 with deferrals; only `_COMPLETE.sync` says `deferred`. Deliberate per §1, but an operator
  reading the log sees "converged".
