#!/bin/sh
# IntentQoS router installer: OpenWrt 21.02 or newer, prplOS, GL.iNet firmware (opkg or apk).
# Reference router: Banana Pi OpenWrt One (MediaTek MT7981B, board "openwrt,one").
#
#   sh install.sh [--down 100] [--up 100] [--controller https://IP:8443 --claim CODE --pubkey HEX --ca FILE]
#                 [--serial S] [--no-deps] [--no-start] [--keep-offload] [--no-qos-map]
#                 [--wifi-ssid NAME --wifi-key PASSWORD [--wifi-country IN]] [--no-4g]
#
# --no-4g: do not set up the 4G backup line (an Android phone's USB tethering on the router's USB port).
#
# --wifi-*: turn the router's Wi-Fi on with this name and password when it is not set up yet (a new OpenWrt
# router ships with its radios off). Wi-Fi that already has a password is left as it is.
#
# Run from the unpacked payload directory (IntentQoS Router Setup does this over SSH). Safe to run again:
# an existing configuration is kept and only the options given on the command line change.
# Machine-readable lines start with IQ-STEP / IQ-WARN / IQ-FAIL / IQ-RESULT, and IQ-FIRMWARE when the router's
# firmware itself is the problem (its package feed has no kernel modules for it: update the firmware).

set -u
# The laptop's SSH session may drop half-way (Router Setup closed, Wi-Fi reloaded, the laptop asleep): finish anyway,
# so the router is never left with IntentQoS stopped. Lines for a gone session are dropped; the log keeps them.
trap '' HUP PIPE
HERE=$(cd "$(dirname "$0")" && pwd)
LOG=/tmp/intentqos-install.log
VER=$(cat "$HERE/VERSION" 2>/dev/null || echo "?")
STATE=/etc/intentqos
DOWN="" UP="" CTL="" CLAIM="" PUBKEY="" CA="" SERIAL="" DEPS=1 START=1 OFFLOAD=1 QOSMAP=1 BACKUP4G=1
WSSID="" WKEY="" WCC=""

say()  { echo "IQ-STEP $*"; echo "$(date '+%F %T') $*" >> "$LOG"; }
warn() { echo "IQ-WARN $*"; echo "$(date '+%F %T') WARN $*" >> "$LOG"; }
fail() { echo "IQ-FAIL $*"; echo "$(date '+%F %T') FAIL $*" >> "$LOG"; exit 1; }

while [ $# -gt 0 ]; do
	case "$1" in
		--down) DOWN=$2; shift ;;
		--up) UP=$2; shift ;;
		--controller) CTL=$2; shift ;;
		--claim) CLAIM=$2; shift ;;
		--pubkey) PUBKEY=$2; shift ;;
		--ca) CA=$2; shift ;;
		--serial) SERIAL=$2; shift ;;
		--no-deps) DEPS=0 ;;
		--no-start) START=0 ;;
		--keep-offload) OFFLOAD=0 ;;
		--no-qos-map) QOSMAP=0 ;;
		--no-4g) BACKUP4G=0 ;;
		--wifi-ssid) WSSID=$2; shift ;;
		--wifi-key) WKEY=$2; shift ;;
		--wifi-country) WCC=$2; shift ;;
		*) fail "unknown option $1" ;;
	esac
	shift
done

echo "IntentQoS $VER installer" > "$LOG"

# ---------------------------------------------------------------- 1. what is this box?
[ -f /etc/openwrt_release ] || fail "this is not an OpenWrt, prplOS or GL.iNet router (/etc/openwrt_release missing)"
. /etc/openwrt_release
[ "$(id -u)" = 0 ] || fail "run as root"
PM=""
if command -v apk >/dev/null 2>&1 && [ -d /etc/apk ]; then PM=apk
elif command -v opkg >/dev/null 2>&1; then PM=opkg
fi
[ -n "$PM" ] || fail "no package manager found (opkg or apk)"
FW="OpenWrt ${DISTRIB_RELEASE:-?}"
[ -f /etc/glversion ] && FW="GL.iNet firmware $(cat /etc/glversion) (OpenWrt ${DISTRIB_RELEASE:-?})"
case "$(uname -m)" in
	aarch64|arm64) ARCH=aarch64 ;;
	armv7*|armv8l) ARCH=armv7 ;;
	x86_64|amd64) ARCH=x86_64 ;;
	mips*)
		if [ "$(printf '\001\000' | od -An -tu2 | tr -d ' ')" = 1 ]; then ARCH=mipsel
		else fail "big-endian MIPS routers are not supported"; fi ;;
	*) fail "unsupported CPU $(uname -m)" ;;
