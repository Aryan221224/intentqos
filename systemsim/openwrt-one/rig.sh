#!/bin/bash
# OpenWrt One rig: one OpenWrt VM set up as a new Banana Pi OpenWrt One arrives, an ISP router that also uses
# 192.168.1.0/24, a feed mirror for downloads.openwrt.org, and a "laptop" namespace on the router's LAN.
#
#   rig.sh net                      networks, ISP router (DHCP/DNS), mirror; with PINGS=0 a network that lets no ping through, as a
#                                   company's guest Wi-Fi: whatever is ICMP is dropped; dnsmasq answers names at those addresses
#   rig.sh vm IMAGE.img.gz          boot the router VM (WAN = eth0, LAN = eth1 as on the OpenWrt One)
#   rig.sh prep [rc2]               factory state of an OpenWrt One (board name, Wi-Fi off, no password);
#                                   rc2: relabel the firmware 24.10.0-rc2 (the mirror then hides its kmods feed)
#   rig.sh laptop                   DHCP on the laptop, re-asking when the router's network moves
#   rig.sh phone                    (with PHONE=1 at "vm") an Android phone's USB tethering on the router's third
#                                   port: DHCP 192.168.42.0/24 from 192.168.42.129, NAT, a 4G-like path (20/8 Mbit/s,
#                                   +30 ms, no ICMP timestamps) to the same internet. In the VM the port is renamed usb0 (factory.sh)
#   rig.sh fibre cut|ok|pull|plug   ISP outage behind a working link | normal | WAN cable out | back in
#   rig.sh down                     stop everything
set -u
D=$(cd "$(dirname "$0")" && pwd)
CON="python3 $D/../con.py $D/vm/serial.sock --quiet"
case "${1:-}" in
net)
  ip netns add isp; ip netns add lap
  ip netns exec isp ip link set lo up; ip netns exec lap ip link set lo up
  for a in 1.1.1.1 8.8.8.8 9.9.9.9 208.67.220.220; do ip netns exec isp ip addr add $a/32 dev lo; done
  ip link add rmir type veth peer name ispup
  ip link set ispup netns isp
  ip addr add 11.77.0.1/30 dev rmir; ip link set rmir up
  ip netns exec isp ip addr add 11.77.0.2/30 dev ispup; ip netns exec isp ip link set ispup up
  ip netns exec isp sysctl -qw net.ipv4.ip_forward=1
  ip netns exec isp nft -f - <<'EOF'
table ip nat {
  chain post {
    type nat hook postrouting priority 100;
    oifname "ispup" masquerade
  }
}
# as on the internet: some of the addresses that are asked for the delay give timestamps, the others only an echo
table ip answers {
  chain in {
    type filter hook input priority 0;
    ip daddr { 1.1.1.1, 8.8.8.8 } icmp type timestamp-request drop
  }
}
EOF
  if [ "${PINGS:-1}" = 0 ]; then
    ip netns exec isp nft add rule ip answers in iifname '{ "wan0", "isp4g" }' meta l4proto icmp drop
    ip netns exec isp nft add chain ip answers through '{ type filter hook forward priority 0; }'
    ip netns exec isp nft add rule ip answers through meta l4proto icmp drop
  fi
  mkdir -p "$D/mirror"
  nohup python3 "$D/../feedmirror.py" 11.77.0.1 80 "$D/mirror" "$D/mirror.log" > "$D/mirror.out" 2>&1 &
  echo $! > "$D/mirror.pid"
  ;;
isp-up)   # after the VM created wan0 and it moved into the isp namespace
  ip netns exec isp ip addr add 192.168.1.1/24 dev wan0; ip netns exec isp ip link set wan0 up
  ip netns exec isp dnsmasq --pid-file="$D/dnsmasq.pid" --interface=wan0 --bind-interfaces --no-resolv --no-hosts \
     --dhcp-range=192.168.1.100,192.168.1.150,12h --dhcp-option=3,192.168.1.1 --dhcp-option=6,192.168.1.1 \
     --host-record=downloads.openwrt.org,11.77.0.1 --host-record=openwrt.org,11.77.0.1 --filter-AAAA --log-facility="$D/dnsmasq.log" --log-dhcp
  ;;
