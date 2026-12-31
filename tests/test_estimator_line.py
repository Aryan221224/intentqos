"""The estimator against a simulated line: how fast it finds a new line speed, drains the queue and then sits still."""
import os
import random
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from intentqos import config as C  # noqa: E402
from intentqos.estimator import CapacityEstimator  # noqa: E402


class Line:
    """TCP downloads and uploads through our shaper and a modem queue, in small fluid steps.

    The senders keep a window of data under way and send as fast as it is acknowledged (so a slower line slows them at
    once, but what is under way piles up in the modem); the window grows until our shaper's queue drops, then shrinks.
    up: sender -> shaper -> modem queue -> line. down: line queue (at the provider) -> line -> shaper -> receiver.
    starts: at these times a new transfer begins on a quiet line. Every byte acknowledged lets it send two, as TCP does,
    until our shaper has dropped something, so for a moment more than the line carries is under way.
    bursts: at these times 25 ms worth of packets come within a tenth of a second (the next piece of a film), and then the
    big transfer backs off."""

    def __init__(self, cap, demand=1e9, noise=1.0, tick=0.2, probe=0.1, buffer_ms=1000, seed=1, rtt=0.03, path=None, one_way=True, starts=(), bursts=()):
        self.starts, self.bursts = list(starts), list(bursts)
        self.one_way = one_way                                        # False: the probed servers answer pings only
        self.path = path or (lambda t: {"down": 0.0, "up": 0.0})      # ms the way to the internet got longer
        self.cfg = C.load(None)
        self.est = CapacityEstimator(self.cfg, lambda *a: None, prober=None)
        self.est.prober = None
        self.cap, self.demand, self.noise, self.dt, self.probe, self.buf = cap, demand, noise, tick, probe, buffer_ms
        self.rnd, self.rtt = random.Random(seed), rtt
        self.log = []

    def run(self, seconds):
        e, t, step = self.est, 0.0, 0.005
        n = int(self.rtt / step)
        line, ours, win, cut = ({d: v for d in ("down", "up")} for v in (0.0, 0.0, 0.0, -9.0))
        ack = {d: [0.0] * n for d in line}
        carried = {d: 0.0 for d in line}
        next_probe = next_tick = 0.0
        for d in line:
            win[d] = min(self.demand, self.cap(0)[d]) * self.rtt
            ack[d] = [win[d] / n] * n
        longer = {d: 0 for d in line}
        rush = {d: False for d in line}                            # still doubling
        begun = not self.starts
        if self.starts:
            for d in line:
                win[d], ack[d] = 3000.0 * self.rtt, [3000.0 * self.rtt / n] * n
        while t < seconds:
            if self.starts and t >= self.starts[0]:
                begun = bool(self.starts.pop(0))
                for d in line:
                    win[d], rush[d], wait = 5000.0 * self.rtt, True, {k: 0.0 for k in line}
            cap, way = self.cap(t), self.path(t)
            if self.bursts and t >= self.bursts[0]:
                for d in line:
                    line[d] += 0.025 / 20 * cap[d]
                    if t >= self.bursts[0] + 0.1:
                        win[d] *= 0.4
                if t >= self.bursts[0] + 0.1:
                    self.bursts.pop(0)
            for d in line:                                 # acknowledgements travel the longer way (or the shorter one again)
                k = int(way[d] / 1000 / step)
                ack[d] = [0.0] * (k - longer[d]) + ack[d] if k > longer[d] else ack[d][longer[d] - k:]
                longer[d] = k
            for d in ("down", "up"):
                r = getattr(e, d).rate
                under = line[d] + ours[d] + sum(ack[d])
                send = max(0.0, win[d] - under)
                first, second = (line, ours) if d == "down" else (ours, line)
                lim1, lim2 = (cap[d], r) if d == "down" else (r, cap[d])
                first[d] += send
                x = min(first[d], lim1 * step)
                first[d] -= x
                second[d] += x
                if second is line:
                    second[d] = min(second[d], cap[d] * self.buf / 1000)
                y = min(second[d], lim2 * step)
                second[d] -= y
                ack[d] = ack[d][1:] + [y]
                carried[d] += y if d == "down" else x
                full = ours[d] / r > 0.012 or line[d] / cap[d] > 0.98 * self.buf / 1000
                if rush[d]:                                    # (the first drop comes when our queue has stood for a while)
                    wait[d] = wait[d] + step if ours[d] / r > 0.005 else 0.0
                    win[d] += ack[d][0]
                    if wait[d] > 0.1:
                        rush[d], cut[d], win[d] = False, t, 0.5 * win[d]
                elif not begun:
                    pass
                elif full and t - cut[d] > self.rtt + way[d] / 1000 + ours[d] / r + line[d] / cap[d]:
                    cut[d] = t
                    win[d] *= 0.7
                elif not full:
                    win[d] = min(self.demand * self.rtt * 1.5, win[d] + cap[d] * self.rtt * 1.2 * step)
            if t >= next_probe:
                next_probe += self.probe
                up = 5 + way["up"] + line["up"] / cap["up"] * 1000 + abs(self.rnd.gauss(0, self.noise))
                dn = 5 + way["down"] + line["down"] / cap["down"] * 1000 + abs(self.rnd.gauss(0, self.noise))
                e.ingest([(t, "r", up + dn, up, dn) if self.one_way else (t, "r", up + dn, None, None)])
            if t >= next_tick:
                e.tick(t, carried["down"] / self.dt, carried["up"] / self.dt)
                carried = {d: 0.0 for d in line}
                next_tick += self.dt
            self.log.append((round(t, 3), {d: line[d] / cap[d] * 1000 for d in line}, {d: getattr(e, d).rate for d in line}, dict(cap)))
            t += step
        return self

    def show(self, d, a, b, every=0.2):
        last = -1.0
        for x in self.log:
            if a <= x[0] < b and x[0] - last >= every - 1e-6:
                last = x[0]
                print(f"{x[0]:6.2f} queue {x[1][d]:6.1f} ms  rate {x[2][d]:8.0f} of {x[3][d]:8.0f}")

    def delay(self, d, a, b):
        return sorted(x[1][d] for x in self.log if a <= x[0] < b)

    def used(self, d, a, b):
        """Mean share of the line our shaper allows (never more than all of it)."""
        xs = [min(1.0, x[2][d] / x[3][d]) for x in self.log if a <= x[0] < b]
        return sum(xs) / len(xs)


