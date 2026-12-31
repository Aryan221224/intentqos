# Third-party components and licences

IntentQoS itself is MIT-licensed. The only third-party material it redistributes is three typefaces
under the SIL Open Font License, subset to the characters the consoles use (licence texts next to the
files). Everything else below is a dependency installed by the user, a system tool invoked as a
separate program, a build-time tool, or prior work whose *documented ideas* we re-implemented and credit.

| Component | Licence (SPDX) | How it is used |
|---|---|---|
| Python 3.11 | PSF-2.0 | runtime |
| numpy | BSD-3-Clause | dependency (pip), training only |
| scikit-learn | BSD-3-Clause | dependency (pip), training only: random forest, isotonic calibration (routers run the exported model in pure Python) |
| scipy | BSD-3-Clause | dependency (pip): Mann-Whitney U test in the report |
| matplotlib | Matplotlib License (PSF-based, BSD-compatible) | dependency (pip): report figures |
| joblib | BSD-3-Clause | dependency (pip): model bundle |
| Playwright (optional) | Apache-2.0 | rendering docs images only |
| iproute2 (`ip`, `tc`) | GPL-2.0-only | system tool, invoked as a separate process; not linked or redistributed |
| nftables (`nft`) | GPL-2.0-only | system tool, invoked as a separate process |
| Linux kernel qdiscs (HTB, CAKE, fq_codel, tbf, netem) | GPL-2.0-only | used through the kernel's own interfaces |
| Barlow, Barlow Semi Condensed (Jeremy Tribby) | OFL-1.1 | **bundled, subset**: gateway console (`intentqos/web/fonts/`, licence `OFL-Barlow.txt`) |
| IBM Plex Sans, IBM Plex Mono (IBM) | OFL-1.1 | **bundled, subset**: operator console (`controller/web/fonts/`, licence `OFL-IBMPlex.txt`) |
| Mukta (Ek Type) | OFL-1.1 | **bundled, subset, Latin + Devanagari**: subscriber app (`controller/web/fonts/`, licence `OFL-Mukta.txt`) |
| Go toolchain | BSD-3-Clause | build time only: the Windows launchers; the exes contain the Go runtime (BSD-3-Clause) |
| rsrc (akavel) | MIT | build time only: icons in the Windows launchers; not redistributed |
| python-build-standalone (Astral), CPython 3.12 | PSF-2.0 (CPython); bundled OpenSSL Apache-2.0, SQLite public domain, libffi MIT, zlib Zlib, others as listed in its `LICENSE.txt` | **bundled, trimmed**: the private Python runtime inside `IntentQoS Operator Console` (licence files kept inside the runtime) |
| golang.org/x/crypto, golang.org/x/sys | BSD-3-Clause | **compiled into** the home-kit programs (SSH client for Router Setup; Windows APIs) |
| qrcode-generator (Kazuhiko Arase) | MIT | **bundled**: the phone QR code on the kit page (`controller/web/vendor/qrcode.js`, licence header kept) |
| fontTools | MIT | build time only: subsetting the fonts |
| ipverse/as-ip-blocks | CC0-1.0 | **data, bundled**: address blocks of 31 network owners in `models/apps.json` (`scripts/build_apps.py`), made from the public routing tables |
| Address lists for administrators (Microsoft 365 endpoint set 11, Google Meet) | published by Microsoft and Google for firewall rules | **data, bundled** as plain address ranges in `models/apps.json` |
| Spamhaus DROP, abuse.ch Feodo Tracker | each provider's own terms; credit shown in the app | **not bundled**: fetched by the router once a day, only while the household has the guard switched on (`intentqos/guard.py`) |
| Zig (`ziglang` from PyPI) | MIT | build time only: cross-compiles `iq-capture`, which contains musl (MIT) |

## Used for tests only (never shipped)

| Program | Licence | What for |
|---|---|---|
| Linux 6.18, built as a program (user-mode Linux) | GPL-2.0-only | the test network in virtual time (`systemsim/uml/`) |
| QEMU, OpenWrt release images | GPL-2.0-only and others | the emulated router (`systemsim/openwrt-one/`); `iprof.c` follows QEMU's plugin interface |
| obuspa (Broadband Forum) | BSD-3-Clause | the reference USP agent the engine registers with (`systemsim/usp/`) |
| cake-autorate (lynxthecat) | GPL-2.0-only | run unchanged as a separate program, to compare with (`testbed/rivals.py`) |

## Prior work credited (ideas re-implemented, no code copied)

| Work | Licence of the original | What we took |
|---|---|---|
| cake-autorate (lynxthecat) | GPL-2.0 | the published design of a latency-driven, load-gated shaper-rate controller with ICMP-timestamp one-way delay. Our `estimator.py` is an independent implementation from the README/design description. |
| qosify (OpenWrt) | GPL-2.0 | the documented default thresholds (avg packet length 500 B, bulk at 100 pps for 5 s) as the *rule baseline*. No source used. |
| Alshiekh et al., "Safe Reinforcement Learning via Shielding", AAAI 2018 | paper | the shield concept applied to the policy engine |
| Ferguson et al., "Participatory Networking (PANE)", SIGCOMM 2013 | paper | time-bounded, budgeted resource requests ("leases") |
| Cinmere et al., "Direct-Conflict Resolution in Intent-Driven Autonomous Networks", EW 2023 | paper | Nash-bargaining resolution of competing intents |
| Jain, Chiu & Hawe, DEC-TR-301, 1984; Ware et al., HotNets 2019 | papers | fairness index and its demand-aware use |
| ITU-T G.107 E-model | ITU recommendation | simplified MOS estimate in the harness |
| Vovk et al., split conformal prediction | papers | abstaining classifier with coverage guarantee |

Datasets: none downloaded. The training set is generated locally by `ml/gen_dataset.py`
from synthetic traffic; it contains no personal data and no payload bytes.
