# Virtual Threads

> Migration note: historic `runtime/rt_*.c` paths below refer to the pre-migration
> layout; current kernels live in `runtime/selfhost/*.py` and remaining C units in `runtime/`.: M=1 Cooperative Stackful Threads

PyAdamas virtual threads (vthreads) are cooperative stackful threads scheduled by a single OS thread (M=1). This document describes the model, the syntax and semantics slice, the context-switch asm and stack management, GC across suspended stacks, implementation pitfalls, the frontend slice, measured baseline numbers, and limitations.

Related documents: [mn-concurrency.md](mn-concurrency.md) (M>1 per-M heap no-GIL concurrency), [gc.md](gc.md) (garbage collection), [runtime.md](runtime.md) (runtime ABI and object layout), [../reference/targets.md](../reference/targets.md) (platform support matrix).

## Status

- M=1 is the default execution mode: one OS thread runs the scheduler and all vthreads with zero locks.
- M>1 (per-M isolated heaps, no GIL) is described in [mn-concurrency.md](mn-concurrency.md); the M=1 model here is the base layer.
- Implementation: `runtime/rt_vthread.c` (scheduler, switch asm, stacks, channels, GC hook), `src/lower/vthread.py` (lowering), and the frontend thin slice in parser/typecheck.
- Linux x86-64 and Win64 are both supported; see [../reference/targets.md](../reference/targets.md). Win64 uses `VirtualAlloc`/`VirtualProtect` guard pages, a Win64 asm variant, and per-thread TLS (`PA_MT_TLS`).

## Model

M=1 cooperative stackful virtual threads: one OS thread runs a scheduler plus all vthreads.

- **Colorless**: `go f(args)` spawns any ordinary function; the callee needs no annotation (not the async/await function-coloring model). Blocking primitives (channel send/recv, sleep, join) yield the scheduler inside the runtime, invisible to the call chain: an ordinary function can call a blocking operation without its caller knowing. This coexists with existing async/await and generators (`rt_gen.c` stackless state machines) without modifying them.
- **M=1 is how the prototype avoided the thread-safety mountain**: at prototype time, `rt_core.c` RC/GC/pools/temp_stack were single-threaded global state (119 static globals, zero atomics). Vthreads switch cooperatively rather than run in parallel, so those globals needed no changes, zero atomics, zero locks. M>1 is handled separately by per-M isolated heaps in [mn-concurrency.md](mn-concurrency.md).
- The design references Go runtime and libco stack switching; it does not use codon-style OpenMP data parallelism. Each vthread has a stack (default 256KB plus a 4KB `PROT_NONE` guard page at the bottom, pooled and reused). The switch asm saves/restores rsp, callee-saved registers, and rip. Generated code is frameless and uses `%rsp`-relative frames, so it runs transparently on any stack.

### Scheduler shape (libco-style dedicated context)

The main flow is the first vthread (root, on the OS main stack). A dedicated scheduler context (sched, separate stack, pure C loop) handles switching:

- Any vthread blocking (join/chan/sleep) enqueues itself on a wait queue and switches to sched.
- The sched loop pops the next runnable from the run queue and switches into it; when it blocks or dies, it switches back to sched.
- All vthread return points are the same sched context; there are no vthread-to-vthread resume chains. The first prototype used symmetric inline scheduling (each blocker ran the scheduler loop locally; the resumed vthread recorded a ret pointer), which formed cyclic ret chains: ping-pong peers pointed at each other's ctx, and when one died the other's ret pointed at a dead stack, causing "dead vthread resumed". The dedicated scheduler context eliminates these cycles structurally.
- The run queue is a `PyAdamasList` (borrowed pointers; each vthread holds a scheduler reference from spawn to death, keeping it alive). Sleep uses an intrusive timer chain; when sched is idle it nanosleeps until the earliest deadline, then wakes the batch.
- **Cooperative**: yield points exist only at runtime calls on statement boundaries. A pure scalar infinite loop starves all other vthreads; this is documented, and Go-style async preemption is future work.

