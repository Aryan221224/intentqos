"""Labels in the light of the whole device: what one connection cannot show, its neighbours do (context.py)."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from intentqos.classifier import Decision  # noqa: E402
from intentqos.context import HouseSense  # noqa: E402


class F:
    def __init__(self, n, dev="pc", remote="203.0.113.10", port=6881, down=2000.0, up=20.0, age=20.0, proto=6):
        self.key, self.dev, self.remote_ip, self.rport, self.proto, self.first = n, dev, remote, port, proto, 100.0 - age
        self.down, self.up, self.meta = down, up, {}

    def id(self):
        return str(self.key)


def run(flows, labels, kinds=None, sense=None, now=100.0):
    dec = {f.id(): Decision(lb, 0.9, "ml", [lb], committed=lb) for f, lb in zip(flows, labels)}
    s = sense or HouseSense(rate=lambda f: (f.up, f.down), port=lambda f: f.rport)
    s.settle(flows, dec, lambda d: (kinds or {}).get(d, "other"), now)
    return [dec[f.id()].committed for f in flows]


class Sense(unittest.TestCase):
    def test_a_torrent_with_many_connections_is_one_download(self):
        fl = [F(i, remote=f"198.51.{i}.7", port=20000 + i) for i in range(20)]
        self.assertEqual(set(run(fl, ["bulk"] * 15 + ["streaming"] * 3 + ["web"] * 2)), {"bulk"})

    def test_a_browser_with_many_short_connections_is_not(self):
        fl = [F(i, remote=f"198.51.{i}.7", port=443, down=150, age=2) for i in range(20)]
        self.assertEqual(run(fl, ["web"] * 20), ["web"] * 20)

    def test_connections_to_the_same_server_are_one_app(self):
        fl = [F(i, port=443) for i in range(5)]
        self.assertEqual(run(fl, ["bulk", "bulk", "streaming", "bulk", "bulk"]), ["bulk"] * 5)

    def test_a_tv_fills_its_buffer_it_does_not_download(self):
        fl = [F(1, dev="tv", port=443, down=40000)]
        self.assertEqual(run(fl, ["bulk"], {"tv": "tv"}), ["streaming"])
        self.assertEqual(run([F(1, dev="pc", port=443, down=40000)], ["bulk"]), ["bulk"])

    def test_a_tv_that_receives_a_lot_shows_a_film(self):
        self.assertEqual(run([F(1, dev="tv", port=443, down=9000)], ["web"], {"tv": "tv"}), ["streaming"])
        self.assertEqual(run([F(1, dev="tv", port=443, down=400)], ["web"], {"tv": "tv"}), ["web"], "menus and pictures")
        self.assertEqual(run([F(1, dev="pc", port=443, down=9000)], ["web"], {"tv": "tv"}), ["web"])

    def test_the_next_page_does_not_wait_with_the_downloads(self):
        """One connection carries page after page. Its first fast burst looks like a download; if that label stayed, the
        next page would queue behind the torrent (seen in the lab: 170 instead of 85 ms)."""
        class W:
            def __init__(self, mb):
                self.by_dn, self.by_up = mb * 1e6, 1000 if mb else 0
        import collections

        def live(pattern):
            f, sense, out = F(1), HouseSense(rate=lambda f: (f.up, f.down), port=lambda f: f.rport), []
            f.hist, f.first = collections.deque(maxlen=16), 100.0
            for i, mb in enumerate(pattern):
                f.hist.append(W(mb))
                f.down = sum(w.by_dn for w in list(f.hist)[-4:]) * 8 / 1000 / 2
                out.append(run([f], ["bulk"], sense=sense, now=100.5 + 0.5 * i)[0])
            return out
        pages = live([0.2, 0, 0, 0, 0, 0, 0.3, 0, 0, 0, 0.25, 0.1, 0, 0, 0, 0, 0, 0, 0, 0.2])
        self.assertEqual(set(pages[4:]), {"web"}, pages)
        pull = live([0.02, 0.1, 0.8] + [2.0] * 17)
        self.assertEqual(set(pull[8:]), {"bulk"}, pull)
        film = live([2, 2, 2, 0, 0, 0, 0, 2, 2, 0, 0, 0, 0, 2, 2, 0, 0, 0, 0, 2, 2])
        self.assertEqual(set(film[8:]), {"streaming"}, film)

    def test_more_than_any_page(self):
        """A download that began like a page travelled with the pages for ten seconds, and pages get four fifths of the line at most while
        somebody talks. After 25 MB without a pause nobody needs more proof."""
        class W:
            def __init__(self, mb):
                self.by_dn, self.by_up = mb * 1e6, 1000

        def one(pieces, says):
            f = F(1)
            f.hist = [W(x) for x in pieces]
            dec = {f.id(): Decision(says, 0.9, "ml", [says], committed="web")}
            HouseSense(rate=lambda f: (f.up, f.down), port=lambda f: f.rport).settle([f], dec, lambda d: "other", 100.0)
            return dec[f.id()].committed
        self.assertEqual(one([4.5] * 6, "bulk"), "bulk")
        self.assertEqual(one([4.5] * 4, "bulk"), "web", "18 MB can be a page full of pictures")
        self.assertEqual(one([4.5] * 6, "web"), "web", "only where the packets say so as well")
        self.assertEqual(one([9, 0, 0, 0, 0, 9, 0, 0, 0, 0, 9, 0, 0], "bulk"), "web", "big pages, one after the other")

    def test_a_download_does_not_pause(self):
        """Pages come in small bursts with reading time between them, film pieces in large ones."""
        class W:
            def __init__(self, mb):
                self.by_dn, self.by_up = mb * 1e6, 1000
        page, film, pull = F(1, dev="a"), F(2, dev="b"), F(3, dev="c")
        page.hist = [W(x) for x in (0.3, 0, 0, 0, 0.2, 0, 0, 0, 0, 0.3, 0, 0, 0.1, 0, 0, 0)]
        film.hist = [W(x) for x in (2.0, 1.9, 0, 0, 0, 0, 2.1, 2.0, 0, 0, 0, 0, 2.2, 1.8, 0, 0)]
        pull.hist = [W(x) for x in (2.0, 1.9, 1.5, 1.8, 2.0, 1.7, 2.1, 2.0, 1.9, 1.6, 0.2, 1.8, 2.2, 1.8, 2.0, 2.1)]
        self.assertEqual(run([page, film, pull], ["bulk"] * 3), ["web", "streaming", "bulk"])

    def test_calls_games_and_what_the_household_said_are_left_alone(self):
        fl = [F(i) for i in range(12)]
        dec = {f.id(): Decision("bulk", 0.9, "ml", ["bulk"], committed="bulk") for f in fl}
        dec["0"] = Decision("streaming", 1.0, "user", ["streaming"], committed="streaming")
        dec["1"] = Decision("video", 0.9, "ml", ["video"], committed="video")
        HouseSense(rate=lambda f: (f.up, f.down), port=lambda f: f.rport).settle(fl, dec, lambda d: "other", 100.0)
        self.assertEqual((dec["0"].committed, dec["1"].committed), ("streaming", "video"))

    def test_the_torrent_stays_a_torrent_while_it_has_fewer_connections_for_a_moment(self):
        s = HouseSense(rate=lambda f: (f.up, f.down), port=lambda f: f.rport)
        many = [F(i, remote=f"198.51.{i}.7", port=20000 + i) for i in range(12)]
        run(many, ["bulk"] * 12, sense=s)
        self.assertEqual(run(many[:6], ["streaming"] * 6, sense=s, now=104.0), ["bulk"] * 6)
        self.assertEqual(run(many[:2], ["streaming"] * 2, sense=s, now=160.0), ["streaming"] * 2)


if __name__ == "__main__":
    unittest.main()
