"""What our own queues throw away of a download has already come over the provider's line.

Found in the city evening: a file-sharing program with 24 connections lost one packet in five in our queue, because each packet
had to wait longer than 5 ms for the 23 others anyway. The shaper let 72 Mbit/s through, 18 Mbit/s more were thrown away, and
the line of 98 Mbit/s was full: every piece of a film then queued at the provider, in front of the call.
"""
import unittest
from unittest import mock

from engine_harness import Home
from intentqos import TIN_BE, TIN_BULK, TIN_STREAM, enforce as E
from intentqos import config as C

MTU = 1514 * 8


def shaper(**kw):
    with mock.patch.object(E, "can_queue", return_value=True):
        b = E.HtbBackend("lan0", "wan0", C.load(None, kw or None))
    b._aqm_ms = {"down": {}, "up": {}}
    return b


class Target(unittest.TestCase):
    """CoDel may only drop what waits longer than it must. Four packets of every connection have their place in the queue: with
    fewer on the way a sender cannot tell a loss from the three answers that follow it, and stands still until its timer runs out."""

    def test_few_connections_keep_the_short_queue(self):
        self.assertEqual(E.HtbBackend.aqm_target_ms(90000, conns=4, served_kbit=60000), 5.0)

    def test_many_connections_need_their_turn(self):
        self.assertAlmostEqual(E.HtbBackend.aqm_target_ms(90000, conns=24, served_kbit=36000), 4 * 24 * MTU / 36000, delta=0.1)

    def test_it_has_an_end(self):
        self.assertLessEqual(E.HtbBackend.aqm_target_ms(90000, conns=400, served_kbit=2000), 60.0)

    def test_a_slow_line_as_before(self):
        self.assertGreaterEqual(E.HtbBackend.aqm_target_ms(2000), 1.5 * MTU / 2000 - 0.1)

    def test_only_the_crowded_class_changes(self):
        b, g = shaper(), {t: 90000 / 7 for t in E.TINS}
        out: list = []
        for _ in range(30):
            b.tune_leaves("down", {"bulk": 36000.0, "stream": 25000.0}, g, out, conns={"bulk": 24, "stream": 2})
        crowded = f"1:{E.HTB_CLASSID[TIN_BULK]} "
        self.assertTrue(out and all(crowded in c and "change" in c for c in out), out)
        self.assertLessEqual(len(out), 4, "it settles")
        rtt = int(out[-1].split(" rtt ")[1].split("ms")[0])
        self.assertAlmostEqual(rtt, 20 * 4 * 24 * MTU / 36000, delta=0.3 * rtt)

    def test_it_goes_back_when_the_crowd_has_gone(self):
        b, g = shaper(), {t: 90000 / 7 for t in E.TINS}
        for _ in range(30):
            b.tune_leaves("down", {"bulk": 36000.0}, g, [], conns={"bulk": 24})
        out: list = []
        for _ in range(30):
            b.tune_leaves("down", {"bulk": 60000.0}, g, out, conns={"bulk": 2})
        self.assertIn(" rtt 100ms", out[-1])

    def test_a_pause_of_the_download_is_no_reason(self):
        """A class that gets nothing for a moment (a film has the line) is not a slow class: the average counts."""
        b, g, out = shaper(), {t: 90000 / 7 for t in E.TINS}, []
        for i in range(60):
            b.tune_leaves("down", {"bulk": 70000.0 if i % 2 else 2000.0}, g, out, conns={"bulk": 24})
        self.assertLessEqual(len(out), 4)

    def test_answers_are_no_crowd(self):
        """The answers to eight downloads go upstream in the same class as the backup. They are small and need no room; counted as
        connections they gave the backup a longer queue, and when the line then fell, all of that stood in the modem."""
        with Home() as h:
            for i in range(8):
                h.flow("192.168.50.11", f"198.51.100.{20 + i}", 6, 443, 860, 1450, 430, 60, syn=True)          # 10 Mbit/s down, 0.2 up each
            h.flow("192.168.50.17", "198.51.100.90", 6, 443, 300, 60, 1000, 1450, syn=True)
            h.run(12)
            self.assertEqual(h.eng._crowd("down").get("bulk"), 8)
            self.assertEqual(sum(h.eng._crowd("up").values()), 1)

    def test_unknown_traffic_and_films_too(self):
        for tin, name in ((TIN_BE, "besteffort"), (TIN_STREAM, "stream")):
            b, g, out = shaper(), {t: 90000 / 7 for t in E.TINS}, []
            for _ in range(30):
                b.tune_leaves("up", {name: 9000.0}, g, out, conns={name: 12})
            self.assertTrue(any(f"1:{E.HTB_CLASSID[tin]} " in c for c in out), name)


