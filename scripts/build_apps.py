#!/usr/bin/env python3
"""Make models/apps.json: which big apps own which internet addresses.

    python3 scripts/build_apps.py [--cache DIR]

The router names an app by the owner of the server's address (never by reading names or content). Sources:
  * address blocks per network: github.com/ipverse/as-ip-blocks (CC0, updated daily from the public routing tables),
  * meeting servers: the lists Microsoft (Teams, endpoint set 11) and Google (Meet) publish for administrators.
Apps served from a cache inside the provider's own network (often Netflix and YouTube) cannot be named this way; the
traffic pattern still sorts them into the right class.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
URL = "https://raw.githubusercontent.com/ipverse/as-ip-blocks/master/as/{}/aggregated.json"
# id: (name, network numbers, extra address blocks). Extra blocks win over a bigger owner's (Teams inside Microsoft).
OWNERS = {
    "teams": ("Microsoft Teams", [], ["52.112.0.0/14", "52.122.0.0/15", "2603:1063::/38"]),
    "meet": ("Google Meet", [], ["74.125.250.0/24", "74.125.247.128/32", "142.250.82.0/24", "2001:4860:4864:5::/64", "2001:4860:4864:6::/64"]),
    "netflix": ("Netflix", [2906, 40027, 55095], []),
    "youtube": ("YouTube", [36040, 43515], []),
    "google": ("Google", [15169], []),
    "meta": ("WhatsApp, Instagram or Facebook", [32934, 63293, 54115, 11917], []),
    "microsoft": ("Microsoft", [8075, 8068, 8069, 12076], []),
    "zoom": ("Zoom", [30103], []),
    "webex": ("Webex", [13445], []),
    "ringcentral": ("RingCentral", [40627], []),
    "8x8": ("8x8", [13896, 32308], []),
    "steam": ("Steam", [32590], []),
    "riot": ("Riot Games", [6507], []),
    "blizzard": ("Blizzard", [57976], []),
    "playstation": ("PlayStation", [33353, 25562, 11795, 397077], []),
    "roblox": ("Roblox", [22697], []),
    "nintendo": ("Nintendo", [11278], []),
    "ea": ("EA games", [19541, 22220], []),
    "garena": ("Garena", [133151, 58521], []),
    "krafton": ("Krafton games", [18321], []),
    "epic": ("Epic Games", [395701, 393326, 207870, 207845, 200126], []),
    "supercell": ("Supercell", [212916], []),
    "geforcenow": ("GeForce NOW", [20347, 50889, 38564], []),
    "tencent": ("Tencent", [132203, 133478], []),
    "disney": ("Disney", [11251], []),
    "hulu": ("Hulu", [23286], []),
    "apple": ("Apple", [714, 6185], []),
    "telegram": ("Telegram", [62041, 62014, 59930, 44907, 211157], []),
    "tiktok": ("TikTok", [138699, 396986], []),
    "x": ("X", [13414], []),
    "dropbox": ("Dropbox", [19679], []),
}


def fetch(asn: int, cache: str) -> dict:
    path = os.path.join(cache, f"{asn}.json")
    if not os.path.isfile(path):
        r = subprocess.run(["curl", "-sSf", "-m", "60", "-o", path, URL.format(asn)], capture_output=True, text=True)
        if r.returncode:
            raise SystemExit(f"network {asn}: {r.stderr.strip()}")
    with open(path) as f:
        return json.load(f)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cache", default=os.path.join(ROOT, "data", "apps-cache"))
    a = ap.parse_args()
    os.makedirs(a.cache, exist_ok=True)
    owners, n = {}, 0
    for k, (name, asns, extra) in OWNERS.items():
        nets: dict[int, list] = {4: [], 6: []}
        for b in extra:
            x = ipaddress.ip_network(b)
            nets[x.version].append(x)
        for asn in asns:
            p = fetch(asn, a.cache)["prefixes"]
            for v, key in ((4, "ipv4"), (6, "ipv6")):
                nets[v] += [ipaddress.ip_network(b) for b in p[key]]
        for v in nets:
            nets[v] = [str(x) for x in ipaddress.collapse_addresses(nets[v])]
            n += len(nets[v])
        if nets[4] or nets[6]:
            owners[k] = {"name": name, "v4": nets[4], "v6": nets[6]}
    out = os.path.join(ROOT, "models", "apps.json")
    with open(out, "w") as f:
        json.dump({"made": time.strftime("%Y-%m-%d"), "source": "ipverse/as-ip-blocks (CC0); Teams and Meet address lists of Microsoft and Google", "owners": owners}, f, separators=(",", ":"))
    print(f"{out}: {len(owners)} owners, {n} address blocks, {os.path.getsize(out)} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
