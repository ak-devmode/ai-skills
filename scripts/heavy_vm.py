#!/usr/bin/env python3
"""heavy_vm.py — the AWS machine that heavy.py can run jobs on when Alex says yes (design: scope 12, design.md §7).

Approach: everything AWS needs is one CloudFormation stack (heavy-vm.yaml), deployed once by a person. Account
profile, region, machine, spending cap and ages come from [aws] in heavy.py's private config; without that
table nothing here touches AWS.

Starting: a yes from a person -> hours reserved in the bucket -> AWS told when to remove the machine, and asked
whether it holds that -> the group set to one. So a crash anywhere leaves no machine, or one that already has an end.
The hours record changes only if nobody changed it since it was read. A reservation is replaced by the time really
used once AWS says the machine is gone. The machine itself (`_watch`) copies results to the bucket and, when idle, ends.

Usage (also as `heavy.py vm ...`):
  heavy_vm.py setup      create or update the stack: shows what and where, then asks. Only in a terminal
  heavy_vm.py up         start the machine and make it ready. Needs a yes: asked here in a terminal, by a hook in Claude
  heavy_vm.py status     on or off, until when, and what this month has cost
  heavy_vm.py down       end it now; refused while jobs run, unless --now

Exit: 0 done · 1 refused or failed, nothing half-done is hidden · 2 usage
"""

import contextlib
import datetime
import io
import json
import os
import re
import secrets
import shlex
import subprocess
import sys
import tarfile
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import heavy  # noqa: E402
from snapshot_lib import Stop, Unreachable  # noqa: E402

STACK = "heavy-runner"
TEXT, NUMBERS = ("profile", "region", "machine", "network", "nat", "range", "zone"), \
    ("disk_gb", "cap_usd_month", "idle_min", "max_hours", "usd_per_100_hours", "slots", "memory_mb", "total_mb", "cores")
MARGIN = 20                 # minutes AWS may take to remove a machine; a frozen one took five
STARTING = 300              # seconds in which a reservation without a machine means "being started"


def settings():
    conf = (heavy.config() or {}).get("aws")
    if not conf:
        raise Stop(f"no [aws] in {heavy.CONFIG}: nothing here touches AWS")
    for k in TEXT:
        if not isinstance(conf.get(k), str) or not conf[k]:
            raise Stop(f"{heavy.CONFIG}: aws.{k} must be text")
    for k in NUMBERS:
        if type(conf.get(k)) is not int or conf[k] < 1:
            raise Stop(f"{heavy.CONFIG}: aws.{k} must be a whole number above 0")
    if not conf.get("ssh_keys") or not all(isinstance(k, str) and k.startswith("ssh-") for k in conf["ssh_keys"]):
        raise Stop(f"{heavy.CONFIG}: aws.ssh_keys must list public keys")
    if not isinstance(conf.get("tools"), list):
        raise Stop(f"{heavy.CONFIG}: aws.tools must list what mise installs, such as go@1.27.0")
    return conf


def aws(conf, *args, show=False):
    try:
        p = subprocess.run(["aws", *args, "--profile", conf["profile"], "--region", conf["region"], "--no-cli-pager"],
                           stdout=None if show else subprocess.PIPE, stderr=None if show else subprocess.PIPE, text=True, timeout=None if show else 60)
    except subprocess.TimeoutExpired:
        raise Stop(f"aws {' '.join(args[:2])}: no answer in 60 s") from None
    if p.returncode:
        why = "" if show else p.stderr.strip()[-400:]
        if re.search(r"ExpiredToken|InvalidClientTokenId|Unable to locate credentials|SSO|security token", why):
            raise Stop(f"the AWS login for profile {conf['profile']} does not work here; log in again. A running machine still ends by itself")
        raise Stop(f"aws {' '.join(args[:2])} failed" + (f": {why}" if why else ""))
    return None if show else p.stdout.strip()


def ask(conf, *args):
    return json.loads(aws(conf, *args, "--output", "json") or "null")


def now():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


def when(text):
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))


# ---------- the group, and the hours -----------------------------------------------------------

def group(conf):
    found = ask(conf, "autoscaling", "describe-auto-scaling-groups", "--auto-scaling-group-names", STACK)["AutoScalingGroups"]
    if not found:
        raise Stop("not set up in this account: heavy_vm.py setup")
    return found[0]


