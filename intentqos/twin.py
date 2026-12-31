"""A trial copy of the home: what would happen to everyone's apps if this were changed?

Before a boost, a mode, an operator's setting or a slower line takes effect, the change is tried on a copy of the
home as it is now: who uses what (needs.Use), what the line carries, how long the internet path and each device's
Wi-Fi take. The copy shares the line with the same code the router uses (policy.decide, needs.split), adds the queue
model's delay (deltaq.queue_model) and scores every app with its Quality of Outcome before and after. So a change is
refused, or explained, before anyone feels it.

It is a model, and it keeps score of itself: after a change it compares its forecast with what was measured
(`Twin.check`) and shows the usual error.
"""
from __future__ import annotations

import collections
import copy
from dataclasses import dataclass, field, replace

from . import TIN_INTENT, TIN_NAMES
from . import config as C
from . import needs as N
from .deltaq import Dist, queue_model
from .intents import Intent, covering, water_fill
from .policy import decide
from .qoo import grade, requirements, score

PROTECTED = ("voip", "gaming", "video")
KIND = {"voip": "voice call", "video": "video call", "gaming": "game", "streaming": "film or stream", "web": "browsing", "bulk": "download"}
ENDLESS = 1e9


@dataclass
class Home:
    """Everything the copy needs to know, rates in kbit/s, delays as distributions in ms."""
    cfg: dict
    rates: dict
    uses: list
    boosts: list                                   # active leases (anything with target, goal, granted_*_kbit)
    path: Dist                                     # internet round trip without our own queue
    lan: dict = field(default_factory=dict)        # device -> its Wi-Fi or cable round trip
    names: dict = field(default_factory=dict)
    loss_pct: float = 0.0                          # on the line itself
    calib: dict = field(default_factory=dict)      # (dir, tin) -> measured / modelled queue (outcome.py)

    def name(self, dev: str) -> str:
        return self.names.get(dev) or dev


def _wants(u: N.Use) -> tuple[float, float]:
    """What the app would send and receive if it got it."""
    dn, up = N.need(u)
    if u.label in ("voip", "gaming"):
        return u.down, u.up
    if u.label == "video":
        return max(u.down, dn / 1.35), max(u.up, up / 1.35)
    if u.label == "streaming":
        return dn, u.up
    if u.label == "web":
        return max(3.0 * u.down, 8000.0), max(u.up, 200.0)
    return (ENDLESS if u.down >= u.up else max(u.down, 100.0)), (ENDLESS if u.up > 0.2 * u.down and u.up > 300 else u.up)


def _share(rate: float, wants: list[float]) -> list[float]:
    """Equal turns between the devices of one class, nobody more than it wants."""
    got, left, todo = [0.0] * len(wants), rate, [i for i, w in enumerate(wants) if w > 0]
    while todo and left > 1e-6:
        turn = left / len(todo)
        small = [i for i in todo if wants[i] <= turn]
        if not small:
            for i in todo:
                got[i] = turn
            break
        for i in small:
            got[i] = wants[i]
            left -= wants[i]
            todo.remove(i)
    return got


