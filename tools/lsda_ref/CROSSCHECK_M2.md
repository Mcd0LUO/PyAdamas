# Cross-check: LSDA emitted by the earlier fixtures (independent decoder + independent verdict)

> Subject: the 5 LSDA byte blobs emitted by `z1_step2.S` / `z1_step3.S` /
> `z1_broken_lsda.S` under `tests/exc/z1_rt/`, plus the `.eh_frame` augmentation
> from the hand-written assembly in the same directory.
>
> Note: this cross-check examined the earlier private LSDA form
> (`ttype_encoding=0xff`, action index 1, action record `(filter, 0)`). The
> `z1_rt` fixtures were later upgraded to the GCC-compatible catch-all form
> (`ff 9b ...`, action `(filter=1, next=0)` + null TType entry); the byte tables
> in sections 1, 2, and 4 record the historical measurements of the earlier
> form. The replica fixtures under `crosscheck_m2/` still use the old form for
> the runtime verdict in section 3.
>
> Method: read-only on `tests/exc/` sources -> recompile with gcc into
> `tools/lsda_ref/out/crosscheck_m2/` -> decode every field with this
> directory's own `decode_eh_lsda.py` (without taking the emitter's conclusions)
> -> runtime verdict with libstdc++'s `__gxx_personality_v0`.
>
> Reproduce: `bash tools/lsda_ref/crosscheck_m2.sh` (all evidence under
> `out/crosscheck_m2/`).
>
> Environment: gcc/g++ 14.2.0-19, binutils 2.44, libstdc++.so.6, libgcc_s.so.1.

## 0. Conclusions (verdict first)

1. **Byte structure: ABI-legal.** 4 of the 5 segments (step2, step3
   handler/cleanup/nopad) have header fields fully conforming to the Itanium
   ABI; with `ttype_encoding = 0xff` they got "the TType offset field disappears
   entirely" **right** (the byte right after 0xff is the call-site encoding byte
   0x01). The action record `(filter=0, next=0)` is itself a legal ABI record.
2. **Semantics: not an ABI handler, but their custom interpretation.** The ABI
   says `filter=0` in an action record is **cleanup** (phase 1 does not claim a
   handler); catch-all must be `filter>0` + a null `type_info*` entry in the
   TType table (`ttype_encoding` cannot be 0xff). Their personality "only checks
   whether the call-site action index != 0 and does not read the action table
   filter" -- that is a private convention.
3. **Measured with the real `__gxx_personality_v0`**: the earlier "handler" bytes
   (action=1, record filter=0) are treated as **cleanup** by the gcc personality:
   phase 1 does not catch, phase 2 only runs the landing pad (measured landing
   pad runs once), and the exception continues to the outer `catch(int)`
   (measured caught=7). Changing the action record to filter=1 (still under
   ttype=0xff) makes phase 1 directly **SIGABRT** (backtrace:
   `__gxx_personality_v0 -> abort`).
4. **The 0xfe negative case is not "legal but different meaning", it is
   structurally invalid.** Because `0xfe != 0xff`, the TType offset field
   "reappears": the immediately following `0x01` is consumed as the TType
   offset, so the call-site encoding is read as `0x04` (=DW_EH_PE_udata8), and
   the call-site table then goes out of bounds (table length 8 bytes, but each
   entry needs at least 3x8 bytes). It tests that their own validator reports an
   ENCODING error, not "how the ABI handles a bad encoding" -- libstdc++ would
   over-read here rather than report a clean error.
5. **Interoperability will be an obstacle.** To connect the ttype=0xff scheme to
   real C++ exceptions (cimport), at least the following are missing: type
   table/type matching, filter semantics, and the
   `__cxa_exception`/`_UA_HANDLER_FRAME` protocol. There is another independent
   hazard: the PC of `call _Unwind_Resume` in the cleanup frame's landing pad is
   not covered by the call-site table (measured to go `found_terminate` under
   the gcc personality); GCC emits an extra "lp=0" protected range -- this is
   independent of the ttype encoding, but is also a "not identical to gcc"
   hazard.

---

## 1. Real bytes from recompilation (different from the bytes quoted earlier)

Recompiling the `tests/exc/z1_rt/` sources with `gcc -c -Wa,-L` (without
modifying the original files) and running
`readelf -x .gcc_except_table`:

