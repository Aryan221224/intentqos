"""Fibre -> 4G failover watcher (intentqos/failover.py): routes, thresholds, hold-down, drill, no backup line."""
import socket
import struct
import unittest

from intentqos.failover import OVERRIDE_METRIC, Failover, default_routes

HDR = "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT\n"


def row(dev, gw, metric, dest="00000000", mask="00000000", flags="0003"):
    g = "%08X" % struct.unpack("<I", socket.inet_aton(gw))[0]
    return f"{dev}\t{dest}\t{g}\t{flags}\t0\t0\t{metric}\t{mask}\t0\t0\t0\n"


class Net:
    """A fake kernel: default routes, the fibre link, and `ip route add/del` acting on them."""

    def __init__(self):
        self.routes = [("wan", "192.168.1.1", 10)]
        self.link_up = True
        self.cmds = []

    def text(self):
        return HDR + "".join(row(*r) for r in self.routes) + row("br-lan", "0.0.0.0", 0, "0032A8C0", "00FFFFFF", "0001")

    def run(self, args):
        self.cmds.append(args)
        if "-6" in args:
            return False                # no IPv6 in this fake home
        if "dev" not in args:           # `ip route del default metric N`: the stale-route clean-up at start
            m = int(args[args.index("metric") + 1])
            hit = next((r for r in self.routes if r[2] == m), None)
            if hit:
                self.routes.remove(hit)
            return hit is not None
        dev, gw, metric = args[args.index("dev") + 1], args[args.index("via") + 1], int(args[args.index("metric") + 1])
        if args[2] == "add":
            self.routes.append((dev, gw, metric))
        elif (dev, gw, metric) in self.routes:
            self.routes.remove((dev, gw, metric))
        else:
            return False                # like `ip route del` for a route the kernel already dropped
        return True


class Pinger:
    def __init__(self):
        self.answer = True
        self.last_ok = None
        self.now = 0.0

    def send(self):
        if self.answer:
            self.last_ok = self.now

    def poll(self, now):
        self.now = now

    def close(self):
        pass


class FarPinger(Pinger):
    """Its answers take 20 ms, as on a real line: they are there at the next look."""

    def __init__(self):
        super().__init__()
        self.due = []

    def send(self):
        if self.answer:
            self.due.append(self.now + 0.02)

    def poll(self, now):
        self.now = now
        if any(t <= now for t in self.due):
            self.last_ok = now
        self.due = [t for t in self.due if t > now]


def make(png=None):
    net, png, events = Net(), png or Pinger(), []
    fo = Failover({"failover": {}}, "wan", lambda *a: events.append(a), pinger=png, routes=net.text,
                  link=lambda d: net.link_up, run=net.run)
    return fo, net, png, events


def run_for(fo, start, seconds, step=1.0):
    t = start
    while t < start + seconds:
        fo.tick(t)
        t += step
    return t


