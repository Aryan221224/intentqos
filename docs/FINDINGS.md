# What the evidence shows (and what it does not)

This page reads the numbers plainly, including the ones that do not favour IntentQoS.

* **Source:** `results-2.1/REPORT.md` (eleven scenarios), `results-2.1-city/REPORT.md` (three of them on a bad evening in the
  city), `results-2.1-ipv6/REPORT.md` (three over IPv6) and `results-2.1-reflectors/REPORT.md` (three in other kinds of network). Five
  seeded runs each; medians with ranges and Mann-Whitney tests.
* **Against whom:** the provider's box alone; **SQM** as OpenWrt users install it (CAKE at a fixed 90 % of the plan down, 95 %
  up); **cake-autorate**, the community's program that lets CAKE follow a changing line (the released version, unmodified, with
  the limits its guide asks for); **IntentQoS 2.0**, what we had published until 9 December 2026; and this version.
* **Where:** a real Linux 6.18 kernel with real queues and real TCP over an **emulated** 100/20 Mbit/s line and household. No
  physical router, no Wi-Fi, no real apps. Commercial products were not compared: nobody can install them here.
* **Who chose the scenarios:** we did. S1 to S5 follow the brief. S9, S10 and the switch to 4G in the city were added in
  December because long runs of our own engine had gone wrong there, S11 because our bench had stood on such a line, a Wi-Fi that a
  whole campus shares. They show faults that we then repaired, so a good result in them says that the repair works, and not that we
  had foreseen it.

## In short

1. **When the line changes once, IntentQoS is the best of the five.** After a drop to a fifth a call is good again in
   0.3 s, the TV never stops, and the people at the other end hear you with 19.4 ms of delay. With cake-autorate it takes 2.9 s, the TV
   stands still for 8.6 s, and they wait 106 ms.
2. **When the line is slow and nobody loads it, IntentQoS is the only one that notices.** One film is enough to make a call wait
   127 ms behind each of its pieces; with IntentQoS it is 10.0 ms.
3. **When the line does not change, plain SQM serves calls just as well**, for a lot less machinery. IntentQoS then earns its
   place with cloud games, sharper TVs and quicker pages, and by telling people what is going on. Our version 2.0 was already
   close to this one there; the big steps since are about lines that change.
4. **On a line that is never the same for long** (S11) a call waits 94 ms at worst with IntentQoS, 83 with cake-autorate and
   1,487 with SQM. A download gets 66 % of such a line; cake-autorate gives it 72 %.
5. **Somebody pays.** It is the torrent, then the big download.
6. **What we had published did this in our lab, and probably not in most homes.** Version 2.0 followed a falling line only where every
   address that it asks for the delay gives timestamps, as ours did. With addresses that answer as they usually do it blamed the
   upload, and a call waited 1,259 ms until the line was fast again. More below.

## Where IntentQoS clearly helps

| Finding | Evidence (median) |
|---|---|
| **A line that drops is followed at once.** What still arrives gives the new speed, so one look is enough. | S2: call good again after 0.3 s; cake-autorate 2.9, version 2.0, SQM and nothing: not within the 34 s that were left. Worst peak 70 ms against 298, 1,260 and 1,160 to 1,260 |
| **Afterwards the call stays good in both directions.** | S2: p99 once settled, down / up: 21 / 19.4 ms; cake-autorate 21 / 106; version 2.0 1,259 / 12.6; without either more than 1,000 |
| **The TV does not stop.** Its next picture step is known, so it gets just enough. | S2 and S8: no second of standstill in any of the ten runs; cake-autorate 8.6 and 9.1 s, SQM 18.0 and 13.7 s |
| **A slow line is noticed from the pieces of a film.** Nothing is loaded, so nothing else looks. | S10 (40 of 100 Mbit/s; a film, a call, a game): call p99 10.0 ms; SQM 127, cake-autorate 128, version 2.0 23, nothing 141 |
| **A line that recovers is used again.** Where version 2.0 had followed the fall, it took half a minute; the reason was a wait that doubled each time the slow speed was confirmed. | S8: the download has its speed back after 6.9 s; cake-autorate 8.0 s; SQM at once, because it never noticed the drop; version 2.0 32 s where it had noticed (timestamps from everybody), 9.5 s where it had not |
| **A cloud game works in a full home.** It needs 28 Mbit/s on time, which no fixed share gives it. | S7: 0.00 % of the pictures too late; SQM 30 %, cake-autorate 69 %, nothing 97 % |
| **Sharper TVs, quicker pages, better video upstream** when everybody is on. | S6: TVs at 21.8 Mbit/s (SQM 20.1, cake-autorate 18.4); slow pages 122 ms (130, 364); the camera of a video call 24 ms (37, 36) |
| **A line that never stays the same** (a Wi-Fi that others share, a mobile network) does not ruin a call. | S11 (15 to 60 Mbit/s, another speed every second or two, standstills in between): call p99 down / up 94 / 124 ms; cake-autorate 83 / 255, version 2.0 94 / 79, SQM 1,487 / 921. Slow pages 384 ms (693, 803, 6,029) |
| **It fails safe.** | S5: after `kill -9` of the engine the watchdog installed the safe state in 2.0 s (heartbeat timeout 2 s here); the call stayed at 10.2 ms and the download never stopped. With the delay probes' targets unreachable the rates are held: 10.0 ms |

