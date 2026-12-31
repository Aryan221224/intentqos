"""IntentQoS in the operators' own language: a TR-181 data model for USP (TR-369), the standard that manages home gateways.

One vendor object, `Device.X_IntentQoS_AdaptiveQoS.`, holds what an operator reads and may change: rates, quality,
health, boosts, and commands such as Boost() and Rollback(). `OBJECTS` describes it (types, access, commands, events);
`Model` answers reads, writes and commands from the running engine; uspsvc.py offers it to the gateway's USP agent.

What people do at home (App, Lease) is part of the model only when the household shares it ([usp].share_apps).
"""
from __future__ import annotations

import re
import time

B = "Device.X_IntentQoS_AdaptiveQoS."
INT, LONG, DEC, STR, BOOL = "unsignedInt", "unsignedLong", "decimal", "string", "boolean"
R, W = "readOnly", "readWrite"

# object path -> params {name: (type, access, meaning)}, keys of a table, commands {name: (inputs, outputs)}, events
OBJECTS: dict[str, dict] = {
    B: {"params": {
        "Enable": (BOOL, W, "Adaptive QoS on (false: the known-safe baseline, automation paused)"),
        "Status": (STR, R, "Enabled, Paused, TestWindow or Error"),
        "Version": (STR, R, "Engine version"),
        "Backend": (STR, R, "Shaper: htb (a class tree) or cake"),
        "L4SMode": (STR, R, "How low-latency (ECT(1)) traffic is handled"),
        "Mode": (STR, W, "What comes first in the whole home: calls, games, films, work or empty"),
        "AppNumberOfEntries": (INT, R, "Apps in use"),
        "LeaseNumberOfEntries": (INT, R, "Active boosts")},
        "commands": {"Boost()": (("Target", "Goal", "DurationMinutes"), ("LeaseID", "GrantedDownstream", "GrantedUpstream")),
                     "EndBoost()": (("LeaseID",), ("Status",)),
                     "Trial()": (("Target", "Goal"), ("Verdict", "Summary")),
                     "SafeState()": ((), ("Status",)), "Rollback()": ((), ("Status",))},
        "events": {"Repair!": ("Fault", "Action", "Result")}},
    B + "Link.": {"params": {
        "DownstreamRate": (INT, R, "Shaped downstream rate now, kbit/s"),
        "UpstreamRate": (INT, R, "Shaped upstream rate now, kbit/s"),
        "DownstreamLineRate": (INT, R, "Line speed read from the last queue, kbit/s (0: no queue seen yet)"),
        "UpstreamLineRate": (INT, R, "The same for upstream"),
        "State": (STR, R, "idle, low, high, bloat, check, settle, rebaseline, blind, static"),
        "OnBackup": (BOOL, R, "The internet goes through the backup line"),
        "PathRTTMedian": (DEC, R, "Round trip on the internet path, median, ms")}},
    B + "Quality.": {"params": {
        "Enable": (BOOL, W, "Choose the policy by predicted quality"),
        "Overall": (DEC, R, "Weighted Quality of Outcome of the apps in use, 0-100 (RFC 10084)"),
        "WorstProtected": (DEC, R, "Lowest score among calls, games and boosted apps, 0-100"),
        "RefusedChanges": (INT, R, "Policy changes refused because a protected app would have suffered"),
        "BadMinutesToday": (INT, R, "Minutes with a badly working app in the last 24 hours"),
        "MainCause": (STR, R, "What was behind most of them: line_full, wifi, provider_slow, far, outage, ...")}},
    B + "Health.": {"params": {
        "State": (STR, R, "ok, warn or bad"),
        "Attention": (STR, R, "Readings that are not normal"),
        "Repairs": (INT, R, "What the router repaired by itself since it started"),
        "LastRepair": (STR, R, "The latest of them")}},
    B + "Safety.": {"params": {
        "Rollbacks": (INT, R, "Changes that failed and were taken back"),
        "ShieldInterventions": (INT, R, "Plans corrected by the safety limits"),
        "DailyBudgetMinutes": (INT, W, "Boost minutes per person and day")}},
    B + "App.{i}.": {"keys": ("Device", "Class"), "params": {
        "Device": (STR, R, "Device name or address"),
        "Class": (STR, R, "voip, video, gaming, streaming, web, bulk"),
        "QoO": (DEC, R, "Quality of Outcome, 0-100"),
        "LatencyP99": (DEC, R, "Round trip, 99th percentile, ms"),
        "Bottleneck": (STR, R, "wifi, line, none or idle")}},
    B + "Lease.{i}.": {"keys": ("ID",), "params": {
        "ID": (STR, R, "Identifier"),
        "Target": (STR, R, "Device, person or kind of app"),
        "Goal": (STR, R, "low_latency or throughput"),
        "RemainingTime": (INT, R, "Seconds until it ends by itself"),
        "Assurance": (STR, R, "satisfied, degraded, pending or infeasible")}},
}
MODES = ("calls", "games", "films", "work")


