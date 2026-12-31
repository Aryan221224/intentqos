"""What the kernel is told: low-latency flows find their lane before the engine knows them, and no merged super-packet
holds up a call."""
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from intentqos import config as C  # noqa: E402
from intentqos import enforce as E  # noqa: E402
from intentqos.policy import decide  # noqa: E402


def backend(l4s=True, **over):
    cfg = C.load(None, {"interfaces": {"lan": "br-lan", "wan": "wan0"}, "enforce": over})
    with mock.patch.object(E, "can_queue", return_value=l4s):
        return E.HtbBackend("br-lan", "wan0", cfg), cfg


class Rules(unittest.TestCase):
    def ruleset(self, l4s):
        b, cfg = backend(l4s)
        out = []
        with mock.patch.object(E, "run", lambda cmd, inp=None, check=True: out.append(inp or " ".join(cmd)) or ""):
            E.FlowMarker(b, cfg, ["192.168.1.0/24"]).setup()
        return "\n".join(out)

    def test_a_low_latency_flow_goes_to_its_lane_at_its_first_packet(self):
        r = self.ruleset(True)
        self.assertIn("ip ecn ect1 meta mark set 0x51006", r)
        self.assertIn("ip6 ecn ect1 meta mark set 0x51006", r)
        self.assertLess(r.index("@cls4"), r.index("ip ecn ect1"), "what the engine decided comes first")
        self.assertLess(r.index("meta mark vmap"), r.index("ip ecn ect1"))

    def test_not_where_the_kernel_cannot_mark_for_it(self):
        self.assertNotIn("ect1", self.ruleset(False))


class MergedPackets(unittest.TestCase):
    def commands(self, down, up, members=("lan1", "phy0-ap0"), **over):
        b, cfg = backend(True, **over)
        out = []
        with mock.patch.object(E, "run", lambda cmd, inp=None, check=True: out.append(" ".join(cmd)) or ""), \
                mock.patch.object(E, "bridge_ports", lambda dev: list(members) if dev == "br-lan" else []), \
                mock.patch.object(E, "lower_device", lambda dev: "eth0" if dev == "wan0" else None):
            b.setup(decide(cfg, {"down": down, "up": up}, None, []))
            n = len(out)
            b.apply(decide(cfg, {"down": down * 1.05, "up": up}, None, []))
            self.assertFalse([x for x in out[n:] if "gro" in x], "small changes are not worth a command")
            b.teardown()
        return [x for x in out if "gro" in x]

    def test_no_merged_packet_lasts_longer_than_two_milliseconds(self):
        c = self.commands(100000, 20000)
        self.assertIn("ip link set dev wan0 gro_max_size 25000 gro_ipv4_max_size 25000", c, "downloads come in here")
        self.assertIn("ip link set dev eth0 gro_max_size 25000 gro_ipv4_max_size 25000", c)
        self.assertIn("ip link set dev lan1 gro_max_size 5000 gro_ipv4_max_size 5000", c, "uploads here")
        self.assertIn("ip link set dev wan0 gro_max_size 65536 gro_ipv4_max_size 65536", c, "and as it was at the end")

    def test_a_fast_line_is_left_alone_and_a_slow_one_keeps_two_packets(self):
        self.assertFalse([x for x in self.commands(900000, 900000) if "65536" not in x])
        self.assertIn("ip link set dev lan1 gro_max_size 3028 gro_ipv4_max_size 3028", self.commands(8000, 2000))

    def test_can_be_switched_off(self):
        self.assertEqual(self.commands(100000, 20000, gro_ms=0), [])


class Sysfs(unittest.TestCase):
    def test_ports_and_the_card_underneath(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(f"{d}/br-lan/brif/lan1")
            os.makedirs(f"{d}/br-lan/brif/lan2")
            os.makedirs(f"{d}/eth0")
            os.makedirs(f"{d}/eth0.2/lower_eth0")
            self.assertEqual(E.bridge_ports("br-lan", d), ["lan1", "lan2"])
            self.assertEqual(E.bridge_ports("eth0", d), [])
            self.assertEqual(E.lower_device("eth0.2", d), "eth0")
            self.assertIsNone(E.lower_device("eth0", d))


if __name__ == "__main__":
    unittest.main()
