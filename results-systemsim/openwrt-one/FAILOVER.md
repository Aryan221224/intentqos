# Fibre → 4G failover with an Android phone on the router (emulated), 5 December 2026

> Copied from the bench session's report. Its evidence files (`failover/`, `one-click/`) and the harness in
> `systemsim/openwrt-one/` were not pushed with it; ask that session to push them.

IntentQoS Router Setup (Linux build, hands-off) installed IntentQoS on an emulated Banana Pi OpenWrt One (official
OpenWrt 25.12.6 in a QEMU aarch64 VM, `systemsim/openwrt-one/`) with a third port standing in for an Android phone's
USB tethering: renamed `usb0` in the VM, DHCP from 192.168.42.129 as Android hands out, NAT, and a 20/8 Mbit/s path
to the same emulated internet. Then `failover_check.py` took the fibre away three ways and back, timed from the
router's own state (what the Test Kit watches), with a ping from the laptop every 0.2 s as ground truth.
Not run on the physical router or a real phone yet.

## Results

| The fibre goes away by | Internet on the phone's 4G after | Back on the fibre after | What decided |
|---|---|---|---|
| The Test Kit's drill (`POST /api/failover-drill`) | 0.7 s | 11.5 s after the drill ended | drill; then 10 s of answers through the fibre |
| An outage behind a working fibre link (the ISP drops everything past its router) | 3.6 s | 11.8 s after the outage ended | no answer through the fibre for 3 s; then 10 s of answers |
| The WAN cable pulled out of the router | 1.6 s | 15.6 s after it was plugged back | link down; then 10 s of answers (no flapping on the replug) |

Laptop ping through all of it: 285 sent, 22 lost (7.7 %); the longest gap 3.0 s (the outage, which the watcher
needs 3 s of silence to call). During the drill the upload shaper was on the phone's line
(`qdisc cake 1: root ... bandwidth 18Mbit ... dual-srchost nat ... ack-filter` on usb0) and the fibre port carried
only the kernel's default fq_codel. Evidence: `failover/failover-check.txt` and `.json`.

## Install and uninstall

* Install: the installer created `iq4g` (DHCP, metric 20, device usb0) in the firewall's wan zone and set the
  fibre's metric to 10; the router held both default routes (`via 192.168.1.1 dev eth0 metric 10`,
  `via 192.168.42.129 dev usb0 metric 20`). The engine saw the phone's line at once (`backup: usb0`).
* The USB tethering drivers (`kmod-usb-net-rndis`, `-cdc-ncm`, `-cdc-ether`) are in OpenWrt 25.12.6's package
  index (apk resolved them), but the lab's mirror has no outside access to fetch files it had not cached, so they
  did not download here; the installer warned and carried on. A real router downloads them from openwrt.org. Router
  Setup now installs again on its next run when they are missing.
* Uninstall (`router-setup -host 192.168.50.1 -uninstall`): `iq4g` removed, the wan metric unset, the firewall zone
  no longer mentions iq4g, the hotplug script removed, the engine stopped, one default route left (the fibre's).
  Evidence: `failover/uninstall.txt`.

## Found and fixed while testing

* A pulled cable came back to the fibre at once (the kernel restores its route) and then flipped back to 4G while
  the watcher's hold-down ran: a flap on every replug. The watcher now keeps its own 4G route during a cable pull
  too, so the replug waits for 10 s of answers like any other recovery (`test_link_down_counts_at_once_and_a_replug_waits_for_the_hold_down`).
* Router Setup said "4G backup: not set up" when the drivers had failed but the line worked; it now reports the
  line's real state and names missing drivers.

## Limits

The 4G path is rate-limited, not delayed (the host kernel has no netem); there is no radio, no Android tethering
driver and no phone; the VM's third port is virtio renamed usb0. The kernel-level behaviour (routes, metrics,
carrier, qdiscs) and the IntentQoS code are the real ones.
