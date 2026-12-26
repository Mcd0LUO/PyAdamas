# z1_rt - hand-written assembly + personality: _Unwind_RaiseException to landing pad

End-to-end verification of the personality/LSDA design in
[docs/design/exceptions.md](../../../docs/design/exceptions.md):

- does not touch the compiler: hand-written assembly functions + our own
  personality routine (`runtime/rt_personality.c`) + our own LSDA prove that
  libgcc's `_Unwind_RaiseException` jumps control to a landing pad according to
  the table;
- handler / cleanup criteria follow the **Itanium ABI** (action record filter),
  not a private convention;
- the LSDA is isomorphic to gcc 14's catch-all (`ttype_encoding=0x9b` + a TType
  table with one **4-byte 0, no relocation** null entry + action record
  `(filter=1, next=0)`);
- cross-checked with the **real libstdc++ `__gxx_personality_v0`** to confirm
  the same handler fixture is treated as catch-all.

## How to run

```bash
bash tests/exc/z1_rt/run.sh
```

- Dependencies: Linux x86-64, gcc/g++ (measured 14.2.0), binutils (`readelf`),
  libstdc++/libgcc_s. The script compiles directly with gcc/g++ and **does not
  touch the repository CMake/ninja build**; build artifacts go to a `mktemp`
  directory and are deleted on exit.
- Expected: the `-no-pie` and PIE link modes each pass **58 assertions** (116
  total), plus one real `__gxx_personality_v0` cross-check per link mode; exit
  code 0. The script's summary reports all PASS with the total assertion count.
- The script also checks artifact structure:
  - `z1_step2.o` / `z1_step3.o` LSDA header is `ff 9b ...` (GCC-compatible);
  - `.gcc_except_table` has **no relocations** (the catch-all null TType entry
    must be 4-byte 0 + no relocation);
  - `z1_step2.o` CIE personality encoding is `0x9b` (indirect); `z1_step1.o` is
    `"zPR"` + `0x1b` (direct, no LSDA);
  - the cross-check program prints
    `[crosscheck] caught=0 lp_calls=1 fn_ret=7 z1_lp_seen=1`.

## Artifacts

| File | Purpose |
|---|---|
| `../../../runtime/rt_personality.c` | Generic personality routine (also the production personality): generic LSDA + action-record decoder; classifies handler/cleanup/spec by ABI semantics |
| `z1_step1.S` + `stub_personality.c` | Step 1: plumbing **without LSDA**. The stub personality hardcodes the landing-pad address and uses `.cfi_personality 0x1b` direct (keeps live evidence for the `0x1b` path) |
| `z1_step2.S` | Step 2: `.cfi_personality 0x9b` + `.cfi_lsda 0x1b` + **GCC-identical 20-byte LSDA**; the same `.S` also builds the cross-check variant |
| `z1_step3.S` | Step 3: three-layer frames (inner without landing pad / middle cleanup / outer catch-all), verifying two-phase order and `_Unwind_Resume` |
| `z1_broken_lsda.S` | Negative A: invalid LSDA encoding (TType enc `0x9b` -> `0xfe`) |
| `z1_broken_table.S` | Negative B: call-site table out of bounds (udata8 encoding + 8-byte table length) |
| `z1_spec_lsda.S` | `filter<0` (exception spec) handling choice: CONTINUE_UNWIND + diagnostic counter |
| `driver.c` | Builds `struct _Unwind_Exception`, calls `_Unwind_RaiseException`, asserts results; provides the personality slot, `z1_raise_c`, `z1_note`, and traceback/forced-unwind probes |
| `crosscheck_gxx.cpp` | Cross-check driver: real C++ `throw 7` + outer `catch(int)`, personality slot swapped to the real `__gxx_personality_v0` |
| `run.sh` | One-shot compile + link + run + assertions (PIE / `-no-pie` / cross-check), PASS/FAIL printing, exit code 0/1 |

## What is verified

