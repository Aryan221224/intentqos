"""IntentQoS engine daemon: wires the modules into the observe -> decide -> enforce loop.

    python3 -m intentqos.daemon --config config/testbed.toml [--set classifier.mode=rules] ...

Loop (every estimator tick, default 200 ms, once a second while nobody uses the line):
  1. read shaper counters            -> achieved throughput, per-class rates/queues
  2. capacity estimator              -> shaper rate per direction
  3. every 500 ms: close flow windows, classify flows, run intent leases,
     map flows to classes, sync nftables marks
  4. policy.decide -> policy.shield  -> transactional apply (verify / rollback)
  5. starvation check, heartbeat for the watchdog, history + snapshot for the API
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import signal
import sys
import threading
import socket
import struct
import time
import traceback

from . import TIN_NAMES, __version__
from . import config as C
from . import needs as N
from .apps import AppNames
from .capture import WINDOW_S, FlowTable, make_capture
from .classifier import Classifier
from .context import HouseSense
from .console import DeviceRegistry, GradeTracker, ProcStats, Scheduler, activity
from .manage import Managed, UsageMeter
from .enforce import Enforcer, FlowMarker, TcError, choose_backend, safe_plan
from .estimator import CapacityEstimator
from .features import long_rate, recent_rates
from .camara import QoDSessions
from .care import Care
from .cellular import CellularCeiling
from .experience import ExperienceTracker
from .failover import Failover
from .identity import Identity
from .insights import Diary, causes, slow_line, strip
from .intents import KINDS, WORK_DEVICES, Intent, IntentManager, covering
from .metrics import Events, History, demand_normalised_jain
from .offers import Offers
from .neighbours import DeviceKeys, lan_prefixes6, merge_subnets
from .netlink import DeviceBytes
from .outcome import OutcomeController
from .people import Presence, nudge
from .policy import decide, demand_by_tin, flow_tins, shield, significant, speaks_l4s
from .questions import Answers
from .twin import Twin
from .usp import Model as UspModel
from .uspsvc import Service as UspService
from .vitals import Processor
from .wifi import BottleneckLocator


MODE_NAME = {"all:calls": "all calls", "all:games": "all games", "all:films": "all films", "all:work": "working devices"}


TIN_OF = {name: tin for tin, name in TIN_NAMES.items()}


class Engine:
    def __init__(self, cfg: dict, timeseries_path: str | None = None):
        self.cfg = cfg
        self.t_start = time.time()
        data_dir = C.resolve(cfg, cfg["data"]["dir"])               # volatile: events, usage (tmpfs on routers)
        state_dir = C.resolve(cfg, cfg["data"].get("state_dir") or cfg["data"]["dir"])   # small files that must survive reboots
        os.makedirs(data_dir, exist_ok=True)
        os.makedirs(state_dir, exist_ok=True)
        self.events = Events(os.path.join(data_dir, "events.jsonl"))
        self.emit = self.events.emit
        self.managed = Managed(os.path.join(state_dir, "managed.json"))
        skipped = self.managed.overlay(cfg)
        if skipped:
            self.emit("config", f"managed config entries ignored (invalid): {', '.join(skipped)}", "warn")
        self.usage = UsageMeter(os.path.join(data_dir, "usage.json"))
        I = cfg["interfaces"]
        self.lan, self.wan = I["lan"], I["wan"]
        self.devreg = DeviceRegistry(os.path.join(state_dir, "devices.json"), cfg.get("devices", {}))
        self.lan_subnets_cfg = list(I["lan_subnets"])
        self.lan6: list[str] = []
        if I.get("lan_ipv6_auto", True):
            # the ISP-delegated IPv6 prefix is not known at install time: without it every IPv6 flow would be
            # invisible to classification (shaped only as one aggregate)
            self.lan6 = lan_prefixes6(self.lan)
            I["lan_subnets"] = merge_subnets(self.lan_subnets_cfg, self.lan6)
        self._last_lan6 = 0.0
        self.table = FlowTable(I["lan_subnets"])
        self.classifier = Classifier(cfg, lambda p: C.resolve(cfg, p), self.emit)
        self.estimator = CapacityEstimator(cfg, self.emit)
        self.intents = IntentManager(cfg, lambda p: C.resolve(cfg, p), self.emit)
        self.backend = choose_backend(cfg, self.lan, self.wan)
        self.marker = FlowMarker(self.backend, cfg, I["lan_subnets"])
        self.enforcer = Enforcer(self.backend, self.marker, self.emit)
        self.wan_primary = self.wan                          # the fibre; self.wan follows the active line
        self.failover = Failover(cfg, self.wan_primary, self.emit)
        self.xp = ExperienceTracker(cfg)                     # how each app is doing (header-only)
        self.locator = BottleneckLocator(cfg)                # Wi-Fi, line or upstream, per device
        self.identity = Identity(cfg, os.path.join(state_dir, "identity.json"))   # device types from DHCP and MAC
        self.cell = CellularCeiling(cfg)                     # radio-aware ceiling when the router has a modem
        self.outcome = OutcomeController(cfg, self.xp, self.backend.name)
        self.apps = AppNames(C.resolve(cfg, cfg["classifier"]["apps_path"]))     # who owns which address
        self.sense = HouseSense(rate=recent_rates, owner=self.apps.owner, expect=self.apps.expect)   # labels in the light of the whole device
        self.presence = Presence()                           # is anybody home? (stays on this router)
        self._last_presence = -1e9
        self._strangers: set = set()
        self.twin = Twin(self)                               # changes are tried on a copy of the home first
        self.boosted: list = []                              # what boosted devices use (needs.Use), counted on their lease
        self.diary = Diary()                                 # one row per minute for a day: why was it slow?
        self._diary_t = 0.0
        plan = {"down": cfg["link"]["down_mbit"] * 1000, "up": cfg["link"]["up_mbit"] * 1000}
        self.answers = Answers(self.diary, plan, lambda: self.devices, ready=self._ready, speed=self._speed, using=self._using,
                               health=lambda: self.care.report(), today=self._today, people=self.devreg.owners)
        self.care = Care(self)                               # router readings, self-healing (own thread)
        self.usp = UspService(UspModel(self), cfg["usp"]["socket"], cfg["usp"]["endpoint_id"], self.emit)    # the operator's standard link
        self.offers = Offers()                               # proactive boost offers (household decides)
        self.qod = QoDSessions(self)                         # CAMARA-shaped Quality-on-Demand sessions
        self.idents: dict = {}
        self._last_ident = 0.0
        self.devkeys = DeviceKeys(every=5.0)                 # dual stack: IPv6 addresses -> the device's key
        self._pause_extra: dict[str, str] = {}               # other addresses (IPv6) paused with a device
        self._last_fade = 0.0
        self.passive_rtt_ps = 0.0
        self._recorded_t = self.looked_t = -1e9
        self.resting, self._used_t = False, -1e9                                       # nobody uses the line: look less often
        self.processor, self._processor_t = Processor(), -1e9
        self.traffic = DeviceBytes(lambda: self.backend.devs.values())
        self.scheduler = Scheduler(os.path.join(state_dir, "schedules.json"), self.intents, self.emit)
        self.grade = GradeTracker()
        self.proc = ProcStats()
        self.paused = False                 # operator hold: safe baseline, no adaptive changes
        self.bypass_until: float | None = None   # A/B test window: no shaping at all until this wall time
        self.bypass_by = None
        self._dev_seen = None
        self.apply_log: collections.deque = collections.deque(maxlen=200)
        self._rates: collections.deque = collections.deque()
        self._last_sched = 0.0
        self.history = History()
        self.snapshot: dict = {}
        self.decisions: dict = {}
        self.flow_tin: dict = {}
        self.flows: list = []
        self.active_intents: list = []
        self.demand = None
        self.uses: list = []                                 # who uses what right now (needs.Use) ...
        self.need: dict | None = None                        # ... and what those apps need, per class
        self.shield_count = 0
        self.last_shield: list = []
        self.held = False
        self.prev_stats = None
        self.prev_t = None
        self.tin_view: dict = {"down": {}, "up": {}}
        self.thrown = 0.0                                    # what our queues throw away of the downloads (kbit/s, over 2 s) ...
        self._thrown_said = 0.0                              # ... and as it was when the shaper last changed
        self.loss: dict = {"down": 0.0, "up": 0.0}
        self.loss_rt: dict = {"down": 0.0, "up": 0.0}
        self.starve: dict = {}
        self.running = False
        self.paused_reason = None
        self.lock = threading.RLock()
        self.ts_path = timeseries_path
        self._ts = open(timeseries_path, "a") if timeseries_path else None
        hb = cfg["watchdog"]["heartbeat_path"]
        self.hb_path = hb
        self.wd_path = cfg["watchdog"].get("status_path") or os.path.join(os.path.dirname(hb), "watchdog.json")
        os.makedirs(os.path.dirname(hb), exist_ok=True)
        self.tick_s = cfg["estimator"]["tick_ms"] / 1000.0
        self._last_policy = 0.0
        self._now = time.monotonic()
        self._last_refresh = 0.0

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        # a fresh heartbeat first: a heartbeat file left by an engine that died earlier would otherwise make the
        # watchdog restore its safe plan in the middle of this setup
        self._heartbeat()
        rd = self.estimator.down.rate
        ru = self.estimator.up.rate
        plan = decide(self.cfg, {"down": rd, "up": ru}, _zero_demand(), [])
        shield(self.cfg, plan, None, self._bounds(), 0)
        self.enforcer.setup(plan)
        self._pause_again()                                 # what the household paused stays paused
        self.capture = make_capture(self.cfg, self.lan, self.table, self.emit)
        if not hasattr(self.capture, "proc"):
            self.capture.start()
        self.marker.attach_kernel(self.capture)
        self.estimator.dev = self.wan
        self.estimator.start()
        self.running = True
        self.care.start()
        if self.cfg["usp"]["enabled"]:
            self.usp.start()
        self.emit("engine", f"IntentQoS {__version__} started: backend={self.backend.name}"
                            f"{'/' + getattr(self.backend, 'leaf', '') if self.backend.name == 'htb' else ''}, "
                            f"classifier={self.classifier.mode}"
                            f"{'' if self.classifier.ml or self.classifier.mode != 'ml' else ' (no model: rules)'}, "
                            f"estimator={'on' if self.estimator.enabled else 'off'}", "info")

    def stop(self, state: str | None = None) -> None:
        self.running = False
        self.usp.stop()
        try:
            self.failover.stop()                    # our override route goes; the kernel's own routes stay
        except Exception:  # noqa: BLE001
            pass
        self.capture.stop()
        if self.estimator.prober:
            self.estimator.prober.stop()
        state = state or self.cfg["watchdog"]["exit_state"]
        try:
            if state == "passthrough":
                self.backend.teardown()
            else:
                self.backend.setup(safe_plan(self.cfg))
            self.marker.teardown()
        except Exception as e:  # noqa: BLE001
            print(f"teardown error: {e}", file=sys.stderr)
        self.usage.save()
        self._heartbeat(stopped=True)
        self.emit("engine", f"engine stopped; left the gateway in '{state}' state", "info")
        if self._ts:
            self._ts.close()

    @property
    def devices(self) -> dict:
        """ip -> friendly name (config [devices] merged with names set in the console)."""
        return self.devreg.names()

    def _bounds(self) -> dict:
        e = self.estimator
        return {"down": (e.down.min, e.down.max), "up": (e.up.min, e.up.max)}

    # ------------------------------------------------------------------ main loop
    def run(self) -> None:
        nxt = time.monotonic()
        while self.running:
            try:
                self.tick(time.monotonic())
            except Exception as e:  # noqa: BLE001 -- keep last-known-good policy, never crash the gateway
                msg = f"tick error ({type(e).__name__}: {e}); keeping last-known-good policy"
                self.emit("engine", msg, "error")
                traceback.print_exc()
                if self.snapshot:   # keep the console honest: fresh clock, the error, the event that says so
                    w = time.time()
                    self.snapshot = {**self.snapshot, "t": w, "uptime_s": round(w - self.t_start, 1),
                                     "error": msg[:400], "events": self.events.recent(80)}
            else:
                if self.snapshot and "error" in self.snapshot:
                    self.snapshot = {k: v for k, v in self.snapshot.items() if k != "error"}
            nxt = self._until_next(nxt)

    REST_KBIT, REST_AFTER_S, WAKE_BYTES = 40.0, 5.0, 2000

    def _until_next(self, nxt: float) -> float:
        """Wait for the next look: a fifth of a second, or a whole one while nobody uses the line. Then only two byte
        counters are read in between, and the first packets end the rest."""
        rest = self.resting
        seen = self.traffic.read() if rest else 0
        for _ in range(max(1, round(1.0 / self.tick_s)) if rest else 1):
            nxt += self.estimator.hurry() or self.tick_s
            d = nxt - time.monotonic()
            if d <= 0 or self.estimator.wait(d) or not self.running:        # late, or woken: the delay jumped, or a request came
                return time.monotonic()
            if rest:
                n = self.traffic.read()
                if n - seen > self.WAKE_BYTES or n < seen:
                    return time.monotonic()
                seen = n
        return nxt

    def wake(self) -> None:
        """Something was asked for: do not wait for the next look."""
        if self.estimator.prober is not None:
            self.estimator.prober.wake()

    def _rest(self, now: float, ach: dict) -> None:
        """Nobody has used the line for some seconds: look less often and probe less."""
        if ach["down"] + ach["up"] > self.REST_KBIT:
            self._used_t = now
        self.resting = now - self._used_t >= self.REST_AFTER_S

    def _read_stats(self, now: float):
        st = self.backend.stats()
        ach = {"down": 0.0, "up": 0.0}
        if self.prev_stats is not None and self.prev_t is not None:
            dt = max(1e-3, now - self.prev_t)
            for d in ("down", "up"):
                cur, prev = st.get(d, {}), self.prev_stats.get(d, {})
                if cur.get("total") and prev.get("total"):
                    ach[d] = max(0.0, (cur["total"]["bytes"] - prev["total"]["bytes"]) * 8 / dt / 1000.0)
                view = {}
                pk = dr = pk_rt = dr_rt = 0
                plan = self.enforcer.applied or {}
                for name, t in cur.get("tins", {}).items():
                    p = prev.get("tins", {}).get(name, {})
                    kbit = max(0.0, (t["bytes"] - p.get("bytes", 0)) * 8 / dt / 1000.0)
                    if t.get("avg_delay_us") is not None:
                        # CAKE keeps the last value while a class is idle: no packets now means no queue now
                        qms = t["avg_delay_us"] / 1000.0 if kbit > 0 or t.get("backlog") else 0.0
                    elif t.get("backlog"):
                        g = plan.get(d, {}).get("guarantee", {}).get(TIN_OF.get(name), 0.0) if plan else 0.0
                        qms = t["backlog"] * 8 / max(kbit, g, 64.0)
                    else:
                        qms = 0.0
                    dpk = max(0, t.get("packets", 0) - p.get("packets", 0))
                    ddr = max(0, t.get("drops", 0) - p.get("drops", 0))
                    pk += dpk
                    dr += ddr
                    if name in ("intent", "voice", "video"):
                        pk_rt += dpk
                        dr_rt += ddr
                    view[name] = {"kbit": round(kbit, 1), "backlog": t.get("backlog", 0), "drops": t.get("drops", 0),
                                  "drops_per_s": round(ddr / dt, 2), "queue_ms": round(qms, 2),
                                  "packets": t.get("packets", 0)}
                    # starvation detector: backlog but no service
                    key = (d, name)
                    if t.get("backlog", 0) > 0 and kbit == 0.0:
                        self.starve[key] = self.starve.get(key, 0.0) + dt
                    else:
                        self.starve[key] = 0.0
                self.tin_view[d] = view
                self.estimator.queued[d] = sum(x["backlog"] for x in view.values())
                self.estimator.held[d] = max((view[n]["queue_ms"] for n in ("voice", "video") if n in view), default=0.0)
                if d == "down":
                    # a download is queued here after it has come over the line: what we drop of it, the line has carried too
                    lost = dr * 1514 * 8 / dt / 1000.0
                    ach[d] += lost
                    a = plan.get("down") or {}
                    self.estimator.allowed["down"] = min(a.get("rate", 0.0), sum((a.get("most") or {}).get(TIN_OF.get(n), a.get("rate", 0.0))
                                                                                 for n, x in view.items() if x["kbit"] > 500.0))
                    self.thrown += (lost - self.thrown) * min(1.0, dt / 2.0)
                # drop rate at our shaper, smoothed (loss we cause on purpose to keep queues short)
                inst = dr / (pk + dr) if pk + dr else 0.0
                self.loss[d] = 0.8 * self.loss.get(d, 0.0) + 0.2 * inst
                # ... and in the realtime classes alone, which is what calls and games actually feel
                inst_rt = dr_rt / (pk_rt + dr_rt) if pk_rt + dr_rt else 0.0
                self.loss_rt[d] = 0.8 * self.loss_rt.get(d, 0.0) + 0.2 * inst_rt
        self.prev_stats, self.prev_t = st, now
        return ach

    def tick(self, now: float) -> None:
        self._now = now
        with self.lock:
            self._watch_failover(now)              # routing, not QoS: also during a no-QoS test window
            if self.bypass_until is not None:
                if time.time() < self.bypass_until:
                    self._watch(now)
                    return
                self.set_bypass(False, who="timer")
            self._tick(now)

    def _watch(self, now: float) -> None:
        """The no-QoS test window: change nothing, but keep measuring, so before and after can be compared."""
        wall = time.time()
        ach = self._device_rates(now)
        self._used_t, self.resting = now, False         # somebody is measuring
        self.estimator.watch(now, ach["down"], ach["up"])
        self.estimator.pace_probes(self.passive_rtt_ps, False)
        if now - self._last_policy >= WINDOW_S - 1e-3:
            self._last_policy = now
            self._policy_step(now, wall)
        self._heartbeat()                          # alive and deliberately not shaping: the watchdog stays quiet
        if now - self._last_policy < 1e-6:
            self._record(wall, ach)

    def _device_rates(self, now: float) -> dict:
        """What the network devices sent since the last look (the traffic classes and their counters are gone)."""
        cur = {}
        for d, dev in self.backend.devs.items():
            try:
                with open(f"/sys/class/net/{dev}/statistics/tx_bytes") as f:
                    cur[d] = int(f.read())
            except (OSError, ValueError):
                cur[d] = 0
        prev, t = self._dev_seen or (cur, now - 1.0)
        self._dev_seen = (cur, now)
        return {d: max(0.0, (cur[d] - prev[d]) * 8 / max(1e-3, now - t) / 1000.0) for d in ("down", "up")}

    def _pause_again(self) -> None:
        for ip, d in list(self.devreg.data.items()):
            pu = d.get("paused_until")
            if pu is not None and (pu == 0 or pu > time.time()):
                self.marker.pause(ip, None if pu == 0 else pu - time.time())

    def shaping_ok(self) -> bool:
        """Is what we put into the kernel still there? (A reconnecting PPPoE line, another QoS package or a person at the
        command line can remove it.)"""
        with self.lock:
            ap = self.enforcer.applied
            if self.bypass_until is not None or not ap or any(not os.path.exists(f"/sys/class/net/{d}") for d in self.backend.devs.values()):
                return True
            if (_trips(self.wd_path) or 0) > (getattr(self, "_wd_trips_seen", None) or 0):
                return True                                   # (the watchdog's safe plan; the next look puts ours back)
            t = time.monotonic()
            if t - self._marks[0] > 30.0:                     # (this one needs a program)
                self._marks = (t, self.marker.present())
            try:
                return self.backend.verify(ap) and self._marks[1]
            except TcError:
                return False

    def simpler_queues(self) -> bool:
        """fq_codel instead of CAKE inside the classes, until the next start: on a full processor that carries about a
        fifth more (systemsim/openwrt-one/shaper_cpu.py). They share between connections, not between devices."""
        if not getattr(self.backend, "host_leaf", False):
            return False
        self.backend.host_leaf = False
        return self.restore_shaping()

    _shaped, _marks = (0.0, False), (-1e9, True)

    def shaping_now(self) -> bool:
        """For the health answer, which needs no sign-in: is traffic shaped, as the kernel says, at most 4 s old."""
        t = time.monotonic()
        if t - self._shaped[0] > 4.0:
            self._shaped = (t, self.enforcer.applied is not None and "error" not in (self.snapshot or {}) and self.shaping_ok())
        return self._shaped[1]

    def restore_shaping(self) -> bool:
        with self.lock:
            if not self.enforcer.applied:
                return False
            self.enforcer.setup(self.enforcer.applied)
            self.marker.sync(self.flow_tin)
            self._marks = (-1e9, True)
            self.prev_stats = self.prev_t = None
            self._pause_again()
            self.estimator.resume(self._now)
        return True

    def set_bypass(self, on: bool, minutes: float = 5.0, who: str = "operator") -> dict:
        """Bounded 'no QoS' window for before/after measurements: all shaping and flow marks are removed
        and come back by themselves when the window ends (at most 30 minutes), or when it is switched off.
        Measuring goes on, and a device the household has paused stays paused."""
        with self.lock:
            if on:
                minutes = max(0.25, min(30.0, float(minutes)))
                if self.bypass_until is None:
                    self.backend.teardown()
                    self.marker.setup(marks=False)
                    self._pause_again()
                    self.tin_view, self._dev_seen = {"down": {}, "up": {}}, None
                    self.loss, self.loss_rt = {"down": 0.0, "up": 0.0}, {"down": 0.0, "up": 0.0}
                    self._log_apply(time.time(), "bypass", self.enforcer.applied, self.enforcer.applied, [],
                                    f"shaping removed for a test by {who}")
                self.bypass_until = time.time() + minutes * 60
                self.bypass_by = who
                self.emit("engine", f"no-QoS test window for {minutes:g} min ({who}): shaping removed, "
                                    "comes back automatically", "warn")
            elif self.bypass_until is not None:
                self.bypass_until, self.bypass_by = None, None
                plan = decide(self.cfg, {"down": self.estimator.down.rate, "up": self.estimator.up.rate},
                              _zero_demand(), self.active_intents)
                shield(self.cfg, plan, None, self._bounds(), 0)
                self.enforcer.setup(plan)
                self._pause_again()
                self.prev_stats = self.prev_t = None
                self.estimator.resume(self._now)
                self.emit("engine", f"no-QoS test window ended ({who}): shaping restored", "info")
            return {"bypass": self.bypass_until is not None, "until": self.bypass_until, "by": self.bypass_by}

    def _watch_failover(self, now: float) -> None:
        """Fibre -> backup line and back: the watcher decides the route, the upload shaper follows it."""
        self.failover.heard = self.estimator.last_sample_t if self.estimator.heard and self.wan == self.wan_primary else None
        try:
            self.failover.tick(now)
            act = self.failover.active_dev(now)
        except Exception as e:  # noqa: BLE001 -- a failing watcher must not stop the engine
            self.emit("failover", f"failover watcher error ({type(e).__name__}: {e})", "error")
            return
        backup = self.failover.backup["dev"] if self.failover.backup else None
        if not act or act == self.wan or act not in (self.wan_primary, backup):
            return                                  # only ever the fibre or the backup line, never a VPN etc.
        to_backup = act != self.wan_primary
        e, fo = self.estimator, self.cfg.get("failover", {})
        begin = self.backup_begin = getattr(self, "backup_begin", None) or {d: 1000.0 * float(fo.get(f"backup_start_{d}_mbit", x))
                                                                            for d, x in (("down", 6.0), ("up", 2.0))}
        if not to_backup and e.on_backup:
            # leaving the 4G line: the next failover starts near what it carried. A queue has shown its speed; where none formed it carries at
            # least what went over it; and when nobody used it, nothing was learned
            keep = float(fo.get("backup_learned_keep", 0.8))
            for d in (e.down, e.up):
                begin[d.name] = keep * min(d.rate, d.line) if d.line else max(begin[d.name], keep * d.best)
        start = dict(begin) if to_backup else None
        # restart the estimator now, not when the gateway watcher notices a second later: until then the new
        # line would be shaped at the old one's rate, and a phone's 4G buffer fills in that second
        e.path_changed(now, f"failover to {act}" if to_backup else f"back on {act}", start_kbit=start,
                       backup=to_backup)
        self.enforcer.switch_up(act, shaping=self.bypass_until is None, plan=self._rescaled(e.down.rate, e.up.rate))
        self.wan = act
        self.estimator.listen(act)
        self._wan_gw = self._wan_gateway()          # already handled: the gateway watcher must not reset again
        self.prev_stats = self.prev_t = None        # counters of another device: start the rate window again

    def _rescaled(self, down_kbit: float, up_kbit: float) -> dict | None:
        """The applied policy at new rates: each class keeps its share of the line."""
        a = self.enforcer.applied
        if not a:
            return None
        out = {}
        for d, r in (("down", down_kbit), ("up", up_kbit)):
            k = r / a[d]["rate"] if a[d]["rate"] else 1.0
            out[d] = {**a[d], "rate": r, **{x: {t: v * k for t, v in (a[d].get(x) or {}).items()} for x in ("guarantee", "most")}}
        return out

    def failover_drill(self, seconds: float) -> dict:
        with self.lock:
            if seconds and self.failover.backup is None:
                return {"ok": False, "error": "no backup line: plug the phone into the router's USB port and turn "
                                              "on USB tethering", **self.failover.status()}
            return {"ok": True, **self.failover.drill(seconds)}

    def _wan_gateway(self) -> str | None:
        """The WAN's default gateway from /proc/net/route (cheap: no process, no netlink)."""
        try:
            with open("/proc/net/route") as f:
                for ln in f.readlines()[1:]:
                    p = ln.split()
                    if len(p) > 2 and p[0] == self.wan and p[1] == "00000000":
                        return socket.inet_ntoa(struct.pack("<I", int(p[2], 16)))
        except (OSError, ValueError):
            pass
        return None

    def _watch_watchdog(self, now: float) -> None:
        """If the watchdog stepped in (the engine was too slow), it removed the flow marks and installed the safe
        plan behind our back: put our shaping and marks back as soon as we are running again."""
        trips = _trips(self.wd_path)
        if trips is None:
            return
        seen = getattr(self, "_wd_trips_seen", None)
        self._wd_trips_seen = trips
        if seen is None or trips <= seen or self.bypass_until is not None or not self.enforcer.applied:
            return
        plan = self.enforcer.applied
        self.enforcer.setup(plan)              # cake + a fresh nft table
        self.marker.current.clear()
        n = self.marker.sync(self.flow_tin)
        self.emit("engine", f"watchdog had stepped in (engine too slow): shaping and {n} flow marks re-applied",
                  "warn")

    def _watch_wan(self, now: float) -> None:
        if now - getattr(self, "_wan_check_t", 0.0) < 1.0:
            return
        self._wan_check_t = now
        self._watch_watchdog(now)
        gw = self._wan_gateway()
        old = getattr(self, "_wan_gw", None)
        if gw and old and gw != old:
            self.estimator.path_changed(now, f"gateway {old} -> {gw}", at=gw, was=old)
        if gw:
            self._wan_gw = gw

    def _tick(self, now: float) -> None:
        wall = time.time()
        self._watch_wan(now)
        ach = self._read_stats(now)
        self._rest(now, ach)
        if now - self._processor_t >= 1.0 - 1e-3:
            self._processor_t = now
            self.estimator.processor(now, self.processor.read())
        rd, ru = self.estimator.tick(now, ach["down"], ach["up"])
        self.estimator.pace_probes(self.passive_rtt_ps, self.resting)
        rd, ru = self._cellular(now, rd, ru)
        if now - self._last_policy >= WINDOW_S - 1e-3:
            self._last_policy = now
            self._policy_step(now, wall)
        dem = self.demand or _zero_demand()
        if not self.backend.counts_drops:
            rd -= min(self.thrown, 0.2 * rd)       # so that what we let through and what we drop together fit the line
        plan = decide(self.outcome.cfg_for(self.cfg), {"down": rd, "up": ru}, dem, self.active_intents, self.need)
        self.estimator.live = bool(plan["down"]["most"])
        rep = shield(self.cfg, plan, self.enforcer.applied, self._bounds(), self.enforcer.changes_last_minute(),
                     self._recent_rates(now), time.monotonic() - (self.enforcer.changes or [-1e9])[-1])
        if not rep.held and self.enforcer.applied and significant(plan, self.enforcer.applied,
                                                                   self.cfg["policy"]["apply_threshold"]):
            why = self.outcome.gate(plan, self.enforcer.applied, dem, self.active_intents)
            if why:
                # keep the applied guarantees (scaled to the new rate); rate changes still go through
                for d in ("down", "up"):
                    old = self.enforcer.applied[d]
                    k = plan[d]["rate"] / old["rate"] if old["rate"] else 1.0
                    plan[d]["guarantee"] = {t: v * k for t, v in old["guarantee"].items()}
                rep.interventions.append(why)
        if rep.interventions:
            self.shield_count += len(rep.interventions)
            self.last_shield = (rep.interventions + self.last_shield)[:10]
        self.held = rep.held
        if (not self.paused and not rep.held
                and significant(plan, self.enforcer.applied, self.cfg["policy"]["apply_threshold"])):
            prev = self.enforcer.applied
            if self.enforcer.apply(plan):
                self._log_apply(wall, "adapt", prev, plan, rep.interventions)
        for key, t in list(self.starve.items()):
            if t >= self.cfg["policy"]["starvation_s"]:
                self.starve[key] = 0.0
                prev = self.enforcer.applied
                self.enforcer.rollback(f"class {key[1]} ({key[0]}) starved for {t:.1f}s")
                self._log_apply(wall, "rollback", prev, self.enforcer.applied, [],
                                f"class {key[1]} ({key[0]}) starved for {t:.1f}s")
        self._heartbeat()
        # twice a second while somebody looks at the console, else every second
        if now - self._last_policy < 1e-6 and (now - self._recorded_t >= 0.95 or time.monotonic() - self.looked_t < 15.0):
            self._recorded_t = now
            self._record(wall, ach)

    def _recent_rates(self, now: float) -> dict:
        """The highest rates in use during the last 5 s."""
        ap = self.enforcer.applied
        if ap:
            self._rates.append((now, ap["down"]["rate"], ap["up"]["rate"]))
        while self._rates and now - self._rates[0][0] > 5.0:
            self._rates.popleft()
        return {"down": max((r[1] for r in self._rates), default=0.0), "up": max((r[2] for r in self._rates), default=0.0)}

    def _cellular(self, now: float, rd: float, ru: float) -> tuple[float, float]:
        """Respect the radio's capacity on a cellular WAN; cut ahead of a sharp fade."""
        c = self.cell.poll(now)
        if not c:
            return rd, ru
        e = self.estimator
        if c["fade"] and now - self._last_fade > 5.0:
            self._last_fade = now
            e.down.rate = max(e.down.min, e.down.rate * 0.8)
            e.up.rate = max(e.up.min, e.up.rate * 0.8)
            self.emit("estimator", f"cellular fade (SINR {c['sinr']:.0f} dB): rates cut ahead of the queue", "info")
        cap = c["ceiling_kbit"]
        e.down.rate = min(e.down.rate, max(e.down.min, cap))
        e.up.rate = min(e.up.rate, max(e.up.min, cap * 0.5))
        return e.down.rate, e.up.rate

    def _experience_step(self, now: float, wall: float, flows: list) -> None:
        names = self.devices
        self.locator.update(flows, self.xp.lan)
        off = self.bypass_until is not None
        self.xp.update(flows, self.decisions, self.flow_tin, self.estimator, self.tin_view, None if off else self.enforcer.applied,
                       self.loss_rt, names, self.locator.locate)
        if now - self._diary_t >= 5.0:
            self._diary_t = now
            self._write_diary(wall)
        if off:                                    # measured, but nothing to tune, check or offer
            return
        self.outcome.step(self.cfg, {"down": self.estimator.down.rate, "up": self.estimator.up.rate},
                          self.demand or _zero_demand(), self.active_intents, self.enforcer.applied, now,
                          self.estimator, self.need)
        r = self.twin.check(now, self.xp.snapshot.get("apps", []))
        if r:
            self.emit("twin", f"trial copy checked after the {r['what']}: off by {max(r['errors'])} points at most", "info")
        for o in self.offers.consider(self.xp.snapshot.get("apps", []), self.snapshot.get("devices", []),
                                      self.estimator, self.active_intents, names, wall):
            self.emit("offer", f"offered a boost for {o['device']}: {o['reason']}", "info")
        # passive-first probing: when real TCP flows give plenty of RTT samples, probe the reflectors less
        n = sum(getattr(f.hist[-1], "rw_n", 0) for f in flows if f.hist)
        self.passive_rtt_ps = 0.8 * self.passive_rtt_ps + 0.2 * (n / WINDOW_S)
        if now - self._last_presence >= 30.0:
            self._last_presence = now
            self._look_who_is_home(now, flows)
        if now - self._last_lan6 >= 30.0:
            self._last_lan6 = now
            self._follow_lan6()
        if now - self._last_ident >= 10.0:
            self._last_ident = now
            self.classifier.weak.maybe_refresh()
            try:
                self.idents = self.identity.refresh()
            except Exception as ex:  # noqa: BLE001
                self.emit("identity", f"device identity error: {ex}", "warn")

    def _look_who_is_home(self, now: float, flows: list) -> None:
        phones = [ip for ip, d in self.devreg.data.items() if self._kind(ip) == "phone" and d.get("name")]
        seen = {f.dev for f in flows}
        st = self.locator.stations.data                      # what the Wi-Fi says (associated right now)
        if st:
            seen |= {self.devkeys.key(ip) for ip, mac in self.devkeys.mac_of.items() if mac in st}
        seen |= self.devkeys.answering()
        was, away = self.presence.away, self.presence.update(now, phones, seen)
        for p in self.presence.missing(now, phones, seen):
            nudge(p)
        self.sense.away = bool(away)
        if away and not was:
            self._strangers = set(self.devreg.data) | set(self.idents) | seen
            self.emit("home", "nobody is home: cameras count as live video now, and a new device will be reported", "info")
        elif was and not away:
            self.emit("home", "somebody is home again", "info")
        if away:
            for ip in seen - self._strangers:
                self._strangers.add(ip)
                self.emit("home", f"a new device ({self.idents.get(ip, {}).get('hostname') or ip}) joined while nobody is home", "warn")

    def _policy_step(self, now: float, wall: float) -> None:
        self.table.roll_windows(now)
        new = self.capture.better()
        if new:                                             # counting has moved into the kernel, or back out of it
            self.capture = new
            self.marker.attach_kernel(new)
        flows = self.table.active(now)
        try:
            if self.devkeys.refresh(self.idents, now):
                self._sync_pauses(wall)
        except Exception as ex:  # noqa: BLE001 -- grouping is a refinement: without it each address stands alone
            self.emit("identity", f"neighbour table error: {ex}", "warn")
        key = self.devkeys.key
        for f in flows:
            f.dev = key(f.lan_ip)
        if now - self._last_sched >= 5.0:
            self._last_sched = now
            for ip, d in list(self.devreg.data.items()):
                pu = d.get("paused_until")
                if pu and pu < wall:
                    self.devreg.update(ip, paused_until=None)
                    self.emit("device", f"{d.get('name') or ip}: pause ended", "info")
            try:
                self.scheduler.tick(wall, self.estimator.down.rate, self.estimator.up.rate)
            except Exception as e:  # noqa: BLE001
                self.emit("schedule", f"scheduler error: {e}", "error")
        self.usage.add_window(flows, wall)
        with self.lock:
            self.decisions = self.classifier.classify(flows, now)
            self.sense.settle(flows, self.decisions, self._kind, now)
            self._refresh_scopes()
            acts = self.intents.tick(wall, self.estimator.down.rate, self.estimator.up.rate)
            self.estimator.calm = any(it.kind in ("calls", "games") for it in acts)
            self.flow_tin = flow_tins(flows, self.decisions, acts, l4s=self.backend.has_l4s_class())
            self.demand = demand_by_tin(flows, self.flow_tin)
            self.uses, self.boosted = self._uses(flows)
            self.need = N.by_class(self.uses, {"down": self.estimator.down.rate, "up": self.estimator.up.rate})
            self.flows = flows
            self.estimator.outside = sum(recent_rates(f)[1] for f in flows)
            self.active_intents = acts
        self.marker.sync(self.flow_tin)
        if hasattr(self.backend, "tune_leaves") and self.enforcer.applied and self.bypass_until is None:
            batch: list = []
            for d in ("down", "up"):
                served = {k: v["kbit"] for k, v in self.tin_view.get(d, {}).items()}
                self.backend.tune_leaves(d, served, self.enforcer.applied[d]["guarantee"], batch, self._crowd(d))
            self.backend.run_batch(batch)
        if now - self._last_refresh > 20.0:
            self._last_refresh = now
            self.marker.refresh(self.flow_tin)
        for it in acts:
            self.intents.assure(it, self._measure(it))
        try:
            self._experience_step(now, wall, flows)
        except Exception as ex:  # noqa: BLE001 -- experience sensing must never stop shaping
            self.emit("experience", f"experience sensing error ({type(ex).__name__}: {ex})", "error")

    BUSY_KBIT = 64.0

    def _crowd(self, d: str) -> dict:
        """How many connections share each class right now (the answers to what comes the other way do not count)."""
        out: dict = {}
        for f in self.flows:
            up, down = recent_rates(f)
            mine, other = (down, up) if d == "down" else (up, down)
            if mine >= max(self.BUSY_KBIT, 0.2 * other) and (tin := self.flow_tin.get(f.key)) is not None:
                out[TIN_NAMES[tin]] = out.get(TIN_NAMES[tin], 0) + 1
        return out

    def _uses(self, flows: list) -> tuple[list, list]:
        """Who uses what: flows of one device and one kind of app, added up; what a boost carries comes second.
        Streaming is averaged over its history, because players download in bursts."""
        by: dict[tuple, N.Use] = {}
        l4s = self.backend.has_l4s_class()
        for f in flows:
            dec = self.decisions.get(f.id())
            label = (dec.committed if dec else None) or "web"
            lent = TIN_NAMES.get(self.flow_tin.get(f.key)) == "intent"
            u, d = recent_rates(f)
            if label == "streaming":
                d = long_rate(f)
            k = (f.dev, label, l4s and speaks_l4s(f), lent, bool(f.meta.get("heavy")))
            x = by.get(k)
            if x is None:
                x = by[k] = N.Use(f.dev, label, kind=self._kind(f.dev), l4s=k[2], heavy=k[4])
            x.down += d
            x.up += u
        return [x for k, x in by.items() if not k[3]], [x for k, x in by.items() if k[3]]

    # ------------------------------------------------------------------ boosts for a person or a kind of app
    def _members(self, target: str) -> list[str]:
        """The devices a boost for a person or for work covers now."""
        if target.startswith("person:"):
            return self.devreg.of(target[7:])
        if target == "all:work":
            known = set(self.devreg.data) | {f.dev for f in self.flows}
            return sorted(d for d in known if self._kind(d) in WORK_DEVICES)
        return []

    def _scope_demand(self, it) -> tuple[float, float]:
        """What the apps a mode covers need right now, with a little room for one more."""
        us = [u for u in self.uses + self.boosted if it.covers(u.dev, u.label)]
        w = [(max(a, 1.2 * u.down), max(b, 1.2 * u.up)) for u in us for a, b in (N.need(u),)]
        return max(4000.0, 1.1 * sum(x for x, _ in w)), max(2000.0, 1.1 * sum(y for _, y in w))

    def _refresh_scopes(self) -> None:
        for it in self.intents.live():
            if ":" in it.target and not it.target[0].isdigit():
                it.devices = self._members(it.target)
                if it.kind:
                    it.demand_down_kbit, it.demand_up_kbit = self._scope_demand(it)

    def boosted_uses(self) -> list:
        return self.boosted

    def request_boost(self, req: dict, dry_run: bool = False, who: str = "household") -> dict:
        """A boost, tried on the copy of the home first: one that would break somebody's call or game is held back with
        the reason, and goes through when the person says so again ("force")."""
        rd, ru = self.estimator.down.rate, self.estimator.up.rate
        target = str(req.get("target", ""))
        if target.startswith(("person:", "all:")):
            it = Intent(id="", requester="", target=target, devices=self._members(target))
            req = {**req, "devices": it.devices}
            if it.kind in KINDS:
                req["goal"] = "low_latency"
                req["demand_down_kbit"], req["demand_up_kbit"] = self._scope_demand(it)
        try:
            t = self.twin.ask({"boost": {**{f"demand_{d}_kbit": v for d, v in self.cfg["intents"]["default_demand_kbit"].items()}, **req}})
        except Exception as ex:  # noqa: BLE001 -- the trial is a courtesy: without it the boost works as before
            self.emit("twin", f"trial copy failed ({type(ex).__name__}: {ex})", "warn")
            t = None
        if t and t["verdict"] == "harm" and not dry_run and not req.get("force"):
            return {"ok": False, "reason": t["summary"] + ". Boost anyway?", "trial": t, "can_force": True}
        r = self.intents.request(req, rd, ru, dry_run=dry_run)
        if t:
            r["trial"] = t
            if r.get("ok") and not dry_run:
                self.twin.note(time.monotonic(), t["apps"], f"boost for {self.scope_name(req['target'])}")
        return r

    def page_url(self) -> str | None:
        """Where people at home open the router's own page."""
        a = self.cfg["api"]["listen"]
        return None if a.startswith(("127.", "0.0.0.0", "localhost")) else f"http://{a}/"     # nosec B104 -- compared, not bound

    # ------------------------------------------------------------------ the diary and the question box
    def _ready(self, what: str, dev: str | None) -> dict:
        from . import ready
        return ready.answer(self.twin.home(), what, dev or "someone", self._kind(dev) if dev else "other")

    def _speed(self) -> dict:
        e = self.estimator
        return {"down": e.down.line or e.down.rate, "up": e.up.line or e.up.rate, "line": e.down.line}

    def _using(self) -> list:
        """(device, kbit/s both ways, {kind of app: kbit/s}), the busiest first."""
        use: dict = {}
        for f in self.flows:
            dec, e = self.decisions.get(f.id()), use.setdefault(f.dev, {})
            lab = dec.committed if dec else None
            e[lab] = e.get(lab, 0.0) + sum(recent_rates(f))
        return sorted(((ip, sum(e.values()), e) for ip, e in use.items()), key=lambda x: -x[1])

    def _today(self) -> list:
        day = self.usage.days.get(time.strftime("%Y-%m-%d"), {})
        return sorted(((ip, u[0] + u[1]) for ip, u in day.items()), key=lambda x: -x[1])

    def _write_diary(self, wall: float) -> None:
        e = self.estimator
        path = self.xp.path.pct(50) or 0.0
        dns = next((r["value"] for r in self.care.readings if r["key"] == "dns"), 0)
        self.diary.add(wall, {
            "apps": [(a["ip"], a["label"], a["qoo"]) for a in self.xp.snapshot.get("apps", [])], "load": (min(1.5, e.down.busy), min(1.5, e.up.busy)),
            "line": tuple(d.line if d.cap_n >= 1 else None for d in (e.down, e.up)), "delay": max(0.0, e.down.delta, e.up.delta), "path": max(0.0, path - e.rise()),
            "online": e.online, "backup": e.on_backup, "wifi": {d: v.get("where") for d, v in self.locator.verdicts.items()},
            "top": [(dev, k) for dev, k, _ in self._using()[:3]], "cpu": next((r["value"] for r in self.care.readings if r["key"] == "cpu"), 0),
            "dns": dns if isinstance(dns, (int, float)) else None, "boost": [i.target for i in self.active_intents],
            "off": self.bypass_by if self.bypass_until is not None else None})

    def explain_day(self, hours: float = 24.0, dev: str | None = None) -> dict:
        """What was behind the bad minutes, and when they were."""
        t = time.time()
        rows = [r for r in self.diary.upto_now() if r["t"] >= t - hours * 3600]
        bad = [{"t": r["t"], "worst": min(q for (d, lb), q in r["apps"].items() if lb != "bulk" and (dev is None or d == dev))} for r in rows
               if any(q < 60 for (d, lb), q in r["apps"].items() if lb != "bulk" and (dev is None or d == dev))]
        return {"minutes": len(rows), "bad": bad[-300:], "causes": causes(rows, self.answers.plan, self.devices, dev), "slow": slow_line(rows, self.answers.plan, t),
                "strip": strip(rows, self.answers.plan, self.devices, dev, (t // 600 + 1) * 600 - hours * 3600, max(1, round(hours * 6)))}

    def _kind(self, dev: str) -> str:
        return self.devreg.get(dev).get("type") or self.idents.get(dev, {}).get("type", "other")

    def scope_name(self, target: str) -> str:
        """How people call what a boost covers."""
        if target.startswith("person:"):
            return target[7:]
        return MODE_NAME.get(target) or self.devices.get(target) or target

    def people(self) -> list[dict]:
        now, day = time.time(), self.usage.days.get(time.strftime("%Y-%m-%d"), {})
        out = []
        for p in self.devreg.people():
            ips = self.devreg.of(p)
            stop = [self.devreg.get(ip).get("paused_until") for ip in ips]
            out.append({"name": p, "devices": [{"ip": ip, "name": self.devices.get(ip) or ip, "type": self._kind(ip)} for ip in ips],
                        "paused": all(x is not None and (x == 0 or x > now) for x in stop), "today_bytes": sum(sum(day.get(ip, (0, 0))[:2]) for ip in ips),
                        "boost": next((it.id for it in self.active_intents if it.target.lower() == f"person:{p}".lower()), None)})
        return out

    def _measure(self, it) -> dict:
        """What the devices (or the kind of app) of a boost get right now."""
        label = lambda f: (d.committed if (d := self.decisions.get(f.id())) else None) or "web"                          # noqa: E731
        fl = [f for f in self.flows if it.covers(f.dev, label(f))]
        up = dn = 0.0
        qms = 0.0
        for f in fl:
            u, d = recent_rates(f)
            up += u
            dn += d
            tin = self.flow_tin.get(f.key)
            if tin is not None:
                q = self.tin_view.get("down", {}).get(TIN_NAMES[tin], {}).get("queue_ms", 0.0)
                qms = max(qms, q)
        isp = max(0.0, self.estimator.down.delta) if self.estimator.enabled else 0.0
        return {"flows": len(fl), "down_kbit": dn, "up_kbit": up,
                "est_latency_ms": (isp + qms) if fl else None}

    def _line_info(self) -> dict:
        out = self.estimator.info()
        out["down"]["thrown_kbit"] = round(self.thrown)
        return out

    # ------------------------------------------------------------------ change log
    def _explain(self, prev: dict | None, plan: dict | None) -> str:
        """Plain-language reason for a policy change, from what changed and the estimator's state."""
        if not prev or not plan:
            return "initial policy"
        parts = []
        why = {"bloat": "queue building at the modem (delay rose)", "high": "link busy and delay low: probing upward",
               "low": "light load: drifting back toward the plan rate", "idle": "idle: back to the plan rate",
               "blind": "no delay samples: holding (blind mode)", "static": "static rate",
               "rebaseline": "the path got longer (failover or route change): baseline re-learned, earlier cuts undone"}
        for d in ("down", "up"):
            a, b = prev[d]["rate"], plan[d]["rate"]
            if abs(b - a) >= 0.02 * max(a, 1):
                st = getattr(self.estimator, d).state
                parts.append(f"{d} rate {a / 1000:.1f}\u2192{b / 1000:.1f} Mbit/s ({why.get(st, st)})")
        for d in ("down", "up"):
            ga, gb = prev[d]["guarantee"], plan[d]["guarantee"]
            moved = []
            for tin in gb:
                x, y = ga.get(tin, 0.0), gb[tin]
                if abs(y - x) >= max(0.03 * plan[d]["rate"], 50):
                    sign = "+" if y > x else "\u2212"
                    moved.append(f"{TIN_NAMES[tin]} {sign}{abs(y - x) / 1000:.1f}")
            if moved:
                cause = "lease active" if self.active_intents and any("intent" in m for m in moved) else "demand changed"
                parts.append(f"{d} guarantees {', '.join(moved)} Mbit/s ({cause})")
        x = self.thrown if not self.backend.counts_drops else 0.0
        if abs(x - self._thrown_said) >= 0.02 * plan["down"]["rate"]:
            parts.append(f"the queues throw away {x / 1000:.1f} Mbit/s of downloads: the line has carried it, so it counts")
        self._thrown_said = x
        a, b = (bool(x["down"].get("most")) for x in (prev, plan))
        if a != b:
            parts.append("somebody talks or plays: films take at most 60 % of the line at a time, pages 80 %" if b else
                         "nobody talks or plays any more: films and pages may take the whole line again")
        return "; ".join(parts) or "minor adjustment"

    def _log_apply(self, wall: float, kind: str, prev, plan, interventions, reason: str | None = None) -> None:
        if not plan:
            return
        self.apply_log.appendleft({
            "t": round(wall, 2), "kind": kind,
            "down": round(plan["down"]["rate"]), "up": round(plan["up"]["rate"]),
            "g_down": {TIN_NAMES[k]: round(v) for k, v in plan["down"]["guarantee"].items()},
            "reason": reason or self._explain(prev, plan),
            "shield": list(interventions)[:3]})

    def set_paused(self, paused: bool, who: str = "operator") -> None:
        if paused and not self.paused:
            prev = self.enforcer.applied
            self.go_safe(f"{who} paused automation")
            self.paused = True
            self._log_apply(time.time(), "pause", prev, self.enforcer.applied, [],
                            "automation paused: holding the safe baseline")
            self.emit("engine", f"automation paused by {who}: safe baseline held, no adaptive changes", "warn")
        elif not paused and self.paused:
            self.paused = False
            self.emit("engine", f"automation resumed by {who}", "info")

    def operator_rollback(self) -> dict:
        prev = self.enforcer.applied
        self.enforcer.rollback("operator requested rollback")
        self._log_apply(time.time(), "rollback", prev, self.enforcer.applied, [], "operator rollback to last-known-good")
        return {"ok": True, "applied": {d: round(p["rate"]) for d, p in (self.enforcer.applied or {}).items()}}

    # ------------------------------------------------------------------ outputs
    def _heartbeat(self, stopped: bool = False) -> None:
        # CPU: written at an eighth of the watchdog's timeout (1 s on a router), not every 200 ms tick
        t = time.monotonic()
        if not stopped and t - getattr(self, "_hb_t", -1e9) < float(self.cfg["watchdog"].get("timeout_s", 8.0)) / 8.0:
            return
        self._hb_t = t
        hb = {"ts": time.time(), "pid": os.getpid(), "stopped": stopped, "backend": self.backend.name,
              "lan": self.lan, "wan": self.wan}
        ap = self.enforcer.applied if hasattr(self, "enforcer") else None
        if ap:
            hb["rates_kbit"] = {"down": round(ap["down"]["rate"]), "up": round(ap["up"]["rate"])}
        tmp = self.hb_path + ".tmp"
        try:
            with open(tmp, "w") as f:
                json.dump(hb, f)
            os.replace(tmp, self.hb_path)
        except OSError:
            pass

    def _record(self, wall: float, ach: dict) -> None:
        e = self.estimator
        plan = self.enforcer.applied or {}
        devs = self._devices()
        elastic = [d for d in devs if d["elastic"]]
        jn = None
        if len(elastic) >= 2:
            cap = e.down.rate
            jn = demand_normalised_jain([d["kbps_dn"] for d in elastic], [d["demand_dn"] for d in elastic], cap)
        row = {"t": round(wall, 3),
               "rd": round(e.down.rate), "ru": round(e.up.rate),
               "ad": round(ach["down"]), "au": round(ach["up"]),
               "dd": round(e.down.delta, 2), "du": round(e.up.delta, 2),
               "jd": round(e.down.jitter, 2), "ju": round(e.up.jitter, 2),
               "ld": round(self.loss["down"] * 100, 3), "lu": round(self.loss["up"] * 100, 3),
               "lrd": round(self.loss_rt["down"] * 100, 3), "lru": round(self.loss_rt["up"] * 100, 3),
               "sd": e.down.state, "su": e.up.state,
               "tin_d": {k: v["kbit"] for k, v in self.tin_view.get("down", {}).items()},
               "tin_u": {k: v["kbit"] for k, v in self.tin_view.get("up", {}).items()},
               "q_d": {k: v["queue_ms"] for k, v in self.tin_view.get("down", {}).items()},
               "g_d": {TIN_NAMES[k]: round(v) for k, v in plan.get("down", {}).get("guarantee", {}).items()},
               "jain": round(jn, 4) if jn is not None else None,
               "flows": len(self.flows), "intents": len(self.active_intents),
               "cpu": self.proc.sample()["cpu_pct"]}
        if self.bypass_until is not None:
            row["off"] = True
        self.history.add(row)
        if self.bypass_until is None:
            self.grade.add(wall, e.down.delta if e.enabled else 0.0, e.up.delta if e.enabled else 0.0)
        if self._ts:
            labs = {}
            for f in self.flows:
                d = self.decisions.get(f.id())
                if d:
                    labs[f.id()] = [d.label, d.committed, d.source, round(d.confidence, 3)]
            row2 = dict(row)
            row2["labels"] = labs
            self._ts.write(json.dumps(row2) + "\n")
            self._ts.flush()
        self.snapshot = self._build_snapshot(wall, devs, jn)

    def _devices(self) -> list[dict]:
        devs: dict[str, dict] = {}
        leases = [it for it in self.active_intents if it.kind is None]
        lease = lambda ip: it.id if (it := covering(leases, ip)) else None                                              # noqa: E731
        names0 = self.devices
        for f in self.flows:
            d = devs.setdefault(f.dev, {"ip": f.dev, "name": names0.get(f.dev, ""), "kbps_up": 0.0,
                                        "kbps_dn": 0.0, "flows": 0, "labels": {}, "elastic": False,
                                        "demand_dn": 0.0, "intent": lease(f.dev), "addresses": set()})
            d["addresses"].add(f.lan_ip)
            u, dn = recent_rates(f)
            d["kbps_up"] += u
            d["kbps_dn"] += dn
            d["flows"] += 1
            dec = self.decisions.get(f.id())
            lab = dec.committed if dec else None
            d["labels"][lab or "?"] = d["labels"].get(lab or "?", 0) + 1
            if lab in ("bulk", "streaming", "web") and dn > 500:
                d["elastic"] = True
                d["demand_dn"] = 1e9      # elastic flows take whatever they get
        names = self.devices
        today = self.usage.days.get(time.strftime("%Y-%m-%d"), {})
        for ip in names:                     # known devices appear even when idle
            if ip not in devs and ip in self.devreg.data:
                devs[ip] = {"ip": ip, "name": names[ip], "kbps_up": 0.0, "kbps_dn": 0.0, "flows": 0, "labels": {},
                            "elastic": False, "demand_dn": 0.0, "intent": lease(ip)}
        out = sorted(devs.values(), key=lambda x: (-(x["kbps_dn"] + x["kbps_up"]), x["name"] or x["ip"]))
        for d in out:
            d["kbps_up"] = round(d["kbps_up"], 1)
            d["kbps_dn"] = round(d["kbps_dn"], 1)
            d["addresses"] = sorted(d.get("addresses") or [d["ip"]], key=lambda a: (":" in a, a))
            d["ipv6"] = any(":" in a for a in d["addresses"])
            reg = self.devreg.get(d["ip"])
            auto = self.idents.get(d["ip"], {})
            d["type"] = reg.get("type") or auto.get("type", "other")
            d["person"] = reg.get("person", "")
            d["type_source"] = "household" if reg.get("type") else (auto.get("why") or "")
            d["activity"] = activity(d["labels"])
            pu = reg.get("paused_until")
            d["paused"] = pu is not None and (pu == 0 or pu > time.time())
            d["paused_until"] = pu if d["paused"] else None
            if d["paused"]:
                d["activity"] = "Paused"
            u = today.get(d["ip"])
            d["today_bytes"] = (u[0] + u[1]) if u else 0
        return out

    def _build_snapshot(self, wall: float, devs: list, jn) -> dict:
        plan = self.enforcer.applied or {}
        names = self.devices
        flows = []
        for f in self.flows:
            dec = self.decisions.get(f.id())
            u, dn = recent_rates(f)
            tin = self.flow_tin.get(f.key)
            flows.append({"id": f.id(), "lan_ip": f.lan_ip, "device_key": f.dev, "device": names.get(f.dev, ""),
                          "remote": f.remote_ip, "proto": {6: "tcp", 17: "udp"}.get(f.proto, str(f.proto)),
                          "label": dec.label if dec else None, "committed": dec.committed if dec else None,
                          "restored": bool(dec and dec.restored),
                          "confidence": round(dec.confidence, 3) if dec else None,
                          "app": self.apps.name(f.remote_ip, f.proto, f.key[4], dec.committed if dec else None),
                          "source": dec.source if dec else None, "pset": dec.pset if dec else [],
                          "tin": TIN_NAMES.get(tin) if tin is not None else None,
                          "kbps_up": round(u, 1), "kbps_dn": round(dn, 1), "age_s": round(time.monotonic() - f.first, 1)})
        flows.sort(key=lambda x: -(x["kbps_up"] + x["kbps_dn"]))
        return {
            "t": wall, "version": __version__, "uptime_s": round(wall - self.t_start, 1),
            "config": {"backend": self.backend.name, "leaf": getattr(self.backend, "leaf", None), "queues": self.backend.leaves(),
                       "lan": self.lan, "wan": self.wan, "wan_gateway": getattr(self, "_wan_gw", None),
                       "wan_primary": self.wan_primary,
                       "page": self.page_url(),
                       "nominal_down_mbit": self.cfg["link"]["down_mbit"], "nominal_up_mbit": self.cfg["link"]["up_mbit"],
                       "classifier": self.classifier.mode, "estimator": self.estimator.enabled,
                       "adaptive_shares": self.cfg["policy"]["adaptive_shares"],
                       "bloat_threshold_ms": self.cfg["estimator"]["bloat_threshold_ms"],
                       "max_changes_per_minute": self.cfg["policy"]["max_changes_per_minute"],
                       "safe_fraction": self.cfg["policy"]["safe_fraction"]},
            "estimator": self._line_info(),
            "failover": self.failover.status(),
            "plan": {d: {"rate": round(p["rate"]), "guarantee": {TIN_NAMES[k]: round(v) for k, v in p["guarantee"].items()},
                         "most": {TIN_NAMES[k]: round(v) for k, v in (p.get("most") or {}).items()}}
                     for d, p in plan.items()},
            "needs": N.explain(self.uses)[:30],
            "tins": self.tin_view,
            "loss_pct": {d: round(v * 100, 3) for d, v in self.loss.items()},
            "loss_rt_pct": {d: round(v * 100, 3) for d, v in self.loss_rt.items()},
            "flows": flows[:80],
            "devices": devs,
            "fairness": {"jain": round(jn, 4) if jn is not None else None,
                         "devices": sum(1 for d in devs if d["elastic"])},
            "intents": self.intents.snapshot(wall),
            "events": self.events.recent(80),
            "safety": {"rollbacks": self.enforcer.rollbacks, "apply_failures": self.enforcer.failures,
                       "shield_interventions": self.shield_count, "recent_interventions": self.last_shield,
                       "held": self.held, "changes_last_minute": self.enforcer.changes_last_minute()},
            "classifier": self.classifier.info(),
            "capture": self.capture.stats(),
            "grade": self.grade.summary(),
            "paused": self.paused,
            "bypass": ({"until": self.bypass_until, "by": self.bypass_by} if self.bypass_until else None),
            "apply_log": list(self.apply_log)[:60],
            "schedules": self.scheduler.items,
            "budget": {"daily_min": self.intents.budget_min, "max_lease_s": self.intents.max_duration,
                       "max_boost_fraction": self.intents.max_boost,
                       "used_min": {r: round(self.intents.used_minutes(r, wall), 1) for r in self.intents.usage}},
            "floors": dict(self.cfg["policy"]["floor_fraction"]),
            "proc": self.proc.sample(),
            "managed": {k: v for k, v in self.managed.doc.items() if k != "set"},
            "experience": self.xp.snapshot,
            "bottlenecks": self.locator.snapshot(),
            "identity": self.idents,
            "outcome": self.outcome.info(),
            "twin": self.twin.info(),
            "away": self.presence.away,
            "health": self.care.summary(),
            "usp": self.usp.info() if self.cfg["usp"]["enabled"] else None,
            "l4s": {"mode": self.backend.l4s_mode(),
                    "flows": sum(1 for a in self.xp.snapshot.get("apps", []) if a.get("l4s"))},
            "cellular": self.cell.last or None,
            "offers": self.offers.open(wall),
            "camara_sessions": len(self.qod.sessions),
            "probing": {"interval_ms": round((self.estimator.prober.interval if self.estimator.prober else 0) * 1000),
                        "passive_rtt_per_s": round(self.passive_rtt_ps, 1)},
        }

    # ------------------------------------------------------------------ API actions
    def find_flow(self, fid: str):
        with self.lock:
            for f in self.flows:
                if f.id() == fid:
                    return f
        return None

    def load_model(self, path: str) -> dict:
        """Swap the classifier model in place (after the agent verified its signature)."""
        from .classifier import MLClassifier
        m = MLClassifier(path)                     # raises on a bad file or a different feature set
        old = self.classifier.ml.path if self.classifier.ml else None
        with self.classifier.lock:
            self.classifier.ml = m
            self.classifier.model_error = None
            self.classifier._init_aci()                # a new model starts from its own calibration
        self.cfg["classifier"]["model_path"] = path
        self.emit("model", f"classifier model switched to {os.path.basename(path)} "
                           f"({m.meta.get('trained_at', '?')}; previous {os.path.basename(old) if old else 'none'})", "info")
        return {"ok": True, "path": path, "previous": old, "meta": m.meta, "runtime": m.runtime}

    def pause_device(self, ip: str, minutes: float | None, who: str = "household") -> dict:
        until = 0 if not minutes else time.time() + minutes * 60
        self.marker.pause(ip, None if not minutes else minutes * 60)
        d = self.devreg.update(ip, paused_until=until)
        self._sync_pauses(time.time())
        self.emit("device", f"{d.get('name') or ip} paused by {who}" + (f" for {minutes:.0f} min" if minutes else " until resumed"),
                  "info")
        return {"ok": True, "ip": ip, "paused_until": until}

    def _follow_lan6(self) -> None:
        """Follow the LAN's IPv6 prefixes: a new delegated prefix (ISP reconnect) joins the flow table and the
        capture; the capture helper takes its subnets at start, so it is restarted (flows carry on)."""
        I = self.cfg["interfaces"]
        if not I.get("lan_ipv6_auto", True):
            return
        cur = lan_prefixes6(self.lan)
        if cur == self.lan6:
            return
        old, self.lan6 = self.lan6, cur
        subnets = merge_subnets(self.lan_subnets_cfg, cur)
        if subnets == I["lan_subnets"]:
            return
        I["lan_subnets"] = subnets
        import ipaddress
        with self.table.lock:
            self.table.nets = [ipaddress.ip_network(s, strict=False) for s in subnets]
            self.table._lan_cache.clear()
        self.emit("engine", f"LAN IPv6 prefix changed ({', '.join(old) or 'none'} -> {', '.join(cur) or 'none'}): "
                            "classification follows", "info")
        cap = getattr(self, "capture", None)
        if cap is not None and hasattr(cap, "proc"):
            try:
                cap.stop()
                self.capture = make_capture(self.cfg, self.lan, self.table, self.emit)
                if not hasattr(self.capture, "proc"):
                    self.capture.start()
                self.marker.attach_kernel(self.capture)     # kernel engine: classes and current verdicts again
            except Exception as ex:  # noqa: BLE001 -- the Python capture is the fallback, shaping is unaffected
                self.emit("capture", f"capture restart after the prefix change failed: {ex}", "error")

    def _sync_pauses(self, wall: float) -> None:
        """A paused device is paused on every address it has: its IPv6 addresses (temporary ones included)
        follow its IPv4 one, so a paused tablet cannot keep browsing over IPv6."""
        want: dict[str, tuple] = {}
        for ip, d in self.devreg.data.items():
            pu = d.get("paused_until")
            if pu is not None and (pu == 0 or pu > wall):
                for a in self.devkeys.addresses(self.devkeys.key(ip)):
                    if a != ip:
                        want[a] = (ip, None if pu == 0 else pu - wall)
        for a, (owner, left) in want.items():
            if self._pause_extra.get(a) != owner:
                self.marker.pause(a, left)
                self._pause_extra[a] = owner
        for a in [a for a in self._pause_extra if a not in want]:
            self.marker.resume(a)
            del self._pause_extra[a]

    def resume_device(self, ip: str, who: str = "household") -> dict:
        self.marker.resume(ip)
        d = self.devreg.update(ip, paused_until=None)
        self._sync_pauses(time.time())
        self.emit("device", f"{d.get('name') or ip} resumed by {who}", "info")
        return {"ok": True, "ip": ip}

    def go_safe(self, reason: str) -> None:
        self.enforcer.last_good = safe_plan(self.cfg)
        self.enforcer.rollback(reason)


def _trips(path: str) -> int | None:
    """How often the watchdog has stepped in since it runs."""
    try:
        with open(path) as f:
            return int(json.load(f).get("trips", 0))
    except (OSError, ValueError, TypeError):
        return None


def _zero_demand() -> dict:
    return {"down": {t: 0.0 for t in TIN_NAMES}, "up": {t: 0.0 for t in TIN_NAMES}}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="IntentQoS adaptive QoS engine")
    ap.add_argument("--config", default=None)
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                    help="override a config value, e.g. --set classifier.mode=rules")
    ap.add_argument("--timeseries", default=None, help="append per-tick JSON rows to this file")
    ap.add_argument("--no-api", action="store_true")
    a = ap.parse_args(argv)
    cfg = C.load(a.config)
    for kv in a.set:
        k, v = kv.split("=", 1)
        C.set_dotted(cfg, k, C.parse_value(v))
    if os.geteuid() != 0:
        print("IntentQoS must run as root (tc/nft/raw sockets)", file=sys.stderr)
        return 2
    eng = Engine(cfg, a.timeseries)

    def _sig(_s, _f):
        eng.running = False

    signal.signal(signal.SIGTERM, _sig)
    signal.signal(signal.SIGINT, _sig)
    eng.start()
    if not a.no_api:
        from .api import serve
        threading.Thread(target=serve, args=(eng,), daemon=True, name="api").start()
    try:
        eng.run()
    finally:
        eng.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
