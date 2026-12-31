"""Fibre -> 4G failover for a router with a backup internet line.

On the home kit the backup line is an Android phone's USB tethering, plugged into the router's USB-A port: the
installer makes it a second WAN interface (`iq4g`, DHCP, metric 20) beside the fibre WAN (metric 10). The kernel
already switches when the fibre's route disappears (cable pulled, link down). This watcher covers the case the
kernel cannot see: the fibre link is up but the internet behind it is not (ISP outage, a cut further up, or a
drill started by the Test Kit). It probes the internet through the fibre device only and, after `fail_after_s`
without an answer, adds a default route via the backup line with a lower metric than the fibre's. It takes that
route away after `recover_after_s` of good answers through the fibre again (hold-down: no flapping).

The engine asks `active_dev()` once a second and moves its upload shaper to that device; the estimator re-learns
the rate on the gateway change, as on any path change.

Inputs : /proc/net/route (default routes), the fibre device's carrier, answers through the fibre: to a ping, or, on a
         line that has never answered one (some networks drop them), to a DNS query or an attempt to connect.
Outputs: one override route (metric OVERRIDE_METRIC, via the backup line) while the fibre is failed; status().
On failure: no backup line -> does nothing; a route command that fails is retried on the next tick; stop()
removes the override.
"""
from __future__ import annotations

import errno
import os
import select
import socket
import struct
import subprocess
import time

from .netlink import RouteNews

OVERRIDE_METRIC = 3          # below the fibre's 10 and the backup's 20: only ever the watcher's own route
OWN_MARK = 0x490051          # on the router's own probes: they do not wait in the home's queues (enforce.py, iq-capture.c)
RTF_UP = 0x1


def default_routes(text: str) -> list[dict]:
    """/proc/net/route text -> [{"dev", "gw", "metric"}] for the IPv4 default routes, lowest metric first."""
    out = []
    for ln in text.splitlines()[1:]:
        p = ln.split()
        # columns: Iface Destination Gateway Flags RefCnt Use Metric Mask ...
        if len(p) < 8 or p[1] != "00000000" or p[7] != "00000000":
            continue
        try:
            flags, metric = int(p[3], 16), int(p[6])
            gw = socket.inet_ntoa(struct.pack("<I", int(p[2], 16)))
        except (ValueError, OSError):
            continue
        if not flags & RTF_UP:
            continue
        out.append({"dev": p[0], "gw": gw, "metric": metric})
    out.sort(key=lambda r: r["metric"])
    return out


def default_routes6(text: str) -> list[dict]:
    """/proc/net/ipv6_route text -> [{"dev", "gw", "metric", "reject"}] for the IPv6 default routes."""
    out = []
    for ln in text.splitlines():
        p = ln.split()
        if len(p) < 10 or p[0] != "0" * 32 or p[1] != "00":
            continue
        try:
            gw = socket.inet_ntop(socket.AF_INET6, bytes.fromhex(p[4]))
            metric, flags = int(p[5], 16), int(p[8], 16)
        except (ValueError, OSError):
            continue
        out.append({"dev": p[9], "gw": gw, "metric": metric, "reject": bool(flags & 0x200)})
    out.sort(key=lambda r: r["metric"])
    return out


def read_routes6() -> str:
    try:
        with open("/proc/net/ipv6_route") as f:
            return f.read()
    except OSError:
        return ""


def read_routes() -> str:
    try:
        with open("/proc/net/route") as f:
            return f.read()
    except OSError:
        return ""


def carrier(dev: str) -> bool | None:
    """True/False from /sys/class/net/<dev>/carrier; None when the kernel does not say (virtual devices)."""
    try:
        with open(f"/sys/class/net/{dev}/carrier") as f:
            return f.read().strip() == "1"
    except OSError:
        return None


def _csum(b: bytes) -> int:
    if len(b) % 2:
        b += b"\0"
    s = sum(struct.unpack(f"!{len(b) // 2}H", b))
    s = (s >> 16) + (s & 0xFFFF)
    s += s >> 16
    return ~s & 0xFFFF


