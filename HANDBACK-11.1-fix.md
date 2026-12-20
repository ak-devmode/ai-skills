# HANDBACK — 11.1-fix (fix-until-SHIP, branch concurrency/11-11.1)

**Header.** Round-1 review (`11.1-r1`) was DEGRADED: codex timed out, Claude fallback. The re-review
status is in §5.

## 1. Path audit — every read of gating data, and what it does when the read fails

Rule: an unreadable or tri-state value is never read as "no" / "absent" / "passed". Every row ends in
STOP, either at once or when the wait deadline (`max_wait_minutes`) runs out. "was" = before this fix.

| # | Data | Path(s) that read it | Decode | On IO/decode failure | On a bad value |
|---|---|---|---|---|---|
| 1 | Branch lock (GitHub) | `make_plan` | `rules_lib.branch_locked` → True/False/None | None → **STOP** "lock state unreadable" (was: falsy → treated as unlocked, r1-01) | True → **STOP** |
| 2 | Ruleset-required checks | `validate` (plan, run, and now resume) | `rules_lib.required_contexts` → (list\|None, why) | None → **STOP** | Unmodelled check entry → None → **STOP** (was: dropped silently, r1-13); gating shorter than required → **STOP** |
| 3 | Branch protection | `admin_ok` | `rules_lib.protection` | req None → **STOP**, no `--admin` | Anything outside the modelled shape → **STOP** |
| 4 | PR edits vs target | `landed_state` (plan pick list, `todo`, `build`) | `landed_lib.kept_edits` → (kept, lost) \| None | None (git failed) → **STOP** (was: "absent", r1-06) | Partial → **STOP**; nothing to prove → "absent" → pick → empty pick emits `n/a` (r1-26) |
| 5 | Hotfix edits vs heal result | `contain` → `_check` (three `kept_edits` calls) | as #4 | Any None → **STOP** (was: `or set()` → passed, r1-06) | Lost edit → **STOP** "heal would drop hotfix" |
| 6 | What edits count | `kept_edits` | every non-blank line + file-mode change | `_modes`/`_mode_at` git failure → None → **STOP** | Short or punctuation lines (`}`, `9,`) and mode flips now count (was: ≥4 alphanumerics only, r1-07) |
| 7 | A merge's own resolution | `contain` | `git merge-tree --write-tree` | rc > 1 or no tree (git < 2.38) → **STOP** (was: skipped, r1-06) | rc 1 (conflict) → judged against the conflicted tree, so the whole resolution must be preserved |
| 8 | `-x` pick trailer | `contain` | `PICKED` regex | — | Skipped only when the source is on the first ladder level; any other trailer is checked (r1-29) |
| 9 | CD workflow text | `deploys` (baseline, after_merge) | `git show <ref>:<wf>` | Configured but unreadable → **STOP** (was: "no deploy", r1-10) | — |
| 10 | CD push filters | `deploys` → `cd_filters` | Reads `on: push`, `[push]`, list/block/flow map, comments, empty `push:` | Unparseable push trigger → **STOP** (was: None → "no deploy", r1-10) | No push trigger → no deploy (a true value, not a failure) |
| 11 | CD run state | `after_merge` | `gh.cd_run` | gh error → **STOP**; None/pending → wait → **STOP** at deadline | failure → **STOP** |
| 12 | Serving state (host) | `baseline`, `after_merge` | `Host.serving` → JSON dict | SSM error, no JSON, or not a dict → **STOP** (was: `None.get` crash, r1-34) | Not under flock → wait → **STOP** |
| 13 | nginx worker start | `HOST_PY.proc_start`, `serving_since` | `/proc/<pid>/stat` field 22 + btime (was: inode mtime, r1-03) | Missing stat → worker skipped; none live → None → mid-swap → wait → **STOP** | Draining workers ignored (r1-08) |
| 14 | Upstream ports and images | `HOST_PY.ports_of`, `images_on` | Comments, `down` and `backup` skipped; exact host port (was: substring, r1-11) | conf glob empty → no upstream → wait → **STOP** | 0 or >1 images, or wrong tag → `image` → wait → **STOP**. A later tag that descends from the merge counts as superseded |
| 15 | Deploy proof gaps | `after_merge` | `judge_proof` → (ok, why, code) | — | flock / mid-swap / image / unhealthy / sync / none all wait, then **STOP** (was: only mid-swap waited, r1-09) |
| 16 | DEPLOY_STATE SYNC | `Host.sync` → `judge_proof` | `[Value, LastModifiedDate]` JSON | aws or JSON error → (None, None) → wait → **STOP** | ok but older than the merge commit → wait → **STOP** (was: stale ok accepted, r1-12) |
| 17 | Remote lock ref | `check_locks`, `make_plan`, `lock_take`, unlock | `lock_read` | ls-remote/fetch error → **STOP** (Git.run); body not JSON → holder "?" → **STOP** as held | Held by someone else → **STOP** |
| 18 | Lock release | `Engine.run`, `unlock` | push `--force-with-lease` | False → **STOP** (was: DONE, r1-14); unlock exits 1 (was: 0, r1-15) | Unknown repo → **STOP** (was: KeyError) |
| 19 | One engine per run | `Engine.run` | `flock runs/<run>/.lock` | Held → **STOP** (was: second resume adopted the lock, r1-18) | — |
| 20 | PR block | `scope_rows`, `prblock_cmd`, `publish` | `prblock_parse` | Missing file → **STOP**, nothing created (r1-21); malformed block → ValueError → **STOP** exit 1 (was: traceback, r1-22) | No block → **STOP** with candidates; separator width mismatch → **STOP** (r1-33); ladder level missing → **STOP** before anything moves (r1-24) |
| 21 | gh checks | `ci`, `pr_checks_green` | `gh pr checks --json` | gh error → **STOP**; "no checks" → [] → gating check absent → wait → **STOP** | non-green → rerun only on a flake signature, otherwise **STOP**; `[]` in `pr_checks_green` → False → **STOP** |
| 22 | Failed log / rerun | `ci` | `failed_log`, `rerun` | log error → "" → no flake → **STOP**; rerun error → **STOP** (was: journaled "rerun ok", r1-30) | — |
| 23 | Merge state | `drive` | `mergeStateStatus` | UNKNOWN → wait → **STOP** (was: admin_ok STOP, r1-16); BEHIND → update → wait → **STOP** (was: no deadline, r1-17) | Not mergeable → admin_ok → **STOP** unless modelled |
| 24 | Merged head | `drive` → `gh.merge` | `--match-head-commit <CI-judged head>` | Refused because head moved → re-judge CI on the new head (r1-05) | Not merged → **STOP** |
| 25 | gh login / TTY | `preflight`, `prod_gate` | `gh api user`, `/dev/tty` | None → **STOP** | Wrong account or "no" → **STOP**; no file can stand in for the TTY yes (was: prod-token file, r1-28) |
| 26 | Scripted repo | `scripted` | script rc | rc ≠ 0 → **STOP** | prod level → `prod_gate` + `check_locks` first (was: neither, r1-02) |

