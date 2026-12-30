---
name: promote
version: 0.10.0
description: |
  Promote exactly a list of scopes' PRs develop -> staging -> main across a project's repos,
  heal the ladder back down, and prove every deploy on the serving colour. The engine
  (`scripts/ship.py`) does all of it; this skill sets it up, launches it in a visible herdr
  pane, relays its one-line events, and diagnoses any STOP. Named promote because Claude Code
  reserves /ship as a built-in.

  Use when asked to "promote scope 11", "ship these scopes to staging", "promote to prod",
  "/promote", "resume the promotion", or "set up ship.toml". Not for feature -> develop
  merges on their own (driver-merge) or a single hotfix. Only on Alex's own words that name the
  target: no agent starts it by itself.
allowed-tools:
  - Bash
  - Read
  - Grep
---

# /promote — scope promotion through the ship engine

Every turn ends as `/plan` §6.12 says, after the `DONE` or `STOP` line.

## 1. What the engine owns

**No agent starts `/promote` by itself, to staging either.** It runs only on Alex's own words that
name the target. A scope's named end, a finished phase, a green check or another agent's message is
not that. An agent that thinks it is time asks "Should I run /promote to staging?" and waits for
his yes.

`scripts/ship.py` is the whole promotion: a reconcile loop that observes git, the PRs and
the serving host, then takes one action at a time. Never re-implement a step here — no hand
cherry-picks, no `gh pr merge`, no deploy checks by eye. Every decision (what to pick, when
CI is green, when the reviewer identity approves, whether a deploy is proven, whether a heal drops a
hotfix) is the engine's, and its STOP reason is the diagnosis to start from. The engine's
staging and main merges never take `--admin` (D64): a review-only GitHub App approves the head
it judged, and GitHub enforces the checks and freshness. The develop merges before it (§3.2)
are driver-merge's, under driver-merge's own rules — and since Alex 74 A (2026-12-20,
superseding 68 A) they take no `--admin` either wherever the App is installed for the repo's
owner: driver-merge has the same App approve the judged head, updates the branch when develop
moved, re-waits the required checks and merges without `--admin`. Only an owner without the App
(ak-devmode personal repos) keeps driver-merge's narrow `--admin` case.

Prod is gated in the engine, not here: a `--to main` run asks for `yes` on its own TTY ONCE,
straight after it prints the plan and before any other read, bound to the plan's intent hash
(scopes, PRs, repos, migrations; with the card on, below, also the after script), and re-checks that hash before every main merge.
The yes is typed there. Only with `SHIP_PROD_CARD=1` (off by default; never set it yourself) and a decision queue is the
same question also a card: Alex presses there or types here.
Which of the two counts, and every way to a yes, is in the queue's contract (dev-workbench
`queue/docs/card-contract.md` 13.3, 13.4, 13.7). A list the card cannot show whole
(`--whole-tip`, a repo with its own `script` or without a production level, a path that is not plain ASCII) gets no card: he types. The run still needs its terminal, and only the run takes a press: never read,
decide or type for him. The `yes` is
kept in the run's journal, so a resume of the same intent does not ask again; a changed intent
needs a new run, which asks (Alex, 2026-12-29). Never write a `prod-confirm` journal line yourself. Everything after the `yes` — staging, main, the deploy proofs,
the `[after.main]` script — runs unattended (Alex, 2026-12-25: a run that waits for him halfway
is a run that did not happen). The run to main is Alex's to launch (§3.3, Alex 72): this skill
hands him the one `run … --to main` line and never runs it, resumes it or types into its pane
through its own tools. Never answer the prompt for
Alex, never pipe `yes` into it, never run `run` headless.

## 2. Setup — once per project

2.1 The project's docs repo holds `ship.toml` (Kalpa: `kalpa-docs/ship.toml`, PMG:
`pmg-docs/ship.toml`). If it is missing or the repos changed, write or heal it:

```
python3 ~/Projects/ai-skills/scripts/ship.py init --docs <docs-repo> --project <name> <repo-path>...
```

`init` reports each drift as a `drift …` line and never removes a gating check or a tier.
`--check` reports without writing. Show the drift lines. A gating list that only grew is taken as it is and
reported; a new project's first list and tiers are Alex's to approve before its first run.

