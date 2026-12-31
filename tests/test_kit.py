"""Home-kit tests: the Python 3.9 config reader, the controller's kit mode (pairing, PIN lockout, reports),
the router installer's shell syntax and the router payload. Stdlib only, no root, no network.

    python3 -m unittest tests.test_kit -v
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from intentqos import config as C  # noqa: E402
from intentqos import uciconf as U  # noqa: E402


class MiniToml(unittest.TestCase):
    def test_matches_tomllib_on_shipped_configs(self):
        for f in ("config/testbed.toml", "config/example-router.toml"):
            p = os.path.join(ROOT, f)
            with open(p, "rb") as fh:
                self.assertEqual(C._mini_toml(open(p).read()), tomllib.load(fh), f)

    def test_matches_tomllib_on_router_config(self):
        cfg = U.to_config(U.parse_show("intentqos.agent=intentqos\nintentqos.agent.enabled='1'\n"
                                       "intentqos.agent.controller_url='https://192.168.8.10:8443'\n"
                                       "intentqos.agent.claim_code='KIT-ab'\nintentqos.agent.discover='1'\n"))
        text = U.dump_toml(cfg)
        self.assertEqual(C._mini_toml(text), tomllib.loads(text))
        self.assertTrue(cfg["agent"]["discover"])
        self.assertEqual(cfg["agent"]["engine_api"], "http://192.168.1.1:8080")   # the API listens on the LAN address

    def test_settings_on_the_command_line(self):
        for said, meant in (("true", True), ("60", 60), ("0.5", 0.5), ("ml", "ml"), ('["9.9.9.9", "8.8.8.8"]', ["9.9.9.9", "8.8.8.8"]), ("[not a list", "[not a list")):
            self.assertEqual(C.parse_value(said), meant)


class KitMode(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.d, "pki"))
        with open(os.path.join(self.d, "pki", "ca.pem"), "w") as f:
            f.write("-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----\n")
        from controller.core import Controller
        from controller.kit import Kit
        from controller.server import DEFAULTS
        cfg = dict(DEFAULTS, data_dir=self.d, listen="0.0.0.0:8443", ui_listen="0.0.0.0:8088", kit={"enabled": True})
        self.ctl = Controller(cfg)
        db = self.ctl.db
        db.x("INSERT INTO plans (code, name, down_mbit, up_mbit, boost_minutes, price_inr) VALUES ('HOME-100','Home 100',100,20,480,699)")
        db.x("INSERT INTO profiles (name, version, settings, description, created_by, created) VALUES ('default',1,'{}','','t',0)")
        self.kit = Kit(self.ctl, cfg)
        self.kit.cert_fp = b"\x11" * 32

    def pair(self, payload, peer="10.0.0.2", kit=None):
        """The whole exchange, as the kit's programs do it."""
        import json
        from intentqos import srp
        kit = kit or self.kit
        c = srp.Client(kit.pin)
        r = kit.pair_start({"A": f"{c.A:x}"}, peer)
        c.answer(bytes.fromhex(r["salt"]), int(r["B"], 16))
        kit.pair_finish({"sid": r["sid"], "m1": c.proof(kit.cert_fp).hex()}, peer)
        body = json.dumps(payload)
        return json.loads(kit.pair({"sid": r["sid"], "payload": body, "mac": srp.message_mac(c.K, "pair", body.encode())}, peer)["payload"])

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_router_pairing_creates_gateway_plan_and_household(self):
        r = self.pair({"role": "router", "serial": "IQ-AABBCCDDEEFF", "lan_ip": "192.168.8.1",
                           "router_key": "K", "down_mbit": 100, "up_mbit": 100}, "192.168.8.20")
        self.assertTrue(r["ok"])
        self.assertTrue(r["claim_code"].startswith("KIT-"))
        self.assertIn("BEGIN CERTIFICATE", r["ca_pem"])
        self.assertEqual(len(r["release_pubkey"]), 64)
        g = self.ctl.db.one("SELECT * FROM gateways WHERE serial='IQ-AABBCCDDEEFF'")
        self.assertIsNotNone(g)
        plan = self.ctl.db.one("SELECT p.* FROM plans p JOIN subscribers s ON s.plan_id=p.id WHERE s.id=?", (g["subscriber_id"],))
        self.assertEqual((plan["down_mbit"], plan["up_mbit"]), (100, 100))       # a plan matching the real line
        self.assertTrue(self.kit.routers(with_keys=True)[0]["key"].startswith("iqk1.test."))   # not the router key itself

    def test_testkit_token_and_reports(self):
        r = self.pair({"role": "testkit", "name": "Test laptop"}, "10.0.0.2")
        who = self.kit.token_ok("Bearer " + r["token"])
        out = self.kit.save_result(who, {"title": "Line test", "verdict": "better", "summary": "p99 80 -> 13 ms"})
        self.assertEqual(self.kit.results()[0]["id"], out["id"])
        self.assertEqual(self.kit.result(out["id"])["uploaded_by"], "Test laptop")
        with self.assertRaises(PermissionError):
            self.kit.token_ok("Bearer kt_wrong")

    def test_bad_serial_rejected(self):
        with self.assertRaises(ValueError):
            self.pair({"role": "router", "serial": "x; rm -rf /"}, "10.0.0.2")


    def _kit(self, **kit):
        from controller.kit import Kit
        from controller.server import DEFAULTS
        cfg = dict(DEFAULTS, data_dir=self.d, listen="0.0.0.0:8443", ui_listen="0.0.0.0:8088", kit=dict({"enabled": True}, **kit))
        return Kit(self.ctl, cfg)

    def test_team_pin_from_settings(self):
        self.assertEqual(self._kit(pin="482 913").pin, "482913")          # typed with a space in the settings file

    def test_bad_team_pin_falls_back_to_random(self):
        k = self._kit(pin="4829")
        self.assertRegex(k.pin, r"^[0-9]{6}$")
        self.assertNotEqual(k.pin, "4829")

    def test_phone_link_signs_in_household(self):
        self.pair({"role": "router", "serial": "IQ-AABBCCDDEEFF", "lan_ip": "192.168.8.1",
                       "router_key": "K", "down_mbit": 100, "up_mbit": 100}, "192.168.8.20")
        tok = self.kit.phone_link_token()
        self.assertEqual(self.kit.phone_link_token(), tok)                 # same code while it is fresh
        sub = self.kit.redeem_phone_link(tok)
        self.assertEqual(sub["account"], self.kit.household()["account"])
        with self.assertRaises(PermissionError) as e:
            self.kit.redeem_phone_link("wrong-token-123")
        self.assertIn("scan the QR code", str(e.exception))

    def test_phone_link_expires(self):
        import controller.kit as K
        tok = self.kit.phone_link_token()
        real = K.time.time
        try:
            K.time.time = lambda: real() + 16 * 60
            with self.assertRaises(PermissionError) as e:
                self.kit.redeem_phone_link(tok)
            self.assertIn("expired", str(e.exception))
            self.assertNotEqual(self.kit.phone_link_token(), tok)            # a new code for the QR
        finally:
            K.time.time = real

    def test_phone_link_only_in_local_status(self):
        self.assertIn("app_link_urls", self.kit.status(True))
        self.assertNotIn("app_link_urls", self.kit.status(False))
        self.assertTrue(self.kit.status(True)["app_link_urls"][0].split("#k=")[1])


