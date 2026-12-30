# scripts/ — shared deterministic helpers

Top-level because more than one skill calls each of these (same rule as
`templates/` — see `CLAUDE.md` §3.6). Skill-private scripts stay in
`<skill>/scripts/`, e.g. `closeout/scripts/verify-archive.sh`.

**Why these are scripts and not prose.** Each replaces an instruction that told an
LLM to do something deterministic, and two of them replace instructions that had
already caused real data loss. Prose cannot enforce itself — the same reasoning
`/closeout` §14.0 already applies to its archive gate.

| Script | Replaces | Callers |
|---|---|---|
| `resolve-plans-dir.sh` | A `case` block copy-pasted into 5 skills | /scope, /plan, /prd, /closeout, /repo-cleanup |
| `claim-scope-number.sh` | "read the index, find the highest, increment" — **raced; scope 110 collided** | /scope §5.2 |
| `plans-index.py` | "append a row" with no header written — **leaked 40 untabled rows** | /scope §5.8, /plan §11.4, /closeout §13, /repo-cleanup §6; `status` runs the verdict gate before Done, `validate` catches a hand-edited Done, `gate-count` counts clean gated scopes toward the blocking flip |
| `repo-graph-snapshot.sh` | /scope §0.5.2's serial per-repo walk | /scope §0.5.2 |
| `edit-guard.py` | `python3 - <<PY` string-replaces that **no-op silently** | any scripted multi-file edit |
| `plans-folder.sh` | hand-run `mkdir`/`mv` sweep copied into two skills | /plan §2.5, /scope §5.6–5.7 |
| `context-gather.sh` | Step-0 bash blocks copied into two skills — /prd's cat'ed both indexes whole | /scope Step 0, /prd Step 0 |
| `stamp-executed-by.sh` | "derive the name, write the header" prose | /plan §3.1 |
| `card_lint.py` | raising a decision card Alex could not read cold: unexplained acronym, internal label, no consequence; also checks `schemas/card.schema.json` | `card.py raise` (scope 13.2) |
| `card.py` | a decision put to Alex in prose or lost in a terminal: raise, read, decide, close; take a scope over, end a phase; writes wait on this machine while the queue is down | /plan §6.9, /concurrency §7.2.1, /review §5.2, /promote §4.1 (scope 13.2) |
| `answer-collector.py` | an agent finding out by itself that Alex answered: a login item that types `card <id> was answered` at its input line | `login/`, below |
| `prod_yes.py` | a production run waiting at a terminal Alex is not at — its question is also a card he can press; a press or a typed line, for exactly that list | `ship.py` (scope 13.3); off unless `SHIP_PROD_CARD=1` |
| `card-hook.py` | an agent forgetting its open cards, a scope it lost or a refused write (SessionStart, UserPromptSubmit, Stop; Claude and Codex) | nothing until it is set up: the lines are in "Decision cards", below |
| `card_wait.py` | telling the phase's clock how long a card held it up; saves the waits the queue shows as over, never holds up a card | `card.py` (scope 13.2) |
| `phase-clock.py` | an agent guessing how long a phase takes, or remembering to time it — started by `stamp-executed-by.sh`, stopped by `plans-index.py status` at Done | /scope (`estimate`), /plan §3.1, §6.8, §11.4 (scope 13.0) |
| `plan-ready.py` | "if it's Draft, stop" prose: a pushed plan run by its own author is ready | /plan §5.3 |
| `next-work.py` | a driver that stops at the first parked line, or guesses what else can run | /plan §6.10, /concurrency §4.2 (scope 13) |
| `scope-end.py` | a scope that never says where it is finished | /scope §5.4 (scope 13) |
| `repo-graph-check.py` | a four-way SHA/branch classification written as steps | /plan §5.6.1 |
| `ledger-init.sh` | "copy the template, append a phase header" prose; `--repo` records the unit's base SHA for the gate | /plan §5.13 |
| `dispatch-log.py` | hand-written JSONL lines | /concurrency §6, §7.1 |
| `herdr-ui.py` | the only script that runs Herdr, in the app or the terminal version, picked from the environment. `reply` is refused unless that agent is at its input line; `close` and `name` need the terminal's own id. In the app it keeps the lanes grid itself: empty places are notices, and `close-tabs` closes the tabs without a lane. Known gap: in the app a text can reach a shell when the agent ends just before the typing; that is always reported | `port-driver.py`, `herdr-pane.sh`, `herdr-slot.py`, `lane-signal.py`, `placement.py`, `ship-handoff.py` |
| `herdr-slot.py` | the terminal version's 3x2 lanes grid, behind `herdr-ui.py start` and `close`; and the limit on working agents for both Herdrs | herdr §5, /concurrency §6 |
| `port-driver.py` | move a Claude driver, its lanes and their unsaved work to another machine and back: `plan`, `stop-lanes`, `go`; both Herdrs; never copies project memory or secret-looking files | /port-to-homelab |
| `heavy.py` | big tests and builds piling up on the laptop, and lanes starting their own Postgres — runs a command on another machine with the folder's exact files: one queue per machine, a memory limit per job, own database and broker, reattach; exit 75 with a last line "THE QUEUE FAILED" = no test result. Private config in dev-workbench, none = run here | /plan §6.3.1, /concurrency, /review, herdr |
| `heavy_vm.py` (`heavy.py vm …`) | a full or unreachable queue — one AWS machine on demand (stack `heavy-vm.yaml`, tools `heavy-vm-setup.sh`): needs a person's yes, a monthly cap, and its end arranged in AWS before it starts; ends when idle, results stay in the bucket 7 days | /plan §6.3.1 |
| `heavy-vm-gate.py` | (PreToolUse hook) a session starting that machine by itself: puts `heavy.py vm up` to the person each time, refuses lanes and subagents | dev-workbench `settings.json` |
| `close_check.py` | (library, not a CLI) what a terminal would leave behind if it were closed now: uncommitted work, open packets and cards, undelivered answers, no hand-back or done signal; what cannot be read counts as a reason | `herdr-ui.py` finished, close, close-self; `herdr-slot.py` free |
| `snapshot_lib.py` | (library, not a CLI) a working tree's exact files on another machine: tree hash without touching the index, secret-looking files left out, transfer over ssh, `Host.op` to run a script's functions there | `heavy.py`, `port-driver.py` |
| `herdr-grid-gate.py` | PreToolUse hook: refuses a raw `herdr pane split` / `tab create` / `workspace create` and names the slot command, and a raw close (`herdr pane close` / `workspace close`, `hc kill` / `rm`, `herdr-app do pane.close` …) and names `herdr-ui.py close`. Wired in dev-workbench settings.json | herdr §5 |
| `herdr-pane.sh` | the two-call pane naming rule (the second call was the recurring miss) + the grid builder | /concurrency §6, herdr §2/§5 |
| `repo-survey.sh` | default-branch + survey cascade + MERGED/LIVE shell — **its `\|\| echo main` never fell back** | /cross-repo-init §2.1–2.2 |
| `lint-skill.py` | eyeballing SKILL.md quality — CLAUDE.md §6 said "no linter currently" while the skills accreted past obey-able size | any skill edit; `/scope`, `/plan`, `/closeout` bodies |
| `resolve-identifiers.py` | grepping for a name and calling it declared — comment, fixture and sibling-service hits read as real; shell `$NAME` reads fail closed | `/verify` + `/review` local-maxima lens (scope 5 Phase 2) |
| `verify-run.py` | "it passed" as a claim — runs each finish-table row in its declared context and is the only writer of the verdict log | `/verify`, `/plan` checkpoints, `/closeout` (scope 5) |
| `verdict-gate.py` | "verify ran, so it's done" — applies §5 to the latest final verdict per owned check (range, rung, revision, disposition coverage); `--all` is /closeout's whole-scope view; `**Predates gate:**` phases exempt; advisory until 5 clean scopes | `plans-index.py status`/`validate`, `/plan`, `/closeout` |
| `finish-table.py` | a finish table typed by hand — standard rows per phase, Revision + Changelog on every change, read back through the runner's parser; approved by standing policy as written (scope 10.5) | /scope Step 5.10, /plan §5.6.2a self-heal |
| `phase-report.py` | a "1 yes" to approve a finish table nobody read — one report per phase from the records it wrote: outcome, what is not covered (weak rows included), what is next; checks, review and "decided without you" folded | /plan §6.8 step 4 (scopes 10.5, 13.0) |
| `review-mode.py` | each skill deciding lean vs full on its own — flag > `AI_SKILLS_REVIEW_MODE` > default `lean`; a bad env value is an error, never a silent lean | `/review`, `/verify` (plan 7) |
| `plans-publish.sh` | commit per task, push per phase — on a trunk every machine writes; **kalpa-docs sat 11 ahead / 21 behind** | /plan §8.5b |
| `ff-local-trunk.sh` | nothing — worktree teardown left the primary checkout's trunk behind what just merged | /closeout §13.6, herdr §3 |
| `verify_lib.py` | (library, not a CLI) one table parser, message formatter and verified JSONL appender for the verify scripts, and `capped_diff` — the one 1,500-line cap both lean bundles use | `verify-run.py`, `verdict-gate.py`, `resolve-identifiers.py`, `review.py`, `judge.py` |

