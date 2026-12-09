"""Fibre -> 4G failover behaviour of the estimator, found by the full-system emulation (systemsim/).

On the real OpenWrt image the cable moved to the 4G Bridge laptop while the Test Kit loaded the line: the probes
went silent for ~40 s (the 4G modem's 300 ms buffer full at the fibre rate) and blind mode held the fibre rate.
"""
import unittest

from intentqos.config import load as load_config
from intentqos.estimator import CapacityEstimator


def est():
    c = load_config(None)
    c["link"]["down_mbit"], c["link"]["up_mbit"] = 30, 30
    ev = []
    e = CapacityEstimator(c, lambda k, m, lvl="info": ev.append((k, m, lvl)), prober=None)
    e.enabled = True
    return e, ev


class BlindUnderLoad(unittest.TestCase):
    def test_loaded_and_blind_backs_off_to_floor(self):
        e, ev = est()
        base = e.down.base
        e.last_sample_t = 0.0
        rates = []
        for i in range(40):                      # 8 s of ticks with no probe replies, line fully used
            now = 10.0 + i * 0.2
            rd, ru = e.tick(now, e.down.rate * 0.95, e.up.rate * 0.95)
            rates.append(rd)
        self.assertTrue(e.blind)
        self.assertLess(rates[-1], 0.5 * base)
        self.assertGreaterEqual(rates[-1], 0.3 * base - 1)
        self.assertTrue(any("silent under load" in m for _k, m, _l in ev))

    def test_idle_and_blind_holds(self):
        e, _ = est()
        r0 = e.down.rate
        e.last_sample_t = 0.0
        for i in range(40):
            e.tick(10.0 + i * 0.2, 0.0, 0.0)
        self.assertEqual(e.down.state, "blind")
        self.assertAlmostEqual(e.down.rate, min(r0, e.down.base))


class PathChange(unittest.TestCase):
    def test_gateway_change_resets_baselines_and_rates(self):
        e, ev = est()
        e.baseline[("1.1.1.1", "down")] = 5.0
        e.path_changed(100.0, "gateway 192.168.29.1 -> 10.42.0.1")
        self.assertEqual(e.baseline, {})
        self.assertAlmostEqual(e.down.rate, max(e.down.min, 0.3 * e.down.base))
        self.assertEqual(e.up.state, "path-change")
        self.assertTrue(any("WAN path changed" in m for _k, m, _l in ev))

    def test_daemon_watch_calls_estimator_once_per_change(self):
        from intentqos.daemon import Engine
        calls = []

        class Fake:
            wan = "eth1"
            estimator = type("E", (), {"path_changed": lambda self, now, why: calls.append(why)})()
        f = Fake()
        gws = iter(["192.168.29.1", "192.168.29.1", "10.42.0.1", "10.42.0.1", "192.168.29.1"])
        f._wan_gateway = lambda: next(gws)
        f._watch_watchdog = lambda now: None
        for i in range(5):
            Engine._watch_wan(f, 10.0 + 2 * i)
        self.assertEqual(calls, ["gateway 192.168.29.1 -> 10.42.0.1", "gateway 10.42.0.1 -> 192.168.29.1"])


if __name__ == "__main__":
    unittest.main()