class DevicePinger:
    """ICMP echo to the reflectors through one device only (SO_BINDTODEVICE). Non-blocking: send() one probe a
    tick, poll() collects answers. Needs root (raw socket), as the engine has.

    Some networks let no ping through. So as long as no ping has been answered on this line, the same address is also asked for a
    name (DNS) and for a connection (port 443; refused is an answer too). Once one has been, only pings count: the box of some
    providers goes on answering names by itself when its line is cut."""

    NAME = struct.pack("!HHHHH", 0x0100, 1, 0, 0, 0) + b"\x09localhost\0" + struct.pack("!HH", 1, 1)

    def __init__(self, dev: str, reflectors: list[str]):
        self.dev = dev
        self.reflectors = [r for r in reflectors if ":" not in r] or ["1.1.1.1"]
        self.i = 0
        self.seq = 0
        self.ident = os.getpid() & 0xFFFF ^ 0x4951
        self.last_ok: float | None = None
        self.sock = None
        self.pinged = False              # a ping has been answered on this line
        self.names = None                # the socket for DNS ...
        self.conns: list = []            # ... and the attempts to connect that are under way: (since, socket)

    def _socket(self, kind: int, proto: int = 0):
        s = socket.socket(socket.AF_INET, kind, proto)
        try:
            s.setsockopt(socket.SOL_SOCKET, 25, self.dev.encode() + b"\0")   # 25 = SO_BINDTODEVICE
            s.setsockopt(socket.SOL_SOCKET, 36, OWN_MARK)                    # 36 = SO_MARK
            s.setblocking(False)
        except OSError:
            s.close()
            raise
        return s

    def _open(self) -> bool:
        if self.sock is not None:
            return True
        try:
            self.sock = self._socket(socket.SOCK_RAW, socket.IPPROTO_ICMP)
            return True
        except OSError:
            return False

    def forget(self) -> None:
        """Another line: whether it lets pings through has to show."""
        self.pinged = False

    def close(self) -> None:
        if self.sock is not None:
            self.sock.close()
            self.sock = None
        self._only_pings()

    def _only_pings(self) -> None:
        for _, s in self.conns:
            s.close()
        if self.names is not None:
            self.names.close()
        self.names, self.conns = None, []

    def _ask_otherwise(self, dst: str) -> None:
        try:
            self.names = self.names or self._socket(socket.SOCK_DGRAM)
            self.names.sendto(struct.pack("!H", self.seq) + self.NAME, (dst, 53))
        except OSError:
            pass
        s = None
        try:
            s = self._socket(socket.SOCK_STREAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))       # (dropped as soon as it stands)
            if s.connect_ex((dst, 443)) in (0, errno.EINPROGRESS):
                self.conns.append((time.monotonic(), s))
                s = None
        except OSError:
            pass
        if s is not None:
            s.close()

    def _otherwise(self, now: float) -> None:
        while self.names is not None:
            try:
                data = self.names.recv(600)
            except OSError:
                break
            if len(data) >= 12 and data[2] & 0x80:
                self.last_ok = now
        if self.conns:
            done = select.select([], [s for _, s in self.conns], [], 0)[1]
            for s in done:
                if s.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR) in (0, errno.ECONNREFUSED):
                    self.last_ok = now
            for t, s in list(self.conns):
                if s in done or time.monotonic() - t > 3.0:
                    s.close()
                    self.conns.remove((t, s))

    def send(self) -> None:
        if not self._open():
            return
        self.seq = (self.seq + 1) & 0xFFFF
        hdr = struct.pack("!BBHHH", 8, 0, 0, self.ident, self.seq)
        payload = b"IntentQoS-failover"
        pkt = struct.pack("!BBHHH", 8, 0, _csum(hdr + payload), self.ident, self.seq) + payload
        dst = self.reflectors[self.i % len(self.reflectors)]
        self.i += 1
        try:
            self.sock.sendto(pkt, (dst, 0))
        except OSError:          # no route through this device (link down): the watcher sees no answers
            pass
        if not self.pinged:
            self._ask_otherwise(dst)

    def poll(self, now: float) -> None:
        if self.sock is None:
            return
        self._otherwise(now)
        while True:
            try:
                data = self.sock.recv(2048)
            except (BlockingIOError, InterruptedError):
                return
            except OSError:
                return
            ihl = (data[0] & 0x0F) * 4 if data else 0
            if len(data) >= ihl + 8:
                typ, _, _, ident, _ = struct.unpack("!BBHHH", data[ihl:ihl + 8])
                if typ == 0 and ident == self.ident:
                    self.last_ok, self.pinged = now, True
                    self._only_pings()


