# Four-language classic benchmark comparison

> Historical snapshot: includes CPython columns; see [bench/README.md](../README.md). New conclusions must not cite the CPython columns.

Generated: 2026-11-29 (measured this round, `bench/compare/run_compare.py --repeat 3`)

Environment: Linux-7.0.0-38-generic-x86_64-with-glibc2.43; Python 3.14.4; go version go1.26.10 linux/amd64; g++ (Ubuntu 15.2.0-16ubuntu1) 15.2.0.

Each implementation was run 3 times and the minimum taken; PyAdamas was compiled with a Release build (generated code `-O2`, `--rebuild` forcing a real compile per case; version 0.756), Go used default optimization, C++ used `g++ -O2`. Compile time is excluded; on a multi-tenant machine single-round absolute values can differ by 2x, so the minimum per round was merged.

**PyAdamas is the default pipeline** (0.756 tree, HEAD `2af1629`, version 0.756): generic auto-vectorization is on by default (AVX2 4-lane / AVX-512 8-lane dispatched at runtime by CPU), with no benchmark-targeted specialization.

| Case | N | CPython | PyAdamas | Go | C++ | PyAdamas/CPython | PyAdamas/fastest compiled implementation | Output match |
|---|---|---|---|---|---|---|---|---|
| `binary_trees` | 12 | 32.9 ms | 2.2 ms | 4.8 ms | 3.8 ms | 15.20x | 0.57x | yes |
| `collatz` | 50000 | 495.4 ms | 29.3 ms | 16.9 ms | 11.4 ms | 16.92x | 2.56x | yes |
| `fannkuch` | 8 | 71.9 ms | 10.1 ms | 7.0 ms | 5.9 ms | 7.08x | 1.71x | yes |
| `fasta` | 40000 | 32.4 ms | 2.0 ms | 3.2 ms | 3.0 ms | 16.07x | 0.66x | yes |
| `fib` | 32 | 415.1 ms | 26.6 ms | 17.5 ms | 9.4 ms | 15.62x | 2.82x | yes |
| `mandelbrot` | 350 | 479.3 ms | 9.8 ms | 19.4 ms | 26.1 ms | 48.70x | 0.51x | yes |
| `matmul` | 120 | 219.8 ms | 5.0 ms | 5.6 ms | 5.0 ms | 43.70x | 1.01x | yes |
| `nbody` | 50000 | 588.9 ms | 28.2 ms | 10.0 ms | 7.3 ms | 20.87x | 3.89x | yes |
| `nqueens` | 12 | 705.6 ms | 85.0 ms | 63.2 ms | 76.5 ms | 8.30x | 1.35x | yes |
| `sieve` | 500000 | 302.0 ms | 7.3 ms | 8.4 ms | 5.8 ms | 41.60x | 1.26x | yes |
| `spectral_norm` | 600 | 1495.8 ms | 27.1 ms | 15.3 ms | 25.3 ms | 55.11x | 1.77x | yes |
| `wordfreq` | 200000 | 190.0 ms | 27.5 ms | 26.1 ms | 30.7 ms | 6.92x | 1.05x | yes |

Total 12 cases. Against CPython: all faster; against the faster of Go/C++: 3 faster, 8 slower, 1 within +/-5% noise.

Cases: nbody (5-body integration), spectral_norm (spectral norm iteration), matmul (integer matrix multiplication), nqueens (N-queens backtracking), mandelbrot (iteration counting), fib (naive recursion), fannkuch (permutation flipping), binary_trees (binary tree allocation), fasta (pseudo-random sequence generation), collatz (Collatz step count), sieve (Sieve of Eratosthenes count), wordfreq (LCG word generation + dict counting).

## Verification and notes (0.756 recheck)

- Compiler: Release build at HEAD `2af1629 2026-11-29` (0.756); generated code `-O2`, `--rebuild` per case.
- All 12 outputs are byte-identical to CPython (`run_compare.py` compares them).
- This round took the minimum of three runs (previous archives used five); machine load and CPU frequency cause +/-5% jitter, so cross-date comparisons only use magnitude.
- The user-mode instruction-count baseline for the 12 `-O2` artifacts is in `tools/perf_baseline.txt` (the old `--perf` refresh tier is not part of the current gate).

## Appendix: nbody recheck (0.758)

The `nbody` 28.2 ms above was an inflated sample due to machine load (`--repeat 3` picked a disturbed round). 0.758 did an A/B in a quiet window with 10 runs (min) + median:

| Configuration | min | median |
|---|---|---|
| Default (VECT+AVX2+AVX-512 dispatch) | **16.57 ms** | 30.29 ms |
| `PYADAMAS_AVX512=0` | 16.57 ms | 30.24 ms |
| `PYADAMAS_AVX2=0` | 16.67 ms | 30.14 ms |
| AVX2+AVX-512 both off | 16.59 ms | 30.20 ms |
| `PYADAMAS_VECT=0` | 32.76 ms | 46.69 ms |

Conclusion: `nbody` min is around 16.6 ms, consistent with the 0.480 archive; **AVX2/AVX-512 switches have no effect on nbody** (its loop shape did not hit the 4/8-lane path), while generic vectorization as a whole still gives about 2x benefit (16.6 vs 32.8 ms). Median is heavily affected by multi-tenant load; cross-date comparisons only use min/instruction counts.
