"""Remote care by the operator: restart a service, reboot, read the log, update the software.

Every order comes signed and bound to this router (release.check_instruction, checked by the agent). On top of that:

* a restart or reboot is refused while somebody is in a call or a game, unless the operator insists,
* logs leave the house only with the household's consent, and without device names, passwords, visited names and full
  addresses,
* an update is tried, not trusted: the new version starts next to the old one, has to answer and shape traffic for three
  checks in a row, and otherwise the old version comes back by itself (trial.sh). A power cut during the trial also ends
  with the old version.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile

TRIAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "trial.sh")
SERVICES = {
    "intentqos": ["/etc/init.d/intentqos", "restart"], "dns": ["/etc/init.d/dnsmasq", "restart"], "firewall": ["/etc/init.d/firewall", "restart"],
    "wifi": ["wifi", "reload"], "internet": ["ifup", "wan"], "clock": ["/etc/init.d/sysntpd", "restart"],
}
_MAC = re.compile(r"\b([0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){2})(?::[0-9A-Fa-f]{2}){3}\b")
_IP4 = re.compile(r"\b(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})\b")
_IP6 = re.compile(r"\b((?:[0-9A-Fa-f]{1,4}:){2})(?:[0-9A-Fa-f]{0,4}:){1,5}[0-9A-Fa-f]{0,4}(?=[\s/,)\]]|$)")
_SECRET = re.compile(r"((?:pass(?:word|phrase)?|psk|key|secret|token|pin)\s*[=:]\s*)('[^']*'|\"[^\"]*\"|\S+)", re.I)


def _run(cmd: list[str], detach: bool = False) -> str:
    if detach:                                     # the answer goes out first, then the router does it
        subprocess.Popen(["sh", "-c", "sleep 2; exec \"$@\"", "care", *cmd], start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return ""
    return subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout


def redact(line: str) -> str:
    """One log line without what identifies the household."""
    line = _SECRET.sub(r"\1(hidden)", line)
    line = re.sub(r"(DHCP(?:ACK|REQUEST|DISCOVER|OFFER|INFORM)\S* \S+ (?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}) \S+", r"\1 (name)", line)
    line = re.sub(r"(query\[\w+\]|reply|cached|forwarded|config) \S+", r"\1 (site)", line)
    line = _MAC.sub(r"\1:xx:xx:xx", line)
    line = _IP6.sub(r"\1…", line)
    return _IP4.sub(lambda m: m.group(0) if m.group(1) in ("10", "127", "192", "172", "0", "255") else f"{m.group(1)}.{m.group(2)}.x.x", line)


class RemoteCare:
    def __init__(self, run=_run, in_use=lambda: False):
        self.run, self.in_use = run, in_use

    def _free(self, a: dict) -> dict | None:
        if self.in_use() and not a.get("force"):
            return {"ok": False, "in_use": True, "error": "somebody is in a call or a game right now; try again later, or insist"}
        return None

    def restart(self, a: dict) -> dict:
        cmd = SERVICES.get(str(a.get("service")))
        if not cmd:
            return {"ok": False, "error": f"unknown service (there are: {', '.join(SERVICES)})"}
        if a["service"] not in ("dns", "clock"):
            no = self._free(a)
            if no:
                return no
        self.run(cmd, detach=True)                     # (on its own: a restart that is cut off after the stop leaves the home without the service)
        return {"ok": True, "restarted": a["service"]}

    def reboot(self, a: dict) -> dict:
        no = self._free(a)
        if no:
            return no
        self.run(["reboot"], detach=True)
        return {"ok": True, "rebooting": True}

    def logs(self, a: dict) -> dict:
        n = max(10, min(500, int(a.get("lines", 200))))
        out = self.run(["logread", "-l", str(n)]) or ""
        return {"ok": True, "lines": [redact(x) for x in out.splitlines()[-n:]]}


class Updater:
    def __init__(self, slots: str = "/usr/lib/intentqos-versions", state: str = "/etc/intentqos", tmp: str = "/tmp/intentqos"):  # nosec B108 -- RAM disk
        self.slots, self.state, self.tmp = slots, state, tmp

    @staticmethod
    def check(blob: bytes, sha256: str, size: int) -> None:
        if len(blob) != int(size) or hashlib.sha256(blob).hexdigest() != sha256:
            raise ValueError("the download is not the signed package")

    def unpack(self, blob: bytes, version: str) -> str:
        """The package in a folder of its own; anything but plain files inside it is refused."""
        if not re.fullmatch(r"[0-9A-Za-z][0-9A-Za-z.+-]{0,40}", version):
            raise ValueError("not a version")
        slot = os.path.join(self.slots, version)
        shutil.rmtree(slot, ignore_errors=True)
        with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as t:
            ms = t.getmembers()
            for m in ms:
                p = os.path.normpath(m.name)
                if p.startswith(("/", "..")) or not (m.isfile() or m.isdir()):
                    raise ValueError(f"the package contains something that does not belong there: {m.name}")
            if "intentqos/daemon.py" not in {os.path.normpath(m.name) for m in ms} or sum(m.size for m in ms) > 40 << 20:
                raise ValueError("this is not an IntentQoS package")
            for m in ms:
                if m.isfile():
                    dst = os.path.join(slot, os.path.normpath(m.name))
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    with open(dst, "wb") as f:
                        shutil.copyfileobj(t.extractfile(m), f)
                    os.chmod(dst, 0o755 if m.mode & 0o100 else 0o644)
        return slot

    @staticmethod
    def self_test(slot: str) -> str | None:
        """Load the new version once, outside the service. None when it is fine."""
        code = "import intentqos.daemon, intentqos.agent, intentqos.api, intentqos.treemodel as T; T.TreeModel('models/flowclf.iqm')"
        r = subprocess.run([sys.executable, "-B", "-c", code], cwd=slot, env={**os.environ, "PYTHONPATH": slot}, capture_output=True, text=True, timeout=120)
        return None if r.returncode == 0 else (r.stderr.strip().splitlines() or ["it does not load"])[-1][:200]

    def start_trial(self, slot: str, version: str) -> None:
        subprocess.Popen(["sh", TRIAL, slot, version], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def tidy(self) -> None:
        """Keep the version in use and the one before it."""
        used = set()
        for f in ("slot", "slot.trial"):
            try:
                with open(os.path.join(self.state, f)) as h:
                    used.add(os.path.basename(h.read().strip()))
            except OSError:
                pass
        try:
            old = sorted((d for d in os.listdir(self.slots) if d not in used), key=lambda d: os.path.getmtime(os.path.join(self.slots, d)))
        except OSError:
            return
        for d in old[:-1]:
            shutil.rmtree(os.path.join(self.slots, d), ignore_errors=True)

    def status(self) -> dict:
        try:
            with open(os.path.join(self.state, "update.json")) as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}