2.2 Each scope's `progress.md` needs its PR block (written by `/plan` through
`ship.py prblock add`). A scope without one STOPs with candidate `prblock add` commands —
run those for the PRs the scope's own records name (progress log, review log, branches), and list
them in the first reply (§3.0). One that no record settles is left out and named there.

2.3 The reviewer identity is the `promote` GitHub App, installed on each org. Its metadata is
`~/.config/promote/app.json` (`app_id`, `slug`, `owner`); its private key is in the macOS
keychain (service `promote-github-app`, account `promote`) or `~/.config/promote/app.pem` mode
600 on Linux. The engine mints a short-lived, one-repo installation token in memory; never
print, copy or log the key or a token. Missing config is a STOP — a setup step for Alex, never
a reason to merge another way.

## 3. Run

3.0 **First reply: everything Alex must do, before anything else.** He may walk away after it, so
nothing he is needed for may surface later. Run the read-only plan (§3.1) and the driver-merge
`check` for each open PR, then say in one block: the one line to type (§3.3) and the one `yes`; any
login or setup that is missing now; and anything only he can merge, with why. If nothing but the
line and the `yes` is needed, say that he can leave after it. Never say "I'll take it from here"
while a step in that block is still open.

3.0.1 **A quick fix with no scope** (a PR that belongs to no plan). Make a carrier folder,
`~/cc/promote-<slug>/`, holding a `progress.md` with a title and one `ship.py prblock add … --unit
adhoc` row, and pass its path wherever a scope goes. Run `/review` on the PR with its log in the
carrier (`artifacts/review-adhoc.jsonl`), register as driver (§3.2) against the carrier, and merge
with §3.2's call plus `--unit adhoc --quick-fix`: the review must be SHIP, and the verify gate,
which reads a scope's finish table, is skipped. `--quick-fix` goes on every driver-merge `check`
and `merge` for that PR and on §3.2.1's `ship-handoff.py wait`. A PR that belongs to a scope never takes this path.

3.1 Plan first, inline — it is read-only:

```
python3 ~/Projects/ai-skills/scripts/ship.py plan --config <docs>/ship.toml --to <staging|main> <scope>...
```

Relay the `plan …` lines: picks and already-landed PRs per level and repo, tiers, the intent
hash, migrations. A plan STOP (prerequisite closure, partial landing, tier/go.mod mismatch,
locked branch, expired lock) is diagnosed per §4 before anything runs. `plan <level> <repo> held
by run …` is not a STOP: another run is writing that level, and this one will wait its turn (§3.5).

3.2 Merge the source PRs into develop with the driver-merge CLI, from THIS pane, as `/plan`
does for each unit (D43, Alex 67/68). The engine never merges a source PR: it STOPs on a
PR-block row whose PR is still OPEN.

- [ ] **Be the driver** (`/plan` §5.8.2). In the terminal version, register if this session is not yet
      (`dispatch-log.py --scope <scope> --status driver --pane "$HERDR_PANE_ID"`).
      Exit 3 is a STOP: tell Alex what it said; a lane, helper or review pane never merges.
