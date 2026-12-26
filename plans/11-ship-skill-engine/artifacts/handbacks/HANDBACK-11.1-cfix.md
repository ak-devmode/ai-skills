# HANDBACK 11.1-cfix — live-config gaps + App approval on develop

1 per-level-cd-workflow fixed b8f2011
2 tier-check-fails-open fixed b8f2011
3 multi-module-repos fixed b8f2011
4 develop-app-approval-no-admin fixed 80b4c1f
5 red-then-green-tests fixed b8f2011 80b4c1f

## 1. Notes

- Items 1–3 share one commit: they touch the same init/tier code in `scripts/ship.py`.
- 1: `[repos.X.levels.<lv>] cd_workflow` (a path, or `"none"`) overrides the repo value in the
  deploy-expected check and the CD-run wait. init reads each deploy-named workflow's
  `on.push.branches` / `workflow_run.branches`; one hit (or the repo's own workflow among
  several) is that level's deployer, written per level when it differs from the repo value.
  Ambiguous or none for a level with CI is drift naming the candidates — never a guess.
  Semantic change: an existing ship.toml whose CD workflow does not deploy a CI level now
  reports drift (`TomlAndInit` fixture updated to deploy all three levels).
- 2: `init --org Kalpa-Health` writes `go_module_prefix = "github.com/kalpa-health/"` when empty;
  plan STOPs when the prefix is empty and any repo has a go.mod (module set or a go.mod read).
- 3: nested go.mod files land in `modules = [...]` (testdata/ excluded); the tier check,
  go_closure and init's tier placement map a requirement to a repo by any of its modules.
- 4: `scripts/app_lib.py` now holds the promote App (moved out of ship_lib, not copied); the
  installation lookup is `GET /repos/{owner}/{repo}/installation` (users and orgs). driver-merge:
  App installed for the owner → App approves the judged head (pinned) → update-branch when the
  base moved (compare behind_by) → re-wait required checks on the new head → merge
  `--match-head-commit <new head>` without --admin. 404 → today's --admin allowlist. App config
  missing → owner type read: personal account → today's path; org/unreadable → refuse with the
  setup hint. Strict develop no longer refuses on the App path (GitHub enforces it).
- Kalpa live: kalpa-docs/ship.toml needs a re-run of `ship.py init --org kalpa-health` to pick up
  the per-level workflows (wellmed-fe), the prefix and wellmed-infrastructure's modules
  (not done here — kalpa-docs is read only for this lane).

## 2. Red tails

Items 1–3 (ConfigFix, before the ship.py change):

```
E       KeyError: 'modules'
E       AssertionError: '' != 'github.com/kalpa-health/'
E       KeyError: 'cd_workflow'
E       AssertionError: 'staging fe #101 cd ok' not found in ['staging fe #1 pick ok', ...
E       AssertionError: 0 != 1
FAILED scripts/tests/test_ship.py::ConfigFix::test_init_records_every_module_a_repo_declares_but_testdata
FAILED scripts/tests/test_ship.py::ConfigFix::test_init_reports_an_ambiguous_or_missing_level_workflow_and_never_guesses
FAILED scripts/tests/test_ship.py::ConfigFix::test_init_sets_go_module_prefix_from_the_org
FAILED scripts/tests/test_ship.py::ConfigFix::test_init_writes_the_workflow_that_deploys_each_level
FAILED scripts/tests/test_ship.py::ConfigFix::test_level_cd_workflow_none_means_no_deploy
FAILED scripts/tests/test_ship.py::ConfigFix::test_level_cd_workflow_overrides_the_repo_one_for_deploy_and_cd_wait
FAILED scripts/tests/test_ship.py::ConfigFix::test_plan_stops_on_an_empty_go_module_prefix_when_a_repo_has_go_mod
FAILED scripts/tests/test_ship.py::ConfigFix::test_tier_check_maps_a_requirement_to_a_multi_module_repo
8 failed, 133 deselected in 7.83s
```

Item 4 (driver-merge App cases, scaffolding in place, behaviour not yet):

```
E   [FAIL] mergeable: BLOCKED and the base's protection is not the modelled shape: required_status_checks.strict True ... no --admin
E   verdict: ELIGIBLE · admin: branch protection
E   AssertionError: False != True : []        (no App approval posted)
E   AssertionError: 0 != 1                    (config missing on an org merged with --admin)
SUBFAILED[app: base moved -> update, re-wait, merge the new head] ...::test_merge_table
12 failed, 2 passed, 7 deselected, 222 subtests passed in 86.48s
```

## 3. Green tail

```
174 passed, 1 skipped, 266 subtests passed in 343.94s (0:05:43)
```
