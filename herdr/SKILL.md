---
name: herdr
version: 0.10.2
description: |
  Alex's herdr WORKFLOW layer — the single source of truth for how we drive
  herdr (terminal workspace manager for AI agents) for agent work: naming, the
  model-B worktree-per-scope lifecycle, worker launch + trust handling, the
  default concurrency pane layout, model + account routing, driving the second
  machine (homelab2026) through the two-server view, and the gotchas. Load it
  whenever a skill is about to create a herdr worktree-workspace, dispatch a
  worker pane, name an agent, or lay out a herd. Referenced by /concurrency
  (dispatch), /plan (driver + worktree create), and /closeout (worktree
  teardown). `herdr --skill` remains the authority on RAW CLI syntax — this
  skill owns WORKFLOW, not a copy of that. Use when the user says "herd this",
  "set up the worktree", "name the agents", "lay out the panes", or when a
  planning skill reaches a herdr step. Do NOT use to control herdr for a
  one-off pane the user is driving by hand.
allowed-tools:
  - Bash
  - Read
  - Glob
  - Grep
---

# herdr — the workflow layer

Loaded BY other skills (/concurrency, /plan, /closeout) and by Alex directly. It
owns the stable, cross-skill herdr rules so they live in ONE place instead of
drifting across the concurrency skill, the `~/.zshrc` launcher, and memory —
which is the drift the concurrency scope kept re-fixing.

**Boundary — don't over-abstract.** Skill-specific logic stays in its skill: the
DAG partitioner and the dispatch gate are `/concurrency`'s; the scope→plan→
closeout sequencing is those skills'. What lives here is *how to drive herdr
correctly* once a skill has decided *what* to do.

**Two Herdrs, one command.** Agents run in the Herdr app (`$HC_TERMINAL_ID` is set; addresses `t7`,
`machine/t7`) or in the terminal version (`$HERDR_PANE_ID`; `w1:p2`). `scripts/herdr-ui.py` starts,
names, lists, reads, sends to, waits for and closes a lane in whichever this is (`--help`). Every
`herdr …` command below, `herdr-slot.py` and `herdr-pane.sh` are the terminal version only; for its
raw CLI follow `herdr --skill`, which this file never copies.

## 1. Preconditions (check before driving herdr)

- `herdr-ui.py list` exits 0. Exit 3: this is in neither Herdr, so say so and ask first. Anything
  else: report and stop, and never start or restart a Herdr server on Alex's behalf.
- `herdr worktree list` only works from a cwd **inside a git work tree** — it
  errors `not_git_worktree` otherwise. Query worktree state per-workspace
  (`herdr workspace get <id>` / `worktree list` from the repo), not globally.

## 2. Naming — one rule, applied everywhere

herdr's agent rows (dev-workbench `config/herdr/config.toml`) read: row 1 = the
**pane name** + Claude Code's live title; row 2 = workspace · model · account; row 3 =
repo/worktree. The model and account are pushed per pane (Claude status line, codex
launcher), so a name never needs to carry the seat — and a seat name at the workspace
level *lies* about every other seat in it (learned live: a codex pane displayed
`@opus`). So:

- **Workspace** = the run / scope, never a seat (e.g. `57.3 run`).
- **Tab.** The main tab is Alex's, with his drivers. Never split it or put agents in it. Agents
  open in tabs of their own beside it, `<scope> lanes`, then `<scope> lanes 2` (§5).
- **Pane** = the task, nothing else: `<task>` for a lane, `<task> review` for its
  review, `<task> fix` for a fix writer. Row 1 truncates, so shorter is better. `herdr-ui.py start`
  sets it; `herdr-ui.py name <lane> "<name>"` changes it.
