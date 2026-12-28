# Verify report — unit 12.2

**mode: full (env)**

**Run:** `12.2-20261228T114558-ba55` · **Judge:** codex gpt-6.1-sol · **Table revision:** 3
**Gate:** ADVISORY — would block (12.2, 4 block(s), 0 not judged, mode advisory) · ⚠ verify advisory: 4 blocked — see verdict-gate.py --unit 12.2
**Gate read git from:** ai-skills: /Users/alexknecht/Projects/ai-skills (main) · dev-workbench: /Users/alexknecht/Projects/dev-workbench (main)

## 1. Checks

| Check | Result | Rung | Reason |
|---|---|---|---|
| database-trial | pass | 3/2 | judge: Raw t2 suite logs show 207 and 73 passing packages. Queue records for 4ec9b1b0 and 878798b2 show exit 0 with both services; timestamps and durations establish overlapping execution. |
| heavy-db-tests | pass | 4/4 | runner: exit 0; judge concurs |
| heavy-tests | fail | 4/4 | judge downgraded runner pass: The pinned runner genuinely ran 36 passing tests, but its file-warning test leaves .env unignored. It misses the reproduced case where an ignored secret-looking file is silently omitted. |
| heavy-told | pass | 2/2 | judge: plan/SKILL.md §6.3.1 owns the rule; concurrency, review and herdr reference it. The concurrency brief carries the required lane instruction. |
| heavy-week-1 | pass | 2/2 | judge: Recomputed local transcript measurements: 7.32 hours direct versus 17.39 hours in the baseline. Raw queue logs corroborate 123 homelab jobs plus five local jobs, waits and failures. Progress records approval of the shortened 30-hour window. |
| p2-failures-tested | fail | 2/2 | judge: The cancellation test does not force the starting and finishing interleavings required by design.md §8; its attempted starting case may simply finish normally. |
| p2-names-resolve | pass | 4/4 | runner: exit 0; judge concurs |
| p2-no-overbuild | pass | 2/2 | judge: The shared snapshot library, runner isolation classes, queue and Docker relay serve explicit scope requirements. No unnecessary abstraction found in the revision range. |
| p2-rejections-justified | pass | 2/2 | judge: The three rejections align with recorded decisions about folder reuse, dependency caches and the accepted macOS leader-kill limitation. Inspected the referenced fixes and subsequent corrections. |
| p2-scope-deliverables | fail | 4/2 | judge: The named-left-behind-files contract is incomplete: an ignored secret-looking file can be omitted without any warning. A controlled probe of the pinned left_behind function reproduced this. |
| port-still-works | pass | 4/4 | runner: exit 0; judge concurs |
| slots-measured | pass | 2/2 | judge: Inspected slots.sh, both configurations, suite logs and samples. They corroborate real three-slot and four-slot trials taking 246 and 234 seconds. The report discloses the flaky test and later CPU-limit change. |

## 2. Findings

- **medium** · conformance · `p2-scope-deliverables` · scripts/heavy.py:959; scripts/snapshot_lib.py:43 — secrets_in excludes ignored files. left_behind reports those files only when a tracked file mentions their basename, so an ignored .env with no tracked reference disappears silently. This contradicts the secret-looking-files warning contract. A probe loading the pinned function with controlled Git responses returned [] and failed the warning assertion.
- **medium** · evidence · `heavy-tests` · scripts/tests/test_heavy.py:44; scripts/tests/_heavy.py:81 — The warning test creates .env under ignore rules containing only junk/ and *.local. It therefore tests an unignored secret, leaving the ignored-secret warning defect undetected despite the runner's successful exit.
- **medium** · test-plan · `p2-failures-tested` · scripts/tests/test_heavy.py:205; artifacts/design.md §8 — The cancellation test waits only for a job record before writing cancel, without establishing the starting state, and accepts either stopped or done. Its later cancel happens after completion, rather than during finishing. Add barriers that force both interleavings and verify cleanup and exactly-once slot release.

## 3. Lever candidates

Recorded, not built: a lever is built on the second sighting (verify-contracts.md §4.9).
None.

## 4. Feature map

`n/a`

## 5. Gate blocks

- `p2-scope-deliverables` — verdict is fail
- `heavy-tests` — verdict is fail
- `p2-failures-tested` — verdict is fail
- `review:ai-skills` — commits in range were never reviewed
