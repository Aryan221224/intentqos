"""Module 5 -- Enforcement: Linux `tc` shaping + nftables per-flow class marking.

Two interchangeable, fully inspectable backends:

* HtbBackend  -- a tree of seven classes (boost / voice / video / TV / pages /
  low-latency / downloads) with guaranteed rates (what each needs, never below its
  floor) and borrowing by priority. TV, pages and downloads end in CAKE queues where
  the kernel has them (fair per device, then per connection), the others in fq_codel;
  short bfifos on a kernel with neither. The default: only the tree honours
  guarantees by need, boosts and the low-latency class.
* CakeBackend -- `cake diffserv4` alone, with per-host isolation (dual-dsthost on the
  LAN side, dual-srchost on the WAN side, optional `nat`). The engine changes
  only the bandwidth and which tin each flow is in. For a kernel without fq_codel.

L4S lane (IntentQoS 2.0). Packets marked ECT(1) come from senders with scalable congestion control
(L4S, RFC 9330/9331) that want a congestion signal after about a millisecond of queue, not the 5 ms
classic AQMs wait. With fq_codel leaves the engine sets `ce_threshold 1ms ce_threshold_selector 0x1/0x3`
(Linux 5.16+): ECT(1) packets get CE marks at 1 ms in their own flow queue, classic traffic is untouched.
Where the kernel has DualPI2 (Linux 6.17+), the intent and voice leaves use it instead. CAKE has no L4S
mode; with CAKE, ECT(1) flows are still classified and shown, and CAKE marks them the classic way.

cake_mq (Linux 7.0, backported in OpenWrt's 6.12 tree): one CAKE per hardware queue sharing one
shaper, so shaping spreads over CPU cores. Chosen automatically when the kernel has it and the
interface has several transmit queues.

Flow -> class mapping is an nftables verdict map keyed on the 5-tuple (both
directions) with element timeouts, so marks expire by themselves if the engine
dies. A mark becomes skb->priority (selects the HTB class / CAKE tin) and,
optionally, a DSCP code point (so Wi-Fi WMM and upstream gear can honour it).

Every change is a transaction: the last-known-good configuration is kept,
the new one is applied in one `tc -batch`, read back and verified, and on any
failure the last-known-good one is re-applied (bounded, observable, reversible).
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import subprocess
from struct import error as struct_error
import threading
import time

from . import TIN_BE, TIN_BULK, TIN_INTENT, TIN_L4S, TIN_NAMES, TIN_ORDER, TIN_STREAM, TIN_VIDEO, TIN_VOICE
from .failover import OWN_MARK
from .netlink import QueueCounters

TINS = [TIN_INTENT, TIN_VOICE, TIN_VIDEO, TIN_STREAM, TIN_BE, TIN_L4S, TIN_BULK]
HTB_CLASSID = {TIN_INTENT: 5, TIN_VOICE: 10, TIN_VIDEO: 20, TIN_STREAM: 25, TIN_BE: 30, TIN_L4S: 35, TIN_BULK: 40}
HTB_PRIO = TIN_ORDER
# CAKE diffserv4 priority-override minors are 1-based in display order: Bulk, Best Effort, Video, Voice
CAKE_MINOR = {TIN_INTENT: 4, TIN_VOICE: 4, TIN_VIDEO: 3, TIN_STREAM: 2, TIN_BE: 2, TIN_L4S: 2, TIN_BULK: 1}
DSCP = {TIN_INTENT: "ef", TIN_VOICE: "ef", TIN_VIDEO: "af41", TIN_STREAM: "af31", TIN_BE: "cs0", TIN_L4S: "cs0", TIN_BULK: "cs1"}
MARK_BASE = 0x51000          # marks 0x51000..0x51006 -> tins 0..6 (leaves other mark bits for the firewall)


class TcError(RuntimeError):
    pass


def run(cmd: list[str], inp: str | None = None, check: bool = True) -> str:
    r = subprocess.run(cmd, input=inp, text=True, capture_output=True)
    if check and r.returncode != 0:
        detail = ""
        m = re.search(r"-:(\d+)", r.stderr or "")
        if inp and m:                      # name the batch line that failed, so the log says what broke
            lines = inp.splitlines()
            k = int(m.group(1)) - 1
            if 0 <= k < len(lines):
                detail = f" [line: {lines[k][:160]}]"
        raise TcError(f"{' '.join(cmd)} -> {r.returncode}: {r.stderr.strip()[:400]}{detail}")
    return r.stdout


def tc_json(cmd: list[str]):
    """Run a `tc -j ...` command and parse its JSON. Some iproute2 builds print text around (or instead
    of) the JSON; the JSON array is cut out when it is there, otherwise TcError says what came back."""
    out = run(cmd).strip()
    if not out:
        return []
    try:
        return json.loads(out)
    except ValueError:
        i, j = out.find("["), out.rfind("]")
        if 0 <= i < j:
            try:
                return json.loads(out[i:j + 1])
            except ValueError:
                pass
        raise TcError(f"{' '.join(cmd)}: not JSON ({out[:120]!r})")


# ------------------------------------------------------------------ qdisc statistics over netlink
# The estimator reads the shaper's counters every tick. Running `tc -j -s qdisc show` for that costs a fork and
# exec per device per tick, and OpenWrt's tc writes its JSON one byte per syscall: the full-system emulation on
# the real OpenWrt 25.12 image measured about seven tc processes a second at idle. This reads the same counters
# in-process with one netlink dump (RTM_GETQDISC) and returns them in `tc -j -s` shape; tc stays the fallback.
_RTM_GETQDISC, _NLM_F_REQUEST, _NLM_F_DUMP, _NLMSG_DONE, _NLMSG_ERROR = 38, 0x1, 0x300, 3, 2
_RTM_GETTCLASS = 42
_TCA_HTB_PARMS, _TCA_HTB_RATE64, _TCA_HTB_CEIL64 = 1, 6, 7
_TCA_KIND, _TCA_OPTIONS, _TCA_STATS2 = 1, 2, 7
_TCA_STATS_BASIC, _TCA_STATS_QUEUE, _TCA_STATS_APP = 1, 3, 4
_TCA_CAKE_BASE_RATE64 = 2
# linux/pkt_sched.h: the cake stats enums start with an INVALID and a PAD entry
_TCA_CAKE_STATS_TIN_STATS = 10
_CAKE_TIN = {2: "sent_packets", 3: "sent_bytes", 4: "drops", 8: "ecn_mark", 10: "backlog_packets",
             11: "backlog_bytes", 18: "peak_delay_us", 19: "avg_delay_us", 20: "base_delay_us",
             21: "sparse_flows", 22: "bulk_flows", 23: "unresponsive_flows"}


def _nl_attrs(buf: bytes, off: int = 0, end: int | None = None) -> dict:
    """Netlink attributes -> {type: payload bytes} (nested flag stripped)."""
    import struct
    end = len(buf) if end is None else end
    out = {}
    while off + 4 <= end:
        ln, ty = struct.unpack_from("HH", buf, off)
        if ln < 4:
            break
        out[ty & 0x3FFF] = buf[off + 4:off + ln]
        off += (ln + 3) & ~3
    return out


def _nl_int(b: bytes) -> int:
    return int.from_bytes(b[:8] if len(b) >= 8 else b[:4], "little")


def qdisc_stats_netlink(dev: str) -> list[dict]:
    """`tc -j -s qdisc show dev DEV` for cake (and the basic counters of any qdisc), read over netlink."""
    import socket
    import struct
    ifindex = socket.if_nametoindex(dev)
    s = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, 0)   # NETLINK_ROUTE
    try:
        s.settimeout(1.0)
        tcm = struct.pack("BBHiIII", 0, 0, 0, 0, 0, 0, 0)
        s.send(struct.pack("IHHII", 16 + len(tcm), _RTM_GETQDISC, _NLM_F_REQUEST | _NLM_F_DUMP, 1, 0) + tcm)
        out, done = [], False
        while not done:
            data = s.recv(1 << 16)
            off = 0
            while off + 16 <= len(data):
                ln, ty, _fl, _seq, _pid = struct.unpack_from("IHHII", data, off)
                if ln < 16:
                    done = True
                    break
                if ty == _NLMSG_DONE:
                    done = True
                    break
                if ty == _NLMSG_ERROR:
                    raise OSError("netlink error")
                _fam, _p1, _p2, idx, handle, parent, _info = struct.unpack_from("BBHiIII", data, off + 16)
                if idx == ifindex:
                    a = _nl_attrs(data, off + 36, off + ln)
                    q = {"kind": a.get(_TCA_KIND, b"").rstrip(b"\0").decode(), "handle": f"{handle >> 16:x}:",
                         "root": parent == 0xFFFFFFFF}
                    if q["kind"] == "cake" and _TCA_OPTIONS in a:
                        o = _nl_attrs(a[_TCA_OPTIONS])
                        if _TCA_CAKE_BASE_RATE64 in o:
                            q["options"] = {"bandwidth": _nl_int(o[_TCA_CAKE_BASE_RATE64])}
                    st = _nl_attrs(a.get(_TCA_STATS2, b""))
                    if _TCA_STATS_BASIC in st:
                        q["bytes"], q["packets"] = struct.unpack_from("QI", st[_TCA_STATS_BASIC])
                    if _TCA_STATS_QUEUE in st:
                        q["qlen"], q["backlog"], q["drops"], q["requeues"], q["overlimits"] = \
                            struct.unpack_from("IIIII", st[_TCA_STATS_QUEUE])
                    if q["kind"] == "fq_codel" and len(st.get(_TCA_STATS_APP, b"")) >= 32 and _nl_int(st[_TCA_STATS_APP][:4]) == 0:
                        # struct tc_fq_codel_xstats: type, then the qdisc counters (ecn_mark is the 3rd, ce_mark the 7th)
                        x = struct.unpack_from("8I", st[_TCA_STATS_APP])
                        q["ecn_mark"] = x[3] + x[7]
                    if q["kind"] == "cake" and _TCA_STATS_APP in st:
                        x = _nl_attrs(st[_TCA_STATS_APP])
                        tins = _nl_attrs(x.get(_TCA_CAKE_STATS_TIN_STATS, b""))
                        q["tins"] = [{name: _nl_int(t[k]) for k, name in _CAKE_TIN.items() if k in t}
                                     for _n, t in sorted((n, _nl_attrs(v)) for n, v in tins.items())]
                    out.append(q)
                off += (ln + 3) & ~3
        return out
    finally:
        s.close()


def class_stats_netlink(dev: str) -> list[dict]:
    """`tc -j -s class show dev DEV` (handle and the basic and queue counters) read over netlink (RTM_GETTCLASS).
    The HTB backend reads these every tick; spawning tc for it was about a fifth of the engine's CPU under load."""
    import socket
    import struct
    ifindex = socket.if_nametoindex(dev)
    s = socket.socket(socket.AF_NETLINK, socket.SOCK_RAW, 0)   # NETLINK_ROUTE
    try:
        s.settimeout(1.0)
        tcm = struct.pack("BBHiIII", 0, 0, 0, ifindex, 0, 0, 0)
        s.send(struct.pack("IHHII", 16 + len(tcm), _RTM_GETTCLASS, _NLM_F_REQUEST | _NLM_F_DUMP, 1, 0) + tcm)
        out, done = [], False
        while not done:
            data = s.recv(1 << 16)
            off = 0
            while off + 16 <= len(data):
                ln, ty, _fl, _seq, _pid = struct.unpack_from("IHHII", data, off)
                if ln < 16 or ty == _NLMSG_DONE:
                    done = True
                    break
                if ty == _NLMSG_ERROR:
                    raise OSError("netlink error")
                _fam, _p1, _p2, idx, handle, parent, _info = struct.unpack_from("BBHiIII", data, off + 16)
                if idx == ifindex:
                    a = _nl_attrs(data, off + 36, off + ln)
                    st = _nl_attrs(a.get(_TCA_STATS2, b""))
                    c = {"class": a.get(_TCA_KIND, b"").rstrip(b"\0").decode(), "handle": f"{handle >> 16:x}:{handle & 0xFFFF:x}",
                         "parent": f"{parent >> 16:x}:{parent & 0xFFFF:x}", "stats": {}}
                    if _TCA_STATS_BASIC in st:
                        c["stats"]["bytes"], c["stats"]["packets"] = struct.unpack_from("QI", st[_TCA_STATS_BASIC])
                    if _TCA_STATS_QUEUE in st:
                        q = struct.unpack_from("IIIII", st[_TCA_STATS_QUEUE])
                        c["stats"].update(qlen=q[0], backlog=q[1], drops=q[2], requeues=q[3], overlimits=q[4])
                    if c["class"] == "htb" and _TCA_OPTIONS in a:         # rate and ceil in bytes/s, as tc -j
                        o = _nl_attrs(a[_TCA_OPTIONS])
                        if _TCA_HTB_PARMS in o and len(o[_TCA_HTB_PARMS]) >= 24:
                            c["rate"] = struct.unpack_from("I", o[_TCA_HTB_PARMS], 8)[0]
                            c["ceil"] = struct.unpack_from("I", o[_TCA_HTB_PARMS], 20)[0]
                        if _TCA_HTB_RATE64 in o:
                            c["rate"] = _nl_int(o[_TCA_HTB_RATE64])
                        if _TCA_HTB_CEIL64 in o:
                            c["ceil"] = _nl_int(o[_TCA_HTB_CEIL64])
                    out.append(c)
                off += (ln + 3) & ~3
        return out
    finally:
        s.close()


