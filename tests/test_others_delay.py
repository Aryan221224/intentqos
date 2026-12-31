"""Delay that somebody else causes, on a line that we keep busy. In the evening the provider's network holds everybody up for a
moment now and then; neighbours on the same cable do; so does a mobile network. Sending less does not help then, and a home that
answers every time with half its speed ends up with nothing (this one used to fall to 2 Mbit/s).

What tells the two apart is our own queue. As long as packets wait there, the line brings more than we let through, so it has
not become slower. When it really has, our queue runs dry within a few hundredths of a second, because less arrives than leaves."""
import collections
import random
import unittest

from intentqos import config as C
from intentqos.estimator import CapacityEstimator


class Busy:
    """A download (or a film in 4K: `share` of our rate, in pieces) whose sender sends a new packet for each one that arrives,
    and a little more until our queue holds `room` ms. line(t): kbit/s. others: (time, ms, seconds) of extra delay."""

    def __init__(self, line, seed=1, share=1.0, room=15.0, piece=None, every=4.0, others=(), meter=False):
        self.looks_of = collections.deque(maxlen=17) if meter else None         # what the native helper sees: the bytes so far, every 10 ms
        self.line, self.share, self.room, self.piece, self.every, self.others = line, share, room, piece, every, list(others)
        self.said: list = []
        self.est = CapacityEstimator(C.load(None), lambda *a: None, prober=None)
        self.est.emit = lambda kind, msg, level="info": self.said.append(msg)
        self.rnd, self.log = random.Random(seed), []

    def run(self, seconds, tick=0.2, probe=0.1, step=0.005):
        e, d = self.est, self.est.down
        rtt = collections.deque([d.rate * self.share * step] * int(0.02 / step))      # what left our queue, on its way back as answers
        theirs = mine = came = total = 0.0
        most = held = last = n_look = 0.0
        todo = 1e12 if self.piece is None else 0.0
        t = n_tick = n_probe = 0.0
        n_piece = 1.0
        while t < seconds:
            line, ours = self.line(t), min(d.rate, max(self.share * d.rate, 8000.0))      # (a film always gets what it needs)
            if self.piece and t >= n_piece:
                if todo <= 0:
                    rtt = collections.deque([ours * step] * len(rtt))
                todo += self.piece * self.rnd.uniform(0.9, 1.1)
                n_piece += self.every
            back = rtt.popleft()
            full = 1000.0 * mine / ours
            x = min(todo, back * (1.0 if full > self.room else 1.03))
            todo -= x
            theirs += x
            y = min(theirs, line * step)
            theirs -= y
            mine += y
            total += y + 100.0 * step
            if self.looks_of is not None and t >= n_look:
                n_look += 0.01
                self.looks_of.append(total)
                w = self.looks_of
                if len(w) == 17:
                    last, before = (w[16] - w[8]) / 0.08, (w[8] - w[0]) / 0.08
                    most, held = max(most, last), max(held, min(last, before))
            z = min(mine, ours * step)
            mine -= z
            rtt.append(z)
            came += z + 100.0 * step
            if t >= n_probe:
                n_probe += self.pace(d, probe)
                far = sum(ms for t0, ms, s in self.others if t0 <= t < t0 + s)
                e.ingest([(t, "r", 10.0, 5.0 + abs(self.rnd.gauss(0, 0.5)), 5.0 + 1000.0 * theirs / line + far + abs(self.rnd.gauss(0, 0.5)))])
            if t >= n_tick:
                e.queued["down"], e.allowed["down"] = int(mine * 125), ours
                if self.looks_of is not None:
                    e.meter([(t, most, held, last)])
                    most = held = 0.0
                e.tick(t, came / tick, 100.0)
                came = 0.0
                n_tick += tick
            self.log.append((t, 1000.0 * theirs / line, d.rate))
            t += step
        return self

    @staticmethod
    def pace(d, probe):
        """As estimator.pace_probes: twice as often while there is something to find out."""
        return probe / 2 if d.climb or d.drain_until or d.state in ("bloat", "settle", "check", "rebaseline") else probe

    def rate(self, a, b):
        v = [r for t, _, r in self.log if a <= t < b]
        return sum(v) / len(v)

    def lowest(self, a, b):
        return min(r for t, _, r in self.log if a <= t < b)

    def delay(self, a, b, pct=99):
        v = sorted(q for t, q, _ in self.log if a <= t < b)
        return v[min(len(v) - 1, int(len(v) * pct / 100))]


