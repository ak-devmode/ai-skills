# HANDBACK 11.1 — ship engine (tasks 1.1–1.5; 1.6 skipped per brief)

## 1. Delivered

| Commit | Unit |
|---|---|
| 61a88b8 | `scripts/rules_lib.py` — ruleset reader extracted from driver-merge (D34) |
| 81bd047 | `landed_lib.kept_edits` strict tree-preservation helper + `test_landed_lib_kept.py` (D54) |
| 55a85ad | `scripts/ship.py` engine + `scripts/ship_lib.py` adapters + `test_ship.py` (49 real-git fixture tests, D36–D60) |
| cdaa59d | `promote/SKILL.md` — thin /promote skill (setup, herdr pane run, event relay, STOP table) |
| 7b0124e | PR block: progress.md template, `/plan` §step-4 `ship.py prblock add` rule, `/scope` §5.5 note, scripts/README engine + ship.toml schema |

`promote-train.py` untouched (not deleted).

## 2. Evidence

- `pytest -q test_ship.py test_driver_merge.py test_landed_lib_kept.py test_landed.py`
  → 78 passed, 230 subtests.
- `-k output_format` 1 · `-k prod_gate` 5 · `-k pr_block` 4 · `-k deploy_proof` 7 — all pass.
- `lint-skill.py promote plan scope` → 0 ISSUES (5 pre-existing NOTES on plan/scope).
- `/promote` registers: headless `claude -p` in a scratch project with the skill linked
  listed `promote`, no "Not loaded" warning.
- Full `unittest discover`: 620 tests, 1 failure in `test_packet` slow-drip timing test —
  passes in isolation (2/2); this branch does not touch packet.py or its tests.

## 3. Driver must act

- [ ] Finish row `ship-skill-lint` names `ship/SKILL.md`; the skill is `promote/SKILL.md`
      (addendum). Amend the row's path.
- [ ] Brief glob `test_landed_lib*.py` matched no existing file; the new file is
      `test_landed_lib_kept.py`, and `test_landed.py` is the existing landed suite — rows
      citing the glob should name both.
- [ ] pytest is not installed for system python3 (3.14); evidence used
      `uv run --with pytest python -m pytest …`. Rows running bare `python3 -m pytest` need
      that prefix or `python3 -m unittest discover -s scripts/tests -p test_ship.py`.
- [ ] Run `./setup.sh` after merge so `~/.claude/skills/promote` is linked.

## 4. Implementation choices (delegated, decided here)

1. **Output vocabulary** `ok|fail|n/a` per the finish row (not pass/skip).
2. **TOML**: self-written subset parser/writer in ship_lib (tomllib is 3.11+, brief says ≥3.9).
3. **PR-block cells** read `ok <sha7>` when the engine picked/merged it, `landed` when the
   PR was already on that level. The engine writing these cells is engine behaviour, not a
   lane edit of progress.md.
4. **Ruleset seam**: driver-merge keeps its public helper names as thin wrappers over
   rules_lib, so test_driver_merge's monkeypatch seam still works unchanged.
5. **Containment (D54)**: `lost = lost_in_result − lost_in_higher − kept_at_mergebase`.
   The merge-base term was added after a reverted hotfix false-STOPped — a revert restores
   base content, so an edit absent at the merge base is not a drop.
6. **Heals** are created for every ladder edge where higher is not an ancestor of lower,
   top-down (main→staging, then staging→develop), `-X ours`.
7. **Deploy baseline** is read before each deploying merge and journaled; the gate is the
   after-read (flock, worker start > conf mtime, `sha-<7>` tag, healthy, sync if migrating).
   Mid-swap / no flock → wait; anything else → STOP.
8. **Prod token** lives at `$SHIP_HOME/runs/<run>/prod-token` holding the intent hash;
   a changed intent re-asks. No TTY → STOP (never auto-yes).
9. **Lock**: `refs/ship/lock` parentless commit with JSON {run, owner, host, expires};
   same run + same host adopts; release with `--force-with-lease`; `unlock --force` only.
10. **Run id** `%Y%m%d-%H%M%S-<4 hex>`.
11. **/plan rule placement**: the `prblock add` instruction sits in step 4 of the unit
    finish list, stated for lanes and drivers alike (lanes open PRs too).
