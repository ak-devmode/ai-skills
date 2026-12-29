# Verify report — unit 11.1

**mode: full (env)**

**Run:** `11.1-20261220T144218-f7b8` · **Judge:** codex gpt-6.1-sol · **Table revision:** 5
**Gate:** ADVISORY — would block (11.1, 2 block(s), 0 not judged, mode advisory) · ⚠ judge: review claude-fallback codex timed out ⚠ verify advisory: 2 blocked — see artifacts/verify-11.1-report.md
**Gate read git from:** ai-skills: /home/alexk/.herdr/worktrees/ai-skills/concurrency-11-11-1 (concurrency/11-11.1)

**[CONVERGENCE] verify 11.1 run 3 of 2: STOP — ask the user: one more run, or stop here (verify/SKILL.md §3.9)**

## 1. Checks

| Check | Result | Rung | Reason |
|---|---|---|---|
| deploy-proof-serving-colour | pass | 4/4 | runner: exit 0; judge concurs |
| init-configs-approved | fail | 4/2 | judge: Both bundled configs match their cited git objects, and approval is recorded. However, the Kalpa config lacks required deployment-proof configuration; its real Host adapter immediately refuses staging. |
| p1-names-resolve | pass | 4/4 | runner: exit 0; judge concurs |
| p1-no-overbuild | pass | 2/2 | judge: The engine, adapters, shared rules reader and App helper follow the scoped responsibilities and recorded decisions. |
| p1-rejections-justified | pass | 4/2 | runner: 0 rejected dispositions in the review log — nothing to audit |
| p1-scope-deliverables | fail | 4/2 | judge: Read-only probes confirmed that the documented source command selects squash and the updated-head guard accepts unchecked content within a base-modified file. |
| pr-block-roundtrip | pass | 4/4 | runner: exit 0; judge concurs |
| prod-gate-token | pass | 4/4 | runner: exit 0; judge concurs |
| ship-one-line-output | pass | 4/4 | runner: exit 0; judge concurs |
| ship-skill-lint | pass | 4/4 | runner: exit 0; judge concurs |
| ship-unit-tests | pass | 4/4 | runner: exit 0; judge concurs |

## 2. Findings

- **high** · conformance · `p1-scope-deliverables` · scripts/driver-merge.py:772 — update_result compares filenames, not merge content. A read-only probe supplied parents [judged, base] and an additional CI-definition edit inside a file also changed by base; it returned true. app_clear can therefore adopt an unchecked replacement head without rerunning review, floor or CI-definition gates. This does not establish that the head is update-branch's own result.
- **high** · conformance · `p1-scope-deliverables` · promote/SKILL.md:113; scripts/driver-merge.py:895 — The source-merge command omits --method merge. Independently invoking its argument path confirmed method=squash. This violates the scope's no-squash requirement and its promise that original PR history stays on develop. Pass the merge method explicitly.
- **high** · conformance · `init-configs-approved` · plans/11-ship-skill-engine/artifacts/evidence-11.1/kalpa-ship.toml@cc34bda0; scripts/ship.py:1050 — The approved Kalpa config contains no deploy hosts, upstream configuration or migration-proof settings. Using its backbone entry with the real Host adapter immediately raises 'no deploy host for staging'. init --check does not detect these omissions, and the captured dry run contains only already-landed PRs. The scoped deployment-verification config remains incomplete; the recorded PMG deferral does not cover Kalpa.
- **medium** · test-plan · `p1-scope-deliverables` · scripts/tests/test_driver_merge.py:299; scripts/tests/test_ship.py:820 — Updated-head tests reject extra filenames but omit unchecked changes within a base-modified file. Merge-method tests exercise the engine adapter, while the skill's source command reaches a different CLI default. These gaps allow both confirmed conformance defects through the passing suite.
- **low** · rejection-audit · `unowned` · plans/11-ship-skill-engine/artifacts/review-11.1.jsonl:48; plans/11-ship-skill-engine/artifacts/review-11.1.jsonl:70 — Two fixed anchors identify partial fixes: r1-29 still uses an arbitrary merge base at faee9ae, and r1-31 still keeps deadlines only in memory at b8b7478. Those portions are subsequently fixed by bd393b8 and fcc2a42 respectively. Update the disposition evidence to include the completing commits; neither defect remains at HEAD.

## 3. Lever candidates

Recorded, not built: a lever is built on the second sighting (verify-contracts.md §4.9).
None.

## 4. Feature map

`n/a`

## 5. Gate blocks

- `p1-scope-deliverables` — verdict is fail
- `init-configs-approved` — verdict is fail
