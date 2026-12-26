# z2_rt - zero-cost exception runtime glue and plan G frame cleanup

Runtime-side verification of the design in
[docs/design/exceptions.md](../../../docs/design/exceptions.md) and
[docs/design/runtime.md](../../../docs/design/runtime.md) (without codegen):

- New `runtime/rt_eh.c`: `pa_eh_throw` / `pa_eh_landing` / `pa_eh_done` replace
  the setjmp/longjmp "throw + land" pair with `_Unwind_RaiseException` + landing
  pad, **without rewriting `rt_exc.c`'s setjmp path** (exception objects, type
  matching, and the handler record stack still belong to `rt_exc.c`);
- New `pa_frame_unwind_to_cfa`: in personality phase 2 on the
  `_UA_HANDLER_FRAME` frame, **before installing the landing pad**, batch-release
  frame records deeper than the handler frame that logical unwinding skipped
  (semantically equivalent to the old `pa_frame_unwind(handler_top->frame)`);
- `PyAdamasFrame` adds a `cfa` field (frame record header 5 words -> 6 words),
  written by codegen when pushing the record;
- fixtures use hand-written assembly to lay out frame records + GCC-compatible
  catch-all LSDA, without touching the compiler.

The current compiler uses this runtime path by default for eligible `try`
blocks; this directory exercises the runtime glue and frame cleanup in
isolation.

## How to run

    bash tests/exc/z2_rt/run.sh

- Dependencies: Linux x86-64, gcc, binutils (`readelf`). The script compiles the
  runtime parts with gcc directly (does not touch the CMake/ninja build); build
  artifacts go to `mktemp` and are deleted on exit.
- Expected: `-no-pie` and PIE link modes each pass 61 assertions, plus 6 checks
  for the GC-disabled 100k loop per mode, and two groups of negative controls;
  exit code 0, about 15-20 seconds. The summary counts 134 assertions across
  both link modes (including GC on/off and the two negative-control groups).

## Artifacts

| File | Purpose |
|---|---|
| `../../../runtime/rt_eh.c` | **New**: unwind wrapper (`_Unwind_Exception` + exception payload), `pa_eh_throw` / `pa_eh_landing` / `pa_eh_done`, `pa_frame_unwind_to_cfa` (plan G batch release + re-entrancy guard), installation of the personality frame-cleanup hook |
| `../../../runtime/rt_personality.c` | In the phase 2 `_UA_HANDLER_FRAME` branch, calls the frame-cleanup hook **before** `_Unwind_SetIP` (the hook variable defaults to NULL, so the standalone personality fixture in `../z1_rt/` is unaffected) |
| `../../../runtime/rt_internal.h` | `PyAdamasFrame.cfa` field, `PA_EH_EXC_CLASS`, glue declarations, extern `pending_exc_args` |
| `../../../src/shared/runtime_layout.py`, `../../../src/backend/function_body.py` | Frame record header 5 -> 6 words (`RT_FRAME_SLOTS = 6`; slot addresses start at `ri = 6`); the prologue writes the CFA (`rsp + frame size`) before linking the record |
| `z2_threelayer.S` | Three-layer frame fixture: inner throws -> mid (owned / owned\|bit0 / scan-only bit1, three slots) -> outer catch-all (with record) + norec variant (handler frame has no record) + uncaught path |
| `driver.c` | Builds exceptions / RC objects / release counters; asserts frame chain, release counts, global state, RSS; negative-control switches |
| `run.sh` | One-shot compile + assertions + negative controls, PASS/FAIL printing, exit code 0/1 |

## What is verified (61 assertions per link mode)

1. **L1 three-layer frame core**: inner throws, mid has 3 slots, outer catch-all
   catches.
   - At LP entry, `pa_frame_top` is exactly outer's own record (inner/mid
     records already released), and `prev` is the outer driver frame record;
   - `rec->cfa == rec + 64` (matches the assembly-laid-out `rsp+112`);
   - inner's owned slot, mid's owned heap slot, and mid's owned unknown (bit0)
     slot are each released exactly once;
   - mid's bit1 slot (borrowed reference scanned only by GC) is **not** released;
     outer's own owned slot is also not released by unwinding, and is released
     once by the handler's normal exit;
   - observation counters: the personality releases once in the phase 2 handler
     frame, 2 records total; phase 1 does not release (asserted).
2. **L2 landing state**: `pa_eh_landing` returns the thrown
   `PyAdamasException*`; `pending_exc` is installed; rich exception instances /
   multi-argument args are moved back to `current_exc_inst` /
   `pending_exc_args`; `current_exc` / `exc_save_top` keep their throw-time
   values (item-by-item identical to longjmp landing). After `pa_eh_done`, zero
   live unwind wrappers remain (no leak).
