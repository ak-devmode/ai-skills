# Verification contracts — `/verify`, `/review` and their scripts

**Schema version:** verify/1
**Status:** Draft for approval (scope 5, Plan 5.1 Task 1.1)
**Owner:** ai-skills (public). Product specifics live in each product's private test-suite.

These are the formats every verification artifact follows, and the rules the scripts
enforce. A gate is a script, not a paragraph a skill can skip — every rule below with one
correct answer is enforced by `scripts/verify-run.py`, `scripts/verdict-gate.py` or
`scripts/plans-index.py`, and the section says which. Filled examples live in
`templates/examples/`, never inside a template.

---

## 1. Map

```
 /scope ----writes----> finish-conditions.md  (scope folder; revisioned; §3)
                               |
                               v
 verify-run.py --run ------> artifacts/verify-<unit>.jsonl   pending   (§4)
 /verify judge (codex) -> verify-run.py --judged ------->    judged
 verify-run.py --finalize -------------------------->        final
                               |
                               v
 verdict-gate.py  <---- plans-index.py status / validate     (§5)
                               |
 /review (codex) ------> artifacts/review-<unit>.jsonl       (§6, audited by /verify)
 /closeout ------------> artifacts/feature-map-handoff-<unit>.md  -> test-suite features/ (§8)
```

| # | Artifact | Writer | Readers |
|---|---|---|---|
| §3 | `finish-conditions.md` | `/scope`; `/plan` self-heal drafts it (standing policy, no approval) | `verify-run.py`, `verdict-gate.py`, `/verify`, `/closeout` |
| §4 | `artifacts/verify-<unit>.jsonl` | `verify-run.py` only (all three run states) | `verdict-gate.py`, `/verify`, `/closeout` |
| §5 | gate result (stdout + exit) | `verdict-gate.py` | `plans-index.py status`/`validate`, `/plan`, `/closeout` |
| §6 | `artifacts/review-<unit>.jsonl` | `review/scripts/review.py` (`record`, `dispose`) | `verdict-gate.py` (coverage), `/verify` (rejection audit) |
| §8 | `features/README.md` + feature files | agents in the product test-suite | `/verify`, the author's inner loop |
| §8 | `artifacts/feature-map-handoff-<unit>.md` | `/closeout` | whoever applies it in the test-suite repo, `/closeout-extended` |
| §9 | adapter CLI | the product test-suite | `verify-run.py` (through finish-table commands), `/verify` |
| §10 | every message | all of the above scripts | a teammate, or a model reading stderr |

`<unit>` is the plan number (`5.1`) — one verdict log and one review log per plan, plus one review
log per lane when the phase ran as lanes (§6.6).

---

## 2. Evidence ladder — report the rung, never a score

| Rung | Means | Typical evidence |
|---|---|---|
| 1 | said so | an agent's claim, a progress note |
| 2 | pointed at the line | file:line citation |
| 3 | showed the bad case can't happen | type, constraint, or proof by construction, cited |
| 4 | ran a script that fails loud | runner record: command, exit code, output hash |
| 5 | reproduced in the running app | runner record against a live env via the adapter |

Every row declares the rung it requires; every verdict records the rung it reached. There
is no threshold score — a rung-2 proof isn't blocked by a number, it is visibly weak.

---

## 3. Finish-condition table — `finish-conditions.md`

**Writer:** `/scope` (template `templates/finish-conditions.md.template`, through
`scripts/finish-table.py`); on an older scope with none, `/plan` drafts it from the scope's
deliverables and writes it; approved by standing policy (§3.1.1), nobody is asked.
**Readers:** `verify-run.py` (executes rows), `verdict-gate.py` (evaluates rows), `/verify`
(judges `judge` rows), `/closeout` (runs all rows).

Lives in the scope folder, never inside `scope.md` (a write-once design record).

3.1 **Header fields:** `**Schema version:** verify/1` and `**Revision:** <integer>`. Every
change to a row bumps the revision and adds a Changelog line (rev · date · change · by).
Optional `**Predates gate:** <N.P>, …` names phases already started (Done or in
progress) when the table was created (self-heal on a running scope); they own no rows, `verdict-gate.py` reports them
`predates-gate` and `plans-index.py validate` accepts their Done — a scope already in
flight is never asked to reconcile verification after the fact (Alex, 2026-09-29).
Optional `**Evidence:** <path>` names the private evidence home of a scope in a public repo (§7.4).
**Writer in practice:** `scripts/finish-table.py` (`init` with the standard rows per
phase, `add` with the revision bump) — never typed by hand.

3.1.1 **`**Approved:**`** — approved by standing policy (Alex, 2026-10-29, scope 10.5;
the human checkpoint of 2026-09-29 is retired). `init` and `add` write `rev <N> — standing
policy, <date>` for the revision they write; nobody is asked, and the gate never blocks on
this line. An older `pending` or `rev <N> — <who>, <date>` line still parses. The line's
presence marks a table under the current contract, which wants review outcomes accepted
(§6.4); a table with no `**Approved:**` line predates that and is exempt from §6.4.

3.2 **One row per check**, columns in this order:

