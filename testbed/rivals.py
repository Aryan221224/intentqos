"""Other people's solutions on the same emulated line, for an honest comparison.

* `sqm`       what OpenWrt's SQM ("piece of cake") sets up with the options its guide recommends: CAKE at a fixed
              90 % / 95 % of the plan, fair per device. The best simple setup there is; the line's real speed is not followed.
* `autorate`  cake-autorate (lynxthecat, GPL-2.0), the released version, unmodified, started as a program from a
              local clone: INTENTQOS_AUTORATE_DIR (default /home/claude/dl/autorate). It moves CAKE's rate with the
              measured delay, between the limits its guide asks the user to work out for the line.
Nothing of either is copied into IntentQoS.
"""
from __future__ import annotations

import os
import subprocess

from . import testbed as TB


def _tc(dev: str, args: str) -> None:
    TB.nsx(TB.NS_GW, f"tc qdisc replace dev {dev} root {args}")


def _cakes(down_kbit: float, up_kbit: float) -> None:
    _tc(TB.GW_LAN, f"cake bandwidth {int(down_kbit)}kbit besteffort dual-dsthost ingress")
    _tc(TB.GW_WAN, f"cake bandwidth {int(up_kbit)}kbit besteffort dual-srchost ack-filter")


def sqm(run, down: float, up: float) -> None:
    _cakes(down * 1000 * 0.90, up * 1000 * 0.95)


def autorate(run, down: float, up: float) -> None:
    src = os.environ.get("INTENTQOS_AUTORATE_DIR", "/home/claude/dl/autorate")
    if not os.path.exists(os.path.join(src, "cake-autorate.sh")):
        raise SystemExit(f"cake-autorate is not at {src}: git clone https://github.com/lynxthecat/cake-autorate")
    d = os.path.join(run.outdir, "autorate")
    os.makedirs(d, exist_ok=True)
    for f in ("cake-autorate.sh", "defaults.sh", "lib.sh"):
        subprocess.run(["cp", os.path.join(src, f), d], check=True)
    pingers = [f"203.0.113.{n}" for n in range(101, 109)]                 # it wants several reflectors
    for ip in pingers:
        TB.sh(f"ip -n {TB.NS_SRV} addr replace {ip}/24 dev {TB.SRV_IF}")
    with open(os.path.join(d, "config.primary.sh"), "w") as f:
        f.write(f"""dl_if={TB.GW_LAN}
ul_if={TB.GW_WAN}
adjust_dl_shaper_rate=1
adjust_ul_shaper_rate=1
min_dl_shaper_rate_kbps={int(down * 1000 * 0.10)}
base_dl_shaper_rate_kbps={int(down * 1000 * 0.90)}
max_dl_shaper_rate_kbps={int(down * 1000)}
min_ul_shaper_rate_kbps={int(up * 1000 * 0.10)}
base_ul_shaper_rate_kbps={int(up * 1000 * 0.95)}
max_ul_shaper_rate_kbps={int(up * 1000)}
connection_active_thr_kbps=2000
reflectors=({' '.join(pingers)})
output_processing_stats=0
output_load_stats=0
output_reflector_stats=0

log_to_file=1
log_file_path_override="{d}"
output_summary_stats=1
""")
    _cakes(down * 1000 * 0.90, up * 1000 * 0.95)
    run.spawn(TB.NS_GW, ["env", f"CAKE_AUTORATE_SCRIPT_PREFIX={d}", "bash", os.path.join(d, "cake-autorate.sh"),
                         os.path.join(d, "config.primary.sh")], "autorate.log")
