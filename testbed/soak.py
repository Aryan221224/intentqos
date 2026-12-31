#!/usr/bin/env python3
"""A home that simply goes on for days: does anything grow, stick or get worse while the engine keeps running?

    python3 -m testbed.soak --hours 72 --out results-soak        (root; needs the kernel of systemsim/uml)

On a kernel with its own clock a day of a normal household takes about half an hour. Every day has calls, a video call, films,
a game, browsing, a download and a backup; the laptop takes a new private IPv6 address every few hours; the line is slow for
a while in the evening and dead for a minute and a half at night; somebody boosts, pauses and asks. Every ten minutes the
script writes down what the engine's processes use, what the kernel holds for them and how big their files are, and every
call is measured from end to end. Exit status 1 when something grew without need, was left behind or did not come back.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import random
import re
import statistics
import subprocess
import sys
import time

from . import analysis as A
from . import profile as PR
from . import testbed as TB
from .runner import PY, ROOT, Run

H = 3600.0
SLOW = (21.0 * H, 21.4 * H)                    # the provider's line carries 40/8 instead of 100/20
CUT = (3.0 * H, 3.0 * H + 90)                  # and nothing at all


def day(rnd: random.Random, n: int) -> list[tuple[float, str, tuple]]:
    """What happens on day `n`: (second of the day, what, details), in order."""
    ev: list[tuple[float, str, tuple]] = []

    def flow(t: float, kind: str, name: str, device: str, seconds: float, **opts) -> None:
        ev.append((t, "flow", (kind, f"d{n}_{name}", device, seconds, opts)))
    t, i = 6.5 * H, 0
    while t < 23.5 * H:                        # somebody looks something up
        flow(t, "web", f"browse{i}", rnd.choice(("phone", "laptop", "desktop")), rnd.uniform(40, 180), seed=rnd.randrange(999))
        t, i = t + 60 + rnd.expovariate(1 / (14 * 60)), i + 1
    flow(rnd.uniform(9.3, 9.8) * H, "voip", "call_morning", "laptop", 25 * 60)
    t = rnd.uniform(11, 11.5) * H
    flow(t, "voip", "call_meeting", "laptop", 20 * 60)
    flow(t + 1, "video", "video_meeting", "laptop", 20 * 60 - 2, kbps=1500, down_kbps=2200)
    flow(13.0 * H, "bulk", "download", "desktop", 100, conns=4, direction="down")
    flow(rnd.uniform(16, 16.5) * H, "voip", "call_afternoon", "phone", 15 * 60)
    flow(18.5 * H, "abr", "film_tv1", "tv1", 80 * 60, ladder="1.5,3,6", seed=n)
    flow(19.5 * H, "gaming", "game", "console", 60 * 60)
    flow(20.2 * H, "abr", "film_tv2", "tv2", 50 * 60, ladder="1.5,3,6", seed=n + 50)
    flow(SLOW[0] - 300, "voip", "call_evening", "laptop", SLOW[1] - SLOW[0] + 600)
    flow(SLOW[0] + 60, "bulk", "update", "console", 120, conns=3, direction="down")
    flow(22.6 * H, "bulk", "backup", "nas", 240, conns=2, direction="up")
    ev += [(20.1 * H, "boost", ()), (21.5 * H, "pause", ()), (SLOW[0], "line", (40, 8)), (SLOW[1], "line", (100, 20)), (CUT[0], "cut", (True,)), (CUT[1], "cut", (False,))]
    ev += [(h * H + 700, "address", (h,)) for h in range(7, 24, 4)]
    ev += [(h * H + 1300, "ask", (q,)) for h, q in ((8, "why was it slow?"), (12, "why was my call bad?"), (19, "क्या अभी वीडियो कॉल चलेगी?"), (22, "how much data did we use today?"))]
    return sorted(ev, key=lambda e: e[0])


def processes() -> dict[int, str]:
    """The engine's processes: pid -> name."""
    out = {}
    for p in glob.glob("/proc/[0-9]*/cmdline"):
        try:
            with open(p, "rb") as f:
                cmd = f.read().split(b"\0")
        except OSError:
            continue
        name = next((n for n, m in (("engine", b"intentqos.daemon"), ("watchdog", b"intentqos.watchdog")) if m in cmd), None)
        if name is None and cmd and os.path.basename(cmd[0]).startswith(b"iq-capture"):
            name = "probes" if b"-P" in cmd else "helper"
        if name:
            out[int(p.split("/")[2])] = name
    return out