_UNIT = {"": 1, "k": 1e3, "m": 1e6, "g": 1e9, "t": 1e12}


def _bits(v: str) -> float:
    """'90Mbit', '4500Kbit', '800bit' -> bits per second."""
    m = re.match(r"([\d.]+)([kmgt]?)bit", v.strip().lower())
    return float(m.group(1)) * _UNIT[m.group(2)] if m else 0.0


def _bytes(v: str) -> int:
    """'1514b', '12Kb', '3Mb' -> bytes (tc's backlog sizes use powers of 1024)."""
    m = re.match(r"(\d+)([kmg]?)b", v.strip().lower())
    return int(m.group(1)) * {"": 1, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3}[m.group(2)] if m else 0


def htb_classes_text(text: str) -> list[dict]:
    """Parse `tc [-s] class show` text for HTB into the shape `tc -j` gives (rate in bytes/s)."""
    out = []
    for block in re.split(r"\n(?=class )", text.strip()):
        m = re.match(r"class htb (\S+) .*?\brate (\S+)", block)
        if not m:
            continue
        c = {"handle": m.group(1), "rate": _bits(m.group(2)) / 8}
        sm = re.search(r"Sent (\d+) bytes (\d+) pkt \(dropped (\d+)", block)
        bm = re.search(r"backlog (\S+) (\d+)p", block)
        if sm:
            c["stats"] = {"bytes": int(sm.group(1)), "packets": int(sm.group(2)), "drops": int(sm.group(3)),
                          "backlog": _bytes(bm.group(1)) if bm else 0, "qlen": int(bm.group(2)) if bm else 0}
        out.append(c)
    return out


