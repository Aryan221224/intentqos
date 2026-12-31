"""Remote care: restarts, a reboot, logs without private details, and a software update that undoes itself."""
import hashlib
import io
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from intentqos import remote as R  # noqa: E402


class Restarts(unittest.TestCase):
    def setUp(self):
        self.ran = []
        self.busy = False
        self.rc = R.RemoteCare(run=lambda c, detach=False: self.ran.append((" ".join(c), detach)) or "", in_use=lambda: self.busy)

    def test_only_known_services_can_be_restarted(self):
        self.assertTrue(self.rc.restart({"service": "dns"})["ok"])
        self.assertEqual(self.ran[0][0], "/etc/init.d/dnsmasq restart")
        self.assertFalse(self.rc.restart({"service": "; rm -rf /"})["ok"])
        self.assertEqual(len(self.ran), 1)

    def test_a_restart_is_never_cut_off_between_stop_and_start(self):
        for service in R.SERVICES:
            self.assertTrue(self.rc.restart({"service": service, "force": True})["ok"])
            self.assertTrue(self.ran[-1][1], f"{service}: a script of its own, without a time limit")

    def test_nobody_is_cut_off_in_the_middle_of_a_call(self):
        self.busy = True
        r = self.rc.reboot({})
        self.assertFalse(r["ok"])
        self.assertIn("call", r["error"])
        self.assertTrue(self.rc.reboot({"force": True})["ok"])
        self.assertIn("reboot", self.ran[-1][0])
        self.assertTrue(self.ran[-1][1], "the answer goes out before the router restarts")

    def test_logs_leave_the_house_without_names_and_addresses(self):
        log = ("Tue dnsmasq-dhcp: DHCPACK(br-lan) 192.168.1.23 a4:83:e7:12:34:56 Ashas-iPhone\n"
               "Tue hostapd: wlan0: STA a4:83:e7:12:34:56 WPA: pairwise key handshake completed\n"
               "Tue pppd: remote IP address 49.37.201.14 password='hunter2 x' psk=abcd1234\n"
               "Tue odhcpd: assigned 2401:4900:1c5a:77aa:1234:5678:9abc:def0/128\n"
               "Tue dnsmasq: query[A] bank.example.in from 192.168.1.23\n")
        self.rc.run = lambda c, detach=False: log
        out = "\n".join(self.rc.logs({"lines": 50})["lines"])
        for private in ("12:34:56", "Ashas-iPhone", "49.37.201.14", "hunter2", "abcd1234", "1234:5678:9abc", "bank.example.in"):
            self.assertNotIn(private, out)
        self.assertIn("a4:83:e7", out, "the maker of the device helps support")
        self.assertIn("handshake completed", out)


def package(files, evil=None):
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w:gz") as t:
        for n, d in files.items():
            i = tarfile.TarInfo(n)
            i.size = len(d)
            t.addfile(i, io.BytesIO(d))
        if evil:
            t.addfile(evil)
    return b.getvalue()


class Update(unittest.TestCase):
    """The trial script runs for real here, against a make-believe service."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.up = R.Updater(slots=f"{self.d}/slots", state=f"{self.d}/etc", tmp=f"{self.d}/tmp")

    def test_a_package_is_unpacked_only_inside_its_own_folder(self):
        ok = self.up.unpack(package({"intentqos/__init__.py": b'__version__ = "9.9"\n', "intentqos/daemon.py": b"", "models/flowclf.iqm": b"x"}), "9.9")
        self.assertTrue(os.path.exists(f"{ok}/intentqos/daemon.py"))
        for bad in ("../../etc/passwd", "/etc/passwd"):
            with self.assertRaises(ValueError):
                self.up.unpack(package({"intentqos/daemon.py": b"", bad: b"x"}), "9.8")
        link = tarfile.TarInfo("intentqos/x")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/shadow"
        with self.assertRaises(ValueError):
            self.up.unpack(package({"intentqos/daemon.py": b""}, link), "9.7")
        with self.assertRaises(ValueError):
            self.up.unpack(package({"something": b""}), "9.6")

    def trial(self, healthy_version, **extra):
        """A service that answers with the version of the slot it was started from, unless that version is broken."""
        s = f"{self.d}/svc"
        with open(s, "w") as f:
            f.write(f"""#!/bin/sh
