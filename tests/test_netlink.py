"""The kernel's answers read directly (netlink.py): the queues' counters with one question, Wi-Fi stations without `iw`."""
import os
import struct
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from intentqos import config as C  # noqa: E402
from intentqos import enforce as E  # noqa: E402
from intentqos import netlink as N  # noqa: E402


def attr(t, b):
    return struct.pack("HH", 4 + len(b), t) + b + b"\0" * (-len(b) % 4)


def msg(ty, body, seq=1, flags=2):
    return struct.pack("IHHII", 16 + len(body), ty, flags, seq, 0) + body


DONE = msg(3, struct.pack("i", 0))


def qdisc(idx, major, kind, by, pk, drops=0, backlog=0, qlen=0, delay_us=None, marks=0, parent=0x10010):
    app = b""
    if kind == "cake":
        tin = attr(3, struct.pack("Q", by)) + attr(8, struct.pack("I", marks)) + attr(18, struct.pack("I", 2 * (delay_us or 0))) + attr(19, struct.pack("I", delay_us or 0))
        app = attr(4, attr(3, b"\1\0\0\0") + attr(10, attr(1, tin)))
    if kind == "fq_codel":
        app = attr(4, struct.pack("9I", 0, 1514, 0, marks, 0, 0, 0, 0, 0))
    st = attr(1, struct.pack("QI", by, pk) + b"\0" * 4) + attr(3, struct.pack("5I", qlen, backlog, drops, 0, 0)) + app
    return msg(36, struct.pack("BBHiIII", 0, 0, 0, idx, major << 16, parent, 2) + attr(1, kind.encode() + b"\0") + attr(2, b"\7" * 200) + attr(7, st))


class Kernel:
    """Answers like a router with two shaped devices among others."""
    def __init__(self):
        self.asked, self.opened, self.index, self.broken, self.queue = [], 0, {"br-lan": 7, "eth0": 2}, False, []
        self.by = {7: 1000, 2: 500}

    def socket(self, *a):
        self.opened += 1
        return self

    def setsockopt(self, *a): pass
    def close(self): self.queue = []
    def bind(self, a): pass

    def send(self, data):
        _ln, ty, _fl, seq, _pid = struct.unpack_from("IHHII", data)
        self.asked.append(ty)
        if self.broken:
            raise OSError("no buffer space")
        out = [msg(36, struct.pack("BBHiIII", 0, 0, 0, 1, 0, 0xFFFFFFFF, 2) + attr(1, b"noqueue\0"))]
        for dev, idx in self.index.items():
            b = self.by.get(idx, 0)
            out.append(qdisc(idx, 1, "htb", 8 * b, 80, parent=0xFFFFFFFF))
            for c in E.HTB_CLASSID.values():
                kind = "cake" if c in (25, 30, 40) else "fq_codel"
                out.append(qdisc(idx, int(str(c), 16), kind, b, 10, drops=c if dev == "eth0" else 0, backlog=3000 if c == 40 else 0, qlen=2 if c == 40 else 0,
                                 delay_us=4200 if c == 40 else 0, marks=5))
        mid = len(out) // 2                                   # in two parts, as the kernel does
        self.queue = [b"".join(out[:mid]), b"".join(out[mid:]), DONE]
        return len(data)

    def recv(self, n):
        return self.queue.pop(0)

    def recv_into(self, buf):
        d = self.recv(len(buf))
        buf[:len(d)] = d
        return len(d)


class Counters(unittest.TestCase):
    def setUp(self):
        self.k = Kernel()
        for p in (mock.patch.object(N.socket, "socket", self.k.socket), mock.patch.object(N.socket, "if_nametoindex", lambda d: self.k.index[d]),
                  mock.patch.object(E, "can_queue", lambda kind: True)):
            p.start()
            self.addCleanup(p.stop)
        self.b = E.HtbBackend("br-lan", "eth0", C.load(None))

    def test_everything_the_engine_needs_with_one_question(self):
        s = self.b.stats()
        self.assertEqual(self.k.asked, [38], "one dump holds the queues of all devices")
        self.assertEqual(set(s["down"]["tins"]), set(E.TIN_NAMES.values()))
        self.assertEqual(s["down"]["total"]["bytes"], 1000 * len(E.HTB_CLASSID))
        bulk = s["down"]["tins"]["bulk"]
        self.assertEqual((bulk["bytes"], bulk["packets"], bulk["backlog"], bulk["qlen"], bulk["avg_delay_us"], bulk["ecn_mark"]), (1000, 10, 3000, 2, 4200, 5))
        self.assertEqual(s["up"]["tins"]["bulk"]["drops"], 40)
        self.assertEqual(s["down"]["tins"]["voice"]["ecn_mark"], 5)
        self.assertNotIn("avg_delay_us", s["down"]["tins"]["voice"], "fq_codel does not say how long packets waited")

    def test_the_socket_stays_open(self):
        for _ in range(20):
            self.b.stats()
        self.assertEqual(self.k.opened, 1)

    def test_a_device_that_was_made_again_is_found_again(self):
        self.b.stats()
        self.k.index["eth0"], self.k.by[31] = 31, 77                              # a PPPoE line reconnected
        self.b.stats()
        self.assertEqual(self.b.stats()["up"]["tins"]["web" if "web" in E.TIN_NAMES.values() else "besteffort"]["bytes"], 77)

    def test_when_the_question_fails_the_old_way_answers(self):
        self.b.stats()
        self.k.broken = True
        with mock.patch.object(self.b, "stats_slowly", lambda: {"slow": True}):
            self.assertEqual(self.b.stats(), {"slow": True})
        self.k.broken = False
        self.assertIn("down", self.b.stats())
        self.assertEqual(self.k.opened, 2, "with a new socket")


