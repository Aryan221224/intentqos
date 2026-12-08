# Bench setup: hardware and software, step by step

The IntentQoS bench for the Round 2 video and the Phase 1 tests: a Banana Pi OpenWrt One on the home fibre line,
an Android phone plugged into the router as its 4G backup, one operator laptop, and the household's devices.
One double-click on the operator laptop brings it all up. Wiring diagram: [`img/bench-wiring.png`](img/bench-wiring.png).

**On the college Wi-Fi:** the line is shared into the router by a laptop; see [`img/bench-wiring-college.png`](img/bench-wiring-college.png) and `video/SHOTLIST.md` ("The line").

```
Fibre ─▶ ISP router ─LAN 1─(A)─▶ 2.5G WAN ┐                     ┌─ 1G LAN ─(B)─▶ switch ─(C)─▶ Laptop A (Start)
                                          │ Banana Pi OpenWrt One│                       ├─(D)─▶ work-call laptop
Phone B (Android, 4G) ─USB (U)─▶ USB-A ───┘  USB-C power ◀─(P)── PD adapter              └─(E)─▶ download PC
                                             Wi-Fi "IntentQoS" ─▶ Phone A (app), TVs, game
```

## 1. What you need

| Item | Why | Notes |
|---|---|---|
| Banana Pi OpenWrt One + its 3 antennas | the router IntentQoS runs on | nothing to set up on it: Router Setup does all of it |
| USB-C PD power adapter + USB-C cable (**P**) | powers the router | must list 12 V and 15 V outputs (a 45 W+ laptop-type charger); a 5/9 V phone charger may not power it. Sources disagree on 12 V vs 15 V, so check the router's box or manual |
| Phone B: an **Android** phone with a SIM and mobile data | the 4G backup line, plugged into the router | iPhones do not work as the router's backup (use the 4G Bridge laptop instead, see section 7) |
| Phone B's USB cable (**U**), one that carries data | phone to the router's USB-A port | many cables only charge: if the router does not see the phone, try another cable |
| Phone A: any phone | the household app on camera | must be a second phone: Phone B stays on mobile data |
| Laptop A: Windows 10/11 (or Linux) with an Ethernet port | runs IntentQoS Start, the Operator Console, Router Setup and the Test Kit | a USB-to-Ethernet adapter if it has no port |
| Ethernet cables, Cat6: **A** (1–2 m), **B** (1 m), **C**, **D**, **E** (2 m) | A: ISP router to the router's WAN; B: router LAN to the switch; C/D/E: switch to the wired devices | without a switch only A and one more (router LAN straight to Laptop A) |
| 5-port gigabit switch (optional) | more than one wired device | the router has one LAN port |
| Household devices (optional) | realism on camera: a work-call laptop, a download PC, TVs, a game | they join the router's Wi-Fi or the switch |
| The kit folder, `IntentQoS Kit`, on Laptop A | the programs and `IntentQoS Kit Settings.txt` | unzip it; do not run programs from inside the zip |

## 2. Wiring

