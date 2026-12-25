# Heavy work queue: big tests and builds off the laptop

**Project:** ai-skills  **Branch:** feature/12-heavy-work-queue  **Date:** 2026-12-25
**Created by:** Alex
**Scope folder:** ~/Projects/ai-skills/plans/12-heavy-work-queue/
**Source repo(s):** ~/Projects/ai-skills (all code), ~/Projects/dev-workbench (private config only)
**Primary repo (worktree):** ai-skills, `feature/12-heavy-work-queue`
**Backlog:** none

## 1. Context

1.1 The MBA slows down when several agents test and build at once and each scope starts its own
Postgres containers. This scope adds one command, `heavy -- <command>`, that runs the same command
on homelab2026 with the caller's exact files, uncommitted edits included, and hands back its output
and exit code.

1.2 Measured on the MBA over 7 days to 2026-12-25: foreground calls of 5 s or more, elapsed time, not
CPU. Four calls over 30 minutes are left out: they were permission waits or sleep. (Corrected in the
CEO review; the first figures were nearly double.)

| Work | Hours |
|---|---|
| Go tests, builds, lint | 6.6 |
| Node tests and builds | 5.7 |
| Python tests | 2.3 |
| `verify-run.py` | 1.4 |
| `docker run` | 0.1 |

One ran alone for 8.0 hours, two or more together for 2.4. `/verify` is under a tenth of it, so the
queue has to serve every session.

1.3 Replaying those calls through a queue, at the same durations: two slots leave 51 jobs waiting over
10 minutes, three leave 3, four leave none. One clean Go build takes the same time on homelab as on
the MBA; two at once each take about 70% longer, so the real slot count needs a test under load.

1.4 What this will not fix: with almost no tests running, the MBA already had 9.7 GB swapped out,
mostly the browser (7.8 GB) and Claude sessions (2.6 GB).

## 2. Repo Graph

`CROSS-REPO.md`: standalone leaf, no consumers. No contract-surface change.

| Repo | Role | Trunk | Current Branch | HEAD SHA | SDK Pin | In Scope? | Notes |
|---|---|---|---|---|---|---|---|
| ai-skills | primary | main | main | fdef110 | — | YES | all code and skill text |
| dev-workbench | config | main | main | 933bed7 | — | YES | private: machines, limits, AWS account, region and spending cap |

**Drift flagged in Step 0.5:** none
**Snapshot taken:** 2026-12-25

## 3. ADR Alignment

ai-skills has no ADRs.

## 4. Phases

### 4.1 Phase 1 — `verdict-gate.py` stops eating memory

First, because homelab is about to take more work and this once used 7.5 GB there. Reproduce it on
the named archived scopes, find the unbounded read or search, bound it, and keep a test that fails
if peak memory or time grows back. On 2026-12-25 six of the eight largest archived scopes were still
running after 12 s; none passed 186 MB in that time, so slowness is confirmed and the memory growth
is not yet reproduced. **One session at most:** if it still cannot be reproduced, add a hard limit that
blocks, never passes, and move on.

### 4.2 Phase 2 — `heavy` on homelab, MBA as fallback

- **Run:** `heavy [--db VERSION] [--mq] [--bring PATH] [--here] -- <command>` from any folder of a
  repo. Files travel as snapshot commits machine to machine (`port-driver.py`'s method, shared, not
  copied), never through GitHub. Exit code, output and any `--bring` files come back.
- **One queue per machine,** used by sessions on the MBA and sessions already on homelab alike.
- **Limits:** three or four slots, chosen by running real suites together. Every job has a hard memory
  limit, so one job cannot starve the others or the home automation service on that machine.
- **Own folder per running job.** Idle folders and the Go, npm and uv caches are reused, so a second
  run does not reinstall. Old folders are pruned by size.
- **Own database per run:** `--db` starts a throwaway Postgres of that version, `--mq` a throwaway
  RabbitMQ, sets the variables the repo's tests read, and removes both afterwards: pass, fail or
  killed. Skill text stops telling lanes to start their own.
- **Survives the lid:** the job runs detached. A dropped connection reattaches, submitting the same
  job again joins the one running, and `heavy result <id>` returns a finished one later.
- **Stops when told:** a cancel or timeout ends the remote job, its children and its containers.
- **Never misleading:** a queue failure has its own exit code and message, so it cannot be read as a
  failed test. Files left behind (ignored, or secret-looking) are named. Only listed variables travel,
  because the caller's may point at the laptop.
- **Fallback:** homelab unreachable, or `--here`: the MBA, one at a time.
- **Told, not forced:** `/plan`, `/concurrency`, `/review` and the lane brief say to use it for big
  tests and builds. Every run is logged with its wait, time and peak memory.
- **No config:** every command runs locally, as today (teammates).
- **Runners are interchangeable:** nothing in the queue assumes homelab, because phase 3 adds an AWS
  machine as another runner.

### 4.3 Phase 3 — AWS on demand

The reason this is a scope and not a script (Alex, 2026-12-25): capacity that does not depend on where
the laptop is or whether homelab is up.

- **When:** Alex asks for it, a job has waited 10 minutes, or homelab is unreachable. In the last two
  cases `heavy` tells the session to ask Alex, with this month's cost so far. Nothing starts without a
  recorded yes, which covers that machine until it has been idle for 30 minutes. A no means wait, or
  the MBA one at a time if homelab is down.
