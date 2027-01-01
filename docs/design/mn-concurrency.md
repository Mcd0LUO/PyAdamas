# M:N Concurrency Design

> Migration note: historic `runtime/rt_*.c` paths below refer to the pre-migration
> layout; current kernels live in `runtime/selfhost/*.py` and remaining C units in `runtime/`.

PyAdamas schedules virtual threads (cooperative stackful threads, described in [vthread.md](vthread.md)) across M OS threads. M=1 is the default zero-lock cooperative scheduler; M>1 runs user code concurrently with per-M isolated heaps and no GIL.

Related documents: [vthread.md](vthread.md) (M=1 virtual-thread model, switch asm, GC across stacks), [gc.md](gc.md) (garbage collection), [runtime.md](runtime.md) (runtime object layout and ABI), [../reference/targets.md](../reference/targets.md) (platform support matrix).

## Current status

The GIL has been removed entirely; the runtime no longer has a GIL concept. `PYADAMAS_VT_NO_GIL` and `PYADAMAS_VT_SPIN_GIL` are no longer read (the configuration registry records them as stale). There are exactly two execution modes:

| M | Execution model | RC | Cross-M sharing | Locks |
|---|---|---|---|---|
| 1 | Single-thread cooperative scheduling (original path) | Non-atomic | No cross-M | None (`pa_mt_concurrent_mode() == 0`) |
| >1 | Per-M heap + no-GIL concurrency (`PYADAMAS_VT_M`) | Atomic RC for shared objects | Scalars and scalar channels by value only; shared mutable heap objects across M are a data race | Print lock, shared index lock, per-channel lock, cross-M free-queue lock |

- `PYADAMAS_VT_M=N` selects the number of OS threads (1-8, default 1).
- `PYADAMAS_VT_M>1` requires per-M heaps. Combining it with `PYADAMAS_HEAP_PER_M=0` panics in `vt_ensure` instead of silently degrading to shared-heap lock-free UB. M=1 keeps the single-instance heap and the original hot path.
- `pa_mt_concurrent_mode()` returns `M>1 && per-M heap`. It gates the true-concurrency paths: print output lock, shared RC index lock, cross-M free queue lock, RC atomic mode, and print line flush.
- M>1 runs no-GIL by default for all programs, but the concurrency contract is isolate semantics: cross-M communication carries scalars, channels, and vthread handles only. Non-isolated programs that share mutable heap objects across M are outside the contract and can race, consistent with Python semantics. `PYADAMAS_VT_ISOLATE=1` enables compile-time and runtime enforcement of the contract.
- Retained architecture: per-M run queues, run-queue entries holding references, drain and silent shutdown handshake, cooperative GC preemption (experimental, default off), print lock, per-channel lock, and cross-M free routing. ASYNC, network, and fd wait paths are unchanged.
- Both Linux x86-64 and Win64 support M:N; see [../reference/targets.md](../reference/targets.md).
- Implementation: `runtime/rt_vthread.c` (scheduler, stacks, channels, vthread lifecycle), `runtime/rt_core.c` and `runtime/rt_rc.c` (per-M heaps, shared index, owner routing, atomic RC), `src/backend` (`tls_sym()` for per-thread symbol access), `src/typecheck` (isolation checks), `runtime/rt_exc.c` (exception context globals; fortify disabled for this file only).

### Shared runtime state exercised by regex workers

The regex cache publishes immutable programs and keeps active operations
alive across eviction or purge. Worker result channels carry integers only.
The same workload also exercises lazy decimal string creation. Cache misses
register one immortal string in the shared index before release publication;
hits use an acquire load. The sticky untracked-object flag and page-index
generation are atomic bookkeeping, not object-liveness guarantees. RC and
temporary-stack immortal checks use atomic snapshots because the count can
change on another M. The retain and last-release protocols are unchanged.

Run the isolated regression with an existing Linux build:

```bash
bash tools/tsan_build.sh tests/run/runtime_parallel_regex.py build/native/regex-tsan build/native
for m in 4 8; do
    PYADAMAS_VT_ISOLATE=1 PYADAMAS_VT_M=$m TSAN_OPTIONS=halt_on_error=1 build/native/regex-tsan
done
```

The script instruments the C runtime with ThreadSanitizer and compiles the
test at `-O2`; generated assembly is not instrumented. The expected sum is
8000 independent of scheduling. A clean run covers this workload only.

## Constraints and baseline inventory

