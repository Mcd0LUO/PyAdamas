# Weak References

> Migration note: historic `runtime/rt_*.c` paths below refer to the pre-migration
> layout; current kernels live in `runtime/selfhost/*.py` and remaining C units in `runtime/`.

PyAdamas implements Python weak references with a runtime side table that does
not change the 32-byte reference-counting header. `weakref.ref(obj)` does not
own its target; once the target is released, the reference returns `None`. This
document describes the side-table design, the Python semantics mapping, the
implementation steps and constraints, the pitfalls that must be covered, the
relationship to threading and GC, and the current limitations.

Related documents: [runtime.md](runtime.md) (object layout, RC header, and ABI),
[gc.md](gc.md) (reference counting and cycle collector),
[mn-concurrency.md](mn-concurrency.md) (M:N concurrency and per-M heaps),
[../guide/stdlib.md](../guide/stdlib.md) (bundled modules and their
limitations).

## Status and scope

- Implemented: `weakref.ref`, `getweakrefcount`, `WeakSet`,
  `WeakValueDictionary`, and `WeakKeyDictionary` in `stdlib/weakref.py`, backed
  by runtime primitives `pa_weakref_new` / `pa_weakref_get` /
  `pa_weakref_count` in `runtime/rt_core.c` and a release hook `pa_weak_hook`.
- The weakref object uses RC kind `PYADAMAS_RC_WEAKREF`; the side table is a
  global doubly linked list of weakref nodes.
- Goal: `import weakref` and `weakref.ref` core semantics work: a target
  released by reference counting or GC makes its references return `None`.
- Not implemented: reference callbacks, `finalize`, `WeakMethod`, proxy types,
  and `getweakrefs`. The runtime has no callback or re-binding primitives for
  those features.
- The module is documented in `stdlib/weakref.py`; see
  [../guide/stdlib.md](../guide/stdlib.md) for the module list and the
  [../reference/compatibility.md](../reference/compatibility.md) note on basic
  weakref support.

## Design: side table without RC header changes

### Why a side table

The hidden `PyAdamasRc` header is already 32 bytes; its 16-bit `pad` field is
used for per-M ownership and shared-object marking (see
[mn-concurrency.md](mn-concurrency.md)). Adding a field would change every
allocation site and every cache line, with risk and cost far exceeding the
benefit. Weak references therefore live outside the RC header in a side table.

### Runtime layout

The original sketch considered an open-addressing table with tombstones, or a
paged bitmap keyed by target address. The implementation uses a global doubly
linked list in `runtime/rt_core.c` instead: a node destructor can unlink itself
in O(1) through `prev`/`next` without storing a bucket back-pointer, and target
invalidation walks the list and clears matching nodes.

```c
/* runtime/rt_core.c */
typedef struct PaWeakRefObj {
    int64_t target;              /* target payload; 0 = cleared */
    struct PaWeakRefObj* next;
    struct PaWeakRefObj* prev;
    int shared;                  /* 1 = shared plain weakref node; 0 = dedicated entry */
} PaWeakRefObj;

static PaWeakRefObj* pa_weakref_head;
```

- A node is itself an RC object: `rc_alloc(sizeof(PaWeakRefObj),
  pa_weakref_dtor, NULL, PYADAMAS_RC_WEAKREF)`. It is not GC-scanned and its
  `target` pointer is unowned.
- `pa_weakref_new(payload, shared)` installs the hook through
  `pa_weakref_enable()`. When `shared != 0` and the payload is non-zero, it
  first scans the side table for an existing shared node with the same live
  target (`pa_weakref_matches` requires `target == payload` and `rc > 0`); on a
  hit it increments the node reference and returns it, so plain
  `weakref.ref(obj)` objects to the same target share one node. Otherwise it
  allocates a new node and links it at the head. Container entries pass
  `shared = 0` so they never share nodes with plain references.
- `pa_weakref_get(refobj)` returns the node's `target` (0 when cleared). It
  calls `gc_write_barrier(target)` because weak edges are not scanned by the
  cycle collector and a resurrected target must be shaded.
- `pa_weakref_count(payload)` returns 0 for payload 0 and otherwise counts
  matching live nodes (`rc > 0`).
- `pa_weakref_enable()` installs `pa_weak_hook = pa_weakref_target_dying` on
  first use; programs that never create a weakref keep the hook NULL.
- The C self-test runs when `PYADAMAS_WEAKREF_SELFTEST=1` (called from
  `pa_rc_stats_init` in `runtime/rt_gc.c`): it verifies that a live target is
  returned, that both shared and dedicated nodes are cleared after the target
  is released, and that releasing the weakref nodes empties the side table.