| Column | Value |
|---|---|
| `check_id` | stable, unique, kebab-case; never reused for a different check |
| `deliverable` | the scope deliverable this proves, in words |
| `owner` | the plan that must pass it (`5.1`; a standalone plan's bare `15`), or a unit within it (`5.1/1.3`) |
| `class` | `A` behavior (runs against a product env) · `B` conformance (repo content) |
| `check` | a shell command, or the literal `judge` |
| `repo` | repo path under `~/Projects/` (`ai-skills`, `wellmed/kalpa-testsuite`) |
| `dir` | working dir relative to the repo root; `.` for the root |
| `env` | space-separated `KEY=value` pairs, or `-`; names and pointers only, never a secret |
| `timeout` | seconds, or `-` for the default 120 |
| `rung` | the minimum rung (§2) a pass must reach |
| `unreachable_ok` | `no`, or `yes: <Alex's reason>` |
| `evidence` | the artifact a pass leaves behind |

3.2.1 **A scope inside a worktree checks that worktree.** A `repo` cell names the main
checkout's path (`wellmed/kalpa-iris`), but when the scope folder itself sits in a linked
git worktree of that repo (a herdr scope under `~/.herdr/worktrees/`), `verify-run.py`,
`judge.py` and `verdict-gate.py` run and range against the worktree — matched by git
identity, never by name (`verify_lib.repo_root`). Rows naming other repos still resolve
under `~/Projects/`. No `--projects` symlink directory is needed.

3.2.2 **Verification reads git from the checkout it runs in.** `verify-run.py`, `judge.py` and
`verdict-gate.py` read a scope's records from `--scope` and read each repo from, in order: `--at
<checkout>` (gate only), `$VERIFY_AT` (all three), the scope's linked worktree (§3.2.1), the
checkout the command runs in, the main checkout — each only when it is a checkout of that repo.
An explicit checkout that does not exist, or is not a git checkout, is an error, never a
fallback. `$VERIFY_AT` may name several, `:` between them, one per repo: a unit whose PRs are open
in several repos has no single checkout that shows them all, and none could merge first. Runner, judge and gate run from the same place, so they read the same checkout: a
runner on main and a gate on the lane would pass main's evidence for the lane's code.

A lane whose reviews are recorded in the driver's scope folder, in the main checkout, runs the
gate from its own worktree and gets that checkout's answer: landed on its HEAD or on the trunk,
as §5.2.2 defines them, not "merged where it ships". The report names the checkout and branch
read for every repo (`read   <repo>: <path> (<branch>)`, in `--all` too, lifted into `/verify`'s
report header) as context, not as proof that the branch holds a fix; the ship check runs again
where the branch merges.

The squash search (§5.2.2) is bounded wherever the gate calls it: `landed_lib.CALL_BUDGET` git
calls and `TIME_BUDGET` seconds per commit (a call in flight is cut at the deadline), and after
`CAPPED_LIMIT` capped searches in a repo the rest skip it. Past the bound the commit reads as not
landed — a block, never a pass. An unmerged-fix block says so and names the remedy (run from the
checkout that holds the fix); an evidence or review-coverage block it causes reads as its usual
"outside the unit's range" or "never reviewed".

A finished `landed` answer is kept on disk in the repo's git dir
(`<git-common-dir>/ai-skills/landed-cache.json`, shared by its worktrees), keyed by the commit,
the known SHAs the repo holds and every target resolved to its commit, so a re-run against
unmoved tips skips the search. A capped answer, and one for a commit the repo lacks, is never
kept: either could change without the tips moving. `VERIFY_LANDED_CACHE=0` turns it off.

3.3 **Cell rules.** A literal `|` inside a cell is written `\|`. Commands may be wrapped in
backticks; the parser strips one pair. An empty cell is an error, not a default — use `-`
where a column allows it (`env`, `timeout`).

3.4 **Ownership.** A checkpoint runs exactly the rows its unit owns: `--owner 5.1` selects
`5.1` and every `5.1/…` row. A standalone plan's whole-number index row is gated at Done
when its table owns rows under that number. `/closeout` runs every row.

---

## 4. Verdict log — `artifacts/verify-<unit>.jsonl`

**Writer:** `verify-run.py` only — `--run` writes `pending`, `--judged` records the judge's
verdict from its output file, `--finalize` writes `final`. Every write is followed by a
read-back of the last line (the `dispatch-log.py` pattern); a write that didn't land exits
non-zero. No hand-written JSON.
**Readers:** `verdict-gate.py`, `/verify`, `/closeout`.
A table that declares a private evidence home (§7.4) keeps this log there instead.

Append-only: a failed run is never deleted, it is superseded.

4.1 **Run states.** A run is one invocation over a set of owned rows, identified by
`run_id` (`<unit>-<UTC yyyymmddThhmmss>-<4 hex>`). Its records move `pending → judged →
final`. The `final` record is **one line per run** holding every check's result, so
finalization is a single append — a run is final entirely or not at all.

4.2 **Fields common to every record:** `schema` (`verify/1`) · `ts` (UTC ISO-8601) ·
`run_id` · `run_state` · `unit`.

4.3 **`pending`** — one record per check the runner touched:
`check_id` · `deliverable` · `class` · `rung_required` · `rung_reached` (4 for a class-B
command, 5 for a class-A command, 0 when not executed) · `table_rev` · `unreachable_ok` (the
row's, as a bool) · `row` (the table row's inputs as declared — every column but `check_id`,
`evidence` and `unreachable_ok`, with the owner as its unit; `verify_lib.row_inputs`) · `repo` · `dir` ·
`env` (the row's overlay only — never the caller's environment — plus `VERIFY_UNIT` and, when
the ledger records one for the row's repo, `VERIFY_BASE`, which the runner exports so a
static command can name the unit's range, e.g. `--range $VERIFY_BASE..HEAD`) · `cwd` (resolved) · `sha`
(HEAD of the checkout the row ran in) · `dirty` (bool; `null` when git cannot tell) · `pin`
(§4.3a; `null` on a judge row) · `ran_at` (the SHA the command executed against; `null` when it
was not run) · `machine` · `job` (§4.3b) ·
`deployed_version` (class A: what the env reported;
else `null`) · `command` · `exit_code` (`null` if not run) · `duration_s` · `output_sha256` ·
`output_tail` (last 40 lines, at most 4000 chars — the evidence the judge reads) · `result` ·
`reason` · `evidence_home` (only when the table declares one, §7.4).

4.3a **Rows run at the reviewed head** (lever `pinned-sha-runner`, Alex 2026-12-20). A unit
verified after its repo moved on — merged, then other units landed on the trunk — would
otherwise be evidenced by code it never contained (WellMed 211.9 and 243.5 ran suites at
later SHAs). Per row, the runner takes its own unit's head for the row's repo
(`verify_lib.unit_heads`): the end of an explicit `--range REPO=BASE..REV`, else the range
end of the latest `review` record naming that repo in `artifacts/review-<unit>.jsonl`. A run
with no `--owner` spans units, so heads and ledger bases are resolved per row's unit. Then:
- the row runs in a detached worktree at the head, never in the checkout (scope 12.4: a checkout
  at the head once ran with its uncommitted edits, so a row could pass on code nobody committed).
  Each row gets its own, so no row sees what another left, ignored files included; it is removed as the
  row ends (a removal git refuses is a `[WARN]` naming the path). `sha` is the head and `dirty` is read
  before the row;
- a class A row runs in place when the checkout is at the head and has no uncommitted change: it
  checks a product env and may need ignored files such as logins. Otherwise it gets the worktree too;
- no review record names the repo → the same, at the checkout's HEAD, and `pin` says it is unpinned;
- a lane's review (§6.6) names the repo and no `--range` does → nothing runs (exit 3): a lane's head
  holds that lane only, and the phase's own review may predate it. `judge.py prepare` refuses a
  judge-only repo the same way;
- a `dir` that leads out of the repo → the row is not run: `inconclusive`;
- a head is named but the clone lacks it (the runner never fetches), or the worktree cannot
  be made → the row is not run: `inconclusive`, never evidence from other code.

`pin` is `{sha, source}` (plus `installed`, the deps a worktree installed): `sha` is the pinned
head, or `null`; `source` names where it came from (`review <id>`, `--range`) or why there is
none (`unpinned: …`). `judge.py prepare` reads the diff up to where this run's rows executed —
their `ran_at`, pinned or not, one per repo or it stops — so the judge and the runner see one
unit's code and a later review cannot move it; a `--range` ending elsewhere is refused. Only a
repo where no row executed (judge rows alone) falls back: the explicit `--range`, then the
unit's reviewed head, then HEAD; a head the clone lacks stops it (exit 3).

A pinned worktree installs its own deps, fresh from the head's lockfile (Alex 2026-12-21) —
never borrowed from the checkout, whose installed dir may hold another lockfile's packages or
link back into its later source (`.bin`, workspace packages, editable installs). Only for a row
that needs them: the nearest directory from the row's `cwd` up to the worktree root whose
lockfile the head tracks and whose checkout has that dep dir installed — every dep kind found
there, node and Python side by side — with the row's env (`NODE_ENV` and the like decide what
installs), for each such row. `pnpm-lock.yaml` → `pnpm install --frozen-lockfile --prefer-offline`, `package-lock.json` /
`npm-shrinkwrap.json` → `npm ci --prefer-offline`, `uv.lock` → `uv sync --frozen`. pnpm and uv
clone from their store (wellmed-fe: 6 s, ~0 MB of new disk); npm ci copies, removed with the
worktree. A failed install, or a lockfile with no installer here (`yarn.lock`, `bun.lock`,
`poetry.lock`), leaves the row unrun: `inconclusive`, with the reason. `pin.installed`
lists what ran here (a queued row's installs are in its job's log). Go needs nothing: its module and build caches are global.

A pinned worktree is gone after its row: a row whose evidence is a file it writes must write it
outside the repo, and needs `VERIFY_HERE=1` if it is long: a queued row brings back its output only (§4.3b).
Every failed row's §10 `next` line is this run's own invocation — its table,
log, `--owner` filter and `--range`s — with the row's repo's range ending at its pin, so a retry
rebuilds env, pipefail, deps and worktree, and runs the same code.

4.3b **Long rows go through the queue** (scope 12.4). A class B row whose `timeout` is more than the
default 120 s runs through `heavy.py --history` from that worktree, on whichever machine the queue
picks: Linux is the result that counts. Everything else runs here: a shorter row is not worth a slot;
a command or env naming what only this machine has (`~/`, `$HOME`, `/Users/`, `/home/`, `localhost`,
`127.0.0.1`, `aws`, `ssh`, `gh`, `herdr`, `playwright`, `e2e`: browsers are installed per version) stays; so does a row with `VERIFY_HERE=1` in its `env`,
for a need the command does not show, or a file it leaves as evidence. No heavy config on this machine: every row runs here.
- `machine` names where a row ran (`null`, like `ran_at`, if it never started), `job` the queue's id
  for it (`null` here). The job prints a line of the run's own right before the check: without it the check never
  started, whatever stopped the job, and with it the evidence is what follows. The commit the job ran must be the row's head, or the row is `inconclusive`.
- The job first removes what an earlier job left in the runner's own folder, ignored files too (Alex 2026-12-28).
- The deps §4.3a would install are installed inside the job; its limit is the row's `timeout` plus
  900 s when there are any, rounded up to a minute. Time in the queue does not count.
- The job's own record decides, not `heavy.py`'s exit code. A job that did not finish (queue failure,
  cancelled, time limit) is `inconclusive` with the reason, never a pass or a fail.

4.4 **`judged`** — one record per check the judge assessed: `check_id` · `judge` (§4.6) ·
`verdict` (`pass | fail | inconclusive`) · `rung_reached` · `reason`.

4.4.1 **Accepted nits are spot-checked inside the run** (Alex, 2026-10-18). The judge's output
(`verify/schemas/judge-output.schema.json`) carries `nit_checks`: exactly one line per finding whose
latest disposition is `accepted` (§6.2.2) — `finding_id` · `verdict` (`nit | misfiled`) · `reason`.
`judge.py record` refuses an answer that skips one or checks an ID that is not an accepted nit. A
`misfiled` line ("this is a defect") is a finding of that run, in its report; it changes no check's
verdict, is no gate block, and never triggers another verify run on its own (`verify/SKILL.md` §3.9).
The raw judge output keeps the lines; there is no separate record.

4.5 **`final`** — one record per run: `judge` · `table_rev` · `results`, a map of
`check_id → {result, rung_reached, reason}` computed by the §5.1 authority rule.

4.6 **Judge line** — exactly one of `codex <model codex reported>` ·
`claude-fallback <reason>` · `claude-lean <reason>` · `none <reason>`. `claude-lean` is the
lean mode's single Sonnet pass over a packed bundle (`scripts/review-mode.py`); like
`claude-fallback` it is never codex coverage, and the gate marks it `⚠ judge:`. The model is a family (`VERIFY_CODEX_MODEL`,
default `sol`) resolved on every call from codex's own model list to its current slug,
following retirement upgrades — never codex's floating default. Every codex failure mode
(not installed, not authed, out of credits, model unusable or unresolved, a different model
than requested, timeout, empty, refusal, malformed output) ends as a non-codex line.

4.7 **Results:** `pass | fail | inconclusive | verified-unreachable`. The runner maps exit
codes: `0` pass · `1` fail · `2` inconclusive (usage/config) · `3` verified-unreachable ·
timeout → inconclusive `timed out after <N>s` · `126`/`127` or command missing →
inconclusive `not executable: <why>` · any other non-zero → fail.

4.8 **Latest final run decides.** For each `check_id`, the most recent `final` record
that contains it is the check's verdict. A fixed failure clears by re-running; nothing is
edited.

4.9 **Lever candidates.** Each final run yields candidates: the judge's
(`lever_candidates`, each with a kebab-case `lever_id` naming the *kind* of gap), plus one
automatic candidate per `inconclusive` / `verified-unreachable` check the judge left
unnamed, keyed `<check_id minus its p<P>- prefix>-<result>` (`verify_lib.levers`, the one
implementation). `/closeout` records them through `scripts/lever-candidates.py` in a
`## Lever candidates` section of the project's `plans/TO-DO.md` (the project's private one when the
scope declares an evidence home, §7.4): one item per `lever_id`
with `Touches:` and a `Sighting: <docs repo>/<scope> · run <run_id> · <date>` line each.
The same scope and run twice is a no-op. Another run of the same scope adds a line but
never counts. The same `lever_id` from a **different scope** is the second sighting: the
item flips to `BUILD NOW`, once.

