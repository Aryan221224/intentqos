"""Security tests: the SRP pairing exchange, sign-in lockouts, scoped test keys, signed router requests.

    python3 -m unittest tests.test_security -v
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def _h(s: str) -> int:
    return int(s.replace(" ", ""), 16)


# RFC 5054, Appendix B (SHA-1, 1024-bit group): the published test vector of SRP-6a
RFC = {
    "N": _h("EEAF0AB9 ADB38DD6 9C33F80A FA8FC5E8 60726187 75FF3C0B 9EA2314C 9C256576 D674DF74 96EA81D3 383B4813 D692C6E0"
            "E0D5D8E2 50B98BE4 8E495C1D 6089DAD1 5DC7D7B4 6154D6B6 CE8EF4AD 69B15D49 82559B29 7BCF1885 C529F566 660E57EC"
            "68EDBC3C 05726CC0 2FD4CBF4 976EAA9A FD5138FE 8376435B 9FC61D2F C0EB06E3"),
    "g": 2, "I": "alice", "P": "password123", "s": bytes.fromhex("BEB25379D1A8581EB5A727673A2441EE"),
    "k": _h("7556AA04 5AEF2CDD 07ABAF0F 665C3E81 8913186F"),
    "x": _h("94B7555A ABE9127C C58CCF49 93DB6CF8 4D16C124"),
    "a": _h("60975527 035CF2AD 1989806F 0407210B C81EDC04 E2762A56 AFD529DD DA2D4393"),
    "b": _h("E487CB59 D31AC550 471E81F0 0F6928E0 1DDA08E9 74A004F4 9E61F5D1 05284D20"),
    "A": _h("61D5E490 F6F1B795 47B0704C 436F523D D0E560F0 C64115BB 72557EC4 4352E890 3211C046 92272D8B 2D1A5358 A2CF1B6E"
            "0BFCF99F 921530EC 8E393561 79EAE45E 42BA92AE ACED8251 71E1E8B9 AF6D9C03 E1327F44 BE087EF0 6530E69F 66615261"
            "EEF54073 CA11CF58 58F0EDFD FE15EFEA B349EF5D 76988A36 72FAC47B 0769447B"),
    "B": _h("BD0C6151 2C692C0C B6D041FA 01BB152D 4916A1E7 7AF46AE1 05393011 BAF38964 DC46A067 0DD125B9 5A981652 236F99D9"
            "B681CBF8 7837EC99 6C6DA044 53728610 D0C6DDB5 8B318885 D7D82C7F 8DEB75CE 7BD4FBAA 37089E6F 9C6059F3 88838E7A"
            "00030B33 1EB76840 910440B1 B27AAEAE EB4012B7 D7665238 A8E3FB00 4B117B58"),
    "u": _h("CE38B959 3487DA98 554ED47D 70A7AE5F 462EF019"),
    "S": _h("B0DC82BA BCF30674 AE450C02 87745E79 90A3381F 63B387AA F271A10D 233861E3 59B48220 F7C4693C 9AE12B0A 6F67809F"
            "0876E2D0 13800D6C 41BB59B6 D5979B5C 00A172B4 A2A5903A 0BDCAF8A 709585EB 2AFAFA8F 3499B200 210DCC1F 10EB3394"
            "3CD67FC8 8A2F39A4 BE5BEC4E C0A3212D C346D7E4 74B29EDE 8A469FFE CA686E5A"),
}


class Srp(unittest.TestCase):
    def test_rfc5054_vector(self):
        from intentqos import srp
        G = srp.Group(RFC["N"], RFC["g"], hashlib.sha1)
        self.assertEqual(G.k, RFC["k"])
        x = G.x(RFC["s"], RFC["I"], RFC["P"])
        self.assertEqual(x, RFC["x"])
        v = pow(G.g, x, G.N)
        self.assertEqual(pow(G.g, RFC["a"], G.N), RFC["A"])
        self.assertEqual((G.k * v + pow(G.g, RFC["b"], G.N)) % G.N, RFC["B"])
        self.assertEqual(G.u(RFC["A"], RFC["B"]), RFC["u"])
        self.assertEqual(G.client_secret(RFC["B"], RFC["a"], x, RFC["u"]), RFC["S"])
        self.assertEqual(G.server_secret(RFC["A"], RFC["b"], v, RFC["u"]), RFC["S"])

    def test_group_is_the_rfc3526_safe_prime(self):
        from intentqos import srp

        def probably_prime(n):
            d, r = n - 1, 0
            while d % 2 == 0:
                d //= 2
                r += 1
            for a in (2, 3, 5, 7, 11, 13):
                y = pow(a, d, n)
                if y in (1, n - 1):
                    continue
                for _ in range(r - 1):
                    y = y * y % n
                    if y == n - 1:
                        break
                else:
                    return False
            return True
        N = srp.PAIRING.N
        self.assertEqual(N.bit_length(), 3072)
        self.assertTrue(probably_prime(N) and probably_prime((N - 1) // 2))

    def test_right_pin_agrees_and_wrong_pin_does_not(self):
        from intentqos import srp
        fp = b"\x11" * 32
        s = srp.Server("482913")
        c = srp.Client("482913")
        s.begin(c.A)
        c.answer(s.salt, s.B)
        m1 = c.proof(fp)
        self.assertTrue(s.check(m1, fp))
        self.assertTrue(c.check(s.proof(m1)))
        self.assertEqual(c.K, s.K)
        s2, c2 = srp.Server("482913"), srp.Client("482914")
        s2.begin(c2.A)
        c2.answer(s2.salt, s2.B)
        self.assertFalse(s2.check(c2.proof(fp), fp))

    def test_a_relay_with_its_own_certificate_is_refused(self):
        """A fake console between the two relays every message, but the client saw the fake's certificate."""
        from intentqos import srp
        s, c = srp.Server("482913"), srp.Client("482913")
        s.begin(c.A)
        c.answer(s.salt, s.B)
        self.assertFalse(s.check(c.proof(b"\x66" * 32), b"\x11" * 32))

    def test_degenerate_public_values_are_refused(self):
        from intentqos import srp
        for bad in (0, srp.PAIRING.N, 2 * srp.PAIRING.N):
            with self.assertRaises(ValueError):
                srp.Server("482913").begin(bad)
            with self.assertRaises(ValueError):
                srp.Client("482913").answer(b"x" * 16, bad)