- The M=1 vthread scheduler uses one OS thread, a dedicated scheduler stack (libco-style), a `PyAdamasList` run queue, and single-threaded static arrays for timers and fd polling, all with zero locks.
- RC/GC/allocator state was process-global static at the start of the M:N work. A runtime inventory found 265 mutable globals: 123 in `rt_core.c` (allocator pools, GC mark/incremental state, defer buffer, roots, temp stack, counters), and the rest in `rt_list` (18), `rt_diag` (17), `rt_personality` (16), `rt_vthread` (15), `rt_exc` (13), `rt_eh` (11), `rt_cpy` (11), etc.
- Generated code calls the runtime directly (`RtFn` -> `pa_*` symbols); there is no thread dispatch layer. Locking cannot be wrapped around calls externally; it must live in the runtime implementation.
- Per-file `static` declaration counts at the start of Phase 2: `rt_core.c` 213, `rt_vthread.c` 71, `rt_list.c` 46, `rt_str.c` 38, `rt_exc.c` 15, `rt_eh.c` 7. In `rt_core.c`, mutable globals were mostly `int64_t` (45), `int` (30), `size_t` (17), and pointers/RC state (12+).
- Conclusion: true CPU parallelism requires either per-M heap state or atomicizing the 123 globals in `rt_core.c`. Per-M isolated heaps (route B) were chosen; the GIL form (route A) was built first as a scheduling skeleton and then removed.

## Route comparison

| Aspect | A. GIL form (first) | B. Per-M isolated heap (chosen) |
|---|---|---|
| Thread safety | One global lock protects all VM state; only one M executes PyAdamas code at a time | Each M has its own RC/GC/pools/temp stack; cross-M allows only scalars and shared channels |
| CPU parallelism | None (only I/O concurrency and scheduling overlap) | Yes (vthreads pinned to an M, run inside their own heap) |
| Change surface | Scheduler ~300 lines + lock release at blocking points (sleep/chan/join/fd/net) | TLS-ize ~265 globals (`rt_core` etc.) + per-M root scanning/exception context + cross-M primitives |
| Risk | Low (simple lock order; full suite can stay green) | High (GC/RC across stacks, roots, pools, exception state all per-M) |
| Verifiability | Thread counts and scheduling distribution, I/O concurrency tests on M threads | Speedup of CPU-bound vthreads, correctness of cross-M channels |

## Phased plan

### Phase 1: multi-OS-thread scheduler skeleton (GIL form)

1. `PYADAMAS_VT_M=N` (default 1): startup creates N-1 worker pthreads, each with its own scheduler context (`PaVtM`: current/sched/rq/timers/id, accessed via `vt_current/vt_sched/vt_rq/vt_timers` macros; TLS-aware `_Thread_local PaVtM*`, M0 static).
2. A global run queue and a global GIL (mutex + condvar): run queue, timer list, channel wait queues, join queue, and fd poll set are accessed under the lock. Vthreads execute while holding the lock and release it in `vt_block`/`vt_finish` before switching to the scheduler; the scheduler reacquires before resuming. At any moment only one M runs user code, preserving M=1 semantics.
3. The fd wait set is centralized on M0: M0 polls in a lock-free window and pushes ready vthreads; worker M wait on the condvar for a non-empty run queue.
4. Shutdown: drain, set stop, broadcast condvars, release the lock, join workers.
5. Acceptance: M=3 starts 3 threads with output byte-identical to M=1; `PYADAMAS_VT_TRACE=1` prints the executing M ids and the gate asserts at least 2 distinct M; mixed vthread/sleep/chan/net cases at M=2/4 match M=1 (sorted output) with no deadlock.

The GIL was an intermediate serialization mechanism and has since been deleted. The scheduler skeleton, drain protocol, and lifecycle rules from this phase remain.

### Phase 2: per-M isolated heap (CPU parallelism)

Phase 2 does not use a global stop-the-world. Once each M's heap is isolated, GC only pauses the collecting M (its own stack, registers, and vthread frames as roots); other M continue running user code. This is the BEAM/Erlang per-process GC model. Only Phase 3 (shared heap) would need concurrent marking plus a short pause (Go-style mark setup/termination, sub-millisecond) or a read-barrier scheme; still not a full stop-the-world.

#### Per-M heap container

- `PaHeap` holds GC accounting: `young_buf/len/cap`, `old_bytes`, generational thresholds, `alloc_since_major`, `zero_free_streak`, incremental mark state (`state/sweep_pos/countdown/remaining/major`), heap chain head (`heap_head`), `gc_work_buf/cap`, and `alloc_since_gc`.
- `g_heaps[16]`; `pa_heap()` indexes by TLS `pa_cur_m` (root is 0; workers set it in `vt_worker_main`).
- Policy: M>1 defaults to per-M heaps (heap chain + GC accounting + cross-M free routing); M<=1 keeps a single instance for hot-path parity. `PYADAMAS_HEAP_PER_M=0/1` force the mode; `=0` with M>1 is rejected at startup.
- The RC header field `pad` unconditionally records the owner M (`pa_cur_m`), so routing and statistics share one field. `PYADAMAS_VT_STATS=1` prints a `[vt-stats]` table (M/alloc/free/crossM) at shutdown.

#### TLS migration and codegen access

