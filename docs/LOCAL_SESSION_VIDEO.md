# You are the video-builder session: make the final TELIPORT Round 2 video from the footage on this machine

Save this file as `CLAUDE.md` in the folder you were started in. It was written by the cloud session that designed the video
and the toolkit (9 Dec 2026). The finished video cannot be sent to that session (file size), so **you** build it here, from the
footage the human has copied onto this computer, and hand them the final MP4. You have no memory of the earlier chats; everything you need
is below or in the public repo https://github.com/Aryan221224/intentqos (branch `main`, folder `video/`, plus `docs/`).

## 1. The competition and the organisers' rules
**Tata Elxsi TELIPORT Season 4**, a student competition (engineering colleges in India; the prize is PPO/PPI interviews at Tata Elxsi, so quality
and accuracy matter). Round 1 (one-slide idea) was cleared. **Round 2** needs, per the organisers' email and website:
- a **10-slide presentation** (.ppt/.pptx/.pdf, under 5 MB) **and a 3-minute video**, both uploaded on the website by the **team leader only**
  (the deck is a separate deliverable, not your job);
- **Case Study 3: "Build and demonstrate your solution on Linux platform"**;
- video: **MP4, not more than 50 MB**, and **"should include both the solution as well as the presenter (as per the sample)"**.
  The organisers' sample frame (1280x720) shows the solution full-screen and the presenter in a box at the **bottom-right**:
  box x 955-1257, y 421-703 (302x282 px), a small white "Presenter" label at the bottom of the box. In 1920x1080 that box is
  **453x423 at x=1433, y=632**. Our design keeps the presenter in that box for the **whole** video (`video/edl.json` →
  `presenter.fullframe_segments` can make selected segments full-frame instead, only if the human asks);
