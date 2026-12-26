# Contribution of specialized SIMD to the benchmarks (A/B)

> Historical record (measured 2026-11-22). The specialized SIMD path described here was later removed; in the current tree generic auto-vectorization (`PYADAMAS_VECT`, on by default, with AVX2/AVX-512 dispatch) is the vectorization path, and setting `PYADAMAS_SIMD` non-zero is an error. The table below records the historical measurement; do not read its recommendations as current defaults.

Question: how much of the good ratios in `bench/compare` came from loop-shape templates **written for these programs**, rather than general code quality? This record answers that.

## Mechanism

At the time there were two vectorization paths with opposite defaults:

| Path | Implementation (historical) | Criterion | Default |
|---|---|---|---|
| Specialized SIMD | Shape-specific templates in the compiler backend (removed) | **Fixed IR opcode templates** (reduction / int map / nbody pair / pair force loop), comparing instruction sequences one by one | **on** |
| Generic auto-vectorization | Generic loop vectorizer (now `src/backend/o2_vec*.py`) | Recognizes map/reduction in arbitrary countable loops | **off** |

The templates did no name matching, no source-text matching, and used no literal constants from the benchmarks - but the templates were written following the loop bodies of these programs, and did not trigger for other shapes.

## Measurement method

Same binary, same `.py`; only `PYADAMAS_SIMD=0` and a `--rebuild` recompile. The two artifacts ran **alternately** (A,B,B,A...) for 6-12 rounds taking the minimum, to cancel system drift. Measured 2026-11-22 on a multi-tenant machine; a single run itself has +/-2x jitter, so read **direction** and **magnitude**, not decimal places.

## Results

| Case | SIMD on | SIMD off | Cost of disabling | Conclusion |
|---|---|---|---|---|
| `matmul` | 5.0-5.8 ms | 22.2-23.9 ms | **3.8-4.7x slower** | gain almost entirely from the specialized path |
| `spectral_norm` | 13.9-26.4 ms | 53.4-56.0 ms | **2.0-4.0x slower** | same |
| `nbody` | 18.1 ms | 33.0-39.5 ms | **1.8-2.2x slower** | same |
| `fannkuch` | 6.4-11.7 ms | 7.9-14.7 ms | within noise (sign unstable) | no conclusion |
| `sieve` | 16.2-28.5 ms | 26.3-27.2 ms | within noise | no conclusion |
| `fib` | 19.2-31.9 ms | 19.2-32.0 ms | within noise | no conclusion |
| `binary_trees` | 4.64 ms | 4.65 ms | no difference | none |
| `mandelbrot` / `nqueens` / `fasta` / `collatz` / `wordfreq` | - | - | no stable difference measured | no conclusion |

## How to read the table

1. `matmul` (76.9x), `spectral_norm` (104.7x), `nbody` (68.7x) - **the three best rows in the result table were exactly what specialized SIMD covered**. Disabling that path dropped them to the same magnitude as Go/C++ or even slower.
2. Conversely, among the 9 "clearly slower" cases in `RESULTS-0.383.md`, `sieve`/`wordfreq` were newly written for that round and **had never been optimized**, landing at 0.34x/0.47x of Go. That number is the true level "without shape-template help".
3. The gap between the two numbers is the scale of "fitting": **loops covered by templates were 2-4x faster, uncovered ones 2-3x slower**.

## Was this cheating?

Not a rule violation, but it should be disclosed:

- The criterion was IR structure, not program name; any code written in that shape benefited, which is clean.
- But "templates written following these programs" means **a slightly different shape degrades**, which is fitting, not general code-quality improvement.
- The thing that should have changed was the defaults: generic vectorization was **off** by default, specialized templates were **on** by default. For general performance, the default should have been reversed.

## Recommendations (historical)

1. Result tables should give two columns: default pipeline and `PYADAMAS_SIMD=0` "generic pipeline". The latter is the extrapolatable level.
2. New benchmarks (`collatz`/`sieve`/`wordfreq` added at that time) should **not be tuned for** after writing, keeping them as an "unfitted control group".
3. Medium term: make generic vectorization the default path and let specialized templates gradually become its supplement.
