# P38: object lifetime and RC index locality

**Decision: keep `PYADAMAS_RC_PAGE_HINT=1` opt-in.** It helps when many
unknown-reference checks revisit a small set of pages. It is not an object
allocation or dispatch optimization. Programs with no such lookups have no
reason to improve. The existing path remains the default while broader
low-locality and multi-worker measurements are outstanding.

## What was measured

The [P36 tree](../p36/generated/classic_long/py/binary_trees.py) retains its
nodes; allocations cannot simply be elided. The [dispatch case](../p36/generated/long/py/obj_dispatch.py)
reuses a small set of objects. [Records](records.py) is a separate scan over
mutable `list[object]` entries, with an independent lifetime and access pattern.
The startup control prints one integer. The compiler sample emits canonical
assembly for `unit-001` from a partitioned build, not a full cold build.

The runtime caches eight table positions per thread (64 bytes on x86-64).
There is no object pointer or copied bitmap in a hint. Every probe checks the
base in the current table and tests the live bit. Rehashing cannot leave a
dangling table pointer, and freeing one object does not invalidate neighboring
objects. [Index self-test and ownership rules](../../docs/design/runtime.md) and
[alias/exception regression](../../tests/run/rc_page_hint.py) cover the safety
contract. `PYADAMAS_RC_INDEX=hash` bypasses the hint.

## Reproduce on Linux

Use a Release build with the normal partitioned bootstrap, GNU time and a
permitted logical CPU. Run from the repository root; choose unused report paths.

```sh
PYADAMAS_BUILD_DIR=build/p38/native bash tools/checkall.sh --merge --jobs 12
python3 bench/p38/measure.py --compiler build/p38/native/pyadamas --core 26 --rounds 15 --json build/p38/acceptance.json
python3 bench/p38/measure.py --compiler build/p38/native/pyadamas --core 26 --rounds 15 --opt 3 --json build/p38/repeat-o3.json
```

The [driver](measure.py) pins itself and all children, disables unrelated tuning,
uses one codegen worker and builds each program once per tier. It alternates
off/on and on/off each round, compares every stdout with CPython, and checks
that compiler output is byte-identical. It records source, runtime, compiler
and binary hashes, sizes, timings, peak RSS and separate diagnostic runs.
`PYADAMAS_RC_STATS` and `PYADAMAS_RC_INDEX_STATS` are off during timing.
`hint_hits` counts validated page positions, including lookups of cleared bits;
it is not an object count. Instance bytes exclude headers and allocator padding.
The hint neither copies object data nor changes the number of allocations.

## Measured baseline

2026-12-27, Intel Xeon Gold 6252, Linux x86-64, logical CPU 26, GCC 15.2.0,
CPython 3.14.4. Each table cell gives **off / on**. Wall times include process
startup and the GNU time wrapper; CPU is median user + system time at the
wrapper’s 10 ms resolution. RSS is the maximum across 15 processes per arm.
A negative delta means less wall time. Do not interpret startup CPU zeros as
zero execution cost.

| Workload | Median ms | Minimum ms | CPU ms | Peak KiB | Delta |
|---|---:|---:|---:|---:|---:|
| startup-O2 | 2.93 / 2.87 | 2.78 / 2.80 | 0 / 0 | 2432 / 2432 | -1.83% |
| startup-O3 (noisy) | 3.21 / 3.31 | 2.92 / 2.97 | 0 / 0 | 2432 / 2432 | +3.05% |
| binary_trees-O2 | 597.43 / 566.60 | 575.45 / 552.33 | 590 / 550 | 89328 / 89328 | -5.16% |
| binary_trees-O3 | 598.52 / 572.88 | 575.48 / 553.56 | 590 / 560 | 89324 / 89264 | -4.28% |
| obj_dispatch-O2 | 557.24 / 557.56 | 554.94 / 555.82 | 550 / 550 | 2448 / 2452 | +0.06% |
| obj_dispatch-O3 | 558.44 / 557.88 | 557.15 / 555.56 | 550 / 550 | 2436 / 2436 | -0.10% |
| records-O2 | 440.07 / 414.67 | 437.85 / 413.34 | 430 / 410 | 3204 / 3204 | -5.77% |
| records-O3 | 442.06 / 415.19 | 438.65 / 413.85 | 430 / 410 | 3204 / 3204 | -6.08% |
| compile | 838.83 / 789.45 | 801.32 / 775.91 | 820 / 780 | 159676 / 159944 | -5.89% |

