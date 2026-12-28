#!/usr/bin/env python3
"""heavy.py — run a big test or build on another machine with this folder's exact files.

Approach: two halves in one file. The caller's half snapshots the working tree (uncommitted edits
included), sends it over ssh, submits a job and follows its output. The runner's half (`op_*`, `raw_*`,
`_super`, `_exec`) runs on the machine that does the work and owns the queue: callers hold no state, so a
closed laptop loses nothing. One supervisor process per job waits for a slot, unpacks the files into a
folder of its own, starts the job, cleans up and writes the result. It holds a file lock while it lives,
and the job writes its own exit code and holds its own way to Docker, so a supervisor that dies loses
neither the job nor its slot. No process is ever found or stopped by a saved number: the system reuses those.

On Linux a job and every container it starts share one systemd slice with one memory limit and no swap.
Containers get there through a small Docker socket per job that adds the job's label and slice to each
"create" call, so testcontainers is covered as well as the `docker` command. With `cores` set, a job
sees only that many processors, so tools that start one worker per processor fit the memory limit. Elsewhere a
job is a process group without a memory limit, one at a time; its own first process watches for cancel and timeout and ends the
group. If that one process is killed from outside, what it had started goes on without a slot.

Machines, limits and each repo's variable names come from a private config ($HEAVY_CONFIG, default
~/Projects/dev-workbench/config/heavy/heavy.toml). Without one, the command simply runs here.

Usage:
  heavy.py [--db VERSION] [--mq] [--bring PATH]... [--history] [--timeout MIN] [--here] -- COMMAND...
  heavy.py status | result ID [--json] | cancel ID
  heavy.py vm up | status | down      the AWS machine, if the config has one: jobs go there while the queue is full

  --db 16       a throwaway Postgres 16 for this run, in the variables the repo's tests read
  --mq          a throwaway RabbitMQ, likewise
  --bring PATH  copy this file or folder back afterwards
  --history     send git history too (default: files only)
  --here        this machine, one at a time
COMMAND runs as given; a single quoted argument runs in bash. Ignored files (node_modules, .env) are not
sent, so put the install in the command: heavy.py -- 'pnpm install && pnpm test'. Repos with submodules or
Git LFS are refused: their files would not all arrive.
Output is stdout and stderr together. If the caller dies the job goes on; the same command on the same
files, from the same machine, joins it again.
`result ID` also puts the job's --bring files into the current folder.
Exit: the command's own code · 75 and a last line "THE QUEUE FAILED": no test result, the line says why (a command
may exit 75 itself; the last line then says "the command exited 75") · 2 usage
"""

import argparse
import contextlib
import fcntl
import fnmatch
import hashlib
import io
import json
import os
import re
import resource
import secrets
import shlex
import shutil
import signal
import socket
import socketserver
import subprocess
import sys
import tarfile
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import snapshot_lib  # noqa: E402
from snapshot_lib import Stop, Unreachable, git, is_secret, move_refs, secrets_in, trees  # noqa: E402

CONFIG = os.environ.get("HEAVY_CONFIG") or os.path.expanduser("~/Projects/dev-workbench/config/heavy/heavy.toml")
QUEUE_FAILED = 75
POLL = 0.3
FINAL = ("done", "failed", "stopped", "lost")
ASK_AFTER = int(os.environ.get("HEAVY_ASK_AFTER") or 600)     # seconds in the queue before a person is asked; tests shorten it
HOLDS_SLOT = ("starting", "running")
INSTALLED = re.compile(r"(^|/)(node_modules|\.?venv|site-packages)/")   # packages may be called "credential…": not settings
DB_VARS, MQ_VARS = ["TEST_PG_DSN"], ["TEST_RABBITMQ_URL"]      # every repo; the config adds more per repo
MQ_IMAGE = "rabbitmq:3.13-alpine"                              # CI's and production's major: 4 counts redeliveries differently


def say(text):
    print(f"heavy: {text}", file=sys.stderr, flush=True)


# =================== the runner's half =====================================================

def root():
    return os.environ.get("HEAVY_STATE") or os.path.expanduser("~/.cache/heavy")


def family():
    """The parent slice's name. A queue kept elsewhere (tests) gets its own, so its limit never touches the real one."""
    home = os.path.expanduser("~/.cache/heavy")
    return "heavy" if os.path.realpath(root()) == os.path.realpath(home) else f"heavy{label_root()[:6]}"


def at(*parts):
    return os.path.join(root(), *parts)


def write(path, data):
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def read(path):
    try:
        with open(path) as f:
            return json.load(f)
    except FileNotFoundError:
        return None


@contextlib.contextmanager
def locked():
    """The runner's one lock: every change of a job's state happens under it."""
    with open(at("lock"), "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def jobs():
    names = os.listdir(at("jobs"))
    return sorted((j for j in (read(at("jobs", n, "job.json")) for n in names) if j), key=lambda j: j["seq"])


def job_of(jid):
    if not re.fullmatch(r"[0-9a-f]{8}", jid):
        raise Stop(f"{jid!r} is not a job id")
    return read(at("jobs", jid, "job.json"))


def put(job, **changes):
    """Change a job's record, under the lock. A finished job never changes again."""
    now = job_of(job["id"])
    if now["state"] not in FINAL:
        now.update(changes)
        write(at("jobs", job["id"], "job.json"), now)
    job.update(now)
    return job


def boot():
    """Changes when the machine restarts."""
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:
            return f.read().strip()
    except OSError:
        out = subprocess.run(["sysctl", "-n", "kern.boottime"], capture_output=True, text=True).stdout
        return (re.search(r"sec = (\d+)", out) or [None, "?"])[1]


def held(path):
    """True while the process that locked this file lives: the system drops the lock when it dies."""
    try:
        with open(path) as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return False
    except BlockingIOError:
        return True
    except FileNotFoundError:
        return False


def hold(path):
    """Lock a new file for as long as this process lives. It gets its name once it is locked, so whoever sees it can trust held()."""
    f = open(f"{path}.{os.getpid()}", "w")
    fcntl.flock(f, fcntl.LOCK_EX)
    os.replace(f.name, path)
    return f


def supervised(jid):
    return held(at("jobs", jid, "super.lock"))


def sh(*cmd, timeout=60, check=True):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        if check:
            raise Stop(f"{' '.join(cmd[:4])}: {exc}") from None
        return None
    if p.returncode and check:
        raise Stop(f"{' '.join(cmd[:4])}…: {(p.stderr or p.stdout).strip()[-300:]}")
    return p.stdout.strip() if p.returncode == 0 else None


# ---------- isolation: where a job runs, whether it is still there, how it ends -------------

class Group:
    """A process group: no memory limit. _exec leads it, holds exec.lock while it lives, and is the only one to stop it."""

    def __init__(self, job):
        self.job, self.dir = job, at("jobs", job["id"])

    def supervisor(self, cmd):
        with open(os.path.join(self.dir, "super.log"), "a") as log:
            subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)

    def slice(self):
        return None

    def prepare(self):
        pass

    def start(self, cmd):
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        until = time.time() + 60
        while not os.path.exists(os.path.join(self.dir, "exec.lock")):
            if time.time() > until:
                raise Stop("the job's process did not start")
            time.sleep(0.02)

    def alive(self):
        return held(os.path.join(self.dir, "exec.lock"))

    def stop(self):
        open(os.path.join(self.dir, "cancel"), "w").close()
        until = time.time() + 15
        while self.alive() and time.time() < until:
            time.sleep(0.1)

    def lead(self, p, job):
        """In _exec: wait for the command, or for a reason to stop it."""
        while True:
            with contextlib.suppress(subprocess.TimeoutExpired):
                p.wait(POLL)
                return None
            if os.path.exists(os.path.join(self.dir, "cancel")):
                return "cancelled"
            if time.time() - job["started"] > job["timeout_min"] * 60:
                return f"timed out after {job['timeout_min']} min"

    def end(self, p):
        """_exec's last act: end the whole group, itself included. Its own group's number cannot be anyone else's."""
        os.killpg(0, signal.SIGTERM)                                   # _exec itself has a handler for this one
        with contextlib.suppress(subprocess.TimeoutExpired):
            p.wait(10)
        time.sleep(0.2)
        os.killpg(0, signal.SIGKILL)

    def used_mb(self):
        return 0                                                       # _exec reports its largest process

    def out_of_memory(self):
        """Which limit stopped the job, or None."""
        return None

    def close(self):
        pass


