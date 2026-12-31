"""The long run's own questions (testbed/soak.py): what it must notice, and what is only the start."""
import unittest

from testbed.soak import day, verdict

RING, KERNEL = "native helper", "kernel flow engine (eBPF)"


def rows(captures, **more):
    out = []
    for i, c in enumerate(captures):
        out.append({"h": round(6 + i / 6, 2), "engine_mb": 34.0, "helper_mb": 7.8, "probes_mb": 0.2, "watchdog_mb": 19.0, "slab_mb": 13.0, "fds": 17, "threads": 3,
                    "queues": 18, "files_kb": 5, "marks": 0, "engine_n": 1, "helper_n": 2 if c == RING else 1, "probes_n": 1, "capture": c, "down": 90.0, **more})
    return out


def failed(rs, calls=(), errors=()):
    return [c["name"] for c in verdict(rs, list(calls), list(errors)) if not c["ok"]]


class Verdict(unittest.TestCase):
    def test_a_good_run(self):
        self.assertEqual(failed(rows([KERNEL] * 40)), [])

    def test_the_kernel_takes_over_once_there_is_traffic_to_compare(self):
        """Both ways of counting run side by side until they have seen the same packets; in a home where nobody is up that takes a while."""
        self.assertEqual(failed(rows([RING] * 12 + [KERNEL] * 30)), [])

    def test_falling_back_later_is_a_fault(self):
        self.assertIn("the same way of counting from the moment the kernel took over", failed(rows([RING] + [KERNEL] * 30 + [RING] * 3)))

    def test_never_taking_over_is_a_fault_when_it_was_asked_for(self):
        self.assertIn("counting inside the kernel began", failed(rows([RING] * 40)))
        packets = rows(["native helper"] * 40, helper_n=1)
        self.assertEqual([c["name"] for c in verdict(packets, [], [], kernel=False) if not c["ok"]], [])

    def test_a_second_helper_later_is_a_fault(self):
        rs = rows([KERNEL] * 40)
        rs[30]["helper_n"] = 2
        self.assertIn("one helper, one prober, one engine at every look", failed(rs))

    def test_growth_is_a_fault(self):
        rs = rows([KERNEL] * 60)
        for i, r in enumerate(rs):
            r["engine_mb"] = 34 + i * 0.3
        self.assertIn("engine: memory stays", failed(rs))

    def test_a_bad_call_is_a_fault(self):
        self.assertIn("calls on the good line stay good", failed(rows([KERNEL] * 9), calls=[{"name": "c", "calm_down": 38.0, "calm_up": 10.0}]))


class Day(unittest.TestCase):
    def test_every_day_is_another_one_with_the_same_household(self):
        import random
        rnd = random.Random(2026)
        a, b = day(rnd, 0), day(rnd, 1)
        kinds = lambda d: {x[2][1].split("_", 1)[1] for x in d if x[1] == "flow" and "browse" not in x[2][1]}       # noqa: E731
        self.assertEqual(kinds(a), kinds(b))
        self.assertNotEqual([x[0] for x in a], [x[0] for x in b])


if __name__ == "__main__":
    unittest.main()