def _kbit(x: float) -> str:
    return f"{max(8, int(x))}kbit"


class Backend:
    name = "base"
    counts_drops = False           # does the shaper itself count what its queues throw away of a download?

    def __init__(self, lan: str, wan: str, cfg: dict):
        self.lan, self.wan, self.cfg = lan, wan, cfg
        self.devs = {"down": lan, "up": wan}

    def setup(self, rates: dict) -> None: ...
    def apply(self, plan: dict) -> None: ...
    def stats(self) -> dict: ...

    def teardown(self) -> None:
        for dev in self.devs.values():
            run(["tc", "qdisc", "del", "dev", dev, "root"], check=False)

    def move_up(self, dev: str) -> str:
        """The internet now goes out through `dev` (a failover to the backup line, or back): the upload shaper
        leaves the old device; the caller sets it up again on the new one. Returns the old device."""
        old = self.devs["up"]
        run(["tc", "qdisc", "del", "dev", old, "root"], check=False)
        self.wan = self.devs["up"] = dev
        if hasattr(self, "kinds"):
            self.kinds["up"] = "cake"            # the backup line has one queue: plain CAKE
        if hasattr(self, "_leaf_limits"):
            self._leaf_limits.pop("up", None)
        return old

    def priority(self, tin: int) -> str: ...

    def probe_priority(self) -> str:
        """Where the router's own delay probes go: by default the top tin."""
        return self.priority(TIN_INTENT)

    def verify(self, plan: dict) -> bool:
        return True

    def l4s_mode(self) -> str:
        return "off"

    def has_l4s_class(self) -> bool:
        return False

    def leaves(self) -> str:
        return ""


def bridge_ports(dev: str, root: str = "/sys/class/net") -> list[str]:
    try:
        return sorted(os.listdir(f"{root}/{dev}/brif"))
    except OSError:
        return []


def lower_device(dev: str, root: str = "/sys/class/net") -> str | None:
    """The card underneath a VLAN or PPPoE interface."""
    try:
        return next((x[6:] for x in sorted(os.listdir(f"{root}/{dev}")) if x.startswith("lower_")), None)
    except OSError:
        return None


def can_queue(kind: str) -> bool:
    """Does this kernel have that queue, with these options? Tried on the loopback interface: the live ones keep theirs
    (an engine that starts again finds the queues of the last one, or the watchdog's, and they are still in use)."""
    subprocess.run(["tc", "qdisc", "del", "dev", "lo", "root"], capture_output=True)
    r = subprocess.run(["tc", "qdisc", "replace", "dev", "lo", "root", "handle", "1:"] + kind.split(), capture_output=True, text=True)
    subprocess.run(["tc", "qdisc", "del", "dev", "lo", "root"], capture_output=True)
    return r.returncode == 0


