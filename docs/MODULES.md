# Module specifications

The brief asks for independently testable modules with defined inputs, outputs,
state transitions, failure handling and success conditions. Each module below is
one Python file under `intentqos/`, has unit tests in `tests/test_modules.py`, and
is exercised end-to-end by the scenarios in `testbed/scenarios.py`.

---

## 1. Capture & flow tracker — `capture.py`

| | |
|---|---|
| **Inputs** | LAN-side interface (`interfaces.lan`), LAN subnets: the configured IPv4 subnet plus the IPv6 prefixes found on the LAN interface (`interfaces.lan_ipv6_auto`, followed when the ISP changes them) |
| **Outputs** | `FlowTable` of bidirectional flows keyed `(lan_ip, remote_ip, proto, lan_port, remote_port)`: counters, first 16 packets (size, inter-arrival, direction), 0.5 s window summaries, 8 s history. Capture statistics, including kernel drops. |
| **State** | per flow: `new → active → idle (no packets > 10 s, excluded from policy) → expired (30 s idle, or FIN/RST + 3 s)` |
| **Privacy boundary** | `AF_PACKET` with a 96-byte snap length; only Ethernet/VLAN, IPv4/IPv6 (+ extension headers) and TCP/UDP header fields are parsed. A unit test changes payload bytes and checks the parse result is identical. Nothing is decrypted, stored or logged from payload. |
| **Failure handling** | socket errors → counted, thread reopens the socket with exponential back-off (0.5–5 s). Kernel drops are exposed on `/metrics` (`capture_kernel_drops_total`). While capture is down, the policy keeps the last labels and the shaper keeps running. |
| **Success condition** | per-flow byte counts match the generator's sent bytes; LAN↔LAN traffic is ignored; both directions merge into one flow (unit tests `TestCapture`). |
| **Counting inside the kernel** | With `capture.backend = auto` (the default) and a bridged LAN, `iq-capture` loads `router/iq-flow.bpf.c` into the kernel itself (no `tc`, no libbpf; from Linux 6.6 on no kernel module either) and reads the result instead of copying every header. It starts *next to* the packet ring and takes over only after it has counted the same traffic within 10 %; if it fails later, the ring goes on at once. Interfaces that come and go (a radio restarting, a PPPoE session) are attached again. All fields of 1,500 random packets of every kind equal the packet ring's (`tests/test_kernel_engine.py`). `helper` keeps the ring, `ebpf` asks for the kernel on any interface. |
| **A helper that hangs or dies** | Every wait for the helper is limited to 2 s. It is started again up to three times in ten minutes, then the Python loop takes over, and the event log says so (`tests/test_capture_helper.py`). |

## 2. Traffic classifier — `classifier.py`, `features.py`, `ml/train.py`

| | |
|---|---|
| **Inputs** | active flows; 27 header-only features (`features.FEATURE_NAMES`): packet-size statistics, inter-arrival timing, direction ratio, ON/OFF burst structure, early-flow statistics, protocol number. Ports and addresses are deliberately **not** features. |
| **Outputs** | per flow: `label ∈ {voip, gaming, video, streaming, web, bulk}`, `confidence` (isotonic-calibrated), conformal prediction set, `source ∈ {user, ml, ml-hold, rules, rules-fallback}` (`ml-hold`: the model is unsure but the class the flow earned from a confident decision is still in its prediction set, so the flow keeps it), and the *committed* label that drives enforcement. |
| **Baseline** | `RuleClassifier`, qosify-style: UDP with average packet < 500 B → voice, UDP larger → video, TCP above 100 pps for 5 s → bulk, otherwise best effort. |
| **ML** | random forest (60 trees, depth 14) + isotonic calibration. Split-conformal threshold at α = 0.10: if the prediction set has more than one class the model **abstains** and the rule label is used. 2.0: a forest per flow-age phase (0–2 s, 2–10 s, older) where it beats the single forest on calibration data; one-sided adaptive conformal inference (sets widen when labelled outcomes show misses); weak labels for UDP flows to Microsoft 365 "Optimize" ranges; a per-session vote before falling back to rules. |
| **State** | per flow: `unlabelled → provisional → committed`. A new label must persist 2 ticks (1 s) before it moves a flow (anti-flap). User corrections commit immediately. |
| **Correction loop** | `POST /api/flows/label` or the dashboard menu → override for that flow or for the same device + protocol + remote port; applied on the next tick; the header features are appended to `data/corrections.jsonl`; `ml/train.py --corrections` folds them in (5× weight). |
| **Drift** | Page-Hinkley detector over finished connections: was the model mostly unsure about it? One odd connection, however long, is no alarm; when the share of unsure ones rises for good, a `drift` event tells the operator to collect corrections and retrain (`tests/test_drift_alarm.py`). |
| **Failure handling** | missing or incompatible model (feature list mismatch) → rule baseline, with an event and `model_loaded=false` on the dashboard. |
| **Success condition** | the hybrid beats the rule baseline on held-out sessions at the *scheduling-class* level, and the scenarios show the outcome improves (S3 TV bitrate, S1 call latency at download onset). See `docs/CLASSIFIER_REPORT.md`. |

