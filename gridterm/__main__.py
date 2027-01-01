"""Compare two exports against their original MATPOWER source, or run the teaching case."""

import argparse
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


def findings(report, tolerance):
    """Rank large residuals even if both solvers made the same reporting error."""
    def magnitude(row):
        return max(abs(row[key]) for key in (
            "reported_gap", "left_export_residual", "right_export_residual"
        ))

    return sorted((r for r in report["component_rows"] if magnitude(r) > tolerance),
                  key=magnitude, reverse=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", metavar="PATH_OR_NAME", nargs="*",
                        help="results.zip, original .m, left solver, right solver (omit for demo)")
    parser.add_argument("--json", action="store_true", help="include all rows, even below tolerance")
    parser.add_argument("--limit", type=int, default=10, help="maximum displayed rows")
    args = parser.parse_args(argv)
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
    if args.json:
        print(json.dumps(report, indent=2, allow_nan=False))
    else:
        print("Supplied exports" if args.inputs else "Teaching case (one planted error)")
        for name, decision in report["full_source_review"].items():
            print(f"{name!r}: {decision}")
        tolerance = report["threshold_MW_or_MVAr"]
        rows = findings(report, tolerance)
        print(f"{len(rows)} of {report['components']} components above {tolerance:g} MW or MVAr")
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
