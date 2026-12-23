# HANDBACK 11.2-fix2

1 hotfix-down-pick fixed da20afb, follow-up 1fc839c
2 own-commit-retry fixed 5725da0, follow-up 1fc839c
3 driver-merge-transport-retries fixed f65968d, follow-up 630f83d
4 ssm-refusal-stops fixed a1bb062
5 workflow-only-deploy-proof fixed daee263

## 1. Evidence

- Range e493653..HEAD. Each item has tests that were red before its fix.
- Final tree, all of `scripts/tests`: 809 passed, 2 skipped (740 in one process group, test_packet's 69 in another).
- names-resolve e493653..1fc839c: clean, 0 unresolved.
- Nothing was run against live GitHub or AWS: every engine test uses real git repos with a fake gh/aws.

## 2. Verification — not a recorded /verify run

- `finish-conditions.md` has no 11.2-fix2 row and this lane may not add one, so /verify cannot record a verdict.
- Items 2-5 were committed before any independent check. A fresh Sonnet judge then read the whole range from the
  brief; its four findings are fixed in the follow-ups. A second judge read the follow-up diff before its commit and
  found one serious defect (the retry revived a line the author had given up) and an unnamed STOP on non-UTF-8 files.
  Both are fixed and tested; no judge has read those last two fixes.

## 3. What changed for a run

3.1 New step names: `downpick`, and `pick-own` (PR picked as its own commits). The prod prompt lists the latter.
3.2 An own-commit retry STOPs when the PR's merge of its source branch edited anything outside its conflicts, or gave
    up the PR's side of one: its commits alone would lose or revive work. Whether the real #101 passes this was not
    checked (its repo is out of bounds here).

## 4. Residuals

4.1 `promote/SKILL.md` step list lacks `downpick` and `pick-own` (another lane's file).
4.2 A down-pick that truly conflicts still STOPs, naming commit and files. The scope-244 one (#1139 onto develop:
    migration manifest/registry, blueprint seedpin) probably does.
4.3 One down-pick PR per edge per run: another droppable hotfix landing after that PR opens STOPs "even after
    down-pick" and needs a merge by hand (or a new run). By reasoning, not reproduced.
4.4 If the higher level reverts a hotfix while its down-pick PR waits on CI, that PR still merges to the lower level.
    By reasoning, not reproduced.
4.5 test_packet's slow-drip deadline test failed twice in loaded parallel runs and passes alone; this range does not
    touch it.
