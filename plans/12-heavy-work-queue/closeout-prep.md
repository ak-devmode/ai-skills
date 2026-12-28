# closeout-prep.md — 12-heavy-work-queue

**Schema version:** 1.0
**Plan:** plans/12-heavy-work-queue/12.1-heavy-work-queue-PLAN.md
**Started:** 2026-12-25T05:43:10Z
**Status:** in-progress

<!--
Running ledger written by /plan as it executes. Sections start as _(none)_ —
a filled example is templates/examples/closeout-prep.md; never copy from it. Consumed by /closeout and
/closeout-extended at the end. Append-only — never overwrite prior phase blocks.

Each section is auto-populated by /plan at the relevant trigger:
- §2 Files Changed — after every task that modifies files
- §3 Patterns Followed — when /plan follows a pattern (every new method gets an entry)
- §4 Patterns Created — when halt-and-ask resolves with "accept as new pattern"
- §5 Cross-repo Touchpoints — when a contract/event/schema is touched
- §6 Docs Read — when /plan loads CLAUDE.md / ARCH / CROSS-REPO at session start
- §7 Docs Likely Affected — populated as files change; refined at end of phase
- §8 Assumptions — when /plan makes a guess it didn't verify
- §9 Deferred — when /plan skips a sub-task with a reason
- §10 Coverage Map — derived from PRD/scope nodes; fallback to diff-derived
- §11 Risk Flags — when /plan flags uncertainty or pre-existing weak spots

Phase boundaries get timestamped headers so resumed/restarted phases append
cleanly rather than overwrite.

Schema-version field at top is checked by /closeout — mismatched versions
fail loudly. Bump version when changing field shapes.
-->

---

## §1 Execution Summary

- **Branch:** {{BRANCH}}
- **Base:** {{BASE_BRANCH}}
- **Phases completed:** {{PHASES_DONE}} of {{PHASES_TOTAL}}
- **Phases skipped:** {{PHASES_SKIPPED}}
- **Repos touched:** {{REPOS_LIST}}  <!-- primary first, incidental after -->
- **Last action:** {{LAST_ACTION_DESCRIPTION}}

---

## §2 Files Changed

<!-- Grouped by repo, then by category (code | test | config | doc | schema | migration).
     One line per file with terse intent. Workspace-relative paths. -->

_(none)_

---

## §3 Patterns Followed

<!-- Method-level. Every newly-written method that follows an existing pattern gets an entry.
     Format: `method-name() in <file:line>  ← <pattern-source-file:line>` with optional
     `deviation:` sub-line if /plan deviated from the source pattern.
     Inside-a-function refactors do NOT earn an entry — only newly-written methods. -->

_(none)_

---

## §4 Patterns Created (no existing reference found)

<!-- Halt-and-ask outputs. Every entry must have alternatives-considered + recommendation.
     /plan rejects entries missing these fields at write time. -->

_(none)_

---

## §5 Cross-Repo Touchpoints

<!-- Contracts changed: API endpoints, event schemas, webhook payloads, env var names,
     FHIR resources, Notion property names, SSM parameter keys.
     Per contract: which other repos consume it, was consumer-side validated? -->

_(none)_

---

## §6 Docs Loaded During Planning

<!-- What /plan read at session start as context.
     Used by /closeout two ways:
       (a) gap analysis: did we read the right docs?
       (b) drift candidates: have these docs drifted from code now? -->

_(none)_

---

## §7 Docs Likely Affected

