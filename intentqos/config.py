"""Configuration loading (TOML, stdlib only) with documented defaults."""
from __future__ import annotations

import copy
import json
import os
import re

try:
    import tomllib
except ModuleNotFoundError:          # Python < 3.11 (e.g. OpenWrt 21.02 / GL.iNet stock firmware ship 3.9)
    tomllib = None


def _mini_toml(text: str) -> dict:
    """Minimal TOML reader for Python < 3.11: [tables], key = value with strings, numbers, booleans and
    one-line arrays. Enough for the configs this project writes (intentqos-uci, the examples)."""
    out: dict = {}
    cur = out
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.fullmatch(r"\[([A-Za-z0-9_.-]+)\]\s*(#.*)?", line)
        if m:
            cur = out
            for part in m.group(1).split("."):
                cur = cur.setdefault(part, {})
            continue
        k, sep, v = line.partition("=")
        if not sep:
            raise ValueError(f"cannot parse config line: {raw!r}")
        v = v.strip()
        # drop a trailing comment that is outside any string
        q, i = False, 0
        for i, ch in enumerate(v):
            if ch == '"' and (i == 0 or v[i - 1] != "\\"):
                q = not q
            elif ch == "#" and not q:
                v = v[:i].rstrip()
                break
        if v.startswith("'") and v.endswith("'"):
            v = json.dumps(v[1:-1])
        cur[k.strip().strip('"')] = json.loads(v)
    return out


def _load_toml(f) -> dict:
    data = f.read()
    if tomllib is not None:
        return tomllib.loads(data.decode())
    return _mini_toml(data.decode())

