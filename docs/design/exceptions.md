# Zero-Cost Exceptions

PyAdamas uses table-driven unwinding (Itanium LSDA plus a custom personality
routine, `pa_personality`) as the default exception path for eligible `try`
blocks on SysV x86-64. A protected `try` pays nothing on the non-throwing path;
the unwinder runs only when an exception is raised. Win64 and several semantic
cases permanently keep the setjmp/longjmp fallback. This document records the
design, the LSDA format measured against GCC, the personality contract, the
hard constraints found by experiment, the Z1-Z5 implementation scope, and the
current platform behavior.

Related documents: [runtime.md](runtime.md) (runtime ABI, exception objects,
and function table), [architecture.md](architecture.md) (compiler pipeline),
[../reference/targets.md](../reference/targets.md) (platform support matrix),
[../reference/compatibility.md](../reference/compatibility.md) (documented
semantic gaps).

## Status and scope

- Z1-Z5 are complete. Table-driven unwinding is the default path for eligible
  `try` blocks in non-suspendable functions; covered functions emit no
  `_setjmp`, `pa_handler_push`, or `pa_handler_leave` for those regions.
- The goal is zero runtime overhead on the non-throwing path of `try`; only a
  throw enters table-driven unwinding.
- Fallback to setjmp/longjmp is selected per `try` by shape in
  `try_is_zero_cost` (`src/lower/exc.py`), not by a whole-program switch. The
  earlier C++-era `--no-zero-cost-exc` switch is not accepted by the current
  self-hosted CLI.
- Permanently excluded from the zero-cost path (design fallback, not
  transitional): generators/coroutines/async generators, `try` blocks
  containing `with`, rich exception instances, multi-argument or starred
  raises, `try` shapes not collected by the lowering, and Win64.
- Exception objects, type matching, and the handler record stack remain owned
  by the runtime kernels (`runtime/selfhost/`, plus C glue in `runtime/rt_eh.c` and
`runtime/rt_personality.c`); pre-migration `rt_exc.c` references below are
historical paths. This document covers the unwinding mechanism; object
  layout and the runtime function table are in [runtime.md](runtime.md).

## Historical starting point: setjmp/longjmp

Before the table-driven path, every `try` entry emitted a setjmp/longjmp
sequence:

```asm
call pa_handler_push      # push a handler record
call _setjmp              # non-local jump target
...
call pa_handler_leave     # pop the record
```

The cost was paid on every `try` entry. Measured per iteration:

| Case | Per-iteration overhead |
|---|---|
| Raw `setjmp` (glibc saves the signal mask) | 122 ns |
| `_setjmp` | 13 ns |
| `_setjmp` plus a handler-record free list | **6 ns** |

The target was to remove that cost from the non-throwing path entirely, using
table-driven unwinding only on a throw.

Prerequisites already present at the start:

- **`.eh_frame` was already generated**: every function had CFI directives
  (`.cfi_startproc` / `.cfi_def_cfa_offset` / `.cfi_offset` and so on), so the
  libgcc unwinder could already walk generated frames.
- **libgcc `_Unwind_*` was already available**: the runtime already used
  `_Unwind_Backtrace` in five places.
- Measured in generated programs: `.eh_frame` had 789 FDEs, `libgcc_s.so.1`
  was linked, disassembly had 55 `call _setjmp` sites, and there was no
  `.gcc_except_table` at all. The unwinding information was present, only the
  tables were missing.

Only three pieces were missing: the LSDA table, the personality routine, and
throwing through `_Unwind_RaiseException`.

## LSDA format measured with GCC

The authoritative byte-level data is in
[`tools/lsda_ref/FINDINGS.md`](../../tools/lsda_ref/FINDINGS.md), measured with
gcc 14.2 / binutils 2.44; re-run the assertions with
`bash tools/lsda_ref/check.sh`. The cross-check of the emitted bytes is in
[`tools/lsda_ref/CROSSCHECK_M2.md`](../../tools/lsda_ref/CROSSCHECK_M2.md).

### Function-level directives

