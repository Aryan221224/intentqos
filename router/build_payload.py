#!/usr/bin/env python3
"""Build the router payload that IntentQoS Router Setup installs (or that you install by hand over SSH).

    python3 router/build_payload.py          # -> dist/router/intentqos-router-<version>.tar.gz

The archive works with opkg and apk firmware alike: the installer pulls Python, tc and nftables from the
router's own package feeds and copies IntentQoS itself into place, so one archive covers OpenWrt 21.02 to
25.12, prplOS and GL.iNet firmware on ARM64, ARMv7, MIPS (little-endian) and x86-64.
Manual install:  scp the archive to /tmp, then on the router:
    cd /tmp && tar xzf intentqos-router-*.tar.gz && sh intentqos-router/install.sh --down 100 --up 100
"""
from __future__ import annotations

import hashlib
import io
import os
import sys
import tarfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from intentqos import __version__  # noqa: E402

KIT = os.path.join(ROOT, "router", "kit")
OWRT = os.path.join(ROOT, "router", "openwrt", "files")
TOP = "intentqos-router"


def on_router() -> list[tuple[str, str, int]]:
    """Everything that goes onto the router: (path there, file here, mode). The .ipk holds the same (build_ipk.py)."""
    lib, web = "usr/lib/intentqos", os.path.join(ROOT, "intentqos", "web")
    out = [(f"{lib}/intentqos/{f}", os.path.join(ROOT, "intentqos", f), 0o644) for f in sorted(os.listdir(os.path.join(ROOT, "intentqos"))) if f.endswith((".py", ".sh"))]
    out.append((f"{lib}/intentqos/web/console.html", os.path.join(web, "console.html"), 0o644))
    out += [(f"{lib}/intentqos/web/fonts/{f}", os.path.join(web, "fonts", f), 0o644) for f in sorted(os.listdir(os.path.join(web, "fonts")))]
    out += [(f"{lib}/models/{f}", os.path.join(ROOT, "models", f), 0o644) for f in ("flowclf.iqm", "apps.json")]
    out += [(f"{lib}/{o}", os.path.join(ROOT, "router", o), 0o644) for o in ("iq-flow.bpf.o", "iq-flow-eb.bpf.o")]     # kernel flow engine (opt-in: capture.backend=ebpf)
    out.append(("etc/init.d/intentqos", os.path.join(OWRT, "intentqos.init"), 0o755))
    out.append(("usr/sbin/intentqos-uci", os.path.join(OWRT, "intentqos-uci"), 0o755))
    # device identity: dnsmasq calls the first on every DHCP lease with the client's requested options (fingerprint)
    for f in ("etc/hotplug.d/dhcp/90-intentqos", "etc/hotplug.d/net/30-intentqos-4g", "usr/sbin/intentqos-ctl"):
        out.append((f, os.path.join(KIT, "files", *f.split("/")), 0o755))
    return out


def build(out_dir: str) -> str:
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"intentqos-router-{__version__}.tar.gz")
    entries: list[tuple[str, bytes, int]] = []

    def add(arc: str, src: str | None = None, data: bytes | None = None, mode: int = 0o644):
        if data is None:
            with open(src, "rb") as f:
                data = f.read()
        if arc.endswith((".sh", ".init", ".config", "-uci", "-ctl", ".py", ".html", ".txt", "VERSION")) or "init.d" in arc:
            data = data.replace(b"\r\n", b"\n")
        entries.append((f"{TOP}/{arc}", data, mode))

    add("install.sh", os.path.join(KIT, "install.sh"), mode=0o755)
    add("VERSION", data=(__version__ + "\n").encode())
    add("defaults/intentqos.config", os.path.join(OWRT, "intentqos.config"))
    for arch in ("aarch64", "armv7", "mipsel", "x86_64"):
        add(f"bin/iq-capture.{arch}", os.path.join(ROOT, "router", "bin", f"iq-capture.{arch}"), mode=0o755)
    for there, here, mode in on_router():
        add(f"files/{there}", here, mode=mode)
    add("files/usr/lib/intentqos/uninstall.sh", os.path.join(KIT, "files", "usr", "lib", "intentqos", "uninstall.sh"), mode=0o755)
    stamp = hashlib.sha256()
    for arc, data, mode in sorted(entries):
        stamp.update(f"{arc} {mode:o} {len(data)}\n".encode() + data)
    add("BUILD", data=(stamp.hexdigest()[:12] + "\n").encode())      # tells two builds of one version apart: Router Setup installs the other one

    with tarfile.open(path, "w:gz", format=tarfile.USTAR_FORMAT) as tf:
        dirs = set()
        for arc, data, mode in entries:
            parts = arc.split("/")[:-1]
            for i in range(1, len(parts) + 1):
                d = "/".join(parts[:i])
                if d not in dirs:
                    dirs.add(d)
                    ti = tarfile.TarInfo(d)
                    ti.type, ti.mode, ti.mtime = tarfile.DIRTYPE, 0o755, 1700000000
                    tf.addfile(ti)
            ti = tarfile.TarInfo(arc)
            ti.size, ti.mode, ti.mtime, ti.uid, ti.gid = len(data), mode, 1700000000, 0, 0
            tf.addfile(ti, io.BytesIO(data))
    return path


if __name__ == "__main__":
    p = build(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "dist", "router"))
    print(f"{p} ({os.path.getsize(p) // 1024} KiB)")