## 3. Link-capacity estimator — `estimator.py`

| | |
|---|---|
| **Inputs** | ICMP timestamp replies (one-way delay per direction) from those of the configured reflectors that give them; where nobody does, or the network lets none through, echo replies (round trips), ICMPv6 ones too when the router has IPv6; where the network lets no ping through at all, the answers of the same addresses to a DNS query, and where not even that gets through, the time to connect to port 443 (sent by `iq-capture -P`, one small process, every 50 ms while there is something to find out and up to every second in a quiet home; three Python threads do it, with pings alone, where the helper is missing); achieved throughput per direction from the shaper's own counters (read over netlink). |
| **Outputs** | shaper rate per direction, state, delay rise above baseline (ms), per-reflector baselines, confidence (reflector health). |
| **Algorithm** | Baseline per reflector falls fast and rises slowly, only while load < 40 % (the idea of cake-autorate, re-implemented; no code copied). **A queue** = the *minimum* delay rise over the last 400 ms (at least 3 samples) exceeds +15 ms, or two samples in a row are 45 ms up while the line is busy (the line just got slower). **Its speed is read from the queue**: a queue that grows by *s* ms per ms is filled (1 + *s*) times faster than the line empties it, and for downloads, what still arrives while the queue stands *is* the line's speed. The shaper then sends clearly less until the queue is empty (for downloads: the less, the deeper the queue still is and the longer it does not move, because many senders go on for ten round trips as if nothing had happened) and goes straight to 95 % of that speed (90 % while calls or games come first and nobody looks for more). **Looking for more**: under load without a queue the rate goes to the known speed at once, waits there (4 s, doubled up to 32 s each time the speed is confirmed; only once, after a full line has fallen, not at all, because what was read while the senders had stalled is often too low), then climbs past it in growing steps; a few milliseconds of queue, or a delay that clearly rises, end the climb. **A line that lost a good part of its speed** (below 70 % of what it has carried without a queue) will probably get it back, so for half an hour the wait never grows beyond 8 s, also in a calm hour. **At the highest rate it allows** the estimator is not looking for anything: only a queue that stands counts there, not the moment of delay when the next piece of a film arrives, and a line that carries that rate is no longer called slower. **Each line is remembered** (the main line, the backup, or a gateway's address): back on the main line the rates restart at what it carried before. **A line that has little to do** (a film, pages, a call) never looks busy, so a slower line shows only as a queue of a quarter of a second behind every piece of the film. The estimator takes delay there for the line's when more arrives in that moment than is usual (our packets come out of our own queue back to back) and it lasts, or comes back with the second or third piece; delay that others cause is left alone (`tests/test_bursts.py`). How fast a piece came is measured by the native helper, which reads the WAN interface's byte counter every 10 ms while the probes are quick: a look of 200 ms is longer than the piece. (Where a network driver brings that counter up to date only now and then, the engine notices, says so and does without.) **Somebody else's delay on a busy line** (neighbours, the provider's network) used to cost half of the speed each time. Now what arrives is the witness: while downloads come as fast as we let them through, the line has not become slower, and a small step back empties what may have formed; while a queue stands at the provider, they come exactly as fast as the line is, so its speed is read again at every look until the queue is gone; when a full line falls, our own queue runs dry at once, and one look is enough; delay that disappears faster than a queue can empty takes the cut back; and when more comes than was read or allowed, the reading was too low and is corrected at once, because nobody can send more over a line than it carries (`tests/test_others_delay.py`). **On a line whose delay jitters** (a phone's 4G) a queue shows late. There the climb goes in small steps, only as far as somebody uses it, and ends when no more comes although more is allowed; while somebody is in a call the waits between two climbs double as on any other line, and the shaper stays 10 % below the line instead of 5 %. **On a line that is never the same for long** (a Wi-Fi that others share, a mobile network) a standstill of a tenth of a second looks like a line that has fallen: next to nothing comes, and then there is a queue. The rate is cut all the same, but only to half, and the next two or three tenths decide: the same amount twice while the queue stands is what the line carries now, more than was let through before means that it is as fast as it was, and when the queue is gone and neither was seen the rate goes back in quick steps. After three surprises in half a minute what is known of the line counts for less: the next look for more comes after 0.8 s (not while somebody is in a call), and a delay has to stay for three seconds to count as a longer way (`tests/test_unsteady_line.py`). **Where only round trips are known** a queue in one direction looks like one in the other. A deep delay then holds back every direction that carries anything; when it is gone, they get their rates back one after the other, in steps of a quarter, until one of them meets the queue again. A small delay is asked of the upload first, because the queue in the modem shrinks as soon as the router sends less: if it does not, the upload goes on as before and it is the downloads' turn. Only one direction at a time looks for more (when both have begun, the one that is further goes on), and a longer way counts only when neither can be the cause (`tests/test_round_trips.py`). **When a call waits in our own queue** and nothing waits at the line, it is we who hold it back (after a bad second on a phone's uplink the camera needs more than is left): then the rate rises by a fifth at every look until the call does not wait any more. **When one direction finds that a line is back,** the other looks for more at once instead of waiting for its turn. It looks for more only while somebody would gain by it. **A longer way** (failover to 4G, another route) raises the delay whatever is sent. A queue at the provider empties as fast as the line is, so when clearly less comes than the line has just shown it can bring, there is no queue, and the delay of that moment is the way: known after about a second. Without the meter, and for uploads, the rate is halved twice, and what stays is the way. The normal delay is then learned again and the rate returns; if a queue showed as well, or a full line fell, the speed that was read counts. A way that gets shorter again is a reason to look for more at once. When the router itself changes to another line, everything the old one showed is forgotten, late answers to its probes included. When idle: drift toward the plan rate, only 30 s after the last queue and not past the speed it showed; on the backup line not at all, because the plan is the main line's. Clamped to [max(2 %, 1 Mbit/s), 90 %] of the plan for downloads (shaped after the bottleneck, so they need more margin) and 95 % for uploads. The router's own probes travel in their own class outside the shaped tree, so they measure the line's queue, never ours. |
| **State** | per direction: `idle / low / high / bloat / check / settle / rebaseline`, plus global `blind` |
| **Failure handling** | no replies for 2 s → `blind`: never increase, cap at base rate, banner on dashboard. Who has given no timestamp for half a second is asked for an echo as well, and every five seconds for a timestamp again, so another line that drops them (or lets them through) is no surprise; while somebody gives them, the others are asked once a second. When no ping has been answered on this line within a second and a half, names are asked for (DNS), and when that brings nothing for as long, connections (dropped as soon as they stand, or are refused); a ping is tried every five seconds, and once one is answered only pings count, because the box of some providers goes on answering names when its line is cut (`tests/test_prober.py`). **Nobody has ever answered on this line**, although downloads go on coming after three seconds at the lowest speed we would hold back to: then it was no queue, the speed goes back to what it was and stays fixed, as with ordinary QoS, and whether the internet works is judged by what arrives. Half a minute of downloads without an answer on a line that used to answer is no queue and no outage either: the network has changed, and it is found out about anew (`tests/test_failover_estimator.py`). Raw socket unavailable → fixed rate at the configured ceiling (90 % down, 95 % up). |
| **The router's own limit** | A queue that forms while packets fill a processor core (≥ 85 %) is the router's, not the line's: it is not reported as the provider's speed, the shaper settles at 90 % and looks for more only when the core has room again. |
| **Success condition** | after a 100 → 20 Mbit/s drop, interactive delay returns within 30 ms of baseline and stays there (S2 `recovery_s`), without oscillating (policy-change counter). |

## 4. Policy engine — `policy.py`, `daemon.py`

| | |
|---|---|
| **Inputs** | committed labels, per-flow rates, active intent leases with grants, estimator rates, last applied plan, change counter. |
| **Outputs** | plan `{down, up} × {rate, guarantee per class}` and a flow → class map. |
| **Logic** | by need (`needs.py`): each app in use has a need in kbit/s from what it is, not from what it manages to send now (a squeezed call still needs its HD picture; a TV needs its next quality step). Boosts first in their own class, then calls, then TV, then the rest; every class keeps a floor (voice, video, TV and bulk 5 %, pages 10 %); a call or game keeps an absolute floor even on a very slow line. Whatever a class does not use, the kernel lends to the others at once. Calls and real-time traffic together are capped at 60 % of the line. **What our queues drop of a download has already come over the line**, so the shaper lets that much less through (`daemon._read_stats`); and a class that many connections share gets a longer queue, because each packet waits for the others anyway (`HtbBackend.aqm_target_ms`, `tests/test_waste.py`). **While somebody talks or plays, films take at most 60 % of the line at a time and pages 80 %** (more only if the films need it): a piece of a film that uses all of it is over before our queue can slow its sender, and then every piece piles up at the provider in front of the call. |
| **Shield** | after every decision: rate within bounds, +15 %/−85 % step limits (cutting is the safe direction: a line that drops to a fifth is followed at once), floors restored, guarantees scaled to fit, change budget (180 a minute; when it is used up, a decrease still goes through at once and a rise of a tenth or more once a second, because a line that is never the same for long needs both). Every correction is counted (`shield_interventions_total`). |
| **State** | `last-known-good plan` ↔ `applied plan`; hysteresis skips changes under 5 %. |
| **Failure handling** | exception in a tick → logged, last-known-good plan stays in force. Starvation detector: a class with backlog and zero service for 3 s → rollback to last-known-good and an event. |
| **Success condition** | no class starves in any run (`starved_seconds` = 0 for bulk), interactive classes keep their reservation under contention (S1, S3). |

## 5. Enforcement — `enforce.py`

| | |
|---|---|
| **Inputs** | plan, flow → class map |
| **Outputs** | Linux `tc` tree on the LAN egress (download) and WAN egress (upload); nftables rules on forwarded packets: one look-up by connection (`cls4`/`cls6`: 5-tuple → mark, element timeout 60 s, refreshed every 20 s), one by class → `skb->priority` (lane) and DSCP (EF/AF41/AF31/CS0/CS1, so Wi-Fi WMM honours it). About 760 instructions a packet, down from 2,100 when each class was compared in turn. The rules for paused devices are there only while somebody is paused. |
| **Backends** | **Class tree** (the default): HTB with seven classes (boost, voice, video, TV, pages, low-latency, downloads), guarantees by need, borrowing by priority; CAKE queues inside TV, pages and downloads (fair per device, then per connection), `fq_codel` in the others (short `bfifo` if the kernel lacks both); in the two lanes of calls it holds at most a fifth of a second, because a camera sends on when less goes out than it makes, and CoDel answers such a sender far too slowly. **CAKE alone** (`diffserv4`, `dual-dsthost`/`dual-srchost`, `ack-filter` upstream) where the kernel has no `fq_codel`. |
| **Transaction** | apply in one `tc -batch` (both directions) → read back over netlink (`RTM_GETTCLASS` / `RTM_GETQDISC`; `tc -j` as fallback) and compare rates → commit as last-known-good, or roll back (in-place `change` first, full rebuild if the tree is damaged). |
| **Failure handling** | nft batch failure (an element expired underneath) → per-element retry; marks expire by themselves if the engine dies; the watchdog deletes the whole table. |
| **Success condition** | read-back matches within 5 %; `apply_failures` stays 0 in all runs. |

## 6. Temporary intent API — `intents.py`, `api.py`

| | |
|---|---|
| **Inputs** | `POST /api/intents {target, duration_s, goal, priority, requester, label, demand_*}`; `?dry_run=1` for a preview. |
| **Outputs** | a lease with grant (kbit/s), expiry, assurance status; or a rejection with a reason and the earliest time it could be granted. The preview lists which devices give up guaranteed share. |
| **Effect on traffic** | the leased device's video, interactive web (or, for a throughput goal, all its flows) move to the top *intent* class with the bargained guarantee; its voice/game flows stay in the voice class so they do not queue behind its own video. |
| **Rules** | duration ≤ 8 h; per-requester budget of boost-minutes per day; all leases together ≤ 60 % of capacity (best effort and bulk keep their floors); conflicts = overlapping time window *and* insufficient shared capacity; resolved by weighted Nash bargaining (`water_fill`, weights = priority). |
| **State** | `scheduled → active → expired | cancelled`; assurance `pending → satisfied | degraded | infeasible`, re-checked every 0.5 s against estimated added delay and measured throughput. |
| **Failure handling** | leases persist across restarts (`data/intents.json`). If the engine dies, the watchdog removes all boosts. |
| **Success condition** | S4: the chosen call keeps low delay while the other call and the backup keep working. |

## 7. Metrics & console — `metrics.py`, `console.py`, `web/console.html`, `/metrics`

| | |
|---|---|
| **Inputs** | engine snapshot every 0.5 s; `GET /api/system`, `/api/setup-check`, `/api/inspect`, `/api/model`; lab server `/lab/*` when present |
| **Outputs** | the console: seven operator views (Monitor, Traffic, Link, Policy, Prioritise, Experiments, System) and a Household view (Home, Devices, Prioritise); Prometheus exposition at `/metrics`; per-tick JSONL time series. |
| **Console services (`console.py`)** | grade from the 95th percentile of added delay over 60 s, Waveform thresholds (A+ < 5 ms … F ≥ 400 ms); device registry (names and types, `PUT /api/devices/<ip>`, persisted in `data/devices.json`); modes (`POST /api/modes/<id>/activate`, each an ordinary lease); schedules (`POST/DELETE /api/schedules`, a day-and-time window that starts one lease per day); engine CPU and memory; the setup guide's checks run live; verbatim `tc -s` and `nft` output. |
| **Operator controls** | `POST /api/automation {paused}` holds the safe baseline and stops adaptation; `POST /api/rollback` returns to the last verified policy; `POST /api/safe`. Each is logged in the change log with its reason, as is every adaptive change (`apply_log` in the snapshot). |
| **Fairness** | Jain's index over busy devices, normalised by max-min fair share (Ware et al. 2019 motivate demand awareness); the harness also reports Ware's harm-style comparisons via per-arm deltas. |
| **Failure handling** | the console shows "Engine not reachable" and retries every second; an in-page token dialog on HTTP 401; with a recording embedded it falls back to a clearly labelled replay. |
| **Success condition** | every number in the evidence report can be read live in the console during a demo, and every brief deliverable has a screen that proves it (`docs/UX_BRIEF.md`). |

## 8. Experiment harness — `testbed/`

| | |
|---|---|
| **Inputs** | number of seeds, scenario list, arm list |
| **Outputs** | `results/runs/<scenario>/<arm>/seedNN/metrics.json`, engine time series and events, `results/REPORT.md`, `results/report.html`, figures, `summary.json` |
| **Procedure** | per run: reset ISP rate and gateway → start the arm → seeded timeline of flows and conditions → metrics → cleanup. Arm order shuffled per seed; every arm gets the same seeded parameters. |
| **Failure handling** | a failing run is recorded with its error and excluded; `--resume` continues an interrupted campaign. |
| **Lab server (`labd.py`)** | serves the console, proxies the engine API, and runs scenarios on request (`POST /lab/experiments/run`), reporting progress and serving the resulting summary and figures. Also: traffic presets, link conditions, engine kill/restart. |
| **Success condition** | one command reproduces the whole report: `make testbed eval report`. |

## 9. Router runtime — `router/iq-capture.c`, `treemodel.py`, `manage.py`, `uciconf.py`

| | |
|---|---|
| **Inputs** | packets on the LAN interface (helper); `models/flowclf.iqm`; managed settings from the controller; `/etc/config/intentqos` (UCI) |
| **Outputs** | per-flow aggregates every 0.5 s (`W`/`X` lines on stdout); class probabilities and conformal sets; the live config overlay (`state_dir/managed.json`); per-device usage |
| **States** | helper running / exited (engine falls back to Python capture); model loaded / swapped (previous kept for rollback); managed version |
| **Failure handling** | helper death → Python capture and an event; model file that fails signature, hash or size checks is not loaded; a managed setting outside the allow-list or its bounds is rejected whole; floors summing above 60 % are rejected |
| **Success condition** | aggregates bit-identical to the Python capture (`tests/test_capture_helper.py`); probabilities within 3 × 10⁻⁸ of scikit-learn; engine 2.7 % CPU and 25 MB on x86 |

## 10. Router agent — `agent.py`, `ed25519.py`

| | |
|---|---|
| **Inputs** | controller URL, operator CA, serial and claim code, release public key; the local engine API |
| **Outputs** | enrolment; telemetry every 15 s at the consented level; command results |
| **States** | unenrolled → enrolled; online / offline (telemetry buffered, up to 480 records); telemetry level basic / standard / diagnostic (≤ 60 min) |
| **Failure handling** | the agent is a separate process: if it fails, shaping continues. Unknown device → re-enrol with the claim code. Unsigned or badly signed config/model → refused. Relay calls outside the allow-list → refused on the router |
| **Success condition** | zero-touch enrolment, signed config applied, relay round trip ≈ 0.1 s in the lab (`tests/test_router_and_controller.py`) |

## 11. Fleet controller — `controller/`

| | |
|---|---|
| **Inputs** | agent telemetry, events and results; staff actions; subscriber actions; BSS calls (northbound API) |
| **Outputs** | alerts, incidents, diagnoses, signed configs and models, rollout decisions, reports (CSV), notifications, webhooks, audit log |
| **States** | per home: online / offline, alert set, config and model versions; per rollout: stage n of N → completed / halted / rolled back; per incident: open → investigating → identified → resolved |
| **Failure handling** | rollout guard halts and rolls back on a significant delay regression (always-valid sequential test; Mann-Whitney also reported) or apply failures; incident correlation needs ≥ 25 % and ≥ 3 homes on one OLT; replayed or stale agent requests rejected (nonce cache, 5-minute window) |
| **Success condition** | lab: OLT incident opened for 30 of 31 homes; bad model halted 33 s into stage 1 with 20 homes rolled back; good model reached 100 % |

---

## IntentQoS 2.1 modules (December 2026)

| Module | Inputs | Outputs | Failure handling | Tests |
|---|---|---|---|---|
| `needs.py` | apps in use, their devices and rates | a need in kbit/s per app; class guarantees; how pages, TV and downloads take turns | an app it does not know needs nothing and shares what is left | `test_needs` |
| `context.py` | flow history per device | what a flow really is when the pattern alone is ambiguous (a film filling its buffer, the voice of a video call) | without enough history the classifier's word stands | `test_context` |
| `apps.py`, `models/apps.json` | the server's address and port, the kind of traffic | an app's name ("Zoom", "Netflix") and a correction where the owner settles it | shared clouds have no name | `test_apps` |
| `twin.py` | needs, line speed, delays, a planned change | every app's quality before and after, on a copy of the home; keeps score of its own error | a forecast that was off lately is shown as uncertain | `test_twin_ready` |
| `ready.py` | an activity and a device | "will it work right now?", and what would help | says "cannot tell" without a measured line | `test_twin_ready` |
| `insights.py` | one row a minute, for a day, in memory | the one cause behind each slow moment, and what to do about it | nothing measured, nothing said | `test_insights` |
| `questions.py`, `nlintent.py` | a sentence in English, Hindi or both | an answer from the diary, the trial copy, the readings or the counters; or a drafted boost or pause that waits for a yes. No language model | says so when it does not understand and offers examples from this home; asks "which one?" when a word fits several devices | `test_questions` (some 75 real phrasings asked of a whole engine), `test_insights` |
| `vitals.py`, `healer.py`, `care.py` | some thirty readings of the router | repairs, gentlest first, each checked; plain advice when a person is needed | a repair that interrupts traffic waits for the end of a call or game; no fault more than once an hour; a service script is never cut off half-way; a service somebody switched off stays off | `test_vitals`, `test_care` |
| `remote.py`, `trial.sh` | signed orders from the operator | restarts, a reboot, the log, new software | new software is tried next to the old one and goes back by itself | `test_remote_care`, `systemsim/openwrt-one/update_check.py` |
| `airwaves.py` | radio counters, who is in a call | a better channel at quiet times; more turns in the air for calls; Wi-Fi name and password | a channel that is no better is left again; unconfirmed settings are undone after 3 minutes | `test_airwaves`, `systemsim/openwrt-one/wifi_check.py` |
| `people.py` | known phones on the Wi-Fi | nobody home: cameras count as live video, new devices are reported | stays on the router | `test_people` |
| `guard.py` | two public lists of criminal networks | a firewall table of our own; which device tried | the lists are checked; they can never block the home or more than a sliver of the internet; off by default | `test_guard` |
| `usp.py`, `uspsvc.py` | the running engine | a TR-181 object offered to the gateway's USP agent | no agent → nothing happens | `test_usp`, `systemsim/usp/check.py` |
| `netlink.py` | kernel sockets | queue and Wi-Fi counters, route changes, without starting a program | falls back to `tc` and `iw` | `test_netlink` |
| `apiauth.py`, `srp.py`, `httpd.py` | requests | who may call what (see [SECURITY.md](SECURITY.md)) | refuse | `test_security`, `test_web_auth`, `test_httpd` |
| `controller/impact.py` | telemetry of homes with and without a change | did it help, by how much, how sure | says "cannot tell" with too few like homes | `test_impact`, `test_operator_tools` |

## IntentQoS 2.0 modules

Each has unit tests in `tests/test_innovations.py` or `tests/test_innovations_fleet.py` (the kernel engine in
`tests/test_kernel_engine.py`, root only).

| Module | Inputs | Outputs | Failure handling |
|---|---|---|---|
| `experience.py` | flow windows with passive RTT, ECN, DSCP, retransmissions, frame bursts; queue delays; probe RTTs | per app session: QoO, latency percentiles and whether measured or estimated, call tier, video bitrate class; per device in-home RTT; path ΔQ | flows without timestamps get an estimate from queue + path, labelled "estimated" |
| `qoo.py`, `deltaq.py` | latency percentiles, loss, rate; delay samples | QoO 0–100 and the limiting measure; distributions, composition, G/S/V | missing measures are skipped, not guessed |
| `wifi.py` | per-device packet gaps, in-home RTT, `iw` station data, ARP | per device: Wi-Fi / line / far end / idle, with the reason; RFC 8325 QoS Map Set | fewer than 100 packets/s → "idle" (no verdict) |
| `identity.py` | DHCP hook lines (requested options, vendor class, MUD URL), leases, names | device type and its source | no hook → names and makers only; fingerprints only from an operator-supplied file |
| `cellular.py` | ModemManager signal (RSRP/RSRQ/SINR) | a rate ceiling for the shaper on a mobile link; fade alerts | off by default; command errors leave rates alone |
| `outcome.py` | experience snapshot, queue model, candidate policy settings | chosen headroom and bulk share; refusal of plans that hurt protected apps; optional safe tuning | off → classic policy; rate cuts are never refused |
| `offers.py`, `nlintent.py` | live apps, line load, leases; plain text | boost offers (accept/dismiss); a drafted lease for confirmation | a draft must pass the lease schema, budget and admission control |
| `camara.py` | CAMARA QoD v1 requests | sessions backed by leases, with CAMARA error codes | refusals map to CAMARA codes; sessions end with their lease |
| `privagg.py` | live apps' QoO | a QoO histogram as two additive secret shares | lost helper share drops the home from that batch only |
| `release.py` | signed instructions; model signatures | accept or a reason (stale, expired, another gateway, signature, kind) | anything not verified is refused and logged |
| `usp.py` | engine snapshot | TR-181 `Device.X_IntentQoS_` values and schema | absent values are null |
| `weaklabels.py` | Microsoft 365 endpoint list (opt-in fetch) or a local file | call labels for matching UDP flows | no list → no weak labels |
| `neighbours.py` (dual stack) | kernel neighbour table (one netlink `RTM_GETNEIGH` dump every 5 s, `ip neigh` as fallback), DHCP records, the LAN interface's IPv6 prefixes (`/proc/net/if_inet6`) | device key per address (an IPv6 address joins the IPv4 device with the same MAC when that MAC has exactly one IPv4 address); the LAN prefixes the flow table and capture must cover | no table → every address is its own device; a MAC with several IPv4 addresses (range extender) is never merged; a new delegated prefix restarts the capture with it, the Python capture is the fallback (`tests/test_dualstack.py`) |