def look(run: Run, data: str) -> dict:
    """One line of the log book."""
    row: dict = {}
    for pid, name in processes().items():
        try:
            with open(f"/proc/{pid}/status") as f:
                s = f.read()
            row[f"{name}_mb"] = round(row.get(f"{name}_mb", 0) + int(re.search(r"VmRSS:\s+(\d+)", s)[1]) / 1024, 1)
            row[f"{name}_n"] = row.get(f"{name}_n", 0) + 1
            if name == "engine":
                row["fds"], row["threads"] = len(os.listdir(f"/proc/{pid}/fd")), int(re.search(r"Threads:\s+(\d+)", s)[1])
        except (OSError, TypeError):
            pass
    st = run.api("GET", "/api/state", timeout=8)
    est = st.get("estimator", {})
    row.update(flows=len(st.get("flows", [])), devices=len(st.get("devices", [])), leases=len(st.get("intents", [])), seq=(st.get("events") or [{}])[-1].get("seq"),
               down=round(est.get("down", {}).get("rate_kbit", 0) / 1000, 1), up=round(est.get("up", {}).get("rate_kbit", 0) / 1000, 1), blind=est.get("blind"),
               capture=st.get("capture", {}).get("backend"), error=st.get("error"))
    nft = subprocess.run(["ip", "netns", "exec", TB.NS_GW, "nft", "list", "table", "inet", "intentqos"], capture_output=True, text=True).stdout
    row["marks"] = nft.count("expires")
    row["queues"] = subprocess.run(["ip", "netns", "exec", TB.NS_GW, "tc", "qdisc", "show"], capture_output=True, text=True).stdout.count("qdisc")
    row["files_kb"] = round(sum(os.path.getsize(p) for p in glob.glob(data + "/**", recursive=True) if os.path.isfile(p)) / 1024)
    with open("/proc/meminfo") as f:
        m = dict(re.findall(r"(\w+):\s+(\d+)", f.read()))
    row["slab_mb"] = round(int(m["SUnreclaim"]) / 1024, 1)
    return row


