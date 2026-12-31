# Architecture

![The whole system: home, operator and household app](img/architecture.png)

The parts one by one, as flows, state diagrams and sequences: [the drawings](atlas/README.md).

## System: three tiers

```mermaid
flowchart LR
  subgraph home[Each home: the router package]
    ENG[Engine<br/>classify, estimate, shape]
    WD[Watchdog]
    AG[Agent<br/>outbound HTTPS only]
    CAP[iq-capture<br/>loads the counter into the kernel,<br/>sends the delay probes]
    CAP --> ENG
    WD -. heartbeat .-> ENG
    AG -- local API, allow-listed --> ENG
    USPA[the gateway's own<br/>USP agent, if it has one] -. "TR-181 object" .-> ENG
  end
  subgraph isp[ISP data centre: the controller]
    API[Agent API<br/>enrol, sync, long-poll]
    CORE[Alerts, incidents, diagnosis,<br/>rollouts + guard, reports]
    DB[(SQLite / time-series)]
    OPS[Operator console /ops/]
    APP[App backend /v1/app/]
    NB[Northbound API + webhooks]
    API --> CORE --> DB
    OPS & APP & NB --> CORE
  end
  PHONE[Subscriber app] --> APP
  BSS[BSS / billing / OSS] --> NB
  AG -- "TLS + HMAC per request;<br/>Ed25519-signed configs and models" --> API
```

| Tier | Process | Trust boundary |
|---|---|---|
| Router | engine (root caps: `CAP_NET_ADMIN`, `CAP_NET_RAW`), watchdog, agent, capture helper | The local console and API need the router key, which is proved and never sent ([SECURITY.md](SECURITY.md)); the agent can only call an allow-list of local API routes and verifies the operator's signature on every setting, model, order and software update before anything happens |
| Controller | one Python service (HTTPS), housekeeping thread every 15 s | Staff sign in with roles (viewer, support, noc, admin), locked out after 5 failures in 15 min; subscribers with phone + OTP; BSS with an API key. Every access to a home is audited and visible to that subscriber. It also writes measured line speeds as overrides for LibreQoS, for networks that shape per home |
| App | a web app served by the controller | Sees only its own home; live actions are relayed to the router, not stored |

Details: [AGENT_PROTOCOL.md](AGENT_PROTOCOL.md), [CONTROLLER.md](CONTROLLER.md),
[CONSUMER_APP.md](CONSUMER_APP.md), [ROUTER_PROFILE.md](ROUTER_PROFILE.md).

### The lab: all three tiers on one laptop

```
Windows                         WSL 2 (Ubuntu), /opt/intentqos
  launcher .exe ──wsl.exe──►   scripts/stack.sh up <part>
  (Go, embeds the release)       ├─ controller   :8443 HTTPS (agents)   :8088 HTTP, 127.0.0.1 only (consoles)
                                 ├─ simfleet     240 simulated homes, same signed protocol
  Edge --app windows ◄────────── ├─ testbed      network namespaces: 8 devices, gateway, 100/20 Mbit/s modem, server
    :8090  gateway console       ├─ engine, watchdog, agent   in the gateway namespace (real tc + nftables)
    :8088  /ops/ and /app/       └─ labd          :8090 console + lab controls (traffic presets, link, faults)
```

The launchers only install and start; every process is the same code that would run on a router
or in a data centre. On Linux, `sudo scripts/stack.sh up` does the same without Windows.

## The engine on the gateway

The engine is a single control loop on the home gateway. Five times a second it reads the
shaper's own counters and the delay probes; every 500 ms it also re-classifies flows
and re-runs the intent leases. In a quiet home it slows down to once a second and probes
less. Whatever it decides passes through a safety shield before it reaches the kernel,
and a separate watchdog process can always put the gateway back into a known-safe state.
It works the same with or without a controller.

## Components by layer

| Layer | Component | Where |
|---|---|---|
| Device | Household devices generate traffic; any phone/laptop opens the dashboard and declares intents | LAN |
| Edge | (1) capture, (2) classifier, (3) capacity estimator, (4) policy engine + shield, (5) enforcer, (6) intent leases, (7) API/dashboard, watchdog | `intentqos/` on the Linux gateway |
| Edge, around the loop | what each app needs (`needs.py`), a trial copy of the home that every change is tried on (`twin.py`, `ready.py`), the diary and its causes (`insights.py`), answers in words (`questions.py`), the router's own health and repairs (`vitals.py`, `healer.py`), Wi-Fi (`airwaves.py`), who is at home (`people.py`), the guard (`guard.py`) | `intentqos/` |
| Edge, kernel | per-flow counters in an eBPF program that the helper loads by itself; nftables verdict maps (flow → class mark → priority + DSCP); the `tc` shaper on LAN egress (download) and WAN egress (upload): a tree of seven classes with CAKE queues inside TV, pages and downloads | kernel |
| Network | ISP access link (the bottleneck), delay reflectors (ICMP timestamp or echo; DNS or a connection where no ping gets through), internet services | outside the home |
| Data | per-tick time series (JSONL), event log, intent leases, user corrections and overrides, model (`.iqm`); volatile data in RAM (`/tmp`), small state in `/etc/intentqos` | `data/`, `models/` |
| Fleet | agent → controller: telemetry, events, command results; controller → agent: signed configs, models, software, orders, relayed console calls | `intentqos/agent.py`, `remote.py`, `controller/` |
| Analytics | dataset recorder, trainer (calibration + conformal threshold), evaluation harness, report generator | `ml/`, `testbed/` |
| User interface | engine console, REST API, Prometheus `/metrics`; operator console and consumer app on the controller | `intentqos/api.py`, `intentqos/web/`, `controller/web/` |

