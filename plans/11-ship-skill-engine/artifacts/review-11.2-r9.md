# /review — wellmed/wellmed-infrastructure @ `e161a9ab0986fcf524ba9f5c78642438fc26ebf6..e86c706ebdcdceebd0f939ebb5d92dfeb8a4c23a` (2 commits)

**Review:** `11.2-r9` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain ✓ (wellmed) · lenses ✓
**mode: full (env)**
**Findings:** 3 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 11.2 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (1)

- **11.2-r9-01** `operations/render-env-files.sh:97` (engine Credential safety) — This pre-existing adjacent callee makes decrypted shared and service credentials world-readable with chmod 0644. Every deployment invokes it, exposing the temporary file and potentially /etc/<service>.env to other local users. → Remove chmod 0644 and preserve mktemp's restrictive mode and deploy-user ownership when copying, including over existing destination files. This single renderer handles every service.

## SHOULD FIX (2)

- **11.2-r9-02** `operations/production-deploy.sh:1362` (silent-failure lenses.3) — The adjacent backbone lookup contradicts the non-gating sync contract: a failing docker ps makes this assignment fail under errexit, terminating the deployment after traffic switches without recording backbone_unreachable. Its stderr is discarded. An in-memory probe reproduced exit 1 with no diagnostic; the new harness does not enable errexit. → Handle lookup failure explicitly, retain its diagnostic, and record backbone_unreachable before continuing. Add this failure case under strict mode alongside the step75 tests.
- **11.2-r9-03** `.github/workflows/_reusable-ci.yml:436` (engine Gate Integrity RH-15 · scaffolding) — The fleet-wide timeout increase allows 7–12-minute stalls to pass the former gate. The duration claim in the comment and commit is unverified, and this test-only timeout fix provides neither a forced-regression probe nor the required before/after P(fail | regression). The same relaxation occurs in go-test-split.sh at lines 47 and 52. → Provide the measured owner decision and before/after forced-regression evidence covering all three invocations; otherwise retain the 7m gate.

## NOTE (0)


## Checked and clear

PR type: mixed — CI/infra and scripts/tooling., Read all five changed files at e86c706e and required adjacent implementations and consumers., bash -n and ShellCheck at warning severity passed for all four changed shell scripts., Actionlint passed with the CI ShellCheck severity setting; git diff --check passed., 3.1: Added log output contains aggregate sync counts rather than credentials or PHI., Enum completeness: deferred is preserved by obs_sync and rejected as unconverged by promotion consumers., 3.8: Regression cases cover converged, deferred, failed and missing summaries; direct execution of the actual parser passed those cases., Local-maxima and dirty-comment checks found no additional defect in the added code.

## Not applicable

3.2: SATU SEHAT/FHIR., 3.3–3.6: Changed table ownership, canonical records, tenant queries, ORM writes, module paths and timezone handling., 3.7: Proto, database-schema, OpenAPI and event-payload changes., Generic checklist: SQL changes, LLM trust boundaries, async Python, frontend rendering and cross-language coercion.

**Verdict:** SHIP AFTER BLOCKING

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- operations/test-deploy-swap.sh: the read-only sandbox cannot create its temporary fixtures; flock is also unavailable.
- operations/test-go-test-split.sh: the read-only sandbox cannot create its temporary fixtures.
- Go builds at the requested HEAD: both module trees differ from the checkout, and write restrictions prevent materializing and building the target revision.
- Go module test suites at the requested HEAD: target checkout and writable test directories are unavailable.
- golangci-lint for both target Go modules: the requested revision cannot be materialized in this read-only workspace.
- Automated approval-class scan: the helper incorrectly resolves the supplied base SHA as origin/<SHA>. Manual inspection confirmed no declared approval-class file at the exact base.
- Historical CI runtime verification and forced-regression timing for backbone's etude suite were not performed.
- Live Docker/backbone/SSM deployment integration was not executed.
