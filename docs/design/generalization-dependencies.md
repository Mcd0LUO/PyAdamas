# Generalization Dependencies for P39-P45

> Status: second-round investigation note (2027-01-01). No compiler, runtime,
> or test source was changed for this document. Probes are exploratory and
> are not gate evidence or a default-on proposal.

This note follows the [roadmap](roadmap.md) with five investigation tracks:
P39 containers and strings, P40 general integers and control flow, P41 strict
floats and SIMD, P42 optimizer pipeline decisions, and P43-P45 cross-module,
feedback, and release. It records current mechanisms, feasible generalization
directions, prerequisite guards, and the second-round corrections to the
first-round static observations.

## Baseline and method

- Repository commit: `da93b959` (2027-01-01). The working tree carried
  concurrent runtime/bootstrap edits during this investigation; no source file
  was edited by this note.
- Current Windows compiler: `build/win/pyadamas.exe`, timestamp
  2027-01-01 20:37:08, SHA-256 prefix `B75615C83E095570`; runtime archive
  `build/win/rt_win64_full.a`, timestamp 20:37:00.
- Cross-target assembly used the same compiler with
  `--target=x86_64-win64` and `--target=x86_64-sysv`, so target differences
  are not caused by two different compiler builds. The Linux binary
  `build/native/pyadamas` (timestamp 2026-12-31 18:58) is older and was used
  only for an initial sanity check.
- Assembly counts are static counts in emitted `.s` text, not dynamic profile
  counts. Inline fast paths and slow fallback call sites are distinguished by
  reading the emitted blocks.

## Second-round findings and corrections

1. **Win64 and SysV do not run the same O2 vector/fast-path set.**
   `o2_vec_try` returns 0 when `st.abi.win64 == 1`
   (`src/backend/o2_vec_stream.py:976-979`), `vec_c_func_gate_ok` also rejects
   Win64 (`src/backend/o2_vec.py:207-210`), template G rejects Win64
   explicitly (`src/backend/o2_vec_group.py:358-365`), and `count_batches` does the
   same (`src/backend/o2a.py:568-570`). `try_digit_period` and
   `try_ascii_append` are called from this gated path and use the same gate.
   `o2_fpwin` has no Win64 rejection and works on both targets.
   Same-compiler evidence:
   - `mandelbrot`: Win64 405 instructions, 0 packed arithmetic; SysV 522
     instructions, `count_four=2`, `vaddpd=6`, `vmulpd=10`, `vdivpd=2`,
     `vsubpd=4`, `vcmppd=2`.
   - `nbody`: both targets have `mulpd=21`, `addpd=6`, `subpd=5` and
     `fp_check` (106 Win64 / 111 SysV); only SysV has extra generic shapes.
   - `str_build`: both targets have 0 generic VECT labels and the same list,
     string, and RC call counts; `try_ascii_append` matched only a local-slot
     probe on SysV (`char_map_slow` label), not on Win64.
2. **Static slow-path call sites overstate P39 dynamic overhead.** In
   `fannkuch`, `index.set` emits an inline bounds/kind path (`cmpq len, jb
   .Lidxsf...; cmpq $0,24(%rdi); movq ...`) and only calls `pa_list_set` on
   the negative/out-of-range or mismatched-kind fallback. `index.get` has the
   same guarded fast-path shape. The first-round call counts are therefore
   slow-fallback sites, not proof of one runtime call per access. The
   remaining structural costs are per-iteration container creation (for
   example `temp = []` in `fannkuch`, and `parts = []` / `out = []` in
   `str_build`), bounds/kind guards on every access, and RC cleanup traffic.
3. **Non-negative proof is still lost across default `scalar_ssa`.**
   Optimised IR for `mod_loop` and `for_div` has `mov` phi copies in
   `ssa.edge` blocks and no counter `load.slot`/`store.slot`; the backend
   proof runs after IR optimisation (`src/backend/analysis.py:580`). The
   fresh compiler still shows the difference: default `p40_nn.py` has
   `sarq $63=7`, magic `mulq=7`, `decq=5`; with `PYADAMAS_SCALAR_SSA=0` it
   has `sarq $63=5`, magic `mulq=5`, `decq=3`, and the `h // 7` path uses
   unsigned magic. Output is unchanged (`104282`, `761`, `14`, `-15`, `4`).
   With scalar SSA disabled, `for_div` also loses its signed correction
   sequence. Root cause is in `nn.py`: `asm_nn_window_bits` seeds only
   `load.slot` counters and `asm_nn_bounded_bits` handles only slot/global
   patterns, with no `mov`/phi join propagation. Lowering already has a
   `vnn` pool (`src/shared/facts.py`, `src/lower/builder.py:96-100`) but only
   marks constants, `len`, and select operations, not loop-carried values.
