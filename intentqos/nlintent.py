"""Plain-language boost requests, turned into checked leases.

"Keep my interview smooth for 45 minutes", "prioritise the TV until 10 pm", "gaming on the console
tonight", "meri call 1 ghante ke liye smooth rakho". The parser here is rule-based and runs on the router
(English and a few Hindi words). It only DRAFTS a lease; the draft then goes through the same path as
any request: schema validation (`validate`), the daily budget, admission control and bargaining
(intents.py), and the shield. Nothing a sentence says can bypass those, and the app shows the
understood request ("Boost Work laptop for 45 minutes") for confirmation first.

A language model can be plugged in as an alternative drafter (`draft_with(callable)`): its output must
pass `validate` exactly like the rule parser's, so it can never produce a lease the engine would not
accept from the household directly.
"""
from __future__ import annotations

import re
import time

GOALS = ("low_latency", "throughput")
REALTIME_WORDS = r"call|meeting|interview|class|lecture|zoom|teams|meet|webex|video ?call|voice|game|gaming|match|stream(ing)? live"
FILM_WORDS = r"netflix|hotstar|youtube|prime video|\bfilms?\b|\bmovies?\b|\b4 ?k\b"
THROUGHPUT_WORDS = r"download|upload|backup|update|install|throughput|speed up|faster download|" + FILM_WORDS
WISH = r"|smooth|priorit|boost|lag|fast|better|improve|\bfirst\b"
DEMAND = {"film": (16000, 300), "upload": (500, 6000)}                          # kbit/s each way
HINDI = {"ghanta": "hour", "ghante": "hours", "ghanton": "hours", "minat": "minutes", "mint": "minutes",
         "baje": "", "tak": "until", "raat": "tonight", "aaj raat": "tonight", "meri": "my", "mera": "my", "theek rakho": "smooth", "tez": "fast"}
# in Devanagari letters (matched as plain text: vowel signs are not word characters for the regex engine)
HINDI_SCRIPT = {"आधे घंटे": "half hour", "घंटों": "hours", "घंटे": "hours", "घंटा": "hour", "मिनट": "minutes", "आज रात": "tonight", "बजे": "", "तक": "until",
                "मेरी": "my", "मेरा": "my", "मेरे": "my", "वीडियो कॉल": "video call", "कॉल": "call", "मीटिंग": "meeting", "क्लास": "class", "इंटरव्यू": "interview",
                "गेम": "game", "डाउनलोड": "download", "अपलोड": "upload", "टीवी": "tv", "लैपटॉप": "laptop", "फ़ोन": "phone", "फोन": "phone", "कंसोल": "console", "टैबलेट": "tablet",
                "ठीक रखो": "smooth", "अच्छी रखो": "smooth", "स्मूद": "smooth", "स्मूथ": "smooth", "बूस्ट": "boost", "तेज़": "fast", "तेज": "fast", "यह": "this", "इस": "this"}
NUMBERS = {"एक": "1", "दो": "2", "तीन": "3", "चार": "4", "पाँच": "5", "पांच": "5", "डेढ़": "1.5", "ek": "1", "do": "2", "teen": "3", "char": "4", "paanch": "5", "derh": "1.5", "dedh": "1.5",
           "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6"}
RESUME = re.compile(r"\b(resume|unpause|unblock)\b|\b(turn|switch) .*\bon\b|\blet .* (back|online)\b|\b(chalu|shuru) kar|(चालू|शुरू) कर")
WORDS = {"laptop": r"laptops?", "tv": r"tvs?|telly|television", "console": r"console|playstation|ps[45]|xbox", "phone": r"phone|mobile", "desktop": r"desktop|computer", "tablet": r"tablet|ipad", "pc": r"pc"}


def flat(text: str) -> str:
    """Small letters, plain digits, no punctuation but the one inside numbers and times: Kids' TV, kids tv and Kids’ TV are the same."""
    t = re.sub(r"['’‘`´]", "", str(text).lower().translate({0x966 + i: str(i) for i in range(10)}))
    t = re.sub(r"[^\w\u0900-\u0963\u0970-\u097F:.]+|_", " ", t)
    return re.sub(r"\s+", " ", re.sub(r"(?<!\d)[:.]|[:.](?!\d)", " ", t)).strip()


def _normalise(text: str) -> str:
    """The same with Hindi words (either script) for times, devices and wishes turned into English ones."""
    t = f" {flat(text)} "
    for w, n in NUMBERS.items():
        t = re.sub(rf"(?<=\s){w}(?=\s*(घंट|मिनट|ghant|hour|hr|min))", n, t)
    for hi, en in HINDI_SCRIPT.items():
        t = t.replace(hi, f" {en} ")
    for hi, en in HINDI.items():
        t = re.sub(rf"\b{hi}\b", en, t)
    return re.sub(r"\s+", " ", t).strip()


