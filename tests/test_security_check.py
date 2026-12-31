"""scripts/security_check.py must pass on IntentQoS and must catch a router that leaves its door open."""
import json
import os
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "tests"))

import security_check as SC  # noqa: E402
import test_web_auth as TW  # noqa: E402


class Weak(BaseHTTPRequestHandler):
    """A router like many on the market: the API answers everybody, a key in the login is taken, nothing is limited."""

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok": true, "signed_in": true}')

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.do_GET()
    do_DELETE = do_PUT = do_POST

    def log_message(self, *a):
        pass


class SecurityCheck(unittest.TestCase):
    def test_a_weak_router_fails(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Weak)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        r = {c.name: c.ok for c in SC.check_router(f"http://127.0.0.1:{srv.server_address[1]}", "AAAA-BBBB-CCCC-DDDD")}
        for name in ("reading needs the key", "changing needs the key", "a repeated request is refused", "a changed request is refused",
                     "the key itself is not taken", "a test key does tests only"):
            self.assertIs(r[name], False, name)

    def test_nobody_there_is_not_a_result(self):
        """A console that is switched off neither held nor failed."""
        r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "security_check.py"), "--console", "https://127.0.0.1:9"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("nothing answers at https://127.0.0.1:9", r.stderr)
        self.assertNotIn("FAILED", r.stdout)

    def test_the_router_passes(self):
        w = TW.WebAuth("test_hashes_match_python")
        key = w.serve()
        self.addCleanup(w.doCleanups)
        bad = [c for c in SC.check_router(w.url, key, lockout=True) if not c.ok]
        self.assertEqual(bad, [])

    def test_the_console_passes_and_the_report_says_so(self):
        p = subprocess.Popen([sys.executable, os.path.join(ROOT, "tests", "kit_console_harness.py")], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.addCleanup(lambda: (p.stdin.close(), p.stdout.close(), p.wait(10)))
        url = json.loads(p.stdout.readline())["https"]
        bad = [c for c in SC.check_console(url) if not c.ok]
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
