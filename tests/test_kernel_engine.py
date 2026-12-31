"""Kernel flow engine (router/iq-flow.bpf.c + iq-capture -e) against the packet-ring helper, in network namespaces.

Needs root, clang, gcc and `ip netns`; skipped otherwise. The helper loads and attaches its programs itself: it is
started without a PATH here, so that it cannot have help from tc. Emulation only: veth
pairs and a Linux bridge on this machine's kernel, not router hardware.

    sudo python3 -m unittest tests.test_kernel_engine -v
"""
from __future__ import annotations

import os
import pickle
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TAG = f"k{os.getpid() % 10000}"
C, RT, S = f"{TAG}c", f"{TAG}r", f"{TAG}s"


def ns(n, *cmd, **kw):
    return subprocess.run(["ip", "netns", "exec", n, *cmd], capture_output=True, text=True, **kw)


def usable() -> str | None:
    if os.geteuid() != 0:
        return "needs root"
    for tool in ("clang", "gcc", "tc", "ip"):
        if not shutil.which(tool):
            return f"needs {tool}"
    if subprocess.run(["ip", "netns", "add", f"{TAG}probe"], capture_output=True).returncode:
        return "cannot create network namespaces"
    subprocess.run(["ip", "netns", "del", f"{TAG}probe"], capture_output=True)
    return None if bpf_allowed() else "this machine refuses to load any BPF program"


def bpf_allowed() -> bool:
    """Can a two-instruction BPF program be loaded here at all? Some sandboxes run as root but refuse bpf(2)."""
    import ctypes
    import platform
    nr = {"x86_64": 321, "aarch64": 280}.get(platform.machine())
    if nr is None:
        return True                                     # unknown machine: let the real test decide
    libc = ctypes.CDLL(None, use_errno=True)
    prog = (ctypes.c_uint64 * 2)(0x00000000000000B7, 0x0000000000000095)          # r0 = 0; exit
    lic = ctypes.create_string_buffer(b"GPL")
    attr = (ctypes.c_uint64 * 16)()
    attr[0] = 1 | (2 << 32)                             # prog_type = SOCKET_FILTER, insn_cnt = 2
    attr[1] = ctypes.addressof(prog)
    attr[2] = ctypes.addressof(lic)
    fd = libc.syscall(nr, 5, ctypes.byref(attr), 48)    # BPF_PROG_LOAD
    if fd < 0:
        return False
    os.close(fd)
    return True


WHY = usable()


