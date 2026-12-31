"""Boosts for a person, for a kind of app, until tonight; longer on request; and what changes when nobody is home."""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine_harness import Home  # noqa: E402

from intentqos.intents import tonight  # noqa: E402
from intentqos.people import Presence  # noqa: E402

LAP, TAB, PC, TV, CAM = ("192.168.50.10", "192.168.50.11", "192.168.50.12", "192.168.50.13", "192.168.50.20")


def classes(h, dev):
    return {h.eng.flow_tin.get(f.key) for f in h.eng.flows if f.dev == dev}


class Scopes(unittest.TestCase):
    def test_films_first_covers_every_tv_and_reserves_what_they_need(self):
        with Home() as h:
            h.eng.devreg.set(TV, "TV", "tv")
            film = h.film(TV, 20)
            h.download(PC, 60)
            h.run(12)
            r = h.eng.request_boost({"target": "all:films", "until": "tonight", "requester": "asha"})
            self.assertTrue(r["ok"], r)
            h.run(3)
            self.assertEqual(classes(h, TV), {0}, "the film rides in the boosted class")
            self.assertNotEqual(classes(h, PC), {0})
            it = h.eng.active_intents[0]
            self.assertGreaterEqual(it.granted_down_kbit, 24000)
            self.assertTrue(3600 <= it.expires - it.start <= 16 * 3600, "until midnight")
            h.stop(film)

    def test_until_tonight(self):
        at = lambda h, m: tonight(time.mktime((2026, 12, 30, h, m, 0, 0, 0, -1))) / 3600                             # noqa: E731
        self.assertAlmostEqual(at(20, 0), 4.0, places=2)
        self.assertAlmostEqual(at(23, 50), 1.0, places=2)
        self.assertAlmostEqual(at(2, 0), 16.0, places=2)

    def test_a_person_has_several_devices(self):
        with Home() as h:
            for ip in (LAP, TAB):
                h.eng.devreg.set(ip, f"Asha {ip[-1]}", "laptop", person="Asha")
            h.video_call(LAP)
            h.video_call(TAB, "203.0.113.12")
            h.video_call(PC, "203.0.113.13")
            h.run(12)
            r = h.eng.request_boost({"target": "person:asha", "duration_s": 3600})
            self.assertTrue(r["ok"], r)
            h.run(2)
            self.assertEqual([classes(h, d) == {0} for d in (LAP, TAB, PC)], [True, True, False])
            self.assertFalse(h.eng.request_boost({"target": "person:nobody"})["ok"])

    def test_one_mode_at_a_time_and_it_costs_nobody_their_boost_minutes(self):
        with Home() as h:
            h.run(3)
            for t in ("all:calls", "all:games"):
                self.assertTrue(h.eng.request_boost({"target": t, "duration_s": 7200, "requester": "asha"})["ok"])
            h.run(1)
            self.assertEqual([i.target for i in h.eng.active_intents], ["all:games"])
            self.assertEqual(h.eng.intents.used_minutes("asha", time.time()), 0)
            self.assertFalse(h.eng.request_boost({"target": "all:nonsense"})["ok"])

    def test_a_game_night_runs_calm(self):
        """No looking for more speed (which makes small queues) while games come first, and a little more air."""
        with Home() as h:
            h.download(PC, 90)
            h.run(3)
            e = h.eng.estimator
            e.down.cap, e.down.rate = 90000.0, 85500.0
            h.eng.request_boost({"target": "all:games", "duration_s": 3600})
            h.run(30)
            self.assertLessEqual(e.down.rate, 0.91 * 90000)
            self.assertEqual(e.down.climb, 0)

    def test_longer_please(self):
        with Home() as h:
            h.run(1)
            r = h.eng.request_boost({"target": LAP, "duration_s": 1800, "requester": "asha"})
            iid, end = r["intent"]["id"], r["intent"]["expires"]
            x = h.eng.intents.extend(iid, 1800, 100000, 20000)
            self.assertTrue(x["ok"], x)
            self.assertAlmostEqual(x["intent"]["expires"], end + 1800, delta=1)
            self.assertAlmostEqual(h.eng.intents.used_minutes("asha", time.time()), 60, delta=0.1)
            self.assertFalse(h.eng.intents.extend(iid, 20 * 3600, 100000, 20000)["ok"])
            h.eng.intents.cancel(iid)
            self.assertFalse(h.eng.intents.extend(iid, 600, 100000, 20000)["ok"])

    def test_ending_a_boost_early_gives_the_minutes_back(self):
        with Home() as h:
            h.run(1)
            r = h.eng.request_boost({"target": LAP, "duration_s": 3600, "requester": "asha"})
            h.eng.intents.cancel(r["intent"]["id"])
            self.assertLess(h.eng.intents.used_minutes("asha", time.time()), 1.0)


class Away(unittest.TestCase):
    def test_a_phone_that_left_a_quarter_of_an_hour_ago(self):
        p = Presence()
        self.assertIsNone(p.update(0, [], set()))
        self.assertFalse(p.update(0, ["a", "b"], {"a", "b"}))
        self.assertFalse(p.update(600, ["a", "b"], {"b"}))
        self.assertFalse(p.update(1400, ["a", "b"], set()), "b was here a moment ago")
        self.assertTrue(p.update(600 + 901, ["a", "b"], set()))
        self.assertFalse(p.update(1600, ["a", "b"], {"a"}))

    def test_a_phone_nobody_has_seen_yet_says_nothing(self):
        p = Presence()
        self.assertIsNone(p.update(0, ["old"], set()))
        self.assertIsNone(p.update(5000, ["old"], set()))

    def test_whether_anybody_is_home_never_leaves_the_router(self):
        from intentqos.agent import at_home_only
        b = at_home_only({"away": True, "devices": [1], "events": [{"kind": "home", "msg": "nobody is home"}, {"kind": "engine", "msg": "x"}]})
        self.assertEqual(b, {"devices": [1], "events": [{"kind": "engine", "msg": "x"}]})
        self.assertEqual(at_home_only([1, 2]), [1, 2])

    def test_cameras_come_first_and_new_devices_are_reported(self):
        with Home() as h:
            h.eng.devreg.set(LAP, "Asha's phone", "phone")
            h.eng.devreg.set(CAM, "Door camera", "camera")
            h.flow(CAM, "203.0.113.50", 6, 443, 60, 60, 250, 1200)
            here = h.call(LAP)
            h.run(40)
            self.assertIs(h.eng.presence.away, False)
            self.assertNotIn(2, classes(h, CAM))
            h.stop(here)
            h.run(1000)
            self.assertIs(h.eng.presence.away, True)
            self.assertEqual(classes(h, CAM), {2}, "live video now")
            h.download("192.168.50.77", 5)
            h.run(15)
            text = " ".join(e["msg"] for e in h.eng.events.recent(80))
            self.assertIn("nobody is home", text.lower())
            self.assertIn("192.168.50.77", text)


if __name__ == "__main__":
    unittest.main()
