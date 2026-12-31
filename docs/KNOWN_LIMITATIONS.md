# Known limitations: prototype vs. production

IntentQoS is a **reference implementation**: open tools, documented interfaces, measurable experiments. This page draws
the line between what has been shown and what a product would still need.

## How far each part has been tested

| Where | What ran there | What it can and cannot show |
|---|---|---|
| **A real router**: Banana Pi OpenWrt One, real devices, a real line (9 December 2026, the version of that day) | calls, a full home, the switch to 4G | Work call p99 944.6 → 47.1 ms, everyone online 1157.8 → 63.6 ms. One afternoon, one home. Two things were not good: responsiveness (RPM) fell from 114 to 53, and after the switch to 4G (2.0 s) the call waited up to 2 s. Both are better in emulation with the present version (below). A possible cause of the second, not proven: when the probes get no timestamps, the version of that day blamed the upload for every queue ([FINDINGS.md](FINDINGS.md), "Who answers the delay probes"); **the run on the router has not been repeated yet** |
| **A real Linux 6.18 kernel in virtual time** (`systemsim/uml/`) | every comparison with no QoS, SQM and cake-autorate; the household features; the packet rules in both directions and for IPv4 and IPv6 | the kernel's own queues and exact timing. Nothing about processor load, radios or real apps |
| **An emulated OpenWrt One** (`systemsim/openwrt-one/`) with the official OpenWrt 25.12.6 image | first setup, software updates that go wrong, Wi-Fi changes, instructions per packet | real firmware, real hostapd, simulated radios. Processor *time* there means little, the number of instructions does |
| **The clean lab** (`results/`, `results-india_ftth_evening/`) | the earlier versions | HTB with short FIFOs: that machine's kernel had neither CAKE nor `fq_codel` |

## What is emulated (labelled, as the brief requires)

