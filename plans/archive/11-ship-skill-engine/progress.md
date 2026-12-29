# Progress: 11 — /ship: scope-tight promotion engine

## Index record

Script-owned (`plans-index.py`); PLANS-INDEX.md is rendered from it.

<!-- plans-index:begin -->
| # | Status | Folder | Description | Created by |
|---|---|---|---|---|
| 11 | ✅ Done (2026-12-29) ⚠ verify failed (advisory, 30 checks across 11.1–11.4) — see per-plan rows | `archive/11-ship-skill-engine/` | Builds /ship: a deterministic Python engine plus a thin skill that takes a list of scopes and a destination level and promotes exactly those scopes' commits level by level, in producer-to-consumer order, proving every deploy by host image tag. It replaces whole-tip promotion with commit-by-commit picks at every boundary and heals history with a -s ours back-merge, stopping on any hotfix the lower level lacks. Works for any project with a ship.toml (WellMed and PMG at launch), prints one line per step, and retires promote-train.py plus the fleet's auto-promote workflow. | Alex |
| 11.1 | ✅ Done (2026-12-29) ⚠ judge: review claude-fallback codex timed out ⚠ verify advisory: 11 blocked — see verdict-gate.py --unit 11.1 | `archive/11-ship-skill-engine/` | Phase 1 — engine (init/plan/run/resume), ship.toml + local.toml, progress.md PR block for /scope + /plan, prod gate token, /ship skill; dry runs reviewed by Alex. | Alex |
| 11.2 | ✅ Done (2026-12-29) ⚠ judge: review claude-lean mode: lean (flag) ⚠ verify advisory: 8 blocked — see wellmed/kalpa-docs/verify-evidence/ai-skills/11-ship-skill-engine/verify-11.2-report.md | `archive/11-ship-skill-engine/` | Phase 2 — live proof: backbone lint-timeout fix to main, a multi-tier Kalpa run, one PMG run; then retire promote-train and flip the /ship N/A rule. | Alex |
| 11.3 | ✅ Done (2026-12-29) ⚠ verify advisory: 5 blocked — see wellmed/kalpa-docs/verify-evidence/ai-skills/11-ship-skill-engine/verify-11.3-report.md | `archive/11-ship-skill-engine/` | Phase 3 — delete the fleet promote workflow, 13 caller stubs, refactor-pause and the draft-promote CI skip, shipped via /ship. | Alex |
| 11.4 | ✅ Done (2026-12-29) ⚠ verify advisory: 6 blocked — see wellmed/kalpa-docs/verify-evidence/ai-skills/11-ship-skill-engine/verify-11.4-report.md | `archive/11-ship-skill-engine/` | Phase 4 — per-package Go test cache in the fleet's shared CI (rolling GOCACHE, saved only on protected-branch pushes), piloted on backbone; runs alongside 11.1, lands before 11.2. | Alex |
<!-- plans-index:end -->

## Operating Contract (pinned — survives compaction; re-read on every resume)
1. Scope↔code mismatch = STOP, investigate in-context, report before proceeding.
2. Re-validate each phase's surface against live code before entering it; raise
   gaps in batched blocks, not per-step.
3. Wrap + commit + check in at every phase boundary; progress updates land more
   frequently than boundaries (compaction defense). This file alone must be
   sufficient for a cold context to resume.
4. Prod (`main`) merges in live runs need Alex's explicit confirm per run — never carried.
5. Alex owns the END STATE (no babysitting; smarter than default CI across repos and envs;
   deterministic logic in code, context judgement in skill rules). Implementation choices are
   Claude + codex's to make — decide, record in the Decisions Log, and do not ask him (2026-12-19).
   Still ask on: prod merges, org/ruleset changes, anything that changes the end state.

