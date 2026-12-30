---
name: concurrency
version: 0.16.2
description: |
  ONE responsibility: map what can run in parallel and what cannot, against a
  clear set of rules — re-derived from repo ground truth on every run, never
  from a scope's dependency claims. Then dispatch each parallel unit to a
  visible, named herdr pane running the right model seat (Opus / Sonnet / codex / GLM)
  and supervise by agent state plus in-pane status markers the supervisor reads. The single
  controlled home for no-human-in-the-loop agent trains. Use when asked to
  "/concurrency", "dispatch this scope concurrently", "run these phases in
  parallel", "start an agent train", or "herd this scope". It first judges
  whether parallelism is worth it (recommends plain /plan if not), recommends
  where each lane runs (this machine or homelab2026, and which account) from
  usage headroom, job size and Alex's plans, shows the dispatch plan, and
  dispatches it — no question, no separate flag, refuse-to-parallelize by
  default. Do NOT use for
  single-task work or as a substitute for /plan; this skill consumes /scope
  and /plan output, it does not replace them.
allowed-tools:
  - Bash
  - Read
  - Glob
  - Grep
  - Write
  - Edit
  - Agent
---

# /concurrency — herdr-backed multi-agent dispatch

Design record: `plans/archive/3-concurrency/scope.md` (ai-skills, archived).

## 1. Operating tiers

