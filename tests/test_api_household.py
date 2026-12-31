"""The household's side of the API over real HTTP: people, modes, longer boosts, pausing a person, plain requests."""
import json
import os
import sys
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine_harness import Home  # noqa: E402

from intentqos import httpd  # noqa: E402
from intentqos.api import make_handler  # noqa: E402
from intentqos.nlintent import parse  # noqa: E402

LAP, TAB, TV = "192.168.50.10", "192.168.50.11", "192.168.50.13"


class Server(unittest.TestCase):
    def setUp(self):
        self.h = Home().__enter__()
        self.srv = httpd.Server(("127.0.0.1", 0), make_handler(self.h.eng))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.h.video_call(LAP)
        self.h.run(10)

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.h.__exit__()

    def call(self, method, path, body=None):
        r = urllib.request.Request(f"http://127.0.0.1:{self.srv.server_address[1]}{path}", method=method,
                                   data=json.dumps(body).encode() if body is not None else None, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(r, timeout=5) as x:
                return x.status, json.load(x)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)


class Api(Server):
    def test_the_page_learns_which_device_it_runs_on_and_what_became_of_the_last_update(self):
        self.assertIsNone(self.call("GET", "/api/ready")[1]["me"])
        self.h.eng.devreg.set("127.0.0.1", "This phone", "phone")
        r = self.call("GET", "/api/ready")[1]
        self.assertEqual((r["me"], len(r["answers"])), ("127.0.0.1", 9))
        self.assertEqual(self.call("GET", "/api/health")[1]["update"], {})
        with open(os.path.join(self.h.dir, "update.json"), "w") as f:
            json.dump({"version": "9.9", "result": "taken back", "why": "it does not answer", "t": 1}, f)
        h = self.call("GET", "/api/health")[1]
        self.assertEqual((h["update"]["result"], h["version"]), ("taken back", self.h.eng.snapshot["version"]))

    def test_health_asks_the_kernel_whether_traffic_is_shaped_but_not_at_every_question(self):
        b, asked = self.h.eng.backend, []
        b.devs, real = {"down": "lo", "up": "lo"}, b.verify
        b.verify = lambda plan: asked.append(1) or real(plan)
        self.assertTrue(self.call("GET", "/api/healthz")[1]["shaping"])
        b.up_ = False                                          # another program removed it
        for _ in range(20):
            self.call("GET", "/api/healthz")
        self.assertEqual(len(asked), 1, "anybody at home may ask, so an answer is good for some seconds")
        self.h.eng._shaped = (0.0, True)
        self.assertFalse(self.call("GET", "/api/healthz")[1]["shaping"])

    def test_the_flow_marks_are_looked_at_twice_a_minute_and_the_queues_every_time(self):
        e = self.h.eng
        e.backend.devs = {"down": "lo", "up": "lo"}
        look = lambda: sum("iq_forward" in c for c, _ in self.h.nft)                                                    # noqa: E731
        n = look()
        for _ in range(5):
            self.assertTrue(e.shaping_ok())
        self.assertEqual(look() - n, 1)
        e.backend.up_ = False
        self.assertFalse(e.shaping_ok())

    def test_the_guard_can_be_switched_on_and_off(self):
        s, g = self.call("GET", "/api/guard")
        self.assertEqual((s, g["enabled"]), (200, False))
        s, g = self.call("POST", "/api/guard", {"enabled": True})
        self.assertEqual((s, g["enabled"]), (200, True), g)
        self.h.eng.care.guard.fetch = lambda url: "203.0.113.0/24"
        self.h.eng.care.guard.step()
        self.assertTrue(any("203.0.113.0/24" in i for c, i in self.h.nft))
        self.assertEqual(self.call("GET", "/api/guard")[1]["networks"], 1)
        self.assertFalse(self.call("POST", "/api/guard", {"enabled": False})[1]["enabled"])

    def test_people(self):
        for ip, t in ((LAP, "laptop"), (TAB, "tablet")):
            s, d = self.call("PUT", f"/api/devices/{ip}", {"name": f"Asha's {t}", "type": t, "person": "Asha"})
            self.assertEqual((s, d["person"]), (200, "Asha"))
        s, p = self.call("GET", "/api/people")
        self.assertEqual([(x["name"], len(x["devices"]), x["paused"]) for x in p["people"]], [("Asha", 2, False)])
        s, r = self.call("POST", "/api/intents", {"target": "Asha", "duration_s": 1800})
        self.assertEqual((s, r["intent"]["target"]), (200, "person:Asha"), r)
        s, r = self.call("POST", f"/api/intents/{r['intent']['id']}/extend", {"minutes": 30})
        self.assertTrue(r["ok"], r)
        s, r = self.call("POST", "/api/people/Asha/pause", {"minutes": 30})
        self.assertEqual((s, sorted(r["devices"])), (200, [LAP, TAB]))
        self.assertTrue(self.call("GET", "/api/people")[1]["people"][0]["paused"])
        self.assertEqual(self.call("POST", "/api/people/Asha/resume", {})[0], 200)
        self.assertFalse(self.call("GET", "/api/people")[1]["people"][0]["paused"])
        self.assertEqual(self.call("POST", "/api/people/Nobody/pause", {})[0], 404)

    def test_modes_for_the_whole_home(self):
        s, modes = self.call("GET", "/api/modes")
        whole = [m for m in modes if not m["needs_device"]]
        self.assertEqual({m["target"] for m in whole}, {"all:calls", "all:games", "all:films", "all:work"})
        s, r = self.call("POST", "/api/modes/films-first/activate", {"until": "tonight"})
        self.assertEqual((s, r["intent"]["target"], r["intent"]["label"]), (200, "all:films", "Films first"), r)
        s, r = self.call("POST", "/api/modes/calls-first/activate", {"duration_s": 3600})
        self.h.run(1)
        self.assertEqual([i.target for i in self.h.eng.active_intents], ["all:calls"])