**Step 1 (no LSDA, `0x1b` direct)**: attach `.cfi_personality 0x1b,
z1_stub_personality` to an assembly function. The personality parses no table;
it claims its frame by `_Unwind_GetIP` falling in `[function start, function
end)`. Assertions: both phases are called (SEARCH once, CLEANUP|HANDLER_FRAME
once), `_Unwind_SetIP` takes effect, and the landing pad's `%rax` (GR0) is the
exception pointer. This case is kept as live evidence that `0x1b` direct to a
same-link-unit symbol works.

**Step 2 (GCC-compatible LSDA, `0x9b` indirect personality)**:
`.cfi_lsda 0x1b, .LLSDA_step2` + a 20-byte LSDA. Inside the protected range it
first runs `_Unwind_Backtrace` (CFI only; measured **not** to call the
personality), then `_Unwind_ForcedUnwind` (calls the personality with
`_UA_FORCE_UNWIND`), then really throws. Assertions: the personality uses the
action filter to determine catch-all + installs the landing pad (address and
range all from the table), returns 7, GR0 is the exception pointer, decode
error code 0; the FORCE_UNWIND path is taken and `_Unwind_SetIP` is called 0
times; action `filter>0` + null TType entry is classified as catch-all (count
>=2: phase 1 + phase 2 each parse once); typed catch count 0 (this fixture has
no typed catch); cleanup count 0 (action index 1 is not misclassified as
cleanup).

**Negative A (invalid encoding)**: the LSDA's TType encoding is changed from
`0x9b` to `0xfe` (1 byte). The low 4 bits of `0xfe` are not a legal DW_EH_PE
format, and lenient parsing makes the TType offset field "reappear", consuming
the following call-site encoding byte and causing misalignment / out-of-bounds.
Assertions: `_URC_FATAL_PHASE1_ERROR`, error class is "invalid encoding / table
out of bounds" (this decoder reports `PA_LSDA_ERR_ENCODING`), landing pad is not
executed.

**Negative B (table out of bounds)**: the LSDA header is valid (call-site
encoding `0x04` = udata8, table length 8 bytes), but under udata8 each call-site
is at least 25 bytes > 8 bytes. Assertions: `_URC_FATAL_PHASE1_ERROR`, error
code `PA_LSDA_ERR_TRUNCATED` ("table out of bounds"), no over-read crash.

**`filter<0` (exception spec)**: see "Handling of `filter<0`" below.
Assertions: not treated as a handler, continues unwinding -> `_URC_END_OF_STACK`,
landing pad not executed, not a decode error, `filter<0` diagnostic counter +1.

**Step 3 (two-phase behavior)**: stack from inner to outer: `nopad` (LSDA has a
table but lp=0) -> `cleanup` (action index 0) -> `handler` (`filter=1` + null
TType entry). Assertions: phase 1 is claimed as handler only by the outer frame;
phase 2 installs context into the cleanup frame first -> **B runs first**, B
modifies state then `_Unwind_Resume` -> **A runs later**; each once, correct
order; intermediate frames without a landing pad are silently passed through;
both LPs receive the same exception pointer; cleanup entry count >=2, catch-all
count >=2, `filter<0` count 0.

**Cross-check (real `__gxx_personality_v0`)**: `z1_step2.S` compiled with
`-Wa,--defsym,Z1_CROSSCHECK=1` produces a variant whose protected range has
only one C++ `throw 7` (same LSDA shape as the main fixture, 20 bytes, starts
`ff 9b`). The personality slot is filled with `__gxx_personality_v0` at
runtime; the outer frame is a real C++ `try { ... } catch (int)`. Assertion
output `[crosscheck] caught=0 lp_calls=1 fn_ret=7 z1_lp_seen=1`: **the fixture
frame is treated as catch-all by the gcc personality, the exception is
swallowed, the landing pad runs exactly once, and the program exits normally.**
(The old form with `filter=0` gives `caught=7, lp_calls=1`: treated as cleanup,
the exception continues outward.)

## Measured LSDA bytes (GCC-compatible)

Main fixture `z1_step2.o` (20 bytes, same shape as the `gcc -O1` catch-all
case; offset values vary with code layout):

