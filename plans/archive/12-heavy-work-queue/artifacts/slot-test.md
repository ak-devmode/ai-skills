# Slot test (plan 12.2, Task 2.5)

**Date:** 2026-12-26

## 1. Choice

**Three slots, 7,000 MB per job, 11,000 MB for all jobs together.** A fourth slot saved 12 seconds out of 246, about 5%.

## 2. What ran

Four real jobs sent from the MBA at the same moment, one round per slot count, compile caches warm: the wellmed-fe build
(Node), and all Go tests of wellmed-backbone, wellmed-consultation (each with its own Postgres and RabbitMQ) and
wellmed-cashier (its own RabbitMQ). Home Assistant's front page was requested about once a second throughout.

| | 3 slots | 4 slots |
|---|---|---|
| All four finished after | 246 s | 234 s |
| wellmed-fe | 226 s | 214 s |
| wellmed-backbone | 212 s, after an 18 s wait | 223 s |
| wellmed-consultation | 133 s | 159 s |
| wellmed-cashier | 13 s | 13 s |
| Most memory used by all jobs together | 7,410 MB | 7,617 MB |
| Least memory left on homelab | 2,692 MB | 2,720 MB |
| Home Assistant, slowest answer | 0.012 s | 0.276 s (one of 230; the rest under 0.05 s) |
| Home Assistant, mean answer | 0.001 s | 0.002 s |

Home Assistant did not restart (its process dates from 14 December). The probe kept times, not HTTP status; no sample was as
fast as a refused connection (0.0001 s) or near the 20 s timeout.

## 3. Limits of this test

- One round per count, with homelab's other sessions running, so a difference of a few seconds means little.
- Cashier finished in 13 s, so four jobs overlapped only briefly. Four long jobs at once were not tested.
- Peak per job: wellmed-fe 5,165 MB, backbone 3,277, consultation 1,679, cashier 1,220. The earlier 5,000 MB limit stopped
  the wellmed-fe build, hence 7,000.

## 4. Four cores per job (added 2026-12-27)

All Go tests of wellmed-backbone, alone, one run each: 187 s and 3,348 MB with all 12 processors, 210 s and 1,748 MB with 4.
The three-slot and four-slot rounds above ran before this limit.

## 5. One failed test

Backbone's `TestSetPatientPhotos_AuditsEveryWriteCall` failed in the three-slot round and passed in the four-slot round
and in the database trial. It expects audit rows in the order written but sorts them by ID; see progress.md, Task 2.5.
