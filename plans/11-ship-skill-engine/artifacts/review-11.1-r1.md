# /review — ai-skills @ `5eaffc3bd8cc3b2773c1ec5b9c7d6b5e9c88f022..b59c59547b062be4805546dcda7e2d6051cfec41` (6 commits)

**Review:** `11.1-r1` · **Reviewer:** claude-fallback codex timed out · **Passes:** engine ✓ · domain n/a — generic repo · lenses ✓
**full**
**DEGRADED:** reviewer is `claude-fallback codex timed out` — not the codex gate; the gate reports `⚠ judge: review claude-fallback codex timed out` (and the index carries it) until a codex re-review of this unit.
**Findings:** 35 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 11.1 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (4)

- **11.1-r1-01** `scripts/ship.py:712` (fail-open) — branch_locked(...)[0] is None when protection/rulesets are unreadable (403, token scope); the list-comprehension treats None as falsy, so an unreadable level counts as 'not locked' and the run pushes/merges into it. rules_lib docstring says /ship STOPs. → v,why=branch_locked(...); if v is None: raise Stop(why). Siblings: every tri-state (None) return consumed in a truthiness test.
- **11.1-r1-02** `scripts/ship.py:549` (fail-open) — scripted() never calls prod_gate() or check_locks(); unit() returns at ~319 before drive(). For pmg-chatwoot at the top level the script promotes prod with no TTY yes / intent-hash (D42 bypass). → Call self.prod_gate() and self.check_locks() before running the script when lv == ladder[-1].
- **11.1-r1-03** `scripts/ship_lib.py:411` (fail-open) — Worker start is read as os.stat('/proc/<pid>').st_mtime, which is inode instantiation time (often 'now' after pgrep touched it), not process start. 'worker start > conf mtime' then always passes, even if nginx never reloaded - the deploy-proof gate is fail-open. → Use /proc/<pid>/stat field 22 / CLK_TCK + btime (or ps -o lstart=) and compare in epoch seconds.
- **11.1-r1-04** `promote/SKILL.md:58` (silent-failure) — wait-output regex only matches ^(DONE|STOP) ; pre-run STOPs print 'STOP: <reason>' (new_run, scope_rows 'no PR block', validate, make_plan, bad --to) and uncaught exceptions print a traceback. The pane wait then hangs for 7,200,000 ms after the engine already exited 1 (ship.py:960-962,937,145). → Regex ^(DONE|STOP)[ :]|Traceback; better print 'STOP <run>:' uniformly and poll pane exit too.

## SHOULD FIX (21)

