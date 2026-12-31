# IntentQoS evaluation report

Generated 2026-12-31 06:15 from `results-2.1-ipv6/runs/`. Testbed: Linux 6.18.71-iq, netem base delay, TCP cubic on hosts, ISP buffer 250 ms at nominal rate. **All network conditions are emulated** (network namespaces, `tbf` bottleneck); see `docs/KNOWN_LIMITATIONS.md`. The household's traffic was IPv6.

Each cell is the **median across seeds** with the interquartile range in brackets. The last column compares IntentQoS (ML) against every other arm: relative change of the median (under 1 % counts as the same) and the two-sided Mann-Whitney U p-value. What the numbers mean in plain words is in `docs/FINDINGS.md`. Arms: *No QoS* (the provider's box only), *SQM (CAKE)* (OpenWrt's usual smart queue at the same 90 % / 95 % of the plan, fixed), *cake-autorate* (the community's program that adapts CAKE to a changing line: the released version, unmodified, with the limits its guide asks for), *IntentQoS 2.0* (what we had published until 9 December 2026) and *IntentQoS (ML)*, this version.

## S1. A large ISO download (and a cloud backup) start during a video call

Runs per arm: IntentQoS (ML) 5, SQM (CAKE) 5, cake-autorate 5, No QoS 5

| Metric | IntentQoS (ML) | SQM (CAKE) | cake-autorate | No QoS | IntentQoS vs others |
|---|---|---|---|---|---|
| Call audio delay p99, download (ms) | 10.0 [10.0–10.0] | 10.2 [10.2–10.2] | 72.6 [72.2–73.6] | 259 [258–259] | better than SQM (CAKE) by 2%, p=0.131; better than cake-autorate by 86%, p=0.010; better than No QoS by 96%, p=0.010 |
| Call audio delay p99, upload (ms) | 10.0 [10.0–10.0] | 10.8 [10.8–10.8] | 10.9 [10.9–10.9] | 258 [256–258] | better than SQM (CAKE) by 7%, p=0.007; better than cake-autorate by 8%, p=0.007; better than No QoS by 96%, p=0.007 |
| Call audio delay p99, first 6 s of the download (ms) | 10.0 [10.0–10.0] | 10.2 [10.2–10.4] | 29.5 [15.9–46.8] | 163 [152–231] | better than SQM (CAKE) by 2%, p=0.131; better than cake-autorate by 66%, p=0.010; better than No QoS by 94%, p=0.010 |
| Call audio jitter (RFC 3550), download (ms) | 0.00 [0.00–0.00] | 0.05 [0.05–0.05] | 0.34 [0.33–0.34] | 17.1 [16.5–19.9] | better than SQM (CAKE) by 99%, p=0.008; better than cake-autorate by 100%, p=0.008; better than No QoS by 100%, p=0.008 |
| Call quality (E-model MOS), download (MOS) | 4.36 [4.36–4.36] | 4.36 [4.36–4.36] | 4.16 [4.11–4.26] | 1.22 [1.16–1.23] | the same as SQM (CAKE); better than cake-autorate by 5%, p=0.008; better than No QoS by 256%, p=0.008 |
| Video delay p99, download (ms) | 14.6 [14.3–14.6] | 14.8 [14.6–14.8] | 73.1 [72.7–73.9] | 257 [256–257] | better than SQM (CAKE) by 1%, p=0.151; better than cake-autorate by 80%, p=0.008; better than No QoS by 94%, p=0.008 |
| Video delay p99, upload (ms) | 26.1 [25.1–26.5] | 27.6 [26.8–27.8] | 27.4 [25.6–27.4] | 256 [256–257] | better than SQM (CAKE) by 5%, p=0.032; better than cake-autorate by 4%, p=0.222; better than No QoS by 90%, p=0.008 |
| Video packet loss, upload | 0.0% [0.0%–0.0%] | 0.0% [0.0%–0.0%] | 0.0% [0.0%–0.0%] | 0.4% [0.4%–0.5%] | better than No QoS by 100%, p=0.007 |
| ISO download goodput (Mbit/s) | 81.5 [81.3–81.7] | 81.4 [81.3–81.6] | 91.0 [90.9–91.0] | 88.1 [86.6–88.4] | the same as SQM (CAKE); worse than cake-autorate by 10%, p=0.008; worse than No QoS by 7%, p=0.008 |
| ISO download seconds with no progress (< 10 kbit/s) (s) | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] |  |
| Cloud backup goodput (Mbit/s) | 13.8 [13.8–13.9] | 13.8 [13.7–13.9] | 14.0 [13.9–14.0] | 14.2 [13.9–14.2] | the same as SQM (CAKE); worse than cake-autorate by 1%, p=0.222; worse than No QoS by 3%, p=0.032 |
| Web page load p95 (ms) | 109 [109–109] | 117 [116–119] | 275 [260–285] | 1609 [1552–1659] | better than SQM (CAKE) by 7%, p=0.095; better than cake-autorate by 61%, p=0.008; better than No QoS by 93%, p=0.008 |

