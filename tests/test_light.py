"""Less work for the same answers: what the engine keeps instead of computing it again, and that it notices changes."""
import os
import random
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]

from engine_harness import Home  # noqa: E402

from intentqos import features as F  # noqa: E402
from intentqos.deltaq import Dist, compose  # noqa: E402

LAP, PC, TV = "192.168.50.10", "192.168.50.12", "192.168.50.13"


class Composition(unittest.TestCase):
    def test_the_sum_of_the_parts_is_right_in_the_middle_and_in_the_tail(self):
        rnd, off = random.Random(4), {50: [], 99: []}
        for k in range(24):
            lan = [abs(rnd.gauss(2, 0.7)) for _ in range(128)] if k % 2 else [2 + rnd.expovariate(1 / 6) for _ in range(128)]
            wan = [12 + rnd.expovariate(1 / 3) for _ in range(192)]
            q = [rnd.expovariate(1 / 5) if rnd.random() < 0.3 else 0.0 for _ in range(256)]
            parts = [lan, wan] if k % 3 else [lan, q, q[::-1], wan]
            many = sorted(sum(rnd.choice(p) for p in parts) for _ in range(20000))
            got = compose(*[Dist(p) for p in parts]).percentiles((50, 99))
            for p in off:
                exact = many[int(p / 100 * len(many))]
                off[p].append(abs(got[p] - exact) / exact)
        self.assertLess(sum(off[50]) / len(off[50]), 0.02)
        self.assertLess(sum(off[99]) / len(off[99]), 0.04)
        self.assertLess(max(off[99]), 0.3)

    def test_the_same_answer_every_time_and_losses_add_up(self):
        a, b = Dist([1, 2, 3, 4], 0.1), Dist([10, 20], 0.2)
        self.assertEqual(compose(a, b).percentiles((50, 90, 99)), compose(a, b).percentiles((50, 90, 99)))
        self.assertAlmostEqual(compose(a, b).loss, 0.28)
        self.assertEqual(compose(a, None, Dist()).percentiles((50,)), a.percentiles((50,)))
        self.assertEqual(len(compose()), 0)

    def test_a_new_sample_counts(self):
        a = Dist([1.0] * 10)
        self.assertEqual(compose(a, Dist([5.0])).pct(99), 6.0)
        a.extend([100.0] * 40)
        self.assertEqual(compose(a, Dist([5.0])).pct(99), 105.0)


class Kept(unittest.TestCase):
    def test_the_rate_of_a_connection_is_added_up_once_per_window(self):
        with Home() as h:
            h.download(PC, 40)
            h.run(5)
            f = next(f for f in h.eng.flows if f.lan_ip == PC)
            n, real = [0], F._rates
            F._rates = lambda recent: n.__setitem__(0, n[0] + 1) or real(recent)
            try:
                h.run(2)
            finally:
                F._rates = real
            self.assertLessEqual(n[0], 4 + 1, "one flow, four windows")
            self.assertAlmostEqual(F.recent_rates(f)[1], real(list(f.hist)[-F.RECENT_WINDOWS:])[1])

    def test_the_engine_goes_on_with_what_the_capture_hands_it(self):
        """Counting moves into the kernel while the home is in use: the classes and what was decided go along."""
        from unittest import mock
        with Home() as h:
            h.call(LAP)
            h.download(PC, 40)
            h.run(6)
            told = []
            new = mock.Mock(stats=lambda: {}, kernel=True, better=lambda: None)
            new.classes = lambda prio, dscp, mark: told.append(("classes", len(prio)))
            new.clear_verdicts = lambda: told.append("clear")
            new.verdicts = lambda d: told.append({k[0]: t for k, t in d.items()})
            h.eng.capture.better = lambda: new
            h.run(1)
            self.assertIs(h.eng.capture, new)
            self.assertEqual(told[:2], [("classes", 7), "clear"])
            self.assertIn(LAP, told[2], "the call is in the voice class from the first packet on")
            self.assertEqual(told[2], {k[0]: t for k, t in h.eng.marker.current.items()})

    def test_a_steady_connection_is_seldom_judged_again_and_a_changed_one_at_once(self):
        with Home() as h:
            film, call = h.film(TV, 8), h.call(LAP)
            h.run(45)
            c = h.eng.classifier
            n = c.stats_pred["predicted"]
            h.run(20)
            self.assertLessEqual(c.stats_pred["predicted"] - n, 6, "two connections in 20 s; the film's pauses are no news")
            h.stop(film)
            fid = next(f.id() for f in h.eng.flows if f.lan_ip == LAP)
            while h.now - c._pred[fid][0] > 1.0:                       # just judged
                h.run(0.4)
            t0 = c._pred[fid][0]
            call["dn"] = [150, 1100]                                  # the camera goes on
            h.run(4)
            self.assertGreater(c._pred[fid][0], t0, "a change does not wait for its turn")


class NoComplaints(unittest.TestCase):
    def test_an_ordinary_evening_logs_no_errors(self):
        with Home() as h:
            h.video_call("192.168.50.10")
            h.download("192.168.50.12", 40)
            h.run(60)
            self.assertEqual([e["msg"] for e in h.eng.snapshot["events"] if e["level"] == "error"], [])


if __name__ == "__main__":
    unittest.main()
