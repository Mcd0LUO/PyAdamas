# R43 C++ gap attribution: fannkuch / collatz (cpp2 subagent)

> Historical analysis snapshot. Baseline master `72e5bb81`, private Release build (generated code -O2); C++ with `g++ -O2`.

Timing: `bench/pinbench.py` pin-min methodology (pinned to the same idle core, 15 rounds, ABBA, warmup=2, min/median).
Instruction/branch/cache: valgrind cachegrind 3.26 (`--branch-sim=yes`); call counts via callgrind.

## 1. Reproduce baseline (pin, 15 rounds, CPU 95)

| Case | pa min/med (ms) | cpp min/med (ms) | pa/cpp (min) |
|---|---|---|---|
| fannkuch N=8 | 5.617 / 5.975 | 4.219 / 4.534 | **1.331** |
| collatz N=50000 | 13.715 / 13.812 | 12.969 / 13.044 | **1.058** |

**Fixed process startup overhead (important)**: on the same machine, pinned empty program min: pa 2.519 ms, cpp 2.191 ms; /bin/true 2.588 ms (including python fork+taskset exec). After deducting each empty-program baseline, the **algorithm segment**:

| Case | pa algorithm segment | cpp algorithm segment | Ratio |
|---|---|---|---|
| fannkuch | 3.10 ms | 2.03 ms | **1.53x** |
| collatz | 11.20 ms | 10.78 ms | 1.04x |

That is, fannkuch's 1.33x is diluted by ~2.5 ms fixed startup overhead; the true algorithm segment gap is 1.5x; collatz gap ~4%.

## 2. fannkuch: structural gap (Python list semantics vs C++ fixed-size arrays)

cachegrind totals:

| Metric | pa | cpp | Ratio |
|---|---|---|---|
| Ir | 16,550,525 | 7,276,407 | 2.27x |
| D refs | 8,427,722 | 2,655,631 | 3.17x |
| Conditional branches | 2,721,994 | 1,021,709 | 2.66x |
| Conditional branch mispredictions | 188,660 | 95,130 | 1.98x |
| D1/LLd misses | 4,488 / 3,853 | 16,112 / 9,437 | fewer in pa |

- cpp 7.28M Ir = main 4.76M (algorithm body) + memmove 0.56M (also algorithm) + **startup 1.95M**; pa startup only ~0.16M. **Algorithm-segment Ir: pa 16.39M vs cpp 5.32M = 3.08x** (cpp has more startup Ir, so the gap cannot be explained by startup).
- Two **algorithm-level transformations** in cpp beyond pa (confirmed by disassembly):
  1. `for (j=0;j<i;++j) perm[j]=perm[j+1]` (line 53) was turned into **memmove** by g++ (40,319 calls, 14 Ir/call, 0.56M total); pa does per-element 69,273 calls x 22 Ir = 1.52M.
  2. `for (i=0;i<n;++i) temp[i]=perm[i]` (n=8 compile-time constant): cpp uses 2x`movdqu`+`movups` (~4 Ir); pa uses `pa_list_copy_range`+memcpy (64+12 Ir/call).
- Per-round `temp = []` (20,160 times) lifetime = **4.14M Ir (25%)**: `pa_list_new` 55/call + `pa_list_inline8_alloc_fast` 21/call, `pa_list_copy_range` 64/call + memcpy 12/call, `pa_rc_dec_slow` 53/call; equivalent C++ semantics ~4 Ir.
- Permutation update segment (source lines 16/41-56) = 6.09M Ir (47% of function body). `perm[j] = perm[j+1]` 22 Ir/call, `count[i] += 1` 22 Ir/call (C++ about 4 each): each read/write = slot reload + len load + unsigned bounds check + elem_kind check (direct write only when kind==0). C++ `int` is 4 bytes; pa element is 8 bytes (D refs 3.17x).
- The reversal loop has BCE (one-time entry check + data pointer hoisting); inner swap 14.7 Ir/call ~= C++, not the bottleneck.
- **Diagnostic variant**: preallocate `temp` and overwrite in place (equivalent algorithm, avoiding per-round allocation/copy/free); same-round pin: pa 5.883 -> pa_hoist 5.561 (**-5.5% wall clock / -10% algorithm segment**). Removing all the allocation churn that accounts for 25% of instructions recovered only 5.5% wall clock - the gap is the combined dilution of checked list reads/writes + RC + 8-byte elements + lack of fixed-size array transforms, not a single hot spot. Small tweaks cannot approach 0.95.

## 3. collatz: g++ algorithm-level fusion + branch mispredictions dominate

cachegrind (original / fused diagnostic variant):

| Metric | pa | C++ | pa_fused | cpp_fused |
|---|---|---|---|---|
| Ir | 37,869,529 | 20,711,535 | 29,541,384 | 19,067,887 |
| Conditional branches | 10,243,578 | 5,124,904 | 6,912,296 | 5,124,908 |
| Mispredictions | 1,704,061 | 1,559,705 | 1,712,606 | 1,445,740 |

- C++ disassembly confirms g++ performed an **algorithm-level transformation**: the odd step is merged with the immediately following divide-by-2 (`n = (3n+1)>>1; c += 2`, since 3n+1 is always even), halving loop trips; pa has 2 conditional branches per step (parity + back edge), cpp averages 1.5.
- pin A/B fused source variant (15 rounds, CPU 94): pa 13.712 / cpp 12.747 / **pa_fused 13.061** / cpp_fused 11.307 -> pa_fused/cpp = **1.025** (same-round pa/cpp = 1.076); fusion explains about 2/3 of the gap.
- But pa_fused/cpp_fused = 1.155: pa_fused has 10.5M more Ir yet is only 15.5% slower; mispredictions 1.713M vs 1.446M (+267k) - **the wall-clock gap is dominated by the number of branch mispredictions** (~15 cycles each ~= 0.7 ms), not Ir.
- Manually inlining steps into the main loop: Ir 37.62M (-0.25M), mispredictions 1,704,366 (unchanged) -> inlining is not the cause.
- Modulo/constant-division strength reduction is not the issue: pa already emits `testq $1` + `sarq $1`, no idiv (DIVPOW2WIDE unrelated).

## 4. Conclusion (negative result)

1. **fannkuch 1.33x** (algorithm segment 1.53x): the gap is structural cost of "Python dynamic list semantics vs C++ fixed-size arrays", and C++ additionally gets g++'s memmove transform + fixed-size vectorization. A general improvement would require static elem_kind inference + local list escape analysis/stack allocation (large feature); this round found no 1-2 low-risk micro-changes (best single diagnostic gain -5.5% wall clock). **Recommend exempting it at algorithm/semantic level; do not chase 0.95.**
2. **collatz 1.06x** (algorithm segment 1.04x): gap ~= g++'s Collatz fusion transform + pa's extra 0.5 conditional branch per step causing +15% mispredictions. This belongs to algorithm transforms/loop rotation (sinking exit checks into the even branch + merging odd/even arms), not general micro-optimization. Keep as is; **do not introduce a targeted transform for this case.**
3. This round made **no source changes** (no compiler/runtime changes committed); all numbers can be re-run with the `bench/compare/` cases. Diagnostic variant scripts are not checked in; they can be reproduced from this report if needed.
