"""Module 4 -- Policy engine: decide the shaping plan, then pass it through a safety shield.

decide(): flows+labels, intents and the estimated capacity -> a plan
  { "down": {"rate": kbit, "guarantee": {tin: kbit}}, "up": {...} } and a
  flow -> tin map. Realtime demand is reserved with headroom, intents get their
  bargained grants in a dedicated top class, best-effort and bulk share the
  rest, and EVERY class keeps a floor (no starvation by construction).

Shield (safety envelope, after Alshiekh et al., AAAI 2018 "Safe RL via
shielding" -- here it wraps a deterministic controller and any future learned
one alike): the proposed plan is corrected if and only if it violates
  1. rate bounds [min, max] and per-tick step limits (decreases are always allowed
     faster than increases -- cutting rate is the safe direction),
  2. per-class floors and sum(guarantees) <= rate,
  3. the change budget (max tc changes per minute; hysteresis below 5 %).
Every correction is counted and logged.

Inputs : decisions, flows, active intents, estimator rates, last applied plan.
Outputs: Plan + flow->tin map + shield report.
Failure: any exception in decide() -> the daemon keeps the last-known-good plan.
Success: no class starves (> 0 service whenever backlogged), interactive classes
         keep their reservation under contention, changes stay rate-limited.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import LABEL_TO_TIN, TIN_BE, TIN_BULK, TIN_INTENT, TIN_L4S, TIN_NAMES, TIN_ORDER, TIN_STREAM, TIN_VIDEO, TIN_VOICE
from . import needs as N
from .features import recent_rates
from .intents import covering

REALTIME_LABELS = {"voip", "gaming", "video"}
FLOOR_TINS = {TIN_VOICE: "voice", TIN_VIDEO: "video", TIN_STREAM: "stream", TIN_BE: "besteffort", TIN_BULK: "bulk"}


def floors(policy: dict) -> dict:
    """tin -> the share of the line it always keeps (a config written before the streaming class has none for it)."""
    f = policy["floor_fraction"]
    return {t: float(f.get(n, 0.05)) for t, n in FLOOR_TINS.items()}


@dataclass
class ShieldReport:
    interventions: list = field(default_factory=list)
    held: bool = False


def flow_tins(flows, decisions, intents, l4s: bool = False) -> dict:
    """flow key -> tin, applying intent leases on top of classifier labels. With `l4s` (the kernel queues can mark for
    it), flows whose sender speaks L4S get their own class, unless they are calls or games (already first)."""
    out = {}
    for f in flows:
        d = decisions.get(f.id())
        label = d.committed if d else None
        tin = LABEL_TO_TIN.get(label, TIN_BE)
        heavy = label == "gaming" and getattr(f, "meta", {}).get("heavy")
        if heavy:                          # a game that plays in the cloud is a video stream with a controller
            tin = TIN_VIDEO
        if l4s and tin in (TIN_STREAM, TIN_BE, TIN_BULK) and speaks_l4s(f):
            tin = TIN_L4S
        it = covering(intents, f.dev, label or "web")   # every address of the device, IPv6 included
        if it is not None:
            # voice-like flows already sit in the top-priority voice class; moving them into the intent
            # class would make them queue behind the same device's video bursts. Everything else the
            # lease covers (video, interactive web, or all flows for a throughput goal) goes to INTENT.
            if label in ("voip", "gaming") and not heavy and it.goal != "throughput":
                tin = TIN_VOICE
            elif it.goal == "throughput" or label in REALTIME_LABELS or label == "web" or it.kind is not None:
                tin = TIN_INTENT
        out[f.key] = tin
    return out


def speaks_l4s(f) -> bool:
    """Most of the flow's packets carry ECT(1), the L4S mark (or CE, which a router on the way puts on them)."""
    xp = f.meta.get("xp")
    return xp is not None and xp.ecn_pk >= 20 and xp.ect1 >= 0.5 * xp.ecn_pk


def demand_by_tin(flows, tins: dict) -> dict:
    dem = {"down": {t: 0.0 for t in TIN_NAMES}, "up": {t: 0.0 for t in TIN_NAMES}}
    for f in flows:
        t = tins.get(f.key, TIN_BE)
        up, dn = recent_rates(f)
        dem["up"][t] += up
        dem["down"][t] += dn
    return dem


