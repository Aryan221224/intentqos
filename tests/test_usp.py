"""The standards link: IntentQoS as a USP service (TR-369) that any USP agent can take in (usp.py, uspsvc.py)."""
import os
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine_harness import Home  # noqa: E402

from intentqos import usp, uspsvc  # noqa: E402

B = usp.B
LAP = "192.168.50.10"


class Wire(unittest.TestCase):
    def test_what_goes_in_comes_out(self):
        m = {"header": {"msg_id": "7", "msg_type": 2}, "body": {"response": {"get_resp": {"req_path_results": [
            {"requested_path": B, "resolved_path_results": [{"resolved_path": B, "result_params": {"Enable": "true", "Version": "2.0"}}]},
            {"requested_path": "Device.X.", "err_code": 7026, "err_msg": "no such path"}]}}}}
        self.assertEqual(uspsvc.dec("Msg", uspsvc.enc("Msg", m)), m)

    def test_bytes_as_the_reference_tools_write_them(self):
        """`protoc --encode` of Msg{header{msg_id:"1" msg_type:GET} body{request{get{param_paths:"Device." max_depth:2}}}}"""
        want = bytes.fromhex("0a050a0131100112120a100a0e0a074465766963652e1502000000")
        got = uspsvc.enc("Msg", {"header": {"msg_id": "1", "msg_type": 1}, "body": {"request": {"get": {"param_paths": ["Device."], "max_depth": 2}}}})
        self.assertEqual(got, want)

    def test_unknown_fields_and_cut_messages(self):
        self.assertEqual(uspsvc.dec("Header", b"\x0a\x011" + b"\x9a\x06\x03abc" + b"\x10\x01"), {"msg_id": "1", "msg_type": 1})
        for bad in (b"\x0a\xff", b"\x0a\x05ab", b"\xff" * 12):
            with self.assertRaises(ValueError):
                uspsvc.dec("Header", bad)


class Model(unittest.TestCase):
    def setUp(self):
        self.h = Home(usp={"share_apps": True}).__enter__()
        self.h.video_call(LAP)
        self.h.run(12)
        self.m = usp.Model(self.h.eng)

    def tearDown(self):
        self.h.__exit__()

    def test_reading(self):
        r = self.m.get(B + "Link.")
        self.assertEqual(r[0][0], B + "Link.")
        self.assertGreater(int(r[0][1]["DownstreamRate"]), 50000)
        self.assertEqual(self.m.get(B + "App.*.Class")[0], (B + "App.1.", {"Class": "video"}))
        self.assertEqual(self.m.get(B + 'App.[Class=="video"].QoO')[0][0], B + "App.1.")
        self.assertEqual(self.m.get(B + 'App.[Class=="gaming"].QoO'), [])
        self.assertEqual({o for o, _ in self.m.get(B)} >= {B, B + "Link.", B + "App.1.", B + "Health."}, True)
        with self.assertRaises(usp.Fault) as f:
            self.m.get(B + "Nonsense")
        self.assertEqual(f.exception.code, 7026)

    def test_writing_and_commands(self):
        self.m.set(B, "Enable", "false")
        self.assertTrue(self.h.eng.paused)
        self.m.set(B, "Enable", "true")
        self.assertFalse(self.h.eng.paused)
        with self.assertRaises(usp.Fault) as f:
            self.m.set(B, "Version", "9")
        self.assertEqual(f.exception.code, 7013)
        out = self.m.operate(B + "Boost()", {"Target": LAP, "DurationMinutes": "30"})
        self.h.run(1)
        self.assertEqual(self.m.get(B + "Lease.")[0][1]["Target"], LAP)
        self.assertEqual(self.m.operate(B + "EndBoost()", {"LeaseID": out["LeaseID"]}), {"Status": "ended"})
        with self.assertRaises(usp.Fault):
            self.m.operate(B + "EndBoost()", {"LeaseID": "nope"})

    def test_what_people_do_stays_at_home_unless_shared(self):
        self.h.eng.cfg["usp"]["share_apps"] = False
        text = str(self.m.get(B))
        self.assertNotIn(LAP, text)
        self.assertNotIn("App.1.", text)

    def test_the_read_out_for_people(self):
        m = usp.data_model(self.h.eng)
        self.assertEqual(m["values"][B + "App.1.Class"], "video")
        self.assertEqual(m["schema"][B + "Enable"]["access"], "readWrite")

    def test_the_schema_covers_every_value(self):
        objs = usp.OBJECTS
        for path, vals in self.m.get(B):
            schema = usp.generic(path)
            for k in vals:
                self.assertIn(k, objs[schema]["params"], path + k)


