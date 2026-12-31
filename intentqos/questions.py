"""Plain questions, answered on the router: "why was my call bad this morning?", "can I watch a film in 4K?", "who is
downloading?", "pause the kids' TV for an hour", in English, Hindi or a mix of both.

`Answers.ask()` turns the words into one of a few things the router can really answer from its own measurements (the
diary in insights.py, the trial copy of the home, its health readings) or do. It uses no language model, does not guess,
and says so when it does not understand. A request is only drafted here: `action` names the API call that carries it
out, and nothing happens before the person says yes.
"""
from __future__ import annotations

import re
import time
from urllib.parse import quote

from . import nlintent
from .insights import BAD, KINDS, causes, slow_line
from .nlintent import RESUME, flat

HI = re.compile(r"[\u0900-\u097F]|\b(kyun|kyu|kyon|kya|kaun|kitn[aei]|mer[aie]|hai|tha|thi|raha|rahi|chalega|chalegi|theek|thik|abhi|aaj|kal|baje|sabse|zyada|ho|nahi|nahin|"
                r"ghante|ghanta|rakho|karo|chalu|ka|ki|ko)\b")
WHY = re.compile(r"\bwhy\b|\bslow|\blag|\bbuffer|\bstuck|\bfreez|\bbad\b|\bdropp|\bcut out|\bproblem|\bwrong\b|\bissue|\bdisconnect|\b(not|isnt|doesnt|dont|wont) (be )?(work|load|connect|open)|"
                 r"\bno (internet|connection|net|signal)\b|\bis down\b|\bwent down\b|\bgo down\b|kyun|kyu\b|kyon|dheer|dhima|atak|ruk |ruk\b|nahin? (chal|aa)|क्यों|धीम|स्लो|अटक|रुक|लैग|नहीं (चल|आ)|दिक्कत|समस्या")
DOWN = re.compile(r"\bno (internet|connection|net)\b|\b(is|went|go) down\b|\boutage|\boffline\b|\bdisconnect|net (\w+ ){0,2}(gaya|band|cut|kat)\b|नेट (\S+ ){0,2}(गया|बंद|कट)")
PAUSE = re.compile(r"\b(pause|block|cut off|disconnect)\b|\b(turn|switch) off\b|\b(turn|switch|shut) .*\boff\b|^\s*(please )?stop\b|\b(band|rok) (kar|do|dijiye)|बंद (कर|रख)|रोक (दो|दें|दीजिए)|रोको")
WHO = re.compile(r"\bwho\b|\b(what|which|which device|which devices) (is|are|s) .*(using|taking|downloading|eating)|\bhog|\b(any(body|one|thing)|some(body|one|thing)) .*(using|downloading|streaming|uploading)|"
                 r"\bdata\b|\bgb\b|kaun|kisne|koi .*(download|chala)|कौन|किसने|किसका|सबसे ज़?्?यादा|डेटा")
DATA = re.compile(r"\bdata\b|\bgb\b|\btoday\b|\bused\b|डेटा|आज|aaj|kitna (net|internet)")
LOADS = re.compile(r"\bdownload|डाउनलोड")
FAST = re.compile(r"how fast|speed|spe+d|स्पीड|kitni tez|\bpay for\b")
OKAY = re.compile(r"(router|राउटर).*(\bok\b|okay|\bfine|all ?right|alright|healthy|working|doing|status|health|theek|thik|ठीक|सही|कैसा|kaisa)|\bhow is (my |the )?(router|internet|network)\b|"
                  r"\b(is|are) (everything|it all|all) .*(ok|okay|fine|right|good|working)|\bstatus\b|\bhealth\b|sab (theek|thik)|सब ठीक")
