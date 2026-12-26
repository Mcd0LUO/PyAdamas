# tests/eh - LSDA emitter golden byte test

Golden byte test for the LSDA emitter described in
[docs/design/exceptions.md](../../docs/design/exceptions.md): it turns a
protected-range plan into GNU as text without touching codegen. The
authoritative byte layout is
[tools/lsda_ref/FINDINGS.md](../../tools/lsda_ref/FINDINGS.md) sections 0.1 and
6, measured with gcc 14.2.

> Note: the C++ emitter files `src/backend/eh_emit.h` and
> `src/backend/eh_emit.cpp` are no longer present in the current self-hosted
> tree; the current backend emits the same catch-all LSDA from
> `src/backend/asm.py`. `run.sh` still references the old C++ sources, so it
> does not build as-is. The expected-byte table and structural assertions below
> remain the reference for the byte layout.

## How to run

```bash
bash tests/eh/run.sh
```

- Dependencies: Linux x86-64, gcc/g++ 14.2, binutils (`readelf` / `objcopy` /
  `od`). Build artifacts go to `mktemp` and are deleted on exit.
- **Does not touch the repository CMake/ninja build**: it compiles
  `src/backend/eh_emit.cpp + tests/eh/main.cpp` directly with
  `g++ -std=c++20 -Wall -Wextra -Werror` (`run.sh` also passes `-O1`).
- Expected: exit code 0; the summary reports all PASS (33 checks).
- The test driver `main.cpp` first runs the `eh_plan_check` self-check (valid and
  invalid plans, empty plan, invalid plan throws), then generates one `.s` per
  case for the 6 cases. `run.sh` assembles each with `gcc -c`, extracts raw
  `.gcc_except_table` bytes with
  `objcopy -O binary --only-section=.gcc_except_table`, compares them
  byte-for-byte with the expected bytes, and performs structural assertions.

## Cases and expected bytes

| Case | Shape | Bytes | Expected bytes (hex) | Source |
|---|---|---|---|---|
| `catch_single` | 1 handler, no LP-covered range | 16 | `ff9b0d01040405130101000000000000` | hand-computed from section 0.1 rules |
| `catch_gcc20` | handler + lp=0, two ranges | 20 | `ff9b110108040513011b05000001000000000000` | **FINDINGS section 0.1 gcc baseline** |
| `cleanup_gcc12` | all cleanup (ttype=0xff) | 12 | `ffff010805050c001c050000` | **FINDINGS section 3.3 gcc baseline** |
| `multi_handler` | handler/cleanup/handler, includes 2-byte uleb | 28 | `ff9b19010e040513010a050b00a00205b00203010001000000000000` | hand-computed from section 0.1 rules |
| `catch_gcc20_labels` | label mode, same layout as `catch_gcc20` | 20 | same as `catch_gcc20` | verifies `.uleb128 .LEHE0-.LFB0` is byte-equivalent to numeric mode |
| `combine_two` | two functions in one TU | 32 | two 16-byte single-handler blobs concatenated | verifies ordering/alignment of multiple LSDAs in one section and DW.ref emitted once |

`catch_gcc20` and `cleanup_gcc12` are byte-for-byte copies of GCC's own output;
they are the hard acceptance baseline for this directory.

Structural assertions (every case):

- `.eh_frame` CIE augmentation must be `zPLR` (personality + LSDA present);
- CIE augmentation data personality encoding must be `0x9b` (indirect); after
  `0x9b` must go through a `DW.ref` slot;
- `.data.rel.local` must have a `pa_personality` relocation (DW.ref pointer
  slot);
- `.gcc_except_table` must have **no relocations** (the TType null entry must be
  raw 4-byte 0, otherwise it is not catch-all);
- in `combine_two`, the `DW.ref.pa_personality` symbol appears only once (once
  per TU).

## Emitter interface (differences from the original single-function suggestion)

The suggested single function `emit_eh_function(out, plan)` is split into three
parts, not for style reasons:

> `.cfi_personality` / `.cfi_lsda` must sit between `.cfi_startproc` and
> `.cfi_endproc`; LSDA bytes must live in `.gcc_except_table`; the `DW.ref`
> pointer slot must be emitted once per TU. The three insertion points differ,
> so one call cannot satisfy all three.

Codegen integration order:

```cpp
// 1) right after cfi(".cfi_startproc") in emit_function
emit_eh_func_directives(out_, plan);
// 2) after all functions are emitted (when the current section is not .text)
for (each function with a plan) emit_eh_lsda(out_, plan);
// 3) once per TU
emit_eh_dwref(out_);   // 8-byte .quad pa_personality in .data.rel.local
```

