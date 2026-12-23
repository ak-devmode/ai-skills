# HANDBACK 11.1-r8fix — redaction restored, promote --repo fixed, prod leg handed to Alex: GATE-BLOCKED (review r8 DO NOT SHIP, 1 should-fix)

Branch `concurrency/11-11.1`, range `0095b40..7e2f995`. Tests: 162 passed / 248 subtests
(`test_ship`, `test_driver_merge`, `test_landed_lib_kept`, `test_landed`).

## 1. Done

| Commit    | What |
|-----------|------|
| `04fe8fd` | r7-01 red: both redaction tests restored alone (from `e86ac92` / `0b958c7`). |
| `b8cf7be` | r7-01 fix: `first_err` → `rules_lib.first_err`; `repo_slug`'s `Refuse` names the repo, never the URL. |
| `1c37e8e` | r7-02 + Alex 72: promote 0.4.0 §3.2 `--repo` at the PR head; §3.3/§3.5 prod leg is Alex's line. |
| `7d8634d` | Dispositions: `11.1-r7-01 fixed b8cf7be`, `11.1-r7-02 fixed 1c37e8e`. |
| `7e2f995` | Review r8 artifacts (codex gpt-6.1-sol, full mode; codex ran, not a fallback). |

### 1.1 Red, then green

Against HEAD `04fe8fd` (tests only):

```
E       AssertionError: 'ppppp' unexpectedly found in 'fatal: https://user:ppppp…'
E       AssertionError: 's3cretpw' unexpectedly found in "origin URL 'https://u:s3cretpw@github.com' does not name owner/repo"
FAILED scripts/tests/test_driver_merge.py::DriverMergeTest::test_first_err_redacts_before_clipping
FAILED scripts/tests/test_driver_merge.py::DriverMergeTest::test_malformed_credentialed_origin_is_not_echoed
2 failed, 7 deselected in 0.05s
```

After `b8cf7be`: 162 passed, 248 subtests passed.

### 1.2 `e31d923`'s driver-merge hunks: kept or dropped

| Hunk | Decision | Reason |
|------|----------|--------|
| docstring: `ship.py sources` / `engine_merge` paragraph | dropped | Describes the deleted library entry. |
| `import contextlib`, `import io` | dropped | Used only by `engine_merge`/`engine_precheck`. |
| `first_err` → `rules_lib.first_err` (r3-01, `0d45306`) | **restored** | Serves the surviving CLI's stdout and packet evidence. |
| `Refuse` without the origin URL (r4-06, `0b958c7`) | **restored** | Same. |
| `evaluate` docstring + `no_admin` refusal (D64) | dropped | Only `engine_merge` set `no_admin`. The CLI's narrow `--admin` case is driver-merge's own rule (Alex 68). |
| `engine_merge`, `engine_precheck` | dropped | Served only `ship.py sources`. |
| `gate(a, before_merge)` hook | dropped | Was the sources lock check (r4-04). Has no CLI caller. |

Tests e31d923 removed: the two redaction tests were restored. The `engine_*`, `precheck`,
`before_merge` and `no_admin` tests were dropped with their code.
`test_merge_cli_still_refuses_an_unregistered_pane` was also dropped. The base `CASES`
table (`unregistered` row, `test_driver_merge.py:253`) already covers it; it existed only to
contrast with `engine_merge`. No other reviewed fix to driver-merge went out with the cut.
`git log origin/feature/ship-skill..HEAD -- scripts/driver-merge.py` lists 8 commits, and
every hunk in them is either the rules_lib extraction or the sources path.

### 1.3 promote 0.4.0

- **§3.2 `--repo`.** First choice is the PR's own worktree: a `worktree list --porcelain`
  entry on `refs/heads/<headRefName>` at `<headRefOid>`, with a clean status.
  - Otherwise a temporary detached worktree at `<headRefOid>`, created after
    `fetch origin pull/<n>/head` and a check that the fetched SHA matches. It is removed
    after the call.
  - If neither works, STOP naming the PR.
  - Every call sets `PACKET_OUTBOX=<primary>/.decision-queue/outbox`, so packets outlive a
    removed worktree.
- **§3.3 prod leg (Alex 72).** `--to main` first runs the staging leg exactly as today. Then
  the skill opens the helper pane and prints the one `run … --to main` line for Alex to type.
  It never uses `pane run`, `send-keys` or its own Bash on that leg; reading the pane to
  relay events is allowed. §3.5 resume follows the same rule. The §4 table is updated.

## 2. Open finding (not fixed — brief: non-SHIP means hand back)

- **11.1-r8-01 (should-fix; reopens r6-02).** `promote/SKILL.md:107`: `<primary>` is the raw
  `[repos.<repo>] path` from ship.toml. `init` writes that path relative to the docs dir, and
  `load_config` applies machine overrides. So `git -C <primary>` can miss from another cwd.
  A relative `PACKET_OUTBOX` also resolves inside the selected checkout, so for `path="."`
  removing the temporary worktree deletes the packets.
  - Fix (doc, ~3 lines): resolve `<primary>` as the effective absolute path from
    `ship.load_config(<config>)`, for example via a `ship.py` read-only print or a one-line
    `python3 -c`, and use it for both `git -C` and `PACKET_OUTBOX`. A tiny `ship.py repo-path
    <config> <repo>` subcommand would make this a script, not prose (CLAUDE.md §3.6.1).

r7-01 and r7-02 are clear in r8.

## 3. Decisions for Alex

- [ ] r8-01: approve the `<primary>` resolution fix. Choose between a `ship.py repo-path`
      subcommand (recommended, deterministic) and prose using `load_config`. Then one narrow
      review of that commit only.
- [ ] Still open from round 5: `production-deploy.sh` must write `<deploy_state>_COMPLETE` (infra lane).