- TLS-ized runtime state: free-list pools (`list_pool`, `dict_pool`, `float_box_pool`, `str_pool`, `pa_list_inline4_pool`, `leaf_page_cache`), RC/GC/diagnostic counters (`stat_rc_*`, `stat_gc_*`, `stat_take_*`, `ist_*`, `gc_stat_*`, `gc_incr_*`, `gc_cons_*`, `pa_dbg_mode_cache`), deferred-free buffer (`gc_defer_buf/len`), exception/handler context (`handler_top`, `pending_exc`, `current_exc`, `current_exc_inst`, `exc_save_top`, `pending_exc_args`, `pa_eh_depth`, `exc_node_top`, `pa_exc_node_depth`), temp stack (`temp_stack`, `temp_len`, `temp_cap` via `PA_TEMP_TLS`), and codegen-referenced globals `pa_frame_top`, `pa_list_inline_pool/count`, `pa_ptag_in/len` (via `PA_MT_TLS`).
- Large resident tables must not be static TLS: `rt_diag`'s 14MB diagnostic tables (`diag_tab`, `diag_exc`) are lazily `calloc`ed per thread; static TLS zero-initialization regressed `binary_trees` by +39% instructions. Distinguish resident large tables (lazy allocation) from small counters (direct TLS).
- Codegen access: generated code references per-M globals through `tls_sym()` (declared in `src/backend/impl.h`, defined in `src/backend/call_rc.cpp`). SysV x86-64 emits initial-exec TLS `%fs:sym@tpoff` (one instruction, no extra load/call); Win64 keeps `sym(%rip)` and the gate asm is unchanged. `PA_MT_TLS` must be defined in the header before first use, and `tls_sym` must be inside `namespace pyadamas`.
- Generated code still references these process-global symbols directly: `pa_diag_rc_on`, `pa_rc_stats_on_fast`, `pa_gc_incr_mark_fast`, `gc_need_check` (startup environment switches or global GC phase constants; move with per-M GC state), and `pa_gc_phase_fast` (GC phase flag).
- Win32 (32-bit) has no vthread support; Win64 keeps `%rip` access for these symbols.

#### Isolation contract

- Compile-time checks (opt-in `PYADAMAS_VT_ISOLATE=1`, default off, no effect when unset): `go f(args)` arguments may only be scalars (int/bool/float/None), channels, and vthread handles. Heap values (list/dict/set/tuple/str/bytes/user class/closure) are rejected at typecheck time (`check` reports them) with the offending type in the message. `make_chan(T, cap)` element types are limited to int/float/bool (str/unknown rejected). Static type `unknown` passes compile time; the runtime guard covers it. There is no codegen change; unset env leaves behavior and output byte-identical.
- Runtime guard: `pa_vt_spawn` in isolate mode walks closure-captured cells (layout `[code, n_caps, cell0..]`, matching `pa_closure_new`; each cell is a single-element list) and rejects heap values other than channels (`PYADAMAS_RC_OBJ_CHAN`) and vthread handles (`PYADAMAS_RC_OBJ_VT`), which are shared handles and allowed. Other heap values raise a `RuntimeError` describing a heap-valued `go` argument. Overhead when the env is unset is one cached boolean check.
- Tests: `tests/run/vt_isolate_ok.py` (int `go` + int channel, output `5 / 45`), `tests/run/vt_isolate_runtime_guard.py` (heap argument rejected, scalar argument accepted), `tests/fail/vt_isolate_heap_go.py`, `tests/fail/vt_isolate_chan_str.py`; harness gate `# pyadamas: vt-isolate`.
- Contract boundary: isolate mode is the supported concurrency semantics. Non-isolated shared mutable heap objects across M are data races; the runtime does not make containers thread-safe.

#### Shared object table and cross-M ownership

- Shared handles: channel and vthread handle objects live in a process-global shared index table. `rc_index_put/del` select the table by `pad`; `rc_index_has` checks the local table first, then the shared table (its input may be invalid, so it must not dereference). `idx_ctx_shared` is `_Thread_local`. In concurrent mode the shared table is protected by a mutex; per-M tables are owner-only and lock-free.
- Owner encoding: `rc_alloc_core` always writes the RC header `pad` (`h->pad = pa_cur_m` for per-M objects; shared objects use `0xF000 | owner_m`); `pa_rc_is_shared()` and `pa_rc_owner_m()` decode it.
- Cross-M free routing: when a foreign M releases the last reference to an object, it does not free locally. It posts the object to the owner M's deferred-free queue (`PaHeap.pend_free`, protected by `pend_lock`). The owner drains the queue at allocation entry (zero cost when empty), vthread exit, and GC shutdown; draining temporarily switches TLS `pa_cur_m` to the owner so unlink, pool return, and heap accounting happen in the owner context. Shared objects also route to their owner M: releasing them locally unlinks on the wrong heap and leaves `heap_head` dangling, causing exit-time `free(): invalid size/pointer` and double frees.
- Ownership statistics: in `mn_stress` at M=8, M0 alloc 2667 / free 2597, M1-M7 each 1 (workers only create scheduler context), crossM=0. Allocation-heavy load (8 workers, each `len(str(i))` 2000 times): M0 2035, M1-M7 1991 each, crossM=0. Cross-M releases in the current M:N corpus are zero; shared-heap pressure comes from channel/vthread handles and module-level shared objects, not ordinary containers.
- Page tables (`leaf_page_tab`, `rc_page_tab`) remain global single instances. Splitting them per M failed twice: module-level global objects are still shared across M, and channel/vthread handle lookups (`chan_check`/`vt_check` via `pa_unknown_is_heap` = `rc_index_has`) failed on other M with `send() expects a channel` and `join() expects a vthread handle`. The shared object table fixed handle visibility. Full per-M page tables additionally require per-M GC root sets (which global roots belong to which M), a two-level shared/per-M lookup for static interned strings and module globals, and a thread-safe cross-M channel protocol. Until then, page tables stay shared while heap chains, GC accounting, and free routing are per-M.