## Where it does not help, or costs something

| Finding | Evidence | Why, and what one could do |
|---|---|---|
| **On a steady line SQM is as good for calls,** and in a very full home one or two ms better. | S1 10.0 against 10.2 ms; S6 11.7 against 10.5; S7 14.7 against 12.2 | Our tree of classes may send 2 ms of data at a time, on purpose: it saves the router's processor timer wake-ups. Nobody can hear 2 ms |
| **A single big download gets 10 % less than with cake-autorate** and 6 % less than with nothing. | S1: 83 against 92 and 89 Mbit/s | We stay at 90 % of the plan, like SQM, so that the queue stays in the router. cake-autorate lets the line run full and pays with 72 ms on every call. The 90 % is a setting |
| **The torrent gives way.** | S6: 34 Mbit/s (SQM 38, cake-autorate 56); S7: 33 (40, 60) | That is the point of it. "Work first", "films first" or a boost for the download turn it round for as long as somebody wants |
| **After the drop the download gets half of what SQM lets through.** | S2: 6.9 against 14.6 Mbit/s | SQM does not know that the line is slow; its 14.6 Mbit/s are bought with 1.26 s of delay on the call |
| **The first moment after a drop is bad for everyone.** | S2 peak 70 ms, up to 133 | The modem's buffer fills before any router can know |
| **When the line is back, cake-autorate is quicker upstream.** | S8: 2.3 against 7.2 s for the backup, 8.0 against 6.9 s for the download | We ask the line for more every 4 to 8 s, because each time makes a small queue |
| **On a line that never stays the same downloads get less than with cake-autorate,** and a backup during a call much less. | S11: a download 66 against 72 % of what the line could bring, during a call 54 against 55; a backup during a call 42 against 63 % | Every look for more makes a small queue, and a call waits in it. cake-autorate looks more often, and its call waits longer |
| **A lease costs the others.** | S4: the chosen call's picture loses no packet any more (22 % before) and waits 70 instead of 132 ms; the other call's picture waits 296 instead of 134 ms, the backup falls from 0.21 to 0.14 Mbit/s | On a 3 Mbit/s uplink two video calls and a backup do not fit; somebody chose who wins |

## A bad evening in the city

A 100/100 Mbit/s fibre home whose line loses a part of its speed now and then, with 50 ms of buffer at the provider, servers that
send the way Google's do (BBR), a little jitter and loss, and Wi-Fi with its stalls and its neighbours
([FIELD_EMULATION.md](FIELD_EMULATION.md) has every parameter and its source).

| | No QoS | SQM (CAKE) | cake-autorate | IntentQoS 2.0 | IntentQoS 2.1 |
|---|---|---|---|---|---|
| **Everybody at once:** worst delay of the call (ms) | 68 | 36 | 64 | 30 | **46** |
| a slow web page opens in (ms) | 888 | 111 | 426 | 202 | **75** |
| picture on the TVs (Mbit/s) | 11.0 | 14.9 | 12.3 | 14.2 | **15.8** |
| the TVs stand still for (s) | 39.2 | 0.0 | 4.3 | 0.0 | **0.0** |
| what gives way: the torrent (Mbit/s) | 78 | 39 | 65 | 33 | **40** |
| **A big download during a call:** worst delay of the call (ms) | 66 | 19.5 | 60 | 17.3 | **16.1** |
| a slow web page opens in (ms) | 718 | 85 | 484 | 68 | **62** |
| speed of the download (Mbit/s) | 76 | 74 | 86 | 81 | **78** |
| **The fibre fails and 4G takes over** (20/8 Mbit/s, 15 ms further away): until the call is good again (s) | never | never | 3.4 | 3.8 | **2.4** |
| the worst moment of the call (ms) | 324 | 220 | 168 | 188 | **115** |
| delay of the call from then on, 95 of 100 packets (ms) | 142 | 273 | 113 | 45 | **41** |
| the same, 99 of 100 (ms) | 147 | 282 | 131 | 72 | **51** |
| the TV stands still for (s) | 6.0 | 13.3 | 7.6 | 2.8 | **0.0** |
| speed of the download from then on (Mbit/s) | 12.7 | 13.3 | 8.1 | 1.5 | **6.7** |

