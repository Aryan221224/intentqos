# IntentQoS evaluation report

Generated 2026-12-31 06:15 from `results-2.1-city/runs/`. **Field-calibrated profile `india_ftth_evening`** (Urban Indian home on fibre (FTTH/GPON), evening, devices on Wi-Fi): 100/100 Mbit/s plan, ISP buffer 50 ms, evening capacity dips, home Wi-Fi per device, line drop = failover to a 4G backup, servers bbr and clients cubic, no processor budget for the engine (this lab runs in virtual time). Linux 6.18.71-iq, accessemu (C, TUN). **All network conditions are emulated**; the profile's values and sources are in `testbed/profiles/` and `docs/FIELD_EMULATION.md`.

Each cell is the **median across seeds** with the interquartile range in brackets. The last column compares IntentQoS (ML) against every other arm: relative change of the median (under 1 % counts as the same) and the two-sided Mann-Whitney U p-value. What the numbers mean in plain words is in `docs/FINDINGS.md`. Arms: *No QoS* (the provider's box only), *SQM (CAKE)* (OpenWrt's usual smart queue at the same 90 % / 95 % of the plan, fixed), *cake-autorate* (the community's program that adapts CAKE to a changing line: the released version, unmodified, with the limits its guide asks for), *IntentQoS 2.0* (what we had published until 9 December 2026) and *IntentQoS (ML)*, this version.

## S1. A large ISO download (and a cloud backup) start during a video call

Runs per arm: IntentQoS (ML) 5, IntentQoS 2.0 5, SQM (CAKE) 5, cake-autorate 5, No QoS 5

| Metric | IntentQoS (ML) | IntentQoS 2.0 | SQM (CAKE) | cake-autorate | No QoS | IntentQoS vs others |
|---|---|---|---|---|---|---|
| Call audio delay p99, download (ms) | 16.1 [15.6–19.4] | 17.3 [16.2–20.6] | 19.5 [16.0–73.6] | 59.9 [45.0–62.1] | 66.1 [61.7–67.2] | better than IntentQoS 2.0 by 7%, p=0.841; better than SQM (CAKE) by 17%, p=0.548; better than cake-autorate by 73%, p=0.008; better than No QoS by 76%, p=0.008 |
| Call audio delay p99, upload (ms) | 12.2 [11.5–12.5] | 12.7 [12.2–12.9] | 12.3 [12.3–12.5] | 12.2 [11.8–12.8] | 40.4 [40.0–49.5] | better than IntentQoS 2.0 by 4%, p=0.222; the same as SQM (CAKE); the same as cake-autorate; better than No QoS by 70%, p=0.008 |
| Call audio delay p99, first 6 s of the download (ms) | 16.4 [16.0–17.4] | 23.4 [18.8–28.1] | 20.4 [20.2–101] | 20.0 [17.9–31.7] | 51.8 [48.3–81.9] | better than IntentQoS 2.0 by 30%, p=0.095; better than SQM (CAKE) by 20%, p=0.056; better than cake-autorate by 18%, p=0.095; better than No QoS by 68%, p=0.056 |
| Call audio jitter (RFC 3550), download (ms) | 1.2 [1.1–1.2] | 1.1 [1.0–1.1] | 1.2 [1.0–1.2] | 1.5 [1.3–1.6] | 1.9 [1.3–2.4] | worse than IntentQoS 2.0 by 7%, p=0.151; the same as SQM (CAKE); better than cake-autorate by 20%, p=0.151; better than No QoS by 37%, p=0.222 |
| Call quality (E-model MOS), download (MOS) | 4.35 [4.33–4.35] | 4.34 [4.33–4.36] | 4.33 [3.58–4.37] | 4.31 [4.27–4.32] | 4.00 [3.98–4.08] | the same as IntentQoS 2.0; the same as SQM (CAKE); the same as cake-autorate; better than No QoS by 9%, p=0.008 |
| Video delay p99, download (ms) | 19.1 [18.8–20.6] | 19.9 [19.9–22.4] | 20.2 [19.5–76.6] | 62.0 [49.4–62.7] | 65.7 [62.5–68.9] | better than IntentQoS 2.0 by 4%, p=0.841; better than SQM (CAKE) by 6%, p=0.421; better than cake-autorate by 69%, p=0.008; better than No QoS by 71%, p=0.008 |
| Video delay p99, upload (ms) | 15.2 [14.8–15.6] | 16.3 [16.0–16.7] | 16.1 [15.7–16.6] | 15.9 [15.7–16.8] | 42.3 [41.6–50.8] | better than IntentQoS 2.0 by 7%, p=0.008; better than SQM (CAKE) by 6%, p=0.151; better than cake-autorate by 4%, p=0.151; better than No QoS by 64%, p=0.008 |
| Video packet loss, upload | 0.0% [0.0%–0.1%] | 0.1% [0.1%–0.1%] | 0.1% [0.0%–0.1%] | 0.0% [0.0%–0.1%] | 0.0% [0.0%–0.1%] | better than IntentQoS 2.0 by 27%, p=0.095; better than SQM (CAKE) by 43%, p=0.346; worse than cake-autorate by 43%, p=0.528; the same as No QoS |
| ISO download goodput (Mbit/s) | 78.2 [77.9–78.2] | 80.9 [78.9–81.1] | 74.2 [55.8–74.2] | 85.9 [85.8–86.5] | 76.2 [74.8–86.8] | worse than IntentQoS 2.0 by 3%, p=0.222; better than SQM (CAKE) by 5%, p=0.056; worse than cake-autorate by 9%, p=0.016; better than No QoS by 3%, p=1.000 |
| ISO download seconds with no progress (< 10 kbit/s) (s) | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] |  |
| Cloud backup goodput (Mbit/s) | 85.2 [84.9–85.6] | 86.0 [85.2–86.1] | 85.3 [65.5–85.4] | 67.6 [63.9–70.4] | 60.1 [55.8–71.5] | the same as IntentQoS 2.0; the same as SQM (CAKE); better than cake-autorate by 26%, p=0.008; better than No QoS by 42%, p=0.008 |
| Web page load p95 (ms) | 61.5 [59.4–69.5] | 67.8 [57.3–71.1] | 85.3 [70.4–130] | 484 [102–515] | 718 [655–817] | better than IntentQoS 2.0 by 9%, p=0.841; better than SQM (CAKE) by 28%, p=0.095; better than cake-autorate by 87%, p=0.016; better than No QoS by 91%, p=0.008 |

