# Banana Pi OpenWrt One: first-time setup (emulated), 3 December 2026

IntentQoS Router Setup (Linux build of the same Go code as the Windows program) in hands-off mode, against an
emulated new Banana Pi OpenWrt One behind an ISP router that also uses 192.168.1.0/24. How it is built, and
what is real and what is emulated: `systemsim/openwrt-one/README.md`. Not run on a physical OpenWrt One yet.

## Results

| Scenario | Person's actions | Time (emulated router) | Result |
|---|---|---|---|
| Early unit: OpenWrt 24.10.0-rc2, kernel-module feed gone | double-click, then **one click** on "Update to OpenWrt 24.10.8" | 10 min 1 s (firmware update 5 min 20 s, dependencies 2 min 32 s) | IntentQoS 2.0.0 running on OpenWrt 24.10.8 |
| Retake on the same router (second double-click) | double-click | 50 s | reinstalled; password, network and Wi-Fi left as they were |
| Current unit: OpenWrt 25.12.6 (apk) | double-click | 2 min 9 s | IntentQoS 2.0.0 running |
| Uninstall (25.12.6) | `router-setup -host … -uninstall` | seconds | engine stopped, shaping removed, Wi-Fi QoS map restored, **Wi-Fi left on** |

What Router Setup did on a new unit, in order (`early-openwrt-one-rc2-timeline.txt`):

1. Found the router at 192.168.1.1, signed in with no password (a new OpenWrt router has none), and recognised
   the board: "Banana Pi OpenWrt One · IntentQoS's reference router" (`1-router-card.png`).
2. Set the admin password from `router_password` in the kit settings file.
3. Saw that the router's WAN address (192.168.1.106, from the ISP router) is inside its own home network
   (192.168.1.1/24), moved the home network to 192.168.50.1/24, waited for the laptop's new address and signed
   in again at 192.168.50.1 (38 s).
4. On 24.10.0-rc2: the installer found the package lists downloadable but no kernel modules for this kernel, and
   said so (`IQ-FIRMWARE`); the page offered "Update to OpenWrt 24.10.8 (official image for the Banana Pi OpenWrt
   One, settings kept)" (`2-firmware-offered.png`). One click: download from downloads.openwrt.org, SHA-256
   checked against openwrt.org's published value, `sysupgrade -T` passed, image written keeping settings, router
   back on 24.10.8, Router Setup signed in again by itself and installed.
5. Installed Python 3.11 (3.13 on 25.12.6), tc and nftables from the real release feeds; configured LAN br-lan,
   WAN eth0 (the OpenWrt One's 2.5G port); turned both radios on with `wifi_name` / `wifi_password`, country IN;
   set the Wi-Fi QoS map; started the engine (`3-done.png`, router key hidden).

Checked on the router afterwards, over its serial console: release 24.10.8, board `openwrt,one`, LAN
192.168.50.1, WAN 192.168.1.106 on eth0, root password set, radio0/radio1 enabled with country IN, both access
points "IntentQoS" with a password, engine health `{"ok": true}`, service enabled, CAKE on eth0; the laptop
reached the router console at http://192.168.50.1:8080/.

## Found and fixed while testing

* The installer called any failed kernel-module install a firmware problem, including when the router could not
  download its package lists at all. It now checks that the lists downloaded (a userland package resolves)
  before offering a firmware update, and otherwise says the router's internet or DNS is not working.
* Router Setup checked the router's internet with a ping only. It now also checks name lookup (DNS) and says so
  before installing.
* The firmware offer named the board by its OpenWrt id (`openwrt,one`); it now says "Banana Pi OpenWrt One".
* A retake showed "Wi-Fi: not changed"; it now shows the network the router already has.

## Limits

* Emulated: the VM has no radios, so Wi-Fi is checked as configuration (the real router brings the radios up
  with `wifi reload`), and WPA3 (SAE) is not exercised (the VM has no `hostapd`).
* The early unit is emulated by relabelling 24.10.0 and hiding its kernel-module feed; the real 24.10.0-rc2 image
  for this board is no longer published.
* Firmware updates are not without risk on any router: the OpenWrt One keeps a recovery copy of OpenWrt on its
  NOR flash (boot switch), described in `docs/KIT.md`.
