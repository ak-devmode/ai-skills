"""The queue's real store under the fake's names, so the card tests run against either.

Approach: `CARD_STORE_QUEUE=<a queue folder> python3 -m unittest ...` starts that folder's own server once per run, in its own
Python environment (uv), on a PostgreSQL made for this run and thrown away after it, as the queue's tests/conftest.py does (PG_BIN
names the programs where they are not on the PATH). Without the variable the tests use fake_store.py.
Each test gets empty tables and a door of its own: fake_store's small server, which here passes every request on, with its own
headers. So `down`, `lose`, `calls` and a replaced `handle` work as before, while every other reply is the real one.
Alex's acts are the requests his page sends (docs/card-contract.md section 6). No script of this repo may send those.
"""
import atexit
import json
import os
import secrets
import subprocess
import urllib.error
import urllib.request

from fake_store import FakeStore, No, Queue

QUEUE = os.environ.get("CARD_STORE_QUEUE")
SERVE = r"""
import os, shutil, subprocess, sys, tempfile, threading
from decision_queue import app, cards, db
from tests.conftest import PGBIN
top = tempfile.mkdtemp(prefix="dq-pg-")
run = lambda name, *a: subprocess.run([os.path.join(PGBIN, name), "-D", top + "/data", *a], check=True, stdout=subprocess.DEVNULL)
try:
    run("initdb", "-U", "dq", "--auth=trust", "-E", "UTF8")
    run("pg_ctl", "-w", "-l", top + "/log", "-o", f"-k {top} -c listen_addresses=''", "start")      # a socket in its own folder: no port to share
    dsn = f"host={top} user=dq dbname=postgres"
    db.migrate(dsn)
    server = app.serve(dsn, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(server.server_address[1], flush=True)
    for line in sys.stdin:                                  # "later": 31 seconds pass; another line: empty tables; the end: stop
        if line == "later\n":
            with cards._runs_lock:                           # what it heard, it heard that much earlier
                cards._since -= 31
                for told in (cards._heard, cards._waits_at):
                    told.update({c: at - 31 for c, at in told.items()})
            print("later", flush=True)
            continue
        cards.restarted()
        with db.connect(dsn) as c:
            c.execute("TRUNCATE packets, events, views, cards, card_events, rulings")
        print("empty", flush=True)
finally:
    subprocess.run([os.path.join(PGBIN, "pg_ctl"), "-D", top + "/data", "-m", "immediate", "stop"], stdout=subprocess.DEVNULL)
    shutil.rmtree(top, ignore_errors=True)
"""


class Process:
    """The one server of this run."""
    url = None

    @classmethod
    def empty(cls):
        """Its address, with nothing stored."""
        if not cls.url:
            with open(os.devnull if not os.environ.get("CARD_STORE_LOG") else os.environ["CARD_STORE_LOG"], "a") as log:
                cls.p = subprocess.Popen(["uv", "run", "--frozen", "python", "-c", SERVE], cwd=QUEUE, stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=log, text=True)
            atexit.register(cls.stop)
            port = cls.p.stdout.readline().strip()
            if not port:
                raise RuntimeError("the real store did not start: CARD_STORE_LOG=<file> keeps what it says")
            cls.url = f"http://127.0.0.1:{port}"
        cls.tell("", "empty")
        return cls.url

    @classmethod
    def tell(cls, line, done):
        cls.p.stdin.write(line + "\n")
        cls.p.stdin.flush()
        assert cls.p.stdout.readline() == done + "\n", "the real store stopped"

    @classmethod
    def stop(cls):
        cls.p.communicate(timeout=30)


def ask(url, path, body=None, headers=None):
    """One request: (status, reply)."""
    raw = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url + path, raw, {"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        with e:
            return e.code, json.loads(e.read())


def press(url, path, frm="page", id=None, **body):
    """What Alex's page sends for one press: one id, made once and used again for the same press."""
    return ask(url, path, {"id": id or "ev-" + secrets.token_hex(12), "by": "alex", "from": frm, **body},
               {"X-Pressed-In": frm, "Sec-Fetch-Site": "same-origin"})


class RealStore(Queue):
    def __init__(self):
        self.real = Process.empty()
        super().__init__()

    def handle(self, path, body):
        return ask(self.real, path, body, {k: v for k, v in self.headers.items() if k.lower() not in ("host", "content-length", "connection")})

    def got(self, path):
        status, reply = ask(self.real, path)
        if status != 200:
            raise No(status, **reply)
        return reply

    @property
    def cards(self):
        """{id: its view, and `content`: what was sent, as far as the store shows it}, oldest first."""
        out = {}
        for v in reversed(self.got("/api/cards")["cards"]):
            v = self.got("/api/cards/" + v["id"])
            out[v["id"]] = {**v, "content": {**v, **v["summary"]}}
        return out

    @property
    def rulings(self):
        return {r["id"]: r for r in self.got("/api/rulings")["rulings"]}

    def state(self, cid):
        return self.got("/api/cards/" + cid)["state"]

    def scope(self, name):
        return self.got("/api/scopes/" + name)

    def pressed(self, path, **body):
        status, reply = press(self.real, path, **body)
        if status != 201:
            raise No(status, **reply)
        return reply

    def alex(self, cid, words=None, option=None, keep=False, said=False):
        body = {"said_id": self.cards[cid]["said"]["id"]} if said else {"words": words} if words else {"option": option}
        got = self.pressed(f"/api/cards/{cid}/answer", **body, **({"keep": True} if keep else {}))
        return "ru-" + got["answer"]["id"][3:] if keep else None

    def press(self, cid, option, promotion=None, place="inbox"):
        return self.pressed(f"/api/cards/{cid}/answer", frm=place, **{option: promotion or self.cards[cid]["promotion"]})["answer"]

    def later(self):
        Process.tell("later", "later")

    def undo(self, rid):
        self.pressed(f"/api/rulings/{rid}/undo")


def store():
    return RealStore() if QUEUE else FakeStore()
