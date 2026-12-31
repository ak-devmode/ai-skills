# Key files (CLAUDE.md §4)

> Moved verbatim from `CLAUDE.md` on 2026-10-29 to keep CLAUDE.md under the 40k load limit. Section numbers are unchanged, so `CLAUDE.md §N` references land on the stub there, which points here.

## 4. Key files

```
prd/SKILL.md                    — PRD generator
scope/SKILL.md                  — task scoping + skill router (judgment + gates only)
scope/references/               — conventions + postmortems, loaded on demand
scope/templates/                — scope.md / progress.md / plan-stub / skill-checklist
plan/SKILL.md                   — task execution engine (Phase 0 + Pattern-First Rule)
plan/tests/verification-recipes.md  — manual test recipes for /plan rules
closeout/SKILL.md               — local self-heal
closeout-extended/SKILL.md      — cross-repo recursive self-heal
closeout-extended/tests/upward-traversal-recipe.md
cross-repo-init/SKILL.md        — trio bootstrap + maintenance (invoked by /closeout Step 8)
cross-repo-init/templates/      — CROSS-REPO / ARCHITECTURE / CLAUDE templates + examples
markdown-style/SKILL.md         — markdown formatting rules
review/SKILL.md                 — pre-landing review: lean by default (one Sonnet pass over a packed bundle); full = codex gate, Claude (gstack engine) fallback
review/rules/                   — domain.md (Kalpa/PMG groups) + lenses.md (§7: scaffolding never blocks), read by every executor
review/prompts/                 — review.md (codex/full) + review-lean.md (the lean bundle's head)
review/scripts/review.py        — review prompt / findings log (stable IDs) / dispositions
verify/SKILL.md                 — independent verification: runner + judge (lean Sonnet, or codex in full mode) + gate; fix loop capped (its §3.9)
verify/scripts/judge.py         — judge prompt render (--lean bundle) / answer record (+ retry prompt) / report (every executor)
verify/scripts/demo.py          — `/verify --demo`; also the eval (`VERIFY_EVAL=1` runs it from the suite)
verify/tests/fixtures/notes/    — the planted-defect fixture (6 defects, clean control, repaired copies)
templates/verify-contracts.md   — verification contracts: finish table, verdict log, gate, dispositions
kalpa-*/SKILL.md                — WellMed/Kalpa project skills (flat, namespaced — §3.8)
member-record-amend/SKILL.md    — PMG Padma Care record-edit skill
templates/closeout-prep.md.template   — ledger schema (shared by /plan + /closeout); starts empty
templates/examples/             — filled examples of every template (never copied into output)
scripts/README.md               — contracts + exit codes for the shared scripts
scripts/resolve-plans-dir.sh    — plans-dir resolution (one owner, 5 callers)
scripts/claim-scope-number.sh   — scope numbering, race-defensive across 4 sources
scripts/plans-publish.sh        — commit named plans paths; on a shared trunk rebase, push, read back (/plan §8.5b)
scripts/ff-local-trunk.sh       — fast-forward the local trunk after a worktree merges (closeout §13.6)
scripts/plans-index.py          — plans index: add/status/move write per-scope records; render/migrate/check
scripts/todo-stats.py           — TO-DO.md counts for the SessionStart hook (counts only)
scripts/plans-folder.sh         — plan/scope folder create + related-file sweep (no clobber)
scripts/context-gather.sh       — /scope + /prd Step-0 context (greps the index, skips CLAUDE.md)
scripts/stamp-executed-by.sh    — /plan §3.1 `Executed by` stamp from git config; starts the phase clock
scripts/phase-clock.py          — expected / worked / waiting / paused time per phase (`times.jsonl` in the scope folder)
scripts/phase-report.py         — the report a phase ends with (`--phase N`: an earlier phase of a several-phase plan file)
scripts/plan-ready.py           — /plan §5.3 may this plan run? the author's push is the go signal
scripts/next-work.py            — /plan §6.10 what a driver can take next past a parked phase (records only)
scripts/scope-end.py            — /scope §5.4 refuses a scope that names no target end
scripts/repo-graph-check.py     — /plan §5.6.1 Repo Graph freshness gate (exit-coded)
scripts/ledger-init.sh          — /plan §5.13 closeout-prep.md bootstrap / phase header
scripts/prod_yes.py            — ship.py's production question as a card: a press or a typed line, for exactly the list (rules: the queue's contract, section 13)
scripts/card.py                — decision cards for Alex: raise, read, decide, take over a scope, end a phase; the outbox
scripts/answer-collector.py    — login item (scripts/login/): tells this machine's agents that Alex answered
scripts/card-hook.py           — reminds an agent of its cards at its start and every turn (Claude and Codex)
scripts/dispatch-log.py         — /concurrency JSONL dispatch log, read-back verified
scripts/placement.py            — /concurrency §5.1 facts: headroom per machine × account × seat, box base check, fetch-back
scripts/herdr-pane.sh           — herdr pane identity (rename + metadata) + grid builder
scripts/herdr-ui.py             — the one way scripts reach Herdr: the app or the terminal version
scripts/herdr-slot.py           — claim / free / status for the panes of the 3x2 lanes grid
scripts/close_check.py          — whether a terminal may be closed: what would be lost (herdr-ui.py close, close-self)
scripts/heavy.py                — run a big test or build on another machine, queued (/plan §6.3.1)
scripts/heavy_vm.py             — its AWS machine on demand: heavy-vm.yaml (stack), heavy-vm-setup.sh (tools), heavy-vm-gate.py (the yes)
scripts/snapshot_lib.py         — a repo's exact files on another machine; shared by heavy.py and port-driver.py
scripts/port-driver.py          — move a driver, its lanes and unsaved work between machines (/port-to-homelab)
scripts/ship-handoff.py         — /promote §3.2.1: steward file from ship.toml, pane for the built-in /ship, wait on the PR
scripts/repo-survey.sh          — /cross-repo-init default/survey branch + MERGED/SQUASHED/LIVE
scripts/lint-skill.py           — accretion linter for SKILL.md (dup-number/frontmatter/stale-name fail; growth/duplicate/size advise)
scripts/resolve-identifiers.py  — invented-reality check: env (incl. shell `$NAME`)/SSM/proto/route refs vs declarations
scripts/verify-run.py           — verification runner; sole writer of the verdict log
scripts/verdict-gate.py         — may this unit be marked Done? (plans-index.py status/validate call it)
scripts/codex-exec.py           — codex headless probe + exec; honest `none <reason>` judge lines
scripts/verify_lib.py           — shared table parser, §10 messages, verified JSONL append, levers()
scripts/finish-table.py         — finish-conditions.md writer: standard rows per phase, Revision + Changelog
scripts/lever-candidates.py     — /closeout: lever candidates + failed checks → TO-DO.md, second sighting = another scope; only the project's private TO-DO.md when an evidence home is declared
scripts/verify-prereqs.sh       — setup.sh step 4: Python + codex checks, warns, always exit 0
scripts/clone-behind.py         — one line when this clone is behind origin/main (/verify, /plan)
scripts/review-mode.py          — /review + /verify mode: flag > AI_SKILLS_REVIEW_MODE > default lean
scripts/harness-scorecard/      — harness scorecard: `pull` homelab logs (MBA only), `run` the baseline tables + Δ, effort trial on a fixed follow-up
scripts/tests/                  — stdlib unittest suite for the scripts (CLAUDE.md §6 Test:)
plans/PLANS-INDEX.md            — local plans tracking ai-skills development
plans/<scope>/                  — active scope folders
plans/archive/                  — completed scopes
plans/TO-DO.md                  — accumulated TODOs (v1.1 items, etc.)
CROSS-REPO.md                   — this trio
ARCHITECTURE.md
CLAUDE.md
```

---

