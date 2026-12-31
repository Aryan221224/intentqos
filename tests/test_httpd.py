"""One slow or hostile device on the network must not freeze the router's or the console's web server."""
import io
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from intentqos import httpd  # noqa: E402


class Hello(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/slow":
            time.sleep(1.5)
        if self.path == "/broken":
            {}["missing"]
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *a):
        pass


def get(port, path="/", ctx=None, timeout=3):
    s = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    try:
        if ctx:
            s = ctx.wrap_socket(s, server_hostname="localhost")
        s.sendall(f"GET {path} HTTP/1.0\r\n\r\n".encode())
        out = b""
        while True:
            b = s.recv(4096)
            if not b:
                return out
            out += b
    finally:
        s.close()


class Httpd(unittest.TestCase):
    def start(self, **kw):
        srv = httpd.Server(("127.0.0.1", 0), Hello, **kw)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return srv.server_address[1]

    def test_a_device_that_connects_and_says_nothing_does_not_block_the_others(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-keyout", f"{d}/k",
                        "-out", f"{d}/c", "-days", "2", "-subj", "/CN=localhost"], check=True, capture_output=True)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(f"{d}/c", f"{d}/k")
        port = self.start(tls=tls, idle_s=5)
        silent = [socket.create_connection(("127.0.0.1", port)) for _ in range(3)]
        self.addCleanup(lambda: [s.close() for s in silent])
        c = ssl.create_default_context(cafile=f"{d}/c")
        c.check_hostname = False
        t = time.time()
        self.assertIn(b"200", get(port, ctx=c))
        self.assertLess(time.time() - t, 1.5)

    def test_idle_connections_are_closed(self):
        port = self.start(idle_s=0.5)
        s = socket.create_connection(("127.0.0.1", port), timeout=4)
        self.addCleanup(s.close)
        t = time.time()
        self.assertEqual(s.recv(10), b"")
        self.assertLess(time.time() - t, 3)

    def test_one_device_cannot_use_up_every_worker(self):
        port = self.start(workers=6, per_client=2, trusted=(), idle_s=5)
        res = []

        def slow():
            try:
                res.append(get(port, "/slow"))
            except OSError:
                res.append(b"")
        ts = [threading.Thread(target=slow) for _ in range(5)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(sum(b"200" in r for r in res), 2)
        self.assertIn(b"200", get(port), "and it is served again once its calls have ended")

    def test_a_fault_in_our_own_code_is_an_answer_not_silence(self):
        port = self.start()
        with unittest.mock.patch("sys.stderr", io.StringIO()) as err:
            r = get(port, "/broken")
        self.assertTrue(r.startswith(b"HTTP/1.0 500"), r[:60])
        self.assertIn("error", json.loads(r.split(b"\r\n\r\n", 1)[1]))
        self.assertIn("KeyError", err.getvalue(), "and the reason is in the log")
        self.assertNotIn(b"missing", r, "but not in the answer")
        self.assertIn(b"200", get(port))

    def test_the_machine_itself_is_not_limited(self):
        port = self.start(workers=20, per_client=1, idle_s=5)          # 127.0.0.1 is trusted by default
        res = []
        ts = [threading.Thread(target=lambda: res.append(get(port, "/slow"))) for _ in range(4)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(sum(b"200" in r for r in res), 4)


if __name__ == "__main__":
    unittest.main()
