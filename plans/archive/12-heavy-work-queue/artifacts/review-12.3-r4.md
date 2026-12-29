# /review — ai-skills @ `50d7d9806440639a3a9951d8278b13498dcad1a4..f3beba8b0ed4144d695054a465528d921b8d9064` (1 commits)

**Review:** `12.3-r4` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain n/a — generic repo · lenses ✓
**mode: full (flag)**
**Findings:** 1 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 12.3 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (1)

- **12.3-r4-01** `scripts/heavy_vm.py:166` (engine monthly cap accounting · reopens 12.3-r3-02) — Settlement still undercounts the following month when Auto Scaling replaces an instance. Moving `at` to the earliest launch treats all summed instance minutes as one uninterrupted lifetime, discarding replacement gaps. A probe using the real settle() and spent(), with mocked AWS responses, ran i-1 on December 31 23:50–23:54:59 and i-2 on January 1 00:05–01:04:59: January was charged 55 minutes instead of 60. The understated balance still permits starts beyond the monthly cap. → Calculate monthly overlap separately for each instance's launch-to-termination interval instead of combining lifetimes at the earliest launch timestamp.

## SHOULD FIX (0)


## NOTE (0)


## Checked and clear

Lenses §1: touched files and directly called implementation functions inspected., Earlier finding 12.3-r3-03: resent responses now preserve submission age., Earlier finding 12.3-r3-01: pre-submission marker placement checked against the accepted reframe., Lenses §§3–5: no additional silent-failure, local-maxima, or dirty-comment defects identified., Lenses §7: shipped versus scaffolding severity applied., Python syntax checks and range whitespace checks passed., plan/SKILL.md accretion lint passed with advisory notes.

## Not applicable

Build: repository declares no build., Gstack runtime-LLM heuristic check: changed runtime paths do not use an LLM., Lenses §8: no new branch or query added to an existing shared hot path.

**Verdict:** SHIP AFTER BLOCKING

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- Full unittest suite could not complete meaningfully under read-only permissions; fixture creation failed, and the run was interrupted while waiting in a terminal test.
- Focused test_heavy_vm.py run encountered 30 fixture-creation errors because temporary directories cannot be written.
- Live AWS submission, replacement, and settlement verification was unavailable in the restricted environment.
- Manual Claude Code skill invocation was unavailable.
