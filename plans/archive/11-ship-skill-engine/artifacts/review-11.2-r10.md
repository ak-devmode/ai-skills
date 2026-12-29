# /review — ai-skills @ `66bf134059a699725457474df2aee9c95024da00..624ca3678bf42c78101575174270478d4f45ad3e` (2 commits)

**Review:** `11.2-r10` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain n/a — generic repo · lenses ✓
**mode: full (env)**
**Findings:** 10 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 11.2 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (3)

- **11.2-r10-01** `scripts/ship.py:1155` (fail-open 2 · reopens 11.2-r5-01) — The own-commit fallback still accepts a conflict resolution that keeps one PR edit and discards another within the same block. An in-memory probe returned []; pick_own then restores the discarded edit and stamps provenance that makes landed_state accept it. → Remove the own-commit fallback and stop on a conflicting net merge pick, preserving D36's net-change contract.
- **11.2-r10-02** `scripts/ship.py:966` (fail-open 2 · reopens 11.2-r5-02) — An existing down-pick still reaches drive without checking whether the higher branch has since reverted its content. A direct probe confirmed zero git reads before drive. Resuming can therefore resurrect a reverted hotfix below. → Repeat the no-resurrection validation against the current higher tip before driving an existing down-pick; stop if its content is stale.
- **11.2-r10-03** `scripts/ship.py:867` (fail-open 2 · reopens 11.2-r5-03) — A merged, proven heal still returns done without observing the current edge. The probe returned done with zero git reads. After another run advances the higher branch, resuming can announce DONE while those commits remain absent below, violating scope decision D55. → Check current branch ancestry before declaring the edge complete; when it has advanced, create another heal instead of reusing the merged PR as convergence proof.

## SHOULD FIX (5)

- **11.2-r10-04** `scripts/ship.py:438` (engine Completeness Gaps · reopens 11.2-r5-04) — Deploy preflight still excludes the first ladder level, although downward heals can deploy there. The probe validated only staging and main. init repeats this omission at line 1684, allowing promotions before discovering missing develop deploy configuration. → Include the first ladder level in both deploy-configuration scans.
- **11.2-r10-05** `scripts/ship_lib.py:878` (engine Completeness Gaps · reopens 11.2-r5-05) — The fixed-port reader still returns without reading the configured completion record. A probe recorded zero read_complete calls, and judge_proof rejected the observation with code record. Migrating services using the accepted serve_port configuration cannot complete deployment verification. → Use the same completion-record read and observation assembly for fixed-port and nginx services.
- **11.2-r10-06** `scripts/ship.py:683` (engine Race Conditions & Concurrency · reopens 11.2-r5-07) — The rerun budget still records only complete batches. When workflow 1 succeeds and workflow 2 raises Lost, workflow 1's attempt is forgotten. Three probe calls produced POST order 1,2,1,2,1,2 with zero budget records, exceeding the promised two reruns. → Track successful or read-back-confirmed reruns per workflow, rather than charging only completed batches.
- **11.2-r10-07** `scripts/tests/test_ship.py:4044` (engine Timing-Dependent Tests · scaffolding · reopens 11.2-r5-11) — The PTY prompt loop still makes no progress on EOF. A bounded probe repeated empty reads without closing the descriptor or reaping the child. An early child exit can therefore hang verification indefinitely. → Fail immediately on EOF or PTY closure, use an overall deadline, and close/reap the child in finally.
- **11.2-r10-08** `scripts/tests/test_driver_merge.py:35` (engine Repo Conventions & Platform Fit · scaffolding) — The new tests require an undeclared jq executable; test_app_lib.py:61 does likewise. The documented suite requires only Python's stdlib, and an isolated probe without jq raises FileNotFoundError. A previously supported fresh clone can no longer run these tests. → Declare jq as a test prerequisite and update the test setup and documented requirements.

## NOTE (2)

- **11.2-r10-09** `scripts/tests/test_ship.py:29` (silent-failure 3 · scaffolding · reopens 11.2-r5-13) — steps() still silently discards pick-own events; the actual event failed the matcher in a probe. Duplicate-step assertions cannot inspect them. promote's event list is corrected, but ship.py's help still omits the event. → Include pick-own in the event matcher and help, or remove it with the unsafe fallback.
- **11.2-r10-10** `promote/SKILL.md:167` (doc-claim 6 · scaffolding · reopens 11.2-r5-14) — The claimed fix is absent at the requested HEAD: teardown still relies on worktree removal without --force to detect unpushed commits. Git checks dirty or locked worktrees here, so a clean checkout containing unpublished commits can disappear without the promised warning. → Explicitly check for unpublished commits before removal and retain the worktree when any exist.

## Checked and clear

PR type: application; all seven changed files read, with adjacent callers and shared helpers traced., 11.2-r5-06: both recovery callers filter by the configured App login and judged SHA; executable jq probes exclude another bot., 11.2-r5-08: static inspection confirms reservation before pane creation and locking across counter read, limit check, and atomic replacement., 11.2-r5-09: required unresolved threads route to ship through the actual protection parser in an in-memory probe., 11.2-r5-10: thread reads use gh_read and preserve failure diagnostics., Gate Integrity: all changed test hunks inspected; no unjustified gate relaxation found., Changed function signatures and return shapes traced through every repository consumer., Shell injection, sentinel handling, call ordering, and guard changes inspected., All seven changed Python files compile in memory; git diff --check passes.

## Not applicable

Build: CLAUDE.md declares no build step., SQL/ORM safety and schema field checks: no database surface., Async/sync mixing, time-window calculations, frontend rendering, and keyboard-navigation tests: no surface., Version/changelog consistency and CI/release configuration changes: no surface., LLM-generated database values or fetched URLs: no surface., Skill-frontmatter lint: no skill file changes in this range.

**Verdict:** DO NOT SHIP

## Reframe

Keep D36's net merge commit as the only promotion unit. When that pick conflicts, stop and report prerequisites through the existing refusal path. This removes the alternate replay mechanism that can restore edits deliberately discarded during source conflict resolution.

Deletes: pick_own(), merge_extras(), the conflicting-pick fallback, and pick-own event handling. · removes: 11.2-r10-01, 11.2-r10-09

## What this review did not cover

- Focused unittest suites for app_lib, driver_merge, and ship_handoff were attempted; all 42 test methods failed during setup because the read-only sandbox cannot create temporary directories. Full-suite validation remains unavailable.
- Python lint: no Python lint configuration or installed ruff/flake8 executable was found.
- Approval-class checker was attempted but rejected the exact base SHA by resolving it as origin/<SHA>; manual inspection confirms no approval-classes.json exists at the specified base.
- Live GitHub approval, GraphQL, and merge behavior could not be exercised in the restricted environment.
- Real filesystem concurrency and crash tests for the handoff counter could not run without write access.
- Independent specialist sub-reviewers were not run because active instructions do not authorize delegation.
