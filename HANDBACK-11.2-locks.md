# HANDBACK 11.2-locks — per-level locks that queue

1 per-level-locks fixed a082c3b, follow-up 3178a19
2 queue-instead-of-stop fixed 3178a19
3 promote-docs fixed 6dca2a5

## 1. Evidence

- Range f2f8c7d..HEAD. Each item's tests were red before its fix: two runs on one repo in a fixture (B's
  staging leg runs while A holds main; B waits, then finishes, when A holds staging).
- Final tree, all of `scripts/tests`: 864 passed, 2 skipped (test_ship 248, the rest 616). lint-skill on promote: 0 issues.
- Nothing was run against live GitHub or AWS.

## 2. Choices

- An expired holder is still a STOP at plan time; a live one is only named there.
- A `--whole-tip` main leg also holds the level below until its PR is open. A repo with its own `script` holds
  every level up to the target while the script runs.
- The first cap check STOPs only the run that waited; its other repos may already have been promoted. Resume continues.
- A level whose lock will not release now STOPs there, before the run moves up.

## 3. Residuals

- **Pull ai-skills on every machine before two runs overlap.** An older engine does not see the level locks, and
  this one honours only the older engine's whole-repo lock.
- Anything outside this repo that reads `refs/ship/lock` must also read `refs/ship/locks/*`. Other repos were not checked.
- SIGKILL still leaves locks on the remote until `resume` adopts them, `unlock --force` frees them, or they expire.
- `test_packet` `test_slow_drip_server…` failed once when the suite ran beside codex; it passed alone and in later runs.