4.10 **Run cap.** A unit's fix loop stops at `VERIFY_RUN_CAP` (2) finalized runs, counted from
its verdict log's `final` lines in log order. From the 2nd run on, `judge.py report` prints
`[CONVERGENCE] verify <unit> run <n> of 2: STOP` and writes it under the report's Gate line.
`/verify` then asks before another run, unless only process nits are left (`verify/SKILL.md` §3.9). Lean and full runs count
toward the same cap. The cap stops the loop; it never changes a verdict.

---

## 5. Gate semantics — `verdict-gate.py`

**Writer:** `verdict-gate.py` (stdout table + exit code).
**Readers:** `plans-index.py status` (refuses Done on a block), `plans-index.py validate`
(fails on a Done phase row without a passing gate), `/plan`, `/closeout`.

5.1 **Authority rule** (applied at finalize, re-checked by the gate). Order results
`pass > verified-unreachable > inconclusive > fail`.
- **Runner row** (`check` is a command): final = the runner result, lowered to the judge's
  verdict if that is worse. **The judge may only downgrade.** Final rung = the lower of the
  two. With judge `none`, the runner result stands. **Exception — a declared exemption:** a
  runner `verified-unreachable` on a row whose `unreachable_ok` is `yes: <reason>` keeps its
  result and rung; the judge's verdict goes into the reason (flagged, not applied). The
  exemption is Alex's decision, and a judge that cannot reach the environment either has
  nothing to add but a flag.
