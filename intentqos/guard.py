"""The guard: nothing at home talks to networks known to be run by criminals.

Two public lists of such networks (The Spamhaus Project's DROP, abuse.ch's Feodo Tracker) are fetched once a day and
blocked in a firewall table of our own; the household hears which device tried. A hijacked camera or TV box is found
this way without looking into anybody's traffic: only the address is compared. Off until somebody switches it on.
The lists are other people's work, so they are checked before use: they can never block the home, the router's own
servers, or more than a sliver of the internet.
"""
from __future__ import annotations

import ipaddress
import json
import os
import random
import time
import urllib.request

LISTS = {"The Spamhaus Project": ("https://www.spamhaus.org/drop/drop_v4.json", "https://www.spamhaus.org/drop/drop_v6.json"),
         "abuse.ch Feodo Tracker": ("https://feodotracker.abuse.ch/downloads/ipblocklist_recommended.txt",)}
CREDIT = "Lists: DROP (c) The Spamhaus Project, www.spamhaus.org; Feodo Tracker, abuse.ch"
NEVER = [ipaddress.ip_network(x) for x in ("0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12", "192.168.0.0/16", "224.0.0.0/3",
                                           "1.1.1.0/24", "1.0.0.0/24", "8.8.8.0/24", "8.8.4.0/24", "9.9.9.0/24", "::/8", "fc00::/7", "fe80::/10", "ff00::/8",
                                           "2606:4700:4700::/48", "2001:4860:4860::/48", "2620:fe::/48")]
MOST = {4: 0.02 * 2 ** 32, 6: 0.0005 * 2 ** 128}                   # more than this much of the internet is not a list of criminals
SETS = """table inet iq_guard
delete table inet iq_guard
table inet iq_guard {
  set bad4 { type ipv4_addr; flags interval; auto-merge; %s }
  set bad6 { type ipv6_addr; flags interval; auto-merge; %s }
  set hit4 { type ipv4_addr . ipv4_addr; size 512; flags dynamic,timeout; timeout 1h; }
  set hit6 { type ipv6_addr . ipv6_addr; size 512; flags dynamic,timeout; timeout 1h; }
  chain forward { type filter hook forward priority -10; policy accept;
    iifname "%s" ip daddr @bad4 update @hit4 { ip saddr . ip daddr } counter reject
    iifname "%s" ip6 daddr @bad6 update @hit6 { ip6 saddr . ip6 daddr } counter reject
  }
}
"""


def parse(text: str) -> list:
    """Networks in a list: one address or network a line, or one JSON object a line with a "cidr"."""
    out = []
    for line in text.splitlines()[:20000]:
        line = line.split("#")[0].split(";")[0].strip()
        try:
            if line.startswith("{"):
                line = json.loads(line).get("cidr", "")
            if line:
                out.append(ipaddress.ip_network(line, strict=False))
        except (ValueError, AttributeError):
            continue
    return out


def _fetch(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "IntentQoS"})
    with urllib.request.urlopen(req, timeout=30) as r:             # nosec B310 -- https addresses from LISTS or the router's settings
        return r.read(2 << 20).decode("utf-8", "replace")


class Guard:
    def __init__(self, cfg: dict, lan: str, run, fetch=_fetch, emit=lambda *a: None, name=lambda ip: ip, wall=time.time):
        self.c, self.lan, self.run, self.fetch, self.emit, self.name, self.wall = cfg["guard"], lan, run, fetch, emit, name, wall
        self.on = bool(self.c["enabled"])
        self.path = os.path.join(cfg["data"]["dir"], "guard.json")
        self.nets: list[str] = []
        self.updated = 0.0
        self.due = 0.0
        self.in_place = False
        self.stopped: list[dict] = []                               # newest first
        self.told: dict[tuple, float] = {}
        self.keep = NEVER + [ipaddress.ip_network(x) for x in cfg["estimator"]["reflectors"]]

    def step(self) -> None:
        if not self.on:
            if self.in_place:
                self.run(["nft", "delete", "table", "inet", "iq_guard"])
                self.in_place = False
            return
        t = self.wall()
        if not self.nets:
            self._load()
        if t >= self.due and t - self.updated >= 20 * 3600:
            self._update(t)
        if self.nets and not self.in_place:
            self._apply()
        if self.in_place:
            self._listen(t)

    # ------------------------------------------------------------------ the lists
    def _update(self, t: float) -> None:
        nets, missing = [], []
        for who, urls in LISTS.items():
            for u in self.c.get("urls") or urls:
                try:
                    nets += parse(self.fetch(u))
                except (OSError, ValueError):
                    missing.append(who)
        self.due = t + (24 + 2 * random.random()) * 3600 if not missing else t + 3600     # nosec B311 -- spreads the homes over the day
        if missing:
            return                                                  # (half a list would unblock the other half)
        good = [n for n in nets if not any(n.version == k.version and n.overlaps(k) for k in self.keep)]
        for v in (4, 6):
            if sum(n.num_addresses for n in good if n.version == v) > MOST[v]:
                self.emit("guard", "today's list of criminal networks was refused: it would block far too much; the last one stays", "warn")
                return
        if not good:
            return
        self.nets, self.updated = sorted({str(n) for n in good}), t
        self._save()
        self._apply()

    def _apply(self) -> None:
        by = {v: ", ".join(n for n in self.nets if (":" in n) == (v == 6)) for v in (4, 6)}
        el = {v: f"elements = {{ {x} }}" if x else "" for v, x in by.items()}
        self.run(["nft", "-f", "-"], SETS % (el[4], el[6], self.lan, self.lan))
        self.in_place = True

    def _save(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            with open(self.path, "w") as f:
                json.dump({"updated": self.updated, "nets": self.nets}, f)
        except OSError:
            pass

    def _load(self) -> None:
        try:
            with open(self.path) as f:
                d = json.load(f)
            self.nets, self.updated = [str(ipaddress.ip_network(n)) for n in d["nets"]], float(d["updated"])
        except (OSError, ValueError, KeyError, TypeError):
            pass

    # ------------------------------------------------------------------ who tried
    def _listen(self, t: float) -> None:
        for s in ("hit4", "hit6"):
            try:
                doc = json.loads(self.run(["nft", "-j", "list", "set", "inet", "iq_guard", s]) or "{}")
            except ValueError:
                continue
            for x in doc.get("nftables", []):
                for e in (x.get("set") or {}).get("elem", []):
                    try:
                        ip, to = e["elem"]["val"]["concat"]
                    except (KeyError, TypeError, ValueError):
                        continue
                    if t - self.told.get((ip, to), -1e12) < 86400:
                        continue
                    self.told[ip, to] = t
                    who = self.name(ip)
                    self.stopped.insert(0, {"t": round(t), "device": who, "address": to})
                    del self.stopped[50:]
                    self.emit("guard", f"{who} tried to reach {to}, a network known to be run by criminals; it was stopped. If nobody at home did that on purpose, "
                                       f"switch {who} off and update or replace it", "warn")
        self.told = {k: v for k, v in self.told.items() if t - v < 86400}

    def info(self) -> dict:
        return {"enabled": self.on, "networks": len(self.nets), "updated": round(self.updated), "stopped": self.stopped[:20], "credit": CREDIT}
