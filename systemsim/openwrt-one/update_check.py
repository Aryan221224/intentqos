#!/usr/bin/env python3
"""Software updates on trial, on a real OpenWrt.

On the build machine:  update_check.py --make OUT        three packages: a good one, one that crashes, one that does not shape
On the router:         update_check.py http://HOST:PORT   installs them the way the operator's console does and watches

The good one must stay; the others must be taken back with the household's internet untouched.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

CASES = {"2.9.1": ("a good version", "", "installed"),
         "2.9.2": ("a version that stops at once", "raise RuntimeError('broken on purpose')\n", "taken back"),
         "2.9.3": ("a version that runs but does not shape", "eng.backend.teardown()\neng.backend.setup = eng.backend.apply = lambda plan: None\n", "taken back")}


def make(out: str) -> int:
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    for v, (_, extra, _) in CASES.items():
        with tempfile.TemporaryDirectory() as d:
            for x in ("intentqos", "models", "router"):
                shutil.copytree(os.path.join(root, x), os.path.join(d, x), ignore=shutil.ignore_patterns("__pycache__", "dist", "data"))
            p = os.path.join(d, "intentqos", "__init__.py")
            s = open(p).read()
            old = s.split('__version__ = "')[1].split('"')[0]
            open(p, "w").write(s.replace(f'__version__ = "{old}"', f'__version__ = "{v}"'))
            if extra:
                p = os.path.join(d, "intentqos", "api.py")
                s = open(p).read()
                # (after the self-test, which only loads the modules: the fault shows when the service runs)
                open(p, "w").write(s.replace("def serve(eng) -> None:\n", "def serve(eng) -> None:\n" + "".join("    " + x + "\n" for x in extra.splitlines()), 1))
            subprocess.run([sys.executable, os.path.join(d, "router", "build_update.py"), out], check=True, stdout=subprocess.DEVNULL)
    print("\n".join(sorted(os.listdir(out))))
    return 0


def main() -> int:
    if sys.argv[1] == "--make":
        return make(sys.argv[2])
    sys.path.insert(0, "/usr/lib/intentqos")
    from intentqos.remote import Updater
    u, bad = Updater(), 0
    addr = subprocess.run(["uci", "-q", "get", "intentqos.engine.api_listen"], capture_output=True, text=True).stdout.strip()

    def health() -> dict:
        try:
            with urllib.request.urlopen(f"http://{addr}/api/healthz", timeout=4) as r:
                return json.load(r)
        except OSError:
            return {}
    df = lambda: int(subprocess.run("df -k /usr | tail -1 | awk '{print $4}'", shell=True, capture_output=True, text=True).stdout or 0)   # noqa: E731
    print("before:", health().get("version"), f"{df()} KB free", flush=True)
    keep = health().get("version")
    for v, (what, _, want) in CASES.items():
        with urllib.request.urlopen(f"{sys.argv[1]}/intentqos-update-{v}.tar.gz", timeout=60) as r:
            blob = r.read()
        t = time.time()
        slot = u.unpack(blob, v)
        why = u.self_test(slot)
        t1 = time.time()
        if why:
            print(f"  FAILED  {what}: refused before the trial: {why}")
            bad += 1
            continue
        u.start_trial(slot, v)
        down, seen = 0.0, t1
        while time.time() - t1 < 200:
            time.sleep(1)
            if health().get("ok"):
                seen = time.time()
            down = max(down, time.time() - seen)
            st = u.status()
            if st.get("version") == v and st.get("result") in ("installed", "taken back"):
                break
        time.sleep(12)
        st, now = u.status(), health().get("version")
        keep = v if want == "installed" else keep
        shaped = "htb 1:" in subprocess.run(["tc", "qdisc", "show"], capture_output=True, text=True).stdout
        ok = st.get("result") == want and now == keep and shaped
        bad += not ok
        print(f"  {'ok    ' if ok else 'FAILED'}  {what}: {st.get('result')}{' (' + st['why'] + ')' if st.get('why') else ''}, running {now}; "
              f"unpacked and tested in {t1 - t:.0f} s, decided after {time.time() - t1 - 12:.0f} s, no answer for {down:.0f} s at most; {df()} KB free", flush=True)
        u.tidy()
    # the power goes during a trial: the marker in RAM is gone, so the service starts the proven version
    with open("/etc/intentqos/slot.trial", "w") as f:
        f.write("/usr/lib/intentqos-versions/2.9.2\n")
    subprocess.run(["/etc/init.d/intentqos", "restart"], capture_output=True)
    time.sleep(25)
    ok = health().get("version") == keep and not os.path.exists("/etc/intentqos/slot.trial")
    bad += not ok
    print(f"  {'ok    ' if ok else 'FAILED'}  power cut during a trial: the proven version starts, running {health().get('version')}")
    print("all worked" if not bad else f"{bad} failed")
    return int(bool(bad))


if __name__ == "__main__":
    sys.exit(main())
