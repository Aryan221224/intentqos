"""Home-kit mode: lets the separate IntentQoS kit programs find this controller on a home network and pair
with it, so the router, the operator laptop, the test laptop and the phone work as one system.

Enabled by `[kit] enabled = true` (IntentQoS Operator Console writes that config). What it adds:

  discovery  UDP port 47815: a program broadcasts "IQKIT-DISCOVER"; the controller answers with where it is
             (the address on the interface facing the asker), so nobody types IP addresses.
  pairing    three calls, /v1/kit/pair/start, /finish and /v1/kit/pair, with the 6-digit PIN on the Operator Console
             screen. The PIN is never sent: SRP (intentqos/srp.py) lets both sides prove they know it, and the proof
             covers the TLS certificate each side sees, so a fake console on the network can neither learn the PIN nor
             relay the pairing. Wrong PINs are counted per device (5 lock it out for 5 minutes) and in total (20 in an
             hour lock pairing until the person at the console presses "Allow pairing"). Router Setup gets the
             controller URL, the operator CA, the release key and a one-time claim code; the router's own agent then
             enrols over the normal signed protocol. The Test Kit gets an upload token and, per paired router, a key
             that only opens the test calls and expires after a week (intentqos/apiauth.py), not the router key.
  results    POST /v1/kit/results (upload token): Test Kit reports, listed on /kit/ and kept in data/kit/results.
  /kit/      the kit's home page (this computer only): PIN, paired devices and their state, the phone QR code,
             test reports, links to the operator console and the app.

The phone app is served to the home network on plain HTTP (`ui_listen = "0.0.0.0:8088"` is accepted only in
kit mode, and LAN clients get only the app; the operator console stays on this computer). This is the same
trust model as a router's own admin page on the LAN; an ISP deployment serves the app over HTTPS instead.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import threading
import time

from intentqos import apiauth, srp

from . import security as S

DISCOVERY_PORT = 47815
DISCOVER = b"IQKIT-DISCOVER"
SCHEMA = """
CREATE TABLE IF NOT EXISTS kit_devices (id INTEGER PRIMARY KEY, role TEXT, serial TEXT, name TEXT, lan_ip TEXT,
  router_key TEXT, token_hash TEXT, info TEXT, added REAL, last REAL, UNIQUE(role, serial));
"""
EXCHANGE_S = 60               # a pairing exchange must finish within this
TEST_KEY_DAYS = 7             # how long a Test Kit's router key works (renewed with its token)
HOUSEHOLD = {"account": "SN-100001", "name": "Asha Verma", "phone": "9800000001"}   # fictional, as in the lab


def local_ip_for(peer: str) -> str:
    """The address of this machine on the interface that faces `peer` (no packet is sent)."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect((peer if peer and not peer.startswith("127.") else "192.0.2.1", 9))
            return s.getsockname()[0]
        finally:
            s.close()
    except OSError:
        return "127.0.0.1"


def lan_addresses() -> list[str]:
    """IPv4 addresses of this machine that other home devices could reach (best effort, no extra deps)."""
    out = []
    try:
        for fam, _, _, _, sa in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            out.append(sa[0])
    except OSError:
        pass
    out.append(local_ip_for("192.0.2.1"))
    good = []
    for a in out:
        try:
            ip = ipaddress.ip_address(a)
        except ValueError:
            continue
        if ip.is_private and not ip.is_loopback and a not in good and not a.startswith("172.17."):
            good.append(a)
    return good or ["127.0.0.1"]


def cert_fingerprint(path: str) -> bytes:
    """SHA-256 of the server's own TLS certificate (the first one in the PEM file), as a client sees it."""
    with open(path) as f:
        m = re.search(r"-----BEGIN CERTIFICATE-----(.+?)-----END CERTIFICATE-----", f.read(), re.S)
    if not m:
        raise ValueError(f"no certificate in {path}")
    return hashlib.sha256(base64.b64decode("".join(m.group(1).split()))).digest()


