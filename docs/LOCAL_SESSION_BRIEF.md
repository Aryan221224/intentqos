# You are the local Claude session on Laptop A (the IntentQoS bench)

Save this file as `~/IntentQoS-Kit/CLAUDE.md` on Laptop A; Claude Code reads it at the start of every session started in
that folder. It was written by the cloud session that built the project (8 Dec 2026). That session cannot touch this
laptop or the router; you can. Your job: **set up, monitor and verify the bench**, and help the human film the TELIPORT
Round 2 video. The human drives the physical things (cables, phones, the other laptop); you drive this laptop and, over
SSH, the router.

## The project in one paragraph
IntentQoS is an intent-aware, adaptive QoS engine for home broadband (Tata Elxsi TELIPORT Season 4, Case Study 3). It
runs on a home router (here a Banana Pi OpenWrt One), recognises traffic from packet sizes and timing only, measures the
line's real capacity, shapes with Linux tc, accepts a temporary "boost my work call" intent, fails over from the main line
to an Android phone's 4G on the router's USB port, and is managed by an Operator Console. Repo (public):
https://github.com/Aryan221224/intentqos (branch `main`). Read, in this order: `docs/HANDOFF.md` (esp. section 9),
`docs/DEVICES_AND_SOFTWARE.md`, `docs/BENCH_SETUP.md`, `video/SHOTLIST.md`, `docs/KNOWN_LIMITATIONS.md`, and look at
`docs/img/bench-wiring-college.png`.

## The bench (what is plugged into what)
```
College Wi-Fi ))) Laptop W (Windows, shares Wi-Fi by Internet Connection Sharing)
                    │ cable A (Ethernet)
                    ▼
        OpenWrt One 2.5G WAN   ── USB-A ◀── Phone B (Android, 4G backup, USB tethering ON, Wi-Fi OFF)
                    │ 1G LAN (cable B, no switch)
                    ▼
        THIS LAPTOP (Laptop A, Ubuntu 24.04, host gregnald, interface eno1)       Phone A: household app
```
- **Router:** Banana Pi OpenWrt One, flashed on 8 Dec to **OpenWrt 25.12.6** (package manager `apk`). LAN address
  **192.168.1.1**. User `root`; the password is `router_password` in `~/IntentQoS-Kit/IntentQoS Kit Settings.txt`.
  IntentQoS was installed by Router Setup; its console is http://192.168.1.1:8080 (asks for the *router key*,
  `/etc/intentqos/admin.key` on the router).
- **Laptop A (this laptop):** on the router's 1G LAN via `eno1` (192.168.1.x). Its Wi-Fi is **off**
  (`nmcli radio wifi off`) so all traffic goes through the router. Kit folder: `~/IntentQoS-Kit`
  (`intentqos-start`, `-console`, `-router-setup`, `-testkit`, the settings file). Kit state and logs:
  `~/.local/share/intentqos/` (`logs/`, `kit.json`).
- **Laptop W:** a separate Windows laptop (host DESKTOP-S6HCFAK). Its Wi-Fi joins the college network
  (bennett.edu.in); Internet Connection Sharing hands the line to cable A. The router's WAN address is
  192.168.137.x. You cannot reach the router's LAN from W, and nothing should run on W. If the line dies, the human fixes W.