```
ff 9b 11 01 08 08 17 26 01 3f 05 00 00 01 00 00 00 00 00 00
  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |
  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  |  +--+--+--+-- TType[1] = 4-byte 0 (no relocation) -> null type_info* = catch(...)
  |  |  |  |  |  |  |  |  |  |  |  |  |  +--+-- action[0] = (filter=1, next=0), two SLEB128 values
  |  |  |  |  |  |  |  |  |  |  |  +--+--+--+ entry 2: protected range for the call inside LP, lp=0, action=0
  |  |  |  |  |  |  |  |  |  +--+--+--+ entry 1: protected call -> LP, action index 1
  |  |  |  |  |  |  |  +--+ call-site table byte length = 8 (2 entries)
  |  |  |  |  |  |  +-- call-site encoding = 0x01 (uleb128)
  |  |  |  |  +--+-- TType table offset = 0x11 (from after this uleb to the end of the table)
  |  |  |  +-- TType encoding = 0x9b = indirect|pcrel|sdata4
  |  |  +-- LPStart encoding = 0xff (omit -> use FDE region start)
  |  +-- (same as above)
  +-- ...
```

Other fixtures (actual `readelf -x` output):

```
z1_step2 cross-check variant (same .S + --defsym, 20 bytes):
  ff 9b 11 01 08 08 05 14 01 2d 05 00 00 01 00 00 00 00 00 00
z1_step3 handler (20 bytes, same shape as GCC catch-all):
  ff 9b 11 01 08 08 09 18 01 20 05 00 00 01 00 00 00 00 00 00
z1_step3 cleanup (12 bytes, same shape as GCC cleanup, ttype omitted, 2 call-sites):
  ff ff 01 08 08 09 18 00 28 12 00 00
z1_step3 nopad (8 bytes, protected range with lp=0):
  ff ff 01 04 08 09 00 00
z1_broken_lsda (negative A, TType encoding 0xfe; 16 bytes):
  ff fe 0d 01 04 08 09 18 01 01 00 00 00 00 00 00
z1_broken_table (negative B): ff ff 04 08 + 32 zero bytes (table length 8, but a udata8 entry is >= 25 bytes)
z1_spec_lsda (filter=-1; 12 bytes):
  ff ff 01 04 08 09 18 01 7f 00 00 00
```

- Offset basis: when LPStart is omitted, it equals the FDE's region start
  (function start); `start/len/lp` are uleb128 relative to LPStart; `action` is
  always uleb128.
- **Action table records are two SLEB128 values**: `filter` and `next`;
  `next!=0` means chain to the next record (byte offset relative to the end of
  the record). The action table immediately follows the call-site table.
- **Cleanup / handler criteria (ABI)**: call-site `action index == 0` -> pure
  cleanup; `action index != 0` -> read the action record: `filter==0` cleanup,
  `filter>0` catch handler, `filter<0` exception spec. A `filter>0` catch also
  reads the TType table: null `type_info*` = catch-all; non-null = typed catch
  (type matching is done by the personality).
