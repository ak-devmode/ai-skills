# HANDBACK 11.1-gfix — verify run 3 fixes

1 updated-head-content-check fixed 3e06f8d
2 source-merge-squash-default fixed e3c5358

Notes:
- 1: `update_result` keeps the parent checks (merge of the judged head, second parent on the base) and drops the filename comparison. The new head's tree must equal `git merge-tree --write-tree <judged> <parent2>`, computed locally. Commits that are missing get fetched (`pull/<n>/head` + base). A conflict, a fetch failure or a different tree refuses. Test fixtures are now real commits. Red: the judge's probe (an extra CI-definition edit in a file the base also changed) and a hand-resolved conflicting merge both merged before the fix. Both refuse now. The clean update still merges.
- 2: `driver-merge.py` has no `--method` default. `--driver` without `--method` exits 2 before any gh call. `/promote` §3.2 passes `--method merge` (0.4.1). **`/plan` §4 also passes `--method merge` (3.18.1).** It runs the same `--driver` CLI on the same develop PRs, and the pick unit is a `cherry-pick -m 1` of each one's merge commit. Red: the promote command parsed to the squash default, and a `--driver` run without `--method` squash-merged. The new test parses the commands from both SKILL.md files through `arg_parser()`.
- Lint: `lint-skill.py promote/SKILL.md plan/SKILL.md` 0 issues. Suite (test_ship, test_driver_merge, test_landed_lib_kept, test_landed, test_promote_train): 187 passed, 282 subtests.
- Not touched: Kalpa deploy hosts/envs (11.2), the low review-disposition note.