| Fixture | Earlier quoted bytes | Recompiled bytes at the time | Note |
|---|---|---|---|
| z1_step2 | `ff ff 01 04 08 0e 1d 01 00 00 00 00` | `ff ff 01 04 08 17 26 01 00 00 00 00` | Same structure; len=0x17, lp=0x26 (the quoted 0x0e/0x1d do not match the source at that time and may have come from an older version). The conclusion is unaffected. |
| z1_step3 handler | `ff ff 01 04 08 09 18 01 00 00 00 00` | same as left | 12 bytes = 10-byte LSDA + 2 bytes of `.align 4` padding. |
| z1_step3 cleanup | `ff ff 01 04 08 09 18 00 00 00 00` (11 bytes) | `ff ff 01 04 08 09 18 00` (8 bytes) | Of the quoted 11 bytes, the trailing three 0 bytes are not part of this LSDA (padding/following data). |
| z1_step3 nopad | `ff ff 01 04 08 09 00 00` | same as left (8 bytes) | Agrees. |
| z1_broken_lsda | `ff fe 01 04 08 09 18 01 00 00 00 00` | same as left (12 bytes) | Agrees. |

These values are the earlier private form; current fixtures emit the
GCC-compatible `ff 9b ...` form instead.

---

## 2. Per-field decode (this directory's `decode_eh_lsda.py`)

### 2.1 z1_step2 (actual bytes at the time) -- structurally legal, semantics are cleanup

```text
Offset Byte    Field                        Meaning
0x00 ff        lpstart_encoding             DW_EH_PE_omit -> LPStart = FDE region start
0x01 ff        ttype_encoding               DW_EH_PE_omit -> no type table; TType offset field absent
0x02 01        call_site_encoding           DW_EH_PE_uleb128
0x03 04        call_site_table_length       4 bytes (1 entry)
0x04-0x07      08 17 26 01                  start=8, len=0x17, landing_pad=0x26, action=0x1
0x08-0x09      00 00                        action record (filter=0, next=0)
0x0a-0x0b      00 00                        .align 4 padding (not part of any table)
```

- Matches the source symbols: start=8 (`.LEHB_step2` relative to function start),
  len=0x17 (continuous protected range of the three calls), landing_pad=0x26
  (`z1_step2_lp`), action=1.
- ABI verdict: **header legal; action record `(filter=0,next=0)` is "cleanup" in
  the ABI**, not catch-all.
- Logical length 0xa (10 bytes); the trailing 2 bytes are `.align 4` padding.

### 2.2 z1_step3 handler / cleanup / nopad

```text
handler: ff ff 01 04 | 08 09 18 01 | 00 00 | 00 00
         LPStart omit | TType omit | cs enc=uleb | cs len=4
         start=8 len=9 lp=0x18 action=1 | action(filter=0,next=0) | pad 2B
cleanup: ff ff 01 04 | 08 09 18 00
         start=8 len=9 lp=0x18 action=0        (action=0 = no action record, pure cleanup)
nopad:   ff ff 01 04 | 08 09 00 00
         start=8 len=9 lp=0     action=0        (lp=0 = this range has no landing pad)
```

- All three: `ttype_encoding=0xff`, the TType offset field really is absent, and
  the next byte is the call-site encoding 0x01 -- **they got this right**.
- ABI verdict: the handler segment is also **cleanup** in the ABI (filter=0); the
  cleanup segment is legal as is (action=0); the nopad segment is legal (lp=0,
  action=0 = no landing pad, unwinder passes through).
- The name "handler" only holds under their own personality semantics (action
  index != 0 -> HANDLER_FOUND).

### 2.3 z1_broken_lsda (0xfe) -- structurally invalid

```text
Offset Byte  Field                       Decoder result
0x00 ff   lpstart_encoding          omit
0x01 fe   ttype_encoding            0xfe = indirect + 0x0e (undefined format in the low 4 bits) -> invalid encoding
0x02 01   ttype_table_offset        <- because 0xfe != 0xff, this field "reappears" and consumes the original 0x01 as offset=1
0x03 04   call_site_encoding        read as 0x04 = DW_EH_PE_udata8 (field width 8 bytes)
0x04 08   call_site_table_length    8 bytes, but under udata8 each entry needs at least 3x8 bytes + action -> out of bounds
```

Verdict: **structurally invalid** (not "legal but different meaning"). Changing
0xff to 0xfe is not just a different encoding value: it changes the
**existence/alignment** of subsequent fields and misaligns the whole header
parse. Their negative case asserts their own `PA_LSDA_ERR_ENCODING`, which only
proves their own validator works; libstdc++ encountering the same bytes parses
0x04 as udata8 and over-reads, without giving a clean "invalid encoding" error.

---

## 3. Key verdict: the ABI meaning of this combination + libstdc++ measurements

### 3.1 ABI / libsupc++ source (gcc master, libstdc++-v3/libsupc++/eh_personality.cc)

- Header parsing (`parse_lsda_header`):
  `if (info->ttype_encoding != DW_EH_PE_omit) { ... read_uleb128 ...; info->TType = p + tmp; } else info->TType = 0;`
  -> with 0xff, the TType offset field is indeed not read (the emitter agrees
  with the ABI on this point).