The evening treats everybody alike: a line that dips for some seconds gives no one time to be perfect. In a full home the
call waits about as long as with SQM (24 to 54 ms in the five runs, SQM 15 to 83) and the TVs get as much; pages open faster. Our version 2.0 was steadier for the
call there (23 to 32 ms), at the price of the rest: the torrent got 33 instead of 40 Mbit/s, and a slow page took 202 instead of
75 ms. During a single big download the two are equal.

The switch to 4G is the hardest case of all: the speed falls to a fifth, the way gets longer in the same moment, and the new line
jitters, so that a queue shows late. Here everybody has some delay left, we as well: each look for more speed costs the call half
a second with some 40 ms more. "Good again" is strict here: a single such look later on counts as not good yet. What version 2.1
adds to 2.0 is the first second and a download that goes on.

## Over IPv6

| | No QoS | SQM (CAKE) | cake-autorate | IntentQoS 2.1 |
|---|---|---|---|---|
| **A big download during a call:** worst delay of the call (ms) | 259 | 10.2 | 73 | **10.0** |
| **The line falls to a fifth:** until the call is good again (s) | never | never | 2.8 | **0.3** |
| **Everybody at once:** worst delay of the call (ms) | 258 | 10.4 | 77 | **11.8** |
| picture on the TVs (Mbit/s) | 13.4 | 19.7 | 18.4 | **19.5** |
| a slow web page opens in (ms) | 1,989 | 132 | 388 | **108** |

The same as over IPv4, except that our TVs show the best picture step less often. In that full home each of the two gets about
32 Mbit/s, and the emulated player asks for 31 before it dares the step of 25; the 20 bytes more of header in every IPv6 packet are
enough to put it just below, again and again.

## Who answers the delay probes

The router asks a few public addresses for the time, up to twenty times a second. An answer with timestamps (ICMP type 14) tells how
long each direction took. Many addresses answer only an echo, and some networks drop the timestamps: a provider's filter, a laptop that
shares its Wi-Fi, a mobile network. Then only the round trip is known, and a queue in one direction looks like a queue in the other.
And some networks, a company's guest Wi-Fi for one, let no ping through at all.

Our lab's server had always given timestamps, so we had tested the best case alone. On 31 December we made the lab like the internet:

| Who answers | Version | S2, the line falls to a fifth: the call is good again after (s) | its delay from then on (ms) | what the others hear (ms) | the TV stands still for (s) | S8, a slow line: delay of the call (ms) | the line is back: the download has it after (s) |
|---|---|---|---|---|---|---|---|
| everybody with timestamps (the old lab) | 2.0 | 3.8 | 70 | 87 | 4.9 | 43 | 31.8 |
|  | 2.1 | **0.6** | **23** | **18.1** | **0.0** | **24** | **5.8** |
| one of three with timestamps, as usual | 2.0 | never | 1,259 | 12.6 | 14.9 | 1,259 | 9.5 |
|  | 2.1 | **0.3** | **21** | **19.4** | **0.0** | **22** | **6.9** |
| echoes only | 2.0 | never | 1,257 | 21 | 14.7 | 1,258 | 0.2 |
|  | 2.1 | **0.2** | **19.8** | **18.6** | **0.0** | **23** | **10.5** |
| no pings, but DNS | 2.0 | not for long | 1,260 | 792 | 12.7 | 1,260 | 0.8 |
|  | 2.1 | **0.3** | **22** | **19.7** | **0.0** | **22** | **11.1** |
| neither pings nor DNS, only connections | 2.1 | **0.3** | **25** | **23** | **0.0** | **24** | **8.5** |