```asm
    .cfi_personality 0x9b, DW.ref.pa_personality
    .cfi_lsda 0x1b, .LLSDA0
```

- `0x9b` = `DW_EH_PE_indirect | DW_EH_PE_pcrel | DW_EH_PE_sdata4`
  (`0x80 | 0x10 | 0x0b`).
- `0x1b` = `DW_EH_PE_pcrel | DW_EH_PE_sdata4` (`0x10 | 0x0b`).
- Correction: an earlier draft called this `udata4`. `sdata4` is `0x0b`;
  `udata4` is `0x03`; `0x0f` is not a legal combination.
- `0x9b` must be followed by an 8-byte pointer slot (`DW.ref.*`), not the
  function body:

```asm
    .section .data.rel.local,"aw",@progbits
    .align 8
DW.ref.pa_personality:
    .quad pa_personality
```

- Measured pitfall: `.cfi_personality 0x9b, pa_personality` (a direct function
  symbol, omitting the DW.ref slot) assembles and links without error, but
  segfaults at runtime.
- A personality in the same link unit can use `0x1b` directly (works for PIE
  and non-PIE) and omit DW.ref. Pointing `0x1b` at a shared-library symbol
  (such as `__gxx_personality_v0`) is rejected by `ld` for PIE:
  `relocation R_X86_64_PC32 against symbol ... can not be used when making a
  PIE object`. `pa_personality` is statically linked into the same executable,
  so `0x1b` worked in Z1; the current emitter uses the GCC-compatible `0x9b`
  plus `DW.ref.pa_personality` form.

### Protected-range markers

```asm
.LEHB0:                    # Exception Handler Begin
    call maybe_throw
.LEHE0:                    # Exception Handler End
```

These labels delimit which PCs are inside the protected range; lowering maps
them to the start and end of `try.body`. In the call-site table, measured
`start` is `.LEHB0 - function start` and `length` is `.LEHE0 - .LEHB0`.

### Catch-all form (GCC byte-identical, 20 bytes)

```text
ff 9b 11 01 08 04 05 13 01 1b 05 00 00 01 00 00 00 00 00 00
```

| Offset | Bytes | Field |
|---|---|---|
| 0x00 | `ff` | lpstart_encoding = omit (LPStart is the FDE region start, i.e. function start) |
| 0x01 | `9b` | ttype_encoding = indirect / pcrel / sdata4 |
| 0x02 | `11` | ttype_table_offset (uleb128), points to the end of the TType table |
| 0x03 | `01` | call_site_encoding = uleb128 |
| 0x04 | `08` | call_site_table_length = 8 bytes |
| 0x05 | `04 05 13 01` | call-site[1]: start=0x4, len=0x5, landing_pad=0x13, action=1 |
| 0x09 | `1b 05 00 00` | call-site[2]: start=0x1b, len=0x5, landing_pad=0, action=0 (no landing pad in this range) |
| 0x0d | `01 00` | action[1] = (filter=1, next=0), two SLEB128 values |
| 0x0f | `00` | `.align 4` padding (not part of any table; do not decode as a record) |
| 0x10 | `00 00 00 00` | TType[1] = null `type_info*` => catch(...); no relocation |

