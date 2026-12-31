#!/usr/bin/env python3
"""A stand-in for the Test Kit's speed-test server on the rig's internet.   speedsrv.py ADDR

HTTP on ADDR:80: GET /__down?bytes=N sends N bytes, POST /__up takes a body; UDP on ADDR:53 echoes DNS queries
back as answers (the Test Kit's delay probes). Run it in the rig's isp namespace."""
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ADDR = sys.argv[1]
CHUNK = b"\0" * 65536


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_GET(self):
        n = int(parse_qs(urlparse(self.path).query).get("bytes", ["1"])[0])
        self.send_response(200)
        self.send_header("Content-Length", str(n))
        self.end_headers()
        try:
            while n > 0:
                k = min(n, len(CHUNK))
                self.wfile.write(CHUNK[:k])
                n -= k
        except OSError:
            pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        try:
            if n:
                while n > 0:
                    b = self.rfile.read(min(n, 65536))
                    if not b:
                        break
                    n -= len(b)
            else:                                   # chunked or streamed: read until the client stops
                while self.rfile.read1(65536):
                    pass
        except OSError:
            pass
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()


def dns_echo():
    """Answer every DNS query on UDP 53 with the same bytes and the response bit set (enough to time a round trip)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind((ADDR, 53))
    while True:
        q, a = s.recvfrom(2048)
        if len(q) >= 4:
            s.sendto(q[:2] + bytes([q[2] | 0x80, q[3] | 0x80]) + q[4:], a)


threading.Thread(target=dns_echo, daemon=True).start()
ThreadingHTTPServer((ADDR, 80), H).serve_forever()
