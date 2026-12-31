# IntentQoS evaluation report

Generated 2026-12-31 06:15 from `results-2.1/runs/`. Testbed: Linux 6.18.71-iq, netem base delay, TCP cubic on hosts, ISP buffer 250 ms at nominal rate. **All network conditions are emulated** (network namespaces, `tbf` bottleneck); see `docs/KNOWN_LIMITATIONS.md`.

Each cell is the **median across seeds** with the interquartile range in brackets. The last column compares IntentQoS (ML) against every other arm: relative change of the median (under 1 % counts as the same) and the two-sided Mann-Whitney U p-value. What the numbers mean in plain words is in `docs/FINDINGS.md`. Arms: *No QoS* (the provider's box only), *SQM (CAKE)* (OpenWrt's usual smart queue at the same 90 % / 95 % of the plan, fixed), *cake-autorate* (the community's program that adapts CAKE to a changing line: the released version, unmodified, with the limits its guide asks for), *IntentQoS 2.0* (what we had published until 9 December 2026) and *IntentQoS (ML)*, this version.

## S1. A large ISO download (and a cloud backup) start during a video call

Runs per arm: IntentQoS (ML) 5, IntentQoS 2.0 5, SQM (CAKE) 5, cake-autorate 5, No QoS 5

| Metric | IntentQoS (ML) | IntentQoS 2.0 | SQM (CAKE) | cake-autorate | No QoS | IntentQoS vs others |
|---|---|---|---|---|---|---|
| Call audio delay p99, download (ms) | 10.0 [10.0–10.0] | 12.3 [11.0–12.3] | 10.2 [10.2–10.2] | 72.2 [72.1–72.5] | 259 [258–259] | better than IntentQoS 2.0 by 19%, p=0.007; better than SQM (CAKE) by 2%, p=0.007; better than cake-autorate by 86%, p=0.007; better than No QoS by 96%, p=0.007 |
| Call audio delay p99, upload (ms) | 10.0 [10.0–10.0] | 10.6 [10.6–10.6] | 11.0 [11.0–11.0] | 10.9 [10.9–11.0] | 258 [257–258] | better than IntentQoS 2.0 by 6%, p=0.007; better than SQM (CAKE) by 9%, p=0.007; better than cake-autorate by 8%, p=0.007; better than No QoS by 96%, p=0.007 |
| Call audio delay p99, first 6 s of the download (ms) | 10.0 [10.0–10.0] | 10.9 [10.9–12.0] | 10.2 [10.2–10.3] | 53.5 [43.8–53.6] | 182 [157–202] | better than IntentQoS 2.0 by 9%, p=0.020; better than SQM (CAKE) by 2%, p=0.139; better than cake-autorate by 81%, p=0.011; better than No QoS by 94%, p=0.011 |
| Call audio jitter (RFC 3550), download (ms) | 0.00 [0.00–0.00] | 0.04 [0.03–0.05] | 0.03 [0.03–0.03] | 0.36 [0.33–0.37] | 16.8 [16.4–19.4] | better than IntentQoS 2.0 by 99%, p=0.008; better than SQM (CAKE) by 98%, p=0.008; better than cake-autorate by 100%, p=0.008; better than No QoS by 100%, p=0.008 |
| Call quality (E-model MOS), download (MOS) | 4.36 [4.36–4.36] | 4.36 [4.36–4.36] | 4.36 [4.36–4.36] | 4.17 [4.15–4.18] | 1.19 [1.18–1.26] | the same as IntentQoS 2.0; the same as SQM (CAKE); better than cake-autorate by 5%, p=0.008; better than No QoS by 267%, p=0.008 |
| Video delay p99, download (ms) | 14.2 [14.2–14.3] | 12.6 [12.5–12.6] | 14.6 [14.4–14.7] | 72.8 [72.7–73.0] | 256 [255–258] | worse than IntentQoS 2.0 by 13%, p=0.151; better than SQM (CAKE) by 3%, p=0.095; better than cake-autorate by 80%, p=0.008; better than No QoS by 94%, p=0.008 |
| Video delay p99, upload (ms) | 25.8 [25.0–26.1] | 18.0 [17.4–18.0] | 27.0 [25.6–27.3] | 26.2 [25.1–26.3] | 257 [257–258] | worse than IntentQoS 2.0 by 43%, p=0.008; better than SQM (CAKE) by 4%, p=0.222; better than cake-autorate by 2%, p=0.548; better than No QoS by 90%, p=0.008 |
| Video packet loss, upload | 0.0% [0.0%–0.0%] | 0.0% [0.0%–0.0%] | 0.0% [0.0%–0.0%] | 0.0% [0.0%–0.0%] | 0.4% [0.4%–0.5%] | better than cake-autorate by 100%, p=0.072; better than No QoS by 100%, p=0.007 |
| ISO download goodput (Mbit/s) | 82.8 [82.7–82.9] | 83.0 [82.7–83.1] | 82.8 [82.6–82.9] | 92.4 [92.3–92.5] | 88.6 [88.4–89.0] | the same as IntentQoS 2.0; the same as SQM (CAKE); worse than cake-autorate by 10%, p=0.008; worse than No QoS by 6%, p=0.008 |
| ISO download seconds with no progress (< 10 kbit/s) (s) | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] |  |
| Cloud backup goodput (Mbit/s) | 14.6 [14.5–14.7] | 14.6 [14.6–14.7] | 14.5 [14.5–14.6] | 14.9 [14.8–15.0] | 15.0 [14.7–15.3] | the same as IntentQoS 2.0; the same as SQM (CAKE); worse than cake-autorate by 3%, p=0.016; worse than No QoS by 3%, p=0.056 |
| Web page load p95 (ms) | 107 [105–109] | 120 [110–121] | 115 [111–118] | 331 [254–336] | 1631 [1506–1792] | better than IntentQoS 2.0 by 11%, p=0.056; better than SQM (CAKE) by 7%, p=0.056; better than cake-autorate by 68%, p=0.008; better than No QoS by 93%, p=0.008 |

