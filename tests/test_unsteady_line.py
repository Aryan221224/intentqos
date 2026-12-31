"""A line that is never the same for long: a Wi-Fi that others share, or a mobile network. Its speed changes every second or two, and
several times a minute it stands still for a moment. (The bench of 9 December stood on a campus Wi-Fi.)

Two things went wrong there. A line that stands still looks like one that has fallen: next to nothing comes, then there is a queue. Read
as a speed, that left the home at 2 Mbit/s for ten seconds while the line could carry 50. And after ninety changes in a minute the guard
let the rate only go down, so the home stayed at the lowest one it had reached."""
import collections
import os
import random
import sys
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]

from engine_harness import Home as EngineAtHome  # noqa: E402

from intentqos import config as C  # noqa: E402
from intentqos.estimator import CapacityEstimator  # noqa: E402
from intentqos.policy import decide, shield  # noqa: E402
from test_others_delay import Busy  # noqa: E402


def line(seed, low, high, hold=1.5, still=1.5, seconds=80.0):
    """[(from, kbit/s)]: another speed every `hold` seconds, and `still` times a second nothing for 20 to 200 ms."""
    r, t, plan = random.Random(seed), 0.0, []
    while t < seconds:
        t1, v = t + r.expovariate(1 / hold), r.uniform(low, high)
        while still:
            t0 = t + r.expovariate(still)
            if t0 >= t1:
                break
            plan += [(t, v), (t0, 300.0)]
            t = t0 + min(0.2, 0.02 * r.paretovariate(1.5))
        plan.append((t, v))
        t = max(t, t1)
    return plan


class Sender:
    """A TCP download: more under way with every round trip (as CUBIC does), a third less after a loss."""

    def __init__(self):
        self.window = self.top = 300.0                             # kbit
        self.lost_t = 0.0

    def lose(self, t):
        self.top, self.window, self.lost_t = self.window, max(24.0, 0.7 * self.window), t

    def grow(self, t, step):
        s, k = t - self.lost_t, (self.top * 0.3 / 4.8) ** (1 / 3)
        goal = 4.8 * (s - k) ** 3 + self.top
        self.window = max(min(self.window + 900.0 * step, goal), self.window + 300.0 * step)


class Home:
    """Five downloads over such a line. Everything that comes, the delay probes too, waits in the provider's queue, then in ours."""

    def __init__(self, plan, seed=1, live=False):
        self.plan, self.rnd, self.said, self.log = plan, random.Random(seed), [], []
        self.est = CapacityEstimator(C.load(None), lambda *a: None, prober=None)
        self.est.emit = lambda kind, msg, level="info": self.said.append(msg)
        self.est.live = live
        self.way = lambda t: 0.0                                   # ms that the way takes longer than at the start

    def run(self, seconds, step=0.002):
        e, d, senders = self.est, self.est.down, [Sender() for _ in range(5)]
        back, probes, looks = collections.deque(), collections.deque(), collections.deque(maxlen=17)
        t = theirs = ours = under = put = served = came = total = last_look = lost_t = 0.0
        next_look = next_probe = next_10ms = next_report = usual = moved = pause = 0.0
        reports, i = [], 0
        while t < seconds:
            while i + 1 < len(self.plan) and self.plan[i + 1][0] <= t:
                i += 1
            speed = self.plan[i][1]
            while back and back[0][0] <= t:
                under -= back.popleft()[1]
            new = max(0.0, min(400000.0 * step, sum(s.window for s in senders) - under)) if t > 1.0 else 0.0
            under, theirs, put = under + new, theirs + new, put + new
            x = min(theirs, speed * step)
            theirs, served, ours, total = theirs - x, served + x, ours + x, total + x + 60 * step
            while probes and probes[0][1] <= served + 1e-9 and (speed > 1000 or theirs <= 0):
                late = 1000 * (t - probes.popleft()[0]) + self.way(t)
                e.ingest([(t, "r", 10.0 + late, 5.0 + abs(self.rnd.gauss(0, 0.3)), 5.0 + late + abs(self.rnd.gauss(0, 0.3)))])
            y = min(ours, d.rate * step)
            ours, came = ours - y, came + y + 60 * step
            back.append((t + 0.02, y))
            if 1000 * ours / d.rate > 8.0 and t - lost_t > 0.04:
                s = max(senders, key=lambda s: s.window)
                if t - s.lost_t > 0.04:
                    s.lose(t)
                    lost_t = t
            for s in senders:
                s.grow(t, step)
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
                next_probe += Busy.pace(d, 0.1)
                probes.append((t, put))
            if t >= next_look:
                e.queued["down"], e.allowed["down"] = int(ours * 125), d.rate
                e.meter(reports)
                e.tick(t, came / max(step, t - last_look), 100.0)
                reports, came, last_look, next_look = [], 0.0, t, t + (e.hurry() or 0.2)
            self.log.append((t, 1000 * theirs / speed if speed > 1000 else None, d.rate, speed, x / step))
            t += step
        return self

    def used(self, a=8.0, b=1e9):
        """How much of what the line could bring, it brought (percent)."""
        v = [x for x in self.log if a <= x[0] < b]
        return 100 * sum(x[4] for x in v) / sum(x[3] for x in v)

    def queue(self, pct, a=8.0, b=1e9):
        v = sorted(x[1] for x in self.log if a <= x[0] < b and x[1] is not None)
        return v[min(len(v) - 1, int(len(v) * pct / 100))]


