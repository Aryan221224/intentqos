#!/usr/bin/env python3
"""How many instructions a packet costs: forwarding alone, counting, packet rules, queues. Counted, not timed (iprof.c).

    instructions.py --router 'CMD {}' --dir DIR [--seconds 8] [--symbols KERNEL-DEBUG-DIR] SETUP [SETUP...]
    instructions.py ... --engine                 IntentQoS as it is running now, per second and per packet

CMD runs a shell command on the router and prints its output ({} = the command, quoted), DIR is the plugin's directory.
A download has to run through the router meanwhile (shaper_cpu.py --serve and --load). SETUP, IntentQoS stopped:
    none            forwarding alone
    ring            the packet-ring helper           kernel         the counter inside the kernel
    rules           the packet rules (needs connections to port 5299)
    cake@M tree@M fq@M     CAKE | class tree with CAKE leaves | class tree with fq_codel leaves, at M Mbit/s
With --symbols (kernel-debug.tar.zst of the same OpenWrt build, unpacked), the last two setups are compared by function.
"""
from __future__ import annotations

import argparse
import bisect
import collections
import os
import shlex
import struct
import subprocess
import time

LAN, WAN, LIB = "br-lan", "eth0", "/usr/lib/intentqos"
STAT = f"/sys/class/net/{LAN}/statistics"
SHAPE = f'''import sys; sys.path.insert(0, "{LIB}")
from intentqos import config, daemon, enforce
kind, mbit = sys.argv[1], float(sys.argv[2])
c = config.load(None, {{"link": {{"down_mbit": mbit, "up_mbit": 20}}, "interfaces": {{"lan": "{LAN}", "wan": "{WAN}"}}, "enforce": {{"host_fair": kind == "tree"}}}})
b = (enforce.CakeBackend if kind == "cake" else enforce.HtbBackend)("{LAN}", "{WAN}", c)
b.setup(daemon.decide(c, {{"down": mbit * 1000, "up": 20000}}, daemon._zero_demand(), []))
'''
RULES = f'''import re, sys; sys.path.insert(0, "{LIB}")
from intentqos import config, enforce
c = config.load(None, {{"interfaces": {{"lan": "{LAN}", "wan": "{WAN}"}}}})
m = enforce.FlowMarker(enforce.HtbBackend("{LAN}", "{WAN}", c), c, []); m.setup()
want = {{}}
for x in open("/proc/net/nf_conntrack"):
    f = dict(re.findall(r"(src|dst|sport|dport)=(\\S+)", x)[:4])
    if f.get("dport") == "5299":
        want[(f["src"], f["dst"], 6, int(f["sport"]), 5299)] = 4
m.sync(want)
'''
ROLL = '''import subprocess, sys, time
p = subprocess.Popen(sys.argv[1:], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
while True:
    p.stdin.write("R\\n"); p.stdin.flush()
    while p.stdout.readline()[0] != "E":
        pass
    time.sleep(0.5)
'''


class Router:
    def __init__(self, how: str, plugin: str):
        self.how, self.plugin = how, plugin

    def on(self, cmd: str) -> str:
        return subprocess.run(self.how.replace("{}", shlex.quote(cmd)), shell=True, capture_output=True, text=True, timeout=300).stdout    # nosec B602 -- the caller's own command

    def packets(self) -> list[int]:
        """Packets to and from the home, and bytes to it."""
        return [int(x) for x in self.on(f"cat {STAT}/tx_packets {STAT}/rx_packets {STAT}/tx_bytes").split() if x.isdigit()][-3:]

    def snap(self) -> tuple[dict, float]:
        out = os.path.join(self.plugin, "out")
        if os.path.exists(out):
            os.unlink(out)
        open(os.path.join(self.plugin, "snap"), "w").close()
        while not os.path.exists(out):
            time.sleep(0.01)
        d = collections.Counter()
        for ln in open(out):
            a, n = ln.split()
            if a != "total":
                d[int(a, 16)] += int(n)
        return d, time.monotonic()

    def during(self, seconds: float) -> tuple[dict, float, float, float]:
        """Instructions by address, seconds, packets, Mbit/s."""
        p, t0 = self.packets(), time.monotonic()
        (a, s), _ = self.snap(), time.sleep(seconds)
        b, e = self.snap()
        q, t1 = self.packets(), time.monotonic()
        n = (q[0] - p[0] + q[1] - p[1]) * (e - s) / (t1 - t0)
        return {k: v - a.get(k, 0) for k, v in b.items() if v > a.get(k, 0)}, e - s, n, (q[2] - p[2]) * 8 / 1e6 / (t1 - t0)

    def clean(self) -> None:
        self.on("for p in $(pgrep -f iq_roll.py); do kill $p; done; killall iq-capture; nft delete table inet intentqos;"
                f"tc qdisc del dev {LAN} root; tc qdisc del dev {WAN} root")

    def setup(self, kind: str) -> None:
        self.clean()
        count = f"/usr/sbin/iq-capture -i {LAN} -n $(ip -4 -o addr show {LAN} | awk '{{print $4}}' | head -1)"
        if kind in ("ring", "kernel"):
            extra = f" -e {LIB}/iq-flow.bpf.o" if kind == "kernel" else ""
            self.on(f"(setsid python3 /tmp/iq_roll.py {count}{extra} >/dev/null 2>&1 &) ; sleep 5")
        elif kind == "rules":
            self.on("python3 /tmp/iq_rules.py")
        elif "@" in kind:
            self.on("python3 /tmp/iq_shape.py " + kind.replace("@", " "))
        elif kind != "none":
            raise SystemExit(f"unknown setup {kind}")


