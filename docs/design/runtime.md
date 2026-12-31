# Runtime

> Migration note: historic C file paths in this document refer to the pre-migration
> layout; current kernels live in `runtime/selfhost/*.py` and remaining C units in `runtime/`.

The runtime is split by responsibility into `runtime/rt_*.c`: allocation, pools and the live index in `rt_core.c`, reference counting in `rt_rc.c`, collection in `rt_gc.c`, temporary roots in `rt_tempstack.c`; exception objects and the handler stack in `rt_exc.c`, zero-cost exception glue in `rt_eh.c`, and the personality routine in `rt_personality.c`; generators in `rt_gen.c`, coroutines/event loop in `rt_async.c` / `rt_task.c` / `rt_fd.c`, async generators in `rt_agen.c`, and vthreads in `rt_vthread.c`; strings/lists/dicts/slices/big integers/buffers/complex numbers in `rt_str.c` / `rt_list.c` / `rt_dict.c` / `rt_slice.c` / `rt_big.c` / `rt_buffer.c` / `rt_complex.c`; classes and unknown dispatch in `rt_class.c` / `rt_any.c` / `rt_del.c`; file/time/random/os/subprocess; itertools/collections/json/re/format/functools/deque/datetime; C FFI in `rt_cffi.c`; P4 language gaps in `rt_lang.c`; hashing/Base64 in `rt_hash.c`; debugging/traceback in `rt_debug.c` / `rt_diag.c`; templates in `rt_templ.c`. Shared interfaces live in `runtime/rt_internal.h`. The parts are compiled as relocatable objects and merged with `ld -r` into `rt.o`, which `pyadamas build` links into every generated program; the result depends only on libc and libm. **The PyAdamas compiler itself does not link it** (`PYADAMAS_RT_OBJ` only compiles the path into the binary for `cc` to use).

> The function tables below are a curated summary of common functions from the 0.287 era, not an exhaustive list; the compiler emits `call.rt pa_xxx` by name (see `e_call_rt` / `e_call_rt_void` in `src/lower/ir.py` and `src/backend/emit.py`). The authoritative list is the exported `pa_*` functions in `runtime/rt_*.c`; new or changed functions are recorded in the CHANGELOG.

## ABI conventions

Runtime functions are not called by users; they are called by generated code. There are only three rules:

1. All arguments and return values are passed as `int64_t` or `double`; pointers are passed as `int64_t`. No structs are passed by value.
2. Argument counts are fixed. Typed calls use their declared machine representation; dynamic calls can carry tags or require a heap-kind check.
3. Errors do not return error codes: recoverable runtime errors raise Python exceptions (`pa_raise_c` -> `exc_longjmp`, catchable by `try`); internal invariant errors and OOM call `panic_c`, which exits with `exit(1)`.

Because generated code keeps every value in an 8-byte stack slot, `int64_t` and pointers are naturally isomorphic; floats travel in xmm registers as `double` under the SysV calling convention.

## Object layout

**The hidden RC header is 32 bytes** (`_Static_assert(sizeof(PyAdamasRc) == 32)`). The payload pointer follows the header; `pa_rc_inc` / `pa_rc_dec` find the header 32 bytes before the payload pointer, and `h->rc` is at `p - 16`.

```c
typedef struct PyAdamasRc {
    struct PyAdamasRc* next;   /* +0  heap chain */
    struct PyAdamasRc* prev;   /* +8 */
    uint32_t rc;               /* +16 refcount; 0x80000000 = immortal (u32 sentinel) */
    uint32_t size;             /* +20 allocated bytes (>4GiB panics explicitly), conservative GC scan range */
    uint8_t kind;              /* +24 exact type (u8, see below) */
    uint8_t marked;            /* +25 six GC flag bits */
    uint16_t pad;              /* +26 */
    uint32_t young_idx;        /* +28 index in the young-generation array (split out of marked to avoid silent UAF from u16 index wrap) */
} PyAdamasRc;
```

`dtor` / `release` are **not in the header** (release paths are table-driven): generic kinds look up the static table `pa_rc_ops[64]` in `runtime/rt_core.c` (indexed by kind, `NULL` = none), and user instances fetch them from class metadata (`payload[0] -> vt -> (vt-10)[8]/(vt-10)[9]`, see "User objects"). The `dtor` / `release` parameters of `rc_alloc(size, dtor, release, kind)` are kept only for compatibility with old call sites; the runtime no longer stores them in the header.

### kind

`kind` is a u8. `runtime/rt_internal.h` currently enumerates **39 values**:

- `0-12` are 13 universal kinds: `STR`=0, `LIST`=1 (tuples share the kind), `OBJ`=2 (old catch-all, only used by self-check branches), `CLOSURE`=3, `DICT`=4 (sets share the kind), `INSTANCE`=5, `RANGE`=6, `STRUCT`=7, `CPYFLOAT`=8 (float box for the CPython bridge), `BIGINT`=9, `JSONNULL`=10, `JSONBOOL`=11, `BUFFER`=12;
- `13-38` are 26 OBJ sub-kinds (the contiguous `OBJ_FIRST..OBJ_LAST` range; each new `OBJ_LAST` bumps the range, which `pa_rc_kind_is_obj_payload` tests): `OBJ_GEN`(13), `OBJ_DATETIME`(14), `OBJ_TIMEDELTA`(15), `OBJ_PATH`(16), `OBJ_DEQUE`(17), `OBJ_FILE`(18), `OBJ_AWAIT`(19), `OBJ_TIMEOUT`(20), `OBJ_CLASS`(21), `OBJ_COMPLEX`(22), `OBJ_EXCVALUE`(23), `OBJ_TB`(24), `OBJ_RANDOM`(25), `OBJ_MATCH`(26), `OBJ_REGEX`(27), `OBJ_PROC`(28), `OBJ_POPEN`(29), `OBJ_EVENT`(30), `OBJ_LOCK`(31), `OBJ_QUEUE`(32), `OBJ_TASKGROUP`(33), `OBJ_TEMPLATE`(34), `OBJ_INTERP`(35), `OBJ_VT`(36), `OBJ_CHAN`(37), `OBJ_SEM`(38).

The six flag bits of `marked` (macros in `runtime/rt_core.c`): `MARK`=1 (marked live in this cycle), `UNTRACKED`=2 (not on the heap chain/index/young generation, managed by RC only), `YOUNG`=4 (in the young generation `young_buf`, index in `young_idx`), `CONS`=8 (diagnostics: "only kept alive by conservative roots" accounting), `LEAF`=16 (index leaf: stays in `rc_index` but is excluded from GC accounting; the default `gc_leaf_mode` uses it for str/CPYFLOAT), `DEFER`=32 (deferred release registered during incremental marking, prevents duplicate insertion into `gc_pend`).

### Payload layout

`sizeof` was measured with `cc -I runtime`:

| Type | Size | Layout |
|---|---|---|
| `PyAdamasStr` | 40 B | `pub`@0 (code point count; byte count for bytes), `len`@8 (UTF-8 byte count), `hash`@16 (SSO inline area; long strings hang a lazy non-ASCII code point index pointer here at runtime; literals store the compile-time dict hash), `data`@24, `chash`@32 (dict hash cache) |
| `PyAdamasList` | 48 B | `len`@0, `cap`@8, `data`@16, `elem_kind`@24, `heap_bits`@32 (per-element heap bitmap for kind 2), `bits_cap`@40 |
| `PyAdamasDict` | 112 B | `len`@0; hot 64 bytes = `entries`/`index`/`order` three pointers + 8 int32 fields (`cap`/`icap`/`nent`/`itomb`/`free_head`/`ord_len`/`head`/`tail`); warm area = `key_kind`/`key_own`/`val_own`/`saw_heap` + `hash_slot`/`eq_slot`/`version`/`default_factory` |
| `PyAdamasDictEntry` | 32 B | `hash`/`key`/`val` 8B each, `prev`/`next` two int32s (insertion-order list) |
| `PyAdamasRange` | 32 B | `start`/`stop`/`step`/`len` four int64s, zero outgoing edges |
| User objects | variable | payload `+0` is the vtable pointer; fields start at `+8` in 8-byte steps; classes with dynamic attributes add one more 8-byte slot after the fields for the attribute dict (`dict_off`); no corresponding C struct |
| Closures | 16 B + 8B/cell | `[code, n_caps, cell0..]` |
| Value-type structs | variable | payload is the C struct itself; fields are scalars only |

Allocation goes through `rc_alloc(size, dtor, release, kind)` (returns the payload pointer). Objects are **not necessarily on the GC chain**: `rc_alloc_untracked` objects do not enter the heap chain/index/young generation (all-non-heap tuples; in exact-RC mode also leaves such as str/range/struct), and can only be released precisely by RC. `rc_alloc_leaf` objects keep index membership but do not participate in GC accounting (see "Cycle collector"). When `rc_dec` reaches zero, `dtor` is called from the kind table, then the object is routed by kind/size back to the corresponding freelist (str/list/inline list/dict/float box) or `free`.

### Strings

**The external length `pub` sits at offset 0** deliberately: `len(s)` compiles to a single `movq (%rax), %rax`, and `if s:` only reads this field; this works uniformly for str/bytes/containers. With code point semantics these two instructions do not change at all, and `len(unknown)` is automatically correct. For `str`, `pub` is the code point count; for `bytes`, the byte count; `len` (offset 8) is always the UTF-8 byte count. Invariants: for str, `0 <= pub <= len` (equality iff all ASCII); for bytes, `pub == len`.

`hash` only serves SSO: short strings of <=7 bytes inline their characters in these 8 bytes (leaving 1 byte for NUL), and `data` points to `&hash`; for long strings `data` points to the character area after the struct. The dict hash cache is `chash` at offset 32 (FNV-1a + mix64, `0` = not computed) -- both SSO short strings and long strings can cache it. `data` is at offset 24 (the fourth machine word after `pub/len/hash`).

Strings have two sources; the payload layout is identical and runtime functions do not need to distinguish them:

| Source | Allocation | Lifetime |
|---|---|---|
| Literal | codegen constructs it statically in `.data.rel.ro` with `rc = 0x80000000` (`PYADAMAS_RC_IMMORTAL`) | lives for the process; inc/dec are skipped |
| Concatenation / conversion | `rc_alloc(sizeof(PyAdamasStr) + len + 1, NULL, NULL, PYADAMAS_RC_STR)`; the character area follows the struct; for <=7 bytes only the struct itself is allocated and characters use SSO | freed when the refcount reaches zero |

Heap-allocated strings are NUL-terminated for debugging convenience, but the length is `len`; embedded `\0` is legal.

Strings <=128 bytes use a freelist: 16 buckets in 8-byte steps; small buckets (<=40 bytes, covering inline strings and short heap strings) cache up to 512 blocks each, the rest 64 blocks each -- `text.split()` produces inline short strings, and with a capacity of 64, 64% of puts overflowed to `free`. When RC reaches zero the block is not freed but returned to its bucket for the next allocation of the same bucket. Pool blocks are still held at process exit (static roots, do not trigger leak reports); the total is bounded by "16 buckets x per-bucket cap" (5 small buckets x 512 + 11 buckets x 64, on the order of 100 KB).

Strings <=7 bytes inline their characters in the 8 bytes of `PyAdamasStr::hash` (leaving 1 byte NUL) and `data` points to this inline area; long strings still use the character area after the struct. Values remain raw pointers and objects still use RC (in exact-RC mode strings are untracked leaves, not on the GC chain), so this is not tagged-value SSO, only saving the trailing character area for short strings.

A string's hash is computed on first dict use and written to `chash` (caching works for all lengths, including SSO short strings); **literal hashes are computed at compile time** and written directly into the static object -- `.data.rel.ro` is read-only under PIE + RELRO, so the runtime cannot lazily cache there. Repeated lookups like `d["long key"]` therefore no longer rescan the whole string.

**SSO strings have a dedicated allocation/release fast path** (enabled by default, no separate switch -- active only in the "exact-RC (index disabled) + single-M heap + all diagnostics off" default combination; other combinations automatically fall back to generic `rc_alloc_core`/`str_pool_put`, with bit-identical semantics). For `len<=7` the object size is always `sizeof(PyAdamasStr)` (40 bytes, pool bucket 4); the generic allocator's "kind dispatch + GC threshold accounting + per-M routing + diagnostic hooks" is constant overhead for it. The fast path decides mode bits once in the entry prologue (`pa_static_strs_init -> pa_str_fast_mode_init`); the hot path is only pool hit -> write header -> return, and release skips ownership accounting/`__del__`/unlink/dtor dispatch and puts the block straight back into its bucket. Measurement (callgrind Ir): wordfreq Ir -15.0% (142.3M -> 120.9M); other benchmarks within -0.5% to 0.0% (queue_sim -0.39%, log_parse -0.49%, binary_trees -0.32%, dict_wordfreq -0.15%, rec_memo -0.09%, nbody -0.01%; all outputs byte-identical). Note that hot small functions like `pa_heap()`/`rc_page_find()` are marked `always_inline`: growing rt_core.c makes GCC drop their inlining, which once cost queue_sim +1.9% (see code comments).

`PYADAMAS_STR_HASH_FUSE` (`runtime-env`, default **off**, `=1` enables): when a concatenation result is `<=8` bytes, fuses the byte copy and `chash` computation into one pass (FNV-1a + mix64, same implementation `pa_str_hash_bytes` as `dict_str_hash`), equivalent to moving the lazy "first dict key" computation to the construction site. A net win when results are immediately used as dict keys (wordfreq another -1.4%), pure waste when only concatenating long strings (log_parse +0.8%), hence off by default. When off, `chash` stays 0 and the original lazy path is used; both paths share `pa_str_hash_bytes`, so hash values are bit-identical.

Single-code-point strings (`s[i]`, `for c in s`, `chr()`) and the results of `"True"/"False"/"None"` conversions are **static immortal objects**: `char_tab[256]` is initialized once with all 256 slots (also registered in the RC index when the index is enabled). Slots 0x00-0x7F are valid single-code-point UTF-8 (`pub = 1`), so ASCII characters are never allocated; 0x80-0xFF single-byte sequences are not valid UTF-8 and have `pub = 0`, leaving a deterministic object for low-8-bit calls of `pa_char_str`; the str path never reaches them. Non-ASCII code points go through `pa_cp_str`, encoding 1-4 bytes on demand (CPython also creates a new object for >U+00FF).