![s1_iso_during_call](fig_s1.png)

## S2. WAN capacity drops from 100 to 20 Mbit/s (upload 20 to 5)

Runs per arm: IntentQoS (ML) 5, IntentQoS 2.0 5, SQM (CAKE) 5, cake-autorate 5, No QoS 5

| Metric | IntentQoS (ML) | IntentQoS 2.0 | SQM (CAKE) | cake-autorate | No QoS | IntentQoS vs others |
|---|---|---|---|---|---|---|
| Call audio delay p99 after the drop, download (ms) | 35.2 [23.9–38.6] | 1259 [1259–1259] | 1258 [1257–1258] | 294 [222–323] | 1258 [1258–1258] | better than IntentQoS 2.0 by 97%, p=0.008; better than SQM (CAKE) by 97%, p=0.008; better than cake-autorate by 88%, p=0.008; better than No QoS by 97%, p=0.008 |
| Call audio delay p99, 10 s after the drop onward, download (ms) | 21.1 [19.6–21.3] | 1259 [1259–1259] | 1258 [1258–1259] | 20.9 [12.4–22.5] | 1258 [1255–1258] | better than IntentQoS 2.0 by 98%, p=0.008; better than SQM (CAKE) by 98%, p=0.008; worse than cake-autorate by 1%, p=0.841; better than No QoS by 98%, p=0.008 |
| Peak call delay in the 15 s after the drop (ms) | 69.6 [51.7–73.0] | 1260 [1259–1260] | 1160 [872–1259] | 298 [229–326] | 1260 [1259–1260] | better than IntentQoS 2.0 by 94%, p=0.008; better than SQM (CAKE) by 94%, p=0.008; better than cake-autorate by 77%, p=0.008; better than No QoS by 94%, p=0.008 |
| Time until call delay stays within 30 ms of baseline (s) | 0.33 [0.04–0.61] | 35.1 [34.3–35.8] | 34.3 [34.2–35.1] | 2.9 [2.7–2.9] | 34.3 [33.6–35.8] | better than IntentQoS 2.0 by 99%, p=0.008; better than SQM (CAKE) by 99%, p=0.151; better than cake-autorate by 88%, p=0.008; better than No QoS by 99%, p=0.008 |
| Call quality (MOS) after the drop (MOS) | 4.36 [4.35–4.36] | 1.21 [1.20–1.22] | 1.71 [1.12–1.88] | 4.04 [3.99–4.06] | 1.00 [1.00–1.02] | better than IntentQoS 2.0 by 259%, p=0.008; better than SQM (CAKE) by 155%, p=0.008; better than cake-autorate by 8%, p=0.008; better than No QoS by 335%, p=0.012 |
| Call audio delay p99 after the drop, upload (ms) | 111 [105–113] | 256 [246–277] | 1005 [1005–1007] | 107 [103–107] | 1003 [1003–1004] | better than IntentQoS 2.0 by 57%, p=0.008; better than SQM (CAKE) by 89%, p=0.008; worse than cake-autorate by 4%, p=0.841; better than No QoS by 89%, p=0.008 |
| Call audio delay p99, 10 s after the drop onward, upload (ms) | 19.4 [16.1–19.4] | 12.6 [12.5–12.9] | 1007 [1006–1008] | 106 [104–109] | 1004 [999–1004] | worse than IntentQoS 2.0 by 55%, p=0.151; better than SQM (CAKE) by 98%, p=0.008; better than cake-autorate by 82%, p=0.008; better than No QoS by 98%, p=0.008 |
| Bulk download goodput after the drop (Mbit/s) | 6.9 [6.8–7.2] | 14.0 [13.3–14.1] | 14.6 [13.4–14.7] | 7.2 [7.0–7.6] | 11.7 [10.5–12.0] | worse than IntentQoS 2.0 by 51%, p=0.008; worse than SQM (CAKE) by 53%, p=0.008; worse than cake-autorate by 4%, p=0.421; worse than No QoS by 41%, p=0.008 |
| Bulk download seconds with no progress after the drop (< 10 kbit/s) (s) | 0.00 [0.00–0.00] | 0.00 [0.00–1.0] | 1.0 [0.00–1.0] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | better than SQM (CAKE) by 100%, p=0.067 |
| TV rebuffering (s) | 0.00 [0.00–0.00] | 14.9 [14.1–16.7] | 18.0 [16.5–19.1] | 8.6 [8.2–10.0] | 3.3 [0.00–3.5] | better than IntentQoS 2.0 by 100%, p=0.007; better than SQM (CAKE) by 100%, p=0.007; better than cake-autorate by 100%, p=0.007; better than No QoS by 100%, p=0.072 |

