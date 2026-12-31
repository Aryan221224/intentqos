#!/usr/bin/env python3
"""Build IntentQoS Live: the whole system as a static website that runs in any browser.

    python3 scripts/build_showcase.py [--out site]

Every UI is the real page from this repository with showcase/iq-sim.js loaded first. That script answers the
page's API calls in place of the servers, from recordings of the real software:

  router engine   results/replay.json (150 s of the engine on the namespace testbed, and an example day behind it that the
                  engine computed from pretended traffic: scripts/record_replay.py)
  controller      showcase/data/controller.json (the real controller and its simulated fleet, scripts/record_showcase.py)
  home kit        results-systemsim/evidence (the full-system run on OpenWrt 25.12.6: install log, Test Kit reports)

The output is plain files. To publish: build, then push the contents of site/ to the gh-pages branch, which GitHub
Pages serves at https://aryan221224.github.io/intentqos/.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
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
    ('href="/v1/export/libreqos"', 'href="data/libreqos-overrides.sh" download'),
    ('href="/app/"', 'href="phone-app.html"'), ('"/app/"', '"phone-app.html"'), ('href="/kit.css', 'href="kit.css'),
    ('href="/icon.png', 'href="icon.png'), ('src="/icon.png', 'src="icon.png'),
]
MEASURED = "results-2.1"                                    # the comparison with SQM, cake-autorate and the version before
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


def words() -> dict:
    """The word lists of the router's question box, so that the demo understands what the router understands."""
    from intentqos import nlintent as N
    from intentqos import questions as Q
    out = {k: getattr(Q, k).pattern for k in ("HI", "WHY", "DOWN", "PAUSE", "WHO", "DATA", "LOADS", "FAST", "OKAY", "WILL")}
    return {**out, "RESUME": N.RESUME.pattern, "WHAT": Q.WHAT, "LABEL": Q.LABEL, "EXAMPLES": Q.EXAMPLES, "KIND_HI": Q.KIND_HI,
            **{k: getattr(N, k) for k in ("HINDI", "HINDI_SCRIPT", "NUMBERS", "WORDS", "WHOLE", "WHOLE_NAME", "REALTIME_WORDS", "FILM_WORDS", "THROUGHPUT_WORDS", "WISH", "DEMAND")}}


def engine_js() -> str:
    rec = json.loads(read("results/replay.json"))
    rec["words"] = words()
    return "window.IQ_REC=" + json.dumps(rec, separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/") + ";"


def console_page(out: str) -> str:
    """The router console with the engine recording embedded (its own replay mode), on the shared wall clock."""
    rec = json.loads(read("results/replay.json"))
    figs = {}
    for f in (rec.get("experiments") or {}).get("figures", []):
        if os.path.exists(os.path.join(ROOT, f)):
            copy(f, out, f"reports/{os.path.basename(f)}")
            figs[f] = f"reports/{os.path.basename(f)}"
    from build_replay import about
    html = page("intentqos/web/console.html", "console", "router")
    more = json.dumps({"force": True, "description": about(rec), "figures": figs})
    html = html.replace('<script>\n"use strict";', '<script src="data/engine.js"></script>\n<script>window.IQ_REPLAY = Object.assign(window.IQ_REC, '
                        + more + ');</script>\n<script>\n"use strict";', 1)
    # what is done on this page is done on all of them: the page asks the same stand-in for the router as the phone app
    for old, new in (("function frame() { return R.frames[S.rp.i]; }\n", "function frame() { return IQ_LIVE.recorded(R, S.rp.i); }\n"),
                     ("function replayGet(path) {\n", 'function replayGet(path) {\n  if (/^\\/api\\/(?!state|history)/.test(path)) {\n    const x = IQ_LIVE.answer(R, S.rp.i, "GET", path);\n'
                      '    if (x) return x.status < 400 ? Promise.resolve(x.data) : Promise.reject(new Error(path));\n  }\n'),
                     ("async function replaySend(method, path, body) {\n", 'async function replaySend(method, path, body) {\n'
                      '  if (path.startsWith("/api/")) { const x = IQ_LIVE.answer(R, S.rp.i, method, path, body); if (x) return x; }\n')):
        if old not in html:
            raise SystemExit(f"console.html: not found: {old[:50]}")
        html = html.replace(old, new, 1)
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
    from intentqos import __version__
    return {
        "version": __version__,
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
                       "firmware": "OpenWrt 25.12.6", "version": __version__, "python": "3.13"},
        },
        "run": {"scenarios": [{"ID": r["id"], "Name": r["name"], "Desc": r["desc"]} for r in run["results"]], "phases": phases, "rows": run["scenarios"]},
        "failover": {"phases": fphases},
        "run_report": f"reports/{REPORTS['run']}.html",
        "failover_report": f"reports/{REPORTS['failover']}.html",
        "reports": [{"id": k, "title": v["title"], "router": v.get("router", ""), "scenarios": v.get("scenarios") or [],
                     "note": v.get("note", ""), "summary": v.get("summary", ""), "verdict": v.get("verdict", "")} for k, v in rep.items()],
    }