esac
[ -f "$HERE/bin/iq-capture.$ARCH" ] || fail "payload has no capture helper for $ARCH"
BOARD=$(cat /tmp/sysinfo/board_name 2>/dev/null)
MODEL=$(cat /tmp/sysinfo/model 2>/dev/null)
[ -n "$MODEL" ] || MODEL=$(tr -d '\0' < /proc/device-tree/model 2>/dev/null)
case "$BOARD" in
	openwrt,one) MODEL="Banana Pi OpenWrt One" ;;
esac
say "router: ${MODEL:-unknown model}${BOARD:+ ($BOARD)}, $FW, CPU $ARCH, packages: $PM"

# ---------------------------------------------------------------- 2. dependencies
pm_update() { if [ "$PM" = apk ]; then apk update >>"$LOG" 2>&1; else opkg update >>"$LOG" 2>&1; fi; }
pm_has()    { if [ "$PM" = apk ]; then apk info -e "$1" >/dev/null 2>&1; else opkg status "$1" 2>/dev/null | grep -q "^Status:.* installed"; fi; }
pm_try()    { if [ "$PM" = apk ]; then apk add "$@" >>"$LOG" 2>&1; else opkg install "$@" >>"$LOG" 2>&1; fi; }
# can this package be installed from the feed, with every dependency? (dry run: nothing changes)
pm_can()    { if [ "$PM" = apk ]; then apk add --simulate "$1" >>"$LOG" 2>&1; else opkg install --noaction "$1" >>"$LOG" 2>&1; fi; }
# When one of its settings changes, OpenWrt restarts its DNS and address service and at once sends it a signal, of which it dies while it is
# still starting. After the sixth time within an hour it is not started any more: the home has no names and no addresses, and we get no
# downloads. A full restart begins to count from zero (and is what we use; a mere "reload" is what kills it).
DNS=/etc/init.d/dnsmasq
dns_runs() { ! "$DNS" enabled 2>/dev/null || pidof dnsmasq >/dev/null; }
dns_alive() {
	dns_runs && return
	sleep 6                                  # (it may be between two starts)
	dns_runs && return
	say "the router's DNS and address service had stopped: starting it again"
	"$DNS" restart >/dev/null 2>&1 </dev/null
	sleep 3
}
# a download can break off (a hiccup of the provider, a full line): what the feed does have is asked for again
pm_add() {
	for t in 2 5 10; do
		pm_try "$@" && return 0
		dns_alive
		pm_can "$1" || return 1
		say "the download of $1 broke off: trying again"
		sleep $t
	done
	pm_try "$@"
}
# kernel modules come from a feed built for this exact kernel. Release candidates and development snapshots
# lose theirs (early OpenWrt One units shipped with 24.10.0-rc2), so say so instead of a bare "not found".
# did the feed's package lists download? (a userland package resolves) Tells "no internet or DNS on the router"
# apart from "this firmware's kernel-module feed is gone", which look the same to opkg and apk
feed_ok() {
	for q in $MISSING jq; do case "$q" in kmod-*) continue ;; esac; pm_can "$q" && return 0; done
	return 1
}
feed_fail() {
	fail "the router could not download its package lists from $(sed -En 's#.*(https?://[^/ ]*).*#\1#p' /etc/opkg/distfeeds.conf /etc/apk/repositories.d/distfeeds.list 2>/dev/null | head -1): its internet connection or DNS is not working (see $LOG). Check that its WAN port is cabled to the internet router, then run Router Setup again"
}
firmware_fail() {
	echo "IQ-FIRMWARE ${DISTRIB_RELEASE:-?}"
	fail "this router's firmware (OpenWrt ${DISTRIB_RELEASE:-?}) cannot install the kernel modules IntentQoS needs: its package feed has none for this kernel. Update the router to the current OpenWrt release (Router Setup does it with one click), then install again"
}