vm)
  mkdir -p "$D/vm"; cd "$D/vm"
  gunzip -c "$2" > disk.img 2>/dev/null
  cp /usr/share/AAVMF/AAVMF_VARS.fd vars.fd
  ip tuntap add dev wan0 mode tap; ip tuntap add dev lan0 mode tap
  PH=""
  if [ "${PHONE:-0}" = 1 ]; then
    ip tuntap add dev ph0 mode tap
    PH="-netdev tap,id=phone,ifname=ph0,script=no,downscript=no -device virtio-net-pci,netdev=phone,mac=52:54:00:0e:00:03"
  fi
  N="csum=off,gso=off,guest_tso4=off,guest_tso6=off,guest_ecn=off,guest_ufo=off,host_tso4=off,host_tso6=off,host_ecn=off,host_ufo=off"
  qemu-system-aarch64 -name one -M virt -accel tcg,tb-size=256 -cpu cortex-a53 -smp 2 -m 1024 \
    -drive if=pflash,format=raw,readonly=on,file=/usr/share/AAVMF/AAVMF_CODE.no-secboot.fd -drive if=pflash,format=raw,file=vars.fd \
    -drive if=none,id=d0,format=raw,file=disk.img -device virtio-blk-pci,drive=d0 \
    -netdev tap,id=wan,ifname=wan0,script=no,downscript=no -device virtio-net-pci,netdev=wan,mac=52:54:00:0e:00:01,$N \
    -netdev tap,id=lan,ifname=lan0,script=no,downscript=no -device virtio-net-pci,netdev=lan,mac=52:54:00:0e:00:02,$N $PH \
    -display none -chardev socket,id=ser0,path=$PWD/serial.sock,server=on,wait=off,logfile=$PWD/serial.log -serial chardev:ser0 -monitor unix:$PWD/mon.sock,server,nowait -pidfile qemu.pid -daemonize
  sleep 1
  ip link set wan0 netns isp; ip link set lan0 netns lap
  ip netns exec lap ip link set lan0 up
  "$D/rig.sh" isp-up
  if [ "${PHONE:-0}" = 1 ]; then "$D/rig.sh" phone; fi
  ;;
phone)
  ip netns add phone; ip netns exec phone ip link set lo up
  ip link set ph0 netns phone
  ip netns exec phone ip addr add 192.168.42.129/24 dev ph0; ip netns exec phone ip link set ph0 up
  ip link add ph4g type veth peer name isp4g
  ip link set ph4g netns phone; ip link set isp4g netns isp
  ip netns exec phone ip addr add 10.42.0.2/30 dev ph4g; ip netns exec phone ip link set ph4g up
  ip netns exec isp ip addr add 10.42.0.1/30 dev isp4g; ip netns exec isp ip link set isp4g up
  ip netns exec phone ip route add default via 10.42.0.1
  ip netns exec phone sysctl -qw net.ipv4.ip_forward=1
  # (this mobile network lets no timestamps through)
  printf 'table ip nat {\n chain post {\n  type nat hook postrouting priority 100;\n  oifname "ph4g" masquerade\n }\n chain through {\n  type filter hook forward priority 0;\n  icmp type timestamp-request drop\n }\n}\n' | ip netns exec phone nft -f -
  # the 4G radio: 20 Mbit/s down, 8 up, +30 ms each way where the host kernel has netem (rate only otherwise)
  ip netns exec phone tc qdisc add dev ph4g root netem delay 30ms rate 8mbit limit 200 2>/dev/null \
    || ip netns exec phone tc qdisc add dev ph4g root tbf rate 8mbit burst 32kb latency 200ms
  ip netns exec isp tc qdisc add dev isp4g root netem delay 30ms rate 20mbit limit 400 2>/dev/null \
    || ip netns exec isp tc qdisc add dev isp4g root tbf rate 20mbit burst 64kb latency 200ms
  ip netns exec phone dnsmasq --pid-file="$D/phone-dnsmasq.pid" --interface=ph0 --bind-interfaces --no-resolv --no-hosts \
     --dhcp-range=192.168.42.100,192.168.42.150,1h --dhcp-option=3,192.168.42.129 --dhcp-option=6,192.168.42.129 \
     --host-record=downloads.openwrt.org,11.77.0.1 --host-record=openwrt.org,11.77.0.1 --filter-AAAA --log-facility="$D/phone-dnsmasq.log" --log-dhcp
  ;;
