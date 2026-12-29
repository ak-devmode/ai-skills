# /review — ai-skills @ `fa3a0ce164b9f8170f7d599ed3f449c9b0a54d3e..9d972f21907afb720b7f52378ccfa0af0c032303` (10 commits)

**Review:** `11.1-r5` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain n/a — generic repo · lenses ✓
**mode: full (flag)**
**Findings:** 5 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 11.1 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (2)

- **11.1-r5-01** `scripts/ship.py:1050` (fail-open · reopens 11.1-r4-05) — The driver boundary is crossed before it is checked. sources issues the App approval before driver-merge evaluates identity, review verdict, floor paths or CI-definition edits. A mocked probe using the real evaluate() approved first, then refused both an unregistered caller and DO NOT SHIP. The counted approval remains after refusal. → Require driver identity and every non-mergeability gate to pass before issuing the App approval.
- **11.1-r5-02** `scripts/ship.py:1064` (silent-failure) — Forced cleanup deletes driver-merge's packet outbox. Without PACKET_OUTBOX, refusal packets and merged events are written inside this disposable worktree. packet.py returns success with items queued locally when the queue is unset or unreachable; cleanup then destroys their only copy. A probe confirmed the merged event's destination beneath this worktree. → Route source-merge packets and events to a persistent outbox before removing the gate worktree.

## SHOULD FIX (3)

- **11.1-r5-03** `scripts/ship.py:1018` (engine) — sources checks only the global gh_account, dropping Engine.preflight's per-repo override. With only repos.svc.gh_account configured, a probe reached the merge path without consulting gh.login(). Source merges can therefore use an account the configuration explicitly excludes. → Apply the existing effective-account rule to every pending repo before acquiring locks or approving PRs.
- **11.1-r5-04** `scripts/ship.py:1067` (silent-failure) — An unsuccessful release of an owned lock prints a warning but returns exit 0. A probe reproduced success with refs/ship/lock still held. The documented next step launches the engine, which immediately refuses that abandoned sources lock. → Return a STOP/nonzero result when an owned lock remains after release fails.
- **11.1-r5-05** `scripts/README.md:103` (doc-claim) — The library contract still advertises an authority string, an unregistered engine pane and a bypassed driver row. engine_merge now requires driver registration and interprets that argument as a callable before_merge; following this documented signature raises TypeError before merging. → Replace the obsolete paragraph with the current callback signature and registered-driver requirement.

## NOTE (0)


## Checked and clear

Confirmed the exact ten-commit range and HEAD; read all ten touched files and relevant adjacent functions., 11.1-r4-01: promotion merge arguments omit --admin, and source merges enforce no_admin., 11.1-r4-02: atomic completion-record validation rejects absent, malformed, unconverged and mismatched evidence., 11.1-r4-03: upstream include directives are refused; parser regression cases passed., 11.1-r4-04: ownership callback runs after gate evaluation and propagates refusal before merging., 11.1-r4-06: malformed credentialed origins are no longer echoed., 11.1-r4-07: the 300-second service-lock wait was removed., 11.1-r4-08: source gates receive a worktree checked out at the fetched PR head., Shell argument construction, new status consumers, changed test hunks, local-maxima and dirty-comment checks inspected., Five Python files compiled in memory; 14 filesystem-independent tests passed; skill lint and git diff --check passed.

## Not applicable

Project-specific domain rules: generic repository., SQL, ORM queries, database repairs and schema changes., Async endpoints, frontend rendering and keyboard navigation., Cross-language value coercion., Release packaging, platform matrices and version-tag pipelines., Eval preregistration paired with results.

**Verdict:** DO NOT SHIP

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- Build: CLAUDE.md declares no build target or command.
- Full unittest verification: attempted 684 tests, with 705 errors and two skips; the read-only sandbox prevents temporary-directory creation.
- Python lint: Ruff was attempted but is not installed.
- Automated gate inventory: gstack-gate-diff could not create its temporary index or artifact directory.
- Approval-class helper: the required invocation could not resolve origin/<base-SHA>; manual inspection found no declaration file at the exact base.
- Live GitHub App authentication, required-review counting, protection enforcement, merges and CD interoperability were not exercised.
- Live SSM/nginx/Docker proof and interoperability with the external D65 completion-record producer were not exercised.
- Interactive herdr-pane and TTY workflows were not exercised.
- Independent specialist subreviews were not run because session instructions prohibit delegation.
