#!/usr/bin/env python3
"""Does IntentQoS really speak the operators' standard? This runs the Broadband Forum's reference USP agent (obuspa, the
agent that prplWare and RDK-B build in), registers a running engine with it over the UNIX socket, and then works the
engine from the operator's side, through the agent: read, search, change a setting, start and end a boost, and hear about
a repair.

    1. get and build the agent (BSD-3-Clause):  https://github.com/BroadbandForum/obuspa   (autoreconf -fi; ./configure; make)
    2. python3 systemsim/usp/check.py /path/to/obuspa

The engine is the real one on a pretend kernel (tests/engine_harness.py), so no root is needed. Exit status 1 when
anything fails.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]

from engine_harness import Home  # noqa: E402

from intentqos import usp, uspsvc  # noqa: E402

RESET = """
Device.LocalAgent.EndpointID "os::012345-ROUTER1"
Device.UnixDomainSockets.UnixDomainSocket.1.Alias "cpe-1"
Device.UnixDomainSockets.UnixDomainSocket.1.Mode "Listen"
Device.UnixDomainSockets.UnixDomainSocket.1.Path "{d}/broker_controller_path"
Device.UnixDomainSockets.UnixDomainSocket.1.AuthRequired "false"
Device.UnixDomainSockets.UnixDomainSocket.1.RegistrationRestricted "false"
Device.LocalAgent.Controller.1.Alias "cpe-1"
Device.LocalAgent.Controller.1.Enable "true"
Device.LocalAgent.Controller.1.EndpointID "self::operator.example"
Device.LocalAgent.Controller.1.AssignedRole "Device.LocalAgent.ControllerTrust.Role.1"
Internal.Reboot.Cause "LocalFactoryReset"
"""


def main() -> int:
    exe = sys.argv[1]
    bad = 0

    def check(name: str, ok: bool, detail: str = "") -> None:
        nonlocal bad
        bad += not ok
        print(f"  {'ok    ' if ok else 'FAILED'}  {name}{': ' + detail if detail else ''}", flush=True)

    with tempfile.TemporaryDirectory() as d, Home(usp={"share_apps": True}) as h:
        with open(f"{d}/reset.txt", "w") as f:
            f.write(RESET.format(d=d))
        log = open(f"{d}/agent.log", "w+")
        agent = subprocess.Popen([exe, "-p", "-v", "4", "-f", f"{d}/usp.db", "-s", f"{d}/cli", "-r", f"{d}/reset.txt", "-i", "lo"], stdout=log, stderr=subprocess.STDOUT)
        def cli(*a: str) -> str:                       # not subprocess.run: the pretend kernel answers that one
            return subprocess.Popen([exe, "-s", f"{d}/cli", "-c", *a], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True).communicate(timeout=30)[0].strip()

        h.eng.devreg.set("192.168.50.10", "Work laptop", "laptop")
        h.video_call("192.168.50.10")
        h.download("192.168.50.12", 50)
        h.run(12)
        svc = uspsvc.Service(usp.Model(h.eng), f"{d}/broker_controller_path", emit=lambda k, m, lv="info": print(f"          [{k}] {m}"), retry_s=0.5)
        h.eng.usp = svc
        stop = threading.Event()

        def live():
            while not stop.is_set():
                h.run(0.2)
                time.sleep(0.05)
        t = threading.Thread(target=live, daemon=True)
        t.start()
        try:
            svc.start()
            end = time.time() + 20
            while svc.state != "registered" and time.time() < end:
                time.sleep(0.2)
            check("the agent took the service in", svc.state == "registered", svc.agent or svc.why)
            time.sleep(1.5)
            B = usp.B
            r = cli("get", B)
            check("the operator reads the whole object", f"{B}Link.DownstreamRate => " in r and f"{B}Health.State => " in r, f"{len(r.splitlines())} parameters")
            print("\n".join("          " + x for x in r.splitlines()[:40]))
            r = cli("get", f'{B}App.[Class=="video"].QoO')
            check("a search expression finds the call", ".QoO => " in r, r)
            r = cli("set", f"{B}Enable", "false")
            check("switching adaptive QoS off reaches the engine", h.eng.paused, r)
            cli("set", f"{B}Enable", "true")
            check("and on again", not h.eng.paused)
            r = cli("set", f"{B}Version", "9")
            check("a read-only value is refused", "read" in r.lower() or "cannot" in r.lower() or "7013" in r, r[-160:])
            r = cli("operate", f"{B}Boost(Target=Work laptop,DurationMinutes=30)")
            time.sleep(1.0)
            check("a boost can be started", any(i.target == "192.168.50.10" for i in h.eng.active_intents), r[-200:])
            r = cli("get", f"{B}Lease.")
            check("and is seen in the table", "Lease.1.Target => 192.168.50.10" in r, r.replace("\n", "; ")[:240])
            r = cli("instances", f"{B}App.")
            check("instances are listed", f"{B}App.1" in r, r.replace("\n", "; ")[:160])
            path = cli("add", "Device.LocalAgent.Subscription.").split()[-1].rstrip(".")
            for k, v in (("ID", "repairs"), ("NotifType", "Event"), ("ReferenceList", f"{B}Repair!"), ("Enable", "true")):
                cli("set", f"{path}.{k}", v)
            time.sleep(1.0)
            check("the operator's subscription reaches the service", len(svc.subs) == 1, str(list(svc.subs.values()))[:160])
            svc.event("Repair!", {"Fault": "dns", "Action": "restarted the name server", "Result": "fixed"})
            time.sleep(1.0)
            check("and the agent receives the repair event", b"restarted the name server" in open(f"{d}/agent.log", "rb").read())
            r = cli("dump", "datamodel")
            check("the object is in the agent's data model, with its commands and events", f"{B}Boost()" in r and f"{B}Repair!" in r)
        finally:
            stop.set()
            t.join(5)
            svc.stop()
            agent.terminate()
            agent.wait(10)
            log.seek(0)
            text = log.read()
            if bad:
                print(text[-6000:])
    print("all worked" if not bad else f"{bad} failed")
    return int(bool(bad))


if __name__ == "__main__":
    sys.exit(main())
