"""heavy_vm.py: nothing in AWS without the private config and a person's yes. AWS is a stand-in on PATH."""

import ipaddress
import json
import os
import pty
import re
import subprocess
import sys
import tempfile
import unittest

import _helpers

VM = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(_helpers.__file__))), "heavy_vm.py")
CONF = """[runner.box]
slots = 1
memory_mb = 100
total_mb = 100
isolation = "none"

[aws]
profile = "testing"
region = "nowhere-1"
machine = "m1.test"
network = "vpc-test"
subnets = ["subnet-a", "subnet-b"]
disk_gb = 10
usd_per_100_hours = 53
cap_usd_month = 50
max_hours = 4
idle_min = 30
ssh_keys = ["ssh-ed25519 AAAAkey someone@example.com"]
"""
FAKE = """#!/usr/bin/env python3
import json, os, sys
with open(os.environ["AWS_CALLS"], "a") as f: f.write(json.dumps(sys.argv[1:]) + "\\n")
if sys.argv[1] == "sts": print(json.dumps({"Account": "000000000000", "Arn": "arn:aws:iam::000000000000:user/tester"}))
if sys.argv[2] == "describe-vpcs": print(json.dumps(["Shared"]))
if sys.argv[2] == "list-roles": print(json.dumps({"Roles": [{"RoleName": "AWSServiceRoleForAutoScaling"}]}))
"""


class Setup(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.t = t.name
        os.mkdir(self.t + "/bin")
        with open(self.t + "/bin/aws", "w") as f:
            f.write(FAKE)
        os.chmod(self.t + "/bin/aws", 0o755)
        self.config(CONF)
        self.env = {**os.environ, "PATH": f"{self.t}/bin:{os.environ['PATH']}", "HEAVY_CONFIG": self.t + "/heavy.toml", "AWS_CALLS": self.t + "/calls"}

    def config(self, text):
        with open(self.t + "/heavy.toml", "w") as f:
            f.write(text)

    def calls(self):
        if not os.path.exists(self.t + "/calls"):
            return []
        with open(self.t + "/calls") as f:
            return [json.loads(line) for line in f]

    def in_terminal(self, answer):
        main, side = pty.openpty()
        self.addCleanup(os.close, main)
        p = subprocess.Popen([sys.executable, VM, "setup"], stdin=side, stdout=side, stderr=side, env=self.env)
        os.close(side)
        os.write(main, answer.encode() + b"\n")
        out = b""
        while True:
            try:
                data = os.read(main, 4096)
            except OSError:
                break
            if not data:
                break
            out += data
        return p.wait(30), out.decode()

    def test_a_session_cannot_run_it(self):
        p = subprocess.run([sys.executable, VM, "setup"], input="yes\n", capture_output=True, text=True, env=self.env)
        self.assertEqual((p.returncode, self.calls()), (1, []))
        self.assertIn("terminal", p.stderr)

    def test_without_aws_settings_nothing_touches_aws(self):
        self.config(CONF.split("[aws]")[0])
        code, out = self.in_terminal("yes")
        self.assertEqual((code, self.calls()), (1, []))
        self.assertIn("no [aws]", out)

    def test_a_bad_setting_is_refused(self):
        for bad in (("cap_usd_month = 50", "cap_usd_month = 0"), ("cap_usd_month = 50\n", ""), ('machine = "m1.test"', 'machine = ""'),
                    ('network = "vpc-test"\n', ''), ('["subnet-a", "subnet-b"]', '[]')):
            self.config(CONF.replace(*bad))
            self.assertEqual((self.in_terminal("yes")[0], self.calls()), (1, []), bad)

    def test_anything_but_yes_changes_nothing(self):
        code, out = self.in_terminal("y")
        self.assertEqual((code, [c[0] for c in self.calls()]), (1, ["sts", "ec2"]))
        self.assertIn("Shared (vpc-test)", out)
        self.assertIn("nothing changed", out)

    def test_yes_deploys_to_the_configured_account(self):
        code, out = self.in_terminal("yes")
        self.assertEqual(code, 0, out)
        self.assertIn("000000000000", out)
        call = self.calls()[-1]
        self.assertEqual(call[:2], ["cloudformation", "deploy"])
        self.assertEqual(call[call.index("--profile") + 1], "testing")
        self.assertEqual(call[call.index("--region") + 1], "nowhere-1")
        self.assertIn("Machine=m1.test", call)
        self.assertIn("Network=vpc-test", call)
        self.assertIn("Subnets=subnet-a,subnet-b", call)
        self.assertIn('SshKeys=["ssh-ed25519 AAAAkey"]', call, "the comment names a person and stays behind")


    def test_the_machine_reaches_every_public_address_and_no_private_one(self):
        with open(os.path.join(os.path.dirname(VM), "heavy-vm.yaml")) as f:
            text = f.read()
        self.assertIn("SecurityGroupIngress: []", text)
        out = [ipaddress.ip_network(n) for n in re.findall(r"CidrIp: ([0-9./]+)", text)]
        private = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
        self.assertFalse([(o, p) for o in out for p in private if o.overlaps(p)])
        self.assertEqual(list(ipaddress.collapse_addresses(out + private)), [ipaddress.ip_network("0.0.0.0/0")])


if __name__ == "__main__":
    unittest.main()
