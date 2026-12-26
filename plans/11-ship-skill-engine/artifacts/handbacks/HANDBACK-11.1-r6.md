# HANDBACK 11.1-r6 — round 6 (last): DO NOT SHIP (2 blocking); probe correct, tests green

Range reviewed: `9d972f2..7e26b10` (e927bbc's r5 fixes + the hand-back doc). Nothing was fixed in this round; the brief forbids it.

## 1. Evidence

### 1.1 Real-history probe — correct on both questions

The probe ran against `~/Projects/wellmed/wellmed-backbone` using this branch's `landed_lib` and `ship.py`. It was read-only and never pushed.

- Script: `~/.cache/concurrency/11/probe-r6.py`
- Output: `~/.cache/concurrency/11/probe-r6.out`

The history it probed: one fix squash-merged three times, with no `-x` provenance.

| Branch  | Commit   | PR    |
|---------|----------|-------|
| develop | 7af9b13a | #1148 |
| staging | f4f9d79e | #1146 |
| main    | 1fb2535f | #1147 |

All three are the current branch tips.

- **Already-landed check.** `landed_state(#1148)` returns `landed` (57 edits kept, 0 lost) on both `origin/staging` and `origin/main`. There is no partial STOP. **Correct.**
- **Heal.** The probe emulated `Engine.heal`'s local steps on a temp worktree at `~/.cache/concurrency/11/heal-probe` (now removed): `merge -X ours` followed by `contain()`, for main → staging, then the healed staging → develop.
  - `contain()` passed on both edges.
  - All three fix commits show 57 kept and 0 lost in each result tree.
  - `internal/domain/pharmacyroom/` is identical to `origin/main`.
  - **Correct.**
- **Caveat.** The PR, push and `drive` parts of `Engine.heal` were not run; the brief allows local git only.

### 1.2 Tests

All four files: 175 passed, 251 subtests. Green.

### 1.3 Review

- Artifact: `plans/11-ship-skill-engine/artifacts/review-11.1-r6.md`, committed in a9f6c13.
- Ran in helper pane `w5B:pF` (`claude-int`, `AI_SKILLS_REVIEW_MODE=full`).
- **Codex ran as the gate** (gpt-6.1-sol, full mode, high effort). There was no fallback.
- **Degraded coverage.** The independent specialist subreviews did not run, and codex's sandbox could not run the test suite. The review's own "did not cover" section says so.
- The r5-03, r5-04 and r5-05 fixes were checked and are clear.

## 2. Open findings

- **11.1-r6-01 (blocking; reopens r5-01, which reopened r4-05).** The approval is not pinned to the SHA that was judged.
  - `GitHub.approve(slug, n, token)` takes no SHA. A push that lands during `reviewer_token()` or `check_locks()` gets the newer, unchecked head approved.
  - `Engine.approve` has the same gap.
- **11.1-r6-02 (blocking; reopens r5-02).** A relative `PACKET_OUTBOX` set by the caller is forwarded verbatim.
  - `packet.py` resolves it inside the disposable worktree.
  - The forced cleanup then deletes the only queued copy of packets and merged events.

## 3. Judgment — the engine's surface

### 3.1 Where the findings keep coming from (r1–r6, 73 findings)

The areas are a keyword classification of `review-11.1.jsonl` plus r6. Treat the counts as approximate.

| Area                                                                  | Findings by round                                   | Trend                                             |
|-----------------------------------------------------------------------|-----------------------------------------------------|---------------------------------------------------|
| Source merges via the driver-merge library (`ship.py sources`, `engine_precheck` / `engine_merge`, outbox forwarding, the sources lock) | r1 3, r3 2, r4 4, r5 4, r6 1                        | **Never converged**                               |
| Approval identity (`--admin`, then the reviewer App, then approval pinning) | r1 3, r2 1, r3 2, r4 1, r5 1, r6 1                  | **Never converged**                               |
| Deploy proof (host / SSM / D65)                                       | 16 total, 1 in r4                                   | Quiet since D65 cut the locked read and the flock |
| Lock                                                                  | 10 total                                            | Quiet since r4                                    |
| Heal / containment                                                    | 8 total                                             | Quiet since r2                                    |
| Landed / pick / plan                                                  | 4 total                                             | Quiet since r2                                    |
| CI                                                                    | 5 total                                             | Quiet since r2                                    |

- The promotion core is stable: landed, pick, heal and CI. The real-history probe confirms heal and landed.
- Every finding since r4 sits in two areas: source merges and approval.
- r6-01 is the third link in one chain (r4-05 → r5-01 → r6-01). Each fix added surface (a precheck, env forwarding, a lock), and the next round found the seam that surface created.

### 3.2 What to cut or defer without changing the end state

The end state stays the same: scope PRs promoted develop → staging → main, with deploy proof and hotfixes preserved.

- **Cut `ship.py sources` entirely.** Merging the source PRs into develop is not promotion. The driver already does it with the driver-merge CLI, as /plan does for each unit.
  - The engine keeps its current check: STOP if a row's PR is still OPEN. Only the hint changes, to "merge it with driver-merge first".
  - This deletes `engine_precheck`, `engine_merge`'s library contract, the `before_merge` callback plumbing, `PACKET_OUTBOX` forwarding, the head-pinned disposable worktree and the sources lock.
  - **r6-02 disappears with it**, as does the r6-01 path through `sources`.
  - Cost: the driver runs driver-merge for each PR before `/promote`, which it does today anyway.
- **Keep the App approval for promotion PRs, pinned to the judged head.** These are the PRs the engine opens itself. `approve(slug, n, token, sha)` posts the review with `commit_id=sha` and refuses if the head has moved. That is a contained change of about 10 lines, and it closes what remains of r6-01.
- **Defer** live App auth and approval counting, and the D65 producer interop, to the first real run. Neither can be proven in review; only a live run proves them.

## 4. Decisions for Alex

- [ ] Take the cut in §3.2: drop `ship.py sources`, so source PRs merge through the driver-merge CLI first. Then a fix round handles only `approve(..., sha)` with `commit_id`. Expect a round 7 of about 1 commit, on a smaller surface.
- [ ] Or keep `sources` and fix r6-01/r6-02 as the review describes. This chain has reopened twice.
- [ ] Still open from round 5: `production-deploy.sh` must write `<deploy_state>_COMPLETE` (infra lane).