## Resume Context
**Scope:** ai-skills/plans/archive/11-ship-skill-engine/scope.md
**Last action:** (2026-12-29) closed out. 11.1–11.4 done and verified (advisory, accepted at the run cap / run 1 per Alex). 11.3 promote run 20261228-193456-b0d5 DONE. 11.5 split to scope 14. Ran without a closeout ledger beyond reconstructed bases, so §3/§4/§10 ledger steps were skipped. 11.1's verdict of record is `artifacts/verify-11.1.jsonl` (run 3 final, Alex 78 A), written before the evidence home was declared, so the gate reads no 11.1 verdict in the evidence home; not re-run.
**Next action:** none here. Residuals: plans/TO-DO.md (§ "/promote after the 11.3 run and verify", "/promote engine — deferred at 11.2 review round 3", "names-resolve flags script inputs"); failed verify checks in the private TO-DO (kalpa-docs verify-evidence/ai-skills/TO-DO.md).
**Open blockers:** none. Closeout test run (2026-12-29, heavy 321b765a): 1417 tests, 2 failures, neither in scope 11 code — `test_packet.py` "Blocked" assertion (scope 13.2 card work landed today, 25b95a6) and `test_verdict_gate_limits` peak memory 162 MB vs a 150 MB ceiling on homelab.
**Key files changed:** scripts/ship.py, scripts/ship_lib.py, scripts/app_lib.py, scripts/driver-merge.py, scripts/ship-handoff.py, promote/SKILL.md; kalpa-docs/ship.toml, pmg-docs/ship.toml; wellmed-infrastructure workflows

---

