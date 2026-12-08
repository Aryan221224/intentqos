"""Fibre -> 4G failover watcher (intentqos/failover.py): decisions, hold-down, stale routes, IPv6.

No root, no network: routes, carrier, probes and route commands are injected.
"""
from __future__ import annotations

import os
import socket
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from intentqos.failover import OVERRIDE_METRIC, Failover, default_routes, default_routes6  # noqa: E402


def r4(dev, gw, metric):
    g = struct.unpack("<I", socket.inet_aton(gw))[0]
    return f"{dev}\t00000000\t{g:08X}\t0003\t0\t0\t{metric}\t00000000\t0\t0\t0"


def r6(dev, gw, metric, reject=False):
    g = socket.inet_pton(socket.AF_INET6, gw).hex()
    flags = 0x200 if reject else 0x3
    return f"{'0' * 32} 00 {'0' * 32} 00 {g} {metric:08x} 00000001 00000000 {flags:08x} {dev}"


class Net:
    """A fake kernel: default routes per family; `ip route add/del` commands change them."""

    def __init__(self, v6=True, phone_v6=False):
        self.v4 = {("eth0", "192.168.1.1", 10), ("usb0", "192.168.42.129", 20)}
        self.v6 = set()
        if v6:
            self.v6.add(("eth0", "fe80::1", 1024, False))
        if phone_v6:
            self.v6.add(("usb0", "fe80::42", 1024, False))
        self.cmds = []
        self.carrier = True

    def routes(self):
        return "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT\n" + \
            "\n".join(r4(*r) for r in sorted(self.v4))

    def routes6(self):
        return "\n".join(r6(*r) for r in sorted(self.v6))

    def run(self, args):
        self.cmds.append(" ".join(args))
        a = args[1:]
        fam6 = a[0] == "-6"
        if fam6:
            a = a[1:]
        verb, rest = a[1], a[2:]
        reject = rest[0] == "unreachable"
        if reject:
            rest = rest[1:]
        kv = dict(zip(rest[1::2], rest[2::2]))
        metric = int(kv.get("metric", 0))
        table = self.v6 if fam6 else self.v4
        if verb == "add":
            if fam6:
                table.add(("lo" if reject else kv["dev"], kv.get("via", "::"), metric, reject))
            else:
                table.add((kv["dev"], kv["via"], metric))
            return True
        hit = [r for r in table if r[2] == metric and (not fam6 or r[3] == reject)]
        if not hit:
            return False
        table.discard(hit[0])
        return True


class Probe:
    def __init__(self):
        self.last_ok = None
        self.answering = True

    def send(self):
        pass

    def poll(self, now):
        if self.answering:
            self.last_ok = now


def watcher(net, **cfg):
    return Failover({"failover": dict({"interval_s": 1.0, "fail_after_s": 3.0, "recover_after_s": 10.0}, **cfg)},
                    "eth0", lambda *a: None, pinger=Probe(), routes=net.routes, link=lambda d: net.carrier,
                    run=net.run, routes6=net.routes6)


def run_for(f, t0, t1):
    t = t0
    while t <= t1:
        f.tick(t)
        t += 1.0
    return t


class Parsing(unittest.TestCase):
    def test_route_tables(self):
        n = Net(v6=True)
        self.assertEqual([r["dev"] for r in default_routes(n.routes())], ["eth0", "usb0"])
        self.assertEqual(default_routes6(n.routes6())[0]["dev"], "eth0")
        self.assertTrue(default_routes6(r6("lo", "::", 3, reject=True))[0]["reject"])


class Decisions(unittest.TestCase):
    def test_outage_fails_over_after_3_s_and_comes_back_after_10_s_of_answers(self):
        n = Net(v6=False)
        f = watcher(n)
        run_for(f, 0, 5)
        self.assertEqual(f.state, "fibre")
        f.pinger.answering = False
        t = run_for(f, 6, 12)
        self.assertEqual(f.state, "backup")
        self.assertEqual(f.active_dev(), "usb0")
        f.pinger.answering = True
        run_for(f, t, t + 8)
        self.assertEqual(f.state, "backup")               # hold-down: not yet
        run_for(f, t + 9, t + 12)
        self.assertEqual(f.state, "fibre")
        self.assertEqual(f.active_dev(), "eth0")
        self.assertFalse(any(r[2] == OVERRIDE_METRIC for r in n.v4))

    def test_drill_and_no_backup_line(self):
        n = Net(v6=False)
        f = watcher(n)
        run_for(f, 0, 4)
        f.drill(20, now=4.5)
        f.tick(5.0)
        self.assertEqual(f.state, "backup")
        n.v4 = {r for r in n.v4 if r[0] != "usb0" and r[2] != OVERRIDE_METRIC}   # phone unplugged
        f.override = None
        f.tick(6.5)
        self.assertEqual(f.state, "fibre")


class StaleRoutes(unittest.TestCase):
    def test_a_restarted_engine_removes_the_route_a_killed_one_left(self):
        n = Net(v6=True)
        n.v4.add(("usb0", "192.168.42.129", OVERRIDE_METRIC))       # left by a SIGKILLed engine mid-failover
        n.v6.add(("lo", "::", OVERRIDE_METRIC, True))
        self.assertEqual(watcher(n).active_dev(), "usb0")           # the home is stuck on 4G
        f = watcher(n)
        run_for(f, 0, 6)
        self.assertEqual(f.state, "fibre")
        self.assertEqual(f.active_dev(), "eth0")
        self.assertFalse(any(r[2] == OVERRIDE_METRIC for r in n.v4 | {(a, b, c) for a, b, c, _ in n.v6}))


class IPv6(unittest.TestCase):
    def test_ipv6_is_made_unreachable_on_a_phone_without_ipv6_and_restored(self):
        n = Net(v6=True, phone_v6=False)
        f = watcher(n)
        run_for(f, 0, 4)
        f.drill(15, now=4.5)
        f.tick(5.0)
        self.assertEqual(default_routes6(n.routes6())[0]["reject"], True)
        self.assertEqual(f.status(5.0)["ipv6"], "unreachable while on 4G")
        run_for(f, 21, 34)
        self.assertEqual(f.state, "fibre")
        self.assertEqual(default_routes6(n.routes6())[0]["dev"], "eth0")
        self.assertFalse(any(r[3] for r in n.v6))

    def test_ipv6_goes_through_the_phone_when_it_has_ipv6(self):
        n = Net(v6=True, phone_v6=True)
        f = watcher(n)
        run_for(f, 0, 4)
        f.pinger.answering = False
        run_for(f, 5, 10)
        top = default_routes6(n.routes6())[0]
        self.assertEqual((top["dev"], top["metric"], top["reject"]), ("usb0", OVERRIDE_METRIC, False))

    def test_no_ipv6_internet_means_no_ipv6_route_is_touched(self):
        n = Net(v6=False)
        f = watcher(n)
        run_for(f, 0, 4)
        f.pinger.answering = False
        run_for(f, 5, 10)
        self.assertEqual(f.state, "backup")
        self.assertFalse([c for c in n.cmds if " -6 route add" in " " + c])


if __name__ == "__main__":
    unittest.main()
