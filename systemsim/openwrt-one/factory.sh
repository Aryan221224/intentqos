# A Banana Pi OpenWrt One as it arrives, on the emulated router (run on the router by rig: sendscript.py)
dmesg -n 1
# a third port, when the rig has one, stands in for an Android phone's USB tethering: the real one is called usb0
mkdir -p /etc/hotplug.d/net
echo '[ "$ACTION" = add ] && [ "$INTERFACE" = eth2 ] && { ip link set eth2 down; ip link set eth2 name usb0; ip link set usb0 up; }' > /etc/hotplug.d/net/10-rig-phone
if [ -d /sys/class/net/eth2 ]; then ip link set eth2 down; ip link set eth2 name usb0; ip link set usb0 up; fi
# its ports: eth0 is the 2.5G WAN, eth1 the 1G LAN
uci set network.@device[0].ports='eth1'
uci set network.wan.device='eth0'
uci set network.wan6.device='eth0'
uci commit network
# what /tmp/sysinfo says on an OpenWrt One; rc.local is kept by firmware updates, so this survives them.
# The feed lines are the image's own (from /rom) over plain HTTP: the lab's mirror of downloads.openwrt.org
cat > /etc/rc.local <<'EOF'
mkdir -p /tmp/sysinfo
echo openwrt,one > /tmp/sysinfo/board_name
echo "OpenWrt One" > /tmp/sysinfo/model
for f in /etc/opkg/distfeeds.conf /etc/apk/repositories.d/distfeeds.list; do
  [ -f "/rom$f" ] && cp "/rom$f" "$f" && sed -i 's#https://#http://#' "$f"
done
exit 0
EOF
sh /etc/rc.local
# its radios as a new unit has them: present, switched off, open "OpenWrt"
cat > /etc/config/wireless <<'EOF'
config wifi-device 'radio0'
	option type 'mac80211'
	option path 'platform/soc/18000000.wifi'
	option band '2g'
	option channel '1'
	option htmode 'HE20'
	option disabled '1'

config wifi-iface 'default_radio0'
	option device 'radio0'
	option network 'lan'
	option mode 'ap'
	option ssid 'OpenWrt'
	option encryption 'none'

config wifi-device 'radio1'
	option type 'mac80211'
	option path 'platform/soc/18000000.wifi+1'
	option band '5g'
	option channel '36'
	option htmode 'HE80'
	option disabled '1'

config wifi-iface 'default_radio1'
	option device 'radio1'
	option network 'lan'
	option mode 'ap'
	option ssid 'OpenWrt'
	option encryption 'none'
EOF
if [ "${RC2:-0}" = 1 ] || [ -f /tmp/rig-rc2 ]; then
  sed -i "s/^DISTRIB_RELEASE=.*/DISTRIB_RELEASE='24.10.0-rc2'/; s/^DISTRIB_DESCRIPTION=.*/DISTRIB_DESCRIPTION='OpenWrt 24.10.0-rc2 r28161-ea17e958b9'/" /etc/openwrt_release
fi
/etc/init.d/network restart
sleep 10
echo "board: $(cat /tmp/sysinfo/board_name) / $(cat /tmp/sysinfo/model)"
grep RELEASE /etc/openwrt_release
echo "lan ports: $(uci get network.@device[0].ports), wan: $(uci get network.wan.device)"
echo "wan address: $(ifstatus wan | jsonfilter -e '@["ipv4-address"][0].address')"
echo "wifi: $(uci show wireless | grep -c "disabled='1'") radios off"
echo "root password: $(awk -F: '$1=="root" {print ($2=="" ? "none" : "set")}' /etc/shadow)"
head -1 /etc/opkg/distfeeds.conf 2>/dev/null; head -1 /etc/apk/repositories.d/distfeeds.list 2>/dev/null