4. **A first-round apparent `str_build` speedup was binary drift, not a
   P40 win.** The old runtime archive produced different executables. After
   the 20:37 rebuild, a fresh default binary and a fresh
   `PYADAMAS_SCALAR_SSA=0` binary gave identical output and, over 9 ABBA
   serial rounds, median 614.7 ms vs 617.3 ms (min 608.9 vs 608.3 ms, ratio
   0.996). No runtime benefit is claimed for `str_build`; codegen improvement
   must still be validated with a pinned 15-round run on selected workloads.
5. **Vector regression names are not hit evidence.** Same-compiler O2 assembly
   for `tests/run/vect_*.py` and `simd_*.py` shows generic
   `# VECT generic loop` labels on SysV only for `vect_map_reduce_convert.py`
   (10 loops) and `vect_induction_var_arith.py` (1 loop). Many others emit
   zero VECT labels and rely on scalar fallback or on `fpwin`/`count_four`
   specialised paths; for example `vect_multi_reduction.py` emits zero VECT
   and zero packed arithmetic on both targets despite its multiple-reduction
   comment. Do not infer vectorisation from test names; count labels or add
   explicit hit counters.
6. **Opt-in P42 passes show zero hits on two long workloads.** Standalone
   `--opt=sccp`, `--opt=gvn`, `--opt=dse`, `--opt=escape`, and
   `--opt=sccp,gvn,dse` on `rec_memo` and `str_build` all report
   `changed_funcs=0` (all counts zero); O3 `escape` reports `lists=0 tuples=0
   changed_funcs=0` on both. Default O2 still has 14 of 32 pipeline slots with
   `changed=0` on both workloads.

## Summary

| Track | Feasible generalization | Minimum prerequisite dependency | Second-round evidence | Recommendation |
|---|---|---|---|---|
| P39 containers/strings | Loop-local container allocation/lifetime and builder fusion; hoist repeated bounds/kind guards | Escape/ownership for growing lists, global-slot and RC-cleanup aware matching, non-negative range proof shared with P40, error-before-mutation and Unicode contracts | `fannkuch` has 3 `pa_list_new` sites (one per loop iteration for `temp`), inline `idx` fast paths plus fallback calls; `str_build` has 2 `pa_list_new` + `pa_list_append`/join/char/RC sites; queue uses `pa_list_self_suffix` | Build shared facts first; generalize allocation/lifetime and global-slot shape handling instead of adding fixed 9-instruction patterns |
| P40 ints/control flow | Propagate non-negative/range facts through SSA `mov`/phi and loop-carried values; branch/select cost model | Sound i64 wrap rules, join intersection, division/negative boundaries, no-throw/no-side-effect speculation, register-pressure cap | Fresh default vs `PYADAMAS_SCALAR_SSA=0` asm counts prove proof loss; `count_even` if-converts to `andq/sete/addq`, `choose` stays branchy; `for_div` still signed | Highest-priority engine fix: compute facts before SSA or add phi-aware propagation; then measure branches |
| P41 strict floats/SIMD | Reuse guarded 2-lane pairing across targets and variable-index windows; close Win64 vector parity; hoist data pointers/bounds | Target and ABI scratch-register guards, alias/disjoint and bounds checks, no reassociation/FMA, scalar tails, non-benchmark kernels | `nbody` packed on both; `mandelbrot`/`count_four` and generic VECT only SysV; `vect_map_reduce_convert` 10 VECT loops SysV vs 0 Win64; `matmul`/`spectral_norm` 0 packed arithmetic | Treat Win64 gating as explicit parity dependency; extend fpwin and pointer/bounds hoisting before adding new kernel templates |
| P42 pipeline | Ablate SCCP/GVN/DSE/escape per item, collect hit/miss and compile-cost evidence | IR verify, pass-order/cache contracts, O2/O3 separate, two-source held-out rule, 3% regression watch | O2 report: 14/32 slots zero-change on both workloads; standalone opt-in passes all zero-change; O3 `escape` zero-change | Use explicit-chain ablation and pass trace; do not default-on any opt-in pass from these numbers |
| P43-P45 modules/feedback/release | Extend LTO/PGO only after module invariants and independent revertibility | Dependency/summary invalidation, cyclic imports and mutable binding rejection, profile schema/source/CFG binding, independent switches, both three-generation fixed points | Contract/code inspection only this round; LTO is SysV single-import pure-int; PGO is SysV entry layout-hint-only and exclusive with LTO; cache validates dependency source digests | Keep deferred until P39-P42 stabilize; preconditions stay fail-closed |

## Track details

### P39 containers and strings

- `queue_sim.simulate` emits one `pa_list_self_suffix` call and no copy-range
  call; `borrow_shrink_queue.py`, `list_suffix_rebuild.py`, and
  `str_join_boundary.py` match their documented expected outputs on Windows
  O2. The rewrite contract in `src/lower/listsuffix.py` is unique-owner,
  non-parameter, non-dynamic, non-negative bounds, and exact-diamond only.
