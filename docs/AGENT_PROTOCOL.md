# Router ↔ controller protocol

The router agent (`intentqos/agent.py`) is the only thing on the gateway that talks to the operator.
It is a separate process from the engine: if it fails, shaping is unaffected.

## Transport and identity

| Aspect | Implementation |
|---|---|
| Direction | Router → controller only (HTTPS). Works behind NAT/CGNAT; no open port on the router. |
| Server identity | TLS 1.2+; the agent trusts only the operator CA (`ca_file`). |
| Device identity | Zero-touch enrolment: serial + one-time **claim code** (on the router label / provisioned by the factory or through `POST /v1/nb/gateways`) → device id + 256-bit device secret, stored 0600. Optional mTLS client certificate (`client_cert`). |
| Request authentication | Every request carries `X-IQ-Device`, `X-IQ-Time`, `X-IQ-Nonce` and `X-IQ-Signature = HMAC-SHA256(secret, method ∥ path ∥ time ∥ nonce ∥ SHA-256(body))`. The controller rejects signatures older than 5 minutes and any repeated nonce. |
| Re-enrolment | If the controller no longer knows the device (database restored, router replaced), the agent re-enrols with its claim code automatically. |
| Payload authenticity | Config profiles and models are **signed with the operator's Ed25519 release key** (`intentqos/ed25519.py`, RFC 8032). The router verifies before applying, independently of TLS. |
| Proxies | The agent ignores proxy environment variables: a router connects directly. |

## Messages

| Endpoint | Purpose |
|---|---|
| `POST /v1/agent/enroll` | serial, claim code, hardware, versions → device id, secret, release public key, interval |
| `POST /v1/agent/sync` (every 15 s) | telemetry records (backlog first after an outage), results of executed commands, current config/model version and telemetry level → pending commands, interval, telemetry level from the subscriber's consent |
| `GET /v1/agent/wait?timeout=25` | long-poll: returns as soon as a command is queued (remote console, support actions) |
| `POST /v1/agent/result` | command results, sent immediately after executing |
| `GET /v1/agent/blob/<sha256>` | model download; checked against the signed hash and size |

Telemetry record (standard level): grade, p95 added delay down/up, mean and max added delay, jitter,
shaper loss, shaping rate vs achieved vs plan, deepest queue, Jain fairness, flows, active devices,
leases, class mix, estimator state, safety counters, capture backend and drops, CPU and memory, versions,
the events since the last record, the router's own health (`health`: `state` ok/warn/bad, what needs
`attention`, how many `repairs` it made since the start, the `last` one and, if a person is needed, the `advice` in
plain words), and (standard and above) the device list with activity. Diagnostic
level adds the top 20 flows; it lasts at most 60 minutes and needs the subscriber's approval in the app.
Basic level sends aggregates and events about the line and the router itself; events that name a device or a
person are not sent.

Commands: `apply_config` (signed), `install_model` (signed), `rollback_model` (back to the model used before, which
was signed when it came), `install_software` /
`rollback_software` (signed; the new version is tried next to the old one and goes back by itself if it does not
answer or does not shape), `restart` (one of six named services) and `reboot` (signed; refused while somebody is in a
call or a game, unless the operator insists), `logs` (only at the diagnostic level, which the household grants for an
hour at most; sent without device names, passwords, visited names and full addresses), `set_level`, `line_test` (download through the access line while sampling
delay), `snapshot`, `relay` (an allow-listed call to the local engine API, used by the remote console and the consumer
app).

The relay allow-list (agent side, so a compromised controller cannot do more): read state, history,
system, setup check, kernel state, model, modes, schedules, devices, usage, config, health, readiness, the reasons
behind slow moments, people, Wi-Fi and guard; write intents,
flow corrections, classifier mode, safe, rollback, automation, modes, schedules, device names and pauses, questions,
trial copies, the guard and the Wi-Fi's own choices. Wi-Fi names and passwords can only be changed at home.
Per-flow detail in relayed state is removed unless a diagnostic session is active, and whether anybody is home is
always removed.

## Mapping to TR-369 (USP) and TR-181

For operators that run a USP controller, the engine registers itself with the gateway's own USP agent as a service
(TR-369 1.3, UNIX domain socket; `intentqos/uspsvc.py`, `[usp] enabled = true`) and offers the vendor object
`Device.X_IntentQoS_AdaptiveQoS.` (`intentqos/usp.py`): rates, quality, health, boosts, and commands such as `Boost()`
and `Rollback()`. Tested against obuspa, the Broadband Forum's reference agent (`systemsim/usp/`); not certified, and
not run on an RDK-B gateway. How the functions of the protocol above correspond:

| IntentQoS | USP / TR-181 |
|---|---|
| enrolment with claim code | USP onboarding (`OnBoardRequest`), controller trust (`Device.LocalAgent.ControllerTrust.`) |
| sync telemetry | Bulk Data Collection (`Device.BulkData.Profile.{i}.`) of `Device.X_IntentQoS_AdaptiveQoS.Stats.` |
| events | `Notify` (Event, ValueChange) |
| `apply_config` | `Set` on `Device.X_IntentQoS_AdaptiveQoS.Config.` (allow-listed parameters, e.g. `DownstreamRate`, `FloorVoice`, `ClassifierMode`) |
| `install_model` | `Device.SoftwareModules.` / LCM deployment unit, or `Operate` `Device.X_IntentQoS_AdaptiveQoS.InstallModel()` |
| `line_test` | `Device.IP.Diagnostics.IPLayerCapacityMetrics()` (TR-471) or `UDPEchoDiagnostics()` |
| leases | `Device.X_IntentQoS_AdaptiveQoS.Intent.{i}.` (Add/Delete), mirroring `Device.QoS.Classification.{i}.` |
| `relay` reads | `Get` on the vendor object tree |

`X_IntentQoS_` stands for the vendor prefix (the operator's or vendor's OUI/domain) required by TR-106.
The HTTPS transport here plays the role of USP's WebSocket MTP: one outbound connection per router.
