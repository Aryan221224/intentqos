"""The no-QoS test window: shaping is off, measuring goes on, and a child's pause still holds."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine_harness import Home  # noqa: E402

LAP, PC = "192.168.50.10", "192.168.50.12"


class TestWindow(unittest.TestCase):
    def test_the_call_is_scored_while_the_qos_is_off(self):
        with Home() as h:
            h.video_call(LAP)
            h.download(PC, 60)
            h.run(15)
            good = min(h.quality(LAP))
            self.assertGreaterEqual(good, 80)
            t = h.eng.snapshot["t"]
            rate = h.eng.estimator.down.rate
            with h.clock():
                h.eng.set_bypass(True, 5, "a test")
            h.delay["down"] = 260.0                         # the queue at the provider fills
            h.run(150)
            self.assertFalse(h.eng.backend.up_, "nothing may be shaped in the window")
            self.assertGreater(h.eng.snapshot["t"], t + 60, "the screen keeps its clock")
            self.assertLess(min(h.quality(LAP)), 60)
            self.assertEqual(h.eng.estimator.down.rate, rate, "the window teaches the speed control nothing")
            self.assertTrue(h.eng.history.buf[-1].get("off"))
            c = h.eng.explain_day(1)["causes"]
            self.assertEqual(c[0]["cause"], "qos_off", c)
            self.assertIn("a test", c[0]["what"]["en"])

    def test_a_paused_device_stays_paused(self):
        with Home() as h:
            h.run(2)
            h.eng.pause_device(PC, None)
            h.nft.clear()
            with h.clock():
                h.eng.set_bypass(True, 5, "a test")
            text = "\n".join(i for _, i in h.nft)
            self.assertIn(f"paused4 {{ {PC}", text)
            self.assertIn("paused4 { type ipv4_addr", text)
            self.assertIn("@paused4 drop", text)
            self.assertNotIn("meta priority set 1:", text, "no traffic classes in the window")

    def test_shaping_returns_and_learns_again(self):
        with Home() as h:
            h.download(PC, 60)
            h.run(5)
            with h.clock():
                h.eng.set_bypass(True, 0.25, "a test")
            h.delay["down"] = 240.0
            h.run(15.6)
            h.delay["down"] = 0.0
            h.run(3)
            self.assertIsNone(h.eng.bypass_until)
            self.assertTrue(h.eng.backend.up_)
            h.run(5)
            self.assertNotIn("off", h.eng.history.buf[-1])
            self.assertGreater(h.eng.estimator.down.rate, 80000, "the queue of the window is not held against the line")

    def test_however_long_the_queue_of_the_window_takes_to_empty(self):
        for left in (0.2, 0.6, 0.8, 1.0, 1.2, 1.6, 2.4):
            with Home() as h:
                h.download(PC, 60)
                h.run(3)
                with h.clock():
                    h.eng.set_bypass(True, 0.25, "a test")
                h.delay["down"] = 240.0
                h.run(15.0 + left)
                h.delay["down"] = 0.0
                h.run(12)
                self.assertGreater(h.eng.estimator.down.rate, 80000, f"{left} s")


if __name__ == "__main__":
    unittest.main()
