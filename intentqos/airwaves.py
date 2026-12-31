"""The last hop: the Wi-Fi's channel and turns.

Shaping the broadband line does not help a call that waits in the air. Two things a router can do about the air:

* **The channel.** The radio counts how long it heard others on its channel. When neighbours' networks take a quarter of
  the air or more for half an hour, the router looks around (only while nobody is in a call or a game, because looking
  interrupts the Wi-Fi for a moment) and moves to a clearly better channel. The devices are told beforehand (802.11h
  channel switch) and follow without losing the connection. Then it compares: a channel that turns out no better, or
  that loses devices, is left again and not tried for a day. Channels shared with radar are never chosen, because
  moving there means a minute without Wi-Fi.
* **Turns.** Linux shares airtime between devices. A device with a boost gets four turns for one, a device in a call or
  a game two, so that one slow laptop at the edge of the garden cannot take the air from a call. When the boost or the
  call ends, everybody has equal turns again.

Uses `iw` and hostapd's ubus calls as OpenWrt ships them (tried on OpenWrt 25.12.6: systemsim/openwrt-one/wifi_check.py). Without a radio (or without `iw`) nothing happens.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import time

from .uciconf import parse_show
from .vitals import run_script
from .wifi import Stations

CROWDED, BETTER, KEEP = 0.25, 0.15, 0.05        # foreign share of the air: worth moving; gain expected; gain to stay
LOOK_S, SETTLE_S, REST_S = 1800.0, 300.0, 86400.0
WEIGHT = {"boost": 1024, "call": 512, None: 256}


def _run(cmd: list[str]) -> str:
    if cmd[0] == "wifi":                            # a service script: never cut off half-way
        run_script(cmd)
        return ""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


# ---------------------------------------------------------------------- reading
def radios(text: str) -> list[dict]:
    """The access points of `iw dev`: interface, name, channel, width (MHz), band (2, 5 or 6)."""
    out, cur = [], None
    for ln in text.splitlines():
        s = ln.strip()
        if s.startswith("Interface "):
            cur = {"iface": s.split()[1]}
        elif cur is not None and s.startswith("ssid "):
            cur["ssid"] = s[5:]
        elif cur is not None and s.startswith("type "):
            cur["type"] = s[5:]
        elif cur is not None and (m := re.match(r"channel (\d+) \((\d+) MHz\), width: (\d+) MHz", s)):
            f = int(m.group(2))
            cur.update({"channel": int(m.group(1)), "freq": f, "width": int(m.group(3)), "band": 2 if f < 3000 else 5 if f < 5930 else 6})
            if cur.get("type") == "AP":
                out.append(cur)
    return out


def survey(text: str) -> dict[int, dict]:
    """freq -> milliseconds the radio was on that channel, and of these: busy, receiving, receiving from its own devices, sending."""
    out: dict[int, dict] = {}
    cur = None
    for ln in text.splitlines():
        k, _, v = ln.strip().partition(":")
        m = re.match(r"\s*(-?\d+)", v)
        if k == "frequency" and m:
            cur = out.setdefault(int(m.group(1)), {"active": 0, "busy": 0, "rx": 0, "own": None, "tx": 0, "noise": None, "in_use": False})
            cur["in_use"] = "in use" in v
        elif cur is not None and m:
            key = {"channel active time": "active", "channel busy time": "busy", "channel receive time": "rx", "channel BSS receive time": "own",
                   "channel transmit time": "tx", "noise": "noise"}.get(k)
            if key:
                cur[key] = int(m.group(1))
    return out


def foreign_share(a: dict, b: dict) -> float | None:
    """The share of the time between two readings in which somebody else used the channel."""
    act = b["active"] - a["active"]
    if act <= 0:
        return None
    own = (b["own"] if b["own"] is not None else b["rx"]) - (a["own"] if a["own"] is not None else a["rx"])
    return max(0.0, min(1.0, (b["busy"] - a["busy"] - own - (b["tx"] - a["tx"])) / act))


def neighbours(text: str) -> list[dict]:
    out, cur = [], None
    for ln in text.splitlines():
        s = ln.strip()
        if s.startswith("BSS ") and "(" in s:
            cur = {"bssid": s[4:21].lower(), "freq": 0, "signal": -100.0}
            out.append(cur)
        elif cur is not None and s.startswith("freq:"):
            cur["freq"] = int(float(s[5:]))
        elif cur is not None and s.startswith("signal:"):
            cur["signal"] = float(s[7:].split()[0])
    return [x for x in out if x["freq"]]


def mhz(band: int, channel: int) -> int:
    return 2407 + 5 * channel if band == 2 else 5000 + 5 * channel if band == 5 else 5950 + 5 * channel


def choices(band: int, width: int) -> list[int]:
    """Channels worth considering: they do not overlap each other, and none is shared with radar."""
    if band == 2:
        return [1, 6, 11]
    if band == 5:
        return [36, 149] if width >= 80 else [36, 44, 149, 157] if width == 40 else [36, 40, 44, 48, 149, 153, 157, 161]
    return []


def span(band: int, channel: int, width: int) -> tuple[int, int]:
    """The frequencies a network on that channel uses."""
    f = mhz(band, channel)
    if band == 2 or width <= 20:
        return f - 10, f + 10
    base = 36 if channel < 100 else 100 if channel < 149 else 149
    lo = mhz(band, channel - (channel - base) % (width // 5)) - 10
    return lo, lo + width


def expected_foreign(band: int, channel: int, width: int, seen: dict[int, dict], near: list[dict]) -> float:
    """How much of the air others will take there: what the radio heard in its short look, and how many strong
    networks live there (a quiet moment does not mean a quiet channel)."""
    lo, hi = span(band, channel, width)
    heard = [foreign_share({"active": 0, "busy": 0, "rx": 0, "own": 0, "tx": 0}, s) or 0.0 for f, s in seen.items() if lo < f < hi and s["active"] >= 20]
    crowd = 1.0
    for n in near:
        if lo - 9 < n["freq"] < hi + 9:
            crowd *= 1.0 - 0.18 * max(0.0, min(1.0, (n["signal"] + 88.0) / 35.0))
    return round(0.5 * (max(heard) if heard else 0.0) + 0.5 * (1.0 - crowd) if heard else 1.0 - crowd, 3)


# ---------------------------------------------------------------------- acting
class AirControl:
    def __init__(self, cfg: dict, emit, run=_run, quiet=lambda: True):
        c = cfg.get("wifi", {}) if isinstance(cfg.get("wifi"), dict) else {}
        self.on, self.turns = bool(c.get("control", False)), bool(c.get("turns", True))
        self.run, self.emit, self.quiet = run, emit, quiet
        self.have = run is not _run or bool(shutil.which("iw"))
        self.fair: bool | None = None             # the radio's driver can share out airtime (not known yet)
        self.r: dict[str, dict] = {}              # iface -> what we know about its radio
        self.given: dict[str, int] = {}           # mac -> airtime weight we have set
        self.home: dict[str, str] = {}            # mac -> iface
        self.moves: list[dict] = []
        self.signal: dict[str, float] = {}        # mac -> dBm
        self.can_ask: dict[str, bool] = {}        # iface -> the Wi-Fi service can ask a device to use another band
        self.asked: dict[str, float] = {}         # mac -> when we last asked it

    def step(self, now: float) -> None:
        """Every half minute."""
        if not self.have:
            return
        here = {x["iface"]: x for x in radios(self.run(["iw", "dev"]))}
        for i in [i for i in self.r if i not in here]:
            del self.r[i]
        if here and self.fair is None:
            self.fair = "AIRTIME_FAIRNESS" in self.run(["iw", "list"])
        self.home = {}
        for i, x in here.items():
            s = self.r.setdefault(i, {"foreign": [], "prev": None, "bad_since": None, "trial": None, "avoid": {}, "looked": -1e9})
            if s.get("channel") not in (None, x["channel"]):
                s["foreign"], s["prev"], s["bad_since"] = [], None, None
            s.update(x)
            sv = survey(self.run(["iw", "dev", i, "survey", "dump"]))
            cur = sv.get(x["freq"])
            if cur:
                f = foreign_share(s["prev"], cur) if s["prev"] else None
                s["prev"], s["noise"] = cur, cur["noise"]
                if f is not None:
                    s["foreign"] = (s["foreign"] + [f])[-20:]
            st = Stations.parse(self.run(["iw", "dev", i, "station", "dump"]), i)
            s["devices"] = len(st)
            self.home.update({m: i for m in st})
            self.signal.update({m: x["signal_dbm"] for m, x in st.items() if "signal_dbm" in x})
            if self.on:
                self._judge(i, s, now)

    @staticmethod
    def level(s: dict) -> float | None:
        f = sorted(s["foreign"])
        return round(f[len(f) // 2], 3) if len(f) >= 3 else None

    def _judge(self, i: str, s: dict, now: float) -> None:
        lv = self.level(s)
        t = s["trial"]
        if t:                                                        # moved a moment ago: was it right?
            if now - t["t"] < SETTLE_S or lv is None:
                return
            s["trial"] = None
            lost = s["devices"] < 0.6 * t["devices"]
            if lost or lv > t["was"] - KEEP:
                s["avoid"][s["channel"]] = now + REST_S
                s["looked"] = now + REST_S - 4 * LOOK_S               # one experiment a day is enough
                self._move(i, s, t["from"], now, back=True)
                self.emit("wifi", f"Wi-Fi back to channel {t['from']}: channel {s['channel']} was no better"
                                  + (" and lost devices" if lost else f" ({lv * 100:.0f} % of the air used by others)"), "info")
            else:
                self._keep(i, s)
                self.emit("wifi", f"Wi-Fi channel {s['channel']} works: others use {lv * 100:.0f} % of the air (before: {t['was'] * 100:.0f} %)", "info")
            return
        if lv is None or lv < CROWDED:
            s["bad_since"] = None
            return
        s["bad_since"] = s["bad_since"] if s["bad_since"] is not None else now
        if now - s["bad_since"] < LOOK_S or now - s["looked"] < 4 * LOOK_S or not self.quiet():
            return
        s["looked"] = now
        near = neighbours(self.run(["iw", "dev", i, "scan", "ap-force"]))
        seen = survey(self.run(["iw", "dev", i, "survey", "dump"]))
        s["near"] = len(near)
        est = {c: expected_foreign(s["band"], c, s["width"], seen, near) for c in choices(s["band"], s["width"])
               if c != s["channel"] and s["avoid"].get(c, 0) < now and not span(s["band"], c, s["width"])[0] < s["freq"] < span(s["band"], c, s["width"])[1]}
        best = min(est, key=est.get, default=None)
        if best is None or est[best] > lv - BETTER:
            return
        old = s["channel"]
        s["trial"] = {"t": now, "from": old, "was": lv, "devices": s["devices"]}
        self._move(i, s, best, now)
        self.emit("wifi", f"Wi-Fi moves from channel {old} to {best}: neighbours used {lv * 100:.0f} % of the air there", "info")

    def _move(self, i: str, s: dict, channel: int, now: float, back: bool = False) -> None:
        f, w = mhz(s["band"], channel), s["width"]
        a = {"freq": f, "bcn_count": 10, "bandwidth": w}
        if w >= 40 and s["band"] != 2:
            lo, hi = span(s["band"], channel, w)
            a["center_freq1"] = (lo + hi) // 2
            a["sec_channel_offset"] = 1 if ((f - lo - 10) // 20) % 2 == 0 else -1
        self.run(["ubus", "call", f"hostapd.{i}", "switch_chan", json.dumps(a)])
        self.moves = ([{"t": now, "iface": i, "from": s["channel"], "to": channel, "back": back}] + self.moves)[:20]
        s["foreign"], s["prev"], s["bad_since"] = [], None, None

    def _keep(self, i: str, s: dict) -> None:
        """The new channel worked: write it down, so that it survives a restart."""
        try:
            st = json.loads(self.run(["ubus", "call", "network.wireless", "status"]) or "{}")
        except ValueError:
            return
        for name, r in st.items():
            if any(x.get("ifname") == i for x in r.get("interfaces", [])):
                self.run(["uci", "set", f"wireless.{name}.channel={s['channel']}"])
                self.run(["uci", "commit", "wireless"])

    def weights(self, want: dict[str, str]) -> None:
        """mac -> "boost" or "call"; everybody else has the normal share. Only changes are sent."""
        if not self.have or not self.turns or not self.fair:
            return
        for mac in sorted(set(want) | set(self.given)):
            w = WEIGHT[want.get(mac)]
            i = self.home.get(mac)
            if i is None:
                self.given.pop(mac, None)                            # it left: a new connection starts with the normal share
            elif self.given.get(mac, WEIGHT[None]) != w:
                self.run(["iw", "dev", i, "station", "set", mac, "airtime_weight", str(w)])
                if w == WEIGHT[None]:
                    self.given.pop(mac, None)
                else:
                    self.given[mac] = w

    def crowded(self, iface: str | None) -> float | None:
        """The share of the air others take on this radio's channel."""
        s = self.r.get(iface or "")
        return self.level(s) if s else None

    def steer(self, want: dict[str, str], now: float) -> None:
        """A device in a call or with a boost that sits on the slow band right next to the router is asked, once a day,
        to use the fast one (802.11v; the device decides). Needs OpenWrt's full Wi-Fi service (wpad, not wpad-basic)."""
        for mac in want:
            i = self.home.get(mac)
            s = self.r.get(i or "")
            to = next((j for j, x in self.r.items() if s and x["band"] == 5 and x.get("ssid") == s.get("ssid")), None)
            if not s or s["band"] != 2 or not to or self.signal.get(mac, -100) < -62 or now - self.asked.get(mac, -1e9) < REST_S:
                continue
            if i not in self.can_ask:
                self.can_ask[i] = "bss_transition_request" in self.run(["ubus", "-v", "list", f"hostapd.{i}"])
            if not self.can_ask[i]:
                continue
            try:
                nr = json.loads(self.run(["ubus", "call", f"hostapd.{to}", "rrm_nr_get_own"]))["value"][2]
            except (ValueError, KeyError, IndexError, TypeError):
                continue
            self.asked[mac] = now
            self.run(["ubus", "call", f"hostapd.{i}", "bss_transition_request",
                      json.dumps({"addr": mac, "disassociation_imminent": False, "disassociation_timer": 0, "validity_period": 100, "neighbors": [nr], "abridged": 1})])

    def report(self) -> dict:
        return {"available": bool(self.r), "control": self.on, "turns": self.turns and self.fair is not False, "radios": [{"iface": i, "ssid": s.get("ssid"), "band": s["band"], "channel": s["channel"], "width": s["width"],
                                                "devices": s.get("devices", 0), "others_pct": None if (lv := self.level(s)) is None else round(100 * lv),
                                                "trying": bool(s["trial"])} for i, s in self.r.items()],
                "moves": self.moves[:5], "weights": dict(self.given)}