WILL = re.compile(r"\b(can|will|could|does) (i|we|you|my|it|the)\b|\bgood time (to|for)\b|chalega|chalegi|sakt[aie]|चलेगा|चलेगी|सकत[ािेी]|\bwill .* work")
WHAT = (("film_4k", r"4 ?k\b|uhd"), ("cloud_game", r"cloud gam|geforce|xcloud"), ("game", r"\bgame|\bgaming|bgmi|valorant|free fire|minecraft|fortnite|गेम"), ("online_class", r"class|exam|lecture|क्लास|परीक्षा"),
        ("group_call", r"group|meeting|मीटिंग"), ("video_call", r"\bcall|zoom|teams|\bmeet\b|whatsapp|कॉल|interview|इंटरव्यू"), ("film_hd", r"film|movie|netflix|hotstar|youtube|prime video|\bmatch|\bwatch|cricket|फ़?िल्म|मैच|मूवी"),
        ("upload_1gb", r"upload|send|backup|भेज"))
LABEL = (("video", r"\bcalls?\b|zoom|teams|\bmeet\b|कॉल|interview|class|meeting|मीटिंग"), ("gaming", r"\bgame|\bgaming|bgmi|गेम"), ("streaming", r"film|movie|netflix|\btv\b|match|youtube|hotstar|picture|फ़?िल्म|मूवी|टीवी"),
         ("web", r"\bpages?\b|website|\bsites?\b|brows"))
EXAMPLES = {"en": ["Why was my call bad at 8 pm?", "Can I watch a film in 4K?", "Who is using the internet?", "Is my router all right?", "Keep my call smooth for an hour", "Pause {dev} for an hour"],
            "hi": ["8 बजे मेरी कॉल क्यों अटक रही थी?", "क्या 4K फ़िल्म चलेगी?", "इंटरनेट कौन इस्तेमाल कर रहा है?", "क्या राउटर ठीक है?", "मेरी कॉल 1 घंटे ठीक रखो", "{dev} को 1 घंटे के लिए बंद करो"]}
KIND_HI = {"all:calls": "घर की सभी कॉल", "all:games": "घर के सभी गेम", "all:films": "घर की सभी फ़िल्मों", "all:work": "काम के डिवाइस"}
MANY = {"video": ("video call", "वीडियो कॉल"), "gaming": ("game", "गेम"), "streaming": ("film", "फ़िल्म"), "web": ("page", "पेज"), None: ("app", "ऐप")}
DOES = {"bulk": ("download", "डाउनलोड"), "streaming": ("film", "फ़िल्म"), "video": ("video call", "वीडियो कॉल"), "voip": ("call", "कॉल"), "gaming": ("game", "गेम")}
PARTS = ((r"\bmorning\b|subah|सुबह", 6, 12), (r"\bafternoon\b|dopahar|दोपहर", 12, 17), (r"\bevening\b|shaam|\bsham\b|शाम", 17, 23), (r"\bnight\b|\btonight\b|\braat\b|रात", 18, 25))
NUMBER = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "half an": 0.5, "a couple of": 2}


