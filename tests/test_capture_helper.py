"""The native capture helper must produce the same per-flow aggregates as the Python FlowTable.

Sends identical synthetic frames through a veth pair to both implementations and compares every
window field. Needs root (network namespace + raw sockets) and a built router/iq-capture; skipped
otherwise.

    sudo python3 -m unittest tests.test_capture_helper -v
"""
from __future__ import annotations

import json
import os
import random
import socket
import subprocess
import sys
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from intentqos.capture import XFIELDS, FlowTable, HelperCapture, make_capture, parse_frame  # noqa: E402
from tests.test_modules import eth_ipv4  # noqa: E402

HELPER = os.path.join(ROOT, "router", "iq-capture")
NS = "iqtest-cap"


def eth6(src: str, dst: str, kind: str, sport: int, dport: int, size: int) -> bytes:
    """An IPv6 frame of `size` bytes on the wire: plain UDP, TCP, or UDP behind hop-by-hop, AH or fragment headers."""
    import struct
    l4p = 6 if kind == "tcp" else 17
    ext, first = b"", l4p
    if kind == "hbh":
        first, ext = 0, bytes([l4p, 0]) + b"\x01\x04\x00\x00\x00\x00"
    elif kind == "ah":
        first, ext = 51, bytes([l4p, 4]) + b"\x00" * 22                # (4 + 2) * 4 = 24 bytes
    elif kind in ("frag0", "fragN"):
        off = 0 if kind == "frag0" else 1232
        first, ext = 44, struct.pack("!BBHI", l4p, 0, off | 1, 0x1234)
    if kind == "fragN":
        l4 = b"\x9a\x9b\x9c\x9d\x9e\x9f\xa0\xa1"                  # payload, not a UDP header
    elif l4p == 6:
        l4 = struct.pack("!HHIIBBHHH", sport, dport, 1, 0, 0x50, 0x10, 1000, 0, 0)
    else:
        l4 = struct.pack("!HHHH", sport, dport, 8, 0)
    pad = max(0, size - 14 - 40 - len(ext) - len(l4))
    ip = struct.pack("!IHBB16s16s", 0x60000000, len(ext) + len(l4) + pad, first, 64,
                     socket.inet_pton(socket.AF_INET6, src), socket.inet_pton(socket.AF_INET6, dst))
    return b"\x02" * 6 + b"\x04" * 6 + b"\x86\xdd" + ip + ext + l4 + b"\x00" * pad


def sh(cmd: str) -> None:
    subprocess.run(cmd, shell=True, check=True, capture_output=True)


FAKE = """#!/usr/bin/env python3
import json, os, sys, time
kernel = "-e" in sys.argv
if kernel:                                        # the in-kernel engine: its own manners, from a file the test writes
    how = json.load(open(sys.argv[0] + ".json"))
    time.sleep(how.get("takes", 0))
    if how.get("refuses"):
        sys.stderr.write("the kernel refuses tc_up: Permission denied\\n")
        sys.exit(3)
t0 = time.time()
n = 0
for ln in sys.stdin:
    if ln[0] == "Q":
        break
    if ln[0] != "R":
        continue
    n += 1
    if os.path.exists(sys.argv[0] + ".flow"):
        up = int((time.time() - t0) * 1000 * (how.get("counts", 1) if kernel else 1))      # one megabyte a second
        print("W 4 192.168.9.2 1.1.1.1 17 5000 443", t0 if kernel else 5.0, 200, up, 0, up * 1000, 0,
              *[0] * (18 + int(os.environ["XF"])), "1 0.0 %d 1" % (111 if kernel else 222))
        print("E 0 %d 0 0 1 0" % (up * 1000), flush=True)
        continue
    if n > int(os.environ["ANSWERS"]):
        if os.environ.get("HALF"):
            print("F 4 192.168.9.2 1.1.1.1 17", end="", flush=True)
        time.sleep(60)
    print("E 0 0 0 0 0 0", flush=True)
"""
DEAF = """#!/usr/bin/env python3
import time
time.sleep(60)
"""