![s1_iso_during_call](fig_s1.png)

## S2. The fibre line fails over to a 4G backup (100/100 to 20/8 Mbit/s, +15 ms, 300 ms modem buffer)

Runs per arm: IntentQoS (ML) 5, IntentQoS 2.0 5, SQM (CAKE) 5, cake-autorate 5, No QoS 5

| Metric | IntentQoS (ML) | IntentQoS 2.0 | SQM (CAKE) | cake-autorate | No QoS | IntentQoS vs others |
|---|---|---|---|---|---|---|
| Call audio delay p99 after the drop, download (ms) | 82.0 [80.9–91.2] | 154 [96.9–182] | 306 [279–316] | 163 [152–184] | 314 [271–318] | better than IntentQoS 2.0 by 47%, p=0.056; better than SQM (CAKE) by 73%, p=0.008; better than cake-autorate by 50%, p=0.032; better than No QoS by 74%, p=0.008 |
| Call audio delay p99, 10 s after the drop onward, download (ms) | 50.8 [50.7–70.4] | 72.4 [57.0–84.6] | 282 [280–307] | 131 [131–145] | 147 [139–164] | better than IntentQoS 2.0 by 30%, p=0.421; better than SQM (CAKE) by 82%, p=0.008; better than cake-autorate by 61%, p=0.008; better than No QoS by 66%, p=0.008 |
| Peak call delay in the 15 s after the drop (ms) | 115 [102–117] | 188 [169–243] | 220 [209–313] | 168 [165–193] | 324 [284–325] | better than IntentQoS 2.0 by 39%, p=0.032; better than SQM (CAKE) by 48%, p=0.016; better than cake-autorate by 32%, p=0.056; better than No QoS by 64%, p=0.008 |
| Time until call delay stays within 30 ms of baseline (s) | 2.4 [2.1–2.5] | 3.8 [3.8–5.4] | 35.1 [34.3–35.8] | 3.4 [2.7–10.2] | 35.1 [34.2–35.8] | better than IntentQoS 2.0 by 37%, p=0.095; better than SQM (CAKE) by 93%, p=0.008; better than cake-autorate by 28%, p=0.222; better than No QoS by 93%, p=0.008 |
| Call quality (MOS) after the drop (MOS) | 4.19 [4.18–4.21] | 4.10 [4.08–4.17] | 1.56 [1.23–1.67] | 3.36 [3.33–3.37] | 1.40 [1.37–1.56] | better than IntentQoS 2.0 by 2%, p=0.151; better than SQM (CAKE) by 168%, p=0.008; better than cake-autorate by 25%, p=0.008; better than No QoS by 200%, p=0.008 |
| Call audio delay p99 after the drop, upload (ms) | 157 [129–165] | 177 [176–231] | 151 [121–204] | 73.1 [55.6–186] | 184 [142–255] | better than IntentQoS 2.0 by 11%, p=0.222; worse than SQM (CAKE) by 4%, p=1.000; worse than cake-autorate by 115%, p=0.548; better than No QoS by 15%, p=0.548 |
| Call audio delay p99, 10 s after the drop onward, upload (ms) | 33.4 [33.2–34.4] | 33.2 [33.0–33.6] | 32.7 [32.5–33.6] | 36.9 [33.2–39.1] | 32.9 [32.5–33.0] | the same as IntentQoS 2.0; worse than SQM (CAKE) by 2%, p=0.421; better than cake-autorate by 10%, p=0.690; worse than No QoS by 1%, p=0.095 |
| Bulk download goodput after the drop (Mbit/s) | 6.7 [6.5–6.8] | 1.5 [1.4–1.6] | 13.3 [12.9–14.1] | 8.1 [8.0–8.4] | 12.7 [12.5–12.9] | better than IntentQoS 2.0 by 336%, p=0.008; worse than SQM (CAKE) by 50%, p=0.008; worse than cake-autorate by 17%, p=0.008; worse than No QoS by 47%, p=0.008 |
| Bulk download seconds with no progress after the drop (< 10 kbit/s) (s) | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] |  |
| TV rebuffering (s) | 0.00 [0.00–0.00] | 2.8 [2.5–3.0] | 13.3 [9.8–15.9] | 7.6 [4.5–8.6] | 6.0 [5.7–6.5] | better than IntentQoS 2.0 by 100%, p=0.045; better than SQM (CAKE) by 100%, p=0.010; better than cake-autorate by 100%, p=0.045; better than No QoS by 100%, p=0.010 |

