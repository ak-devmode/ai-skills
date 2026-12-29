# Progress: Heavy work queue

## Index record

Script-owned (`plans-index.py`); PLANS-INDEX.md is rendered from it.

<!-- plans-index:begin -->
| # | Status | Folder | Description | Created by |
|---|---|---|---|---|
| 12 | ✅ Done (2026-12-28) ⚠ verify failed p2-scope-deliverables, heavy-tests, heavy-db-tests, heavy-week-1, database-trial, slots-measured, p3-scope-deliverables, review:ai-skills — accepted by Alex, see TO-DO.md | `archive/12-heavy-work-queue/` | Adds one command, `heavy`, that runs any big test or build on homelab2026 with the caller's exact files and returns its output and exit code, so the MBA stops slowing down when several agents work at once. Each run gets its own throwaway Postgres and RabbitMQ. When Alex asks, or homelab is full or unreachable, an AWS machine starts after a yes, deletes itself when idle, and stays under a monthly cap kept in private config. `/verify` then runs its checks through the same queue. It starts by fixing the `verdict-gate.py` memory growth that once starved homelab. | Alex |
| 12.1 | ✅ Done (2026-12-25) — growth already fixed by #34/#35; evidence and regression test added | `archive/12-heavy-work-queue/` | Phase 1 — verdict-gate.py stops eating memory: cause, bound and a regression test. | Alex |
| 12.2 | ✅ Done (2026-12-28) — merged, in use and measured; Alex accepted the final check with two small gaps left, both in TO-DO.md ⚠ verify advisory: 7 blocked — see artifacts/verify-12.2-report.md | `archive/12-heavy-work-queue/` | Phase 2 — heavy on homelab: queue, limits, reattach, own database per run, MBA fallback; sessions told to use it, then measured. | Alex |
| 12.3 | ✅ Done (2026-12-28) — merged and live; Alex accepted that a machine frozen within seconds of a job's end loses that result ⚠ verify advisory: 1 blocked — see artifacts/verify-12.3-report.md | `archive/12-heavy-work-queue/` | Phase 3 — AWS on demand: ask first, delete when idle, monthly cap, settings in private config. | Alex |
| 12.4 | ✅ Done (2026-12-28) — merged (#74); /verify tests a clean copy, long checks go through heavy | `archive/12-heavy-work-queue/` | Phase 4 — /verify through the queue, always on a clean copy of the reviewed commit. | Alex |
<!-- plans-index:end -->

## Operating Contract (pinned — survives compaction; re-read on every resume)
1. Scope↔code mismatch = STOP, investigate in-context, report before proceeding.
2. Re-validate each phase's surface against live code before entering it; raise
   gaps in batched blocks, not per-step.
3. Wrap + commit + check in at every phase boundary; progress updates land more
   frequently than boundaries (compaction defense). This file alone must be
   sufficient for a cold context to resume.
4. This repo is public: no AWS account, region, budget, host address or credential in it.
5. AWS writes (roles, machines) need Alex: hand over the command, never work around a refusal.
6. Tests of this tool use throwaway repos and folders, never real project memory or databases
   (2026-12-25: a test move restored notes Alex had deleted).

## Resume Context
**Scope:** ~/Projects/ai-skills/plans/12-heavy-work-queue/scope.md
**Last action:** All four plans complete; Alex accepted 12.2's final check as reported (2026-12-28)
**Next action:** none; archived by `/closeout` 2026-12-28
**Open blockers:** none
**Key files changed:** scripts/heavy.py, scripts/snapshot_lib.py, scripts/port-driver.py (merged to `main`, PR #60)

---

## Decisions Log
- (2026-12-25) One `heavy` command for every caller, because `/verify` is under a tenth of the measured non-Codex work.
- (2026-12-25) Phase 1 is the `verdict-gate.py` fix: homelab must be safe before it takes more.
- (2026-12-25) CEO review, Alex: AWS stays, it is the point of the scope; moved to phase 3, right after the queue.
- (2026-12-25) CEO review, Alex: a throwaway Postgres and RabbitMQ per run, not shared servers.
- (2026-12-25) CEO review, Alex: all queue safeguards added; phase 1 limited to one session.
- (2026-12-25) AWS settings live in dev-workbench; without them the tool never touches AWS.
- (2026-12-26) Alex: land 12.1, start 12.2 (flips it to Ready to execute).
- (2026-12-26) Containers get their label and limit from a per-job Docker socket, not design.md §4's `docker` wrapper: testcontainers bypasses a wrapper, and one mechanism covers both.
- (2026-12-25) Alex: 12.1 runs reduced. #34/#35 (2026-11-28/29) had already bounded the gate, which the scope missed; what is left is the evidence and the regression test.
- (2026-12-27) Alex: run the remaining phases now. Measuring `heavy` (12.2 Task 2.7) comes at the end, to validate the effort; it blocks nothing.
- (2026-12-28) Alex: the AWS machine goes in the other account, in its normal network. The first setup went to the wrong one (Claude's proposal). The private config names it.
- (2026-12-28) Alex: the machine gets a subnet of its own there, behind the network's existing NAT gateway; no inbound access.
- (2026-12-28) Alex: low-risk work where errors are fine, so no unnecessary redundancy in the AWS part. One subnet, one zone, one rule keeping it off the other servers. Replaces design.md §7's second "go to zero" 15 minutes after the first: only the one at maximum age and the daily one stay.
- (2026-12-28) Alex: the first account's setup stays, simplified the same way and dormant, to offer to Hamzah when needed.

---

## Progress Log

| Date | Skill/Action | Status | Notes |
|------|--------------|--------|-------|
| 2026-12-25 | /scope | Done | Scope created — four phases, homelab queue then databases then AWS |
| 2026-12-25 | Finish table | Approved | Revision 1, by Alex |
| 2026-12-25 | /plan-ceo-review | Done | 10 findings, all settled; Codex agreed on 8; `artifacts/ceo-review.md` |
| 2026-12-25 | /plan-eng-review | Done | 10 Codex findings accepted; design in `artifacts/design.md`; limits, clean-up and private modules tested on real machines |
| 2026-12-25 | /plan 12.1 | In progress | Growth already fixed by #34/#35; regression test added |
| 2026-12-25 | /plan | Done | 12.1-heavy-work-queue-PLAN.md complete — evidence and regression test; nothing deferred |
| 2026-12-28 | /plan | Done | 12.3-heavy-work-queue-PLAN.md complete — merged and live (ai-skills #73, dev-workbench #19) |
| 2026-12-28 | /plan | Done | 12.4-heavy-work-queue-PLAN.md complete — merged (#74) |
| 2026-12-28 | /plan | Done | 12.2-heavy-work-queue-PLAN.md complete — merged, in use and measured (#60, #76, dev-workbench #12); final check accepted by Alex with 7 blocks. TODOs extracted to TO-DO.md |
| 2026-12-28 | /closeout | Done | ARCHITECTURE.md and CLAUDE.md updated, open checks and four evidence gaps in TO-DO.md, scope archived. 12.1's and 12.2's "never reviewed" blocks are other work on `main`; not carried over. Full suite on homelab2026: 1101 run, 2 failed, both pass alone; in TO-DO.md |

---

## Human Steps

| Step | Status | Notes |
|------|--------|-------|
| Approve the finish table | [x] Done | Alex, 2026-12-25, revision 3 |
| Run the one-time AWS setup script | [x] Done | Alex, 2026-12-28, both accounts; the second stays dormant |

---

## Plans
| # | Plan File | Phase | Status | Notes |
|---|-----------|-------|--------|-------|
| 12.1 | 12.1-heavy-work-queue-PLAN.md | Phase 1 — `verdict-gate.py` memory | Done | verify PASS 2026-12-25; merged in PR #58 |
| 12.2 | 12.2-heavy-work-queue-PLAN.md | Phase 2 — `heavy` on homelab | Done | #60, #76, dev-workbench #12; verify accepted by Alex with 7 blocks |
| 12.3 | 12.3-heavy-work-queue-PLAN.md | Phase 3 — AWS on demand | Done | #73, dev-workbench #19 |
| 12.4 | 12.4-heavy-work-queue-PLAN.md | Phase 4 — `/verify` through the queue | Done | #74 |

---

## PR block

Script-owned (`ship.py prblock`): `/plan` adds a row per PR it opens, `/promote` updates the
level cells at each level boundary. Do not hand-edit rows. The level columns must match the
project's ship.toml `ladder`; for a ladder other than develop/staging/main, change the header and
separator before the first row (`/promote` refuses a block missing a ladder level).

<!-- ship:prblock:begin -->
| Repo | PR | Unit | Title | develop | staging | main |
|---|---|---|---|---|---|---|
| ai-skills | #58 | 12.1 | test: [verdict-gate] memory and time ceilings on a large scope | - | - | - |
| ai-skills | #60 | 12.2 | feature: [scope 12.2] heavy: big tests and builds run on homelab through one queue | - | - | - |
| dev-workbench | #12 | 12.2 | feature: heavy: homelab's slots and limits | - | - | - |
| ai-skills | #73 | 12.3 | feature: heavy can use one AWS machine on demand | - | - | - |
| dev-workbench | #19 | 12.3 | feature: settings and approval hook for heavy's AWS machine | - | - | - |
| ai-skills | #74 | 12.4 | feature: /verify tests a clean copy of the commit, and sends long checks through heavy | - | - | - |
| ai-skills | #76 | 12.2 | fix: heavy names every secret-looking file it leaves behind | - | - | - |
<!-- ship:prblock:end -->

---

## Artifacts
- artifacts/review-12.1-r1.md, artifacts/review-12.1-r2.md, artifacts/verify-12.1-report.md

---

## Plan 12.1: verdict-gate.py stops eating memory

### Resume Context (Plan 12.1)
**Last action:** Plan complete — 5/5 tasks done, commits `baac618`, `e2d897a` on `fix/12-verdict-gate-memory` (2026-12-25)
**Next action:** none; landed in PR #58 (`11459e8`), 2026-12-26
**Open blockers:** none

### Session: 2026-12-25

#### Phase 0: Pre-flight ✅ DONE
- Paths resolve. Status flipped to Ready to execute on Alex's yes. Repo Graph: ai-skills advanced (scope docs and
  two unrelated fixes); dev-workbench had one uncommitted `settings.json`, not touched here, accepted by Alex.
- Scope/code mismatch found and reported before work: the fix was already on `main`.

#### Task 1.1: Reproduce and find the cause ✅ DONE
Cause: `landed_lib.py`'s squash search diffs each fix that is not on the trunk against trunk commits, and the
code of 2026-10-06 memoized every raw diff and `log -p` text. #34 stopped that and capped each search (1,500 git
calls, 30 s, then a block); #35 streams git output. Measured on homelab, landed cache off, hard memory caps:

| Archived scope | 2026-10-06 code (`e867cda`) | Current code (`c4427d6`) |
|---|---|---|
| 149-fail-loud-sweep | 1,542 MB, 21 s | 280 MB, 28 s |
| 156-padma-mcu-config-seeding | 1,475 MB, 13 s | 196 MB, 5 s |

All 66 archived scopes with a finish table (kalpa-docs, iris-docs, ai-skills, pmg-docs): current peak 280 MB or
less, none cut off. The original 7.5 GB itself was not reproduced; 1.5 GB was the most the old code reached here.

#### Task 1.2: Bound it ✅ DONE (no code change; #34/#35 are the fix)
Failed checks compared one by one, the commit before #34 (`af8a40a^`) against current, all 66 scopes:

| Scopes | Before | After | Why |
|---|---|---|---|
| 63 | same exit code, same failed checks | same | — |
| 170 | 6 more `rereview` blocks | gone | `f81a0cf` (2026-12-06): each later review is read on its own. Still blocked by 5 others |
| iris 16, 18 | table refused (exit 3) | evaluated, blocked | whole-scope owners (`16`) are now a legal unit |

- 149 had 118 failed checks on 2026-10-06 and 144 now. Not the search limit: before #34, now, and now with no
  limits all give 144, with the same 80 unmerged fixes. The extra 26 are `rereview` rows from gate-rule changes
  made 2026-10-06 to 2026-10-26 (11 then, 32 at `17cb4d9`, 37 from `dc48248`).

#### Task 1.3: Regression test ✅ DONE
- **Files modified:** scripts/tests/test_verdict_gate_limits.py
- Synthetic scope (4 unmerged fixes, 8 trunk commits rewriting a 2 MB file): 72 MB now, 344 MB before #34, ceiling
  150 MB and 60 s. Second test: a fix that did land blocks when the search is cut short.
- Both fail on `af8a40a^` and pass now, on the Mac and on homelab. Full suite on homelab: 907 tests, 0 failures.

#### Task 1.R: Review ✅ DONE
- Codex, full mode, 2 rounds, both SHIP: artifacts/review-12.1-r1.md, artifacts/review-12.1-r2.md. No rejections, no accepted nits.
- 12.1-r1-01 fixed `e2d897a`: only the first fix searched the trunk; now all four do.
- 12.1-r1-02 fixed `e2d897a`: a timeout left git children running; it now kills the process group.

#### Task 1.V: Verify ✅ DONE
- PASS, 6 of 6 checks, codex judge, 0 blocks: artifacts/verify-12.1-report.md
- Nothing deferred to TO-DO.md.

---

## Plan 12.2: heavy on homelab, MBA as fallback

### Resume Context (Plan 12.2)
**Last action:** Plan complete — all tasks done; Alex accepted the final check as reported (2026-12-28)
**Next action:** none; what it left open is in plans/TO-DO.md
**Open blockers:** none
**Worktrees:** ~/.herdr/worktrees/ai-skills/feature-12-heavy-work-queue (code) · ~/Projects/dev-workbench.worktrees/heavy-config (config, branch `feature/12-heavy-config`); both clean and merged,
  kept for fixes the measuring turns up

### Session: 2026-12-26

#### Phase 0: Pre-flight ✅ DONE
- Inputs exist. Repo Graph: both repos advanced; nothing in the drift touches 12.2's inputs.
- Checked on homelab: one systemd slice with swap 0 and `memory.oom.group` stops a job and its Postgres together,
  and both are gone after clean-up.

#### Task 2.2: Share the snapshot code ✅ DONE
- **Files modified:** scripts/snapshot_lib.py (new), scripts/port-driver.py
- `port-driver`'s 20 tests pass unchanged. Commit `c7502bb`; it also stopped taking the repo's index lock (`fac6727`).

#### Task 2.1: Config and its reader ✅ DONE
- **Files modified:** dev-workbench config/heavy/heavy.toml (`8c56b56`), scripts/heavy.py
- No config: the command runs in place and returns its code (`test_no_config_runs_in_place`).

#### Task 2.3: Run, queue, reattach, stop ✅ DONE
- **Files modified:** scripts/heavy.py, scripts/tests/test_heavy.py, scripts/tests/_heavy.py, scripts/tests/fake_ssh.py (`fac6727`)
- 25 tests pass on the Mac and on homelab. First real run from the Mac: 3.8 s round trip.
- Tests keep their own parent slice: the first version set its tiny cap on the real `heavy.slice`.

#### Task 2.4: Own database per run ✅ DONE
- **Files modified:** scripts/heavy.py, scripts/tests/test_heavy_services.py, artifacts/database-trial.md (`cc91b79`)
- Backbone (207 packages) and consultation (73) pass, both at once. Containers are gone after pass, fail and kill, and
  after a killed supervisor. Memory limit tested for real on homelab: job and database stop together.
- `--mq` is RabbitMQ 3.13, as in CI: version 4 fails a consultation test. `--db` turns Postgres's disk syncs off.

#### Task 2.6: Tell the sessions ✅ DONE
- **Files modified:** plan/SKILL.md §6.3.1 (the rule), concurrency, review and herdr SKILL.md (point to it), scripts/README.md,
  docs/agent/key-files.md, CLAUDE.md, .env.example (`5e092f2`). Lint clean. Live only once merged.
- `scripts/lane-brief.py` only copies files, so the lane text went into `/concurrency`'s brief.
- `pnpm` 10 installed on homelab (`mise use -g pnpm@10`).

#### Task 2.5: Choose the slot count ✅ DONE
- **Files modified:** artifacts/slot-test.md; dev-workbench config/heavy/heavy.toml (`97ccdfb`: 7,000 MB per job, 11,000 together)
- Three slots. Four finished the same four suites in 234 s instead of 246 s. Home Assistant's slowest answer: 0.012 s
  with three, 0.276 s (once) with four.
- **Issue, in wellmed-backbone, not changed here:** `TestSetPatientPhotos_AuditsEveryWriteCall` failed once in three runs. It sorts
  audit rows by ID, and `GenerateUlid` uses new random bits per call, so two rows of one millisecond sort at random.
  `--db` turns disk syncs off, so rows land closer together and this may show more often than in CI.

#### Task 2.R: Review, round 1 (codex)
- dev-workbench: SHIP, no findings (artifacts/review-12.2-r1.md). ai-skills: 15 findings, 5 blocking (artifacts/review-12.2-r2.md).
- **Files modified:** scripts/heavy.py, scripts/tests/{_heavy,fake_ssh,test_heavy,test_heavy_services}.py, plan and concurrency SKILL.md,
  scripts/README.md (`43e986f` two jobs starting at once; `5667299` the findings). Each regression test fails on the old code.
- Repos with submodules or Git LFS are refused by `heavy` (today only kalpa-sales). `port-driver.py` is unchanged: it has the same gap.
- Rejected: fresh folders for every run. scope.md reuses idle folders; leftover `.env`-like files are now deleted before each run.

#### Task 2.R: Review, round 2 (codex) ⏸️ WAITING_HUMAN
- 4 findings, 1 blocking (artifacts/review-12.2-r3.md), all gaps in round 1's fixes; `[CASCADE]` on scripts/heavy.py, so patching stopped.
- 12.2-r3-01: when the start time of a process cannot be read, its number is still trusted. 02: leftover `.env` files inside a fully
  ignored folder survive. 03: a `GOWORK` variable still points Go at the caller's files. 04: one README line on exit 75.
- **Proposed reframe for 01:** no process stops a job by its number. The job's own process holds a file lock while it lives, watches for
  cancel and timeout, and ends its own group. Deletes `born()`, the `born` file and all signalling by saved number. 02 to 04 are
  one-line corrections and need no new design.

### Session: 2026-12-27

#### Task 2.R: Reframe built ✅ DONE
- Alex, 2026-12-27: redesign. **Files modified:** scripts/heavy.py, scripts/README.md, scripts/tests/{_heavy,test_heavy,test_heavy_services}.py
  (`19e8f87`). Without systemd a job's first process holds a lock and ends its own group; `--here` servers are owned by a lock too.
- 12.2-r3-02 differs from the reviewer's text: files in `node_modules`, `venv` and `site-packages` stay, or packages named
  `credential-…` would vanish between runs.
- 36 tests pass on the Mac; 49 on homelab. Four of the five new or extended tests fail on the old code; the fifth (cancel and timeout without a
  supervisor) passes on both, and guards the new way of stopping.

#### Task 2.R: Review, round 3 (codex) ⏸️ WAITING_HUMAN
- 2 findings, 1 blocking (artifacts/review-12.2-r4.md); round 3 of 3, so the loop stops here. No code changed since `19e8f87`.
- 12.2-r4-01 (blocking): on the Mac, if a job's first process is force-killed from outside, its children go on without a slot. This is the
  weak spot named to Alex before the redesign was chosen. 12.2-r4-02: `.env` files inside `node_modules` or `venv` stay between runs.
- **Proposed:** reject both with those reasons and accept.
- Full suite on homelab through `heavy` at `19e8f87`: 975 tests, 1 failure (`test_slow_drip_server…`, also at base).

#### Unplanned: Why homelab ran out of memory on 26 December
- Asked by Alex. **Files modified:** artifacts/homelab-capacity.md. One front-end lint (about 19 GB, calculated) plus this plan's own trial
  build (up to 4.8 GB). Slots and limits unchanged.

#### Task 2.R: Alex's answers, 2026-12-27
- Review round 3: both findings rejected as accepted limits; outcomes accepted by Alex.
- Each `heavy` job gets 4 of homelab's 12 cores: yes. In progress (new `cores` setting in heavy.toml).
- Lint limit: yes, and a PR to `develop`. Alex approved 2 workers; the PR uses 1, because 2 hit the 7,000 MB limit when re-run.

#### Task 2.R: Four cores per job, and its review ✅ DONE
- **Files modified:** ai-skills scripts/heavy.py, scripts/tests/{test_heavy,test_heavy_services}.py (`30acd45`, `baa3591`); dev-workbench
  config/heavy/heavy.toml (`b22fd3e`, `cores = 4`); artifacts/slot-test.md §4.
- Tests at `30acd45`: 50 pass on homelab, 36 on the Mac. `baa3591` changes comments only.
- Reviews 12.2-r5 (dev-workbench) and 12.2-r6 (ai-skills): SHIP. One finding, 12.2-r6-01: jobs can share processors when slots times cores
  exceed the machine's. Harmless, so the text was corrected, not the queue.
- `/verify 12.2` waits for Task 2.7: its `heavy-week-1` row needs days of use, and `/verify` stops after two runs.

#### Unplanned: wellmed-fe lint in one worker
- **Files modified:** wellmed-fe package.json (branch `fix/lint-one-worker`, PR #592 to `develop`, merged 2026-12-27 with `--admin`, on Alex's word). CI calls eslint itself, with
  `--concurrency auto`, and is not affected.

#### Unplanned: herdr on homelab restarted under its service
- Approved by Alex. `herdr server stop` timed out after 15 s; restarting the service then worked. 38 agents before and after, none was working.

#### Task 2.7: Use it and measure 🔄 STARTED 2026-12-27
- Merged on Alex's word: dev-workbench PR #12 (`8d72d00`), ai-skills PR #60 (`1ff07d8`). Pulled on the Mac and homelab; one job from each
  ran from the merged copies with the default settings.
- Sessions already open keep the skill text they loaded; new ones get the rule. Lanes get the lint fix when they update from `develop`.
- On Alex's word, homelab's wellmed-fe checkout and lanes a3 and a5 updated from `develop` (a5: local merge commit `e92c6549`, not pushed).
  Lanes a1, a2, a4 and a6 have uncommitted work and still have the old lint.

### Task Detail
- **2.1** `heavy.py` reads `$HEAVY_CONFIG`, else dev-workbench's `config/heavy/heavy.toml`, with `ship_lib`'s TOML reader. No file: the
  command runs in place, no queue.
- **2.2** `snapshot_lib.py` takes git, secret rules, tree hashes and the machine/transfer code out of `port-driver.py`. Code
  piped over ssh carries the library with it.
- **2.3** The runner half is copied to the runner by content hash. One supervisor process per job, outside the job's
  slice, holds a file lock while alive. The job writes its own exit code, so a dead supervisor loses nothing.
- **2.4** A per-job Docker socket adds the label and slice to every container the job creates, testcontainers included.
  `--db` and `--mq` start theirs the same way.
- Private Go modules: the versions the module graph names are copied into the runner's download cache; `GOPRIVATE` and
  `GOVCS=…:off` then make a missing one fail without a public lookup.

---

### Session: 2026-12-28

#### Task 2.7: Use it and measure ⏸️ WAITING_HUMAN (Alex reads the result)
- 30 hours of use instead of several days, by Alex's choice to finish the scope now. Result: artifacts/heavy-week-1.md.
- 128 jobs, none failed by the queue. Most heavy work still runs directly: 7.3 h on the Mac, 5.0 h on homelab2026, all but 0.1 h of it in sessions never told about `heavy`.
- wellmed-fe lanes a1, a2, a4, a6 on homelab2026 still lint with several workers; `develop` has the one-worker setting (#592), so they get it when they update. Not touched.

#### Task 2.7: Use it and measure ✅ DONE
- Alex read the result and approved the fix (2026-12-28): one short `heavy` section in the global CLAUDE.md, so sessions outside the planning skills know it too.
- **Files modified:** dev-workbench config/claude-code/CLAUDE.md (`2246f6b`, on `main`; live on the Mac and homelab2026). 8 lines that restate `/plan` §6.3.1; not sent through `/review`.
- Alex: AWS is the fallback when the others are queued. The section says so, and that starting it needs a yes. Once it is on, jobs that find the queue full go there by themselves.
- Not measured: whether use rises after this.

#### Task 2.V: Verify ⏸️ WAITING_HUMAN (run 1 of 2: 9 pass, 3 fail)
- Run `12.2-20261228T114558-ba55`, codex judge. Two causes: an ignored secret-looking file that no tracked file names was left behind without a word
  (design.md §4 says always named), and the cancel test did not force "while starting" and "while finishing" (design.md §8).
- Fixed on branch `fix/12-heavy-named-secrets`, not pushed: `595369d`, `f395ce7`. **Files modified:** scripts/heavy.py, scripts/tests/test_heavy.py.
  The new checks fail on the old warning code, on a start that ignores a cancel, and on a finish that lets a late cancel win.
- On homelab at `f395ce7`: test_heavy 36 and test_heavy_services 14 pass. At `595369d`: test_heavy_vm and test_port_driver pass.
- Review r7 SHIP, 1 finding (fixed); r8 DO NOT SHIP, 1 should-fix that reopens it: files in an ignored `credentials/` folder are not named, because the
  shared rule for "looks secret" knows only `secrets/` as a folder. Round 3 and cascade stops both fired; open until Alex answers.
- Alex 2026-12-28: not a blocker, get it to main. Merged as #76 (`ab3e064`), both machines updated; r8-01 is in TO-DO.md (recorded `accepted`: the tool refuses `deferred` before round 4).
- Run 2 of 2, `12.2-20261228T122710-a249`: 6 pass, 2 fail, 4 inconclusive. It ran on local branch `verify/12.2` (`8913bb3`): 12.2's own commits plus the two fixes,
  same patch ids as on `main`, because `main` by then held 12.3, 12.4 and other work. Worktree ~/.herdr/worktrees/ai-skills/verify-12.2, kept until closeout.
  - Fail (two checks, one cause): a file inside an ignored folder that a tracked file names is not named. Only the warning is missing.
  - Inconclusive: RabbitMQ clean-up after a kill has no test of its own (the kill tests start Postgres only).
  - Inconclusive: heavy-week-1, database-trial, slots-measured. This judge could not reach homelab2026's records; run 1's judge read them and passed all three. Artifacts unchanged.
  - The gate also says "commits in range were never reviewed": it reads all of `main` since 12.2's base. 12.2's own commits are covered by r2 to r8.

#### Task 2.V: Verify ✅ DONE (gate accepted by Alex as reported, 7 blocks, advisory)
- Alex, 2026-12-28: accept, mark Done, close out. The missing warning and the RabbitMQ kill test go to plans/TO-DO.md. No third run.

## Plan 12.3: AWS on demand

### Resume Context (Plan 12.3)
**Last action:** Plan complete — 7/7 tasks done; merged 2026-12-28 (ai-skills #73, dev-workbench #19)
**Next action:** none here. For the closeout: the new subnet and rules go into pmg-docs `infrastructure/pbmc-vpc-system-map.md`
**Open blockers:** none; starting a machine needs Alex's yes each time
**Worktrees:** ~/.herdr/worktrees/ai-skills/feature-12-heavy-aws (code) · ~/Projects/dev-workbench.worktrees/heavy-aws (settings), both on
  `feature/12-heavy-aws`

### Session: 2026-12-27

#### Phase 0: Pre-flight ✅ DONE
- Repo Graph: both repos read "diverged" only for uncommitted files outside this plan (scope 11's review notes; one line in dev-workbench's
  settings.json). Nothing in them touches 12.3. Status set to Ready to execute on Alex's word.

#### Task 3.1: One-time setup ⏸️ WAITING_HUMAN
- **Files modified:** ai-skills scripts/heavy-vm.yaml, scripts/heavy_vm.py (`setup`), scripts/tests/test_heavy_vm.py (`221c9fa`); dev-workbench
  config/heavy/heavy.toml `[aws]` (`edead9d`); `~/cc/heavy-aws-setup.sh`.
- One CloudFormation stack. It has its own network, since the account has no default one. Its machine role is narrower than AWS's standard
  one, which can read every stored parameter in the account.
- Checked: AWS's template validation, cfn-lint, 5 tests with a stand-in AWS, and that Alex's login may do each step. Nothing was created.
- Account, machine and cap are proposals in the private config; Alex accepts them by running the script.

### Session: 2026-12-28

#### Task 3.1: One-time setup, moved to another account ⏸️ WAITING_HUMAN
- **Files modified:** ai-skills scripts/heavy-vm.yaml, scripts/heavy_vm.py, scripts/tests/test_heavy_vm.py (`c97a5fd`); dev-workbench
  config/heavy/heavy.toml (`a6c5931`); `~/cc/heavy-aws-setup.sh`; a removal script in `~/cc/`.
- Alex ran the first setup on 2026-12-27; it completed without errors, but in the wrong account. No machine ever started there and its
  bucket is empty. Its stack is to be removed.
- The network is now an existing one, named in the private config, and production servers share it. The machine's firewall rules allow
  nothing in, and out to public addresses only, so a test cannot reach those servers' private addresses.
- Checked: AWS's template validation in the new account, cfn-lint, 6 tests, and that Alex's login may do each step.

#### Task 3.1: A subnet of its own ⏸️ WAITING_HUMAN
- **Files modified:** the same four files (ai-skills `6b93100`, dev-workbench `03c6963`). Replaces the entry above's public subnets and firewall list.
- One closed-off subnet in the shared network: no public address, nothing in, out only through the existing NAT gateway. The subnet's own
  network rules refuse every private address both ways. One zone only: if AWS has no machine free there, the start fails.
- Known cost: test traffic leaves from the same public address as the real servers, and AWS charges for data through the gateway.
- Checked: AWS's template validation, cfn-lint, 6 tests. Not run yet.

- Then trimmed to one deny rule instead of six (`c0fbdd0`), at Alex's word; checked the same way.
- The first account's stack is not removed after all. Its settings are a second file, `heavy-kalpa.toml` (`db59640`), that `heavy` never reads;
  `~/cc/heavy-aws-setup-kalpa.sh` applies them. Hamzah's use of it needs their public key and a check of their AWS login.

#### Task 3.1: One-time setup ✅ DONE
- Alex ran both setups on 2026-12-28; read back from AWS: right networks, routes and rules, one daily end each, no machine.

#### Task 3.2: Prove the two unproven parts ✅ DONE
- **Files created:** artifacts/aws-live-run.md. Both hold. A frozen machine was gone 4 min 56 s after its arranged end; in nine races of four
  writers exactly one won. Nothing was left behind.
- Alex's "instance down" alert fired during the test; Alex is turning it off for this machine.

#### Task 3.3: Up, status, down, hours ✅ DONE
- **Files:** ai-skills scripts/heavy_vm.py, heavy-vm-setup.sh, tests/test_heavy_vm.py, tests/fake_aws.py, tests/fake_ssh.py, tests/_heavy.py (`03ab2eb`);
  dev-workbench config/heavy/heavy.toml, heavy-kalpa.toml (`d0a3c1b`).
- Every AWS row of design.md §8 that needs no real machine has a test against a stand-in AWS, a kill after each call included. 26 tests pass.
- Simpler than design.md §7: files come from the caller, not from homelab; one arranged end, not two. The daily end can cut a night run short.

#### Task 3.4: The conversation ✅ DONE
- **Files:** ai-skills scripts/heavy.py, heavy-vm-gate.py, plan/SKILL.md, scripts/README.md, docs/agent/key-files.md, .env.example; dev-workbench
  config/claude-code/settings.json (the hook, live only once merged).
- Jobs go to the AWS machine only while the queue is full or unreachable. After ten minutes of waiting `heavy` says what to ask, with the
  month's cost. A start needs a yes: typed in a terminal, or through the hook, which writes a one-use yes into the command Alex approves.
- Not tried yet: the hook in a live session. It needs the merge.

#### Task 3.5: Live run, first start ❌ FAILED (2026-12-28, to be retried)
- The machine started, its setup failed, and it was removed: about two minutes, $0.03. Nothing left running.
- Cause: node needs `libatomic1`, which came with packages still being installed at the same time. The message showed only the packages' output.
- **Fix:** ai-skills scripts/heavy-vm-setup.sh (`5ab07d9`): tools after packages, the library named, and a failure names its step.
- Checked: the whole script in a clean Ubuntu 24.04 container, exit 0, all tools at their versions (snap and systemd were stand-ins).

#### Task 3.5: Live run ✅ DONE (2026-12-28)
- Four real WellMed jobs went to AWS by themselves while the first queue was full; all passed. The machine ended itself after 30 idle minutes;
  the results were read after it was gone; nothing was left. $0.45 for both starts. Evidence: `artifacts/aws-live-run.md` §3
- Not tried: the hook's question in a live Claude session (needs the merge). The live machine ran `5ab07d9`, before the review fixes in `50d7d98`.

#### Task 3.R: Review 🟡 IN PROGRESS
- Round 1: ai-skills 15 findings, all fixed in `50d7d98`; dev-workbench 2, both rejected (merge order: ai-skills first).
- Round 2 (ai-skills): 3 findings, each on a round 1 fix. Stopped for Alex on the first.

- Alex, 2026-12-28: a rare double run is accepted (from another machine, or while AWS cannot be asked): `f3beba8`. Round 3's one finding fixed in `2e38685`,
  audited by 3.V run 2, not by a fourth round. Tests that change their own process now run alone (`f59dcf3`).
- dev-workbench `cafb299`: gstack's destructive-guard hook is off on both machines (Alex: gstack only for reviews). Its upgrades kept rewriting
  the shared settings.json, because it was on at one machine and off at the other. This commit was not reviewed.

#### Task 3.V: Verify 🟡 run 2 of 2
- Six of seven pass. Open: `p3-scope-deliverables`, the ten seconds between a job's end and its upload. `artifacts/verify-12.3-report.md`
- ✅ DONE 2026-12-28: Alex accepted that risk ("yes i accept that risk go ahead with all") and both PRs were merged.
- The hook was tried in a live session after the merge: Claude Code asked, Alex approved once, and the one-use yes reached the command (empty config, so nothing could start).
- Both machines run the merged version.

### Task Detail
- **3.2** uses the configured machine type, not a small one: the group has one launch setting, and changing it would need Alex twice.

## Plan 12.4: /verify through the queue

### Resume Context (Plan 12.4)
**Last action:** Merged 2026-12-28 (#74), after the final check passed
**Next action:** Plan complete — all tasks done
**Open blockers:** none
**Key files changed:** scripts/verify-run.py, templates/verify-contracts.md, verify/SKILL.md

### Session: 2026-12-28

#### Phase 0 ✅ DONE
- Ready (pushed by its author). Worktree `~/.herdr/worktrees/ai-skills/feature-12-heavy-verify`, base `97607a9`.
- Repo Graph check said DRIFT: ai-skills only for this scope's own unpublished notes; dev-workbench advanced on `main`. Went on.

#### Task 4.1: /verify through heavy ✅ DONE
- Every row runs in a detached worktree at the reviewed head. Only a class A row in a clean checkout at that head runs in place.
- Long class B rows go through `heavy.py --history`; the job's record decides; a job that did not finish is `inconclusive`. `machine` and `job` are recorded.
- **Files modified:** ai-skills/scripts/verify-run.py, scripts/tests/{test_verify_run,test_verdict_gate,_helpers}.py, templates/verify-contracts.md, verify/SKILL.md, .env.example
- Tests on homelab: verify_run 47 pass (11 s, against over 80 s on the busy Mac), verdict_gate 85, judge 26, evidence_home 33, review 70, lever_candidates 7, verify_fixtures 10 (2 skipped).

#### Task 4.R: Review 🟡 IN PROGRESS
- Round 1: 8 findings, 7 fixed. Open: 12.4-r1-01. Its fix (the job empties its folder first) was in a call that auto mode denied, so it waits for Alex.

#### Task 4.2: Compare with local ✅ DONE (table below)
- 211.9, 22.2 and 226.2, each here and through the queue. So far on homelab: 22.2's browser tests fail for a missing browser version (such rows now stay here); 211.9's backbone suite fails in two eticket tests.

- Alex, 2026-12-28: yes to the job emptying its own folder first (12.4-r1-01, `a78b954`). Its test fails without it. The other seven: `54085c1`.
- Round 2: SHIP, one should-fix (12.4-r2-01), on a line that a round 1 fix changed, so it stops for Alex.
- 4.2 so far: 226.2 and 213.2 were refused (class A rows, scratch log), so 153.2 stands in: same verdicts, lint 113 s here and 15 s on homelab.
  211.9: same, except the backbone suite: over its 900 s here, 363 s on homelab, where two eticket tests fail; they fail here too, same output, run alone at that commit.

| Unit, check | Here (Mac, load 30 to 50) | Through the queue (homelab2026) | |
|---|---|---|---|
| 211.9 consultation | pass, 108 s | pass, 32 s | same |
| 211.9 radiology | pass, 77 s | pass, 8 s | same |
| 211.9 backbone | inconclusive, over its 900 s | fail, 363 s: two eticket tests | explained: both fail here too, run alone |
| 22.2 migration | pass, 300 s | pass, 73 s | same |
| 22.2 spine | pass, 159 s | pass, 27 s | same |
| 22.2 suites | pass, 351 s | pass, 230 s | same |
| 22.2 web | fail, 90 s: one unit test over its 5 s limit | fail, 54 s: no such browser version | same verdict, different causes; browser rows now stay here |
| 153.2 lint | pass, 113 s | pass, 15 s | same |

Quick rows ran here both times, with the same verdicts. 211.9 and 22.2 ran on `68b0135`, before the review fixes; 153.2 on `a78b954`.

- Verify run 1 (`12.4-20261228T073041-70bc`): 3 of 6 rows failed: rows here shared a changed worktree; r2-01's rejection (Alex had accepted it) judged wrong; 211.9's backbone differed. The first two fixed in `291ccd5`; the third is being rerun both ways.
- Round 3: SHIP AFTER BLOCKING. r3-01: the reuse check misses ignored files, so a row here can still see an earlier one's build output. r3-02: an install that times out in the queue is still recorded as a started check.
- Proposed reframe, not built: a new worktree for every row (deletes the sharing and its check), and a marker the job prints right before the check, from which machine and ran_at come (deletes the install messages it matches now).

- Alex, 2026-12-28: yes to the reframe, a fourth round, and merging into `main` only if that review and the final check both pass. Built in `66e693e`; its test fails on the old code.
- Second comparison (`291ccd5`): all rows the same except 22.2's suites, pass here and fail on homelab: IRIS's `TestPHITypesRedactInLogs` looks for "1980" in the whole log line and the time read 53.02919806. A flaky IRIS test, still on its `main`; not touched.

- Round 4 (a new lineage, `291ccd5..66e693e`): SHIP, no findings.
- Third comparison, all three units on the final code `66e693e` (seconds here / on homelab):

| Unit, check | Here | Through the queue | |
|---|---|---|---|
| 211.9 consultation | pass, 13 | pass, 2 | same |
| 211.9 radiology | pass, 8 | pass, 3 | same |
| 211.9 backbone | fail, 374 | fail, 276 | same: the two eticket tests |
| 22.2 migration | pass, 104 | pass, 67 | same |
| 22.2 spine | pass, 17 | pass, 15 | same |
| 22.2 suites | fail, 125 | pass, 162 | the flaky IRIS test again, here this time: "1980" in the time 04.19809 |
| 22.2 web | pass, 88 | pass, 123 (stays here) | same |
| 153.2 lint | pass, 33 | pass, 16 | same |

- An extra queue run of 22.2 on `291ccd5`, overlapping this comparison: suites pass on homelab; web fail here, ten unit tests over their 5 s limit under load.

- 22.2 once more on `66e693e`, both ways, nothing else of mine running: all six rows the same, all pass (suites 153 s here, 161 s on homelab).
- So on the final code each of the three units (211.9, 22.2, 153.2) has a pair of runs with every verdict the same. Every row of every comparison run, the flaky ones too: `artifacts/compare-12.4.jsonl` (`cmp` = first, `cmp2` = second, `cmp3` = final code; `queue` and `local` name the side).

- Verify run 2 (`12.4-20261228T084111-f44c`, codex): PASS, no blocks. Alex's yes covered the merge once both the review and this passed: #74 merged as `0f8ce96`; the Mac and homelab2026 both pulled it.
- Files: `scripts/verify-run.py`, `scripts/tests/{_helpers,test_verify_run,test_verdict_gate}.py`, `templates/verify-contracts.md`, `verify/SKILL.md`, `.env.example`.
- Not ours, not touched: IRIS's `TestPHITypesRedactInLogs` fails by chance (its birth year in the log's time); backbone's two eticket label tests fail at `df9a694b`, current develop not checked.

### Task Detail
- **4.1** "Rows" means rows with a time limit over the default 120 s. A quick check gains nothing from a slot and could wait behind long jobs.
- **4.1** A row that needs this Mac is recognised by its text (`~/`, `localhost`, `aws`, …) or says `VERIFY_HERE=1`.
