"""The healer's eyes and hands on the router: facts from the readings and the engine, repairs with OpenWrt's own tools.

Runs in its own thread, so a slow command never delays the shaping. On anything that is not OpenWrt (the lab) it only
looks after the shaping and reads what is there.
"""
from __future__ import annotations

import json
import os
import shlex
import threading
import time

from . import enforce
from .airwaves import AirControl, WifiSettings
from .guard import Guard
from .healer import Healer
from .vitals import Vitals, at_work, run_cmd, run_script

CALLS = ("voip", "video", "gaming")
RESOLV = "/tmp/resolv.conf.d/resolv.conf.auto"  # nosec B108 -- written by OpenWrt's netifd, read by its DNS service


def _write(path: str, text: str, append: bool = False) -> bool:
    try:
        with open(path, "a" if append else "w") as f:
            f.write(text)
        return True
    except OSError:
        return False


def _read(path: str) -> str:
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def enabled(name: str, where: str = "/etc/rc.d") -> bool:
    """Does the router start this service by itself? One that somebody has switched off is not a fault."""
    try:
        return any(x[:1] == "S" and x[3:] == name for x in os.listdir(where))
    except OSError:
        return False


class Running:
    """Is a service's process there? Its number is looked up once; after that one small file tells."""

    def __init__(self, find=lambda name: run_cmd(["pidof", name]) or "", read=_read):
        self.find, self.read, self.pid = find, read, {}

    def __call__(self, name: str) -> bool:
        if name in self.pid and self.read(f"/proc/{self.pid[name]}/comm") == name[:15]:
            return True
        self.pid.pop(name, None)
        got = self.find(name).split()
        if got:
            self.pid[name] = got[0]
        return bool(got)


class Hands:
    """The repairs. Each uses the router's own service scripts (which are never cut off half-way) and changes no saved setting."""

    def __init__(self, wan: str, backup=lambda: None, run=run_cmd, script=run_script, write=_write, read=_read, extra: dict | None = None):
        self.wan, self.backup, self.run, self.script, self.write, self.read = wan, backup, run, script, write, read
        self.extra = extra or {}               # repairs only the engine can do: restore_shaping, free_memory
        self.service = ""

    def _iface(self, dev: str | None, key: str = "interface") -> str | None:
        """OpenWrt's name (or the port underneath) for the interface that uses this device."""
        try:
            for i in json.loads(self.run(["ubus", "call", "network.interface", "dump"]) or "{}").get("interface", []):
                if dev and dev in (i.get("l3_device"), i.get("device")):
                    return i.get(key)
        except ValueError:
            pass
        return None

    def do(self, name: str) -> bool:
        if name in self.extra:
            return self.extra[name]() is not False
        f = getattr(self, "_" + name, None) if name.replace("_", "").isalpha() else None
        return f() is not False if f and name not in ("iface",) else False

    def _restart_dns(self):
        return self.script(["/etc/init.d/dnsmasq", "restart"])

    def _other_dns(self):
        return "IntentQoS" in self.read(RESOLV) or self.write(RESOLV, "# added by IntentQoS until the line reconnects\nnameserver 1.1.1.1\nnameserver 9.9.9.9\n", True)

    def _renew_wan(self):
        n = self._iface(self.wan)
        return bool(n) and self.script(["ifup", n])

    def _restart_port(self):
        dev, n = shlex.quote(self._iface(self.wan, "device") or self.wan), self._iface(self.wan)     # one script: the port comes back even if the engine ends in between
        return self.script(["sh", "-c", f"ip link set {dev} down; sleep 3; ip link set {dev} up" + (f"; sleep 3; ifup {shlex.quote(n)}" if n else "")])

    def _restart_backup(self):
        n = self._iface(self.backup())
        return bool(n) and self.script(["ifup", n])

    def _start_wifi(self):
        return self.script(["wifi", "up"])

    def _start_service(self):
        return bool(self.service) and self.script([f"/etc/init.d/{self.service}", "start"])

    def _bigger_table(self):
        p = "/proc/sys/net/netfilter/nf_conntrack_max"
        n = int(self.read(p) or 0)
        return bool(n) and self.write(p, str(min(262144, 2 * n)))

    def _set_clock(self):
        return self.script(["/etc/init.d/sysntpd", "restart"])