![s2_wan_drop](fig_s2.png)

## S3. Three TVs stream while a console games and a game update downloads

Runs per arm: IntentQoS (ML) 5, IntentQoS 2.0 5, SQM (CAKE) 5, cake-autorate 5, No QoS 5

| Metric | IntentQoS (ML) | IntentQoS 2.0 | SQM (CAKE) | cake-autorate | No QoS | IntentQoS vs others |
|---|---|---|---|---|---|---|
| Game delay p99, download (ms) | 10.2 [10.0–10.7] | 10.1 [10.1–11.6] | 10.2 [10.2–10.2] | 30.2 [27.0–60.8] | 260 [260–260] | the same as IntentQoS 2.0; the same as SQM (CAKE); better than cake-autorate by 66%, p=0.012; better than No QoS by 96%, p=0.012 |
| Game delay p99, upload (ms) | 10.0 [10.0–10.0] | 10.0 [10.0–10.0] | 10.0 [10.0–10.0] | 10.0 [10.0–10.0] | 10.0 [10.0–10.0] | the same as IntentQoS 2.0; the same as SQM (CAKE); the same as cake-autorate; the same as No QoS |
| Game jitter, download (ms) | 0.00 [0.00–0.00] | 0.06 [0.05–0.06] | 0.06 [0.06–0.07] | 0.80 [0.67–0.83] | 3.5 [3.0–3.9] | better than IntentQoS 2.0 by 100%, p=0.008; better than SQM (CAKE) by 100%, p=0.008; better than cake-autorate by 100%, p=0.008; better than No QoS by 100%, p=0.008 |
| Mean TV video bitrate (Mbit/s) | 16.0 [16.0–16.0] | 16.0 [16.0–16.0] | 16.0 [16.0–16.0] | 16.0 [16.0–16.0] | 11.0 [11.0–11.4] | the same as IntentQoS 2.0; the same as SQM (CAKE); the same as cake-autorate; better than No QoS by 45%, p=0.007 |
| TV rebuffering, all three TVs (s) | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] |  |
| Fairness across TVs (Jain, bitrate) | 1.00 [1.00–1.00] | 1.00 [1.00–1.00] | 1.00 [1.00–1.00] | 1.00 [1.00–1.00] | 0.98 [0.98–0.99] | the same as IntentQoS 2.0; the same as SQM (CAKE); the same as cake-autorate; better than No QoS by 2%, p=0.007 |
| Game-update download goodput (Mbit/s) | 33.7 [32.9–33.8] | 32.6 [31.9–33.9] | 31.3 [31.2–33.5] | 42.7 [41.0–44.4] | 61.0 [60.1–61.7] | better than IntentQoS 2.0 by 3%, p=0.548; better than SQM (CAKE) by 8%, p=0.310; worse than cake-autorate by 21%, p=0.008; worse than No QoS by 45%, p=0.008 |
| Game-update seconds with no progress (< 10 kbit/s) (s) | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] |  |

![s3_tvs_and_gaming](fig_s3.png)

## S4. Two video calls share a 10/3 Mbit/s link; the user prioritises the work call

Runs per arm: IntentQoS (ML) 5, IntentQoS (ML) + intent 5

| Metric | IntentQoS (ML) | IntentQoS (ML) + intent | IntentQoS vs others |
|---|---|---|---|
| Work call (laptop) video delay p99, upload (ms) | 132 [131–134] | 69.6 [65.5–70.9] | better than IntentQoS (ML) by 47%, p=0.008 |
| Work call (laptop) audio delay p99, upload (ms) | 10.0 [10.0–10.0] | 24.3 [21.5–24.4] | worse than IntentQoS (ML) by 143%, p=0.007 |
| Work call (laptop) MOS, upload (MOS) | 4.36 [4.36–4.36] | 4.36 [4.36–4.36] | the same as IntentQoS (ML) |
| Work call (laptop) video loss, upload | 21.6% [19.9%–24.0%] | 0.0% [0.0%–0.0%] | better than IntentQoS (ML) by 100%, p=0.010 |
| Other call (phone) video delay p99, upload (ms) | 134 [131–135] | 296 [234–300] | worse than IntentQoS (ML) by 121%, p=0.008 |
| Other call (phone) MOS, upload (MOS) | 4.36 [4.36–4.36] | 4.36 [4.36–4.36] | the same as IntentQoS (ML) |
| Bulk download goodput (Mbit/s) | 4.5 [4.3–4.5] | 4.3 [4.2–4.4] | worse than IntentQoS (ML) by 3%, p=0.310 |
| Backup upload goodput (Mbit/s) | 0.21 [0.21–0.21] | 0.14 [0.14–0.14] | worse than IntentQoS (ML) by 32%, p=0.008 |
| Backup worst 1-second goodput (Mbit/s) | 0.19 [0.17–0.19] | 0.10 [0.10–0.10] | worse than IntentQoS (ML) by 44%, p=0.012 |
| Backup seconds with no progress (< 10 kbit/s) (s) | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] |  |

![s4_intent](fig_s4.png)

## S5. Fault injection: engine SIGKILL, restart, delay reflectors black-holed

Runs per arm: IntentQoS (ML) 5

