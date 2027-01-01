"""Compare two exports against their original MATPOWER source, or run the teaching case."""

import argparse
import csv
import math
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


REVIEWER = Path(__file__).resolve().parent / "reviewer"
if not REVIEWER.is_dir():
    REVIEWER = Path(__file__).resolve().parents[1] / "attribution"


def run(script, *args):
    # The pinned reviewer sets up its own import paths. Keep them out of callers.
    command = [sys.executable, "-I", "-S", str(REVIEWER / script), *map(str, args)]
    return subprocess.run(command, text=True, encoding="utf-8", capture_output=True)


def compare(archive, source, left, right):
    result = run("compare-export.py", archive, source, left, right, "--rows")
    if result.returncode not in (0, 2) or not result.stdout:
        raise ValueError(result.stderr.strip() or "export review failed")
    report = json.loads(result.stdout)
    if report["status"] != "compared":
        raise ValueError(report.get("reason", "comparison unavailable"))
    return report


def findings(report, tolerance, *, thresholds=None):
    """Rank large residuals even if both solvers made the same reporting error."""
    def magnitude(row):
        return max(abs(row[key]) for key in (
            "reported_gap", "left_export_residual", "right_export_residual"
        ))

    def flagged(row):
        limit = thresholds[row["unit"]] if thresholds is not None else tolerance
        return magnitude(row) > limit

    return sorted((r for r in report["component_rows"] if flagged(r)),
                  key=magnitude, reverse=True)


def write_csv(report, thresholds, stream):
    """Keep source row, direction and unit together, even for parallel branches."""
    fields = ("row", "from_bus", "to_bus", "side", "unit", "reported_gap", "state_term",
              "left_export_residual", "right_export_residual", "closure_error")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow((*fields, "threshold", "gap_flag", "left_flag", "right_flag"))
    for row in report["component_rows"]:
        limit = thresholds[row["unit"]]
        flags = [int(abs(row[key]) > limit) for key in
                 ("reported_gap", "left_export_residual", "right_export_residual")]
        writer.writerow((*(row[key] for key in fields), limit, *flags))


def threshold(text):
    value = float(text)
    if not math.isfinite(value) or value < 0:
        raise argparse.ArgumentTypeError("thresholds must be nonnegative and finite")
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", metavar="PATH_OR_NAME", nargs="*",
                        help="results.zip, original .m, left solver, right solver (omit for demo)")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true", help="unchanged source review and all readings")
    output.add_argument("--csv", action="store_true", help="every component with three independent flags")
    parser.add_argument("--mw", type=threshold, help="display threshold for real power")
    parser.add_argument("--mvar", type=threshold, help="display threshold for reactive power")
    parser.add_argument("--limit", type=int, default=10, help="maximum displayed rows")
    args = parser.parse_args(argv)
    if args.json and (args.mw is not None or args.mvar is not None):
        parser.error("display thresholds apply only to text and CSV")
    if len(args.inputs) not in (0, 4) or args.limit < 1:
        parser.error("pass zero or four inputs and a positive row limit")
    try:
        with TemporaryDirectory() as tmp:
            if args.inputs:
                report = compare(*args.inputs)
            else:
                directory = Path(tmp) / "demo"
                setup = run("make-example.py", directory)
                if setup.returncode:
                    raise ValueError(setup.stderr.strip())
                report = compare(directory / "results.zip", directory / "teaching.m",
                                 "reference", "altered-export")
    except (ValueError, OSError) as exc:
        print(f"Comparison unavailable: {exc}", file=sys.stderr)
        return 2
    tolerance = report["threshold_MW_or_MVAr"]
    thresholds = {"MW": tolerance if args.mw is None else args.mw,
                  "MVAr": tolerance if args.mvar is None else args.mvar}
    if args.csv:
        write_csv(report, thresholds, sys.stdout)
    elif args.json:
        print(json.dumps(report, indent=2, allow_nan=False))
    else:
        print("Supplied exports" if args.inputs else "Teaching case (one planted error)")
        for name, decision in report["full_source_review"].items():
            print(f"{name!r}: {decision}")
        rows = findings(report, tolerance, thresholds=thresholds)
        print(f"{len(rows)} of {report['components']} components above "
              f"{thresholds['MW']:g} MW or {thresholds['MVAr']:g} MVAr")
        for r in rows[:args.limit]:
            bus = r[r["side"] + "_bus"]
            print(f"Branch {r['row']}, {r['side']} bus {bus} ({r['unit']})"
                  f" | gap L-R {r['reported_gap']:+.6f}"
                  f" | state {r['state_term']:+.6f}"
                  f" | residuals L {r['left_export_residual']:+.6f}"
                  f" R {r['right_export_residual']:+.6f}")
        if len(rows) > args.limit:
            print(f"{len(rows) - args.limit} more. Use --json for every reading.")
    accepted = all(value == "accepted" for value in report["full_source_review"].values())
    return 0 if accepted or not args.inputs else 1


if __name__ == "__main__":
    sys.exit(main())
