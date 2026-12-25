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

1.2 Measured on the MBA over 7 days (2026-12-17 to 12-24, foreground elapsed time, not CPU):

| Work | Hours |
|---|---|
| Go tests, builds, lint run directly by sessions | 12.6 |
| Codex review and judging (the model runs remotely) | 10.1 |
| Node tests and builds | 8.1 |
| Python tests | 4.5 |
| `verify-run.py` | 2.9 |
| `docker run` | 0.4 |

Two or more ran at once for about 8 of those hours. So `/verify` alone is about a tenth of the
work that isn't Codex: the queue has to serve every session, and `/verify` is one caller.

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
is not yet reproduced.

### 4.2 Phase 2 — `heavy` on homelab, MBA as fallback

- **Run:** `heavy [--bring PATH] [--here] -- <command>` from any folder of a repo. Files travel as
  snapshot commits machine to machine (`port-driver.py`'s method, shared, not copied), never through
  GitHub. Exit code, output and any `--bring` files come back.
- **Survives the lid:** the job runs detached on the runner. A dropped connection reattaches;
  `heavy result <id>` returns a finished job's output later.
- **Queue:** a slot count and a memory floor per machine, from config. Jobs over that wait in order.
- **Fallback:** homelab unreachable, or `--here`: run on the MBA, one at a time.
- **Warm:** work folders and the Go, npm and uv caches are kept per repo, so a second run does not
  reinstall. Old folders are pruned by size.
- **Told, not forced:** `/plan`, `/concurrency`, `/review` and the lane brief say to use it for big
  tests and builds. Each run is logged, so use and time saved can be measured before any hook.
- **No config:** a machine without the private config runs every command locally, as today
  (teammates).

### 4.3 Phase 3 — shared databases, and `/verify` through the queue

- **Postgres:** one long-lived server per version on homelab. `heavy --db` gives a run its own new
  database, sets `TEST_PG_DSN` and the repo's other names for it, and drops it afterwards, pass or
  fail.
- **RabbitMQ:** one shared server, one virtual host per run.
- **Least certain part:** about a dozen repos have code that creates its own databases, and roles are shared
  across a whole server. Two such runs could collide. Each repo is tried with two runs at once; one
  that collides gets a private `--rm` container per run instead, set in config.
- **`/verify`:** `verify-run.py` sends its rows through `heavy` at the pinned commit. Records gain
  the machine that ran them. Rows needing this Mac (AWS login, local browser) stay local. Linux is
  the result that counts.
- Per-scope test containers go away: skill text stops telling lanes to start them.

### 4.4 Phase 4 — AWS on demand

- **Ask first:** when a job has waited 10 minutes, or homelab is unreachable, `heavy` tells the
  session to ask Alex. A yes covers that machine until it is idle for 30 minutes. A no means wait,
  or the MBA one at a time if homelab is down.
- **Up and down:** `heavy vm up | status | down`. The machine runs only tests and builds: no agents,
  no logins. It deletes itself when idle, and at a fixed maximum age even if the laptop never
  comes back.
- **Spending cap:** the tool keeps its own ledger of hours and refuses to start past the monthly cap.
  A machine already running counts its maximum age against the cap before it starts.
- **Private config:** account profile, region, machine type, cap and idle time are read from
  dev-workbench. None of them appears in this repo, and no config means no AWS.

## 5. Architecture

```
 session / lane / verify-run.py
            |
      heavy -- <command>
            |
   +--------+---------- reads ----> dev-workbench config (private)
   |  pick a runner
   v
 homelab slots free? --yes--> homelab2026 --+--> shared Postgres (one db per run)
   |                                        +--> shared RabbitMQ (one vhost per run)
   no: wait in order
   |
   +-- 10 min, or unreachable --> ask Alex --yes--> AWS machine (deletes itself)
                                      |
                                      no --> wait, or MBA one at a time
```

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
| The runner executes a row in `~/Projects/<repo>` whatever branch that checkout is on | WellMed 162 | In (auto) | 3 | Looks fixed by `9eb10d6f`; confirm while changing the same code, cite the commit |
| `finish-table.py` accepts a private-repo row in a public scope | scope 10 | Out | — | Unrelated to running work. Stays in `TO-DO.md` |
| `repo-graph-check.py` reads the main checkout, not the worktree | kalpa-iris scope 10 | Out | — | Unrelated. Stays in `TO-DO.md` |

## 9. NOT in Scope

- Who reviews and judges, at which model and effort: the "Codex voices" scope, next.
- Where drivers and lanes run: Alex decides per case (`/port-to-homelab`).
- Forcing sessions through `heavy` with a hook. Decide after measuring phase 2.
- Agents on the AWS machine.
- Keeping a failed run's database for inspection.

## 10. Skill Sequence

| # | Skill | Apply? | When | Notes |
|---|---|---|---|---|
| 1 | /plan-ceo-review | YES | 1st | Challenge the premise and the phase order |
| 2 | /plan-eng-review | YES | 2nd | Queue, detached runs, shared-server isolation, spending cap |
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
- homelab2026 may use most of its 16 GB. It is almost never unreachable.
- When it is full, expand to an AWS machine after a conversation, up and down as needed, under a
  monthly cap. The MBA is a poor fallback because the lid closes; it is used, one job at a time,
  only when homelab is down and the answer to AWS is no.
- AWS account and budget come from dev-workbench config.
- Test data may live on homelab. Linux decides when Linux and Mac disagree.
- A failed run's database is not kept. RabbitMQ is shared too.
- Teammates without a homelab run everything locally.
- No success threshold: improve step by step.