class Systemd(Group):
    """System units, so nothing depends on a login session. The dash in heavy-ID.slice puts it inside heavy.slice."""

    def __init__(self, job):
        super().__init__(job)
        self.unit, self.group = f"heavy-job-{job['id']}.service", f"/sys/fs/cgroup/{family()}.slice/{self.slice()}"

    def slice(self):
        return f"{family()}-{self.job['id']}.slice"

    def cpus(self):
        """This job's processors: the next `cores` for each place in the queue, starting over when they run out.
        Two jobs can share some (slots * cores above the machine's, or `cores` changed while one runs): slower, not wrong."""
        n, every = self.job["limits"]["cores"], os.cpu_count()
        return ",".join(str((self.job["place"] * n + i) % every) for i in range(min(n, every)))

    def run(self, unit, cmd, *props):
        sh("sudo", "-n", "systemd-run", "-q", "--collect", "--unit", unit, "--uid", str(os.getuid()), "--gid", str(os.getgid()),
           *(x for p in props for x in ("-p", p)), "--", *cmd)

    def supervisor(self, cmd):
        log = os.path.join(self.dir, "super.log")
        self.run(f"heavy-super-{self.job['id']}-{secrets.token_hex(2)}", cmd, f"StandardOutput=append:{log}", f"StandardError=append:{log}")

    def prepare(self):
        with locked():                                                 # two jobs may both find the parent slice missing
            lim, parent = self.job["limits"], f"{family()}.slice"
            for name, mb in ((parent, lim["total_mb"]), (self.slice(), lim["memory_mb"])):
                if sh("systemctl", "is-active", name, check=False) != "active":
                    sh("sudo", "-n", "busctl", "call", "org.freedesktop.systemd1", "/org/freedesktop/systemd1", "org.freedesktop.systemd1.Manager",
                       "StartTransientUnit", "ssa(sv)a(sa(sv))", name, "fail", "3", "MemoryMax", "t", str(mb << 20), "MemorySwapMax", "t", "0",
                       "CPUWeight", "t", "20" if name == parent else "100", "0")          # the machine's other work (weight 100) goes first
                elif name == parent:
                    sh("sudo", "-n", "systemctl", "set-property", "--runtime", name, f"MemoryMax={mb << 20}", "CPUWeight=20")
            if lim.get("cores"):                                       # before anything runs in it, containers included
                sh("sudo", "-n", "systemctl", "set-property", "--runtime", self.slice(), f"AllowedCPUs={self.cpus()}")
            until = time.time() + 10
            while not os.path.exists(f"{self.group}/memory.oom.group"):
                if time.time() > until:
                    raise Stop(f"{self.slice()} did not start")
                time.sleep(0.05)
            # The kernel then stops the whole job, containers included, instead of one process of it.
            sh("sudo", "-n", "sh", "-c", f"echo 1 > {self.group}/memory.oom.group")

    def start(self, cmd):
        self.run(self.unit, cmd, f"Slice={self.slice()}", f"RuntimeMaxSec={self.job['timeout_min'] * 60 + 30}", "TimeoutStopSec=10")

    def lead(self, p, job):
        p.wait()                                                       # the unit is stopped from outside

    def end(self, p):
        pass

    def alive(self):
        state = sh("systemctl", "show", "-p", "ActiveState", "--value", self.unit, check=False)
        return state not in ("inactive", "failed")                     # no answer = assume it still runs

    def stop(self):
        sh("sudo", "-n", "systemctl", "stop", self.unit, check=False)

    def stat(self, name):
        try:
            with open(f"{self.group}/{name}") as f:
                return dict(x.split() for x in f.read().splitlines())
        except (OSError, ValueError):
            return {}

    def used_mb(self):
        s = self.stat("memory.stat")                                   # without the file cache, which is given back under pressure
        return (int(s.get("anon", 0)) + int(s.get("shmem", 0))) >> 20

    def out_of_memory(self):
        seen, lim = self.stat("memory.events"), self.job["limits"]
        if not int(seen.get("oom_kill", 0)):
            return None
        return f"the memory limit of {lim['memory_mb']} MB" if int(seen.get("oom", 0)) else \
            f"the limit of {lim['total_mb']} MB for all jobs together; try again when fewer run"

    def close(self):
        sh("sudo", "-n", "systemctl", "stop", self.slice(), check=False)


def isolation(job):
    return (Systemd if job["limits"]["isolation"] == "systemd" else Group)(job)


# ---------- containers ----------------------------------------------------------------------

def label_root():
    return hashlib.sha1(os.path.realpath(root()).encode()).hexdigest()[:12]


def job_labels(jid):
    return {"heavy.root": label_root(), "heavy.job": jid}


def docker_socket():
    where = os.environ.get("DOCKER_HOST") or sh("docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}", check=False) or ""
    path = where[len("unix://"):] if where.startswith("unix://") else "/var/run/docker.sock"
    return path if os.path.exists(path) else None


def containers(*filters):
    """Ids of matching containers. Raises when Docker does not answer: unknown is not none."""
    return sh("docker", "ps", "-aq", *(x for f in filters for x in ("--filter", f"label={f}"))).split()


def remove_containers(jid):
    """Remove the job's containers until none is left. Docker may still be creating one it had accepted."""
    clear = 0
    for _ in range(40):
        ids = containers(f"heavy.root={label_root()}", f"heavy.job={jid}")
        clear = 0 if ids else clear + 1
        if clear == 2:
            return
        if ids:
            sh("docker", "rm", "-fv", *ids, check=False)
        time.sleep(0.2)
    raise Stop(f"containers of job {jid} cannot be removed")


def sweep():
    """Containers of jobs that are over: one can appear after its job was cleaned up."""
    rows = sh("docker", "ps", "-a", "--filter", f"label=heavy.root={label_root()}", "--format", '{{.ID}} {{.Label "heavy.job"}}').splitlines()
    for cid, jid in (r.split() for r in rows):
        job = job_of(jid)
        if not job or job["state"] in FINAL:
            sh("docker", "rm", "-fv", cid, check=False)


def relabel(head, body, labels, parent):
    """A 'create container' request with the job's label and slice in it."""
    spec = json.loads(body)
    spec["Labels"] = {**(spec.get("Labels") or {}), **labels}
    if parent:
        spec["HostConfig"] = {**(spec.get("HostConfig") or {}), "CgroupParent": parent}
    body = json.dumps(spec).encode()
    lines = [x for x in head if not re.match(rb"(content-length|transfer-encoding):", x, re.I)]
    return lines + [b"Content-Length: %d" % len(body)], body


