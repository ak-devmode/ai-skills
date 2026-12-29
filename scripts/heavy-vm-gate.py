#!/usr/bin/env python3
"""heavy-vm-gate — PreToolUse(Bash) hook: starting the AWS machine costs money, so a person says yes each time.

Approach: a command that runs `heavy.py vm up` is put to the person, with a one-use yes written into it as HEAVY_YES;
heavy_vm.py starts nothing without one and records which were used. If the person says no, that yes is gone with the
command. Where nobody can be asked (a lane, a subagent) it is refused. A start hidden from
this hook, in a script or in quotes, has no yes and is refused by heavy_vm.py. This stops mistakes, not forgery.
"""

import json
import os
import re
import secrets
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n.*?^\s*\2$", re.M | re.S)
QUOTED = re.compile(r"'[^']*'|\"(?:[^\"\\$`]|\\.)*\"")
START = re.compile(r"\bheavy(?:\.py\s+vm|_vm\.py)\s+up\b")


def lane():
    """Whether this terminal is a dispatched lane, in either Herdr; a log that cannot be read counts as one.
    Where the environment names both, one of them being a lane is enough."""
    import packet
    for here in filter(None, ((os.environ.get(k) or "").strip() for k in ("HERDR_PANE_ID", "HC_TERMINAL_ID"))):
        rec, why = packet.latest_record(here, blank_is_here=True)
        if why or rec and rec.get("kind") != "driver" and rec.get("status") in packet.OPEN_LANE:
            return True
    return False


def decide(call):
    cmd = (call.get("tool_input") or {}).get("command") or ""
    if not START.search(QUOTED.sub(" q ", HEREDOC.sub("\n", cmd.replace("\\\n", " ")))):
        return None
    if call.get("agent_id") or call.get("permission_mode") in ("bypassPermissions", "dontAsk") or lane():
        return {"permissionDecision": "deny", "permissionDecisionReason": "heavy-vm-gate: only a session that its person can answer may start the "
                "AWS machine. Report that you need it, and wait or go on without"}
    return {"permissionDecision": "ask", "permissionDecisionReason": "heavy-vm-gate: this starts the AWS machine, which costs money",
            "updatedInput": {**call["tool_input"], "command": f"export HEAVY_YES={secrets.token_hex(8)}; {cmd}"}}


if __name__ == "__main__":
    out = decide(json.load(sys.stdin))
    if out:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", **out}}))