The second call-site record covers a possibly-throwing call inside the landing
pad (the `_Unwind_Resume` range in GCC's output) and sets `landing_pad=0` so
the unwinder passes through it.

### Z1 private form and cleanup-only form

The Z1 fixtures originally used this 12-byte form:

```text
ff ff 01 04 08 0e 1d 01 00 00 00 00
```

`ttype_encoding = 0xff` (omit, so the TType table offset field disappears
entirely) makes the header "2 bytes + 1 uleb128". A call-site action index of
`01` meant "this frame is a handler"; `00` meant "cleanup only". This form
needs no TType table and no relocations, and is parsed by our own personality.

It is **not** an ABI catch-all. With the real `__gxx_personality_v0`,
`ttype_enc=0xff` plus action record `(filter=0, next=0)` is treated as
cleanup: the landing pad runs once and the exception continues outward. With
`filter=1` and no TType table, phase 1 aborts (SIGABRT). Form B's correct
description is therefore "ABI-legal byte container with project-private handler
semantics", not C++ interop. From Z2 on, the compiler always emits form A; the
Z1 fixtures were upgraded to form A. Details are in
[`tools/lsda_ref/CROSSCHECK_M2.md`](../../tools/lsda_ref/CROSSCHECK_M2.md).

A pure cleanup range has no action record and no TType table; GCC emits 12
bytes for that shape:

```text
ff ff 01 08 05 05 0c 00 1c 05 00 00
```

The header is 2 bytes plus one uleb128 (call-site table length), both call-site
entries have `action=0`, and there is no action table and no TType table.

### Handler versus cleanup classification

The ABI criterion is the `filter` field of the action record:

- `filter > 0` is a handler, pointing to TType entry `filter` (a null entry
  means catch-all);
- `filter == 0` is cleanup;
- `filter < 0` is an exception specification.

The fourth call-site field is only a switch for "is there an action record":
`0` means the range has no action record (equivalent to cleanup); non-zero is
a 1-based byte offset into the action table, not a record index. With 2-byte
`(filter=1, next=0)` records, the offsets are 1, 3, 5, and so on. The two
layers must be kept separate; an earlier draft mixed them.

### Four easiest mistakes (all were hit)

1. **The catch-all type table cannot be omitted** (for the GCC-compatible form
   A). Catch-all is action `filter > 0` plus one **null** TType entry;
   `filter == 0` is cleanup. The earlier claim that the type table could
   degrade to empty was wrong: omitting the type table and using the
   libstdc++ personality turns catch into cleanup and the exception is never
   caught. The private form B works only because it uses our own personality.
2. **The action table is not a count plus entries**; each record is two
   SLEB128 values `(filter, next)`.
3. **The TType table is reverse-indexed**: the offset points to the end of the
   table, and entry `i` is at `ttype_end - i * 4`.
4. **A null entry and a real entry both dump as 0**: `readelf -x` and
   `objdump -s` cannot distinguish them. Check whether
   `.rela.gcc_except_table` has a corresponding relocation.

Additional measured pitfalls:

- `.cfi_personality 0x9b` requires the DW.ref pointer slot; GAS does not emit
  it automatically.
- An invalid encoding byte `0xfe` is structurally invalid, not merely a
  different meaning: the TType offset field reappears and consumes the
  following call-site encoding byte, misaligning the header.
- A PC completely outside the call-site table makes the GCC personality
  terminate; our personality explicitly returns `_URC_CONTINUE_UNWIND` for
  uncovered PCs, and any possibly-throwing call in a landing pad still needs a
  covering call-site record (see hard constraints).

## Personality routine contract

```c
_Unwind_Reason_Code personality(int version, _Unwind_Action actions,
                                uint64_t ex_class, struct _Unwind_Exception* exc,
                                struct _Unwind_Context* ctx);
```

Three return codes are required (an earlier draft omitted the third):

| Return code | When |
|---|---|
| `_URC_CONTINUE_UNWIND` | PC outside protected ranges / range has no landing pad / phase 2 has not reached this frame / `_UA_FORCE_UNWIND` / cleanup or exception-spec frame in phase 1 |
| `_URC_HANDLER_FOUND` | **phase 1**, PC in a range with an action record and `filter > 0` (the current personality does not match exception types; typed catches behave as catch-all) |
| `_URC_INSTALL_CONTEXT` | **phase 2** for a handler frame (`actions & _UA_HANDLER_FRAME`) or a cleanup frame, after installing the context so the unwinder jumps to the landing pad |

In phase 2, when the handler frame is reached:

```c
_Unwind_SetGR(ctx, 0, (uintptr_t)exc);
_Unwind_SetGR(ctx, 1, 0);
_Unwind_SetIP(ctx, (uintptr_t)lp);
return _URC_INSTALL_CONTEXT;
```

**`_UA_FORCE_UNWIND` must only continue and must never call `_Unwind_SetIP`.**
The runtime traceback uses `_Unwind_Backtrace`, which internally performs a
FORCE_UNWIND pass. If the personality installed a context under FORCE_UNWIND,
the traceback would crash or jump to a landing pad and execute user code. Z1
asserts that `_Unwind_SetIP` is called zero times on this path.

Current implementation details (`runtime/rt_personality.c`):

- `version != 1` returns `_URC_FATAL_PHASE1_ERROR`.
- A frame without an LSDA continues unwinding.
- The lookup PC is adjusted with `_Unwind_GetIPInfo`: `before_insn ? ip : ip - 1`,
  so a call at the end of a protected range still matches `[start, start + len)`.
- `LPStart` defaults to `_Unwind_GetRegionStart` when the lpstart encoding is
  `0xff`. Call-site `start`/`length` are relative to the function start and
  `landing_pad` is relative to `LPStart`; `landing_pad == 0` means the covered
  range has no landing pad.
- Call-site entries are sorted by `start`; the scan stops early when past the
  PC. The action table follows the call-site table immediately.
- Raw encoded value `0` skips pcrel/funcrel/indirect adjustment, matching
  libgcc, so a null TType catch-all entry decodes to 0.
- `filter == 0` is cleanup; `filter < 0` is an exception spec (unsupported,
  continues unwinding); `filter > 0` is a handler after validating its TType
  entry. Malformed tables return `_URC_FATAL_PHASE1_ERROR` and record
  `pa_personality_last_error` (`PA_LSDA_ERR_ENCODING`, `TRUNCATED`, `OVERFLOW`,
  `NO_LSDA`, `ACTION`, `TTYPE`).
- A hook `pa_personality_frame_hook(ex_class, _Unwind_GetCFA(ctx))` is called
  in phase 2 for `_UA_HANDLER_FRAME` **before** installing the landing pad;
  `runtime/rt_eh.c` installs it by constructor. The personality file is
  self-contained (only `<unwind.h>`, `<stdint.h>`, `<stddef.h>`) and compiles
  standalone for the Z1 fixtures; `PA_PERSONALITY_TRACE` enables counters and
  per-frame logging.
- Releasing heap references in skipped frames was already implemented by
  `pa_frame_unwind`; the table-driven path reuses the same frame-record rules
  through plan G (see below).

## Hard constraints found by experiment

These were measured in Z1/Z2 and must be respected by codegen.

1. **Landing-pad entry `%rsp` equals the value before the `call` at the throw
   site** (the normal function-body rsp), **not the CFA and not the function
   entry rsp**. The landing pad's return path can therefore copy the normal
   epilogue. Getting this wrong shows up as an infinite loop: the landing
   pad's `ret` jumps back to itself.
2. **The landing pad must lie inside the `.cfi_endproc` FDE range**, and the
   CFI in the landing-pad region must describe the landing-pad entry state.
   Otherwise `_Unwind_Resume` from the landing pad cannot find an FDE in
   libgcc and the process exits with **SIGABRT(134) and no error output**.
   Every function emits its landing pad between `.cfi_startproc` and
   `.cfi_endproc`, which satisfies this naturally; moving the landing pad to
   another section or emitting it after `.cfi_endproc` breaks it.
3. The compiler's CFI state at protected call sites is consistent, and the
   landing-pad entry state can reuse the same description; keep this pinned
   with an assembly/CFI baseline.
4. **If a cleanup landing pad calls a function that can throw** (a destructor
   or user code), it needs a call-site record covering the landing-pad region.
   Without it, the standard personality hits `found_terminate` during
   `_Unwind_Resume` and calls terminate (reproduced with the Z1 cleanup
   fixture). The current Z2 convention is that a landing pad only calls
   non-throwing runtime functions.
5. **Plan G frame cleanup (`_Unwind_GetCFA` semantics)**: in phase 2, the CFA
   the personality receives is the handler frame's call-site rsp, equal to the
   direct callee's CFA, not the handler frame's own DWARF CFA. Therefore
   `pa_frame_unwind_to_cfa(target_cfa)` stops with `cfa <= target_cfa`,
   releasing every frame strictly deeper than the handler frame and keeping
   the handler frame's own record. **Cleanup must not be moved into the
   landing pad**: the first call at landing-pad entry overwrites the most
   recently skipped frame's record (measured: 5/5 words overwritten). The
   `PyAdamasFrame` record header has 6 words (`prev`, `n`, `scan_base`,
   `scan_words`, `scan_mask`, `cfa`, then `slots[]`; `sizeof` measured 48B
   without slots). Slot flags: bit 0 means the slot may be non-heap (release
   with `pa_rc_dec_unknown`), bit 1 means a borrowed reference scanned only by
   GC (skipped by exception unwinding). Re-entrant unwinding during frame
   release panics.
6. **Foreign exceptions**: `pa_eh_land` panics when a landing pad receives a
   foreign exception (`exception_class != PA_EH_EXC_CLASS`), because Z2 only
   supports PyAdamas exceptions. `PaEhExc` must place `_Unwind_Exception` at
   offset 0 with 16-byte alignment and carries a magic word.

## Phased implementation (Z1-Z5)

| Phase | Content | Acceptance |
|---|---|---|
| **Z1** | Personality routine plus hand-written assembly with an LSDA, end-to-end, not yet connected to the compiler (`runtime/rt_personality.c`, `tests/exc/z1_rt/`). Z1.5 upgraded the fixtures to the GCC-identical 20-byte catch-all LSDA and cross-checked them with the real `__gxx_personality_v0`. | Raise reaches the landing pad; two-phase order, negative cases, and FORCE_UNWIND all covered; PIE and non-PIE link modes |
| **Z2** | Compiler emits `.cfi_personality` / `.cfi_lsda` / `.gcc_except_table` for non-suspendable functions; `runtime/rt_eh.c` glue and plan G frame cleanup (`tests/exc/z2_codegen/`). | Output matches each case's expect block; emitted assembly carries LSDA markers (personality/LSDA/table, header `ff 9b`); zero-cost try shapes have no `_setjmp` / `pa_handler_push` (mixed files fall back per try shape) |
| **Z3** | Typed exception dispatch works for multi-handler and typed `except`; covered functions have zero `_setjmp` sites. See the design note below: the personality stays catch-all and dispatch happens in the landing pad with `pa_eh_rethrow` restarting phase 1. | Multi-handler / typed catch dispatch matches CPython; no `_setjmp` in covered functions |
| **Z4** | Nested `try`, `finally`, early exits, and `try-else` (`tests/exc/z2_codegen/`). `finally` copies are inlined; `with`, rich exception instances, and multi-arg raises stay on setjmp. | Shape matrix in `tests/exc/z2_codegen/` passes; stdout matches the expect blocks and LSDA/executable assertions hold |
| **Z5** | Table-driven unwinding becomes the default path; non-suspendable functions no longer emit `HandlerPush` / `Setjmp` / `HandlerLeave`, and suspendable functions keep setjmp permanently. | Full-corpus `_setjmp` occurrences dropped from 670 to 361 (measured when Z5 landed); fallback is now per-try by shape |

### Z2 scope narrowing (measured conclusions)

1. **Only non-suspendable functions** (no `yield` / `await`). Generators,
   coroutines, and async generators have five C-level setjmp fallbacks
   (`rt_gen.c` x3, `rt_async.c`, `rt_agen.c`) that cannot catch `_Unwind`
   exceptions. Keeping setjmp for them is an allowed and recommended
   degradation, not a transitional state. Unifying them would first require
   saving an `_Unwind_Context` snapshot in the resume frame, which is a
   different order of engineering.
2. **Do not migrate `with` together**: `with` can suppress an exception
   (`__exit__` returns True), so it is not pure cleanup. It must stay on the
   setjmp path; mixing `with` with `_Unwind` was measured not to call
   `__exit__`. A `try` containing `with` is excluded by `zc_bad_one` in
   `src/lower/exc.py`.
3. **Catch-all single-layer `try` first**: before type dispatch exists, only
   catch-all guarantees that catching in the inner frame is correct. Z4 later
   widened the accepted shapes to nested `try`, `finally`, early exits, and
   `try-else`.
4. **Early exits across finally protection** (`return` / `break` / `continue`
   when lexically inside a finally-protected region, tracked by `pf`) are
   excluded: the inline finally copy would be placed outside the LSDA.
5. **Rich exception instances** (custom exceptions with fields/methods) and
   **multi-argument or starred raises** have no `_Unwind` variant, so their
   containing `try` stays on setjmp.

### Z3 design change: dispatch in the landing pad

The earlier plan was to put exception type filtering in the personality's
phase 1 and let the landing pad only dispatch. A related early plan let the
landing pad jump to the existing except-dispatch block and call
`pa_exc_matches`; that fails on multi-level `try`: the unwinder searches for a
handler once in phase 1. Once it installs context into an inner landing pad,
if the type does not match and the landing pad calls `_Unwind_Resume`, the
unwinder only continues cleanup and does not re-select an outer handler; it
unwinds to the end and terminates.

The shipped implementation keeps the LSDA in catch-all form (TType[1] is a
4-byte zero with no relocation, action `(filter=1, next=0)`) and does type
dispatch in the landing pad, using the same code as the setjmp path
(`pa_exc_matches` -> `pa_exc_accept*` -> `pa_exc_done`). When no handler
matches, `pa_eh_rethrow` rethrows the same exception and restarts phase 1, so
an outer handler can be selected. This is the fallback approach from the
original plan (one full search per layer, boundaries verified by the
`rethrow_to_outer` / `typed_and_bare` cases). The personality therefore only
decides handler versus cleanup, and the `TType` table carries a single null
entry; the cost is that typed catches cannot be distinguished by a standard
C++ personality and C++ exception interop is not available.

## Known difficulties

1. **Generator/coroutine suspension and resume**: the setjmp implementation
   uses `pa_handler_suspend` to detach the handler record from the global
   stack and re-arms it with a new `setjmp` on resume. Table-driven unwinding
   has no handler stack, and the unwinder context becomes invalid across
   suspension. Decision: generators, coroutines, and async generators
   permanently keep the setjmp path (the five C-level fallbacks cannot catch
   `_Unwind`); unification is out of scope until resume frames can save an
   `_Unwind_Context` snapshot.
2. **Win64 target**: COFF has no `.gcc_except_table`; Windows uses SEH
   (`.pdata` / `.xdata` + `.seh_handler`). The two targets have different
   exception mechanisms, and `TargetABI` would need another layer of
   exception-model abstraction. The current decision is not to implement both
   together: Win64 keeps the setjmp fallback.
3. **`finally` and `with`**: they are not catch handlers but cleanup, requiring
   code to run per frame during `_UA_CLEANUP_PHASE` (two-phase unwinding).
   `with` can also suppress an exception and must remain on the setjmp path.
   Cleanup frames appear in the call-site table with `action=0`; the current
   lowering emits two inline copies of `finally` and runs cleanup in the
   landing pad.
4. **Rich exception instances and multi-argument raises**: there is no
   `_Unwind` version of those construction paths, so the containing `try` is
   excluded.
5. **Early exits across finally protection**: excluded because the inline
   finally copy would fall outside the LSDA.
6. **C++ exception interop**: the LSDA carries no type table or filter
   semantics beyond catch-all, there is no `__cxa_exception` /
   `handlerCount` protocol, and foreign exceptions landing on a PyAdamas
   landing pad panic. `cimport` interop with C++ exceptions would require
   extending both the emitted LSDA and the personality.

## Current platform behavior

### SysV x86-64 (Linux)

- `TargetABI.gnu_cfi == 1`; eligible `try` blocks in non-suspendable functions
  use the table-driven path by default.
- Codegen emits `.cfi_personality 0x9b, DW.ref.pa_personality`,
  `.cfi_lsda 0x1b, .LLSDA<N>`, and a `.gcc_except_table` section in catch-all
  form (`ttype=0x9b`, a 4-byte zero TType entry with no relocation, action
  `(filter=1, next=0)`). `DW.ref.pa_personality` is emitted once per
  translation unit in `.data.rel.local`. The linker layout script keeps
  `.gcc_except_table` after `.text`, and linking passes `-Wl,--eh-frame-hdr`.
- All throw sites funnel into `exc_longjmp()` (including runtime
  `pa_raise_c`). It checks `pa_eh_depth`: generated code calls `pa_eh_enter` /
  `pa_eh_leave` inside zero-cost try regions, and the counter supports
  nesting. When `pa_eh_depth > 0`, the throw uses `pa_eh_throw` plus libgcc
  unwinding; when it is `0`, it uses `pa_frame_unwind(handler_top->frame)` plus
  `_longjmp`. When nobody catches, both paths print an uncaught traceback and
  call `exit(1)`.
- **Direct raise jump (opt-in)**: within a zero-cost `try` in the same frame,
  `raise C(...)`, `raise ValueError("x")`, and `raise C` can skip the unwinder
  and jump directly to that try's `try.land.direct` (skipping `EhLandingPad` and
  `pa_eh_land`). Implemented in `src/opt/exc.py` (right after inlining, using
  block-layout range criteria) plus a second lowering entry. It is gated by
  `PYADAMAS_EXC_DIRECT`, default off; with the gate off, generated code is
  byte-identical. It covers only explicit/value raises with a single handler,
  no `finally`, and no `raise ... from` real cause; a bare `raise` in a
  zero-cost region becomes `pa_eh_reraise` and still goes through the unwinder.
  Measured with 100k real throws: excbench 224 -> 38 ms, value raise
  235 -> 51 ms.
