---
name: port-to-homelab
version: 0.1.0
description: |
  Move the driver you are in, its running lanes and their unsaved work to homelab2026 (or back to
  the MBA), so the laptop can close. Copies each Claude conversation and every repo's commits,
  staged and uncommitted files machine to machine, opens them in Herdr under the same workspace,
  tab and pane names, makes each one answer, and only then says the originals are safe to close.
  Works in the Herdr terminal program and the Herdr app. Use when asked to "port to homelab",
  "/port-to-homelab", "move this driver", "I need to go, move this over", "send this session to
  homelab", or "bring it back to the MBA". Run it between turns, at a stopping point. Not for
  dispatching new lanes (that is /concurrency).
allowed-tools:
  - Bash
---

# /port-to-homelab — move a driver and its lanes

`scripts/port-driver.py` does the work and its header says how. This file is the order to run it
in and what stays Alex's call. `P=~/Projects/ai-skills/scripts/port-driver.py`.

## 1. Plan

1.1 `$P plan` — moves nothing. It lists the driver, its lanes (every agent in the workspace's
`… lanes` tabs), the repos that go along, and what stays.

1.2 Show Alex the list in a few lines. Settle every `BLOCKED` line with them; never pick for them:

| Line | Choices |
|---|---|
| changed files this driver did not edit | `--repo PATH` takes all of them, `--skip PATH` leaves the repo |
| a lane that is not Claude (codex, …) | let it finish, or `--without PANE` |
| the branch on the other machine has other commits, or is checked out with uncommitted work | Alex sorts that branch out first |

`stays` lines are other agents in the workspace, and repos the conversation named but did not edit with
its file tools. Work done through shell commands shows up only there, so read those lines: if the
work is this driver's, plan again with `--repo PATH` (or `--with PANE` for an agent).

## 2. Stop what is running

2.1 `$P stop-lanes <id>` asks each working lane to stop at a safe point and waits. A lane that
does not stop is reported: ask Alex, don't interrupt it.

2.2 End your own background jobs. Any left over stops the move.

## 3. Go

3.1 Start `$P go <id>` with `run_in_background: true`, tell Alex it is moving, and **end your turn
at once**. It waits for your turn to end, because a conversation cannot be copied mid-turn. Don't
start anything after it.

3.2 When it finishes you are woken here, in the original. Relay its result and do nothing else:

- **`READY`** — say everything is open and healthy on the other machine, name the workspace, and
  that the originals here are safe to close. From now on work only continues over there.
- **`TRUST`** — Claude has not been approved in a folder there. Give Alex the printed command; an
  agent never answers or edits trust itself (`herdr` §4). Then `go` again.
- **`NOT READY` / `SICK` / `STOPPED`** — say what failed and that the originals must stay open.
  Nothing here was changed. Fix the cause and run `go` again; it replaces its own half-open try.

## 4. Coming back

From a session on the MBA: `$P plan --from homelab2026 --session <conversation id>`, then the same
steps (`stop-lanes` only if lanes are working). `~/.config/herdr/ports/<id>.json` holds the
moved driver's id as `new_sid`. The copy left on the MBA is replaced only if nobody touched it since;
otherwise the plan stops.

## 5. What does not move

`.env` and other secret-looking untracked files (listed in the plan), ignored files such as
`node_modules`, project memory notes, scratch folders, local containers and ports, `/rewind`
history. Each moved conversation gets a new id and is told its new paths; the driver also gets its
lanes' new pane ids.
