"""Use every household feature on a running engine with real traffic and real kernel queues, and say what happened.

    python3 -m testbed.livecheck --out DIR        (root; needs fq_codel and CAKE in the kernel, see systemsim/uml)

A call, a TV, a page reader and a torrent share a 100/20 line. The script then asks, boosts, breaks things on purpose and
checks each answer against what was measured. Exit status 1 when something did not work.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time

from . import testbed as TB
from .runner import Run
from .traffic import TCP_PORT

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Check:
    def __init__(self):
        self.rows = []

    def __call__(self, name: str, ok: bool, detail: str = "") -> bool:
        self.rows.append({"name": name, "ok": bool(ok), "detail": detail})
        print(f"  {'ok    ' if ok else 'FAILED'}  {name}{': ' + detail if detail else ''}", flush=True)
        return bool(ok)


def tc(dev: str) -> str:
    return subprocess.run(["ip", "netns", "exec", TB.NS_GW, "tc", "qdisc", "show", "dev", dev], capture_output=True, text=True).stdout


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--only", default="", help="comma list of parts: basics,ready,boost,heal,guard,why")
    ap.add_argument("--set", action="append", default=[], help="engine setting, e.g. capture.backend=ebpf")
    a = ap.parse_args(argv)
    parts = set(filter(None, a.only.split(","))) or {"basics", "ready", "boost", "heal", "guard", "why"}
    c = Check()
    TB.up(100, 20, 250, 20)
    run = Run(a.out)
    try:
        run.server()
        run.start_engine(os.path.join(ROOT, "config", "testbed.toml"), ["link.down_mbit=100", "link.up_mbit=20", *a.set])
        c("engine starts", run.wait_api(20))
        run.start_clock()
        D = 400.0
        run.flow(0.0, "voip", "call_audio", "laptop", D)
        run.flow(0.2, "video", "call_video", "laptop", D, kbps=1700, down_kbps=2200)
        run.flow(0.5, "abr", "tv1_stream", "tv1", D, ladder="1.5,3,6,10,16,25", seed=3)
        run.flow(0.7, "web", "browse", "phone", D, seed=5)
        run.flow(6.0, "bulk", "torrent", "desktop", D, conns=16, direction="down")
        time.sleep(30)
        ip = TB.device_ip
        get, post = (lambda p: run.api("GET", p)), (lambda p, b: run.api("POST", p, b))
        st = get("/api/state")
        if "basics" in parts:
            cap = st["capture"]
            c("flows are measured", cap.get("packets", cap.get("frames", 1)) != 0, json.dumps({k: cap.get(k) for k in ("backend", "kernel_drops", "packets") if k in cap}))
            c("class tree with per-device queues", "per device" in st["config"]["queues"], st["config"]["queues"])
            apps = {(x["device"], x["label"]): x["qoo"] for x in st["experience"]["apps"]}
            c("the call works while a torrent runs", min([q for (d, lb), q in apps.items() if d == "laptop" and q is not None] or [0]) >= 80, json.dumps({f"{d} {lb}": q for (d, lb), q in apps.items()}))
            c("the torrent is one download", all(f["committed"] == "bulk" for f in st["flows"] if f["device"] == "desktop" and f["kbps_dn"] > 300))
            tv = next((n for n in st["needs"] if n["label"] == "streaming"), None)
            c("the TV's need is known", bool(tv), json.dumps(tv))
        if "ready" in parts:
            r = get("/api/ready?device=phone")
            for x in r["answers"]:
                print(f"          {x['title']}: {x['answer']} ({x['score']}) {x['why']} {x['fix'] or ''}")
            c("answers for nine activities", len(r["answers"]) == 9)
            q = post("/api/ask", {"text": "can I join a video call on the phone?"})
            c("a question gets an answer", q["kind"] == "ready", q["text"])
            q = post("/api/ask", {"text": "अभी इंटरनेट कौन इस्तेमाल कर रहा है?"})
            c("in Hindi too", q["kind"] == "who" and "desktop" in q["text"], q["text"])
        if "boost" in parts:
            t = post("/api/trial", {"boost": {"target": ip("phone"), "goal": "low_latency"}})
            c("a boost is tried on the copy first", t.get("verdict") in ("fine", "costs"), t.get("summary", ""))
            r = post("/api/intents", {"target": ip("desktop"), "goal": "throughput", "duration_s": 600, "demand_down_kbit": 50000, "demand_up_kbit": 1000, "requester": "asha"})
            c("a download can be boosted", r.get("ok"), r.get("reason", ""))
            time.sleep(25)
            st = get("/api/state")
            q = [x["qoo"] for x in st["experience"]["apps"] if x["device"] == "laptop"]
            c("and the call beside it still works", min(q or [0]) >= 80, f"call {q}")
            c("the copy checked its own forecast", st["twin"]["checked"] >= 1, json.dumps(st["twin"]))
            run.api("DELETE", f"/api/intents/{r['intent']['id']}")
        if "heal" in parts:
            subprocess.run(["ip", "netns", "exec", TB.NS_GW, "tc", "qdisc", "del", "dev", TB.GW_LAN, "root"])
            subprocess.run(["ip", "netns", "exec", TB.NS_GW, "nft", "delete", "table", "inet", "intentqos"])
            t0, back = time.time(), None
            while time.time() - t0 < 40 and back is None:
                time.sleep(1)
                if "htb 1:" in tc(TB.GW_LAN):
                    back = time.time() - t0
            time.sleep(12)
            h = get("/api/health")
            c("removed shaping comes back by itself", back is not None and back < 25, f"after {back or 0:.0f} s; {h['repairs'][:1]}")
        if "guard" in parts:
            # a second address of the test server plays the criminal one
            bad = "203.0.113.66"
            TB.nsx(TB.NS_SRV, f"ip addr add {bad}/24 dev {TB.SRV_IF}", check=False)
            with open(os.path.join(a.out, "engine-data", "guard.json"), "w") as f:
                json.dump({"updated": time.time(), "nets": [f"{bad}/32"]}, f)

            def reach(to: str) -> bool:
                code = f"import socket; socket.create_connection(('{to}', {TCP_PORT}), 3, ('{ip('phone')}', 0))"
                return subprocess.run(["ip", "netns", "exec", TB.NS_CL, sys.executable, "-c", code], capture_output=True).returncode == 0

            before = reach(bad)
            post("/api/guard", {"enabled": True})
            time.sleep(12)
            r = [before, reach(bad), reach(TB.SERVER4)]
            c("the guard stops a listed address and nothing else", r == [True, False, True], f"reached before, now, and another address: {r}; {json.dumps(get('/api/guard'))[:160]}")
            time.sleep(12)
            g = get("/api/guard")
            c("and says which device tried", bool(g["stopped"]) and g["stopped"][0]["device"] == "phone", json.dumps(g["stopped"][:1]))
            post("/api/guard", {"enabled": False})
            time.sleep(12)
            c("switched off, the way is free again", reach(bad))
        if "why" in parts:
            def cause(what: str, want: str, start, stop, seconds: float) -> None:
                t0 = time.time()
                start()
                time.sleep(seconds)
                seen = [round(x["qoo"]) for x in get("/api/state")["experience"]["apps"] if x["device"] == "laptop" and x["qoo"] is not None]
                stop()
                time.sleep(62)                                        # the diary closes the minute
                r = get("/api/insights?hours=1&device=laptop")
                q = post("/api/ask", {"text": "why was my call bad", "from_ip": ip("laptop")})
                got = [x["cause"] for x in r["causes"]]
                c(f"{what}: the cause is found", want in got, f"call at {seen}; causes {got} after {time.time() - t0:.0f} s; {next((x['what']['en'] for x in r['causes'] if x['cause'] == want), '')}")
                print(f"          asked: {q['text']}")

            cause("QoS switched off for a test", "qos_off", lambda: post("/api/bypass", {"on": True, "minutes": 5, "by": "livecheck"}),
                  lambda: post("/api/bypass", {"on": False}), 130)
            cause("the far end gets slow", "far", lambda: TB.line_delay(180), lambda: TB.line_delay(0), 200)
            cause("no internet", "outage", lambda: TB.line_cut(True), lambda: TB.line_cut(False), 130)
    finally:
        run.stop()
        TB.down()
    bad = [r for r in c.rows if not r["ok"]]
    with open(os.path.join(a.out, "livecheck.json"), "w") as f:
        json.dump(c.rows, f, indent=1)
    print(f"{len(c.rows) - len(bad)} of {len(c.rows)} worked")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