### Release hook

Instead of reverse-looking up the target in the side table on every release,
the target's release path calls a global hook:

```c
/* fast paths check the NULL hook first */
if (__builtin_expect(pa_weak_hook != NULL, 0)) pa_weak_hook(p);
```

Hook call sites:

- `rc_release_zeroed` in `runtime/rt_rc.c`: after the `__del__` resurrection
  check confirms final death;
- the untracked release path and `rc_leaf_free` in `runtime/rt_core.c`;
- `gc_begin_sweep` in `runtime/rt_gc.c`: for every white (unmarked,
  non-immortal) object before its outgoing edges are released, so a sliced or
  incremental sweep never exposes a dangling reference.

`pa_weakref_target_dying(payload)` walks the list and clears `target` when
`w->target == pv || w == payload`. The second condition handles a weakref node
itself being collected; incremental sweep can resume mutator code before
unlinking, so a dying node must never be reused.

Node destruction is `pa_weakref_dtor`: it unlinks the node from the list in
O(1). Because GC sweep bypasses destructors, `gc_free_body` and
`gc_free_body_fast_exit` in `runtime/rt_gc.c` explicitly call
`pa_weakref_dtor_forward` for `PYADAMAS_RC_WEAKREF` objects. Deferred release
can keep zero-RC nodes alive before their destructor unlinks them, which is why
`pa_weakref_matches` also requires `rc > 0`.

### Programs without weakrefs

`pa_weak_hook` is NULL until the first weakref is created, so a program without
weakrefs pays only one predictable NULL check on release paths. When the hook
is installed, `pa_rc_dec_slow` also disables several zero-cost fast returns
(SSO string and inline-list fast paths require `pa_weak_hook == NULL`). An A/B
measurement of adding the hook branch reported +0.7% with 5 rounds and -1.3%
with 11 rounds; the signs flip and the magnitude is within shared-machine
noise, so the hook branch has no measurable overhead.

## Semantics mapping

| Python | Implementation |
|---|---|
| `weakref.ref(obj)` | `stdlib/weakref.py` class `ref` with `__call__`; `self._t = _weakref_new(obj)` calls `pa_weakref_new(payload, shared=1)`. Plain refs to the same target share one node |
| `r()` | `_weakref_get(self._t)` calls `pa_weakref_get`; returns the target while live, `None` after the node's `target` is cleared (`0` and `None` both return `None`) |
| `r() is None` | `pa_weakref_target_dying` sets the node's `target` to 0 when the target is confirmed dying |
| `del r` / `r` goes out of scope | the node destructor unlinks it from the side table in O(1); GC sweep calls the same unlink explicitly because sweep bypasses destructors |
| `getweakrefcount(obj)` | `_weakref_count` calls `pa_weakref_count`; counts live nodes matching the target (plain refs sharing a node count once; each `_ContainerRef` entry counts separately) |
| `WeakSet` | pure Python list of `_ContainerRef` entries (`shared=0`), lazy `_purge` on access, set algebra and predicates; `__iter__` is a generator |
| `WeakValueDictionary` | pure Python parallel lists `_ks` / `_vs` of `_ContainerRef` entries, linear `_idx` lookup, lazy purge on access, dict API subset |
| `WeakKeyDictionary` | pure Python parallel lists with weak keys (`_ContainerRef`) and strong values, linear scan comparing `is` then `==`, lazy purge on access |
| `weakref.ref(int)` | Not rejected: the runtime does not check weak-referenceability; see current limitations |

`_ContainerRef` subclasses `ref` and passes `shared=False` so a container entry
is a dedicated side-table node; releasing a plain `ref` therefore does not
remove a container entry and `getweakrefcount` reflects both kinds separately.

The Python surface uses a class instance with `__call__` rather than a new
dynamic call mechanism: PyAdamas natively dispatches `__call__` on class
instances during type checking and lowering. `_weakref_new`, `_weakref_get`,
and `_weakref_count` are low-level builtins exposed by type checking and
lowering; `_weakref_new` returns an owned side-table heap value typed
`unknown` (not `int`), pushed with `rc_temp_push_unknown` and marked fresh so
container takes can adopt it, while `_weakref_count` returns `int`.

## Implementation steps and constraints

### Steps (each independently verifiable)

1. Runtime side table, `PYADAMAS_RC_WEAKREF` kind, node destructor, and hook
   call sites; verify with the C self-test (`PYADAMAS_WEAKREF_SELFTEST=1`)
   without exposing a Python API: a live target is visible, and after target
   release the nodes are cleared.