class Fault(Exception):
    def __init__(self, code: int, text: str):
        super().__init__(text)
        self.code, self.text = code, text


def generic(path: str) -> str:
    """The path in the data model's own spelling: instance numbers become {i}."""
    return re.sub(r"\.\d+(?=\.|$)", ".{i}", path)


def text(v) -> str:
    return "true" if v is True else "false" if v is False else "" if v is None else f"{v:g}" if isinstance(v, float) else str(v)


def _parts(path: str) -> list[str]:
    """Path elements; a search expression [..] is one element, dots inside it included."""
    return re.findall(r"\[[^\]]*\]|[^.\[\]]+", path)


def _match(el: str, params: dict) -> bool:
    """One search expression, e.g. [Class=="video"&&QoO<60], against the parameters of one instance."""
    for term in el[1:-1].split("&&"):
        m = re.fullmatch(r'\s*(\w+)\s*(==|!=|<=|>=|<|>)\s*"?([^"]*)"?\s*', term)
        if not m or m.group(1) not in params:
            raise Fault(7008, f"cannot search with {el}")
        a, op, b = params[m.group(1)], m.group(2), m.group(3)
        try:
            a, b = float(a), float(b)
        except ValueError:
            pass
        if type(a) is not type(b):
            return False
        if not {"==": a == b, "!=": a != b, "<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op]:
            return False
    return True


class Model:
    def __init__(self, eng):
        self.eng = eng

    @property
    def shared(self) -> bool:
        return bool(self.eng.cfg.get("usp", {}).get("share_apps"))

    # ------------------------------------------------------------------ values
    def values(self) -> dict[str, dict[str, str]]:
        """{object path: {parameter: value}} right now."""
        e = self.eng
        s = e.snapshot or {}
        est, xp = s.get("estimator") or {}, s.get("experience") or {}
        dn, up = est.get("down") or {}, est.get("up") or {}
        apps = (xp.get("apps") or []) if self.shared else []
        leases = [i for i in s.get("intents", []) if i.get("status") == "active"] if self.shared else []
        mode = next((i["target"][4:] for i in s.get("intents", []) if i.get("status") == "active" and i["target"].startswith("all:")), "")
        h = s.get("health") or {}
        fix = (h.get("repairs") or [{}])[0]
        day = e.explain_day(24.0)
        rtt = ((xp.get("path") or {}).get("rtt_ms") or {})
        out = {
            B: {"Enable": not s.get("paused", False), "Status": "Paused" if s.get("paused") else "TestWindow" if s.get("bypass") else "Enabled" if e.shaping_ok() else "Error",
                "Version": s.get("version"), "Backend": (s.get("config") or {}).get("backend"), "L4SMode": (s.get("l4s") or {}).get("mode"), "Mode": mode,
                "AppNumberOfEntries": len(apps), "LeaseNumberOfEntries": len(leases)},
            B + "Link.": {"DownstreamRate": dn.get("rate_kbit"), "UpstreamRate": up.get("rate_kbit"), "DownstreamLineRate": dn.get("line_kbit") or 0,
                          "UpstreamLineRate": up.get("line_kbit") or 0, "State": dn.get("state"), "OnBackup": bool(est.get("on_backup")),
                          "PathRTTMedian": rtt.get(50, rtt.get("50"))},
            B + "Quality.": {"Enable": bool((s.get("outcome") or {}).get("enabled")), "Overall": (s.get("outcome") or {}).get("objective"),
                             "WorstProtected": (s.get("outcome") or {}).get("worst_protected"), "RefusedChanges": (s.get("outcome") or {}).get("gated", 0),
                             "BadMinutesToday": len(day["bad"]), "MainCause": day["causes"][0]["cause"] if day["causes"] else ""},
            B + "Health.": {"State": h.get("state"), "Attention": "; ".join(h.get("attention") or []), "Repairs": len(e.care.healer.log),
                            "LastRepair": f"{fix.get('what')}: {', '.join(fix.get('did') or [])}" if fix else ""},
            B + "Safety.": {"Rollbacks": (s.get("safety") or {}).get("rollbacks", 0), "ShieldInterventions": (s.get("safety") or {}).get("shield_interventions", 0),
                            "DailyBudgetMinutes": round(e.intents.budget_min)}}
        for i, a in enumerate(apps, 1):
            lat = a.get("latency_ms") or {}
            out[f"{B}App.{i}."] = {"Device": a.get("device") or a.get("ip"), "Class": a.get("label"), "QoO": a.get("qoo"), "LatencyP99": lat.get(99, lat.get("99")),
                                   "Bottleneck": (a.get("bottleneck") or {}).get("where")}
        for i, x in enumerate(leases, 1):
            out[f"{B}Lease.{i}."] = {"ID": x["id"], "Target": x["target"], "Goal": x["goal"], "RemainingTime": round(x["remaining_s"]), "Assurance": x.get("assurance")}
        return {o: {k: text(v) for k, v in p.items()} for o, p in out.items()}

    def _objects(self, path: str, vals: dict) -> list[str]:
        """The live objects a path with instance numbers, * or a search expression means."""
        want = _parts(path)
        hits = []
        for o in vals:
            have = _parts(o)
            if len(have) != len(want):
                continue
            for n, (w, x) in enumerate(zip(want, have)):
                if not (w == x or w == "*" and x.isdigit() or w.startswith("[") and x.isdigit() and _match(w, vals[".".join(have[:n + 1]) + "."])):
                    break
            else:
                hits.append(o)
        return hits

    @staticmethod
    def _spelling(path: str) -> str:
        """The path with every way to name an instance replaced by {i}."""
        return ".".join("{i}" if p.isdigit() or p == "*" or p.startswith("[") else p for p in _parts(path)) + ("." if path.endswith((".", "]")) else "")

    def get(self, path: str) -> list[tuple[str, dict]]:
        """[(object, {parameter: value})] for a parameter, an object (with everything below it), * or a search."""
        vals = self.values()
        schema = self._spelling(path)
        if path.endswith("."):
            if not any(o.startswith(schema) for o in OBJECTS):
                raise Fault(7026, f"{path} is not in the data model")
            if schema in OBJECTS and "{i}" not in schema or schema not in OBJECTS and not any(x in path for x in "*["):
                return [(o, p) for o, p in vals.items() if o.startswith(path)]
            return [(o, p) for h in self._objects(path, vals) for o, p in vals.items() if o.startswith(h)]
        obj, _, name = path.rpartition(".")
        if name not in OBJECTS.get(self._spelling(obj + "."), {"params": {}})["params"]:
            raise Fault(7026, f"{path} is not in the data model")
        return [(o, {name: vals[o][name]}) for o in self._objects(obj + ".", vals)]

    def instances(self, path: str) -> list[tuple[str, dict]]:
        """[(instance path, unique keys)] below a path."""
        schema = self._spelling(path)
        if not any(o.startswith(schema) for o in OBJECTS):
            raise Fault(7026, f"{path} is not in the data model")
        vals = self.values()
        return [(o, {k: p[k] for k in OBJECTS[generic(o)]["keys"]}) for o, p in vals.items() if o.startswith(path) and "keys" in OBJECTS[generic(o)]]

    # ------------------------------------------------------------------ writing
    def set(self, obj: str, name: str, value: str) -> None:
        p = OBJECTS.get(self._spelling(obj), {"params": {}})["params"].get(name)
        if p is None:
            raise Fault(7010, f"{obj}{name} is not in the data model")
        if p[1] != W:
            raise Fault(7013, f"{name} cannot be written")
        e = self.eng
        if p[0] == BOOL:
            if value.lower() not in ("true", "false", "1", "0"):
                raise Fault(7011, f"{name} is true or false")
            value = value.lower() in ("true", "1")
        if (obj, name) == (B, "Enable"):
            e.set_paused(not value, "the operator (USP)")
        elif (obj, name) == (B, "Mode"):
            if value and value not in MODES:
                raise Fault(7012, f"Mode is one of {', '.join(MODES)} or empty")
            if value:
                r = e.request_boost({"target": f"all:{value}", "until": "tonight", "requester": "operator"})
                if not r.get("ok"):
                    raise Fault(7009, r.get("reason", "refused"))
            else:
                for i in list(e.intents.live()):
                    if i.kind:
                        e.intents.cancel(i.id)
        else:
            from .manage import apply_live
            key = {(B + "Quality.", "Enable"): "outcome.enabled", (B + "Safety.", "DailyBudgetMinutes"): "intents.daily_budget_min"}[obj, name]
            try:
                apply_live(e, {key: value if isinstance(value, bool) else float(value)}, by="the operator (USP)")
            except ValueError as ex:
                raise Fault(7012, str(ex)) from None
        self._again()

    def _again(self) -> None:
        """What was just changed shows in the next read, not half a second later."""
        s = self.eng.snapshot
        if s:
            s["paused"] = self.eng.paused
            s["intents"] = self.eng.intents.snapshot(time.time())
            s["outcome"] = self.eng.outcome.info()

    def operate(self, command: str, args: dict) -> dict:
        obj, _, name = command.rpartition(".")
        spec = OBJECTS.get(obj + ".", {}).get("commands", {}).get(name)
        if spec is None:
            raise Fault(7026, f"{command} is not in the data model")
        extra = set(args) - set(spec[0])
        if extra:
            raise Fault(7027, f"unknown input: {', '.join(sorted(extra))}")
        e = self.eng
        if name in ("Boost()", "Trial()"):
            from .api import resolve_target
            req = {"target": resolve_target(e, args.get("Target", "")), "goal": args.get("Goal") or "low_latency", "requester": "operator"}
            if name == "Trial()":
                t = e.twin.ask({"boost": req})
                return {"Verdict": t["verdict"], "Summary": t["summary"]}
            try:
                req["duration_s"] = float(args.get("DurationMinutes") or 60) * 60
                r = e.request_boost(req)
            except ValueError as ex:
                raise Fault(7027, str(ex)) from None
            if not r.get("ok"):
                raise Fault(7022, r.get("reason", "refused"))
            self._again()
            i = r["intent"]
            return {"LeaseID": i["id"], "GrantedDownstream": text(round(i["granted_down_kbit"])), "GrantedUpstream": text(round(i["granted_up_kbit"]))}
        if name == "EndBoost()":
            if not e.intents.cancel(args.get("LeaseID", "")):
                raise Fault(7022, "no such boost")
            self._again()
            return {"Status": "ended"}
        if name == "SafeState()":
            e.go_safe("the operator (USP) asked for the safe baseline")
            return {"Status": "safe baseline"}
        e.operator_rollback()
        return {"Status": "last known good policy"}


def data_model(eng) -> dict:
    """The model with its present values, for GET /api/usp."""
    return {"values": {o + k: v for o, p in Model(eng).values().items() for k, v in p.items()},
            "schema": {o + k: {"type": t, "access": a, "description": d} for o, x in OBJECTS.items() for k, (t, a, d) in x["params"].items()},
            "commands": {o + k: {"inputs": list(i), "outputs": list(q)} for o, x in OBJECTS.items() for k, (i, q) in x.get("commands", {}).items()}}
