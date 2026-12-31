"""The alarm "the classifier is unsure more often than it used to be" is about the home's traffic, not about one odd connection."""
import random
import unittest
from unittest import mock

from engine_harness import Home


class DriftAlarm(unittest.TestCase):
    def home(self, unsure):
        """A home whose model is unsure exactly about the flows that `unsure(server)` picks."""
        h = Home().__enter__()
        self.addCleanup(h.__exit__)
        ml = h.eng.classifier.ml
        real = ml.predict
        self.batch = []

        def predict(rows, ages, qhats):
            out = real(rows, ages, qhats)
            return [(lab, conf, ["streaming", "bulk"] if unsure(f.remote_ip) else [lab], ph) for f, (lab, conf, _, ph) in zip(self.batch, out)]
        due = h.eng.classifier._due

        def note(f, last, now):
            yes = due(f, last, now)
            if yes:
                self.batch.append(f)
            return yes
        real_classify = h.eng.classifier.classify

        def classify(*a, **k):
            self.batch = []
            return real_classify(*a, **k)
        for obj, name, fn in ((ml, "predict", predict), (h.eng.classifier, "_due", note), (h.eng.classifier, "classify", classify)):
            p = mock.patch.object(obj, name, fn)
            p.start()
            self.addCleanup(p.stop)
        return h

    def live(self, h, rounds, rnd, odd=0.0):
        """Rounds of twenty short connections; `odd`: the share of them that go to servers the model cannot place (77.x)."""
        for _ in range(rounds):
            fl = [h.flow(f"192.168.50.{rnd.randint(10, 17)}", f"{77 if rnd.random() < odd else 23}.{rnd.randint(1, 250)}.{rnd.randint(1, 250)}.9", 6, 443, 40, 1100, 20, 80, syn=True)
                  for _ in range(20)]
            h.run(3)
            for f in fl:
                h.stop(f)
            h.run(1)
            h.now += 60
            h.run(1)

    def alarms(self, h):
        return [e["msg"] for e in h.eng.events.buf if e["kind"] == "drift"]

    def test_one_odd_connection_is_no_change_of_traffic(self):
        h, rnd = self.home(lambda ip: ip.startswith("77.")), random.Random(1)
        self.live(h, 12, rnd)
        h.flow("192.168.50.12", "77.1.1.1", 6, 443, 300, 1400, 100, 60, syn=True)      # an hour of something it cannot place
        self.live(h, 30, rnd)
        self.assertEqual(self.alarms(h), [])

    def test_a_few_odd_ones_as_always_are_no_change_either(self):
        h, rnd = self.home(lambda ip: ip.startswith("77.")), random.Random(2)
        self.live(h, 60, rnd, odd=0.1)
        self.assertEqual(self.alarms(h), [])

    def test_a_new_kind_of_traffic_is_noticed(self):
        h, rnd = self.home(lambda ip: ip.startswith("77.")), random.Random(3)
        self.live(h, 15, rnd, odd=0.05)
        self.assertEqual(self.alarms(h), [])
        self.live(h, 8, rnd, odd=0.6)
        self.assertEqual(len(self.alarms(h)), 1)


if __name__ == "__main__":
    unittest.main()
