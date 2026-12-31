"""The real engine on a pretend kernel: tc and nft are recorded instead of run, packets come from a script, time is ours.

    with Home() as h:
        h.call("192.168.50.10")            # a voice call on that device from now on
        h.download("192.168.50.12")
        h.run(20)                          # 20 seconds of household
        h.eng.snapshot["experience"]
"""
import copy
import os
import re
import shutil
import sys
import tempfile
import threading
import time
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from intentqos import capture, daemon, enforce  # noqa: E402
from intentqos.config import load  # noqa: E402

LAN = "192.168.50.0/24"


class PretendKernel(enforce.Backend):
    """Remembers the plan and serves every class at once (no queues, no drops)."""
    name = "htb"
    leaf = "fq_codel"

    def __init__(self, home, cfg):
        super().__init__("lan0", "wan0", cfg)
        self.home, self.plan, self.up_ = home, None, False
        self.bytes = {"down": {}, "up": {}}
        self.lose = {"down": 0.0, "up": 0.0}        # packets a second that the queues throw away
        self.lost = {"down": 0.0, "up": 0.0}

    def setup(self, plan):
        self.plan, self.up_ = copy.deepcopy(plan), True

    def apply(self, plan):
        self.plan = copy.deepcopy(plan)

    def teardown(self):
        self.up_ = False

    def verify(self, plan):
        return self.up_

    def stats(self):
        out = {}
        for d, tins in self.bytes.items():
            t = {n: {"bytes": tins.get(n, 0), "packets": tins.get(n, 0) // 1000, "drops": int(self.lost[d]) if n == "bulk" else 0, "backlog": 0}
                 for n in enforce.TIN_NAMES.values()}
            out[d] = {"tins": t, "total": {"bytes": sum(x["bytes"] for x in t.values()) + 1}}
        return out

    def priority(self, tin):
        return f"1:{tin + 1}"

    def has_l4s_class(self):
        return True


class Probes:
    """The delay probes: the samples of the last tick."""
    def __init__(self):
        self.waiting, self.normal, self.surge_ms, self.interval, self.alarm = [], {}, 0.0, 0.1, threading.Event()

    def drain(self):
        out, self.waiting = self.waiting, []
        return out

    def info(self):
        return {}

    def arrivals(self):
        return None

    def listen(self, dev):
        pass

    def pace(self, seconds):
        self.interval = seconds

    def expect(self, normal, surge_ms):
        self.normal, self.surge_ms = dict(normal), surge_ms

    def forget(self):
        self.forgot = getattr(self, "forgot", 0) + 1

    def wait(self, seconds):
        hit = self.alarm.wait(seconds)
        self.alarm.clear()
        return hit

    def wake(self):
        self.alarm.set()

    def stop(self):
        pass


class Home:
    def __init__(self, down=100, up=20, **over):
        self.dir = tempfile.mkdtemp()
        at = lambda name: os.path.join(self.dir, name)                                                                   # noqa: E731
        conf = {"link": {"down_mbit": down, "up_mbit": up}, "interfaces": {"lan": "lan0", "wan": "wan0", "lan_subnets": [LAN], "lan_ipv6_auto": False},
                "data": {"dir": self.dir, "state_dir": self.dir}, "healer": {"enabled": False}, "intents": {"store_path": at("intents.json")},
                "classifier": {k: at(f"{k}.json") for k in ("overrides_path", "corrections_path", "labels_path")}, "watchdog": {"heartbeat_path": at("hb")}}
        for k, v in over.items():                                # a test's settings are added to a section, they do not replace it
            conf[k] = {**conf[k], **v} if isinstance(v, dict) and isinstance(conf.get(k), dict) else v
        self.cfg = load(None, conf)
        self.nft: list = []
        self.now, self.flows, self.port = 1000.0, [], 40000
        self.wall0 = time.time()
        self.delay = {"down": 0.0, "up": 0.0}                    # ms of queue the delay probes see ...
        self.answers = True                                      # ... if somebody answers them
        self.own_page = 0.0                                      # kbit/s that the router itself sends to somebody at home

    def __enter__(self):
        ok = lambda *a, **k: mock.Mock(returncode=0, stdout="", stderr="")                                               # noqa: E731
        self.patches = [mock.patch.object(daemon, "choose_backend", lambda cfg, lan, wan: PretendKernel(self, cfg)),
                        mock.patch.object(enforce, "run", lambda cmd, inp=None, check=True: self.nft.append((" ".join(cmd), inp or "")) or ""),
                        mock.patch.object(enforce.subprocess, "run", lambda *a, **k: self.nft.append((" ".join(a[0]), k.get("input") or "")) or ok())]
        for p in self.patches:
            p.start()
        self.eng = daemon.Engine(self.cfg)
        e = self.eng
        e.capture = mock.Mock(stats=lambda: {}, kernel=False, better=lambda: None)
        e.enforcer.setup(daemon.decide(e.cfg, {"down": e.estimator.down.rate, "up": e.estimator.up.rate}, daemon._zero_demand(), []))
        e.estimator.enabled = True
        e.estimator.prober = Probes()
        e.failover.tick = lambda now: None
        e.failover.active_dev = lambda now: None
        e.devkeys.reader = lambda: []                      # (this machine's own neighbours are not the household)
        return self

    def __exit__(self, *a):
        for p in self.patches:
            p.stop()
        if self.eng._ts:
            self.eng._ts.close()
        shutil.rmtree(self.dir, ignore_errors=True)
        # The engine goes on when one of its parts fails and only logs it; a test must not pass over that.
        hidden = {e["msg"] for e in self.eng.events.buf if re.search(r"\b(Type|Value|Key|Attribute|Name|Index|UnboundLocal|ZeroDivision|Assertion)Error\b", e["msg"])}
        if hidden and not (a and a[0]):
            raise AssertionError(f"a part of the engine failed in silence: {sorted(hidden)[:3]}")

    # ------------------------------------------------------------------ traffic: (device, remote, proto, port, packets/s down, size, packets/s up, size)
    def flow(self, dev, remote, proto, rport, pps_dn, size_dn, pps_up, size_up, syn=False):
        self.port += 1
        f = {"key": (dev, remote, proto, self.port, rport), "dn": (pps_dn, size_dn), "up": (pps_up, size_up), "cd": 0.0, "cu": 0.0, "syn": syn}
        self.flows.append(f)
        return f

    def call(self, dev, remote="203.0.113.10"):
        return self.flow(dev, remote, 17, 5004, 50, 220, 50, 220)

    def video_call(self, dev, remote="203.0.113.11"):
        return self.flow(dev, remote, 17, 3478, 260, 1050, 200, 1050)

    def download(self, dev, mbit=60, remote="198.51.100.20"):
        return self.flow(dev, remote, 6, 443, mbit * 1e6 / 8 / 1450, 1450, mbit * 1e6 / 8 / 1450 / 2, 60, syn=True)

    def film(self, dev, mbit=20, remote="198.51.100.30"):
        """A film: the player fills its buffer for two seconds and rests for two."""
        f = self.flow(dev, remote, 6, 443, 2 * mbit * 1e6 / 8 / 1450, 1450, mbit * 1e6 / 8 / 1450 / 4, 60, syn=True)
        f["pause"] = (2.0, 4.0)
        return f

    def stop(self, f):
        self.flows.remove(f)

    def _packets(self, dt):
        e, t0, n = self.eng, self.now, 20
        for i in range(n):
            now = t0 + dt * i / n
            for f in self.flows:
                if "pause" in f and now % f["pause"][1] >= f["pause"][0]:
                    continue
                dev, rem, proto, lp, rp = f["key"]
                for d, c in (("dn", "cd"), ("up", "cu")):
                    pps, size = f[d]
                    f[c] += pps * dt / n
                    k, f[c] = int(f[c]), f[c] - int(f[c])
                    for _ in range(k):
                        v = 6 if ":" in dev else 4
                        p = (v, rem, dev, proto, rp, lp, size, 0) if d == "dn" else (v, dev, rem, proto, lp, rp, size, 2 if f.pop("syn", False) else 0)
                        e.table.add(p, now)
                    tin = enforce.TIN_NAMES.get(e.flow_tin.get(f["key"]), "besteffort")
                    b = e.backend.bytes["down" if d == "dn" else "up"]
                    b[tin] = b.get(tin, 0) + k * size

    def clock(self):
        """The household's time of day, for calls into the engine from outside its loop."""
        return mock.patch.object(daemon.time, "time", lambda: self.wall0 + self.now - 1000.0)

    def run(self, seconds):
        """Let the household live for that long; the engine ticks as it would on the router."""
        e, dt = self.eng, self.eng.tick_s
        for _ in range(int(round(seconds / dt))):
            self._packets(dt)
            self.now += dt
            for d, pps in e.backend.lose.items():
                e.backend.lost[d] += pps * dt
            if self.own_page:
                b = e.backend.bytes["down"]
                b["besteffort"] = b.get("besteffort", 0) + int(self.own_page * 125 * dt)
            est = e.estimator
            for r in ("9.9.9.9", "1.1.1.1") if self.answers else ():
                u, d = 5.0 + self.delay["up"], 5.0 + self.delay["down"]
                est.prober.waiting.append((self.now, r, u + d, u, d))
            with self.clock():
                e.tick(self.now)
        return e.snapshot

    def quality(self, dev, label=None):
        return [a["qoo"] for a in self.eng.xp.snapshot.get("apps", []) if a["ip"] == dev and (label is None or a["label"] == label) and a["qoo"] is not None]


_ = capture
