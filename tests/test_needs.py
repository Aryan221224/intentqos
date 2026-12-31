"""Sharing by need: what each app needs, and how a busy line is split by it."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from intentqos import TIN_BE, TIN_BULK, TIN_INTENT, TIN_L4S, TIN_STREAM, TIN_VIDEO, TIN_VOICE  # noqa: E402
from intentqos import config as C  # noqa: E402
from intentqos import needs as N  # noqa: E402
from intentqos.policy import decide, shield  # noqa: E402

R = {"down": 90000.0, "up": 18000.0}


def app(label, down=0.0, up=0.0, dev="tv", kind="other", l4s=False):
    return N.Use(dev=dev, label=label, down=down, up=up, kind=kind, l4s=l4s)


def share(uses, rates=R, intents=(), cfg=None):
    cfg = cfg or C.load(None)
    need = N.by_class(uses, rates)
    plan = decide(cfg, rates, None, list(intents), need)
    return {d: plan[d]["guarantee"] for d in ("down", "up")}


class Needs(unittest.TestCase):
    def test_a_call_squeezed_to_low_quality_still_gets_room_to_recover(self):
        """The app sends less when the line is full: its measured rate says less than it needs."""
        g = share([app("video", down=300, up=250, dev="laptop"), app("bulk", down=80000)])
        self.assertGreaterEqual(g["down"][TIN_VIDEO], 2500)
        self.assertGreaterEqual(g["up"][TIN_VIDEO], 1500)

    def test_an_audio_only_call_does_not_reserve_video(self):
        g = share([app("video", down=300, up=20, dev="laptop"), app("bulk", up=15000)])
        self.assertLess(g["up"][TIN_VIDEO], 1100)

    def test_a_tv_gets_the_next_quality_step_not_only_what_it_uses(self):
        g = share([app("streaming", down=5000, kind="tv"), app("bulk", down=80000)])
        self.assertGreaterEqual(g["down"][TIN_STREAM], 8000)
        g4k = share([app("streaming", down=17000, kind="tv"), app("bulk", down=70000)])
        self.assertGreaterEqual(g4k["down"][TIN_STREAM], 25000)

    def test_two_tvs_need_twice_as_much(self):
        one = share([app("streaming", down=6000, kind="tv", dev="a")])["down"][TIN_STREAM]
        two = share([app("streaming", down=6000, kind="tv", dev="a"), app("streaming", down=6000, kind="tv", dev="b")])["down"][TIN_STREAM]
        self.assertGreater(two, 1.6 * one)

    def test_downloads_get_what_is_left_and_never_nothing(self):
        busy = [app("video", down=4000, up=3000, dev="laptop"), app("streaming", down=16000, kind="tv"), app("web", down=8000, dev="phone"),
                app("bulk", down=60000, dev="pc")]
        g = share(busy)["down"]
        self.assertGreaterEqual(g[TIN_BULK], 0.05 * R["down"] * 0.999)
        self.assertLess(g[TIN_BULK], g[TIN_BE] + g[TIN_STREAM])
        alone = share([app("bulk", down=80000)])["down"]
        self.assertGreater(alone[TIN_BULK], g[TIN_BULK])

    def test_when_not_everything_fits_calls_come_before_tv_and_tv_before_downloads(self):
        thin = {"down": 8000.0, "up": 2000.0}                         # a 4G backup line
        g = share([app("voip", down=90, up=90), app("video", down=2500, up=1500, dev="laptop"), app("streaming", down=9000, kind="tv"),
                   app("bulk", down=9000)], thin)
        self.assertGreaterEqual(g["down"][TIN_VIDEO], 2500)
        self.assertGreater(g["down"][TIN_STREAM], g["down"][TIN_BULK])
        self.assertGreaterEqual(g["down"][TIN_BULK], 0.05 * 8000 * 0.999)

    def test_shares_always_add_up_and_keep_every_floor(self):
        import random
        rnd = random.Random(4)
        cfg = C.load(None)
        fl = cfg["policy"]["floor_fraction"]
        for _ in range(300):
            rates = {"down": rnd.uniform(1000, 900000), "up": rnd.uniform(500, 300000)}
            uses = [app(rnd.choice(["voip", "video", "gaming", "streaming", "web", "bulk"]), rnd.uniform(0, 90000), rnd.uniform(0, 20000),
                        dev=str(rnd.randint(1, 9)), kind=rnd.choice(["tv", "phone", "other"]), l4s=rnd.random() < 0.2) for _ in range(rnd.randint(0, 14))]
            plan = decide(cfg, rates, None, [], N.by_class(uses, rates))
            for d in ("down", "up"):
                g = plan[d]["guarantee"]
                self.assertAlmostEqual(sum(g.values()), rates[d], delta=rates[d] * 1e-6 + 1)
                for t, name in ((TIN_VOICE, "voice"), (TIN_VIDEO, "video"), (TIN_STREAM, "stream"), (TIN_BE, "besteffort"), (TIN_BULK, "bulk")):
                    self.assertGreaterEqual(g[t], fl[name] * rates[d] * 0.999)
            bounds = {d: (0.02 * rates[d], rates[d]) for d in rates}
            self.assertEqual(shield(cfg, plan, None, bounds, 0).interventions, [])

    def test_a_device_whose_download_speaks_l4s_keeps_its_share_beside_an_ordinary_one(self):
        for label in ("web", "bulk"):                    # (a new download counts as web until it is recognised)
            g = share([app("bulk", down=9000, dev="pc", l4s=True), app(label, down=80000, dev="phone")])["down"]
            self.assertGreaterEqual(g[TIN_L4S], 0.2 * sum(g.values()), f"next to {label}: {g}")

    def test_an_l4s_download_shares_like_any_other_download(self):
        g = share([app("bulk", down=40000, dev="pc", l4s=True), app("streaming", down=8000, kind="tv")])["down"]
        self.assertGreater(g[TIN_L4S], 5000)
        self.assertLess(share([app("streaming", down=8000, kind="tv")])["down"][TIN_L4S], 100)

    def test_a_tv_that_looks_like_a_download_still_gets_a_fair_share(self):
        """The classifier will be wrong sometimes. While a TV fills its buffer it looks like a download; if that cost it
        its share it would never look like a TV again."""
        wrong = [app("bulk", down=20000, dev="tv1"), app("bulk", down=20000, dev="tv2"), app("bulk", down=30000, dev="pc"),
                 app("streaming", down=9000, dev="pc"), app("web", down=600, dev="phone")]
        g = share(wrong)["down"]
        self.assertGreaterEqual(g[TIN_BULK], 0.5 * R["down"] * 0.95 / 4 * 3)
        plan = decide(C.load(None), R, None, [], N.by_class(wrong, R))["down"]
        got = N.split(R["down"], plan["guarantee"], {TIN_BULK: 1e9, TIN_STREAM: 1e9, TIN_BE: 600}, plan["order"], plan["turns"])
        self.assertGreaterEqual(got[TIN_BULK] / 3, 0.8 * R["down"] / 4, "each device in the download class: close to an equal share")

    def test_beyond_its_need_a_stream_is_like_any_other_download(self):
        """Three torrent connections taken for a film must not take the whole line."""
        uses = [app("streaming", down=30000, dev="pc"), app("bulk", down=20000, dev="pc"), app("bulk", down=20000, dev="tv1")]
        plan = decide(C.load(None), R, None, [], N.by_class(uses, R))["down"]
        got = N.split(R["down"], plan["guarantee"], {TIN_BULK: 1e9, TIN_STREAM: 1e9}, plan["order"], plan["turns"])
        self.assertLess(got[TIN_STREAM], 0.5 * R["down"])

    def test_a_boost_keeps_its_grant(self):
        class It:
            target, granted_down_kbit, granted_up_kbit, goal = "laptop", 30000.0, 5000.0, "low_latency"
        g = share([app("bulk", down=80000)], intents=[It()])
        self.assertAlmostEqual(g["down"][TIN_INTENT], 30000, delta=20)

    def test_the_reason_can_be_shown(self):
        rows = N.explain([app("streaming", down=17000, kind="tv", dev="tv1"), app("voip", down=90, up=90, dev="phone")])
        self.assertEqual(rows[0]["dev"], "tv1")
        self.assertIn("4K", rows[0]["why"])


class KernelSplit(unittest.TestCase):
    """needs.split() answers "who gets what" the way the kernel's class tree does."""
    G = {TIN_INTENT: 8.0, TIN_VOICE: 5000.0, TIN_VIDEO: 5000.0, TIN_STREAM: 20000.0, TIN_BE: 40000.0, TIN_L4S: 8.0, TIN_BULK: 19984.0}

    def test_everyone_gets_their_guarantee_and_the_rest_goes_by_order(self):
        got = N.split(90000.0, self.G, {TIN_VIDEO: 4000, TIN_STREAM: 20000, TIN_BE: 60000, TIN_BULK: 1e9})
        self.assertAlmostEqual(got[TIN_VIDEO], 4000)
        self.assertAlmostEqual(got[TIN_BE], 90000 - 4000 - 20000 - 19984, delta=1)     # pages borrow before downloads
        self.assertAlmostEqual(got[TIN_BULK], 19984, delta=1)            # its guarantee only: others still want more
        self.assertAlmostEqual(sum(got.values()), 90000, delta=1)

    def test_equal_order_splits_the_spare_rate_evenly(self):
        got = N.split(90000.0, self.G, {TIN_STREAM: 1e9, TIN_BULK: 1e9})
        self.assertAlmostEqual(got[TIN_BULK] - 19984, got[TIN_STREAM] - 20000, delta=1)
        got = N.split(90000.0, self.G, {TIN_STREAM: 1e9, TIN_BULK: 1e9}, turns={TIN_BULK: 3})      # three devices in it
        self.assertAlmostEqual(got[TIN_BULK] - 19984, 3 * (got[TIN_STREAM] - 20000), delta=1)

    def test_nothing_is_wasted_and_nobody_gets_more_than_it_wants(self):
        import random
        rnd = random.Random(1)
        for _ in range(200):
            dem = {t: rnd.choice([0, rnd.uniform(0, 1e5)]) for t in self.G}
            got = N.split(90000.0, self.G, dem)
            for t in dem:
                self.assertLessEqual(got[t], dem[t] + 1e-6)
                self.assertGreaterEqual(got[t], min(dem[t], self.G[t]) - 1e-6)
            self.assertAlmostEqual(sum(got.values()), min(90000.0, sum(dem.values())), delta=1)


if __name__ == "__main__":
    unittest.main()
