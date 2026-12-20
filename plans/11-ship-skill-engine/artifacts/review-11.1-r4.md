# /review — ai-skills @ `0c132c0827b9185ec80c7f24cfa63f3a18a22aa6..fa3a0ce164b9f8170f7d599ed3f449c9b0a54d3e` (9 commits)

**Review:** `11.1-r4` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain n/a — generic repo · lenses ✓
**mode: full (flag)**
**Findings:** 8 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 11.1 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (6)

- **11.1-r4-01** `scripts/ship.py:470` (fail-open · reopens 11.1-r3-04) — The D40/D56 freshness conflict remains. The base can advance after this fetch, and --admin then lands a tree CI never judged. A probe reproduced that merge before after_merge raised STOP. The post-merge check cannot prevent the branch's deployment. → Refuse --admin under strict protection unless freshness remains enforced server-side.
- **11.1-r4-02** `scripts/ship_lib.py:659` (fail-open · reopens 11.1-r3-02) — The lock does not establish that SYNC belongs to TAG. The coupled production-deploy.sh producer suppresses failed SSM writes and returns success. If deployment B's pending reset and final SYNC update fail while its TAG write succeeds, this locked read returns A's converged value beside B's tag. judge_proof accepts that pair although B's migration failed, violating D58. → Require one completion record containing both the deployment image and sync outcome; reject records for another deployment.
- **11.1-r4-03** `scripts/ship_lib.py:617` (fail-open · reopens 11.1-r3-03) — The replacement parser silently discards include directives. For 'upstream svc { server 127.0.0.1:8001; include /etc/nginx/svc-extra.conf; }', it inventories only port 8001. A probe returned successful proof without inspecting servers in the included file. D58's complete inventory remains unenforced. → Reject include directives in selected files and require upstream_conf to select the server-bearing fragments directly.
- **11.1-r4-04** `scripts/ship.py:315` (engine · reopens 11.1-r3-06) — Ownership is checked before entering driver-merge's potentially lengthy gate evaluation, rather than immediately before its mutation. In a probe, ownership changed during cond_verdict; the source PR still merged without another lock check. The D59 takeover defect survives inside the new library path. → Invoke the engine's ownership check after source gate evaluation, immediately before gh pr merge.
- **11.1-r4-05** `scripts/driver-merge.py:727` (fail-open) — engine_merge unconditionally marks the driver condition true. authority is only printed: neither the claimed run lock nor Alex's launch is verified. A probe with an empty authority and no lock reached a successful merge despite a failing driver identity. A library entry is callable from a lane's shell, so the CLI refusal no longer preserves the owner boundary. → Remove the forced driver row and use the existing driver registration lifecycle for the promotion pane.
- **11.1-r4-06** `scripts/driver-merge.py:161` (fail-open) — This adjacent refusal bypasses the shared sanitizer. An origin URL containing credentials but lacking owner/repo is interpolated into Refuse and printed verbatim by gate. A probe with a malformed credentialed HTTPS remote exposed the synthetic password. → Remove the raw remote URL from the refusal message.

## SHOULD FIX (2)

- **11.1-r4-07** `scripts/ship_lib.py:749` (engine) — The new service-lock acquisition waits up to 300 seconds, but Host.serving polls only 60 times with three-second sleeps. A deployment holding the lock beyond approximately 180 seconds causes an immediate STOP while the SSM reader is still waiting, bypassing the engine's configured reconciliation deadline. → Acquire the shared service lock without waiting and return the existing flock=false observation for the reconciliation loop to retry.
- **11.1-r4-08** `scripts/ship_lib.py:937` (engine) — The source merge still evaluates the configured primary checkout. driver-merge.run_gate requires that checkout's HEAD to equal the PR head. When the primary checkout is on develop and the pending feature PR lives in a lane worktree, the D43 path stops even after removing the pane-registration refusal. → Evaluate the source merge using the run's disposable worktree checked out at the fetched PR head.

## NOTE (0)


## Checked and clear

Exact nine-commit range and HEAD confirmed; all 12 touched files and relevant adjacent functions read., 11.1-r3-01: both first_err adapters redact before clipping, and ValueError STOP redaction passed direct probes., 11.1-r3-05: a newly required unbound context absent from configured gating is refused., 11.1-r3-08 and r3-09: mixed HTTP/gRPC health tables round-trip through TOML, select the corresponding probes, and are documented under repos.<name>., Gate integrity: modified test hunks and replacement coverage inspected; no unjustified test relaxation identified., Shell injection: newly constructed SSM arguments and lock paths are quoted., Six changed Python files parsed successfully; 12 filesystem-independent tests passed; git diff --check passed.

## Not applicable

Project-specific domain rules: generic repository., SQL, ORM queries, database repairs and schema migrations., Async endpoints, frontend rendering and keyboard navigation., Cross-language value coercion., Release packaging, platform matrices and version-tag pipelines., Skill frontmatter, tool-whitelist and skill-version changes., Eval preregistration paired with results.

**Verdict:** DO NOT SHIP

## Reframe

Use the existing registered-driver lifecycle for the promotion pane and ordinary GitHub merges through an identity whose exception covers reviews only. Keep required checks and strict freshness enforced by GitHub. This changes D40's mechanism while preserving its no-CI-skipping objective.

Deletes: Engine.admin_ok, admin_merges journal/replay and post-merge parent checks, GitHub.merge's --admin path, and driver-merge.engine_merge's forced-driver override. · removes: 11.1-r4-01, 11.1-r4-05, 11.1-r3-05, 11.1-r2-02

## What this review did not cover

- Build: CLAUDE.md declares no build target or command.
- Full unittest verification: attempted; 675 tests produced 697 errors, with temporary-directory creation blocked by the read-only sandbox.
- Python lint: Ruff was attempted but is not installed; no configured Python lint target was found.
- Automated gate inventory: gstack-gate-diff failed because temporary-index and ~/.gstack artifact writes were denied.
- Approval-class helper: the required invocation could not resolve origin/<base-SHA>; manual inspection found no declaration file at the exact base.
- Live GitHub protection, checks, merge and CD interoperability were not exercised.
- Live SSM/nginx/Docker proof and migration execution were not exercised; producer behavior was inspected statically.
- Interactive herdr-pane and TTY confirmation flow could not be exercised.
- Independent specialist subreviews were not run because session instructions prohibit delegation.