#### Atomic RC for shared objects

- Concurrent mode enables atomic RC (`pa_rc_atomic_enabled`, set when M>1 with per-M heaps; default off for M=1).
- `pa_rc_inc_fast` / `pa_rc_dec_fast`: `__atomic_*` operations in atomic mode; default mode remains plain `++/--` with one predictable branch.
- Generated code calls the runtime entry points `pa_rc_inc`, `pa_rc_dec`, and `pa_rc_inc_unknown`; in atomic mode they use atomic add and route `dec` through `pa_rc_dec_slow`.
- `pa_rc_dec_slow`: CAS loop to zero. When a foreign M releases the last reference, it CASes 1 -> 0, restores the count to 1, and posts the object to the owner's deferred-free queue (the owner then releases normally with rc=1).
- `pa_rc_dec_heap_batch` degrades to per-item `dec` in atomic mode.
- The M=1 path is byte-for-byte unchanged.

#### Per-M scheduling and lifecycle

- Pinning: `PaVt.home_m` is assigned at spawn round-robin (`vt_next_home++ % vt_nm`); root is fixed to M0. Vthreads never migrate, so roots (stack/registers/exception frames) stay on one M and heap isolation holds.
- Per-M run queues: `vt_m_rq[M]` (M<=8), each protected by `vt_q_lock`. `rq_push` pushes only to `vthread->home_m`'s queue; `rq_pop` pops only the current M's queue; `rq_len()` sums queues for drain; `rq_discard()` removes only from the home queue. M=1 still uses the original `vt_rq`.
- Wakeup: idle M wait on a global condvar with `pthread_cond_timedwait` (2ms timeout); `rq_push` broadcasts so the target M wakes immediately. Idle timer wait also uses the condvar with deadline = earliest timer, so new work pushed to an M with sleeping vthreads wakes it without waiting for the timer (previously a `nanosleep` until the timer made same-M sleepers serialize into two 50ms rounds). Without condvar broadcast, `mn_skeleton` regressed from 2.0s to 7.7s; the fix restored it to 2.11s.
- Queue entries hold references: `rq_push` increments the vthread's RC; resume or discard decrements it, and `rq_discard` returns the reference. Before resume, `vt_rq_entry_sane()` validates magic, state, scheduler reference, `home_m`, `ctx.rip`, and stack range; invalid entries are discarded and their reference returned. Stale entries pointing at dead (`state == VT_DEAD`) vthreads are dropped instead of resumed. This closes the ghost-entry race where a wake-side push and a block-side woken check left an entry pointing at a resumed/dead VT whose PaVt memory had been reused by a later spawn.
- Join semantics: `PaVt.finished` is set by the scheduler after finalization completes (stack retirement, closure/shared object `rc_dec`, scheduler reference release). `join()` waits on `finished`, not `state == VT_DEAD`. Join waiters are woken only after `finished`; enqueue and the `finished` check happen under the same `vt_q_lock` to avoid a missed-wakeup window. Returning from `join` on `state == VT_DEAD` let the root drop shared objects while the worker was still finalizing them (use-after-free and `free(): invalid size`).
- Deadlock avoidance: the death path must not call `rq_push` while holding `vt_q_lock` (self-deadlock); it extracts join queue entries one by one, then pushes them. `vt_inflight` counts entries between pop and start; drain accounts for it. Direct-resume of root is allowed only on M0 (`VTM == &vt_m0`), so a worker cannot move root off M0. Workers stop with `pthread_exit(NULL)` because returning from `vt_sched_loop` would `ret` into the stack-top underflow sentinel.
- Scheduler thread safety: stack pool freelist under `vt_pool_lock`; `vt_all` insertion and removal under `vt_q_lock` (also required for GC root visibility); `PaVt.state` is `_Atomic int64_t`; `vt_next_id` is atomic; join queue registration and wakeup under `vt_q_lock`; `chan_destroy` takes the per-channel lock in concurrent mode before walking waiters; `PaHeap.pend_lock` protects deferred-free posting and draining.
- Exception/handler context globals are per-thread (`PA_MT_TLS`), matching vthread pinning; previously they were plain globals manually saved and restored per vthread.
- TSan reported 56 races. Fixes: exception/handler context globals to TLS, GC accounting per-M (`alloc_since_gc` in `PaHeap`) and atomic access for `gc_need_check`/`gc_tracked_count`/`gc_conservative_count`, and `vt_sched_ensure` inserting into `vt_all` under `vt_q_lock`. Result: 0 reports.

