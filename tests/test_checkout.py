"""Run public commands from outside the checkout, using temporary customer inputs."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CASE = ROOT / "solver/example.json"


def run(script, *args, cwd, expected=0):
    result = subprocess.run([sys.executable, str(ROOT / script), *(str(a) for a in args)],
                            cwd=cwd, capture_output=True, text=True, timeout=120)
    if result.returncode != expected:
        raise AssertionError(f"{script} exited {result.returncode}: {result.stderr}\n{result.stdout}")
    return result.stdout


class CheckoutExamples(unittest.TestCase):
    def test_powerarena_example_and_independent_source_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            demo = directory / "demo"
            run("attribution/make-example.py", demo, cwd=directory)
            args = [demo / "results.zip", demo / "teaching.m", "reference", "altered-export"]
            pair = json.loads(run("attribution/compare-export.py", *args, cwd=directory))
            self.assertEqual(pair["full_source_review"], {"reference": "accepted", "altered-export": "inconsistent"})
            peak = pair["peak"]
            self.assertEqual((peak["row"], peak["side"], peak["unit"]), (2, "to", "MVAr"))
            self.assertAlmostEqual(peak["right_export_residual"], 2.5)
            self.assertAlmostEqual(peak["state_term"], 0)
            reviewed = json.loads(run("attribution/review-export.py", *args[:2], cwd=directory, expected=2))
            self.assertEqual(reviewed["solvers"]["reference"]["source_review"]["decision"], "accepted")
            self.assertEqual(reviewed["solvers"]["altered-export"]["source_review"]["decision"], "inconsistent")
            with args[1].open("ab") as stream:
                stream.write(b"\n")
            rejected = json.loads(run("attribution/compare-export.py", *args, cwd=directory, expected=2))
            self.assertEqual(rejected["status"], "unavailable")

    def test_solver_reports_can_be_compared_and_reaudited(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            normal, start = directory / "flat.json", directory / "source.json"
            run("solver/solve.py", CASE, "-o", normal, cwd=directory)
            run("solver/solve.py", CASE, "--source-start", "-o", start, cwd=directory)
            left = json.loads(normal.read_text())
            self.assertEqual(left["decision"], "accepted")
            self.assertEqual(left["flipped_rows"], [1])
            self.assertEqual(len(left["native_shunts"]), 2)
            def check(expected=0, case=CASE):
                return json.loads(run("compare_solves.py", case, normal, start, cwd=directory, expected=expected))
            pair = check()
            self.assertEqual(pair["status"], "compared")
            self.assertEqual([r["decision"] for r in pair["source_reviews"].values()], ["accepted", "accepted"])
            self.assertLess(pair["terminals"]["max_abs"]["reported_gap"], 1e-6)

            right = json.loads(start.read_text())
            right["solution"]["branch_to_mva"][0][1] += 2.5
            self.assertEqual(right["audit"]["decision"], "accepted")
            start.write_text(json.dumps(right))
            pair = check(2)
            self.assertEqual(pair["source_reviews"]["right"]["decision"], "inconsistent")
            peak = pair["terminals"]["peak"]
            self.assertEqual((peak["row"], peak["side"], peak["unit"]), (1, "to", "MVAr"))
            self.assertAlmostEqual(peak["right_export_residual"], 2.5, places=6)

            other = directory / "different-bytes.json"
            other.write_bytes(CASE.read_bytes() + b"\n")
            self.assertIn("different input digest", check(3, other)["reason"])
            right["mappings"]["branch"][0]["source_buses"].reverse()
            start.write_text(json.dumps(right))
            self.assertIn("different source mapping", check(3)["reason"])
            right["missing_observations"] = [{"path": "/native_shunts/0/native_q_mvar"}]
            start.write_text(json.dumps(right))
            self.assertIn("missing observations", check(3)["reason"])


if __name__ == "__main__":
    unittest.main()