(The snippet refers to the earlier C++ backend; the current backend implements
the same three insertion points in `src/backend/asm.py` and
`src/backend/function_body.py`.)

Two input modes:

- **Numeric mode**: `EhRange.begin_off/end_off/lp_off` are byte offsets relative
  to the function start. The golden tests use this mode.
- **Label mode** (required by codegen): `begin_label/end_label/lp_label` plus
  `EhFuncPlan::func_label` emits `.uleb128 .LEHE0-.LFB0`; the assembler computes
  the numeric and uleb widths because codegen cannot know instruction sizes at
  emission time. `func_label` must be the label at the `.cfi_startproc` PC (note
  there may be `.p2align 4` padding between `.LfN` and the function-name label;
  do not pick the wrong label).

`EhFuncPlan::lsda_index` generates `.LLSDA<N>` / `.LLSDACSB<N>` local labels;
different functions in one TU must get different indices. When `ranges` is
empty, all three parts emit nothing. For an invalid plan, `emit_*` throws
`std::invalid_argument`; `eh_plan_check` gives readable errors early.

## Hard constraints and implementation mapping

| # | Hard constraint | Implementation |
|---|---|---|
| 1 | `0x9b` must be followed by an 8-byte DW.ref pointer slot | `emit_eh_func_directives` + `emit_eh_dwref` |
| 2 | action record `(filter>0, next)` is catch-all; filter=0 is cleanup | action table section: `01 00` |
| 3 | TType offset points to the end of the table; entries are 4 bytes and have no relocation | numeric mode `ttype_table_offset()`; `.long 0` |
| 4 | `.align 4` padding at the end of the LSDA belongs to no table | `.align 4` after the action table |
| 5 | call-site table length is a byte count | `call_site_table_len()` (sum of per-field uleb widths) |
| 6 | LP-covered range (needed when the LP calls a throwing function) | caller decides whether to add an `lp=0` range; the current convention is that LPs only call non-throwing runtime functions |

One more requirement, not in the original task list but measured as necessary:
**the call-site action field is a 1-based byte offset into the action table, not
a record index** (libsupc++/libc++abi locate via `action_table + (cs_action - 1)`).
Each `(filter=1,next=0)` record is 2 bytes, so multi-handler action values are
1, 3, 5, ... (`multi_handler` checks this).

## Independent cross-check (using the tools/lsda_ref decoder)

Besides comparing bytes against the GCC baseline, development also decodes the
emitted artifacts with
[tools/lsda_ref/decode_eh_lsda.py](../../tools/lsda_ref/decode_eh_lsda.py) (a
second, independently implemented ELF/LSDA parser):

```bash
python3 tools/lsda_ref/decode_eh_lsda.py <generated>.o
```

For `catch_single` / `cleanup_gcc12` / `multi_handler` all structural checks
report `[OK]` (TType table end, call-site table length matches actual bytes,
TType entry count = max positive filter index, logical length within bounds).
`call_site[i]` start/end addresses mapping back to symbols reporting `[FAIL]`
is expected: the golden cases are synthetic functions, and numeric-mode offsets
do not correspond to real labels (which is why only byte comparison is done).

The cross-check caught one real bug: the action field was originally emitted as
record indices 1, 2; the decoder reported that the TType table start landed
inside the action table, making the structure invalid. After changing to a
1-based byte offset it passed.

## Remaining work / next steps

1. **Emitter scope**: the emitter only produces bytes. Lowering marks try
   ranges, codegen emits `.LEHB/.LEHE` labels, generates landing-pad regions
   and CFI, collects the `EhFuncPlan` list, and selects the zero-cost path; the
   current compiler implements these pieces in `src/lower/exc.py` and
   `src/backend/asm.py`.
2. **Typed catch not supported by the emitter**: the TType table currently has
   a single null entry (catch-all). Type dispatch is done in the landing pad
   (`pa_exc_matches`), so the personality cannot distinguish types and a
   standard C++ personality sees every handler as catch-all.
3. **LP-covered ranges are not generated automatically**: see hard constraint 6.
   If a landing pad calls a possibly-throwing function, a second call-site
   record with `lp=0` is required; otherwise a standard personality terminates.
4. **Win64/SEH is not applicable**: `.gcc_except_table` is ELF-only; emit only
   when `TargetABI::gnu_cfi` is enabled.