**The intern table is also exported to generated code.** `PyAdamasStr* pa_char_tab[256]` is the array of 256 payload pointers from the table above, filled by `pa_static_strs_init()`; the generated `main` calls it in its prologue (after `pa_register_literals`: whether interned objects are registered in the RC index depends on whether exact-RC is used, so the index switch must be settled first). Single-byte ASCII str literals therefore compile to `movq pa_char_tab+N(%rip), %rax` and return the **same pointer** as `s[i]` -- comparisons like `s[i] == "0"` degenerate to a single `cmpq` with no length check or byte compare (generated `str ==` / `!=` compare pointers first and only call `pa_str_eq` when unequal; the first line of `pa_str_eq` is itself `a == b`). Bytes literals do not participate (different `pub` semantics). `pa_char_str` takes a **character code**, not a number: `str(7)` must pass `'7'` (0x37); passing 7 yields the BEL control character.

Strings are immutable; sharing objects matches CPython behavior; `s[:]`, a no-op `strip()`, and `''.join([x])` return the original string (inc once), as in CPython.

`pa_str_method` op 31 (`splitlines`) scans UTF-8 bytes directly. `str` recognizes the C0 breaks, NEL, LS and PS; `bytes` recognizes only `\r`, `\n` and `\r\n`. A nonzero `a0` keeps the terminator; a trailing break does not create a final empty line.

**Small integer decimal strings are also interned** (`PYADAMAS_STR_INT_CACHE`, default on, `=0` disables): `str(i)` for `|i| < 1000` creates an immutable/immortal object on first use (same as `char_tab`: `rc = IMMORTAL`, registered in the RC index when enabled), after which calls allocate nothing and do no RC accounting; `chash` is precomputed when the table is built with `dict_hash_value(1, s)` (same algorithm as the lazy path, bit-identical values), so using such strings as dict keys hashes at zero cost. The table is a lazily filled `int_str_cache[1999]` pointer array (ranges 0..999 and -1..-999); unused values do not consume heap. With `PYADAMAS_STR_INT_CACHE=0`, the original "allocate each time" path is used. The returned value is always an immortal shared object: `str(42) is str(42)` becomes True (CPython only guarantees identity for single characters/short identifiers, and `is` is an implementation detail; equality/hash semantics are unchanged).

`static_str_init` computes `chash` when initializing these interned objects (including the 256 single-byte strings in `char_tab` and the lazy entries of `cp_str_cache`); this also fixes uninitialized `chash` in malloc'ed static strings of `cp_str_cache` (BSS `char_tab` being zero hid it).

The construction API is converged to: `str_new` (default, scans to count code points), `str_new_bytes` (bytes, `pub=len`), `str_new_ascii` (known all ASCII), `str_alloc_raw` + `str_seal`/`str_seal_n` (allocate then fill; a missing seal leaves a `pub == -1` sentinel). For literals, `pub` is computed at **compile time** and written into `.data.rel.ro` -- RELRO is read-only, so there is no runtime lazy caching.

String iteration has an **ordered cursor** (`pa_str_char_at_cursor`): the lowerer allocates a pair of int64 slots for each of `for ch in s` / `enumerate` / `zip` / comprehensions / generators; a hit on "immediately after the previous code point" is O(1).

Non-ASCII strings additionally have a **lazy code point boundary index** (`PYADAMAS_STR_CP_INDEX`, `runtime-env`, default on, `=0` reverts to the old strategy): on the first random index/slice, `str_cp_to_byte` attaches a **progressively growing** int32 offset table (`StrCpIndex` header + entries) to `PyAdamasStr::hash`, filling only up to the code point used, doubling capacity (first block 32 entries, 4 bytes each, per-string cap 1M entries = 4 MiB); full tables or strings with `len > 2GiB-8` (offset does not fit in int32) keep a "last scan point" hint and continue scanning. Thus `s[i]` goes from O(i) "rescan from byte 0 each time" to O(1) after the table is built (building is amortized O(1) per code point); sequential indexing/slicing of long strings is no longer O(n^2). Measurement: the 581KB CPython `pydoc_data/topics.py` (2488 non-ASCII bytes, 579778 code points) sequential `s[i]` sum dropped from **~244s** (131KB prefix measured 12.4s, extrapolated as O(n^2); the full run exceeded 148s without finishing) to **0.02s** (RSS 5.4MB); `tests/run/str_cp_index.py` pins the regression with an N/2N slope check.

The index is a pure cache: strings are immutable; the only in-place mutation `pa_str_iadd_slot` frees the table before changing contents; every block release path in RC/GC (`str_pool_put` / `gc_free_body` / `gc_free_body_fast_exit`) calls `str_cp_index_free`. SSO short strings (`hash` is the character area) and read-only literals (IMMORTAL: `hash` holds the compile-time dict hash and is not writable) do not attach a table and use the original linear scan. All-ASCII strings still take the "code point index == byte offset" O(1) fast path, unchanged. `=0` reverts to the old strategy: only build full tables for strings `len <= 64KB`, capped at 64K code points.

### Lists

`cap` is allocated capacity, `len` is the valid element count, `data` is an array of 8-byte slots. Elements always occupy 8 bytes: integers directly, floats as bit patterns (`memcpy` conversion), pointers as addresses. There is no second tag word per slot. Static descriptors, `elem_kind` and dynamic decoding determine how the slot is read.

The `PyAdamasList` struct (48 bytes, now with `heap_bits`/`bits_cap`) and its `data` buffer also use freelists: at most 64 structs are cached; `data` is bucketed in 64-byte steps covering <=8192 bytes (128 buckets), small buckets (<=512 bytes) cache 64 blocks each and large buckets 8 each (to avoid hoarding memory). On reuse, `cap` is aligned to the bucket capacity (only grows); on destroy, elements are dec'ed before the buffer is recycled.

**Small-list combined allocation**: small lists inline their `data` buffer in the same malloc block after "RC header + struct", so creation/destruction each need one pool operation. There are two block kinds chosen by the **requested capacity** of `pa_list_new` (the `h->size` of a pooled block must be constant -- `rc_alloc_core` pool hits do not rewrite header fields):

- 8-slot block (32+48+64=144 bytes, `list_inline_pool`): requested capacity 0 (empty list, common when building with append) or 5..8, plus the fixed-length construction fast path `pa_list_new_filled` / `pa_tuple_new_filled`;
- 4-slot block (32+48+32=112 bytes, `list_inline4_pool`): requested capacity 1..4 for list literals (`[i]`, `[a,b,c]`). Each block saves 32 bytes versus the 8-slot block (glibc chunk 160->128). gcbench RSS was measured at 47.8MB -> 41.4MB (-12.8%) with a 64-byte RC header and 41.7MB -> 34.8MB (-16.6%) after the header shrank to 32 bytes; the two baselines differ and must not be added.

Both pools cap at 512 blocks. The inline buffer is an in-block pointer and **must not be realloc'ed/freed**: when append/insert/slice assignment grows past inline capacity, `list_buf_grow` switches to malloc + memcpy and the inline area is left unused; on destroy, `data == list_inline_at(l)` decides whether an external buffer exists, and the header block is returned whole to the matching inline pool by `h->size` (48+64 or 48+32), re-enabling inline buffering on reuse. The GC sweep path (`gc_free_body`) likewise must not separately free the in-block `data` pointer.

`elem_kind` is the element ownership category, computed by the lowerer from the container's static type:

| kind | Meaning | On write | On overwrite / truncate / destroy |
|---|---|---|---|
| 0 | all non-heap types | no retain | no release |
| 1 | all heap types | generated code retains | runtime releases |
| 2 | unknown or mixed | heap -> `rc_inc`, unknown -> `rc_inc_unknown` | overwrite/truncate uses the registry; destroy/GC sweep uses the bitmap if present, otherwise `pa_rc_dec_unknown` (no-op for integers) |
| 3 | undetermined (only empty containers) | fixed on first write and retained | follows the fixed kind |
| 4 | all float (non-heap double bit pattern) | no retain | no release (ownership like 0) |

Kind 4 is new: elements of a static `list[float]` are raw double bit patterns; after crossing an Any return boundary, dynamic repr can only recognize the element type from the container header -- `list_own_kind()` treats it as 0 (no heap outgoing edges), and only dynamic printing/repr formats it as an IEEE-754 double; conflicts with int/heap/unknown demote it to 2.

`pa_list_new(cap, elem_kind)` has a minimum capacity of 4; requested capacity <=8 uses combined allocation (actual capacity 8), and `append` doubles when full. `pa_list_set` / `pa_list_set_len` / `del` / destroy all release old elements by `elem_kind`; kind 2 element release either looks up the global RC index (`pa_rc_dec_unknown`: confirms a heap pointer before dec, so integers and literals that "look like pointers" are never decremented) or uses the **per-element heap bitmap**.

The bitmap `heap_bits` is plan A: whether an element "is a heap pointer" is known **at write time** (from the static type at the write site), so there is no need to look it up in the global index later. Generated code passes an extra `heap` flag per element (0 non-heap / 1 heap / 2 unknown), and `pa_list_append` sets the bit; once unknown (`heap == 2`) appears, the whole bitmap is dropped (`heap_bits = NULL`) and the old index-lookup path is used -- correctness first. The bitmap is allocated only for kind 2: kind 0/1 destroy paths never read it, and allocating it unconditionally would add a `realloc` + zeroing to every `tuple[int, int]` creation.

When a target container was kind 1 but receives unknown/mixed elements, the runtime promotes `elem_kind` to 2.

Kind 3 only appears on empty containers: `pa_list_prep(l, v, vk, owned)` fixes the kind before the first write -- `vk` is the static kind of the value (0/1/2); for unknown values it consults the RC index to decide whether it is a heap pointer; a conflict between static kind and existing kind demotes to 2. Generated code calls it only when the container is unfixed, kinds conflict, or the value is unknown (`store_list_elem`); other writes retain directly by static kind.

Dynamic allocation checks: `pa_dyn_check(v, kind, cid)` (`runtime/rt_class.c`) is emitted when an `Any` value flows into an annotated `list[Class]`, raising on mismatch instead of silently producing a wrong value.

**All-non-heap tuples stay off the GC heap chain.** Tuples are immutable, and `elem_kind == 0` means all elements are non-heap values -- the object has no outgoing edges and cannot be in a reference cycle, so GC never needs to see it. codegen emits `tuple.new{a, b}` with <=4 all-integer machine-word elements as `pa_tuple_new_filled` (`n, elem_kind, a, b, c, d` in one call): when `elem_kind == 0` it allocates with `rc_alloc_untracked`, skipping `rc_link` / `rc_unlink`, young-generation registration, and GC allocation accounting; on RC zero `list_destroy` still frees the `data` buffer. Tuples whose elements are all heap references (`elem_kind == 1`) still use ordinary `rc_alloc` (the same shape as `pa_list_new_filled`) because GC must see their outgoing edges. Measurement: `bench/realistic/queue_sim.py` allocates about 66 `tuple[int, int]` per `simulate`, with `rc_link`/`rc_unlink` accounting for 7.9% of the profile; this change made `sort_struct` 11.9% faster.

### Sorting and numeric comparisons

`PaSortContext` belongs to one sort, not to a process, M or vthread. The
stable Timsort helpers receive it explicitly. Flat tuple plans, descriptors
and precomputed keys are borrowed for the call. A complemented kind encodes
descending order: swap the operands, not the positions of equal elements.
Path keys and direct Path elements use the same `pa_path_cmp` ordering.

Keyed sorts and user comparisons sort indices before mutating the destination.
The destination is pinned; a user comparator also gets a retained snapshot
of the key slots. A scalar list owns both the indices and the scratch area,
which doubles as the final permutation buffer. The temporary stack releases
them on exceptions. A length change is rejected before write-back. This does
not undo side effects of user code. Allocation failure follows `panic_c`;
the runtime never drops the key or returns an unpermuted result as success.

`pa_num_cmp_i64_f64` bounds-checks before converting the floating operand to
an integer. It compares the whole part exactly, then the fractional remainder.
The dynamic and tagged comparators share this operation with static lowering,
mixed sequence probes and numeric sort keys. `-1`, `0`, `1` denote an ordered
result. `PA_NUM_UNORDERED` means NaN and is not less-than; `PA_NUM_NONNUMERIC`
requests nonnumeric dispatch. Raw double slots are never decoded as pointers.

Numeric key probes convert to the stored domain only if the conversion is
exact. The hit flag is separate from the word, so zero and `INT64_MIN` are
ordinary keys. Equal integers, boxed floats and big integers use compatible
hashes. Big integers outside int64 use the float hash only when exactly
representable by a finite double; other big integers hash their limbs.

### Dicts and sets

Dicts are an **open-addressing hash table + insertion-order doubly linked list**:

- Live entries are threaded by `prev`/`next` into an insertion-order doubly linked list (`head`/`tail`); `index` is an int32 open-addressing table: low 24 bits = entry index + 1 (0 = empty slot), high 8 bits = hash tag (so probes can reject collisions without reading the 32-byte entry), `0xFFFFFFFF` is a tombstone; lookups go through the index first; iteration by index (`for k in d`) uses the `order` snapshot;
- `order` is an index snapshot of the list, invalidated by deletion (`ord_len = -1`) and rebuilt from the list at the next `pa_dict_key_at`; ordered traversal is O(n) anyway, so rebuilding does not change the amortized cost while keeping ordered access O(1);
- the key hash/equality class is stored in `key_kind`: int/bool machine words, str bytewise (FNV-1a), float IEEE value (`0.0` / `-0.0` same key), dynamic keys by value (9 = raw or BigInt domain);
- `saw_heap` is a sticky heap flag: when `key_own == val_own == 2` and it is 0, all entries are scalars, and destroy / gc_release / clear skip walking the entire entry chain (set only, cleared on clear/new);
- `key_own` / `val_own` decide RC: generated code retains one reference before writing; the runtime releases on update/destroy; kind 2 (unknown) release uses `pa_rc_dec_unknown`, a no-op for integers;
- updating an existing key keeps the original key object and releases the caller's new key reference;
- **deletion is amortized O(1)**: unlink from the list, turn the entry in place into a tombstone (`hash = 0`) pushed onto the `free_head` free list, set the index slot to -1; no memmove, no full rebuild; insertions reuse tombstones first. `pop` / `popitem` / `remove` / `discard` all take this path; `popitem` takes the list tail (LIFO);
- index load is computed as "live + tombstones" and rebuilt above 2/3 (doubling if too many live entries); entries never move, so iteration order is stable.
- A set is a dict with `val_own = 0` and value always 0, reusing the same functions and GC.
- A non-zero `default_factory` makes it a `collections.defaultdict`: a missing `d[k]` creates a value via the factory, inserts, and returns it; `get` / `in` do not trigger it. The factory encodes only built-in zero-argument types (int/float/bool/str/list/dict/set/tuple); arbitrary callables require a runtime closure-call protocol and are not supported yet; `dict_copy` inherits the factory.
- Methods: `get` uses get/get_or; `keys`/`values`/`items` allocate new lists (items elements are 2-tuples), elements retained per the target list's kind; `update` copies item by item, moving the target's own category toward the source (source unknown upgrades target to 2), adding a reference for every key/value so it does not dangle when the source temporary dict is freed; `copy` copies own categories then retains each item; `set.add/update` reuse dict_set/update; `set.pop` takes the last inserted item.

