"""The test network's flows: over IPv4, over IPv6, or mixed as in most homes that have both; and gone when they are stopped."""
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from testbed import testbed as TB  # noqa: E402
from testbed import traffic  # noqa: E402
from testbed.runner import Run  # noqa: E402


class Flows(unittest.TestCase):
    def started(self, ip: str | None) -> dict:
        """name of a flow -> (source, destination) it was started with"""
        run, got = Run(tempfile.mkdtemp()), {}
        with mock.patch.object(run, "at", lambda t, fn, *a: fn(*a)), mock.patch.object(run, "spawn", lambda ns, args, log=None: got.update({args[5]: args})), \
                mock.patch.dict(os.environ, {"IQ_IP": ip} if ip else {}):
            if not ip:
                os.environ.pop("IQ_IP", None)
            for kind in ("voip", "video", "gaming", "cloud", "bulk", "abr", "web"):
                run.flow(0, kind, kind, "laptop", 5)
        val = lambda a, k: a[a.index(k) + 1]                                                                          # noqa: E731
        return {n: (val(a, "--src"), val(a, "--dst")) for n, a in got.items()}

    V4, V6 = (TB.device_ip("laptop"), TB.SERVER4), (TB.device_ip("laptop", v6=True), TB.SERVER6)

    def test_ipv4_unless_asked(self):
        self.assertEqual(set(self.started(None).values()), {self.V4})

    def test_a_whole_evening_over_ipv6(self):
        got = self.started("6")
        self.assertEqual((len(got), set(got.values())), (7, {self.V6}))

    def test_a_home_with_both(self):
        got = self.started("mixed")
        self.assertEqual({k for k, v in got.items() if v == self.V4}, {"voip", "gaming"})
        self.assertEqual({k for k, v in got.items() if v == self.V6}, {"video", "cloud", "bulk", "abr", "web"})


class Goodbye(unittest.TestCase):
    def test_the_other_side_stops_when_somebody_hangs_up(self):
        """The lab's buttons stop an app by ending its program. Its server went on sending for the rest of an hour: after "reset" the next call shared
        its lane with the picture of the one before, and the engine said of a boosted laptop that it waited."""
        with tempfile.TemporaryDirectory() as d:
            srv = traffic.UdpServer(d)
            self.addCleanup(srv.sock.close)
            threading.Thread(target=srv.serve, daemon=True).start()
            for kind in ("video", "cloud"):
                p = subprocess.Popen([sys.executable, "-m", "testbed.traffic", kind, "--name", kind, "--src", "127.0.0.1", "--dst", "127.0.0.1", "--duration", "60", "--out", d], cwd=ROOT)
                self.assertTrue(self.until(lambda: any(len(f["seq"]) > 5 for f in srv.flows.values()), 10), kind)
                p.terminate()
                self.assertEqual(p.wait(5), 143)
                self.assertTrue(self.until(lambda: not srv.flows, 5), f"{kind}: still sending")

    @staticmethod
    def until(test, seconds: float) -> bool:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if test():
                return True
            time.sleep(0.05)
        return False


if __name__ == "__main__":
    unittest.main()
