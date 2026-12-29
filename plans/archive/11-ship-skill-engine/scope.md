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
| wellmed-backbone | first live payload + cache pilot | develop | develop | 828f7d03 | YES (11.2, 11.4) | deployable change shipped as /ship's first run; first repo on the Go cache |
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

- `scripts/ship.py` + `ship_lib.py` + `rules_lib.py` (D50), subcommands:
  - `init` — writes or heals `<docs-repo>/ship.toml` from the live repos (branch ladder, which
    levels have CI, deploy-verify method, gh account, flake signatures, tiers); on later runs
    reports drift between the config and the repos and heals it.
  - `plan` — dry run: resolves PRs from each scope's progress.md PR block, builds the dependency
    tiers, computes the picks per repo per boundary, runs every guard, prints what would happen.
  - `run` — executes; appends one event per step to a run journal; prints one line per step:
    `<env> <repo> #<pr> <step> ✓|✗` where step ∈ ci / merge / cd / deploy / pick / backmerge.
  - `resume <run>` — re-enters at the failed step.
- No local test runner (CEO review D28). A level with no CI must say so in `ship.toml`
  (`ci = "none"`); `/ship` then proceeds on patches already green on develop, else STOPs.
- Gating checks per level are listed explicitly in `ship.toml` (staging's included — the org
  ruleset requires none there); `/ship` waits on those only — informational checks never block;
  `init` drift-heal never removes a gate or a tier (D43).
- Every step is idempotent and resumable (D33): commits already on the target (patch-id) are
  skipped, not re-picked into empty cherry-picks; an open / merged / healed PR is detected, not
  redone; a tip that moved between plan and run voids the plan and its prod token; a gh-account
  preflight per repo (ak-devmode / ak-padma); every push has a timeout and STOPs with a hint
  (a hung 1Password agent stalls SSH pushes silently).
- One lock per project per run, covering every branch the run mutates, with owner, host and
  expiry, taken in a fixed order, tips re-checked before each mutation; visible from every machine
  (a git ref); `resume` runs on the owning host (D32, D43, outside voice).
- **One mechanism per level (D38/D46):** at every boundary the engine does the same thing —
  pick from **develop's** PR merge commits onto the level, PR, gating CI on that exact tree,
  merge, deploy proof, heal. Main's picks come from develop, never traced through staging, so
  staging's direct PRs and old whole-tip content never matter. A pick that needs staging-only
  content conflicts or fails main's CI and STOPs, naming the cause. Prod can still hold a
  combination never run on staging — unavoidable with tight picks; CI on main's exact tree is
  the guard.
- **Pick unit (D36):** one `cherry-pick -m 1 -x` per develop PR merge commit — the PR's net change,
  whatever merges it contains. The commit message lists the PR's original commit subjects; full
  history stays on develop.
- **Heal (D37):** a real `git merge -X ours <higher>` into the lower level, so hotfixes flow down
  and only conflicting hunks resolve to the lower side; then a containment check that every
  hotfix change survived (landed_lib rule 3) — STOP only if one was dropped. Promotion and PR merge
  commits are excluded from the guard. The fleet nightly backmerge uses the same rule and skips
  while a `/ship` lock is held.
- **Deploy proof (D45):** identify the colour actually serving traffic (nginx upstream), require
  its image tag to be the merge commit's and a health check to pass — the first running
  container proves nothing mid-swap or after a silent rollback. Read the serving state
  immediately before the merge that triggers CD and again after CD — never at plan time, since
  other deploys can move it (twice) while the run is underway; a baseline that moved since plan
  time is printed as its own line.
- **Deploy expected? (D41):** read each repo's CD path filters; a change CD ignores is reported
  `deploy n/a`, not waited on.
- **Prod confirm (D42):** the engine asks Alex on its own pane's TTY; the plan hash covers intent
  (scopes, PRs, repos, migrations), not branch tips.
- **Develop merges (D43):** feature→develop goes through `driver-merge.py`'s gates (review verdict,
  CI-definition edits handed to Alex).