class Care:
    def __init__(self, eng, every_s: float = 10.0):
        self.eng, self.every = eng, every_s
        self.openwrt = os.path.exists("/etc/openwrt_release")
        self.vitals = Vitals(wan=eng.wan_primary, lan=eng.lan)
        self.hands = Hands(eng.wan_primary, backup=lambda: (eng.failover.backup or {}).get("dev"),
                           extra={"restore_shaping": eng.restore_shaping, "simpler_queues": eng.simpler_queues, "free_memory": self._free_memory})
        self.healer = Healer(self.facts, self.hands.do, in_use=self.in_use, emit=eng.emit, done=self._tell_the_operator)
        self.air = AirControl(eng.cfg, emit=eng.emit, quiet=lambda: not self.in_use())     # the Wi-Fi's channel and turns
        self.wifi = WifiSettings(eng.emit)
        self.guard = Guard(eng.cfg, eng.lan, run=lambda cmd, inp=None: enforce.run(cmd, inp, check=False), emit=eng.emit, name=lambda ip: eng.devices.get(ip, ip))
        self.heal = bool(eng.cfg["healer"]["enabled"])
        self.runs, self.wanted = Running(), enabled
        eng.locator.crowded = self.air.crowded
        self._air_t = -1e9
        self.readings: list[dict] = []
        self.running = False

    # ------------------------------------------------------------------ facts
    def facts(self) -> dict:
        e = self.eng
        f = {"shaping_ok": e.shaping_ok()}
        self.readings = self.vitals.read(wifi=self.openwrt)
        full = self.vitals.packets_fill_a_core or any(d.by_router and d.cap for d in (e.estimator.down, e.estimator.up))
        f["cpu_full"] = bool(full and getattr(e.backend, "host_leaf", False))                       # (there is something simpler)
        if not self.openwrt:
            self.readings = [r for r in self.readings if r["key"] != "dns"]
            return f
        r = {x["key"]: x for x in self.readings}
        bad = lambda k: r.get(k, {}).get("state") == "bad"                  # noqa: E731
        est = e.estimator
        heard = time.monotonic() - est.last_sample_t < 15 if est.enabled else not bad("dns")
        off = next((k[5:] for k, x in r.items() if k.startswith("wifi_") and x["value"] == "off"), None)
        self.hands.service = "dnsmasq" if self.wanted("dnsmasq") and not self.runs("dnsmasq") else ""
        if self.hands.service or at_work():               # name lookups fail because their service is down or just starting: that is the fault
            self.vitals.dns_fails = 0
        fo = e.failover.status()
        f.update(dns_ok=not (bad("dns") and self.vitals.dns_fails >= 2), internet=heard, wan_link=not bad("wan_link"), on_backup=est.on_backup,
                 cable_bad=f"{r['wan_errors']['value']} %" if bad("wan_errors") else None, wifi_off=off, service_down=self.hands.service or None,
                 conntrack_full=bad("connections"), clock_wrong="clock" in r and r["clock"]["state"] != "ok", memory_low=bad("memory_free"),
                 too_hot=bad("temperature"), backup_stuck=bool(fo.get("backup")) and (fo.get("backup") or {}).get("gateway") is None)
        return f

    def in_use(self) -> bool:
        """Is somebody in a call or a game?"""
        return any(a["label"] in CALLS and a.get("kbit_up", 0) > 15 for a in self.eng.xp.snapshot.get("apps", []))

    def _in_need(self) -> dict[str, str]:
        """mac -> why this device should get more turns in the air."""
        e = self.eng
        mac = {}
        for ip, m in list(e.devkeys.mac_of.items()):
            mac.setdefault(e.devkeys.key(ip), m)
        out = {}
        for a in e.xp.snapshot.get("apps", []):
            m = mac.get(a["ip"])
            if m and a["label"] in CALLS and a.get("kbit_up", 0) > 15:
                out[m] = "call"
        for ip, m in mac.items():
            if any(it.kind is None and it.covers(ip) for it in e.active_intents):
                out[m] = "boost"
        return out

    def _look_after_the_air(self) -> None:
        now = time.monotonic()
        if now - self._air_t >= 30.0:
            self._air_t = now
            self.air.step(now)
        want = self._in_need()
        self.air.weights(want)
        self.air.steer(want, now)
        self.wifi.step(now)

    def _tell_the_operator(self, entry: dict) -> None:
        self.eng.usp.event("Repair!", {"Fault": entry["fault"], "Action": ", then ".join(entry["did"]), "Result": entry["result"]})

    def _free_memory(self) -> bool:
        self.eng.history.trim()
        return _write("/proc/sys/vm/drop_caches", "1")

    # ------------------------------------------------------------------ thread and output
    def start(self) -> None:
        if self.running or not (self.heal or self.guard.on):
            return
        self.running = True
        threading.Thread(target=self._loop, daemon=True, name="care").start()

    def _loop(self) -> None:
        time.sleep(min(20.0, 2 * self.every))                    # let everything settle after a start
        while self.running and self.eng.running:
            for what, f in ((("healer", self.healer.step), ("wifi", self._look_after_the_air)) if self.heal else ()) + (("guard", self.guard.step),):
                try:
                    f()
                except Exception as ex:  # noqa: BLE001 -- looking after the router must never stop the engine
                    self.eng.emit(what, f"check failed ({type(ex).__name__}: {ex})", "error")
            time.sleep(self.every)

    def report(self) -> dict:
        order = {"ok": 0, "warn": 1, "bad": 2}
        worst = max((r["state"] for r in self.readings), key=order.get, default="ok")
        adv = self.healer.advice()
        return {"state": "bad" if adv else worst, "readings": self.readings, "repairs": self.healer.log[:20], "advice": adv, "in_use": self.in_use()}

    def summary(self) -> dict:
        r = self.report()
        return {"state": r["state"], "attention": [f"{x['label']}: {x['value']} {x['unit']}".strip() + (f" ({x['why']})" if x["why"] else "")
                                                   for x in r["readings"] if x["state"] != "ok"][:6],
                "repairs": r["repairs"][:3], "repaired": sum(x["result"] == "fixed" for x in self.healer.log), "advice": r["advice"]}