NEED="python3-light python3-codecs python3-email python3-urllib python3-openssl python3-logging kmod-sched-core tc-full"
command -v nft >/dev/null 2>&1 || NEED="$NEED nftables"
if [ "$DEPS" = 1 ]; then
	MISSING=""
	for p in $NEED; do pm_has "$p" || MISSING="$MISSING $p"; done
	if [ -n "$MISSING" ]; then
		FREE=$(df -k /overlay 2>/dev/null | awk 'NR==2 {print $4}')
		[ -z "$FREE" ] && FREE=$(df -k / | awk 'NR==2 {print $4}')
		[ "${FREE:-0}" -lt 22000 ] && fail "not enough free flash: ${FREE} KB free, about 22000 KB needed for Python and tc"
		say "installing:$MISSING (a few minutes on a router)"
		dns_alive
		pm_update || warn "package list update reported errors (see $LOG)"
		case "$MISSING" in *kmod-sched-core*) pm_can kmod-sched-core || { feed_ok && firmware_fail; feed_fail; } ;; esac
		for p in $MISSING; do
			pm_add "$p" || {
				# tc-full and tc-tiny are alternatives on older releases: swap them
				if [ "$p" = tc-full ] && pm_has tc-tiny; then
					if [ "$PM" = apk ]; then apk del tc-tiny >>"$LOG" 2>&1; else opkg remove tc-tiny >>"$LOG" 2>&1; fi
					pm_add tc-full || fail "could not install tc-full (see $LOG)"
				elif [ "$p" = nftables ]; then
					pm_add nftables-json || pm_add nftables-nojson || fail "could not install nftables (see $LOG)"
				else
					case "$p" in kmod-*) pm_can "$p" || { feed_ok && firmware_fail; feed_fail; } ;; esac
					fail "could not install $p: check the router's internet connection (see $LOG)"
				fi
			}
		done
	fi
	pm_has kmod-sched-cake || pm_add kmod-sched-cake || warn "CAKE is not available on this firmware: HTB shaping will be used"
	# counting inside the kernel costs a third of copying every header; from Linux 6.6 on it needs no package, and without it all works too
	case "$(uname -r)" in
		5.*|6.[0-5].*) pm_has kmod-sched-bpf || pm_add kmod-sched-bpf || true ;;
	esac
fi
command -v python3 >/dev/null 2>&1 || fail "python3 is missing (run without --no-deps)"
# after a download that broke off, apk can count a package as installed although a library of it is missing
python_whole() { python3 -c 'import ssl, json, hmac, http.server, urllib.request, ipaddress, dataclasses, logging, email, encodings.idna' 2>>"$LOG"; }
python_whole || { [ "$DEPS" = 1 ] && say "completing Python" && { pm_update; pm_add $NEED; }; python_whole; } \
	|| fail "Python on this router is missing standard modules: run Router Setup again (see $LOG)"
command -v tc >/dev/null 2>&1 || fail "tc is missing (run without --no-deps)"
command -v nft >/dev/null 2>&1 || fail "nft is missing (run without --no-deps)"
PYV=$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')
say "dependencies ready: Python $PYV, $(tc -V 2>&1 | head -1), $(nft -v 2>&1)"

# ---------------------------------------------------------------- 3. files
[ -x /etc/init.d/intentqos ] && /etc/init.d/intentqos stop >/dev/null 2>&1
mkdir -p /usr/lib/intentqos "$STATE"
rm -rf /usr/lib/intentqos/intentqos
# a version the operator sent earlier would be started instead of this one (trial.sh): installing by hand takes over
rm -rf "$STATE/slot" "$STATE/slot.trial" "$STATE/update.json" /usr/lib/intentqos-versions
cp -R "$HERE/files/." / || fail "could not copy files (flash full?)"
# dnsmasq turns on its DHCP script only when it starts and finds hotplug handlers: restart it once so the
# device-identity hook (/etc/hotplug.d/dhcp/90-intentqos) runs on the next lease (DNS/DHCP pause for ~1 s)
"$DNS" enabled 2>/dev/null && "$DNS" restart >/dev/null 2>&1 </dev/null
cp "$HERE/bin/iq-capture.$ARCH" /usr/sbin/iq-capture
chmod 0755 /usr/sbin/iq-capture /etc/init.d/intentqos /usr/sbin/intentqos-uci /usr/sbin/intentqos-ctl /etc/hotplug.d/net/30-intentqos-4g \
	/usr/lib/intentqos/uninstall.sh