- [ ] **One call per OPEN source PR.** The open ones are the `plan develop <repo> #<pr> needs
      its develop merge` lines from §3.1; the unit is that row's in `ship.py prblock show
      <scope>/progress.md`; `<primary>` is the repo's EFFECTIVE absolute path, never the raw ship.toml value (init writes it relative to
      the docs folder and `~/.config/ship/local.toml` overrides it per machine — 11.1-r8-01):
      `python3 -c "import sys; sys.path.insert(0, '$HOME/Projects/ai-skills/scripts'); import ship; print(ship.load_config('<config>')['repos']['<repo>']['path'])"`.
- [ ] **`--repo` is a checkout AT THE PR HEAD, never `<primary>` as such.** driver-merge's
      verdict gate refuses a checkout whose HEAD is not the PR head, and `<primary>` normally
      sits on develop (11.1-r7-02). Read the head:
      `gh pr view <n> --repo <owner/name> --json headRefName,headRefOid`. Then pick, in order:
  1. **The PR's own worktree.** In `git -C <primary> worktree list --porcelain`, the block
     whose `branch` is `refs/heads/<headRefName>` AND whose `HEAD` is `<headRefOid>`, with an
     empty `git -C <that path> status --porcelain`. Use its absolute path as printed. A
     worktree on the branch at another commit, or dirty, is someone's lane: never move it —
     fall to 2.
  2. **A temporary worktree at the head**, removed after the call whatever it returned:
     `git -C <primary> fetch origin pull/<n>/head`, confirm `git -C <primary> rev-parse
     FETCH_HEAD` is `<headRefOid>`, then `git -C <primary> worktree add --detach <tmp>
     <headRefOid>` with `<tmp>` a fresh absolute path under `mktemp -d`; afterwards
     `git -C <primary> worktree remove --force <tmp>`.
  3. **Neither** (no matching worktree, and the fetch, the SHA check or `worktree add` fails)
     → STOP: `#<n> (<repo>): no checkout at <headRefOid[:12]> and none could be made — <the
     error>`. Do not merge it, do not launch the run.

```
python3 ~/Projects/ai-skills/scripts/driver-merge.py merge --repo <checkout at the PR head> --pr <n> --scope <scope folder> --unit <unit> --driver --method merge
```

- [ ] **Exit 3 is merged**, only not in the merge log: do what `MERGE-UNLOGGED` says, never retry the call.
- [ ] **A refusal follows its `next:` line** — driver-merge classifies it; never re-judge it from
      the `[FAIL]` text. Handle the other open PRs meanwhile; launch no run until all are merged.
  - `MERGED-ELSEWHERE` (first, whatever its `next:` says) → the PR is merged, so never retry the call:
    `/review` what landed, and `/verify` if the verdict gate asks for it. Go on to "All merged" below
    only when both pass: the review ends SHIP with every finding dispositioned, and the verify it
    asked for passes. Otherwise fix what they found first (`/plan` §6.10), and launch no run until then.
  - `next: ship` → §3.2.1.
  - `next: wait` → checks still running: re-run the call every 5 min; after 90 min it is `alex`.
  - `next: review` → the head has commits no review saw (a /ship fix is one). Run `/review` for
    the unit at the PR head, and `/verify` if the verdict gate then asks for it; retry the call.
  - `next: alex` (or no `next:` line) → STOP, and take it as §4.1 says: find the cause first. Only what
    is Alex's to do goes to him, with the `[FAIL]` lines and the `NOT MERGED` line.
- [ ] **Never work around driver-merge's rules** (the App approval, and the narrow `--admin`
      case where no App is installed). A refusal naming the App config is a setup step for
      Alex, never a reason to merge by hand with `--admin`.
- [ ] **All merged** (re-run §3.1: no `plan develop … needs its develop merge` line), and every
      `MERGED-ELSEWHERE` PR passed its review and verify (§3.1 does not check that) → §3.3.

3.2.1 **Hand a red PR to the built-in `/ship`** (Alex 69), one visible pane per PR. /ship fixes
and pushes the PR branch; it never merges. Alex types one line per PR: Claude Code starts a watch
only from a line a person types, so never send `/ship` into a pane yourself (`pane run`,
`send-text`, a startup prompt, `claude -p`).

- [ ] **A worktree on the PR's branch**, not a detached one: §3.2's option 1, else
      `git -C <primary> fetch origin <headRefName>`, then `git -C <primary> worktree add <tmp>
      <headRefName>` (never `-B`, which would drop unpushed work). Its HEAD must be `<headRefOid>`;
      if not, or if git refuses, STOP.
- [ ] **Open the pane:** `python3 ~/Projects/ai-skills/scripts/ship-handoff.py open --config
      <config> --repo <repo> --pr <n> --worktree <dir> --scope <scope folder>`. It writes the repo's checks, trunks and
      limits from ship.toml to the checkout's `.claude/skills/steward/SKILL.md` (which /ship reads)
      and starts Claude there in auto mode. Exit 3 is a STOP, including a third handoff of one PR.
      When its line says Claude `is open in <id> but not ready`, quote it to Alex and go on with the wait
      on that `<id>`; do not run `open` again.
      Without Herdr there is no pane to open: fix the PR yourself (commit, `/review`, §3.2's call again); no handoff.
- [ ] **Give Alex the lines in one block**, one per PR: `<repo> #<n>: pane <id>, type /ship <n>`.
- [ ] **Wait** as a background command: `python3 ~/Projects/ai-skills/scripts/ship-handoff.py wait
      --pane <id> --worktree <dir> --pr <n> --scope <scope folder> --unit <unit>`. Its last line is
      `result: …`: `merge` → retry §3.2's call with `--repo <dir>`; `review` → as `next: review`,
      then retry; `alex`, `gave-up` or `timeout` → STOP, taken as §4.1 says.