def pct(v, p):
    return v[min(len(v) - 1, int(p / 100 * len(v)))]


def drop(t):
    return {"down": 100000.0, "up": 20000.0} if t < 15 else {"down": 20000.0, "up": 5000.0}


class FindsTheLine(unittest.TestCase):
    def test_after_a_drop_to_a_fifth_the_queue_is_gone_within_a_second_and_a_half(self):
        for seed in range(4):
            L = Line(drop, seed=seed).run(40)
            for d in ("down", "up"):
                after = L.delay(d, 16.5, 30)                 # then only the small, short looks for more speed
                self.assertLess(pct(after, 95), 12, f"{d} seed {seed}: queue still there")
                self.assertLess(after[-1], 45, f"{d} seed {seed}")
                self.assertLess(max(L.delay(d, 15, 20)), 420, f"{d} seed {seed}: peak")

    def test_and_the_line_is_used_well_soon_after(self):
        for seed in range(4):
            L = Line(drop, seed=seed).run(40)
            for d in ("down", "up"):
                self.assertGreater(L.used(d, 17, 25), 0.88, f"{d} seed {seed}")
                self.assertGreater(L.used(d, 25, 40), 0.89, f"{d} seed {seed}")

    def test_on_a_steady_line_it_sits_still_just_below_the_line(self):
        L = Line(lambda t: {"down": 80000.0, "up": 15000.0}, seed=3).run(120)
        for d in ("down", "up"):
            v = L.delay(d, 30, 120)
            self.assertLess(pct(v, 95), 8, d)
            self.assertGreater(L.used(d, 30, 120), 0.90, d)

    def test_a_download_that_begins_is_not_a_slower_line(self):
        for seed in range(4):
            for noise in (0.4, 1.5):
                L = Line(lambda t: {"down": 100000.0, "up": 20000.0}, seed=seed, noise=noise, rtt=0.02 + 0.01 * seed, starts=(12, 25 + 0.07 * seed, 40)).run(55)
                for d in ("down", "up"):
                    for a in (12, 25, 40):
                        self.assertGreater(L.used(d, a + 1, a + 11), 0.85, f"{d} seed {seed} noise {noise}: after the start at {a} s")

    def test_a_burst_on_a_full_line_is_not_a_slower_line(self):
        """Seen in the test network: the next piece of a film arrives, the delay jumps by 10 ms for a moment, the download
        beside it backs off, and half the line's speed was taken for all of it."""
        for seed in range(6):
            rnd = random.Random(seed)
            L = Line(lambda t: {"down": 100000.0, "up": 20000.0}, seed=seed, noise=0.3, probe=0.05, tick=0.25,
                     bursts=[4 * k + rnd.uniform(0, 3) for k in range(1, 14)]).run(60)
            for d in ("down", "up"):
                self.assertGreater(min(x[2][d] / x[3][d] for x in L.log), 0.80, f"{d} seed {seed}")
                self.assertGreater(L.used(d, 3, 60), 0.88, f"{d} seed {seed}")

    def test_it_follows_the_line_back_up(self):
        """However long the line was slow, and in a calm hour too."""
        for calm in (False, True):
            for back in (22, 27, 35, 50, 80):
                L = Line(lambda t: {"down": 20000.0, "up": 5000.0} if 15 <= t < back else {"down": 100000.0, "up": 20000.0}, seed=back)
                L.est.calm = calm
                L.run(back + 40)
                for d in ("down", "up"):
                    full = next((x[0] - back for x in L.log if x[0] > back + 0.05 and x[2][d] >= 0.8 * x[3][d]), 99)
                    self.assertLess(full, 18, f"{d}, slow for {back - 15} s{', calm' if calm else ''}")

    def test_when_one_direction_is_back_the_other_is_tried_at_once(self):
        """A line usually falls and returns as a whole. Each direction looks for more every eight seconds or so, at its own times; the
        one that finds more tells the other, which need not wait for its turn."""
        gaps = []
        for back in (27, 31, 35, 38, 42, 46, 50, 54):
            L = Line(lambda t: {"down": 20000.0 if 15 <= t < back else 100000.0, "up": 5000.0 if 19 <= t < back else 20000.0}, seed=back)
            L.run(back + 25)
            full = [next(x[0] - back for x in L.log if x[0] > back + 0.05 and x[2][d] >= 0.8 * x[3][d]) for d in ("down", "up")]
            gaps.append(abs(full[0] - full[1]))
        self.assertLess(max(gaps), 4.5, gaps)

    def test_and_is_left_alone_when_only_one_came_back(self):
        L = Line(lambda t: {"down": 20000.0 if 15 <= t < 30 else 100000.0, "up": 5000.0 if t >= 15 else 20000.0}, seed=2).run(60)
        self.assertLess(pct(L.delay("up", 32, 60), 95), 15, "the upload tries once and finds the old limit")
        self.assertGreater(L.used("up", 32, 60), 0.8)

    def test_a_look_for_more_does_not_read_like_trouble(self):
        """A line that fell is asked for more every few seconds. What it then says goes on the page and to the operator: that it
        looked, and where the limit is, not "bufferbloat (+1 ms)"."""
        said = []
        l = Line(lambda t: {"down": 100000, "up": 20000} if t < 10 else {"down": 20000, "up": 5000})
        l.est.emit = lambda kind, msg, level="info": said.append(msg)
        l.run(70)
        looks = [m for m in said if "looked for more" in m]
        self.assertGreater(len(looks), 3, said)
        self.assertRegex(looks[-1], r"^(down|up): looked for more: from [\d.]+ Mbit/s on the delay grows, so the line still carries about [\d.]+$")
        for m in said:
            if "bufferbloat" in m:
                self.assertGreater(float(m.split("(+")[1].split(" ms")[0]), 10.0, m)

    def test_once_it_is_clearly_coming_back_it_does_not_take_ten_seconds_more(self):
        """Past the slow speed without a queue the steps get longer. A line that comes back only in part is found with the same short
        queue as before."""
        for to, most, peak in (({"down": 100000.0, "up": 20000.0}, 8.6, 5), ({"down": 60000.0, "up": 12000.0}, 7.6, 30), ({"down": 40000.0, "up": 10000.0}, 7.6, 30)):
            times, queues = [], []
            for seed in range(6):
                back = 30 + 1.3 * seed
                L = Line(lambda t: {"down": 100000.0, "up": 20000.0} if t < 15 else {"down": 20000.0, "up": 5000.0} if t < back else to, seed=seed, noise=0.6).run(back + 25)
                for d in ("down", "up"):
                    times.append(next(x[0] - back for x in L.log if x[0] > back + 0.05 and x[2][d] >= 0.8 * min(to[d], getattr(L.est, d).max)))
                    queues += [x[1][d] for x in L.log if x[0] > back]
            self.assertLess(sum(times) / len(times), most, f"{to}: seconds until the home has it")
            self.assertLess(max(queues), peak, f"{to}: queue")

    def test_a_line_that_was_always_this_slow_is_left_alone(self):
        """A plan of 100 Mbit/s on a line that never carries more than 40: no reason to look for the rest all day."""
        L = Line(lambda t: {"down": 40000.0, "up": 8000.0}, seed=5).run(200)
        looks = sum(1 for a, b in zip(L.log, L.log[1:]) if a[1]["down"] <= 3 < b[1]["down"] and a[0] > 60)
        self.assertLess(looks, 8)

    def test_a_look_for_more_speed_costs_a_call_only_a_few_milliseconds(self):
        for noise, worst, p99 in ((0.3, 18, 7), (1.0, 25, 9), (2.0, 35, 15)):    # (after a fall it looks every eight seconds)
            homes = [Line(drop, seed=seed, noise=noise).run(75) for seed in range(6)]
            for d in ("down", "up"):
                runs = [L.delay(d, 18, 75) for L in homes]
                self.assertLess(max(v[-1] for v in runs), worst, f"{d} noise {noise}: worst")
                self.assertLess(sum(pct(v, 99) for v in runs) / len(runs), p99, f"{d} noise {noise}: p99")
                self.assertGreater(min(L.used(d, 18, 75) for L in homes), 0.92, f"{d} noise {noise}")

    def test_a_wandering_cellular_line_is_followed_with_a_short_queue(self):
        import math
        L = Line(lambda t: {"down": 25000 * (1 + 0.5 * math.sin(t / 4)), "up": 8000 * (1 + 0.4 * math.sin(t / 3))}, noise=4, seed=5).run(90)
        for d in ("down", "up"):
            v = L.delay(d, 10, 90)
            self.assertLess(pct(v, 50), 15, d)
            self.assertLess(pct(v, 95), 130, d)
            self.assertGreater(L.used(d, 10, 90), 0.55, d)

    def test_a_longer_way_is_not_a_queue(self):
        """A route change (or a satellite, or a far exit of the provider) adds the same delay to every packet, whatever
        we send. Holding back does not help, so the line must be back within seconds."""
        for extra in (30.0, 60.0, 180.0, 400.0):
            for d in ("down", "up"):
                L = Line(lambda t: {"down": 100000.0, "up": 20000.0}, seed=4, path=lambda t: {"down": 0.0, "up": 0.0, d: extra if t >= 15 else 0.0}).run(60)
                self.assertGreater(L.used(d, 21, 30), 0.35, f"+{extra:.0f} ms {d}: soon after")
                self.assertGreater(L.used(d, 35, 60), 0.75, f"+{extra:.0f} ms {d}: later")
                self.assertLess(getattr(L.est, d).rebaselines, 3, f"+{extra:.0f} ms {d}")

    def test_a_longer_way_seen_with_round_trips_only(self):
        for extra in (30.0, 180.0):
            L = Line(lambda t: {"down": 100000.0, "up": 20000.0}, seed=4, path=lambda t: {"down": extra if t >= 15 else 0.0, "up": 0.0}, one_way=False).run(60)
            for d in ("down", "up"):
                self.assertGreater(L.used(d, 22, 35), 0.7, f"+{extra:.0f} ms {d}")
                self.assertGreater(L.used(d, 35, 60), 0.75, f"+{extra:.0f} ms {d}")

    def test_and_a_shorter_way_again(self):
        L = Line(lambda t: {"down": 100000.0, "up": 20000.0}, seed=4, path=lambda t: {"down": 180.0 if 15 <= t < 40 else 0.0, "up": 0.0}).run(80)
        self.assertGreater(L.used("down", 45, 80), 0.75)

    def test_a_longer_way_and_a_slower_line_at_once(self):
        """What a failover to 4G looks like: both are found."""
        L = Line(lambda t: {"down": 100000.0, "up": 20000.0} if t < 15 else {"down": 25000.0, "up": 6000.0}, seed=6,
                 path=lambda t: {"down": 45.0 if t >= 15 else 0.0, "up": 45.0 if t >= 15 else 0.0}).run(70)
        for d in ("down", "up"):
            self.assertLess(pct(L.delay(d, 25, 70), 95), 25, d)
            self.assertGreater(L.used(d, 30, 70), 0.6, d)

    def test_light_use_never_cuts_the_line(self):
        L = Line(lambda t: {"down": 100000.0, "up": 20000.0}, demand=3000.0, noise=3, seed=1).run(60)
        self.assertGreater(L.log[-1][2]["down"], 85000)


