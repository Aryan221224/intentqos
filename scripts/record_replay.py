#!/usr/bin/env python3
"""Record a live testbed session for the console's replay mode.

Needs the lab server (sudo make lab). Plays a scripted household evening -- a video call, an ISO
download, a cloud backup, three TVs, a game, a link drop to 20/5 Mbit/s, a work-call lease, the
link coming back -- and captures one engine snapshot per second, plus "will it work now?" for every
device, the history, system info, setup check, model report, kernel state and experiment results.

    python3 scripts/record_replay.py --out results/replay.json [--seconds 150]
    python3 scripts/ui_preview.py --port 8099 &
    python3 scripts/record_replay.py --out results/replay.json --example http://127.0.0.1:8099
    python3 scripts/record_replay.py --out results/replay.json --experiments      # after new results: no lab needed
    python3 scripts/build_replay.py results/replay.json docs/console-replay.html

Two and a half minutes in a network without Wi-Fi hold no day to look back on. --example adds that to a
recording: the diary of a day, the router's own readings, the Wi-Fi, who is at home, and answers to
questions, computed by the real engine from pretended traffic (scripts/ui_preview.py).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.request

BASE = "http://127.0.0.1:8090"


def call(method: str, path: str, body: dict | None = None, timeout: float = 8.0):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return json.loads(e.read() or b"{}")


NAMES = {"192.168.50.10": ("Asha's laptop", "laptop", "Asha"), "192.168.50.11": ("Study desktop", "desktop", "Ravi"),
         "192.168.50.12": ("Living-room TV", "tv", ""), "192.168.50.13": ("Bedroom TV", "tv", ""),
         "192.168.50.14": ("Kids' TV", "tv", "Kabir"), "192.168.50.15": ("Game console", "console", "Kabir"),
         "192.168.50.16": ("Ravi's phone", "phone", "Ravi"), "192.168.50.17": ("Home NAS", "nas", "")}

EXAMPLE = ["/api/insights?hours=24", *(f"/api/insights?hours=24&device={ip}" for ip in NAMES), "/api/health", "/api/people", "/api/wifi", "/api/guard"]
QUESTIONS = ["Why was it slow?", "Can I join a video call now?", "Who is using the internet?", "Keep my call smooth for an hour", "क्या मेरा राउटर ठीक है?",
             "Why was my call bad?", "why did the internet go down?", "Is my router all right?", "Can I watch a film in 4K now?", "Can I play a game now?", "How much data did we use today?",
             "How fast is my line?", "Is anybody downloading?", "Boost Asha's laptop for 45 minutes",
             "नेट धीमा क्यों था?", "मेरी कॉल खराब क्यों थी?", "इंटरनेट क्यों बंद हुआ था?", "क्या अभी वीडियो कॉल चलेगी?", "इंटरनेट कौन इस्तेमाल कर रहा है?", "मेरी कॉल एक घंटे तक स्मूद रखो", "net slow kyu tha?"]

STORY = [  # (second, description, action)
    (2, "video call starts", lambda: call("POST", "/lab/traffic", {"preset": "call"})),
    (3, "browsing", lambda: call("POST", "/lab/traffic", {"preset": "browse"})),
    (12, "ISO download", lambda: call("POST", "/lab/traffic", {"preset": "iso"})),
    (20, "cloud backup", lambda: call("POST", "/lab/traffic", {"preset": "backup"})),
    (32, "three TVs", lambda: call("POST", "/lab/traffic", {"preset": "tvs"})),
    (44, "online game", lambda: call("POST", "/lab/traffic", {"preset": "game"})),
    (60, "link drops to 20/5", lambda: call("POST", "/lab/condition", {"down": 20, "up": 5})),
    (80, "work-call lease", lambda: call("POST", "/api/intents", {"target": "192.168.50.10", "goal": "low_latency",
                                                                  "duration_s": 3600, "priority": 3, "requester": "asha",
                                                                  "label": "Board meeting"})),
    (98, "link restored", lambda: call("POST", "/lab/condition", {"down": 100, "up": 20})),
    (136, "ISO download finishes", lambda: call("POST", "/lab/traffic", {"preset": "iso", "action": "stop"})),
]


def nameless(text: str) -> str:
    """A recording without the folders of the computer it was made on: of a file there, only its name is left."""
    return re.sub(r'"/(?:home|root|tmp|Users)/(?:[^"/]*/)*([^"/]*)"', r'"\1"', text)


def slim(st: dict) -> dict:
    st = dict(st)
    st["flows"] = st.get("flows", [])[:40]
    st["events"] = st.get("events", [])[-50:]
    st["apply_log"] = st.get("apply_log", [])[:12]
    return st


def pack(frames: list[dict]) -> list[dict]:
    """The first frame whole, every other one only with what changed since the one before (the pages put them together)."""
    return frames[:1] + [{k: v for k, v in b.items() if k not in a or a[k] != v} for a, b in zip(frames, frames[1:])]


def add_example(out: str, url: str) -> int:
    global BASE
    BASE = url.rstrip("/")
    with open(out) as f:
        rec = json.load(f)
    rec.setdefault("extra", {}).update({p: call("GET", p) for p in EXAMPLE})
    lt = time.localtime()
    rec["example_t"], rec["example_clock"] = time.time(), lt.tm_hour * 60 + lt.tm_min
    rec["asked"] = [{"q": q, "a": call("POST", "/api/ask", {"text": q, "from_ip": "192.168.50.10"})} for q in QUESTIONS]
    unknown = [x["q"] for x in rec["asked"] if x["a"].get("kind") == "unknown"]
    rec["asked"] = [x for x in rec["asked"] if x["q"] not in unknown]
    with open(out, "w") as f:
        json.dump(rec, f, separators=(",", ":"))
    print(f"added {len(EXAMPLE)} answers and {len(rec['asked'])} questions to {out}" + (f"; not understood: {unknown}" if unknown else ""))
    return 0


def refresh_experiments(out: str) -> int:
    """The Experiments page of a recording, from the results that are committed now."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, root)
    from testbed.labd import catalogue, committed
    with open(out) as f:
        rec = json.load(f)
    summary, figures = committed()
    rec["experiments"] = {"catalogue": catalogue(), "summary": summary, "figures": figures, "jobs": []}
    with open(out, "w") as f:
        json.dump(rec, f, separators=(",", ":"))
    print(f"{len(summary or {})} scenarios with results and {len(figures)} figures in {out}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="results/replay.json")
    ap.add_argument("--seconds", type=int, default=150)
    ap.add_argument("--no-cpu", action="store_true", help="leave the processor out: in a test kernel with its own clock, work takes no time")
    ap.add_argument("--example", metavar="URL", help="only add the example day from a running ui_preview.py to --out")
    ap.add_argument("--experiments", action="store_true", help="only renew the Experiments page of --out from the committed results")
    a = ap.parse_args()
    if a.experiments:
        return refresh_experiments(a.out)
    if a.example:
        return add_example(a.out, a.example)
    print("resetting the lab", flush=True)
    call("POST", "/lab/reset")
    for it in call("GET", "/api/state").get("intents", []):
        if it.get("status") in ("active", "scheduled"):
            call("DELETE", f"/api/intents/{it['id']}")
    call("POST", "/lab/engine", {"action": "restart", "classifier": "ml"})
    t = time.time() + 20
    while time.time() < t and not call("GET", "/api/state").get("t"):
        time.sleep(0.5)
    for ip, (n, ty, who) in NAMES.items():
        call("PUT", f"/api/devices/{ip}", {"name": n, "type": ty, "person": who})
    time.sleep(4)
    frames, labs, marks, ready = [], [], [], {}
    t0 = time.time()
    story = list(STORY)
    for i in range(a.seconds):
        while story and story[0][0] <= i:
            sec, what, fn = story.pop(0)
            fn()
            marks.append({"i": i, "what": what})
            print(f"[{i:3d}s] {what}", flush=True)
        frames.append(slim(call("GET", "/api/state")))
        labs.append(call("GET", "/lab/status"))
        if i % 15 == 5:                                         # (each answer is worked out on a copy of the home as it is now)
            for q in ["/api/ready", *(f"/api/ready?device={ip}" for ip in NAMES)]:
                ready.setdefault(q, []).append({"i": i, "data": call("GET", q)})
        nxt = t0 + i + 1
        time.sleep(max(0.0, nxt - time.time()))
    first = frames[0]["t"] - 1
    hist = [r for r in call("GET", f"/api/history?since={first - 300}") if r["t"] <= frames[-1]["t"]]
    rec = {"recorded": time.strftime("%Y-%m-%d %H:%M"), "frames": frames, "lab_at": labs, "history": hist, "marks": marks,
           "system": call("GET", "/api/system"), "setup": call("GET", "/api/setup-check"),
           "model": call("GET", "/api/model"), "inspect": call("GET", "/api/inspect"),
           "modes": call("GET", "/api/modes"), "experiments": call("GET", "/lab/experiments"), "extra": ready}
    rec["experiments"]["jobs"] = []
    if a.no_cpu:
        for x in [f["proc"] for f in frames] + [rec["system"].get("proc") or {}]:
            x["cpu_pct"] = None
        for h in hist:
            h["cpu"] = None
    rec["frames"], rec["packed"] = pack(frames), 1
    with open(a.out, "w") as f:
        f.write(nameless(json.dumps(rec, separators=(",", ":"))))
    call("POST", "/lab/reset")
    print(f"wrote {a.out}: {len(frames)} frames, {len(hist)} history rows", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
