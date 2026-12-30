"""packet.py, the reader and closer of the old questions (10.1 task 1.2; scope 13.2: `new` refuses).

Approach: each test runs packet.py as a subprocess inside a throwaway git repo, with
HERDR_* identity pinned by env and an old item written by `old_item`, against either no queue, a dead port, or a local
http.server stub on 127.0.0.1 that records POSTs and can be told to fail. Covers the
offline `Blocked` path, idempotent retry, driver-only POST, lane-tag refusals, and
touch/stale/close state transitions.
"""
import json
import os
import socket
import subprocess
import tempfile
import threading
import time
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, HTTPServer

from _helpers import dispatch_env, run, script, load as load_script

SESSION_VARS = ("CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION_ID", "CODEX_SESSION_ID", "CODEX_THREAD_ID")
LANE = {"PACKET_MACHINE": "mba", "PACKET_WORKSPACE": "ws1", "PACKET_AGENT": "laneA"}


def put(path, text, mode="w"):
    with open(path, mode) as f:
        f.write(text)


def load(path):
    with open(path) as f:
        return json.load(f)


class Stub:
    """Local queue: records (path, body); fail=True answers 500; a seen id answers 200 when the
    body is identical and 409 when it differs; an event for an unknown packet answers 404;
    `force` (a status code) overrides everything."""

    def __init__(self):
        self.posts, self.fail, self.redirect, self.delay, ids = [], False, False, 0, {}
        self.inside, self.go = threading.Event(), threading.Event()      # a POST is here; it may be answered
        self.go.set()
        self.force, self.then = None, lambda: None    # then: what happens elsewhere once an item is stored
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_GET(self):  # where a redirected POST lands: 200, but nothing is stored
                self.send_response(200); self.end_headers()

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.inside.set()
                outer.go.wait(30)
                time.sleep(outer.delay)
                if outer.redirect:
                    self.send_response(302)
                    self.send_header("Location", outer.url + "/elsewhere"); self.end_headers()
                    return
                if outer.force:
                    code = outer.force
                elif outer.fail:
                    code = 500
                elif body["id"] in ids:
                    code = 200 if ids[body["id"]] == body else 409
                elif self.path == "/events" and body.get("packet_id") and body["packet_id"] not in ids:
                    code = 404
                else:
                    ids[body["id"]] = body; code = 201
                    outer.posts.append((self.path, body))
                    outer.then()
                self.send_response(code); self.end_headers()

            def log_message(self, *a):
                pass

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def stop(self):
        self.srv.shutdown(); self.srv.server_close()


PACKET = load_script("packet.py")


def old_item(repo, env, door="two-way", box=None, pid=None):
    """An open question as packet.py wrote it before the switch to cards, made by the session `env` describes in `repo`."""
    home = os.getcwd()
    with unittest.mock.patch.dict(os.environ, env, clear=True):
        os.chdir(repo)
        try:
            machine, workspace, agent = PACKET.lane_identity()
            doc = {"schema_version": 2, "id": pid or PACKET.new_id("pk"), "created_at": PACKET.now(), "machine": machine,
                   "workspace": workspace, "agent": agent, "repo": os.path.basename(PACKET.toplevel()),
                   "branch": PACKET.git("rev-parse", "--abbrev-ref", "HEAD"), "head_sha": PACKET.git("rev-parse", "HEAD"),
                   "unit": "10/1.2", "door": door, "type": "generic", "title": "Pick one", "context": "why", "payload": {},
                   "options": [{"id": "1", "label": "alpha", "why": "first", "recommended": True},
                               {"id": "2", "label": "beta", "why": "second", "recommended": False}], "blocks": "", "continues_on": ""}
        finally:
            os.chdir(home)
    doc["reply"] = f"[lane {machine}/{workspace}/{agent} {doc['id']}] Option 1: alpha."
    if door == "two-way":
        doc["reversal_cost"] = {"commits_stacked": 0, "as_of": doc["created_at"]}
    box = box or os.path.join(repo, ".decision-queue", "outbox")
    os.makedirs(box, exist_ok=True)
    if os.path.basename(os.path.dirname(box)) == ".decision-queue":
        put(os.path.join(os.path.dirname(box), ".gitignore"), "*\n")
    put(os.path.join(box, doc["id"] + ".json"), json.dumps(doc))
    put(os.path.join(box, doc["id"] + ".state.json"), '{"status": "open"}')
    return doc


class PacketBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = self._tmp.name
        self.g("init", "-q", "-b", "main")
        put(os.path.join(self.repo, "a.txt"), "a\n")
        self.commit("base")
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("HERDR_", "DECISION_QUEUE", "PACKET_"))
                    and k not in SESSION_VARS}
        self.env.update(LANE)

    def g(self, *a):
        subprocess.run(["git", "-C", self.repo, "-c", "user.email=t@t", "-c", "user.name=t", *a],
                       check=True, capture_output=True)

    def commit(self, msg):
        put(os.path.join(self.repo, "a.txt"), msg + "\n", "a")
        self.g("add", "-A"); self.g("commit", "-q", "-m", msg)

    def pk(self, *args, env=None, stdin=None):
        e = dict(self.env, **(env or {}))
        return run("packet.py", *args, cwd=self.repo, env=e)

    def new(self, *extra, env=None, door="two-way"):
        """(id, output) of an old item; with --driver the output is what sending it says."""
        env = {**self.env, **(env or {})}
        doc = old_item(self.repo, env, door, env.get("PACKET_OUTBOX"))
        p = self.pk("flush", *extra, env=env) if extra else None
        return doc["id"], p.stdout + p.stderr if p else ""

    def outbox(self):
        return os.path.join(self.repo, ".decision-queue", "outbox")

    def sent(self, pid):
        return os.path.exists(os.path.join(self.outbox(), f"{pid}.sent"))

    def tag(self, pid, who="mba/ws1/laneA"):
        return f"[lane {who} {pid}] Option 1: alpha."


