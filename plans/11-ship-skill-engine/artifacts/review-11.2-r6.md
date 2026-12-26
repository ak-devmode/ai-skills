# /review — ai-skills @ `f2f8c7d3a17efd208c448850119e9a56fd2e21d3..7dfef4635e396858a0b39adb3dbcebb251ccd86c` (6 commits)

**Review:** `11.2-r6` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain n/a — generic repo · lenses ✓
**mode: full (env)**
**Findings:** 5 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 11.2 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (2)

- **11.2-r6-01** `scripts/ship.py:530` (fail-open) — An already-landed unit returns done before attempting its level lock or proving deployment. If A has merged a scope into staging and still holds staging through deploy proof, B promoting overlapping scopes sees those picks as landed and can proceed to main while A's staging deployment is pending or failing. The exact-revision probe returned done with zero lock attempts. → Require readiness before completing no-op promotions: wait for the level's owner, re-observe, and reuse deployment verification instead of treating landed edits as deployment proof. Audit the other no-op completion paths for the same inference.
- **11.2-r6-02** `scripts/ship.py:830` (engine) — Pinning the higher tip prevents a mismatched containment check, but nothing reconciles a higher tip that advances during the heal. Once this PR merges, the MERGED shortcut returns its old proof without fetching again. The new moving-tip fixture creates this situation but checks only the earlier hotfix. The run can print DONE with the later hotfix missing below, violating accepted decision D55's convergence condition. → Recheck the current higher tip after each completed heal. Reuse a merged heal as completion only when the current higher tip is contained below; otherwise continue healing. Apply this to both downward edges and assert final ancestry in the moving-tip fixture.

## SHOULD FIX (3)

- **11.2-r6-03** `scripts/ship.py:351` (silent-failure) — A failed partial release still enters the queue. If staging is acquired, main is Busy, and releasing staging fails, release() retains staging but claim() queues anyway. Subsequent attempts exclude staging from need, so its release is not retried while waiting. The probe returned wait while retaining staging, unnecessarily blocking other staging work and downward heals. → Stop with the retained lock names when partial release fails instead of enqueueing. Check the sibling early release after whole-tip PR creation as well.
- **11.2-r6-04** `scripts/ship.py:395` (engine) — Queue cleanup writes run state even when this process failed to acquire the driver's .lock. A second resume returns from the flock-refusal branch, then its finally calls release(), which removes the active driver's persisted lock deadlines. The probe reproduced a refused driver writing an empty deadline map. A subsequent kill/resume restarts the wait budget; concurrent saves can also collide on deadlines.json.tmp. → Place state-mutating cleanup inside the successfully acquired driver-lock lifetime. Refused resumes and other pre-acquisition exits must not save or clear deadlines.
- **11.2-r6-05** `HANDBACK-11.2-locks.md:35` (doc-claim · scaffolding) — The hand-back says SIGKILL leftovers remain until they expire, implying expiry frees them. Expired lock refs remain held: lock_take raises Stop and never releases or replaces them. Waiting for expiry therefore does not unblock another run. → Delete 'or they expire'; retain resume and explicit unlock as the recovery paths, consistent with the skill and lock implementation.

## NOTE (0)


## Checked and clear

PR type: application., Read all six changed files at 7dfef463 and the called lock, retry, ruleset, landing and approval helpers., Shell injection: changed subprocess calls use argument arrays., Enum/API completeness: Busy and the revised lock signatures are handled by in-repo consumers., Gate Integrity: changed test removals and assertions have corresponding behavior changes; no unjustified relaxation identified., Time Window Safety and timing-dependent tests: persisted wall-clock deadlines and synchronization-based tests inspected., Repo conventions, skill version/frontmatter, dirty comments and local-maxima checks., Lens 8: existing real-git old-path tests assert resulting trees, ordering and PR-block outcomes., Exact-revision Python compilation passed for all three changed Python files., Exact-revision promote skill lint passed with zero issues using --no-history., 24 write-free adjacent contract tests passed; targeted probes reproduced findings 1–4., Exact-range git diff --check passed; approval-class check found no declared classes.

## Not applicable

Build: CLAUDE.md defines no build step., SQL/ORM queries, schema migrations and data repairs., New LLM-output persistence or URL-fetch trust boundaries., Async endpoints, frontend rendering, keyboard-navigation loops and cross-language type coercion., CI/release workflow changes and new distributed artifact types.

**Verdict:** DO NOT SHIP

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- Full scripts/tests execution, including real-git concurrency tests: the exact-target test_ship suite collected 249 tests but stopped after two passes because the read-only sandbox has no usable temporary directory.
- Interactive Claude Code/herdr invocation of the changed promote skill was not available.
- Live GitHub locking and promotion races were not exercised in this read-only review.
- Live AWS serving-host deployment proofs were not exercised.
- Independent specialist sub-reviewers were not run under the session's no-delegation constraint.
- D59's external nightly-backmerge lock consumer was not validated; its implementation is outside the reviewed repository.
