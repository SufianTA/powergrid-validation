# PowerGrid Validation

Check a balanced AC power-flow result against its original MATPOWER model and locate disagreements at a particular branch end. The repository contains the released metered pandapower solver, the PowerArena export reviewer, and a new command for comparing two metered solver reports.

## Find a planted reporting error in under a minute

From a checkout, run `python -m gridterm` with Python 3.10 or newer. It prints a ranked summary using only the standard library. The example changes one reading without changing the voltages. Look for **branch 2, to bus 7, +2.5 MVAr** in the right export.

For a reusable command, install with `python -m pip install .` in a virtual environment. Use `gridterm results.zip teaching.m reference altered-export` on a saved case, or add `--json` for all terminal components. For supplied files the exit codes are 0 for two accepted exports, 1 for a completed review with a non-accepted export, and 2 for an unavailable comparison. The built-in demonstration exits successfully after a completed comparison. The ranked summary also catches coincident errors in both exports, which a direct subtraction can miss.

If a solver name or path starts with a dash, put options first and separate the four inputs with `--`. For example, `gridterm --summary-json -- results.zip teaching.m --rows reference` compares the solver named `--rows` with `reference`.

GridTerm checks CSV quoting in both solvers’ bus, generator and branch files before printing a comparison. An unfinished quote or text after a closing quote can otherwise turn a malformed field like `"-"2` into a plausible reading of `-2`. GridTerm exits with code 2 and identifies the file and line. The original reviewer in `attribution/` is unchanged.

To generate the demonstration files and see the underlying comparison separately, run these two commands.

```sh
python attribution/make-example.py demo
python attribution/compare-export.py demo/results.zip demo/teaching.m reference altered-export
```

The example deliberately adds **2.5 MVAr** to the receiving end of the second parallel branch. In the JSON output, `peak.row` is `2`, `peak.side` is `to`, and `peak.right_export_residual` is approximately `2.5`. The voltage states are identical, so they explain none of that difference. To examine a PowerArena export of your own, supply its results ZIP, the original uploaded source file, and the two solver names from the archive.

## Compare the two exports in a spreadsheet

GridTerm writes one CSV row per branch end and unit. For the built-in example, either command produces 12 readings. Filter on `right_flag = 1` to find the single planted reporting error.

```sh
gridterm --csv --mw 0.01 --mvar 0.05 > readings.csv
docker run --rm ghcr.io/sufianta/gridterm:0.9.0 --csv --mw 0.01 --mvar 0.05 > readings.csv
```

Keep `row`, `side` and `unit` together when joining readings. Two parallel branches can share both bus numbers. The three flags compare the absolute value of the reported difference (left minus right) and each export residual against the row threshold. A value exactly at the threshold gets a zero flag. Both exports can have the same error even if the difference is zero.

Use `--mw` and `--mvar` to set thresholds for text, CSV and the compact JSON summary. Each defaults to the reviewer's threshold. These settings control what gets flagged for inspection. By default, the original source review determines the exit code for supplied files. CSV always includes every reading. Use `--json` alone for the full source review.

### Which reading should I inspect first?

Run `gridterm --summary-json --mw 0.01 --mvar 0.05` for a compact report. The teaching case has one flagged MVAr reading. Its gap and right residual both exceed the limit, so the two checks point to the same branch end. There are no flagged MW readings.

In `gridterm.summary.v1`, each unit has a `flagged` count of distinct components, separate `flags` counts for each check and a `worst` row. The largest absolute gap or export residual determines the worst flagged row within each unit. Ties keep the first row. A unit with no flags has `worst: null`. The report includes the original source decisions even when custom thresholds hide every flag.

Each unit also includes `worst_by_check`. Use `gap` to locate the largest disagreement between exports and `left` or `right` to locate each export’s largest residual. Each entry holds a full signed row or `null` if that check never exceeds its threshold. For example, if both exports are off by 8 MW at the same terminal, that row can lead the residual checks even with a zero gap. Ties keep the first row.

Check `agreement_with_residuals` when both exports agree within the limit but each differs from its own voltage-based calculation by more than the limit. For example, two identical readings can both be off by 1 MVAr while a bigger disagreement elsewhere occupies all three peaks. This subset of flagged components has a `count` and a `worst` row ranked by the larger absolute residual (first on ties, `null` if empty). It uses raw readings before any rounding allowance and does not change the exit code.

The summary records the solver names in `left` and `right`. Use these fields to interpret the flags, since a JSON processor can sort the keys in `full_source_review`. For example, reversing the two inputs moves the teaching error from the right column to the left. The fields `source_sha256` and `archive_sha256` identify the original files without storing local paths.

In the text report, tiny nonzero values that would round to zero now print in scientific notation. A zero threshold can reveal ordinary floating-point roundoff. The text report preserves the threshold and adds digits when rounding a gap or residual would change which side of the limit it falls on. Try `gridterm --mvar 2.4999999` to see why the 2.5 MVAr reading is flagged.

### Fail a CI check on a smaller discrepancy

Use `--fail-on-flags` when a downstream job needs tighter tolerances than the original review. For example, to stop if any gap or export residual exceeds 0.00001 MVAr, keep the summary as a CI artifact and check the exit code.

```sh
gridterm results.zip teaching.m reference altered-export --mvar 0.00001 --summary-json --fail-on-flags > summary.json
```

