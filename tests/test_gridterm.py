import contextlib
import csv
import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from gridterm.__main__ import findings, main, run, write_csv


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

    def test_option_separator_keeps_solver_labels_positional(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "demo"
            self.assertEqual(run("make-example.py", folder).returncode, 0)
            archive = folder / "renamed.zip"
            with zipfile.ZipFile(folder / "results.zip") as src, zipfile.ZipFile(archive, "w") as dst:
                for name in src.namelist():
                    data = src.read(name)
                    if name.endswith(".json"):
                        data = data.replace(b'"reference"', b'"--rows"')
                    dst.writestr(name.replace("reference/", "--rows/"), data)

            args = ["--summary-json", "--", str(archive), str(folder / "teaching.m")]
            for side, pair in (("left", ["--rows", "altered-export"]),
                               ("right", ["altered-export", "--rows"])):
                with self.subTest(side=side):
                    out, err = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                        result = main(args + pair)
                    self.assertEqual(result, 1, err.getvalue())
                    report = json.loads(out.getvalue())
                    self.assertEqual(report[side], "--rows")
                    self.assertEqual(report["full_source_review"]["--rows"], "accepted")
                    self.assertEqual(report["components"], 12)

    def test_quote_check_rejects_a_different_archive(self):
        from gridterm.__main__ import check_csv_quotes

        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "results.zip"
            archive.write_bytes(b"replacement")
            with self.assertRaisesRegex(ValueError, "archive changed"):
                check_csv_quotes(archive, {"archive_sha256": "0" * 64})

    def test_malformed_quotes_cannot_pass_as_numeric_readings(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "demo"
            self.assertEqual(run("make-example.py", folder).returncode, 0)
            archive = folder / "pair.zip"
            args = [str(archive), str(folder / "teaching.m"), "reference", "altered-export",
                    "--summary-json", "--fail-on-flags"]
            # Start with two identical accepted exports. Change only the final field.
            for member, field, expected in (
                ("altered-export/branch.csv", b'"-1', 2),
                ("reference/bus.csv", b'"0".0', 2),
                ("altered-export/gen.csv", b'"-"2', 2),
                ("reference/branch.csv", b'"-1"', 0),
                ("reference/bus.csv", b'"0"', 0),
                ("altered-export/gen.csv", b'"-2"', 0),
            ):
                with self.subTest(member=member, field=field):
                    with zipfile.ZipFile(folder / "results.zip") as src, zipfile.ZipFile(archive, "w") as dst:
                        for name in src.namelist():
                            original = "reference/branch.csv" if name == "altered-export/branch.csv" else name
                            data = src.read(original)
                            if name == member:
                                data = data.rsplit(b",", 1)[0] + b"," + field + b"\r\n"
                            dst.writestr(name, data)
                    out, err = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                        self.assertEqual(main(args), expected)
                    if expected == 2:
                        self.assertEqual(out.getvalue(), "")
                        self.assertIn(member, err.getvalue())
                    else:
                        self.assertEqual(set(json.loads(out.getvalue())["full_source_review"].values()), {"accepted"})

    def test_shared_error_not_masked_by_zero_gap(self):
        def row(error):
            return dict(reported_gap=0, left_export_residual=error, right_export_residual=error)
        rows = [row(1), row(-3), row(2)]
        self.assertEqual(findings({"component_rows": rows}, 1), [rows[1], rows[2]])

    def test_csv_preserves_parallel_branches_and_residuals(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(["--csv", "--limit", "1", "--mw", "0.01", "--mvar", "0.05"]), 0)
        rows = list(csv.DictReader(io.StringIO(out.getvalue())))
        self.assertEqual(len(rows), 12)
        self.assertEqual(len({(r["row"], r["side"], r["unit"]) for r in rows}), 12)
        self.assertEqual({(r["unit"], r["threshold"]) for r in rows}, {("MW", "0.01"), ("MVAr", "0.05")})
        bad, = [r for r in rows if r["right_flag"] == "1"]
        self.assertEqual((bad["row"], bad["side"], bad["to_bus"], bad["unit"]), ("2", "to", "7", "MVAr"))
        self.assertEqual((bad["gap_flag"], bad["left_flag"]), ("1", "0"))

    def test_threshold_does_not_override_source_decision(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "export"
            self.assertEqual(run("make-example.py", folder).returncode, 0)
            args = [str(folder / "results.zip"), str(folder / "teaching.m"),
                    "reference", "altered-export", "--csv", "--mvar", "5"]
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(args), 1)
            self.assertTrue(all(r["right_flag"] == "0" for r in csv.DictReader(io.StringIO(out.getvalue()))))

    def test_equal_residuals_and_exact_limit(self):
        row = dict(row=1, from_bus=1, to_bus=2, side="to", unit="MW", reported_gap=0,
                   state_term=0, left_export_residual=1, right_export_residual=1, closure_error=0)
        for threshold, expected in [(1, "0"), (0, "1")]:
            out = io.StringIO()
            write_csv({"component_rows": [row]}, {"MW": threshold}, out)
            result = next(csv.DictReader(io.StringIO(out.getvalue())))
            self.assertEqual((result["gap_flag"], result["left_flag"], result["right_flag"]),
                             ("0", expected, expected))

    def test_stricter_threshold_can_fail_an_accepted_pair_without_changing_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "demo"
            self.assertEqual(run("make-example.py", folder).returncode, 0)
            archive = folder / "small.zip"
            with zipfile.ZipFile(folder / "results.zip") as src, zipfile.ZipFile(archive, "w") as dst:
                for name in src.namelist():
                    data = src.read(name)
                    if name == "altered-export/branch.csv":
                        data = src.read("reference/branch.csv").replace(b"42-7-2,0,-2,0,-2", b"42-7-2,0,-2,0,-1.99995")
                    dst.writestr(name, data)
            args = [str(archive), str(folder / "teaching.m"), "reference", "altered-export",
                    "--summary-json", "--mvar", "0.00001"]
            with contextlib.redirect_stdout(io.StringIO()) as old:
                self.assertEqual(main(args), 0)
            report = json.loads(old.getvalue())
            self.assertEqual(set(report["full_source_review"].values()), {"accepted"})
            self.assertEqual(report["units"]["MVAr"]["flagged"], 1)
            with contextlib.redirect_stdout(io.StringIO()) as new:
                self.assertEqual(main(args + ["--fail-on-flags"]), 1)
            self.assertEqual(json.loads(new.getvalue()), report)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(args[:-1] + ["0.001", "--fail-on-flags"]), 0)

    def test_flag_exit_preserves_rejection_and_unavailable_comparison(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "demo"
            self.assertEqual(run("make-example.py", folder).returncode, 0)
            paths = [str(folder / "results.zip"), str(folder / "teaching.m")]
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(paths + ["reference", "altered-export", "--mvar", "5",
                                               "--csv", "--fail-on-flags"]), 1)
                self.assertEqual(main(paths + ["missing", "reference", "--fail-on-flags"]), 2)

    def test_demo_can_exercise_a_failing_check(self):
        with contextlib.redirect_stdout(io.StringIO()):
            for output in [[], ["--csv"], ["--summary-json"], ["--json"]]:
                self.assertEqual(main(output + ["--fail-on-flags"]), 1)
            self.assertEqual(main(["--fail-on-flags", "--mvar", "5"]), 0)

    def test_invalid_thresholds(self):
        for args in (["--mw", "nan"], ["--mvar", "-1"], ["--mw", "inf"], ["--json", "--mw", "0"]):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                main(args)

    def test_small_residuals_do_not_print_as_zero(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(["--mw", "0", "--mvar", "0"]), 0)
        rows = [s for s in out.getvalue().splitlines() if s.startswith("Branch ")]
        self.assertGreater(len(rows), 1)
        for row in rows:
            left, right = row.split("residuals L ")[1].split(" R ")
            self.assertGreater(max(abs(float(left)), abs(float(right))), 0, row)

    def test_summary_keeps_worst_location_and_counts_by_unit(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(["--summary-json", "--mw", "0.01", "--mvar", "0.05"]), 0)
        data = json.loads(out.getvalue())
        self.assertEqual(data["components"], 12)
        self.assertEqual(data["units"]["MW"]["flagged"], 0)
        self.assertIsNone(data["units"]["MW"]["worst"])
        reactive = data["units"]["MVAr"]
        self.assertEqual(reactive["threshold"], 0.05)
        self.assertEqual(reactive["components"], 6)
        self.assertEqual(reactive["flagged"], 1)
        self.assertEqual(reactive["flags"], {"gap": 1, "left": 0, "right": 1})
        worst = reactive["worst"]
        self.assertEqual((worst["row"], worst["side"], worst["to_bus"]), (2, "to", 7))
        self.assertAlmostEqual(worst["right_export_residual"], 2.5)
        self.assertEqual(data["full_source_review"]["altered-export"], "inconsistent")

    def test_summary_counts_shared_error_once(self):
        from gridterm.__main__ import summary
        common = dict(unit="MW", reported_gap=0, left_export_residual=-2, right_export_residual=-2)
        data = {"components": 2, "full_source_review": {}, "component_rows": [
            dict(common, row=1), dict(common, row=2, left_export_residual=1, right_export_residual=1)]}
        unit = summary(data, {"MW": 1})["units"]["MW"]
        self.assertEqual(unit["flagged"], 1)
        self.assertEqual(unit["flags"], {"gap": 0, "left": 1, "right": 1})
        self.assertEqual(unit["worst"]["row"], 1)

    def test_agreeing_exports_with_residuals_below_other_peaks(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "export"
            self.assertEqual(run("make-example.py", folder).returncode, 0)
            archive = folder / "shared.zip"
            with zipfile.ZipFile(folder / "results.zip") as src, zipfile.ZipFile(archive, "w") as dst:
                for name in src.namelist():
                    data = src.read(name)
                    if name.endswith("/branch.csv"):
                        # Both agree on +1 MVAr of error. The other branch has
                        # larger residuals of opposite sign and a larger gap.
                        data = data.replace(b"42-7,0,-1,0,-1", b"42-7,0,-1,0,0")
                        data = data.replace(b"42-7-2,0,-2,0,-2", b"42-7-2,0,-2,0,-5")
                    dst.writestr(name, data)
            for pair in (["reference", "altered-export"], ["altered-export", "reference"]):
                args = [str(archive), str(folder / "teaching.m"), *pair, "--summary-json"]
                with contextlib.redirect_stdout(io.StringIO()) as out:
                    self.assertEqual(main(args), 1)
                units = json.loads(out.getvalue())["units"]
                group = units["MVAr"]
                self.assertEqual(group["flagged"], 2)
                self.assertEqual({r["row"] for r in group["worst_by_check"].values()}, {2})
                shared = group["agreement_with_residuals"]
                self.assertEqual(shared["count"], 1)
                row = shared["worst"]
                self.assertEqual((row["row"], row["side"], row["reported_gap"]), (1, "to", 0))
                self.assertAlmostEqual(row["left_export_residual"], 1)
                self.assertAlmostEqual(row["right_export_residual"], 1)
                self.assertEqual(units["MW"]["agreement_with_residuals"], {"count": 0, "worst": None})

    def test_agreement_limits_and_ties(self):
        from gridterm.__main__ import summary

        def component(i, gap, left, right):
            return dict(row=i, unit="MW", reported_gap=gap,
                        left_export_residual=left, right_export_residual=right)

        rows = [component(1, 0, 2, 2), component(2, 1, -4, -5),
                component(3, 0, 5, 5), component(4, 2, 10, 8),
                component(5, 0, -1, -1), component(6, 1, 2, 1)]
        report = {"components": len(rows), "component_rows": rows, "full_source_review": {}}
        unit = summary(report, {"MW": 1})["units"]["MW"]
        self.assertEqual(unit["agreement_with_residuals"], {"count": 3, "worst": rows[1]})

    def test_summary_identifies_inputs_after_key_sorting(self):
        import hashlib

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "export"
            self.assertEqual(run("make-example.py", folder).returncode, 0)
            archive = folder / "results.zip"
            source = folder / "teaching.m"
            directions = [("reference", "altered-export", "right"),
                          ("altered-export", "reference", "left")]
            for left, right, side in directions:
                with self.subTest(left=left), contextlib.redirect_stdout(io.StringIO()) as out:
                    args = [str(archive), str(source), left, right, "--summary-json"]
                    self.assertEqual(main(args), 1)
                    data = json.loads(json.dumps(json.loads(out.getvalue()), sort_keys=True))
                    self.assertEqual((data["left"], data["right"]), (left, right))
                    flags = data["units"]["MVAr"]["flags"]
                    self.assertEqual(flags[side], 1)
                    self.assertEqual(data[side], "altered-export")
                    for key, path in [("archive_sha256", archive), ("source_sha256", source)]:
                        self.assertEqual(data[key], hashlib.sha256(path.read_bytes()).hexdigest())
                    self.assertNotIn(str(folder), out.getvalue())

    def test_text_labels_solver_directions(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main([]), 0)
        self.assertIn("L 'reference': accepted", out.getvalue())
        self.assertIn("R 'altered-export': inconsistent", out.getvalue())

    def test_text_preserves_the_threshold_that_triggered_the_flag(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(["--mvar", "2.4999999"]), 0)
        self.assertIn("1 of 12 components above 0.001 MW or 2.4999999 MVAr", out.getvalue())

    def test_text_rounding_preserves_strict_comparison_in_both_directions(self):
        from gridterm.__main__ import display

        cases = [(2.5000001, 2.5), (-2.5000001, 2.5),
                 (2.4999999, 2.4999999), (1.00000001e-10, 1e-10)]
        for value, limit in cases:
            with self.subTest(value=value):
                shown = float(display(value, limit))
                self.assertEqual(abs(shown) > limit, abs(value) > limit)
                self.assertEqual(shown > 0, value > 0)
        self.assertEqual(display(2.5, 1), "+2.500000")


class PerCheckLocations(unittest.TestCase):
    def test_each_check_finds_its_own_worst_branch(self):
        from gridterm.__main__ import summary
        rows = [
            dict(unit="MW", row=1, reported_gap=9, left_export_residual=4, right_export_residual=-5),
            dict(unit="MW", row=2, reported_gap=0, left_export_residual=-8, right_export_residual=-8),
            dict(unit="MW", row=3, reported_gap=-2, left_export_residual=8, right_export_residual=10),
        ]
        report = {"component_rows": rows, "components": 3, "full_source_review": {}}
        unit = summary(report, {"MW": 1})["units"]["MW"]
        self.assertEqual(unit["worst"]["row"], 3)
        self.assertEqual(unit["flagged"], 3)
        peaks = unit["worst_by_check"]
        self.assertEqual(peaks["gap"], rows[0])
        self.assertEqual(peaks["left"], rows[1])  # first of two equal absolute errors
        self.assertEqual(peaks["right"], rows[2])

    def test_no_peak_at_or_below_limit(self):
        from gridterm.__main__ import summary
        row = dict(unit="MW", row=1, reported_gap=1, left_export_residual=-1, right_export_residual=-2)
        report = {"component_rows": [row], "components": 1, "full_source_review": {}}
        groups = summary(report, {"MW": 1, "MVAr": 1})["units"]
        self.assertEqual(groups["MW"]["worst_by_check"], {"gap": None, "left": None, "right": row})
        self.assertEqual(groups["MVAr"]["worst_by_check"], dict.fromkeys(("gap", "left", "right")))


class ExportPrecision(unittest.TestCase):
    def report(self, args, expected=0):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(args), expected)
        return json.loads(out.getvalue())

    def test_rounding_changes_lower_bound_without_hiding_raw_flags(self):
        args = ["--summary-json", "--right-resolution", "0", "0", "0", "0.2"]
        data = self.report(args)
        self.assertEqual(set(data["precision"]), {"right"})
        side = data["precision"]["right"]
        self.assertEqual(side["resolutions"]["q_step_mvar"], 0.2)
        q = side["units"]["MVAr"]
        self.assertEqual((q["raw_above_threshold"], q["resolved_above_threshold"]), (1, 1))
        peak = q["worst_resolved"]
        self.assertAlmostEqual(peak["abs_residual_lower_bound"], 2.4)
        self.assertEqual((peak["row"], peak["side"], peak["to_bus"]), (2, "to", 7))
        self.assertIsNone(side["units"]["MW"]["worst_resolved"])
        # 2.5 exceeds the display threshold, but its lower bound does not.
        data = self.report(args + ["--mvar", "2.45", "--fail-on-flags"], 1)
        self.assertEqual(data["units"]["MVAr"]["flagged"], 1)
        q = data["precision"]["right"]["units"]["MVAr"]
        self.assertEqual(q["threshold"], 2.45)
        self.assertEqual((q["raw_above_threshold"], q["resolved_above_threshold"]), (1, 0))
        self.assertIsNone(q["worst_resolved"])

    def test_reverse_solver_order_and_keep_the_source_decision(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "example"
            self.assertEqual(run("make-example.py", folder).returncode, 0)
            args = [str(folder / "results.zip"), str(folder / "teaching.m"),
                    "altered-export", "reference", "--left-resolution", "0", "0", "0", "5",
                    "--right-resolution", "0", "0", "0", "0"]
            result = self.report(args + ["--json"], 1)
            self.assertEqual(result["full_source_review"]["altered-export"], "inconsistent")
            self.assertEqual(result["precision"]["left"]["by_unit"]["MVAr"]["resolved_above_threshold"], 0)
            self.assertEqual(len(result["precision"]["right"]["component_rows"]), 12)
            compact = self.report(args + ["--summary-json"], 1)
            self.assertEqual(compact["precision"]["left"]["units"]["MVAr"]["raw_above_threshold"], 1)
            self.assertEqual(compact["precision"]["right"]["units"]["MVAr"]["raw_above_threshold"], 0)

    def test_invalid_resolution_and_unsupported_output(self):
        for args in ([], ["--csv"], ["--summary-json", "--mw", "0", "--left-resolution", "nan", "0", "0", "0"],
                     ["--json", "--left-resolution", "0", "-1", "0", "0"]):
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as error:
                main([*args, "--right-resolution", "0", "0", "0", "0"])
            self.assertEqual(error.exception.code, 2)


class ConflictingLimits(unittest.TestCase):
    def assert_conflict(self, option, *argv):
        with contextlib.redirect_stdout(io.StringIO()) as out, \
                contextlib.redirect_stderr(io.StringIO()) as err:
            with self.assertRaises(SystemExit) as result:
                main(list(argv))
        self.assertEqual(result.exception.code, 2)
        self.assertIn(f"conflicting values for {option}", err.getvalue())
        self.assertEqual(out.getvalue(), "")

    def test_later_threshold_cannot_silence_a_ci_failure(self):
        self.assert_conflict("--mvar", "--fail-on-flags", "--mvar", "0.05", "--mvar=5")

    def test_conflicting_mw_limits_in_csv_mode(self):
        self.assert_conflict("--mw", "--csv", "--mw=0", "--mw", "0.01")

    def test_each_solver_has_one_rounding_model(self):
        for side in ("left", "right"):
            key = f"--{side}-resolution"
            with self.subTest(side=side):
                self.assert_conflict(key, "--summary-json", key, "0", "0", "0", "0",
                                     key, "0", "0", "0", "10")

    def test_equivalent_limits_and_independent_solvers(self):
        args = ["--summary-json", "--fail-on-flags", "--mw", "0", "--mvar", "0.05",
                "--mvar=5e-2", "--left-resolution", "0", "0", "0", "0",
                "--right-resolution", "0", "0", "0", "0.2",
                "--right-resolution", "0", "0", "0", "2e-1"]
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(args), 1)
        data = json.loads(out.getvalue())
        self.assertEqual(data["units"]["MVAr"]["threshold"], 0.05)
        self.assertEqual(set(data["precision"]), {"left", "right"})
