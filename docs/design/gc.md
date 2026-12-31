# Garbage Collection

PyAdamas uses reference counting (RC) as its primary ownership mechanism and deterministic destruction, plus a cycle collector for dynamic containers and reference cycles. This document describes the current collector, the concurrent cycle GC design (route B: keep RC and make only cycle collection concurrent, borrowing Go's marking machinery), the phase-1 incremental marking contract and its hybrid write barrier audit, and condensed Go concurrent GC study notes.

Related documents: [runtime.md](runtime.md) (object layout, RC/GC runtime ABI, diagnostics), [vthread.md](vthread.md) (GC across suspended vthread stacks), [mn-concurrency.md](mn-concurrency.md) (per-M heaps and no-GIL concurrency), [dynamic-representation.md](../reference/dynamic-representation.md) (tagged unknown values and RC probes), [container-boundary.md](../reference/container-boundary.md) (dynamic container boundaries).

## 1. Current GC Architecture

> Migration note: pre-migration C file paths below are retained as design history;
> current allocation/container kernels live in `runtime/selfhost/` alongside the
> remaining `runtime/rt_gc.c` and `runtime/rt_rc.c` C units.

GC is implemented in `runtime/rt_gc.c` with shared declarations in `runtime/rt_gc_internal.h`; RC, allocation, and pools live in `runtime/selfhost/` and `runtime/rt_rc.c`. Runtime object layout and the full function table are documented in [runtime.md](runtime.md).

### 1.1 Reference counting and ownership

Every heap object has a hidden 32-byte `PyAdamasRc` header immediately before the payload (`_Static_assert(sizeof(PyAdamasRc) == 32)`). The header holds `next`/`prev` (heap chain), `rc` (u32; `0x80000000` = immortal), `size` (u32), `kind` (u8), `marked` (GC flag bits), `pad` (owner M in per-M mode), and `young_idx`. `pa_rc_inc` / `pa_rc_dec` find the header 32 bytes before the payload; `rc` is at `p - 16`.

- **Destructor and release callbacks are not stored in the header.** Generic kinds look up the static table `pa_rc_ops[64]` in `runtime/rt_core.c` indexed by `kind`; user instances fetch callbacks from class metadata. `dtor` runs when `rc` reaches zero (decrements child objects, frees buffers); `release` runs only during collection (hands back references to objects that remain reachable and does not free). The `dtor`/`release` arguments of `rc_alloc` are kept only for call-site compatibility.
- **Inline fast paths.** Generated code emits dedicated RC inc/dec/mark/cleanup sequences modeled after `pa_rc_inc_fast` / `pa_rc_dec_fast` in `runtime/rt_internal.h`. The inc fast path skips NULL, immortal literals, and `rc <= 0`; the dec fast path skips NULL, routes `pa_gc_phase_fast != 0` to the slow path (during collection only register the edge; release must not re-enter), skips immortal objects, and sends `rc <= 1` to the slow path for actual release. Only slow paths call `pa_rc_inc_slow` / `pa_rc_dec_slow`. The runtime's own C files inline through the same header macros; `runtime/rt_core.c` defines the external symbols.
- **Deterministic destruction.** When `rc` reaches zero, `dtor` runs immediately and cascades through children. `__del__` is called once via the class metadata dunder table before `dtor`; a re-entrancy guard skips `__del__` of another object destroyed from inside `__del__`. GC cycle sweep (`gc_free_body`) does not run user code, so `__del__` in cycles does not execute (a difference from CPython). If an object is resurrected, existing weak references are kept; GC sweep invalidates weak references to garbage objects before freeing the object body.
- **Deep-chain destruction.** A dtor depth gate of 128 plus an explicit reclaim stack with iterative refill (`rc_release_zeroed`, defer point before `rc_unlink`) prevents C stack overflow when dropping nested containers. 1e6-deep and 100k-deep vthread cases work; above 128 levels branched destruction order diverges from CPython's trashcan in the same way (known limitation).
- **Temporary-value stack.** `pa_rc_temp(p)` pushes a new heap value onto the temp stack without incrementing (it takes over the producer's reference; immortal objects are not pushed). `pa_rc_mark()` returns the watermark, and `pa_rc_cleanup(mark)` releases entries down to it. `pa_rc_temp_take(p)` transfers ownership from the temp stack to a slot, field, container, or return value (checks the stack top first, otherwise searches backwards and swaps with the top). `pa_rc_temp_unknown(v)` first checks the RC index to confirm a heap object. Ownership rules: slots, globals, fields, and kind-1 list elements hold references; loads, field gets, and list gets borrow; parameters are retained once at entry and released at exit; return values are retained at return; every new heap value enters the temp stack with `rc = 1`, and statement/loop/function boundaries clean up by mark.
- **Unknown values and the RC index.** `unknown` container elements, unknown fields, and unknown globals hold references with `pa_rc_inc_unknown` and release with `pa_rc_dec_unknown`. The registry (open-addressing index with tombstone reuse and resize/compaction) first confirms that a machine word points to a heap object, so integers and static literals are never wrongly decremented. Container kind 2, `field_heap == 2`, and globals' `maybe_unknown` take this path. Unknown-typed local slots remain borrowed references, not counted in `rc`, and are covered by conservative frame-record and temp-area scanning; expression temporaries are held and released by `pa_rc_temp_unknown`. In exact-RC mode (the compiler proves the whole program has no unknown), `pa_disable_unknown_index` disables the index; `pa_set_index_readonly` enters a read-only mode where the index is not maintained and queries fail, allowing unknown values to take container-bitmap/frame-record paths that do not rely on the index. See [dynamic-representation.md](../reference/dynamic-representation.md) and [container-boundary.md](../reference/container-boundary.md).
- **Untracked and leaf objects.** `rc_alloc_untracked` objects (all-non-heap tuples; in exact-RC mode also leaves such as strings, range, and structs) do not enter the heap chain, index, young generation, or GC accounting and are released only by `dtor` on RC zero. The correctness shortcut is an invariant: untracked objects have no outgoing edges, or only edges to equally untracked leaves, so they cannot be in a reference cycle. `LEAF` (`rc_alloc_leaf`) keeps `rc_index` membership but not heap chain/young generation (for example `dict[str, scalar]` whose edges are all leaves/scalars); when shape changes, `pa_rc_track` re-links it into the chain. `pa_rc_track` (kind-0 to kind-2 upgrade) follows the same snapshot rule as new allocations during marking.

### 1.2 Cycle collector

Reference counting immediately frees non-cyclic garbage, so the collector only handles cycles and references invisible to the type system. **Generational**: objects allocated since the last collection that have not been promoted are in the young generation (`young_buf`, index in `young_idx`); the rest are old generation (`old_bytes` accounting). When `gc_ready == 0` (`PYADAMAS_GC_DISABLE=1` or uninitialized), cycle collection is disabled entirely and only RC runs (cycles leak).

**Triggers** (allocation points in `rc_alloc`):

- minor: `alloc_since_gc >= young_threshold` (initial 2MB, `PYADAMAS_GC_THRESHOLD`); afterwards recomputed by the Go pacer formula `Target = Live + (Live + roots)` (GOGC = 100, `roots` = temp stack words), floor 2MB;
- major: `alloc_since_major >= major_threshold` (initial 4 x 2MB = 8MB, then `old_bytes * 2`, floor 8MB). Two and three consecutive zero-reclaim majors raise the multiplier from 2 to 4 and 8 (cap), reset on any reclaim; the floor remains 8MB;
- `PYADAMAS_GC_THRESHOLD_MB=N` overrides the initial young threshold to N MB and the initial major threshold to 4N MB;
- `PYADAMAS_GC_STRATEGY` selects a strategy name (default `rc+gen`): `off`, `none`, or `rc` disables cycle collection; a value containing `incr` enables incremental marking; a value containing `thread` requests the background marker thread (requires incremental marking). Individual environment variables take precedence;
- `pa_gc_collect()` triggers a major manually (used by gcbench); process exit calls `pa_gc_shutdown()`.

**minor (trial-deletion)**: set = young generation.

1. `gc_phase = TRIAL`: run `release` for every object in the set, subtracting each outgoing edge from the child's `rc`;
2. objects with `rc > 0` after subtraction are referenced from outside the set and are roots -- references from old objects, globals, the temp stack, and heap slots are in the real `rc`, so no write barrier is needed; then mark along outgoing edges. Borrowed references such as unknown local slots are not counted in `rc` and are covered by frame-record addresses + temp-area bitmap + callee-saved registers saved by `setjmp`; exact-RC mode skips stack scanning entirely;
3. `gc_phase = RESTORE`: marked objects run `release` again to add edge counts back and are promoted to the old generation;
4. sweep: garbage objects first run `release`, collecting edges to old objects into `gc_pend`; after this cycle's objects are released, these edges are processed by normal RC.

**major (mark-sweep)**: set = whole heap (`heap_head` chain). IMMORTAL objects are explicitly marked live after snapshot assembly because they may be held only by C statics and in no root. Roots include the global root table, active/saved/unwinding exception values and payloads, the temp stack, frame records, registers, parked workers, and suspended vthreads. Every major hands back garbage's references to live objects and leaves before releasing the first object.

- **Default path**: marks synchronously in one pass (`gc_drain`, measured about 1.5ms), slicing only the body sweep by set size. Sets smaller than `GC_INCR_MIN_SET` (20000) sweep synchronously (slicing small sets is slower and disrupts allocation-path cache locality). Large sets set `gc_incr_state = 2`; actual sweeping advances at subsequent `rc_alloc` calls with `GC_SWEEP_BUDGET = 512` objects per step and `GC_INCR_STRIDE = 16` allocations between steps. While sliced, `gc_phase` is non-zero: `pa_rc_dec` only adjusts counts or registers `gc_pend`, never re-entering release (otherwise re-entrant release during sweep hits pointers in the queue).
- **Two-phase sweep**: `gc_begin_sweep()` sets `gc_phase = SWEEP`, invalidates weak references, and runs `release` for every unmarked white object before `gc_sweep_major()` frees the first body. This ensures sliced sweeps never expose dangling references from garbage to live objects.
- **Address table**: `gc_tab_build()` builds an open-addressed table for the current cycle's set; for minor it is only as large as the young generation. `gc_mark` looks up the table; `gc_mark_direct` is the fast path for statically typed heap pointers that skips the table lookup (checks immortal, `YOUNG`, and `MARK` bits).
- **Exit**: `pa_gc_shutdown()` first finishes any in-flight incremental collection (otherwise `gc_pend` and heap chain order are unsafe), then sweeps under "whole heap is garbage", hands over outgoing edges, decrements `gc_pend`, frees the whole chain, and clears string/list/dict/float-box freelists and buffer pools (otherwise LeakSanitizer reports these pure caches as direct leaks). Untracked objects are not on the chain and must already have been freed by RC.

**GC phases** (`runtime/rt_gc_internal.h`): `GC_PHASE_NONE = 0`, `GC_PHASE_TRIAL = 1`, `GC_PHASE_RESTORE = 2`, `GC_PHASE_SWEEP = 3`, `GC_PHASE_INCR_MARK = 4`. Collection routes `pa_rc_dec` through `gc_phase_dec`: trial/restore only adjust counts of objects in the set; sweep registers out-of-set edges into pending; neither triggers release inside GC. Generator frame slot release goes through `pa_gen_slot_release`, zeroing slots only outside trial/restore (trial/restore must not corrupt generator state).

**GC across vthreads and M>1**: under M=1, GC runs only between vthread slices; suspended stacks are scanned by `pa_vt_gc_scan` through the `vt_all` chain (frame chain precise scan + per-VT temp stack + conservative VT payload scan for callee-saved registers, closure, and parked channel values), and GC statistics root counts do not include suspended stacks (diagnostic undercount only). Under M>1, each M has its own heap (`PaHeap`), each M collects only its own heap, and only the main M may advance GC at quiescent points (`vt_busy == 0` and `vt_all` contains only the root); long-running resident vthreads defer collection and grow memory, and `PYADAMAS_VT_GC_PREEMPT=1` enables experimental cooperative preemption (default off, unstable). See [vthread.md](vthread.md) and [mn-concurrency.md](mn-concurrency.md).

### 1.3 Diagnostics and scan narrowing

**`PYADAMAS_GC_STATS=1`** enables GC diagnostics. `pa_gc_init` reads the environment variable once and caches it as a global; allocation and RC hot paths do no extra reads; when off, GC uses the original single-pass scan path. At completion of each collection, three lines go to stderr, plus a summary at exit:

```
[gcstats] #3 minor 0.412ms set=1200 freed=1190 live_objs=2345 live_bytes=456789
[gcstats]   roots frames=4 slots=7 temp_words=12/40 reg_words=25 mask=on
[gcstats]   cons_kept 3 objs / 240 bytes (temp=2/160 slot=1/80 reg=0/0)
```

- `set` / `freed` / `live_objs` / `live_bytes`: this cycle's set size, objects swept, live objects on the chain after collection, and heap bytes;
- `roots`: registered frames, registered slots, temp area actually scanned words / total words, register scan words (`setjmp`-saved callee-saved registers, scanned as whole machine words), and whether the bitmap is active (`on` / `none` / `off(conservative)`);
- `cons_kept`: objects not reachable from any exact root and marked live only during the conservative scan. In diagnostic mode, synchronous marking first scans exact roots (globals, temp stack, known heap slots) and drains the work stack, then scans temp areas / unknown slots / registers; objects newly marked in the second pass are attributed by the first root found, including genuine borrows, and must not be treated directly as garbage volume. Incremental-marking major does not do two-pass attribution (to avoid draining the mark stack early for diagnostics); its zero value does not mean there are no conservative roots.
- `total_ms` includes initiation and advance time, not application execution between slices; `incremental_ms` is the advance part and must not be added again. `max_ms` is the maximum of per-cycle accumulated work time, not the maximum single pause, and does not include CPU time of the independent background thread.
- Other diagnostic switches: `PYADAMAS_GC_TIMING=1` (read live per `gc_collect`; prints phase timings), `PYADAMAS_GC_BGSTATS=1` (prints background marker spawn/termination counts and times at exit), `PYADAMAS_GC_CONSERVATIVE=1` (ignores scan bitmaps; full conservative temp-area scan), `PYADAMAS_RC_STATS=1` (RC/GC counters), `PYADAMAS_RC_INDEX_SELFTEST` (index self-test).

**Temporary-area scan narrowing**: the `PyAdamasFrame` header is 6 words (`prev`/`n`/`scan_base`/`scan_words`/`scan_mask`/`cfa`); the slot address array starts immediately after the header (word 7 counting from 1). `scan_mask` is the temp-area bitmap: bit i = 1 means word i may hold a pointer; `NULL` means scan the whole area. Generated code computes the bitmap from vreg static types:

- only words proven able to hold pointers get bit 1: `unknown` / untyped, plus `Optional[unknown]`, `BoundMethod`, and non-C-struct pointers (machine pointer representation but statically unclear who owns it); when a vreg slot is reused by multiple vregs, bits are OR'ed per word;
- when no such words exist, `scan_words = 0`: the frame's temp area is skipped entirely (pure int/float/bool frames, frames with only typed heap references);
- int / bool / float / None / Optional[scalar] machine representations cannot be heap pointers, so no bit is set; typed heap references (str/list/dict/class instances and so on) also get no bit -- they are either owned (held by the temp stack, slots, or containers, reachable from exact roots) or borrowed while the holder itself is reachable from roots. This is the existing basis for "pure typed frames are not scanned at all"; narrowing just applies it to frames containing unknown;
- fallback: when narrowing covers less than half, no bitmap is emitted and whole-area scanning is used (per-word testing costs more); if vreg slot numbers do not match the vreg table, fall back to whole-area scanning; generator/coroutine frames do not participate (slots live in the heap frame, not frame records); name slots are still registered by exact address and are unaffected by the bitmap. `PYADAMAS_GC_CONSERVATIVE=1` ignores bitmaps and fully reverts to whole-area conservative scanning, used for regression verification and online rollback.

Narrowing only removes words in the temp area that cannot hold pointers; it never removes registered slots or register scanning. The direction is always more scanning, not less: missing one truly pointer-containing word means premature free (UAF), far worse than keeping one extra piece of garbage. The cost of conservative scanning is that false positives only delay reclamation: an integer in the registration area or registers that happens to equal a heap address is kept as a root; reachable objects are never misjudged as garbage. The false-positive surface has shrunk from "the whole real stack" to "registered unknown slots + temp areas of frames that may hold pointers"; pure typed frames do not participate, and words in temp areas that cannot hold pointers are no longer scanned.

## 2. Concurrent Cycle GC (Route B)

### 2.1 Decision and current baseline

The chosen direction is **route B: keep reference counting and deterministic destruction, and make only the cycle collector concurrent**, borrowing Go's concurrent marking, write barrier, and pacer machinery. Route A (drop RC and switch to pure tracing) would overturn deterministic destruction and the RC-based unknown-value representation; it is not the chosen direction (see appendix A.5).

The runtime already contains most of the Go-style marking machinery:

| Mechanism | State | Location |
|---|---|---|
| Incremental mark state machine | `gc_incr_state` 0 idle / 1 marking / 2 sweeping; `gc_incr_step` advances by budget | `runtime/rt_gc.c` |
| Mark/sweep budgets and stride | `GC_MARK_BUDGET = 64`, `GC_SWEEP_BUDGET = 512`, `GC_INCR_STRIDE = 16` (comments compare to Go `gcDrain`) | `runtime/rt_gc_internal.h` |
| Dijkstra insertion barrier | `gc_write_barrier` shades the new value; `pa_gc_write_barrier` exported; runtime write primitives call `pa_gc_insert_barrier`; IR emission gate `PYADAMAS_GC_BARRIER` is experimental/off and not wired in the native self-hosted tree | `runtime/rt_gc.c`, `runtime/rt_internal.h`, `runtime/rt_list.c`, `runtime/rt_dict.c`, and related files |
| Yuasa deletion barrier | `gc_phase_dec` during `GC_PHASE_INCR_MARK`: `rc > 1` decrements normally; `rc == 1` shades, sets `DEFER`, registers in `gc_pend`, and keeps `rc = 1` until finish | `runtime/rt_core.c` |
| Allocate-black | `gc_alloc_black` is a no-op placeholder; new objects are not in the `gc_set` snapshot, are naturally not swept, and rely on RC | `runtime/rt_gc.c` |
| Marking-phase deferred release | `GC_PHASE_INCR_MARK` registers zero-RC drops in `gc_pend`; `gc_incr_finish` releases them after resetting the phase | `runtime/rt_core.c`, `runtime/rt_gc.c` |
| Go pacer threshold formula | `Target = Live + (Live + roots)`, GOGC = 100, floor 2MB; major zero-reclaim backoff 2 -> 4 -> 8 | `runtime/rt_gc.c` |
| Precise root scanning | `gc_scan_frames` + `gc_scan_registers` + `pa_vt_gc_scan` | `runtime/rt_gc.c`, `runtime/rt_vthread.c` |
| Background marker thread | Opt-in detached pthread with shared work stack (atomic spinlock) and thread-local LIFO (`GC_TL_CAP = 4096`); off by default; disabled on Win64 | `runtime/rt_gc.c` |
| Buffer deferral during marking | `pa_gc_defer_free` (`GC_DEFER_CAP = 4096`) defers `list->data` and dict `entries`/`order` frees while the marker may read them | `runtime/rt_core.c`, `runtime/rt_list.c`, `runtime/rt_dict.c` |

**However, the default major path marks synchronously in one pass** (`gc_drain`, measured about 1.5ms) and slices only the body sweep. The reason is recorded in the runtime comments: an earlier attempt to slice marking hit a hard RC conflict. During marking, an object may be freed by RC while the mark queue still holds a pointer to it; even when zero-RC drops are deferred through `gc_pend`, objects can still reach zero after finish. Measured: `gc_construct_pin_roots` leaked 21KB. The root cause is that RC release timing is not controlled by GC, while Go has no RC. `gc_cycle_collector` hit the same class of bug: RC freed an object immediately during marking, and `gc_scan_object` touched freed memory (ASan heap-use-after-free).

The conclusion is that route B does not start from scratch: it adds the two pieces missing at the earlier blocking point: (1) a deletion barrier that makes RC release compatible with concurrent marking, and (2) lifting marking/sweeping to a background thread. Insertion barrier, pacer, incremental skeleton, and `gc_pend` are already present.

**Measured pause distribution and three layers** (gcbench, default configuration, 53 collections):

```
2.259 ms     <- main GC (synchronous drain)
1.228 ms     <- second largest
0.007 ms     <- remaining 51 collections all <= 7 us
```

Most collections are sub-millisecond, but the largest pause of 2.3ms comes from synchronous marking (`gc_drain()` marks in one pass).

| Mechanism | State | Concurrent? |
|---|---|---|
| Sweep slicing (`GC_SWEEP_BUDGET`) | Implemented, advanced at allocation points | No -- same thread as mutator; sliced, not concurrent |
| Mark slicing (`PYADAMAS_GC_INCR_MARK=1`) | Implemented and accepted | No -- same thread; incremental, not concurrent; measured throughput -32% to -52% |
| Background marker thread (`PYADAMAS_GC_THREAD=1`, phase 2) | Implemented, opt-in, off by default; measured about 24% slower than synchronous mark | Yes -- this is concurrency |

The key distinction: **incremental** splits one long pause into a series of small pauses and still consumes mutator CPU; **concurrent** runs marking on another core so the mutator does not pay that CPU. The default path is incremental at most; the background thread is opt-in.

### 2.2 Core problem: RC independent reclamation vs the tri-color invariant

Tri-color marking requires that the mutator cannot hide a white object from the marker during marking. Go maintains this with a hybrid write barrier. In PyAdamas the mutator is RC: it increments, decrements, and frees objects on its own schedule, not under marker control. Two classes of violation exist:

- **Insertion hiding** (covered by the existing barrier): a black object `a` has already been scanned, then the mutator writes white `b` into `a.next`; `b` is missed. `gc_write_barrier` shades the new value `b` to gray, solving this.
- **Deletion hiding and premature free** (missing barrier; the root cause of the earlier retreat): RC `dec` removes an object's last reference and frees it while the mark queue or snapshot still points to it (UAF), or the object reaches zero after mark finish (missed free; 21KB leak in `gc_construct_pin_roots`). An insertion barrier cannot handle deletion, because RC `dec` is not a pointer-slot write; it is "decrement the count to zero and free".

### 2.3 Go hybrid write barrier

Go's hybrid barrier (`runtime/mbarrier.go` in Go 1.26.10) is a combination of the Yuasa deletion barrier and the Dijkstra insertion barrier:

```
writePointer(slot, ptr):
    shade(*slot)                  // Yuasa deletion barrier: shade the overwritten old value
    if stack is grey:
        shade(ptr)                // Dijkstra insertion barrier: shade the new value when the stack is grey
    *slot = ptr
```

- **Deletion barrier `shade(*slot)`** prevents hiding an object by unlinking the only pointer from the heap; this corresponds directly to RC `dec`/release.
- **Insertion barrier `shade(ptr)`** prevents hiding an object by writing the only stack pointer into an already-black heap object. Once a stack has been scanned black, the insertion half can be omitted; this is the key to eliminating stack rescan in Go's mark termination.
- **Memory order** (`mbarrier.go:68-93`): Go unconditionally shades `ptr` rather than conditioning on the slot's color, avoiding the expensive memory barrier that store/load reordering between the mutator and the marker would require. A background marker must follow the same rule.
- Stack writes for the current frame are exempt; escaping pointer writes need the barrier; global writes need the barrier (or a global rescan at termination); the barrier is pre-publication (barrier before the write).
- **Mark termination** is a short STW: drain per-P barrier buffers and rescan stacks/globals to guarantee convergence.

The design adds the missing Yuasa deletion half: on the RC release path during marking, an object about to reach zero must be shaded and kept alive instead of being freed immediately.

### 2.4 Concrete design

#### 2.4.1 Deletion barrier (shade-on-delete)

The hook already exists: `pa_rc_dec`'s fast path sees `pa_gc_phase_fast != 0` and enters the slow path, which calls `gc_phase_dec`. In the `GC_PHASE_INCR_MARK` branch:

- Before the deletion barrier, a zero-RC object was registered in `gc_pend` and freed after finish.
- **Deletion-barrier contract: during marking, any object reaching zero is first shaded into the mark queue and kept alive until the current mark drain plus termination check completes**, then released together. That is, all frees go through the GC gray-object protocol. An object is not freed before the marker scans it (eliminates UAF); an object that is reachable from the snapshot but unlinked by RC is kept alive by the deletion barrier until scanned (eliminates the missed free in `gc_construct_pin_roots`).
- Combined with the existing insertion barrier, this forms the full hybrid barrier, and the tri-color invariant holds under an RC mutator.
- **This step needs no background thread.** Re-enable sliced marking on M=1 (`gc_incr_state = 1`, `GC_PHASE_INCR_MARK`) with the deletion barrier, validate `gc_cycle_collector` and `gc_construct_pin_roots`, and verify correctness. This is the lowest-risk first milestone and directly answers the earlier blocking point.

The current implementation matches this contract: in `gc_phase_dec` under `GC_PHASE_INCR_MARK` with incremental marking enabled, `rc > 1` decrements; `rc == 1` shades the object with `gc_mark`, sets `PYADAMAS_RC_DEFER`, adds it to `gc_pend`, and leaves `rc` at 1 until `gc_incr_finish`.

#### 2.4.2 Background marking thread

Lift the mark/sweep work of `gc_incr_step` from "allocation-point driven" to a **dedicated background OS thread** while the mutator continues, so marking truly overlaps execution and the ~1.5ms synchronous mark pause is eliminated.

- **M=1 user code is unchanged**: vthreads remain cooperative on one OS thread; only one GC background thread is added, not full M:N.
- The user-code RC fast path **remains non-atomic outside marking** (the zero-atomic benefit is preserved); only the marking-phase barrier interface and marker reads need atomics/barriers.
- The thread-safety mountain is scoped to the GC subsystem: the marker and mutator share only `gc_work`/`gc_pend`/`gc_set`/pools/freelist, not the whole runtime.
- Current implementation: a detached pthread (`gc_bg_spawn` / `gc_bg_marker`) with a shared work stack protected by `gc_wq_flag` (`atomic_flag`) and a thread-local LIFO (`GC_TL_CAP = 4096`); `gc_bg_done` and `gc_bg_stop` are `atomic_int`; the mutator keeps root scanning and mark termination (draining barrier buffers + sweep + `gc_incr_finish`); `gc_incr_step` returns while the background thread is still running, then flushes the barrier buffer and drains residue after it exits; on Win64 the background thread is disabled and incremental marking is used instead. `PYADAMAS_GC_BGSTATS=1` reports spawn and termination counts/times.

#### 2.4.3 Thread-safety boundaries

- **Marker reads use atomic loads** (the mutator writes fields concurrently) or are ordered by the slice protocol; follow Go's unconditional shade to avoid reordering barriers.
- **Write-barrier buffer is thread-safe**: modeled on Go's per-thread `mwbbuf` with flush to a locked global queue; with a single mutator thread this simplifies to a mutator buffer (`GC_WB_CAP = 4096`) consumed/flushed with one lock.
- **`gc_pend` / pools / freelist**: marker sweep frees run concurrently with mutator allocation, so pool put/get needs a lock or per-thread caches. This is the main synchronization point after scoping. During marking, the mutator also returns secondary buffers to pools or frees them (`list->data`, dict `entries`/`order`), so these frees go through `pa_gc_defer_free` (`GC_DEFER_CAP = 4096`) and are flushed at termination; before this fix 5 of 8 runs crashed, after the fix 20/20 runs were stable.
- `gc_phase` / `gc_incr_state` must be atomic (both marker and mutator read them).

#### 2.4.4 Root snapshot and mark termination

- **Mark start short STW**: `gc_scan_frames` / `gc_scan_registers` / `pa_vt_gc_scan` take one consistent root snapshot (roots must be scanned in one pass); the suspended vthread frame chain is frozen at this point.
- **Mark termination short STW**: drain barrier buffers + rescan roots (Go mark termination), confirm `gc_work` is empty, then switch to sweep.
- Between the two short STWs, marking runs concurrently. The pause drops from "the whole mark, ~1.5ms" to "two root scans, sub-millisecond".

#### 2.4.5 Concurrent sweep and mutator assist

- Sweeping is already incremental (`GC_SWEEP_BUDGET = 512`); lift it to the background thread to run continuously (like Go's background sweep goroutine); pool thread safety as in 2.4.3.
- **Mutator assist**: when allocation rate exceeds marker progress, the allocating mutator assists marking (Go `gcAssistAlloc`). The pacer is present; add an assist quota to complete the loop.

#### 2.4.6 C2/B1 tiers and the B2 ruling

- **C2 (recommended starting point)**: start an independent marker OS thread, but limit concurrency strictly to the mark scan segment; release, sweep, and finish all happen at mutator slice boundaries (the existing discipline provides safepoints naturally). This minimizes the correctness argument surface. The design gray switch is `PYADAMAS_GC_CONCURRENT=0/1`; turning it off falls back to C1 (the current synchronous baseline). The current implementation realizes this tier with `PYADAMAS_GC_THREAD=1` gated on `PYADAMAS_GC_INCR_MARK=1`.
- **B1 (natural relaxation of C2)**: allow arbitrary release paths in the marking window to run concurrently; the audit surface is larger. Stabilize C2 first, then grow into B1.
- **Phase 1 (M=1 incremental marking + deletion barrier, no thread)** remains a correctness pre-validation milestone: first prove in a single thread that the deletion barrier fixes `gc_cycle_collector`/`gc_construct_pin_roots`, then enable the C2 thread. The two are sequential, not conflicting.
- **B2 (per-M isolated heaps for the concurrent cycle GC) is ruled out**: PyAdamas channels transfer RC references across vthreads sharing objects (`rt_vthread.c` send/recv take over references); under isolated heaps cross-heap pointers are illegal, leaving either deep copy (semantics change and performance collapse) or a global arena (back to a shared heap). Python's free object-sharing semantics are incompatible with isolated heaps unless the language changes to pass-by-value/immutable across threads. The concurrent cycle GC stays on the shared heap. Separately, the current M>1 concurrency model uses per-M isolated heaps with an isolate contract (scalars and scalar channels only; shared mutable heap objects across M are data races); see [mn-concurrency.md](mn-concurrency.md).

### 2.5 Costs and tensions

- **Write-barrier hot-path overhead**: during marking, every pointer store pays an extra check and possible enqueue, and RC `dec` pays the deletion barrier. This is gated by `gc_phase` (zero overhead outside marking, same as today), but the mutator is slower during marking. Net benefit = pause reduction > barrier overhead; worthwhile for latency-sensitive workloads, not necessarily for pure throughput. It must be quantified with the 26 hot benchmarks.
- **Zero-atomic concession**: marking-phase barrier and marker reads need atomics; the non-marking user RC fast path remains non-atomic. This is not the global atomicization of full M:N.
- **Destruction semantics micro-change**: during marking, `__del__`/`dtor` of an object reaching zero is delayed until after mark termination (deletion-barrier keep-alive). Outside marking, destruction remains deterministic. This is observable; CPython's cycle GC also delays such destruction, and the comparison basis must be confirmed as observable output.
- **Dynamic representation interaction**: the tagged unknown-value representation ([dynamic-representation.md](../reference/dynamic-representation.md)) relies on RC probes and the RC header. The deletion barrier changes release timing, not header layout, so it is expected to be compatible; unknown-domain regression tests must still be run.
- **Barrier correctness is subtle**: the earlier attempt already missed once (`gc_construct_pin_roots`); the combination of deletion barrier and concurrent marking requires a rigorous proof, and ASan + leak gates are mandatory.
- **Benefit ceiling (honest)**: under M=1, GC and mutator overlap saves only mark wall clock, not total CPU. For workloads with a low GC share (most of the 26 hot benchmarks), the benefit is close to zero; for GC-heavy workloads (`gc_cycle_collector` class, large-heap churn, 10k VT), the benefit is substantial. **This is not multicore acceleration.**
- **Project justification and measurement selection**: justification must come from GC-heavy/large-heap scenarios, not the 26 hot benchmarks. Measure `gc_cycle_collector`, `gc_construct_pin_roots`, large-heap churn, and 10k VT; use abbench 15 rounds; target a measurable mark pause reduction with throughput regression within the <2% noise band.
- **Multi-tenant jitter risk**: the marker thread competes with the mutator for cores (host load variance can increase jitter); re-check with abbench before integration (phase 3 gate).
- **Mark window must have a hard upper bound** (pacer closed loop) to limit deterministic-destruction deviation; destruction semantics outside the window are unchanged.

### 2.6 Phased path and gates

| Phase | Content | Gate |
|---|---|---|
| 0 Research | This document + Go GC source study | Review complete |
| 1 Deletion barrier + M=1 incremental mark | Add Yuasa deletion barrier, re-enable sliced marking (no background thread), fix `gc_cycle_collector` / `gc_construct_pin_roots` | `gc_cycle_collector` / `gc_construct_pin_roots` + difftest + ASan `detect_leaks=1` + CPython diff + 26 hot benchmarks (barrier overhead) |
| 2 Background mark thread | Lift marking to a dedicated OS thread + thread-safety boundaries + two short STWs | Same as phase 1 + concurrent stress (churn during marking) + pause measurement (`PYADAMAS_GC_TIMING`) + data race detection (TSan if available) |
| 3 Concurrent sweep + assist | Background sweep + pool thread safety + mutator assist | Same + throughput/tail-latency comparison against the synchronous-mark baseline |

Each phase is an independent branch with an independent CHANGELOG version, 26 hot benchmark asm/perf gates, and rollback (the synchronous-mark baseline is retained as fallback).

### 2.7 Risks and fallback

- If phase 1's deletion barrier still leaks or crashes (an uncovered branch in the RC release path), revert to synchronous marking and re-audit full release-path coverage.
- If phase 2/3 barrier overhead exceeds the pause benefit (hot benchmark regression), keep only phase 1 (M=1 incremental marking already amortizes pauses) and do not enable the background thread.
- Synchronous marking + incremental sweep (the default) is always a safe fallback; route B is an incremental enhancement, not a replacement.

### 2.8 Open questions and constraints

1. **Target**: hide GC pauses (C2/B1 enough) or get multicore parallel acceleration (requires route A / M:N, and the benchmark system must be extended first)?
2. **Is deterministic destruction a hard semantic promise?** If it cannot be degraded, route A is out, and C2/B1 mark windows need a hard cap plus documented deviation.
3. **Is the dynamic-representation investment protected?** If yes, route A is out.
4. **Is the 26 hot benchmark asm gate kept hard (gating exemptions) or renegotiated?**
5. **Is M>1 scheduling in scope for this work?** Starting with C2 can bypass it entirely.
6. **Network concurrency (`libcurl`/netpoll) ordering**: deferred; netpoll `pollDesc` root registration intersects the GC root snapshot protocol and is reserved in the design.

## 3. Concurrent Marking Phase 1 (M=1 Incremental Mark + Hybrid Write Barrier)

This section is the phase-1 design contract: incremental marking on M=1 with no background thread, using the hybrid write barrier. It covers scope and switches, the state machine, the barrier coverage audit, the rc/marked correctness argument, the allocate-black rule, the gating scheme, and known bugs/limits with measured baselines.

### 3.1 Scope and switches

| Switch | Layer | Default | Effect |
|---|---|---|---|
| `PYADAMAS_GC_INCR_MARK=0/1` | runtime (`pa_gc_init` reads once; cached as `gc_incr_mark_on` / `pa_gc_incr_mark_fast`) | 0 | 1 = major uses sliced marking + deletion/insertion barriers; 0 = current synchronous marking; flag-off behavior/asm/leaks are byte-identical |
| `PYADAMAS_GC_BARRIER=0/1` | compile-time gate (design name `gc_barrier`; registered experimental/off; not implemented in the native self-hosted tree) | 0 | 1 = emit `pa_gc_write_barrier` IR for heap pointer writes; 0 = no emission, generated asm is byte-identical (26 hot benchmarks protected by construction) |
| `PYADAMAS_GC_THREAD=0/1` | runtime (phase 2) | 0 | 1 together with `PYADAMAS_GC_INCR_MARK=1` enables the background marker thread; otherwise ignored |
| `PYADAMAS_GC_STRATEGY` | runtime | `rc+gen` | `off`/`none`/`rc` disables GC; a value containing `incr` enables incremental marking; a value containing `thread` requests the background thread (requires incremental marking); individual env vars take precedence |
| `PYADAMAS_GC_BGSTATS=0/1` | runtime | 0 | print background marker spawn/termination statistics at exit |
| `PYADAMAS_GC_TIMING=0/1` | runtime, read per collection | 0 | print phase timings |
| `PYADAMAS_GC_STATS=0/1` | runtime, read once | 0 | GC diagnostics (section 1.3) |
| `PYADAMAS_GC_CONSERVATIVE=0/1` | runtime, read once | 0 | ignore scan bitmaps and scan temp areas conservatively |
| `PYADAMAS_GC_THRESHOLD_MB=N` | runtime, read once | unset | initial young threshold N MB, initial major threshold 4N MB |
| `PYADAMAS_GC_DISABLE=1` | runtime, read once | unset | disable cycle collection entirely (RC only; cycles leak) |
| `PYADAMAS_RC_STATS=1` | runtime | 0 | RC/GC statistics |

Flag-off (both `PYADAMAS_GC_INCR_MARK=0` and `PYADAMAS_GC_BARRIER=0`) is the baseline with zero change. The full protocol is both switches set to 1. **Highest invariant: flag-off zero change.** The new protocol is entirely gated by `gc_incr_mark_on`, and the legacy path is retained as-is (including the flag-off large-set incremental sweep reusing the `GC_PHASE_INCR_MARK` phase).

**Current wiring status**: runtime insertion barriers are emitted inside the shared write primitives (`pa_list_append`/`pa_list_set`, `pa_dict_set`, `pa_chan_send`, slice/deque/exception/dynamic-attribute paths) and gated at runtime by `pa_gc_incr_mark_fast`, so generated code is unchanged. The compile-time IR gate for static instance field writes (`PYADAMAS_GC_BARRIER`) is not implemented in the native self-hosted tree; the runtime entry `pa_gc_write_barrier` is retained. Phase 1 remains an opt-in prototype.

### 3.2 State machine

```
major trigger (rc_alloc threshold)
  -> gc_collect(1): assemble whole-heap snapshot gc_set + gc_tab_build
       -> root scan (one-time atomic: globals/temp/frame chain/registers/parked VT)
            |  (M=1: mutator runs only between slices)
            |- flag-off: gc_drain() marks synchronously -> synchronous/incremental sweep (legacy, unchanged)
            |- flag-on : gc_incr_state = 1, gc_phase = INCR_MARK, return
                 -> every rc_alloc advances gc_incr_step
                    (GC_MARK_BUDGET = 64 objects/step, GC_INCR_STRIDE = 16 allocations per call)
                      |- state = 1: drain gc_work; insertion barrier (gc_incr_state == 1) active
                      |- gc_work empty -> synchronous release pass + gc_free_body sweep + gc_incr_finish
                         (M=1: mutator does not run inside this call, sweep is atomic)
```

**Why sweeping stays synchronous in phase 1** (key phase-1 decision): an earlier attempt used "mark drained -> state = 2 incremental sweep", and measured a leak of 8816B in `gc_construct_pin_roots`. Root cause: with the mutator running between incremental sweep slices, `release`/RC decremented an already-marked live object's `rc` to zero, and finish then treated it as a deferred-release object and freed it, freeing a live object (diagnostics caught `kind=LIST rc=1` freed by finish). Under M=1, making sweep atomic (release + free + finish inside one `gc_incr_step` call, with no mutator interleaving) eliminates this. **Phase 1 only slices the expensive marking segment (~1.5ms `gc_drain`)**; further slicing of sweep interleaved with the mutator needs an ownership protocol for "live object rc reaches zero" and is deferred to the phase 2/3 thread-safety boundary.

The synchronous sweep is two-phase: `gc_begin_sweep()` sets `gc_phase = SWEEP`, invalidates weak references, and runs `release` for all white set members (handing garbage edges to live children/leaves); `gc_sweep_major()` then frees unmarked bodies. `DEFER` objects are marked and therefore skipped. `gc_incr_finish()` runs after the sweep: it flushes deferred buffer frees, stops the background thread if enabled, recomputes `old_bytes` from live set members, clears marked bits (preserving `DEL_CALLED` for resurrected objects), resets `gc_phase = NONE` and `gc_incr_state = 0` **before** decrementing `gc_pend`, and recomputes thresholds with the pacer formula and zero-reclaim backoff.

Phase-2 background branch (opt-in): when `gc_bg_on` is set, `gc_collect(1)` spawns the marker thread at the end of root scanning; `gc_incr_step` returns while `gc_bg_done` is not set, then flushes the barrier buffer, drains residual work synchronously (budget `GC_MARK_BUDGET`), and once `gc_work` is empty enters the same synchronous release + sweep + finish path. `gc_incr_finish` sets `gc_bg_stop`, waits for `gc_bg_done`, and clears the stop flag. On Win64 `gc_bg_spawn` disables `gc_bg_on` and falls back to incremental marking.

### 3.3 Barrier coverage audit

#### 3.3.1 Insertion barrier (Dijkstra, shade new value)

| Heap pointer write path | Emission point | Covered | Exemption proof |
|---|---|---|---|
| list append (kind 0/1/2/3) | `runtime/rt_list.c` `pa_list_append` entry `pa_gc_insert_barrier(v)` | Covered | scalar `v` misses `gc_tab` lookup -> no-op |
| list setitem | `runtime/rt_list.c` `pa_list_set` entry | Covered | same |
| list copy_range (bulk append) | per-element through `pa_list_append`; kind-1 fast path memcpy + inc | Covered* | *see 3.3.3 |
| dict set (insert/overwrite) | `runtime/rt_dict.c` `pa_dict_set` entry shades key + val | Covered | scalar key/value no-op |
| instance static field write | IR `store_field` heap/unknown branch `gc_barrier(v)` | Design contract: covered by compile-time gate; gate not wired in the native self-hosted tree (see 3.1) | scalar fields (`!ir_is_heap && !unknown`) excluded |
| instance dynamic attribute write | `pa_attr_set` -> `pa_dict_set`; `runtime/rt_dyn.c` also calls `pa_gc_write_barrier(value)` | Covered | via dict barrier |
| cell write (closure captured slot = list) | cell is a list, through `pa_list_set` / `pa_list_append` | Covered | - |
| generator frame slot write | frame slot owns a reference via `store_slot` -> RC; heap values are produced through temp/container barriers | Covered* | *see 3.3.3 |
| chan buffer / registered value | `runtime/rt_vthread.c` `pa_chan_send` entry shades `v`; buffer through `pa_list_append` | Covered | scalar no-op |
| global slot write | global roots rescanned every major (`gc_globals`); write through `store_global` -> RC | Covered | root rescan fallback |
| stack / current frame write | not emitted | Exempt | root scan takes a snapshot once (M=1 atomic); stack writes cannot hide an object in the mark window (same theory as Go `mbarrier.go:96` stack exemption) |
| scalar write | not emitted | Exempt | not a heap pointer; `gc_mark` lookup misses |
| new object internal write | not emitted | Exempt | new object is not in the `gc_set` snapshot (allocate-black rule, 3.5); relies on RC |

#### 3.3.2 Deletion barrier (Yuasa, shade-on-delete)

| RC release path | Marking-phase routing | Covered |
|---|---|---|
| `pa_rc_dec` fast path | `pa_gc_phase_fast != 0` -> `pa_rc_dec_slow` -> `gc_phase_dec` `INCR_MARK` | Covered |
| `pa_rc_dec_slow` (reaches zero) | `gc_phase_dec` `INCR_MARK`: `rc > 1` decrements normally; `rc == 1` shades + `DEFER` + `gc_pend` keep-alive | Covered |
| `pa_rc_dec_heap_batch` | checks `pa_gc_phase_fast` -> per-element `pa_rc_dec` | Covered |
| `pa_rc_dec_unknown` | -> `pa_rc_dec` | Covered |
| `pa_gc_unref_child` (release callback) | -> `gc_phase_dec` | Covered |
| temp cleanup (`pa_rc_cleanup`) | -> `pa_rc_dec` | Covered |
| EH unwinding (`runtime/rt_eh.c`) | -> `pa_rc_cleanup` / `pa_rc_dec` | Covered |
| generator frame slot release (`pa_gen_slot_release`) | -> `pa_rc_dec` / `pa_rc_dec_unknown` | Covered |
| VT death cascade (`runtime/rt_vthread.c`) | -> `pa_rc_dec` | Covered |
| leaf str/float (`LEAF`) | `INCR_MARK` branch precedes the `LEAF` branch -> deferred release (`rc_leaf_free` at finish) | Covered |
| untracked small tuple | `INCR_MARK` branch precedes the `UNTRACKED` branch -> deferred | Covered |
| pool fast path (`list_inline_pool_put` and similar) | reachable only when `phase == NONE`; during marking `phase != 0` is intercepted by `gc_phase_dec` | Covered |
| GC sweep `gc_free_body` | flag-on synchronous sweep runs release first (decrements live children/leaves) then frees; `DEFER` objects are already marked and not swept | Covered |

**Conclusion**: all paths that reduce an object's `rc` to zero during marking converge on the `GC_PHASE_INCR_MARK` branch of `gc_phase_dec` (the deletion barrier), with no bypass. All heap pointer write paths have an insertion barrier or an exemption proof. Coverage is 100% under this design contract. For current wiring status see 3.1: container/chan/exception/dynamic-attribute primitives are wired at runtime, while the compile-time static-field gate is not implemented in the native self-hosted tree.

#### 3.3.3 Notes on bulk and frame-slot fast paths

- `pa_list_copy_range` kind-1 fast path (memcpy + batch `pa_rc_inc`): source elements are already heap pointers held by the source list (the source is in the snapshot and will be scanned and marked); when the target list is new or grown, its elements propagate through the source list's marking. If during marking the target is black, a source element is white, and the source is about to lose the reference, the deletion barrier shades the source element as fallback. Measured: tests `gc_incremental_cycle_churn.py` through `gc_incremental_vthread_suspend.py` plus full ASan leak checks are clean. Before phase 2 threading, add an explicit per-element shade on this fast path to tighten the proof.
- Generator frame slots: the suspended frame chain is a root (`pa_vt_gc_scan` / `gc_scan_frames` rescans it every major), and frame-slot heap values are marked by root scanning; a new heap value written into a frame slot is covered by the producer's temp/container barrier. `gc_incremental_gen_slots.py` (generator frame slot write) and `gc_incremental_vthread_suspend.py` (10k VT suspended) verified ASan leak zero.

### 3.4 rc/marked correctness argument

Template: Go `mbarrier.go:68-93`; Go uses unconditional shade (not dependent on slot color) instead of store/load memory barriers. **Under M=1 there is no concurrency**: mutator and marker do not run at the same moment (the marker runs only inside `gc_incr_step` during an `rc_alloc` slice; the mutator runs between slices). Therefore there is no `rc` field "mutator write / marker read" data race; the difficulty is **logical ordering**: the marker advances between two mutator steps, and the object graph and reference counts change within the marking window. The tri-color invariant is maintained by the hybrid barrier **at every mutator step boundary**.

**Tri-color definitions**: white = not in `gc_set` or not marked; gray = marked and pending scan (in `gc_work`); black = scanned (`MARK` bit set and dequeued).

**Invariant (strong)**: during marking, any object reachable from roots or gray objects is not misreclaimed.

- **Insertion barrier (Dijkstra)**: the mutator writes white object `b` into a slot of black object `a` -> `shade(b)` marks it gray and enqueues it. This prevents hiding `b` by moving the only pointer from a stack or gray object into a black object. The new value is shaded unconditionally, not dependent on `a`'s color (avoiding timing coupling between the color test and the marker changing colors; same as Go's memory-order argument).
- **Deletion barrier (Yuasa)**: the mutator's RC removes the last reference to object `x` (`rc` reaches zero) -> `shade(x)` marks it gray and keeps it alive, sets `DEFER`, and registers it in `gc_pend`, with `rc` kept at 1 until finish. This prevents hiding `x` by unlinking the only pointer, and also prevents UAF (the mark queue/snapshot still pointing to `x` does not free it).
  - **A zero-rc object has no cycle**: a cycle keeps `rc >= 1`, so `rc == 0` means no cycle and no other reference. If the shaded subtree shares objects with live objects, the marker keeps them alive by scanning; at finish, `dtor` decrements shared children normally, so live objects are not misreclaimed.
  - **`DEFER` deduplication**: the same object enters `gc_pend` only once (`DEFER` bit), and is released once at finish, preventing double free.
  - **Keep-alive timing (the `gc_construct_pin_roots` crux)**: `x` stays alive until after "`gc_work` drained + synchronous sweep + `gc_incr_finish`". Finish **resets `gc_phase = NONE` before processing `gc_pend`** (historical infinite-loop lesson: in the reverse order, `pa_rc_dec` sees `phase != 0` and enqueues the object back into `gc_pend`, so it is never released). At finish a `DEFER` object has `rc = 1`, so `pa_rc_dec` takes `1 -> 0` and runs the `dtor` cascade normally.
- **New object rule (allocate-black, 3.5)**: a newly allocated object during marking is not in the `gc_set` snapshot -> sweep cannot see it -> it is naturally not reclaimed in this cycle and relies on RC. **Do not set the `MARK` bit** (setting it makes the finish promotion loop / sweep treat it as a set member -> the second historical cause of the 21KB leak in `gc_construct_pin_roots`). Old objects referenced by the new object are protected by the insertion barrier.

**`gc_pend` finish timing**:

```
gc_work empty -> gc_phase = SWEEP -> release pass (garbage hands edges to live objects; mark_sweep decrements live children/leaves)
  -> gc_free_body sweep of unmarked garbage (DEFER objects are marked, skipped)
  -> gc_incr_finish:
      (1) traverse gc_set, clear marked = 0 (including DEFER bit) + recompute old_bytes
      (2) FIRST gc_phase = NONE, gc_incr_state = 0
      (3) THEN traverse gc_pend and call pa_rc_dec (phase = 0 -> normal dec + dtor cascade)
```

`DEFER` objects (zeroed during marking and kept alive) are released in step (3); they are already marked, so the sweep step does not touch them -> no double free. New objects that are `DEFER` (not in the set) are likewise released in step (3). Objects in `gc_pend` form an acyclic forest (parents keep children alive), so the cascade is safe.

### 3.5 Allocate-black rule

`gc_alloc_black` remains a no-op placeholder (`runtime/rt_gc.c`). A new object:

- is not in the `gc_set` snapshot (taken at mark start), so the sweep iterating `gc_set` does not see it and it is not reclaimed by this GC cycle;
- **does not receive the `MARK` bit**: `MARK` means "marked live within this cycle's set"; the new object is not in the set, and setting `MARK` makes the finish promotion loop / incremental sweep treat it as a set member -> missed collection (the second historical cause of the 21KB leak in `gc_construct_pin_roots`);
- relies on RC for normal release; if its `rc` reaches zero during marking, it goes through the deletion barrier (`DEFER` + `gc_pend`) and is released at finish;
- protects old objects it references through the insertion barrier (3.3.1);
- follows the same rule when `pa_rc_track` upgrades kind 0 to kind 2 and links it into the chain: the newly linked object is not in this cycle's snapshot and is not swept.

### 3.6 Gating scheme

The **26 hot benchmark set** is: `bench/compare/*.py` (9, excluding `run_compare`) + `bench/realistic/*.py` (6) + `bench/daily/b*.py` (5) + `bench/daily/d*.py` (6) = 26.

**Two-level gating**:

1. **Compile-time `PYADAMAS_GC_BARRIER` (default 0)**: the compile-time `gc_barrier` gate emits `pa_gc_write_barrier` IR only when set to 1. **Default 0 means no module emits barrier IR and generated asm is byte-identical to baseline.** 26 benchmarks compiled with default settings against the baseline measured **26/26 IDENTICAL** by `cmp`. This is guaranteed by construction, not by an empirical judgment about whether the 26 contain unknown values (evidence: 12/26 contain the `pa_rc_dec_unknown` cold path and 8/26 contain kind-2 bitmap writes, so "no unknown" cannot be used as a module criterion; the compile-time master switch defaulting to off is the hard guarantee).
2. **Runtime `PYADAMAS_GC_INCR_MARK` (default 0)**: the runtime write-primitive barrier `pa_gc_insert_barrier` is gated by `pa_gc_incr_mark_fast` (flag-off is one predictable branch that skips the call); `pa_gc_write_barrier` is additionally gated internally by `gc_incr_state == 1` (effective only during marking). Flag-off runtime behavior has zero change.

**Why runtime barriers live in write primitives rather than pure codegen**: container, channel, and dynamic-attribute writes all converge on a few primitives (`pa_list_append`/`pa_list_set`, `pa_dict_set`, `pa_chan_send`); emitting there guarantees full-path coverage (including codegen inline fast paths that fall back to runtime) and leaves generated asm untouched (a stronger 26 guarantee: generated code stays identical). Static instance field writes are inline `movq` instructions that do not call the runtime and are designed to be covered by the IR `store_field` `gc_barrier` compile-time gate (not wired in the native self-hosted tree; see 3.1). **Correctness takes priority over the optimistic claim that "statically typed modules need no barrier"**: purely statically typed cyclic code can theoretically still need an insertion barrier (a white object moved from a gray object into a black object), so when the compile switch is on, emit for all heap writes (safe); the 26 are protected by the default-off switch.

### 3.7 Known bugs, limits, and measured baselines

**Historical baseline bug (flag-off large-set incremental sweep missing release)**: in the original phase-1 report, the flag-off large-set incremental sweep (`gc_incr_step` state 2) called only `gc_free_body` and not `release`; `gc_free_body` only frees a container's own buffers and does not decrement child references. A garbage container pointing to a live leaf (str) missed the edge decrement, leaving the leaf `rc` dangling and permanently leaked. Evidence: a constructed old-generation cycle-garbage-referencing-new-string case leaked **7198160B / 59998 allocs** under flag-off large-set incremental sweep with ASan `detect_leaks=1`; flag-on (synchronous sweep with release pass) was all zero. `gc_cycle_collector` and `gc_construct_pin_roots` do not trigger this path under flag-off (`gc_cycle_collector`'s cycle references immortal literals; `gc_construct_pin_roots`'s garbage is acyclic and freed by RC `dtor`), so the full suite stayed clean under flag-off. It was recorded as an independent baseline bug retained unchanged under the flag-off zero-change principle. The current runtime uses a two-phase sweep: `gc_begin_sweep` runs `release` and weakref invalidation over all white set members before `gc_sweep_major` frees bodies, for both synchronous and sliced sweeps, so this leak path is closed in the current runtime; keep the probe as a regression check.

**Measured throughput cost of incremental marking**: enabling `PYADAMAS_GC_INCR_MARK=1` caused a clear throughput regression of **-32% to -52%** in the broader measurement (recorded in [runtime.md](runtime.md)); the phase-1 abbench gate on selected GC-heavy cases was noise-level (see the gate table below) except for an extreme synthetic case at about +3.6% barrier cost. Incremental marking therefore remains opt-in and off by default.

**Phase-1 measured gate results**:

| Gate | Result |
|---|---|
| `gc_cycle_collector` / `gc_construct_pin_roots` flag-on, normal + ASan `detect_leaks=1` | Pass (the blocking point fixed) |
| Full suite normal flag-off / flag-on | EXIT=0 / EXIT=0 (283 ok, 0 failures) |
| Full suite ASan flag-off / flag-on | EXIT=0 / EXIT=0 |
| difftest (-O0/-O2 self-diff) | 270 cases, 0 mismatches |
| ASan `detect_leaks=1` pins (13/174/88/192/66/119 + 278-282) | 11/11 all zero |
| 26 hot benchmarks asm byte `cmp` (default compile vs baseline) | 26/26 IDENTICAL |
| CPython diff `run_diff.py --seeds 20` | flag-on 5600/0 + flag-off 5600/0, EXIT=0 |
| abbench flag-on vs off (GC-heavy) | bench_rc_gen -0.1% / gc_cycle_collector +0.6% / queue_sim -0.4% (noise); extreme synthetic 278 about +3.6% (documented barrier cost) |
| Mark pause reduction measurable | `gc_construct_pin_roots` synchronous `gc_drain` mark pause 1.89 / 8.47 / 32.09ms -> flag-on root scan 0.00ms + 64-object slicing (32ms synchronous mark pause eliminated) |
| check_size no new over-limit | Pass (5 over-limit files pre-existing at that measurement) |
| New tests `gc_incremental_cycle_churn.py` .. `gc_incremental_vthread_suspend.py` (CPython diff + -O0/-O2 + ASan) | Pass |

**Delayed destruction during marking**: `__del__`/`dtor` of objects reaching zero during marking is delayed to after finish (deletion-barrier keep-alive), which is an observable semantic micro-change. CPython's cycle GC has the same kind of delay; phase-1 tests do not pin destruction order, and the comparison basis is observable output.

**Sweep/mutator interleaving**: incremental slicing of sweep (including the ownership protocol for "live object rc reaches zero") is deferred to phase 2/3; phase 1 keeps sweep atomic.

**`pa_list_copy_range` kind-1 fast path**: add explicit per-element shade before phase-2 threading to tighten the proof (3.3.3).

**Background marker thread status and measurements** (phase 2, opt-in, off by default): the thread is runnable, correct, and stable (20/20 collections without crash), but measured about 24% slower than synchronous marking.

gcbench measurements:

| Mode | Wall-clock median | Instructions | Cycles | Cache misses | IPC |
|---|---|---|---|---|---|
| Synchronous mark (default) | 0.170s | 937.8M | 371.9M | 433K | 2.47 |
| Incremental mark (no thread) | 0.190s | 991.0M | 431.5M | 833K | 2.32 |
| Incremental + background thread | 0.210s | 1074.4M | 524.4M | 1.92M | 2.17 |

Attribution findings (four hypotheses tested, three overturned by data, one caught by regression tests):

1. Thread creation too expensive -> counter added: 20 spawns totaled 0.76ms, termination 0.00ms; overturned.
2. Work-stack atomics (about 600k atomic RMWs) -> thread-private LIFO stack: wall clock improvement 0; overturned.
3. About 1.1M extra cache misses suspected as false sharing -> symbol attribution: misses spread across libc `free` (24%), `gc_mark` (18%), finish (16%), marker (10%), scan (7%), not a single hotspot; overturned.
4. Optimizing `gc_mark` hash lookup with a `pad:u16` index -> implemented and suite run: 19 tests failed, 3 segfaults. Conservative scanning can receive an arbitrary machine word; reading the header immediately dereferences a wild pointer; caught.

**Conclusion**: `gc_mark`'s table lookup and conservative scanning are the price of unknown-domain type imprecision, not removable waste. Go has an exact type for every slot and never probes a suspected pointer; PyAdamas uses conservative scanning, so any value that might be a pointer must take a path that does not dereference. This is a design difference, not a tuning issue. Reducing this cost requires either improving unknown-domain type precision (compiler-side work, fewer conservative scans) or accepting the inherent throughput cost of concurrent marking (Go pays it too, trading through the pacer for pause benefit).

Restart order if concurrent marking is resumed: (1) first measure conservative scan count / total marked objects (the quantification prerequisite); (2) improve the pacer to control marking progress rate, not just trigger timing; (3) make the thread persistent with a condition variable (measured worth only 0.76ms, but structurally cleaner). Do not retry: moving the mark bit out of the object header (cache misses are not concentrated there), or adding a header fast path to the conservative path (it crashes).

## Appendix: Go Concurrent GC Study Notes

These notes condense the Go 1.26.10 runtime source study that fed the route B/C designs. Go references use `runtime/<file>:<line>` from Go 1.26.10; PyAdamas references are current repository paths.

### A.1 Sources studied

Go 1.26.10 runtime source: `mgc.go`, `mbarrier.go`, `mgcpacer.go`, `mgcmark.go`, `mgcwork.go`, `mwbbuf.go`, `malloc.go`, `mcache.go`, `mcentral.go`, `mheap.go`, `mfixalloc.go`, `mgcstack.go`, `proc.go`, `preempt.go`, `netpoll.go`, `netpoll_epoll.go`, and `internal/runtime/gc/sizeclasses.go`.

### A.2 Go GC architecture

#### A.2.1 Overall properties and cycle

Go GC is **concurrent, precise (type accurate), non-generational, non-moving** tri-color mark-sweep with write barriers and multiple GC threads; allocation uses per-P size-segregated regions, lock-free in the common case (`mgc.go:5-10`). Its intellectual origin is Dijkstra's on-the-fly algorithm (`mgc.go:16-22`). Non-generational is a deliberate choice: Go's escape analysis and stack allocation keep many short-lived objects off the heap, so heap generational benefit does not justify the write-barrier/remembered-set complexity. This judgment does not fully apply to PyAdamas, where list/str churn is on the heap and the existing generational trial-deletion has measured benefit.

The GC cycle has two short STWs and concurrent marking/sweeping (`mgc.go:24-82`):

1. **Sweep termination (first half of STW #1)**: stop-the-world brings all Ps to GC safepoints; finish sweeping leftover unswept spans from the previous cycle (normally proportional sweep already finished; forced GC only).
2. **Mark setup (still in STW #1)**: set `gcphase = _GCmark`, enable write barriers on all Ps simultaneously (STW guarantees the barrier is active before any object is scanned), enable mutator assist, enqueue root mark jobs (`mgc.go:33-37`).
3. **Concurrent mark (after startTheWorld)**: mark workers (scheduler-run Gs) and allocation-path assists drain gray object queues; the write barrier shades both old and new values on every pointer write; newly allocated objects are immediately marked black (allocate-black, `mgc.go:39-44`). Root jobs include scanning every G stack (suspend the G, shade stack pointers, resume), globals, and runtime off-heap structures holding heap pointers (`mgc.go:46-50`).
4. **Mark termination (STW #2)**: distributed termination detection (`gcMarkDone`) confirms no root jobs and no gray objects remain, then STW again, set `gcphase = _GCmarktermination`, stop workers/assists, flush mcaches, and do other housekeeping (`mgc.go:61-68`).
5. **Concurrent/lazy sweep**: set `gcphase = _GCoff`, disable write barriers, startTheWorld; new allocations are white and sweep their span on demand (lazy), while the background `bgsweep` goroutine also sweeps continuously (`mgc.go:70-79, 84-110`). The next GC restarts when allocation reaches the pacer target.

Key implementation points: `gcStart` (`mgc.go:733`) performs STW #1 via `stopTheWorldWithSema(stwGCSweepTerm)` (`:835`) -> `finishsweep_m` (`:870`) -> `clearpools` (`:875`) -> `gcController.startCycle` (`:881`) -> `setGCPhase(_GCmark)` (`:916`) -> `gcBgMarkPrepare`/`gcPrepareMarkRoots` (`:918-919`) -> `gcMarkTinyAllocs` (`:926`, tiny blocks marked black as a whole) -> `gcBlackenEnabled = 1` (`:933`, assist enabled) -> `startTheWorldWithSema` (`:948`). STW #2 is in `gcMarkTermination` (`mgc.go:1344`): `setGCPhase(_GCmarktermination)` (`:1346`) -> final `gcMark` drain (`:1366`, implementation `:1956`) -> `setGCPhase(_GCoff)` (`:1387`, write barrier disabled here) -> `gcSweep` (`:1388`, implementation `:2049`: `sweepgen += 2`, wake `bgsweep`) -> `gcControllerCommit` fixes the next trigger/goal (`:1412`) -> `startTheWorldWithSema` (`:1515`).

**Key invariant**: write barriers are enabled only during `_GCmark`/`_GCmarktermination`; a white-to-black pointer write must be intercepted (no-white-to-black invariant, `mgc.go:928-932`). Both STWs do only O(roots/housekeeping) work; the heavy work (heap scan, stack scan, sweep) is in concurrent phases.

#### A.2.2 Hybrid write barrier

Authoritative comment in `mbarrier.go:24-64`:

```
writePointer(slot, ptr):
    shade(*slot)                  // Yuasa deletion barrier: shade the overwritten old value
    if current stack is grey:
        shade(ptr)                // Dijkstra insertion barrier: shade the new value when the stack is grey
    *slot = ptr
```

- The deletion part prevents hiding a unique heap pointer by moving it onto a stack; the insertion part prevents hiding a unique stack pointer by writing it into an already-black heap object. Once a stack has been scanned black, the insertion part can be omitted -- the key to Go 1.8 eliminating stack rescan in mark termination (proof referenced by `mbarrier.go:63-64`).
- **No conditioning on the color of the slot's object**: mutator writes to a slot and GC writes to a mark bit can be reordered (store-load reordering, even on x86); conditioning would need an expensive memory barrier. Go chooses unconditional shade, trading "always shade ptr" for removing the membar (`mbarrier.go:68-93`).
- **Stack writes are exempt** (the compiler does not insert barriers for writes to the current frame, `mbarrier.go:96-101`); **global writes need barriers** (avoiding a global rescan at termination, `mbarrier.go:104-111`); the barrier is **pre-publication** (barrier before the write, `mbarrier.go:114-118`).
- Two implementation layers:
  - single-pointer write: compiler emits `gcWriteBarrier` asm fast path (`asm_amd64.s:1885-1906`, 1..8 register variants); it checks `writeBarrier.enabled`, and if on pushes old/new into the per-P `wbBuf` (512 slots, `mwbbuf.go:42-75`); when full, `wbBufFlush` (`:166/:195`) shades the batch into mark work. Buffering amortizes "one atomic/queue operation per write" to one flush per 512 writes.
  - bulk writes (`typedmemmove`/`typedslicecopy`/`typedmemclr`, `mbarrier.go:150/:276/:361`): `bulkBarrierPreWrite` (`mbitmap.go:388`) walks type pointer bitmaps and pushes old/new slots into `wbBuf`; global dst uses data/bss bitmaps (`:397-410`), stack dst is skipped (`:412-419`).
- `shade` (`mgcmark.go:1632`) -> `findObject` -> `greyobject` (`:1648`): set mark bit; noscan objects count as black immediately (`:1687-1690`), otherwise push onto the per-P `gcw` queue (`:1698`).

**Relevance to PyAdamas**: the existing `gc_write_barrier` originally had only the Dijkstra insertion half and no Yuasa deletion half; the deletion half is now implemented in `gc_phase_dec`. Under single-thread incremental marking, the "old value becomes unreachable after overwrite" scenario is caught by RC and by the deletion barrier; for true concurrency, the deletion half and stack-black condition must be argued explicitly (sections 2 and 3).

#### A.2.3 Pacer, mark workers, and distributed termination

`gcControllerState` (`mgcpacer.go:92`) is the entire pacer state; its field comments serve as design documentation:

- **Heap goal**: GOGC (default 100) -> `gcPercentHeapGoal = live + live*GOGC/100`; `GOMEMLIMIT` soft cap takes the smaller value (`heapGoalInternal :1002-1045`); `heapMinimum = 4MB * GOGC/100` prevents high-frequency GC on small heaps (`:106-118`); sweep distance floor and trigger+64KB minimum runway corrections. PyAdamas already copies the main formula; what is missing is assist exchange rates and worker quotas.
- **consMark ratio** (`:126-143`): application allocation rate (B/cpu-ns) divided by GC scan rate (B/cpu-ns), updated every `endCycle` (`:600`) from measurements with a 4-cycle sliding window. It determines how much GC CPU is needed to finish scanning before the heap goal -- the shared input for assist exchange rates and worker quotas.
- **Worker quota**: `gcBackgroundUtilization = 0.25` (`:39`) -- GC targets 25% CPU. `startCycle` (`:386`) computes dedicated workers = `round(GOMAXPROCS * 0.25)` (`:403-405`); the fractional remainder is covered by fractional workers (`fractionalUtilizationGoal :339-349`); idle workers run only when a P is idle (`addIdleMarkWorker :1439`).
- **Assist exchange rate**: `assistWorkPerByte` / `assistBytesPerWork` (`revise :492`, tightening dynamically as `heapLive` approaches the goal) -- more allocation incurs more debt, forcing the mutator to scan for itself.
- **Trigger** (`:1190`): the actual trigger point for the cycle; `commit` (`:1276`) fixes the goal/trigger at mark termination for the next cycle. `heapLive` is updated in batches only when taking a span from mcentral (overestimate preferred to underestimate, `:177-196`; `mcache.go:221-235`).

Mark workers and distributed termination:

- **Workers are ordinary Gs**: `gcBgMarkStartWorkers` (`mgc.go:1672`) starts one `gcBgMarkWorker` G per P (`:1750`); workers park in the lock-free `gcBgMarkWorkerPool` stack and are woken by pacer's `findRunnableGCWorker` (`mgcpacer.go:861`) from schedule/findRunnable according to quota (`proc.go:3433`). Workers do not exit; GOMAXPROCS changes reuse them.
- Three modes (`mgc.go:1858-1882` dispatch; drain variants `mgcmark.go:1176-1246`): **dedicated** occupies a full P's 25% quota share, drains preemptibly first (if preempted, hands local runq to the global queue for another P), then drains non-preemptibly until no work; **fractional** covers the rounding remainder and exits when `pollFractionalWorkerExit` says so; **idle** runs only when the P is idle and yields on any user work in `pollWork`.
- **Per-P double-buffered gcWork** (`mgcwork.go:83-137`): `wbuf1`/`wbuf2` form a logical stack; hysteresis on one buffer amortizes global queue operations. Globally there are only full/empty workbuf lists (`putfull`/`trygetfull`/`handoff :490/:499/:509`). Take order: local obj -> local span -> global obj -> global span -> flush wbBuf -> steal span (`gcDrain :1319-1338`; rationale in `mgcwork.go:64-68`: local before global, object before span).
- **Distributed termination** (`gcMarkDone`, `mgc.go:1015`): atomic `work.nproc`/`nwait` counters (`gcBeginWork`/`gcEndWork :1933/:1944`); "all workers waiting + no global work" is only a **suspected** completion because local buffers may still hold work. `gcMarkDone` uses a **ragged barrier** (`forEachP` flushes each P's local `gcw`/`wbBuf`, two passes confirming the `flushedWork` flag) to turn suspicion into certainty before STW #2. This is the classic lock-free distributed snapshot technique.
- **Large object oblets** (`mgc.go:120-127`): objects larger than `maxObletBytes` are split into oblets scanned in batches, avoiding long single-object pauses and improving parallelism. PyAdamas has the same issue for large list data buffers (`gc_scan_object` scans the whole `l->data` at once); this is a candidate improvement.

#### A.2.4 Mutator assist

`mallocgc` entry: when `gcBlackenEnabled`, `deductAssistCredit(size)` (`malloc.go:1112-1114`) deducts from the G's `gcAssistBytes` credit; when debt exceeds the threshold, `gcAssistAlloc` (`mgcmark.go:499`) converts bytes to scan work via `assistWorkPerByte` (`:563-570`), first stealing background workers' `bgScanCredit` (`:578-588`), then draining in `gcAssistAlloc1` (`:711`); if still short, it queues in `assistQueue` waiting for worker credit (`gcFlushBgCredit :836` distributes background scan work to waiters, `gcWakeAllAssists :784`). Effect: when allocation rate exceeds GC scan capacity, the mutator is slowed proportionally instead of letting the heap blow up; the 25% GC CPU target is a closed loop formed by pacer + assist.

PyAdamas already has a single-thread degraded version: `rc_alloc_core`'s `gc_incr_remaining` countdown + bounded `gc_incr_step` budget, with comments noting it does what Go's `gcBgMarkWorker` + `gcAssistAlloc` do, single-threaded and naturally sliced by allocation points. What is missing is a debt-proportional closed loop (currently a fixed budget) and a real background executor (now available opt-in as the background marker thread).

#### A.2.5 Span heap and per-P lock-free allocation

Four-level funnel:

1. **mcache (per P, lock-free)**: one cached span per `alloc[spanClass]` plus tiny blocks (`mcache.go:20-66`). Small allocation takes a slot from the current span's `freeindex` in a few instructions with no atomics or locks; refill only when the span is exhausted (`:160`).
2. **mcentral (per size class, locked)**: four span sets partial/full x swept/unswept (`mcentral.go:22-77`); `cacheSpan` (`:82`) prefers a swept partial, otherwise sweeps one (sweep and allocation are coupled here), otherwise asks mheap for a new span (`grow :251`).
3. **mheap (global, locked)**: page heap arena + pageAlloc; `alloc` (`mheap.go:1006`) first reclaims (`:832`, sweeps unswept spans to recover pages), then `allocSpan` (`:1224`), and only grows (`:1553`, `sysAlloc` from OS) if insufficient. `sweepgen` generation numbers distinguish swept/unswept spans.
4. **fixalloc (runtime metadata)**: mspan/mcache themselves use a fixed-size allocator (`mfixalloc.go:31`), freelist + chunk, with the caller responsible for locking (`:25`). Go separates "GC's own memory" from "user heap" completely; metadata objects are NotInHeap and not in the GC heap, avoiding self-reference.

Size classes: 68 classes (8B..32KB, `internal/runtime/gc/sizeclasses.go:90-100`), `roundupsize` (`msize.go:16`); objects >32KB go directly to mheap as whole spans. **GC/allocation coupling**: mark termination flushes all mcaches (`releaseAll` `mcache.go:290` / `prepareForSweep :350`) so cached spans return to central for sweeping; the next span acquisition sweeps on demand (lazy sweep). "Allocation is sweeping" is why Go does not need a separate sweep pause.

Comparison: PyAdamas pools are a "P = 1 mcache", but pool overflow goes straight to libc `free` (no central buffer layer), and sweeping is a separate phase (`gc_incr_step` sweep) rather than coupled with allocation. Under M=1 this is not a problem; under M>1 the global pools were the first thing to make per-M/atomic (now per-M heaps and TLS pools; see [mn-concurrency.md](mn-concurrency.md)).

#### A.2.6 Stack scanning

Root jobs `markroot` (`mgcmark.go:221`): globals data/bss scanned by compiler bitmaps (`:226-236`), finalizer blocks (`:238`), span specials (`:257`), and **each G's stack** (`:261-313`): `suspendG` stops the target G (running Gs stop via preemption/safepoint) -> `scanstack` -> `resumeG`. **Stack scanning is concurrent per G and does not need a global STW** -- the largest structural difference from PyAdamas's "one-time scan between slices".

`scanstack` (`:904`) walks frames with `scanframeworker` (`:1069`): normal frames use compiler stack maps (`getStackMap :1127`, precise to each PC's live pointer slots); **asyncPreempt/debugCall frames and their parents are scanned conservatively** (`:1076-1124`, `scanConservative :1524`) -- Go also acknowledges that asynchronously stopped frames lack precise maps and uses a conservative fallback. **Stack object tracking** (`mgcstack.go:9-93`): address-taken stack variables form a "stack heap", and mini tracing determines which stack objects are still alive (heap pointers in dead stack objects do not count as roots) -- more precise than whole-frame conservative scanning and cheaper than fully precise dataflow.

Comparison: PyAdamas's frame-chain `scan_mask` bitmap is a per-frame static superset (not a per-PC live-pointer map), with precision between Go stack maps and whole-frame conservative scanning; VT payload conservative scanning is analogous to Go's asyncPreempt-frame conservative fallback. PyAdamas's root mechanism is not behind; what is missing is the "stop-G protocol for concurrent stack scanning" (not needed under M=1, required under M>1).

#### A.2.7 GMP scheduling and netpoll

- **G/M/P**: G = goroutine (stack + context), M = OS thread, P = logical processor (owns mcache, gcw, wbBuf, local runq; `runtime2.go:780/:877/:882`). An M must bind a P to run G; the number of Ps = GOMAXPROCS. **GC parallelism, lock-free allocation, and local mark queues all hang off P.**
- **stopTheWorld safepoint protocol** (`stopTheWorldWithSema`, `proc.go:1628`): hold `sched.lock`, set `sched.gcwaiting = true`, `stopwait = GOMAXPROCS`, `preemptall` (`:6843`, set preemption flag/signal per P); current P goes directly to `_Pgcstop`; Ps in syscall are retaken (`:1668-1673`); idle Ps stop immediately (`:1677-1685`); the rest stop voluntarily at safepoints (function prologue stack check / async preemption signal; `isAsyncSafePoint` `preempt.go:390` checks "stack map valid here, no write barrier in flight"); preemption is re-sent every 100us to avoid loss (`:1690-1699`). `startTheWorldWithSema` (`:1760`) restores all Ps and calls `netpoll(0)` to collect ready Gs (`:1765`).
- **Schedule/GC interleaving** (`proc.go:4135`): in each `findRunnable` (`:3389`), `gcwaiting` enters `gcstopm` (`:3296`) to stop the M; first check whether this P should run a mark worker (`findRunnableGCWorker :3433`, pacer decides dedicated/fractional/idle quota); if selected, run the worker (it is a G and parks back in the pool when done); with no user work, `netpoll(0)`/`netpoll(delay)` collects ready network Gs (`:3496/:3754`); `handoffp` (`:3131`) also checks the GC worker (`:3146`); when schedule picks another G, it releases the preallocated worker (`releaseNextGCMarkWorker :4181`).
- **`gcStart` is triggered by allocation**: each `mallocgc` branch ends with `gcTrigger{gcTriggerHeap}.test()` (`malloc.go:1335/:1447/:1587/:1680/:1754`) -> `gcStart` (`mgc.go:733`). `gcStart` first concurrently runs `sweepone` to finish leftover spans (`:767`), takes three semaphores (`startSema`/`gcsema`/`worldsema`, `:772/:791-792`) against re-entry, then runs the STW #1 flow. **Triggering happens on the mutator path; execution is performed by scheduler-run worker Gs** -- GC is ordinary user-mode work.
- **Worker-as-G significance**: GC does not occupy dedicated threads or special scheduler paths (aside from quota priority); park/wake uses `gopark`/`goready` (`proc.go:445/:481`), fully isomorphic to user Gs. PyAdamas's vthread scheduler (`vt_sched_loop`, `runtime/rt_vthread.c`) structurally already has a skeleton to schedule a GC worker as a VT, but under M=1 it can only time-share, not parallelize.
- **netpoll**: platform-independent layer `netpoll.go`: one `pollDesc` per fd (NotInHeap, no heap pointers, `:74-76`), with `rg`/`wg` two binary semaphores (`pdNil`/`pdReady`/`pdWait`/G pointer four states, `:51-68`). When a G waits for IO, `netpollblock` (`:548`) CASes the G pointer into the semaphore and calls `gopark` -- the G is suspended and does not occupy an M; on readiness `netpollunblock` (`:591`) extracts the G pointer -> `netpollready` (`:494`) into the ready list. Linux implementation `netpoll_epoll.go`: `epoll_create1` (`:36`), fd registration with `EPOLLIN|EPOLLOUT|EPOLLRDHUP|EPOLLET` edge-triggered (`:64`), `eventfd` for `netpollBreak` wakeup (`:81`); `netpoll` (`:113`) `EpollWait` up to 128 events. kqueue (macOS/BSD)/IOCP (Windows) are isomorphic replacements. Scheduler integration: `findRunnable` calls `netpoll(0)` non-blocking when idle (`proc.go:3496/:3813`), blocks in `netpoll(delay)` until the nearest timer when everything is empty (`:3754`); `startTheWorld` also collects once (`:1765`). 100k concurrent connections = 100k parked Gs + one epoll fd; thread count does not grow with connections. For PyAdamas: the network phase needs to feed fd readiness into `vt_timers`/`runq` (epoll + eventfd waking the scheduler); the pollDesc state machine can be copied. **Intersection with GC**: off-heap roots such as pollDesc must be registered for root scanning (Go uses NotInHeap + explicit root jobs); PyAdamas corresponds to `pa_gc_add_roots` registering slot addresses. Not expanded in this phase.

### A.3 Mapping to PyAdamas

| Mechanism | Go 1.26 | PyAdamas current | Gap / conflict |
|---|---|---|---|
| Ownership model | Pure tracing, no RC; object lifetime determined only by reachability | RC primary (deterministic destruction) + cycle GC fallback | Fundamental difference. Go has no "rc zero immediate free"; memory exists until sweep; PyAdamas RC frees at any time, so mark queues can dangle (measured `gc_cycle_collector` UAF / `gc_construct_pin_roots` 21KB leak) |
| Generations | Non-generational (escape analysis keeps most short-lived objects off heap) | Generational trial-deletion (minor) + whole-heap mark-sweep (major) | PyAdamas has heavy heap churn and measured generational benefit; Go's non-generational judgment is not directly portable |
| Mark concurrency | Multiple worker Gs in parallel + assist, 25% CPU quota closed loop | Major mark synchronous ~1.5ms by default; incremental mark opt-in (sliced, same thread); background marker thread opt-in off by default (~24% slower); sweep incremental | Missing a default concurrent executor and RC release protocol; the background thread exists opt-in |
| Write barrier | Hybrid (Yuasa + Dijkstra + stack-black condition), full compiler insertion, per-P wbBuf amortization | Hybrid design: deletion barrier in `gc_phase_dec`; insertion barrier in runtime write primitives (list/dict/slice/deque/chan/exception/dynamic attr), runtime-gated; compile-time `PYADAMAS_GC_BARRIER` experimental/off, not wired in native tree; minor uses no barrier (old object rc is a root) | Concurrency requires the deletion half + coverage audit; hot-path overhead is gated |
| Allocate-black | New objects immediately marked black | New objects are not in the snapshot, naturally not collected, rely on RC (`gc_alloc_black` no-op) | Semantically equivalent but proof differs: Go by black, PyAdamas by set snapshot + RC |
| Pacer | consMark ratio + assist exchange rate + worker quota + GOMEMLIMIT | GOGC main formula + zero-reclaim backoff | Missing closed loop (fixed budget instead of debt-proportional); single-thread is sufficient for now |
| Root scanning | Per-G suspendG -> precise stack maps -> resumeG, concurrent; conservative fallback for async-preempt frames | Once between slices: global root table + temp stack + frame chain `scan_mask` + `setjmp` registers + VT suspended stack precise scan + VT payload conservative | Precision comparable; missing the stop-G protocol for running stacks (not needed M=1, required M>1) |
| Allocation | mcache (per P lock-free) -> mcentral (locked) -> mheap (locked) -> OS; allocation coupled with lazy sweep | Global kind pools -> malloc; sweep separate incremental phase | Under M=1 pools are a degraded mcache and lock-free holds; under M>1 pools are the first batch to per-M/atomize (per-M heaps and TLS pools now exist) |
| Scheduling cooperation | Worker is a G, pacer quota scheduling; STW via safepoints + preemption | GC runs only between VT slices; scheduler is a dedicated sched context | Skeleton isomorphic (worker can be a VT), but M=1 has no parallelism; no preemption means no async safepoint |
| Destruction semantics | No destruction; finalizer asynchronous with no timing guarantee | `dtor` cascade deterministic (Python resource semantics) | Dropping RC loses it; CPython diff and user code depend on timely release |
| Unknown representation | Static types + interface itab, runtime type precise | Tagged unknown values (shadow tags as hints) + RC probe fallback | Probe criterion = live heap index = RC system; dropping RC collapses the dynamic-representation correctness model |
| Atomics/locks | Full runtime atomics + layered locks (lockRank) | M=1 zero atomics/locks; M>1 per-M heaps + atomic RC for shared objects + locks (see [mn-concurrency.md](mn-concurrency.md)) | M>1 was the first mountain (now implemented as per-M heaps); shared heap remains open |

### A.4 Three tensions

1. **RC release timing vs mark queue dangling.** This was measured before: `gc_cycle_collector`'s heap-use-after-free (ASan) and `gc_construct_pin_roots`'s 21KB leak both had the same root cause -- "during marking RC freed an object the queue still pointed to". The existing mitigation registers all `dec`s in `gc_pend` when `gc_phase != 0` and defers release, but that only postpones the problem, and there is still a timing hole where objects reach zero after finish. Go does not have this problem because Go object memory exists until sweep. To keep RC and mark concurrently, all marking-phase frees must go through the GC protocol -- temporarily suspending deterministic destruction inside the marking window and restoring it outside. That mixed semantics must be audited path by path (EH unwinding, generator frames, temp stack cleanup, VT death cascade can all run in the window).
2. **The dynamic representation and dropping RC are mutually exclusive.** The tagged-union hard constraint is "tag loss = fallback probe = old behavior; correctness does not depend on complete tag propagation". The probe criterion (`rc_index_has` / heap chain fallback) is the entire "is this i64 a heap pointer" judgment, built on the RC live heap index. Under tracing GC objects no longer live/die by rc, so index semantics disappear; bare i64 values in unknown slots either require complete tag propagation (correctness changes from "not depending on complete propagation" to "depending on complete boundary boxing", about 20 boundary audits) or full conservative scanning (performance regression). The tagged-union increments all assume RC; dropping RC is not an adjustment but an overthrow. See [dynamic-representation.md](../reference/dynamic-representation.md).
3. **Write barrier hot-path cost vs the 26 asm gate.** Go suppresses barrier cost with three things: stack writes exempt, scalar writes exempt, and `wbBuf` 512-slot amortization. If PyAdamas inserted barriers everywhere, static-typed hot paths (the bulk of the 26 benchmarks) would need no barrier (no unknown heap pointer writes), but the container kind-2 path (list append/set, dict set with an unknown new value) would add "read global flag + branch + possible enqueue" per write -- the same order of magnitude as today's RC probe, not free. The harder constraint is discipline: 26 hot benchmark asm byte-identical is a standing gate; any barrier emitted into these paths violates the gate unless gated per module like the tagged-union work. Go has no such gate and accepts a single-digit-percent full barrier cost for concurrency; whether PyAdamas accepts it is a user decision.

### A.5 Route comparison and trade-offs

**Route A: full Go style** (drop RC, concurrent tracing mark-sweep + hybrid write barrier + per-P allocation + M:N).

- **Shape**: heap objects drop the `rc` field (or keep it as a debug counter); lifetime is determined by concurrent marking; `dtor` becomes a sweep-time callback (timing uncertain); the compiler inserts hybrid barriers for all heap pointer writes (stack/scalar writes exempt); pools become per-P mcache + central span cache; vthreads upgrade to M:N with the runtime's globals handled as per-P/atomic/layered locks; frame-chain roots need a suspendG-style stop-VT protocol; tagged unknown values move from hints to semantics (or unknown becomes fully conservative).
- **Benefits**: true parallel GC (multicore scanning), no RC cascade pauses, no `rc` field cache-line contention, full alignment with Go ecosystem mechanisms (netpoll/preemption/growable stacks have blueprints).
- **Costs (honest list)**: overthrows the tagged representation (recent tagged-union increments are redone or discarded; unknown representation falls back to the "either complete tags or fully conservative" binary choice, both more expensive than today); loses deterministic destruction (Python resource semantics such as timely `with`/file/lock release and CPython-style `__del__` timing become eventually consistent; existing cases relying on timely release change behavior and CPython diff may show timing differences -- semantic degradation, not an implementation detail); full audit surface (EH unwinding, temp stack cleanup, generator frames, VT death cascade, pool routing -- rewriting the ownership model of `rt_core.c` + `rt_internal.h` + surrounding runtime); M:N scheduling is an independent mountain (work stealing, preemption with signals/safepoints/register spill protocol, growable stacks, cross-stack CFI -- each a subsystem Go spent years polishing); performance uncertainty (tracing may not beat RC+pool for "many short-lived small objects"; Go relies on escape analysis to keep churn off the heap, PyAdamas has no equivalent since list/str are all heap-allocated; the 26 benchmarks would likely regress and the gate itself would need renegotiation).
- **Judgment**: worth it only if multicore parallelism is a product hard goal and destruction-semantics degradation + representation redo are acceptable. Not recommended for direct adoption during research.

**Route B: keep RC, only make cycle GC concurrent (hybrid)**.

- **Shape**: RC remains daily ownership (deterministic destruction preserved); the scanning phase of cycle GC (trial-deletion/mark-sweep) runs on a background thread concurrently, with barriers + release protocol on the mutator side. Sub-forms:
  - **B1 shared heap + single background marker thread** (M=1 mutator + 1 marker OS thread): marker only reads the object graph and sets marked bits; mutator RC works as before, but marking-window frees go through `gc_pend` deferral (mechanism exists); container pointer writes insert Dijkstra + Yuasa barriers; `rc`/`marked` fields use atomics or a "marker only touches the snapshot set" discipline to avoid data races; frame-chain roots are snapshotted at VT slice boundaries (existing discipline provides safepoints). This is actually the full form of route C2; the difference is that B1 allows the mutator to keep running in the marking window (true concurrency), while C's conservative version only advances between slices.
  - **B2 per-M isolated heap**: each M has independent RC/GC/pools, zero sharing and zero atomics. But PyAdamas channels transfer RC references across vthreads sharing objects (`rt_vthread.c` send/recv take over references) -- under isolated heaps cross-heap pointers are illegal, leaving either deep copy (semantics change, performance collapse) or a global shared arena (back to shared heap). Python's free object-sharing semantics are fundamentally incompatible with isolated heaps, so B2 is basically infeasible unless the language semantics change to "cross-thread pass-by-value/immutable" (a language design decision, not a runtime decision). Note: the current M>1 concurrency model uses per-M isolated heaps with an isolate contract (scalars/channels only; shared mutable heap objects are data races); see [mn-concurrency.md](mn-concurrency.md). B2 here refers to using isolated heaps to solve the concurrent cycle GC under shared-heap Python semantics, which remains infeasible.
- **Benefits**: preserves deterministic destruction (outside the marking window), preserves the dynamic representation (RC probe criterion unchanged), preserves M=1 scheduling (B1 adds one marker thread that does not participate in scheduling), and absorbs the ~1.5ms major mark pause in the background. The change surface is concentrated in the GC part of the runtime + barrier wiring + a few atomics.
- **Costs**: deterministic destruction pauses inside the marking window (`gc_pend` deferral) -- window length and how much user code runs inside determine semantic deviation; needs a hard window bound (pacer-style closed loop). RC vs marker data races: `rc` field mutator write/marker read, `marked` bit marker write/mutator read; the minimal scheme uses atomic bit operations for `marked` and a "snapshot + barrier" argument for `rc` without atomics -- this argument is B1's core correctness burden and must be written down and audited path by path (Go's `mbarrier.go:68-93` memory-order argument is the template). Barrier coverage audit: all heap-pointer-write paths must either insert a barrier or prove exemption (stack/scalar/new object); the boundary-boxing audit methodology can be reused as the barrier coverage audit table. Pool/temp stack/root table thread safety: the marker thread does not allocate (only scans), avoiding pools; but root tables (`gc_globals`/`temp_stack`/frame chain) change on the mutator side, so the snapshot protocol must argue that root changes during scanning do not lose marks (barrier + slice-boundary snapshot). Benefit ceiling: under M=1, GC/mutator overlap saves only mark wall clock, not total CPU; benefit is close to zero for low-GC workloads (most of the 26 benchmarks) and substantial for GC-heavy workloads (`gc_cycle_collector` class, large-heap churn); not multicore acceleration.

**Route C: keep M=1, add a single background concurrent mark worker (stepping stone)**.

- **Shape**: two tiers. **C1** (current default): allocation-point-driven incremental sweep + synchronous mark. **C2** (the route's main entity): start an independent OS thread as marker (not participating in vthread scheduling, not running user code), mutator still single-threaded. GC cycle: slice-boundary STW-lite (snapshot roots + set, the first half of `gc_collect`) -> wake marker concurrent scan -> mutator continues, container writes go through barriers (wire `pa_gc_write_barrier`, add Yuasa half; both are now implemented opt-in) -> marking-window RC frees go through `gc_pend` (exists) -> marker done notification -> next slice-boundary finish (`gc_incr_finish` exists) + incremental sweep (exists). Difference from B1: C2 limits concurrency strictly to the mark scan segment; release/sweep/finish all happen at mutator slice boundaries, minimizing the correctness argument surface; B1 allows arbitrary release paths in the window, with a larger audit surface. C2, once stable, naturally grows into B1.
- **Benefits**: true parallelism absorbs the major mark pause (~1.5ms -> close to zero mutator-perceived), measurable benefit on GC-heavy workloads; does not touch the dynamic representation, destruction semantics (outside the window), M=1 scheduling, or the static paths of the 26 benchmarks (barriers gated per module/primitive). Validates the four-piece set (background executor + barrier wiring + release protocol + root snapshot) on the smallest risk surface and accumulates data/audit tables for B1/A. Failure is reversible: turning off the marker thread returns to C1, controllable by env switch.
- **Costs**: still pays B1's core correctness burden (rc/marked race argument, barrier coverage audit, root snapshot protocol), only narrowed to the mark segment -- **there is no free concurrency**. Resident cost of one OS thread (stack/scheduling noise); on multi-tenant servers (large load variance) the marker competing for cores with the mutator may increase jitter -- needs abbench measurement. Marking-window destruction delay deviates semantically as in B1 (but the window is shorter and more controllable). Benefit is close to zero on the 26 benchmarks (low GC share); **project justification must be GC-heavy/large-heap scenarios, not hot benchmarks**.

**Recommendation**: C2 -> B1 -> (only if multicore is a hard goal) A. C2 validates the four-piece set with the smallest change surface and preserves all existing investment (tagged representation, deterministic destruction, M=1, 26-benchmark gate); B1 is C2's natural relaxation; A is a semantic rewrite and must be a separate project. B2 (isolated heaps) is incompatible with Python sharing semantics and not recommended.

### A.6 Verification facilities

- `tools/difftest.sh` (-O0/-O2 self-diff); `python3 tools/compile_suite.py` (fail/strict/unsupported/modules); `tests/diff/run_diff.py` (CPython random diff, `--seeds 20`); `tools/abbench.sh` (alternating A/B + shuffle + BURST); `bench/compare/run_compare.py` (four-language comparison including Go, reusable as a multicore benchmark); `PYADAMAS_GC_STATS` / `PYADAMAS_RC_STATS` diagnostics; ASan `detect_leaks=1` pins (`gc_cycle_collector`, `88_defaultdict`, `dict_lookup_cache_inval`, `genexpr_lazy_stream`, `generator_except_suspend`). Each increment uses an independent worktree/branch, 26-benchmark asm `cmp`, and no push to master unless authorized. The authoritative build/acceptance gate is defined by the repository gate and `AGENTS.md`; the tools above are supporting measurements.
