# Four-language classic benchmark comparison

> Historical snapshot: includes CPython columns; see [bench/README.md](../README.md). New conclusions must not cite the CPython columns.

Generated: 2026-12-07 10:09 (PyAdamas 0.951, HEAD `d88fac8`, `--repeat 5`)

Environment: Linux-7.0.0-44-generic-x86_64-with-glibc2.43, CPU not identified; Python 3.14.4; go version go1.27.4 linux/amd64; g++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0.

Each implementation was run 5 times and the minimum taken; PyAdamas was compiled with a Release build (generated code `-O2`, `--rebuild` forcing a real compile each time; version 0.951), Go used default optimization, C++ used `g++ -O2`. Compile time is excluded; on a multi-tenant machine single-round absolute values can differ by 2x, so the minimum per round was merged.

**Here PyAdamas is the default pipeline**: generic auto-vectorization (now in `src/backend/o2_vec*.py`) is on by default and hits 5/12 benchmarks (matmul -86.5%, spectral_norm -59.6%, sieve -51.9%, nbody -45.2%, mandelbrot -36.3%). The benchmark-loop-shaped specialized SIMD templates (`PYADAMAS_SIMD`) were **deleted entirely** in 0.480 - they no longer matched the current IR once, and keeping them would pass off "performance on the target" as general performance. In other words: this table does not use benchmark-targeted specialization.

| Case | N | CPython | PyAdamas | Go | C++ | PyAdamas/CPython | PyAdamas/fastest compiled implementation | Output match |
|---|---|---|---|---|---|---|---|---|
| `binary_trees` | 12 | 18.5 ms | 2.3 ms | 3.5 ms | 3.8 ms | 8.08x | 0.66x | yes |
| `collatz` | 50000 | 484.4 ms | 30.2 ms | 15.2 ms | 11.4 ms | 16.01x | 2.66x | yes |
| `fannkuch` | 8 | 71.3 ms | 8.1 ms | 8.0 ms | 4.5 ms | 8.84x | 1.80x | yes |
| `fasta` | 40000 | 32.5 ms | 2.3 ms | 5.1 ms | 4.1 ms | 14.38x | 0.55x | yes |
| `fib` | 32 | 403.2 ms | 14.7 ms | 16.7 ms | 6.5 ms | 27.40x | 2.25x | yes |
| `mandelbrot` | 350 | 466.5 ms | 19.0 ms | 17.3 ms | 14.7 ms | 24.60x | 1.29x | yes |
| `matmul` | 120 | 205.4 ms | 2.8 ms | 7.1 ms | 6.9 ms | 73.17x | 0.41x | yes |
| `nbody` | 50000 | 574.6 ms | 33.2 ms | 10.1 ms | 9.7 ms | 17.31x | 3.44x | yes |
| `nqueens` | 12 | 704.0 ms | 84.8 ms | 63.9 ms | 62.1 ms | 8.30x | 1.37x | yes |
| `sieve` | 500000 | 310.7 ms | 8.1 ms | 8.9 ms | 9.0 ms | 38.55x | 0.91x | yes |
| `spectral_norm` | 600 | 1498.5 ms | 39.0 ms | 15.3 ms | 22.7 ms | 38.46x | 2.54x | yes |
| `wordfreq` | 200000 | 176.6 ms | 31.0 ms | 21.9 ms | 16.6 ms | 5.69x | 1.87x | yes |

Total 12 cases. Against CPython: all faster; against the faster of Go/C++: 4 clearly faster, 8 clearly slower, 0 within +/-5% noise.

Clearly slower: `collatz`, `fannkuch`, `fib`, `mandelbrot`, `nbody`, `nqueens`, `spectral_norm`, `wordfreq`

Cases: nbody (5-body integration), spectral_norm (spectral norm iteration), matmul (integer matrix multiplication), nqueens (N-queens backtracking), mandelbrot (iteration counting), fib (naive recursion), fannkuch (permutation flipping), binary_trees (binary tree allocation), fasta (pseudo-random sequence generation), collatz (Collatz step count), sieve (Sieve of Eratosthenes count), wordfreq (LCG word generation + dict counting).

## Notes (0.951)

- **Ratio column methodology**: `PyAdamas/fastest compiled implementation` = PyAdamas time / min(Go, C++); <1 means PyAdamas is faster. The column had long been computed backwards in `run_compare.py` (using `min(go,cpp)/pyadamas`); fixed in 0.951; the corrected values match the historical methodology of [RESULTS-0.756.md](RESULTS-0.756.md) (verify with fib / matmul).
- **Absolute times are not directly comparable across versions**: the machine is multi-tenant and single-round wall clock can vary by 2x. On the same machine, alternating A/B for 0.950 vs 0.951 (minimum of 9 rounds) measured: wordfreq -0.7%, nbody -11.0%, binary_trees +2.3%, spectral_norm jittering between +0.1% and +0.5% and +22% (the latter is noise) - **0.951 introduced no systematic performance regression**.
- Outputs of all 12 cases are byte-identical to CPython / Go / C++ (`output_same` all true in the JSON).
