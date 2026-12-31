#!/bin/bash
# One whole scenario: a new OpenWrt One (emulated) behind an ISP router on 192.168.1.x, Router Setup in hands-off
# mode on the laptop.   run_full.sh IMAGE OUTDIR [rc2]
set -u
D=$(cd "$(dirname "$0")" && pwd); IMG=$1 OUT=$2 MODE=${3:-}
cd "$D"
pkill -f drive.py; pkill -f "$D/router-setup"; ./rig.sh down >/dev/null 2>&1
rm -rf "$OUT" rs-home; mkdir -p "$OUT" rs-home; : > mirror.log
[ -x "$D/router-setup" ] || { echo "build Router Setup first: see README.md"; exit 1; }
./rig.sh net && ./rig.sh vm "$IMG" || exit 1
timeout 300 bash -c 'until grep -q "Please press Enter" vm/serial.log 2>/dev/null; do sleep 2; done'; sleep 15
./rig.sh prep $MODE > "$OUT/factory.txt" 2>&1; tail -8 "$OUT/factory.txt"
./rig.sh laptop
timeout 120 bash -c 'until grep -q lease laptop-dhcp.log; do sleep 2; done'; cat laptop-dhcp.log
(INTENTQOS_HOME=$D/rs-home INTENTQOS_SETTINGS=$D/test-settings.txt INTENTQOS_NO_BROWSER=1 INTENTQOS_OPENWRT_MIRROR=http://11.77.0.1 \
  nohup ip netns exec lap "$D/router-setup" > "$OUT/router-setup.out" 2>&1 &)
timeout 30 bash -c "until grep -rqh 'page:' $D/rs-home 2>/dev/null; do sleep 1; done"
URL=$(grep -rh "page:" rs-home | tail -1 | awk '{print $NF}')
ip netns exec lap python3 drive.py "$URL" "$OUT" $([ "$MODE" = rc2 ] && echo --expect-firmware)
RC=$?
echo "drive exit $RC"
exit $RC
