#!/usr/bin/env python3
"""The results table of README.md and docs/JUDGES.md, made from the measured medians.

    python3 scripts/headline.py            # print it
    python3 scripts/headline.py --write    # put it between the <!-- results --> marks of both files
"""
from __future__ import annotations

import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESULTS = "results-2.1"
FILES = ("README.md", "docs/JUDGES.md")
ARMS = [("noqos", "No QoS"), ("sqm", "SQM (CAKE)"), ("autorate", "cake-autorate"), ("adaptive_v2", "IntentQoS 2.0"), ("adaptive_ml", "IntentQoS 2.1")]
PICK = [  # scenario, metric, what it is in the home, unit
    ("s6_everyone", "audio_down.owd_p99", "**Everybody at once** (call, game, two 4K TVs, browsing, torrent, backup): worst delay of the call", "ms"),
    ("s6_everyone", "tv_mean_bitrate_mbps", "picture on the TVs", "Mbit/s"),
    ("s6_everyone", "browse.page_load_ms_p95", "a slow web page opens in", "ms"),
    ("s6_everyone", "torrent.goodput_mbps", "what gives way: the torrent", "Mbit/s"),
    ("s2_wan_drop", "recovery_s", "**The line falls to a fifth** in the middle of a call: until the call is good again", "s"),
    ("s2_wan_drop", "audio_down_settled.owd_p99", "worst delay from then on, what you hear", "ms"),
    ("s2_wan_drop", "audio_up_settled.owd_p99", "worst delay from then on, what the others hear", "ms"),
    ("s2_wan_drop", "tv_stream.rebuffer_s", "the TV stands still for", "s"),
    ("s8_line_back", "download_back_s", "**The line gets its speed back**: until the download has it too", "s"),
    ("s10_slow_evening", "audio_down_settled.owd_p99", "**The line is slow and nobody loads it** (one film, one call, one game): worst delay of the call", "ms"),
    ("s11_unsteady_line", "audio_down.owd_p99", "**The line is never the same for long** (a Wi-Fi that others share, a mobile network): worst delay of the call, what you hear", "ms"),
    ("s11_unsteady_line", "audio_up.owd_p99", "what the others hear", "ms"),
    ("s11_unsteady_line", "download_alone_share_pct", "how much of the line a download gets", "%"),
    ("s7_cloudgame", "game_frames.late_pct", "**A cloud game** beside a call, a 4K TV and a torrent: pictures that come too late", "%"),
    ("s1_iso_during_call", "audio_down.owd_p99", "**A big download** during a call: worst delay of the call", "ms"),
    ("s1_iso_during_call", "iso_download.goodput_mbps", "speed of the download", "Mbit/s"),
]


def num(v: float | None, path: str = "") -> str:
    """A median as people read it. The recovery is measured until the run ends: half a minute means never."""
    if v is None:
        return "–"
    if path == "recovery_s" and v >= 30:
        return "never"
    return f"{v:,.0f}" if abs(v) >= 9.95 or abs(v) < 0.05 else f"{v:.1f}"


def table(summary: dict) -> str:
    out = ["| | " + " | ".join(n for _, n in ARMS) + " |", "|---|" + "---|" * len(ARMS)]
    for sc, path, label, unit in PICK:
        m = next((x for x in summary.get(sc, {}).get("metrics", []) if x["path"] == path), None)
        if m is None:
            continue
        cells = [num((m["arms"].get(a) or {}).get("median"), path) for a, _ in ARMS]
        cells[-1] = f"**{cells[-1]}**"
        out.append(f"| {label} ({unit}) | " + " | ".join(cells) + " |")
    return "\n".join(out)


def measured() -> dict:
    with open(os.path.join(ROOT, RESULTS, "summary.json"), encoding="utf-8") as f:
        return json.load(f)


MARKS = re.compile(r"(<!-- results -->\n).*?(\n<!-- /results -->)", re.S)


def main() -> int:
    t = table(measured())
    if "--write" not in sys.argv:
        print(t)
        return 0
    for name in FILES:
        p = os.path.join(ROOT, name)
        with open(p, encoding="utf-8") as f:
            s = f.read()
        if not MARKS.search(s):
            print(f"{name}: no <!-- results --> marks")
            return 1
        with open(p, "w", encoding="utf-8") as f:
            f.write(MARKS.sub(lambda m: m[1] + t + m[2], s, count=1))
        print(f"wrote {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