# ---------------------------------------------------------------------- name and password
class WifiSettings:
    """The Wi-Fi's name and password, changed safely: a typing mistake would lock everybody out, so a change that is
    not confirmed from a device on the new network within three minutes is undone. The password is never shown,
    logged or sent anywhere."""
    WAIT_S = 180.0

    def __init__(self, emit, run=_run):
        self.emit, self.run = emit, run
        self.old: dict | None = None
        self.until = 0.0

    def _sections(self) -> dict[str, dict]:
        u = parse_show(self.run(["uci", "-q", "show", "wireless"]))
        return {k: {**v, "_band": {"2g": "2.4 GHz", "5g": "5 GHz", "6g": "6 GHz"}.get(u.get(str(v.get("device")), {}).get("band"), "")}
                for k, v in u.items() if v.get("_type") == "wifi-iface" and v.get("mode") == "ap"}

    def read(self) -> list[dict]:
        return [{"section": k, "band": v["_band"], "ssid": v.get("ssid", ""), "on": v.get("disabled", "0") != "1", "password_set": bool(v.get("key"))}
                for k, v in self._sections().items()]

    def change(self, req: dict, now: float | None = None) -> dict:
        now = time.monotonic() if now is None else now
        name, pw = req.get("ssid"), req.get("password")
        if name is None and pw is None:
            raise ValueError("nothing to change")
        if name is not None and (not isinstance(name, str) or not 1 <= len(name.encode()) <= 32 or not name.isprintable()):
            raise ValueError("a Wi-Fi name has 1 to 32 characters")
        if pw is not None and (not isinstance(pw, str) or not 8 <= len(pw) <= 63 or not all(32 <= ord(c) < 127 for c in pw)):
            raise ValueError("a Wi-Fi password has 8 to 63 plain characters")
        ap = self._sections()
        if not ap:
            raise ValueError("this router has no Wi-Fi network to change")
        if self.old is None:                                        # (a second change before the first is confirmed keeps the first way back)
            self.old = {k: {o: v.get(o) for o in ("ssid", "key", "encryption")} for k, v in ap.items()}
        for k, v in ap.items():
            new = {**({"ssid": name} if name is not None else {}), **({"key": pw} if pw is not None else {})}
            if pw is not None and v.get("encryption", "none") == "none":
                new["encryption"] = "psk2"
            self._write(k, new)
        self._apply()
        self.until = now + self.WAIT_S
        self.emit("wifi", "Wi-Fi " + " and ".join(x for x, y in (("name", name), ("password", pw)) if y is not None) + " changed; waiting for somebody to confirm", "info")
        return {"ok": True, "confirm_within_s": round(self.WAIT_S)}

    def _write(self, section: str, values: dict) -> None:
        for o, v in values.items():
            self.run(["uci", "set", f"wireless.{section}.{o}={v}"] if v is not None else ["uci", "-q", "delete", f"wireless.{section}.{o}"])

    def _apply(self) -> None:
        self.run(["uci", "commit", "wireless"])
        self.run(["wifi", "reload"])

    def confirm(self) -> bool:
        ok, self.old = self.old is not None, None
        if ok:
            self.emit("wifi", "the new Wi-Fi settings were confirmed and stay", "info")
        return ok

    def undo(self) -> bool:
        if self.old is None:
            return False
        for k, v in self.old.items():
            self._write(k, v)
        self._apply()
        self.old = None
        self.emit("wifi", "the new Wi-Fi settings were not confirmed: the old ones are back", "warn")
        return True

    def step(self, now: float | None = None) -> None:
        if self.old is not None and (time.monotonic() if now is None else now) > self.until:
            self.undo()