- **Uncaught traceback**: `_Unwind_Backtrace` walks `.eh_frame` and queries the
  codegen-registered PC table to print a function-level
  `Traceback (most recent call last)` followed by
  `pyadamas: uncaught <type>: <message>` and `exit(1)`. Line numbers are the
  real throw-site line; the frame count is affected by `-O2` inlining
  (logical frames are not implemented).
- **Exception objects and ownership**: `PyAdamasException` (`{type, message,
  cause, trace, phys, phys_extra, handler_cfa}`, `sizeof` measured 56B), the
  trace chain, and the unwind wrapper `PaEhExc` (freed by `exception_cleanup`)
  are all **malloc'ed, not RC/GC**. Side payloads on exceptions are RC objects
  registered as GC roots: `pending_exc_args` and `current_exc_inst` are
  registered by slot address in `exc_root_slots` (`exc_gc_roots_ensure` in
  `runtime/rt_exc.c`), so a major collection between raise and accept cannot
  clear them. `PyAdamasExcValue` (the object bound by `except as e`, kind
  `OBJ_EXCVALUE`, `sizeof` 56B) is a normal RC/GC object.

### Win64 (x86-64)

- `TargetABI.gnu_cfi == 0`; `try_is_zero_cost` returns 0 when
  `m.options.win64 == 1`. No `.gcc_except_table` is emitted, and all `try`
  blocks use the setjmp fallback.