(Delays are for 99 of 100 packets. "Good again": three seconds in a row within 30 ms of what is normal.) All other numbers on this page are for the usual case. Where only round trips are known, version 2.1
asks by holding back one direction and looking whether the delay falls; on the unsteady line of S11 its uploads get 34 instead of
62 % of what the line could carry, because a small delay is asked of the upload first, and after a slow time a backup can need half a minute until it has its speed
back (37 s in one of the five runs of S8, 8 s in the middle). Where no ping is answered, it asks the same addresses for a
name, and where that brings nothing, for a connection that it drops at once.

Version 2.0 went blind on a network without pings: under load it held the home at 30 % of its speed, for as long as it was there. A home
with a phone as backup would have gone over to it for good, and the setup program would have refused to install. If nobody answers
anything at all, version 2.1 goes back to the full speed after some seconds and shapes like ordinary QoS.

## Days on end

The engine ran for a week of an ordinary home (seven times a morning, a working day with calls, an evening with films, a game, a download and a
backup; every evening the line is slow for a while, every night it is dead for a minute and a half). A kernel with its own clock does
that in a few hours. Every ten minutes the test wrote down what the processes use, what the kernel holds for them and how big their files are,
and it measured every call from end to end. **All 17 checks passed**: the engine stayed below 44 MB, nothing piled up in files, queues or packet
rules, the line's speed was right again every afternoon, and 99 of 100 packets of every call took 10 ms, on the slow evenings as well. A
second run, 24 hours on the city evening's line with IPv4 and IPv6 mixed, passed the same 17 checks; its calls measured 12 to 16 ms.
([`test-results/soak.txt`](test-results/soak.txt))

This is a week of computing, not of standing in a living room: no worn flash, no heat, no radio, and the same week in every home.

## What the comparisons and the long runs taught us

They found more faults in our own engine than all unit tests before. All are repaired, each with a test that fails without the
repair:

* **A slow line that nobody loads** looked idle to us. A film and a call never fill a line, so for whole slow hours a call waited
  behind every piece of the film. Found by letting the engine run for three days (S9 and S10 come from there).
* **Delay that was not our queue cost our own home its speed.** Each time the network held packets up for a moment we answered with
  half the speed, in the worst case down to 2 Mbit/s. What arrives now decides whether a queue is ours.
* **A switch to 4G went wrong in four ways at once,** and only the city evening showed it: the longer way was taken for a queue,
  with the way the old speed came back as well (85 of 20 Mbit/s), the upload waited at 2 of 8 Mbit/s for seventeen seconds, and a
  queue that senders kept filling was taken for a longer way.
* **Dropped packets had already used the line.** A torrent with 24 connections lost every fifth packet in our shaper, which did not
  count them, and so the line overflowed.
* **Needless cuts on a steady line.** At the highest allowed speed the moment of delay when the next piece of a film arrives
  counted as the line's limit: nine seconds at half speed for nothing.
* **A line that came back was not used for up to 40 s**, and never while "calls first" was on. Back on the fibre after 4G the speed
  restarted at 30 % of the plan.
* **"Nothing was wrong."** So the app answered while the line ran at a fifth, because every app had coped. It now says that the
  provider's line is slow, and by how much.
* **After a restart the engine never came up again** on OpenWrt 25.12: the kernel refuses to replace a root queue by one of
  another kind under the same handle, and the old queues were still there.
  What we had published coped, but with a plain first-in-first-out queue in every class from then on: it looked for `fq_codel`
  while the old queues were in the way and found nothing. So on a router whose engine had been restarted the home had lost most of
  what the queues are for.
* **A dead helper left the engine blind** until somebody restarted it.
* **A falling line was blamed on the wrong direction** wherever the probes know only round trips (the table above). The delay went to
  whichever direction used a larger part of what it was allowed. When the upload had been held back and the delay stayed, the engine
  took it for a longer way and called it normal. Found by letting the lab's server answer the way the internet does.
* **Each waited for the other.** Where only round trips are known, one direction at a time looks for more speed. When both had begun, each
  waited for the other to finish: a line that was fast again stayed half used for 48 s, in one run of five. Who is further goes on now.
* **No pings, no speed.** On a network that drops pings the engine took the silence for a queue of its own (see above). We had never
  tried it on one; the thought of a live demonstration on somebody's guest network made us.
* **Blind on the backup line.** An address that had given a timestamp once was asked for nothing else ever after. If the main line lets
  timestamps through and the backup line does not, no answer ever came there. Both are asked for now, on every line anew.
