# HANDBACK 11.2-locks — per-level locks that queue

1 per-level-locks fixed a082c3b, follow-up 3178a19
2 queue-instead-of-stop fixed 3178a19, follow-up c4e7778
3 promote-docs fixed 6dca2a5

## 1. Evidence

- Range f2f8c7d..HEAD. Each item's tests were red before its fix: two runs on one repo in a fixture (B's
  staging leg runs while A holds main; B waits, then finishes, when A holds staging).
- Final tree, all of `scripts/tests`: 865 passed, 2 skipped (test_ship 249, the rest 616). lint-skill on promote: 0 issues.
- `/verify` ran twice (codex gpt-6.1-sol), on the ai-skills rows of the 11.2 table with this lane's brief as the scope;
  the WellMed and infra rows were out of bounds. Both runs would block on scope-deliverables; the other three rows passed.
  Run 1 found a level finishing with its lock held and a STOP when the holder changed mid-read (fixed in 3178a19).
  Run 2, on de28ca9, found a STOP after losing the push race twice (fixed in c4e7778, red test first). **No judge has seen
  c4e7778**: the two-run cap was reached and a third run is Alex's call.
- a082c3b was committed before `/verify` ran; both runs covered it.
- Nothing was run against live GitHub or AWS.

## 2. Choices

- An expired holder is still a STOP at plan time; a live one is only named there.
- A `--whole-tip` main leg also holds the level below until its PR is open. A repo with its own `script` holds
  every level up to the target while the script runs.
- A run that STOPs on the wait cap may already have promoted its other repos. Resume continues.
- A level whose lock will not release now STOPs there, before the run moves up.

## 3. Residuals

- Run 2 wrote packet `pk-vf-11-2-11-2-20261223T123658-3bd0` (this worktree's `.decision-queue/outbox`, status open, queue
  URL set). It asks stop, one more run, or reframe about unit 11.2, but is about this lane only.
- **Pull ai-skills on every machine before two runs overlap.** An older engine does not see the level locks, and
  this one honours only the older engine's whole-repo lock.
- Anything outside this repo that reads `refs/ship/lock` must also read `refs/ship/locks/*`. Other repos were not checked.
- SIGKILL still leaves locks on the remote until `resume` adopts them, or `unlock --force` frees them (an expired lock is still held).
- `test_packet` `test_slow_drip_server…` failed once when the suite ran beside codex; it passed alone and in later runs.
