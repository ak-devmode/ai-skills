# Verify report — unit 12.3

**mode: full (flag)**

**Run:** `12.3-20261228T055518-94bd` · **Judge:** codex gpt-6.1-sol · **Table revision:** 3
**Gate:** ADVISORY — would block (12.3, 2 block(s), 0 not judged, mode advisory) · ⚠ verify advisory: 2 blocked — see artifacts/verify-12.3-report.md
**Gate read git from:** ai-skills: /Users/alexknecht/.herdr/worktrees/ai-skills/feature-12-heavy-aws (feature/12-heavy-aws) · dev-workbench: /Users/alexknecht/Projects/dev-workbench (main)

**[CONVERGENCE] verify 12.3 run 2 of 2: STOP — ask the user: one more run, or stop here (verify/SKILL.md §3.9)**

## 1. Checks

| Check | Result | Rung | Reason |
|---|---|---|---|
| p3-failures-tested | pass | 2/2 | judge: Mapped all seven AWS failure rows to forced tests or retained live evidence, including startup interruptions, deadline refusal, approval, concurrent writes, cap/record failures, expired login, freezing and post-removal retrieval. |
| p3-names-resolve | pass | 4/4 | runner: exit 0; judge concurs |
| p3-no-overbuild | pass | 2/2 | judge: The range adds focused lifecycle, stack, setup, approval and test code while reusing the existing queue and snapshot machinery. |
| p3-rejections-justified | pass | 2/2 | judge: The two deployment-order rejections are supported by the consumer and approval guards. The former r4-01 rejection is superseded by a fixed disposition; independently exercising 2e38685 confirms conservative replacement accounting. |
| p3-scope-deliverables | fail | 3/2 | judge: Completed results remain vulnerable before the asynchronous upload. A freeze during that interval followed by AWS termination deletes their only copy, violating the persistence deliverable. |
| vm-live-run | pass | 2/2 | judge: Inspected original job outputs and freeze script/log. Post-termination result files match all four receipt hashes and have timestamps after removal. Retained AWS responses show scheduled frozen-instance removal, an empty group and zero remaining volumes. |
| vm-tests | pass | 4/4 | runner: exit 0; judge concurs |

## 2. Findings

- **high** · conformance · `p3-scope-deliverables` · scripts/heavy.py:526; scripts/heavy_vm.py:249-278; scripts/heavy-vm.yaml:110 — finish() publishes completion before any durable upload. Only the separate watcher uploads results, polling every ten seconds. If the machine freezes after completion and before upload, its arranged termination deletes the disk, losing output, result metadata and brought files. No recorded decision exempts this persistence gap.
- **medium** · rejection-audit · `p3-scope-deliverables` · artifacts/review-12.3.jsonl: 12.3-r1-05; scripts/tests/test_heavy_vm.py:431-445 — The recorded fix 50d7d98 protects graceful shutdown but does not complete r1-05's durability requirement near the independent deadline. The persistence test explicitly uploads through watch() before removing the machine, excluding the remaining loss window.

## 3. Lever candidates

Recorded, not built: a lever is built on the second sighting (verify-contracts.md §4.9).
None.

## 4. Feature map

`n/a`

## 5. Gate blocks

- `p3-scope-deliverables` — verdict is fail
- `review:dev-workbench` — commits in range were never reviewed