- **Up and down:** `heavy vm up | status | down`. It runs only tests and builds: no agents, no logins.
- **Its end is arranged before it starts.** AWS itself is told when to remove the machine, before launch, so no
  crash, frozen machine or closed laptop can leave it running. It also ends when idle.
- **Spending cap:** one machine at a time, enforced by AWS. Hours are recorded in the AWS account, not on a
  laptop. A start reserves the machine's maximum age first and is refused if that passes the cap, or if
  the record cannot be read.
- **Results outlive the machine:** kept in the account for 7 days.
- **Private config:** account profile, region, machine type, cap, idle time and maximum age are read
  from dev-workbench. None of them appears in this repo, and no config means no AWS.

### 4.4 Phase 4 — `/verify` through the queue

- `verify-run.py` sends its rows through `heavy`, and records which machine ran each. Rows needing this
  Mac (AWS login, local browser) stay local. Linux is the result that counts.
- **Always a clean copy of the reviewed commit.** Today a checkout already at that commit runs in
  place with its uncommitted edits, so a row can pass on code nobody committed.
- A queue failure is recorded as inconclusive, never as a pass or a fail.

## 5. Architecture

```
 session on MBA    session on homelab    verify-run.py
        \                  |                 /
         +---------- heavy -- <command> ----+ <--- dev-workbench config (private)
                           |
                      pick a runner
          +----------------+------------------+
          |                |                  |
     homelab2026      AWS machine         MBA, one at a time
     3-4 slots        only after a yes    homelab down and no AWS,
          |           ends itself         or --here
          |                |
          +---- each job --+---> own folder, memory limit, own Postgres / RabbitMQ
```

How each part works, and what was tested: `artifacts/design.md`.

## 6. What Already Exists

- `ai-skills/scripts/port-driver.py` — exact snapshot, transfer and hash check between machines
- `ai-skills/scripts/verify-run.py` — runs rows; `Pins` builds a worktree at the reviewed commit
  (`9eb10d6f`)
- `ai-skills/scripts/placement.py` — machine and account headroom
- `dev-workbench/config/accounts/accounts.tsv` — the pattern for private per-machine config
- homelab2026: 12 cores, 16 GB, Docker, Go, Node, uv, golangci-lint; `pnpm` is missing

## 7. Table Identity Map

No product table write or DDL — Step 4.5 N/A.

## 8. Inherited TO-DOs

| TO-DO item | Origin section | In / Out | Phase | Why |
|---|---|---|---|---|
| `verdict-gate.py` memory blowup | 2026-10-06, homelab | In | 1 | Alex, 2026-12-25: fold it in |
| The runner executes a row in `~/Projects/<repo>` whatever branch that checkout is on | WellMed 162 | In (auto) | 4 | `9eb10d6f` fixed it for another commit; the same commit still runs in place with uncommitted edits. Phase 4 closes the rest |
| `finish-table.py` accepts a private-repo row in a public scope | scope 10 | Out | — | Unrelated to running work. Stays in `TO-DO.md` |
| `repo-graph-check.py` reads the main checkout, not the worktree | kalpa-iris scope 10 | Out | — | Unrelated. Stays in `TO-DO.md` |

## 9. NOT in Scope

- Who reviews and judges, at which model and effort: the "Codex voices" scope, next.
- Where drivers and lanes run: Alex decides per case (`/port-to-homelab`).
- Forcing sessions through `heavy` with a hook. Decide after measuring phase 2.
- Agents on the AWS machine.
- Shared database servers: eight idle containers use about 115 MB together and a new one is ready in
  under a second, so sharing saves nothing and risks clashes.
- Keeping a failed run's database for inspection.

## 10. Skill Sequence

| # | Skill | Apply? | When | Notes |
|---|---|---|---|---|
| 1 | /plan-ceo-review | DONE | 1st | `artifacts/ceo-review.md` |
| 2 | /plan-eng-review | DONE | 2nd | `artifacts/design.md`. Queue, detached runs, AWS teardown and spending cap |
| 4 | /plan-devex-review | OPTIONAL | 2nd | It is a command agents and people type |
| 5 | /investigate | YES | Phase 1 | Root cause of the memory growth |
| 9 | /review | YES | Each phase | |
| 17 | /document-release | OPTIONAL | Last phase | `/closeout` already syncs the docs |
| 18 | /retro | OPTIONAL | After | |

N/A x11 — no browser or UI surface (3, 6, 7, 8, 11, 13, 15), `/health` and `/qa-only` covered by the
finish conditions, `/devex-review` (no public docs), `/ship` not in use.

## 11. Key Decisions Captured

Alex, 2026-12-25:

- Aim at every heavy test and build, not only `/verify`. Sessions are told first, not forced.
- AWS is the point of this scope; it follows the queue directly.
- homelab2026 may use most of its 16 GB. It is almost never unreachable.
- When it is full, expand to an AWS machine after a conversation, up and down as needed, under a
  monthly cap. The MBA is a poor fallback because the lid closes; it is used, one job at a time,
  only when homelab is down and the answer to AWS is no.
- AWS account and budget come from dev-workbench config.
- Test data may live on homelab. Linux decides when Linux and Mac disagree.
- Every run gets its own Postgres and RabbitMQ, removed afterwards even when it fails.
- Teammates without a homelab run everything locally.
- No success threshold: improve step by step.