| Metric | IntentQoS (ML) |
|---|---|
| Engine killed -> safe state installed (s) | 2.0 [2.0–2.0] |
| Call delay p99, engine running (ms) | 10.0 [10.0–10.0] |
| Call delay p99, engine dead (watchdog safe state) (ms) | 10.2 [10.2–10.2] |
| Call delay p99, after restart (ms) | 10.0 [10.0–10.0] |
| Call delay p99, delay reflectors black-holed (ms) | 10.0 [10.0–10.0] |
| Download seconds with no progress while the engine was dead (s) | 0.00 [0.00–0.00] |

![s5_faults](fig_s5.png)

## S6. The whole home at once: a call, a game, two TVs in 4K, browsing, 24 torrent connections, a backup

Runs per arm: IntentQoS (ML) 5, IntentQoS 2.0 5, SQM (CAKE) 5, cake-autorate 5, No QoS 5

| Metric | IntentQoS (ML) | IntentQoS 2.0 | SQM (CAKE) | cake-autorate | No QoS | IntentQoS vs others |
|---|---|---|---|---|---|---|
| Call audio delay p99, download (ms) | 11.7 [11.2–11.7] | 13.2 [12.7–13.8] | 10.5 [10.4–10.5] | 77.9 [77.7–80.0] | 258 [258–259] | better than IntentQoS 2.0 by 11%, p=0.032; worse than SQM (CAKE) by 12%, p=0.151; better than cake-autorate by 85%, p=0.008; better than No QoS by 95%, p=0.008 |
| Call audio delay p99, upload (ms) | 10.0 [10.0–10.0] | 10.6 [10.6–10.6] | 11.1 [11.1–11.1] | 11.1 [11.1–11.2] | 258 [258–258] | better than IntentQoS 2.0 by 6%, p=0.007; better than SQM (CAKE) by 10%, p=0.007; better than cake-autorate by 10%, p=0.007; better than No QoS by 96%, p=0.007 |
| Call video delay p99, upload (ms) | 23.5 [22.9–23.7] | 18.1 [17.8–18.1] | 37.4 [36.7–37.6] | 35.8 [34.5–35.9] | 258 [258–258] | worse than IntentQoS 2.0 by 30%, p=0.008; better than SQM (CAKE) by 37%, p=0.008; better than cake-autorate by 34%, p=0.008; better than No QoS by 91%, p=0.008 |
| Game delay p99, download (ms) | 11.4 [10.7–11.5] | 12.5 [12.2–12.6] | 10.4 [10.4–10.4] | 77.5 [77.2–79.6] | 258 [258–258] | better than IntentQoS 2.0 by 9%, p=0.222; worse than SQM (CAKE) by 10%, p=0.095; better than cake-autorate by 85%, p=0.008; better than No QoS by 96%, p=0.008 |
| Game delay p99, upload (ms) | 10.0 [10.0–10.0] | 10.8 [10.8–10.8] | 11.2 [11.1–11.2] | 11.2 [11.2–11.2] | 258 [258–258] | better than IntentQoS 2.0 by 8%, p=0.007; better than SQM (CAKE) by 10%, p=0.007; better than cake-autorate by 11%, p=0.007; better than No QoS by 96%, p=0.007 |
| Mean TV video bitrate (two TVs) (Mbit/s) | 21.8 [21.8–21.9] | 20.8 [20.7–20.8] | 20.1 [19.9–20.2] | 18.4 [18.3–19.0] | 14.0 [13.7–14.9] | better than IntentQoS 2.0 by 5%, p=0.008; better than SQM (CAKE) by 9%, p=0.008; better than cake-autorate by 19%, p=0.008; better than No QoS by 56%, p=0.008 |
| TV rebuffering, both TVs (s) | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 14.0 [13.7–21.0] | better than No QoS by 100%, p=0.025 |
| Web page load p50 (ms) | 86.3 [85.8–86.3] | 93.8 [90.5–95.6] | 103 [102–105] | 177 [157–217] | 1063 [1055–1142] | better than IntentQoS 2.0 by 8%, p=0.402; better than SQM (CAKE) by 17%, p=0.142; better than cake-autorate by 51%, p=0.012; better than No QoS by 92%, p=0.012 |
| Web page load p95 (ms) | 122 [121–142] | 144 [134–152] | 130 [130–134] | 364 [318–396] | 2333 [1774–3905] | better than IntentQoS 2.0 by 16%, p=0.310; better than SQM (CAKE) by 7%, p=0.690; better than cake-autorate by 67%, p=0.008; better than No QoS by 95%, p=0.008 |
| Torrent download goodput (Mbit/s) | 33.9 [32.7–34.3] | 39.9 [39.5–41.0] | 38.2 [38.0–38.5] | 55.6 [55.3–56.4] | 76.4 [76.2–77.8] | worse than IntentQoS 2.0 by 15%, p=0.008; worse than SQM (CAKE) by 11%, p=0.008; worse than cake-autorate by 39%, p=0.008; worse than No QoS by 56%, p=0.008 |
| Torrent upload goodput (Mbit/s) | 7.3 [7.2–7.3] | 7.2 [7.2–7.2] | 7.9 [7.9–7.9] | 8.5 [8.5–8.6] | 13.4 [12.7–13.5] | the same as IntentQoS 2.0; worse than SQM (CAKE) by 8%, p=0.008; worse than cake-autorate by 14%, p=0.008; worse than No QoS by 46%, p=0.008 |
| Cloud backup goodput (Mbit/s) | 7.2 [7.2–7.2] | 7.2 [7.2–7.2] | 6.4 [6.4–6.5] | 6.1 [6.1–6.1] | 1.9 [1.7–2.5] | the same as IntentQoS 2.0; better than SQM (CAKE) by 12%, p=0.008; better than cake-autorate by 19%, p=0.008; better than No QoS by 290%, p=0.008 |