DEFAULTS: dict = {
    "interfaces": {
        "lan": "eth1",                 # egress toward the home  => DOWNLOAD shaping happens here
        "wan": "eth0",                 # egress toward the ISP   => UPLOAD shaping happens here
        "lan_subnets": ["192.168.1.0/24"],
        "lan_ipv6_auto": True,         # add the LAN interface's IPv6 prefixes (ISP-delegated, can change) at run time
    },
    "link": {
        "down_mbit": 100.0,            # nominal plan rates (what the ISP sells)
        "up_mbit": 20.0,
        "start_fraction": 0.90,        # initial shaper rate as a fraction of nominal
        "min_fraction": 0.02,          # never shape below this fraction of the plan ... (bounded remediation;
        "min_kbit": 1000,              # ... nor below 1 Mbit/s. Low enough to shape a 4G backup link that is
                                       # a tenth of a symmetric fibre plan, e.g. 8 Mbit/s up on a 100/100 plan)
        "max_fraction": 0.95,          # never shape above this fraction of nominal (keeps the queue in our hands)
        "max_fraction_down": 0.90,     # download is shaped AFTER the bottleneck, so it needs more margin
        "max_fraction_up": 0.95,       # with the estimator disabled (static arm) the shaper sits at these ceilings
    },
    "estimator": {
        "enabled": True,
        "reflectors": ["1.1.1.1", "8.8.8.8", "9.9.9.9", "208.67.220.220",       # IPv4: ICMP timestamp, else echo (sqm-autorate lists the last two as giving timestamps)
                       "2606:4700:4700::1111", "2001:4860:4860::8888"],   # IPv6 (ICMPv6 echo), used when the router has it
        "method": "icmp-ts",           # icmp-ts (one-way delay per direction) | icmp-echo (RTT only)
        "probe_interval_ms": 100,
        "core_full": 0.85,             # packets take this much of a core: a queue now may be the router's own
        "core_room": 0.75,             # below this it has room again: look for more speed as usual
        "tick_ms": 200,
        "bloat_threshold_ms": 15.0,    # delay rise over baseline that counts as bufferbloat
        "bloat_window_ms": 400,        # bloat = the MINIMUM delay rise over this window exceeds the threshold
        "bloat_min_samples": 3,        # ... and the window holds at least this many samples
        "surge_ms": 45.0,              # two samples in a row this far above normal while busy: act now, do not wait for the window
        "drain_ms": 500,               # on a queue: send enough below the line that it is empty after about this long ...
        "settle_fraction": {"down": 0.95, "up": 0.95},  # ... then shape at this share of the line speed the queue showed
        "patience_s": 4.0,             # wait this long before looking for more; doubled (to 32 s) each time the speed is confirmed
        "climb_start": 0.004,          # looking for more: first steps per tick (they grow by a fifth each tick) ...
        "climb_max": 0.05,             # ... up to this
        "climb_queue_ms": 5.0,         # while looking for more, this much queue is already the answer
        "high_load": 0.75,
        "low_load": 0.40,
        "increase_hold_ms": 2000,      # after a decrease, hold increases for this long
        "baseline_alpha_up": 0.002,    # slow upward drift of the unloaded delay baseline
        "baseline_alpha_down": 0.25,   # fast downward correction
        "blind_backoff_load": 0.5,     # probes silent while we push at least this share of the rate: a queue too
        "blind_backoff": 0.3,          # ... deep for replies to return (a failover to a slower line). Cut by this
        "blind_floor_fraction": 0.3,   # ... every 2 s, not below this share of the base rate
        "path_change_fraction": 0.3,   # WAN gateway changed: restart at this share of the base rate, new baselines
        "deep_queue_ms": 100.0,       # a queue this deep: cut to what the line delivered, however little
        "drift_quiet_s": 30.0,        # drift back toward the plan rate only this long after the last queue
    },
    "capture": {
        "backend": "auto",             # auto: native helper (router/iq-capture) when present, else Python; where the
                                       # LAN is a bridge the counting then moves into the kernel (iq-flow.bpf.o: Linux
                                       # 6.6+, or kmod-sched-bpf) if it counts the same as the helper's packet ring.
                                       # ebpf: that on any LAN interface | helper: packet ring only | python
        "helper_path": "",
        "bpf_object": "",              # iq-flow.bpf.o; default: router/ next to the engine or /usr/lib/intentqos
    },
    "classifier": {
        "mode": "ml",                  # ml | rules  (ml falls back to rules if no model is present)
        "apps_path": "models/apps.json",      # who owns which internet address (scripts/build_apps.py)
        "model_path": "models/flowclf.iqm",   # pure-Python router format (ml/export_model.py)
        "conformal_alpha": 0.10,       # 90% coverage prediction sets; abstain when the set has >1 class
        "commit_ticks": 2,             # a new label must persist N ticks before it moves a flow (anti-flap)
        "demote_ticks": 20,            # ... and N ticks (~10 s) before it moves a flow to a LOWER-priority tin:
                                       # a starved video stream looks like a download, and demoting it would
                                       # starve it further (lock-in), so demotion needs sustained evidence
        "bulk_trigger_pps": 100,       # rule baseline (qosify-inspired defaults)
        "bulk_trigger_s": 5.0,
        "prio_max_avg_pkt_len": 500,
        "overrides_path": "data/overrides.json",
        "labels_path": "",             # committed class per live flow, kept across an engine restart; default <data.dir>/labels.json
        "restore_max_age_s": 120,      # labels older than this are not restored (the flows will have ended)
        "corrections_path": "data/corrections.jsonl",
        "adaptive_conformal": True,    # re-tune alpha online (Gibbs & Candes 2021) from household and weak-label feedback
        "repredict_s": 2.0,            # CPU: an established flow is re-run through the model every 2 s, not every tick
        "repredict_young_s": 30.0,     # ... flows younger than this (their features still change fast) every tick
    },
    "weak_labels": {
        "path": "data/weak_labels.json",
        "fetch_ms365": False,          # download Microsoft's published Optimize endpoints (Teams media) weekly
        "max_age_s": 604800,
    },
    "policy": {
        "tick_ms": 500,
        "adaptive_shares": True,
        "floor_fraction": {"voice": 0.05, "video": 0.05, "stream": 0.05, "besteffort": 0.10, "bulk": 0.05},
        "realtime_headroom": 1.3,      # reserve measured realtime demand x headroom
        "max_realtime_fraction": 0.60,
        "remainder_bulk_share": 1 / 3,  # what is left after floors and realtime: bulk gets this share, best effort the rest
        "max_rate_increase_per_tick": 0.15,
        "max_rate_decrease_per_tick": 0.85,  # cutting is the safe direction: a line that drops to a fifth is followed at once
        "max_changes_per_minute": 180,
        "apply_threshold": 0.05,       # skip tc updates smaller than 5 % (hysteresis)
        "starvation_s": 3.0,           # a tin with backlog but no service for this long => rollback
        "safe_fraction": 0.85,         # the known-safe baseline shapes at 85 % of nominal, one fair class
    },
    "enforce": {
        "backend": "auto",             # auto (class tree, else CAKE) | cake | htb
        "nat": False,                  # set true when the gateway NATs (CAKE nat keyword)
        "mark_dscp": True,             # also write DSCP so Wi-Fi WMM / CAKE diffserv honour the class
        "nft_table": "intentqos",
        "flow_timeout_s": 60,
        "l4s": True,                   # ECT(1) packets get CE marks at 1 ms (fq_codel ce_threshold_selector)
        "host_fair": True,             # CAKE leaves in the class tree: fair per device, then per connection
        "dualpi2": False,              # DualPI2 (Linux 6.17+) in the L4S class instead of fq_codel with L4S marking
        "cake_mq": True,               # CAKE per hardware queue (Linux 7.0) on multi-queue interfaces
        "gro_ms": 2.0,                 # packets the network card merges may last this long on the line (0: no limit)
        "flow_offload": "off",         # off | software-bulk | hardware-bulk (research; needs capture.backend=ebpf)
    },
    "outcome": {
        "enabled": True,               # choose policy parameters by predicted Quality of Outcome
        "gate": True,                  # refuse guarantee moves predicted to hurt a call, game or lease
        "period_s": 2.0,
        "gate_min_qoo": 60.0,
        "gate_drop": 10.0,
        "safe_tuning": False,          # SafeOpt-style per-home tuning of the bloat threshold (opt-in)
        "tune_dwell_s": 60.0,
        "tune_safety_min": 60.0,
    },
    "software": {
        "slots_dir": "/usr/lib/intentqos-versions",   # updates sent by the operator, each in its own folder
    },
    "healer": {
        "enabled": True,               # look after the router: put back what disappears, restart what hangs, say what needs a person
    },
    "guard": {                         # stop traffic to networks known to be run by criminals (public lists, fetched daily)
        "enabled": False,
        "urls": [],                    # other lists than the two built in
    },
    "usp": {                           # the operator's standard (TR-369): offer our data model to the gateway's USP agent
        "enabled": False,
        "socket": "/var/run/usp/broker_controller_path",
        "endpoint_id": "proto::intentqos",
        "share_apps": False,           # also what is used at home (App, Lease); otherwise only the line and the router
    },
    "wifi": {
        "turns": True,                 # more airtime for a device with a boost or in a call (airwaves.py)
        "control": False,              # let the router move the Wi-Fi to a better channel at quiet times
        "cvt_max": 0.8,                # Sundaresan et al.: steady packet gaps below this = a bottleneck upstream
        "lan_rtt_ms": 15.0,            # ... and LAN RTT above this = the Wi-Fi is that bottleneck
        "min_pps": 100.0,
    },
    "identity": {
        "dhcp_hook_path": "/tmp/intentqos/dhcp.jsonl",  # nosec B108 -- OpenWrt's own files in /tmp (a RAM disk only root writes to)
        "leases_path": "/tmp/dhcp.leases",  # nosec B108 -- OpenWrt's own files in /tmp (a RAM disk only root writes to)
        "fingerprints_path": "",       # optional {"<option 55 list>": "<type>"} file of verified fingerprints
    },
    "cellular": {
        "enabled": False,              # only for routers with their own modem (ModemManager)
        "bandwidth_mhz": 20.0,
        "share": 0.35,
        "fade_db": 6.0,
    },
    "qoo": {},                         # per-class overrides of the Quality of Outcome thresholds (qoo.py)
    "intents": {
        "max_duration_s": 8 * 3600,
        "default_duration_s": 3600,
        "daily_budget_min": 480,       # boost-minutes per requester per day (token bucket)
        "max_boost_fraction": 0.60,    # all intents together may reserve at most this share
        "default_demand_kbit": {"down": 3000, "up": 2000},
        "store_path": "data/intents.json",
    },
    "api": {
        "listen": "0.0.0.0:8080",
        "token_env": "INTENTQOS_TOKEN",  # if this env var is set, mutating calls need Bearer <token>
        "require_auth": False,         # True on a real router: every /api call needs the router key or a session
        "key_file": "",                # the router key (created 0600 on first start when require_auth is on)
    },
    "failover": {
        "enabled": True,               # fibre -> backup line (a phone's USB tethering on the home kit); does nothing
                                       # while the router has no second default route
        "interval_s": 1.0,             # one probe through the fibre device per interval
        "fail_after_s": 3.0,           # no answer for this long -> internet through the backup line
        "recover_after_s": 10.0,       # answers again for this long -> back on the fibre (hold-down)
        "max_drill_s": 300.0,          # longest drill the Test Kit may ask for
        "backup_start_up_mbit": 2.0,   # the shaper's first rates on the backup line: a phone's 4G upload is often
        "backup_start_down_mbit": 6.0, # below 5 Mbit/s and its buffer holds seconds, so start where it cannot fill;
                                       # load lifts the rates within seconds. Never above the plan-based restart.
        "backup_learned_keep": 0.8,    # later failovers start at this share of the rates last learned on the line
    },
    "watchdog": {
        "heartbeat_path": "/run/intentqos/heartbeat.json",
        "timeout_s": 8.0,              # shaping stays in place while the engine is slow; a trip drops every flow
                                       # priority. 3 s tripped 16 times in an hour on a loaded emulated router.
        "exit_state": "safe",          # safe | passthrough  (what to leave behind on shutdown/failure)
    },
    "agent": {
        "controller_url": "",          # operator controller, e.g. https://qos.isp.example ; empty = standalone
        "ca_file": "",                 # operator CA bundle for the controller's TLS certificate
        "client_cert": "",             # optional mTLS client certificate/key (factory-provisioned)
        "client_key": "",
        "serial": "",                  # default: device-tree serial, DMI serial or WAN MAC
        "claim_code": "",              # one-time code printed on the router label (zero-touch enrolment)
        "release_pubkey": "",          # operator release key (Ed25519, hex) that signs configs and models
        "engine_api": "http://127.0.0.1:8080",
        "state_path": "data/agent.json",
        "models_dir": "data/models",   # models installed by the controller (the shipped one stays in models/)
        "telemetry_interval_s": 15,
        "buffer_records": 480,
    },
    "data": {
        "dir": "data",                 # volatile files (events, usage); on a router: /tmp/intentqos (RAM, no flash wear)
        "state_dir": "",               # files that must survive a reboot (devices, schedules, managed config); default = dir
        "timeseries": True,
    },
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load(path: str | None = None, overrides: dict | None = None) -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    if path:
        with open(path, "rb") as f:
            cfg = _merge(cfg, _load_toml(f))
    if overrides:
        cfg = _merge(cfg, overrides)
    # Relative paths (models/, data/) resolve against the project root when the config lives in
    # <project>/config/, otherwise against the working directory (e.g. systemd WorkingDirectory).
    base = os.path.dirname(os.path.abspath(path)) if path else os.getcwd()
    cfg["_root"] = os.path.dirname(base) if os.path.basename(base) == "config" else os.getcwd()
    return cfg


def resolve(cfg: dict, rel: str) -> str:
    """Resolve a project-relative path from the config."""
    return rel if os.path.isabs(rel) else os.path.join(cfg.get("_root", os.getcwd()), rel)


def set_dotted(cfg: dict, dotted: str, value) -> None:
    keys = dotted.split(".")
    d = cfg
    for k in keys[:-1]:
        d = d.setdefault(k, {})
    d[keys[-1]] = value


def parse_value(s: str):
    low = s.lower()
    if low in ("true", "false"):
        return low == "true"
    try:
        return json.loads(s) if s.startswith("[") else int(s)
    except ValueError:
        pass
    try:
        return float(s)
    except ValueError:
        return s