### Per-vthread stack watermark globals

Switching is not only registers. The following globals are stack-watermark state and must be saved/loaded per vthread (`vt_save_globals` / `vt_load_globals` in `rt_vthread.c`):

| Global | Meaning |
|---|---|
| `pa_frame_top` | Frame record chain (GC precise roots + exception unwinding) |
| `handler_top` | setjmp handler chain |
| `pa_eh_depth` | Zero-cost try region depth |
| `temp_stack` / `temp_len` / `temp_cap` | Expression temporary value stack (one array per vthread) |
| `exc_node_top` / `exc_node_depth` | Exception context node chain |
| `exc_save_top` / `current_exc` / `current_exc_inst` / `pending_exc_args` / `pending_exc` | `except` block watermark |

The temp stack must be per vthread: `temp_len` can be nonzero when blocking inside a statement (`print(ch.recv(), ch.recv())`), so a shared array would overwrite entries. The root's temp array is the process-global one; ownership handoff on exit is covered in the pitfalls section. In the current implementation these globals are per-thread TLS (`PA_MT_TLS` / `PA_TEMP_TLS`) and still saved/restored per vthread; vthreads are pinned to one M, so TLS matches vthread pinning.

## Syntax and semantics slice

```python
h = go f(a, b)             # spawn any ordinary function, returns handle (vthread type)
join(h)                    # blocks and yields; exception escaping vthread re-raised here
ch = make_chan(int, cap)   # cap 0 = unbuffered handshake; element types int/float/str/unknown
ch.send(v)                 # blocks and yields when full or no peer
ch.recv()                  # blocks and yields when empty or no peer
sleep(ms)                  # milliseconds, blocks and yields (falls back to nanosleep without vthreads)
```

- **`go` is a soft keyword**: only `go NAME...` parses as a spawn expression; `go = 1`, `go()`, and `go[0]` keep `go` as an ordinary name. `go` works as an expression (`h = go f()`) or a bare statement (discarding the handle).
- **Spawned function restrictions** (compile-time errors): user-defined, known signature, not a generator/coroutine/asyncgen, no `*args`/`**kwargs`, no keyword arguments, arguments given explicitly (default value elision is not supported). Return value is discarded (Go semantics).
- **Channel semantics**: unbuffered means direct handoff (sender hands the value to an already-waiting receiver, transferring a reference); buffered means a FIFO queue (backed by `PyAdamasList`, reusing existing GC/ownership semantics). Wait queues wake FIFO (Go semantics; the first version used head insertion, which was LIFO and caught by a regression case). When full, the sender blocks and the value is parked on the sender's VT; when a receiver takes a buffered value, it moves the first waiting sender's parked value into the buffer and wakes that sender.
- **Element types**: int/bool/float as raw machine words (float uses its bit pattern; `ChanSendF`/`RecvF` use the i1f1 register group); str as a known heap reference; unknown via a registry probe (integer-safe). `send` takes ownership of one reference and `recv` hands out one reference, isomorphic to the container ownership discipline.
- **Exceptions**: an exception escaping a vthread is stored on the handle and re-raised at `join` (clone then re-raise; clone before releasing the wait reference so a dec cascade cannot free the exception body before it is read). Exceptions caught by the vthread's own `try`/`except` do not propagate. An unjoined dead vthread with an exception prints `pyadamas: uncaught <Type> in unjoined vthread <id>: <msg>` to stderr.
- **Exit semantics (differs from Go; the prototype chose determinism)**: when `main` returns it does not kill remaining vthreads; it drains them: runnable/sleeping vthreads run to completion, permanently blocked ones are abandoned (releasing their held state and returning stacks), and unjoined exceptions are printed. This makes output pinning with expect straightforward. Go's "main returns = exit" semantics is listed as an optional future switch.
- **Deadlock**: if all vthreads are blocked and there are no timers, the runtime panics with `panic: deadlock: all vthreads are blocked` (exit 1, same as Go).

## Switch asm and stacks

