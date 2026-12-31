#!/usr/bin/env python3
"""The router's page with a busy evening behind it, on any computer: the real engine on a pretend kernel, in real time.

    python3 scripts/ui_preview.py [--port 8099] [--key] [--app 8098] [--ops 8097]        then open http://127.0.0.1:8099/

For working on the screens and for screenshots. Everything on the page is computed by the engine from pretended traffic;
nothing is a measurement of a real network. --key: ask for the router key as a real router does. --app: the household's
phone app too (http://127.0.0.1:8098/app/, phone 9800000001; the code appears on the page), through a controller.
--ops: the provider's console (http://127.0.0.1:8097/ops/): this home and 240 simulated ones that speak the real
protocol, with two pretended weeks behind them, among them an update whose effect is known (6 ms less added delay).
"""
import argparse
import os
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]

from engine_harness import Home  # noqa: E402

from intentqos import httpd  # noqa: E402
from intentqos.api import make_handler  # noqa: E402

# the same home as in the lab (scripts/record_replay.py), and a camera at the door
LAP, PC, TV, TV2, TV3, CON, PHONE, NAS, CAM = (f"192.168.50.{n}" for n in (10, 11, 12, 13, 14, 15, 16, 17, 20))
NAMES = {LAP: ("Asha's laptop", "laptop", "Asha"), PC: ("Study desktop", "desktop", "Ravi"), TV: ("Living-room TV", "tv", None), TV2: ("Bedroom TV", "tv", None),
         TV3: ("Kids' TV", "tv", "Kabir"), CON: ("Game console", "console", "Kabir"), PHONE: ("Ravi's phone", "phone", "Ravi"), NAS: ("Home NAS", "nas", None),
         CAM: ("Door camera", "camera", None)}


def evening(h) -> None:
    for ip, (name, kind, person) in NAMES.items():
        h.eng.devreg.set(ip, name, kind, person)
    h.video_call(LAP, "52.112.10.20")                                          # an address of Microsoft's meeting service
    h.film(TV, 18, "45.57.10.20")                                              # one of Netflix's
    h.flow(CON, "198.51.100.60", 17, 3074, 30, 150, 60, 90)
    h.film(TV2, 6, "142.250.70.14")
    h.download(PC, 40)
    page = h.flow(PHONE, "198.51.100.77", 6, 443, 160, 1300, 40, 120, syn=True)
    page["pause"] = (0.5, 4.0)
    h.flow(CAM, "198.51.100.90", 6, 443, 8, 80, 60, 1100, syn=True)