2. Wire `pa_weakref_new` / `pa_weakref_get` / `pa_weakref_count` and install
   `pa_weak_hook` through `pa_weakref_enable()`.
3. Expose the builtins `_weakref_new` / `_weakref_get` / `_weakref_count` in
   type checking and lowering (`src/typecheck/main.py`,
   `src/typecheck/helpers.py`, `src/lower/builtin_reflect.py`,
   `src/shared/runtime_abi.py`); `_weakref_new` takes one or two arguments
   (payload, optional shared flag) and returns `unknown`; `_weakref_count`
   returns `int`.
4. Add `stdlib/weakref.py` (`ref`, `getweakrefcount`, `_ContainerRef`,
   `WeakSet`, `WeakValueDictionary`, `WeakKeyDictionary`).
5. Add tests: `tests/run/weakref_basic.py`, `weakref_del_unknown.py`,
   `weakref_resurrection_count.py`, `weakref_weakset.py`, and
   `weakref_weakvaluedict.py`; `tests/compatibility/stdlib_runtime_completion.py`
   also covers the container classes, including `WeakKeyDictionary`.
6. When the RC release path or a heap object kind changes, run the full ASan
   suite per `AGENTS.md` section 3; the weakref side-table core was verified
   ASan-clean when introduced.

### Constraints

1. **Runtime files are an explicit list, not a glob**: `CMakeLists.txt` has
   `PYADAMAS_RT_PARTS` listing all `runtime/rt_*.c` files, and the Win64 build
   reuses the same variable. Adding `rt_weakref.c` requires adding it to that
   list. The current implementation keeps the side table in `rt_core.c` (where
   the hook already lives), so no new file or CMake change was needed; splitting
   it out later requires updating the list.
2. **RC kind placement is constrained**: `OBJ_*` sub-kinds in
   `runtime/rt_internal.h` are contiguous, and `pa_rc_kind_is_obj_payload` tests
   the `[OBJ_FIRST, OBJ_LAST]` range. A new kind must either stay outside the
   OBJ range (and check the GC scan switch default branch) or be inserted into
   the range while updating `OBJ_LAST`. `PYADAMAS_RC_WEAKREF` was added after
   `OBJ_SEM`, outside the OBJ range, as an acyclic top-level kind; the
   `pa_rc_ops` table in `runtime/rt_core.c` maps it to
   `{pa_weakref_dtor_forward, NULL}`.
3. **Node destructor and sweep**: the node destructor unlinks from the side
   table; the GC sweep path bypasses destructors, so both `gc_free_body` and
   `gc_free_body_fast_exit` must keep the explicit `WEAKREF` unlink call.
4. **Side table location**: keep it in `rt_core.c` while the Python API is
   small; moving to `rt_weakref.c` later must follow constraint 1.
5. **Win64**: the hook is an ordinary C function pointer, so there is no ABI
   issue; the side table is plain C and builds on all platforms.
6. **Verification order**: C self-test, then builtins, then typecheck and
   lowering, then `stdlib/weakref.py`, then behavior tests, then full ASan
   when the RC release path is touched.

## Known pitfalls (must be covered)

- **The reference dies first**: the node destructor must unlink it from the
  side table, otherwise the release hook would write to a freed node (UAF).
  Because GC sweep bypasses destructors, the explicit unlink in `gc_free_body`
  and `gc_free_body_fast_exit` is required.
- **GC sweep during the hook**: target destruction can happen in the GC sweep
  phase; the hook must not allocate. Side-table lookup and invalidation only
  walk already-allocated nodes and never call `malloc`. `gc_begin_sweep`
  invalidates weakrefs for all white objects before releasing the first body,
  so sliced sweeps never expose dangling references.
- **Incremental sweep and deferred release**: incremental sweep may resume
  mutator code before unlinking; never reuse a dying node. The hook clears
  nodes whose `target == payload` or `w == payload`. Deferred release can keep
  zero-RC nodes alive until their destructor runs, so `pa_weakref_matches`
  checks `rc > 0`.
- **Resurrection**: `__del__` can resurrect the target. The hook runs only
  after final death is confirmed, past the `__del__` resurrection check in
  `rc_release_zeroed`. During `__del__`, existing references still see the
  object and references created there are invalidated too if the object is not
  resurrected; `tests/run/weakref_resurrection_count.py` covers both cases.
- **Cycles**: if the target is part of a reference cycle, RC does not reach
  zero and the weakref does not become `None` early (CPython behaves the same;
  this is not a bug). GC cycle collection invalidates weakrefs for garbage
  objects before freeing their bodies; `tests/run/closure_cycle_gc_skips_finalizer.py`
  exercises this interaction.
