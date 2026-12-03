#!/usr/bin/env python3
"""Build IntentQoS Live: the whole system as a static website that runs in any browser.

    python3 scripts/build_showcase.py [--out site]

Every UI is the real page from this repository with showcase/iq-sim.js loaded first. That script answers the
page's API calls in place of the servers, from recordings of the real software:

  router engine   results/replay.json (150 s of the engine on the namespace testbed, scripts/record_replay.py)
  controller      showcase/data/controller.json (the real controller and its simulated fleet, scripts/record_showcase.py)
  home kit        results-systemsim/evidence (the full-system run on OpenWrt 25.12.6: install log, Test Kit reports)

The output is plain files. To publish: build, then push the contents of site/ to the gh-pages branch, which GitHub
Pages serves at https://aryan221224.github.io/intentqos/.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SC = os.path.join(ROOT, "showcase")
EVID = os.path.join(ROOT, "results-systemsim", "evidence")

# (output page, source page, page id for iq-sim.js, tour anchor to return to)
PAGES = [
    ("router-console.html", "intentqos/web/console.html", "console", "router"),
    ("phone-app.html", "controller/web/app.html", "app", "phone"),
    ("operator-console.html", "controller/web/ops.html", "ops", "operator"),
    ("kit-console.html", "controller/web/kit.html", "kitconsole", "kit"),
    ("router-setup.html", "kit/web/router.html", "router", "kit"),
    ("test-kit.html", "kit/web/testkit.html", "testkit", "kit"),
    ("4g-bridge.html", "kit/web/bridge.html", "bridge", "kit"),
    ("operator-console-start.html", "kit/web/console_start.html", "start", "kit"),
]
# absolute paths the servers resolve, rewritten to files next to the page
REWRITE = [
    ("url(/fonts/", "url(fonts/"), ('href="/app/icon-192.png', 'href="app-icon-192.png'),
    ('href="/app/manifest.webmanifest', 'href="app-manifest.webmanifest'), ('"/app/sw.js', '"app-sw.js'),
    ('src="/kit/qrcode.js', 'src="vendor/qrcode.js'), ('href="/ops/home-console.html?gw=', 'href="router-console.html?gw='),
    ('href="/ops/#home/', 'href="operator-console.html#home/'), ('href="/ops/"', 'href="operator-console.html"'),
    ('href="/app/"', 'href="phone-app.html"'), ('"/app/"', '"phone-app.html"'), ('href="/kit.css', 'href="kit.css'),
    ('href="/icon.png', 'href="icon.png'), ('src="/icon.png', 'src="icon.png'),
]
REPORTS = {  # real Test Kit reports from the full-system run, as the kit console and the Test Kit list them
    "run": "IntentQoS-test-2026-11-24_0327",
    "failover": "IntentQoS-test-2026-11-24_1354",
}


def read(p: str) -> str:
    with open(os.path.join(ROOT, p), encoding="utf-8") as f:
        return f.read()


def write(out: str, name: str, text: str) -> None:
    p = os.path.join(out, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)


def copy(src: str, out: str, name: str) -> None:
    p = os.path.join(out, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    shutil.copyfile(os.path.join(ROOT, src), p)


def page(src: str, pid: str, tour: str, extra_head: str = "") -> str:
    html = read(src)
    for a, b in REWRITE:
        html = html.replace(a, b)
    inject = (f'<script>window.IQ_SHOW={{page:"{pid}",tour:"{tour}"}};</script>\n<script src="iq-sim.js"></script>\n'
              '<meta name="description" content="IntentQoS Live: the real IntentQoS UI, running in your browser on recorded data">\n' + extra_head)
    html = re.sub(r'(<meta charset="utf-8">)', lambda m: m.group(1) + "\n" + inject, html, count=1, flags=re.I)
    left = re.findall(r'(?:src|href)="/(?!/)[^"]*"|url\(/(?!/)[^)]*\)', html)
    if left:
        raise SystemExit(f"{src}: absolute paths left after rewriting: {left[:5]}")
    return html


def console_page(out: str) -> str:
    """The router console with the engine recording embedded (its own replay mode), on the shared wall clock."""
    rec = json.loads(read("results/replay.json"))
    rec["force"] = True
    rec["description"] = (f"Recorded {rec.get('recorded', '')} on the namespace testbed: a video call, an ISO download, a backup, "
                          "three TVs and a game; the link drops to 20/5 Mbit/s, a work call is prioritised, and the link recovers.")
    figs = {}
    for f in (rec.get("experiments") or {}).get("figures", []):
        p = os.path.join(ROOT, f)
        if os.path.exists(p):
            with open(p, "rb") as fh:
                figs[f] = "data:image/png;base64," + base64.b64encode(fh.read()).decode()
    rec["figures"] = figs
    html = page("intentqos/web/console.html", "console", "router")
    data = json.dumps(rec, separators=(",", ":")).replace("</", "<\\/")
    html = html.replace('<script>\n"use strict";', f"<script>window.IQ_REPLAY={data};</script>\n<script>\n\"use strict\";", 1)
    # plain-language requests in the recording: the same parser as the router (a port of intentqos/nlintent.py in iq-sim.js)
    hook = ('async function replaySend(method, path, body) {\n'
            '  if (method === "POST" && path === "/api/intents/parse" && window.IQ_PARSE) {\n'
            '    const devs = {}; for (const d of (S.state && S.state.devices) || []) devs[d.ip] = devName(d.ip);\n'
            '    const p = window.IQ_PARSE(String((body || {}).text || ""), devs, "192.168.50.10");\n'
            '    if (!p.ok) return {status: 400, data: p};\n'
            '    if (!body.confirm) return {status: 200, data: p};\n'
            '    const r = await replaySend("POST", "/api/intents", {...p.request});\n'
            '    return {status: r.status, data: {...r.data, understood: p.understood}};\n'
            '  }\n')
    if "async function replaySend(method, path, body) {\n" not in html:
        raise SystemExit("console.html: replaySend not found")
    html = html.replace("async function replaySend(method, path, body) {\n", hook, 1)
    # every open page plays the same second of the recording
    sync = ('<script>try{if(S.replay&&R){S.rp.i=Math.floor(Date.now()/1000)%R.frames.length;}}catch(e){}</script>\n')
    html = html.replace("</body>", sync + "</body>", 1)
    return html


def kit_data() -> dict:
    """What the home-kit pages show, taken from the full-system run on OpenWrt 25.12.6."""
    rep = {k: json.loads(read(f"results-systemsim/evidence/testkit-reports/{v}.json")) for k, v in REPORTS.items()}
    run = rep["run"]
    phases, t = [], 0.0
    for i, (res, row) in enumerate(zip(run["results"], run["scenarios"])):
        sides = [s for s in ("off", "on") if isinstance(res.get(s), dict) and res[s].get("samples")]
        for k, side in enumerate(sides):
            sm = res[side]["samples"]
            t0 = sm[0]["t"]
            samples = [{"t": round(s["t"] - t0, 2), "rtt": s["rtt"]} for s in sm]
            span = max(1.0, samples[-1]["t"])
            speed = 5.0
            tput = row.get(f"{side}_tput") or ""
            dn =float(m.group(1)) if (m := re.search(r"↓\s*(\d+(?:\.\d+)?)", tput)) else 0.0
            up = float(m.group(1)) if (m := re.search(r"↑\s*(\d+(?:\.\d+)?)", tput)) else 0.0
            name = res["name"] + (f": IntentQoS {side}" if len(sides) > 1 else "")
            phases.append({"name": name, "start": t, "end": t + span / speed, "speed": speed, "samples": samples,
                           "down": dn, "up": up, "row": i, "last": k == len(sides) - 1})
            t += span / speed
    fo = rep["failover"]
    fs = (fo.get("failover") or [{}])[0].get("samples") or []
    fphases = []
    if fs:
        cut = next((s["t"] for s in fs if s["rtt"] < 0), fs[len(fs) // 3]["t"])
        a = [s for s in fs if s["t"] < cut]
        b = [{"t": round(s["t"] - cut, 2), "rtt": s["rtt"]} for s in fs if s["t"] >= cut]
        fphases = [{"name": "Failover test: on the fibre line, IntentQoS on", "start": 0, "end": a[-1]["t"] / 4 if a else 3, "speed": 4, "samples": a, "down": 0, "up": 0},
                   {"name": "Failover test: move the WAN cable to the 4G Bridge laptop", "start": a[-1]["t"] / 4 if a else 3,
                    "end": (a[-1]["t"] / 4 if a else 3) + max(3, b[-1]["t"] / 4 if b else 6), "speed": 4, "samples": b, "down": 0, "up": 0,
                    "waiting": "Move the router's WAN cable from the fibre modem to the 4G Bridge laptop now"}]
    install = [
        (0.5, "Uploading IntentQoS to the router (918 KiB)"),
        (2.0, "router: OpenWrt 25.12.6, CPU aarch64, packages: apk"),
        (3.0, "installing: python3-light python3-codecs python3-email python3-urllib python3-openssl python3-logging kmod-sched-core tc-full (a few minutes on a router)"),
        (11.0, "dependencies ready: Python 3.13, tc (iproute2), nftables"),
        (12.5, "files installed to /usr/lib/intentqos"),
        (14.0, "configured: LAN br-lan (192.168.8.0/24, console on 192.168.8.1:8080), WAN eth1, plan 100/20 Mbit/s"),
        (15.0, "turned off flow offloading (offloaded packets skip the shaper); uninstall restores it"),
        (17.5, "engine running"),
        (19.0, "paired with the Operator Console at 192.168.8.214: the router enrols over the signed agent protocol"),
        (21.5, "the router enrolled and reports to the Operator Console every 15 s"),
    ]
    return {
        "source": "results-systemsim/evidence (full-system run on the official OpenWrt 25.12.6 image, 23-24 Nov 2026)",
        "console_steps": ["Checking this laptop (ports 8088, 8443 and 47815 are free)", "Opening the firewall for the kit programs",
                          "Creating the operator certificate", "Starting the controller", "Listening for the kit programs on the home network",
                          "Ready: opening the kit page"],
        "router": {
            "routers": [{"ip": "192.168.8.1", "label": "OpenWrt 25.12.6", "ssh": True}],
            "consoles": [{"name": "IntentQoS Operator Console", "ip": "192.168.8.214", "https": "https://192.168.8.214:8443"}],
            "facts": {"model": "QEMU QEMU Virtual Machine (router VM sized like a MediaTek MT7981B)", "description": "OpenWrt 25.12.6 r33311-981c978eff",
                      "machine": "aarch64", "free_kb": 83000, "internet": "yes", "installed": "", "python": "", "gl": "", "hwnat": ""},
            "job": [[t, l] for t, l in install],
            "result": {"key": "shown once on the real router (hidden in this showcase)", "lan": "br-lan", "subnet": "192.168.8.0/24", "wan": "eth1",
                       "firmware": "OpenWrt 25.12.6", "version": "2.0.0", "python": "3.13"},
        },
        "run": {"scenarios": [{"ID": r["id"], "Name": r["name"], "Desc": r["desc"]} for r in run["results"]], "phases": phases, "rows": run["scenarios"]},
        "failover": {"phases": fphases},
        "run_report": f"reports/{REPORTS['run']}.html",
        "failover_report": f"reports/{REPORTS['failover']}.html",
        "reports": [{"id": k, "title": v["title"], "router": v.get("router", ""), "scenarios": v.get("scenarios") or [],
                     "note": v.get("note", ""), "summary": v.get("summary", ""), "verdict": v.get("verdict", "")} for k, v in rep.items()],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "site"))
    a = ap.parse_args()
    out = a.out
    if os.path.isdir(out):
        shutil.rmtree(out)
    os.makedirs(out)
    for name, src, pid, tour in PAGES:
        write(out, name, console_page(out) if pid == "console" else page(src, pid, tour))
    # the hub and the script every page loads
    for f in os.listdir(SC):
        p = os.path.join(SC, f)
        if os.path.isfile(p):
            shutil.copyfile(p, os.path.join(out, f))
    if os.path.isdir(os.path.join(SC, "img")):
        shutil.copytree(os.path.join(SC, "img"), os.path.join(out, "img"))
    # data the in-browser backend answers from
    rec = json.loads(read("results/replay.json"))
    eng = {k: rec[k] for k in ("recorded", "frames", "history", "marks", "modes", "system", "setup", "model", "inspect") if k in rec}
    write(out, "data/engine.json", json.dumps(eng, separators=(",", ":")))
    copy("showcase/data/controller.json", out, "data/controller.json")
    write(out, "data/kit.json", json.dumps(kit_data(), separators=(",", ":")))
    # static files the pages use
    for d in ("intentqos/web/fonts", "controller/web/fonts"):
        for f in os.listdir(os.path.join(ROOT, d)):
            copy(f"{d}/{f}", out, f"fonts/{f}")
    copy("controller/web/vendor/qrcode.js", out, "vendor/qrcode.js")
    copy("kit/web/kit.css", out, "kit.css")
    copy("kit/web/icon.png", out, "icon.png")
    for f in ("icon-192.png", "icon-512.png", "icon-maskable-512.png"):
        copy(f"controller/web/pwa/{f}", out, f"app-{f}")
    man = json.loads(read("controller/web/pwa/manifest.webmanifest"))
    man["start_url"] = "phone-app.html"
    man["scope"] = "./"
    for i in man.get("icons", []):
        i["src"] = "app-" + os.path.basename(i["src"])
    write(out, "app-manifest.webmanifest", json.dumps(man, indent=1))
    write(out, "app-sw.js", "/* the showcase does not cache: every page reads the recordings fresh */\n")
    # evidence, as published in the repository
    copy("results/report.html", out, "reports/evaluation.html")
    for v in REPORTS.values():
        copy(f"results-systemsim/evidence/testkit-reports/{v}.html", out, f"reports/{v}.html")
    write(out, ".nojekyll", "")
    size = sum(os.path.getsize(os.path.join(dp, f)) for dp, _, fs in os.walk(out) for f in fs)
    print(f"built {out}: {len(PAGES) + 1} pages, {size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