class HtbBackend(Backend):
    name = "htb"

    L4S_OPTS = "ce_threshold 1ms ce_threshold_selector 0x1/0x3"
    HOST_FAIR = (TIN_STREAM, TIN_BE, TIN_BULK)      # classes where one device could crowd out another
    def __init__(self, lan, wan, cfg, leaf: str | None = None):
        super().__init__(lan, wan, cfg)
        e = cfg["enforce"]
        self.leaf = leaf or ("fq_codel" if can_queue("fq_codel") else "bfifo")
        self.host_leaf = bool(leaf is None and e.get("host_fair", True) and can_queue("cake unlimited besteffort dual-dsthost"))
        want_l4s = e.get("l4s", True)
        self.l4s = bool(want_l4s and self.leaf == "fq_codel" and can_queue("fq_codel " + self.L4S_OPTS))
        self.dualpi2 = bool(want_l4s and e.get("dualpi2", False) and can_queue("dualpi2"))
        self._leaf_limits: dict = {}
        self._aqm_ms: dict = {"down": {}, "up": {}}   # the queue target in use, per class
        self._served: dict = {"down": {}, "up": {}}   # what each class got lately (kbit/s, over ten looks)
        self._most: dict = {}                 # how many packets of calls may wait, per direction ...
        self._slow: dict = {}                 # ... and the line's speed it goes by (kbit/s)
        self._merge: dict = {}
        self.counters = QueueCounters()

    def l4s_mode(self) -> str:
        if self.dualpi2:
            return "dualpi2 in the L4S class" + (", fq_codel ECT(1) marking for calls" if self.l4s else "")
        return "fq_codel ECT(1) marking at 1 ms" if self.l4s else "off (kernel lacks fq_codel ce_threshold_selector)"

    def has_l4s_class(self) -> bool:
        return self.l4s or self.dualpi2

    def leaves(self) -> str:
        """What the classes queue with, in words (console, evidence)."""
        return ("cake (per device, then per connection)" if self.host_leaf else self.leaf) + \
               f" for streaming, web and downloads; {self.leaf}{' with L4S marking' if self.l4s else ''} for the rest"

    def priority(self, tin: int) -> str:
        return f"1:{HTB_CLASSID[tin]}"

    # The router's delay probes get their own root-level class, outside the shaped parent 1:1, so they measure the
    # line's queue and not ours: under a low shaped rate even the top tin waits behind the packet being sent, and
    # an estimator that sees its own queue keeps cutting (found on the 4G backup link). Probes are a few kbit/s.
    PROBE_CLASSID = 99

    def probe_priority(self) -> str:
        return f"1:{self.PROBE_CLASSID}"

    @staticmethod
    def _burst(rate_kbit: float) -> int:
        """2 ms of data at the line rate (fewer timer wake-ups), but only two packets on a slow line: 15 kB there
        would sit in the 4G modem as 60 ms of queue."""
        return max(3028, int(rate_kbit * 1000 / 8 * 0.002))

    # Without fq_codel the leaves are byte FIFOs. To keep their *queueing time* bounded (a poor
    # man's CoDel) each FIFO is re-sized every policy tick to `target` ms at the rate the class is
    # actually being served (max of measured throughput and its guarantee). See tune_leaves().
    LEAF_TARGET_MS = {TIN_INTENT: 10, TIN_VOICE: 10, TIN_VIDEO: 25, TIN_STREAM: 25, TIN_BE: 20, TIN_L4S: 10, TIN_BULK: 25}
    LEAF_MIN, LEAF_MAX = 3 * 1514, 1_000_000

    def _leaf_limit(self, tin: int, service_kbit: float) -> int:
        lim = int(service_kbit * 1000 / 8 * self.LEAF_TARGET_MS[tin] / 1000)
        return max(self.LEAF_MIN, min(self.LEAF_MAX, lim))

    AQM_MOST_MS = 60.0

    @classmethod
    def aqm_target_ms(cls, total_kbit: float, conns: int = 0, served_kbit: float = 0.0) -> float:
        """CoDel's 5 ms target, stretched to what a packet cannot help waiting, or it would drop from almost empty queues:
        on a slow line one and a half packets' sending time, and in a class that many connections share four packets of each
        of them (with fewer on the way a sender cannot tell a loss from the answers that follow it and waits for its timer;
        CAKE keeps two where it knows its own rate, but under a class tree it does not know it). A file-sharing program with
        24 connections at 36 Mbit/s needs 32 ms; at 5 ms it lost every fifth packet, after they had used the line."""
        ms = 1.5 * 1514 * 8 / max(64.0, total_kbit)
        if conns and served_kbit:
            ms = max(ms, min(cls.AQM_MOST_MS, 4 * conns * 1514 * 8 / max(64.0, served_kbit)))
        return max(5.0, round(ms, 1))

    # A camera or a game sends on when less goes out than it makes, and CoDel answers such a sender far too slowly: on a line that had
    # fallen to 1 Mbit/s the pictures of a call waited five seconds. What waited longer than this is of no use to anybody.
    LIVE = (TIN_VOICE, TIN_VIDEO)
    LIVE_MS, LIVE_LEAST = 200.0, 30        # (never fewer packets: a picture comes in one go)

    @classmethod
    def live_packets(cls, total_kbit: float) -> int:
        return max(cls.LIVE_LEAST, round(total_kbit * cls.LIVE_MS / (1514 * 8)))

    def _leaf_cmd(self, d: str, tin: int, rate_kbit: float, total_kbit: float, verb: str = "replace", ms: float | None = None,
                  most: int | None = None) -> str:
        cid, ms = HTB_CLASSID[tin], ms or self.aqm_target_ms(total_kbit)
        at = f"qdisc {verb} dev {self.devs[d]} parent 1:{cid} handle {cid}:"
        if self.dualpi2 and tin == TIN_L4S:
            return f"{at} dualpi2"
        if self.host_leaf and tin in self.HOST_FAIR:
            nat = " nat" if self.cfg["enforce"].get("nat") else ""
            iso = "dual-dsthost" if d == "down" else "dual-srchost ack-filter"
            return f"{at} cake unlimited besteffort {iso}{nat} rtt {ms * 20:.0f}ms"
        if self.leaf == "fq_codel":
            limit = f"limit {most or self.live_packets(total_kbit)} " if tin in self.LIVE else ""
            return f"{at} fq_codel {limit}target {ms}ms interval {ms * 20:.0f}ms" + (f" {self.L4S_OPTS}" if self.l4s else "")
        return f"{at} bfifo limit {self._leaf_limit(tin, rate_kbit)}"

    def tune_leaves(self, d: str, served_kbit: dict, guarantee: dict, batch: list | None = None, conns: dict | None = None) -> int:
        """Once a second: the queues follow what each class gets and how many connections share it (`conns`)."""
        if self.leaf != "bfifo":
            return self._tune_aqm(d, guarantee, batch, served_kbit, conns or {})
        dev = self.devs[d]
        cur = self._leaf_limits.setdefault(d, {})
        cmds = []
        for tin in TINS:
            if (self.dualpi2 and tin == TIN_L4S) or (self.host_leaf and tin in self.HOST_FAIR):
                continue
            svc = max(served_kbit.get(TIN_NAMES[tin], 0.0), guarantee.get(tin, 0.0))
            want = self._leaf_limit(tin, svc)
            have = cur.get(tin)
            if have is None or abs(want - have) / have > 0.3:
                cmds.append(f"qdisc change dev {dev} parent 1:{HTB_CLASSID[tin]} handle {HTB_CLASSID[tin]}: "
                            f"bfifo limit {want}")
                cur[tin] = want
        if batch is not None:                  # the caller runs both directions in one tc process
            batch += cmds
        elif cmds:
            run(["tc", "-batch", "-"], "\n".join(cmds) + "\n", check=False)
        return len(cmds)

    def _tune_aqm(self, d: str, guarantee: dict, batch: list | None, served: dict, conns: dict) -> int:
        """The AQM target follows the line (a failover or a deep cut makes it slow) and the crowd in the class, and so does the room
        for calls (slowly down: half a second at a low rate, to empty a queue at the line, is no slow line)."""
        total, set_up, cmds = sum(guarantee.values()), self._aqm_ms.setdefault(d, {}), []
        slow = self._slow[d] = max(total, 0.8 * self._slow.get(d, total))
        most, had = self.live_packets(slow), self._most.setdefault(d, self.live_packets(total))
        room = self.leaf == "fq_codel" and abs(most - had) > 0.25 * had
        if room:
            self._most[d] = most
        for t in TINS:
            name = TIN_NAMES[t]
            got, avg = served.get(name, 0.0), self._served[d].get(t)
            avg = self._served[d][t] = got if avg is None else avg + 0.1 * (got - avg)
            ms = self.aqm_target_ms(total, conns.get(name, 0) if t in self.HOST_FAIR else 0, max(avg, guarantee.get(t, 0.0)))
            have = set_up.get(t, 5.0)
            if abs(ms - have) > 0.25 * have or room and t in self.LIVE:
                set_up[t] = ms
                cmds.append(self._leaf_cmd(d, t, 0, total, "change", ms, self._most[d]))
        if batch is not None:
            batch += cmds
        else:
            self.run_batch(cmds)
        return len(cmds)

    @staticmethod
    def run_batch(cmds: list[str]) -> None:
        if cmds:
            run(["tc", "-batch", "-"], "\n".join(cmds) + "\n", check=False)

    def _class_cmds(self, verb: str, dev: str, total: float, plan_d: dict) -> list[str]:
        g, order, turns, most = plan_d["guarantee"], plan_d.get("order") or HTB_PRIO, plan_d.get("turns") or {}, plan_d.get("most") or {}
        b = self._burst(total)
        cmds = [f"class {verb} dev {dev} parent 1: classid 1:1 htb rate {_kbit(total)} ceil {_kbit(total)} "
                f"burst {b} cburst {b} quantum 3028"]
        for tin in TINS:
            # a page is a short burst after a pause: the browsing class may save up 50 ms of the whole line, so that a
            # page comes at line speed even while downloads run (calls are ahead of it in any case)
            save = max(b, min(400_000, int(total * 1000 / 8 * 0.05))) if tin == TIN_BE else b
            cmds.append(f"class {verb} dev {dev} parent 1:1 classid 1:{HTB_CLASSID[tin]} htb rate {_kbit(g[tin])} "
                        f"ceil {_kbit(min(total, max(g[tin], most.get(tin, total))))} prio {order[tin]} burst {save} cburst {b} "
                        f"quantum {3028 * turns.get(tin, 1)}")
        return cmds

    # Network cards hand over packets that arrived back to back as one large one (GRO, up to 64 kB): good for the
    # processor, but on a 20 Mbit/s upload such a parcel takes 26 ms to send, and a call waits behind it. The parcels
    # are limited to `gro_ms` of the line's time where the traffic comes in (CAKE cuts them up itself, fq_codel does not).
    MERGE_MAX = 65536

    def _limit_merging(self, rates: dict | None) -> None:
        ms = float(self.cfg["enforce"].get("gro_ms", 2.0))
        if ms <= 0 or (rates is None and not self._merge):
            return
        way_in = {"down": [self.wan, lower_device(self.wan)], "up": bridge_ports(self.lan) or [self.lan]}
        for d, devs in way_in.items():
            n = self.MERGE_MAX if rates is None else int(min(self.MERGE_MAX, max(3028, rates[d] / 8 * ms)))
            have = self._merge.get(d, self.MERGE_MAX)
            if n == have or (rates is not None and abs(n - have) < 0.25 * have):
                continue
            self._merge[d] = n
            for dev in filter(None, devs):
                run(["ip", "link", "set", "dev", dev, "gro_max_size", str(n), "gro_ipv4_max_size", str(n)], check=False)

    def teardown(self) -> None:
        super().teardown()
        self._limit_merging(None)

    def setup(self, plan: dict) -> None:
        cmds = []
        self._limit_merging({d: plan[d]["rate"] for d in self.devs})
        for d, dev in self.devs.items():
            run(["tc", "qdisc", "del", "dev", dev, "root"], check=False)
            total = plan[d]["rate"]
            # replace, not add: if the watchdog put its safe HTB back between the delete above and this batch (an engine
            # restarting while the watchdog trips), "add" fails with "Exclusivity flag on" and the engine would not start
            cmds.append(f"qdisc replace dev {dev} root handle 1: htb default {HTB_CLASSID[TIN_BE]} r2q 10")
            cmds += self._class_cmds("replace", dev, total, plan[d])
            cmds.append(f"class replace dev {dev} parent 1: classid 1:{self.PROBE_CLASSID} htb rate 256kbit "
                        f"ceil 10000000kbit prio 0 quantum 1514")
            for tin in TINS:
                cmds.append(self._leaf_cmd(d, tin, plan[d]["guarantee"][tin], total))
            self._aqm_ms[d] = {t: self.aqm_target_ms(total) for t in TINS}
            self._most[d], self._slow[d] = self.live_packets(total), total
        run(["tc", "-batch", "-"], "\n".join(cmds) + "\n")
        self._leaf_limits = {d: {t: self._leaf_limit(t, plan[d]["guarantee"][t]) for t in TINS} for d in self.devs}

    def apply(self, plan: dict) -> None:
        cmds = []
        for d, dev in self.devs.items():
            cmds += self._class_cmds("change", dev, plan[d]["rate"], plan[d])
        run(["tc", "-batch", "-"], "\n".join(cmds) + "\n")
        self._limit_merging({d: plan[d]["rate"] for d in self.devs})

    @staticmethod
    def classes(dev: str, stats: bool = False) -> list[dict]:
        """HTB classes of dev over netlink; else from `tc -j`, or tc's text output where its JSON is unusable."""
        try:
            return class_stats_netlink(dev)
        except (OSError, ValueError, struct_error):
            pass
        s = ["-s"] if stats else []
        try:
            return tc_json(["tc", "-j"] + s + ["class", "show", "dev", dev])
        except TcError:
            return htb_classes_text(run(["tc"] + s + ["class", "show", "dev", dev]))

    def verify(self, plan: dict) -> bool:
        for d, dev in self.devs.items():
            js = self.classes(dev)
            root = [c for c in js if c.get("handle") == "1:1"]
            if not root:
                return False
            want = plan[d]["rate"] * 1000 / 8
            got = float(root[0].get("rate", 0))
            if want > 0 and abs(got - want) / want > 0.05:
                self.verify_detail = f"{dev} 1:1 rate {got * 8 / 1000:.0f} kbit/s, wanted {want * 8 / 1000:.0f}"
                return False
        return True

    MAJORS = {int(str(c), 16): TIN_NAMES[t] for t, c in HTB_CLASSID.items()}       # the queue of class 1:40 is "40:"

    def stats(self) -> dict:
        """One question for both directions. What a class sent is what its queue sent, so the queues say it all."""
        try:
            got = self.counters.read(tuple(self.devs.values()), self.MAJORS)
        except (OSError, KeyError, ValueError, struct_error):
            return self.stats_slowly()
        out = {}
        for d, dev in self.devs.items():
            per = {self.MAJORS[m]: r for m, r in got[dev].items()}
            out[d] = {"total": {k: sum(r[k] for r in per.values()) for k in ("bytes", "packets", "drops", "backlog", "qlen")} if per else None, "tins": per}
        return out

    def stats_slowly(self) -> dict:
        """The classes and the queues asked one device at a time, with tc as the last resort."""
        out = {}
        for d, dev in self.devs.items():
            try:
                js = self.classes(dev, stats=True)      # netlink first, tc as the fallback
            except (TcError, ValueError):
                js = []
            try:
                leaf = {q["handle"]: q for q in qdisc_stats_netlink(dev)}    # drops, marks and delays happen in the leaves
            except (OSError, ValueError, struct_error):
                leaf = {}
            per = {}
            total = None
            for c in js:
                h = c.get("handle", "")
                st = c.get("stats", {})
                rec = {"bytes": st.get("bytes", 0), "packets": st.get("packets", 0), "drops": st.get("drops", 0),
                       "backlog": st.get("backlog", 0), "qlen": st.get("qlen", 0)}
                q = leaf.get(h.split(":")[-1] + ":")
                if q and h != "1:1":
                    rec["drops"] = max(rec["drops"], q.get("drops", 0))
                    if q.get("tins"):
                        x = q["tins"][0]
                        rec.update(avg_delay_us=x.get("avg_delay_us") or 0, peak_delay_us=x.get("peak_delay_us") or 0,
                                   ecn_mark=x.get("ecn_mark", 0))
                    elif "ecn_mark" in q:
                        rec["ecn_mark"] = q["ecn_mark"]
                if h == "1:1":
                    total = rec
                for tin, cid in HTB_CLASSID.items():
                    if h == f"1:{cid}":
                        per[TIN_NAMES[tin]] = rec
            out[d] = {"total": total, "tins": per}
        return out


