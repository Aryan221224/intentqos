"""Fibre -> 4G failover behaviour of the estimator, found by the full-system emulation (systemsim/).

On the real OpenWrt image the cable moved to the 4G Bridge laptop while the Test Kit loaded the line: the probes
went silent for ~40 s (the 4G modem's 300 ms buffer full at the fibre rate) and blind mode held the fibre rate.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine_harness import Home as EngineAtHome  # noqa: E402

from intentqos.config import load as load_config  # noqa: E402
from intentqos.estimator import CapacityEstimator  # noqa: E402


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
        e.ingest([(0.0, "r", 10.0, 5.0, 5.0)])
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


class NobodyAnswersHere(unittest.TestCase):
    """Some networks let none of our questions through, no ping, no DNS, no connection to the addresses we ask. Silence is no queue then.
    The home used to be left at 30 % of its speed for as long as it stayed on such a network, and the app said that the internet was down."""

    def run_it(self, e, a, b, load=0.95, answers=False, came=None):
        t, seen = a, []
        while t < b:
            if answers:
                e.ingest([(t - 0.01, "r", 10.0, 5.0, 5.0)])
            e.tick(t, came if came is not None else e.down.rate * load, e.up.rate * load * 0.1)
            seen.append((t, e.down.rate))
            t += 0.2
        return seen

    def test_the_home_gets_its_speed_all_the_same(self):
        e, ev = est()
        base, e.last_sample_t = e.down.base, 0.0
        seen = self.run_it(e, 10.0, 90.0)
        self.assertLess(min(r for t, r in seen if t < 25), 0.35 * base, "first it holds back: the silence may be our own queue")
        self.assertTrue(all(r >= 0.99 * base for t, r in seen if t > 25), "it was not, for downloads went on coming")
        self.assertEqual(len([m for _k, m, _l in ev if "nobody answers" in m]), 1, ev)
        self.assertTrue(e.blind)
        self.assertTrue(e.online)
        self.run_it(e, 90.0, 95.0, answers=True)
        self.assertFalse(e.blind)
        e.ingest([(95.1, "r", 10.0, 5.0, 5.0)])
        seen = self.run_it(e, 97.5, 124.0)
        self.assertLess(max(r for t, r in seen if t > 110), 0.35 * base, "whoever answered a moment ago is missed: that is a queue, or worse")
        self.assertFalse(e.online)

    def test_it_is_found_out_for_each_line_anew(self):
        e, _ = est()
        e.last_sample_t = 0.0
        self.run_it(e, 10.0, 40.0)
        self.assertGreater(e.down.rate, 0.99 * e.down.base)
        e.path_changed(40.0, "the backup line", backup=True, start_kbit={"down": 9000, "up": 3000})
        e.last_sample_t = 40.0
        seen = self.run_it(e, 43.0, 80.0)
        self.assertLess(min(r for _, r in seen), 2000)
        self.assertAlmostEqual(seen[-1][1], 8100, delta=100)

    def test_a_network_that_begins_to_drop_our_questions(self):
        """Or the cable was put into another box with the same address. Half a minute of downloads without an answer is no queue and no outage."""
        e, _ = est()
        asked = []
        e.prober = type("P", (), {"drain": lambda s: [], "arrivals": lambda s: None, "expect": lambda s, *a: None, "forget": lambda s: asked.append(1), "interval": 0.1})()
        e.ingest([(9.9, "r", 10.0, 5.0, 5.0)])
        self.run_it(e, 10.0, 35.0)
        self.assertEqual((asked, e.online), ([], False))
        self.run_it(e, 35.0, 80.0)
        self.assertEqual((asked, e.online), ([1], True), "whoever lets something else through is asked for that (iq-capture)")
        self.assertGreater(e.down.rate, 0.99 * e.down.base)
        e.ingest([(80.0, "r", 10.0, 5.0, 5.0)])
        self.run_it(e, 82.5, 200.0, came=0.0)
        self.assertEqual((asked, e.online), ([1], False), "an outage")

    def test_a_dead_line_is_dead(self):
        e, _ = est()
        e.last_sample_t = 0.0
        self.run_it(e, 10.0, 60.0, came=0.0)
        self.assertFalse(e.online, "nothing comes")
        self.run_it(e, 60.0, 70.0, came=300.0)
        self.assertTrue(e.online)
        self.run_it(e, 70.0, 400.0, came=2.0)
        self.assertTrue(e.online, "a quiet hour is no outage")


class TheHomeOnSuchANetwork(unittest.TestCase):
    def test_the_whole_engine(self):
        with EngineAtHome() as h:
            h.answers = False
            h.eng.estimator.last_sample_t = h.now
            h.download("192.168.50.11", 60)
            h.call("192.168.50.10")
            h.run(40)
            e = h.eng.estimator
            self.assertTrue(e.deaf)
            self.assertTrue(h.eng.snapshot["estimator"]["online"])
            self.assertGreater(h.eng.enforcer.applied["down"]["rate"], 80000)

    def test_the_watcher_of_the_main_line_hears_of_the_answers(self):
        with EngineAtHome() as h:
            heard, w = [], h.eng.failover
            w.tick = lambda now: heard.append(w.heard)
            h.run(2)
            self.assertAlmostEqual(heard[-1], h.now, delta=0.5)
            h.answers = False
            h.run(5)
            self.assertLess(heard[-1], h.now - 4)
            h.answers, h.eng.wan = True, "usb0"
            h.run(2)
            self.assertIsNone(heard[-1], "through the phone they say nothing about it")

    def test_the_routers_own_page_is_not_the_internet(self):
        """Somebody looks at the app while the line is dead: what the router sends him passes the shaper as well."""
        with EngineAtHome() as h:
            d = h.download("192.168.50.11", 60)
            h.run(5)
            e = h.eng.estimator
            self.assertTrue(e.online)
            h.stop(d)
            h.answers, h.own_page = False, 900.0
            h.run(90)
            self.assertFalse(e.online)
            self.assertFalse(getattr(e.prober, "forgot", 0), "no reason to think of another network")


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
            estimator = type("E", (), {"path_changed": lambda self, now, why, at, was: calls.append((why, was, at))})()
        f = Fake()
        gws = iter(["192.168.29.1", "192.168.29.1", "10.42.0.1", "10.42.0.1", "192.168.29.1"])
        f._wan_gateway = lambda: next(gws)
        f._watch_watchdog = lambda now: None
        for i in range(5):
            Engine._watch_wan(f, 10.0 + 2 * i)
        A, B = "192.168.29.1", "10.42.0.1"
        self.assertEqual(calls, [(f"gateway {A} -> {B}", A, B), (f"gateway {B} -> {A}", B, A)])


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

    def test_the_watchdog_is_not_another_program(self):
        """While its safe plan is in place of ours, the engine puts ours back at its next look; nobody "removed the shaping"."""
        import json
        import os
        import tempfile
        import threading
        import time
        from intentqos.daemon import Engine
        wd = os.path.join(tempfile.mkdtemp(), "watchdog.json")

        class Backend:
            devs = {"down": "lo", "up": "lo"}

            def verify(self, plan):
                return False

        class Fake:
            wd_path, bypass_until, lock, backend = wd, None, threading.RLock(), Backend()
            enforcer = type("Enf", (), {"applied": {"down": {"rate": 8100}}})()
            _marks, _wd_trips_seen = (time.monotonic(), True), 0
        for trips, ok in ((0, False), (1, True)):
            with open(wd, "w") as f:
                json.dump({"trips": trips}, f)
            self.assertEqual(Engine.shaping_ok(Fake()), ok)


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

    def test_back_on_the_fibre_the_home_has_its_speed_at_once(self):
        """What the fibre carried before the failover is known: no climbing from a third of the plan again."""
        e, _ = est()

        def busy(t0, n=40):
            for i in range(n):
                e.last_sample_t = t = t0 + 0.2 * i
                e.tick(t, 0.98 * e.down.rate, 0.97 * e.up.rate)
        busy(0.0)                                                    # a busy evening on the fibre
        was = (e.down.rate, e.up.rate)
        e.path_changed(10.0, "failover", start_kbit={"down": 6000, "up": 2000}, backup=True)
        self.assertFalse(e.down.fell(10.0), "a 4G line is not a fibre that lost its speed")
        busy(12.5)
        e.path_changed(60.0, "back on the fibre", backup=False)
        self.assertGreater(e.down.rate, 0.9 * was[0])
        self.assertGreater(e.up.rate, 0.9 * was[1])
        e.path_changed(70.0, "gateway A -> B", at="B", was="A")      # the cable was moved to a line never seen: carefully
        self.assertLess(e.down.rate, 0.4 * was[0])
        busy(72.5, 10)
        there = e.down.rate
        busy(74.6)
        e.path_changed(90.0, "gateway B -> A", at="A", was="B")      # and back
        self.assertGreater(e.down.rate, 0.75 * was[0])
        e.path_changed(95.0, "gateway A -> B", at="B", was="A")
        self.assertGreater(e.down.rate, 0.75 * there)
        e.path_changed(9000.0, "gateway B -> A", at="A", was="B")    # hours later nobody knows what it carries
        self.assertLess(e.down.rate, 0.4 * was[0])

    def test_a_cut_on_the_old_line_is_not_taken_back_on_the_new_one(self):
        """A line slows down; a moment after the cut everything goes over another one, while answers from the old one still arrive.
        To the engine, which begins to learn the normal delay again, they look like no delay at all: a queue that was gone at once
        and so was never ours. The old line's speed must not come back for that."""
        for backup, at in ((True, None), (None, "B")):
            e, said = est()
            for i in range(40):                                      # a download at full speed, and nothing waits
                t = 0.1 * i
                e.ingest([(t, "r", 20.0, 10.0, 10.0), (t + 0.05, "r", 20.0, 10.0, 10.0)])
                e.tick(t, 0.98 * e.down.rate, 100.0)
            for i in range(40, 50):                                  # half a second of delay: a cut
                t = 0.1 * i
                e.ingest([(t, "r", 320.0, 10.0, 310.0)])
                e.tick(t, 0.5 * e.down.rate, 100.0)
                if e.down.drain_until:
                    break
            self.assertTrue(e.down.drain_until, said)
            start = {"down": 6000, "up": 2000} if backup else None
            e.path_changed(t + 0.1, "another line", start_kbit=start, backup=backup, at=at, was="A" if at else None)
            begins = e.down.rate
            e.ingest([(t + 0.2, "r", 420.0, 10.0, 410.0)])           # asked over the old line, answered only now
            e.tick(t + 0.2, 1000.0, 100.0)
            self.assertLessEqual(e.down.rate, 1.05 * begins, said)
            self.assertIsNone(e.down.cap, "what the old line carried says nothing about this one")
            e.ingest([(t + 0.4, "r", 60.0, 30.0, 30.0)])
            self.assertEqual(e.baseline[("r", "down")], 30.0, "nor does a probe that went over it")

    def test_start_kbit_lowers_the_restart_and_never_raises_it(self):
        e, _ = est()
        e.path_changed(1.0, "failover", start_kbit={"down": 6000, "up": 2000}, backup=True)
        self.assertEqual((e.down.rate, e.up.rate), (6000.0, 2000.0))
        self.assertTrue(e.on_backup)
        e.path_changed(2.0, "failover", start_kbit={"down": 90000, "up": 90000}, backup=True)
        self.assertAlmostEqual(e.down.rate, max(e.down.min, 0.3 * e.down.base))
        e.path_changed(3.0, "back on the fibre", backup=False)
        self.assertFalse(e.on_backup)

    def test_on_the_backup_line_the_plan_of_the_fibre_says_nothing(self):
        """After half a minute without a queue an idle line went back to the speed of the plan. On the phone's 4G that was the fibre's
        plan: whoever came home first filled the phone's buffer with it."""
        e, _ = est()

        def idle(t, until):
            while t < until:
                e.last_sample_t = t
                e.tick(t, 60.0, 30.0)
                t += 1.0
        e.path_changed(10.0, "failover", start_kbit={"down": 6000, "up": 2000}, backup=True)
        idle(12.0, 900.0)
        self.assertEqual((e.down.rate, e.up.rate), (6000.0, 2000.0))
        e.down.cap, e.down.rate, e.down.last_bloat = 5000.0, 3000.0, 900.0     # a queue has shown its speed: up to there it may go
        idle(900.0, 1500.0)
        self.assertAlmostEqual(e.down.rate, e.e["settle_fraction"]["down"] * 5000.0, delta=50.0)
        e.path_changed(1500.0, "back on the fibre", backup=False)
        idle(1502.0, 1800.0)
        self.assertGreater(e.down.rate, 0.98 * e.down.base)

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

            def active_dev(self, now=None):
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
        t = 40.0

        def starts_with():
            """Back on the fibre, and over to the phone once more: the upload it begins with."""
            nonlocal t
            for act in ("eth1", "usb0"):
                f.failover.act, t = act, t + 40.0
                Engine._watch_failover(f, t)
                self.assertEqual(e.on_backup, act == "usb0")
            return switched[-1][1]["up"]["rate"]
        self.assertAlmostEqual(starts_with(), 2000.0)                       # nobody used it: nothing was learned
        e.up.rate, e.up.best = 5300.0, 5000.0                               # what the 4G line carried, with no queue
        self.assertAlmostEqual(starts_with(), 4000.0)                       # 0.8 x that
        self.assertAlmostEqual(starts_with(), 4000.0)                       # idle this time: that still stands
        e.up.rate, e.up.best = 4200.0, 4100.0                               # used a little, and no queue: no reason to begin lower
        self.assertAlmostEqual(starts_with(), 4000.0)
        e.up.rate, e.up.best, e.up.cap = 1800.0, 4000.0, 2000.0             # a queue: the 4G has become much slower
        self.assertAlmostEqual(starts_with(), 1440.0)
