"""The kernel's answers without a detour: counters of the queues and Wi-Fi stations, read over netlink.

The engine looks at its queues several times a second on a small processor. Starting `tc` or `iw` costs a new process
each time; a new socket for every question, one question per device and Python objects for fields nobody reads cost less,
but were still most of what an idle engine did (measured on an emulated Cortex-A53, systemsim/openwrt-one/). So: one
socket that stays open, one question for all devices, and only the fields that are used.
"""
from __future__ import annotations

import os
import socket
import struct

_REQUEST, _DUMP, _DONE, _ERROR = 0x1, 0x300, 3, 2
_GETQDISC = 38
_ATTR = struct.Struct("=HH").unpack_from
_U32 = struct.Struct("=I").unpack_from


def _open(family: int):
    """A netlink socket that gives up after a second. (The timeout is the kernel's: Python's own would add a system
    call to every read.)"""
    s = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, family)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVTIMEO, struct.pack("qq" if socket.SO_RCVTIMEO == 66 else "ll", 1, 0))
    except OSError:
        s.settimeout(1.0)
    return s


def _attrs(buf, p: int, end: int):
    """(type, where its content starts, where it ends) of each attribute."""
    while p + 4 <= end:
        ln, ty = _ATTR(buf, p)
        if ln < 4:
            return
        yield ty & 0x3FFF, p + 4, p + ln
        p += (ln + 3) & ~3


class QueueCounters:
    """Bytes, packets, drops, marks, backlog and waiting time of queues on several devices."""
    HEAD = struct.Struct("=IHHIIBBHiIII").unpack_from          # nlmsghdr, then tcmsg
    BASIC, QUEUE = struct.Struct("=QI").unpack_from, struct.Struct("=III").unpack_from
    SIZE = 1 << 16

    def __init__(self):
        self.sock = None
        self.index: dict[str, int] = {}                        # device -> its number in the kernel
        self.marks: dict = {}                                  # (device number, queue) -> (bytes, marks) at the last look
        self.buf = bytearray(self.SIZE + 64)
        self.view = memoryview(self.buf)[:self.SIZE]
        self.ask = struct.pack("=IHHIIBBHiIII", 36, _GETQDISC, _REQUEST | _DUMP, 1, 0, 0, 0, 0, 0, 0, 0, 0)

    def close(self) -> None:
        if self.sock is not None:
            self.sock.close()
        self.sock, self.index = None, {}

    def read(self, devs, majors) -> dict[str, dict[int, dict]]:
        """{device: {queue number: counters}} for the queues whose number (the 40 of "40:") is in `majors`."""
        try:
            if self.sock is None:
                self.sock = _open(0)                           # NETLINK_ROUTE
            for d in devs:
                if d not in self.index:
                    self.index[d] = socket.if_nametoindex(d)
            out = self._read(devs, majors)
        except (OSError, KeyError, struct.error):
            self.close()
            raise
        for d in devs:
            if not out[d]:                                     # made again under a new number (PPPoE), or somebody removed the queues
                self.index.pop(d, None)
        return out

    def _read(self, devs, majors) -> dict:
        name = {self.index[d]: d for d in devs}
        out: dict = {d: {} for d in devs}
        self.sock.send(self.ask)
        buf, head = self.buf, self.HEAD
        while True:
            n, off = self.sock.recv_into(self.view), 0
            while off + 16 <= n:
                ln, ty, _f, _s, _p, _a, _b, _c, idx, handle, _parent, _i = head(buf, off)
                if ty == _DONE or ln < 16:
                    return out
                if ty == _ERROR:
                    raise OSError("the kernel refused the question")
                d = name.get(idx)
                if d is not None and handle >> 16 in majors:
                    out[d][handle >> 16] = self._queue(buf, off + 36, off + ln, (idx, handle))
                off += (ln + 3) & ~3

    def _queue(self, buf, p: int, end: int, key: tuple) -> dict:
        kind, r, app = 0, {"bytes": 0, "packets": 0, "drops": 0, "backlog": 0, "qlen": 0}, None
        for ty, a, z in _attrs(buf, p, end):
            if ty == 1:
                kind = buf[a]
            elif ty == 7:                                      # TCA_STATS2
                for t, b, e in _attrs(buf, a, z):
                    if t == 1:
                        r["bytes"], r["packets"] = self.BASIC(buf, b)
                    elif t == 3:
                        r["qlen"], r["backlog"], r["drops"] = self.QUEUE(buf, b)
                    elif t == 4:
                        app = (b, e)
        if app and kind == 0x63:                               # c(ake)
            seen, marks = self.marks.get(key, (-1, 0))
            r["avg_delay_us"] = r["peak_delay_us"] = 0
            if r["backlog"] or r["bytes"] != seen:             # (CAKE keeps the last value of a queue that rests)
                for t, b, e in _attrs(buf, *app):
                    if t == 10:                                # TCA_CAKE_STATS_TIN_STATS: a list of tins, here one
                        for _n, b1, e1 in _attrs(buf, b, e):
                            for k, x, _e in _attrs(buf, b1, e1):
                                if k == 8:
                                    marks = _U32(buf, x)[0]
                                elif k == 18:
                                    r["peak_delay_us"] = _U32(buf, x)[0]
                                elif k == 19:
                                    r["avg_delay_us"] = _U32(buf, x)[0]
                            break
                self.marks[key] = (r["bytes"], marks)
            r["ecn_mark"] = marks
        elif app and kind == 0x66 and app[1] - app[0] >= 32 and not _U32(buf, app[0])[0]:      # f(q_codel): marks by delay, and L4S marks
            r["ecn_mark"] = _U32(buf, app[0] + 12)[0] + _U32(buf, app[0] + 28)[0]
        return r