class Names:
    """Functions of the kernel and its modules, from the debug files of the same build (no KASLR in the emulated machine)."""

    def __init__(self, root: str, modules: str):
        self.syms, self.ranges = [], []
        for ln in subprocess.run(["nm", "-n", f"{root}/vmlinux"], capture_output=True, text=True).stdout.splitlines():
            f = ln.split()
            if len(f) == 3 and f[1] in "tTwW" and not f[2].startswith("$"):
                self.syms.append((int(f[0], 16), f[2]))
        self.ranges.append((self.syms[0][0], self.syms[-1][0]))
        for ln in modules.splitlines():
            f = ln.split()
            if len(f) >= 6 and f[5].startswith("0x"):
                path = next((p for p in (f"{root}/modules/{n}.ko" for n in (f[0], f[0].replace("_", "-"))) if os.path.exists(p)), None)
                if path:
                    self._module(path, f[0], int(f[5], 16))
        self.syms.sort()
        self.keys = [a for a, _ in self.syms]

    def _module(self, path: str, name: str, base: int) -> None:
        d = open(path, "rb").read()
        off, (n, sx) = struct.unpack_from("<Q", d, 40)[0], struct.unpack_from("<HH", d, 60)
        sec = [struct.unpack_from("<IIQQQQIIQQ", d, off + 64 * i) for i in range(n)]
        at, pos = {}, 0
        for i, s in enumerate(sec):
            title = d[sec[sx][4] + s[0]:d.index(b"\0", sec[sx][4] + s[0])]
            if s[2] & 6 == 6 and not title.startswith(b".init"):          # code that stays: in the order of the file
                pos = (pos + max(1, s[8]) - 1) & -max(1, s[8])
                at[i] = base + pos
                pos += s[5]
        self.ranges.append((base, base + pos))
        for ln in subprocess.run(["readelf", "-sW", path], capture_output=True, text=True).stdout.splitlines():
            f = ln.split()
            if len(f) >= 8 and f[3] == "FUNC" and f[6].isdigit() and int(f[6]) in at:
                self.syms.append((at[int(f[6])] + int(f[1], 16), f"{f[7]} [{name}]"))

    def of(self, a: int) -> str:
        if a == 0:
            return "programs"
        if not any(x <= a <= y for x, y in self.ranges):
            return "BPF programs"
        return self.syms[bisect.bisect_right(self.keys, a) - 1][1]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--router", required=True)
    ap.add_argument("--dir", required=True)
    ap.add_argument("--seconds", type=float, default=8.0)
    ap.add_argument("--symbols")
    ap.add_argument("--top", type=int, default=30)
    ap.add_argument("--engine", action="store_true")
    ap.add_argument("setups", nargs="*")
    a = ap.parse_args()
    r, kept, base = Router(a.router, a.dir), [], None
    for name, text in (("roll", ROLL), ("rules", RULES), ("shape", SHAPE)) if a.setups else ():
        r.on(f"cat > /tmp/iq_{name}.py <<'END'\n{text}END")
    for k in ["as it is"] if a.engine else a.setups:
        if not a.engine:
            r.setup(k)
            time.sleep(4)
        d, dt, n, mbit = r.during(a.seconds)
        prog, all_ = d.get(0, 0), sum(d.values())
        per = (all_ - prog) / n if n > 100 * dt else 0.0
        base = per if base is None else base
        kept.append((k, d, n))
        print(f"{k:12s} {mbit:5.0f} Mbit/s {n / dt / 1000:6.1f} k packets/s   {all_ / dt / 1e6:7.1f} M instructions/s"
              + (f"   per packet: kernel {per:6.0f} ({per - base:+6.0f}), programs {prog / n:5.0f}" if per else ""), flush=True)
    if not a.engine:
        r.clean()
    if a.symbols and len(kept) >= 2:
        names = Names(a.symbols, r.on("cat /proc/modules"))
        (ka, da, na), (kb, db, nb) = kept[-2:]
        fa, fb = collections.Counter(), collections.Counter()
        for d, c, n in ((da, fa, na), (db, fb, nb)):
            for x, v in d.items():
                c[names.of(x)] += v / n
        print(f"\n{'more':>7s} {ka[:9]:>9s} {kb[:9]:>9s}  function")
        for f in sorted(set(fa) | set(fb), key=lambda f: -abs(fb[f] - fa[f]))[:a.top]:
            print(f"{fb[f] - fa[f]:+7.0f} {fa[f]:9.0f} {fb[f]:9.0f}  {f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