- **Judge row** (`check` is `judge`): final = the judge's verdict, pass or fail. With judge
  `none`, final = `inconclusive`.

5.2 **Per owned check, the gate blocks when:**
- there is no `final` verdict for it;
- a `pending` record for it is newer than its latest `final` (an unfinished run);
- the result is `fail` or `inconclusive`;
- the result is `verified-unreachable` and the row's `unreachable_ok` is `no`;
- `rung_reached` < the row's `rung`;
- the verdict's `table_rev` differs from the table's current `Revision` and the change touched
  this row: any input in the record's `row` (§4.3) differs from the table's. A record from before
  `row` existed is compared by its own fields, and its timeout counts as unchanged only when the
  check finished inside the current one. A bump for other rows expires nothing. The base is the
  ledger's, not the row's: the range check below reads it;
- the verdict's `sha` for that repo is outside the unit's range `base..HEAD` — `base` is the
  repo's SHA recorded by `ledger-init.sh` in the phase block at phase start. A `sha` after
  `base` that landed (§5.2.2) counts as inside: the lane it was taken on was squash-merged.

**Uncommitted work is never tested** (scope 12.4; it replaces "accepted, deliberately", Alex
2026-09-26): rows run on the committed head (§4.3a), so commit before `/verify`. `dirty: true` on a
record is from before that, or from a class A row's checkout edited during the run; it is not a block.