def mean(v):
    return sum(v) / len(v)


class AWholeMinute(unittest.TestCase):
    def test_a_line_that_stands_still_now_and_then_is_as_fast_as_it_was(self):
        homes = [Home(line(s, 90000.0, 90000.0), s).run(60) for s in range(3)]
        self.assertGreater(mean([h.used() for h in homes]), 84, homes[0].said[:6])        # (it was 76)
        self.assertLess(mean([h.queue(95) for h in homes]), 40)

    def test_a_wifi_that_others_share_is_used_well(self):
        homes = [Home(line(s, 15000.0, 60000.0), s).run(60) for s in range(4)]
        self.assertGreater(mean([h.used() for h in homes]), 72, homes[0].said[:6])        # (it was 51)
        self.assertLess(mean([h.queue(95) for h in homes]), 85)

    def test_with_more_care_while_somebody_talks(self):
        homes = [Home(line(s, 15000.0, 60000.0), s, live=True).run(60) for s in range(4)]
        self.assertGreater(mean([h.used() for h in homes]), 58, homes[0].said[:6])
        self.assertLess(mean([h.queue(95) for h in homes]), 70)

    def test_a_steady_line_is_left_alone(self):
        for speed in (40000.0, 100000.0):
            h = Home(line(1, speed, speed, still=0)).run(60)
            self.assertGreater(h.used(), 0.95 * 100 * min(speed, 95000.0) / speed - 2)
            self.assertLess(h.queue(98), 6, f"line {speed}: {h.said}")


class TheWayOrAQueue(unittest.TestCase):
    """Delay that stays while we hold back means a longer way (the home went over to 4G), and then what is normal is learned again.
    But a line that is slow for a moment, or stands still, keeps its queue for just as long."""

    def test_a_queue_is_never_taken_for_the_way(self):
        for s in range(4):
            h = Home(line(s, 3000.0, 20000.0, hold=2.5, still=3.0), s).run(60)
            self.assertEqual([m for m in h.said if "the way got" in m], [], f"seed {s}")

    def test_a_way_that_is_longer_for_good_is_learned_all_the_same(self):
        for s in range(3):
            h = Home(line(s, 15000.0, 60000.0), s)
            h.way = lambda t: 40.0 if t > 30 else 0.0
            h.run(60)
            self.assertTrue([m for m in h.said if "the way got" in m], f"seed {s}")
            self.assertGreater(h.used(37), 0.75 * h.used(8, 30), f"seed {s}: {h.used(8, 30):.0f} % before, {h.used(37):.0f} % after")


