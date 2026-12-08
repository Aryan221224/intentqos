# IntentQoS Round 2 video: final shot list (bench edition)

Based on the bench shot list of 5 Dec 2026 (real hardware: Banana Pi OpenWrt One, Android phone as the 4G backup,
Laptop A on Ubuntu 24.04), with four additions so that every item the Case Study 3 brief asks judges to check is on
screen. The cut itself is data in [`edl.json`](edl.json); [`assemble.py`](assemble.py) builds the MP4 from your clips.
This file replaces `docs/ROUND2_VIDEO_PLAN.md`, which was written before the router arrived.

## What changed from the 5 Dec shot list, and why

| Change | Why (the brief or the organisers) |
|---|---|
| **Settings for the main take: `tests = call, game, everyone`** (was `call, game`) | The brief's third scenario is the whole household (three TVs and a game). "Everyone" is the closest real test; it is labelled "Brief scenario 3" on screen. |
| **The cable pull is labelled "Brief scenario 2: the WAN capacity drops"**, and its line says the shaper recalculates for the new line | The brief's second scenario is the WAN capacity falling while the controller recalculates shaping. Main line → 4G is exactly that, on real hardware. |
| **New 8 s card: the ML classifier vs our deterministic rules** (labelled "emulated lab") | The brief: "Where AI is used, compare it with a deterministic baseline and show that the model improves a measurable outcome." Off/on compares with no QoS, not with rules. |
| **New 4 s clip C06b: the router console's Traffic page** (class + confidence per flow) | The brief: "Classifiers must expose confidence and allow correction of misclassification." |
| **One clause on safety** in the Linux segment ("a watchdog restores a safe state") | The brief: remediation bounded and reversible, failure returns to a known safe state. |
| **"Tata Elxsi's Migration Accelerator"** instead of "Tata Elxsi's own migration tool" | The tool's real name: an over-the-air OpenWrt-to-RDK-B migration presented at RDK Global Summit 2025. Still "can reach", never "runs on". |
| **Presenter in the bottom-right box for the whole video** (full frame at start and end is one setting away: `presenter.fullframe_segments` in `edl.json`) | The organisers' sample shows the solution full screen and the presenter in a box bottom-right. The box throughout matches it with no room for doubt. |
| Timings re-balanced to stay at **2:58** | |

## Timeline (2:58)

| Time | Segment | On screen | Brief item |
|---|---|---|---|
| 0:00–0:10 | The pain | C01_C03: call test, IntentQoS OFF, delay chart spiking | problem |
| 0:10–0:20 | Who we are | title card G0 + lower third G1 | |
| 0:20–0:35 | The bench | B1 pan + bench legend G2, B2 ports, B3 Phone B | real hardware, Linux |
| 0:35–0:52 | One double-click | C01_C03 start (8×) → C02 Router Setup ready | setup, reproducibility |
| 0:52–1:32 | The proof | C01_C03 call off/on, game, everyone (4×); C06 Experience; **C06b Traffic**; results table + card G3 | scenarios 1 and 3, latency, classification + confidence |
| 1:32–1:40 | **AI vs rules** | C04 report behind card **G6** (emulated lab, labelled) | AI vs deterministic baseline |
| 1:40–1:56 | Temporary intent | B4 boost on Phone A → C05 Active priorities | temporary intent API/UI |
| 1:56–2:22 | Main line dies | B5 pull → C01_C03 failover part with timer → B6 → back on the main line | scenario 2, adaptation |
| 2:22–2:33 | Linux underneath | C07 router shell → C09 engine overhead | Linux tc, CPU overhead, safe state |
| 2:33–2:46 | Operator view | C08 fleet view + card G4 | production path |
| 2:46–2:58 | Close | end card G5 | |

## Clips you film

Everything from the 5 Dec list stands (settings, OBS, camera, privacy rules, naming). Additions in **bold**.

| ID | What | Record | Used |
|---|---|---|---|
| C01_C03 | One unbroken OBS file: double-click `intentqos-start` → checklist green → the Test Kit's whole run (**call, game, everyone**, each off then on) → failover with the pull → results table | the whole run, about 8 min | about 70 s |
| C02 | Router Setup tab: "Ready: installed and paired" (router key row off screen) | 10 s | 5 s |
| C04 | The report, scrolled slowly top to bottom | 30 s | 8 s (behind the AI card) |
| C05 | Router console, Prioritise page, right after B4 | 20 s | 8 s |
| C06 | Router console, Experience page, during an "on" part | 30 s | 4 s |
| **C06b** | **Router console, Traffic page, during an "on" part: hover one flow's class and confidence, open its menu (do not change anything)** | **30 s** | **4 s** |
| C07 | Terminal: `ssh root@<router address>` (the address Router Setup shows: 192.168.1.1 on the college setup, unless it moved the router to 192.168.50.1; log in off camera), then `uname -a; cat /etc/openwrt_release; ps w \| grep intentqos; tc -s qdisc show dev eth0` | 30 s | 8 s |
| C08 | Operator Console fleet view, hover your home | 30 s | 13 s |
| C09 | Router console, System page: Engine overhead, during a test | 20 s | 3 s |
| B1–B6 | Bench pan, ports, Phone B, boost on Phone A, **cable pull (clap first)**, Phone B tethering | as in the 5 Dec list | 36 s in all |
| P_take1–3 | The presenter (below) | about 3 min each | one take |