```
pa_vt_swap(from, to):           # SysV x86-64
  save rsp+8 / rbx / rbp / r12-r15 / return address -> from
  restore same group + rdi from to (new vthread's arg 0 = VT*)
  jmp *to.rip
  .cfi_undefined %rip           # stop traceback/unwinder from walking across stacks
```

- **sp stores rsp+8 (return address already popped)**: restore uses `jmp` rather than `ret`, so it does not pop the stack. Storing raw rsp would leave rsp 8 bytes lower after every restore and corrupt the caller frame (stack smashing, pitfall 1).
- **New stack**: `mmap(256KB+4KB)`, `mprotect` the bottom 4KB `PROT_NONE`; stack top is 16-aligned, `top-8` holds a fake return address (underflow panic stub), and `ctx.rip` is the trampoline. **Fixed stack depth**: overflow hits the guard page with SIGSEGV (no signal recovery; documented).
- **Stack pool**: freelist reuse, cap 256 blocks (~64MB virtual retained), excess blocks are unmapped. **Returning a stack must happen on the scheduler stack**: when the pool is full `vt_stack_retire` unmaps; returning on the dying vthread's own stack would fault before the swap executes (measured at 10k scale, pitfall 5).
- **Trampoline**: `pa_vt_body_invoke` (asm shell with CFI + catch-all LSDA) -> `pa_vt_invoke_inner` (C, setjmp fallback + `pa_call1` calling the wrapper closure) -> death finalization `vt_finish` (mark dead, wake joiner, clear frame chain, switch back to sched).
- **Win64 variant**: `pa_vt_swap` saves/restores the Win64 callee-saved set (`rbx`, `rbp`, `rdi`, `rsi`, `r12-r15`, `xmm6-xmm15`), passes `VT*` in `rcx`, and `pa_vt_body_invoke` is a plain call wrapper. Stacks use `VirtualAlloc`/`VirtualProtect` with a `PAGE_NOACCESS` guard page.

## GC across stacks

GC runs only between vthread slices (guaranteed by the single-threaded scheduler; an allocation-triggered synchronous GC happens in a runtime call on the current vthread, so the global watermarks are clean at switch points).

- **Running stack**: existing precise root scan (global root table + temp stack + frame chain `scan_mask` + setjmp registers), unchanged.
- **Suspended stacks**: `pa_vt_gc_scan` (called during `gc_collect` root scanning; major always scans it, minor uses the same gate as existing conservative roots) walks the `vt_all` chain. For each non-current, non-dead VT:
  1. **Frame chain precise scan**: `vt->frame_top` is the chain head saved at switch; frame records physically remain on the vthread's own stack (not retired). `pa_gc_scan_frames_from` (exported by `rt_core.c`, same logic as `gc_scan_frames`) scans the temp area by `scan_mask` and marks slot by slot. This is more precise than the original "stack base..saved sp word-by-word conservative probe": frame records already exist, so suspended stacks reuse them directly without falling back to conservative scanning. Precise CFI unwinding to find frames is therefore not required.
  2. **Temp stack scan**: per-VT array, word-by-word `pa_gc_mark_word`.
  3. **Callee-saved registers / fn closure / parked chan values**: stored in the VT payload; the VT is an RC OBJ, so the existing OBJ conservative scan covers them word by word (imprecision: a scalar word in the payload that happens to equal a live heap address is pinned, the same philosophy as `gc_conservative`; documented).
- **VT mutual pinning**: the `vt_all` chain is transitively marked through payload conservative scanning, so all VTs are visible to GC; lifetime still belongs to RC (scheduler reference + handle), so there are no leaks.
- **Channel contents**: the buffer is a `PyAdamasList` (LIST precise scan); waiting senders' parked values are in the VT payload (conservative scan); the chan itself is an RC OBJ. No new scanning logic.
- **Acceptance**: a case where a `list[str]` and a self-referential list are held only by a suspended vthread survive and remain correct after the main thread runs 40000 rounds of mixed table churn forcing multiple major GCs; ASan `detect_leaks=1` is clean. A C harness case covers a temp-stack-only reference surviving two major GCs.
- **exact-RC mode** (`pa_disable_unknown_index`): minor skips conservative roots like the existing convention (all references live in slots/temp/containers, so `rc > 0` probe means alive); major scans fully as usual.