- **Prerequisite closure (D43, outside voice):** before an executable plan — a picked PR that needs
  an earlier unlisted PR (same repo: trial pick on a scratch branch; cross-repo: go.mod requires of
  kalpa-health modules missing on the target) STOPs and names the scope to add.
- **PR block fallback (D43):** an in-flight scope without a block → find its PRs, Alex confirms,
  block written; cells published at level boundaries only.
- Poller runs in a herdr pane only (D43).
- **Eng review (D50–D52):**
  - Files follow the repo convention: `scripts/ship.py` (CLI), `scripts/ship_lib.py` (git / gh /
    host adapters, PR block), `scripts/rules_lib.py` (ruleset reader extracted from
    `driver-merge.py`), `scripts/tests/test_ship.py`.
  - Engine is a **reconcile loop** — observe (git refs, PRs, serving colour) → decide one next
    action → act — the `footprint-promote.sh` shape. Idempotency and `resume` are structural; the
    journal is a log, not state.
  - Tiers declared in `ship.toml`, validated against go.mod; disagreement fails the plan.
    Gating checks in `ship.toml` are never fewer than the rulesets require; report checks
    (e.g. fe Mutation) never gate.
  - One module owns the PR-block format; `/plan` writes through `ship.py prblock`.
  - Pick = `cherry-pick -m 1 -x --no-commit` + a composed message listing the PR's commit
    subjects; already-landed = `landed_lib.arrival(M^1, M, target)`.
  - Hotfix containment = `arrival` over each higher-only non-merge commit, excluding our `-x` picks.
  - Go cache: key OS + Go version + go.sum + sha, restore by prefix, save step `if: push` only;
    measure per-push upload time on backbone (runners are GitHub-hosted; default branch `main`).
  - Deploy proof reads the host's nginx upstream (production-deploy.sh's swap target) + gRPC
    health; `DEPLOY_STATE_*` in SSM is a cross-check only.
  - ~~Lock in the docs repo~~ → superseded by D59 below.
