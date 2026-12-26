# HANDBACK 11.1-efix — verify run 2 fixes

1 driver-merge-update-wait-unrelated-head fixed b8501be
2 workflow_run-cd-read-as-deploy-na fixed c63fdbe
3 content-changing-heal-deploy-test fixed 6125331

Notes:
- 1: after update-branch the new head must be a merge (judged, base tip or its ancestor) whose diff over the judged head touches only base-side files (GitHub API reads); anything else refuses at once "head moved to <sha> after the gate judged <sha> — re-run driver-merge (<why>)". Red: 4 probes (pushed atop, unrelated head, merge carrying PR-side file, second parent off base) merged before; now refuse. Clean A→update(B) still merges B.
- 2: deploys() fail-closed past push — workflow_run not provably excluded for the level, unread `on:` shape, or any merge-firing event = deploy; tree-equal merges stay n/a (same as push). cd_run match unchanged: a workflow_run-triggered run carries its triggering run's head_sha/head_branch (the merge sha and level). Red: workflow_run-to-main emitted `main svc #102 deploy n/a`; now cd ok + deploy ok.
- 3: test only — engine already waited; a mutation skipping the heal deploy turns it red.
- pmg-integrations workflow-only proof untouched (still fails closed; 11.2).
- Suite: 180 passed, 273 subtests.