class HelperThatStopsAnswering(unittest.TestCase):
    """The engine's loop must go on whatever its helper does: a silent one is started again, then replaced."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "fake")
        with open(self.path, "w") as f:
            f.write(FAKE)
        os.chmod(self.path, 0o755)
        self.said = []

    def make(self, answers, half=False):
        os.environ["ANSWERS"], os.environ["HALF"] = str(answers), "1" if half else ""
        t = FlowTable(["192.168.9.0/24"])
        h = HelperCapture("lo", t, self.path, ["192.168.9.0/24"], emit=lambda *a: self.said.append(a))
        h.ANSWER_S = 0.5
        h.start()
        self.addCleanup(h.stop)
        return h, t

    def test_it_is_started_again(self):
        h, t = self.make(3)
        time.sleep(0.3)
        for i in range(3):
            h.roll(t, i)
        t0 = time.monotonic()
        h.roll(t, 4)                                           # no answer to this one
        self.assertLess(time.monotonic() - t0, 1.5)
        time.sleep(0.5)
        t0 = time.monotonic()
        h.roll(t, 5)
        self.assertLess(time.monotonic() - t0, 0.3)
        self.assertIsNone(h.fallback)
        self.assertTrue(h.alive())
        self.assertIn("started again", self.said[0][1])

    def test_one_that_stops_in_the_middle_of_an_answer(self):
        h, t = self.make(1, half=True)
        time.sleep(0.3)
        h.roll(t, 0)
        t0 = time.monotonic()
        h.roll(t, 1)
        self.assertLess(time.monotonic() - t0, 1.5)
        self.assertEqual(len(h.restarts), 1)

    def test_one_that_does_not_even_listen(self):
        with open(self.path, "w") as f:
            f.write(DEAF)
        h, t = self.make(1)
        h.kernel = True
        t0 = time.monotonic()
        h.verdicts({("192.168.9.2", "1.1.1.1", 17, p, 443): 2 for p in range(1024, 9000)})   # more than a pipe holds
        self.assertLess(time.monotonic() - t0, 1.5)

    def test_one_that_dies(self):
        """The table must notice by itself: a dead helper used to leave the engine blind, with no word about it."""
        h, t = self.make(1000)
        t.roll_windows(1.0)
        h.proc.kill()
        h.proc.wait()
        t.roll_windows(2.0)
        self.assertEqual(len(h.restarts), 1)
        self.assertTrue(h.alive())

    def test_one_that_never_works_is_given_up(self):
        h, t = self.make(0)
        t.source = h
        for i in range(8):
            if t.source:
                h.roll(t, i)
        self.assertIsNotNone(h.fallback)


class TheEngineInTheKernel(unittest.TestCase):
    """It is got ready next to the packet-ring helper and takes over only when it counts the same traffic."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "fake")
        for name, text in (("fake", FAKE), ("fake.flow", ""), ("iq-flow.bpf.o", "")):
            with open(os.path.join(self.tmp.name, name), "w") as f:
                f.write(text)
        os.chmod(self.path, 0o755)
        os.environ.update(ANSWERS="100000", HALF="", XF=str(len(XFIELDS)))
        self.said, self.changes = [], 0

    def start(self, backend="auto", bridge=True, offload="off", **how):
        with open(self.path + ".json", "w") as f:
            json.dump(how, f)
        self.t = FlowTable(["192.168.9.0/24"])
        cfg = {"capture": {"backend": backend, "helper_path": self.path, "bpf_object": os.path.join(self.tmp.name, "iq-flow.bpf.o")},
               "interfaces": {"lan_subnets": ["192.168.9.0/24"], "wan": "wan9"}, "enforce": {"flow_offload": offload}}
        real = os.path.isdir
        with mock.patch("os.path.isdir", lambda p: bridge if p.endswith("/brif") else real(p)):
            self.c = make_capture(cfg, "br9", self.t, emit=lambda *a: self.said.append(a))
        self.first = self.c
        self.addCleanup(lambda: self.c.stop())

    def loop(self, seconds, until=lambda: False):
        """The engine's loop: look twice a second; returns its longest look."""
        end, worst = time.monotonic() + seconds, 0.0
        while time.monotonic() < end and not until():
            a = time.monotonic()
            self.t.roll_windows(200.0)
            new = self.c.better()
            if new:
                self.c, self.changes = new, self.changes + 1
            worst = max(worst, time.monotonic() - a)
            time.sleep(0.1)
        return worst

    def flow(self):
        return next(iter(self.t.flows.values()))

    def test_it_takes_over_without_a_pause(self):
        self.start(takes=1.5)
        self.assertLess(self.loop(1.0), 0.5)
        self.assertFalse(self.c.kernel)
        n, by, old = len(self.flow().hist), self.flow().by_up, self.c.proc
        self.assertGreater(by, 500_000)
        self.assertLess(self.loop(12.0, lambda: self.c.kernel), 0.5)
        self.assertTrue(self.c.kernel, self.said)
        self.loop(0.5)
        self.assertGreater(len(self.flow().hist), n)
        self.assertGreater(self.flow().by_up, by, "a flow's total goes on")
        self.assertEqual(self.flow().early[0][1], 222, "its first packets are those of its beginning")
        time.sleep(0.3)
        self.assertIsNotNone(old.poll(), "the packet ring's helper has ended")
        self.assertIn("kernel", self.c.stats()["backend"])

    def test_a_busy_router_asks_the_two_at_different_moments(self):
        """Between the two answers the engine can be put aside for a moment: that is no difference in what they count."""
        self.start()
        ask, n = self.c.next._write, [0]

        def late(text):
            n[0] += 1
            if n[0] > 3:
                time.sleep(0.5)
            ask(text)
        self.c.next._write = late
        self.loop(15.0, lambda: self.c.kernel or self.said)
        self.assertTrue(self.c.kernel, self.said)

    def test_it_must_count_the_same(self):
        self.start(counts=0.5)
        self.loop(12.0, lambda: self.said)
        self.assertFalse(self.c.kernel)
        self.assertIn("counted", self.said[0][1])
        self.loop(1.0)
        self.assertEqual(len(self.said), 1)

    def test_a_kernel_that_refuses(self):
        self.start(refuses=True)
        self.loop(3.0, lambda: self.said)
        self.assertFalse(self.c.kernel)
        self.assertIn("refuses", self.said[0][1])
        self.assertEqual(self.said[0][2], "info")                     # nobody asked for it: no reason to worry anybody
        self.start(backend="ebpf", refuses=True)
        self.said.clear()
        self.loop(3.0, lambda: self.said)
        self.assertEqual(self.said[0][2], "warn")

    def test_it_only_counts_unless_flows_bypass_the_packet_rules(self):
        """The packet rules choose the lanes. Doing it a second time inside the kernel is for offloaded flows only."""
        from intentqos.enforce import FlowMarker
        for offload, marks in (("off", False), ("software-bulk", True)):
            self.start(offload=offload)
            self.loop(12.0, lambda: self.c.kernel)
            self.assertEqual(("-M" in self.c.args, self.c.marks), (marks, marks))
            self.assertEqual("wan9" in self.c.args, marks)
            m = FlowMarker(mock.Mock(priority=lambda t: f"1:{t}"), {"enforce": {"nft_table": "x", "mark_dscp": True, "flow_timeout_s": 60}}, [])
            m.attach_kernel(self.c)
            self.assertEqual(m.kernel is self.c, marks)
            self.c.stop()

    def test_only_where_the_lan_is_a_bridge(self):
        """On a single interface its download times would include the router's own queue."""
        self.start(bridge=False)
        self.loop(2.0)
        self.assertIsNone(self.c.next)
        self.start(backend="helper")
        self.assertIsNone(self.c.next)

    def test_when_it_fails_the_ring_goes_on_at_once(self):
        self.start()
        self.loop(12.0, lambda: self.c.kernel)
        by = self.flow().by_up
        self.c.proc.kill()
        self.c.proc.wait()
        self.assertLess(self.loop(1.0, lambda: not self.c.kernel), 1.0)
        self.assertFalse(self.c.kernel)
        self.loop(0.5)
        self.assertGreater(self.flow().by_up, by)
        self.loop(12.0, lambda: self.c.kernel)
        self.assertTrue(self.c.kernel, "and it is tried again")