![s6_everyone](fig_s6.png)

## S7. A cloud game (28 Mbit/s, 60 pictures a second) beside a call, a TV, browsing and 16 torrent connections

Runs per arm: IntentQoS (ML) 5, IntentQoS 2.0 5, SQM (CAKE) 5, cake-autorate 5, No QoS 5

| Metric | IntentQoS (ML) | IntentQoS 2.0 | SQM (CAKE) | cake-autorate | No QoS | IntentQoS vs others |
|---|---|---|---|---|---|---|
| Game pictures that came too late to be shown (%) | 0.00 [0.00–0.04] | 0.43 [0.41–0.45] | 29.7 [29.0–30.3] | 69.5 [66.5–71.8] | 97.1 [96.9–97.5] | better than IntentQoS 2.0 by 100%, p=0.011; better than SQM (CAKE) by 100%, p=0.011; better than cake-autorate by 100%, p=0.011; better than No QoS by 100%, p=0.011 |
| Game pictures with a lost packet (%) | 0.00 [0.00–0.00] | 0.43 [0.41–0.45] | 29.3 [28.7–30.2] | 0.00 [0.00–0.00] | 0.73 [0.66–0.82] | better than IntentQoS 2.0 by 100%, p=0.007; better than SQM (CAKE) by 100%, p=0.007; better than No QoS by 100%, p=0.007 |
| Game picture delay p99 (ms) | 23.2 [22.9–23.3] | 18.8 [18.8–18.8] | 125 [124–132] | 77.3 [76.7–77.8] | 260 [260–260] | worse than IntentQoS 2.0 by 23%, p=0.008; better than SQM (CAKE) by 82%, p=0.008; better than cake-autorate by 70%, p=0.008; better than No QoS by 91%, p=0.008 |
| Game controls delay p99, upload (ms) | 10.1 [10.0–10.1] | 10.6 [10.6–10.6] | 10.5 [10.5–10.5] | 10.5 [10.5–10.5] | 10.0 [10.0–10.0] | better than IntentQoS 2.0 by 5%, p=0.012; better than SQM (CAKE) by 4%, p=0.012; better than cake-autorate by 4%, p=0.012; the same as No QoS |
| Call audio delay p99, download (ms) | 14.7 [14.7–15.1] | 13.2 [13.0–13.7] | 12.2 [12.2–12.3] | 75.5 [74.6–75.9] | 260 [260–260] | worse than IntentQoS 2.0 by 12%, p=0.008; worse than SQM (CAKE) by 20%, p=0.008; better than cake-autorate by 80%, p=0.008; better than No QoS by 94%, p=0.008 |
| Call video delay p99, download (ms) | 20.6 [20.5–20.7] | 15.8 [15.8–16.1] | 19.0 [18.9–19.5] | 77.6 [76.1–77.7] | 260 [260–260] | worse than IntentQoS 2.0 by 31%, p=0.008; worse than SQM (CAKE) by 8%, p=0.008; better than cake-autorate by 73%, p=0.008; better than No QoS by 92%, p=0.008 |
| TV video bitrate (Mbit/s) | 22.7 [22.4–22.7] | 19.2 [19.2–19.3] | 19.8 [19.8–20.6] | 22.6 [22.6–22.9] | 16.3 [15.7–16.6] | better than IntentQoS 2.0 by 18%, p=0.012; better than SQM (CAKE) by 15%, p=0.021; the same as cake-autorate; better than No QoS by 39%, p=0.012 |
| TV rebuffering (s) | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] |  |
| Web page load p95 (ms) | 126 [125–130] | 180 [162–184] | 146 [142–154] | 321 [296–358] | 2555 [2171–2717] | better than IntentQoS 2.0 by 30%, p=0.008; better than SQM (CAKE) by 14%, p=0.016; better than cake-autorate by 61%, p=0.008; better than No QoS by 95%, p=0.008 |
| Torrent download goodput (Mbit/s) | 33.3 [33.1–33.6] | 38.1 [37.9–38.3] | 39.6 [39.1–39.7] | 60.2 [60.1–60.8] | 76.0 [74.5–76.9] | worse than IntentQoS 2.0 by 13%, p=0.008; worse than SQM (CAKE) by 16%, p=0.008; worse than cake-autorate by 45%, p=0.008; worse than No QoS by 56%, p=0.008 |

![s7_cloudgame](fig_s7.png)

## S8. The line falls from 100 to 20 Mbit/s (upload 20 to 5) for a while and then carries its full speed again

Runs per arm: IntentQoS (ML) 5, IntentQoS 2.0 5, SQM (CAKE) 5, cake-autorate 5, No QoS 5