![s1_iso_during_call](fig_s1.png)

## S2. WAN capacity drops from 100 to 20 Mbit/s (upload 20 to 5)

Runs per arm: IntentQoS (ML) 5, SQM (CAKE) 5, cake-autorate 5, No QoS 5

| Metric | IntentQoS (ML) | SQM (CAKE) | cake-autorate | No QoS | IntentQoS vs others |
|---|---|---|---|---|---|
| Call audio delay p99 after the drop, download (ms) | 28.9 [27.1–31.1] | 1258 [1258–1258] | 208 [143–267] | 1258 [1258–1259] | better than SQM (CAKE) by 98%, p=0.008; better than cake-autorate by 86%, p=0.008; better than No QoS by 98%, p=0.008 |
| Call audio delay p99, 10 s after the drop onward, download (ms) | 19.2 [18.4–20.0] | 1259 [1258–1259] | 94.8 [13.9–100] | 1258 [1256–1258] | better than SQM (CAKE) by 98%, p=0.008; better than cake-autorate by 80%, p=0.690; better than No QoS by 98%, p=0.008 |
| Peak call delay in the 15 s after the drop (ms) | 75.0 [68.3–81.8] | 1202 [744–1259] | 217 [201–276] | 1259 [1259–1260] | better than SQM (CAKE) by 94%, p=0.008; better than cake-autorate by 65%, p=0.008; better than No QoS by 94%, p=0.008 |
| Time until call delay stays within 30 ms of baseline (s) | 0.33 [0.26–0.57] | 35.1 [34.3–35.8] | 2.8 [2.8–2.9] | 35.1 [34.3–35.8] | better than SQM (CAKE) by 99%, p=0.095; better than cake-autorate by 88%, p=0.008; better than No QoS by 99%, p=0.008 |
| Call quality (MOS) after the drop (MOS) | 4.35 [4.31–4.36] | 1.68 [1.14–2.10] | 4.01 [3.57–4.06] | 1.00 [1.00–1.00] | better than SQM (CAKE) by 159%, p=0.008; better than cake-autorate by 9%, p=0.008; better than No QoS by 335%, p=0.010 |
| Call audio delay p99 after the drop, upload (ms) | 81.5 [69.4–95.7] | 1007 [1007–1007] | 109 [107–145] | 998 [994–999] | better than SQM (CAKE) by 92%, p=0.008; better than cake-autorate by 25%, p=0.016; better than No QoS by 92%, p=0.008 |
| Call audio delay p99, 10 s after the drop onward, upload (ms) | 21.9 [16.8–24.8] | 1008 [1007–1008] | 105 [103–109] | 1000 [994–1000] | better than SQM (CAKE) by 98%, p=0.008; better than cake-autorate by 79%, p=0.008; better than No QoS by 98%, p=0.008 |
| Bulk download goodput after the drop (Mbit/s) | 6.7 [6.7–6.7] | 13.1 [12.9–14.3] | 7.5 [6.6–9.1] | 12.8 [11.9–13.4] | worse than SQM (CAKE) by 49%, p=0.008; worse than cake-autorate by 11%, p=0.421; worse than No QoS by 48%, p=0.008 |
| Bulk download seconds with no progress after the drop (< 10 kbit/s) (s) | 0.00 [0.00–0.00] | 2.0 [2.0–2.0] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | better than SQM (CAKE) by 100%, p=0.007 |
| TV rebuffering (s) | 0.00 [0.00–0.00] | 16.0 [16.0–18.1] | 10.1 [8.1–10.4] | 10.0 [6.4–12.2] | better than SQM (CAKE) by 100%, p=0.007; better than cake-autorate by 100%, p=0.007; better than No QoS by 100%, p=0.007 |

