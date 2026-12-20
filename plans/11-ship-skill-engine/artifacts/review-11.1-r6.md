# /review — ai-skills @ `9d972f21907afb720b7f52378ccfa0af0c032303..7e26b10a293860f347c1de2b81a7046ee772a833` (3 commits)

**Review:** `11.1-r6` · **Reviewer:** codex gpt-6.1-sol · **Passes:** engine ✓ · domain n/a — generic repo · lenses ✓
**mode: full (flag)**
**Findings:** 2 — every ID needs a disposition: `review.py dispose --scope <scope> --unit 11.1 --finding <ID> (--fixed <sha> | --rejected "<reason>" | --deferred "<TO-DO>" | --accepted "<process nit>" | --reframed "<what changed>" --commit <sha> --by judge|user)`

## BLOCKING (2)

- **11.1-r6-01** `scripts/ship.py:1058` (fail-open · reopens 11.1-r5-01) — The precheck is not bound to the approval. A push during reviewer_token() or check_locks() makes gh.approve approve the newer, unchecked head. A mocked probe using real evaluate()/run_gate() gated A, approved B, then refused B because the checkout remained at A; the approval had already been issued. Engine.approve uses the same unpinned adapter. → Pass the judged SHA from both callers into the approval adapter, bind the review with an explicit commit_id, and refuse detected head movement before approval.
- **11.1-r6-02** `scripts/ship.py:1055` (silent-failure · reopens 11.1-r5-02) — A caller-supplied relative PACKET_OUTBOX still loses packets and merged events. For example, .decision-queue/outbox is preserved verbatim, and packet.py resolves it inside its disposable-worktree cwd. Forced cleanup then deletes the only queued copy when delivery is unavailable. The read-only path probe confirmed this destination. → Resolve the supplied outbox to an absolute path against the invocation directory before forwarding it; preserve the original environment value for restoration.

## SHOULD FIX (0)


## NOTE (0)


## Checked and clear

Confirmed the exact three-commit range and HEAD; read all touched files and relevant adjacent call paths., 11.1-r5-03: per-repo gh_account overrides the global account before lock acquisition., 11.1-r5-04: unsuccessful release of a still-owned lock produces STOP instead of success., 11.1-r5-05: README library signatures and driver-registration requirements match HEAD., Manually inspected changed test hunks for gate relaxation; checked shell arguments, value handling, local maxima, dirty comments and changed documentation claims., Fourteen filesystem-independent tests passed; five changed Python files compiled in memory; git diff --check passed.

## Not applicable

Project-specific domain rules: generic repository., SQL, ORM queries, schema changes and data repairs., Async endpoints, frontend rendering and keyboard navigation., Cross-language coercion, time-window calculations and release packaging., Skill frontmatter/version changes and eval preregistration paired with results., No approval-class declaration exists at the exact base.

**Verdict:** DO NOT SHIP

## Reframe

None proposed — the reviewer saw no simpler design that removes several findings.

## What this review did not cover

- Build: CLAUDE.md declares no build target.
- Full unittest verification: attempted 690 tests; 711 errors and two skips, with temporary-directory creation prevented by the read-only sandbox.
- Python lint: Ruff is not installed.
- Automated gate inventory: gstack-gate-diff cannot create its temporary index or artifact directory.
- Approval-class helper: the required invocation cannot resolve origin/<base-SHA>; the exact base was inspected manually.
- Live GitHub App authentication, approval counting, branch protection and merges were not exercised.
- Author-reported production-history and heal probes were not replayed against the external production repository.
- Live SSM/nginx/Docker and external completion-record producer interoperability were not exercised.
- Independent specialist subreviews were not run because delegation was not authorized under session instructions.

## Loop signals (printed by `record`, round 6 — the last allowed)

- `[CONVERGENCE] ai-skills round 6 of 3: STOP` — no SHIP; past the cap only blocking findings are fixable in-loop.
- `[CONVERGENCE] scripts/ship.py` drew findings in each of the last 3 rounds — a design finding, not a patch.
- `[CASCADE] scripts/ship.py` — both r6 findings sit on lines e927bbc changed for 11.1-r5-05 (lines 1055, 1058).
- `[CHAIN] 11.1-r6-01 reopens 11.1-r5-01 reopens 11.1-r4-05` — the approval-binding fix failed twice.
- Stuck packet `pk-rv-11-1-11-1-r6-stuck` written to the repo outbox (`.decision-queue/outbox/`).
- Reviewer proposed no reframe.

## Session spot-check (not the gate — confirms codex's findings against the code at HEAD)

- **11.1-r6-01 confirmed.** `scripts/ship_lib.py:1036` `approve(slug, n, token)` takes no SHA; it runs
  `gh pr review --approve`, which approves the PR's head at call time. `ship.py:1058-1062` checks the head
  (`FETCH_HEAD == headRefOid`), runs `develop_precheck`, then `reviewer_token()` + `check_locks()` before
  approving — a push in that window gets approved unjudged. `Engine.approve` (`ship.py:503-515`) keys on the
  judged head but calls the same unpinned adapter. Merge later refuses the moved head, but the approval is
  already on the PR.
- **11.1-r6-02 confirmed.** `ship.py:1055` forwards a caller-set `PACKET_OUTBOX` verbatim;
  `scripts/packet.py:164-166` takes it as `Path(env)` with no resolution, so a relative value resolves under
  the disposable worktree cwd that `ship.py`'s cleanup removes.
- **r5-03, r5-04, r5-05:** codex lists all three as checked clear.
- **Not run by this session:** the test suite (author reports 175 passed / 251 subtests) and the
  wellmed-backbone probe (author reports correct); codex's sandbox could not run tests either (tmpdir denied).
