# Four-language classic benchmark comparison

> Historical snapshot: includes CPython columns; see [bench/README.md](../README.md). New conclusions must not cite the CPython columns.

Generated: 2026-11-20 12:00

Environment: Linux-7.0.0-38-generic-x86_64-with-glibc2.43, CPU not identified; Python 3.14.4; go version go1.26.10 linux/amd64; g++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0.

Each implementation was run 5 times and the minimum taken; PyAdamas was compiled with a Release compiler (`-O3` compiler build, generated code default `-O2`; version 0.331 / `05680b7`; the harness mislabeled it dev/-O0 by path, actual default opt_level=2), Go used default optimization, C++ used `g++ -O2`. Compile time is excluded.

> Note: multi-tenant load window (another slim agent was building); absolute values are higher than the idle baseline; **relative ratios are authoritative**.

| Case | N | CPython | PyAdamas | Go | C++ | PyAdamas/CPython | Output match |
|---|---|---|---|---|---|---|---|
| `binary_trees` | 12 | 19.5 ms | 5.0 ms | 4.9 ms | 3.4 ms | 3.93x | yes |
| `fannkuch` | 8 | 60.6 ms | 10.9 ms | 10.9 ms | 4.5 ms | 5.54x | yes |
| `fasta` | 40000 | 45.2 ms | 4.7 ms | 5.0 ms | 3.5 ms | 9.71x | yes |
| `fib` | 32 | 403.4 ms | 19.4 ms | 16.9 ms | 7.3 ms | 20.83x | yes |
| `mandelbrot` | 350 | 481.4 ms | 18.4 ms | 16.8 ms | 14.2 ms | 26.15x | yes |
| `matmul` | 120 | 220.6 ms | 14.2 ms | 6.0 ms | 5.9 ms | 15.54x | yes |
| `nbody` | 50000 | 590.6 ms | 33.2 ms | 16.1 ms | 16.3 ms | 17.81x | yes |
| `nqueens` | 12 | 705.7 ms | 99.5 ms | 63.2 ms | 61.9 ms | 7.09x | yes |
| `spectral_norm` | 600 | 1497.7 ms | 54.4 ms | 15.9 ms | 15.1 ms | 27.51x | yes |

Cases: nbody (5-body integration), spectral_norm (spectral norm iteration), matmul (integer matrix multiplication), nqueens (N-queens backtracking), mandelbrot (iteration counting), fib (naive recursion), fannkuch (permutation flipping), binary_trees (binary tree allocation), fasta (pseudo-random sequence generation).