| Emulated | How | What it does not capture |
|---|---|---|
| The ISP access link | `tbf` in a network namespace with a deliberately large buffer (250 ms at plan rate; the byte size stays fixed when the rate drops, as on a real modem) | Real DOCSIS/GPON/DSL scheduling, request-grant upstream, ISP-side AQM, cross-traffic from neighbours |
| Base propagation delay | `netem` when the kernel has it; otherwise `testbed/delayline.py`, a user-space TUN delay line (constant 10 ms each way, no jitter or loss) | Path jitter, reordering, random loss |
| Household devices | Python generators (`testbed/traffic.py`) that reproduce the *packet-size and timing shape* of VoIP, video calls, gaming, cloud gaming, adaptive streaming, browsing and bulk TCP | Real codecs, real WebRTC congestion control (our video sender is constant-bitrate and does not back off), real ABR players, QUIC |
| L4S senders | DCTCP with its packets re-marked ECT(1) (Linux has no TCP Prague) | how real L4S apps behave |
| Internet reflectors | Three addresses: two answer an echo only, one gives timestamps. A home should find it like this or better: of the four default addresses the project [sqm-autorate](https://github.com/sqm-autorate/sqm-autorate) lists two as giving timestamps. A falling line and an unsteady one also with echoes only, because some networks drop timestamps, and a falling line where no ping gets through ([`results-2.1-reflectors/`](../results-2.1-reflectors/REPORT.md)) | Public reflectors may rate-limit or de-prioritise ICMP |
| Wi-Fi | simulated radios for channel and settings changes; the rest of the lab is a wire | noise, neighbours, distance: whether a *chosen* channel is really better has not been seen on a real radio |

## Classification

- Trained and tested on emulated traffic with randomised parameters, split by session.
  Accuracy on real household traffic **will be lower**. Use `ml/record.py` on a real
  gateway with consented, labelled devices and the dashboard's correction loop
  (`data/corrections.jsonl`), then `ml/train.py --corrections ...`.
- Flow-level statistics cannot separate applications multiplexed in one tunnel:
  VPNs, QUIC connection reuse and MASQUE proxies collapse many apps into one flow.
  The engine then falls back to per-host fairness, which is still safe.
- Several published "encrypted traffic" classifiers use TLS handshake fields
  (for example the SNI in the ClientHello). IntentQoS deliberately does not, to stay
  well inside the brief's no-payload rule. A production product might allow SNI
  hints only with explicit household consent.

## Performance and hardware

- **Router CPU has not been measured on the real chip.** What is known: the instructions a packet costs, counted on the
  emulated OpenWrt One with the official kernel. Forwarding alone takes about 10,000. With IntentQoS and a line filled
  by one download it was 25,600 in version 2.0 and is 22,600 now (28,100 with sixteen connections); a quiet home went from
  65 to 18 million instructions a second (3 without IntentQoS). A Cortex-A53 at 1.3 GHz executes very roughly a billion a second per core, so a 100 Mbit/s line
  should take about a third of one of its two cores. That is an estimate, not a measurement.
- When the router itself is the limit, the engine notices (packets fill a core), settles below it and changes to simpler
  queues, which then share per connection and no longer per device.
- The engine still needs Python (`python3-light`, about 6 MB of flash with its modules). Routers with
  16 MB of flash or 64 MB of RAM would need the control loop in C or Rust. The classifier model is 1.55 MB (0.87 MB without
  phases: `ml/train.py --phases ""`).
- The Linux shaper (HTB or CAKE) takes a global qdisc lock and is effectively single-threaded. Multi-gigabit links need XDP
  `cpumap` scale-out (as LibreQoS does) or hardware QoS offload in the router SoC. No hardware offload is used, and none is
  claimed; the kernel's software fast path would save about a quarter of the forwarding work but is not wired in.
- Counting inside the kernel needs Linux 6.6 (TCX), or 5.3 with `kmod-sched-bpf`; it was run on 6.12 and 6.18. Elsewhere the
  packet ring does the same work at about three times the cost.
- Endurance has been tested in virtual time only: a week of an ordinary home and 24 hours on the city evening's line, 17 of 17 checks
  each ([test-results/soak.txt](test-results/soak.txt)). On a real router the longest run was one afternoon.

## IPv4 and IPv6

The brief asks for IPv4 and, where available, IPv6. What the engine does for each, and how far that is verified:

| | IPv4 | IPv6 | How it was verified |
|---|---|---|---|
| Header parsing (Python, C helper, eBPF) | yes | yes, with hop-by-hop, routing, fragment, AH and destination-options headers; non-first fragments are counted without reading payload as ports | C helper vs Python parity on raw frames of every kind (`tests/test_capture_helper.py`); eBPF program loaded by the kernel verifier |
| Classification and class marking | yes (`cls4` map) | yes (`cls6` map) | real packets of every class through the rules on Linux 6.18 (`tests/test_rules_live.py`) |
| LAN prefix | configured subnet | **found on the LAN interface at run time** and followed when the ISP changes the delegated prefix (the capture is restarted with it) | unit tests (`tests/test_dualstack.py`) |
| One device, several addresses | one address | its IPv6 addresses (privacy addresses included) are grouped with its IPv4 address by MAC from the kernel neighbour table, so leases, pause, the device list, fairness accounting and experience are per device | netlink parser on kernel-format messages; IPv4 netlink path checked against `ip neigh` live |
| Capacity estimator probes | ICMP timestamp, and an echo where none comes; a DNS query or a connection where the network drops pings | ICMPv6 echo to two public reflectors (round trip only: ICMPv6 has no timestamp message); unused, and reported as such, when the router has no IPv6 | ICMPv6 receive path unit-tested; IPv4 probes live |

Limits:

- **Whole evenings over IPv6 have run in emulation only** (three scenarios, five runs each: calls, pages and a falling line as
  over IPv4, the TVs a little less sharp, [`results-2.1-ipv6/`](../results-2.1-ipv6/REPORT.md)). A real dual-stack line (most Indian fibre ISPs hand out
  IPv6 by default) is the test to do.
- **CAKE shares per address, not per device.** Inside TV, pages and downloads its `dual-dsthost`/`dual-srchost` fairness
  hashes on the IP address, so a dual-stack laptop using its IPv4 and two IPv6 addresses can receive up to three shares
  against an IPv4-only TV. The fix is CAKE's host-hash override from a tc filter (classid major = device), keyed by the
  same device map; it is not built.
- **Devices behind a MAC-translating range extender** (repeater mode) share one MAC, so their IPv6 addresses cannot
  be told apart and stay separate devices. IPv6-only devices are not grouped across their rotating temporary
  addresses either.
- PPPoE, DS-Lite, 464XLAT and NAT64 uplinks were not tested.

## Scope of control

- The engine controls only the **home side** of the bottleneck. It cannot change
  ISP scheduling. Cable (Low Latency DOCSIS) and 5G (QoS flows, network slicing)
  can prioritise inside the access network; that requires ISP integration and
  standardised interfaces that a home gateway does not have.
- Download shaping works by queueing *after* the bottleneck, which costs 5 to 10 % of
  capacity and is less precise than upload shaping.
- Wi-Fi: the router can choose a better channel at quiet times and give calls more turns in the air
  (`intentqos/airwaves.py`). It cannot cure distance or thick walls; it says so instead.
- L4S: packets whose sender speaks it get their own class and are marked after 1 ms of queue. Few apps speak it yet.
- **It does not run on RDK-B.** It can be reached by an operator's USP controller through the gateway's agent (tested with
  the reference agent), but nobody has built it for an RDK-B gateway or tried it with a commercial management platform.

## Security and operations

See [SECURITY.md](SECURITY.md), including what is still open. In short: the router's page is plain HTTP at home (nothing
that travels there can be reused or changed, but it can be read), the engine runs as root, nobody from outside has audited
the code, and there is one key per router rather than one account per person, so boost budgets belong to the name a person
types. Beyond that:

- Packaging for OpenWrt (`.ipk`, procd, UCI) and signed model, settings and software updates exist; firmware-image
  integration and certification (regulatory, carrier acceptance testing) were not attempted.
