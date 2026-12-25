<!-- Contract: templates/verify-contracts.md §3. Writer: /scope (or /plan self-heal, Alex
     confirms). Readers: verify-run.py, verdict-gate.py, /verify, /closeout.
     A filled example is templates/examples/finish-conditions.md — never copy rows from it. -->
# Finish conditions — 12-heavy-work-queue

**Schema version:** verify/1
**Revision:** 3
**Approved:** rev 3 — Alex, 2026-12-25
**Scope:** /Users/alexknecht/Projects/ai-skills/plans/12-heavy-work-queue/scope.md

One row per check. `check` is a shell command or the literal `judge`. A literal `|` in a
cell is `\|`. Every row is required; `unreachable_ok` is the only exemption, and it needs
Alex's reason.

| check_id | deliverable | owner | class | check | repo | dir | env | timeout | rung | unreachable_ok | evidence |
|---|---|---|---|---|---|---|---|---|---|---|---|
| p1-names-resolve | Every identifier phase 12.1 references in ai-skills is declared | 12.1 | B | `python3 ~/Projects/ai-skills/scripts/resolve-identifiers.py --repo . --range $VERIFY_BASE..HEAD` | ai-skills | . | - | - | 4 | no | runner record |
| p1-scope-deliverables | The scope's phase 12.1 deliverables landed as specified | 12.1 | B | judge | ai-skills | . | - | - | 2 | no | judge reason |
| p1-no-overbuild | No abstraction phase 12.1 did not need | 12.1 | B | judge | ai-skills | . | - | - | 2 | no | judge reason |
| p1-rejections-justified | Every /review rejection recorded for 12.1 is right | 12.1 | B | judge | ai-skills | . | - | - | 2 | no | judge reason |
| p2-names-resolve | Every identifier phase 12.2 references in ai-skills is declared | 12.2 | B | `python3 ~/Projects/ai-skills/scripts/resolve-identifiers.py --repo . --range $VERIFY_BASE..HEAD` | ai-skills | . | - | - | 4 | no | runner record |
| p2-scope-deliverables | The scope's phase 12.2 deliverables landed as specified | 12.2 | B | judge | ai-skills | . | - | - | 2 | no | judge reason |
| p2-no-overbuild | No abstraction phase 12.2 did not need | 12.2 | B | judge | ai-skills | . | - | - | 2 | no | judge reason |
| p2-rejections-justified | Every /review rejection recorded for 12.2 is right | 12.2 | B | judge | ai-skills | . | - | - | 2 | no | judge reason |
| p3-names-resolve | Every identifier phase 12.3 references in ai-skills is declared | 12.3 | B | `python3 ~/Projects/ai-skills/scripts/resolve-identifiers.py --repo . --range $VERIFY_BASE..HEAD` | ai-skills | . | - | - | 4 | no | runner record |
| p3-scope-deliverables | The scope's phase 12.3 deliverables landed as specified | 12.3 | B | judge | ai-skills | . | - | - | 2 | no | judge reason |
| p3-no-overbuild | No abstraction phase 12.3 did not need | 12.3 | B | judge | ai-skills | . | - | - | 2 | no | judge reason |
| p3-rejections-justified | Every /review rejection recorded for 12.3 is right | 12.3 | B | judge | ai-skills | . | - | - | 2 | no | judge reason |
| p4-names-resolve | Every identifier phase 12.4 references in ai-skills is declared | 12.4 | B | `python3 ~/Projects/ai-skills/scripts/resolve-identifiers.py --repo . --range $VERIFY_BASE..HEAD` | ai-skills | . | - | - | 4 | no | runner record |
| p4-scope-deliverables | The scope's phase 12.4 deliverables landed as specified | 12.4 | B | judge | ai-skills | . | - | - | 2 | no | judge reason |
| p4-no-overbuild | No abstraction phase 12.4 did not need | 12.4 | B | judge | ai-skills | . | - | - | 2 | no | judge reason |
| p4-rejections-justified | Every /review rejection recorded for 12.4 is right | 12.4 | B | judge | ai-skills | . | - | - | 2 | no | judge reason |
| gate-limits | verdict-gate.py stays under a memory and time ceiling on a large scope, or blocks when it reaches it | 12.1 | B | `python3 -m unittest discover -s scripts/tests -p test_verdict_gate_limits.py` | ai-skills | . | - | 300 | 4 | no | test output |
| gate-verdicts-unchanged | verdict-gate.py gives the same verdicts as before the fix | 12.1 | B | judge | ai-skills | . | - | - | 2 | no | before/after table in progress.md |
| heavy-tests | heavy returns the output and exit code of a command run on the exact files; one queue for local and remote callers, memory limit, own folder, reattach, rejoin, cancel, named left-behind files, a distinct queue-failure code, one at a time on the MBA, and local running without config all hold | 12.2 | B | `python3 -m unittest discover -s scripts/tests -p test_heavy.py` | ai-skills | . | - | 300 | 4 | no | test output |
| port-still-works | port-driver.py passes its tests on the shared snapshot library | 12.2 | B | `python3 -m unittest discover -s scripts/tests -p test_port_driver.py` | ai-skills | . | - | 300 | 4 | no | test output |
| heavy-told | the skills tell sessions to use heavy, from one place | 12.2 | B | judge | ai-skills | . | - | - | 2 | no | skill text |
| heavy-week-1 | days of real use measured against scope.md 1.2: what still runs on the MBA, waits, failures, how often it is used | 12.2 | B | judge | ai-skills | . | - | - | 2 | no | artifacts/heavy-week-1.md |
| heavy-db-tests | a run gets its own Postgres and RabbitMQ, both gone after a pass, a failure and a kill | 12.2 | B | `python3 -m unittest discover -s scripts/tests -p test_heavy_services.py` | ai-skills | . | - | 300 | 4 | no | test output |
| database-trial | the backbone and consultation database tests pass through heavy, two runs at once | 12.2 | B | judge | ai-skills | . | - | - | 2 | no | artifacts/database-trial.md |
| verify-through-heavy | verify-run.py sends rows through the queue on a clean copy of the reviewed commit, records the machine, and records a queue failure as inconclusive | 12.4 | B | `python3 -m unittest discover -s scripts/tests -p test_verify_run.py` | ai-skills | . | - | 600 | 4 | no | test output |
| verify-same-verdicts | three past units give the same verdicts through the queue as locally | 12.4 | B | judge | ai-skills | . | - | - | 2 | no | comparison in progress.md |
| vm-tests | heavy_vm.py starts nothing without config, a one-use approval, a readable hour record, room under the cap and a confirmed end already arranged in AWS; a crash at any step leaves no machine without an end; idle ends it | 12.3 | B | `python3 -m unittest discover -s scripts/tests -p test_heavy_vm.py` | ai-skills | . | - | 300 | 4 | no | test output |
| vm-live-run | one real expansion returned its result, a frozen machine was removed on time by AWS, results were readable after the machine was gone, and nothing was left that costs money beyond stored results | 12.3 | B | judge | ai-skills | . | - | - | 2 | no | artifacts/aws-live-run.md |
| slots-measured | the slot count comes from real suites run together at three and four slots | 12.2 | B | judge | ai-skills | . | - | - | 2 | no | artifacts/slot-test.md |
| p2-failures-tested | every non-AWS failure in design.md section 8 has a test that forces it | 12.2 | B | judge | ai-skills | . | - | - | 2 | no | artifacts/design.md section 8 against the tests |
| p3-failures-tested | every AWS failure in design.md section 8 has a test or a live-run result | 12.3 | B | judge | ai-skills | . | - | - | 2 | no | artifacts/design.md section 8 against the tests |

## Changelog

| Rev | Date | Change | By |
|---|---|---|---|
| 1 | 2026-12-25 | Created | Alex |
| 2 | 2026-12-25 | CEO review: own database per run, AWS moved to phase 3, /verify to phase 4, queue safeguards | Alex |
| 3 | 2026-12-25 | Engineering review: AWS end arranged before start, results outlive the machine, every design failure tested | Alex |
