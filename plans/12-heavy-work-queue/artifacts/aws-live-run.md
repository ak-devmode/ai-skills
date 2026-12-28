# AWS live runs (plan 12.3)

**Date:** 2026-12-28 · **Machine:** the configured type (8 cores, 32 GB) · times are UTC

## 1. A frozen machine is removed on time (Task 3.2)

| Time | What happened |
|---|---|
| 02:12:28 | The end was set in AWS for 02:22:26 and read back, before anything started |
| 02:12:29 | Group set to one |
| 02:12:44 | Machine in service |
| 02:13:12 | Reached by ssh through Session Manager, with an existing key and no public address |
| 02:13:15 | Kernel crashed on purpose, with its automatic restart off; it stopped answering |
| 02:22:29 | AWS ran the arranged end |
| 02:27:22 | Machine gone from the group. EC2 had it as terminated at 02:27:07; its disk went too |

Removal took 4 min 56 s from the arranged time, so a reservation's 20-minute margin is enough. In the nine minutes it was frozen, the group
still called it healthy and did not replace it.

## 2. Two changes to the hours record cannot both win (Task 3.2)

Four writers released together, nine times: three creations (`If-None-Match: *`) and six changes (`If-Match`). Each time exactly one won and
the stored record was the winner's. Losers got `PreconditionFailed` (412) or `ConditionalRequestConflict` (409); both mean "read it again".
The test record was removed afterwards.