## The presenter: how to record so the take lines up

1. Play `video/build/guide_for_presenter.mp4` on a laptop next to the camera: it is the cut with the script in large
   type, segment by segment.
2. Start the camera, **clap once at the moment you press play on the guide**, then read each line as it appears.
3. Name the file `P_take1.mp4` (and 2, 3). We set `presenter.offset` in `edl.json` to the clap's time in the take.

Script (fill the four numbers from the results table first; the same numbers go on screen):

| Time | Say |
|---|---|
| 0:00 | Every home knows this moment. Someone starts a backup, and your video call freezes. On our line, a call's worst delays reach **OFF** milliseconds. |
| 0:10 | I'm **[name]**, from Team Mistral Knights at Bennett University. This is IntentQoS: a home router that keeps what matters smooth, by itself. |
| 0:20 | This is our real bench. An OpenWrt One router, running Linux, sits between the college network and the home. An Android phone on its USB port is the backup internet. The laptop runs Ubuntu. |
| 0:35 | Setting it up takes one double-click. IntentQoS Start installs the engine on the router, pairs it, finds the phone's 4G and starts the tests. Nothing to type. |
| 0:52 | Now the proof, on our own line. Every test runs twice: IntentQoS off, then on. With a backup uploading flat out, a call's delay climbs to **OFF** milliseconds. Switched on, IntentQoS measures the line's real capacity, shapes just below it, and sorts every flow into a class without reading any payload, so the call never queues behind the upload: **ON** milliseconds, **DROP** percent lower. The game test, and the whole household at once, tell the same story. Every flow shows its class and the model's confidence, and one click corrects it. |
| 1:32 | Where we use a model, we test it against fixed rules. In our lab, TVs rebuffered three seconds instead of eighteen. |
| 1:40 | People think in moments, not packets. In the household app I boost my laptop for a work call. The router turns that into a timed priority, checks it is delivered, and ends it by itself. |
| 1:56 | Now the worst case: the main line dies. I pull the cable. In **T** seconds the router moves the whole home to the phone's 4G, and the shaper recalculates for the new line instead of letting a queue build. When the main line has answered for ten seconds, it comes back by itself. |
| 2:22 | Everything you saw runs on Linux: OpenWrt on the router, IntentQoS on Linux traffic control. If the engine ever crashes, a watchdog restores a safe state. |
| 2:33 | For an operator, every home reports its quality to one fleet view, and our OpenWrt package can reach RDK-B gateways through Tata Elxsi's Migration Accelerator. |
| 2:46 | IntentQoS. One click to set up, smooth when the line is full, online when the main line fails. Thank you. |

About 370 words: calm, around 125–155 words a minute per segment. If a real number contradicts a line (for example
no gain in the game test), we change the line, never the number.

## The line: college Wi-Fi through Laptop W

The bench's internet is the college Wi-Fi, not a home fibre line. Laptop W (any Ubuntu laptop with Wi-Fi and an
Ethernet port) joins the college Wi-Fi, logs in, and shares it over Ethernet into the router's 2.5G WAN port (cable A).
The router's WAN stays a plain Ethernet port, as the installer and the failover watcher expect; the cable pull is
cable A out of the router. On screen and in the script the line is "the college network" / "the main line", never
"fibre" or "home line".

Check the college network first (on Laptop W, joined to it): ping to 1.1.1.1 and 8.8.8.8 must answer (the capacity
estimator and the failover watcher both judge the line by ping answers; without them the watcher would switch to 4G and
stay there), DNS to 1.1.1.1 must answer (the Test Kit's probes), and a bufferbloat test should show the delay rising
under load (otherwise "off" and "on" will look alike). If ping is blocked, stop and tell us before filming.

## Before filming: the router-side fixes of 8 Dec

Install the kit **built from the current `main`** (it carries the four fixes in `docs/HANDOFF.md` §9), or at least:
after every take run `ip route` on the router and check that no route has `metric 3` (the stuck-on-4G bug), and check
`ip -6 addr` on Laptop A: if it has a global IPv6 address, use the new build (IPv6 now fails over too). Use **one**
settings file for every laptop and kit (the Windows and Linux kits of 5 Dec have different passwords).

## What you send, and what happens next

Put the files in `video/footage/` (or one shared folder): `C01_C03.mp4`, `C02.mp4`, `C04.mp4` … `C09.mp4`,
`C06b.mp4`, `B1.mp4` … `B6.mp4`, `P_take1.mp4` …, plus the report's `.html` and `.json`, the presenter's name, the
leader's first name and the filming date. Then:

1. We log the in-points (where each moment is in each file) into `edl.json` and the numbers into `numbers.json`.
2. `python3 video/assemble.py` → a review cut; you check it.
3. `python3 video/assemble.py --final` → `LeaderFirstName_TeamName_InstituteName.mp4`, refused if any placeholder,
   blank number or limit (50 MB, 3:00) is not met.
