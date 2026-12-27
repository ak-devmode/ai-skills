# /review — wellmed/wellmed-infrastructure @ `362f10894698241cc7e9af3a45238e3ed5d09e57..07f33d528a9cf5857cce96415ef8f36be58735d9` (3 commits)

**Review:** `11.3-r17` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine SKIPPED (gstack checklist not installed) · domain ✓ (wellmed) · lenses ✓
**mode: full (env)**
**Findings:** 1 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 11.3 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (0)


## SHOULD FIX (0)


## NOTE (1)

- **11.3-r17-01** `.github/workflows/_reusable-nightly-backmerge.yml:139` (doc-claim lenses §6) — The new guarantee that every Git error is named in the PR body is false. Injecting exit 128 into held()'s merge-tree call produces at_risk exit 0 with an ordinary hotfix entry and empty stderr. The PR is raised conservatively, but its note contains no error diagnostic. → Narrow the comment to the inventory and initial merge-test failures whose diagnostics are actually preserved.

## Checked and clear

11.3-r16-01: failed commit and merge enumeration now prevents suppression of the backmerge PR., 11.3-r16-03: the reducer checks each fixture's exit status and includes a crash-after-PASS regression case., 11.3-r16-04: documented unlock selectors match ship.py and ship_lib.py., Domain §3.1: modified diagnostic output., Domain §3.8: regression-test and documentation surface., Lenses §§1–5, §7–8: adjacent code, verification decisions, error handling, simplification, comments, severity and existing paths., actionlint, Bash syntax checks for the fixture script and workflow run blocks, and git diff --check passed., The supplied failing runner checks do not execute code changed by this range.

## Not applicable

Domain §3.2: SATU SEHAT/FHIR., Domain §3.3: database write ownership., Domain §3.4: clinical record placement., Domain §3.5: tenant/workspace queries., Domain §3.6: listed stack footguns., Domain §3.7: schema, protocol and event contract changes.

**Verdict:** SHIP

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- Run operations/test-backmerge-guard.sh: its temporary repositories, shim and output files require writes unavailable in this read-only sandbox.
- Verify live GitHub Actions execution and PR creation: network access is restricted.