- Generated code calls `pa_win_setjmp` / `pa_win_longjmp`, custom assembly in
  `runtime/rt_exc.c`, because the msvcrt `longjmp` runs SEH unwinding that
  fails over generated functions lacking `.pdata` / `.xdata`. The custom
  routines save only GPRs, rsp, and the return address; `xmm6`-`xmm15` are
  intentionally omitted (documented in the runtime source).
- For an uncaught exception, the traceback handler CFA is queried through SEH
  `_Unwind_Backtrace` (`pa_handler_cfa_cb` in `runtime/rt_debug.c`) when a
  handler has no frame record. This is the Win64-specific part of the traceback
  path; see [../reference/targets.md](../reference/targets.md).
- `runtime/rt_eh.c` compiles on all platforms, but table-driven codegen is
  emitted only for `gnu_cfi` targets, so `pa_eh_throw` / landing pads are not
  used on Win64.

## Runtime integration

| Layer | File | Responsibility |
|---|---|---|
| Lowering | `src/lower/exc.py` | `try_is_zero_cost` / `zc_bad_one` shape gates; `gen_try_zc`; emits `EhBegin` / `EhEnd` / `EhLandingPad`, two inline `finally` copies, and the gated `try.land.direct` second entry; `f.zc_depth` selects `pa_eh_*` raise entries |
| Optimizer | `src/opt/exc.py` | Direct raise jump after inlining (gated by `PYADAMAS_EXC_DIRECT`); `src/opt/jump.py` scans `eh.*` directly; O2 passes skip functions containing zero-cost EH regions |
| Backend | `src/backend/asm.py` | `eh_plan_split` pairs begin/end/landing-pad marks into innermost intervals; `emit_eh_rows` emits `.gcc_except_table` LSDA rows; `emit_eh_tables` emits the per-TU `DW.ref.pa_personality` slot; `src/backend/abi.py` defines `gnu_cfi` |
| Personality | `runtime/rt_personality.c` | Self-contained LSDA decoder and ABI semantics: phase 1 handler/cleanup classification, phase 2 context install, decode error codes, optional trace counters, frame-cleanup hook |
| Glue | `runtime/rt_eh.c` | `PaEhExc` wrapper; `pa_eh_throw`, `pa_eh_landing`, `pa_eh_land`, `pa_eh_done`, `pa_eh_rethrow`, prep entries `pa_eh_raise_prep*`, `pa_eh_raise`, `pa_eh_raise_value_from`, `pa_eh_reraise`; `pa_frame_unwind_to_cfa` (plan G); phase-2 hook; TLS unwind state; GC marking of side payloads |
| Exception core | `runtime/rt_exc.c` | Exception objects, type matching, handler record stack, setjmp path, shared exception globals, `pa_eh_depth` / `pa_eh_enter` / `pa_eh_leave`, uncaught printing, Win64 setjmp/longjmp |
| Traceback | `runtime/rt_debug.c` | `_Unwind_Backtrace` frame walk and PC table lookup; Win64 SEH handler CFA query |
| Fixtures | `tests/exc/` | `z1_rt/` (hand-written assembly, personality contract, FORCE_UNWIND, negative LSDA cases, `__gxx_personality_v0` cross-check, PIE and non-PIE), `z2_codegen/` (zero-cost `try` shape matrix; LSDA shape, executable `.gcc_except_table`/zPLR, and stdout vs expect), `sem_baseline.sh` (45-case exception semantics baseline) |
| Reference | `tools/lsda_ref/` | GCC ground truth: `FINDINGS.md`, `CROSSCHECK_M2.md`, `gen.sh`, `check.sh` (hard-coded byte assertions and link matrix), `decode_eh_lsda.py` (independent ELF64 LSDA decoder), probe and mini assembly fixtures |