Residual (accepted): SYNC is read by a separate `aws ssm get-parameter` call, not under the nginx flock.
The date check (#16) ties it to this merge, so a stale value cannot pass.

## 2. Decisions made (delegated implementation choices)

- `kept_edits` sentinels: None = git failed (STOP). `(set(), set())` = nothing to prove.
- merge-tree rc 1 means the parents conflict: the merge's whole resolution is owed, so it is judged
  against the conflicted tree. git ≥ 2.38 is now a stated requirement (STOP table).
- Deploy-proof gaps all wait until the deadline. A host serving a later descendant tag counts as
  proven ("superseded"); any other tag is a rollback → STOP.
- The prod yes lives in the engine process only. A `resume` asks again; that is safer than a file
  any same-user process could write.
- A second engine on one run is refused by flock (same host). Cross-host adoption still keys on run
  and host (unchanged).
- Credential redaction is in `Stop.__init__` and in `journal`, so every STOP text and journal line
  is covered. The run dir is 0700.
- `validate` skips levels a repo lacks. Before, a repo without a `main` level failed validation as
  "CI level with an empty gating list".
- PR block writes run under a lock in `$SHIP_HOME/locks` and replace the file atomically.
  `prblock` exit codes: 0 done, 1 STOP, 2 usage.

## 3. Red → green (new tests run on b59c595, then on the fix)

### 3.1 Group A — fail-closed reads (commit faee9ae)

Red (b59c595 + new tests):

```
FAILED test_ship.py::Contain::test_contain_excludes_x_picks_and_passes_a_kept_hotfix
FAILED test_ship.py::FailClosed::test_cd_filters_read_every_push_shape
FAILED test_ship.py::FailClosed::test_kept_edits_failure_stops_containment_and_landed
FAILED test_ship.py::FailClosed::test_merge_tree_failure_stops_containment
FAILED test_ship.py::FailClosed::test_missing_cd_workflow_file_stops
FAILED test_ship.py::FailClosed::test_no_serving_read_after_cd_waits_then_stops
FAILED test_ship.py::FailClosed::test_prod_gate_covers_a_scripted_repo
FAILED test_ship.py::FailClosed::test_required_contexts_refuses_an_unmodelled_entry
FAILED test_ship.py::FailClosed::test_short_line_hotfix_dropped_by_heal_stops
FAILED test_ship.py::FailClosed::test_stale_sync_is_not_proof
FAILED test_ship.py::FailClosed::test_superseded_deploy_is_not_a_rollback
FAILED test_ship.py::FailClosed::test_unhealthy_during_boot_waits_then_proves
FAILED test_ship.py::FailClosed::test_unreadable_branch_lock_stops_the_plan
FAILED test_ship.py::HostRead::test_draining_workers_are_ignored
FAILED test_ship.py::HostRead::test_images_match_the_exact_host_port
FAILED test_ship.py::HostRead::test_ports_skip_comments_down_and_backup
FAILED test_ship.py::HostRead::test_process_start_is_stat_starttime_not_proc_mtime
FAILED test_landed_lib_kept.py::KeptEdits::test_blank_only_change_is_empty_not_none
FAILED test_landed_lib_kept.py::KeptEdits::test_mode_only_change_is_an_edit
FAILED test_landed_lib_kept.py::KeptEdits::test_short_and_punctuation_lines_are_edits
20 failed, 1 passed, 51 deselected in 2.02s
```

`Contain::test_contain_excludes_x_picks…` fails on red only because `contain()` gained its
`first` argument. It is listed because the test was changed with the r1-29 fix.

Green:

```
21 passed, 51 deselected in 1.77s
```

### 3.2 Group B — engine robustness (commits 742e694, 5dc0c26)

Red (b59c595 + new tests):

```
__________________ Robust.test_failed_lock_release_is_a_stop ___________________
self = <test_ship.Robust testMethod=test_failed_lock_release_is_a_stop>
    def test_failed_lock_release_is_a_stop(self):  # r1-14
______________________ Robust.test_failed_rerun_is_a_stop ______________________
self = <test_ship.Robust testMethod=test_failed_rerun_is_a_stop>
    def test_failed_rerun_is_a_stop(self):  # r1-30
FAILED test_ship.py::Robust::test_block_section_names_promote
FAILED test_ship.py::Robust::test_credentials_are_redacted_and_run_dir_private
FAILED test_ship.py::Robust::test_dash_unit_reads_back_empty
FAILED test_ship.py::Robust::test_failed_lock_release_is_a_stop
FAILED test_ship.py::Robust::test_failed_rerun_is_a_stop
FAILED test_ship.py::Robust::test_malformed_separator_is_rejected
FAILED test_ship.py::Robust::test_prblock_exit_codes
FAILED test_ship.py::Robust::test_prblock_on_a_missing_file_creates_nothing
FAILED test_ship.py::Robust::test_prblock_writes_are_locked_and_atomic
FAILED test_ship.py::Robust::test_prod_token_file_cannot_stand_in_for_yes
FAILED test_ship.py::Robust::test_publish_skips_a_level_the_repo_lacks
FAILED test_ship.py::Robust::test_push_after_ci_is_judged_before_merge
FAILED test_ship.py::Robust::test_second_engine_on_a_run_refuses
FAILED test_ship.py::Robust::test_unknown_merge_state_waits
FAILED test_ship.py::Robust::test_unlock_reports_failure_unknown_and_free
FAILED test_ship.py::Robust::test_update_branch_that_never_catches_up_stops
FAILED test_ship.py::Robust::test_worktrees_are_removed_after_done
17 failed, 1 passed, 64 deselected in 2.69s
FAILED test_ship.py::Robust::test_block_missing_a_ladder_level_stops_before_anything_moves  (5dc0c26: AssertionError 0 != 1)
```

The one pass is `PrBlock::test_pr_block_malformed_is_an_error_not_empty`. It was rewritten so it is
no longer vacuous: it passes on both commits, and its separator case moved to
`test_malformed_separator_is_rejected`, which is red above.

Green:

```
18 passed, 64 deselected in 2.82s
```

Full brief suite on HEAD: `114 passed, 230 subtests passed`.

## 4. Findings

All 4 BLOCKING, 21 SHOULD FIX and 10 nits are fixed. None are deferred or accepted. The disposition lines are in §6.

## 5. Re-review

Pending.

## 6. Disposition lines

All 35 findings are `fixed` (`--by judge`). r1-35 is off-anchor: the duplicate lived in driver-merge.py.

```
11.1-r1-01 fixed faee9ae
11.1-r1-02 fixed faee9ae
11.1-r1-03 fixed faee9ae
11.1-r1-06 fixed faee9ae
11.1-r1-07 fixed faee9ae
11.1-r1-08 fixed faee9ae
11.1-r1-09 fixed faee9ae
11.1-r1-10 fixed faee9ae
11.1-r1-11 fixed faee9ae
11.1-r1-12 fixed faee9ae
11.1-r1-13 fixed faee9ae
11.1-r1-29 fixed faee9ae
11.1-r1-34 fixed faee9ae
11.1-r1-04 fixed 742e694
11.1-r1-05 fixed 742e694
11.1-r1-14 fixed 742e694
11.1-r1-15 fixed 742e694
11.1-r1-16 fixed 742e694
11.1-r1-17 fixed 742e694
11.1-r1-18 fixed 742e694
11.1-r1-19 fixed 742e694
11.1-r1-20 fixed 742e694
11.1-r1-21 fixed 742e694
11.1-r1-22 fixed 742e694
11.1-r1-23 fixed 742e694
11.1-r1-25 fixed 742e694
11.1-r1-26 fixed 742e694
11.1-r1-27 fixed 742e694
11.1-r1-28 fixed 742e694
11.1-r1-30 fixed 742e694
11.1-r1-32 fixed 742e694
11.1-r1-33 fixed 742e694
11.1-r1-35 fixed 742e694
11.1-r1-24 fixed 5dc0c26
11.1-r1-31 fixed b8b7478
```
