# /review — ai-skills @ `c4427d685b133ceab888a207b4b8c61b704cfa1b..baac618a3f157dcc01e62a75be927af4c996c8e9` (1 commits)

**Review:** `12.1-r1` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain n/a — generic repo · lenses ✓
**mode: full (env)**
**Findings:** 2 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 12.1 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (0)


## SHOULD FIX (2)

- **12.1-r1-01** `scripts/tests/test_verdict_gate_limits.py:67` (engine Gate Integrity · scaffolding) — Only the first fix adds the shared lines. Git preserves those trailing lines in subsequent fixes; a real git diff confirmed that later fixes add only their guard lines. Consequently, landed_lib.arrival skips every trunk candidate for fixes 2–4, contradicting the fixture's claimed FIXES × TRUNK workload and weakening the memory regression check. → Give each fix distinct shared markers and include those markers in the corresponding trunk commits. Update both fixture loops and the associated workload claims together.
- **12.1-r1-02** `scripts/tests/test_verdict_gate_limits.py:30` (engine Completeness Gaps · scaffolding) — The timeout kills only the gate process, leaving its active git subprocesses running. A read-only probe reproduced measured() returning -9 while its subprocess's child remained alive. A slow-search regression therefore leaves resource-consuming processes behind after the test fails and its fixture is removed. → Start measured commands in a separate process group and terminate the entire group on timeout. Apply this cleanup in measured(), which serves both tests.

## NOTE (0)


## Checked and clear

PR type: application, Exact revision range, complete changed file, and adjacent fixture and landing-search paths inspected., Shell injection: subprocess arguments use arrays., Sentinel values, monkeypatch identity, call ordering, and guard broadening checked., Memory measurement: direct and waited-for grandchild allocations were detected on macOS., Changed Python file and shared-script compile test passed., git diff --check passed., Lenses: local maxima, silent failure, and dirty comments.

## Not applicable

SQL/data safety, database fields, migrations, and data repairs., LLM output boundaries and prompt changes., New enum values, async endpoints, date windows, frontend, and keyboard navigation., CI/release pipeline changes and version/changelog consistency., Lenses §8: no new production path., Build: CLAUDE.md declares no build., Skill-body lint: no SKILL.md changed., Declared approval classes: absent at the supplied base.

**Verdict:** SHIP

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- Both new tests failed during setup because the read-only sandbox prevents temporary-directory creation; their end-to-end outcomes and ceilings remain unverified.
- The full unittest suite stopped at its first temporary-directory creation failure.
- Python lint could not run: Ruff is unavailable and the repo declares no Python lint command.
- The approval-class checker could not evaluate the supplied SHA because it resolves it as origin/<SHA>.