| Metric | IntentQoS (ML) | IntentQoS 2.0 | SQM (CAKE) | cake-autorate | No QoS | IntentQoS vs others |
|---|---|---|---|---|---|---|
| Call audio delay p99 while the line is slow, download (ms) | 21.7 [16.5–23.1] | 1259 [1259–1259] | 1259 [1256–1259] | 18.0 [14.8–23.3] | 1259 [1258–1259] | better than IntentQoS 2.0 by 98%, p=0.008; better than SQM (CAKE) by 98%, p=0.008; worse than cake-autorate by 20%, p=0.841; better than No QoS by 98%, p=0.008 |
| Call audio delay p99 while the line is slow, upload (ms) | 24.0 [20.7–25.0] | 13.0 [12.6–35.0] | 1008 [1007–1008] | 104 [104–105] | 999 [986–999] | worse than IntentQoS 2.0 by 85%, p=0.690; better than SQM (CAKE) by 98%, p=0.008; better than cake-autorate by 77%, p=0.008; better than No QoS by 98%, p=0.008 |
| Call audio delay p99 after the line came back, download (ms) | 10.0 [10.0–10.0] | 15.8 [12.0–23.1] | 97.0 [95.2–136] | 75.9 [75.6–76.9] | 257 [256–259] | better than IntentQoS 2.0 by 37%, p=0.007; better than SQM (CAKE) by 90%, p=0.007; better than cake-autorate by 87%, p=0.007; better than No QoS by 96%, p=0.007 |
| Call audio delay p99 after the line came back, upload (ms) | 10.0 [10.0–10.0] | 11.9 [11.6–12.2] | 129 [26.2–157] | 11.1 [11.1–11.2] | 255 [255–256] | better than IntentQoS 2.0 by 16%, p=0.007; better than SQM (CAKE) by 92%, p=0.007; better than cake-autorate by 10%, p=0.007; better than No QoS by 96%, p=0.007 |
| Time until the download is back at 70 % of its speed (s) | 6.9 [5.9–8.1] | 9.5 [4.4–21.9] | 0.16 [0.07–0.20] | 8.0 [7.9–8.1] | 0.15 [0.07–0.19] | better than IntentQoS 2.0 by 27%, p=0.841; worse than SQM (CAKE) by 4383%, p=0.008; better than cake-autorate by 13%, p=1.000; worse than No QoS by 4383%, p=0.008 |
| Time until the backup is back at 70 % of its speed (s) | 7.2 [5.8–7.4] | 19.3 [13.2–25.4] | 0.14 [0.05–0.17] | 2.3 [2.2–2.6] | 0.12 [0.03–0.16] | better than IntentQoS 2.0 by 63%, p=0.008; worse than SQM (CAKE) by 5201%, p=0.008; worse than cake-autorate by 217%, p=0.008; worse than No QoS by 5935%, p=0.008 |
| Download goodput in the 30 s after (Mbit/s) | 52.6 [49.3–54.7] | 41.7 [30.9–50.7] | 58.0 [57.6–58.9] | 59.3 [59.2–59.3] | 64.4 [63.6–71.9] | better than IntentQoS 2.0 by 26%, p=0.151; worse than SQM (CAKE) by 9%, p=0.008; worse than cake-autorate by 11%, p=0.008; worse than No QoS by 18%, p=0.008 |
| TV video bitrate, whole run (Mbit/s) | 12.8 [12.2–12.9] | 14.9 [14.3–15.2] | 15.4 [15.4–15.6] | 14.0 [12.1–14.1] | 13.4 [12.9–14.0] | worse than IntentQoS 2.0 by 14%, p=0.016; worse than SQM (CAKE) by 17%, p=0.008; worse than cake-autorate by 9%, p=0.421; worse than No QoS by 4%, p=0.421 |
| TV rebuffering (s) | 0.00 [0.00–0.00] | 11.5 [8.3–14.4] | 13.7 [12.3–15.7] | 9.1 [8.0–9.4] | 10.3 [4.0–13.6] | better than IntentQoS 2.0 by 100%, p=0.007; better than SQM (CAKE) by 100%, p=0.007; better than cake-autorate by 100%, p=0.007; better than No QoS by 100%, p=0.007 |

![s8_line_back](fig_s8.png)

## S9. A quiet evening: a call, a game, one film in Full HD, and nobody downloads anything

Runs per arm: IntentQoS (ML) 5, IntentQoS 2.0 5, SQM (CAKE) 5, cake-autorate 5, No QoS 5