class Looks(unittest.TestCase):
    """One look after the other: (seconds later, Mbit/s that left our queue, bytes in it, delays, what the meter saw: the most, what
    was kept up, the last moment, and for how many ms nothing came)."""

    def home(self, *looks):
        f = Busy(lambda t: 100000.0, meter=True).run(5)
        self.said, self.est, self.t = f.said, f.est, 5.0
        return self.go_on(*looks)

    def go_on(self, *looks):
        e = self.est
        for dt, mbit, queued, delays, met in looks:
            for i, x in enumerate(delays):
                e.ingest([(self.t + dt * (i + 1) / len(delays), "r", 10.0, 5.0, 5.0 + x)])
            self.t += dt
            e.queued["down"] = queued
            e.allowed["down"] = e.down.rate
            e.meter([(self.t - 0.001, *(1000.0 * x for x in met[:3]), *met[3:])])
            e.tick(self.t, mbit * 1000.0, 100.0)
        return e.down

    STOOD = (0.2, 10, 0, [1, 1, 118], (88, 1, 0.3, 110))           # the line stood still for a tenth of a second and more

    def test_a_standstill_is_no_speed(self):
        d = self.home(self.STOOD)
        self.assertLess(d.rate, 50000, "we hold back at once, whatever it was")
        self.assertGreater(d.rate, 40000, self.said)
        self.assertTrue(self.est.hurry(), "and look again soon")

    def test_as_much_came_again_as_before(self):
        d = self.home(self.STOOD, (0.1, 60, 9000, [80, 60], (99, 60, 99)))
        self.assertGreater(d.rate, 60000, "what waited is let through")
        self.assertLess(d.rate, 80000, "but its queue has to go")
        d = self.go_on((0.1, 70, 9000, [30, 3, 1], (99, 98, 98)), (0.1, 70, 9000, [1, 1], (75, 75, 75)))
        self.assertGreater(d.rate, 88000, self.said)
        self.assertIsNone(self.est.hurry())
        self.assertGreater(d.line or 1e9, 88000, "and nothing was learned that would hold us back later")

    def test_a_line_that_fell_is_known_after_two_moments(self):
        d = self.home((0.2, 40, 0, [1, 10, 55], (88, 30, 12)), (0.1, 12, 60000, [70, 85], (30.1, 12, 30.1)), (0.1, 12, 60000, [80, 70], (30.1, 30.1, 30.1)))
        self.assertAlmostEqual(d.cap, 30100, delta=400, msg=self.said)
        self.go_on(*[(0.2, 25, 60000, [x, x], (30.1, 30.1, 30.1)) for x in (30, 5, 1, 1)], *[(0.2, 28, 60000, [1, 1], (28.6, 28.6, 28.6))] * 4)
        self.assertAlmostEqual(d.rate, 0.95 * 30100, delta=1500, msg=self.said)
        self.assertIsNone(self.est.hurry())

    def test_twice_means_two_moments_and_not_one_seen_twice(self):
        """When the line moves again the meter speaks at once, so two of its windows may overlap."""
        d = self.home(self.STOOD, (0.11, 40, 60000, [90, 80], (32, 10, 31, 0)), (0.03, 40, 60000, [75, 70], (32.5, 10, 32.5, 0)))
        self.assertTrue(d.doubt, self.said)
        d = self.go_on((0.08, 30, 60000, [60, 50], (32.4, 32.4, 32.4, 0)))
        self.assertAlmostEqual(d.cap, 32500, delta=600, msg=self.said)

    def test_when_nothing_tells_the_two_apart_go_back_in_quick_steps(self):
        d = self.home(self.STOOD, (0.1, 40, 9000, [60, 20], (50, 30, 36)))
        low = d.rate
        self.go_on(*[(0.1, low / 1000, 9000, [1, 1], (low / 1000, low / 1000, low / 1000))] * 2)
        self.assertGreater(d.rate, 1.2 * low)
        for _ in range(5):
            self.go_on((0.1, d.rate / 1000, 9000, [1, 1], (d.rate / 1000,) * 3))
        self.assertGreater(d.rate, 85000, self.said)

    def test_and_stop_where_a_queue_begins(self):
        """It had fallen, but its queue was gone before anybody could read the speed."""
        d, waits, worst = self.home(self.STOOD, (0.1, 30, 9000, [60, 20], (50, 20, 30))), 0.0, 0.0
        for _ in range(60):
            x = waits
            waits = max(0.0, waits + 100.0 * (d.rate / 50000.0 - 1.0))                      # the line carries 50 now
            worst = max(worst, waits)
            came = 50.0 if waits else d.rate / 1000
            self.go_on((0.1, min(d.rate / 1000, came), 0 if waits else 9000, [x, waits], (came,) * 3))
        self.assertLess(d.rate, 50000, self.said)
        self.assertGreater(d.rate, 42000, self.said)
        self.assertLess(worst, 80, self.said)

    def test_a_speed_that_is_known_counts_at_once(self):
        """It moved again, the rate was on its way back, and the line turned out to be slower all the same."""
        d = self.home(self.STOOD, (0.1, 40, 9000, [60, 20], (50, 30, 36)), (0.1, 45, 9000, [1, 1], (45, 45, 45)))
        self.assertGreater(d.rate, 55000, self.said)
        self.go_on((0.1, 52, 0, [9, 18], (52, 40, 52)), (0.1, 52, 0, [27, 36], (52, 52, 52)))
        self.assertAlmostEqual(d.cap, 52000, delta=500, msg=self.said)
        self.assertLess(d.rate, 50000, self.said)

    def test_a_little_less_than_we_let_through_is_the_line(self):
        d = self.home((0.2, 40, 0, [1, 10, 55], (88, 30, 12, 0)), (0.1, 30, 0, [40, 30], (30.1, 30.1, 30.1, 0)))
        self.assertAlmostEqual(d.cap, 30100, delta=300, msg=self.said)

    def test_after_looking_for_more_back_means_where_the_look_began(self):
        d = self.home()
        d.cap, d.rate, d.climb, d.from_cap = 80000.0, 84000.0, 3, 80000.0
        self.go_on((0.2, 10, 0, [1, 1, 118], (80, 1, 0.3, 110)), (0.1, 40, 9000, [60, 20], (50, 30, 36)), *[(0.1, 60, 9000, [1, 1], (60, 60, 60))] * 2)
        self.assertAlmostEqual(d.rate, 76000, delta=1500, msg=self.said)

    def test_a_cut_that_was_right_is_not_wondered_about_for_long(self):
        """On a steady line every look for more ends with a cut. The queue is gone, nothing speaks against it: that was that."""
        d = self.home()
        d.cap, d.rate, d.climb, d.from_cap = 80000.0, 84000.0, 3, 80000.0
        self.go_on((0.2, 80, 0, [3, 9, 14], (80.1, 80.1, 80.1, 0)))
        self.assertLess(d.rate, 78000, self.said)
        self.go_on(*[(0.1, d.rate / 1000, 9000, [1, 1], (d.rate / 1000,) * 3)] * 3)
        self.assertIsNone(self.est.hurry())
        self.assertAlmostEqual(d.rate, 76000, delta=1500, msg=self.said)

    def test_a_line_whose_speed_keeps_changing_is_not_given_seconds_of_patience(self):
        waits = {}
        for news in (0, 3):
            d = self.home()
            d.cap, d.rate, d.last_bloat = 40000.0, 38000.0, self.t
            d.news.extend(self.t - 9.0 * k - 1.0 for k in reversed(range(news)))
            t0 = self.t
            while d.rate < 44000 and self.t < t0 + 30:
                self.go_on((0.2, d.rate / 1000, 9000, [1, 1, 1], (d.rate / 1000,) * 3))
            waits[news] = self.t - t0
        self.assertLess(waits[3], 2.5)
        self.assertGreater(waits[0], 4.0, "a steady one is left alone for a while")


