#!/usr/bin/env python3
"""One double-click, end to end: IntentQoS Start brings the bench up with no person at all.

    e2e_start.py HOME OUT [MINUTES]      (run in the rig's laptop namespace; Start was launched with
                                         INTENTQOS_HOME=HOME and INTENTQOS_NO_BROWSER=1)

Each kit program writes "page: URL" to its log when its window would open; this script opens every such page in
a headless browser (as the window would be), clicks nothing, and keeps a screenshot of each page every 20 s and at
the end. It stops when the Test Kit's log says the report was written, or after MINUTES."""
import glob
import os
import re
import sys
import time

from playwright.sync_api import sync_playwright

HOME, OUT = sys.argv[1], sys.argv[2]
LIMIT = float(sys.argv[3]) * 60 if len(sys.argv) > 3 else 30 * 60
os.makedirs(OUT, exist_ok=True)
T0 = time.time()
seen = {}
opened = {}


def log(*a):
    print(f"{time.time() - T0:7.1f}s", *a, flush=True)


def pages():
    out = {}
    for f in glob.glob(os.path.join(HOME, "logs", "*.log")):
        for ln in open(f, errors="replace"):
            m = re.search(r"page: (http://127\.0\.0\.1:\d+/)", ln)
            if m:
                out[os.path.basename(f)[:-4]] = m.group(1)
    return out


def done():
    rep = os.environ.get("E2E_REPORTS", "")   # the Test Kit saves its report in ~/Documents/IntentQoS Reports
    if rep:
        fresh = [f for f in glob.glob(os.path.join(rep, "*.json")) if os.path.getmtime(f) > T0]
        if os.environ.get("E2E_WANT") == "failover":   # wait for the report that carries the failover test
            return any('"failover"' in open(f, errors="replace").read() for f in fresh)
        return bool(fresh)
    for f in glob.glob(os.path.join(HOME, "logs", "testkit*.log")):
        txt = open(f, errors="replace").read()
        if re.search(r"report (written|saved)|saved the report|report:", txt, re.I):
            return True
    return False


with sync_playwright() as p:
    b = p.chromium.launch()
    shots = 0
    last_shot = 0.0
    while time.time() - T0 < LIMIT:
        for name, url in pages().items():
            if opened.get(name) == url:
                continue
            pg = b.new_page(viewport={"width": 1000, "height": 860})
            try:
                pg.goto(url, timeout=5000)
            except Exception:  # noqa: BLE001 -- an old address from an earlier run, or not up yet: next round
                pg.close()
                continue
            if name in seen:
                seen[name].close()
            seen[name] = pg
            opened[name] = url
            log("window opened:", name, url)
        if time.time() - last_shot > 20:
            last_shot = time.time()
            shots += 1
            for name, pg in seen.items():
                try:
                    pg.screenshot(path=os.path.join(OUT, f"{shots:03d}-{name}.png"))
                except Exception:  # noqa: BLE001
                    pass
            if "start" in seen:
                try:
                    st = seen["start"].evaluate("fetch('/api/state').then(r => r.json())")
                    log("start:", " | ".join(f"{s['id']}={s['state']}" for s in st["steps"]))
                except Exception:  # noqa: BLE001
                    pass
        if done():
            log("the Test Kit wrote its report")
            time.sleep(5)
            break
        time.sleep(1)
    for name, pg in seen.items():
        try:
            pg.screenshot(path=os.path.join(OUT, f"final-{name}.png"), full_page=True)
        except Exception:  # noqa: BLE001
            pass
    b.close()
log("end")