- Scale testing beyond one household (tens of devices, a few hundred flows) was not done on the engine.
- The Windows launchers run everything inside WSL 2, so that lab uses WSL's Linux kernel. Its stock build has HTB, TBF,
  netem and `fq_codel` but not CAKE. The launchers are unsigned programs; Windows SmartScreen may ask before the first start.

## Fleet controller and consumer app

- **The fleet is 1 real gateway + 240 simulated homes.** Simulated homes (`controller/simfleet.py`) use
  the real agent protocol (enrolment, HMAC signing, telemetry, commands, signed model installs), but
  their telemetry comes from a statistical model, not from engines. They are labelled "simulated" in
  every view. Incident and rollout results for them show the controller logic works, not that real
  homes behave that way.
- One Python process and SQLite (WAL): about 16 telemetry records/s in the lab, which covers a few
  thousand homes at a 15 s interval. An operator fleet needs a time-series store, a stream processor
  for alerts and several agent front-ends (see "Scaling path" in CONTROLLER.md).
- The router–controller channel is a custom HTTPS protocol modelled on USP. Next to it the engine offers itself to the
  gateway's own USP agent (TR-369) as a service, tested against the Broadband Forum's reference agent; it is not certified.
- "Did it help?" compares homes that got a change with like homes that did not. The method was tested on simulated homes
  with a known effect; with fewer than a few dozen real homes it will usually answer "cannot tell".
- Lab PKI and keys are generated locally (`controller/pki.py`); the release signing key is a file.
  Production keeps it in an HSM/KMS and uses the operator's CA. Staff sign-in has no SSO or 2FA; five
  failed passwords lock the account (and the address) for 15 minutes.
- The lab's quick sign-in (role buttons, `lab_quick_login`) and the plain-HTTP console listener
  (`ui_listen`, loopback only) exist for the demo. Both are off by default in the code; quick sign-in is
  accepted only from the same computer even when switched on.
- Subscriber sign-in uses a one-time code that, in the lab, is **shown on screen** (`demo_otp = true`):
  there is no SMS gateway. This must be off outside the lab.
- The app has no guest network and no bill payment, and pausing a person's devices is all the parental control there is.
  Wi-Fi name and password can be changed only at home, on the router's own page. Plan changes
  are requests that open a ticket; the subscriber is called to confirm.
- DPDP handling (consent, access log, export, erasure and grievance requests with due dates) is
  implemented as product features; it has not been reviewed by a lawyer.
- The TRAI report is a proxy: it reports delay *added* at the home's access link, not the
  end-to-end latency to a TRAI test server.
- The speed test is a single HTTP download from the operator's test server, not TR-471 / UDPST.
  Household traffic during the test is measured and reported next to it, so a busy home is not
  shown as a slow line.

## Classifier behaviour found in the lab

- **Streams first seen mid-flow look like downloads.** Several features describe the first packets of
  a flow. After an engine restart (watchdog recovery or upgrade), flows that were already running are
  seen from the middle, and long video streams were then classified as bulk. **Fixed for restarts:** the
  engine saves each live flow's committed class every 5 s (to RAM on a router) and a restarted engine
  keeps that class for the same 5-tuple (`tests/test_modules.py`). We also tried retraining with
  mid-stream copies of every flow: it cut streams-taken-for-downloads on a mid-stream test set from 89 %
  to 45 % but lowered accuracy on normal flows (98.7 → 96.7 %), so the shipped model is unchanged. A flow
  that started before the router itself booted is still classified from the middle.
- A starved video stream downloads continuously and briefly looks like a bulk transfer (seen during a
  speed test). Demoting it would starve it further. The classifier therefore needs `demote_ticks`
  (default 20 ticks, about 10 s) of consistent evidence before it moves a flow to a lower-priority
  class, while promotions still take 2 ticks (`tests/test_modules.py`). One exception: a "page" that has brought 25 MB
  without a pause is a download at once (`context.py`).

## Measured trade-offs

- **On a steady line that is not overloaded, SQM is as good for calls.** IntentQoS earns its keep when the line changes, when
  TVs, pages and downloads compete, and when somebody wants to know why it was slow.
- A lease has a price: on a 3 Mbit/s uplink the boosted call leaves the backup only its 5 % floor, and TCP then stalls for
  short moments.
- Where the network tells only round trips, uploads get less on a restless line (34 instead of 62 % of what it could carry in S11): a small delay is asked of the upload first.
  After a slow time a backup can need half a minute there until it has its speed back (37 s in one of five runs, 8 s in the middle).
- The first second after a sudden drop of the line belongs to the modem's already-full buffer; no router can prevent it.
- App names cover 31 network owners. What comes from a shared cloud, or from a cache inside the provider's network (often
  Netflix and YouTube), has no name; its traffic pattern still sorts it into the right class.
- See [FINDINGS.md](FINDINGS.md) for the numbers.

## Statistics

- Results are medians over a modest number of seeded runs on one machine with
  2 vCPUs. CPU contention between the emulator, generators and engine adds noise;
  the reported IQRs and Mann-Whitney p-values make that visible.
- Our MOS is a simplified ITU-T G.107 E-model proxy, not a perceptual test.