def verdict(rows: list[dict], calls: list[dict], errors: list[str], kernel: bool = True, good: tuple = (30, 60)) -> list[dict]:
    """The questions, each with yes or no and why. `good`: a call's worst delay (ms) on the good and on the slow line. `kernel`: the flows are to be counted inside the kernel. The packet ring and
    the kernel then count side by side (two helpers) until both have seen the same traffic, which takes as long as nobody is up."""
    out = []
    took = next((i for i, r in enumerate(rows) if "kernel" in str(r["capture"])), None) if kernel else 0
    since = rows[took:] if took is not None else []

    def q(name: str, ok: bool, detail: str) -> None:
        out.append({"name": name, "ok": bool(ok), "detail": detail})
    warm = [r for r in rows if r["h"] >= min(6.0, rows[-1]["h"] / 4)]
    first, last = warm[: max(1, len(warm) // 4)], warm[-max(1, len(warm) // 4):]
    mid = lambda rs, k: statistics.median([r[k] for r in rs if r.get(k) is not None] or [0])                             # noqa: E731
    top = lambda rs, k: max([r[k] for r in rs if r.get(k) is not None] or [0])                                           # noqa: E731
    for k, room in (("engine_mb", 3.0), ("helper_mb", 1.0), ("probes_mb", 0.5), ("watchdog_mb", 1.0), ("slab_mb", 6.0)):
        a, b = top(first, k), top(last, k)
        q(f"{k.replace('_mb', '')}: memory stays", b <= a * 1.05 + room, f"at most {a} MB in the first quarter, {b} MB in the last")
    for k in ("fds", "threads", "queues"):
        a, b = mid(first, k), mid(last, k)
        q(f"{k} stay the same", b <= a + 2, f"{a:.0f}, later {b:.0f}")
    q("files stay small", top(rows, "files_kb") < 3000, f"at most {top(rows, 'files_kb')} kB")
    q("nothing is left in the packet rules at night", all(r["marks"] < 30 for r in rows if 4.0 <= r["h"] % 24 < 6.0), f"{[r['marks'] for r in rows if 4.0 <= r['h'] % 24 < 6.0][:12]}")
    q("one helper, one prober, one engine at every look", all(r.get("engine_n") == 1 and r.get("helper_n", 1) == 1 and r.get("probes_n", 1) == 1 for r in since),
      f"{sorted({(r.get('engine_n'), r.get('helper_n'), r.get('probes_n')) for r in since}, key=str)}")
    if kernel:
        q("counting inside the kernel began", took is not None, f"after {rows[took]['h'] - rows[0]['h']:.1f} hours" if took is not None else "never")
    q("the same way of counting from the moment the kernel took over" if kernel else "the same way of counting from start to end",
      len({r["capture"] for r in since}) <= 1, f"{sorted({str(r['capture']) for r in since})}")
    noon = [r["down"] for r in rows if 13.2 <= r["h"] % 24 < 18]
    q("the line's speed is right again every day", all(x >= 80 for x in noon), f"afternoons: {min(noon or [0])} to {max(noon or [0])} Mbit/s")
    for part, what in (("calm", "calls on the good line"), ("slow", "calls while the line is slow (after the first 15 s)")):
        v = [c[k] for c in calls for k in (f"{part}_down", f"{part}_up") if c.get(k) is not None]
        if v:
            q(f"{what} stay good", max(v) < good[part == "slow"], f"p99 {min(v):.0f} to {max(v):.0f} ms one way, {len(v)} measurements")
    q("no errors in the log", not errors, "; ".join(errors[:4]) or "none")
    return out


def call_quality(outdir: str, name: str, t_day: float) -> dict | None:
    a = A.realtime_records(outdir, name)
    if not a:
        return None
    out: dict = {"name": name}
    t0, t1 = a["meta"]["start_wall"] + 3, a["meta"]["start_wall"] + a["meta"]["duration"] - 3
    s0, s1 = t_day + SLOW[0], t_day + SLOW[1]
    for d in ("down", "up"):
        if d not in a:
            continue
        if t1 < s0 or t0 > s1:
            m = A.realtime_metrics(a[d], t0, t1)
            out[f"calm_{d}"] = m and round(m["owd_p99"], 1)
        else:
            for part, x, y in (("calm", t0, s0), ("slow", s0 + 15, s1)):
                m = A.realtime_metrics(a[d], x, y)
                out[f"{part}_{d}"] = m and round(m["owd_p99"], 1)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--hours", type=float, default=72.0)
    ap.add_argument("--start", type=float, default=0.0, help="hour of the first day at which it begins")
    ap.add_argument("--every", type=float, default=600.0, help="seconds between two looks")
    ap.add_argument("--set", action="append", default=[], help="engine setting, e.g. capture.backend=ebpf")
    ap.add_argument("--keep", action="store_true", help="keep every packet's record (large)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    P = PR.active()                                            # (IQ_PROFILE: a home in the city, its Wi-Fi, and a line that varies all day)
    down, up = (P["plan"]["down_mbit"], P["plan"]["up_mbit"]) if P else (100, 20)
    TB.up(down, up, 250, 20)
    if P:
        TB.set_isp_rate(down, up)
        PR.write_access(1, epoch=1)
        PR.write_capacity(1)
    run = Run(a.out)
    data = os.path.join(a.out, "engine-data")
    os.makedirs(data, exist_ok=True)
    rows: list[dict] = []
    calls: list[dict] = []
    errors: list[str] = []
    seen = 0
    conf = os.path.join(ROOT, "config", "testbed.toml")
    sets = [f"data.dir={data}", f"data.state_dir={data}", f"intents.store_path={data}/intents.json", f"classifier.overrides_path={data}/overrides.json",
            f"classifier.corrections_path={data}/corrections.jsonl", f"link.down_mbit={down}", f"link.up_mbit={up}", "estimator.tick_ms=200", "watchdog.timeout_s=8", *a.set]
    try:
        run.server()
        who = TB.reflectors()
        sets += [f"estimator.reflectors={json.dumps(who)}", *(["estimator.probe_interval_ms=100"] if len(who) > 1 else [])]
        args = [x for s in sets for x in ("--set", s)]
        run.engine = run.spawn(TB.NS_GW, [PY, "-m", "intentqos.daemon", "--config", conf, *args], "engine.log")
        run.wait_api(30)
        run.watchdog = run.spawn(TB.NS_GW, [PY, "-m", "intentqos.watchdog", "--config", conf, *args], "watchdog.log")
        run.start_clock()
        t_begin = run.t0 - a.start * H                         # midnight of the first day
        rnd = random.Random(2026)
        plan = [(t_begin + 24 * H * n + t, what, x, n) for n in range(int((a.start + a.hours) // 24) + 1) for t, what, x in day(rnd, n)]
        plan = [p for p in plan if run.t0 + 5 <= p[0] < run.t0 + a.hours * H - 60]
        nxt, over = run.t0 + a.every, run.t0 + a.hours * H
        waiting: list[tuple[float, str, float]] = []           # calls to be measured when they are over
        while time.time() < over:
            now = time.time()
            while plan and plan[0][0] <= now:
                t, what, x, n = plan.pop(0)
                if what == "flow":
                    kind, name, dev, secs, opts = x
                    run.flow(now - run.t0, kind, name, dev, min(secs, over - now - 30), **opts)
                    waiting.append((now + min(secs, over - now - 30) + 8, name, t_begin + 24 * H * n))
                elif what == "line":
                    TB.set_isp_rate(*(x if x[0] < 100 else (down, up)))
                elif what == "cut":
                    TB.line_cut(*x)
                elif what == "address":
                    TB.sh(f"ip -n {TB.NS_CL} addr add fd00:50::{n + 1:x}:{x[0]:x}/64 dev {TB.CL_IF} nodad", check=False)
                    code = f"import socket,json; s=socket.create_connection(('{TB.SERVER6}',9001),5,('fd00:50::{n + 1:x}:{x[0]:x}',0)); s.sendall((json.dumps({{'mode':'down','seconds':4}})+chr(10)).encode())\nwhile s.recv(65536): pass"
                    run.spawn(TB.NS_CL, [PY, "-c", code])
                elif what == "boost":
                    r = run.api("POST", "/api/intents", {"target": TB.device_ip("laptop"), "goal": "low_latency", "duration_s": 3600, "requester": "asha"})
                    if not r.get("ok"):
                        errors.append(f"boost on day {n + 1}: {r}")
                elif what == "pause":
                    r = run.api("POST", f"/api/devices/{TB.device_ip('tv3')}/pause", {"minutes": 30})
                    if r.get("error"):
                        errors.append(f"pause on day {n + 1}: {r}")
                elif what == "ask":
                    r = run.api("POST", "/api/ask", {"text": x[0], "from_ip": TB.device_ip("laptop")}, timeout=8)
                    if not r.get("text") or r.get("kind") == "unknown":
                        errors.append(f"asked {x[0]!r} on day {n + 1}: {r}")
            for w in [w for w in waiting if w[0] <= now]:
                waiting.remove(w)
                if "call" in w[1]:
                    c = call_quality(a.out, w[1], w[2])
                    calls.append(c or {"name": w[1]})
                    if c is None:
                        errors.append(f"{w[1]} left no record")
                for f in glob.glob(os.path.join(a.out, f"{w[1]}*")) + glob.glob(os.path.join(a.out, "up*_*.json")):
                    if os.path.getmtime(f) < now - 5 and not a.keep:
                        os.remove(f)
            if now >= nxt:
                nxt += a.every
                row = {"h": round((now - t_begin) / H, 2), **look(run, data)}
                rows.append(row)
                for p in run.procs:
                    p.poll()                                  # (no zombies)
                run.procs = [p for p in run.procs if p.returncode is None]
                try:
                    with open(os.path.join(data, "events.jsonl")) as f:
                        new = [e for e in map(json.loads, f) if e["seq"] > seen]
                    seen = max([seen, *(e["seq"] for e in new)])
                    errors += [f"{row['h']}: {e['msg'][:160]}" for e in new if e["level"] == "error" or "rror (" in e["msg"]]
                except (OSError, ValueError, KeyError):
                    pass
                if len(rows) % 6 == 0:
                    print(json.dumps(row), flush=True)
                    with open(os.path.join(a.out, "soak.json"), "w") as f:
                        json.dump({"rows": rows, "calls": calls, "errors": errors}, f)
            due = min([nxt, over] + [p[0] for p in plan[:1]] + [w[0] for w in waiting])
            time.sleep(max(0.05, min(60.0, due - time.time())))
        diary = run.api("GET", "/api/insights?hours=24", timeout=8)
        health = run.api("GET", "/api/health", timeout=8)
    finally:
        run.stop()
        TB.down()
    checks = verdict(rows, calls, errors, kernel="capture.backend=ebpf" in a.set, good=(60, 90) if P else (30, 60))
    for c in checks:
        print(f"  {'ok    ' if c['ok'] else 'FAILED'}  {c['name']}: {c['detail']}")
    with open(os.path.join(a.out, "soak.json"), "w") as f:
        json.dump({"hours": a.hours, "kernel": os.uname().release, "checks": checks, "rows": rows, "calls": calls, "errors": errors,
                   "diary": {k: diary.get(k) for k in ("causes", "bad_minutes", "minutes")}, "repairs": health.get("repairs")}, f, indent=1)
    good = sum(c["ok"] for c in checks)
    print(f"{a.hours:g} hours: {good} of {len(checks)} as they should be")
    return 0 if good == len(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
