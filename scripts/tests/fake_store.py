"""A stand-in for the decision queue, for the tests of card.py, answer-collector.py and card-hook.py.

Approach: the agent-side routes of the queue's docs/card-contract.md (v3) over one dict, in memory, on 127.0.0.1. Alex's own
acts are methods here (`alex`, `undo`), as no agent has a route for them. The checks run in the contract's order.
real_store.py puts the queue's own store behind the same names; the tests are the same.

  url            its address
  alex(id, words=None, option=None, keep=False)     he answers; undo(ruling): he takes a ruling back
  press(id, option, promotion=None)                 he presses "promote" or "not_now" on a production card
  later()        31 seconds pass: a run that says nothing more is gone
  cards, events  what is stored
  down           True: every request gets 503       lose = n: the next n POSTs are done, but their reply is lost
"""
import datetime
import json
import re
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from _helpers import load

lint = load("card_lint.py")
WAITS = ("open", "carried")


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class No(Exception):
    def __init__(self, status, error, **more):
        super().__init__(error)
        self.status, self.reply = status, {"error": error, **more}


class Queue:
    """The door both stores share: a server that notes each request, and is down or loses a reply when told to."""
    def __init__(self):
        self.down, self.lose, self.calls, self.headers, self.lock = False, 0, [], {}, threading.RLock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.serve(None)

            def do_POST(self):
                self.serve(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))

            def serve(self, body):
                with outer.lock:
                    outer.calls.append((self.command, self.path, body))
                    outer.headers = self.headers
                    try:
                        status, reply = (503, {"error": "unavailable"}) if outer.down else outer.handle(self.path, body)
                    except No as no:
                        status, reply = no.status, no.reply
                    lost = body is not None and not outer.down and outer.lose > 0
                    outer.lose -= lost
                if lost:
                    self.close_connection = True
                    return
                raw = json.dumps(reply).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    def take(self, scope, by):
        """A terminal elsewhere takes a scope over."""
        ask = {"id": "ev-" + secrets.token_hex(8), "by": by, "from": self.scope(scope)["turn"]}
        assert self.handle(f"/api/scopes/{scope}/owner", ask)[0] == 201


