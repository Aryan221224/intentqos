# The test network on a real Linux 6.18 kernel, in virtual time

The lab (`testbed/`) needs Linux queues: HTB, fq_codel with L4S marking, CAKE, nftables, tc-BPF. Many build machines and
cloud containers run a kernel without some of them, and none keeps exact time when it is busy. This directory builds an
ordinary Linux kernel that runs as a program (user-mode Linux) and gives it **virtual time**: when all tasks wait, the
clock jumps to the next event, and computing takes no time at all.

* The queues are the kernel's own code, the same as on a router with that kernel.
* Timing is exact to the microsecond and does not depend on how fast or busy this machine is.
* It says nothing about CPU load: for that see `systemsim/openwrt-one/` (an emulated OpenWrt One) and `docs/ROUTER_PROFILE.md`.

```
./build.sh linux-6.18.71.tar.xz                       # once
./run.sh live "python3 -m testbed.livecheck --out $PWD/live"
tail -f jobs/live.sh.out
```

What to run: `testbed.run_eval` (scenarios, arms, seeds), `testbed.livecheck` (every household feature, with faults made on
purpose), `testbed.l4scheck` (how long L4S packets wait), `testbed.rivals` (SQM and cake-autorate on the same lines).