## Decisions Log
- (2026-12-19) Whole-tip promotion reversed: pick listed scopes' PRs at every boundary, commit by commit (`-x`, no squash), `--whole-tip` optional.
- (2026-12-19) Heal history with `merge -s ours` at each boundary; hotfix guard stops on any higher-level commit missing below.
- (2026-12-19) /ship starts at feature→develop; progress.md PR block is the scope→PR source of truth.
- (2026-12-19) Safe mode default (tiers + deploy verify); fast mode skips CI on patches already green on develop.
- (2026-12-19) Flake signatures rerun ≤2×; real failure stops at tier boundary, no rollback, `resume`.
- (2026-12-19) Output one line per step inline; poller in sibling pane / invisible agent.
- (2026-12-19) Config: `<docs-repo>/ship.toml` + `~/.config/ship/local.toml`; `init` heals drift.
- (2026-12-19) Fleet promote workflow, refactor-pause and draft-skip CI rule deleted (11.3). Padma not driven by /ship.
- (2026-12-19) CEO review (HOLD SCOPE) D26–D48: -m 1 picks from develop at every level; -X ours heal + hotfix containment; no CI skipping; per-package Go cache (11.4); TTY prod gate on intent hash; serving-colour + health deploy proof read just before/after CD; chatwoot wrapped; local runner cut. Report: artifacts/ceo-review-11.md.
- (2026-12-20) Alex 74 A: no --admin on develop — driver-merge approves through the promote App pinned to the judged SHA (68 A superseded; every Kalpa develop requires up-to-date).
- (2026-12-20) Alex 75: Kalpa tiers T0 infrastructure · T1 12 services · T2 backbone · T3 gateway-go · T4 fe hq-fe.
- (2026-12-20) Alex 76 (task 1.6): APPROVED kalpa-docs/ship.toml (cc34bda0) and pmg-docs/ship.toml (914e0c3), both `init --check` 0 drift against the live repos, plus the real dry-run plan `ship.py plan --to main 245` (all PRs landed, tiers ordered, intent cf0a5bbc7ad9).
- (2026-12-20) Alex 77: review outcome accepted at round 8 (last finding r8-01 fixed 3247821); post-r8 commits are checked by /verify run 2's judge, no further review round.
- (2026-12-20) Alex 78 A: verify run 2 (cap STOP, 3 blocks) -> one narrow run 3, then stop whatever it says. Fix lane 11.1-efix: driver-merge update-wait accepts an unrelated new head (pin the update result), workflow_run CD read as deploy n/a (fail closed), content-changing heal deploy test. Driver: fetch docs on the box + evidence bundle (both ship.toml, init --check, plan output). Deferred to 11.2 TO-DO: pmg-integrations workflow-only deploy proof (scope 4.1 allows it; today it fails closed with no deploy host).
- (2026-12-20) /verify 11.1 run 3 (final, closes verify per 78 A): advisory, 2 blocks. Run-2 blocks all cleared (deploy-proof passes; configs match their cited commits). New: updated-head guard compared filenames not content (fixed 3e06f8d, local merge-tree equality); source merges defaulted to squash (fixed e3c5358: /promote and /plan pass --method merge, --driver refuses a missing --method; all 20 repos allow merge commits, no develop requires linear history). Kalpa ship.toml has no [deploy.hosts]/envs -> 11.2 first task (fails closed: no deploy host). Low: r1-29/r1-31 dispositions cite partial fixes (completed bd393b8/fcc2a42) - accepted note. gfix commits are checked by 11.2 review.
- (2026-12-21) 11.2 Task 2.0 done (Alex 79, ran ~/cc/promote-staging-rulesets.sh): org rulesets checks: go (staging) 30076309 + checks: fe (staging) 30076312 (strict), checks: fe (main) strict. hq-fe + infrastructure main have no required checks (neither deploys from main).
- (2026-12-21) Deploy proof fitted to the real fleet (lane 11.2-proof, branch concurrency/11-11.2, 33ab6df..e7473db + d8313ab): host by role per env (app/fe/webhost; hq app in staging, webhost in prod), per-repo flock, tag = sha-<>=7 hex> prefix of the merge sha (backbone tags 8), PM2/systemd services (fe, hq, hq-fe) proven by health JSON .version (the running process reports its commit; rule 5 call), serve_port for no-nginx hq, named upstreams for gateway-go (gateway_http only: the fe host has no grpc_health_probe and both upstreams swap together), migrates = sync|self, init --check flags unconfigured deploy proof. Lock opened read-only: protected_regular refused root O_CREAT on /var/lock (found live).
- (2026-12-21) D65 writer (lane 11.2-complete, wellmed-infrastructure concurrency/11-11.2-complete e6324b1c+7e3e4b0a, local): production-deploy.sh writes /wellmed/<env>/<svc>/DEPLOY_STATE_COMPLETE {tag,sync,epoch} last, fatal on failure; sync = deferred when the summary shows any deferred tenant (the 233 trap), none for no fan-out. Reaches hosts only via infra develop->main.
- (2026-12-21) kalpa-docs ship.toml deploy keys pushed (1f92bcb1); init --check 0 drift. Read-only proof dry run on staging: all 13 deploying services proven by image/version against origin/staging; the 8 migrating ones STOP on the missing completion record (expected until infra promotion).
- (2026-12-22) Infra: #687 (11.4 cache) and #688 (D65 writer; /review SHIP r2 + lean r3/r4 of the hand-back commits) merged to develop by Alex (CI-definition change / infra not in 11.2 finish table, so driver-merge refused both — hand merges). Alex chose a whole-tip infra catch-up (not a narrow pick): #690 develop->main (120 commits) merged cfc91952; readers of infra main checked first (deploy script: D65 record + inert scope-201 /ws, host roles may write the record (IAM simulated); reusable CI: cache opt-in; modules/terraform/SSM not applied on merge).
- (2026-12-22) Backbone lint timeout: 8/8 backbone ci / Lint failures 12-18..21 were golangci 8m timeouts; staging+main now require ci / Lint. Infra #691 raises --timeout to 16m, job cap 20m (CI change: Alex merges, then develop->main).
- TO-DO (11.2): add wellmed-infrastructure to 11.2s finish table so driver-merges verdict gate accepts infra PRs; production-deploy step 7.5 still logs/keys converged on a deferral (only _COMPLETE.sync says deferred) — one-line log fix.
- (2026-12-22) FIRST LIVE RUN DONE (Tasks 2.2 + 2.3 Kalpa, Alex: "you take it as a test"): scope 248.4 = finance #101 (T1) + backbone #1150 (T2).
  Staging run 20261222-084421-3f8b: finance #109 + backbone #1154 merged by the promote App, deploys proven (sha-2c819da; sha-c8adb851 + first DEPLOY_STATE_COMPLETE {tag sha-c8adb851, sync none}); heals #111/#1155 merged.
  Prod run 20261222-135331-2160: Alex's yes on the engine TTY (intent cd6ab9bd96f9); finance #116 + backbone #1159 merged to main, deploys proven (sha-c736e7e; sha-25ce894 + record {tag sha-25ce894c, sync none}); heals #118/#1160 merged (no content).
  Both runs STOP at the staging->develop heal: scope 244 (#1139 staging, hotfix #1143 main) never reached backbone develop (0 GeneralGood files on develop); -X ours would drop 31 edits. Trial pick of #1139 onto develop conflicts in tenant migrations.manifest/registry + blueprint seedpin v21 — 244's owner lands it on develop, then `ship.py resume` both runs. Locks held until then.
- Live-run findings -> 11.2 fix list: (1) App approval needs contents:write (raised, Alex 86); (2) step lines buffer off-TTY — flush per line; (3) transport errors (TLS timeout, connection reset) STOP the run — retry first; (4) backbone etude tests 310-420s vs go test -timeout 7m — flake_signatures added (kalpa-docs a3c1dab5), raise the cap; (5) -m 1 pick of a PR that merged develop into itself can STOP stricter than needed (#101/0d11a99); (6) prod gate opened /dev/tty r+ (not seekable) so it always read headless — fixed fbdd6e3 with a real-pty test; (7) backbone ci.yml never passed go_test_cache (0/207 cached) — backbone #1157; (8) CD builds queue on the 2 self-hosted wellmed-ci runners on the staging host (15 min wait) — trial an org arm64 GitHub-hosted larger runner (Team plan), backbone first via WELLMED_CI_RUNNER, measure vs 19-min unit tests at ~same $300/mo.

- (2026-12-20) Skill name = `/promote` (dir `promote/`), not `/ship`: Claude Code reserves `/ship` as a built-in and refuses to load a custom skill of that name ("Not loaded: a custom /ship", seen on homelab2026). Engine stays `scripts/ship.py`. Implementation call under Operating Contract rule 5.

- (2026-12-20) Alex 64 A: no `--admin` anywhere — a review-only bot identity approves /promote's PRs so GitHub enforces checks and up-to-date (supersedes the self-approval `--admin` rule; closes r4-01/04/05).
- (2026-12-20) Alex 65 A: `production-deploy.sh` writes one atomic completion record (tag + sync + epoch) and fails the deploy if the write fails — wellmed-infrastructure lane; /promote gates on it (closes r4-02).
- (2026-12-20) Driver: 11.1 review cap raised past 3 (convergence 35→14→9); fresh review lineage for the rebuilt engine after round 4 (reviewer's recommendation).
- (2026-12-20) Alex 66 A: 11.1 gets one more review round (r6, `9d972f2..HEAD`, the unreviewed r5 fixes) plus a read-only probe on backbone's real history: one fix landed as three unrelated squash PRs, #1148 develop / #1146 staging / #1147 main. Not SHIP → no round 7; the driver brings Alex an engine-surface assessment.
- (2026-12-20) 11.1 r6: DO NOT SHIP (r6-01 approval not pinned to the judged SHA; r6-02 relative PACKET_OUTBOX); backbone probe correct (landed by containment, heal keeps the fix). All findings since r4 sit in `ship.py sources` + approval.
- (2026-12-20) Alex 67 A: the engine stops merging source PRs into develop; the /promote skill runs the driver-merge CLI per OPEN source PR, then hands develop→staging→main to the engine. End state unchanged (one command, starts at branch→develop). `ship.py sources` deleted.
- (2026-12-20) Alex 68 A: develop merges go through driver-merge as today, incl. its narrow `--admin` (self-review only block). 64 A's no-`--admin` now covers the engine's staging/main merges only. Skill name stays `/promote` (Alex confirmed).
- (2026-12-20) Alex 69: /promote invokes the built-in /ship on red source PRs, then merges with driver-merge; steward SKILL.md generated from ship.toml (11.2 Task 2.3b). /ship floor = Claude Code 2.1.333; MBA 2.1.296, box 2.1.332 — Alex upgrades.
- (2026-12-20) 11.1 r7: DO NOT SHIP — r7-01 the cut reverted driver-merge's reviewed redaction (driver's brief error: 'restore pre-11.1'), r7-02 skill passes the primary checkout as --repo. r6-01/02 clear.
- (2026-12-20) Alex 71 A: fix lane restores redaction + fixes --repo; review of only the fix commits, red-then-green on restored tests; no full round 8.
- (2026-12-20) Alex 72: no auto-mode rule changes. Alex runs prod merges himself in a terminal; /promote hands him the one `ship.py run … --to main` line (engine TTY confirm = prod gate). The GitHub App solves branch protection only, not auto-mode prompts.
- (2026-12-20) /verify 11.1 run 1: advisory, 6 blocks — codex judge found prod gate not re-hashed after the yes, and D65 record checked after the image (both fixed b60c6f0/41cb836); inner-merge fixture + 3-repo critical path added; init STOPped on org ruleset types non_fast_forward/deletion (fixed f3f5df8). Branch pushed to origin (Alex OK) so MBA and box share it.
- (2026-12-20) Alex 74 A (re-opens 68 — its premise 'develop has no up-to-date rule' was wrong: every Kalpa develop + pmg-chatwoot develop is strict): no --admin on develop; driver-merge approves through the promote App pinned to the judged SHA, updates the branch, merges without --admin. 68 A superseded.
- (2026-12-20) Alex 75: Kalpa tiers T0 infrastructure · T1 assistant bpjs cashier catalog consultation finance hq lab pharmacy radiology satu-sehat supply-chain · T2 backbone · T3 gateway-go · T4 fe hq-fe (written to kalpa-docs/ship.toml). Live init gaps → lane 11.1-cfix: per-level cd_workflow (fe), empty go_module_prefix disables tier check, multi-module infra.
- (2026-12-20) 11.4: SHIP at review round 4 (0 findings); branch `concurrency/11-11.4` @ `dd54f67` fetched back to the MBA. `/verify 11.4` waits for 11.1 (finish-conditions.md lives on the 11.1 branch).

- (2026-12-22) After the live run, Alex: drive to the goal, ask only on prod/org/end-state. Three lanes: 11.2-fix2 (da20afb..56a0083): hotfix down-pick — a hotfix the heal would drop is cherry-picked down in its own PR and the heal re-runs, STOP only on conflict (driver call under rule 5: removes the main babysit cause); a conflicting -m 1 pick retried as the PR's own commits; driver-merge transport retries; SSM refusal stops; opt-in workflow-only proof. 11.2-chain (1efc9e8..626f585): red source PR -> built-in /ship; Alex types `/ship <n>` once per red PR because the built-in only starts from typed input; steward file from ship.toml. 11.2-infra (wellmed-infrastructure #694): go test cap 12m; step 7.5 SYNC key and log say deferred. wellmed-infrastructure added to the 11.2 finish table (driver-merge verdict gate).
- (2026-12-22) /promote merges to ai-skills main now: the skill must be on main to register, and the 247 session already drives the engine. Clean live runs: scope 179 (fe #554 #555, fe only), then scope 250 to staging (backbone #1156 #1161, satu-sehat #124, catalog #309) once backbone #1163 (the 247 session's 244 heal) merges and the 247 run finishes.

- (2026-12-23–26) Live runs, all DONE: 179 to staging (run 20261223-200304-0a4f, zero stops; about 1 h lost to the MBA idle-sleeping) and to main (20261224-121010-77e1; fe #554 #555 were already on main through Fajri's hand promote #568/#570, so heal only; Alex: Fajri's repo, his hand promotes are fine); finance #124 to staging (20261225-121628-f9cb, 247 session); wellmed-infrastructure #694 #700 to main (20261226-155159-64ac, 30 min, the first infra run, Alex's TTY yes); 247 across tiers (247 session); one PMG run, done by Alex elsewhere, clean.
- (2026-12-23) Alex: per-level locks — "if one scope is finishing up a merge to main why would another on the same repo not be able to merge in to dev?" Lane 11.2-locks: one lock per (repo, level), held only while writing it; a busy level queues (`wait` line, ship.toml `lock_wait_minutes`, default 180) instead of STOP. ai-skills #51.
- (2026-12-24) ai-skills #52: run/resume hold `caffeinate -is -w <pid>` on macOS (subprocess timeouts use a clock that stops in sleep); a partial landing whose files an unlisted develop PR touched first names that PR ("needs #123 … add its scope"; satu-sehat #124 needed scope 246); the prerequisite lookup no longer passes a pathspec to `git log --first-parent`, which hid PR merges TREESAME to their feature side. The 247 session fixed false partial landings from shared lockfile lines and files the target lacks (4531d75).
- (2026-12-26) Task 2.4 cleanup: promote-train retired; /scope makes /promote YES for a deployable scope and drops the /ship-always-N/A rule; /concurrency §8 and README name /promote; global CLAUDE.md lines (dev-workbench #10); the waterfall memory points at /promote. 250 and 246 are being trialled by Alex in another pane.
- (2026-12-29) 11.3 promote run 20261228-193456-b0d5 DONE 16:15 (main proven on every repo, Padma follow-up ran). 11.5 /hotfix split to its own scope 14 (14.1) so scope 11 can close with the engine proven (Alex). ai-skills #77: prod yes asked first and kept in the journal across resumes, desktop notification on STOP/DONE, update waits keyed by head SHA.

---

## Progress Log

| Date | Skill/Action | Status | Notes |
|------|--------------|--------|-------|
| 2026-12-20 | /concurrency | In progress | 11.1 (opus, homelab2026/int, herdr worktree concurrency/11-11.1) + 11.4 (sonnet, homelab2026/int, slot a4 concurrency/11-11.4) dispatched; box workspace "11 run", tab "11 lanes" |
| 2026-12-19 | /plan-ceo-review | Done | HOLD SCOPE; 23 decisions; outside voice codex gpt-6.1-sol completed |
| 2026-12-19 | /scope | Done | Scope created — engine + skill (11.1), live proof (11.2), retire fleet promote workflow (11.3) |

---

## Human Steps

| Step | Status | Notes |
|------|--------|-------|
| Review `ship init` output for Kalpa + PMG and the dry-run plans | [x] Done 2026-12-20 (Alex 76) | 11.1 exit |
| Confirm each live prod run | [ ] Pending | 11.2 |
| Create the review-only bot identity (GitHub machine user or App) with approve rights on wellmed repos + PMG; token into each machine's keychain | [x] Done 2026-12-20 | GitHub App `kalpa-promote-reviewer` (id 6308190, public, PR write + contents read); installed Kalpa-Health (195115876) + Padma-Medical-Group (195116353), all repos; key: MBA keychain `promote-github-app` (hex on read), homelab `~/.config/promote/app.pem` 600. Approval-counts check rides 11.2's first live PR; fallback = contents write |

---

## Plans

| # | Plan File | Phase | Status | Notes |
|---|-----------|-------|--------|-------|
| 11.1 | 11.1-ship-skill-engine-PLAN.md | Phase 1 — Engine, config, skill | ✅ Done (2026-12-29) | |
| 11.2 | 11.2-ship-skill-engine-PLAN.md | Phase 2 — Live proof | ✅ Done (2026-12-29) | |
| 11.3 | 11.3-ship-skill-engine-PLAN.md | Phase 3 — Retire fleet promote workflow | ✅ Done (2026-12-29) | |
| 11.4 | 11.4-ship-skill-engine-PLAN.md | Phase 4 — Per-package Go test cache | ✅ Done (2026-12-29) | alongside 11.1; before 11.2 |
| 11.5 | moved | Phase 5 — Hotfix skill | Moved | split to scope 14 as 14.1 (2026-12-29, Alex) |

---

## Artifacts
- verify 11.2 run 11.2-20261228T031948-0bb1 (codex judge, full mode): ADVISORY, would block (8). Stopped at run 1 and accepted (Alex, 2026-12-28: "i take your recommendations"). No range isolates 11.2: it merged to main alongside scope 12 and #54, so `p2-no-overbuild` and `p2-scope-deliverables` judged other PRs. names-resolve flags script knobs (TO-DO). `p2-rejections-justified` and `up-to-date-rule` are inconclusive on evidence the judge can't reach. Report: wellmed/kalpa-docs/verify-evidence/ai-skills/11-ship-skill-engine/verify-11.2-report.md (private home); summary: artifacts/verify-11.2-summary.jsonl.
- verify 11.4 run 11.4-20261228T032020-8ed4 (codex judge): ADVISORY, would block (6). `go-cache-push-only-save` and `p4-no-overbuild` pass. `go-cache-warm-hit` and `p4-scope-deliverables` are inconclusive with no CI-log proof of cache hits per level (open evidence item). The 3 SHA-outside-range blocks come from the local infra checkout sitting on another session's branch. Report: same private home, verify-11.4-report.md.
- verify 11.3 run 11.3-20261228T032009-48f9 (codex judge, full mode): ADVISORY, would block (5). Accepted at run 1 like 11.2/11.4 (Alex standing "i take your recommendations"). Real finding: nightly back-merge containment differs from the engine's on a reverted hotfix (TO-DO, rides the next real infra promote). The 11.3 rollout took two runs, not one, and redeployed fe and HQ to prod (TO-DO). Stale testing-architecture 5.2.5 fixed (kalpa-docs fca73e64). 3 SHA-outside-range blocks: the local infra checkout sits on another session's branch. no-standing-promote-prs passes on a 09:00Z snapshot. Report: same private home, verify-11.3-report.md.
- artifacts/review-11.1-r1.md — 11.1 codex review round 1
- artifacts/review-11.1-r2.md — 11.1 codex review round 2 (b59c595..acbf067): DO NOT SHIP, 6 blocking, 8 [CASCADE] — loop stopped for reframe
- artifacts/review-11.1-r3.md — 11.1 codex review round 3 (b59c595..0c132c0): DO NOT SHIP at the round cap, 6 blocking + 3 should-fix; [CONVERGENCE] ship.py + ship_lib.py; reframe (review-only promotion identity, drop --admin) accepted by the judge but overturns D40, so it's Alex's call
- artifacts/review-11.1-r5.md — 11.1 codex review round 5 (fa3a0ce..9d972f2, xhigh): DO NOT SHIP, 2 blocking + 3 should-fix; [CONVERGENCE] ship.py 3 rounds running, 4× [CASCADE] on the a723c09 source-merge fix; stuck packet pk-rv-11-1-11-1-r5-stuck — loop stopped for Alex
- artifacts/review-11.1-r6.md — 11.1 codex review round 6, the last allowed (9d972f2..7e26b10, high): DO NOT SHIP, 2 blocking (r6-01 approval not pinned to the judged SHA, reopens r5-01; r6-02 relative PACKET_OUTBOX lands in the disposable worktree, reopens r5-02); r5-03/04/05 clear; [CASCADE]×2 on e927bbc, [CHAIN] r4-05→r5-01→r6-01; stuck packet pk-rv-11-1-11-1-r6-stuck — loop ends at the cap, Alex's call
- artifacts/review-11.1-r7.md — 11.1 codex review round 7 (7e26b10..993497c, xhigh): DO NOT SHIP, 1 blocking + 1 should-fix — r7-01 driver-merge.py:147 credential exposure back (raw stderr + origin URL; redaction tests deleted; reopens r3-01, [CHAIN] r1-19→r2-06→r3-01→r7-01), r7-02 promote/SKILL.md:82 passes the primary checkout to driver-merge, whose run_gate wants the PR head (reopens r4-08); r6-01/r6-02 clear; [CASCADE]×2 on e31d923; stuck packet pk-rv-11-1-11-1-r7-stuck — undisposed, Alex's call
- artifacts/review-11.1-r8.md — 11.1 codex review round 8, narrow r7-fix re-review (0095b40..7d8634d, medium, --continues 11.1-r7): DO NOT SHIP, 0 blocking + 1 should-fix — r8-01 promote/SKILL.md:107 `<primary>` is the raw ship.toml path (relative, pre-machine-override), so `git -C <primary>` and `PACKET_OUTBOX=<primary>/…` can resolve wrong; fix = resolve via ship.load_config (reopens r6-02, [CHAIN] r5-02→r6-02→r8-01, [CASCADE] on 1c37e8e); r7-01/r7-02 clear; disposed: r8-01 fixed 3247821; review outcome accepted by Alex (77)
