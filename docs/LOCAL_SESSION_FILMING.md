# Filming runbook for the local session (Laptop A)

Read `CLAUDE.md` first (the bench, the rules). This file is the video side. The human is filming the bench with a camera
phone and recording this screen with OBS; **you run the software side, watch everything, cue the human, and keep a
timestamped log** so the cloud session can cut the footage. Source documents: `video/SHOTLIST.md` (the shot list and the
presenter script), `video/edl.json` (the cut), `docs/DEVICES_AND_SOFTWARE.md`. Fetch them from
github.com/Aryan221224/intentqos (branch main).

## What the video must prove (organisers: TELIPORT Season 4, Case Study 3)
3-minute MP4 under 50 MB, showing the **solution working** and the **presenter**, **on Linux** (this laptop and the router's
OpenWrt; no Windows on screen). The story: a full line makes calls stutter; one double-click sets IntentQoS up on a real router;
the same tests IntentQoS off then on flatten the delay; "boost my work call" from the phone; the main line is cut (cable A
pulled) and the phone's 4G takes over by itself; Linux underneath; an operator's fleet view. Every number spoken must come from
the Test Kit report, so **accuracy of what you log matters more than speed**.

## What is on screen vs. what you may do
- **The one on-screen double-click is the human's.** The video claims "one double-click sets it all up", so for the filming take
  the human double-clicks `intentqos-start` in Files (or runs it) on camera. **You do not launch Start for the take.**
  You may run it for a **rehearsal** beforehand.
- **Nothing secret on screen, ever.** Keep this chat/session window, the settings file, router password, router key, PIN and Wi-Fi
  password **off the recorded screen** (the human should keep this session on a phone or another display). Never `cat` the
  settings file; show it only with the secrets masked. Tell the human if a secret was ever visible and at what time.
- Browser zoom 125 %, one browser (Brave), bookmarks bar hidden (Ctrl+Shift+B), no other tabs, Do Not Disturb on, dock auto-hide,
  plain wallpaper, cursor highlight. You may propose `gsettings` commands for notifications/dock (ask first).

## Preflight (read-only first, then ask before changing anything)
1. Everything in `CLAUDE.md` task 1-3: network, router health through the API, WARP off, Wi-Fi off, `ip route get 8.8.8.8` via
   `192.168.1.1 dev eno1`.
2. **Phone B on the router's USB-A port**, tethering on: `ssh root@192.168.1.1 'ip route; ifstatus iq4g | head'` must show the phone's
   default route with metric 20. The Start checklist "4G backup" row green.
3. **The 8 Dec router fixes applied** and the reflector list set (`CLAUDE.md` task 4). **No stale route**:
   `ssh root@192.168.1.1 "ip route | grep 'metric 3'"` must print nothing.
4. **Settings for the take** (ask first, then edit with `sed`, never print the file): `tests = call, game, everyone`,
   `test_seconds = 30`, `failover = pull`, `plan_down = 8`, `plan_up = 40`; probes start as
   `INTENTQOS_TEST_ENDPOINTS='{"probe":["8.8.8.8:53","9.9.9.9:53"]}'` (tell the human to start Start with that set).
5. **OBS** (read-only check of `~/.config/obs-studio`): 1920x1080 base and output, 30 fps, MKV (auto-remux to MP4), source
   "Screen Capture (PipeWire)" of the whole screen, desktop audio and microphone **muted**. Disk space for ~20 GB.
6. **Quiet-hour check:** ask the human for a fresh Waveform bufferbloat result (grade and speeds) just before filming; the college
   line changes through the day. If `plan_down` should change (80 % of measured download), change it before the take.
7. Camera readiness is the human's: tell them the cue list below and confirm they have a second person or a tripod.