class TestNew(PacketBase):
    def test_new_is_refused_and_names_card_py(self):  # 13.2-switch: nothing raises a packet any more
        for args in (["--door", "two-way", "--title", "t", "--unit", "u", "--option", "a::x", "--context", "b"],
                     ["--door", "one-way", "--type", "ui", "--payload-file", "p", "--driver"], ["--id", "pk-0123abcd"], []):
            with self.subTest(args=args):
                p = self.pk("new", *args)
                self.assertEqual((p.returncode, p.stdout), (1, ""), p.stderr)
                self.assertRegex(p.stderr, r"\A[^\n]*card\.py raise[^\n]*\n\Z")
                self.assertFalse(os.path.exists(os.path.join(self.repo, ".decision-queue")))

    def test_the_outbox_never_dirties_the_worktree(self):
        self.assertEqual(self.pk("event", "--kind", "done", "--body", "x").returncode, 0)
        st = subprocess.run(["git", "-C", self.repo, "status", "--porcelain"], capture_output=True, text=True)
        self.assertEqual((st.stdout.strip(), len(os.listdir(self.outbox()))), ("", 1))


class TestQueue(PacketBase):
    def test_offline_prints_blocked_and_exits_zero(self):
        # nothing listens on this port: connection refused
        pid, out = self.new("--driver", env={"DECISION_QUEUE_URL": "http://127.0.0.1:9"})
        self.assertIn("Blocked", out)
        self.assertFalse(self.sent(pid))

    def test_server_error_is_blocked_not_fatal(self):
        s = Stub(); self.addCleanup(s.stop); s.fail = True
        _, out = self.new("--driver", env={"DECISION_QUEUE_URL": s.url})
        self.assertIn("Blocked", out)
        self.assertIn("HTTP 500", out)

    def test_lane_never_posts_driver_does(self):
        s = Stub(); self.addCleanup(s.stop)
        env = {"DECISION_QUEUE_URL": s.url}
        pid, out = self.new(env=env)
        self.assertEqual(s.posts, [])
        self.pk("flush", "--driver", env=env)
        self.assertEqual([(p, b["id"]) for p, b in s.posts], [("/packets", pid)])

    def test_only_a_registered_pane_is_the_driver(self):  # Alex 86: every unregistered pane is a lane
        unreg = "no driver registration on this host"
        cases = [("driver", ("--driver",), 1, ""), ("driver", (), 0, ""),
                 ("lane", ("--driver",), 0, unreg), ("unregistered", ("--driver",), 0, unreg),
                 ("reused", ("--driver",), 0, unreg), ("other-pane", ("--driver",), 0, unreg),
                 ("none", ("--driver",), 0, unreg),
                 # 10.3-r4-03: only this host's normalized name counts
                 ("alias", ("--driver",), 0, unreg), ("blank-host", ("--driver",), 0, unreg),
                 ("other-host", ("--driver",), 0, unreg),
                 ("unreadable", ("--driver",), 0, "fail closed"),
                 # Alex 97: the registration is bound to the session that made it (10.3-r6-03)
                 ("new-session", ("--driver",), 0, "a reused pane is not the driver"),
                 ("no-session", ("--driver",), 0, "a reused pane is not the driver")]
        for mode, flag, posts, why in cases:
            with self.subTest(mode, flag=flag):
                s = Stub(); self.addCleanup(s.stop)
                env = dict(dispatch_env(self.repo, mode), DECISION_QUEUE_URL=s.url,
                           PACKET_OUTBOX=tempfile.mkdtemp(dir=self.repo))  # no bleed between cases
                out = self.new(*flag, env=env)[1]
                self.assertEqual(len(s.posts), posts)
                p = self.pk("flush", *flag, env=env)
                self.assertEqual(len(s.posts), posts, p.stdout)  # flush: a lane sends nothing either
                if why:  # --driver refused says why, and flush fails instead of a silent no-op (r3-04)
                    self.assertIn(why, out)
                    self.assertIn(why, p.stderr)
                    self.assertEqual(p.returncode, 1)
                    if why != "fail closed":  # r4-02 / r6-05: a lane is told to stop, never handed the registration
                        self.assertIn("A lane never merges or POSTs: stop, do not re-run.", p.stderr)
                        self.assertNotIn("--status", p.stderr)
                        self.assertNotIn("dispatch-log", p.stderr)

    def test_flush_resends_after_outage_and_is_idempotent(self):
        s = Stub(); self.addCleanup(s.stop)
        s.fail = True
        env = {"DECISION_QUEUE_URL": s.url}
        pid, _ = self.new("--driver", env=env)
        s.fail = False
        out = self.pk("flush", "--driver", env=env).stdout
        self.assertIn("FLUSHED 1 packets", out)
        self.assertEqual([b["id"] for _, b in s.posts], [pid])
        self.assertTrue(self.sent(pid))
        out = self.pk("flush", "--driver", env=env).stdout
        self.assertIn("FLUSHED 0 packets", out)
        # a lost sent marker re-sends, and the queue still holds one row
        os.remove(os.path.join(self.outbox(), f"{pid}.sent"))
        out = self.pk("flush", "--driver", env=env).stdout
        self.assertEqual(len(s.posts), 1)
        # the 200 duplicate from the second POST counts as sent: no Blocked note, still marked sent
        self.assertNotIn("Blocked", out)
        self.assertTrue(self.sent(pid))

    def _marker(self, name):
        return os.path.exists(os.path.join(self.outbox(), name))

    def test_409_is_a_conflict_not_a_send(self):  # driver finding: 409 used to count as sent
        s = Stub(); self.addCleanup(s.stop)
        env = {"DECISION_QUEUE_URL": s.url}
        pid, _ = self.new("--driver", env=env)
        path = os.path.join(self.outbox(), f"{pid}.json")
        doc = load(path); doc["title"] = "changed"; put(path, json.dumps(doc))
        os.remove(os.path.join(self.outbox(), f"{pid}.sent"))
        p = self.pk("flush", "--driver", env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("Conflict:", p.stdout)
        self.assertFalse(self.sent(pid))
        self.assertTrue(self._marker(f"{pid}.conflict"))
        out = self.pk("flush", "--driver", env=env).stdout
        self.assertIn("FLUSHED 0 packets", out)
        self.assertIn(".conflict", out)
        self.assertEqual(len(s.posts), 1)  # flush did not retry the conflicted id

    def test_400_is_rejected_once_never_retried(self):
        s = Stub(); self.addCleanup(s.stop); s.force = 400
        env = {"DECISION_QUEUE_URL": s.url}
        pid, out = self.new("--driver", env=env)
        self.assertIn("Rejected:", out)
        self.assertIn("HTTP 400", out)
        self.assertNotIn("Blocked", out)
        self.assertFalse(self.sent(pid))
        self.assertTrue(self._marker(f"{pid}.rejected"))
        s.force = None
        out = self.pk("flush", "--driver", env=env).stdout
        self.assertIn("FLUSHED 0 packets", out)
        self.assertIn(".rejected", out)
        self.assertEqual(s.posts, [])

    def test_other_4xx_stay_blocked_and_retry(self):  # 10.1-r7-01
        s = Stub(); self.addCleanup(s.stop)
        env = {"DECISION_QUEUE_URL": s.url}
        for code in (401, 403, 404, 408, 429):
            s.force = code
            pid, out = self.new("--driver", env=env)
            self.assertIn("Blocked", out, code)
            self.assertFalse(self._marker(f"{pid}.rejected") or self._marker(f"{pid}.conflict"), code)
            s.force = None
            out = self.pk("flush", "--driver", env=env).stdout
            self.assertIn("FLUSHED 1 packets", out, code)
        for code in (413, 415, 422):
            s.force = code
            pid, out = self.new("--driver", env=env)
            self.assertIn("Rejected:", out, code)
            self.assertTrue(self._marker(f"{pid}.rejected"), code)

    def _event_of_refused_packet(self, code):
        s = Stub(); self.addCleanup(s.stop); s.force = code
        env = {"DECISION_QUEUE_URL": s.url}
        pid, _ = self.new("--driver", env=env)
        marker = "conflict" if code == 409 else "rejected"
        self.assertTrue(self._marker(f"{pid}.{marker}"))
        s.force = None
        n = len(s.posts)
        self.assertEqual(self.pk("close", pid, "--driver", env=env).returncode, 0)
        for _ in range(2):
            out = self.pk("flush", "--driver", env=env).stdout
        self.assertEqual(len(s.posts), n)  # nothing POSTed: neither packet nor close event
        evs = [f for f in os.listdir(self.outbox()) if f.startswith("evt-") and f.endswith(".json")]
        self.assertTrue(evs)
        for f in evs:
            self.assertTrue(self._marker(f[:-5] + ".rejected"))
        self.assertIn("FLUSHED 0 packets, 0 events", out)

    def test_event_of_400_packet_is_marked_not_posted(self):  # 10.1-r7-02
        self._event_of_refused_packet(400)

    def test_event_of_409_packet_is_marked_not_posted(self):  # 10.1-r7-03
        self._event_of_refused_packet(409)

    def test_resend_after_400_clears_marker_and_close_is_posted(self):  # 10.1-r10-01
        s = Stub(); self.addCleanup(s.stop); s.force = 400
        env = {"DECISION_QUEUE_URL": s.url}
        pid, _ = self.new("--driver", env=env)
        self.assertTrue(self._marker(f"{pid}.rejected"))
        s.force = None
        os.remove(os.path.join(self.outbox(), f"{pid}.rejected"))  # the cause is fixed
        p = self.pk("flush", "--driver", env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(self.sent(pid))
        self.assertFalse(self._marker(f"{pid}.rejected"))
        self.assertEqual(self.pk("close", pid, "--driver", env=env).returncode, 0)
        self.pk("flush", "--driver", env=env)  # close --driver POSTs at once; flush must not undo it
        self.assertEqual([path for path, _ in s.posts], ["/packets", "/events"])
        self.assertFalse([f for f in os.listdir(self.outbox()) if f.startswith("evt-") and f.endswith(".rejected")])

    def test_marker_unlink_failure_is_reported_and_flush_recovers(self):  # 10.1-r12-01
        s = Stub(); self.addCleanup(s.stop); s.force = 400
        env = {"DECISION_QUEUE_URL": s.url}
        pid, _ = self.new("--driver", env=env)
        s.force = None
        self.assertEqual(self.pk("close", pid, "--driver", env=env).returncode, 0)  # event marked refused
        # sitecustomize makes unlink of evt-*.rejected raise PermissionError until the flag file is gone
        inj = tempfile.mkdtemp(); self.addCleanup(lambda: __import__("shutil").rmtree(inj, True))
        flag = os.path.join(inj, "fail")
        put(flag, "")
        put(os.path.join(inj, "sitecustomize.py"),
            "import os, pathlib\n_u = pathlib.Path.unlink\n"
            "def unlink(self, *a, **k):\n"
            f"    if self.name.startswith('evt-') and self.name.endswith('.rejected') and os.path.exists({flag!r}):\n"
            "        raise PermissionError(13, 'injected')\n"
            "    return _u(self, *a, **k)\n"
            "pathlib.Path.unlink = unlink\n")
        bad = dict(env, PYTHONPATH=inj)
        os.remove(os.path.join(self.outbox(), f"{pid}.rejected"))  # the cause is fixed
        p = self.pk("flush", "--driver", env=bad)
        self.assertEqual(p.returncode, 0, p.stderr)  # harness error never stops the caller
        self.assertIn("refusal markers not cleared", p.stderr)
        self.assertTrue(self.sent(pid))
        n = len(s.posts)
        self.pk("flush", "--driver", env=bad)  # still failing: reported again, no event POSTed
        self.assertEqual(len(s.posts), n)
        os.remove(flag)  # permissions recover
        out = self.pk("flush", "--driver", env=bad).stdout
        self.assertIn("FLUSHED 0 packets, 1 events", out)
        self.assertEqual([path for path, _ in s.posts][n:], ["/events"])
        self.assertFalse([f for f in os.listdir(self.outbox()) if f.endswith(".rejected")])

    def test_flush_warns_on_missing_outbox(self):  # driver todo
        s = Stub(); self.addCleanup(s.stop)
        gone = os.path.join(self.repo, "nope")
        p = self.pk("flush", "--driver", "--outbox", gone, env={"DECISION_QUEUE_URL": s.url})
        self.assertEqual(p.returncode, 0)
        self.assertIn(f"Skipped: outbox {gone} does not exist", p.stdout)

    def test_5xx_stays_blocked_and_retries(self):
        s = Stub(); self.addCleanup(s.stop); s.force = 503
        env = {"DECISION_QUEUE_URL": s.url}
        pid, out = self.new("--driver", env=env)
        self.assertIn("Blocked", out)
        self.assertFalse(self._marker(f"{pid}.rejected") or self._marker(f"{pid}.conflict"))

    def test_event_404_is_kept_and_sent_after_the_packet(self):
        s = Stub(); self.addCleanup(s.stop)
        env = {"DECISION_QUEUE_URL": s.url}
        pid, _ = self.new()  # lane outbox only: the packet is not on the queue
        p = self.pk("event", "--driver", "--kind", "done", "--body", "hi", "--packet-id", pid, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("not on the queue yet", p.stdout + p.stderr)
        evs = [f for f in os.listdir(self.outbox()) if f.startswith("evt-") and f.endswith(".json")]
        self.assertEqual(len(evs), 1)
        self.assertFalse(any(f.endswith((".conflict", ".rejected", ".sent")) for f in os.listdir(self.outbox()) if f.startswith("evt-")))
        out = self.pk("flush", "--driver", env=env).stdout  # packets go first, then the event
        self.assertIn("FLUSHED 1 packets, 1 events", out)
        self.assertEqual([p_ for p_, _ in s.posts], ["/packets", "/events"])

    def test_driver_flushes_a_lane_outbox(self):
        s = Stub(); self.addCleanup(s.stop)
        pid, _ = self.new()  # lane writes, no POST
        out = self.pk("flush", "--driver", "--outbox", self.outbox(),
                      env={"DECISION_QUEUE_URL": s.url}).stdout
        self.assertIn("FLUSHED 1 packets", out)
        self.assertEqual([(p, b["id"]) for p, b in s.posts], [("/packets", pid)])
        self.assertTrue(self.sent(pid))

    def test_flush_stops_when_a_lane_takes_the_pane(self):  # 13.1-lane-safety-r1-09
        """The driver may send the first item; before the second, its pane is claimed for a lane. That is not an empty outbox."""
        s = Stub(); self.addCleanup(s.stop)
        for _ in range(2):
            self.new()
        env = dict(dispatch_env(self.repo, "driver"), DECISION_QUEUE_URL=s.url)
        log = os.path.join(env["HOME"], ".config/herdr/concurrency-log.jsonl")

        def claimed():
            with open(log, "a") as f:
                f.write(json.dumps({"kind": "lane", "status": "dispatched", "pane_id": env["HERDR_PANE_ID"]}) + "\n")
        s.then = claimed
        p = self.pk("flush", "--driver", "--outbox", self.outbox(), env=env)
        self.assertEqual((p.returncode, len(s.posts)), (1, 1), p.stdout + p.stderr)
        self.assertIn("FLUSHED 1 packets", p.stdout)
        self.assertIn("the rest was not sent", p.stderr)
        s.then = lambda: None
        p = self.pk("flush", "--driver", "--outbox", self.outbox(), env=dict(dispatch_env(self.repo, "driver"), DECISION_QUEUE_URL=s.url))
        self.assertEqual((p.returncode, len(s.posts)), (0, 2), "and a driver sends it later")

    def test_an_event_that_was_not_let_through_says_so(self):
        s = Stub(); self.addCleanup(s.stop)
        for mode, posts, told in (("lane", 0, True), ("driver", 1, False)):
            env = dict(dispatch_env(self.repo, mode), DECISION_QUEUE_URL=s.url, PACKET_OUTBOX=tempfile.mkdtemp(dir=self.repo))
            p = self.pk("event", "--kind", "done", "--body", "x", "--driver", env=env)
            self.assertEqual((p.returncode, len(s.posts), "--driver refused" in p.stdout), (0, posts, told), p.stdout + p.stderr)

    def test_lane_flush_sends_nothing(self):
        s = Stub(); self.addCleanup(s.stop)
        self.new()
        self.pk("flush", env={"DECISION_QUEUE_URL": s.url})
        self.assertEqual(s.posts, [])
        self.assertEqual([f for f in os.listdir(self.outbox()) if f.endswith(".sent")], [])

    def test_close_event_posts_via_driver(self):
        s = Stub(); self.addCleanup(s.stop)
        env = {"DECISION_QUEUE_URL": s.url}
        pid, _ = self.new("--driver", env=env)
        self.assertEqual(self.pk("close", pid, "--driver", env=env).returncode, 0)
        kinds = [(p, b.get("kind")) for p, b in s.posts]
        self.assertIn(("/events", "closed"), kinds)


class TestCheckReply(PacketBase):
    def check(self, text, *extra):
        return self.pk("check-reply", "--reply", text, *extra)

    def test_good_reply_accepted(self):
        pid, _ = self.new()
        p = self.check(self.tag(pid))
        self.assertEqual((p.returncode, p.stdout.strip()), (0, f"OK {pid}"))

    def test_refusals(self):
        pid, _ = self.new()
        other, _ = self.new()
        cases = {
            "no tag": "just do alpha",
            "tag not at start": f"ok so {self.tag(pid)}",
            "wrong lane": self.tag(pid, "mba/ws1/laneB"),
            "wrong machine": self.tag(pid, "homelab/ws1/laneA"),
            "unknown packet": self.tag("pkdeadbeef00"),
            "two tags": f"{self.tag(pid)} also {self.tag(other)}",
        }
        for name, text in cases.items():
            with self.subTest(name):
                p = self.check(text)
                self.assertEqual(p.returncode, 1, p.stdout)
                self.assertIn("refused", p.stderr)

    def test_closed_and_stale_refused(self):
        pid, _ = self.new()
        self.assertEqual(self.pk("close", pid).returncode, 0)
        p = self.check(self.tag(pid))
        self.assertEqual(p.returncode, 1)
        self.assertIn("closed", p.stderr)
        pid2, _ = self.new()
        self.assertEqual(self.pk("stale", pid2, "--force").returncode, 0)
        p = self.check(self.tag(pid2))
        self.assertEqual(p.returncode, 1)
        self.assertIn("stale", p.stderr)

    def test_other_lanes_packet_refused_even_with_forged_tag(self):
        pid, _ = self.new(env={"PACKET_AGENT": "laneB"})  # emitted by laneB, same outbox
        p = self.check(self.tag(pid))  # laneA presents a tag naming itself
        self.assertEqual(p.returncode, 1)
        self.assertIn("another lane", p.stderr)

    def test_genuine_packet_of_another_lane_refused(self):
        pid, _ = self.new(env={"PACKET_AGENT": "laneB"})
        p = self.check(self.tag(pid, "mba/ws1/laneB"))  # honest tag, but laneA is asking
        self.assertEqual(p.returncode, 1)
        self.assertIn("this lane is", p.stderr)

    def test_corrupt_state_fails_closed(self):
        pid, _ = self.new()
        put(os.path.join(self.outbox(), f"{pid}.state.json"), "{nope")
        self.assertEqual(self.check(self.tag(pid)).returncode, 1)

    def test_driver_checks_on_behalf_of_a_lane(self):
        pid, _ = self.new()
        p = self.pk("check-reply", "--reply", self.tag(pid), "--lane", "mba/ws1/laneA",
                    env={"PACKET_AGENT": "driver"})
        self.assertEqual(p.returncode, 0, p.stderr)

    def test_identity_outside_herdr_uses_machine_cwd_session(self):
        env = {k: v for k, v in self.env.items() if not k.startswith("PACKET_")}
        env.update(PACKET_MACHINE="mba", CLAUDE_SESSION_ID="sess1234abcd")
        self.assertRegex(old_item(self.repo, env)["reply"], r"\[lane mba/cwd-[^/]+-[0-9a-f]{6}/session-sess1234abcd pk")


class TestStateTransitions(PacketBase):
    def test_touch_counts_stacked_commits(self):
        pid, _ = self.new()
        self.commit("one"); self.commit("two")
        p = self.pk("touch", pid)
        self.assertIn("commits_stacked=2", p.stdout)
        doc = load(os.path.join(self.outbox(), f"{pid}.json"))
        self.assertEqual(doc["reversal_cost"]["commits_stacked"], 2)

    def test_touch_refuses_one_way_and_closed(self):
        ow, _ = self.new(door="one-way")
        self.assertEqual(self.pk("touch", ow).returncode, 1)
        tw, _ = self.new()
        self.pk("close", tw)
        self.assertEqual(self.pk("touch", tw).returncode, 1)

    def test_stale_only_when_head_moved(self):
        pid, _ = self.new()
        self.assertIn("current", self.pk("stale", pid).stdout)
        self.commit("moved")
        self.assertIn("STALE", self.pk("stale", pid).stdout)
        self.assertEqual(self.pk("check-reply", "--reply", self.tag(pid)).returncode, 1)

    def test_close_is_idempotent_and_unknown_id_refused(self):
        pid, _ = self.new()
        self.assertEqual(self.pk("close", pid).returncode, 0)
        self.assertIn("already closed", self.pk("close", pid).stdout)
        self.assertEqual(self.pk("close", "pkdeadbeef00").returncode, 1)

    def test_event_done_validates(self):
        p = self.pk("event", "--kind", "done", "--body", "task 1.2 done")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.pk("event", "--kind", "closed").returncode, 1)  # needs --packet-id


class Drip:
    """Raw socket server that answers with one header byte every 0.3 s for `secs` seconds:
    each socket read succeeds, so only a wall-clock deadline can stop the caller."""

    def __init__(self, secs=6):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0)); self.sock.listen(5)
        self.url = f"http://127.0.0.1:{self.sock.getsockname()[1]}"
        threading.Thread(target=self.loop, args=(secs,), daemon=True).start()

    def loop(self, secs):
        try:
            conn, _ = self.sock.accept()
            conn.settimeout(1)
            try:
                conn.recv(65536)
            except OSError:
                pass
            for ch in b"HTTP/1.1 200 OK\r\n" + b"X-Pad: " + b"a" * 200:
                conn.sendall(bytes([ch])); time.sleep(secs / 220)
            conn.close()
        except OSError:
            pass

    def stop(self):
        self.sock.close()


