"""The evidence report: what it writes must be true and readable by everybody who reads it."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    import numpy  # noqa: F401
    import scipy  # noqa: F401
except ImportError as e:
    raise unittest.SkipTest(f"the report needs numpy and scipy: {e}") from None

from testbed import report as R  # noqa: E402


def runs(**arms):
    """arm -> values of one metric (seconds the TVs stood still), as the harness leaves them."""
    return {"s6_everyone": {a: [{"tv_rebuffer_s_total": v, "seed": i + 1} for i, v in enumerate(x)] for a, x in arms.items()}}


class Report(unittest.TestCase):
    def patch(self, where, name, value):
        p = mock.patch.object(where, name, value)
        p.start()
        self.addCleanup(p.stop)

    def folder(self) -> str:
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        return d.name

    def test_the_summary_is_json_that_a_browser_reads(self):
        """Where every run of both sides gave the same number there is nothing to test: no p-value, not NaN (JSON has none, and the console could not read the page)."""
        s = R.summarise(runs(adaptive_ml=[0.0] * 5, sqm=[0.0] * 5, noqos=[14.0, 3.0, 60.0, 15.0, 22.0]))
        json.dumps(s, allow_nan=False)
        row = next(m for m in s["s6_everyone"]["metrics"] if m["path"] == "tv_rebuffer_s_total")
        assert row["vs"]["sqm"]["p_value"] is None
        assert row["vs"]["noqos"]["p_value"] < 0.05

    def test_the_committed_summaries_are_json(self):
        for d in ("results", "results-2.1", "results-2.1-city", "results-2.1-ipv6", "results-2.1-reflectors"):
            p = os.path.join(ROOT, d, "summary.json")
            if os.path.exists(p):
                with open(p) as f:
                    json.loads(f.read(), parse_constant=lambda c: self.fail(f"{d}/summary.json holds {c}"))

    def test_what_makes_no_difference_is_not_called_better(self):
        tmp_path = self.folder()
        s = R.summarise({"s1_iso_during_call": {a: [{"audio_down": {"mos_mean": v + i / 1e4}, "iso_download": {"goodput_mbps": g + i / 10}, "seed": i} for i in range(5)]
                                                for a, v, g in (("adaptive_ml", 4.36, 83.0), ("sqm", 4.35, 82.8), ("autorate", 4.17, 92.4))}})
        md = R.markdown(s, {}, {}, tmp_path)
        mos, iso = (next(line for line in md.split("\n") if line.startswith("| " + what)) for what in ("Call quality", "ISO download goodput"))
        assert "the same as SQM (CAKE)" in mos and "better than cake-autorate by 5%" in mos
        assert "the same as SQM (CAKE)" in iso and "worse than cake-autorate by 10%" in iso

    def test_it_does_not_claim_a_processor_budget_that_was_not_there(self):
        """The city evening gives the engine a router's share of a processor, where the lab can. In virtual time it cannot, and the report said so all the same."""
        tmp_path = self.folder()
        self.patch(R, "PROFILE", "india_ftth_evening")
        s = R.summarise(runs(adaptive_ml=[0.0] * 5, sqm=[0.0] * 5))
        assert "limited to a router-class CPU budget" in R.markdown(s, {}, {}, tmp_path)
        md = R.markdown(s, {"cpu_budget": False}, {}, tmp_path)
        assert "limited to a router-class CPU budget" not in md and "no processor budget" in md


if __name__ == "__main__":
    unittest.main()
