"""What people really type into the question box, asked of a whole engine over HTTP: the right kind of answer, about the right
thing, in the right language, and never a crash."""
import os
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "tests"), os.path.join(ROOT, "scripts")]

import ui_preview as U  # noqa: E402
from test_api_household import Server  # noqa: E402

from intentqos.insights import Diary  # noqa: E402
from intentqos.questions import EXAMPLES, Answers  # noqa: E402

ENGLISH = [
    # question, kind of answer, words that must be in it, words that must not
    ("Why was it slow?", "why", "Living-room TV|38 Mbit/s", ""),
    ("why was my call bad?", "why", "Asha's laptop|Wi-Fi", "Living-room"),
    ("Why does my video call keep freezing", "why", "Wi-Fi", "Living-room"),
    ("the internet is not working", "why", "", ""),
    ("no internet", "why", "", ""),
    ("what is wrong with the internet?", "why", "", ""),
    ("Is there a problem with my connection?", "why", "", ""),
    ("why did the internet go down", "why", "no internet connection", ""),
    ("Is my router all right?", "health", "fine", ""),
    ("is everything ok?", "health", "fine", ""),
    ("router status", "health", "fine", ""),
    ("How is my router doing", "health", "fine", ""),
    ("Who is using the internet?", "who", "Study desktop", ""),
    ("Is anybody downloading?", "who", "Study desktop", "Living-room|camera"),
    ("who is hogging the line", "who", "Study desktop", ""),
    ("what is using so much internet", "who", "Study desktop", ""),
    ("How much data did we use today?", "who", "GB", ""),
    ("how much data did Kabir use today", "who", "Kabir", "Study desktop"),
    ("How fast is my line?", "speed", "at least 90 Mbit/s", ""),
    ("am I getting the speed I pay for?", "speed", "100", ""),
    ("what's my internet speed", "speed", "90 Mbit/s", ""),
    ("Can I join a video call now?", "ready", "Yes", ""),
    ("Can I watch a film in 4K?", "ready", "", ""),
    ("can I play BGMI right now", "ready", "Yes", ""),
    ("will my online exam work", "ready", "Yes", ""),
    ("Is now a good time to upload a video", "ready", "", ""),
    ("Keep my call smooth for an hour", "boost", "Asha's laptop|1 hour", ""),
    ("Boost Asha's laptop for 45 minutes", "boost", "Asha's laptop|45 minutes", ""),
    ("make netflix on the living-room tv better for 2 hours", "boost", "Living-room TV|2 hours", "hour(s)"),
    ("give Kabir priority for 2 hours", "boost", "Kabir|2 hours", ""),
    ("games first tonight", "boost", "Games first", ""),
    ("Pause the Kids' TV for an hour", "pause", "Kids' TV|1 hour", ""),
    ("pause Kabir for 30 minutes", "pause", "Kabir|30 minutes", ""),
    ("turn off the internet for the game console until 9 pm", "pause", "Game console|21:00", ""),
    ("block the kids' tv", "pause", "Kids' TV", ""),
    ("stop the study desktop for 20 min", "pause", "Study desktop|20 minutes", ""),
    ("resume the kids' tv", "resume", "Kids' TV", ""),
    ("turn the internet back on for Kabir", "resume", "Kabir", ""),
    ("pause the internet", "unknown", "Which device", ""),                                  # for whom? never the whole home by mistake
    ("Pause the TV for an hour", "unknown", "Living-room TV|Bedroom TV|Kids' TV", "Study desktop"),
    ("boost my tv for an hour", "unknown", "Living-room TV", "Asha"),
    ("Can I watch a film on the TV", "ready", "", ""),
    ("Pause Kabir's TV for an hour", "pause", "Kids' TV", ""),
    ("what is the capital of france", "unknown", "", ""),
    ("tell me a joke", "unknown", "", ""),
    ("", "unknown", "", ""),
    ("?!", "unknown", "", ""),
]
HINDI = [
    ("इंटरनेट धीमा क्यों था?", "why", "Living-room TV", ""),
    ("नेट स्लो क्यों है", "why", "", ""),
    ("मेरी कॉल क्यों अटक रही थी?", "why", "वाई-फ़ाई", "Living-room"),
    ("net slow kyu hai", "why", "", ""),
    ("meri call kyu atak rahi thi", "why", "वाई-फ़ाई", "Living-room"),
    ("इंटरनेट नहीं चल रहा", "why", "", ""),
    ("net nahi chal raha", "why", "", ""),
    ("इंटरनेट क्यों बंद हुआ था?", "why", "इंटरनेट कनेक्शन नहीं था", "Living-room"),
    ("net kyu band hua tha", "why", "इंटरनेट कनेक्शन नहीं था", "Living-room"),
    ("internet kyun chala gaya tha", "why", "इंटरनेट कनेक्शन नहीं था", "Living-room"),
    ("क्या मेरा राउटर ठीक है?", "health", "राउटर ठीक है", ""),
    ("router theek hai kya", "health", "राउटर ठीक है", ""),
    ("sab theek hai?", "health", "राउटर ठीक है", ""),
    ("इंटरनेट कौन इस्तेमाल कर रहा है?", "who", "Study desktop", ""),
    ("kaun net use kar raha hai", "who", "Study desktop", ""),
    ("आज सबसे ज़्यादा डेटा किसने इस्तेमाल किया?", "who", "GB", ""),
    ("kaun download kar raha hai", "who", "Study desktop", "Living-room"),
    ("क्या अभी वीडियो कॉल चलेगी?", "ready", "हाँ", "room for it"),
    ("kya 4k movie chalegi", "ready", "", "room for it"),
    ("क्या मैं अभी गेम खेल सकता हूँ?", "ready", "हाँ", "room for it"),
    ("मेरी स्पीड कितनी है?", "speed", "90 Mbit/s", ""),
    ("speed kitni hai", "speed", "90 Mbit/s", ""),
    ("मेरी कॉल एक घंटे तक स्मूद रखो", "boost", "Asha's laptop|1 घंटे", ""),
    ("meri call 1 ghante smooth rakho", "boost", "Asha's laptop|1 घंटे", ""),
    ("study desktop को दो घंटे के लिए बूस्ट करो", "boost", "Study desktop|2 घंटे", ""),
    ("Kids' TV को आधे घंटे के लिए बंद करो", "pause", "Kids' TV|30 मिनट", ""),
    ("game console ek ghante ke liye band karo", "pause", "Game console|1 घंटे", ""),
    ("Kabir ka internet band karo", "pause", "Kabir", ""),
    ("Kabir ka net chalu karo", "resume", "Kabir", ""),
    ("फ्रांस की राजधानी क्या है", "unknown", "", ""),
]


