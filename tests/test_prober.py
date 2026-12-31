"""Delay probes by the native helper (iq-capture -P) against the ones in Python, on a real network path with a real delay."""
import os
import statistics
import subprocess
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from intentqos.estimator import HelperProber, Prober  # noqa: E402

HELPER = os.path.join(ROOT, "router", "iq-capture")
NS = f"iqp{os.getpid() % 10000}"


def sh(cmd):
    return subprocess.run(cmd, shell=True, capture_output=True, text=True)


@unittest.skipUnless(os.geteuid() == 0 and os.path.exists(HELPER) and sh(f"ip netns add {NS}probe && ip netns del {NS}probe").returncode == 0, "needs root and router/iq-capture")
class Native(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.addClassCleanup(lambda: [sh(f"ip netns del {NS}"), sh(f"ip link del {NS}a")])         # (when this fails half-way, too)
        for c in (f"ip netns add {NS}", f"ip link add {NS}a type veth peer name {NS}b", f"ip link set {NS}b netns {NS}", f"ip addr add 10.94.7.1/24 dev {NS}a",
                  f"ip link set {NS}a up", f"ip -n {NS} addr add 10.94.7.2/24 dev {NS}b", f"ip -n {NS} addr add 10.94.7.3/24 dev {NS}b", f"ip -n {NS} link set {NS}b up",
                  f"ip -n {NS} link set lo up", f"ip addr add fd94:7::1/64 dev {NS}a nodad", f"ip -n {NS} addr add fd94:7::2/64 dev {NS}b nodad"):
            r = sh(c)
            assert r.returncode == 0 or "fd94" in c, (c, r.stderr)
        cls.v6 = "fd94" in sh(f"ip -n {NS} -6 addr").stdout
        time.sleep(0.5)

    def make(self, cls=HelperProber, refl=("10.94.7.2", "10.94.7.3"), every=50, **kw):
        p = cls(list(refl), "icmp-ts", every, **({"path": HELPER} if cls is HelperProber else {}), **kw)
        self.assertTrue(p.start(), p.error)
        self.addCleanup(p.stop)
        return p

    def test_the_same_readings_as_in_python(self):
        a, b = self.make(), self.make(Prober)
        time.sleep(0.3)                                            # (at first each reflector is asked for both, see below)
        a.drain(), b.drain()
        time.sleep(1.5)
        sa, sb = a.drain(), b.drain()
        for s in (sa, sb):
            self.assertGreater(len(s), 40)
            self.assertEqual({x[1] for x in s}, {"10.94.7.2", "10.94.7.3"})
            self.assertTrue(all(x[3] is not None and x[4] is not None for x in s), "one-way delays from timestamps")
            self.assertTrue(all(abs(x[0] - time.monotonic()) < 3 for x in s), "times are on the engine's clock")
        m = [statistics.median(x[2] for x in s) for s in (sa, sb)]
        self.assertLess(m[0], 2.0)
        self.assertLess(abs(m[0] - m[1]), 1.0)
        self.assertLess(abs(statistics.median(x[3] + x[4] for x in sa)), 3.0)
        i = a.info()["10.94.7.2"]
        self.assertEqual((i["mode"], i["family"]), ("icmp-ts", "IPv4"))
        self.assertGreater(i["recv"], 15)

    def test_no_threads_and_little_work(self):
        import threading
        n = threading.active_count()
        p = self.make()
        time.sleep(0.3)
        self.assertEqual(threading.active_count(), n)
        self.assertTrue(p.native)

    def test_the_pace_changes_at_once(self):
        p = self.make(every=1000)
        time.sleep(0.3)
        p.drain()
        p.pace(0.05)
        time.sleep(0.5)
        self.assertGreater(len(p.drain()), 10)
        p.pace(5.0)
        time.sleep(0.2)
        p.drain()
        time.sleep(0.6)
        self.assertLess(len(p.drain()), 5)

    def test_a_jump_of_the_delay_wakes_the_engine_and_so_does_a_request(self):
        p = self.make(every=50)
        time.sleep(0.4)
        p.drain()
        p.expect({("10.94.7.2", "up"): 0.0, ("10.94.7.2", "down"): 0.0, ("10.94.7.3", "up"): 0.0, ("10.94.7.3", "down"): 0.0}, 45.0)
        t = time.monotonic()
        self.assertFalse(p.wait(0.4), "all is normal")
        self.assertGreater(time.monotonic() - t, 0.35)
        # as if the delay had been 100 ms lower until now
        p.expect({(r, k): -100.0 for r in ("10.94.7.2", "10.94.7.3") for k in ("up", "down")}, 45.0)
        t = time.monotonic()
        self.assertTrue(p.wait(2.0))
        self.assertLess(time.monotonic() - t, 0.4)
        p.expect({(r, k): 0.0 for r in ("10.94.7.2", "10.94.7.3") for k in ("up", "down")}, 45.0)
        p.wait(0.2)
        import threading
        threading.Timer(0.1, p.wake).start()
        t = time.monotonic()
        self.assertTrue(p.wait(2.0))
        self.assertLess(time.monotonic() - t, 0.5)

    def test_a_reflector_that_ignores_timestamps_is_asked_for_echoes(self):
        r = sh(f"ip netns exec {NS} nft add table ip t && ip netns exec {NS} nft add chain ip t i '{{ type filter hook input priority 0 ; }}' && "
               f"ip netns exec {NS} nft add rule ip t i icmp type timestamp-request drop")
        if r.returncode:
            self.skipTest("no nftables here")
        self.addCleanup(sh, f"ip netns exec {NS} nft delete table ip t")
        p = self.make(every=20)
        time.sleep(1.6)
        s = p.drain()
        self.assertTrue(s and s[-1][3] is None and s[-1][2] < 5, s[-2:])
        self.assertEqual(p.info()["10.94.7.2"]["mode"], "icmp-echo")

    def drop_timestamps(self, *who):
        """As a provider's filter, or a laptop that shares its Wi-Fi: echoes pass, timestamps do not."""
        r = sh(f"ip netns exec {NS} nft add table ip t && ip netns exec {NS} nft add chain ip t i '{{ type filter hook input priority 0 ; }}'")
        if r.returncode:
            self.skipTest("no nftables here")
        for a in who:
            sh(f"ip netns exec {NS} nft add rule ip t i ip daddr {a} icmp type timestamp-request drop")
        self.addCleanup(sh, f"ip netns exec {NS} nft delete table ip t")

    def test_the_next_line_may_let_no_timestamps_through(self):
        """The router goes over to another line, and back. (It had asked for nothing but timestamps ever after the first one had come, and was
        blind on a backup line that drops them.)"""
        for cls in (HelperProber, Prober):
            p = self.make(cls)
            time.sleep(0.8)
            self.assertGreater(len([x for x in p.drain() if x[3] is not None]), 10, cls)
            self.drop_timestamps("10.94.7.2", "10.94.7.3")
            time.sleep(1.0)
            p.drain()
            time.sleep(0.6)
            s = p.drain()
            self.assertGreater(len(s), 12, cls)
            self.assertTrue(all(x[3] is None and x[2] < 5 for x in s), s[:3])
            sh(f"ip netns exec {NS} nft delete table ip t")
            time.sleep(5.6)
            p.drain()
            time.sleep(0.5)
            s = p.drain()
            self.assertGreater(len([x for x in s if x[3] is not None]), 10, cls)
            self.assertLess(len([x for x in s if x[3] is None]), 4, cls)
            p.stop()
            time.sleep(0.6)                                        # (its threads look up every half second)

    def test_a_reflector_that_tells_the_directions_apart_is_asked_more_often(self):
        self.drop_timestamps("10.94.7.3")
        for cls in (HelperProber, Prober):
            p = self.make(cls)
            time.sleep(1.5)
            p.drain()
            time.sleep(2.0)
            s = p.drain()
            self.assertGreater(len([x for x in s if x[1] == "10.94.7.2" and x[3] is not None]), 50, f"{cls}: twice as often, because it is the only one")
            self.assertIn(len([x for x in s if x[1] == "10.94.7.3"]), (1, 2, 3), cls)
            self.assertEqual({k: v["mode"] for k, v in p.info().items()}, {"10.94.7.2": "icmp-ts", "10.94.7.3": "icmp-echo"}, cls)
            p.stop()
            time.sleep(0.6)                                        # (its threads look up every half second)

    # ---------------------------------------------------------------- networks that let no ping through
    NAMES = """if 1:
        import select, socket, sys
        socks = []
        for a in ("10.94.7.2", "10.94.7.3"):
            socks.append(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)); socks[-1].bind((a, 53))
        while True:
            for k in select.select(socks, [], [])[0]:
                q, who = k.recvfrom(600)
                open(sys.argv[1], "ab").write(b".")
                k.sendto(q[:2] + bytes([q[2] | 0x80, 0x80]) + q[4:], who)
    """

    def no_pings(self, *more):
        """A company's guest network: whatever is ICMP is dropped, and perhaps other things."""
        r = sh(f"ip netns exec {NS} nft add table inet t && ip netns exec {NS} nft add chain inet t i '{{ type filter hook input priority 0 ; }}'")
        if r.returncode:
            self.skipTest("no nftables here")
        self.addCleanup(sh, f"ip netns exec {NS} nft delete table inet t")
        for rule in ("icmp type { echo-request, timestamp-request } drop", "icmpv6 type echo-request drop", *more):
            r = sh(f"ip netns exec {NS} nft 'add rule inet t i {rule}'")
            self.assertEqual(r.returncode, 0, r.stderr)

    def names(self):
        """Somebody answers DNS there. -> how often he was asked"""
        import tempfile
        f = tempfile.NamedTemporaryFile("r")
        self.addCleanup(f.close)
        child = subprocess.Popen(["ip", "netns", "exec", NS, sys.executable, "-c", self.NAMES, f.name])
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        time.sleep(0.4)
        return lambda: os.path.getsize(f.name)

    def test_where_no_ping_gets_through_names_are_asked_for(self):
        asked = self.names()
        self.no_pings()
        p = self.make()
        time.sleep(2.6)
        p.drain()
        time.sleep(1.0)
        s = p.drain()
        self.assertGreater(len(s), 12, "every second look, each of them")
        self.assertEqual({x[1] for x in s}, {"10.94.7.2", "10.94.7.3"})
        self.assertTrue(all(x[3] is None and 0 < x[2] < 5 for x in s), s[:3])
        self.assertEqual({v["mode"] for v in p.info().values()}, {"dns"})
        self.assertGreater(asked(), 12)

    def test_and_where_nobody_answers_that_either_connections(self):
        """Refused is an answer as well. Whoever takes one is left alone at once."""
        self.no_pings("udp dport 53 drop")
        code = ("import socket,time\ns=socket.create_server(('10.94.7.2',443)); s.settimeout(8); n=0; t=time.time()\n"
                "while time.time()<t+7:\n c,_=s.accept(); c.settimeout(1); n+=1\n try: c.recv(1)\n except ConnectionResetError: pass\n else: raise SystemExit('kept waiting')\n c.close()")
        child = subprocess.Popen(["ip", "netns", "exec", NS, sys.executable, "-c", code], stderr=subprocess.PIPE)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        p = self.make()
        time.sleep(4.5)
        p.drain()
        time.sleep(1.5)
        s = p.drain()
        self.assertGreater(len(s), 15)
        self.assertLess(len(s), 40, "one at a time")
        self.assertEqual({x[1] for x in s}, {"10.94.7.2", "10.94.7.3"}, "taken by one, refused by the other")
        self.assertTrue(all(x[3] is None and 0 < x[2] < 5 for x in s), s[:3])
        self.assertEqual({v["mode"] for v in p.info().values()}, {"tcp"})
        self.assertIsNone(child.poll(), child.stderr.read() if child.poll() is not None else "")
        self.assertLess(len(os.listdir(f"/proc/{p.proc.pid}/fd")), 30, "nothing piles up")

    def test_pings_come_first_again_as_soon_as_they_get_through(self):
        asked = self.names()
        self.no_pings()
        p = self.make()
        time.sleep(3.0)
        self.assertGreater(asked(), 5)
        sh(f"ip netns exec {NS} nft delete table inet t")
        time.sleep(6.5)
        n = asked()
        p.drain()
        time.sleep(1.0)
        self.assertEqual(asked(), n)
        self.assertGreater(len([x for x in p.drain() if x[3] is not None]), 15)

    def test_where_pings_were_answered_silence_is_silence(self):
        """An outage, or a queue. (The box of some providers goes on answering names by itself when its line is cut.) Another line is
        found out about anew."""
        asked = self.names()
        p = self.make()
        time.sleep(1.0)
        self.no_pings()
        time.sleep(3.5)
        self.assertEqual(asked(), 0)
        p.drain()
        p.forget()
        time.sleep(2.5)
        self.assertGreater(asked(), 5)
        self.assertGreater(len(p.drain()), 5)

    def answers(self, w, seconds):
        """The watcher of the main line for so long, one look a second as in the engine (here three). -> how long it had to wait for an answer"""
        t = time.monotonic()
        while time.monotonic() < t + seconds:
            w.poll(time.monotonic())
            if w.last_ok is not None and w.last_ok >= t:
                return w.last_ok - t
            w.send()
            time.sleep(0.33)
        return None

    def test_the_main_line_is_not_dead_because_it_lets_no_ping_through(self):
        """The home went over to the phone, and used up its data, on every network that drops pings."""
        from intentqos.failover import DevicePinger
        def watcher():
            w = DevicePinger(f"{NS}a", ["10.94.7.2", "10.94.7.3"])
            self.addCleanup(w.close)
            return w
        w = watcher()
        self.assertLess(self.answers(w, 3) or 9, 1.0)
        self.names()
        self.no_pings()
        self.assertIsNone(self.answers(w, 3), "where a ping was answered before, silence is an outage, whoever still answers names (some modems do)")
        self.assertLess(self.answers(watcher(), 3) or 9, 1.5, "names")
        w.forget()
        self.assertLess(self.answers(w, 3) or 9, 1.5, "another line")
        sh(f"ip netns exec {NS} nft 'add rule inet t i udp dport 53 drop'")
        w = watcher()
        self.assertLess(self.answers(w, 3) or 9, 1.5, "a connection, or that it is refused")
        for _ in range(20):
            self.answers(w, 1)
        self.assertLess(len(w.conns), 4, "nothing piles up")
        sh(f"ip netns exec {NS} nft 'add rule inet t i tcp dport 443 drop'")
        self.assertIsNone(self.answers(watcher(), 3), "and nothing at all is nothing")

    def test_ipv6(self):
        if not self.v6:
            self.skipTest("no IPv6 here")
        p = self.make(refl=("fd94:7::2",))
        time.sleep(0.8)
        s = p.drain()
        self.assertGreater(len(s), 5)
        self.assertEqual({x[1] for x in s}, {"fd94:7::2"})
        self.assertIsNone(s[0][3])
        both = self.make(refl=("10.94.7.2", "fd94:7::2"))
        time.sleep(2.5)
        n = [x[1] for x in both.drain()]
        self.assertGreaterEqual(n.count("fd94:7::2"), 2, "beside somebody who gives timestamps it is asked once a second")
        self.assertGreater(n.count("10.94.7.2"), 20)

    def test_packets_that_come_back_to_back_show_the_lines_speed(self):
        """1.5 MB come over a line of 40 Mbit/s: three tenths of a second. A look every 200 ms sees half of it; the meter sees 40."""
        import socket
        if sh(f"ip netns exec {NS} tc qdisc add dev {NS}b root tbf rate 40mbit burst 20k latency 500ms").returncode:
            self.skipTest("no tbf here")
        self.addCleanup(sh, f"ip netns exec {NS} tc qdisc del dev {NS}b root")
        p = self.make(every=100, dev=f"{NS}a")
        time.sleep(0.4)
        p.drain()
        self.assertEqual(p.arrivals(), [], "nothing came, nothing is said")
        srv = socket.create_server(("10.94.7.1", 0))
        srv.settimeout(15)                       # (the other side may never come)
        self.addCleanup(srv.close)
        code = f"import socket; s=socket.create_connection(('10.94.7.1',{srv.getsockname()[1]})); s.sendall(b'x'*1500000); s.close()"
        child = subprocess.Popen(["ip", "netns", "exec", NS, sys.executable, "-c", code])
        c, _ = srv.accept()
        while c.recv(1 << 16):
            pass
        child.wait()
        time.sleep(0.15)
        p.drain()
        got = p.arrivals()
        self.assertTrue(got)
        self.assertTrue(36000 < max(x[2] for x in got) < 45000, got)
        self.assertLess(max(x[1] for x in got), 50000)
        self.assertEqual(p.arrivals(), [], "said once")
        p.listen("no-such-device")
        time.sleep(0.6)
        self.assertGreater(len(p.drain()), 2, "the probes go on")

    def test_a_line_that_stands_still_is_told_at_once(self):
        """On a busy line something comes in every hundredth of a second. When nothing does for 40 ms or more, the line stood still (Wi-Fi
        that others share, a mobile network): how long is said with the next word of the meter, and that comes when it moves again."""
        import socket
        p = self.make(every=100, dev=f"{NS}a")
        time.sleep(0.3)
        srv = socket.create_server(("10.94.7.1", 0))
        srv.settimeout(15)                       # (the other side may never come)
        self.addCleanup(srv.close)
        code = (f"import socket,time\ns=socket.create_connection(('10.94.7.1',{srv.getsockname()[1]})); s.setsockopt(6,1,1)\n"
                "def busy(k):\n t=time.time()+k\n while time.time()<t: s.sendall(b'x'*6000); time.sleep(0.002)\n"
                "busy(0.5); time.sleep(0.12); busy(0.4); s.close()")
        child = subprocess.Popen(["ip", "netns", "exec", NS, sys.executable, "-c", code])
        c, _ = srv.accept()
        while c.recv(1 << 16):
            pass
        child.wait()
        time.sleep(0.15)
        p.drain()
        got = p.arrivals()
        still = [x for x in got if x[4] >= 40]
        self.assertTrue(still, got)
        self.assertTrue(90 <= max(x[4] for x in still) <= 160, got)
        self.assertLessEqual(len([x for x in still if x is not got[-1]]), 2, got)
        self.assertTrue(all(x[4] < 40 for x in got[1:4]), got)

    def test_when_the_helper_dies_python_takes_over(self):
        said = []
        p = self.make(emit=lambda *a: said.append(a))
        p.proc.kill()
        p.proc.wait()
        p.drain()
        time.sleep(0.5)
        self.assertGreater(len(p.drain()), 5)
        self.assertFalse(p.native)
        self.assertTrue(said)


class Without(unittest.TestCase):
    def test_no_helper_no_harm(self):
        p = HelperProber(["203.0.113.1"], "icmp-ts", 100, path="/nonexistent/iq-capture")
        p.start()
        self.assertFalse(p.native)
        p.stop()


if __name__ == "__main__":
    unittest.main()