class ApiAuth(unittest.TestCase):
    """The router's API: the key signs requests, it is never sent."""

    KEY = "ABCD-EFGH-JKMN-PQRS"

    def setUp(self):
        from intentqos import apiauth
        self.t = 1_000_000.0
        self.auth = apiauth.Auth(self.KEY, clock=lambda: self.t)
        self.A = apiauth

    def hdr(self, key, method, path, body=b"", t=None):
        return self.A.header(key, method, path, body, now=self.t if t is None else t)

    def test_a_signed_request_is_accepted_once(self):
        h = self.hdr(self.KEY, "GET", "/api/state")
        self.assertNotIn(self.KEY, h)
        self.assertEqual(self.auth.verify(h, "GET", "/api/state", b"").scope, "key")
        self.assertEqual(self.auth.verify(h, "GET", "/api/state", b"").reason, "replayed request")

    def test_changing_anything_breaks_the_signature(self):
        h = self.hdr(self.KEY, "POST", "/api/bypass", b'{"on":true}')
        self.assertIsNone(self.auth.verify(h, "POST", "/api/bypass", b'{"on":false}').scope)
        self.assertIsNone(self.auth.verify(h, "POST", "/api/safe", b'{"on":true}').scope)
        self.assertIsNone(self.auth.verify(h, "GET", "/api/bypass", b'{"on":true}').scope)

    def test_a_wrong_clock_is_told_apart_from_a_wrong_key(self):
        v = self.auth.verify(self.hdr(self.KEY, "GET", "/api/state", t=self.t - 900), "GET", "/api/state", b"")
        self.assertEqual((v.scope, v.reason), (None, "clock"))
        v = self.auth.verify(self.hdr("AAAA-BBBB-CCCC-DDDD", "GET", "/api/state", t=self.t - 900), "GET", "/api/state", b"")
        self.assertEqual(v.reason, "bad signature")       # the clock hint is only for someone who has the key

    def test_a_test_key_does_the_tests_and_nothing_else(self):
        k = self.A.scoped_key(self.KEY, "test", self.t + 3600)
        self.assertNotIn(self.KEY, k)
        ok = lambda m, p: self.auth.verify(self.hdr(k, m, p), m, p, b"").scope      # noqa: E731
        self.assertEqual(ok("GET", "/api/state"), "test")
        self.assertEqual(ok("POST", "/api/bypass"), "test")
        self.assertEqual(ok("POST", "/api/failover-drill"), "test")
        for m, p in (("POST", "/api/devices/192.168.1.5/pause"), ("POST", "/api/config"), ("POST", "/api/safe"),
                     ("GET", "/api/usage"), ("POST", "/api/model/load"), ("DELETE", "/api/intents/x"), ("GET", "/api/config")):
            v = self.auth.verify(self.hdr(k, m, p), m, p, b"")
            self.assertEqual((v.scope, v.reason), (None, "this key is for tests only"), p)

    def test_a_test_key_expires_and_cannot_be_extended(self):
        k = self.A.scoped_key(self.KEY, "test", self.t + 60)
        self.t += 61
        self.assertEqual(self.auth.verify(self.hdr(k, "GET", "/api/state"), "GET", "/api/state", b"").reason, "this key has expired")
        v, scope, exp, sec = k.split(".")
        forged = ".".join((v, scope, str(int(exp) + 9999), sec))
        self.assertEqual(self.auth.verify(self.hdr(forged, "GET", "/api/state"), "GET", "/api/state", b"").reason, "bad signature")

    def test_browser_sign_in_proves_the_key_without_sending_it(self):
        n = self.auth.challenge()
        r = self.auth.login(n, self.A.login_proof(self.KEY.lower(), n), "10.0.0.5")       # typed in lower case
        self.assertTrue(r["ok"])
        sk = self.A.session_key(self.KEY, n, r["sid"])
        h = self.hdr(sk, "POST", "/api/bypass", b"{}")
        self.assertEqual(self.auth.verify(h, "POST", "/api/bypass", b"{}").scope, "key")
        self.assertFalse(self.auth.login(n, self.A.login_proof(self.KEY, n), "10.0.0.5")["ok"], "a challenge works once")
        self.auth.logout(sk.split(".")[1])
        self.assertIsNone(self.auth.verify(self.hdr(sk, "GET", "/api/state"), "GET", "/api/state", b"").scope)

    def test_wrong_keys_are_locked_out_per_address(self):
        for _ in range(8):
            n = self.auth.challenge()
            self.assertFalse(self.auth.login(n, "00" * 32, "10.0.0.66")["ok"])
        n = self.auth.challenge()
        r = self.auth.login(n, self.A.login_proof(self.KEY, n), "10.0.0.66")
        self.assertFalse(r["ok"])
        self.assertIn("too many", r["error"])
        n = self.auth.challenge()
        self.assertTrue(self.auth.login(n, self.A.login_proof(self.KEY, n), "10.0.0.5")["ok"], "others are not affected")

    def test_old_sessions_and_challenges_are_thrown_away(self):
        for _ in range(500):
            self.auth.challenge()
        self.assertLessEqual(len(self.auth.challenges), 200)
        n = self.auth.challenge()
        sid = self.auth.login(n, self.A.login_proof(self.KEY, n), "10.0.0.5")["sid"]
        self.assertIn(sid, self.auth.sessions)
        self.t += 13 * 3600
        self.auth.challenge()
        self.assertNotIn(sid, self.auth.sessions)