class PackageDownloads(unittest.TestCase):
    """The installer fetches eight packages over the internet. One download that is cut off must not end a setup that runs by
    itself (it did on 30 December 2026, when the package server closed the connection in the middle of OpenSSL)."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        with open(os.path.join(ROOT, "router", "kit", "install.sh"), encoding="utf-8") as f:
            text = f.read()
        self.functions = text[text.index("pm_update()"):text.index("# kernel modules come from a feed")]

    def install(self, fails: int, in_the_feed: bool = True) -> tuple:
        """The installer's own functions against a pretended `apk` whose first `fails` downloads break off: worked?, tries, output."""
        with open(os.path.join(self.d, "apk"), "w") as f:
            f.write(f"""#!/bin/sh
[ "$2" = --simulate ] && exit {0 if in_the_feed else 1}
n=$(($(cat {self.d}/n 2>/dev/null || echo 0) + 1)); echo $n > {self.d}/n
[ $n -gt {fails} ]
""")
        os.chmod(os.path.join(self.d, "apk"), 0o755)
        r = subprocess.run(["sh", "-c", f'PATH={self.d}:$PATH; PM=apk; LOG={self.d}/log; say() {{ echo "$*"; }}; sleep() {{ :; }}\n{self.functions}\npm_add python3-openssl'],
                           capture_output=True, text=True)
        with open(os.path.join(self.d, "n")) as f:
            return r.returncode == 0, int(f.read()), r.stdout

    def without_names(self, wanted: bool = True) -> tuple:
        """The router's DNS service has stopped, and nothing can be downloaded until it runs again: worked?, restarts, output."""
        n = os.path.join(self.d, "restarts")
        for name, text in (("apk", f"[ -e {n} ]"), ("pidof", f"[ -e {n} ]"),
                           ("dnsmasq", f"case $1 in enabled) {'true' if wanted else 'false'} ;; restart) echo x >> {n} ;; *) echo wrong $1; esac")):
            with open(os.path.join(self.d, name), "w") as f:
                f.write(f"#!/bin/sh\n{text}\n")
            os.chmod(os.path.join(self.d, name), 0o755)
        r = subprocess.run(["sh", "-c", f'PATH={self.d}:$PATH; PM=apk; LOG={self.d}/log; say() {{ echo "$*"; }}; sleep() {{ :; }}\n{self.functions}\n'
                                        f'DNS={self.d}/dnsmasq\npm_add python3-openssl && pm_add tc-full'], capture_output=True, text=True)
        restarts = len(open(n).read().split()) if os.path.exists(n) else 0
        return r.returncode == 0, restarts, r.stdout

    def test_a_dns_service_that_has_stopped_is_started_again(self):
        """OpenWrt restarts dnsmasq when a setting changes and at once sends it a signal, of which it dies while it is still starting. After
        the sixth time within an hour it stays away: on a factory-new router that was in the middle of our installation, the drivers for
        the phone could not be downloaded, and the home was without names and addresses (31 December 2026)."""
        ok, restarts, said = self.without_names()
        self.assertEqual((ok, restarts), (True, 1), said)
        self.assertIn("DNS", said)
        self.assertEqual(self.without_names(wanted=False)[1], 1, "(only the first one's)")

    def test_a_router_that_uses_another_dns_service_is_left_alone(self):
        self.assertEqual(self.without_names(wanted=False)[:2], (False, 0))

    def test_our_own_steps_do_not_kill_it(self):
        with open(os.path.join(ROOT, "router", "kit", "install.sh"), encoding="utf-8") as f:
            text = f.read()
        self.assertFalse(any(x in text for x in ("dnsmasq reload", '"$DNS" reload')), "a changed setting and `reload`: that is how it dies")

    def test_a_download_that_breaks_off_is_tried_again(self):
        ok, tries, said = self.install(fails=2)
        self.assertEqual((ok, tries), (True, 3))
        self.assertIn("python3-openssl", said)

    def test_it_gives_up_in_the_end(self):
        self.assertEqual(self.install(fails=99)[:2], (False, 4))

    def test_a_package_that_the_feed_does_not_have_is_not_asked_for_again(self):
        self.assertEqual(self.install(fails=99, in_the_feed=False), (False, 1, ""))


