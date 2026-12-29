# /review — ai-skills @ `5ab07d9c7bac7f1970f5b367aa07b35ee9f65c0f..50d7d9806440639a3a9951d8278b13498dcad1a4` (1 commits)

**Review:** `12.3-r3` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain n/a — generic repo · lenses ✓
**mode: full (flag)**
**Findings:** 3 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 12.3 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (2)

- **12.3-r3-01** `scripts/heavy.py:1231` (fail-open 2 · reopens 12.3-r1-02) — Reattachment still permits duplicate execution. The AWS hint exists only on the submitting caller and is written after submission returns. If that caller dies after AWS accepts, or another machine retries after the box becomes free, this branch skips AWS entirely. A probe confirmed zero AWS lookups despite an active AWS twin. Even with the hint present, failed AWS discovery or inspection returns None, allowing reach() to submit another copy on the box. → Check runner-held job ownership before capacity selection instead of gating discovery on a caller-local hint. Refuse to create another copy when a known owner's state cannot be inspected.
- **12.3-r3-02** `scripts/heavy_vm.py:173` (engine Step 3 · reopens 12.3-r1-08) — The overlap calculation assumes settled usage begins at the reservation timestamp. settle() replaces minutes with actual instance lifetime but leaves at unchanged, so launch delays undercount the following month. Using the real settle() and spent() functions, a reservation at December 31 23:50 followed by an instance running January 1 00:05–01:04:59 settled to 60 minutes but charged January only 50. That understated balance permits starts beyond the monthly cap. → Calculate settled monthly usage from the actual launch/end intervals. Retain the conservative reservation estimate until that monthly breakdown is available.

## SHOULD FIX (1)

- **12.3-r3-03** `scripts/heavy.py:1311` (engine Step 3 · reopens 12.3-r1-11) — Queue age is still lost after a dropped submission acknowledgement. Only joined responses contain waited; retrying the accepted token returns resent without it, and this timer defaults the age to zero. A probe with a job already waiting 900 seconds scheduled another 600-second delay. Repeated interrupted reattachments can therefore continue postponing the notification. → Return elapsed waiting age from the resent branch of op_submit as well as the joined branch.

## NOTE (0)


## Checked and clear

Lenses §1: read all six changed files and directly called functions at the specified HEAD., Earlier fixes 12.3-r1-03, -04 and -05: in-memory probes confirmed unreachable shutdown performs no capacity write, live or unarchived jobs prevent closure, and closed queues reject new submissions., Earlier fixes 12.3-r1-06 and -10: box-owned result lookup avoided AWS discovery; HEAVY_ASK_AFTER='' --help exited successfully., Earlier fixes 12.3-r1-01, -07, -09 and -12 through -15: inspected the fixes and adjacent behavior; all four permission-gate tests passed., Lenses §5: no dirty workaround comments found., Changed Python files passed AST parsing; git diff --check passed.

## Not applicable

Build: the repository declares no build step., Skill frontmatter, versioning and body-format rules: no SKILL.md files changed., Scaffolding-document checks: no plan, progress or finish-table documents changed.

**Verdict:** SHIP AFTER BLOCKING

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- Full unittest suite: attempted, but filesystem-dependent tests failed under the read-only sandbox; interrupted after a terminal test stalled. Existing end-to-end path tests could not be verified.
- VM integration suite: attempted 33 tests; 29 errored because temporary directories could not be created.
- Python lint: attempted python3 -m ruff; Ruff is not installed. Pylint and Flake8 are also unavailable.
- CloudFormation lint: cfn-lint is unavailable.
- Live AWS/SSM shutdown and archival verification: no live infrastructure was exercised in this restricted environment.
