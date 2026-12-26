# Long-Term Roadmap

**Decision: after establishing correct baselines for correctness and performance
gaps, expand optimization coverage.** Milestones are not measured by the number
of optimization passes or a single geometric-mean rank. Phase numbers indicate
dependency order, not delivery dates.

PyAdamas remains purely AOT: it produces standalone native programs and
introduces no JIT, runtime recompilation, or interpreter fallback. CPython is
used only as an offline tool and test oracle. Use the
[language reference](../reference/language.md) and
[compatibility](../reference/compatibility.md) to distinguish defects from
deliberate design differences. Silent wrong values, crashes, and resource errors
may interrupt any phase; semantic gaps come next, performance last.

## Near-term plan

The plan below describes intended work, not already-delivered capability.
Stabilize data representation and lifetimes first, then decide whether an
optimization is worth implementing. Every phase must be independently mergeable
and revertible.

| Order | Next deliverable | Condition to move on |
|---|---|---|
| Near-term 1: container boundary | Build the source x target x operation test matrix. First distinguish explicit annotations, bare containers, and open lists, then cover nested aliases, indirect calls, cross-module cases, `extend`, slices, and dict unpacking. Put check, boxing, borrow, and transfer conventions in one table | Every path has valid values, mismatched values, and post-failure original-object checks; clarify whether it shares, rebuilds, or rejects. Dynamic values must not be converted merely by changing the static type |
| Near-term 2: calls and coroutines | Star and keyword expansion share parameter-existence rules; cover defaults, exception exits, cancellation and background-task leftovers, and repeated event-loop starts | Tests assert results, exception types, execution order, and next-round usability together; run targeted ASan for reference-transfer paths |
| Near-term 3: semantic gaps | Review `Optional[bool]`/`Optional[float]` empty-value representation separately (`int \| None` uses `pa_dyn_none()` to distinguish None from 0), cross-module container layout, closure cycles, and destructor order. Write executable counterexamples before deciding whether ABI migration is needed | `None`, zero, and empty containers are distinguishable; incompatible old modules get clear diagnostics; frozen canonical comparisons are not relaxed for production path changes |
| Medium-term: P38-P42 | Pick the first hotspot using the P36 long workloads and P37 self-build costs. Measure allocations, copies, and reference counts before moving to instruction-level optimization | Each item submits off/on comparisons, miss counterexamples, held-out workloads, and compile-cost impact. Keep a switch or revert if default-enable conditions below are not met |
| Long-term: P43-P45 | Start with module invalidation and incremental builds, then offline feedback and cross-module optimization combinations. Release packages must extract and run in a clean directory; release records link source tags, build manifests, and checksums | Releases must pass two-route cold fixed points and the full corpus. Platform expansion gets separate acceptance; package management and pya-lsp come last |

**The next iteration starts with the container boundary**: first build equivalence
tests for the same list written through direct arguments, methods, callbacks,
and imported functions, then unify entry decisions. If alias writes cannot be
proven safe, diagnose instead of letting the optimizer guess.

## Existing baseline: P34-P37

| Scope | Delivered | What it does not prove |
|---|---|---|
| P4-P19 | Layered, IR, machine, and runtime contracts plus historical fixed points; replayable, reducible semantic diffs | Historical fixed points do not prove the current release passes acceptance |
| P20-P21 | Dynamic numeric representation, boxing, and narrowing; some closure returns, heterogeneous iterator defaults, and direct await-chain cancellation | Static nullable numeric slots, general async iteration, and cycle collection still need verification |
| P22-P27 | Abstract interpretation, call-effect summaries, conservative MemorySSA and alias analysis, object elimination | SCCP, restricted field GVN, and cross-block DSE still need explicit enabling; only O3 runs escape by default after inline |
| P28-P30 | Saved-register reuse, bounded integer scheduling, SIMD for contiguous int list sum/xor | Not every loop can be vectorized |
| P31-P32 | [Offline PGO](pgo.md) affects block layout; [cross-module LTO](lto.md) replaces strictly proven integer leaf calls | Both are explicit switches and are not combined. PGO has no stable broad benefit yet; LTO's specialized speedup does not extrapolate to the whole project |
| P33-P34 | Integer TEST/LEA and paired dual-channel contiguous float updates passed three-tier verification | Integrated into x86_64 SysV and Win64 O2/O3 eligible paths; P30 SIMD and P32 LTO remain SysV-only and do not change floating-point association order. Mandelbrot masked batching already existed |
| P35 | Semantic and resource safety audit: dynamic-boundary fail-closed diagnostics, Optional/container/module and async cancellation/closure-cycle/destructor three-tier regressions | `Optional[bool]`/`Optional[float]` zero empty sentinels (`int \| None` distinguishes None from 0), container slot/cross-module ABI, and GC cycle finalizers remain declared limits; no GC/ABI migration |

