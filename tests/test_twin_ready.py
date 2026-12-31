"""The trial copy of the home (twin.py) and "will it work right now?" (ready.py)."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from intentqos import config as C  # noqa: E402
from intentqos import ready as R  # noqa: E402
from intentqos.deltaq import Dist  # noqa: E402
from intentqos.needs import Use  # noqa: E402
from intentqos.twin import Home, Twin  # noqa: E402

FIBRE = {"down": 90000.0, "up": 18000.0}
THIN = {"down": 9000.0, "up": 2500.0}                       # the 4G backup line


def home(uses=(), rates=FIBRE, path=20.0, lan=3.0, names=None):
    return Home(cfg=C.load(None), rates=dict(rates), uses=list(uses), boosts=[], path=Dist([path * (1 + 0.1 * (i % 5)) for i in range(50)]),
                lan={u.dev: Dist([lan, lan * 2, lan * 1.5]) for u in uses}, names=names or {})


CALL = Use("laptop", "video", 2200, 1700, "laptop")
AUDIO = Use("laptop", "voip", 90, 90, "laptop")
TV = Use("tv", "streaming", 14000, 100, "tv")
PULL = Use("pc", "bulk", 60000, 500, "desktop")
PUSH = Use("nas", "bulk", 300, 14000, "nas")


class TrialCopy(unittest.TestCase):
    def test_on_a_good_line_everything_is_fine(self):
        f = Twin.forecast(home([CALL, AUDIO, TV, PULL]))
        for a in f:
            self.assertGreaterEqual(a["qoo"], 60, a)
        call = next(a for a in f if a["label"] == "video")
        self.assertGreaterEqual(call["gets_down"], 2200)

    def test_the_line_drops_to_4g_and_the_tv_pays_not_the_call(self):
        f = {a["label"]: a for a in Twin.forecast(home([CALL, AUDIO, TV, PULL], THIN))}
        self.assertGreaterEqual(f["video"]["qoo"], 60)
        self.assertGreaterEqual(f["voip"]["qoo"], 80)
        self.assertLess(f["streaming"]["gets_down"], 14000)

    def test_a_boost_that_would_break_someone_elses_call_is_harm(self):
        h = home([CALL, Use("phone", "video", 2200, 1700, "phone"), PUSH], {"down": 9000.0, "up": 2900.0})
        t = Twin.trial(h, {"boost": {"target": "phone", "goal": "low_latency", "demand_down_kbit": 9000, "demand_up_kbit": 3700, "priority": 3}})
        self.assertEqual(t["verdict"], "harm", t)
        self.assertIn("call", t["summary"])
        self.assertTrue(t["worse"])

    def test_a_boosted_download_never_pushes_a_call_out(self):
        h = home([CALL, Use("pc", "bulk", 9000, 2500, "desktop")], THIN)
        t = Twin.trial(h, {"boost": {"target": "pc", "goal": "throughput", "demand_down_kbit": 9000, "demand_up_kbit": 2500, "priority": 3}})
        self.assertNotEqual(t["verdict"], "harm", t)
        self.assertGreaterEqual(next(a for a in t["apps"] if a["label"] == "video")["gets_up"], 1500)

    def test_a_boost_that_costs_only_a_download_is_fine(self):
        t = Twin.trial(home([CALL, AUDIO, PULL]), {"boost": {"target": "laptop", "goal": "low_latency", "demand_down_kbit": 4000, "demand_up_kbit": 2500}})
        self.assertIn(t["verdict"], ("fine", "costs"))

    def test_what_if_the_fibre_fails_now(self):
        t = Twin.trial(home([CALL, AUDIO, TV]), {"rates": THIN})
        self.assertIn("streaming", {w["label"] for w in t["worse"]})

    def test_a_config_change_is_tried_before_it_is_used(self):
        t = Twin.trial(home([CALL, PUSH], THIN), {"config": {"policy.floor_fraction.bulk": 0.7}})
        self.assertEqual(t["verdict"], "harm", t["summary"])
        self.assertEqual(Twin.trial(home([CALL, PUSH], THIN), {"config": {"policy.remainder_bulk_share": 0.4}})["verdict"], "fine")

    def test_it_keeps_score_of_its_own_forecasts(self):
        tw = Twin(None)
        tw.note(100.0, [{"dev": "laptop", "label": "video", "then": 90}, {"dev": "tv", "label": "streaming", "then": 40}], "boost")
        self.assertIsNone(tw.check(105.0, [{"ip": "laptop", "label": "video", "qoo": 80}]))
        r = tw.check(120.0, [{"ip": "laptop", "label": "video", "qoo": 84}, {"ip": "tv", "label": "streaming", "qoo": 50}])
        self.assertEqual(r["errors"], [6, 10])
        self.assertEqual(tw.info()["checked"], 1)
        self.assertAlmostEqual(tw.info()["median_error"], 8)


class WillItWork(unittest.TestCase):
    def ask(self, what, h, dev="phone", kind="phone"):
        return R.answer(h, what, dev, kind)

    def test_yes_on_a_quiet_fibre_line(self):
        for what in R.ACTIVITIES:
            a = self.ask(what, home())
            self.assertEqual(a["answer"], "yes", a)

    def test_a_4k_film_on_the_backup_line_works_in_a_lower_quality(self):
        a = self.ask("film_4k", home([AUDIO], THIN), "tv", "tv")
        self.assertIn(a["answer"], ("reduced", "no"))
        self.assertIn("Mbit/s", a["why"])

    def test_a_cloud_game_far_from_its_server_does_not_work_and_says_why(self):
        a = self.ask("cloud_game", home(path=180.0))
        self.assertEqual(a["answer"], "no")
        self.assertIn("delay", a["why"])

    def test_weak_wifi_is_named(self):
        h = home()
        h.lan["phone"] = Dist([40.0, 90.0, 160.0, 220.0])
        a = self.ask("video_call", h)
        self.assertNotEqual(a["answer"], "yes")
        self.assertIn("Wi-Fi", a["why"])
        self.assertTrue(any("closer" in f for f in a["fix"]))

    def test_it_says_when_a_boost_or_a_pause_makes_it_work(self):
        busy = [Use(f"d{i}", "video", 2200, 1700, "laptop") for i in range(1)] + [PUSH, Use("pc", "bulk", 6000, 100, "desktop")]
        a = self.ask("group_call", home(busy, {"down": 12000.0, "up": 5000.0}, names={"nas": "NAS", "pc": "Office PC"}))
        self.assertIn(a["answer"], ("yes", "boost", "reduced"))
        if a["answer"] != "yes":
            self.assertTrue(a["fix"])

    def test_how_long_an_upload_takes(self):
        a = self.ask("upload_1gb", home())
        self.assertIn("min", a["why"])


if __name__ == "__main__":
    unittest.main()
