"""Why was it slow? (insights.py): a diary of minutes, the cause behind the bad ones, and questions in plain words."""
import os
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from intentqos.insights import Diary, causes, strip  # noqa: E402
from intentqos.questions import Answers  # noqa: E402

PLAN = {"down": 100000, "up": 100000}
NAMES = {"192.168.1.10": "Work laptop", "192.168.1.12": "Living-room TV", "192.168.1.11": "Office PC"}
LAP, TV, PC = NAMES


def sample(**kw):
    s = {"apps": [(LAP, "video", 90)], "load": (0.4, 0.2), "line": (None, None), "delay": 2.0, "path": 18.0, "online": True, "backup": False,
         "wifi": {}, "top": [(PC, 2000)], "cpu": 20, "dns": 12, "boost": []}
    s.update(kw)
    return s


class Causes(unittest.TestCase):
    def diary(self, *parts, start=1_800_000_000):
        d, t = Diary(), start
        for minutes, kw in parts:
            for _ in range(int(minutes * 12)):
                d.add(t, sample(**kw))
                t += 5
        d.add(t + 60, sample())
        return d

    def top(self, *parts, dev=None):
        c = causes(self.diary(*parts).rows, PLAN, NAMES, dev)
        return c[0] if c else None

    def test_the_day_as_a_strip(self):
        """What the pages draw: one cell for ten minutes, with the worst experience in it and its cause."""
        t0 = 1_800_000_000
        rows = self.diary((20, {}), (5, {"online": False, "apps": []}), (5, {}), (10, {"apps": [], "top": []}), (10, {"apps": [(LAP, "video", 20)], "load": (0.99, 0.2), "delay": 90.0, "line": (100000, None)}), start=t0).rows
        s = strip(rows, PLAN, NAMES, None, t0 - 600, 6)
        self.assertEqual([c["t"] for c in s], [t0 - 600 + 600 * i for i in range(6)])
        self.assertEqual([c["state"] for c in s], ["none", "good", "good", "offline", "idle", "bad"], s)
        self.assertEqual((s[3]["cause"], s[5]["cause"], s[5]["worst"]), ("outage", "line_full", 20))

    def test_nothing_wrong_means_no_cause(self):
        self.assertIsNone(self.top((10, {})))

    def test_each_kind_of_trouble_is_told_apart(self):
        bad = {"apps": [(LAP, "video", 25)]}
        cases = {
            "line_full": {**bad, "load": (0.99, 0.3), "delay": 9.0, "top": [(PC, 80000), (TV, 9000)]},
            "provider_slow": {**bad, "load": (0.99, 0.3), "line": (30000, None), "top": [(TV, 9000)]},
            "wifi": {**bad, "wifi": {LAP: "wifi"}},
            "outage": {**bad, "online": False},
            "backup": {**bad, "backup": True, "load": (0.97, 0.9), "line": (8000, 2000)},
            "far": {**bad, "path": 190.0},
            "dns": {"apps": [(LAP, "web", 20)], "dns": None},
            "router": {**bad, "cpu": 99, "load": (0.9, 0.2)},
        }
        for want, kw in cases.items():
            c = self.top((10, {}), (6, kw))
            self.assertEqual(c["cause"], want, c)
            self.assertTrue(c["fix"]["en"] and c["fix"]["hi"] and c["what"]["en"], want)
        self.assertIn("Office PC", self.top((10, {}), (6, cases["line_full"]))["what"]["en"])

    def test_a_busy_line_that_queues_nothing_is_not_to_blame_for_a_far_server(self):
        c = self.top((10, {"load": (0.98, 0.2)}), (6, {"apps": [(LAP, "video", 25)], "load": (0.98, 0.2), "delay": 3.0, "path": 210.0}))
        self.assertEqual(c["cause"], "far", c)

    def test_a_test_window_is_named_with_the_person_who_opened_it(self):
        c = self.top((10, {}), (6, {"apps": [(LAP, "video", 25)], "load": (0.99, 0.3), "delay": 200.0, "off": "Test Kit on Asha's laptop"}))
        self.assertEqual(c["cause"], "qos_off", c)
        self.assertIn("Asha", c["what"]["en"])

    def test_a_quarter_of_a_minute_without_qos_explains_a_bad_minute(self):
        """The Test Kit switches IntentQoS off for half a minute. That falls into two minutes of the diary, and what it did to the call lasts
        a little longer: the household was told to call the provider."""
        bad = {"apps": [(LAP, "video", 25)], "load": (0.99, 0.3), "delay": 5.0, "path": 210.0}
        self.assertEqual(self.top((10, {}), (0.25, {**bad, "off": "Test Kit"}), (0.75, bad))["cause"], "qos_off")
        self.assertEqual(self.top((10, {}), (0.75, {}), (0.25, {**bad, "off": "Test Kit"}), (1, {}))or None, None, "and no bad minute, no cause")
        self.assertEqual(self.top((10, {}), (3, bad))["cause"], "far")

    def test_of_two_troubles_that_were_as_long_the_latest_comes_first(self):
        """Somebody asks because of what has just happened."""
        bad = {"apps": [(LAP, "video", 25)]}
        off, cut = {**bad, "load": (0.99, 0.3), "delay": 200.0, "off": "a test"}, {**bad, "online": False}
        self.assertEqual(self.top((10, {}), (3, off), (5, {}), (3, cut))["cause"], "outage")
        self.assertEqual(self.top((10, {}), (3, cut), (5, {}), (3, off))["cause"], "qos_off")
        self.assertEqual(self.top((10, {}), (6, off), (5, {}), (3, cut))["cause"], "qos_off", "but the longer one before the later one")

    def test_the_wifi_of_one_device_is_not_blamed_for_another(self):
        parts = ((10, {}), (6, {"apps": [(LAP, "video", 25), (TV, "streaming", 95)], "wifi": {TV: "wifi"}, "load": (0.99, 0.2)}))
        self.assertEqual(self.top(*parts, dev=LAP)["cause"], "line_full")

    def test_the_diary_keeps_a_day_and_stays_small(self):
        d = Diary(hours=2)
        for i in range(4 * 60 * 12):
            d.add(1_800_000_000 + i * 5, sample())
        self.assertLessEqual(len(d.rows), 121)


