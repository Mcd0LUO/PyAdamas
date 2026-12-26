# Static Boundary Contract and Dynamic Lane

This document describes how PyAdamas separates static code, explicit dynamic
values, and implicit `unknown` across module boundaries, and how the dynamic
call lane and RC/GC concurrency work fit together.

Current status: the dynamic value domain uses the 8-byte canonical singleton
boxes described in
[dynamic-representation.md](../reference/dynamic-representation.md); the
16-byte `PaDynamic` proposal and container-slot/ABI migration have not been
implemented, and NaN-boxing is rejected. Roadmap and acceptance criteria follow
[roadmap.md](roadmap.md).

## Principles

1. **No implicit `unknown` across boundaries.** When type information is
   incomplete there are only two valid outcomes: add types (annotations,
   inference, whole-program) and stay on the static lane, or use explicit `Any`
   on the dynamic lane.
2. **The static lane has no fallback.** Complete signatures, fixed ABI, and
   static vcalls; no guessing ABIs or interpreting floats by side flags.
3. **The dynamic lane is a first-class mechanism**, not a patch: all `Any` call
   sites share one runtime name-resolution plus inline-cache path.
4. **Representation serves semantics.** Dynamic values have one canonical
   representation; static values keep machine words.
5. **Correctness > semantics > performance.** Every step is revertible, has
   regression tests, and passes the gate.

## Layered model

| Layer | Trigger | Implementation | Performance |
|---|---|---|---|
| Static fast path | Complete types (annotations or converged inference) | Existing ABI + vcall / direct call | Fastest |
| Explicit `Any` (dynamic lane) | User writes `Any` | Name table + runtime resolution + inline cache | Close to static at steady state |
| Compile error | Implicit `unknown` without `Any` | Actionable diagnostic (annotate or use `Any`) | - |

## Contract checking

- `PYADAMAS_STRICT_CONTRACT=1` checks module export surfaces: module-level
  functions/globals, class methods and fields. Exported values whose type is
  `unknown` (including `unknown` inside containers/unions or unconverged return
  types) are rejected with a diagnostic asking for annotations or `Any`.
- Entry programs are exempt by default (libraries are checked; migration can
  force entry checking with `PYADAMAS_STRICT_CONTRACT_ENTRY=1`).
- Import binding names are skipped (the defining module owns the contract);
  implicitly inferred `self.x` fields are skipped; unannotated fields whose
  inference converges are checked with the converged type.
- Explicit dynamic annotations (`Any`/`object`/`unknown` anywhere in the
  annotation, such as `dict[object, int]`, `Generator[unknown]`,
  `Value | Any`) are allowed as explicit dynamic values. A bare container
  annotation remains open only as defined by the container boundary rules
  ([container-boundary.md](../reference/container-boundary.md)).
- In strict mode, unannotated parameters are not backfilled from call sites;
  missing information is a contract error instead. Dependency/stdlib scanning
  is available via `PYADAMAS_STRICT_CONTRACT_DEPS=1`.
- Negative and positive tests include `tests/fail/contract_untyped_export.py`,
  `tests/run/contract_typed_ok.py`,
  `tests/fail/contract_backfill_disabled.py`, and
  `tests/run/any_annotation_ok.py`.

## Explicit `Any` semantics

- Syntax: `x: Any` (same checker semantics as `ann_unknown` used by APIs such
  as `argparse`), plus `-> Any` returns.
- Allowed for `Any`: passing arguments, storing in containers, printing,
  comparison, and `isinstance` narrowing.
- Direct member access, subscripting, and arithmetic require narrowing or the
  dynamic lane; unsafe dynamic operations fail with a runtime `TypeError` rather
  than producing wrong values.

## Dynamic lane

### Metadata

- Codegen emits a static `name -> slot` table for each class (in class metadata
  after the vtable; stable class id is `meta[7]`).
- At startup, vtables are registered with a runtime hash table.
- Imported class mirrors carry the same name tables.

### Call protocol