5.2.1 **Per unit, the gate also blocks when** a repo with a recorded base has commits in
`base..HEAD` but no `review` record (§6.0) names that repo and covers the unit's first
commit on the current branch (on its lane: the first on HEAD's first-parent line, so commits a
merge of the trunk brought in are not the unit's; and "covers" is the review's range as git
reads it, `base..head`, so a review taken from that merge-in on holds the lane's earlier
commits — kalpa-iris 5.2) — or whose net diff a squash commit in the range holds (§5.2.2) —
a unit that commits must be reviewed (review 5.3-r1-03);
when a **blocking** finding's `fixed <sha>` — or any `shipped` finding's fix `via off-anchor`, which
only a reason ties to the finding (review adhoc-03); a `scaffolding` finding is capped at
should-fix by `record` and never forces a round (`review/rules/lenses.md` §7) — sits in no later review's range (a higher `r<n>`
than the finding's — an earlier review never saw the fix as a fix, review adhoc-05) of the repo
holding it (the disposition's `repo`, else the finding's) — the fixes are reviewed again (`/plan` §6.8, 5.3-r2-03),
unless the finding's review lineage (§6.2) has reached round `ROUND_CAP` (3), the lineage's latest review is not
`SHIP`, and an `acceptance` record follows the disposition: at the cap the loop stops on the user's "stop here"
(`/review` §5.1), and that acceptance stands in for the re-review — a SHIP round's standing accept never does; an `accepted` disposition (§6.2) never wants one; when any
finding's `fixed <sha>` in its own repo is an ancestor of the head its review saw — the reviewed
code recorded as its own fix (review adhoc-01); when a `fixed <sha>` has not landed (§5.2.2) in
the repo holding it — a fix on a branch that never merged (review r2-04); when git cannot count the range (a block,
never a zero); or when `artifacts/review-<unit>.jsonl` breaks §6.3: a `finding_id` with no disposition, a `fixed` without `sha`, or a `rejected`
without `reason`. Deterministic, so the gate owns it — `/verify` judges whether a rejection
was *right*, never whether one was recorded.

5.2.2 **Landed — squash and rebase merges count, unmerged work never does** (149.2: nearly
all of 430 blocks were lane work squash-merged into develop). Implemented once, in
`scripts/landed_lib.py`; pure git, never fetches. *What ships* is the repo's HEAD — the unit's
lane while it is open — or its **trunk** once merged: CROSS-REPO.md `trunk-branch:`, else
`origin/develop`, else origin/HEAD's branch (the `repo-survey.sh` cascade). When HEAD is an
ancestor of the trunk only the trunk is read. A commit F has **landed** when, in order:
1. F is an ancestor of what ships (true merge, fast-forward);
2. F's `git patch-id --stable` matches a commit after the fork point (rebase merge, cherry-pick);
3. F's own change F^..F is **contained** in a commit on the trunk's first-parent line (squash); or
4. F^..L is contained there, for a commit L the logs name that F is an ancestor of — F and what
   its lane did after it, so a fix reworked before the squash lands with the rework. Never the
   lane *before* F: a follow-up pushed onto a lane after its squash has 0% of its own change on
   the trunk and blocks, however much of its lane landed.

*Contained*: more than half of the change's significant edits (added lines in place, pure
deletions at their gap, a line with a 3-character word run) are not undone in that commit's
tree, counting only edits the fork point lacks. Majority, not all: a squashed 149.2 lane kept
96–99% (later lane commits and trunk work reworked the rest); an unmerged commit keeps ~0%. No
informative edit, a SHA the repo lacks, or a git failure is never a landing.

A **review** covers a squash commit S in the unit's range when the review's net diff
(base..head) is contained in S, and a review's head that landed (by 1–4) still bounds which
fixes it saw. Repo keys are compared through `verify_lib.canonical_key`, so a review logged as
`<repo>.worktrees/<name>` — a worktree since removed — counts for `<repo>`.

5.3 **Judge marker.** When the deciding `final` record's judge line is not `codex …`, the
gate reports `⚠ judge: <line>` and `plans-index.py status` appends it to the phase's index
status. A later final run with a codex judge clears it. The same holds for review: when the
unit has a `review` record (§6.0) with a non-codex reviewer, the gate reports
`⚠ judge: review <line>` until a later codex review *covers* it: same repo, the codex
base an ancestor of the fallback's base, the fallback's head an ancestor of the codex head.
A record without resolved `shas` cannot prove coverage and keeps the marker.

5.4 **Advisory mode** (the default until five real scopes pass cleanly — Alex, 2026-09-29;
`plans-index.py gate-count`, printed by `/closeout`, counts them and says when to flip
`GATE_MODE`): the gate prints
the same result and the same marker, and exits `0` with `ADVISORY` on the verdict line
instead of blocking. The advisory marker is a count and where the list lives —
`⚠ verify advisory: N blocked — see artifacts/verify-<unit>-report.md` (the report's
§5 *Gate blocks*; the gate command when no report exists yet) — **never the ID list**, which
for 149.2 put 9,400 characters into one PLANS-INDEX cell. `--skip-verify "<reason>"` bypasses the gate and is written into the
verdict header and the index status.

5.4.1 **Closeout view** — `verdict-gate.py --all` evaluates every gated unit in the table.
Any block is a failure whatever the mode: the scope cannot report HEALED, it still
archives, and its index row carries the printed `⚠ verify failed <check_ids>` marker.

5.4.2 **Per-graph override** — a `**Gate mode:** blocking` (or `advisory`) line in a graph's
`plans/README.md` (once its index is rendered — scope 9) or `PLANS-INDEX.md` sets the default for every scope under it; an explicit `--blocking` /
`--advisory` flag still wins. kalpa-iris runs blocking from its first scope (Alex,
2026-09-29): its code is not read by a human, so an advisory gate there is a report
nobody reads.

