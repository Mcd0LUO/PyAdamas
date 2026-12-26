# LSDA byte-level ground truth (measured with GCC)

> Goal: pin down the LSDA layout inferred from GCC output in
> [docs/design/exceptions.md](../../docs/design/exceptions.md) with local GCC
> measurements, and give the minimal catch-all LSDA that an emitter can copy
> directly.
>
> Environment: Debian WSL, g++ (Debian 14.2.0-19) 14.2.0, GNU
> readelf/objdump/objcopy (GNU Binutils for Debian) 2.44, Python 3.13.5. This
> machine defaults to PIE (Debian gcc defaults to `-pie`).
>
> Reproduce: `bash tools/lsda_ref/gen.sh` (rebuilds all dumps + per-field
> decode); `bash tools/lsda_ref/check.sh` (hard assertions, exit code 0). All
> raw dumps are under `tools/lsda_ref/out/`.

---

## 0. TL;DR for the emitter

### 0.1 Catch-all LSDA to emit (GCC 14 identical, 20 bytes)

```text
ff 9b 11 01 08 04 05 13 01 1b 05 00 00 01 00 00 00 00 00 00
```

Byte-by-byte meaning (assuming function start = FDE region start, the protected
call is at function +0x4 with length 5, the landing pad is at function +0x13,
and there is another possibly-throwing call in the landing pad at +0x1b with
length 5):

```text
Offset  Byte  Field
0x00    ff    lpstart_encoding   = DW_EH_PE_omit (LPStart = FDE region start, i.e. function start)
0x01    9b    ttype_encoding     = DW_EH_PE_indirect|DW_EH_PE_pcrel|DW_EH_PE_sdata4
0x02    11    ttype_table_offset = uleb128, 0x11: offset from after this field to the "end" of the TType table (reverse indexed)
0x03    01    call_site_encoding = DW_EH_PE_uleb128
0x04    08    call_site_table_length = uleb128, 8 bytes = 2 entries x 4 fields
0x05    04    call-site[1].start       = 0x4   (= .LEHB0 - function start)
0x06    05    call-site[1].length      = 0x5
0x07    13    call-site[1].landing_pad = 0x13  (relative to LPStart)
0x08    01    call-site[1].action      = 1     (1-based index; 0 = no action, cleanup only)
0x09    1b    call-site[2].start       = 0x1b  (the possibly-throwing call inside the landing pad)
0x0a    05    call-site[2].length      = 0x5
0x0b    00    call-site[2].landing_pad = 0     (0 = this range has no landing pad)
0x0c    00    call-site[2].action      = 0
0x0d    01    action[0].filter = 1 (SLEB128; 1-based index, points to TType[1])
0x0e    00    action[0].next   = 0 (SLEB128, end of chain)
0x0f    00    .align 4 padding (not part of any table; do not decode it as an action record)
0x10-0x13 00 00 00 00   TType[1]: 4-byte 0 with no relocation => null type_info* => catch(...)
```

Function-level directives:

```text
.cfi_startproc
.cfi_personality 0x9b, DW.ref.<personality symbol>   # after 0x9b must be an 8-byte pointer slot, not the function body
.cfi_lsda 0x1b, .LLSDA0                            # 0x1b points to a local .LLSDA label; verified to work
```

`DW.ref.<personality>` slot (gcc's own spelling; hand-written assembly must emit
it itself):

```text
.section .data.rel.local,"aw",@progbits
.align 8
DW.ref.pa_personality:
    .quad pa_personality
```

Already verified byte-for-byte: the `.gcc_except_table` (20 bytes) and
`.eh_frame` (64 bytes) produced by mini.S with this spelling are identical to
`g++ -O1` output for probe_catch_all.cpp; `check.sh` asserts `cmp` semantics
(see section 5).

### 0.2 Three most important corrections

1. The catch-all TType table cannot be omitted. GCC's catch-all still has
   `ttype_encoding=0x9b` + `ttype_table_offset=0x11`, and the TType table has
   exactly one 4-byte zero entry (no relocation); the personality decodes it as
   a null `type_info*`, which is `catch(...)`. The earlier claim that "the type
   table can degrade to empty" is wrong (it turns catch-all into cleanup, so the
   exception is never caught).
2. The bytes for `0x9b` / `0x1b` are correct, but the semantic name was wrong:
   they are `sdata4` (`0x0b`), not `udata4`. `DW_EH_PE_udata4` is `0x03`; `0x0f`
   is not a legal `udata4` combination (that claim also needs correction).
3. The personality return value is not just two codes: besides
   `_URC_HANDLER_FOUND` / `_URC_CONTINUE_UNWIND`, phase 2 must return
   `_URC_INSTALL_CONTEXT` to actually jump to the landing pad (the earlier
   simplified description omitted it).

---

## 1. Claim vs measurement verdict table

