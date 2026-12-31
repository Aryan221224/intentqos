"""Why was it slow? A diary of minutes on the router, and the cause behind the bad ones.

The diary keeps one short row per minute for a day (memory only, nothing leaves the router): how well each app worked,
how full and how fast the line was, the delay to the internet, each device's Wi-Fi verdict, who used most, whether names
were found. `causes()` goes through the bad minutes and names the one thing that explains each of them, by the rule a
technician would use: rule out what breaks everything first (no internet, the backup line, the router itself), then what
belongs to one device (its Wi-Fi), then the line, then the far end.

questions.py answers plain questions from it.
"""
from __future__ import annotations

import time

BAD = 60.0
SLOW = 0.7                        # of the plan: a line that carries less is called slow
SEVERAL, ENOUGH = 0.15, 5         # a cause behind less than this share of the bad minutes is not worth telling, unless it lasted this many


class Diary:
    def __init__(self, hours: float = 24.0):
        self.keep = int(hours * 60)
        self.rows: list[dict] = []
        self.cur: list[dict] = []
        self.minute = None

    def add(self, t: float, s: dict) -> None:
        m = int(t // 60)
        if self.minute is not None and m != self.minute and self.cur:
            self.rows.append(self._close())
            del self.rows[:-self.keep]
        if m != self.minute:
            self.minute, self.cur = m, []
        self.cur.append(s)

    def upto_now(self) -> list[dict]:
        """The minutes that are over, and the present one as far as it is known."""
        return self.rows + ([self._close()] if len(self.cur) >= 2 else [])

    def _close(self) -> dict:
        c, n = self.cur, len(self.cur)
        apps: dict = {}
        users: dict = {}
        for s in c:
            for dev, label, q in s["apps"]:
                if q is not None:
                    apps.setdefault((dev, label), []).append(q)
            for dev, k in s["top"]:
                users[dev] = users.get(dev, 0.0) + k / n
        mid = lambda v: sorted(v)[len(v) // 2] if v else None                                                       # noqa: E731
        lines = [[s["line"][i] for s in c if s["line"][i]] for i in (0, 1)]
        dns = [s["dns"] for s in c]
        return {"t": self.minute * 60, "apps": {k: round(mid(v)) for k, v in apps.items()}, "load": tuple(round(mid([s["load"][i] for s in c]), 2) for i in (0, 1)),
                "line": tuple(mid(x) for x in lines), "delay": round(mid([s["delay"] for s in c]), 1), "path": round(mid([s["path"] for s in c]), 1),
                "online": sum(s["online"] for s in c) >= 0.6 * n, "backup": sum(s["backup"] for s in c) > n / 2,
                "wifi": {d for s in c for d, w in s["wifi"].items() if w == "wifi" and sum(x["wifi"].get(d) == "wifi" for x in c) > n / 2},
                "top": sorted(((d, round(k)) for d, k in users.items()), key=lambda x: -x[1])[:3], "cpu": mid([s["cpu"] for s in c]),
                "dns": None if sum(x is None for x in dns) > n / 2 else mid([x for x in dns if x is not None]), "boost": c[-1]["boost"],
                "off": next((s["off"] for s in c if s.get("off")), None) if sum(bool(s.get("off")) for s in c) >= 2 else None}     # (ten seconds of it)


# cause -> (what, what to do), English and Hindi. {who} biggest user, {x} a number that belongs to the cause
SAY = {
    "outage": (("There was no internet connection.", "इंटरनेट कनेक्शन नहीं था।"),
               ("If it happens again, restart the provider's box and call the provider.", "फिर हो तो कंपनी का बॉक्स बंद करके चालू करें और कंपनी को फ़ोन करें।")),
    "qos_off": (("IntentQoS was switched off for a test ({x}), and {who} filled the line.", "टेस्ट के लिए IntentQoS बंद था ({x}), और {who} ने लाइन भर दी।"),
                ("Nothing to do: it switches itself on again when the test ends.", "कुछ नहीं करना है: टेस्ट खत्म होते ही यह खुद चालू हो जाता है।")),
    "backup": (("The home ran on the backup line (4G), which is much slower.", "घर बैकअप लाइन (4G) पर चल रहा था, जो बहुत धीमी है।"),
               ("Pause big downloads until the main line is back.", "मुख्य लाइन लौटने तक बड़े डाउनलोड रोक दें।")),
    "router": (("The router's processor was fully busy ({x} %).", "राउटर का प्रोसेसर पूरा व्यस्त था ({x} %)।"),
               ("Turn off add-ons you do not need, or ask your provider for a faster router.", "जिन ऐड-ऑन की ज़रूरत नहीं उन्हें बंद करें, या कंपनी से तेज़ राउटर माँगें।")),
    "dns": (("Names of websites were not found or came very late (DNS).", "वेबसाइटों के नाम नहीं मिल रहे थे या देर से मिल रहे थे (DNS)।"),
            ("The router repairs this by itself; if it stays, set 1.1.1.1 as the DNS server.", "राउटर इसे खुद ठीक करता है; बना रहे तो DNS सर्वर 1.1.1.1 रखें।")),
    "wifi": (("The Wi-Fi to {dev} was the slow part, not the internet line.", "{dev} तक का वाई-फ़ाई धीमा था, इंटरनेट लाइन नहीं।"),
             ("Move closer to the router, use the 5 GHz network or a cable.", "राउटर के पास जाएँ, 5 GHz नेटवर्क या केबल इस्तेमाल करें।")),
    "provider_slow": (("The provider's line delivered only {x} Mbit/s of the {plan} you pay for.", "कंपनी की लाइन {plan} Mbit/s की जगह केवल {x} Mbit/s दे रही थी।"),
                      ("Show this to your provider: the line was full while it gave less than the plan.", "यह कंपनी को दिखाएँ: लाइन भरी थी और प्लान से कम स्पीड मिल रही थी।")),
    "line_full": (("The line was full. {who} used most of it ({x} Mbit/s).", "लाइन पूरी भरी थी। सबसे ज़्यादा {who} इस्तेमाल कर रहा था ({x} Mbit/s)।"),
                  ("Boost the call next time, or pause {who}.", "अगली बार कॉल को बूस्ट करें, या {who} को रोकें।")),
    "far": (("The way to the internet was slow ({x} ms there and back) although nothing waited at your router: the problem was beyond your home.",
             "राउटर पर कोई भीड़ नहीं थी, फिर भी इंटरनेट तक देरी ज़्यादा थी ({x} ms): दिक्कत घर के बाहर थी।"),
            ("Nothing to do at home. If it stays, tell your provider.", "घर में कुछ नहीं करना है। बनी रहे तो कंपनी को बताएँ।")),
    "app": (("The line, the Wi-Fi and the delay were fine: the service itself was slow.", "लाइन, वाई-फ़ाई और देरी ठीक थे: सेवा खुद धीमी थी।"),
            ("Try again later, or another server or site.", "थोड़ी देर बाद, या दूसरे सर्वर से कोशिश करें।")),
}
KINDS = {"video": ("video call", "वीडियो कॉल"), "voip": ("call", "कॉल"), "gaming": ("game", "गेम"), "streaming": ("film", "फ़िल्म"), "web": ("browsing", "ब्राउज़िंग"),
         "bulk": ("download", "डाउनलोड")}


def _why(r: dict, plan: dict, dev: str, label: str, normal_path: float) -> tuple:
    """The one cause that explains this bad minute, and the number (or name) that goes with it."""
    if not r["online"]:
        return "outage", 0
    if r.get("off"):
        return "qos_off", r["off"]
    if r["backup"]:
        return "backup", 0
    if (r["cpu"] or 0) >= 95:
        return "router", r["cpu"]
    if label in ("web", "streaming") and (r["dns"] is None or r["dns"] > 800):
        return "dns", 0
    if dev in r["wifi"]:
        return "wifi", 0
    if r["delay"] <= 25 and r["path"] > max(80.0, normal_path + 50.0):
        return "far", r["path"]              # the line may be full too, but nothing waits in front of it
    for i, d in ((0, "down"), (1, "up")):
        if r["load"][i] >= 0.85 and r["line"][i] and r["line"][i] < SLOW * plan[d]:
            return "provider_slow", r["line"][i] / 1000
    if max(r["load"]) >= 0.85 or r["delay"] > 25:
        return "line_full", r["top"][0][1] / 1000 if r["top"] else 0
    return "app", 0


def causes(rows: list[dict], plan: dict, names: dict, dev: str | None = None, label: str | None = None) -> list[dict]:
    """What was behind the bad minutes in `rows` (optionally only this device or kind of app), the longest first."""
    paths = sorted(r["path"] for r in rows)
    normal = paths[len(paths) // 4] if paths else 20.0
    found: dict[str, dict] = {}
    n = 0
    for r in rows:
        bad = [(q, d, lb) for (d, lb), q in r["apps"].items() if q < BAD and lb != "bulk" and (dev is None or d == dev) and (label is None or lb == label)]
        if not bad and r["online"]:
            continue
        q, d, lb = min(bad, default=(0, dev or "", label or "web"))
        n += 1
        c, x = _why(r, plan, d, lb, normal)
        who = next((u for u, _ in r["top"] if u != d), r["top"][0][0] if r["top"] else "")
        e = found.setdefault(c, {"cause": c, "minutes": 0, "x": [], "who": {}, "dev": {}, "label": {}, "from": r["t"], "to": r["t"]})
        e["minutes"] += 1
        e["x"].append(x)
        e["to"] = r["t"]
        for k, v in (("who", who), ("dev", d), ("label", lb)):
            e[k][v] = e[k].get(v, 0) + 1
    out = []
    for e in sorted(found.values(), key=lambda e: (-e["minutes"], -e["to"])):           # (of two that were as long, the latest)
        if e["minutes"] < min(ENOUGH, SEVERAL * n):
            continue
        most = lambda k: max(e[k], key=e[k].get) if e[k] else ""                                                      # noqa: E731,B023
        v = {"who": names.get(most("who")) or most("who") or "?", "dev": names.get(most("dev")) or most("dev"), "x": e["x"][-1] if isinstance(e["x"][-1], str) else round(sorted(e["x"])[len(e["x"]) // 2]),
             "plan": round(plan["down"] / 1000)}
        what, fix = SAY[e["cause"]]
        out.append({"cause": e["cause"], "minutes": e["minutes"], "of": n, "from": e["from"], "to": e["to"], "device": most("dev"), "app": most("label"),
                    "what": {"en": what[0].format(**v), "hi": what[1].format(**v)}, "fix": {"en": fix[0].format(**v), "hi": fix[1].format(**v)}})
    return out


def slow_line(rows: list[dict], plan: dict, now: float | None = None) -> dict | None:
    """The last time in `rows` that the provider's line carried much less than the plan, whether or not anybody felt it: calls and
    games may have been good all the while, because they went first."""
    now = time.time() if now is None else now
    for i, d in ((0, "down"), (1, "up")):
        slow = [r for r in rows if r["line"][i] and r["line"][i] < SLOW * plan[d] and r["online"] and not r["backup"] and not r.get("off")]
        if not slow:
            continue
        k = len(slow) - 1
        while k and slow[k]["t"] - slow[k - 1]["t"] <= 600:         # (after ten good minutes it is another time)
            k -= 1
        slow = slow[k:]
        x, p, still = sorted(r["line"][i] for r in slow)[len(slow) // 2] / 1000, plan[d] / 1000, now - slow[-1]["t"] < 150
        f, u = (time.strftime("%H:%M", time.localtime(t)) for t in (slow[0]["t"], slow[-1]["t"] + 60))
        if time.localtime(slow[0]["t"]).tm_yday != time.localtime(now).tm_yday:
            f = f + " yesterday" if still else f
            u = u if still else u + " yesterday"
        n = f"{x:.0f}" if x >= 10 else f"{x:.1f}".rstrip("0").rstrip(".")
        en = f"{'the' if i == 0 else 'upstream, the'} line itself {'has carried' if still else 'carried'} only {n} of the {p:.0f} Mbit/s you pay for {f'since {f}' if still else f'between {f} and {u}'}."
        hi = f"{'' if i == 0 else 'अपलोड में '}लाइन खुद {f'{f} से' if still else f'{f} से {u} के बीच'} {p:.0f} Mbit/s की जगह केवल {n} Mbit/s दे रही {'है' if still else 'थी'}।"
        return {"direction": d, "mbit": round(x, 1), "plan_mbit": round(p, 1), "minutes": len(slow), "from": slow[0]["t"], "to": slow[-1]["t"], "still": still,
                "what": {"en": en[0].upper() + en[1:], "hi": hi}}
    return None


def strip(rows: list[dict], plan: dict, names: dict, dev: str | None, start: float, cells: int, cell_s: int = 600) -> list[dict]:
    """The time as a row of cells: none (not measured), idle, offline, good, fair, bad; with the worst score and its cause."""
    out = [{"t": round(start + i * cell_s), "state": "none", "worst": None, "cause": None} for i in range(cells)]
    by: dict[int, list] = {}
    for r in rows:
        by.setdefault(int((r["t"] - start) // cell_s), []).append(r)
    for i, rs in by.items():
        if not 0 <= i < cells:
            continue
        q = [q for r in rs for (d, lb), q in r["apps"].items() if lb != "bulk" and (dev is None or d == dev)]
        off = sum(not r["online"] for r in rs) >= 2
        c = out[i]
        c["worst"] = min(q) if q else None
        c["state"] = "offline" if off else "idle" if not q else "bad" if min(q) < BAD else "fair" if min(q) < 80 else "good"
        if c["state"] in ("offline", "bad"):
            c["cause"] = next((x["cause"] for x in causes(rs, plan, names, dev)), None)
    return out