class CakeBackend(Backend):
    name = "cake"
    counts_drops = True

    def __init__(self, lan, wan, cfg, kinds: dict | None = None):
        super().__init__(lan, wan, cfg)
        self.kinds = kinds or {"down": "cake", "up": "cake"}     # per direction: cake | cake_mq
        self._netlink = True                                      # read counters in-process (qdisc_stats_netlink)

    def priority(self, tin: int) -> str:
        return f"1:{CAKE_MINOR[tin]}"

    def leaves(self) -> str:
        return "cake diffserv4, fair per device, then per connection"

    def l4s_mode(self) -> str:
        return "classic marking (CAKE has no L4S mode); ECT(1) flows are still detected"

    def _qdisc(self, verb: str, d: str, rate: float) -> list[str]:
        dev = self.devs[d]
        kind = self.kinds.get(d, "cake")
        iso = "dual-dsthost" if d == "down" else "dual-srchost"
        nat = " nat" if self.cfg["enforce"].get("nat") else ""
        ack = " ack-filter" if d == "up" else " ingress"      # (ingress: what is dropped has used the line and counts)
        if verb == "change":
            return ["tc", "qdisc", "change", "dev", dev, "root", kind, "bandwidth", _kbit(rate)]
        return ["tc", "qdisc", "replace", "dev", dev, "root", "handle", "1:", kind, "bandwidth", _kbit(rate),
                "diffserv4", iso] + nat.split() + ack.split()

    def setup(self, plan: dict) -> None:
        for d, dev in self.devs.items():
            # (the kernel replaces a root queue only by one of its own kind)
            if any(q.get("root") and q.get("kind") != self.kinds.get(d, "cake") for q in tc_json(["tc", "-j", "qdisc", "show", "dev", dev])):
                run(["tc", "qdisc", "del", "dev", dev, "root"], check=False)
            run(self._qdisc("replace", d, plan[d]["rate"]))

    def apply(self, plan: dict) -> None:
        # one tc process for both directions (a fork+exec is milliseconds on a router CPU busy with packets)
        cmds = [" ".join(self._qdisc("change", d, plan[d]["rate"])[1:]) for d in self.devs]
        run(["tc", "-batch", "-"], "\n".join(cmds) + "\n")

    def verify(self, plan: dict) -> bool:
        for d, dev in self.devs.items():
            js = None
            if self._netlink and self.kinds.get(d, "cake") == "cake":
                try:
                    js = qdisc_stats_netlink(dev)
                except (OSError, ValueError, struct_error):
                    js = None
            if js is None:
                js = tc_json(["tc", "-j", "qdisc", "show", "dev", dev])
            kind = self.kinds.get(d, "cake")
            root = [q for q in js if q.get("kind") == kind and q.get("root", True)] or [q for q in js if q.get("kind") == kind]
            if not root:
                return False
            got = float(root[0].get("options", {}).get("bandwidth", 0))
            want = plan[d]["rate"] * 1000 / 8
            if want > 0 and abs(got - want) / want > 0.05:
                return False
        return True

    def stats(self) -> dict:
        names = ["bulk", "besteffort", "video", "voice"]
        out = {}
        for d, dev in self.devs.items():
            js = None
            if self._netlink:
                try:
                    js = qdisc_stats_netlink(dev)
                except (OSError, ValueError, struct_error):
                    self._netlink = False          # e.g. no NETLINK_ROUTE access: use tc from now on
            if js is None:
                try:
                    js = tc_json(["tc", "-j", "-s", "qdisc", "show", "dev", dev])
                except (TcError, ValueError):
                    js = []
            # cake: one qdisc; cake_mq: one cake per hardware queue under it, summed here
            qs = [x for x in js if x.get("kind") == "cake" and x.get("tins")]
            per, total = {}, None
            if qs:
                total = {k: sum(q.get(k, 0) or 0 for q in qs) for k in ("bytes", "packets", "drops", "backlog", "qlen")}
                for i, name in enumerate(names):
                    ts = [q["tins"][i] for q in qs if len(q.get("tins", [])) > i]
                    if not ts:
                        continue
                    pk = sum(t.get("sent_packets", 0) for t in ts)
                    per[name] = {"bytes": sum(t.get("sent_bytes", 0) for t in ts), "packets": pk,
                                 "drops": sum(t.get("drops", 0) for t in ts),
                                 "backlog": sum(t.get("backlog_bytes", 0) for t in ts), "qlen": 0,
                                 "avg_delay_us": max((t.get("avg_delay_us") or 0) for t in ts),
                                 "peak_delay_us": max((t.get("peak_delay_us") or 0) for t in ts),
                                 "ecn_mark": sum(t.get("ecn_mark", 0) for t in ts)}
            out[d] = {"total": total, "tins": per}
        return out