| Metric | IntentQoS (ML) | IntentQoS 2.0 | SQM (CAKE) | cake-autorate | No QoS | IntentQoS vs others |
|---|---|---|---|---|---|---|
| Call audio delay p99, download (ms) | 10.0 [10.0–10.0] | 10.5 [10.3–11.2] | 10.1 [10.1–11.1] | 10.1 [10.1–10.7] | 44.6 [43.7–45.4] | better than IntentQoS 2.0 by 5%, p=0.010; better than SQM (CAKE) by 1%, p=0.010; better than cake-autorate by 1%, p=0.010; better than No QoS by 78%, p=0.010 |
| Call audio delay, the worst packet, download (ms) | 10.0 [10.0–10.0] | 27.8 [13.7–29.1] | 14.7 [14.6–14.8] | 14.8 [14.7–14.9] | 57.6 [56.7–58.1] | better than IntentQoS 2.0 by 64%, p=0.012; better than SQM (CAKE) by 32%, p=0.012; better than cake-autorate by 33%, p=0.012; better than No QoS by 83%, p=0.012 |
| Game delay p99, download (ms) | 10.0 [10.0–10.0] | 10.6 [10.3–10.6] | 11.4 [11.2–12.4] | 11.2 [11.2–11.5] | 41.0 [40.2–42.8] | better than IntentQoS 2.0 by 5%, p=0.012; better than SQM (CAKE) by 12%, p=0.012; better than cake-autorate by 11%, p=0.012; better than No QoS by 76%, p=0.012 |
| Game jitter, download (ms) | 0.00 [0.00–0.00] | 0.01 [0.01–0.08] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.05 [0.02–0.07] | better than IntentQoS 2.0 by 98%, p=0.008; better than SQM (CAKE) by 80%, p=0.008; better than cake-autorate by 78%, p=0.008; better than No QoS by 100%, p=0.008 |
| TV video bitrate (Mbit/s) | 6.0 [6.0–6.0] | 6.0 [6.0–6.0] | 6.0 [6.0–6.0] | 6.0 [6.0–6.0] | 6.0 [6.0–6.0] | the same as IntentQoS 2.0; the same as SQM (CAKE); the same as cake-autorate; the same as No QoS |
| TV rebuffering (s) | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] |  |

![s9_quiet_evening](fig_s9.png)

## S10. The same quiet evening while the line carries only 40 of its 100 Mbit/s (upload 8 of 20)

Runs per arm: IntentQoS (ML) 5, IntentQoS 2.0 5, SQM (CAKE) 5, cake-autorate 5, No QoS 5

| Metric | IntentQoS (ML) | IntentQoS 2.0 | SQM (CAKE) | cake-autorate | No QoS | IntentQoS vs others |
|---|---|---|---|---|---|---|
| Call audio delay p99 from the moment the line slows, download (ms) | 12.1 [10.5–17.2] | 25.1 [24.8–25.3] | 125 [124–126] | 126 [125–127] | 142 [133–142] | better than IntentQoS 2.0 by 52%, p=0.008; better than SQM (CAKE) by 90%, p=0.008; better than cake-autorate by 90%, p=0.008; better than No QoS by 91%, p=0.008 |
| Call audio delay p99, 15 s after that onward, download (ms) | 10.0 [10.0–10.0] | 23.1 [22.9–23.7] | 127 [127–130] | 128 [128–129] | 141 [135–143] | better than IntentQoS 2.0 by 57%, p=0.010; better than SQM (CAKE) by 92%, p=0.010; better than cake-autorate by 92%, p=0.010; better than No QoS by 93%, p=0.010 |
| Call quality (E-model MOS), download (MOS) | 4.36 [4.36–4.36] | 4.36 [4.36–4.36] | 3.86 [3.84–3.87] | 3.85 [3.83–3.87] | 3.57 [3.56–3.57] | the same as IntentQoS 2.0; better than SQM (CAKE) by 13%, p=0.008; better than cake-autorate by 13%, p=0.008; better than No QoS by 22%, p=0.008 |
| Game delay p99 from the moment the line slows, download (ms) | 11.4 [10.8–17.3] | 25.0 [24.9–25.1] | 126 [126–127] | 127 [125–127] | 140 [135–142] | better than IntentQoS 2.0 by 54%, p=0.008; better than SQM (CAKE) by 91%, p=0.008; better than cake-autorate by 91%, p=0.008; better than No QoS by 92%, p=0.008 |
| Game delay p99, 15 s after that onward, download (ms) | 10.0 [10.0–10.0] | 23.0 [22.8–23.6] | 129 [128–129] | 129 [128–129] | 140 [137–141] | better than IntentQoS 2.0 by 57%, p=0.011; better than SQM (CAKE) by 92%, p=0.011; better than cake-autorate by 92%, p=0.011; better than No QoS by 93%, p=0.011 |
| TV video bitrate (Mbit/s) | 6.0 [6.0–6.0] | 6.0 [6.0–6.0] | 6.0 [6.0–6.0] | 6.0 [6.0–6.0] | 6.0 [6.0–6.0] | the same as IntentQoS 2.0; the same as SQM (CAKE); the same as cake-autorate; the same as No QoS |
| TV rebuffering (s) | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] |  |

![s10_slow_evening](fig_s10.png)

## S11. An unsteady line (a Wi-Fi that others share, a mobile network): 15 to 60 Mbit/s, never the same for long

Runs per arm: IntentQoS (ML) 5, IntentQoS 2.0 5, SQM (CAKE) 5, cake-autorate 5, No QoS 5

