#!/usr/bin/env python3
"""What the queues cost: the same download through a router with no shaper, with CAKE, and with IntentQoS's class tree.

On the router (IntentQoS stopped; the kernel's work only):   shaper_cpu.py HOST [ROUNDS] [SECONDS] [MBIT] [KINDS]
On a machine behind its internet port:                       shaper_cpu.py --serve ADDR [MBIT_PER_FLOW]
On the laptop in the home network:                           shaper_cpu.py --load ADDR [FLOWS]

Prints, per setup, the traffic carried, the processor time per gigabit and its share of one core. On an emulated router
only the comparison between the setups means something, not the absolute numbers.
"""
import os
import socket
import subprocess
import sys
import threading
import time

PORT = 5299


def median(xs):                                                            # (the router's Python has no statistics module)
    xs = sorted(xs)
    return xs[len(xs) // 2]


def serve(addr: str, pace: float) -> int:
    s = socket.create_server((addr, PORT), reuse_port=True, backlog=64)
    blob = memoryview(bytes(1 << 20))

    def one(c):
        try:
            while True:
                c.sendall(blob)
        except OSError:
            c.close()
    while True:
        c, _ = s.accept()
        if pace:                                                      # (so that "no shaper" carries about the same)
            c.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_MAX_PACING_RATE", 47), int(pace * 125000))
        threading.Thread(target=one, args=(c,), daemon=True).start()


def load(addr: str, flows: int) -> int:
    def one():
        while True:
            try:
                with socket.create_connection((addr, PORT), timeout=5) as c:
                    while c.recv(1 << 18):
                        pass
            except OSError:
                time.sleep(0.5)
    for _ in range(flows):
        threading.Thread(target=one, daemon=True).start()
    while True:
        time.sleep(1)


def cpu() -> tuple:
    v = list(map(int, open("/proc/stat").readline().split()[1:]))
    return sum(v), sum(v) - v[3] - v[4]


def measure(lan: str, seconds: float) -> tuple:
    rx = lambda: int(open(f"/sys/class/net/{lan}/statistics/tx_bytes").read())                    # noqa: E731
    (t0, b0), x0, s0 = cpu(), rx(), time.monotonic()
    time.sleep(seconds)
    (t1, b1), x1, dt = cpu(), rx(), time.monotonic() - s0
    cores = os.cpu_count() or 1
    busy = (b1 - b0) / max(1, t1 - t0) * cores                         # cores in use
    mbit = (x1 - x0) * 8 / 1e6 / dt
    return mbit, busy, busy * 1000 / max(1e-3, mbit)                   # core-seconds per gigabit


def main() -> int:
    if sys.argv[1] == "--serve":
        return serve(sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 0.0)
    if sys.argv[1] == "--load":
        return load(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 16)
    rounds, seconds = int(sys.argv[2]) if len(sys.argv) > 2 else 3, float(sys.argv[3]) if len(sys.argv) > 3 else 15.0
    mbit = float(sys.argv[4]) if len(sys.argv) > 4 else 60.0
    sys.path.insert(0, "/usr/lib/intentqos")
    from intentqos import config, daemon, enforce
    uci = lambda k: subprocess.run(["uci", "-q", "get", f"intentqos.engine.{k}"], capture_output=True, text=True).stdout.strip()     # noqa: E731
    lan, wan = uci("lan") or "br-lan", uci("wan") or "eth0"
    cfg = config.load(None, {"link": {"down_mbit": mbit, "up_mbit": 20}, "interfaces": {"lan": lan, "wan": wan}})
    plan = daemon.decide(cfg, {"down": mbit * 1000, "up": 20000}, daemon._zero_demand(), [])

    base = {k: cfg[k] for k in ("link", "interfaces")}
    tree = lambda **e: lambda: enforce.HtbBackend(lan, wan, config.load(None, {**base, "enforce": e}))                          # noqa: E731
    # (merged packets: the longer they may take on the line, the fewer there are to handle)
    kinds = {"cake": lambda: enforce.CakeBackend(lan, wan, cfg), "tree, cake": tree(), "tree, fq_codel": tree(host_fair=False),
             "same, 5 ms": tree(host_fair=False, gro_ms=5.0), "same, any": tree(host_fair=False, gro_ms=0)}
    if len(sys.argv) > 5:
        kinds = {k: v for k, v in kinds.items() if k in sys.argv[5].split("/")}
    got = {k: [] for k in ["no shaper", *kinds]}
    for _ in range(rounds):
        for name in got:
            for dev in (lan, wan):
                subprocess.run(["tc", "qdisc", "del", "dev", dev, "root"], capture_output=True)
            b = None
            if name != "no shaper":
                b = kinds[name]()
                b.setup(plan)
            time.sleep(4)
            got[name].append(measure(lan, seconds))
            print(f"  {name:15s} {got[name][-1][0]:7.1f} Mbit/s  {100 * got[name][-1][1]:6.1f} % of one core  {got[name][-1][2]:6.2f} core-seconds per Gbit", flush=True)
            if b:
                b.teardown()
    base = median(x[2] for x in got["no shaper"])
    for name, xs in got.items():
        m = median(x[2] for x in xs)
        print(f"{name:15s} median {m:6.2f} core-seconds per Gbit ({m / base:.2f} times no shaper)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