The modern CLI (`build`/`run`/`asm`/`check`) defaults to O2; legacy/internal
bootstrap paths still default to O0. O2 has 32 passes; `-O3`, `--opt-level=3`,
and `--opt=pipe3` enter full O3 (33 passes). `--lower-opt=3` affects lowering
only; `-O1`, `-Os`, and `-Ofast` remain rejected. See
[Testing and gates](../development/testing.md).

### Why the order changed

- In P32 five-language same-machine tests, PyAdamas achieved the lowest median
  time in only 3 of 12 classic cases; after noise filtering, all 5 excluded cases
  lagged C. Reports must show both the full table and the common stable subset,
  not one instead of the other.
- The same P32 Mandelbrot binary on Xeon Gold 6252, core 39, over 15 interleaved
  rounds: default / AVX2-only / scalar median 11.48 / 12.04 / 23.23 ms; GCC in
  the same round 20.46 ms. The advantage comes from bounded-iteration masked
  batching (`src/backend/o2a.py`), not general scalar floating-point strength.
- P32 -> P34 same-machine same-core O3 over 65 interleaved rounds: Collatz
  13.49 -> 12.78 ms, N-body 10.21 -> 9.61 ms, Fannkuch 5.76 -> 5.82 ms. The last
  item remains a regression watch item. These include startup and are not
  cross-version five-language rankings.

## P35-P37: baseline scope and recheck requirements

These two lines can run in parallel: P35 reproduces semantic risks; P36 does
measurement and workload audits only. If P35 confirms a wrong value, fix it and
re-measure the baseline first. P37 accounts for compile cost separately and does
not mix in runtime performance changes.

| Phase | Deliverable | Evidence required to proceed |
|---|---|---|
| P35 semantic and resource safety | First check `Optional[int]` `None`/`0` round trips and container/module boundaries (`int \| None` is complete; `Optional[bool]`/`Optional[float]` sentinel boundaries still need review); then check async early exit, exception cancellation, closure cycles, and destructor order | Each item has a minimal counterexample, specification decision, and three-tier regression; paths that cannot be represented losslessly get explicit diagnostics, not silent truncation. ABI changes are reviewed separately |
| P36 performance baseline rebuild | Keep the old 12 items as historical reference; add equal-work long versions, held-out inputs, and non-isomorphic variants. First complete five-language implementations for object dispatch, memoization, and struct sorting, then unify queue, word-frequency, and string task definitions | Sorting checks order and content, not just sums; queue checks dequeue order; word frequency checks tie order. Items whose cross-language outputs/workloads are not equivalent are displayed but not ranked |
| P37 compile and cold self-build | Split planning, per-unit compilation, assemble/link, and verification; record incremental, cold builds, peak RSS, cache, and actual jobs separately | At least 3 runs on the same machine and resources; identify the slowest unit and serial segments; keep resource-safety caps, cache invalidation, and uncached self-builds. Do not attribute 1 vs 4 worker differences to optimization |

P36 current state: `bench/p36/` has six-task five-language reference
implementations, long-version N calibration, five-language long-version
correctness 6/6, and formal 15-round quiet-environment baselines for the six
primary tasks and classic 12 long versions (raw reports under `build/p36/`,
run instructions in [bench/p36/README.md](../../bench/p36/README.md)). P37
current state: first-round compile and cold self-build accounting is complete
(3 cold builds, no-change incremental, single-unit incremental, jobs 1/4/8
comparison, Job Object peak memory, slowest unit and serial segments; raw
evidence `build/p37/report.json`); the next stage can select P38-P42 projects
from measured bottlenecks.

