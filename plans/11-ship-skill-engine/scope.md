# 11 — /ship: scope-tight promotion engine

**Project:** ai-skills  **Branch:** feature/ship-skill  **Date:** 2026-12-19
**Created by:** Alex
**Scope folder:** ai-skills/plans/11-ship-skill-engine/
**Source repo(s):** `~/Projects/ai-skills`, `~/Projects/wellmed/wellmed-infrastructure`, `~/Projects/wellmed/wellmed-backbone`, the 13 WellMed repos carrying a `promote.yml` caller stub, `~/Projects/wellmed/kalpa-docs`, `~/Projects/pmg/pmg-docs`, `~/Projects/dev-workbench`
**Primary repo (worktree):** ai-skills @ `feature/ship-skill` (11.1); 11.2/11.3 are multi-repo
**Backlog:** none

## 1. Context

Alex spent days babysitting PRs through develop → staging → main across 12+ repos. Whole-tip
promotion (the 11-20 ruling) shipped parked work with unshipped cross-repo dependencies and broke
staging more than once; per-scope cherry-picks (the earlier alternative) forked history. `/ship`
takes a list of scopes and a destination, promotes exactly those scopes' commits level by level
in dependency order, heals history at every boundary, proves every deploy, and prints one line per
step. It works for any project with a config file — WellMed and PMG at launch.

## 2. Repo Graph

ai-skills is a standalone leaf (its `CROSS-REPO.md` declares no graph). The repos below are
touched by this scope's later phases, not by a contract.

| Repo | Role | Trunk | Current Branch | HEAD SHA | In Scope? | Notes |
|---|---|---|---|---|---|---|
| ai-skills | primary | main | feature/ship-skill | c4dc5cf | YES | engine, skill, /scope + /plan tweaks (11.1) |
| wellmed-infrastructure | fleet workflows | develop | feature/215-padma-vpn-connector | d832c914 | YES (11.3) | delete promote workflow, draft-skip CI rule, refactor-pause |
| wellmed-backbone | first live payload | develop | develop | 828f7d03 | YES (11.2) | lint-timeout fix shipped as /ship's first run |
| 13 × wellmed-* with `promote.yml` | caller stubs | develop | — | — | YES (11.3) | assistant, backbone, bpjs, cashier, catalog, consultation, finance, gateway-go, lab, pharmacy, radiology, satu-sehat, supply-chain |
| kalpa-docs | config home (Kalpa) | main | main | 3acfa7d0 | YES | `ship.toml` |
| pmg-docs | config home (PMG) | main | main | dcdb524 | YES | `ship.toml` |
| dev-workbench | global CLAUDE.md | main | — | — | YES (11.2) | drop "I don't use /ship" |

**Drift flagged:** wellmed-infrastructure checkout sits on `feature/215-padma-vpn-connector`, not
develop. kalpa-docs main checkout has 8 dirty paths (another session) — `git add` explicit paths only.
**Snapshot taken:** 2026-12-19

## 3. ADR Alignment

No ADRs in ai-skills. The WellMed ADRs cover code architecture, not the release process; the
waterfall rulings live in memory and are superseded here (§9).

## 4. Phases

### 4.1 Phase 1 — Engine, config, skill (ai-skills)

- `scripts/ship.py` (+ `ship_lib/` if it outgrows one file), subcommands:
  - `init` — writes or heals `<docs-repo>/ship.toml` from the live repos (branch ladder, which
    levels have CI, deploy-verify method, gh account, flake signatures, tiers); on later runs
    reports drift between the config and the repos and heals it.
  - `plan` — dry run: resolves PRs from each scope's progress.md PR block, builds the dependency
    tiers, computes the picks per repo per boundary, runs every guard, prints what would happen.
  - `run` — executes; appends one event per step to a run journal; prints one line per step:
    `<env> <repo> #<pr> <step> ✓|✗` where step ∈ ci / merge / cd / deploy / pick / backmerge.
  - `resume <run>` — re-enters at the failed step.
- Local config `~/.config/ship/local.toml`: machine-specific settings (test runner host —
  homelab2026 for Alex). ai-skills ships no machine names.