## One tick, step by step

```mermaid
flowchart LR
  subgraph kernel[Kernel data path]
    NFT[nftables map<br/>flow to class]
    TCD[tc download shaper]
    TCU[tc upload shaper]
  end
  CAP[1 Capture<br/>headers only] --> CLS[2 Classifier<br/>rules + calibrated forest<br/>conformal abstain]
  REF[(Delay reflectors)] --> EST[3 Capacity estimator]
  TCD -. counters .-> EST
  CLS --> POL[4 Policy engine]
  INT[6 Intent leases] --> POL
  EST --> POL
  POL --> SH{Shield}
  SH --> ENF[5 Enforcer<br/>apply, read back,<br/>commit or roll back]
  ENF --> TCD & TCU
  CLS --> NFT
  API[7 API and dashboard] --> INT
  API --> CLS
  WD[Watchdog] -. stale heartbeat .-> kernel
```

1. **Read counters** over netlink, without starting a program: achieved throughput per direction, per-class bytes, backlog, drops.
2. **Estimate capacity**: the delay above its normal value, how fast it grows, how fast packets arrive while it lasts, and what waits
   in our own queue give the line's speed per direction → shaper rate.
3. **Every 500 ms**: close the flow windows, classify (user correction → ML if confident → rules),
   run leases (activate, expire, re-bargain), work out what each app needs, map flows to classes, sync nftables marks.
4. **Decide** guarantees per class; try them on the copy of the home; **shield** them; apply only if the change is ≥ 5 %.
5. **Check health**: a class with backlog and no service for 3 s triggers a rollback.
6. **Publish**: heartbeat (for the watchdog), history, one diary row a minute, dashboard snapshot, Prometheus.

## Why these choices

| Decision | Alternative considered | Why |
|---|---|---|
| A tree of classes with CAKE queues inside, not one CAKE with four tins | CAKE alone (`diffserv4`) | The same cost per packet (measured), but classes can hold what an app needs, lend what they do not use and take turns by need; one CAKE serves calls as well on a steady line, and TVs and cloud games worse in a full home ([FINDINGS.md](FINDINGS.md)) |
| Counting in the kernel, taken over only after it has counted the same as the packet ring | Trust the new path at once | A wrong counter would steer the whole home; two ways that agree on live traffic rarely share a fault |
| Shape below the bottleneck with CAKE/HTB and keep the queue at home | Ask the ISP for priority (DSCP upstream) | Most ISPs bleach DSCP; only the home side is controllable |
| Latency-driven capacity estimate (delay rise under load) | Periodic speed tests | Speed tests add load, are slow, and AQM distorts them (arXiv 2511.19213) |
| The line's speed also from the pieces of a film: the byte counter read a hundred times a second while they matter | Only the shaper's counters, five times a second | A piece is over before two looks; an evening with a film and a call looks idle while every piece fills the modem ([FINDINGS.md](FINDINGS.md), S10) |
| ICMP *timestamp* probes | RTT-only ping | Separates upload from download bloat; with RTT only a congested upload wrongly throttles download |
| Header-only statistical features | DPI / TLS SNI | The brief forbids payload inspection; it also keeps the system honest under encryption |
| Random forest + isotonic calibration + split conformal | Deep model | Small, fast (ms per batch), explainable, and the conformal set gives a coverage guarantee and a principled "abstain" |
| ML only in classification; deterministic, shielded policy | RL policy | The brief asks for bounded, reversible remediation; a shielded controller is provably within its envelope |
| Leases with budgets and bargaining | A "priority" toggle | A toggle is permanent unless someone remembers to turn it off, and two toggles conflict silently |
| Separate watchdog process | Try/except inside the engine | A crashed or hung engine cannot fix itself |
| New software is tried next to the old and has to earn its place | Install and hope | A router that does not come back costs a visit; the old version returns by itself, also after a power cut |
| Answers from word lists and measurements | A language model | It runs on the router, nothing leaves the home, and it can say only what was measured |
| stdlib HTTP server, TOML config | FastAPI, YAML | Fewer dependencies on a router; rule mode needs nothing beyond the Python standard library |
