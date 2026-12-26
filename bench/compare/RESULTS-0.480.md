# Four-language classic benchmark comparison

> Historical snapshot: includes CPython columns; see [bench/README.md](../README.md). New conclusions must not cite the CPython columns.

Generated: 2026-11-24 21:23

Environment: Linux-7.0.0-38-generic-x86_64-with-glibc2.43, CPU not identified; Python 3.14.4; go version go1.26.10 linux/amd64; g++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0.

Each implementation was run 5 times and the minimum taken; PyAdamas was compiled with a Release build (generated code `-O2`, `--rebuild` forcing a real compile each time; version 0.480), Go used default optimization, C++ used `g++ -O2`. Compile time is excluded; on a multi-tenant machine single-round absolute values can differ by 2x, so the minimum per round was merged.

**Here PyAdamas is the default pipeline**: generic auto-vectorization (now in `src/backend/o2_vec*.py`) is on by default and hits 5/12 benchmarks (matmul -86.5%, spectral_norm -59.6%, sieve -51.9%, nbody -45.2%, mandelbrot -36.3%). The benchmark-loop-shaped specialized SIMD templates (`PYADAMAS_SIMD`) were **deleted entirely** in 0.480 - they no longer matched the current IR once. In other words: this table does not use benchmark-targeted specialization.

| Case | N | CPython | PyAdamas | Go | C++ | PyAdamas/CPython | PyAdamas/fastest compiled implementation | Output match |
|---|---|---|---|---|---|---|---|---|
| `binary_trees` | 12 | 31.8 ms | 2.2 ms | 5.1 ms | 3.7 ms | 14.40x | 1.67x | yes |
| `collatz` | 50000 | 481.8 ms | 18.5 ms | 15.6 ms | 12.3 ms | 26.09x | 0.67x | yes |
| `fannkuch` | 8 | 70.8 ms | 7.5 ms | 5.7 ms | 4.7 ms | 9.46x | 0.62x | yes |
| `fasta` | 40000 | 31.8 ms | 4.0 ms | 5.1 ms | 3.2 ms | 7.97x | 0.79x | yes |
| `fib` | 32 | 404.7 ms | 33.0 ms | 23.4 ms | 10.4 ms | 12.26x | 0.32x | yes |
| `mandelbrot` | 350 | 478.4 ms | 15.5 ms | 29.2 ms | 20.4 ms | 30.92x | 1.32x | yes |
| `matmul` | 120 | 205.4 ms | 4.3 ms | 6.3 ms | 3.8 ms | 47.90x | 0.88x | yes |
| `nbody` | 50000 | 589.5 ms | 16.1 ms | 18.8 ms | 16.7 ms | 36.71x | 1.04x | yes |
| `nqueens` | 12 | 702.8 ms | 98.1 ms | 75.0 ms | 75.0 ms | 7.17x | 0.77x | yes |
| `sieve` | 500000 | 318.7 ms | 7.0 ms | 6.6 ms | 9.3 ms | 45.83x | 0.95x | yes |
| `spectral_norm` | 600 | 1484.2 ms | 26.0 ms | 16.1 ms | 14.0 ms | 57.11x | 0.54x | yes |
| `wordfreq` | 200000 | 187.4 ms | 40.5 ms | 40.1 ms | 29.1 ms | 4.63x | 0.72x | yes |

Note: in this snapshot the `PyAdamas/fastest compiled implementation` column values were recorded as min(Go, C++) / PyAdamas (values >1 mean PyAdamas is slower); later snapshots use PyAdamas / min(Go, C++).

Total 12 cases. Against CPython: all faster; against the faster of Go/C++: 2 clearly faster, 8 clearly slower, 2 within +/-5% noise.

Clearly slower: `collatz`, `fannkuch`, `fasta`, `fib`, `matmul`, `nqueens`, `spectral_norm`, `wordfreq`

Cases: nbody (5-body integration), spectral_norm (spectral norm iteration), matmul (integer matrix multiplication), nqueens (N-queens backtracking), mandelbrot (iteration counting), fib (naive recursion), fannkuch (permutation flipping), binary_trees (binary tree allocation), fasta (pseudo-random sequence generation), collatz (Collatz step count), sieve (Sieve of Eratosthenes count), wordfreq (LCG word generation + dict counting).

## Verification and notes (0.480 recheck)

- Compiler: Release build at HEAD `44ca045` (0.480); generated code `-O2`, `--rebuild` per case.
- All 12 outputs are byte-identical to CPython (`run_compare.py` compares them; last column "Output match").
- User-mode instruction counts of the 12 `-O2` artifacts are in `tools/perf_baseline.txt` (refreshed for 0.480).
- **Codon nine cases (7 comparable)**: `python3 tools/codon_cmp.py --rounds 5 --out .ref_proj/benchmarks/pyadamas-0.480-vs-codon-0.20.7.json` (same source with `codon build -release`, pinned core, 5 alternating rounds taking min, both sides' outputs must match CPython):

| Case | PyAdamas | Codon | PA/Codon |
|---|---|---|---|
| fib | 21.6 ms | 16.0 ms | 1.352 |
| mandelbrot | 12.9 ms | 22.7 ms | 0.570 |
| matmul | 6.5 ms | 12.9 ms | 0.509 |
| nbody | 18.2 ms | 17.6 ms | 1.030 |
| nqueens | 87.1 ms | 101.2 ms | 0.861 |
| spectral_norm | 17.5 ms | 20.8 ms | 0.840 |
| obj_dispatch | **291.9 ms** | **113.6 ms** | **2.570** |

Geometric mean **PA/Codon = 0.960 (n=7)**. `binary_trees` / `fannkuch` did not compile with Codon 0.20.7 (generic annotations in this repo's sources are incompatible: `'str' does not match expected type 'Node[str,str]'`), so they are not comparable.
`obj_dispatch` remains the only clearly trailing item (2.57x): at that time the default pipeline did not enable RC borrow (`PYADAMAS_BORROW_OPT=1`: 300.59 -> 202.24 ms, 1.78x vs Codon); that switch remained opt-in by the decision at the time.
