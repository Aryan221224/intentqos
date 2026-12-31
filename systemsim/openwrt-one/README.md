# Banana Pi OpenWrt One: first-time setup, emulated

Tests that IntentQoS Router Setup takes a new Banana Pi OpenWrt One from the box to "IntentQoS is running" with
no typing: the real Router Setup program and its real page (hands-off mode, driven by a headless browser that
clicks only what a person would), the real router installer, and official OpenWrt release images.
Results: `results-systemsim/openwrt-one/REPORT.md`.

## What is real and what is emulated

| Part | Here |
|---|---|
| Router firmware | **Real** official OpenWrt images for the armsr/armv8 target (24.10.0, 24.10.8, 25.12.6), same aarch64 userland and package system as the OpenWrt One's mediatek/filogic images |
| Router hardware | QEMU aarch64 VM, 2 x Cortex-A53, 1 GB (as the OpenWrt One) |
| OpenWrt One identity | `factory.sh`: board name `openwrt,one` and model in `/tmp/sysinfo`, eth0 = 2.5G WAN and eth1 = 1G LAN, both radios present and off with the open "OpenWrt" network, no root password: the state a new unit arrives in. The radios are configuration only (no Wi-Fi hardware in the VM, so `hostapd` is absent and the installer picks WPA2; the real router's `wpad-basic-mbedtls` gives WPA2/WPA3) |
| Early units (24.10.0-rc2) | 24.10.0 relabelled `24.10.0-rc2`, and the feed mirror hides that release's kernel-module feed (`rig.sh prep rc2`): what an early OpenWrt One meets |
| Firmware update | **Real**: Router Setup reads downloads.openwrt.org's release list and profiles (through the mirror), downloads the image, checks its SHA-256, and the router runs `sysupgrade -T` and `sysupgrade` |
| ISP router | a namespace on 192.168.1.0/24 (as Airtel and many others): DHCP and DNS, so the router's WAN and LAN clash |
| Internet | `../feedmirror.py`, a caching mirror of downloads.openwrt.org on a public-style address (the real release files, fetched once) |
| Laptop | a namespace on the router's LAN that asks DHCP again when its router stops answering (a real laptop does this when the router's network restart drops its cable link or Wi-Fi) |

## What else runs on this router

With the VM up (`rig.sh net`, `rig.sh vm IMAGE`, `rig.sh prep`, `rig.sh laptop`) and IntentQoS installed:

| Script | Question it answers |
|---|---|
| `update_check.py` | Does a software update keep a good version, and does a bad one (crashes, runs but does not shape, power cut in the middle) go back by itself? |
| `wifi_check.py` | Do channel changes, Wi-Fi name and password changes and their undo work with this release's real hostapd and kernel Wi-Fi stack (simulated radios)? |
| `repair_check.py` | Something breaks (the DNS service stops, the provider's name lookups fail, another program removes the shaping or the packet rules, a helper or the engine dies): is it repaired, and never made worse? Run it on a quiet router and while a download fills the processor |
| `instructions.py`, `iprof.c` | How many instructions does a packet cost: forwarding, counting, packet rules, queues, or the whole engine as it runs? Counted by a QEMU plugin, by kernel function if the debug kernel of the release is at hand |
| `shaper_cpu.py` | The same in processor *time* |

Trust the counted instructions, not the time. The guest executes the same instructions a real Cortex-A53 would, but QEMU
spends thousands of its own on every clock read and every timer. That made a cheap counter inside the kernel look as
expensive as copying every packet, and a trick that saves timer interrupts look 20 to 35 % faster when it was not.

## Running it (Linux, root)

```
apt-get install qemu-system-arm qemu-efi-aarch64 iproute2 dnsmasq-base isc-dhcp-client busybox-static
python3 router/build_payload.py /tmp/p && cp /tmp/p/intentqos-router-*.tar.gz kit/embed/router-payload.tar.gz
(cd kit && go build -tags router -o ../systemsim/openwrt-one/router-setup .)
cd systemsim/openwrt-one && mkdir -p img
curl -o img/24.10.0.img.gz https://downloads.openwrt.org/releases/24.10.0/targets/armsr/armv8/openwrt-24.10.0-armsr-armv8-generic-squashfs-combined-efi.img.gz
curl -o img/25.12.6.img.gz https://downloads.openwrt.org/releases/25.12.6/targets/armsr/armv8/openwrt-25.12.6-armsr-armv8-generic-squashfs-combined-efi.img.gz
./run_full.sh $PWD/img/24.10.0.img.gz $PWD/run-rc2 rc2      # early unit: one click (the firmware update)
./run_full.sh $PWD/img/25.12.6.img.gz $PWD/run-new          # current unit: no clicks
./rig.sh down
```