cp "$HERE/VERSION" "$HERE/BUILD" /usr/lib/intentqos/
say "files installed to /usr/lib/intentqos"

# ---------------------------------------------------------------- 4. configuration (detected)
iface_dev() { ubus call "network.interface.$1" status 2>/dev/null | jsonfilter -e '@.l3_device' 2>/dev/null; }
iface_ip()  { ubus call "network.interface.$1" status 2>/dev/null | jsonfilter -e '@["ipv4-address"][0].address' 2>/dev/null; }
iface_len() { ubus call "network.interface.$1" status 2>/dev/null | jsonfilter -e '@["ipv4-address"][0].mask' 2>/dev/null; }

NEWCFG=0
if [ ! -f /etc/config/intentqos ]; then
	cp "$HERE/defaults/intentqos.config" /etc/config/intentqos
	NEWCFG=1
fi
LAN=$(iface_dev lan); [ -n "$LAN" ] || LAN=$(uci -q get network.lan.device); [ -n "$LAN" ] || LAN=br-lan
WAN=$(iface_dev wan); [ -n "$WAN" ] || WAN=$(uci -q get network.wan.device); [ -n "$WAN" ] || WAN=$(uci -q get network.wan.ifname)
[ -n "$WAN" ] || fail "could not find the WAN port (network.wan)"
LANIP=$(iface_ip lan); [ -n "$LANIP" ] || LANIP=$(uci -q get network.lan.ipaddr | cut -d/ -f1)
LEN=$(iface_len lan); [ -n "$LEN" ] || LEN=24
[ -n "$LANIP" ] || fail "could not find the router's LAN address"
NET=$(ipcalc.sh "$LANIP/$LEN" 2>/dev/null | sed -n 's/^NETWORK=//p')
[ -n "$NET" ] || NET=$(echo "$LANIP" | cut -d. -f1-3).0
uci -q batch <<EOF
set intentqos.engine.lan='$LAN'
set intentqos.engine.wan='$WAN'
delete intentqos.engine.lan_subnet
add_list intentqos.engine.lan_subnet='$NET/$LEN'
set intentqos.engine.api_listen='$LANIP:8080'
EOF
[ -n "$DOWN" ] && uci set intentqos.engine.down_mbit="$DOWN"
[ -n "$UP" ] && uci set intentqos.engine.up_mbit="$UP"
if [ -n "$CTL" ]; then
	[ -n "$CLAIM" ] || fail "--controller needs --claim"
	uci set intentqos.agent.enabled=1
	uci set intentqos.agent.controller_url="$CTL"
	uci set intentqos.agent.claim_code="$CLAIM"
	uci set intentqos.agent.discover=1             # find the Operator Console again if its address changes
	[ -n "$PUBKEY" ] && uci set intentqos.agent.release_pubkey="$PUBKEY"
	[ -n "$SERIAL" ] && uci set intentqos.agent.serial="$SERIAL"
	if [ -n "$CA" ]; then
		cp "$CA" "$STATE/operator-ca.pem" || fail "could not copy the Operator Console certificate ($CA)"
		uci set intentqos.agent.ca_file="$STATE/operator-ca.pem"
	fi
	rm -f "$STATE/agent.json"        # a new pairing enrols again
fi
uci commit intentqos
say "configured: LAN $LAN ($NET/$LEN, console on $LANIP:8080), WAN $WAN, plan $(uci -q get intentqos.engine.down_mbit)/$(uci -q get intentqos.engine.up_mbit) Mbit/s"

