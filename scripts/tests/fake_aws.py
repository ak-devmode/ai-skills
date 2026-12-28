#!/usr/bin/env python3
"""A stand-in for the aws command in heavy_vm.py's tests: one JSON file, changed under a lock.

Approach: only the calls heavy_vm.py makes. An object is [text, version] and a write checks the version, as S3 does.
$AWS_KILL=n kills the caller right after its n-th call took effect. $AWS_MEET=call makes two callers wait for each
other before that call. "fault" in the file: "<call> fail|expired|lie", where lie means it says yes and does nothing.
"""
import datetime
import fcntl
import json
import os
import signal
import sys
import time

base, args = os.environ["AWS_FAKE"], sys.argv[1:]
what, now = args[1], datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()
opt = lambda name: args[args.index(name) + 1] if name in args else None


def meet():
    open(f"{base}/meet.{os.getppid()}", "w").close()
    until = time.time() + 20
    while sum(f.startswith("meet.") for f in os.listdir(base)) < 2 and time.time() < until:
        time.sleep(0.02)


def fail(text):
    sys.exit(f"An error occurred ({text}) when calling the operation")


def answer(s):
    if what == "get-caller-identity":
        return {"Account": "000", "Arn": "arn:aws:iam::000:user/tester"}
    if what == "describe-vpcs":
        return {"Vpcs": [{"Tags": [{"Key": "Name", "Value": "Shared"}], "CidrBlockAssociationSet": [{"CidrBlock": c} for c in s["cidrs"]]}]}
    if what == "list-roles":
        return {"Roles": [{"RoleName": "AWSServiceRoleForAutoScaling"}]}
    if what == "get-object":
        if opt("--key") not in s["store"]:
            fail("NoSuchKey")
        text, tag = s["store"][opt("--key")]
        with open(args[args.index("--key") + 2], "w", encoding="latin-1", newline="") as f:
            f.write(text)
        return {"ETag": tag}
    if what == "put-object":
        key, have = opt("--key"), s["store"].get(opt("--key"))
        if ("--if-none-match" in args and have) or (opt("--if-match") and (not have or have[1] != opt("--if-match"))):
            fail("PreconditionFailed")
        with open(opt("--body"), encoding="latin-1", newline="") as f:
            s["store"][key] = [f.read(), str(int(have[1]) + 1 if have else 1)]
        return {"ETag": s["store"][key][1]}
    if what == "describe-auto-scaling-groups":
        return {"AutoScalingGroups": [{"DesiredCapacity": s["desired"], "Instances": [{"InstanceId": i, "LifecycleState": "InService"} for i in s["instances"]]}]}
    if what == "describe-scaling-activities":
        return {"Activities": s["activities"]}
    if what == "put-scheduled-update-group-action":
        s["scheduled"][opt("--scheduled-action-name")] = [opt("--start-time"), int(opt("--desired-capacity"))]
    if what == "describe-scheduled-actions":
        return {"ScheduledUpdateGroupActions": [{"ScheduledActionName": n, "StartTime": t, "DesiredCapacity": d} for n, (t, d) in s["scheduled"].items()]}
    if what == "set-desired-capacity":
        s["desired"] = int(opt("--desired-capacity"))
        if s["desired"] and not s["instances"]:
            s["instances"] = [f"i-{len(s['activities']) + 1}"]
            s["activities"].insert(0, {"Description": f"Launching a new EC2 instance: {s['instances'][0]}", "StartTime": now, "EndTime": now})
        elif not s["desired"]:
            for i in s["instances"]:
                s["activities"].insert(0, {"Description": f"Terminating EC2 instance: {i}", "StartTime": now, "EndTime": now})
            s["instances"] = []


if os.environ.get("AWS_MEET") == what:
    meet()
with open(f"{base}/aws.lock", "w") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    with open(f"{base}/calls", "a") as f:
        f.write(json.dumps(args) + "\n")
    state = {"store": {}, "desired": 0, "instances": [], "activities": [], "scheduled": {}, "calls": [], "fault": "", "cidrs": ["10.1.0.0/20"]}
    if os.path.exists(f"{base}/aws.json"):
        with open(f"{base}/aws.json") as f:
            state.update(json.load(f))
    state["calls"].append(what)
    call, _, how = state["fault"].partition(" ")
    if call == what and how != "lie":
        fail("ExpiredToken" if how == "expired" else "ServiceUnavailable")
    out = {} if call == what else answer(state)
    with open(f"{base}/aws.json.new", "w") as f:
        json.dump(state, f)
    os.replace(f"{base}/aws.json.new", f"{base}/aws.json")
    if os.environ.get("AWS_KILL") == str(len(state["calls"])):
        os.kill(os.getppid(), signal.SIGKILL)
if out is not None:
    print(json.dumps(out))
