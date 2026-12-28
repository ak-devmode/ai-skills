# Verify report — unit 12.4

**mode: full (flag)**

**Run:** `12.4-20261228T073041-70bc` · **Judge:** codex gpt-6.1-sol · **Table revision:** 3
**Gate:** ADVISORY — would block (12.4, 3 block(s), 0 not judged, mode advisory) · ⚠ verify advisory: 3 blocked — see verdict-gate.py --unit 12.4
**Gate read git from:** ai-skills: /Users/alexknecht/.herdr/worktrees/ai-skills/feature-12-heavy-verify (feature/12-heavy-verify)

## 1. Checks

| Check | Result | Rung | Reason |
|---|---|---|---|
| p4-names-resolve | pass | 4/4 | runner: exit 0; judge concurs |
| p4-no-overbuild | pass | 2/2 | judge: The range reuses heavy and existing pinning machinery. Routing, preparation, and evidence handling are focused on the requested integration. |
| p4-rejections-justified | fail | 2/2 | judge: The sole rejection leaves an execution-evidence contract defect: failed preparation records rung 4 and execution fields although the check never starts. An inconclusive verdict prevents a false pass but does not correct that evidence. |
| p4-scope-deliverables | fail | 2/2 | judge: Queued rows receive clean snapshots, but local rows reuse a mutable worktree without resetting it. Later rows can therefore verify uncommitted changes made by earlier rows. |
| verify-same-verdicts | fail | 2/2 | judge: Raw paired records confirm that 211.9's backbone check is inconclusive locally and fail through the queue at the same SHA. The finish condition requires matching verdicts and contains no explained-difference exception. |
| verify-through-heavy | pass | 4/4 | runner: exit 0; judge concurs |

## 2. Findings

- **high** · conformance · `p4-scope-deliverables` · scripts/verify-run.py:215 — Pins.resolve caches the local worktree across rows, and execute neither resets it nor refuses dirty content. A row writing a tracked file followed by a row testing that content can pass against changes absent from the reviewed commit. test_verify_run.py:364 explicitly preserves this behavior. This falls short of the scope's always-clean-copy requirement; no recorded decision exempts these mutations.
- **medium** · rejection-audit · `p4-rejections-justified` · scripts/verify-run.py:344 — Rejected finding 12.4-r2-01 remains valid. heavy sets started before launching the wrapper; a failed install exits 126 before the check. through_queue nevertheless supplies machine, ran_at and code 126, and execute assigns rung 4. The rejection acknowledges these incorrect fields, while the active contract requires null execution fields for an unrun check.
- **medium** · evidence · `verify-same-verdicts` · /private/tmp/claude-501/s/226303839964/scratchpad/cmp/local-211.9.jsonl — Compared with queue-211.9.jsonl, p9-tests-wellmed-backbone at df9a694b62ad38eb313d59efcd5dfc1a8191ad68 timed out locally after 900 seconds but failed through job 8113b04f. Explaining the difference or reproducing individual failing tests does not establish matching verdicts for the declared row.

## 3. Lever candidates

Recorded, not built: a lever is built on the second sighting (verify-contracts.md §4.9).
None.

## 4. Feature map

`n/a`

## 5. Gate blocks

- `p4-scope-deliverables` — verdict is fail
- `p4-rejections-justified` — verdict is fail
- `verify-same-verdicts` — verdict is fail
