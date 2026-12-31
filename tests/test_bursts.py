"""Pieces of a film and pages come as fast as the line can carry them. Behind a call that is too fast: for a moment they
queue at the provider, before the router can put anything in order. (Found by letting a home live for hours: a call beside
one film had 40 ms delays every other second, from the third minute on.)"""
import os
import random
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]

from intentqos import TIN_BE, TIN_BULK, TIN_STREAM, TIN_VOICE  # noqa: E402
from intentqos import config as C  # noqa: E402
from intentqos import enforce as E  # noqa: E402
from intentqos import needs as N  # noqa: E402
from intentqos.estimator import CapacityEstimator  # noqa: E402
from intentqos.policy import decide, significant  # noqa: E402

R = {"down": 90000.0, "up": 18000.0}
CALL, GAME = N.Use("laptop", "voip", 90, 90), N.Use("console", "gaming", 60, 60, "console")
FILM = N.Use("tv1", "streaming", 6000, 100, "tv")


def plan(*uses, intents=()):
    return decide(C.load(None), dict(R), None, list(intents), N.by_class(list(uses), R))


class RoomForAWord(unittest.TestCase):
    def test_beside_a_call_or_a_game_films_and_pages_leave_a_part_of_the_line(self):
        for live in (CALL, GAME):
            most = plan(live, FILM)["down"]["most"]
            self.assertAlmostEqual(most[TIN_STREAM], 54000, delta=1)
            self.assertAlmostEqual(most[TIN_BE], 72000, delta=1)
            self.assertNotIn(TIN_BULK, most, "a download takes what is left, and the router's queue slows it")
            self.assertNotIn(TIN_VOICE, most)

    def test_without_one_nobody_waits_for_nothing(self):
        self.assertEqual(plan(FILM, N.Use("phone", "web", 4000, 100))["down"]["most"], {})

    def test_upstream_the_queue_is_ours_anyway(self):
        self.assertEqual(plan(CALL, FILM)["up"]["most"], {})

    def test_a_boosted_call_counts_as_well(self):
        class It:
            target, granted_down_kbit, granted_up_kbit, goal = "laptop", 3000.0, 2000.0, "low_latency"
        self.assertIn(TIN_STREAM, plan(FILM, intents=[It()])["down"]["most"])

    def test_never_less_than_the_films_need(self):
        three = [N.Use(f"tv{i}", "streaming", 16000, 100, "tv") for i in range(3)]
        p = plan(CALL, *three)["down"]
        self.assertGreaterEqual(p["most"].get(TIN_STREAM, p["rate"]), 0.99 * p["rate"], "three films in 4K need the whole line")

    def test_the_kernel_is_told(self):
        b = E.HtbBackend("lan0", "wan0", C.load(None)) if hasattr(E, "HtbBackend") else None
        self.assertIsNotNone(b)
        line = {}
        for uses in ((CALL, FILM), (FILM,)):
            p = plan(*uses)["down"]
            cmds = b._class_cmds("change", "lan0", p["rate"], p)
            line[len(uses)] = {t: next(c for c in cmds if f"classid 1:{E.HTB_CLASSID[t]} " in c) for t in (TIN_STREAM, TIN_BE, TIN_BULK, TIN_VOICE)}
        self.assertIn("ceil 54000kbit", line[2][TIN_STREAM])
        self.assertIn("ceil 72000kbit", line[2][TIN_BE])
        for t in (TIN_BULK, TIN_VOICE):
            self.assertIn("ceil 90000kbit", line[2][t])
        for t in line[1]:
            self.assertIn("ceil 90000kbit", line[1][t])

    def test_the_change_is_made_when_the_call_starts_not_later(self):
        a, b = plan(FILM), plan(CALL, FILM)
        a["down"]["guarantee"] = dict(b["down"]["guarantee"])            # nothing else changes
        a["up"]["guarantee"] = dict(b["up"]["guarantee"])
        self.assertTrue(significant(b, a, 0.05))
        self.assertFalse(significant(b, b, 0.05))

    def test_it_goes_with_the_rate(self):
        """A failover or the shield's step limit changes the rate between two decisions: the limit is a share of it."""
        from intentqos.policy import shield
        p = plan(CALL, FILM)
        shield(C.load(None), p, {"down": {**p["down"], "rate": 20000.0}, "up": p["up"]}, {"down": (2000, 90000), "up": (500, 18000)}, 0)
        self.assertLess(p["down"]["rate"], 30000)
        self.assertAlmostEqual(p["down"]["most"][TIN_STREAM], 0.6 * p["down"]["rate"], delta=1)

    def test_people_can_read_it(self):
        from engine_harness import Home
        with Home() as h:
            h.film("192.168.50.12")
            h.run(8)
            self.assertEqual(h.eng.snapshot["plan"]["down"]["most"], {})
            h.call("192.168.50.10")
            snap = h.run(4)
            self.assertAlmostEqual(snap["plan"]["down"]["most"]["stream"], 0.6 * snap["plan"]["down"]["rate"], delta=2)
            self.assertAlmostEqual(snap["plan"]["down"]["most"]["besteffort"], 0.8 * snap["plan"]["down"]["rate"], delta=2)
            self.assertIn("somebody talks or plays: films take at most 60 % of the line at a time, pages 80 %", " ".join(x["reason"] for x in h.eng.apply_log))
            self.assertAlmostEqual(h.eng._rescaled(20000.0, 5000.0)["down"]["most"][TIN_STREAM], 12000, delta=2)