class Relay(socketserver.ThreadingUnixStreamServer):
    """Docker's socket for one job. Everything passes through unchanged except 'create container'."""
    daemon_threads = True

    def __init__(self, path, upstream, labels, parent, on_create):
        self.upstream, self.labels, self.parent, self.on_create = upstream, labels, parent, on_create
        super().__init__(path, self.Request)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    class Request(socketserver.StreamRequestHandler):
        rbufsize = 0

        def body(self, head):
            f = self.connection.makefile("rb")
            size = next((int(x.split(b":")[1]) for x in head if x.lower().startswith(b"content-length:")), None)
            if size is not None:
                return f.read(size)
            out = b""
            while True:                                                # chunked
                n = int(f.readline().split(b";")[0], 16)
                out += f.read(n)
                f.readline()
                if not n:
                    return out

        def handle(self):
            raw = b""
            while not raw.endswith(b"\r\n\r\n"):                       # byte by byte: what follows is not ours to read
                c = self.connection.recv(1)
                if not c:
                    return
                raw += c
            head, body = raw[:-4].split(b"\r\n"), b""
            if re.match(rb"POST (/v[\d.]+)?/containers/create[? ]", head[0]):
                if not self.server.on_create():
                    return
                head, body = relabel(head, self.body(head), self.server.labels, self.server.parent)
            if not any(re.match(rb"connection:.*upgrade", x, re.I) for x in head):
                head = [x for x in head if not x.lower().startswith(b"connection:")] + [b"Connection: close"]   # one request each
            with socket.socket(socket.AF_UNIX) as up:
                up.connect(self.server.upstream)
                up.sendall(b"\r\n".join(head) + b"\r\n\r\n" + body)
                t = threading.Thread(target=self.copy, args=(self.connection, up), daemon=True)
                t.start()
                self.copy(up, self.connection)

        @staticmethod
        def copy(a, b):
            with contextlib.suppress(OSError):
                while True:
                    data = a.recv(65536)
                    if not data:
                        break
                    b.sendall(data)
            with contextlib.suppress(OSError):
                b.shutdown(socket.SHUT_WR)


def answers(port, hello):
    """True when the server itself replies: Docker accepts connections before it is up."""
    with contextlib.suppress(OSError), socket.create_connection(("127.0.0.1", port), 2) as s:
        s.settimeout(2)
        s.sendall(hello)
        return bool(s.recv(1))
    return False


def service(image, env, port, hello, labels, parent, *args):
    """Start a throwaway server and return its port once it answers."""
    cid = sh("docker", "run", "-d", *(x for k, v in labels.items() for x in ("--label", f"{k}={v}")),
             *(("--cgroup-parent", parent) if parent else ()), *(x for e in env for x in ("-e", e)),
             "-p", f"127.0.0.1::{port}", image, *args, timeout=600).splitlines()[-1]
    until = time.time() + 120
    while time.time() < until:
        where = sh("docker", "port", cid, f"{port}/tcp", check=False)
        if where and answers(int(where.splitlines()[0].rsplit(":", 1)[1]), hello):
            return int(where.splitlines()[0].rsplit(":", 1)[1])
        if sh("docker", "inspect", "-f", "{{.State.Running}}", cid, check=False) != "true":
            break
        time.sleep(0.2)
    raise Stop(f"{image} did not start: {(sh('docker', 'logs', '--tail', '5', cid, check=False) or '').strip()[-300:]}")


def services(want, labels, parent):
    """{variable: address} for the servers a run asked for."""
    env = {}
    if want.get("db"):
        port = service(f"postgres:{want['db']}", ["POSTGRES_PASSWORD=postgres", "POSTGRES_DB=test"], 5432,
                       b"\x00\x00\x00\x08\x04\xd2\x16\x2f", labels, parent,                 # "do you speak TLS?"
                       "-c", "fsync=off", "-c", "full_page_writes=off", "-c", "synchronous_commit=off")       # it need not survive a crash
        env.update({v: f"postgres://postgres:postgres@127.0.0.1:{port}/test?sslmode=disable" for v in want["db_vars"]})
    if want.get("mq"):
        port = service(MQ_IMAGE, [], 5672, b"AMQP\x00\x00\x09\x01", labels, parent)
        env.update({v: f"amqp://guest:guest@127.0.0.1:{port}/" for v in want["mq_vars"]})
    return env


# ---------- the queue ------------------------------------------------------------------------

def start_supervisor(job):
    code = at("code", job["code_id"], "heavy.py")
    job["super_at"] = time.time()
    write(at("jobs", job["id"], "job.json"), job)
    isolation(job).supervisor([sys.executable or "python3", code, "_super", root(), job["id"]])


def finish(job, state, reason="", code=None):
    """Stop what is left of a job and only then give its slot back. The one way a job ends."""
    iso, d = isolation(job), at("jobs", job["id"])
    if iso.alive():
        iso.stop()
        if iso.alive():
            raise Stop(f"job {job['id']} does not stop")
    done = read(os.path.join(d, "rc.json"))
    if done and state != "failed":                                     # it ended by itself first
        if "stopped" not in done:
            state, reason, code = "done", "", done["code"]
        elif state == "lost":
            state, reason = "stopped", done["stopped"]
        job["peak_mb"] = max(job.get("peak_mb", 0), done["peak_mb"])
    elif iso.out_of_memory():
        state, reason = "failed", f"stopped at {iso.out_of_memory()}"
    if job.get("docker"):
        remove_containers(job["id"])
    iso.close()
    if job.get("folder") and job["bring"]:
        pack(job, os.path.join(d, "bring.tar"))
    for f in ("env.json", "docker.sock"):
        with contextlib.suppress(FileNotFoundError):
            os.remove(os.path.join(d, f))
    put(job, state=state, reason=reason, code=code, ended=time.time(), peak_mb=job.get("peak_mb", 0))
    line = {k: job.get(k) for k in ("id", "repo", "command", "caller", "state", "reason", "code", "peak_mb", "db", "mq")}
    line.update(at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **times(job))
    with open(at("log.jsonl"), "a") as f:
        f.write(json.dumps(line) + "\n")
    return job


def times(job):
    """Seconds in the queue, in getting ready (files, servers) and in the command itself."""
    marks = [job["submitted"], job.get("turn"), job.get("started"), job.get("ended")]
    over = marks[3] or time.time()
    wait, setup, run = (round((marks[n + 1] or over) - marks[n], 1) if marks[n] else 0 for n in range(3))
    return {"wait_s": wait, "setup_s": setup, "run_s": run}


def recover(job):
    """A job whose supervisor is gone. It keeps its slot until its real process and containers are gone."""
    if job["boot"] != boot():
        return finish(job, "lost", "the machine restarted")
    if job["state"] == "waiting":
        if time.time() - job["super_at"] > 5:
            start_supervisor(job)
        return job
    if time.time() - job["super_at"] < 5:                              # just being started
        return job
    if isolation(job).alive():
        over = job.get("started") and time.time() - job["started"] > job["timeout_min"] * 60
        if not (over or os.path.exists(at("jobs", job["id"], "cancel"))):
            return job
        return finish(job, "stopped", "timed out" if over else "cancelled")
    return finish(job, "lost", "its supervisor died")


def look():
    """All jobs, after taking care of those whose supervisor is gone. Call it under the lock."""
    out = []
    for job in jobs():
        if job["state"] not in FINAL and not supervised(job["id"]):
            try:
                job = recover(job)
            except Stop as exc:                                        # still there: the slot stays taken
                job["reason"] = str(exc)
        out.append(job)
    return out


def folder_for(job, everyone):
    busy = {j.get("folder") for j in everyone if j["state"] in HOLDS_SLOT}
    return next(f for f in (at("work", f"{job['repo']}-{n}") for n in range(1, 1000)) if f not in busy)


def take_turn(jid):
    """Wait for a slot, first come first served. The job, now starting, or None if it ended while waiting."""
    while True:
        with locked():
            everyone = look()
            job = next((j for j in everyone if j["id"] == jid), None)
            if not job or job["state"] != "waiting":
                return None
            if os.path.exists(at("jobs", jid, "cancel")):
                finish(job, "stopped", "cancelled")
                return None
            first = next(j for j in everyone if j["state"] == "waiting")
            places = {j.get("place") for j in everyone if j["state"] in HOLDS_SLOT}
            if first["id"] == jid and sum(j["state"] in HOLDS_SLOT for j in everyone) < job["limits"]["slots"]:
                return put(job, state="starting", turn=time.time(), folder=folder_for(job, everyone), place=min(set(range(len(places) + 1)) - places))
        time.sleep(POLL)