* **A standstill was read as a speed.** A Wi-Fi that others share stands still for a tenth of a second again and again. Next to nothing
  comes in that moment, and that was taken for what the line could carry: the home crawled at 2 Mbit/s for ten seconds where 50 were
  to be had. Now the next two or three tenths of a second decide.
* **A safety limit that worked in one direction only.** After ninety changes within a minute the guard let the speed go down but not up,
  so on a restless line the home stayed at the lowest speed of that minute.
* **The camera of a call waited five seconds.** On a phone's uplink a bad second left the upload at 1 Mbit/s. The camera needs more,
  and its pictures queued in our own router. Now such a queue holds a fifth of a second at most, and a call that waits in it is a
  reason to look for more speed at once.
* **The films were blamed on the backup.** Where only round trips are known, the moment of delay when the next piece of a film
  arrives was charged to the upload, which was looking for more speed just then, again and again: up to 48 s until the backup had its
  speed back. Now a delay that comes while something pours in is the download's.
* **Our engine stood still, and the line was blamed.** When the engine itself had no processor time for more than three seconds, nobody
  had asked the line anything, so nobody had answered, and the home was sent to the phone's 4G for ten seconds with the fibre fine.
  Found on the emulated router, on a computer that had too much to do. Now only the time in which the engine listens counts as silence.
* **The phone's line got the fibre's plan.** An idle line drifts back to the speed of the plan after half a minute. On the backup line that
  was the fibre's plan, and the next switch to 4G began with it: 27 Mbit/s instead of the careful 6 down and 2 up. The plan does not
  count there any more, and only a line that somebody has used teaches us anything.
* **The router lost its DNS service in the middle of our setup.** When a setting changes, OpenWrt restarts that service (it gives out
  the addresses as well) and at once sends it a signal, of which it dies while it is still starting. After the sixth time within an
  hour it is not started any more. On a factory-new router that happened at the step in which we ask it to load our script for new
  devices: the drivers for the phone could not be downloaded, and the home had no names until our engine ran and repaired it, eight
  minutes later. The setup restarts the service properly now and looks after it.
* **"Nothing to install."** Router Setup compared version numbers. A kit that had been built again with a mistake corrected, under the same
  number, left the router as it was. Every build has a stamp of its contents now.
* **A repair that did harm.** On a router whose processor was full, restarting the DNS service took longer than the 15 s we
  allowed for it. The restart was cut off after the stop and before the start, and the home was left without name lookups and
  addresses. A service script is never cut off now, and a service that is just starting gets its time
  (`systemsim/openwrt-one/repair_check.py`, on a quiet router and on a full one).
* **An emulated router told the wrong story in seconds.** "Send packets in groups" looked a third faster on the emulated ARM
  router. Counting instructions instead showed that it cost more with CAKE queues, and up to 2 ms of delay. It was taken out.
* **Things that grow for as long as something runs**: the event log on disk, the list of ended boosts, and the operator's database,
  which had 974 MB after four hours with 240 simulated homes. Every list and every table now has a limit
  (`tests/test_long_run.py`).

## The earlier sets

* `results/` (October, 160 runs, an earlier engine): a lab whose kernel had neither CAKE nor `fq_codel`, so its "static QoS" is
  weaker than SQM and its absolute numbers cannot be compared with the ones above. It is still the only set with the **rule
  classifier as an arm of its own**: rules take adaptive video for downloads, and with the model TV rebuffering fell from 18 to
  3 s after a drop, TV bitrate rose from 7.4 to 12.4 Mbit/s, and slow pages from 142 to 76 ms; the rules had the lower game
  delay (27 against 45 ms).
* `results-india_ftth_evening/` (October): the first version of the city evening, on the same kernel without CAKE.
* `results-ablation/` (November): the outcome controller on and off; no significant difference in two scenarios.

## Classifier (held-out sessions, `docs/CLASSIFIER_REPORT.md`)

- Scheduling-class accuracy: hybrid (ML when confident, rules otherwise) 0.987 vs the rule baseline 0.703.
- Bulk flows reach the right class in a median of 0.46 s, instead of 6.3 s with the rules' 5-second bulk timer.
  Streaming flows are in the right class 99 % of their lifetime, vs 40 % with rules.
- Conformal coverage is 0.945 for a 0.90 target; the abstain rate is 4.4 %.
- Caveat: training and testing both use emulated traffic. Expect lower accuracy on real homes.