class DeviceBytes:
    """What the given devices have sent, all in all: one read of an open file each."""

    def __init__(self, devs):
        self.devs, self.files = devs, {}                       # devs(): their names now (the internet port can change)

    def read(self) -> int:
        n = 0
        for d in self.devs():
            try:
                if d not in self.files:
                    self.files[d] = os.open(f"/sys/class/net/{d}/statistics/tx_bytes", os.O_RDONLY)
                n += int(os.pread(self.files[d], 32, 0))
            except (OSError, ValueError):                      # the device went away
                fd = self.files.pop(d, None)
                if fd is not None:
                    os.close(fd)
        return n


class RouteNews:
    """Tells when routes, addresses or links changed, so that nobody has to read the route table over and over."""

    def __init__(self):
        self.sock = None

    def changed(self) -> bool:
        """Did anything change since the last call? Yes, when in doubt."""
        if self.sock is None:
            try:
                s = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, 0)
                # links too: the kernel drops the routes of a port that goes down without a word about the routes
                s.bind((0, 0x1 | 0x10 | 0x40))
                s.setblocking(False)
                self.sock = s
            except OSError:
                pass
            return True
        news = False
        while True:
            try:
                if not self.sock.recv(1 << 16):
                    return True
                news = True
            except BlockingIOError:
                return news
            except OSError:                                    # more news than the socket could hold
                return True


class Wireless:
    """Devices on the router's own access points (what `iw dev X station dump` says), over nl80211."""
    AP = (3, 4, 7)                                             # access point, its VLANs, mesh point

    def __init__(self):
        self.sock = None
        self.family = 0

    def _ask(self, ty: int, cmd: int, attrs: bytes, flags: int) -> list[bytes]:
        """The generic-netlink answers, each from its command byte on."""
        body = struct.pack("=BBH", cmd, 1 if ty == 16 else 0, 0) + attrs
        self.sock.send(struct.pack("=IHHII", 16 + len(body), ty, _REQUEST | flags, 1, 0) + body)
        out: list[bytes] = []
        while True:
            data, off = self.sock.recv(1 << 16), 0
            while off + 16 <= len(data):
                ln, t = struct.unpack_from("=IH", data, off)
                if t == _DONE or ln < 16:
                    return out
                if t == _ERROR:
                    raise OSError("nl80211 refused the question")
                out.append(data[off + 16:off + ln])
                off += (ln + 3) & ~3
            if not flags & _DUMP:
                return out

    @staticmethod
    def _attr(ty: int, value: bytes) -> bytes:
        return struct.pack("=HH", 4 + len(value), ty) + value + b"\0" * (-len(value) % 4)

    def stations(self) -> dict[str, dict] | None:
        """mac -> readings; None when this router has no Wi-Fi to ask."""
        try:
            if self.sock is None:
                self.sock = _open(16)                          # NETLINK_GENERIC
            if not self.family:
                m = self._ask(16, 3, self._attr(2, b"nl80211\0"), 0)[0]
                self.family = next(struct.unpack_from("=H", m, a)[0] for t, a, _z in _attrs(m, 4, len(m)) if t == 1)
            out: dict[str, dict] = {}
            for m in self._ask(self.family, 5, b"", _DUMP):    # interfaces
                x = {t: m[a:z] for t, a, z in _attrs(m, 4, len(m)) if t in (3, 4, 5)}
                if 3 in x and 4 in x and _U32(x.get(5, b"\0" * 4))[0] in self.AP:
                    iface = x[4].rstrip(b"\0").decode("utf-8", "replace")
                    for s in self._ask(self.family, 17, self._attr(3, x[3]), _DUMP):
                        y = {t: (a, z) for t, a, z in _attrs(s, 4, len(s)) if t in (6, 21)}
                        if 6 in y and 21 in y:
                            out[":".join(f"{b:02x}" for b in s[y[6][0]:y[6][1]])] = self._station(s, *y[21], iface)
            return out
        except (OSError, IndexError, StopIteration, struct.error):
            if self.sock is not None:
                self.sock.close()
            self.sock, self.family = None, 0
            return None

    @staticmethod
    def _station(s: bytes, p: int, end: int, iface: str) -> dict:
        r: dict = {"iface": iface}

        def rate(a: int, z: int) -> float | None:              # in units of 100 kbit/s; the 16-bit field is there for old programs
            x = {t: a1 for t, a1, _z in _attrs(s, a, z)}
            return _U32(s, x[5])[0] / 10 if 5 in x else struct.unpack_from("=H", s, x[1])[0] / 10 if 1 in x else None
        for t, a, z in _attrs(s, p, end):
            if t == 7:
                r["signal_dbm"] = float(struct.unpack_from("b", s, a)[0])
            elif t in (8, 14):
                v = rate(a, z)
                if v is not None:
                    r["tx_mbit" if t == 8 else "rx_mbit"] = v
            elif t in (10, 11, 12):
                r[{10: "tx_packets", 11: "tx_retries", 12: "tx_failed"}[t]] = _U32(s, a)[0]
            elif t == 27:
                r["expected_mbit"] = _U32(s, a)[0] / 1000
        if r.get("tx_packets"):
            r["retry_pct"] = round(100.0 * r.get("tx_retries", 0) / r["tx_packets"], 1)
        return r