class FlowMarker:
    """nftables verdict maps: 5-tuple -> mark -> skb->priority (+ DSCP)."""

    OFFLOAD_MODES = ("off", "software-bulk", "hardware-bulk")

    ACCESS = """  set paused4 { type ipv4_addr ; flags timeout ; }
  set paused6 { type ipv6_addr ; flags timeout ; }
  chain iq_access { type filter hook forward priority filter ; policy accept ; }
"""
    # looked at for every packet, so they are there only while somebody is paused
    BLOCK = ("ip saddr @paused4 drop", "ip daddr @paused4 drop", "ip6 saddr @paused6 drop", "ip6 daddr @paused6 drop")

    def __init__(self, backend: Backend, cfg: dict, lan_subnets: list[str]):
        self.backend = backend
        self.table = cfg["enforce"]["nft_table"]
        # Flow offload for BULK flows only (research): offloaded packets skip netfilter, so their class must
        # be set before it, in the kernel flow engine (capture backend "ebpf"). Software offload still passes
        # the egress qdisc (shaping stays); hardware offload skips it and is only safe where the hardware
        # itself caps the rate (MediaTek QDMA queues), which this code does not configure.
        self.offload = cfg["enforce"].get("flow_offload", "off")
        if self.offload not in self.OFFLOAD_MODES:
            self.offload = "off"
        self.offload_ok = False
        self.mark_dscp = cfg["enforce"]["mark_dscp"]
        self.timeout = int(cfg["enforce"]["flow_timeout_s"])
        self.current: dict[tuple, int] = {}
        self.lock = threading.Lock()
        self.lan_subnets = lan_subnets
        self.kernel = None            # HelperCapture in kernel-engine mode: verdicts are applied in tc as well
        self.quiet = False            # a no-QoS test window: no marks, but a paused device stays paused
        self.paused: dict[str, float | None] = {}        # address: until when (None: until somebody lets it on again)

    def setup(self, marks: bool = True) -> None:
        run(["nft", "delete", "table", "inet", self.table], check=False)
        self.quiet = not marks
        self.paused.clear()
        if self.quiet:
            run(["nft", "-f", "-"], f"table inet {self.table} {{\n{self.ACCESS}}}\n")
            self.current.clear()
            if self.kernel:
                self.kernel.clear_verdicts()
            return
        # Every forwarded packet goes through here, so there is one look-up per question and no list of comparisons:
        # by IP version, by connection (what the engine decided), by class. Some 700 instructions a packet instead of 2,100
        # (counted: systemsim/openwrt-one/instructions.py). The queue is chosen here too: nothing after this hook changes it.
        lanes = []
        for ip, fam in (("ip", 4), ("ip6", 6)):
            for tin in TINS:
                dscp = f"{ip} dscp set {DSCP[tin]} " if self.mark_dscp else ""
                lanes.append(f"  chain iq{fam}_{TIN_NAMES[tin]} {{ {dscp}meta priority set {self.backend.priority(tin)} ; }}")
        to_lane = lambda fam: ", ".join(f"0x{MARK_BASE + t:x} : goto iq{fam}_{TIN_NAMES[t]}" for t in TINS)                   # noqa: E731
        top = self.backend.probe_priority()
        offload = ""
        if self.offload != "off" and self.offload_ok:
            flags = " flags offload ;" if self.offload == "hardware-bulk" else ""
            offload = f"""
  flowtable iqft {{ hook ingress priority 0 ; devices = {{ {self.backend.lan}, {self.backend.wan} }} ;{flags} }}
  chain iq_offload {{
    type filter hook forward priority filter + 1 ; policy accept ;
    meta mark 0x{MARK_BASE + TIN_BULK:x} meta l4proto {{ tcp, udp }} flow add @iqft
  }}"""
        # a flow whose sender speaks L4S has its own lane from its first packet on, before the engine has seen it
        l4s = (lambda ip, fam: f"\n    {ip} ecn ect1 meta mark set 0x{MARK_BASE + TIN_L4S:x} goto iq{fam}_{TIN_NAMES[TIN_L4S]}") \
            if self.backend.has_l4s_class() else (lambda ip, fam: "")
        ruleset = f"""
table inet {self.table} {{
  map cls4 {{ type ipv4_addr . ipv4_addr . inet_proto . inet_service . inet_service : mark ; flags timeout ; }}
  map cls6 {{ type ipv6_addr . ipv6_addr . inet_proto . inet_service . inet_service : mark ; flags timeout ; }}
{chr(10).join(lanes)}
  chain iq4 {{
    meta mark set ip saddr . ip daddr . meta l4proto . th sport . th dport map @cls4
    meta mark vmap {{ {to_lane(4)} }}{l4s("ip", 4)}
  }}
  chain iq6 {{
    meta mark set ip6 saddr . ip6 daddr . meta l4proto . th sport . th dport map @cls6
    meta mark vmap {{ {to_lane(6)} }}{l4s("ip6", 6)}
  }}
  chain iq_forward {{
    type filter hook forward priority mangle ; policy accept ;
    meta nfproto vmap {{ ipv4 : goto iq4, ipv6 : goto iq6 }}
  }}
{self.ACCESS}  chain iq_output {{
    type filter hook output priority mangle ; policy accept ;
    meta l4proto {{ icmp, ipv6-icmp }} meta priority set {top}
    meta mark 0x{OWN_MARK:x} meta priority set {top}
  }}{offload}
}}
"""
        run(["nft", "-f", "-"], ruleset)
        self.current.clear()
        self.attach_kernel(self.kernel)

    def attach_kernel(self, helper) -> None:
        """With flow offload, hand the verdicts to the counter inside the kernel too: it sets the marks at LAN ingress,
        before netfilter, which offloaded flows bypass."""
        self.kernel = helper if getattr(helper, "kernel", False) and getattr(helper, "marks", True) else None
        if self.kernel:
            self.kernel.classes({t: self.backend.priority(t) for t in TINS}, DSCP, self.mark_dscp)
            self.kernel.clear_verdicts()
            self.kernel.verdicts(dict(self.current))

    def present(self) -> bool:
        return subprocess.run(["nft", "list", "chain", "inet", self.table, "iq_forward"], capture_output=True).returncode == 0

    def teardown(self) -> None:
        run(["nft", "delete", "table", "inet", self.table], check=False)
        self.current.clear()
        if self.kernel:
            self.kernel.clear_verdicts()

    def pause(self, ip: str, seconds: float | None) -> None:
        """Block a device's internet access (household "pause"); seconds=None means until resumed."""
        st = "paused6" if ":" in ip else "paused4"
        run(["nft", "delete", "element", "inet", self.table, st, "{", ip, "}"], check=False)
        to = f" timeout {max(1, int(seconds))}s" if seconds else ""
        first = not self._still_paused()
        self.paused[ip] = time.monotonic() + seconds if seconds else None
        block = f"flush chain inet {self.table} iq_access\n" + "".join(f"add rule inet {self.table} iq_access {r}\n" for r in self.BLOCK)
        run(["nft", "-f", "-"], f"add element inet {self.table} {st} {{ {ip}{to} }}\n" + (block if first else ""))

    def resume(self, ip: str) -> None:
        st = "paused6" if ":" in ip else "paused4"
        run(["nft", "delete", "element", "inet", self.table, st, "{", ip, "}"], check=False)
        self.paused.pop(ip, None)
        self._nobody_paused()

    def _still_paused(self) -> bool:
        return any(t is None or t > time.monotonic() for t in self.paused.values())

    def _nobody_paused(self) -> None:
        if not self._still_paused():
            self.paused.clear()
            run(["nft", "flush", "chain", "inet", self.table, "iq_access"], check=False)

    @staticmethod
    def _keys(key: tuple) -> tuple[str, tuple, tuple]:
        lan, rem, proto, lp, rp = key
        fam = "cls6" if ":" in lan else "cls4"
        pn = {6: "tcp", 17: "udp"}.get(proto, str(proto))
        return fam, (lan, rem, pn, lp, rp), (rem, lan, pn, rp, lp)

    def sync(self, desired: dict[tuple, int], refresh: bool = False) -> int:
        """Make the nft maps match `desired` {flow_key: tin}. Returns number of commands issued.

        Unchanged elements are skipped unless `refresh` is set, in which case they are
        deleted and re-added in the same atomic batch to renew their timeout."""
        if self.quiet:
            return 0
        cmds = []
        kchg: dict = {}
        with self.lock:
            for key, tin in desired.items():
                if key[2] not in (6, 17):
                    continue
                if self.current.get(key) == tin and not refresh:
                    continue
                if self.current.get(key) != tin:
                    kchg[key] = None if tin == TIN_BE else tin
                fam, a, b = self._keys(key)
                if self.current.get(key) is not None:
                    cmds.append(f"delete element inet {self.table} {fam} {{ {a[0]} . {a[1]} . {a[2]} . {a[3]} . {a[4]}, "
                                f"{b[0]} . {b[1]} . {b[2]} . {b[3]} . {b[4]} }}")
                if tin == TIN_BE:
                    self.current.pop(key, None)   # best effort == unmarked default class
                    continue
                m = MARK_BASE + tin
                cmds.append(f"add element inet {self.table} {fam} {{ {a[0]} . {a[1]} . {a[2]} . {a[3]} . {a[4]} "
                            f"timeout {self.timeout}s : 0x{m:x}, {b[0]} . {b[1]} . {b[2]} . {b[3]} . {b[4]} "
                            f"timeout {self.timeout}s : 0x{m:x} }}")
                self.current[key] = tin
            for key in [k for k in self.current if k not in desired]:
                fam, a, b = self._keys(key)
                cmds.append(f"delete element inet {self.table} {fam} {{ {a[0]} . {a[1]} . {a[2]} . {a[3]} . {a[4]}, "
                            f"{b[0]} . {b[1]} . {b[2]} . {b[3]} . {b[4]} }}")
                self.current.pop(key, None)
                kchg[key] = None
        if self.kernel and kchg:
            self.kernel.verdicts(kchg)
        if not cmds:
            return 0
        r = subprocess.run(["nft", "-f", "-"], input="\n".join(cmds) + "\n", text=True, capture_output=True)
        if r.returncode != 0:
            # an element may have expired underneath us; fall back to one-by-one, ignoring benign errors
            for c in cmds:
                subprocess.run(["nft", "-f", "-"], input=c + "\n", text=True, capture_output=True)
        return len(cmds)

    def refresh(self, desired: dict[tuple, int]) -> None:
        """Renew element timeouts for every flow that is still marked."""
        self.sync(desired, refresh=True)
        if self.paused:                       # (a pause for a time ends by itself; the rules then have no more work)
            self._nobody_paused()


