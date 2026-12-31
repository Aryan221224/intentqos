"""The packet rules in a real kernel: every class gets its lane and its DSCP, in both directions and for both IP versions,
new low-latency flows find theirs alone, and a paused device is cut off. Needs root, `ip netns`, nft and tc with HTB.

    sudo python3 -m unittest tests.test_rules_live -v
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TAG = f"r{os.getpid() % 10000}"
C, RT, S = f"{TAG}c", f"{TAG}r", f"{TAG}s"
CLASS = {0: "1:5", 1: "1:10", 2: "1:20", 3: "1:30", 4: "1:40", 5: "1:25", 6: "1:35"}
DSCP = {0: 46, 1: 46, 2: 34, 4: 8, 5: 26, 6: 0}
A = {4: ("10.79.1.2", "10.79.2.2"), 6: ("fd79:1::2", "fd79:2::2")}


def ns(n, *cmd, **kw):
    return subprocess.run(["ip", "netns", "exec", n, *cmd], capture_output=True, text=True, **kw)


def usable() -> str | None:
    if os.geteuid() != 0:
        return "needs root"
    for t in ("ip", "nft", "tc"):
        if not shutil.which(t):
            return f"needs {t}"
    if subprocess.run(["ip", "netns", "add", f"{TAG}p"], capture_output=True).returncode:
        return "cannot create network namespaces"
    ok = ns(f"{TAG}p", "tc", "qdisc", "add", "dev", "lo", "root", "handle", "1:", "htb").returncode == 0
    v6 = os.path.isdir("/proc/sys/net/ipv6")
    subprocess.run(["ip", "netns", "del", f"{TAG}p"], capture_output=True)
    return None if ok and v6 else "needs HTB and IPv6 in the kernel"


WHY = usable()

ON_ROUTER = """
import json, sys, types
sys.path.insert(0, {root!r})
from intentqos import config, enforce
CLASS = {cls!r}
be = types.SimpleNamespace(priority=CLASS.get, lan="lan0", wan="wan0", has_l4s_class=lambda: True, probe_priority=lambda: "1:99")
m = enforce.FlowMarker(be, config.load(None, {{}}), ["10.79.1.0/24"])
{do}
"""
SEND = """
import socket, sys, time
src, dst, fam = sys.argv[1], sys.argv[2], socket.AF_INET6 if ":" in sys.argv[1] else socket.AF_INET
for sp, dp, tos in eval(sys.argv[3]):
    s = socket.socket(fam, socket.SOCK_DGRAM); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind((src, sp))
    s.setsockopt(*((41, 67, tos) if fam == socket.AF_INET6 else (0, 1, tos)))
    for i in range(20):
        s.sendto(b"x" * 500, (dst, dp)); time.sleep(0.0005)
"""
RECV = """
import json, select, socket, struct, sys, time
fam = socket.AF_INET6 if ":" in sys.argv[1] else socket.AF_INET
got, socks = {}, []
for p in eval(sys.argv[2]):
    s = socket.socket(fam, socket.SOCK_DGRAM); s.bind((sys.argv[1], p)); s.setsockopt(*((41, 66, 1) if fam == socket.AF_INET6 else (0, 13, 1)))
    socks.append(s)
print("ready", flush=True)
end = time.time() + float(sys.argv[3])
while time.time() < end:
    for s in select.select(socks, [], [], 0.1)[0]:
        _, anc, _, _ = s.recvmsg(2000, 200)
        t = [struct.unpack("i", c[2])[0] if len(c[2]) == 4 else c[2][0] for c in anc]
        g = got.setdefault(s.getsockname()[1], [0, []]); g[0] += 1
        if t and t[0] not in g[1]: g[1].append(t[0])
