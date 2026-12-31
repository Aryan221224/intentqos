#!/usr/bin/env python3
"""Record the real controller for IntentQoS Live (showcase/data/controller.json).

Drives the real operator console and household app in a headless browser (Playwright) against a running
controller with its simulated fleet, and keeps the last answer to every GET they make.

    python3 scripts/ui_preview.py --port 8099 --ops 8097 &         # one home, 240 simulated ones, two weeks behind them
    python3 scripts/record_showcase.py --base http://127.0.0.1:8097 --story

--story (about seven minutes): a congested splitter becomes one incident, a rollout of a model that makes homes worse is
stopped at its first stage and taken back by the guardrail, the next one runs, and a software version is added.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import time
from urllib.parse import urlparse

from record_replay import nameless

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OPS = ["overview", "incidents", "alerts", "homes", "tickets", "rollouts", "reports", "admin"]
APP = ["home", "devices", "boost", "help", "account"]
EXTRA = ["/v1/fleet/trend?hours=24", "/v1/fleet/trend?hours=6", "/v1/fleet/trend?hours=168", "/v1/homes?q=GN-OLT-07", "/v1/homes?f=issues", "/v1/homes?limit=1000",
         "/v1/camara/sessions", "/v1/software", "/v1/export/libreqos",
         *(f"/v1/reports/qoe?by={by}&hours={h}" for by in ("region", "pop", "olt", "plan") for h in (1, 6, 24, 168))]


def call(page, method: str, path: str, body=None):
    """The answer, asked with the page's own sign-in."""
    r = page.evaluate("""async ([m, p, b]) => { const r = await fetch(p, {method: m, headers: {'Content-Type': 'application/json'}, body: b == null ? undefined : JSON.stringify(b)});
        const t = await r.text(); let j = null; try { j = JSON.parse(t); } catch (e) {} return {status: r.status, body: j, text: j == null ? t : undefined}; }""", [method, path, body])
    if r["status"] >= 400:
        print(f"  {method} {path}: {r['status']} {str(r['body'] or r.get('text'))[:120]}")
    return r["body"]


def until(what: str, test, seconds: float, every: float = 5.0) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if test():
            print(f"  {what}", flush=True)
            return True
        time.sleep(every)
    print(f"  gave up: {what}", flush=True)
    return False


def story(page) -> None:
    import tempfile

    from intentqos import __version__ as v
    from router.build_update import build
    call(page, "POST", "/v1/lab/scenario", {"kind": "olt_congestion", "olt": "GN-OLT-07", "minutes": 25, "severity": 0.35})
    with open(build(tempfile.mkdtemp()), "rb") as f:
        call(page, "POST", "/v1/software", {"version": v, "package_b64": base64.b64encode(f.read()).decode(), "note": "faster counting in the kernel, plain answers"})
    ro = lambda i=0: call(page, "GET", "/v1/rollouts")[i]                                                              # noqa: E731
    stages = [{"pct": p, "min_minutes": 1} for p in (5, 25)] + [{"pct": 95, "min_minutes": 60}]
    call(page, "POST", "/v1/rollouts", {"kind": "model", "target": "2026.10.02-exp", "name": "Classifier 2026.10.02-exp (experimental features)", "stages": stages})
    until("the experimental model was stopped and taken back", lambda: ro()["status"] == "rolled_back", 400)
    call(page, "POST", "/v1/rollouts", {"kind": "model", "target": "2026.10.02", "name": "Classifier 2026.10.02", "stages": stages})
    until("the next model reached its second stage", lambda: ro()["stage"] >= 1, 400)
    until("the congestion is one incident", lambda: any(i["status"] == "open" for i in call(page, "GET", "/v1/incidents")), 400)
    time.sleep(20)


def main() -> int:
    import sys
    sys.path.insert(0, ROOT)
    from playwright.sync_api import sync_playwright
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.path.join(ROOT, "showcase", "data", "controller.json"))
    ap.add_argument("--base", default="http://127.0.0.1:8088")
    ap.add_argument("--homes", type=int, default=7, help="home detail pages to record (ids 1..N), and some with a problem")
    ap.add_argument("--story", action="store_true")
    a = ap.parse_args()
    base, got = a.base.rstrip("/"), {}

    def keep(r):
        u = urlparse(r.url)
        if not u.path.startswith("/v1/") or u.path.startswith("/v1/app/live") or r.request.method != "GET" or r.status >= 500:
            return
        try:
            t = r.text()
        except Exception:  # noqa: BLE001 -- (gone with its page)
            return
        try:
            x = {"body": json.loads(t)}
        except ValueError:
            x = {"text": t}
        got[f"GET {u.path}" + (f"?{u.query}" if u.query else "")] = {"status": r.status, **x}

    def visit(page, where, hashes, wait=2200):
        for h in hashes:
            page.goto(f"{where}#{h}")
            page.wait_for_timeout(wait)

    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        page.goto(base + "/ops/")
        call(page, "POST", "/v1/auth/quick", {"username": "admin"})
        page.reload()
        if a.story:
            story(page)
        page.on("response", keep)
        page.reload()                                                            # the page asks who is signed in only when it opens
        page.wait_for_timeout(800)
        issues = [h["id"] for h in call(page, "GET", "/v1/homes?f=issues") or [] if h["id"] > a.homes]
        sick = [h["id"] for h in call(page, "GET", "/v1/homes?limit=1000") or [] if any("router" in str(x).lower() for x in h.get("alerts") or [])]
        ids = [*range(1, a.homes + 1), *dict.fromkeys(issues[:3] + sick[:2])]
        visit(page, base + "/ops/", OPS + [f"home/{i}" for i in ids])
        impact = [f"/v1/rollouts/{r['id']}/impact" for r in call(page, "GET", "/v1/rollouts") or []]
        for q in EXTRA + impact + [f"/v1/homes/{i}/timeline?hours={h}" for i in ids for h in (2, 6, 24)]:
            call(page, "GET", q)
        app = ctx.new_page()
        app.on("response", keep)
        app.goto(base + "/app/")
        call(app, "POST", "/v1/app/quick", {})
        app.reload()
        app.wait_for_timeout(1500)
        visit(app, base + "/app/", APP)
        call(app, "GET", "/v1/app/privacy/export")
        b.close()
    for x in got.values():                                                       # nothing of this computer goes along
        if "text" in x:
            x["text"] = re.sub(r"/(tmp|home|root)/\S+", "...", x["text"])
    need = ["/v1/auth/me", "/v1/fleet/summary", "/v1/incidents", "/v1/alerts", "/v1/tickets", "/v1/rollouts", "/v1/software", "/v1/audit?limit=120", "/v1/homes/1", "/v1/app/home"]
    missing = [q for q in need if got.get("GET " + q, {}).get("status") != 200]
    if missing:
        print(f"not recorded: {missing}; nothing written")
        return 1
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w") as f:
        f.write(nameless(json.dumps({"recorded_at": time.time(), "responses": got}, separators=(",", ":"))))
    print(f"recorded {len(got)} answers -> {a.out} ({os.path.getsize(a.out) / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