- **Driver** (a `/plan` session's own agent): only in the terminal version, after the registration of
  `/plan` §5.8.2: `herdr agent rename $HERDR_PANE_ID driver`, then `herdr-agent-view ensure`, so the
  attention view picks the pane up at once. Lanes never register.

## 3. Worktree-per-scope lifecycle (model B)

Isolated git worktree per scope/lane — the default for `/concurrency` (lane
isolation) and opt-in for a solo `/plan`. herdr manages the checkout path under
`~/.herdr/worktrees/<repo>/<branch>`.

- **Lanes reuse six fixed slots per repo (Alex, 2026-11-16).** `/concurrency` lanes do not
  create a worktree each: `scripts/lane-slot.py claim <repo> a<N> --branch <b> --base <ref>`
  checks the branch out in `<repo>.lanes/a<N>` (one slot per §5 grid slot), and `release`
  detaches it afterwards. Trust is per exact folder (§4), so six fixed folders trusted once by
  `scripts/pretrust.py` (Alex runs it per repo per machine) end the trust-dialog stalls. The
  herdr-managed worktree below is for a solo `/plan` only. A seventh concurrent writer, or a repo
  not yet pre-trusted, gets a plain worktree, `git -C <repo> worktree add <repo>.lanes/<task>
  -b <branch> <the same base>`, started in like any slot (§5) and removed with `git -C <repo>
  worktree remove` once its lane is closed.
  **Never move a pane into the lanes tab:** only a start (§5) makes a pane a lane's, and an
  unclaimed one can register as a driver.

- **Create + bind** (the space *is* the worktree-workspace, born that way — do
  NOT create a plain umbrella space and attach a worktree afterward):
  ```
  herdr worktree create --cwd <primary-repo> --base origin/<trunk> \
    --branch <branch> [--label "<name>"] [--no-focus]
  ```
  Trunk: `develop` for wellmed/pmg repos, `main` otherwise.
- The created root pane's cwd is the worktree checkout (not the umbrella) — that
  isolation is the point. Branch + commit status then render in the sidebar
  (repo-bound spaces only; a plain space on a non-repo umbrella dir stays blank).
- **When teardown happens (Alex, 2026-10-05; scope 13).** A finished lane does not wait for Alex. Once the
  driver has read a lane's hand-back and taken its work over, it closes that lane and its review and helper
  terminals from its own terminal (`herdr-ui.py close <lane>`, §5; never from inside the lane or a script).
  The command refuses while anything would be lost, so a refusal is work to finish, not a question for Alex.
  Worktrees and branches go when the driver **moves on** (`/concurrency` §8): it runs, without asking,
  the scope's teardown script for merged worktrees and branches (`/concurrency`
  §8). If auto mode refuses a step, hand him the single `bash ~/cc/<scope>-teardown.sh`
  line in the same reply, not as a new question. Live or unmerged lanes are never
  torn down.
- **Teardown** (on `/closeout`, after merge):
  `herdr worktree remove --workspace <id>`, then
  `git -C <repo> branch -D <branch>` and `git -C <repo> worktree prune`, then
  `~/Projects/ai-skills/scripts/ff-local-trunk.sh <repo>` so the primary checkout's
  trunk carries the merge (fast-forward only; exits 2/3/4 are reported, never forced).
  Never leave a dangling worktree or branch (same discipline as no orphaned WIP).

## 4. Worker launch + trust (autonomous dispatch)

A freshly-created worktree is an unfamiliar directory, so Claude Code shows its
"Is this a project you trust?" dialog on startup and **blocks**. The supervisor
must **NOT** answer it via `send-keys` — you never answer another agent's
permission prompt (the auto-mode classifier blocks it, correctly). Fix it at
**launch**, not with keystrokes:

- **Dispatched workers launch `claude --dangerously-skip-permissions`** — skips
  per-tool prompts, so the worker is non-interactive from the first token.
  🔴 CORRECTION 2026-09-23: it does **not** skip the folder-trust dialog. Under
  Claude Code 2.1.280 a lane launched in an untrusted scratch folder blocked on
  it. Worktree checkouts under `~/.herdr/worktrees/` were all already trusted
  (7/7), so `/concurrency` has not hit it; a new untrusted cwd will. Start
  agents in a pre-trusted folder. **WORKERS ONLY, never the driver.**
  🔴 **Parent trust did not cover a plain `git worktree add` sibling (hit live
  2026-09-29, WellMed 149.2).** `~/Projects/wellmed` was trusted, yet a lane in
  `~/Projects/wellmed/wellmed-cashier.worktrees/fix-…` blocked on the dialog. Before
  launch, pre-trust every worker cwd outside `~/.herdr/worktrees/` (the narrower
  alternative below: load, set, atomic replace, read back) and remove those entries at
  teardown — or, for `/concurrency` lanes, use the pre-trusted fixed slots (§3, `lane-slot.py`,
  `pretrust.py`), which removes the per-run step. A worker already at the dialog: `agent send-keys <name> esc` cancels it
  (exits, grants nothing), then pre-trust and re-`agent start` in the same pane. On the
  box the pre-trust edit was refused to an agent session — §6.1.
