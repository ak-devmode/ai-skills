# CEO review of scope 12 — working record

**Date:** 2026-12-25  **Status:** all decisions answered and applied
**Recommended mode:** SCOPE REDUCTION; Alex kept AWS, so only the shared servers were cut. About 20 files change, and the measurements support phase 2 but
not the two most complex parts.

## 1. Premises checked

| Premise | Receipt | Verdict |
|---|---|---|
| Heavy work is 12.6 h Go, 8.1 h Node, 4.5 h Python, 2.9 h verify a week (`scope.md` §1.2) | transcript replay, calls of 5 s or more | Overstated. 16.1 h in total after dropping four calls over 30 min (one of 8.4 h), which were permission waits or sleep. Go 6.6, Node 5.7, Python 2.3, verify 1.4 |
| Several run at once for about 8 h a week | same | Overstated. 2.4 h, against 8.0 h with one running |
| Two jobs at a time is enough | replay, same durations | False. 51 jobs wait over 10 min, longest 42. Three slots: 3 jobs. Four: none, longest 2.7 min |
| Homelab is fast enough | clean Go standard library build | Holds. 6.5 s against 6.0 s; two at once take 11.2 s each |
| Per-scope database containers are a load worth sharing away | `docker stats` on homelab | False there. Eight use about 115 MB together; a fresh one is ready in 0.75 s |
| Tests are what slows the laptop | memory snapshot with almost no tests running | Partly. 9.7 GB was swapped already; browser 7.8 GB, Claude sessions 2.6 GB, Docker under 1 GB |
| `9eb10d6f` closes the wrong-branch to-do | `scripts/verify-run.py` `Pins._provision` | Partly. Another commit gets a clean worktree; the same commit runs in place, uncommitted edits included. The record says `dirty`; nothing in the gate reads it |

## 2. Findings

| ID | Finding | Proposed remedy | Status |
|---|---|---|---|
| C1 | AWS on demand answers a queue that did not occur last week | Park phase 4 | **Declined** by Alex: it is the point of the scope. Moved up to phase 3, teardown and cap strengthened |
| C2 | Shared Postgres and RabbitMQ are the riskiest part and save about nothing | A private throwaway container per run, removed with the run | Approved by Alex, 2026-12-25 |
| C3 | Sessions already on homelab would bypass the queue | One queue per machine, used by local and remote callers | Approved by Alex, 2026-12-25 |
| C4 | A free-memory floor cannot stop a job that grows after it starts | A hard memory limit per job; three or four slots, set by a contention test | Approved by Alex, 2026-12-25 |
| C5 | A queue failure can look like a failed test | Its own exit code and message | Approved by Alex, 2026-12-25 |
| C6 | A dropped or timed-out caller may submit the same job twice, or leave it running | Rejoin an identical running job; cancel and timeout stop the remote job and its containers | Approved by Alex, 2026-12-25 |
| C7 | Two jobs of one repo could share a folder | One folder per running job; idle folders and dependency caches are reused | Approved by Alex, 2026-12-25 |
| C8 | Ignored and secret-looking files stay behind, and the caller's variables may point at the laptop | Name what was left behind; forward only listed variables | Approved by Alex, 2026-12-25 |
| C9 | `/verify` can pass on uncommitted edits | Always run at a clean checkout of the reviewed commit | Approved by Alex, 2026-12-25 |
| C10 | Phase 1 has no end if the memory growth cannot be reproduced | One session; then a hard limit that blocks, and move on | Approved by Alex, 2026-12-25 |

## 3. Outside voice

Codex (`gpt-6.1-sol`, high effort) completed: 9 findings, all consistent with the table above. It saw the
scope and the measurements, not this review's conclusions. It raised C1, C2, C4, C6, C7, C8, C9 and C10
independently.
