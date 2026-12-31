"""What the operator takes out of the controller: did a rollout help, and measured line speeds for a shaper at the edge."""
import os
import random
import re
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from controller import security as S  # noqa: E402
from controller.core import Controller, jdump  # noqa: E402


class Fleet(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ctl = Controller({"data_dir": self.tmp.name, "telemetry_interval_s": 15, "brand": {}, "retention": {}})
        self.db = self.ctl.db
        self.db.x("INSERT INTO plans (code, name, down_mbit, up_mbit, boost_minutes) VALUES ('P100','Home 100',100,20,480)")

    def tearDown(self):
        self.tmp.cleanup()

    def homes(self, n):
        for i in range(n):
            sid = self.db.x("INSERT INTO subscribers (account, name, phone, plan_id, region, pop, olt) VALUES (?,?,?,1,'R','P','OLT-A')", (f"ACC{i}", f"Sub {i}", f"9800{i:06d}"))
            self.db.x("INSERT INTO gateways (serial, claim_hash, subscriber_id, device_id) VALUES (?,?,?,?)", (f"S{i}", S.h(f"C{i}"), sid, f"d{i}"))
        return [g["id"] for g in self.db.q("SELECT id FROM gateways ORDER BY id")]

    def test_the_report_on_a_rollout(self):
        gws, rnd = self.homes(90), random.Random(3)
        self.db.x("INSERT INTO profiles (name, version, settings, created) VALUES ('new',1,'{}',0)")
        rid = self.ctl.create_rollout("profile", "1", "new settings", [{"pct": 30, "min_minutes": 10}], "op")
        start = time.time() - 5 * 86400
        self.db.x("UPDATE rollout_members SET status='ok', assigned=?", (start,))
        on = {m["gw"] for m in self.db.q("SELECT gw FROM rollout_members")}
        self.assertTrue(15 <= len(on) <= 45)
        rows = []
        for g in gws:
            base = rnd.uniform(15, 45)
            for h in range(-120, 119):
                t = start + h * 3600
                v = base + rnd.gauss(0, 4) - (12 if g in on and h >= 0 else 0)
                rows += [(g, t + k * 1200, "B", max(0, v), 1, 1, 1, 0, 9e4, 2e4, 1e5, 10) for k in range(3)]
        self.db.many("INSERT OR REPLACE INTO rollup5 VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        r = self.ctl.impact(rid)
        self.assertEqual(r["verdict"], "better", r)
        self.assertAlmostEqual(r["measures"]["delay_ms"]["effect"], -12, delta=2.0)
        self.assertIn("homes most like them", r["text"])

    def test_the_history_never_fills_the_disk(self):
        """240 homes report four times a minute, 1.7 kB each: two days of that would be 5 GB, on a laptop that runs the demo. The oldest
        go first, whatever their age, and so do the shares of the private statistics."""
        self.ctl.cfg["retention"] = {"raw_rows": 1000, "agg_rows": 600}
        t = time.time()
        self.db.many("INSERT INTO telemetry VALUES (?,?,?)", [(1, t - 1500 + i, "{}") for i in range(1500)])
        self.db.many("INSERT INTO agg_shares (role, task, report, gw, scope, t, share) VALUES (?,?,?,?,?,?,?)",
                     [(role, "x", str(i), 1, "OLT-A", t - 500 + i, "[]") for i in range(500) for role in ("leader", "helper")])
        self.ctl.retention()
        self.assertEqual(self.db.val("SELECT COUNT(*) FROM telemetry"), 1000)
        self.assertAlmostEqual(self.db.val("SELECT MIN(t) FROM telemetry"), t - 1000, delta=1.0)
        self.assertEqual(self.db.val("SELECT COUNT(*) FROM agg_shares"), 600)
        self.assertEqual(self.db.val("SELECT COUNT(DISTINCT report) FROM agg_shares"), 300, "in pairs")

    def test_a_router_that_needs_a_person_is_an_alert_until_it_does_not(self):
        g = self.db.one("SELECT * FROM gateways WHERE id=?", (self.homes(1)[0],))
        rec = lambda **h: {"t": time.time(), "grade": "A", "plan": {"d": 1e5}, "health": {"state": "ok", "attention": [], "repairs": 0, "advice": [], **h}}       # noqa: E731
        bad = rec(state="bad", advice=["the cable to the internet port is out: plug it in"])
        for r in (rec(), bad, bad):
            self.ctl.evaluate(g, r)
        a = self.db.q("SELECT rule, detail, severity FROM alerts WHERE status='open'")
        self.assertEqual([x["rule"] for x in a], ["router_health"])
        self.assertIn("plug it in", a[0]["detail"])
        for _ in range(5):
            self.ctl.evaluate(g, rec())
        self.assertFalse(self.db.q("SELECT 1 FROM alerts WHERE status='open'"))

    def test_the_first_answer_to_support_uses_what_the_router_found_out(self):
        g = self.homes(1)[0]
        self.db.x("UPDATE gateways SET online=1, last_seen=?", (time.time(),))
        put = lambda **r: self.db.x("INSERT OR REPLACE INTO latest (gw, t, rec) VALUES (?,?,?)", (g, time.time(), jdump({"grade": "A", "p95_add_d": 5, "rate_d": 9e4, "plan": {"d": 1e5, "u": 2e4}, **r})))  # noqa: E731
        put(health={"state": "bad", "advice": ["the router is too hot: Give it air."], "attention": [], "repairs": 1})
        d = self.ctl.diagnose(g)
        self.assertEqual(d["where"], "router-care")
        self.assertIn("too hot", d["verdict"])
        self.assertIn("Give it air", d["actions"][0])
        put(line={"d": 62000, "u": 20000})
        self.assertTrue(any("62 of 100" in x for x in self.ctl.diagnose(g)["evidence"]), self.ctl.diagnose(g))
        self.assertNotIn("router-care", self.ctl.diagnose(g)["where"])

    def test_a_rollout_to_everybody_leaves_nobody_to_compare_with(self):
        self.homes(20)
        self.db.x("INSERT INTO profiles (name, version, settings, created) VALUES ('new',1,'{}',0)")
        rid = self.ctl.create_rollout("profile", "1", "all", [{"pct": 100}], "op")
        self.db.x("UPDATE rollout_members SET status='ok'")
        r = self.ctl.impact(rid)
        self.assertEqual(r["verdict"], "too early")

    def test_measured_line_speeds_for_libreqos(self):
        gws = self.homes(4)
        now = time.time()
        for g, line, t in zip(gws, ({"d": 62000, "u": 14000}, {"d": 99000, "u": 20000}, {}, {"d": 30000, "u": 9000}), (now, now, now, now - 3 * 86400)):
            self.db.x("INSERT INTO latest (gw, t, rec) VALUES (?,?,?)", (g, t, jdump({"line": line, "plan": {"d": 100000, "u": 20000}})))
        self.db.x("UPDATE subscribers SET account='ACC\"0; reboot' WHERE account='ACC0'")
        text = self.ctl.libreqos()
        lines = [x for x in text.splitlines() if x and not x.startswith("#")]
        self.assertEqual(len(lines), 1, text)                                   # one line is slower than its plan, measured lately
        self.assertIn("--max-download-bandwidth 62 --max-upload-bandwidth 14", lines[0])
        self.assertTrue(re.search(r"--circuit-id 'ACC\"0; reboot' ", lines[0]), lines[0])       # nothing in an account number runs


class SimulatedHomes(unittest.TestCase):
    def test_they_send_what_a_router_sends_and_take_software_updates(self):
        from controller.simfleet import Fleet as Sim, Home
        h = Home({"serial": "S1", "claim": "C", "down": 100, "up": 20, "household": "streamer", "olt": "O", "line_fault": True}, random.Random(1))
        sim = Sim.__new__(Sim)
        sim.scen, sim.lock = [], __import__("threading").Lock()
        rec = Sim.record(sim, h, 1_800_000_000.0)
        self.assertIn("stream", rec["tin_d"])
        self.assertLess(rec["line"]["d"], 60_000)                       # a line fault shows as a slower line than the plan
        r = Sim.execute(sim, h, {"kind": "install_software", "args": {"envelope": {"body": {"version": "9.9.9"}}}})
        self.assertTrue(r["ok"])
        rec = Sim.record(sim, h, 1_800_000_015.0)
        self.assertEqual((rec["versions"]["engine"], rec["software"]["result"]), ("9.9.9", "installed"))
        Sim.execute(sim, h, {"kind": "rollback_software", "args": {}})
        self.assertNotEqual(Sim.record(sim, h, 1_800_000_030.0)["versions"]["engine"], "9.9.9")
        self.assertTrue(Sim.execute(sim, h, {"kind": "reboot", "args": {"body": {"do": "reboot"}}})["ok"])
        self.assertEqual(Sim.execute(sim, h, {"kind": "restart", "args": {"body": {"do": "restart", "service": "dns"}}})["restarted"], "dns")
        self.assertTrue(Sim.execute(sim, h, {"kind": "logs", "args": {"lines": 20}})["lines"])
        self.assertEqual(rec["health"]["state"], "ok")
        h.s["sick"] = "the router is too hot: Give it air."
        self.assertEqual(Sim.record(sim, h, 1_800_000_045.0)["health"]["advice"], [h.s["sick"]])


if __name__ == "__main__":
    unittest.main()