class Broker:
    """The other side of the socket: just enough of a USP agent to talk to the service."""

    def __init__(self, path):
        self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.srv.bind(path)
        self.srv.listen(1)
        self.got, self.c = [], None
        threading.Thread(target=self.accept, daemon=True).start()

    def accept(self):
        self.c, _ = self.srv.accept()
        self.c.settimeout(5)

    def read(self):
        def n(k):
            b = b""
            while len(b) < k:
                x = self.c.recv(k - len(b))
                if not x:
                    raise EOFError
                b += x
            return b
        assert n(4) == b"_USP"
        body = n(struct.unpack("!I", n(4))[0])
        out = []
        while body:
            t, ln = struct.unpack("!BI", body[:5])
            out.append((t, body[5:5 + ln]))
            body = body[5 + ln:]
        return out

    def send(self, typ, val):
        tlv = struct.pack("!BI", typ, len(val)) + val
        self.c.sendall(b"_USP" + struct.pack("!I", len(tlv)) + tlv)

    def message(self):
        (t, rec), = self.read()
        assert t == 3
        r = uspsvc.dec("Record", rec)
        return r, uspsvc.dec("Msg", r["no_session_context"]["payload"])

    def ask(self, typ, body, mid="42"):
        m = uspsvc.enc("Msg", {"header": {"msg_id": mid, "msg_type": typ}, "body": {"request": body}})
        self.send(3, uspsvc.enc("Record", {"version": "1.3", "to_id": "proto::intentqos", "from_id": "os::broker", "no_session_context": {"payload": m}}))
        return self.message()[1]


class Service(unittest.TestCase):
    def test_a_whole_conversation(self):
        with Home(usp={"share_apps": True}) as h, tempfile.TemporaryDirectory() as d:
            h.video_call(LAP)
            h.run(12)
            b = Broker(f"{d}/broker")
            s = uspsvc.Service(usp.Model(h.eng), f"{d}/broker", "proto::intentqos", emit=lambda *a: None, retry_s=0.1)
            s.start()
            try:
                time.sleep(0.3)
                self.assertEqual(b.read(), [(1, b"proto::intentqos")])
                b.send(1, b"os::broker")
                r, m = b.message()
                self.assertEqual((r["to_id"], r["from_id"], m["header"]["msg_type"]), ("os::broker", "proto::intentqos", 19))
                self.assertEqual(m["body"]["request"]["register"]["reg_paths"], [{"path": B}])
                m = b.ask(12, {"get_supported_dm": {"obj_paths": [B], "return_params": True, "return_commands": True, "return_events": True}})
                objs = m["body"]["response"]["get_supported_dm_resp"]["req_obj_results"][0]["supported_objs"]
                self.assertIn(B + "App.{i}.", [o["supported_obj_path"] for o in objs])
                self.assertEqual(m["header"], {"msg_id": "42", "msg_type": 13})
                m = b.ask(14, {"get_instances": {"obj_paths": [B + "App."]}})
                self.assertEqual(m["body"]["response"]["get_instances_resp"]["req_path_results"][0]["curr_insts"][0]["instantiated_obj_path"], B + "App.1.")
                m = b.ask(1, {"get": {"param_paths": [B + "Link.DownstreamRate", B + "Nope"]}})
                a, e = m["body"]["response"]["get_resp"]["req_path_results"]
                self.assertEqual(list(a["resolved_path_results"][0]["result_params"]), ["DownstreamRate"])
                self.assertEqual(e["err_code"], 7026)
                m = b.ask(4, {"set": {"update_objs": [{"obj_path": B, "param_settings": [{"param": "Enable", "value": "false", "required": True}]}]}})
                self.assertIn("oper_success", m["body"]["response"]["set_resp"]["updated_obj_results"][0]["oper_status"])
                self.assertTrue(h.eng.paused)
                m = b.ask(6, {"operate": {"command": B + "Boost()", "send_resp": True, "input_args": {"Target": LAP}}})
                self.assertIn("LeaseID", m["body"]["response"]["operate_resp"]["operation_results"][0]["req_output_args"]["output_args"])
                m = b.ask(8, {"add": {"create_objs": [{"obj_path": "Device.LocalAgent.Subscription.", "param_settings": [
                    {"param": "ID", "value": "s1"}, {"param": "NotifType", "value": "Event"}, {"param": "ReferenceList", "value": B + "Repair!"}, {"param": "Enable", "value": "true"}]}]}})
                self.assertIn("oper_success", m["body"]["response"]["add_resp"]["created_obj_results"][0]["oper_status"])
                s.event("Repair!", {"Fault": "shaping", "Action": "put the shaping back"})
                _, m = b.message()
                n = m["body"]["request"]["notify"]
                self.assertEqual((n["subscription_id"], n["event"]["event_name"], n["event"]["params"]["Fault"]), ("s1", "Repair!", "shaping"))
                m = b.ask(99, {})
                self.assertEqual(m["body"]["error"]["err_code"], 7001)
            finally:
                s.stop()


if __name__ == "__main__":
    unittest.main()