@unittest.skipIf(WHY, WHY or "")
class KernelEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        inc = f"/usr/include/{os.uname().machine}-linux-gnu"
        cls.obj = os.path.join(cls.tmp, "iq-flow.bpf.o")
        cls.helper = os.path.join(cls.tmp, "iq-capture")
        r = subprocess.run(["clang", "-O2", "-target", "bpfel"] + (["-I", inc] if os.path.isdir(inc) else []) +
                           ["-c", os.path.join(ROOT, "router", "iq-flow.bpf.c"), "-o", cls.obj], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        r = subprocess.run(["gcc", "-O2", "-o", cls.helper, os.path.join(ROOT, "router", "iq-capture.c")],
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        for n in (C, RT, S):
            subprocess.run(["ip", "netns", "add", n], check=True)
            ns(n, "ip", "link", "set", "lo", "up")
        sh = lambda *a: subprocess.run(a, check=True, capture_output=True)   # noqa: E731
        sh("ip", "link", "add", "c0", "netns", C, "type", "veth", "peer", "name", "lan0", "netns", RT)
        sh("ip", "link", "add", "s0", "netns", S, "type", "veth", "peer", "name", "wan0", "netns", RT)
        for n, cmds in ((C, ["addr add 10.78.1.2/24 dev c0", "link set c0 up", "route add default via 10.78.1.1"]),
                        (S, ["addr add 10.78.2.2/24 dev s0", "link set s0 up", "route add default via 10.78.2.1"]),
                        (RT, ["link add brl type bridge", "link set lan0 master brl", "addr add 10.78.1.1/24 dev brl",
                              "link set lan0 up", "link set brl up", "addr add 10.78.2.1/24 dev wan0", "link set wan0 up"])):
            for c in cmds:
                r = ns(n, "ip", *c.split())
                assert r.returncode == 0, (c, r.stderr)
        ns(RT, "sysctl", "-qw", "net.ipv4.ip_forward=1")
        for c in ("qdisc add dev brl root handle 1: htb default 30 r2q 100",
                  "class add dev brl parent 1: classid 1:10 htb rate 100mbit",
                  "class add dev brl parent 1: classid 1:30 htb rate 100mbit"):
            ns(RT, "tc", *c.split())
        cls.srv = subprocess.Popen(["ip", "netns", "exec", S, sys.executable, "-c",
                                    "import socket,time\ns=socket.socket();s.setsockopt(1,2,1);s.bind(('0.0.0.0',5001));"
                                    "s.listen();c,_=s.accept();b=b'x'*65536;e=time.time()+8\n"
                                    "while time.time()<e:\n  try: c.send(b);time.sleep(0.004)\n  except OSError: break"])
        time.sleep(0.3)

    @classmethod
    def tearDownClass(cls):
        cls.srv.kill()
        for n in (C, RT, S):
            subprocess.run(["ip", "netns", "del", n], capture_output=True)
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def helper_proc(self, *extra):
        p = subprocess.Popen([shutil.which("ip"), "netns", "exec", RT, self.helper, *extra, "-i", "brl", "-n", "10.78.1.0/24"],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1,
                             env={"PATH": "/nowhere"})
        for f in (p.stdin, p.stdout, p.stderr):
            self.addCleanup(f.close)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        return p

    CLASSES = "P 0 65552 255 65552 255 65584 255 65584 255 65584 255\n"
    VERDICT = "M 4 10.78.1.2 10.78.2.2 17 7001 7002 1\n"

    @staticmethod
    def datagrams(n=200):
        """From the internet to the device, sent by the server: a download flow (lan port 7001, far port 7002)."""
        r = ns(S, sys.executable, "-c", "import socket,time\ns=socket.socket(2,2);s.bind(('10.78.2.2',7002))\n"
               f"for i in range({n}): s.sendto(b'x'*900,('10.78.1.2',7001));time.sleep(0.002)")
        assert r.returncode == 0, r.stderr

    def counted(self, p):
        return sum(int(w[17]) for w in self.roll(p) if w[0] == "W" and w[5] == "7001")

    def goes_to(self):
        a = self.classes()
        self.datagrams()
        b = self.classes()
        return max(("1:10", "1:30"), key=lambda c: b[c] - a[c])

    def test_every_kind_of_packet_is_counted_as_the_packet_ring_counts_it(self):
        """The same frames past both counters on one interface: every field of every flow must agree."""
        sys.path.insert(0, ROOT)
        from tests.test_capture_helper import eth6
        from tests.test_innovations import eth_tcp, eth_udp
        rnd, fr = random.Random(7), []
        lan, rem, lan6, rem6 = "192.168.9.20", "198.51.100.7", "fd00:9::20", "2001:db8:7::7"
        tcp_opts = {"none": b"", "ts": None, "sack": b"\x01\x01\x05\x0a" + b"\0" * 8, "syn": None, "odd": None}
        clock = {}
        for i in range(1500):
            up, kind, port = rnd.random() < 0.45, rnd.choice(["tcp"] * 6 + ["udp", "quic", "v6", "vlan", "frag", "opts", "short"]), rnd.randrange(3)
            s, d = (lan, rem) if up else (rem, lan)
            sp, dp = (41000 + port, 443) if up else (443, 41000 + port)
            size, tos = rnd.choice((52, 64, 300, 900, 1201, 1400)), rnd.choice((0, 0, 0, 1, 2, 3, 0xB8, 0x88))
            if kind in ("tcp", "vlan", "opts"):
                how = rnd.choice(["ts"] * 8 + ["none", "sack", "syn", "odd"])
                mine = i // 3 + 1000 * port                     # a clock tick every three frames
                echo = clock.get((port, not up), 0)
                clock[port, up] = mine
                f = eth_tcp(s, d, sp, dp, max(size, 72), seq=rnd.randrange(20) * 1000, ts=(mine, echo), tos=tos, flags=0x10)
                if how in ("syn", "odd"):                       # the stamp elsewhere among the options
                    opts = (b"\x02\x04\x05\xb4\x04\x02" if how == "syn" else b"\x01") + b"\x08\x0a" + struct.pack("!II", mine, echo) + b"\x01\x03\x03\x07"
                    opts += b"\0" * (-len(opts) % 4)
                    f = f[:34 + 12] + bytes([(20 + len(opts)) // 4 << 4, 0x02 if how == "syn" else 0x10]) + f[34 + 14:34 + 20] + opts + b"P" * 8
                elif how != "ts":
                    opts = tcp_opts[how]
                    f = f[:34 + 12] + bytes([(20 + len(opts)) // 4 << 4, 0x10]) + f[34 + 14:34 + 20] + opts + b"P" * 8
                if kind == "opts":                              # IPv4 options in front of TCP
                    f = f[:14] + bytes([0x47]) + f[15:34] + b"\x94\x04\0\0\x01\x01\x01\0" + f[34:]
                if kind == "vlan":
                    f = f[:12] + b"\x81\x00\x00\x05" + f[12:]
            elif kind == "udp":
                f = eth_udp(s, d, sp, 5000 if up else dp, size, first=0x80, tos=tos)
            elif kind == "quic":
                f = eth_udp(s, d, sp, dp, 1200, first=0x40 | (i // 40 % 2) << 5, tos=tos)
            elif kind == "frag":
                f = eth_udp(s, d, sp, dp, size, tos=tos)
                f = f[:20] + b"\x00\xb9" + f[22:]
            elif kind == "short":                               # cut off after the IP header
                f = eth_tcp(s, d, sp, dp, 20, seq=5)[:34]
            else:
                f = eth6(*((lan6, rem6) if up else (rem6, lan6)), rnd.choice(("plain", "hbh", "ah", "frag0", "fragN", "tcp")), sp, dp, size)
            fr.append((up, f if len(f) >= 60 or kind == "short" else f + b"\0" * (60 - len(f))))
        X = f"{TAG}x"
        subprocess.run(["ip", "netns", "add", X], check=True)
        self.addCleanup(subprocess.run, ["ip", "netns", "del", X])
        for c in ("link add iqa type veth peer name iqb", "link set iqa up", "link set iqb up"):
            self.assertEqual(ns(X, "ip", *c.split()).returncode, 0)
        ns(X, "sysctl", "-qw", "net.ipv6.conf.all.disable_ipv6=1")
        got = {}
        ps = {}
        for name, extra in (("ring", ()), ("kernel", ("-e", self.obj))):
            p = ps[name] = subprocess.Popen([shutil.which("ip"), "netns", "exec", X, self.helper, *extra, "-i", "iqb", "-n", "192.168.9.0/24",
                                             "-n", "fd00:9::/64"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
            for f in (p.stdin, p.stdout):
                self.addCleanup(f.close)
            self.addCleanup(p.wait)
            self.addCleanup(p.kill)
            self.roll(p)
        r = subprocess.run(["ip", "netns", "exec", X, sys.executable, "-c",
                            "import socket,sys,pickle,time\nfr=pickle.load(sys.stdin.buffer)\nS={}\n"
                            "for up,dev in ((True,'iqa'),(False,'iqb')):\n  S[up]=socket.socket(17,3);S[up].bind((dev,0))\n"
                            "for up,f in fr: S[up].send(f);time.sleep(0.0007)"], input=pickle.dumps(fr), capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr[-300:])
        time.sleep(0.4)
        for name, p in ps.items():
            got[name] = {tuple(w[1:7]): w for w in self.roll(p) if w[0] == "W"}
        self.assertGreater(len(got["ring"]), 9)
        self.assertEqual(set(got["ring"]), set(got["kernel"]))
        exact = [*range(9, 24), 26, 29, 30, *range(31, 38), 41, 47]      # counts, sizes, SYN/FIN, ECN, DSCP, retransmissions, how many RTTs
        for k, a in got["ring"].items():
            b = got["kernel"][k]
            self.assertEqual([a[i] for i in exact], [b[i] for i in exact], k)
            for i in (38, 42, 48):                                       # sums of round trips, ms
                self.assertAlmostEqual(float(a[i]), float(b[i]), delta=1 + 0.05 * float(a[i]), msg=(k, i))
            self.assertEqual([x for j, x in enumerate(a[50:]) if j % 3], [x for j, x in enumerate(b[50:]) if j % 3], "the first packets")
        self.assertGreater(sum(int(w[37]) + int(w[41]) for w in got["ring"].values()), 100, "round trips were measured")

    def test_the_older_way_to_attach(self):
        """Kernels before 6.6 have no direct attachment: the same programs as filters of the clsact queue."""
        p = self.helper_proc("-x", "-M", "-e", self.obj, "-w", "wan0")
        p.stdin.write(self.CLASSES + self.VERDICT)
        self.assertEqual(self.counted(p), 0)                       # answered: attached
        self.assertEqual(self.goes_to(), "1:10")
        self.assertGreater(self.counted(p), 190)
        self.assertIn("iq_", ns(RT, "tc", "filter", "show", "dev", "lan0", "ingress").stdout)
        p.stdin.write("Q\n")
        p.wait(timeout=5)
        self.assertEqual(ns(RT, "tc", "filter", "show", "dev", "lan0", "ingress").stdout.strip(), "")
        self.assertEqual(self.goes_to(), "1:30")

    def test_nothing_stays_behind_when_it_is_killed(self):
        for way in ((), ("-x",)):
            p = self.helper_proc(*way, "-M", "-e", self.obj, "-w", "wan0")
            p.stdin.write(self.CLASSES + self.VERDICT)
            self.roll(p)
            self.assertEqual(self.goes_to(), "1:10")
            p.kill()
            p.wait()
            if way:                                               # filters outlive their maker: these are cleared away
                r = ns(RT, self.helper, "-C")
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(ns(RT, "tc", "filter", "show", "dev", "lan0", "ingress").stdout.strip(), "")
            self.assertEqual(self.goes_to(), "1:30")

    def test_other_peoples_filters_stay(self):
        ns(RT, "tc", "qdisc", "add", "dev", "wan0", "clsact")
        r = ns(RT, "tc", "filter", "add", "dev", "wan0", "egress", "prio", "7", "protocol", "all", "matchall", "action", "ok")
        self.assertEqual(r.returncode, 0, r.stderr)
        p = self.helper_proc("-x", "-e", self.obj)
        self.roll(p)
        p.stdin.write("Q\n")
        p.wait(timeout=5)
        self.assertIn("matchall", ns(RT, "tc", "filter", "show", "dev", "wan0", "egress").stdout)
        ns(RT, "tc", "qdisc", "del", "dev", "wan0", "clsact")

    def test_a_port_that_joins_the_bridge_later(self):
        """A radio that restarts comes back as a new interface; its devices must be counted again."""
        for way in ((), ("-x",)):
            p = self.helper_proc(*way, "-e", self.obj, "-w", "wan0")
            self.roll(p)
            ns(RT, "ip", "link", "del", "lan0")
            time.sleep(0.2)
            self.roll(p)
            subprocess.run(["ip", "link", "add", "c0", "netns", C, "type", "veth", "peer", "name", "lan0", "netns", RT], check=True)
            for n, c in ((C, "addr add 10.78.1.2/24 dev c0"), (C, "link set c0 up"), (C, "route add default via 10.78.1.1"),
                         (RT, "link set lan0 master brl"), (RT, "link set lan0 up")):
                r = ns(n, "ip", *c.split())
                self.assertEqual(r.returncode, 0, r.stderr)
            time.sleep(0.5)
            for _ in range(3):                                    # (it looks for new ports when it is asked)
                self.roll(p)
                time.sleep(0.4)
            self.datagrams()
            self.assertGreater(self.counted(p), 190)
            p.stdin.write("Q\n")
            p.wait(timeout=5)

    @staticmethod
    def roll(p):
        p.stdin.write("R\n")
        p.stdin.flush()
        out = []
        while True:
            ln = p.stdout.readline()
            if not ln or ln[0] == "E":
                return out
            out.append(ln.split())

    def classes(self):
        out, res, cur = ns(RT, "tc", "-s", "class", "show", "dev", "brl").stdout, {}, None
        for ln in out.splitlines():
            if ln.startswith("class htb"):
                cur = ln.split()[2]
            elif "Sent" in ln and cur:
                res[cur] = int(ln.split()[1])
        return res

    def test_same_counts_and_round_trips_and_verdicts_apply(self):
        ring = self.helper_proc()
        kern = self.helper_proc("-M", "-e", self.obj, "-w", "wan0")
        time.sleep(0.8)
        self.assertIsNone(kern.poll(), kern.stderr.read() if kern.poll() is not None else "")
        kern.stdin.write("P 0 65552 255 65552 255 65584 255 65584 255 65584 255\n")
        kern.stdin.flush()
        cl = subprocess.Popen(["ip", "netns", "exec", C, sys.executable, "-c",
                               "import socket,time\nc=socket.create_connection(('10.78.2.2',5001),"
                               "source_address=('10.78.1.2',40100));e=time.time()+5\n"
                               "while time.time()<e and c.recv(65536): pass"])
        tot = {"ring": {"pk_dn": 0, "rw_n": 0, "rw_s": 0.0}, "kern": {"pk_dn": 0, "rw_n": 0, "rw_s": 0.0}}
        before = None
        for i in range(8):
            time.sleep(0.5)
            for name, p in (("ring", ring), ("kern", kern)):
                for w in self.roll(p):
                    if w[0] == "W" and w[6] == "5001":
                        tot[name]["pk_dn"] += int(w[17])
                        tot[name]["rw_n"] += int(w[37])
                        tot[name]["rw_s"] += float(w[38])
            if i == 2:
                kern.stdin.write("M 4 10.78.1.2 10.78.2.2 6 40100 5001 1\n")
                kern.stdin.flush()
                time.sleep(0.2)
                before = self.classes()
        after = self.classes()
        cl.wait(timeout=10)
        for p in (ring, kern):
            p.stdin.write("Q\n")
            p.stdin.flush()
            p.wait(timeout=5)
        r, k = tot["ring"], tot["kern"]
        self.assertGreater(r["pk_dn"], 500)
        self.assertLess(abs(r["pk_dn"] - k["pk_dn"]) / r["pk_dn"], 0.05)          # same packets, window edges aside
        self.assertGreater(k["rw_n"], 50)
        self.assertLess(abs(r["rw_s"] / r["rw_n"] - k["rw_s"] / k["rw_n"]), 1.0)   # internet RTT within 1 ms
        moved = after["1:10"] - before["1:10"]
        stayed = after["1:30"] - before["1:30"]
        self.assertGreater(moved, 10 * max(1, stayed))                             # the verdict picked the class


if __name__ == "__main__":
    unittest.main()