Earlier claim / question compared with local measurements (the dumps and decode
under `out/` produced by `gen.sh`).

| # | Earlier claim / question | Measured (local) | Verdict |
|---|---|---|---|
| 1 | `.cfi_personality 0x9b, DW.ref.__gxx_personality_v0`; `.cfi_lsda 0x1b, .LLSDA0` | `g++ -O1 -S` output is identical across the three cases (`out/*.O1.s`) | correct |
| 2 | `0x9b` = `DW_EH_PE_indirect\|pcrel\|udata4` | the byte is indeed `0x9b`; but `0x9b=0x80\|0x10\|0x0b`, and `0x0b=DW_EH_PE_sdata4` (`udata4=0x03`) | byte correct, name wrong (should be `sdata4`) |
| 3 | `0x1b` = `pcrel\|udata4` | `0x1b=0x10\|0x0b` = `pcrel\|sdata4`; `readelf -wf` CIE augmentation data is `9b ... 1b 1b` | byte correct, name wrong (should be `sdata4`) |
| 4 | related claim: "`0x0f` is `udata4`" | DWARF 4 section 7.7.1: `udata4=0x03`, `sdata4=0x0b`, `0x0f` is not a legal combination | claim also needs correction; the conclusion direction (`0x1b`/`0x9b` are `sdata4`) is correct |
| 5 | LSDA header "3 `.byte` + 2 uleb128" | cases with a TType table (catch int / catch all) are exactly 3 bytes + 2 uleb128; the cleanup case has `ttype_encoding=0xff` and the TType offset field disappears entirely -> 2 bytes + 1 uleb128 | needs qualification (per case) |
| 6 | LPStart `0xff` = omit (use function start) | all three cases start with `ff`; in libsupc++ `parse_lsda_header`, omit sets `LPStart = info->Start = _Unwind_GetRegionStart()`; measured call-site start = `.LEHB0 - .LFB0` (catch-all is 0x4) | correct |
| 7 | call-site table encoding `0x1`, length uleb128 | 3rd byte `01` (uleb128), 4th byte `08` (8 = 2 entries x 4 fields) | correct |
| 8 | each entry start/len/landing-pad/action | 4 fields per entry; start/len relative to function start, landing pad relative to LPStart; the action field is always uleb128, independent of `call_site_encoding` | correct, add a note |
| 9 | action index (0 = cleanup only) | `action=1` means action table index 1; 0 = no action record (personality source: `action_record == 0 && landing_pad != 0` -> `found_cleanup`) | correct, clarify the meaning of 0 |
| 10 | `.byte 0x1` "action table: 1 entry", `.byte 0` | this is one action record `(filter=1, next=0)`, not a count; both fields are signed SLEB128 | needs correction (wording) |
| 11 | catch-all: "the type table can degrade to empty", action table one 0 (cleanup) | catch-all measured: `ttype_encoding=0x9b`, `offset=0x11`, TType table has one 4-byte 0 entry (no relocation); `action filter=1` points to it; `filter=0` is cleanup, catch-all uses `filter>0` + null `type_info` | wrong (most important) |
| 12 | personality only needs to handle `HANDLER_FOUND` / `CONTINUE_UNWIND` | to actually jump to the landing pad it must return `_URC_INSTALL_CONTEXT`; libsupc++ also returns `_URC_FATAL_PHASE1_ERROR` etc. | needs correction (missing `INSTALL_CONTEXT`) |
| 13 | `.align 4; .long DW.ref._ZTIi-.` | catch(int) is identical; catch-all is `.long 0` (the TType table is still present); cleanup has no TType entry and no TType offset field | needs a per-case correction |
| 14 | TType table offset direction not documented | the offset points to the end of the TType table; entry i is at `ttype_end - i*4` (reverse index); libsupc++/libc++abi both implement this | needs addition |
| 15 | alignment padding after the action table not documented | catch-all/catch-int action record is at 0x0d-0x0e; 0x0f is `.align 4` padding, not part of any table | needs addition (parsing pitfall) |
| 16 | personality contract (phase1/phase2) | consistent with libsupc++ `__gxx_personality_v0`; add: when the PC is completely outside the call-site table, the gcc personality goes `found_terminate` (`std::terminate`), see section 7 | mostly correct, add boundary |

---

## 2. .eh_frame measurements (CIE identical across the three reference cases)

Key lines from `readelf -wf out/probe_catch_all.O1.o` (= `--debug-dump=frames`):

```text
00000000 ... CIE
  Version:               1
  Augmentation:          "zPLR"
  Code alignment factor: 1
  Data alignment factor: -8
  Return address column: 16
  Augmentation data:     9b 00 00 00 00 1b 1b
...
00000020 ... FDE cie=00000000 pc=0000000000000000..0000000000000027
  Augmentation data:     00 00 00 00
```

`readelf -x .eh_frame` raw bytes (relocations in the `.o` are not yet applied):

