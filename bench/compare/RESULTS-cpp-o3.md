# Four-language classic benchmark comparison

> Historical snapshot: includes CPython columns; see [bench/README.md](../README.md). New conclusions must not cite the CPython columns.

Generated: 2026-11-20 18:42

Environment: Linux-7.0.0-38-generic-x86_64-with-glibc2.43, CPU not identified; Python 3.14.4; go version go1.26.10 linux/amd64; g++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0.

Each implementation was run 5 times and the minimum taken; PyAdamas was compiled with a Release build (generated code -O2) with **SIMD on by default + LOOP_OPT=1 + RA_OPT=1** (0.336); Go used default optimization; **C++ used `g++ -O3`** (specified for this round; the wrapper replaced -O2 -> -O3). Compile time is excluded.

> Note: multi-tenant load window (devirt agent in parallel); absolute values fluctuate; **same-round relative ratios are authoritative**.

| Case | N | CPython | PyAdamas | Go | C++ | PyAdamas/CPython | Output match |
|---|---|---|---|---|---|---|---|
| `binary_trees` | 12 | 18.2 ms | 2.3 ms | 3.6 ms | 3.6 ms | 7.94x | yes |
| `fannkuch` | 8 | 57.5 ms | 9.7 ms | 9.5 ms | 5.4 ms | 5.96x | yes |
| `fasta` | 40000 | 46.8 ms | 4.5 ms | 5.6 ms | 4.2 ms | 10.41x | yes |
| `fib` | 32 | 403.4 ms | 19.7 ms | 16.9 ms | 16.5 ms | 20.49x | yes |
| `mandelbrot` | 350 | 466.8 ms | 26.0 ms | 17.1 ms | 14.2 ms | 17.98x | yes |
| `matmul` | 120 | 206.1 ms | 4.2 ms | 9.3 ms | 7.1 ms | 49.52x | yes |
| `nbody` | 50000 | 583.5 ms | 11.2 ms | 13.0 ms | 14.7 ms | 52.32x | yes |
| `nqueens` | 12 | 694.1 ms | 90.9 ms | 62.9 ms | 62.6 ms | 7.64x | yes |
| `spectral_norm` | 600 | 1482.9 ms | 12.8 ms | 15.1 ms | 14.2 ms | 115.61x | yes |

Cases: nbody (5-body integration), spectral_norm (spectral norm iteration), matmul (integer matrix multiplication), nqueens (N-queens backtracking), mandelbrot (iteration counting), fib (naive recursion), fannkuch (permutation flipping), binary_trees (binary tree allocation), fasta (pseudo-random sequence generation).
