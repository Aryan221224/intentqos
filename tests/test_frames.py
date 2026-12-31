"""The picture-on-time measure for cloud games (testbed/analysis.py)."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

try:
    import numpy as np
    from testbed import analysis as A
except ImportError:
    np = None


@unittest.skipIf(np is None, "numpy is only on the test machine")
class Frames(unittest.TestCase):
    def rec(self, delay, drop=()):
        tx, rx, seq = [], [], []
        for i in range(600):
            for k in range(40):
                n = i * 40 + k
                if n in drop:
                    continue
                tx.append(100 + i / 60)
                rx.append(100 + i / 60 + 0.010 + k * 0.0001 + delay(i))
                seq.append(n)
        return np.array(tx), np.array(rx), np.array(seq, dtype=float)

    def test_on_time(self):
        m = A.frame_metrics(self.rec(lambda i: 0.0), 100, 110)
        self.assertEqual((m["frames"], round(m["late_pct"], 1)), (600, 0.0))
        self.assertAlmostEqual(m["frame_ms_p50"], 13.9, places=1)

    def test_a_queue_every_second_and_a_lost_packet(self):
        m = A.frame_metrics(self.rec(lambda i: 0.030 if i % 60 < 6 else 0.0, drop={40 * 30 + 5}), 100, 110)
        self.assertAlmostEqual(m["late_pct"], 10.0 + 100 / 600, places=1)


if __name__ == "__main__":
    unittest.main()
