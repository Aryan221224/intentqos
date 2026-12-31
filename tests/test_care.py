"""care.py: the healer's facts and hands on a real router, with the commands recorded instead of run."""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from intentqos.care import Care, Hands  # noqa: E402

DUMP = json.dumps({"interface": [{"interface": "loopback", "l3_device": "lo"}, {"interface": "wan", "l3_device": "pppoe-wan", "device": "eth0"},
                                 {"interface": "wan6", "l3_device": "pppoe-wan"}, {"interface": "phone", "l3_device": "usb0"}]})


class HandsOnTheRouter(unittest.TestCase):
    def setUp(self):
        self.ran, self.files = [], {}

        def run(cmd, timeout=3):
            self.ran.append(" ".join(cmd))
            return DUMP if cmd[:2] == ["ubus", "call"] else ""
        self.h = Hands(wan="pppoe-wan", backup=lambda: "usb0", run=run, script=lambda cmd, wait=15: run(cmd) is not None,
                       write=lambda p, s, append=False: self.files.__setitem__(p, self.files.get(p, "") + s) or True,
                       read=lambda p: "65536" if p.endswith("conntrack_max") else self.files.get(p, ""))

    def test_the_provider_line_is_renewed_by_its_own_name(self):
        self.h.do("renew_wan")
        self.assertIn("ifup wan", self.ran)

    def test_the_backup_phone_is_restarted_and_not_the_fibre(self):
        self.h.do("restart_backup")
        self.assertIn("ifup phone", self.ran)
        self.assertNotIn("ifup wan", self.ran)

    def test_the_port_is_the_cable_under_pppoe(self):
        self.h.do("restart_port")
        did = "; ".join(self.ran)
        self.assertIn("ip link set eth0 down", did)
        self.assertIn("ip link set eth0 up", did)
        self.assertIn("ifup wan", did)

    def test_other_dns_servers_are_added_only_until_the_line_reconnects(self):
        self.h.do("other_dns")
        self.assertIn("nameserver 1.1.1.1", self.files["/tmp/resolv.conf.d/resolv.conf.auto"])
        self.assertFalse(any("uci" in c for c in self.ran), "the settings stay as they are")
        self.assertTrue(self.h.do("other_dns"))
        self.assertEqual(self.files["/tmp/resolv.conf.d/resolv.conf.auto"].count("nameserver 1.1.1.1"), 1, "an hour later they are still there")

    def test_a_bigger_connection_table_has_a_limit(self):
        self.h.do("bigger_table")
        self.assertEqual(self.files["/proc/sys/net/netfilter/nf_conntrack_max"], "131072")

    def test_an_unknown_action_is_refused(self):
        self.assertFalse(self.h.do("rm_rf"))


