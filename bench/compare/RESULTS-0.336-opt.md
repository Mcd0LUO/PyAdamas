# Four-language classic benchmark comparison

> Historical snapshot: includes CPython columns; see [bench/README.md](../README.md). New conclusions must not cite the CPython columns.

Generated: 2026-11-20 18:32

Environment: Linux-7.0.0-38-generic-x86_64-with-glibc2.43, CPU not identified; Python 3.14.4; go version go1.26.10 linux/amd64; g++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0.

Each implementation was run 5 times and the minimum taken; PyAdamas was compiled with a Release build (generated code -O2) with **all optimization gates enabled** (`PYADAMAS_SIMD=1 PYADAMAS_LOOP_OPT=1 PYADAMAS_RA_OPT=1`, version 0.336), Go default optimization, C++ `g++ -O2`. Compile time is excluded.

> Note: the devirt agent was running in parallel, a multi-tenant load window; absolute values are higher/fluctuating, **relative ratios are reference only**. Gates were off by default and had to be enabled explicitly for this performance.

| Case | N | CPython | PyAdamas | Go | C++ | PyAdamas/CPython | Output match |
|---|---|---|---|---|---|---|---|
| `binary_trees` | 12 | 18.5 ms | 2.4 ms | 4.9 ms | 3.8 ms | 7.73x | yes |
| `fannkuch` | 8 | 71.8 ms | 13.2 ms | 9.6 ms | 6.3 ms | 5.42x | yes |
| `fasta` | 40000 | 46.0 ms | 2.1 ms | 5.4 ms | 3.6 ms | 21.83x | yes |
| `fib` | 32 | 403.7 ms | 32.3 ms | 16.6 ms | 6.5 ms | 12.49x | yes |
| `mandelbrot` | 350 | 479.0 ms | 18.2 ms | 16.7 ms | 14.2 ms | 26.31x | yes |
| `matmul` | 120 | 211.1 ms | 5.9 ms | 7.4 ms | 7.4 ms | 36.05x | yes |
| `nbody` | 50000 | 590.3 ms | 13.3 ms | 16.0 ms | 12.6 ms | 44.49x | yes |
| `nqueens` | 12 | 692.5 ms | 91.3 ms | 63.5 ms | 62.5 ms | 7.59x | yes |
| `spectral_norm` | 600 | 1503.8 ms | 25.8 ms | 15.3 ms | 26.2 ms | 58.20x | yes |

Cases: nbody (5-body integration), spectral_norm (spectral norm iteration), matmul (integer matrix multiplication), nqueens (N-queens backtracking), mandelbrot (iteration counting), fib (naive recursion), fannkuch (permutation flipping), binary_trees (binary tree allocation), fasta (pseudo-random sequence generation).