### Slices

`pa_list_slice` / `pa_str_slice` take `(container, start, stop, step)`, with missing bounds represented by the `INT64_MIN` sentinel and normalized by the runtime like Python `slice.indices`:

- positive/negative steps, negative indices, clamping out-of-range bounds; `step == 0` raises ValueError;
- list/tuple results allocate a new list with the same `elem_kind`; kind 1/2 elements are retained individually by source category;
- str results allocate a new byte string, copied bytewise;
- results are new heap objects and go through normal RC (in exact-RC mode leaves such as range/str/struct are not on the GC chain).

Fresh-slice reuse: `pa_list_slice_reuse_do` (default on) turns a fresh-list slice into a single call, and `pa_list_slice_reuse` reuses a fresh list; slice/list aliasing semantics are unchanged.

`pa_list_slice_assign(dst, start, stop, step, src)` handles slice assignment: with `step == 1`, `memmove` supports length changes (replace / insert / delete); extended slices require `src->len` to equal the slice length; writes retain new elements by source kind and release overwritten elements by `dst->elem_kind` (source kind 2 promotes the target to 2); `src == dst` snapshots first. `pa_list_extend(dst, src)` is used for `*args` packing and copying: retains by source kind, and a target that receives a kind 2 source promotes its own kind.

### range

```c
typedef struct { int64_t start; int64_t stop; int64_t step; int64_t len; } PyAdamasRange;
```

`pa_range_new` allocates only this 32-byte payload; elements are computed as `start + i * step`; `len` is computed at construction; `len()` / indexing / `in` / reductions never materialize. Only `list(r)` / `tuple(r)` builds a list. range is an immutable heap object with no heap fields (zero outgoing edges); in exact-RC mode it is treated as a leaf via `rc_leaf_untracked`: not on the GC chain, released by RC only.

### User objects

Objects are contiguous memory laid out by the compiler from the class definition:

```
[32B RC header][payload: +0 vtable pointer][fields 0..n-1, 8B each][dynamic attribute slot (optional, 8B)]
```

The runtime only allocates via `pa_obj_new`, and generated code immediately writes the `.LvtN` address to payload offset 0:

```c
void* pa_obj_new(int64_t size, void (*dtor)(void*), void (*gc_release)(void*));
```

Generated code passes 0 for the last two parameters; dtor/gcrel are no longer allocation arguments -- `pa_rc_dtor_instance` / `pa_rc_release_instance` fetch them from class metadata via `payload[0] -> vt -> (vt-10)[8]/(vt-10)[9]`. Allocation is zero-filled: stack slots start at `0`; `None`/`True`/`False` in dynamic `object`/`unknown` fields are boxed by the lowering boundary into canonical singleton boxes (see [../reference/dynamic-representation.md](../reference/dynamic-representation.md)); a raw `0` means integer 0. Destructors are generated by codegen from the class layout and only `rc_dec` heap-typed fields; classes with no heap fields (and no dynamic attributes) have dtor/gcrel 0 in their metadata. Subclass destructors include parent fields, in the same order as the object layout.

The vtable is static data in `.data.rel.ro`, generated by codegen from `IRClass::vtable`. Method slots are allocated globally by name within a module; all class vtables have equal length, and overriding a method of the same name writes the same slot. **A fixed 10-word class metadata block precedes the vtable** (`meta = vt - 10`):

| Word | Content |
|---|---|
| meta[0] | MRO metadata pointer table (`.Lvtmro`, pointing to each class's `.Lvtmeta`) |
| meta[1] | module-local class number |
| meta[2] | the vtable itself |
| meta[3] | slots declared by this class (`.Lvtown`) |
| meta[4] | module-qualified class name |
| meta[5] | dynamic attribute slot offset (0 = none) |
| meta[6] | dunder slot table (`[__eq__, __lt__, __hash__, __del__, __str__, __repr__]`) |
| meta[7] | cross-module stable class id (FNV-1a 64 of the qualified name) |
| meta[8] | instance dtor (called when RC reaches zero) |
| meta[9] | instance gcrel (called on GC sweep) |

`pa_isinstance` / `pa_is_named_class` first check the RC registry for `PYADAMAS_RC_INSTANCE`, then walk the MRO; `pa_super_lookup` uses the instance's real MRO to find the first class after the given class that declares the slot, for dynamic dispatch of zero-argument `super().m()`.

### Struct value types

`struct` is also `[RC header][payload]`, with the payload laid out as C (field offsets and widths determined by the declaration), zero-filled on allocation. Fields are C data and do not hold PyAdamas heap references, so the destructor is empty; assignment/argument passing/return are a whole-block `memcpy` (`pa_struct_copy` allocates a new copy), not sharing.

### Closures

The closure payload is `[code, n_caps, cell0, cell1...]`:

```c
void* pa_closure_new(int64_t code, int64_t n_caps);
```

- `code` is a static code address, not a heap pointer, and is not dec'ed on destruction;
- each 8-byte slot after `n_caps` is a cell pointer;
- the destructor `rc_dec`s each cell, then the RC header releases the closure uniformly;
- closures of non-capturing functions are constructed statically in `.data.rel.ro` with rc = `0x80000000` (immortal).

A cell is not a new runtime type; it is just a **single-element list** `list[T]`: read `l[0]`, write `l[0] = v`; element ownership and destruction reuse list rules completely. This way closures need no second refcounting implementation.

### Generators

A generator frame is a normal heap object with exact kind `PYADAMAS_RC_OBJ_GEN` (13). The payload layout is a **fixed 10-word frame header + slots** (`PYADAMAS_GEN_HEADER` = 10; slot `s` is at payload offset `8*(10+s)`):

```
[state][status][sent][out][resume][closing][kind][waiter][exc][cur][slot0..]
```

- `resume` is the state-machine code address, called by `gen_run` as `void (*)(void*, int64_t)`;
- `status`: 0 not started/suspended, 1 completed (slots released), 2 exception escaped (slots released during unwinding), 3 awaiting, 4 queued;
- `kind`: 0 generator, `PYADAMAS_CORO_MAGIC` coroutine, `PYADAMAS_AGEN_MAGIC` async generator;
- `waiter` is the coroutine/gather/task waiting on this object (holds a reference);
- `exc` is the `PyAdamasException*` to inject;
- `cur` is the currently awaited awaitable (borrowed observation pointer, used to unbind on cancel);
- `out` holds the yield/await value or coroutine return value; the runtime zeroes it after reading.

```c
void* pa_gen_new(int64_t n_slots, int64_t resume, int64_t release, int64_t kind);
int64_t pa_gen_next(void*);                  // raises StopIteration at end
int64_t pa_gen_next_opt(void*, int64_t* ok); // writes ok=0 at end
int64_t pa_gen_send(void*, int64_t sent);
int64_t pa_gen_send_opt(void*, int64_t sent, int64_t* ok); // yield from
int64_t pa_gen_throw(void*, PyAdamasExcValue*);
int64_t pa_gen_throw_opt(void*, int64_t exc, int64_t* ok); // yield from forwarding
void    pa_gen_close(void*);
```

`gen_run` wraps the resume with a C-level handler that catches exceptions escaping resume: it sets `status=2` and rethrows, avoiding running already-executed `finally`/`__exit__` again when the generator object is destroyed; before rethrowing it calls the generated `gcrel` (`pa_gen_release_slots`) to `dec` and zero each frame slot, so values do not linger as long as the object is referenced. `pa_gen_close` with an exception in `finally`, and exception escape paths in `coro_step` / `agen_drive`, are handled the same way. The destructor (`gen_destroy`) releases exception/waiter references held by the frame, then calls `pa_gen_finalize`: runs cleanup per the suspension-point snapshot and releases slots; exceptions raised during cleanup are swallowed. `gcrel` is shared with GC sweep (idempotent): sweep runs no Python code and just `dec`s and zeroes each non-empty slot.

Handler records across suspension: before yield/await, `pa_handler_suspend` detaches it from the global stack (without freeing); on resume, `pa_handler_rearm` pushes it back and records the temporary-value watermark, and generated code then calls `setjmp` again; the close path recycles these records via `pa_handler_free`.

Exception context across suspension: at resume entry, `pa_exc_enter` pushes the caller's `current_exc` and `exc_save_top` onto the runtime node stack (skipped when both are empty), then installs the copy saved in the frame slot; on suspend/normal exit, `pa_exc_leave` writes this frame's copy back to the frame slot and restores the caller's. When an exception escapes resume, `gen_run` / `coro_step` / `agen_drive` unwind to the depth recorded at entry via `pa_exc_unwind`, so suspension inside an except body does not drag the caller's exception context away.

### Coroutines and the event loop

`async def` reuses the generator frame; `coro_step` handles the status on each resume:

- `1`: deliver the return value in `out` to the waiter (or record it as the `asyncio.run` result);
- `3`: `out` is an awaitable; hand it to `await_from_coro` to attach to the event loop;
- `2`: deliver the exception to the waiter; on the waiter's next resume it goes through injection dispatch and is re-raised inside the frame.

There are seven awaitable kinds (`PyAdamasAwait::kind`): coroutine frame, sleep(1)/gather(2)/task(3), async generator driver (4), Future(5), fd wait(6), wait_for(8). Coroutines/async generators/fds have a single `waiter`; Future and Task use a `waiters` list for multiple waiters, and Future also uses a `callbacks` list for functions registered by `add_done_callback` (called synchronously in registration order on completion); async generator driver objects use `driver_sent` (the asend value, holding a reference across event loop iterations) and `driver_close` (aclose mode) flags; when an internal awaitable completes it writes its result into the frame slot and sets `driver_await_result`, so the next advance does not overwrite it with `driver_sent`; gather holds its own reference on each child awaitable and aggregates results when the last child completes. Tasks are held by `loop_pending` until completion, saving the result/exception for later awaits; `cancel()` cascades down `cur` (coroutine chain/task/gather/future/sleep/fd each have a cancel path), then injects `CancelledError`; `finally` blocks at each layer still run.

Directly `await`ing a child coroutine still runs within the same task: when entering the child and when it hands results or exceptions back to its direct waiter, the event loop prefers resuming this coroutine chain, without recursing on the C stack and without letting other ready tasks interleave at the handoff. Therefore, after `async with`'s `__aenter__` succeeds, the parent coroutine can install cleanup handlers before the next real suspension. Cancellation before entry succeeds does not run `__aexit__`. Independent Tasks, gather, and timers still go through the normal ready queue.

Async generator driver objects are advanced step by step on the ready queue (no recursive resume stack): start the generator -> on `yield`, complete the driver object and deliver the value to the waiter; on `await`, attach the driver object to the inner awaitable, and when it completes write the result back into the frame's `sent`/`exc` slots and requeue. Generator completion raises `StopAsyncIteration`, caught by `async for` in its own handler. The `asyncio.run` loop:

```
ready queue non-empty -> take one coroutine step
else timers exist -> fire due entries; if none due, nanosleep until the nearest deadline
both empty and root coroutine unfinished -> RuntimeError("event loop stalled")
```

After the root coroutine returns normally or raises, the loop snapshots coroutine-type Tasks still in `loop_pending`, requests cancellation, and continues scheduling their cleanup code (including `await` inside `finally`). If no event is advanceable during cleanup, the root coroutine's original result or exception is preserved and not overwritten by a stall error.

The ready queue, timer table, `loop_pending`, and `loop_fds` are `list` objects registered as GC roots; `sleep` uses `CLOCK_MONOTONIC` millisecond timers. When no tasks are ready, `poll` is called if fd waits exist (timeout from the nearest timer), otherwise `nanosleep` until the nearest deadline. A root coroutine exception is set pending and longjmp'ed back to the synchronous caller after clearing event loop state. GC sweep and process exit do not run destructors, but separately free malloc'ed exception objects attached to frames/Tasks/Futures.

### Exceptions

**The default path is table-driven unwinding (Itanium LSDA + custom personality), not setjmp/longjmp.** Ineligible try blocks and targets without CFI support (such as Win64) use the setjmp/longjmp fallback per try shape; there is no whole-program switch (see [exceptions.md](exceptions.md)). The implementation has four layers:

| Layer | File | Responsibility |
|---|---|---|
| Lowering | `src/lower/exc.py` | Classifies each try by shape: eligible try blocks in non-suspendable functions go into `zero_cost_tries`; emits `EhBegin`/`EhEnd`/`EhLandingPad`, two inline copies of finally, and the `try.land.direct` second entry (gated) |
| Backend | `src/backend/asm.py` | `.cfi_personality` (0x9b + `DW.ref.pa_personality` pointer slot) / `.cfi_lsda` (0x1b) / `.gcc_except_table`: handler form is catch-all (TType[1] = 4-byte 0 = null type_info, action = `(filter=1, next=0)`); pure cleanup form uses `ttype=0xff` and no action/TType table |
| Personality | `runtime/rt_personality.c` | Self-contained LSDA decoding + ABI semantics: phase 1 only decides "handler / cleanup" (**no exception type matching**; type dispatch is in the landing pad); phase 2 installs the LP; the `_UA_HANDLER_FRAME` call runs plan G frame cleanup; `_UA_FORCE_UNWIND` only continues, never `SetIP` |
| Glue | `runtime/rt_eh.c` | `pa_eh_throw` (wraps into `_Unwind_Exception` and throws), `pa_eh_landing`/`pa_eh_land`, `pa_eh_done`, `pa_eh_rethrow` (restarts phase 1), `pa_frame_unwind_to_cfa` (plan G), and the prep entries |

`runtime/rt_exc.c` still owns exception objects, type matching, the handler record stack, and the setjmp path; `rt_eh.c` only swaps "throw" for `_Unwind`. Both mechanisms share `pending_exc` / `current_exc` / `current_exc_inst` / `pending_exc_args` / `exc_save_top` globals; the LP dispatch code is line-for-line identical to the setjmp path (`pa_exc_matches` -> `pa_exc_accept*` -> `pa_exc_done`); no match calls `pa_eh_rethrow` to restart phase 1. Matching rules: built-in parent table (KeyError -> LookupError -> Exception, etc.) + custom exceptions registered by name (`pa_exc_register`); names outside the table are treated as Exception subclasses. Type dispatch stays in the landing pad (chained `pa_exc_matches`, with `pa_eh_rethrow` restarting phase 1 when nothing matches); the personality only decides handler vs cleanup (the LSDA is catch-all).

**Which path a throw takes**: all throw sites funnel into `exc_longjmp()` (including runtime `pa_raise_c`). It checks `pa_eh_depth` (generated code calls `pa_eh_enter` / `pa_eh_leave` inside zero-cost try regions; the counter supports nesting): `> 0` uses `pa_eh_throw` + libgcc unwinding; `== 0` uses `pa_frame_unwind(handler_top->frame)` + `_longjmp`. When nobody catches, both paths print an uncaught traceback and `exit(1)`.

**Cases that always use setjmp** (design fallback, not transitional; criteria in `collect_zero_cost_tries` in `src/lower/exc.py`):

- generators / coroutines / async generators: the whole function is excluded (there is a C-level setjmp fallback in `rt_gen.c` x3, `rt_async.c`, `rt_agen.c`, which cannot catch `_Unwind`);
- `with` inside a try body: that try is excluded (`with` protects `__exit__` using setjmp handler records; mixing with `_Unwind` was measured not to call `__exit__`). `with` outside a try still works: it keeps using setjmp handler records, independent of zero-cost try;
- Win64: the zero-cost path is only emitted for `gnu_cfi` targets; Windows still uses the setjmp fallback; the uncaught traceback handler CFA is queried via SEH `_Unwind_Backtrace` (`runtime/rt_debug.c`);
- rich exception instances (custom exceptions with fields/methods) and multi-argument raise (`raise ValueError(a, b)`): the containing try is excluded (no `_Unwind` version);
- try blocks not collected by `collect_zero_cost_tries` (uncovered shapes) automatically stay on the setjmp path.

**Direct raise jump (opt-in)**: within a zero-cost try in the same frame, `raise C(...)` / `raise ValueError("x")` / `raise C` can skip the unwinder and jump straight to that try's `try.land.direct` (skipping `EhLandingPad` + `pa_eh_land`). Implemented in `src/opt/exc.py` (right after inlining, with block-layout range criteria) plus the second lowering entry. **Gated by `PYADAMAS_EXC_DIRECT`, default off**; measured with 100k real throws: excbench 224 -> 38 ms, value raise 235 -> 51 ms; with the gate off the generated code is byte-identical. Covers only explicit/value raise with "single handler, no finally, non-`raise ... from` real cause"; bare raise in zero-cost regions becomes `pa_eh_reraise` and still goes through the unwinder (no direct jump).

**Local reference cleanup in skipped frames (plan G)**: the `PyAdamasFrame` record header therefore has **6 words** (`prev`/`n`/`scan_base`/`scan_words`/`scan_mask`/`cfa` + `slots[]`; `sizeof` measured 48B without slots). In phase 2's `_UA_HANDLER_FRAME` call, **before installing the landing pad**, the personality uses `_Unwind_GetCFA(ctx)` to call `pa_frame_unwind_to_cfa(target_cfa)` and release heap slots frame by frame according to the records. The stop condition uses `<=`: the CFA the personality gets is the CFA of the "direct callee of the handler frame" (about the handler frame's call-site rsp), not the handler frame's own DWARF CFA. **Cleanup must not be moved into the landing pad** -- the first call at LP entry overwrites the records of the most recently skipped frame (measured: 5/5 words overwritten). The setjmp path's `pa_frame_unwind(target)` is kept (still used by suspendable functions).

