<!-- Contract: templates/verify-contracts.md §3. Writer: /scope (or /plan self-heal, Alex
     confirms). Readers: verify-run.py, verdict-gate.py, /verify, /closeout.
     A filled example is templates/examples/finish-conditions.md — never copy rows from it. -->
# Finish conditions — 11-ship-skill-engine

**Schema version:** verify/1
**Revision:** 1
**Approved:** rev 1 — Alex, 2026-12-19
**Scope:** /Users/alexknecht/Projects/ai-skills/plans/11-ship-skill-engine/scope.md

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
| p2-scope-deliverables | The scope's phase 11.2 deliverables landed as specified | 11.2 | B | judge | ai-skills | . | - | - | 2 | no | judge reason |
| p2-no-overbuild | No abstraction phase 11.2 did not need | 11.2 | B | judge | ai-skills | . | - | - | 2 | no | judge reason |
| p2-rejections-justified | Every /review rejection recorded for 11.2 is right | 11.2 | B | judge | ai-skills | . | - | - | 2 | no | judge reason |
| p3-names-resolve | Every identifier phase 11.3 references in wellmed-infrastructure is declared | 11.3 | B | `python3 ~/Projects/ai-skills/scripts/resolve-identifiers.py --repo . --range $VERIFY_BASE..HEAD` | wellmed/wellmed-infrastructure | . | - | - | 4 | no | runner record |
| p3-scope-deliverables | The scope's phase 11.3 deliverables landed as specified | 11.3 | B | judge | wellmed/wellmed-infrastructure | . | - | - | 2 | no | judge reason |
| p3-no-overbuild | No abstraction phase 11.3 did not need | 11.3 | B | judge | wellmed/wellmed-infrastructure | . | - | - | 2 | no | judge reason |
| p3-rejections-justified | Every /review rejection recorded for 11.3 is right | 11.3 | B | judge | wellmed/wellmed-infrastructure | . | - | - | 2 | no | judge reason |
| ship-unit-tests | engine passes its fixture-repo suite: clean pick, pick conflict, hotfix guard STOP, branch-lock STOP, -s ours heal, test-once skip rules, flake rerun, resume | 11.1 | B | `python3 -m pytest -q scripts/tests/test_ship.py` | ai-skills | . | - | 600 | 4 | no | pytest output |
| ship-one-line-output | run prints exactly one line per step in the form '<env> <repo> #<pr> <step> ok/fail' | 11.1 | B | `python3 -m pytest -q scripts/tests/test_ship.py -k output_format` | ai-skills | . | - | - | 4 | no | pytest output |
| prod-gate-token | engine refuses a main merge without a confirm token, or with one minted for a different plan | 11.1 | B | `python3 -m pytest -q scripts/tests/test_ship.py -k prod_gate` | ai-skills | . | - | - | 4 | no | pytest output |
| pr-block-roundtrip | progress.md PR block: /plan helper adds rows, /ship updates cells, parser reads it exactly | 11.1 | B | `python3 -m pytest -q scripts/tests/test_ship.py -k pr_block` | ai-skills | . | - | - | 4 | no | pytest output |
| ship-skill-lint | /ship SKILL.md passes the repo skill linter | 11.1 | B | `python3 scripts/lint-skill.py ship/SKILL.md` | ai-skills | . | - | - | 4 | no | lint output |
| init-configs-approved | ship init produced kalpa-docs/ship.toml and pmg-docs/ship.toml matching the live repos, and Alex approved them plus a real dry-run plan | 11.1 | B | judge | ai-skills | . | - | - | 2 | no | progress.md entry + both ship.toml files |
| first-live-run | backbone lint-timeout fix shipped develop -> staging -> main by /ship; staging and prod host sha- tags changed; heals merged; no whole-tip riders | 11.2 | A | judge | ai-skills | . | - | - | 2 | no | run journal + PR block cells |
| promote-train-gone | promote-train.py retired once /ship is proven | 11.2 | B | `! git grep -n promote-train -- . ':!plans/archive' ':!plans/11-ship-skill-engine'` | ai-skills | . | - | - | 4 | no | empty grep |
| ship-not-na | /scope no longer marks /ship always N/A | 11.2 | B | `! grep -n 'N/A always' scope/templates/skill-checklist.md` | ai-skills | . | - | - | 4 | no | empty grep |
| promote-workflow-gone | fleet promote workflow, refactor-pause and draft-promote skip rule deleted | 11.3 | B | `! git grep -nE -e _reusable-promote -e REFACTOR_PAUSE origin/develop` | wellmed/wellmed-infrastructure | . | - | - | 4 | no | empty grep |
| no-standing-promote-prs | no develop->staging or staging->main standing PR re-opens after a develop push, in any wellmed repo | 11.3 | A | judge | wellmed/wellmed-infrastructure | . | - | - | 2 | no | gh pr list per repo after a push |

## Changelog

| Rev | Date | Change | By |
|---|---|---|---|
| 1 | 2026-12-19 | Created | Alex |
