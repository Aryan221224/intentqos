#!/usr/bin/env python3
"""Fibre -> 4G failover on the emulated OpenWrt One, after Router Setup installed IntentQoS with the phone on usb0.

    failover_check.py RIG_DIR ROUTER_IP ROUTER_KEY OUT_DIR      (run on the host, as root)

Three ways the fibre goes away, each timed from the router's own state (what the Test Kit watches) with a ping
from the laptop as ground truth: the Test Kit's drill (API), an outage behind a working fibre link (the ISP drops
everything past its router), and the WAN cable pulled (link down). Then back to the fibre each time.

Then two things that went wrong on 31 December 2026: the engine's process stands still for four seconds, five times, with the fibre
fine (nothing may switch), and two switches with nobody using the line, 70 s each (the phone's line begins carefully, and an idle
line must not drift to the speed of the fibre's plan).
"""
import json
import os
import subprocess
import sys
import time
import urllib.request

RIG, IP, KEY, OUT = sys.argv[1:5]
os.makedirs(OUT, exist_ok=True)
LOG = open(os.path.join(OUT, "failover-check.txt"), "w")
T0 = time.time()


def log(*a):
    line = f"{time.time() - T0:7.1f}s  " + " ".join(str(x) for x in a)
    print(line, flush=True)
    LOG.write(line + "\n")
    LOG.flush()


def api(method, path, body=None):
    req = urllib.request.Request(f"http://{IP}:8080{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": "Bearer " + KEY, "Content-Type": "application/json"})
    # the laptop namespace is where the router's LAN is: run the request from there
    cmd = ["ip", "netns", "exec", "lap", "python3", "-c",
           "import sys,urllib.request,json;r=urllib.request.Request(sys.argv[1],method=sys.argv[2],"
           "data=(sys.argv[4].encode() if sys.argv[4] else None),headers={'Authorization':'Bearer '+sys.argv[3],"
           "'Content-Type':'application/json'});print(urllib.request.urlopen(r,timeout=8).read().decode())",
           req.full_url, method, KEY, json.dumps(body) if body is not None else ""]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    if r.returncode:
        raise RuntimeError(r.stderr.strip()[-300:])
    return json.loads(r.stdout)


def state():
    s = api("GET", "/api/state")
    return s["config"]["wan"], s["config"].get("wan_gateway"), s.get("failover", {})


def router(cmd, wait=20):
    """Run a shell command on the router's serial console; returns its output."""
    mark = f"__END{int(time.time() * 1000) % 100000}__"
    r = subprocess.run(["python3", os.path.join(RIG, "..", "con.py"), os.path.join(RIG, "vm", "serial.sock"),
                        "--send", f"{cmd}; echo {mark}\n", "--wait", mark + "\r\n", "--timeout", str(wait)],
                       capture_output=True, text=True)
    return r.stdout


def wait_for(dev, limit, what):
    t = time.time()
    while time.time() - t < limit:
        try:
            wan, gw, fo = state()
        except Exception:  # noqa: BLE001
            wan, gw, fo = None, None, {}
        if wan == dev:
            dt = time.time() - t
            log(f"  {what}: internet on {wan} (gateway {gw}) after {dt:.1f} s; watcher: {fo.get('state')} ({fo.get('reason')})")
            return dt
        time.sleep(0.5)
    log(f"  {what}: NOT on {dev} within {limit} s (state: {wan}, {gw}, {fo})")
    return None


pinger = subprocess.Popen(["ip", "netns", "exec", "lap", "busybox", "ping", "-i", "0.2", "-W", "1", "1.1.1.1"],
                          stdout=open(os.path.join(OUT, "laptop-ping.txt"), "w"), stderr=subprocess.STDOUT)
