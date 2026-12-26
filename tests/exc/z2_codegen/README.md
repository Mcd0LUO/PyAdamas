# z2_codegen - zero-cost exception codegen tests

Codegen-side verification for the zero-cost exception design in
[docs/design/exceptions.md](../../../docs/design/exceptions.md). Runtime glue
(throw / landing / plan G frame cleanup) is covered by [../z2_rt/](../z2_rt/).
This directory verifies the **compiler emission** half: each `.py` is compiled
with the setjmp path and with the `--zero-cost-exc` path, behavior must be
byte-identical, and the new path's assembly must not contain `call _setjmp`.

> Note: the harness drives the legacy A/B switches `--no-zero-cost-exc` and
> `--zero-cost-exc`. The current self-hosted CLI selects the zero-cost path per
> `try` by shape (`try_is_zero_cost` in `src/lower/exc.py`) and does not accept
> those switches; see [docs/design/exceptions.md](../../../docs/design/exceptions.md).

## How to run

    bash tests/exc/z2_codegen/run.sh build/dev build/dev/pyadamas
    # or omit the arguments; the default is build/dev

Expected: 11 checks per case, 19 cases = 209 checks. The script exits 0, prints
a summary line reporting `209/209 PASS` (the label around it is in Chinese),
and ends with `PASS`.

## What each case checks

1. **The old path covers the target shape**: default (switch off) assembly has
   `call _setjmp` and **no** `.cfi_personality` (proves the switch defaults off
   and the old path is unchanged).
2. **The new path no longer uses setjmp**: `asm --zero-cost-exc` has 0
   `call _setjmp` and 0 `call pa_handler_push`.
3. **LSDA is really emitted**: assembly contains `.cfi_personality` /
   `.cfi_lsda` / `.section .gcc_except_table`, and the header's first two bytes
   are `ff 9b` (GCC-compatible catch-all 20-byte form, consistent with
   [tools/lsda_ref/FINDINGS.md](../../../tools/lsda_ref/FINDINGS.md)).
4. **Behavior is identical**: both paths are `run` once; stdout+stderr are
   byte-identical via `cmp`, and byte-identical to the case's
   `# --- expect ---` block.
5. **Artifact-level evidence**: the new-path executable has a
   `.gcc_except_table` section; the `.eh_frame` CIE augmentation is `zPLR`
   (personality + LSDA present).

## Case list