- [ ] **After the merge**, close the pane (`~/Projects/ai-skills/scripts/herdr-ui.py close <id> --force`: a helper
      writes no hand-back and no done signal; uncommitted work still keeps it open), then remove `<tmp>` if you made
      it. `worktree remove` refuses only a dirty tree, not unpushed commits, so check both first:
      `git -C <tmp> status --porcelain` and `git -C <tmp> log --oneline origin/<headRefName>..HEAD` must
      print nothing; anything they print is work /ship did not push, so tell Alex and keep `<tmp>`.
      Then `git -C <primary> worktree remove <tmp>`. A merge ends the watch.

3.3 Launch the run in a visible pane. **`--to staging`** runs as below. **`--to main`** is one run
for the whole ladder, and it is Alex's to start (Alex 72): once §3.2 is clear, open a pane
(`~/Projects/ai-skills/scripts/herdr-ui.py start "<scope> main" --scope <scope number> -- zsh`) and print the one line for him to type there himself. It asks for the `yes` at once, then
does staging, main and the after script with nobody present —

```
python3 -u ~/Projects/ai-skills/scripts/ship.py run --config <docs>/ship.toml --to main <scope>...
```

— never through `herdr-ui.py start` or `send`, `send-keys` or this skill's Bash tool. The `yes` it takes,
typed (or, with the card on, pressed), is the prod gate. Reading that pane to relay events (§3.4) is fine; writing to it is not.
Watch it with the `wait` line below and report its `DONE` or `STOP`. A staging-only run:

```
~/Projects/ai-skills/scripts/herdr-ui.py start "<scope> promote" --scope <scope number> -- python3 -u ~/Projects/ai-skills/scripts/ship.py run --config <docs>/ship.toml --to staging <scope>...
~/Projects/ai-skills/scripts/herdr-ui.py wait <id> --regex '^(DONE|STOP)[ :]|^Traceback' --timeout 7200
~/Projects/ai-skills/scripts/herdr-ui.py read <id> --lines 60
```

Without Herdr (`start` exits 3): after the same yes, run that `python3 -u …` line itself as a background command and read its
output. Staging only.

If `wait` times out (exit 1) while the pane's last line is a `wait` (§3.4), run it again: the queue
may last longer than one call.

Flags: `--fast` drops the per-tier deploy waits; `--whole-tip` promotes the lower branch's
whole tip instead of picks. Pass them only when Alex asks.

3.4 Relay the engine's event lines as they are, one per step:
`<env> <repo> #<pr> <step> ok|fail|n/a` (steps: pick, ci, rerun, update, approve, merge, cd, deploy,
backmerge, downpick, script, after). `downpick` = a hotfix the heal would drop, cherry-picked down in its own PR first.
`#0` = no PR of this run: the level already held it all and its latest deploy was proven.
One line has no PR: `<env> <repo> wait <run>` = that run holds the level, printed once when the wait starts. Do not summarise them into prose. The prod prompt is the
first thing a `--to main` run prints; if Alex has not answered it, say so, then wait again.

3.5 Resume is the same command shape: `ship.py resume <run>` in the same pane; a run the app opened (§3.2) has ended with its terminal, so
start the resume in a new lane and keep the old one to read. The engine
re-observes the world, so a resume after a crash or a STOP never repeats a done action. A `--to main` run whose every main merge is proven and whose STOP is in the heal (staging or
develop) is yours to resume: fix it per §4 and run the `resume` in the run's pane (Alex,
2026-12-29). After a main CD failure, a STOP before a main merge, or an `[after.main]` failure
the cause is still yours to find and fix (§4.1), but the `resume` line is his to type: hand it to him once it will work. Watch every run from the `yes` on (a background wait on
`DONE|STOP`), and relay a STOP the moment it lands; the engine also raises a macOS notification.

