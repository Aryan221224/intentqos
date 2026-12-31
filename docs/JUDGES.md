# IntentQoS in five minutes (for reviewers)

**See it running first, nothing to install: [IntentQoS Live](https://aryan221224.github.io/intentqos/).** Every
UI of the system in your browser, on recordings of the real software, with a tour of what is new and a comparison with the
tools anybody can install. Or look at it as [drawings](atlas/README.md): architecture, flows, states and graphs, each with
the files it was read from.

**The problem.** In a busy home, one download or backup fills the modem's oversized buffer and every
call, game and video stalls. Home routers either do nothing or apply fixed rules that cannot tell a
TV stream from a download and do not notice when the line slows down.

**What we built.** A QoS engine that runs on the home router and keeps calls and games responsive
while downloads still progress. It recognises traffic from packet sizes and timing only (no payload,
no domain names), measures the real line capacity from delay, reshapes every half second inside a
safety envelope, and lets a person say "prioritise my work call for an hour" as a time-limited lease.
Around it sit the two things an ISP needs to ship it: a fleet controller for its network and support
teams, and a branded app for its subscribers.

| Part | Who uses it | Look at |
|---|---|---|
| **Gateway** (router package: engine, watchdog, agent) | nobody directly; it just works. Engineers use its console | `IntentQoS Gateway.exe` or http://localhost:8090/ |
| **Fleet controller** | the ISP's network operations and support desk | `IntentQoS Operator Console.exe` or http://localhost:8088/ops/ |
| **Subscriber app** | the household, in English or Hindi | `SampleNet Home App.exe` or http://localhost:8088/app/ |

**New in 2.1.** It gives every app what it needs, reads the line's speed from the queue it causes, tries every change on a copy
of the home first, answers questions in English and Hindi ("मेरी कॉल ख़राब क्यों थी?") from its own measurements, repairs
itself, and takes back a software update that does not work. For the operator there is remote care with consent and an honest
"did it help?". Every item, with the source of the idea and what is still unproven: [`INNOVATIONS.md`](INNOVATIONS.md).

## See it running

- **Windows 10/11 with WSL 2:** double-click `dist/IntentQoS Demo (all three).exe`. The first start
  installs the release into WSL (about a minute) and opens three windows. `Stop IntentQoS.exe` stops
  everything. The gateway is the real engine shaping real traffic in an emulated home network inside WSL.
- **Linux:** `sudo scripts/stack.sh up`, then the three addresses above.
- **No setup at all:** open `docs/console-replay.html` (a recorded session of the gateway console,
  labelled as a replay) and the screenshots in `docs/img/`.

## A two-minute path through it

1. **Gateway, Monitor.** Channel strips per direction, one per traffic class. A video call, three
   TVs, an ISO download, a backup and a game are running; delay stays low and the grade stays A.
   *Link → drop to 20/5 Mbit/s*: the delay spikes, the estimator cuts the rate within a second, the
   delay returns to flat, and **Policy** says why. **Why** keeps the day: what was slow, when, and the reason.
2. **Subscriber app.** Ask "why was my call bad?" on Home, or say what you need ("boost my laptop for 45 minutes"): it
   drafts, you say yes. Or by hand, **Boost**: Pick *Asha's laptop*, *Calls and games*, *1 hour*. The preview says how
   much is reserved and who will share what is left. The boost appears on Home with a countdown and a
   live "working" check, and on the gateway as an intent lease.
3. **Operator console, Fleet overview.** *Simulate a network problem* on one OLT. Within about two
   minutes its row of homes turns colour, one incident opens instead of 30 alerts, and each affected
   home's diagnosis says "area problem, not the home". The subscriber app shows the outage notice.
4. **Operator console, a home.** The diagnosis ("is it the home or the network?"), live devices,
   a line test from the router, and *Open live console*, which is the gateway console relayed through
   the router's agent, audited.
5. **Rollouts.** A regressing classifier model was halted 33 s into its first stage and rolled back
   on 20 homes automatically; a good one reached all homes.

## Evidence

The same household and the same traffic on the same emulated 100/20 Mbit/s line, on a real Linux 6.18 kernel: without anything,
with the two free tools people who know about slow lines install, with our version 2.0 (as published until 9 December) and with this one. Medians of five
runs; a "worst delay" is the 99th percentile, one way. Ranges, tests and figures: `results-2.1/REPORT.md`.

<!-- results -->
| | No QoS | SQM (CAKE) | cake-autorate | IntentQoS 2.0 | IntentQoS 2.1 |
|---|---|---|---|---|---|
| **Everybody at once** (call, game, two 4K TVs, browsing, torrent, backup): worst delay of the call (ms) | 258 | 10 | 78 | 13 | **12** |
| picture on the TVs (Mbit/s) | 14 | 20 | 18 | 21 | **22** |
| a slow web page opens in (ms) | 2,333 | 130 | 364 | 144 | **122** |
| what gives way: the torrent (Mbit/s) | 76 | 38 | 56 | 40 | **34** |
| **The line falls to a fifth** in the middle of a call: until the call is good again (s) | never | never | 2.9 | never | **0.3** |
| worst delay from then on, what you hear (ms) | 1,258 | 1,258 | 21 | 1,259 | **21** |
| worst delay from then on, what the others hear (ms) | 1,004 | 1,007 | 106 | 13 | **19** |
| the TV stands still for (s) | 3.3 | 18 | 8.6 | 15 | **0** |
| **The line gets its speed back**: until the download has it too (s) | 0.2 | 0.2 | 8.0 | 9.5 | **6.9** |
| **The line is slow and nobody loads it** (one film, one call, one game): worst delay of the call (ms) | 141 | 127 | 128 | 23 | **10** |
| **The line is never the same for long** (a Wi-Fi that others share, a mobile network): worst delay of the call, what you hear (ms) | 1,414 | 1,487 | 83 | 94 | **94** |
| what the others hear (ms) | 758 | 921 | 255 | 79 | **124** |
| how much of the line a download gets (%) | 93 | 94 | 72 | 39 | **66** |
| **A cloud game** beside a call, a 4K TV and a torrent: pictures that come too late (%) | 97 | 30 | 69 | 0.4 | **0** |
| **A big download** during a call: worst delay of the call (ms) | 259 | 10 | 72 | 12 | **10** |
| speed of the download (Mbit/s) | 89 | 83 | 92 | 83 | **83** |
<!-- /results -->

**Where it does not help.** On a line that never changes, SQM serves calls just as well. What gives way is the torrent, and a
single big download gets about 10 % less than with cake-autorate. The first moment after a sudden drop belongs to the modem's
full buffer; no router can prevent it. On a line that is never the same for long a download gets 66 % of what the
line could carry, with cake-autorate 72 %. `docs/FINDINGS.md` lists these and the others, with causes.

**On a physical router** (OpenWrt One, 9 December 2026, the version of that day, one afternoon): a work call's worst delay fell
from 945 to 47 ms, with everybody online from 1158 to 64 ms. Not so good that day: responsiveness (RPM) and the first seconds
after a switch to 4G. The present version has been measured in emulation only.

**Does the machine learning help?** Only where the class matters, and that was measured in October with the rules alone as the
other arm (`results/REPORT.md`): TV rebuffering fell from 18 s to 3 s after a link drop, and TV bitrate rose by 67 % in S3,
because rules take adaptive video for downloads.

## Can it run on a real router?

Yes, as an OpenWrt package (`router/dist/*.ipk`, `make ipk`): Python modules and the model in about 0.7 MB, a small static C
helper per CPU that also loads the counter into the kernel, no NumPy, procd services, UCI settings. It ran on an OpenWrt One in
December. What it costs is known in instructions, counted on an emulated OpenWrt One with the official firmware: 18 million a
second in a quiet home, and 22,600 per packet on a full line, 10,000 of which are the router's own forwarding. A full 100 Mbit/s
line should therefore take about a third of one of its two cores; measuring that on the chip is the next step
(`docs/ROUTER_PROFILE.md`).

## Where to look next

| If you want | Read |
|---|---|
| The product and who uses which part | `docs/PRODUCT.md` |
| Architecture (three tiers, the control loop) | `docs/ARCHITECTURE.md` |
| Every module's inputs, outputs, states and failure handling | `docs/MODULES.md` |
| What is emulated and what a production version still needs | `docs/KNOWN_LIMITATIONS.md` |
| How it is protected, and a script that tries to break in | `docs/SECURITY.md` |
| The router ↔ controller protocol and its TR-369/USP mapping | `docs/AGENT_PROTOCOL.md` |
| Installation of each part | `docs/DEPLOYMENT.md`, `launcher/README.md` |
