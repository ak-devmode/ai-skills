# /review — ai-skills @ `b59c59547b062be4805546dcda7e2d6051cfec41..acbf067660fe28566e7405aa3bc93a533ee05c18` (5 commits)

**Review:** `11.1-r2` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain n/a — generic repo · lenses ✓
**mode: full (flag)**
**Findings:** 14 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 11.1 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (6)

- **11.1-r2-01** `scripts/ship.py:147` (engine) — The fallback commands interpolate PR titles using JSON quoting, which leaves shell substitutions active. A title containing $(...) or backticks executes commands when /promote runs the confirmed suggestion. A harmless probe confirmed substitution. The progress path is also unquoted. → Construct the suggested command with shlex.join over its complete argument list.
- **11.1-r2-02** `scripts/ship.py:479` (fail-open) — admin_ok discards the required checks' app bindings. ci accepts checks by name alone, so a green status from another source can authorize --admin while the required GitHub App never reported. driver-merge.py already checks these bindings. → Verify every required context and app binding on the judged head before authorizing --admin; refuse admin merging when that cannot be proven.
- **11.1-r2-03** `scripts/ship_lib.py:436` (fail-open · reopens 11.1-r1-10) — A valid indentationless event list, such as on: followed by an unindented '- push', terminates body collection immediately. cd_filters returns None, causing after_merge to record deploy n/a and skip CD and serving verification. Reproduced at HEAD. → Recognize indentationless event sequences, and STOP on unsupported event syntax instead of treating it as absence of push.
- **11.1-r2-04** `scripts/ship_lib.py:532` (fail-open · reopens 11.1-r1-12) — Parameter modification time after the merge commit does not identify this deployment. A previous deployment can finish after this merge was created, leaving SYNC=ok with sync_at > since; the current migration remains unproven but the gate passes. SYNC is also still read after releasing the host flock. → Require SYNC evidence bound to the observed deployment SHA, and collect it with the serving observation under the same flock.
- **11.1-r2-05** `scripts/ship_lib.py:600` (fail-open) — The new read helper converts config-read errors into empty text. With two matched upstream configs, an unreadable one contributes no ports while the readable one can satisfy judge_proof. A probe with readable HTTP and unreadable gRPC configs returned success, violating D58's every-upstream requirement. → Let upstream config-read errors abort the observation instead of using the permissive process-file reader.
- **11.1-r2-06** `scripts/ship_lib.py:292` (fail-open · reopens 11.1-r1-19) — Errors are truncated before Stop redacts them. When truncation removes the closing @ from a credentialed URL, the URL credential regex no longer matches. A mocked git error exposed more than 24 credential characters in the resulting STOP. Push/gh error slices and scripted output tails have the same ordering problem. → Redact complete subprocess output before applying any truncation used in messages or journal fields.

## SHOULD FIX (3)

- **11.1-r2-07** `scripts/ship_lib.py:555` (engine · reopens 11.1-r1-03) — Adding tick-resolution starttime to integer /proc/stat btime loses the boot epoch's fractional second. Workers reloaded shortly after a config write can therefore appear older than that write forever, causing a false mid-swap timeout. The current machine also exposes this fractional offset. → Convert process starts using a high-resolution realtime-to-CLOCK_BOOTTIME offset rather than integer btime.
- **11.1-r2-08** `scripts/ship.py:785` (engine · reopens 11.1-r1-24) — make_plan still queries every global ladder level for every repo. A repo legitimately lacking main now STOPs with 'lock state unreadable (Branch not found)', although validation, execution and publishing skip that absent level. The new test only removes the config entry; its fake remote still has main. → Skip branch-lock queries for levels absent from that repo's configured levels, and exercise an actually absent remote branch.
- **11.1-r2-09** `scripts/landed_lib.py:289` (fail-open · reopens 11.1-r1-07) — Raw mode tracking explicitly drops deletions with new mode 000000. Deleting an empty marker such as py.typed produces no hunks either, so kept_edits returns empty kept/lost sets even when the result restores the file. Containment therefore waives a real edit under D54. → Track deletions and represent an absent tree entry as mode 000000.

## NOTE (5)

- **11.1-r2-10** `scripts/ship.py:390` (engine · reopens 11.1-r1-26) — Empty picks now emit n/a, but build still pushes the unchanged target and unit unconditionally creates a PR. A net-empty source PR still reaches 'no commits between' and repeats that failure on resume. → Return done without creating a promotion PR when the built branch has no commits beyond the target.
- **11.1-r2-11** `scripts/ship.py:586` (engine · reopens 11.1-r1-27) — Recovery cleanup was added only to build. After interruption during a heal merge, resume can skip the already-merged promotion PRs and reach this checkout with an unfinished merge/index, leaving the run unable to resume. → Apply the isolated-worktree abort/reset cleanup before constructing a heal as well.
- **11.1-r2-12** `scripts/ship.py:696` (engine · reopens 11.1-r1-29) — The criss-cross portion remains unfixed: plain merge-base selects one arbitrary base, and _check subtracts edits present in that base alone. The trailer restriction does not resolve this ambiguity. → Use merge-base --all and STOP when multiple bases require an unsupported containment decision.
- **11.1-r2-13** `scripts/ship.py:224` (engine · reopens 11.1-r1-31) — Wait deadlines still exist only in self.deadline, which starts empty on every resume. Restarting a pending run repeatedly resets max_wait_minutes, so the stated timeout remains unbounded across restarts. → Persist the first pending timestamp for each wait key and restore its deadline on resume.
- **11.1-r2-14** `scripts/tests/test_ship.py:605` (engine · scaffolding · reopens 11.1-r1-33) — The claimed coverage fix remains partial: crash recovery is still tested only after the staging merge; no test exercises tty_ask's real OSError path or engine refusal after losing a remote lock. These omissions leave the originally named paths unverified. → Add focused TTY-error, lost-lock and interrupted-heal recovery cases in the permitted note-fix batch.

## Checked and clear

Reviewed the five requested commits at the specified HEAD, touched files, and adjacent adapter/policy code., Other prior fixes checked by inspection: scripted prod consent, merge-head pinning, unreadable git/ruleset refusal, bounded update/UNKNOWN waits, lock release/unlock reporting, per-run flock, atomic PR-block edits, missing-file refusal, usage handling, persisted-token removal, rerun errors, empty-cell normalization, and shared INERT., Modified test hunks contained no unjustified gate relaxation; dirty-comment and skill-frontmatter checks found no additional defect., Seven changed Python files compiled; four HostRead tests passed; promote skill lint and git diff --check passed.

## Not applicable

Project-specific domain rules: generic repository., SQL, ORM, database migrations and data repairs., Async endpoints, frontend rendering and keyboard-navigation tests., Release packaging and new distribution formats., Conventional build target: CLAUDE.md explicitly declares no build.

**Verdict:** DO NOT SHIP

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- Complete unittest verification: the read-only sandbox prevented temporary files/repositories; 637 tests were attempted, with 667 errors and two skips.
- gstack-gate-diff failed because temporary-index and ~/.gstack artifact writes were denied; gate hunks were inspected manually.
- gstack-approval-classes could not resolve its forced origin/<base-SHA> reference. Manual inspection confirmed no approval-classes declaration at the requested base.
- Live GitHub ruleset, merge and CD interoperability was not exercised; probes used fake responses.
- Live SSM/nginx/Docker deploy verification was not exercised against a deployment host.
- Interactive herdr-pane production confirmation was not exercised.
- Independent specialist sub-reviews were not run under the session's delegation restriction.