class Heard(unittest.TestCase):
    def test_the_engine_hears_the_native_helper(self):
        """The whole way: what the prober hands over is looked at by everybody who reads the meter, with four numbers (an older helper) or five."""
        from intentqos.estimator import Prober
        for more in ((), (72.0,)):
            f = Busy(lambda t: 100000.0).run(3)
            e = f.est
            e.prober = p = Prober(["r"], "icmp-ts", 100)
            p.arrivals = lambda more=more: [(3.1, 88000.0, 60000.0, 20000.0, *more)]
            e.tick(3.2, 80000.0, 100.0)
            self.assertEqual(e.came, (88000.0, 60000.0, 20000.0))
            self.assertEqual(e.still_t > 0, bool(more))


class Upload(unittest.TestCase):
    def home(self, rate=18000.0):
        f = Busy(lambda t: 100000.0).run(2)
        e = self.est = f.est
        self.said, self.t = f.said, 2.0
        self.go_on(12, 1.0)
        self.assertGreater(e.up.rate, 0.95 * rate)
        return e.up

    def go_on(self, n, *delays, mbit=None, dt=None, still=0.0):
        """Meanwhile little comes down: the answers to the upload."""
        for _ in range(n):
            step = dt or self.est.hurry() or 0.2
            self.est.ingest([(self.t + step * (i + 1) / (len(delays) + 1), "r", 10.0, 5.0 + x, 5.0) for i, x in enumerate(delays * (3 if len(delays) < 3 else 1))])
            self.t += step
            self.est.meter([(self.t - 0.001, 300.0, 250.0, 250.0, still)])
            self.est.tick(self.t, 300.0, self.est.up.rate if mbit is None else mbit * 1000.0)

    def test_an_upload_goes_on_after_a_standstill(self):
        d = self.home()
        self.go_on(1, 1.0, 120.0, 90.0, mbit=2.2, still=120.0)
        self.assertLess(d.rate, 10000)
        self.assertGreater(d.rate, 8000, "next to nothing went out: that is no speed")
        self.go_on(1, 40.0, 5.0, 1.0)
        self.go_on(5, 1.0, 1.0)
        self.assertGreater(d.rate, 17000, self.said)

    def test_moments_of_standstill_do_not_keep_it_from_looking_for_more(self):
        """The line stands still every three seconds. Each time the cut is taken back, so it says nothing about the speed, and the wait for
        the next look for more goes on: it does not begin again. (An upload stayed at 6.4 for half a minute where 15 were to be had.)"""
        d = self.home()
        d.cap, d.rate, d.last_bloat, t0 = 7000.0, 6600.0, self.t, self.t
        while self.t < t0 + 14:
            self.go_on(1, 1.0, 120.0, 90.0, mbit=0.8, still=110.0)
            self.go_on(1, 40.0, 5.0, 1.0)
            t1 = self.t
            while self.t < t1 + 2.8:
                self.go_on(1, 0.0)
        self.assertGreater(d.rate, 9000, self.said)

    def test_a_line_is_unsteady_as_a_whole(self):
        """The downloads showed it; the upload need not find out for itself."""
        d = self.home()
        d.cap, d.rate, d.last_bloat, t0 = 7000.0, 6600.0, self.t, self.t
        self.est.down.news.extend((self.t - 20.0, self.t - 9.0, self.t - 1.0))
        while d.rate < 9000 and self.t < t0 + 20:
            self.go_on(1, 0.0)
        self.assertLess(self.t - t0, 3.5)

    def test_quick_looks_do_not_blur_the_reading(self):
        """While a cut of the other direction is in doubt we look every tenth of a second. What left in one tenth is six packets more or
        less, a twentieth of a slow line. The speed is read from a quarter of a second, as always."""
        reads = []
        for wobble in (0.0, 400.0):
            d = self.home()
            d.cap, d.rate, d.climb, d.from_cap = 5000.0, 5400.0, 3, 5000.0
            for k in range(16):
                d.rate, slow = min(d.rate, 5400.0), 5150.0 + (wobble if k % 2 else -wobble)
                self.go_on(1, *([0.0] * 3 if k < 14 else [2.0, 3.0, 4.0] if k == 14 else [6.0, 7.0, 8.0]), mbit=slow / 1000, dt=0.1)
                if d.state == "bloat":
                    break
            reads.append(d.cap)
        self.assertLess(reads[0], 5200, self.said)
        self.assertAlmostEqual(reads[0], reads[1], delta=120)

    def test_one_that_really_fell_is_not_tried_again_and_again(self):
        """It carries 6 of its 20 now, and it stood still for a moment as well when that began."""
        d, waits, queue = self.home(), 0.0, []
        for _ in range(80):
            step, x = self.est.hurry() or 0.2, waits
            waits = max(0.0, waits + 1000.0 * step * (d.rate / 6000.0 - 1.0))
            queue.append(waits)
            self.go_on(1, x + (waits - x) / 3, x + (waits - x) * 2 / 3, waits, dt=step, still=0.0 if queue[1:] else 90.0)
        self.assertLess(d.rate, 6300, self.said)
        self.assertGreater(d.rate, 4500, self.said)
        self.assertIsNone(d.doubt)
        self.assertLess(max(queue[30:]), 40, self.said)


