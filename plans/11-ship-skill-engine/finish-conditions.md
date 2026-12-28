<!-- Contract: templates/verify-contracts.md §3. Writer: /scope (or /plan self-heal, Alex
     confirms). Readers: verify-run.py, verdict-gate.py, /verify, /closeout.
     A filled example is templates/examples/finish-conditions.md — never copy rows from it. -->
# Finish conditions — 11-ship-skill-engine

**Schema version:** verify/1
**Revision:** 5
**Approved:** rev 5 — Alex, 2026-12-20 (73: uv pytest, promote/SKILL.md lint, D65 deploy-proof wording, wider engine suite)
**Scope:** /Users/alexknecht/Projects/ai-skills/plans/11-ship-skill-engine/scope.md
**Evidence:** wellmed/kalpa-docs/verify-evidence/ai-skills/11-ship-skill-engine

One row per check. `check` is a shell command or the literal `judge`. A literal `|` in a
cell is `\|`. Every row is required; `unreachable_ok` is the only exemption, and it needs
Alex's reason.

| check_id | deliverable | owner | class | check | repo | dir | env | timeout | rung | unreachable_ok | evidence |
|---|---|---|---|---|---|---|---|---|---|---|---|
| p1-names-resolve | Every identifier phase 11.1 references in ai-skills is declared | 11.1 | B | `python3 ~/Projects/ai-skills/scripts/resolve-identifiers.py --repo . --range $VERIFY_BASE..HEAD` | ai-skills | . | - | - | 4 | no | runner record |
| p1-scope-deliverables | The scope's phase 11.1 deliverables landed as specified | 11.1 | B | judge | ai-skills | . | - | - | 2 | no | judge reason |
| p1-no-overbuild | No abstraction phase 11.1 did not need | 11.1 | B | judge | ai-skills | . | - | - | 2 | no | judge reason |
| p1-rejections-justified | Every /review rejection recorded for 11.1 is right | 11.1 | B | judge | ai-skills | . | - | - | 2 | no | judge reason |
| p2-names-resolve-ai-skills | Every identifier phase 11.2 references in ai-skills is declared | 11.2 | B | `python3 ~/Projects/ai-skills/scripts/resolve-identifiers.py --repo . --range $VERIFY_BASE..HEAD` | ai-skills | . | - | - | 4 | no | runner record |
| p2-names-resolve-wellmed-backbone | Every identifier phase 11.2 references in wellmed-backbone is declared | 11.2 | B | `python3 ~/Projects/ai-skills/scripts/resolve-identifiers.py --repo . --range $VERIFY_BASE..HEAD` | wellmed/wellmed-backbone | . | - | - | 4 | no | runner record |
| p2-names-resolve-dev-workbench | Every identifier phase 11.2 references in dev-workbench is declared | 11.2 | B | `python3 ~/Projects/ai-skills/scripts/resolve-identifiers.py --repo . --range $VERIFY_BASE..HEAD` | dev-workbench | . | - | - | 4 | no | runner record |
| p2-names-resolve-wellmed-infrastructure | Every identifier phase 11.2 references in wellmed-infrastructure is declared | 11.2 | B | `python3 ~/Projects/ai-skills/scripts/resolve-identifiers.py --repo . --range $VERIFY_BASE..HEAD` | wellmed/wellmed-infrastructure | . | - | - | 4 | no | runner record |
| p2-scope-deliverables | The scope's phase 11.2 deliverables landed as specified | 11.2 | B | judge | ai-skills | . | - | - | 2 | no | judge reason |
| p2-no-overbuild | No abstraction phase 11.2 did not need | 11.2 | B | judge | ai-skills | . | - | - | 2 | no | judge reason |
| p2-rejections-justified | Every /review rejection recorded for 11.2 is right | 11.2 | B | judge | ai-skills | . | - | - | 2 | no | judge reason |
| p3-names-resolve | Every identifier phase 11.3 references in wellmed-infrastructure is declared | 11.3 | B | `python3 ~/Projects/ai-skills/scripts/resolve-identifiers.py --repo . --range $VERIFY_BASE..HEAD` | wellmed/wellmed-infrastructure | . | - | - | 4 | no | runner record |
| p3-scope-deliverables | The scope's phase 11.3 deliverables landed as specified | 11.3 | B | judge | wellmed/wellmed-infrastructure | . | - | - | 2 | no | judge reason |
| p3-no-overbuild | No abstraction phase 11.3 did not need | 11.3 | B | judge | wellmed/wellmed-infrastructure | . | - | - | 2 | no | judge reason |
| p3-rejections-justified | Every /review rejection recorded for 11.3 is right | 11.3 | B | judge | wellmed/wellmed-infrastructure | . | - | - | 2 | no | judge reason |
| ship-unit-tests | engine passes its real-git fixture suite: -m 1 pick of a PR with inner develop merges; already-landed by -x provenance or full containment (partial match STOPs); prerequisite closure STOP; -X ours heal with strict hotfix preservation on the result tree (incl. merge-resolution-only hotfixes); top-down convergence; gating-checks-only wait; flake rerun; crash after an action before it is recorded resumes correctly; competing lock owners; moved PR base | 11.1 | B | `uv run -q --with pytest python -m pytest -q scripts/tests/test_ship.py scripts/tests/test_driver_merge.py scripts/tests/test_landed_lib_kept.py scripts/tests/test_landed.py` | ai-skills | . | - | 600 | 4 | no | pytest output |
| ship-one-line-output | run prints exactly one line per step in the form '<env> <repo> #<pr> <step> ok/fail' | 11.1 | B | `uv run -q --with pytest python -m pytest -q scripts/tests/test_ship.py -k output_format` | ai-skills | . | - | - | 4 | no | pytest output |
| prod-gate-token | engine refuses a main merge without Alex's yes on its own TTY, and after the plan's intent (scopes, PRs, repos, migrations) changed | 11.1 | B | `uv run -q --with pytest python -m pytest -q scripts/tests/test_ship.py -k prod_gate` | ai-skills | . | - | - | 4 | no | pytest output |
| pr-block-roundtrip | progress.md PR block: /plan helper adds rows, /ship updates cells, parser reads it exactly | 11.1 | B | `uv run -q --with pytest python -m pytest -q scripts/tests/test_ship.py -k pr_block` | ai-skills | . | - | - | 4 | no | pytest output |
| ship-skill-lint | /promote SKILL.md passes the repo skill linter | 11.1 | B | `python3 scripts/lint-skill.py promote/SKILL.md` | ai-skills | . | - | - | 4 | no | lint output |
| init-configs-approved | ship init produced kalpa-docs/ship.toml and pmg-docs/ship.toml matching the live repos, and Alex approved them plus a real dry-run plan | 11.1 | B | judge | ai-skills | . | - | - | 2 | no | progress.md entry + both ship.toml files |
| first-live-run | a deployable backbone change shipped develop -> staging -> main by /ship; the serving colour on staging and prod runs the merge commit and passes health; heals merged with hotfix containment checked; no riders | 11.2 | A | judge | ai-skills | . | - | - | 2 | no | run journal + PR block cells |
| promote-train-gone | promote-train.py retired once /ship is proven | 11.2 | B | `! git grep -n promote-train -- . ':!plans/archive' ':!plans/11-ship-skill-engine'` | ai-skills | . | - | - | 4 | no | empty grep |
| ship-not-na | /scope no longer marks /ship always N/A | 11.2 | B | `! grep -n 'N/A always' scope/templates/skill-checklist.md` | ai-skills | . | - | - | 4 | no | empty grep |
| promote-workflow-gone | fleet promote workflow, refactor-pause and draft-promote skip rule deleted | 11.3 | B | `! git grep -nE -e _reusable-promote -e REFACTOR_PAUSE origin/develop` | wellmed/wellmed-infrastructure | . | - | - | 4 | no | empty grep |
| no-standing-promote-prs | no develop->staging or staging->main standing PR re-opens after a develop push, in any wellmed repo | 11.3 | A | judge | wellmed/wellmed-infrastructure | . | - | - | 2 | no | gh pr list per repo after a push |
| deploy-proof-serving-colour | deploy proof, under the shared nginx-edit flock, requires the loaded upstream (worker start after file mtime) to point at a healthy container running the merge commit for every upstream, plus the deploy's atomic completion record (`<deploy_state>_COMPLETE`: tag + converged sync) for migrating services, a missing record STOPs at once, read just before and after CD; rollback, mid-swap or failed tenant sync fails | 11.1 | B | `uv run -q --with pytest python -m pytest -q scripts/tests/test_ship.py -k deploy_proof` | ai-skills | . | - | - | 4 | no | pytest output |
| go-cache-warm-hit | per-package Go cache proven: a PR to each of develop, staging and main reports (cached) for unchanged packages, and a changed package always reruns | 11.4 | A | judge | wellmed/wellmed-infrastructure | . | - | - | 2 | no | CI run logs per level linked in progress.md |
| go-cache-push-only-save | the cache is saved only by push runs on develop/staging/main; PR runs never save to a base-branch scope | 11.4 | B | judge | wellmed/wellmed-infrastructure | . | - | - | 2 | no | _reusable-ci.yml diff |
| p4-names-resolve | Every identifier phase 11.4 references in wellmed-infrastructure is declared | 11.4 | B | `python3 ~/Projects/ai-skills/scripts/resolve-identifiers.py --repo . --range $VERIFY_BASE..HEAD` | wellmed/wellmed-infrastructure | . | - | - | 4 | no | runner record |
| p4-scope-deliverables | The scope's phase 11.4 deliverables landed as specified | 11.4 | B | judge | wellmed/wellmed-infrastructure | . | - | - | 2 | no | judge reason |
| p4-no-overbuild | No abstraction phase 11.4 did not need | 11.4 | B | judge | wellmed/wellmed-infrastructure | . | - | - | 2 | no | judge reason |
| p4-rejections-justified | Every /review rejection recorded for 11.4 is right | 11.4 | B | judge | wellmed/wellmed-infrastructure | . | - | - | 2 | no | judge reason |
| up-to-date-rule | staging and main rulesets require branches up to date before merge, and /ship updates a behind PR and re-waits on CI | 11.2 | A | judge | ai-skills | . | - | - | 2 | no | ruleset JSON + run journal showing an update-branch cycle |

## Changelog

| Rev | Date | Change | By |
|---|---|---|---|
| 1 | 2026-12-19 | Created | Alex |
| 2 | 2026-12-19 | CEO review: -m 1 picks, -X ours heal, TTY prod gate, serving-colour deploy proof, deployable first payload, phase 11.4 per-package Go cache | Alex |
| 3 | 2026-12-19 | standard rows for phase 11.4 | Alex |
| 4 | 2026-12-19 | eng review D53-D60: strict landed detection, result-tree hotfix check, convergence, up-to-date rule, cache writers per level, flock+SYNC deploy proof, lock fixes, extra tests | Alex |