- **Unknown-domain references**: `ref()` returns a strong reference; even when
  the slot type is `unknown`, deleting it must release that reference
  (`tests/run/weakref_del_unknown.py`). `_weakref_new` returns `unknown` (not
  `int`), registers the value on the temporary stack as unknown, and marks it
  fresh so container ownership works.
- **Container implementation**: `WeakValueDictionary` and `WeakKeyDictionary`
  store entries in parallel lists rather than a dict or a weak map. The type
  checker infers a dict value type from its constructor and would read
  `self._vals[k]()` as a class construction; parallel lists avoid that and use
  linear lookup with lazy purge. `WeakSet`, `WeakValueDictionary`, and
  `WeakKeyDictionary` implement `__iter__` as a generator because `list()`
  materialization depends on the generator form of `__iter__`.
- **Weak-referenceability check is missing**: unlike CPython, the runtime does
  not reject non-weak-referenceable targets. `weakref.ref(42)` succeeds and
  `r()` returns `42`; immortal or static targets never clear. This is a current
  limitation, not a feature.
- **ASan**: changing the RC release path or heap object kinds requires the full
  ASan suite per `AGENTS.md` section 3.

## Relationship to threading and GC

### Threading

Weakrefs and threading are independent features. The original prerequisite for
threading was atomic RC/GC plus per-M heaps (with either a GIL or a per-thread
heap model), a cost far higher than weakrefs, so weakrefs were implemented
first without changing the RC header layout. Today M:N concurrency exists
without a GIL and uses per-M heaps with atomic RC for shared objects (see
[mn-concurrency.md](mn-concurrency.md)). The weakref side table, however, is
still a process-global doubly linked list (`pa_weakref_head`) and a global hook
pointer with no lock or per-M partition. M=1 is the designed mode: weakref
objects are ordinary heap objects, cross-M sharing of mutable heap objects is
outside the isolate contract, and concurrent creation or destruction of
weakrefs from multiple M threads is not synchronized.

### Garbage collection

- Side-table entries are not scanned as strong GC edges: the `target` pointer
  is an unowned weak edge.
- `pa_weakref_get` calls `gc_write_barrier(target)` because a resurrected
  target must be shaded even though weak edges are not scanned.
- `gc_begin_sweep` calls `pa_weak_hook` for every white object before releasing
  outgoing edges; the two-phase sweep therefore invalidates weakrefs before any
  body is freed.
- GC sweep bypasses destructors, so `gc_free_body` and
  `gc_free_body_fast_exit` explicitly unlink `PYADAMAS_RC_WEAKREF` nodes.
- Cycle collection does not run `__del__`, but it invalidates weakrefs of
  garbage cycles before freeing their bodies (see [gc.md](gc.md)).
- The hook active flag (`pa_weak_hook != NULL`) is part of the fast-path
  eligibility checks in `runtime/rt_rc.c`; once any weakref exists, some
  zero-cost release fast paths are disabled.

### Cost model

- Programs without weakrefs: one predictable NULL check on release paths, no
  side-table allocation, no hook walk.
- With weakrefs: shared-node lookup in `pa_weakref_new`, target invalidation in
  `pa_weakref_target_dying`, and `pa_weakref_count` each walk the global list
  in O(n) over live weakref nodes; container lookup in `stdlib/weakref.py` is
  linear over parallel lists with lazy purge on access.

## Current limitations

- Reference callbacks, `finalize`, `WeakMethod`, proxy types, and
  `getweakrefs` are not supported; there are no runtime callback or
  re-binding primitives.
- Non-weak-referenceable targets are not rejected: `weakref.ref(42)()` returns
  `42`, and immortal targets never become `None` (CPython raises `TypeError`).
- The side table is a single global doubly linked list with O(n) scans for
  shared-node lookup, counting, and target invalidation; there is no per-target
  bucket, open-addressing table, or paged bitmap.
- `WeakSet`, `WeakValueDictionary`, and `WeakKeyDictionary` use linear lists
  with lazy purge, not hash tables; `WeakKeyDictionary` compares keys with
  `is` then `==` and keeps values strongly.
- The side table is not thread-safe or partitioned per M; concurrent weakref
  creation/destruction under M>1 is outside the supported contract.
- `_weakref_new` takes an optional `shared` flag used by `stdlib/weakref.py`;
  `_weakref_new` / `_weakref_get` are typed `unknown` in the type checker, so
  callers rely on `unknown` semantics.
- The C self-test is opt-in (`PYADAMAS_WEAKREF_SELFTEST=1`); the regular gate
  does not include ASan, so changes to the RC release path must run the full
  ASan suite separately per `AGENTS.md` section 3.
