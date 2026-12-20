# Verify report — unit 11.1

**mode: full (env)**

**Run:** `11.1-20261220T095954-6003` · **Judge:** codex gpt-6.1-sol · **Table revision:** 5
**Gate:** ADVISORY — would block (11.1, 6 block(s), 0 not judged, mode advisory) · ⚠ judge: review claude-fallback codex timed out ⚠ verify advisory: 6 blocked — see verdict-gate.py --unit 11.1
**Gate read git from:** ai-skills: /Users/alexknecht/.herdr/worktrees/ai-skills/verify-11-1 (concurrency/11-11.1)

## 1. Checks

| Check | Result | Rung | Reason |
|---|---|---|---|
| deploy-proof-serving-colour | fail | 4/4 | judge downgraded runner pass: A read-only after_merge regression probe returned wait after successful CD with an absent completion record and an old serving image, violating the required immediate STOP. |
| init-configs-approved | fail | 2/2 | judge: Neither declared docs repository contains ship.toml. Progress still marks config and dry-run review pending, and no approval or real dry-run artifact was supplied. |
| p1-names-resolve | pass | 4/4 | runner: exit 0; judge concurs |
| p1-no-overbuild | pass | 2/2 | judge: The module boundaries follow D50–D60. Reviewer approval and completion-record handling correspond to recorded D64/D65 decisions; no unnecessary framework was found. |
| p1-rejections-justified | pass | 4/2 | runner: 0 rejected dispositions in the review log — nothing to audit |
| p1-scope-deliverables | fail | 2/2 | judge: The engine, adapters, shared helpers and skill landed, but required config approval remains unfinished and the prod-confirmation and immediate deploy-STOP contracts fail. |
| pr-block-roundtrip | pass | 4/4 | runner: exit 0; judge concurs |
| prod-gate-token | fail | 4/4 | judge downgraded runner pass: A read-only regression probe using real drive/prod_gate methods reached the main merge after intent changed while the confirmation prompt awaited yes. |
| ship-one-line-output | pass | 4/4 | runner: exit 0; judge concurs |
| ship-skill-lint | pass | 4/4 | runner: exit 0; judge concurs |
| ship-unit-tests | inconclusive | 4/4 | judge downgraded runner pass: The recorded suite genuinely passes, but its inner-develop-merge fixture creates no inner merge. The planned three-repo, two-scope integration case is also absent. |

## 2. Findings

- **high** · conformance · `prod-gate-token` · scripts/ship.py:520 — prod_gate hashes intent before the blocking TTY prompt and never rechecks it after yes. A probe changed the observed intent during ask(); drive still called gh.merge for main and returned done. Removing a PR from the block while confirmation waits therefore does not invalidate that merge. Revalidate intent after confirmation and before mutation.
- **high** · conformance · `init-configs-approved` · plans/11-ship-skill-engine/progress.md:65; kalpa-docs/ship.toml; pmg-docs/ship.toml — Both required ship.toml files are absent from their declared project repositories, and the human review remains pending. No real dry-run plan or Alex approval is present. The handback's statement that task 1.6 was skipped does not satisfy the current required finish condition.
- **medium** · conformance · `deploy-proof-serving-colour` · scripts/ship_lib.py:538; scripts/ship.py:581 — Upstream checks return image/mid-swap/unhealthy before the completion record is validated. Consequently an absent record combined with an old image takes the polling path instead of stopping immediately. The after_merge probe returned wait for ParameterNotFound; the existing missing-record test supplies an otherwise healthy, correct image.
- **medium** · test-plan · `ship-unit-tests` · scripts/tests/test_ship.py:258; scripts/tests/test_ship.py:323 — The inner-merge test branches the feature from origin/develop, then merges that unchanged origin/develop after its first commit. Develop never advances between those operations, so Git reports already up to date and creates no inner merge. The required rider/merge-resolution history is untested despite the test name.
- **medium** · test-plan · `ship-unit-tests` · plans/11-ship-skill-engine/artifacts/eng-review-test-plan.md (Critical Paths); scripts/tests/test_ship.py — The planned producer/service/gateway run across three tiers and two scopes is absent. Existing dependency tests stop during planning; the two-repo execution test covers a missing ladder level. None verifies producer deploy proof before consumer promotion, followed by heals and PR-block publication across multiple scopes.

## 3. Lever candidates

Recorded, not built: a lever is built on the second sighting (verify-contracts.md §4.9).
- `ship-unit-tests` — `multi-repo-integration-fixture` · gap: Dependency-ordered execution across multiple scopes lacks end-to-end evidence. · lever: Use the existing real-git/FakeGH/FakeHost harness for the planned three-repo, two-scope run, asserting deploy order, heals and published cells. · run `11.1-20261220T095954-6003`

## 4. Feature map

`n/a`

## 5. Gate blocks

- `p1-scope-deliverables` — verdict is fail
- `ship-unit-tests` — verdict is inconclusive
- `prod-gate-token` — verdict is fail
- `init-configs-approved` — verdict is fail
- `deploy-proof-serving-colour` — verdict is fail
- `review-acceptance` — review outcomes not accepted
