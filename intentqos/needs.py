"""What each app needs to work well, so that a busy line is shared by need and not by who opens most connections.

An app's measured rate is a bad guide to its need exactly when it matters: on a full line a call lowers its picture
quality and a TV drops to 480p, so both *send less* and look satisfied. Each app in use therefore gets a need in
kbit/s from what it is and what it uses:

* **call** (video): room for an HD picture in each direction the camera is on, even when it is squeezed now,
* **voice, game**: what it uses plus headroom; games send little, so this costs nothing,
* **streaming**: the next quality step above the current one (players only step up when they see 1.25 times its
  bitrate), up to 4K on a TV and Full HD on a phone,
* **web, downloads**: no fixed need; they share what is left by device, web first. Beyond its need a stream is
  treated like a download.

policy.decide() turns the needs into class guarantees (calls, then TV, then the rest, every floor kept). Whatever a
class does not use is lent to the others by the kernel at once, so a generous need wastes nothing.

Numbers: Zoom and Teams ask for 3 to 4 Mbit/s for 1080p video and 1.2 to 2.5 for 720p; Netflix and YouTube
recommend 5 Mbit/s for Full HD and 15 to 20 for 4K. No packet content is used, only rates and the traffic type.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import LABEL_TO_TIN, TIN_BE, TIN_BULK, TIN_INTENT, TIN_L4S, TIN_NAMES, TIN_ORDER, TIN_STREAM, TIN_VIDEO, TIN_VOICE

STEPS = (1500, 3000, 5000, 8000, 16000, 25000)     # usual bitrates of the quality steps, kbit/s
STEP_UP = 1.4                                       # a player steps up when it sees this much more than the bitrate: with 1.25 (dash.js)
                                                    # to 1.43 times as much (ExoPlayer, hls.js); headers and each piece's start count too
STEP_NAME = {1500: "480p", 3000: "HD", 5000: "Full HD", 8000: "best Full HD", 16000: "4K", 25000: "best 4K"}


BUSY = 200.0                                        # kbit/s: below this a device is not counted as using a class
AT_ONCE = {TIN_STREAM: 0.6, TIN_BE: 0.8}            # of the line: what films and pages may take at a time while somebody talks or plays


@dataclass
class Use:
    """One device using one kind of app (all its connections together), rates in kbit/s."""
    dev: str
    label: str
    down: float = 0.0
    up: float = 0.0
    kind: str = "other"           # device type: tv, phone, laptop, console, ...
    l4s: bool = False
    heavy: bool = False           # a game that plays in the cloud: it needs a video call's treatment


def stream_step(rate: float, kind: str) -> int:
    top = 25000 if kind == "tv" else 16000 if kind in ("desktop", "laptop", "other") else 8000
    low = 8000 if kind == "tv" else 3000
    nxt = next((s for s in STEPS if s > rate * 1.02), STEPS[-1])
    return min(top, max(low, nxt))


def need(u: Use) -> tuple[float, float]:
    """(down, up) kbit/s this app needs right now to work well."""
    if u.label == "voip":
        return max(120.0, 1.3 * u.down), max(120.0, 1.3 * u.up)
    if u.label == "gaming" and u.heavy:
        return max(12000.0, 1.35 * u.down), max(300.0, 1.5 * u.up)
    if u.label == "gaming":
        return max(300.0, 1.5 * u.down), max(200.0, 1.5 * u.up)
    if u.label == "video":
        dn = max(2500.0, 1.35 * u.down) if u.down > 150 else max(250.0, 1.3 * u.down)
        up = max(1500.0, 1.35 * u.up) if u.up > 120 else max(250.0, 1.3 * u.up)
        return dn, up
    if u.label == "streaming":
        return STEP_UP * stream_step(u.down, u.kind), 1.3 * u.up
    return 0.0, 0.0


def tin_of(u: Use) -> int:
    t = TIN_VIDEO if u.label == "gaming" and u.heavy else LABEL_TO_TIN.get(u.label, TIN_BE)
    return TIN_L4S if u.l4s and t in (TIN_STREAM, TIN_BE, TIN_BULK) else t


def by_class(uses: list[Use], rates: dict) -> dict:
    """{dir: {tin: kbit}}: the needs of the apps in use, added up per traffic class, and under "devices" how many devices
    are busy in each class. The L4S class also counts its downloads (as a share of the line: they have no fixed need)."""
    out = {d: {t: 0.0 for t in TIN_NAMES} for d in ("down", "up")}
    who = {d: {t: set() for t in TIN_NAMES} for d in ("down", "up")}
    for u in uses:
        t = tin_of(u)
        dn, up = need(u)
        if t == TIN_L4S and not dn:
            dn, up = (0.1 * rates[d] if r > 200 else 0.0 for d, r in (("down", u.down), ("up", u.up)))
        out["down"][t] += dn
        out["up"][t] += up
        for d, r in (("down", u.down), ("up", u.up)):
            if r > BUSY:
                who[d][t].add(u.dev)
    out["devices"] = {d: {t: len(s) for t, s in who[d].items()} for d in who}
    return out


def allocate(rate: float, floors: dict, grant: float, need_d: dict, rt_cap: float, bulk_share: float, headroom: float = 1.0,
             grant_fast: float = 0.0, devices: dict | None = None) -> dict:
    """Guarantees per class that add up to `rate`: floors, boosts for calls and games, everyone's calls and games,
    boosts for downloads (`grant_fast`: they never push a call out), TV, then the rest.

    The traffic type is a guess and will be wrong sometimes, so the rest is shared by how many *devices* are busy in a
    class: each device that browses or downloads (the L4S way too) keeps at least half of an equal share of the line, and nobody who is
    misjudged ends up far below what plain fair sharing would give."""
    g = {TIN_INTENT: 8.0, TIN_L4S: 8.0, **{t: f * rate for t, f in floors.items()}}
    left = max(0.0, rate - sum(g.values()))
    x = min(max(0.0, grant - g[TIN_INTENT]), left)
    g[TIN_INTENT] += x
    left -= x
    # calls, games and voice, together at most rt_cap of the line (with the boosts)
    want = {t: max(0.0, need_d.get(t, 0.0) * headroom - g[t]) for t in (TIN_VOICE, TIN_VIDEO)}
    room = max(0.0, min(left, rt_cap * rate - g[TIN_INTENT] - g[TIN_VOICE] - g[TIN_VIDEO]))
    k = min(1.0, room / sum(want.values())) if sum(want.values()) > 0 else 0.0
    for t, w in want.items():
        g[t] += w * k
        left -= w * k
    x = min(grant_fast, left)
    g[TIN_INTENT] += x
    left -= x
    # half of an equal share for every device that browses or downloads, before anyone's film gets its full need
    n = {t: (devices or {}).get(t, 0) for t in (TIN_STREAM, TIN_BE, TIN_BULK, TIN_L4S)}
    fair = (left + g[TIN_STREAM] + g[TIN_BE] + g[TIN_BULK]) / max(1, sum(n.values()))
    for t in (TIN_BE, TIN_BULK, TIN_L4S):
        x = min(left, max(0.0, 0.5 * fair * n[t] - g[t])) if sum(n.values()) > 1 else 0.0
        g[t] += x
        left -= x
    # TV and L4S apps: up to three quarters of what is left, so that pages still open quickly
    want = {t: max(0.0, need_d.get(t, 0.0) - g[t]) for t in (TIN_STREAM, TIN_L4S)}
    k = min(1.0, 0.75 * left / sum(want.values())) if sum(want.values()) > 0 else 0.0
    for t, w in want.items():
        g[t] += w * k
        left -= w * k
    left = max(0.0, left)
    g[TIN_BE] += left * (1.0 - bulk_share)
    g[TIN_BULK] += left * bulk_share
    return g


def most(rate: float, need_d: dict, live: bool) -> dict:
    """The most a class may take of a download line, for the classes that may not take all of it.

    A piece of a film goes through a fast line in a tenth of a second. That is over before our queue can tell its sender
    to slow down, so the sender never hears "stop" and sends more at once from minute to minute, until every piece piles up
    at the provider for 40 ms, in front of everybody. With a part of the line left free the pieces queue here, in their own
    class, and the sender hears of it. The film loses nothing by it; it needs a tenth of the line, and always gets what it
    needs. (Senders that go by speed instead of loss, BBR, start every piece at the highest speed they have seen lately:
    another reason to keep that speed down.) Nobody minds the pieces while nobody `live` (in a call, in a game) waits for
    the next word or move."""
    if not live:
        return {}
    return {t: min(rate, max(part * rate, need_d.get(t, 0.0) if t == TIN_STREAM else 0.0)) for t, part in AT_ONCE.items()}


def turns(devices: dict | None) -> dict:
    """How many turns a class gets when spare bandwidth is lent out: one per busy device (the kernel's `quantum`)."""
    return {t: max(1, min(16, (devices or {}).get(t, 1))) for t in TIN_NAMES}


def split(rate: float, g: dict, demand: dict, order: dict | None = None, turns: dict | None = None) -> dict:
    """Who gets what when these classes want `demand`: the kernel's class tree gives each class its guarantee first and
    lends what is left in TIN_ORDER, by `turns` to classes of the same order. (The queue model behind predictions.)"""
    order, turns = order or TIN_ORDER, turns or {}
    got = {t: min(g[t], demand.get(t, 0.0)) for t in g}
    left = rate - sum(got.values())
    for o in range(4):
        want = [t for t in g if order[t] == o and demand.get(t, 0.0) > got[t] + 1e-9]
        while want and left > 1e-6:
            unit = left / sum(turns.get(t, 1) for t in want)
            full = [t for t in want if demand[t] - got[t] <= unit * turns.get(t, 1)]
            for t in full or want:
                x = demand[t] - got[t] if full else unit * turns.get(t, 1)
                got[t] += x
                left -= x
            if not full:
                break
            want = [t for t in want if t not in full]
    return got


def explain(uses: list[Use]) -> list[dict]:
    """The needs in words, largest first (console and `Why is it shared like this?`)."""
    rows = []
    for u in uses:
        dn, up = need(u)
        if u.label == "streaming":
            s = stream_step(u.down, u.kind)
            why = f"room for {STEP_NAME[s]} ({dn / 1000:.0f} Mbit/s)"
        elif u.label == "video":
            why = "room for HD video both ways" if u.up > 120 else "room for the others' video; the camera is off here"
        elif u.label in ("voip", "gaming"):
            why = "sends little, so it always goes first"
        else:
            why = "shares what is left" + (", pages before downloads" if u.label == "web" else "")
        rows.append({"dev": u.dev, "label": u.label, "class": TIN_NAMES[tin_of(u)], "need_down": round(dn), "need_up": round(up),
                     "uses_down": round(u.down), "uses_up": round(u.up), "why": why})
    return sorted(rows, key=lambda r: -(r["need_down"] + r["need_up"]))