class Questions(unittest.TestCase):
    def setUp(self):
        self.now = time.mktime((2026, 12, 30, 21, 0, 0, 0, 0, -1))
        d, t = Diary(), self.now - 3 * 3600
        while t < self.now:
            bad = time.localtime(t).tm_hour == 20 and time.localtime(t).tm_min < 20
            d.add(t, sample(apps=[(LAP, "video", 20)], load=(0.99, 0.2), top=[(PC, 82000), (TV, 9000)]) if bad else sample())
            t += 5
        ready = lambda what, dev: {"title": what, "answer": "yes", "why": "there is room for it", "fix": []}                       # noqa: E731
        self.q = Answers(d, PLAN, lambda: NAMES, ready=ready, speed=lambda: {"down": 90000, "up": 88000, "line": None}, using=lambda: [(PC, 41000), (TV, 9000)],
                         health=lambda: {"state": "ok", "readings": [], "advice": [], "repairs": []}, today=lambda: [(TV, 9e9), (PC, 4e9)])

    def ask(self, text, ip=LAP):
        return self.q.ask(text, ip, self.now)

    def test_why_was_my_call_bad_at_eight(self):
        a = self.ask("why was my call bad at 8 pm?")
        self.assertEqual(a["kind"], "why")
        self.assertIn("Office PC", a["text"])
        self.assertIn("20", a["text"])

    def test_without_a_time_it_finds_the_last_bad_hour_of_the_day(self):
        self.now += 2 * 3600
        for m in range(120):
            self.q.diary.rows.append({**self.q.diary.rows[-1], "t": self.now - 7200 + 60 * m})
        a = self.ask("why was it slow?")
        self.assertIn("last hour", a["text"])
        self.assertIn("Office PC", a["text"], "the trouble at eight, two hours ago")
        self.assertIn("पिछले एक घंटे", self.ask("इंटरनेट धीमा क्यों था?")["text"])
        self.q.diary.rows[:] = [r for r in self.q.diary.rows if not any(q < 60 for q in r["apps"].values()) and r["online"]]
        self.assertIn("nothing wrong", self.ask("why was it slow?")["text"])

    def test_the_same_in_hindi_and_in_hinglish(self):
        for q in ("8 बजे मेरी कॉल क्यों अटक रही थी?", "8 baje mera internet slow kyun tha"):
            a = self.ask(q)
            self.assertEqual(a["kind"], "why", q)
            self.assertEqual(a["lang"], "hi")
            self.assertIn("Office PC", a["text"])

    def slow_evening(self, minutes, back=0.0, looks=12, **kw):
        """Three quiet hours in which every app worked; for `minutes` of them, `back` minutes ago, the line carried a fifth of the plan."""
        d, t = Diary(), self.now - 3 * 3600
        a = self.now - 60 * (minutes + back)
        while t < self.now:
            d.add(t, sample(apps=[(LAP, "video", 92), (TV, "streaming", 88)], load=(0.97, 0.2), line=(19400, None), **kw) if a <= t < a + 60 * minutes else sample())
            t += 60 / looks
        self.q.diary = d

    def test_a_slow_line_that_nobody_felt_is_told_all_the_same(self):
        """The router kept calls and films good, but "the line was fine" would be wrong, and useless in a talk with the provider."""
        self.slow_evening(6)
        a = self.ask("why was it slow?")["text"]
        self.assertRegex(a, r"19 of the 100 Mbit/s .*since 20:54", a)
        self.assertNotIn("fine: line", a)
        a = self.ask("why was my call bad?")["text"]
        self.assertRegex(a, r"No video call was bad in the last hour.* 19 of the 100 Mbit/s", a)
        a = self.ask("मेरी कॉल खराब क्यों थी?")["text"]
        self.assertRegex(a, r"कॉल खराब नहीं.*100 Mbit/s की जगह केवल 19", a)
        self.assertNotIn("ठीक थे", a)
        self.assertIn("19 of the 100", self.ask("why is it slow right now")["text"])

    def test_an_earlier_slow_line(self):
        self.slow_evening(6, back=114)
        self.assertRegex(self.ask("why was it slow at 7 pm?")["text"], r"19 of the 100 Mbit/s .*between 19:00 and 19:06")
        self.assertRegex(self.ask("why was it slow?")["text"], r"last hour.*19 of the 100 Mbit/s .*between 19:00 and 19:06")

    def test_half_a_minute_later_it_is_already_known(self):
        """On a stage nobody waits for the minute to end."""
        self.now += 30
        self.slow_evening(0.5)
        self.assertIn("19 of the 100", self.ask("why was it slow?")["text"])

    def test_the_backup_line_is_no_broken_promise(self):
        self.slow_evening(6, backup=True)
        self.assertNotIn("pay for", self.ask("why was it slow?")["text"])

    def test_a_slow_line_upstream(self):
        d, t = Diary(), self.now - 600
        while t < self.now:
            d.add(t, sample(line=(None, 21000)))
            t += 5
        self.q.diary = d
        self.assertRegex(self.ask("why was it slow?")["text"], r"[Uu]pstream.* 21 of the 100 Mbit/s")

    def test_now_everything_is_fine(self):
        self.assertIn("nothing", self.ask("why is it slow right now")["text"].lower())

    def test_other_questions(self):
        self.assertIn("Office PC", self.ask("who is using the internet?")["text"])
        self.assertIn("Living-room TV", self.ask("who used the most data today")["text"])
        self.assertIn("90", self.ask("how fast is my line")["text"])
        self.assertEqual(self.ask("can i watch a film in 4k")["kind"], "ready")
        self.assertEqual(self.ask("kya video call chalega?")["kind"], "ready")
        self.assertEqual(self.ask("is my router all right?")["kind"], "health")

    def test_a_request_becomes_a_draft_the_person_confirms(self):
        a = self.ask("keep my call smooth for 45 minutes")
        self.assertEqual(a["kind"], "boost")
        self.assertEqual(a["action"]["request"]["duration_s"], 2700)

    def test_a_request_in_hindi(self):
        a = self.ask("मेरी कॉल 1 घंटे ठीक रखो")
        self.assertEqual((a["kind"], a["action"]["request"]["duration_s"], a["action"]["request"]["target"]), ("boost", 3600, LAP), a)
        self.assertEqual(a["text"], "Work laptop को 1 घंटे के लिए प्राथमिकता दें?")
        self.assertEqual(self.ask("मेरी कॉल 45 मिनट ठीक रखो")["text"], "Work laptop को 45 मिनट के लिए प्राथमिकता दें?")

    def test_what_it_does_not_understand_it_says(self):
        a = self.ask("what is the capital of france")
        self.assertEqual(a["kind"], "unknown")
        self.assertTrue(a["examples"])


class TheDayPage(unittest.TestCase):
    def test_a_slow_line_is_on_the_page_even_when_nobody_felt_it(self):
        from tests.engine_harness import Home
        with Home() as h:
            h.run(2)
            now = time.time()
            h.eng.diary = Diary()
            for i in range(60):
                h.eng.diary.add(now - 300 + 5 * i, sample(line=(19400, None)))
            day = h.eng.explain_day()
            self.assertEqual((day["bad"], day["causes"]), ([], []))
            self.assertEqual((day["slow"]["mbit"], day["slow"]["still"]), (19.4, True), day["slow"])
            self.assertGreaterEqual(day["slow"]["minutes"], 5, "the present minute counts")


if __name__ == "__main__":
    unittest.main()