COMPARE = [  # scenario, what happens in the home, [(metric, what it is for the household, unit)]
    ("s6_everyone", "Everybody at once: a call, a game, two TVs in 4K, browsing, 24 torrent connections and a backup",
     [("audio_down.owd_p99", "worst delay of the call", "ms"), ("tv_mean_bitrate_mbps", "picture on the TVs", "Mbit/s"),
      ("browse.page_load_ms_p95", "a slow web page opens in", "ms"), ("torrent.goodput_mbps", "what gives way: the torrent", "Mbit/s")]),
    ("s2_wan_drop", "The line falls to a fifth of its speed in the middle of a call",
     [("recovery_s", "until the call is good again", "s"), ("audio_down_settled.owd_p99", "worst delay from then on, what you hear", "ms"),
      ("audio_up_settled.owd_p99", "worst delay from then on, what the others hear", "ms"), ("tv_stream.rebuffer_s", "the TV stands still for", "s")]),
    ("s8_line_back", "The line was slow for a while and carries its full speed again",
     [("audio_down_slow.owd_p99", "worst delay of the call while it is slow", "ms"), ("download_back_s", "until the download has its speed back", "s")]),
    ("s10_slow_evening", "The provider's network is slow this evening, and at home only a film, a call and a game are on",
     [("audio_down_settled.owd_p99", "worst delay of the call", "ms"), ("game_down_settled.owd_p99", "worst delay of the game", "ms")]),
    ("s11_unsteady_line", "The line is a Wi-Fi that others share, or a mobile network: another speed every second or two",
     [("audio_down.owd_p99", "worst delay of the call, what you hear", "ms"), ("audio_up.owd_p99", "worst delay, what the others hear", "ms"),
      ("browse.page_load_ms_p95", "a slow web page opens in", "ms"), ("download_alone_share_pct", "how much of the line a download gets", "%")]),
    ("s7_cloudgame", "A game that runs in the cloud, beside a call, a TV in 4K, browsing and a torrent",
     [("game_frames.late_pct", "pictures of the game that come too late", "%"), ("audio_down.owd_p99", "worst delay of the call", "ms"),
      ("tv_stream.mean_bitrate_mbps", "picture on the TV", "Mbit/s")]),
]
ARMS = [("noqos", "No QoS", "the modem's own queue"), ("sqm", "SQM", "CAKE at a fixed speed"), ("autorate", "cake-autorate", "CAKE that follows the line"),
        ("adaptive_ml", "IntentQoS", "this version")]


def compare(summary: dict) -> str:
    """The tour's comparison, from the medians in results-2.1/summary.json; "" when nothing has been measured."""
    from headline import num
    body, runs = [], set()
    for sc, what, metrics in COMPARE:
        got = {m["path"]: m["arms"] for m in summary.get(sc, {}).get("metrics", [])}
        rows = [(path, label, unit, got[path]) for path, label, unit in metrics if path in got]
        if not rows:
            continue
        body.append(f'<tr class="sc"><th colspan="{len(ARMS) + 1}" scope="colgroup">{what}</th></tr>')
        for path, label, unit, arms in rows:
            runs.update(x["n"] for x in arms.values())
            cells = "".join(f'<td{" class=us" if a == "adaptive_ml" else ""}>{num((arms.get(a) or {}).get("median"), path)}</td>' for a, *_ in ARMS)
            body.append(f'<tr><th scope="row">{label},&nbsp;<small>{unit}</small></th>{cells}</tr>')
    if not body:
        return ""
    head = "".join(f'<th scope="col"{" class=us" if a == "adaptive_ml" else ""}>{n}<small>{d}</small></th>' for a, n, d in ARMS)
    n = f"{min(runs)} runs" if len(runs) == 1 else f"{min(runs)} to {max(runs)} runs"
    return f"""<section class="s" id="compare"><div class="wrap">
  <h2>The same evening, four ways</h2>
  <p class="intro">The same household and the same traffic on the same 100/20 Mbit/s line, without anything, with the two free tools that people who know about slow lines install, and with IntentQoS.</p>
  <div class="tw"><table class="cmp">
    <thead><tr><td></td>{head}</tr></thead>
    <tbody>{"".join(body)}</tbody>
  </table></div>
  <p class="small muted" style="margin-top:12px">Medians of {n} each; a “worst delay” is the 99th percentile, one way. Real traffic through a real Linux 6.18 kernel over an <b>emulated</b> line, not a router on a shelf.
  On a line that never changes, SQM looks after calls just as well: the difference is what happens when the line changes, when a game runs in the cloud, and on the TVs. What gives way is the torrent. <a href="reports/evaluation.html">Every run, with ranges and tests</a>.</p>
</div></section>
"""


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
    try:
        measured = json.loads(read(f"{MEASURED}/summary.json"))
    except OSError:
        measured = {}
    write(out, "index.html", read("showcase/index.html").replace("<!--COMPARE-->\n", compare(measured), 1))
    if os.path.isdir(os.path.join(SC, "img")):
        shutil.copytree(os.path.join(SC, "img"), os.path.join(out, "img"))
    # data the in-browser backend answers from
    write(out, "data/engine.js", engine_js())
    copy("showcase/data/controller.json", out, "data/controller.json")
    rec = json.loads(read("showcase/data/controller.json"))["responses"]
    write(out, "data/libreqos-overrides.sh", rec.get("GET /v1/export/libreqos", {}).get("text", "#!/bin/sh\n"))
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
    copy(f"{MEASURED if measured else 'results'}/report.html", out, "reports/evaluation.html")
    for v in REPORTS.values():
        copy(f"results-systemsim/evidence/testkit-reports/{v}.html", out, f"reports/{v}.html")
    write(out, ".nojekyll", "")
    size = sum(os.path.getsize(os.path.join(dp, f)) for dp, _, fs in os.walk(out) for f in fs)
    print(f"built {out}: {len(PAGES) + 1} pages, {size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