@unittest.skipUnless(shutil.which("node"), "node runs the page code")
class SetupPageByItself(unittest.TestCase):
    """Router Setup's own page in hands-off mode, with a pretended browser and router."""

    def run_page(self, fails: int, unpaired: int = 0) -> dict:
        with open(os.path.join(ROOT, "kit", "web", "router.html"), encoding="utf-8") as f:
            html = f.read()
        page = html[html.index("<script>") + 8:html.rindex("</script>")]
        js = """
const els = {}, said = []; let installs = 0, pairs = 0;
const el = id => els[id] ??= {value: "", textContent: "", checked: true, classList: {add() {}, remove() {}, toggle() {}, contains: () => true}, style: {}, dataset: {}, focus() {}, addEventListener() {}, click() {},
  set innerHTML(x) { if (id === "auto") said.push(x); this.html = x; }, get innerHTML() { return this.html || ""; }, querySelectorAll: () => []};
globalThis.document = {getElementById: el, querySelectorAll: () => [], querySelector: () => el("q"), addEventListener() {}, body: el("body"), title: ""};
globalThis.window = globalThis; globalThis.navigator = {}; globalThis.location = {href: "http://127.0.0.1/", hash: "", search: ""};
globalThis.setInterval = () => 0; const later = setImmediate; globalThis.setTimeout = f => later(f);
const answers = {"/api/settings": {auto: true, team_pin: "123456", plan_down: 100, plan_up: 20},
  "/api/find": {routers: [{ip: "192.168.50.1", ssh: true}], consoles: [{name: "laptop", ip: "192.168.1.244", https: "https://192.168.1.244:8443"}]},
  "/api/connect": {facts: {model: "x", wifi: "none", internet: "yes", python: ""}, payload_version: "2.1.0"}, "/api/install": {}, "/api/pair": {}, "/hb": {}};
globalThis.fetch = async path => {
  if (path === "/api/install") installs++;
  if (path === "/api/pair") pairs++;
  const d = path === "/api/job" ? (installs > FAILS ? {done: true, ok: true, lines: [], pair_error: pairs < UNPAIRED ? "no Operator Console" : "", paired: pairs >= UNPAIRED, result: {lan_ip: "192.168.50.1", console: "http://192.168.50.1:8080/", version: "2.1.0"}}
    : {done: true, ok: false, lines: [], error: "could not install python3-openssl"}) : answers[path] ?? {};
  return {ok: true, status: 200, json: async () => d};
};
""".replace("FAILS", str(fails)).replace("UNPAIRED", str(unpaired)) + page + "\nlater(function f(n = 0) { if (n < 4000) return later(f, n + 1); console.log(JSON.stringify({installs, pairs, said})); process.exit(0); });"
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8") as f:
            f.write(js)
            f.flush()
            r = subprocess.run(["node", f.name], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        return json.loads(r.stdout)

    def test_an_installation_that_stops_is_tried_once_more(self):
        r = self.run_page(fails=1)
        self.assertEqual(r["installs"], 2)
        self.assertIn("Done", r["said"][-1])

    def test_and_not_for_ever(self):
        self.assertEqual(self.run_page(fails=99)["installs"], 2)

    def test_a_pairing_that_fails_is_tried_once_more(self):
        r = self.run_page(fails=0, unpaired=1)
        self.assertEqual((r["installs"], r["pairs"]), (1, 1))
        self.assertIn("and paired", r["said"][-1])
        self.assertEqual(self.run_page(fails=0, unpaired=99)["pairs"], 1)


class RouterPayload(unittest.TestCase):
    def test_installer_scripts_parse(self):
        sh = shutil.which("busybox") and ["busybox", "sh"] or (shutil.which("dash") and ["dash"]) or ["sh"]
        for f in ("router/kit/install.sh", "router/kit/files/usr/lib/intentqos/uninstall.sh",
                  "router/kit/files/usr/sbin/intentqos-ctl", "router/openwrt/files/intentqos.init"):
            r = subprocess.run(sh + ["-n", os.path.join(ROOT, f)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, f"{f}: {r.stderr}")

    def test_payload_contents(self):
        out = tempfile.mkdtemp()
        try:
            p = subprocess.run([sys.executable, os.path.join(ROOT, "router", "build_payload.py"), out], check=True,
                               capture_output=True, text=True).stdout.split()[0]
            names = tarfile.open(p).getnames()
            for need in ("intentqos-router/install.sh", "intentqos-router/bin/iq-capture.aarch64",
                         "intentqos-router/files/usr/lib/intentqos/intentqos/daemon.py",
                         "intentqos-router/files/usr/lib/intentqos/models/flowclf.iqm",
                         "intentqos-router/files/etc/init.d/intentqos", "intentqos-router/files/usr/lib/intentqos/uninstall.sh"):
                self.assertIn(need, names)
            self.assertFalse(any("__pycache__" in n for n in names))
        finally:
            shutil.rmtree(out, ignore_errors=True)

    def test_another_build_of_the_same_version_has_another_stamp(self):
        """A kit that was built again, with a mistake corrected, still says 2.1.0. Router Setup went by the number alone: "nothing to install"."""
        sys.path[:0] = [os.path.join(ROOT, "router")]
        import build_payload
        out = tempfile.mkdtemp()

        def stamp():
            with tarfile.open(build_payload.build(out)) as t:
                return t.extractfile("intentqos-router/BUILD").read()
        try:
            first = stamp()
            self.assertRegex(first, rb"^[0-9a-f]{12}\n$")
            self.assertEqual(stamp(), first)
            extra = os.path.join(out, "x.py")
            with open(extra, "w") as f:
                f.write("x = 1\n")
            more = [*build_payload.on_router(), ("usr/lib/intentqos/intentqos/x.py", extra, 0o644)]
            with mock.patch.object(build_payload, "on_router", return_value=more):
                self.assertNotEqual(stamp(), first)
        finally:
            shutil.rmtree(out, ignore_errors=True)

    def test_every_way_to_install_brings_every_file_the_engine_needs(self):
        import io
        sys.path[:0] = [os.path.join(ROOT, "router")]
        import build_ipk
        import build_update
        from build_payload import build, on_router
        need = {f"usr/lib/intentqos/intentqos/{f}" for f in os.listdir(os.path.join(ROOT, "intentqos")) if f.endswith((".py", ".sh"))} | {
            "usr/lib/intentqos/models/flowclf.iqm", "usr/lib/intentqos/models/apps.json", "usr/lib/intentqos/iq-flow.bpf.o", "usr/sbin/intentqos-uci", "etc/init.d/intentqos"}
        out = tempfile.mkdtemp()
        try:
            self.assertLessEqual(need, {there for there, _, _ in on_router()})
            tar = {n.split("/files/", 1)[-1] for n in tarfile.open(build(out)).getnames()}
            self.assertLessEqual(need, tar)
            with mock.patch.object(build_ipk, "DIST", out), mock.patch("builtins.print"):
                build_ipk.main()
            ipk = next(f for f in os.listdir(out) if f.startswith("intentqos_"))
            data = tarfile.open(os.path.join(out, ipk)).extractfile("./data.tar.gz").read()
            self.assertLessEqual(need, {n.lstrip("./") for n in tarfile.open(fileobj=io.BytesIO(data)).getnames()})
            upd = {f"usr/lib/intentqos/{n}" for n in tarfile.open(build_update.build(out)).getnames()}
            self.assertLessEqual({n for n in need if "/lib/" in n}, upd)
            self.assertIn("apps.json", open(os.path.join(ROOT, "router", "openwrt", "Makefile")).read())
        finally:
            shutil.rmtree(out, ignore_errors=True)

    def test_every_part_names_the_same_version(self):
        from intentqos import __version__ as v
        for path, line in (("router/openwrt/Makefile", f"PKG_VERSION:={v}\n"), ("pyproject.toml", f'\nversion = "{v}"\n'), ("kit/common.go", f'var version = "{v}"')):
            with open(os.path.join(ROOT, path)) as f:
                self.assertIn(line, f.read(), path)


if __name__ == "__main__":
    unittest.main()
