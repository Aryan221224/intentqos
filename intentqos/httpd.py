"""The web server under the router's API and the operator console: the standard library's threading server, made safe
against a slow or hostile device on the network.

* The TLS handshake runs in the connection's own thread. (Wrapping the listening socket does it in the accept loop,
  where one device that connects and says nothing freezes the server for everyone.)
* A connection that stays silent for `idle_s` is closed.
* At most `workers` connections are served at once and at most `per_client` per address, so one device cannot use up
  the router's memory. The machine itself (its own agent, the lab's simulated homes) is not limited per address.
* A fault in our own code is an answer (500, "internal error") and a line in the log, not a connection that just ends.
"""
from __future__ import annotations

import collections
import json
import socket
import ssl
import sys
import threading
import traceback
from http.server import ThreadingHTTPServer

GONE = (ConnectionError, TimeoutError, ssl.SSLError)


def _answers(handler):
    """The handler class, with every do_* method guarded."""
    def guard(name):
        real = getattr(handler, name)

        def call(self):
            self.begun = False
            try:
                real(self)
            except GONE:
                raise
            except Exception:  # noqa: BLE001
                print(f"{self.command} {self.path.split('?')[0]} failed:", file=sys.stderr)
                traceback.print_exc()
                self.close_connection = True
                if not self.begun:
                    body = json.dumps({"error": "internal error"}).encode()
                    self.send_response(500)
                    for k, v in (("Content-Type", "application/json"), ("Content-Length", str(len(body))), ("Connection", "close")):
                        self.send_header(k, v)
                    self.end_headers()
                    self.wfile.write(body)
        return call

    def send_response(self, *a, **kw):
        self.begun = True
        return handler.send_response(self, *a, **kw)
    return type(handler.__name__, (handler,), {"send_response": send_response, **{n: guard(n) for n in dir(handler) if n.startswith("do_")}})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64

    def __init__(self, addr, handler, *, tls: ssl.SSLContext | None = None, workers: int = 48, per_client: int = 16,
                 idle_s: float = 30.0, trusted: tuple[str, ...] = ("127.0.0.1", "::1")):
        self.tls, self.workers, self.per_client, self.idle_s, self.trusted = tls, workers, per_client, idle_s, trusted
        self._busy: collections.Counter[str] = collections.Counter()
        self._lock = threading.Lock()
        self.refused = 0
        super().__init__(addr, _answers(handler))

    def process_request(self, request: socket.socket, client_address) -> None:
        ip = client_address[0]
        with self._lock:
            full = self._busy.total() >= self.workers or (ip not in self.trusted and self._busy[ip] >= self.per_client)
            if full:
                self.refused += 1
            else:
                self._busy[ip] += 1
        if full:
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except RuntimeError:                       # no more threads: give the place back
            self._done(ip)
            self.shutdown_request(request)

    def process_request_thread(self, request: socket.socket, client_address) -> None:
        try:
            request.settimeout(self.idle_s)
            if self.tls:
                try:
                    request = self.tls.wrap_socket(request, server_side=True)
                except (OSError, ValueError):      # not TLS, silent, or gone
                    self.shutdown_request(request)
                    return
            super().process_request_thread(request, client_address)
        finally:
            self._done(client_address[0])

    def _done(self, ip: str) -> None:
        with self._lock:
            self._busy[ip] -= 1
            if self._busy[ip] <= 0:
                del self._busy[ip]

    def handle_error(self, request, client_address) -> None:
        """A phone that leaves the Wi-Fi in the middle of an answer is not worth a stack trace in the router's log."""
        if not isinstance(sys.exc_info()[1], GONE):
            super().handle_error(request, client_address)