- Action record interpretation (personality scanning the action table):
  `if (ar_filter == 0) { /* Zero filter values are cleanups. */ saw_cleanup = true; }`
  `else if (ar_filter > 0) { /* Positive filter values are handlers. */ catch_type = get_ttype_entry(&info, ar_filter); ...}`
  `// Null catch type is a catch-all handler`
  -> **filter=0 is cleanup, not a handler**; catch-all must have filter>0 and a
  TType entry that decodes to null.
- When the call-site action index is 0:
  `// If ip is present, has a non-null landing pad, and a null action table offset, then there are only cleanups present. ... found_type = found_cleanup;`
  i.e. action index != 0 only means "there is an action record"; the record's
  content (filter) decides handler vs cleanup.

### 3.2 What happens with filter>0 when ttype_encoding=0xff

- `get_ttype_entry`:
  `i *= size_of_encoded_value(info->ttype_encoding); ... read_encoded_value_with_base(info->ttype_encoding, info->ttype_base, info->TType - i, &ptr);`
- libgcc/unwind-pe.h:
  `if (encoding == DW_EH_PE_omit) return 0;  /* size_of_encoded_value */`
  -> with ttype=0xff, size=0, i=0, and `info->TType` is 0; then the
  `switch (encoding & 0x0f)` in `read_encoded_value_with_base(0xff, ...)` falls
  to `default: __gxx_abort();`
  -> **filter>=1 + ttype=0xff = immediate abort** (not "type not found", and not
  catch-all).

### 3.3 Runtime measurements (replica fixtures in `crosscheck_m2/`, using `__gxx_personality_v0`)

The replica fixtures make the LSDA in the earlier byte form (ttype=0xff,
action=1, action record `(filter,0)`), use gcc's
`0x9b + DW.ref.__gxx_personality_v0` for the personality, and have a real C++
`catch (int)` on the outside:

| Variant | Measured result | Meaning |
|---|---|---|
| action record filter=0 (the earlier "handler" bytes) | exit code 0; stderr `[driver] caught=7 m2_lp_runs=1` | The gcc personality treats this frame as **cleanup**: the landing pad runs once in phase 2, and the exception continues to the outer catch. **Not a handler.** |
| action record filter=1 | exit code 134 (SIGABRT); gdb backtrace: `__cxa_throw -> _Unwind_RaiseException -> __gxx_personality_v0 -> abort` | In phase 1, `get_ttype_entry` goes to `__gxx_abort`. |

One additional pitfall measured along the way (independent of the ttype
encoding, but also "gcc would not emit this"):

In a cleanup frame's landing pad, `call _Unwind_Resume` must be covered by a
call-site record with landing pad=0; otherwise, during `_Unwind_Resume`, the
personality gets an "out-of-table PC" -> `found_terminate` -> `std::terminate`.
When first replicating without the second protected range, the measured result
was `terminate called after throwing an instance of 'int'` (gdb:
`_Unwind_Resume -> __gxx_personality_v0 -> __cxa_call_terminate`); only after
adding the second range did the behavior match expectations. The earlier
z1_step3 cleanup fixture has only one call-site record; it works under its own
personality (which treats a miss as CONTINUE), but with the gcc
personality/unwinder it terminates. GCC emits a second protected range for such
frames.

More importantly: the earlier handler landing pads (`z1_step2_lp` /
`z1_step3_handler_lp`) **return normally via `ret`**, not via `_Unwind_Resume`.
Under the gcc personality these frames are treated as cleanup, and "a cleanup
landing pad returning normally" is an illegal path (unwinding is cut short, the
exception object leaks, subsequent behavior is undefined). So "swapping in the
gcc personality still works" does not hold -- only cleanup-shaped frames barely
work.

---

## 4. .eh_frame FDE augmentation: `.cfi_lsda 0x1b` + `.cfi_personality 0x1b, pa_personality`

Recompiled `.o` (`readelf -x .eh_frame` / `readelf -wf`):

```text
CIE: Augmentation "zPLR"
     augmentation data = 1b 00 00 00 00 1b 1b
       [0]=1b personality encoding = DW_EH_PE_pcrel|DW_EH_PE_sdata4 (direct pointer)
       [1..4] personality pointer field (RELA placeholder 0 in .o; reloc @0x13 -> pa_personality)
       [5]=1b LSDA pointer encoding = pcrel|sdata4
       [6]=1b FDE initial address encoding = pcrel|sdata4
FDE: augmentation data length=4; LSDA pointer field reloc -> .gcc_except_table+{0, 0xc, 0x14}
```

The only difference from gcc is the personality encoding field:

