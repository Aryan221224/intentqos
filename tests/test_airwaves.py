"""The Wi-Fi hop (airwaves.py): whose air is it, a better channel with a way back, more turns for the device that needs them."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from intentqos import airwaves as W  # noqa: E402

DEV = """phy#1
	Interface phy1-ap0
		ifindex 12
		wdev 0x100000002
		addr 20:05:b6:00:00:02
		ssid Kitchen
		type AP
		channel 36 (5180 MHz), width: 80 MHz, center1: 5210 MHz
		txpower 23.00 dBm
phy#0
	Interface phy0-ap0
		ifindex 11
		wdev 0x2
		addr 20:05:b6:00:00:01
		ssid Kitchen
		type AP
		channel 6 (2437 MHz), width: 20 MHz, center1: 2437 MHz
		txpower 20.00 dBm
"""
SURVEY = """Survey data from phy0-ap0
	frequency:			2412 MHz
	noise:				-92 dBm
	channel active time:		100 ms
	channel busy time:		12 ms
	channel receive time:		10 ms
	channel transmit time:		0 ms
Survey data from phy0-ap0
	frequency:			2437 MHz [in use]
	noise:				-90 dBm
	channel active time:		{a} ms
	channel busy time:		{b} ms
	channel receive time:		{r} ms
	channel BSS receive time:	{o} ms
	channel transmit time:		{t} ms
Survey data from phy0-ap0
	frequency:			2462 MHz
	noise:				-91 dBm
	channel active time:		100 ms
	channel busy time:		60 ms
	channel receive time:		55 ms
	channel transmit time:		0 ms
"""
SCAN = """BSS aa:00:00:00:00:01(on phy0-ap0)
	freq: 2437
	signal: -48.00 dBm
	SSID: Neighbour 1
BSS aa:00:00:00:00:02(on phy0-ap0)
	freq: 2437.0
	signal: -55.00 dBm
	SSID: Neighbour 2
BSS aa:00:00:00:00:03(on phy0-ap0)
	freq: 2462
	signal: -50.00 dBm
	SSID: Neighbour 3
BSS aa:00:00:00:00:04(on phy0-ap0)
	freq: 2412
	signal: -84.00 dBm
	SSID: far away
