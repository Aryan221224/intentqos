"""Self-healing: compare how the router should be with how it is, repair the difference, check that it helped.

Every few seconds the healer looks at a short list of facts (is our shaping still in place, does DNS answer, is the
internet reachable, is every Wi-Fi radio on, ...). A fault that lasts is repaired with the gentlest step first; after
the step it waits, looks again and writes down what came of it. When the steps run out, it stops and says in plain
words what a person has to do. Three rules keep it from doing harm:

* a repair that would interrupt somebody's call or game waits until it is over (unless nothing works anyway),
* no fault is worked on more than once per hour after its steps are used up: it never loops,
* what software cannot fix (a damaged cable, no signal from the provider) is said, not tried.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass
class Step:
    do: str                      # name of the action
    said: str                    # what is written in the log
    settle_s: float = 30.0       # look again after this long


@dataclass
class Fault:
    key: str
    when: object                 # facts -> description or None
    steps: list
    advice: str
    patience: int = 3            # so many looks in a row before anything is done
    gentle: bool = True          # False: it interrupts traffic for a moment
    rest_s: float = 3600.0       # leave it alone for this long once the steps are used up


def _is(k, v, text):
    return lambda f: text if f.get(k) is v else None


FAULTS = [
    Fault("shaping", _is("shaping_ok", False, "the traffic shaping was removed by another program"),
          [Step("restore_shaping", "put the shaping back", 5)], "Another program on the router keeps removing the shaping: see the event log.", patience=1, rest_s=30.0),
    Fault("dns", lambda f: "name lookups do not answer" if f.get("dns_ok") is False and f.get("internet") else None,
          [Step("restart_dns", "restarted the DNS service", 20), Step("other_dns", "asked other DNS servers (1.1.1.1 and 9.9.9.9)", 20)],
          "Name lookups still fail: call your provider, or set another DNS server on the router."),
    Fault("internet", lambda f: "the cable has a signal but the internet does not answer" if f.get("internet") is False and f.get("wan_link") and not f.get("on_backup") else None,
          [Step("renew_wan", "asked the provider for a new connection", 45), Step("restart_port", "switched the internet port off and on", 60)],
          "The provider's line does not answer: restart the provider's box, then call the provider.", patience=4, gentle=False),
    Fault("no_signal", lambda f: "there is no signal on the internet cable" if f.get("wan_link") is False else None, [],
          "Check that the cable sits firmly in the internet port and that the provider's box is on."),
    Fault("cable", lambda f: f.get("cable_bad") and f"the internet cable damages packets ({f['cable_bad']})", [],
          "Replace the cable between the router and the provider's box.", patience=2),
    Fault("wifi_off", lambda f: f.get("wifi_off") and f"the Wi-Fi radio {f['wifi_off']} is off although it is switched on in the settings",
          [Step("start_wifi", "started the Wi-Fi again", 45)], "The Wi-Fi radio does not start: restart the router; if that does not help, the radio is broken.", gentle=False),
    Fault("service", lambda f: f.get("service_down") and f"the service {f['service_down']} has stopped",
          [Step("start_service", "started it again", 20)], "A system service keeps stopping: update the router's software."),
    Fault("connections", lambda f: "the connection table is almost full" if f.get("conntrack_full") else None,
          [Step("bigger_table", "made the connection table larger", 10)], "One device opens thousands of connections: check the devices page for a torrent or malware."),
    Fault("clock", lambda f: "the router's clock is wrong" if f.get("clock_wrong") and f.get("internet") else None,
          [Step("set_clock", "asked the time servers again", 40)], "The clock stays wrong: set the time server in the router's settings."),
    Fault("memory", lambda f: "the router is almost out of memory" if f.get("memory_low") else None,
          [Step("free_memory", "dropped old history and caches", 15)], "Something on the router uses up the memory: remove add-ons you do not need."),
    Fault("backup", lambda f: "the backup phone is plugged in but gives no connection" if f.get("backup_stuck") else None,
          [Step("restart_backup", "started the phone's connection again", 30)], "On the phone, switch USB tethering off and on again."),
    Fault("processor", lambda f: "moving packets takes all of the processor" if f.get("cpu_full") else None,
          [Step("simpler_queues", "changed to queues that need less work: shared per connection instead of per device", 20)],
          "This line is faster than the router can shape: a faster router would carry more."),
    Fault("heat", lambda f: "the router is very hot" if f.get("too_hot") else None, [], "Give the router more air and keep it out of the sun."),
]


# the same in Hindi, for the household's app: what was wrong, and what a person has to do
HINDI = {
    "shaping": ("किसी दूसरे प्रोग्राम ने ट्रैफ़िक शेपिंग हटा दी", "राउटर पर कोई दूसरा प्रोग्राम बार-बार शेपिंग हटा रहा है: इवेंट लॉग देखें।"),
    "dns": ("वेबसाइटों के नाम नहीं मिल रहे थे", "नाम अब भी नहीं मिल रहे: कंपनी को फ़ोन करें, या राउटर पर दूसरा DNS सर्वर रखें।"),
    "internet": ("केबल में सिग्नल था पर इंटरनेट जवाब नहीं दे रहा था", "कंपनी की लाइन जवाब नहीं दे रही: कंपनी का बॉक्स बंद करके चालू करें, फिर कंपनी को फ़ोन करें।"),
    "no_signal": ("इंटरनेट केबल में सिग्नल नहीं है", "देखें कि केबल इंटरनेट पोर्ट में ठीक से लगी है और कंपनी का बॉक्स चालू है।"),
    "cable": ("इंटरनेट केबल डेटा खराब कर रही है", "राउटर और कंपनी के बॉक्स के बीच की केबल बदलें।"),
    "wifi_off": ("वाई-फ़ाई सेटिंग में चालू है पर बंद पड़ा था", "वाई-फ़ाई चालू नहीं हो रहा: राउटर रीस्टार्ट करें; फिर भी न चले तो रेडियो खराब है।"),
    "service": ("राउटर की एक सर्विस बंद हो गई थी", "राउटर की एक सर्विस बार-बार बंद हो रही है: राउटर का सॉफ़्टवेयर अपडेट करें।"),
    "connections": ("कनेक्शन की सूची लगभग भर गई थी", "एक डिवाइस हज़ारों कनेक्शन खोल रहा है: डिवाइस पेज पर देखें कि कहीं टोरेंट या वायरस तो नहीं।"),
    "clock": ("राउटर की घड़ी गलत थी", "घड़ी अब भी गलत है: राउटर की सेटिंग में टाइम सर्वर रखें।"),
    "memory": ("राउटर की मेमोरी लगभग भर गई थी", "राउटर पर कुछ बहुत मेमोरी ले रहा है: जिन ऐड-ऑन की ज़रूरत नहीं उन्हें हटाएँ।"),
    "backup": ("बैकअप फ़ोन लगा है पर कनेक्शन नहीं दे रहा था", "फ़ोन पर USB टेदरिंग बंद करके फिर चालू करें।"),
    "processor": ("डेटा आगे भेजने में राउटर का पूरा प्रोसेसर लग रहा है", "यह लाइन इस राउटर की क्षमता से तेज़ है: तेज़ राउटर ज़्यादा स्पीड देगा।"),
    "heat": ("राउटर बहुत गर्म है", "राउटर को खुली हवा में रखें, धूप से दूर।"),
}


@dataclass
class _State:
    seen: int = 0
    step: int = 0
    due: float = 0.0             # look at the result after this time
    rest_until: float = 0.0
    entry: dict | None = field(default=None)


class Healer:
    def __init__(self, facts, do, in_use=lambda: False, emit=lambda *a: None, now=time.monotonic, wall=time.time, faults=None, done=lambda entry: None):
        self.done = done                            # called when a repair is over, with its log entry
        self.facts, self.do, self.in_use, self.emit, self.now, self.wall = facts, do, in_use, emit, now, wall
        self.faults = faults or FAULTS
        self.st = {f.key: _State() for f in self.faults}
        self.log: list[dict] = []                   # newest first: what was wrong, what was done, what came of it
        self.open: dict[str, dict] = {}             # faults a person has to look at

    def step(self) -> None:
        f, now = self.facts(), self.now()
        for ft in self.faults:
            s = self.st[ft.key]
            what = ft.when(f)
            if not what:
                if s.entry is not None and s.step:
                    self._end(ft, s, "fixed")
                elif s.entry is not None:
                    s.entry["result"] = "went away"
                self.open.pop(ft.key, None)
                s.seen, s.step, s.entry = 0, 0, None
                continue
            s.seen += 1
            if s.seen < ft.patience or now < s.due or now < s.rest_until:
                continue
            if s.entry is None:
                s.entry = {"t": round(self.wall()), "fault": ft.key, "what": what, "what_hi": HINDI.get(ft.key, ("",))[0], "did": [], "result": "working on it"}
                self.log.insert(0, s.entry)
                del self.log[40:]
            if s.step >= len(ft.steps):
                hi = HINDI.get(ft.key, ("", ""))
                self.open[ft.key] = {"fault": ft.key, "what": what, "what_hi": hi[0], "what_to_do": ft.advice, "what_to_do_hi": hi[1], "since": s.entry["t"]}
                self._end(ft, s, "needs a person")
                s.rest_until, s.entry, s.step = now + ft.rest_s, None, 0
                continue
            if not ft.gentle and f.get("internet") is not False and self.in_use():
                s.entry["result"] = "waits until the call or game is over"
                continue
            a = ft.steps[s.step]
            ok = False
            try:
                ok = self.do(a.do) is not False
            except Exception as e:  # noqa: BLE001 -- a repair that fails is one that did not help
                self.emit("healer", f"{a.do} failed: {e}", "warn")
            s.step += 1
            s.due = now + a.settle_s
            s.entry["did"].append(a.said if ok else f"tried: {a.said} (it did not work)")
            s.entry["result"] = "checking"
            self.emit("healer", f"{what}: {a.said}", "warn")

    def _end(self, ft: Fault, s: _State, result: str) -> None:
        s.entry["result"], s.entry["took_s"] = result, round(self.wall() - s.entry["t"])
        self.emit("healer", f"{s.entry['what']}: {result}" + (f". {ft.advice}" if result == "needs a person" else f" ({', then '.join(s.entry['did'])})"),
                  "info" if result == "fixed" else "error")
        self.done(dict(s.entry))

    def advice(self) -> list[dict]:
        """What only a person can fix, right now."""
        return list(self.open.values())
