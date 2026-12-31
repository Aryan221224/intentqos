# Running on router hardware

A home gateway has a small ARM or MIPS CPU, 128–512 MB of RAM, a few tens of MB of flash, and a
musl-based userland (OpenWrt, prplOS). The first IntentQoS prototype used NumPy/scikit-learn and a
per-packet Python loop: fine on a PC, not on a router. The router build changes three things.

| Change | Before | After |
|---|---|---|
| **Classifier runtime** | scikit-learn + NumPy + joblib (~100 MB of libraries) | `intentqos/treemodel.py`: the same random forest + isotonic calibration, exported by `ml/export_model.py` to an 847 KiB file and evaluated in pure Python. Probabilities match scikit-learn to **2.9 × 10⁻⁸** on 2,000 test rows; 32 flows classify in **7 ms** (x86). |
| **Packet capture** | Python `recvfrom` per packet | `router/iq-capture.c`: TPACKET_V3 memory-mapped ring, kernel-side truncation to 96 bytes (a one-instruction BPF filter), per-flow aggregates in C, one text line per flow every 0.5 s. **Bit-identical aggregates** to the Python capture (`tests/test_capture_helper.py`). Static binaries: aarch64 66 KB, armv7 53 KB, mipsel 80 KB, x86-64 58 KB. |
| **Dependencies and storage** | `statistics`, `uuid`, `resource`, NumPy | Only modules in OpenWrt's `python3-light` plus `email`, `urllib`, `openssl`, `logging`. Volatile files (events, usage) in `/tmp` (RAM); small state (devices, schedules, managed config, agent credentials) in `/etc/intentqos`, so flash is not worn out. |

If the helper is missing or dies, the engine falls back to the Python capture and says so in its event log.

## Measured (emulated home network, same load: video call, ISO download, backup, 3 TVs, game, browsing)

| Build | Engine CPU (one core) | Engine memory | Classification |
|---|---|---|---|
| Original (Python capture, scikit-learn) on x86 | ~29% | ~158 MB | all flows correct |
| **Router build on x86** (helper + pure-Python model) | **2.7%** (+0.1% helper) | **25 MB** (+4 MB helper) | all flows correct |
| **2.0 engine in the lab** (experience sensing, outcome control, offers; pure-Python phase-wise model; light household load: a call and browsing) | 2.0% | 29 MB | not the same workload as the row above |
| **Router build as aarch64 + musl**, under qemu-user emulation | 21–30% of the *host* core, emulation included | 54–56 MB, qemu included | all flows correct |

The aarch64 run used a static musl Python (the same C library as OpenWrt) and the **installed
`.ipk` contents** (`router/dist/intentqos_1.0.0-1_all.ipk`), with its config generated from UCI by
`intentqos-uci`. It shaped real traffic in the gateway namespace. Emulation limits, stated plainly:
qemu-user does not translate `PACKET_RX_RING`/`PACKET_VERSION` or `SO_TIMESTAMPNS`, so in that run the
capture helper was the x86-64 build and the estimator used user-space receive timestamps (it now
falls back to them automatically). Emulated CPU figures are not a prediction of real ARM performance;
a run on a physical router (e.g. a Cortex-A53 OpenWrt device) is the next validation step.

## Version 2.1: counted in instructions, not in seconds (Dec 2026)

An emulated ARM router tells the wrong story in seconds: QEMU spends thousands of host instructions on a clock read that
costs a real Cortex-A53 a handful. So a small QEMU plugin (`systemsim/openwrt-one/iprof.c`, `instructions.py`) counts the
**instructions** the emulated OpenWrt One executes, per kernel function, with the official OpenWrt 25.12.6 kernel. Those
numbers carry over to the real chip, except for cache misses. (This turned one "improvement" around: sending packets in
groups looked a third faster in emulated time, cost *more* instructions with CAKE queues, and added up to 2 ms of delay. It
was taken out again.)

| | Without IntentQoS | Version 2.0 | Version 2.1 |
|---|---|---|---|
| Nobody at home, instructions a second | 2.9 million | 64.6 million | **18.5 million** |
| A download over four connections that fills the line, instructions a packet | about 10,000 | 25,600 | **22,600** |
| The same over sixteen connections | about 9,700 | 29,800 | **28,100** |

(Medians of three to six counts on 30 December 2026, one version after the other on the same router. Nothing else may run on
the computer that emulates it: its processors then wait for each other, and the waiting is counted as well.)

Where the packet's share goes, and what changed:

| Part | 2.0 | 2.1 | How |
|---|---|---|---|
| Counting flows | about 2,270 (a copy of every header, then a program) | **about 700** | the kernel counts by itself: `iq-capture` loads `iq-flow.bpf.o` with plain system calls (no `tc`, no libbpf) and attaches it by TCX on Linux 6.6 and later, so nothing stays behind however it ends. It takes over from the packet ring only after counting the same traffic within 10 % |
| Class and priority of a packet | about 2,100 | **about 760 to 970** | one look-up by connection and one by class instead of a comparison per class; the rules for paused devices exist only while somebody is paused |
| The programs (engine and helpers) | about 5,400 | **about 2,900** | no copy of every header any more |
| Shaping at 100 Mbit/s | 7,150 to 7,350 | the same | the class tree with CAKE queues costs what one CAKE costs (7,000); with `fq_codel` queues it is 4,850 to 5,130 |
| Delay probes, and the meter that reads the line's speed from pieces of a film | three Python threads, no meter | one small native process | `iq-capture -P`, at most every second in a quiet home; the meter reads one counter a hundred times a second, only while the probes are quick (somebody talks or plays, or the line is busy). Both together then take 3 to 6 million instructions a second |

