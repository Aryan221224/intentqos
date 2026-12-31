"""Responsiveness under load (RPM, draft-ietf-ippm-responsiveness) in the test network, measured by the Test Kit's own code.

    (cd kit && go test -c -tags testkit -o ../testbed/rpmrig)
    python3 -m testbed.rpmcheck --out DIR [--arms noqos,sqm,adaptive_ml] [--seconds 60] [--up]        (root)

RPM is what Apple's networkQuality and similar tests show: round trips per minute while the line is full. Half of it comes
from new connections (TCP, TLS and one small request), half from a small request inside a connection that is downloading.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import subprocess
import sys
import time

from . import testbed as TB
from .runner import Run
from .scenarios import _prepare

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--arms", default="noqos,sqm,adaptive_ml")
    ap.add_argument("--seconds", type=int, default=60)
    ap.add_argument("--tool", default=os.path.join(ROOT, "testbed", "rpmrig"))
    ap.add_argument("--up", action="store_true", help="load the upload direction")
    a = ap.parse_args(argv)
    TB.up(100, 20, 250, 20)
    res = {}
    try:
        for arm in a.arms.split(","):
            run = Run(os.path.join(a.out, arm))
            f = os.path.join(a.out, arm, "cert")
            if os.path.exists(f):
                os.remove(f)                                             # (of an earlier run into the same folder)
            env = {**os.environ, "IQ_RIG_FILE": f, "IQ_RIG_SERVER": TB.SERVER4}
            try:
                _prepare(run, arm, 100, 20, rnd=random.Random(1))
                srv = subprocess.Popen(["ip", "netns", "exec", TB.NS_SRV, a.tool, "-test.run", "TestRig", "-test.timeout", "0"],
                                       env={**env, "IQ_RIG": "serve", "IQ_RIG_SECONDS": str(a.seconds + 30)}, stdout=subprocess.DEVNULL)
                while not os.path.exists(f):
                    time.sleep(0.2)
                r = subprocess.run(["ip", "netns", "exec", TB.NS_CL, a.tool, "-test.run", "TestRig", "-test.timeout", "0"], capture_output=True, text=True,
                                   env={**env, "IQ_RIG": "ask", "IQ_RIG_SECONDS": str(a.seconds), **({"IQ_RIG_UP": "1"} if a.up else {})})
                srv.kill()
                srv.wait()
                line = next((x for x in r.stdout.splitlines() if x.startswith("RPM ")), "")
                res[arm] = m = json.loads(line[4:] or "null") or {"error": r.stdout[-400:] + r.stderr[-400:]}
                if arm not in ("noqos", "sqm", "autorate"):
                    st = run.api("GET", "/api/state")
                    m["classes"] = sorted({(x.get("tin"), x.get("app")) for x in st.get("flows", []) if str(x.get("rport")) == "443"}, key=str)[:12]
                print(f"{arm:14s} " + (f"RPM {m['rpm']:.0f} (new connections {m['foreign_rpm']:.0f}, inside a download {m['loaded_rpm']:.0f}); TCP {m['tcp_f_ms']} ms, "
                                       f"TLS {m['tls_f_ms']} ms, request {m['http_f_ms']} ms, inside {m['http_l_ms']} ms; {m['goodput_mbps']} Mbit/s over "
                                       f"{m['load_connections']} connections" if "rpm" in m else str(m)), flush=True)
            finally:
                run.stop()
                TB.reset_gateway()
                TB.set_isp_rate(100, 20)
    finally:
        TB.down()
    with open(os.path.join(a.out, "rpmcheck.json"), "w") as fh:
        json.dump(res, fh, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
