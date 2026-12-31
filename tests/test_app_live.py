"""The household's phone app, end to end: app -> operator's controller -> the router's agent (with its allow-list) -> a real engine."""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]

from engine_harness import Home  # noqa: E402

from controller import security as S  # noqa: E402
from controller import server as SV  # noqa: E402
from controller.core import Controller  # noqa: E402
from intentqos import httpd  # noqa: E402
from intentqos.agent import Agent  # noqa: E402
from intentqos.api import make_handler  # noqa: E402

LAP, PHONE = "192.168.50.10", "192.168.50.15"


class AppLive(unittest.TestCase):
    def setUp(self):
        self.h = Home().__enter__()
        self.api = httpd.Server(("127.0.0.1", 0), make_handler(self.h.eng))
        self.tmp = tempfile.TemporaryDirectory()
        self.ctl = Controller(dict(SV.DEFAULTS, data_dir=self.tmp.name, demo_otp=True))
        db = self.ctl.db
        db.x("INSERT INTO plans (code, name, down_mbit, up_mbit, boost_minutes, price_inr) VALUES ('H','Home',100,20,480,699)")
        sid = db.x("INSERT INTO subscribers (account, name, phone, plan_id, region, pop, olt, area, created) VALUES ('A1','Asha Rao','9800000001',1,'R','P','O','X',0)")
        db.x("INSERT INTO gateways (serial, claim_hash, subscriber_id, device_id, online) VALUES ('S1',?,?,'d1',1)", (S.h("C"), sid))
        self.srv = httpd.Server(("127.0.0.1", 0), SV.make_handler(self.ctl))
        for s in (self.api, self.srv):
            threading.Thread(target=s.serve_forever, daemon=True).start()
        a = Agent(dict(self.h.cfg, agent=dict(self.h.cfg["agent"], state_path=os.path.join(self.tmp.name, "agent.json"), engine_api=f"http://127.0.0.1:{self.api.server_address[1]}")))
        self.ctl.relay = lambda gw, m, p, b=None, by="", timeout=12.0: a._relay({"method": m, "path": p, "body": b})
        self.cookie = ""
        for ip, name in ((LAP, "Work laptop"), (PHONE, "Phone")):
            self.h.eng.devreg.set(ip, name, "laptop" if ip == LAP else "phone", "Asha")
        self.h.video_call(LAP)
        self.h.run(10)
        code = self.call("POST", "/v1/app/otp", {"phone": "9800000001"})[1]["demo_code"]
        self.assertEqual(self.call("POST", "/v1/app/login", {"phone": "9800000001", "code": code})[0], 200)

    def tearDown(self):
        for s in (self.api, self.srv):
            s.shutdown()
            s.server_close()
        self.h.__exit__()
        self.tmp.cleanup()

    def call(self, method, path, body=None):
        r = urllib.request.Request(f"http://127.0.0.1:{self.srv.server_address[1]}{path}", method=method, data=json.dumps(body).encode() if body is not None else None,
                                   headers={"Content-Type": "application/json", "Cookie": self.cookie})
        try:
            with urllib.request.urlopen(r, timeout=8) as x:
                self.cookie = (x.headers.get("Set-Cookie") or self.cookie).split(";")[0]
                return x.status, json.load(x)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    def test_what_the_app_shows(self):
        s, r = self.call("GET", "/v1/app/live/ready")
        self.assertEqual((s, len(r["answers"])), (200, 9))
        s, r = self.call("GET", "/v1/app/live/ready?device=" + LAP)
        self.assertEqual(r["name"], "Work laptop")
        self.assertIn("strip", self.call("GET", "/v1/app/live/insights")[1])
        self.assertEqual(self.call("GET", "/v1/app/live/people")[1]["people"][0]["name"], "Asha")
        self.assertIn("state", self.call("GET", "/v1/app/live/health")[1])
        self.assertIn("calls-first", [m["id"] for m in self.call("GET", "/v1/app/live/modes")[1]])

    def test_questions_and_requests(self):
        s, r = self.call("POST", "/v1/app/live/api/ask", {"text": "why was my call bad?"})
        self.assertEqual((s, r["kind"]), (200, "why"), r)
        s, r = self.call("POST", "/v1/app/live/api/ask", {"text": "keep my laptop call smooth for 45 minutes"})
        self.assertEqual((r["kind"], r["action"]["request"]["target"]), ("boost", LAP), r)
        s, r = self.call("POST", "/v1/app/live/api/intents", r["action"]["request"])
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["intent"]["requester"], "asha")
        s, r = self.call("POST", f"/v1/app/live/api/intents/{r['intent']['id']}/extend", {"minutes": 30})
        self.assertTrue(r["ok"], r)

    def test_people_modes_and_guard(self):
        s, r = self.call("POST", "/v1/app/live/api/people/Asha/pause", {"minutes": 30})
        self.assertEqual((s, sorted(r["devices"])), (200, [LAP, PHONE]))
        self.assertEqual(self.call("POST", "/v1/app/live/api/people/Asha/resume", {})[0], 200)
        self.assertTrue(self.call("POST", "/v1/app/live/api/modes/calls-first/activate", {"until": "tonight"})[1]["ok"])
        self.assertTrue(self.call("POST", "/v1/app/live/api/guard", {"enabled": True})[1]["enabled"])
        self.assertTrue(self.call("GET", "/v1/app/live/guard")[1]["enabled"])

    def test_the_wifi_password_is_changed_at_home_only(self):
        for p in ("wifi/settings", "wifi/confirm", "safe", "rollback"):
            self.assertGreaterEqual(self.call("POST", "/v1/app/live/api/" + p, {"password": "12345678"})[0], 400, p)


if __name__ == "__main__":
    unittest.main()