```text
0x00  1c 00 00 00   length = 0x1c
0x04  00 00 00 00   CIE id = 0
0x08  01            version = 1
0x09  "zPLR\0"       augmentation string
0x0e  01            code alignment = 1
0x0f  78            data alignment = -8 (SLEB128 0x78)
0x10  10            return address register = 16
0x11  07            augmentation data length = 7
0x12  9b            personality encoding = indirect|pcrel|sdata4
0x13  00 00 00 00   personality pointer field (RELA placeholder 0; reloc at 0x13)
0x17  1b            LSDA pointer encoding = pcrel|sdata4
0x18  1b            FDE initial address encoding = pcrel|sdata4
0x20  1c 00 00 00   FDE length
0x24  24 00 00 00   CIE pointer (0x24 - 0x24 = 0 -> CIE@0x00)
0x28  00 00 00 00   function start field (reloc at 0x28, target .text+0)
0x2c  27 00 00 00   range (catch-all 0x27; catch int 0x32; cleanup 0x36)
0x30  04            FDE augmentation data length = 4
0x31  cf ff ff ff   LSDA pointer field (RELA placeholder; reloc at 0x31, target .gcc_except_table+0)
```

The corresponding three `.rela.eh_frame` entries in
`out/probe_catch_all.readelf_r.txt`:

```text
0x13  R_X86_64_PC32  DW.ref.__gxx_personality_v0 + 0   # CIE: personality (indirect slot)
0x28  R_X86_64_PC32  .text + 0                          # FDE: function start
0x31  R_X86_64_PC32  .gcc_except_table + 0              # FDE: LSDA
```

Conclusion: the two directives were recorded correctly, but the CIE
augmentation data is 7 bytes (P carries 1 byte encoding + 4 byte pointer; L
carries only 1 byte encoding; R carries only 1 byte encoding). Before linking,
pointer fields in the `.o` are RELA placeholders 0; you must inspect
`.rela.eh_frame` to know what they point to.

---

## 3. Byte-by-byte decode of the three cases

Raw dumps: `out/probe_catch_int.objdump_s_except_table.txt` /
`.readelf_x_except_table.txt` / `.decode.txt`.

### 3.1 catch(int): 20 bytes

`readelf -x .gcc_except_table out/probe_catch_int.O1.o`:

```text
0x00000000 ff9b1101 08040513 011c0500 00010000
0x00000010 00000000
```

| Offset | Field | Raw byte | Value / meaning |
|---|---|---|---|
| 0x00 | lpstart_encoding | ff | DW_EH_PE_omit -> LPStart = FDE region start = function start 0 |
| 0x01 | ttype_encoding | 9b | indirect\|pcrel\|sdata4 (TType table present) |
| 0x02 | ttype_table_offset | 11 | uleb128 = 17; 0x03 + 0x11 = 0x14 = 20 = end of section = end of TType table |
| 0x03 | call_site_encoding | 01 | uleb128 |
| 0x04 | call_site_table_length | 08 | 8 bytes |
| 0x05 | call-site[1].start | 04 | 0x4 (= .LEHB0 0x4 - .LFB0 0) |
| 0x06 | call-site[1].length | 05 | 0x5 (= .LEHE0 0x9 - .LEHB0 0x4, i.e. that call) |
| 0x07 | call-site[1].landing_pad | 13 | 0x13 (= .L5, relative to LPStart) |
| 0x08 | call-site[1].action | 01 | 1-based index -> action table entry 0 |
| 0x09 | call-site[2].start | 1c | 0x1c (= .LEHB1, call _Unwind_Resume region in landing pad) |
| 0x0a | call-site[2].length | 05 | 0x5 |
| 0x0b | call-site[2].landing_pad | 00 | 0 = this range has no landing pad |
| 0x0c | call-site[2].action | 00 | 0 = no action (unwinder continues) |
| 0x0d | action[0].filter | 01 | SLEB128 filter=1 -> catch, TType[1] |
| 0x0e | action[0].next | 00 | SLEB128 next=0 (end of chain) |
| 0x0f | (padding) | 00 | .align 4 alignment byte, not part of any table |
| 0x10-0x13 | TType[1] | 00 00 00 00 | RELA placeholder; .rela.gcc_except_table at 0x10 has R_X86_64_PC32 DW.ref._ZTIi |

