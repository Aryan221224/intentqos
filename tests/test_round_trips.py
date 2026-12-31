"""Many networks answer no ICMP timestamps: a provider's filter, a laptop that shares its Wi-Fi, a mobile network. Then a probe only tells the
round trip, and a queue in the one direction looks like a queue in the other.

Found with the emulated line of the scenarios, whose server had always answered timestamps until then. Without them a line that fell to
a fifth was blamed on the upload, because the upload happened to use a larger part of what it was allowed. The downloads were never held
back, and a call waited 1.26 s for as long as the line was slow. After that the engine took the delay for a longer way."""
import collections
import os
import random
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]

from intentqos import config as C  # noqa: E402
from intentqos.estimator import CapacityEstimator  # noqa: E402

BUFFER = {"down": 25000.0, "up": 5000.0}                           # kbit in the modem: a quarter of a second at 100 and at 20 Mbit/s


class Sender:
    """A TCP connection: more under way with every round trip (as CUBIC does), a third less after a loss."""

    def __init__(self):
        self.window = self.top = 200.0                             # kbit
        self.lost_t = -9.0

    def lose(self, t):
        if t - self.lost_t > 0.05:
            self.top, self.window, self.lost_t = self.window, max(24.0, 0.7 * self.window), t

    def grow(self, t, step):
        s, k = t - self.lost_t, (self.top * 0.3 / 4.8) ** (1 / 3)
        self.window = max(min(self.window + 900.0 * step, 4.8 * (s - k) ** 3 + self.top), self.window + 200.0 * step)


class Way:
    """One direction: `ours` is what waits in the router, `theirs` what waits at the provider (down) or in the modem (up)."""

    def __init__(self, senders):
        self.senders, self.back = [Sender() for _ in range(senders)], collections.deque()
        self.ours = self.theirs = self.under = self.put = self.served = self.got = self.log_t = 0.0

    def lose(self, t):
        if self.senders:
            max(self.senders, key=lambda s: s.window).lose(t)

    def asks(self, t, step):
        while self.back and self.back[0][0] <= t:
            self.under -= self.back.popleft()[1]
        x = max(0.0, min(400000.0 * step, sum(s.window for s in self.senders) - self.under))
        self.under += x
        for s in self.senders:
            s.grow(t, step)
        return x


