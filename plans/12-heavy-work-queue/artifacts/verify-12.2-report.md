# Verify report — unit 12.2

**mode: full (env)**

**Run:** `12.2-20261228T122710-a249` · **Judge:** codex gpt-6.1-sol · **Table revision:** 3
**Gate:** ADVISORY — would block (12.2, 7 block(s), 0 not judged, mode advisory) · ⚠ verify advisory: 7 blocked — see artifacts/verify-12.2-report.md
**Gate read git from:** ai-skills: /Users/alexknecht/Projects/ai-skills (main) · dev-workbench: /Users/alexknecht/Projects/dev-workbench (main)

**[CONVERGENCE] verify 12.2 run 2 of 2: STOP — ask the user: one more run, or stop here (verify/SKILL.md §3.9)**

## 1. Checks

| Check | Result | Rung | Reason |
|---|---|---|---|
| database-trial | inconclusive | 1/2 | judge: database-trial.md reports successful backbone and consultation runs, but supplies no raw outputs or job records establishing their results and overlap. Homelab records could not be accessed. |
| heavy-db-tests | inconclusive | 4/4 | judge downgraded runner pass: The pinned runner passed all 14 tests without skips. They exercise both services after pass and failure, but the kill and killed-supervisor cases request Postgres alone. The command does not demonstrate RabbitMQ cleanup after a kill. |
| heavy-tests | fail | 4/4 | judge downgraded runner pass: The pinned runner executed 36 passing tests, but their left-behind checks miss ignored directory contents. A separate assertion against the reviewed implementation failed for an ignored fixtures/needed.json referenced by tracked code. |
| heavy-told | pass | 2/2 | judge: plan/SKILL.md §6.3.1 defines the rule. Concurrency's lane brief, review and herdr point to it and instruct sessions to use heavy. |
| heavy-week-1 | inconclusive | 2/2 | judge: Local queue records independently confirm five completed Mac jobs and the reported long waits. The remaining homelab and direct-session aggregates are only summarized in the artifact; their inputs were unavailable. Homelab's hostname did not resolve. The shorter measurement window is a recorded decision. |
| p2-failures-tested | pass | 2/2 | judge: Mapped every non-AWS row in design.md §8 to forcing tests in test_heavy.py and test_heavy_services.py, including startup/completion cancellation barriers, connection loss, reboot records, memory exhaustion, missing modules, altered trees, late containers, dead supervisors, unwritable state and unreachable fallback. |
| p2-names-resolve | pass | 4/4 | runner: exit 0; judge concurs |
| p2-no-overbuild | pass | 2/2 | judge: The shared snapshot and transport code serves both existing callers; Group/Systemd implement the required platform differences. The Docker relay addresses testcontainers directly. No unnecessary framework or parallel implementation was found. |
| p2-rejections-justified | pass | 2/2 | judge: Read all three rejections and inspected the fix commits. Folder reuse is specified; the macOS leader-kill limitation and intact dependency caches are explicitly accepted in progress.md. Follow-up commits address the earlier cleanup and process-identity gaps. |
| p2-scope-deliverables | fail | 4/2 | judge: The queue, shared snapshot library, isolation, services, recovery and skill changes landed. However, the promised naming of left-behind files remains incomplete: referenced files inside ignored directories are silently omitted. An independent in-memory contract probe against the reviewed source failed. |
| port-still-works | pass | 4/4 | runner: exit 0; judge concurs |
| slots-measured | inconclusive | 1/2 | judge: slot-test.md describes three-slot and four-slot trials, but contains no supporting job records or captured measurements to check independently. Homelab records could not be accessed. |

## 2. Findings

- **medium** · conformance · `p2-scope-deliverables` · scripts/heavy.py:963 at 8913bb33 — The non-secret ignored-file scan uses --directory and discards directory entries. Consequently fixtures/needed.json is never checked against tracked references when fixtures/ is ignored. This violates design.md §5's requirement to name ignored files referenced by tracked code. Separately, cmd_run at line 1184 names only the first 12 omissions.
- **medium** · evidence · `heavy-tests` · scripts/tests/test_heavy.py:45 — The passing warning test covers a referenced ignored file at the repo root and secret-looking files inside ignored directories. It misses referenced non-secret files inside ignored directories. An independent probe using the reviewed implementation fails that contract assertion.
- **medium** · evidence · `heavy-db-tests` · scripts/tests/test_heavy_services.py:92 and :109 — Both kill regressions start --db without --mq. Passing these tests establishes Postgres cleanup, while the finish condition explicitly requires both Postgres and RabbitMQ gone after a kill.
- **medium** · evidence · `heavy-week-1` · plans/12-heavy-work-queue/artifacts/heavy-week-1.md — The five Mac queue records corroborate part of the report. The 123 homelab jobs, direct-work totals and session-awareness classification lack attached inputs or a reproducible aggregation command, so the full comparison cannot be independently confirmed here.
- **medium** · evidence · `database-trial` · plans/12-heavy-work-queue/artifacts/database-trial.md — The result table is an author-written summary. No job IDs, timestamped records or suite outputs are attached to establish successful execution through heavy with both suites overlapping.
- **medium** · evidence · `slots-measured` · plans/12-heavy-work-queue/artifacts/slot-test.md — The report gives useful timing and capacity summaries, but no raw queue records or resource/probe samples support them. The report also states these trials preceded the later four-core limit.
- **medium** · nit-check · `12.2-r8-01` — misfiled: this is a defect, not a process nit — snapshot_lib.py's directory rule recognizes secrets/ but not credentials/; the reviewed is_secret('credentials/token.json') returns false. This affects warning and transfer behavior, so it is a deferred defect rather than a process nit.
- **low** · rejection-audit · `p2-rejections-justified` · plans/12-heavy-work-queue/artifacts/review-12.2.jsonl: disposition 12.2-r2-06 — review.py misfiled: this rejection combines the legitimate folder-reuse decision with implemented stale-settings cleanup, citing 5667299 and subsequently completed by 19e8f872 outside the accepted dependency-cache exception. Record the fixed portion separately from the rejected fresh-folder proposal.

Accepted nits spot-checked: 1, 1 misfiled.

## 3. Lever candidates

Recorded, not built: a lever is built on the second sighting (verify-contracts.md §4.9).
- `heavy-week-1` — `reproducible-usage-report` · gap: Only the local queue portion could be independently checked. · lever: Retain the bounded queue/session inputs and an aggregation script reproducing the report's window, totals and classifications. · run `12.2-20261228T122710-a249`
- `heavy-db-tests` — `service-cleanup-kill-matrix` · gap: No kill test starts RabbitMQ. · lever: Run a --db --mq job, cancel or kill it, and assert both labeled services are absent. · run `12.2-20261228T122710-a249`
- `database-trial` — `retained-suite-receipts` · gap: Successful results and concurrent execution are supported only by a summary. · lever: Attach both heavy job records with start/end times, reviewed commits, exit codes and suite output. · run `12.2-20261228T122710-a249`
- `slots-measured` — `retained-capacity-receipts` · gap: The three-slot and four-slot measurements lack inspectable underlying records. · lever: Retain each round's runner configuration, job records and timestamped resource/probe samples. · run `12.2-20261228T122710-a249`

## 4. Feature map

`n/a`

## 5. Gate blocks

- `p2-scope-deliverables` — verdict is fail
- `heavy-tests` — verdict is fail
- `heavy-week-1` — verdict is inconclusive
- `heavy-db-tests` — verdict is inconclusive
- `database-trial` — verdict is inconclusive
- `slots-measured` — verdict is inconclusive
- `review:ai-skills` — commits in range were never reviewed
