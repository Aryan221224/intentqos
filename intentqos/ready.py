"""Will it work right now? A plain answer before someone joins a call, starts a game or presses play.

Each activity has its own needs (rate each way, delay, loss). The answer comes from the trial copy of the home
(twin.py): the activity is started on the copy, next to everything that is running now, on this device's own Wi-Fi.
When it would not work well, the copy also tries the usual ways out (a boost, pausing the biggest download) and only
suggests what helps there.
"""
from __future__ import annotations

from .deltaq import Dist
from .needs import Use
from .qoo import interp
from .twin import Home, Twin

# title, class, (down good, down bad), (up good, up bad) in kbit/s, delay good/bad (median, worst) in ms
ACTIVITIES = {
    "voice_call": ("Voice call", "voip", (90, 30), (90, 30), (150, 400), (250, 600)),
    "video_call": ("Video call", "video", (2200, 500), (1500, 400), (120, 350), (250, 600)),
    "group_call": ("Group video call", "video", (4000, 900), (2500, 500), (120, 350), (250, 600)),
    "online_class": ("Online class or exam", "video", (1500, 300), (600, 100), (200, 500), (400, 900)),
    "game": ("Online game", "gaming", (300, 60), (150, 40), (50, 150), (90, 250)),
    "cloud_game": ("Cloud gaming", "video", (20000, 8000), (300, 60), (50, 110), (90, 200)),
    "film_hd": ("Film in HD", "streaming", (6000, 1900), (50, 5), (800, 3000), (1500, 5000)),
    "film_4k": ("Film in 4K", "streaming", (20000, 1900), (150, 5), (800, 3000), (1500, 5000)),
    "upload_1gb": ("Send 1 GB", "bulk", (100, 10), (8000, 300), (1500, 6000), (3000, 9000)),
}
KIND_USE = {"cloud_game": 20000, "film_4k": 16000, "film_hd": 5000}
# every sentence in English and in Hindi
WHY = {"down": ("the line has {down:.0f} Mbit/s left for it and it needs {need_down:.0f}", "लाइन में इसके लिए {down:.0f} Mbit/s बचे हैं, चाहिए {need_down:.0f}"),
       "up": ("the line can send {up:.1f} Mbit/s for it and it needs {need_up:.1f}", "लाइन इसके लिए {up:.1f} Mbit/s भेज सकती है, चाहिए {need_up:.1f}"),
       "wifi": ("the Wi-Fi to this device is slow to answer ({lan:.0f} ms)", "इस डिवाइस तक का वाई-फ़ाई देर से जवाब देता है ({lan:.0f} ms)"),
       "queue": ("the line is full, which adds {queue:.0f} ms of delay", "लाइन भरी है, इससे {queue:.0f} ms की देरी बढ़ती है"),
       "path": ("the delay to the internet is {path:.0f} ms", "इंटरनेट तक की देरी {path:.0f} ms है")}
ROOM = ("there is room for it", "लाइन में इसके लिए जगह है")
BOOST = ("Boost this device first", "पहले इस डिवाइस को बूस्ट करें")
NOT_ENOUGH = ("A boost helps, but not enough on its own", "बूस्ट से मदद मिलेगी, पर अकेले काफ़ी नहीं")
PAUSE = ("Pause {who}", "{who} को रोकें")
CLOSER = ("Move closer to the router, or use a cable", "राउटर के पास जाएँ, या केबल लगाएँ")
NEARER = ("Pick a server nearer to you if the app lets you", "ऐप में हो सके तो पास का सर्वर चुनें")


def _score(h: Home, key: str, dev: str, kind: str, boosts=None) -> tuple[float, dict]:
    title, label, dn, up, med, worst = ACTIVITIES[key]
    use = Use(dev, label, KIND_USE.get(key, dn[0]), up[0] if key != "upload_1gb" else 8000, "tv" if key == "film_4k" else kind)
    n = Twin.changed(h, {"use": vars(use), **({"boost": boosts} if boosts else {})})
    a = Twin.forecast(n)[-1]
    lan = (h.lan.get(dev) or Dist([3.0])).percentiles((50, 99))
    path = h.path.percentiles((50, 99))
    parts = {"down": interp(a["gets_down"], *dn), "up": interp(a["gets_up"], *up)}
    delay = min(interp(a["latency_ms"][50], *med), interp(a["latency_ms"][99], *worst))
    # what to blame for the delay: the part of the way that takes most of it
    share = {"wifi": lan[99], "path": path[99], "queue": max(0.0, a["latency_ms"][99] - lan[99] - path[99])}
    parts[max(share, key=share.get)] = delay
    w = min(parts, key=parts.get)
    facts = {"down": a["gets_down"] / 1000, "up": a["gets_up"] / 1000, "need_down": dn[0] / 1000, "need_up": up[0] / 1000, "lan": lan[99], "queue": share["queue"],
             "path": path[99]}
    return parts[w], {"part": w, "why": [x.format(**facts) for x in WHY[w]], **facts}


def answer(h: Home, key: str, dev: str, kind: str = "other") -> dict:
    """{"answer": yes | boost | reduced | no, "score", "why", "fix": [...]} for one activity on one device; the same in
    Hindi as "why_hi" and "fix_hi"."""
    title, label, dn, _up, *_ = ACTIVITIES[key]
    s, f = _score(h, key, dev, kind)
    out = {"key": key, "title": title, "score": round(s)}
    why, fix = None, []
    say = lambda verdict: {**out, "answer": verdict, "why": why[0], "why_hi": why[1], "fix": [x[0] for x in fix], "fix_hi": [x[1] for x in fix]}   # noqa: E731
    if key == "upload_1gb":
        mins = 8000 / max(0.05, f["up"]) / 60
        why = (f"about {mins:.0f} min at {f['up']:.0f} Mbit/s", f"{f['up']:.0f} Mbit/s पर लगभग {mins:.0f} मिनट") if mins >= 1.5 else ("about a minute", "लगभग एक मिनट")
    if s >= 75:
        why = why or ROOM
        return say("yes")
    why = why or f["why"]
    if f["part"] in ("down", "up", "queue"):
        need = {"target": dev, "goal": "throughput" if label in ("streaming", "bulk") else "low_latency",
                "demand_down_kbit": 1.3 * dn[0], "demand_up_kbit": 1.3 * _up[0]}
        b, _ = _score(h, key, dev, kind, need)
        if b >= 75:
            fix = [BOOST]
            return say("boost")
        big = sorted((u for u in h.uses if u.label == "bulk"), key=lambda u: -(u.down + u.up))
        for u in big[:2]:
            p, _ = _score(Twin.changed(h, {"pause": u.dev}), key, dev, kind)
            if p >= max(75, s + 15):
                fix.append(tuple(x.format(who=h.name(u.dev)) for x in PAUSE))
                break
        if b > s + 10:
            fix.append(NOT_ENOUGH)
    if f["part"] == "wifi":
        fix.append(CLOSER)
    if f["part"] == "path":
        fix.append(NEARER)
    if key == "upload_1gb":                                    # it will get there, only slowly
        return say("reduced" if f["up"] >= 0.3 else "no")
    lower = (key == "film_4k" and f["down"] >= 6) or (label in ("video", "streaming") and key != "cloud_game" and s >= 35)
    return say("reduced" if lower or s >= 50 else "no")


def report(h: Home, dev: str | None = None, kind: str = "other") -> list[dict]:
    """All activities for one device (or for a typical phone near the router)."""
    return [answer(h, k, dev or "someone", kind) for k in ACTIVITIES]
