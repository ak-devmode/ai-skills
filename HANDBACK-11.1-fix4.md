# HANDBACK 11.1-fix4 — round-3 findings fixed

Branch `concurrency/11-11.1`. Base: `origin/feature/ship-skill`. Fix range: `0c132c0..HEAD`.
Findings: `plans/11-ship-skill-engine/artifacts/review-11.1-r3.md`.

## 1. Path audit

Every remote mutation and every proof input on the engine path, after this round.

| # | Path (finding) | Guard | Test | Ends |
|---|---|---|---|---|
| 1.1 | develop merge (r3-06) | `check_locks()` before `develop_merge` | `test_develop_merge_after_lock_takeover_stops` | refuses |
| 1.2 | build push (r3-06) | `check_locks()` before `g.push` in `build` | `test_build_push_after_lock_takeover_stops` | refuses |
| 1.3 | unit `pr_create` (r3-06) | `check_locks()` before `pr_create` | covered by 1.2 (the push is first) | refuses |
| 1.4 | heal push and heal `pr_create` (r3-06) | `check_locks()` before each | same guard as 1.2 | refuses |
| 1.5 | `update_branch`: head not containing the base (r3-06) | `check_locks()` before the call | same guard | refuses |
| 1.6 | `update_branch` on BEHIND (r3-06) | `check_locks()` before the call | same guard | refuses |
| 1.7 | flaky-check rerun (r3-06) | `check_locks()` before the rerun loop | same guard | refuses |
| 1.8 | merge after the host read (r3-06) | `check_locks()` moved after `baseline` and the base re-read | `test_lock_takeover_during_baseline_stops_before_merge` | refuses |
| 1.9 | `--admin` merge whose base moved during baseline (r3-04) | `fetch`; base not an ancestor of the judged head → `update_branch` and wait again | `test_admin_merge_rechecks_the_base_after_baseline` | refuses (no merge until the head contains the base and CI judges it) |
| 1.10 | `--admin` merge whose base moved inside GitHub's merge (r3-04) | journaled admin merge; `after_merge` checks `M^1` is in `M^2`, else STOP | `test_admin_merge_over_a_base_moved_at_merge_time_stops` | refuses (STOP before proof or the next level) |
| 1.11 | required check not in ship.toml gating (r3-05) | `admin_ok`: required minus gating not empty → STOP | `test_admin_refused_when_a_required_check_is_not_gated` | refuses |
| 1.12 | SYNC/TAG read outside the deploy lock (r3-02) | read on the host under `flock -s` on `deploy_lock`; `judge_proof` needs `sync_locked` | `test_sync_is_read_on_the_host_under_the_deploy_lock`, `test_unlocked_sync_evidence_is_not_proof` | refuses |
| 1.13 | migrating repo without `deploy_state` or `deploy_lock` (r3-02) | `Host.serving` STOP | `test_migrating_repo_without_a_deploy_lock_stops` | refuses |
| 1.14 | deploy lock not acquired within 300 s (r3-02) | script prints `{"flock": false}`; `judge_proof` refuses `flock` | existing `no_flock` proof case | refuses |
| 1.15 | partial upstream inventory (r3-03) | tokenizer errors on a non-`host:port` server, a misplaced server, unbalanced input or an unterminated quote → host prints `{"error"}` → STOP | `Round3Upstreams` | refuses |
| 1.16 | health of the wrong upstream (r3-08) | `health` table: a named upstream with no active server → error | `test_health_table_naming_a_missing_upstream_aborts`, `test_health_per_upstream` | refuses |
| 1.17 | no active server at all (r3-03) | error, never an empty proof | `test_no_active_server_aborts` | refuses |
| 1.18 | develop merge skipping driver-merge's gates (r3-07) | `engine_merge` runs every gate except pane registration | `test_engine_merge_from_an_unregistered_pane_runs_every_other_gate` | refuses (failing checks give EXIT_REFUSED) |
| 1.19 | driver-merge CLI from an unregistered pane (r3-07 guard) | unchanged | `test_merge_cli_still_refuses_an_unregistered_pane` | refuses |

