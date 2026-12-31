"""What the documents say must be what was measured, and what they point at must exist."""
import glob
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "scripts")]
import headline  # noqa: E402

DOCS = ["README.md", *sorted(os.path.relpath(p, ROOT) for p in glob.glob(os.path.join(ROOT, "docs", "*.md"))), "docs/atlas/README.md",
        "systemsim/README.md", "launcher/README.md"]


def read(p: str) -> str:
    with open(os.path.join(ROOT, p), encoding="utf-8") as f:
        return f.read()


class Documents(unittest.TestCase):
    def test_the_results_tables_are_the_measured_medians(self):
        want = headline.table(headline.measured())
        for name in headline.FILES:
            m = headline.MARKS.search(read(name))
            self.assertIsNotNone(m, f"{name} has no results table")
            self.assertIn(want, m[0], f"{name} is out of date: python3 scripts/headline.py --write")

    def test_every_link_inside_the_project_leads_somewhere(self):
        gone = []
        for name in DOCS:
            for target in re.findall(r"\]\(([^)\s#]+)[^)]*\)", read(name)):
                if "://" in target or target.startswith("mailto:"):
                    continue
                if not os.path.exists(os.path.normpath(os.path.join(ROOT, os.path.dirname(name), target))):
                    gone.append(f"{name}: {target}")
        self.assertEqual(gone, [])

    def test_the_drawings_name_files_that_exist(self):
        named = [f for line in read("docs/atlas/README.md").splitlines() if "Read from `" in line for f in re.findall(r"`([^`]+)`", line)]
        self.assertGreater(len(named), 300)
        self.assertEqual([f for f in named if not glob.glob(os.path.join(ROOT, f))], [])

    def test_no_forgotten_placeholder(self):
        for name in DOCS:
            self.assertNotRegex(read(name), r"\{\{\w+\}\}|\bTODO\b|\bTBD\b", name)


if __name__ == "__main__":
    unittest.main()
