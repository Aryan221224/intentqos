#!/usr/bin/env python3
"""Runs ON an OpenWrt router with simulated radios (kmod-mac80211-hwsim, 4 radios; wpad-mbedtls; iw): IntentQoS's own
Wi-Fi code against the real hostapd, wpa_supplicant and kernel Wi-Fi stack of this OpenWrt release.

    rmmod mac80211_hwsim; insmod mac80211_hwsim radios=4; wifi up
    # /etc/config/wireless must hold radio0 and radio1 only: delete what OpenWrt adds for the others. (Its scripts give all
    # access points the country of the last radio in the file, and "00", the default of a new one, starts none of them.)
    python3 wifi_check.py            # exit status 1 when something did not work

Radio 3 plays a phone. Simulated radios have no neighbours and no airtime counters worth the name, so the *decision* to
move is tested elsewhere (tests/test_airwaves.py); here it is the doing: does the network move, do the devices follow.
"""
import json
import subprocess
import sys
import time

sys.path.insert(0, "/usr/lib/intentqos")
from intentqos.airwaves import AirControl, WifiSettings, radios  # noqa: E402

bad = 0
log = []


def sh(cmd: str) -> str:
    return subprocess.run(cmd, shell=True, capture_output=True, text=True).stdout


def run(cmd: list) -> str:
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    log.append((" ".join(cmd)[:160], p.returncode, p.stderr.strip()[:160]))
    return p.stdout


def check(name: str, ok: bool, detail: str = "") -> None:
    global bad
    bad += not ok
    print(f"  {'ok    ' if ok else 'FAILED'}  {name}{': ' + str(detail) if detail else ''}", flush=True)


def link() -> dict:
    t = sh("iw dev sta0 link")
    f = [x for x in t.splitlines() if "freq" in x]
    return {"up": "Connected to" in t, "freq": int(float(f[0].split()[1])) if f else 0}


def until(cond, seconds: float) -> float | None:
    t = time.time()
    while time.time() - t < seconds:
        if cond():
            return round(time.time() - t, 1)
        time.sleep(0.5)
    return None


def main() -> int:
    ssid = sh("uci get wireless.default_radio0.ssid").strip()
    key = sh("uci get wireless.default_radio0.key").strip()
    with open("/tmp/sta.conf", "w") as f:
        f.write(f'ctrl_interface=/var/run/sta\nnetwork={{\n ssid="{ssid}"\n psk="{key}"\n scan_freq=2412 2437 2462\n}}\n')
    sh("killall -q -9 sta_supp; iw dev sta0 del; iw phy phy2 interface add sta0 type managed; ip link set sta0 up; ln -sf /usr/sbin/wpad /tmp/wpa_supplicant")
    sh("/tmp/wpa_supplicant -B -i sta0 -D nl80211 -c /tmp/sta.conf > /tmp/sta.log 2>&1")
    took = until(lambda: link()["up"], 40)
    check("a device connects to the 2.4 GHz network", took is not None, f"after {took} s")
    mac = sh("cat /sys/class/net/sta0/address").strip()

    said = []
    a = AirControl({"wifi": {"control": True, "turns": True}}, emit=lambda k, m, lv="info": said.append(m), run=run)
    a.step(0.0)
    time.sleep(2)
    a.step(2.0)
    rep = a.report()
    check("both access points are read", sorted(r["band"] for r in rep["radios"]) == [2, 5], json.dumps(rep["radios"]))
    check("and the device on it", a.home.get(mac, "").startswith("phy0"), a.home)

    two = next(i for i, s in a.r.items() if s["band"] == 2)
    five = next(i for i, s in a.r.items() if s["band"] == 5)
    now = {x["iface"]: x["channel"] for x in radios(sh("iw dev"))}
    for i, to in ((two, 6 if now[two] != 6 else 11), (five, 149 if now[five] != 149 else 36)):
        log.clear()
        a._move(i, a.r[i], to, 10.0)
        t = until(lambda: any(x["iface"] == i and x["channel"] == to for x in radios(sh("iw dev"))), 15)
        check(f"the {'2.4' if i == two else '5'} GHz network moves to channel {to}", t is not None, f"after {t} s; {[x for x in log if 'switch_chan' in x[0]][-1][1:]}")
    f = 2407 + 5 * next(x["channel"] for x in radios(sh("iw dev")) if x["iface"] == two)
    t = until(lambda: link() == {"up": True, "freq": f}, 20)
    check("the device follows without a new connection", t is not None and "CTRL-EVENT-DISCONNECTED" not in sh("tail -5 /tmp/sta.log"), f"after {t} s, {link()}")
    a.step(20.0)
    a._keep(two, a.r[two])
    check("the good channel is written down", sh("uci get wireless.radio0.channel").strip() == str(a.r[two]["channel"]), sh("uci get wireless.radio0.channel").strip())

    log.clear()
    a.weights({mac: "call"})
    check("turns in the air: simulated radios cannot share out airtime, and are not asked to", a.fair is False and not log)
    a.fair = True
    a.weights({mac: "call"})
    check("the kernel understands the request (and says that this radio cannot)", bool(log) and "Not supported" in log[-1][2], log[-1:])
    a.fair = False

    # asked to use the fast band
    log.clear()
    sh("sed -i 's/ scan_freq=.*//' /tmp/sta.conf")
    a.signal[mac] = -40.0
    a.steer({mac: "call"}, 100.0)
    ask = [x for x in log if "bss_transition_request" in x[0] and "call" in x[0]]
    check("the device is asked to use the fast band (802.11v)", bool(ask) and ask[0][1] == 0, ask or log)

    # name and password
    w = WifiSettings(lambda k, m, lv="info": said.append(m), run=run)
    before = w.read()
    check("the networks are listed without their passwords", len(before) == 2 and key not in json.dumps(before), json.dumps(before))
    w.WAIT_S = 15.0
    w.change({"password": "another-secret-1"})
    time.sleep(8)
    check("a new password locks the old device out", until(lambda: not link()["up"], 20) is not None)
    time.sleep(8)
    w.step()
    check("not confirmed: the old password is back", sh("uci get wireless.default_radio0.key").strip() == key, said[-1])
    t = until(lambda: link()["up"], 60)
    check("and the device connects again by itself", t is not None, f"after {t} s")
    w.change({"ssid": ssid + " 2"})
    ok = w.confirm()
    w.step(time.monotonic() + 1000)
    check("a confirmed change stays", ok and sh("uci get wireless.default_radio1.ssid").strip() == ssid + " 2")
    w.change({"ssid": ssid})
    w.confirm()
    print("\n".join("          " + x for x in said))
    sh("kill $(pgrep -f sta.conf); iw dev sta0 del")
    print("all worked" if not bad else f"{bad} failed")
    return int(bool(bad))


if __name__ == "__main__":
    sys.exit(main())