def unpack(job):
    """The caller's files in the job's folder, or Stop. Ignored files of an earlier run stay: they are the cache."""
    repo, folder = at("repos", job["repo"] + ".git"), job["folder"]
    os.makedirs(at("work"), exist_ok=True)
    for again in (False, True):
        try:
            if os.path.isdir(folder):
                git(folder, "checkout", "-q", "-f", "--detach", job["snap"])
                git(folder, "clean", "-ffdq")
                for f in (git(folder, "ls-files", "-z", "--others", "--ignored", "--exclude-standard") or "").split("\0"):
                    if is_secret(f) and not INSTALLED.search(f):       # an earlier run's .env is settings, not cache
                        os.remove(os.path.join(folder, f))
            else:
                git(repo, "worktree", "prune")
                git(repo, "worktree", "add", "-q", "-f", "--detach", folder, job["snap"])
            break
        except Stop:
            if again:
                raise
            shutil.rmtree(folder, ignore_errors=True)
    got = trees(folder)[0]
    if got != job["tree"]:
        raise Stop(f"the files here differ from the caller's ({got[:8]}, not {job['tree'][:8]})")
    if not os.path.isdir(os.path.join(folder, job["cwd"])):
        raise Stop(f"{job['cwd']} was not sent (is it an ignored folder?)")


def job_env(job, extra):
    keep = {k: os.environ[k] for k in ("HOME", "USER", "LOGNAME", "SHELL", "PATH", "TMPDIR", "LANG", "LC_ALL") if k in os.environ}
    env = {"LANG": "C.UTF-8", **keep, **job["env"], **extra, "HEAVY_JOB": job["id"]}
    if job["private"]:                                                 # copied in by the caller: a missing one fails, never a public lookup
        env.update(GOPRIVATE=job["private"], GOVCS=",".join(f"{p}:off" for p in job["private"].split(",")) + ",public:git|hg,private:all")
    return env


def note_docker(jid):
    """Remember, before the first container exists, that this job has some. False once the job is over."""
    with locked():
        return put(job_of(jid), docker=True)["state"] not in FINAL