# ---------------------------------------------------------------- 5. things that would bypass or fight the shaper
SAVED="$STATE/saved-settings"
if [ "$OFFLOAD" = 1 ]; then
	[ -f "$SAVED" ] || : > "$SAVED"
	for opt in flow_offloading flow_offloading_hw; do
		cur=$(uci -q get "firewall.@defaults[0].$opt")
		if [ "$cur" = 1 ]; then
			grep -q "^firewall.@defaults\[0\].$opt=" "$SAVED" || echo "firewall.@defaults[0].$opt=1" >> "$SAVED"
			uci set "firewall.@defaults[0].$opt=0"
			CHANGED_FW=1
		fi
	done
	if [ "${CHANGED_FW:-0}" = 1 ]; then
		uci commit firewall
		/etc/init.d/firewall restart >>"$LOG" 2>&1
		say "turned off flow offloading (offloaded packets skip the shaper); uninstall restores it"
	fi
	for svc in sqm qos gl_qos; do
		if [ -x "/etc/init.d/$svc" ] && /etc/init.d/$svc enabled 2>/dev/null; then
			/etc/init.d/$svc stop >>"$LOG" 2>&1
			/etc/init.d/$svc disable >>"$LOG" 2>&1
			grep -q "^service.$svc=" "$SAVED" || echo "service.$svc=enabled" >> "$SAVED"
			say "stopped the router's own $svc service (two shapers would fight); uninstall restores it"
		fi
	done
	[ -d /sys/module/mtkhnat ] && warn "MediaTek hardware NAT is loaded: turn off 'Network Acceleration' in the GL.iNet admin panel if shaping has no effect"
	[ -d /sys/module/shortcut_fe ] && warn "Shortcut-FE acceleration is loaded: turn it off in the router's admin panel if shaping has no effect"
fi

# ---------------------------------------------------------------- 5a. Wi-Fi on (a new router ships with it off)
WIFI_RELOAD=0 WIFI_SET=0 WIFI_NOW=""
if [ -n "$WSSID" ] && [ -f /etc/config/wireless ]; then
	RADIOS=$(uci -q show wireless | sed -n 's/^wireless\.\([^.=]*\)=wifi-device$/\1/p')
	APS=$(uci -q show wireless | sed -n 's/^wireless\.\([^.=]*\)=wifi-iface$/\1/p')
	# set up already? an access point that is on, on a radio that is on, with a password
	for sec in $APS; do
		[ "$(uci -q get "wireless.$sec.mode")" = ap ] || continue
		[ "$(uci -q get "wireless.$sec.disabled")" = 1 ] && continue
		r=$(uci -q get "wireless.$sec.device")
		[ "$(uci -q get "wireless.$r.disabled")" = 1 ] && continue
		case "$(uci -q get "wireless.$sec.encryption")" in ""|none|owe) continue ;; esac
		WIFI_NOW=$(uci -q get "wireless.$sec.ssid")
		break
	done
	if [ -z "$RADIOS" ]; then
		warn "this router has no Wi-Fi radios configured: Wi-Fi left as it is"
	elif [ -n "$WIFI_NOW" ]; then
		say "Wi-Fi is already set up (\"$WIFI_NOW\"): left as it is"
	else
		ENC=psk2 ENCNAME="WPA2"
		if hostapd -vsae >/dev/null 2>&1 || wpad -vsae >/dev/null 2>&1; then ENC=sae-mixed ENCNAME="WPA2/WPA3"; fi
		# not saved for uninstall: the household's Wi-Fi stays on if IntentQoS is removed
		BANDS=""
		for r in $RADIOS; do
			uci set "wireless.$r.disabled=0"
			[ -n "$WCC" ] && uci set "wireless.$r.country=$WCC"
			b=$(uci -q get "wireless.$r.band"); [ -n "$b" ] || b=$(uci -q get "wireless.$r.hwmode")
			case "$b" in 2g|11g|11b|11n) BANDS="$BANDS 2.4" ;; 5g|11a) BANDS="$BANDS 5" ;; 6g) BANDS="$BANDS 6" ;; *) BANDS="$BANDS ?" ;; esac
			ap=""
			for sec in $APS; do
				[ "$(uci -q get "wireless.$sec.device")" = "$r" ] && [ "$(uci -q get "wireless.$sec.mode")" = ap ] && { ap=$sec; break; }
			done
			if [ -z "$ap" ]; then
				ap=$(uci add wireless wifi-iface)
				uci set "wireless.$ap.device=$r"
				uci set "wireless.$ap.mode=ap"
			fi
			uci set "wireless.$ap.network=lan"
			uci set "wireless.$ap.ssid=$WSSID"
			uci set "wireless.$ap.encryption=$ENC"
			uci set "wireless.$ap.key=$WKEY"
			uci set "wireless.$ap.disabled=0"
		done
		uci commit wireless
		WIFI_RELOAD=1 WIFI_SET=1 WIFI_NOW=$WSSID
		BANDS=$(echo $BANDS | sed 's/ / and /g')
		say "Wi-Fi on: \"$WSSID\" ($BANDS GHz, $ENCNAME${WCC:+, country $WCC}); it comes up a few seconds after setup finishes"
	fi