class Upload(Busy):
    """A backup keeps the upload busy. What we send waits in the modem, which holds `buffer` ms of the plan's speed."""

    def __init__(self, line, seed=1, others=(), buffer=250.0):
        super().__init__(line, seed, others=others)
        self.buffer = buffer

    def run(self, seconds, tick=0.2, probe=0.1, step=0.005):
        e, d, theirs, went, t, n_tick, n_probe = self.est, self.est.up, 0.0, 0.0, 0.0, 0.0, 0.0
        while t < seconds:
            line, x = self.line(t), d.rate * step
            theirs = min(theirs + x, self.buffer * 20.0)
            went += x
            theirs -= min(theirs, line * step)
            if t >= n_probe:
                n_probe += self.pace(d, probe)
                far = sum(ms for t0, ms, s in self.others if t0 <= t < t0 + s)
                e.ingest([(t, "r", 10.0, 5.0 + 1000.0 * theirs / line + far + abs(self.rnd.gauss(0, 0.5)), 5.0 + abs(self.rnd.gauss(0, 0.5)))])
            if t >= n_tick:
                e.tick(t, 100.0, went / tick)
                went = 0.0
                n_tick += tick
            self.log.append((t, 1000.0 * theirs / line, d.rate))
            t += step
        return self


def jumps(seed, n=20, seconds=120):
    rnd = random.Random(seed)
    return [(rnd.uniform(10, seconds), rnd.uniform(40, 120), 0.3) for _ in range(n)]


class Others(unittest.TestCase):
    def test_a_download_goes_on(self):
        for seed in range(6):
            f = Busy(lambda t: 100000.0, seed=seed, others=jumps(seed)).run(130)
            self.assertGreater(f.rate(10, 130), 80000, f"seed {seed}: {[m for m in f.said if '->' in m][:3]}")
            self.assertGreater(f.lowest(10, 130), 70000, f"seed {seed}")

    def test_a_film_in_4k_goes_on(self):
        for seed in range(6):
            f = Busy(lambda t: 100000.0, seed=seed, share=0.6, piece=100000.0, others=jumps(seed)).run(130)
            self.assertGreater(f.rate(10, 130), 80000, f"seed {seed}: {[m for m in f.said if '->' in m][:3]}")

    def test_a_longer_one_costs_little(self):
        """Two seconds of it could be a queue of ours that does not go away: hold back a little and see."""
        f = Busy(lambda t: 100000.0, others=[(20.0, 60.0, 2.0)]).run(40)
        self.assertGreater(f.lowest(20, 40), 70000, [m for m in f.said if "->" in m])
        self.assertGreater(f.rate(30, 40), 80000)


    def test_an_upload_goes_on(self):
        """Upstream the queue is in the modem, behind us, so ours says nothing. But no queue empties faster than time passes:
        80 ms that are gone from one look to the next were not ours, and the cut they caused is taken back."""
        for seed in range(6):
            f = Upload(lambda t: 20000.0, seed=seed, others=[(t, max(ms, 60.0), s) for t, ms, s in jumps(seed)]).run(130)
            self.assertGreater(f.rate(10, 130), 14500, f"seed {seed}: {[m for m in f.said if '->' in m][:3]}")

    def test_delay_that_comes_back_with_our_speed_is_ours(self):
        """Not every line has a plain queue. Where the delay is there above some speed and gone below it, at once, taking the cut
        back brings it back: twice is enough to believe it."""
        class Step(Upload):
            def run(self, seconds):
                e, d, t = self.est, self.est.up, 0.0
                while t < seconds:
                    for k in range(4):
                        x = 60.0 if t > 10 and d.rate > 9000.0 else 0.0
                        e.ingest([(t + k * 0.05, "r", 10.0, 5.0 + x + abs(self.rnd.gauss(0, 0.5)), 5.0)])
                    t += 0.2
                    e.tick(t, 100.0, d.rate)
                    self.log.append((t, x, d.rate))
                return self
        f = Step(None).run(60)
        self.assertLess(f.rate(20, 60), 10500, [m for m in f.said][:6])

    def test_a_longer_way_on_a_busy_line(self):
        """Another route, 40 ms longer, for good: learned within two seconds, and nobody pays for it."""
        for kind, plan in ((Busy, 90000.0), (Upload, 18000.0)):
            f = kind(lambda t, p=plan: p / 0.9, others=[(20.0, 40.0, 1e9)]).run(40)
            self.assertGreater(f.rate(24, 40), 0.88 * plan, f"{kind.__name__}: {[m for m in f.said][:4]}")
        f = Busy(lambda t: 100000.0, others=[(20.0, 40.0, 1e9)]).run(40)
        self.assertGreater(f.lowest(20, 40), 70000, "our own queue says that the line brings as much as before")