## P38-P42: choose projects by transferable benefit

The table below is a candidate queue. After P36, reorder by real workload share,
time saved, semantic risk, and implementation cost. Each item presents
bottleneck evidence before any optimization is written; no-hit or no-benefit
items may be closed without forcing a default-on switch.

| Phase | Priority investigation | Boundaries that must hold |
|---|---|---|
| P38 objects and memory | Binary trees, object dispatch, compiler allocation hotspots; distinguish allocation count, reference counting, escape, and cache locality | Identity, aliasing, exception exits, destruction, and cycle collection; watch allocation volume and peak RSS together |
| P39 containers and strings | Fannkuch, FASTA, queues, string construction; check bounds checks, copies, growth, and index computation first | Negative indices, out-of-bounds, slice aliasing, Unicode, writes that happened before failure |
| P40 general integers and control flow | Branch cost model, conditional moves, loop invariants, and register pressure; measure predictable and unpredictable branches | Do not speculate paths that may throw or have side effects; cover negatives, bit-width boundaries, and division semantics |
| P41 strict floats and SIMD | Independent operation pairing, data layout, and memory access; check N-body, matrices, and non-benchmark kernels | Preserve IEEE order, exceptions, and scalar tails; no default fast-math, no substitution based on task names, formula constants, or answers |
| P42 optimizer pipeline decisions | Ablate SCCP, GVN, DSE, escape, and interactions one by one; evaluate O2 and O3 separately | Consider default-on only after correctness and effectiveness are proven for an item. Keep the native conservative path; never enable everything at once |

## P43 and later: cross-module, feedback, and release

- **P43 modules and separate compilation**: fix summary invalidation, dependency
  changes, cyclic imports, and mutable bindings first, then extend LTO to small
  functions and multiple modules. Compare full and incremental builds, artifact
  sizes, and runtime on real projects.
- **P44 offline feedback**: separate training, held-out, and reverse workloads;
  validate inline, hot/cold splitting, and branch decisions per item. Compare
  off / PGO-only / LTO-only / both only when P43 and feedback are independently
  revertible; stale profiles must never take effect silently.
- **P45 release trustworthiness**: recheck module ABI, reproducible builds,
  diagnostics, debug info, independent packages, and long-running resource
  behavior. Releases verify both monolithic and production-partition uncached
  three-generation fixed points per the [full gate](../development/testing.md),
  not a single cold self-build.
- **Platform and ecosystem last**: keep existing non-target paths such as Win64
  working; ARM64 expansion is deferred. Discuss package management and pya-lsp
  only after core semantics, ABI, and the release chain are stable.

## Acceptance and stop rules

1. **Correctness first**: verify default tier, O2, and O3 across native and
   independent packages. Run `--merge` once for production changes, plus O3;
   run targeted ASan for risky memory paths per repository rules. On failure keep
   seeds and raw output; never change golden files just to pass.
2. **Three kinds of benefit separately**: regular programs, recognizable loop
   shapes, explicit PGO/LTO; each gets an off comparison, actual hits, and miss
   counterexamples. Winning via filenames, fixed sizes, precomputed answers, or
   changing the algorithm is forbidden.
3. **Measurement convention**: same machine/core, input, and toolchain; at least
   15 interleaved rounds; report median, minimum, CPU time, and startup cost; new
   long targets 100-500 ms. Median/minimum > 1.10 marks noise and triggers
   re-measurement; keep the original table and exclusion reasons. Record source
   and binary digests, command lines, and per-item results.
4. **Default-on proposal threshold**: reproduce benefit on at least two workloads
   from different sources (including one sample not used for tuning). If a stable
   key item regresses by more than 3% or benefit falls within noise, re-measure
   and attribute first; keep an explicit switch or revert until explained. Do not
   treat win rate alone, geometric mean, or instruction count as pass criteria.
5. **Cost and reproducibility**: daily development builds plus diffs share a
   235-second budget; it does not apply to full merges or releases. Record actual
   concurrency, cold self-build, compile time, code size, and memory. Each phase
   submits rerunnable commands, positive/negative cases, raw reports, and whether
   it is kept.