- **Active tier** — the invoking session (one of Alex's 2–4 primaries)
  dispatches 1–N small panes it supervises. Default tier.
- **Overnight tier** (`--overnight`) — one long task in auto mode, unattended
  overnight. Procedure in §11.

Every turn of the driver ends as `/plan` §6.12 says.

## 2. Preconditions — check ALL before anything else

- [ ] Load the `herdr` skill: how to drive either Herdr (naming, worktree lifecycle, launch and
      trust, layout, routing). This skill = WHAT to dispatch. Its §1 preconditions must pass.
- [ ] Target repo identified, trunk known (`develop` for wellmed/pmg, `main`
      otherwise), `git fetch` run. Never dispatch from a dirty primary tree
      without surfacing it first.
- [ ] For the GLM seat only: the OpenRouter key resolves from Keychain
      (`security find-generic-password -s openrouter-api-key -w` — check
      LENGTH only, never print). Absent ⇒ GLM rows in the plan are marked
      `seat-unavailable`, never silently rerouted. Env-leak rule and GLM
      launch traps: `herdr` §6.

## 3. Model routing table

**Lives in the `herdr` skill §6 — the single source.** Seats: `opus`, `sonnet`,
`codex`, `glm`; launch commands, route-to guidance, the env-leak rule, and the GLM launch
traps are all there. Never copy the table back here — a second copy drifts, and
both copies calling themselves canonical is how it did.

## 4. Partition procedure — ONE responsibility

This skill maps what can run in parallel and what cannot, against the rules
below. It does not plan, review, or execute the tasks themselves.

Input: a scope folder (plan stubs + PLANS-INDEX row) or an explicit task list
— treated as HYPOTHESES only.

**4.0 Evidence rules — never take the scope's word for it.** Every
classification is re-derived from ground truth on every run: no cached DAG,
no trust in a prior run, no trust in stub prose.
- **The base** is `origin/<trunk>` after a fetch, or the scope's local branch where `/plan` §6.10
  collects the work there. It is the base for every check here and every lane in §6; a lane that needs
  a local-only base stays on this machine.
- Claimed "done" / "already exists" ⇒ content-grep the base (done means written). Claimed "missing" ⇒ same grep (landed ≠ absent).
- Claimed touch-set ⇒ derive the real one by grepping the code the task names
  (files, tables, protos, routing keys). The derived set wins on conflict.
- Claimed blocker ⇒ verify it still blocks — a gate may have been passed
  since the stub was written. Claimed independence ⇒ verify nothing landed
  since that couples it.
- External gates (vendor sandboxes, credentials, prod state) that cannot be
  verified read-only from here: classify on recorded evidence (progress
  files, git log since the claim date) and stamp the verdict
  `UNVERIFIED-EXTERNAL` — visible in the output, never silently trusted.
- All checks read-only and bounded; estimate a sweep's cost before running it
  wide.

**4.1 Classify every task** into exactly one of:
- `HUMAN-GATED` — needs an action only Alex can take (credential/sandbox
  renewal, prod decision, sign-off), with the gate CONFIRMED still unmet per
  4.0. Surfaced in the plan; NEVER dispatched to a worker pane. The DRIVER
  runs its credential-free parts (inventories, config drafts, read-only
  probes) and surfaces only the true gate to Alex. A worker cannot ask
  anyone, so a human-gated task parked in a worker pane just blocks where
  nobody sees it.
- `BLOCKED` — a verified edge to an incomplete task (see 4.2).
- `READY` — all edges verified satisfied, no human gate.

**4.2 Build the dependency DAG.** Edges come from, in order of authority:
1. Repo-derived touch-set overlap (per 4.0): any overlap ⇒ same partition
   (serialized), never parallel branches over shared files.
2. Domain ordering rules (always edges, even when every document is silent):
   emitter before consumer; schema leads code; gRPC implementer leads caller.
3. Stub/index dependency claims — only those that SURVIVED 4.0 verification.
4. **Uncertain ⇒ serialize.** Refuse-to-parallelize is the default verdict;
   a pair joins the parallel set only when disjointness is SHOWN.
5. **Shared interface ⇒ the contract is written first (Alex, 2026-11-16).** Two lanes with
   disjoint files can still meet at an interface: one emits an event the other consumes, one
   serves a route or gRPC method the other calls, both write rows another reads. For each such
   pair the dispatch plan names the interface and pins its contract — shape, states,
   idempotency, failure semantics — in the brief of BOTH lanes, before dispatch. No contract
   pinned ⇒ serialize the pair. Lanes with no shared interface need nothing here. Why: the
   go-live retro's largest theme (≥ 46 h) was lanes dispatched before the state contract was
   settled, so each review round found holes in patches on patches.

Every entry in the output carries its evidence (`evidence: <grep/commit/
check, or UNVERIFIED-EXTERNAL>`) so the verdict is auditable.

Start from `/plan` §6.10's `next-work.py --scope <folder>`: it reads the same records and names what is
parked and for which card. Its answer is a hypothesis too (4.0). Work it lists as `AHEAD` may be
dispatched only as `/plan` §6.11 rules, with "built ahead of <card>, never merged before the answer" in the brief.

**4.3 The dispatch set** is the DAG's ready frontier, capped (§6). Everything
else is listed with the edge or gate that excludes it — exclusions are part
of the output, not silent.

## 5. Evaluate, present the plan, then dispatch

**5.0 Is concurrency even worth it?** Before presenting anything, judge the ready
frontier (§4.3). If it is empty or holds a single unit — everything else
serialized, human-gated, or blocked — parallelism buys nothing here. Say so and
bail to sequential; do NOT dispatch:

```
CONCURRENCY — <scope> @ <repo>
Not worth parallelizing: <one-line reason, e.g. "only 91.2 is ready; 91.1 human-gated, rest serialized on shared touch-set">.
Recommend: run this with /plan sequentially.
```

**5.1 Where does this run — recommend each lane's machine and account.** Two
machines (this MacBook Air and homelab2026) and two accounts per seat (Alex's and
integrations — dev-workbench `config/accounts/accounts.tsv`; scope 3). The driver
decides it (`/plan` §6.10) and shows it in the §5.2 plan, never silently.
1. **Facts — a script, not a guess:** `~/Projects/ai-skills/scripts/placement.py
   recommend --seat <opus|codex>`. It reads the usage herdr-usage merges from both
   machines (`~/.cache/herdr-usage/merged.json`, schema 1), checks each machine answers
   (`herdr --machine`) and each account's login is live there, and ranks by headroom.
   An inferred window (its reset passed since the last fetch) or one older than 15 min
   is unknown headroom, not free headroom, and the output says so; an unreachable
   machine, a dead login or an exhausted seat is never recommended. The `glm` seat bills
   OpenRouter, not an account — place it on CPU alone.
2. **Judgment on top:** job size and duration (a long or CPU-heavy lane — Go/Node
   builds, DB suites — goes to the box, which lifts the MBA's CPU cap, §9.3); what Alex
   has said he is doing (leaving or moving the MBA within hours ⇒ long jobs off the MBA;
   do not ask when he has said nothing); spread a train across accounts rather than
   draining one. Ties go to the account's home machine (the script already orders them).
3. **Box gates — check before recommending the box:** its ai-skills clone must have every commit
   of origin/main, or its lanes run old rules. `placement.py recommend` and `herdr-ui.py --machine
   … start` ask origin and refuse a clone that is behind or cannot be checked, printing the
   command that fixes it. Give Alex that command, or place the lane here; never pull that clone
   yourself, a session there may be using it. Then the repo: the box builds from its own clone,
   so the commit the lane's brief builds on must be on origin. That base is
   `origin/<trunk>` for a fresh lane — which passes by construction — or the driver's
   HEAD / scope branch when the lane needs work not yet on trunk; check the real one:
   `placement.py check-base --repo <repo> --base <that commit>` (exit 1 ⇒ place the lane
   locally — never push yourself). Then fetch the box's clone, quoting
   the command so `~` expands on the box: `ssh <box> 'git -C ~/<repo path under $HOME>
   fetch -q origin'`.
4. **Seat — the cheapest that can do the lane** (`herdr` §6.2). A lane that applies a
   known pattern goes to `sonnet`; `opus` only when the brief needs judgment, and the
   plan line says why. When `placement.py` shows both Claude accounts low, offer
   `codex`/`glm` for the mechanical lanes instead of draining the last headroom.
5. **Show it:** every lane line in the §5.2 plan carries `machine=` and `account=` with
   the deciding reason, and any unknown headroom is stated, not hidden. An override
   from Alex ("lane 2 local") moves that lane, now or after it started.

**5.2 Otherwise, print the plan and dispatch it.** Print this shape, then go on to §6 —
no question, no flag:

```
CONCURRENCY PLAN — <scope> @ <repo>
ready frontier (cap N):
  <task>  seat=<seat>  machine=<host>  account=<display>  (<why: headroom / size / plans>)
          branch=concurrency/<scope>-<task>  worktree=<path>
          pane name: <task>
excluded:
  <task>  HUMAN-GATED: <what Alex must do>
  <task>  BLOCKED by <task>: <edge reason>
  <task>  SERIALIZED with <task>: <shared touch-set>
```

Refuse-to-parallelize (§4, rule 4) still governs what reaches the frontier. Invoking
`/concurrency`, or driving a scope that calls for it, is the authorization to dispatch; the
printed plan is what Alex can stop or change, at any time.

## 6. Dispatch (3x2 panes per lanes tab, 4-6 working agents — §9.3)

Per partition, in this order:
1. **Claim the lane's fixed slot** (Alex, 2026-11-16): `~/Projects/ai-skills/scripts/lane-slot.py
   claim <repo> a<N> --branch concurrency/<scope>-<task> --base <the base, §4.0>`, where `a<N>` is
   any slot of that repo not in use. Each repo keeps six reusable worktrees
   `<repo>.lanes/a1..a6`, trusted once by `pretrust.py` (Alex runs it per repo per machine), so
   no lane meets the folder-trust dialog; the claim refuses a slot still holding uncommitted or
   unpushed work. A seventh concurrent writer on the same repo, or a repo not yet pre-trusted, falls
   back to a worktree of its own (`herdr` §3) and its trust dialog. No `--env` for any seat (the
   glm override is inline in its launch command; `herdr` §6).
2. **Deliver the brief, and gate the launch on it:** `~/Projects/ai-skills/scripts/lane-brief.py
   put [--machine <host>] --dir <briefs dir> <files…>` copies and reads every file back by sha256; launch only
   on exit 0. A plain `scp` whose exit is ignored started a WellMed 231 lane on a brief that was not there.
3. **Launch the seat's command (§3)** under the placed account, `claude-<account>` / `codex-<account>`:
   `~/Projects/ai-skills/scripts/herdr-ui.py [--machine homelab2026] start "<task>" --scope <scope>
   --cwd <slot folder> [--workspace <id there>] -- <command>` (`--workspace`: `herdr` §5). It opens, names and claims the lane's place in the `<scope> lanes`
   tab, then runs the command, and prints the lane's address; `herdr` §5 has the layout, what a
   start guarantees and its exits (4 = past the limit: start it on the other machine, or leave it queued).
   claude/glm workers append `--dangerously-skip-permissions` (`herdr` §4: clears the
   fresh-worktree trust dialog + tool prompts; safe via worktree +
   no-push isolation). Never on the driver.
3b. **Add seat, branch and account to the log** (Alex 97) — `~/Projects/ai-skills/scripts/dispatch-log.py --scope <scope>
   --task <task> --seat <seat> --branch <b> --worktree <w> --pane <id> --machine <host> --account <key>
   --status dispatched` (in the app `--terminal <id>` for `--pane <id>`). The start already made the terminal a
   lane's, helper, review and fix ones included: a lane that follows `/plan` Phase 0 and tries to
   register as the driver is refused (exit 3) until `herdr-ui.py close` releases it. A `done` or
   `failed` record does not. Who may pass `--driver` is `/plan` §5.8.2.
4. First instruction in every dispatched prompt: the task brief, then: commit locally when done; NEVER push,
   NEVER open a PR, NEVER merge; end by running
   `~/Projects/ai-skills/scripts/lane-signal.py done <run> <task> <one-line result>` as a tool
   call, then printing `PARTITION-DONE <task>` for the human reading the pane. The file is the
   signal; the printed line is courtesy (§7.1). A headless seat (`claude -p`, `codex exec`) is
   launched inside `lane-signal.py run <run> <task> -- <command>` instead, so its exit writes
   the file.
   Every seat additionally gets the §7.2 in-pane reporting instruction
   (`GATE-PASSED` / `GATE-BLOCKED` / `FIX-DONE` printed in its own pane, **never
   SendMessage**), and every brief includes: "If you need a helper terminal or a review, run
   `~/Projects/ai-skills/scripts/herdr-ui.py start "<name>" --over --cwd <folder> -- <command>`
   (prints its address) — never `herdr pane split`, a new tab or a new
   workspace, and never close a pane."
   Every brief also carries the decision-packet rule (§7.2.1): "At a choice that neither
   this brief nor the scope answers (`/plan` §6.9 says what counts; a changed screen, table or
   contract does not), run `~/Projects/ai-skills/scripts/packet.py new --door one-way …`,
   then print `PARKED <id>`, do what is left of this brief that needs neither the answer nor a code
   commit in this checkout, and stop — no commits outside `plans/` until the reply
   arrives. If it is cheap to undo: `--door two-way`, print the card, continue."
   Every brief also carries the output rule (`herdr` §6.2): "Keep tool output small —
   every token you read is re-read on every later turn. Run tests and lint with
   quiet or failures-only flags and pipe through `| tail -40`; grep logs instead of
   printing them; read files by line range; never dump a full suite, diff or lint
   report."
   Every brief whose lane tests, builds or lints also carries: "Run anything over 30 seconds, and
   every test that needs Postgres or RabbitMQ, through `~/Projects/ai-skills/scripts/heavy.py
   [--db 16] [--mq] -- <command>`. Start no test containers yourself. A last line `THE QUEUE
   FAILED` (exit 75) is no test result: run it again. If your call times out, run the same command again to rejoin the
   job." The full rule is `/plan` §6.3.1.
   A brief never contains the driver registration (`dispatch-log.py --status driver`) or
   `--driver`: a lane neither registers, merges nor posts (Alex 97).

**Placed on the box** (`machine=homelab2026`), steps 1–4 change only in where they
point — `herdr` skill §6.1 has the mechanics:
- every `herdr-ui.py` command carries `--machine <host>`, and every address comes from its output
  (ids are per server: the box has its own `w1:p1`);
- `--cwd` = the checkout's whole path on the box (`~` would be this machine's home) and
  `--base` = the origin ref §5.1 step 3 checked, not always `origin/<trunk>`;
- step 3b's record goes to the box's own log (`ssh <host>
  ~/Projects/ai-skills/scripts/dispatch-log.py …`, same flags), where the start claimed the lane;
- the box runs its own clones at the same `$HOME`-relative paths, ai-skills included
  (`~/Projects/ai-skills`, which the brief's helper line calls). No
  lane starts there while that clone is behind origin/main (§5.1 step 3).

## 7. Supervision & coordination

**7.1 State layer (all seats)**
- PRIMARY wait for every seat is the lane's **signal file**, not printed text (2026-11-16):
  `lane-signal.py wait <run> --lane <task>=<address> … [--machine homelab2026]` as a background
  job. It returns one line per event — `DONE`, `BLOCKED`, `IDLE-NO-SIGNAL` (idle past
  `--idle-min` with no file: read the pane, the lane may have finished and paraphrased its
  ending, or be waiting on something), `TIMEOUT` — and the driver re-arms it for the rest.
  Regex waits on printed markers missed paraphrased endings (a fix writer sat finished for 3 h,
  go-live retro 2026-11-03) and fired on markers quoted in the prompt; keep
  `herdr-ui.py wait <lane> --regex "PARKED |GATE-BLOCKED"` only for the content markers below,
  never as the completion signal. A parked lane never prints `PARTITION-DONE` until it
  resumes and finishes, so a wait on that marker alone sleeps through its question. State waits are
  secondary: a finished turn reads `done`, and `idle` once someone has looked at the pane.
  `herdr-ui.py wait <lane>` returns on `idle`, `done` or `blocked`.
- On `blocked`: tell Alex the lane's name and its last visible lines; do not answer another
  agent's permission prompts on its behalf.
- Read output with `herdr-ui.py read <lane>`.
- Record every terminal state with `dispatch-log.py … --pane <id> --status done|blocked|failed
  --tail "<lines that prove it>"`. That is the task's outcome; the pane stays a lane's until freed.

**7.2 In-pane status markers (all seats) — no SendMessage**
Workers report by PRINTING a marker line in their own pane; the supervisor reads
panes. Workers never `SendMessage` the supervisor.

> **Corrected 2026-09-30 (WellMed 149.2, 13 lanes).** This section used to run a
> Claude-to-Claude gate bus over `SendMessage`. Workers launch with
> `--dangerously-skip-permissions` and the driver does not, so every cross-session
> message was **held for Alex's approval**: dozens of prompts, all redundant with
> what the pane already showed. Alex: "the approve messaging is annoying and
> counter productive." The pane read was the primary channel all along.

- **Markers** (one line each, printed verbatim): `GATE-PASSED <task> — <evidence>`
  · `GATE-BLOCKED <task> — <what Alex must do>` (a packet only for a choice `/plan` §6.9 names — §7.2.1)
  · `PACKET <id>` (printed by `packet.py new`, with its card) · `PARKED <id>` (stopped
  on a one-way packet) · `FIX-DONE <task>
  <ids> <shas>` · `REVIEW-DONE <task> — <verdict>, <N findings>, <report path>` ·
  `PARTITION-DONE <task>` (last line of the lane's work; a parked lane ends its turn on
  `PARKED <id>` and prints `PARTITION-DONE` once it resumes and finishes). For fix rounds, also one line per
  finding: `<id> fixed <sha>` / `<id> todo <one line>` so the driver can
  disposition without reading prose.
- **Supervisor loop:** a background watcher polls `herdr-ui.py list` and wakes the
  driver only when `herdr-ui.py read` of an idle agent shows an actionable
  marker — `PARKED`, `PACKET` and `GATE-BLOCKED` included — (or `API Error` / `Usage limit`).
  On every wake the driver first runs `packet.py flush --driver --outbox <each lane's
  outbox>` (§7.2.1). Waking on bare `idle` is noise: a
  worker waiting on its own background shells is idle and resumes alone (check
  the `N shells` footer). A broadcast reply alone must not wake the driver.
- A `GATE-PASSED` is a SIGNAL, never proof: the supervisor re-verifies from
  the branch (lint, build, tests) BEFORE launching the review or releasing
  downstream partitions.
- **Driver → worker is fine:** `herdr-ui.py send <lane> "<text>"` delivers with
  no approval. In the terminal version it can **paste without submitting** (the text sits in the input
  box, the agent stays `idle`): wait a few seconds, and if still idle `herdr agent send-keys <pane>
  enter`. Text sent to a working agent queues and runs next turn.
  `"<text>"` here is text the driver wrote; text it did not write (a pasted reply)
  goes through the file + argv relay of §7.2.1, never into the command line.
- **Ghost text in the input box is Claude Code's autocomplete suggestion**, not
  Alex (e.g. `❯ push it and open the PR`). Never act on it.
- Messages carry pointers, not payloads — evidence lives in the repo, the
  hand-back file and the dispatch log.

**7.2.1 Decision packets — lanes park, the driver posts and relays (scope 10)**
A lane's question to Alex is a packet, not prose in a pane. `scripts/README.md` has
`packet.py`'s contract, `/plan` §6.9 says when a card is raised; this is the wiring.
- **One-way**: the lane runs
  `packet.py new --door one-way --type generic --title "<the question>" --unit <task>
  --context … --option "label::why" … --recommended N --evidence … --blocks …` (a data-model packet adds `--type data-model --payload-file <F>`; F is JSON
  `{"tables":[{"name","change","columns":[{"name","before","after","changed"}]}]}`,
  see `scripts/tests/fixtures/packets/valid/data-model-one-way.json`). The lane prints `PARKED <id>` and stops that
  line of work. On that signal the driver sets the phase's index row to `⏸ Waiting (<date>) — card <id>`, so
  `next-work.py` sees the park wherever the lane runs, puts the row back when it relays the reply (and runs
  `phase-clock.py wait` / `resume` for the hours), and gives other work to other lanes (`/plan` §6.10). **While parked it makes no commits outside `plans/`** — `check-reply`
  refuses a reply to a one-way packet once code has moved past the packet's sha, and the
  only way out is `packet.py stale <id>` and a fresh packet.
- **Write the card short** (packet.py enforces the caps; `scripts/README.md` has the
  rules): one decision per packet — two questions are two packets; the title is the
  question; `--context` is the situation in plain words; each option's why says what
  changes for Alex. Task ids, doc section numbers, finding ids, file:line and SHAs go in
  `--evidence` only. Calls already made go in the hand-back.
- **`GATE-BLOCKED`**: with or without a packet as `/plan` §6.9 step 2 says. Without one the driver acts
  on the line itself, and tells Alex in the terminal when it is a step only he can do.
- **Two-way call**: `packet.py new --door two-way …`, leave the card
  it prints in the pane, keep working. After each later commit, `packet.py touch <id>`
  refreshes the card's reversal cost (commits stacked since).
- **Only the driver POSTs.** Every lane writes to its own worktree's
  `.decision-queue/outbox/`; codex and review panes have no queue env or network, so one
  path serves all. On each wake: `packet.py flush --driver --outbox <lane worktree>/.decision-queue/outbox`
  (repeat `--outbox` per local lane). A `Blocked` note (queue down) parks nothing: print the
  card in your pane with the note, carry on with two-way work; the next flush re-sends.
- **Box lanes: run packet.py ON the box, over ssh (MBA → box only, never the reverse).**
  A box lane's outbox is on homelab2026 and packet.py has no remote transport. Flush with
  `ssh <box> 'cd <remote worktree> && ~/Projects/ai-skills/scripts/packet.py flush --driver'`
  — no `--outbox`: it resolves to that worktree's own outbox. The driver still initiates
  every POST; the box reaches the queue on its own tailnet, so `DECISION_QUEUE_URL` must
  be set in the box's ssh environment. Never pass a local-looking `--outbox` path for a
  box lane: `flush` silently skips a configured outbox that does not exist and reports
  nothing sent.
- **Reading a flush (local or box).** Act on every `Skipped:` / `Held:` / `Blocked:` /
  `Conflict:` / `Rejected` line `flush` prints, and on a `flush: … nothing sent` line
  (on a box that means the ssh env lacks `DECISION_QUEUE_URL`). Nothing else to check:
  the `FLUSHED <n>` count is not a signal (already-sent packets are skipped, so `0` is
  normal while a lane stays parked).
- **Reply path.** Alex pastes the prefilled reply (opens `[lane <m>/<w>/<a> <id>]`) into
  the driver's pane. **The pasted text never appears in shell source** — not quoted,
  not piped from `printf`, not `"$(cat …)"`: any command line that contains it is
  re-parsed by a shell, and `$(…)`, backticks or a stray quote in a reply then run or
  break on the driver's machine. Instead:
  1. Write the reply verbatim to a file outside the repo (the session scratchpad),
     `<file>`, with the file-writing tool — no shell involved.
  2. Check it from the file: `packet.py check-reply --outbox <that lane's outbox>
     --lane <m>/<w>/<a> --reply - < <file>`. Box lane:
     `ssh <box> 'cd <remote worktree> && ~/Projects/ai-skills/scripts/packet.py check-reply --lane <m>/<w>/<a> --reply -' < <file>`,
     so the lane's own HEAD is checked on the box; the remote command is fixed text and
     the reply crosses ssh as stdin bytes. Take `--lane` from the `reply:` line the lane
     printed in its OWN pane under `PACKET <id>` — never from the pasted text, which is
     what is being checked. A refusal goes back to Alex verbatim; nothing is relayed.
     An empty or unreadable `<file>` is a refusal too (no lane tag) — fail closed.
  3. On `OK`, relay with the text as an argv element no shell parses:
     `python3 -c 'import os,subprocess,sys; subprocess.run([os.path.expanduser("~/Projects/ai-skills/scripts/herdr-ui.py"),"reply",sys.argv[1],open(sys.argv[2]).read()],check=True)' <lane> <file>`
     (a box pane: `"--machine","<host>",` before `"reply"`). It refuses when the tag names another
     terminal or the agent is not at its input line. `reply <lane> "<reply>"` is not the form.
     In the terminal version then check that it was submitted, as in §7.2 (+ `enter` if it still sits in the input box).

  The lane runs `check-reply` itself the same way (`/plan` §6.9 step 5), acts on the
  answer, runs `packet.py close <id>`, and resumes.
- **Any session may emit a packet** — the driver too, and a session outside
  `/concurrency`. A session Alex talks to directly is its own driver (`--driver`).
- **Seam: no `DECISION_QUEUE_URL` = today's behaviour.** Packets still land in the
  outbox and `flush` sends nothing; the driver asks Alex the parked lane's question
  inline, numbered, as it always has. It relays his answer as the card's prefilled
  reply (tag from the lane's own `reply:` line) through the file + argv relay above, so
  the lane still runs `check-reply`
  and `close`. A machine with no queue address has no cards, so its lanes close without any setting (`herdr` §5).

**7.3 Per-partition review gate — a fresh, VISIBLE pane, before close**
Every partition's work runs through `/review` BEFORE it is accepted or landed —
the cheapest defense against drift (learned live 2026-08-24: on 91.4 the review
caught a DB-password-in-logs leak, a NOT_SERVING deploy outage, and a §4.9
zero-cost-basis silent defeat that build/test/disjointness passes all missed).
- The review is its OWN named herdr pane (`<task> review`, `herdr` §2),
  NOT a hidden background subagent — a subagent buries the verdict in a
  transcript file and defeats the fresh-context-and-visible property that makes
  the gate honest (corrected live 2026-08-24). It reports its verdict as an
  in-pane `REVIEW-DONE` marker like any seat (§7.2).
- It is READ-ONLY (`/review` never commits), so it rides the SAME worktree as
  the partition it reviews — that is where the branch/diff lives — and never
  needs its own worktree. It runs AFTER that partition's writer is done, so a
  reader and a writer are never live in one tree at once.
- The WORKER does not self-review; the fresh pane does. The supervisor still
  re-verifies from the branch (§7.2) before landing — the review verdict is a
  signal, not the land decision.
- Findings feed the fix→re-review loop: dispatch a fix writer into the
  partition's worktree (one writer at a time), then re-review in a fresh pane,
  then land. The fix writer is a **fresh session** given the finding ids and the
  report path, never the original worker re-prompted: its context already holds
  the whole partition, and every fix turn would re-read it (`herdr` §6.2).
- **A finding is fixed when its test fails on the old code, not when a commit names its id**
  (Alex, 2026-11-19). For every bug finding, the fix brief requires a red-then-green proof:
  run the new or changed test against the pre-fix commit, show it failing, then show it passing,
  and paste both tails into the hand-back. The driver checks the proof before the PR. A finding
  whose fix demand is a runtime check ("run it through the real resolver", "one staging check")
  is open until that check is done.
- **The re-review is not optional.** When a fix changes query or logic shape (more than a comment,
  test or rename), a fresh pane re-reviews the fix commits before landing. Why: on WellMed 230.4
  the lane's hand-back said the `emr_YYYY` resolver path was unverified, and review r1-03 asked
  for a test through the real resolver. The fix writer added a table alias the resolver drops
  and labelled its test "honest" without registering the resolver. The driver counted the
  finding as fixed by its id and merged on green. The result was a pharmacy frontline 500
  (42P01) on dev, which blocked the team for 2 days.
- **"Unverified" in a hand-back is an open item, not prose.** Each one goes on the merge gate
  (§8). It is closed by evidence. Only one that blocks nothing may go to `TO-DO.md` instead, by the
  driver's decision (`/plan` §6.10), which the phase report names.
- **Fix-until-SHIP lanes — the loop runs in the lane, not through the driver** (Alex, 2026-11-20).
  Relaying every review to a new fix writer by hand made the driver the bottleneck: WellMed 231's
  fix round 2 ran 14 fix and review cycles, each waiting on the driver to read, brief and relaunch.
  So a fix round dispatches ONE lane per repo that loops by itself:
  1. fix the findings named in its brief (red-then-green each, as above), commit;
  2. spawn the review in the next grid slot (`herdr-ui.py start "<task> review" --over --cwd . -- <seat command>`
     with `/review --scope … --unit <U> --range <its first fix>^..HEAD`, `<U>` being the unit in the
     findings' IDs: `246.4-lab-r1-01` → `246.4-lab`, `246.4-r1-01` → `246.4`. The verdict gate counts a
     `<phase>-<lane>` log as the phase's own, but takes a fix's re-review only from the log that holds its
     finding, verify-contracts.md §6.6), wait for `REVIEW-DONE`;
  3. SHIP → write the hand-back and signal `done`; findings → fix them and go to 2.
  Cap: 3 review rounds. At the cap it signals `done` with the open findings listed, and the driver
  decides, without asking (`/plan` §6.10). A one-way door still parks (§7.2.1). The driver is woken once per repo, not per finding.
  The writer stays a fresh session per round when its context passes ~60%: it signals
  `handoff`, and the driver relaunches the same brief.
- **A path audit comes before a fail-open fix** (Alex, 2026-11-20). For any fail-open, credential or
  "silently treated as absent" finding, the fix brief requires a table first, in the hand-back: every
  code path that reads the same data · how it decodes · what it does on a decode failure · what it
  does on the bad value. Every row must end "refuses". Then fix the rows that don't. Why: WellMed 231's
  LIS settings block took five fix→review cycles. Each writer fixed the named line, and the next
  review found the sibling path. The first brief that demanded the table converged.

## 8. Collection & teardown

- **Promotion after the merges**, only for a scope whose `Target end` is staging or production (or that
  names none): ask Alex "Should I run /promote to staging?" and wait for his yes (`/promote` §1). `/promote <scope> --to staging` (scope 11) picks exactly the scope's PRs per repo in tier order, waits for CI, merges
  with the review App, proves each deploy on the serving colour (chatwoot excepted: its adapter
  promotes the whole tip and prod deploys on cron, D27) and heals the ladder, then prints
  `DONE` or one `STOP` line to diagnose. The main leg is Alex's to type. A footprint that follows
  staging on a schedule (Padma) is held by a `freeze` entry in its release-control file, which Alex merges.
- Report per partition: branch, commit shas, `PARTITION-DONE` seen or not, any
  packet still open (`PARKED <id>` with no `CLOSED`), test evidence from the pane tail. Split fixed vs NOT-fixed explicitly.
- **A box lane comes home by fetch, never by push:** `~/Projects/ai-skills/scripts/
  placement.py fetch-back --repo <local repo> --machine <host> --branch <b>` copies the
  lane branch from the box's clone into the local one and reads it back. It assumes the
  box clone sits at the same `$HOME`-relative path (`--remote-url` overrides) and refuses
  to touch a local branch of that name that is checked out or has diverged. Its review
  pane (§7.3) runs on the box, in the lane's worktree, before the fetch.
- **Landing is the driver's:** onto the scope's local branch, or by PR into the development branch, as
  `/plan` §6.10 and §6.8 step 3 say. Alex is asked for no lane's merge. A lane whose progress entry says
  `HELD on card` is not landed (`/plan` §6.11).
- **Merging on green into a trunk that is not production** (a merge that deploys to production is
  Alex's own, `/plan` §6.9): green CI
  covers only what CI tests. Before each merge: every §7.3 red-then-green proof has been
  checked, every re-review is done, and every hand-back "unverified" item is closed. After
  each merge: **smoke-test dev.** Wait for the deploy (the service's image `sha-` tag changes),
  then call each changed endpoint once on a real dev tenant as a logged-in user. List routes
  and queues get the default filters, plus the case the change targets. A 5xx or an error in
  the service log means **flag it, never auto-revert** (Alex, 2026-11-19): post it at the top
  of the next update and in the review queue, and hold that repo's promotion to staging until
  it is fixed. A repo with no reachable endpoint for the change (a library, a migration-only
  change) records why it was not smoke-tested.
- **A dependent merge waits for the read-back, never for the previous command.** The consumer
  (gateway after backbone, FE after its routes) merges only after the emitter's PR reads back
  `MERGED`. Never chain merge commands with `;` in one job. On WellMed 230 (2026-11-19) the
  backbone merge job answered RED, and the gateway merge chained after it still landed, so dev
  carried routes whose RPCs were not deployed.
- A slot lane is **released, never removed**: `lane-slot.py release <repo> a<N>` detaches the
  slot at the base once the branch is landed (git says so) or the driver has abandoned it and logged why; the branch itself goes in
  the wave teardown. A fallback worktree is removed with `git -C <repo> worktree remove <folder>`
  (over `ssh <host>` for a box lane) on the same condition — worktrees with unmerged
  commits are never removed automatically.
- Teardown boundary (who tidies): an atomic-unit agent leaves its OWN pane
  open when done, and NEVER removes its worktree — a worktree with unmerged commits
  is the ORCHESTRATOR's to remove, and only after land/abandon (above). Losing
  an unlanded worktree loses work. Default: agents report and go idle; the
  orchestrator tidies panes and worktrees once it has verified and landed.
- **Closing terminals: `herdr` §5** has when a lane counts as finished, who may close it and how. Lane, review and fix
  panes stay open after their markers until the driver closes them from its own pane: a lane once it is landed, a review
  pane or a helper with `--force`. Nobody has to ask for it (Alex 2026-10-05).
- **Teardown is triggered by moving on.** When the driver has landed the phase's work and moves on, or Alex closes the
  wave or scope, it closes what is still open that way and runs (or, if auto mode refuses, hands
  over in that same reply) the teardown script below. Live and unmerged lanes stay.
- **Wave teardown = one script for Alex**, from `templates/teardown.sh.template` (`/closeout`
  §13.6a): slot releases and fallback worktrees, merged lane branches (local + origin), lane
  DBs/containers. Slot trust entries stay — they are what makes the next run prompt-free. Run it from outside the lane worktrees; never close panes from it.
- Progress log is the DRIVER's job, ALWAYS (Alex, 2026-08-24): the orchestrator
  updates the scope's `progress.md` — landed shas, review-artifact paths, what
  remains — never a spawned agent. A worker or review pane sees only its own
  partition and lacks the cross-partition + landing visibility a progress
  update needs, so a progress write it made would be partial and wrong.

## 9. Hard rails (restated so they can be quoted back)

1. Evaluate first — bail to `/plan` if parallelism isn't worth it; else print the plan and dispatch. No question, no flag.
2. Refuse-to-parallelize default; uncertainty serializes.
3. Panes: 3x2 per lanes tab, and **4-6 working agents** on the MacBook Air across all
   workspaces (Alex, 2026-12-24). 7-8 is a stopgap that warns; past 8, use the other machine or queue. More
   partitions queue for the next frontier. Two independent limits bind (WellMed
   149.2, 13 Opus lanes at once, 2026-09-29): **CPU**, where Go lint/test baselines
   drove load to ~100 on 10 cores (renice worker trees `+10`, `herdr` §7), and the
   **token budget**, where the account's usage limit was hit in ~90 minutes. A
   homelab host lifts the CPU limit but not the token limit, so stay near ~6
   unless Alex raises it, and follow the worker token rules (`herdr` §6.2: no 1M-window
   workers, one unit per session, cheapest seat, small tool output). Keep the machine awake while lanes run (`caffeinate
   -dims`): a sleep mid-turn kills in-flight responses.
4. Dispatched agents never push, never open PRs, never merge.
5. HUMAN-GATED tasks never go to a worker pane; the driver does their credential-free parts and surfaces the gate (§4.1).
6. Every dispatch and every outcome lands in the JSONL log.
7. Provider env overrides are per-pane only (`herdr` skill §6 env-leak rule).
8. Placement is the driver's and is shown in the plan (§5.1); a box lane needs
   its base on origin and comes back by `fetch-back`, never a push.

## 10. Known traps

- One git index per checkout: every WRITER partition gets its OWN worktree,
  ALWAYS — two writers in one tree corrupt the shared index, the failure this
  skill exists to prevent. One writer at a time per worktree (the worker, then
  later its fix writer). A READ-ONLY agent (a `/review` pane, §7.3) is the
  exception — it rides the worktree of the partition it reviews rather than
  taking its own. The rule is who MUTATES, not how many agents touch the tree.
- Never put `/freeze` in a dispatched brief: its state is ONE global file
  (`~/.gstack/freeze-dir.txt`), so concurrent lanes overwrite each other's
  boundary, and it doesn't govern `Bash` edits anyway. Cross-partition
  isolation is disjoint touch-sets (§4.2) + a worktree per writer (above).
- `agent wait` on a pane whose process died may hang: guard waits with a
  timeout and re-check `herdr-ui.py list`.
- codex model cache staleness: a 400 "requires a newer version of Codex"
  means upgrade the CLI (`npm install -g @openai/codex@latest`), not that the
  model id is wrong.
- GLM seat is Claude Code with a foreign model: tool-use reliability varies;
  keep its briefs mechanical and explicit.
- codex seat + git worktree: a worktree's git metadata lives in the PARENT
  repo's `.git/worktrees/…`, outside codex's writable sandbox (cwd), so
  `git commit` from a codex pane needs an approval or a sandbox config that
  includes the parent `.git` path (observed live: 91-docs worker stalled on
  "approval-backed commit pending"). Plan for it: either pre-approve, widen
  the codex sandbox for that path, or have the SUPERVISOR commit the codex
  seat's work after review.
- Pane display issues (green prose, content colors, terminfo): `herdr` §7.

## 11. Overnight tier (`--overnight`)

One overnight task per night, in the terminal version (its alarms are `herdr` commands). Same dispatch
mechanics as §6 with these deltas:

- Own worktree ALWAYS; workspace labeled `overnight <scope>.<task>`; the
  agent runs in auto mode. The server is a brew service, so the run survives
  the client window closing; morning reattach (any terminal, or phone over
  SSH) is just `herdr`.
- **Watcher pane** (split right, ratio 0.25, from the agent pane) runs both
  alarms:
  `herdr pane wait-output <agent-pane> --regex "PARTITION-DONE|PARKED "
  --timeout 43200000 && herdr notification show "overnight done or parked: <task>"
  --sound done &` — a parked lane is not `blocked` in herdr's sense, so the second
  alarm misses it. With no driver awake, its packet waits in the outbox until the
  morning flush (§7.2.1).
  `herdr agent wait <agent-pane> --until blocked && herdr notification show
  "overnight blocked: <task>" --sound request &`
- Notifications need `[ui.toast] delivery` ≠ "off" (set 2026-08-23). Toasts
  suppress while the user is actively focused (`shown:false reason:busy`) —
  correct for overnight: they fire unattended and are visible on reattach.
- Overnight relies on the in-pane markers (§7.2), the dispatch log and committed
  work. The supervising session is likely gone by morning anyway.
- Overnight briefs MAY commit locally on the partition branch (overnight is
  usually build work) — never push, never PR, never merge.
- **Morning review checklist** (before any landing decision):
  - [ ] watcher outcome + notification read
  - [ ] `herdr pane read <agent-pane> --source recent-unwrapped --lines 200`
  - [ ] `git -C <worktree> log --stat origin/<trunk>..HEAD` — every commit
  - [ ] run the partition's stated tests yourself; the agent's claim of
        green is a signal, not proof
  - [ ] append the outcome to the dispatch log
  - [ ] worktree removed only after land/abandon is decided
