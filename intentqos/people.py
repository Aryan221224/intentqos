"""Is anybody home? Phones are the best sign: they go where their people go.

A phone counts as home while it is on the Wi-Fi, answers on the network or sends anything. When every known phone has
been gone for a quarter of an hour, nobody is home. Then cameras are treated as live video (their pictures matter
most now) and a device that has never been here before is reported.

This never leaves the router: not the answer, not the times, not in the health report to the provider.
"""
from __future__ import annotations

import socket

GONE_S = 900.0
FORGET_S = 14 * 86400.0          # a phone not seen for two weeks was sold or lost: it no longer counts


class Presence:
    def __init__(self):
        self.last: dict[str, float] = {}
        self.away: bool | None = None                 # None: no phone known, no idea

    def update(self, now: float, phones: list[str], seen: set) -> bool | None:
        for p in phones:
            if p in seen:
                self.last[p] = now
        known = [self.last[p] for p in phones if p in self.last and now - self.last[p] < FORGET_S]
        self.away = None if not known else all(now - t > GONE_S for t in known)
        return self.away

    def missing(self, now: float, phones: list[str], seen: set) -> list[str]:
        """Phones to look for: known, not seen just now."""
        return [p for p in phones if p not in seen and now - self.last.get(p, now) < 2 * GONE_S]


def nudge(ip: str) -> None:
    """One empty packet, so that the router asks the network "who has this address?": a phone that is here answers."""
    try:
        s = socket.socket(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_DGRAM)
        s.setblocking(False)
        s.sendto(b"", (ip, 9))
        s.close()
    except OSError:
        pass
