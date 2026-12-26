# HANDBACK 11.2-chain — red source PRs go to /ship

## 1. Items

- 1 classifier (`driver-merge.py` `next:` line, `--handoff`) fixed 1efc9e8, 8393ea2
- 1 promote §3.2 / §3.2.1 and `scripts/ship-handoff.py` fixed 9424cea
- 2 steward file generated from ship.toml fixed 9424cea
- 3 lint clean, tests fixed 1efc9e8, 9424cea

## 2. Differs from the brief: Alex types one line per red PR

/promote cannot start /ship by itself. Claude Code's docs say it "starts only from a line that you
type" and "doesn't start from `claude -p` or from a program". Sending it as keystrokes through herdr
would fake that confirmation, so the script does not. It checks the worktree, writes the steward file,
starts Claude in the pane and prints `TYPE /ship <n>`; Alex types it. Everything after that
(waiting, re-review, retry) runs without him. Same pattern as the prod leg in promote §3.3.

## 3. Why this steward form

`.claude/skills/steward/SKILL.md` in the checkout is the one project file the /ship docs name
(https://code.claude.com/docs/en/ship-command.md). It is written per handoff and hidden through the
repo's `info/exclude`, so no product repo needs a commit. ship.toml has no local CI commands, only
gating check names, so the file names the checks and points at `.github/workflows/`. A steward file the
repo already owns is never overwritten: the handoff refuses. The "never push to develop, staging or
main" line is guidance to /ship, not enforcement; branch protection enforces it.

## 4. Not proven

- No live /ship run: the lane may not touch GitHub. Real herdr and Claude startup were faked in tests.
- Built-in vs gstack `/ship`: the docs say the built-in name wins; not checked live.
- A /ship fix always needs a new `/review` before the merge (`next: review`).

## 5. Checks

- Full suite: 36 files, 795 tests green before the commits; after the last refactor only the two
  touched test files were re-run, green.
- Mutations: 7 of 8 caught; the eighth was dead code, removed in 8393ea2.
- `lint-skill.py promote/SKILL.md`: 0 issues.
- /verify 11.2 gave **no verdict**: the runner refused class-A evidence for `first-live-run` outside a
  private scope folder. Run on a scratch copy, so unit 11.2's log is untouched. `names-resolve` passed
  when run directly. The driver still owes the unit's /review and /verify.
- Red before this lane and out of its scope: `promote-train-gone`, `ship-not-na`.