fi

# ---------------------------------------------------------------- 5b. Wi-Fi: DSCP -> access category (QoS Map Set)
# IntentQoS marks calls EF, video AF41 and bulk CS1. The QoS Map Set tells the access point (and phones that
# support it) which Wi-Fi access category each DSCP goes to. Current OpenWrt already sets a default map (RFC 8325
# with the RFC 8622 update, where CS1 is best effort); IntentQoS's map follows RFC 8325's table, where CS1 is
# background, so its bulk marks also yield on the air. The old value is saved and put back on uninstall.
if [ "$QOSMAP" = 1 ] && [ -f /etc/config/wireless ]; then
	MAP=$(python3 -c 'import sys; sys.path.insert(0, "/usr/lib/intentqos"); from intentqos.wifi import qos_map_set; print(qos_map_set())' 2>>"$LOG")
	if [ -n "$MAP" ]; then
		[ -f "$SAVED" ] || : > "$SAVED"
		for sec in $(uci -q show wireless | sed -n 's/^wireless\.\([^.=]*\)=wifi-iface$/\1/p'); do
			[ "$(uci -q get "wireless.$sec.mode")" = "ap" ] || continue
			cur=$(uci -q get "wireless.$sec.iw_qos_map_set")
			[ "$cur" = "$MAP" ] && continue
			grep -q "^wireless\.$sec\.iw_qos_map_set=" "$SAVED" || echo "wireless.$sec.iw_qos_map_set=${cur:-__unset__}" >> "$SAVED"
			uci set "wireless.$sec.iw_qos_map_set=$MAP"
			WIFI_RELOAD=1
		done
		if [ "$WIFI_RELOAD" = 1 ]; then
			uci commit wireless
			say "Wi-Fi QoS map set (DSCP to access category, RFC 8325); Wi-Fi reloads a few seconds after setup finishes"
		fi
	fi
fi

