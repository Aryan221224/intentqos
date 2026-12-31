"""Which app is this? (apps.py): named by who owns the server's address, the port and the kind of traffic, never by content."""
import os
import sys
import time
import types
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from intentqos.apps import AppNames  # noqa: E402
from intentqos.capture import Flow, Window  # noqa: E402
from intentqos.context import HouseSense  # noqa: E402
from intentqos.features import recent_rates  # noqa: E402

N = AppNames(os.path.join(ROOT, "models", "apps.json"))


class Names(unittest.TestCase):
    def test_the_apps_people_know(self):
        for ip, proto, port, label, want in (
                ("52.113.10.9", 17, 3479, "video", "Microsoft Teams"), ("142.250.82.5", 17, 3478, "video", "Google Meet"), ("74.125.250.10", 17, 19305, "voip", "Google Meet"),
                ("2001:4860:4864:6::81", 17, 3478, "video", "Google Meet"), ("45.57.10.10", 6, 443, "streaming", "Netflix"), ("144.195.10.80", 17, 8801, "video", "Zoom"),
                ("157.240.16.54", 17, 3478, "voip", "WhatsApp"), ("155.133.248.40", 6, 443, "bulk", "Steam"), ("142.250.70.14", 6, 443, "streaming", "YouTube")):
            self.assertIn(want, N.name(ip, proto, port, label) or "", (ip, label))

    def test_unknown_servers_get_no_name(self):
        self.assertIsNone(N.name("203.0.113.10", 6, 443, "web"))
        self.assertIsNone(N.name("nonsense", 6, 443, "web"))
        self.assertIsNone(AppNames("/no/such/file").name("45.57.10.10", 6, 443, "streaming"))

    def test_loads_fast_and_looks_up_faster(self):
        t = time.perf_counter()
        n = AppNames(N.path)
        load = time.perf_counter() - t
        t = time.perf_counter()
        for i in range(2000):
            n.owner(f"45.{i % 250}.{i % 199}.7")
        look = time.perf_counter() - t
        self.assertLess(load, 0.25)
        self.assertLess(look / 2000, 50e-6)
        self.assertLess(os.path.getsize(N.path), 90_000)