| File | Coverage |
|---|---|
| `cases/01_direct_raise.py` | Direct raise in a function (two types), `except Exception as e` |
| `cases/02_try_normal.py` | try body completes normally (non-exception path must not change) |
| `cases/03_bare_except.py` | Bare `except:` (unconditional catch-all dispatch) |
| `cases/04_assert_in_try.py` | `assert` failure in try body -> raise path |
| `cases/05_try_in_loop.py` | try entered/exited repeatedly in a loop (RcMark/RcCleanup watermarks) |
| `cases/06_rethrow_to_outer.py` | New-to-new cross-function unwind: inner mismatch -> rethrow -> outer catch-all |
| `cases/07_bare_reraise.py` | Bare `raise` (exception context from caller's except body) -> `pa_eh_reraise` |
| `cases/08_method_nested.py` | try in a method body / nested function (function kind does not affect shape selection) |
| `cases/09_empty_and_last.py` | Empty try body (`pass`); try as the function's last statement (begin/end may be adjacent) |
| `cases/10_runtime_raise.py` | Exceptions raised by the C runtime (`pa_raise_c`: IndexError / ZeroDivisionError / KeyError) caught by a zero-cost try; `exc_longjmp` routes by `pa_eh_depth` |
| `cases/11_multi_handler.py` | Multiple handler dispatch chain; unmatched -> rethrow restarts phase 1 |
| `cases/12_cross_func_typed.py` | Cross-function boundary + typed catch; a mismatch continues outward via phase 1 restart |
| `cases/13_typed_and_bare.py` | Typed catch + bare `except` mixed; bare except ends the dispatch chain |
| `cases/14_finally.py` | `finally`: normal path runs finalbody outside the protected range; exception path runs finalbody in the landing pad then rethrows; one inline copy per path, no double execution |
| `cases/15_finally_propagate.py` | try/finally without except: the exception propagates through finally to the caller's except; finally body runs before propagation |
| `cases/16_early_exit.py` | Early exit through the protected range: return/break/continue calls `pa_eh_leave` before cleanup so `pa_eh_depth` returns to 0 |
| `cases/17_nested_try.py` | Nested try: multiple protected ranges in one function share one LSDA (multiple call-site records) and one landing-pad dispatch entry; inner mismatch rethrows to outer |
| `cases/18_nested_finally.py` | Nested + finally: an inner try/finally exception passes through finally and is caught by the outer try/except; finally runs once before propagation |
| `cases/19_try_else.py` | try-else: orelse runs only after normal try completion; the else block is outside the protected range |

Runtime entry mapping (for locating failures): `pa_eh_raise` by `assert` /
`raise X` without instance construction (04), and runtime-raised errors through
`pa_raise_c` -> `exc_longjmp` -> `pa_eh_throw` (10); `pa_eh_raise_value_from`
by `raise X("msg")` (01/02/03/05); `pa_eh_reraise` by bare `raise` (07);
dispatch mismatch re-raises through the unwind path (`pa_exc_reraise` ->
`exc_longjmp` -> `pa_eh_throw` when an outer zero-cost region is active)
(06/11/12/13/17); `pa_eh_land` in every zero-cost landing pad.

## Compiler-side implementation

**Per-try selection**: `try_is_zero_cost` / `zc_bad_one` in
`src/lower/exc.py` choose the path per `try` by shape; there is no
whole-program switch.

**Shape gate** -- a `try` stays on the setjmp path when any of these holds:

1. the function is suspendable (generator / coroutine / async generator);
2. the target is Win64 (`m.options.win64 == 1`);
3. the try contains `with` (it can suppress exceptions and stays on setjmp);
4. the try contains rich exception raises, multi-argument raises, or starred
   raises (no `_Unwind` variant);
5. `return` / `break` / `continue` leaves a finally-protected region (`pf`):
   the inline finally copy would be placed outside the LSDA.

Nested `try`, multiple handlers, `finally`, `try-else`, early exits outside
finally protection, and loops are handled by the zero-cost path.

**Lowering** (`gen_try_zc` in `src/lower/exc.py`):

- try entry: `pa_rc_mark` takes a temp stack watermark (replacing the
  `pa_handler_push` half; the handler record stack does not exist on this path);
- try body: `eh.begin` ... `eh.end` markers delimit the protected range; normal
  exit runs `RcCleanup(mark)`;
- landing pad: `eh.landing.pad` -> `pa_eh_land` (recovers the exception and
  releases the unwind wrapper) -> `pa_eh_leave` -> `RcCleanup(mark)` -> the
  existing except dispatch block (`pa_exc_matches` / `pa_exc_accept*` /
  `pa_exc_done` unchanged). Dispatch mismatch re-raises the same exception;
  `exc_longjmp` routes it back to `_Unwind` (restarting phase 1) when an outer
  zero-cost region is active, or to the outer setjmp handler otherwise;
- raises inside protected regions select the `pa_eh_raise*` entries by
  `f.zc_depth > 0` (`src/lower/raises.py`, `src/lower/stmt2.py`, and other
  raise sites); bare `raise` becomes `pa_eh_reraise`.

**IR markers**: simple records `eh.begin`, `eh.end`, `eh.landing.pad`
(`rec_simple` in `src/lower/exc.py`); `eh_plan_split` in
`src/backend/asm.py` pairs them in physical order into innermost half-open
intervals.

**Codegen** (`src/backend/asm.py`, `function_body.py`, `func.py`):

- `eh_scan_plan` pre-scans the markers and allocates `.LehB_<n>` / `.LehE_<n>` /
  `.LehLP_<n>` labels;
- `.cfi_personality 0x9b, DW.ref.pa_personality` + `.cfi_lsda 0x1b, .LLSDA<N>`
  immediately after `.cfi_startproc`; the offset base is the function symbol
  (FDE start), not `.LfN` (there may be `.p2align` padding between them);
- `eh.begin` emits the begin label + `call pa_eh_enter`; `eh.end` emits
  `call pa_eh_leave` + end label; `eh.landing.pad` emits the LP label;
- after all functions, `emit_eh_tables` emits one catch-all LSDA per function
  (`.gcc_except_table`) and one `DW.ref.pa_personality` slot per TU
  (`.data.rel.local`).

**Runtime** (`runtime/rt_eh.c`, `runtime/rt_exc.c`): `pa_eh_raise` /
`pa_eh_raise_value_from` / `pa_eh_reraise` are the `_Unwind` counterparts of
the longjmp raise entries; they mirror `rt_exc.c` object construction and
global state, replacing the final `exc_longjmp` with `pa_eh_throw`. All throw
sites funnel through `exc_longjmp`, which checks `pa_eh_depth` and whether the
innermost setjmp handler was pushed at the current depth: when a zero-cost
region is active across the throw, it uses `pa_eh_throw` + libgcc unwinding;
otherwise it uses `pa_frame_unwind` + `_longjmp`.

## Known limitations / excluded shapes

1. **Suspendable functions** (generators, coroutines, async generators) keep
   setjmp: the C-level setjmp fallbacks (`rt_gen.c` x3, `rt_async.c`,
   `rt_agen.c`) cannot catch `_Unwind`.
2. **`with` inside a try** keeps setjmp: `with` can suppress an exception
   (`__exit__` returns True), and mixing it with `_Unwind` was measured not to
   call `__exit__`.
3. **Rich exception instances** and **multi-argument / starred raises** keep
   setjmp: there is no `_Unwind` version of those construction paths.
4. **Early exits across finally protection** keep setjmp: the inline finally
   copy would fall outside the LSDA.
5. **Win64 (`gnu_cfi == false`)** emits no zero-cost path; table-driven
   unwinding is only emitted for ELF/`gnu_cfi` targets.
6. **No type filtering in the personality**: the LSDA stays catch-all and type
   dispatch happens in the landing pad. Typed catches are not distinguishable by
   a standard C++ personality, and C++ exception interop is not available.
7. **Foreign exceptions** landing on a PyAdamas landing pad panic.
8. **Landing pads only call non-throwing runtime functions**; no `lp=0`
   call-site records are emitted for calls inside the landing pad. If a landing
   pad ever calls a possibly-throwing function, a covering `lp=0` record is
   required (see [tools/lsda_ref/FINDINGS.md](../../../tools/lsda_ref/FINDINGS.md)).
9. **Direct raise jump** (`PYADAMAS_EXC_DIRECT`) is opt-in and default off; it
   is not covered by this harness.

## Re-run commands

    bash tests/exc/z2_codegen/run.sh build/dev build/dev/pyadamas
    # legacy full regression (not part of the gate):
    bash tests/run_tests.sh build/dev build/dev/pyadamas
    PYADAMAS_TEST_JOBS=2 bash tests/run_tests.sh build/dev build/dev/pyadamas
    # current gate (see docs/development/testing.md):
    bash tools/checkall.sh --merge

The first three commands use the legacy A/B switches and are kept for the
harness; on the current compiler the zero-cost path is selected per try shape
by default, so use the gate for current regression.