class Answers:
    def __init__(self, diary, plan: dict, names, ready, speed, using, health, today, people=dict):
        self.diary, self.plan, self.names, self.ready, self.speed, self.using, self.health, self.today = diary, plan, names, ready, speed, using, health, today
        self.people = people                                        # () -> person: their devices

    # ------------------------------------------------------------------ what it is about
    def _device(self, t: str, ip: str | None) -> str | None:
        names = self.names()
        a = nlintent.find_device(t, names, self.people())
        return a or (ip if re.search(r"\b(my|mera|meri|mere|this)\b|मेर", t) and ip in names else None)

    @staticmethod
    def _when(t: str, now: float) -> tuple[float, float, str]:
        """(from, to, words) the question is about; the last hour if it does not say."""
        lt = time.localtime(now)
        at = lambda day, h, mi=0: time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + day, h, mi, 0, 0, 0, -1))             # noqa: E731
        yesterday = bool(re.search(r"yesterday|last night|\bkal\b|कल", t))
        part = next(((a, b) for rx, a, b in PARTS if re.search(rx, t)), None)
        n = r"(\d+(?:\.\d+)?|half an|a couple of|an?|one|two|three|four|five|six)"
        m = re.search(rf"\b{n} (hour|hr|minute|min)s?\b (ago|before|earlier|pehle|पहले)", t)
        if m:
            unit = 3600 if m.group(2)[0] == "h" else 60
            c = now - (float(m.group(1)) if m.group(1)[0].isdigit() else NUMBER[m.group(1)]) * unit
            return c - (1800 if unit == 3600 else 600), min(now, c + 1800), "ago"
        m = re.search(rf"\b(?:last|past) {n} (hour|hr|minute|min)s?\b", t)
        if m:
            return now - (float(m.group(1)) if m.group(1)[0].isdigit() else NUMBER[m.group(1)]) * (3600 if m.group(2)[0] == "h" else 60), now, "last"
        m = re.search(r"(?:\bat|\baround|\bsince)?\s*\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|baje|बजे|o'?clock)", t) or re.search(r"\b(?:at|around|since) (\d{1,2})(?::(\d{2}))?()\b", t)
        if m:
            h, mi, ap = int(m.group(1)) % 24, int(m.group(2) or 0), m.group(3)
            if ap == "am" and h == 12:
                h = 0
            elif h < 12 and (ap == "pm" or part and part[0] >= 12 or ap != "am" and not part and (h + 12 <= lt.tm_hour or yesterday and 5 <= h)):
                h += 12                      # (without am or pm: the last time the clock showed it; yesterday, most likely the evening)
            a = at(-1 if yesterday else 0, h, mi)
            if a > now:
                a -= 86400
            return a - 600, min(now, a + 3000), f"{h}:{mi:02d}"
        if part:
            day = -1 if yesterday or at(0, part[0]) >= now else 0
            return at(day, part[0]), min(now, at(day, part[1])), "part"
        if yesterday:
            return at(-1, 0), at(0, 0), "yesterday"
        if re.search(r"\btoday\b|\baaj\b|आज", t):
            return at(0, 0), now, "today"
        if re.search(r"\bnow\b|abhi|अभी|\bis\b.*slow|\bkeeps?\b|\b(is|are)(nt| not)\b|\bno (internet|connection)\b|नहीं चल|nahin? chal", t):
            return now - 300, now, "now"
        return now - 3600, now, "hour"

    # ------------------------------------------------------------------ answering
    def ask(self, text: str, ip: str | None = None, now: float | None = None) -> dict:
        now = time.time() if now is None else now
        raw = str(text)[:300]
        t = " " + flat(raw) + " "
        L = 1 if HI.search(t) else 0
        out = {"lang": "hi" if L else "en", "kind": "unknown", "text": "", "facts": [], "action": None}
        why = WHY.search(t)
        asks = why and re.search(r"\bwhy\b|kyu|kyo|क्यों|^\s*(is|are|was|did|does|what)\b", t)
        if not asks and (PAUSE.search(t) or RESUME.search(t)):
            r = nlintent.parse_pause(raw, self.names(), ip, now, self.people())
            if r:
                return self._pause(out, r, L)
        dev = self._device(t, ip)
        what = next((k for k, rx in WHAT if re.search(rx, t)), None)
        if WILL.search(t) and what and not why:
            return self._ready(out, what, dev, L)
        if why:
            return self._why(out, t, dev, now, L)
        if OKAY.search(t):
            return self._health(out, L)
        if WHO.search(t):
            return self._who(out, t, dev, L)
        if FAST.search(t):
            s = self.speed()
            d, u, pd, pu = s["down"] / 1000, s["up"] / 1000, self.plan["down"] / 1000, self.plan["up"] / 1000
            # (a speed read from a queue is the line's; without one the line has kept up with all we sent)
            about = ("about", "लगभग") if s.get("line") else ("at least", "कम से कम")
            return {**out, "kind": "speed", "text": (f"Your line carries {about[0]} {d:.0f} Mbit/s down and {u:.0f} up; the plan is {pd:.0f} and {pu:.0f}.",
                                                    f"आपकी लाइन {about[1]} {d:.0f} Mbit/s डाउनलोड और {u:.0f} Mbit/s अपलोड देती है; प्लान {pd:.0f} और {pu:.0f} का है।")[L]}
        r = nlintent.parse(raw, self.names(), ip, now, self.people())
        if r["ok"]:
            q, say = r["request"], r["understood"] + "?"
            if L:
                to = q["target"]
                say = f"{KIND_HI.get(to) or (to[7:] + ' के सभी डिवाइस' if to.startswith('person:') else self.names().get(to) or 'इस डिवाइस')} को {self._long(q['duration_s'] / 60, bool(q.get('until')), L)} प्राथमिकता दें?"
            return {**out, "kind": "boost", "text": say, "action": {"do": "boost", "request": q, "path": "/api/intents", "body": q}}
        off = PAUSE.search(t) or RESUME.search(t)
        if off or re.search(r"boost|priorit|smooth", t):
            word, which = nlintent.several(raw, self.names())
            if which:                                               # "the TV" in a home with three
                return {**out, "text": ("Which one: ", "कौन सा: ")[L] + ", ".join(which) + "?",
                        "examples": [re.sub(rf"\b(the |my )?({word})\b", lambda _m, n=n: n, raw, count=1, flags=re.I) for n in which[:4]]}
            names = self._some_names(ip)
            ask = (("Pause {dev} for an hour", "{dev} को 1 घंटे के लिए बंद करो") if off else ("Boost {dev} for an hour", "{dev} को 1 घंटे के लिए बूस्ट करो"))[L]
            return {**out, "text": ("Which device, or whose? Say its name, for example:", "कौन सा डिवाइस, या किसका? उसका नाम लिखें, जैसे:")[L], "examples": [ask.format(dev=n) for n in names]}
        dev = (self._some_names(ip) or [""])[0]
        return {**out, "examples": [x.format(dev=dev) for x in EXAMPLES[out["lang"]] if dev or "{" not in x],
                "text": ("I did not understand that. You can ask, for example:", "मैं यह नहीं समझा। आप पूछ सकते हैं:")[L]}

    def _some_names(self, ip: str | None) -> list[str]:
        """Up to three devices of this home for an example: a TV or a console before others, never the one that asks."""
        named = [(0 if re.search(r"\b(tvs?|console)\b", flat(n)) else 1, n) for a, n in self.names().items() if n and a != ip]
        return [n for _, n in sorted(named)[:3]]

    @staticmethod
    def _long(minutes: float, tonight: bool, L: int) -> str:
        if L:
            return "आज रात तक" if tonight else f"{minutes / 60:g} घंटे के लिए" if minutes % 30 == 0 and minutes >= 60 else f"{minutes:.0f} मिनट के लिए"
        return "until midnight" if tonight else "for " + nlintent.long(minutes * 60)

    def _pause(self, out: dict, r: dict, L: int) -> dict:
        off = r["do"] == "pause"
        path = f"/api/people/{quote(r['target'][7:])}/{r['do']}" if r["target"].startswith("person:") else f"/api/devices/{r['target']}/{r['do']}"
        n = r["name"]
        if off:
            say = (f"Pause {n} {r['words']}?", f"{n} का इंटरनेट {self._long(r['minutes'], False, 1)} रोकें?")[L]
        else:
            say = (f"Turn the internet back on for {n}?", f"{n} का इंटरनेट फिर चालू करें?")[L]
        return {**out, "kind": r["do"], "text": say, "action": {**{k: r[k] for k in ("do", "target", "minutes")}, "path": path, "body": {"minutes": r["minutes"]} if off else {}}}

    def _ready(self, out: dict, what: str, dev: str | None, L: int) -> dict:
        r = self.ready(what, dev)
        head = {"yes": ("Yes, that will work.", "हाँ, चलेगा।"), "boost": ("Yes, with a boost.", "हाँ, बूस्ट के साथ।"),
                "reduced": ("Yes, in a lower quality.", "हाँ, पर क्वालिटी थोड़ी कम रहेगी।"), "no": ("Not right now.", "अभी नहीं।")}[r["answer"]][L]
        why, fix = (r.get("why_hi", ""), r.get("fix_hi", [])) if L else (r["why"], r["fix"])
        return {**out, "kind": "ready", "text": head + (f" {why[:1].upper() + why[1:]}{'।' if L else '.'}" if why else ""), "facts": fix, "ready": r}

    def _health(self, out: dict, L: int) -> dict:
        h = self.health()
        bad = [a.get("what_to_do_hi") if L and a.get("what_to_do_hi") else a["what_to_do"] for a in h["advice"]] or [f"{r['label']}: {r['value']} {r['unit']}".strip() + (f" ({r['why']})" if r["why"] else "")
                                                                                                                 for r in h["readings"] if r["state"] != "ok"]
        if bad:
            return {**out, "kind": "health", "facts": bad[1:4], "text": ("Your router needs attention: ", "राउटर पर ध्यान दें: ")[L] + bad[0]}
        facts, v = [], {r["key"]: r["value"] for r in h["readings"]}
        if "cpu" in v and "memory_free" in v:
            facts.append((f"Its processor is {v['cpu']} % busy and {v['memory_free']} % of its memory is free.", f"प्रोसेसर {v['cpu']} % व्यस्त है और {v['memory_free']} % मेमोरी खाली है।")[L])
        fixed = next((x for x in h.get("repairs") or [] if x["result"] == "fixed"), None)
        if fixed:
            at = time.strftime("%H:%M", time.localtime(fixed["t"]))
            facts.append((f"At {at} it found and repaired this by itself: {fixed['what']}.", f"{at} बजे इसने एक दिक्कत खुद ठीक की: {fixed.get('what_hi') or fixed['what']}।")[L])
        return {**out, "kind": "health", "facts": facts, "text": ("Your router is fine.", "राउटर ठीक है।")[L]}

    def _who(self, out: dict, t: str, dev: str | None, L: int) -> dict:
        names = self.names()
        nm = lambda a: names.get(a) or a                                                                              # noqa: E731
        who = nlintent.find_person(t, self.people())
        mine = set(self.people()[who]) if who else {dev} if dev and not re.search(r"\b(my|this)\b|mer|मेर", t) else None
        if DATA.search(t) and not re.search(r"right now|\bnow\b|अभी|abhi", t):
            us = [(d, b) for d, b in self.today() if mine is None or d in mine]
            total = sum(b for _, b in us) / 1e9
            lst = ", ".join(f"{nm(d)} ({b / 1e9:.1f} GB)" for d, b in us[:4] if b > 5e7)
            head = ((f"{who}'s devices today: {total:.1f} GB. ", f"आज {who} के डिवाइस: {total:.1f} GB। ") if who else ("Most data today: ", "आज सबसे ज़्यादा डेटा: ") if mine is None and re.search(r"\bwho\b|most|which|kisne|kaun|कौन|किसने|सबसे", t)
                    else (f"Today so far: {total:.1f} GB. ", f"आज अब तक: {total:.1f} GB। "))[L]
            return {**out, "kind": "who", "text": (head + lst + ("." if lst else "")).strip() if us else ("No data used today.", "आज कोई डेटा इस्तेमाल नहीं हुआ।")[L]}
        only = "bulk" if LOADS.search(t) else None
        us = []
        for d, k, kinds in ((*u, {})[:3] for u in self.using()):
            lb, k = (only, kinds.get(only, 0)) if only else (max(kinds, key=kinds.get) if kinds else None, k)
            if k > 300 and (mine is None or d in mine):
                us.append((k, f"{nm(d)} ({k / 1000:.0f} Mbit/s{', ' + DOES[lb][L] if lb in DOES and not only else ''})"))
        us = [x for k, x in us if k > 0.05 * max(us)[0]]
        lst = ", ".join(us[:4])
        if not us:
            return {**out, "kind": "who", "text": (("Nobody is downloading right now.", "अभी कोई डाउनलोड नहीं कर रहा।") if only else ("Nobody is using much right now.", "अभी कोई ज़्यादा इस्तेमाल नहीं कर रहा।"))[L]}
        return {**out, "kind": "who", "text": (("Downloading right now: ", "अभी डाउनलोड कर रहे हैं: ") if only else ("Using the line right now: ", "अभी लाइन इस्तेमाल कर रहे हैं: "))[L] + lst + "."}

    def _why(self, out: dict, t: str, dev: str | None, now: float, L: int) -> dict:
        """The cause of the trouble that was asked about: first of just that (this device, this kind of app), at that time;
        without a time, the last hour and then the last trouble of the day."""
        names, all_rows = self.names(), self.diary.upto_now()
        nm = lambda a: names.get(a) or a                                                                              # noqa: E731
        a, b, w = self._when(t, now)
        label = next((k for k, rx in LABEL if re.search(rx, t)), None)
        cut = bool(DOWN.search(t)) and not label
        about = lambda r, d, lb: not r["online"] if cut else not r["online"] or any(                                  # noqa: E731
            q < BAD and k != "bulk" and (d is None or x == d) and (lb is None or k == lb) for (x, k), q in r["apps"].items())
        rows = [r for r in all_rows if a <= r["t"] < b]
        if not rows and w not in ("hour", "now"):
            return {**out, "kind": "why", "text": ("I have no record of that time: I keep one day.", "उस समय का कोई रिकॉर्ड नहीं है: मैं एक दिन का रिकॉर्ड रखता हूँ।")[L]}
        asked = [(dev, label)] + ([(None, label)] if dev and label else []) + ([(dev, None)] if dev and label else [])
        rest = [(None, None)]
        c, before = [], ""

        def find(rs, tries):
            for d, lb in tries:
                hit = [r for r in rs if about(r, d, lb)]
                if hit:
                    got = causes(hit if cut else rs, self.plan, names, d, lb)
                    if got:
                        return got
            return []

        def last(tries):
            """The last trouble of the day of this kind: the hour that ends with its last minute."""
            for d, lb in tries:
                bad = [r["t"] for r in all_rows if about(r, d, lb)]
                if bad:
                    return find([r for r in all_rows if bad[-1] - 3600 < r["t"] <= bad[-1]], [(d, lb)])
            return []
        c = find(rows, asked)
        thing = MANY[label][L]
        slow = None if c or cut or find(rows, rest) else slow_line(rows, self.plan, now)
        if slow:                                                     # nobody felt it, but "the line was fine" would be wrong
            i = 0 if w == "hour" else 1 if w == "now" else 2
            fine = (((f"No {thing} was bad in the last hour.", f"No {thing} is bad right now.", f"No {thing} was bad at that time.") if label else
                     ("Everything worked in the last hour.", "Everything works right now.", "Everything worked at that time."))[i],
                    ((f"पिछले एक घंटे में कोई {thing} खराब नहीं रही।", f"अभी कोई {thing} खराब नहीं है।", f"उस समय कोई {thing} खराब नहीं रही।") if label else
                     ("पिछले एक घंटे में सब चलता रहा।", "अभी सब चल रहा है।", "उस समय सब चलता रहा।"))[i])[L]
            said = slow["what"][out["lang"]]
            rest_of_it = ((" Calls and games went first; films and downloads shared the rest.", " If it stays like this, show it to your provider."),
                          (" कॉल और गेम पहले चले, बाकी स्पीड फ़िल्मों और डाउनलोड ने बाँटी।", " ऐसा ही रहे तो यह कंपनी को दिखाएँ।"))[L]
            return {**out, "kind": "why", "text": f"{fine} {('But', 'लेकिन')[L]} {said if L else said[0].lower() + said[1:]}{rest_of_it[0]}{rest_of_it[1] if slow['still'] else ''}"}
        if not c and w in ("hour", "now"):
            c = last(asked)
            fine = (("Nothing was wrong in the last hour. Before that: ", "पिछले एक घंटे में सब ठीक था। उससे पहले: ") if w == "hour" else
                    ("Nothing is wrong right now. The last trouble: ", "अभी सब ठीक है। पिछली दिक्कत: "))[L]
            if c:
                before = fine
            elif not cut:
                c = last(rest)
                if c:
                    before = (f"No {thing} was bad in the last day. But " if label else fine, f"पिछले एक दिन में कोई {thing} खराब नहीं रही। लेकिन " if label else fine)[L]
            slow = None if c or cut else slow_line(all_rows, self.plan, now)
            if slow:
                said = slow["what"][out["lang"]]
                return {**out, "kind": "why", "text": fine + (said if L else said[0].lower() + said[1:])}
            if not c:
                said = ("The internet was never cut in the last day.", "पिछले एक दिन में इंटरनेट कभी बंद नहीं हुआ।") if cut else (
                    ("Nothing is wrong right now: line, Wi-Fi and delay are fine.", "अभी सब ठीक है: लाइन, वाई-फ़ाई और देरी ठीक हैं।") if w == "now" else
                    ("I measured nothing wrong in the last day: line, Wi-Fi and delay were fine.", "पिछले एक दिन में कुछ गड़बड़ नहीं मिली: लाइन, वाई-फ़ाई और देरी ठीक थे।"))
                return {**out, "kind": "why", "text": said[L]}
        elif not c:
            c = find(rows, rest) if not cut else []
            if c:
                before = (f"No {thing} was bad at that time. But " if label else "", f"उस समय कोई {thing} खराब नहीं रही। लेकिन " if label else "")[L]
            else:
                return {**out, "kind": "why", "text": (("The internet was not cut at that time.", "उस समय इंटरनेट बंद नहीं हुआ था।") if cut else
                                                      ("I measured nothing wrong in that time: line, Wi-Fi and delay were fine.", "उस समय कुछ गड़बड़ नहीं मिली: लाइन, वाई-फ़ाई और देरी ठीक थे।"))[L]}
        x = c[0]
        f, u = (time.strftime("%H:%M", time.localtime(y)) for y in (x["from"], x["to"] + 60))
        if time.localtime(x["from"]).tm_yday != time.localtime(now).tm_yday:
            f, u = (f, u + " yesterday") if not L else ("कल " + f, u)
        k = KINDS.get(x["app"], ("app", "ऐप"))[L]
        if x["cause"] == "outage":
            said = (f"There was no internet connection for {x['minutes']} min between {f} and {u}. {x['fix']['en']}", f"{f} से {u} के बीच {x['minutes']} मिनट इंटरनेट कनेक्शन नहीं था। {x['fix']['hi']}")[L]
        else:
            said = (f"The {k} on {nm(x['device'])} was poor for {x['minutes']} min between {f} and {u}. {x['what']['en']} {x['fix']['en']}",
                    f"{nm(x['device'])} पर {k} {f} से {u} के बीच {x['minutes']} मिनट खराब रही। {x['what']['hi']} {x['fix']['hi']}")[L]
        return {**out, "kind": "why", "text": before + (said[0].lower() + said[1:] if before and not L else said), "facts": [y["what"][out["lang"]] for y in c[1:3]], "causes": c}
