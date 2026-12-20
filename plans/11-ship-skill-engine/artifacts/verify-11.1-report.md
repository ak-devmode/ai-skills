# Verify report — unit 11.1

**mode: full (env)**

**Run:** `11.1-20261220T122005-bcf8` · **Judge:** codex gpt-6.1-sol · **Table revision:** 5
**Gate:** ADVISORY — would block (11.1, 3 block(s), 0 not judged, mode advisory) · ⚠ judge: review claude-fallback codex timed out ⚠ verify advisory: 3 blocked — see artifacts/verify-11.1-report.md
**Gate read git from:** ai-skills: /home/alexk/.herdr/worktrees/ai-skills/concurrency-11-11-1 (concurrency/11-11.1)

**[CONVERGENCE] verify 11.1 run 2 of 2: STOP — ask the user: one more run, or stop here (verify/SKILL.md §3.9)**

## 1. Checks

| Check | Result | Rung | Reason |
|---|---|---|---|
| deploy-proof-serving-colour | fail | 4/4 | judge downgraded runner pass: A read-only probe reproduced after_merge returning done with deploy n/a for an init-supported workflow_run deployment, without checking CD or the host. |
| init-configs-approved | inconclusive | 2/2 | judge: Progress records approval, but neither ship.toml nor its cited commit exists in the available docs repositories. The real dry-run output is unavailable. |
| p1-names-resolve | pass | 4/4 | runner: exit 0; judge concurs |
| p1-no-overbuild | pass | 2/2 | judge: The engine, adapters and shared helpers follow the scoped boundaries and recorded decisions; no unnecessary framework was found. |
| p1-rejections-justified | pass | 4/2 | runner: 0 rejected dispositions in the review log — nothing to audit |
| p1-scope-deliverables | fail | 4/2 | judge: Reproduced a source-merge gate bypass and a deployment-proof bypass. The specified PMG workflow-only proof mode is also absent. |
| pr-block-roundtrip | pass | 4/4 | runner: exit 0; judge concurs |
| prod-gate-token | pass | 4/4 | runner: exit 0; judge concurs |
| ship-one-line-output | pass | 4/4 | runner: exit 0; judge concurs |
| ship-skill-lint | pass | 4/4 | runner: exit 0; judge concurs |
| ship-unit-tests | pass | 4/4 | runner: exit 0; judge concurs |

## 2. Findings

- **high** · conformance · `p1-scope-deliverables` · scripts/driver-merge.py:789 — During the App update wait, any head different from the originally judged head is accepted after checking required CI. It overwrites facts.head without rerunning the review, floor or CI-definition gates. A read-only merge() probe judged A, observed a later pushed C after update-branch, and issued --match-head-commit C successfully. Pin the update result and reject unrelated movement, or rerun all gates.
- **high** · conformance · `deploy-proof-serving-colour` · scripts/ship.py:565 — init recognizes workflow_run deployments at deploys_level(), but execution only evaluates push filters. A workflow_run targeting main therefore becomes deploy n/a. The regression probe returned done without invoking CD or host proof, bypassing the serving-colour and completion-record requirements.
- **medium** · conformance · `p1-scope-deliverables` · scripts/ship.py:596; scope.md:311 — The scope explicitly permits pmg-integrations to prove deployment through its self-hosted deploy run. Every normal deploying repo instead enters the SSM/nginx/container proof path; no workflow-only mode exists. A probe using its actual deploy workflow and successful CD stopped with 'no deploy host for main'.
- **medium** · test-plan · `p1-scope-deliverables` · scripts/tests/test_ship.py:500 — The planned content-changing-heal deployment case remains uncovered. The hotfix convergence fixture configures no CD workflow, while the three-repo CD fixture heals equivalent trees. Neither proves that a content-changing heal waits for and verifies deployment.
- **medium** · evidence · `init-configs-approved` · plans/11-ship-skill-engine/progress.md:51 — The approval entry cites kalpa-docs cc34bda0, pmg-docs 914e0c3 and intent cf0a5bbc7ad9. Both config files and cited commits are unavailable in the supplied checkouts, and no captured real dry-run output accompanies them. The author's entry alone cannot establish config correctness.

## 3. Lever candidates

Recorded, not built: a lever is built on the second sighting (verify-contracts.md §4.9).
- `init-configs-approved` — `external-repo-evidence-missing` · gap: The external config revisions and real init/dry-run evidence are unavailable to the judge. · lever: Provide a read-only evidence bundle containing both ship.toml files at the cited commits, pinned repo revisions, and actual init --check and plan output. · run `11.1-20261220T122005-bcf8`

## 4. Feature map

`n/a`

## 5. Gate blocks

- `p1-scope-deliverables` — verdict is fail
- `init-configs-approved` — verdict is inconclusive
- `deploy-proof-serving-colour` — verdict is fail