class TestSendPath(PacketBase):
    """10.1-r1-02 (send must not clobber concurrent state), -05 (bounded, no redirect), -06 (robust)."""

    def test_close_during_post_is_not_overwritten(self):
        s = Stub(); self.addCleanup(s.stop); s.go.clear()
        env = dict(self.env, DECISION_QUEUE_URL=s.url, PACKET_POST_TIMEOUT="30")
        pid, _ = self.new()
        proc = subprocess.Popen(["python3", script("packet.py"), "flush", "--driver"],
                                cwd=self.repo, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.addCleanup(proc.kill)
        self.assertTrue(s.inside.wait(30))
        self.assertEqual(self.pk("close", pid).returncode, 0)
        s.go.set()
        proc.communicate(timeout=10)
        self.assertEqual(load(os.path.join(self.outbox(), f"{pid}.state.json"))["status"], "closed")
        self.assertTrue(self.sent(pid))

    def test_redirect_is_a_failure_not_a_send(self):
        s = Stub(); self.addCleanup(s.stop); s.redirect = True
        pid, out = self.new("--driver", env={"DECISION_QUEUE_URL": s.url})
        self.assertIn("Blocked", out)
        self.assertIn("HTTP 302", out)
        self.assertFalse(self.sent(pid))

    def test_slow_drip_server_cannot_hold_the_caller_past_the_deadline(self):
        d = Drip(); self.addCleanup(d.stop)
        t0 = time.time()
        pid, out = self.new("--driver", env={"DECISION_QUEUE_URL": d.url, "PACKET_POST_TIMEOUT": "1"})
        self.assertLess(time.time() - t0, 3.5)
        self.assertIn("Blocked", out)
        self.assertIn("timed out", out)
        self.assertFalse(self.sent(pid))

    def test_flush_skips_a_corrupt_item_and_sends_the_rest(self):
        s = Stub(); self.addCleanup(s.stop)
        ids = [self.new()[0] for _ in range(3)]
        put(os.path.join(self.outbox(), f"{ids[1]}.json"), "{nope")
        p = self.pk("flush", "--driver", env={"DECISION_QUEUE_URL": s.url})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        self.assertIn("FLUSHED 2 packets", p.stdout)
        self.assertIn(ids[1], p.stdout)  # reported, not silent
        self.assertEqual(sorted(b["id"] for _, b in s.posts), sorted(ids[:1] + ids[2:]))

    def test_flush_skips_a_missing_packet_file(self):
        s = Stub(); self.addCleanup(s.stop)
        ids = [self.new()[0] for _ in range(2)]
        os.remove(os.path.join(self.outbox(), f"{ids[0]}.json"))
        p = self.pk("flush", "--driver", env={"DECISION_QUEUE_URL": s.url})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("FLUSHED 1 packets", p.stdout)

    def test_unreadable_files_are_exit_one_not_a_traceback(self):
        p = self.pk("check-reply", "--file", os.path.join(self.repo, "missing.txt"))
        self.assertEqual(p.returncode, 1)
        self.assertNotIn("Traceback", p.stderr)


class TestInfoAndOneWayHead(PacketBase):
    def test_one_way_reply_refused_after_head_moves(self):  # 10.1-r1-07
        pid, _ = self.new(door="one-way")
        self.assertEqual(self.pk("check-reply", "--reply", self.tag(pid)).returncode, 0)
        self.commit("moved")
        p = self.pk("check-reply", "--reply", self.tag(pid))
        self.assertEqual(p.returncode, 1)
        self.assertIn("stale", p.stderr)

    def test_one_way_reply_accepted_after_plans_only_commit(self):  # 10.1-r3-02
        pid, _ = self.new(door="one-way")
        os.makedirs(os.path.join(self.repo, "plans"), exist_ok=True)
        put(os.path.join(self.repo, "plans", "p.md"), "x\n", "a")
        self.g("add", "-A"); self.g("commit", "-q", "-m", "plans only")
        self.assertEqual(self.pk("check-reply", "--reply", self.tag(pid)).returncode, 0)

    def test_an_iris_progress_commit_does_not_mark_a_card_stale(self):  # 13.2 Task 2.7, 13.2-agent-r1-02
        home = os.path.join(os.path.realpath(self.repo), "home")
        iris = os.path.join(home, "Projects", "wellmed", "kalpa-iris")
        os.makedirs(os.path.join(iris, "plans"))
        for folder in ("iris-docs/plans", "app/plans"):          # both have an index; only the first is where IRIS keeps its plans
            os.makedirs(os.path.join(iris, folder))
            put(os.path.join(iris, folder, "PLANS-INDEX.md"), "index\n")
        self.repo, env = iris, {"HOME": home}
        self.g("init", "-q")
        self.g("add", "-A"); self.g("commit", "-q", "-m", "an IRIS repo")
        pid, _ = self.new(door="one-way", env=env)

        def check(changed):
            put(os.path.join(iris, changed), "done\n")
            self.g("add", "-A"); self.g("commit", "-q", "-m", "progress")
            return self.pk("check-reply", "--reply", self.tag(pid), env=env)
        p = check("iris-docs/plans/progress.md")
        self.assertEqual(p.returncode, 0, p.stderr)
        p = check("plans/release.py")                            # r2-06
        self.assertEqual(p.returncode, 1)
        self.assertIn("plans/release.py", p.stderr)
        p = check("app/plans/progress.md")
        self.assertEqual(p.returncode, 1)
        self.assertIn("app/plans", p.stderr)

    def test_which_folder_holds_a_repos_plans(self):  # 13.2-agent-r2-06
        packet, home = load_script("packet.py"), os.path.join(os.path.realpath(self.repo), "home")
        with unittest.mock.patch.dict(os.environ, HOME=home):
            for repo, plans, holds in (("Projects/ai-skills", "Projects/ai-skills/plans", ("plans/",)),
                                       ("Projects/pmg/app", None, ()),                       # its docs are not cloned
                                       ("Projects/pmg/app", "Projects/pmg/pmg-docs/plans", ()),
                                       ("elsewhere/app", None, ("plans/",))):
                with self.subTest(repo=repo, plans=plans):
                    self.repo = os.path.join(home, repo)
                    os.makedirs(self.repo, exist_ok=True)
                    self.g("init", "-q")
                    if plans:
                        os.makedirs(os.path.join(home, plans), exist_ok=True)
                    self.assertEqual(packet.plans_folders(self.repo), holds)
            self.assertEqual(packet.plans_folders("/"), ())                                   # git does not answer

    def test_a_queue_that_moved_to_cards_keeps_every_packet(self):  # 13.2: 410 `moved`
        q = Stub()
        self.addCleanup(q.stop)
        q.force = 410
        env = {"DECISION_QUEUE_URL": q.url}
        pid, out = self.new("--driver", env=env)
        self.assertIn("raise it with card.py", out)
        two, _ = self.new()
        p = self.pk("flush", "--driver", env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        for i in (pid, two):                             # one that is kept does not hide the next
            self.assertIn(f"packet {i} kept", p.stdout)
            self.assertFalse(self.sent(i))
        self.assertEqual([f for f in os.listdir(self.outbox()) if f.endswith((".rejected", ".conflict"))], [])
        q.force = None
        self.pk("flush", "--driver", env=env)
        self.assertTrue(self.sent(pid) and self.sent(two))

    def test_one_way_reply_refused_when_plans_and_code_move(self):  # 10.1-r3-02
        pid, _ = self.new(door="one-way")
        os.makedirs(os.path.join(self.repo, "plans"), exist_ok=True)
        put(os.path.join(self.repo, "plans", "p.md"), "x\n", "a")
        self.commit("code too")
        p = self.pk("check-reply", "--reply", self.tag(pid))
        self.assertEqual(p.returncode, 1)
        self.assertIn("a.txt", p.stderr)

    def test_one_way_reply_refused_after_history_rewrite(self):  # 10.1-r3-02
        pid, _ = self.new(door="one-way")
        self.g("commit", "-q", "--amend", "--allow-empty", "-m", "rewritten")
        p = self.pk("check-reply", "--reply", self.tag(pid))
        self.assertEqual(p.returncode, 1)
        self.assertIn("stale", p.stderr)

    def test_two_way_reply_still_accepted_after_head_moves(self):
        pid, _ = self.new()
        self.commit("moved")
        self.assertEqual(self.pk("check-reply", "--reply", self.tag(pid)).returncode, 0)

    def test_one_way_reply_refused_when_head_unreadable(self):
        pid, _ = self.new(door="one-way")
        with tempfile.TemporaryDirectory() as elsewhere:
            odd = os.path.join(elsewhere, "box")  # not <repo>/.decision-queue/outbox
            subprocess.run(["cp", "-R", self.outbox(), odd], check=True)
            p = run("packet.py", "check-reply", "--reply", self.tag(pid), "--outbox", odd,
                    cwd=elsewhere, env=self.env)
        self.assertEqual(p.returncode, 1)
        self.assertIn("cannot read HEAD", p.stderr)

    def test_driver_outside_the_repo_checks_the_lane_repos_head(self):
        pid, _ = self.new(door="one-way")
        with tempfile.TemporaryDirectory() as elsewhere:
            p = run("packet.py", "check-reply", "--reply", self.tag(pid), "--outbox", self.outbox(),
                    "--lane", "mba/ws1/laneA", cwd=elsewhere, env=self.env)
        self.assertEqual(p.returncode, 0, p.stderr)


class TestSessionIdentity(PacketBase):  # 10.1-r1-01
    def env_no_lane(self, **extra):
        env = {k: v for k, v in self.env.items() if not k.startswith("PACKET_")}
        env["PACKET_MACHINE"] = "mba"
        env.update(extra)
        return env

    def test_claude_code_session_id_is_read(self):
        doc = old_item(self.repo, self.env_no_lane(CLAUDE_CODE_SESSION_ID="abcd1234efgh"))
        self.assertEqual(doc["agent"], "session-abcd1234efgh")

    def test_codex_own_thread_id_is_a_session(self):  # 13.2-switch-r1-07: dispatch-log.py registers a driver by it
        doc = old_item(self.repo, self.env_no_lane(CODEX_THREAD_ID="abcd1234efgh"))
        self.assertEqual(doc["agent"], "session-abcd1234efgh")

    def test_subdirectory_resolves_to_the_same_lane(self):
        env = self.env_no_lane(CLAUDE_CODE_SESSION_ID="abcd1234efgh")
        doc = old_item(self.repo, env)
        sub = os.path.join(self.repo, "deep", "dir"); os.makedirs(sub)
        p = run("packet.py", "check-reply", "--reply", doc["reply"], cwd=sub, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn(doc["id"], p.stdout)

    def test_no_session_id_and_check_reply_needs_an_explicit_lane(self):
        env = self.env_no_lane()
        tag = old_item(self.repo, env)["reply"]
        p = run("packet.py", "check-reply", "--reply", tag, cwd=self.repo, env=env)
        self.assertEqual(p.returncode, 1)
        self.assertIn("--lane", p.stderr)
        lane = tag[len("[lane "):].split(" ")[0]
        p = run("packet.py", "check-reply", "--reply", tag, "--lane", lane, cwd=self.repo, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)


class TestHarnessErrorsNeverStop(unittest.TestCase):
    """A bad harness setting or an unwritable outbox never stops the caller."""

    def setUp(self):
        self.packet = load_script("packet.py")

    def test_non_finite_or_huge_post_timeout_falls_back(self):
        from unittest import mock
        for v in ("inf", "nan", "1e30", "61", "-1", "x"):
            with mock.patch.dict(os.environ, {"PACKET_POST_TIMEOUT": v}):  # 10.1-r21-01, 10.3-r9-03
                self.assertEqual(self.packet.post_timeout(), 3.0, v)

    def test_unwritable_refusal_and_sent_markers_are_skipped_not_raised(self):  # 10.3-r9-01
        from pathlib import Path
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / "missing"
            out = self.packet._refusal(d, "pk-1", "rejected", "422", "packet pk-1")
            self.assertTrue(out.startswith("Skipped: "), out)
            self.assertIsNotNone(self.packet._mark(d / "x.sent", "ok\n"))

    def test_unwritable_event_marker_is_skipped_not_raised(self):
        from pathlib import Path
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / "missing"  # write_text raises FileNotFoundError (an OSError)
            out = self.packet._refuse_event(d, {"id": "ev-1", "packet_id": "pk-1"})
        self.assertTrue(out.startswith("Skipped: "), out)  # 10.1-r22-01

    def test_unreadable_event_marker_is_not_reported_against_a_packet(self):
        import contextlib, io
        from pathlib import Path
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            (d / "evt-ev-1.rejected").write_text("packet refused\n")
            (d / "evt-ev-1.json").write_text("{not json")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.packet._clear_refusals(d, "pk-1")
            self.assertTrue((d / "evt-ev-1.rejected").exists())
        self.assertEqual(err.getvalue(), "")  # 10.1-r20-01


if __name__ == "__main__":
    unittest.main()
