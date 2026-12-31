# The IntentQoS home kit: one program per device

The kit runs IntentQoS for real: on a real router, on a real home line, with the phone and laptops of a real
household. Each device gets its own double-click program. The programs find each other on the home network
and pair with a 6-digit PIN, so together they work as one system.

![The bench: every device, port and cable](img/bench-wiring.png)

**One double-click.** On the operator laptop, **IntentQoS Start** brings the whole bench up in order (Operator
Console, Router Setup, a check of the 4G backup line, Test Kit), each program in its own window, with a checklist.
The 4G backup is an Android phone plugged into the router's USB port with USB tethering on: the router fails over
to it by itself, so there is no second laptop and no cable to move. Step-by-step setup: [BENCH_SETUP.md](BENCH_SETUP.md).

| Device | Program (Windows file name) | What it does |
|---|---|---|
| **Operator laptop** | `IntentQoS Start.exe` | the one double-click: starts the three programs below in order and shows what is done and what needs a person |
| **Router** (Banana Pi OpenWrt One, or any OpenWrt router) | nothing to copy: **IntentQoS Router Setup** installs it from any laptop | the IntentQoS engine, watchdog and agent; the router console on `http://<router>:8080/` |
| **Operator laptop** | `IntentQoS Operator Console.exe` | the fleet controller, the operator console, the phone-app server and the kit's pairing service. It carries its own Python, so nothing needs installing. |
| **Any laptop on the router** (once) | `IntentQoS Router Setup.exe` | finds the router, installs IntentQoS over SSH, detects its ports, pairs it with the console. Also updates and uninstalls. |
| **Test laptop** | `IntentQoS Test Kit.exe` | runs each test with IntentQoS off and then on, guides the fibre → 4G failover test, writes the report and sends it to the console |
| **Phone B** (Android) | nothing: USB tethering on, plugged into the router's USB-A port | the router's 4G backup line; IntentQoS fails over to it when the fibre stops answering (3 s) and back when it answers again (10 s) |
| **Bridge laptop** (only with an iPhone) | `IntentQoS 4G Bridge.exe` | shares a phone's USB-tethered 4G over the Ethernet port, so the router's WAN cable can be moved to 4G |
| **Phone** | nothing to install: scan the QR code on the console, then **Add to Home screen** | the SampleNet Home app: status, devices, pause, boost a work call, speed test |

Linux builds have the same programs (`intentqos-console`, `intentqos-router-setup`, `intentqos-testkit`,
`intentqos-4g-bridge`). macOS has Router Setup and Test Kit; its Operator Console needs Python 3.11 or newer
installed from python.org. One laptop can run several programs: the operator laptop can also be the test laptop.

## Hands-off mode (for filming)

Put **`IntentQoS Kit Settings.txt`** (shipped next to the programs) in the same folder as the programs on every
laptop. With `auto = yes` each program does its job by itself after a 5-second countdown with a **Stop** button;
nothing is typed and, after one rehearsal run, no Windows prompt appears. Delete a line (or the file) and that
program asks as before.

| Program | What it does by itself |
|---|---|
| Operator Console | uses the fixed `team_pin`; its phone QR code is a sign-in link (valid 15 min), so the phone opens the app already signed in |
| Router Setup | finds the router, signs in with the password this laptop remembers (Windows DPAPI) or `router_password`; if this IntentQoS version is installed and paired with this console it only shows **Ready** (retakes reinstall nothing); otherwise installs and pairs with `team_pin`. Missing router internet or flash space is reported before anything is uploaded; GL.iNet hardware acceleration is shown as "One step left" with the clicks |
| Test Kit | pairs with `team_pin`, waits for the console and the router, runs `tests` (`call`, `game`, `everyone`, `rpm`, `home`) for `test_seconds`, then, with `failover = yes`, the failover test with IntentQoS on: it notices the WAN cable move by itself from the router's new WAN gateway (the **Cable moved** button stays as a fallback). The report opens at the end |
| 4G Bridge | shares the phone's 4G as soon as the phone (USB tethering) and an Ethernet port are both present |

One-time prompts are moved into the rehearsal: the first kit program opened on a laptop removes Windows'
downloaded-file mark from the other kit programs in its folder (one SmartScreen warning per laptop), and the
console's single administrator prompt adds firewall rules for its ports, for itself and for its Python, and removes
any block rule Windows made after a "Cancel" on its own prompt. The console also checks before starting that its
ports (8443, 8088, 8446, UDP 47815 and 8447) are free and names the program that holds one.

The step-by-step filming sheet is `Filming day.txt`, next to the programs.