1. Screw the three antennas onto the router.
2. Cable **A**: ISP router **LAN 1** → router **2.5G WAN**.
3. Cable **B**: router **1G LAN** → switch port 1 (no switch: straight to Laptop A's Ethernet port).
4. Cables **C**, **D**, **E**: switch ports 2–4 → Laptop A, the work-call laptop, the download PC.
5. Power: PD adapter → cable **P** → the router's **USB-C power** port (not the USB-C console port).
6. Phone B: cable **U** → the router's **USB-A** port. On the phone: **Settings › Hotspot & tethering › USB
   tethering: on**. Turn Phone B's **Wi-Fi off**: with Wi-Fi on, Android shares the Wi-Fi instead of 4G.
7. Every test device uses the router's Wi-Fi or the switch, **never the ISP router's Wi-Fi** (that skips
   IntentQoS). Ask the rest of the household to stay off the line while you test: they share it and skip
   IntentQoS.

## 3. Software on each device

| Device | Program | What it does |
|---|---|---|
| Laptop A | **IntentQoS Start** (double-click this one only) | starts the next three in order, each in its own window, and shows a checklist |
| Laptop A | IntentQoS Operator Console | the operator's fleet view, the phone app's server, pairing (started by Start) |
| Laptop A | IntentQoS Router Setup | installs IntentQoS on the router over SSH, sets its password, Wi-Fi and the 4G backup line, pairs it (started by Start) |
| Laptop A | IntentQoS Test Kit | each test with IntentQoS off, then on, then the fibre → 4G failover; writes the report (started by Start) |
| Router | IntentQoS engine, watchdog, agent, failover watcher | installed by Router Setup; nothing to copy |
| Phone A | SampleNet Home (web app) | scan the QR code on the console window, then Add to Home screen |
| Phone B | nothing | USB tethering only |

## 4. The day before: one rehearsal

The rehearsal takes every one-time step out of filming day.

1. Open `IntentQoS Kit Settings.txt` in Notepad. Put in your plan speeds (`plan_down`, `plan_up`, from the
   ISP bill). Leave the rest; save.
2. Wire everything as in section 2, power the router, wait 2 minutes for it to boot.
3. Laptop A: double-click **IntentQoS Start**.
   * "Windows protected your PC": **More info → Run anyway** (once per laptop; the other kit programs then open
     without it).
   * "Do you want to allow this app to make changes": **Yes** (firewall rules for the console, once).
4. Watch the Start checklist:
   * **Operator Console**: ready in about half a minute the first time.
   * **Router**: Router Setup finds the router, sets its admin password, turns its Wi-Fi on (`wifi_name` /
     `wifi_password` from the settings file), moves the router to 192.168.50.1 if your ISP router uses
     192.168.1.x (Laptop A reconnects by itself), installs IntentQoS and the 4G backup line, and pairs the router
     with the console. A few minutes. An early router with a test version of OpenWrt first updates its firmware
     (about 10 minutes, one click on "Update the router's firmware"; do not unplug the router).
   * **4G backup**: green when the router sees Phone B. If not: USB tethering on, Wi-Fi off, another cable.
   * **Household app**: on Phone A, join the "IntentQoS" Wi-Fi, scan the QR code on the console window,
     **Add to Home screen**.
   * **Tests**: the Test Kit counts down 5 s and runs: call, game, everyone (each off, then on), then the failover
     test, where the router cuts its fibre side by itself and the phone's 4G takes over. The report opens at the
     end and appears on the console.
5. If every step went green without a prompt you did not expect, you are ready.

## 5. Filming day

1. Wire and power as in section 2; Phone B plugged in with USB tethering on.
2. Laptop A: double-click **IntentQoS Start**. Nothing is typed and no Windows prompt appears; on a retake nothing
   is reinstalled.
3. While it runs, film: the Start checklist, the router console (`http://192.168.50.1:8080/`), the household app
   on Phone A ("Boost my work call"), the Test Kit's live chart, the failover, the report, the console's fleet view.
4. **For a cable-pull shot**: set `failover = pull` in the settings file. When the Test Kit asks, pull cable A
   out of the router's 2.5G WAN port on camera; the phone's 4G takes over by itself. Plug it back afterwards.
5. Retake: close the windows, double-click IntentQoS Start again.

Screen-record Laptop A and Phone A; a second camera films the bench.

**The brief asks for the solution on Linux, and the video plan allows no Windows windows on screen.** The router
already runs Linux (OpenWrt, Linux kernel 6.x): that is where IntentQoS shapes the traffic. For filming, run Laptop A
on **Ubuntu 24.04** with the Linux kit (`IntentQoS-Kit-Linux.tar.gz`, which has its own `Start here (Ubuntu).txt`: `intentqos-start`, `intentqos-console`, `intentqos-router-setup`,
`intentqos-testkit`: the same programs, same settings file; `chmod +x` them once, then double-click
`intentqos-start` or run `./intentqos-start`). Record with OBS on Ubuntu. Add a 10-second shot of the router's own
shell to show the engine running on Linux:

```
ssh root@192.168.50.1            # password: router_password in the kit settings file
uname -a; cat /etc/openwrt_release; ps w | grep intentqos; tc -s qdisc show dev eth0
```

## 6. Phase 1 tests and the numbers for the slides

The Test Kit's report (Documents › IntentQoS Reports, and Test reports on the console) gives slide 10's blanks:

| Slide 10 exit test | Where in the report |
|---|---|
| Work call while a backup uploads: call delay p99, off → on | scenario "call" |
| Game while big downloads run: game delay p99, off → on | scenario "game" |
| Responsiveness under load (RPM) | scenario "rpm" (add `rpm` to `tests` in the settings file) |
| Fibre → 4G failover: call delay back to normal | the failover chart: seconds from the switch to normal delay |
| Engine CPU on the router, full household load | router console, **System** page, "Engine overhead" (engine CPU, one core = 100 %) during the "everyone" test |
| 72 h soak | leave the router running 3 days; the router console's uptime and the console's alerts |

A failover test uses roughly 100–250 MB of Phone B's mobile data (a minute of downloads over 4G).

## 7. Without an Android phone, or without a router

* **iPhone as the backup**: plug it into a second laptop (Laptop B) with `IntentQoS 4G Bridge`; when the Test Kit
  asks, move cable A from the ISP router to Laptop B's Ethernet port. The Test Kit picks this way by itself when
  the router has no phone on its USB port.
* **No router yet**: `IntentQoS Video Demo (no router)` (Windows, WSL 2) or `scripts/video-demo.sh` (Linux) runs
  the same engine on an emulated home.

## 8. When something does not work

| Symptom | Fix |
|---|---|
| Start: "Router" waits a long time | look at the Router Setup window: it says what it needs (a password once, a firmware update click) |
| Start: "4G backup" not green | Phone B: USB tethering on, Wi-Fi off, unlocked; try another USB cable (some only charge); on some phones tethering turns off when unplugged, so turn it on again |
| Failover test: "did not switch to the phone's 4G within 30 s" | as above; then press Try again in the Test Kit |
| Router Setup lost the router after it moved its network | unplug and plug Laptop A's cable, double-click IntentQoS Start again (it looks at 192.168.50.1) |
| "No difference measured" | check `plan_down` / `plan_up`; keep the rest of the home off the line during tests |
| A program says a port is in use | close the program it names, or restart Laptop A |
| Logs | `%LOCALAPPDATA%\IntentQoS\logs\` on Laptop A; on the router `logread -e intentqos` |

## What is tested, and how

The failover, the shaper move and the router-side install were run on an emulated OpenWrt One (official OpenWrt
25.12.6 in a VM, the phone's tethering emulated as a third port named usb0 with an Android-style DHCP server);
see `systemsim/openwrt-one/` and `results-systemsim/openwrt-one/FAILOVER.md`. Not yet run on the physical router,
a real Android phone or a Windows laptop: the first hardware run is the rehearsal in section 4.