class WhatPeopleType(Server):
    def setUp(self):
        super().setUp()
        U.evening(self.h)
        self.h.run(20)
        U.day_before(self.h)
        U.router_readings(self.h, self.h.dir)
        self.h.eng.usage.days[time.strftime("%Y-%m-%d")] = {U.PC: [2e8, 4.4e9], U.TV: [1e7, 2.1e9], U.TV3: [1e7, 6e8], U.CON: [1e7, 3e8], U.LAP: [5e7, 3e8]}

    def table(self, rows, lang):
        wrong = []
        for q, kind, words, never in rows:
            st, a = self.call("POST", "/api/ask", {"text": q, "from_ip": U.LAP})
            say = " ".join([a.get("text", ""), *a.get("facts", [])])
            why = [] if st == 200 and a["kind"] == kind else [f"kind {a.get('kind')}, not {kind}"]
            why += [f"no '{w}'" for w in words.split("|") if w and w.lower() not in say.lower()]
            why += [f"has '{w}'" for w in never.split("|") if w and w.lower() in say.lower()]
            if a.get("lang") != lang and any(c.isalpha() for c in q):
                why.append(f"language {a.get('lang')}")
            if why:
                wrong.append(f"{q!r}: {', '.join(why)}: {say[:150]!r}")
        self.assertEqual(wrong, [], f"{len(wrong)} of {len(rows)} wrong:\n" + "\n".join(wrong))

    def test_in_english(self):
        self.table(ENGLISH, "en")

    def test_in_hindi_and_in_hinglish(self):
        self.table(HINDI, "hi")

    def test_every_example_we_offer_is_understood(self):
        page = open(os.path.join(ROOT, "intentqos", "web", "console.html"), encoding="utf-8").read()
        app = open(os.path.join(ROOT, "controller", "web", "app.html"), encoding="utf-8").read()
        import re
        offered = [*EXAMPLES["en"], *EXAMPLES["hi"], *re.findall(r'"([^"]+)"', re.search(r"const EXAMPLES = \[(.*?)\];", page).group(1))]
        for m in re.finditer(r"\bex: \[(.*?)\]", app):
            offered += re.findall(r'"([^"]+)"', m.group(1))
        for hopeless in ("tell me a joke", "मौसम कैसा है", "pause the tv", "pause it"):              # what it offers instead
            offered += self.call("POST", "/api/ask", {"text": hopeless, "from_ip": U.LAP})[1]["examples"]
        self.assertGreater(len(offered), 30)
        for q in offered:
            if "{" not in q:
                self.assertNotEqual(self.call("POST", "/api/ask", {"text": q, "from_ip": U.LAP})[1]["kind"], "unknown", q)

    def test_trouble_of_yesterday_is_called_that(self):
        lt = time.localtime()
        ten_in_the_evening = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday - 1, 22, 0, 0, 0, 0, -1))        # at whatever hour this test runs
        back = self.h.eng.diary.rows[-1]["t"] - ten_in_the_evening
        for r in self.h.eng.diary.rows:
            r["t"] -= back
        a = self.call("POST", "/api/ask", {"text": "why was my call bad yesterday", "from_ip": U.LAP})[1]
        self.assertIn("yesterday", a["text"])

    def test_what_it_drafts_can_be_carried_out(self):
        ask = lambda q: self.call("POST", "/api/ask", {"text": q, "from_ip": U.LAP})[1]["action"]                          # noqa: E731
        a = ask("pause the kids' tv for 30 minutes")
        self.assertEqual((a["do"], a["target"], a["minutes"]), ("pause", U.TV3, 30))
        self.assertEqual(self.call("POST", a["path"], a["body"])[0], 200)
        self.h.run(3)
        self.assertTrue(next(d for d in self.h.eng.snapshot["devices"] if d["ip"] == U.TV3)["paused"])
        a = ask("resume the kids' tv")
        self.assertEqual(self.call("POST", a["path"], a["body"])[0], 200)
        a = ask("pause Kabir for an hour")
        self.assertEqual(self.call("POST", a["path"], a["body"])[1]["devices"], [U.TV3, U.CON])
        a = ask("keep my call smooth for 45 minutes")
        self.assertEqual(self.call("POST", a["path"], a["body"])[1]["intent"]["target"], U.LAP)


