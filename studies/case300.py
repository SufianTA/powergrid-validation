"""Compare two fresh IEEE 300-bus solves with a pinned, archived MATPOWER result."""
import argparse
import hashlib
import io
import json
import math
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "solver"))
from regulation_audit.check import audit_state

ARCHIVE_URL = (
    "https://raw.githubusercontent.com/SufianTA/PowerAgentBench/"
    "83cedac26abc153ae4efec3c008e77c4a60df7ab/gridwork-acpf/research/"
    "source_validation/native/native-receipts.tar.xz"
)
ARCHIVE_HASH = "719f514cd32a39bcf8c7421ca14e9aa57110c85f109ef30b93bde858d56d1c60"
SOURCE_HASH = "e157246adcc9f8688326388600becde74cb2979d66304b1a9177ef15b92b2ce6"
LIMIT = 1e-6  # MW for active flow and MVAr for reactive flow


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def component_deltas(state, reference, branch_count):
    maxima = {"MW": 0.0, "MVAr": 0.0}
    count = 0
    for side in ("branch_from_mva", "branch_to_mva"):
        require(len(state[side]) == len(reference[side]) == branch_count, f"Incomplete {side}")
        for actual, expected in zip(state[side], reference[side]):
            require(len(actual) == len(expected) == 2, f"Incomplete P/Q pair in {side}")
            for unit, measured, archived in zip(("MW", "MVAr"), actual, expected):
                delta = abs(measured - archived)
                require(math.isfinite(delta), f"Nonfinite difference in {side} ({unit})")
                maxima[unit] = max(maxima[unit], delta)
                count += 1
    return count, maxima


def study(archive, work):
    require(hashlib.sha256(archive).hexdigest() == ARCHIVE_HASH, "Archive SHA-256 mismatch")
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:xz") as ledger:
        source_bytes = ledger.extractfile("ledger/case300-source.json").read()
        reference = json.load(ledger.extractfile("ledger/case300-matpower-state.json"))
    require(hashlib.sha256(source_bytes).hexdigest() == SOURCE_HASH, "Source SHA-256 mismatch")
    source = json.loads(source_bytes)
    branch_count = len(source["branch"])
    require(len(source["bus"]) == 300 and branch_count == 411, "Unexpected case dimensions")
    reference_verdict = audit_state(source, reference, "basic", 1e-6)["decision"]
    require(reference_verdict == "accepted", f"Archived MATPOWER review: {reference_verdict}")

    case = work / "case300.json"
    case.write_bytes(source_bytes)
    runs = {}
    for label, options in (("flat", []), ("source", ["--source-start"])):
        output = work / f"{label}.json"
        subprocess.run([sys.executable, ROOT / "solver/solve.py", case, *options, "-o", output],
                       check=True, cwd=work, timeout=180)
        report = json.loads(output.read_bytes())
        count, maxima = component_deltas(report["solution"], reference, branch_count)
        require(count == 1644, f"Unexpected component count for {label}: {count}")
        require(max(maxima.values()) <= LIMIT, f"{label} exceeds reference tolerance: {maxima}")
        runs[label] = {"terminal_components": count, "max_abs_difference_vs_archived": maxima}

    pair = subprocess.run([sys.executable, ROOT / "compare_solves.py", case, work / "flat.json",
                           work / "source.json"], check=True, capture_output=True, cwd=work,
                          timeout=180)
    comparison = json.loads(pair.stdout)
    for key, label in (("left", "flat"), ("right", "source")):
        verdict = comparison["source_reviews"][key]["decision"]
        require(verdict == "accepted", f"{label} source review: {verdict}")
        runs[label]["source_review"] = verdict
    gap = comparison["terminals"]["max_abs"]["reported_gap"]
    require(math.isfinite(gap) and gap <= LIMIT, f"Inter-run terminal gap exceeds tolerance: {gap}")
    return {"case": "MATPOWER case300", "archive_sha256": ARCHIVE_HASH, "source_sha256": SOURCE_HASH,
            "buses": 300, "branches": branch_count, "absolute_tolerance_MW_or_MVAr": LIMIT,
            "archived_matpower_source_review": reference_verdict, "runs": runs,
            "max_abs_flat_vs_source_MW_or_MVAr": gap}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, help="use a local copy of the pinned receipts archive")
    args = parser.parse_args()
    if args.archive is None:
        with urlopen(ARCHIVE_URL, timeout=60) as response:
            archive = response.read()
    else:
        archive = args.archive.read_bytes()
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(study(archive, Path(tmp)), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
