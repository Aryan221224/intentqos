"""Router readings (vitals.py) from a made-up /proc and /sys, and what the healer does about them."""
import os
import shutil
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from intentqos.vitals import Vitals  # noqa: E402


def put(root, files):
    for p, v in files.items():
        full = os.path.join(root, p.lstrip("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(str(v))


GOOD = {
    "/proc/loadavg": "0.40 0.30 0.20 1/90 1234", "/proc/uptime": "90000.10 170000.00",
    "/proc/meminfo": "MemTotal:        1004000 kB\nMemFree:          500000 kB\nMemAvailable:     700000 kB\n",
    "/proc/stat": "cpu  1000 0 1000 8000 0 0 500 0 0 0\ncpu0 500 0 500 4000 0 0 250 0 0 0\ncpu1 500 0 500 4000 0 0 250 0 0 0\n",
    "/proc/sys/net/netfilter/nf_conntrack_count": 900, "/proc/sys/net/netfilter/nf_conntrack_max": 65536,
    "/sys/class/thermal/thermal_zone0/temp": 52000, "/sys/class/thermal/thermal_zone0/type": "cpu-thermal",
    "/sys/class/net/eth0/carrier": 1, "/sys/class/net/eth0/speed": 1000, "/sys/class/net/eth0/duplex": "full",
    "/sys/class/net/eth0/statistics/rx_crc_errors": 0, "/sys/class/net/eth0/statistics/rx_errors": 0,
    "/sys/class/net/eth0/statistics/tx_errors": 0, "/sys/class/net/eth0/statistics/rx_packets": 100000, "/sys/class/net/eth0/statistics/rx_dropped": 0,
    "/sys/class/net/eth0/carrier_changes": 2,
}


class Readings(unittest.TestCase):
    def setUp(self):
        self.r = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.r, True)
        put(self.r, GOOD)
        self.v = Vitals(root=self.r, wan="eth0", lan="br-lan", run=lambda cmd, timeout=3: "", dns=lambda server: 9.0, now=lambda: 1_800_000_000.0)

    def by(self):
        return {x["key"]: x for x in self.v.read()}

    def test_a_healthy_router_has_nothing_to_report(self):
        self.by()
        put(self.r, {"/proc/stat": "cpu  1100 0 1100 9000 0 0 550 0 0 0\ncpu0 1 0 1 1\ncpu1 1 1 1 1\n", "/sys/class/net/eth0/statistics/rx_packets": 101000,
                     "/tmp/dhcp.leases": "1 aa 192.168.1.2 phone *\n"})
        r = self.by()
        self.assertEqual([x for x in r.values() if x["state"] in ("warn", "bad")], [])
        self.assertEqual(r["wan_speed"]["value"], 1000)
        self.assertEqual(r["memory_free"]["value"], 70)
        self.assertEqual(r["cpu"]["value"], 20)
        self.assertGreater(len(r), 14)

    def test_space_is_short_only_when_it_is_short(self):
        """Seven per cent of a computer's disk are gigabytes; seven per cent of a router's flash are not."""
        from types import SimpleNamespace
        from unittest import mock
        for blocks, free, want in ((60_000_000, 4_000_000, "ok"), (50_000, 3_000, "warn"), (50_000, 1_000, "bad"), (50_000, 20_000, "ok")):
            with mock.patch("os.statvfs", return_value=SimpleNamespace(f_bavail=free, f_blocks=blocks, f_frsize=4096)):
                self.assertEqual(self.by()["tmp_free"]["state"], want, (blocks, free))

    def test_one_core_full_of_packets_shows_although_the_other_one_rests(self):
        self.by()
        put(self.r, {"/proc/stat": "cpu  1000 0 1000 9020 0 0 1480 0 0 0\ncpu0 500 0 500 4020 0 0 1230 0 0 0\ncpu1 500 0 500 5000 0 0 250 0 0 0\n"})
        r = self.by()
        self.assertEqual((r["cpu"]["value"], r["cpu"]["state"]), (49, "ok"))
        self.assertEqual((r["cpu_core"]["value"], r["cpu_core"]["state"]), (98, "warn"))
        self.assertTrue(self.v.packets_fill_a_core)
        put(self.r, {"/proc/stat": "cpu  2000 0 1000 10020 0 0 1480 0 0 0\ncpu0 1500 0 500 4020 0 0 1230 0 0 0\ncpu1 500 0 500 6000 0 0 250 0 0 0\n"})
        self.by()
        self.assertFalse(self.v.packets_fill_a_core, "a busy program is not packet work")

    def test_the_gauge_looks_at_the_core_that_moves_the_packets(self):
        from intentqos.vitals import Processor
        p = Processor(os.path.join(self.r, "proc/stat"))
        put(self.r, {"/proc/stat": "cpu  0 0 0 0\ncpu0 0 0 0 1000 0 0 0 0 0 0\ncpu1 0 0 0 1000 0 0 0 0 0 0\nintr 5\n"})
        self.assertEqual(p.read(), 0.0)
        with open(os.path.join(self.r, "proc/stat"), "r+") as f:                    # (the same open file, as /proc is)
            f.write("cpu  0 0 0 0\ncpu0 0 0 0 1002 0 8 90 0 0 0\ncpu1 99 0 0 1001 0 0 0 0 0 0\nintr 5\n")
        self.assertAlmostEqual(p.read(), 0.98)
        with open(os.path.join(self.r, "proc/stat"), "r+") as f:
            f.write("cpu  0 0 0 0\ncpu0 45 0 0 1002 0 9 144 0 0 0\ncpu1 199 0 0 1001 0 0 0 0 0 0\nintr 5\n")
        self.assertAlmostEqual(p.read(), 0.55, msg="packets go first: a core that programs fill up still has room for them")

    def test_a_healthy_router_starts_few_programs(self):
        ran, up = [], [True]

        def run(cmd, timeout=3):
            ran.append(cmd[0])
            return '{"radio0": {"up": %s, "config": {"channel": "6", "band": "2g"}, "interfaces": [{"ifname": "phy0-ap0"}]}}' % str(up[0]).lower() if cmd[0] == "ubus" else ""
        self.v.run = run
        for _ in range(6):
            self.assertIn("wifi_radio0", self.by(), "the last reading stands in between")
        self.assertEqual(ran.count("ubus"), 2)
        up[0] = False
        for _ in range(6):
            self.by()
        self.assertGreaterEqual(ran.count("ubus"), 6, "but what is wrong is looked at every time")

    def test_a_bad_cable_is_seen_by_its_errors_and_its_speed(self):
        self.by()
        put(self.r, {"/sys/class/net/eth0/statistics/rx_crc_errors": 900, "/sys/class/net/eth0/statistics/rx_packets": 101000,
                     "/sys/class/net/eth0/speed": 100})
        r = self.by()
        self.assertEqual(r["wan_errors"]["state"], "bad")
        self.assertIn("cable", r["wan_errors"]["why"])

    def test_a_flapping_link_a_full_table_heat_and_a_wrong_clock(self):
        self.by()
        put(self.r, {"/sys/class/net/eth0/carrier_changes": 14, "/proc/sys/net/netfilter/nf_conntrack_count": 64000,
                     "/sys/class/thermal/thermal_zone0/temp": 101000})
        self.v.now = lambda: 100.0
        r = self.by()
        for k in ("wan_flaps", "connections", "temperature", "clock"):
            self.assertIn(r[k]["state"], ("warn", "bad"), k)

    def test_missing_files_are_left_out_not_guessed(self):
        v = Vitals(root=tempfile.mkdtemp(), wan="eth0", lan="br-lan", run=lambda cmd, timeout=3: "", dns=lambda server: None, now=lambda: 1_800_000_000.0)
        r = {x["key"]: x for x in v.read()}
        self.assertNotIn("temperature", r)
        self.assertEqual(r["dns"]["state"], "bad")


class Healing(unittest.TestCase):
    """Find, fix, check that it helped, and know when to ask a person."""

    def setUp(self):
        from intentqos.healer import Healer
        self.t, self.did, self.facts, self.calls = 1000.0, [], {}, False
        self.h = Healer(facts=lambda: dict(self.facts), do=lambda name: self.did.append(name) or True, in_use=lambda: self.calls,
                        emit=lambda *a: None, now=lambda: self.t)

    def pass_time(self, seconds, every=10):
        for _ in range(int(seconds / every)):
            self.t += every
            self.h.step()

    def test_dns_that_stops_answering_is_restarted_once_and_checked(self):
        self.facts = {"dns_ok": False, "internet": True}
        self.pass_time(20)
        self.assertEqual(self.did, [], "one slow answer is not a fault")
        self.pass_time(20)
        self.assertEqual(self.did, ["restart_dns"])
        self.facts["dns_ok"] = True
        self.pass_time(40)
        self.assertEqual(self.did, ["restart_dns"])
        self.assertEqual(self.h.log[0]["result"], "fixed")

    def test_when_the_first_step_does_not_help_it_tries_the_next_and_then_asks_for_a_person(self):
        self.facts = {"dns_ok": False, "internet": True}
        self.pass_time(600)
        self.assertEqual(self.did, ["restart_dns", "other_dns"])
        self.assertEqual(self.h.log[0]["result"], "needs a person")
        self.assertTrue(self.h.advice())

    def test_shaping_that_somebody_removed_comes_back_at_once(self):
        self.facts = {"shaping_ok": False}
        self.pass_time(10)
        self.assertEqual(self.did, ["restore_shaping"])

    def test_a_processor_full_of_packets_gets_queues_that_need_less_work(self):
        self.facts = {"cpu_full": True}
        self.pass_time(20)
        self.assertEqual(self.did, [], "a short peak is not a fault")
        self.pass_time(30)
        self.assertEqual(self.did, ["simpler_queues"])

    def test_a_disruptive_repair_waits_for_the_call_to_end(self):
        self.calls = True
        self.facts = {"wifi_off": "radio1", "internet": True}
        self.pass_time(120)
        self.assertEqual(self.did, [])
        self.calls = False
        self.pass_time(20)
        self.assertEqual(self.did, ["start_wifi"])

    def test_but_not_when_the_internet_is_gone_anyway(self):
        self.calls = True
        self.facts = {"internet": False, "wan_link": True, "on_backup": False}
        self.pass_time(120)
        self.assertEqual(self.did[0], "renew_wan")

    def test_it_never_loops(self):
        self.facts = {"internet": False, "wan_link": True, "on_backup": False}
        self.pass_time(3600)
        self.assertLessEqual(len(self.did), 6)

    def test_a_broken_cable_is_not_something_software_can_fix(self):
        self.facts = {"cable_bad": "2.1 % damaged packets"}
        self.pass_time(60)
        self.assertEqual(self.did, [])
        self.assertIn("cable", self.h.advice()[0]["what_to_do"])


if __name__ == "__main__":
    unittest.main()