#### Exit, drain, and output serialization

- Drain completion: `vt_busy` atomic counter (non-root vthreads only), all per-M timers empty, and all run queues empty. Direct-resume during drain happens only on M0.
- Exit silencing: in concurrent mode, after drain, workers park at the top of the scheduler loop before heap/index teardown; the main M waits for this handshake, then tears down and joins workers. Using `vt_all` content as the quiescence signal fails: dead vthreads still referenced by caller handles remain in `vt_all` legitimately, so waiting for `vt_all` to contain only root deadlocks. The handshake is independent of `vt_all` and preserves drain semantics for unjoined vthreads.
- Unjoined vthreads still drain before shutdown. Do not stop workers before drain finishes; that deterministically segfaults `vthread_exit_drain` at M=3.
- Output serialization: in concurrent mode, `pa_print_lock/unlock` is a recursive mutex around a print statement (a single print may issue multiple `fwrite` calls; concurrent M otherwise interleave half lines). Uncaught exception printing shares the lock, and `rt_math.c` flushes stdout under `pa_mt_concurrent_mode()`. `vthread_exit_drain` at M=8 went from 2% interleaving to 0.

#### GC gating and cooperative preemption

- No-GIL GC gating: only the main M may advance GC/incremental marking, and only when `vt_busy == 0` and `vt_all` contains only root (quiescent point). This replaces "pause = stop-the-world" with "collect only at quiescent points"; there is no asynchronous preemption. All vthread stacks visible to GC are dead or quiescent, so root scanning cannot miss objects held by a running worker (which otherwise caused `refcount decrement on a freed object`).
- Consequence: long-running multi-vthread programs (M>1 with resident vthreads) defer collection and heap memory only grows. `PYADAMAS_VT_GC_PREEMPT=1` enables cooperative preemption (experimental, default off):
  - The main M sets `vt_gc_stop_req`.
  - Workers stop at safepoints (top of the scheduler loop, `vt_block`, channel send/recv, sleep, join): save TLS watermarks into the VT structure, spill all general-purpose registers onto the frame stack, register a `setjmp` snapshot, then wait on a condvar until released.
  - The main M waits for all workers to stop, then collects using existing frame-chain scanning plus each worker's `jmp_buf` and conservative roots (register dump + stack range), then releases workers.
  - When a worker heap crosses the threshold it posts a remote request; the main M collects that heap on its behalf in its allocation slow path by temporarily switching `pa_cur_m`.
  - Waiting for workers is bounded (~100ms); on timeout the collection is abandoned (fallback to the old behavior, no hang).
- Status: experimental and default off. It does collect while multiple vthreads are alive (`PYADAMAS_GC_STATS=1` shows mid-run collections), but stability is not acceptable: a sleep-only workload at M=4 crashed 3 of 4 runs (`PC=0` resume, stack smashing, timeout), root cause not located. Suspects: (1) incomplete C runtime frame/register root coverage for running VTs (conservative stack scan range/timing), (2) scheduler queue/timer interaction with GC scanning (missing temporary roots on the worker side), (3) VT lifetime and rq entry references during cross-M collection. The default path (env unset) is unchanged.

#### fd and network wait path

- The fd wait set is still a single process-global structure serviced by M0 (`vt_poll_ready`); network and fd blocking operations use `pa_vt_wait_fd`. This path is unchanged by per-M heaps and no-GIL.
- An earlier attempt to move polling to M0 and shorten the wait window was reverted because no deterministic reproducer existed (existing tests have very short fd waits); poll ownership rework is deferred to a safepoint/ownership protocol.

### Phase 3: shared heap and atomicization (optional)

Phase 3 is only needed if Phase 2 isolation proves insufficient.

- `rt_core` globals become atomics/locks (pools use per-M caches with a global lock fallback); cross-M heap references become legal.
- GC uses concurrent marking plus a write barrier; only the root snapshot and mark termination need a short pause (Go-style: all M stop at a safepoint for sub-millisecond, not a full stop-the-world). A more aggressive option is a read barrier (ZGC-style, no pause at all).
- Largest work item; an optional "truly like Go" path. Not started. Page tables currently remain global.

## Correctness model

### No GIL

- There is no global interpreter lock. For M>1, M OS threads run user code concurrently; M=1 keeps the zero-lock path.
- Safety rests on: per-M isolated heaps; the scalar-only cross-M contract (isolate mode); shared handles (channel/vthread) in the shared object table with atomic RC and locks; per-channel locks; the print lock; per-M run queues with scheduler locks; and cross-M free routing to the owner M.
- Non-isolated programs that share mutable heap objects across M are data races and outside the contract (Python semantics do not guarantee thread-safe containers). Isolate mode (`PYADAMAS_VT_ISOLATE=1`) is the enforceable concurrency contract.

### Per-M isolated heap