"""


class Air:
    """A pretend radio that answers `iw` and `ubus` and remembers what it was told."""

    def __init__(self, foreign=0.6, fair=True):
        self.fair = fair
        self.t, self.ms, self.cmds, self.freq, self.foreign, self.after, self.stations = 0.0, 0, [], 2437, foreign, 0.05, 3

    def run(self, cmd):
        c = " ".join(cmd)
        self.cmds.append(c)
        if c == "iw list":
            return "Supported extended features:\n\t\t* [ RRM ]: RRM\n" + ("\t\t* [ AIRTIME_FAIRNESS ]: airtime fairness scheduling\n" if self.fair else "")
        if c == "iw dev":
            ch = {2437: 6, 2412: 1, 2462: 11}[self.freq]
            return DEV.replace("channel 6 (2437 MHz), width: 20 MHz, center1: 2437", f"channel {ch} ({self.freq} MHz), width: 20 MHz, center1: {self.freq}")
        if c.endswith("survey dump"):
            if "phy1" in c:
                return ""
            self.ms += 10000
            f = self.foreign if self.freq == 2437 else self.after
            x = SURVEY.format(a=self.ms, b=int(self.ms * (f + 0.2)), r=int(self.ms * (f + 0.1)), o=int(self.ms * 0.1), t=int(self.ms * 0.1))
            return x if self.freq == 2437 else x.replace(" [in use]", "").replace(f"{self.freq} MHz\n", f"{self.freq} MHz [in use]\n", 1).replace(
                "channel active time:		100 ms\n	channel busy time:		12 ms", f"channel active time: {self.ms} ms\n channel busy time: {int(self.ms * (f + 0.1))} ms", 1)
        if " scan" in c:
            return SCAN
        if "station dump" in c:
            return "".join(f"Station 02:00:00:00:00:{i:02x} (on phy0-ap0)\n\tsignal: -50 dBm\n" for i in range(self.stations))
        if "switch_chan" in c:
            self.freq = int(c.split('"freq": ')[1].split(",")[0].rstrip("}"))
            return ""
        return ""


def control(air, quiet=True, **cfg):
    log = []
    c = W.AirControl({"wifi": {"control": True, **cfg}}, emit=lambda k, m, lv="info": log.append(m), run=air.run, quiet=lambda: quiet)
    c.log = log
    return c


def hours(c, n, start=0.0):
    t = start
    while t < start + n * 3600:
        c.step(t)
        t += 30.0
    return t


class Reading(unittest.TestCase):
    def test_radios_and_whose_air_it_is(self):
        r = W.radios(DEV)
        self.assertEqual([(x["iface"], x["channel"], x["width"], x["band"]) for x in r], [("phy1-ap0", 36, 80, 5), ("phy0-ap0", 6, 20, 2)])
        s = W.survey(SURVEY.format(a=1000, b=800, r=700, o=100, t=100))
        self.assertEqual(s[2437]["in_use"], True)
        self.assertAlmostEqual(W.foreign_share({"active": 0, "busy": 0, "rx": 0, "own": 0, "tx": 0}, s[2437]), 0.6)

    def test_neighbours(self):
        n = W.neighbours(SCAN)
        self.assertEqual([(x["freq"], x["signal"]) for x in n][:2], [(2437, -48.0), (2437, -55.0)])


class Channel(unittest.TestCase):
    def test_a_crowded_channel_is_left_when_nobody_needs_the_wifi(self):
        air = Air()
        c = control(air)
        hours(c, 3)
        self.assertEqual(air.freq, 2412, [x for x in air.cmds if "switch" in x or "scan" in x])
        self.assertTrue(any("channel 6 to 1" in m for m in c.log), c.log)
        r = c.report()["radios"]
        self.assertEqual([(x["band"], x["channel"]) for x in r], [(5, 36), (2, 1)])

    def test_never_during_a_call(self):
        air = Air()
        hours(control(air, quiet=False), 5)
        self.assertEqual(air.freq, 2437)
        self.assertFalse([x for x in air.cmds if " scan" in x], "looking around also interrupts")

    def test_a_channel_that_turns_out_worse_is_left_again_and_not_tried_for_a_day(self):
        air = Air()
        air.after = 0.8
        c = control(air)
        hours(c, 10)
        self.assertEqual(air.freq, 2437)
        self.assertEqual(sum("switch_chan" in x for x in air.cmds), 2, "there and back, once")

    def test_a_good_channel_is_left_alone(self):
        air = Air(foreign=0.1)
        hours(control(air), 24)
        self.assertFalse([x for x in air.cmds if "switch_chan" in x or " scan" in x])

    def test_off_unless_switched_on(self):
        air = Air()
        c = control(air, control=False)
        hours(c, 3)
        self.assertEqual(air.freq, 2437)
        self.assertTrue(c.report()["radios"], "but it still measures")

    def test_radar_channels_are_never_chosen(self):
        self.assertEqual(W.choices(5, 80), [36, 149])
        self.assertEqual(W.choices(2, 20), [1, 6, 11])


class Turns(unittest.TestCase):
    def test_a_radio_that_cannot_give_turns_is_not_asked(self):
        """(seen on an OpenWrt router with simulated radios: the kernel answers "not supported" to every request)"""
        air = Air(fair=False)
        c = control(air)
        c.step(0.0)
        c.weights({"02:00:00:00:00:01": "boost"})
        self.assertFalse([x for x in air.cmds if "airtime_weight" in x])
        self.assertFalse(c.report()["turns"])
        self.assertTrue(control(Air()).turns)

    def test_the_boosted_device_gets_more_airtime_and_gives_it_back(self):
        air = Air()
        c = control(air)
        c.step(0.0)
        c.weights({"02:00:00:00:00:01": "boost", "02:00:00:00:00:02": "call", "02:00:00:00:00:77": "call"})
        sets = [x for x in air.cmds if "airtime_weight" in x]
        self.assertEqual(sets, ["iw dev phy0-ap0 station set 02:00:00:00:00:01 airtime_weight 1024", "iw dev phy0-ap0 station set 02:00:00:00:00:02 airtime_weight 512"])
        c.weights({"02:00:00:00:00:01": "boost", "02:00:00:00:00:02": "call"})
        self.assertEqual(len([x for x in air.cmds if "airtime_weight" in x]), 2, "only changes are sent")
        c.weights({})
        self.assertEqual([x for x in air.cmds if "airtime_weight" in x][2:], ["iw dev phy0-ap0 station set 02:00:00:00:00:01 airtime_weight 256",
                                                                              "iw dev phy0-ap0 station set 02:00:00:00:00:02 airtime_weight 256"])


class BetterBand(unittest.TestCase):
    def test_a_device_in_a_call_near_the_router_is_asked_to_use_the_fast_band(self):
        air = Air()
        air.near, base = True, air.run

        def run(cmd):
            c = " ".join(cmd)
            if c.startswith("ubus -v list"):
                return '"bss_transition_request":{"addr":"String"}'
            if "rrm_nr_get_own" in c:
                return '{"value":["20:05:b6:00:00:02","Kitchen","2005b6000002af010000802a0903022aff"]}'
            return base(cmd)
        c = W.AirControl({"wifi": {}}, emit=lambda *a: None, run=run)
        c.step(0.0)
        c.steer({"02:00:00:00:00:01": "call"}, 0.0)
        c.steer({"02:00:00:00:00:01": "call"}, 60.0)
        asked = [x for x in air.cmds if "bss_transition_request" in x]
        self.assertEqual(len(asked), 1, "once a day")
        self.assertIn("02:00:00:00:00:01", asked[0])
        self.assertIn("2005b6000002af01", asked[0])
        self.assertEqual(c.asked, {"02:00:00:00:00:01": 0.0})

    def test_not_when_the_service_cannot_or_the_signal_is_weak(self):
        air = Air()
        c = W.AirControl({"wifi": {}}, emit=lambda *a: None, run=air.run)
        c.step(0.0)
        c.steer({"02:00:00:00:00:01": "call"}, 0.0)
        self.assertEqual(c.asked, {})


UCI = """wireless.radio0=wifi-device
wireless.radio0.band='2g'
wireless.radio0.channel='6'
wireless.default_radio0=wifi-iface
wireless.default_radio0.device='radio0'
wireless.default_radio0.mode='ap'
wireless.default_radio0.ssid='Kitchen'
wireless.default_radio0.encryption='psk2'
wireless.default_radio0.key='old secret'
wireless.radio1=wifi-device
wireless.radio1.band='5g'
wireless.default_radio1=wifi-iface
wireless.default_radio1.device='radio1'
wireless.default_radio1.mode='ap'
wireless.default_radio1.ssid='Kitchen'
wireless.default_radio1.encryption='none'
"""


class NameAndPassword(unittest.TestCase):
    def setUp(self):
        self.cmds = []
        self.w = W.WifiSettings(emit=lambda k, m, lv="info": self.cmds.append(m), run=lambda c: self.cmds.append(" ".join(c)) or (UCI if c[:3] == ["uci", "-q", "show"] else ""))

    def test_the_password_is_never_shown(self):
        r = self.w.read()
        self.assertEqual([(x["band"], x["ssid"], x["password_set"]) for x in r], [("2.4 GHz", "Kitchen", True), ("5 GHz", "Kitchen", False)])
        self.assertNotIn("old secret", str(r))

    def test_a_change_must_be_confirmed_or_it_is_undone(self):
        r = self.w.change({"ssid": "Asha's home", "password": "a new secret"}, 100.0)
        self.assertEqual((r["ok"], r["confirm_within_s"]), (True, 180))
        self.assertIn("uci set wireless.default_radio0.ssid=Asha's home", self.cmds)
        self.assertIn("uci set wireless.default_radio1.encryption=psk2", self.cmds, "an open network gets a real password")
        self.assertIn("wifi reload", self.cmds)
        self.cmds.clear()
        self.w.step(150.0)
        self.assertEqual(self.cmds, [])
        self.w.step(281.0)
        self.assertIn("uci set wireless.default_radio0.ssid=Kitchen", self.cmds)
        self.assertIn("uci set wireless.default_radio0.key=old secret", self.cmds)
        self.assertIn("uci set wireless.default_radio1.encryption=none", self.cmds)
        self.assertFalse(any("a new secret" in x for x in self.cmds))

    def test_a_slow_reload_is_not_cut_off(self):
        done = []
        old, W.run_script = W.run_script, lambda cmd, wait=15: done.append(cmd) or True
        try:
            self.assertEqual(W._run(["wifi", "reload"]), "")
        finally:
            W.run_script = old
        self.assertEqual(done, [["wifi", "reload"]])

    def test_confirmed_changes_stay(self):
        self.w.change({"ssid": "Asha's home"}, 100.0)
        self.assertTrue(self.w.confirm())
        self.cmds.clear()
        self.w.step(1000.0)
        self.assertEqual(self.cmds, [])

    def test_only_sensible_values(self):
        for bad in ({"ssid": ""}, {"ssid": "x" * 33}, {"password": "short"}, {"password": "x" * 64}, {"ssid": "a\nb"}, {}):
            with self.assertRaises(ValueError):
                self.w.change(bad, 0.0)

    def test_the_log_never_holds_the_password(self):
        self.w.change({"password": "a new secret"}, 100.0)
        self.assertFalse([x for x in self.cmds if "a new secret" in x and not x.startswith("uci set")])


if __name__ == "__main__":
    unittest.main()