- `fannkuch` (O2, both targets): 3 `pa_list_new`, 2 `pa_list_append`, 12
  `pa_list_get`, 18 `pa_list_set`, 1 `pa_list_copy_range`, 9
  `pa_rc_cleanup`, 12 `pa_rc_dec_slow`, 6 `pa_rc_dec_unknown` call sites.
  The `temp = []` allocation is inside the permutation loop; the hot
  `index.get`/`index.set` accesses have inline guarded fast paths, with the
  calls acting as fallback. Generalisation candidates: pre-size or
  scalar-replace loop-local non-escaping lists; hoist bounds/kind checks when
  length and element kind are invariant. Dependencies: escape/ownership for
  growing lists (current `escape.py` only deletes scalar literals and proven
  objects), no `slot.addr`/alias/unknown calls/EH/generators, exact RC
  cleanup order, and negative/out-of-range error ordering.
- `str_build` (O2, both targets): 2 `pa_list_new`, 3 `pa_list_append`, 36
  `pa_rc_cleanup`, 27 `pa_rc_dec_slow`, 17 `pa_rc_temp`, 3
  `pa_str_char_at`, 5 `pa_str_concat`, 3 `pa_str_concat_i64`, 2
  `pa_str_method` (`join`) call sites, 0 generic VECT labels. The digit loop
  is a top-level global-slot shape (`load.global g12`) with RC cleanup around
  append, so the exact 9-instruction `try_digit_period` predicate does not
  match; local-slot `p39_containers.py` matches `try_ascii_append` only on
  SysV. Generalisation dependencies: handle global/slot RC shapes or hoist
  into local form, prove a single-use builder before fusion, preserve
  ASCII/Unicode and negative-index semantics, and keep RC temporary lifetime
  exact.

### P40 general integers and control flow

- Current fact sources: lowering `vnn` (`lower_nn_of_body`, builder_def),
  backend window bits for `for.` block names with `load.slot` counters, and
  backend bounded dataflow over constants, `pa_ord`, `pa_bytes_at`, constant
  modulo/AND/shift, `add`/`mul` with i64 overflow checks, single-block global
  forwarding, and slot/global propagation. Calls clear global bounds.
- Root cause evidence: after `scalar_ssa`, loop variables are SSA `mov` phis
  in `ssa.edge` blocks; no `load.slot`/`store.slot` remains for the proof to
  see. `mod_loop` and `for_div` still compile the final `// 7` with signed
  correction by default; `PYADAMAS_SCALAR_SSA=0` removes those corrections
  and both give identical runtime values. `for_div` under default O2 has
  `bb1 (for.cond)` and `bb2 (for.body)` but the counter is a `mov` phi, so
  window bits do not seed it either.
- Feasible dependency: either run the range/non-negative analysis on the
  IR before `scalar_ssa`, or teach the backend dataflow to transfer through
  `mov` and phi joins (intersection of predecessor bounds) and loop
  back-edges. Must keep i64 wrap semantics (`add` only with overflow proof,
  `sub`/`neg` unknown), clear facts at calls and unknown writes, and exclude
  values whose bounds come from skipped branches. Share the same facts with
  P39 bounds guards and `gen_div_const` magic selection.
- Branch/select evidence: `ifconv.py` converts only simple accumulator
  diamonds (`acc +/- 1`) with a small pure-op list; the `count_even` probe
  becomes `andq $1; sete %al; addq`, while `choose` remains branchy.
  `int_select`/branch fusion in `nn.py`/`emit_alu.py` is O2/O3 x86_64,
  non-tagged, non-generator, and only handles specific compare/mask shapes.
  A general conditional-move pass must not speculate throwing or
  side-effecting paths, must preserve register pressure, and must be measured
  on both predictable and data-dependent unpredictable branches.

### P41 strict floats and SIMD

- Same-compiler O2 assembly summary:
  - `nbody` uses `o2_fpwin` on both targets (`mulpd=21`, `addpd=6`,
    `subpd=5`, `movupd=23`); `fp_check` guards appear on both (106 Win64 vs
    111 SysV), while `pa_list_get=171`/`pa_list_set=204` stay as slow call
    sites.
  - `matmul` has no packed arithmetic on either target (3 list gets/sets in
    the nested loops); `spectral_norm` has only `movapd` and no packed
    arithmetic; `p41_floats.py` and `p41_pair.py` have zero packed arithmetic.
  - `mandelbrot` and `tests/run/masked_divergence_mandelbrot.py` use
    `count_four`/`vaddpd`/`vmulpd`/`vdivpd` only on SysV; Win64 emits scalar
    code with zero packed arithmetic.
  - `vect_map_reduce_convert.py` triggers 10 generic VECT loops and 68 packed
    arithmetic instructions on SysV, 0 on Win64; `vect_multi_reduction.py`
    triggers 0 VECT labels on both.
