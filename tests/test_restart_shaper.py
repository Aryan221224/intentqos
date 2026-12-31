"""Starting over queues that somebody left behind: an engine that stopped, a watchdog's safe plan, another shaper.
(Found on OpenWrt 25.12.6: after a restart the engine never came up again, because the kernel refuses to replace a root
queue by one of another kind under the same handle.)"""
import os
import sys
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tests")]

from intentqos import config as C  # noqa: E402
from intentqos import enforce as E  # noqa: E402

KNOWN = ("fq_codel", "cake", "htb", "bfifo", "pfifo")


class Kernel:
    """The rules of `tc qdisc` that matter here."""
    def __init__(self, **roots):
        self.root, self.touched = dict(roots), []

    def tc(self, words):
        w = list(words)
        if w[0] != "qdisc" or "root" not in w:
            return 0, ""
        verb, dev = w[1], w[w.index("dev") + 1]
        self.touched.append(dev)
        if verb == "del":
            return (0, "") if self.root.pop(dev, None) else (2, "Error: Cannot delete qdisc with handle of zero.")
        kind = w[w.index("handle") + 2] if "handle" in w else w[w.index("root") + 1]
        if kind not in KNOWN:
            return 2, "Error: Specified qdisc kind is unknown."
        if self.root.get(dev) not in (None, kind):
            return 2, "Error: Invalid qdisc name: must match existing qdisc."
        self.root[dev] = kind
        return 0, ""

    def run(self, cmd, input=None, **kw):
        if cmd[0] != "tc":
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        lines = [ln.split() for ln in input.splitlines() if ln.strip()] if "-batch" in cmd else [cmd[1:]]
        for ln in lines:
            if ln[0] in ("-s", "-j"):
                ln = [x for x in ln if not x.startswith("-")]
                if ln[1] == "show":
                    dev = ln[ln.index("dev") + 1]
                    return types.SimpleNamespace(returncode=0, stdout=f'[{{"kind": "{self.root[dev]}", "handle": "1:", "root": true}}]' if self.root.get(dev) else "[]", stderr="")
            rc, err = self.tc(ln)
            if rc:
                return types.SimpleNamespace(returncode=rc, stdout="", stderr=err)
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")


def start(kernel, backend="auto"):
    cfg = C.load(None)
    cfg["enforce"]["backend"] = backend
    with mock.patch.object(E.subprocess, "run", kernel.run), mock.patch.object(E, "tx_queues", lambda dev: 1):
        b = E.choose_backend(cfg, "lan0", "wan0")
        chosen = dict(kernel.root)
        b.setup(E.safe_plan(cfg))
    return b, chosen


class Restart(unittest.TestCase):
    def test_the_same_shaper_comes_up_whatever_was_there(self):
        for left in ({}, {"lan0": "htb", "wan0": "htb"}, {"lan0": "cake", "wan0": "cake"}, {"lan0": "cake", "wan0": "htb"}, {"lan0": "fq_codel"}):
            k = Kernel(**left)
            b, _ = start(k)
            self.assertEqual((b.name, b.leaf, b.host_leaf, b.l4s), ("htb", "fq_codel", True, True), left)
            self.assertEqual({d: k.root[d] for d in ("lan0", "wan0")}, {"lan0": "htb", "wan0": "htb"}, left)

    def test_trying_what_the_kernel_can_do_leaves_the_running_queues_alone(self):
        _, chosen = start(Kernel(lan0="htb", wan0="htb"))
        self.assertEqual(chosen, {"lan0": "htb", "wan0": "htb"})

    def test_cake_takes_over_from_a_class_tree(self):
        k = Kernel(lan0="htb", wan0="htb")
        b, _ = start(k, "cake")
        self.assertEqual((b.name, k.root["lan0"], k.root["wan0"]), ("cake", "cake", "cake"))


class ProcessorFull(unittest.TestCase):
    def test_the_engine_can_change_to_queues_that_need_less_work(self):
        from engine_harness import Home
        with Home() as h:
            b, e = h.eng.backend, h.eng
            b.host_leaf, set_up = True, []
            real = b.setup
            b.setup = lambda plan: set_up.append(b.host_leaf) or real(plan)
            e.care.vitals.packets_fill_a_core = True
            e.care.vitals.read = lambda wifi=True: []
            self.assertTrue(e.care.facts()["cpu_full"])
            self.assertTrue(e.care.hands.do("simpler_queues"))
            self.assertEqual(set_up, [False])
            self.assertFalse(e.care.facts()["cpu_full"], "there is nothing simpler left")
            self.assertFalse(e.care.hands.do("simpler_queues"))


if __name__ == "__main__":
    unittest.main()