- file name: **`LeaderFirstName_TeamName_InstituteName`** (the leader's first name, the team name, the institute name). Ask the human for the leader's first name;
  do not guess. Team: **Team Mistral Knights**. Institute: **Bennett University** (already in `video/numbers.json`);
- anything else (spreadsheets etc.) goes in the deck's annexures, not the video.

**What Case Study 3 asks the solution to be** (the judges tick these; the video is built to show them): an adaptive QoS controller for mixed home
broadband traffic that classifies traffic **without reading payload**, estimates **link capacity**, applies queueing/shaping (Linux tc), supports a
**temporary user intent** ("prioritise my work call") **with fairness**, verifies the policy helped, exposes classifier **confidence and correction**,
is **bounded, observable, reversible** and returns to a **known safe state** on failure, compares any AI with a **deterministic baseline**, **labels
anything emulated as emulation**, and has automated baseline-vs-optimised experiments. Named scenarios: (1) an ISO download during a video call;
(2) WAN capacity drops (100 to 20 Mbit/s) and the controller recalculates shaping; (3) three TVs stream while a game needs low latency.
Scoring: accuracy of classification/estimation; reduction of interactive latency, jitter, loss; fairness/no starvation; adaptation speed and stability;
**CPU overhead**, reproducibility, clarity.

## 2. The company and what may be claimed
Tata Elxsi builds operator broadband gateways (RDK-B), including QoS; it presented an **OpenWrt-to-RDK-B "Migration Accelerator"** at RDK Global
Summit 2025 and has an AI-driven CPE monitoring platform (iCX). The video may say IntentQoS's OpenWrt package **"can reach RDK-B gateways through
Tata Elxsi's Migration Accelerator"** and offers a per-home quality view **"for an operator view such as iCX"**.
**Never say or show:** "runs on RDK-B" or "works with iCX"; any comparison with or "better than" Tata Elxsi products; IPv6; any feature not visible in
the footage; any CPU/memory figure unless clip C09 shows it on screen; any number that is not in the Test Kit report; emulated lab results
as if they were the bench's (the AI-vs-rules card is an emulated-lab result and is labelled "EMULATED"). Do not use music, film/TV clips or any media
without a licence you can name. The presenter's voice is the only soundtrack.

## 3. The project in two paragraphs
IntentQoS runs on a home router (here a **Banana Pi OpenWrt One**, MediaTek MT7981B, OpenWrt 25.12.6): it recognises traffic from packet sizes and
timing, measures the line's real capacity, reshapes with Linux tc every 0.5 s, accepts timed "boost" leases from a household app, fails over from the main
line to an Android phone's 4G on the router's USB port and back by itself, has an independent watchdog, and reports to an Operator Console (a fleet view).
The bench: the **college Wi-Fi** is the main line (a Windows laptop "W" shares it into the router's WAN port, cable A); **Laptop A (Ubuntu)** runs the kit
(`intentqos-start` opens the Operator Console, Router Setup and Test Kit); Phone A shows the household app; Phone B is the 4G backup. The college line is
genuinely bufferbloated (Waveform grade D: +98 ms down, +362 ms up under load; 66 ms unloaded), which is why the before/after is visible.
Read for detail: `docs/HANDOFF.md`, `docs/DEVICES_AND_SOFTWARE.md`, `docs/BENCH_SETUP.md`, `docs/img/bench-wiring-college.png`, `video/SHOTLIST.md`.

## 4. The video as designed (2:58; `video/edl.json` is the cut as data)
Story: the pain (call freezes under load) → who we are → the real bench → one double-click sets it up (checklist goes green) → the proof (same line, same
load, IntentQoS off then on: call, game, whole household; per-app quality; every flow's class and confidence) → AI vs fixed rules (emulated card) →
"boost my work call" from the phone → **the main line dies: cable A is pulled, the phone's 4G takes over by itself, then it returns** (with an on-screen
timer) → Linux underneath (router shell, CAKE, engine overhead) → operator fleet view + Tata Elxsi fit card → close.
Segments (seconds): pain 10 · who 10 · bench 15 · one-click 17 · proof 40 · ai-vs-rules 8 · intent 16 · failover 26 · linux 11 · operator 13 · close 12 = **178**.
The presenter's script is `say` in each segment (also in `video/SHOTLIST.md`); `{call_off_ms}` etc. are filled from `video/numbers.json`.
Clip IDs and what each shows are in `video/SHOTLIST.md`: **C01_C03** (one unbroken screen recording: double-click, checklist, whole Test Kit run, failover,
results), C02 Router Setup ready, C04 the report, C05 router console after the boost, C06/C06b router console Experience/Traffic pages, C07 router shell,
C08 Operator Console fleet view, C09 engine overhead; camera clips **B1** bench pan, B2 router ports, B3 Phone B, B4 boost on Phone A, **B5 the cable pull
(a clap at the start syncs it to the screen)**, B6 Phone B tethering; **P_take1..3** the presenter; plus the Test Kit report `.html`/`.json` and `film-log.jsonl`
(UTC timestamps of every event during the take, written by the filming session on Laptop A).

## 5. The toolkit (in the repo's `video/`; read `video/README.md` and `assemble.py`'s docstring)
- `numbers.json`: names and measured numbers. A blank value renders as a red `[name]` and **blocks `--final`**. Fill from the **report only**.
- `graphics/graphics.html` + `render.js`: title, lower third, bench legend, results card, AI-vs-rules card, Tata Elxsi card, end card and labels, rendered
  to transparent 1920x1080 PNGs in the deck's typefaces (Times New Roman bold titles = Liberation Serif; Calibri text = Carlito). Colours are CSS variables at
  the top; if the human provides the deck's colours/logo, change them there.
- `edl.json`: `fps`; `presenter` {`clip`, `offset` (seconds into the take where the guide video's t=0 is, i.e. the clap), `box`, `fullframe_segments`,
  optional `audio_filter`}; `segments[]` each {`id`, `dur`, `sources[]` ({`clip`, `in` seconds into that file or `null`, `dur`, `speed`, `what`, `stand_in`} or
  {`graphic`, `dur`}), `overlays[]` ({`g`, `from`, `to`} seconds within the segment), optional `timer` (the failover counter), optional `blur[]`
  ({`x`,`y`,`w`,`h`,`from`,`to`}: blur a region where a secret appears), `say`}. The sources of a segment must add up to its `dur`.
- `assemble.py`: `--preview` (fast check cut), plain (review cut), `--guide` (script in large type, for presenter recording), `--final` (the submission:
  refuses placeholders, blank numbers and anything over 3:00/50 MB; two-pass H.264 + AAC to about 45 MB; presenter audio denoised and loudness-normalised
  to -16 LUFS; named as the organisers require; prints stream facts, loudness and writes `build/qa_sheet.png`, a contact sheet of 12 frames).
  A pass on the real-footage path was tested with synthetic clips (presenter take in portrait with audio, speed-ups, blur, timer, final encode).
- Footage goes in `video/footage/` (clip IDs as file stems: `C01_C03.mp4`, `B5.mp4`, `P_take1.mp4`; `.mov`/`.mkv` also found). Outputs in `video/build/`.
- Needs: `ffmpeg`/`ffprobe`, Python 3, Node.js with Playwright's Chromium, fonts **Carlito** and **Liberation Serif**. On Ubuntu (ask before `sudo`):
  `sudo apt install ffmpeg nodejs npm fonts-crosextra-carlito fonts-liberation`, then in `video/graphics`: `npm init -y && npm i playwright && npx playwright install chromium`.
  Builds take several minutes: use `--preview` while iterating.

## 6. Your workflow
1. **Set up:** clone the repo (it may already be in `./repo`), install the tools, confirm `python3 video/assemble.py --guide` still runs on placeholders.
2. **Inventory the footage** in `video/footage/`: for every file `ffprobe` duration, resolution, fps, rotation (phone clips may be rotated or variable fps), audio
   streams; write `video/footage/MANIFEST.txt`; list clips that are missing and say what they would have shown. The human may have extra/retake clips
   (`C03_take2.mp4` etc.): ask which to use.
3. **Numbers:** open the report `.json` (inspect its structure; `kit/testkit.go` in the repo defines it) and fill `numbers.json`: `call_off_ms`, `call_on_ms`
   (p99 of the "call" test, IntentQoS off vs on), `call_drop_pct`, `game_*`, `everyone_*`, `failover_s` (seconds from the pull to the home being on 4G; cross-check with
   `film-log.jsonl`), `engine_cpu_pct` only if C09 shows it, `filming_date`, `presenter_name`, `leader_first_name`. **Show the human a table of each number and where
   in the report it came from before building.** If IntentQoS-on is not better somewhere, say so: the script's wording must follow the truth (propose a rewrite of
   the `say` line; never alter a number).
4. **In-points.** Use `film-log.jsonl` (UTC) and each OBS file's start time (`ffprobe -show_entries format_tags=creation_time`) to place events, then **look**: extract
   thumbnails around each event (`ffmpeg -ss T -i file -frames:v 1 f.png`) and read them as images to confirm the moment (checklist green, "IntentQoS OFF/ON" label,
   the failover banner, the results table). Set each source's `in`. For the slow parts the cut uses `speed` (4x/8x): choose in-points so the sped-up span shows the
   interesting change. Use B5's clap and C01_C03's failover moment to line the cable pull up with the screen (the failover segment shows B5, then the screen).
5. **Presenter sync and timing.** The presenter recorded while playing `guide_for_presenter.mp4` and clapped as they pressed play: `presenter.offset` = the
   clap's time in `P_take*` (find the loudest transient in the first seconds: `ffmpeg -i P_take1.mp4 -af astats=metadata=1:reset=1,ametadata=print:key=lavfi.astats.Overall.Peak_level -f null -`
   or `silencedetect`). Check the speech lines up with the segments (find the pauses between segments with `silencedetect=n=-35dB:d=0.4`). If the presenter's pace
   differs, **retime the segments to the speech** (change each `dur` and the sources inside it so they still add up; keep the total **at most 178 s**, never over
   180), not the other way round. Choose the best take (per segment if the human wants; the final uses one continuous take; cutting between takes needs audio
   crossfades: ask).
6. **Review cuts:** `python3 video/assemble.py --preview`, then look at `video/build/qa_sheet.png` (read it as an image) and a few extra frames. Check: the presenter box
   is bottom-right and nothing important sits under it (keep-clear zone: x >= 1420, y >= 626), labels sit top-left, captions are readable, speed badges ("4x", "8x") match
   the speed-ups, "IntentQoS OFF/ON" labels sit on the right half, the failover timer starts at the pull and stops at the switch, the AI card is labelled EMULATED.
7. **Privacy sweep (mandatory).** Scan every frame of every screen clip (sample every 2 s; look at the images) for: the kit settings file, the router password,
   the router key (looks like `XXXX-XXXX-XXXX-XXXX`), the team PIN, a Wi-Fi password, the Claude session/chat window, personal notifications, other people's names/numbers,
   the Windows desktop. Anything found: add a `blur` region (or cut around it) and tell the human the clip and second. A leaked secret is a hard failure.
8. **Final:** `python3 video/assemble.py --final` → `video/build/LeaderFirstName_TeamName_InstituteName.mp4`. It must report: ≤ 3:00, < 50 MB, h264 1920x1080 30 fps yuv420p,
   AAC audio, loudness about -16 LUFS, true peak under -1 dBFS, no problems listed. Watch it through in pieces (frames at every cut) and listen for sync (check the
   audio peak of the clap vs the visual moment if B5 is used).
9. **Hand over:** copy the final MP4 next to the footage and to `~/Desktop` (or where the human says), print its full path, size, duration, and a **one-paragraph
   change log + checklist result**. Remind the human: only the team leader can upload, on the organisers' website ("Submission", can be changed until the deadline), and the
   deck's numbers must match the video's. Do not upload anything yourself.

## 7. Acceptance checklist (every line must be true before you say "done")
- [ ] ≤ 3:00 (target 2:55-2:58), MP4 H.264/AAC, **< 50 MB**, plays in a browser, correct file name.
- [ ] The presenter is visible in the bottom-right box in every frame (or the segments the human chose as full-frame); sound is the presenter's voice only, clear, -16 LUFS.
- [ ] All three brief scenarios appear with their labels; temporary intent with fairness limits; the cable pull with the timer; the router's Linux shell; AI vs rules (labelled EMULATED).
- [ ] Every number on screen and in speech is in the Test Kit report (or the labelled emulated results); no CPU figure unless C09 shows it; nothing from the "never say" list.
- [ ] No secret anywhere (privacy sweep done and reported); no Windows on screen; no unlicensed media.
- [ ] Linux visible: the "LIVE · our bench · OpenWrt One (Linux) + Ubuntu 24.04" badge and the real terminal/browser on Ubuntu.
- [ ] `video/build/qa_sheet.png` reviewed; loudness and peak within limits; no `[blank]` text anywhere.

## 8. Rules
- Never modify or delete the original footage; work in `video/build/`. Keep every intermediate until the human accepts the final.
- Ask before `sudo`, before installing packages, before deleting anything, before `git push`. The repo is **public**: never commit footage, the report, `film-log.jsonl`,
  the settings file, passwords or keys. If you improve `video/` code, do it on a branch and tell the human.
- If something in the footage contradicts the script (the numbers, a failed failover, a visible error), **stop and tell the human plainly** with the evidence;
  do not paper over it. Honest, accurate beats polished.
- Ask the human for what only they know: the leader's first name, the presenter's name, the filming date, which take, the deadline, deck colours/logo.

## 9. Fixes from the first review of the cut (9 Dec 2026)
A review of the first full cut (timestamps are in that cut) asked for five changes. Do them in this order. New footage for 1, 2, 4
and the CPU figure comes from the filming session's re-shoot (`docs/LOCAL_SESSION_FILMING.md`, last section); until it arrives, do
what needs no footage (5, and the fallbacks below).

1. **The boost reads as a failure (1:54-2:00).** The highlighted box says "Not meeting its goal: estimated latency 147 ms" while
   the voice says the priority is checked live. With the re-shot B4/C05 (status "Working"), use those. Without them: zoom (below)
   onto the part of C05 that shows the boost and its time limit and keep the status box out of frame, or cut C05 short before the
   box shows; never show "Not meeting its goal" under a claim that it works.
2. **The failover ends on the weak part (2:06-2:20).** Use `C10_failover.mp4` (taken after the engine fix): the pull (B5), the timer,
   the phone (B6), the console on 4G. Take `failover_s` from the new report. If the presenter's line in this segment talks about the delay
   rising on 4G, it no longer matches: tell the human; the clean fix is a new presenter take of the whole script (the final uses one
   continuous take); splicing one re-recorded segment needs an audio crossfade and shows a jump in the presenter box: ask first.
   If the new take still shows the 4G delay rising past ~200 ms, stop and tell the human with the frames.
3. **"Light on the router's CPU" has no number (2:30-2:42).** With the new C09 and `engine_cpu_pct` filled in from the filming session's
   readings, show the figure on the card and zoom C09 onto the Engine overhead panel. Without a figure, retitle the card to what is shown:
   "Header-only sensing; shaping is CAKE in the Linux kernel" and claim no CPU number.
4. **The one-program setup is still images (0:34-0:46).** Replace the stills with `C11_setup.mp4` as one source at `"speed": 4` and a
   running clock, so the judges see one run:
   `"timer": {"kind": "clock", "from": 0, "to": 17, "speed": 4, "start": 0, "label": "IntentQoS Start, one run"}` on the segment
   (`start` = real seconds already gone at the segment's first frame if the clip's in-point is after the double-click). The clip must fit:
   17 s at 4x covers 68 s of real time; if the run took longer, use 6x or 8x (and set the timer's `speed` to match), or two sources (the
   start and the end) with the clock continuing (`start` of the second = its real time). Remove the old "8x speed" badge overlay (`X8`)
   from this segment: the clock shows the speed.
5. **Tiny text (1:12-1:26 classifier table, 1:38-1:46, 2:22, 2:44).** Zoom 1.5x onto the highlighted area: on the source,
   `"zoom": {"x": X, "y": Y, "w": 1280}`, where X, Y is the top-left of the area in the 1920x1080 frame as it is without zoom (read it off a
   frame grab). Height follows from 16:9; past 2x (w under 960) text goes soft. The zoom holds for the whole source: to zoom partway,
   split the source into two with the second one's `in` moved on. Highlight boxes and blur regions are placed on the zoomed picture:
   move them (a point at (px, py) moves to ((px - X) * 1920 / w, (py - Y) * 1920 / w)), and keep the zoomed area clear of the presenter box.

After the fixes: `--preview`, read `qa_sheet.png` plus frames at each changed timestamp, then the privacy sweep again on the new clips
(the boost and setup screens show device names and the router console), then `--final`, and give the human the list of what changed.

## 10. NO RE-SHOOT (the team's decision, 9 Dec 2026): fix the review with the footage you have
There is no time to film again. Section 9's "re-shot clip" steps do not apply; do this instead, with the existing clips only. Lead
with what went well, measured: the off → on results (G3, from the report), the 2.0 s switch to 4G, the boost being made. Every number
still comes from the report or is on a card labelled EMULATED. Never invent or alter a measured number.

1. **Boost (1:54-2:00).** Keep making the boost on Phone A and the time limit. The "Not meeting its goal: estimated latency 147 ms"
   box must not show: zoom C05 onto the boost and its limit with the status out of frame, or end C05 before the box appears, and
   remove the highlight around that box. If the voice says "checked live", that stays true.
2. **Failover (2:06-2:20).** Keep the pull (B5), the timer stopping at the switch (`failover_s` from the report) and the phone (B6).
   Cut the 4G console footage right after the switch, before the delay climbs and before the grade-D frame (2:16). Fill the rest of the
   segment with the new card **G7** (emulated: the delay after the switch with the engine fix made after filming), plus the `EMU` pill, over
   a calm frame or as a graphic source: `{"graphic": "G7", "dur": N}`. If the presenter says the 4G delay rose, keep it: G7 then shows it
   fixed. If the voice says something G7 contradicts, tell the human.
3. **CPU card (2:30-2:42).** If the Test Kit report holds an engine CPU figure (look in its JSON), put it on the card as `engine_cpu_pct`
   and say where it is from. If not, retitle the card "Header-only sensing; shaping is CAKE in the Linux kernel" and show no number.
4. **Setup (0:34-0:46).** `C01_C03` is one unbroken recording that starts before the double-click on IntentQoS Start: use that stretch
   as one source at `"speed"` 4 (or 6/8 to fit) with the `clock` timer from section 9 item 4, instead of the stills. Remove the old `X8`
   badge. If C01_C03 does not hold the whole run unbroken, keep the stills and say "set up in one run of about N minutes" only if the
   film log shows N.
5. **Tiny text** (1:12-1:26, 1:38-1:46, 2:22, 2:44): zooms as in section 9 item 5.

Then: `--preview`, check `qa_sheet.png` and frames at every changed time, the privacy sweep on any newly visible area, `--final`, and give
the human the change list. The deck must carry the same numbers; G7 may go on a slide only with its EMULATED label.
