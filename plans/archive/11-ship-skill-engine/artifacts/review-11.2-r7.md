# /review — ai-skills @ `b6b7c98ba7e9f5a452cf5084eed9747d8ee20a27..a74cd1997b020f05e11aea26f0578c152c2baf52` (1 commits)

**Review:** `11.2-r7` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain n/a — generic repo · lenses ✓
**mode: full (env)**
**Findings:** 4 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 11.2 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (0)


## SHOULD FIX (4)

- **11.2-r7-01** `scripts/ship.py:972` (engine Completeness Gaps) — The new recovery instruction cannot resolve this stop. In the added test's scenario, including s0 alongside s1 still stops on #2: make_plan classifies every PR against origin/staging before trial-picking prerequisites. File overlap also does not establish that an earlier PR is required. The diagnostic replaces the necessary manual-resolution instruction with misleading advice. → Preserve D53's partial-landing stop and manual-resolution instruction. Describe overlapping earlier PRs only as possible prerequisites unless validated. Apply this wording to planning, todo, and resumed builds.
- **11.2-r7-02** `scripts/ship.py:1125` (engine Prerequisite scope lookup) — The scope lookup used by the new diagnostic matches only the PR number across all repositories. If another repository's #1 appears first, looking up svc #1 returns that unrelated scope. This was reproduced with valid parsed PR blocks and affects both partial-landing and failed-pick diagnostics, potentially directing operators to promote unrelated work. → Pass the repository identity into find_scope and match the repository/PR pair throughout both diagnostic paths.
- **11.2-r7-03** `scripts/ship.py:1663` (silent-failure Lenses §3) — A macOS caffeinate startup failure is silently swallowed, while executable absence also silently skips protection and child stderr is discarded. Injecting an OSError makes stay_awake return normally, so promotion proceeds without the protection introduced to prevent hour-long sleep stalls. → Make missing-helper and spawn failures visible on macOS, and retain child error diagnostics. Keep the explicit off-macOS no-op.
- **11.2-r7-04** `scripts/ship.py:1103` (engine Completeness Gaps) — The new 500-commit cutoff runs before filtering for relevant files or listed PRs. Consequently, 500 unrelated commits hide an older prerequisite that the previous path-filtered search could identify. A 501-entry probe with the sole overlapping prerequisite last returns None, losing the scope-to-add diagnostic required by D43 for failed picks. → Remove the pre-filter [:500] cutoff from prereq_of and cover an older prerequisite preceded by unrelated commits.

## NOTE (0)


## Checked and clear

PR type: application; reviewed the specified commit range using revision snapshots because the checkout is newer., Lenses §1: read both touched files completely and traced changed callers and relevant callees., Shell Injection: new subprocess calls use argument arrays., Gate Integrity: test additions do not remove assertions or relax existing gates., Fail-open verification: partial landings and unreadable preservation checks still stop., Lenses §4–5: no duplicate mechanism or dirty-comment defect found., Lenses §8: existing real-Git tests assert legacy staging/main outcomes; execution limitations are listed below., Both changed Python files compiled successfully in memory at the requested HEAD., Both new mocked macOS/Linux tests passed., git diff --check passed for the specified range.

## Not applicable

SQL, database schema, migrations, and new shared-state concurrency., LLM output boundaries, prompt contracts, and new enum values., Async execution, cross-language type coercion, and column-name safety., Version/changelog changes, date-bucket windows, and new timing assertions., Frontend rendering and browser keyboard tests., CI configuration, release artifacts, and publish workflows., Skill frontmatter and skill Markdown linting., Build command: this repository declares no build., Declared approval classes: no approval-classes.json exists at the range base.

**Verdict:** SHIP

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- Complete test_ship.py execution: the exact-revision suite stopped when a fixture could not create a temporary directory in the read-only sandbox; real-Git regression tests remain unexecuted.
- Python linting: Ruff and Pylint are unavailable; python3 -m ruff reported no installed module.
- Automated approval-class scan: the tool prepends origin/ to the supplied base SHA and cannot resolve it; no refs could be created.
- Live sleep-prevention verification: mocked startup tests and the local caffeinate manual were checked, but an actual sleep/wake cycle was not performed.