3.5.1 **After main.** `[after.main] script` in ship.toml runs once every main deploy is proven, given
the repos the run moved (Kalpa: `scripts/footprint-follow.sh` puts the same services on the Padma
footprint). The prod prompt names it, so the one `yes` covers it. A failure is a STOP with main
already done: read the run it names, then resume, which repeats only the script.
The plan STOPs if the script is missing or not executable; `after_minutes` in ship.toml (default
480) bounds it, and must outlast the workflow it waits for.

3.6 **Two runs may share a repo.** The lock is per repo and level, held only while a run writes that
level: its merge there, that merge's deploy proof, or a heal into it. So one run's staging leg goes
on while another is on main; they take turns when both need staging (the other's main→staging heal
included). `--whole-tip` also holds the level below until its PR is open, and a repo with its own
`script` holds every level up to the target while the script runs.

- A level held by a live run is waited for; the run's other repos go on. It STOPs after
  `lock_wait_minutes` (ship.toml, default 180), or at once when the holder's lock has expired.
- A stopped run holds no lock and leaves the queue; resume takes the locks again, or queues again.
- `<repo> (whole repo)` is a lock from an engine older than this one: it blocks every level of the
  repo until that run ends or it is unlocked.

## 4. Diagnose a STOP

### 4.1 Who takes it

**The driver that started the promotion takes its STOP** (Alex, 2026-12-29); for a run Alex typed, that
is the driver that handed him the line. Quote the STOP line, name the cause in one sentence, fix it
through the normal review and checks, and resume (§3.5 says who types it). It becomes a card
(`/plan` §6.9) only when the driver cannot fix it, or when the fix is itself a one-way door. Before the first card,
register and take the scope over (`/plan` §5.8.2); if that fails, ask in the terminal. Never skip
a failed check, widen the promotion, or give the production yes to get past one.

**Production half-promoted** (some of the run's main merges are in and others are not, or a main deploy
is not proven) is a card straight away, not at the end of the run, and is said in the terminal; the
driver works on the fix meanwhile. Raise it as an `alarm` with `card.py raise <card>`: `alert` is `production_broken`
when the live service fails, else `promotion_half_way`, and the title opens with the same words. Read what
`raise` prints: a card left in the outbox has reached nobody, so say that in the terminal. Once production is proven healthy and complete,
`card.py expire <id> "<what fixed it>"`: nothing else closes an alarm. A STOP in the heal after every main merge is proven
is neither.

| STOP | What it is | Goes to |
|---|---|---|
| `gating check(s) failed` | a broken test, or a flake | Fix: a flake whose reruns are used up needs a green rerun of the check first, then resume; else a reviewed PR on develop, added to the scope's PR block (§2.2), then a new plan |
| `does not merge even with`, `edit(s) lost under` | the heal meets a conflict or would drop a hotfix | Fix: land the hotfix down by a reviewed PR |
| `still pending after` | CI, a deploy or GitHub is slow | Fix: find what is stuck, then resume |
| `git fetch failed` | the network or a login agent | Fix, then resume |
| `deploy proof unconfigured` | a missing setting | Fix it in ship.toml, reviewed |
| `CD failed for`, on staging | the deploy broke | Fix it, then resume |
| `not in this run` | a PR needs one from another scope | Card: adding a scope widens the promotion |
| `was closed by hand` | a person closed the run's PR | Card, unless the PR says why |
| `is locked by run`, expired | another run's lock | Card: breaking it is Alex's call |
| `CD failed for`, on production | production is half-promoted | Card at once, and fix |
| `prod merge declined` | Alex said no | Nothing |

### 4.2 The usual causes

