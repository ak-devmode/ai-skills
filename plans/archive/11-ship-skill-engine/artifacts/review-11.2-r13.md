# /review — ai-skills @ `5e7f651882e02905770b9c35f03696959954bff7..7fce4fb361c02285a3a6fc44eb35177cd7132813` (8 commits)

**Review:** `11.2-r13` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine SKIPPED (gstack checklist not installed) · domain n/a — generic repo · lenses ✓
**mode: full (env)**
**Findings:** 3 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 11.2 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (1)

- **11.2-r13-01** `scripts/ship.py:1315` (fail-open 2 · reopens 11.2-r10-01) — Blank lines count as replacement work in the rewrite exception. A probe with base=['base'], mine=['feature one','feature two'], other=['develop'], got=['',''] returned gives_up=False; merge_extras likewise returned []. Thus deleting a conflicting block while leaving blank spacing permits pick_own to restore the intentionally discarded edits and stamp provenance that makes landed_state accept them. → Exclude whitespace-only lines from the rewrite calculation and refuse an otherwise empty resolution.

## SHOULD FIX (2)

- **11.2-r13-02** `scripts/ship.py:604` (engine 1) — The since path omits the descendant-run fallback. If a content-changing heal M and a later docs-only commit Q are pushed together, CD runs on Q, while deploying(..., since=M) returns only M. This path waits until timeout for M's nonexistent run despite Q's successful deployment. An in-memory probe returned wait with since=M and done without since for the same history. → Apply the existing descendant-run fallback to the since path too.
- **11.2-r13-03** `scripts/tests/test_ship.py:4224` (engine 1 · scaffolding) — This test stubs gh but now reads the user's real promote App metadata through bot_login(). With APP_DIR pointing to a nonexistent directory and the token cache cleared, both recovery subcases raise Stop. A fresh clone without ~/.config/promote/app.json therefore fails this test independently of jq availability. → Stub bot_login() with a fixed test identity alongside the existing gh stub.

## NOTE (0)


## Checked and clear

Inspected the exact eight-commit range, whole touched files, and relevant adjacent call paths., Earlier findings 11.2-r10-02 through 11.2-r10-08: the identified fixes are present; execution limitations are listed below., Lenses §§3–5: no additional silent-failure, unnecessary abstraction, or dirty-comment defect identified., Lenses §7: scaffolding findings do not block the verdict., Lenses §8: existing promotion outcomes retain real-git critical-path coverage; full execution was restricted., Changed Python files compiled in memory; git diff --check passed., promote/SKILL.md lint passed with zero issues and one advisory note., 43 focused tests passed with the reviewer identity explicitly stubbed.

## Not applicable

Build: CLAUDE.md §6 specifies no build step., Database and browser/UI checks: no surface in this range., Additional domain rule groups: none supplied for this generic repo.

**Verdict:** SHIP AFTER BLOCKING

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- Full unittest verification: attempted 988 tests, with 961 errors, one failure and 17 skips; the read-only sandbox prevented temporary fixture files and repositories.
- Successful real-terminal interaction: the PTY prompt test failed with child EOF in this sandbox.
- Live GitHub approvals, protection, reruns, merges and CD runs: network access is restricted.
- Live AWS SSM serving-state verification: network access is restricted.
- Live Claude Code/herdr handoff invocation was not exercised in this read-only review.
