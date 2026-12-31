#!/bin/sh
# run.sh NAME "COMMAND": run COMMAND on a snapshot of this code inside the test kernel, in the background.
# The output appears in jobs/NAME.sh.out and ends with "exit N". At most as many jobs at once as there are CPUs.
#
#   ./run.sh drop "python3 -m testbed.run_eval --out $PWD/out --scenarios s2_wan_drop --seeds 5"
#   ./run.sh live "python3 -m testbed.livecheck --out $PWD/live"
#   ./run.sh l4s  "python3 -m testbed.l4scheck --out $PWD/l4s"
D=$(cd "$(dirname "$0")" && pwd); R=$(cd "$D/../.." && pwd)
[ $# -ge 2 ] || { sed -n 2,8p "$0"; exit 1; }
[ -x "$D/src/linux" ] || { echo "build the kernel first: ./build.sh linux-6.18.x.tar.xz"; exit 1; }
N=$1; shift
S=$D/snap/$N-$(date +%s) J=$D/jobs/$N.sh
mkdir -p "$D/jobs" "$S/router"
cp -r "$R/intentqos" "$R/testbed" "$R/config" "$R/models" "$S/"
cp -r "$R/router/bin" "$R"/router/*.o "$S/router/"
cp "$R/router/bin/iq-capture.x86_64" "$S/router/iq-capture"
echo "export IQ_PROFILE=$IQ_PROFILE; cd $S; $*" > "$J"; : > "$J.out"
TMPDIR=/dev/shm nohup "$D/src/linux" mem="${MEM:-1500M}" root=/dev/root rootfstype=hostfs rootflags=/ rw init="$D/init.sh" \
  iqjob="$J" time-travel=inf-cpu con=null con0=null,fd:1 quiet > "$J.boot" 2>&1 &
echo "started; output: $J.out"