TType lookup chain: `action.filter=1` -> `get_ttype_entry(info, 1)` -> `TType - 1*4`
= section + 0x10 -> pcrel to `DW.ref._ZTIi` slot (`.quad _ZTIi` in
`.data.rel.local`) -> `_ZTIi` (int's `type_info`). After linking, the same
location in `out/probe_catch_int.exe` becomes a real pcrel value (on this
machine `ac 1e 00 00`).

### 3.2 catch(...): 20 bytes (the shape we care about most)

`readelf -x .gcc_except_table out/probe_catch_all.O1.o`:

```text
0x00000000 ff9b1101 08040513 011b0500 00010000
0x00000010 00000000
```

Only two differences from catch(int):

| Offset | Field | Raw byte | Value / meaning |
|---|---|---|---|
| 0x09 | call-site[2].start | 1b | 0x1b (= .LEHB1, call __cxa_end_catch in landing pad) |
| 0x10-0x13 | TType[1] | 00 00 00 00 | no relocation at all -> decoded value 0 -> null type_info* -> catch-all |

Key points (source basis in section 8):

- `ttype_encoding` is still `0x9b`, not `0xff`; `ttype_table_offset=0x11`, not 0.
- The TType table does not disappear; it represents a null `type_info*` with
  "4-byte 0 + no relocation"; `action.filter=1` points to it, so the personality
  gets `catch_type == null` -> catch-all.
- Why 4-byte 0 rather than a pcrel 0: because `0x9b` includes indirect, a normal
  TType entry is a pcrel offset; libgcc's `read_encoded_value_with_base`
  special-cases `result == 0` (returns 0 directly, without pcrel/indirect), so
  "encoded value 0" = null pointer is legal (see the reference source in
  section 8).

### 3.3 cleanup-only: 12 bytes

`readelf -x .gcc_except_table out/probe_cleanup.O1.o`:

```text
0x00000000 ffff0108 05050c00 1c050000
```

| Offset | Field | Raw byte | Value / meaning |
|---|---|---|---|
| 0x00 | lpstart_encoding | ff | omit |
| 0x01 | ttype_encoding | ff | omit: TType offset field disappears entirely, no TType table |
| 0x02 | call_site_encoding | 01 | uleb128 |
| 0x03 | call_site_table_length | 08 | 8 bytes |
| 0x04 | call-site[1].start | 05 | 0x5 (.LEHB0) |
| 0x05 | call-site[1].length | 05 | 0x5 |
| 0x06 | call-site[1].landing_pad | 0c | 0xc (.L3, cleanup block: calls Guard::~Guard) |
| 0x07 | call-site[1].action | 00 | 0 = no action record, only cleanup |
| 0x08 | call-site[2].start | 1c | 0x1c (.LEHB1, call _Unwind_Resume in cleanup block) |
| 0x09 | call-site[2].length | 05 | 0x5 |
| 0x0a | call-site[2].landing_pad | 00 | 0 |
| 0x0b | call-site[2].action | 00 | 0 |

There is no action table after it (`action_table_start == section length 12`),
and no TType table.

---

## 4. Answers to the five field questions

a) Is each field fixed-width or uleb128? Is "3 `.byte` + 2 uleb128" right for the
header?

- Header (with TType table): `u8 lpstart_enc + u8 ttype_enc + uleb128
  ttype_table_offset + u8 call_site_enc + uleb128 call_site_table_length` -> 3
  `.byte` + 2 uleb128, yes.
- Cleanup case: `ttype_enc=0xff`, the TType offset field does not exist at all
  -> 2 `.byte` + 1 uleb128.
- Call-site table: start/len/landing_pad use `call_site_encoding` (gcc uses
  uleb128); the action field is always uleb128, independent of
  `call_site_encoding` (libsupc++/libc++abi always call `read_uleb128`).
- Action table records: filter/next are SLEB128 (signed), not uleb128, and not
  fixed `.byte`.
- TType table entries: fixed width per `ttype_encoding` (local `sdata4` -> 4
  bytes each).

b) Does LPStart encoding = `0xff` really mean "use function start"? Is the
measured byte `0xff`?

Yes. All three cases have `ff` as the first LSDA byte; in libsupc++
`parse_lsda_header()`, omit sets `info->LPStart = info->Start =
_Unwind_GetRegionStart(context)` (the FDE initial address). Further proof that
call-site start is relative to function start: symbol table `.LFB0=0`,
`.LEHB0=0x4`, `.LEHE0=0x9`, and `objdump -dr -j .text` shows the call
instruction at 0x4, while the LSDA writes `04 05`.

c) For catch-all, is the TType table offset 0? Does the whole TType table
disappear?

Neither. Measured `ttype_encoding=0x9b`, `ttype_table_offset=0x11`, and the table
has one 4-byte zero entry (no relocation). Catch-all is encoded as a null
`type_info*` entry, not by omitting the TType table. (If you forced
`ttype_encoding` to `0xff`, `action filter>0` could not be resolved; and
`filter=0` is cleanup in the ABI, so the personality would treat it as "cleanup
only" and catch-all would never catch the exception.)

d) Does landing pad 0 in the call-site table mean "no handler in this range" --
are there such entries in practice?