@unittest.skipUnless(os.geteuid() == 0 and os.path.exists(HELPER), "needs root and router/iq-capture")
class TestHelperMatchesPython(unittest.TestCase):
    def setUp(self):
        subprocess.run(f"ip netns del {NS}", shell=True, capture_output=True)
        sh(f"ip netns add {NS}")
        sh("ip link add iqta type veth peer name iqtb")
        sh(f"ip link set iqta netns {NS}")
        sh(f"ip link set iqtb netns {NS}")
        sh(f"ip -n {NS} link set iqta up")
        sh(f"ip -n {NS} link set iqtb up")

    def tearDown(self):
        subprocess.run(f"ip netns del {NS}", shell=True, capture_output=True)

    def test_same_aggregates(self):
        rnd = random.Random(7)
        frames = []
        for i in range(400):
            up = rnd.random() < 0.4
            lan, rem = "192.168.9.20", "198.51.100.7"
            size = rnd.choice([60, 172, 600, 1400, 1500])
            proto = 17 if i % 3 == 0 else 6
            sp, dp = (5004, 3478) if proto == 17 else (40000 + i % 3, 443)
            if up:
                frames.append(eth_ipv4(lan, rem, proto, sp, dp, size, flags=0x10))
            else:
                frames.append(eth_ipv4(rem, lan, proto, dp, sp, size, flags=0x10))
        # the helper listens on b inside the namespace; we send on a from inside the namespace too
        table_h = FlowTable(["192.168.9.0/24"])
        cmd = ["ip", "netns", "exec", NS, HELPER, "-i", "iqtb", "-n", "192.168.9.0/24"]
        h = HelperCapture("iqtb", table_h, HELPER, ["192.168.9.0/24"])
        h.args = cmd
        h.start()
        try:
            sender = subprocess.Popen(["ip", "netns", "exec", NS, sys.executable, "-c",
                                       "import socket,sys,pickle,time\n"
                                       "fr=pickle.load(sys.stdin.buffer)\n"
                                       "s=socket.socket(socket.AF_PACKET,socket.SOCK_RAW)\n"
                                       "s.bind(('iqta',0))\n"
                                       "[ (s.send(f), time.sleep(0.0005)) for f in fr ]\n"],
                                      stdin=subprocess.PIPE)
            import pickle
            sender.communicate(pickle.dumps(frames))
            time.sleep(0.3)
            h.roll(table_h, time.monotonic())
        finally:
            h.stop()
        # Python reference: same frames through parse_frame + FlowTable.add
        table_p = FlowTable(["192.168.9.0/24"])
        t = 100.0                       # any non-zero start (0.0 would read as 'no previous packet')
        for fr in frames:
            p = parse_frame(fr, min(len(fr), 96), len(fr))
            table_p.add(p, t)
            t += 0.0005
        table_p.roll_windows(t)
        self.assertEqual(set(table_h.flows), set(table_p.flows))
        for k, fp in table_p.flows.items():
            fh = table_h.flows[k]
            wp, wh = fp.hist[-1], fh.hist[-1]
            for field in ("pk_up", "by_up", "sq_up", "mx_up", "pk_dn", "by_dn", "sq_dn", "mx_dn", "small", "large",
                          "iat_n_up", "iat_n_dn"):
                self.assertEqual(getattr(wh, field), getattr(wp, field), (k, field))
            self.assertEqual((fh.pk_up, fh.pk_dn, fh.by_up, fh.by_dn), (fp.pk_up, fp.pk_dn, fp.by_up, fp.by_dn))
            self.assertEqual([(s, d) for _, s, d in fh.early], [(s, d) for _, s, d in fp.early])
            for field in ("ect0", "ect1", "ce", "dscp_up", "retx_up", "retx_dn"):
                self.assertEqual(getattr(wh, field), getattr(wp, field), (k, field))

    def test_requests_that_arrive_together_are_all_answered(self):
        """On a slow router several lines wait in the pipe when the helper looks: none may be left behind."""
        import select
        p = subprocess.Popen(["ip", "netns", "exec", NS, HELPER, "-i", "iqtb", "-n", "192.168.9.0/24"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            os.write(p.stdin.fileno(), b"R\nR\nR\n")
            got, end = b"", time.time() + 3
            while got.count(b"E ") < 3 and time.time() < end:
                if select.select([p.stdout], [], [], 0.2)[0]:
                    got += os.read(p.stdout.fileno(), 4096)
            self.assertEqual(got.count(b"E "), 3)
        finally:
            p.kill()
            p.wait()

    def test_same_aggregates_ipv6(self):
        """IPv6 with extension headers: hop-by-hop, AH, and fragments (first and non-first) must agree too.
        Raw Ethernet frames on a veth pair: no IPv6 stack is needed on the test machine."""
        lan, rem = "fd00:9::20", "2001:db8:7::7"
        frames = []
        for i in range(240):
            up = i % 5 < 2
            kind = ("plain", "hbh", "ah", "frag0", "fragN", "tcp")[i % 6]
            sz = (96, 600, 1280, 1400)[i % 4]
            s_, d_ = (lan, rem) if up else (rem, lan)
            sp, dp = (51000, 3478) if up else (3478, 51000)
            frames.append(eth6(s_, d_, kind, sp, dp, sz))
        table_h = FlowTable(["fd00:9::/64"])
        h = HelperCapture("iqtb", table_h, HELPER, ["fd00:9::/64"])
        h.args = ["ip", "netns", "exec", NS, HELPER, "-i", "iqtb", "-n", "fd00:9::/64"]
        h.start()
        try:
            import pickle
            sender = subprocess.Popen(["ip", "netns", "exec", NS, sys.executable, "-c",
                                       "import socket,sys,pickle,time\n"
                                       "fr=pickle.load(sys.stdin.buffer)\n"
                                       "s=socket.socket(socket.AF_PACKET,socket.SOCK_RAW)\n"
                                       "s.bind(('iqta',0))\n"
                                       "[ (s.send(f), time.sleep(0.0005)) for f in fr ]\n"],
                                      stdin=subprocess.PIPE)
            sender.communicate(pickle.dumps(frames))
            time.sleep(0.3)
            h.roll(table_h, time.monotonic())
        finally:
            h.stop()
        table_p = FlowTable(["fd00:9::/64"])
        t = 100.0
        for fr in frames:
            table_p.add(parse_frame(fr, min(len(fr), 96), len(fr)), t)
            t += 0.0005
        table_p.roll_windows(t)
        self.assertEqual(set(table_h.flows), set(table_p.flows))
        # UDP 51000<->3478 (plain, hop-by-hop, AH and first fragments), TCP, and the non-first fragments
        # as their own port-less entry: never a bogus "protocol 44" flow, never payload read as ports
        self.assertEqual(sorted((k[2], k[3], k[4]) for k in table_p.flows), [(6, 51000, 3478), (17, 0, 0), (17, 51000, 3478)])
        for k, fp in table_p.flows.items():
            fh = table_h.flows[k]
            self.assertEqual((fh.pk_up, fh.pk_dn, fh.by_up, fh.by_dn), (fp.pk_up, fp.pk_dn, fp.by_up, fp.by_dn), k)

    def test_same_experience_fields(self):
        """TCP-timestamp RTT, ECN, DSCP, retransmissions and QUIC spin: counts must agree exactly."""
        from tests.test_innovations import experience_frames
        fr = experience_frames()
        table_h = FlowTable(["192.168.9.0/24"])
        h = HelperCapture("iqtb", table_h, HELPER, ["192.168.9.0/24"])
        h.args = ["ip", "netns", "exec", NS, HELPER, "-i", "iqtb", "-n", "192.168.9.0/24"]
        h.start()
        try:
            import pickle
            sender = subprocess.Popen(["ip", "netns", "exec", NS, sys.executable, "-c",
                                       "import socket,sys,pickle,time\n"
                                       "fr=pickle.load(sys.stdin.buffer)\n"
                                       "s=socket.socket(socket.AF_PACKET,socket.SOCK_RAW)\n"
                                       "s.bind(('iqta',0))\n"
                                       "t0=time.monotonic()\n"
                                       "for dt,f in fr:\n"
                                       "    time.sleep(max(0,t0+dt-time.monotonic())); s.send(f)\n"],
                                      stdin=subprocess.PIPE)
            sender.communicate(pickle.dumps(fr))
            time.sleep(0.3)
            h.roll(table_h, time.monotonic())
        finally:
            h.stop()
        tcp = table_h.flows[("192.168.9.20", "198.51.100.7", 6, 40001, 443)].hist[-1]
        self.assertEqual((tcp.rw_n, tcp.rl_n, tcp.ect1, tcp.ce, tcp.dscp_up, tcp.retx_dn), (1, 1, 1, 1, 46, 1))
        self.assertAlmostEqual(tcp.rw_s, 40.0, delta=15.0)
        quic = table_h.flows[("192.168.9.20", "198.51.100.7", 17, 50000, 443)].hist[-1]
        self.assertEqual(quic.sp_n, 7)
        self.assertAlmostEqual(quic.sp_s / quic.sp_n, 30.0, delta=10.0)


if __name__ == "__main__":
    unittest.main()