- **11.1-r1-05** `scripts/ship.py:406` (engine) — gh pr merge has no --match-head-commit. prod_gate() can block minutes/hours on a TTY after CI was judged; a push to the ship branch in that window merges unchecked content to main. → Capture the head CI judged before prod_gate and pass --match-head-commit.
- **11.1-r1-06** `scripts/ship.py:647` (fail-open) — kept_edits returns None for both 'git failed' (root commit has no c^, merge-tree rc>1) and 'no significant edit'; _check returns silently (hotfix containment skipped) and landed_state reports 'absent' (re-picks landed work). → Return a distinct ERROR from kept_edits; Stop on it in _check and landed_state. Also (ship.py:640) merge-tree --write-tree needs git>=2.38: empty stdout silently skips merge-hotfix checks; and (618-622) rc==1 conflict still prints a tree with conflict-marker blobs that _check judges against - STOP/treat as owed.
- **11.1-r1-07** `scripts/landed_lib.py:244` (silent-failure) — D54 'every edit' is not met: only edits with >=3 [A-Za-z0-9_] chars are tracked (SIG) and mode-only changes produce no hunks, so a hotfix that flips an exec bit or edits short lines (`9,`, `}`) returns None and contain passes with nothing proven (repro'd). → strict mode keeping any non-blank line and mode changes; or STOP when a hotfix commit has a non-empty diff but kept_edits is empty.
- **11.1-r1-08** `scripts/ship_lib.py:411` (engine) — min() over worker start times picks the oldest worker; draining old workers after a reload keep the gate waiting until max_wait STOP. → Compare against master reload time / exclude shutting-down workers.
- **11.1-r1-09** `scripts/ship.py:505` (engine) — Only the 'mid-swap' substring (text-matched) waits. Unhealthy upstream (container still booting) and image-tag mismatch STOP immediately; on resume after a later deploy superseded sha, reports a false 'rollback'. → Typed reason codes; wait on unhealthy/mismatch until deadline; treat image whose commit has sha as ancestor as superseded.
- **11.1-r1-10** `scripts/ship_lib.py:343` (fail-open) — cd_filters returns None for valid shapes (on: [push], push: {branches: [main]}, push: # comment); None becomes deploy_expected False -> proof recorded 'deploy n/a', deploy never verified (repro'd). → None means unparseable: STOP if workflow text mentions push; only no-push workflows are n/a.
- **11.1-r1-11** `scripts/ship_lib.py:411` (fail-open) — nginx port regex matches commented and down/backup servers (spurious STOP 'serves nothing'); first docker ps line per port can pick the old container in blue-green overlap. → Strip comments, skip down/backup, match exact host port.
- **11.1-r1-12** `scripts/ship_lib.py:497` (fail-open) — sync reads DEPLOY_STATE outside the flock and not tied to the sha; a stale SYNC=ok from the previous deploy passes the migrates check. → Require sha/timestamp after CD completion, read under the flock.
- **11.1-r1-13** `scripts/rules_lib.py:225` (fail-open) — required_contexts returns req and ignores 'outside'; a required check in a ruleset/classic entry of unmodelled shape (extra key) is dropped (repro: returns ([], '')). Floor check ship.py:106-111 and init ship.py:809 then pass with a gating list missing 'ci' despite the docstring 'never names fewer'. → If any outside entry names required checks return (None, why), or collect contexts leniently from any dict entry.
- **11.1-r1-14** `scripts/ship.py:240` (silent-failure) — lock_release's bool is ignored; a failed lease release prints DONE with refs/ship/lock still held, blocking the next run up to 12h. → raise Stop on False with 'unlock --force' hint.
- **11.1-r1-15** `scripts/ship.py:927` (silent-failure) — unlock prints FAILED but returns 0; silent 0 when no lock/unreachable; unknown repo -> KeyError traceback. → Return 1 on failure; print 'no lock'.
- **11.1-r1-16** `scripts/ship.py:402` (engine) — mergeStateStatus UNKNOWN (GitHub still computing) is not in MERGE_OK, goes to admin_ok and raises a spurious STOP, possibly on prod. → Treat UNKNOWN as self.wait(...).
- **11.1-r1-17** `scripts/ship.py:377` (engine) — Both update_branch paths (377-380, 398-401) return 'wait' without self.wait(), so no deadline: if the branch never contains origin/lv the level/converge loops poll forever. → Gate with self.wait(('update',lv,repo,n),...).
- **11.1-r1-18** `scripts/ship_lib.py:297` (engine) — Lock adoption keys on run id + host only: 'ship.py resume R' while the original process still polls adopts the lock; two engines drive one run, racing pushes/merges. → Add pid+nonce to payload, adopt only if pid dead, or flock $SHIP_HOME/runs/<run>/.lock.
- **11.1-r1-19** `scripts/ship.py:555` (silent-failure) — Journal stores script out[-4000:]/err[-2000:] verbatim in default-permission ~/.cache/ship; Git.run/push put stderr (ship_lib.py:246,260) into Stop text, printed and journaled - git can echo credentialed remote URLs. → Redact ://user:tok@ and token patterns before print/journal; run dirs 0700.
- **11.1-r1-20** `scripts/ship_lib.py:198` (engine) — PR-block writes (prblock_cmd, publish) are read-whole/rewrite with open(..,'w'): no lock, no atomic rename. Concurrent /plan lanes lose rows (a PR silently not promoted); publish can drop a row added mid-run; a kill truncates progress.md. → flock read-modify-write helper shared by both, temp file + os.replace.
- **11.1-r1-21** `scripts/ship.py:966` (fail-open) — prblock add reads '' for a missing file and creates a stray progress.md (wrong cwd / typo), exit 0; the real scope never gets the row. → Require existence for add/set; show exits 2 on missing.
- **11.1-r1-22** `scripts/ship.py:973` (doc-claim) — README/docstring promise exit 2 for usage; SystemExit('msg') exits 1 (same as STOP), prblock show 'no block' is 1, and ValueError from prblock_parse/set (also in scope_rows/find_scope ~623, publish ~311) is an uncaught traceback with the lock held and no stop event. → sys.exit(2)/ap.error for usage; convert ValueError to Stop at parse sites.
- **11.1-r1-23** `scripts/ship_lib.py:153` (doc-claim) — BLOCK_SECTION text written into progress.md says '/ship updates the level cells'; the skill is /promote (template says /promote). → Replace /ship with /promote.
- **11.1-r1-24** `scope/templates/progress.md.template:1` (local-maxima · advisory (fallback reviewer)) — Template hardcodes develop|staging|main; prblock_set raises 'level not in the block' for any other ladder, --levels only applies when no block exists, and publish writes a cell for every level without checking the repo has it (ship.py:311). → Validate block levels against cfg ladder in scope_rows; skip absent levels in publish.
- **11.1-r1-25** `promote/SKILL.md:1` (doc-claim · scaffolding) — STOP table row 1 'needs #N ... add scope S' does not literally match the engine message (go.mod variant differs) and has no rows for 'no PR block', 'driver-merge refused', 'prod merge declined', 'needs Alex's yes', 'still pending after N min' - the ones Alex will hit. → Add rows matching actual messages.

## NOTE (10)

- **11.1-r1-26** `scripts/ship.py:360` (engine) — pick() returns False on an empty pick but build() ignores it and emits 'pick ok'; kept_edits None => landed_state 'absent' forever, so a PR of insignificant edits yields an empty branch, pr_create 'no commits between', repeated on every resume. → Skip such units with 'pick n/a'; return 'done' if none left.
- **11.1-r1-27** `scripts/ship.py:352` (engine) — checkout -B on the run worktree with no reset/abort carries a staged index; a kill between cherry-pick -n and commit, or mid-heal merge, makes the next pick commit absorb stray staged files under the PR author or makes checkout fail permanently (repro'd). → reset --hard, merge --abort, cherry-pick --quit (check=False) at the start of build and heal.
- **11.1-r1-28** `scripts/ship.py:454` (engine) — prod-token is the intent hash, which is also in run.json and not secret; any same-user process (incl. an agent with Bash) can write it and skip the TTY gate. → Document D42 as guarding a headless engine only, or drop the persisted token and re-prompt on resume.
- **11.1-r1-29** `scripts/ship.py:610` (engine) — merge-base picks one arbitrary base in criss-cross history; bk[0] subtraction and edit set depend on it. Also line 605: any '(cherry picked from commit)' trailer is skipped even when the source is not reachable from lower. → merge-base --all and require subtraction to hold at every base (or STOP on >1); skip only when the trailer SHA is reachable from lower.
- **11.1-r1-30** `scripts/ship_lib.py:559` (silent-failure) — rerun() ignores the gh return code and journals 'rerun ok'; a failed rerun burns one of two tries. → Stop on non-zero rc.
- **11.1-r1-31** `scripts/ship.py:878` (local-maxima · advisory (fallback reviewer)) — Scope path arguments are stored in run.json as typed; resume from another cwd cannot resolve them. Also validate() (gating/ruleset parity) is not run on resume (939), and wt/<run> worktrees are never removed after DONE (206-210); the wait deadline (213-217) lives in memory so a restart loop never STOPs. → Store absolute paths; re-validate on resume; prune worktrees on DONE; journal the deadline.
- **11.1-r1-32** `scripts/ship_lib.py:164` (silent-failure) — Literal '-' in unit/title round-trips as '-' (only level cells map '-' to ''); an empty unit is read back as '-' and passed to driver-merge as the unit (ship.py:275). → Apply the same mapping to unit/title.
- **11.1-r1-33** `scripts/tests/test_ship.py:754` (engine · scaffolding) — Several tests pass vacuously or leave gaps: malformed-block test passes because PR is '12' not '#12' (header/separator never rejected); real tty_ask (/dev/tty OSError path) never run - 'no TTY' only injects None; stale-lock tests call lock_take directly, no engine-level STOP/check_locks; crash-resume covered only after the staging merge; no tests for concurrent prblock writers, prblock CLI errors, or the scripted() prod path. → Isolate one defect per malformed case; patch builtins.open for /dev/tty; add engine-level lock and crash-point cases.
- **11.1-r1-34** `scripts/ship.py:505` (silent-failure) — obs.get('flock') raises AttributeError if serving returns None (judge_proof tolerates None); the baseline read is journaled but only its flock field used (474-481). → Guard None; compare image change or drop the baseline.
- **11.1-r1-35** `scripts/rules_lib.py:1` (engine) — INERT now duplicated in rules_lib.py and driver-merge.py; a test patching driver-merge.INERT no longer affects satisfied(). No other extraction behaviour change found. → Single definition in rules_lib; driver-merge re-exports.

## Checked and clear

rules_lib extraction vs old driver-merge: compare logic, defaults, errors and gh seam identical, SKILL.md frontmatter contract for promote (name==dir, allowed-tools, no AskUserQuestion, numbered headings), lint-skill.py promote plan scope: 0 issues, Existing suites test_ship/test_driver_merge/test_landed_lib_kept/test_landed: 78 passed, 230 subtests

## Not applicable

domain (generic repo)

**Verdict:** DO NOT SHIP

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- codex gate did not run: codex timed out at 900s, this is a claude-fallback review via three specialist subagents
- Did not execute the engine against real GitHub/nginx/docker or a TTY; deploy-proof and prod-gate findings are by reading and /tmp repros
- Findings line numbers come from subagents and may be approximate to a few lines
- No second independent family pass; no build/lint declared (.review-checks absent)
