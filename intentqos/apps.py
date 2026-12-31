"""Which app is this? Named by who owns the server's address, the port, and the kind of traffic. Nothing is read:
no names, no web addresses, no DNS questions, no content.

`models/apps.json` lists the address blocks of the big apps (scripts/build_apps.py makes it from public routing data
and the address lists Microsoft and Google publish for meetings). It serves two purposes:

* people see "Zoom" or "Netflix" instead of "video call" and "streaming",
* it corrects the classifier where the packet pattern alone is ambiguous: what comes from Netflix is a film even while
  the player fills its buffer at full speed, and what comes from Steam at full speed is a download.

What a shared cloud (Amazon, Akamai, Cloudflare) or a cache inside the provider's network serves has no name here.
"""
from __future__ import annotations

import json
import socket

CALLS = ("voip", "video")
MEETINGS = ("teams", "meet", "zoom", "webex", "ringcentral", "8x8", "telegram")
GAMES = ("riot", "blizzard", "roblox", "garena", "krafton", "epic", "supercell", "nintendo", "ea", "tencent")
FILMS = ("netflix", "disney", "hulu", "youtube")
STUN = range(3478, 3498)                                  # where calls meet their relays (Meet, WhatsApp, FaceTime, Teams)
FACETIME = tuple(STUN) + tuple(range(16384, 16403))
MEET = (3478,) + tuple(range(19302, 19310))
STEAM_GAME = tuple(range(27000, 27201)) + (4379, 4380)

TITLE = {("google", "voip"): "Google Meet", ("google", "video"): "Google Meet", ("google", "streaming"): "YouTube",
         ("meta", "voip"): "WhatsApp or Messenger call", ("meta", "video"): "WhatsApp or Messenger call",
         ("meta", "streaming"): "Instagram or Facebook video", ("microsoft", "voip"): "Microsoft Teams", ("microsoft", "video"): "Microsoft Teams",
         ("microsoft", "gaming"): "Xbox", ("apple", "voip"): "FaceTime", ("apple", "video"): "FaceTime", ("telegram", "voip"): "Telegram call",
         ("telegram", "video"): "Telegram call", ("steam", "bulk"): "Steam download", ("playstation", "bulk"): "PlayStation download"}


class AppNames:
    def __init__(self, path: str):
        self.path, self.made = path, ""
        self.names: dict[str, str] = {}
        self.nets: dict[int, dict[int, dict[int, str]]] = {4: {}, 6: {}}      # version -> prefix length -> network -> owner
        self.seen: dict[str, str | None] = {}
        try:
            with open(path) as f:
                d = json.load(f)
            for k, o in d["owners"].items():
                self.names[k] = o["name"]
                for v in (4, 6):
                    for b in o["v4" if v == 4 else "v6"]:
                        ip, n = b.split("/")
                        self.nets[v].setdefault(min(int(n), 32 if v == 4 else 64), {}).setdefault(self._int(ip)[1] >> ((32 if v == 4 else 64) - min(int(n), 32 if v == 4 else 64)), k)
            self.made = d.get("made", "")
        except (OSError, ValueError, KeyError, TypeError):
            self.names, self.nets = {}, {4: {}, 6: {}}                        # without the list everything else still works
        self.lens = {v: sorted(t, reverse=True) for v, t in self.nets.items()}

    @staticmethod
    def _int(ip: str) -> tuple[int, int]:
        """(version, address as a number; the first half of an IPv6 address)."""
        if ":" in ip:
            return 6, int.from_bytes(socket.inet_pton(socket.AF_INET6, ip)[:8], "big")
        return 4, int.from_bytes(socket.inet_aton(ip), "big")

    def owner(self, ip: str) -> str | None:
        """Whose server is this? The smallest known block that holds the address decides."""
        if ip in self.seen:
            return self.seen[ip]
        out = None
        try:
            v, a = self._int(ip)
            bits = 32 if v == 4 else 64
            out = next((k for n in self.lens[v] if (k := self.nets[v][n].get(a >> (bits - n)))), None)
        except (OSError, ValueError):
            pass
        if len(self.seen) > 4096:
            self.seen.clear()
        self.seen[ip] = out
        return out

    def name(self, ip: str, proto: int, port: int, label: str | None) -> str | None:
        k = self.owner(ip)
        if k is None:
            return None
        if k == "google" and proto == 17 and port in MEET:
            return "Google Meet"
        return TITLE.get((k, label)) or self.names[k]

    def expect(self, owner: str | None, proto: int, port: int, down: float, up: float) -> str | None:
        """What traffic of this owner must be: a label, "call" (voice or video, by its rate), or None (no idea).
        Rates in kbit/s, averaged over seconds."""
        if owner is None:
            return None
        udp = proto == 17
        if owner in MEETINGS:
            return "call" if udp else None
        if udp and (owner in ("google",) and port in MEET or owner == "meta" and port in STUN or owner == "apple" and port in FACETIME
                    or owner == "microsoft" and port in range(3478, 3482)):
            return "call"
        if owner == "geforcenow":
            return "gaming" if udp else None
        if owner == "steam":
            return "gaming" if udp and port in STEAM_GAME else "bulk" if down > 3000 else None
        if owner in GAMES:
            return "gaming" if udp and down < 3000 else "bulk" if down > 3000 else None
        if owner in ("playstation", "dropbox") and max(down, up) > 3000:
            return "bulk"
        if owner in FILMS and down > 800:
            return "streaming"
        return None
