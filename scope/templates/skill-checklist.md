<!-- /scope §4: paste into scope.md's ## Skill Sequence. Consider all 18; emit only
     what applies. Collapse an all-N/A cluster to one line. /plan-ceo-review is
     always YES; /promote is YES when the scope merges a deployable PR into a repo with a
     branch ladder (develop → [staging →] main). -->

### Plan Reviews (run first)

| # | Skill | Apply? | When | Notes |
|---|-------|--------|------|-------|
| 1 | /plan-ceo-review | **ALWAYS YES** | 1st | Reframe scope, challenge premises, find the 10-star version |
| 2 | /plan-eng-review | ? | 2nd | Architecture + data flow |
| 3 | /plan-design-review | ? | 2nd | Design audit before implementation |
| 4 | /plan-devex-review | ? | 2nd | DX audit — dev-facing APIs, CLIs, SDKs, docs |

### Implementation Support

| # | Skill | Apply? | When | Notes |
|---|-------|--------|------|-------|
| 5 | /investigate | ? | Pre-impl | Root cause debugging for bug fixes |
| 6 | /design-consultation | ? | Pre-impl | UI/UX design guidance |
| 7 | /design-html | ? | During impl | Production HTML/CSS from approved designs |
| 8 | /design-shotgun | ? | Pre-impl | Generate + compare design variants |

### Review & QA

| # | Skill | Apply? | When | Notes |
|---|-------|--------|------|-------|
| 9 | /review | ? | After impl | Pre-landing diff review |
| 10 | /health | ? | After impl | Code quality score (linter, tests, dead code) |
| 11 | /qa | ? | After ship | Browser-based QA on staging |
| 12 | /qa-only | ? | After impl | Run test suite (go test, npm test) |
| 13 | /browse | ? | During QA | Headless browser for UI verification |
| 14 | /devex-review | ? | After impl | Live DX audit — docs, getting-started, TTHW |
| 15 | /setup-browser-cookies | ? | Pre-QA | Set up browser session for QA |

### Ship & Post-ship

| # | Skill | Apply? | When | Notes |
|---|-------|--------|------|-------|
| 16 | /promote | ? | After the scope's PRs merge to develop: ask Alex, never start it | Exactly the scope's PRs develop → staging → main (Alex types the main leg). N/A with no deployable PR, or only single-branch repos. Chatwoot: whole tip, no deploy proof (D27) |
| 17 | /document-release | ? | Post-ship | Sync docs with changes |
| 18 | /retro | ? | End of sprint | Retrospective |

---