## The main take (one unbroken OBS file: `C01_C03`)
You cannot see the camera; **cue the human in this chat in plain, short lines and say what you see**. Write every event to
`~/IntentQoS-Kit/film-log.jsonl` (one JSON object per line: `{"t": "<UTC ISO8601 with milliseconds>", "event": "...", "detail": "..."}`).
Use the machine clock (`date -u +%FT%T.%3NZ`); NTP-sync check first (`timedatectl`). Events to log: preflight done, OBS recording
started (and its file name, afterwards `ffprobe` creation time), human double-click (first line in `logs/start.log`), each Start
checklist row turning green, Test Kit started, **each test's start and the OFF to ON switch** (from the Test Kit's status file and
log in `~/.local/share/intentqos/`), the failover test start, the **moment it asks for the cable pull**, the **moment the router's
gateway changes** (poll `ip route` on the router every second: `ssh root@192.168.1.1 'ip route'`, or the API's `failover` block), the
moment of return to the main line, the report written.

Cue sequence (say each cue once, clearly, in capitals at the start of the line):
1. `CUE 1: CAMERA B2 and B3 NOW` (router ports, Phone B tethering). Wait for the human to say done.
2. `CUE 2: START OBS RECORDING` (or start it yourself with `obs --startrecording --minimize-to-tray` if the human allows). Log it.
3. `CUE 3: DOUBLE-CLICK intentqos-start ON CAMERA` (human). From here do not touch the keyboard on this screen.
4. While the checklist runs: `CUE 4: CAMERA B1 (bench pan)` once the router row is green.
5. During the Test Kit tests: monitor (below). Warn at once if engine CPU stays near 100 %, a red error shows, or the delay chart
   is flat at ~3 ms (probes not applied).
6. **Before the failover step** (as soon as the Test Kit reaches it; it records ~20 s on the main line first):
   `CUE 5: CAMERA ON THE WAN PORT, ROLLING, CLAP ONCE, HOLD`. Log "clap expected".
7. When the Test Kit asks: `CUE 6: PULL CABLE A OUT OF THE ROUTER'S 2.5G WAN PORT NOW` (log the time you said it and the
   time the router's route changes: that difference is the failover time shown in the video).
8. `CUE 7: CAMERA B6: PHONE B SCREEN, 10 SECONDS`.
9. When the Test Kit says the test is over: `CUE 8: PLUG CABLE A BACK IN`. Then verify the main line returns, and
   that **no `metric 3` route is left**.
10. `CUE 9: STOP OBS RECORDING` once the results table is on screen and has been held ~5 s.

## Monitoring during the take (read-only)
`KEY=$(ssh root@192.168.1.1 cat /etc/intentqos/admin.key)` (never print it), then every ~5 s
`curl -s -H "Authorization: Bearer $KEY" http://192.168.1.1:8080/api/state | python3 -m json.tool`. Track: engine CPU
(`proc.cpu_pct`), shaper rates down/up, queue delay and grade, `failover.state`, errors. Also `ssh root@192.168.1.1 'logread -e intentqos | tail -20'`.
Note anything that would look bad on camera (red banners, "blind" estimator, flapping rates) and tell the human **before** they
decide to keep the take.

## After the take
1. Copy the report: `cp ~/Documents/IntentQoS\ Reports/IntentQoS-test-*.{html,json} ~/IntentQoS-Kit/footage/` (newest only).
2. **Extract the numbers for the script** from the report's JSON (inspect its structure; `kit/testkit.go` in the repo defines it) and give
   them as a block the human can paste to the cloud session: call p99 delay OFF and ON and the percentage drop; game p99 OFF/ON;
   everyone p99 OFF/ON; the failover time in seconds (pull to 4G); engine CPU during "everyone"; the test seconds; the date.
   Only report numbers that are in the report. If a result is worse with IntentQoS on, say so plainly.
3. Write `~/IntentQoS-Kit/footage/MANIFEST.txt`: each file with duration (`ffprobe`), size, and which clip ID it is
   (C01_C03, C02, C04..C09, B1..B7, P_take1..), plus `film-log.jsonl`. List missing clips.
4. Restore for the next take: cable A in, `ip route` normal, no `metric 3` route, settings back to rehearsal values if the human
   wants, Start closed cleanly.

## The other screen clips (after the main take)
Set each screen up, tell the human what to click, log the time. Clip IDs and what they show are in `video/SHOTLIST.md`:
C02 Router Setup "ready/paired" tab; C04 the report scrolled; C05 router console Prioritise page right after the boost on Phone A;
C06 and C06b router console Experience and Traffic pages during an "on" part (re-run the tests); C07 terminal:
`ssh root@192.168.1.1` (login off camera), then `uname -a; cat /etc/openwrt_release; ps w | grep intentqos; tc -s qdisc show dev eth0`
(check the real WAN device name first with `ip -br link`); C08 Operator Console fleet view (https://localhost:8443/ops/);
C09 router console System page "Engine overhead". Open pages with `brave-browser --app=URL` where possible.

## Hand-over to the cloud session
The human uploads the clips, `film-log.jsonl`, the report files and your numbers block to the cloud chat; the cloud session logs the
in-points into `video/edl.json`, fills `video/numbers.json`, and builds the cut with `video/assemble.py`.
Do not commit footage, logs or secrets to the public repo.

## Re-shoot after the first review of the cut (9 Dec 2026)
A review of the first full cut found four things only new footage fixes. Do them in this order, one at a time, logging each in
`film-log.jsonl` like the main take. Do **not** re-shoot anything else: the main take's numbers (call, game, everyone) stay.

**0. Install the engine fix first** (the 4G delay rose to ~2 s after the switch: the engine shaped the phone's line at the main
line's rate, then at 10.8 Mbit/s, more than a phone's 4G upload carries; now it starts the 4G line at 2 Mbit/s up and climbs
with load). Ask the human, then on Laptop A:
`curl -fsSL https://raw.githubusercontent.com/Aryan221224/intentqos/main/scripts/bench/apply-failover-start-fix.sh -o ~/IntentQoS-Kit/apply-failover-start-fix.sh && sh ~/IntentQoS-Kit/apply-failover-start-fix.sh`
(asks for the router password once). It must print `fix installed`, `engine running`, `no leftover failover route`. It copies four
engine files and keeps the router's settings; if the new engine does not start it puts the old files back by itself.

**1. Failover again (replaces the failover part of `C01_C03`, and B5/B6).** Settings (ask first, edit with `sed`):
`tests = call` (the shortest test: the Test Kit needs one before the failover), `failover = pull`, everything else as the main take.
Same cues as the main take: CUE 2 (OBS, new file `C10_failover.mp4`), Start the Test Kit, CUE 5 (camera on the WAN port, clap),
CUE 6 (pull), CUE 7 (B6, phone screen), CUE 8 (plug back), CUE 9. While on 4G, watch `/api/state` every 2 s: `failover.state`
must be `backup`, `estimator.on_backup` `true`, `estimator.up.rate_kbit` starting near 2000 and climbing, `estimator.up.delay_delta_ms`
staying low (under ~60). **Tell the human at once** if the delay delta passes 200 ms or the estimator goes `blind`: that take is no
better than the old one. Afterwards give the failover time (pull to 4G) from the new report: it replaces `failover_s`.
Restore `tests = call, game, everyone` afterwards.

**2. The boost again (replaces B4 and C05).** The boost's own check adds the delay the router measures *beyond* itself (the
college network) to its queue and compares that with a 100 ms goal; in the first cut it said "Not meeting its goal: estimated
latency 147 ms" because the college network was busy, which reads as a failed boost. So: film it when the college line is quiet
(fresh Waveform result, grade B or better). Before rolling, with nothing running, `estimator.down.delay_delta_ms` must sit under
~15 ms for a minute. Start a real video call on Phone A (it needs traffic, or the boost says "Waiting for traffic"), make the
boost on camera (B4), then open the router console's Prioritise page (C05) and record only once `/api/state` `intents[0].assurance`
is `satisfied` ("Working"); hold 8 s. If it will not go green within a minute, stop and tell the human; do not film a red one.

**3. One-program setup as one continuous clip (replaces C02's stills).** The cut jumped from "Looking on this network..." to all green.
Record the whole IntentQoS Start run unbroken (`C11_setup.mp4`, OBS from before the double-click to the last green row, no cuts,
no window changes); the video session speeds it up 4x with a running clock. This re-runs Start on the installed bench: that is fine
(Start finds the router installed and paired) but **check first** that Start will not re-install or re-flash anything on this run
(read its log of the last run); if it would, ask the human.

**4. Engine overhead (C09) with the number.** The "Light on the router's CPU" card had no figure. During the `everyone` part of a
Test Kit run (or the failover take above), record the router console System page, "Engine overhead" panel, for 10 s, and note
`proc.cpu_pct` from `/api/state` at the same moments (several readings: give the range). That figure becomes `engine_cpu_pct`.

Hand over `C10_failover.mp4`, `C11_setup.mp4`, the new B4/B5/B6/C05/C09 clips, the new report and the updated `film-log.jsonl` the same way
as before, with a numbers block: failover time, the CPU range, and the boost's estimated latency as shown.
