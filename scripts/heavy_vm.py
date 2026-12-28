#!/usr/bin/env python3
"""heavy_vm.py — the AWS machine that heavy.py can run jobs on when Alex says yes (design: scope 12, design.md §7).

Approach: everything AWS needs is one CloudFormation stack (heavy-vm.yaml), deployed once by a person. Account
profile, region, machine, spending cap and ages come from [aws] in heavy.py's private config; without that
table nothing here touches AWS.

Usage:
  heavy_vm.py setup      create or update the stack: shows what and where, then asks. Only in a terminal

Exit: 0 done · 1 refused or failed, nothing half-done is hidden · 2 usage
"""

import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import heavy  # noqa: E402
from snapshot_lib import Stop  # noqa: E402

STACK = "heavy-runner"
TEXT, NUMBERS = ("profile", "region", "machine", "network"), ("disk_gb", "cap_usd_month", "idle_min", "max_hours", "usd_per_100_hours")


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
    if not isinstance(conf.get("subnets"), list) or not conf["subnets"] or not all(isinstance(s, str) and s.startswith("subnet-") for s in conf["subnets"]):
        raise Stop(f"{heavy.CONFIG}: aws.subnets must list public subnets of aws.network")
    if not conf.get("ssh_keys") or not all(isinstance(k, str) and k.startswith("ssh-") for k in conf["ssh_keys"]):
        raise Stop(f"{heavy.CONFIG}: aws.ssh_keys must list public keys")
    return conf


def aws(conf, *args, show=False):
    p = subprocess.run(["aws", *args, "--profile", conf["profile"], "--region", conf["region"], "--no-cli-pager"],
                       stdout=None if show else subprocess.PIPE, stderr=None if show else subprocess.PIPE, text=True)
    if p.returncode:
        raise Stop(f"aws {' '.join(args[:2])} failed" + ("" if show else f": {p.stderr.strip()[-400:]}"))
    return None if show else p.stdout.strip()


def setup(conf):
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise Stop("setup asks a person, so it only runs in a terminal")
    who = json.loads(aws(conf, "sts", "get-caller-identity", "--output", "json"))
    names = json.loads(aws(conf, "ec2", "describe-vpcs", "--vpc-ids", conf["network"], "--query", "Vpcs[0].Tags[?Key=='Name'].Value", "--output", "json"))
    print(f"""Account {who['Account']} (profile {conf['profile']}, {who['Arn'].split('/')[-1]}), region {conf['region']}, stack "{STACK}":
  - firewall rules in the existing network {' '.join(names or [])} ({conf['network']}): no way in, and no way to its other servers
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
        f"Subnets={','.join(conf['subnets'])}", f"SshKeys={keys}", show=True)
    print("Set up. No machine is running.")


def main(argv):
    if argv != ["setup"]:
        print(__doc__, file=sys.stderr)
        return 0 if argv in (["-h"], ["--help"]) else 2
    try:
        setup(settings())
    except (Stop, OSError) as exc:
        print(f"heavy_vm: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
