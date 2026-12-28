# /review — wellmed/wellmed-infrastructure @ `9c3271a41d719336e69f1cffc2d1aec495444156..2d7c83a3ea0e4a1f1664e2b5fba5d093ed7425b9` (1 commits)

**Review:** `11.4-r1` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain ✓ (wellmed) · lenses ✓
**full**
**Findings:** 4 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 11.4 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (0)


## SHOULD FIX (4)

- **11.4-r1-01** `.github/workflows/_reusable-ci.yml:402` (engine Shell Injection) — count1_pkgs is interpolated directly into shell source here and at line 406. A value containing command substitution executes commands; a harmless printf probe executed twice. This turns package configuration into executable code in the job that has infrastructure credentials configured. → Pass count1_pkgs through a step environment variable and split it into an array with read -r -a. Remove both direct interpolations from the run script.
- **11.4-r1-02** `.github/workflows/_reusable-ci.yml:407` (fail-open lenses §2) — Unmatched count1_pkgs entries are silently ignored. A stale package name, trailing-slash directory, or Go package pattern leaves the intended tests cache-eligible while CI succeeds. The selection probe confirmed these cases produce an empty COUNT1 list without an error. → Narrow the contract to exact discovered package directories and reject every unmatched entry before running tests. Apply the same contract to the input description and caller-variable documentation.
- **11.4-r1-03** `.github/workflows/_reusable-ci.yml:401` (domain 3.8) — The new package partitioning and coverage merge have no committed regression tests. The hand-back cites an ad hoc shell snippet; the existing bootstrap tests do not exercise this logic or its failure paths. → Add focused tests executing the actual workflow script with a stub go command: mixed/all forced packages, unmatched configuration, test-command failures, and a single merged coverage header.
- **11.4-r1-04** `templates/workflows/ci.yml:52` (doc-claim lenses §6) — The comment still says push deliberately stays develop-only and explains why staging/main pushes were removed, contradicting the new triggers below. The shared workflow repeats the obsolete develop-only claim at lines 99–100. → Delete both obsolete trigger explanations; the new trigger documentation already describes the current behavior.

## NOTE (0)


## Checked and clear

Exact revision range, complete changed files, and required adjacent code inspected., Workflow YAML and embedded Bash syntax; actionlint with ShellCheck passed., Action-pin format and git diff --check passed., Cache restore/save conditions, test-command failure propagation, and backward-compatible workflow inputs inspected., Domain §3.1: added output contains no credentials or PHI., Bootstrap plan goldens: all eight tiers matched through read-only execution.

## Not applicable

Domain §§3.2–3.6: no SATU SEHAT/FHIR, table writes, clinical placement, tenant queries, or application-stack changes., Domain §3.7: no proto, data schema, OpenAPI, or event-payload changes., Generic SQL/data safety, LLM boundaries/prompts, enums, async mixing, column safety, timing assertions, keyboard loops, frontend rendering, and artifact publishing: no surface., Lenses §§4–5: no separate local-maxima or dirty-comment defect identified.

**Verdict:** SHIP

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- go-sdk build: cannot create /tmp/go-build directories on the read-only filesystem.
- go-sdk tests: cannot create /tmp/go-build directories on the read-only filesystem.
- Adapter-module build: cannot create /tmp/go-build directories on the read-only filesystem.
- Adapter-module tests: cannot create /tmp/go-build directories on the read-only filesystem.
- go-sdk lint: golangci-lint context loading failed with 'no go files to analyze'.
- Adapter-module lint: golangci-lint context loading failed with 'no go files to analyze'.
- operations/test-bootstrap-diff.sh: mktemp failed on the read-only filesystem.
- operations/test-bootstrap-plan.sh could not complete its standard execution because temporary diff files were unwritable; goldens were checked separately.
- Automated approval-class scan rejected the supplied SHA as an unresolved origin/<base> ref; direct inspection found no approval-class declaration at the range base.
- Live GitHub Actions cache restore/save, branch isolation, and cache-hit behavior were not exercised.
