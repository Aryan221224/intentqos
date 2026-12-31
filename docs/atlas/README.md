# IntentQoS 2.1.0 in drawings

153 drawings: 25 of the architecture, 53 flows, 22 state and sequence diagrams, 15 other diagrams, 31 graphs and 7 posters. Each was checked against the code; under it are the files it was read from.

**Emulation, not hardware.** Everything measured here comes from emulation: a real Linux kernel, the real programs, an emulated line and emulated devices. Version 2.1 has not run on the physical router yet; the one afternoon on the physical router (9 December 2026) was with the version of that day and is marked so.

| Colour of a box | Meaning |
|---|---|
| teal | it looks: counting, probing |
| violet | it understands: which app, whose delay |
| blue | it decides |
| amber | it guards |
| green | it acts |
| grey | it tells |
| yellow | something is kept |
| red | a problem or a limit |
| dark blue | the heart of the matter |
| dashed border | not part of IntentQoS |

## Start here

**T1. The whole thing on one picture**

![IntentQoS at a glance](T01_intentqos_at_a_glance.svg)

**A1. The parts and who talks to whom**

![Whole system: home, operator and household app](A01_whole_system_home_operator_and_household_app.svg)

**E3. How a queue tells the line's speed**

![How a queue tells the speed of the line](E03_how_a_queue_tells_the_speed_of_the_line.svg)

**G2. The seven lanes in the kernel**

![Seven lanes in the kernel](G02_seven_lanes_in_the_kernel.svg)

**T3. A falling line, second by second**

![The line falls to a fifth. What happens next](T03_the_line_falls_to_a_fifth_what_happens_next.svg)

**R1. Every result on one page**

![The whole comparison on one page](R01_the_whole_comparison_on_one_page.svg)

**P5. What has been tried where**

![What is proven, and where](P05_what_is_proven_and_where.svg)

**P4. Where it stands among other products**