- `pa_dyn_resolve(obj, name)` walks instance -> vtable -> class descriptor ->
  name->slot -> implementation pointer.
- Call sites use an inline cache `{class_id, fn}`: a hit calls directly; a miss
  resolves and fills the cache. Call sites are monomorphic with a 2-way
  polymorphic upgrade (overwriting the second way when full).
- Arguments and returns reuse the uniform calling convention. Per-method dynamic
  entry wrappers unbox float parameters and box float returns so dynamic calls
  with float signatures work; varargs, keyword-only, defaults, and arity
  mismatches raise runtime `TypeError`, missing methods raise `AttributeError`.
- Dynamic field reads and writes on `unknown`/union receivers use the dynamic
  lane with runtime field tables, value increments/decrements, and write
  barriers. Properties and dynamic dict attributes are not yet supported
  dynamically; more than 5 parameters and Win64 wrapper emission are tracked
  separately. See [m3-dynamic-call.md](m3-dynamic-call.md).

## Function types and inference

- `Callable[[P...], R]` and the equivalent `func(P...) -> R` arrow syntax
  resolve to `TyKind::Func`; nested forms such as `list[func(int) -> int]` and
  `tuple[func(...) -> R, int]` work. Module interface tables serialize function
  types, so cross-module function values call through static signatures.
- Lambda parameters are inferred from expected types in four contexts: call
  argument positions, annotated initializers (`x: Callable[...] = lambda ...`),
  return lambdas, and container literals.
- Class fields can hold function values (`cb: Callable[[int], int]`); lambdas
  assigned to fields infer parameters/returns from the field annotation, and
  `self.cb(n)` checks against the function signature and lowers to an indirect
  function-value call.
- Cross-module call sites re-check a synthesized lambda with the expected
  function signature when the lambda was checked at its definition with
  `unknown` parameters and no diagnostics; lambdas with definition-site
  diagnostics are not rechecked.
- Whole-program compilation (single compilation unit, global inference, call-site
  monomorphization) remains a future direction; the release path still compiles
  modules separately.

## RC/GC and concurrency

- Virtual threads pin to M OS threads, per-M run queues exist, and per-M globals
  referenced by codegen are TLS-backed.
- The target structure is a per-M isolated heap (RC chains, GC accounting, pools,
  and indices per M), heap IDs in the RC header for shared objects, per-M GC
  state (`young_buf`/`old_bytes`/`gc_incr_*`/`leaf_page_tab`/`rc_page_tab`/
  `gc_work_buf` in `PaHeap`), and fine-grained locking or atomics only for
  shared-heap/handle operations. See [mn-concurrency.md](mn-concurrency.md) and
  [gc.md](gc.md).
- RC reduction work includes borrow optimization, move semantics for parameters
  and returns, escape analysis for non-escaping locals, and eliding inc/dec for
  compile-time uniquely owned objects. Hybrid GC strategies (RC with
  generational/incremental options) are evaluated only with A/B measurements.

## Testing strategy

- `--quick` runs a subset plus fail/strict/modules suites; `--full` runs the
  complete corpus; `tools/test_audit.sh` finds near-duplicates and uncovered
  areas. Tests may be deleted, merged, or rewritten when semantic coverage is
  preserved.
- New features and fixes add positive cases to `tests/run/` and negative cases
  to `tests/fail`/`tests/strict`; cross-module matrices live in
  `tests/modules/`.

## Risks and rollback

- Default-on contract checking can cause mass errors: migrate in stages
  (opt-in -> stdlib clean -> default) and keep `PYADAMAS_STRICT_CONTRACT=0` as an
  escape hatch.
- Cross-M references require heap IDs, a shared-heap allow-list, and runtime
  detection (`PYADAMAS_VT_STATS=1`).
- Inline-cache code size and thrashing: start monomorphic, fall back to hash
  lookup on polymorphism.
- Large representation changes (such as NaN-boxing) require independent branch
  verification and must not regress static-path performance.
