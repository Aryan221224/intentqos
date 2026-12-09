# IntentQoS bench: every device, its software, where to download it, and how they connect

College Wi-Fi edition (Banana Pi OpenWrt One, Android phone as the 4G backup, Laptop A on Ubuntu 24.04). Wiring:
[`docs/img/bench-wiring-college.png`](https://github.com/Aryan221224/intentqos/blob/main/docs/img/bench-wiring-college.png). Every IntentQoS file below downloads on its own from
the [`bench-kit`](https://github.com/Aryan221224/intentqos/tree/bench-kit) branch (the 5 Dec 2026 build, with no
passwords in it; checksums in [`laptop-a/SHA256SUMS.txt`](https://github.com/Aryan221224/intentqos/raw/bench-kit/laptop-a/SHA256SUMS.txt)).

Base links:
- Laptop A files: `https://github.com/Aryan221224/intentqos/raw/bench-kit/laptop-a/`
- Router package: `https://github.com/Aryan221224/intentqos/raw/bench-kit/router/`

## 1. Devices and their software

### Laptop W (any Ubuntu laptop with Wi-Fi and an Ethernet port): shares the college line

| Module | Download | Run |
|---|---|---|
| Ubuntu 24.04 (if not installed) | https://ubuntu.com/download/desktop | — |
| NetworkManager connection sharing | built into Ubuntu | `sudo nmcli con add type ethernet ifname ETH con-name college-share ipv4.method shared ipv6.method disabled`, then `sudo nmcli con up college-share` (ETH from `nmcli device status`) |
| Nothing from the IntentQoS kit | — | — |

### Banana Pi OpenWrt One: the router, where IntentQoS runs

| Module | Download | Run |
|---|---|---|
| OpenWrt firmware | already on the router. Only if Router Setup asks for an update: https://firmware-selector.openwrt.org/?target=mediatek%2Ffilogic&id=openwrt_one | Router Setup offers it with one click |
| IntentQoS **engine** (traffic recognition, line estimator, shaper, router console :8080), **capture helper** `iq-capture`, **watchdog**, **agent**, **failover watcher**, DHCP and phone-tethering hotplug scripts | **nothing to download**: Router Setup (on Laptop A) uploads and installs them over SSH | starts by itself (procd service `intentqos`) |
| The same package, for a manual install or a look inside | [`router/intentqos-router-2.0.0.tar.gz`](https://github.com/Aryan221224/intentqos/raw/bench-kit/router/intentqos-router-2.0.0.tar.gz) (built from `main`, failover fixes included) | on the router: unpack in /tmp, `sh intentqos-router/install.sh --down 50 --up 50` (Router Setup passes the rest: pairing, Wi-Fi, password) |
| Failover fixes of 8 Dec | [`laptop-a/apply-router-fixes.sh`](https://github.com/Aryan221224/intentqos/raw/bench-kit/laptop-a/apply-router-fixes.sh) (runs on Laptop A, pushes the fix to the router) | `sh apply-router-fixes.sh <router address>` once, after the first install |

### Laptop A (Ubuntu 24.04): runs and records everything

| Module | Download | Run |
|---|---|---|
| **IntentQoS Start**: one double-click; starts the next three in order and shows a checklist | [`intentqos-start`](https://github.com/Aryan221224/intentqos/raw/bench-kit/laptop-a/intentqos-start) | `./intentqos-start` |
| **Operator Console**: fleet view (https://localhost:8443/ops/), the phone app's server, pairing, test endpoints | [`intentqos-console`](https://github.com/Aryan221224/intentqos/raw/bench-kit/laptop-a/intentqos-console) | started by Start |
| **Router Setup**: installs IntentQoS on the router over SSH, sets its password and Wi-Fi, the 4G backup, pairs it | [`intentqos-router-setup`](https://github.com/Aryan221224/intentqos/raw/bench-kit/laptop-a/intentqos-router-setup) | started by Start |
| **Test Kit**: each test IntentQoS off, then on; the failover test; the report | [`intentqos-testkit`](https://github.com/Aryan221224/intentqos/raw/bench-kit/laptop-a/intentqos-testkit) | started by Start |
| **Kit settings** (one file next to the programs; fill in `team_pin`, `router_password`, `wifi_password`, `plan_down`, `plan_up`, `tests`, `failover`) | [`IntentQoS Kit Settings.txt`](https://github.com/Aryan221224/intentqos/raw/bench-kit/laptop-a/IntentQoS%20Kit%20Settings.txt) | edit in Text Editor; keep it private |
| Instructions | [`Start here (Ubuntu).txt`](https://github.com/Aryan221224/intentqos/raw/bench-kit/laptop-a/Start%20here%20(Ubuntu).txt), [`Filming day.txt`](https://github.com/Aryan221224/intentqos/raw/bench-kit/laptop-a/Filming%20day.txt) | read |
| Router fixes script | [`apply-router-fixes.sh`](https://github.com/Aryan221224/intentqos/raw/bench-kit/laptop-a/apply-router-fixes.sh) | see the router section |
| OBS Studio (screen recording) | `sudo apt install obs-studio` | 1920×1080, 30 fps, Screen Capture (PipeWire) |
| SSH client and a browser | built into Ubuntu | — |

### Phone B (Android, SIM with mobile data): the 4G backup

| Module | Download | Run |
|---|---|---|
| Nothing | — | Settings › Hotspot & tethering › **USB tethering on**; Wi-Fi off; mobile data on |

Only if the backup phone is an iPhone: a second Ubuntu laptop runs [`intentqos-4g-bridge`](https://github.com/Aryan221224/intentqos/raw/bench-kit/laptop-a/intentqos-4g-bridge) with the iPhone on its USB, and cable A moves to it during the failover test.

### Phone A (any phone): the household app

| Module | Download | Run |
|---|---|---|
| SampleNet Home (a web app, served by the Operator Console) | nothing to install: join the "IntentQoS" Wi-Fi, scan the QR code on the console window | browser menu › Add to Home screen |

### Camera phone and guide screen

| Device | Module | Download |
|---|---|---|
| Camera phone (a third phone) | its camera app (1080p, 30 fps) | — |
| Guide screen (any laptop or tablet) | a video player, playing `guide_for_presenter.mp4` | built by `python3 video/assemble.py --guide` (we send it) |

### Optional household devices (work-call laptop, download PC, TVs, game)

Nothing to install: they join the "IntentQoS" Wi-Fi or the switch and use their normal apps (Meet or Teams, a big
download, YouTube, a game).

## 2. Download everything for Laptop A in one go

```bash
mkdir -p ~/IntentQoS-Kit && cd ~/IntentQoS-Kit
B=https://github.com/Aryan221224/intentqos/raw/bench-kit/laptop-a
for f in intentqos-start intentqos-console intentqos-router-setup intentqos-testkit apply-router-fixes.sh SHA256SUMS.txt; do curl -fLO "$B/$f"; done
curl -fL "$B/IntentQoS%20Kit%20Settings.txt" -o "IntentQoS Kit Settings.txt"
sha256sum -c SHA256SUMS.txt --ignore-missing
chmod +x intentqos-* apply-router-fixes.sh
```

All five programs must sit in the same folder as `IntentQoS Kit Settings.txt`.

## 2b. Rehearsing on Windows instead (not for filming)

The brief asks for Linux, so film with Laptop A on Ubuntu. To rehearse on a Windows laptop, the same programs are
published for Windows in [`laptop-a-windows/`](https://github.com/Aryan221224/intentqos/tree/bench-kit/laptop-a-windows).
In **Windows PowerShell** (paste the lines one by one, or all together):

```powershell
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$ProgressPreference = "SilentlyContinue"
New-Item -ItemType Directory -Force "$HOME\IntentQoS-Kit" | Out-Null
Set-Location "$HOME\IntentQoS-Kit"
$B = "https://github.com/Aryan221224/intentqos/raw/bench-kit/laptop-a-windows"
$files = "IntentQoS Start.exe", "IntentQoS Operator Console.exe", "IntentQoS Router Setup.exe", "IntentQoS Test Kit.exe", "IntentQoS Kit Settings.txt", "Filming day.txt", "apply-router-fixes.ps1", "SHA256SUMS.txt"
foreach ($f in $files) { Invoke-WebRequest -UseBasicParsing -Uri ($B + "/" + [uri]::EscapeDataString($f)) -OutFile $f; Write-Host "downloaded $f" }
Get-Content SHA256SUMS.txt | ForEach-Object { $h, $n = $_ -split "  ", 2; if (Test-Path $n) { if ((Get-FileHash $n -Algorithm SHA256).Hash -eq $h.ToUpper()) { "OK   $n" } else { "BAD  $n" } } }
Unblock-File *
notepad "IntentQoS Kit Settings.txt"
```

Then double-click **IntentQoS Start.exe** in that folder (File Explorer: your user folder › IntentQoS-Kit). Once the
router is installed, the fixes:

```powershell
powershell -ExecutionPolicy Bypass -File .\apply-router-fixes.ps1 192.168.1.1
```

Use **one** settings file: if you rehearse on Windows and film on Ubuntu, copy the filled-in
`IntentQoS Kit Settings.txt` from the Windows folder to the Ubuntu one, so both use the same router and Wi-Fi passwords.

## 3. How the modules connect

| From (device · module) | To (device · module) | How | What for |
|---|---|---|---|
| Laptop W · Ubuntu sharing | Router · WAN | cable A, DHCP 10.42.0.x, NAT | the main line |
| Phone B · USB tethering | Router · `iq4g` interface | cable U, DHCP from the phone | the 4G backup line |
| Router · failover watcher | the internet, through the main line only | ICMP ping to 1.1.1.1 / 8.8.8.8 / 9.9.9.9 | decides main line or 4G |
| Router · engine (estimator) | the internet | ICMP ping and timestamp | measures the line's real capacity |
| Laptop A · IntentQoS Start | Console, Router Setup, Test Kit (same laptop) | starts them, reads their status | one double-click |
| Laptop A · Router Setup | Router · SSH (port 22) | SSH with the router password | installs and updates IntentQoS |
| Laptop A · Router Setup, Test Kit | Laptop A · Operator Console | HTTPS 8443 (pairing with the team PIN), UDP 47815 (finding it) | pairing |
| Router · agent | Laptop A · Operator Console | HTTPS 8443, outbound from the router, signed | reports quality, receives settings |
| Laptop A · Test Kit | Router · engine API | HTTP 8080 with the router key | off/on test windows, failover drill, live state |
| Laptop A · Test Kit | Laptop A · Console test endpoints, and the internet | HTTPS 8446, UDP 8447; downloads/uploads | the test traffic and the measurements |
| Phone A · browser | Laptop A · Operator Console | HTTP 8088, over the "IntentQoS" Wi-Fi | the household app ("Boost my work call") |
| Any browser on the home side | Router · engine | HTTP 8080 | the router console (Monitor, Traffic, Experience, Prioritise, System) |
| Household devices | Router · Wi-Fi "IntentQoS" or switch | Wi-Fi / cables B–E | the traffic IntentQoS manages |

## 4. Order of first run

1. Laptop W: join and log in to the college Wi-Fi, run the checks (`ping -c5 1.1.1.1`, `ping -c5 8.8.8.8`,
   `dig @1.1.1.1 example.com +short`, a bufferbloat test), then share it (section 1).
2. Wire the bench (the diagram), power the router, wait 2 minutes. Phone B on USB with tethering on.
3. Laptop A: download (section 2), fill in the settings file, `./intentqos-start`, wait for the checklist to go green.
4. Laptop A, once: `sh apply-router-fixes.sh <router address>` (the address Router Setup showed: 192.168.1.1 here).
5. Phone A: join "IntentQoS", scan the console's QR code, Add to Home screen.
6. Film as in `video/SHOTLIST.md`.

## 9 Dec 2026: failover start-rate fix
`laptop-a/apply-failover-start-fix.sh` puts the fixed engine on a router that is already set up (four files; settings kept):
`sh apply-failover-start-fix.sh` on Laptop A, router password once. Router Setup (Linux and Windows) and
`router/intentqos-router-2.0.0.tar.gz` were rebuilt with the fix, so a fresh install gets it too.
