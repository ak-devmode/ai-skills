"""app_lib.py — the promote GitHub App: the review-only reviewer identity (scope 11 D64), shared
by /ship's engine (ship_lib) and driver-merge.py (Alex 74 A).

Approach: everything that touches the App lives here once — its metadata (`<app_dir>/app.json`),
its private key (macOS keychain, else `<app_dir>/app.pem` at mode 600), the RS256 App JWT signed
by openssl with the key on stdin, the per-repo installation lookup, a repo-scoped
pull_requests:write installation token cached in memory only, and the approval pinned to a judged
head SHA. Failures raise AppError (with the HTTP status where there is one); each caller maps it
to its own refusal. Subprocess calls go through a `run(cmd, timeout=, env=)` the caller passes, so
each caller's test seam still sees them. Neither the key, the JWT nor a token reaches argv, disk
or a message.
"""
import contextlib
import json
import os
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rules_lib import redact, retrying  # noqa: E402

APP_DIR = os.path.expanduser("~/.config/promote")
KEYCHAIN = ("promote-github-app", "promote")  # (service, account) on darwin
_TOKENS = {}  # (app_dir, slug) -> (token, expires_epoch); in memory only, never on disk
NO_ADMIN = "never falls back to --admin"


class AppError(Exception):
    def __init__(self, msg, status=None):
        super().__init__(msg)
        self.status = status


