#!/usr/bin/env python3
"""herdr-grid-gate — PreToolUse(Bash) hook: agent panes come from herdr-slot.py, not from a split.

Policy (Alex, 2026-12-24): agents live in the 3x2 lanes grid. A session that runs `herdr pane
split`, `herdr tab create` or `herdr workspace create` itself is refused and told the slot
command. The slot script's own herdr calls are subprocesses, so they never pass here, and
`herdr worktree create` (a solo /plan's space) stays allowed. Text in heredocs and quotes is
ignored. A raw close is refused too (scope 13): `herdr-ui.py close` first makes sure nothing is lost by it. `herdr tab
close` stays: a lanes tab is closed that way once its slots are free, and it cannot be judged from the command. It cannot see Codex panes or a split inside another script. An error allows the command:
a crooked pane is not worth blocking work for.
"""

import json
import re
import sys

HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?^\s*\2$", re.M | re.S)
QUOTED = re.compile(r"'[^']*'|\"(?:[^\"\\$`]|\\.)*\"")
RAW = re.compile(r"(?:^|[;&|(\n`]|\bdo\b|\bthen\b)\s*(?:\w+=\S*\s+)*(?:\S*/)?herdr(?:\s+--machine[ =]\S+)?\s+"
                 r"(pane\s+split|tab\s+create|workspace\s+create)\b")
CLOSE = re.compile(r"(?:^|[;&|(\n`]|\bdo\b|\bthen\b)\s*(?:\w+=\S*\s+)*(?:\S*/)?"
                   r"((?:herdr|herdr-ui\.py(?:\s+--ui[ =]\S+)?\s+terminal)(?:\s+--machine[ =]\S+)?\s+(?:pane|workspace)\s+close"
                   r"|hc(?:\s+--json)?\s+(?:kill|rm)|herdr-app\s+do\s+(?:pane|tab|space)\.close)\b")
WHY_CLOSE = ("herdr-grid-gate: `{}` ends a terminal without looking at what is lost by it. Use "
             "`~/Projects/ai-skills/scripts/herdr-ui.py close <lane>`, which refuses while work, a card or an answer would be "
             "left behind. For a terminal that is no lane, give Alex the command to run with `!`.")
WHY = ("herdr-grid-gate: `herdr {}` breaks the 3x2 lanes grid. Get a pane with "
       "`~/Projects/ai-skills/scripts/herdr-slot.py claim --scope <scope> --name <task> --cwd <dir>` "
       "(a helper: `herdr-slot.py helper`). If Alex asked for this exact split or tab, give them the "
       "command to run with `!`.")


def decide(cmd):
    cmd = QUOTED.sub(" q ", HEREDOC.sub("\n", cmd.replace("\\\n", " ")))
    for pattern, why in ((RAW, WHY), (CLOSE, WHY_CLOSE)):
        m = pattern.search(cmd)
        if m and not re.search(r"\s--help\b", cmd):
            return why.format(" ".join(m[1].split()))
    return None


if __name__ == "__main__":
    try:
        why = decide((json.load(sys.stdin).get("tool_input") or {}).get("command") or "")
    except Exception:
        why = None
    if why:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                 "permissionDecisionReason": why}}))
