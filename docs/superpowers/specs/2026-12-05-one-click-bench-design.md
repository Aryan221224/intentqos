# One-click bench: Android 4G on the router, one start on Laptop A

Status: proposed, 5 Dec 2026. Builds on `2026-11-27-kit-hands-off-design.md` (hands-off mode, settings file).

## Why

The team films the Round 2 video and runs the Phase 1 tests on a real bench: Banana Pi OpenWrt One, a home
fibre line, an Android phone as the 4G backup, Laptop A (operator + tests), a phone with the household app.
Today that takes five starts on two laptops plus a cable moved by hand at the right moment. The team wants one
click, everything finding everything, no errors, nothing to think about on filming day.

## Goals

- The Android phone plugs into the router's USB-A port and becomes the router's 4G backup line. Laptop B, the
  4G Bridge and the cable move leave the bench.
- The router fails over to 4G by itself when the fibre side stops working, and back when it recovers. The
  IntentQoS upload shaper follows the active line; the estimator re-learns its rate (as it already does on a
  gateway change).
- The Test Kit's failover test needs no person: it asks the router for a timed "fibre cut" drill. A real cable
  pull from the router's WAN port must also work, for the shot on camera.
- Laptop A: one double-click on a new program, **IntentQoS Start**, brings up the Operator Console, then
  Router Setup, then the Test Kit, in order, each in its own window.
- Router Setup installs everything the 4G line needs; uninstall removes it and restores the router.
- Then: a step-by-step hardware and software setup plan for the team (docs + `Filming day.txt`), and the bench
  wiring diagram updated to the new bench.

## Non-goals

- iPhone tethering on the router (needs usbmuxd and ipheth; poor on OpenWrt). The 4G Bridge stays in the kit as
  the iPhone fallback, unchanged.
- Load balancing over both lines, or mwan3-style policy routing. One active line at a time.
- Merging the four programs into one window.

## Anti-goals (would make this a failure even if it works)

- Any new prompt, typed value or manual step on filming day beyond: plug in, turn on USB tethering, double-click.
- A failover that flaps between lines, or that leaves the router without a default route.
- Firewall or routing changes that survive uninstall.
- Claiming hardware results: everything is tested in emulation until the bench runs.

## Constraints

- Router: OpenWrt 24.10 and 25.12 (opkg and apk), Python stdlib only, ash scripts, netifd/fw4. USB tethering
  needs `kmod-usb-net-rndis`, `kmod-usb-net-cdc-ncm`, `kmod-usb-net-cdc-ether` from the router's feed.
- Kit programs: Go, one code base, build tags; Windows first, Linux too. No code signing.
- Do not commit or push without the team's yes.

## Approaches considered

1. **Failover:** (a) our own watcher plus two netifd WAN interfaces with metrics (picked: small, ours, no clash
   with our nftables marks); (b) OpenWrt's mwan3 (proven, but its own marks and routing tables beside ours, and
   one more package to download).
2. **One click:** (a) a new IntentQoS Start program that launches the existing programs in order (picked: reuses
   tested code, each step visible on camera); (b) merge all programs into the console window (bigger rewrite of
   code not yet run on Windows).
3. **4G source:** Android on the router (picked: the team uses Android); Laptop B bridge (kept for iPhone).

## Design

**Router network (installer).** Adds interface `iq4g` (proto dhcp, the phone's USB network device, metric 20)
to the firewall's `wan` zone and sets `wan` to metric 10 if it has none. A hotplug script brings `iq4g` up when
a tethering device appears. Saved settings let uninstall restore metrics, zone membership and interfaces.

**Failover watcher (router, part of the engine).** Once a second probes the internet through the fibre WAN
device only (the reflectors the estimator already uses). Fibre counts as failed after 3 s of lost probes or link
down; then the watcher adds a default route via the 4G gateway with a metric below the fibre's. It removes that
route after 10 s of good probes through the fibre (hold-down, so no flapping). A drill flag forces "failed" for
a given time. With no 4G line present the watcher does nothing.

**Active line in the engine.** The active WAN is the device of the lowest-metric default route among the
configured WANs. On a change the backend moves the upload root qdisc to the new device (teardown on the old,
setup on the new with the current plan), the flow-offload table's devices are updated, `wan_gateway` changes,
and `estimator.path_changed` runs as today. Downloads are shaped at the LAN side, so they do not move.
`/api/state` gains `wan_active` and `wan_lines` (fibre and 4G: present, up, gateway).

**Router API.** `POST /api/failover-drill {"seconds": N}` (router key, N at most 300) starts the drill;
`DELETE` ends it early. The drill ends by itself.

**Test Kit.** Failover test, when the router reports a 4G line: measures on fibre, starts the drill, notices
the gateway change as today, measures recovery, ends the drill. With no 4G line on the router it falls back to
today's guided cable move (Laptop B). The report says which way the failover happened (drill, cable pull,
cable move).

**IntentQoS Start (new program, build tag `start`).** One window with a four-step checklist: Operator Console
ready; router ready (installed, paired, 4G line seen or "no 4G phone: failover test will be skipped/guided");
phone app (the console's QR); tests. It launches the sibling programs from its folder: the console first, waits
for it to answer locally, then Router Setup in hands-off mode, waits for it to report ready, then the Test Kit.
Programs already running are not started twice. It uses the same settings file.

**Docs.** `docs/KIT.md`, `Filming day.txt` and a new `docs/BENCH_SETUP.md`: the full hardware and software
setup, step by step, for the new bench, including Android specifics (USB tethering on, Phone B off Wi-Fi so it
shares mobile data, mobile data use of a test run). The wiring diagram is redrawn for the new bench.

## Testing (emulation)

- Unit tests: watcher state machine (fail after 3 s, hold-down 10 s, drill, no 4G line), active-line choice,
  backend qdisc move, API drill limits.
- systemsim OpenWrt One emulation: a second WAN device standing in for the phone's `usb0`; install, failover by
  drill and by link down, recovery, uninstall restores everything.
- Test Kit end to end against the emulated router with the drill.
- IntentQoS Start: launch order and "already running" on Linux; Windows build compiled and checked statically
  (no Windows machine here).

## Left to the builder

Exact probe interval and thresholds within the above; how the tethering device is matched (name pattern vs
driver); the Start window's look (reuse the kit's CSS); log wording.
