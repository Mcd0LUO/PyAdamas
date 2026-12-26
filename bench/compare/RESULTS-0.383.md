# Four-language classic benchmark comparison

> Historical snapshot: includes CPython columns; see [bench/README.md](../README.md). New conclusions must not cite the CPython columns.

Generated: 2026-11-22 13:47

Environment: Linux-7.0.0-38-generic-x86_64-with-glibc2.43, CPU not identified; Python 3.14.4; go version go1.26.10 linux/amd64; g++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0.

Each implementation ran 3 rounds x 9 runs per round, taking the minimum of all samples; PyAdamas was compiled with a Release build (generated code `-O2`, `--rebuild` forcing a real compile each time; version 0.383), Go used default optimization, C++ used `g++ -O2`. Compile time is excluded; on a multi-tenant machine single-round absolute values can differ by 2x, so the minimum per round was merged.

**In the default pipeline, floating-point loop vectorization used IR-shape templates** (reduction / int map / nbody pair; specialized SIMD, on by default in that version), while generic auto-vectorization was off by default. Disabling specialized SIMD made `matmul`/`spectral_norm`/`nbody` 2-4x slower, with the others within noise - see `bench/compare/SIMD-AB.md`. The three best rows in the table were covered by the shape templates; uncovered patterns such as `sieve`/`wordfreq` represent the extrapolatable level. (Historical note: the specialized templates and switch were later removed; generic auto-vectorization now lives in `src/backend/o2_vec*.py` and is on by default.)

| Case | N | CPython | PyAdamas | Go | C++ | PyAdamas/CPython | PyAdamas/fastest compiled implementation | Output match |
|---|---|---|---|---|---|---|---|---|
| `binary_trees` | 12 | 18.1 ms | 2.1 ms | 4.2 ms | 3.3 ms | 8.76x | 1.60x | yes |
| `collatz` | 50000 | 482.3 ms | 28.4 ms | 15.2 ms | 11.5 ms | 17.01x | 0.40x | yes |
| `fannkuch` | 8 | 57.2 ms | 8.0 ms | 6.9 ms | 3.3 ms | 7.14x | 0.41x | yes |
| `fasta` | 40000 | 31.6 ms | 2.0 ms | 4.8 ms | 4.2 ms | 15.62x | 2.09x | yes |
| `fib` | 32 | 402.8 ms | 19.2 ms | 16.6 ms | 6.6 ms | 21.00x | 0.35x | yes |
| `mandelbrot` | 350 | 465.3 ms | 18.0 ms | 16.6 ms | 14.7 ms | 25.80x | 0.82x | yes |
| `matmul` | 120 | 203.9 ms | 2.7 ms | 7.1 ms | 6.4 ms | 76.90x | 2.42x | yes |
| `nbody` | 50000 | 575.4 ms | 8.4 ms | 9.9 ms | 7.6 ms | 68.74x | 0.91x | yes |
| `nqueens` | 12 | 690.3 ms | 99.0 ms | 62.8 ms | 62.0 ms | 6.98x | 0.63x | yes |
| `sieve` | 500000 | 301.4 ms | 16.7 ms | 5.7 ms | 9.1 ms | 18.10x | 0.34x | yes |
| `spectral_norm` | 600 | 1484.9 ms | 14.2 ms | 15.1 ms | 12.5 ms | 104.69x | 0.88x | yes |
| `wordfreq` | 200000 | 173.1 ms | 35.2 ms | 23.2 ms | 16.5 ms | 4.91x | 0.47x | yes |

Note: in this snapshot the `PyAdamas/fastest compiled implementation` column values were recorded as min(Go, C++) / PyAdamas (values >1 mean PyAdamas is slower); later snapshots use PyAdamas / min(Go, C++).

Total 12 cases. Against CPython: all faster; against the faster of Go/C++: 3 clearly faster, 9 clearly slower, 0 within +/-5% noise.

Clearly slower: `collatz`, `fannkuch`, `fib`, `mandelbrot`, `nbody`, `nqueens`, `sieve`, `spectral_norm`, `wordfreq`

Cases: nbody (5-body integration), spectral_norm (spectral norm iteration), matmul (integer matrix multiplication), nqueens (N-queens backtracking), mandelbrot (iteration counting), fib (naive recursion), fannkuch (permutation flipping), binary_trees (binary tree allocation), fasta (pseudo-random sequence generation), collatz (Collatz step count), sieve (Sieve of Eratosthenes count), wordfreq (LCG word generation + dict counting).
