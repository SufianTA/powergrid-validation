"""Compare two exports against their original MATPOWER source, or run the teaching case."""

import argparse
import csv
import hashlib
import io
import json
import math
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile


REVIEWER = Path(__file__).resolve().parent / "reviewer"
if not REVIEWER.is_dir():
    REVIEWER = Path(__file__).resolve().parents[1] / "attribution"


def run(script, *args):
    # The pinned reviewer sets up its own import paths. Keep them out of callers.
    command = [sys.executable, "-I", "-S", str(REVIEWER / script), *map(str, args)]
    return subprocess.run(command, text=True, encoding="utf-8", capture_output=True)


def check_csv_quotes(archive, report):
    """Reject malformed quotes the pinned reader can silently fold into a number."""
    with Path(archive).open("rb") as stream:
        digest = hashlib.sha256()
        while block := stream.read(1024 * 1024):
            digest.update(block)
        if digest.hexdigest() != report["archive_sha256"]:
            raise ValueError("archive changed during comparison")
        stream.seek(0)
        with ZipFile(stream) as result:
            for solver in (report["left"], report["right"]):
                for table in ("bus", "gen", "branch"):
                    member = f"{solver}/{table}.csv"
                    with (
                        result.open(member) as raw,
                        io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as data,
                    ):
                        rows = csv.reader(data, strict=True)
                        try:
                            for _ in rows:
                                pass
                        except csv.Error as exc:
                            raise ValueError(f"invalid CSV in {member} near line {rows.line_num}: {exc}") from exc


def compare(archive, source, left, right, *, left_resolution=None, right_resolution=None):
    options = []
    for side, steps in (("left", left_resolution), ("right", right_resolution)):
        if steps is not None:
            options.extend([f"--{side}-resolution", *steps])
    result = run("compare-export.py", "--rows", *options, "--", archive, source, left, right)
    if result.returncode not in (0, 2) or not result.stdout:
        raise ValueError(result.stderr.strip() or "export review failed")
    report = json.loads(result.stdout)
    if report["status"] != "compared":
        raise ValueError(report.get("reason", "comparison unavailable"))
    check_csv_quotes(archive, report)
    return report


MEASURES = ("reported_gap", "left_export_residual", "right_export_residual")


def magnitude(row):
    return max(abs(row[key]) for key in MEASURES)


def display(value, limit=None):
    """Preserve the sign and scale of readings that would round to zero."""
    fixed = f"{value:+.6f}"
    shown = f"{value:+.6e}" if value and float(fixed) == 0 else fixed
    # A flagged reading must still exceed the printed threshold after rounding.
    if limit is not None and (abs(float(shown)) > limit) != (abs(value) > limit):
        return f"{value:+}"
    return shown


def flags(row, limit):
    return tuple(int(abs(row[key]) > limit) for key in MEASURES)


def precision_summary(review, thresholds):
    """Apply the per-unit thresholds to the reviewer's unrounded lower bounds."""
    units = {
        unit: {"threshold": limit, "raw_above_threshold": 0,
               "resolved_above_threshold": 0, "worst_resolved": None}
        for unit, limit in thresholds.items()
    }
    for row in review["component_rows"]:
        group = units[row["unit"]]
        if abs(row["residual"]) > group["threshold"]:
            group["raw_above_threshold"] += 1
        lower = row["abs_residual_lower_bound"]
        if lower > group["threshold"]:
            group["resolved_above_threshold"] += 1
            worst = group["worst_resolved"]
            if worst is None or lower > worst["abs_residual_lower_bound"]:
                # The raw classification uses the source tolerance, not this threshold.
                group["worst_resolved"] = {k: v for k, v in row.items() if k != "classification"}
    return {"resolutions": review["resolutions"], "units": units}


def summary(report, thresholds):
    """Count each component once even if several checks flag it."""
    checks = ("gap", "left", "right")
    units = {
        unit: {"threshold": limit, "components": 0, "flagged": 0,
               "flags": dict.fromkeys(checks, 0), "worst": None,
               "worst_by_check": dict.fromkeys(checks),
               "agreement_with_residuals": {"count": 0, "worst": None}}
        for unit, limit in thresholds.items()
    }
    for row in report["component_rows"]:
        group = units[row["unit"]]
        group["components"] += 1
        hits = flags(row, group["threshold"])
        if any(hits):
            group["flagged"] += 1
            if hits == (0, 1, 1):  # Only the two residuals exceed the limit.
                shared = group["agreement_with_residuals"]
                shared["count"] += 1
                if shared["worst"] is None or magnitude(row) > magnitude(shared["worst"]):
                    shared["worst"] = row
            for key, measure, hit in zip(checks, MEASURES, hits):
                if not hit:
                    continue
                group["flags"][key] += 1
                previous = group["worst_by_check"][key]
                if previous is None or abs(row[measure]) > abs(previous[measure]):
                    group["worst_by_check"][key] = row
            if group["worst"] is None or magnitude(row) > magnitude(group["worst"]):
                group["worst"] = row
    # JSON object order cannot tell consumers which solver the left flags refer to.
    inputs = {key: report[key] for key in ("left", "right", "source_sha256", "archive_sha256")
              if key in report}
    if "precision" in report:
        inputs["precision"] = {side: precision_summary(review, thresholds)
                               for side, review in report["precision"].items()}
    return {"schema": "gridterm.summary.v1", **inputs, "components": report["components"],
            "full_source_review": report["full_source_review"], "units": units}