class Film:
    """A home that only watches a film and talks: 1.5 MB every other second and nothing else. Two queues: the provider's, then
    ours. The film may take `share` of our rate at a time, or what it needs. Where that is less than the line carries, the
    pieces wait in our queue and their sender keeps to our pace; on a slower line they come nearly twice as fast as the line
    empties them, as in the emulated home (peaks of 140 to 180 ms).
    others: (time, ms) jumps of the delay for 0.3 s that have nothing to do with us.
    pushy: the film's sender starts every piece at nearly twice the line's speed, whatever we let through (BBR)."""

    def __init__(self, line, seed=1, share=0.6, others=(), every=2.0, piece=12000.0, need=8000.0, pushy=False):
        self.line, self.share, self.others, self.every, self.piece, self.need = line, share, list(others), every, piece, need
        self.pushy = pushy
        self.est, self.said = CapacityEstimator(C.load(None), lambda *a: None, prober=None), []
        self.est.emit = lambda kind, msg, level="info": self.said.append(msg)
        self.rnd, self.log = random.Random(seed), []

    def run(self, seconds, tick=0.2, probe=0.1, step=0.01):
        e, t, queue, came, todo, mine = self.est, 0.0, 0.0, 0.0, 0.0, 0.0
        n_tick = n_probe = 0.0
        n_piece = 1.0
        while t < seconds:
            line, ours = self.line(t), min(e.down.rate, max(self.share * e.down.rate, self.need))
            if t >= n_piece:
                todo += self.piece * self.rnd.uniform(0.9, 1.1)
                n_piece += self.every
            x = min(todo, (1.1 * ours if ours < line and not self.pushy else 1.8 * line) * step)     # kbit that reach the provider's queue
            todo -= x
            queue += x
            y = min(queue, line * step)                                          # ... come over the line into ours
            queue -= y
            mine += y
            z = min(mine, ours * step)                                           # ... and go on to the TV
            mine -= z
            came += z + 90.0 * step                                              # (and the call)
            e.queued["down"] = int(mine * 125)
            if t >= n_probe:
                n_probe += probe
                far = sum(ms for t0, ms in self.others if t0 <= t < t0 + 0.3)
                e.ingest([(t, "r", 10.0, 5.0 + abs(self.rnd.gauss(0, 0.5)), 5.0 + 1000.0 * queue / line + far + abs(self.rnd.gauss(0, 0.5)))])
            if t >= n_tick:
                e.tick(t, came / tick, 90.0)
                came = 0.0
                n_tick += tick
            self.log.append((t, 1000.0 * queue / line, e.down.rate))
            t += step
        return self

    def delay(self, a, b, p):
        v = sorted(q for t, q, _ in self.log if a <= t < b)
        return v[min(len(v) - 1, int(p / 100 * len(v)))]

    def rate(self, a, b):
        v = [r for t, _, r in self.log if a <= t < b]
        return sum(v) / len(v)


