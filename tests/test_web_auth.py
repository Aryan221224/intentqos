"""The router pages sign their requests in the browser (no crypto.subtle on plain HTTP): run that code in Node."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from intentqos import apiauth as AA  # noqa: E402
from intentqos import config as C  # noqa: E402

PAGES = ["intentqos/web/console.html", "intentqos/web/dashboard.html"]


def block(page: str) -> str:
    with open(os.path.join(ROOT, page), encoding="utf-8") as f:
        m = re.search(r"/\* iq-auth begin.*?/\* iq-auth end \*/", f.read(), re.S)
    return m.group(0) if m else ""


@unittest.skipUnless(shutil.which("node"), "node runs the page code")
class WebAuth(unittest.TestCase):
    def node(self, body: str) -> dict:
        js = """const mem = {}; globalThis.localStorage = {getItem: k => mem[k] ?? null, setItem: (k, v) => { mem[k] = v; }, removeItem: k => { delete mem[k]; }};
globalThis.location = {href: process.argv[1]};
""" + block(PAGES[0]) + f"\n(async () => {{ {body} }})().then(r => console.log(JSON.stringify(r)), e => {{ console.error(e); process.exit(1); }});"
        r = subprocess.run(["node", "-e", js, getattr(self, "url", "http://127.0.0.1/")], capture_output=True, text=True, timeout=60,
                           env={k: v for k, v in os.environ.items() if "proxy" not in k.lower()})
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def serve(self, require=True):
        from intentqos import api as A
        c = C.load(None)
        c["_root"] = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, c["_root"], True)
        c["api"].update(require_auth=require, key_file="data/admin.key")
        os.environ.pop(c["api"]["token_env"], None)

        class Eng:
            cfg = c
            snapshot = {"ok": 1}
            running = True

            def emit(self, *a):
                pass

            def shaping_now(self):
                return True
        srv = ThreadingHTTPServer(("127.0.0.1", 0), A.make_handler(Eng()))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        self.url = f"http://127.0.0.1:{srv.server_address[1]}/"
        with open(os.path.join(c["_root"], "data/admin.key")) as f:
            return f.read().strip()

    def test_both_pages_carry_the_same_code(self):
        self.assertTrue(block(PAGES[0]))
        self.assertEqual(block(PAGES[0]), block(PAGES[1]))

    def test_hashes_match_python(self):
        import hashlib
        import hmac
        r = self.node("""const e = s => new TextEncoder().encode(s), out = {};
            for (const n of [0, 1, 55, 56, 63, 64, 65, 119, 120, 1000]) out[n] = IQAuth.hex(IQAuth.sha256(new Uint8Array(n).fill(0x61)));
            return {out, uni: IQAuth.hex(IQAuth.sha256(e("घर का इंटरनेट"))), mac: IQAuth.hex(IQAuth.hmac(e("k"), e("message"))), big: IQAuth.hex(IQAuth.hmac(new Uint8Array(100).fill(7), e("x")))};""")
        for n, h in r["out"].items():
            self.assertEqual(h, hashlib.sha256(b"a" * int(n)).hexdigest(), n)
        self.assertEqual(r["uni"], hashlib.sha256("घर का इंटरनेट".encode()).hexdigest())
        self.assertEqual(r["mac"], hmac.new(b"k", b"message", hashlib.sha256).hexdigest())
        self.assertEqual(r["big"], hmac.new(b"\x07" * 100, b"x", hashlib.sha256).hexdigest())

    def test_sign_in_and_use_the_router(self):
        key = self.serve()
        r = self.node(f"""const seen = []; const f0 = fetch; globalThis.fetch = (u, o) => {{ seen.push(JSON.stringify([String(u), o || {{}}])); return f0(u, o); }};
            const before = (await IQAuth.fetch("/api/state")).status;
            const wrong = await IQAuth.login("", "AAAA-BBBB-CCCC-DDDD");
            const right = await IQAuth.login("", " {key.lower()} ");
            const get = await IQAuth.fetch("/api/state?x=a b");
            const post = await IQAuth.fetch("/api/nothing", {{method: "POST", headers: {{"Content-Type": "application/json"}}, body: '{{"a":"घर"}}'}});
            const again = (await IQAuth.fetch("/api/state")).status;
            await IQAuth.logout("");
            const after = (await IQAuth.fetch("/api/state")).status;
            return {{before, wrong, right: right.ok, get: get.status, state: await get.json(), post: post.status, again, after, sent: seen.join("\\n")}};""")
        self.assertEqual(r["before"], 401)
        self.assertFalse(r["wrong"]["ok"])
        self.assertIn("does not match", r["wrong"]["error"])
        self.assertTrue(r["right"])
        self.assertEqual((r["get"], r["state"], r["post"], r["again"], r["after"]), (200, {"ok": 1}, 404, 200, 401))
        self.assertNotIn(key.lower(), r["sent"].lower(), "the key never leaves the page")

    def test_a_phone_with_a_wrong_clock_still_works(self):
        key = self.serve()
        r = self.node(f"""const real = Date.now; Date.now = () => real() - 86400e3 * 400;       // more than a year behind
            const ok = (await IQAuth.login("", "{key}")).ok; const st = (await IQAuth.fetch("/api/state")).status;
            Date.now = () => real() + 3 * 3600e3;                                              // and then it jumps
            return {{ok, st, later: (await IQAuth.fetch("/api/state")).status}};""")
        self.assertEqual(r, {"ok": True, "st": 200, "later": 200})

    def test_signatures_are_what_the_router_expects(self):
        self.assertEqual(AA.sign_request(b"abc", "GET", "/x", b"", "1", "2"),
                         self.node("""const e = s => new TextEncoder().encode(s); return IQAuth.sign(e("abc"), "GET", "/x", "", "1", "2");"""))


if __name__ == "__main__":
    unittest.main()