- **TType table offset semantics**: uleb128, offset from after this field to
  the **end** of the TType table; entry i is at `table_end - i*size` (reverse
  indexing, which is how GCC's `get_ttype_entry` works). GCC's non-PIE TType
  enc is `0x03` (udata4), PIE is `0x9b`; these fixtures use `0x9b` uniformly
  (both link modes verified).
- **Why the null TType entry is 4-byte 0 rather than a pointer slot**: libgcc's
  `read_encoded_value_with_base` special-cases `result == 0` -- it does not apply
  the pcrel/funcrel base, does not do an indirect dereference, and returns 0
  directly. So under the `0x9b` encoding, 4-byte 0 + no relocation = null
  `type_info*` (GCC's own encoding). Our decoder implements this.
- Measured CIE: `Augmentation: "zPLR"`, augmentation data
  `9b <4-byte pcrel> 1b 1b`. Step 1 (no LSDA, `0x1b` direct) is `"zPR"`, aug
  data `1b <4-byte pcrel> 1b`.

## Personality pointer: `0x9b` + runtime slot (difference from gcc)

The fixtures' CIE uses `.cfi_personality 0x9b, z1_personality_slot` (`0x9b` =
indirect|pcrel|sdata4, **same encoding as gcc**), but `z1_personality_slot` is
a normal 8-byte data symbol filled at runtime by the driver:

- main test: `z1_personality_slot = (void *)&pa_personality`;
- cross-check: `z1_personality_slot = (void *)&__gxx_personality_v0`.

The benefit is that **the same .S and the same LSDA bytes** can be interpreted
by both personalities; the cross-check is not done on a copied fixture.
Difference from gcc: gcc emits a static `DW.ref.<symbol>` slot in
`.data.rel.local` (`.quad target function`, not modified at runtime). Both
spellings have identical CIE byte encoding; only slot initialization differs.
PIE / `-no-pie` both verified. Note that the `0x9b` operand must be an 8-byte
slot storing a pointer; writing the function symbol directly assembles and links
but causes SIGSEGV at runtime (pitfall 2).

## ABI semantics points (from libsupc++ source + measurements)

Phase 1 `_UA_SEARCH_PHASE` (actions=0x1) / phase 2 `_UA_CLEANUP_PHASE` (0x2,
0x6 with a handler frame): the personality is called for every frame that has a
personality. Classification:

| call-site action index | action record | Verdict |
|---|---|---|
| 0 | (no record) | pure cleanup: phase 1 CONTINUE, phase 2 INSTALL_CONTEXT runs LP |
| !=0 | filter == 0 | cleanup (same as above) |
| !=0 | filter > 0 + TType entry null | **catch-all handler**: phase 1 HANDLER_FOUND, phase 2 INSTALL_CONTEXT |
| !=0 | filter > 0 + TType entry non-null | typed catch (this implementation does **not** match types; treats all as handler) |
| !=0 | filter < 0 | exception spec (this implementation chooses CONTINUE_UNWIND + diagnostic counter, see below) |

Phase 2 `_UA_HANDLER_FRAME` determination (measured from libgcc disassembly):
after phase 1 finds a handler, it stores that frame's `_Unwind_GetCFA(context)`
into `exc->private_2` (private_1 is cleared); phase 2 compares each frame's
`_Unwind_GetCFA(ctx) == exc->private_2` to decide whether to add
`_UA_HANDLER_FRAME`. So the exception object passed to `_Unwind_RaiseException`
must be the real one, its private fields zeroed before the throw, and not
clobbered in between.

GR0 (x86-64 `%rax`) = exception pointer; GR1 (`%rdx`) is zeroed by us (simplified
path; gcc's landing pad uses GR1 for dispatch, and codegen landing pads can
define their own convention). The landing-pad entry rsp is the rsp **before**
the throw-site `call` (not the CFA), so the LP's return path can copy the normal
epilogue.

## Handling of `filter<0` (exception spec)

**Choice: CONTINUE_UNWIND + `pa_dbg_spec` diagnostic counter; do not terminate
and do not install a landing pad.**

Reasons:

1. The compiler does not emit negative filters (our except semantics dispatch in
   the landing pad), so this branch is unreachable on normal paths;
2. If it is ever encountered (misread or future C++ artifacts), the ABI-correct
   behavior is to run a spec check and possibly call
   `__cxa_call_unexpected`/terminate -- we have neither a spec table nor that
   protocol, and terminating would abort the user process; treating the frame as
   unrelated and continuing unwinding is conservative and observable (there is a
   diagnostic counter) without swallowing the exception;
3. If exception specs are implemented later, implement it in the `filter < 0`
   branch of `pa_classify_action`: read the spec list from the TType table and,
   on mismatch, hand it to the LP to call `__cxa_call_unexpected`;
   `z1_spec_lsda.S` already pins "we choose CONTINUE" as a regression assertion.

## Cross-check output (actual program output)

For each link mode, `run.sh` prints a `[PASS]` line and the cross-check program
prints:

```
    [crosscheck] caught=0 lp_calls=1 fn_ret=7 z1_lp_seen=1
```

`caught=0` = the outer `catch (int)` did not receive the exception (swallowed by
the fixture frame's catch-all); `lp_calls=1` = the fixture landing pad ran
exactly once; `fn_ret=7` = the fixture handler returned normally. In the old
form (`filter=0`, ABI cleanup), the same program would print `caught=7
lp_calls=1` and exit 1.

## Pitfalls (each with measured symptom / cause / workaround)

### Pitfall 1: catch-all must have a TType table -- `filter==0` is cleanup, not catch-all
This was the core correction. "Call-site action index != 0 means handler" is a
private convention: in the ABI, a handler is determined by the action record's
**filter>0**; `filter==0` is cleanup; catch-all must have `filter>0` **and** the
corresponding TType table entry must be a null `type_info*` (4-byte 0 + no
relocation). With the real `__gxx_personality_v0`, the old form was measured:
the handler fixture was treated as cleanup, the LP ran once and the exception
continued to the outer `catch(int)` (`caught=7`); and `ttype=0xff` + `filter=1`
aborts directly in phase 1 (`get_ttype_entry` goes to `__gxx_abort`). Conclusion:
**the type table cannot be omitted**; `ttype_encoding=0xff` is only suitable for
a true cleanup-only LSDA.

### Pitfall 2: `.cfi_personality 0x9b` operand must be a pointer slot, not the function body
`0x9b` = indirect|pcrel|sdata4: the unwinder first finds the slot address by
pcrel, then reads 8 bytes as the personality pointer. Writing
`.cfi_personality 0x9b, <function symbol>` (without DW.ref/slot): GAS and ld
report no error, but at runtime the first 8 bytes of the function code are
jumped to as an address -> **SIGSEGV (139), no output**. This repository's
fixtures use a slot = the `z1_personality_slot` data symbol in the driver,
filled with the function pointer at runtime (see "Personality pointer" above);
gcc uses a static `.quad target function` in `.data.rel.local`. Symbols in the
same link unit can also use `0x1b` direct (step 1 does this; PIE/`-no-pie` both
verified); but pointing at a shared-library symbol (such as
`__gxx_personality_v0`) is rejected by ld for PIE/`-shared`:
`relocation R_X86_64_PC32 against symbol ... can not be used when making a PIE object`.

### Pitfall 3: only `.cfi_lsda` without `.cfi_personality`
GAS silently accepts it (the CIE becomes `"zLR"`); at runtime nobody claims a
handler, `_Unwind_RaiseException` reaches the top of the stack and returns
`_URC_END_OF_STACK`, and the landing pad is not executed. Diagnostic rule: use
`readelf --debug-dump=frames` and check whether the CIE is `zPR` (no LSDA),
`zPLR` (both present), or `zLR` (missing personality).

### Pitfall 4: calls in the landing pad that may throw must be covered by the call-site table, otherwise the standard personality terminates
GCC emits an extra `lp=0, action=0` protected range for every possibly-throwing
call in a cleanup/catch LP. Without it, during `_Unwind_Resume` the standard
personality gets a PC "not in the table" -> found_terminate -> `std::terminate`.
In `z1_step3.S`, the cleanup LP contains both `call z1_note` and
`call _Unwind_Resume`, and an extra `lp=0` record covers those two calls; the
handler LP's `call z1_note` is covered too. The step 2 fixture's LP has only a
memory write and `call z1_note`, also covered.

### Pitfall 5: `0xfe` is not "legal but different meaning", it is structurally invalid
With TType encoding `0xff`, the offset field disappears entirely; changing it to
`0xfe` (`0xfe != 0xff`) makes the offset field "reappear", so the immediately
following call-site encoding byte is consumed as the TType offset and the whole
header misaligns (the call-site encoding is read as `0x04`=udata8, and the table
goes out of bounds). Our decoder reports `PA_LSDA_ERR_ENCODING` at TType
encoding validation; a separate case (`z1_broken_table.S`) verifies the "table
out of bounds" verdict (`PA_LSDA_ERR_TRUNCATED`). Assertion messages use
"invalid encoding / table out of bounds" uniformly.

### Pitfall 6: landing-pad entry `%rsp` is the value before the throw-site call, not the CFA
Symptom: writing the LP return path assuming "the unwinder restored the CFA to
rsp" -> the process loops forever (the LP's `ret` jumps back to itself, gdb hits
the same breakpoint repeatedly, timeout kills the process with 137). Correct
rule: **LP entry rsp = the rsp before the throw-site call** (= the normal
function-body rsp), so the LP return path copies the normal epilogue; callee-saved
registers are also restored to their call-site values. How this was measured
(independent of fixture layout):

1. gdb break at the LP: in the `subq $8` frame, LP entry `rsp = function entry
   rsp - 8`, and `[rsp+8]` is the return address;
2. GCC's own output: with `-O1` on a large-frame function using `subq $72`, the
   LP directly `jmp`s to the normal epilogue's `addq $72,%rsp; ret` -- this is
   only possible if LP entry rsp equals the call-site rsp (E-72, not CFA-16=E-8);
3. Changing the step 2 fixture prologue from `subq $8` to `subq $24` (and the LP
   to `addq $24`) still passes all assertions -- the rule is independent of frame
   size (the variant was only for verification and was not committed).

Implication: generating an LP does not need extra CFA adjustment; copy the
normal epilogue.

### Pitfall 7: the landing pad must be inside the FDE, and the LP region CFI must describe the LP entry state
Otherwise, when the LP calls `_Unwind_Resume`, libgcc cannot find the FDE ->
`SIGABRT` (exit code **134**), **not a single byte on stderr**; the gdb backtrace
is `abort <- libgcc_s.so.1 <- <function containing the LP>`. Reproduce: move the
cleanup LP in `z1_step3.S` after `.cfi_endproc` (and remove the `.cfi_*`
directives inside the LP, otherwise GAS reports `CFI instruction used without
previous .cfi_startproc`), then rerun -> SIGABRT. Workaround: keep the LP inside
`cfi_startproc/endproc`; add `.cfi_def_cfa_offset` in the LP region matching
"the real state on LP entry" (every LP in this repository does this, including
paired adjustments after a temporary `subq` inside the LP).

### Pitfall 8: the exception object is written by libgcc -- a clobbered `%rdi` from an intermediate call manifests as "phase 2 cannot find the handler frame"
Real case: the protected range calls `z1_trace_probe` then `z1_raise_c`, and
`z1_raise_c`'s exc argument is `%rdi` at entry, which is clobbered by the probe
call -> `_Unwind_RaiseException` receives a garbage pointer on the stack.
Symptom: phase 1 finds HANDLER_FOUND normally, phase 2 gives the same frame
actions=0x2 (no HANDLER_FRAME), and finally `_URC_FATAL_PHASE2_ERROR` (libgcc
wrote the handler frame CFA into the garbage object's private_2, which was
overwritten by stack activity when phase 2 read it). Workaround: in assembly,
store `%rdi` in your own stack slot and reload it before each call; the
exception object is 16-byte aligned, private fields are zeroed before the throw,
and only one real object is used throughout. Debugging technique:
`PA_PERSONALITY_TRACE` + `Z1_TRACE=1` per-frame logs (with cfa/action/kind), and
check whether the exc pointer in the log is the one you passed in.

### Pitfall 9: the personality must be non-static and `__attribute__((used))`
`.cfi_personality` only leaves a symbol reference; no C code calls it. If it is
static, `-O2` deletes it as dead code, and linking reports
`(.eh_frame+0x12): undefined reference to 'hidden_personality'`.

### Pitfall 10: PC semantics in the personality -- the IP is the return address after the call, subtract 1
The unwinder gives the IP as the return address after the throw-site call; use
`_Unwind_GetIPInfo(ctx,&before)` and subtract 1 when `before==0` before looking
up the call-site table (GCC's `__gxx_personality` does the same). Without the
subtraction, when the call is the last instruction of the protected range (the
return address equals the range end), the lookup fails.

### Pitfall 11: `_Unwind_Backtrace` does not call the personality; do not use it to test FORCE_UNWIND
Measured: traceback walks frames by CFI only, and the personality is never
called. What really calls the personality with `_UA_FORCE_UNWIND` is
`_Unwind_ForcedUnwind` (step 2 triggers it in the protected range and asserts
the personality only CONTINUEs, with `_Unwind_SetIP` called 0 times).

### Pitfall 12: LSDA alignment / section attributes / TType table position
`.align 4` before each LSDA in `.gcc_except_table`; section declaration
`.section .gcc_except_table,"a",@progbits`. Between the action table and the
TType table is `.align 4` padding (not part of any table; do not parse it
hard-coded as "action table length"). TType table entries have a fixed width per
ttype encoding (`0x9b` -> 4 bytes), and the null entry must be "4-byte 0 + no
relocation" -- use `readelf -SW` to confirm there is no `.rela.gcc_except_table`.

### Pitfall 13: PIE / `-no-pie` must be consistent across the whole set
If the driver/fixtures use `-fno-pie`, pair with `-no-pie`; if they use `-fPIE`,
pair with `-pie`. Mixing gives
`relocation ... can not be used when making a PIE object`. This repository's
`run.sh` runs both, each with 58 assertions passing.

### Pitfall 14: assembly conventions
`.cfi_startproc`/`.cfi_endproc` must enclose the whole function (including the
LP); before calling a helper in the LP, watch 16-byte stack alignment (LP entry
rsp is the call-site rsp, so a direct call works); adding
`.section .note.GNU-stack,"",@progbits` is recommended (GNU convention; binutils
2.44 in this environment does not warn if it is missing).

## Known limitations

1. **No type matching**: for `filter>0` the TType table entry is decoded (and the
   table validated), but non-null typed catches are also treated as handlers
   (catch-all semantics). If phase-1 type filtering is added later, in the
   `filter>0` branch of `pa_classify_action` use `pa_get_ttype_entry` to get the
   `type_info*` for matching, and on mismatch continue along `next` to the next
   action record (the structure is already in place).
2. **`filter<0` (exception spec)**: CONTINUE_UNWIND + diagnostic counter (reasons
   above).
3. **TType offset / action chain are only sanity-checked** (reverse index
   underflow, action pointer/length cap of 64 records, call-site entry cap of
   4096), because `_Unwind_GetLanguageSpecificData` does not provide the LSDA
   length, so true bounds checking is impossible; out-of-bounds is reported as
   "table out of bounds / invalid encoding" instead of silently miscalculating.
4. Encodings support only absptr/uleb128/udata2/udata4/udata8/sleb128/sdata2/
   sdata4/sdata8 combined with absptr/pcrel/funcrel/aligned/indirect;
   textrel/datarel need a segment base and explicitly report
   `PA_LSDA_ERR_ENCODING`.
5. The cross-check only verifies "structure/semantics are recognized as
   catch-all by the gcc personality": the fixture LP returns normally and does
   not call `__cxa_begin_catch/end_catch` (the C++ exception object leaks; the
   program exits immediately, which does not affect the verdict).
6. Exception classes / foreign exceptions, multithreading / asynchronous
   exceptions, and generator/coroutine suspension (see "Known difficulties" in
   the design doc) are out of scope for these fixtures.

## Constraints for codegen (copied directly from these fixtures)

1. Function level: `.cfi_personality 0x9b, DW.ref.<personality>` (or a runtime
   slot; same encoding as gcc) + `.cfi_lsda 0x1b, .LLSDA_xxx`.
2. catch-all LSDA uses the 20-byte form:
   `ff 9b <offset> 01 <len> <entries...> 01 00 <align4> 00000000`; the TType
   offset points to the end of the table, the null entry is 4-byte 0 with **no
   relocation**, and the action record is `(filter=1, next=0)`. cleanup-only uses
   the 12-byte form (`ff ff 01 <len> ...`, action index 0, no action/TType
   table).
3. The protected range is delimited by a pair of labels before/after `call`; the
   call-site entry has fields `start/len/lp/action` (the first three use the
   call-site encoding; action is always uleb128). **Every possibly-throwing call
   in the LP needs an `lp=0, action=0` protected range** (otherwise the standard
   personality terminates).
4. LP stack restore = the normal epilogue (LP entry rsp is the rsp before the
   throw-site call); the LP region emits CFI consistent with the call-site state.
5. The LP does type matching/cleanup per existing semantics: a handler frame
   runs the except body directly; a cleanup frame must call `_Unwind_Resume`.
6. The throw-site function itself also needs complete `.eh_frame`
   (`-funwind-tables` is already present).
7. Exception object: 16-byte aligned, `_Unwind_Exception` 32 bytes + payload
   following it, `private_1/private_2` zeroed before the throw, and only one
   real object used.