res = {}
try:
    t = time.time()
    while time.time() - t < 120:
        wan, gw, fo = state()
        if fo.get("backup"):
            break
        time.sleep(2)
    log("before:", "internet on", wan, "gateway", gw, "| failover:", json.dumps(fo))
    log("router routes:\n" + router("ip route show default; uci -q get network.iq4g.device; uci -q get network.wan.metric"))
    if not fo.get("backup"):
        log("no backup line seen by the router: stopping")
        sys.exit(1)

    log("1. drill (what the Test Kit does): 40 s")
    api("POST", "/api/failover-drill", {"seconds": 40})
    res["drill_to_4g_s"] = wait_for("usb0", 15, "drill")
    log("router qdiscs during the drill:\n" + router("tc qdisc show dev usb0 | head -2; tc qdisc show dev eth0 | head -1; ip route show default"))
    api("POST", "/api/failover-drill", {"seconds": 0})
    res["drill_back_s"] = wait_for("eth0", 30, "drill ended")

    log("2. outage behind a working fibre link (ISP drops everything past its router)")
    subprocess.run([os.path.join(RIG, "rig.sh"), "fibre", "cut"], check=True)
    res["outage_to_4g_s"] = wait_for("usb0", 20, "outage")
    time.sleep(5)
    subprocess.run([os.path.join(RIG, "rig.sh"), "fibre", "ok"], check=True)
    res["outage_back_s"] = wait_for("eth0", 40, "fibre back")

    log("3. WAN cable pulled out of the router")
    subprocess.run([os.path.join(RIG, "rig.sh"), "fibre", "pull"], check=True)
    res["pull_to_4g_s"] = wait_for("usb0", 20, "cable pulled")
    time.sleep(5)
    subprocess.run([os.path.join(RIG, "rig.sh"), "fibre", "plug"], check=True)
    res["plug_back_s"] = wait_for("eth0", 60, "cable back")
    log("4. the engine itself stands still for 4 s, five times: the fibre is fine")
    failures = lambda: [e["seq"] for e in api("GET", "/api/state")["events"] if e["msg"].startswith("fibre failed")]                # noqa: E731
    was = failures()
    router("P=$(pgrep -f intentqos.daemon | head -1); for k in 1 2 3 4 5; do kill -STOP $P; sleep 4; kill -CONT $P; sleep 11; done", 5)
    time.sleep(80)
    res["false_switches_of_5"] = len(set(failures()) - set(was))
    log(f"  switches to 4G: {res['false_switches_of_5']} of 5")

    log("5. two switches with nobody using the line, 70 s each")
    res["idle_mbit"] = []
    for n in (1, 2):
        api("POST", "/api/failover-drill", {"seconds": 75})
        speeds = []
        for wait in (3, 67):
            time.sleep(wait)
            e = api("GET", "/api/state")["estimator"]
            speeds.append([round(e[d]["rate_kbit"] / 1000, 1) for d in ("down", "up")] if e["on_backup"] else None)
        res["idle_mbit"].append(speeds)
        log(f"  switch {n}: the phone's line begins with {speeds[0]} Mbit/s down and up, and has {speeds[1]} after 70 idle seconds")
        time.sleep(22)
    log("router events:\n" + router("grep -hE 'failover|upload shaping' /tmp/intentqos/events.jsonl | tail -14 | cut -c1-170", 30))
finally:
    pinger.terminate()
    time.sleep(0.5)
    lines = open(os.path.join(OUT, "laptop-ping.txt")).read().splitlines()
    seqs = [int(x.split("seq=")[1].split()[0]) for x in lines if "seq=" in x and "time=" in x]
    if seqs:
        sent = max(seqs)
        lost = sent - len(set(seqs))
        gaps = sorted(((b - a - 1) * 0.2 for a, b in zip(sorted(set(seqs)), sorted(set(seqs))[1:]) if b - a > 1), reverse=True)
        res["laptop_ping"] = {"sent": sent, "lost": lost, "longest_gaps_s": [round(g, 1) for g in gaps[:6]]}
    log("summary:", json.dumps(res))
    json.dump(res, open(os.path.join(OUT, "failover-check.json"), "w"), indent=1)
