# `heavy` in use: the first 30 hours

**Window:** 2026-12-27 02:53 UTC (merge) to 2026-12-28 09:00 UTC, 1.25 days. The plan asked for several days; Alex chose to
measure at the end of the scope instead of waiting (2026-12-28). **Compared with:** `scope.md` §1.2.

## 1. Answer

The queue works, but most sessions do not know it exists. Most heavy work still bypasses it, nearly all of it in sessions
that never loaded the skill text naming `heavy`.

## 2. Heavy work still run directly

Same rules for both windows: foreground Bash calls of 5 s to 30 min, elapsed time, from the session records.

| Machine, window | Direct | Per day |
|---|---|---|
| Mac, 7 days to 2026-12-25 | 17.4 h (`scope.md` §1.2 says 16.1 h) | 2.5 h |
| Mac, since the merge, without the session building `heavy` | 7.3 h | 5.8 h |
| homelab2026, since the merge | 5.0 h | 4.0 h |

The daily rates are not a trend: just over one day against a full week.

| Direct work since the merge | Mac | homelab2026 |
|---|---|---|
| Sessions never told, begun before the merge | 5.3 h | 1.8 h |
| Sessions never told, begun after it | 1.9 h | 3.1 h |
| Sessions told | 0.08 h | 0.02 h |

"Told" means the session's record holds `/plan` §6.3.1's text. Only planning and review skills carry it, so ordinary sessions,
helpers and lanes started without `/plan` never see it. On the Mac 5.7 of the 7.3 h were calls over two minutes; about 3 h on each machine named a database, `localhost` or docker.

## 3. The queue itself

- 128 jobs finished, 123 on homelab2026 and 5 on the Mac. None is logged as failed by the queue, cancelled or timed out.
- 100 of homelab's 123 were for ai-skills and kalpa-iris, mostly this scope's own tests and comparisons. Use by other sessions is low.
- Waits: on homelab2026 19 jobs waited over 10 s, the longest 162 s. On the Mac, one at a time, two waited 10.6 and 12.2 minutes.
- Largest job 3.1 GB.

## 4. What follows

- Tell every session, in the one file they all read: the global `CLAUDE.md`, one file in dev-workbench that both machines link to. Needs Alex's yes.
- wellmed-fe's one-worker lint is on `develop` (#592), but lanes a1, a2, a4 and a6 on homelab2026 still have the old setting (22 to 637 commits behind).
  Each gets it at its next update from `develop`.

## 5. Limits

- A call is classed by its command text, so some are misfiled; the same rules gave 17.4 h where the first measurement gave 16.1 h.
- Background calls are left out: a record does not say how long they ran.
- Elapsed time includes everything else in the same call, and the Mac's load.