3. **L3 handler frame without a record**: `z2_norec_fn` does not push a frame
   record; the release stop point is "CFA up to the handler frame", and outer
   driver frame records on the chain are preserved -- the other half of the
   plan G equivalence proof.
4. **L4 uncaught path**: `pa_eh_throw` returns `PA_EH_UNCAUGHT` (corresponding to
   `_URC_END_OF_STACK`), phase 2 does not run, no frames are released,
   `pending_exc` still belongs to the upper layer for printing, and
   `pa_eh_done` cleans up without a leak.
5. **V1 RSS**: after 100000 throw/catch cycles, RSS delta <= 1024 KB (measured
   +72 KB); the same case is rerun with `PYADAMAS_GC_DISABLE=1` (measured +16 to
   24 KB) -- the criterion does not depend on GC.
6. **Negative controls (prove the assertions are not vacuous)**:
   - compile the fixture with `-DZ2_NEGATIVE=1` ("middle frame does not push a
     frame record"): the frame release count assertion fails immediately (exit
     code 1);
   - with `Z2_NEG_KEEP_GOING=1`, run all 100k iterations: the RSS criterion
     reports a **+29 MB** delta and fails (`> 1024 KB`), proving the RSS
     criterion catches missing releases;
   - one group per link mode.

## Measured key rule: what is `_Unwind_GetCFA` inside the personality?

**Conclusion: in phase 2, the `_Unwind_GetCFA(ctx)` received by the personality
is not the handler frame's own DWARF CFA, but the handler frame's "call site
rsp", i.e. the CFA of the inner frame directly called by the handler frame.**
Therefore the stop condition in `pa_frame_unwind_to_cfa` is `cfa <= target`
(release inner frame records, keep the handler frame's own record), not
`cfa < target` as in the design pseudocode.

How this was measured (`Z2_DEBUG=1` in this fixture prints it):

- outer frame true CFA = `rsp_outer + 112` (same convention as
  `.cfi_def_cfa_offset 112`), which is also what the fixture record writes; the
  landing pad entry rsp is the outer frame body rsp (consistent with pitfall 6
  in [../z1_rt/README.md](../z1_rt/README.md));
- the `cfa` printed by the personality in both phases equals `rsp_outer`
  (= outer frame body rsp = outer's call-site rsp when it directly calls mid) --
  112 less than the true CFA (exactly this frame's length), not 0;
- numerically it equals **mid frame's true CFA** (mid CFA = mid rsp + 112 =
  outer rsp), which is direct evidence for "equals the inner frame's CFA".

Why the z1 fixture did not expose this: z1 frames are only 8 bytes (`subq $8`),
so the true CFA and `_Unwind_GetCFA` differ by 16, and frame-by-frame comparison
looked "like" its own CFA (and plan G at the time only used it for monotonic
ordering, not equality). The frames here are tens to hundreds of bytes; being off by
one frame length causes "one fewer record released", which this fixture catches
as a FAIL (first run: inner released, mid not released, `pa_frame_top` stopped
at mid's record).

### Boundaries and limitations (consistent with the design docs)

- **Uncaught exceptions**: `_Unwind_RaiseException` returns `_URC_END_OF_STACK`,
  phase 2 does not run, and slots of skipped frames leak; this script only
  asserts "no release". In real programs the upper layer prints a traceback and
  calls `exit(1)` (after wiring, handled by the entry catch-all pad; see
  [docs/design/exceptions.md](../../../docs/design/exceptions.md)).
- **Foreign (C++) exceptions crossing our frames**: the `rt_eh.c` hook first
  filters by `exception_class` and does not touch the `pa_frame_top` chain for
  non-PyAdamas exceptions; the personality's "do not claim" handling is not
  implemented yet (see the design doc's known difficulties).
- **Re-entrancy**: if unwinding happens again during release (raise in a
  destructor), the `in_frame_release` guard calls `panic_c` directly instead of
  staying silent. Under current semantics this cannot happen
  (destructors do not run user code).
- **Test-only probes / switches** (none affect production paths):
  - `Z2_DEBUG=1`: prints per-frame cfa, frame chain snapshot, and per-frame rsp
    probes;
  - `Z2_TRACE=1`: enables personality per-frame logging;
  - `Z2_ONLY_LOOP=1`: only runs the 100k loop case (used by `run.sh` for
    GC-off and negative controls);
  - `Z2_NEG_KEEP_GOING=1`: does not stop the loop on assertion failure, letting
    a leak show up in RSS (for negative controls);
  - `-DZ2_NEGATIVE=1`: fixture compile switch for "do not push the record", used
    only by `run.sh` negative controls.
