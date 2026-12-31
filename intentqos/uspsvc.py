"""IntentQoS as a USP service (TR-369 1.3 "software modularization"): it registers its part of the data model with the
gateway's USP agent over a UNIX socket. From then on the operator's USP controller reads, sets and runs it like any
other part of the gateway, through the agent and under the agent's access rules. Tested against the Broadband
Forum's reference agent (obuspa), the one prplWare and RDK-B build in (systemsim/usp/).

Written from the public message definitions (usp-msg-1-4.proto, usp-record-1-4.proto). Python's standard library has no
protobuf, so the few messages needed are described in a table and coded here.
"""
from __future__ import annotations

import os
import socket
import struct
import threading
import time

from . import usp

MAX_FRAME = 4 << 20
HANDSHAKE, ERROR, RECORD = 1, 2, 3
GET, NOTIFY, SET, OPERATE, ADD, DELETE, SUPPORTED_DM, INSTANCES, NOTIFY_RESP, PROTOCOL, REGISTER = 1, 3, 4, 6, 8, 10, 12, 14, 16, 17, 19
SUBS = "Device.LocalAgent.Subscription."

# message -> field number: (name, kind). kinds: s text, y bytes, v number or flag, x fixed32, m map of texts, or a message;
# * after the kind: repeated
FAIL, PERR = {1: ("err_code", "x"), 2: ("err_msg", "s")}, {1: ("param", "s"), 2: ("err_code", "x"), 3: ("err_msg", "s")}
S: dict[str, dict] = {
    "Record": {1: ("version", "s"), 2: ("to_id", "s"), 3: ("from_id", "s"), 4: ("payload_security", "v"), 7: ("no_session_context", "Plain"),
               8: ("session_context", "Session"), 12: ("disconnect", "Bye"), 13: ("uds_connect", "Empty")},
    "Plain": {2: ("payload", "y")}, "Session": {7: ("payload", "y*")}, "Bye": {1: ("reason", "s"), 2: ("reason_code", "x")}, "Empty": {},
    "Msg": {1: ("header", "Header"), 2: ("body", "Body")}, "Header": {1: ("msg_id", "s"), 2: ("msg_type", "v")},
    "Body": {1: ("request", "Request"), 2: ("response", "Response"), 3: ("error", "Error")},
    "Request": {1: ("get", "Get"), 2: ("get_supported_dm", "Gsdm"), 3: ("get_instances", "Geti"), 4: ("set", "Set"), 5: ("add", "Add"), 6: ("delete", "Delete"),
                7: ("operate", "Operate"), 8: ("notify", "Notify"), 9: ("get_supported_protocol", "Gsp"), 10: ("register", "Register")},
    "Response": {1: ("get_resp", "GetR"), 2: ("get_supported_dm_resp", "GsdmR"), 3: ("get_instances_resp", "GetiR"), 4: ("set_resp", "SetR"), 5: ("add_resp", "AddR"),
                 6: ("delete_resp", "DelR"), 7: ("operate_resp", "OpR"), 8: ("notify_resp", "NotR"), 9: ("get_supported_protocol_resp", "GspR"), 10: ("register_resp", "RegR")},
    "Error": {1: ("err_code", "x"), 2: ("err_msg", "s")},
    "Get": {1: ("param_paths", "s*"), 2: ("max_depth", "x")}, "GetR": {1: ("req_path_results", "GetP*")},
    "GetP": {1: ("requested_path", "s"), 2: ("err_code", "x"), 3: ("err_msg", "s"), 4: ("resolved_path_results", "GetO*")},
    "GetO": {1: ("resolved_path", "s"), 2: ("result_params", "m")},
    "Gsdm": {1: ("obj_paths", "s*"), 2: ("first_level_only", "v"), 3: ("return_commands", "v"), 4: ("return_events", "v"), 5: ("return_params", "v"), 6: ("return_unique_key_sets", "v")},
    "GsdmR": {1: ("req_obj_results", "GsdmO*")},
    "GsdmO": {1: ("req_obj_path", "s"), 2: ("err_code", "x"), 3: ("err_msg", "s"), 4: ("data_model_inst_uri", "s"), 5: ("supported_objs", "SObj*")},
    "SObj": {1: ("supported_obj_path", "s"), 2: ("access", "v"), 3: ("is_multi_instance", "v"), 4: ("supported_commands", "SCmd*"), 5: ("supported_events", "SEv*"),
             6: ("supported_params", "SPar*"), 7: ("divergent_paths", "s*"), 8: ("unique_key_sets", "SKey*")},
    "SPar": {1: ("param_name", "s"), 2: ("access", "v"), 3: ("value_type", "v"), 4: ("value_change", "v")},
    "SCmd": {1: ("command_name", "s"), 2: ("input_arg_names", "s*"), 3: ("output_arg_names", "s*"), 4: ("command_type", "v")},
    "SEv": {1: ("event_name", "s"), 2: ("arg_names", "s*")}, "SKey": {1: ("key_names", "s*")},
    "Geti": {1: ("obj_paths", "s*"), 2: ("first_level_only", "v")}, "GetiR": {1: ("req_path_results", "GetiP*")},
    "GetiP": {1: ("requested_path", "s"), 2: ("err_code", "x"), 3: ("err_msg", "s"), 4: ("curr_insts", "Inst*")},
    "Inst": {1: ("instantiated_obj_path", "s"), 2: ("unique_keys", "m")},
    "Gsp": {1: ("controller_supported_protocol_versions", "s")}, "GspR": {1: ("agent_supported_protocol_versions", "s")},
    "Set": {1: ("allow_partial", "v"), 2: ("update_objs", "SetO*")}, "SetO": {1: ("obj_path", "s"), 2: ("param_settings", "PSet*")},
    "PSet": {1: ("param", "s"), 2: ("value", "s"), 3: ("required", "v")},
    "SetR": {1: ("updated_obj_results", "SetRO*")}, "SetRO": {1: ("requested_path", "s"), 2: ("oper_status", "SetSt")},
    "SetSt": {1: ("oper_failure", "SetF"), 2: ("oper_success", "SetOk")}, "SetF": {**FAIL, 3: ("updated_inst_failures", "SetIF*")},
    "SetIF": {1: ("affected_path", "s"), 2: ("param_errs", "PErr*")}, "PErr": PERR,
    "SetOk": {1: ("updated_inst_results", "SetIR*")}, "SetIR": {1: ("affected_path", "s"), 2: ("param_errs", "PErr*"), 3: ("updated_params", "m")},
    "Add": {1: ("allow_partial", "v"), 2: ("create_objs", "SetO*")}, "AddR": {1: ("created_obj_results", "AddRO*")},
    "AddRO": {1: ("requested_path", "s"), 2: ("oper_status", "AddSt")}, "AddSt": {1: ("oper_failure", "Fail"), 2: ("oper_success", "AddOk")}, "Fail": FAIL,
    "AddOk": {1: ("instantiated_path", "s"), 2: ("param_errs", "PErr*"), 3: ("unique_keys", "m")},
    "Delete": {1: ("allow_partial", "v"), 2: ("obj_paths", "s*")}, "DelR": {1: ("deleted_obj_results", "DelRO*")},
    "DelRO": {1: ("requested_path", "s"), 2: ("oper_status", "DelSt")}, "DelSt": {1: ("oper_failure", "Fail"), 2: ("oper_success", "DelOk")}, "DelOk": {1: ("affected_paths", "s*")},
    "Operate": {1: ("command", "s"), 2: ("command_key", "s"), 3: ("send_resp", "v"), 4: ("input_args", "m")}, "OpR": {1: ("operation_results", "OpRO*")},
    "OpRO": {1: ("executed_command", "s"), 2: ("req_obj_path", "s"), 3: ("req_output_args", "OpOut"), 4: ("cmd_failure", "Fail")}, "OpOut": {1: ("output_args", "m")},
    "Notify": {1: ("subscription_id", "s"), 2: ("send_resp", "v"), 3: ("event", "Event")},
    "Event": {1: ("obj_path", "s"), 2: ("event_name", "s"), 3: ("params", "m")}, "NotR": {1: ("subscription_id", "s")},
    "Register": {1: ("allow_partial", "v"), 2: ("reg_paths", "RegP*")}, "RegP": {1: ("path", "s")},
    "RegR": {1: ("registered_path_results", "RegRO*")}, "RegRO": {1: ("requested_path", "s"), 2: ("oper_status", "RegSt")},
    "RegSt": {1: ("oper_failure", "Fail"), 2: ("oper_success", "RegOk")}, "RegOk": {1: ("registered_path", "s")},
}
TYPES = {usp.BOOL: 2, usp.DEC: 4, usp.STR: 8, usp.INT: 9, usp.LONG: 10}


