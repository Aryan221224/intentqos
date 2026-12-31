#!/usr/bin/env python3
"""Runs ON the router: something breaks on a real OpenWrt, does IntentQoS repair it, and does it never leave it worse?

    python3 repair_check.py          # with IntentQoS running; exit status 1 when something did not work

Run it a second time while a big download fills the router's processor (shaper_cpu.py --load on the laptop): the router's
own scripts then take several times as long. That is how a repair was found that did harm. A restart is a stop and then a
start; it was cut off after 15 s between the two, and the home had no name lookups and no addresses any more.
"""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, "/usr/lib/intentqos")
from intentqos.vitals import dns_ms  # noqa: E402

EVENTS = "/tmp/intentqos/events.jsonl"
BLOCK = 'add table inet nodns; add chain inet nodns o { type filter hook output priority 0; }; add rule inet nodns o oifname != { "lo", "%s" } meta l4proto { tcp, udp } th dport 53 drop'
bad = 0


def sh(cmd: str) -> str:
    return subprocess.run(cmd, shell=True, capture_output=True, text=True).stdout


def check(name: str, ok: bool, detail: str = "") -> None:
    global bad
    bad += not ok
    print(f"  {'ok    ' if ok else 'FAILED'}  {name}{': ' + str(detail) if detail else ''}", flush=True)


def runs() -> bool:
    return bool(sh("pgrep -f '^/usr/sbin/dnsmasq '").strip())             # (`pidof` also finds the start script, which has the same name)


def until(cond, seconds: float) -> float | None:
    t = time.time()
    while time.time() - t < seconds:
        if cond():
            return round(time.time() - t, 1)
        time.sleep(0.5)
    return None


def said(since: float) -> list[str]:
    """What the healer has written about name lookups."""
    try:
        with open(EVENTS) as f:
            return [e["msg"] for e in map(json.loads, f) if e["kind"] == "healer" and e["t"] >= since and e["msg"].startswith("name lookups")]
    except (OSError, ValueError, KeyError):
        return []


def main() -> int:
    lan = sh("uci get intentqos.engine.lan").strip() or "br-lan"
    names = lambda: dns_ms("127.0.0.1") is not None                                      # noqa: E731
    shaped = lambda: "htb" in sh(f"tc qdisc show dev {lan} root") or "cake" in sh(f"tc qdisc show dev {lan} root")      # noqa: E731
    check("before: name lookups work, traffic is shaped", names() and shaped())

    sh("/etc/init.d/dnsmasq stop")
    s = until(lambda: runs() and names(), 180)
    check("the DNS and address service has stopped: started again", s is not None, f"answers after {s} s")

    t = time.time()
    subprocess.run(["nft", "-f", "-"], input=BLOCK % lan, text=True, check=True)
    gone, longest, until_t = None, 0.0, time.time() + 260
    while time.time() < until_t:                                                         # is the service there all the time?
        if runs():
            gone = None
        else:
            gone = gone or time.time()
            longest = max(longest, time.time() - gone)
        if any("needs a person" in m for m in said(t)):
            break
        time.sleep(0.5)
    m = said(t)
    check("the provider's name lookups fail: restarted, others asked, then a person is told", len(m) >= 3 and "restarted" in m[0] and "needs a person" in m[-1], f"{len(m)} steps")
    check("the service was away for a restart only", until(runs, 30) is not None and longest < 60, f"at most {longest:.0f} s")
    sh("nft delete table inet nodns")
    s = until(names, 60)
    check("the provider answers again: so do we", s is not None, f"after {s} s")

    sh(f"tc qdisc del dev {lan} root")
    s = until(shaped, 60)
    check("another program removes the shaping: put back", s is not None, f"after {s} s")
    sh("nft delete table inet intentqos")
    s = until(lambda: "iq_forward" in sh("nft list table inet intentqos"), 90)
    check("another program removes the packet rules: put back", s is not None, f"after {s} s")

    sh("killall -9 iq-capture")
    s = until(lambda: len(sh("pidof iq-capture").split()) >= 2, 40)
    check("the helpers for counting and for the delay probes die: started again", s is not None, f"after {s} s")
    pid = sh("pgrep -f intentqos.daemon").split()
    sh("kill -9 " + " ".join(pid))
    s = until(lambda: sh("pgrep -f intentqos.daemon").split() not in ([], pid) and sh("wget -qO- http://$(uci get network.lan.ipaddr | cut -d/ -f1):8080/api/healthz"), 120)
    check("the engine dies: started again", s is not None and shaped(), f"answers after {s} s")
    check("after all that: name lookups work, traffic is shaped", until(lambda: names() and shaped(), 30) is not None)
    print("all worked" if not bad else f"{bad} did not work", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    os.environ.setdefault("PATH", "/usr/sbin:/usr/bin:/sbin:/bin")
    raise SystemExit(main())