class Ours(unittest.TestCase):
    """And a line that really gets slower is followed as quickly as before."""

    def test_a_deep_drop(self):
        for seed in range(6):
            for speed in (50000.0, 20000.0, 10000.0):
                f = Busy(lambda t, s=speed: 100000.0 if t < 20 else s, seed=seed).run(40)
                self.assertLess(f.rate(20.6, 21), 1.05 * speed, f"line {speed}, seed {seed}: within half a second")
                self.assertLess(f.delay(23, 40), 25, f"line {speed}, seed {seed}")
                self.assertGreater(f.rate(23, 40), 0.7 * speed, f"line {speed}, seed {seed}")

    def looks(self, *looks, noise=None, news=()):
        """A download fills the line for five seconds; then these looks: (seconds later, Mbit/s that came, bytes in our queue, delays,
        and what the meter saw: the most, what was kept up, the last moment). `noise`: how much the delay jitters on this line; `news`:
        when it had another speed than we thought."""
        f = Busy(lambda t: 100000.0).run(5)
        e, t = f.est, 5.0
        e.down.noise = noise or e.down.noise
        e.down.news.extend(news)
        for dt, mbit, queued, delays, *met in looks:
            for i, x in enumerate(delays):
                e.ingest([(t + dt * (i + 1) / len(delays), "r", 10.0, 5.0, 5.0 + x)])
            t += dt
            e.queued["down"] = queued
            e.came = None
            if met:
                e.meter([(t, *(1000.0 * x for x in met[0]))])
            e.tick(t, mbit * 1000.0, 100.0)
        self.said, self.est, self.t = f.said, e, t
        return e.down

    def go_on(self, d, seconds, line, delay=1.0, jitter=0.0):
        """Everything we let through is asked for, and the line brings what it can; no queue is seen. -> the highest rate"""
        top, up, rnd = 0.0, d is self.est.up, random.Random(1)
        for _ in range(int(seconds / 0.25)):
            self.t += 0.25
            came = min(d.rate, line)
            for i in range(3):
                x = delay + abs(rnd.gauss(0, jitter))
                self.est.ingest([(self.t - 0.16 + 0.08 * i, "r", 10.0, 5.0 + (x if up else 0.0), 5.0 + (0.0 if up else x))])
            self.est.queued["down"] = 0
            if up:
                self.est.tick(self.t, 100.0, came)
            else:
                self.est.meter([(self.t, came, came, came)])
                self.est.tick(self.t, came, 100.0)
            top = max(top, d.rate)
        return top

    def test_one_look_is_enough(self):
        """The line was full, now a fifth arrives, nothing waits in our queue any more and the delay rises: that is a slower line,
        at the first look. (The queue is often gone again by the second: the answers to our packets are stuck in the upload's queue
        for a moment, and when they are let go, everything comes at once. By then we have to be ready.)"""
        d = self.looks((0.25, 20, 0, [1, 1, 43]))
        self.assertLess(d.rate, 21000)
        self.assertAlmostEqual(d.cap, 20000, delta=500)
        d = self.looks((0.05, 88, 30000, [1]), (0.25, 20, 0, [1, 66, 26]))
        self.assertLess(d.rate, 21000)

    def test_a_download_that_ends_is_none(self):
        self.assertGreater(self.looks((0.25, 20, 0, [1, 1, 1]), (0.25, 1, 0, [0, 1, 1])).rate, 85000)
        self.assertGreater(self.looks((0.25, 20, 0, [1, 7, 3]), (0.25, 1, 0, [0, 1, 1])).rate, 85000, "a breath of delay")
        self.assertGreater(self.looks((0.25, 60, 40000, [1, 40, 3]), (0.25, 88, 40000, [1, 1, 1])).rate, 85000, "packets still wait here")

    def test_a_jump_shortly_after_the_line_was_full(self):
        """Looks come quicker when something happens. The memory of a full line is kept by the clock, not by looks."""
        d = self.looks((0.25, 30, 9000, [1, 1, 12]), (0.05, 20, 0, [12]), (0.05, 20, 0, [14]), (0.05, 20, 0, [14]), (0.25, 20, 0, [33, 38, 42]))
        self.assertLess(d.rate, 21000)

    def test_both_directions_fall_and_the_answers_are_stuck(self):
        """The upload's queue holds the probes and the answers to the download back: for a second nothing is heard of the download's
        delay, only that little comes. When it is heard, it counts, though the line was full a second ago and not just now."""
        f = Busy(lambda t: 100000.0).run(5)
        e, t = f.est, 5.0
        for dt, mbit, up, down in ((0.25, 10, [0, 0, 87, 141], [0, 0, 0, 0]), (0.25, 10, [154, 162, 158, 145], [1, 0, 0, 4]), (0.25, 15, [85, 78, 63, 53], [0, 7, 7, 1]),
                                   (0.25, 20, [17, 0, 0, 0], [22, 39, 51, 52])):
            for i, (u, d) in enumerate(zip(up, down)):
                e.ingest([(t + dt * (i + 1) / 4, "r", 10.0, 5.0 + u, 5.0 + d)])
            t += dt
            e.queued["down"] = 0
            e.tick(t, mbit * 1000.0, 4900.0 if t > 5.3 else 19000.0)
        self.assertGreater(e.up.last_decrease, 5.0, "the upload was cut at once")
        self.assertLess(e.down.rate, 21000)

    def test_a_queue_that_stands_while_films_are_held_back(self):
        """Seen in the live lab: the line falls to a fifth while three TVs and a download run. After the cut the TVs run into their own
        limit (a part of the line), so packets wait in our queue although the line is the slower of the two, and for a moment as much
        leaves the provider's queue as comes in. A delay that stands still like this is a queue all the same and no longer way."""
        d = self.looks((0.25, 20, 0, [1, 30, 62]), *[(0.2, 19.5, 25000, [66, 66, 65])] * 8)
        self.assertEqual(d.rebaselines, 0, self.said)
        self.assertLess(d.rate, 15000, "it holds back further until the queue is gone")

    def test_the_line_fell_in_the_middle_of_a_look(self):
        """What came in the whole look is then half old speed, half new. The meter's last 80 ms are the new one alone. (Measured in the
        live lab, fourteen drops: 20.0 to 20.1 Mbit/s each time, where the look said up to 45.)"""
        d = self.looks((0.25, 45, 0, [1, 10, 44], (84, 84, 20)))
        self.assertAlmostEqual(d.cap, 20000, delta=500)
        d = self.looks((0.25, 30, 0, [1, 10, 44], (84, 84, 6)))
        self.assertGreater(d.cap, 28000, "but a gap of a moment is no speed")
        d = self.looks((0.25, 14.4, 0, [1, 20, 33], (20.1, 14, 8.2)))
        self.assertGreater(d.cap, 14300, "and when the whole look belongs to the slow line, the most of it counts")

    def test_a_first_reading_that_was_too_low_is_put_right_at_once(self):
        """When a line falls, the answers get stuck for a moment and so do the senders: the last look before the cut can end in a gap, and
        6 were read where the line carries 20. A television then stood still for four seconds. But what comes while we let through
        less is at least the line's speed, and nobody can send more over a line than it carries."""
        gap = (0.25, 14.4, 0, [1, 10, 26], (88, 88, 6.5))
        d = self.looks(gap, (0.1, 9, 25000, [20, 8], (20.1, 20.1, 20.1)), *[(0.2, 6, 60000, [1, 1], (8, 8, 6))] * 9)
        self.assertAlmostEqual(d.cap, 20100, delta=500, msg=self.said)
        self.assertGreater(d.rate, 18000, self.said)
        d = self.looks(gap, (0.1, 9, 25000, [30, 40], (20.1, 20.1, 20.1)), (0.2, 6, 25000, [45, 30], (20.1, 20.1, 20.1)))
        self.assertAlmostEqual(d.cap, 20100, delta=500, msg=self.said)
        d = self.looks(gap, (0.1, 9, 25000, [20, 8], (88, 46, 20.1)), *[(0.2, 6, 60000, [1, 1], (8, 8, 6))] * 9)
        self.assertAlmostEqual(d.cap, 20100, delta=500, msg="windows that reach back before the cut do not count")

    def test_the_first_reading_after_a_fall_is_tried_soon(self):
        """The senders can stall for so long that nobody sees the line busy again: 10.6 were read where it carries 20, and with the usual
        four seconds of patience and a slow start that was the home's speed for seven seconds. Now the first look for more comes as
        soon as the queue is gone. Where the reading was right it costs a few milliseconds of queue, once."""
        fall = (0.25, 14.4, 0, [1, 10, 26], (88, 88, 10.6)), *[(0.25, 9, 0, [x, 1, 1], (10.6, 10.6, 10.6)) for x in (8, 1, 1, 1, 1, 1, 1)]
        d = self.looks(*fall)
        self.assertAlmostEqual(d.cap, 10600, delta=300, msg=self.said)
        self.go_on(d, 3.5, 20100.0)
        self.assertGreater(d.rate, 17500, self.said)
        d = self.looks(*fall)
        while not d.climb:
            self.go_on(d, 0.25, 10600.0)
        for x in (6, 9, 12):                                       # the line answers with a queue
            self.t += 0.25
            self.est.ingest([(self.t - 0.16 + 0.08 * i, "r", 10.0, 5.0, 5.0 + x + i) for i in range(3)])
            self.est.meter([(self.t, 10600.0, 10600.0, 10600.0)])
            self.est.tick(self.t, 10600.0, 100.0)
        self.assertLess(d.rate, 10600, self.said)
        self.assertLess(self.go_on(d, 3.5, 10600.0), 10600, "then the home is left alone for as long as ever")
        for live in (True, False):                                 # (where the line falls all the time, each look costs a call something)
            d = self.looks(*fall, news=(4.0, 4.5, 4.9))
            self.est.live = live
            self.assertEqual(self.go_on(d, 2.5, 10600.0) > 10600, not live, self.said)

    def test_a_first_reading_that_was_too_high_is_put_right_within_a_second(self):
        """The queue at the provider stands and 20 arrive, less than we let through: that is the line, although packets of the films
        wait in our queue for their own share."""
        d = self.looks((0.25, 24.2, 0, [1, 30, 79]), *[(0.2, 20, 25000, [x, x + 5, x + 10], (20.1, 20.1, 20.1)) for x in (90, 95, 95, 100, 110, 120)])
        self.assertLess(d.rate, 20000, self.said)
        self.assertLess(d.cap, 20500, self.said)

    def test_a_look_that_ends_before_the_meter_has_seen_anything(self):
        """The meter speaks ten times a second and its windows are 80 ms long. When none lies wholly after the cut yet, it has said
        nothing about the line, and nothing is not zero: the home would be cut to the minimum for that moment."""
        d = self.looks((0.25, 40, 0, [1, 30, 79], (84, 84, 40)), (0.07, 20, 25000, [90, 92], (20.1, 20.1, 20.1)))
        self.assertAlmostEqual(d.cap, 20100, delta=600, msg=self.said)

    def test_a_failover_changes_the_speed_and_the_way(self):
        """The provider switched to 4G: a fifth of the speed and 15 ms more. The first cut emptied the queue so well that only the longer
        way was left to see, and with it the speed went back to 85 of 20 Mbit/s: a second queue, a second after the first."""
        d = self.looks((0.25, 30, 0, [1, 10, 45], (84, 84, 16)))
        self.go_on(d, 3, 20000.0, delay=17.0)
        self.assertTrue(any("the way got" in x for x in self.said), self.said)
        self.assertLess(d.rate, 22500, self.said)
        self.assertGreater(d.rate, 14500, "the steps back that the longer way caused are taken back with it")

    def test_the_deeper_the_queue_still_is_the_less_we_let_through(self):
        """Senders like BBR go on for ten round trips as if nothing had happened. A cut reckoned from the first 20 ms then left 45 ms of
        queue standing for most of a second, each time the home had looked for more speed."""
        fall = (0.25, 30, 0, [1, 10, 20], (84, 84, 20.1))
        full = (20.1, 20.1, 20.1)
        shallow = self.looks(fall, (0.25, 14, 60000, [25, 22, 20], full)).rate
        d = self.looks(fall, (0.25, 14, 60000, [80, 90, 100], full))
        self.assertAlmostEqual(d.cap, 20100, delta=200)
        self.assertLess(d.rate, 0.8 * shallow, self.said)
        d = self.looks(fall, (0.25, 14, 60000, [80, 90, 100], full), (0.25, 13, 60000, [60, 40, 20], full))
        self.assertGreater(d.rate, 0.85 * shallow, "and it comes back as the queue goes")

    def test_what_came_the_line_can_carry(self):
        """In the first second after a failover little came, and 9 were read where the line carries 20. A television stood still for four
        seconds, although pieces of 20 had come soon after: nobody can send more over a line than it carries."""
        low = [(0.25, 9, 0, [1, 12, 45], (88, 9.3, 8)), *[(0.25, 8, 9000, [3, 1, 2], (8.2, 8, 8))] * 6]
        d = self.looks(*low, (0.25, 14.7, 280000, [3, 2, 4], (20.8, 20.4, 13.4)), *[(0.25, 14, 200000, [3, 2, 4], (16, 15, 14))] * 10)
        self.assertAlmostEqual(d.cap, 20400, delta=300, msg=self.said)
        self.assertGreater(d.rate, 18000, self.said)
        self.assertLess(self.looks(*low, *[(0.25, 14, 200000, [3, 2, 4], (20.8, 9.5, 14))] * 6).cap, 10000, "80 ms may be a jam that dissolves")

    def test_a_failover_whose_queue_was_hardly_seen(self):
        """The answers were stuck in the upload, so the downloads stopped before a queue of theirs could be seen: only the 15 ms of the longer
        way showed. All the same a full line fell, and with the way the speed must not come back: 85 of 20 Mbit/s made 275 ms."""
        d = self.looks((0.25, 18, 0, [1, 2, 19], (93, 17, 16.6)), (0.25, 12, 60000, [21, 18, 22], (21, 17, 18.5)), (0.25, 13, 30000, [18, 20, 19], (19, 17, 13)),
                       (0.25, 13, 30000, [18, 21, 19], (14, 13, 13)), (0.25, 13, 30000, [20, 18, 19], (14, 13, 13)), (0.25, 13, 30000, [20, 18, 19], (14, 13, 13)))
        self.assertTrue(any("the way got" in x for x in self.said), self.said)
        self.assertLess(d.rate, 25000, self.said)
        # the way alone: for a moment nothing comes, then what was under way does, as fast as ever
        d = self.looks((0.25, 18, 0, [1, 2, 19], (93, 17, 16.6)), (0.25, 60, 60000, [21, 18, 22], (92, 90, 88)), *[(0.25, 40, 30000, [18, 20, 19], (60, 50, 40))] * 5)
        self.assertGreater(d.rate, 75000, self.said)

    def test_more_comes_than_we_let_through(self):
        """Delay on a line that brings as much as we let through may be somebody else's, and we wait a moment to see. But when more comes
        than that, a queue of ours is running over at the provider: 200 ms of it grew while we waited."""
        fall = (0.25, 30, 0, [1, 10, 45], (84, 84, 20.1)), (0.25, 14, 60000, [60, 30, 4], (20.1, 20.1, 20.1))
        d = self.looks(*fall, *[(0.25, 17, 9000, [2, 1, 3], (17, 17, 17))] * 14, (0.25, 19.0, 60000, [41, 52, 57], (20.3, 20.1, 20.1)), noise=1.6)
        self.assertLess(d.rate, 0.85 * 20100, self.said)
        n = d.rate
        d = self.looks(*fall, *[(0.25, 17, 9000, [2, 1, 3], (17, 17, 17))] * 14, (0.25, 19.0, 60000, [41, 52, 57], (19.0, 19.0, 19.0)), noise=1.6)
        self.assertGreater(d.rate, n, "somebody else's: wait")

    def test_two_looks_shortly_after_each_other(self):
        """When the line changes we look again at once, and then the meter has nothing new to say. That is not: nothing came."""
        d = self.looks((0.25, 30, 0, [1, 10, 45], (84, 84, 20.1)), (0.25, 14, 60000, [60, 50, 40], (20.1, 20.1, 20.1)))
        e = self.est
        e.meter([])
        self.assertAlmostEqual(e.came[1], 20100, delta=1)
        e.tick(self.t + 0.02, 14000.0, 100.0)
        self.assertLess(d.rate, 0.9 * d.cap)
        self.t += 0.5
        e._ticked = self.t
        e.meter([])
        self.assertEqual(e.came[1], 0.0, "but after half a second it is")

    def test_a_queue_that_does_not_shrink_at_once_is_no_longer_way(self):
        """While the senders go on, the provider's queue stays as long as it is although we let a tenth less through. More comes than we let
        out: that is a queue. (Taken for a longer way, it stayed, and the speed went up by a tenth.) It has to go, down to the last ten
        milliseconds; and only then we settle."""
        d = self.looks((0.25, 30, 0, [1, 10, 45], (84, 84, 20.1)), (0.25, 14, 60000, [60, 30, 4], (20.1, 20.1, 20.1)), noise=2.6)
        self.go_on(d, 7.5, 20100.0, jitter=4.0)
        self.assertGreater(d.rate, 20100, "it looks for more")
        n = len(self.said)
        for x in (18, 24, 25, 23, 24, 24):
            self.est.ingest([(self.t + 0.08 * (i + 1), "r", 10.0, 5.0, 5.0 + x + i) for i in range(3)])
            self.t += 0.25
            self.est.queued["down"] = 60000
            self.est.meter([(self.t, 20100.0, 20100.0, 20100.0)])
            self.est.tick(self.t, d.rate, 100.0)
        self.assertFalse(any("the way got" in x for x in self.said[n:]), self.said[n:])
        self.assertLess(d.rate, 0.85 * 20100, "it does not move, so we let still less through")
        for x in (12, 9):
            self.est.ingest([(self.t + 0.08 * (i + 1), "r", 10.0, 5.0, 5.0 + x + i) for i in range(3)])
            self.t += 0.25
            self.est.meter([(self.t, 20100.0, 20100.0, 20100.0)])
            self.est.tick(self.t, d.rate, 100.0)
            self.assertLess(d.rate, 0.91 * 20100, "not empty yet")

    def test_on_a_line_that_jitters_looking_for_more_is_done_with_care(self):
        """A queue shows late there. Going up by a twentieth at each look, we were an eighth over the line when it did."""
        d = self.looks((0.25, 30, 0, [1, 10, 45], (84, 84, 20.1)), (0.25, 14, 60000, [60, 30, 4], (20.1, 20.1, 20.1)), noise=2.6)
        self.assertAlmostEqual(d.cap, 20100, delta=200)
        self.assertLess(self.go_on(d, 40, 20100.0, jitter=4.0), 1.09 * 20100, self.said)
        self.assertGreater(self.go_on(d, 14, 100000.0, jitter=4.0), 85000, "and when the line is really back, the home has it soon")

    def test_a_reading_a_little_too_low_is_no_faster_line(self):
        """18.4 were read where the line carries 20.4. Going up from there we passed the reading by a seventh, took the line for a faster one
        that had come back, and went on in double steps, up to 24.8. Faster is only a line that brings clearly more than was read."""
        d = self.looks((0.25, 30, 0, [1, 10, 45], (84, 84, 18.4)), (0.25, 14, 60000, [60, 30, 4], (18.4, 18.4, 18.4)))
        self.assertAlmostEqual(d.cap, 18400, delta=200)
        d.noise = 2.6
        self.assertLess(self.go_on(d, 25, 20400.0, jitter=4.0), 1.1 * 20400, self.said)
        self.assertGreater(d.rate, 0.9 * 20400, "and the reading has been put right")
        self.assertGreater(self.go_on(d, 16, 100000.0, jitter=4.0), 85000, "and when the line is really back, the home has it soon")

    def test_a_call_on_a_line_that_jitters_is_not_disturbed_every_eight_seconds(self):
        """After a fall we look for more every eight seconds, because the speed will probably come back. On a line that jitters each time
        costs a call half a second with 50 ms more. So with somebody live the wait doubles there as on any other line, and the return of
        the old line shows by itself: the way is shorter again."""
        fall = (0.25, 30, 0, [1, 10, 45], (84, 84, 20.1)), (0.25, 14, 60000, [60, 30, 4], (20.1, 20.1, 20.1))
        looks = {}
        for live in (False, True):
            d = self.looks(*fall)
            self.est.live, n = live, len(self.said)
            self.go_on(d, 90, 20100.0, jitter=4.0)
            looks[live] = sum("looked for more" in x for x in self.said[n:])
        self.assertGreaterEqual(looks[False], 7)
        self.assertLessEqual(looks[True], 4)
        while sum("looked for more" in x for x in self.said[n:]) == looks[True]:
            self.go_on(d, 0.25, 20100.0, jitter=4.0)
        self.go_on(d, 3, 20100.0, jitter=4.0)                      # (it has just looked: by itself it would wait for half a minute now)
        self.go_on(d, 10, 100000.0, delay=-15.0)
        self.assertGreater(d.rate, 85000, self.said[-3:])

    def test_a_call_on_a_line_that_jitters_gets_a_little_more_air(self):
        """Senders like BBR test every few round trips whether a quarter more goes through. A twentieth below the line that makes a queue of
        50 ms every few seconds; a tenth below there is room for it."""
        fall = (0.25, 30, 0, [1, 10, 45], (84, 84, 20.1)), (0.25, 14, 60000, [60, 30, 4], (20.1, 20.1, 20.1))
        share = {}
        for live, jitter in ((False, 4.0), (True, 0.3), (True, 4.0)):
            d = self.looks(*fall, noise=0.65 * jitter)             # (as it is after half a minute)
            self.est.live = live
            self.go_on(d, 2, 20100.0, jitter=jitter)
            share[live, jitter] = d.rate / d.cap
        self.assertAlmostEqual(share[False, 4.0], 0.95, delta=0.01)
        self.assertAlmostEqual(share[True, 0.3], 0.95, delta=0.01)
        self.assertAlmostEqual(share[True, 4.0], 0.90, delta=0.01)

    def test_a_queue_empties_as_fast_as_the_line_is(self):
        """So when clearly less comes than the line has just shown it can bring, there is no queue, and the delay of that moment is the way.
        The home need not go down to a fifth of a slow line to find that out (nobody could watch a film meanwhile)."""
        full = (20.1, 20.1, 20.1)
        looks = [(0.25, 30, 0, [1, 10, 45], (84, 84, 20.1)), (0.25, 14, 60000, [60, 50, 35], full), (0.25, 15, 60000, [22, 17, 18], (20.1, 18, 15.5))]
        lowest = 1e9
        for n in range(1, 4):
            d = self.looks(*looks, *[(0.25, 15.8, 30000, [18, 17, 21], (15.9, 15.8, 15.8))] * n)
            lowest = min(lowest, d.rate)
        self.assertTrue(any("the way got 18 ms longer" in x for x in self.said), self.said)
        self.assertGreater(d.rate, 18500, self.said)
        self.assertGreater(lowest, 12000)

    def test_an_upload_after_a_failover_does_not_wait_for_its_speed(self):
        """A symmetric fibre line became a phone's 4G with 8 Mbit/s up. What the modem's queue shows in that moment is a poor reading (it is
        full in a blink, and then nothing grows any more), and the longer way looks like a queue that does not go away. The backup then
        waited at 2 Mbit/s for seventeen seconds. Once the way is known, there is nothing to wait for."""
        cfg = C.load(None)
        cfg["link"].update(up_mbit=100.0)
        self.said, self.t = [], 0.0
        self.est = e = CapacityEstimator(cfg, lambda kind, msg, level="info": self.said.append(msg), prober=None)
        self.go_on(e.up, 5, 1e6)
        for dt, mbit, delays in ((0.25, 85, [2, 2, 2]), (0.14, 9, [118, 149]), (0.25, 3, [146, 121, 116, 110, 103]), (0.25, 2.7, [62, 44, 29, 16, 20, 18])):
            e.ingest([(self.t + dt * (i + 1) / len(delays), "r", 10.0, 5.0 + x, 5.0) for i, x in enumerate(delays)])
            self.t += dt
            e.tick(self.t, 100.0, 1000.0 * mbit)
        self.go_on(e.up, 1.5, 8160.0, delay=17.0)
        self.assertTrue(any("the way got" in x for x in self.said), self.said)
        self.go_on(e.up, 4.5, 8160.0, delay=17.0, jitter=4.0)
        self.assertGreater(e.up.rate, 0.75 * 8160, self.said)

    def test_a_limit_goes_up_as_long_as_somebody_uses_it(self):
        """A fibre line was replaced by a phone's 4G, and the first reading was too low: 16 for 20. When the rate had passed that, the line
        seemed to be coming back, and the limit went up in double steps to 27.8 although no more than 20 ever came. On a noisy line the
        queue shows late, so that cost the call 100 ms. Raising a limit that nobody uses up teaches nothing."""
        d = self.looks((0.25, 30, 0, [1, 10, 44], (84, 84, 16)))
        self.assertAlmostEqual(d.cap, 16000, delta=1000)
        top = self.go_on(d, 30, 20000.0, jitter=4.0)
        self.assertGreater(d.rate, 17000, self.said)
        self.assertLess(top, 24500, self.said)
        self.assertGreater(self.go_on(d, 12, 100000.0, jitter=4.0), 85000, "and when the line is really back, the home has it soon")

    def test_the_queue_of_a_fall_is_gone_soon(self):
        """What was under way when the line fell still arrives, so the queue goes on growing after the first look. It has to be emptied
        all the same: with a clearly lower speed, and for as long as it stands."""
        for seed in range(6):
            f = Busy(lambda t: 100000.0 if t < 20 else 20000.0, seed=seed).run(24)
            over = sum(1 for t, q, _ in f.log if t >= 20 and q > 30) * 0.005
            self.assertLess(over, 1.1, f"seed {seed}: seconds with more than 30 ms")

    def test_the_modem_is_emptied_in_one_go(self):
        """An upload that falls to a half, a quarter or a tenth: the queue in the modem is emptied until it is gone. (It used to stop when
        the time it had reckoned with was over, and what was left then stayed for another second at nearly the line's speed.)"""
        for speed, most in ((10000.0, 0.75), (5000.0, 1.3), (2000.0, 3.9)):
            f = Upload(lambda t, s=speed: 20000.0 if t < 20 else s).run(32)
            self.assertLess(sum(1 for t, q, _ in f.log if t >= 20 and q > 30) * 0.005, most, f"line {speed}: {f.said[:4]}")
            self.assertGreater(f.rate(24, 32), 0.7 * speed, f"line {speed}")

    def test_two_probes_that_were_held_up_differently_on_their_way(self):
        """Both directions fell. Two probes leave 20 ms apart, but the second waits 60 ms longer in the upload's queue, so 80 ms pass
        at the other end before its answer comes back through the download's queue. That this one is gone by then proves nothing."""
        f = Busy(lambda t: 100000.0).run(5)
        e, t = f.est, 5.25
        e.ingest([(t - 0.02, "r", 10.0, 5.0, 5.0), (t - 0.01, "r", 50.0, 5.0, 45.0)])
        e.queued["down"] = 0
        e.tick(t, 20000.0, 100.0)
        self.assertLess(e.down.rate, 21000, "the cut")
        cut = e.down.rate
        e.ingest([(t + 0.20, "r", 100.0, 45.0, 55.0), (t + 0.23, "r", 110.0, 105.0, 5.0)])
        e.tick(t + 0.25, 15000.0, 100.0)
        self.assertLess(e.down.rate, 1.5 * cut, f.said)

    def test_a_small_drop(self):
        """Our queue takes longer to run dry then, and the provider's grows as slowly."""
        for seed in range(6):
            for speed in (80000.0, 85000.0):
                f = Busy(lambda t, s=speed: 100000.0 if t < 20 else s, seed=seed).run(60)
                self.assertLess(f.delay(20, 60, 100), 60, f"line {speed}, seed {seed}")
                self.assertLess(f.delay(23, 60), 25, f"line {speed}, seed {seed}")
                self.assertGreater(f.rate(23, 60), 0.75 * speed, f"line {speed}, seed {seed}")


    def test_an_upload_that_gets_much_slower(self):
        """The modem then holds more than a second. That is a queue, however long, and not a longer way."""
        for seed in range(3):
            for speed, buffer in ((10000.0, 250.0), (5000.0, 250.0), (2000.0, 250.0), (2000.0, 1000.0)):
                f = Upload(lambda t, s=speed: 20000.0 if t < 20 else s, seed=seed, buffer=buffer).run(60)
                self.assertLess(f.delay(40, 60), 25, f"line {speed}, modem {buffer} ms, seed {seed}: {f.said[:5]}")
                self.assertGreater(f.rate(40, 60), 0.6 * speed, f"line {speed}, modem {buffer} ms, seed {seed}")


if __name__ == "__main__":
    unittest.main()
