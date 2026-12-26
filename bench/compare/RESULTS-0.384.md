# Four-language classic benchmark comparison

> Historical snapshot: includes CPython columns; see [bench/README.md](../README.md). New conclusions must not cite the CPython columns.

Generated: 2026-11-22 13:59

Environment: Linux-7.0.0-38-generic-x86_64-with-glibc2.43, CPU not identified; Python 3.14.4; go version go1.26.10 linux/amd64; g++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0.

Each implementation ran 2 rounds x 9 runs per round, taking the minimum of all samples; PyAdamas was compiled with a Release build (generated code `-O2`, `--rebuild` forcing a real compile each time; version 0.384), Go used default optimization, C++ used `g++ -O2`. Compile time is excluded; on a multi-tenant machine single-round absolute values can differ by 2x, so the minimum per round was merged.

**Here PyAdamas is the default pipeline**: generic auto-vectorization (now in `src/backend/o2_vec*.py`) is on by default; specialized SIMD templates written to match benchmark loop shapes were **moved out of the default pipeline** since 0.384 and were enabled only with `PYADAMAS_SIMD=1` (historical; that switch and the templates were later removed). With the specialized set off, `matmul`/`spectral_norm`/`nbody` were each about 4.5x slower, with the others within noise; the quantification and generalization plan is in the P41 item of [docs/design/roadmap.md](../../docs/design/roadmap.md). In other words: this table does not use benchmark-targeted specialization, so patterns such as `sieve`/`wordfreq` are compared under the same methodology.

| Case | N | CPython | PyAdamas | Go | C++ | PyAdamas/CPython | PyAdamas/fastest compiled implementation | Output match |
|---|---|---|---|---|---|---|---|---|
| `binary_trees` | 12 | 18.0 ms | 2.1 ms | 4.2 ms | 3.5 ms | 8.49x | 1.66x | yes |
| `collatz` | 50000 | 481.2 ms | 40.4 ms | 15.4 ms | 12.6 ms | 11.91x | 0.31x | yes |
| `fannkuch` | 8 | 57.3 ms | 10.4 ms | 5.9 ms | 4.2 ms | 5.49x | 0.40x | yes |
| `fasta` | 40000 | 31.8 ms | 2.0 ms | 4.5 ms | 4.2 ms | 16.12x | 2.12x | yes |
| `fib` | 32 | 401.4 ms | 19.2 ms | 16.6 ms | 6.6 ms | 20.86x | 0.34x | yes |
| `mandelbrot` | 350 | 466.2 ms | 18.2 ms | 17.2 ms | 14.0 ms | 25.57x | 0.77x | yes |
| `matmul` | 120 | 205.2 ms | 14.2 ms | 5.1 ms | 4.5 ms | 14.50x | 0.31x | yes |
| `nbody` | 50000 | 577.4 ms | 32.9 ms | 11.1 ms | 14.8 ms | 17.55x | 0.34x | yes |
| `nqueens` | 12 | 693.6 ms | 98.7 ms | 62.9 ms | 62.2 ms | 7.02x | 0.63x | yes |
| `sieve` | 500000 | 299.2 ms | 29.3 ms | 6.0 ms | 6.0 ms | 10.23x | 0.21x | yes |
| `spectral_norm` | 600 | 1487.3 ms | 53.5 ms | 15.8 ms | 19.1 ms | 27.79x | 0.29x | yes |
| `wordfreq` | 200000 | 172.7 ms | 35.4 ms | 23.6 ms | 17.0 ms | 4.88x | 0.48x | yes |

Note: in this snapshot the `PyAdamas/fastest compiled implementation` column values were recorded as min(Go, C++) / PyAdamas (values >1 mean PyAdamas is slower); later snapshots use PyAdamas / min(Go, C++).

Total 12 cases. Against CPython: all faster; against the faster of Go/C++: 2 clearly faster, 10 clearly slower, 0 within +/-5% noise.

Clearly slower: `collatz`, `fannkuch`, `fib`, `mandelbrot`, `matmul`, `nbody`, `nqueens`, `sieve`, `spectral_norm`, `wordfreq`

Cases: nbody (5-body integration), spectral_norm (spectral norm iteration), matmul (integer matrix multiplication), nqueens (N-queens backtracking), mandelbrot (iteration counting), fib (naive recursion), fannkuch (permutation flipping), binary_trees (binary tree allocation), fasta (pseudo-random sequence generation), collatz (Collatz step count), sieve (Sieve of Eratosthenes count), wordfreq (LCG word generation + dict counting).