fibre)
  case "${2:-}" in
    cut)  printf 'table inet rigcut {\n chain pre {\n  type filter hook prerouting priority -300;\n  iifname "wan0" ip daddr != 192.168.1.1 drop\n }\n}\n' | ip netns exec isp nft -f - ;;
    ok)   ip netns exec isp nft delete table inet rigcut 2>/dev/null ;;
    pull) python3 -c 'import socket,sys,time; s=socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); s.sendall(b"set_link wan off\n"); time.sleep(0.3)' "$D/vm/mon.sock" ;;
    plug) python3 -c 'import socket,sys,time; s=socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); s.sendall(b"set_link wan on\n"); time.sleep(0.3)' "$D/vm/mon.sock" ;;
  esac
  ;;
prep)
  $CON --send '\n' --wait 'root@' --timeout 400 || { echo "no shell on the serial console"; exit 1; }
  if [ "${2:-}" = rc2 ]; then
    $CON --send 'touch /tmp/rig-rc2\n' --wait 'root@' --timeout 10
    touch "$D/mirror/.hide-kmods-24.10.0"
  fi
  python3 "$D/sendscript.py" "$D/vm/serial.sock" "$D/factory.sh" 120
  ;;
laptop)
  # a laptop on the router's LAN: DHCP, and asking again when its router moved to another network (on a real
  # laptop the router's network restart drops the cable link or the Wi-Fi, which does the same)
  nohup ip netns exec lap bash -c '
    while true; do
      gw=$(ip route | awk "/^default/ {print \$3; exit}")
      if [ -z "$gw" ] || ! busybox ping -c1 -W2 "$gw" >/dev/null 2>&1; then
        sleep 4; gw=$(ip route | awk "/^default/ {print \$3; exit}")
        if [ -z "$gw" ] || ! busybox ping -c1 -W2 "$gw" >/dev/null 2>&1; then
          dhclient -r -pf /run/lap-dhclient.pid lan0 >/dev/null 2>&1; ip addr flush dev lan0
          dhclient -1 -pf /run/lap-dhclient.pid -lf /run/lap-dhclient.leases lan0 >/dev/null 2>&1 && echo "$(date +%T) lease $(ip -4 -o addr show lan0 | awk "{print \$4}")"
        fi
      fi
      sleep 2
    done' > "$D/laptop-dhcp.log" 2>&1 &
  echo $! > "$D/laptop.pid"
  ;;
down)
  [ -f "$D/vm/qemu.pid" ] && kill "$(cat "$D/vm/qemu.pid")" 2>/dev/null
  for p in mirror laptop dnsmasq; do [ -f "$D/$p.pid" ] && kill "$(cat "$D/$p.pid")" 2>/dev/null; rm -f "$D/$p.pid"; done
  pkill -f "dhclient.*lap-dhclient" 2>/dev/null
  [ -f "$D/phone-dnsmasq.pid" ] && kill "$(cat "$D/phone-dnsmasq.pid")" 2>/dev/null; rm -f "$D/phone-dnsmasq.pid"
  ip netns del isp 2>/dev/null; ip netns del lap 2>/dev/null; ip netns del phone 2>/dev/null; ip link del rmir 2>/dev/null
  rm -f "$D/mirror/.hide-kmods-"*
  ;;
*) sed -n 2,15p "$0"; exit 1 ;;
esac