**No router?** `IntentQoS Video Demo (no router).exe` (Windows, runs inside WSL 2; see `launcher/README.md`) or
`sudo bash scripts/video-demo.sh` (any Ubuntu/Debian Linux) starts the emulated home, the real engine and the
operator controller, and the gateway console plays an 80-second scripted demo with a caption per step (a work call,
a download and a backup, a fibre drop to 20/5 Mbit/s, a "boost my work call" lease, the recovery). The console's
Experiments page has **Play the 80 s demo** to play it again.

## Before you start

* **Router.** The reference router is the **Banana Pi OpenWrt One** (see below). Any router running OpenWrt
  21.02 or newer works too (24.10 and 25.12 tested, both opkg and apk firmware), with SSH on and its own
  internet connection. The installer downloads Python, `tc`
  and nftables from the router's package feed (about 20 MB of flash). For GL.iNet firmware, the SSH password is
  the admin-panel password. Hardware acceleration ("Network Acceleration" in the GL.iNet panel) must be off,
  or packets skip the shaper. The installer turns off OpenWrt's flow offloading and the router's own QoS, and
  puts both back when you uninstall.

### The Banana Pi OpenWrt One

Unbox it, cable its **2.5G port (WAN)** to a LAN port of your ISP router, power it from its USB-C supply, and
cable the laptop to its **1G port (LAN)**. Then double-click **IntentQoS Router Setup**; nothing is set up on the
router by hand. On a new OpenWrt One, Router Setup:

* signs in with no password (a new OpenWrt router has none) and sets `router_password` from the kit settings
  file, so LuCI and SSH are protected;
* turns the Wi-Fi on (2.4 and 5 GHz, WPA2/WPA3, country `IN`) with `wifi_name` and `wifi_password` from the kit
  settings file; Wi-Fi that already has a password is left as it is;