def findings(report, tolerance, *, thresholds=None):
    """Rank large residuals even if both solvers made the same reporting error."""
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
        writer.writerow((*(row[key] for key in fields), limit, *flags(row, limit)))


class ConsistentValue(argparse.Action):
    """Reject conflicting limits from combined command-line arguments."""

    def __call__(self, parser, namespace, values, option_string=None):
        previous = getattr(namespace, self.dest)
        if previous is not None and previous != values:
            parser.error(f"conflicting values for {self.option_strings[0]}")
        setattr(namespace, self.dest, values)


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
    output.add_argument("--summary-json", action="store_true",
                        help="flag counts and worst flagged component per unit")
    output.add_argument("--csv", action="store_true", help="every component with three independent flags")
    parser.add_argument("--mw", type=threshold, action=ConsistentValue,
                        help="display threshold for real power")
    parser.add_argument("--mvar", type=threshold, action=ConsistentValue,
                        help="display threshold for reactive power")
    parser.add_argument("--limit", type=int, default=10, help="maximum displayed rows")
    parser.add_argument("--fail-on-flags", action="store_true",
                        help="also exit 1 if a gap or residual exceeds its threshold")
    for side in ("left", "right"):
        parser.add_argument(f"--{side}-resolution", nargs=4, type=threshold, action=ConsistentValue,
                            metavar=("VM_PU", "VA_DEG", "P_MW", "Q_MVAR"),
                            help=f"full rounding steps for the {side} export (JSON modes only)")
    args = parser.parse_args(argv)
    resolutions = {"left_resolution": args.left_resolution, "right_resolution": args.right_resolution}
    if any(resolutions.values()) and not (args.summary_json or args.json):
        parser.error("use --summary-json or --json with rounding steps")
    if args.json and (args.mw is not None or args.mvar is not None):
        parser.error("use text, --csv or --summary-json with display thresholds")
    if len(args.inputs) not in (0, 4) or args.limit < 1:
        parser.error("pass zero or four inputs and a positive row limit")
    try:
        with TemporaryDirectory() as tmp:
            if args.inputs:
                report = compare(*args.inputs, **resolutions)
            else:
                directory = Path(tmp) / "demo"
                setup = run("make-example.py", directory)
                if setup.returncode:
                    raise ValueError(setup.stderr.strip())
                report = compare(directory / "results.zip", directory / "teaching.m",
                                 "reference", "altered-export", **resolutions)
    except (ValueError, OSError, BadZipFile) as exc:
        print(f"Comparison unavailable: {exc}", file=sys.stderr)
        return 2
    tolerance = report["threshold_MW_or_MVAr"]
    thresholds = {"MW": tolerance if args.mw is None else args.mw,
                  "MVAr": tolerance if args.mvar is None else args.mvar}
    if args.csv:
        write_csv(report, thresholds, sys.stdout)
    elif args.summary_json:
        print(json.dumps(summary(report, thresholds), indent=2, allow_nan=False))
    elif args.json:
        print(json.dumps(report, indent=2, allow_nan=False))
    else:
        print("Supplied exports" if args.inputs else "Teaching case (one planted error)")
        for side, name in (("L", report["left"]), ("R", report["right"])):
            decision = report["full_source_review"][name]
            print(f"{side} {name!r}: {decision}")
        rows = findings(report, tolerance, thresholds=thresholds)
        print(f"{len(rows)} of {report['components']} components above "
              f"{thresholds['MW']} MW or {thresholds['MVAr']} MVAr")
        for r in rows[:args.limit]:
            limit = thresholds[r["unit"]]
            bus = r[r["side"] + "_bus"]
            print(f"Branch {r['row']}, {r['side']} bus {bus} ({r['unit']})"
                  f" | gap L-R {display(r['reported_gap'], limit)}"
                  f" | state {display(r['state_term'])}"
                  f" | residuals L {display(r['left_export_residual'], limit)}"
                  f" R {display(r['right_export_residual'], limit)}")
        if len(rows) > args.limit:
            print(f"{len(rows) - args.limit} more. Use --json for every reading.")
    if args.fail_on_flags and any(
        magnitude(row) > thresholds[row["unit"]] for row in report["component_rows"]
    ):
        return 1
    accepted = all(value == "accepted" for value in report["full_source_review"].values())
    return 0 if accepted or not args.inputs else 1


if __name__ == "__main__":
    sys.exit(main())
