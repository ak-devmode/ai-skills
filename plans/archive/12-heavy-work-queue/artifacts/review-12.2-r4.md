# /review — ai-skills @ `5667299214c69caa489562bb93fdc7a998a8cc86..19e8f872a7e1034fbdb7704fe4a44888762f3c47` (1 commits)

**Review:** `12.2-r4` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain n/a — generic repo · lenses ✓
**mode: full (env)**
**Findings:** 2 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 12.2 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (1)

- **12.2-r4-01** `scripts/heavy.py:214` (fail-open 2) — An unlocked exec.lock proves only that _exec died, not that its process group ended. A real-process probe returned alive=False after killing the leader while its child remained alive in the original group. finish() and recover() consequently release the slot and permit worktree reuse beneath that surviving command. This violates scope.md §4.2's cleanup contract; the new docstring acknowledges the limitation but no accepted ADR authorizes it. → Use an OS-owned handle covering the whole job's lifetime and require confirmed group teardown before releasing its slot and worktree. An unlocked leader file must not authorize reuse.

## SHOULD FIX (1)

- **12.2-r4-02** `scripts/heavy.py:594` (engine Completeness Gaps · reopens 12.2-r3-02) — The new INSTALLED exemption leaves the earlier stale-settings defect unresolved beneath dependency directories. New evidence: an unpack() probe retained node_modules/.cache/.env and .venv/secrets/settings.json while removing equivalent files elsewhere. Later jobs can consume those prior settings even though tree verification succeeds. → Always remove explicit .env files and secrets-directory contents. Narrow the dependency exemption to package source files whose names merely contain credential or secret.

## NOTE (0)


## Checked and clear

PR type: mixed., Exact revision range, all five touched files, and adjacent snapshot, configuration, and test helpers inspected., 12.2-r3-01: production signaling by persisted process numbers removed., 12.2-r3-03: both dependency-preparation commands override external GOWORK; verified by argument probe., 12.2-r3-04: README exit-75 overview corrected., Shell injection, result-record consumers, environment propagation, and test assertion changes inspected., Local-maxima, dirty-comment, and changed-document claims reviewed., All four changed Python files compiled in memory; git diff --check passed.

## Not applicable

Build: repository explicitly declares no build step., SQL, ORM fields, data migrations, and data repairs., LLM output boundaries and prompt changes., Async endpoints, frontend rendering, and keyboard-driver tests., Version/changelog changes, release pipelines, and cross-language type coercion., Domain-specific rules and accepted ADRs: generic repository; scope declares no ADRs.

**Verdict:** SHIP AFTER BLOCKING

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- Targeted heavy suite: 36 tests failed during setup because temporary-directory creation is prohibited.
- Repository suite with fail-fast: stopped at its first setup error because no temporary directory is writable.
- Docker integration: access to the Docker socket was denied.
- Linux systemd and cgroup integration: unavailable on this macOS host.
- Lint: Ruff is unavailable; no repository lint command is declared for these Python files.
- Approval-class utility: rejected the exact base SHA because it attempts to resolve origin/<SHA>; no approval-class configuration exists in the requested base tree.
- Independent specialist subreviews were not run; delegation is not authorized in this session.
