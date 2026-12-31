#!/usr/bin/env python3
"""Tries to break into a running IntentQoS router and console, the way another device on the home network could, and
says what held. Read-only for the home: nothing is changed, and the lock-out test runs only with --lockout.

    python3 scripts/security_check.py --router http://192.168.1.1:8080 --key XXXX-XXXX-XXXX-XXXX
    python3 scripts/security_check.py --console https://192.168.1.20:8443
    ... --json report.json        the same as a file; exit status 1 when a check fails

Every check is one attack: calling the API without the key, repeating or changing somebody else's request, sending the
key to the old login, using a test key for something else, oversized and broken requests, reading files outside the web
folder, a page that points its own name at the computer (DNS rebinding), old TLS versions, guessing the PIN, and
silent connections.
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import ssl
import sys
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from intentqos import apiauth, srp  # noqa: E402

READS = ["/api/state", "/api/system", "/api/history", "/api/usage", "/api/experience", "/api/inspect", "/metrics"]
CHANGES = [("POST", "/api/bypass"), ("POST", "/api/safe"), ("POST", "/api/intents"), ("POST", "/api/rollback"),
           ("POST", "/api/automation"), ("POST", "/api/failover-drill"), ("DELETE", "/api/intents/x"), ("PUT", "/api/devices/1.2.3.4")]


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""


class Target:
    def __init__(self, url: str):
        self.url = url.rstrip("/")
        u = urlparse(self.url)
        self.host, self.port, self.tls = u.hostname, u.port or (443 if u.scheme == "https" else 80), u.scheme == "https"
        ctx = ssl._create_unverified_context() if self.tls else None      # noqa: S323 -- we attack it, we do not trust it
        self.op = urllib.request.build_opener(urllib.request.ProxyHandler({}), *([urllib.request.HTTPSHandler(context=ctx)] if ctx else []))

    def ask(self, method: str, path: str, body: bytes | None = None, headers: dict | None = None):
        req = urllib.request.Request(self.url + path, method=method, data=body, headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with self.op.open(req, timeout=8) as r:
                return r.status, r.read(1 << 20), r.headers
        except urllib.error.HTTPError as e:
            return e.code, e.read(1 << 20), e.headers
        except OSError as e:
            return 0, str(e).encode(), {}

    def json(self, *a, **kw):
        st, b, _h = self.ask(*a, **kw)
        try:
            return st, json.loads(b or b"{}")
        except ValueError:
            return st, {}

    def raw(self, data: bytes) -> bytes:
        try:
            with socket.create_connection((self.host, self.port), timeout=5) as s:
                s.settimeout(5)
                s.sendall(data)
                return s.recv(4096)
        except OSError:
            return b""


def _common(t: Target) -> list[Check]:
    out = []
    st, b, _ = t.ask("GET", "/fonts/..%2f..%2f..%2f..%2fetc%2fpasswd")
    st2, b2, _ = t.ask("GET", "/../../../../etc/passwd")
    out.append(Check("files outside the web folder stay closed", b"root:" not in b + b2, f"HTTP {st}, {st2}"))
    t0, silent = time.time(), []
    try:
        for _ in range(12):
            silent.append(socket.create_connection((t.host, t.port), timeout=3))
        st, _b, _h = t.ask("GET", "/healthz" if t.tls else "/api/healthz")
        out.append(Check("silent connections do not freeze it", st == 200 and time.time() - t0 < 5, f"answered in {time.time() - t0:.1f} s"))
    except OSError as e:
        out.append(Check("silent connections do not freeze it", False, str(e)))
    finally:
        for s in silent:
            s.close()
    return out


def check_router(url: str, key: str, lockout: bool = False) -> list[Check]:
    t, out = Target(url), []
    signed = lambda m, p, b=b"", k=key, **kw: {apiauth.HEADER: apiauth.header(k, m, p, b, **kw)}      # noqa: E731
    st, me = t.json("GET", "/api/state", headers=signed("GET", "/api/state"))
    if st == 401 and me.get("error") == "clock":
        return [Check("clocks agree", False, "this computer's clock and the router's differ by more than 5 minutes: set it and run again")]
    out.append(Check("the right key opens the router", st == 200, f"HTTP {st}"))
    open_ = [p for p in READS if t.ask("GET", p)[0] not in (401, 403)]
    out.append(Check("reading needs the key", not open_, "open: " + ", ".join(open_) if open_ else f"{len(READS)} calls refused"))
    open_ = [f"{m} {p}" for m, p in CHANGES if t.ask(m, p, b"{}")[0] not in (401, 403)]
    out.append(Check("changing needs the key", not open_, "open: " + ", ".join(open_) if open_ else f"{len(CHANGES)} calls refused"))
    h = signed("GET", "/api/state")
    first, again = t.ask("GET", "/api/state", headers=h)[0], t.ask("GET", "/api/state", headers=h)[0]
    out.append(Check("a repeated request is refused", first == 200 and again == 401, f"HTTP {first}, then {again}"))
    moved = t.ask("GET", "/api/usage", headers=signed("GET", "/api/state"))[0]
    body = t.ask("POST", "/api/bypass", b'{"on": true}', signed("POST", "/api/bypass", b'{"on": false}'))[0]
    old = t.ask("GET", "/api/state", headers=signed("GET", "/api/state", now=time.time() - 3600))[0]
    out.append(Check("a changed request is refused", (moved, body, old) == (401, 401, 401), f"other path {moved}, other body {body}, an hour old {old}"))
    st, d = t.json("POST", "/api/session", json.dumps({"key": key}).encode())
    out.append(Check("the key itself is not taken", st in (400, 401) and not d.get("sid"), f"HTTP {st}"))
    tk = apiauth.scoped_key(key, "test", time.time() + 600)
    use = t.ask("GET", "/api/usage", headers=signed("GET", "/api/usage", k=tk))[0]
    safe = t.ask("POST", "/api/safe", b"{}", signed("POST", "/api/safe", b"{}", k=tk))[0]
    gone = t.ask("GET", "/api/state", headers=signed("GET", "/api/state", k=apiauth.scoped_key(key, "test", time.time() - 5)))[0]
    out.append(Check("a test key does tests only", (use, safe, gone) == (403, 403, 401), f"usage {use}, safe mode {safe}, after its end {gone}"))
    big = t.raw(b"POST /api/session HTTP/1.0\r\nContent-Type: application/json\r\nContent-Length: 99999999\r\n\r\n{")
    junk = t.ask("POST", "/api/session", b"\xff\xfe not json")[0]
    neg = t.raw(b"POST /api/session HTTP/1.0\r\nContent-Length: abc\r\n\r\n")
    out.append(Check("broken and oversized requests are refused", b" 400 " in big[:40] and junk == 400 and b" 400 " in neg[:40],
                     f"100 MB {big[9:12].decode() or 'no answer'}, junk {junk}, bad length {neg[9:12].decode() or 'no answer'}"))
    _st, _b, hd = t.ask("GET", "/")
    out.append(Check("other sites cannot frame the page", (hd.get("X-Frame-Options") or "").upper() in ("SAMEORIGIN", "DENY")))
    out += _common(t)
    if lockout:
        last = {}
        for _ in range(9):
            n = t.json("GET", "/api/session")[1].get("nonce", "")
            last = t.json("POST", "/api/session", json.dumps({"nonce": n, "proof": apiauth.login_proof("AAAA-AAAA-AAAA-AAAA", n)}).encode())[1]
        out.append(Check("guessing the key locks the guesser out", "too many" in last.get("error", ""), last.get("error", "")))
    return out


def _tls(t: Target, v: ssl.TLSVersion) -> bool:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    try:
        ctx.set_ciphers("ALL:@SECLEVEL=0")
        ctx.minimum_version = ctx.maximum_version = v
        with socket.create_connection((t.host, t.port), timeout=5) as s, ctx.wrap_socket(s):
            return True
    except (OSError, ValueError):
        return False


def check_console(url: str) -> list[Check]:
    t, out = Target(url), []
    if t.tls:
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            old = [n for n, v in (("1.0", ssl.TLSVersion.TLSv1), ("1.1", ssl.TLSVersion.TLSv1_1)) if _tls(t, v)]
        out.append(Check("old TLS versions are refused", not old and _tls(t, ssl.TLSVersion.TLSv1_2), "accepted: " + ", ".join(old) if old else "1.2 and 1.3 only"))
    paths = ["/v1/homes", "/v1/alerts", "/v1/admin/users", "/v1/admin/webhooks", "/v1/app/home", "/v1/nb/subscribers", "/v1/kit/routers"]
    open_ = [p for p in paths if t.ask("GET", p)[0] not in (401, 403, 404, 405)]
    out.append(Check("staff, customer and partner pages need a sign-in", not open_, "open: " + ", ".join(open_) if open_ else f"{len(paths)} calls refused"))
    agent = [t.ask(m, p, b"{}" if m == "POST" else None)[0] for m, p in (("POST", "/v1/agent/telemetry"), ("GET", "/v1/agent/wait"), ("GET", "/v1/agent/config"))]
    out.append(Check("a stranger cannot speak as a router", all(s in (400, 401, 403, 404) for s in agent), f"HTTP {agent}"))
    st, d = t.json("GET", "/v1/kit/status", headers={"Host": "evil.example"})
    out.append(Check("a foreign page cannot read the PIN", st != 200 and "pin" not in d, f"HTTP {st}"))
    st, _d = t.json("GET", "/v1/kit/where")
    if st == 200:
        st, d = t.json("POST", "/v1/kit/pair", b'{"pin": "123456", "role": "testkit"}')
        c = srp.Client("000000")
        s1, a = t.json("POST", "/v1/kit/pair/start", json.dumps({"A": f"{c.A:x}"}).encode())
        s2 = 0
        if s1 == 200:
            c.answer(bytes.fromhex(a["salt"]), int(a["B"], 16))
            s2 = t.json("POST", "/v1/kit/pair/finish", json.dumps({"sid": a["sid"], "m1": c.proof(b"\0" * 32).hex()}).encode())[0]
        zero = t.json("POST", "/v1/kit/pair/start", b'{"A": "0"}')[0]
        out.append(Check("pairing needs the right PIN, proved and not sent", st == 400 and s2 == 401 and zero != 200, f"PIN sent {st}, wrong PIN {s2}, forged value {zero}"))
    out += _common(t)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--router")
    ap.add_argument("--key", default=os.environ.get("INTENTQOS_ROUTER_KEY", ""), help="router key (or INTENTQOS_ROUTER_KEY)")
    ap.add_argument("--console")
    ap.add_argument("--lockout", action="store_true", help="also check the lock-out (this computer cannot sign in for 15 minutes after it)")
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    if not (a.router or a.console):
        ap.error("give --router or --console")
    res: dict[str, list[Check]] = {}
    for url in filter(None, (a.router, a.console)):
        t = Target(url)
        try:
            socket.create_connection((t.host, t.port), timeout=5).close()
        except OSError as e:
            ap.error(f"nothing answers at {url} ({e})")
    if a.router:
        if not a.key:
            ap.error("--router needs --key")
        res["router"] = check_router(a.router, a.key, a.lockout)
    if a.console:
        res["console"] = check_console(a.console)
    for what, cs in res.items():
        print(f"\n{what}")
        for c in cs:
            print(f"  {'held  ' if c.ok else 'FAILED'}  {c.name}{': ' + c.detail if c.detail else ''}")
    n, bad = sum(map(len, res.values())), sum(not c.ok for cs in res.values() for c in cs)
    print(f"\n{n - bad} of {n} attacks were stopped")
    if a.json:
        with open(a.json, "w") as f:
            json.dump({"t": time.time(), "stopped": n - bad, "of": n, "checks": {k: [asdict(c) for c in v] for k, v in res.items()}}, f, indent=1)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