## Pitfalls (all fixed)

1. **swap saving rsp instead of rsp+8**: `jmp` restore does not pop the return address, so rsp drops 8 bytes per restore and corrupts the caller canary. Store the post-pop sp.
2. **Symmetric inline scheduling cyclic ret chains**: see the Model section; the dedicated sched context removes the cycle.
3. **Ghost run queue entry after wake**: the wake side pushes the target with `rq_push`, but the target's `vt_block` loop returns directly on the woken check without removing itself from the queue; a later `rq_pop` pops the running/blocked self and self-switches. The woken return path uniformly calls `rq_discard(self)`; timer-expiry self-wake follows the same discipline.
4. **Root temp array double free**: the root's `temp_stack` is the process-global one; `vt_destroy(root)` frees it, then `pa_rc_shutdown` frees it again. On exit, adopt the current global into root and clear the global pointer; `RcShutdown` frees NULL.
5. **Unmapping the dying stack from itself**: when the pool is full, retire unmaps while `vt_finish` is still on its own stack, causing a fault in a 10k concurrent death wave. Stack return is deferred to the sched loop (same place as scheduler reference release).
6. **C harness `pa_gc_add_roots` convention**: the root table registers an array of slot addresses, not the slot address itself (same as `loop_ensure`). A harness that passed `&g_chan` as the array stored the value of `g_chan` (NULL), and GC dereferenced NULL. The runtime itself does not have this bug.
7. **ASan fiber switching**: `longjmp`/`_Unwind` on a vthread stack triggers `__asan_handle_no_return` warnings that pollute expected output. The switch wrapper adds `__sanitizer_start_switch_fiber`/`__sanitizer_finish_switch_fiber` annotations (only under `__SANITIZE_ADDRESS__`), with `finish(NULL)` at new stack entry. Warnings disappear and poisoning accounting stays correct.

Additional M>1 pitfalls (ghost rq entries, stack pool locking, join/finished ordering, cross-M RC, exception longjmp) are covered in [mn-concurrency.md](mn-concurrency.md).

## Frontend slice