| Metric | IntentQoS (ML) | IntentQoS 2.0 | SQM (CAKE) | cake-autorate | No QoS | IntentQoS vs others |
|---|---|---|---|---|---|---|
| Call audio delay, median, download (ms) | 10.0 [10.0–10.0] | 10.7 [10.7–10.7] | 558 [524–624] | 10.3 [10.3–10.4] | 509 [509–527] | better than IntentQoS 2.0 by 6%, p=0.012; better than SQM (CAKE) by 98%, p=0.012; better than cake-autorate by 3%, p=0.012; better than No QoS by 98%, p=0.012 |
| Call audio delay p99, download (ms) | 93.7 [89.0–122] | 93.6 [76.8–99.2] | 1487 [1313–1653] | 83.4 [68.9–113] | 1414 [1162–1671] | the same as IntentQoS 2.0; better than SQM (CAKE) by 94%, p=0.008; worse than cake-autorate by 12%, p=0.548; better than No QoS by 93%, p=0.008 |
| Call audio delay p99, upload (ms) | 124 [114–145] | 79.0 [77.4–92.6] | 921 [832–951] | 255 [248–280] | 758 [746–925] | worse than IntentQoS 2.0 by 57%, p=0.095; better than SQM (CAKE) by 87%, p=0.008; better than cake-autorate by 51%, p=0.008; better than No QoS by 84%, p=0.008 |
| Call quality (E-model MOS), download (MOS) | 4.15 [4.11–4.17] | 4.23 [4.18–4.23] | 1.04 [1.03–1.05] | 4.24 [4.12–4.27] | 1.02 [1.00–1.02] | worse than IntentQoS 2.0 by 2%, p=0.056; better than SQM (CAKE) by 297%, p=0.008; worse than cake-autorate by 2%, p=0.421; better than No QoS by 307%, p=0.008 |
| Part of the line that the download got, nobody talks (%) | 66.5 [62.5–69.5] | 38.9 [35.9–39.8] | 93.7 [93.3–93.7] | 71.9 [59.8–73.7] | 93.4 [93.1–93.4] | better than IntentQoS 2.0 by 71%, p=0.008; worse than SQM (CAKE) by 29%, p=0.008; worse than cake-autorate by 8%, p=0.690; worse than No QoS by 29%, p=0.008 |
| Part of the line that the download got beside the call (%) | 54.1 [50.3–56.2] | 24.0 [18.1–26.2] | 88.4 [88.4–88.6] | 55.5 [48.7–61.1] | 88.4 [88.2–88.4] | better than IntentQoS 2.0 by 126%, p=0.008; worse than SQM (CAKE) by 39%, p=0.008; worse than cake-autorate by 2%, p=0.841; worse than No QoS by 39%, p=0.008 |
| Part of the line that the backup got, nobody talks (%) | 62.3 [59.5–65.9] | 28.7 [27.5–30.0] | 68.7 [66.3–69.5] | 63.5 [61.4–65.4] | 80.5 [71.2–81.1] | better than IntentQoS 2.0 by 117%, p=0.008; worse than SQM (CAKE) by 9%, p=0.056; worse than cake-autorate by 2%, p=0.841; worse than No QoS by 23%, p=0.008 |
| Part of the line that the backup got beside the call (%) | 41.7 [40.6–44.0] | 4.6 [3.3–11.6] | 66.7 [66.4–67.3] | 63.0 [58.8–65.4] | 73.5 [69.8–76.3] | better than IntentQoS 2.0 by 806%, p=0.008; worse than SQM (CAKE) by 37%, p=0.008; worse than cake-autorate by 34%, p=0.008; worse than No QoS by 43%, p=0.008 |
| Longest time with less than a quarter of the line, download (s) | 0.00 [0.00–3.0] | 11.0 [9.0–16.0] | 1.0 [1.0–1.0] | 2.0 [1.0–2.0] | 1.0 [1.0–1.0] | better than IntentQoS 2.0 by 100%, p=0.015; better than SQM (CAKE) by 100%, p=0.651; better than cake-autorate by 100%, p=0.594; better than No QoS by 100%, p=0.911 |
| Longest time with less than a quarter of the line, backup (s) | 5.0 [5.0–8.0] | 54.0 [40.0–55.0] | 2.0 [1.0–2.0] | 1.0 [1.0–2.0] | 1.0 [0.00–1.0] | better than IntentQoS 2.0 by 91%, p=0.012; worse than SQM (CAKE) by 150%, p=0.011; worse than cake-autorate by 400%, p=0.011; worse than No QoS by 400%, p=0.011 |
| Picture of the call, delay p95, upload (ms) | 59.3 [50.8–84.0] | 80.9 [66.3–87.0] | 592 [506–650] | 169 [166–175] | 636 [630–685] | better than IntentQoS 2.0 by 27%, p=0.690; better than SQM (CAKE) by 90%, p=0.008; better than cake-autorate by 65%, p=0.008; better than No QoS by 91%, p=0.008 |
| Picture of the call, packets lost, upload | 0.0% [0.0%–0.0%] | 0.3% [0.1%–0.6%] | 0.9% [0.9%–1.7%] | 0.1% [0.1%–1.3%] | 0.4% [0.2%–1.1%] | better than IntentQoS 2.0 by 100%, p=0.045; better than SQM (CAKE) by 100%, p=0.010; better than cake-autorate by 100%, p=0.010; better than No QoS by 100%, p=0.010 |
| Web page load p50 (ms) | 136 [130–147] | 281 [278–297] | 2139 [2045–2172] | 249 [243–252] | 1740 [1590–1802] | better than IntentQoS 2.0 by 52%, p=0.008; better than SQM (CAKE) by 94%, p=0.008; better than cake-autorate by 45%, p=0.008; better than No QoS by 92%, p=0.008 |
| Web page load p95 (ms) | 384 [351–391] | 803 [662–860] | 6029 [4357–7135] | 693 [609–707] | 3945 [3522–4028] | better than IntentQoS 2.0 by 52%, p=0.032; better than SQM (CAKE) by 94%, p=0.008; better than cake-autorate by 45%, p=0.032; better than No QoS by 90%, p=0.008 |

![s11_unsteady_line](fig_s11.png)