def genl(cmd, attrs):
    return msg(28, struct.pack("BBH", cmd, 1, 0) + attrs)


class Wifi(unittest.TestCase):
    MAC = bytes.fromhex("02aabbccdd01")

    def setUp(self):
        self.asked = []
        sta = attr(6, self.MAC) + attr(21, attr(7, struct.pack("b", -61)) + attr(8, attr(5, struct.pack("I", 8667)) + attr(1, struct.pack("H", 8667))) + attr(10, struct.pack("I", 2000)) +
                                       attr(11, struct.pack("I", 300)) + attr(12, struct.pack("I", 2)) + attr(14, attr(5, struct.pack("I", 600))) + attr(27, struct.pack("I", 410000)))

        class S:
            q: list = []
            def setsockopt(s, *a): pass
            def bind(s, a): pass
            def close(s): pass

            def send(s, d):
                ty, cmd = struct.unpack_from("H", d, 4)[0], d[16]
                self.asked.append((ty, cmd))
                if ty == 16:
                    s.q = [msg(16, struct.pack("BBH", 1, 2, 0) + attr(1, struct.pack("H", 28)) + attr(2, b"nl80211\0"), flags=0)]
                elif cmd == 5:
                    s.q = [genl(7, attr(3, struct.pack("I", 9)) + attr(4, b"phy0-ap0\0") + attr(5, struct.pack("I", 3))) +
                           genl(7, attr(3, struct.pack("I", 11)) + attr(4, b"sta0\0") + attr(5, struct.pack("I", 2))), DONE]
                else:
                    idx = struct.unpack_from("I", d, 24)[0]
                    s.q = [genl(19, attr(3, struct.pack("I", idx)) + sta), DONE]

            def recv(s, n): return s.q.pop(0)
        p = mock.patch.object(N.socket, "socket", lambda *a: S())
        p.start()
        self.addCleanup(p.stop)

    def test_the_stations_of_every_access_point(self):
        w = N.Wireless()
        st = w.stations()
        self.assertEqual(list(st), ["02:aa:bb:cc:dd:01"])
        x = st["02:aa:bb:cc:dd:01"]
        self.assertEqual((x["iface"], x["signal_dbm"], x["tx_mbit"], x["rx_mbit"], x["expected_mbit"], x["tx_packets"], x["tx_failed"], x["retry_pct"]),
                         ("phy0-ap0", -61.0, 866.7, 60.0, 410.0, 2000, 2, 15.0))
        self.assertEqual([c for t, c in self.asked if t == 28].count(17), 1, "only access points are asked for their stations")
        n = len(self.asked)
        w.stations()
        self.assertEqual(len(self.asked) - n, 2, "the family is asked for once")

    def test_no_wifi_at_all(self):
        with mock.patch.object(N.socket, "socket", mock.Mock(side_effect=OSError("no such family"))):
            self.assertIsNone(N.Wireless().stations())


class StationReadings(unittest.TestCase):
    def test_the_engine_never_waits_for_a_program(self):
        import threading
        import time
        import types
        from intentqos import wifi as W
        go, by = threading.Event(), []

        def run(cmd, **kw):
            by.append(threading.current_thread() is threading.main_thread())
            go.wait(3)
            out = "Interface phy0-ap0" if cmd[-1] == "dev" else "Station 02:aa:bb:cc:dd:01 (on phy0-ap0)\n\tsignal: -50 dBm\n"
            return types.SimpleNamespace(stdout=out)
        s = W.Stations()
        s.iw, s.wireless = "/usr/sbin/iw", mock.Mock(stations=lambda: None)
        with mock.patch.object(W.subprocess, "run", run):
            t = time.monotonic()
            self.assertEqual(s.refresh(), {})
            self.assertLess(time.monotonic() - t, 0.5)
            go.set()
            for _ in range(100):
                if s.data:
                    break
                time.sleep(0.02)
        self.assertEqual(s.data["02:aa:bb:cc:dd:01"]["signal_dbm"], -50.0)
        self.assertNotIn(True, by)

    def test_over_netlink_it_is_read_at_once(self):
        from intentqos import wifi as W
        s = W.Stations()
        s.wireless = mock.Mock(stations=lambda: {"aa": {"iface": "x"}})
        self.assertEqual(s.refresh(), {"aa": {"iface": "x"}})


if __name__ == "__main__":
    unittest.main()