class PlainWords(unittest.TestCase):
    NAMES = {LAP: "Work laptop", TV: "Living-room TV"}

    def req(self, text):
        r = parse(text, self.NAMES, LAP, people=("Asha", "Dadi"))
        self.assertTrue(r["ok"], (text, r))
        return r["request"]

    def test_a_person_and_a_mode(self):
        self.assertEqual(self.req("boost Asha for 2 hours")["target"], "person:Asha")
        self.assertEqual(self.req("games first until tonight"), {**self.req("games first until tonight"), "target": "all:games", "until": "tonight"})
        self.assertEqual(self.req("movie night for 3 hours")["target"], "all:films")
        self.assertEqual(self.req("put all calls first for an hour")["target"], "all:calls")
        self.assertEqual(self.req("work mode till 6 pm")["target"], "all:work")
        self.assertEqual(self.req("keep my call smooth for 45 minutes")["target"], LAP, "one device, as before")


class WhatLeavesTheHome(Server):
    """What the router reports by itself, at each level of consent, from a real engine."""

    def record(self, level):
        from intentqos.agent import Agent
        e = self.h.eng
        self.call("PUT", f"/api/devices/{LAP}", {"name": "Asha's laptop", "type": "laptop", "person": "Asha"})
        self.assertEqual(self.call("POST", "/api/intents", {"target": "Asha", "duration_s": 1800, "requester": "Ravi"})[0], 200)
        e.emit("device", "Asha's laptop paused by Ravi", "info")
        e.emit("guard", "Asha's laptop tried to reach 1.10.17.9", "warn")
        e.emit("healer", "name lookups fail: restarted the name service", "warn")
        self.h.run(3)
        a = Agent(dict(self.h.cfg, agent=dict(self.h.cfg["agent"], state_path=os.path.join(self.h.dir, "agent.json"),
                                              engine_api=f"http://127.0.0.1:{self.srv.server_address[1]}")))
        a.st["level"] = level
        return a.collect()

    def test_the_basic_level_names_nobody(self):
        text = json.dumps(self.record("basic"))
        for x in ("Asha", "Ravi", LAP, "1.10.17.9"):
            self.assertNotIn(x, text)
        self.assertIn("name lookups fail", text)

    def test_the_operator_hears_how_the_router_is(self):
        c = self.h.eng.care
        c.readings = [{"key": "temperature", "label": "Temperature", "value": 96, "unit": "°C", "state": "bad", "why": "too hot"}]
        c.healer.open["too_hot"] = {"fault": "too_hot", "what": "the router is too hot", "what_to_do": "Give it air.", "since": 0}
        h = self.record("basic")["health"]
        self.assertEqual((h["state"], h["repairs"], h["advice"]), ("bad", 0, ["the router is too hot: Give it air."]))
        self.assertIn("too hot", h["attention"][0])

    def test_the_standard_level_names_the_devices(self):
        text = json.dumps(self.record("standard"))
        self.assertIn("Asha's laptop", text)
        self.assertIn("1.10.17.9", text)
if __name__ == "__main__":
    unittest.main()