def decide(cfg: dict, rates: dict, demand: dict | None, intents, need: dict | None = None) -> dict:
    """Guaranteed rates per class for both directions, by need (needs.py). sum(guarantees) == rate and every floor
    holds by construction. Without needs (start-up, the static arm) the measured demand stands in for them."""
    P = cfg["policy"]
    fl = floors(P)
    bs = min(0.9, max(0.1, float(P.get("remainder_bulk_share", 1.0 / 3.0))))
    n = (need or {}).get("devices") or {}
    plan = {}
    for d in ("down", "up"):
        R = rates[d]
        most = cfg["intents"]["max_boost_fraction"] * R + 8.0
        by = {fast: min(most, sum((it.granted_down_kbit if d == "down" else it.granted_up_kbit) for it in intents
                                  if (it.goal == "throughput") is fast)) for fast in (False, True)}
        if not P["adaptive_shares"]:
            nd, k = {TIN_VOICE: 0.10 * R, TIN_VIDEO: 0.30 * R}, 1.0
        elif need is not None:
            nd, k = need[d], P["realtime_headroom"] / 1.3
        else:
            nd, k = {t: v for t, v in (demand or {}).get(d, {}).items() if t in (TIN_VOICE, TIN_VIDEO, TIN_STREAM)}, P["realtime_headroom"]
        plan[d] = {"rate": R, "guarantee": N.allocate(R, fl, by[False], nd, P["max_realtime_fraction"], bs, k, by[True], n.get(d)),
                   "order": TIN_ORDER, "turns": N.turns(n.get(d)), "most": {}}
        if d == "down" and need is not None and P["adaptive_shares"]:
            plan[d]["most"] = N.most(R, nd, nd.get(TIN_VOICE, 0.0) + nd.get(TIN_VIDEO, 0.0) + by[False] > 0)
        if by[True]:
            # a boosted download has its guarantee, but it waits for spare bandwidth like a download: otherwise one
            # "make my download fast" would leave everybody else's calls on their floor
            plan[d]["order"] = {**TIN_ORDER, TIN_INTENT: TIN_ORDER[TIN_STREAM]}
    return plan


def shield(cfg: dict, plan: dict, last: dict | None, est_bounds: dict, changes_last_minute: int,
           recent: dict | None = None, since_change: float = 0.0) -> ShieldReport:
    """Correct `plan` in place so that it satisfies the safety envelope. `recent`: the highest rate in use during the
    last seconds; going back to it after emptying a queue is not an increase."""
    P = cfg["policy"]
    fl = floors(P)
    rep = ShieldReport()
    for d in ("down", "up"):
        p = plan[d]
        asked = p["rate"]
        lo, hi = est_bounds[d]
        if p["rate"] < lo or p["rate"] > hi:
            rep.interventions.append(f"{d}: rate {p['rate']:.0f} clamped to [{lo:.0f},{hi:.0f}]")
            p["rate"] = min(hi, max(lo, p["rate"]))
        if last:
            prev = last[d]["rate"]
            up_lim = max(prev, (recent or {}).get(d, 0.0)) * (1 + P["max_rate_increase_per_tick"])
            dn_lim = prev * (1 - P["max_rate_decrease_per_tick"])
            if p["rate"] > up_lim:
                rep.interventions.append(f"{d}: increase limited to +{P['max_rate_increase_per_tick'] * 100:.0f}%")
                p["rate"] = up_lim
            elif p["rate"] < dn_lim:
                rep.interventions.append(f"{d}: decrease limited to -{P['max_rate_decrease_per_tick'] * 100:.0f}%")
                p["rate"] = dn_lim
        R = p["rate"]
        if p.get("most") and asked:
            p["most"] = {t: v * R / asked for t, v in p["most"].items()}
        g = p["guarantee"]
        for t, f in fl.items():
            if g.get(t, 0.0) < f * R * 0.999:
                rep.interventions.append(f"{d}: {TIN_NAMES[t]} raised to its floor")
                g[t] = f * R
        tot = sum(g.values())
        if tot > R * (1 + 1e-9):
            # scale the part above the floors so the sum fits; floors are untouchable
            fsum = sum(f * R for f in fl.values()) + 16.0
            above = tot - fsum
            k = max(0.0, (R - fsum) / above) if above > 0 else 0.0
            for t in g:
                base = fl[t] * R if t in fl else 8.0
                g[t] = base + (g[t] - base) * k
            rep.interventions.append(f"{d}: guarantees scaled to fit the rate")
    if last and changes_last_minute >= P["max_changes_per_minute"]:
        decreasing = any(plan[d]["rate"] < last[d]["rate"] * 0.98 for d in ("down", "up"))
        rising = since_change >= 1.0 and any(plan[d]["rate"] >= last[d]["rate"] * 1.1 for d in ("down", "up"))
        if not decreasing and not rising:
            rep.held = True
            rep.interventions.append("change budget exhausted: holding the current policy")
    return rep


def significant(plan: dict, last: dict | None, threshold: float) -> bool:
    """Hysteresis: apply decreases of >= 2 % at once (the safe direction), increases only
    once they add up to `threshold`, and guarantee moves only when they are material."""
    if last is None:
        return True
    for d in ("down", "up"):
        a, b = plan[d]["rate"], last[d]["rate"]
        if b <= 0 or (a < b and (b - a) / b >= 0.02) or (a > b and (a - b) / b >= threshold):
            return True
        if plan[d].get("order") != last[d].get("order") or plan[d].get("turns") != last[d].get("turns"):
            return True
        m, n = plan[d].get("most") or {}, last[d].get("most") or {}
        if set(m) != set(n) or any(abs(m[t] - n[t]) > 2 * threshold * n[t] for t in m):
            return True
        for t, v in plan[d]["guarantee"].items():
            w = last[d]["guarantee"].get(t, 0.0)
            if abs(v - w) > max(2 * threshold * w, 0.03 * a):
                return True
    return False