S=$(cat {self.d}/etc/slot.trial 2>/dev/null || cat {self.d}/etc/slot 2>/dev/null || echo factory)
echo "$S" >> {self.d}/starts
""")
        h = f"{self.d}/health"
        with open(h, "w") as f:
            f.write(f"""#!/bin/sh
S=$(cat {self.d}/etc/slot.trial 2>/dev/null || cat {self.d}/etc/slot 2>/dev/null || echo factory)
case "$S" in *{healthy_version}*|factory) echo '{{"ok": true, "version": "'$(basename "$S")'", "shaping": true}}';; esac
""")
        os.chmod(s, 0o755)
        os.chmod(h, 0o755)
        slot = self.up.unpack(package({"intentqos/__init__.py": b"", "intentqos/daemon.py": b""}), "2.1.0")
        env = {**os.environ, "IQ_ETC": f"{self.d}/etc", "IQ_TMP": f"{self.d}/tmp", "IQ_SERVICE": s, "IQ_HEALTH": h, "IQ_WAIT": "4", "IQ_PAUSE": "0.2", **extra}
        subprocess.run(["sh", R.TRIAL, slot, "2.1.0"], env=env, timeout=60, check=False)
        return self.up.status(), open(f"{self.d}/starts").read().split()

    def test_a_version_that_never_answers_is_given_up_early(self):
        import time
        t = time.monotonic()
        st, _ = self.trial("never", IQ_WAIT="30", IQ_SILENT="2")
        self.assertEqual(st["result"], "taken back")
        self.assertLess(time.monotonic() - t, 12)

    def test_a_good_version_stays(self):
        st, starts = self.trial("2.1.0")
        self.assertEqual(st["result"], "installed", st)
        self.assertTrue(open(f"{self.d}/etc/slot").read().strip().endswith("2.1.0"))
        self.assertFalse(os.path.exists(f"{self.d}/etc/slot.trial"))
        self.assertEqual(len(starts), 1)

    def test_a_broken_version_takes_itself_back_out(self):
        st, starts = self.trial("never")
        self.assertEqual(st["result"], "taken back", st)
        self.assertFalse(os.path.exists(f"{self.d}/etc/slot"))
        self.assertFalse(os.path.exists(f"{self.d}/etc/slot.trial"))
        self.assertEqual(starts[-1], "factory", "the old version runs again")

    def test_the_download_must_be_the_signed_one(self):
        blob = package({"intentqos/daemon.py": b""})
        with self.assertRaises(ValueError):
            self.up.check(blob, hashlib.sha256(b"other").hexdigest(), len(blob))
        self.up.check(blob, hashlib.sha256(blob).hexdigest(), len(blob))


class AgainstTheConsole(unittest.TestCase):
    """A real agent talking to a real console over HTTP; only the router's own commands are recorded, not run."""

    def setUp(self):
        import threading
        from http.server import ThreadingHTTPServer
        from controller import security as S
        from controller import server as SV
        from controller.core import Controller
        from controller.kit import Kit
        from intentqos import config as C
        from intentqos.agent import Agent
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        cfg = dict(SV.DEFAULTS, data_dir=f"{self.d}/c", listen="127.0.0.1:8443", ui_listen="", kit={"enabled": False})
        self.ctl = Controller(cfg)
        self.ctl.kit = Kit(self.ctl, cfg)
        db = self.ctl.db
        db.x("INSERT INTO plans (code, name, down_mbit, up_mbit, boost_minutes, price_inr) VALUES ('H','Home',100,20,480,699)")
        db.x("INSERT INTO profiles (name, version, settings, description, created_by, created) VALUES ('default',1,'{}','','t',0)")
        db.x("INSERT INTO subscribers (account, name, phone, plan_id, created) VALUES ('SN-1','Asha','9800000001',1,0)")
        db.x("INSERT INTO gateways (serial, claim_hash, subscriber_id, profile_id) VALUES ('R1',?,1,1)", (S.h("CLAIM"),))
        srv = ThreadingHTTPServer(("127.0.0.1", 0), SV.make_handler(self.ctl))
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        c = C.load(None)
        c["_root"] = self.d
        c["agent"].update(controller_url=f"http://127.0.0.1:{srv.server_address[1]}", serial="R1", claim_code="CLAIM", release_pubkey=self.ctl.key.pub_hex,
                          allow_http=True)
        c["software"]["slots_dir"] = f"{self.d}/slots"
        self.a = Agent(c)
        self.a._engine = lambda *a, **k: (200, {})                 # no engine runs here
        self.a.enroll()
        self.ran = []
        self.a.care.run = lambda cmd, detach=False: self.ran.append(" ".join(cmd)) or "Tue pppd: remote IP address 49.37.201.14\n"
        self.busy = False
        self.a.care.in_use = lambda: self.busy

    def order(self, kind, args):
        """What the console sends when staff ask, carried out by the agent."""
        self.ctl.enqueue(1, kind, args, "noc")
        cmd = self.ctl.take_commands(1)[-1]
        return cmd, self.a.execute(cmd)

    def test_a_signed_order_is_carried_out_once(self):
        cmd, r = self.order("restart", {"body": {"do": "restart", "service": "wifi"}})
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.ran, ["wifi reload"])
        self.assertFalse(self.a.execute(cmd)["ok"], "the same order again is a replay")
        forged = {"kind": "reboot", "args": {"envelope": {**cmd["args"]["envelope"], "body": {"do": "reboot"}}}}
        self.assertFalse(self.a.execute(forged)["ok"])
        self.assertEqual(self.ran, ["wifi reload"])

    def test_logs_need_the_households_consent(self):
        self.assertFalse(self.order("logs", {"lines": 50})[1]["ok"])
        self.a.execute({"kind": "set_level", "args": {"level": "diagnostic", "minutes": 60}})
        r = self.order("logs", {"lines": 50})[1]
        self.assertTrue(r["ok"])
        self.assertNotIn("49.37.201.14", str(r))

    def test_an_update_is_loaded_and_then_tried(self):
        files = {}
        for dp, _dn, fn in os.walk(os.path.join(ROOT, "intentqos")):
            for f in fn:
                if f.endswith((".py", ".sh", ".html", ".woff")):
                    p = os.path.join(dp, f)
                    files[os.path.relpath(p, ROOT)] = open(p, "rb").read()
        files["models/flowclf.iqm"] = open(os.path.join(ROOT, "models", "flowclf.iqm"), "rb").read()
        self.ctl.add_software("2.1.0", package(files), "", "admin")
        started = []
        self.a.updater.start_trial = lambda slot, v: started.append((slot, v))
        rid = self.ctl.create_rollout("software", "2.1.0", "2.1.0 for everyone", [{"pct": 100, "min_minutes": 0}], "admin")
        cmd = self.ctl.take_commands(1)[-1]
        r = self.a.execute(cmd)
        self.assertTrue(r["ok"], r)
        self.assertEqual(started[0][1], "2.1.0")
        self.ctl.store_results(self.ctl.gw(1), [{"id": cmd["id"], "result": r}])
        self.assertEqual(self.ctl.db.val("SELECT status FROM rollout_members WHERE rollout_id=?", (rid,)), "pending", "not yet proven")
        self.ctl._software_result(self.ctl.gw(1), {"version": "2.1.0", "result": "taken back", "why": "it does not answer", "t": 1})
        self.assertEqual(self.ctl.db.val("SELECT status FROM rollout_members WHERE rollout_id=?", (rid,)), "failed")
        self.ctl.rollout_tick()
        self.assertEqual(self.ctl.db.val("SELECT status FROM rollouts WHERE id=?", (rid,)), "rolled_back")

    def test_a_version_that_does_not_load_is_never_started(self):
        self.ctl.add_software("2.2.0", package({"intentqos/__init__.py": b"", "intentqos/daemon.py": b"import nothing_like_this\n"}), "", "admin")
        self.ctl.create_rollout("software", "2.2.0", "bad", [{"pct": 100, "min_minutes": 0}], "admin")
        self.a.updater.start_trial = lambda *a: self.fail("started")
        r = self.a.execute(self.ctl.take_commands(1)[-1])
        self.assertFalse(r["ok"])
        self.assertIn("does not load", r["error"])


if __name__ == "__main__":
    unittest.main()