def day_before(h) -> None:
    """A pretended day for the diary: a night without use, a cut line, Wi-Fi trouble, one evening with a slow provider."""
    now = int(time.time() // 60) * 60
    quiet = {"load": (0.1, 0.05), "line": (None, None), "delay": 2.0, "path": 10.0, "online": True, "backup": False, "wifi": set(), "top": [(PC, 900)], "cpu": 12, "dns": 14, "boost": [], "off": None}
    for m in range(1435, 3, -1):
        t = now - 60 * m
        hour = time.localtime(t).tm_hour
        r = {"t": t, "apps": {}, **quiet}
        if 7 <= hour <= 23:
            r["apps"] = {(PHONE, "web"): 96, (TV, "streaming"): 95} if hour >= 17 else {(LAP, "video"): 93, (PHONE, "web"): 97}
        if 700 <= m < 712:
            r.update(online=False, apps={})
        if 500 <= m < 523:
            r.update(wifi={LAP}, apps={(LAP, "video"): 41})
        if 212 <= m < 260:
            r.update(line=(38000, None), load=(0.98, 0.1), apps={(TV, "streaming"): 52, (PHONE, "web"): 74}, delay=9.0)
        h.eng.diary.rows.append(r)
    h.eng.estimator.down.cap_n = 1


def router_readings(h, tmp) -> None:
    """Readings as a small router gives them (this computer's own would confuse)."""
    v = [("uptime", "Running since", 9.2, "days"), ("load", "Work waiting for the processor", 0.21, ""), ("cpu", "Processor in use", 17, "%"), ("temperature", "Temperature", 58, "°C"),
         ("memory_free", "Memory free", 71, "%"), ("connections", "Connection table in use", 2, "%"), ("wan_link", "Cable in the internet port", "1 Gbit/s", ""), ("dns", "Name lookups", 14, "ms"), ("clock", "Clock", "right", "")]
    h.eng.care.readings = [{"key": k, "label": lb, "value": x, "unit": u, "state": "ok", "why": ""} for k, lb, x, u in v]
    h.eng.care.healer.log[:] = [{"t": round(time.time()) - 25300, "fault": "dns", "what": "name lookups do not answer", "what_hi": "वेबसाइटों के नाम नहीं मिल रहे थे", "did": ["restarted the DNS service"], "result": "fixed", "took_s": 21}]


def pretend_wifi(h) -> None:
    c = h.eng.care
    c.air.r = {f"phy{i}-ap0": {"ssid": "Our home", "band": b, "channel": ch, "width": w, "devices": n, "foreign": [x] * 5, "trial": None} for i, (b, ch, w, n, x) in enumerate([(2, 6, 20, 3, 0.31), (5, 36, 80, 4, 0.04)])}
    c.air.have = c.air.fair = True
    c.air.given = {"02:00:00:00:00:0a": 512}
    uci = "".join(f"wireless.radio{i}=wifi-device\nwireless.radio{i}.band='{b}'\nwireless.default_radio{i}=wifi-iface\nwireless.default_radio{i}.device='radio{i}'\n"
                  f"wireless.default_radio{i}.mode='ap'\nwireless.default_radio{i}.ssid='Our home'\nwireless.default_radio{i}.key='x'\n" for i, b in enumerate(("2g", "5g")))
    c.wifi.run = lambda cmd: uci if "show" in cmd else ""


def phone_app(h, port: int, api_port: int) -> None:
    import tempfile

    from controller import security as S
    from controller import server as SV
    from controller.core import Controller
    from intentqos.agent import Agent
    d = tempfile.mkdtemp()
    ctl = Controller(dict(SV.DEFAULTS, data_dir=d, demo_otp=True))
    now = time.time()
    ctl.db.x("INSERT INTO plans (code, name, down_mbit, up_mbit, boost_minutes, price_inr) VALUES ('H','Fibre 100',100,20,480,699)")
    sid = ctl.db.x("INSERT INTO subscribers (account, name, phone, plan_id, region, pop, olt, area, created) VALUES ('SN-100001','Asha Verma','9800000001',1,'North','GN','GN-OLT-07','Knowledge Park',?)", (now - 4e7,))
    ctl.db.x("INSERT INTO gateways (serial, claim_hash, subscriber_id, device_id, online, last_seen) VALUES ('S1',?,?,'d1',1,?)", (S.h("C"), sid, now))
    a = Agent(dict(h.cfg, agent=dict(h.cfg["agent"], state_path=os.path.join(d, "agent.json"), engine_api=f"http://127.0.0.1:{api_port}")))
    ctl.relay = lambda gw, m, p, b=None, by="", timeout=12.0: a._relay({"method": m, "path": p, "body": b})
    srv = httpd.Server(("127.0.0.1", port), SV.make_handler(ctl))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    print(f"http://127.0.0.1:{port}/app/", flush=True)


def provider(h, port: int, api_port: int) -> None:
    import random
    import subprocess
    import tempfile

    from controller import server as SV
    from controller.core import jdump
    from controller.db import DB
    from controller.simfleet import Fleet, control_server, diurnal
    from intentqos.agent import Agent
    d = tempfile.mkdtemp()
    conf = os.path.join(d, "controller.toml")
    with open(conf, "w") as f:
        f.write(f'listen = "127.0.0.1:{port}"\ndata_dir = "{d}"\ndemo_otp = true\nlab_quick_login = true\n')
    run = lambda *a: subprocess.Popen([sys.executable, *a], cwd=ROOT, stdout=subprocess.DEVNULL).wait()                       # noqa: E731
    run("-m", "controller.seed", "--config", conf, "--sim", "240")
    run("router/build_update.py", d)
    cfg = SV.load_config(conf)
    cfg["telemetry_interval_s"] = 15
    db, now, rnd = DB(os.path.join(d, "controller.db")), time.time(), random.Random(3)
    fleet = Fleet(cfg, f"http://127.0.0.1:{port}", None)
    ids = {g["serial"]: g["id"] for g in db.q("SELECT id, serial FROM gateways WHERE simulated=1")}
    db.x("UPDATE gateways SET enrolled=? WHERE simulated=1", (now - 40 * 86400,))
    fleet.homes[17].s["sick"] = "the cable to the internet port is out or broken: Push it in on both ends until it clicks."
    # an update finished a week ago: 40 % of the homes, the others are there to compare with
    done, start = now - 6.5 * 86400, now - 7 * 86400
    got = set(rnd.sample(sorted(ids.values()), 96))
    rid = db.x("INSERT INTO rollouts (kind, target, name, stages, stage, status, guardrails, created_by, created, stage_started, decisions) VALUES "
               "('software','2.0.4','software 2.0.4',?,2,'completed','{}','noc',?,?,?)",
               (jdump([{"pct": p, "min_minutes": 180} for p in (5, 20, 40)]), start, done, jdump([{"t": start + 14400 * i, "action": "advance", "by": "guardrail"} for i in (1, 2, 3)])))
    db.many("INSERT INTO rollout_members (rollout_id, gw, stage, assigned, status) VALUES (?,?,?,?,'ok')", [(rid, g, 0, start + 3600 * rnd.random()) for g in got])
    rows = []
    for home in fleet.homes:
        g, base, eve = ids[home.s["serial"]], rnd.lognormvariate(2.9, 0.45), rnd.uniform(0.2, 0.9)
        plan = home.s["down"] * 1000
        for hour in range(-14 * 24, 0):
            t = (now // 3600 + hour) * 3600
            load = diurnal(t)
            v = max(0.4, base * (0.7 + eve * load) + rnd.gauss(0, 4) - (6.0 if g in got and t > start + 3600 else 0.0))
            rows.append((g, t, "A" if v < 30 else "B" if v < 60 else "D", v, v / 2, v / 2, 1 + v / 30, 0.2, plan * 0.9, plan * load * 0.5, plan, 4.0))
    db.many("INSERT OR REPLACE INTO rollup5 VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    threading.Thread(target=SV.serve, args=(cfg,), daemon=True).start()
    time.sleep(1.5)
    threading.Thread(target=fleet.run, args=(False,), daemon=True).start()
    try:
        control_server(fleet, 8095)                                             # (the console's "Simulate a network problem")
    except OSError:
        print("port 8095 is taken: no simulated network problems here", flush=True)
    a = Agent(dict(h.cfg, agent=dict(h.cfg["agent"], enabled=True, controller_url=f"http://127.0.0.1:{port}", serial="LAB-GW-0001", claim_code="LAB-CLAIM-0001",
                                     state_path=os.path.join(d, "agent.json"), engine_api=f"http://127.0.0.1:{api_port}")))
    threading.Thread(target=a.run, daemon=True).start()
    v = next(x for x in os.listdir(d) if x.startswith("intentqos-update-"))
    print(f"http://127.0.0.1:{port}/ops/   (a software package to add: {os.path.join(d, v)})", flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8099)
    ap.add_argument("--key", action="store_true")
    ap.add_argument("--app", type=int, default=0)
    ap.add_argument("--ops", type=int, default=0)
    a = ap.parse_args()
    with Home(down=100, up=20, api={"require_auth": a.key, "listen": f"127.0.0.1:{a.port}"}) as h:
        evening(h)
        h.wall0 -= 130
        h.run(130)                                                              # two minutes of history for the charts
        day_before(h)
        router_readings(h, h.dir)
        pretend_wifi(h)
        srv = httpd.Server(("127.0.0.1", a.port), make_handler(h.eng))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        print(f"http://127.0.0.1:{a.port}/", flush=True)
        if a.app:
            phone_app(h, a.app, a.port)
        if a.ops:
            threading.Thread(target=provider, args=(h, a.ops, a.port), daemon=True).start()
        t, n = time.monotonic(), 0
        try:
            while True:
                h.run(0.2)
                n += 1
                time.sleep(max(0.0, t + 0.2 * n - time.monotonic()))
        except KeyboardInterrupt:
            return 0


if __name__ == "__main__":
    sys.exit(main())