def long(seconds: float) -> str:
    h, m = divmod(round(seconds / 60), 60)
    return " ".join(f"{n} {w}{'' if n == 1 else 's'}" for n, w in ((h, "hour"), (m, "minute")) if n) or "0 minutes"


def _duration_s(t: str, now: float) -> tuple[float | None, str]:
    """(seconds, in words) of "for 45 minutes", "for an hour and a half", "until 9 pm", "tonight"."""
    s = 0.0
    m = re.search(r"(\d+(?:\.\d+)?)\s*(h|hr|hrs|hour|hours)\b( and a half)?", t)
    if m:
        s = (float(m.group(1)) + (0.5 if m.group(3) else 0.0)) * 3600
    m = re.search(r"(\d+)\s*(m|min|mins|minute|minutes)\b", t)
    if m:
        s += float(m.group(1)) * 60
    if s:
        return s, "for " + long(s)
    if re.search(r"\bhalf (an )?hour\b", t):
        return 1800.0, "for 30 minutes"
    if re.search(r"\bhour and a half\b", t):
        return 5400.0, "for " + long(5400)
    if re.search(r"\bhour\b", t):
        return 3600.0, "for 1 hour"
    m = re.search(r"\b(?:until|till|upto|up to|by)\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", t) or \
        re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s+until\b", t)
    if m:
        h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
        if ap == "pm" and h < 12:
            h += 12
        if ap == "am" and h == 12:
            h = 0
        if ap is None and h < 8:
            h += 12                         # "until 5" in a home means 5 pm
        lt = time.localtime(now)
        end = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, h, mi, 0, 0, 0, -1))
        if end <= now:
            end += 86400
        return end - now, f"until {h:02d}:{mi:02d}"
    if "tonight" in t:
        lt = time.localtime(now)
        end = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 23, 0, 0, 0, 0, -1))
        return (end - now if end > now else 3600.0), "until 23:00"
    return None, ""


# ---------------------------------------------------------------- which device, or whose
def find_person(text: str, people) -> str | None:
    t = f" {flat(text)} "
    return next((p for p in people if re.search(rf"\s{re.escape(flat(p))}s?\s", t)), None)


def find_device(text: str, devices: dict, people=()) -> str | None:
    """By its name, or by a word like "tv" where only one device (of the person named) can be meant."""
    both = f" {flat(text)}  {_normalise(text)} "
    for ip, name in sorted(devices.items(), key=lambda kv: -len(kv[1] or "")):
        n = flat(name or "")
        if n and f" {n} " in both:
            return ip
    who = find_person(text, people)
    own = people.get(who) if who and isinstance(people, dict) else None
    for word, rx in WORDS.items():
        if re.search(rf"\b({rx})\b", both):
            hit = [ip for ip, n in devices.items() if re.search(rf"\b({rx})\b", flat(n or "")) and (own is None or ip in own)]
            return hit[0] if len(hit) == 1 else None
    return None


def several(text: str, devices: dict) -> tuple[str, list[str]]:
    """(the word, the devices it could mean) when a word like "tv" fits more than one."""
    t = f" {flat(text)}  {_normalise(text)} "
    for rx in WORDS.values():
        if re.search(rf"\b({rx})\b", t):
            hit = sorted(n for n in devices.values() if re.search(rf"\b({rx})\b", flat(n or "")))
            if len(hit) > 1:
                return rx, hit
    return "", []


def _whose(text: str, t: str, devices: dict, requester_ip: str | None, people, me: str) -> tuple[str | None, str]:
    ip = find_device(text, devices, people)
    if ip:
        return ip, devices[ip]
    who = find_person(text, people)
    if who:
        return f"person:{who}", f"{who}'s devices"
    if requester_ip and re.search(me, t) and not several(text, devices)[1]:           # ("my TV", in a home with three, is not this phone)
        return requester_ip, devices.get(requester_ip) or "this device"
    return None, ""


def parse_pause(text: str, devices: dict, requester_ip: str | None = None, now: float | None = None, people=()) -> dict | None:
    """"Pause the kids' TV for an hour", "turn the internet back on for Kabir". None unless it is clear for whom: the whole
    home is never cut off by a misunderstanding. Without a time it is an hour."""
    t = _normalise(text)
    target, name = _whose(text, t, devices, requester_ip, people, r"\bthis (device|phone|laptop|tv|tablet|computer)\b")
    if target is None:
        return None
    if RESUME.search(f" {flat(text)} "):
        return {"do": "resume", "target": target, "name": name, "minutes": None, "words": ""}
    s, words = _duration_s(t, time.time() if now is None else now)
    return {"do": "pause", "target": target, "name": name, "minutes": round((s or 3600.0) / 60), "words": words or "for 1 hour"}