A Cortex-A53 at 1.3 GHz executes very roughly a billion instructions a second per core, so a 100 Mbit/s line should take
about a third of one of the OpenWrt One's two cores. That is an estimate from counted instructions, **not a measurement on
the chip**.

When the router is the limit all the same (a line faster than it can shape), the engine notices: packets that fill a core at
the moment a queue forms mean the router, not the provider's line. It then settles a tenth below what the router can do,
does not report the provider as slow, and changes to queues that need less work.

## CPU overhead: where the time went and what changed (Nov 2026)

The brief scores CPU overhead, and the full-system emulation showed the router CPU, not memory, as the limit. The
engine was profiled with `py-spy` in the lab under the full household load (video call, ISO download, cloud backup,
three TVs, a game, browsing: about 25 flows at 100/20 Mbit/s), and every process it started was counted with
`strace -e execve`.

| Where the time went (before) | Share of the engine's CPU | Change |
|---|---|---|
| Re-running the tree ensemble on every flow every 0.5 s | ~24 % | an established flow (older than 30 s) is re-predicted every 2 s and its last prediction reused in between; young flows, whose class is still being decided, every tick (`classifier.repredict_s`, `repredict_young_s`). Drift and feedback statistics count each prediction once. |
| Reading HTB counters and verifying each change by starting `tc` (twice: this `tc`'s JSON is unusable, so its text output was parsed as well) | ~20 %, and 16 processes a second | counters and rates read in-process over netlink (`RTM_GETTCLASS`), checked equal to `tc` class by class; `tc` stays the fallback. CAKE already read its counters over netlink; its two `tc qdisc change` calls per change are now one `tc -batch`. |
| ΔQ composition for each app's experience score (Monte Carlo, one random draw per sample per part) | ~18 % | one batch draw per part, summed column-wise (about 5x faster, same distribution); one sort for all percentiles |
| Heartbeat file rewritten every 200 ms tick | ~10 % of what was left | written at an eighth of the watchdog timeout (1 s on a router); watchdog trip and restore timing unchanged (2.0 s after the last heartbeat, safe state in 43 ms) |

Measured A/B on the same lab, same load, alternating the original 2.0.0 engine and this one (two rounds, three 25 s
samples each):

| | Engine CPU (one x86 core) | Processes started per second |
|---|---|---|
| 2.0.0 | 4.3–4.6 % | 16.3 |
| now | **1.9–2.3 %** | **0.1** |

The same quality, checked on the same lab with the old and new engine (ML arm): scenario 1 (ISO download and backup
during a call), 8 seeds each, call delay p99 median 25.7 vs 25.7 ms download (Mann-Whitney p = 0.75) and 14.4 vs
16.0 ms upload (p = 0.67), ISO 79.8 vs 78.3 Mbit/s, backup 14.4 vs 14.3 Mbit/s, page load p95 78 vs 77 ms; scenario 3
(three TVs and a game), 3 seeds each, game delay p99 50.4 vs 46.7 ms, TV bitrate 12.4 vs 12.7 Mbit/s, no rebuffering
and no starved seconds in either. (After 3 seeds scenario 1 looked 10 ms worse on the download call delay; 5 more
seeds showed that was noise.)

Process starts matter most on a router: each fork and exec of `tc` costs milliseconds of a core that is also
forwarding packets (the emulated MT7981-class router ran at 56 % softirq under load). The emulated router's 61-94 %
engine CPU was measured before these changes; it has not been measured again, and a physical router is the real test.

## Packages

```
make router          # cross-compile iq-capture for aarch64, armv7, mipsel, x86-64 (musl, static)
make ipk             # router/dist/intentqos_<version>-1_all.ipk + iq-capture_<version>-1_<arch>.ipk
```

`intentqos_…_all.ipk` (851 KiB, 3.0 MB installed, 1.6 MB of it the model) contains the engine, watchdog, agent, console, model,
`/etc/config/intentqos` (UCI), `/etc/init.d/intentqos` (procd: engine, watchdog and agent as three
supervised instances) and `/usr/sbin/intentqos-uci`. It depends on `python3-light`, `tc-full`,
`kmod-sched-cake`, `kmod-sched-htb`, `nftables` and `iq-capture`. `router/openwrt/Makefile` is the
same package as an OpenWrt SDK feed entry (OpenWrt 25.x moves from opkg to apk; the file list is the same).

On prplOS the engine can also run as an LCM container (`router/container/Dockerfile`); it needs
`CAP_NET_ADMIN`, `CAP_NET_RAW` and the host network namespace.

## What a production port would still change

- Counting in the kernel has run on Linux 6.12 (the OpenWrt One's own kernel, emulated) and 6.18; older router kernels need
  `kmod-sched-bpf` and have not been tried. The router SoC's flow-offload counters are the other route.
- The kernel's software fast path would save about 2,400 of the 9,500 instructions of forwarding a packet. The marks for it
  exist (`iq-capture -M`); it is not wired in.
- The control loop (estimator, policy) in C or Rust, as the community did for cake-autorate
  (C and Rust rewrites exist), to fit 64 MB routers without Python at all.
- Hardware QoS offload where the SoC provides it (the shaper itself is single-threaded in Linux).
