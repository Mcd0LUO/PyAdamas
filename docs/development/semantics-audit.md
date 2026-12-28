# Semantics Audit Playbook

A repeatable method for finding silent wrong values, separating them from
deliberate design choices, and avoiding half-fixes.

Related: [compatibility.md](../reference/compatibility.md) (declared
differences), [language.md](../reference/language.md) (type and operator
semantics), [debugging.md](debugging.md) (memory diagnostics).

## 1. Exhaustive differential testing beats handwritten cases

Handwritten cases cover shapes you thought of; silent wrong values hide in
combinations you did not think of.

**Method**: put arguments in variables and loop over the whole small space in
one run, then diff CPython and PyAdamas line by line.

```python
# Slice example: 12 values each for start/stop, 6 for step -> 864 cases in one run
starts = [-100, -8, -7, -3, -1, 0, 1, 3, 6, 7, 8, 100]
stops  = [-100, -8, -7, -3, -1, 0, 1, 3, 6, 7, 8, 100]
steps  = [-3, -2, -1, 1, 2, 3]
for a in starts:
    for b in stops:
        for c in steps:
            print(a, b, c, xs[a:b:c])
```

**Payoff**: in slice-assignment auditing, 99 lines out of 484 combinations
differed from CPython, immediately locating the negative/empty interval shape
when `start > stop`. Ten handwritten cases would likely have covered only `[1:3]`
and missed it.

**Use it for**: slices/subscripts, clamping/negative values/steps, formatting,
comparison chains, index bounds, and other rule-combination semantics. Run the
differential script at all supported optimization levels (`-O0`, `-O2`, and
`-O3` where relevant; `-O1` is rejected) and with relevant runtime switches
(for example `PYADAMAS_GC_DISABLE=1`, `PYADAMAS_GC_INCR_MARK=1`, or
`PYADAMAS_SCALAR_SSA=0`).

## 2. Check the documentation before calling it a bug

When behavior looks like a bug, first search the documentation:
[compatibility.md](../reference/compatibility.md) (deliberate differences and
open items) and [language.md](../reference/language.md) (type and operator
tables).

Examples of candidate bugs that were design choices:

| Behavior | Conclusion | Documentation |
|---|---|---|
| `MAX + 1` wraps to MIN | Deliberate (performance) | compatibility.md "integer overflow" |
| `2 ** -1` gives 0 | Deliberate | compatibility.md "`2 ** -1`" |
| `1 << 63` / `0.0 / 0.0` | Deliberate (shift mod 64 / IEEE divide by zero) | compatibility.md + language.md |

When a deviation is genuinely not documented (for example `MIN // -1` or
`int(float(2**63))` raising `OverflowError`), add it to
compatibility.md so the next audit does not re-investigate it.

## 3. Static design differences are not bugs

PyAdamas is statically typed, so many CPython runtime errors are compile-time
rejections here:

| Code | CPython | PyAdamas | Verdict |
|---|---|---|---|
| `a[1.5]` / `a["x"]` | Runtime `TypeError` | Compile error (`list index must be int`) | Design, do not fix |
| `s[1:2] = "z"` / `t[0] = 5` | Runtime `TypeError` | Compile error | Design, do not fix |
| `s = slice(1, 3)` as a value | Allowed | Compile-time rejection (only inline `xs[slice(...)]`) | Design, do not fix |
| Unannotated variable rebound to another type | Allowed | Compile error (incompatible slot representation) | Design, documented in compatibility.md |

**Rule**: if the difference is a compile-time rejection rather than a runtime
wrong value/exception, assume design first; only **runtime silent wrong values**
are priority bugs.

## 4. Tests may pin undefined behavior

A test's `expect` once pinned `int(NaN)` UB garbage; after fixing
`int(inf)`/`int(nan)`, that test produced an output diff.

**Checklist when fixing previously undefined behavior**:

1. Grep the repository for affected call shapes and check expects/comments for
   old UB results.
2. If found, change the test to a representation that does not depend on UB
   (for example "non-finite -> -1") rather than deleting assertions.
3. Rerun the same case at `-O0/-O2/-O3` and relevant switches; write only stable
   output into `expect`.

## 5. Fix at the semantic layer, not the symptom layer

