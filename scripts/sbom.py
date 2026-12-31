#!/usr/bin/env python3
"""Parts list (SBOM, CycloneDX 1.6 JSON) of everything IntentQoS ships or asks the router to install.

    python3 scripts/sbom.py [out.json]          # default: dist/sbom.cdx.json; also written by kit/build.py

Taken from the files that decide it (kit/go.mod and go.sum, kit/build.py, router/kit/install.sh, the vendored files),
so it cannot drift from what is built.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import sys
import uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "kit"))

from intentqos import __version__  # noqa: E402


def read(*p: str) -> str:
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()


def sha256(path: str) -> str:
    with open(os.path.join(ROOT, path), "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def router_packages() -> list[str]:
    """The OpenWrt packages the installer asks for (from the router's own signed feeds)."""
    txt = read("router", "kit", "install.sh")
    names = set(re.findall(r"\b(python3-(?:light|[a-z]+)|tc-(?:full|tiny|bpf)|kmod-(?:sched|ifb|nft|tcp|usb)[a-z0-9-]*|nftables(?:-json)?|ip-full)\b", txt))
    return sorted(names)


def components() -> list[dict]:
    import build as kit_build
    out = [{"type": "machine-learning-model", "name": "flowclf", "version": __version__, "description": "traffic-type model (random forest, exported)",
            "hashes": [{"alg": "SHA-256", "content": sha256("models/flowclf.iqm")}]}]
    for m, v in re.findall(r"^(?:require )?\s*(\S+/\S+) (v\S+)", read("kit", "go.mod"), re.M):
        if m.startswith("golang.org/x/"):
            out.append({"type": "library", "name": m, "version": v, "purl": f"pkg:golang/{m}@{v}", "licenses": [{"license": {"id": "BSD-3-Clause"}}],
                        "description": "compiled into the home-kit programs"})
    go = re.search(r"^toolchain go(\S+)", read("kit", "go.mod"), re.M).group(1)
    out.append({"type": "library", "name": "Go standard library and runtime", "version": go, "purl": f"pkg:golang/stdlib@{go}",
                "licenses": [{"license": {"id": "BSD-3-Clause"}}], "description": "compiled into the home-kit programs"})
    for trip, h in kit_build.PBS_SHA256.items():
        out.append({"type": "library", "name": "cpython", "version": kit_build.PBS_PYTHON, "purl": f"pkg:generic/cpython@{kit_build.PBS_PYTHON}?arch={trip}",
                    "licenses": [{"license": {"id": "PSF-2.0"}}], "hashes": [{"alg": "SHA-256", "content": h}],
                    "description": f"private Python runtime in the Operator Console ({trip}; python-build-standalone {kit_build.PBS_RELEASE}, "
                                   "with its OpenSSL, SQLite, zlib, expat and libffi)",
                    "externalReferences": [{"type": "distribution", "url": kit_build.PBS.format(trip)}]})
    out.append({"type": "library", "name": "qrcode-generator", "licenses": [{"license": {"id": "MIT"}}],
                "hashes": [{"alg": "SHA-256", "content": sha256("controller/web/vendor/qrcode.js")}], "description": "phone QR code on the kit page"})
    for d in ("intentqos/web/fonts", "controller/web/fonts"):
        for f in sorted(os.listdir(os.path.join(ROOT, d))):
            if f.endswith(".woff"):
                out.append({"type": "file", "name": f"{d}/{f}", "licenses": [{"license": {"id": "OFL-1.1"}}],
                            "hashes": [{"alg": "SHA-256", "content": sha256(f"{d}/{f}")}]})
    for n in router_packages():
        out.append({"type": "library", "name": n, "purl": f"pkg:generic/openwrt/{n}", "scope": "required",
                    "description": "installed on the router from its own OpenWrt feeds (signed by OpenWrt), if it is not there yet"})
    return out


def sbom() -> dict:
    return {"bomFormat": "CycloneDX", "specVersion": "1.6", "serialNumber": f"urn:uuid:{uuid.uuid4()}", "version": 1,
            "metadata": {"timestamp": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                         "component": {"type": "application", "bom-ref": "intentqos", "name": "IntentQoS", "version": __version__,
                                       "licenses": [{"license": {"id": "MIT"}}]}},
            "components": [{"bom-ref": f"c{i}", **c} for i, c in enumerate(components())]}


def main() -> int:
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "dist", "sbom.cdx.json")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    b = sbom()
    with open(out, "w") as f:
        json.dump(b, f, indent=1)
    print(f"{out}: {len(b['components'])} parts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
