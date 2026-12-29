# /review — ai-skills @ `7e26b10a293860f347c1de2b81a7046ee772a833..993497c282c9e7f0e60c01a79444ff96cb665b7e` (5 commits)

**Review:** `11.1-r7` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain n/a — generic repo · lenses ✓
**mode: full (flag)**
**Findings:** 2 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 11.1 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (1)

- **11.1-r7-01** `scripts/driver-merge.py:147` (engine · reopens 11.1-r3-01) — The deletion restores credential exposure in the surviving CLI: first_err returns unsanitized stderr, and repo_slug at line 157 echoes malformed origin URLs verbatim. Mocked main() probes exposed a synthetic password in both stdout and refusal-packet evidence through both paths. The corresponding regression tests are also deleted. This reintroduces r3-01 and its sibling 11.1-r4-06. → Restore delegation to rules_lib.first_err, omit the raw origin URL from Refuse, and retain both redaction tests.

## SHOULD FIX (1)

- **11.1-r7-02** `promote/SKILL.md:82` (doc-claim · reopens 11.1-r4-08) — The replacement loop passes the configured primary checkout to driver-merge, but run_gate requires that checkout's HEAD to equal the source PR head. With the primary checkout on develop and the PR in a lane worktree, verification immediately refuses and §3.2 stops promotion. A read-only probe confirmed refusal before the verdict runner executes. The previous checkout-selection defect returns through this new caller. → Pass the source PR's existing worktree at its current head as --repo, using its absolute path, instead of assuming the configured primary checkout is suitable.

## NOTE (0)


## Checked and clear

Confirmed the exact five-commit range and HEAD; read all eleven touched files and relevant adjacent functions., 11.1-r6-01: the remaining approval caller passes the judged SHA; four approval-adapter tests passed. A real Engine.approve probe refused head movement during token minting without posting an approval., 11.1-r6-02: deletion removes the outbox-forwarding and disposable-worktree cleanup path responsible for packet loss., Shell argument handling, approval-token environment isolation, and surviving driver-identity enforcement., Removed source-library entry points have no remaining executable callers., Lenses §4–5: no additional local-maxima or dirty-comment findings., Five changed Python files compiled in memory; promote skill lint and git diff --check passed., The review JSONL parsed successfully with 156 records.

## Not applicable

Project-specific domain rules: generic repository., SQL, ORM queries, schema migrations, and data repairs., Async endpoints, frontend rendering, and keyboard-navigation tests., Cross-language coercion and date-window calculations., Release packaging, CI workflow changes, and eval preregistration paired with results., Approval-class declarations: absent at the exact base revision.

**Verdict:** DO NOT SHIP

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- Build: CLAUDE.md declares no build target.
- Full unittest verification: attempted 675 tests; 696 errors and two skips, with temporary-directory creation blocked by the read-only sandbox.
- Python lint with Ruff: executable is not installed.
- Automated gate inventory: gstack-gate-diff could not create its temporary index or artifact directory; changed test hunks were inspected manually.
- Approval-class helper: the required base-SHA invocation cannot resolve origin/<SHA>; inspected the exact base manually.
- Live GitHub App authentication, approval counting, branch protection, and merges were not exercised.
- Live herdr registration and pane execution were not exercised.
- Live SSM/nginx/Docker deployment proof and completion-record producer interoperability were not exercised.
- The author-reported WellMed history/heal probe was not replayed against the external repository.
- Independent specialist subreviews were not run because delegation was not authorized under session instructions.