- **Phone B:** Android with SIM, plugged into the router's USB-A. It becomes interface `iq4g` (DHCP, metric 20); the
  fibre/college WAN has metric 10. **Phone A:** any phone for the household app (join Wi-Fi "IntentQoS", scan the
  Operator Console's QR code).
- The kit's passwords/PIN/Wi-Fi password live only in the settings file. **Never print, paste or commit them.**

## Facts about the college line (measured 8 Dec, Laptop W)
- Bufferbloat grade **D**: unloaded 66 ms, +98 ms under download, **+362 ms under upload**. Down **10.5 Mbit/s**,
  up **80.2 Mbit/s**. Heavy ambient jitter (100 ms+). Film at a quiet hour; repeat takes.
- Settings used: `plan_down = 8`, `plan_up = 40` (capped on purpose: router CPU is unmeasured on real hardware),
  `tests = call, game, everyone`, `test_seconds = 30`, `failover = yes` (rehearsal; the filming take uses `pull`).
- Delay probes must be real, near, steady servers: **8.8.8.8 and 9.9.9.9**. **Avoid 1.1.1.1** (answered locally,
  TTL 128). The Test Kit reads `INTENTQOS_TEST_ENDPOINTS='{"probe":["8.8.8.8:53","9.9.9.9:53"]}'`; always start the kit with it.
  Whether the 5 Dec build honours it is **unverified**: check the delay chart / report.
- Router reflectors (estimator pings), to set once: `8.8.8.8 9.9.9.9 9.9.9.10 1.0.0.1` (UCI list `intentqos.engine.reflector`).

## Where things stood when this brief was written (verify; do not assume)
Done: router flashed to 25.12.6; Router Setup installed IntentQoS (first try failed at the package download, a retry got
further; the console on :8080 answered); router password set from the settings file; kit downloaded and the settings file
written; Laptop W sharing the college Wi-Fi and reaching the router.
Not done / unverified: `apply-router-fixes.sh` (the 8 Dec failover fixes); the reflector list; Phone B on the router and
the "4G backup" checklist row; a Test Kit run; OBS; filming; the Operator Console pairing state; engine CPU on the router.

## Rules (the human has not approved anything not listed here)
- **Ask before:** any `sudo`; changing the router's password, network, firewall, Wi-Fi or firmware; installing or
  removing router packages by hand; restarting the router; touching `~/.local/share/intentqos/`; deleting files; `git push`.
- **Never:** flash firmware, run `firstboot`/factory reset, touch the router's NAND/NOR switch, or press Ctrl+C
  on `intentqos-start` while Router Setup is working. Never leave Cloudflare WARP connected on this laptop
  (`warp-cli disconnect`: it tunnels all traffic, so IntentQoS cannot classify it). Never print secrets. Never act on Laptop W.
- Read-only checks are fine without asking. Prefer small commands and show what they will do.
- One-time convenience worth proposing: `ssh-copy-id root@192.168.1.1` so you can run router commands without the
  password prompt each time (adds this laptop's key to the router; ask first).

## Your tasks, in order
1. **Read the repo docs above**, then confirm the picture with read-only checks:
   `ip -4 -br addr`, `ip route get 8.8.8.8` (must say `via 192.168.1.1 dev eno1`), `warp-cli status` (must be disconnected),
   `ping -c3 192.168.1.1`, `ping -c3 8.8.8.8`, `ls -la ~/IntentQoS-Kit`, and the settings file *keys only*
   (`sed -E 's/(password|pin)[^#]*=.*/\1 = <hidden>/I' "$HOME/IntentQoS-Kit/IntentQoS Kit Settings.txt"`).
2. **Router state** (ssh; the human may have to type the password once): `cat /etc/openwrt_release`,
   `ps w | grep '[i]ntentqos'` (engine, watchdog, agent should run), `ip route`, `logread -e intentqos | tail -30`,
   `cat /tmp/intentqos-install.log | tail -30`, `apk info | grep -E 'python3-light|tc-full|kmod-sched|kmod-usb-net'`.
3. **Router health through the API** without printing the key:
   `KEY=$(ssh root@192.168.1.1 cat /etc/intentqos/admin.key)` then
   `curl -s -H "Authorization: Bearer $KEY" http://192.168.1.1:8080/api/state | python3 -m json.tool | head -60`.
   Healthy: engine running, backend cake or htb, rates adapting, no red error, watchdog armed, `failover` block present.
4. **Apply the fixes** (ask first): `sh ~/IntentQoS-Kit/apply-router-fixes.sh 192.168.1.1`, then the reflector list:
   `ssh root@192.168.1.1 "uci -q delete intentqos.engine.reflector; for r in 8.8.8.8 9.9.9.9 9.9.9.10 1.0.0.1; do uci add_list intentqos.engine.reflector=\$r; done; uci commit intentqos; /etc/init.d/intentqos restart"`.
5. **Phone B:** ask the human to plug it into the router's USB-A (USB tethering on, Wi-Fi off, mobile data on). Verify:
   `ssh root@192.168.1.1 'ip route; ifstatus iq4g | head -20'` shows a default route via the phone with metric 20.
6. **Bring the kit up** (never Ctrl+C during install): `cd ~/IntentQoS-Kit && INTENTQOS_TEST_ENDPOINTS='{"probe":["8.8.8.8:53","9.9.9.9:53"]}' ./intentqos-start`.
   Watch `~/.local/share/intentqos/logs/start.log` and `router-setup.log`; report each checklist row.
7. **Monitor during a Test Kit run:** every ~10 s read the API state (above): engine CPU (`proc.cpu_pct`; if the router's
   engine sits near 100 % tell the human at once, `plan_up` may need lowering), rates, delay, `failover.state`.
   After a failover test, **check no stale route is left**: `ssh root@192.168.1.1 "ip route | grep 'metric 3'"` must print nothing.
8. **Report back** a short summary: what ran, numbers (call/game/everyone p99 off vs on, failover seconds, engine CPU), and
   anything odd. The Test Kit report (`.html` and `.json`) is in `~/Documents/IntentQoS Reports/`.

## Troubleshooting you will probably need
- *Router Setup: "could not download package lists"* → router internet: check Laptop W sharing, `ssh ... apk update`, router clock (`date`),
  `dig @192.168.1.1 downloads.openwrt.org`.
- *Checklist "4G backup" waiting* → phone not on USB-A, tethering off, charge-only cable, or phone Wi-Fi on.
- *Engine not running* → `logread -e intentqos`; `/etc/init.d/intentqos restart` (ask first).
- *No before/after difference* → WARP on, plan speeds wrong, someone else using the line, or the college is quiet (grade A/B).
- *Delay chart wild or flat 3 ms* → the probe env var was not applied or 1.1.1.1 is being used; say so.
- *Laptop W stops sharing* (sleep, reboot, college re-login) → tell the human; nothing to fix from here.

## Filming (details in `video/SHOTLIST.md`)
Settings for the main take: `tests = call, game, everyone`, `test_seconds = 30`, `failover = pull`, probes as above.
Screen recording: OBS Studio, 1920×1080 30 fps, Screen Capture (PipeWire), audio muted; one unbroken file
`C01_C03` from the double-click through the results table. Never show the settings file, router password, router key,
PIN or Wi-Fi password on screen (tell the human if one appears). The brief wants the demo on Linux, so no Windows on screen.
Clips and the report go back to the cloud session (the human uploads them) to be cut into the final MP4 (`video/assemble.py`).

## Do not forget
The repo is public. Do not commit secrets, the kit's binaries, footage, or this laptop's logs. If you change code, work on a
branch and tell the human; the cloud session owns `main`.