## 2. Decisions (delegated implementation choices)

### 2.1 r3-02 — bind SYNC/TAG to the deploy

production-deploy.sh takes `/var/lock/wellmed-deploy-<svc>.lock` exclusively, with a 300 s wait, for its whole run: SYNC set to pending, TAG written, final SYNC. Then it takes the nginx-edit lock. The host read now takes that service lock shared (`flock -s -w 300`), then nginx-edit: the same order, so it cannot deadlock. It reads SYNC and TAG in one `get-parameters` call inside the lock, so it never sees a half-written pair. The deploy script does not change.

The new config keys are `repos.<name>.deploy_lock` and an optional `deploy.region`. A migrating repo must set `deploy_lock`.

### 2.2 r3-04 — re-check the base rather than adopt the reframe

The judge accepted the reframe verdict in the ledger (drop `--admin`, use a review-only promotion identity). It overturns D40, so it is Alex's call; this lane did not adopt it.

This round's fix:
- Before an `--admin` merge, the engine re-reads the base and updates or re-waits if it moved.
- After the merge, `M^1 ∈ M^2` must hold, or the engine STOPs.

A narrow window remains between the re-read and GitHub's merge. The post-merge check catches it but cannot undo the merge: the STOP tells the operator to check the level by hand. Only the reframe closes that window. That is the open product decision.

### 2.3 r3-07 — driver-merge's gates as a library

`driver-merge.engine_merge()` runs `gate()` with the driver row supplied as `engine: <authority>`. The authority is the engine's `refs/ship/lock` run, which Alex launched through /promote. Every other gate still runs: checks, review, base and the rest.

/promote's pane is not registered, and the CLI's registration refusal is unchanged. No CLI flag reaches the bypass.

### 2.4 r3-06 — guard placement

`check_locks()` runs immediately before each mutation, not once per drive. The pre-merge check moved after `baseline`, because that host read can take minutes.

## 3. Red → green

Red at `e86ac92` (tests only):

```
26 failed, 133 passed, 230 subtests passed in 33.04s
  Round3 x9, Round3Proof x4, Round3Upstreams x6 (+5 subtests),
  DriverMergeTest engine_merge + first_err
```

Green at `4a084f7`:

```
152 passed, 235 subtests passed in 33.96s
```

Five earlier tests changed with the contract:
- `ports_of` and the local `Host.sync` tests were removed; `Round3Upstreams` and `Round3Proof` supersede them.
- Three proof fixtures gained `sync_locked`.

## 4. Dispositions

- 11.1-r3-01 fixed 0d45306
- 11.1-r3-02 fixed 532d0c4
- 11.1-r3-03 fixed 532d0c4
- 11.1-r3-04 fixed ef17c57
- 11.1-r3-05 fixed ef17c57
- 11.1-r3-06 fixed ef17c57 (develop-merge guard in 344e494)
- 11.1-r3-07 fixed 344e494
- 11.1-r3-08 fixed 532d0c4
- 11.1-r3-09 fixed 4a084f7

## 5. Re-review

### 5.1 Round 4 — DO NOT SHIP (codex gpt-6.1-sol, full mode; codex ran, no fallback)

The artifact is `plans/11-ship-skill-engine/artifacts/review-11.1-r4.md` (committed in 4ea0810). It found 6 blocking and 2 should-fix.

The /review session appended an artifact line to `progress.md`. The driver owns that file, so I reverted the line. Add it back yourself:

```
- artifacts/review-11.1-r4.md — 11.1 codex review round 4 (0c132c0..fa3a0ce): DO NOT SHIP, 6 blocking + 2 should-fix; [CONVERGENCE] ship.py + ship_lib.py, 7 [CASCADE], [CHAIN] r4-02→r1-12; same reframe (drop --admin, review-only identity) accepted again by the judge, overturns D40 — Alex's call
```