class Kit:
    def __init__(self, ctl, cfg: dict):
        self.ctl, self.cfg, self.db = ctl, cfg, ctl.db
        self.kcfg = cfg.get("kit", {})
        self.enabled = bool(self.kcfg.get("enabled"))
        team = re.sub(r"[\s-]", "", str(self.kcfg.get("pin", "")))   # the team's fixed PIN (kit settings file)
        self.pin = team if re.fullmatch(r"[0-9]{6}", team) else f"{secrets.randbelow(10 ** 6):06d}"
        self.fails: list[tuple[float, str]] = []  # wrong PINs: (when, which address)
        self.exchanges: dict[str, dict] = {}      # pairing exchanges in progress
        self.starts: dict[str, list[float]] = {}  # exchange starts per address (each costs some CPU)
        self.cert_fp: bytes | None = None         # tests set it; normally read from the certificate file each time
        self.links: dict[str, list] = {}          # one-scan phone sign-in: token -> [minted, uses]
        self.lock = threading.Lock()
        self.dir = os.path.join(cfg["data_dir"], "kit", "results")
        os.makedirs(self.dir, exist_ok=True)
        with self.db.wlock:
            c = self.db.conn()
            c.executescript(SCHEMA)
            c.commit()
        hp, ap = cfg["listen"].rsplit(":", 1)[1], (cfg.get("ui_listen") or ":8088").rsplit(":", 1)[1]
        self.https_port, self.app_port = int(hp), int(ap)

    # ------------------------------------------------------------ discovery
    def start(self) -> None:
        if not self.enabled:
            return
        threading.Thread(target=self._discovery, daemon=True, name="kit-discovery").start()
        print(f"IntentQoS kit: pairing PIN {self.pin}; discovery on UDP {DISCOVERY_PORT}", flush=True)

    def _discovery(self) -> None:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("0.0.0.0", int(self.kcfg.get("discovery_port", DISCOVERY_PORT))))  # nosec B104 -- home kit: the home network must reach it, and the pages check who asks
        except OSError as e:
            print(f"kit discovery not available: {e}", flush=True)
            return
        while True:
            try:
                data, addr = s.recvfrom(512)
            except OSError:
                time.sleep(1)
                continue
            if not data.startswith(DISCOVER):
                continue
            me = local_ip_for(addr[0])
            s.sendto(json.dumps(self.where(me)).encode(), addr)

    def where(self, ip: str) -> dict:
        out = {"service": "intentqos-console", "name": self.cfg.get("brand", {}).get("name", "IntentQoS"),
               "ip": ip, "https": f"https://{ip}:{self.https_port}", "app": f"http://{ip}:{self.app_port}/app/",
               "pair": f"https://{ip}:{self.https_port}/v1/kit/pair", "version": 1}
        lab = os.environ.get("IQ_LAB_FINGERPRINT", "")          # in-home RPM + capacity endpoints (kit/lab.go)
        if lab:
            out["lab"] = {"fingerprint": lab, "https_port": int(os.environ.get("IQ_LAB_HTTPS_PORT", "8446")),
                          "udp_port": int(os.environ.get("IQ_LAB_UDP_PORT", "8447"))}
        return out

    # ------------------------------------------------------------ pairing
    def wrong_pin(self, peer: str) -> None:
        with self.lock:
            self.fails.append((time.time(), peer))

    def may_pair(self, peer: str) -> None:
        """PermissionError while this device, or pairing as a whole, is locked after wrong PINs."""
        t = time.time()
        with self.lock:
            self.fails = [x for x in self.fails if t - x[0] < 3600]
            mine = [x[0] for x in self.fails if x[1] == peer and t - x[0] < 300]
            if len(mine) >= 5:
                raise PermissionError(f"too many wrong PINs from this device: wait {int(300 - (t - mine[-5]))} s")
            if len(self.fails) >= 20:
                raise PermissionError("many wrong PINs were tried on this network, so pairing is locked: press "
                                      "Allow pairing on the Operator Console")

    def pairing_locked(self) -> bool:
        t = time.time()
        return len([x for x in self.fails if t - x[0] < 3600]) >= 20

    def allow_pairing(self) -> None:
        with self.lock:
            self.fails.clear()

    def _my_cert(self) -> bytes:
        if self.cert_fp is not None:
            return self.cert_fp
        try:
            return cert_fingerprint(self.cfg.get("tls_cert") or "")
        except OSError:
            raise ValueError("pairing needs the console's TLS certificate, and it has none") from None

    def pair_start(self, body: dict, peer: str) -> dict:
        self.may_pair(peer)
        t = time.time()
        with self.lock:
            mine = [x for x in self.starts.get(peer, []) if t - x < 60]
            if len(mine) >= 10:
                raise PermissionError("too many pairing attempts: wait a minute")
            self.starts = {k: v for k, v in self.starts.items() if v and t - v[-1] < 60}
            self.starts[peer] = mine + [t]
            self.exchanges = {k: v for k, v in self.exchanges.items() if t - v["t"] < EXCHANGE_S}
            if len(self.exchanges) >= 40:
                raise PermissionError("too many pairings at once: try again in a minute")
        srv = srp.Server(self.pin)
        srv.begin(int(str(body.get("A", "0")), 16))
        sid = secrets.token_hex(12)
        with self.lock:
            self.exchanges[sid] = {"srp": srv, "t": t, "peer": peer, "ok": False}
        return {"sid": sid, "salt": srv.salt.hex(), "B": f"{srv.B:x}"}

    def _exchange(self, body: dict, peer: str, ok: bool) -> dict:
        with self.lock:
            x = self.exchanges.get(str(body.get("sid", "")))
        if x is None or x["peer"] != peer or x["ok"] is not ok or time.time() - x["t"] > EXCHANGE_S:
            raise PermissionError("this pairing has expired: start again")
        return x

    def pair_finish(self, body: dict, peer: str) -> dict:
        x = self._exchange(body, peer, ok=False)
        m1 = bytes.fromhex(str(body.get("m1", "")))
        if not x["srp"].check(m1, self._my_cert()):
            with self.lock:
                self.exchanges.pop(str(body["sid"]), None)        # one guess per exchange
            self.wrong_pin(peer)
            raise PermissionError("wrong PIN: use the 6 digits shown on the Operator Console (if the PIN is right, "
                                  "something on this network is pretending to be the console)")
        x["ok"] = True
        return {"m2": x["srp"].proof(m1).hex()}

    def pair(self, body: dict, peer: str) -> dict:
        """The pairing request itself, authenticated with the key of a finished exchange; so is the answer."""
        x = self._exchange(body, peer, ok=True)
        payload = str(body.get("payload", ""))
        if not hmac.compare_digest(srp.message_mac(x["srp"].K, "pair", payload.encode()), str(body.get("mac", ""))):
            raise PermissionError("this pairing request was changed on the way: start again")
        with self.lock:
            self.exchanges.pop(str(body["sid"]), None)
        out = json.dumps(self.pair_role(json.loads(payload), peer))
        return {"payload": out, "mac": srp.message_mac(x["srp"].K, "paired", out.encode())}

    def household(self) -> dict:
        h = dict(HOUSEHOLD)
        h.update({k: v for k, v in self.kcfg.get("household", {}).items() if v})
        h.update({k: v for k, v in (self.db.meta("kit_household") or {}).items() if v})
        return h

    def _plan_for(self, down: float, up: float) -> int:
        row = self.db.one("SELECT id FROM plans WHERE abs(down_mbit-?)<0.5 AND abs(up_mbit-?)<0.5", (down, up))
        if row:
            return row["id"]
        code = f"KIT-{down:g}-{up:g}"
        return self.db.x("INSERT INTO plans (code, name, down_mbit, up_mbit, boost_minutes, price_inr) VALUES (?,?,?,?,?,?)",
                         (code, f"Home kit {down:g}/{up:g}", down, up, 480, 0))

    def _subscriber(self, plan_id: int) -> int:
        h = self.household()
        cur = self.db.one("SELECT id FROM subscribers WHERE account=?", (h["account"],))
        if cur:
            self.db.x("UPDATE subscribers SET plan_id=?, name=?, phone=? WHERE id=?", (plan_id, h["name"], h["phone"], cur["id"]))
            return cur["id"]
        return self.db.x("INSERT INTO subscribers (account, name, phone, plan_id, region, area, created) VALUES (?,?,?,?,?,?,?)",
                         (h["account"], h["name"], h["phone"], plan_id, "Home kit", "Home kit", time.time()))

    def pair_role(self, body: dict, peer: str) -> dict:
        """What a program gets once it has proved the PIN."""
        role = body.get("role")
        me = local_ip_for(peer)
        if role == "router":
            serial = str(body.get("serial", "")).strip()
            if not re.fullmatch(r"[A-Za-z0-9._:-]{4,64}", serial):
                raise ValueError("serial must be 4-64 letters, digits or . _ : -")
            down, up = float(body.get("down_mbit") or 100), float(body.get("up_mbit") or 100)
            sid = self._subscriber(self._plan_for(down, up))
            claim = "KIT-" + secrets.token_hex(8)
            prof = self.db.val("SELECT id FROM profiles WHERE name='default'")
            # a re-paired router enrols again with the new claim code
            self.db.x("INSERT INTO gateways (serial, claim_hash, subscriber_id, profile_id) VALUES (?,?,?,?) ON CONFLICT(serial) "
                      "DO UPDATE SET claim_hash=excluded.claim_hash, subscriber_id=excluded.subscriber_id, device_id=NULL, secret=NULL",
                      (serial, S.h(claim), sid, prof))
            self._remember("router", serial, body.get("name") or body.get("hw_model") or "Router", body.get("lan_ip"),
                           body.get("router_key"), None, {k: body.get(k) for k in ("hw_model", "firmware", "version", "down_mbit", "up_mbit")})
            with open(os.path.join(self.cfg["data_dir"], "pki", "ca.pem")) as f:
                ca = f.read()
            self.ctl.audit("kit", "kit", "router_paired", serial, {"lan_ip": body.get("lan_ip")})
            return {"ok": True, "controller_url": f"https://{me}:{self.https_port}", "ca_pem": ca,
                    "release_pubkey": self.ctl.key.pub_hex, "claim_code": claim, "serial": serial,
                    "account": self.household()["account"]}
        if role == "testkit":
            token = "kt_" + secrets.token_hex(16)
            name = str(body.get("name") or "Test laptop")[:60]
            self._remember("testkit", body.get("machine") or name, name, peer, None, S.h(token), {})
            with open(os.path.join(self.cfg["data_dir"], "pki", "ca.pem")) as f:
                ca = f.read()
            return {"ok": True, "token": token, "routers": self.routers(with_keys=True), "ca_pem": ca,
                    "app": f"http://{me}:{self.app_port}/app/", "console": f"https://{me}:{self.https_port}",
                    "lab": self.where(me).get("lab")}
        raise ValueError("role must be 'router' or 'testkit'")

    def _remember(self, role, serial, name, lan_ip, key, token_hash, info) -> None:
        t = time.time()
        self.db.x("INSERT INTO kit_devices (role, serial, name, lan_ip, router_key, token_hash, info, added, last) "
                  "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(role, serial) DO UPDATE SET name=excluded.name, "
                  "lan_ip=COALESCE(excluded.lan_ip, lan_ip), router_key=COALESCE(excluded.router_key, router_key), "
                  "token_hash=COALESCE(excluded.token_hash, token_hash), info=excluded.info, last=excluded.last",
                  (role, str(serial)[:64], str(name)[:60], lan_ip, key, token_hash, json.dumps(info), t, t))

    def routers(self, with_keys: bool = False) -> list[dict]:
        out = []
        for r in self.db.q("SELECT * FROM kit_devices WHERE role='router' ORDER BY added"):
            g = self.db.one("SELECT id, last_seen, enrolled, engine_version FROM gateways WHERE serial=?", (r["serial"],))
            d = {"serial": r["serial"], "name": r["name"], "lan_ip": r["lan_ip"],
                 "console": f"http://{r['lan_ip']}:8080/" if r["lan_ip"] else None, "info": json.loads(r["info"] or "{}"),
                 "gateway_id": g["id"] if g else None, "enrolled": bool(g and g["enrolled"]),
                 "online": bool(g and g["last_seen"] and time.time() - g["last_seen"] < 60),
                 "last_seen": g["last_seen"] if g else None, "engine_version": g["engine_version"] if g else None}
            if with_keys and r["router_key"]:
                d["key"] = apiauth.scoped_key(r["router_key"], "test", time.time() + TEST_KEY_DAYS * 86400)
            out.append(d)
        return out

    def token_ok(self, auth: str) -> dict:
        tok = auth[7:] if auth.startswith("Bearer ") else ""
        row = self.db.one("SELECT * FROM kit_devices WHERE role='testkit' AND token_hash=?", (S.h(tok),)) if tok else None
        if not row:
            raise PermissionError("pair this program with the Operator Console first")
        return row

    # ------------------------------------------------------------ one-scan phone sign-in
    LINK_TTL = 900            # a QR code's link works for 15 minutes
    LINK_REFRESH = 600        # the kit page shows a new one after 10, so a code on screen is always valid
    LINK_USES = 20

    def phone_link_token(self) -> str:
        """The token in the kit page's QR code (memory only; never shown to other home devices)."""
        t = time.time()
        with self.lock:
            self.links = {k: v for k, v in self.links.items() if t - v[0] < self.LINK_TTL}
            fresh = [k for k, v in self.links.items() if t - v[0] < self.LINK_REFRESH]
            if fresh:
                return fresh[0]
            tok = secrets.token_urlsafe(16)
            self.links[tok] = [t, 0]
            return tok

    def redeem_phone_link(self, token: str) -> dict:
        """The household subscriber for a scanned QR code, or PermissionError with what to do."""
        t = time.time()
        with self.lock:
            hit = None
            for k, v in self.links.items():
                if secrets.compare_digest(str(token), k):
                    hit = v
            if hit is None or t - hit[0] >= self.LINK_TTL or hit[1] >= self.LINK_USES:
                raise PermissionError("this sign-in link has expired: scan the QR code on the console again")
            hit[1] += 1
        sub = self.db.one("SELECT * FROM subscribers WHERE account=?", (self.household()["account"],))
        if not sub:
            raise PermissionError("no home is set up yet: pair the router with Router Setup first, then scan again")
        return sub

    # ------------------------------------------------------------ test reports
    def save_result(self, who: dict, body: dict) -> dict:
        rid = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)
        body = dict(body)
        body["uploaded_by"] = who["name"]
        body["uploaded"] = time.time()
        raw = json.dumps(body).encode()
        if len(raw) > 2 << 20:
            raise ValueError("report too large")
        with open(os.path.join(self.dir, f"{rid}.json"), "wb") as f:
            f.write(raw)
        self.db.x("UPDATE kit_devices SET last=? WHERE id=?", (time.time(), who["id"]))
        return {"ok": True, "id": rid}

    def results(self) -> list[dict]:
        out = []
        for fn in sorted(os.listdir(self.dir), reverse=True)[:50]:
            try:
                with open(os.path.join(self.dir, fn)) as f:
                    d = json.load(f)
            except (OSError, ValueError):
                continue
            out.append({"id": fn[:-5], "title": d.get("title"), "uploaded": d.get("uploaded"), "by": d.get("uploaded_by"),
                        "summary": d.get("summary"), "verdict": d.get("verdict")})
        return out

    def result(self, rid: str) -> dict:
        if not re.fullmatch(r"[0-9a-f-]{15,40}", rid):
            raise ValueError("bad id")
        with open(os.path.join(self.dir, f"{rid}.json")) as f:
            return json.load(f)

    # ------------------------------------------------------------ status for /kit/
    def status(self, local: bool) -> dict:
        ips = lan_addresses()
        d = {"enabled": self.enabled, "addresses": ips, "app_urls": [f"http://{ip}:{self.app_port}/app/" for ip in ips],
             "routers": self.routers(), "household": self.household(), "results": self.results(),
             "testkits": [{"name": r["name"], "last": r["last"]} for r in self.db.q("SELECT name, last FROM kit_devices WHERE role='testkit'")],
             "demo_otp": bool(self.cfg.get("demo_otp")), "pairing_locked": self.pairing_locked()}
        if local:
            d["pin"] = self.pin
            tok = self.phone_link_token()
            d["app_link_urls"] = [f"{u}#k={tok}" for u in d["app_urls"]]
        return d