# "games first", "movie night", "all calls": the whole home, by kind of app
WHOLE = (("all:games", r"\b(games?|gaming) (first|night|mode)|\ball (the )?games\b"), ("all:films", r"\b(films?|movies?|tv|streaming) (first|night|mode)|\ball (the )?(films|movies|tvs|streams)\b"),
         ("all:calls", r"\b(calls?|meetings?) (first|mode)|\ball (the )?(video )?(calls|meetings)\b"), ("all:work", r"\b(work|office) (first|mode)\b"))
WHOLE_NAME = {"all:games": "Games", "all:films": "Films", "all:calls": "Calls", "all:work": "Work"}


def parse(text: str, devices: dict, requester_ip: str | None = None, now: float | None = None, people=()) -> dict:
    """devices: ip -> name; people: names of household members with devices. Returns {"ok", "request"|"reason", "understood"}."""
    now = time.time() if now is None else now
    if not text or len(text) > 300:
        return {"ok": False, "reason": "say what to boost, e.g. 'keep my call smooth for 45 minutes'"}
    t = _normalise(text)
    whole = next((k for k, rx in WHOLE if re.search(rx, t)), None)
    goal = "throughput" if not whole and re.search(THROUGHPUT_WORDS, t) else "low_latency"
    if whole:
        return _draft({"target": whole, "goal": goal}, text, t, now, f"{WHOLE_NAME[whole]} first in the whole home")
    if goal == "low_latency" and not re.search(REALTIME_WORDS + WISH, t):
        return {"ok": False, "reason": "I could not tell what to boost; try 'boost my video call for an hour'"}
    target, tname = _whose(text, t, devices, requester_ip, people, r"\b(my|this|me)\b")
    if target is None:
        return {"ok": False, "reason": "which device? name it, e.g. 'on the work laptop'"}
    req = {"target": target, "goal": goal}
    kind = "film" if re.search(FILM_WORDS, t) else "upload" if re.search(r"upload|backup", t) else None
    if goal == "throughput" and kind:
        req["demand_down_kbit"], req["demand_up_kbit"] = DEMAND[kind]
    return _draft(req, text, t, now, f"Boost {tname}" if goal == "low_latency" else f"More speed for {tname}")


def _draft(req: dict, text: str, t: str, now: float, what: str) -> dict:
    dur, dtxt = _duration_s(t, now)
    if dur is None:
        dur, dtxt = 3600.0, "for 1 hour"
    req = {**req, "duration_s": round(min(dur, 8 * 3600)), "priority": 2, "label": text.strip()[:80], "requester": "household"}
    if re.search(r"\btonight\b|\btoday\b", t):
        req["until"], dtxt = "tonight", "until midnight"
    err = validate(req)
    if err:
        return {"ok": False, "reason": err}
    return {"ok": True, "request": req, "understood": f"{what} {dtxt}"}


def validate(req: dict) -> str | None:
    """The schema every drafted lease must pass (rule parser or language model alike)."""
    if not isinstance(req, dict):
        return "not a request"
    allowed = {"target", "goal", "duration_s", "priority", "label", "requester", "latency_ms",
               "demand_down_kbit", "demand_up_kbit", "start", "until"}
    extra = set(req) - allowed
    if extra:
        return f"unexpected fields: {', '.join(sorted(extra))}"
    if req.get("goal") not in GOALS:
        return "goal must be low_latency or throughput"
    if not isinstance(req.get("target"), str) or not re.fullmatch(r"[0-9a-fA-F:.]{3,45}|all:(calls|games|films|work)|person:[^\x00-\x1f<>]{1,30}", req["target"]):
        return "target must be a device address, a person or a kind of app"
    if req.get("until") not in (None, "tonight"):
        return "until can only be tonight"
    try:
        d = float(req.get("duration_s", 0))
    except (TypeError, ValueError):
        return "duration must be a number"
    if not 60 <= d <= 8 * 3600:
        return "duration must be between 1 minute and 8 hours"
    if int(req.get("priority", 2)) not in (1, 2, 3):
        return "priority must be 1, 2 or 3"
    return None


def draft_with(drafter, text: str, devices: dict, requester_ip: str | None = None) -> dict:
    """Use an external drafter (e.g. a language model) that returns a lease dict; it must pass `validate`."""
    try:
        req = drafter(text, devices, requester_ip)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "reason": f"drafter failed: {e}"}
    err = validate(req)
    if err:
        return {"ok": False, "reason": f"draft refused: {err}"}
    return {"ok": True, "request": req, "understood": f"{req['goal']} for {devices.get(req['target'], req['target'])}"}