| STOP says | Fix |
|---|---|
| `it needs #N … add scope S` / `requires <module> <ver>, not on …` (go.mod) | Ship the named scope first if Alex already asked for it; adding it to this run is a card (§4.1) |
| `tiers in ship.toml disagree with go.mod` | Fix `tiers` in ship.toml, then re-plan |
| `has no PR block` | §2.2, then re-plan |
| `not merged into develop — merge it with driver-merge (promote SKILL §3) first` | Run §3.2's driver-merge loop from the driver pane, then resume |
| driver-merge `the gate's checkout … is at …, not the PR head` | `--repo` was not at the PR head; re-pick it per §3.2 |
| driver-merge `NOT MERGED` (§3.2) | Follow its `next:` line per §3.2 |
| `ship-handoff: refused` / `result: alex\|gave-up\|timeout` (§3.2.1) | /ship could not take or finish the PR: fix the PR yourself (§4.1), then re-run §3.2 |
| `no reviewer identity` / `not installed on <org>` / `must be mode 600` | §2.3 setup is incomplete — Alex's step; never work around it |
| `[after.main] script … is missing or not executable` | Fix the path or its mode in the docs repo, then re-plan; nothing has moved |
| `#N does not pick cleanly onto <level> (<files>)` | Resolve it by hand first, named scope or not: the driver runs the `git cherry-pick -x` it prints on a branch off that level and opens the PR with the `cherry picked from` line kept. Reviewed and green, it is the driver's to merge into staging; into main it is a card. Only if it cannot be resolved without the named scope is that a card (§4.1). Then resume, or run it again if the plan itself stopped (no run id). Never pick the PR's own commits instead |
| `main is done, but its after script … exited N` | Main is live; read the footprint-deploy run it names, fix that, then resume |
| `needs Alex's yes on the engine's TTY` | Hand Alex the `--to main` line to run himself in a pane (§3.3) |
| `prod merge declined` | Alex said no, typed or with "Not now" on the card; nothing more to do unless Alex re-runs |
| `… still pending after N min` | Check what is pending (CI, CD, mergeability, host); resume once it moves |
| `deploy not proven within N min` | The host never showed the merge serving; check CD and the host, then resume |
| `lock state unreadable` / `rulesets unreadable` / `required checks not fully readable` | gh access or an unmodelled ruleset; fix access or the ruleset model — never pass a guess |
| `the work there is done but the lock would not release` | Resume; if the line also says `did not release`, the next row first |
| `the lock on <repo>/<level> did not release` | Run the printed `ship.py unlock … --force <repo>/<level>` (this run's own lock) |
| `another ship.py process is driving this run` | Let the other process finish, or stop it first |
| `CD workflow push trigger unreadable` / `cd_workflow … not readable` | Fix the workflow shape or `cd_workflow` in ship.toml |
| `merge-tree … failed` | Install git >= 2.38 on this machine, then resume |
| `Traceback` (no STOP line) | An engine bug: quote the last frames, fix it in ai-skills as its own reviewed change (its merge is Alex's, `/plan` §6.10); do not resume blind |
| `partly on <level>` | A PR landed by hand in part; work out what is missing and open the PR for it, merged as the row above for a pick says |
| `… and its down-pick onto <level> …` / `even after down-pick #N` | The hotfix conflicts on the lower level: land it there by hand (a PR keeping the hotfix), then resume |
| `down-pick PR #N was closed by hand` | Reopen it or land the hotfix by hand, then resume |
| `lacks ruleset-required …` | Re-run `ship.py init`: it adds the checks GitHub already requires (§2.1) |
| `waited N min for its turn: … locked by run …` | The holder is live but slow: see what it waits on, then resume this run (it queues again) |
| `locked by run … expired` | The holder died or stalled: resume it on its host, or `ship.py unlock --config … --force <repo>/<level>` (`<repo>` for all its levels) — breaking it is Alex's call |
| `lock on <repo>/<level> is no longer this run's` | Someone broke or took it mid-run; find out who before resuming |
| `push … hung` | Unlock the 1Password SSH agent, then resume |
| `gh is logged in as …` | `gh auth switch -u <account>`, then resume |
| `deploy not proven: … rollback` | The host did not take the merge; check CD and the host before resuming |
| `intent … changed` | The scopes' PRs, repos or migrations changed after this run was launched, so `resume` STOPs again every time. Plan again (§3.1), relay what changed, then start the new `run` line the STOP prints, launched as §3.3 says (`--to main` is Alex's to type). It skips PRs already on the level; the old run's open `ship/<old run>/…` PR, if any, is superseded: name it to Alex |

Never break a lock, edit a ladder branch by hand, or re-run with different flags to get past a STOP
without Alex saying so.
