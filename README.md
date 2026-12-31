# IntentQoS 2.1

[![Tests](https://github.com/Aryan221224/intentqos/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Aryan221224/intentqos/actions/workflows/ci.yml)
[![Version 2.1.0](https://img.shields.io/badge/version-2.1.0-1d5fbf)](https://github.com/Aryan221224/intentqos/releases/tag/v2.1.0)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-2e7d32)](LICENSE)

**An intent-aware, adaptive QoS engine for mixed home broadband traffic, packaged the way an ISP
would ship it.** Tata Elxsi TELIPORT Season 4, Case Study 3. Version 2.1.0, 31 December 2026.

IntentQoS runs on the home router. It recognises traffic from packet *sizes and timing only*
(nothing is decrypted, no payload byte is parsed), measures the real capacity of the line from how
delay behaves under load, and reshapes the link several times a second so calls and games stay
responsive while downloads and backups keep moving. A person can say "prioritise my work call for
the next hour" and get a time-limited, budgeted lease. Every automated change is bounded, verified,
logged and reversible, and an independent watchdog restores a safe state if the engine fails.

| [**Live demo**](https://aryan221224.github.io/intentqos/) | [**For reviewers**](docs/JUDGES.md) | [**Drawings**](docs/atlas/README.md) | [**Results**](results-2.1/REPORT.md) | [**What is new**](docs/INNOVATIONS.md) |
|---|---|---|---|---|
| Every screen in your browser, on recordings of the real software | Start here: five minutes | 153 drawings of every part: architecture, flows, states, graphs | Eleven scenarios against no QoS, SQM, cake-autorate and version 2.0 | Every idea, where it comes from, what was measured, what is unproven |

![Delay of a call around the moment the line falls from 100 to 20 Mbit/s: without QoS, with SQM and with IntentQoS 2.0 it passes a second, with cake-autorate it is high for three seconds, with IntentQoS 2.1 it stays near 10 ms](docs/img/result-falling-line.png)

![The router's console in version 2.1: grade A+, seven classes for downloads and uploads, with a call, a game, three TVs, a download and a backup running](docs/img/gateway-monitor.png)

**New in 2.1** ([`docs/INNOVATIONS.md`](docs/INNOVATIONS.md) has every item, where the idea comes from, what was measured
and what is still unproven):

* **Every app gets what it needs** instead of a fixed share: a cloud game, a call and a 4K film work side by side while a
  torrent takes what is left.
* **The line's speed is read from the queue** that forms when it drops, so a call is good again within a second or so; a line
  that recovers is used again within seconds; and a line that is slow while nobody loads it is noticed as well.
* **Restless lines**: on a Wi-Fi that others share, or a mobile network, the speed changes every second or two. A call then waits
  94 ms at worst instead of 1,414.
* **Any network**: it also works where the internet tells only round trips, and where it lets no ping through at all.
* **Ask it** in English, Hindi or both: "why was my call bad?", "TV ko 1 ghante ke liye band karo". Answers come from its own
  diary and measurements, without a language model, and nothing leaves the house.
* **Every change is tried on a copy of the home first**; "will it work right now?" answers for calls, classes, games and films.
* **It looks after itself**: some thirty readings, repairs from the gentlest up, software updates that take themselves back
  when they do not work, plain words when a person is needed.
* **Less work for the router**: the kernel counts by itself. A quiet home costs 18 million instructions a second instead of 65,
  a packet on a full line 22,600 instead of 25,600, of which 10,000 are the router's own forwarding.
* **Security throughout**: the router key and the pairing PIN are proved, never sent; an order that changes settings, software or
  services is signed for one router and expires; [`docs/SECURITY.md`](docs/SECURITY.md) comes with a script that tries to break in.
* For the operator: remote care with consent, "did it help?" by comparing like homes, a TR-181 object for the gateway's own
  USP agent, line speeds for LibreQoS.

<details><summary>New in 2.0 (November 2026)</summary>

* The control loop chooses its settings by predicted **Quality of Outcome** of the live apps and refuses plans
  that would hurt a call, a game or a boosted device.
* **IPv4 and IPv6 as one home**: a device's IPv6 addresses (privacy addresses included) are grouped with its IPv4
  address from the router's neighbour table, so a boost, a pause or a fair share covers the whole device; the
  ISP-delegated IPv6 prefix is found and followed at run time. ([`docs/KNOWN_LIMITATIONS.md`](docs/KNOWN_LIMITATIONS.md#ipv4-and-ipv6)
  says what is verified.)
* **Experience sensing from headers**: passive round trips from TCP timestamps (split into internet and
  in-home parts) and QUIC spin bits, ECN and L4S, retransmissions, video frame bursts; per-app QoO and ΔQ.
* A **whole-home bottleneck locator** (Wi-Fi or the line, per device) and an RFC 8325 Wi-Fi QoS map.
* A **drift-aware classifier**: per-phase forests by flow age, one-sided adaptive conformal sets, weak labels.
* The **Test Kit** reports QoO, ΔQ, RPM (IETF responsiveness), home-network capacity (RFC 9097 method) and a
  percentile summary next to TRAI's 2024 reference values.
* **CAMARA Quality-on-Demand** at the router and at the operator (the access-network part is simulated).
* **Private fleet statistics** (two secret shares, totals only for 5+ homes), TUF-style signed instructions,
  always-valid sequential rollout tests, a TR-181 data model, and ΔQ fault localisation.

</details>

### The screens of 2.1

| Household app (on the phone) | The same in Hindi | Operator console (at the ISP) |
|---|---|---|
| ![Household app, home](docs/img/app-home.png) | ![Household app, home, in Hindi](docs/img/app-home-hi.png) | ![Operator console, fleet overview](docs/img/ops-overview.png) |

| "Why was it slow?" | The line, as the router measures it | One home, as support sees it |
|---|---|---|
| ![Router console, Why](docs/img/gateway-why.png) | ![Router console, Link](docs/img/gateway-link.png) | ![Operator console, one home](docs/img/ops-home.png) |

All 31 screens are in [`docs/img/`](docs/img/): the router's Monitor, Why, Experience, Traffic, Link, Health, Policy, Prioritise,
Experiments, System and Household views; the operator's overview, incidents, alerts, homes, rollouts, reports and tickets; the
app's home, devices, boost, help and account; the four programs of the home kit. They show version 2.1.0 and were taken from
[IntentQoS Live](https://aryan221224.github.io/intentqos/), which runs the real pages on recordings of the running system. The day behind Why and Health is an example that the engine worked out from pretended traffic; the kit's pages replay the full-system run of November.

## Run it

| Where | How |
|---|---|
| **Real router and devices** (home kit) | One program per device: `IntentQoS Operator Console.exe` on the operator laptop, `IntentQoS Router Setup.exe` installs onto the GL.iNet/OpenWrt router over SSH, `IntentQoS Test Kit.exe` measures off vs on, `IntentQoS 4G Bridge.exe` for the failover test, the phone scans a QR code. They pair with a PIN and run as one system. [`docs/KIT.md`](docs/KIT.md) (build: `python3 kit/build.py`) |
| **Windows 10/11** (WSL 2) | Double-click `dist/IntentQoS Demo (all three).exe`, or one part: `IntentQoS Gateway.exe`, `IntentQoS Operator Console.exe`, `SampleNet Home App.exe`. `Stop IntentQoS.exe` stops everything. First start installs into WSL in about a minute. [`launcher/README.md`](launcher/README.md) |
| **Linux** (root) | `sudo scripts/stack.sh up`, then http://localhost:8090/ (gateway), http://localhost:8088/ops/ (operator), http://localhost:8088/app/ (subscriber). `sudo scripts/stack.sh down` |
| **Nothing installed** | Open [IntentQoS Live](https://aryan221224.github.io/intentqos/): every UI on recordings of the real software (`scripts/build_showcase.py`); or [`docs/console-replay.html`](docs/console-replay.html), the gateway console alone |

In the lab the gateway is real (the engine shapes real traffic in an emulated home network) and the
fleet around it is **1 real gateway plus 240 simulated homes** that speak the same signed protocol and
are labelled "simulated" everywhere. Lab sign-in shows role buttons and works only from the same
computer; it is off by default in the code.

## Three parts

| Part | Runs on | Used by | What it does |
|---|---|---|---|
| **Gateway** | the home router (OpenWrt / prplOS, ARM or MIPS) | engineers; households through the app | classification, capacity estimation, shaping with a safety shield, intent leases, diary and answers, repairs, watchdog, agent. One package of about 0.7 MB (most of it the model) plus a small static helper per CPU; pure-Python model runtime. On an emulated OpenWrt One a quiet home costs 18 million instructions a second and a packet 22,600 (10,000 of them the router's own forwarding), so a full 100 Mbit/s line should take about a third of one of its two cores; **that has not been measured on the chip**. [`docs/ROUTER_PROFILE.md`](docs/ROUTER_PROFILE.md) |
| **Fleet controller** | the ISP's data centre | network operations, support desk, change management, billing systems | zero-touch enrolment, alerts, OLT incident correlation, "home or network?" diagnosis, remote console, signed settings, model and software rollouts with an always-valid sequential guard, remote care with consent, private per-OLT QoO statistics, CAMARA Quality-on-Demand, TRAI-style QoE reports, roles and audit, northbound API and webhooks. [`docs/CONTROLLER.md`](docs/CONTROLLER.md) |
| **Subscriber app** | the subscriber's phone (ISP-branded, English and हिन्दी) | the household | status in plain words, questions in your own words, what each device is using, pause, boost, speed test from the router, outage notices, plan and renewal, reports with replies, DPDP privacy controls. [`docs/CONSUMER_APP.md`](docs/CONSUMER_APP.md) |

The router talks to the controller over an outbound-only, signed protocol that maps onto TR-369/USP
([`docs/AGENT_PROTOCOL.md`](docs/AGENT_PROTOCOL.md)). Who uses what and why: [`docs/PRODUCT.md`](docs/PRODUCT.md).
Installing each part for real: [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md).
On your own router and devices, without an ISP: the home kit, [`docs/KIT.md`](docs/KIT.md).

| Measured in the lab | Result |
|---|---|
| Zero-touch enrolment → signed config applied on the real engine | works; relay round trip ≈ 0.1 s |
| Speed test from the router across the emulated 100 Mbit/s line | 94–104 Mbit/s, household traffic during the test reported separately |
| OLT congestion (31 simulated homes) | one incident, "30 of 31 homes affected", ~1.5 min after onset |
| Rollout of a regressing model | halted 33 s into stage 1 (23 vs 5.3 ms, p = 8 × 10⁻⁸), 20 homes rolled back automatically |
| Rollout of a good model | 10 % → 50 % → 100 %, real gateway included |

## Results at a glance

The same household and the same traffic on the same 100/20 Mbit/s line: without anything, with the two free tools that people
who know about slow lines install, with our version 2.0 (as published until 9 December), and with this one. Medians of five runs each; a "worst delay" is
the 99th percentile, one way.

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

**On a steady line SQM looks after calls just as well.** The difference is what happens when the line changes, when a game runs
in the cloud, and on the TVs. What gives way is the torrent, and a download gets 10 % less than with cake-autorate, which lets
the line run full and pays with delay. On a line that changes every second the call waits 94 ms, with cake-autorate 83.

Version 2.0 did not follow a falling line in this kind of network, where only some of the addresses that it asks for the delay
give timestamps. Where all of them did, as in our lab until December, the call was good again after 3.8 s.

[`docs/FINDINGS.md`](docs/FINDINGS.md) reads every number plainly, including those that do not favour IntentQoS. Ranges, tests
and figures: [`results-2.1/REPORT.md`](results-2.1/REPORT.md).

**All network conditions are emulated**, on a real Linux 6.18 kernel with real TCP; see
[`docs/KNOWN_LIMITATIONS.md`](docs/KNOWN_LIMITATIONS.md). One afternoon on a physical OpenWrt One (9 December 2026, the version
of that day): with everybody online the worst delay of a call fell from 1158 to 64 ms.

Earlier sets, kept as they were: [`results/`](results/REPORT.md) (October, a clean lab whose kernel had neither CAKE nor
`fq_codel`: 160 runs, also with the rule classifier alone), [`results-india_ftth_evening/`](results-india_ftth_evening/REPORT.md)
(an Indian fibre home in the evening, with Wi-Fi stalls, BBR servers, 4G failover and a router-class CPU; the method is in
[`docs/FIELD_EMULATION.md`](docs/FIELD_EMULATION.md)). Classifier: [`docs/CLASSIFIER_REPORT.md`](docs/CLASSIFIER_REPORT.md).

## What is in the box

| Brief asks for | Where |
|---|---|
| Traffic-class and link-capacity estimator | `intentqos/classifier.py`, `features.py`, `context.py`, `apps.py`, `estimator.py`, `ml/` |
| Dynamic QoS policy engine and enforcement | `intentqos/needs.py`, `policy.py` (with safety shield), `twin.py` (tries changes first), `enforce.py` (class tree with CAKE queues + nftables), `daemon.py` |
| Dashboard: latency, jitter, loss, throughput, queue depth, fairness | Console **Monitor** view (`intentqos/web/console.html`), `GET /metrics` (Prometheus) |
| Automated baseline-vs-optimised experiments | `testbed/run_eval.py`, `scenarios.py`, `report.py`; run from the console's **Experiments** view via `testbed/labd.py` |
| API / UI for temporary service intent | `intentqos/intents.py` (leases), `questions.py` (in words), `console.py` (modes, schedules), `api.py` (`POST /api/intents`), console **Prioritise** view, the phone app |
| Architecture diagram | [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md); live version in the console's **System** view |
| Setup guide with versions, commands, verification | [`docs/SETUP.md`](docs/SETUP.md); verification steps run live in **System → Setup check** (`GET /api/setup-check`) |
| Scripted demo that resets, injects, collects, reports | `scripts/demo.py`, `make eval report` |
| Per-module inputs, outputs, states, failures, success | [`docs/MODULES.md`](docs/MODULES.md) |
| Known limitations vs. production | [`docs/KNOWN_LIMITATIONS.md`](docs/KNOWN_LIMITATIONS.md) |
| Third-party licences | [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md) |

## Quick start (emulated home network, one Linux machine)

```bash
sudo make lab              # testbed + engine + watchdog + lab server; console at http://localhost:8090/
make test                  # about 690 tests, four minutes (some need root, tc, node or scikit-learn and skip without)
pip install -r requirements.txt   # only to retrain the model or rebuild the report figures
```

The lab server brings up the emulated home network (clients, gateway, a bloated 100/20 Mbit/s
ISP modem, a server), starts the engine and watchdog in the gateway, and serves the console with
lab controls: start a video call, an ISO download, a backup, three TVs or a game; drop the link
to 20/5 Mbit/s; crash the engine; run a scenario against the baselines.

Without the lab server:

```bash
sudo make testbed          # the emulated home network only
sudo make engine           # IntentQoS in the gateway; console at http://10.255.0.2:8080/
sudo make demo             # second terminal: 80-second scripted story
```

Reproduce every number in the report: `sudo make dataset train eval report` (about 3 hours).
Deploy on a real router: [`docs/SETUP.md`](docs/SETUP.md#b-real-gateway).

## How it works

```
 5 x a second:   shaper counters + delay probes ─► capacity estimator (how fast does the queue grow?) ─► shaper rate
 every 500 ms:   flow counters from the kernel ─► classifier (user fix > ML if confident > rules) ─► what each app needs
                 intent leases (expire, budget, bargain) ─┐
                                                          ▼
                 policy: floors + leases + needs ─► tried on a copy of the home ─► SHIELD ─► tc/nft (verify, else roll back)
 every minute:   one row in the diary: how it was, and why
 always:         watchdog: stale heartbeat ─► known-safe state
```

- **Classification without payload.** 27 statistics of packet sizes, inter-arrival times, direction and burst structure. A
  random forest with isotonic calibration gives a real probability; split-conformal prediction gives a set of labels with a
  90 % coverage guarantee, and when that set has more than one label the model abstains and the deterministic rule baseline
  decides. The model sees no ports and no addresses; who owns the server's address gives the app its name and settles what the
  pattern alone leaves open (a film that fills its buffer looks like a download). One click corrects a label at once and
  stores the example for retraining; a Page-Hinkley detector flags drift.
- **Capacity from delay, not speed tests.** ICMP timestamp probes give one-way delay up and down separately. When the
  *minimum* delay over 400 ms rises (a standing queue, not a spike), the speed at which it grows says how much too much is
  being sent: one reading gives the line's speed. The shaper lets the queue drain and goes straight there. A line that seems
  to have more to give is asked in small steps, more often when it was recently faster. The idea of following delay is
  cake-autorate's; the method is our own.
- **Policy that cannot starve anyone.** Every class keeps a floor (bulk 5 %, pages 10 %, voice, video and TV 5 % each), then
  leases, then calls and games, then the next picture step of the TVs, then the rest. What a class does not use, the kernel
  lends to the others at once. A shield enforces rate bounds, step limits and a change budget; a starved class triggers a
  rollback.
- **Intents as leases.** Expiry (≤ 8 h), a per-person daily budget, admission control (≤ 60 % of the link for all leases),
  conflicts resolved by weighted Nash bargaining, and a live assurance check ("Working", "Not meeting its goal", "Link too
  slow for this"). A lease that would break somebody's call is held back, with the reason.
- **Enforcement you can inspect.** A tree of seven classes with CAKE queues inside (fair per device, then per connection);
  nftables maps with timeouts give each flow its class and a DSCP code point (so Wi-Fi WMM honours it). Every change is
  applied, read back and committed, or rolled back.

## Repository layout

```
intentqos/        the engine: the control loop (capture, features, classifier, context, apps, estimator, needs, policy, twin,
                  enforce, intents, daemon, watchdog), what it tells people (insights, questions, ready, offers), how it looks
                  after itself (vitals, healer, care, remote, airwaves), agent, usp, apiauth, srp, web/console.html
router/           iq-capture.c and iq-flow.bpf.c (counting in the kernel, delay probes), static binaries (router/bin), OpenWrt
                  package and init script, build_ipk.py, build_update.py, packages (router/dist), container image for prplOS LCM
kit/              the home kit's programs for laptops (Go): Router Setup, Operator Console, Test Kit, 4G Bridge, Start
controller/       fleet controller: core, server, db, security, pki, seed, simfleet, web/ops.html,
                  web/app.html (consumer app)
testbed/          namespace testbed, traffic generators, delay line, scenarios, evaluation, report,
                  labd.py (the console's lab server), rivals.py (SQM and cake-autorate on the same line), soak.py (days on end)
scripts/          stack.sh (whole system, or one part), demo, replay recorder and builder, figure rendering
launcher/         Windows launchers (Go): build.py, wsl-setup.sh; built exes go to dist/
ml/               dataset recorder and generator, trainer (calibration + conformal)
models/           trained model bundle + its evaluation report
config/           testbed.toml (includes the lab agent), example-router.toml
deploy/           systemd units (hardened)
docs/             JUDGES.md (start here), product, router profile, agent protocol, controller, consumer app, deployment,
                  architecture, modules, setup, limitations, demo runbook, classifier report,
                  UX brief, console-replay.html
results-2.1/      this version against no QoS, SQM, cake-autorate and version 2.0: REPORT.md, report.html, figures, summary.json
results/          clean-lab set of October: REPORT.md, report.html, figures, summary.json (raw runs: regenerate with testbed.run_eval)
results-india_ftth_evening/  field-calibrated set: REPORT.md, report.html, figures, classifier accuracy
systemsim/        real Linux 6.18 in virtual time (uml), an emulated OpenWrt One (openwrt-one), the reference USP agent (usp)
showcase/         IntentQoS Live: the website that runs every page in the browser (scripts/build_showcase.py)
tests/            unit tests (CI: .github/workflows/ci.yml)
```

Licence: MIT. Three OFL-licensed typefaces are bundled (subset); see [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md).

## Full-system emulation (Nov 2026)

The whole Round 2 setup was run in emulation against the real OpenWrt 25.12.6 image: Router Setup installing over
SSH with real packages, the Operator Console, Test Kit, 4G Bridge and phone app driven through their windows, a
household of eight devices on emulated fibre, Wi-Fi and 4G, and fibre-to-4G failover, power cuts and console
outages. It found and fixed eight real problems (an engine crash on real firmware among them). Report, charts,
screenshots and evidence: [results-systemsim/REPORT.md](results-systemsim/REPORT.md); harness: [systemsim/](systemsim/README.md).