# ---------------------------------------------------------------------- protobuf, the part of it that is used
def _varint(n: int) -> bytes:
    out = bytearray()
    while n > 127:
        out.append(n & 127 | 128)
        n >>= 7
    out.append(n)
    return bytes(out)


def _read_varint(b: bytes, i: int) -> tuple[int, int]:
    n = shift = 0
    while True:
        if i >= len(b) or shift > 63:
            raise ValueError("cut or broken number")
        n |= (b[i] & 127) << shift
        i += 1
        if not b[i - 1] & 128:
            return n, i
        shift += 7


def enc(msg: str, v: dict) -> bytes:
    out = bytearray()
    for num, (name, kind) in S[msg].items():
        if name not in v:
            continue
        many = kind.endswith("*")
        k = kind.rstrip("*")
        for x in v[name] if many else [v[name]]:
            if k == "v":
                if x or many:
                    out += _varint(num << 3) + _varint(int(x))
            elif k == "x":
                if x:
                    out += _varint(num << 3 | 5) + struct.pack("<I", x)
            elif k == "m":
                for a, b in x.items():
                    e = b"".join(_varint(n << 3 | 2) + _varint(len(t)) + t for n, t in ((1, a.encode()), (2, str(b).encode())))
                    out += _varint(num << 3 | 2) + _varint(len(e)) + e
            else:
                d = x.encode() if k == "s" else bytes(x) if k == "y" else enc(k, x)
                if d or many or k not in "sy":
                    out += _varint(num << 3 | 2) + _varint(len(d)) + d
    return bytes(out)


