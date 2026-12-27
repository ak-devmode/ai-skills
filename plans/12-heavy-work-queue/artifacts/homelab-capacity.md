# How many lanes homelab can carry (plan 12.2)

**Date:** 2026-12-27
**Question (Alex):** homelab ran out of memory on 26 December with five small drivers running. How many lanes fit?

## 1. Answer

Lanes are cheap; a few commands are not. **Five to six working lanes, plus the idle ones, if every big command goes
through `heavy`.** Without that no lane count is safe: one front-end lint needs more memory than homelab has.
The five to six is calculated from section 3, not tested under load.

## 2. What happened

| Time, 26 Dec | Event |
|---|---|
| 16:26:44 | Swap 6.8 GB of 30.7 |
| 16:32:19 | `eslint --concurrency auto` (wellmed-fe `lint:fail-loud`) starts in the `wellmed-fe.lanes/a5` checkout |
| 16:34:14 | This plan's wellmed-fe trial build starts through `heavy`: up to 4.8 GB, and not allowed to swap |
| 16:35:32 | Swap 25.2 GB. Largest processes: that build, that lint, two Codex reviews |
| 16:36:09 | RAM and swap both over 90%: `systemd-oomd` kills `herdr-server.service`, and so every pane |

- The lint alone explains about 19 GB of the 23 GB that swap grew. The trial build added up to 4.8 GB and may have been
  what tipped it over.
- Who started the lint is not recorded. A Codex review of that checkout started 77 s before it, so probably that review.
- All panes share one service, so the kill took all of them.

## 3. What things cost

| | Memory |
|---|---|
| Claude session, mostly idle | about 80 MB (36 sessions: 2.9 GB, half of it swapped) |
| Claude session, working | 150 to 200 MB |
| Codex review | 0.6 to 0.95 GB |
| wellmed-fe `lint:fail-loud` | 3.2 to 3.3 GB with 1 worker (76 to 81 s); 6.3 GB with 2 (55 s) in one run, stopped at the 7,000 MB limit in another; 4.7 GB with 2 capped at 2,500 MB of heap each (70 s); `auto` is 6 workers here, about 19 GB (calculated) |
| wellmed-fe `settings` tests | 1.8 GB with 1 worker, 2.4 with 2, 3.3 with 4; the default here is 11, about 7 GB (calculated) |
| wellmed-fe build | 5.2 GB |
| All Go tests: backbone / consultation / cashier | 3.3 / 1.7 / 1.2 GB |

Homelab has 15.7 GB of RAM and 30.7 GB of swap. With 36 sessions open and nothing big running, about 8 GB is free.

A working lane is about 1 GB (its session and one review or small test). Six of them and a full queue (11 GB) need about
9 GB more than is free. That goes to swap, which then stands near 15 GB, half full: slower, but far from the 90% kill line.

From 24 to 26 December lanes had a big command running in 439 separate minutes: one lane in 44% of them, four or more in
about 15%, seven at most.

## 4. What follows

1. `lint:fail-loud` cannot run on homelab as written, not even through `heavy`: it would hit the 7,000 MB limit.
   Two workers do not fit reliably either. One worker does: wellmed-fe PR #592.
2. Tools that start one worker per core size themselves for 12 cores. Each `heavy` job
   now gets 4 cores of its own (Alex, 2026-12-27), which brings `auto` to 2 workers and the tests to 3.
3. Slots (3) and limits (7,000 / 11,000 MB) stay. They did not cause this, and the week of use will show if they are too high.
4. **Fixed 27 December, about 10:20:** herdr was restarted under its service and all 38 agents came back. Before that,
   `herdr-server.service` had failed and restarted every 5 s since the kill (11,882 times by 09:55). Another
   herdr server started one second after the kill, outside the service (the Mac's herdr reconnected and started it, while the
   service waits 5 s), so the service could never start its own. All panes
   are again in the one group that `systemd-oomd` watches, so another kill would take all of them again.