class ControllerCase(unittest.TestCase):
    """A real controller on a real socket, with the kit switched on."""

    demo_otp = True

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        os.makedirs(os.path.join(self.d, "pki"))
        with open(os.path.join(self.d, "pki", "ca.pem"), "w") as f:
            f.write("-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----\n")
        from http.server import ThreadingHTTPServer
        from controller import server as SV
        from controller.core import Controller
        from controller.kit import Kit
        cfg = dict(SV.DEFAULTS, data_dir=self.d, listen="127.0.0.1:8443", ui_listen="127.0.0.1:8088", demo_otp=self.demo_otp,
                   kit={"enabled": True, "pin": "482913"})
        self.ctl = Controller(cfg)
        db = self.ctl.db
        db.x("INSERT INTO plans (code, name, down_mbit, up_mbit, boost_minutes, price_inr) VALUES ('HOME-100','Home 100',100,20,480,699)")
        db.x("INSERT INTO profiles (name, version, settings, description, created_by, created) VALUES ('default',1,'{}','','t',0)")
        db.x("INSERT INTO subscribers (account, name, phone, plan_id, created) VALUES ('SN-100001','Asha Verma','9800000001',1,0)")
        self.kit = self.ctl.kit = Kit(self.ctl, cfg)
        self.kit.cert_fp = b"\x11" * 32
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), SV.make_handler(self.ctl))
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.shutdown)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.sv = SV
        SV.APP_LOCKOUT.fails.clear()

    def call(self, path, method="GET", body=None, headers=None):
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request(self.url + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with op.open(req, timeout=10) as r:
                return r.status, json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"null")