def size(conf, n):
    aws(conf, "autoscaling", "set-desired-capacity", "--auto-scaling-group-name", STACK, "--desired-capacity", str(n))


def machine(conf):
    """The running machine's id, or None."""
    return next((i["InstanceId"] for i in group(conf)["Instances"] if i["LifecycleState"] == "InService"), None)


def bucket(conf):
    return f"{STACK}-{ask(conf, 'sts', 'get-caller-identity')['Account']}-{conf['region']}"


def load(conf, store):
    """(the record, its version). A record that cannot be read is an error, never an empty one."""
    with tempfile.TemporaryDirectory() as d:
        try:
            tag = ask(conf, "s3api", "get-object", "--bucket", store, "--key", "hours.json", d + "/r")["ETag"]
        except Stop as exc:
            if "NoSuchKey" in str(exc):
                return {"starts": []}, None
            raise Stop(f"cannot read the hours record: {exc}") from None
        try:
            with open(d + "/r", encoding="utf-8") as f:
                rec = json.load(f)
            for s in rec["starts"]:
                when(s["at"]), when(s["ends"])
                if type(s["minutes"]) is not int or s["minutes"] < 0 or type(s["open"]) is not bool or type(s["approval"]) is not str:
                    raise ValueError(s)
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise Stop(f"cannot read the hours record ({store}/hours.json): {exc!r}") from None
        return rec, tag


def save(conf, store, rec, tag):
    with tempfile.TemporaryDirectory() as d:
        with open(d + "/r", "w", encoding="utf-8") as f:
            json.dump(rec, f, indent=1)
        try:
            return ask(conf, "s3api", "put-object", "--bucket", store, "--key", "hours.json", "--body", d + "/r",
                       *(("--if-match", tag) if tag else ("--if-none-match", "*")))["ETag"]
        except Stop as exc:
            if re.search("PreconditionFailed|ConditionalRequestConflict", str(exc)):
                raise Stop("another session changed the hours record just now; look with `vm status`, then try again") from None
            raise


