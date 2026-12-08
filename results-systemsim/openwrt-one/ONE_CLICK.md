# One double-click, end to end (emulated), 5 December 2026

> Copied from the bench session's report. Its evidence files (`failover/`, `one-click/`) and the harness in
> `systemsim/openwrt-one/` were not pushed with it; ask that session to push them.

The filming-day flow, run with no person at all: `intentqos-start` (Linux build, the one Laptop A runs on Ubuntu for
the video) started in the rig's laptop namespace, on the emulated Banana Pi OpenWrt One (official OpenWrt 25.12.6,
QEMU aarch64) with the emulated Android phone on its `usb0` (see `FAILOVER.md`). `systemsim/openwrt-one/e2e_start.py`
opened each program's page in a headless browser exactly as the window would open, and clicked nothing.
Not run on the physical router or a real phone yet.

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
