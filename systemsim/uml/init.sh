#!/bin/sh
# the first program of the test kernel: mounts what a Linux system needs, runs one job, switches off
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin HOME=/root PYTHONDONTWRITEBYTECODE=1 LANG=C.UTF-8
mount -t proc proc /proc; mount -t sysfs sysfs /sys; mount -t tmpfs tmpfs /run
mount -t devtmpfs devtmpfs /dev; mkdir -p /dev/shm /dev/pts; mount -t tmpfs tmpfs /dev/shm
for p in "fd /proc/self/fd" "stdin fd/0" "stdout fd/1" "stderr fd/2"; do set -- $p; [ -e /dev/$1 ] || ln -s "$2" /dev/$1; done
mount -t tmpfs tmpfs /tmp; mkdir -p /run/netns
mount -t bpf bpf /sys/fs/bpf 2>/dev/null; mount -t cgroup2 none /sys/fs/cgroup 2>/dev/null
ip link set lo up
JOB=$(sed 's/.*iqjob=\([^ ]*\).*/\1/' /proc/cmdline)
sh "$JOB" > "$JOB.out" 2>&1
echo "exit $?" >> "$JOB.out"
sync
poweroff -f
