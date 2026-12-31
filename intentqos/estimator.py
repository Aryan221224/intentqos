"""Module 3 -- Link-capacity estimator (latency-driven, per direction).

Idea (re-implemented from the documented design of cake-autorate, GPL-2.0 --
no code copied): the useful capacity of an access link is the highest rate
at which *delay does not rise*. So instead of running speed tests we:

  1. probe a few reflectors with ICMP timestamp requests (type 13), which give
     one-way delay up and down separately (clock offsets cancel because we only
     use the rise above a per-reflector baseline); ICMP echo is the RTT fallback;
  2. keep an unloaded-delay baseline per reflector that falls fast and rises
     only slowly and only while the link is lightly loaded (load-gated);
  3. compare achieved throughput (from the shaper's own counters) with the
     current shaper rate to know whether the direction is loaded;
  4. when a queue stands, read the line's speed from it (how fast it grows, or for
     downloads what still arrives), empty it within about half a second and settle
     just below that speed; when loaded and healthy, look for more, but wait longer
     each time the speed is confirmed; when idle, drift back toward the base rate;
  5. tell a queue from a longer way: a queue shrinks when we hold back, a detour
     does not, and then the normal delay is learned again;
  6. tell the provider's line from the router's own limit: a queue that forms while
     packets fill a processor core says nothing about the line;
  7. on a line that has little to do, tell our own queue from somebody else's: ours lets
     our packets out back to back, and comes back with the next piece of the film. How
     fast they come out is the line's speed (the native helper measures it, in windows of
     80 ms, because a piece of a film is over before two looks of ours are);
  8. on a busy line as well: while downloads come as fast as we let them through, the line
     has not become slower, whatever the delay says, and a small step back is all it takes;
     while a queue stands at the provider, they come exactly as fast as the line is, so its
     speed is read again at every look until the queue is gone; when a full line falls, our
     own queue runs dry at once and one look is enough to see it; delay that is gone from one
     probe to the next was never a queue, because no queue empties faster than time passes: a
     cut for it is taken back; and when less comes than the line has just shown it can bring,
     there is no queue at all, and what delay is left is the way;
  9. remember what each line carried, for when it comes back after a slow hour or a
     failover, and look for more only where somebody would gain by it.

Inputs : reflector probes; what came over the line per direction since the last look, and
         what waits in our own queue; how fast the downloads came at their fastest.
Outputs: shaper rate per direction (kbit/s), state, delay deltas, confidence.
Failure: no probe replies for 2 s => "blind": never increase, cap at base rate,
         emit an event (bounded behaviour). Raw-socket failure => static rate. Nobody
         ever answers on this line, although downloads come => fixed rate as well.
Success: after a 100 -> 20 Mbit/s drop the interactive-class p99 delay returns
         under the threshold within a second or two, with no oscillation.
"""
from __future__ import annotations

import collections
import math
import os
import select
import shutil
import socket
import struct
import subprocess
import threading
import time

SO_TIMESTAMPNS = getattr(socket, "SO_TIMESTAMPNS", 35)


def _median(v) -> float:
    s = sorted(v)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def _csum(b: bytes) -> int:
    if len(b) % 2:
        b += b"\0"
    s = sum(struct.unpack(f"!{len(b) // 2}H", b))
    s = (s >> 16) + (s & 0xFFFF)
    s += s >> 16
    return ~s & 0xFFFF


def _ms_since_midnight_utc(t_wall: float) -> int:
    return int((t_wall % 86400.0) * 1000.0)


def _wrap_ms(d: float) -> float:
    d = d % 86_400_000.0
    if d > 43_200_000.0:
        d -= 86_400_000.0
    return d


class Prober:
    """ICMP prober (timestamp or echo). Produces samples (t, reflector, rtt_ms, up_ms, down_ms).

    IPv6 reflectors (an address with ':') are probed with ICMPv6 echo on their own raw socket: the access link
    is shared by both families, so either sees its queue, and IPv6 keeps the estimator seeing when the IPv4
    path is silent (a CGNAT outage, an IPv6-only or 464XLAT mobile uplink after a 4G failover). ICMPv6 has no
    timestamp message, so IPv6 reflectors give round trips only. Without IPv6 on the router they stay unused.
    """

    def __init__(self, reflectors: list[str], method: str, interval_ms: float):
        self.reflectors = list(reflectors)
        self.method = method
        self.interval = interval_ms / 1000.0
        self.nap = threading.Event()       # ends the wait for the next round early
        self.ident = (id(self) >> 4) & 0xFFFF
        self.seq = 0
        self.pending: dict[int, tuple[str, float, int]] = {}
        self.samples: collections.deque = collections.deque(maxlen=4000)
        self.ts_ok: dict[str, int] = {r: 0 for r in reflectors}
        self.sent: dict[str, int] = {r: 0 for r in reflectors}
        self.recv: dict[str, int] = {r: 0 for r in reflectors}
        self.mode: dict[str, str] = {r: ("icmp6-echo" if ":" in r else method) for r in reflectors}
        self.miss = {r: 3 for r in reflectors}                     # asked for timestamps so often since the last one came ...
        self.ts_t = {r: -1e9 for r in reflectors}                  # ... and when that was
        self.next_ts, self.next_echo = dict.fromkeys(reflectors, 0.0), dict.fromkeys(reflectors, 0.0)
        self.running = False
        self.error = None
        self.error6 = None
        self.lock = threading.Lock()
        self.sock = None
        self.sock6 = None
        self.alarm = threading.Event()     # set when the delay jumps: the engine then does not wait for its next tick
        self.normal: dict = {}             # (reflector, "up"|"down"|"rtt") -> normal delay, from the estimator
        self.surge_ms = 45.0
        self._high = 0

    def _open(self, fam: int, proto: int):
        s = socket.socket(fam, socket.SOCK_RAW, proto)
        try:
            s.setsockopt(socket.SOL_SOCKET, SO_TIMESTAMPNS, 1)
            self.kernel_ts = getattr(self, "kernel_ts", True)
        except OSError:
            self.kernel_ts = False          # some kernels/emulators: fall back to user-space receive time
        s.settimeout(0.5)
        return s

    def start(self) -> bool:
        v4 = [r for r in self.reflectors if ":" not in r]
        v6 = [r for r in self.reflectors if ":" in r]
        if v4:
            try:
                self.sock = self._open(socket.AF_INET, socket.IPPROTO_ICMP)
            except OSError as e:
                self.error = f"raw ICMP socket unavailable: {e}"
        if v6:
            try:
                self.sock6 = self._open(socket.AF_INET6, socket.IPPROTO_ICMPV6)
            except OSError as e:            # no IPv6 on this router: the IPv4 reflectors carry on alone
                self.error6 = f"raw ICMPv6 socket unavailable: {e}"
                if self.sock is None and self.error is None:
                    self.error = self.error6
        if self.sock is None and self.sock6 is None:
            return False
        self.error = None
        self.running = True
        threading.Thread(target=self._tx, name="probe-tx", daemon=True).start()
        if self.sock is not None:
            threading.Thread(target=self._rx, args=(self.sock, False), name="probe-rx", daemon=True).start()
        if self.sock6 is not None:
            threading.Thread(target=self._rx, args=(self.sock6, True), name="probe-rx6", daemon=True).start()
        return True

    def stop(self):
        self.running = False
        self.nap.set()

    def pace(self, seconds: float) -> None:
        """Time between two rounds. A shorter one counts at once, not after the present wait."""
        sooner, self.interval = seconds < self.interval, seconds
        if sooner:
            self.nap.set()

    def expect(self, normal: dict, surge_ms: float) -> None:
        """The normal delay of each reflector, and how far above it an answer has to be to wake the engine."""
        self.normal, self.surge_ms = dict(normal), surge_ms

    def wait(self, seconds: float) -> bool:
        """True as soon as the delay jumps or somebody calls wake(); False after `seconds`."""
        hit = self.alarm.wait(seconds)
        self.alarm.clear()
        return hit

    def wake(self) -> None:
        self.alarm.set()

    ECHO = b"IntentQoS delay probe..."
    ECHO_SUM = sum(struct.unpack("!12H", ECHO))

    def _packet(self, typ: int, seq: int) -> bytes:
        if typ == 128:                      # ICMPv6 echo: the kernel fills in the checksum (RFC 3542)
            return struct.pack("!BBHHH", typ, 0, 0, self.ident, seq) + self.ECHO
        if typ == 13:
            ms = _ms_since_midnight_utc(time.time())
            s, body = (ms >> 16) + (ms & 0xFFFF), struct.pack("!III", ms, 0, 0)
        else:
            s, body = self.ECHO_SUM, self.ECHO
        s += (typ << 8) + self.ident + seq
        s = (s >> 16) + (s & 0xFFFF)
        return struct.pack("!BBHHH", typ, 0, ~(s + (s >> 16)) & 0xFFFF, self.ident, seq) + body

    def _gives(self, r: str, t: float) -> bool:
        """Does it answer with timestamps (now)?"""
        return ":" not in r and self.method != "icmp-echo" and (self.miss[r] < 3 or t - self.ts_t[r] < 0.5)

    def _round(self, t: float) -> float:
        """Not every network lets timestamps through, and the one the router is moved to next may not. Who has given none for half a
        second is asked for an echo as well, and for a timestamp every five seconds. While somebody gives them, the others are asked
        once a second, and one that is alone in it twice as often: a round trip cannot tell which direction is the slow one. (The
        native helper does the same: probe_round.) Returns the time until the next round."""
        apart = sum(bool(self.ts_ok[r] and self._gives(r, t)) for r in self.reflectors)
        for r in self.reflectors:
            v6, ok = ":" in r, self._gives(r, t)
            if not v6 and self.method != "icmp-echo" and (ok or t >= self.next_ts[r]):
                self._send(r, 13)
                self.miss[r] += 1
                if not ok and self.miss[r] >= 13:
                    self.next_ts[r] = t + 5.0
            if not ok and (not apart or t >= self.next_echo[r]):
                self._send(r, 128 if v6 else 8)
                self.next_echo[r] = t + 0.95
            if not v6:
                self.mode[r] = "icmp-ts" if ok and self.ts_ok[r] else "icmp-echo"
        return self.interval * (0.5 if apart == 1 and len(self.reflectors) > 1 else 1.0)

    def _send(self, r: str, typ: int) -> None:
        sock = self.sock6 if typ == 128 else self.sock
        if sock is None:
            return
        self.seq = (self.seq + 1) & 0xFFFF
        with self.lock:
            self.pending[self.seq] = (r, time.time(), typ)
            if len(self.pending) > 2000:
                for k in list(self.pending)[:1000]:
                    self.pending.pop(k, None)
        try:
            sock.sendto(self._packet(typ, self.seq), (r, 0, 0, 0) if typ == 128 else (r, 0))
            self.sent[r] += 1
        except OSError:
            pass

    def forget(self) -> None:
        """Another line: whether it lets timestamps through has to show."""
        for r in self.reflectors:
            self.miss[r], self.ts_t[r], self.next_ts[r], self.next_echo[r] = 3, -1e9, 0.0, 0.0

    def _tx(self):
        while self.running:
            t = time.monotonic()
            t_next = t + self._round(t)
            d = t_next - time.monotonic()
            if d > 0:
                self.nap.wait(d)
            self.nap.clear()

    def _rx(self, sock=None, v6: bool = False):
        sock = sock or self.sock
        while self.running:
            try:
                data, anc, _f, addr = sock.recvmsg(2048, socket.CMSG_SPACE(16))
            except (socket.timeout, TimeoutError):
                continue
            except OSError:
                if not self.running:
                    return
                time.sleep(0.1)
                continue
            rx_wall = None
            for lvl, typ, cd in anc:
                if lvl == socket.SOL_SOCKET and typ == SO_TIMESTAMPNS and len(cd) >= 16:
                    sec, nsec = struct.unpack("qq", cd[:16])
                    rx_wall = sec + nsec / 1e9
            if rx_wall is None:
                rx_wall = time.time()
            if v6:                          # raw ICMPv6 sockets deliver no IP header
                icmp = data
            else:
                if len(data) < 28:
                    continue
                icmp = data[(data[0] & 0x0F) * 4:]
            if len(icmp) < 8:
                continue
            typ, _code, _ck, ident, seq = struct.unpack("!BBHHH", icmp[:8])
            if ident != self.ident or typ not in ((129,) if v6 else (0, 14)):
                continue
            with self.lock:
                p = self.pending.pop(seq, None)
            if p is None:
                continue
            r, tx_wall, _ptyp = p
            rtt = (rx_wall - tx_wall) * 1000.0
            up = down = None
            if typ == 14 and len(icmp) >= 20:
                orig, recv_ts, xmit = struct.unpack("!III", icmp[8:20])
                if not (recv_ts & 0x80000000 or xmit & 0x80000000):   # high bit => non-standard clock
                    up = _wrap_ms(recv_ts - orig)
                    down = _wrap_ms(rx_wall % 86400.0 * 1000.0 - xmit)
                    self.ts_ok[r] += 1
                    self.miss[r], self.ts_t[r] = 0, time.monotonic()
            self.recv[r] += 1
            self.samples.append((time.monotonic(), r, rtt, up, down))
            over = max((v - self.normal[(r, k)] for k, v in (("up", up), ("down", down), ("rtt", rtt))
                        if v is not None and (r, k) in self.normal and (k != "rtt" or up is None)), default=0.0)
            self._high = self._high + 1 if over > self.surge_ms else 0
            if self._high == 2:
                self.alarm.set()

    def drain(self) -> list:
        out = []
        while self.samples:
            try:
                out.append(self.samples.popleft())
            except IndexError:
                break
        return out

    def arrivals(self) -> list | None:
        """How fast the downloads came since the last call, (time, most in any 80 ms, kept up for 160 ms, just now, the longest pause in
        ms), ten times a second, speeds in kbit/s; None when nobody measures it (only the native helper does, and only while the probes
        are quick)."""
        return None

    def listen(self, dev: str) -> None:
        """The internet comes in through this interface now."""

    def info(self) -> dict:
        out = {}
        for r in self.reflectors:
            v6 = ":" in r
            out[r] = {"mode": self.mode[r], "family": "IPv6" if v6 else "IPv4", "sent": self.sent[r],
                      "recv": self.recv[r], "timestamps": "kernel" if getattr(self, "kernel_ts", True) else "user-space"}
            if v6 and self.sock6 is None:
                out[r]["unused"] = self.error6 or "no IPv6 on this router"
        return out