def flow(dev, remote, proto, port, down_kbit, up_kbit=60.0, frames=0, up_size=120, windows=20, t0=0.0, mine=0):
    f = Flow((dev, remote, proto, mine or 40000 + port % 1000, port), 6 if ":" in remote else 4, t0)
    for _ in range(windows):
        w = Window()
        w.by_dn, w.by_up = int(down_kbit * 62.5), int(up_kbit * 62.5)
        w.pk_dn, w.pk_up = max(1, w.by_dn // 1200), max(1, w.by_up // up_size)
        w.fr_dn = frames
        f.hist.append(w)
        f.pk_dn, f.pk_up, f.by_dn, f.by_up = f.pk_dn + w.pk_dn, f.pk_up + w.pk_up, f.by_dn + w.by_dn, f.by_up + w.by_up
    f.dev, f.last = dev, t0 + windows * 0.5
    return f


def settle(flows, labels, kinds=None, away=False):
    ds = {f.id(): types.SimpleNamespace(label=lb, committed=lb, source="ml", confidence=0.9) for f, lb in zip(flows, labels)}
    s = HouseSense(rate=recent_rates, owner=N.owner, expect=N.expect)
    s.away = away
    s.settle(flows, ds, lambda d: (kinds or {}).get(d, "other"), 10.0)
    return [ds[f.id()] for f in flows]


class Evidence(unittest.TestCase):
    """The owner of the address corrects what the packet pattern alone gets wrong."""

    def one(self, label, *a, kinds=None, **k):
        return settle([flow("192.168.1.10", *a, **k)], [label], kinds)[0]

    def test_a_meeting_is_a_meeting(self):
        self.assertEqual(self.one("streaming", "144.195.10.80", 17, 8801, 2500, 1500).committed, "video")
        self.assertEqual(self.one("web", "52.113.10.9", 17, 3479, 60, 60).committed, "voip")

    def test_a_film_is_not_a_download_and_a_game_download_is_no_film(self):
        self.assertEqual(self.one("bulk", "45.57.10.10", 6, 443, 9000).committed, "streaming")
        self.assertEqual(self.one("streaming", "155.133.248.40", 6, 443, 60000).committed, "bulk")

    def test_a_game_server(self):
        self.assertEqual(self.one("voip", "162.249.72.10", 17, 7100, 120, 60).committed, "gaming")

    def test_what_the_household_said_stays(self):
        f = flow("192.168.1.10", "45.57.10.10", 6, 443, 9000)
        d = types.SimpleNamespace(label="bulk", committed="bulk", source="user", confidence=1.0)
        HouseSense(rate=recent_rates, owner=N.owner, expect=N.expect).settle([f], {f.id(): d}, lambda _: "other", 10.0)
        self.assertEqual(d.committed, "bulk")


class CloudGame(unittest.TestCase):
    def test_sixty_pictures_a_second_with_a_controller_in_hand(self):
        f = flow("192.168.1.10", "203.0.113.77", 17, 9002, 25000, 150, frames=30, up_size=90)
        d = settle([f], ["streaming"])[0]
        self.assertEqual(d.committed, "gaming")
        self.assertTrue(f.meta["heavy"], "it needs a call's treatment, not a small game's lane")

    def test_a_video_call_and_a_web_film_are_not_games(self):
        self.assertEqual(settle([flow("a", "203.0.113.77", 17, 3478, 2500, 2200, frames=15, up_size=1000)], ["video"])[0].committed, "video")
        self.assertEqual(settle([flow("a", "203.0.113.77", 17, 443, 25000, 300, frames=2, up_size=70)], ["streaming"])[0].committed, "streaming")
        self.assertEqual(settle([flow("a", "203.0.113.77", 17, 51820, 40000, 700, frames=1, up_size=130)], ["bulk"])[0].committed, "bulk", "a VPN download")

    def test_a_small_game_stays_in_the_fast_lane(self):
        f = flow("192.168.1.10", "203.0.113.77", 17, 7100, 200, 80, frames=0)
        settle([f], ["gaming"])
        self.assertFalse(f.meta.get("heavy"))


class TheSoundOfACall(unittest.TestCase):
    """Sound and a small game look alike: a small packet every twentieth of a second. For the queues it is all the same, but "the game on
    your laptop was poor" is a strange answer after a video call."""

    def test_beside_the_pictures_from_the_same_server(self):
        pictures = flow("lap", "203.0.113.10", 17, 9003, 2100, 1700, frames=12, up_size=1000)
        sound = flow("lap", "203.0.113.10", 17, 9003, 80, 80, mine=50987)
        self.assertEqual([d.committed for d in settle([sound, pictures], ["gaming", "video"])], ["voip", "video"])

    def test_a_game_stays_a_game(self):
        pictures = flow("lap", "203.0.113.10", 17, 9003, 2100, 1700, frames=12, up_size=1000)
        for other in (flow("lap", "198.51.100.7", 17, 7100, 120, 60), flow("pc", "203.0.113.10", 17, 9003, 80, 80, mine=50987)):
            self.assertEqual(settle([other, pictures], ["gaming", "video"])[0].committed, "gaming", "another server, or somebody else")
        big = flow("lap", "203.0.113.10", 17, 9003, 900, 80, mine=50987)
        self.assertEqual(settle([big, pictures], ["gaming", "video"])[0].committed, "gaming", "too much for sound")


class Cameras(unittest.TestCase):
    def test_a_camera_counts_as_live_video_only_while_nobody_is_home(self):
        f = flow("cam", "203.0.113.9", 6, 443, 30, 2500, up_size=1200)
        self.assertEqual(settle([f], ["bulk"], {"cam": "camera"}, away=False)[0].committed, "bulk")
        self.assertEqual(settle([f], ["bulk"], {"cam": "camera"}, away=True)[0].committed, "video")


if __name__ == "__main__":
    unittest.main()