**Exception objects and ownership**: `PyAdamasException` (`{type, message, cause, trace, phys, phys_extra, handler_cfa}`, `sizeof` measured 56B), the trace chain, and the `_Unwind` wrapper (`PaEhExc`, released by `exception_cleanup`) are all **malloc'ed, not RC/GC**. But side payloads on exceptions are RC objects registered as GC roots: `pending_exc_args` (multi-argument args list) and `current_exc_inst` (rich exception instance) are registered by "slot address" in `exc_root_slots` (`exc_gc_roots_ensure` in `runtime/rt_exc.c`), so a major collection between raise and accept cannot clear them. The exception value `PyAdamasExcValue` (the object bound by `except as e`) is a normal RC/GC object (kind `OBJ_EXCVALUE`, `sizeof` 56B).

**Uncaught**: first print a function-level `Traceback (most recent call last)` (`_Unwind_Backtrace` queries the codegen-registered PC table), then `pyadamas: uncaught <type>: <message>` and `exit(1)`; line numbers are the real throw-site line, and the frame count is affected by `-O2` inlining (logical frames not implemented).

**Known semantic gaps** (see [../reference/compatibility.md](../reference/compatibility.md)):

- implicit exception chain `__context__` **not implemented**: raising inside an except body does not attach a context; `e.__context__` / `__suppress_context__` explicitly fail at compile time with `exception attribute '__context__' is not implemented yet`;
- `e.__traceback__` is **not an attribute** (likewise explicitly reported "not implemented"). The traceback itself exists: `sys.exc_info()` returns `(class, value, tb)` where tb is an RC object of kind `OBJ_TB`, and `__pa_tb_frames(tb)` returns `list[(file, line, func)]` (the frame chain is empty when the `PYADAMAS_LANG_GAPS` gate is off);
- `e.args` elements are **all str** (measured: `raise ValueError(123)` gives `e.args[0] == "123"`): multi-argument raise `str()`s each argument and joins them into the message, whereas CPython keeps the original values;
- `raise X from Y` sets `__cause__`; `raise X from None` only does "no cause set" and has no `__suppress_context__` effect;
- raising inside `finally` "replaces the original exception with the new one" without attaching a context.

## Regex matching and cache ownership

String-pattern operations share an eight-entry LRU keyed by pattern bytes
and flags. Slots and active searches hold separate references. A short lock
protects lookup, publication, eviction and reference counts. Compilation and
analysis finish before publication; matching, callbacks and freeing retired
programs run outside the lock. `re.purge()` drops slot references, not active
leases. An explicit `Pattern` owns its analyzed program independently.

Each search uses a `ReMatchCursor`. After an empty result, the VM rejects
only a second empty top-level result at that same position. It can still
backtrack to a nonempty alternative before moving a UTF-8 character forward.
The end of the previous match, not the next candidate, determines which
unmatched text is copied. `finditer`, `findall`, `sub`, `subn` and `split`
share these rules. A zero limit is unlimited; a negative limit does no work.

Capture spans and the last closed group are restored together on backtracking,
including rejected branches containing an assertion or atomic group. A Match
copies its captures and names and retains its subject. Large capture tables
and replacement buffers use scalar storage on the temporary stack so a
raising `Pattern.sub` callback does not strand the partial replacement.

## Naive dates and datetimes

A 64-byte datetime payload stores the date-only flag and microsecond as two
32-bit fields in the former final word. Year through second keep indices 0–5,
weekday and ISO weekday keep 6 and 7, and microsecond uses 8. The original
six-argument constructor remains available. Explicit microseconds use a
seven-element scalar vector rather than a seventh generic register argument.
Modern `replace` passes seven values and a presence mask. Six-slot legacy
calls retain their original omission sentinel.

Constructors validate year 1–9999 and microsecond 0–999999 before allocation.
Arithmetic uses a wide signed microsecond sum, checks the calendar range
before narrowing, then normalizes a negative remainder into the previous day.
A `date` consumes only the normalized day part of a `timedelta`. Fractional
seconds in `str` and `isoformat` are omitted when zero; `%f` always emits six
digits. This representation does not model time zones.

## Function table

> **Scope: this section is a curated summary of common functions from the 0.287 era, not an exhaustive list.**
> The compiler emits runtime calls during lowering as IR `call.rt <name>(...)` (`e_call_rt` / `e_call_rt_void` in `src/lower/ir.py`); the backend's generic `call.rt` path in `src/backend/emit.py` fills arguments per target ABI, writes back results, and emits `call pa_xxx` without symbol lookup.
> The authoritative list is the exported `pa_*` functions in `runtime/rt_*.c`; per-version additions and changes are in the CHANGELOG. Functions not listed here do not imply they do not exist.

### Lists

| Function | Signature | Semantics |
|---|---|---|
| `pa_list_new` | `(i64 cap, i64 elem_kind) -> PyAdamasList*` | Creates an empty list with capacity at least 4; kind 3 means undetermined element kind; kind 2 lists allocate `heap_bits` on first append |
| `pa_list_new_filled` | `(i64 n, i64 elem_kind, i64 a, i64 b, i64 c, i64 d) -> PyAdamasList*` | Constructs a fixed-length list with n <= 4 in one call (elements already expanded by value in registers); no bitmap |
| `pa_tuple_new_filled` | same | Same shape, but `elem_kind == 0` uses `rc_alloc_untracked` and stays off the GC heap chain |
| `pa_list_append` | `(PyAdamasList*, i64 v, i64 heap) -> void` | Appends, doubling with `realloc` when full; `heap` is the per-element heap flag (0 non-heap / 1 heap / 2 unknown) used to maintain `heap_bits`; does not retain implicitly |
| `pa_list_prep` | `(PyAdamasList*, i64 v, i64 vk, i64 owned) -> void` | Fixes kind and retains before the first write to an empty list (`owned` non-zero only fixes the kind) |
| `pa_list_get` | `(PyAdamasList*, i64) -> i64` | Negative indices add `len` first; out of range raises IndexError; returns a borrow. Generated code inlines the fast path and only calls in on out-of-range |
| `pa_list_set` | `(PyAdamasList*, i64, i64) -> void` | Same as get, for writes; releases the old element by elem_kind (kind 2 uses the registry; the overwrite path does not read `heap_bits`). Generated code inlines the fast path; runtime elem_kind decides whether to release |
| `pa_list_set_len` | `(PyAdamasList*, i64) -> void` | Changes `len`; releases truncated elements by elem_kind |
| `pa_list_extend` | `(PyAdamasList* dst, PyAdamasList* src) -> void` | Appends all elements of src; retains by source kind, promotes dst from kind 1 to 2 when the source is kind 2; `src == dst` snapshots first |
| `pa_list_repeat` | `(PyAdamasList*, i64) -> PyAdamasList*` | Repeats n times; one allocation then retain-append by `elem_kind`; negative count returns an empty list |
| `pa_list_sum_i64` | `(PyAdamasList*, i64 start) -> i64` | O2 reduction; AVX2 4xint64 accumulation (wrapping as uint64), scalar otherwise |
| `pa_list_sum_f64` | `(PyAdamasList*, f64 start) -> f64` | With `--fast-math` + O2, AVX2 4-way double grouped sum; scalar order otherwise |
| `pa_list_min_i64` / `max_i64` | `(PyAdamasList*) -> i64` | O2 reduction; AVX2 compare+blend; empty list raises ValueError |
| `pa_list_slice_assign` | `(PyAdamasList*, i64, i64, i64, PyAdamasList*) -> void` | Slice assignment; step 1 supports length changes |
| `pa_str_to_list` | `(PyAdamasStr*) -> PyAdamasList*` | Splits into list[str] by bytes; each character is a new string |
| `pa_bytes_to_list` | `(PyAdamasStr*) -> PyAdamasList*` | Splits into list[int] (0..255) by byte, used for `for c in b"..."` |
| `pa_range_new` | `(i64 start, i64 stop, i64 step) -> PyAdamasRange*` | Allocates a lazy range (stores only bounds and len); step 0 raises ValueError |
| `pa_range_len` / `pa_range_get` / `pa_range_contains` | `(PyAdamasRange*[, i64]) -> i64` | `len` / indexing / `in`; out of range panics |
| `pa_range_sum_i64` / `sum_f64` / `min_i64` / `max_i64` / `any` | `(PyAdamasRange*, i64 start) -> i64` or `(PyAdamasRange*) -> i64/f64` | Reductions without materializing |
| `pa_range_first` / `pa_range_step` / `pa_range_stop` / `pa_range_eq` | `(PyAdamasRange*) -> i64` | Iteration bounds and equality comparison |

### Dicts and sets