- Absorb `promote-train.py`'s deploy proof (host `sha-` tag changes, blue/green container) and
  reuse `driver-merge.py`'s `--admin` eligibility model and `landed_lib.py` rules 1–2.
- `/ship` skill: setup (resolve, plan, prod confirm), launch, report. Printer inline; the poller
  runs in a sibling herdr pane or an invisible subagent — never per-poll reports in the main pane.
- `/scope` + `/plan` tweak: a script-owned **PR block** in progress.md — one row per PR, a
  status cell per level (develop / staging / main). `/plan` adds rows as it opens PRs; `/ship`
  updates cells.
- `prod-merge-gate`: the engine refuses a main merge unless handed the confirm token the skill
  minted for exactly this plan (hash of the plan) — the gate `/plan` already cites but nobody built.

### 4.2 Phase 2 — Live proof

- `ship init` for Kalpa and PMG; Alex reviews both configs.
- First live run: the backbone lint-timeout fix, develop → staging → main, safe mode.
- A multi-repo Kalpa run (≥2 tiers) and one PMG run.
- After proof: delete `promote-train.py` (+ test); flip `/scope`'s "/ship always N/A" rule;
  replace "I don't use /ship" in global CLAUDE.md (dev-workbench); `setup.sh` so `/ship` takes the
  bare name (gstack's stays `gstack-ship`); retract the whole-tip memory pointers.

### 4.3 Phase 3 — Retire the fleet promote workflow

- Delete `_reusable-promote.yml`, `templates/workflows/promote.yml`, the 13 caller stubs,
  `operations/refactor-pause.sh` + `REFACTOR-PAUSE.md`, and the draft-promote-PR skip conditions
  in `_reusable-ci.yml`; fix every doc that cites them.
- Ship it with `/ship` (dogfood: 14 repos, one run).

## 5. Architecture

```
 /ship <scope>... --to <level> [--fast] [--whole-tip]          (Claude, main pane)
   |
   +-- ship.py plan ----> progress.md PR blocks --> PR list per repo
   |                      ship.toml + local.toml --> ladder, CI levels, verify, tiers
   |                      guards: hotfix (landed_lib 1-2), branch lock, repo lock
   |                      prints plan; prod in path => batch confirm => token(plan hash)
   |
   +-- ship.py run  (sibling herdr pane / invisible agent = the poller)
         for each boundary (develop -> staging -> main):
           for each tier (safe: sequential + deploy verify; fast: all at once):
             per repo:  pick PR commits (-x, each commit) --> promote/<run> branch
                        --no-ff merge per PR --> PR to next level
                        CI?  tree seen green / back-merge / fast+same patches => --admin skip
                             novel tree => GitHub CI, or local runner if level has none
                        known flake => rerun <=2; real failure => STOP at tier boundary
                        merge --> CD --> host sha- tag changed?  => line printed
                        heal: merge -s ours <next> into <prev> (PR, --admin, tree unchanged)
         journal: every event; `resume <run>` re-enters at the failed step
   |
   +-- main pane prints ONE line per event:  staging backbone #1137 deploy ✓
```

## 6. What Already Exists

- `ai-skills/scripts/promote-train.py` (196 lines + tests) — develop→staging per repo, waits
  checks (one rerun), merges, waits CD, proves the host tag. Absorbed, then deleted (11.2).
- `ai-skills/scripts/driver-merge.py` — `--admin` eligibility from modelled branch protection;
  "checks vacuous when empty" rule.
- `ai-skills/scripts/landed_lib.py` — ancestry / patch-id landing rules (the hotfix guard).
- `wellmed-infrastructure/.github/workflows/_reusable-promote.yml` + 13 caller stubs — standing
  whole-tip draft PRs on every push. Deleted (11.3).
- `wellmed-infrastructure/operations/footprint-promote.sh` — Padma follows Kalpa (staging →
  staging, main → prod) on its own; `--now` for emergencies. **Not driven by /ship.**
- `wellmed-backbone/internal/db/migration/tenant/migration.go` — records migrations by name, so
  out-of-order arrival after a pick still runs.

## 7. Table Identity Map

No DB write/DDL surface — Step 4.5 N/A.

## 8. Inherited TO-DOs

No TO-DO matches for this scope's repos/paths — harvest N/A.

## 9. NOT in Scope

- Driving Padma promotion (footprint automations already do it).
- Rolling back deployed tiers (producer-first deploys are compatible; stop + resume instead).
- A pause flag — the destination argument is the control; git-level branch locks are honoured.
- Cleaning up a hotfix found by the guard — the command stops; the skill diagnoses, Alex goes manual.
- Squash merging anywhere.

## 10. Skill Sequence

### 10.1 Plan Reviews

| # | Skill | Apply? | When | Notes |
|---|-------|--------|------|-------|
| 1 | /plan-ceo-review | **YES** | 1st | Challenge the pick-at-every-boundary premise and the PR-block tweak |
| 2 | /plan-eng-review | **YES** | 2nd | Git mechanics (pick ranges, `-s ours` guard), test-once rules, printer/poller split |
| 3 | /plan-design-review | N/A | — | No UI |
| 4 | /plan-devex-review | OPTIONAL | 2nd | CLI flags + one-line output are the whole DX |

### 10.2 Implementation Support

N/A x4 — not a bug fix; no UI design.

### 10.3 Review & QA

| # | Skill | Apply? | When | Notes |
|---|-------|--------|------|-------|
| 9 | /review | **YES** | each phase | |
| 10 | /health | OPTIONAL | 11.1 | |
| 12 | /qa-only | **YES** | 11.1 | pytest on fixture repos (pick, conflict, hotfix guard, back-merge) |
| 14 | /devex-review | OPTIONAL | 11.2 | |

N/A x3 (/qa, /browse, /setup-browser-cookies) — no UI.

### 10.4 Ship & Post-ship

| # | Skill | Apply? | When | Notes |
|---|-------|--------|------|-------|
| 16 | /ship | N/A | — | Being built here; 11.2 is its first use |
| 17 | /document-release | **YES** | 11.2 | README, global CLAUDE.md, /scope rule, memory |
| 18 | /retro | OPTIONAL | end | |

## 11. Key Decisions Captured

- **Whole-tip ruling reversed** (Alex 2026-12-19). Default: pick the listed scopes' PRs at
  **every** boundary (develop→staging and staging→main), each commit individually with `-x`, never
  squashed, wrapped in one `--no-ff` merge per PR. `--whole-tip` remains an option.
- **History is healed at every boundary**: `git merge -s ours <higher>` into the lower level, via
  PR, `--admin`, CI skipped (tree unchanged).
- **Hotfix guard**: before a heal, every commit on the higher level must be in the lower level
  (ancestry or patch-id). Anything else → STOP and flag; manual from there.
- **`/ship` starts at the feature branch → develop merge** (the PRs progress.md names).
- **Input**: a list of scopes + a destination level. No tenant flag — Padma follows Kalpa on its own.
- **Scope → PRs**: progress.md is the source of truth, via a new script-owned PR block that
  `/scope` and `/plan` establish and `/ship` updates.
- **Safe mode default**: producer→consumer tiers with deploy verify between. **Fast mode**: all
  at once; a picked tree whose patches already passed CI on develop skips CI with `--admin`
  (accepted risk).
- **Flakes**: config lists flake signatures per repo (first: backbone "Lint timeout, 0 issues");
  a match reruns ≤2×. Real failure stops at the tier boundary; no rollback; `resume`.
- **Prod gate**: one batch confirm per run naming repo / PR / what deploys / migrations; the token
  binds to the plan hash; never carries to another run.
- **Output**: one line per step inline; polling lives in a sibling pane or invisible agent.
- **Config**: project file in each docs repo (`ship.toml`), machine file in
  `~/.config/ship/local.toml` (homelab2026 as Alex's test runner). `init` heals drift.
- **PMG**: repos are independent (no tiers); deploy verify ~like Kalpa, discovered by `init`.
- **Fleet promote workflow deleted**, with refactor-pause and the draft-skip CI rule.
