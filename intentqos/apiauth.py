"""Who may call the router's API, without the router key ever crossing the network.

The router console is plain HTTP on the home network, like most routers' admin pages. Anything sent over it can be
read by another device on the same cable or an open Wi-Fi, so the key is never sent. It signs instead:

* **Programs** put `X-IQ-Auth: <who> <time> <nonce> <signature>` on every request. The signature (HMAC-SHA256)
  covers the method, the path, the body, the time and the nonce, so a captured request cannot be changed, replayed
  or used for another call.
* **The Test Kit** gets a scoped key instead of the router key: `iqk1.test.<expiry>.<secret>`. It is derived from
  the router key, so the router checks it without storing anything; it only opens the test calls and it expires.
* **A browser** proves the key against a one-time challenge, both sides derive a session key from it, and every
  later request is signed with that. Reading the traffic gives neither the key nor a usable session.

`Authorization: Bearer <router key>` is still understood, for the router's own agent and for scripts run on the
router itself (the request never leaves it). Standard library only; shared with the controller (`Lockout`,
`NonceCache`, `sign_request`).
"""
from __future__ import annotations

import collections
import hashlib
import hmac
import secrets
import threading
import time

WINDOW_S = 300                      # a signature is good for this long, and its nonce is remembered as long
SESSION_S = 12 * 3600
CHALLENGE_S = 120
HEADER = "X-IQ-Auth"

# what a scoped key opens: (method, path prefix). Usage history, settings, devices and models are not in the list.
SCOPES = {
    "test": (("GET", "/api/state"), ("GET", "/api/system"), ("GET", "/api/setup-check"), ("GET", "/api/history"),
             ("GET", "/api/experience"), ("GET", "/api/ready"), ("GET", "/api/session"),
             ("POST", "/api/bypass"), ("POST", "/api/failover-drill"), ("POST", "/api/compare")),
}


def sign_request(secret: bytes, method: str, path: str, body: bytes, ts: str, nonce: str) -> str:
    msg = "\n".join([method, path, ts, nonce, hashlib.sha256(body).hexdigest()]).encode()
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()


def norm(key: str) -> bytes:
    """The router key as typed by a person: upper case, no spaces around it."""
    return key.strip().upper().encode()


def _derive(key: str, what: str) -> str:
    return hmac.new(norm(key), what.encode(), hashlib.sha256).hexdigest()


def scoped_key(router_key: str, scope: str, expires: float) -> str:
    """A key that opens only `scope` until `expires`; derived, so the router needs no list of issued keys."""
    if scope not in SCOPES:
        raise ValueError(f"unknown scope {scope}")
    exp = int(expires)
    return f"iqk1.{scope}.{exp}.{_derive(router_key, f'scope|{scope}|{exp}')}"


def login_proof(router_key: str, nonce: str) -> str:
    return _derive(router_key, f"login|{nonce}")


def session_key(router_key: str, nonce: str, sid: str) -> str:
    return f"iqs1.{sid}.{_derive(router_key, f'session|{nonce}|{sid}')}"


def _who_secret(key: str) -> tuple[str, bytes]:
    p = key.split(".")
    if len(p) == 4 and p[0] == "iqk1":
        return f"{p[1]}.{p[2]}", bytes.fromhex(p[3])
    if len(p) == 3 and p[0] == "iqs1":
        return f"s.{p[1]}", bytes.fromhex(p[2])
    return "key", norm(key)


def header(key: str, method: str, path: str, body: bytes = b"", now: float | None = None) -> str:
    """The X-IQ-Auth value for one request; `key` is a router key, a scoped key or a session key."""
    who, sec = _who_secret(key)
    ts, nonce = str(int(time.time() if now is None else now)), secrets.token_hex(8)
    return f"{who} {ts} {nonce} {sign_request(sec, method, path, body, ts, nonce)}"


class NonceCache:
    """Rejects a (device, nonce) seen within the signature validity window: no request replay."""

    def __init__(self, window_s: int = WINDOW_S, clock=time.time, cap: int = 200_000):
        self.window, self.clock, self.cap = window_s, clock, cap
        self.seen: dict[str, float] = {}
        self.lock = threading.Lock()

    def check(self, key: str) -> bool:
        now = self.clock()
        with self.lock:
            if len(self.seen) > self.cap:
                self.seen = {k: t for k, t in self.seen.items() if now - t < self.window}
            if key in self.seen and now - self.seen[key] < self.window:
                return False
            self.seen[key] = now
            return True