- **ast**: `ExprKind::Go` + `GoExpr` (call subexpression); parser soft-keyword lookahead.
- **typecheck**: `TyKind::VThread` / `TyKind::Chan` (`sub[0]` = element type), factories `mk_vthread`/`mk_chan`, `type_name`/`join`/`assignable` family completed; `go` expression validates the callee shape; builtins `join`/`sleep`/`make_chan` (`make_chan`'s argument 0 is a type name, a compile-time special form not evaluated by value); chan method table `send`/`recv`.
- **lowering** (`src/lower/vthread.py`): `go f(a,b)` synthesizes a wrapper closure `__pa_go_N` (same shape as `build_lru_wrapper` / `build_partial_wrapper`): env cell = `[f, a, b]`, body reads the cells, calls `f`, and discards the return value (heap result `dec`, unknown result `dec_unknown`). `ClosureNew` + cell retain + `VtSpawn` (takes the closure reference, `rc_temp_take`). The wrapper closure is a real PyAdamas function, so ABI, frame records, and exception regions are handled by existing codegen; the runtime trampoline only needs a single-argument `pa_call1`.
- **chan send**: `retain_elem` then `ChanSend` (transfers one reference); float uses `ChanSendF`. **recv**: heap result `def_heap` (temp takes over), unknown result `RcTempUnknown` (probe onto the temp stack, integer-safe), scalar raw word.
- **entry exit**: the `is_entry` branch of `emit_return` inserts `VtShutdown` before `release_globals`.
- **cross-module signatures**: `VThread`/`Chan` are currently serialized as unknown (same convention as `Popen`/`datetime`).

## Measured baseline

Measured with a Debug compiler and `-O2` generated code on a Xeon Gold 6252 @ 2.10GHz in a container cpuset. These are baseline measurements, not a per-change log.

| Metric | Value | Method |
|---|---|---|
| Unbuffered handshake round trip | ~150-300 ns/round (load-sensitive) | 2 vthread ping-pong, 100k rounds; 2 switches + 2 chan ops per round; idle 152/155, loaded 291/399 |
| spawn+join | ~1.0 us/pair | empty function 20k times, stack pool reuse path (closure/cell allocation + 2 switches + RC teardown) |
| Buffered channel throughput | ~69 ns/item | cap 64, 300k int produce/consume |
| 10k concurrent blocked vthreads | RSS ~5.0 KB each (~49MB total) | shallow waiter (recv blocked), including VT struct + closure/cell + touched stack pages |
| 10k concurrent virtual memory | VSZ ~2.5 GB | 10k x (256KB stack + 4KB guard), mmap lazily touched |
| 10k wake/teardown RSS | ~14 MB | stacks returned to pool/unmapped; pool retains 256 blocks virtual |

Order-of-magnitude comparison: Go goroutine spawn is a few hundred ns and channel operations are on the order of a hundred ns, the same order as these numbers. The switch asm itself is ~20-50ns (7 stores + 8 loads + `jmp`); the rest is the scheduler C path, global watermark save/load, and chan ownership operations. The prototype did no perf profiling optimization.

**Memory accounting (10k concurrent)**: per vthread = VT struct ~330B + wrapper closure/cell ~200B + touched stack pages (shallow frame 1-2 pages, 4-8KB) + stack pool node. The 260KB virtual per vthread is an mmap reservation; RSS counts only touched pages. Deep recursion grows by touched pages up to the 256KB cap (guard page hard hit). `PYADAMAS_VT_STACK_KB` is adjustable (16..65536).

## Limitations

- **Cooperative starvation**: a pure scalar infinite loop never yields and starves all other vthreads. No async preemption.
- **M=1 has no multicore**: single OS thread, concurrency not parallelism; CPU-bound workloads get no speedup. M>1 is covered in [mn-concurrency.md](mn-concurrency.md).
- **Fixed stack depth**: 256KB default, overflow SIGSEGV via the guard page; no signal recovery or growth.
- **No select / no close / no O(1) buffered queue**: buffered FIFO uses `list take_at(0)`, which is O(n) (sufficient at prototype scale); when a chan is discarded, blocked peers wait forever (exit treats them as abandoned).
- **`go` shape restrictions**: see Syntax and semantics (no default elision/kwargs/varargs/generator/method).
- **Exception print timing**: unjoined exceptions print when the handle is released or at exit drain, not at death; after `join`, the exception is cloned and re-raised, and the original is released with the VT.
- **spawn/join inside an RC destructor cascade**: if a dec cascade on the scheduler stack runs user code that blocks, it re-enters the scheduler; the prototype does not support this (same boundary as asyncio) and documents it.
- **Cross-module handle/chan signatures**: serialized as unknown.
- **Conservative pinning**: the VT payload conservative scan may pin a scalar word that equals a heap address (same philosophy as the existing OBJ conservative scan); suspended-stack frame chain scanning itself is precise.
- **GC statistics**: `PYADAMAS_GC_STATS` split root statistics do not include the suspended-stack part (diagnostic undercount; correctness unaffected).
- **Windows**: Win64 is supported (VirtualAlloc guard pages, Win64 asm variant, per-thread TLS); see [../reference/targets.md](../reference/targets.md). Win32 (32-bit) has no vthread support.
- **ASan builds force M=1**: ASan fiber switch annotations for worker stacks are not wired yet (see [mn-concurrency.md](mn-concurrency.md)).

## Future work

1. **M>1 isolated heap**: per-M RC/GC/pools (or shared heap + atomicization), work-stealing scheduling. This was the original thread-safety mountain the prototype deliberately avoided; it is now implemented as per-M heaps with no GIL and an isolate contract, see [mn-concurrency.md](mn-concurrency.md).
2. **prange data parallelism**: orthogonal to vthreads (OpenMP-style), a separate project.
3. **select / chan close / timeout recv**: wait queues are already intrusive; multi-wait needs a VT linked on multiple queues with removal discipline.
4. **Async preemption**: signals + safepoints (statement boundaries already have watermark discipline, but heap pointers in registers need a spill protocol); the same deep pitfall as Go async preemption.
5. **Growable stacks**: segmented or copy stacks (morestack), requiring precise stack maps or full CFI.
6. **async rebase**: the existing asyncio event loop could be rebased onto the vthread scheduler (blocking primitives yield uniformly), eliminating async coloring; revisit once the colorless path is proven.
7. **CFI-based precise multi-stack GC**: the prototype uses frame chains and is already precise, so CFI unwinding to find frame records on suspended stacks is not required; if frame records are removed for performance, revisit the CFI route.
8. **Exit semantics switch**: Go-style main-returns-kills vs the current deterministic drain.

## Integration notes

- **Merge path**: `rt_vthread.c` is part of `PYADAMAS_RT_PARTS` (`rt.o` / `rt_asan.o` are synthesized automatically); frontend changes are additive (new `ExprKind`/`TyKind`/`RtFn` appended at enum tails, existing values do not shift). Existing corpus output is expected to be unchanged (difftest).
- **Zero-cost exception coexistence**: the trampoline catch-all LSDA is compatible with the existing personality/scheme G frame cleanup (verified at O0/O2/ASan); the personality treats typed catches as catch-all, which does not affect the trampoline.
- **Risk points**: (1) dec cascade re-entry on the scheduler stack; (2) GC scan cost for deep-stack vthreads grows linearly with frame count (10k deep-stack major GC not measured); (3) temp stack save/load performs 3 global writes per switch, with hot-path optimization potential; (4) stack pool cap of 256 blocks causes munmap/mmap churn under large death waves.
- **Performance neutrality**: modules that do not use `go`/`chan` emit no new runtime calls; the size effect of merging `rt_vthread.o` into `rt.o` was to be checked with abbench (not measured in the prototype).
- **Net and fd integration**: `runtime/rt_net.c` + `stdlib/sigs/net.pysig` provide 15 functions; fd is a plain int and adds no heap object. The scheduler has an fd poll set (`vt_poll_fds`/`vt_poll_vts`, max 1024): a vthread blocking on fd registers, and when the scheduler is idle it calls `poll(fds, timer_delta)` to wait for fds and timers together; ready events push the corresponding vthread onto the run queue. `pa_vt_wait_fd(fd, events, timeout_ms)` handles infinite waits (finite timeouts still use a 1ms polling fallback); `rt_net.c` blocking send/recv/accept/connect are switched to it.
- **M:N implications**: the event registration/completion paths are single-threaded scheduler data structures; with M>1 they must become per-M, or use a shared epoll + atomic run queue (work-stealing); each M needs independent RC/GC/pools/temp stack; cross-M allows only scalars/shared channels (channels need locking or per-M lock-free queues). These constraints shaped the M:N plan: first M OS threads = M independent VM heaps with scalar-only cross-M channels (fd wait centralized on M0), then optionally shared heap + atomicization; see [mn-concurrency.md](mn-concurrency.md).

## Validation

- End-to-end vthread cases (`tests/run/vthread_green_threads.py`, `tests/run/vthread_exit_drain.py`, `tests/run/vt_*.py`, `tests/run/net_vthread.py`, `tests/run/net_udp_vthread.py`, `tests/run/vthread_*.py`): O0/O2 byte-identical output; ASan + `detect_leaks=1` clean.
- C harness (prototype, not in the repo): spawn/join, unbuffered handshake, ping-pong, sleep ordering, join exception, suspended-stack temp sole reference across two major GCs, 1000 churn, nesting, drain, and deadlock panic; all pass and ASan clean.
- Full suite normal + ASan, difftest O0/O2, and size checks are covered by the project gate; M>1 validation is in [mn-concurrency.md](mn-concurrency.md).
