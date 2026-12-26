# HANDBACK 11.1-vfix

Range: origin/feature/ship-skill..HEAD. Fixes for /verify run 1 (11.1-20261220T095954-6003) + driver item 6.

1 prod-gate-token fixed b60c6f0
2 deploy-proof-serving-colour fixed 41cb836
3 ship-unit-tests (inner-merge fixture) fixed 59c2a67
4 ship-unit-tests (critical-path fixture) fixed 6523938
5 init-configs-approved / review acceptance: not touched (Alex's step / driver's)
6 fixed f3f5df8

## Notes

- 1: `prod_gate` re-hashes intent right after the yes; `drive` re-hashes again immediately before the
  main `gh.merge` (after the baseline read, before `check_locks`). Changed → one STOP, no merge.
  Two tests: change during `ask()`, and change after the yes during the pre-merge baseline read.
- 2: `judge_proof` validates the D65 record (absent/malformed → `record`) right after the flock check,
  before mid-swap/image/health. Sync value and tag-vs-served stay after the upstream read (they need it).
- 3: develop now advances (#1 listed, touching PR2's line; #3 unlisted rider) between PR2's first commit
  and its inner merge, which conflicts and is resolved. Asserts a 2-parent inner merge carrying the
  resolution, the resolution on staging/main, no rider.txt in the pick or on the target.
- 6: the live payload (gh api repos/kalpa-health/wellmed-assistant/rules/branches/develop, read-only)
  has NO `parameters` key on non_fast_forward/deletion — not `null`. Both absent and null are accepted
  (`BARE_RULES` in rules_lib.py); any other parameterless type, or an extra key, stays outside.
- 6, heads-up (not fixed): the same live payload's `pull_request` rule carries
  `require_extra_approval_for_unattributed_changes: true`, which is not in `RULE_REVIEWS`. It does not
  block `ship.py init` (it hides no required check), but driver-merge's --admin allowlist will still
  read that base as outside the shape. Modelling it is a decision (an extra-approval requirement is
  something --admin would bypass), so it is left for the driver/Alex.

## Red tails

```
1: E  AssertionError: 0 != 1 : [... 'main svc #102 merge ok' ... 'DONE ...']   (test_prod_gate_rechecks_intent_after_the_yes)
   FAILED ProdGate::test_intent_change_after_the_yes_and_before_the_main_merge_refuses   (with the drive recheck removed)
2: E  AssertionError: Tuples differ: (False, 'image') != (False, 'record')   (test_missing_record_stops_even_when_the_image_is_old)
6: E  AssertionError: Tuples differ: (None, 'required checks not fully readable[87 chars]ape') != (['ci / Lint', 'ci / Unit Test', 'ci / gov[33 chars], '')
```

## Green tail

```
166 passed, 1 skipped, 248 subtests passed in 300.31s (0:05:00)   (test_ship + test_driver_merge + test_landed_lib_kept + test_landed)
```