print(json.dumps(got))
"""


@unittest.skipIf(WHY, WHY or "")
class Live(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for n in (C, RT, S):
            subprocess.run(["ip", "netns", "add", n], check=True)
            ns(n, "ip", "link", "set", "lo", "up")
        for a, n, b in (("c0", C, "lan0"), ("s0", S, "wan0")):
            subprocess.run(["ip", "link", "add", a, "netns", n, "type", "veth", "peer", "name", b, "netns", RT], check=True, capture_output=True)
        for n, cmds in ((C, ["addr add 10.79.1.2/24 dev c0", "addr add fd79:1::2/64 dev c0 nodad", "link set c0 up", "route add default via 10.79.1.1",
                             "-6 route add default via fd79:1::1"]),
                        (S, ["addr add 10.79.2.2/24 dev s0", "addr add fd79:2::2/64 dev s0 nodad", "link set s0 up", "route add default via 10.79.2.1",
                             "-6 route add default via fd79:2::1"]),
                        (RT, ["addr add 10.79.1.1/24 dev lan0", "addr add fd79:1::1/64 dev lan0 nodad", "link set lan0 up",
                              "addr add 10.79.2.1/24 dev wan0", "addr add fd79:2::1/64 dev wan0 nodad", "link set wan0 up"])):
            for c in cmds:
                r = ns(n, "ip", *c.split())
                assert r.returncode == 0, (c, r.stderr)
        for k in ("net.ipv4.ip_forward=1", "net.ipv6.conf.all.forwarding=1"):
            ns(RT, "sysctl", "-qw", k)
        for dev in ("lan0", "wan0"):
            ns(RT, "tc", "qdisc", "add", "dev", dev, "root", "handle", "1:", "htb", "default", "30")
            for cid in CLASS.values():
                ns(RT, "tc", "class", "add", "dev", dev, "parent", "1:", "classid", cid, "htb", "rate", "100mbit")
        time.sleep(0.5)

    @classmethod
    def tearDownClass(cls):
        for n in (C, RT, S):
            subprocess.run(["ip", "netns", "del", n], capture_output=True)

    def router(self, do):
        r = ns(RT, sys.executable, "-c", ON_ROUTER.format(root=ROOT, cls=CLASS, do=do))
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        return r.stdout

    def classes(self, dev):
        res, cur = {}, None
        for ln in ns(RT, "tc", "-s", "class", "show", "dev", dev).stdout.splitlines():
            if ln.startswith("class htb"):
                cur = ln.split()[2]
            elif "Sent" in ln and cur:
                res[cur] = int(ln.split()[3])
        return res

    def send(self, fam, down, what):
        """what: [(lan port, far port, tos)]; returns {port at the receiver: [packets, [tos...]]} and packets per class."""
        lan, far = A[fam]
        (frm, src), (to, dst) = ((S, far), (C, lan)) if down else ((C, lan), (S, far))
        pairs = [(fp, lp, t) if down else (lp, fp, t) for lp, fp, t in what]
        rx = subprocess.Popen(["ip", "netns", "exec", to, sys.executable, "-c", RECV, dst, str([d for _, d, _ in pairs]), "1.6"],
                              stdout=subprocess.PIPE, text=True)
        self.assertEqual(rx.stdout.readline().strip(), "ready")
        dev = "lan0" if down else "wan0"
        a = self.classes(dev)
        r = ns(frm, sys.executable, "-c", SEND, src, dst, str(pairs))
        self.assertEqual(r.returncode, 0, r.stderr)
        got = {int(k): v for k, v in json.loads(rx.communicate(timeout=20)[0]).items()}
        b = self.classes(dev)
        return got, {c: b[c] - a[c] for c in b}

    def test_every_class_in_both_directions(self):
        flows = {(A[f][0], A[f][1], 17, 6000 + t, 7000 + t): t for f in (4, 6) for t in CLASS if t != 3}
        self.router(f"m.setup(); m.sync({flows!r})")
        for fam in (4, 6):
            for down in (True, False):
                for t in CLASS:
                    got, per = self.send(fam, down, [(6000 + t, 7000 + t, 0x02)])
                    port = (6000 if down else 7000) + t
                    self.assertEqual(got.get(port, [0])[0], 20, (fam, down, t))
                    self.assertGreaterEqual(per[CLASS[t]], 20, (fam, down, t, per))
                    want = DSCP.get(t, 0) << 2 | 2                          # (best effort is not marked: as it was sent)
                    self.assertEqual(got[port][1], [want], (fam, down, t))

    def test_what_nobody_has_decided_yet(self):
        self.router("m.setup()")
        for fam in (4, 6):
            got, per = self.send(fam, True, [(6100, 7100, 0x28)])           # another program's DSCP is left alone
            self.assertGreaterEqual(per["1:30"], 20)
            self.assertEqual(got[6100], [20, [0x28]])
            got, per = self.send(fam, True, [(6101, 7101, 0x01)])           # ECT(1): the low-latency lane from the first packet on
            self.assertGreaterEqual(per["1:35"], 20, per)
            self.assertEqual(got[6101], [20, [0x01]])

    def test_the_routers_own_probes_do_not_wait_in_the_homes_queues(self):
        """Pings, and the names and connections that are asked for where the network lets no ping through: from the watcher of the main line,
        and from the native helper."""
        for dev in ("lan0", "wan0"):
            ns(RT, "tc", "class", "add", "dev", dev, "parent", "1:", "classid", "1:99", "htb", "rate", "1mbit")
        a = self.classes("wan0")
        self.router("m.setup()\nfrom intentqos.failover import DevicePinger\nimport time\nw = DevicePinger('wan0', ['10.79.2.2'])\n"
                    "for _ in range(20):\n    w.send(); time.sleep(0.01)")
        b = self.classes("wan0")
        self.assertGreaterEqual(b["1:99"] - a["1:99"], 60)
        self.assertLess(b["1:30"] - a["1:30"], 5)
        helper = os.path.join(ROOT, "router", "iq-capture")
        if os.path.exists(helper):
            ns(S, "nft", "add table inet t; add chain inet t i { type filter hook input priority 0; }; add rule inet t i meta l4proto icmp drop")
            self.addCleanup(ns, S, "nft", "delete table inet t")
            p = subprocess.Popen(["ip", "netns", "exec", RT, helper, "-P", "-I", "50", "10.79.2.2"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            time.sleep(5.0)
            p.stdin.write("Q\n")
            p.stdin.close()
            self.assertIn(" - -", p.stdout.read(), "refused, which is an answer")
            p.stdout.close()
            p.wait()
            c = self.classes("wan0")
            self.assertGreater(c["1:99"] - b["1:99"], 50)
            self.assertLess(c["1:30"] - b["1:30"], 5)

    def test_a_paused_device(self):
        self.router("m.setup(); m.pause('10.79.1.2', None); m.pause('fd79:1::2', 15)")
        for fam in (4, 6):
            for down in (True, False):
                self.assertEqual(self.send(fam, down, [(6200, 7200, 0)])[0], {}, (fam, down))
        time.sleep(15)
        self.assertEqual(self.send(6, True, [(6200, 7200, 0)])[0][6200][0], 20, "its time is up")
        self.assertEqual(self.send(4, True, [(6200, 7200, 0)])[0], {}, "until somebody lets it on again")
        self.router("m.resume('10.79.1.2')")
        self.assertEqual(self.send(4, True, [(6200, 7200, 0)])[0][6200][0], 20)

    def test_nobody_paused_costs_nothing(self):
        """The drop rules, looked at for every packet, are there only while somebody is paused."""
        rules = lambda: ns(RT, "nft", "list", "chain", "inet", "intentqos", "iq_access").stdout.count(" drop")                 # noqa: E731
        self.router("m.setup()")
        self.assertEqual(rules(), 0)
        self.router("m.pause('10.79.1.77', None); m.pause('10.79.1.78', None); m.resume('10.79.1.77')")
        self.assertEqual(rules(), 4)
        self.router("m.paused = {'10.79.1.78': None}; m.resume('10.79.1.78')")
        self.assertEqual(rules(), 0)

    def test_during_a_test_without_qos(self):
        flows = {(A[4][0], A[4][1], 17, 6001, 7001): 1}
        self.router(f"m.setup(marks=False); m.sync({flows!r}); m.pause('10.79.1.77', None)")
        got, per = self.send(4, True, [(6001, 7001, 0)])
        self.assertEqual(got[6001], [20, [0]])
        self.assertEqual(per["1:10"], 0)


if __name__ == "__main__":
    unittest.main()
