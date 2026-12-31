"""Quality Attenuation (ΔQ) for the home: delay distributions that add up along the path.

ΔQ (Broadband Forum TR-452) describes the quality a network takes away as a distribution of delay
plus a probability of loss. Its useful property is composition: the ΔQ of a path is the convolution
of the ΔQs of its parts. For a home that gives three parts the router can see separately:

    ΔQ(app) = ΔQ(LAN: Wi-Fi or cable) ⊕ ΔQ(our queue for the app's tin) ⊕ ΔQ(internet path)

and each can be split further into G (fixed: distance), S (size: serialisation) and V (variable:
queueing). That split is what tells "home, our shaper or the ISP?" apart, and composition is what
lets the controller predict an app's latency for a plan it has not applied yet (outcome.py).

Distributions are kept as bounded reservoirs of samples in milliseconds. To add two of them up, each is read at 13
points, finer towards the tail, because the 99th percentile decides; all 169 sums with their weights are the answer.
(Against sums of 60,000 random draws: 0.8 % off at the median, 1.4 % at the 99th percentile on average. The 400 random
draws this replaced were 1.0 % and 4.7 % off, took twice as long, and were half of the engine's work.)
"""
from __future__ import annotations

import math
from bisect import bisect_left
from itertools import accumulate

_WEIGHTS = (0.15,) * 5 + (0.075, 0.075, 0.04, 0.03, 0.01, 0.01, 0.005, 0.005)
_MIDS = tuple(end - w / 2 for end, w in zip(accumulate(_WEIGHTS), _WEIGHTS))             # the middle of each slice
_PRODUCTS = tuple(w * u for w in _WEIGHTS for u in _WEIGHTS)                              # the weights of all 169 sums
_WAITS = tuple(-math.log(1.0 - (k + 0.5) / 64) for k in range(64))                        # an exponential's quantiles


class Dist:
    """An empirical delay distribution (ms) with a loss probability."""
    __slots__ = ("samples", "loss", "cap", "rev", "_points")

    def __init__(self, samples=None, loss: float = 0.0, cap: int = 256):
        self.cap = cap
        self.samples: list[float] = list(samples or [])[-cap:]
        self.loss = max(0.0, min(1.0, loss))
        self.rev = 0                       # counts changes, so that others can keep what they made of it
        self._points: tuple = (-1, None)

    def add(self, x: float, n: int = 1) -> None:
        self.extend([float(x)] * max(1, n))

    def extend(self, xs) -> None:
        s = self.samples
        s.extend(xs)
        if len(s) > self.cap:
            del s[:len(s) - self.cap]
        self.rev += 1

    def points(self) -> list[float]:
        """The distribution at the 13 points."""
        if self._points[0] != self.rev:
            s = sorted(self.samples)
            n = len(s)
            self._points = (self.rev, [s[int(m * n)] for m in _MIDS])
        return self._points[1]

    def __len__(self) -> int:
        return len(self.samples)

    def pct(self, p: float) -> float | None:
        if not self.samples:
            return None
        s = sorted(self.samples)
        k = min(len(s) - 1, max(0, int(round(p / 100.0 * (len(s) - 1)))))
        return s[k]

    def percentiles(self, ps=(50, 90, 99)) -> dict[int, float]:
        if not self.samples:
            return {}
        s, m = sorted(self.samples), len(self.samples) - 1          # one sort for all of them
        return {p: s[min(m, max(0, int(round(p / 100.0 * m))))] for p in ps}

    def gsv(self, size_ms: float = 0.0) -> dict:
        """G = the floor (minimum, less the size part), S = serialisation, V = what queueing adds above the floor."""
        if not self.samples:
            return {"g": None, "s": round(size_ms, 3), "v_p50": None, "v_p99": None, "loss": round(self.loss, 4)}
        lo = min(self.samples)
        return {"g": round(max(0.0, lo - size_ms), 2), "s": round(size_ms, 3),
                "v_p50": round(self.pct(50) - lo, 2), "v_p99": round(self.pct(99) - lo, 2), "loss": round(self.loss, 4)}

    @staticmethod
    def point(x: float, loss: float = 0.0) -> "Dist":
        return Dist([x], loss)


class Sum:
    """What a path adds up to: sorted delays and, for each, the share of packets that wait no longer."""
    __slots__ = ("values", "upto", "loss")

    def __init__(self, a: list[float], b: list[float], loss: float):
        pairs = sorted(zip([x + y for x in a for y in b], _PRODUCTS))
        self.values = [v for v, _w in pairs]
        self.upto = list(accumulate([w for _v, w in pairs]))
        self.loss = loss

    def __len__(self) -> int:
        return len(self.values)

    def _at(self, share: float) -> float:
        return self.values[min(len(self.values) - 1, bisect_left(self.upto, share * self.upto[-1]))]

    def pct(self, p: float) -> float:
        return self._at(p / 100.0)

    def percentiles(self, ps=(50, 90, 99)) -> dict[int, float]:
        return {p: self._at(p / 100.0) for p in ps}

    def points(self) -> list[float]:
        return [self._at(m) for m in _MIDS]


def compose(*parts: "Dist | Sum | None") -> "Dist | Sum":
    """ΔQ of a path = sum of independent parts (convolution), losses combine as 1 - prod(1 - l)."""
    parts = [p for p in parts if p is not None and len(p)]
    if not parts:
        return Dist()
    out = parts[0]
    for p in parts[1:]:
        out = Sum(out.points(), p.points(), 1.0 - (1.0 - out.loss) * (1.0 - p.loss))
    return out


def queue_model(demand_kbit: float, service_kbit: float, pkt_bytes: float = 1000.0, aqm_target_ms: float = 5.0,
                n: int = 64) -> Dist:
    """Predicted queueing delay of one tin: M/D/1 waiting time below saturation, the AQM's standing-queue
    target (and drops) above it. A model, calibrated against measured tin delays in outcome.py."""
    if service_kbit <= 0:
        return Dist([1000.0] * n, 1.0)
    svc_ms = pkt_bytes * 8.0 / service_kbit             # one packet's serialisation at the service rate
    rho = demand_kbit / service_kbit
    if rho < 0.98:
        mean_wait = svc_ms * rho / (2.0 * (1.0 - rho))  # M/D/1 mean waiting time
        # exponential-ish tail around that mean: deterministic quantiles, no randomness
        waits = _WAITS if n == 64 else [-math.log(1.0 - (k + 0.5) / n) for k in range(n)]
        return Dist([svc_ms + mean_wait * w for w in waits], 0.0, cap=n)
    loss = max(0.0, 1.0 - 1.0 / rho) if rho > 1.0 else 0.0
    qs = [(k + 0.5) / n for k in range(n)]
    return Dist([svc_ms + aqm_target_ms * (0.5 + q) for q in qs], loss, cap=n)