class Home:
    """line(t) -> (down, up) in Mbit/s; way(t) -> ms that the way takes longer than at the start."""

    def __init__(self, line, timestamps=False, downs=4, ups=2, live=False, seed=1, way=lambda t: 0.0, meter=True, start=1.0):
        self.line, self.timestamps, self.way, self.meter, self.t0 = line, timestamps, way, meter, start
        self.rnd, self.said, self.log = random.Random(seed), [], []
        self.down, self.up = Way(downs), Way(ups)
        self.est = CapacityEstimator(C.load(None), lambda *a: None, prober=None)
        self.est.emit = lambda kind, msg, level="info": self.said.append((round(self.t, 1), msg))
        self.est.live, self.t = live, 0.0
        self.est.max_seen = 0.0

    def run(self, until, step=0.002):
        e, dn, up = self.est, self.down, self.up
        probes, second = collections.deque(), collections.deque()
        looks, reports = collections.deque(maxlen=17), []
        total = next_look = next_probe = next_10ms = next_report = last_tick = moved = usual = pause = 0.0
        while self.t < until:
            t = self.t
            cd, cu = (1000.0 * x for x in self.line(t))
            wd, wu = 1000.0 * dn.theirs / cd, 1000.0 * up.theirs / cu
            # down: provider's queue, line, our queue
            x = dn.asks(t, step) if t > self.t0 else 0.0
            dn.theirs, dn.put = dn.theirs + x, dn.put + x
            if dn.theirs > BUFFER["down"]:
                dn.under -= dn.theirs - BUFFER["down"]
                dn.put -= dn.theirs - BUFFER["down"]
                dn.theirs = BUFFER["down"]
                dn.lose(t)
            y = min(dn.theirs, cd * step)
            dn.theirs, dn.served, dn.ours, total = dn.theirs - y, dn.served + y, dn.ours + y, total + y + 60.0 * step
            z = min(dn.ours, e.down.rate * step)
            dn.ours, dn.got = dn.ours - z, dn.got + z
            if z:
                dn.back.append((t + 0.02 + (wu + self.way(t)) / 1000.0, z))
            if 1000.0 * dn.ours / e.down.rate > 8.0 and t - dn.log_t > 0.04:
                dn.lose(t)
                dn.log_t = t
            # up: our queue, modem's queue, line
            up.ours += up.asks(t, step) if t > self.t0 else 0.0
            z = min(up.ours, e.up.rate * step)
            up.ours, up.got, up.theirs, up.put = up.ours - z, up.got + z, up.theirs + z, up.put + z
            if up.theirs > BUFFER["up"]:
                up.under -= up.theirs - BUFFER["up"]
                up.put -= up.theirs - BUFFER["up"]
                up.theirs = BUFFER["up"]
                up.lose(t)
            y2 = min(up.theirs, cu * step)
            up.theirs, up.served = up.theirs - y2, up.served + y2
            if y2:
                up.back.append((t + 0.02 + (wd + self.way(t)) / 1000.0, y2))
            if 1000.0 * up.ours / e.up.rate > 8.0 and t - up.log_t > 0.04:
                up.lose(t)
                up.log_t = t
            # a probe waits in the modem and then at the provider
            while probes and probes[0][1] <= up.served + 1e-9:
                t0, _ = probes.popleft()
                second.append((t0, t, dn.put))
            while second and second[0][2] <= dn.served + 1e-9:
                t0, t1, _ = second.popleft()
                a, b = 1000.0 * (t1 - t0), 1000.0 * (t - t1)
                n, m = abs(self.rnd.gauss(0, 0.3)), abs(self.rnd.gauss(0, 0.3))
                more = self.way(t)
                e.ingest([(t, "r", 20.0 + a + b + n + m + more, *((5.0 + a + n + more / 2, 5.0 + b + m + more / 2) if self.timestamps else (None, None)))])
            if t >= next_10ms:                                     # what the native helper sees and says (meter_look in iq-capture.c)
                next_10ms += 0.01
                looks.append(total)
                if len(looks) == 17:
                    a, b, last = (looks[8] - looks[0]) / 0.08, (looks[16] - looks[8]) / 0.08, (looks[16] - looks[15]) / 0.01
                    again, moves = False, 6 * last >= usual
                    pause = max(pause, 1000 * (t - 0.01 * moves - moved))
                    if moves:
                        again, moved, usual = 1000 * (t - 0.01 - moved) >= 40, t, max(b, 0.9 * usual)
                    if again or t >= next_report:
                        reports.append((t, max(a, b), min(a, b), b, pause))
                        next_report, pause = t + 0.1, 0.0
            if t >= next_probe:
                p = 0.1
                if any(d.climb or d.drain_until or d.state in ("bloat", "settle", "check", "rebaseline") for d in (e.down, e.up)):
                    p = 0.05
                next_probe += p
                probes.append((t, up.put))
            if t >= next_look:
                e.queued.update(down=int(dn.ours * 125), up=int(up.ours * 125))
                e.allowed["down"] = e.down.rate
                if self.meter:
                    e.meter(reports)
                dt = max(step, t - last_tick)
                e.tick(t, dn.got / dt + 60.0, up.got / dt + 60.0)
                dn.got = up.got = 0.0
                reports, last_tick, next_look = [], t, t + (e.hurry() or 0.2)
            self.log.append((t, wd, wu, y / step / cd, y2 / step / cu, e.down.rate, e.up.rate))
            self.t += step
        return self

    def waits(self, a, b, pct=99):
        """What a call waits at the line, both directions together (ms). (Not while the line stands still: that is nobody's queue.)"""
        v = sorted(x[1] + x[2] for x in self.log if a <= x[0] < b and self.line(x[0])[0] >= 1.0)
        return v[min(len(v) - 1, int(len(v) * pct / 100))]

    def good_after(self, t0, most=30.0, end=1e9):
        """Seconds after t0 until a call waits less than `most` ms and does so from then on."""
        return max([x[0] for x in self.log if t0 <= x[0] < end and x[1] + x[2] > most], default=t0) - t0

    def used(self, a, b, up=False):
        v = [x[4 if up else 3] for x in self.log if a <= x[0] < b]
        return 100.0 * sum(v) / len(v)

    def back_after(self, t0, mbit, up=False):
        """Seconds after t0 until that much is allowed again."""
        return next((x[0] - t0 for x in self.log if x[0] >= t0 and x[6 if up else 5] >= 1000.0 * mbit), 1e9)


FIFTH = lambda t: (100.0, 20.0) if t < 15 or t >= 45 else (20.0, 4.0)                                                      # noqa: E731


class OnlyRoundTrips(unittest.TestCase):
    def test_a_line_that_falls_is_followed(self):
        for seed in (1, 2, 3):
            h = Home(FIFTH, seed=seed).run(45)
            self.assertLess(h.good_after(15.0, 40.0), 4.0, f"seed {seed}: {h.said[:12]}")
            self.assertGreater(h.used(20, 45), 75, h.said[:12])
            self.assertGreater(h.used(20, 45, up=True), 65, h.said[:12])