class ServiceScripts(unittest.TestCase):
    """The router's own scripts restart a service by stopping it and then starting it. One that is cut off between the two
    leaves the home without name lookups and addresses: on an emulated router under full load a restart took longer than the
    15 s we gave it, and the DNS service stayed stopped (30 December 2026)."""

    def setUp(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        self.svc, self.up = os.path.join(d, "dnsmasq"), os.path.join(d, "running")
        with open(self.svc, "w") as f:
            f.write(f"#!/bin/sh\nrm -f {self.up}\nsleep 0.6\ntouch {self.up}\n")
        os.chmod(self.svc, 0o755)
        open(self.up, "w").close()

    def test_a_slow_restart_is_never_cut_off(self):
        from intentqos.vitals import run_script
        t = time.monotonic()
        self.assertTrue(run_script([self.svc, "restart"], 0.1))
        self.assertLess(time.monotonic() - t, 0.5, "the engine goes on in the meantime")
        self.assertFalse(os.path.exists(self.up), "this is the moment between stop and start")
        time.sleep(0.9)
        self.assertTrue(os.path.exists(self.up), "the script has finished by itself")

    def test_a_script_that_hangs_does_not_count_for_ever(self):
        from intentqos.vitals import at_work, run_script
        run_script(["sleep", "0.5"], 0.01)
        self.assertEqual((at_work(), at_work(limit=0.0)), (True, False))
        time.sleep(0.6)
        self.assertFalse(at_work())

    def test_a_script_that_fails_or_is_missing_is_not_a_success(self):
        from intentqos.vitals import run_script
        self.assertFalse(run_script(["/bin/sh", "-c", "exit 3"], 5))
        self.assertFalse(run_script(["/no/such/script"], 5))

    def test_every_repair_that_uses_one_leaves_it_alone(self):
        ran = []
        h = Hands(wan="eth0", backup=lambda: "usb0", run=lambda cmd, timeout=3: DUMP if cmd[0] == "ubus" else self.fail(f"{cmd} can be cut off"),
                  script=lambda cmd, wait=15: ran.append(" ".join(cmd)) or True)
        h.service = "dnsmasq"
        for step in ("restart_dns", "renew_wan", "restart_port", "restart_backup", "start_wifi", "start_service", "set_clock"):
            self.assertTrue(h.do(step), step)
        self.assertEqual(len(ran), 7)
        self.assertIn("/etc/init.d/dnsmasq start", ran, "what has stopped is started, not stopped once more")

    def test_the_port_comes_back_whatever_happens_to_the_engine(self):
        ran = []
        Hands(wan="eth0", run=lambda cmd, timeout=3: DUMP, script=lambda cmd, wait=15: ran.append(cmd) or True).do("restart_port")
        self.assertEqual(len(ran), 1, "down and up are one script")
        self.assertLess(ran[0][-1].index("eth0 down"), ran[0][-1].index("eth0 up"))


class NameLookupsAndTheirService(unittest.TestCase):
    """Lookups that fail because the service has stopped, or is still starting, are one fault with one repair. On a loaded
    router the healer restarted the service 43 s after it had started it, in the middle of its start."""

    def setUp(self):
        class Readings:
            packets_fill_a_core, dns_fails = False, 0

            def read(self, wifi=True):
                self.dns_fails += 1
                return [{"key": "dns", "state": "bad", "value": "no answer"}]
        line = SimpleNamespace(by_router=False, cap=None)
        self.runs = True
        c = self.c = Care.__new__(Care)
        c.eng = SimpleNamespace(shaping_ok=lambda: True, backend=None, failover=SimpleNamespace(status=dict),
                                estimator=SimpleNamespace(down=line, up=line, enabled=True, last_sample_t=time.monotonic(), on_backup=False))
        c.vitals, c.openwrt, c.hands, c.runs, c.wanted = Readings(), True, SimpleNamespace(service=""), lambda name: self.runs, lambda name: True

    def test_while_the_service_is_down_that_is_the_fault(self):
        self.runs = False
        f = [self.c.facts() for _ in range(5)][-1]
        self.assertEqual((f["service_down"], f["dns_ok"]), ("dnsmasq", True))

    def test_a_service_that_somebody_switched_off_stays_off(self):
        """Some people let another program answer names (AdGuard Home, Pi-hole)."""
        self.runs, self.c.wanted = False, lambda name: False
        self.assertIsNone(self.c.facts()["service_down"])

    def test_a_service_that_starts_gets_its_time(self):
        from intentqos.vitals import run_script
        run_script(["sleep", "0.4"], 0.01)
        self.assertTrue(all(self.c.facts()["dns_ok"] for _ in range(5)), "its start script is still at work")
        time.sleep(0.5)
        self.assertEqual([self.c.facts()["dns_ok"] for _ in range(3)], [True, False, False], "it runs and does not answer")


class SwitchedOn(unittest.TestCase):
    def test_a_service_is_wanted_when_the_router_starts_it_by_itself(self):
        from intentqos.care import enabled
        with tempfile.TemporaryDirectory() as d:
            for x in ("S19dnsmasq", "K10firewall", "S50uhttpd"):
                open(os.path.join(d, x), "w").close()
            self.assertEqual([enabled(x, d) for x in ("dnsmasq", "firewall", "masq")], [True, False, False])
            self.assertFalse(enabled("dnsmasq", os.path.join(d, "nothing")))


class RunningServices(unittest.TestCase):
    def test_a_program_is_started_only_to_find_the_process_once(self):
        from intentqos.care import Running
        asked, comm = [], {"/proc/812/comm": "dnsmasq"}
        r = Running(find=lambda n: asked.append(n) or ("812 813" if comm else ""), read=lambda p: comm.get(p, ""))
        self.assertTrue(all(r("dnsmasq") for _ in range(10)))
        self.assertEqual(len(asked), 1)
        comm.clear()
        self.assertFalse(r("dnsmasq"))
        self.assertFalse(r("dnsmasq"))
        self.assertEqual(len(asked), 3, "one that is gone is looked for every time")


if __name__ == "__main__":
    unittest.main()
