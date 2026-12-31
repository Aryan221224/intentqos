"""Did the change help? The matched-home report against fleets where the right answer is known."""
import math
import os
import random
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from controller.impact import study  # noqa: E402

DAY = 86400.0
T0 = 1_800_000_000.0 - 1_800_000_000.0 % DAY


def fleet(n=240, treated=60, effect=0.0, season=0.0, pick="random", seed=1, days=7, noise=6.0):
    """Homes with their own usual delay, a busy evening, and changes every home sees. Rows as in the roll-up table."""
    rnd = random.Random(seed)
    homes = {}
    for gw in range(1, n + 1):
        base = rnd.lognormvariate(3.2, 0.5)
        plan = rnd.choice([40, 100, 200])
        homes[gw] = {"base": base, "plan": plan, "week": rnd.gauss(0, 8), "eve": rnd.uniform(0.2, 0.8)}
    if pick == "bad":                                  # those that had a bad week are chosen (the classic mistake)
        chosen = sorted(homes, key=lambda g: -(homes[g]["base"] + homes[g]["week"]))[10:10 + 2 * treated:2]
    else:
        chosen = rnd.sample(sorted(homes), treated)
    rows = []
    for gw, h in homes.items():
        for hour in range(int(-24 * days), int(24 * days)):
            t = T0 + hour * 3600
            eve = 1 + h["eve"] * (17 <= hour % 24 <= 22)
            v = h["base"] * eve + (h["week"] if hour < 0 else season) + rnd.gauss(0, noise)
            if gw in chosen and hour >= 0:
                v += effect * h["base"] / 28.0
            v = max(0.0, v)
            rows.append({"gw": gw, "t": t, "p95_add_d": v, "ach_d": 1000 * h["plan"] * 0.2, "plan_d": 1000 * h["plan"],
                         "grade": "D" if v > 60 else "B"})
    return rows, {g: T0 for g in chosen}


class Matched(unittest.TestCase):
    def test_a_real_improvement_is_found_with_its_size(self):
        rows, on = fleet(effect=-15.0)
        r = study(rows, on)
        d = r["measures"]["delay_ms"]
        self.assertEqual(r["verdict"], "better")
        self.assertLess(d["low"], d["effect"])
        self.assertLess(d["high"], 0)
        self.assertTrue(d["low"] - 1 <= -15.5 <= d["high"] + 1, d)
        self.assertLess(d["p"], 0.01)
        self.assertGreaterEqual(r["homes"], 50)

    def test_everything_got_worse_that_week_and_it_still_helped(self):
        rows, on = fleet(effect=-15.0, season=18.0, seed=2)
        d = study(rows, on)["measures"]["delay_ms"]
        self.assertGreater(d["after"], d["before"] - 2)                 # a plain before-and-after shows no gain at all ...
        self.assertLess(d["effect"], -11)                               # ... against homes like them it is there

    def test_no_effect_is_called_no_effect(self):
        wrong = 0
        for seed in range(12):
            rows, on = fleet(effect=0.0, seed=10 + seed)
            wrong += study(rows, on)["verdict"] in ("better", "worse")
        self.assertLessEqual(wrong, 2)

    def test_homes_picked_for_a_bad_week_do_not_fool_it(self):
        rows, on = fleet(effect=0.0, pick="bad", seed=5)
        r = study(rows, on)
        d = r["measures"]["delay_ms"]
        self.assertLess(d["after"] - d["before"], -2.0)                 # they look better by themselves
        self.assertGreater(d["effect"], -3.0)
        self.assertNotEqual(r["verdict"], "better")

    def test_a_harmful_change_is_called_harmful(self):
        rows, on = fleet(effect=12.0, seed=6)
        self.assertEqual(study(rows, on)["verdict"], "worse")

    def test_too_little_to_say(self):
        rows, on = fleet(n=30, treated=3, effect=-15.0)
        r = study(rows, on)
        self.assertEqual(r["verdict"], "too early")
        self.assertIn("homes", r["why"])
        rows, on = fleet(n=60, treated=20, effect=-15.0, days=7)
        r = study([x for x in rows if x["t"] < T0 + 3 * 3600], on)
        self.assertEqual(r["verdict"], "too early")
        self.assertIn("hours", r["why"])

    def test_homes_without_a_like_are_left_out_and_counted(self):
        rows, on = fleet(effect=-15.0, seed=7)
        odd = next(iter(on))
        rows = [dict(x, p95_add_d=x["p95_add_d"] + 400) if x["gw"] == odd else x for x in rows]
        r = study(rows, on)
        self.assertGreaterEqual(r["left_out"], 1)
        self.assertGreater(study(rows, on)["measures"]["delay_ms"]["before"], 5)
        self.assertLess(r["measures"]["delay_ms"]["before"], 100)

    def test_the_check_on_itself(self):
        """The same calculation with a pretended start in the week before, when nothing changed, must find nothing."""
        rows, on = fleet(effect=-15.0, seed=8)
        self.assertLess(abs(study(rows, on)["check"]["effect"]), 2.0)

    def test_bad_time_is_counted_in_minutes_a_day(self):
        rows, on = fleet(effect=-20.0, seed=9)
        b = study(rows, on)["measures"]["bad_min_day"]
        self.assertLess(b["effect"], -10)
        self.assertTrue(0 <= b["after"] <= 1440 and math.isfinite(b["low"]))


if __name__ == "__main__":
    unittest.main()