The command writes the same report and exits 1 if any component exceeds its threshold, even when both exports were accepted. It checks every row regardless of `--limit`. A looser threshold cannot turn a rejected input into a success. An unavailable comparison still exits 2.

To exercise both paths without files, run `gridterm --fail-on-flags` (exit 1 for the planted error) and `gridterm --fail-on-flags --mvar 5` (exit 0). The demo ignores the source rejection by design. Supplied files always enforce it.

When combining CI defaults with extra arguments, set each unit threshold and each solver's rounding steps consistently. For example, `--mvar 0.05 --mvar 5` exits 2 before reading inputs. Earlier versions used the last value, which could silently hide a failure. Equivalent values such as `--mvar 0.05 --mvar 5e-2` are accepted.

## Could export rounding explain the residual?

Use the rounding increments from the export specification for either solver or both. The four numbers are the **full steps** for voltage magnitude (pu), angle (degrees), active power (MW) and reactive power (MVAr). Zero treats that field as exact. Omit a solver's option to skip its precision check.

```sh
gridterm --summary-json --right-resolution 0 0 0 0.2 --mvar 2.45
```

In the teaching case the right export has a 2.5 MVAr error. A hypothetical rounding step of 0.2 MVAr leaves a lower bound of about 2.4 MVAr after allowing half a step and numerical error. Under `precision.right.units.MVAr`, the raw count above 2.45 is one and the resolved count is zero. Try a threshold of 2.0 to locate the remaining discrepancy in `worst_resolved`.

A zero resolved count means the bounds cannot rule out rounding and tolerance for each individual reading. It does not establish that rounding caused the difference. The original flags, source decisions and exit codes stay unchanged. For every reading and the [rounding assumptions](attribution/PRECISION.md), use `--json` with the same resolution options and omit custom thresholds.

## Solve a case and compare two runs

Use Python 3.12 and activate a new virtual environment. From the repository root:

```sh
python -m pip install -r solver/requirements.txt
python solver/solve.py solver/example.json -o flat.json
python solver/solve.py solver/example.json --source-start -o source-start.json
python compare_solves.py solver/example.json flat.json source-start.json
```

The bundled two-bus case has a tap, a phase shift, and a transformer crossing two different voltage bases. Both initializations should yield an accepted solution. The solver records the two physical end readings, the orientation mapping, and the native shunt measurements. The comparison checks each report's declared input digest against the original bytes, validates directed source branch mappings, recalculates the source-equation verdict for each normalized solution, and decomposes the signed flow difference into the voltage-state contribution and each export's residual. The input digest identifies the claimed case and does not authenticate the producer.

A comparison exits with code `0` when both source reviews accept, `2` when a complete review finds an inconsistency, and `3` when a source review or comparison is indeterminate. In a comparison report, `status: compared` means the branch-terminal calculation succeeded. Inspect `source_reviews` for the independent verdicts. This distinction matters when voltage states explain a branch-flow difference but an operating-point check still fails.

## Reproduce the IEEE 300-bus comparison

With the solver environment active, run:

```sh
python studies/case300.py
```

The study downloads a pinned 1.3 MB archive, verifies its SHA-256 and the source case's SHA-256, and reviews the archived native MATPOWER state against the source. It then runs pandapower from flat and source-voltage starts and compares each run's 1,644 terminal readings against the archived reference (411 branches, two ends, MW and MVAr). The JSON summary gives separate maximum errors in MW and MVAr. The check fails if either source review fails or any terminal difference exceeds `1e-6` in its own unit. To reuse downloaded evidence offline, run `python studies/case300.py --archive native-receipts.tar.xz`. [Pinned study archive](https://github.com/SufianTA/PowerAgentBench/blob/83cedac26abc153ae4efec3c008e77c4a60df7ab/gridwork-acpf/research/source_validation/native/native-receipts.tar.xz)

| Initialization | Largest absolute difference from archived MATPOWER (MW) | Largest absolute difference from archived MATPOWER (MVAr) |
|---|---:|---:|
| Flat | 1.27e-10 or less | 1.78e-10 or less |
| Source voltage | 3.39e-11 or less | 4.13e-11 or less |

These measurements come from the reproduction with the pinned dependencies. Last-place digits may vary by platform.

## Scope and evidence

The solver runs a static, balanced, fixed-topology Newton AC power flow with the basic local-PV control profile. The terminal reviewer requires sufficient input and an identifiable branch mapping. The tools can report indeterminate results on unsupported inputs and do not certify the safety of a grid operating plan.

In the original study, ordinary conversion passed all tested source checks in **5 of 20 constructed cases**. The combined adapter passed in **20 of 20**. These are control cases constructed to exercise known conversion differences. The published native runs, uncertainty controls, and independent source reviews qualify those results. [Source validation release](https://github.com/SufianTA/PowerAgentBench/releases/tag/powergrid-source-validation-v1.0.0)

Run the tests from the repository root in the solver environment:

```sh
python -m unittest discover -s tests -v
python -m unittest discover -s attribution/gridwork-acpf/research/source_validation/decomposition -v
python -m unittest discover -s attribution/gridwork-acpf/research/diagnostic_extension/arena_bridge -v
```

The checkout tests run public commands from a separate directory. They include a deliberate terminal-reading error, a mismatched source, and a recheck of a report whose stored verdict still says accepted. Source history, dependency credits, release checksums, and links to the original manuals are in [PROVENANCE.md](PROVENANCE.md).