Yes; all three cases have a second entry with `landing_pad=0, action=0`:
catch-all has `start=0x1b len=5`, catch-int has `start=0x1c len=5`, cleanup has
`start=0x1c len=5`. Semantics: the PC falls inside the table but there is no
landing pad, so the personality returns `_URC_CONTINUE_UNWIND` (keep unwinding).
Another boundary: when the PC is completely outside the call-site table,
`__gxx_personality_v0` goes `found_terminate` (`std::terminate`), so an emitter
must either cover every possibly-throwing PC or have its own personality
explicitly return CONTINUE for uncovered PCs.

e) What does the action table look like in catch(int)? How is TType indexed?
What is in cleanup -- 0 or something else?

- catch(int): `action_table` starts at LSDA+0x0d, bytes `01 00` = `(filter=1,
  next=0)` (two SLEB128 values). Call-site `action=1` -> `action_table + (1-1)`
  -> `filter=1` -> TType entry 1 (reverse index: `ttype_end - 1*4` =
  `LSDA+0x10`) -> pcrel `DW.ref._ZTIi` -> `_ZTIi`.
- catch-all: action record is the same bytes (`01 00`), but TType[1] is 0
  (null) -> catch-all.
- cleanup: the action table is completely empty (0 bytes); call-site `action=0`
  and landing pad non-zero; the personality takes the `action_record == 0`
  branch -> `found_cleanup`, phase 2 only cleans up and does not catch.

---

## 5. Hand-written assembly verification (mini.S series) and the trade-off of omitting DW.ref

### 5.1 Hand-written catch-all LSDA is byte-identical to gcc

mini.S is the minimal function with "0x9b indirect personality + hand-written
20-byte LSDA" (layout deliberately aligned with the gcc catch-all case: call at
+0x4 length 5, landing pad at +0x13, second protected range +0x1b length 5,
function length 0x27).

Measured (out/gen.log section 6; the same assertions are in check.sh):

```text
[byte-identical] .gcc_except_table: mini_indirect.o == probe_catch_all.O1.o (20 bytes)
                 ff9b110108040513011b05000001000000000000
[byte-identical] .eh_frame: mini_indirect.o == probe_catch_all.O1.o (64 bytes)
                 1c00000000000000017a504c5200017810079b000000001b1b0c070890010000
                 1c0000002400000000000000270000000400000000440e104e0a0e08410b0000
```

In other words: `.cfi_personality` / `.cfi_lsda` directives + `.section
.gcc_except_table` with a hand-written LSDA is fully feasible; the assembler
and linker accept it, and the output can be byte-identical to gcc.

### 5.2 Personality pointer: direct 0x1b (omit DW.ref) vs indirect 0x9b

Four variants:

| File | Spelling | Points to |
|---|---|---|
| mini.S | `.cfi_personality 0x9b, DW.ref.mini_personality` + 8-byte slot | the personality in this file |
| mini_direct.S | `.cfi_personality 0x1b, .Lmini_pers` | a local function symbol in this file |
| mini_direct_xo.S | `.cfi_personality 0x1b, ext_personality` | a function defined in another .cpp (same executable) |
| mini_direct_ext.S | `.cfi_personality 0x1b, __gxx_personality_v0` | a function in libstdc++.so (cross-shared-library) |

Link matrix measurements (out/gen.log section 7; check.sh reruns and asserts
them):

```text
[OK]   mini_indirect_pie / mini_indirect_nopie / mini_indirect_shared      (0x9b + DW.ref)
[OK]   mini_direct_pie / mini_direct_nopie / mini_direct_shared            (0x1b local symbol)
[OK]   mini_direct_xo_pie / mini_direct_xo_nopie                           (0x1b another TU in same executable)
[FAIL] mini_direct_ext_pie
   /usr/bin/ld: out/mini_direct_ext.o: relocation R_X86_64_PC32 against symbol
   "__gxx_personality_v0@@CXXABI_1.3" can not be used when making a PIE object; recompile with -fPIE
[FAIL] mini_direct_ext_shared
   /usr/bin/ld: out/mini_direct_ext.o: warning: relocation against
   "__gxx_personality_v0@@CXXABI_1.3" in read-only section ".eh_frame"
   /usr/bin/ld: ... relocation R_X86_64_PC32 against symbol "__gxx_personality_v0@@CXXABI_1.3"
   can not be used when making a shared object; recompile with -fPIC
[OK]   mini_direct_ext_nopie     (not recommended to rely on: 0x1b direct to a shared-library symbol is accepted by ld under no-pie)
```

Conclusions:

- `.cfi_lsda 0x1b` + local `.LLSDA` label: works (gcc emits this too; mini also
  verified).
- personality with `0x1b` directly pcrel to a function defined in the same
  executable (local symbol or another TU): links, tested with PIE/no-pie/shared;
  can omit the DW.ref indirection layer.
- personality from a shared library (or any symbol not addressable at link
  time): PIE and `-shared` are rejected by ld (R_X86_64_PC32 cannot be used for
  PIE/shared); in that case gcc's `0x9b` + DW.ref scheme is required.
