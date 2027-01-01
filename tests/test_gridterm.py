import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from gridterm.__main__ import findings, main, run


class GridTerm(unittest.TestCase):
    def test_example(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main([]), 0)
        self.assertIn("Branch 2, to bus 7 (MVAr)", out.getvalue())
        self.assertIn("R +2.500000", out.getvalue())

    def test_inputs_and_reversed_pair(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "two exports"
            self.assertEqual(run("make-example.py", folder).returncode, 0)
            args = [str(folder / "results.zip"), str(folder / "teaching.m"),
                    "altered-export", "reference", "--json"]
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(args), 1)
            data = json.loads(out.getvalue())
            self.assertAlmostEqual(data["peak"]["reported_gap"], 2.5)
            self.assertEqual(len(data["component_rows"]), 12)
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(args[:2] + ["missing", "reference"]), 2)

    def test_shared_error_not_masked_by_zero_gap(self):
        def row(error):
            return dict(reported_gap=0, left_export_residual=error, right_export_residual=error)
        rows = [row(1), row(-3), row(2)]
        self.assertEqual(findings({"component_rows": rows}, 1), [rows[1], rows[2]])