class WatchdogTrip(unittest.TestCase):
    def test_safe_plan_never_raises_the_last_applied_rate(self):
        from intentqos.enforce import safe_plan
        c = load_config(None)
        c["link"]["down_mbit"], c["link"]["up_mbit"] = 30, 30
        full = safe_plan(c)
        capped = safe_plan(c, {"down": 8100, "up": 6600})
        self.assertAlmostEqual(full["down"]["rate"], 30000 * c["policy"]["safe_fraction"])
        self.assertEqual((capped["down"]["rate"], capped["up"]["rate"]), (8100.0, 6600.0))
        self.assertEqual(safe_plan(c, {"down": 90000})["down"]["rate"], full["down"]["rate"])

    def test_engine_reapplies_after_a_trip(self):
        import json
        import os
        import tempfile
        from intentqos.daemon import Engine
        d = tempfile.mkdtemp()
        wd = os.path.join(d, "watchdog.json")
        calls, events = [], []

        class Marker:
            current = {("a",): 1}

            def sync(self, desired):
                calls.append(("sync", dict(desired)))
                return len(desired)

        class Enf:
            applied = {"down": {"rate": 8100}, "up": {"rate": 6600}}

            def setup(self, plan):
                calls.append(("setup", plan["down"]["rate"]))

        class Fake:
            wd_path = wd
            bypass_until = None
            enforcer = Enf()
            marker = Marker()
            flow_tin = {("f1",): 2, ("f2",): 3}

            def emit(self, *a):
                events.append(a)
        f = Fake()
        json.dump({"trips": 0}, open(wd, "w"))
        Engine._watch_watchdog(f, 1.0)            # first look: remember, do nothing
        self.assertEqual(calls, [])
        json.dump({"trips": 1}, open(wd, "w"))
        Engine._watch_watchdog(f, 2.0)
        self.assertEqual(calls[0], ("setup", 8100))
        self.assertEqual(calls[1][0], "sync")
        self.assertTrue(any("watchdog had stepped in" in str(e) for e in events))


class IdentityAcrossReboot(unittest.TestCase):
    def test_records_survive_a_restart(self):
        import json
        import os
        import tempfile
        from intentqos.identity import Identity
        d = tempfile.mkdtemp()
        hook, cache = os.path.join(d, "dhcp.jsonl"), os.path.join(d, "identity.json")
        with open(hook, "w") as f:
            f.write(json.dumps({"ip": "192.168.8.172", "mac": "00:d9:d1:10:00:08", "hostname": "PS5-7781"}) + "\n")
        cfg = {"identity": {"dhcp_hook_path": hook, "leases_path": os.path.join(d, "none")}}
        a = Identity(cfg, cache)
        self.assertEqual(a.refresh()["192.168.8.172"]["type"], "console")
        self.assertTrue(os.path.exists(cache))
        os.remove(hook)                                   # the router restarted: /tmp is empty
        b = Identity(cfg, cache).refresh()
        self.assertEqual(b["192.168.8.172"]["type"], "console")
        self.assertIn("remembered", b["192.168.8.172"]["why"])

    def test_new_devices_seen_after_the_hook_rotates_its_file(self):
        # The DHCP hook keeps its file small with `tail -n 500 > tmp && mv tmp file`: the file is replaced and
        # can be shorter than what the engine had already read. Devices that joined after that must still appear.
        import json
        import os
        import tempfile
        from intentqos.identity import Identity
        d = tempfile.mkdtemp()
        hook = os.path.join(d, "dhcp.jsonl")
        cfg = {"identity": {"dhcp_hook_path": hook, "leases_path": os.path.join(d, "none")}}
        line = lambda i, h: json.dumps({"ip": f"192.168.8.{i}", "mac": f"00:11:22:33:44:{i:02x}", "hostname": h}) + "\n"
        with open(hook, "w") as f:
            for i in range(10, 60):
                f.write(line(i, f"laptop-{i}"))
        ident = Identity(cfg)
        self.assertIn("192.168.8.59", ident.refresh())
        with open(hook + ".tmp", "w") as f:                 # rotation: a shorter file under the same name
            f.write(line(200, "PS5-7781"))
        os.replace(hook + ".tmp", hook)
        self.assertEqual(ident.refresh()["192.168.8.200"]["type"], "console")
        with open(hook, "a") as f:                           # a half-written line is not consumed early
            f.write(line(201, "iPhone")[:-10])
        self.assertNotIn("192.168.8.201", ident.refresh())
        with open(hook, "a") as f:
            f.write(line(201, "iPhone")[-10:])
        self.assertIn("192.168.8.201", ident.refresh())