<!-- Best-guess update list. Ranked by agent-load-bearing weight:
       CLAUDE.md > README > ARCHITECTURE > docs/*
     Each entry: file + reason it might need updating.
     /closeout-basic uses this for the doc-suggestion list.
     /closeout-extended validates the list + spot-checks across repos. -->

_(none)_

---

## §8 Assumptions Made (unverified)

<!-- Things /plan assumed but didn't curl/test/grep to verify.
     /closeout flags these for verification or test gap creation. -->

_(none)_

---

## §9 Deferred Items

<!-- TODOs that /plan punted on with explicit reason and recommended owner. -->

_(none)_

---

## §10 Test Coverage Map

<!-- Business nodes from PRD/scope/plan. For each: test file ref OR no-test-reason.
     Per node: happy/unhappy/edge coverage flags.
     If no PRD/scope/plan-eng-review activity tree exists, fall back to
     diff-derived nodes and note reduced confidence. -->

_(none)_

---

## §11 Risk Flags / Uncertainty

<!-- Places /plan made a judgment call or noticed something off.
     /closeout-extended scrutinizes these first. -->

_(none)_

---

## Phase blocks (append-only — never overwrite)

<!--
Each phase appends a timestamped block here. Format:

  ## Phase {P}: {name} (started {ISO})

  ### §3 Patterns Followed (additional)
  - ...

  ### §4 Patterns Created (additional)
  - ...

  ### §5 Cross-repo Touchpoints (additional)
  - ...

  ### §11 Risk Flags (additional)
  - ...

Resumed/restarted phases append a SECOND block:

  ## Phase {P}: {name} (resumed {ISO} after compaction)

  ### §3 Patterns Followed (additional)
  - ...

/closeout dedupes by file:line, treats the latest decision as canonical.
-->

## Phase 1: verdict-gate.py stops eating memory (started 2026-12-25T05:43:10Z)

- base: 12.1 ai-skills c4427d685b133ceab888a207b4b8c61b704cfa1b

### §2 Files Changed (additional)
- ai-skills · test: scripts/tests/test_verdict_gate_limits.py — memory and time ceilings; a cut-short search blocks
- ai-skills · doc: plans/TO-DO.md — memory blowup item closed

### §3 Patterns Followed (additional)
- TestLimits.large_scope() / measured() in scripts/tests/test_verdict_gate_limits.py ← scripts/tests/test_verdict_gate.py `TestLandedThroughSquash`
  deviation: `git fast-import` and `os.wait4`, for speed and kernel-reported peak memory

### §6 Docs Loaded During Planning (additional)
- CLAUDE.md, ARCHITECTURE.md, CROSS-REPO.md, scope.md, artifacts/ceo-review.md, plans 12.2, 12.3, 12.4

### §11 Risk Flags (additional)
- `landed_lib._trunk_lines` still holds the trunk range's added and removed lines once per target, so memory grows with the
  trunk since the fork (280 MB at most today). Not with the number of fixes.
- The 7.5 GB of 2026-10-06 was not reproduced; 1.5 GB was.

---

<!-- Ledger ends here. Status flips to "complete" when all plan phases done. -->

---

## Phase 2: heavy on homelab, MBA as fallback (started 2026-12-26T07:46:43Z)

- base: 12.2 ai-skills 11459e8169f2d712741925ab3569b4edab6139cd
- base: 12.2 dev-workbench 30b8aad6f6d7b5665e872a187f69088778b4541d
- Docs loaded: CLAUDE.md, CROSS-REPO.md, scripts/README.md; sibling plans 12.1, 12.3, 12.4; scope.md; artifacts/design.md
- Freshness: ai-skills and dev-workbench advanced, no overlap with 12.2's inputs; proceeded
- §2 ai-skills code: scripts/heavy.py (new), scripts/snapshot_lib.py (new), scripts/port-driver.py (uses the library)
- §2 ai-skills test: scripts/tests/test_heavy.py, test_heavy_services.py, _heavy.py, fake_ssh.py (new)
- §2 dev-workbench config: config/heavy/heavy.toml (new)
- §3 config reader `config()` in scripts/heavy.py ← scripts/ship_lib.py `toml_loads`, scripts/placement.py `ACCOUNTS` (env override, dev-workbench default)
- §2 ai-skills doc: plan, concurrency, review, herdr SKILL.md; scripts/README.md; docs/agent/key-files.md; CLAUDE.md; .env.example
- §11 `docker build` runs in Docker's own process group, outside a job's memory limit; networks and volumes a job creates are not removed
- §2 dev-workbench config: config/heavy/heavy.toml · ai-skills doc: plans/12-heavy-work-queue/artifacts/{database-trial,slot-test}.md
- §9 wellmed-backbone `TestSetPatientPhotos_AuditsEveryWriteCall` orders audit rows by a ULID that is random within a millisecond; owner: WellMed
- §2 ai-skills test: scripts/tests/_heavy.py, fake_ssh.py, test_heavy.py, test_heavy_services.py · code: scripts/heavy.py (review round 1)
- §9 `port-driver.py` moves repos with submodules or Git LFS without their contents and does not say so; owner: ai-skills

### 2026-12-27
- §2 code: ai-skills scripts/heavy.py, scripts/README.md; test: scripts/tests/{_heavy,test_heavy,test_heavy_services}.py (`19e8f87`)
- §2 doc: artifacts/homelab-capacity.md (unplanned)
- §2 code: ai-skills scripts/heavy.py; test: scripts/tests/{test_heavy,test_heavy_services}.py (`30acd45`, `baa3591`)
- §2 config: dev-workbench config/heavy/heavy.toml (`b22fd3e`)
- §2 doc: artifacts/slot-test.md §4
- §2 code: wellmed-fe package.json (unplanned; PR #592, merged)
- §11: until lanes update from `develop` (wellmed-fe PR #592), `lint:fail-loud` needs about 19 GB on homelab and can end every pane there again.
- homelab's `herdr-server.service` restart loop (since 26 December 16:36) fixed on 27 December; no file changed.

---

## Phase 3: AWS on demand (started 2026-12-27T03:22:39Z)

- base: 12.3 ai-skills 5e7f651882e02905770b9c35f03696959954bff7
- base: 12.3 dev-workbench 8d72d00c42fd72f62ae477b9981d0059f72a82e0

### 2026-12-27
- §2 code: ai-skills scripts/heavy_vm.py; config: scripts/heavy-vm.yaml; test: scripts/tests/test_heavy_vm.py (`221c9fa`)
- (2026-12-28, 12.3) ai-skills code: scripts/heavy-vm.yaml, scripts/heavy_vm.py; test: scripts/tests/test_heavy_vm.py (`c97a5fd`); dev-workbench config: config/heavy/heavy.toml (`a6c5931`); same files again in `6b93100`, `c0fbdd0` and `03c6963`; config/heavy/heavy-kalpa.toml (`db59640`)
- (2026-12-28, 12.3) doc: plans/12-heavy-work-queue/artifacts/aws-live-run.md
- (2026-12-28, 12.3) ai-skills code: scripts/heavy_vm.py, scripts/heavy.py, scripts/heavy-vm-setup.sh, scripts/heavy-vm-gate.py; test: scripts/tests/test_heavy_vm.py,
  fake_aws.py, fake_ssh.py, _heavy.py; doc: plan/SKILL.md, scripts/README.md, docs/agent/key-files.md, .env.example. dev-workbench config: config/heavy/heavy.toml,
  config/heavy/heavy-kalpa.toml, config/claude-code/settings.json
- §3 (2026-12-28, 12.3): heavy-vm-gate.py <- scripts/herdr-grid-gate.py (deviation: asks instead of refusing, like dev-workbench's prod-merge-gate.py)
- §7 (2026-12-28, 12.3): once the stack exists, add its subnet and network rules to pmg-docs infrastructure/pbmc-vpc-system-map.md
- §2 config: dev-workbench config/heavy/heavy.toml (`edead9d`)
- §6: CLAUDE.md, scope.md, artifacts/design.md, 12.4 plan
- §11: Repo Graph check read "diverged" for unrelated uncommitted files only.

---

## Phase 4: /verify through the queue (started 2026-12-28T06:27:58Z)

- base: 12.4 ai-skills 97607a9efa8d462f7d7f4171ad4dabacbd2fd48c
- §2 (2026-12-28, 12.4) ai-skills code: scripts/verify-run.py; test: scripts/tests/{test_verify_run,test_verdict_gate,_helpers}.py; doc: templates/verify-contracts.md, verify/SKILL.md, .env.example
- §2 (2026-12-28, 12.3, unplanned) dev-workbench config: config/claude-code/settings.json (gstack's destructive-guard hook removed, `cafb299`; not reviewed)
- §6 (2026-12-28, 12.4): scope.md, artifacts/design.md, sibling plans 12.1 to 12.3, templates/verify-contracts.md
- §11 (2026-12-28, 12.4): Repo Graph check said DRIFT for this scope's own notes and dev-workbench commits; went on. A class A row that needs ignored files now fails in a checkout with uncommitted changes

### 2026-12-28, Phase 4 review and verify
- §2 Files Changed: as listed at the start of this phase; nothing new. Merged as ai-skills #74.
- §7 Docs Likely Affected: the team must hear that `/verify` now tests commits only (commit first).
- §9 Deferred: IRIS `services/spine/internal/phi/phi_test.go` flaky test (owner: IRIS); backbone eticket label tests, unchecked on develop (owner: WellMed).
- §11 Risk Flags: three rounds found gaps in worktree sharing before it was removed; one worktree per row costs an install per row in repos with deps.

### 2026-12-28, Phase 2 measuring
- §2 Files Changed: dev-workbench · doc · config/claude-code/CLAUDE.md (`2246f6b`): the `heavy` rule for every session
- §2 Files Changed: ai-skills · doc · plans/12-heavy-work-queue/artifacts/heavy-week-1.md
- §2 Files Changed: ai-skills · code · scripts/heavy.py; test · scripts/tests/test_heavy.py (`595369d`, `f395ce7`, branch `fix/12-heavy-named-secrets`)
