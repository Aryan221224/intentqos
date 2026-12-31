"""What one connection cannot show, the device's other connections do.

The classifier judges each connection by its own packets. That goes wrong in ways a person would not: three of a
torrent's thirty connections look like films, a TV that fills its buffer looks like a download. Here the labels are
settled per device before they decide anything:

* **many busy connections at once** from one device are one big download (a torrent, a game launcher, a sync),
* **connections to the same server and port** are one app: the majority label counts,
* **a TV streams**: what looks like a download on a device known to be a TV is a player filling its buffer.

* **the address tells**: what comes from a meeting service's servers is a call, from a film service a film, from a game
  store at full speed a download (apps.py: who owns the address, nothing is read),
* **sixty pictures a second and a controller in hand**: a steady stream of large frames one way and small, frequent
  packets the other is a game played in the cloud. It is treated like a video call, because it is one with a joystick,
* **a camera is live video while nobody is home**, and an ordinary upload otherwise,
* **a small stream beside a video call, from the same server, is its sound** and not a game.

* **a download does not pause**: a connection that rests between bursts is somebody reading pages (small bursts) or
  a player topping up its buffer (large ones), however fast the bursts are; and 25 MB without a pause are more than
  any page.

Calls, other games, and anything the household labelled itself are never touched.
"""
from __future__ import annotations

import collections
import functools
import ipaddress

ELASTIC = ("streaming", "web", "bulk")
MANY, FEW, HOLD_S = 8, 4, 20.0             # a swarm starts at 8 busy connections and ends below 4 (or after 20 s of fewer than 8)
BUSY_KBIT, OLD_S = 100.0, 4.0
CALLS = ("voip", "video")
TV_KBIT = 2000.0                           # more than menus and preview pictures need
HEAVY = 3000.0                             # kbit/s: a game that receives more than this is a video stream
SOUND = 300.0                              # kbit/s: the sound of a call never needs more
PAGE = 25e6                                # bytes: no page is as big as that


@functools.lru_cache(maxsize=4096)
def _net(ip: str) -> str:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    return str(ipaddress.ip_network(f"{ip}/{24 if a.version == 4 else 48}", strict=False))


def rests(f) -> str | None:
    """None for a connection that keeps going; else what its bursts look like: "web" or "streaming"."""
    b = [w.by_dn + w.by_up for w in getattr(f, "hist", ())]
    if len(b) < 4:
        return None
    peak = max(b)
    on = [x > 0.05 * peak for x in b]
    if peak < 20_000 or on.count(False) < 0.35 * len(b):
        return None
    bursts = sum(1 for i, x in enumerate(on) if x and (i == 0 or not on[i - 1]))
    return "streaming" if sum(b) / max(1, bursts) > 1.2e6 else "web"


def cloud_game(f) -> bool:
    """Is somebody playing a game that runs on a server? Large frames 24 times a second or more, steadily, and the
    player's small input packets the other way. (Films pause, downloads have no frames, calls are smaller.)"""
    h = list(getattr(f, "hist", ()))[-10:]
    if f.proto != 17 or f.key[4] == 443 or len(h) < 8:
        return False
    down, pk_up, by_up = sum(w.by_dn for w in h), sum(w.pk_up for w in h), sum(w.by_up for w in h)
    kbit = down * 8 / 1000.0 / (0.5 * len(h))
    low = 1000.0 if f.meta.get("heavy") else 4500.0          # a menu or a loading screen sends much less
    return (kbit >= low and sum(getattr(w, "fr_dn", 0) >= 12 for w in h) >= 0.8 * len(h)
            and pk_up >= 10 * len(h) and by_up < 350 * pk_up)


class HouseSense:
    def __init__(self, rate, port=lambda f: f.key[4], owner=lambda ip: None, expect=lambda *a: None):
        self.rate, self.port, self.owner, self.expect = rate, port, owner, expect
        self.away = False                      # nobody is home (presence.py)
        self.swarm: dict[str, float] = {}      # device -> last time it had many busy connections
        self.moved = 0

    def _set(self, d, label: str, why: str) -> None:
        if d.committed != label:
            d.committed, d.source = label, why
            self.moved += 1

    def _known(self, f, d, kind) -> None:
        """What the address, the frames or the device says about one connection."""
        if "owner" not in f.meta:
            f.meta["owner"] = self.owner(f.remote_ip)
        u, dn = self.rate(f)
        label = d.committed or d.label
        want = self.expect(f.meta["owner"], f.proto, self.port(f), dn, u)
        if want == "call":
            want = label if label in CALLS else "video" if max(u, dn) > 200 else "voip"
        why = "address"
        if want is None and cloud_game(f):
            want, why = "gaming", "sixty frames a second"
        if want is None and self.away and u > max(100.0, dn) and kind(f.dev) == "camera":
            want, why = "video", "a camera while nobody is home"
        if want:
            self._set(d, want, why)
        heavy = f.meta.get("heavy", False)
        f.meta["heavy"] = (d.committed or d.label) == "gaming" and dn > (0.3 if heavy else 1.0) * HEAVY

    def settle(self, flows: list, decisions: dict, kind, now: float) -> None:
        by: dict[str, list] = collections.defaultdict(list)
        for f in flows:
            d = decisions.get(f.id())
            if d is not None and d.source != "user":
                self._known(f, d, kind)
                if d.source == "address":
                    continue                       # what the address says needs no majority
            if d is not None and d.source != "user" and (d.committed or d.label) in ELASTIC:
                r = rests(f) if (d.committed or d.label) == "bulk" else None
                if r:                              # (also while it rests: the next page must not start among the downloads)
                    self._set(d, r, "it pauses")
                elif d.committed == "web" and d.label == "bulk" and sum(w.by_dn + w.by_up for w in getattr(f, "hist", ())) > PAGE and not rests(f):
                    self._set(d, "bulk", "more than any page")
                u, dn = self.rate(f)
                if max(u, dn) >= BUSY_KBIT and now - f.first >= OLD_S:
                    by[f.dev].append((f, d))
        label = lambda f: (d.committed or d.label) if (d := decisions.get(f.id())) is not None else None                 # noqa: E731
        calls = {(f.dev, f.remote_ip) for f in flows if label(f) == "video"}
        for f in flows if calls else ():
            if label(f) == "gaming" and (f.dev, f.remote_ip) in calls and decisions[f.id()].source != "user" and max(self.rate(f)) < SOUND:
                self._set(decisions[f.id()], "voip", "beside a video call")
        for dev, xs in by.items():
            if len(xs) >= MANY:
                self.swarm[dev] = now
            if dev in self.swarm and len(xs) >= FEW and now - self.swarm[dev] < HOLD_S:
                for _f, d in xs:
                    self._set(d, "bulk", "many connections")
                continue
            groups: dict[tuple, list] = collections.defaultdict(list)
            for f, d in xs:
                groups[_net(f.remote_ip), self.port(f)].append(d)
            for ds in groups.values():
                if len(ds) >= 3:
                    lab, n = collections.Counter(d.committed or d.label for d in ds).most_common(1)[0]
                    if n >= 0.6 * len(ds):
                        for d in ds:
                            self._set(d, lab, "same server")
            if kind(dev) == "tv":
                for f, d in xs:
                    u, dn = self.rate(f)
                    if dn > u and ((d.committed or d.label) == "bulk" or (d.committed or d.label) == "web" and dn > TV_KBIT):
                        self._set(d, "streaming", "it is a TV")
        for dev in [d for d, t in self.swarm.items() if now - t > HOLD_S]:
            del self.swarm[dev]
