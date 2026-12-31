"""The tests themselves: none of them may be left out."""
import ast
import glob
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


class Suite(unittest.TestCase):
    def test_no_test_is_left_out(self):
        """`make test` and the checks on GitHub collect with unittest, which passes over every test function outside a class and says nothing.
        Twenty tests, those of the switch to 4G among them, had been written that way and ran only when somebody called them by hand."""
        left_out = []
        for path in glob.glob(os.path.join(HERE, "test_*.py")):
            with open(path) as f:
                tree = ast.parse(f.read())
            left_out += [f"{os.path.basename(path)}: {n.name}" for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test")]
        self.assertEqual(left_out, [])


if __name__ == "__main__":
    unittest.main()