class Twin:
    def __init__(self, engine):
        self.eng = engine
        self.pending: list[dict] = []
        self.scores: collections.deque = collections.deque(maxlen=50)

    # ------------------------------------------------------------------ the model
    @staticmethod
    def forecast(h: Home) -> list[dict]:
        """Every app in use, with what it would get and how well it would work."""
        req = requirements(h.cfg)
        rows = []
        for u in h.uses:
            tin, b = N.tin_of(u), covering(h.boosts, u.dev, u.label)
            if b is not None and (b.goal == "throughput" or u.label in ("video", "web") or u.heavy or (b.kind and u.label not in ("voip", "gaming"))):
                tin = TIN_INTENT
            rows.append((u, tin, _wants(u)))
        need = N.by_class([u for u, t, _w in rows if t != TIN_INTENT], h.rates)
        plan = decide(h.cfg, h.rates, None, h.boosts, need)
        got, queue = {}, {}
        for i, d in enumerate(("down", "up")):
            want = {t: 0.0 for t in TIN_NAMES}
            for _u, t, w in rows:
                want[t] += w[i]
            how = (plan[d].get("order"), plan[d].get("turns"))
            rate = N.split(h.rates[d], plan[d]["guarantee"], want, *how)
            for t in {t for _u, t, _w in rows}:
                mine = [(k, w[i]) for k, (_u, tt, w) in enumerate(rows) if tt == t]
                for (k, _), g in zip(mine, _share(rate[t], [w for _, w in mine])):
                    got[k, d] = g
                # what the class could get if it had more to send decides how long its packets wait
                room = N.split(h.rates[d], plan[d]["guarantee"], {**want, t: ENDLESS}, *how)[t]
                # calls lower their picture quality to fit, they do not flood the queue
                fits = all(u.label not in ("voip", "gaming") for u, tt, _w in rows if tt == t)
                q, c = queue_model(min(want[t], (0.95 if fits else 1.5) * room), room), h.calib.get((d, t), 1.0)
                queue[t, d] = (q.pct(50) * c, q.pct(99) * c, q.loss)
        out = []
        base = h.path.percentiles((50, 90, 99)) or {50: 20.0, 90: 25.0, 99: 30.0}
        for k, (u, t, w) in enumerate(rows):
            lan = (h.lan.get(u.dev) or Dist([2.0])).percentiles((50, 90, 99))
            wait = [queue[t, "down"][j] + queue[t, "up"][j] for j in (0, 1)]
            lat = {50: base[50] + lan[50] + wait[0], 90: base[90] + lan[90] + (wait[0] + wait[1]) / 2, 99: base[99] + lan[99] + wait[1]}
            gd, gu = got.get((k, "down"), 0.0), got.get((k, "up"), 0.0)
            r = dict(req.get(u.label, {}))
            share = None
            if u.label == "video":                                         # HD needs its rate in both directions
                share = min(gd / max(1.0, w[0]), gu / max(1.0, w[1]))
                r["down_kbit"] = (0.95, 0.25)
            elif u.label == "voip":
                share = min(gd / max(1.0, w[0]), gu / max(1.0, w[1]))
                r["down_kbit"] = (0.98, 0.5)
            elif u.label == "streaming":
                share, r["down_kbit"] = gd, (N.STEP_UP * max(5000.0, min(25000.0, u.down)), 1500.0)
            elif u.label == "bulk":
                share = max(gd, gu)
            elastic = u.label in ("web", "bulk", "streaming")
            loss = h.loss_pct + (0.0 if elastic else 100.0 * max(queue[t, "down"][2], queue[t, "up"][2]))
            s = score(r, lat, loss, share)
            out.append({"dev": u.dev, "device": h.name(u.dev), "label": u.label, "class": TIN_NAMES[t], "qoo": s["qoo"], "grade": grade(s["qoo"]),
                        "worst": s["worst"], "gets_down": round(gd), "gets_up": round(gu), "latency_ms": {p: round(v, 1) for p, v in lat.items()}})
        return out

    @staticmethod
    def changed(h: Home, change: dict) -> Home:
        """The copy with the change made: {"boost": lease request, "use": an app that starts, "pause": device,
        "stop": lease id or device whose boost ends, "config": {dotted key: value}, "rates": a different line}."""
        n = replace(h, rates=dict(h.rates), uses=list(h.uses), boosts=list(h.boosts))
        if "rates" in change:
            n.rates.update({d: float(v) for d, v in change["rates"].items()})
        if "config" in change:
            n.cfg = copy.deepcopy(h.cfg)
            for k, v in change["config"].items():
                C.set_dotted(n.cfg, k, v)
        if "pause" in change:
            n.uses = [u for u in n.uses if u.dev != change["pause"]]
        if "stop" in change:
            n.boosts = [b for b in n.boosts if change["stop"] not in (getattr(b, "id", None), b.target)]
        if "use" in change:
            n.uses.append(N.Use(**{k: v for k, v in change["use"].items() if k in ("dev", "label", "down", "up", "kind", "l4s", "heavy")}))
        if "boost" in change:
            q = change["boost"]
            b = Intent(id="trial", requester="trial", target=q["target"], goal=q.get("goal", "low_latency"), priority=int(q.get("priority", 2)),
                       demand_down_kbit=float(q.get("demand_down_kbit", 3000)), demand_up_kbit=float(q.get("demand_up_kbit", 2000)), devices=list(q.get("devices") or []))
            n.boosts = [copy.copy(x) for x in n.boosts if x.target != b.target and not (b.kind and getattr(x, "kind", None))] + [b]
            cap = n.cfg["intents"]["max_boost_fraction"]
            for d in ("down", "up"):
                w = [float(getattr(x, "priority", 2)) for x in n.boosts]
                g = water_fill([getattr(x, f"demand_{d}_kbit", getattr(x, f"granted_{d}_kbit", 0.0)) for x in n.boosts], w, cap * n.rates[d])
                for x, v in zip(n.boosts, g):
                    setattr(x, f"granted_{d}_kbit", v)
        return n

    @staticmethod
    def trial(h: Home, change: dict, measured: dict | None = None) -> dict:
        """Before and after for every app. verdict: fine | costs (someone notices, nothing important breaks) | harm
        (a call, a game or a boosted device that works now would stop working well)."""
        n = Twin.changed(h, change)
        before = {(a["dev"], a["label"]): a for a in Twin.forecast(h)}
        apps, worse, better = [], [], []
        verdict = "fine"
        for a in Twin.forecast(n):
            b = before.get((a["dev"], a["label"]))
            now = (measured or {}).get((a["dev"], a["label"]), b["qoo"] if b else None)
            then = a["qoo"] if b is None else max(0.0, min(100.0, now + a["qoo"] - b["qoo"]))
            row = {**a, "now": None if now is None else round(now), "then": round(then)}
            apps.append(row)
            if b is None:
                continue
            if then <= now - 10:
                worse.append(row)
                if (a["label"] in PROTECTED or covering(h.boosts, a["dev"], a["label"])) and now >= 60 > then:
                    verdict = "harm"
                elif verdict == "fine":
                    verdict = "costs"
            elif then >= now + 10:
                better.append(row)
        say = lambda r: f"{KIND.get(r['label'], r['label'])} on {r['device']} ({r['now']} → {r['then']})"      # noqa: E731
        parts = []
        if better:
            parts.append("Helps the " + ", the ".join(say(r) for r in better[:3]))
        if worse:
            worse.sort(key=lambda r: (r["label"] not in PROTECTED, r["then"] - r["now"]))
            parts.append(("Would break the " if verdict == "harm" else "Takes from the ") + ", the ".join(say(r) for r in worse[:3]))
        return {"verdict": verdict, "summary": ". ".join(parts) or "Nobody would notice a difference.", "apps": apps, "worse": worse, "better": better}

    # ------------------------------------------------------------------ on the live home
    def home(self) -> Home:
        e = self.eng
        ex = e.xp
        path = [x for x in ex.path.samples]
        lo = min(path) if path else 20.0
        rates = {"down": e.estimator.down.rate, "up": e.estimator.up.rate}
        return Home(cfg=e.outcome.cfg_for(e.cfg), rates=rates, uses=list(e.uses) + e.boosted_uses(), boosts=list(e.active_intents),
                    path=Dist([min(x, lo + 40.0) for x in path] or [lo]), lan=dict(ex.lan), names=e.devices, calib=dict(e.outcome.calib))

    def measured(self) -> dict:
        return {(a["ip"], a["label"]): a["qoo"] for a in self.eng.xp.snapshot.get("apps", []) if a.get("qoo") is not None}

    def ask(self, change: dict) -> dict:
        return Twin.trial(self.home(), change, self.measured())

    # ------------------------------------------------------------------ keeping score
    def note(self, now: float, apps: list[dict], what: str, wait: float = 15.0) -> None:
        self.pending.append({"due": now + wait, "what": what, "then": {(a["dev"], a["label"]): a["then"] for a in apps if a.get("then") is not None}})
        del self.pending[:-10]

    def check(self, now: float, live: list[dict]) -> dict | None:
        """Compare forecasts that are due with what the apps measure now."""
        for p in [p for p in self.pending if now >= p["due"]]:
            self.pending.remove(p)
            q = {(a["ip"], a["label"]): a["qoo"] for a in live if a.get("qoo") is not None}
            errs = [round(abs(q[k] - v)) for k, v in p["then"].items() if k in q]
            if errs:
                r = {"what": p["what"], "errors": errs}
                self.scores.append(r)
                return r
        return None

    def info(self) -> dict:
        es = sorted(x for r in self.scores for x in r["errors"])
        mid = (es[(len(es) - 1) // 2] + es[len(es) // 2]) / 2 if es else None
        return {"checked": len(self.scores), "median_error": mid}
