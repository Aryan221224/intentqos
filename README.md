The IntentQoS bench kit for Ubuntu 24.04 (Laptop A), as used for the Round 2 video on the Banana Pi OpenWrt One.

**Download:** `IntentQoS-Bench-Kit-Linux.tar.gz` in this branch. SHA-256: `38989237d6c86fe16425bd2fc0763d700f63944308eb81084faa3acd029369d9`

**Run:**
1. Unpack, then in a terminal in the `IntentQoS Kit` folder: `chmod +x intentqos-* apply-router-fixes.sh`
2. Open `IntentQoS Kit Settings.txt`: set `team_pin` (6 digits), `router_password`, `wifi_password` (8–63 characters), `plan_down` / `plan_up`. The published kit has no passwords in it: choose your own and keep the file private.
3. `./intentqos-start` (Operator Console, Router Setup and Test Kit open in order).
4. Once, after the first install: `sh apply-router-fixes.sh <router address>` (the failover fixes of 8 Dec; see `docs/HANDOFF.md` §9).

Wiring: `docs/img/bench-wiring-college.png`. Devices and software: `docs/DEVICES_AND_SOFTWARE.md`.

The programs were built on 5 Dec 2026 by the bench session; their Go source is not yet on GitHub (see `docs/HANDOFF.md` §9). The router-side code they install is in this repository.
