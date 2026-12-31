"""How long do packets of a low-latency (L4S) download wait in our queue, next to an ordinary one?

    python3 -m testbed.l4scheck --out DIR        (root; Linux with DCTCP and fq_codel ce_threshold, see systemsim/uml)

L4S (RFC 9330) senders mark their packets ECT(1) and slow down a little on every congestion mark instead of filling the
queue. Linux has no TCP Prague yet, so DCTCP plays that sender: it reacts to marks the same way, and a firewall rule at
the server turns its ECT(0) into ECT(1). A call runs all the time; the download is first an ordinary one (CUBIC), then
an L4S one, then both at once. The wait is the sender's own round-trip time minus the line's.
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import struct
import subprocess
import sys
import time

from . import analysis as A
from . import testbed as TB
from .runner import Run

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = {"cubic": 9101, "dctcp": 9102}


def serve(kind: str, seconds: float, out: str) -> None:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_CONGESTION, kind.encode())
    s.bind(("0.0.0.0", PORT[kind]))                                    # nosec B104 -- inside the test network
    s.listen(1)
    c, _ = s.accept()
    c.settimeout(1.0)
    buf, t0, rows, nxt = b"x" * 65536, time.time(), [], 0.0
    while time.time() - t0 < seconds:
        try:
            c.send(buf)
        except (socket.timeout, OSError):
            break
        if time.time() >= nxt:
            nxt = time.time() + 0.05
            i = c.getsockopt(socket.IPPROTO_TCP, socket.TCP_INFO, 256)
            rows.append((time.time() - t0, struct.unpack_from("I", i, 68)[0] / 1000.0, struct.unpack_from("Q", i, 120)[0]))      # rtt ms, bytes acked
    with open(out, "w") as f:
        json.dump(rows, f)


def fetch(kind: str, src: str) -> None:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_CONGESTION, kind.encode())
    s.bind((src, 0))
    s.connect((TB.SERVER4, PORT[kind]))
    while s.recv(1 << 17):
        pass


def pct(v: list, p: float) -> float:
    v = sorted(v)
    return v[min(len(v) - 1, int(p / 100 * len(v)))] if v else float("nan")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seconds", type=float, default=25.0)
    ap.add_argument("--serve")
    ap.add_argument("--fetch")
    ap.add_argument("--src")
    ap.add_argument("--set", action="append", default=[])
    a = ap.parse_args(argv)
    if a.serve:
        return serve(a.serve, a.seconds, a.out) or 0
    if a.fetch:
        return fetch(a.fetch, a.src) or 0
    me = [sys.executable, "-m", "testbed.l4scheck"]
    TB.up(100, 20, 250, 20)
    run, res = Run(a.out), {}
    try:
        TB.nsx(TB.NS_SRV, f"nft 'table ip ect {{ chain out {{ type filter hook output priority 0; tcp sport {PORT['dctcp']} ip ecn ect0 ip ecn set ect1; }}; }}'")
        run.server()
        run.start_engine(os.path.join(ROOT, "config", "testbed.toml"), ["link.down_mbit=100", "link.up_mbit=20", *a.set])
        run.wait_api(20)
        run.start_clock()
        call = 3 * (a.seconds + 6) + 20
        run.flow(0.0, "voip", "call_audio", "laptop", call)
        time.sleep(8)
        for name, kinds in (("an ordinary download", ["cubic"]), ("an L4S download", ["dctcp"]), ("both at once", ["cubic", "dctcp"])):
            t0, ps = time.time(), []
            for k in kinds:
                f = os.path.join(a.out, f"{len(res)}-{k}.json")
                ps.append(subprocess.Popen(["ip", "netns", "exec", TB.NS_SRV, *me, "--out", f, "--serve", k, "--seconds", str(a.seconds)], cwd=ROOT))
            time.sleep(1)
            for k in kinds:
                ps.append(subprocess.Popen(["ip", "netns", "exec", TB.NS_CL, *me, "--out", "-", "--fetch", k, "--src", TB.device_ip("phone" if k == "cubic" else "desktop")], cwd=ROOT))
            for p in ps:
                p.wait(a.seconds + 20)
            st = run.api("GET", "/api/state")
            res[name] = {"from": t0 + 4, "to": time.time() - 1, "l4s": st["l4s"]}
            for k in kinds:
                rows = [r for r in json.load(open(os.path.join(a.out, f"{len(res) - 1}-{k}.json"))) if r[0] > 4]
                rtt = [r[1] - 2 * 10.0 for r in rows]
                res[name][k] = {"wait_ms_p50": round(pct(rtt, 50), 1), "wait_ms_p95": round(pct(rtt, 95), 1), "wait_ms_p99": round(pct(rtt, 99), 1),
                                "mbps": round((rows[-1][2] - rows[0][2]) * 8 / 1e6 / (rows[-1][0] - rows[0][0]), 1)}
            time.sleep(4)
        time.sleep(max(0.0, run.t0 + call + 4 - time.time()))                     # the call writes its records when it ends
    finally:
        run.stop()
        TB.down()
    rec = A.realtime_records(a.out, "call_audio")["down"]
    for name, r in res.items():
        m = A.realtime_metrics(rec, r.pop("from"), r.pop("to"))
        r["call_p99_ms"] = round(m["owd_p99"], 1)
        print(f"{name}: " + "; ".join(f"{'L4S' if k == 'dctcp' else 'ordinary'} waits {v['wait_ms_p50']} ms (p99 {v['wait_ms_p99']}) at {v['mbps']} Mbit/s" for k, v in r.items() if isinstance(v, dict) and "mbps" in v)
              + f"; call p99 {r['call_p99_ms']} ms", flush=True)
    with open(os.path.join(a.out, "l4scheck.json"), "w") as f:
        json.dump(res, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
