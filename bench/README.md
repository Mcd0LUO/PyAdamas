# bench

Performance benchmark directory. **Benchmark output no longer includes CPython**: CPython is kept only as a correctness oracle (in `tests/` and the oracle lanes) and never participates in timing, comparison, or tables. Three benchmark suites plus the P36 rebuild:

| Directory | Contents | Languages |
|---|---|---|
| `builtins/` | 53 built-in function microbenchmarks + 1 startup baseline (`run_bench.py`) | PyAdamas absolute time only |
| `compare/` | 12 classic algorithm benchmarks (`run_compare.py`) | PyAdamas / Go / C++ |
| `realistic/` | 6 realistic long-running program benchmarks (`run_realistic.py`) | PyAdamas / Go |
| `p36/` | P36 baseline rebuild: 6 canonical realistic tasks + classic long versions + display-only variants (`README.md`) | PyAdamas / Go / C++ / C / Rust |

`bench/compare/RESULTS-*.md` are historical snapshots that include CPython columns; **their numbers are kept unchanged**. Read them as "historical: CPython included"; new conclusions must not cite their CPython columns.

## Built-in function bench (`bench/run_bench.py`)

PyAdamas performance per built-in function: the same source is compiled to a native binary and run; compile time is excluded.

```bash
python3 bench/run_bench.py                      # full run (default 16-way parallel + per-case CPU pinning)
python3 bench/run_bench.py 13_sum 32_sorted     # selected cases only
python3 bench/run_bench.py --repeat 5           # minimum of 5 runs per case
python3 bench/run_bench.py --jobs 24            # adjust parallelism (--jobs 1 is serial)
python3 bench/run_bench.py --no-linear          # skip the 2N linearity check, faster

# report: Markdown snapshot + raw data
python3 bench/run_bench.py --md bench/RESULTS.md --json bench/report.json

# regenerate the table from existing results without re-running
python3 bench/run_bench.py --from-json bench/report.json --md bench/RESULTS.md
```

Run these commands from the repository root. The table is printed to stdout. `report.json` and `RESULTS.md` are the raw data and snapshot of the same run and are machine-dependent; when comparing base/after, use the same `--jobs` / `--repeat`.

## Comparing two result files

```bash
# normalize by ns/op (different N in the two files will not be misread as a slowdown)
python3 bench/cmp_bench.py --base bench/report.json --after /tmp/bench_after.json

# show only the 10 largest changes and write a Markdown report
python3 bench/cmp_bench.py --base a.json --after b.json --head 10 --md /tmp/cmp.md
```

"Self change" = base ns/op / after ns/op; >1 means after is faster. Only differences above `--threshold` (default 8%) are marked faster/slower, to avoid treating noise as a conclusion.

## perf sampling

```bash
bash bench/profile.sh 40_map          # case name, or a .py path
PERF_FREQ=1999 bash bench/profile.sh 47_open   # raise sampling frequency
```

The script compiles with the dev preset (appends `-g -fno-omit-frame-pointer` by default), runs `perf record` once, then prints self-time hot spots and call chains; `perf.data` stays in `$TMPDIR/pya-prof/`. The kernel must allow perf (`perf_event_paranoid <= 1` or run as root).

## Adding a case

Copy an existing `.py` under `bench/builtins/` and change three things: the filename (`<number>_<builtin>.py`), the first-line description (`# <name> - <description>`; the driver writes it into the result table), and the initial value on the `N = ` line. The body only needs to run on **PyAdamas** (CPython compatibility is no longer required). After adding it, run `python3 bench/run_bench.py --calibrate <case prefix>` and paste the printed `N_TABLE` entry back into the fixed table in `bench/run_bench.py`.

## How cases are designed

Each `bench/builtins/<number>_<builtin>.py` measures one built-in function; the first line is `N = <integer>` (the driver overrides it with the fixed value from `N_TABLE`).

Three rules make ns/op meaningful:

1. **Arguments must vary across loop iterations.** With `len(S)` (`S` constant), PyAdamas LICM hoists the whole call out of the loop, measuring "how strong the optimizer is" instead of "how expensive `len` is". Use indexed access such as `S[i % 64]` or the loop variable directly.
2. **Container built-ins are modified before being consumed.** `sum(T)` (`T` constant) would also be hoisted. Each iteration first sets `T[i % 64] = i` and then calls the built-in, so `T` is modified and cannot be hoisted.
3. **The result must be printed.** End with `print(total)` so the whole block is not removed as dead code.

The driver also runs PyAdamas a second time with `2N`: if the time does not roughly double, the loop body was optimized away (hoisted / constant-folded / DCE), and the number is only an "optimizer gain", not a "built-in cost". The "linear" column in the table is this check.

CPython output is no longer compared: cases with semantics that differ from CPython, such as `44_hash` / `46_id`, record only PyAdamas's own time.