def supervise(jid):
    lock = open(at("jobs", jid, "super.lock"), "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return
    lock.truncate(0)
    lock.write(str(os.getpid()))
    lock.flush()
    job = take_turn(jid)
    if not job:
        return
    iso, d, end = isolation(job), at("jobs", jid), ("lost", "its supervisor failed")
    cancelled = lambda: os.path.exists(os.path.join(d, "cancel"))
    try:
        unpack(job)
        iso.prepare()
        env, sock = {}, docker_socket()
        if sock:
            sweep()
            env = {"DOCKER_HOST": f"unix://{d}/docker.sock", "TESTCONTAINERS_RYUK_DISABLED": "true"}
        if job["db"] or job["mq"]:
            note_docker(jid)
            env.update(services(job, job_labels(jid), iso.slice()))
        write(os.path.join(d, "env.json"), job_env(job, env))
        if cancelled():
            end = "stopped", "cancelled"
        else:
            with locked():
                put(job, state="running", started=time.time(), docker_socket=sock)
            iso.start([sys.executable, os.path.abspath(__file__), "_exec", root(), jid])
            while True:
                if os.path.exists(os.path.join(d, "rc.json")) or not iso.alive():
                    end = "lost", "it ended without an exit code"
                    break
                job["peak_mb"] = max(job.get("peak_mb", 0), iso.used_mb())
                if cancelled():
                    end = "stopped", "cancelled"
                    break
                if time.time() - job["started"] > job["timeout_min"] * 60:
                    end = "stopped", f"timed out after {job['timeout_min']} min"
                    break
                time.sleep(POLL)
    except (Stop, OSError, ValueError) as exc:
        end = "failed", str(exc)
    until = time.time() + 600
    while True:                                                        # the slot stays taken until it is really over
        try:
            with locked():
                job["docker"] = job_of(jid).get("docker")
                finish(job, *end)
            break
        except Stop as exc:
            print(exc, file=sys.stderr, flush=True)
            if time.time() > until:
                raise
            time.sleep(5)
    if job.get("docker"):
        time.sleep(3)
        sweep()
    tidy(job)


def execute(jid):
    """The job itself: its own process, so its exit code survives the supervisor."""
    d = at("jobs", jid)
    with locked():                                                     # so finish() sees either this lock, or a job that never starts
        job = job_of(jid)
        if job["state"] != "running":
            return
        lock = hold(os.path.join(d, "exec.lock"))
    lock.write(str(os.getpid()))                                       # for whoever looks; nothing here uses it
    lock.flush()
    env, iso, why = read(os.path.join(d, "env.json")), isolation(job), None
    if job["limits"]["isolation"] != "systemd":
        signal.signal(signal.SIGTERM, lambda *_: None)                 # a handler, not "ignore": the command would inherit that
    if job.get("docker_socket"):                                       # here, so that it lives exactly as long as the command
        Relay(os.path.join(d, "docker.sock"), job["docker_socket"], job_labels(jid), iso.slice(), lambda: note_docker(jid))
    cmd = job["command"] if len(job["command"]) > 1 else ["bash", "-c", job["command"][0]]
    if job["limits"]["isolation"] == "systemd":                        # a unit has no PATH of the user's
        cmd = ["bash", "-lc", 'exec "$@"', "heavy", *cmd]
        env["PATH"] = "/usr/local/bin:/usr/bin:/bin"
    with open(os.path.join(d, "out"), "ab") as out:
        try:
            p = subprocess.Popen(cmd, cwd=os.path.join(job["folder"], job["cwd"]), env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=out)
            why = iso.lead(p, job)
            code = p.returncode
        except OSError as exc:
            out.write(f"{exc}\n".encode())
            p, code = None, 127
    most = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    write(os.path.join(d, "rc.json"), {**({"stopped": why} if why else {"code": code if code >= 0 else 128 - code}),
                                       "peak_mb": most >> (20 if sys.platform == "darwin" else 10)})
    if p:
        iso.end(p)


def pack(job, path):
    base = os.path.join(job["folder"], job["cwd"])
    with tarfile.open(path, "w") as tar:
        for p in job["bring"]:
            if os.path.exists(os.path.join(base, p)):
                tar.add(os.path.join(base, p), arcname=p)


def tidy(job):
    """Drop week-old records, then idle folders, oldest first, until the rest fits."""
    with locked():
        everyone = jobs()
        for j in everyone:
            if j["state"] in FINAL and time.time() - j["ended"] > job["keep_days"] * 86400:
                git(at("repos", j["repo"] + ".git"), "update-ref", "-d", j["ref"] + "/snap", check=False)
                shutil.rmtree(at("jobs", j["id"]), ignore_errors=True)
        used, repo = {j["ref"] for j in jobs()}, at("repos", job["repo"] + ".git")
        for ref in (git(repo, "for-each-ref", "--format=%(refname)", "refs/heavy/") or "").splitlines():
            sent = re.match(r"refs/heavy/(\d+)-", ref)
            if ref.rsplit("/", 1)[0] not in used and time.time() - int(sent[1] if sent else 0) > 86400:
                git(repo, "update-ref", "-d", ref, check=False)        # sent by a caller that never submitted
        os.utime(job["folder"]) if os.path.isdir(job["folder"]) else None
        folders = sorted((at("work", n) for n in os.listdir(at("work"))), key=os.path.getmtime, reverse=True)
    total = 0
    for f in folders:
        total += int((sh("du", "-sk", f, check=False, timeout=600) or "0").split()[0])
        if total <= job["folders_gb"] << 20:
            continue
        with locked():
            if f in {j.get("folder") for j in jobs() if j["state"] in HOLDS_SLOT}:
                continue
            gone = f"{f}.gone-{secrets.token_hex(3)}"
            os.rename(f, gone)
        shutil.rmtree(gone, ignore_errors=True)


# ---------- what callers ask for -------------------------------------------------------------

def op_hello():
    for d in ("jobs", "repos", "work", "code"):
        os.makedirs(at(d), mode=0o700, exist_ok=True)
    with locked():
        return {"root": root()}


def op_ready():
    """An AWS machine: whether its tools are in and it still takes jobs."""
    return os.path.exists(at("ready")) and not os.path.exists(at("closed"))


def op_close():
    """An AWS machine about to end takes no more jobs, unless one is live or a result is not in the bucket yet."""
    op_hello()
    with locked():
        everyone = look()
        live = [j["id"] for j in everyone if j["state"] not in FINAL]
        unsaved = [j["id"] for j in everyone if j["state"] in FINAL and not os.path.exists(at("jobs", j["id"], "stored"))]
        if not live and not unsaved:
            open(at("closed"), "w").close()
        return {"live": live, "unsaved": unsaved}


def op_repo(name):
    path = at("repos", name + ".git")
    with locked():
        if not os.path.isdir(path):
            sh("git", "init", "-q", "--bare", path)
    return path


def op_modules(files):
    """Which of these module files this machine's Go lacks, and where they belong."""
    cache = sh("bash", "-lc", "go env GOMODCACHE").splitlines()[-1] + "/cache/download"
    return {"cache": cache, "lacks": [f for f in files if not os.path.exists(os.path.join(cache, f))]}


def op_modules_in(tmp, cache, files):
    for f in sorted(files, key=lambda f: not f.endswith("zip")):       # the archive before what vouches for it
        os.makedirs(os.path.dirname(os.path.join(cache, f)), exist_ok=True)
        os.replace(os.path.join(tmp, f), os.path.join(cache, f))
    shutil.rmtree(tmp)
    return True


IDENTITY = ("repo", "commit", "tree", "command", "cwd", "env", "db", "mq", "db_vars", "mq_vars", "private", "limits", "history", "bring", "timeout_min")


def key_of(spec):
    return hashlib.sha1(json.dumps([spec[k] for k in IDENTITY], sort_keys=True).encode()).hexdigest()


def twin(everyone, key):
    """The waiting or running job that is the same as this one, or None."""
    return next((j for j in everyone if j["key"] == key and j["state"] not in FINAL and not os.path.exists(at("jobs", j["id"], "cancel"))), None)


def op_has(key):
    with locked():
        return bool(twin(look(), key))


def op_submit(spec, token):
    """Queue a job, or return the one this token or an identical waiting or running job already stands for."""
    files = snapshot_lib.sources(os.path.abspath(__file__))
    code_id = hashlib.sha1(json.dumps(files, sort_keys=True).encode()).hexdigest()[:12]
    key = key_of(spec)
    with locked():
        if not os.path.isdir(at("code", code_id)):
            tmp = at("code", f"{code_id}.{os.getpid()}")
            os.makedirs(tmp, exist_ok=True)
            for name, text in files.items():
                with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                    f.write(text)
            os.rename(tmp, at("code", code_id))
        everyone = look()
        for j in everyone:
            if token in j["tokens"]:
                return {"id": j["id"], "how": "resent", "waited": time.time() - j["submitted"]}
        j = twin(everyone, key)
        if j:
            put(j, tokens=j["tokens"] + [token])
            git(at("repos", j["repo"] + ".git"), "update-ref", "-d", spec["ref"] + "/snap", check=False)    # the job has its own
            return {"id": j["id"], "how": "joined", "waited": time.time() - j["submitted"]}
        if os.path.exists(at("closed")):
            raise Stop("the AWS machine is ending; run it again")
        job = {**spec, "id": secrets.token_hex(4), "seq": max([j["seq"] for j in everyone], default=0) + 1, "key": key, "tokens": [token],
               "state": "waiting", "submitted": time.time(), "boot": boot(), "code_id": code_id}
        os.makedirs(at("jobs", job["id"]), mode=0o700)
        open(at("jobs", job["id"], "out"), "w").close()
        start_supervisor(job)
        return {"id": job["id"], "how": "new"}


def op_job(jid):
    with locked():
        look()                                                         # a program may poll this and nothing else
    job = job_of(jid)
    if job:
        job = {k: v for k, v in {**job, **times(job)}.items() if k not in ("env", "tokens", "key")}
    return job


def op_cancel(jid):
    if not job_of(jid):
        return None
    open(at("jobs", jid, "cancel"), "w").close()
    until = time.time() + 40
    while time.time() < until:
        with locked():
            job = next(j for j in look() if j["id"] == jid)
        if job["state"] in FINAL:
            break
        time.sleep(POLL)
    return op_job(jid)


def op_list():
    with locked():
        return [{**{k: j.get(k) for k in ("id", "state", "repo", "command", "caller", "code", "reason")}, **times(j)} for j in look()]


def raw_follow(jid, offset):
    """The job's output from `offset` on, as it comes, until the job is over. Its place in the queue goes to stderr."""
    said, looked = None, time.time()
    with open(at("jobs", jid, "out"), "rb") as f:
        f.seek(offset)
        while True:
            if time.time() - looked > 3:                               # whoever watches also replaces a dead supervisor
                looked = time.time()
                with locked():
                    look()
            job = job_of(jid)
            data = f.read(1 << 16)
            while data:
                sys.stdout.buffer.write(data)
                data = f.read(1 << 16)
            sys.stdout.buffer.flush()
            if job["state"] in FINAL:
                return
            if job["state"] == "waiting":
                ahead = sum(j["state"] not in FINAL and j["seq"] < job["seq"] for j in jobs())
                if said != ahead and time.time() - job["submitted"] > 1:
                    said = ahead
                    say(f"waiting, {ahead} ahead")
            time.sleep(POLL)


def raw_brought(jid):
    with open(at("jobs", jid, "bring.tar"), "rb") as f:
        shutil.copyfileobj(f, sys.stdout.buffer)


# =================== the caller's half =====================================================

class Host(snapshot_lib.Host):
    main = os.path.abspath(__file__)

    def __init__(self, name, label=None, ssh_file=None):
        super().__init__(name)
        self.label, self.ssh_file = label or name, ssh_file

    def argv(self, cmd):
        first, *rest = super().argv(cmd)
        return [first, *(("-F", self.ssh_file) if self.ssh_file else ()), *rest]

    def raw(self, fn, **kw):
        """Start fn over there with its stdout as a stream."""
        p = subprocess.Popen(self.argv("python3 -"), stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        with contextlib.suppress(BrokenPipeError):
            p.stdin.write(self.program("_raw", fn, kw))
            p.stdin.close()
        return p


def this_host():
    return (sh("hostname", "-s", check=False) or socket.gethostname().split(".")[0]).lower()


def config():
    try:
        with open(CONFIG, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        return None
    import ship_lib
    try:
        conf = ship_lib.toml_loads(text)
        for name, r in conf["runner"].items():
            for k in ("slots", "memory_mb", "total_mb"):
                if not isinstance(r[k], int) or r[k] < 1:
                    raise ValueError(f"runner.{name}.{k} must be a whole number above 0")
            if r["isolation"] not in ("systemd", "none"):
                raise ValueError(f"runner.{name}.isolation must be systemd or none")
            if "cores" in r and (not isinstance(r["cores"], int) or r["cores"] < 1 or r["isolation"] != "systemd"):
                raise ValueError(f"runner.{name}.cores must be a whole number above 0, and needs isolation = \"systemd\"")
    except (ValueError, KeyError, AttributeError) as exc:
        raise Stop(f"{CONFIG}: {exc}") from None
    return conf


def runners(conf):
    """[(Host, limits)] in order of preference; the last one is this machine: its own queue if it is a runner, else one at a time."""
    me, out = this_host(), []
    for name, r in conf["runner"].items():
        limits = {**{k: r[k] for k in ("slots", "memory_mb", "total_mb", "isolation")}, "cores": r.get("cores", 0)}
        if name.lower() == me:
            return [(Host(None), limits)]
        out.append((Host(name), limits))
    return out + [(Host(None), {"slots": 1, "memory_mb": 0, "total_mb": 0, "isolation": "none"})]


def name_of(host):
    return host.label or this_host()


def again(do, what, seconds=90):
    """Do it, and once more after each dropped connection. Safe because everything sent carries a token or a hash."""
    until, pause = time.time() + seconds, 1
    while True:
        try:
            return do()
        except (Unreachable, subprocess.TimeoutExpired) as exc:
            if time.time() > until:
                raise Stop(f"{what}: {exc}") from None
            time.sleep(pause)
            pause = min(pause * 2, 15)


def left_behind(top):
    """What the job will not have: secret-looking files, ignored or not, and ignored files that a tracked file names."""
    listed = lambda *how: [f for f in (git(top, "ls-files", "-z", "--others", "--ignored", "--exclude-standard", *how) or "").split("\0") if f]
    out = [f"{f} (looks secret)" for f in secrets_in(top) + [f for f in listed() if is_secret(f) and not INSTALLED.search(f)]]
    ignored = [f for f in listed("--directory") if not f.endswith("/") and not is_secret(f)]
    names = sorted({os.path.basename(f) for f in ignored})[:200]
    if names:
        seen = git(top, "grep", "-hoFI", *(x for n in names for x in ("-e", n)), "--", ".", ":!*.gitignore", check=False) or ""
        seen = set(seen.splitlines())
        out += [f"{f} (ignored, but a tracked file names it)" for f in ignored if os.path.basename(f) in seen]
    return out


def refuse_partial(top, tree):
    """Stop if equal hashes would not mean equal files: a submodule's content and an LFS file's are not in the tree."""
    rows = [r.split("\t", 1) for r in git(top, "ls-tree", "-r", "-z", tree).split("\0") if r]
    inner = [f for meta, f in rows if meta.startswith("160000")]
    if inner:
        raise Stop(f"{inner[0]} is a repo of its own (submodule); its files would not arrive. Run the command directly")
    p = subprocess.run(["git", "-C", top, "check-attr", "-z", "--stdin", "filter"], input="\0".join(f for _, f in rows), capture_output=True, text=True)
    if p.returncode:
        raise Stop(f"git check-attr failed: {p.stderr.strip()[:200]}")
    out = p.stdout.split("\0")
    large = [f for f, value in zip(out[::3], out[2::3]) if value == "lfs"]
    if large:
        raise Stop(f"{large[0]} is in Git LFS; its content would not arrive. Run the command directly")


def snapshot(top, history):
    """(commit to send, its tree). Without history it has no parent, so only files travel."""
    tree = trees(top, secrets_in(top))[0]
    refuse_partial(top, tree)
    head = git(top, "rev-parse", "HEAD")
    if history and tree == git(top, "rev-parse", "HEAD^{tree}"):
        return head, tree, head
    fixed = {f"GIT_{who}_{k}": v for who in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "heavy"), ("EMAIL", "heavy@localhost"), ("DATE", "@0 +0000"))}
    return git(top, "commit-tree", tree, *(("-p", head) if history else ()), "-m", "heavy", env=fixed), tree, head


def private_modules(top):
    """(GOPRIVATE patterns, their module files in this machine's Go cache) for the repo's private modules."""
    names = [x for n in ("go.mod", "go.sum", "go.work", "go.work.sum") for x in (n, f"**/{n}")]
    found = (git(top, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *names) or "").split("\0")
    found = [m for m in sorted(set(found)) if m and "testdata/" not in m and os.path.exists(os.path.join(top, m))]
    patterns = (sh("go", "env", "GOPRIVATE", check=False) or "") if found else ""
    if not patterns:
        return "", []
    with tempfile.TemporaryDirectory(prefix="heavy-mod") as copy:       # go may rewrite these files, so it never sees the caller's
        for f in found:
            os.makedirs(os.path.dirname(os.path.join(copy, f)), exist_ok=True)
            shutil.copyfile(os.path.join(top, f), os.path.join(copy, f))
        return patterns, private_files(copy, [m for m in found if os.path.basename(m) == "go.mod"], patterns)


def private_files(top, mods, patterns):
    """[(cache, file)]: what this machine's Go cache holds of the private modules that these go.mod files lead to."""
    globs = [p.strip().rstrip("/") for p in patterns.split(",") if p.strip()]
    private = lambda m: any(fnmatch.fnmatchcase("/".join(m.split("/")[:g.count("/") + 1]), g) for g in globs)
    dirs, wanted = [""] if os.path.exists(os.path.join(top, "go.work")) else [os.path.dirname(m) for m in mods], set()
    for d in dirs:
        where, work = os.path.join(top, d), os.path.join(top, "go.work")
        go = ("env", f"GOWORK={work if os.path.exists(work) else 'off'}", "go", "-C", where)      # never the caller's own $GOWORK
        if d or not os.path.exists(work):
            with open(os.path.join(where, "go.mod"), encoding="utf-8") as f:
                if not any(private(w) for w in re.findall(r"^\s*(?:require\s+)?([\w.-]+\.[\w-]+/\S+)\s+v", f.read(), re.M)):
                    continue
        sh(*go, "mod", "download", check=False, timeout=600)
        graph = sh(*go, "mod", "graph", check=False, timeout=120)
        if graph is None:
            say(f"go cannot read the modules of {d or '.'}; the run may miss private ones")
        wanted |= {w for w in (graph or "").split() if "@" in w and private(w.split("@")[0])}
    cache = sh("go", "env", "GOMODCACHE") + "/cache/download"
    esc = lambda s: re.sub(r"[A-Z]", lambda m: "!" + m[0].lower(), s)
    files = [f"{esc(m)}/@v/{esc(v)}.{x}" for m, v in (w.split("@") for w in sorted(wanted)) for x in ("zip", "ziphash", "mod", "info")]
    return [(cache, f) for f in files if os.path.exists(os.path.join(cache, f))]


def send_modules(host, files):
    got = host.op("op_modules", files=[f for _, f in files])
    if not got["lacks"]:
        return
    tmp = f"{got['cache']}/heavy-{secrets.token_hex(4)}"
    p = subprocess.Popen(host.argv(f"mkdir -p {shlex.quote(tmp)} && tar -xf - -C {shlex.quote(tmp)}"), stdin=subprocess.PIPE)
    with contextlib.suppress(BrokenPipeError):
        with tarfile.open(fileobj=p.stdin, mode="w|") as tar:
            for cache, f in files:
                if f in got["lacks"]:
                    tar.add(os.path.join(cache, f), arcname=f)
        p.stdin.close()
    if p.wait():
        raise (Unreachable if p.returncode == 255 else Stop)("sending private Go modules failed")
    host.op("op_modules_in", tmp=tmp, cache=got["cache"], files=got["lacks"])


def send(host, top, name, snap, ref):
    """The snapshot into the runner's bare copy of this repo. Only what it lacks travels."""
    repo = host.op("op_repo", name=name)
    git(top, "update-ref", f"{ref}/snap", snap)
    try:
        move_refs(Host(None), host, {"path": top, "to_main": repo}, ref)
    finally:
        git(top, "update-ref", "-d", f"{ref}/snap")
    git(top, "update-ref", f"refs/heavy-sent/{name_of(host)}", snap, check=False)    # keeps the objects, so the next push sends only changes


def follow(host, jid):
    """Relay the job's output until it is over, reattaching after a dropped connection."""
    seen, until, pause = 0, None, 1
    while True:
        p = host.raw("raw_follow", jid=jid, offset=seen)
        while True:
            data = p.stdout.read1(1 << 16)
            if not data:
                break
            seen, until, pause = seen + len(data), None, 1
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
        if p.wait() == 0:
            return
        if p.returncode > 0 and p.returncode != 255:                   # it answered, and failed
            raise Stop(f"cannot read the output of job {jid} on {name_of(host)}")
        until = until or time.time() + 600
        if time.time() > until:
            raise Stop(f"lost touch with {name_of(host)}. The job goes on there: heavy.py result {jid}")
        say(f"connection to {name_of(host)} lost, trying again (job {jid} goes on)")
        time.sleep(pause)
        pause = min(pause * 2, 30)


def report(host, job):
    """The last line on stderr, and the exit code."""
    ran = f"waited {job['wait_s']:.0f}s, setup {job['setup_s']:.0f}s, ran {job['run_s']:.0f}s, peak {job.get('peak_mb', 0)} MB"
    if job["state"] == "done":
        say(f"job {job['id']} on {name_of(host)}: the command exited {job['code']} ({ran})")
        return job["code"]
    say(f"THE QUEUE FAILED, this is not a test result: job {job['id']} on {name_of(host)} {job['state']}: {job['reason']} ({ran})")
    return QUEUE_FAILED


def can_bring():
    if not hasattr(tarfile, "data_filter"):
        raise Stop("--bring needs a Python that can unpack safely: 3.12, or a later security release of 3.8 to 3.11")


def bring_back(host, job, to):
    if not job["bring"] or not job.get("folder") or job["state"] in ("failed", "lost"):
        return
    can_bring()
    p = host.raw("raw_brought", jid=job["id"])
    data = p.stdout.read()
    if p.wait():
        raise (Unreachable if p.returncode == 255 or p.returncode < 0 else Stop)(f"{name_of(host)} did not return the files of job {job['id']}")
    put_back(job, data, to)


def put_back(job, data, to):
    try:
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            names = tar.getnames()
            tar.extractall(to, filter="data")
    except tarfile.TarError as exc:
        raise Stop(f"the files of job {job['id']} cannot be unpacked: {exc}") from None
    missing = [b for b in job["bring"] if b not in names]
    if missing:
        say(f"not brought back, the job did not make it: {', '.join(missing)}")


def run_here(a):
    """No config, or already inside a job: the command in this folder, as if heavy were not there."""
    env = {**os.environ}
    if not (a.db or a.mq):
        cmd = a.command if len(a.command) > 1 else ["bash", "-c", a.command[0]]
        try:
            os.execvpe(cmd[0], cmd, env)
        except OSError as exc:
            say(str(exc))
            return 127
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    os.makedirs(at("direct"), mode=0o700, exist_ok=True)
    mine = at("direct", secrets.token_hex(4))
    lock = hold(mine)                                                  # noqa: F841 — held while this process lives
    labels = {"heavy.root": "direct", "heavy.job": os.path.basename(mine), "heavy.lock": mine}
    for row in sh("docker", "ps", "-a", "--filter", "label=heavy.root=direct", "--format", '{{.ID}} {{.Label "heavy.lock"}}').splitlines():
        cid, _, owner = row.partition(" ")
        if owner and not held(owner):                                  # left by a run that was killed
            sh("docker", "rm", "-fv", cid, check=False)
    try:
        env.update(services({"db": a.db, "mq": a.mq, "db_vars": DB_VARS, "mq_vars": MQ_VARS}, labels, None))
        code = subprocess.run(a.command if len(a.command) > 1 else ["bash", "-c", a.command[0]], env=env).returncode
        return code if code >= 0 else 128 - code
    finally:
        for cid in containers("heavy.root=direct", f"heavy.job={os.path.basename(mine)}"):
            sh("docker", "rm", "-fv", cid, check=False)
        os.remove(mine)


def aws_runner(conf):
    """(Host, limits) of the AWS machine if it is on. Looked up only when needed: it takes seconds and an AWS login."""
    if "aws" not in conf:
        return None
    import heavy_vm
    try:
        return heavy_vm.runner(heavy_vm.settings())
    except (Stop, OSError) as exc:                                     # it is extra: without it the queue goes on
        say(f"the AWS machine: {exc}")
        return None


def offer(conf, why):
    if "aws" in conf:
        import heavy_vm
        try:
            say(f"{why}: {heavy_vm.offer(heavy_vm.settings())}")
        except (Stop, OSError) as exc:
            say(f"{why}. The AWS machine: {exc}")


def free(host, limits):
    return sum(j["state"] not in FINAL for j in host.op("op_list")) < limits["slots"]


def sent(spec):
    """This machine's note that a job went to AWS, so that the same command here looks there first. From another machine, or
    while AWS cannot be asked, the job may run a second time on the first runner: rare, and cheaper than asking AWS each time."""
    return at("vm", "sent-" + key_of({**spec, "limits": None}))


def overflow(conf, host, limits, spec):
    """The AWS machine, when it already has this job or when it has room and the queue is full; else None."""
    known, full = os.path.exists(sent(spec)), not free(host, limits)
    if not (known or full) or host.op("op_has", key=key_of({**spec, "limits": limits})):
        return None
    away = aws_runner(conf)
    with contextlib.suppress(Unreachable, subprocess.TimeoutExpired):
        if away and (away[0].op("op_has", key=key_of({**spec, "limits": away[1]})) or full and free(*away)):
            return away
        if away and known:
            os.remove(sent(spec))
    return None


def reach(conf, here, spec):
    """The first runner that answers; the AWS machine, if it is on, when that one is full or silent.
    Only 'unreachable' moves on to the next; any other fault stops."""
    options = runners(conf)
    for host, limits in options[-1:] if here else options:
        try:
            host.op("op_hello")
            queue = "aws" in conf and not here and (host.name or limits["isolation"] == "systemd")
            return queue and overflow(conf, host, limits, spec) or (host, limits)
        except (Unreachable, subprocess.TimeoutExpired):
            away = aws_runner(conf)
            say(f"{host.name} is unreachable, using " + ("the AWS machine" if away else "this machine, one job at a time"))
            if away:
                return away
            offer(conf, "for more room")
    raise Stop("no machine to run on")


def nudge(conf, host, jid):
    """After ten minutes in the queue: the one thing a person could do about it."""
    with contextlib.suppress(Stop, OSError, subprocess.TimeoutExpired):
        if host.op("op_job", jid=jid)["state"] == "waiting":
            offer(conf, f"job {jid} has waited {ASK_AFTER // 60} minutes. To run it sooner, start more room, then `heavy.py cancel {jid}` and run it again")


def repo_name(top):
    """(the repo's name, a name no other repo shares): the same for every clone and worktree of it."""
    origin = re.sub(r"\.git$", "", (git(top, "remote", "get-url", "origin", check=False) or os.path.realpath(top)).rstrip("/"))
    owner_repo = "/".join(re.split(r"[:/]", origin)[-2:])
    base = re.sub(r"[^A-Za-z0-9._-]", "-", os.path.basename(owner_repo))
    return base, f"{base}-{hashlib.sha1(owner_repo.encode()).hexdigest()[:6]}"


def cmd_run(a, conf):
    top = git(".", "rev-parse", "--show-toplevel", check=False)
    if not top:
        raise Stop("not inside a git repo")
    cwd = os.path.relpath(os.path.realpath("."), os.path.realpath(top))
    for b in a.bring:
        if os.path.isabs(b) or os.path.normpath(b).startswith(".."):
            raise Stop(f"--bring {b}: must be inside this folder")
    if a.bring:
        can_bring()
    base, name = repo_name(top)
    left = left_behind(top)
    if left:
        say("not sent: " + ", ".join(left[:12]) + (f" and {len(left) - 12} more" if len(left) > 12 else ""))
    snap, tree, head = snapshot(top, a.history)
    private, modules = private_modules(top)
    ref = f"refs/heavy/{int(time.time())}-{secrets.token_hex(6)}"
    mine = (conf.get("repo") or {}).get(base) or {}
    spec = {"repo": name, "commit": head, "tree": tree, "snap": snap, "ref": ref, "cwd": cwd, "command": a.command, "history": a.history,
            "env": {k: os.environ[k] for k in (conf.get("pass") or []) + (mine.get("pass") or []) if k in os.environ},
            "db": a.db, "mq": a.mq, "db_vars": DB_VARS + (mine.get("db") or []), "mq_vars": MQ_VARS + (mine.get("mq") or []),
            "bring": [os.path.normpath(b) for b in a.bring], "private": private, "caller": this_host(),
            "timeout_min": a.timeout or conf.get("timeout_min", 60), "folders_gb": conf.get("folders_gb", 40), "keep_days": conf.get("keep_days", 7)}
    host, spec["limits"] = reach(conf, a.here, spec)
    if host.ssh_file:                                                  # it leaves every other host as it was
        os.environ["GIT_SSH_COMMAND"] = f"{os.environ['GIT_SSH_COMMAND']} -F {shlex.quote(host.ssh_file)}"
    if modules and host.name:
        again(lambda: send_modules(host, modules), "sending Go modules")
    again(lambda: send(host, top, name, snap, ref), "sending files")
    if host.ssh_file:
        open(sent(spec), "w").close()                                  # before the job is there: this command may be killed at any time
    token = secrets.token_hex(8)
    got = again(lambda: host.op("op_submit", spec=spec, token=token), "submitting the job")
    jid = got["id"]
    say(f"job {jid} on {name_of(host)}" + (", the same job was already there: following it" if got["how"] == "joined" else ""))
    if not host.ssh_file:
        late = threading.Timer(max(0, ASK_AFTER - got.get("waited", 0)), nudge, (conf, host, jid))
        late.daemon = True
        late.start()
    try:
        follow(host, jid)
    except KeyboardInterrupt:
        say(f"no longer following. The job goes on: heavy.py result {jid} · heavy.py cancel {jid}")
        return 130
    job = again(lambda: host.op("op_job", jid=jid), "reading the result")
    again(lambda: bring_back(host, job, "."), "bringing files back")
    return report(host, job)


def everywhere(conf):
    """Every machine that may hold a job; AWS is asked only when a caller gets that far."""
    yield from runners(conf)
    away = aws_runner(conf)
    if away:
        yield away


def find(conf, fn, jid):
    """(host, answer) from whichever machine knows this job."""
    dark = []
    for host, _ in everywhere(conf):
        try:
            host.op("op_hello")
            job = host.op(fn, jid=jid)
        except (Unreachable, subprocess.TimeoutExpired):
            dark.append(host.name)
            continue
        if job:
            return host, job
    return None, (f"no job {jid}" + (f" (not asked, unreachable: {', '.join(dark)})" if dark else ""))


def cmd_result(a, conf):
    host, job = find(conf, "op_job", a.id)
    if not host:
        return from_store(a, conf, job)
    if a.json:
        print(json.dumps({**job, "machine": name_of(host)}, indent=1))
        return 0
    follow(host, a.id)
    job = again(lambda: host.op("op_job", jid=a.id), "reading the result")
    again(lambda: bring_back(host, job, "."), "bringing files back")
    return report(host, job)


def from_store(a, conf, why):
    """The result of a job whose AWS machine is gone."""
    if "aws" not in conf:
        raise Stop(why)
    import heavy_vm
    with tempfile.TemporaryDirectory() as d:
        job = heavy_vm.stored(heavy_vm.settings(), a.id, d)
        if not job:
            raise Stop(why)
        if a.json:
            print(json.dumps({**job, "machine": "aws"}, indent=1))
            return 0
        with open(os.path.join(d, "out"), "rb") as f:
            shutil.copyfileobj(f, sys.stdout.buffer)
        sys.stdout.buffer.flush()
        if os.path.exists(os.path.join(d, "bring.tar")):
            can_bring()
            with open(os.path.join(d, "bring.tar"), "rb") as f:
                put_back(job, f.read(), ".")
        return report(Host(None, "aws"), job)


def cmd_cancel(a, conf):
    host, job = find(conf, "op_cancel", a.id)
    if not host:
        raise Stop(job)
    print(f"{a.id} on {name_of(host)}: {job['state']}{': ' + job['reason'] if job['reason'] else ''}")
    return 0 if job["state"] in FINAL else 1


def cmd_status(conf):
    seen = set()
    if "aws" in conf:
        import heavy_vm
        try:
            heavy_vm.status(heavy_vm.settings())
        except (Stop, OSError) as exc:
            print(f"aws: {exc}")
    for host, limits in everywhere(conf):
        if name_of(host) in seen:
            continue
        seen.add(name_of(host))
        try:
            host.op("op_hello")
            rows = host.op("op_list")
        except (Unreachable, subprocess.TimeoutExpired):
            print(f"{host.name}: unreachable")
            continue
        live, over = [r for r in rows if r["state"] not in FINAL], [r for r in rows if r["state"] in FINAL]
        print(f"{name_of(host)}: {sum(r['state'] in HOLDS_SLOT for r in live)} of {limits['slots']} slots, {sum(r['state'] == 'waiting' for r in live)} waiting")
        for r in live + over[-5:]:
            end = f"exit {r['code']}" if r["state"] == "done" else r["reason"] or ""
            print(f"  {r['id']}  {r['state']:<8} wait {r['wait_s']:.0f}s run {r['run_s']:.0f}s  {r['repo']}  {shlex.join(r['command'])[:70]}  {end}")
    return 0


def main(argv):
    served = snapshot_lib.serve(argv, globals())
    if served is not None:
        return served
    if argv[:1] == ["_raw"]:
        import base64
        fn, kw = json.loads(base64.b64decode(argv[1]))
        globals()[fn](**kw)
        return 0
    if argv[:1] in (["_super"], ["_exec"]):
        os.environ["HEAVY_STATE"] = argv[1]
        return {"_super": supervise, "_exec": execute}[argv[0]](argv[2])
    if argv[:1] == ["vm"]:
        import heavy_vm
        return heavy_vm.main(argv[1:])
    ap = argparse.ArgumentParser(prog="heavy.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    if argv[:1] in (["status"], ["result"], ["cancel"]):
        ap.add_argument("what")
        if argv[0] != "status":
            ap.add_argument("id")
        if argv[0] == "result":
            ap.add_argument("--json", action="store_true")
        a = ap.parse_args(argv)
    else:
        ap.add_argument("--db", metavar="VERSION")
        ap.add_argument("--mq", action="store_true")
        ap.add_argument("--bring", metavar="PATH", action="append", default=[])
        ap.add_argument("--history", action="store_true")
        ap.add_argument("--timeout", metavar="MIN", type=int)
        ap.add_argument("--here", action="store_true")
        cut = argv.index("--") if "--" in argv else len(argv)
        a = ap.parse_args(argv[:cut])
        a.command, a.what = argv[cut + 1:], "run"
        if not a.command:
            ap.error("no command: heavy.py [options] -- COMMAND")
        if a.db and not re.fullmatch(r"[\w][\w.-]*", a.db):
            ap.error("--db takes a Postgres image tag, such as 16 or 16.15")
    try:
        os.environ.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=15")
        conf = config()
        if a.what == "run":
            return cmd_run(a, conf) if conf and not os.environ.get("HEAVY_JOB") else run_here(a)
        if not conf:
            raise Stop(f"no queue on this machine ({CONFIG} is missing): every command runs directly")
        return {"result": lambda: cmd_result(a, conf), "cancel": lambda: cmd_cancel(a, conf), "status": lambda: cmd_status(conf)}[a.what]()
    except (Stop, OSError) as exc:
        say(f"THE QUEUE FAILED, this is not a test result: {exc}")
        return QUEUE_FAILED


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