- `PaHeap` per M, indexed by TLS `pa_cur_m`, holds heap chain, GC accounting, and work buffer; M<=1 uses a single instance.
- Pools, stats, and diagnostics are TLS. Large diagnostic tables are lazily `calloc`ed per thread rather than static TLS (static TLS zero-initialization regressed `binary_trees` by +39% instructions).
- Page tables (`leaf_page_tab`, `rc_page_tab`) remain process-global single instances because module-level global roots, static/interned objects, and cross-M visible channel/vthread handles rely on a single index. Per-M index separation requires per-M GC root sets, a shared object table with two-level lookup, and a thread-safe cross-M channel protocol.
- Still-global codegen-referenced symbols: `pa_diag_rc_on`, `pa_rc_stats_on_fast`, `pa_gc_incr_mark_fast`, `gc_need_check` (startup env switches or global GC phase constants; move with per-M GC state), and `pa_gc_phase_fast` (GC phase flag).
- SysV x86-64 codegen uses initial-exec TLS `%fs:sym@tpoff` (one instruction); Win64 keeps `%rip` access and unchanged gate asm. Win32 (32-bit) has no vthread support.

### Cross-M objects and isolation

- Contract: cross-M only carries scalars (int/float/bool/None), channels, and vthread handles; channels carry int/float/bool elements in isolate mode.
- Compile time (`PYADAMAS_VT_ISOLATE=1`): typecheck rejects heap-valued `go` arguments with the offending type (for example `'list[int]'`), rejects str/unknown channel element types, and allows `unknown` static types (runtime guard covers them).
- Runtime guard: `pa_vt_spawn` walks closure-captured cells (`[code, n_caps, cell0..]`; each cell is a single-element list), allows channels and vthread handles, and rejects other heap values with `RuntimeError`. Zero overhead when the env is unset (cached `getenv` boolean).
- Shared object table: channel/vthread handles are placed in a global table selected by `pad`; `rc_index_has` checks the local table first, then the shared table; `idx_ctx_shared` is `_Thread_local`; the shared table is mutex-protected in concurrent mode; per-M tables are lock-free (owner-only access).
- Cross-M free routing: owner M is encoded in the RC header `pad` (`0..15` for per-M objects, `0xF000 | owner_m` for shared objects); the last reference released on a foreign M is posted to the owner's deferred-free queue and drained by the owner at allocation entry, vthread exit, or GC shutdown, with `pa_cur_m` temporarily switched to the owner. Shared objects also route to their owner M.
- Ownership stats (`PYADAMAS_VT_STATS=1`): `[vt-stats]` prints M/alloc/free/crossM. Current corpus shows crossM=0 (see Validation and metrics).
- Channels: buffered queue is a `PyAdamasList`; wait queue is FIFO. In concurrent mode, send/recv buffer and wait-queue operations take a per-channel mutex (unlock before blocking; no lock held after wake, avoiding recursive deadlock with same-M cooperative switching); `chan_destroy` takes the per-channel lock in concurrent mode.

### Scheduling and lifecycle

- M=1: one OS thread, dedicated scheduler stack, `PyAdamasList` run queue, static timer/fd poll arrays, zero locks.
- M>1: `PYADAMAS_VT_M` is 1-8; `vt_ensure` spawns N-1 workers; each M has a `PaVtM` accessed via `_Thread_local PaVtM*` (M0 static). Vthreads are pinned to `home_m`; per-M run queues `vt_m_rq[M]` each use `vt_q_lock`; rq entries hold references and are validated by `vt_rq_entry_sane()`; dead entries are discarded.
- Join waits for `finished` (set after finalization), not `state == VT_DEAD`; join enqueue and finished check share `vt_q_lock`; death-path join queue entries are extracted before `rq_push` to avoid self-deadlock.
- Drain: `vt_busy == 0`, per-M timers empty, and run queues empty; direct-resume only on M0; `vt_inflight` covers the pop-to-start window.
- Wakeup: idle M wait on condvar with 2ms timeout; `rq_push` broadcasts; idle timer wait uses condvar deadline = earliest timer.
- Shutdown: drain, concurrent-mode silent handshake (workers park at scheduler loop top), teardown heap/index, join workers.
- Output: recursive print lock in concurrent mode shared with uncaught exception printing; stdout line flush in `rt_math.c`.
- Exceptions: handler/exception context globals are `PA_MT_TLS`; glibc `__longjmp_chk` aborts on mmap stacks, so CMake disables `_FORTIFY_SOURCE` only for `rt_exc.c` (`-U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=0`).

### Stack management

- Each vthread has a 256KB default stack (`PYADAMAS_VT_STACK_KB`, 16..65536) plus a 4KB guard page: mmap/mprotect on Linux, VirtualAlloc/VirtualProtect on Windows. Stack depth is fixed; overflow hits the guard page and SIGSEGVs.
- Stack pool: freelist reuse, cap 256 blocks (~64MB virtual retained); excess blocks are unmapped. Pool operations are under `vt_pool_lock` because spawn (M0) and dying scheduler (worker M) can race.
- A stack is retired on the scheduler loop (same place as the scheduler reference release), never on the dying vthread's own stack; returning a stack on its own stack would unmap it before the swap executes.
- Drain semantics for unjoined vthreads are preserved; workers are not stopped before drain completes.
- ASan builds force M=1: ASan fiber switch annotations for worker stacks are not wired yet. `PYADAMAS_VT_NOPOOL=1` disables stack pool reuse for diagnostics.

