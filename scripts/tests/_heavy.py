"""What test_heavy.py and test_heavy_services.py share: a caller, a second machine, a repo.

Approach: heavy.py runs as its users run it, as a command. "box" is this machine behind fake_ssh.py, with
its own home and queue; the caller's own queue is a third folder. Paths stay short: a Unix socket's name
has about 100 characters.
"""

import concurrent.futures
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from _helpers import load, script

if "HEAVY_JOB" in os.environ:                                          # these tests run in a job: they need Docker itself, not its relay
    for _k in ("HEAVY_JOB", "HEAVY_STATE", "DOCKER_HOST"):
        os.environ.pop(_k, None)
heavy = load("heavy.py")
HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = """timeout_min = 5
pass = ["CI_FLAG"]
[runner.box]
slots = {slots}
memory_mb = {memory}
total_mb = {total}
isolation = "{isolation}"
[repo.r]
db = ["R_DSN"]
"""


def side_by_side(tests, at_once=6):
    """The same tests, several at a time: each has its own folders and mostly waits for processes."""
    def each(suite):
        for t in suite:
            yield from each(t) if isinstance(t, unittest.TestSuite) else [t]

    class Together(unittest.TestSuite):
        def run(self, result, debug=False):
            with concurrent.futures.ThreadPoolExecutor(at_once) as pool:
                list(pool.map(lambda t: t(result), list(self)))
            return result
    return Together(each(tests))


class Case(unittest.TestCase):
    slots, memory, total, isolation = 2, 1000, 2000, "none"

    def setUp(self):
        self.t = os.path.realpath(tempfile.mkdtemp(prefix="hv", dir="/tmp"))
        self.addCleanup(self.clean)
        self.box, self.repo = self.t + "/box", self.t + "/r"
        for d in ("box/home", "bin", "home", "r"):
            os.makedirs(f"{self.t}/{d}")
        os.symlink(HERE + "/fake_ssh.py", self.t + "/bin/ssh")
        self.put(self.t + "/heavy.toml", CONFIG.format(slots=self.slots, memory=self.memory, total=self.total, isolation=self.isolation))
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith(("HEAVY", "TEST_"))}, "HEAVY_CONFIG": self.t + "/heavy.toml",
                    "HEAVY_STATE": self.t + "/mine", "PATH": os.pathsep.join([self.t + "/bin", *os.get_exec_path()]), "COUNT": self.t + "/count",
                    **{f"GIT_{w}_{k}": "t@t" for w in ("AUTHOR", "COMMITTER") for k in ("NAME", "EMAIL")}}
        self.git("init", "-q", "-b", "main")
        self.put("a", "one\n"), self.put("gone", "x"), self.put(".gitignore", "junk/\n*.local\n"), self.put("sub/b", "two\n")
        self.git("add", "-A"), self.git("commit", "-qm", "one")

    def clean(self):
        for where in (self.box + "/state", self.t + "/aws/state", self.t + "/mine"):         # nothing a test started may outlive it
            for j in self.records(where):
                if j["state"] in heavy.FINAL:
                    continue
                for kill, f in ((os.kill, "super.lock"), (os.killpg, "exec.lock")):
                    pid = self.pid(where, j["id"], f)
                    if pid:
                        try:
                            kill(pid, signal.SIGKILL)
                        except OSError:
                            pass
        subprocess.run(["chmod", "-R", "u+rwX", self.t], capture_output=True)
        shutil.rmtree(self.t, ignore_errors=True)

    def put(self, rel, text):
        p = os.path.join(self.repo, rel) if not rel.startswith("/") else rel
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def text(self, path):
        with open(path) as f:
            return f.read()

    def git(self, *a):
        return subprocess.run(["git", "-C", self.repo, *a], check=True, capture_output=True, text=True, env=self.env).stdout.strip()

    def start(self, *args, cwd=None, **env):
        return subprocess.Popen([sys.executable, script("heavy.py"), *args], cwd=cwd or self.repo, env={**self.env, **env},
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)

    def run_(self, *args, **kw):
        p = self.start(*args, **kw)
        out, err = p.communicate(timeout=120)
        p.stdout.close(), p.stderr.close()
        return p.returncode, out, err

    def go(self):
        """Let commands that wait in WAIT continue."""
        self.put(self.t + "/go", "")

    @property
    def WAIT(self):
        return f"while [ ! -e {self.t}/go ]; do sleep 0.05; done; "

    def faults(self, *lines):
        self.put(self.box + "/faults", "\n".join(lines))

    def records(self, where=None):
        jobs = (where or self.box + "/state") + "/jobs"
        out = []
        for n in os.listdir(jobs) if os.path.isdir(jobs) else []:
            try:
                out.append(json.loads(self.text(f"{jobs}/{n}/job.json")))
            except (OSError, ValueError):
                pass
        return sorted(out, key=lambda j: j["seq"])

    def until(self, what, seconds=30):
        end = time.time() + seconds
        while time.time() < end:
            got = what()
            if got:
                return got
            time.sleep(0.05)
        self.fail("it did not happen in time")

    def state(self, n, *states):
        """Wait until the n-th job is in one of these states, and return its record."""
        return self.until(lambda: (self.records()[n:n + 1] or [None])[0] if len(self.records()) > n and self.records()[n]["state"] in states else None)

    def count(self):
        try:
            return len(self.text(self.t + "/count").split())
        except FileNotFoundError:
            return 0

    def pid(self, where, jid, f):
        try:
            return int(self.text(f"{where}/jobs/{jid}/{f}"))
        except (OSError, ValueError):
            return None

    def running(self, n):
        """Wait until the n-th job's own process is there."""
        job = self.state(n, "running")
        self.until(lambda: self.pid(self.box + "/state", job["id"], "exec.lock"))
        return job

    def kill_supervisor(self, jid):
        os.kill(self.until(lambda: self.pid(self.box + "/state", jid, "super.lock")), signal.SIGKILL)
