"""Compare the normalized solutions in two source-metered AC solver reports."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "solver"))
sys.path.insert(0, str(ROOT / "attribution/gridwork-acpf/research/source_validation/decomposition"))
from decompose import decompose, unambiguous_object
from regulation_audit.check import audit_state

REPORT_SCHEMA = "powergrid.metered-comparison.v1"


def reject_constant(token):
    raise ValueError(f"Unexpected JSON number {token}")


def parse(data):
    return json.loads(data, object_pairs_hook=unambiguous_object, parse_constant=reject_constant)


def load_solution(path, source_digest, source):
    report = parse(path.read_bytes())
    if not isinstance(report, dict) or report.get("schema") != "source-metered-acpf/v1":
        raise ValueError(f"{path.name} is not a metered solver v1 report")
    if report.get("input_sha256") != source_digest:
        raise ValueError(f"{path.name} declares a different input digest")
    if report.get("profile") != "basic" or report.get("native_converged") is not True:
        raise ValueError(f"{path.name} lacks a converged basic-profile native solve")
    if report.get("missing_observations") != []:
        raise ValueError(f"{path.name} has missing observations or no observation record")
    state = report.get("solution")
    if not isinstance(state, dict) or state.get("converged") is not True:
        raise ValueError(f"{path.name} lacks a converged normalized solution")

    mappings = report.get("mappings")
    rows = mappings.get("branch") if isinstance(mappings, dict) else None
    branches = source["branch"]
    if not isinstance(rows, list) or len(rows) != len(branches):
        raise ValueError(f"{path.name} has an incomplete branch mapping")
    for index, (mapping, branch) in enumerate(zip(rows, branches)):
        if (not isinstance(mapping, dict) or type(mapping.get("row")) is not int
                or mapping["row"] != index or mapping.get("source_buses") != branch[:2]):
            raise ValueError(f"{path.name} has a different source mapping at branch {index + 1}")
    return state


def compare(source_path, left_path, right_path):
    data = source_path.read_bytes()
    source_hash = hashlib.sha256(data).hexdigest()
    source = parse(data)
    if not isinstance(source, dict) or not isinstance(source.get("branch"), list):
        raise ValueError("Expected a MATPOWER v2 JSON case with a branch matrix")
    left = load_solution(left_path, source_hash, source)
    right = load_solution(right_path, source_hash, source)
    terminals = decompose(source, left, right)
    reviews = {name: audit_state(source, state, "basic", 1e-6)
               for name, state in (("left", left), ("right", right))}
    decisions = {v["decision"] for v in reviews.values()}
    exit_code = 3 if "indeterminate" in decisions else 2 if "inconsistent" in decisions else 0
    return {
        "schema": REPORT_SCHEMA, "status": "compared", "input_sha256": source_hash,
        "source_reviews": reviews, "terminals": terminals,
    }, exit_code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="original MATPOWER v2 JSON file")
    parser.add_argument("left", type=Path, help="first output from solver/solve.py")
    parser.add_argument("right", type=Path, help="second output from solver/solve.py")
    args = parser.parse_args()
    try:
        report, code = compare(args.source, args.left, args.right)
    except (OSError, ValueError, ArithmeticError, TypeError, KeyError, IndexError) as exc:
        report = {"schema": REPORT_SCHEMA, "status": "unavailable", "reason": str(exc)}
        code = 3
    print(json.dumps(report, indent=2, allow_nan=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
