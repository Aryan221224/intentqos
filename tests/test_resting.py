"""An engine that costs next to nothing while nobody uses the internet, and is wide awake when somebody does."""
import os
import sys
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]

from engine_harness import Home  # noqa: E402

from intentqos import config as C  # noqa: E402
from intentqos.estimator import CapacityEstimator, Prober  # noqa: E402

LAP, PC = "192.168.50.10", "192.168.50.12"


class Resting(unittest.TestCase):
    def test_it_rests_only_when_nothing_is_going_on(self):
        with Home() as h:
            h.run(8)
            self.assertTrue(h.eng.resting, "an empty line")
            call = h.call(LAP)
            h.run(4)
            self.assertFalse(h.eng.resting, "a call is only 100 kbit/s, and matters")
            h.stop(call)
            h.run(3)
            self.assertFalse(h.eng.resting, "not at once: people pause")
            h.run(9)
            self.assertTrue(h.eng.resting)
            h.download(PC, 40)
            h.run(1)
            self.assertFalse(h.eng.resting)

    def test_a_no_qos_test_keeps_it_awake(self):
        with Home() as h:
            h.run(8)
            h.eng.set_bypass(True, 1.0)
            h.run(1)
            self.assertFalse(h.eng.resting)

    def test_the_first_packets_wake_it(self):
        """The loop itself: a look at two counters five times a second, everything else once a second."""
        with Home() as h:
            e, ticks, sent = h.eng, [], [0]
            e.resting = True
            e.tick = lambda now: ticks.append(time.monotonic())
            e.traffic.read = lambda: sent[0]
            e.estimator.wait = lambda s: time.sleep(s)
            e.running = True
            th = threading.Thread(target=e.run, daemon=True)
            th.start()
            time.sleep(2.3)
            n = len(ticks)
            self.assertTrue(2 <= n <= 4, n)
            sent[0] += 50_000
            t = time.monotonic()
            while len(ticks) == n and time.monotonic() - t < 2:
                time.sleep(0.01)
            woke = time.monotonic() - t
            e.running = False
            th.join(2)
            self.assertLess(woke, 0.35)


class Probing(unittest.TestCase):
    def setUp(self):
        self.p = Prober(["1.1.1.1", "8.8.8.8"], "icmp-ts", 100)
        self.e = CapacityEstimator(C.load(None), lambda *a: None, self.p)

    def pace(self, load=0.0, state="idle", climb=0, delta=0.0, passive=0.0, resting=False):
        d = self.e.down
        d.load, d.state, d.climb, d.delta = load, state, climb, delta
        self.e.pace_probes(passive, resting)
        return round(self.p.interval, 3)

    def test_probes_come_often_only_when_there_is_something_to_find_out(self):
        self.assertEqual(self.pace(resting=True), 1.0)
        self.assertEqual(self.pace(load=0.1, state="low"), 0.4)
        self.assertEqual(self.pace(load=0.6, state="low"), 0.1)
        self.assertEqual(self.pace(load=0.6, state="low", passive=50), 0.2, "TCP's own timestamps tell the same")
        self.assertEqual(self.pace(load=0.95, state="high", climb=3, passive=50), 0.05)
        self.assertEqual(self.pace(load=0.1, state="bloat"), 0.05)
        self.assertEqual(self.pace(load=0.1, state="low", delta=9.0), 0.1, "some delay with little traffic: look closer")

    def test_a_shorter_interval_counts_at_once(self):
        sent = []
        self.p.sock = mock.Mock(sendto=lambda pkt, a: sent.append(time.monotonic()))
        self.p.running = True
        self.p.pace(1.0)
        th = threading.Thread(target=self.p._tx, daemon=True)
        th.start()
        time.sleep(0.15)
        n, t = len(sent), time.monotonic()
        self.p.pace(0.05)
        while len(sent) == n and time.monotonic() - t < 1:
            time.sleep(0.002)
        self.assertLess(time.monotonic() - t, 0.1)
        self.p.running = False
        self.p.nap.set()
        th.join(1)

    def test_normal_delay_is_learned_as_fast_by_the_clock_however_rare_the_probes(self):
        got = []
        for every in (0.1, 1.0):
            self.setUp()
            self.p.interval = every
            t, key = 0.0, ("1.1.1.1", "rtt")
            self.e.baseline[key] = 10.0
            while t < 60:
                self.e._update_baseline(key, 14.0, 0.0)
                t += every
            got.append(self.e.baseline[key])
        self.assertAlmostEqual(got[0], got[1], delta=0.3)

    def test_packets_are_right(self):
        from intentqos.estimator import _csum
        for typ in (8, 13):
            for seq in (1, 40000, 65535):
                self.assertEqual(_csum(self.p._packet(typ, seq)), 0, "a packet with a right checksum adds up to zero")


class Routes(unittest.TestCase):
    def test_the_route_table_is_read_when_the_kernel_says_it_changed(self):
        with Home() as h:
            f = h.eng.failover.__class__(h.cfg, "wan0", lambda *a: None, pinger=mock.Mock(last_ok=None), routes=lambda: reads.append(1) or
                                         "Iface\tDestination\tGateway\tFlags\nwan0\t00000000\t0101A8C0\t0003\t0\t0\t0\t00000000\t0\t0\t0\n")
            reads, news = [], [False]
            f.news = mock.Mock(changed=lambda: news[0])
            for i in range(10):
                self.assertEqual(f.active_dev(now=100 + 0.2 * i), "wan0")
            self.assertEqual(len(reads), 1)
            news[0] = True
            f.active_dev(now=102.1)
            self.assertEqual(len(reads), 2)
            news[0] = False
            f.active_dev(now=120)
            self.assertEqual(len(reads), 3, "and now and then anyway")


if __name__ == "__main__":
    unittest.main()