![s2_wan_drop](fig_s2.png)

## S6. The whole home at once: a call, a game, two TVs in 4K, browsing, 24 torrent connections, a backup

Runs per arm: IntentQoS (ML) 5, IntentQoS 2.0 5, SQM (CAKE) 5, cake-autorate 5, No QoS 5

| Metric | IntentQoS (ML) | IntentQoS 2.0 | SQM (CAKE) | cake-autorate | No QoS | IntentQoS vs others |
|---|---|---|---|---|---|---|
| Call audio delay p99, download (ms) | 46.4 [28.2–47.1] | 29.8 [27.2–31.4] | 36.5 [31.6–51.1] | 64.0 [63.8–72.7] | 68.3 [64.1–84.4] | worse than IntentQoS 2.0 by 56%, p=0.310; worse than SQM (CAKE) by 27%, p=1.000; better than cake-autorate by 28%, p=0.008; better than No QoS by 32%, p=0.008 |
| Call audio delay p99, upload (ms) | 12.5 [12.2–12.7] | 12.3 [12.2–12.3] | 12.5 [12.4–12.5] | 12.5 [12.3–12.8] | 55.3 [55.1–55.6] | worse than IntentQoS 2.0 by 1%, p=0.690; the same as SQM (CAKE); the same as cake-autorate; better than No QoS by 77%, p=0.008 |
| Call video delay p99, upload (ms) | 15.2 [14.8–15.2] | 16.0 [15.5–16.0] | 16.0 [15.5–16.6] | 15.6 [15.4–15.9] | 58.3 [56.9–58.4] | better than IntentQoS 2.0 by 5%, p=0.095; better than SQM (CAKE) by 5%, p=0.095; better than cake-autorate by 3%, p=0.056; better than No QoS by 74%, p=0.008 |
| Game delay p99, download (ms) | 46.5 [28.7–47.6] | 29.9 [26.3–31.5] | 34.9 [31.5–51.7] | 63.5 [63.1–71.2] | 68.8 [62.8–83.0] | worse than IntentQoS 2.0 by 55%, p=0.421; worse than SQM (CAKE) by 33%, p=1.000; better than cake-autorate by 27%, p=0.008; better than No QoS by 32%, p=0.008 |
| Game delay p99, upload (ms) | 12.3 [12.1–12.5] | 12.3 [12.1–13.0] | 12.1 [12.1–12.4] | 12.2 [11.8–12.3] | 55.4 [55.2–55.6] | the same as IntentQoS 2.0; worse than SQM (CAKE) by 1%, p=1.000; the same as cake-autorate; better than No QoS by 78%, p=0.008 |
| Mean TV video bitrate (two TVs) (Mbit/s) | 15.8 [15.6–16.1] | 14.2 [13.7–15.0] | 14.9 [14.5–15.9] | 12.3 [10.9–13.7] | 11.0 [8.9–13.3] | better than IntentQoS 2.0 by 11%, p=0.095; better than SQM (CAKE) by 6%, p=0.548; better than cake-autorate by 29%, p=0.032; better than No QoS by 44%, p=0.032 |
| TV rebuffering, both TVs (s) | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 0.00 [0.00–0.00] | 4.3 [0.00–5.5] | 39.2 [27.5–40.6] | better than cake-autorate by 100%, p=0.072; better than No QoS by 100%, p=0.007 |
| Web page load p50 (ms) | 43.1 [39.7–48.5] | 95.2 [83.3–104] | 71.7 [65.2–74.8] | 175 [118–192] | 449 [427–470] | better than IntentQoS 2.0 by 55%, p=0.008; better than SQM (CAKE) by 40%, p=0.008; better than cake-autorate by 75%, p=0.008; better than No QoS by 90%, p=0.008 |
| Web page load p95 (ms) | 74.8 [71.9–79.7] | 202 [177–225] | 111 [111–176] | 426 [420–501] | 888 [811–926] | better than IntentQoS 2.0 by 63%, p=0.032; better than SQM (CAKE) by 33%, p=0.095; better than cake-autorate by 82%, p=0.008; better than No QoS by 92%, p=0.008 |
| Torrent download goodput (Mbit/s) | 39.7 [36.4–39.7] | 33.5 [31.3–36.3] | 38.6 [38.6–39.4] | 64.6 [54.4–65.9] | 77.6 [70.6–80.7] | better than IntentQoS 2.0 by 19%, p=0.151; better than SQM (CAKE) by 3%, p=1.000; worse than cake-autorate by 38%, p=0.008; worse than No QoS by 49%, p=0.008 |
| Torrent upload goodput (Mbit/s) | 43.2 [42.8–43.6] | 40.5 [40.5–42.0] | 42.8 [41.6–43.0] | 48.7 [46.4–51.6] | 79.5 [79.3–80.4] | better than IntentQoS 2.0 by 7%, p=0.151; the same as SQM (CAKE); worse than cake-autorate by 11%, p=0.151; worse than No QoS by 46%, p=0.008 |
| Cloud backup goodput (Mbit/s) | 41.0 [40.7–41.0] | 37.7 [37.4–38.6] | 37.6 [37.3–40.1] | 28.8 [23.6–29.5] | 10.3 [9.8–11.0] | better than IntentQoS 2.0 by 9%, p=0.016; better than SQM (CAKE) by 9%, p=0.222; better than cake-autorate by 42%, p=0.008; better than No QoS by 297%, p=0.008 |

![s6_everyone](fig_s6.png)