class AHomeThatOnlyWatchesAndTalks(unittest.TestCase):
    """Nobody downloads, so the line never looks busy. That it has become slower still has to be noticed."""

    def test_a_slower_line_is_noticed_from_the_pieces_of_a_film(self):
        for seed in range(6):
            for speed in (15000.0, 20000.0, 25000.0, 40000.0):
                f = Film(lambda t, s=speed: 100000.0 if t < 20 else s, seed=seed).run(60)
                self.assertGreater(f.delay(20, 24, 99), 60, "(the simulated trouble is there)")
                self.assertLess(f.delay(30, 60, 99), 15, f"line {speed}, seed {seed}: ten seconds later the call is good again")
                self.assertGreater(f.rate(30, 60), 0.6 * speed, "and the line is still used")
                self.assertLess(f.rate(30, 60), 1.25 * speed)

    def looks(self, pieces, seconds=40, then=0.0):
        """One film and one call at 90 Mbit/s, with the native meter: every other second a piece that met a queue of 25 ms. The look
        of 200 ms saw `mean` of it, the meter `most` (in any 80 ms) and `held` (for 160 ms), and `then` for so many ms next to nothing."""
        e, t = CapacityEstimator(C.load(None), lambda *a: None, prober=None), 0.0
        e.allowed["down"] = 54000.0
        mean, most, held = pieces
        for i in range(int(seconds * 5)):
            t += 0.2
            hit = t > 15 and i % 10 == 0
            e.ingest([(t - 0.1, "r", 10.0, 5.0, 5.0 + (25.0 if hit else 0.3)), (t - 0.02, "r", 10.0, 5.0, 5.2)])
            e.meter([(t, most if hit else 0.0, held if hit else 0.0, 0.0, then if hit else 0.0)])
            e.tick(t, mean if hit else 90.0, 90.0)
        return e.down.rate

    def test_the_meter_tells_a_fast_line_from_a_slow_one(self):
        self.assertGreater(self.looks((30000.0, 97000.0, 58000.0)), 85000, "it comes at 97 Mbit/s: the look was too long to see it")
        self.assertGreater(self.looks((36000.0, 53000.0, 52000.0)), 85000, "as fast as we let films through: our limit")
        self.assertGreater(self.looks((8000.0, 20000.0, 0.0)), 85000, "a small page: over before anybody could tell")

    def test_without_a_meter_small_queues_prove_nothing(self):
        e, t = CapacityEstimator(C.load(None), lambda *a: None, prober=None), 0.0
        for i in range(400):
            t += 0.2
            hit = t > 15 and i % 10 == 0
            e.ingest([(t - 0.1, "r", 10.0, 5.0, 5.0 + (20.0 if hit else 0.3)), (t - 0.02, "r", 10.0, 5.0, 5.2)])
            e.tick(t, 30000.0 if hit else 90.0, 90.0)
        self.assertGreater(e.down.rate, 85000)

    def test_a_counter_that_jumps_is_no_meter(self):
        """Some network drivers bring their byte counter up to date only now and then, say once a second: nothing for a while, then a
        second's worth in one go. The engine sees that, says so once and goes by its own queues; another interface gets its chance."""
        from tests.engine_harness import Probes
        said, p = [], Probes()
        e = CapacityEstimator(C.load(None), lambda kind, msg, level="info": said.append(msg), prober=p)
        e.listen("eth0")

        def second(t, *reports):
            for i in range(5):
                now = t + 0.2 * i
                p.waiting = [(now - 0.02, "r", 10.0, 5.0, 5.0)]
                p.arrivals = lambda r=[(now, *x) for x in reports] if i == 2 else []: r
                e.tick(now, 40000.0, 90.0)
        for t in range(60):
            second(t, (3000.0, 0.0, 3000.0))
        self.assertIsNotNone(e.came, "a night of small messages: each is over within one look, and that is no fault of the counter")
        for t in range(60, 90):
            second(t, (480000.0, 0.0, 480000.0))
        self.assertIsNone(e.came)
        self.assertEqual(sum("eth0" in m for m in said), 1, said)
        e.listen("eth1")
        second(90, (52000.0, 48000.0, 50000.0))
        self.assertIsNotNone(e.came)

    def test_and_reads_the_slow_one(self):
        """The mean of the look says 24, and would have been believed; the line carries 40."""
        r = self.looks((24000.0, 43000.0, 41000.0))
        self.assertTrue(33000 < r < 40000, r)

    def test_the_end_of_a_piece_is_no_standstill(self):
        """After it next to nothing comes, and the meter says so. Taken for a line that stood still, that left the rate at half of the plan,
        above what the line carried, and every piece of the film went on queueing at the provider."""
        for seconds in (22, 40):
            r = self.looks((24000.0, 43000.0, 41000.0), seconds, then=170.0)
            self.assertTrue(33000 < r < 40000, f"{r} after {seconds} s")

    def test_a_line_that_the_film_nearly_fills(self):
        """At 10 Mbit/s a piece takes more than half of the time, so what arrives is not "much more than usual" any more."""
        for seed in range(12):
            f = Film(lambda t: 100000.0 if t < 20 else 10000.0, seed=seed).run(60)
            self.assertLess(f.rate(30, 60), 12000, f"seed {seed}")
            self.assertLess(f.delay(30, 60, 99), 15, f"seed {seed}")

    def test_our_own_limit_is_not_the_line(self):
        """Right after the first cut the film gets its share of the new speed, less than the line carries. That it gets no more
        is our doing (the rest waits in our queue) and says nothing about the line: no second, deeper cut."""
        for seed in range(6):
            for speed in (15000.0, 20000.0, 25000.0):
                f = Film(lambda t, s=speed: 100000.0 if t < 20 else s, seed=seed).run(30)
                self.assertGreater(min(r for t, _, r in f.log if t > 20), 0.3 * speed, f"line {speed}, seed {seed}")

    def test_a_pushy_sender_is_not_a_slow_line(self):
        """Every piece piles up at the provider for a moment, but it also piles up in our queue: the line brings more than we
        let through, so it is not the line that is slow."""
        for seed in range(4):
            f = Film(lambda t: 100000.0, seed=seed, pushy=True).run(120)
            self.assertGreater(f.delay(20, 120, 99), 30, "(the simulated trouble is there)")
            self.assertGreater(min(r for _, _, r in f.log), 80000, f"seed {seed}: {[m for m in f.said if '->' in m][:2]}")

    def test_the_log_says_what_was_seen(self):
        f = Film(lambda t: 100000.0 if t < 20 else 40000.0).run(40)
        said = next(m for m in f.said if "->" in m)
        self.assertRegex(said, r"down: 2 bursts met a queue \(up to \+\d+ ms\) on a line that was hardly used")

    def test_the_speed_comes_back_with_the_line(self):
        """Nobody needs it here, so nobody looks for it (a download would, within seconds); it is tried after five minutes."""
        for seed in range(4):
            f = Film(lambda t: 40000.0 if 20 <= t < 80 else 100000.0, seed=seed).run(400)
            self.assertGreater(f.rate(370, 400), 80000, f"seed {seed}")

    def test_a_line_that_stays_slow_does_not_hurt_the_call_again_and_again(self):
        for seed in range(4):
            f = Film(lambda t: 100000.0 if t < 20 else 40000.0, seed=seed).run(1500)
            self.assertLess(f.delay(40, 1500, 99), 5, f"seed {seed}")

    def test_delays_that_others_cause_are_not_our_line(self):
        """Every six seconds the provider's network holds everybody up for a third of a second. (This used to end at 2 Mbit/s.)"""
        rnd, mean = random.Random(5), []
        for seed in range(8):
            jumps = [(rnd.uniform(10, 120), rnd.uniform(50, 120)) for _ in range(20)]
            f = Film(lambda t: 100000.0, seed=seed, others=jumps).run(130)
            mean.append(f.rate(10, 130))
            self.assertGreater(min(r for _, _, r in f.log), 40000, f"seed {seed}: a wrong guess costs half of the line at most: {f.said[:3]}")
        self.assertGreater(sum(mean) / len(mean), 80000, "and it is rare")

    def test_a_quiet_home_on_a_steady_line_is_left_alone(self):
        f = Film(lambda t: 100000.0).run(300)
        self.assertGreater(min(r for _, _, r in f.log), 85000)


if __name__ == "__main__":
    unittest.main()