def _clip(s, n):
    s = " ".join(str(s or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


def run_cmd(cmd, timeout=300, env=None):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError) as e:
        return 127, "", str(e)
    return p.returncode, p.stdout, p.stderr


def b64url(data):
    import base64
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def github_http(method, url, bearer, body=None):
    """(status, json) from api.github.com. The bearer rides in a header, never argv or a log."""
    import urllib.error
    import urllib.request
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {bearer}", "Accept": "application/vnd.github+json",
                                          "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "promote-engine"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}
    except (OSError, ValueError) as e:
        return 0, {"message": type(e).__name__}


def steady(http=None):
    """`http` (github_http) with transport errors and 5xx retried: for an App lookup or minting a
    short-lived token, both safe to repeat."""
    return lambda *a: retrying(lambda: (http or github_http)(*a), lambda r: r[0] == 0 or r[0] >= 500)


def approvals_args(slug, n, sha, bot):
    """gh args listing the ids of `bot`'s approvals of `sha`: did a post whose answer was lost land?
    `bot` is the promote App's own login (bot_login): another bot's approval proves nothing."""
    return ("api", "--paginate", f"repos/{slug}/pulls/{n}/reviews", "--jq",
            f'.[] | select(.state == "APPROVED" and .commit_id == {json.dumps(sha)} '
            f'and .user.login == {json.dumps(bot)}) | .id')


def bot_login(app_dir=None, token=None):
    """The login the promote App reviews under, `<app slug>[bot]`, from app.json. A `token` minted
    here names its own app_dir (/ship's `[reviewer] app_dir`). No slug raises AppError: without the
    identity nothing can say whose approval was read."""
    app_dir = app_dir or next((d for (d, _), (t, _) in _TOKENS.items() if token and t == token), APP_DIR)
    app = load_meta(app_dir).get("slug")
    if not isinstance(app, str) or not app.strip():
        raise AppError(f"reviewer identity: {app_dir}/app.json has no `slug` — the App's own approvals cannot be told apart")
    return f"{app.strip()}[bot]"


def load_meta(app_dir):
    """app.json's metadata (app_id, slug, owner), or AppError with the setup hint."""
    try:
        with open(os.path.join(app_dir, "app.json")) as fh:
            meta = json.load(fh)
        meta["app_id"]
        return meta
    except (OSError, ValueError, KeyError, TypeError):
        raise AppError(f"no reviewer identity: {app_dir}/app.json (app_id, slug, owner) is missing or unreadable — "
                       f"the promote GitHub App is a setup step; /promote {NO_ADMIN}")


def app_key(app_dir, platform, run=run_cmd):
    """The App's PEM private key: the macOS keychain (service promote-github-app, account promote)
    on darwin, else `<app_dir>/app.pem`, which must be mode 600."""
    if platform == "darwin":
        rc, out, _ = run(["security", "find-generic-password", "-s", KEYCHAIN[0], "-a", KEYCHAIN[1], "-w"], timeout=30)
        pem = out.strip() if rc == 0 else ""
        if pem and not pem.startswith("-----"):  # `security -w` hex-encodes a multi-line secret
            try:
                pem = bytes.fromhex(pem).decode("utf-8", "replace")
            except ValueError:
                pem = ""
        where = f"keychain service {KEYCHAIN[0]} account {KEYCHAIN[1]}"
    else:
        path = os.path.join(app_dir, "app.pem")
        where = path
        try:
            if os.stat(path).st_mode & 0o077:
                raise AppError(f"reviewer identity: {path} must be mode 600 (chmod 600 {path})")
            with open(path) as fh:
                pem = fh.read()
        except OSError:
            pem = ""
    if "PRIVATE KEY-----" not in pem:
        raise AppError(f"reviewer identity: no GitHub App private key in {where} — install the promote App's key "
                       f"(a setup step); /promote {NO_ADMIN}")
    return pem


def app_jwt(app_id, pem, now):
    """RS256 App JWT signed by openssl with the key on stdin, so the key never touches disk or argv."""
    head = b64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    body = b64url(json.dumps({"iat": int(now) - 60, "exp": int(now) + 540, "iss": str(app_id)}).encode())
    signing = f"{head}.{body}".encode()
    with tempfile.NamedTemporaryFile() as data:
        data.write(signing)
        data.flush()
        try:
            p = subprocess.run(["openssl", "dgst", "-sha256", "-binary", "-sign", "/dev/stdin", data.name],
                               input=pem.encode(), capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as e:
            raise AppError(f"reviewer identity: openssl could not sign the App JWT ({type(e).__name__})")
    if p.returncode or not p.stdout:
        raise AppError("reviewer identity: openssl could not sign the App JWT with the configured key")
    return f"{head}.{body}.{b64url(p.stdout)}"


def _jwt(app_dir, platform, now, run):
    return app_jwt(load_meta(app_dir)["app_id"], app_key(app_dir, platform, run), now)


def installation(app_dir, slug, platform=None, http=None, now=None, run=run_cmd, jwt=None):
    """The App's installation id for `slug`'s owner — `GET /repos/{owner}/{repo}/installation`,
    which answers for a user and an org alike. Not installed (404) or any other answer raises
    AppError carrying the status, so a caller can tell "not installed" from "unreadable"."""
    platform, http, now = platform or sys.platform, http or github_http, now or time.time()
    jwt = jwt or _jwt(app_dir, platform, now, run)
    st, inst = http("GET", f"https://api.github.com/repos/{slug}/installation", jwt)
    if st != 200 or not isinstance(inst, dict) or not inst.get("id"):
        raise AppError(f"reviewer identity: the promote App is not installed on {slug.split('/', 1)[0]} "
                       f"(HTTP {st}) — install it there", st)
    return int(inst["id"])


def reviewer_token(app_dir, slug, platform=None, http=None, now=None, run=run_cmd):
    """D64: a short-lived installation token for the review-only App, scoped to one repo and
    pull_requests:write. The installation id is looked up per repo with the App JWT, never
    stored. Tokens live in memory only and never reach a message."""
    platform, http, now = platform or sys.platform, http or github_http, now or time.time()
    hit = _TOKENS.get((app_dir, slug))
    if hit and hit[1] - now > 300:
        return hit[0]
    jwt = _jwt(app_dir, platform, now, run)
    inst = installation(app_dir, slug, platform, http, now, run, jwt=jwt)
    st, tok = http("POST", f"https://api.github.com/app/installations/{inst}/access_tokens", jwt,
                   {"repositories": [slug.split("/", 1)[1]], "permissions": {"pull_requests": "write"}})
    token = tok.get("token") if isinstance(tok, dict) else None
    if st != 201 or not token:
        msg = _clip(redact(str((tok or {}).get("message", ""))), 120) if isinstance(tok, dict) else ""
        raise AppError(f"reviewer identity: no installation token for {slug} (HTTP {st}{': ' + msg if msg else ''})", st)
    exp = now + 3000
    with contextlib.suppress(Exception):
        import calendar
        exp = calendar.timegm(time.strptime(tok["expires_at"], "%Y-%m-%dT%H:%M:%SZ"))
    _TOKENS[(app_dir, slug)] = (token, exp)
    return token


def approve_pinned(post, head_of, slug, n, token, sha, body="review-only approval (D64)"):
    """The reviewer identity's approval, pinned to the judged head `sha`: the review is posted with
    commit_id=sha, and the PR head is read (`head_of()`) immediately before and after posting — a
    head that is not `sha` either time is a refusal (11.1-r6-01). `post(args)` runs `gh <args>`
    with the token in gh's env only (GH_TOKEN wins over the stored login); the token is scrubbed
    from any error returned. (ok, why)."""
    head = head_of()
    if head != sha:
        return False, f"the head is {str(head)[:12]}, not the judged {sha[:12]} — nothing approved; re-run"
    rc, _, err = post(["api", "-X", "POST", f"repos/{slug}/pulls/{n}/reviews", "-f", f"commit_id={sha}",
                       "-f", "event=APPROVE", "-f", f"body={body}"])
    if rc:
        return False, _clip(redact((err or "").replace(token, "[token]")), 200)
    head = head_of()
    if head != sha:
        return False, (f"the head moved to {str(head)[:12]} while {sha[:12]} was approved — the approval "
                       "covers only the judged commit; re-run")
    return True, ""