- Safe here *specifically* because each worker is sandboxed: isolated worktree,
  disjoint touch-set, never pushes/PRs/merges (not `/freeze` — its state is one
  global file; `/concurrency` §10). That is the "no human in the
  loop" threat model; bypass mode matches it. Do not use it for the driver or
  any session working a shared/primary tree.
- **Narrower alternative** (if a worker must still honor tool prompts): pre-trust
  the checkout by setting `hasTrustDialogAccepted: true` on the worktree's entry
  in `~/.claude.json` (`projects["<worktree-path>"]`) *before* launch — trust
  does not inherit from a parent dir. It then still needs a permissive allowlist
  or it stalls on tool prompts instead, so bypass is preferred for trains.

## 5. Default concurrency pane layout

Alex, 2026-10-05; the same in the app since 2026-12-29. The main tab holds Alex's drivers and
nothing else. Agents go in their own tab:

```
main tab (Alex's)          "<scope> lanes" tab (the skill's)
+----------+----------+    +------+------+------+
|          |          |    |  a1  |  a3  |  a5  |
| driver 1 | driver 2 |    +------+------+------+
|          |          |    |  a2  |  a4  |  a6  |
+----------+----------+    +------+------+------+
                            3x2 max; a7 opens "<scope> lanes 2"
```

- **Open every agent with one command,** lanes, reviews, fix writers and helpers alike:
  ```
  ~/Projects/ai-skills/scripts/herdr-ui.py [--machine HOST] start "<task>" --scope <scope> --cwd <checkout> -- <command>
  ```
  It takes the next empty place, else puts a broken grid right, else opens a new tab of six, and prints the
  lane's address. Before the command runs, it is in `--cwd` and the dispatch log of the lane's
  own machine says it is a lane's, so nothing there can register as a driver. A start that fails
  prints no address: read its reason before trying again. If it names a terminal, that one is still there:
  look at it, then close it. In the app an empty place is a notice, not a
  shell: nothing can be typed or started in it. A lanes tab resized by hand is left alone; the next lane
  opens another one. Variables go behind `env`, without options:
  `-- env CLAUDE_CODE_DISABLE_1M_CONTEXT=1 claude-int --model opus … "<prompt>"`. **Never a secret:** your
  shell would put its value on the command line. The `glm` line of §6 goes whole, in single quotes, behind
  `-- zsh -c '…'`: the lane's own shell then reads the Keychain. Never run
  `herdr pane split`, `tab create` or `workspace create` for an agent.
- **On another machine** it refuses while the ai-skills clone there is behind origin/main, and prints
  the command for Alex; never pull that clone yourself (`/concurrency` §5.1 step 3). The terminal
  version also wants `--workspace <id there>`. The app shows no other machine's terminal in a tab
  here: that lane has no place in the grid and nests under its driver in the sidebar.