5.4.3 **NOT-JUDGED — a judge failure is never a block** (Alex, 2026-10-02). A judge row
whose final result is `inconclusive` because the deciding judge line is `none …` (the
judge did not run, or its answer was refused after the §3.6 retry) is reported as
`not judged`, apart from blocks. Verdict `NOT-JUDGED` when nothing else blocks. In advisory
mode it exits `0` with marker `⚠ verify not judged: <n> (<ids>)`. In blocking mode it exits
`1`, and `plans-index.py status` refuses Done: an unjudged unit is not a verified one. A
runner row's result is unaffected (with no judge it stands), and any real block wins the
verdict. `--all` lists them as `⚠ verify not judged <ids>`, never as failed. They need a
`/verify` re-run and never count toward the blocking flip. The standard
`rejections-justified` row is decided by the runner when the unit's review logs (§6.6) have no
standing `rejected` disposition: `pass`, rung 4, command `auto: …`. The judge never sees
it.

5.5 **Exit codes** for every script in this contract: `0` pass · `1` blocked / failed ·
`2` usage · `3` could not evaluate (missing or malformed input, git error) — never read as
pass.

---

## 6. Review disposition log — `artifacts/review-<unit>.jsonl`

**Writer:** `review/scripts/review.py` only — `record` (findings, from the reviewer's JSON),
`dispose` (dispositions), `accept`, and `reframe-record` (the judge's verdict). No hand-written JSON.
**Readers:** `verdict-gate.py` enforces coverage (§5.2.1); `/verify` audits every
rejection's reasoning.

Every record carries `record`: `review`, `finding`, `disposition`, `acceptance`, `reframe` or
`reframe-verdict`.

6.0 **`review`** records — one per `record` call, written even when there are no findings:
`schema` · `ts` · `review_id` · `reviewer` (judge line, §4.6) · `range` · `shas`
(`{base, head}`, the range resolved to commits at record time) · `passes` · `findings`
(count) · `verdict` · `mode` · `rules_version` (`verify_lib.RULES_VERSION`; absent = 1) ·
`continues` (optional, `record --continues`) · `round` (this review's lineage round) · `effort`
and `effort_base` (the codex tier prepare printed for the range and `effort_for`'s diff-size tier
under it — they differ under the effort trial, review/SKILL.md §5.1; null for a non-codex reviewer). `review.py` allocates the `review_id` and appends
under an exclusive lock on the log, so concurrent or clean reviews never share an ID.
**A lineage runs under its root's `rules_version`** (scope 10, decision 65): skills symlink into
the live checkout, so a session mid-review sees new scripts at cutover, and the gate and `record`
apply the rules the lineage started with. An unstamped or malformed root is version 1.

6.1 **`finding`** records keep the reviewer's raw output: `schema` · `ts` · `review_id`
(`<unit>-r<n>`) · `finding_id` (`<review_id>-<nn>`, stable for that review) · `reviewer`
(judge line, §4.6) · `range` (`{repo: "base..head"}`) · `file` · `line` · `category`
(`engine | domain | local-maxima | silent-failure | dirty-comment | doc-claim | fail-open`) ·
`group` (the domain rule section, else empty) · `severity` (`blocking | should-fix | note`) ·
`text` · `fix` · `target` · `capped` · `reopens` (only when set: the `finding_id` of an
earlier finding of the unit this one is — the original defect not fully fixed; `record` drops a
link to an unknown ID with a warning, review/SKILL.md §5.1) · `advisory` (only when set: a
`local-maxima` finding from a non-codex reviewer — logged and disposed, never a stop or a packet,
review/SKILL.md §3.5). IDs are assigned in severity order.

6.2 **`disposition`** records: `schema` · `ts` · `finding_id` · `disposition`
(`fixed | rejected | deferred | accepted | reframed`) · `sha` (required for `fixed` and `reframed`, the full
SHA) · `repo` (`fixed` and `reframed`: the repo key holding `sha` — the finding's own, or `dispose
--fixed-in`'s) · `via` (`reframe` for `reframed`; for `fixed`:
`anchor` — the commit changes the finding's file in the finding's own repo · `off-anchor` —
anything else (a test-only fix, another file, another repo), and `reason` says how it fixes
the finding) ·
`reason` (required for `rejected` and for a `fixed` via `off-anchor`; for `deferred`, a note; the link is the finding ID, which must lead an open `- [ ]` item line in the project's `TO-DO.md` as `[review <id>]` followed by the work left, and the gate rechecks that item still exists, open or closed into `archive/TO-DO-archive.md` — never on a `blocking` finding or before round 4 *of the finding's review lineage*, `review/SKILL.md` §5.1; for `accepted`, the process nit — required, never on a `blocking` finding; for `reframed`, what changed — required) ·
`by` (for `reframed`, `judge` or `user` leads it: who accepted the reframe).

6.2.1 **Rounds count per review lineage** (WellMed scope 171, 2026-10-18), not per repo and not by the
unit-wide `r<n>`. A review continues an earlier review of the same repo (its primary checkout,
worktrees included) when its range is the same or the two ranges share a commit, or when its base
is that review's head and its range contains a commit a `fixed` disposition named for a finding of
that review's lineage (a fix re-review — a base at the head alone is a lane's next unit, WellMed
171.2), or when its `review` record's `continues` names it (`record --continues`); it takes the
highest such round plus one. A range over code no earlier review covered starts at round 1. When git cannot tell whether two ranges share a commit,
it fails closed: the review continues the repo's highest round in the unit, with a `[WARN]` line.
`verify_lib.review_lineage` is the one implementation.

6.2.2 **`accepted`** is a process nit — a comment that doesn't match, a stale table, a timestamp,
doc wording — noted, never given another round. It counts as dispositioned (§6.3), the gate never
wants it re-reviewed (§5.2.1), and it is not a rejection: `rejections-justified` never audits it —
the `/verify` judge spot-checks it instead, one line inside the same run (§4.4.1).
The gate report and `review.py accept` list accepted nits apart from rejections.

6.2.3 **`reframed`** — an accepted reframe (the fresh judge's, or the user's at a `[CASCADE]` stop)
replaced the code the finding was on. Any round, any severity; `sha` is the replacing commit,
made after the finding's review. Counted like a deferral (§6.3), never audited as a rejection,
and its commit is wanted inside a later review's range (§5.2.1) — a new lineage, which the old
lineage's round-cap acceptance never stands in for.

6.3 **Coverage rule.** Every `finding_id` has at least one disposition; the latest one
decides — so a re-disposition supersedes an earlier one (`review.py misfiled` lists the
rejections that say `FIXED`), and reopens acceptance (§6.4). A `finding_id` carried by two findings blocks — one disposition must never clear two. A `fixed <sha>` commit must touch the finding's `file` in its own repo,
or carry an `off-anchor` reason, and must post-date the finding (not an ancestor of the head
its review saw; in another repo, not older than the review) — `dispose` refuses it otherwise,
at write time, and the gate blocks an `off-anchor` fix without a reason. Nothing silently
dismissed, nothing silently dropped. A re-review mints a new `review_id`; the old findings
stay.

6.4 **`acceptance`** records — the record of review outcomes: `schema` · `ts` ·
`by` · `findings` · `fixed` · `rejected` · `deferred` · `accepted` · `reframed`. Written by `review.py accept --by
<name>` — by the session under the standing policy on a SHIP (`--by "<owner> (standing policy)"`),
by the user's answer at a stop (`review/SKILL.md` §5.1) — refused while any finding lacks a disposition. Under a table
with an `**Approved:**` line (§3.1.1), the gate blocks (`review-acceptance`) when a
`finding` or `disposition` record follows the last acceptance — a new round reopens it.

6.5 **`reframe`** and **`reframe-verdict`** records (review/SKILL.md §5.2). `record` writes a
`reframe` when the reviewer's answer proposes one: `schema` · `ts` · `review_id` · `proposal` ·
`removes` (finding IDs; the answer's `#n` resolved, and unknown earlier IDs dropped with a
warning) · `deletes` (what the reviewer says it deletes). `reframe-record` writes the judge's
`reframe-verdict`: `schema` · `ts` · `review_id` · `judge` (judge line, §4.6) · `verdict`
(`accepted | rejected | not-judged`) · `reason` (one line) · `deletes` · `overturns` (the recorded
decision an accepted design overturns, else null) · `reopened_decisions` (`[{finding, decision}]`).
An `accept` with the objective unmet, no simplification, or nothing named in `deletes` is
recorded `rejected`. A `none` judge line is `not-judged`, never accepted. Neither record type
counts toward coverage or reopens an acceptance. A taken reframe is recorded on its findings as
`reframed` dispositions (§6.2).

6.6 **Lane units.** A phase run as lanes (`/concurrency`) logs each lane's `/review` under
`--unit <phase>-<lane>`: `artifacts/review-246.4-lab.jsonl` belongs to phase `246.4`. The match is
`<phase>-`, dash included, so `246.40-x` and `246.3-x` never count for `246.4`
(`verify_lib.lane_logs`, the one implementation). The gate credits a lane's reviews to the phase by
the commits they cover, as it does the phase's own (§5.2.1), and holds the phase to what each lane
log owes: dispositions (§6.3), fixes re-reviewed (§5.2.1, by a later review *in the same log* —
two logs' round numbers are not comparable), acceptance (§6.4, reported as
`review-acceptance:<phase>-<lane>`), judge marker (§5.3). `/verify` audits lane rejections and
accepted nits with the phase's own. A judge marker clears across the unit's logs, a later review being
the one with the later `ts`. `driver-merge.py` is not part of this: it wants a review in the log of the
`--unit` it is given, and refuses without one.

---

## 7. Evidence placement

**Writer:** `verify-run.py` enforces it on every write. **Readers:** anyone publishing a
verdict.

7.1 **Class-A evidence** (URLs, screenshots, command output from a product env) is written
only to the product's private location — its kalpa-docs scope folder or the test-suite
repo. `verify-run.py` refuses to write a class-A record into a repo whose `origin` remote is
on its public denylist, whose `origin` cannot be read or parsed to an owner/repo, or into a
directory that is not in a git repo (fail closed).

7.2 **Public repos hold class-B verdicts on their own content only.** A public summary of a
class-A run may carry these fields and no others: `run_id` · `unit` · `check_id` · `class` ·
`rung_required` · `rung_reached` · `result` · `judge` · `ts` · `sha`.

7.3 Never in any verdict, public or private: credentials, tokens, full request bodies, PHI,
or a tenant name. One exception: a verdict may name the product suite's own test tenant —
the one its adapter's allowlist admits for that env, which `env --json` returns as `tenant`
(§9.1). It names no other tenant. No script checks tenant names: a scope that keeps
class-A evidence carries a finish row that does.

7.4 **A public scope declares a private evidence home** (Alex, 2026-12-27). A scope folder in a
public repo whose rows are class A, or class B about another repo, has nowhere legal in itself for
its evidence. Its `finish-conditions.md` header then names a home, relative to the projects root:

```
**Evidence:** wellmed/kalpa-docs/verify-evidence/ai-skills/11-ship-skill-engine
```

- **One resolver**, `verify_lib.evidence_dir`: the declared directory, else `<scope>/artifacts`.
  `verify-run.py log-path --scope DIR --unit N.P` prints the unit's `--log` from it.
- **What moves there:** the verdict log, the judge's answers (`verify-<unit>-judge-<run_id>.json`)
  `verify-<unit>-report.md`, the phase report that quotes it (`phase-report-<unit>.md`, `phase-report-<unit>-p<N>.md`), the merge log
  (`merges-<unit>.jsonl`; without a home, a public scope folder gets only its own repo's merges) and the
  feature-map handoff (§8.3). The review log (§6), test plans and
  `closeout-prep.md` stay in the scope folder.
- **No evidence text in a public file.** A reason, finding, gap, lever, `lever_id` or command output
  read from the home is never copied into the scope folder, the public `TO-DO.md`, an index row, a
  commit message or a PR. The lever items (§4.9) and `/closeout`'s failed-check items go only to the
  project's one private TO-DO, `<parent of the home>/TO-DO.md` (`verify-evidence/ai-skills/TO-DO.md`
  above), which all its scopes share so second sightings count; the public `TO-DO.md` gets nothing, and
  sightings are never matched across the two files. `lever-candidates.py` writes both kinds of item.
- **Fail closed.** A home outside any git repo, in a public repo, in a repo whose `origin` cannot be
  read or parsed, not a plain relative path, or
  declared twice is a `[BLOCK]` with exit 3 from every script that reads or writes evidence, never a
  fallback to `artifacts/`. `run`, `judged` and `finalize` each check, before they append, that the home is still
  private and that `--log` is in it. A file is judged by its real path: a symlink out of the private
  repo is refused, for the log, the judge's answer, the report and the private `TO-DO.md`.
  A judge prompt quotes evidence too: it may sit outside git, never in a repo that is not private, nor where git fails to say which. A home that does not
  exist yet is created by the first write; on read the gate blocks (`evidence-home`).
- **Public summary.** Each `pending` record carries `evidence_home`, so `finalize` requires
  `--table` for that run and appends one line per check, with the §7.2 fields only, to
  `<scope>/artifacts/verify-<unit>-summary.jsonl`. No script gates on it. When that write fails,
  the run is already final: the same `finalize` again rewrites the run's summary lines from its
  records, with no second `final`, no rerun and nothing counted toward the run cap (§4.10).
- **One writer at a time.** The verdict log, the summary and a lever `TO-DO.md` are each read and
  written under one lock per real path, kept outside every repo (`~/.cache/verify/locks`,
  `VERIFY_LOCK_DIR` overrides). No lock, no write.
- **Writer:** `finish-table.py init --evidence PATH`. On an existing table add the one header line
  by hand: it changes no row, so the revision and approval stand. A unit already verified under
  `artifacts/` is then run again.

---

## 8. Feature map

**Writers:** agents in the product's private test-suite generate and maintain it (nobody
hand-writes it); `/closeout` writes only the handoff. **Readers:** `/verify`, and the
author's own inner loop.

8.1 **Index** — `features/README.md` (template `templates/features-README.md.template`):
one row per feature — feature · status (`roadmap · scoped · in progress · in testing ·
shipped`, as scope 5 §4.1 fixes it; `shipped` with no evidence renders `shipped (unproven)`) · last
verdict (date + rung) · file.

8.2 **Feature file** — `features/<feature>.md` (template `templates/feature.md.template`):
a header with status and last evidence, then exactly four H2s: `Sub-features` ·
`How to get to it` (user's point of view) · `Driving it with <cli>` · `Gotchas`.

8.3 **Maintenance handoff** — `artifacts/feature-map-handoff-<unit>.md` in the scope folder, or
`feature-map-handoff-<unit>.md` in the declared evidence home (§7.4)
(template `templates/feature-map-handoff.md.template`): result exactly
`clean | changed | blocked` plus the change list (feature · add/update/retire · what ·
evidence). `/closeout` never edits the test-suite; the handoff is applied in that repo or
by `/closeout-extended`.

---

## 9. Adapter — what `/verify` consumes from a product test-suite

**Writer:** the product test-suite (e.g. `kalpa-testsuite`). **Readers:** `verify-run.py`
(finish-table class-A commands call it), `/verify`.

9.1 **Commands:**
- `doctor` — checks the env is reachable and credentials resolve; message per failure.
- `env --json` — the env handle: `{name, url, tenant, credential_ref}`. `credential_ref`
  is a pointer (an SSM path, a keychain item), never the value.
- verbs — the product's journeys and probes, one subcommand each. A verb's `--json` output
  may carry `deployed_version`; the runner records it on the class-A row.

9.2 **CLI rules:** subcommands for progressive disclosure · rich `--help` · `--json` output
on every verb · `--dry-run` on anything destructive · errors per §10.

9.3 **Exit codes:** `0` pass · `1` fail · `2` usage · `3` unreachable (→
`verified-unreachable`, which passes only where the row declared `unreachable_ok`).

---

## 10. Message contract

**Writer:** every script above, plus the judge line and `plans-index.py status`.
**Reader:** a teammate who didn't ask for the gate, or a model reading stderr.

Every error, block and warning carries six fields, with actual values, never placeholders:

```
  [BLOCK] <what happened, one line>
      expected · <what should have been true>
      found    · <what was actually true — values, not adjectives>
      where    · <check_id / file:line / command / repo@sha>
      cause    · code | environment | tooling
      next     · <the exact command to run next>
      docs     · templates/verify-contracts.md §<n>
```

- Levels: `[BLOCK]` stops the gate · `[FAIL]` a check failed · `[WARN]` does not block
  (advisory mode, judge fallback) · `[ERROR]` the script could not evaluate (exit 3).
- `cause` answers the reader's first question — is this my code, or the setup? `code` = the
  change under test; `environment` = the env, network, credentials, or a missing tool the
  row needs; `tooling` = these scripts, the judge, or a malformed contract file.
- `--json` emits the same message as one object with keys `level, what, expected, found,
  where, cause, next, docs`.
- The first four fields match `lint-skill.py`'s `expected · found · where · next`; `cause`
  and `docs` are the additions. Script tests assert every emitted message carries all six.
