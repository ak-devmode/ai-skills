# /review — ai-skills @ `97607a9efa8d462f7d7f4171ad4dabacbd2fd48c..68b0135009e6930ea121e083f8e4de4bf1d3504e` (1 commits)

**Review:** `12.4-r1` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain n/a — generic repo · lenses ✓
**mode: full (flag)**
**Findings:** 8 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 12.4 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (3)

- **12.4-r1-01** `scripts/verify-run.py:325` (fail-open) — Queued checks do not receive a clean workspace. heavy.unpack preserves ignored files from previous jobs and verifies a tree hash that excludes them. An ignored dist/ or node_modules/ left by another revision can therefore satisfy this revision's check while the pending record reports dirty=false from the fresh local worktree. → Clean ignored working-tree artifacts in the remote job before installing dependencies and executing the check. Apply this to every queued row; retain package-manager caches outside the worktree.
- **12.4-r1-02** `scripts/verify-run.py:372` (fail-open) — The adjacent table parser accepts absolute and parent-traversing dir values. An absolute dir naming the original checkout overrides run_path here, so the command can test uncommitted or unrelated code while sha, dirty and ran_at describe the detached pin. An in-memory parser check confirmed that /original/dirty-checkout is accepted and becomes the execution directory. → Enforce the documented repo-relative directory contract and reject resolved paths outside the pinned worktree before dependency installation or execution. Cover absolute paths, parent traversal and escaping directory symlinks.
- **12.4-r1-03** `scripts/verify-run.py:410` (fail-open) — Queued evidence retains the sender's SHA without checking the job's snapshot. Shared worktrees can be modified by earlier rows, as test_dirty_is_read_not_assumed explicitly exercises. heavy.snapshot then creates a synthetic commit containing those changes, but sha and ran_at still name the original pin. judge.py consequently reads a different revision from the one the queued command ran against. → Queue only clean pinned trees and verify that the returned job's snapshot equals the intended head before accepting its evidence. Return inconclusive on a mismatch instead of retaining the sender's SHA.

## SHOULD FIX (4)

- **12.4-r1-04** `scripts/verify-run.py:415` (engine) — A queued job cancelled while waiting, or failing during setup, retains a non-null ran_at and can receive machine even though its check never started. This contradicts §4.3's execution-context contract. A direct failure-path probe produced exit_code=null alongside ran_at=68b0135…. judge.py treats that value as evidence that a row executed at that head. → Use the job's execution-start marker to populate ran_at and machine. Leave both null when the check never started, while retaining the job ID for diagnosis.
- **12.4-r1-05** `scripts/verify-run.py:324` (engine) — Queue capture and subprocess operations can raise OSError outside the local execution handler. A PermissionError from TemporaryFile propagates through cmd_run, so no pending records are appended, including results from rows already completed. The local path and worktree provisioning instead record an inconclusive row and continue. → Handle queue capture, launch and result-retrieval OSErrors as inconclusive row results with rung 0. Preserve already completed rows and continue the run.
- **12.4-r1-06** `templates/verify-contracts.md:228` (doc-claim) — Writing evidence outside the repo no longer preserves it for the caller when a row is queued. For example, a long pytest command writing /tmp/verify-junit.xml is eligible for offload, but through_queue retrieves only stdout and never uses heavy's artifact-return mechanism. The file remains on the worker while the row can report pass. → Narrow this instruction: rows producing local file evidence must set the existing VERIFY_HERE=1 override until artifact retrieval is supported. State the same restriction in the queue contract.
- **12.4-r1-07** `templates/verify-contracts.md:327` (doc-claim) — §5.2 still presents Alex's accepted 2026-09-26 decision as active: verification runs on the working tree the author is about to commit. The new §4.3a behavior excludes those edits. Following the retained instruction can therefore verify the old commit while the author believes their pending changes were tested. → Explicitly supersede the working-tree portion of the §5.2 decision with the committed-head policy. Keep any still-valid explanation of dirty flags caused during a run.

## NOTE (1)

- **12.4-r1-08** `templates/verify-contracts.md:226` (doc-claim) — The promise that pin.installed lists executed installations is false for queued rows. Only Pins._install populates that field; the queue branch calls needs, embeds installation commands in the job, and returns no installation metadata. → Limit the pin.installed guarantee to local installations and point queued-row readers to the job record, or return confirmed installation metadata from queued jobs.

## Checked and clear

Exact revision range and adjacent callers inspected; HEAD matches the requested revision., Python syntax checks passed for all changed Python files., Skill frontmatter, version bump and structural lint passed., Diff whitespace check passed., Completed-job exit-code mapping and explicit row environment forwarding verified by inspection., Dirty-comment lens: no newly introduced workaround justification found., Existing local-path outcome assertions remain present; scaffold severity cap applied.

## Not applicable

Build: repository explicitly declares no build., Database migrations, HTTP APIs, browser UI and product-domain rules have no surface in this range.

**Verdict:** SHIP AFTER BLOCKING

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- Automated test suite: attempted python3 -B -m unittest discover scripts/tests; all 50 test modules failed to import because the read-only sandbox provides no writable temporary directory.
- End-to-end queue verification: temporary repositories, queue state and worker processes require write access unavailable here.
- Manual /verify skill invocation: the Claude Code runtime is unavailable in this session.
