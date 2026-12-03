#!/usr/bin/env python3
"""Record the real controller for IntentQoS Live (showcase/data/controller.json).

Drives the real operator console and household app in a headless browser (Playwright) against a running
controller with its simulated fleet, and keeps the last answer to every GET they make.

    make controller &                                         # or: python3 -m controller.server ...
    python3 -m controller.simfleet --config controller/controller.toml --story &
    # wait ~5 minutes: the story opens a congestion incident on GN-OLT-07; start the rollouts you want shown
    python3 scripts/record_showcase.py --out showcase/data/controller.json

The published recording (3 Dec 2026) has the GN-OLT-07 incident open, rollout 1 (model 2026.10.02-exp) halted
at its 5 % canary by the mSPRT guardrail and rolled back, and rollout 2 (model 2026.10.02) running.
"""
from __future__ import annotations

import argparse
import json
import time
from urllib.parse import urlparse

BASE = "http://127.0.0.1:8088"
OPS = ["overview", "incidents", "alerts", "homes", "tickets", "rollouts", "reports", "admin"]
APP = ["home", "devices", "boost", "help", "account"]
EXTRA = ["/v1/fleet/trend?hours=24", "/v1/fleet/trend?hours=6", "/v1/fleet/trend?hours=168", "/v1/reports/qoe?days=7",
         "/v1/reports/qoe?days=30", "/v1/homes?q=GN-OLT-07", "/v1/homes?f=issues", "/v1/homes?limit=1000", "/v1/camara/sessions"]


def main() -> int:
    from playwright.sync_api import sync_playwright
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="showcase/data/controller.json")
    ap.add_argument("--homes", type=int, default=7, help="home detail pages to record (ids 1..N)")
    a = ap.parse_args()
    got: dict[str, dict] = {}

    def keep(r):
        u = urlparse(r.url)
        if not u.path.startswith("/v1/") or r.request.method != "GET" or r.status >= 500:
            return
        try:
            body = r.json()
        except Exception:  # noqa: BLE001
            return
        got[f"GET {u.path}" + (f"?{u.query}" if u.query else "")] = {"status": r.status, "body": body}

    def visit(page, base, hashes, wait=2200):
        for h in hashes:
            page.goto(f"{base}#{h}")
            page.wait_for_timeout(wait)

    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        page.on("response", keep)
        page.goto(BASE + "/ops/")
        page.evaluate("fetch('/v1/auth/quick',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:'admin'})})")
        page.wait_for_timeout(800)
        visit(page, BASE + "/ops/", OPS + [f"home/{i}" for i in range(1, a.homes + 1)])
        for q in EXTRA + [f"/v1/homes/{i}/timeline?hours={h}" for i in range(1, a.homes + 1) for h in (2, 6, 24)]:
            page.evaluate(f"fetch('{q}').then(r=>r.json()).catch(()=>0)")
            page.wait_for_timeout(250)
        app = ctx.new_page()
        app.on("response", keep)
        app.goto(BASE + "/app/")
        app.evaluate("fetch('/v1/app/quick',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'})")
        app.wait_for_timeout(800)
        visit(app, BASE + "/app/", APP)
        b.close()
    with open(a.out, "w") as f:
        json.dump({"recorded_at": time.time(), "responses": got}, f, separators=(",", ":"))
    print(f"recorded {len(got)} answers -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