class Failover:
    """The watcher. `primary` is the fibre WAN device from the configuration; the backup line is any other device
    holding a default route (the kernel's view, so it works whatever the phone's device is called)."""

    def __init__(self, cfg: dict, primary: str, emit, pinger=None, routes=read_routes, link=carrier,
                 run=None, routes6=read_routes6):
        self.news = RouteNews() if routes is read_routes else None       # (else, in tests, the table is always read)
        self._table: list | None = None
        self._table_t = -1e9
        c = cfg.get("failover", {})
        self.enabled = bool(c.get("enabled", True))
        self.interval = float(c.get("interval_s", 1.0))
        self.fail_after = float(c.get("fail_after_s", 3.0))
        self.recover_after = float(c.get("recover_after_s", 10.0))
        self.max_drill = float(c.get("max_drill_s", 300.0))
        self.primary = primary
        self.emit = emit
        self.pinger = pinger if pinger is not None else DevicePinger(primary, cfg.get("estimator", {}).get(
            "reflectors", ["1.1.1.1", "8.8.8.8", "9.9.9.9"]))
        self.routes, self.link, self.routes6 = routes, link, routes6
        self.override6: list[str] | None = None   # the `ip -6 route` arguments of our IPv6 route, if any
        self.run = run or self._run
        self.state = "fibre"                 # fibre | backup
        self.since = None                    # when the current state began
        self.good_since: float | None = None # fibre answering again since
        self.drill_until: float | None = None
        self.override: dict | None = None    # {"dev", "gw"} of the route we added
        self.backup: dict | None = None      # the backup line's default route, if any
        self.fibre_route: dict | None = None
        self._line: tuple | None = None      # the fibre's gateway while its cable is in: another one is another line
        self.heard: float | None = None      # when the engine's own delay probes were last answered through the fibre (they are ten times
                                             # as many: one question a second is easily lost while something fills the line)
        self.reason = ""
        self._t = -1e9
        self._started: float | None = None
        self._looked: float | None = None    # the last look at the answers
        self._newest: float | None = None    # when the newest answer of all came ...
        self.silent = 0.0                    # ... and for how long we have been listening since

    @staticmethod
    def _run(args: list[str]) -> bool:
        return subprocess.run(args, capture_output=True).returncode == 0

    # ------------------------------------------------------------------ control
    def drill(self, seconds: float, now: float | None = None) -> dict:
        """Act as if the fibre had failed for `seconds` (0 ends a drill). Used by the Test Kit's failover test."""
        now = time.monotonic() if now is None else now
        seconds = max(0.0, min(self.max_drill, float(seconds)))
        if seconds == 0:
            if self.drill_until is not None:
                self.emit("failover", "failover drill ended", "info")
            self.drill_until = None
        else:
            self.drill_until = now + seconds
            self.emit("failover", f"failover drill: the fibre counts as failed for {seconds:g} s", "warn")
        self._t = -1e9                       # act on the next tick
        return self.status(now)

    def stop(self) -> None:
        self._remove_override()
        self.pinger.close() if hasattr(self.pinger, "close") else None

    # ------------------------------------------------------------------ the watcher
    def tick(self, now: float) -> None:
        if not self.enabled:
            return
        self.pinger.poll(now)
        self._listen(now)
        if now - self._t < self.interval:
            return
        self._t = now
        if self._started is None:
            self._started = now
            self._clean_stale()
        if self.drill_until is not None and now >= self.drill_until:
            self.drill_until = None
            self.emit("failover", "failover drill over: the fibre may come back", "info")
        rts = self._defaults(now)
        self.fibre_route = next((r for r in rts if r["dev"] == self.primary), None)
        self.backup = next((r for r in rts if r["dev"] != self.primary and r["metric"] != OVERRIDE_METRIC), None)
        if self.override and self.backup and self.backup["dev"] != self.override["dev"]:
            self._remove_override()          # the phone came back on another device or address
        link = self.link(self.primary)
        line = (self.fibre_route["gw"],) if self.fibre_route and link is not False else None
        if line != self._line:
            if line and self._line is not None and hasattr(self.pinger, "forget"):
                self.pinger.forget()         # (the router was carried to another network, or its cable put into another box)
            self._line = line or ()
        self.pinger.send()
        if self.backup is None:
            if self.override:
                self._remove_override()
            if self.state == "backup":
                self._set("fibre", now, "no backup line")
            return
        answering = self._answering()
        grace = now - self._started < self.fail_after      # just started: give the probes time
        if self.drill_until is not None:
            failed, why = True, "drill"
        elif link is False or self.fibre_route is None:
            failed, why = True, "fibre link down"
        elif not answering and not grace:
            failed, why = True, f"no answer through the fibre for {self.fail_after:g} s"
        else:
            failed, why = False, ""
        if failed:
            self.good_since = None
            if self.state == "fibre":
                self._set("backup", now, why)
            if not self.override:
                # also while the kernel has dropped the fibre's route (cable out): when the cable comes back, this
                # route still wins until the fibre has answered for recover_after_s (no flapping on a replug)
                self._add_override()
            return
        if self.good_since is None:
            self.good_since = now
        if self.state == "backup" and now - self.good_since >= self.recover_after:
            self._remove_override()
            self._set("fibre", now, f"fibre answering again for {self.recover_after:g} s")

    def _listen(self, now: float) -> None:
        """How long has the line been silent? The engine looks at least once a second. When it stood still for longer itself (a processor
        with too much to do), nobody asked and nobody listened: of such a pause one second counts."""
        gap = min(1.0, now - self._looked) if self._looked is not None else 0.0
        self._looked = now
        self.silent += gap
        newest = max((t for t in (self.pinger.last_ok, self.heard) if t is not None), default=None)
        if newest is not None and newest != self._newest:
            self.silent = min(self.silent, now - newest)
        self._newest = newest

    def _answering(self) -> bool:
        return self._newest is not None and self.silent <= self.fail_after

    def _set(self, state: str, now: float, why: str) -> None:
        self.state, self.since, self.reason = state, now, why
        if state == "backup":
            self.emit("failover", f"fibre failed ({why}): internet now through the 4G backup "
                                  f"({self.backup['dev'] if self.backup else '?'})", "warn")
        else:
            self.emit("failover", f"back on the fibre ({why})", "info")

    def _clean_stale(self) -> None:
        """Routes with our metric left by an engine that was killed or restarted mid-failover. Nothing else uses
        metric OVERRIDE_METRIC, and this watcher has not added any yet: without this the home stayed on the phone's
        4G (shaped as 4G, using its mobile data) after an engine restart, with the fibre fine."""
        m = str(OVERRIDE_METRIC)
        for _ in range(4):
            if not self.run(["ip", "route", "del", "default", "metric", m]):
                break
        for args in (["ip", "-6", "route", "del", "unreachable", "default", "metric", m],
                     ["ip", "-6", "route", "del", "default", "metric", m]):
            for _ in range(4):
                if not self.run(args):
                    break

    def _add_override(self) -> None:
        b = self.backup
        if self.run(["ip", "route", "add", "default", "via", b["gw"], "dev", b["dev"], "metric", str(OVERRIDE_METRIC)]):
            self.override = {"dev": b["dev"], "gw": b["gw"]}
            self._add_override6(b["dev"])

    def _add_override6(self, dev: str) -> None:
        """IPv6 follows the failover too. Through the phone when it gives IPv6; otherwise IPv6 is made unreachable
        while on 4G, so the home's devices fall back to IPv4 at once instead of waiting on a dead fibre path (a
        call or a download over IPv6 would otherwise hang until it timed out)."""
        if self.override6 is not None:
            return
        rts = [r for r in default_routes6(self.routes6()) if r["metric"] != OVERRIDE_METRIC]
        if not rts:
            return                          # no IPv6 internet here at all: nothing to move
        b6 = next((r for r in rts if r["dev"] == dev and not r["reject"]), None)
        m = str(OVERRIDE_METRIC)
        args = (["default", "via", b6["gw"], "dev", dev, "metric", m] if b6
                else ["unreachable", "default", "metric", m])
        if self.run(["ip", "-6", "route", "add"] + args):
            self.override6 = args

    def _remove_override(self) -> None:
        if not self.override:
            return
        o = self.override
        self.run(["ip", "route", "del", "default", "via", o["gw"], "dev", o["dev"], "metric", str(OVERRIDE_METRIC)])
        self.override = None
        if self.override6 is not None:
            self.run(["ip", "-6", "route", "del"] + self.override6)
            self.override6 = None

    # ------------------------------------------------------------------ outputs
    def _defaults(self, now: float) -> list[dict]:
        """The default routes; read again when the kernel says that something changed, and every five seconds."""
        if self._table is None or self.news is None or self.news.changed() or now - self._table_t > 5.0:
            self._table, self._table_t = default_routes(self.routes()), now
        return self._table

    def active_dev(self, now: float | None = None) -> str | None:
        """The device the internet goes through now: the lowest-metric default route."""
        rts = self._defaults(time.monotonic() if now is None else now)
        return rts[0]["dev"] if rts else None

    def status(self, now: float | None = None) -> dict:
        now = time.monotonic() if now is None else now
        return {
            "enabled": self.enabled, "state": self.state, "reason": self.reason,
            "since_s": round(now - self.since, 1) if self.since is not None else None,
            "drill_s_left": round(self.drill_until - now, 1) if self.drill_until else None,
            "fibre": {"dev": self.primary, "route": bool(self.fibre_route),
                      "gateway": self.fibre_route["gw"] if self.fibre_route else None,
                      "answering": self._answering()},
            "backup": ({"dev": self.backup["dev"], "gateway": self.backup["gw"]} if self.backup else None),
            "ipv6": (None if self.override6 is None else
                     "through the backup line" if self.override6[0] == "default" else "unreachable while on 4G"),
        }