def dec(msg: str, b: bytes) -> dict:
    out: dict = {}
    i = 0
    while i < len(b):
        tag, i = _read_varint(b, i)
        num, wire = tag >> 3, tag & 7
        if wire == 0:
            x, i = _read_varint(b, i)
        elif wire in (1, 5):
            n = 8 if wire == 1 else 4
            if i + n > len(b):
                raise ValueError("cut message")
            x, i = int.from_bytes(b[i:i + n], "little"), i + n
        elif wire == 2:
            n, i = _read_varint(b, i)
            if i + n > len(b):
                raise ValueError("cut message")
            x, i = b[i:i + n], i + n
        else:
            raise ValueError("unknown wire type")
        name, kind = S[msg].get(num, (None, ""))
        if name is None:
            continue                                     # a newer version's field
        many, k = kind.endswith("*"), kind.rstrip("*")
        if (k in ("v", "x")) != (wire != 2):
            raise ValueError(f"{name}: wrong type")
        if k == "s":
            x = x.decode("utf-8", "replace")
        elif k == "m":
            e = dec("KV", x)
            out.setdefault(name, {})[e.get("k", "")] = e.get("v", "")
            continue
        elif k not in "vxy":
            x = dec(k, x)
        if many:
            out.setdefault(name, []).append(x)
        else:
            out[name] = x
    return out


S["KV"] = {1: ("k", "s"), 2: ("v", "s")}