- Recommendation: the emitter should use `0x9b` + DW.ref uniformly
  (gcc-compatible). Once the runtime personality's link form is settled, if it
  lives in the same executable and does not need cross-.so reuse, switching to
  `0x1b` to save a layer can be reconsidered.

### 5.3 A dangerous "links but semantically wrong" spelling

`.cfi_personality 0x9b, <function symbol>` (`0x9b` pointing directly at the
function body, with no pointer slot): GAS/ld report no error; measured
`mini_9b_wrong.o` links successfully, with CIE augmentation data
`9b 17 00 00 00 1b 1b` (pcrel to `.text+0x2a`, i.e. the function code itself).
At runtime the unwinder dereferences that address as a `void*` -> crash/UB. The
operand after `0x9b` must be a "slot pointing to a function pointer", not the
function body.

---

## 6. Minimal checklist for implementers

### 6.1 Emission order (pseudo assembly)

```asm
    .text
    .globl  f
f:
.LFB0:
    .cfi_startproc
    .cfi_personality 0x9b, DW.ref.__pa_personality_v0   # 4-byte pcrel (indirect, points to the 8-byte slot below)
    .cfi_lsda 0x1b, .LLSDA0                             # 4-byte pcrel (direct, points to LSDA)
    subq    $8, %rsp
    .cfi_def_cfa_offset 16
.LEHB0:
    call    maybe_throw@PLT          # call in try.body
.LEHE0:
    movl    $1, %eax
.Lret:
    addq    $8, %rsp
    ret
.Llp:                               # landing pad: personality phase 2 jumps here
    movq    %rax, %rdi
    call    pa_begin_catch           # if this can also throw, a second call-site record is needed
.LEHB1:
    call    pa_end_catch
.LEHE1:
    movl    $2, %eax
    jmp     .Lret
    .cfi_endproc
.LFE0:

    # ---- personality pointer slot (required by 0x9b; gcc uses .data.rel.local) ----
    .section .data.rel.local,"aw",@progbits
    .align 8
DW.ref.__pa_personality_v0:
    .quad   __pa_personality_v0

    # ---- LSDA (20-byte catch-all form) ----
    .section .gcc_except_table,"a",@progbits
    .align 4
.LLSDA0:
    .byte   0xff                        # LPStart enc = omit -> use FDE region start
    .byte   0x9b                        # TType enc = indirect|pcrel|sdata4
    .uleb128 .LLSDATT0-.LLSDATTD0       # TType table offset (to the "end" of the table, reverse indexed)
.LLSDATTD0:
    .byte   0x01                        # call-site enc = uleb128
    .uleb128 .LLSDACSE0-.LLSDACSB0      # call-site table byte length
.LLSDACSB0:
    # entry 1: protected range -> landing pad, action=1 (catch)
    .uleb128 .LEHB0-.LFB0               #   start (relative to function start)
    .uleb128 .LEHE0-.LEHB0              #   length
    .uleb128 .Llp-.LFB0                 #   landing pad (relative to LPStart)
    .uleb128 0x1                        #   action = 1
    # entry 2: possibly-throwing call inside the landing pad -> no landing pad (covered to avoid terminate)
    .uleb128 .LEHB1-.LFB0
    .uleb128 .LEHE1-.LEHB1
    .uleb128 0
    .uleb128 0
.LLSDACSE0:
    .byte   0x1                         # action[0].filter = 1 (SLEB128) -> TType[1]
    .byte   0x0                         # action[0].next = 0 (SLEB128)
    .align 4
    .long   0                           # TType[1] = 4-byte 0, no relocation => catch(...)
.LLSDATT0:
```

### 6.2 Numeric quick reference (recompute per function layout)

- Header 5 bytes: `ff`, `9b`, `uleb(ttype_offset)`, `01`, `uleb(cs_len)`.
- Under this layout: cs table starts at 0x05; `cs_len = 4 x entry count` (2
  entries -> 0x08); action table start = 0x05 + cs_len (2 entries -> 0x0d); one
  action record is 2 bytes (`01 00`); `.align 4` may add 0-3 bytes; the TType
  entry is 4 bytes (`00 00 00 00`) at the end.
- `ttype_offset = total LSDA bytes - 3` (this layout: 20 - 3 = 17 = 0x11). Note
  that `ttype_offset` is relative to "the end of that uleb field" (= LSDA+0x03)
  and points to the table end, not the table head.
- Each call-site entry: 3 `call_site_encoding` fields (gcc uses uleb128) + 1
  fixed uleb128 action.

### 6.3 What the personality must read (corresponding to this LSDA)