class BackupStart(unittest.TestCase):
    """A failover from a fast plan (40 Mbit/s up) to a phone's 4G: the bench video showed the 4G delay near 2 s
    after the switch. The new line was shaped at the fibre's rate until the gateway watcher reset the estimator a
    second later, at 30 % of the plan (12 Mbit/s, above many phones' 4G upload), and the blind back-off could not
    go below that either."""

    def test_start_kbit_lowers_the_restart_and_never_raises_it(self):
        e, _ = est()
        e.path_changed(1.0, "failover", start_kbit={"down": 6000, "up": 2000}, backup=True)
        self.assertEqual((e.down.rate, e.up.rate), (6000.0, 2000.0))
        self.assertTrue(e.on_backup)
        e.path_changed(2.0, "failover", start_kbit={"down": 90000, "up": 90000}, backup=True)
        self.assertAlmostEqual(e.down.rate, max(e.down.min, 0.3 * e.down.base))
        e.path_changed(3.0, "back on the fibre", backup=False)
        self.assertFalse(e.on_backup)

    def test_blind_backoff_on_the_backup_goes_below_the_plan_share(self):
        c = load_config(None)
        c["link"]["down_mbit"], c["link"]["up_mbit"] = 8, 40
        e = CapacityEstimator(c, lambda *a: None, prober=None)
        e.enabled = True
        e.path_changed(0.0, "failover", backup=True)          # no start: 30 % of 36 Mbit/s = 10.8
        e.last_sample_t = 0.0
        for i in range(60):                                    # 12 s silent and loaded
            e.tick(5.0 + i * 0.2, e.down.rate, e.up.rate)
        self.assertLess(e.up.rate, 0.3 * e.up.base * 0.5)
        self.assertGreaterEqual(e.up.rate, e.up.min)

    def test_engine_switch_starts_the_phone_line_safe_and_remembers_it(self):
        from intentqos.daemon import Engine
        c = load_config(None)
        c["link"]["down_mbit"], c["link"]["up_mbit"] = 8, 40
        e = CapacityEstimator(c, lambda *a: None, prober=None)
        e.enabled = True
        switched = []

        class Fo:
            backup = {"dev": "usb0", "gw": "192.168.42.129"}
            act = "usb0"

            def tick(self, now):
                pass

            def active_dev(self):
                return self.act

        class Enf:
            applied = {d: {"rate": r, "guarantee": {0: 0.1 * r, 1: 0.9 * r}} for d, r in (("down", 7200.0),
                                                                                         ("up", 36000.0))}

            def switch_up(self, dev, shaping=True, plan=None):
                switched.append((dev, plan))
                self.applied = plan

        class Fake:
            cfg, estimator, failover, enforcer = c, e, Fo(), Enf()
            wan = wan_primary = "eth1"
            bypass_until = None
            _rescaled = Engine._rescaled

            def _wan_gateway(self):
                return "192.168.42.129" if self.wan == "usb0" else "192.168.137.1"

            def emit(self, *a):
                pass

        f = Fake()
        Engine._watch_failover(f, 10.0)
        dev, plan = switched[-1]
        self.assertEqual(dev, "usb0")
        # up: the phone-safe 2 Mbit/s; down: the plan share (30 % of 7.2) is already below the phone default
        self.assertEqual((plan["down"]["rate"], plan["up"]["rate"]), (2160.0, 2000.0))
        self.assertAlmostEqual(plan["up"]["guarantee"][1], 0.9 * 2000)      # each class keeps its share
        self.assertEqual(f._wan_gw, "192.168.42.129")                       # the gateway watcher stays quiet
        self.assertTrue(e.on_backup)
        e.up.rate, e.up.bloat_rate = 5000.0, None                           # what the 4G line carried
        f.failover.act = "eth1"
        Engine._watch_failover(f, 40.0)
        self.assertFalse(e.on_backup)
        self.assertEqual(f.backup_learned["up"], 5000.0)
        f.failover.act = "usb0"
        Engine._watch_failover(f, 80.0)
        self.assertAlmostEqual(switched[-1][1]["up"]["rate"], 4000.0)       # 0.8 x what it learned last time
