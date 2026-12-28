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

## 3. Real jobs, and a machine that ended itself (Task 3.5)

First start: setup failed (node needed `libatomic1`), the machine was removed after two minutes. The second, after the fix (code `5ab07d9`):

| Time | What happened |
|---|---|
| 04:19:43 | Group set to one after a yes in a terminal; ready about 70 seconds later (the installs took 50) |
| 04:24 to 04:36 | With the first queue's three slots full, four jobs went there by themselves; all exited 0 |
| 05:06:11 | 30 idle minutes after the last job the machine set its own group to zero |
| 05:06:58 | AWS had removed it |

| Job | Run | Peak memory |
|---|---|---|
| wellmed-cashier tests, Postgres and RabbitMQ | 132 s | 1.3 GB |
| wellmed-backbone tests, Postgres and RabbitMQ | 347 s | 3.5 GB |
| the same again, dependencies there | 200 s | 1.7 GB |
| wellmed-fe install and build | 206 s | 5.1 GB |

Afterwards: all four results read from the bucket with their output and exit codes; no machine and no disk of it left; the hours record says $0.45 for both
starts together. The one-time end (08:19:41) was still arranged and sets a group of zero to zero.

A ready-made machine image was considered (Alex) and left out: it would save under a minute of setup, and part of a project's first run.

Raw answers behind the last part: `aws-live-receipts.md`.
