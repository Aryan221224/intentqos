#!/usr/bin/env python3
"""Pack this IntentQoS version as an update that the operator's console can send to routers.

    python3 router/build_update.py [out folder]     # -> intentqos-update-<version>.tar.gz

It holds the engine, its pages and the model (no programs for one processor type): routers unpack it next to the running
version and try it (intentqos/trial.sh). Add it in the console with POST /v1/software; the console signs it.
"""
from __future__ import annotations

import os
import sys
import tarfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from intentqos import __version__  # noqa: E402

KEEP = (".py", ".sh", ".html", ".woff", ".iqm", ".json")


def build(out: str) -> str:
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, f"intentqos-update-{__version__}.tar.gz")

    def clean(ti: tarfile.TarInfo) -> tarfile.TarInfo:
        ti.uid = ti.gid = 0
        ti.uname = ti.gname = "root"
        ti.mtime = 1767225600
        return ti
    with tarfile.open(path, "w:gz", compresslevel=9) as t:
        for top in ("intentqos", "models"):
            for dp, dn, fn in os.walk(os.path.join(ROOT, top)):
                dn[:] = sorted(d for d in dn if d not in ("__pycache__", "data"))
                for f in sorted(fn):
                    if f.endswith(KEEP) and f != "dashboard.html" and not f.endswith((".joblib", ".report.json")):
                        p = os.path.join(dp, f)
                        t.add(p, os.path.relpath(p, ROOT), recursive=False, filter=clean)
        for o in ("iq-flow.bpf.o", "iq-flow-eb.bpf.o"):
            if os.path.exists(os.path.join(ROOT, "router", o)):
                t.add(os.path.join(ROOT, "router", o), o, filter=clean)
    return path


if __name__ == "__main__":
    p = build(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "dist", "router"))
    print(p, os.path.getsize(p))
