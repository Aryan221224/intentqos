"""The public demo (showcase/iq-sim.js) stands in for the router in the browser: it must understand the same questions as the
router does, and what is done on one page must show on all of them. Needs node; skipped without it."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tests"), os.path.join(ROOT, "scripts")]

import build_showcase as B  # noqa: E402
from test_questions import ENGLISH, HINDI  # noqa: E402

LAP, TV3, CON = "192.168.50.10", "192.168.50.14", "192.168.50.15"
PAGE = """
const fs = require("fs"), store = {};
globalThis.window = globalThis; globalThis.addEventListener = () => {};
globalThis.localStorage = {getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); }, removeItem: (k) => { delete store[k]; }};
globalThis.location = {href: "http://x/router-console.html", origin: "http://x"};
globalThis.document = {currentScript: null, addEventListener() {}, createElement: () => ({})};
globalThis.top = {};
const run = (f) => (0, eval)(fs.readFileSync(f, "utf8"));
run(process.argv[2]); run(process.argv[3]);
const out = JSON.parse(fs.readFileSync(0, "utf8")).map(([i, m, p, b]) => { try { return IQ_LIVE.answer(window.IQ_REC, i, m, p, b); } catch (e) { return {status: 0, data: {crash: String(e.stack).slice(0, 400)}}; } });
process.stdout.write(JSON.stringify(out));
"""


def recorded() -> bool:
    try:
        return "asked" in json.loads(B.read("results/replay.json"))
    except (OSError, ValueError):
        return False


@unittest.skipUnless(shutil.which("node"), "needs node")
@unittest.skipUnless(recorded(), "needs a recording with its example day")
class Demo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        for name, text in (("engine.js", B.engine_js()), ("page.js", PAGE)):
            with open(os.path.join(cls.dir, name), "w", encoding="utf-8") as f:
                f.write(text)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.dir, ignore_errors=True)

    def calls(self, *rows):
        r = subprocess.run(["node", os.path.join(self.dir, "page.js"), os.path.join(self.dir, "engine.js"), os.path.join(ROOT, "showcase", "iq-sim.js")],
                           input=json.dumps(rows), capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        return json.loads(r.stdout)

    def test_it_understands_what_the_router_understands(self):
        rows, wrong = [*ENGLISH, *HINDI], []
        for (q, kind, *_), a in zip(rows, self.calls(*([50, "POST", "/api/ask", {"text": q}] for q, *_ in rows))):
            d = a["data"]
            if a["status"] != 200 or d.get("kind") != kind or not d.get("text"):
                wrong.append(f"{q!r}: {d.get('kind') or d}, not {kind}: {d.get('text', '')[:80]!r}")
        self.assertEqual(wrong, [], f"{len(wrong)} of {len(rows)} wrong:\n" + "\n".join(wrong))

    def test_what_it_drafts_can_be_carried_out(self):
        (ask, *_) = self.calls([50, "POST", "/api/ask", {"text": "pause Kabir for 30 minutes"}])
        act = ask["data"]["action"]
        done, people, state, back, again = self.calls([50, "POST", act["path"], act["body"]], [51, "GET", "/api/people", None], [51, "GET", "/api/state", None],
                                                      [52, "POST", "/api/people/Kabir/resume", {}], [53, "GET", "/api/state", None])
        self.assertEqual(done["data"]["devices"], [TV3, CON])
        self.assertTrue(next(p for p in people["data"]["people"] if p["name"] == "Kabir")["paused"])
        dev = lambda r: {d["ip"]: d for d in r["data"]["devices"]}                                                      # noqa: E731
        self.assertTrue(dev(state)[TV3]["paused"] and dev(state)[TV3]["kbps_dn"] == 0 and not dev(state)[LAP]["paused"])
        self.assertEqual(back["status"], 200)
        self.assertFalse(dev(again)[TV3]["paused"])

    def test_boosts_for_a_device_a_person_and_the_whole_home(self):
        a, s1, longer, s2, g1, g2, s3 = self.calls(
            [20, "POST", "/api/intents", {"target": LAP, "goal": "low_latency", "duration_s": 3600}], [21, "GET", "/api/state", None],
            [22, "POST", "/api/intents/none/extend", {"minutes": 30}], [23, "GET", "/api/people", None],
            [24, "POST", "/api/modes/games-first/activate", {}], [25, "POST", "/api/modes/calls-first/activate", {"until": "tonight"}], [26, "GET", "/api/state", None])
        self.assertEqual((a["status"], longer["status"], g1["status"], g2["status"], s2["status"]), (200, 409, 200, 200, 200))
        self.assertTrue(next(d for d in s1["data"]["devices"] if d["ip"] == LAP)["intent"])
        self.assertEqual([i["target"] for i in s3["data"]["intents"] if i["target"].startswith("all:")], ["all:calls"], "one at a time")

    def test_every_page_answer_is_there(self):
        paths = ["/api/state", "/api/history", "/api/modes", "/api/schedules", "/api/usage", "/api/system", "/api/model", "/api/inspect", "/api/setup-check", "/api/devices", "/api/offers",
                 "/api/ready", f"/api/ready?device={LAP}", "/api/insights?hours=24", f"/api/insights?hours=24&device={LAP}", "/api/health", "/api/guard", "/api/wifi", "/api/people"]
        for p, a in zip(paths, self.calls(*([70, "GET", p, None] for p in paths))):
            self.assertTrue(a and a["status"] == 200 and (a["data"] or p == "/api/schedules"), f"{p}: {str(a)[:200]}")

    def test_wifi_and_guard(self):
        r = self.calls([5, "POST", "/api/wifi/settings", {"ssid": "New name"}], [5, "GET", "/api/wifi", None], [5, "POST", "/api/wifi/undo", {}], [5, "GET", "/api/wifi", None],
                       [5, "POST", "/api/wifi/settings", {"password": "short"}], [5, "POST", "/api/guard", {"enabled": True}], [5, "GET", "/api/guard", None])
        self.assertEqual((r[1]["data"]["networks"][0]["ssid"], r[1]["data"]["waiting_for_confirmation"]), ("New name", True))
        self.assertEqual((r[3]["data"]["networks"][0]["ssid"], r[3]["data"]["waiting_for_confirmation"], r[4]["status"]), ("Our home", False, 400))
        self.assertTrue(r[6]["data"]["enabled"])


class Recording(unittest.TestCase):
    def test_the_recordings_experiments_are_the_committed_ones(self):
        """Results that are measured again belong into the recording too (scripts/record_replay.py --experiments)."""
        from testbed.labd import catalogue, committed
        with open(os.path.join(ROOT, "results", "replay.json")) as f:
            ex = json.load(f)["experiments"]
        summary, figures = committed()
        assert ex["catalogue"] == json.loads(json.dumps(catalogue()))
        assert ex["figures"] == figures and ex["summary"] == json.loads(json.dumps(summary))
        assert all(c["short"] and c["story"] and c["duration_s"] for c in ex["catalogue"])

    def test_the_tours_comparison_is_made_from_the_measured_medians(self):
        arm = lambda *v: {a: {"n": 5, "median": x} for a, x in zip(("noqos", "sqm", "autorate", "adaptive_ml"), v)}           # noqa: E731
        summ = {"s6_everyone": {"arms": {"noqos": 5}, "metrics": [{"path": "audio_down.owd_p99", "arms": arm(258.4, 10.49, 77.9, 11.8)},
                                                                    {"path": "torrent.goodput_mbps", "arms": arm(76.2, 38.0, 56.1, 33.0)}]},
                "s7_cloudgame": {"arms": {"noqos": 5}, "metrics": [{"path": "game_frames.late_pct", "arms": arm(97.1, 29.7, 69.5, 0.0)}]}}
        html = B.compare(summ)
        row = lambda what: [c.split("<")[0].strip() for c in next(r for r in html.split("<tr") if what in r).split("<td")[1:]]   # noqa: E731
        assert [x.split(">")[1] for x in row("worst delay of the call")] == ["258", "10", "78", "12"]
        assert [x.split(">")[1] for x in row("too late")] == ["97", "30", "70", "0"]
        assert "falls to a fifth" not in html                 # nothing measured, nothing shown
        assert "5 runs" in html and "emulated" in html
        assert B.compare({}) == ""

    def test_a_recording_names_no_folder_of_the_computer_it_was_made_on(self):
        import record_replay as R
        assert R.nameless('{"a":"/home/x/iq/models/m.iqm","b":"/api/ready","c":"/root/log"}') == '{"a":"m.iqm","b":"/api/ready","c":"log"}'
        for f in ("results/replay.json", "showcase/data/controller.json"):
            assert not re.findall(r'"/(?:home|root|tmp|Users)/[^"]*"', B.read(f)), f


if __name__ == "__main__":
    unittest.main()