| Function | Signature | Semantics |
|---|---|---|
| `pa_dict_new` | `(i64 key_kind, i64 key_own, i64 val_own, i64 hash_slot, i64 eq_slot) -> PyAdamasDict*` | Empty table, initially 8 slots; sets pass `val_own = 0`. When `hash_slot`/`eq_slot` >= 0, class-key hash/equality goes through the vtable (`__hash__`/`__eq__`); -1 means built-in hashing by `key_kind` |
| `pa_dict_set` | `(PyAdamasDict*, i64 key, i64 val) -> void` | Insert/update; on update releases the new key reference and decs the old value |
| `pa_dict_get` | `(PyAdamasDict*, i64 key) -> i64` | Missing raises KeyError; with a defaultdict factory set, first creates the default value, inserts, then returns. Returns a borrow |
| `pa_dict_set_default_factory` | `(PyAdamasDict*, i64 factory) -> void` | Sets the built-in factory code for defaultdict (0 = plain dict) |
| `pa_dict_contains` | `(PyAdamasDict*, i64 key) -> i64` | For `in`, returns 0/1 |
| `pa_dict_key_at` | `(PyAdamasDict*, i64 index) -> i64` | Gets key by insertion order, for iteration (rebuilds the order snapshot if invalid) |
| `pa_dict_val_at` | `(PyAdamasDict*, i64 index) -> i64` | Gets value by insertion order, for iteration |
| `pa_dict_get_or` | `(PyAdamasDict*, i64 key, i64 def) -> i64` | Returns the default when missing |
| `pa_dict_keys` | `(PyAdamasDict*) -> PyAdamasList*` | New list of keys in insertion order |
| `pa_dict_values` | `(PyAdamasDict*) -> PyAdamasList*` | New list of values in insertion order |
| `pa_dict_items` | `(PyAdamasDict*) -> PyAdamasList*` | New list whose elements are `(key, value)` 2-tuples |
| `pa_dict_update` | `(PyAdamasDict*, PyAdamasDict*) -> void` | Copies item by item; retain first, then dict_set |
| `pa_dict_copy` | `(PyAdamasDict*) -> PyAdamasDict*` | Shallow copy with the same ownership categories (match's `**rest`) |
| `pa_dict_pop` | `(PyAdamasDict*, i64 key, i64 has_default, i64 def) -> i64` | Deletes and returns the value; returns default when missing and has_default, else raises KeyError |
| `pa_dict_popitem` | `(PyAdamasDict*) -> PyAdamasList*` | Deletes the last inserted item, returns a `(key, value)` 2-tuple |
| `pa_dict_pop_last` | `(PyAdamasDict*) -> i64` | Deletes the last inserted item and returns the key (set.pop) |
| `pa_dict_remove` | `(PyAdamasDict*, i64 key, i64 missing_ok) -> void` | remove/discard; missing raises KeyError or is ignored per missing_ok |
| `pa_dict_clear` | `(PyAdamasDict*) -> void` | Releases all key/value references and empties the table |
| `pa_list_contains` | `(PyAdamasList*, i64 value, i64 cmp_kind) -> i64` | list/tuple `in`; 0 int / 1 str / 2 float / 3 raw |
| `pa_str_contains` | `(PyAdamasStr*, PyAdamasStr*) -> i64` | Substring lookup |
| `pa_list_slice` | `(PyAdamasList*, i64 start, i64 stop, i64 step) -> PyAdamasList*` | New list; kind 1 elements retained |
| `pa_str_slice` | `(PyAdamasStr*, i64 start, i64 stop, i64 step) -> PyAdamasStr*` | New byte string |

### Pattern matching

| Function | Signature | Semantics |
|---|---|---|
| `pa_isinstance` | `(void*, i64 class_id) -> i64` | Whether an unknown value is that class or a subclass; queries the RC registry, raw integers safely return 0 |
| `pa_is_named_class` | `(void*, str* qualname) -> i64` | Matches "module.Class" qualified name along the MRO, for cross-module class patterns |
| `pa_super_lookup` | `(void*, after_cid, slot, str* name) -> fnptr` | Walks the instance's real MRO for the next implementation after the given class |
| `pa_is_exc` | `(void*, str* type) -> i64` | Whether an unknown value is an exception value of a matching type (including custom exception parent/child) |
| `pa_is_seq` | `(void*) -> i64` | Whether it is a list/tuple carrier (pre-check for sequence patterns) |
| `pa_is_dict` | `(void*) -> i64` | Whether it is a dict/set carrier (pre-check for mapping patterns) |
| `pa_is_str` / `pa_is_complex` | `(void*) -> i64` | Type patterns for `str()` / `complex()` on unknown values |
| `pa_str_eq_unknown` / `pa_complex_eq_unknown` | `(void*, lit*) -> i64` | String/complex pattern comparison on unknown values |
| `pa_dict_copy` | `(PyAdamasDict*) -> PyAdamasDict*` | Shallow copy for `**rest`, then `dict_remove` deletes matched keys |

Static string literals have rc `0x80000000` (immortal) and are not on the GC heap chain; module entry first calls `pa_register_literals` to register them in the RC index, so unknown type checks can safely confirm "this machine word really points to a PyAdamasStr". Immediately after, it also calls `pa_static_strs_init` to fill the 256-entry intern table -- single-byte ASCII literals index `pa_char_tab` directly in generated code, so the table must be valid before any function body runs.

Class pattern fields still use compile-time offsets directly with `field.get`: subclasses keep the parent field prefix, so the pattern class's own field offsets hold for all subclass instances.

### Exceptions

| Function | Signature | Semantics |
|---|---|---|
| `pa_handler_push` | `() -> handler*` | Pushes a handler record, saving the temp stack watermark and frame stack top (setjmp path) |
| `pa_handler_leave` | `(handler*) -> void` | Pops the record and `rc_cleanup`s to the watermark |
| `pa_handler_discard` | `(handler*) -> void` | Only pops the record, does not clean temp values (for early exit) |
| `pa_frame_unwind` | `(PyAdamasFrame* target) -> void` | setjmp path: releases heap slot references of all frame records above target |
| `pa_frame_unwind_to_cfa` | `(uintptr_t target_cfa) -> void` | Table-driven path (plan G): called by the personality in phase 2 on the handler frame, releases frame records with `cfa <= target` |
| `pa_eh_throw` | `(PyAdamasException*) -> i32` | Table-driven throw: wraps into `_Unwind_Exception` then calls `_Unwind_RaiseException`; returns `PA_EH_UNCAUGHT` / `PA_EH_FATAL`, on success control has gone to the LP and it does not return |
| `pa_eh_landing` | `(void* unwound) -> PyAdamasException*` | LP entry: moves the exception from the unwind wrapper back to global state (foreign exceptions return NULL) |
| `pa_eh_land` | `(void* unwound) -> void` | `pa_eh_landing` + `pa_eh_done`; foreign exceptions panic (called by generated LP entry) |
| `pa_eh_done` | `() -> void` | Deletes the unwind wrapper (idempotent; the exception body is not freed here) |
| `pa_eh_rethrow` | `() -> void` | LP dispatch no match: rethrows the same exception, restarts phase 1 (noreturn) |
| `pa_eh_raise_prep` / `pa_eh_raise_prep_value` / `pa_eh_raise_prep_instance` | `(...) -> PyAdamasException*` | Direct-jump path: "construct exception + set globals + write agreed slots", **does not throw** |
| `pa_eh_raise` / `pa_eh_raise_value_from` / `pa_eh_reraise` | `(...) -> void` | Table-driven throw entries (prep + `pa_eh_throw`; noreturn) |
| `pa_eh_enter` / `pa_eh_leave` | `() -> void` | Enter/leave zero-cost try protection, maintaining `pa_eh_depth` (counter, supports nesting) |
| `pa_exc_matches` | `(str* type) -> i64` | Whether the current exception is of that type (built-in parent table + custom exception registry) |
| `pa_exc_accept` | `() -> str*` | pending -> current, returns the message as a new string |
| `pa_exc_accept_value` | `() -> excval*` | pending -> current, returns the exception value (`except as e`) |
| `pa_exc_value_new` | `(str* type, str* msg) -> excval*` | Constructs an exception value; msg NULL means no arguments |
| `pa_exc_value_from_exc` | `(PyAdamasException*) -> excval*` | Copies a value object from the control-flow exception |
| `pa_exc_from_value` | `(excval*) -> PyAdamasException*` | Converts to a malloc'ed pending exception |
| `pa_exc_value_args` | `(excval*) -> tuple*` | `e.args` (borrowed; elements are all str) |
| `pa_exc_value_str` | `(excval*) -> str*` | Message string for `str(e)` / `print(e)` |
| `pa_raise_value` | `(excval*) -> void` | Throws an exception value (noreturn) |
| `pa_raise_value_from` | `(excval*, excval*|0) -> void` | Throws an exception value and sets cause (noreturn) |
| `pa_exc_value_cause` | `(excval*) -> excval*` | `e.__cause__`, NULL if none |
| `pa_exc_register` | `(str* child, str* parent) -> void` | Registers parent-child relation for custom exception classes |
| `pa_exc_done` | `() -> void` | Releases current, restores the previous exception context |
| `pa_exc_clear` | `() -> void` | Suppresses and releases pending |
| `pa_exc_reraise` | `() -> void` | Continues unwinding outward (setjmp path; noreturn) |
| `pa_exc_take_value` | `() -> excval*` | Copies pending into an exception value and clears it (finally across suspension saves the exception to re-raise) |
| `pa_exc_reraise_value_if` | `(excval*) -> void` | If non-null throws that exception value, else returns (re-raise after finally) |
| `pa_exc_type_name` | `() -> str*` | New string of the pending type name |
| `pa_exc_message` | `() -> str*` | New string of the pending message |
| `pa_exc_info` | `() -> tuple*` | `sys.exc_info()`: `(class, excval, tb)`; outside an except body returns `(None,None,None)` |
| `pa_tb_frames` | `(void* tb) -> list*` | `__pa_tb_frames(tb)`: `list[(file, line, func)]`, outer to inner; empty when the `PYADAMAS_LANG_GAPS` gate is off |
| `pa_raise` | `(str* type, str* msg) -> void` | Sets pending then `exc_longjmp`: `pa_eh_depth > 0` uses `_Unwind`, else longjmp (noreturn) |
| `pa_reraise` | `() -> void` | bare raise: rethrows current (in zero-cost regions this is `pa_eh_reraise`; noreturn) |
| `pa_raise_c` | `(const char*, const char*) -> void` | Runtime error entry, shares `exc_longjmp` with generated-code throws (noreturn) |

### Modules

| Function | Signature | Semantics |
|---|---|---|
| `pa_import_module` | `(i64* ready, void (*init)(void)) -> void` | Lazy init: when ready is 0, sets it to 1 and calls the module init |
| `pa_gc_add_roots` | `(void** roots, i64 n) -> void` | Appends a root table; the entry first calls `gc_init`; imported modules append at init entry |

Module globals are ordinary static slots exported by generated code; `init` is the generated `void(void)` module top level; it does not release module globals or shut down before returning. The entry function is responsible for `GcShutdown` / `RcShutdown`.

### Built-in modules math / sys

| Function | Signature | Semantics |
|---|---|---|
| `pa_math_sqrt` etc. | `(double) -> double` | sqrt/fabs/sin/cos/tan/log/log2/log10/exp; domain errors raise ValueError |
| `pa_math_floor/ceil` | `(double) -> i64` | Python floor/ceil return int |
| `pa_math_pow/fmod` | `(double, double) -> double` | libm wrappers; fmod division by zero raises ValueError |
| `pa_sys_set_args` | `(i64 argc, char** argv) -> void` | Generated `main` initializes argv; the list can immediately be registered as a GC root |
| `pa_sys_argv` | `() -> list*` | Borrows the global argv list |
| `pa_sys_exit` | `(i64 code) -> void` | Direct `exit(code)`, noreturn |

### random / os / subprocess

| Function | Signature | Semantics |
|---|---|---|
| `pa_random_new` | `(i64 seed) -> random*` | Allocates MT19937 state; seed `INT64_MIN` seeds from time + pid |
| `pa_random_seed` | `(random*, i64 seed) -> void` | Reseeds per CPython `seed(int, version=2)` |
| `pa_random_next` | `(random*) -> f64` | `genrand_res53`, bit-identical to CPython `random()` |
| `pa_random_randint` | `(random*, i64 a, i64 b) -> i64` | `a + _randbelow(b - a + 1)`; empty range raises ValueError |
| `pa_random_choice` | `(random*, list*) -> i64` | Returns a borrowed element; empty sequence raises IndexError |
| `pa_random_uniform` | `(random*, f64 a, f64 b) -> f64` | `a + (b - a) * random()` |
| `pa_random_shuffle` | `(random*, list*) -> void` | In-place Fisher-Yates, same swap order as CPython |
| `pa_random_g*` | same but without random* | Module-level functions share one static global RNG (not on the GC chain) |
| `pa_os_mkdir/rmdir/remove/rename` | `(str*, ...) -> void` | Failure raises an OSError subclass (ENOENT -> FileNotFoundError, etc.) |
| `pa_os_getcwd` | `() -> str*` | New string |
| `pa_os_cpu_count` | `() -> i64` | `_SC_NPROCESSORS_ONLN` |
| `pa_os_listdir` | `(str*) -> list*` | New list[str], in `os.listdir` order |
| `pa_os_getenv` | `(str* name, str* def) -> str*` | Missing returns `def`; the compiler passes an empty string by default |
| `pa_os_path_join` | `(list*) -> str*` | posixpath.join semantics; the argument is a list of strings |
| `pa_os_path_exists/isdir/isfile` | `(str*) -> i64` | access/stat, returns 0/1 |
| `pa_os_path_basename/dirname/normpath/abspath/expanduser` | `(str*) -> str*` | posixpath equivalents |
| `pa_os_path_splitext` | `(str*) -> list*` | `(root, ext)` 2-tuple (represented as a list) |
| `pa_subprocess_run` | `(list* argv, i64 capture, i64 text, f64 timeout, i64 check) -> proc*` | fork/execvp + pipe capture; timeout < 0 means no timeout; on timeout SIGKILL then raises TimeoutExpired; check and rc != 0 raises CalledProcessError |
| `pa_subprocess_returncode` | `(proc*) -> i64` | Normal exit code, or negative signal number when terminated by signal |
| `pa_subprocess_stdout/stderr` | `(proc*) -> str*` | New string; empty if not captured |

### time / file / itertools / collections / json

| Function | Signature | Semantics |
|---|---|---|
| `pa_time_time` | `() -> f64` | `CLOCK_REALTIME`, seconds |
| `pa_time_monotonic` | `() -> f64` | `CLOCK_MONOTONIC`, seconds |
| `pa_time_perf_counter` | `() -> f64` | Monotonic high-resolution clock, seconds |
| `pa_time_sleep` | `(f64) -> void` | `nanosleep`; negative treated as 0 |
| `pa_file_open` | `(str* path, i64 fd, str* mode, i64 buffering, i64 newline, i64 closefd) -> file*` | When `fd >= 0` wraps an existing descriptor; text mode defaults to UTF-8 |
| `pa_file_config` | `(file*, str* enc, str* errors) -> void` | Sets encoding/error policy |
| `pa_file_read/readline/readlines` | `(file*, i64 n/hint) -> str*/list*` | Text read; `readlines` returns list[str] |
| `pa_file_write/writelines` | `(file*, str*/list*) -> i64/void` | Write; returns bytes written |
| `pa_file_seek/tell/truncate` | `(file*, i64, ...) -> i64` | Positioning/truncation |
| `pa_itertools_chain` | `(list*, list*, i64 elem_kind) -> list*` | Concatenates two lists; `islice` expands during lowering and has no runtime entry |
| `pa_itertools_repeat` | `(i64 v, i64 n, i64 elem_kind) -> list*` | n copies of v |
| `pa_collections_counter` | `(list*, i64 key_kind, i64 key_own) -> dict*` | Counts frequencies, returns a dict |
| `pa_collections_most_common` | `(dict*, i64 n) -> list*` | `(key, count)` descending by count, stable |
| `pa_json_dumps` | `(i64 v, str* desc) -> str*` | Serializes by compile-time type descriptor |
| `pa_json_loads` | `(str* text, str* desc) -> i64` | Parses by descriptor; type mismatch raises ValueError |

### struct / datetime / pathlib / deque

| Function | Signature | Semantics |
|---|---|---|
| `pa_struct_new` | `(i64 size) -> void*` | Allocates `[RC header][payload]`, fields zeroed |
| `pa_struct_copy` | `(void* src, i64 size) -> void*` | Allocates a new copy and memcpys the whole block |
| `pa_date_new/pa_datetime_new` | `(i64 y, i64 mo, i64 d[, i64 h, i64 mi, i64 s]) -> datetime*` | Construction; dates validate against actual month lengths (including leap years) |
| `pa_datetime_now` | `(i64 is_date) -> datetime*` | `date.today()` / `datetime.now()` |
| `pa_datetime_field` | `(dt*, i64 idx) -> i64` | year/month/day/hour/minute/second/weekday |
| `pa_datetime_isoformat/strftime` | `(dt*, ...) -> str*` | ISO text / `strftime` |
| `pa_datetime_replace` | `(dt*, list* fields) -> datetime*` | Replaces fields, returns a new object |
| `pa_datetime_add_delta/diff` | `(dt*, td*, i64 sub)` / `(dt*, dt*)` | Date +/- timedelta, date subtraction yields timedelta |
| `pa_datetime_cmp` | `(dt*, dt*) -> i64` | Compares by value |
| `pa_timedelta_new` | `(i64 days, i64 seconds, i64 microseconds) -> timedelta*` | Normalizes into days/seconds/microseconds |
| `pa_timedelta_field` | `(td*, i64 idx) -> i64` | 0 days / 1 seconds / 2 microseconds |
| `pa_timedelta_total_seconds` | `(td*) -> f64` | `total_seconds()` |
| `pa_timedelta_cmp` | `(td*, td*) -> i64` | -1 / 0 / 1 |
| `pa_timedelta_add/sub` | `(td*, td*) -> td*` | Add/subtract, returns a new object |
| `pa_timedelta_mul/neg` | `(td*, i64) -> td*` / `(td*) -> td*` | Multiply by integer, negate |
| `pa_timedelta_floordiv_int/truediv_int` | `(td*, i64) -> td*` | Divide by integer |
| `pa_timedelta_floordiv_td/truediv_td` | `(td*, td*) -> i64` / `f64` | timedelta division |
| `pa_timedelta_str` | `(td*) -> str*` | `str(timedelta)`, aligned with CPython |
| `pa_path_new/str/join` | `(str*) -> path*` / `(path*) -> str*` / `(path*, str*) -> path*` | Construction, to string, `/` join |
| `pa_path_name/stem/suffix/parent/parts` | `(path*) -> str*/path*/list*` | Path components |
| `pa_path_exists/is_file/is_dir/is_absolute` | `(path*) -> i64` | Filesystem query / absolute-path test |
| `pa_path_read_text/write_text` | `(path*) -> str*` / `(path*, str*) -> i64` | Text read/write |
| `pa_path_read_bytes/write_bytes` | `(path*) -> bytes*` / `(path*, bytes*) -> i64` | Byte read/write |
| `pa_path_iterdir/glob/mkdir` | `(path*, ...) -> list*/i64` | List directory, glob, make directory |
| `pa_path_unlink/rmdir/with_suffix` | `(path*, ...) -> i64/path*` | Delete, replace suffix |
| `pa_path_relative_to/resolve/absolute/touch` | `(path*, ...) -> path*/i64` | Path operations and create empty file |
| `pa_deque_new/from_list` | `(i64 maxlen) -> deque*` / `(list*, i64 maxlen) -> deque*` | Construction; maxlen 0 means unbounded |
| `pa_deque_append/appendleft` | `(dq*, v, ...) -> void` | Push at either end, retains by element ownership |
| `pa_deque_pop/popleft` | `(dq*) -> v` | Pop at either end |
| `pa_deque_len/maxlen/get/set` | `(dq*, ...) -> i64/v` | Length, capacity, index read/write |
| `pa_deque_rotate/clear/extend/extendleft` | `(dq*, ...) -> void` | Rotate, clear, batch append |
| `pa_deque_to_list` | `(dq*) -> list*` | Materializes into a list |
| `pa_deque_remove/count/index/insert/reverse/copy` | `(dq*, ...) -> ...` | Sequence methods |

### re

| Function | Signature | Semantics |
|---|---|---|
| `pa_re_compile` | `(str* pat, i64 flags) -> regex*` | Compiles a Pattern; syntax errors raise ValueError |
| `pa_re_search_str` | `(str* pat, str* text, i64 flags, i64 mode) -> match*` | mode 0 search / 1 match / 2 fullmatch; no match returns 0 |
| `pa_re_search` | `(regex*, str* text, i64 mode) -> match*` | Pattern method; no match returns 0 |
| `pa_re_findall_str` / `pa_re_findall` | `(...) -> list*` | Returns `list[str]`, elements are whole matches |
| `pa_re_sub_str` / `pa_re_sub` | `(...) -> str*` | Replacement; `\1`..`\9` reference groups |
| `pa_re_split_str` / `pa_re_split` | `(...) -> list*` | Splits by match, without capture groups |
| `pa_re_escape` | `(str*) -> str*` | Escapes regex metacharacters and whitespace |
| `pa_re_group` / `groups` / `start` / `end` / `span` | `(match*, i64 n) -> ...` | Match methods; unmatched `group` returns an empty string, `start`/`end` return -1 |

### Objects

| Function | Signature | Semantics |
|---|---|---|
| `pa_obj_new` | `(i64 size, dtor, gc_release) -> void*` | `rc_alloc` allocates an INSTANCE payload, zero-filled; `size < 8` panics. Generated code passes dtor/gcrel = 0 (actual dtor/gcrel live in class metadata `meta[8]/[9]`) |

### Generators

| Function | Signature | Semantics |
|---|---|---|
| `pa_gen_new` | `(i64 n_slots, i64 resume, i64 release, i64 kind) -> void*` | Allocates an OBJ_GEN heap frame (10-word header, slots from `8*(10+s)`); `kind`: 0 generator / `PYADAMAS_CORO_MAGIC` coroutine / `PYADAMAS_AGEN_MAGIC` async generator |
| `pa_gen_next` | `(void*) -> i64` | Resumes and gets the next value; raises StopIteration at end |
| `pa_gen_next_opt` | `(void*, i64* ok) -> i64` | For loops: writes `ok=0` at end, no exception |
| `pa_gen_send` | `(void*, i64) -> i64` | Sends a value to `x = yield v` |
| `pa_gen_send_opt` | `(void*, i64, i64* ok) -> i64` | For `yield from`: forwards send, writes `ok=0` at end; non-generator frame raises TypeError |
| `pa_gen_throw` | `(void*, excval*) -> i64` | `gen.throw(exc)`: converts the exception into frame injection and resumes; if already finished, throws the exception to the caller |
| `pa_gen_throw_opt` | `(void*, i64 exc, i64* ok) -> i64` | `yield from` throw forwarding: writes `ok=0` when the child finishes and returns its return value; if uncaught, the exception is thrown at the outer suspension point |
| `pa_gen_close` | `(void*) -> void` | Runs suspension-point cleanup; exceptions propagate out |
| `pa_gen_finalize` | `(void*) -> void` | Cleanup when the refcount reaches zero; exceptions swallowed |
| `pa_handler_suspend` | `(void*) -> void` | yield/await: detaches the handler record from the global stack |
| `pa_handler_rearm` | `(void*) -> void` | Resume: re-pushes the record and updates the temp-value watermark and frame stack top |
| `pa_handler_free` | `(void*) -> void` | close: frees suspended records |
| `pa_coro_rethrow` | `(void*) -> void` | Throws the injected exception in the resume frame (noreturn) |
| `pa_asyncio_run` | `(void* coro) -> i64` | Runs the event loop until the root coroutine ends, returns result or raises |
| `pa_asyncio_sleep` | `(double) -> void*` | Creates a millisecond timer awaitable |
| `pa_asyncio_wait_for` | `(void* aw, f64 secs) -> void*` | `asyncio.wait_for`: awaitable + timeout race (awaitable kind 8) |
| `pa_asyncio_gather` | `(list*, i64) -> void*` | Creates a gather awaitable (does not take over the argument list); the second parameter is the RC category of result elements (0 raw value / 1 heap ref / 2 unknown) |
| `pa_asyncio_create_task` | `(void* coro, i64 kind) -> void*` | Schedules the coroutine immediately, returns a task awaitable; `kind` is the RC category of result elements (0 raw value / 1 heap ref / 2 unknown); a Task can be awaited by multiple coroutines simultaneously |
| `pa_asyncio_task_done` | `(void*) -> i64` | Whether the task has finished |
| `pa_asyncio_task_cancel` | `(void*) -> i64` | Requests cancellation; unbinds the current awaitable and injects CancelledError |
| `pa_asyncgen_anext` | `(void*) -> void*` | Creates an `__anext__` driver object for an async generator |
| `pa_asyncgen_asend` | `(void*, i64) -> void*` | `asend(v)` driver object; ownership of v transfers to the driver |
| `pa_asyncgen_aclose` | `(void*) -> void*` | `aclose()` driver object, close dispatch or inject GeneratorExit |
| `pa_asyncgen_athrow` | `(void*, excval*) -> void*` | `athrow(exc)` driver object, injects the exception at the suspension point |
| `pa_asyncio_future_new` | `() -> void*` | Creates a Future (multi-waiter, callback list) |
| `pa_future_set_result` | `(void*, i64) -> void` | Sets the result and wakes all waiters |
| `pa_future_set_exception` | `(void*, str*) -> void` | Sets failure (type `Exception`, message string), wakes waiters and runs callbacks |
| `pa_future_add_callback` | `(void*, i64 fn) -> void` | Registers a completion callback; if already complete, calls it immediately and synchronously |
| `pa_call1` | `(void* fn, i64 arg) -> void` | Trampoline: calls a single-argument PyAdamas function value per the closure ABI |
| `pa_future_result` | `(void*) -> i64` | Gets the result; unfinished raises RuntimeError, failure raises an exception copy |
| `pa_future_exception` | `(void*) -> str*` | Failure message; NULL on success |
| `pa_future_cancel/done/cancelled` | `(void*) -> i64/bool` | Future state |
| `pa_asyncio_task_result/exception/cancelled` | `(void*) -> i64/str*` | Task result and state |
| `pa_asyncio_wait_fd` | `(i64 fd, i64 write) -> void*` | Creates an fd wait object, woken by the event loop via poll |

### Reference counting

**Generated code no longer does `call pa_rc_inc` / `pa_rc_dec`.** The backend in `src/backend/emit.py` / `emit_alu.py` etc. has dedicated emission for RC inc/dec/mark/cleanup, modeled after `pa_rc_inc_fast` / `pa_rc_dec_fast` in `rt_internal.h`: only slow paths `call pa_rc_inc_slow` / `pa_rc_dec_slow`. The inc inline criteria are NULL, immortal literal (`rc == 0x80000000`, skipped directly), `rc <= 0` (slow path error); dec criteria are NULL, `pa_gc_phase_fast != 0` (during collection only register the edge, cannot re-enter release), immortal, and `rc <= 1` (zero must take the slow path to actually release). The inline path reads only one header field, `-16(%p)` (`rc` is 16 bytes before the payload pointer and the header is at `p-32`); codegen pre-sets 32-byte headers for string/closure literals, with `rc`/`size` as `.long`. Statistics mode is used only as a slow-path criterion inside the runtime's inline versions (`*_fast`); generated code does not check it. Measurement: in perf samples of queue_sim / str_build these four functions account for 8.2%/11.4% (cleanup), 4.0%/3.0% (inc), 4.2%/3.7% (dec), while their bodies are only 3-6 instructions -- call/ret plus callee-save overhead costs more than the work they do.

`pa_rc_mark` is inlined even more thoroughly: it is just `return temp_len;`, so generated code uses one `movq temp_len(%rip), %rax` instead of a call. `pa_rc_cleanup` only inlines the most common exit, "return immediately if the watermark is unchanged"; everything else goes to the original function. When a slow path falls back to the runtime function it **must** spill/reload fp slots: xmm registers are all caller-saved, and the slow path may trigger destructors, so without spilling they would be clobbered.

The runtime's own `.c` files also inline: the header macros `pa_rc_inc` / `pa_rc_dec` to `*_fast`, and only `rt_core.c` (`PA_RC_NO_INLINE`) provides the external symbol definitions -- C `static inline` does not emit external symbols, so the two symbols generated code calls must be defined once separately. The fast path touches only `h->rc` and two global aliases, letting the compiler flatten the whole decision sequence at the call site.

**Temporary-value stack**: globals `void** temp_stack; int64_t temp_len, temp_cap;`. `pa_rc_temp(p)` pushes without **incrementing the count** -- the stack takes over the one reference the producer already holds (immortal objects are skipped and not pushed); `pa_rc_mark()` directly `return temp_len;`, and `pa_rc_cleanup(mark)` pops the watermark to mark and decs each entry; equal watermarks return after one compare (measured: at least 100k of 656k cleanups were no-ops), and an out-of-range mark panics. `pa_rc_temp_take(p)` **takes** that new value off the stack, transferring ownership to the slot/field/return value so cleanup no longer releases it: it checks the stack top first (container construction's "push then take" is the dominant pattern), otherwise searches backwards from `temp_len-2` and swaps with the top on hit. `pa_rc_temp_unknown(v)` is the unknown version: first checks the RC index to confirm a heap object, then pushes.

| Function | Signature | Semantics |
|---|---|---|
| `pa_rc_inc` | `(void*) -> void` | Ref +1; null pointers and immortal literals skipped (runtime internals inline via `pa_rc_inc_fast`) |
| `pa_rc_inc_slow` | `(void*) -> void` | Slow path: stats counting, NULL, `rc <= 0` error |
| `pa_rc_inc_unknown` | `(i64) -> i64` | Conservative retain of an unknown value via the heap registry; not a heap pointer does nothing (first excludes small integers by `< 65536`) |
| `pa_rc_dec_unknown` | `(i64) -> void` | Conservative release of an unknown value via the heap registry; not a heap pointer does nothing |
| `pa_rc_dec` | `(void*) -> void` | Ref -1; at zero calls `dtor` from the kind table, then returns to the matching freelist or `free` by kind/size (runtime internals inline via `pa_rc_dec_fast`) |
| `pa_rc_dec_slow` | `(void*) -> void` | Slow path: stats, during GC only registers the edge, at zero `rc_unlink` + `dtor` from the kind table + pool/free (untracked objects skip `rc_unlink`; instances first call `__del__` from metadata) |
| `pa_rc_temp` | `(void*) -> void` | Pushes an expression temporary, taking over the producer's reference (no inc; immortal objects not pushed) |
| `pa_rc_temp_unknown` | `(i64) -> void` | Unknown version: checks the registry to confirm a heap object before pushing |
| `pa_rc_temp_take` | `(void*) -> void` | Takes the new value off the temp stack, transferring ownership to a slot/field/return value |
| `pa_rc_mark` | `() -> i64` | Returns the current temp stack watermark (generated code inlines as one load) |
| `pa_rc_cleanup` | `(i64 mark) -> void` | Releases down to the given watermark; unchanged watermark returns immediately, out-of-range panics |
| `pa_rc_stats_init` | `() -> void` | `PYADAMAS_RC_STATS` reports `[rc]` and `[instances]` at exit: allocation requests, requested instance payload bytes and new instance slabs on the reporting thread |
| `pa_rc_shutdown` | `() -> void` | Before the entry function exits, decs remaining temp values on the stack then frees stack storage (under exact-RC, leftover untracked leaves can only be freed by RC; direct free would leak permanently) |
| `pa_register_literals` | `(void** objs, i64 n) -> void` | Registers the module's static string literals in the RC index (registers only, not on the GC chain) |
| `pa_static_strs_init` | `() -> void` | Fills the 256-entry intern table `pa_char_tab`; the generated `main` calls it in its prologue, and single-byte literals index it directly |
| `pa_closure_new` | `(i64 code, i64 n_caps) -> closure*` | Allocates the closure payload and attaches the cell destructor |

### Cycle collector

| Function | Signature | Semantics |
|---|---|---|
| `pa_gc_init` | `(void** roots, i64 n, void* stack_top) -> void` | Registers the global root table and stack top, called once by the generated `main`; reads each env var once: `PYADAMAS_GC_STATS` / `PYADAMAS_GC_CONSERVATIVE` / `PYADAMAS_GC_INCR_MARK` / `PYADAMAS_GC_THREAD` / `PYADAMAS_GC_BGSTATS` / `PYADAMAS_GC_DISABLE` (`PYADAMAS_GC_TIMING` is read live per collection, not cached) |
| `pa_gc_collect` | `() -> void` | Manually triggers a major (gcbench); regular triggers happen at `rc_alloc` allocation points: minor threshold initial 2MB, major initial 8MB, then adaptive per Go pacer / old-generation live bytes; sweeping of large-set majors is advanced by subsequent allocations |
| `pa_gc_unref_child` | `(void*) -> void` | Child ref adjustment in release callbacks during collection: when `gc_phase` is non-zero only adjust counts/register edges, otherwise normal `rc_dec` |
| `pa_gc_defer_free` | `(void*) -> void` | Defers freeing secondary buffers during incremental marking (the marking thread may be reading `list->data` / `dict->entries`); when `GC_DEFER_CAP` is full, `free` immediately |
| `pa_gc_mark_active` | `() -> i32` | Whether the background marking thread is running (`gc_incr_state == 1`); containers check it before returning to the pool to decide whether to use `pa_gc_defer_free` |
| `pa_gc_write_barrier` | `(i64) -> void` | Dijkstra insertion barrier: shades new values during marking; 4096-entry buffer, effective at runtime only when `gc_incr_state == 1`. IR emission is gated by compile-time `PYADAMAS_GC_BARRIER=1`, default off -> generated asm byte-identical |
| `pa_gc_shutdown` | `() -> void` | Program exit: first finishes in-flight incremental collection, then sweeps under "whole heap is garbage" to hand over outgoing edges, decs `gc_pend`, frees the whole chain, and finally clears freelists/buffer pools; untracked objects are not on the chain and must already have been freed by RC (entry shutdown ordering handles it) |

### Strings

| Function | Signature | Semantics |
|---|---|---|
| `pa_str_concat` | `(str*, str*) -> str*` | New object, two `memcpy`s |
| `pa_str_repeat` | `(str*, i64) -> str*` | Repeats n times; one allocation + `memcpy`, negative count returns an empty string |
| `pa_str_char_at` | `(str*, i64) -> str*` | Negative indices add `pub` (code point count); out of range raises IndexError; ASCII returns the interned single-byte string (no allocation), non-ASCII encodes 1-4 bytes on demand |
| `pa_char_str` | `(i64) -> str*` | Looks up the 256-entry intern table by **character code** (`c & 0xff`, not a numeric value); only 0x00-0x7F are valid single-byte strings, other slots have `pub = 0` |
| `pa_str_from_i64` | `(i64) -> str*` | Hand-written decimal, no `snprintf`; 0..9 returns the interned digit character (`pa_char_str('0' + v)`, zero allocation) |
| `pa_str_any` | `(i64) -> str*` | Unknown value: heap strings returned as-is with a reference added, otherwise formatted as an integer |
| `pa_str_from_f64` | `(double) -> str*` | CPython `repr` rules, see below |
| `pa_str_from_bool` | `(i64) -> str*` | Statically interned `"True"` / `"False"` |
| `pa_str_from_none` | `() -> str*` | Statically interned `"None"` |
| `pa_find_bytes` | `(const char*, i64, const char*, i64, i64) -> i64` | `memchr` for the first byte + `memcmp` verify; shared by `find`/`count`/`replace`/`split`/`in` |
| `pa_str_eq` | `(str*, str*) -> i64` | Same object hits first (`a == b`); then length, single-byte/bulk bytes; returns 0/1 |
| `pa_str_cmp` | `(str*, str*) -> i64` | Three-way comparison, returns -1/0/1; <=8 bytes uses an inline loop, longer uses `memcmp` |
| `pa_str_capwords` | `(str*) -> str*` | Single-pass `string.capwords`: splits on ASCII whitespace, capitalizes first letter / lowercases the rest, allocates one output string |
| `pa_percent_format` | `(str* pat, list* args, str* desc, i64 is_bytes) -> str*` | printf-style `%`; each byte of `desc` describes an argument domain (`i` int, `b` bool, `f` float, `s` str/bytes, `n` None); invalid combinations raise TypeError |

`pa_str_cmp` uses `memcmp`, which is valid because UTF-8 byte order matches code point order (a design property of UTF-8), so results equal Python string comparison.

### Hash / Base64

| Function | Signature | Semantics |
|---|---|---|
| `pa_sha256_digest` | `(str*) -> str*` | SHA-256, returns a 32-byte digest (bytes and str share the representation) |
| `pa_sha256_hex` | `(str*) -> str*` | SHA-256 lowercase hex, 64 characters |
| `pa_b64encode` | `(str*, i64 urlsafe) -> str*` | Base64 encoding; non-zero `urlsafe` uses the `-_` alphabet without `=` padding |
| `pa_b64decode` | `(str*) -> str*` | Accepts both standard and URL-safe alphabets; invalid characters raise `ValueError` |

### Output

| Function | Signature | Semantics |
|---|---|---|
| `pa_print_i64` | `(i64)` | `%lld` |
| `pa_print_f64` | `(double)` | Uses `format_double` |
| `pa_print_bool` | `(i64)` | `True` / `False` |
| `pa_print_str` | `(str*)` | Writes `len` bytes raw, no newline |
| `pa_print_none` | `()` | `None` |
| `pa_print_sep` | `()` | One space |
| `pa_print_end` | `()` | One newline |

`print(sep=..., end=...)` reuses `pa_print_str` -- a custom separator is just "write a string raw", so no separate function is needed.

### panic

| Function | Trigger | Output |
|---|---|---|
| `pa_panic` | User-level panic / remaining internal errors | Raises `RuntimeError`; when uncaught, `pyadamas: uncaught ...` |
| `pa_panic_div0` | Integer division / modulo by 0 | Raises `ZeroDivisionError` |
| `pa_panic_overflow` | `INT64_MIN / -1` | Raises `OverflowError` |

These errors are catchable by `except` when a handler exists; with no handler, first `pa_print_traceback()` prints a function-level `Traceback (most recent call last)`, then `pyadamas: uncaught <type>: <message>` is printed and the process calls `exit(1)`. Line numbers are the real throw-site line; the frame count equals the physical call stack, and `-O2` inlining reduces the number of frames (logical frames not implemented, see [../reference/compatibility.md](../reference/compatibility.md)). It uses libgcc's `_Unwind_Backtrace` to fetch return addresses frame by frame; only frames that hit the codegen-registered PC -> (function, line) table are printed; without a table (old artifacts / no debug info) only the message is printed. The unwinder finds FDEs via `.eh_frame`/`.eh_frame_hdr`, and `link_program` explicitly passes `-Wl,--eh-frame-hdr`. Generator/coroutine heap frames are not on the call stack: `coro_step` / `gen_run` / the async generator driver call `pa_trace_attach` to attach the resume frame to the exception when it escapes, and uncaught printing appends it (function name only, no suspension line number). Internal invariant errors and OOM still call `panic_c` and exit directly without printing a traceback.

### Helper functions outside the enumeration

| Function | Caller | Notes |
|---|---|---|
| `pa_debug_register` | Module entry | Registers the codegen-emitted PC -> (function, line) table |
| `pa_print_traceback` | Uncaught exception path | Uses `_Unwind_Backtrace` to walk frames and query the table, prints function-level `Traceback (most recent call last)` |
| `pa_trace_attach` | Generator/coroutine exception escape | Attaches the resume frame (function name/line) to the exception's trace chain |
| `pa_trace_print` | Uncaught exception path | Appends printing of coroutine/generator logical frames |
| `pa_pow_i64` | `gen_bin_int` for `Pow` | Fast exponentiation; **negative exponent returns 0** (CPython returns float) |
| `pa_abs_i64` | `abs(int)` | Integer absolute value, wrapping semantics |
| `pa_str_eq` / `pa_str_cmp` | `gen_cmp` | Fixed argument shapes, no need for enumeration |
| `pa_static_strs_init` | Generated `main` prologue / module init | Fills `pa_char_tab` and the `"True"/"False"/"None"` interned objects; must run after the index switch (whether interned objects register in the RC index depends on it) |
| `floor` / `fmod` / `pow` | libm | Float `//`, `%`, `**` use libm directly |

## Float to string

`format_double` is the longest piece in the runtime; its rules match CPython's `repr`:

1. Try precisions from 1 upward to find the **shortest digit string that `strtod` reads back to the original value**.
2. Choose the layout by decimal point position: `-4 < decpt <= 16` uses fixed notation, otherwise scientific (exponent at least two digits, signed).
3. Integer values get `.0` appended.

Two counterexamples show why shortcuts fail:

- Using `%g` directly: `%g` switches to scientific when the exponent >= precision, while the shortest digit string often has precision of only one or two digits, so `10.0` is rendered as `1e+01`.
- Searching precision downward from 17: stops "above the first failing precision" and emits extra trailing digits (`-84.992391262976952` instead of `-84.99239126297695`).

## Memory model

**Reference counting.** Every heap object (strings, lists, tuples, dicts, sets, class instances, closures...) has a hidden 32-byte `PyAdamasRc` header (fields in "Object layout"); ownership rules:

- slots / globals / fields / kind 1 list elements hold references;
- `load` / `field.get` / `list.get` only borrow and do not increment the count;
- function parameters are retained once at entry and released at exit;
- return values are retained at the return point; the caller receives a new reference;
- every new heap value enters the temp stack with `rc=1`; statement / loop / function boundaries clean up by mark.
- **New-value move**: when a freshly produced, not-yet-aliased heap value is written into a slot/global/field/container element, or directly returned, the lowerer uses `pa_rc_temp_take` to transfer the temp-stack reference to the destination, saving "retain once, then dec in cleanup"; once written and aliased or read again, it is not moved and uses normal retain. `list`/`tuple`/`dict`/`set` literals and comprehensions similarly transfer element references after successful construction.

The temp stack saves the lowerer from liveness analysis: even if a branch, `continue`, or `break` skips a cleanup path, the next boundary catches it. The cost is a few extra instructions on pure heap operations (mark/cleanup/inc/dec fast paths are inlined, see "Reference counting"); statements, loops, and functions with no temporary heap values have mark/cleanup removed during lowering, so integer code generation is unchanged.

Reference counting cannot handle two things: **cycles** and **references invisible to the type system**. They go to the cycle collector below:

- object self-cycles and cell cycles formed by mutually recursive closures: allocation exceeding the young threshold (initial 2MB) triggers minor (trial-deletion); exceeding the major threshold (initial 8MB, then adaptive to old-generation live bytes) triggers major (mark-sweep); process exit also clears the whole heap.
- `unknown` container elements, unknown fields/globals: writes hold with `pa_rc_inc_unknown` (or `pa_rc_inc` for known heap types), overwrite/destroy release with `pa_rc_dec_unknown`. The registry first confirms the machine word points to a heap object, so integers and static literals are never wrongly decremented; container kind 2, `field_heap == 2`, and globals' `maybe_unknown` take this path. The remaining imprecision is unknown-typed **local slots**: they are borrowed references, not counted in rc, and conservatively scanned via frame-record addresses + temp-area bitmap; expression temporaries are held and released by `pa_rc_temp_unknown`, not a gap.
- The registry maintains an open-addressing index (tombstone reuse, resize or in-place compaction based on live count); the index itself only grows with live object count. In exact-RC mode (the compiler proves the whole program has no unknown), the entry calls `pa_disable_unknown_index` to disable the index; `pa_set_index_readonly` is a read-only mode (index not maintained, queries always fail, but allows unknown to take container-bitmap/frame-record paths that do not rely on the index).
- `PYADAMAS_RC_PAGE_HINT=1` enables eight thread-local slot hints for the page
  bitmap index. A hint is a candidate table index, never a header address or a
  cached liveness result. Mask it to the current capacity and compare the page
  base before reading the live bit. Rehash, page reuse, partial deletion and
  changes between per-worker and shared tables therefore need no invalidation.
  `PYADAMAS_RC_INDEX_STATS=1` reports `hint_hits` (page matches, not necessarily
  live slots). The legacy hash index does not consult these hints.
- `PYADAMAS_RC_INDEX_SELFTEST=2` checks live, partially deleted and emptied pages
  as well as real allocations. Synthetic addresses have no owner header and use
  the local context directly. Allocation, RC and sweep all disable instance slabs
  for ASan and allocator-debug builds.
- **Destruction timing**: `__del__` exists -- when RC reaches zero, before calling dtor, it is called once via the metadata dunder table; if `__del__` triggers another object's destruction, that layer's `__del__` is skipped (re-entrancy guard). GC cycle sweep (`gc_free_body`) **does not run user code**, so `__del__` in cycles does not execute (difference from CPython). If an object is resurrected, existing weak references are kept; GC sweep invalidates weak references to garbage objects before freeing the object body. GC is single-threaded generational by default; `PYADAMAS_GC_INCR_MARK` / `PYADAMAS_GC_THREAD` enable incremental marking and a background marking thread (opt-in, off by default, see "Cycle collector"). Major **sweep** is sliced by set size (>= 20000 objects spreads over subsequent `rc_alloc`); the default path **still marks synchronously**.

Static types make RC instrumentation positions deterministic: assignment, argument passing, return, and container writes are explicit refcount increment/decrement points. GC is only a fallback, not a replacement for RC.

**Deep-chain destruction**: dropping nested containers can overflow the C recursion stack, so destruction uses a dtor depth gate of 128 plus an explicit reclaim stack with iterative refill (`rc_release_zeroed`, with the defer point before `rc_unlink`). 1e6-deep and 100k-deep vthread cases work; above 128 levels, branched destruction order diverges from CPython's trashcan in the same way (known limitation).

**Exception paths**: skipping ordinary function frames does not run `release_slots`; the two unwinding mechanisms each have their own:

- setjmp path: `exc_longjmp` first calls `pa_frame_unwind(handler_top->frame)` to release and zero each slot by frame record;
- table-driven path: the personality calls `pa_frame_unwind_to_cfa` in the handler frame during phase 2 (plan G), with the same semantics.

The lowest two bits of a slot address are flags: bit0 means "may be non-heap" (use `pa_rc_dec_unknown`); bit1 means "borrowed reference only scanned by GC" (skipped by exception unwinding, not released). Frame records also serve as GC shadow root tables (6-word header: `prev`/`n`/`scan_base`/`scan_words`/`scan_mask`/`cfa` + slot address array). The handler record's `mark` watermark is cleared precisely by the landing pad's `RcCleanup`; generator/coroutine slots live in the heap frame and are released by the frame's gcrel.

## Cycle collector

Reference counting immediately frees non-cyclic garbage, so the collector only handles cycles. **Generational**: objects allocated since the last collection that have not been promoted are in the young generation (`young_buf`, index in `young_idx`); the rest are old generation (`old_bytes` accounting). When `gc_ready == 0` (`PYADAMAS_GC_DISABLE=1` or uninitialized), cycle collection is disabled entirely and only RC runs (cycles leak).

**Triggers** (`rc_alloc` allocation points in `runtime/rt_core.c`):

- minor: `alloc_since_gc >= young_threshold` (initial 2MB, i.e. `PYADAMAS_GC_THRESHOLD`); afterwards recomputed by the Go pacer formula `Target = Live + (Live + roots)` (GOGC=100, `roots` = temp stack words), floor 2MB;
- major: `alloc_since_major >= major_threshold` (initial 4x2MB = 8MB, then `old_bytes*2`, floor 8MB). Two and three consecutive zero-reclaim majors raise the multiplier from 2 to 4 and 8 (cap), reset on any reclaim; the floor remains 8 MiB.

**minor (trial-deletion)**: set = young generation.

1. `gc_phase = TRIAL`: run `release` for every object in the set, subtracting each outgoing edge from the child's `rc`;
2. objects with `rc > 0` after subtraction are referenced from outside the set and are roots -- references from old objects/globals/temp stack/heap slots are in the real `rc`, so no write barrier is needed; then mark along outgoing edges. Borrowed references such as unknown local slots are not counted in `rc` and are covered by frame-record addresses + temp-area bitmap + callee-saved registers saved by `_setjmp`; exact-RC mode skips stack scanning entirely;
3. `gc_phase = RESTORE`: marked objects run `release` again to add edge counts back and are promoted to old generation;
4. sweep: garbage objects first run `release`, collecting edges to old objects into `gc_pend`; after this cycle's objects are released, these edges are processed by normal RC.

**major (mark-sweep)**: set = whole heap (`heap_head` chain; IMMORTAL objects are explicitly marked live after assembly because they may be held only by C statics and in no root). Roots include the global root table, active/saved/unwinding exception values and payloads, temp stack, frame records, registers, parked workers, and suspended vthreads. Every major hands back garbage's references to live objects and leaves before releasing the first object. **The default path marks synchronously in one pass** (`gc_drain`), slicing only the body sweep by set size: sets < `GC_INCR_MIN_SET` (20000) sweep synchronously (slicing small sets is slower and disrupts allocation-path cache locality); large sets only start `gc_incr_state = 2`, with real sweeping advanced by subsequent `rc_alloc` at `GC_SWEEP_BUDGET = 512` per step, with `GC_INCR_STRIDE = 16` allocations between steps. While sliced, `gc_phase` is non-zero: `pa_rc_dec` only adjusts counts or registers `gc_pend`, never re-entering release (otherwise re-entrant release during sweep hits pointers in the queue). The address table is built for the "this-cycle set"; for minor it is only as large as the young generation.

**Incremental marking (phase 1, opt-in)**: with `PYADAMAS_GC_INCR_MARK=1`, major goes "root scan snapshot once -> `gc_incr_state=1` sliced marking (`GC_MARK_BUDGET = 64`) -> synchronous sweep after drain -> `gc_incr_finish`", with:

- **Yuasa deletion barrier (shade-on-delete)**: when `gc_phase == GC_PHASE_INCR_MARK`, objects whose RC dec reaches zero are not freed immediately; they are shaded into the mark queue, `DEFER` is set, and they are registered in `gc_pend`, released together at cycle end (fixes UAFs such as gc_cycle_collector and missed frees such as 174);
- **Dijkstra insertion barrier**: `pa_gc_write_barrier` (4096-entry buffer) shades new values written during marking; effective at runtime only when `gc_incr_state==1`. **IR emission is compile-time gated** by `PYADAMAS_GC_BARRIER=1` (the old C++ implementation was `gc_barrier` in `cpp-final:src/lower/impl_rc.h`; the native self-hosted tree does not implement that gate yet, and the runtime entry `pa_gc_write_barrier` is retained), **default off -> generated asm byte-identical (26 hot benchmarks protected by construction)**; currently emitted only for **instance field writes** (container/slot write paths not connected; phase 1 is still a prototype).
- **mark assist**: `gc_incr_step` hooks into allocation points with a bounded budget per call, spreading long pauses into small steps (same thread, not another core).

Phase 1 measurement: enabling it caused a clear throughput regression (-32% to -52%, see [gc.md](gc.md)); the prototype does not chase performance, so it stays opt-in, off by default. When off, behavior/asm/leaks are byte-identical to synchronous marking.

**Background marking thread (phase 2, opt-in, off by default)**: starts only when both `PYADAMAS_GC_INCR_MARK=1` and `PYADAMAS_GC_THREAD=1` are set. A detached pthread scans objects from a shared work stack / thread-private LIFO (`__thread`, 4096 entries); the mutator side keeps root scanning and mark-termination (draining barrier buffers + sweep + `gc_incr_finish`). During marking the mutator returns buffers to pools / frees secondary buffers (`list->data`, dict `entries`/`order`) that the thread may be reading, so these frees go through `pa_gc_defer_free` (`GC_DEFER_CAP = 4096` deferred-free chain, freed together at termination; before the fix 5 of 8 runs crashed, after 20/20 stable). **Measured (gcbench): synchronous marking 0.170s -> incremental + background thread 0.210s, about 24% slower wall clock, off by default.** Attribution: not thread creation (20 spawns total 0.76ms), not work-stack atomics (private stack 0 improvement), not false sharing; it is `gc_mark`'s hash lookups + conservative scanning -- unknown domains have no exact type, so any machine word must take the "might be a pointer" non-dereferencing path. This is a design difference, not a tuning issue; reducing it requires improving unknown-domain type precision (compiler side) or accepting the inherent throughput cost of concurrent marking.

**Objects not on the chain do not participate.** Objects allocated by `rc_alloc_untracked` (all-non-heap tuples; in exact-RC mode also leaves such as strings / range / struct) do not enter the GC heap chain or collection, and are released only by `dtor` on RC zero. Correctness of this shortcut comes from an invariant: **untracked objects have no outgoing edges (or only edges to equally untracked leaves) and therefore cannot be in a reference cycle**. `LEAF` (`rc_alloc_leaf`) is the third kind: keeps `rc_index` membership but not the heap chain/young generation (objects like `dict[str, scalar]` whose edges are all leaves/scalars); when shape changes, `pa_rc_track` re-links it.

Collection uses the global `gc_phase` to route `pa_rc_dec`: trial/restore only adjust counts of objects in the set; sweep registers out-of-set edges into pending; neither triggers release inside GC. Generator frame slot release goes through `pa_gen_slot_release`, zeroing slots only outside trial/restore (trial/restore must not corrupt generator state).

The cost of conservative scanning is that "false positives only delay reclamation": an integer in the registration area or registers that happens to equal a heap address is kept as a root; reachable objects are never misjudged as garbage. The false-positive surface has shrunk from "the whole real stack" to "registered unknown slots + temp areas of frames that may hold pointers"; pure typed frames do not participate; words in temp areas that "cannot hold pointers" are no longer scanned (next section).

**Exit**: `pa_gc_shutdown` first calls `gc_incr_finish` to finish in-flight incremental collection (otherwise `gc_pend` and heap chain order UAF), then sweeps under "whole heap is garbage" handing over outgoing edges, decs `gc_pend`, frees the whole chain, and finally clears string/list/dict/float-box freelists and dict buffer pools (otherwise LeakSanitizer reports these pure caches as Direct leaks).

### GC diagnostics and temporary-area scan narrowing

**Diagnostic switch**: `PYADAMAS_GC_STATS=1` enables GC diagnostics. Entry `pa_gc_init` reads the env var once and caches it as a global int; allocation / RC hot paths do no extra reads; when off, GC still uses the original single-pass scan path. At completion of each collection, three lines go to stderr; a summary at exit. `total_ms` includes initiation and advance time, not application execution between slices; `incremental_ms` is the advance part and must not be added again. `max_ms` is the maximum of per-cycle accumulated work time, not the maximum single pause; it does not include CPU time of the independent background thread. The same entry reads `PYADAMAS_GC_INCR_MARK` / `PYADAMAS_GC_THREAD` / `PYADAMAS_GC_BGSTATS` / `PYADAMAS_GC_DISABLE`; `PYADAMAS_GC_TIMING=1` is read per `gc_collect` call and prints phase timings.

```
[gcstats] #3 minor 0.412ms set=1200 freed=1190 live_objs=2345 live_bytes=456789
[gcstats]   roots frames=4 slots=7 temp_words=12/40 reg_words=25 mask=on
[gcstats]   cons_kept 3 objs / 240 bytes (temp=2/160 slot=1/80 reg=0/0)
```

- `set` / `freed` / `live_objs` / `live_bytes`: this cycle's set size, objects swept, live objects on the chain after collection, and heap bytes;
- `roots`: registered frames, registered slots, temp area actually scanned words / total words, register scan words (`setjmp`-saved callee-saved registers, scanned as whole machine words), whether the bitmap is active (`on` / `none` / `off(conservative)`);
- `cons_kept`: objects **not reachable from any exact root and marked live only during the conservative scan**. In diagnostic mode, synchronous marking first scans exact roots (globals, temp stack, known heap slots) and drains the work stack, then scans temp areas / unknown slots / registers; objects newly marked in the second pass are those "kept only by conservative roots" -- attributed by the first root found, including genuine borrows, and must not be treated directly as garbage volume. Incremental-marking major does not do two-pass attribution (to avoid draining the mark stack early for diagnostics); its zero value does not mean there are no conservative roots.

**Temporary-area scan narrowing**: the `PyAdamasFrame` header is **6 words** (`prev`/`n`/`scan_base`/`scan_words`/`scan_mask`/`cfa`), and the slot address array starts at word 7. `scan_mask` is the temp-area bitmap: bit i = 1 means word i may hold a pointer; NULL means scan the whole area. Generated code computes the bitmap from vreg static types:

- Only words "proven able to hold pointers" get bit 1: `unknown` / untyped, plus `Optional[unknown]`, `BoundMethod`, and non-C-struct pointers (machine pointer representation but statically unclear who owns it); when a vreg slot is reused by multiple vregs, bits are OR'ed per word.
- When no such words exist, `scan_words = 0`: the frame's temp area is skipped entirely (pure int/float/bool frames, frames with only typed heap references).
- int / bool / float / None / Optional[scalar] machine representations cannot be heap pointers, so no bit; typed heap references (str/list/dict/class instances...) also get no bit -- they are either owned (held by the temp stack/slots/containers, reachable from exact roots) or borrowed while the holder itself is reachable from roots. This premise is the existing basis for "pure typed frames are not scanned at all"; narrowing just applies it to frames containing unknown.
- Fallback: when narrowing covers less than half, no bitmap is emitted and whole-area scanning is used (per-word testing costs more); if vreg slot numbers do not match the vreg table, fall back to whole-area scanning; generator/coroutine frames do not participate (slots are in the heap frame, not frame records); name slots are still registered by exact address, unaffected by the bitmap. `PYADAMAS_GC_CONSERVATIVE=1` ignores bitmaps and fully reverts to whole-area conservative scanning -- used for regression verification and online rollback.

Narrowing only removes "words in the temp area that cannot hold pointers", never registered slots or register scanning; the direction is always more scanning, not less: missing one truly pointer-containing word means premature free (UAF), far worse than keeping one extra piece of garbage.

Manual verification commands (use a separate Debug build directory; the official build/acceptance rules are defined by the repository gate in `AGENTS.md`, and `build/gc` is used here as an example):

```bash
cmake -S . -B build/gc -G Ninja -DCMAKE_BUILD_TYPE=Debug
cmake --build build/gc -j4
python3 tools/compile_suite.py --compiler build/gc/pyadamas --runtime build/gc/rt.o --jobs 4
bash tests/gc_conservative.sh build/gc build/gc/pyadamas
./build/gc/pyadamas build -o /tmp/stress stress.py
python3 -c 'import resource,subprocess
def lim(): resource.setrlimit(resource.RLIMIT_AS,(16<<20,16<<20))
p=subprocess.run(["/tmp/stress"],preexec_fn=lim)
print(p.returncode, resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)'
```

Note that the `PyAdamasFrame` header is **6 words** (`prev`/`n`/`scan_base`/`scan_words`/`scan_mask`/`cfa`): changing the frame record layout requires updating both `runtime/rt_internal.h` and `src/backend` (`rec_off` / `rec_words`), and rebuilding the runtime and generated code together.

## Adding a runtime function

1. On the lowering side, use `e_call_rt` (with return value) or `e_call_rt_void` in `src/lower/ir.py` to emit `call.rt <symbol>(...)`; scalars and pointers are passed as machine words, floats as `double`.
2. The backend's generic `call.rt` path in `src/backend/emit.py` fills arguments per target ABI and writes back results. For special registers or inline fast paths, add a branch in the corresponding dispatch in `emit.py` / `asm.py`; if the new symbol returns a borrowed value, also check the borrow classification in `src/lower/borrow.py`.
3. Implement in `runtime/rt_*.c` (consult `runtime/rt_internal.h` first to pick the file): the function name matches the IR name, parameters use `int64_t` / `double` (pointers as `int64_t`). Recoverable errors raise exceptions (`pa_raise_c`); internal invariants/OOM call `panic_c`.
4. Update the function table in this document with a row (optional; the authoritative implementation is `runtime/rt_*.c`).

When a function has more than 3 parameters or takes floats, first confirm the target's argument registers and positions (see `TargetABI` in `src/backend/abi.py`), then copy an adjacent call site.

## Future

- **Exception semantics completion (not mechanism, semantics)**: the unwinding mechanism (table-driven + setjmp fallback) is settled; what is missing is CPython semantics: implicit `__context__`, the `e.__traceback__` attribute, and `args` keeping original values instead of stringifying. To add them, the exception object must first be upgraded from a "malloc'ed flat `{type,message,cause,trace,...}`" to a normal semantic object (or at least args changed to a general RC-list value); the traceback chain (`phys`/`phys_extra` + kind `OBJ_TB`) already exists, see the known gaps in "Exceptions".
- **More precise roots**: frame records already narrow unknown-slot scanning to registered addresses, and temp areas are narrowed by static-type bitmaps (see "GC diagnostics and temporary-area scan narrowing"). The remaining space is liveness: bitmaps work per "word", not per "moment", so inactive unknown words are still scanned; this needs stack maps / liveness analysis. Incremental **marking** (phase 1) is opt-in and landed, and the background marking thread (phase 2) also works but is off by default (wall clock +24%); true concurrency still requires bringing all marking-phase frees into the gray-object protocol and improving unknown-domain type precision -- conclusions and ordering are in [gc.md](gc.md).
- **unknown local slots**: container elements, fields, and globals already use the RC index for precise release (`pa_rc_dec_unknown`), and expression temporaries are held and released by `pa_rc_temp_unknown`; only unknown-typed local slots remain borrowed references (not counted in rc) relying on conservative stack scanning. A complete fix requires runtime value tags, or removing unknown from the language.