```text
1) LPStart: enc==0xff -> function start (_Unwind_GetRegionStart);
2) ttype_enc==0x9b -> read uleb off, TTEnd = current position + off;
3) cs_enc=0x01, read uleb cs_len -> ActionTable = current position + cs_len;
4) walk call-sites (until ActionTable): read start/len/lp/action;
   if PC in [RegionStart+start, +len): lp==0 -> CONTINUE_UNWIND;
   action==0 -> only cleanup in this range (phase1 CONTINUE, phase2 INSTALL_CONTEXT then _Unwind_Resume again);
   action>0 -> from ActionTable + (action-1) read (SLEB filter, SLEB next):
      filter==0 -> cleanup; filter>0 -> catch: type = reverse-indexed TType[filter] (0 means catch-all);
      next!=0 -> continue to next record (+next).
5) phase1 finds a match -> return _URC_HANDLER_FOUND (and save landing pad/context);
   phase2 reaches this frame -> return _URC_INSTALL_CONTEXT (otherwise it will not jump to the landing pad);
   no handler/cleanup -> _URC_CONTINUE_UNWIND.
```

### 6.4 If only a first end-to-end run is needed, a simpler form works (only with a custom personality)

A custom personality can define "landing pad = catch-all" for itself, omitting
the action table and TType table:

```text
ff ff 01 04 <start> <len> <lp> 00     # 8 bytes: LPStart omit / TType omit / cs enc uleb / len 4 / 1 entry
```

Cost: this LSDA cannot be correctly interpreted by `__gxx_personality_v0`
(different filter semantics), so it cannot be cross-checked by swapping in the
libstdc++ personality. Recommendation: emit the GCC-compatible 20-byte form from
6.1 first, and discuss simplification after end-to-end works.

---

## 7. Pitfalls hit (all measured)

1. An action table record was mistaken for a count: `.byte 0x1` / `.byte 0x0`
   is `(filter=1, next=0)`, two SLEB128 values, not a count. Action table
   length can only be inferred from the call-site action index + TType table
   start, not from a "length field".
2. catch-all is not "the type table degrades to empty": it is a TType table
   entry with value 0. Emitting `ttype_enc=0xff` or `filter=0` makes runtime
   `catch(...)` a cleanup, so the exception is never caught.
3. In the `.o`, a TType zero entry and a normal entry look identical in
   `readelf -x` (both 0): the RELA placeholder is 0. You must inspect
   `.rela.gcc_except_table` for relocations to distinguish them: catch(int) has
   `R_X86_64_PC32 DW.ref._ZTIi` at 0x10; catch-all has none. A hexdump alone
   leads to the wrong conclusion.
4. The TType table offset points to the "end" of the table: entry i is at
   `ttype_end - i*4`. Reading it as "table head + (i-1)*4" reads outside the
   table for catch(int) and misreads catch-all.
5. There is `.align 4` padding between the action table and the TType table: the
   0x0f byte in catch cases is padding, not an action record and not part of
   the TType table. Do not hard-parse by "action table length".
6. `.cfi_personality 0x9b` means "indirect": the operand must be an 8-byte
   pointer slot. A direct function symbol assembles/links (measured
   `mini_9b_wrong`), but at runtime the function code is dereferenced as an
   address. Hand-written assembly must emit the `DW.ref.*` slot itself; GAS
   does not generate it.
7. Scope of `0x1b` direct personality: functions defined in the same executable
   (any TU) work; pointing at a shared-library symbol is rejected by ld for PIE
   and `-shared` (R_X86_64_PC32 cannot be used for PIE/shared); no-pie passes,
   but do not rely on it. A cross-.so personality must use `0x9b` + DW.ref.
8. PC outside the call-site table = terminate (for the gcc personality):
   `__gxx_personality_v0` goes `found_terminate` outside `found_something`. If
   the landing pad calls a possibly-throwing function, another call-site record
   must be emitted; otherwise a second throw causes `std::terminate`. Measured:
   gcc's catch-all/catch-int/cleanup all emit an extra record for calls in the
   landing pad (second protected range).
9. The augmentation data shown by `readelf -wf` in a `.o` is unrelocated 0: you
   need `readelf -rW` (`.rela.eh_frame`) to see what personality/LSDA point to.
   Values like `cf ff ff ff` in `readelf -x` are the P part of `S + A - P`, not
   meaningful values.
10. gcc defaults to PIE (Debian g++ defaults to `-pie`): that is why gcc needs
    the DW.ref indirection (personality is in libstdc++.so, which cannot be
    addressed PC-relative). If our runtime personality is statically linked
    into the executable, theoretically this layer could be omitted; but for
    consistency with gcc output/toolchain, use `0x9b` first.
11. `objdump -s -j .gcc_except_table` and `readelf -x` both note "relocations
    not applied"; dumped fields may be placeholder 0. Inspect `.rela` together.