def tx_queues(dev: str) -> int:
    import os
    try:
        return len([q for q in os.listdir(f"/sys/class/net/{dev}/queues") if q.startswith("tx-")])
    except OSError:
        return 1


def choose_backend(cfg: dict, lan: str, wan: str) -> Backend:
    """auto: the class tree where the kernel has fq_codel (every OpenWrt has it), because only the tree honours
    guarantees by need, boosts and the L4S class; CAKE alone shares by its own fixed weights. Else CAKE, else the tree
    with plain FIFOs."""
    want = cfg["enforce"]["backend"]
    if want == "auto":
        tree = HtbBackend(lan, wan, cfg)
        if tree.leaf != "bfifo":
            return tree
    if want in ("cake", "auto"):
        if can_queue("cake"):
            kinds = {}
            for d, dev in (("down", lan), ("up", wan)):
                kinds[d] = "cake"
                if cfg["enforce"].get("cake_mq", True) and tx_queues(dev) > 1:
                    subprocess.run(["tc", "qdisc", "del", "dev", dev, "root"], capture_output=True)
                    t = subprocess.run(["tc", "qdisc", "replace", "dev", dev, "root", "handle", "1:", "cake_mq"],
                                       capture_output=True, text=True)
                    if t.returncode == 0:
                        kinds[d] = "cake_mq"
            return CakeBackend(lan, wan, cfg, kinds)
        if want == "cake":
            raise TcError("CAKE requested but this kernel has no sch_cake")
    return HtbBackend(lan, wan, cfg)