class Lockout:
    """Brute-force guard: `limit` failures within `window` seconds, per name or per client address, block further
    attempts until the window has passed."""

    def __init__(self, limit: int = 5, window: float = 900.0, clock=time.time):
        self.limit, self.window, self.clock = limit, window, clock
        self.fails: dict[str, list[float]] = {}
        self.lock = threading.Lock()

    def _recent(self, key: str, t: float) -> list[float]:
        xs = [x for x in self.fails.get(key, []) if t - x < self.window]
        self.fails[key] = xs
        return xs

    def blocked(self, user: str, ip: str) -> int:
        t = self.clock()
        with self.lock:
            if len(self.fails) > 10_000:               # an attacker's made-up names must not fill the memory
                self.fails = {k: v for k, v in self.fails.items() if v and t - v[-1] < self.window}
            worst = 0
            for k in (f"u:{user}", f"ip:{ip}"):
                xs = self._recent(k, t)
                if len(xs) >= self.limit:
                    worst = max(worst, int(self.window - (t - xs[-self.limit])))
            return worst

    def fail(self, user: str, ip: str) -> None:
        t = self.clock()
        with self.lock:
            for k in (f"u:{user}", f"ip:{ip}"):
                self._recent(k, t).append(t)

    def clear(self, user: str, ip: str) -> None:
        with self.lock:
            self.fails.pop(f"u:{user}", None)
            self.fails.pop(f"ip:{ip}", None)


Verdict = collections.namedtuple("Verdict", "scope reason")       # scope: None = refused | "key" | a scoped key's scope


class Auth:
    """The router's side: verifies signed requests, runs the browser sign-in, forgets old sessions."""

    def __init__(self, router_key: str, clock=time.time):
        self.key, self.clock = router_key, clock
        self.nonces = NonceCache(clock=clock, cap=20_000)
        self.lockout = Lockout(limit=8, window=900.0, clock=clock)
        self.challenges: dict[str, float] = {}
        self.sessions: dict[str, tuple[float, str]] = {}          # sid -> (expires, secret hex)
        self.lock = threading.Lock()

    # ------------------------------------------------------------------ signed requests
    def verify(self, value: str | None, method: str, path: str, body: bytes) -> Verdict:
        p = (value or "").split()
        if len(p) != 4:
            return Verdict(None, "sign in with the router key")
        who, ts, nonce, sig = p
        now, scope = self.clock(), "key"
        if who == "key":
            sec = norm(self.key)
        elif who.startswith("s."):
            s = self.sessions.get(who[2:])
            if s is None or s[0] < now:
                return Verdict(None, "sign in with the router key")
            sec = bytes.fromhex(s[1])
        else:
            scope, _, exp = who.partition(".")
            if scope not in SCOPES or not exp.isdigit():
                return Verdict(None, "bad signature")
            sec = bytes.fromhex(_derive(self.key, f"scope|{scope}|{exp}"))
        want = sign_request(sec, method, path, body, ts, nonce)
        if not hmac.compare_digest(want, sig):
            return Verdict(None, "bad signature")
        if not ts.isdigit() or abs(now - int(ts)) > WINDOW_S:
            return Verdict(None, "clock")                          # the caller re-signs with the router's time
        if scope != "key" and int(exp) < now:
            return Verdict(None, "this key has expired")
        if not self.nonces.check(f"{who}:{nonce}"):
            return Verdict(None, "replayed request")
        if scope != "key":
            bare = path.split("?", 1)[0]
            if not any(method == m and (bare == pre or bare.startswith(pre + "/")) for m, pre in SCOPES[scope]):
                return Verdict(None, f"this key is for {scope}s only")
        return Verdict(scope, "")

    def bearer(self, value: str | None) -> bool:
        return bool(self.key) and hmac.compare_digest(value or "", f"Bearer {self.key}")

    # ------------------------------------------------------------------ browser sign-in
    def _sweep(self, now: float) -> None:
        self.sessions = {k: v for k, v in self.sessions.items() if v[0] > now}
        self.challenges = {k: t for k, t in self.challenges.items() if now - t < CHALLENGE_S}
        while len(self.challenges) >= 200:                         # oldest first; a page asks for a fresh one anyway
            self.challenges.pop(next(iter(self.challenges)))

    def challenge(self) -> str:
        with self.lock:
            now = self.clock()
            self._sweep(now)
            n = secrets.token_hex(16)
            self.challenges[n] = now
            return n

    def login(self, nonce: str, proof: str, ip: str) -> dict:
        wait = self.lockout.blocked("", ip)
        if wait:
            return {"ok": False, "error": f"too many wrong keys from this device; try again in {wait // 60 + 1} min"}
        with self.lock:
            fresh = self.challenges.pop(nonce, None)
        if fresh is None or self.clock() - fresh > CHALLENGE_S:
            return {"ok": False, "error": "this sign-in page is out of date; try again", "retry": True}
        if not hmac.compare_digest(login_proof(self.key, nonce), str(proof)):
            self.lockout.fail(f"ip-only:{ip}", ip)
            return {"ok": False, "error": "that key does not match the one on this router"}
        self.lockout.clear(f"ip-only:{ip}", ip)
        sid = secrets.token_hex(12)
        with self.lock:
            while len(self.sessions) >= 64:
                self.sessions.pop(next(iter(self.sessions)))
            self.sessions[sid] = (self.clock() + SESSION_S, session_key(self.key, nonce, sid).split(".")[2])
        return {"ok": True, "sid": sid, "expires_s": SESSION_S}

    def logout(self, sid: str) -> None:
        with self.lock:
            self.sessions.pop(sid, None)
