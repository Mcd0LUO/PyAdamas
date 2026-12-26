# Four-language classic benchmark comparison

> Historical snapshot: includes CPython columns; see [bench/README.md](../README.md). New conclusions must not cite the CPython columns.

Generated: 2026-11-16 13:32

Environment: Linux-6.18.33.2-microsoft-standard-WSL2-x86_64-with-glibc2.41, CPU not identified; Python 3.13.5; go version go1.27.4 linux/amd64; g++ (Debian 14.2.0-19) 14.2.0.

Each implementation was run 5 times and the minimum taken; PyAdamas was compiled with the release preset (`-O2`), Go used default optimization, C++ used `g++ -O2`. Compile time is excluded.

| Case | N | CPython | PyAdamas | Go | C++ | PyAdamas/CPython | Output match |
|---|---|---|---|---|---|---|---|
| `binary_trees` | 12 | 12.2 ms | 1.3 ms | 1.4 ms | 1.1 ms | 9.20x | yes |
| `fannkuch` | 8 | 49.2 ms | 4.4 ms | 3.0 ms | 1.8 ms | 11.24x | yes |
| `fasta` | 40000 | 18.7 ms | 1.4 ms | 1.6 ms | 1.2 ms | 13.14x | yes |
| `fib` | 32 | 237.1 ms | 13.4 ms | 13.1 ms | 3.6 ms | 17.68x | yes |
| `mandelbrot` | 350 | 284.5 ms | 11.8 ms | 10.1 ms | 9.0 ms | 24.16x | yes |
| `matmul` | 120 | 226.6 ms | 15.6 ms | 2.6 ms | 2.0 ms | 14.52x | yes |
| `nbody` | 50000 | 303.9 ms | 16.8 ms | 4.8 ms | 3.8 ms | 18.06x | yes |
| `nqueens` | 12 | 633.5 ms | 92.3 ms | 52.4 ms | 53.4 ms | 6.86x | yes |
| `spectral_norm` | 600 | 830.2 ms | 31.3 ms | 10.6 ms | 10.2 ms | 26.51x | yes |

Cases: nbody (5-body integration), spectral_norm (spectral norm iteration), matmul (integer matrix multiplication), nqueens (N-queens backtracking), mandelbrot (iteration counting), fib (naive recursion), fannkuch (permutation flipping), binary_trees (binary tree allocation), fasta (pseudo-random sequence generation).