class WhenItWas(unittest.TestCase):
    """The words for a time, at a fixed clock: Wednesday 30 December, 10:20."""

    def setUp(self):
        self.now = time.mktime((2026, 12, 30, 10, 20, 0, 0, 0, -1))
        self.q = Answers(Diary(), {"down": 100000, "up": 20000}, lambda: {"1.1.1.1": "Laptop"}, *[None] * 5)

    def span(self, text):
        a, b, _ = self.q._when(f" {text.lower()} ", self.now)
        return tuple(time.strftime("%d %H:%M", time.localtime(x)) for x in (a, b))

    def test_parts_of_the_day(self):
        self.assertEqual(self.span("why was my call bad this morning"), ("30 06:00", "30 10:20"))
        self.assertEqual(self.span("why did netflix stop yesterday evening"), ("29 17:00", "29 23:00"))
        self.assertEqual(self.span("why was it slow yesterday afternoon"), ("29 12:00", "29 17:00"))
        self.assertEqual(self.span("why was it slow last night"), ("29 18:00", "30 01:00"))
        self.assertEqual(self.span("why was it slow yesterday"), ("29 00:00", "30 00:00"))
        self.assertEqual(self.span("कल शाम नेट धीमा क्यों था"), ("29 17:00", "29 23:00"))
        self.assertEqual(self.span("kal raat net slow kyu tha"), ("29 18:00", "30 01:00"))
        self.assertEqual(self.span("aaj subah call kyu kati"), ("30 06:00", "30 10:20"))

    def test_so_long_ago_and_at_a_time(self):
        self.assertEqual(self.span("why was it slow two hours ago"), ("30 07:50", "30 08:50"))
        self.assertEqual(self.span("why was it slow 20 minutes ago"), ("30 09:50", "30 10:20"))
        self.assertEqual(self.span("why was it slow in the last 3 hours"), ("30 07:20", "30 10:20"))
        self.assertEqual(self.span("why was my call bad at 9 am"), ("30 08:50", "30 09:50"))
        self.assertEqual(self.span("why was my call bad at 8 pm"), ("29 19:50", "29 20:50"))
        self.assertEqual(self.span("कल 8 बजे कॉल क्यों अटकी"), ("29 19:50", "29 20:50"))


if __name__ == "__main__":
    unittest.main()