def settle(conf, rec):
    """Replace the reservation of a machine that is gone by the minutes AWS says it lived. Returns the one still open, if any."""
    s = next((s for s in rec["starts"] if s["open"]), None)
    if not s:
        return None
    g = group(conf)
    if g["Instances"] or g["DesiredCapacity"]:
        return s
    begun, ended = {}, {}
    for a in ask(conf, "autoscaling", "describe-scaling-activities", "--auto-scaling-group-name", STACK, "--max-items", "60")["Activities"]:
        m = re.match(r"(Launching a new|Terminating) EC2 instance: (i-\w+)", a["Description"])
        if m and m[1] == "Terminating":
            ended[m[2]] = a.get("EndTime")
        elif m and when(a["StartTime"]) >= when(s["at"]):
            begun[m[2]] = a["StartTime"]
    if not begun and (now() - when(s["at"])).total_seconds() < STARTING:
        return s
    if all(ended.get(i) for i in begun):                               # else keep the whole reservation: never too little
        s["at"] = min(begun.values(), key=when, default=s["at"])         # first start to last end: a pause between two machines counts too
        s["minutes"] = max((int((when(ended[i]) - when(s["at"])).total_seconds() // 60) + 1 for i in begun), default=0)
    s["open"] = False
    return None


def spent(conf, rec):
    """This month's minutes, with the part of a start that began last month."""
    first = now().replace(day=1, hour=0, minute=0, second=0)
    return sum(min(s["minutes"], max(0, int((when(s["at"]) - first).total_seconds() // 60) + s["minutes"])) for s in rec["starts"])


def usd(conf, minutes):
    return minutes * conf["usd_per_100_hours"] / 6000


def month(conf, rec):
    return f"${usd(conf, spent(conf, rec)):.2f} of ${conf['cap_usd_month']} this month"


# ---------- reaching the machine ---------------------------------------------------------------

def ssh_file(conf):
    """An ssh config that reaches the machine through Session Manager and leaves every other host as it was."""
    d, mine = heavy.at("vm"), []
    os.makedirs(d, mode=0o700, exist_ok=True)
    home = os.path.expanduser("~/.ssh")
    for f in sorted(os.listdir(home)) if os.path.isdir(home) else []:
        if f.endswith(".pub"):
            with open(os.path.join(home, f), encoding="utf-8", errors="replace") as fh:
                if " ".join(fh.read().split()[:2]) in {" ".join(k.split()[:2]) for k in conf["ssh_keys"]}:
                    mine.append(f'  IdentityFile "{os.path.join(home, f[:-4])}"\n')
    text = f"""Host i-*
  User ubuntu
  IdentitiesOnly yes
{''.join(mine)}  StrictHostKeyChecking accept-new
  UserKnownHostsFile "{d}/known_hosts"
  ProxyCommand aws ssm start-session --target %h --document-name AWS-StartSSHSession --parameters portNumber=%p --profile {conf['profile']} --region {conf['region']}
Host *
  Include ~/.ssh/config
  Include /etc/ssh/ssh_config
"""
    path = f"{d}/ssh_config"
    with open(f"{path}.{os.getpid()}", "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(f.name, path)
    return path


def runner(conf):
    """(Host, limits) of the machine; None when there is none. One that takes no jobs is an error that says why."""
    iid = machine(conf)
    if not iid:
        return None
    host = heavy.Host(iid, "aws", ssh_file(conf))
    try:
        if not host.op("op_ready"):
            raise Stop("it is on, but still being set up or already ending")
        host.op("op_hello")
    except (Unreachable, subprocess.TimeoutExpired):
        raise Stop("it is on, but does not answer") from None
    return host, {**{k: conf[k] for k in ("slots", "memory_mb", "total_mb", "cores")}, "isolation": conf.get("isolation", "systemd")}


def prepare(conf, iid, store):
    """Wait until the machine answers, then install what jobs need and start its watcher."""
    host, until = heavy.Host(iid, "aws", ssh_file(conf)), time.time() + 300
    while subprocess.run(host.argv("true"), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60).returncode:
        if time.time() > until:
            raise Stop("the machine does not answer")
        time.sleep(3)
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as tar:
        for f in ("heavy.py", "heavy_vm.py", "snapshot_lib.py", "heavy-vm-setup.sh"):
            tar.add(os.path.join(HERE, f), arcname=f)
    cmd = "mkdir -p ~/heavy-bin && tar -xf - -C ~/heavy-bin && bash ~/heavy-bin/heavy-vm-setup.sh " + \
        shlex.join([store, conf["region"], str(conf["idle_min"]), *conf["tools"]])
    p = subprocess.run(host.argv(cmd), input=data.getvalue(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=900)
    if p.returncode:
        raise Stop(f"preparing the machine failed: {p.stdout.decode(errors='replace').strip()[-600:]}")


# ---------- on the machine ---------------------------------------------------------------------

def watch_once(store, region, idle_min, since):
    """Copy finished jobs to the bucket; end the machine when idle. Returns when it was last busy."""
    cli = lambda *a: subprocess.run(["aws", *a, "--region", region, "--no-cli-pager"], check=True, capture_output=True, timeout=600)
    for job in heavy.jobs() if os.path.isdir(heavy.at("jobs")) else []:
        d = heavy.at("jobs", job["id"])
        if job["state"] not in heavy.FINAL:
            since = time.time()
            continue
        since = max(since, job["ended"])
        if os.path.exists(d + "/stored"):
            continue
        with open(d + "/result.json", "w", encoding="utf-8") as f:
            json.dump(heavy.op_job(job["id"]), f)
        for name in ("out", "bring.tar", "result.json"):                # the record last: whoever finds it finds the rest
            if os.path.exists(f"{d}/{name}"):
                cli("s3api", "put-object", "--bucket", store, "--key", f"results/{job['id']}/{name}", "--body", f"{d}/{name}")
        open(d + "/stored", "w").close()
    if os.path.exists(heavy.at("closed")) or time.time() - since > idle_min * 60 and not any(heavy.op_close().values()):
        cli("autoscaling", "set-desired-capacity", "--auto-scaling-group-name", STACK, "--desired-capacity", "0")
    return since


def watch(store, region, idle_min):
    since = time.time()
    while True:
        try:
            since = watch_once(store, region, int(idle_min), since)
        except (OSError, subprocess.SubprocessError, Stop) as exc:
            print(exc, getattr(exc, "stderr", ""), file=sys.stderr, flush=True)
        time.sleep(10)


# ---------- the commands -----------------------------------------------------------------------

def stored(conf, jid, to):
    """A finished job's files from the bucket, in folder `to`; its record, or None."""
    if not re.fullmatch(r"[0-9a-f]{8}", jid):
        raise Stop(f"{jid!r} is not a job id")
    store = bucket(conf)
    for name in ("result.json", "out", "bring.tar"):
        try:
            aws(conf, "s3api", "get-object", "--bucket", store, "--key", f"results/{jid}/{name}", os.path.join(to, name))
        except Stop as exc:
            if "NoSuchKey" not in str(exc):
                raise
            if name == "result.json":
                return None
    with open(os.path.join(to, "result.json"), encoding="utf-8") as f:
        return json.load(f)


def offer(conf):
    """What a session should ask its person, with this month's cost."""
    try:
        cost = month(conf, load(conf, bucket(conf))[0])
    except Stop as exc:
        cost = f"this month's cost is unknown: {exc}"
    return f"ask your person whether to start the AWS machine ({cost}). Only after a yes: heavy.py vm up"


def approval(conf, rec):
    given = os.environ.get("HEAVY_YES")                                # put into the command by heavy-vm-gate.py, which had a person asked
    if given:
        return given
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise Stop("no yes from a person, so nothing starts. In Claude the hook heavy-vm-gate.py asks; it is not active here")
    print(f"Start the AWS machine ({conf['machine']}) for at most {conf['max_hours']} h, about ${usd(conf, conf['max_hours'] * 60):.2f}? {month(conf, rec)}.")
    if input("Type yes: ").strip() != "yes":
        raise Stop("nothing started")
    return secrets.token_hex(8)


def up(conf):
    store = bucket(conf)
    rec, tag = load(conf, store)
    if settle(conf, rec):
        raise Stop("the machine is already on, or being started: heavy.py vm status")
    if group(conf)["DesiredCapacity"]:
        raise Stop("the group has a machine that no reservation covers; end it first: heavy.py vm down")
    need, cap = conf["max_hours"] * 60 + MARGIN, conf["cap_usd_month"] * 6000 // conf["usd_per_100_hours"]
    if spent(conf, rec) + need > cap:
        raise Stop(f"the monthly cap: {month(conf, rec)}, and a start reserves ${usd(conf, need):.2f}")
    yes = approval(conf, rec)
    if any(s["approval"] == yes for s in rec["starts"]):
        raise Stop("this yes was already used; ask again")
    begun, ends = now(), now() + datetime.timedelta(hours=conf["max_hours"])
    rec["starts"].append({"approval": yes, "at": begun.isoformat(), "ends": ends.isoformat(), "minutes": need, "open": True, "by": heavy.this_host()})
    save(conf, store, rec, tag)
    aws(conf, "autoscaling", "put-scheduled-update-group-action", "--auto-scaling-group-name", STACK, "--scheduled-action-name", "heavy-end",
        "--start-time", ends.strftime("%Y-%m-%dT%H:%M:%SZ"), "--desired-capacity", "0")
    held = ask(conf, "autoscaling", "describe-scheduled-actions", "--auto-scaling-group-name", STACK)["ScheduledUpdateGroupActions"]
    if not any(a["ScheduledActionName"] == "heavy-end" and when(a["StartTime"]) == ends and a.get("DesiredCapacity") == 0 for a in held):
        raise Stop("AWS does not confirm the machine's end, so nothing starts")
    if (now() - begun).total_seconds() > STARTING - 60:                # after STARTING another session may take the reservation for dead
        raise Stop("AWS was too slow, so nothing starts; try again in five minutes")
    try:
        size(conf, 1)
        until = time.time() + 300
        while not machine(conf):
            if time.time() > until:
                raise Stop("AWS has no machine for us right now")
            time.sleep(3)
        print("The machine is on; installing the tools", flush=True)
        prepare(conf, machine(conf), store)
    except BaseException:
        with contextlib.suppress(Stop):                                # if this fails too, the arranged end still holds
            size(conf, 0)
        raise
    print(f"Ready, at most until {ends:%H:%M} UTC; off after {conf['idle_min']} idle minutes. {month(conf, rec)}, this start's reserve included.")


def status(conf):
    rec = load(conf, bucket(conf))[0]
    s = settle(conf, rec)
    print(f"aws: {'on, at most until ' + format(when(s['ends']), '%H:%M') + ' UTC' if s else 'off'}. {month(conf, rec)}" + (", this start's reserve included" if s else ""))
    if not s and group(conf)["DesiredCapacity"]:
        print("aws: WARNING, the group has a machine that no reservation covers: heavy.py vm down")


def down(conf, at_once):
    iid, until = None if at_once else machine(conf), time.time() + 120
    while iid:
        try:
            left = heavy.Host(iid, "aws", ssh_file(conf)).op("op_close")
        except (Unreachable, subprocess.TimeoutExpired):
            raise Stop("the machine does not answer, so its jobs are unknown. To end it anyway: heavy.py vm down --now") from None
        if left["live"]:
            raise Stop(f"{len(left['live'])} job(s) still there: {', '.join(left['live'])}. Wait, or: heavy.py vm down --now")
        if not left["unsaved"]:
            break
        if time.time() > until:
            raise Stop(f"not in the bucket yet: {', '.join(left['unsaved'])}. Try again, or lose them: heavy.py vm down --now")
        time.sleep(3)
    size(conf, 0)
    until = time.time() + 600
    while group(conf)["Instances"]:
        if time.time() > until:
            raise Stop("told to end, but AWS still shows the machine; look again with `heavy.py vm status`")
        time.sleep(5)
    store = bucket(conf)
    rec, tag = load(conf, store)
    if any(s["open"] for s in rec["starts"]) and not settle(conf, rec):
        save(conf, store, rec, tag)
    print(f"Off. {month(conf, rec)}")


def setup(conf):
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise Stop("setup asks a person, so it only runs in a terminal")
    who = json.loads(aws(conf, "sts", "get-caller-identity", "--output", "json"))
    net = ask(conf, "ec2", "describe-vpcs", "--vpc-ids", conf["network"])["Vpcs"][0]
    names = [t["Value"] for t in net.get("Tags", []) if t["Key"] == "Name"]
    if not all(c["CidrBlock"].startswith("10.") for c in net["CidrBlockAssociationSet"]):
        raise Stop(f"{conf['network']} has addresses outside 10.0.0.0/8, and heavy-vm.yaml only keeps the machine away from those")
    print(f"""Account {who['Account']} (profile {conf['profile']}, {who['Arn'].split('/')[-1]}), region {conf['region']}, stack "{STACK}":
  - a subnet of its own ({conf['range']}) in the existing network {' '.join(names)} ({conf['network']}):
    no way in, no way to the other servers there, and out to the internet through its NAT gateway {conf['nat']}
  - a group of at most one {conf['machine']} with a {conf['disk_gb']} GB disk; it starts none now
  - a role for that machine: be reached through Session Manager, leave results, end itself
  - a private bucket; results are deleted after 7 days
  - AWS's own helper role for machine groups, if the account has none (it stays if the stack is deleted)
Nothing here costs money until a machine starts.""")
    if input("Create or update it? Type yes: ").strip() != "yes":
        raise Stop("nothing changed")
    keys = json.dumps([" ".join(k.split()[:2]) for k in conf["ssh_keys"]])          # without the comments: they name people
    helper = "AWSServiceRoleForAutoScaling"                                          # made too late when AWS does it by itself
    if helper not in aws(conf, "iam", "list-roles", "--path-prefix", "/aws-service-role/autoscaling.amazonaws.com/", "--output", "json"):
        aws(conf, "iam", "create-service-linked-role", "--aws-service-name", "autoscaling.amazonaws.com")
        time.sleep(10)
    aws(conf, "cloudformation", "deploy", "--stack-name", STACK, "--capabilities", "CAPABILITY_IAM", "--no-fail-on-empty-changeset",
        "--template-file", os.path.join(os.path.dirname(os.path.abspath(__file__)), "heavy-vm.yaml"),
        "--parameter-overrides", f"Machine={conf['machine']}", f"DiskGb={conf['disk_gb']}", f"Network={conf['network']}",
        f"Nat={conf['nat']}", f"Range={conf['range']}", f"Zone={conf['zone']}", f"SshKeys={keys}", show=True)
    print("Set up.")


def main(argv):
    if argv[:1] == ["_watch"]:
        return watch(*argv[1:])
    do = {("setup",): setup, ("up",): up, ("status",): status, ("down",): lambda c: down(c, False), ("down", "--now"): lambda c: down(c, True)}.get(tuple(argv))
    if not do:
        print(__doc__, file=sys.stderr)
        return 0 if argv in (["-h"], ["--help"]) else 2
    try:
        do(settings())
    except (Stop, OSError, subprocess.TimeoutExpired) as exc:
        print(f"heavy_vm: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