Diagnostic counts, with the hint on:

| O2 or compiler | Instances | Payload bytes | New slabs | Unknown inc / dec | Hint hits / index queries |
|---|---:|---:|---:|---:|---:|
| startup-O2 | 0 | 0 | 0 | 0 / 0 | 0 / 0 |
| binary_trees-O2 | 1048575 | 33554400 | 16384 | 6291450 / 4587448 | 13650028 / 14024625 |
| obj_dispatch-O2 | 100 | 2656 | 3 | 0 / 0 | 3 / 12 |
| records-O2 | 8552 | 205248 | 129 | 8847360 / 5898240 | 22809432 / 23593323 |
| compile | 145825 | 15537248 | 1780 | 0 / 8973 | 101880 / 127447 |

The startup-O3 on-arm median/minimum ratio exceeded 1.10. The repeat below
keeps the original data above; it does not substitute only the faster rows.

| Workload | Median ms | Minimum ms | CPU ms | Peak KiB | Delta |
|---|---:|---:|---:|---:|---:|
| startup-O3 | 3.00 / 2.97 | 2.83 / 2.79 | 0 / 0 | 2460 / 2432 | -1.21% |
| binary_trees-O3 | 622.11 / 582.62 | 575.90 / 561.61 | 610 / 570 | 89292 / 89260 | -6.35% |
| obj_dispatch-O3 | 563.20 / 561.36 | 556.54 / 555.48 | 550 / 550 | 2448 / 2452 | -0.33% |
| records-O3 | 446.37 / 418.43 | 439.86 / 412.52 | 440 / 410 | 3204 / 3204 | -6.26% |
| compile (noisy) | 828.27 / 887.06 | 794.13 / 787.93 | 820 / 880 | 159904 / 159820 | +7.10% |

The startup control had no hits and its direction changed across runs. In the
repeat, the compiler on-arm also exceeded 1.10. The compiler sees far fewer
lookups than the two allocation/access workloads, so do not infer a compiler
speedup from a single run. The compile-only recheck uses the same driver and
empty optimization list (no application timings):

```python
from argparse import Namespace
from pathlib import Path
from bench.p38.measure import run
import tempfile, json
with tempfile.TemporaryDirectory(prefix="pa-p38-compile-") as work:
    report = run(Namespace(compiler=Path("build/p38/native/pyadamas"), core=26, rounds=15, opt=[]), Path(work))
report["command"] = ["bench.p38.measure.run", "compile only", "core=26", "rounds=15", "build/p38/native/pyadamas"]
with open("build/p38/repeat-compile.json", "x") as out:
    json.dump(report, out, indent=2)
print(report["results"]["compile"]["summary"])
```

| Workload | Median ms | Minimum ms | CPU ms | Peak KiB | Delta |
|---|---:|---:|---:|---:|---:|
| compile (noisy) | 810.41 / 863.91 | 779.81 / 779.99 | 800 / 850 | 159876 / 159908 | +6.60% |

The recheck is still noisy. Its minimum changed by less than 0.2 ms, but the
enabled median was 6.60% slower. Keep that result visible and exclude compiler
time from any speedup claim. The repeated gains are specific to the tree and
record scan, not to dispatch or general compilation. No workload changed its
output. The hint is disabled by default.

The merge gate used 12 slots and completed in 99.81 s, including a 54.32 s
single cold self-build lane. This is not a release fixed-point proof. The
tested compiler was 58,117,792 bytes; its runtime object was 1,969,152 bytes.
The recorded SHA-256 values match the merge report:

- Compiler: `e50d1a88812717333ab495684a6bde9d48e4ff22a73a87820d2efd7c92ee1e50`
- Runtime: `376a05ad2693ca34747c1e3e5dc633dbeee2d1709d06af58f4c7742809815e10`