Before emitting any new LSDA shape, verify its bytes with `tools/lsda_ref/`;
that directory is the only byte-level authority with measured backing.

## Known semantic gaps

The unwinding mechanism is independent of the exception object model; the
following gaps are documented in [../reference/compatibility.md](../reference/compatibility.md)
and [runtime.md](runtime.md):

- Implicit exception chaining `__context__` is not implemented; `e.__context__`
  and `__suppress_context__` fail explicitly at compile time.
- `e.__traceback__` is not an attribute. `sys.exc_info()` returns
  `(class, value, tb)` where `tb` is an RC object of kind `OBJ_TB`, and
  `__pa_tb_frames(tb)` returns `list[(file, line, func)]` (empty when the
  `PYADAMAS_LANG_GAPS` gate is off).
- `e.args` elements are all `str`: a multi-argument raise stringifies each
  argument and joins them into the message.
- `raise X from Y` sets `__cause__`; `raise X from None` only leaves the cause
  unset and has no `__suppress_context__` effect.
- Raising inside `finally` replaces the original exception with the new one
  without attaching a context.
- Rich exception instances stay on the setjmp path and do not inherit the
  builtin exception value's `args` / traceback attributes.
- Traceback frame count follows the physical call stack; `-O2` inlining
  reduces the number of frames (logical frames are not implemented).