# ---------------------------------------------------------------------- the service
class Service:
    def __init__(self, model: usp.Model, path: str, endpoint: str = "proto::intentqos", emit=lambda *a: None, retry_s: float = 10.0):
        self.model, self.path, self.me, self.emit, self.retry = model, path, endpoint, emit, retry_s
        self.sock: socket.socket | None = None
        self.agent = ""                              # the agent's endpoint id
        self.state, self.why = "off", ""             # off | waiting | registered | refused
        self.subs: dict[int, dict] = {}              # what the agent wants to hear about
        self.n = 0
        self.running = False
        self.lock = threading.Lock()

    def start(self) -> None:
        self.running = True
        threading.Thread(target=self._loop, name="usp", daemon=True).start()

    def stop(self) -> None:
        self.running = False
        self._close()

    def _close(self) -> None:
        s, self.sock = self.sock, None
        if s is not None:
            try:
                s.close()
            except OSError:
                pass

    def info(self) -> dict:
        return {"state": self.state, "agent": self.agent, "why": self.why, "path": usp.B, "subscriptions": len(self.subs)}

    def _loop(self) -> None:
        while self.running:
            self.state = "waiting"
            try:
                if os.path.exists(self.path):
                    self._session()
            except (OSError, ValueError, EOFError) as e:
                self.why = f"{type(e).__name__}: {e}"
                if self.state == "registered" and self.running:
                    self.emit("usp", f"lost the USP agent ({self.why}); trying again", "warn")
            finally:
                self._close()
                self.subs.clear()
            time.sleep(self.retry)

    def _session(self) -> None:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(30.0)
        s.connect(self.path)
        self.sock = s
        self._frame(HANDSHAKE, self.me.encode())
        while self.running and self.sock is s:
            try:
                tlvs = self._read()
            except socket.timeout:
                continue
            for typ, val in tlvs:
                if typ == HANDSHAKE:
                    self.agent = val.decode("utf-8", "replace")[:256]
                    self._send("request", REGISTER, {"register": {"allow_partial": False, "reg_paths": [{"path": usp.B}]}})
                elif typ == ERROR:
                    raise ValueError(val.decode("utf-8", "replace")[:200])
                elif typ == RECORD:
                    self._record(val)

    # ------------------------------------------------------------------ frames
    def _exactly(self, n: int) -> bytes:
        b = bytearray()
        while len(b) < n:
            s = self.sock
            if s is None:
                raise EOFError("closed")
            try:
                x = s.recv(n - len(b))
            except socket.timeout:
                if not b:
                    raise
                continue
            if not x:
                raise EOFError("the agent closed the connection")
            b += x
        return bytes(b)

    def _read(self) -> list[tuple[int, bytes]]:
        if self._exactly(4) != b"_USP":
            raise ValueError("not a USP frame")
        n = struct.unpack("!I", self._exactly(4))[0]
        if not 5 <= n <= MAX_FRAME:
            raise ValueError("frame of a wrong size")
        body, out, i = self._exactly(n), [], 0
        while i + 5 <= n:
            t, ln = struct.unpack_from("!BI", body, i)
            if i + 5 + ln > n:
                raise ValueError("cut frame")
            out.append((t, body[i + 5:i + 5 + ln]))
            i += 5 + ln
        return out

    def _frame(self, typ: int, val: bytes) -> None:
        with self.lock:
            s = self.sock
            if s is None:
                raise OSError("not connected")
            s.sendall(b"_USP" + struct.pack("!IBI", 5 + len(val), typ, len(val)) + val)

    def _send(self, kind: str, typ: int, body: dict, mid: str | None = None) -> None:
        if mid is None:
            self.n += 1
            mid = f"iq-{self.n}"
        m = enc("Msg", {"header": {"msg_id": mid, "msg_type": typ}, "body": {kind: body}})
        self._frame(RECORD, enc("Record", {"version": "1.3", "to_id": self.agent, "from_id": self.me, "no_session_context": {"payload": m}}))

    # ------------------------------------------------------------------ messages
    def _record(self, b: bytes) -> None:
        r = dec("Record", b)
        if "no_session_context" in r:
            data = r["no_session_context"].get("payload", b"")
        elif "session_context" in r:
            data = b"".join(r["session_context"].get("payload", []))
        else:
            return                                              # a connect or disconnect record
        m = dec("Msg", data)
        h, body = m.get("header", {}), m.get("body", {})
        mid, typ = h.get("msg_id", ""), h.get("msg_type", 0)
        if "response" in body:
            self._answered(body["response"])
        elif "error" in body:
            self.why = body["error"].get("err_msg", "")
            self.emit("usp", f"the USP agent answered with an error: {self.why}", "warn")
        elif "request" in body:
            try:
                kind, resp = self.answer(typ, body["request"])
            except usp.Fault as f:
                return self._send("error", 0, {"err_code": f.code, "err_msg": f.text}, mid)
            except Exception as e:  # noqa: BLE001 -- the agent gets an answer whatever happens
                self.emit("usp", f"could not answer the USP agent ({type(e).__name__}: {e})", "error")
                return self._send("error", 0, {"err_code": 7003, "err_msg": "internal error"}, mid)
            if kind:
                self._send("response", typ + 1 if typ != NOTIFY else NOTIFY_RESP, {kind: resp}, mid)
        return None

    def _answered(self, r: dict) -> None:
        for x in r.get("register_resp", {}).get("registered_path_results", []):
            st = x.get("oper_status", {})
            if "oper_success" in st:
                self.state, self.why = "registered", ""
                self.emit("usp", f"registered with the gateway's USP agent ({self.agent}) as {usp.B}", "info")
            else:
                self.state, self.why = "refused", st.get("oper_failure", {}).get("err_msg", "")
                self.emit("usp", f"the USP agent refused the registration: {self.why}", "warn")

    def answer(self, typ: int, q: dict) -> tuple[str, dict]:
        m = self.model
        if typ == GET:
            out = []
            for p in q.get("get", {}).get("param_paths", []):
                try:
                    if p.startswith(SUBS):
                        out.append({"requested_path": p, "resolved_path_results": [{"resolved_path": f"{SUBS}{i}.", "result_params": s} for i, s in self.subs.items()]})
                    else:
                        out.append({"requested_path": p, "resolved_path_results": [{"resolved_path": o, "result_params": v} for o, v in m.get(p)]})
                except usp.Fault as f:
                    out.append({"requested_path": p, "err_code": f.code, "err_msg": f.text})
            return "get_resp", {"req_path_results": out}
        if typ == SUPPORTED_DM:
            return "get_supported_dm_resp", {"req_obj_results": [self._supported(p, q["get_supported_dm"]) for p in q.get("get_supported_dm", {}).get("obj_paths", [])]}
        if typ == INSTANCES:
            out = []
            for p in q.get("get_instances", {}).get("obj_paths", []):
                try:
                    ins = [(f"{SUBS}{i}.", {"ID": s.get("ID", "")}) for i, s in self.subs.items()] if p.startswith(SUBS) else m.instances(p)
                    out.append({"requested_path": p, "curr_insts": [{"instantiated_obj_path": o, "unique_keys": k} for o, k in ins]})
                except usp.Fault as f:
                    out.append({"requested_path": p, "err_code": f.code, "err_msg": f.text})
            return "get_instances_resp", {"req_path_results": out}
        if typ == SET:
            return "set_resp", {"updated_obj_results": [self._set(o) for o in q.get("set", {}).get("update_objs", [])]}
        if typ == OPERATE:
            o = q.get("operate", {})
            try:
                r = {"req_output_args": {"output_args": m.operate(o.get("command", ""), o.get("input_args", {}))}}
            except usp.Fault as f:
                r = {"cmd_failure": {"err_code": f.code, "err_msg": f.text}}
            return ("operate_resp", {"operation_results": [{"executed_command": o.get("command", ""), **r}]}) if o.get("send_resp", 0) else ("", {})
        if typ == ADD:
            return "add_resp", {"created_obj_results": [self._subscribe(o) for o in q.get("add", {}).get("create_objs", [])]}
        if typ == DELETE:
            return "delete_resp", {"deleted_obj_results": [self._unsubscribe(p) for p in q.get("delete", {}).get("obj_paths", [])]}
        if typ == PROTOCOL:
            return "get_supported_protocol_resp", {"agent_supported_protocol_versions": "1.3,1.4"}
        raise usp.Fault(7001, f"message type {typ} is not understood here")

    @staticmethod
    def _supported(p: str, q: dict) -> dict:
        objs = [(o, d) for o, d in usp.OBJECTS.items() if o.startswith(p) or p.startswith(o)]
        if not objs:
            return {"req_obj_path": p, "err_code": 7026, "err_msg": "not in the data model"}
        out = []
        for o, d in objs:
            x: dict = {"supported_obj_path": o, "access": 0, "is_multi_instance": int("{i}" in o)}
            if q.get("return_params"):
                x["supported_params"] = [{"param_name": k, "access": int(t[1] == usp.W), "value_type": TYPES[t[0]], "value_change": 1} for k, t in d["params"].items()]
            if q.get("return_commands"):
                x["supported_commands"] = [{"command_name": k, "input_arg_names": list(a), "output_arg_names": list(b), "command_type": 1} for k, (a, b) in d.get("commands", {}).items()]
            if q.get("return_events"):
                x["supported_events"] = [{"event_name": k, "arg_names": list(a)} for k, a in d.get("events", {}).items()]
            if q.get("return_unique_key_sets") and "keys" in d:
                x["unique_key_sets"] = [{"key_names": list(d["keys"])}]
            out.append(x)
        return {"req_obj_path": p, "data_model_inst_uri": "urn:intentqos:adaptiveqos-1", "supported_objs": out}

    def _set(self, o: dict) -> dict:
        path, bad, good = o.get("obj_path", ""), [], {}
        for s in o.get("param_settings", []):
            try:
                self.model.set(path, s.get("param", ""), s.get("value", ""))
                good[s["param"]] = s.get("value", "")
            except usp.Fault as f:
                bad.append(({"param": s.get("param", ""), "err_code": f.code, "err_msg": f.text}, s.get("required", 0)))
        errs = [e for e, _ in bad]
        if any(req for _, req in bad) or (bad and not good):
            return {"requested_path": path, "oper_status": {"oper_failure": {"err_code": errs[0]["err_code"], "err_msg": errs[0]["err_msg"],
                                                                             "updated_inst_failures": [{"affected_path": path, "param_errs": errs}]}}}
        return {"requested_path": path, "oper_status": {"oper_success": {"updated_inst_results": [{"affected_path": path, "param_errs": errs, "updated_params": good}]}}}

    def _subscribe(self, o: dict) -> dict:
        path = o.get("obj_path", "")
        if path != SUBS or len(self.subs) >= 64:
            return {"requested_path": path, "oper_status": {"oper_failure": {"err_code": 7019, "err_msg": "nothing can be added here"}}}
        i = max(self.subs, default=0) + 1
        self.subs[i] = {s.get("param", ""): s.get("value", "") for s in o.get("param_settings", [])}
        return {"requested_path": path, "oper_status": {"oper_success": {"instantiated_path": f"{SUBS}{i}.", "unique_keys": {"ID": self.subs[i].get("ID", "")}}}}

    def _unsubscribe(self, p: str) -> dict:
        i = p[len(SUBS):].rstrip(".")
        if p.startswith(SUBS) and i.isdigit() and self.subs.pop(int(i), None) is not None:
            return {"requested_path": p, "oper_status": {"oper_success": {"affected_paths": [p]}}}
        return {"requested_path": p, "oper_status": {"oper_failure": {"err_code": 7016, "err_msg": "no such instance"}}}

    def event(self, name: str, params: dict) -> None:
        """Tell the agent that something happened (e.g. "Repair!"), for every subscription that wants to know."""
        for s in list(self.subs.values()):
            refs = [x.strip() for x in s.get("ReferenceList", "").split(",")]
            if s.get("NotifType") == "Event" and s.get("Enable", "true") == "true" and any(usp.B + name == r or (r.endswith(".") and (usp.B + name).startswith(r)) for r in refs):
                try:
                    self._send("request", NOTIFY, {"notify": {"subscription_id": s.get("ID", ""), "send_resp": 0,
                                                              "event": {"obj_path": usp.B, "event_name": name, "params": {k: usp.text(v) for k, v in params.items()}}}})
                except OSError:
                    return
