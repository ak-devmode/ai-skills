# Database trial (plan 12.2, Task 2.4)

**Date:** 2026-12-26

Both suites sent from the MBA at the same moment, `heavy.py --db 16.15 --mq -- go test -count=1 ./...`, each with its
own Postgres and RabbitMQ on homelab2026. Compile caches were warm from the first try.

| Repo | Commit | Result | Packages ok | Setup | Ran | Peak memory |
|---|---|---|---|---|---|---|
| wellmed-backbone | `828f7d03` | exit 0 | 207, 0 failed | 43 s | 331 s | 3,287 MB |
| wellmed-consultation | `487dbc6` | exit 0 | 73, 0 failed | 43 s | 213 s | 1,623 MB |

Setup is this long only while Docker fetches the two images for the first time.

The first try failed for two reasons, both fixed:

- **RabbitMQ 4** counts redeliveries differently, so one consultation outbox test failed. CI uses 3.13, and now `--mq` does.
- **Postgres synced every write to disk.** Backbone was still running after 15 minutes. A throwaway database needs no
  crash safety, so `--db` turns that off.

RabbitMQ's own start time is in `slot-test.md`.
