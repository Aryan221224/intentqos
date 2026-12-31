# One double-click, end to end (emulated)

`intentqos-start` (the Linux build) on a laptop beside the emulated Banana Pi OpenWrt One (official OpenWrt 25.12.6 on QEMU
aarch64) with the emulated Android phone on its `usb0`. `systemsim/openwrt-one/e2e_start.py` opens each program's page in a
headless browser exactly as the window would open, and clicks nothing.

# Version 2.1, 31 December 2026

| | A factory-new router, on a network that lets no ping through | A router and a laptop that an earlier kit had set up |
|---|---|---|
| Operator Console ready | after 1 s | after 1 s |
| Admin password set, home network moved away from the provider's 192.168.1.x | after 52 s | not needed |
| Packages installed | after 1 min 16 s | already there |
| IntentQoS 2.1 runs on the router | after 1 min 50 s | after 39 s |
| Router paired with the console and reporting; phone recognised as the 4G backup; tests start | after 2 min 35 s | after 1 min 18 s |
| Report of the three tests, each with IntentQoS off and then on | after 6 min 23 s | after 5 min 6 s |
| 4G drill over, final report written | after 7 min 53 s | after 6 min 36 s |

The first column is the delivered kit. It did the same on an ordinary network, where the computer that emulates all this was busy with
something else: tests started after 4 min 26 s, final report after 9 min 45 s. The second column is a build of two hours before.

On 30 December the same was done over the kit of 5 December (version 2.0): tests started after 1 min 20 s, the final report was there
after 6 min 37 s, and afterwards the console knew one router, with the identity it had before the update. The logs are in
[`docs/test-results/openwrt-one-checks.txt`](../../docs/test-results/openwrt-one-checks.txt).

As before, the delay numbers of these runs say nothing about IntentQoS: this rig's "internet" has no limit.

**Found and fixed by these runs:**

* **A factory-new router was installed but not paired.** Its first setup moves the home network, and with it the address of the
  laptop on which the console runs; Router Setup then looked for the console at the address of a minute before. It looks
  around again now; whether the console it finds is the right one is proved by the PIN, as always.
* **IntentQoS Start called that router ready.** A router that is not paired is a failed step now, and the reason is shown.
* **One download that broke off ended the whole setup.** It is tried again, and a setup or a pairing that stops is started once
  more by itself. (apk had also counted Python's TLS package as installed although a library of it was missing; the installer
  checks for that and completes it.)
* **The router's DNS service was gone in the middle of the setup,** and with it every download after that, the drivers for the
  phone among them. OpenWrt restarts that service when a setting changes and at once sends it a signal, of which it dies while it is
  still starting; after the sixth time within an hour it is not started any more. The setup restarts it properly now, and looks
  after it before and after everything that needs it.
* **A kit that was built again, under the same version number, changed nothing on the router.** Router Setup compared version
  numbers only. Every build has a stamp of its contents now.
* **A phone plugged in late was never noticed.** The checklist waited a minute and a half and then said "no phone" for good. It goes on
  looking now.

# Version 2.0, 5 December 2026

The filming-day flow, on the same rig. Not run on the physical router or a real phone at that time.

## What happened (a retake, as on filming day)

| Time | IntentQoS Start's checklist |
|---|---|
| 1 s | Operator Console: ready |
| 7 s | Router: installed and paired, ready at 192.168.50.1 (nothing reinstalled) |
| 7 s | 4G backup: the phone's 4G is the router's backup line (usb0); failover is automatic |
| 7 s | Test Kit started: call test and game test, each with IntentQoS off then on |
| 1 min 42 s | Report written and sent to the Operator Console |
| 1 min 51 s | Failover test: the Test Kit asked the router for a drill; the router's gateway moved from the fibre (192.168.1.1) to the phone (192.168.42.129) 21 s into the test, i.e. 1 s after the drill began (the test records 20 s on the fibre first) |
| 3 min 12 s | One report with the two tests and the failover, sent to the Operator Console |

The delay numbers in this run mean nothing about IntentQoS: the rig's "internet" is not rate-limited, so the
"off" arm ran at 250 to 400 Mbit/s against a 100/20 plan. Real numbers come from the physical bench.

Screenshots (router key masked): `one-click/take-start.png` (the checklist), `one-click/take-testkit.png` (the Test
Kit at the end, results table).

## Found and fixed by these runs

* **A second Router Setup window broke a running install.** Opening the window again (a refresh, a second
  double-click) signed in afresh and closed the SSH session the install was using ("remote command exited without
  exit status"). Router Setup now keeps the running install's session; the second window follows that install.
  Checked: install started, then a second sign-in → `{"busy": true}`.
* **Start gave up on a failed router step for good**, even when Router Setup then succeeded. It now keeps watching
  and carries on by itself once Router Setup is done; "Try again" brings the Router Setup window back.
* **A dropped laptop left the router without IntentQoS running.** If the laptop's session ends half-way (Router
  Setup closed, Wi-Fi reloaded, laptop asleep), the installer used to die with it, after it had stopped the engine.
  It now ignores the hang-up and finishes. Checked: Router Setup killed right after "files installed" → the router
  finished on its own 18 s later, engine running, health check answering.
* **The failover went into a report of its own** and the Test Kit's results table emptied. A hands-off run now writes
  one report (tests and failover) and the table shows all three rows; the failover row reads "on the fibre" /
  "on 4G" instead of sitting under "IntentQoS off / on".
* Earlier in the day (first run): the failover countdown said "move the WAN cable" with a phone present, and the
  Test Kit was not paired with the console, so reports never reached it. Both fixed.