12. Old reference docs mislead: `itanium-cxx-abi.github.io/cxx-abi/exceptions.pdf`
    is the old "C++ A.01.15" version (1999); its section 7.3.1 LSDA header is
    "self-relative offset + low 4-bit flags", inconsistent with modern
    GCC/LSB DWARF encoding, so do not copy it. The modern format follows the
    libsupc++/libc++abi implementations (both agree; see section 8).

---

## 8. Implementation basis (cross-check)

The byte-level definition of modern LSDA is not in Itanium ABI's `abi-eh.html`
(which mainly specifies the personality contract), but is a de facto standard.
The two independent implementations below agree completely, and every semantic
in this report was checked against them:

- GCC libstdc++ `__gxx_personality_v0`:
  https://github.com/gcc-mirror/gcc/blob/master/libstdc++-v3/libsupc++/eh_personality.cc
  - `parse_lsda_header()`: LPStart encoding / TType encoding + offset / call-site
    encoding + length / action table position;
  - `get_ttype_entry()`: `info->TType - i * size_of_encoded_value(ttype_encoding)`
    (reverse index);
  - call-site loop: match when `ip < info.Start + cs_start + cs_len`,
    `landing_pad = LPStart + cs_lp`;
  - `action_record == 0 && landing_pad != 0` -> `found_cleanup`;
  - action loop: `ar_filter == 0` -> cleanup, `> 0` -> catch, null `catch_type`
    -> catch-all (source comment: `// Null catch type is a catch-all handler`);
    continue to the next record when `ar_disp != 0`.
- LLVM libc++abi `cxa_personality.cpp` (comments draw the LSDA layout directly:
  "actionEntry == 0 -> cleanup", "ttypeIndex == 0 : cleanup", "Nth type_info* ...
  ttypeIndex == N", "0 means catch(...)"):
  https://github.com/llvm/llvm-project/blob/main/libcxxabi/src/cxa_personality.cpp
- DWARF encoding constants and `read_encoded_value_with_base`'s special case
  for `result == 0`: libgcc `unwind-pe.h`:
  https://gcc.gnu.org/git/gitweb.cgi?p=gcc.git;a=blob_plain;f=libgcc/unwind-pe.h;hb=HEAD
  (`DW_EH_PE_udata4=0x03`, `DW_EH_PE_sdata4=0x0B`, `DW_EH_PE_pcrel=0x10`,
  `DW_EH_PE_indirect=0x80`; only when `result != 0` are the pcrel addition and
  indirect dereference applied).
- personality contract (phase1/phase2/return codes/landing pad arguments):
  Itanium C++ ABI, Exception Handling, section 2.5.2:
  https://itanium-cxx-abi.github.io/cxx-abi/abi-eh.html

---

## 9. Reproduction and artifacts

```bash
cd tools/lsda_ref
bash gen.sh      # recompile + dump + per-field decode (all written to out/)
bash check.sh    # recompile + hard-coded byte assertions + link matrix assertions; exit 0 means all pass
```

Local measurement: `GEN_EXIT=0  CHECK_EXIT=0` (clean directory, from zero).

Files:

| File | Purpose |
|---|---|
| probe_catch_int.cpp / probe_catch_all.cpp / probe_cleanup.cpp | Three gcc reference cases |
| probe_main.cpp | `main` + external symbol stubs for linking reference cases/mini |
| mini.S | Hand-written catch-all LSDA + `0x9b` indirect personality (byte-identical to gcc) |
| mini_direct.S | Same, but `0x1b` directly points to a local personality |
| mini_direct_xo.S | `0x1b` directly points to a personality in another TU |
| mini_direct_ext.S | `0x1b` directly points to shared-library `__gxx_personality_v0` (verifies ld rejects it) |
| decode_eh_lsda.py | Custom ELF64 parser + `.eh_frame`/LSDA per-field decoder (`--json` used by check.sh) |
| gen.sh | Rebuild all dumps in one shot and print the decode |
| check.sh + check_assert.py | Hard assertions (key bytes, link matrix), reproducible verification |
| out/ | All generated artifacts (`gen.sh` can rebuild them at any time; need not be committed) |

Worth reading directly (after `gen.sh` rebuilds them):

- out/probe_catch_all.objdump_s_except_table.txt, out/probe_catch_all.readelf_x_except_table.txt: raw bytes
- out/probe_catch_all.readelf_wf.txt: personality/LSDA encodings in `.eh_frame`
- out/probe_catch_all.objdump_dr_text.txt: real addresses for `.LEHB/.LEHE/.L4`
- out/probe_catch_all.readelf_r.txt: relocations (TType entry, personality slot, LSDA pointer)
- out/probe_catch_all.decode.txt: per-field decode (with verification results)
- out/mini_indirect.decode.txt, out/mini_direct*.decode.txt: decode and link conclusions for the hand-written variants

---

> Cross-check appendix (independent verdict on the emitted bytes): see
> [CROSSCHECK_M2.md](CROSSCHECK_M2.md).