![Where it sits beside the operator's platforms](P04_where_it_sits_beside_the_operator_s_platforms.svg)

## All drawings

<details><summary><b>A. System architecture</b> (7)</summary>

The whole system from the household to the operator, and the engine from the inside.

### A1. Whole system: home, operator and household app

The three tiers, what runs in each, and the protocol on every link between them.

![Whole system: home, operator and household app](A01_whole_system_home_operator_and_household_app.svg)

Read from `docs/ARCHITECTURE.md`, `intentqos/daemon.py`, `intentqos/agent.py`, `controller/server.py`.

### A2. Inside the engine: every module by the job it does

The modules of the engine, in the order data flows through them. Dark titles are files in intentqos/.

![Inside the engine: every module by the job it does](A02_inside_the_engine_every_module_by_the_job_it_does.svg)

Read from `docs/MODULES.md`, `intentqos/*.py`.

### A3. On the router: processes, files and who may do what

What runs where, what each process writes, and which files live in RAM and which in flash.

![On the router: processes, files and who may do what](A03_on_the_router_processes_files_and_who_may_do_what.svg)

Read from `router/openwrt/files/intentqos.init`, `intentqos/uciconf.py`, `router/kit/install.sh`, `intentqos/trial.sh`.

### A4. What stays at home and what leaves it

Every kind of data, how far it travels, and who has to agree.

![What stays at home and what leaves it](A04_what_stays_at_home_and_what_leaves_it.svg)

Read from `intentqos/agent.py`, `intentqos/remote.py`, `intentqos/privagg.py`, `docs/SECURITY.md`.

### A5. Three ways to run it

The same code on a real router with the home kit, on one laptop as a lab, and in an operator's data centre.

![Three ways to run it](A05_three_ways_to_run_it.svg)

Read from `docs/ARCHITECTURE.md`, `docs/KIT.md`, `scripts/stack.sh`.

### A6. Repository map

Every top-level part of the code base and what it contains.

![Repository map](A06_repository_map.svg)

Read from `README.md`.

### A7. What 2.1 adds to 2.0

The parts that were there in version 2.0, and what each of them can do now.

![What 2.1 adds to 2.0](A07_what_2_1_adds_to_2_0.svg)

Read from `docs/INNOVATIONS.md`, `docs/MODULES.md`.

</details>

<details><summary><b>B. Engine runtime</b> (4)</summary>

What runs when, and what it costs.

### B1. One look, from counters to kernel

What the engine does five times a second, what it adds every half second, and where a change can be stopped.

![One look, from counters to kernel](B01_one_look_from_counters_to_kernel.svg)

Read from `intentqos/daemon.py`.

### B2. How often everything runs

From a hundredth of a second to a day. The faster a thing can change, the more often it is looked at.

![How often everything runs](B02_how_often_everything_runs.svg)

Read from `intentqos/config.py`, `intentqos/daemon.py`, `intentqos/care.py`, `intentqos/failover.py`, `intentqos/agent.py`.

### B3. A quiet home costs next to nothing

When nobody has used the line for five seconds the engine rests: it looks once a second and wakes with the first packets.

![A quiet home costs next to nothing](B03_a_quiet_home_costs_next_to_nothing.svg)

Read from `intentqos/daemon.py`, `intentqos/estimator.py`.

### B4. Where the processor time goes

What a packet and a second cost, and which ideas brought it down.

![Where the processor time goes](B04_where_the_processor_time_goes.svg)

Read from `docs/ROUTER_PROFILE.md`, `docs/FINDINGS.md`, `systemsim/openwrt-one/shaper_cpu.py`.

</details>

<details><summary><b>C. Sense: from packets to devices</b> (8)</summary>

How packets become connections, and connections become devices, without reading what is inside.

### C1. Three ways to count, one table of connections

Development, router and kernel all fill the same table with the same numbers. None of them reads what is inside a packet.

![Three ways to count, one table of connections](C01_three_ways_to_count_one_table_of_connections.svg)

Read from `intentqos/capture.py`, `router/iq-capture.c`, `router/iq-flow.bpf.c`, `tests/test_kernel_engine.py`.

### C2. Counting moves into the kernel, and back if it must

The new counter runs next to the old one first. It gets the job only after it has seen the same traffic.

![Counting moves into the kernel, and back if it must](C02_counting_moves_into_the_kernel_and_back_if_it_must.svg)

Read from `intentqos/capture.py`, `tests/test_capture_helper.py`.

### C3. Where the counter sits in the kernel

Uploads are counted when they enter a home port, downloads when they leave it, after our own queue. So the delay inside the home is measured without our queue.

![Where the counter sits in the kernel](C03_where_the_counter_sits_in_the_kernel.svg)

Read from `router/iq-flow.bpf.c`, `router/iq-capture.c`, `intentqos/enforce.py`.

### C4. Finding the real header of an IPv6 packet

IPv6 packets can carry extra headers in front of TCP or UDP. The Python, C and kernel counters walk them in exactly the same way.

![Finding the real header of an IPv6 packet](C04_finding_the_real_header_of_an_ipv6_packet.svg)

Read from `intentqos/capture.py`, `router/iq-capture.c`, `router/iq-flow.bpf.c`.

### C5. One device, many addresses

A laptop has one IPv4 address and several IPv6 addresses that change every day. A boost, a name or a pause must cover all of them.

![One device, many addresses](C05_one_device_many_addresses.svg)

Read from `intentqos/neighbours.py`, `tests/test_dualstack.py`.

### C6. The provider changes the home's IPv6 range

The range comes from the provider while the router runs and can change at every reconnect. The engine follows it.

![The provider changes the home's IPv6 range](C06_the_provider_changes_the_home_s_ipv6_range.svg)

Read from `intentqos/daemon.py`, `intentqos/neighbours.py`.

### C7. Life of a connection and its label

From the first packet to the last, and why a label does not jump back and forth.

![Life of a connection and its label](C07_life_of_a_connection_and_its_label.svg)

Read from `intentqos/capture.py`, `intentqos/classifier.py`.

### C8. What kind of device, and is anybody home?

Everything is worked out on the router from what devices say of themselves when they join.

![What kind of device, and is anybody home?](C08_what_kind_of_device_and_is_anybody_home.svg)

Read from `intentqos/identity.py`, `intentqos/people.py`, `router/kit/files/etc/hotplug.d/dhcp/90-intentqos`.

</details>

<details><summary><b>D. Understand: which app is this?</b> (6)</summary>

A name for every connection, from sizes, timing and direction, corrected by what the rest of the device is doing.

### D1. 27 numbers from size, timing and direction

What the model sees of a connection. Ports and addresses are left out on purpose, so it cannot learn our test network by heart.

![27 numbers from size, timing and direction](D01_27_numbers_from_size_timing_and_direction.svg)

Read from `intentqos/features.py`, `intentqos/classifier.py`, `models/flowclf.iqm`.

### D2. Who decides the label: the first that is sure

The model may say "I do not know". Then others are asked, in this order.

![Who decides the label: the first that is sure](D02_who_decides_the_label_the_first_that_is_sure.svg)

Read from `intentqos/classifier.py`, `intentqos/weaklabels.py`.

### D3. The rest of the device settles it

One connection alone can mislead. These rules look at everything the device does before a label decides anything.

![The rest of the device settles it](D03_the_rest_of_the_device_settles_it.svg)

Read from `intentqos/context.py`, `tests/test_context.py`.

### D4. How an app gets its name

"Zoom" or "Netflix" instead of "video call" or "film": by who owns the server's address. No names, no web addresses and no DNS questions are read.

![How an app gets its name](D04_how_an_app_gets_its_name.svg)

Read from `intentqos/apps.py`, `scripts/build_apps.py`, `models/apps.json`.

### D5. How the model is made and shipped

Trained on traffic we made ourselves, so every label is true. Checked on sessions it has never seen, signed, rolled out in stages.

![How the model is made and shipped](D05_how_the_model_is_made_and_shipped.svg)

Read from `ml/gen_dataset.py`, `ml/train.py`, `ml/export_model.py`, `ml/eval_drift.py`, `controller/core.py`.

### D6. When the home no longer fits the model

The router notices by itself that it has become unsure, falls back to careful answers, and asks for a better model.

![When the home no longer fits the model](D06_when_the_home_no_longer_fits_the_model.svg)

Read from `intentqos/classifier.py`, `controller/core.py`, `docs/drift_eval.json`.

</details>

<details><summary><b>E. Decide: how fast is the line?</b> (10)</summary>

The estimator finds the line's real speed from delay alone, five times a second, in both directions, without a speed test.

### E1. One look at one direction: the first yes wins

The questions the estimator asks in this order, five times a second, for downloads and uploads alike.

![One look at one direction: the first yes wins](E01_one_look_at_one_direction_the_first_yes_wins.svg)

Read from `intentqos/estimator.py`.

### E2. What counts as a queue

Five different ways to notice one, because a queue looks different on a busy line, a quiet line, while looking for more, and when the line falls.

![What counts as a queue](E02_what_counts_as_a_queue.svg)

Read from `intentqos/estimator.py`, `intentqos/config.py`, `tests/test_bursts.py`.

### E3. How a queue tells the speed of the line

The core idea: no speed test. The queue that hurts is also the measuring instrument.

![How a queue tells the speed of the line](E03_how_a_queue_tells_the_speed_of_the_line.svg)

Read from `intentqos/estimator.py`, `docs/INNOVATIONS.md`.

### E4. Looking for more, without hurting anybody

After a queue the estimator knows the line's speed. It asks again, but less often each time the answer is the same.

![Looking for more, without hurting anybody](E04_looking_for_more_without_hurting_anybody.svg)

Read from `intentqos/estimator.py`, `intentqos/config.py`.

### E5. Whose delay is it?

A late answer can come from our own queue, from the neighbours, from a longer way, or from the router itself. What arrives in the same moment tells them apart.

![Whose delay is it?](E05_whose_delay_is_it.svg)

Read from `intentqos/estimator.py`, `tests/test_others_delay.py`, `tests/test_bursts.py`.

### E6. Did the line fall, or did it only stand still?

A shared Wi-Fi or a mobile network stops for a tenth of a second several times a minute. That looks like a line that has fallen.

![Did the line fall, or did it only stand still?](E06_did_the_line_fall_or_did_it_only_stand_still.svg)

Read from `intentqos/estimator.py`, `tests/test_unsteady_line.py`.

### E7. When only round trips are known, one direction after the other

Many networks answer no timestamps. Then a late answer may have waited on the way up or on the way down.

![When only round trips are known, one direction after the other](E07_when_only_round_trips_are_known_one_direction_after_the_othe.svg)

Read from `intentqos/estimator.py`, `tests/test_round_trips.py`.

### E8. Who can tell us the delay? Four ways to ask

Not every network answers pings. The router tries the best question first and falls back until somebody answers.

![Who can tell us the delay? Four ways to ask](E08_who_can_tell_us_the_delay_four_ways_to_ask.svg)

Read from `intentqos/estimator.py`, `router/iq-capture.c`, `tests/test_prober.py`.

### E9. The states each direction can be in

The word the console shows for downloads and uploads, and what leads from one to the next.

![The states each direction can be in](E09_the_states_each_direction_can_be_in.svg)

Read from `intentqos/estimator.py`, `intentqos/daemon.py`.

### E10. What it remembers of every line

The fibre, the phone's 4G and every other gateway keep their own numbers, so nothing has to be learned twice.

![What it remembers of every line](E10_what_it_remembers_of_every_line.svg)

Read from `intentqos/estimator.py`, `intentqos/daemon.py`.

</details>

<details><summary><b>F. Decide: who gets how much?</b> (10)</summary>

The line is shared by what each app needs, not by who opens the most connections. Every step is bounded, explained and can be taken back.

### F1. What each app needs to work well

A measured speed is a bad guide exactly when it matters: on a full line a call lowers its picture and looks satisfied. So each kind of app has a need of its own.

![What each app needs to work well](F01_what_each_app_needs_to_work_well.svg)

Read from `intentqos/needs.py`, `tests/test_needs.py`.

### F2. Sharing a 40 Mbit/s line, step by step

Computed with the router's own code for one evening: a video call, a game, a TV, two phones on web pages, one large download.

![Sharing a 40 Mbit/s line, step by step](F02_sharing_a_40_mbit_s_line_step_by_step.svg)

Read from `intentqos/policy.py`, `intentqos/needs.py`.

### F3. The shield: no plan reaches the kernel unchecked

Whatever the policy, a model or an operator asks for, these limits hold.

![The shield: no plan reaches the kernel unchecked](F03_the_shield_no_plan_reaches_the_kernel_unchecked.svg)

Read from `intentqos/policy.py`, `intentqos/daemon.py`.

### F4. Life of a boost

"Keep my interview smooth for 45 minutes." A boost is lent for a time and always ends by itself.

![Life of a boost](F04_life_of_a_boost.svg)

Read from `intentqos/intents.py`, `intentqos/daemon.py`, `tests/test_modules.py`.

### F5. May it have the boost? Who gets how much?

All boosts together may take 60 % of the line. When they want more, they share it fairly instead of the loudest winning.

![May it have the boost? Who gets how much?](F05_may_it_have_the_boost_who_gets_how_much.svg)

Read from `intentqos/intents.py`.

### F6. Steering by how well the apps work

Every 2 seconds the engine asks of nine ways to share: which would serve the running apps best? A plan that would spoil a call is never applied.

![Steering by how well the apps work](F06_steering_by_how_well_the_apps_work.svg)

Read from `intentqos/outcome.py`, `intentqos/deltaq.py`, `intentqos/qoo.py`.

### F7. A trial copy of the home

Before a boost, a mode, an operator's setting or a slower line takes effect, it is tried on a copy of the home as it is now.

![A trial copy of the home](F07_a_trial_copy_of_the_home.svg)

Read from `intentqos/twin.py`, `tests/test_twin_ready.py`.

### F8. "Will it work right now?"

A plain answer before somebody joins a call, starts a game or presses play, in English and Hindi.

!["Will it work right now?"](F08_will_it_work_right_now.svg)

Read from `intentqos/ready.py`, `tests/test_twin_ready.py`.

### F9. Asking in plain words, and being offered help

A sentence only drafts a boost. Nothing it says can get around the checks.

![Asking in plain words, and being offered help](F09_asking_in_plain_words_and_being_offered_help.svg)

Read from `intentqos/nlintent.py`, `intentqos/offers.py`, `tests/test_innovations_fleet.py`.

### F10. What a boost can cover

One device, one person with all their devices, or one kind of app in the whole home.

![What a boost can cover](F10_what_a_boost_can_cover.svg)

Read from `intentqos/intents.py`, `intentqos/console.py`, `intentqos/people.py`.

</details>

<details><summary><b>G. Act: queues in the kernel</b> (9)</summary>

The engine never touches a packet. It tells the Linux kernel which lane each connection belongs to and how fast each lane may go.

### G1. Why shaping at home works

The slowest place on the way holds the queue. We make the router slightly slower than the line, so the queue moves to where we can order it.

![Why shaping at home works](G01_why_shaping_at_home_works.svg)

Read from `intentqos/enforce.py`, `docs/ARCHITECTURE.md`.

### G2. Seven lanes in the kernel

One tree for downloads (on the home side) and one for uploads (on the internet side). Built from parts that every OpenWrt has.

![Seven lanes in the kernel](G02_seven_lanes_in_the_kernel.svg)

Read from `intentqos/enforce.py`, `tests/test_enforce_rules.py`.

### G3. How a packet finds its lane

Two look-ups in a table instead of a list of rules. About 700 instructions a packet; the first version with this table took 2,100.

![How a packet finds its lane](G03_how_a_packet_finds_its_lane.svg)

Read from `intentqos/enforce.py`, `systemsim/openwrt-one/instructions.py`.

### G4. The way of one packet

A picture of a video call on its way to a laptop, from the provider to the Wi-Fi.

![The way of one packet](G04_the_way_of_one_packet.svg)

Read from `intentqos/enforce.py`, `router/iq-flow.bpf.c`, `intentqos/airwaves.py`.

### G5. A lane for apps with very low delay (L4S)

New senders ask to be told of a queue after 1 ms instead of losing packets at 5. They get their own lane and their own signal.

![A lane for apps with very low delay (L4S)](G05_a_lane_for_apps_with_very_low_delay_l4s.svg)

Read from `intentqos/enforce.py`, `testbed/l4scheck.py`.

### G6. Every change can be undone

A change is written in one piece, read back and compared. If anything is wrong, the last good state comes back.

![Every change can be undone](G06_every_change_can_be_undone.svg)

Read from `intentqos/enforce.py`, `intentqos/watchdog.py`.

### G7. Why slow lines need small parcels

Network cards hand over packets in parcels of up to 64 kB. Good for the processor, bad for a call that waits behind one.

![Why slow lines need small parcels](G07_why_slow_lines_need_small_parcels.svg)

Read from `intentqos/enforce.py`.

### G8. How long a packet may wait, by lane

Too short and a sender loses packets for nothing, too long and everybody waits. The limits follow the line's speed and the number of connections.

![How long a packet may wait, by lane](G08_how_long_a_packet_may_wait_by_lane.svg)

Read from `intentqos/enforce.py`, `tests/test_enforce_rules.py`.

### G9. One plan, three kinds of kernel

The router's kernel decides which building blocks are used. The engine asks the kernel itself, it does not look at version numbers.

![One plan, three kinds of kernel](G09_one_plan_three_kinds_of_kernel.svg)

Read from `intentqos/enforce.py`.

</details>

<details><summary><b>H. Guard: nothing may go wrong for long</b> (8)</summary>

Every part can fail. For each failure there is somebody who notices, and a safe state to fall back to. And nobody from outside gets in.

### H1. What fails, who notices, what happens

Seven nets below each other. The last one is an ordinary router without us.

![What fails, who notices, what happens](H01_what_fails_who_notices_what_happens.svg)

Read from `intentqos/watchdog.py`, `intentqos/enforce.py`, `intentqos/capture.py`, `intentqos/estimator.py`.

### H2. The watchdog: a second, simple program

It does not trust the engine. It only looks at the time of a small file, and it can put the home into a safe state by itself.

![The watchdog: a second, simple program](H02_the_watchdog_a_second_simple_program.svg)

Read from `intentqos/watchdog.py`, `tests/test_failover_estimator.py`.

### H3. Opening the router's page without sending the key

The page is plain HTTP, as on most routers. Whoever listens on the home network learns nothing he could use.

![Opening the router's page without sending the key](H03_opening_the_router_s_page_without_sending_the_key.svg)

Read from `intentqos/apiauth.py`, `intentqos/api.py`, `docs/SECURITY.md`.

### H4. Pairing with six digits, even with a spy on the network

At first contact the program does not know the console yet. A fake console must not be able to learn the PIN.

![Pairing with six digits, even with a spy on the network](H04_pairing_with_six_digits_even_with_a_spy_on_the_network.svg)

Read from `intentqos/srp.py`, `kit/srp.go`, `kit/pair.go`, `controller/kit.py`.

### H5. An order from the operator, checked before anything happens

One instruction can change thousands of routers. So whatever changes settings, software or services is signed, and works for one router, once, for a short time.

![An order from the operator, checked before anything happens](H05_an_order_from_the_operator_checked_before_anything_happens.svg)

Read from `intentqos/release.py`, `intentqos/remote.py`, `intentqos/ed25519.py`.

### H6. Eighteen checks, all held

What another device at home could try, run against the emulated router and the console that the kit had set up.

![Eighteen checks, all held](H06_eighteen_checks_all_held.svg)

Read from `scripts/security_check.py`, `docs/test-results/security-check.txt`.

### H7. Guard against networks run by criminals

A hijacked camera is found without looking into anybody's traffic: only the address it talks to is compared. Off until somebody switches it on.

![Guard against networks run by criminals](H07_guard_against_networks_run_by_criminals.svg)

Read from `intentqos/guard.py`, `tests/test_guard.py`.

### H8. A setting that could lock everybody out

A typing mistake in the Wi-Fi password is undone by itself after three minutes.

![A setting that could lock everybody out](H08_a_setting_that_could_lock_everybody_out.svg)

Read from `intentqos/airwaves.py`, `systemsim/openwrt-one/wifi_check.py`.

</details>

<details><summary><b>I. How it feels: experience and Wi-Fi</b> (7)</summary>

Not megabits but "is the call good?". Measured from packet headers for every app, and the last metres through the air looked after as well.

### I1. How well does this app work? Read from headers

What a call, a film or a page feels like, worked out from times and sizes alone.

![How well does this app work? Read from headers](I01_how_well_does_this_app_work_read_from_headers.svg)

Read from `intentqos/experience.py`, `intentqos/qoo.py`, `tests/test_innovations.py`.

### I2. Quality of Outcome: a score with a meaning

RFC 10084. For each app two values are known: where it is perfect and where it becomes useless. In between the score falls in a straight line.

![Quality of Outcome: a score with a meaning](I02_quality_of_outcome_a_score_with_a_meaning.svg)

Read from `intentqos/qoo.py`, `intentqos/config.py`.

### I3. Home, line or provider?

The question of every support call, answered by the router without a test and without sending anything.

![Home, line or provider?](I03_home_line_or_provider.svg)

Read from `intentqos/wifi.py`, `intentqos/experience.py`, `controller/core.py`.

### I4. Delays that add up

Three parts of the way are measured apart. Because distributions can be added, the router can say beforehand what a change will do.

![Delays that add up](I04_delays_that_add_up.svg)

Read from `intentqos/deltaq.py`, `intentqos/outcome.py`.

### I5. Leaving a crowded Wi-Fi channel, and coming back if it was wrong

The radio counts how much of the air the neighbours use. Moving is easy; the test afterwards is what makes it safe.

![Leaving a crowded Wi-Fi channel, and coming back if it was wrong](I05_leaving_a_crowded_wi_fi_channel_and_coming_back_if_it_was_wr.svg)

Read from `intentqos/airwaves.py`, `systemsim/openwrt-one/wifi_check.py`.

### I6. Turns in the air

One slow laptop at the edge of the garden can take most of the air. The router gives turns, not packets, and more of them to a call.

![Turns in the air](I06_turns_in_the_air.svg)

Read from `intentqos/airwaves.py`.

### I7. The mark that survives into the air

Wi-Fi has four lanes of its own. Without a map, voice marked EF would land in the video lane.

![The mark that survives into the air](I07_the_mark_that_survives_into_the_air.svg)

Read from `intentqos/wifi.py`, `intentqos/enforce.py`.

</details>

<details><summary><b>J. Home doctor: finds it, repairs it, says so</b> (6)</summary>

Most calls to a provider's help desk are small faults. The router looks for them every ten seconds and repairs what it can, gentlest step first.

### J1. Thirteen faults and what is done about them

Each repair uses OpenWrt's own service scripts and changes no saved setting. When the steps are used up, a person is told what to do, in English and Hindi.

![Thirteen faults and what is done about them](J01_thirteen_faults_and_what_is_done_about_them.svg)

Read from `intentqos/healer.py`, `intentqos/care.py`, `tests/test_care.py`.

### J2. One repair, step by step

Never in the middle of a call, never cut off half-way, and always looked at again afterwards.

![One repair, step by step](J02_one_repair_step_by_step.svg)

Read from `intentqos/healer.py`, `intentqos/vitals.py`, `systemsim/openwrt-one/repair_check.py`.

### J3. "Why was my call bad this morning?"

The router keeps one row a minute for a day, in memory only. For each bad minute the first cause that fits is named, as a technician would do it.

!["Why was my call bad this morning?"](J03_why_was_my_call_bad_this_morning.svg)

Read from `intentqos/insights.py`, `tests/test_insights.py`.

### J4. Plain questions, answered on the router

No language model, no cloud. It answers from its own measurements, and says so when it does not understand.

![Plain questions, answered on the router](J04_plain_questions_answered_on_the_router.svg)

Read from `intentqos/questions.py`, `tests/test_questions.py`.

### J5. New software: tried, not trusted

A new version has to answer and really shape traffic three times in a row. Otherwise the old one comes back by itself.

![New software: tried, not trusted](J05_new_software_tried_not_trusted.svg)

Read from `intentqos/trial.sh`, `intentqos/remote.py`, `systemsim/openwrt-one/update_check.py`.

### J6. Remote help, with the household in charge

What the operator can do in a home, and what the home lets out.

![Remote help, with the household in charge](J06_remote_help_with_the_household_in_charge.svg)

Read from `intentqos/agent.py`, `intentqos/remote.py`, `controller/core.py`, `docs/AGENT_PROTOCOL.md`.

</details>

<details><summary><b>K. Backup line: from fibre to 4G and back</b> (4)</summary>

An ordinary Android phone on the router's USB port keeps the home online. The hard part is not the switch but the speed afterwards.

### K1. When is a line dead?

Too fast and one lost packet sends the home to 4G; too slow and the call is over.

![When is a line dead?](K01_when_is_a_line_dead.svg)

Read from `intentqos/failover.py`, `tests/test_failover.py`.

### K2. The switch, second by second

A download runs, somebody is in a call, and the provider's network goes away behind a working cable.

![The switch, second by second](K02_the_switch_second_by_second.svg)

Read from `intentqos/failover.py`, `intentqos/daemon.py`, `docs/test-results/openwrt-one-checks.txt`.

### K3. Why the first speed on 4G matters most

A phone's radio stores seconds of data. Start too fast and a call waits behind it, and nothing can take that back.

![Why the first speed on 4G matters most](K03_why_the_first_speed_on_4g_matters_most.svg)

Read from `intentqos/config.py`, `intentqos/estimator.py`, `systemsim/openwrt-one/failover_check.py`.

### K4. What the phone needs, and what happens when it does not work

No SIM in the router, no app on the phone. Only a USB cable and one switch in the phone's settings.

![What the phone needs, and what happens when it does not work](K04_what_the_phone_needs_and_what_happens_when_it_does_not_work.svg)

Read from `router/kit/install.sh`, `router/kit/files/etc/hotplug.d/net/30-intentqos-4g`, `intentqos/healer.py`.

</details>

<details><summary><b>L. Operator: many homes, one console</b> (9)</summary>

What a provider sees and can do. The homes work without it; the console only adds the view over all of them.

### L1. Inside the operator's controller

One Python service with a database, four kinds of visitors, and nothing the homes depend on.

![Inside the operator's controller](L01_inside_the_operator_s_controller.svg)

Read from `controller/server.py`, `controller/core.py`, `controller/db.py`, `docs/CONTROLLER.md`.

### L2. How a router talks to the operator

The router always calls, never the other way round: no open port, works behind any provider's address translation.

![How a router talks to the operator](L02_how_a_router_talks_to_the_operator.svg)

Read from `intentqos/agent.py`, `docs/AGENT_PROTOCOL.md`.

### L3. From a bad report to an incident

One home with a problem is a support case. A quarter of the homes on one piece of equipment at the same time is a fault in the network.

![From a bad report to an incident](L03_from_a_bad_report_to_an_incident.svg)

Read from `controller/core.py`, `tests/test_router_and_controller.py`.

### L4. An update for thousands of homes that stops by itself

A few homes first. The guard looks again and again, with a test that stays honest however often it is asked.

![An update for thousands of homes that stops by itself](L04_an_update_for_thousands_of_homes_that_stops_by_itself.svg)

Read from `controller/core.py`, `controller/seqtest.py`.

### L5. Did it really help?

Before and after proves nothing: the whole network may have had a better week. So each changed home is compared with the homes most like it that were not changed.

![Did it really help?](L05_did_it_really_help.svg)

Read from `controller/impact.py`, `tests/test_impact.py`.

### L6. Counting poor calls without knowing whose

Each home cuts its numbers into two random halves for two parties. Only the sum over many homes means anything.

![Counting poor calls without knowing whose](L06_counting_poor_calls_without_knowing_whose.svg)

Read from `intentqos/privagg.py`, `controller/privagg.py`.

### L7. One call that reaches the home and the access network

An exam provider asks for a good connection for one student, in the words of the mobile industry's CAMARA interface.

![One call that reaches the home and the access network](L07_one_call_that_reaches_the_home_and_the_access_network.svg)

Read from `controller/camara_nb.py`, `intentqos/camara.py`.

### L8. Speaking the operators' own language: TR-369

Large operators manage homes over USP. IntentQoS registers with the agent that is already in the gateway, instead of bringing its own.

![Speaking the operators' own language: TR-369](L08_speaking_the_operators_own_language_tr_369.svg)

Read from `intentqos/uspsvc.py`, `intentqos/usp.py`, `systemsim/usp/check.py`.

### L9. What the home knows helps the provider's own shaper

A shaper at the provider's edge (LibreQoS) keeps delay low only if it knows the real speed of each line. The router at home measures it.

![What the home knows helps the provider's own shaper](L09_what_the_home_knows_helps_the_provider_s_own_shaper.svg)

Read from `controller/core.py`.

</details>

<details><summary><b>M. App and home kit</b> (8)</summary>

What people touch: an app for the household, and programs that set everything up with one double-click.

### M1. The household's app

What it shows, what it can do, and where each answer comes from. In English and Hindi, as a web app on any phone.

![The household's app](M01_the_household_s_app.svg)

Read from `controller/web/app.html`, `docs/CONSUMER_APP.md`.

### M2. The home kit: programs and ports

One program per task, in one file each, for Windows and Linux. They find each other on the home network by themselves.

![The home kit: programs and ports](M02_the_home_kit_programs_and_ports.svg)

Read from `kit/main.go`, `controller/kit.py`, `docs/KIT.md`.

### M3. One double-click, from a router out of the box to the report

What happens in which order, with the times measured on the emulated OpenWrt One. Nobody types or presses anything after the double-click.

![One double-click, from a router out of the box to the report](M03_one_double_click_from_a_router_out_of_the_box_to_the_report.svg)

Read from `kit/start.go`, `docs/test-results/openwrt-one-checks.txt`.

### M4. Router Setup: what it finds and repairs on the way

A new router often cannot be used as it is. These are the obstacles the program removes by itself.

![Router Setup: what it finds and repairs on the way](M04_router_setup_what_it_finds_and_repairs_on_the_way.svg)

Read from `kit/router.go`, `kit/firmware.go`, `router/kit/install.sh`.

### M5. What the installer does on the router

Eleven steps, each can be run again, and all of them can be taken back.

![What the installer does on the router](M05_what_the_installer_does_on_the_router.svg)

Read from `router/kit/install.sh`, `router/kit/files/usr/lib/intentqos/uninstall.sh`.

### M6. The Test Kit: off, then on, on your own line

Each test runs twice on the same line, a minute apart, so the difference is ours and not the evening's.

![The Test Kit: off, then on, on your own line](M06_the_test_kit_off_then_on_on_your_own_line.svg)

Read from `kit/testkit.go`, `kit/testkit_metrics.go`.

### M7. An old firmware is replaced, safely

Early OpenWrt One routers were sold with a test version whose packages no longer exist. One question, about four minutes.

![An old firmware is replaced, safely](M07_an_old_firmware_is_replaced_safely.svg)

Read from `kit/firmware.go`.

### M8. The bench: every device, port and cable

What is plugged in where for the tests and the video.

![The bench: every device, port and cable](M08_the_bench_every_device_port_and_cable.svg)

Read from `docs/BENCH_SETUP.md`, `docs/img/bench-wiring.png`.

</details>

<details><summary><b>N. Proof: how it is tested</b> (8)</summary>

Everything claimed is measured by a program that anybody can run again. It is emulation, and it says so.

### N1. The test network: a home, a line and the internet on one computer

Four network spaces of one Linux kernel. The engine runs unchanged in the second one.

![The test network: a home, a line and the internet on one computer](N01_the_test_network_a_home_a_line_and_the_internet_on_one_compu.svg)

Read from `testbed/testbed.py`, `testbed/accessemu.c`, `testbed/profiles/india_ftth_evening.json`.

### N2. One run, from a number to a line in the report

The same seed gives every arm the same evening: the same call, the same download at the same second, the same fall of the line.

![One run, from a number to a line in the report](N02_one_run_from_a_number_to_a_line_in_the_report.svg)

Read from `testbed/run_eval.py`, `testbed/runner.py`, `testbed/analysis.py`, `testbed/report.py`.

### N3. A kernel in its own time

On a busy computer an emulated line would falter and every result with it. So the kernel runs in virtual time: a second there takes as long as it needs here.

![A kernel in its own time](N03_a_kernel_in_its_own_time.svg)

Read from `systemsim/uml/build.sh`, `systemsim/uml/run.sh`.

### N4. An OpenWrt One without the board

The official OpenWrt image for ARM in an emulator, set up as the router arrives in its box: no password, Wi-Fi off, the wrong addresses.

![An OpenWrt One without the board](N04_an_openwrt_one_without_the_board.svg)

Read from `systemsim/openwrt-one/rig.sh`, `systemsim/openwrt-one/run_full.sh`.

### N5. Eleven evenings

What happens in each scenario, and what is looked at.

![Eleven evenings](N05_eleven_evenings.svg)

Read from `testbed/scenarios.py`.

### N6. Measured against others on the same line

Four opponents, each set up the way its own guide recommends.

![Measured against others on the same line](N06_measured_against_others_on_the_same_line.svg)

Read from `testbed/rivals.py`, `testbed/report.py`.

### N7. What every change has to pass

Run on GitHub at every change, and by hand on the emulated router before a delivery.

![What every change has to pass](N07_what_every_change_has_to_pass.svg)

Read from `.github/workflows/ci.yml`, `Makefile`.

### N8. From claim to evidence

For each sentence on the slides: the program that measured it and the file with the numbers.

![From claim to evidence](N08_from_claim_to_evidence.svg)

Read from `results-2.1/REPORT.md`, `docs/FINDINGS.md`, `docs/test-results/`.

</details>

<details><summary><b>O. Data and interfaces</b> (5)</summary>

What is kept, where, for how long, and how other systems reach it.

### O1. What is kept on the router, and where

Flash memory wears out and remembers too much. So most things live in RAM and are gone after a restart.

![What is kept on the router, and where](O01_what_is_kept_on_the_router_and_where.svg)

Read from `intentqos/uciconf.py`, `intentqos/insights.py`, `docs/ROUTER_PROFILE.md`.

### O2. One report to the operator, field by field

Sent every 15 seconds. What is in it depends on what the household allows.

![One report to the operator, field by field](O02_one_report_to_the_operator_field_by_field.svg)

Read from `intentqos/agent.py`, `docs/AGENT_PROTOCOL.md`.

### O3. The operator's database

26 tables around two things: the home (subscriber) and its router (gateway).

![The operator's database](O03_the_operator_s_database.svg)

Read from `controller/db.py`.

### O4. The router's own interface

More than forty calls, all but two of them signed. The page on the router, the app, the kit and the operator use the same ones.

![The router's own interface](O04_the_router_s_own_interface.svg)

Read from `intentqos/api.py`.

### O5. How other systems connect to the operator's controller

Five doors, each with its own key and its own rights.

![How other systems connect to the operator's controller](O05_how_other_systems_connect_to_the_operator_s_controller.svg)

Read from `controller/server.py`, `docs/CONTROLLER.md`.

</details>

<details><summary><b>P. Ideas, sources and the way ahead</b> (6)</summary>

What is new, what was learned from others, what is proven and what is not.

### P1. What the case study asks, and where the answer is

Tata Elxsi TELIPORT Season 4, Case Study 3: an adaptive QoS engine for mixed home broadband traffic.

![What the case study asks, and where the answer is](P01_what_the_case_study_asks_and_where_the_answer_is.svg)

Read from `docs/JUDGES.md`, `results-2.1/REPORT.md`.

### P2. Ten ideas of our own

Each can be seen in the code and in a test. Everything borrowed is listed on the next plate.

![Ten ideas of our own](P02_ten_ideas_of_our_own.svg)

Read from `docs/INNOVATIONS.md`.

### P3. Where ideas came from

We looked at what products and research do well, and built it anew on the router. No code was copied.

![Where ideas came from](P03_where_ideas_came_from.svg)

Read from `docs/INNOVATIONS.md`.

### P4. Where it sits beside the operator's platforms

Platforms look over all homes in minutes and days. IntentQoS acts inside one home in tenths of a second. One does not replace the other.

![Where it sits beside the operator's platforms](P04_where_it_sits_beside_the_operator_s_platforms.svg)

Read from `controller/server.py`, `intentqos/uspsvc.py`.

### P5. What is proven, and where

Green: measured with version 2.1. Blue: measured with the version of 9 December. Empty: not yet.

![What is proven, and where](P05_what_is_proven_and_where.svg)

Read from `docs/KNOWN_LIMITATIONS.md`, `docs/test-results/`.

### P6. The way ahead

In this order, because each step needs the one before.

![The way ahead](P06_the_way_ahead.svg)

Read from `docs/KNOWN_LIMITATIONS.md`.

</details>

<details><summary><b>R. Results</b> (16)</summary>

Every chart is drawn from the raw numbers of the runs. Test network on Linux 6.18, medians of five runs unless each run is shown. Emulation, version 2.1 as delivered.

### R1. The whole comparison on one page

**IntentQoS 2.1 is good for the home in 12 of 13 measures.** Thirteen measures, five ways to run the same home. Green is good for the people at home, yellow is noticeable, red is bad.

![The whole comparison on one page](R01_the_whole_comparison_on_one_page.svg)

Test network: real Linux 6.18 kernel, emulated line and devices, medians of five runs. Read from `results-2.1/REPORT.md`.

### R2. The line falls to a fifth: when is the call good again?

**The line falls to a fifth: the call is good again after 0.3 s.** Each dot is one run. On the right edge: not before the test ended, 35 seconds later.

![The line falls to a fifth: when is the call good again?](R02_the_line_falls_to_a_fifth_when_is_the_call_good_again.svg)

Test network: real Linux 6.18 kernel, emulated line and devices, medians of five runs. Read from `results-2.1/REPORT.md`, `testbed/scenarios.py`.

### R3. What the person in the call hears, second by second

**With 2.1 the person in the call does not hear the fall.** Delay of the voice packets around the moment the line falls. One run, the same for all five.

![What the person in the call hears, second by second](R03_what_the_person_in_the_call_hears_second_by_second.svg)

Test network: real Linux 6.18 kernel, emulated line and devices, one run. Read from `results-2.1/REPORT.md`.

### R4. How the router follows a falling line

**The new speed is known after 0.2 s, version 2.0 never noticed.** The speed each version lets through, against what the line really carries. Reading the speed from the queue gets there in one step.

![How the router follows a falling line](R04_how_the_router_follows_a_falling_line.svg)

Test network: real Linux 6.18 kernel, emulated line and devices, one run. Read from `intentqos/estimator.py`, `results-2.1/REPORT.md`.

### R5. What you hear, and what the others hear, after the fall

**After the fall both sides of the call stay near 20 ms.** Worst delay of the call from ten seconds after the fall to the end. Two directions, two different queues.

![What you hear, and what the others hear, after the fall](R05_what_you_hear_and_what_the_others_hear_after_the_fall.svg)

Test network: real Linux 6.18 kernel, emulated line and devices, medians of five runs. Read from `results-2.1/REPORT.md`.

### R6. How long the TV stands still when the line falls

**The TV keeps playing: 0 s of standstill against 3 to 18 s.** Seconds without a moving picture in the 35 seconds after the fall.

![How long the TV stands still when the line falls](R06_how_long_the_tv_stands_still_when_the_line_falls.svg)

Test network: real Linux 6.18 kernel, emulated line and devices, medians of five runs. Read from `results-2.1/REPORT.md`.

### R7. The line comes back: who notices?

**The price of care: 7 s until a download has the whole line again.** A download's speed after the line carries 100 Mbit/s again. Too careful a router leaves the speed unused.

![The line comes back: who notices?](R07_the_line_comes_back_who_notices.svg)

Test network: real Linux 6.18 kernel, emulated line and devices, medians of five runs. Read from `results-2.1/REPORT.md`.

### R8. Everybody at once

**Everybody online: call 12 ms, a slow page 0.12 s, the torrent gives way.** A video call, a game, two TVs in 4K, a phone on web pages, 24 torrent connections, a backup and a camera, on 100 Mbit/s.

![Everybody at once](R08_everybody_at_once.svg)

Test network: real Linux 6.18 kernel, emulated line and devices, medians of five runs. Read from `results-2.1/REPORT.md`.

### R9. A game played in the cloud: pictures that come too late

**Cloud game: no picture too late, against 30 % with fair queues.** 60 pictures a second at 28 Mbit/s, beside a call, a 4K TV, pages and 16 torrent connections.

![A game played in the cloud: pictures that come too late](R09_a_game_played_in_the_cloud_pictures_that_come_too_late.svg)

Test network: real Linux 6.18 kernel, emulated line and devices, medians of five runs. Read from `results-2.1/REPORT.md`.

### R10. Delay against speed, during a large download

**A call without delay costs up to a tenth of the download's speed.** Down and to the right is where one wants to be. Nobody gets both for nothing: 10 % of speed is the price of a call without delay.

![Delay against speed, during a large download](R10_delay_against_speed_during_a_large_download.svg)

Test network: real Linux 6.18 kernel, emulated line and devices, medians of five runs. Read from `results-2.1/REPORT.md`.

### R11. A line that is never the same for long

**Restless line: 66 % of the speed used instead of 39 %, the same delay.** 15 to 60 Mbit/s, another speed every second or two, standstills in between: a Wi-Fi that others share, or a mobile network.

![A line that is never the same for long](R11_a_line_that_is_never_the_same_for_long.svg)

Test network: real Linux 6.18 kernel, emulated line and devices, medians of five runs. Read from `results-2.1/REPORT.md`, `testbed/scenarios.py`.

### R12. A quiet evening can be a bad one

**A quiet but slow evening: 10 ms instead of 127 to 141 ms.** One film, one call, one game: a tenth of the line. When the provider's network is full, every piece of the film still queues in front of the call.

![A quiet evening can be a bad one](R12_a_quiet_evening_can_be_a_bad_one.svg)

Test network: real Linux 6.18 kernel, emulated line and devices, medians of five runs. Read from `results-2.1/REPORT.md`.

### R13. A real street: the city evening

**City evening: a slow page in 75 ms instead of 888, the call in 46 instead of 68.** Fibre in an Indian city at night, devices on Wi-Fi with neighbours, jitter, loss and a line whose speed changes.

![A real street: the city evening](R13_a_real_street_the_city_evening.svg)

Test network: real Linux 6.18 kernel, emulated line and devices, medians of five runs. Read from `results-2.1-city/REPORT.md`, `testbed/profiles/india_ftth_evening.json`.

### R14. Five kinds of network, one result

**Good again in 0.2 to 0.6 s on all five kinds of network.** Seconds until the call is good again after the line falls. Many networks hide the delay the router needs to see.

![Five kinds of network, one result](R14_five_kinds_of_network_one_result.svg)

Test network: real Linux 6.18 kernel, emulated line and devices, medians of five runs. Read from `results-2.1-reflectors/REPORT.md`.

### R15. IPv6 is no second-class traffic

**IPv6 is as good as IPv4.** The same evening with every connection over IPv6.

![IPv6 is no second-class traffic](R15_ipv6_is_no_second_class_traffic.svg)

Test network: real Linux 6.18 kernel, emulated line and devices, medians of five runs. Read from `results-2.1-ipv6/REPORT.md`.

### R16. Following a restless line

**The router follows a line that changes every second or two.** Thirty seconds of one run. The line changes every second or two and stands still in between; the router looks up to ten times a second.

![Following a restless line](R16_following_a_restless_line.svg)

Test network: real Linux 6.18 kernel, emulated line and devices, one run. Read from `testbed/testbed.py`, `intentqos/estimator.py`.

</details>

<details><summary><b>S. Learning, cost and the real router</b> (15)</summary>

How well apps are recognised, what the work costs the router's processor, and what one afternoon on the physical router showed.

### S1. How well each kind of app is recognised

**All six kinds of app are recognised; simple rules miss games and films.** F1 score on sessions the model has never seen. The simple rules cannot tell a game from a voice call, or a film from a download.

![How well each kind of app is recognised](S01_how_well_each_kind_of_app_is_recognised.svg)

Traffic from our own generators, sessions the model has never seen. Read from `models/flowclf.report.json`, `ml/train.py`.

### S2. What is taken for what

**One film in ten looks like pages; every other mistake is 3 % or less.** Rows: what it really was. Columns: what the model said. Mistakes stay between neighbours that hardly matter.

![What is taken for what](S02_what_is_taken_for_what.svg)

Traffic from our own generators, sessions the model has never seen. Read from `models/flowclf.report.json`.

### S3. How soon a connection is in the right lane

**In the right lane 98 to 100 % of the time, after a third of a second.** Share of a connection's life spent in the right lane. The first packets are judged by the model for beginners.

![How soon a connection is in the right lane](S03_how_soon_a_connection_is_in_the_right_lane.svg)

Traffic from our own generators, sessions the model has never seen. Read from `models/flowclf.report.json`.

### S4. What the model looks at

**The first 16 packets already carry four tenths of the decision.** The ten numbers that count most. The first packets of a connection already say a lot.

![What the model looks at](S04_what_the_model_looks_at.svg)

Model trained on traffic from our own generators. Read from `models/flowclf.report.json`, `intentqos/features.py`.

### S5. When traffic changes its manner

**When traffic changes, a list that adapts keeps 83 instead of 72 %.** How often the true label is in the model's list. Promised: 90 %. On new sessions it holds; when packets change size and rhythm, learning on the run brings much of it back.

![When traffic changes its manner](S05_when_traffic_changes_its_manner.svg)

Traffic from our own generators; the change is made by hand. Read from `docs/drift_eval.json`, `ml/eval_drift.py`.

### S6. What the work costs when nobody is at home

**At rest the router does less than a third of the work of version 2.0.** Million instructions a second on the emulated OpenWrt One. One of its two cores does very roughly a thousand.

![What the work costs when nobody is at home](S06_what_the_work_costs_when_nobody_is_at_home.svg)

Emulated OpenWrt One, instructions counted. Read from `docs/ROUTER_PROFILE.md`, `systemsim/openwrt-one/instructions.py`.

### S7. Where the instructions of one packet go

**A packet costs 12 % fewer instructions than in version 2.0.** A download over four connections that fills the line, version 2.1. Counted per kernel function, so it carries over to the real chip except for cache misses.

![Where the instructions of one packet go](S07_where_the_instructions_of_one_packet_go.svg)

Emulated OpenWrt One, instructions counted. Read from `docs/ROUTER_PROFILE.md`, `systemsim/openwrt-one/iprof.c`.

### S8. A week without growing

**After a week the engine needs 43 MB, 3.4 MB more than at the start.** Largest memory of each program in the first and in the last quarter of seven days, in virtual time on a real kernel.

![A week without growing](S08_a_week_without_growing.svg)

Real Linux 6.18 kernel in virtual time. Read from `docs/test-results/soak.txt`, `testbed/soak.py`.

### S9. Responsiveness: round trips a minute under full load

**Under full load nine times as responsive as without QoS.** The IETF test, with our Test Kit's own code on the test network. More is better.

![Responsiveness: round trips a minute under full load](S09_responsiveness_round_trips_a_minute_under_full_load.svg)

Test network: real Linux 6.18 kernel, emulated line and devices. Read from `docs/test-results/kernel-checks.txt`, `kit/testkit_metrics.go`.

### S10. Low-delay lane: how long packets wait

**With L4S one packet in a hundred waits more than 1.1 ms, not 6.1 ms.** A download with the new congestion signal (L4S) beside an ordinary one, on 100 Mbit/s.

![Low-delay lane: how long packets wait](S10_low_delay_lane_how_long_packets_wait.svg)

Test network: real Linux 6.18 kernel, emulated line and devices. Read from `docs/test-results/kernel-checks.txt`, `testbed/l4scheck.py`.

### S11. Fibre to 4G: how long each kind of failure takes

**From fibre to 4G in 0.8 to 4.7 s, and back in about 12 s.** Emulated OpenWrt One with the delivered kit. Seconds until the internet goes through the phone, and back.

![Fibre to 4G: how long each kind of failure takes](S11_fibre_to_4g_how_long_each_kind_of_failure_takes.svg)

Emulated OpenWrt One with the delivered kit. Read from `docs/test-results/openwrt-one-checks.txt`.

### S12. Sixty updates that helped, sixty that did nothing

**All 60 real improvements found, 3 false alarms in 60.** Each dot is one simulated fleet of 240 homes, 60 of them changed. The report has to find the first kind and not invent the second.

![Sixty updates that helped, sixty that did nothing](S12_sixty_updates_that_helped_sixty_that_did_nothing.svg)

Simulated fleets of 240 homes. Read from `controller/impact.py`, `tests/test_impact.py`.

### S13. On the physical router: one afternoon

**On the physical router: the call from 945 to 47 ms, responsiveness worse.** Banana Pi OpenWrt One, real devices, a real line, 9 December 2026, with the version of that day. Two results are good, two are not.

![On the physical router: one afternoon](S13_on_the_physical_router_one_afternoon.svg)

Physical router, 9 December 2026, version of that day. Read from `docs/KNOWN_LIMITATIONS.md`, `README.md`.

### S14. The engine is killed in the middle of a call

**The engine is killed, and the call stays at 10 ms.** What the person in the call notices: nothing. Delay of the voice packets, one run.

![The engine is killed in the middle of a call](S14_the_engine_is_killed_in_the_middle_of_a_call.svg)

Test network: real Linux 6.18 kernel, emulated line and devices, one run. Read from `results-2.1/REPORT.md`, `testbed/scenarios.py`.

### S15. What three weeks changed

**Three weeks later: good again after 0.3 s instead of never.** Version 2.0 of 9 December against version 2.1, in the test network. Each bar: how much of the old value is left.

![What three weeks changed](S15_what_three_weeks_changed.svg)

Test network and emulated OpenWrt One. Read from `results-2.1/REPORT.md`, `docs/ROUTER_PROFILE.md`.

</details>

<details><summary><b>T. Posters</b> (7)</summary>

Large, simple pictures for a talk or a wall. Fewer words, same facts.

### T1. IntentQoS at a glance

One router that knows what the home is doing, how fast the line is, and what to do about it.

![IntentQoS at a glance](T01_intentqos_at_a_glance.svg)

Read from `docs/ARCHITECTURE.md`.

### T2. Five looks a second, one careful step at a time

The loop that never stops.

![Five looks a second, one careful step at a time](T02_five_looks_a_second_one_careful_step_at_a_time.svg)

Read from `intentqos/daemon.py`.

### T3. The line falls to a fifth. What happens next

One run, to the hundredth of a second, from the engine's own log. 100 to 20 Mbit/s down, 20 to 5 up, in the middle of a call.

![The line falls to a fifth. What happens next](T03_the_line_falls_to_a_fifth_what_happens_next.svg)

Read from `results-2.1/REPORT.md`, `intentqos/estimator.py`.

### T4. The same evening, twice

Everybody is online: a call, a game, two films in 4K, pages, a torrent with 24 connections and a backup on 100 Mbit/s.

![The same evening, twice](T04_the_same_evening_twice.svg)

Read from `results-2.1/REPORT.md`.

### T5. A queue is a measuring instrument

Everybody fights the queue. We read it first.

![A queue is a measuring instrument](T05_a_queue_is_a_measuring_instrument.svg)

Read from `intentqos/estimator.py`, `docs/INNOVATIONS.md`.

### T6. What it is made of

Parts that every OpenWrt router has, and no library to install beside Python's own.

![What it is made of](T06_what_it_is_made_of.svg)

Read from `README.md`, `router/build_ipk.py`.

### T7. The project in numbers

State of 31 December 2026.

![The project in numbers](T07_the_project_in_numbers.svg)

Read from `README.md`, `results-2.1/`.

</details>
