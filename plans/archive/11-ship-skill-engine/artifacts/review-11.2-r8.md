# /review — ai-skills @ `567782da66aaf4942e6c2b8356bdff3e3df1dac5..b4cad155ece9f656ec0eb898bbb08aed4a151459` (3 commits)

**Review:** `11.2-r8` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain n/a — generic repo · lenses ✓
**mode: full (env)**
**Findings:** 4 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 11.2 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (1)

- **11.2-r8-01** `scripts/ship.py:507` (fail-open lenses.2) — Healing silently disappears when a repo lacks an intermediate ladder level. The committed PMG config gives pmg-integrations and pmg-manifest develop/main only; this filter excludes both global edges, so a main promotion reports DONE without healing main back into develop. A read-only probe confirmed zero heal calls. → Build healing edges from each repo's configured levels instead of filtering adjacent global edges. Test both the full ladder and develop/main, asserting that the promoted main commit becomes an ancestor of develop.

## SHOULD FIX (3)

- **11.2-r8-02** `scope/SKILL.md:473` (engine Completeness Gaps) — The mandatory rule includes deployable repos with only one deployment branch. Such a repo has deployable PRs, but ship.py rejects every destination unless it is above the ladder's first level; a main-only configuration returns STOP. The generated checklist therefore requires a step the engine cannot perform. → Require /promote when PRs need advancement through a supported branch ladder. Apply the same condition to the N/A table and skill-checklist template; single-branch deployments should retain their existing merge/deploy workflow.
- **11.2-r8-03** `README.md:16` (doc-claim lenses.6) — The exact-scope and deploy-proof guarantees omit the accepted scope-11 D27 exception. Engine.scripted() passes only --to to promote-chatwoot.sh, which advances whole branch tips and leaves production deployment to host cron. A selected scope can therefore carry unrelated Chatwoot PRs, and script success does not prove production is serving them. The same guarantees appear in scope/SKILL.md:474, concurrency/SKILL.md:475–476 and the checklist template. → Qualify these entry-point guarantees with the existing D27 script exception. Reserve exact PR selection and serving-colour proof for the native paths that provide them, preserving the accepted adapter decision.
- **11.2-r8-04** `plans/11-ship-skill-engine/progress.md:33` (doc-claim lenses.6 · scaffolding) — The added live-run and cleanup entries leave Resume Context pointing at supervising the original 11.1/11.4 lanes and running initial dry runs, with 'Key files changed: None yet'. A cold resume is directed to repeat completed work instead of continuing the remaining scope tasks. → Refresh Resume Context to the actual last action, next action and remaining gates. Keep historical decisions and handbacks unchanged.

## NOTE (0)


## Checked and clear

PR type: application., Exact three-commit range and all touched files read, including moved handbacks; adjacent promotion selection, execution, proof and healing paths inspected., Gate Integrity: removed tests belonged to the retired command; no active callers of promote-train.py remain., Shell Injection, Enum & Value Completeness, LLM Prompt Issues and version consistency checked for the changed routing., Changed skill frontmatter passes deterministic lint: 0 issues; git diff --check passes., Fourteen read-only promotion tests pass., Local-maxima and dirty-comment checks found no additional defects in the changed behavior.

## Not applicable

SQL & Data Safety and Column/Field Name Safety: no database changes., Async/Sync Mixing, Time Window Safety and Type Coercion at Boundaries: no matching changed surface., Timing-Dependent Tests and Keyboard-Count Test Loops: no added or relaxed timing/browser assertions., View/Frontend and Distribution & CI/CD Pipeline: no matching changes., Lenses §8: no runtime branch added to an existing shared hot path., Build: CLAUDE.md §6 declares no build target. Approval Classes: no declaration exists at the requested base.

**Verdict:** SHIP AFTER BLOCKING

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- Full unittest suite: attempted with fail-fast, but the first fixture failed because the read-only sandbox has no writable temporary directory; real-Git promotion fixtures could not execute.
- Interactive Claude Code/herdr invocation and skill registration were not exercised.
- Live GitHub/AWS run claims, App approvals and serving-host deployment proofs were not independently verified.
- Independent specialist subreviews were not run.