```text
gcc    : 9b 00 00 00 00 1b 1b   -> 0x9b = indirect|pcrel|sdata4, points to a DW.ref pointer slot; the slot holds the function address
earlier: 1b 00 00 00 00 1b 1b   -> 0x1b = pcrel|sdata4, points directly at the pa_personality function body
```

The LSDA pointer encoding / FDE encoding are both 0x1b, with no difference.

The reason: gcc's personality is in libstdc++.so (a shared-library symbol cannot
be addressed PC-relative at link time), so it must go through the DW.ref
indirection layer; the earlier `pa_personality` was statically linked into the
same executable from `rt_personality.o`, so a direct 0x1b reference works.

PIE / non-PIE difference (two builds made the same way as their `run.sh`;
post-link CIE augmentation data):

```text
-no-pie : 1b 3d dd ff ff 1b 1b
-pie    : 1b ad de ff ff 1b 1b
```

**The encoding bytes are completely identical** (`0x1b, 0x1b, 0x1b`); only the
4-byte pcrel pointer value in the middle differs, which is expected.

Limitation: once the personality is placed in a shared library (or any symbol
not addressable at link time), a direct 0x1b reference makes ld reject PIE /
`-shared` linking (`R_X86_64_PC32 against shared symbol`; see the measured error
in FINDINGS.md section 5.2). That is: this earlier 0x1b spelling works only while
the runtime personality and code are statically linked into the same executable;
if the runtime later becomes a .so, `.cfi_personality` must go back to gcc's
`0x9b` + DW.ref.

Current fixtures use `0x9b` + a runtime slot (`z1_personality_slot`), as
described in [tests/exc/z1_rt/README.md](../../tests/exc/z1_rt/README.md).

---

## 5. Overall verdict (is it ABI-legal or not?)

- **Table structure: legal** (header, 0xff omitting the TType offset, call-site
  table, and `(0,0)` action record all conform to the ABI).
- **Handler semantics: a custom extension, not ABI semantics.** "Call-site action
  index != 0 means catch-all handler" is a private convention of
  `pa_personality`; the ABI only recognizes the `filter` in the action record:
  filter=0 -> cleanup, filter>0 -> catch (look up TType), filter<0 -> exception
  spec. Parsing the same bytes with the gcc personality degrades all these
  "handler" frames to cleanup.
- Therefore it cannot be described as "ABI-legal, just not identical to gcc";
  more accurately: **the byte container is ABI-legal, but the meaning of
  "handler" is a project-specific extension; it does not interoperate with
  gcc/libstdc++ exception semantics.**
- **Interop risks (cimport calling C++ code)**:
  1. When our frames are on a C++ exception unwinding path, the gcc personality
     does not treat our catch-all as a handler (only as cleanup), so "C++ code
     throws, caught at the cimport boundary" does not hold without an
     ABI-compatible LSDA;
  2. When handling C++ exceptions, we have no type table/filter, so we cannot do
     typed catch matching or align with the `__cxa_exception`
     handlerCount/rethrow/`_UA_HANDLER_FRAME` protocol;
  3. If we switch to the libstdc++ personality in the future (even only for test
     comparison), the handler semantics of all 5 existing fixture segments
     change, and the cleanup fixture additionally terminates because the resume
     call in the landing pad is not covered by a call-site record.
- Recommendation: if cimport interop is to remain possible, upgrade the
  emitted format to the GCC-compatible
  `ttype_encoding=0x9b + TType table (catch-all uses a 4-byte 0 entry) + action filter>0`,
  add filter/TType parsing and type matching to the personality, and add a
  call-site record for the "call inside the landing pad" on cleanup frames. If
  it is decided in the short term that "only our own exceptions are supported,
  no C++", the current scheme can continue to be used, but the docs must clearly
  mark it as a **private ABI extension** and not claim "Itanium ABI compatible".

---

## 6. Reproduce

```bash
bash tools/lsda_ref/crosscheck_m2.sh     # recompile + dump + per-field decode + runtime verdict
```

Key evidence files (all under `out/crosscheck_m2/`):

- `fixtures/z1_step2|z1_step3|z1_broken_lsda.{readelf_x_except_table,readelf_wf,readelf_r}.txt`: raw bytes/relocations
- `fixtures/z1_step*.decode.txt`: per-field decode by this directory's decoder (including structural-invalid verdicts)
- `build_pie/readelf_wf.txt`, `build_nopie/readelf_wf.txt`: CIE augmentation data after PIE/non-PIE linking
- `m2_cleanup_semantics.err`, `m2_filter1.err`: runtime results under the libstdc++ personality
- `refs/eh_personality.cc`, `refs/unwind-pe.h`: source referenced by this report (gcc master)