class ACallsQueue(unittest.TestCase):
    """A camera sends on when less goes out than it makes. fq_codel takes a quarter of a minute to throw enough of that away, and until then
    the pictures wait: five seconds on an upload that had fallen to 1 Mbit/s. What is older than a fifth of a second is of no use."""

    def limit(self, cmd):
        return int(cmd.split(" limit ")[1].split()[0])

    def test_it_holds_a_fifth_of_a_second(self):
        b = shaper()
        for total in (90000.0, 19000.0, 4000.0):
            for tin in (E.TIN_VOICE, E.TIN_VIDEO):
                n = self.limit(b._leaf_cmd("up", tin, 0, total))
                self.assertAlmostEqual(n * MTU / total, 200, delta=12)
        self.assertEqual(self.limit(b._leaf_cmd("up", E.TIN_VIDEO, 0, 1000.0)), 30, "a picture comes in one go")
        self.assertNotIn(" limit ", b._leaf_cmd("up", TIN_BULK, 0, 4000.0))

    def test_it_follows_the_line_but_no_single_cut(self):
        b, out = shaper(), []
        for total, steps in ((18000.0, 6), (1000.0, 1), (18000.0, 6)):
            for _ in range(steps):
                b.tune_leaves("up", {}, {t: total / 7 for t in E.TINS}, out)
        self.assertFalse([c for c in out if " limit " in c and self.limit(c) < 200], "a queue at the line is emptied in half a second")
        out.clear()
        for _ in range(16):
            b.tune_leaves("up", {}, {t: 1000.0 / 7 for t in E.TINS}, out)
        last = {c.split(" parent ")[1].split()[0]: self.limit(c) for c in out if " limit " in c}
        self.assertLess(last[f"1:{E.HTB_CLASSID[E.TIN_VIDEO]}"], 40, out)
        self.assertLess(last[f"1:{E.HTB_CLASSID[E.TIN_VOICE]}"], 40)
        self.assertLess(len(out), 60)
        out.clear()
        for _ in range(3):
            b.tune_leaves("up", {}, {t: 18000.0 / 7 for t in E.TINS}, out)
        self.assertGreater(max(self.limit(c) for c in out if " limit " in c), 250, "and at once when there is more")


class Counted(unittest.TestCase):
    def test_the_estimator_hears_of_a_call_that_waits_here(self):
        with Home() as h:
            real = h.eng.backend.stats

            def stats():
                st = real()
                st["up"]["tins"]["video"]["backlog"] = 24000
                return st
            h.eng.backend.stats = stats
            h.run(2)
            self.assertGreater(h.eng.estimator.held["up"], 40)
            self.assertEqual(h.eng.estimator.held["down"], 0)

    def test_what_is_thrown_away_counts_as_carried(self):
        with Home() as h:
            seen = []
            real = h.eng.estimator.tick
            h.eng.estimator.tick = lambda now, d, u: seen.append((d, u)) or real(now, d, u)
            h.download("192.168.50.11", 60)
            h.eng.backend.lose = {"down": 1000.0, "up": 500.0}          # 12 Mbit/s
            h.run(10)
            down = sum(d for d, _ in seen[-20:]) / 20
            up = sum(u for _, u in seen[-20:]) / 20
            self.assertAlmostEqual(down, 60000 + 1000 * MTU / 1000, delta=1500)
            self.assertLess(up, 2500, "an upload is dropped before the line, not after it")

    def test_the_shaper_leaves_room_for_it(self):
        with Home() as h:
            h.download("192.168.50.11", 60)
            before = h.run(10)["plan"]["down"]["rate"]
            h.eng.backend.lose["down"] = 1000.0
            snap = h.run(10)
            self.assertAlmostEqual(snap["plan"]["down"]["rate"], before - 12112, delta=0.03 * before)
            self.assertEqual(snap["plan"]["up"]["rate"], h.eng.estimator.up.rate)
            h.eng.backend.lose["down"] = 0.0
            self.assertAlmostEqual(h.run(20)["plan"]["down"]["rate"], before, delta=0.05 * before)

    def test_never_more_than_a_fifth(self):
        with Home() as h:
            h.download("192.168.50.11", 60)
            before = h.run(10)["plan"]["down"]["rate"]
            h.eng.backend.lose["down"] = 6000.0
            self.assertGreaterEqual(h.run(10)["plan"]["down"]["rate"], 0.78 * before)

    def test_people_can_read_it(self):
        with Home() as h:
            h.download("192.168.50.11", 60)
            h.run(5)
            h.eng.backend.lose["down"] = 1000.0
            snap = h.run(10)
            self.assertAlmostEqual(snap["estimator"]["down"]["thrown_kbit"], 12112, delta=1000)
            self.assertIn("the queues throw away", " ".join(x["reason"] for x in h.eng.apply_log))

    def test_cake_counts_it_by_itself(self):
        b = E.CakeBackend("lan0", "wan0", C.load(None))
        self.assertIn("ingress", b._qdisc("replace", "down", 90000))
        self.assertNotIn("ingress", b._qdisc("replace", "up", 90000))
        self.assertTrue(b.counts_drops)
        self.assertFalse(shaper().counts_drops)


if __name__ == "__main__":
    unittest.main()
