#!/usr/bin/env python3
"""Build the IntentQoS home-kit programs into dist/kit/ (needs Go 1.24+, Python 3.11+, Pillow for icons).

    python3 kit/build.py                 # everything: Windows, Linux, macOS
    python3 kit/build.py --only windows  # one platform

Output
  dist/kit/windows/  IntentQoS Start.exe (the one double-click on the operator laptop), IntentQoS Operator Console.exe,
                     IntentQoS Router Setup.exe, IntentQoS Test Kit.exe, IntentQoS 4G Bridge.exe (iPhone fallback)
  dist/kit/linux/    intentqos-start, intentqos-console, intentqos-router-setup, intentqos-testkit, intentqos-4g-bridge
  dist/kit/macos/    the same for Apple silicon and Intel (console uses the system Python 3.11+)
  dist/kit/router/   intentqos-router-<version>.tar.gz (what Router Setup installs; also for manual installs)

The Operator Console carries a private, trimmed Python runtime (python-build-standalone, downloaded once
into kit/.cache) and the controller code, so nothing has to be installed on the operator laptop.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from intentqos import __version__  # noqa: E402

CACHE = os.path.join(HERE, ".cache")
EMBED = os.path.join(HERE, "embed")
DIST = os.path.join(ROOT, "dist", "kit")
PBS_RELEASE, PBS_PYTHON = "20261215", "3.12.16"
PBS = ("https://github.com/astral-sh/python-build-standalone/releases/download/" + PBS_RELEASE
       + "/cpython-" + PBS_PYTHON + "+" + PBS_RELEASE + "-{}-install_only_stripped.tar.gz")
PY_TARGETS = {("windows", "amd64"): "x86_64-pc-windows-msvc", ("linux", "amd64"): "x86_64-unknown-linux-gnu"}
PBS_SHA256 = {  # from the SHA256SUMS file of the same release; a changed archive stops the build
    "x86_64-pc-windows-msvc": "51ce1061f62891598a63d3adefd55d4e6381ac82f2d2dbc7fe352511789831da",
    "x86_64-unknown-linux-gnu": "482ab7e324d42b0701f9ae88a8a86e9591b84a9a89d69e91d760796474609aad",
}
PARTS = {  # tag: (Windows name, Unix name)
    "console": ("IntentQoS Operator Console", "intentqos-console"),
    "router": ("IntentQoS Router Setup", "intentqos-router-setup"),
    "testkit": ("IntentQoS Test Kit", "intentqos-testkit"),
    "bridge": ("IntentQoS 4G Bridge", "intentqos-4g-bridge"),
    "start": ("IntentQoS Start", "intentqos-start"),
}
PLATFORMS = {
    "windows": [("windows", "amd64", "windows")],
    "linux": [("linux", "amd64", "linux")],
    "macos": [("darwin", "arm64", "macos/apple-silicon"), ("darwin", "amd64", "macos/intel")],
}
TRIM = ("Lib/test/", "Lib/idlelib/", "Lib/tkinter/", "Lib/turtledemo/", "Lib/ensurepip/", "Lib/site-packages/", "Lib/lib2to3/",
        "tcl/", "DLLs/_tkinter.pyd", "DLLs/tcl86t.dll", "DLLs/tk86t.dll", "include/", "share/", "lib/tcl", "lib/tk", "lib/itcl",
        "lib/thread", "lib/libtcl", "lib/libtk", "bin/idle", "bin/pip", "bin/pydoc", "bin/2to3", "Scripts/", "libs/")
TRIM_ANY = ("/test/", "/tests/", "/idlelib/", "/tkinter/", "/turtledemo/", "/ensurepip/", "/site-packages/", "/lib2to3/",
            "/__pycache__/", "/config-3.12-", "/pydoc_data/")


def run(cmd, **kw):
    print("+", " ".join(cmd) if isinstance(cmd, list) else cmd)
    subprocess.run(cmd, check=True, **kw)


def payload() -> str:
    out = os.path.join(DIST, "router")
    os.makedirs(out, exist_ok=True)
    p = subprocess.run([sys.executable, os.path.join(ROOT, "router", "build_payload.py"), out], check=True,
                       capture_output=True, text=True).stdout.split()[0]
    shutil.copy(p, os.path.join(EMBED, "router-payload.tar.gz"))
    return p


def app_zip() -> None:
    """The controller code the Operator Console runs (plus the engine modules it imports and the model it signs)."""
    files = []
    for top in ("controller", "intentqos"):
        for dp, dn, fn in os.walk(os.path.join(ROOT, top)):
            dn[:] = [d for d in dn if d not in ("__pycache__", "data")]
            for f in fn:
                if f.endswith((".pyc",)) or f == "controller.toml":
                    continue
                files.append(os.path.relpath(os.path.join(dp, f), ROOT))
    files += ["models/flowclf.iqm", "models/flowclf.report.json", "LICENSE", "THIRD_PARTY_LICENSES.md"]
    with zipfile.ZipFile(os.path.join(EMBED, "app.zip"), "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(files):
            data = open(os.path.join(ROOT, f), "rb").read()
            if f.endswith((".py", ".html", ".js", ".json", ".md", ".txt", ".webmanifest")):
                data = data.replace(b"\r\n", b"\n")
            zi = zipfile.ZipInfo(f.replace(os.sep, "/"), (2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = 0o644 << 16
            z.writestr(zi, data)
    print("app.zip", os.path.getsize(os.path.join(EMBED, "app.zip")) // 1024, "KiB")


def verified(path: str, sha256: str) -> str:
    """The downloaded file, only if it is exactly the one that was reviewed."""
    with open(path, "rb") as f:
        got = hashlib.file_digest(f, "sha256").hexdigest()
    if got != sha256:
        os.replace(path, path + ".bad")
        raise SystemExit(f"{os.path.basename(path)} is not the expected file (SHA-256 {got}, expected {sha256}); kept as .bad")
    return path


def python_zip(goos: str, goarch: str) -> str:
    out = os.path.join(CACHE, f"python-{PBS_PYTHON}-{PBS_RELEASE}-{goos}-{goarch}.zip")
    if os.path.exists(out):
        return out
    trip = PY_TARGETS.get((goos, goarch))
    if not trip:
        open(out, "wb").close()          # macOS: the console uses the system Python
        return out
    os.makedirs(CACHE, exist_ok=True)
    tgz = os.path.join(CACHE, f"cpython-{PBS_PYTHON}-{PBS_RELEASE}-{trip}.tar.gz")
    if not os.path.exists(tgz):
        print("downloading", PBS.format(trip))
        urllib.request.urlretrieve(PBS.format(trip), tgz)
    verified(tgz, PBS_SHA256[trip])
    kept = 0
    with tarfile.open(tgz) as tf, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for m in tf.getmembers():
            name = m.name
            rel = name.split("/", 1)[1] if "/" in name else ""
            if not rel or any(rel.startswith(t) for t in TRIM) or any(t in "/" + rel for t in TRIM_ANY):
                continue
            # Linux: bin/python3 is a static binary; drop its duplicate names and the libpython for embedding
            if rel in ("bin/python", "bin/python3.12", "bin/python3-config", "bin/python3.12-config") \
                    or rel.startswith("lib/libpython") or "_tkinter." in rel or "/_dbm." in rel:
                continue
            if m.isdir():
                continue
            if m.issym():                  # python-build-standalone uses a few symlinks (bin/python3 -> python3.12)
                target = os.path.normpath(os.path.join(os.path.dirname(name), m.linkname))
                try:
                    m2 = tf.getmember(target)
                except KeyError:
                    continue
                data, mode = tf.extractfile(m2).read(), m2.mode
            elif m.isfile():
                data, mode = tf.extractfile(m).read(), m.mode
            else:
                continue
            zi = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zi.external_attr = (mode & 0o777) << 16
            z.writestr(zi, data)
            kept += 1
    print(f"python runtime {goos}/{goarch}: {kept} files, {os.path.getsize(out) // 1024 // 1024} MiB")
    return out


def icons() -> dict:
    """One .ico per program (Windows), drawn from the app icon with a coloured corner mark."""
    from PIL import Image, ImageDraw
    base = Image.open(os.path.join(ROOT, "controller", "web", "pwa", "icon-512.png")).convert("RGBA")
    colours = {"console": (36, 89, 196), "router": (28, 124, 82), "testkit": (194, 90, 12), "bridge": (142, 124, 235),
               "start": (245, 183, 0)}
    out = {}
    os.makedirs(CACHE, exist_ok=True)
    for part, col in colours.items():
        im = base.copy()
        d = ImageDraw.Draw(im)
        d.ellipse([330, 330, 500, 500], fill=col, outline=(255, 255, 255), width=14)
        p = os.path.join(CACHE, f"{part}.ico")
        im.save(p, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
        out[part] = p
    return out


def rsrc_tool() -> str | None:
    gobin = subprocess.run(["go", "env", "GOPATH"], capture_output=True, text=True).stdout.strip() + "/bin"
    exe = os.path.join(gobin, "rsrc")
    if not os.path.exists(exe):
        try:
            run(["go", "install", "github.com/akavel/rsrc@v0.10.2"], cwd=HERE)
        except subprocess.CalledProcessError:
            return None
    return exe if os.path.exists(exe) else None


def build(goos: str, goarch: str, outdir: str, ico: dict, rsrc: str | None) -> None:
    os.makedirs(outdir, exist_ok=True)
    for part, (wname, uname) in PARTS.items():
        if part == "console":
            shutil.copy(python_zip(goos, goarch), os.path.join(EMBED, "python.zip"))
        syso = os.path.join(HERE, "rsrc_windows_amd64.syso")
        if os.path.exists(syso):
            os.remove(syso)
        if goos == "windows" and rsrc:
            run([rsrc, "-ico", ico[part], "-arch", goarch, "-o", syso], cwd=HERE)
        name = wname + ".exe" if goos == "windows" else uname
        ld = f"-s -w -X main.version={__version__}" + (" -H windowsgui" if goos == "windows" else "")
        env = dict(os.environ, GOOS=goos, GOARCH=goarch, CGO_ENABLED="0")
        run(["go", "build", "-trimpath", "-tags", part, "-ldflags", ld, "-o", os.path.join(outdir, name), "."], cwd=HERE, env=env)
        if os.path.exists(syso):
            os.remove(syso)


def _secret(n: int = 3) -> str:
    """xxxx-xxxx-xxxx from letters and digits that read unambiguously (typed from a printout if ever needed)."""
    import secrets
    a = "abcdefghjkmnpqrstuvwxyz23456789"
    return "-".join("".join(secrets.choice(a) for _ in range(4)) for _ in range(n))


def kit_secrets(reuse: str | None = None) -> dict:
    """One set of secrets for the whole build: every platform's kit (Windows and Linux) gets the SAME team PIN,
    router password and Wi-Fi password. Before, each platform drew its own, so a router set up with the Windows kit
    refused the Linux kit's password and the phones were on the other Wi-Fi. `reuse` = an existing
    'IntentQoS Kit Settings.txt': keep its values, so a rebuilt kit still matches a router that is already set up."""
    import secrets
    out = {"PIN": f"{secrets.randbelow(900000) + 100000}", "ROUTER_PASSWORD": _secret(), "WIFI_PASSWORD": _secret()}
    if reuse:
        keys = {"team_pin": "PIN", "router_password": "ROUTER_PASSWORD", "wifi_password": "WIFI_PASSWORD"}
        with open(reuse, encoding="utf-8-sig") as f:
            for ln in f:
                k, _, v = ln.partition("=")
                v = v.split("#", 1)[0].strip()
                if k.strip() in keys and v:
                    out[keys[k.strip()]] = v
    return out


def add_kit_files(outdir: str, crlf: bool, sec: dict) -> None:
    """The settings file (one set of secrets per build, so one build = one team) and the filming-day sheet."""
    for name in sorted(os.listdir(os.path.join(HERE, "dist-files"))):
        text = open(os.path.join(HERE, "dist-files", name), encoding="utf-8").read()
        for k, v in sec.items():
            text = text.replace(f"@{k}@", v)
        if crlf:
            text = text.replace("\r\n", "\n").replace("\n", "\r\n")
        with open(os.path.join(outdir, name), "w", encoding="utf-8", newline="") as f:
            f.write(text)


def kit_zip() -> None:
    """dist/kit/IntentQoS-Kit-Windows.zip: one folder, copied as it is to every laptop."""
    src = os.path.join(DIST, "windows")
    out = os.path.join(DIST, "IntentQoS-Kit-Windows.zip")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name in sorted(os.listdir(src)):
            z.write(os.path.join(src, name), f"IntentQoS Kit/{name}")
    print("kit zip:", out, os.path.getsize(out) // 1024 // 1024, "MiB")


def kit_tgz() -> None:
    """dist/kit/IntentQoS-Kit-Linux.tar.gz: the same folder for Ubuntu (the laptop filmed for the video), with its
    start-here note; the programs keep their execute bit."""
    src = os.path.join(DIST, "linux")
    extra = os.path.join(HERE, "dist-files-linux")
    for name in sorted(os.listdir(extra)):
        shutil.copyfile(os.path.join(extra, name), os.path.join(src, name))
    out = os.path.join(DIST, "IntentQoS-Kit-Linux.tar.gz")
    with tarfile.open(out, "w:gz", compresslevel=9) as t:
        for name in sorted(os.listdir(src)):
            t.add(os.path.join(src, name), f"IntentQoS Kit/{name}")
    print("kit tgz:", out, os.path.getsize(out) // 1024 // 1024, "MiB")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=sorted(PLATFORMS), action="append")
    ap.add_argument("--reuse-settings", metavar="FILE",
                    help="keep the team PIN and passwords of this 'IntentQoS Kit Settings.txt' (a router already set up)")
    a = ap.parse_args()
    sec = kit_secrets(a.reuse_settings)
    os.makedirs(EMBED, exist_ok=True)
    p = payload()
    print("router payload:", p)
    app_zip()
    ico = icons()
    rsrc = rsrc_tool()
    for plat in a.only or list(PLATFORMS):
        for goos, goarch, sub in PLATFORMS[plat]:
            build(goos, goarch, os.path.join(DIST, sub), ico, rsrc)
            add_kit_files(os.path.join(DIST, sub), crlf=goos == "windows", sec=sec)
    if "windows" in (a.only or list(PLATFORMS)):
        kit_zip()
    if "linux" in (a.only or list(PLATFORMS)):
        kit_tgz()
    run([sys.executable, os.path.join(ROOT, "scripts", "sbom.py"), os.path.join(DIST, "parts-list.cdx.json")])
    with open(os.path.join(DIST, "SHA256SUMS.txt"), "w") as f:
        for dp, _, fn in sorted(os.walk(DIST)):
            for x in sorted(fn):
                if x == "SHA256SUMS.txt" or x.endswith((".zip", "-Linux.tar.gz")):
                    continue
                fp = os.path.join(dp, x)
                f.write(f"{hashlib.sha256(open(fp, 'rb').read()).hexdigest()}  {os.path.relpath(fp, DIST)}\n")
    print(open(os.path.join(DIST, "SHA256SUMS.txt")).read())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
