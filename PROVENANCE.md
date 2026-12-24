# Source history and credits

The files under `solver/` and `attribution/` are the complete unpacked source distributions published in [PowerGrid source validation 1.0.0](https://github.com/SufianTA/PowerAgentBench/releases/tag/powergrid-source-validation-v1.0.0) on the contributor fork. This repository preserves both distributions, their notices, and their relative paths. The study's original protocols, measurements, and tagged assembly code remain available in the [source research record](https://github.com/SufianTA/PowerAgentBench/tree/powergrid-source-validation-v1.0.0/gridwork-acpf/research/source_validation).

| Directory | Original asset | SHA-256 of the published ZIP |
|---|---|---|
| `solver/` | `PowerGrid_Metered_Solver_v1.0.0.zip` | `72f208aefa0189bc07dca059f73c692285741d33fe15bf50c1fe318cafe0b4d0` |
| `attribution/` | `PowerGrid_Terminal_Attribution.zip` | `29f474c8b807fe09e4b8a92b8e93c157f1f8a694d2dd4c813a89aeb7452e36b4` |

The standalone additions are the report-pair comparison command, checkout-level end-to-end controls, byte-for-byte release reconstruction checks, CI, and repository documentation. The original software ships with the MIT license and the Power Agent copyright notice. That notice is reproduced in [LICENSE](LICENSE) and in both package directories. The solver uses pandapower, PYPOWER, NumPy, SciPy and pandas under their respective licenses. It installs those packages from their published distributions. PowerArena supplies the external archive format. The local branch-terminal and source-equation reviewers and the included examples come from the cited release.

The original component manuals refer to the historical research checkout. Use the [solver guide](solver/KIT.md) for the fixed-topology input and output contract, the [archive guide](https://github.com/SufianTA/PowerAgentBench/blob/powergrid-source-validation-v1.0.0/gridwork-acpf/research/source_validation/decomposition/README.md) for native transfer study procedures, and the [precision notes](attribution/PRECISION.md) for export-rounding assumptions. Larger studies and third-party grid cases remain in the original linked archives with their associated source credits.

The IEEE 300-bus study retrieves the case and an archived native MATPOWER solution by immutable commit ID. The fresh runs use the released metered pandapower adapter. The source is MATPOWER's `case300`, derived from the IEEE 300-bus test case. [MATPOWER case and history](https://matpower.org/docs/ref/matpower7.1/lib/case300.html)