- Feasible dependency: Win64 parity requires replacing or guarding the
  SysV-specific register/allocation assumptions (`linear_ra`, reserved frame
  registers, scratch `%r10/%r11` usage) rather than removing the target check
  blindly. For `o2_fpwin` generalisation, extend from constant-offset
  call-free windows to guarded variable-index windows only with element kind
  4, length/bounds, non-negative offsets, disjoint-access alias proof, no GC
  marking transition, scalar tail, and exact IEEE order (no FMA or
  reassociation). Matrix kernels need pointer/stride/bounds hoisting first;
  integer multiply-add has no packed 64-bit multiply on baseline SSE2/AVX2.
  Existing non-benchmark cases such as `vect_map_reduce_convert.py` should be
  the first transfer/target parity workload because their expected values are
  bit-identical to CPython.

### P42 optimizer pipeline decisions

- `src/opt/registry.py` has 28 IR passes plus opt-in `sccp`, `gvn`, `dse`,
  `escape`; `src/opt/pipe.py` defines 32 O2 slots and inserts `escape` after
  `inline` for 33-pass O3. `tailr1` and `inline_tuple_load` remain
  `default-off`; `dedup_block_loads` and `cse#2` remain `loop_opt&4` gaps.
- Evidence (fresh compiler): `rec_memo` and `str_build` O2 reports show 14
  slots with `changed=0` on both workloads (`self_unroll`, `exc_direct`,
  `unroll_const_loops`, `dict_bump`, `cse`, `thread_jump_blocks`, `ilv`,
  `bce`, `scalar_replace`, `parity_fuse`, `rc_unknown_specialize`,
  `list_data_ptr`, `and_chain`, `vbounds`). Standalone opt-in reports are all
  zero on both; O3 `escape` is zero on both. Earlier pass trace on `rec_memo`
  (single sample, not a compile benchmark) put opt at about 20.8 ms and
  backend at 15.1 ms, with `forward_slot_loads`, `scalar_ssa`, and `cse`
  among the larger traced slots.
- Feasible dependency: use the existing `tools/p22_bench.py` equal-chain
  ablation (or legacy `--opt-level` / `--opt-report` / `PYADAMAS_PASS_LIMIT`
  / `PYADAMAS_PASS_TRACE`) to insert each opt-in pass one at a time into the
  full O2/O3 pipeline, require output/IR verification and at least two
  source-distinct workloads, and report compile-time cost separately.
  Do not remove zero-hit default slots from only these two workloads; other
  shapes may rely on them. Keep `scalar_ssa` terminal ordering and
  analysis-cache invalidation intact.

### P43-P45 modules, feedback, and release

- Static contract inspection only this round (no new LTO/PGO native run):
  `docs/design/lto.md` limits `PYADAMAS_LTO=1` to `x86_64-sysv` O2/O3, one
  direct entry import, pure single-block integer modules, immutable init
  bindings, and same-compilation summaries; no multi-module, module-to-module,
  cyclic, container/float/unknown/EH/generator, division/shift, or PGO
  combination. `docs/design/pgo.md` limits PGO to SysV entry O2/O3 layout
  hints with version/source/opt/target/CFG binding and visible rejection;
  final binaries contain no counters. `src/driver/mod.py` keys module cache
  entries by compiler stamp, source path/level/settings, and source hash, and
  validates dependency `I`/`D` rows against current paths and digests.
- Feasible dependencies remain: fix summary invalidation, cyclic imports and
  mutable bindings before extending LTO to multiple modules/small pure
  functions; separate training/held-out/reverse workloads and prove P43 plus
  feedback independently revertible before combining PGO/LTO; recheck module
  ABI, reproducible builds, diagnostics, debug info, packages, resource
  behavior, and both monolithic and production-partition uncached
  three-generation fixed points before release claims. Keep Win64 and other
  non-target paths working.

## Next validation steps

1. Implement the shared non-negative/range fact flow (P40) as a separate
   design/implementation change, then run targeted O0/O2/O3 differential
   checks and a formal pinned 15-round measurement on at least two source
   distinct workloads before calling it a performance win.
2. Add hit/miss counters or debug output to distinguish target-gated VECT,
   `fpwin`, and scalar fallback in existing `vect_*`/`simd_*` regression
   tests; treat the current label counts as a baseline.
3. Prototype P39 container-lifetime/pre-size handling only after the P40
   bounds facts are reusable; include queue, fannkuch, and a non-benchmark
   builder case, and keep negative-index/out-of-bounds and RC-order tests.
4. Extend the P42 ablation harness to record per-slot hit counts and compile
   cost on both SysV and Win64; no default-on switch without the multi-source
   and 3% regression rules.
