# HANDBACK 11.1-r7 — cut `ship.py sources`, pin the approval: GATE-BLOCKED (review r7 DO NOT SHIP, 1 blocking)

Branch `concurrency/11-11.1`, range `7e26b10..1c6e341`. Tests: 160 passed / 248 subtests
(`test_ship`, `test_driver_merge`, `test_landed_lib_kept`, `test_landed`).

## 1. Done

| Commit    | What                                                                                                   |
|-----------|--------------------------------------------------------------------------------------------------------|
| `e31d923` | Cut `ship.py sources` + everything only it needed (Alex 67/68). Engine hint and promote §3.2 rewritten. |
| `2c74341` | r6-01: `approve(slug, n, token, sha)` posts with `commit_id=sha`, refuses a head ≠ sha before and after posting; `Engine.approve` passes the judged SHA. Red first: old code approved a push landing during token minting, then merged it. |
| `993497c` | Dispositions: `11.1-r6-01 fixed 2c74341`, `11.1-r6-02 fixed e31d923` (closed by deleting `ship.py sources`). |
| `1c6e341` | Review r7 artifacts (codex gpt-6.1-sol, full mode; codex ran — not a fallback).                      |

### 1.1 What the cut deleted

- `ship.py sources` (command, argparse, `main` branch, the sources lock, the head-pinned disposable worktree, `PACKET_OUTBOX` forwarding).
- `ship_lib`: `develop_precheck`, `develop_merge`, `load_driver_merge`.
- `driver-merge.py`: `engine_merge`, `engine_precheck`, `gate(before_merge)`, `no_admin`, the docstring paragraph.
- Tests: the `Sources` class, `test_develop_merge_lets_a_lock_stop_through`, the fake's `develop_*`; `test_driver_merge.py` is the base file byte-for-byte.
- README: the library contract and the `sources` usage line.

### 1.2 `driver-merge.py` vs `origin/feature/ship-skill` — every remaining hunk

| Hunk                         | Justification                                                                 |
|------------------------------|-------------------------------------------------------------------------------|
| `-import urllib.parse`       | Used only by the ruleset reader, which moved to `rules_lib.py` (D34).          |
| `-INERT = {...}` → `INERT = rules_lib.INERT` | One definition with the extracted reader (r1-35); same value.   |
| `@@ -246,206 +244,29` ruleset reader → `rules_lib` wrappers | The D34/D50 extraction (`61a88b8`), unchanged since. |

Nothing else differs. I also reverted two one-line redaction fixes (r3-01 `first_err` via
`rules_lib.first_err`, r4-06 no raw origin URL in `Refuse`) and their tests, reading
"restore pre-11.1 behaviour except the extraction" literally. That is what r7-01 flags (§2).

### 1.3 Engine and skill

- Engine STOP on an OPEN row: `… is not merged into develop — merge it with driver-merge (promote SKILL §3) first`. `plan` prints the same hint per pending row.
- promote 0.3.0 §3.2: register as driver per /plan §5.8.2 → one `driver-merge.py merge … --driver` per OPEN source PR → refusal is a STOP quoting driver-merge → re-plan until none pending → §3.3 `ship.py run`. §1's no-`--admin` line now covers only the engine's staging/main merges (Alex 68). Failure table rows updated.

## 2. Open findings (not fixed — brief: non-SHIP means hand back)

- **11.1-r7-01 (blocking; reopens r3-01 / r4-06).** `driver-merge.py:147`/`:157` print raw gh stderr and a malformed origin URL; a credential can reach stdout and packet evidence. Cause: my literal revert in §1.2.
  - Fix (~4 lines + 2 tests, already written at `7e26b10`): restore `first_err → rules_lib.first_err` and the URL-free `Refuse`, plus `test_first_err_redacts_before_clipping` and `test_malformed_credentialed_origin_is_not_echoed`. Neither touches a merge rule.
- **11.1-r7-02 (should-fix; reopens r4-08).** promote §3.2 passes `[repos.<repo>] path` as `--repo`, but driver-merge's verdict gate needs that checkout at the PR head. The primary checkout normally sits on develop, so every call refuses.
  - Fix (doc only): `--repo` is a checkout at the PR's head — the lane's worktree if it still exists, else `git worktree add --detach <tmp> <headRefOid>` from the configured path, removed after.

## 3. Decisions for Alex

- [ ] r7-01: take the two redaction hunks back into driver-merge (recommended — pre-existing leaks, but 11.1 already fixed them and they are not merge rules), or leave driver-merge at the base and track the leak as a separate TO-DO.
- [ ] r7-02: approve the §3.2 doc fix above, then one round 8 covering only r7-01 + r7-02.
- [ ] Still open from round 5: `production-deploy.sh` must write `<deploy_state>_COMPLETE` (infra lane).

The review wrote stuck packet `pk-rv-11-1-11-1-r7-stuck` to the outbox.
