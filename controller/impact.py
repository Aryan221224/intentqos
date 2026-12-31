"""Did a change really help the homes that got it, and by how much?

A before-and-after comparison cannot tell: the whole network may have had a better week, and homes picked because they
had a bad one get better by themselves. So every home that got the change is compared, over the same hours of the day,
with the homes most like it that did not (same usual delay, same evening, similar plan and use): the effect is how much
more it improved than they did (matched difference-in-differences). How sure we are comes from the homes themselves:
the change's label is shuffled within each group of like homes to see what chance alone would give, and the homes are
drawn again and again for the range. The same calculation with a pretended start in the time before, when nothing
changed, has to find nothing.
"""
from __future__ import annotations

import math
import random

DAY = 86400.0
BAD = ("D", "E", "F")
MIN_HOMES, MIN_HOURS = 10, 18
NAMES = {"delay_ms": "added delay (p95) of downloads", "bad_min_day": "minutes a day with a bad connection"}


def _mean(v) -> float:
    return sum(v) / len(v)


def _hourly(rows) -> dict:
    """{home: {hour since 1970: (delay, bad share, load share, plan)}}"""
    acc: dict = {}
    for x in rows:
        if x.get("p95_add_d") is None:
            continue
        bad = x["bad"] if "bad" in x else float(x.get("grade") in BAD)
        plan = x.get("plan_d") or 0.0
        a = acc.setdefault(x["gw"], {}).setdefault(int(x["t"] // 3600), [0, 0.0, 0.0, 0.0, 0.0])
        for i, v in enumerate((1, x["p95_add_d"], bad, (x.get("ach_d") or 0.0) / plan if plan else 0.0, plan)):
            a[i] += v
    return {g: {h: tuple(s / a[0] for s in a[1:]) for h, a in hs.items()} for g, hs in acc.items()}


def _window(hours: dict, start: int, end: int) -> dict:
    """{hour of the day: mean of each reading} from the hours in [start, end)."""
    by: dict = {}
    for h in range(start, end):
        v = hours.get(h)
        if v:
            by.setdefault(h % 24, []).append(v)
    return {d: tuple(_mean(c) for c in zip(*vs)) for d, vs in by.items()}


def _one(hours: dict, t0: int, n: int) -> dict | None:
    """A home around t0: n hours before, n after, compared over the hours of the day seen on both sides."""
    pre, post = _window(hours, t0 - n, t0), _window(hours, t0, t0 + n)
    both = sorted(set(pre) & set(post))
    if len(both) < MIN_HOURS:
        return None
    eve = [pre[d][0] for d in both if 17 <= d <= 22] or [0.0]
    b, a = ([_mean([w[d][i] for d in both]) for i in (0, 1)] for w in (pre, post))
    return {"before": (b[0], 1440 * b[1]), "after": (a[0], 1440 * a[1]),
            "like": (b[0], _mean(eve), 60 * b[1], 30 * _mean([pre[d][2] for d in both]), 12 * math.log2(max(1.0, pre[both[0]][3])))}


def _groups(hourly: dict, on: dict, n: int, k: int) -> tuple[list, int]:
    """[(home, [its likes])] and how many had no like. A like has almost the same usual delay before the change."""
    cache: dict = {}
    out, alone = [], 0
    for g, t in on.items():
        t0 = int(t // 3600)
        if t0 not in cache:
            cache[t0] = [c for c in (_one(hs, t0, n) for q, hs in hourly.items() if q not in on) if c]
        me = _one(hourly.get(g, {}), t0, n)
        if me is None:
            continue
        near = sorted((c for c in cache[t0] if abs(c["like"][0] - me["like"][0]) <= max(3.0, 0.12 * me["like"][0])),
                      key=lambda c: sum((x - y) ** 2 for x, y in zip(c["like"], me["like"])))[:k]
        if len(near) < 2:
            alone += 1
            continue
        out.append((me, near))
    return out, alone


def _effect(groups: list, i: int, rnd: random.Random) -> dict:
    gain = lambda h: h["after"][i] - h["before"][i]                               # noqa: E731
    sets = [(gain(me), [gain(c) for c in near]) for me, near in groups]
    each = [x - _mean(ys) for x, ys in sets]
    eff = _mean(each)
    boots = sorted(_mean(rnd.choices(each, k=len(each))) for _ in range(1000))
    hits = 0
    for _ in range(1000):
        s = 0.0
        for x, ys in sets:
            j = rnd.randrange(len(ys) + 1)
            if j:                                                                 # one of the likes plays the changed home
                y = ys[j - 1]
                s += y - (sum(ys) - y + x) / len(ys)
            else:
                s += x - _mean(ys)
        hits += abs(s / len(sets)) >= abs(eff)
    return {"before": _mean([me["before"][i] for me, _ in groups]), "after": _mean([me["after"][i] for me, _ in groups]),
            "like_before": _mean([_mean([c["before"][i] for c in near]) for _, near in groups]),
            "like_after": _mean([_mean([c["after"][i] for c in near]) for _, near in groups]),
            "effect": eff, "low": boots[12], "high": boots[987], "p": (hits + 1) / 1001}    # (a like serves several homes: a little wider than 25..974)


def study(rows, on: dict, days: float = 7.0, k: int = 4, seed: int = 1) -> dict:
    """rows: {gw, t, p95_add_d, grade or bad, ach_d, plan_d}; on: {home: when it got the change}; the others are the
    comparison homes."""
    hourly, n, rnd = _hourly(rows), int(days * 24), random.Random(seed)
    last = max((h for hs in hourly.values() for h in hs), default=0)
    if on and hourly and last - min(on.values()) // 3600 < MIN_HOURS:
        return {"verdict": "too early", "why": f"needs at least {MIN_HOURS} hours after the change", "homes": 0, "left_out": 0, "measures": {}}
    groups, alone = _groups(hourly, on, n, k)
    if len(groups) < MIN_HOMES:
        why = f"needs at least {MIN_HOMES} changed homes with similar unchanged ones; there are {len(groups)}"
        if len(set(hourly) - set(on)) < 2 * MIN_HOMES:
            why += " (too few unchanged homes are left to compare with: keep some out of the next rollout)"
        return {"verdict": "too early", "why": why, "homes": len(groups), "left_out": alone, "measures": {}}
    m = {"delay_ms": _effect(groups, 0, rnd), "bad_min_day": _effect(groups, 1, rnd)}
    half = n // 2
    past, _ = _groups(hourly, {g: t - half * 3600 for g, t in on.items()}, half, k)
    check = _effect(past, 0, rnd) if len(past) >= MIN_HOMES else None
    d = m["delay_ms"]
    sure = d["p"] < 0.03 and d["low"] * d["high"] > 0 and abs(d["effect"]) >= 1.0 and (check is None or abs(check["effect"]) < 0.5 * abs(d["effect"]))
    verdict = ("better" if d["effect"] < 0 else "worse") if sure else "no clear effect"
    out = {"verdict": verdict, "why": "", "homes": len(groups), "left_out": alone, "measures": m,
           "check": {k: check[k] for k in ("effect", "low", "high")} if check else None, "days": days}
    out["text"] = _text(out)
    return out


def _text(r: dict) -> str:
    d, b = r["measures"]["delay_ms"], r["measures"]["bad_min_day"]
    s = (f"In {r['homes']} homes with the change, added delay went from {d['before']:.1f} to {d['after']:.1f} ms; in the homes most like them it went "
         f"from {d['like_before']:.1f} to {d['like_after']:.1f} ms. ")
    if r["verdict"] == "no clear effect":
        return s + f"The difference ({d['effect']:+.1f} ms, range {d['low']:+.1f} to {d['high']:+.1f}) could be chance."
    s += f"So the change {'took away' if d['effect'] < 0 else 'added'} {abs(d['effect']):.1f} ms (likely range {d['low']:+.1f} to {d['high']:+.1f})"
    if b["low"] * b["high"] > 0:
        s += f" and {abs(b['effect']):.1f} bad minutes a day {'fewer' if b['effect'] < 0 else 'more'} per home"
    return s + "."
