#!/usr/bin/env python3
"""A stand-in for ssh in heavy.py's tests: the "other machine" is this one with its own home and state.

Approach: it runs the command it is given, as sshd would, and drops the connection where a test asks.
Its folder is box/ beside the bin/ it is linked into. box/faults holds one fault per line, used up in order: "<when> <what>", where <what> is the op's name or
"git-receive-pack", and <when> is before (never arrives), after (arrives, the answer is lost) or mid (cut
after the first output). A file box/down makes the machine unreachable. A host named i-… is the AWS machine: the same,
in aws/, and its setup script is noted in aws/setup instead of run.
"""
import base64
import json
import os
import re
import subprocess
import sys

args = sys.argv[1:]
while args and args[0].startswith("-"):
    args = args[2:] if args[0] in ("-o", "-F") else args[1:]
box = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(sys.argv[0]))), "aws" if args[0].startswith("i-") else "box")
cmd = " ".join(args[1:])
if os.path.exists(f"{box}/down"):
    print("ssh: no route to host", file=sys.stderr)
    sys.exit(255)
if "heavy-vm-setup.sh" in cmd:
    sys.stdin.buffer.read()
    with open(f"{box}/setup", "w") as f:
        f.write(cmd)
    if os.path.exists(f"{box}/broken"):
        sys.exit("no tools today")
    os.makedirs(f"{box}/state", exist_ok=True)
    open(f"{box}/state/ready", "w").close()
    sys.exit(0)
data, what = None, cmd
if cmd == "python3 -":
    data = sys.stdin.buffer.read()
    blob = re.search(rb"'_(?:op|raw)', '([\w+/=]+)'\]", data).group(1)
    what = json.loads(base64.b64decode(blob))[0]
fault = None
try:
    lines = open(f"{box}/faults").read().splitlines()
    if lines and lines[0].split()[1] in what:
        fault = lines[0].split()[0]
        with open(f"{box}/faults", "w") as f:
            f.write("\n".join(lines[1:]))
except FileNotFoundError:
    pass
with open(f"{box}/calls", "a") as f:
    f.write(f"{what.split()[0]} {fault or 'ok'}\n")
if fault == "before":
    sys.exit(255)
env = {**os.environ, "HOME": f"{box}/home", "HEAVY_STATE": f"{box}/state"}
p = subprocess.Popen(["bash", "-c", cmd], env=env, stdin=subprocess.PIPE if data is not None else None,
                     stdout=subprocess.PIPE if fault else None)
if data is not None:
    p.stdin.write(data)
    p.stdin.close()
if fault == "mid":
    sys.stdout.buffer.write(p.stdout.read1(65536))
    sys.stdout.buffer.flush()
    p.kill()
    sys.exit(255)
if fault == "after":
    p.stdout.read()
    p.wait()
    sys.exit(255)
sys.exit(p.wait())