Fixed in this lane: r4-03 and r4-06, in 0b958c7.
- Red: `test_include_directives_are_refused` failed 3 subtests, and `test_malformed_credentialed_origin_is_not_echoed` failed with "'s3cretpw' unexpectedly found".
- Green: `155 passed, 238 subtests passed`.
- r4-03 decision: an `include` inside an `upstream` block is always refused. An `include` elsewhere is allowed only when `health` is a table that names the upstreams, because nginx refuses a duplicate upstream name. A blanket refusal would make every legacy nginx.conf unreadable, since each one includes mime.types.

Dispositions:
- 11.1-r4-03 fixed 0b958c7
- 11.1-r4-06 fixed 0b958c7

Parked for Alex (a one-way door):
- r4-01: the reframe versus --admin. Taking the reframe overturns D40.
- r4-02: either a completion record in production-deploy.sh (another repo), or cut the migration-success claim.
- r4-04 and r4-05: decided together with the reframe.
- Whether to start a fresh review lineage.
- r4-07 and r4-08 (should-fix) carry to the rebuild.

Round 5 was not run. Every remaining blocking finding depends on the parked decision.

## 6. Rebuild after packet pkc2a64d0a4f79 (Alex 2026-12-20: option 1)

### 6.1 Decisions received

- **D64-A.** A review-only bot identity approves /promote's PRs; there is no `--admin` at all, and GitHub enforces checks and up-to-date.
  - Build the engine against a configurable reviewer identity. The token comes from the machine's env or keychain and is never printed.
  - STOP cleanly when the identity is not configured.
  - The bot account itself is a human setup step that the driver tracks.
- **D65-A.** production-deploy.sh writes one atomic completion record (tag + sync + epoch) and fails the deploy if that write fails. That change belongs to the wellmed-infrastructure lane.
  - Here: gate on that record, and STOP when it is absent.
- Start a fresh review lineage, and carry r4-07 and r4-08 into it.

### 6.2 Rebuild plan (this lane; one checkbox per commit)

- [ ] **Remove `--admin` from the engine.**
  - Delete `Engine.admin_ok`, the `admin_merges` journal and replay, and the post-merge `M^1 ∈ M^2` check.
  - Remove `GitHub.merge`'s `admin` parameter.
  - The merge keeps `--match-head-commit`, and GitHub's strict freshness now refuses a stale head.
- [ ] **Reviewer identity.**
  - New config `[reviewer]`: either `token_env`, or `token_cmd` (a keychain read).
  - Before the merge, when `reviewDecision` is `REVIEW_REQUIRED`, run `gh pr review --approve` with `GH_TOKEN` set to the bot token. The token goes in the child env only; it is redacted and never echoed.
  - Missing config or an empty token: STOP with "configure [reviewer] (bot account: a human setup step)".
  - An approval rejected because it came from the PR author: STOP.
- [ ] **r4-05.** `engine_merge` drops the forced driver row.
  - The engine's develop merge runs the normal `cond_driver` with `--driver`, so /promote's pane must hold an open driver registration (`dispatch-log.py --status driver`).
  - Without one, STOP: "register this pane as driver".
  - The engine path never adds `--admin`: it passes `no_admin`, and BLOCKED on a review refuses.
  - The driver-merge CLI's own `--admin` predates 11.1 and is left unchanged; that is outside this unit.
- [ ] **r4-04.** `engine_merge` takes a `before_merge` callback. `gate` calls it immediately before `gh pr merge`, and the engine passes `check_locks`.
- [ ] **D65.** Replace the locked SYNC/TAG read with the completion record `<deploy_state>_COMPLETE` = JSON `{tag, sync, epoch}`, read on the host in one `get-parameter` call.
  - `judge_proof` for a migrating repo requires: the record is present, `sync == "converged"`, and `tag` is the served image.
  - An absent or unparseable record is a STOP, not a retry.
  - Drop `deploy_lock` and its 300 s shared flock. That also removes r4-07: there is no wait longer than the poll budget.
- [ ] **r4-08.** The source merge evaluates the run's worktree, not the configured primary checkout.
- [ ] Update the README config table, then run the full suite red to green.
- [ ] **Fresh lineage.** `/review --full` over the rebuild range, in a new helper pane.