class SignInCode(ControllerCase):
    PHONE = "9800000001"

    def ask(self):
        self.ctl.db.x("UPDATE otp SET sent=0 WHERE phone=?", (self.PHONE,))        # skip the 30 s wait between codes
        return self.call("/v1/app/otp", "POST", {"phone": self.PHONE})

    def test_asking_for_a_new_code_does_not_give_new_guesses(self):
        guesses = 0
        for _round in range(6):
            code, r = self.ask()
            if code == 429:
                break
            for _ in range(5):
                c, _r = self.call("/v1/app/login", "POST", {"phone": self.PHONE, "code": "000000" if r["demo_code"] != "000000" else "111111"})
                if c == 429:
                    break
                guesses += 1
        self.assertLessEqual(guesses, 5, "a new code must not reset the count of wrong guesses")
        self.assertEqual(self.ask()[0], 429)

    def test_the_right_code_still_signs_in(self):
        _c, r = self.ask()
        self.assertEqual(self.call("/v1/app/login", "POST", {"phone": self.PHONE, "code": "999999" if r["demo_code"] != "999999" else "1"})[0], 401)
        self.assertEqual(self.call("/v1/app/login", "POST", {"phone": self.PHONE, "code": r["demo_code"]})[0], 200)

    def test_at_most_five_codes_an_hour(self):
        codes = [self.ask()[0] for _ in range(7)]
        self.assertEqual(codes, [200] * 5 + [429] * 2)

    def test_unknown_numbers_look_the_same_as_known_ones(self):
        code, r = self.call("/v1/app/otp", "POST", {"phone": "9811111111"})
        self.assertEqual(code, 200)
        self.assertEqual(set(r) - {"demo_code"}, set(self.ask()[1]) - {"demo_code"})