class WhatACallNeeds(unittest.TestCase):
    """On the backup line upstream a second at 1 Mbit/s left the upload there, and looking for more takes ten seconds. The camera of a video
    call needs 1.6, so its picture waited in our own queue for seconds, while the line carried 4."""

    def home(self, carries, rate=1000.0, wants=1600.0):
        f = Busy(lambda t: 100000.0).run(2)
        self.est, self.t, self.waits, self.ours, self.said = f.est, 2.0, 0.0, 0.0, f.said
        d = self.est.up
        for _ in range(10):
            self.look(20000.0, 300.0)
        d.rate, d.cap, d.cap_n, d.last_bloat, d.hold_increase_until, d.state = rate, rate, 2, self.t, self.t + 1.0, "settle"
        self.carries, self.wants = carries, wants
        return d

    def look(self, carries, wants, backup=1e9):
        d, dt, xs = self.est.up, 0.2, []
        for i in range(4):                                         # what the call wants goes first, a backup takes the rest
            self.ours = max(0.0, self.ours + (wants - d.rate) * dt / 4)
            self.waits = max(0.0, self.waits + 250.0 * dt * (min(d.rate, wants + backup) / carries - 1.0))
            xs.append((self.t + dt * (i + 1) / 4, "r", 10.0, 5.0 + self.waits, 5.0))
        self.est.ingest(xs)
        self.t += dt
        self.est.held["up"] = 1000.0 * self.ours / d.rate
        self.est.tick(self.t, 300.0, min(d.rate, wants + backup))

    def until(self, seconds, good):
        t0 = self.t
        while self.t < t0 + seconds:
            self.look(self.carries, self.wants)
            if good():
                return self.t - t0
        return 1e9

    def test_it_gets_that_quickly_where_the_line_carries_it(self):
        d = self.home(4000.0)
        self.assertLess(self.until(10, lambda: d.rate >= 1700), 2.6, self.said)
        self.ours = 0.0
        self.assertLess(self.waits, 5)

    def test_without_a_call_there_is_no_hurry(self):
        d = self.home(4000.0, wants=300.0)
        self.assertGreater(self.until(10, lambda: d.rate >= 1700), 6.0)

    def test_and_does_not_ask_all_the_time_where_it_does_not(self):
        """Each look for more makes a small queue, and that costs the call as well."""
        d, waits = self.home(1300.0), []
        t0, n0 = self.t, len(self.said)
        while self.t < t0 + 30:
            self.look(self.carries, self.wants)
            self.ours = min(self.ours, 300.0)                      # (the oldest pictures are thrown away)
            waits.append(self.waits)
        self.assertLess(sum(w > 20 for w in waits) / len(waits), 0.12, self.said[n0:])
        self.assertLess(max(waits), 60)
        self.assertGreater(d.rate, 1000)


