"""Traffic to networks known to be run by criminals is stopped, and the household hears which device tried."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from intentqos import config as C  # noqa: E402
from intentqos.guard import Guard, parse  # noqa: E402

DROP4 = "\n".join([json.dumps({"cidr": "1.10.16.0/20", "sblid": "SBL256894", "rir": "apnic"}), json.dumps({"cidr": "2.57.232.0/23", "sblid": "x", "rir": "ripe"}),
                   json.dumps({"type": "metadata", "timestamp": 1798500000, "copyright": "(c) 2026 The Spamhaus Project SLU"})])
DROP6 = json.dumps({"cidr": "2001:db8:bad::/48", "sblid": "y"})
FEODO = "# Feodo Tracker\n# Terms Of Use\r\n50.16.16.211\r\n162.243.103.246\n"


class Rig:
    def __init__(self, tmp, texts=None, on=True, **over):
        self.cfg = C.load(None)
        self.cfg["guard"].update(enabled=on, **over)
        self.cfg["data"]["dir"] = tmp
        self.nft, self.events, self.fetched, self.hits = [], [], [], ""
        self.texts = texts or {"drop_v4": DROP4, "drop_v6": DROP6, "feodo": FEODO}
        self.g = Guard(self.cfg, "br-lan", run=self.run, fetch=self.fetch, emit=lambda k, m, lv="info": self.events.append((k, m, lv)), name=lambda ip: {"192.168.1.30": "Camera"}.get(ip, ip),
                       wall=lambda: self.t)
        self.t = 1_798_500_000.0

    def run(self, cmd, inp=None):
        self.nft.append((cmd, inp or ""))
        return self.hits if "list" in cmd else ""

    def fetch(self, url):
        self.fetched.append(url)
        for k, v in self.texts.items():
            if k in url:
                if v is None:
                    raise OSError("no route")
                return v
        raise OSError("unknown list")

    def loaded(self):
        return next((i for c, i in reversed(self.nft) if "elements" in i), "")


class TheGuard(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.t.cleanup()

    def test_reads_both_kinds_of_list(self):
        self.assertEqual(sorted(map(str, parse(DROP4))), ["1.10.16.0/20", "2.57.232.0/23"])
        self.assertEqual(sorted(map(str, parse(FEODO))), ["162.243.103.246/32", "50.16.16.211/32"])

    def test_off_it_fetches_nothing_and_blocks_nothing(self):
        r = Rig(self.t.name, on=False)
        r.g.step()
        self.assertEqual((r.fetched, r.nft), ([], []))

    def test_on_it_blocks_the_lists_in_its_own_table(self):
        r = Rig(self.t.name)
        r.g.step()
        text = r.loaded()
        for x in ("1.10.16.0/20", "50.16.16.211", "2001:db8:bad::/48", 'iifname "br-lan"'):
            self.assertIn(x, text)
        self.assertIn("table inet iq_guard", text)
        self.assertNotIn("table inet intentqos", text)
        self.assertEqual(r.g.info()["networks"], 5)

    def test_once_a_day_is_enough(self):
        r = Rig(self.t.name)
        r.g.step()
        n = len(r.fetched)
        r.t += 3600
        r.g.step()
        self.assertEqual(len(r.fetched), n)
        r.t += 26 * 3600
        r.g.step()
        self.assertGreater(len(r.fetched), n)

    def test_it_never_blocks_home_or_what_the_router_needs(self):
        bad = "10.0.0.0/8\n192.168.0.0/16\n100.64.0.0/10\n1.1.1.0/24\n0.0.0.0/0\n203.0.113.0/24\n169.254.0.0/16\nfe80::/10\n"
        r = Rig(self.t.name, {"drop_v4": bad, "drop_v6": "", "feodo": ""})
        r.g.step()
        text = r.loaded()
        self.assertIn("203.0.113.0/24", text)
        for x in ("10.0.0.0/8", "192.168", "100.64", "1.1.1.0", "0.0.0.0", "169.254", "fe80"):
            self.assertNotIn(x, text)

    def test_a_list_that_would_block_half_the_internet_is_refused(self):
        r = Rig(self.t.name, {"drop_v4": "\n".join(f"{n}.0.0.0/8" for n in range(30, 90)), "drop_v6": "", "feodo": ""})
        r.g.step()
        self.assertEqual(r.loaded(), "")
        self.assertTrue(any("refused" in m for _, m, _ in r.events))

    def test_a_list_that_cannot_be_fetched_leaves_the_last_one_in_place(self):
        r = Rig(self.t.name)
        r.g.step()
        r.texts = dict.fromkeys(r.texts)
        r.t += 26 * 3600
        r.nft.clear()
        r.g.step()
        self.assertEqual(r.loaded(), "")
        self.assertEqual(r.g.info()["networks"], 5)
        r2 = Rig(self.t.name, dict.fromkeys(("drop_v4", "drop_v6", "feodo")))         # after a restart without internet: the saved list
        r2.g.step()
        self.assertIn("1.10.16.0/20", r2.loaded())

    def test_the_household_hears_which_device_tried(self):
        r = Rig(self.t.name)
        r.g.step()
        r.hits = json.dumps({"nftables": [{"set": {"name": "hit4", "elem": [{"elem": {"val": {"concat": ["192.168.1.30", "1.10.17.9"]}, "timeout": 3600, "expires": 3500}}]}}]})
        r.t += 30
        r.g.step()
        r.t += 30
        r.g.step()
        said = [m for k, m, lv in r.events if "Camera" in m]
        self.assertEqual(len(said), 1, r.events)
        self.assertIn("stopped", said[0])
        h = r.g.info()["stopped"][0]
        self.assertEqual((h["device"], h["address"]), ("Camera", "1.10.17.9"))

    def test_switching_off_takes_the_table_away(self):
        r = Rig(self.t.name)
        r.g.step()
        r.g.on = False
        r.g.step()
        self.assertTrue(any(c[:3] == ["nft", "delete", "table"] for c, _ in r.nft))

    def test_credit_is_given(self):
        r = Rig(self.t.name)
        r.g.step()
        self.assertIn("Spamhaus", r.g.info()["credit"])

    @unittest.skipUnless(shutil.which("nft") and os.geteuid() == 0, "needs nft and root")
    def test_the_kernel_accepts_the_rules(self):
        r = Rig(self.t.name)
        r.g.step()
        p = subprocess.run(["nft", "-c", "-f", "-"], input=r.loaded(), capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)


if __name__ == "__main__":
    unittest.main()
