"""The router's own health: some thirty readings from /proc, /sys and OpenWrt's tools, each with a verdict.

Used by the healer (healer.py), the household app ("Is my router all right?") and the operator's console. Every reading
is {key, label, value, unit, state: ok | warn | bad, why}. What a router does not have (a thermal sensor, a modem) is
left out rather than guessed. Reading them all costs a few milliseconds; the slow ones (DNS, Wi-Fi) run on the healer's
own thread.
"""
from __future__ import annotations

import json
import os
import random
import socket
import struct
import subprocess
import time

BUILD_T = 1_767_000_000          # a clock before this (end of 2025) is wrong: the router has not found the time yet


def run_cmd(cmd: list[str], timeout: float = 3) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


_at_work: list = []


def at_work(limit: float = 120.0) -> bool:
    """Is a service script that we started still busy? (One that hangs stops counting after `limit` seconds.)"""
    _at_work[:] = [(p, t) for p, t in _at_work if p.poll() is None]
    return any(time.monotonic() - t < limit for _, t in _at_work)


def run_script(cmd: list[str], wait: float = 15.0) -> bool:
    """One of the router's own service scripts, never cut off: a restart is a stop and then a start, and one that dies
    between the two leaves the home without the service. After `wait` seconds we go on, and it finishes by itself."""
    at_work()
    try:
        p = subprocess.Popen(cmd, start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return False
    try:
        return p.wait(wait) == 0
    except subprocess.TimeoutExpired:
        _at_work.append((p, time.monotonic()))
        return True


class Processor:
    """How much of the busiest core moving packets takes. One read of an open file.

    (Not how busy that core is: packets go before programs, so a core that programs fill up still has room for them.)"""

    def __init__(self, path: str = "/proc/stat"):
        self.path, self.fd, self.old = path, None, {}

    def read(self) -> float:
        """The share since the last call, 0 to 1."""
        try:
            if self.fd is None:
                self.fd = os.open(self.path, os.O_RDONLY)
            text = os.pread(self.fd, 4096, 0).decode()
        except OSError:
            return 0.0
        most = 0.0
        for ln in text.split("\n")[1:]:
            f = ln.split()
            if not f or not f[0].startswith("cpu") or len(f) < 8:
                break
            v = [int(x) for x in f[1:9]]
            now = (sum(v), v[5] + v[6])
            was = self.old.get(f[0], now)
            self.old[f[0]] = now
            if now[0] > was[0]:
                most = max(most, (now[1] - was[1]) / (now[0] - was[0]))
        return most


def dns_ms(server: str, name: str = "openwrt.org", timeout: float = 2.0) -> float | None:
    """Milliseconds until `server` answers one question, or None."""
    q = struct.pack("!HHHHHH", random.randrange(65536), 0x0100, 1, 0, 0, 0) + b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0\0\1\0\1"
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.settimeout(timeout)
        t = time.monotonic()
        s.sendto(q, (server, 53))
        while True:
            b, _ = s.recvfrom(1500)
            if b[:2] == q[:2]:
                ok = (b[3] & 0x0F) in (0, 3)             # an answer, or an honest "no such name"
                return (time.monotonic() - t) * 1000 if ok else None
    except OSError:
        return None
    finally:
        s.close()


class Vitals:
    def __init__(self, root: str = "/", wan: str = "eth0", lan: str = "br-lan", run=run_cmd, dns=dns_ms, now=time.time):
        self.root, self.wan, self.lan, self.run, self.dns, self.now = root, wan, lan, run, dns, now
        self.prev: dict = {}
        self.last: list[dict] = []
        self.packets_fill_a_core = False
        self.looks, self.air = 0, []                          # the Wi-Fi readings need programs: every third look, unless something is wrong
        self.dns_fails = 0

    # ------------------------------------------------------------------ helpers
    def _read(self, path: str) -> str | None:
        try:
            with open(os.path.join(self.root, path.lstrip("/"))) as f:
                return f.read().strip()
        except OSError:
            return None

    def _int(self, path: str) -> int | None:
        try:
            return int(self._read(path) or "")
        except ValueError:
            return None

    def _delta(self, key: str, v: float | None) -> float | None:
        """Change since the last reading (None the first time and after a counter reset)."""
        if v is None:
            return None
        old, self.prev[key] = self.prev.get(key), v
        return v - old if old is not None and v >= old else None

    # ------------------------------------------------------------------ all readings
    def read(self, wifi: bool = True) -> list[dict]:
        out: list[dict] = []

        def add(key, label, value, unit="", state="ok", why=""):
            if value is not None:
                out.append({"key": key, "label": label, "value": value, "unit": unit, "state": state, "why": why})
        self._system(add)
        self._ports(add)
        self._services(add)
        if wifi:
            if self.looks % 3 == 0 or any(x["state"] != "ok" for x in self.air):
                n = len(out)
                self._wifi(add)
                self.air = out[n:]
            else:
                out += self.air
            self.looks += 1
        self.last = out
        return out

    def _system(self, add) -> None:
        up = self._read("/proc/uptime")
        if up:
            add("uptime", "Running since", round(float(up.split()[0]) / 3600, 1), "h")
        la, cores = self._read("/proc/loadavg"), max(1, (self._read("/proc/stat") or "").count("\ncpu"))
        if la:
            x = float(la.split()[0])
            add("load", "Work waiting for the processor", x, "", "warn" if x > 3 * cores else "ok", "more work than the processor can do" if x > 3 * cores else "")
        st = self._read("/proc/stat")
        if st:
            f = [int(v) for v in st.split("\n")[0].split()[1:9]]
            busy, soft, tot = self._delta("busy", sum(f) - f[3] - f[4]), self._delta("soft", f[6]), self._delta("tot", sum(f))
            if tot:
                b, s = round(100 * (busy or 0) / tot), round(100 * (soft or 0) / tot)
                add("cpu", "Processor in use", b, "%", "bad" if b >= 97 else "warn" if b >= 88 else "ok", "the router has no time left for traffic" if b >= 97 else "")
                add("cpu_network", "of which moving traffic", s, "%")
            cores = []
            for ln in st.split("\n")[1:]:
                f = ln.split()
                if not f or not f[0].startswith("cpu") or len(f) < 8:
                    break
                v = [int(x) for x in f[1:9]]
                busy, soft, tot = self._delta(f[0] + "b", sum(v) - v[3] - v[4]), self._delta(f[0] + "s", v[6]), self._delta(f[0] + "t", sum(v))
                if tot:
                    cores.append((round(100 * (busy or 0) / tot), (soft or 0) / tot))
            if len(cores) > 1:                               # one core usually does all of a port's packets: the average hides that
                b, s = max(cores)
                self.packets_fill_a_core = max(x[1] for x in cores) >= 0.9
                add("cpu_core", "Busiest processor core", b, "%", "warn" if b >= 95 else "ok",
                    ("moving packets takes all of it: the line is faster than this router can shape" if self.packets_fill_a_core else "") if b >= 95 else "")
        mi = {ln.split(":")[0]: int(ln.split()[1]) for ln in (self._read("/proc/meminfo") or "").split("\n") if ln.count(":") == 1 and len(ln.split()) > 1}
        if mi.get("MemTotal"):
            p = round(100 * mi.get("MemAvailable", 0) / mi["MemTotal"])
            add("memory_free", "Memory free", p, "%", "bad" if p < 6 else "warn" if p < 12 else "ok", "programs may be stopped soon" if p < 12 else "")
        t = max((v for z in range(12) if (v := self._int(f"/sys/class/thermal/thermal_zone{z}/temp")) is not None), default=None)
        if t is not None:
            t = round(t / 1000 if t > 1000 else t)
            add("temperature", "Temperature", t, "°C", "bad" if t >= 100 else "warn" if t >= 90 else "ok", "give the router more air" if t >= 90 else "")
        for key, label, path in (("flash_free", "Storage free", "/overlay"), ("tmp_free", "Working space free", "/tmp")):      # nosec B108 (only its free space is read)
            try:
                v = os.statvfs(os.path.join(self.root, path.lstrip("/")))
            except OSError:
                continue
            p, plenty = round(100 * v.f_bavail / max(1, v.f_blocks)), v.f_bavail * v.f_frsize > 64_000_000
            add(key, label, p, "%", "ok" if plenty or p >= 8 else "warn" if p >= 3 else "bad", "settings can no longer be saved" if p < 3 and not plenty else "")
        n, m = self._int("/proc/sys/net/netfilter/nf_conntrack_count"), self._int("/proc/sys/net/netfilter/nf_conntrack_max")
        if n is not None and m:
            p = round(100 * n / m)
            add("connections", "Connection table in use", p, "%", "bad" if p >= 95 else "warn" if p >= 85 else "ok", "new connections will be refused" if p >= 85 else "")
        wrong = self.now() < BUILD_T
        add("clock", "Clock", "wrong" if wrong else "right", "", "warn" if wrong else "ok", "the router has not found the time: secure sites may fail" if wrong else "")

    def _ports(self, add) -> None:
        for dev, who in ((self.wan, "wan"), *((p, p) for p in self._lan_ports())):
            base, name = f"/sys/class/net/{dev}", "internet port" if who == "wan" else f"port {who}"
            c = self._int(f"{base}/carrier")
            if c is None:
                if who == "wan":
                    add("wan_link", "Cable in the internet port", "no such port", "", "bad", "the internet port has disappeared")
                continue
            if who == "wan":
                add("wan_link", "Cable in the internet port", "in" if c else "out", "", "ok" if c else "bad", "" if c else "no signal: check the cable and the provider's box")
            if not c:
                continue
            sp, dx = self._int(f"{base}/speed"), self._read(f"{base}/duplex")
            if sp and sp > 0:
                slow = sp < 1000 and who == "wan" or sp <= 100 and who != "wan"
                half = dx == "half"
                add(f"{who}_speed", f"Speed of the {name}", sp, "Mbit/s", "warn" if half or (slow and sp <= 10) else "ok",
                    "half duplex: a damaged cable or an old device" if half else "a cable with a broken wire falls back to this" if slow and sp <= 100 else "")
            pk, crc = self._delta(f"{who}.pk", self._int(f"{base}/statistics/rx_packets")), self._int(f"{base}/statistics/rx_crc_errors")
            err = self._delta(f"{who}.err", max(crc or 0, self._int(f"{base}/statistics/rx_errors") or 0))
            if pk and err is not None:
                r = 100.0 * err / max(1, pk + err)
                add(f"{who}_errors", f"Damaged packets on the {name}", round(r, 2), "%", "bad" if r > 1 else "warn" if r > 0.05 else "ok",
                    "a damaged cable or plug: replace the cable" if r > 0.05 else "")
            fl = self._delta(f"{who}.flaps", self._int(f"{base}/carrier_changes"))
            if fl is not None and who == "wan":
                add("wan_flaps", "Cable lost and found again", int(fl), "times", "bad" if fl >= 6 else "warn" if fl >= 2 else "ok", "a loose plug or a failing box" if fl >= 2 else "")

    def _lan_ports(self) -> list[str]:
        try:
            return sorted(p for p in os.listdir(os.path.join(self.root, f"sys/class/net/{self.lan}/brif")) if not p.startswith(("wl", "phy", "ra")))[:8]
        except OSError:
            return []

    def _services(self, add) -> None:
        ms = self.dns("127.0.0.1")
        self.dns_fails = 0 if ms is not None else self.dns_fails + 1
        add("dns", "Name lookups (DNS)", round(ms) if ms is not None else "no answer", "ms" if ms is not None else "",
            "bad" if ms is None else "warn" if ms > 500 else "ok", "apps cannot find their servers" if ms is None else "slow lookups delay every page" if ms > 500 else "")
        leases = self._read("/tmp/dhcp.leases")                 # nosec B108 (OpenWrt keeps it there)
        if leases is not None:
            add("devices_known", "Devices with an address", len([x for x in leases.split("\n") if x]), "")

    def _wifi(self, add) -> None:
        try:
            st = json.loads(self.run(["ubus", "call", "network.wireless", "status"]) or "{}")
        except ValueError:
            return
        for radio, r in sorted(st.items()):
            if not isinstance(r, dict) or r.get("disabled"):
                continue
            up = bool(r.get("up"))
            ch, band = (r.get("config") or {}).get("channel", "auto"), (r.get("config") or {}).get("band", "")
            add(f"wifi_{radio}", f"Wi-Fi {band or radio}", "on" if up else "off", "", "ok" if up else "bad", "" if up else "this radio should be on")
            for i in r.get("interfaces") or []:
                if not up or not i.get("ifname"):
                    continue
                sv = self.run(["iw", "dev", i["ifname"], "survey", "dump"])
                act = busy = None
                for blk in sv.split("Survey data")[1:]:
                    if "[in use]" in blk:
                        g = {ln.split(":")[0].strip(): ln.split(":")[1].split()[0] for ln in blk.split("\n") if ":" in ln and len(ln.split(":")[1].split()) > 0}
                        act, busy = self._delta(f"{i['ifname']}.act", float(g.get("channel active time", 0))), self._delta(f"{i['ifname']}.busy", float(g.get("channel busy time", 0)))
                if act:
                    p = round(100 * (busy or 0) / act)
                    add(f"wifi_{radio}_busy", f"Air in use on Wi-Fi {band or radio} (channel {ch})", p, "%", "warn" if p >= 70 else "ok", "crowded channel" if p >= 70 else "")
                break