* moves the router's home network from 192.168.1.0/24 to 192.168.50.0/24 when the ISP router also uses
  192.168.1.x (as Airtel's and many others do), because the router cannot reach the internet when both sides
  use the same addresses; the laptop reconnects by itself within seconds;
* if the router runs a release candidate or snapshot of OpenWrt whose package feed no longer has the kernel
  modules IntentQoS needs (early OpenWrt One units shipped with 24.10.0-rc2), offers **Update the router's
  firmware**: one click downloads the official image for this board from downloads.openwrt.org (the newest
  release of the same series, e.g. 24.10.8), checks it against the SHA-256 that openwrt.org publishes, has the
  router validate it (`sysupgrade -T`), writes it keeping the router's settings, waits for the router to come
  back (about 4 minutes) and carries on with the install. Do not unplug the router while it writes.
* then installs IntentQoS as on any router. The OpenWrt One has no vendor acceleration to turn off.

**Router recovery.** If a firmware update is interrupted (power cut), the OpenWrt One keeps a second copy of
OpenWrt on a separate NOR flash chip, selected with the boot switch on the board; see the OpenWrt One page on
openwrt.org (Recovery) to boot it and write the firmware again.

* **Laptops.** Windows 10 or 11 (or Linux). The programs are not code-signed, so the first time Windows may say
  "Windows protected your PC": choose **More info → Run anyway**.
* **Network.** The operator laptop, the test laptop and the phone join the router's Wi-Fi or LAN. The 4G Bridge
  laptop is only connected to the phone (USB) and, during the failover test, to the router's WAN port.

## Step by step

1. **Operator laptop → `IntentQoS Operator Console.exe`.** The first start takes about half a minute. Windows
   asks once whether the console may let routers and phones reach it; choose **Yes**, and allow Python on
   private networks if Windows asks. The window shows the **pairing PIN**, the phone QR code and a setup
   checklist. Keep the window open, because closing it stops the console.
2. **Any laptop on the router → `IntentQoS Router Setup.exe`.**
   1. It finds the router.
   2. Sign in with the router password.
   3. Enter your plan speeds, for example 100/100.
   4. Type the PIN.
   5. Press **Install**.

   After a few minutes it shows the router console address and the **router key**. The router then connects
   to the Operator Console by itself, and the checklist turns green.
3. **Phone.** Join the router's Wi-Fi and scan the QR code on the console. Sign in with the household number
   shown there; the one-time code appears on the phone, because there is no SMS gateway in the kit. Then use
   the browser menu: **Add to Home screen**.
4. **Test laptop → `IntentQoS Test Kit.exe`.** It uses the router saved by Router Setup, or you pair it with the
   PIN, or you type the router address and key. Choose the tests and press **Run tests**. Each test runs
   twice, first with IntentQoS off and then on. The report opens from the window, is saved in
   *Documents › IntentQoS Reports*, and appears under **Test reports** on the console.
5. **Failover test.**
   1. Plug the phone into the bridge laptop and turn on USB tethering.
   2. Start `IntentQoS 4G Bridge.exe` and press **Share the phone's 4G**.
   3. In the Test Kit, choose **Failover test**.
   4. When it asks, move the router's WAN cable from the ISP router to the bridge laptop, and press
      **Cable moved**.

## The 4G backup line on the router

Router Setup installs the USB tethering drivers (`kmod-usb-net-rndis`, `-cdc-ncm`, `-cdc-ether`) and makes the
phone a second WAN interface, `iq4g` (DHCP from the phone, metric 20, in the firewall's wan zone), below the fibre
(`wan`, metric 10). A hotplug script points `iq4g` at the phone's device whatever it is called. The engine's
failover watcher probes the internet through the fibre port once a second; after 3 s without an answer (or with
the link down) it routes through the phone, and back after 10 s of answers through the fibre. It pings; on a line that
has never answered a ping (some networks drop them) it also asks for a name and for a connection, and the engine's own delay
probes count as well. When the engine itself had no processor time for some seconds, that pause does not count as silence. The
upload shaper moves to the active line, which starts at 6 Mbit/s down and 2 up, or at four fifths of what the phone's line carried
the last time that somebody used it, and the estimator finds out the rest. `POST /api/failover-drill {"seconds": N}` (router
key, at most 300 s, 0 ends it) makes the fibre count as failed: the Test Kit's failover test uses it, so nobody
touches a cable (`failover = pull` in the settings file asks for a cable pull instead, for the camera). Uninstall
removes `iq4g`, the hotplug script and the metric, and takes the phone out of the firewall zone.

## How the pieces talk

```
                 UDP 47815 "where is the console?" (broadcast on the home network)
   Router Setup ─┐  HTTPS 8443  /v1/kit/pair (PIN)            ┌─ phone: HTTP 8088 /app/ and /v1/app/*
   Test Kit ─────┼────────────────────────────▶  Operator Console (controller) ◀──────────────────────
                 │                                     ▲  HTTPS 8443 /v1/agent/* (outbound from the router,
   Router Setup ──── SSH 22 (install) ──▶ Router ──────┘  signed requests, operator CA, Ed25519-signed configs)
   Test Kit ──────── HTTP 8080 /api/state, /api/bypass, /api/failover-drill (test key, every call signed) ──▶ Router
   IntentQoS Start ─ starts the programs; reads Router Setup's status file; asks the router about its 4G line
   Test Kit ──────── HTTPS 8446 RPM endpoints, UDP 8447 capacity ──▶ Operator Console (home-network test)
```

* **Pairing.**
  * A program finds the console by broadcast, or by an address you type, and *proves* that it knows the PIN. The PIN
    itself is never sent, so a false console on the network learns nothing from being asked (SRP-6a,
    [SECURITY.md](SECURITY.md)).
  * The console answers with its certificate authority, its release key and a one-time claim code. The
    router's agent then enrols over the same signed protocol an ISP fleet uses
    ([AGENT_PROTOCOL.md](AGENT_PROTOCOL.md)).
  * Five wrong PINs lock that device out for five minutes; twenty in an hour lock pairing for everybody until somebody
    presses **Allow pairing** on the console. A new PIN is made on every start, unless the settings file sets one.
  * The Test Kit gets a key of its own from the console. It opens the calls a test needs and nothing else, lasts a week and
    is renewed by itself.
* **Moving laptops.** The console issues itself a new certificate for its current addresses on every start.
  If the laptop gets a new address, the router asks the home network where the console is and switches to the
  new address. It switches only after that address proves, over TLS with the console's own CA, that it is the
  same console.
* **The no-QoS test window.** `POST /api/bypass` removes all shaping and flow marks for at most 30 minutes and
  restores them by itself, so a test can never leave the router unshaped. The Test Kit uses it for the "off"
  half of every comparison.
* **Home-network test.** The Operator Console also serves measurement endpoints on the home network
  (`kit/lab.go`): RPM endpoints over HTTPS with HTTP/2 on port 8446 (`/.well-known/nq`, a 1-byte object, an
  8 GB stream, an upload sink) and a UDP capacity sink on port 8447. Its certificate is made at start-up and its
  SHA-256 fingerprint is published in the console's discovery answer; the Test Kit accepts that certificate and
  no other. The capacity test follows the RFC 9097 method (rate raised from 50 ms receiver feedback while there
  is no loss and the delay range stays under 30 ms, lowered on loss or a range over 90 ms; result = the highest
  1-second rate). Its messages are IntentQoS's own, not the RFC 9946 (UDPST) protocol.
* **What the phone gets.** In kit mode the console serves the app to the home network on plain HTTP, the way a
  router serves its own admin page. Every other page (the operator console, the kit page, pairing status) is
  available only on the console laptop itself.

## Files and settings

| Where | What |
|---|---|
| `%LOCALAPPDATA%\IntentQoS\console\` | the console's database, certificates and keys (`data\`), its unpacked Python and code |
| `%LOCALAPPDATA%\IntentQoS\kit.json` | what programs on this laptop share: the paired console and its CA, known routers and keys, router SSH host keys |
| `%LOCALAPPDATA%\IntentQoS\logs\` | one log per program, plus `controller.log` |
| `Documents\IntentQoS Reports\` | Test Kit reports (HTML and JSON) |
| router: `/etc/config/intentqos`, `/etc/intentqos/` | settings, router key (`admin.key`), agent enrolment, saved router settings for uninstall |

Linux uses `~/.local/share/intentqos/` instead of `%LOCALAPPDATA%\IntentQoS\`.

**Uninstall.**
* Router: Router Setup → **Uninstall from this router**, or on the router run
  `sh /usr/lib/intentqos/uninstall.sh [--purge]`.
* Laptops: delete the programs and the `IntentQoS` folder.
* Windows firewall: remove the rules `IntentQoS-Operator-Console`, `IntentQoS-Operator-Console-Discovery`,
  `IntentQoS-Operator-Console-Lab` and `IntentQoS-Operator-Console-LabUDP`.
* The router installer also sets the Wi-Fi QoS map (`iw_qos_map_set`, see below); uninstall puts the old value
  back. Pass `--no-qos-map` to the installer to leave Wi-Fi alone.

**Two things that look alike.** Router Setup's **Update** installs a new version over the network cable while you watch. An
operator's update (Operator Console → Rollouts → software) installs itself on many routers with nobody there: the new
version runs next to the old one, has to answer and really shape traffic three times in a row, and otherwise the old one
returns by itself.

## What the Test Kit reports

Each comparison (IntentQoS off, then on) now carries, besides delay percentiles and throughput:

* **Quality of Outcome** for a video call, a voice call, an online game and web browsing (IETF
  draft-ietf-ippm-qoo; the same requirement values the router uses), and which measure limits each.
* **ΔQ split**: the floor G (lowest round trip) and the queueing V above it at p50 and p99; jitter as the mean
  and 90th percentile change between consecutive round trips.
* **A percentile summary next to TRAI's 2024 wireline reference values** (latency under 50 ms, jitter under
  40 ms, as reported by MediaNama). TRAI measures the operator's network; this test runs through the home
  network and the router, so it is a reference, not a compliance test.
* **RPM** (draft-ietf-ippm-responsiveness-09: foreign probes on new connections, loaded probes on the load
  connections, 95 % trimmed means). In the ordinary scenarios the probes ride on the scenario's own load. Two
  new scenarios: **Responsiveness (RPM)** runs the draft's procedure (load connections added every 5 s up to
  16 until goodput is stable, then responsiveness over the last four intervals, with the draft's Low / Medium /
  High confidence), and **Home network only** measures capacity and RPM between the laptop and the Operator
  Console without the internet.

## When something does not work

| Symptom | Likely cause and fix |
|---|---|
| Router Setup finds no router | type the address printed on the router's label (GL.iNet `192.168.8.1`, OpenWrt `192.168.1.1`) |
| "did not accept that password" | GL.iNet: admin-panel password; OpenWrt: the root password from LuCI (empty if never set) |
| "the router has no internet connection" | connect the router's WAN first; the installer downloads packages from the router's feed |
| Router paired but the console shows it waiting | the console window must be open; check the firewall prompt was allowed (Windows Firewall, rule `IntentQoS-Operator-Console`) |
| Phone cannot open the app | phone must be on the router's Wi-Fi (not mobile data); use the address under the QR code |
| Test shows no difference | check the plan speeds in Router Setup; GL.iNet routers: turn off Network Acceleration; run while the home is otherwise quiet |
| Router Setup lost the router after "Moving the home network" | unplug and plug in the laptop's cable (or rejoin the Wi-Fi) and run Router Setup again: it looks at 192.168.50.1 |
| "This router's firmware cannot install the kernel modules" | press **Update the router's firmware** (the laptop needs internet); it installs IntentQoS afterwards |
| 4G Bridge: "phone not found" | a different USB cable (some charge only), USB tethering on, unlock the phone |
| "Home network only" says the console has no test endpoints | update the Operator Console; allow its firewall prompt (rules `…-Lab`, `…-LabUDP`) |

## What was tested, and how

* **Router side.**
  * The router package was installed by Router Setup into the real OpenWrt 25.12.6 userland (procd, netifd,
    fw4, dropbear, apk), booted as a virtual router in a network namespace.
  * Tested: install, auto-detection of LAN and WAN, pairing, enrolment, the router console, the phone-app
    relay, uninstall and reinstall.
  * The dependency install was also tested on OpenWrt 24.10.4 (opkg). The engine imports cleanly on Python 3.9,
    the version on GL.iNet's OpenWrt 21.02-based firmware.
  * **Banana Pi OpenWrt One, first-time setup** (`results-systemsim/openwrt-one/REPORT.md`): Router Setup in
    hands-off mode against an emulated new OpenWrt One (official OpenWrt images, board identity, ports and radios
    as a new unit has them) behind an ISP router on 192.168.1.x. An early unit on 24.10.0-rc2: one click (the
    firmware update to 24.10.8), 10 minutes in all. A current unit on 25.12.6: no clicks, about 2 minutes. Admin
    password, address clash, Wi-Fi, install and uninstall checked on the router afterwards.
  * **On a physical OpenWrt One** (9 December 2026, the kit of that day, a real line and the team's own devices): a work
    call's worst delay fell from 945 to 47 ms and with everybody online from 1158 to 64 ms; the switch to 4G took 2.0 s,
    but the call then waited up to 2 s, and responsiveness (RPM) was lower with IntentQoS than without. In emulation the
    present version has neither problem (RPM 1,580 against 168 without QoS), but why RPM fell on the router that day is not
    known. For the call after the switch there is a possible cause, now repaired and not proven: a mobile network that lets no
    ICMP timestamps through made that version hold back the wrong direction. **Version 2.1 has not been on the physical router yet.**
  * **One double-click, nothing typed or pressed** (2.1, emulated OpenWrt One, phone and laptop; Linux programs;
    `results-systemsim/openwrt-one/ONE_CLICK.md`): a factory-new router was set up, paired and under test after 2 min 35 s, on a
    network that lets no ping through; the final report with the 4G drill was there after 8 minutes. Over an installation made by
    an earlier kit the new version ran and reported to the same console after 80 s.
  * **A download that breaks off** while the router fetches its packages is tried again, and an installation that stops is
    started once more by itself.
  * **Self-repair** (2.1, `systemsim/openwrt-one/repair_check.py`): a stopped DNS service, failing name lookups, removed
    shaping or packet rules, dead helpers and a dead engine, on a quiet router and on one whose processor was full.
  * **Software updates** (2.1, emulated OpenWrt One with the official firmware, `systemsim/openwrt-one/update_check.py`):
    a good update, one that never answers, one that answers but does not shape, and a power cut in the middle. The router
    worked at the end of each, without anybody touching it.
* **Operator Console.** The Linux build was run in full: it unpacks its own Python, creates the certificates and
  database, and serves the kit. The Windows build is compiled from the same code and checked statically, but was
  not run here (no Windows machine available).
* **Test Kit.** Run through the virtual router over an emulated 50/20 Mbit/s line with oversized ISP buffers:
  * work call while a backup uploads: delay p99 81 → 13 ms
  * game while downloads run: 59 → 33 ms
  * everyone online: 87 → 14 ms

  These are emulation numbers.
* **Test Kit additions (2.0).** QoO, ΔQ, the report and the home-network endpoints have Go tests
  (`go test -tags testkit ./kit`); the capacity test and the RPM procedure ran end to end on loopback against
  the console's lab endpoints, including refusal of a wrong certificate. Not yet run on a real line or Wi-Fi.
* **4G Bridge.** Windows Internet Connection Sharing and Linux NetworkManager sharing are written to their
  documented interfaces but could not be exercised here.

## Building

```
python3 kit/build.py            # dist/kit/{windows,linux,macos,router}; needs Go 1.24+ and Pillow
```

The build packs the router payload (`router/build_payload.py`), the controller code, and a trimmed portable
Python (python-build-standalone 3.12, downloaded once into `kit/.cache`) into the Operator Console. It then
cross-compiles the four programs, from one Go code base in `kit/`, with build tags `console`, `router`,
`testkit` and `bridge`. Every program also has a command-line mode for scripting (run it with `--help`).