### RC/GC interactions

- GC is per-M: each M collects only its own heap; no global stop-the-world; roots are its own stack/registers/vthread frames. Suspended stacks are scanned through the `vt_all` frame chain; per-M roots include its own `vt_current/vt_rq/vt_all`; `vt_all` insertion/removal is under `vt_q_lock` for GC root visibility.
- No-GIL gating: collection only on the main M when `vt_busy == 0` and `vt_all` contains only root; no async preemption; long-running vthreads defer GC.
- Cooperative GC preemption (`PYADAMAS_VT_GC_PREEMPT=1`, experimental default off) is described in Phase 2; unstable and not default.
- RC: shared objects use atomic RC in concurrent mode; M=1 stays non-atomic. Foreign-M last-reference release uses CAS and routes to the owner's deferred-free queue; `pa_rc_dec_heap_batch` degrades to per-item `dec`. Page tables stay global; per-M heap chains are safe with owner routing.
- TSan: 56 races reduced to 0 after TLS exception globals, per-M/atomic GC accounting, and `vt_all` locking.
- Phase 3 shared heap would need concurrent marking plus a write barrier and a safepoint short pause or a read barrier.

## Validation and metrics

### Test coverage

- M:N and vthread cases in `tests/run`: `mn_threads.py`, `mn_stress.py`, `mn_isolate_stress.py`, `mn_isolate_chan.py`, `mn_cross_m_free.py`, `mn_container_workers.py`, `vt_isolate_ok.py`, `vt_isolate_runtime_guard.py`, `vthread_green_threads.py`, `vthread_exit_drain.py`, `net_vthread.py`, `net_udp_vthread.py`, `vthread_drain_sleep.py`, `vthread_unwind_nested.py`.
- Isolation negative cases in `tests/fail`: `vt_isolate_heap_go.py`, `vt_isolate_chan_str.py` (`check` reports isolate-mode errors).
- Harness gating: `# pyadamas: vt-isolate`; the M:N gate includes the isolate workload at M=1/3/8 and M=1/8, `mn_skeleton`, `mn_stress`, and `vthread_exit_drain`.
- M=1 invariants: full suite, difftest, ASan, and benchmarks must be byte-identical (hard gate for every per-M change).

### Scheduling and correctness checks

- `mn_skeleton`: `PYADAMAS_VT_M=3` starts 3 threads with byte-identical output to M=1; `PYADAMAS_VT_TRACE=1` prints executing M ids and the gate asserts at least 2 distinct M; trace lines show 0 cases of M != `home_m`.
- `mn_isolate_stress`: 8 workers (`go worker(ch, w, n)`) compute integer sums (`(w+k)%13`) and return results through a buffered int channel; output is scheduling-order independent (always `960000`); M=1/3/8 outputs must match. Runs under `# pyadamas: vt-isolate`, exercising both compile-time bounds and the spawn runtime guard.
- `mn_stress`: channel/sleep/churn mixed stress; M=1/3/8 outputs match byte-for-byte; rewritten to isolate semantics (results via channel) to reduce reliance on shared mutable objects.
- `vthread_exit_drain`: unjoined vthread output order is a natural race at M>1; for this one case the gate compares sorted output (both ran, no deadlock), all other cases compare byte-for-byte.

| Check | Result |
|---|---|
| `mn_stress` default mode, M=8, parallel 2x2000 | 4000/4000 pass |
| `mn_stress` churn-amplified, forced concurrent, M=8 | 400/400 pass |
| `vthread_exit_drain` x300 (M=8) | 0 failures |
| isolate corpus x300 (M=8) | 0 failures |
| M:N gate matrix x20 (including `net_*`) | 0 failures |
| TSan race reports | 56 -> 0 |
| ASan targeted (`mn_isolate_chan` + concurrent M=4) | pass |
| Full ASan | 629 ran ok; 7 pre-existing ASan-only output diffs (float 487/488, tarfile 361/363/364, async_cancel, stdlib_c) reproduced before the change, no ASan reports |

### CPU scaling baseline

`tools/mn_cpu_scaling.sh`, 8 vthreads, best of 3 runs, Linux x86-64 Release, local machine:

| M | cpu_ms | sleep_ms | iso_ms | nogil_ms |
|---|---|---|---|---|
| 1 | 83 | 63 | 84 | 77 |
| 2 | 40 | 113 | 51 | 48 |
| 4 | 38 | 114 | 29 | 38 |
| 8 | 30 | 66 | 32 | 32 |