class TheLineIsBack(unittest.TestCase):
    """Only one direction at a time looks for more, or a round trip would not tell whose queue it is."""

    def back(self, pauses, seconds=40, piece=lambda i: False, up_line=20000.0):
        """20/4 Mbit/s had been read, the line carries 100/20 again, and both are wanted. pauses(look) -> which of the two is not, this once.
        piece(look) -> the next piece of a film begins: for a moment the downloads come as fast as the line is, and wait at the provider.
        -> seconds until each has most of its speed"""
        e = CapacityEstimator(C.load(None), lambda *a: None, prober=None)
        rnd, t, at = random.Random(1), 100.0, {}
        for d, best, cap in ((e.down, 89000.0, 20000.0), (e.up, 18800.0, 4000.0)):
            d.best, d.best_t, d.fell_t, d.cap, d.cap_n, d.rate, d.last_bloat, d.work, d.work_t = best, t, t, cap, 1, 0.95 * cap, t, 1.0, t
        queue = 0.0                                                # ms that the upload waits in the modem
        for i in range(int(seconds / 0.2)):
            t += 0.2
            poured, queue = piece(i) and e.down.rate > 0.6 * e.down.max, max(0.0, queue + 200.0 * (0.98 * e.up.rate / up_line - 1.0))
            come = (99000.0 if poured else 0.98 * e.down.rate) * rnd.uniform(0.98, 1.02)
            e.meter([(t - 0.1, come, come, come, 0.0), (t, come, come, come, 0.0)])
            for k in (0.19, 0.14, 0.09, 0.04):
                e.ingest([(t - k, "r", 20.0 + abs(rnd.gauss(0, 0.3)) + queue + (9.0 - 30.0 * k if poured else 0.0), None, None)])
            idle = pauses(i)
            e.tick(t, e.down.rate * (0.6 if "d" in idle else 0.98), min(up_line, e.up.rate * (0.6 if "u" in idle else 0.98)))
            for d, most in ((e.down, 80000.0), (e.up, 16000.0)):
                if d.rate >= most:
                    at.setdefault(d.name, t - 100.0)
        self.est = e
        return at.get("down", 1e9), at.get("up", 1e9)

    def test_one_after_the_other(self):
        down, up = self.back(lambda i: "")
        self.assertLess(max(down, up), 25)

    def test_they_do_not_wait_for_each_other(self):
        """A film pauses, and so the other direction begins as well. From then on each waited for the other to finish: 48 seconds at half
        the speed (one run in five of the slow line that recovers)."""
        for name, pauses in (("downloads", lambda i: "d" if i % 10 == 7 else ""), ("uploads", lambda i: "u" if i % 10 == 7 else ""),
                             ("both", lambda i: "du"[i // 7 % 2] if i % 7 == 3 else "")):
            down, up = self.back(pauses)
            self.assertLess(max(down, up), 25, f"{name} pause now and then: {down:.0f} and {up:.0f} s")

    def test_the_downloads_own_moments_are_not_the_uploads(self):
        """With the downloads at full speed every piece of a film waits at the provider for a moment, and each time that ended the upload's
        look for more: 47 seconds at 8 of 20 Mbit/s. While more of the downloads comes than we let through, the queue is theirs."""
        for every in (15, 20, 25):
            down, up = self.back(lambda i: "", piece=lambda i, n=every: i % n == 3)
            self.assertLess(max(down, up), 25, f"a piece every {every / 5:.0f} s: {down:.0f} and {up:.0f} s")

    def test_and_where_the_upload_ends_it_is_found_all_the_same(self):
        down, up = self.back(lambda i: "", seconds=60, piece=lambda i: i % 20 == 3, up_line=9000.0)
        self.assertLess(down, 25)
        self.assertTrue(7000 < self.est.up.rate < 10000, self.est.up.rate)


class WhatTheHomeIsTold(unittest.TestCase):
    """The way to the internet in milliseconds, for the page and the reports."""

    def path(self, baseline, down=0.0, up=0.0, trips=False):
        from types import SimpleNamespace as O

        from intentqos.experience import ExperienceTracker
        x, e, seen = ExperienceTracker.__new__(ExperienceTracker), CapacityEstimator(C.load(None), lambda *a: None, prober=None), []
        x.path, e.baseline, e.down.delta, e.up.delta, e.trips = O(add=seen.append), baseline, down, up, trips
        x.observe_path(e)
        return seen[0]

    def test_every_reflector_has_a_clock_of_its_own(self):
        b = {("a", "up"): 60.0, ("a", "down"): -40.0, ("b", "up"): -20.0, ("b", "down"): 42.0, ("c", "rtt"): 25.0}
        self.assertEqual(self.path(b), 20.0, "there and back by one clock, not the least of two")
        self.assertEqual(self.path({("c", "rtt"): 25.0}), 25.0)

    def test_one_delay_is_not_counted_twice(self):
        self.assertEqual(self.path({("c", "rtt"): 25.0}, 30.0, 30.0, trips=True), 55.0)
        self.assertEqual(self.path({("a", "up"): 10.0, ("a", "down"): 10.0}, 30.0, 5.0), 55.0)


if __name__ == "__main__":
    unittest.main()
