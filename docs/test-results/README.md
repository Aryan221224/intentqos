# Test and evaluation results (2.1.0)

Captured on 31 December 2026; what is older says so. Emulation throughout: no physical router, no Windows computer.

Version 2.1.0 was finished in steps on that day, and the long runs cannot be repeated after every step:

| Build | What was measured with it | What was changed after it |
|---|---|---|
| 30 December, afternoon | the week without a break (`soak.txt`) | how the engine reads a line whose speed keeps changing, and who answers its delay probes |
| 31 December, 03:00 | the 24 hours of the city evening (`soak.txt`) | two rules for networks that tell only round trips; the watcher and the speed of the backup line |
| 31 December, 05:00 | `results-2.1`, `-city`, `-ipv6` and `-reflectors` | nothing that touches traffic: which of two causes the diary names first, and how the setup looks after the router's own DNS service |
| delivered | everything else on this page | |

| File | What it is |
|---|---|
| `python-tests.txt` | `python3 -m unittest discover -s tests -v`, on an ordinary Linux computer; tests that need root and a kernel with the right modules are skipped there and are in the next file |
| `kernel-checks.txt` | the same version on a real Linux 6.18 kernel in virtual time ([`systemsim/uml`](../../systemsim/uml/)): the kernel's own counting, the packet rules, the delay probes, the whole engine beside a home at work, L4S, responsiveness (RPM) |
| `openwrt-one-checks.txt` | the same version on an emulated OpenWrt One with the official firmware ([`systemsim/openwrt-one`](../../systemsim/openwrt-one/)): installation, four software updates, Wi-Fi changes, repairs (on a quiet router and on a full one), three ways to lose the fibre, an engine that stands still, and the kit's one double-click: over an earlier installation, and on a factory-new router whose internet lets no ping through |
| `security-check.txt` | `scripts/security_check.py`: eighteen attacks on that router and on the kit's Operator Console |
| `soak.txt` | a week without a break, and a day of the city evening's line: memory, files, processes, calls |
| `go-testkit-tests.txt` | `go test -tags testkit -v ./...` in `kit/` |
| `ebpf_compare.json` | the kernel's counting against the packet ring, flow by flow (version 2.0, November) |
| [`../drift_eval.json`](../drift_eval.json) | model drift evaluation (version 2.0, November) |
| [`results-2.1/`](../../results-2.1/REPORT.md), [`results-2.1-city/`](../../results-2.1-city/REPORT.md), [`results-2.1-ipv6/`](../../results-2.1-ipv6/REPORT.md) | the scenarios against no QoS, SQM, cake-autorate and version 2.0 (the runs of the three rivals are from 30 December, on the unsteady line from the 31st); [FINDINGS.md](../FINDINGS.md) says what they mean |
| [`results-2.1-reflectors/`](../../results-2.1-reflectors/REPORT.md) | the falling line and the unsteady one in five kinds of network, by who answers the router's questions about the delay: this version and 2.0 |
| [`results/`](../../results/REPORT.md), [`results-india_ftth_evening/`](../../results-india_ftth_evening/REPORT.md), `results-ablation/` | the earlier sets of October and November |

Programs for Windows and helpers for 32-bit ARM and MIPS are compiled from the same code and have not run on real hardware.