![s2_wan_drop](fig_s2.png)

## S6. The whole home at once: a call, a game, two TVs in 4K, browsing, 24 torrent connections, a backup

Runs per arm: IntentQoS (ML) 5, SQM (CAKE) 5, cake-autorate 5, No QoS 5

| Metric | IntentQoS (ML) | SQM (CAKE) | cake-autorate | No QoS | IntentQoS vs others |
|---|---|---|---|---|---|
| Call audio delay p99, download (ms) | 11.8 [11.5–12.1] | 10.4 [10.4–10.5] | 77.4 [76.2–79.3] | 258 [258–258] | worse than SQM (CAKE) by 14%, p=0.008; better than cake-autorate by 85%, p=0.008; better than No QoS by 95%, p=0.008 |
| Call audio delay p99, upload (ms) | 10.0 [10.0–10.0] | 11.1 [11.1–11.2] | 11.2 [11.1–11.2] | 258 [258–259] | better than SQM (CAKE) by 10%, p=0.007; better than cake-autorate by 11%, p=0.007; better than No QoS by 96%, p=0.007 |
| Call video delay p99, upload (ms) | 23.8 [23.5–23.9] | 38.6 [36.7–38.7] | 36.3 [35.5–36.9] | 259 [258–259] | better than SQM (CAKE) by 38%, p=0.008; better than cake-autorate by 34%, p=0.008; better than No QoS by 91%, p=0.008 |
| Game delay p99, download (ms) | 11.7 [11.3–11.9] | 10.4 [10.4–10.4] | 76.9 [75.8–78.6] | 258 [257–258] | worse than SQM (CAKE) by 12%, p=0.008; better than cake-autorate by 85%, p=0.008; better than No QoS by 95%, p=0.008 |
| Game delay p99, upload (ms) | 10.0 [10.0–10.0] | 11.2 [11.2–11.2] | 11.2 [11.2–11.2] | 258 [258–259] | better than SQM (CAKE) by 11%, p=0.007; better than cake-autorate by 11%, p=0.007; better than No QoS by 96%, p=0.007 |
| Mean TV video bitrate (two TVs) (Mbit/s) | 19.5 [18.9–19.5] | 19.7 [17.6–19.8] | 18.4 [18.0–18.6] | 13.4 [13.2–13.6] | the same as SQM (CAKE); better than cake-autorate by 6%, p=0.012; better than No QoS by 45%, p=0.012 |
| TV rebuffering, both TVs (s) | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 3.0 [0.00–4.0] | better than No QoS by 100%, p=0.072 |
| Web page load p50 (ms) | 87.2 [86.6–87.5] | 104 [104–106] | 198 [189–201] | 1084 [1071–1324] | better than SQM (CAKE) by 17%, p=0.095; better than cake-autorate by 56%, p=0.008; better than No QoS by 92%, p=0.008 |
| Web page load p95 (ms) | 108 [104–118] | 132 [127–134] | 388 [354–474] | 1989 [1892–2353] | better than SQM (CAKE) by 18%, p=0.008; better than cake-autorate by 72%, p=0.008; better than No QoS by 95%, p=0.008 |
| Torrent download goodput (Mbit/s) | 40.3 [39.2–40.9] | 38.3 [38.1–44.0] | 55.0 [54.4–55.9] | 69.1 [67.8–70.2] | better than SQM (CAKE) by 5%, p=0.841; worse than cake-autorate by 27%, p=0.008; worse than No QoS by 42%, p=0.008 |
| Torrent upload goodput (Mbit/s) | 6.9 [6.9–6.9] | 7.6 [7.6–7.6] | 8.1 [8.0–8.2] | 12.7 [12.3–12.7] | worse than SQM (CAKE) by 9%, p=0.008; worse than cake-autorate by 15%, p=0.008; worse than No QoS by 46%, p=0.008 |
| Cloud backup goodput (Mbit/s) | 6.8 [6.8–6.9] | 5.9 [5.9–6.0] | 5.6 [5.6–5.9] | 1.8 [1.8–2.2] | better than SQM (CAKE) by 15%, p=0.008; better than cake-autorate by 21%, p=0.008; better than No QoS by 274%, p=0.008 |

![s6_everyone](fig_s6.png)