class Watcher(unittest.TestCase):
    def test_default_routes_parses_and_sorts(self):
        rts = default_routes(HDR + row("usb0", "192.168.42.129", 20) + row("wan", "192.168.1.1", 10)
                             + row("br-lan", "0.0.0.0", 0, "0032A8C0", "00FFFFFF", "0001"))
        assert [(r["dev"], r["gw"], r["metric"]) for r in rts] == [("wan", "192.168.1.1", 10), ("usb0", "192.168.42.129", 20)]

    def test_no_backup_line_does_nothing(self):
        fo, net, png, _ = make()
        png.answer = False
        run_for(fo, 0, 20)
        assert fo.state == "fibre" and fo.active_dev() == "wan"
        assert not any("add" in c for c in net.cmds)          # only the stale-route clean-up at start, nothing added

    def test_fails_over_after_three_seconds_and_back_after_hold_down(self):
        fo, net, png, events = make()
        net.routes.append(("usb0", "192.168.42.129", 20))
        t = run_for(fo, 0, 5)
        assert fo.state == "fibre" and fo.active_dev() == "wan"
        png.answer = False
        t = run_for(fo, t, 3)
        assert fo.state == "fibre"                          # 3 s of silence not yet over
        t = run_for(fo, t, 2)
        assert fo.state == "backup" and fo.active_dev() == "usb0"
        assert ("usb0", "192.168.42.129", OVERRIDE_METRIC) in net.routes
        png.answer = True
        t = run_for(fo, t, 9)
        assert fo.state == "backup"                         # hold-down: 10 s of answers needed
        t = run_for(fo, t, 3)
        assert fo.state == "fibre" and fo.active_dev() == "wan"
        assert all(r[2] != OVERRIDE_METRIC for r in net.routes)
        assert any("4G backup" in e[1] for e in events) and any("back on the fibre" in e[1] for e in events)

    def test_link_down_counts_at_once_and_a_replug_waits_for_the_hold_down(self):
        fo, net, png, _ = make()
        net.routes.append(("usb0", "192.168.42.129", 20))
        t = run_for(fo, 0, 5)
        net.routes = [r for r in net.routes if r[0] != "wan"]   # cable pulled: netifd removes the fibre route
        net.link_up = False
        png.answer = False
        fo.tick(t)
        assert fo.state == "backup" and fo.active_dev() == "usb0"
        net.routes.append(("wan", "192.168.1.1", 10))           # cable back in: netifd restores the fibre's route
        net.link_up = True
        png.answer = True
        t = run_for(fo, t + 1, 5)
        assert fo.state == "backup" and fo.active_dev() == "usb0"   # still on 4G: the fibre has to prove itself
        t = run_for(fo, t, 7)
        assert fo.state == "fibre" and fo.active_dev() == "wan"

    def test_a_full_line_is_not_a_dead_one(self):
        """One question a second is lost easily while a test without QoS fills the line or the router: the home was sent to the phone for ten
        seconds. The engine's delay probes go the same way, ten times as often. When they are answered, the line lives."""
        fo, net, png, _ = make()
        net.routes.append(("usb0", "192.168.42.129", 20))
        t = run_for(fo, 0, 5)
        png.answer = False
        for _ in range(12):
            fo.heard = t - 0.3
            t = run_for(fo, t, 1)
        assert fo.state == "fibre" and fo.status(t)["fibre"]["answering"]
        t = run_for(fo, t, 5)                                   # now they are silent as well
        assert fo.state == "backup"
        fo.heard = None                                         # (the engine's probes go through the phone now)
        t = run_for(fo, t, 20)
        assert fo.state == "backup"

    def test_an_engine_that_stood_still_says_nothing_about_the_line(self):
        """While the engine itself stood still for some seconds (a processor with too much to do, a program that took long) nobody asked, so
        nobody answered: the home was sent to the phone's 4G for that, with the fibre fine."""
        fo, net, png, events = make(FarPinger())
        net.routes.append(("usb0", "192.168.42.129", 20))
        t = 0.0
        for k, stood in enumerate((3.3, 3.3, 3.3, 3.3, 3.3, 20.0)):
            t = run_for(fo, t, 5 + 0.2 * k, step=0.2) + stood
            fo.heard = t - stood - 0.1                          # (what the helper heard meanwhile is read after this look)
        t = run_for(fo, t, 5, step=0.2)
        assert events == [] and fo.state == "fibre"
        fo.heard = None
        png.answer = False                                      # a line that dies is still noticed, also by an engine that is always late
        t = run_for(fo, t, 12, step=2.0)
        assert fo.state == "backup"

    def test_what_answered_on_the_old_line_says_nothing_about_a_new_one(self):
        fo, net, png, _ = make()
        asked = []
        png.forget = lambda: asked.append(fo._t)
        net.routes.append(("usb0", "192.168.42.129", 20))
        t = run_for(fo, 0, 5)
        assert asked == []
        net.routes[0] = ("wan", "10.20.0.1", 10)                # the router was carried to another network
        t = run_for(fo, t, 5)
        assert len(asked) == 1
        net.link_up = False
        t = run_for(fo, t, 5)
        net.link_up = True
        run_for(fo, t, 5)
        assert len(asked) == 2                                  # or its cable was put into another box

    def test_drill_forces_backup_then_ends(self):
        fo, net, png, _ = make()
        net.routes.append(("usb0", "192.168.42.129", 20))
        t = run_for(fo, 0, 5)
        fo.drill(30, now=t)
        fo.tick(t)
        assert fo.state == "backup" and fo.active_dev() == "usb0"
        t = run_for(fo, t + 1, 31)
        assert fo.drill_until is None
        t = run_for(fo, t, 11)
        assert fo.state == "fibre" and fo.active_dev() == "wan"

    def test_drill_is_bounded_and_zero_ends_it(self):
        fo, *_ = make()
        s = fo.drill(10_000, now=0)
        assert s["drill_s_left"] == 300.0
        fo.drill(0, now=1)
        assert fo.drill_until is None

    def test_phone_unplugged_while_on_backup_returns_to_fibre(self):
        fo, net, png, _ = make()
        net.routes.append(("usb0", "192.168.42.129", 20))
        t = run_for(fo, 0, 5)
        png.answer = False
        t = run_for(fo, t, 6)
        assert fo.state == "backup"
        net.routes = [r for r in net.routes if r[0] != "usb0"]  # phone unplugged: its routes go
        fo.tick(t + 1)
        assert fo.state == "fibre" and fo.active_dev() == "wan" and fo.override is None

    def test_grace_after_start_no_false_failover(self):
        fo, net, png, _ = make()
        net.routes.append(("usb0", "192.168.42.129", 20))
        png.answer = False
        fo.tick(0)
        fo.tick(1)
        assert fo.state == "fibre"


if __name__ == "__main__":
    unittest.main()