class Router(Line):
    """A fast line behind a router that cannot keep up: what it carries depends on everything else it does."""

    def __init__(self, limit=220_000.0, wobble=0.12, brake=True, seed=3):
        rnd = random.Random(seed)
        levels = [1.0 + rnd.uniform(-wobble, wobble) for _ in range(400)]
        can = lambda t: (limit(t) if callable(limit) else limit) * levels[int(t)]                                          # noqa: E731
        super().__init__(lambda t: {"down": can(t), "up": 95_000.0}, demand=480_000.0, seed=seed, buffer_ms=60)
        self.cfg["link"].update(down_mbit=500, up_mbit=100)
        self.est = CapacityEstimator(self.cfg, lambda kind, msg, level="info": self.said.append(msg), prober=None)
        self.said, self.brake = [], brake
        real, last = self.est.tick, [0.0]

        def tick(now, down, up):
            if self.brake and now - last[0] >= 0.99:
                last[0] = now
                self.est.processor(now, min(1.0, down / can(now)))
            return real(now, down, up)
        self.est.tick = tick


class ProcessorLimit(unittest.TestCase):
    def test_it_stays_below_what_the_router_can_do_instead_of_running_into_it_again_and_again(self):
        got = {}
        for brake in (False, True):
            r = Router(brake=brake)
            r.run(120)
            late = [x for x in r.log if x[0] > 40]
            got[brake] = (sum(min(x[2]["down"], x[3]["down"]) for x in late) / len(late), sum(x[1]["down"] > 15 for x in late) / len(late),
                          sum("bufferbloat" in m or "queue" in m or "looked for more" in m for m in r.said))
        self.assertLess(got[True][2], 0.45 * got[False][2], got)                 # far fewer queues
        self.assertLess(got[True][1], 0.02, got)                                 # hardly ever 15 ms late
        self.assertGreater(got[True][0], 0.74 * 220_000, got)                    # and most of the speed is still there

    def test_when_the_router_can_do_more_the_speed_follows(self):
        r = Router(limit=lambda t: 220_000.0 if t < 60 else 300_000.0)
        r.run(100)
        mean = lambda a, b: sum(x[2]["down"] for x in r.log if a < x[0] < b) / sum(a < x[0] < b for x in r.log)              # noqa: E731
        self.assertGreater(mean(90, 100), 1.2 * mean(40, 60))

    def test_a_full_processor_alone_slows_nothing(self):
        """A copy inside the home, or work whose cost does not fall with the rate: without a queue nothing is gained by it."""
        L = Line(lambda t: {"down": 100_000.0, "up": 20_000.0}, demand=60_000.0)
        real = L.est.tick

        def tick(now, down, up):
            L.est.processor(now, 1.0)
            return real(now, down, up)
        L.est.tick = tick
        L.run(60)
        self.assertGreater(L.est.down.rate, 85_000)

    def test_a_busy_router_is_not_a_slow_provider(self):
        r = Router()
        r.run(60)
        i = r.est.info()["down"]
        self.assertIsNone(i["line_kbit"])
        self.assertGreater(i["router_kbit"], 150_000)


if __name__ == "__main__":
    unittest.main()