# ---------------------------------------------------------------- 5c. 4G backup line: a phone's USB tethering
# An Android phone on the router's USB port with USB tethering on appears as a USB network device (RNDIS, NCM or
# CDC Ethernet). It becomes interface iq4g (DHCP from the phone, metric 20) in the firewall's wan zone, below the
# fibre (metric 10). IntentQoS's failover watcher moves the internet to it when the fibre stops answering, and
# back. Everything changed here is listed in saved-settings and undone by uninstall.
BACKUP_NOTE="off"
if [ "$BACKUP4G" = 1 ] && [ -f /etc/config/network ] && [ -f /etc/config/firewall ]; then
	USBNET_OK=1
	if [ "$DEPS" = 1 ]; then
		for p in kmod-usb-net-rndis kmod-usb-net-cdc-ncm kmod-usb-net-cdc-ether; do
			pm_has "$p" || pm_add "$p" || { USBNET_OK=0; warn "could not install $p: a phone's USB tethering may not work as the 4G backup (see $LOG)"; }
		done
	fi
	[ -f "$SAVED" ] || : > "$SAVED"
	NWCH=0
	if [ -z "$(uci -q get network.iq4g)" ]; then
		uci set network.iq4g=interface
		uci set network.iq4g.proto=dhcp
		uci set network.iq4g.device=usb0
		uci set network.iq4g.metric=20
		uci set network.iq4g.intentqos=1                 # ours: uninstall deletes it
		grep -q "^network.iq4g=" "$SAVED" || echo "network.iq4g=__created__" >> "$SAVED"
		NWCH=1
	fi
	if [ -z "$(uci -q get network.wan.metric)" ]; then
		uci set network.wan.metric=10
		grep -q "^network.wan.metric=" "$SAVED" || echo "network.wan.metric=__unset__" >> "$SAVED"
		NWCH=1
	fi
	ZONE=""
	for z in $(uci -q show firewall | sed -n "s/^firewall\.\([^.=]*\)\.name='\?wan'\?$/\1/p"); do ZONE=$z; break; done
	if [ -n "$ZONE" ]; then
		if ! uci -q get "firewall.$ZONE.network" | tr ' ' '\n' | grep -qx iq4g; then
			uci add_list "firewall.$ZONE.network=iq4g"
			grep -q "^firewall-list.$ZONE.network=iq4g" "$SAVED" || echo "firewall-list.$ZONE.network=iq4g" >> "$SAVED"
			uci commit firewall
			/etc/init.d/firewall reload >>"$LOG" 2>&1
		fi
	else
		warn "no firewall zone named wan: the 4G backup line is not in a firewall zone (NAT will not work on it)"
	fi
	if [ "$NWCH" = 1 ]; then
		uci commit network
		/etc/init.d/network reload >>"$LOG" 2>&1
	fi
	sleep 3
	if [ -n "$(ubus call network.interface.iq4g status 2>/dev/null | jsonfilter -e '@.up' 2>/dev/null | grep true)" ]; then
		BACKUP_NOTE="connected"
		say "4G backup line ready: a phone is connected by USB tethering; failover is automatic"
	elif [ "$USBNET_OK" = 1 ]; then
		BACKUP_NOTE="waiting"
		say "4G backup line set up: plug an Android phone into the router's USB port and turn on USB tethering (Settings > Hotspot & tethering); failover is automatic"
	else
		BACKUP_NOTE="no-drivers"
		warn "4G backup line set up, but the USB tethering drivers did not install: run Router Setup again (it installs them) once the router has internet"
	fi
fi

# ---------------------------------------------------------------- 6. start and check
if [ "$START" = 1 ]; then
	/etc/init.d/intentqos enable
	/etc/init.d/intentqos restart >>"$LOG" 2>&1
	OK=0
	i=0
	while [ $i -lt 40 ]; do
		i=$((i + 1))
		if wget -q -T 2 -O /tmp/intentqos-health.json "http://$LANIP:8080/api/healthz" 2>/dev/null; then OK=1; break; fi
		sleep 1
	done
	[ "$OK" = 1 ] || fail "the engine did not start within 40 s; see: logread -e intentqos"
	say "engine running"
fi
dns_alive                                    # (the network was set up anew in between)
KEY=$(cat "$STATE/admin.key" 2>/dev/null)
SER=$(uci -q get intentqos.agent.serial)
if [ "$WIFI_RELOAD" = 1 ]; then          # after the result: setup may be running over this Wi-Fi
	( sleep 5; wifi reload ) >/dev/null 2>&1 </dev/null &
fi
# IQ-RESULT is JSON: a Wi-Fi name or model with a quote or backslash must not break it (Router Setup reads it)
jesc() { printf '%s' "$1" | tr -d '"\\' | tr -d '\000-\037'; }
echo "IQ-RESULT {\"ok\":true,\"version\":\"$VER\",\"firmware\":\"$(jesc "$FW")\",\"arch\":\"$ARCH\",\"python\":\"$PYV\",\"lan\":\"$LAN\",\"wan\":\"$WAN\",\"lan_ip\":\"$LANIP\",\"subnet\":\"$NET/$LEN\",\"console\":\"http://$LANIP:8080/\",\"key\":\"$KEY\",\"agent\":\"$(uci -q get intentqos.agent.enabled)\",\"serial\":\"$SER\",\"new_config\":$NEWCFG,\"board\":\"$(jesc "$BOARD")\",\"model\":\"$(jesc "$MODEL")\",\"wifi\":\"$(jesc "$WIFI_NOW")\",\"wifi_set\":$WIFI_SET,\"backup4g\":\"$BACKUP_NOTE\"}"