def find_helper(cfg: dict) -> str | None:
    """The native helper iq-capture: from the settings, next to the engine, or installed with the router's packages."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for p in (cfg.get("capture", {}).get("helper_path") or "", os.path.join(here, "router", "iq-capture"), shutil.which("iq-capture") or ""):
        if p and os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    return None


class HelperProber(Prober):
    """The same probes sent and timed by the native helper: one small process instead of three threads that wake the
    interpreter for every packet. Its answers wait in a pipe until the engine's next look. Without the helper, or when it
    dies, the probes go on in Python."""

    def __init__(self, reflectors: list[str], method: str, interval_ms: float, path: str | None = None, emit=None, dev: str = ""):
        super().__init__(reflectors, method, interval_ms)
        self.path, self.emit, self.dev = path, emit or (lambda *a: None), dev
        self.came: list = []
        self.native, self.proc = False, None
        self.told: dict = {}                                       # what the helper knows about normal delays
        self.rest = b""

    def start(self) -> bool:
        return self._start_helper() or super().start()

    def _start_helper(self) -> bool:
        if not (self.path and os.path.exists(self.path)):
            return False
        r, w = os.pipe()                                           # one byte here ends the engine's wait
        try:
            self.proc = subprocess.Popen([self.path, "-P", "-m", "echo" if self.method == "icmp-echo" else "ts", "-I", f"{self.interval * 1000:.0f}", "-A", str(w),
                                          *(("-W", self.dev) if self.dev else ()), *self.reflectors],
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, pass_fds=(w,), bufsize=0)
            ok = select.select([self.proc.stdout], [], [], 3.0)[0] and os.read(self.proc.stdout.fileno(), 4096)
        except OSError:
            ok = b""
        if not ok or not ok.startswith(b"ok "):                    # an older helper, or no raw sockets for it
            os.close(r)
            os.close(w)
            self._end_helper()
            return False
        self.rest = ok.split(b"\n", 1)[1]
        self.r, self.w = r, w
        for fd in (r, w, self.proc.stdout.fileno()):
            os.set_blocking(fd, False)
        self.sock6 = True if ok.split()[2] == b"1" else None       # (for info())
        self.native = self.running = True
        return True

    def _end_helper(self) -> None:
        if self.proc is not None:
            for f in (self.proc.stdin, self.proc.stdout):
                try:
                    f.close()
                except OSError:
                    pass
            if self.proc.poll() is None:
                self.proc.terminate()
            try:
                self.proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None

    def _fall_back(self) -> None:
        if not self.native:
            return
        self.native = False
        self._end_helper()
        self.sock6 = None
        self.emit("estimator", "the native delay probes stopped; probing goes on in Python", "warn")
        super().start()

    def stop(self) -> None:
        if self.native:
            self.native = self.running = False
            self._end_helper()
        super().stop()

    def arrivals(self) -> list | None:
        if not self.native or not self.dev or self.interval > 0.25:
            return None
        out, self.came = self.came, []
        return out

    def listen(self, dev: str) -> None:
        if dev != self.dev:
            self.dev, self.came = dev, []
            if self.native:
                self._tell(f"W {dev}\n")

    def _tell(self, text: str) -> None:
        try:
            self.proc.stdin.write(text.encode())
        except (OSError, ValueError, AttributeError):
            self._fall_back()

    def pace(self, seconds: float) -> None:
        if self.native and abs(seconds - self.interval) > 1e-6:
            self._tell(f"I {seconds * 1000:.0f}\n")
        super().pace(seconds)

    def expect(self, normal: dict, surge_ms: float) -> None:
        if self.native:
            new = []
            if self.told.get("surge") != surge_ms:
                new.append(f"S {surge_ms:g}\n")
                self.told["surge"] = surge_ms
            for (r, k), v in normal.items():
                if abs(self.told.get((r, k), 1e9) - v) > 0.5 and r in self.reflectors:
                    new.append(f"N {self.reflectors.index(r)} {k[0]} {v:.2f}\n")
                    self.told[(r, k)] = v
            if new:
                self._tell("".join(new))
        super().expect(normal, surge_ms)

    def forget(self) -> None:
        super().forget()
        self.told.clear()
        if self.native:
            self._tell("F\n")

    def wait(self, seconds: float) -> bool:
        if not self.native:
            return super().wait(seconds)
        if not select.select([self.r], [], [], seconds)[0]:
            return False
        try:
            os.read(self.r, 64)
        except OSError:
            pass
        return True

    def wake(self) -> None:
        if self.native:
            try:
                os.write(self.w, b"!")
            except OSError:                                        # full: it will wake anyway
                pass
        else:
            super().wake()

    def drain(self) -> list:
        if not self.native:
            return super().drain()
        data = [self.rest]
        while True:
            try:
                b = os.read(self.proc.stdout.fileno(), 1 << 16)
            except BlockingIOError:
                break
            except OSError:
                b = b""
            if not b:
                self._fall_back()
                break
            data.append(b)
        *lines, self.rest = b"".join(data).split(b"\n")
        out = []
        for ln in lines:
            p = ln.split()
            try:
                if p[0] == b"s":
                    up, dn = (None, None) if p[4] == b"-" else (float(p[4]), float(p[5]))
                    out.append((float(p[1]), self.reflectors[int(p[2])], float(p[3]), up, dn))
                elif p[0] == b"b":
                    self.came = self.came[-20:] + [tuple(float(x) for x in p[1:6])]
                elif p[0] == b"i":
                    r = self.reflectors[int(p[1])]
                    self.sent[r], self.recv[r] = int(p[3]), int(p[4])
                    self.mode[r] = {b"6": "icmp6-echo", b"e": "icmp-echo", b"d": "dns", b"c": "tcp"}.get(p[2], "icmp-ts")
            except (IndexError, ValueError):                       # half a line, when the pipe was full
                pass
        return out


class Direction:
    def __init__(self, name: str, nominal_kbit: float, cfg: dict):
        L = cfg["link"]
        self.name = name
        self.nominal = nominal_kbit
        self.min = max(L.get("min_kbit", 0), L["min_fraction"] * nominal_kbit)
        self.max = L.get(f"max_fraction_{name}", L["max_fraction"]) * nominal_kbit
        self.base = L["start_fraction"] * nominal_kbit
        self.rate = self.base
        self.achieved = 0.0
        self.load = 0.0
        self.state = "idle"
        self.last_decrease = -1e9
        self.last_bloat = -1e9
        self.hold_decrease_until = 0.0
        self.hold_increase_until = 0.0
        self.cap = None                    # line speed read from the last queue (kbit/s) ...
        self.cap_n = 0                     # ... and how many times in a row it came out the same
        self.drain_until = 0.0             # emptying a queue until this time
        self.drain_t0 = 0.0
        self.drain_x = 0.0                 # ... and how much delay there was when that began
        self.trial_until = 0.0             # a new reading of the line speed is on trial until this time
        self.climb = 0                     # ticks spent looking for more than the known line speed ...
        self.from_cap = 0.0                # ... which was this one when that began
        self.told_t = -1e9                 # there is reason to look for more at once: the other direction found that the line is fast
                                           # again, or the way changed or the line fell and what we read of the speed is worth little
        self.stays = 0                     # looks in a row in which no more came although more was allowed
        self.sure_t = -1e9                 # when the meter last saw a queue stand and the line bring all it can: that is `cap`
        self.fall_t = -1e9                 # when a full line last fell: much was still under way then, and adds to its queue
        self.top_n = 0                     # ticks at the highest rate we allow, loaded and without a queue
        self.busy = 0.0                    # highest load of the last 0.8 s (a line that drops takes the load with it)
        self.full, self.full_t = 0.0, -1e9 # what came when it was last (nearly) full, and when that was
        self.work = 0.0                    # load, over about a second: is this line working, or was it one page?
        self.work_t = -1e9                 # when it last did
        self.usual = 0.0                   # kbit/s, over about ten seconds
        self._loads: collections.deque = collections.deque(maxlen=3)
        self._looks: collections.deque = collections.deque(maxlen=8)          # (seconds, kbit/s) of the last looks
        self._busy: collections.deque = collections.deque(maxlen=32)
        self._rates: collections.deque = collections.deque(maxlen=32)
        self.over = 1e12                   # the rate at which the last queue grew: the line is slower than this
        self.early = False                 # the last queue was caught while it began: too early to read the speed from what came
        self.hit: dict | None = None       # a moment of delay on a quiet line that has not ended yet (see _quiet) ...
        self.hits: list = []               # ... and those of the last half minute that a queue of ours caused
        self.read = 0.0                    # the line's speed as they show it
        self.met: tuple | None = None      # (how many, the most delay)
        self.short_n = 0                   # looks in a row in which a call waited in our own queue
        self.piece = False                 # the last look for a queue was one at a line that has little to do
        self.stood_t = 0.0                 # a delay stands since then although packets wait in our own queue
        self.doubt: dict | None = None     # a cut that may have been wrong, and what was before it (see _doubted)
        self.news: collections.deque = collections.deque(maxlen=8)            # when the line turned out to have another speed than we thought
        self.asked: collections.deque = collections.deque(maxlen=32)     # (when the probe left, when it came to this queue, reflector, extra delay)
        self.was: tuple | None = None      # (when, rate, cap, cap_n) before the last cut: it is taken back if the delay was not ours
        self.back_t = -1e9                 # when a cut was last taken back ...
        self.again: list = []              # ... and when the delay was there again right after that: then it is ours all the same
        self.seen = -1e9                   # the last delay sample that was looked at for them
        self.best = 0.0                    # the most this line has carried without a queue (in the last day) ...
        self.best_t = -1e9                 # ... and when it last did
        self.fell_t = -1e9                 # when it was last found to carry much less than that
        self.by_router = False             # `cap` was read while the router itself was at its limit
        self.deltas: collections.deque = collections.deque(maxlen=64)
        self.delta = 0.0
        self.jitter = 0.0                  # RFC 3550-style smoothed |change| between consecutive probe delays
        self.noise = 0.5                   # usual change between samples, not moved by queues
        # is it our queue, or did the way get longer? (see _queue_or_path)
        self.ep_t0 = 0.0                   # extra delay since this time (0: none)
        self.ep_rate0 = 0.0                # the rate before it
        self.ep_most = 0.0                 # the most extra delay in it: more than what stays was a queue on top ...
        self.ep_cap: float | None = None   # ... and the line's speed as it was read when that queue was gone
        self.flat: list = []               # readings (time, extra delay, kbit/s carried) that agree with each other
        self.rebaselines = 0

    def earlier(self, now: float) -> float:
        """The rate of half a second ago."""
        return next((r for t, r in reversed(self._rates) if now - t >= 0.5), self.rate)

    def lately(self) -> float:
        """What went through in the last fifth of a second or more. (A look can be shorter, and then counts six packets more or less.)"""
        s = x = 0.0
        for dt, kbit in reversed(self._looks):
            s, x = s + dt, x + dt * kbit
            if s >= 0.19:
                break
        return x / s if s > 0 else self.achieved

    def forget(self) -> None:
        """What the delay showed until now says nothing about what comes: another line, or our queues were only just put back."""
        self.deltas.clear()
        self.asked.clear()
        self.was, self.hit, self.hits, self.again, self.stood_t, self.full_t = None, None, [], [], 0.0, -1e9
        self.ep_t0, self.flat, self.drain_until, self.climb, self.doubt = 0.0, [], 0.0, 0, None

    @property
    def line(self) -> float | None:
        """The line's speed, if the last queue was the line's."""
        return None if self.by_router else self.cap

    def fell(self, now: float) -> bool:
        """In the last half hour the line lost a good part of the speed it had: it will probably come back."""
        return now - self.fell_t < 1800.0 and (self.cap or self.rate) < 0.7 * self.best

    def carried(self, now: float) -> None:
        """Loaded, and no queue: this much the line can carry (the least of three ticks: a burst proves nothing)."""
        x = min(self._loads) * self.rate
        if x > self.best or now - self.best_t > 86400.0:
            self.best = x
        if x > 0.9 * self.best:
            self.best_t = now


class CapacityEstimator:
    DELAY_MOST = 8000.0           # ms. (A modem can hold seconds. Cut off at 500 ms, a queue of 1.6 s that shrank read 500, 500, 500:
                                  # "the way got longer")

    def __init__(self, cfg: dict, emit, prober: Prober | None = None):
        self.cfg = cfg
        e = cfg["estimator"]
        self.e = e
        self.emit = emit
        self.down = Direction("down", cfg["link"]["down_mbit"] * 1000, cfg)
        self.up = Direction("up", cfg["link"]["up_mbit"] * 1000, cfg)
        self.enabled = bool(e["enabled"])
        if not self.enabled:
            for d in (self.down, self.up):
                d.rate = d.max          # static arm: fixed at the configured ceiling
                d.state = "static"
        self.prober = prober
        self.baseline: dict[tuple, float] = {}   # (reflector, kind) -> ms
        self.last_delta: dict[tuple, tuple] = {}  # (reflector, kind) -> (t, delta)
        self.last_raw: dict[tuple, float] = {}    # (reflector, kind) -> last raw delay, for jitter
        self.last_sample_t = time.monotonic()
        self.path_t = -1e9                       # when the line was last changed: probes that left before went over the old one
        self._ticked = -1e9
        self.core_full_t = self.core_room_t = -1e9
        self.blind = False
        self.heard, self.deaf = False, False     # has anybody answered on this line? Does nobody, although the internet works?
        self.works_t = -1e9                      # when a download last came
        self.outside: float | None = None        # kbit/s from the internet itself (what the router sends to somebody at home is none; None: unknown)
        self._before: dict = {}                  # the rates when the silence began ...
        self._least_t = 0.0                      # ... and since when we have held back as far as we would
        self.samples_total = 0
        self.decisions = 0
        self.calm = False              # a mode that puts calls or games first: no looking for more speed
        self.live = False              # somebody is in a call or plays right now
        self.queued = {"down": 0, "up": 0}       # bytes that wait in our own queues ...
        self._queued, self._grew = 0, 0.0        # ... of the downloads at the last look, and how fast that changes (kbit/s)
        self._since = 0.2                        # seconds between the last two looks
        self.allowed = {"down": 0.0}             # kbit/s: what our queues let through for the classes in use (films get a part)
        self.held = {"down": 0.0, "up": 0.0}     # ms that calls and their pictures wait in our own queues
        self.came: tuple | None = None           # how fast the downloads came since the last look (see Prober.arrivals)
        self._last: tuple = (-1e9, (0.0, 0.0, 0.0))
        self.reports: collections.deque = collections.deque(maxlen=20)           # (time, kbit/s in the 80 ms before, ms without anything)
        self._apart: collections.deque = collections.deque(maxlen=3)            # when probes last told the two directions apart ...
        self.trip_t, self.trips = -1e9, False    # ... and when one last knew only the round trip; is that all we have?
        self.spared_t = -1e9                     # when the upload was last found not to be the cause of a delay (see _spared)
        self.dev = ""                            # the interface they come in through ...
        self.jumps, self.lazy = 0, None          # ... reports in a row in which its byte counter jumped, and the interface that does that
        self.still_t = -1e9            # when the line last stood still for a moment (it does so in both directions at once)
        self.lines: dict = {}          # what each line in use before carried last: "main", "backup" or its gateway
        self.on_backup = False                   # the internet goes through the backup line (a phone's 4G)

    def start(self) -> None:
        if not self.enabled:
            return
        if self.prober is None:
            self.prober = HelperProber(self.e["reflectors"], self.e["method"], self.e["probe_interval_ms"], path=find_helper(self.cfg), emit=self.emit, dev=self.dev)
        if not self.prober.start():
            self.emit("estimator", f"{self.prober.error}; falling back to static rates", "warn")
            self.enabled = False
            for d in (self.down, self.up):
                d.rate = d.max
                d.state = "static"

    def listen(self, dev: str) -> None:
        self.dev, self.jumps = dev, 0
        if self.prober is not None:
            self.prober.listen(dev)

    def _counter_jumps(self, reports: list) -> bool:
        """Some network drivers bring their byte counter up to date only now and then, say once a second: nothing for a while, then a
        second's worth in one go, faster than the line can be and in one window only. After twenty of those in a row this interface
        has no meter."""
        for _, most, held, *_ in reports:
            self.jumps = 0 if held > 0.02 * most else self.jumps + (most > 1.5 * self.down.max)
        if self.jumps >= 20 and self.lazy != self.dev:
            self.lazy = self.dev
            self.emit("estimator", f"the byte counter of {self.dev or 'the line'} jumps (its driver seldom brings it up to date): the line's "
                                   "speed is read from our own queues alone", "info")
        return self.lazy == self.dev

    def meter(self, reports: list) -> None:
        """How fast the downloads came since the last look, (time, most in any 80 ms, kept up for 160 ms, the last 80 ms, and for how many
        ms nothing came) each: a look is too long to see a piece of a film that is over in a tenth of a second."""
        if reports:
            self._last = reports[-1][0], (max(x[1] for x in reports), max(x[2] for x in reports), reports[-1][3])
        # (it speaks ten times a second: a look shortly after another one has nothing new, and that does not mean that nothing came)
        self.came = self._last[1] if self._ticked - self._last[0] < 0.25 else (0.0, 0.0, 0.0)
        self.reports.extend((x[0], x[3], x[4] if len(x) > 4 else 0.0) for x in reports)
        for x in reports:
            if len(x) > 4 and self.STILL_MS <= x[4] <= 500.0:      # (longer: nobody asked for anything)
                self.still_t = x[0]

    def wait(self, seconds: float) -> bool:
        """Sleep until the next tick, or less: True when the delay just jumped."""
        if self.prober is None or not self.enabled:
            time.sleep(seconds)
            return False
        return self.prober.wait(seconds)

    def _update_baseline(self, key, value: float, load: float) -> float:
        b = self.baseline.get(key)
        if b is None:
            self.baseline[key] = value
            return 0.0
        a = self.e["baseline_alpha_down"] if value < b else self.e["baseline_alpha_up"] if load < self.e["low_load"] else 0.0
        if a:
            k = 1.0 if self.prober is None else self.prober.interval * 1000.0 / self.e["probe_interval_ms"]
            b += (a if k == 1.0 else 1.0 - (1.0 - a) ** k) * (value - b)      # (as fast by the clock, however rare the probes)
        self.baseline[key] = b
        return value - b

    def pace_probes(self, passive_per_s: float, resting: bool) -> None:
        """Ask the reflectors as often as there is something to find out: twice as often as usual while a queue is there
        or we look for more speed, seldom on a line with room, once a second on one that nobody uses."""
        p = self.prober
        if p is None:
            return
        ds = (self.down, self.up)
        if any(d.climb or d.drain_until or d.state in ("bloat", "settle", "check", "rebaseline") for d in ds):
            k = 0.5
        elif resting:
            k = 10.0
        elif any(d.hit or d.hits or self.live and d.usual > 1000.0 and d.work < 0.5 for d in ds):
            k = 1.0                    # somebody talks while a film comes in pieces: each is over in a quarter of a second
        elif all(d.load < 0.25 and d.delta < max(4.0, 3.0 * d.noise) for d in ds):
            k = 4.0
        else:
            k = 2.0 if passive_per_s >= 10.0 else 1.0              # TCP's own timestamps tell much of it
        p.pace(k * self.e["probe_interval_ms"] / 1000.0)

    def _jitter(self, ds: tuple, key, value: float) -> None:
        prev = self.last_raw.get(key)
        self.last_raw[key] = value
        for d in ds if prev is not None else ():
            d.jitter += (abs(value - prev) - d.jitter) / 16.0
            d.noise += (min(abs(value - prev), 4.0 * d.noise + 1.0) - d.noise) / 32.0     # a jump hardly moves it

    def ingest(self, samples: list) -> None:
        for t, r, rtt, up, down in samples:
            if t - rtt / 1000.0 < self.path_t:
                continue
            self.samples_total += 1
            self.last_sample_t = t
            self.heard, self.deaf = True, False
            if up is not None and down is not None:
                self._apart.append(t)
                self.trips = self._round_trips(t)
                self._jitter((self.up,), (r, "up"), up)
                self._jitter((self.down,), (r, "down"), down)
                du = self._update_baseline((r, "up"), up, self.up.load)
                dd = self._update_baseline((r, "down"), down, self.down.load)
                self.up.deltas.append((t, max(-50.0, min(self.DELAY_MOST, du))))
                self.down.deltas.append((t, max(-50.0, min(self.DELAY_MOST, dd))))
                left = t - rtt / 1000.0
                self.up.asked.append((left, left, r, du))
                self.down.asked.append((left, left + up / 1000.0, r, dd))        # (by the reflector's clock, which is as good for differences)
                self.last_delta[(r, "up")] = (t, du)
                self.last_delta[(r, "down")] = (t, dd)
            else:
                d = self._update_baseline((r, "rtt"), rtt, max(self.up.load, self.down.load))
                d = max(-50.0, min(self.DELAY_MOST, d))
                self.last_delta[(r, "rtt")] = (t, d)
                self.trip_t = t
                self.trips = self._round_trips(t)
                if self.trips:                                     # (else somebody tells the two directions apart, and that is better)
                    self._jitter((self.down, self.up), (r, "rtt"), rtt / 2.0)
                    for x in self._whose(d, t):
                        x.deltas.append((t, d))

    # ------------------------------------------------------------------ round trips alone
    # Many networks answer no ICMP timestamps: a provider's filter, a laptop that shares its Wi-Fi, a mobile network. Then a
    # probe has waited in both directions and cannot say where. What works, or did a moment ago, may be the cause; how fast the
    # downloads arrive tells more; and what is held back for nothing is given back quickly (_doubted).
    def _round_trips(self, t: float) -> bool:
        """Does nobody tell the two directions apart, or too seldom to go by?"""
        often = len(self._apart) == 3 and t - self._apart[0] <= max(1.0, 12.0 * self.prober.interval if self.prober is not None else 0.0)
        return not often and t - self.trip_t <= 2.0

    def rise(self) -> float:
        """How much longer than usual a round trip takes now (ms). Round trips alone show the same delay in both directions."""
        a, b = max(0.0, self.down.delta), max(0.0, self.up.delta)
        return max(a, b) if self.trips else a + b

    def _works(self, d: Direction) -> bool:
        return d.load >= 0.25 or self._ticked - d.full_t <= 2.0 or bool(d.drain_until or d.climb)

    def _pours(self, t: float) -> bool:
        """Did more of the downloads come at that time than we let through? Then a queue of theirs was at the provider: each piece of a
        film makes one for a moment."""
        return self.came is not None and max((x for t1, x, _ in self.reports if -0.02 <= t1 - t <= 0.12), default=0.0) > 1.05 * self._let(self.down)

    def _whose(self, x: float, t: float = -1e9) -> list:
        """Which directions may have made a round trip x ms longer than usual, which ended at the time t?"""
        down, up = self.down, self.up
        if 2.0 < x < self.e["surge_ms"] and self._pours(t):
            return [down]                                          # (even a small rise ends the upload's look for more)
        if x <= max(self.e["climb_queue_ms"], 3.0 * min(down.noise, 2.0)):
            return [down, up]                                      # nobody's queue: good news for both
        if x >= self.e["surge_ms"]:                                # (a line that fell to nothing makes little traffic look like none)
            return [d for d in (down, up) if self._works(d) or d.achieved >= 0.5 * d.min] or [down, up]
        who = [d for d in (down, up) if self._works(d)]
        if len(who) == 2 and not (down.drain_until and up.drain_until):
            # A little more: one after the other. The one that lets more through than before, or the upload: what waits in the modem
            # shrinks as soon as we send less, so two tenths of a second tell (_spared). The senders of a download need longer.
            looking = [d for d in who if self._looks(d)]
            who = looking if len(looking) == 1 else [down] if down.drain_until or self._ticked - self.spared_t < 2.0 else [up]
        return who or [max((down, up), key=lambda d: d.load)]

    def _not_the_other(self, d: Direction, now: float) -> bool:
        """Can the delay that stays while d holds back be a queue of the other direction?"""
        o = self._other(d)
        return not self.trips or not self._works(o) or o.last_decrease >= d.ep_t0 or o is self.up and self.spared_t >= d.ep_t0 - 1.0

    def _spared(self, now: float) -> bool:
        """The upload was held back first, and the delay does not care: then it is not the upload's, and it goes on as before."""
        d = self.up
        if not self.trips or d.was is None or self.down.drain_until or not self._works(self.down):
            return False
        far = (min(v for k, v in self.baseline.items() if k[1] == "rtt") + d.drain_x) / 1000.0           # (the first probe that can know of it)
        xs = [(t, x) for t, x in d.deltas if t > max(now - 0.3, d.drain_t0 + far)]
        s = self._slope(d, now, max(now - 0.3, d.drain_t0 + far), 0.09)
        if s is None or s < -0.4 * (1.0 - d.rate / max(d.cap or d.rate, d.rate)) or min(x for _, x in xs) <= self.e["climb_queue_ms"]:
            return False
        _, d.rate, d.cap, d.cap_n = d.was
        d.was, d.doubt, d.drain_until, d.ep_t0, d.flat, d.ep_most, d.climb, d.state = None, None, 0.0, 0.0, [], 0.0, 0, "settle"
        self.spared_t = now
        self.down.deltas.extend(xs)
        d.deltas.clear()
        return True

    def _looks(self, d: Direction) -> bool:
        """Does it let more through than before, to see whether the line carries it?"""
        return d.climb > 0 and d.load >= self.e["high_load"] or bool(d.doubt and d.doubt["steps"])

    def _other(self, d: Direction) -> Direction:
        return self.up if d is self.down else self.down

    def _either(self, d: Direction, since: float) -> bool:
        """Was the other direction cut at about the same time, for the same delay?"""
        o = self._other(d)
        return self.trips and (bool(o.drain_until) or abs(o.last_decrease - since) <= 0.5)

    # ------------------------------------------------------------------ our queue, or a longer way?
    # A route change, a failover upstream or a far exit of the provider adds the same delay to every packet, whatever we
    # send. A queue of ours cannot do that: send less and it shrinks, send more and it grows. So extra delay that reads
    # the same three times while we carry three times less is the way itself: accept it and go back to work. When two
    # readings agree, the rate is halved from one reading to the next, so the answer is there in about a second and a
    # half (and a real queue is gone sooner for it).
    READ_S = 0.35
    FALL_S = 1.5                  # after the fall of a full line a clear margin is kept for so long
    EMPTY_MS = 250.0              # a queue at the provider is emptied within about this time
    TOLD = 8                      # with a reason to look for more, begin with steps of 2 % and not of a half
    STAND_S = 0.3                 # so much longer a delay has to stand while the line brings all that we let through

    def _queue_or_path(self, d: Direction, now: float) -> bool:
        """One look per tick. True when it decided what this direction does now."""
        recent = [x for t, x in d.deltas if t > now - self.READ_S]
        if len(recent) < 2:
            return False
        x = min(recent)
        tol = max(4.0, 0.06 * x, 2.0 * d.noise)
        if x <= max(self.e["climb_queue_ms"], tol):
            if d.ep_t0 and now - d.ep_t0 < self.READ_S + 0.1:
                return False                                       # it only just began: the window still holds older samples
            if d.ep_t0 and len(d.flat) >= 2 and d.flat[-1][2] > 1.2 * d.achieved > 0:
                # it stood at one rate and was gone at half of it: the line's speed lies between the two
                d.cap = min(d.cap or 1e12, (d.flat[-1][2] * max(d.achieved, d.min)) ** 0.5)
            d.ep_t0, d.flat, d.ep_most = 0.0, [], 0.0
            return False
        if not d.ep_t0:
            d.ep_t0, d.ep_rate0, d.flat, d.ep_most, d.ep_cap = now, d.rate, [], x, None
            return False
        d.ep_most = max(d.ep_most, x)
        # (a line that is never the same for long keeps a queue for as long as a longer way would need to show: there it takes more time)
        # (and hardly any route is a third of a second longer; what stays for twenty seconds may be a satellite)
        wait = 0.0 if not (self.trips or self._unsteady(now)) else 20.0 if x > self.WAY_MOST_MS else self.WAY_S if self._unsteady(now) else 0.0
        sure = now - d.ep_t0 >= wait and self._not_the_other(d, now)
        way = self._no_queue(d, now) if sure else None
        if way is not None and way > tol and d.state in ("bloat", "check"):
            self._longer_way(d, now, way)
            return True
        if now - d.ep_t0 < 0.3 or (d.flat and now - d.flat[-1][0] < self.READ_S):
            return False
        if d.flat and abs(x - d.flat[-1][1]) > tol:
            d.flat = []
        d.flat.append((now, x, d.achieved))
        carried = [a for _, _, a in d.flat]
        if sure and len(d.flat) >= 3 and (max(carried) >= 3.0 * min(carried) or max(carried) < 0.15 * d.ep_rate0 or d.rate <= d.min):
            self._longer_way(d, now, min(r for _, r, _ in d.flat[-3:]))
            return True
        if len(d.flat) >= 2 and self._as_let(d) and not (d is self.down and self.came is not None and self.came[1] > 1.05 * self._let(d)) \
                and (d.cap or 0.0) >= 0.8 * d.ep_rate0 and d.state in ("bloat", "check"):
            # The line brings as much as before the delay began. Then a tenth less is test enough: a queue would lose a tenth of
            # the time that passes, and this one does not move. (Not when the line has just fallen: then what we let through may
            # be all that it carries, and its queue stands still for that. Nor while more comes than we let out: there is a queue.)
            less, s = 1.0 - d.rate / max(d.ep_rate0, 1.0), self._slope(d, now, d.drain_t0 + 0.02)
            if sure and now - d.drain_t0 >= 0.3 and less * 300.0 >= max(12.0, 4.0 * d.noise) and s is not None and s > -0.3 * less:
                self._longer_way(d, now, min(r for _, r, _ in d.flat[-2:]))
            else:
                d.drain_until = max(d.drain_until, now + 1.2 * self.READ_S)
            return True
        if d is self.down and self.came is not None and self.came[1] >= 0.9 * (d.cap or 1e12) and now - d.drain_t0 < 1.5:
            return False                                           # the line is busy with a queue: emptying it goes on (_draining)
        if len(d.flat) >= 2 and d.state in ("bloat", "check"):
            d.cap = d.cap or max(carried)                          # (if it is a queue, the line is no faster than this)
            d.ep_cap = d.ep_cap or d.cap
            d.rate = max(d.min, 0.5 * min(d.rate, max(d.achieved, d.min)))
            d.drain_until = max(d.drain_until, now + 1.2 * self.READ_S)
            d.last_bloat = d.last_decrease = now
            d.state = "check"
            return True
        return False

    def _no_queue(self, d: Direction, now: float) -> float | None:
        """A queue at the provider empties as fast as the line is. So in a moment in which clearly less came than the line has just shown
        it can bring, there was none, and the delay of that moment is the way itself. (Only with probes that tell the two directions
        apart: a round trip may have waited in the upload's queue.)"""
        if d is not self.down or now - d.sure_t > 3.0 or not d.cap or self.trips:
            return None
        paused = now - self.still_t < 30.0                         # (it stands still now and then: less may have come for that reason)
        free = [t for t, x, pause in self.reports if t - 0.08 >= max(d.drain_t0, now - 1.0) and x < 0.85 * d.cap and not (paused and pause > 5.0)]
        xs = [x for t, x in d.deltas if any(f - 0.06 <= t <= f + 0.01 for f in free)]
        return min(xs) if len(xs) >= 3 else None

    # ------------------------------------------------------------------ a slower line, or one that stood still?
    # A Wi-Fi that others share, or a mobile network, stands still for a moment several times a minute. That looks like a line
    # that has fallen: little comes, and then there is a queue. The rate is cut all the same, a call cannot wait for certainty.
    # But what comes next tells the two apart within two or three tenths of a second, so then we look again at once.
    DOUBT_S = 3.0
    STILL_MS = 40.0               # nothing at all for so long on a busy line (the native helper looks a hundred times a second)
    WAY_S = 3.0                   # there, delay counts as a longer way only when it never went away for so long
    WAY_MOST_MS = 300.0

    def _stood_still(self, since: float) -> bool:
        return self.still_t >= since - 0.3

    def _unsteady(self, now: float) -> bool:
        """Three times in half a minute the line turned out to have another speed, in one direction or the other: what we know of it is
        worth little after a second or two."""
        return any(len(d.news) >= 3 and now - d.news[-3] < 30.0 for d in (self.down, self.up))

    def _wonder(self, d: Direction, now: float, bloat_t: float) -> None:
        """Right after a cut."""
        o = self._other(d)
        either = self._either(d, now)      # (it may have been the other direction's queue)
        if either and o.doubt and not o.doubt["steps"]:
            o.doubt["either"] = True
        if d.doubt and d.doubt["steps"]:
            d.doubt = None                 # on the way back there was a queue again: then this one is ours, and read by itself
            return
        if d.doubt and now - d.doubt["since"] < 1.5 or self.came is None and not either:
            return
        _, rate, cap, cap_n = d.was
        still = self._stood_still(now) and not d.piece             # (after a piece of a film next to nothing comes: that is no standstill)
        if d is self.up and not still and not either:
            d.doubt = None                 # (nobody measures what the line does with an upload)
            return
        # (after a look for more, back means: where that look began)
        d.doubt = {"since": now, "rate": rate, "back": min(rate, self._settle_at(d, cap)) if d.climb and cap else rate, "cap": cap, "cap_n": cap_n, "bloat": bloat_t,
                   "either": either, "steps": 0}
        if still:                          # what came meanwhile is no speed: half, until there is something to read
            d.rate, d.cap, d.cap_n, d.drain_until = max(d.min, 0.5 * rate), cap or rate, cap_n, now + 0.3

    def _doubted(self, d: Direction, now: float) -> bool:
        """After a cut. True when it has decided what this direction does now:

        * the same amount twice in a row while the queue stands is what the line carries now;
        * more in 80 ms than we had let through before: it is as fast as it was. When the queue is gone, the rate goes back at once;
        * it had stood still, the queue is gone, and neither was seen: go back in quick steps, and look."""
        w = d.doubt
        if w is None:
            return False
        if now - w["since"] > self.DOUBT_S * (2 if w["either"] else 1) or d.by_router or d.rate >= w["rate"]:
            d.doubt = None
            return False
        little = max(self.e["climb_queue_ms"], 3.0 * min(d.noise, 2.0))
        late = [(t, x) for t, x in d.deltas if t > w["since"] + 0.03]
        fresh = [x for t, x in late if t > now - 0.2]
        gone, stood = len(fresh) >= 2 and max(fresh[-2:]) <= little, max((t for t, x in late if x > little), default=0.0)
        most = 0.0
        if d is self.down and self.came is not None:
            seen = [(t, x) for t, x, _ in self.reports if t - 0.08 >= w["since"]]
            most, queued = max((x for _, x in seen), default=0.0), [(t, x) for t, x in seen if t <= stood + 0.05]
            same = [(t, max(a, b)) for t, a in queued for b in [next((x for t2, x in queued if t2 - t >= 0.075), -1.0)] if abs(a - b) <= 0.07 * a]
            if seen and stood > now - self._since + 0.05 and self.came[0] <= 1.07 * self.came[1]:
                same.append((now, self.came[1]))                       # (kept up for 160 ms of this look, and never more in it)
            t, same = max(same, key=lambda x: x[1], default=(now, 0.0))
            ours = [r for t1, r in d._rates if -0.45 <= t1 - t <= 0.1]              # (as much as we let through then says nothing about the line)
            if same and same <= 1.02 * w["rate"] and not any(0.98 * r <= same <= 1.03 * r for r in ours):
                if abs(same - (w["cap"] or w["rate"])) > 0.15 * (w["cap"] or w["rate"]):
                    d.news.append(now)
                d.cap, d.doubt = max(d.min, same), None
                if d.drain_until:
                    return False
                self._drain(d, now, d.cap)             # (the rate was on its way back already)
                d.hold_decrease_until = d.drain_until
                return True
        elif d is self.up and d.delta > 3.0 * little and not self._either(d, w["since"]):        # (upstream: how fast its queue shrinks while we send a known amount)
            s = self._slope(d, now, d.drain_t0 + 0.03)
            most = d.rate / (1.0 + s) if s is not None and -0.9 < s < -0.05 else 0.0
        faster, still = most > 1.02 * w["rate"], self._stood_still(w["since"]) or w["either"]
        if gone and w["either"] and d is self.up and self.down.doubt:
            return False                   # one after the other, or we would not know again
        if gone and (faster or still):
            goal = w["rate"] if faster else w["back"]
            if faster:
                d.rate = goal
            elif d.load >= 0.6:
                d.rate = min(goal, 1.25 * max(d.rate, self.reports[-1][1] if d is self.down and self.reports else 0.0))
                w["steps"] += w["either"]
            d.drain_until, d.ep_t0, d.flat, d.ep_most, d.climb, d.was, d.state = 0.0, 0.0, [], 0.0, 0, None, "settle"
            if d.rate >= goal:                 # as if nothing had been, the wait for the next look for more too
                d.cap, d.cap_n, d.doubt, d.hold_increase_until = max(w["cap"] or 0.0, most if faster else 0.0) or None, w["cap_n"], None, now
                d.last_bloat = w["bloat"]
            return True
        if faster:
            d.rate, d.state = max(d.rate, 0.75 * w["rate"]), "bloat"
            return True
        if gone:
            d.doubt = None                 # nothing speaks against the cut
        return False

    def hurry(self) -> float | None:
        """Look again so soon (seconds) and not at the usual time: a cut may have been wrong."""
        return 0.1 if any(d.doubt and self._ticked - d.doubt["since"] < 1.0 for d in (self.down, self.up)) else None

    def _not_ours(self, d: Direction, now: float) -> bool:
        """No queue empties faster than time passes: what waits 80 ms cannot be gone for a probe that left 50 ms later. Delay that
        disappears like that was somebody else's, and the cut it caused is taken back."""
        if d.was is None:
            return False
        since, rate, cap, cap_n = d.was
        if now - since > 3.0 or len(d.again) >= 2 and now - d.again[-2] < 20.0:
            d.was = None
            return False
        last: dict = {}
        for left, t, r, x in d.asked:
            if left > since - 0.5:
                t0, x0 = last.get(r, (t, x))
                if x0 - x > 1000.0 * (t - t0) + max(8.0, 4.0 * d.noise) and x < 0.5 * x0:
                    break
                last[r] = (t, x)
        else:
            return False
        d.asked.clear()
        d.deltas.clear()
        d.was, d.back_t, d.ep_t0, d.flat, d.ep_most = None, now, 0.0, [], 0.0
        old, d.rate, d.cap, d.cap_n, d.drain_until, d.climb = d.rate, max(d.rate, rate), cap, cap_n, 0.0, 0
        if d.doubt:
            d.last_bloat, d.doubt = d.doubt["bloat"], None
        d.state = "settle"
        self.emit("estimator", f"{d.name}: the delay ({x0:.0f} ms) was gone from one look to the next, faster than any queue of ours could "
                               f"empty: rate back from {old / 1000:.1f} to {d.rate / 1000:.1f} Mbit/s", "info")
        return True

    def _longer_way(self, d: Direction, now: float, extra: float) -> None:
        for k in list(self.baseline):
            if k[1] in (d.name, "rtt"):
                self.baseline[k] += extra
        other = self._other(d)
        if other.ep_t0 and self.trips:                             # round trips blame both directions for it
            other.rate = min(other.max, max(other.rate, 0.95 * other.ep_rate0))
            other.cap, other.drain_until, other.ep_t0, other.flat = None, 0.0, 0.0, []
            other.deltas.clear()
        # back to where we were; if a queue showed as well, its reading of the line's speed counts (a failover to a
        # slower line changes both)
        # (as it was read when the queue was gone: what we took for a queue after that was the way)
        # (or when a full line fell: the downloads can stop before a queue of theirs is seen, and the meter has read the speed all the same)
        queue = d.ep_most > extra + max(8.0, 0.1 * extra, 3.0 * d.noise) or d is self.down and self.came is not None and now - d.fall_t < 3.0
        d.cap = d.ep_cap or d.cap
        d.rate = min(d.max, max(d.min, self._settle_at(d) if queue and d.cap else 0.95 * d.ep_rate0))
        if not queue:
            d.cap = None
        elif d is self.up or self.came is None:
            d.told_t = now                 # (the meter reads a download's speed well even now; the rest is a guess)
        d.climb, d.drain_until, d.ep_t0, d.flat, d.was = 0, 0.0, 0.0, [], None
        d.deltas.clear()
        d.asked.clear()
        d.last_bloat = now
        d.rebaselines += 1
        d.hold_decrease_until = now + self.e["bloat_window_ms"] / 1000.0
        d.state = "rebaseline"
        self.decisions += 1
        self.emit("estimator", f"{d.name}: the way got {extra:.0f} ms longer (the delay stayed while we held back): normal delay "
                               f"learned again, rate back to {d.rate / 1000:.1f} Mbit/s", "warn")

    def _bloated(self, d: Direction, now: float) -> bool:
        """CoDel-style standing-queue test: bloat only if EVERY delay sample of the last
        `bloat_window_ms` is above the threshold, i.e. the *minimum* rose. Transient spikes
        (probe jitter, a burst, CPU scheduling) never raise the minimum; a standing queue does."""
        win = self.e["bloat_window_ms"] / 1000.0
        recent = [x for (t, x) in d.deltas if now - t <= win]
        if not recent:
            return False
        d.delta = _median(recent)
        d.early = False
        thr = self.e["bloat_threshold_ms"]
        if d.climb or now < d.trial_until or d.rate >= 0.99 * d.max:
            # we are pushing past the known line speed, trying a new reading of it, or sending all we ever would: the first
            # few milliseconds of queue are the answer
            thr = min(thr, max(self.e["climb_queue_ms"], 3.0 * d.noise))
            if d.climb and (self._rises(d, now) or self._no_more(d)):
                d.early = True             # it began to grow: no need to wait until it stands
                if d is self.down and self.came is not None:
                    d.read = min(d.rate, self.came[1])
                return True
        d.piece = now - d.work_t > 5.0 and now >= d.trial_until and not d.climb
        if d.piece:
            return self._quiet(d, now, thr)
        d.hit, d.hits = None, []
        new = max((x for t, x in d.deltas if t > now - self._since), default=0.0)
        if self._fell(d, now) and new > max(self.e["bloat_threshold_ms"], 5.0 * d.noise):
            _, held, last = self.came or (0.0, 0.0, 0.0)
            if held > 1.3 * d.achieved:             # the look began on the fast line: its last moment belongs to the slow one alone
                d.read = last if last >= 0.4 * d.achieved else d.achieved
            else:
                d.read = max(d.achieved, held, last)
            d.delta, d.read, d.stood_t, d.fall_t = new, min(d.read, max(d.achieved, 0.6 * d.full)), 0.0, now
            return True
        other = self.up if d is self.down else self.down       # (its queue may have held back all news of this direction for a second)
        busy = d.busy >= 0.5 or now - d.full_t <= 2.0 and other.last_decrease > d.full_t
        jump = busy and len(recent) >= 2 and min(recent[-2:]) > self.e["surge_ms"]
        if not jump and (len(recent) < self.e["bloat_min_samples"] or min(recent) <= thr):
            d.stood_t = 0.0
            return False
        pause = d is self.down and d.achieved < 0.02 * d.rate
        more = d is self.down and self.came is not None and self.came[1] > 1.05 * self._let(d)       # (then it is a queue of ours)
        if pause or self._as_let(d) and not more:
            # The line brings as much as we let through, so it has not become slower (or nobody asks for anything, and then no
            # queue is ours). It is somebody else's delay, or a burst of our own senders that will be over in a moment. What
            # stays is worth a small step back: a queue that once formed on a line hardly faster than our limit goes away only
            # while we let through less.
            d.stood_t = d.stood_t or now
            if now - d.stood_t < (1.0 if pause else self.STAND_S) and (pause or not d.climb and now >= d.trial_until):
                return False
            d.read = 0.0 if pause else min(d.rate, self._brought(d)) if self._let(d) > 0.95 * d.rate else d.rate
            return True
        if jump:
            d.delta = recent[-1]           # a jump: the line just got slower
        if d is self.down and self.came is not None:
            d.read = min(d.rate, self.came[1])
        return True

    def _no_more(self, d: Direction) -> bool:
        """Looking for more on a line whose delay jitters: we let through more than the line was known to carry, somebody asks for it, and
        still no more comes, twice in a row. That is the line, although its queue does not show yet."""
        c = d.cap if d is self.down and self.came is not None and d.noise > 1.5 else None
        stays = bool(c) and self._let(d) >= 1.04 * c and 0.96 * c <= self.came[1] <= 1.02 * c and self.came[0] <= 1.08 * c
        d.stays = d.stays + 1 if stays else 0
        return d.stays >= 2

    def _fell(self, d: Direction, now: float) -> bool:
        """The line was full a moment ago; now much less of the downloads arrives, though nothing waits in our own queue."""
        return d is self.down and now - d.full_t <= 0.8 and 0.5 * d.min <= d.achieved < 0.6 * d.full and self.queued["down"] <= 6056

    def _brought(self, d: Direction) -> float:
        """How fast the downloads come over the line: what the meter saw for 160 ms; without it, what left our queue or was thrown
        away there since the last look, and what was added to it."""
        return self.came[1] if self.came is not None and self.came[1] > 0.0 else d.achieved + self._grew

    def _as_let(self, d: Direction) -> bool:
        """Do they come as fast as we let them through (films get a part of the line, no more)? Then the limit is ours and not the
        line's, whatever the delay says. While a queue of ours stands at the provider, they come exactly as fast as the line is."""
        return d is self.down and self._brought(d) >= 0.95 * self._let(d)

    def _let(self, d: Direction) -> float:
        return min(self.allowed["down"] or d.rate, d.rate)

    def _waits(self, d: Direction) -> bool:
        """Do packets of a download wait in our own queue? Then the line brings more than we let through, and what we let
        through is our limit, not the line's. (More than 2.5 ms of them: they come in bunches of up to 2 ms. And not quickly
        fewer: when the line has just become slower, less arrives than leaves until our queue is empty.)"""
        return d is self.down and self.queued["down"] > max(6056.0, 0.3125 * d.rate) and self._grew > -0.1 * max(d.achieved, d.min)

    def _quiet(self, d: Direction, now: float, thr: float) -> bool:
        """Delay on a line that has little to do. A film, a page, a photo come in one go and may meet a queue for a moment;
        or the delay is somebody else's: the neighbours', the provider's network, a phone's radio. To hold back is right
        only for a queue of ours, and it shows in what arrives:

        * our packets come out of it back to back, as fast as the line can send: much more than what is usual here. When
          no more arrives than before, sending less would not make the delay any shorter. (How fast, the native helper
          measures: what is kept up for 160 ms. Without it, the mean of the look has to do.);
        * it stays for as long as more comes than the line carries (half a second is enough to be sure), or, when a piece of
          a film is over sooner, it is there again with the next piece and the one after. The line is then as fast as the
          best of what came through. One piece that comes as fast and meets no queue says the opposite, and so do packets
          that wait in our own queue: the line brings more than we let through;
        * a long and deep delay (three seconds) is taken for a slower line even when little arrives."""
        new = [x for t, x in d.deltas if t > d.seen]
        if not new:
            return False
        d.seen = d.deltas[-1][0]
        thr = max(thr, 5.0 * d.noise)
        waits, came = self._waits(d), d.achieved
        if d is self.down and self.came is not None:
            came = self.came[1]
            waits = waits or self.came[0] >= 0.9 * self._let(d)     # as fast as we let it
        more = 1.25 if max(new) >= self.e["deep_queue_ms"] else 2.0        # (a slow line is busy with a film most of the time)
        ours = came if came >= max(d.min, 0.05 * d.rate, more * d.usual) and not waits else 0.0
        if max(new) > thr:
            h = d.hit = d.hit or {"most": 0.0, "top": 0.0, "since": now, "n": 0, "fast": False}
            h["most"], h["top"], h["fast"] = max(h["most"], ours), max(h["top"], max(new)), h["fast"] or waits
            if min(new) <= thr:
                h["since"], h["n"] = now, 0            # it does not stand (yet)
            else:
                h["n"] = h["n"] + 1 if ours else 0
            stands = now - h["since"]
            if stands >= 0.4 and h["n"] >= 2:
                d.read = ours if d is self.down else 0.0
            elif stands < 3.0 or min(new) < self.e["deep_queue_ms"]:
                return False
            d.delta, d.hit, d.hits = h["top"], None, []
            return True
        if max(new) > 0.6 * thr:
            return False
        h, d.hit = d.hit, None
        if h is None:
            if d.hits and d.achieved > 0.6 * max(x["most"] for x in d.hits):
                d.hits = []                # a piece came as fast (some of it in the next look) and met no queue: the line is what it was
        elif h["most"] and not h["fast"] and h["top"] > max(2.0 * thr, 0.0 if self.came is not None else self.e["surge_ms"]) and d is self.down:
            d.hits = [x for x in d.hits if now - x["since"] < 30.0] + [h]
            if len(d.hits) >= (2 if min(x["top"] for x in d.hits) >= 1.5 * self.e["surge_ms"] else 3):
                d.read, d.met, d.hits = max(x["most"] for x in d.hits), (len(d.hits), max(x["top"] for x in d.hits)), []
                return d.read < 0.9 * d.rate
        return False

    @staticmethod
    def _rises(d: Direction, now: float) -> bool:
        """The delay grows, clearly more than this line's usual noise can make it look."""
        xs = [(t, x) for t, x in d.deltas if now - t <= 0.45]
        if len(xs) < 4:
            return False
        mt, mx = sum(t for t, _ in xs) / len(xs), sum(x for _, x in xs) / len(xs)
        den = sum((t - mt) ** 2 for t, _ in xs)
        if den <= 0:
            return False
        s = sum((t - mt) * (x - mx) for t, x in xs) / den                    # ms per second
        return s > 5.0 * max(0.4, d.noise) / den ** 0.5 and min(x for _, x in xs[-2:]) > max(2.0, 2.0 * d.noise)

    # ------------------------------------------------------------------ reading the line's speed from its queue
    # A queue that grows by s milliseconds per millisecond is being filled (1 + s) times faster than the line empties
    # it, so the line's speed is what we send divided by (1 + s): one short look at the delay is enough, without a
    # speed test and without stepping down until it stops hurting. For downloads it is simpler still: we sit behind
    # the queue, so while it stands, what arrives here is exactly what the line carries.
    @staticmethod
    def _slope(d: Direction, now: float, since: float, least: float = 0.15) -> float | None:
        """How fast the delay moves (ms per ms), least squares over the samples after `since`."""
        xs = [(t, x) for t, x in d.deltas if since <= t <= now]
        if len(xs) < 3 or xs[-1][0] - xs[0][0] < least:
            return None
        mt = sum(t for t, _ in xs) / len(xs)
        mx = sum(x for _, x in xs) / len(xs)
        den = sum((t - mt) ** 2 for t, _ in xs)
        return sum((t - mt) * (x - mx) for t, x in xs) / den / 1000.0 if den > 0 else None

    def _line_speed(self, d: Direction, now: float) -> float:
        if d is self.down and d.achieved < 0.97 * d.rate:
            return d.achieved
        s = max(self._slope(d, now, now - x) or 0.0 for x in (0.6, 0.3))         # (it may have begun to grow only just now)
        return (d.lately() if d is self.up else d.achieved) / (1.0 + min(10.0, max(0.0, s)))

    def _drain(self, d: Direction, now: float, cap: float) -> None:
        """Send clearly less than the line for as long as the queue needs to empty (about half a second), then go
        straight to just below the line's speed."""
        T = self.e["drain_ms"] / 1000.0 * (0.6 if cap < 0.6 * d.rate else 1.0)      # (after a fall much is still under way and adds to it)
        if d is self.down and self.came is not None:
            T = self.EMPTY_MS / 1000.0
        q = max(0.0, d.delta) / 1000.0
        if not d.ep_t0:
            d.ep_t0, d.ep_rate0, d.flat, d.ep_most, d.ep_cap = now, d.rate, [], 0.0, None
        d.ep_most = max(d.ep_most, d.delta)
        if cap < 0.7 * min(d.ep_rate0, d.best):
            d.fell_t = now
        k = max(0.3, min(0.7 if self.trips and d is self.up and self._works(self.down) else 0.9, 1.0 - q / T))       # (a clear question, see _spared)
        d.cap, d.drain_t0, d.by_router = cap, now, now - self.core_full_t < 2.5
        d.drain_x = max((x for t, x in d.deltas if t > now - 0.25), default=d.delta)
        d.rate = max(d.min, cap * k)
        d.drain_until = now + min(2.5, q / (1.0 - k)) + 0.1
        d.last_decrease = d.last_bloat = now
        d.state = "bloat"

    def _draining(self, d: Direction, now: float) -> bool:
        """One tick of emptying the queue. True while it goes on."""
        fresh = [x for t, x in d.deltas if t > now - 0.25 and t > d.drain_t0 + 0.05]
        if d is self.down:
            stands, metered = fresh and min(fresh) > self.e["bloat_threshold_ms"], self.came is not None
            brought = max((x for t, x, _ in self.reports if t - 0.08 >= d.drain_t0), default=0.0) if metered else self._brought(d)
            if brought > 1.1 * d.rate and (stands or metered):
                # More comes than we let out: this is what waited at the provider, and it comes as fast as the line can bring it. There is
                # no better reading of its speed; when no delay stands any more, the line carries at least that.
                d.cap = max(d.min, min(d.over, brought if stands else max(d.cap, brought)))
                d.sure_t = now if stands and metered else d.sure_t
            elif stands and d.achieved >= 0.5 * d.min and self._brought(d) < 0.95 * min([self._let(d), *(r for t, r in d._rates if now - t <= 0.4)]):
                # the line is slower still than we thought (a meter that has seen nothing since the cut says nothing: the look counts)
                self._drain(d, now, max(d.min, min(d.rate, brought or self._brought(d))))
                return True
            if metered and fresh and min(fresh) > self.e["climb_queue_ms"] and d.state != "check" and (stands or self.came[1] >= 0.9 * d.cap):
                # The deeper the queue still is, and the longer it does not move, the less we let through: many senders go on for ten round
                # trips as if nothing had happened. As long as the line is busy with it, it is not empty, however short it is.
                d.rate = max(d.min, d.cap * max(0.3, min(0.9, 1.0 - min(fresh) / self.EMPTY_MS - 0.3 * max(0.0, now - d.drain_t0 - 0.2))))
                if self.came[1] >= 0.9 * d.cap:
                    d.drain_until = max(d.drain_until, now + 0.1)
        elif d is self.up:
            if self._spared(now):
                return True
            s = self._slope(d, now, d.drain_t0 + 0.05)
            if s is not None and s > -0.02 and d.delta > self.e["bloat_threshold_ms"] and not (self.trips and self.down.drain_until):
                self._drain(d, now, max(d.min, d.rate / (1.0 + min(10.0, max(0.0, s)))))
                return True
        empty = len(fresh) >= 2 and max(fresh) < 0.5 * self.e["bloat_threshold_ms"]
        if now < d.drain_until and not empty:
            return True
        if now - d.fall_t < self.FALL_S and not (d.doubt and self._stood_still(d.doubt["since"])):
            # The answers to the downloads were stuck in the upload's queue as well, and when that empties, whole volleys come at
            # once. With a clear margin below the line their queue is gone in a tenth of a second, at 95 % it would take most of one.
            d.rate = max(d.min, min(d.rate, 0.8 * d.cap) if fresh and min(fresh) > self.e["bloat_threshold_ms"] else 0.8 * d.cap)
            d.drain_until = now + 0.1
            return True
        if d is self.up:
            # while it emptied we sent a known, steady rate: how fast it fell is the best reading of the line
            # (only for a queue well above the noise of the samples, and never above the rate that made it grow)
            xs = [(t, x) for t, x in d.deltas if t > d.drain_t0 + 0.05 and x > 3.0] if not self._either(d, d.drain_t0) else []
            if len(xs) >= 2 and xs[-1][0] - xs[0][0] >= 0.09 and xs[0][1] - xs[-1][1] > 25.0:
                fall = (xs[0][1] - xs[-1][1]) / (xs[-1][0] - xs[0][0]) / 1000.0
                if fall < 0.85:
                    d.cap = min(d.over, max(0.7 * d.cap, min((3.0 if xs[-1][0] - xs[0][0] >= 0.2 else 1.6) * d.cap, d.rate / (1.0 - fall))))
        if fresh and min(fresh) > self.e["bloat_threshold_ms"]:
            falls = -(self._slope(d, now, max(d.drain_t0 + 0.05, now - 0.6)) or 0.0)
            if falls > 0.05:                                       # not empty yet, but on its way: go on, or the rest stays for seconds
                d.drain_until = now + min(0.5, min(fresh) / 1000.0 / falls)
                return True
        d.drain_until = 0.0
        if d.ep_t0 and d.ep_cap is None:
            d.ep_cap = d.cap
        d.rate = min(d.max, max(d.min, self._settle_at(d)))
        d.deltas.clear()                                           # the samples of the old queue say nothing now
        d.hold_decrease_until = now + self.e["bloat_window_ms"] / 1000.0
        d.hold_increase_until = now + 1.0
        d.climb = 0
        d.last_bloat = now
        if d.told_t < d.fall_t:            # (what was read while a full line fell is often too low, the senders had stalled: try it, once)
            d.told_t = now if d.noise <= 1.5 and not self._unsteady(now) else d.fall_t
        d.trial_until = now + 2.5
        d.state = "settle"
        return False

    def _settle_at(self, d: Direction, cap: float | None = None) -> float:
        """Just below the line's speed; with more air while calls or games come first (`calm`), the router is the limit, or somebody is live
        on a line that jitters (a small queue shows late there, and senders make one whenever they look for more themselves)."""
        air = self.calm or d.by_router or self.live and d.noise > 1.5
        return (min(self.e["settle_fraction"][d.name], 0.90) if air else self.e["settle_fraction"][d.name]) * (cap or d.cap)

    HELD_MS = 40.0

    def _short(self, d: Direction, now: float) -> bool:
        """A call waits in our own queue: it is we who hold it back, and not the line. (Upstream a bad second can leave less than the
        camera needs.) Then a fifth more at every look, until it does not wait any more or the line answers with a delay. Where the
        line really is that slow, the wait before the next try grows to four seconds."""
        if d.short_n < 2 or not d.climb and now - d.last_bloat < 0.5 * 2 ** min(d.cap_n, 3) or self.trips and self._looks(self._other(d)):
            return False
        d.from_cap = d.climb and d.from_cap or d.cap or d.rate
        d.climb, d.rate = max(d.climb, self.TOLD) + 1, min(d.max, 1.2 * d.rate)
        if d.rate > 1.15 * d.from_cap:
            d.cap, d.cap_n = None, 0
        return True

    def _climb(self, d: Direction, now: float) -> None:
        """Loaded and no queue: look for more. Below the known line speed go there at once; at it, wait (longer each
        time the speed is confirmed: a line that never changes is left alone), then push past it, slowly at first.
        In a calm hour nobody looks for more: finding the limit means making a small queue. But a line that has just
        lost a good part of its speed will probably get it back, and then the home should have it: keep looking."""
        e = self.e
        fell = d.fell(now)
        if (not d.cap or d.rate >= 0.99 * self._settle_at(d)) and self._short(d, now):
            return
        if d.cap:
            top = self._settle_at(d)
            if self.calm and not fell:
                d.climb = 0
                d.rate = min(top, d.rate + max(0.0, 0.25 * (top - d.rate)))
                return
            unsteady = self._unsteady(now) and not self.calm and not self.live
            if d.rate < top * 0.99 and not unsteady:
                d.rate = min(top, d.rate + max(0.25 * (top - d.rate), 0.01 * top))
                return
            # (where the delay jitters, each look costs a call half a second with 50 ms more: then not every eight seconds)
            most = 1 if (self.on_backup or fell) and not (self.live and d.noise > 1.5) else 3
            n = min(d.cap_n, most) if not d.by_router else 0 if now - self.core_room_t > 3.0 else 4
            told = d.told_t >= max(d.last_bloat, now - 10.0)
            if unsteady:                   # (what we knew of it is worth little by now: at least that much, and on)
                d.rate = max(d.rate, top)
                told = told or now - d.last_bloat >= 0.8
            if d.climb == 0 and now - d.last_bloat < e["patience_s"] * 2 ** n and not told:
                return
            if d.work < 0.5:
                d.climb = 0                                        # a piece of a film is no lack of speed: nobody would gain by it
                return
            d.from_cap = d.climb and d.from_cap or d.cap
            jitters = d is self.down and self.came is not None and d.noise > 1.5
            if jitters:                    # (there a missing queue proves little, but what comes does: so far the line carries it)
                d.cap = max(d.cap, min(d.rate, self.came[1]))
            if d.rate > 1.15 * d.from_cap and (self.came[1] > 1.15 * d.from_cap if jitters else d.busy * d.rate > d.cap):
                d.cap, d.cap_n = None, 0                           # well past it without a queue: the line got faster
                d.news.append(now)
                if fell:                                           # (as a whole, probably: the other direction need not wait)
                    (self.up if d is self.down else self.down).told_t = now
        if d.noise > 1.5 and not (d.load >= 0.9 or d is self.down and self._brought(d) >= 0.9 * self._let(d)):
            return          # nobody uses up what is allowed already: more would teach nothing, and here a queue shows late behind the jitter
        o = self._other(d)
        if self.trips and self._looks(o) and (o.doubt and o.doubt["steps"] or (o.climb, o is self.down) > (d.climb, d is self.down)):
            d.climb = 0            # one after the other, or a queue would not tell whose it is (and when both have begun, who is further goes on)
            return
        d.climb = max(d.climb, self.TOLD if d.cap and told else 0) + 1
        most = 2.0 * e["climb_max"] if fell and d.cap is None or self._unsteady(now) and not self.live else e["climb_max"]       # (it is coming back: do not take ten seconds over it)
        if d.cap and d.noise > 1.5 and not told:
            most = 0.3 * most                                      # (the queue will show late: do not be far over the line when it does)
        d.rate = min(d.max, d.rate * (1.0 + min(most, e["climb_start"] * 1.2 ** d.climb)))
        if d.rate >= d.max:
            # At the top there is nothing left to look for, and a moment of delay is only somebody's burst. A line that
            # carries all this is not as slow as an earlier queue made it look.
            d.top_n += 1
            d.climb = 0
            if d.top_n >= 5 and d.cap and min(d._loads) * d.rate > d.cap:
                d.cap, d.cap_n = None, 0
        else:
            d.top_n = 0

    # ------------------------------------------------------------------ the router at its own limit
    # When moving packets fills a processor core, they pile up before our queues can put them in order. The router is the
    # slow line then, one whose speed changes with everything else it does. A queue at that moment says nothing about the
    # provider's line, and looking for more every few seconds would only make the next one: so settle a tenth below, and
    # look for more when the core has room again, or seldom.
    def processor(self, now: float, packets: float) -> None:
        """Once a second. `packets`: the part of its time that the busiest core spent moving packets."""
        if packets >= self.e["core_full"]:
            self.core_full_t = now
            for d in (self.down, self.up):
                d.by_router = d.by_router or now - d.last_bloat < 3.0            # (the queue of a moment ago, too)
        self.core_room_t = now if packets >= self.e["core_room"] else self.core_room_t

    def _loaded(self, achieved_down_kbit: float, achieved_up_kbit: float, since: float) -> None:
        for d, a in ((self.down, achieved_down_kbit), (self.up, achieved_up_kbit)):
            d.usual += (d.achieved - d.usual) * (1.0 - math.exp(-since / 10.0))        # (without what just came)
            d.achieved = a
            d.load = a / d.rate if d.rate > 0 else 0.0
            d._loads.append(d.load)
            d._looks.append((since, a))
            d._busy.append((self._ticked, d.load))
            d._rates.append((self._ticked, d.rate))
            d.busy = max(x for t, x in d._busy if self._ticked - t <= 0.8)
            if d.load >= 0.8:
                d.full, d.full_t = a, self._ticked
            d.work += (d.load - d.work) * (1.0 - math.exp(-since))
            d.work_t = self._ticked if d.work >= 0.5 else d.work_t

    def watch(self, now: float, achieved_down_kbit: float, achieved_up_kbit: float) -> None:
        """Measure and learn nothing: for the no-QoS test window, whose queues say nothing about our own rates."""
        self._ticked = now
        self._loaded(achieved_down_kbit, achieved_up_kbit, 0.2)
        if not self.enabled:
            return
        if self.prober is not None:
            keep = dict(self.baseline)
            self.ingest(self.prober.drain())
            self.baseline.update({k: min(v, self.baseline[k]) for k, v in keep.items()})     # a queue is not the path
            self.prober.expect(self.baseline, 1e9)       # nobody has to wake up early
            self.blind = now - self.last_sample_t > 2.0
        for d in (self.down, self.up):
            self._bloated(d, now)                  # (brings the delay reading up to date)
            d.state = "off"

    def resume(self, now: float) -> None:
        """Shaping has just come back (a test window ended, or it was repaired): what the delay showed meanwhile was not
        our doing, and the counters start at zero."""
        for d in (self.down, self.up):
            d.forget()
            d.hold_decrease_until = now + 0.8
            d.last_bloat = now

    # ------------------------------------------------------------------ silence
    # Silence while we push traffic may be our own queue: at a switch to a phone's 4G its buffer held more than the probes wait for. So we
    # hold back (see tick). But some networks let none of our questions through, no ping, no DNS and no connection to those addresses.
    # When downloads go on coming after three seconds at the least that we allow, it was no queue. Then the speed goes back to what it was
    # and stays there, as with ordinary QoS; and whether the internet works shows in what arrives.
    def _least(self, d: Direction) -> float:
        # (on the backup line the plan's share is no floor at all: 30 % of a 40 Mbit/s fibre plan is
        # 12 Mbit/s, more than many phones' 4G upload, so the back-off has to be free to go to d.min)
        return d.min if self.on_backup else max(d.min, d.base * self.e.get("blind_floor_fraction", 0.3))

    def _nobody(self, now: float) -> None:
        """Nobody has ever answered on this line."""
        ds = (self.down, self.up)
        self._before = self._before or {d.name: d.rate for d in ds}
        busy = [d for d in ds if d.busy >= self.e.get("blind_backoff_load", 0.5)]
        self._least_t = (self._least_t or now) if busy and all(d.rate <= 1.01 * self._least(d) for d in busy) else 0.0
        if self._least_t and now - self._least_t >= 3.0 and now - self.works_t < 1.0:
            self.deaf = True
            for d in ds:
                d.rate = min(d.base, max(d.rate, self._before[d.name]))
            self.emit("estimator", "nobody answers our delay probes on this line (no ping, no DNS, no connection), although the internet works: the speed "
                                   f"stays at {self.down.rate / 1000:.1f}/{self.up.rate / 1000:.1f} Mbit/s, and a slower line will not be noticed", "warn")

    @property
    def online(self) -> bool:
        """Does the internet work? Somebody answers; or nobody ever has on this line, and downloads came in the last ten minutes."""
        return not self.blind or not self.heard and self._ticked - self.works_t < 600.0

    def tick(self, now: float, achieved_down_kbit: float, achieved_up_kbit: float) -> tuple[float, float]:
        since, self._ticked = min(2.0, max(0.0, now - self._ticked)), now
        self._since = since
        self._grew, self._queued = (self.queued["down"] - self._queued) * 0.008 / max(0.02, since), self.queued["down"]
        self._loaded(achieved_down_kbit, achieved_up_kbit, since)
        if not self.enabled:
            return self.down.rate, self.up.rate
        if self.prober is not None:
            new, got = self.prober.drain(), self.prober.arrivals()
            self.came = None
            if got is not None and not self._counter_jumps(got):
                self.meter(got)
            self.ingest(new)
            self.prober.expect(self.baseline, self.e["surge_ms"])
        blind = now - self.last_sample_t > 2.0
        if blind != self.blind:
            self.blind = blind
            self._before = {d.name: d.rate for d in (self.down, self.up)} if blind else {}
            self.emit("estimator", "reflectors silent: holding rates at or below base (blind mode)" if blind
                      else "reflectors responding again", "warn" if blind else "info")
        self.works_t = now if (achieved_down_kbit if self.outside is None else self.outside) > 10.0 else self.works_t
        if blind and self.heard and now - self.last_sample_t > 30.0 and now - self.works_t < 1.0:
            # no queue and no outage lasts for half a minute of downloads: this network has begun to drop our questions, or it is another one
            self.heard = False
            if self.prober is not None:
                self.prober.forget()
        if blind and not (self.heard or self.deaf):
            self._nobody(now)
        e = self.e
        for d in (self.down, self.up):
            old, old_state = d.rate, d.state
            if blind and self.deaf:
                d.state = "blind"
                continue
            if blind:
                # Silence while we are pushing traffic is not "no news". In the full-system emulation, a failover
                # from fibre to a phone's 4G left the shaper at the fibre rate; the 4G modem's 300 ms buffer filled,
                # the probes timed out, and holding the rate kept it full for ~40 s. So: loaded and blind -> back
                # off (towards what actually got through), every 2 s, down to a floor; idle and blind -> hold.
                floor = self._least(d)
                if d.load >= e.get("blind_backoff_load", 0.5) and now >= d.hold_decrease_until and d.rate > floor:
                    target = min(d.rate, d.base) * (1.0 - e.get("blind_backoff", 0.3))
                    if d.achieved > 0:
                        target = min(target, max(floor, 0.9 * d.achieved))
                    d.rate = max(floor, target)
                    d.hold_decrease_until = now + 2.0
                    d.hold_increase_until = now + e["increase_hold_ms"] / 1000.0
                    d.last_bloat = now
                    d.state = "blind-backoff"
                    self.decisions += 1
                    self.emit("estimator", f"{d.name}: reflectors silent under load -> rate {old / 1000:.1f} -> "
                                           f"{d.rate / 1000:.1f} Mbit/s", "warn")
                else:
                    d.rate = min(d.rate, d.base)
                    d.state = "blind"
                continue
            d.read, d.met, d.short_n = 0.0, None, d.short_n + 1 if self.held[d.name] >= self.HELD_MS else 0
            if self._not_ours(d, now):
                continue
            if d is self.down and d.cap and self.came is not None and self.came[1] > 1.1 * max(d.cap, self._let(d)) and not d.drain_until \
                    and not d.by_router:
                if self.came[1] > 1.15 * d.cap:
                    d.news.append(now)
                d.cap, d.cap_n = min(d.max, self.came[1]), 0               # nobody can send more over a line than it carries
            elif d is self.down and d.cap and self.came is not None and not d.drain_until and not d.by_router and self._unsteady(now) \
                    and d.full_t >= now - 1.0 and self.came[0] > 1.1 * max(d.cap, self._let(d)):
                d.cap, d.cap_n = min(d.max, 0.95 * self.came[0]), 0        # (here a moment has to do: what waited while it stood still comes as fast as it can)
            new = [x for t, x in d.deltas if t > now - 0.5][-3:]
            if len(new) == 3 and max(new) < -max(3.0, 1.5 * d.noise) and d.fell(now):
                self.down.told_t = self.up.told_t = now        # the way is shorter again: the line we had before is back, probably
            bloat = self._bloated(d, now)
            if not (bloat and now >= d.hold_decrease_until) and self._doubted(d, now) or self._queue_or_path(d, now):
                continue
            if d.drain_until:
                if self._draining(d, now):
                    continue
                bloat = False
            if bloat and now >= d.hold_decrease_until:
                d.was = (now, *(d.was[1:] if d.was else (d.rate, d.cap, d.cap_n)))
                if now - d.back_t < 1.0:
                    d.again = d.again[-3:] + [now]
                if d.read or d.achieved >= max(d.min, 0.1 * d.rate) or d.delta >= e["deep_queue_ms"] and d.achieved >= 0.5 * d.min:
                    # (a deep queue while we push little: the line itself got much slower, e.g. a failover)
                    d.over = d.rate
                    cap = min(d.rate, max(d.min, d.read or self._line_speed(d, now)))
                    if d.early:            # (what went through without a queue half a second ago, the line can carry)
                        cap = max(cap, 0.9 * min(1.0, d.busy) * d.earlier(now))
                    d.cap_n = d.cap_n + 1 if d.cap and abs(cap - d.cap) <= 0.07 * d.cap else 0
                else:
                    cap = d.over = d.rate      # a queue with almost no traffic of ours: a gentle cut
                bloat_t = d.last_bloat
                self._drain(d, now, cap)
                self._wonder(d, now, bloat_t)
                d.hold_decrease_until = d.drain_until
            elif bloat:
                d.last_bloat = now
                d.state = "bloat"
            elif d.load >= e["high_load"] and now >= d.hold_increase_until - (0.5 if d.short_n >= 2 else 0.0):
                d.carried(now)
                self._climb(d, now)
                d.state = "high"
            elif d.load < e["low_load"]:
                # drift back toward the plan rate only when no queue formed recently: right after a bloat or
                # a re-baseline the plan rate may no longer be the line's (a 4G backup), so only load-driven
                # probing ("high") may raise the rate then
                # (and for five minutes it does not go past the line speed the last queue showed. The plan is the main line's: of a
                # phone's 4G it says nothing, so there it stays as fast as it was)
                if now - d.last_bloat >= e.get("drift_quiet_s", 30.0):
                    if d.cap and now - d.last_bloat > 300.0:
                        d.cap, d.cap_n = None, 0
                    goal = min(d.base, e["settle_fraction"][d.name] * d.cap) if d.cap else d.rate if self.on_backup else d.base
                    if goal > d.rate or d.rate > d.base:
                        d.rate += (goal - d.rate) * (1.0 - 0.9 ** since)          # (a tenth of the way each second)
                d.climb = 0
                d.state = "idle" if d.load < 0.1 else "low"
            else:
                d.state = "high" if d.load >= e["high_load"] else "low"
            if d.state != old_state and d.state == "bloat":
                self.decisions += 1
                cut = f"rate {old / 1000:.1f} -> {d.rate / 1000:.1f} Mbit/s"
                if d.met:
                    said = f"{d.met[0]} bursts met a queue (up to +{d.met[1]:.0f} ms) on a line that was hardly used -> {cut}"
                elif d.delta > e["bloat_threshold_ms"] or not d.cap:
                    said = f"bufferbloat (+{d.delta:.0f} ms) at load {d.load:.2f} -> {cut}"
                elif d.climb:                          # (not trouble: this is how it finds out)
                    said = f"looked for more: from {old / 1000:.1f} Mbit/s on the delay grows, so the line still carries about {d.cap / 1000:.1f}"
                else:
                    said = f"a short queue: the line carries about {d.cap / 1000:.1f} -> {cut}"
                self.emit("estimator", f"{d.name}: {said}", "info")
        return self.down.rate, self.up.rate

    def path_changed(self, now: float, why: str, start_kbit: dict | None = None,
                     backup: bool | None = None, at: str | None = None, was: str | None = None) -> None:
        """The WAN path changed under us (another gateway: the cable moved to a 4G bridge, or back). The old
        baselines describe the old path and the old rate its capacity: forget both, restart low and let load
        find the new capacity (bloat cuts, load-driven increases).

        `start_kbit` ({"down", "up"}) lowers the restart further: the failover watcher passes a phone-safe rate
        for the 4G backup, because the plan-based restart (30 % of a fibre plan) can still be more than a phone's
        4G upload, and its buffer then holds seconds of queue. `backup` says whether the new path is the backup
        line (None: unchanged).

        A line that was in use before restarts at what it carried then without a queue: the main line within a day, one
        known only by its gateway (`at`, coming from `was`) at four fifths of that within an hour."""
        old = was or ("backup" if self.on_backup else "main")
        self.lines[old] = {d.name: (d.best, d.best_t) for d in (self.down, self.up)}
        if backup is not None:
            self.on_backup = bool(backup)
        known = self.lines.get(at or ("backup" if self.on_backup else "main"), {}) if at or not self.on_backup else {}
        share, age = (1.0, 86400.0) if backup is False else (0.8, 3600.0)
        if at is None and backup is None:
            known = {}
        if not self.enabled:
            return
        self.path_t = now
        self.heard, self.deaf, self._before, self._least_t, self.works_t = False, False, {}, 0.0, -1e9
        self.baseline.clear()
        self.last_delta.clear()
        self.last_raw.clear()
        self._apart.clear()
        if self.prober is not None:
            self.prober.forget()
        frac = self.e.get("path_change_fraction", 0.3)
        for d in (self.down, self.up):
            d.rate = max(d.min, d.base * frac)
            if start_kbit and start_kbit.get(d.name):
                d.rate = max(d.min, min(d.rate, float(start_kbit[d.name])))
            d.best, d.best_t = known.get(d.name, (0.0, -1e9))
            d.fell_t = -1e9
            if now - d.best_t < age:
                d.rate = min(d.base, max(d.rate, share * d.best))
            d.cap, d.cap_n = None, 0
            d.forget()
            d.last_bloat = now
            d.hold_increase_until = now + self.e["increase_hold_ms"] / 1000.0
            d.state = "path-change"
        self.decisions += 1
        self.emit("estimator", f"WAN path changed ({why}): baselines re-learned, rates restart at "
                               f"{self.down.rate / 1000:.1f}/{self.up.rate / 1000:.1f} Mbit/s", "warn")

    def info(self) -> dict:
        def dd(d: Direction):
            return {"rate_kbit": round(d.rate), "achieved_kbit": round(d.achieved), "load": round(d.load, 3),
                    "state": d.state, "delay_delta_ms": round(d.delta, 2), "rebaselines": d.rebaselines, "jitter_ms": round(d.jitter, 2), "min_kbit": round(d.min),
                    "max_kbit": round(d.max), "line_kbit": round(d.line) if d.line else None, "line_seen": d.cap_n + 1 if d.line else 0, "router_kbit": round(d.cap) if d.cap and d.by_router else None, "base_kbit": round(d.base), "nominal_kbit": round(d.nominal)}
        return {"enabled": self.enabled, "blind": self.blind, "online": self.online, "deaf": self.deaf, "on_backup": self.on_backup,
                "down": dd(self.down), "up": dd(self.up),
                "baselines_ms": {f"{k[0]}/{k[1]}": round(v, 2) for k, v in self.baseline.items()},
                "reflectors": self.prober.info() if self.prober else {}, "samples": self.samples_total}