- **Finished: `herdr-ui.py close <lane>`, never `herdr pane close`** or closing it by hand. It ends the
  idle agent, releases the terminal (only this does; a `done` record leaves it a lane's) and keeps
  the place, so its neighbours do not grow into the hole. Only the lane's own driver may, and only when the lane has
  finished: nothing uncommitted in the folder it was started in or works in now, no open card or packet, no undelivered answer, its hand-back
  written (elsewhere than `~/.cache/lane-briefs/<scope>/handback-<task>.md`: `--handback FILE`), `lane-signal.py done`
  run, and an idle agent. What cannot be read counts as a no. `herdr-ui.py finished <lane>` gives the reasons and closes
  nothing. A lane that another driver made, whose terminal is still there, stays that driver's, unless you took over exactly
  that scope in this conversation. A lane you made is no longer yours once another driver has taken its scope over. A machine with no queue address has no cards, so nothing needs setting up there, and a queue
  that is older than the cards has none either (one line says so); an address that is wrong or does not answer refuses. `--force` is for a helper, a review terminal or an abandoned lane: it does without the hand-back and the signal,
  and ends a program that still runs. Nothing passes over uncommitted work, a card or an answer: commit it, or have
  the lane settle it. A lane closes nothing, its own helper included: the driver does.
- **The driver closes itself last,** after the lanes and then the empty tabs (`/closeout` §14.4).
- **Empty lanes tabs.** The app drops a lanes tab with its
  last terminal when no empty place is left beside it (five ended by themselves, say, and you close the
  sixth); every other one stays: at the end of the run
  `herdr-ui.py close-tabs --scope <scope>` closes the app's lanes tabs without a lane; in the terminal
  version an empty tab stays for the next lanes, or Alex closes it by hand: an agent's `herdr tab close` is refused.
- **How many (Alex, 2026-12-24):** 4-6 working agents on the MBA is normal, across all
  workspaces and both Herdrs. 7-8 is a stopgap and prints a warning. Past 8 `start` exits 4: place the lane on
  homelab2026, which has no limit here, or queue it. A lane opening its own
  helper or review always passes `--over`: it never waits for a place.
- **Columns first, then rows,** if you ever build a grid by hand: a split divides only the pane it is
  given. `herdr-pane.sh grid` does it for the terminal version. Slots count column by column (a1/a2
  left, a3/a4 middle, a5/a6 right).
- **Never reuse a loop variable across helpers in a launch script.** A `for i` inside a
  start-with-retry helper clobbered the caller's slot counter, and five lanes were sent
  to one pane (2026-11-15). Use `local` or distinct names.

## 6. Model routing table

THE single source of routing truth (verified on this machine 2026-08-23; opus seat re-verified 2026-09-25). New
seats are new rows.

| Seat | Launch inside pane | Route to it |
|------|-------------------|-------------|
| `opus` | worker: `CLAUDE_CODE_DISABLE_1M_CONTEXT=1 claude --model opus` (Opus 5.5, 200k). Driver only: bare `claude` (`opus[1m]`) | judgment, design-adjacent implementation, prod-shaped decisions |
| `sonnet` | `CLAUDE_CODE_DISABLE_1M_CONTEXT=1 claude --model sonnet` (Sonnet 5.5, 200k) | **default for mechanical lanes**: apply a known pattern across a module, sweeps, test scaffolds, migrations-by-pattern |
| `codex` | `codex -m gpt-5.6-sol` (headless: `codex exec -m gpt-5.6-sol`) | secondary implementation, independent review passes; bills OpenAI, not Claude limits |
| `glm` | `ANTHROPIC_BASE_URL=https://openrouter.ai/api ANTHROPIC_AUTH_TOKEN=$(security find-generic-password -s openrouter-api-key -w) ANTHROPIC_SMALL_FAST_MODEL=z-ai/glm-5-turbo claude --model z-ai/glm-5.2` | mechanical/bulk when both Claude accounts are low on headroom (bills OpenRouter) |

Dispatched claude/glm workers append `--dangerously-skip-permissions` (§4). The token rules
in §6.2 apply to every worker.

**Account-aware launch.** Two accounts per seat — `alex` (alex@work) and `int`
(integrations) — on both machines (dev-workbench `config/accounts/accounts.tsv`). A
worker for a placed lane launches through the account launcher instead of the bare
CLI: `claude-<account>` for `opus`, `codex-<account> -m gpt-5.6-sol` for `codex`
(e.g. `claude-int --dangerously-skip-permissions`). The launchers exist on both
machines and work from non-interactive shells; the machine's default account runs with
its real dirs, the other with its own login and shared config. `glm` bills OpenRouter,
not an account, so it keeps its row unchanged. Which account and machine a lane gets is
`/concurrency` §5.1's call (`scripts/placement.py`); this table only says how to start it.

### 6.1 Two machines — the two-server view (herdr 0.9)

homelab2026 is a saved herdr machine (`herdr machine list`); its spaces show in the
MBA's sidebar beside the local ones. Driving it from the MBA:

- **`herdr-ui.py --machine homelab2026 …` for every box lane**; a raw `herdr` command carries
  `--machine homelab2026` too, or it hits the local server even while the TUI has the box selected.
  Never combine it with `--session` / `--remote`.
- **Ids are per server.** The box has its own `w1:p1` and its own agent names: read
  them from that server's JSON, never reuse a local id, and never `--current`.
- **Worktrees on the box:** `ssh homelab2026 'git -C ~/Projects/<repo> worktree add
  ~/Projects/<repo>.lanes/<task> -b <branch> <base>'`, then a start with `--machine` (§5) — `<base>` is the commit
  `placement.py check-base` passed, named so the box can resolve it: `origin/<trunk>`
  for a fresh lane, the pushed `origin/<branch>` or a SHA on origin when the lane needs
  more; a start's `--cwd` is the whole path there. Fetch the box's clone first, quoted so `~` expands on
  the box (`ssh homelab2026 'git -C ~/Projects/<repo> fetch -q origin'`); it never sees a
  commit that is not on origin.
- **Trust on the box (one observation, 2026-10-03, dev-workbench):** the first herdr
  worktree lane stopped at Claude Code's folder-trust dialog, and pre-trusting through
  the box's `~/.claude.json` (§4) was refused to the agent session as self-modification,
  so Alex answered it in the pane. A second herdr worktree of the same repo then opened
  with no dialog. Assume one approval per repo only for herdr-created worktrees; expect
  the dialog again for a new repo or a plain `git worktree add` path (§4).
- **Routing rule.** A lane goes to the box only when its base is on origin
  (`placement.py check-base`); its branch comes back to the MBA by `placement.py
  fetch-back` (git fetch over ssh), never by a worker push. Usage headroom, job size and
  Alex's plans decide the rest (`/concurrency` §5.1).
- A failed `--machine` call does not prove nothing happened on the box: read its state
  (`herdr --machine homelab2026 workspace list`) before retrying a mutation.
- The box does not publish its own usage block (dev-workbench ENG-2); the MBA's block
  already merges both machines.

### 6.2 Worker token budget

Measured 2026-10-05: 78% of a weekly Claude limit went in ~45h. The `fe-fail-loud`
lanes each ran 500–1,300 turns as one Opus `[1m]` session at a 200–300k median
context. Cache reads, which re-read the whole context every turn, were ~67% of the
weighted spend; output was negligible. Context size × turn count is the bill, so:

- **Workers never run a 1M window.** A 200k window auto-compacts; a 1M window lets a
  lane carry 500k of stale history into every turn. The model alias does not cap it:
  under Claude Code 2.1.288, `--model opus`, `--model claude-opus-5-5` and `--model
  sonnet` all report a 1,000,000 window, and `CLAUDE_CODE_AUTO_COMPACT_WINDOW` does not
  change it. `CLAUDE_CODE_DISABLE_1M_CONTEXT=1`, inline before the launcher, does
  (reads back 200,000 in `--output-format json` `modelUsage.contextWindow`). Only the
  driver keeps 1M.
- **One unit per session.** A brief covers one coherent unit. A lane with several
  units gets a fresh worker per unit, handed off through commits and the hand-back
  file, never a re-prompt of the same session. Fix writers and review panes are
  fresh sessions too (`/concurrency` §7.3).
- **Pick the cheapest seat that can do it.** Pattern work goes to `sonnet`; `opus`
  only when the lane needs judgment. When Claude headroom is low, push mechanical
  lanes to `codex` or `glm`, which bill elsewhere.
- **Small tool output.** Bash output was 83% of tool-result bytes. Every brief
  carries the output rule in `/concurrency` §6 step 4.

**Env-leak rule:** provider overrides live ONLY in the seat's launch command,
inline. Secrets resolve from Keychain at spawn — never via herdr `--env`
(persists literals in session state), never `export`ed in the invoking session,
never written to a settings file. A provider swap edits this table's one row.

**GLM launch traps:** base URL is `.../api` NOT `/api/v1` (the SDK appends
`/v1/messages`); bearer only (`ANTHROPIC_AUTH_TOKEN` — setting `ANTHROPIC_API_KEY`
triggers a blocking dialog); "model not found" on a 200-tested key = plumbing,
curl both endpoint styles before touching account settings.

## 7. Gotchas

- **The first herdr worktree of a repo can stop at the folder-trust dialog**, even
  under `~/.herdr/worktrees/` (hit 2026-10-05 with wellmed-backbone; later worktrees of
  wellmed-fe never did). Alex answers it in the pane. A launch script that waits for
  `idle` must not then prompt a pane still showing the dialog: check `pane read` for
  "trust this folder" first, and resume into the same pane once he has answered.

- **`pane read --source recent` returns empty with no UI client attached** — use
  `--source visible` or `--source detection`. Headless dispatch runs in exactly
  this mode; `recent` is a trap.
- **Green pane prose** = Claude Code text (which carries no color codes) rendering
  in the host window's default foreground (Homebrew green). herdr has NO config
  knob for pane fg — it only *forwards* the host's. Fix: `_herdr_attach` in
  `~/.zshrc` emits OSC 10 `#d8d8d8` on the host Ghostty window before `herdr`
  attaches, so forwarded pane fg is neutral. TERM/terminfo makes no difference to
  content color; the zshrc `HERDR_ENV`→TERM/TERMINFO block is for TUI
  correctness (export TERMINFO before TERM) — suspect it if a TUI misbehaves.
- **Pane content colors are NOT herdr theme tokens** — `theme.custom.*` paints
  chrome (sidebar/borders/status) only. Content color = host-fg / terminfo.
- **herdr is a brew service** (`homebrew.mxcl.herdr`) — survives logout; attach
  by typing `herdr`. Never restart it mid-skill on Alex's behalf.
- **`herdr worktree create --cwd <repo>` leaves an idle base-repo space behind**
  (a `<repo> (main)` shell). Close it (verified live 2026-08-24).
- **A role in the workspace label makes a phantom agent.** Name the workspace for
  the run/scope number only, never a role: a space named `128 driver` shows every
  pane in it, workers included, as a second "driver" (hit live 2026-08-24).
  Roles belong on panes (§2).
- **A fresh tab's panes are not shells yet.** `agent start` straight after
  `tab create` / `pane split` can fail `agent_pane_busy` ("not an available shell")
  while zsh is still starting. Retry `agent start` into the **same** pane id, and do not
  split again (5 of 8 on 2026-09-29).
- **`agent prompt` right after `agent start` can paste without submitting.** The
  text sits in the input box and the agent stays `idle` (8 of 13 lanes on
  2026-09-29). After prompting, wait a few seconds; any worker still `idle` gets
  `agent send-keys <name> enter`. That submits our own prompt; it does not answer a
  permission dialog.
- **Machine capacity is the real pane cap for build-heavy lanes.** 13 Opus lanes
  all running Go lint and test baselines at once drove the 10-core MacBook Air to
  load ~100 (RAM fine, CPU saturated) and made it sluggish for Alex (2026-09-29).
  Lanes send builds and suites through `heavy` (`/plan` §6.3.1), which queues them off the
  MBA. For CPU-bound work that has to stay here, dispatch **≤ ~6 at once** and queue the
  rest, or stagger the starts. If a herd is already out, renice the
  worker trees instead of killing them, because their later builds inherit the
  priority. Walk the descendants of every `claude --dangerously-skip-permissions` pid
  and `setpriority(+10)`. Do it in Python: a zsh loop over an unsplit pid list spins.

## 8. Supervision primitives (for reference; owned by the dispatching skill)

- PRIMARY wait is a **signal file**, not printed text and not a herdr state (2026-11-16):
  `~/Projects/ai-skills/scripts/lane-signal.py` — `run` wraps a headless lane (its exit writes
  the file), `done` is an interactive lane's last tool call, `wait` is the driver's watcher
  (`DONE` / `BLOCKED` / `IDLE-NO-SIGNAL` / `TIMEOUT`). A regex on a printed done-marker missed
  paraphrased endings and fired on markers quoted in prompts. `herdr-ui.py wait <lane> --regex
  "<pattern>"` (`--output` takes plain text) is for content markers only. Which states a finished agent reports: `/concurrency` §7.1.
  A lane parked on a card prints `PARKED <id>` and never reaches its
  done-marker until answered, so wait on both: `--regex "PARTITION-DONE|PARKED "`
  (`/concurrency` §7.2.1). The `blocked` state does not cover a parked lane.
- `pane.report_agent` states: `idle | working | blocked | done | unknown`.
  `unknown` is not proof of completion; `blocked` = an approval/question UI.