class FakeStore(Queue):
    def __init__(self):
        self.cards, self.scopes, self.rulings, self.events, self.done = {}, {}, {}, [], {}
        self.heard, self.waits_at, self.since, self.passed = {}, {}, time.monotonic(), 0
        super().__init__()

    # ---------- routes ----------

    def handle(self, path, body):
        url = urllib.parse.urlsplit(path)
        ask = dict(urllib.parse.parse_qsl(url.query))
        p = url.path.strip("/").split("/")
        if body is None:
            if p == ["api", "cards"]:
                return 200, {"now": now(), "cards": [self.view(c) for c in reversed(self.cards.values()) if self.wanted(c, ask)]}
            if p == ["api", "rulings"]:
                return 200, {"rulings": [r for r in reversed(self.rulings.values()) if all(r[k] == v for k, v in ask.items())]}
            if p[:2] == ["api", "scopes"]:
                s = self.scope("/".join(p[2:]))
                return 200, {k: s[k] for k in ("owner", "turn", "ended")}
            return 200, {**self.view(self.card(p[2])), "detail": self.card(p[2])["content"]["detail"], "events": self.events}
        if p == ["api", "cards"]:
            return self.once(path, body, lint.valid(body), self.raise_card, body)
        act = p[-1].replace("-", "_")
        if p[1] == "scopes":
            scope = "/".join(p[2:4])
            errs = lint.valid_body(act, body)
            return self.once(path, body, errs, getattr(self, act), scope, body, turn=lambda: self.scope(scope)["turn"])
        if act == "wait":                                 # no id: nothing to repeat
            errs = lint.valid_body(act, body)
            if errs:
                raise No(400, "invalid", why="; ".join(errs))
            return 200, self.wait(self.card(p[2]), body)
        if act not in ("said", "delivery", "read", "decide", "expire"):
            raise No(404, "not_found")
        return self.once(path, body, lint.valid_body(act, body), lambda: getattr(self, act)(self.card(p[2]), body), card=p[2])

    def once(self, path, body, errs, act, *args, turn=None, card=None):
        """Body, id used before, card, turn, repeat, then the act."""
        if errs:
            raise No(400, "invalid", why="; ".join(errs))
        before = self.done.get(body["id"])
        if before and before[:2] != (path, body):
            raise No(409, "id_reused")
        c = self.card(card) if card else None
        present = self.turn(c) if c else turn() if turn else None
        if "turn" in body and body["turn"] != present:
            raise No(409, "not_owner", owner=c["owner"] if c else self.scope(args[0])["owner"])
        if not before:
            before = self.done[body["id"]] = (path, body, act(*args), card or ("options" in body or "kind" in body) and body["id"])
            return 201, before[2]
        reply, c = dict(before[2]), self.cards.get(before[3])
        fresh = {"state": c["state"], "phase": c["phase"], "owner": c["owner"], "turn": self.turn(c)} if c else self.scope("/".join(path.split("/")[3:5]))
        return 200, {**{k: fresh.get(k, v) for k, v in reply.items()}, "duplicate": True}

    def scope(self, name):
        return self.scopes.setdefault(name, {"owner": None, "turn": None, "ended": [], "next": {}})

    def card(self, cid):
        if cid not in self.cards:
            raise No(404, "no_card")
        return self.cards[cid]

    def turn(self, c):
        return c["id"] if c["scope"].endswith("/0") else self.scope(c["scope"])["turn"]

    def wanted(self, c, ask):
        unread = c["state"] == "answered" and c["content"]["kind"] != "promotion" and not any(r["turn"] == self.turn(c) for r in c["reads"])
        return ("state" not in ask or c["state"] in ask["state"].split(",")) and ask.get("scope", c["scope"]) == c["scope"] \
            and ("machine" not in ask or (c["owner"] or "").startswith(ask["machine"] + "/")) and ("unread" not in ask or unread)

    def view(self, c):
        k = c["content"]
        return {**{f: c[f] for f in ("id", "scope", "phase", "state", "owner", "decision", "answer", "said", "waits", "ruling")},
                **{f: k.get(f) for f in ("business", "environment", "kind", "door", "asked_by", "blocks_phase", "task", "pattern", "pr", "promotion", "release")},
                "waited": self.waited(c),
                "summary": {f: k[f] for f in ("question", "consequence", "options", "recommended") if f in k},
                "turn": self.turn(c), "delivery": c["delivery"] if c["delivery_turn"] == self.turn(c) else None}

    def move(self, c, state, why=None):
        self.events.append({"id": c["id"], "from_state": c["state"], "to_state": state, "why": why})
        c["state"] = state
        for w in c["waits"]:
            w["to"] = w["to"] or (now() if state not in WAITS else None)

    # ---------- agents ----------

    def raise_card(self, k):
        r = None
        if "ruling" in k:
            r = self.rulings.get(k["ruling"])
            if not r or k["door"] != "two-way" or (r["business"], r["environment"]) != (k["business"], k["environment"]):
                raise No(409, "ruling_invalid", why="gone, or of another use")
        s = self.scope(k["scope"])
        c = self.cards[k["id"]] = {
            "id": k["id"], "content": k, "scope": k["scope"], "phase": k.get("phase"), "state": "open", "decision": None, "answer": None, "said": None,
            "owner": k["asked_by"] if k["scope"].endswith("/0") else s["owner"], "reads": [], "delivery": None, "delivery_turn": None, "ruling": None,
            "stopped": False, "unused": [], "n": len(self.cards),
            "waits": [{"phase": k["phase"], "from": k["created_at"], "to": None}] if k["blocks_phase"] and not r else []}
        if r:
            c.update(decision=f"Your ruling of {r['created_at'][:10]}: {r['answer']}"[:200], ruling=r["id"])
            self.move(c, "decided")
        while c["state"] in WAITS and c["phase"] in s["ended"]:
            ended = c["phase"]
            self.end(c, s["next"][ended])
            if c["phase"] == ended:
                break
        self.hear(c)
        return {"id": c["id"], "state": c["state"], "phase": c["phase"], "owner": c["owner"], "turn": self.turn(c)}

    def clock(self):
        return time.monotonic() + self.passed

    def hear(self, c, waits=False):
        self.heard[c["id"]] = self.clock()
        if waits:
            self.waits_at[c["id"]] = self.clock()

    def undecided(self, c):
        return c["content"]["kind"] == "promotion" and c["state"] in (*WAITS, "answered")

    def waited(self, c):
        at = self.waits_at.get(c["id"])
        return self.undecided(c) and not c["stopped"] and at is not None and self.clock() - at < 30

    def gone(self, c):
        """Whether the run behind this undecided card is over: one that was told of a press may still be on its way to say so."""
        return c["stopped"] and not c["answer"] or self.clock() - max(self.since, self.heard.get(c["id"], self.since)) >= 30

    def over(self, c, body):
        self.own(c, body)
        if not self.gone(c):
            raise No(409, "wrong_state", state=c["state"], why="its run may still be there")

    def run_of(self, c, body):
        if body["by"] != c["content"]["asked_by"]:
            raise No(409, "not_owner", owner=c["content"]["asked_by"])

    def wait(self, c, body):
        if c["content"]["kind"] != "promotion" or c["content"]["promotion"] != body["promotion"]:
            raise No(409, "wrong_state", state=c["state"])
        self.run_of(c, body)
        waits = body["waits"] and c["state"] in WAITS and not c["stopped"]
        for old in self.cards.values() if waits else ():         # the earlier cards that this one makes pointless
            if (self.undecided(old) and "release" in old["content"] and old["n"] < c["n"] and (
                    old["content"]["asked_by"] == body["by"] or old["scope"] == c["scope"] and not old["answer"] and self.gone(old))):
                if old["answer"]:
                    c["unused"].append(old["id"])
                old["answer"] = None
                self.move(old, "expired", "replaced")
        if not body["waits"]:
            c["stopped"] = c["stopped"] or self.undecided(c)
        self.hear(c, waits)
        return {"id": c["id"], "promotion": body["promotion"], "state": c["state"], "waited": self.waited(c), "answer": c["answer"], "unused": c["unused"]}

    def own(self, c, body, asker=False):
        if body["by"] != c["owner"] and not (asker and body["by"] == c["content"]["asked_by"]):
            raise No(409, "not_owner", owner=c["owner"])

    def closes(self, c, ok):
        if c["state"] in WAITS and c["content"]["door"] == "one-way":
            raise No(409, "needs_alex")
        if not ok:
            raise No(409, "wrong_state", state=c["state"])

    def said(self, c, body):
        self.own(c, body, asker=True)
        if c["state"] not in WAITS or c["content"]["door"] != "one-way" or c["content"]["kind"] not in ("decision", "merge"):
            raise No(409, "wrong_state", state=c["state"])
        c["said"] = {"id": body["id"], "words": body["words"], "at": now()}
        return {"said": c["said"]}

    def delivery(self, c, body):
        self.own(c, body)
        if not c["answer"] or c["content"]["kind"] == "promotion":
            raise No(409, "wrong_state", state=c["state"])
        c["delivery"], c["delivery_turn"] = {"result": body["result"], "why": body.get("why"), "at": now()}, body["turn"]
        return {"delivery": c["delivery"]}

    def read(self, c, body):
        self.own(c, body)
        if not c["answer"] or c["content"]["kind"] == "promotion":
            raise No(409, "wrong_state", state=c["state"])
        before = c["reads"][0] if c["reads"] else None
        c["reads"].append({"by": body["by"], "turn": body["turn"], "at": now()})
        c["delivery"], c["delivery_turn"] = {"result": "read", "why": None, "at": now()}, body["turn"]
        return {"state": c["state"], "answer": c["answer"], "read_before": before}

    def decide(self, c, body):
        kind, proof = c["content"]["kind"], body.get("proof")
        if proof and "promotion" in proof:
            if kind != "promotion" or c["state"] not in (*WAITS, "answered"):
                raise No(409, "wrong_state", state=c["state"])
            if proof["promotion"] != c["content"]["promotion"]:
                raise No(400, "invalid", why="is not this card's promotion")
            if "pressed" in proof or "release" in c["content"]:      # an older ship.py's card has no list: any agent closes it
                self.run_of(c, body)
            if "pressed" in proof and (c["answer"] or {}).get("id") != proof["pressed"]:
                raise No(400, "invalid", why="is not the press on this card")
            if "typed_at" in proof:
                c["answer"] = None                        # a press that got in meanwhile had no effect
        elif proof:
            if proof.get("merged") != c["content"].get("pr"):
                raise No(400, "invalid", why="names another pull request")
            self.closes(c, c["state"] == "open" and c["content"]["door"] == "two-way")
        elif "words" in body:
            self.own(c, body, asker=True)
            self.closes(c, c["state"] == "open" and kind in ("decision", "merge"))
            c["answer"] = {"id": body["id"], "words": body["words"], "option": None, "at": now(), "from": "terminal"}
        elif self.undecided(c):                               # what its journal says, once its run cannot
            self.over(c, body)
        else:
            self.own(c, body)
            if c["state"] == "open" and c["content"]["door"] == "two-way" and kind in ("decision", "merge"):
                raise No(400, "invalid", why="words: an open card closes on Alex's words")
            self.closes(c, c["state"] == "answered" and kind != "promotion")
        c["decision"] = body["decision"]
        self.move(c, "decided")
        return {"state": "decided"}

    def expire(self, c, body):
        alarm = c["content"]["kind"] == "alarm"
        if self.undecided(c):
            self.over(c, body)
            c["answer"] = None
        else:
            self.own(c, body, asker=alarm)
            self.closes(c, c["state"] == "open")
        self.move(c, "expired", body["why"])
        return {"state": "expired"}

    def owner(self, scope, body):
        s = self.scope(scope)
        if body["from"] != s["turn"]:
            raise No(409, "owner_changed", owner=s["owner"], turn=s["turn"])
        s.update(owner=body["by"], turn=body["id"])
        mine = [c for c in self.cards.values() if c["scope"] == scope]
        for c in mine:
            c["owner"] = body["by"]
        return {"owner": body["by"], "turn": body["id"], "cards": sum(c["state"] in (*WAITS, "answered") for c in mine)}

    def end(self, c, to):
        if c["content"]["kind"] == "alarm":
            return None
        if c["content"]["door"] == "two-way":
            self.move(c, "expired", "its phase ended")
            return "expired"
        self.move(c, "carried")
        c["phase"] = to or c["phase"]
        return "carried"

    def phase_end(self, scope, body):
        s, out = self.scope(scope), {"expired": [], "carried": [], "answered": []}
        if body["by"] != s["owner"]:
            raise No(409, "not_owner", owner=s["owner"])
        if {body["phase"], body["next_phase"]} & set(s["ended"]):
            raise No(409, "wrong_state", state="ended")
        s["ended"].append(body["phase"])
        s["next"][body["phase"]] = body["next_phase"]
        for c in self.cards.values():
            if c["scope"] == scope and (c["phase"] == body["phase"] or not c["phase"] and not body["next_phase"]):
                how = "answered" if c["state"] == "answered" else self.end(c, body["next_phase"]) if c["state"] in WAITS else None
                if how:
                    out[how].append(c["id"])
        return out

    # ---------- Alex ----------

    def alex(self, cid, words=None, option=None, keep=False, said=False):
        with self.lock:
            c = self.cards[cid]
            if c["state"] not in WAITS or c["content"]["kind"] not in ("decision", "merge"):
                raise No(409, "already_answered", answer=c["answer"]) if c["answer"] else No(409, "wrong_state", state=c["state"])
            words = c["said"]["words"] if said else words
            label = next((o["label"] for o in c["content"].get("options", []) if o["id"] == option), None)
            c["answer"] = {"id": "ev-" + format(len(self.events) + 1, "016x"), "words": words or label, "option": option, "at": now(), "from": "inbox"}
            self.move(c, "answered")
            if keep:
                rid = "ru-" + re.sub("^ev-", "", c["answer"]["id"])
                self.rulings[rid] = {"id": rid, "pattern": c["content"]["pattern"], "answer": c["answer"]["words"], "created_at": now(), "card_id": cid,
                                     "business": c["content"]["business"], "environment": c["content"]["environment"]}
                return rid

    def press(self, cid, option, promotion=None, place="inbox"):
        with self.lock:
            c = self.cards[cid]
            if c["answer"]:
                raise No(409, "already_answered", answer=c["answer"])
            if c["state"] not in WAITS:
                raise No(409, "wrong_state", state=c["state"])
            if (promotion or c["content"]["promotion"]) != c["content"]["promotion"]:
                raise No(400, "invalid", why="is not this card's promotion")
            if "release" not in c["content"] or not self.waited(c):
                raise No(409, "not_waiting")
            c["answer"] = {"id": "ev-" + format(len(self.events) + 1, "016x"), "words": {"promote": "Promote to production", "not_now": "Not now"}[option],
                           "option": option, "at": now(), "from": place}
            self.move(c, "answered")
            return c["answer"]

    def later(self):
        self.passed += 31

    def undo(self, rid):
        with self.lock:
            del self.rulings[rid]