## Known methodology

- Timing takes the **minimum** of multiple runs: noise only makes times longer, not shorter.
- Each case is pinned to a dedicated CPU: millisecond-scale native binaries migrate across cores and suffer 1.5-2.4x false overhead; unpinned numbers are not comparable. base/after must use the same parallelism and pinning.
- `N` is the fixed table `N_TABLE` in `bench/run_bench.py` (calibrated to about 0.25 s on PyAdamas). Absolute time differs across machines; compare across versions/machines with **ns/op** or the normalized ratio from `bench/cmp_bench.py`, not raw ms.
- "Net" time subtracts process startup overhead (`00_baseline` case: about 0.8 ms on PyAdamas).
- The PyAdamas side counts only **run** time, excluding compile time; compilation is static and does not participate in each run.
- CPU frequency and neighbor load still affect results; read magnitudes with care. For comparisons, run two rounds with the same parameters and take the median.

## Wall-clock methodology: pin-min only

The old methodology is unreliable on shared machines: `run_compare.py` defaults to "run N times per language and take the minimum", but languages are measured in separate batches; a +/-1.5 ms system jitter on a 10 ms case is 15%. Earlier nbody "1.22x" and 30% drift in nqueens/spectral_norm came from this.

The `--pin` methodology (opt-in; without it the default behavior is byte-for-byte unchanged) fixes four things:

1. All language runners (PyAdamas/Go/C++) are pinned with `taskset -c <cpu>` to the same **idle logical core**; core selection samples `/proc/stat` busy/idle differences and avoids cores whose SMT siblings are busy.
2. Each round runs each language once, in shuffled order with odd rounds reversed (ABBA), so system drift is averaged across languages instead of systematically hitting one.
3. Default 15 rounds, taking the min (clean sample) and also reporting median/p10; rows with median/min >1.10 are marked untrustworthy.
4. Before measuring each case, burn 200 ms on the measurement core to raise cpufreq (idle cores often stay at 1.0 GHz, making the first rounds of short cases 2x slower), and record start/end loadavg, core id, frequency, and governor.

```bash
# classic 12 benchmarks: pin-min methodology (recommended; --repeat has no effect under --pin)
PYADAMAS_BIN=$PWD/build/native/pyadamas python3 bench/compare/run_compare.py \
    --pin --pin-rounds 15 --json /tmp/pin.json --md /tmp/pin.md

# realistic 6 cases: pa/Go, pin-min is the default (--no-pin falls back to the old methodology)
PYADAMAS_BIN=$PWD/build/native/pyadamas python3 bench/realistic/run_realistic.py \
    --rounds 15 --json /tmp/real.json --md /tmp/real.md
```

**Conclusion rule**: performance conclusions only use pin-min min values (with median/min <= 1.10 for that row). Old `--repeat`/`--merge` tables are only for rough magnitudes and cannot decide wins within +/-10%. The JSON keeps per-language `samples` for recomputing/checking percentiles.

## Three-language classic benchmarks (`bench/compare/`)

The same algorithm is written in **PyAdamas / Go / C++** (`.py` compiled by PyAdamas; the same-named `.go` / `.cpp` are hand-written), comparing wall-clock time and checking that all three outputs are byte-identical.

```bash
# recommended: pin-min methodology (pinning + 15 alternating rounds, see previous section)
PYADAMAS_BIN=$PWD/build/native/pyadamas python3 bench/compare/run_compare.py \
    --pin --pin-rounds 15 --json /tmp/pin.json --md /tmp/pin.md

# historical comparison: old methodology (unpinned, batched). Do not use to judge wins within +/-10%.
PYADAMAS_BIN=$PWD/build/native/pyadamas python3 bench/compare/run_compare.py \
    --repeat 9 --json /tmp/r1.json
PYADAMAS_BIN=$PWD/build/native/pyadamas python3 bench/compare/run_compare.py \
    --merge /tmp/r1.json /tmp/r2.json /tmp/r3.json \
    --md bench/compare/RESULTS.md --json bench/compare/report.json
```

Adding a case: write `<name>.py` / `.go` / `.cpp` in the same directory; **all three must use the same `N`** (the driver reads `N = <int>` / `const N = <int>` / `static const int N = <int>;`), and the outputs must be byte-identical - rows that differ are marked **no** in the table.

Methodology:

- PyAdamas forces a real compile on every `--rebuild`. The modcache key does not include the compiler version, so a hit on old artifacts would measure a binary identical to the previous run.
- New conclusions always use `--pin` (previous section); old `--repeat`/`--merge` multi-round minima are the historical methodology, only for comparison with old RESULTS-*.md, and cannot decide wins within +/-10%.
- The table gives **pa/Go** and **pa/C++** ratios (pa time / other time; <1 means pa is faster); non-pin summary lines also count clearly faster/slower cases against the faster of Go/C++.