**Tests:** `python3 -m unittest discover scripts/tests` from the repo root (stdlib only,
Python >= 3.9). One `test_<name>.py` per script; `_helpers.py` runs a script as a
subprocess or loads it by path. The older scripts predate the suite and are covered only
by `test_entrypoint.py`'s compile check.

## Contracts

    resolve-plans-dir.sh [path]
      stdout: absolute plans dir     exit: 0 ok · 3 unknown project · 4 dir missing

    claim-scope-number.sh <plans-dir>
      stdout: claimed integer        stderr: provenance across all four sources
      exit: 0 claimed · 2 usage · 3 records mode and the local records do not render
      Maxes over origin/main (index, archive index, folders), local index (a fresh
      `render --stdout` in records mode), scope folders, and branch names — a branch's
      number counts only if its tip has that scope folder, or a row for it in this plans
      dir's index / archive index / index-loose.md. Folder sources count directories only.
      Not atomic — nothing short of a server write is — but closes every gap that
      has bitten. Read the stderr note when local and origin disagree.

    packet.py      the questions from before the cards, until the last is closed; `new` is refused: `card.py raise`
    packet.py close|touch ID · stale ID [--force] · event --kind K [--body] [--packet-id ID]
    packet.py check-reply (--reply TEXT|--file F|-) [--lane M/W/A] · flush [--driver]   (all: --outbox DIR…)
      exit: 0 ok (a blocked POST is ok) · 1 refused / error · 2 usage
      A packet lies in `<worktree>/.decision-queue/outbox/` (self-ignoring); only a driver
      (`--driver`; who counts as one is /plan §5.8.2; refused when the dispatch log is
      unreadable — `flush --driver` then exits 1 with the reason) POSTs, and only with $DECISION_QUEUE_URL set (hard 3 s
      deadline, redirects refused, /packets and /events, idempotent on id; "sent" is a `<id>.sent` marker). A dead queue prints a `Blocked` note and exits 0;
      `flush` re-sends. 410 = the queue takes cards now: `Held`, the item is kept. Only 400/409/413/415/422 are permanent (`<id>.rejected` / `.conflict`); every other 4xx but 410 is Blocked and retried. Events of a refused packet are marked `evt-<id>.rejected`, never POSTed. To clear a marker, delete the `<id>.rejected` / `.conflict` file (and its events' `evt-*.rejected`) from the outbox. `flush --outbox DIR` on a missing DIR prints `Skipped: outbox DIR does not exist` (exit 0). check-reply refuses a missing/other-lane tag, an unknown, closed, stale or
      other lane's packet, two different tags, unreadable state, and a one-way packet whose HEAD moved. Lane identity: machine/workspace/agent from herdr env, else
      machine/repo-hash/session id ($CLAUDE_CODE_SESSION_ID); with none, check-reply needs --lane. Schema: schemas/packet.schema.json, checked by schema_check.py.

    ship-handoff.py steward|open --config SHIP.toml --repo NAME --pr N [--worktree DIR] [--launcher CMD]
    ship-handoff.py wait --pane ID --worktree DIR --pr N --scope DIR --unit N.P [--timeout MIN] [--quick-fix]
      /promote §3.2.1: a red source PR goes to the built-in /ship. open renders the steward file from
      ship.toml, starts Claude (auto mode) in a helper pane and prints `PANE <id>` + `TYPE /ship <n>`; it
      never types /ship. At most 2 handoffs per PR, counted in `<git common dir>/ship-handoff.json`.
      wait polls driver-merge check and prints `result: merge|review|alex|gave-up|timeout — <why>`
      exit: 0 ready / retry · 1 for Alex · 2 usage or unknown repo · 3 refused: nothing opened, or the
      line names the terminal that is open (Claude asks something first)

    driver-merge.py check|merge --repo PATH --pr N --scope DIR --unit N.P [--driver --method squash|merge|rebase]
      exit: 0 eligible / merged · 1 refused / not merged · 2 usage · 3 merged but not in the merge log (MERGE-UNLOGGED)
      stdout: one `[ok]`/`[FAIL]` line per condition, `verdict: ELIGIBLE|REFUSED …`, and who acts next:
      `next: merge|alex|ship|wait|review — <why>` (unclassified = alex); merge adds
      `MERGED <owner/repo>#N <sha> · <flags>`, or `NOT MERGED — <why>`, or
      `MERGED-ELSEWHERE <owner/repo>#N <sha>` (merged, but not at the checked head). It raises no card.
      /plan §6.8 step 3 (scope 10 §4.3). Merges only when ALL hold: caller is a driver
      (packet.py's driver_identity, /plan §5.8.2; an unreadable log refuses — `merge` refuses a non-driver before any
      gh call), PR open + not draft, base = `main` for kalpa-docs /
      pmg-docs / ai-skills else `develop` (anything else — a code repo's prod `main` — is refused, never
      touched), every check finished green or skipped/neutral with at least one real green run (an empty or
      skipped-only list is vacuous, refused — so a repo with no CI, pmg-docs and ai-skills today, always
      waits for a hand merge), the unit's latest review of the repo is SHIP or accepted by the user and
      saw the PR head (later commits plans/-only), every non-plans/ commit in merge-base..head sits in some
      review's base..head for the repo in the unit (else "unreviewed commits", named), verdict-gate.py
      --blocking reads `pass` (advisory, not-judged, predates or unknown = no merge), mergeStateStatus CLEAN/HAS_HOOKS (BLOCKED on
      reviewDecision REVIEW_REQUIRED with every required check satisfied, Alex 74 A: where the promote GitHub App
      (`app_lib.py`, D64) is installed for the owner, the App approves the judged head, the branch is updated when
      the base moved, the required checks are re-waited on the new head and the merge runs WITHOUT `--admin`; App
      config missing on an org owner refuses, never `--admin`. Only where the App is not installed for the owner, or
      no App is configured and the owner is a personal account: `--admin` only when
      reviewDecision is REVIEW_REQUIRED, the base's protection is EXACTLY the modelled shape — an allowlist
      (Alex 97): required checks with strict off + required reviews, every other classic setting off or
      absent, no ruleset rule but a non-strict required_status_checks or a pull_request without thread
      resolution; an unknown key, a mistyped value or no review / no required check read refuses it — and every required check of the base — classic protection and
      rulesets, both read — is present on the head (a check bound to an app, classic app_id or ruleset
      integration_id, by a check run from that app) with EVERY entry of its name SUCCESS or SKIPPED/NEUTRAL —
      head check-runs unreadable is no --admin; unreadable protection is no merge; any other BLOCKED refused).
      `gh pr merge --match-head-commit`, never `--auto`; the merge is read back as MERGED at the checked
      head (MERGED at another head is someone else's merge); a degraded review, `--admin` or a gate marker is flagged on the `MERGED` line. What the PR changes is never a condition (/plan §6.9).
      Fails closed on every gh/git error, unreadable verdict, or unknown check/merge state. A transport error
      (timeout, reset, EOF, 5xx) is not one yet: reads retry after 2, 5 and 15 s, and the approval, branch update
      and merge repeat only after a read-back shows the lost one did not land.

    plans-index.py validate <index>       exit: 0 conformant · 1 issues found
    plans-index.py next-number <index>    stdout: highest whole scope number + 1
    plans-index.py add  <index> --num --status --folder --desc [--creator] [--dry-run]
    plans-index.py move <index> --num --to {active,archived} [--folder] [--status] [--dry-run]
    plans-index.py status <index> --num --status [--skip-verify R] [--blocking|--advisory] [--dry-run]
    plans-index.py gate-count [<index>...] [--discover]  stdout: `clean gated scopes: N/5`, + REMINDER line at 5 · exit 0
      exit: 0 written · 1 gate BLOCKED (row untouched) or write did not land · 2 usage · 3 gate could not evaluate
    plans-index.py render  <plans-dir> [--stdout] [--allow-loss]   exit: 0 · 1 a rendered row lost its record, or non-scope
      content (other tables, prose) would be dropped, or the index's `**Gate mode:**` line is not in
      README.md, or a number is held by two rows (--allow-loss covers neither) · 2 not migrated.
      `--stdout` is a read: exit 0, with each lost row named on stderr
    plans-index.py migrate <plans-dir> [--branch REF [--base REV]] [--dry-run]   exit: 0 (every loose row
      and non-scope section reported; moves `**Gate mode:**` to README.md) · 2 index and README disagree on it
    plans-index.py check   <plans-dir>   exit: 0 render matches records · 1 issues (lost row, stale render, size,
      non-scope content, unmoved gate line, a number held twice)
      Records mode: plans/README.md declares `**Index render:** bot | local`. add/status/move
      then write the scope's block in its own progress.md (loose rows: index-loose.md);
      `local` re-renders after each write, `bot` leaves the index to the bot. No line =
      the index is edited in place. A number held by two rows refuses add/status/move (exit 2). `move --to archived` on kalpa-docs refuses while a
      kalpa-orchestra BACKLOG row reads scoped(N) (`--force REASON`).

    plans-publish.sh <plans-dir> -m <msg> -- <path>...
      Commits ONLY the named paths; on the repo's trunk also rebases onto origin (only if
      origin moved), pushes, retries a rejected push once, reads back with merge-base.
      Off trunk: commit only. A shared code trunk (ai-skills `main`) publishes too.
      Bot render mode: PLANS-INDEX.md and archive/INDEX.md are dropped from the paths.
      exit: 0 published / committed off trunk · 2 usage · 3 HALT — conflict or stash not
            re-applied (commit kept, nothing pushed), or repo busy / add / commit failed
            (nothing committed) · 4 not pushed (offline, auth, rejected, origin/HEAD unset)
            — commit kept, git's reason in the message

    ff-local-trunk.sh <repo> [<trunk>]      trunk default: origin/HEAD's target
      Fast-forward only, wherever trunk is checked out (primary or linked worktree), else
      the ref itself. Read back against origin/<trunk>.
      exit: 0 current or advanced · 2 usage · 3 ahead/diverged or blocked, nothing
            changed · 4 fetch failed

    plans-folder.sh <plans-dir> <folder-name> [--slug S] [--move FILE]... [--dry-run]
      exit: 0 ok · 1 a move refused (destination exists) or failed to land · 2 usage
    context-gather.sh [repo-dir]          always exit 0; `== section ==` blocks on stdout
    plan-ready.py <plan-file> [--check]     # 0 may run · 1 may not, reason on stdout · 2 usage
    next-work.py --scope DIR [--outbox DIR]... [--json]     reads records only: plan index, `**Depends on:**` lines, times.jsonl, old packets (own outbox + each named; cards: `card.py list`)
      exit: 0 something to take · 1 nothing left without Alex, or only running/stuck work · 2 usage/unreadable · 3 every phase Done
    scope-end.py <scope.md>                 # 0 names its end · 1 REFUSED, reason on stdout · 2 usage/unreadable
    stamp-executed-by.sh <plan-file> [--repo DIR]
      also starts the phase's clock; a clock failure is a warning on stderr, never its exit code
      exit: 0 stamped/unchanged · 1 write did not land · 2 usage · 3 no git user.name
    phase-clock.py estimate|start|finish <plan> · wait|resume <plan> [--card ID]
    phase-clock.py finish|show --scope DIR [--unit N.P] [--json] · history [--dry-run]     (all: [--projects DIR])
      writes <scope>/times.jsonl, only in a private repo (an unknown or public one is refused); `history` fills finished past phases once from commits
      expected = tasks x median hours per task of the last 40 finished phases, nearest half hour; 2 h without history
      exit: 0 ok or nothing to time · 2 usage · 3 not saved / unreadable record
    repo-graph-check.py <scope.md> [--projects DIR]
      exit: 0 unchanged · 1 advanced only (confirm) · 3 diverged/missing (stop) · 4 no Repo Graph table / every row skipped · 2 usage
    ledger-init.sh <folder> --plan <plan> --phase "<P>: <name>" [--slug S] [--resumed] [--repo PATH [--base REV]]...
      a worktree --repo is recorded under its main checkout's name; --base REV replaces HEAD as that repo's base
      exit: 0 ok · 1 write did not land / --repo not a git repo · 2 usage · 4 template missing
    resolve-identifiers.py --repo P (--range BASE..HEAD | --ids FILE) [--decl-repo P]... [--json]
      a Go proto message no repo tree declares is looked up in the version go.mod pins for the
      imported package (local replace, else the module cache; GOMODCACHE overrides)
      sibling checkouts beside the repo (or its primary checkout) are read by layout, one kind each:
      `*-infrastructure` for SSM declarations, `*-gateway[-go]` for routes (Fiber `Group` prefixes, `Get("")`)
      exit: 0 all resolved · 1 unresolved or unsupported · 2 usage · 3 git error / empty range
    review-mode.py [--full | --lean]
      stdout: `mode: <lean|full> (<flag|env|default>)`   exit: 0 resolved · 2 both flags / bad env value / unknown arg
    verify-run.py run|judged|finalize|log-path ...  (templates/verify-contracts.md §4)
      exit: 0 runner rows passed / recorded · 1 a row failed or refused · 2 usage · 3 malformed input / write did not land
    verdict-gate.py --scope DIR (--unit N.P | --all) [--advisory|--blocking] [--skip-verify R] [--json]
      exit: 0 pass / advisory / skipped / predates-gate · 1 blocked (--all: any block) · 2 usage · 3 could not evaluate
    finish-table.py init --scope DIR --phase N.P[=repo,...]... [--rows F] [--test-plan-owner N.P] [--predates N.P,...] [--evidence PATH]
    finish-table.py add  --scope DIR --rows F --change TEXT [--replace]
      exit: 0 written · 2 usage · 3 refused (exists / missing / would not parse — nothing written)
    phase-report.py --scope DIR --unit N.P [--plan FILE [--phase N]] [--changed "screen|data|contract: WHAT"]... [--blocked WHY] [--projects DIR] [--no-write]
      saves phase-report-<unit>.md where the verify report lives (artifacts/, or the private evidence home) and prints it;
      --phase: the end of an earlier `## Phase N` of a file with several; saved as phase-report-<unit>-p<N>.md
      --blocked: the unit stays open; `Next` says so and why, never the next plan or closeout
      a missing record says so, never zero. exit: 0 printed · 2 usage (no scope folder, or no such plan or earlier phase) · 3 not saved.
      Reads merges-<unit>.jsonl beside the verify report, which driver-merge.py appends on a merge (never another repo's merge in a public folder).
    dispatch-log.py --scope --task --status {dispatched,done,blocked,failed} (--pane | --terminal, a terminal in the app) [--machine --seat --branch --worktree --tail --log]
    dispatch-log.py --scope REPO/N --status driver --pane "$HERDR_PANE_ID"   (/plan §5.8.2: the driver registers itself; in the app without --pane)
      [--map FOLDER]: in the app, the label `planmap` and one map tab of that scope's folder beside the terminal, within 30 s.
      Run again it puts right what is missing. A failure is one line on stderr and never changes the exit code. Without it: the log only
    dispatch-log.py --scope REPO/N --task driver --status done --pane "$HERDR_PANE_ID"   (/plan §11.9: closes it)
      exit: 0 written + read back · 1 did not land · 2 usage · 3 driver registration refused.
      --pane or --terminal is required, except for a driver's own two lines in the app; machine defaults to this host. Who is a driver, and when a pane stops being a lane's,
      is /plan §5.8.2. `--status driver` refuses (exit 3) a pane a lane has, no session id, and an
      unreadable log. The driver writes a lane's record BEFORE launching it.
    herdr-ui.py [--ui app|tui] [--machine HOST] start NAME [--cwd --scope --workspace --over] -- CMD  |  name | read | send | reply | wait [--output TEXT | --regex PATTERN] | list | finished LANE [--handback FILE] [--force] | close LANE [--handback FILE] [--force]  |  close-self --scope S --report FILE  |  close-tabs [--scope --workspace]  |  terminal ARGS  |  selftest
        exit 1: refused, with the reasons (`finished`: it may not be closed) · 3: the environment names neither Herdr, or both · 4 start: past 8 working agents on the MBA (--over)
    herdr-slot.py claim [--scope --name --cwd --workspace --machine --over]  |  helper  |  free <pane> [--handback FILE] [--force]  |  status
    heavy.py [--db VERSION] [--mq] [--bring PATH]... [--history] [--timeout MIN] [--here] -- COMMAND  |  status  |  result <id> [--json]  |  cancel <id>
      exit: the command's own · 75 with a last line "THE QUEUE FAILED": no test result. A command may exit 75 itself, so programs
      read `result --json`: state done = the command ended by itself with `code`; failed, stopped, lost = it did not. `result`
      also puts --bring files into the current folder · 2 usage
    heavy.py vm up  |  vm status  |  vm down [--now]        and, once per account, in a terminal: heavy_vm.py setup
      exit: 0 done · 1 refused or failed, with the reason · 2 usage
    port-driver.py plan [--to HOST | --from HOST] [--session ID] [--repo PATH] [--skip PATH] [--with PANE] [--without PANE] [--ui tui|app]  |  stop-lanes <id>  |  go <id>
      exit: 0 ok · 1 herdr failed or refused · 2 usage · 3 no server · 4 past 8 working agents on the MBA (--over)
    herdr-pane.sh name <pane> <name> [--source SKILL]  |  herdr-pane.sh helper [--cwd DIR]  (= herdr-slot.py helper)
      exit: 0 ok · 1 herdr call failed / label not visible · 2 usage · 3 not in herdr / no server
    repo-survey.sh [repo-dir] [--no-fetch]
      exit: 0 ok · 1 not a git repo. Read-only; never checks out.

    Every writer above reads its result back from the destination before reporting
    success — a green exit is a landed write, not a printed intention (CLAUDE.md §3.6.2).

    lint-skill.py <skill-dir|SKILL.md>... [--max-body-lines N] [--no-history] [--json] [--no-notes] [--quiet]
      exit: 0 no ISSUES (NOTES allowed) · 1 ISSUES found · 2 usage/parse error
      Reads only. Each finding is `expected · found · where · next`.
      ISSUES (fail the run, deterministic): duplicate section numbers, malformed frontmatter (missing name/description,
      empty allowed-tools, name≠dir), dead renamed-skill references, agent-memory
      file citations (memory is per-cwd; CLAUDE.md §9.3).
      NOTES (advisory, never fail): growth (deletions < 20% of additions over the
      last 10 modifying commits, from git), cross-skill-duplicate (word 5-gram
      overlap between skills in one run), size (>N lines, default 250 — a hint,
      not a cap), determinism-as-prose (filesystem-mutation verbs in a fenced shell
      block), supersession sites (where a live contradiction may hide). The ISSUE/NOTE split IS the design — fuzzy checks are NOTES so the
      linter never cries wolf. Semantic contradiction detection is deferred to an
      eval pass (scope 2 §2.1). Bump the threshold only with a recorded reason.

`add` and `move` refuse to write against a non-canonical header rather than
silently appending a mismatched row. **Nothing is ever truncated** — the
Description column is Alex's console status tracker, and 3-4 sentences there is
the intended use (`markdown-style` §11.7.4). Cells past ~900 chars get a note, not
a cut. Per-plan `{N}.{P}` rows are valid (§11.7.5). Neither command ever rewrites
a row it was not asked to touch.

Canonical row shape (decided 2026-08-09):

    | # | Status | Folder | Description | Created by |

## Decision cards (scope 13.2)

The queue's `docs/card-contract.md` (v3) decides; these scripts are its agent side.

    card.py raise FILE [--ruling ID | --ask] · read ID · decide ID "DECISION" [--words -] · decide ID --merged
    card.py said ID - (his words, on stdin) · expire ID "WHY" · take-over REPO/N · phase-end REPO/N PHASE NEXT|none
    card.py list [REPO/N] · send [--wait SECONDS] · clear ID          (the head of card.py has the rest)
      exit: 0 done, or kept in the outbox and said so · 1 refused · 2 usage · 3 (raise) a ruling may fit: use it or --ask
            `send`: 1 = writes of this terminal, its scopes or its lane's scope still wait, 0 = none of those does
            (another terminal's may); a refused one is printed and stays in `list`
            `phase-end`: 1 also while it is not known to have ended; run it again before Done
      4 (raise) this machine has no queue: nothing was written, ask in the terminal
      State: ~/.local/state/decision-queue/ (mode 700): outbox/, refused/, unshown/ (words fetched, not yet printed), turns/,
             claims/ (a take-over not yet confirmed), asked/ (the turn an asker saw), queues/ (which terminal wrote to which
             queue), lock
      Queue address: $DECISION_QUEUE_URL, else ~/.config/decision-queue/url. With neither (or the one word `none` in
      that file) this machine has no queue, so `herdr-ui.py close` asks for no cards. A queue that is older than the cards has none:
      one line. An address that is wrong or does not answer, another one than the lane wrote to, or none here (`none` too) after
      something was sent from here: it refuses. A machine that has given its queue up: delete the State folder
    card.py selftest --live [--wait SECONDS]      a test card to the live inbox and back to this terminal, by the collector; then closed
      exit: 0 the whole way worked · 1 the step that failed, and whether the test card is closed · 4 no queue here
            Up to --wait (600) + 90 seconds and the closing: whatever runs it must allow that, a kill leaves the card open.
            Run it in a checkout under ~/Projects. An agent other than Claude is told only between its turns: it starts this in the
            background and ends its turn. Without --live a rehearsal on the tests' stand-in: nothing leaves the process
    answer-collector.py [--once]
    card-hook.py             the event on stdin; any failure is silence and exit 0. It runs only where these lines were added, for each of
                             SessionStart, UserPromptSubmit and Stop:
      Claude, settings.json  {"type":"command","command":"f=~/Projects/ai-skills/scripts/card-hook.py; [ ! -f $f ] || python3 $f","timeout":10}
      Codex, ~/.codex/hooks.json, then `/hooks` once to trust it
                             {"hooks":[{"type":"command","command":"python3 ~/Projects/ai-skills/scripts/card-hook.py","timeout":10}]}

A card is one JSON object, `schemas/card.schema.json`. The agent writes these; `card.py` fills in the rest:

    scope        <plans repo>/<N>; /0 = work outside any scope. With phase and task where there are any
    business     only outside a checkout under ~/Projects, which names it itself
    environment  where the choice lands · kind  decision | merge | promotion | alarm · door  one-way | two-way
    question     <= 100 characters · consequence  <= 160: what happens until he answers
    options      2 to 5 of {id, label <= 60, consequence <= 140} · recommended  an option's id
    blocks_phase true = the phase cannot go on without the answer, and the wait counts as his, not as work
    detail       {story, considered, data, images}: story is required; images are {caption, png, tenant}, png a file's path
    alert        only for production broken, data at risk or a promotion half-way · patient_details  false only if sure
                 there are none; missing counts as yes · pattern · pr  the pull request of a merge card

It must read faster than the terminal:
- One decision a card. The question is the question: no repo, branch, commit or phase number in it.
- Plain words. Task, finding and section numbers, file names and commits go in `detail` only; `card_lint.py` refuses them above it.
- Each option's consequence is what changes for Alex if he picks it, not how it is built.
- Calls already made go in the hand-back or the phase report, never on a card.
- Screens: the old and the new, same page and size, on the demo tenant. `raise` refuses an image whose `tenant` is not
  $DQ_UI_DEMO_TENANT, or any image where that is not set. It checks the declaration, not the picture.

Only Alex closes a one-way card. A two-way merge card also closes when GitHub says that its pull request is merged.
Answers are read with `card.py read`, never taken from terminal text. A production card is the exception: only the
`ship.py` run that waits at it takes its press, so never read or decide it.

The login item runs the collector from `~/Projects/ai-skills`. It needs `~/.config/decision-queue/url` (one line, the queue's
address). Restart it after an update of these scripts: it keeps the code it started with.

    Mac      mkdir -p ~/Library/LaunchAgents
             cp ~/Projects/ai-skills/scripts/login/answer-collector.plist ~/Library/LaunchAgents/
             launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/answer-collector.plist
      again  launchctl kickstart -k gui/$(id -u)/ai-skills.answer-collector
      undo   launchctl bootout gui/$(id -u)/ai-skills.answer-collector
      log    ~/Library/Logs/answer-collector.log
    Linux    mkdir -p ~/.config/systemd/user
             cp ~/Projects/ai-skills/scripts/login/answer-collector.service ~/.config/systemd/user/
             systemctl --user daemon-reload
             systemctl --user enable --now answer-collector      (once per machine: loginctl enable-linger)
      again  systemctl --user restart answer-collector
      undo   systemctl --user disable --now answer-collector
      log    journalctl --user -u answer-collector

## harness-scorecard/

    scripts/harness-scorecard/scorecard.py pull
    scripts/harness-scorecard/scorecard.py run [--since D] [--until D] [--follow-up DAYS] [--no-git] [--no-sessions]
      exit: 0 ok · 1 a step failed (named on stderr) · 2 usage

The scope-10 baseline as a re-runnable scorecard: rounds per lineage through review.py's own
functions, the effort trial on a fixed follow-up cohort, and a Δ against the last comparable run.
Aggregates only, never prompt text. Full contract: `scripts/harness-scorecard/README.md`.

## edit-guard.py

    edit-guard.py <spec.json|-> [--write] [--root DIR]
      exit: 0 all validated (applied with --write) · 1 an edit failed, NOTHING written · 2 bad spec

Ops: `replace` (exact substring, must match `count` times, default 1) · `sub` (regex,
`expect` or `expect_min`) · `cut` (from one anchor to another, optional `with`).

**All-or-nothing.** Every edit is validated against current file contents before any
write, so a partially-applied refactor never becomes the new baseline. A missed anchor,
an ambiguous one, a regex matching 0 times, or an `old == new` no-op each fail the run.

Use it instead of a `python3 - <<PY` replace whenever an edit spans multiple files or
you are about to commit the result. On 2026-08-09 three such edits reported success
while changing nothing: an anchor that ignored leading whitespace, a regex anchored to
`^### 12\\.` that skipped seven body items, and a `--folder` override writing an
invented path over a correct one. All three printed a MISS to stdout and all three were
followed by a commit. Printing is not checking.

`validate` reports as ISSUES only things that are actually broken: a
non-canonical header, mixed row widths, an unparseable `#`, or a row whose table
disagrees with where its folder sits on disk. Everything else — un-numbered
program rows (`catalog-program`, `roadmap`), per-plan rows, long descriptions — is
a NOTE. A validator that cries wolf is a validator that gets ignored, which is the
same failure as a rule nobody obeys.

## ship.py, ship_lib.py, rules_lib.py — the /promote engine (scope 11)

`ship.py` promotes exactly a list of scopes' PRs up a project's ladder (develop → staging →
main), heals the ladder back down and proves every deploy. `/promote` is its thin skill
(Claude Code reserves `/ship`). `ship_lib.py` holds the adapters (git, gh, SSM host, lock,
TOML subset, PR block); `rules_lib.py` is the branch-ruleset reader and `app_lib.py` the
promote GitHub App (reviewer identity, D64: key, JWT, installation, token, pinned approve),
both shared with `driver-merge.py`. Stdlib only.

```
ship.py init    --docs D --project P [--org O] [--gh-account A] [--check] REPO_PATH...
ship.py plan    --config ship.toml --to LEVEL [--fast] [--whole-tip] SCOPE...
ship.py run     --config ship.toml --to LEVEL [--fast] [--whole-tip] SCOPE...
ship.py resume  RUN
ship.py prblock add|set|show PROGRESS.md --repo R --pr N [--unit U --title T | --level L --value V]
ship.py unlock  --config ship.toml --force [REPO | REPO/LEVEL ...]
```

Output is one line per step — `<env> <repo> #<pr> <step> ok|fail|n/a` — then `DONE <run>`
or `STOP <run>: <reason> — then: ship.py resume <run>` (a changed intent names a new `ship.py run …` instead). `plan` prefixes its lines `plan `.
A run locks per repo and level (`refs/ship/locks/<level>`), only while it writes that level: its merge there, the
deploy proof, a heal into it. A level another live run holds is queued for: `<env> <repo> wait <run>` prints once, the take is retried
with backoff while the run's other repos go on, and it STOPs after `lock_wait_minutes` or when the holder's lock is expired. A STOP, a
crash or SIGTERM/SIGHUP releases the locks (a SIGKILL cannot — `resume` adopts them, or `unlock`); `resume` takes them again, or queues.
`unlock` frees every level of a REPO, or one REPO/LEVEL. An older engine's `refs/ship/lock` blocks every level until released.
A gh/aws call lost to transport (timeout, reset, refused, EOF, 5xx) is retried after 2, 5 and 15 s before it STOPs;
a mutation is repeated only after re-observing GitHub shows it did not land. A 4xx is never retried.
An SSM error that is not throttling, transport or "invocation not registered yet" (AccessDenied, an expired token) STOPs at
once naming the call, instead of polling to the deadline.
A PR whose `-m 1` pick conflicts is a STOP naming the PR, the level, the files and the `git cherry-pick -x` to resolve by
hand; it is never retried as its own commits. Once that resolution is on the level, `resume` (or a new
run, when the plan itself stopped) reads the PR as landed.
A hotfix the `-X ours` heal would drop is cherry-picked down first (`-x`, merges `-m 1`) in the engine's own PR
(`ship/<run>/down-<hi>-<lo>`, step `downpick`), carried like any other, then the heal runs again. It STOPs, naming the
commit and files, only when that pick conflicts, would restore an edit the higher level dropped, or its CI stays red.
`init` also reports `drift deploy proof unconfigured: <repo> <level> (<missing keys>)` for every level past the first where a repo deploys (`cd_workflow` not `"none"`, not `script`) and its deploy-proof keys are missing; it never writes deploy config, so that drift stays until the keys are filled by hand.
`proof = "workflow"` on a repo is the opt-in for one with no deploy host: `deploy ok` then means the CD run for the merge
commit succeeded, and no host is read (the journal's `proof` event says so). It is refused beside any host-proof key or
`migrates`, and per level; without it a missing host still STOPs.

A run to the last level asks for one yes, for exactly the planned list (scopes, PRs, migrations), typed
at its terminal. `SHIP_PROD_CARD=1` turns the card way on, and puts the after script into that list's hash; it is off by default, because its last review still found ways to a wrong
release and to a lost "Not now" (the contract's 13.8). On, and with a queue address set (`DECISION_QUEUE_URL` or
`~/.config/decision-queue/url`), `prod_yes.py` also raises the question as a card, and he presses there or types here. Which of the two counts, and every way to a yes, is stated once, in the queue's contract
(dev-workbench `queue/docs/card-contract.md` 13.3, 13.4 and 13.7). A card belongs to its run and ends with it: no run reads or
closes another run's. A queue that is down, slow or wrong costs one line, never the typed yes; without a terminal there is no
card and the run STOPs. A list the card cannot name exactly (a whole-tip repo, one with its own `script` or without a
production level, a path that is not plain ASCII) gets no card: one line says so, and the yes is typed.

A run keeps the ladder and each repo's GitHub name, `script` and levels from its plan, and `resume` STOPs when `ship.toml`
now says otherwise. A run planned before this was kept resumes without that check, but a yes from a card is then asked again.
`resume` first takes the run's lock, reads its journal and, with the card way on, tells its card what it decided; a journal it cannot read whole STOPs it.

Exit: 0 done · 1 STOP (or drift under `init --check`) · 2 usage. Runs journal to `$SHIP_HOME/runs/<run>/` (default
`~/.cache/ship`).

`ship.toml` (in the project's docs repo; `init` writes it and never removes a gate or tier):

| Key | Meaning |
|---|---|
| `ladder` | Branch order, default `["develop","staging","main"]` |
| `tiers` | List of repo-name lists, promoted in order (go.mod requires checked) |
| `go_module_prefix` | Module prefix that marks an intra-project go.mod require |
| `flake_signatures` | Regexes on a failed log that allow a rerun (max 2) |
| `report_checks` | Check names that never gate |
| `envs` | Level → host env name for deploy proof |
| `lock_wait_minutes` | How long a run queues for a level another live run holds before it STOPs (default 180; 0 = never wait) |
| `lock_hours` | How long a taken lock counts as live (default 12); past it a waiting run STOPs naming the holder |
| `deploy` | `hosts.<env>` (host role -> instance id, e.g. `app = "i-..."`), `roles.<role>` (`flock` — the nginx-edit lock — and `nginx_pid`), `region` (SSM region for the host's completion-record read) for the SSM proof. No default host, lock or pidfile: a deploying repo/level missing one STOPs before anything moves, naming the key |
| `repos.<name>` | `slug`, `path`, `module`, `cd_workflow`, `migrates`, `gh_account`, `script`, `proof` (`"workflow"`: no deploy host, see above), `host` (the role this repo deploys to), `flock` (this repo's nginx-edit lock when it differs from its role's — gateway-go vs wellmed-fe on one fe host), `upstream_conf` (glob of the nginx files holding this repo's upstreams), `health` (`"/path"`, `"grpc"`, or a table `{upstream = "/path" or "grpc"}` — a table selects which upstreams are this repo's and probes each its own way), `serve_port` (a fixed port with no nginx in front — wellmed-hq: replaces `upstream_conf`; no worker-start check, no lock unless this repo sets `flock`), `version_from` (`"image"`, the default: the `sha-<hex>` tag of the container behind each port; or `"health"`: the commit is the `version_field` (dotted path) of the JSON each port's HTTP health returns — wellmed-fe, wellmed-hq). Either way the served value proves the merge only as ≥ 7 hex that prefix the merge sha. `upstreams` (the upstream names to inventory — gateway-go: `["gateway_http", "gateway_grpc"]`; only these are read, and an `include` outside any upstream is then allowed; without it any include refuses; a `health` table must name exactly these). `migrates` (`"sync"` — or `true` — for a service whose tenants backbone's fan-out migrates: proves only with the D65 record's `sync = converged`; `"self"` for backbone, which migrates in a gating deploy step: proves with the record present, its `tag` the served image, and `sync = none`; any other sync value — deferred, timeout, failed, backbone_unreachable, skipped_override — waits to the deadline, then STOPs naming it). `deploy_state` (production-deploy.sh's SSM prefix, `{env}` filled; required with `migrates`). A migrating service needs `<prefix>_COMPLETE` = `{"tag","sync","epoch"}`, the deploy's one atomic completion record (D65): `sync` `converged` and `tag` the served image, read on the host in one call. Absent or malformed STOPs at once |
| `reviewer` | Optional `app_dir` (default `~/.config/promote`): the review-only GitHub App (D64). `app.json` holds `app_id`, `slug`, `owner`; the key is the macOS keychain item `promote-github-app`/`promote` or `<app_dir>/app.pem` mode 600. A one-repo `pull_requests:write` installation token is minted per run in memory; nothing here ever merges with `--admin` |
| `repos.<name>.levels.<lv>` | `gating = [...]` (explicit, never inferred at run time) or `ci = "none"`; `cd_workflow`, and the deploy keys `host`, `flock`, `upstream_conf`, `health` (plus `serve_port`, `version_from`, `version_field`, `upstreams`) override the repo's at this level (wellmed-hq: `host = "webhost"` on main) |

Paths are relative to the docs repo; `~/.config/ship/local.toml` `[paths]` overrides them
per machine. The PR block lives between `<!-- ship:prblock:begin -->` and
`<!-- ship:prblock:end -->` in a scope's `progress.md`; only `ship.py prblock` writes it.
