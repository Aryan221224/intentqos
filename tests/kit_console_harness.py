"""A real Operator Console (controller with kit mode and TLS) for the Go programs' pairing tests: prints one JSON line
{"https": ..., "pin": ...} and runs until its standard input closes.

    python3 tests/kit_console_harness.py
"""
import contextlib
import json
import os
import shutil
import ssl
import sys
import tempfile
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from controller import pki  # noqa: E402
from controller import server as SV  # noqa: E402
from controller.core import Controller  # noqa: E402
from controller.kit import Kit  # noqa: E402
from intentqos import httpd  # noqa: E402


def main() -> None:
    d = tempfile.mkdtemp()
    try:
        with contextlib.redirect_stdout(sys.stderr):
            pki.make(os.path.join(d, "pki"), ["127.0.0.1"], ["localhost"])
        cert, key = os.path.join(d, "pki", "server.pem"), os.path.join(d, "pki", "server.key")
        cfg = dict(SV.DEFAULTS, data_dir=d, listen="127.0.0.1:8443", ui_listen="127.0.0.1:8088", tls_cert=cert, tls_key=key,
                   kit={"enabled": True, "pin": "482913"})
        ctl = Controller(cfg)
        ctl.db.x("INSERT INTO plans (code, name, down_mbit, up_mbit, boost_minutes, price_inr) VALUES ('H','Home',100,20,480,699)")
        ctl.db.x("INSERT INTO profiles (name, version, settings, description, created_by, created) VALUES ('default',1,'{}','','t',0)")
        ctl.kit = Kit(ctl, cfg)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        srv = httpd.Server(("127.0.0.1", 0), SV.make_handler(ctl), tls=ctx)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        print(json.dumps({"https": f"https://127.0.0.1:{srv.server_address[1]}", "pin": "482913"}), flush=True)
        sys.stdin.read()
    finally:
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    main()