class Pairing(ControllerCase):
    """Kit pairing: the PIN and the router key are never sent; test programs get a limited, expiring key."""

    def exchange(self, payload, pin="482913", fp=b"\x11" * 32):
        from intentqos import srp
        c = srp.Client(pin)
        st, r = self.call("/v1/kit/pair/start", "POST", {"A": f"{c.A:x}"})
        if st != 200:
            return st, r
        c.answer(bytes.fromhex(r["salt"]), int(r["B"], 16))
        st, f = self.call("/v1/kit/pair/finish", "POST", {"sid": r["sid"], "m1": c.proof(fp).hex()})
        if st != 200:
            return st, f
        self.assertTrue(c.check(bytes.fromhex(f["m2"])), "the console proves that it knows the PIN too")
        body = json.dumps(payload)
        st, out = self.call("/v1/kit/pair", "POST", {"sid": r["sid"], "payload": body, "mac": srp.message_mac(c.K, "pair", body.encode())})
        if st != 200:
            return st, out
        self.assertEqual(out["mac"], srp.message_mac(c.K, "paired", out["payload"].encode()), "the answer is authenticated")
        return st, json.loads(out["payload"])

    ROUTER = {"role": "router", "serial": "IQ-AABBCCDDEEFF", "lan_ip": "192.168.8.1", "router_key": "ABCD-EFGH-JKMN-PQRS",
              "down_mbit": 100, "up_mbit": 100}

    def test_router_then_testkit(self):
        st, r = self.exchange(self.ROUTER)
        self.assertEqual(st, 200, r)
        self.assertTrue(r["claim_code"].startswith("KIT-"))
        st, t = self.exchange({"role": "testkit", "name": "Test laptop"})
        self.assertEqual(st, 200, t)
        k = t["routers"][0]["key"]
        self.assertNotIn("ABCD-EFGH-JKMN-PQRS", json.dumps(t), "the router key itself is not handed out")
        self.assertTrue(k.startswith("iqk1.test."))
        self.assertLess(int(k.split(".")[2]), time.time() + 8 * 86400)

    def test_test_key_can_be_renewed_with_the_token(self):
        self.exchange(self.ROUTER)
        _st, t = self.exchange({"role": "testkit", "name": "Test laptop"})
        st, r = self.call("/v1/kit/routers", headers={"Authorization": "Bearer " + t["token"]})
        self.assertEqual(st, 200)
        self.assertTrue(r[0]["key"].startswith("iqk1.test."))
        self.assertEqual(self.call("/v1/kit/routers")[0], 401)

    def test_the_old_way_with_a_bare_pin_is_gone(self):
        st, r = self.call("/v1/kit/pair", "POST", {"pin": "482913", "role": "testkit"})
        self.assertNotEqual(st, 200)
        self.assertNotIn("routers", r)

    def test_wrong_pin_and_relay_are_refused(self):
        self.assertEqual(self.exchange({"role": "testkit"}, pin="111111")[0], 401)
        self.assertEqual(self.exchange({"role": "testkit"}, fp=b"\x66" * 32)[0], 401)

    def test_payload_without_the_session_key_is_refused(self):
        from intentqos import srp
        c = srp.Client("482913")
        _st, r = self.call("/v1/kit/pair/start", "POST", {"A": f"{c.A:x}"})
        st, _ = self.call("/v1/kit/pair", "POST", {"sid": r["sid"], "payload": '{"role":"testkit"}', "mac": "00" * 32})
        self.assertEqual(st, 401)

    def test_one_attacker_does_not_lock_everyone_out(self):
        for _ in range(5):
            self.kit.wrong_pin("192.168.8.66")
        with self.assertRaises(PermissionError):
            self.kit.may_pair("192.168.8.66")
        self.kit.may_pair("192.168.8.20")                      # another laptop still pairs

    def test_many_addresses_guessing_locks_pairing_until_the_person_allows_it(self):
        for i in range(20):
            self.kit.wrong_pin(f"192.168.8.{100 + i}")
        with self.assertRaises(PermissionError) as e:
            self.kit.may_pair("192.168.8.20")
        self.assertIn("Allow pairing", str(e.exception))
        self.kit.allow_pairing()
        self.kit.may_pair("192.168.8.20")


class ForeignPages(ControllerCase):
    """A web page from the internet, open in a browser on the console computer, must not read or drive the kit page."""

    def test_the_console_computer_itself_sees_the_pin(self):
        st, r = self.call("/v1/kit/status")
        self.assertEqual((st, r["pin"]), (200, "482913"))

    def test_a_page_that_points_its_own_name_at_this_computer_sees_nothing(self):   # DNS rebinding
        st, r = self.call("/v1/kit/status", headers={"Host": "evil.example:8088"})
        self.assertNotEqual(st, 200)
        self.assertNotIn("482913", json.dumps(r))

    def test_cross_site_requests_are_refused(self):
        for path, method in (("/v1/kit/status", "GET"), ("/v1/kit/allow-pairing", "POST")):
            st, _ = self.call(path, method, {} if method == "POST" else None, {"Sec-Fetch-Site": "cross-site"})
            self.assertNotEqual(st, 200, path)
        self.assertEqual(self.call("/v1/kit/status", headers={"Sec-Fetch-Site": "same-origin"})[0], 200)

    def test_a_link_to_the_kit_page_still_opens_it(self):
        op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with op.open(urllib.request.Request(self.url + "/kit/", headers={"Sec-Fetch-Site": "same-site"}), timeout=10) as r:
            self.assertEqual(r.status, 200)
            self.assertNotIn(b"482913", r.read())

    def test_a_plain_form_post_is_refused(self):
        st, _ = self.call("/v1/kit/allow-pairing", "POST", {}, {"Content-Type": "text/plain"})
        self.assertEqual(st, 415)


if __name__ == "__main__":
    unittest.main()