The first reaction to a slice negative-interval bug was a special case for
`start > stop`; the actual CPython rule is unified: **for an empty slice with
step 1, the insertion point is `start`** — a one-line
`if (st > 0 && lo > hi) hi = lo;` fixed all 99 cases.

**Method**: summarize the difference into one rule against CPython semantics or
documentation, then change the code. Symptom-level special cases turn "99
differences" into "99 new `if`s".

Similar example: `if_convert_accumulators` missing was a pass scheduling order
problem, not a too-narrow predicate — adding a second scheduling call was better
than loosening the predicate.

## 6. Find all sibling sites

The same semantics often has multiple implementations or dispatch points;
fixing one without scanning all is fixing half a bug:

| Semantics | Known sites | Consequence of missing one |
|---|---|---|
| float -> int conversion | codegen `cvttsd2siq` (int target / fixed-width target) + `rt_math.c` floor/ceil/trunc (round already checked) | Fixing only codegen leaves `math.floor(inf)` silently returning MIN |
| unknown kind dispatch | `rt_dict.c` key_kind / `rt_list_compare.c` list_value_eq + chain_elem_eq / `rt_any.c` pa_any_cmp (+ `_t`) / `rt_sort.c` sort kind | Fixing only dict leaves `in`/index/`==`/`sorted` wrong for mixed containers |
| `del` slice / slice assignment | Runtime entry (assign/del) + lowering (del once reused assign's "empty sequence" path) | Extended-step `del a[::2]` throws ValueError |
| Dynamic comparison | `pa_any_cmp` and `pa_any_cmp_t` (with type tags on, `_t` actually runs while IR text prints the non-`_t` name) | Fixing one symbol has no effect |

**Method**: grep the whole repo for the instruction/function/type code
(`cvtt`, `kind ==`, `switch (kind)`, `dup` implementations); when adding a
runtime entry, check all five places: enum / name table / codegen argument shape
/ borrow classification / lowering call sites.

## 7. Standard workflow

1. **List audit items** by language area (containers / arithmetic / conversions
   / unknown types / exceptions); write a minimal differential script for each.
2. **Run all tiers + switches**: `-O0/-O2` (and `-O3` where relevant), plus
   runtime switches such as `PYADAMAS_GC_DISABLE=1`, with a line-by-line diff
   against CPython.
3. **Classify**: match / design choice (check docs) / compile-time rejection
   (design) / **silent wrong value (fix first)** / exception message difference
   (low priority).
4. **Exhaustive follow-up** for rule-heavy semantics (section 1).
5. **Find all sibling sites before implementing** (section 6), prefer
   semantic-layer rules (section 5).
6. **Check whether existing tests pin UB** (section 4).
7. **Add regression** (`tests/run/` with `expect`, consistent across tiers) and
   run the gate (`bash tools/checkall.sh --merge` for changes under `src/` or
   `runtime/`). ASan is not in the default gate; run targeted ASan only when
   touching `runtime/` memory paths or lowering ownership (section 13).
8. **Update docs**: new design choices go into compatibility.md (section 2); new
   methodology lessons go back into this document.

## 8. Lessons from past audits

| Area | True bugs found | Key technique |
|---|---|---|
| unknown type dispatch | 4 (dict keys / list in-eq / any_cmp / sort) | Construct unknown shapes in mixed containers (inference over-precision can hide bugs) |
| arithmetic / conversions | 2 (bool unary type / `int(inf, nan)` silent MIN) | Check docs to exclude design choices; grep all conversion sites |
| slices | 2 (negative-interval assignment silent wrong value / del extended slice) | Exhaustive 864-case differential; 484 assignment cases exposed 99 differing lines |
| strings | 1 (replace count=0 replaced once; str/bytes dual implementations) | Exhaustive `count` in `{0,1,2,-1,-5}`; grep all sibling sites |
| optimization interaction | 1 (-O2 DCE removed throwing `int(float)`) | After semantic changes, audit optimizer pure-instruction assumptions (section 10) |
| EH control flow | 1 (`raise` in finally escaping caller except on early exit) | Compare IR/assembly normal vs early-exit paths; LSDA coverage is code-location based |

## 9. Split probes by method group

Putting unsupported methods and common methods in one probe file makes the whole
file fail to compile (`not supported by the code generator yet` / argument-count
mismatch), so no other method result is obtained. In the string audit, having
any of `rsplit` / `partition` / `swapcase` / `format` / `startswith(tuple)` in
one file prevented the whole probe from running.

**Method**:

1. One file per method group (split group, find/replace group, strip/case group,
   format group, operators, ...).
2. Run the "supported surface" first, then list unsupported items separately
   (a compile-time rejection is itself a result).
3. Record unsupported items in the "unimplemented/design choice" column of the
   audit table; do not mix them into differential output.

## 10. Semantic changes require auditing optimizer assumptions

**When adding "may throw / has side effects" semantics to an instruction, audit
the optimizer's pure-instruction/deletable assumptions.**

Example: float -> int conversion was changed to raise on NaN/±inf/out-of-range,
but `inst_is_pure(IrOp::Convert)` still treated int-target conversion as pure,
so `dce_function` deleted unused-result conversions — `int(float("inf"))` as a
statement silently lost its exception at -O2 (normal at -O0).

**Checklist when changing an instruction's semantics**:

1. Grep assumptions for that `IrOp` in every optimization pass:
   `inst_is_pure` / DCE / CSE / constant folding / LICM / vectorization
   classification / inline criteria.
2. Pay special attention to delete/merge/move optimizations: once purity is
   wrong, observable behavior breaks (exceptions swallowed, side effects lost),
   often only at -O2.
3. Add a **statement-form** regression (result unused); it is the minimal shape
   for DCE-class bugs.
4. Similar history: adding Cmp/bool to vectorization classification required
   updating `has_cmp` to force SSE2; EH semantic changes require auditing
   implicit assumptions such as LSDA coverage being code-location based.

## 11. Pass effectiveness verification

An optimization pass that "was written but never runs" is a hidden failure: a
predicate counting only `body->exit` edges never held for standard loops; a
too-narrow `fuse_dict_bump` predicate was found the same way. The current
compiler exposes this through the optimization report:

- Pass `--opt-report` in the legacy `<src.py> <out.s>` form together with
  `--opt=<pass|chain>` or `--opt-level=2|3` (see [testing.md](testing.md)).
  For a full pipeline the report on stderr is one
  `opt=pipe passes=<n> changed_funcs=<n>` line, one
  `pass=<name> changed=<n> insts=<before>-><after>` line per dispatched pass,
  and any `pipe_gap slots=<n>:` entries; for explicit passes and comma chains
  the `opt=<pass> ... changed_funcs=<n>` lines come from `opt_report` in
  `src/opt/registry.py`.
- `changed` is the number of functions the pass modified; `insts` is the
  pipeline instruction count before and after the pass. The per-pass pipeline
  log is collected only when `--opt-report` is on.
- `PYADAMAS_TRACE_ANALYSES=1` appends analysis dependency/build/hit lines to
  the same report; `PYADAMAS_RECOMPUTE_ANALYSES=1` disables analysis cache
  hits.
- To locate the first pass that changes behavior, use `PYADAMAS_PASS_LIMIT=N`
  (runs only the first N passes of the `-O2`/`-O3` pipeline),
  `PYADAMAS_PASS_TRACE=1` (per-pass timings), and
  [bisect_passes.py](../../tools/bisect_passes.py) for prefix bisection.

Reading the output:

1. After adding a pass, run `--opt-report` on representative inputs to see
   whether it changes functions. A pass in the plan with `changed=0` on every
   input is either unused on those inputs or has a predicate that never fires;
   first check whether a gate or environment switch keeps it from running.
2. `pipe_gap` entries are pipeline slots with no implementation; they are real
   gaps, not no-ops.
3. Report counts do not prove semantic correctness: the report answers "did it
   change", correctness still relies on tests, differential runs, and ASan.

## 12. Environment matrix x ASan

> This section is a targeted investigation technique, not the per-merge gate.

Regular ASan runs only default switches; real memory bugs may hide behind
non-default experimental switches. An example: under `PYADAMAS_GC_INCR_MARK=1`
(incremental marking, off by default), `pa_gc_shutdown` freed heap chains before
decrementing `gc_pend`, reading a freed rc header; default builds and regular
ASan were all green, only the switch matrix x ASan/LSan exposed it.

For each subsystem with environment switches (GC: `PYADAMAS_GC_INCR_MARK` /
`PYADAMAS_GC_CONSERVATIVE` / `PYADAMAS_GC_THREAD`; optimizer:
`PYADAMAS_SCALAR_SSA` / `PYADAMAS_RA_CALLER` / `PYADAMAS_NO_RA`), run stress
scripts over the matrix:

```bash
build/native/pyadamas build --asan -O2 -o /tmp/x.bin /tmp/stress.py
for envs in "PYADAMAS_GC_INCR_MARK=1" "PYADAMAS_GC_CONSERVATIVE=1" "NONE"; do
  if [ "$envs" = "NONE" ]; then E=""; else E="$envs"; fi
  ASAN_OPTIONS=detect_leaks=1:halt_on_error=1 env $E /tmp/x.bin > out.log 2> err.log
  rc=$?; grep -cE "AddressSanitizer|LeakSanitizer|runtime error" err.log
done
```

Reading the output:

1. **Check the return code first**: segfaults/panics can leave stdout empty;
   for mismatches check exit codes and partial output before concluding a
   function is missing.
2. **Shutdown/exit paths are a hot zone**: collectors, flushes, and static table
   releases run at exit; stress scripts must reach natural exit.
3. **LeakSanitizer needs a baseline**: GC programs naturally leave objects until
   process exit; run hello-world first and compare deltas.
4. Prefer "finish in-flight state first, release resources second" (for example
   `gc_incr_finish()` before freeing heap chains).
5. Once the matrix passes, record the switch combination in reports/changelog.

## 13. When to run ASan

**ASan is not a per-merge gate.** The full ASan suite takes over ten minutes
(each test relinks a fully instrumented `rt_asan.o`; instrumented runtime is
2-5x slower).

| Change type | ASan? |
|---|---|
| `runtime/` RC/GC/EH/container/string/file memory paths | **Yes**, relevant cases only |
| lowering ownership/RC insertion/cleanup/exception unwinding | **Yes**, relevant cases only |
| generator/coroutine suspended frames, spills, GC root scanning | **Yes**, relevant cases only |
| type checking / inference | No |
| code generation / vectorization predicates and emission | No (generated assembly is not instrumented; target-side ASan cannot catch codegen OOB) |
| docs / scripts / tests / stdlib `.py` | No |

When needed, build the affected cases with `--asan` and run them directly:

```bash
build/native/pyadamas build --asan -O2 -o /tmp/asan_case case.py
ASAN_OPTIONS=detect_leaks=1:halt_on_error=1 /tmp/asan_case
```

The gate does not include ASan, and there is no full-suite ASan harness; set
`ASAN_OPTIONS=detect_leaks=0` when GC-retained objects at exit are expected.

Notes:

1. **Target-side ASan has blind spots**: `--asan` instruments only `runtime/*.c`;
   generated assembly is not instrumented, so codegen OOB is invisible. Use the
   runtime's `PYADAMAS_CANARY=1` (tail canary checked on free) and
   `PYADAMAS_GUARD=1` (guard page, immediate SIGSEGV on OOB); see
   [debugging.md](debugging.md).
2. **Compiler-side ASan** is a separate axis (periodic, not per merge); the
   current gate does not include it.
3. Timing reference (48 cores, `instructions:u` min of 3): run_tests JOBS=4 46s
   / JOBS=16 33s; difftest JOBS=1 172s / JOBS=16 19s. Parallelism is the biggest
   speedup.

## 14. Unknown representation layer: do not change generic predicates

When changing the unknown representation layer (floats in the unknown domain
must be CPYFLOAT boxes while in `list[float]` they are raw doubles), do **not**
touch the generic predicates in `bad_elem` / `coerce` / `convert_to`: many
existing tests depend on existing tag propagation and list type representation
semantics, and changing the generic path causes mass regressions. Even narrow
entry changes at call sites/assignments need new promote branches (including
nested containers and dict values) and belong to a separate project. First
define the uniform encoding contract for unknown values in containers, then
change code.