class TheGuard(unittest.TestCase):
    """At most so many changes a minute. When they are used up, the rate can still go down at once, and up once a second."""

    def ask(self, rate, since):
        cfg = C.load(None)
        plan = lambda r: decide(cfg, {"down": r, "up": 18000.0}, None, [])      # noqa: E731
        return shield(cfg, plan(rate), plan(10000.0), {"down": (2000, 95000), "up": (500, 19000)}, 9999, None, since)

    def test_the_home_is_not_left_at_the_lowest_speed(self):
        self.assertTrue(self.ask(20000.0, 0.3).held)
        self.assertFalse(self.ask(20000.0, 1.1).held)
        self.assertTrue(self.ask(10300.0, 1.1).held, "small steps can wait")
        self.assertFalse(self.ask(5000.0, 0.0).held)

    def test_a_line_that_changes_every_second_has_enough_of_them(self):
        self.assertGreaterEqual(C.load(None)["policy"]["max_changes_per_minute"], 180)


class TheEngine(unittest.TestCase):
    def test_it_looks_again_soon_while_a_cut_is_in_doubt(self):
        with EngineAtHome() as h:
            e, ticks = h.eng, []
            e.resting, e.tick, e.estimator.wait = False, lambda now: ticks.append(time.monotonic()), lambda s: time.sleep(s)
            e.estimator.hurry = lambda: 0.05 if 3 <= len(ticks) < 9 else None
            e.running = True
            th = threading.Thread(target=e.run, daemon=True)
            th.start()
            time.sleep(1.8)
            e.running = False
            th.join(2)
            gaps = [b - a for a, b in zip(ticks, ticks[1:])]
            self.assertLess(max(gaps[2:8]), 0.12, gaps)
            self.assertGreater(min(gaps[:2] + gaps[8:]), 0.13, gaps)

    def test_with_all_changes_used_up_the_speed_still_comes_back(self):
        with EngineAtHome() as h:
            h.run(2)
            e, rate = h.eng, [30000.0]
            e.estimator.tick = lambda now, down, up: (rate[0], 18000.0)
            h.run(1)
            e.cfg["policy"]["max_changes_per_minute"] = 0
            rate[0] = 4000.0
            h.run(0.6)
            self.assertLess(e.enforcer.applied["down"]["rate"], 5000, "down at once")
            rate[0] = 40000.0
            h.run(0.6)
            self.assertLess(e.enforcer.applied["down"]["rate"], 5000)
            for _ in range(3):
                e.enforcer.changes = [t - 1.1 for t in e.enforcer.changes]                  # (a second later, by the real clock)
                h.run(0.25)
            self.assertGreater(e.enforcer.applied["down"]["rate"], 30000)


if __name__ == "__main__":
    unittest.main()
