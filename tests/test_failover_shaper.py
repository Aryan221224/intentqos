"""The upload shaper follows the active line (fibre <-> the phone's 4G): enforce.Backend.move_up, Enforcer.switch_up."""
import unittest
from unittest import mock

from intentqos import config as C
from intentqos import enforce as E


class Marker:
    offload_ok = False

    def __init__(self):
        self.setups = 0

    def setup(self):
        self.setups += 1


def plan(down=90000.0, up=18000.0):
    return {d: {"rate": r, "guarantee": {}} for d, r in (("down", down), ("up", up))}


class FollowsTheLine(unittest.TestCase):
    def patch(self, where, name, value):
        p = mock.patch.object(where, name, value)
        p.start()
        self.addCleanup(p.stop)

    def test_cake_upload_moves_to_the_backup_line(self):
        cmds = []
        self.patch(E, "run", lambda cmd, inp=None, check=True: cmds.append(cmd) or "")
        cfg = C.load(None)
        be = E.CakeBackend("br-lan", "eth0", cfg, {"down": "cake", "up": "cake_mq"})
        events = []
        enf = E.Enforcer(be, Marker(), lambda *a: events.append(a))
        enf.applied = plan()
        old = enf.switch_up("usb0")
        assert old == "eth0" and be.wan == "usb0" and be.devs == {"down": "br-lan", "up": "usb0"}
        assert be.kinds["up"] == "cake"                                       # one queue on the phone's line
        assert ["tc", "qdisc", "del", "dev", "eth0", "root"] in cmds          # the old line is left unshaped
        replaced = [c for c in cmds if c[:3] == ["tc", "qdisc", "replace"]]
        assert {c[4] for c in replaced} == {"br-lan", "usb0"}                  # tree rebuilt, upload on usb0
        assert any("upload shaping moved from eth0 to usb0" in e[1] for e in events)

    def test_during_a_no_qos_window_only_the_device_changes(self):
        cmds = []
        self.patch(E, "run", lambda cmd, inp=None, check=True: cmds.append(cmd) or "")
        cfg = C.load(None)
        be = E.CakeBackend("br-lan", "eth0", cfg)
        enf = E.Enforcer(be, Marker(), lambda *a: None)
        enf.applied = plan()
        enf.switch_up("usb0", shaping=False)
        assert be.devs["up"] == "usb0"
        assert not [c for c in cmds if c[:3] == ["tc", "qdisc", "replace"]]

    def test_htb_forgets_the_old_lines_leaf_sizes(self):
        self.patch(E, "run", lambda cmd, inp=None, check=True: "")
        self.patch(E, "can_queue", lambda kind: False)
        cfg = C.load(None)
        be = E.HtbBackend("br-lan", "eth0", cfg)
        be._leaf_limits = {"up": {1: 5000}, "down": {1: 9000}}
        be.move_up("usb0")
        assert "up" not in be._leaf_limits and be._leaf_limits["down"] == {1: 9000} and be.devs["up"] == "usb0"


if __name__ == "__main__":
    unittest.main()