class Enforcer:
    """Transactional wrapper: apply -> verify -> commit, or roll back to last-known-good."""

    def __init__(self, backend: Backend, marker: FlowMarker, emit):
        self.backend = backend
        self.marker = marker
        self.emit = emit
        self.last_good: dict | None = None
        self.applied: dict | None = None
        self.changes: list[float] = []
        self.rollbacks = 0
        self.failures = 0

    def setup(self, plan: dict) -> None:
        self.backend.setup(plan)
        self.marker.setup()
        self.last_good = self.applied = plan
        self.emit("enforce", f"{self.backend.name} shaping active: down {plan['down']['rate'] / 1000:.1f} / "
                             f"up {plan['up']['rate'] / 1000:.1f} Mbit/s", "info")

    def apply(self, plan: dict) -> bool:
        t = time.monotonic()
        try:
            self.backend.apply(plan)
            if not self.backend.verify(plan):
                raise TcError("read-back verification failed: " + getattr(self.backend, "verify_detail", "?"))
        except TcError as e:
            self.failures += 1
            self.rollback(f"apply failed: {e}")
            return False
        self.applied = plan
        self.last_good = plan
        self.changes.append(t)
        self.changes = [x for x in self.changes if t - x < 60]
        return True

    def rollback(self, reason: str) -> None:
        self.rollbacks += 1
        self.emit("rollback", f"rolling back to last-known-good policy ({reason})", "warn")
        if self.last_good is None:
            return
        try:
            try:
                self.backend.apply(self.last_good)          # in-place, no packet loss
            except TcError:
                self.backend.setup(self.last_good)          # rebuild the tree if it was damaged
            self.applied = self.last_good
        except TcError as e:
            self.emit("rollback", f"rollback failed ({e})", "error")
            raise

    def switch_up(self, dev: str, shaping: bool = True, plan: dict | None = None) -> str:
        """Move the upload shaper to the device the internet now goes through. With `shaping` off (a no-QoS
        test window) only the device changes; the window's end sets everything up on the new one. `plan` (the
        same policy at the new line's starting rates) replaces the applied one, so the new line is never shaped
        at the old line's rate, not even for one tick, and a rollback does not put that rate back either."""
        old = self.backend.move_up(dev)
        if plan is not None and self.applied is not None:
            self.applied = self.last_good = plan
        if shaping and self.applied:
            self.backend.setup(self.applied)    # replace: the download tree is rebuilt in place, upload on `dev`
            if getattr(self.marker, "offload_ok", False):
                self.marker.setup()             # the offload flowtable names the WAN device
        self.emit("enforce", f"upload shaping moved from {old} to {dev}", "info")
        return old

    def changes_last_minute(self) -> int:
        t = time.monotonic()
        return sum(1 for x in self.changes if t - x < 60)


def safe_plan(cfg: dict, cap_kbit: dict | None = None) -> dict:
    """The known-safe state: shape at a conservative fraction of nominal, one fair best-effort class,
    every tin keeps its floor. Deterministic and independent of any model; `cap_kbit` (the rates the engine
    last applied, from its heartbeat) only ever lowers it, so a watchdog trip on a 4G backup does not put the
    fibre rate back."""
    f = cfg["policy"]["safe_fraction"]
    plan = {}
    for d, nom in (("down", cfg["link"]["down_mbit"]), ("up", cfg["link"]["up_mbit"])):
        rate = nom * 1000 * f
        if cap_kbit and cap_kbit.get(d):
            rate = max(min(rate, float(cap_kbit[d])), 0.05 * nom * 1000)
        fl = cfg["policy"]["floor_fraction"]
        g = {TIN_INTENT: rate * 0.0001, TIN_L4S: rate * 0.0001, TIN_VOICE: rate * fl["voice"], TIN_VIDEO: rate * fl["video"],
             TIN_STREAM: rate * fl.get("stream", 0.05), TIN_BULK: rate * fl["bulk"]}
        g[TIN_BE] = rate - sum(g.values())
        plan[d] = {"rate": rate, "guarantee": g}
    return plan


def in_subnets(ip: str, nets) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(a in n for n in nets)
