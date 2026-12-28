# /review — ai-skills @ `cc91b792eb0afb2cc23a841e2f30f35d5140e859..5667299214c69caa489562bb93fdc7a998a8cc86` (2 commits)

**Review:** `12.2-r3` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain n/a — generic repo · lenses ✓
**mode: full (env)**
**Findings:** 4 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 12.2 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (1)

- **12.2-r3-01** `scripts/heavy.py:210` (fail-open 2 · reopens 12.2-r2-01) — A failed birth-time probe still authorizes the persisted process-group ID. When born(pid) returns None, pgid() returns pid regardless of the stored birth token. Recovery or cancellation can therefore signal a reused, unrelated group when process inspection fails. An in-memory probe confirmed signal(SIGTERM) calls killpg with the unverified ID. → Distinguish confirmed process absence from failed inspection. Propagate inspection failures and refuse to signal an unverifiable saved group; require usable ownership metadata when starting jobs.

## SHOULD FIX (2)

- **12.2-r3-02** `scripts/heavy.py:578` (fail-open 2 · reopens 12.2-r2-06) — New evidence against the earlier rejection: --directory collapses wholly ignored directories into entries such as config/ or secrets/, and the next line skips every directory entry. Consequently config/.env and secrets/settings.json survive reuse even though the disposition says secret-looking settings are deleted. A probe of unpack() removed only the top-level .env. → Remove --directory from this cleanup listing so is_secret() examines individual ignored files inside those directories.
- **12.2-r3-03** `scripts/heavy.py:971` (engine Side-effect contracts · reopens 12.2-r2-11) — The temporary copy does not isolate dependency preparation when GOWORK names the caller's workspace. Both Go subprocesses inherit that variable, which overrides discovery under -C; go mod download can still update the original go.work.sum after snapshotting. A subprocess probe confirmed GOWORK=/caller/go.work reaches both calls unchanged. → Explicitly select the copied go.work for these subprocesses, or GOWORK=off when there is no copied workspace, rather than inheriting the caller's workspace selection.

## NOTE (1)

- **12.2-r3-04** `scripts/README.md:27` (doc-claim 6 · reopens 12.2-r2-12) — The overview still says 'exit 75 = the queue failed', contradicting command-exit passthrough and the corrected contract farther down. → Remove that shorthand or qualify it with the THE QUEUE FAILED diagnostic.

## Checked and clear

Application review: exact two-commit range and all eight touched files read, including called snapshot-library functions and the TOML reader., Engine: shell argument construction, shared-slice creation locking, and deduplication execution fields., Static re-review of fixes 12.2-r2-02, 03, 04, 05, 07, 08, 09, 10, 13, 14, and 15., Artifact transport failures propagate; extraction no longer falls back to an unfiltered mode., Changed Python files compile in memory; skill lint passes; git diff --check passes., Local-maxima and dirty-comment lenses: no additional concrete findings.

## Not applicable

SQL/ORM column safety and persistent database migrations., Async endpoint blocking, frontend rendering, browser interaction, and keyboard navigation., New enum values, time-window aggregation, and cross-language type coercion., CI/release pipeline changes and external LLM-output ingestion., Accepted ADR alignment: the scope declares no ADRs.

**Verdict:** SHIP AFTER BLOCKING

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- Focused heavy tests: 46 discovered, with 33 fixture errors because the read-only sandbox denies /tmp directory creation; 13 integration tests skipped.
- Full shared-script suite: attempted, then interrupted while blocked in an existing TTY test; no complete suite result.
- Docker integration tests: Docker prerequisite unavailable.
- Linux/systemd/cgroup integration tests: unavailable on this macOS host.
- Build: the repository declares no build target; Python compilation was checked instead.
- Approval-class CLI: exited 3 after resolving the exact base SHA as origin/<SHA>; direct base inspection found no approval-classes.json.