- `cpu_ms`: 8x spin 4M (CPU-bound); `sleep_ms`: 8x `sleep(50ms)`; `iso_ms`: isolate-mode scalar workload (8x 4M loop); `nogil_ms`: concurrent-mode run recorded while `PYADAMAS_VT_NO_GIL` was still a switch.
- `cpu_ms` at M=8 is 30ms vs 83ms at M=1 (~2.77x). Under the earlier GIL phase, `cpu_ms` was flat (82/72/80/70 ms for M=1/2/4/8).
- `sleep_ms` at M=1 already overlaps (8 x 50ms in ~58-65ms): vthread timer cooperation already achieves this; M does not improve it.
- After the same-M sleep timer wait fix, `sleep_ms` is 58/66/66/65 for M=1/2/4/8 (previously M=2/4 serialized two 50ms rounds at 113-114 ms).
- `iso_ms` and `nogil_ms` scale to about 2.4-2.6x at M=8; serial portions (process/thread startup, join, single-core turbo differences) keep it below 8x.

### External retest: 20k CPU-bound tasks

Isolate mode, no GIL, 20k concurrent CPU-bound tasks, 3 runs, median:

| M (OS threads) | 3 runs | Median | vs M=1 |
|---|---|---|---|
| 1 | 459 / 466 / 508 ms | 466 | 1x |
| 2 | 305 / 302 / 296 ms | 302 | 1.54x |
| 4 | 229 / 218 / 250 ms | 229 | 2.04x |
| 8 | 257 / 264 / 261 ms | 261 | 1.79x |

- Compared with the GIL phase (M=1 410ms, M=8 708ms, 75% slower), M=4 at 229ms is about 2x faster.
- M=8 is slightly slower than M=4 (hyperthreading/scheduling overhead); the current best point is M=4. Coroutine `await`-heavy scenarios are unaffected by M, as expected for I/O-bound work.
- Conclusion: true no-GIL parallelism holds under isolate semantics (value-type boundary plus owner-M routing); fully shared mutable heaps across M remain a data race and outside the contract.

### Per-M ownership statistics

`PYADAMAS_VT_STATS=1` (shutdown `[vt-stats]` table): `mn_stress` at M=8 shows M0 alloc 2667 / free 2597, M1-M7 each 1, crossM=0; allocation-heavy load (8 workers, each `len(str(i))` 2000 times) shows M0 2035, M1-M7 1991 each, crossM=0. Ownership tracking confirms ordinary objects are allocated and freed on the same M; shared objects should be routed to the owner M.

### Performance neutrality

- M=1 keeps the single-instance heap, non-atomic RC, and unchanged hot path. `--perf` baseline has warn=0 fail=0 on the M=1 path.
- Per-M heap access through `pa_heap()` adds one indirection; at introduction `wordfreq` measured +3.18% instructions (within warn threshold) while other benchmarks improved or stayed flat. A direct TLS pointer is a possible optimization.
- The GIL removal change touches runtime C only; the 12 benchmark assembly outputs are expected to remain byte-identical.

## Open issues and limitations

- Non-isolated shared mutable heap objects across M are a data race and outside the contract. `PYADAMAS_VT_ISOLATE=1` enforces the contract at compile time and at spawn; `unknown` static types are checked only at spawn.
- Page tables remain global. Per-M index separation requires per-M GC root sets, a shared object table with two-level lookup for static/interned strings and module globals, and a thread-safe cross-M channel protocol. Major GC runs only on the main M.
- GC runs only at quiescent points; long-running resident vthreads defer collection and grow memory. Cooperative GC preemption is experimental, default off, and unstable (sleep-only M=4 crashed 3 of 4 runs).
- The fd wait set is global and serviced by M0; poll ownership rework is deferred.
- ASan builds force M=1 because ASan fiber switch annotations for worker stacks are not wired yet; targeted M>1 ASan runs are manual.
- Generated code still directly references the process-global symbols listed above (`pa_diag_rc_on`, `pa_rc_stats_on_fast`, `pa_gc_incr_mark_fast`, `gc_need_check`, `pa_gc_phase_fast`).
- glibc fortify: `__longjmp_chk` validates against the OS thread stack and aborts on vthread mmap stacks; CMake disables `_FORTIFY_SOURCE` only for `rt_exc.c` (`-U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=0`), while the rest of the runtime keeps fortify.
- Windows: Win64 is supported (per-thread TLS via `PA_MT_TLS`; Win64 codegen symbols stay `%rip`); Win32 (32-bit) has no vthread support. See [../reference/targets.md](../reference/targets.md).
- M is capped at 8 (`PYADAMAS_VT_M=1..8`, `vt_m_rq[M]`, `g_heaps[16]`). External retest showed M=8 slightly slower than M=4.
- `PYADAMAS_VT_NOPOOL=1` diagnostic mode still showed a rare failure (1 in 200 at M=8) and is not a supported path.
- `PYADAMAS_HEAP_PER_M=0` with M>1 panics by design; M=1 single-instance heap is the performance path.
- Stack depth is fixed (default 256KB) and stack overflow hits the guard page with SIGSEGV and no recovery.