- **Eng review, outside-voice round (D53–D60):**
  - Already-landed (D53): `-x` provenance first; else **every** edit of the PR present at the
    target tip; a partial match STOPs. Never `arrival()`'s majority rule for skipping a pick.
  - Hotfix preservation (D54): each hotfix's edits checked against the heal's **result tree**
    (strict, via `landed_lib._undone`, exposed as a public helper) — not `arrival()`, which sees an
    ancestor and proves nothing.
  - Convergence (D55): a run is done only when every downward edge is healed top-down
    (main→staging, then staging→develop) and each content-changing heal's CD deploy is proven —
    the reconcile loop's goal state.
  - Base freshness (D56): staging and main rulesets require branches up to date before merge;
    `/ship` updates its PR branch and re-waits on CI automatically. Closes the window between the
    last check and GitHub's merge for humans too.
  - Cache writers (D57): CI caller stubs also run on push to staging and main; 11.4 no longer
    gates 11.2; 11.4's exit is a proven cache hit at every level.
  - Deploy proof (D58): observe under the deploy's shared nginx-edit flock; the upstream file is
    loaded (nginx worker start later than the file's mtime); health + image tag of the container
    behind that port, for every upstream (gateway: HTTP and gRPC); `DEPLOY_STATE` SYNC = ok for
    migrating services. TO-DO: build-SHA interceptor in go-sdk for listener-level identity.
  - Lock (D59): parentless lock commits (any update is non-fast-forward, so creation is
    exclusive); release with the expected OID; takeover only by `ship.py unlock --force` in v1;
    the lock ref lives in **each repo the run touches**, taken in alphabetical order, so the
    nightly backmerge reads it with its own repo token.
  - Tests (D60): real-git cases for partial / reverted / post-heal matches and merge-resolution-
    only hotfixes; crash after an action but before it is recorded; competing lock owners; a
    moved PR base. Live proofs before the first prod run: cache visibility (11.4) and serving
    routing on staging (11.2).
- `--admin` only where Alex self-approves: review missing, every gating check green. CI is never
  skipped: every novel tree (picks, heals) runs its gating checks (D40).
- Branch-protection / ruleset reading moves out of `driver-merge.py` into a shared lib both use (D34).
- pmg-chatwoot: `/ship` calls `promote-chatwoot.sh` and reports its lines; chatwoot keeps its
  own rules (whole tip, CI required for admins, cron-window prod deploys) (D27).
- Absorb `promote-train.py`'s deploy proof (host `sha-` tag changes, blue/green container) and
  reuse `landed_lib.py` rules 1–2.
- `/ship` skill: setup (resolve, plan, prod confirm), launch, report. Printer inline; the poller
  runs in a sibling herdr pane or an invisible subagent — never per-poll reports in the main pane.
- `/scope` + `/plan` tweak: a script-owned **PR block** in progress.md — one row per PR, a
  status cell per level (develop / staging / main). `/plan` adds rows as it opens PRs; `/ship`
  updates cells.
- `prod-merge-gate`: the engine refuses a main merge unless handed the confirm token the skill
  minted for exactly this plan (hash of the plan) — the gate `/plan` already cites but nobody built.

### 4.2 Phase 2 — Live proof

- `ship init` for Kalpa and PMG; Alex reviews both configs.
- First live run: a small deployable backbone change from a ready scope, develop → staging →
  main, safe mode (D41 — the lint timeout lives in infra CI and triggers no CD).
- A multi-repo Kalpa run (≥2 tiers) and one PMG run.
- After proof: delete `promote-train.py` (+ test); flip `/scope`'s "/ship always N/A" rule;
  replace "I don't use /ship" in global CLAUDE.md (dev-workbench); `setup.sh` so `/ship` takes the
  bare name (gstack's stays `gstack-ship`); retract the whole-tip memory pointers.

### 4.3 Phase 3 — Retire the fleet promote workflow

- Delete the 13 caller stubs first, then `_reusable-promote.yml`, `templates/workflows/promote.yml`,
  `operations/refactor-pause.sh` + `REFACTOR-PAUSE.md`, and the draft-promote-PR skip conditions
  in `_reusable-ci.yml`; fix every doc that cites them.
- Ship it with `/ship` (dogfood: 14 repos, one run).

### 4.4 Phase 4 (11.4) — Per-package Go test cache (runs alongside 11.1; does not gate 11.2)

CEO review D39/D48. Test-once at package grain, which survives per-level picks (whole-tree hashes
never repeat across staging and main):
- Go's own cache decides validity from package sources, dependencies, toolchain, flags and the env
  vars a test reads; Go 1.26 caches `-coverprofile -covermode=atomic` runs (verified locally).
- Today `setup-go cache: true` keys GOCACHE on `go.sum` and saves once per key, so results from
  later runs never persist. Replace with a rolling `actions/cache` key (per commit, restore by
  prefix), **saved only by push runs on develop / staging / main**.
- Unforgeable by GitHub cache scoping (D30): a PR run reads its base branch's scope and writes
  only its own. DB-gated tests rerun by themselves (their DSN changes per run).
- Eng review must settle: `-count=1` for packages depending on state Go can't see; golangci-lint's
  own cache; Nuxt repos later.
- In `wellmed-infrastructure/.github/workflows/_reusable-ci.yml`; opt-in per repo (D31), proven on
  backbone first. Benefits every PR in the fleet; `/ship` needs no logic for it.
- Caller stubs (template + `bootstrap-repo-update.sh`) add push CI on staging and main, the
  cache writers for those scopes (D57). Does not gate 11.2; exit = a proven hit at every level.

### 4.5 Phase 5 (11.5) — Hotfix skill (after 11.2)

Alex, 2026-12-27/28. Fixes opened straight against staging or main are a main cause of branch
drift, which was the most common reason promotion runs stopped. The team can't be required to use
`/promote`, so the hotfix path has to be as fast as a direct PR and leave the branches in step.

- A separate skill, `/hotfix`, on this engine's code. It accepts a fix at **staging or main**.
- It tests once, on the exact commit that lands, then merges and proves the deploy.
- **Stamp back at once, same commit:** main → staging → develop, or staging → develop. A staging
  fix reaches production only through a normal promotion.
- A stamp-back conflict goes to an agent; it does not undo the live fix.
- **Limits:** one service, no database change. Anything larger goes through `/promote`.
- **Footprints: land on the trunks, then footprint by hand** (Alex, 2026-12-28). A hotfix a
  footprint customer needs goes to our trunks first, then a person with the operator login deploys
  it to that footprint straight away. The skill prepares the exact by-hand step and never runs it.
  A hotfix no footprint is waiting for rides the existing overnight job. The footprint list is
  config in the private `ship.toml`.
- **No approvals, production included** (Alex, 2026-12-28: "slowing that down with approvals ruins
  the speed element which is the key. its a risk and we know it is"). The
  person starting it is the go-ahead, and the required checks on the exact commit are the only gate.
  This is an
  exception to Operating Contract 4 for `/hotfix` only; `/promote` still needs its yes. Alex is told
  afterwards, never asked first.
- **Senior developers only** (Alex, 2026-12-28), in the Kalpa environments: the GitHub team is named
  in the private `ship.toml`, and the skill checks membership before doing anything. The release
  branch rules already let that team merge its own PR without a review, so the merge runs under the
  person's own GitHub login. It never uses the promote App's approval, which would let anyone
  through. That same bypass also covers red checks, so the skill must refuse red or missing checks
  itself; GitHub will not.

Open design points are in the plan, Task 5.1. Proposed finish conditions wait in
`artifacts/finish-rows-p5.jsonl`: adding them now would bump the approved table's revision and
invalidate verdicts while 11.2–11.4 are being verified.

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
             per repo:  cherry-pick -m 1 -x per PR merge commit --> promote/<run> branch
                        --> PR to next level
                        CI:  gating checks from ship.toml, every novel tree, never skipped;
                             per-package Go cache makes unchanged packages instant (11.4)
                        known flake => rerun <=2; real failure => STOP at tier boundary
                        merge --> CD (if paths deploy) --> serving colour's tag + health
                        heal: merge -X ours <next> into <prev> (PR) + hotfix containment check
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
- Local test runs of any kind, including as a fast-mode pre-run (CEO review D28, D29: a local
  pass must never stand in for CI).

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
  **every** boundary, always from develop's PR merge commits (D36, D38/D46). `--whole-tip`
  remains an option.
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
- **PMG**: repos are independent (no tiers); `ship.toml` written by hand; pmg-integrations deploys
  by `git reset` on a self-hosted runner, so its proof is that deploy run (D43).
- **Fleet promote workflow deleted**, with refactor-pause and the draft-skip CI rule.
- **CEO review 2026-12-19 (HOLD SCOPE):** test-once = tree-hash cache in shared CI, CI-only
  writable, tree-pure jobs only, opt-in per repo (D26, D30, D31); chatwoot wrapped (D27); local
  runner cut (D28) and local pre-run skipped (D29); cross-machine run lock (D32); idempotency
  list (D33); ruleset reader extracted from driver-merge (D34); wait on gating checks only.
  Second round on verified backbone history: `-m 1` picks (D36); `-X ours` heal + hotfix
  containment (D37); cache deferred (D39); no CI skipping anywhere (D40); deployable first payload
  + CD-path awareness (D41); TTY prod confirm on intent hash (D42); repairs batch (D43); active
  colour + health deploy proof (D45); one mechanism per level, picks always from develop
  (D38/D46); test-once = per-package Go cache in shared CI (D39/D48), replacing the whole-tree
  cache. Supersedes the earlier "each commit individually",
  "`-s ours` heal" and fast-mode "skip CI with --admin" decisions above.
