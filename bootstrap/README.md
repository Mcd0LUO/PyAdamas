# Offline Bootstrap and Seed Updates

Formal builds require only PyAdamas and a C toolchain. This document covers
building from the locked seed, seed download and caching, partitioned
self-build, platform-specific flows, and the acceptance gates. For the compiler
pipeline see [architecture.md](../docs/design/architecture.md); for the platform
matrix see [targets.md](../docs/reference/targets.md); for commands and options
see [cli.md](../docs/guide/cli.md).

## Self-hosted runtime (Linux x86-64)

On Linux x86-64 the default runtime object `build/native/rt.o` is built from
the self-hosted bridges and kernels in `runtime/selfhost/` plus the 13
explicitly retained low-level C units (`core_gc_stats`, `rc`, `gc`, `eh`,
`subprocess`, `subprocess_posix`, `subprocess_win`, `personality`, `cffi`,
`vthread`, `vthread_switch`, `net`, `net_win`) by
`bootstrap/runtime_selfhost_build.py`, using the locked native seed as the
compiler. All 65 other `runtime/rt_*.c` units (21 formerly dropped units plus
44 units whose remaining helpers/fallbacks were folded into
`bootstrap/runtime_selfhost_*.c`) have been deleted from `runtime/` and removed
from `PYADAMAS_RT_PARTS` (`rt_win32_init.c` and `rt_win_abi.c` remain for
Win64 ABI reference). As a result, `rt_reference.o` differential verification,
Win64 full C runtime builds, `rt_asan.o`, `rt_allocdbg.o`, and
`tools/tsan_build.sh` are unavailable until restored or ported. The
verification pilot requires Python 3.14+, GNU binutils, a C compiler and an
existing native build; run from the repository root:

```sh
python3.14 -B bootstrap/test_runtime_selfhost.py
python3.14 -B bootstrap/runtime_selfhost.py
PYADAMAS_RT_O="$PWD/build/runtime-selfhost/rt.o" PYADAMAS_NO_PROGCACHE=1 build/native/pyadamas build -O2 -o build/runtime-selfhost/demo tests/run/int_bit_count.py
build/runtime-selfhost/demo
```

R0 uses the current C runtime as the reference. The [integer kernels](../runtime/selfhost/int_bits.py)
implement bit length and population count of the magnitude, wrapping absolute
value, integer power, GCD and LCM. The native integer-power helper returns zero
for negative exponents. Integer results use signed 64-bit wraparound.

The [scalar math kernels](../runtime/selfhost/scalar_math.py) add degrees,
radians, three binary64 predicates, factorial and integer square root. The
[C boundary](runtime_selfhost_math.c) rejects negative factorial and square-root
inputs with the original ValueError messages. Only nonnegative arguments cross
into the two private kernels. The pilot checks that these calls survive linking
and that callers resume after catching the exceptions. No ownership transfers
or module initialization are needed.

The [byte hash kernel](../runtime/selfhost/byte_hash.py) accepts a borrowed
`ptr[u8]` and byte count. The [hash adapter](runtime_selfhost_hash.c) calls
it only for string cache misses at `pa_hash_value`. Other key kinds still
use `dict_hash_value`; inlined dictionary lookups are unchanged. The adapter
honors cached values and never writes to immortal strings. The compiler-generated
null guard, its literal pool and the GC scan mask are retained. The ABI probe
places read-only binary data against both guard pages, checks empty inputs,
verifies stack restoration and tests cache hits with inaccessible payloads.

The ABI checks cover the logical call catalog, native math import table, and
typed C declarations and definitions. Power is a backend call, not a logical
catalog entry. R1 compiles the kernels at `-O2` and isolates the named ELF
functions. Stack protection, GCD/LCM division guards and the byte kernels’
pointer guard are scoped to the kernels that need them. Other services and object
layouts remain C. This is not a standalone runtime or a fixed-point proof.

The [pilot](runtime_selfhost.py) builds the candidate from the per-unit runtime
objects instead of a weakened copy of the combined reference. Public definitions
of closed modules are retired from the candidate: self-contained units whose
bridges own every global symbol (`core`, `exc`, `any_types` and the other
bridge-only units) are omitted, and in the remaining closed units old public
functions are renamed to private `original_<public>` fallbacks and localized.
The self-hosted bridges are therefore the only public implementations; old C
code remains only as private fallback/helper code until those paths are ported.
The reference `rt_reference.o` stays the full C runtime for differential
comparison. It checks public exports and unresolved imports, then compares both
runtimes with CPython on deterministic inputs, including raw binary64 bit
patterns, signed zeros, subnormals, infinities, NaNs, the 65!/66! wrap boundary
and near-square integers. The C probe compares angle results bit-for-bit. It
and the compiled `-O0` / `-O2` callers check public calls and candidate marker
addresses. Use the result only after a successful run:
`build/runtime-selfhost/verified.json` records input/output hashes and test
coverage. A failed run can leave an older object without a valid report. Re-run
after changing any input. The default build already links the self-hosted
candidate; the pilot's `PYADAMAS_RT_O` override selects the freshly verified
candidate for manual experiments. Reserve cold fixed-point checks for release.

### R2 text and byte kernels

The [text kernels](../runtime/selfhost/text.py) borrow read-only input byte
ranges. The [adapter](runtime_selfhost_text.c) keeps all object allocation,
reference ownership and bounds normalization in C. Its private
fallback aliases require separate ELF function sections in the reference object.
Missing or ambiguous sections fail the build rather than calling a wrapper recursively.

- Equality and ordering compare unsigned bytes. Single prefixes and suffixes
  use the same byte comparisons for strings and bytes. Find, reverse find and
  non-overlapping count share a bounded search path. Patterns through 32 bytes
  use the small matcher. From 33 through 65,536 bytes, KMP uses an isolated
  integer prefix table (at most 512 KiB). Larger patterns use the original C
  methods. C normalizes character windows; the kernel converts byte hits back
  to code-point offsets. Reverse search permits overlaps, count does not.
- `str.replace` and `bytes.replace` count non-overlapping matches, then fill a
  fresh buffer sized by checked arithmetic. Empty needles match code-point gaps
  in strings and every byte gap in bytes. Zero means no replacements, negative
  limits are unlimited. Long replacements use KMP and bounded pair copies up to
  the same 65,536-byte pattern limit.
  The [replace/search fixture](runtime_selfhost_replace.py) compares byte content,
  public lengths and bounded search results with CPython at both optimization levels.
- Ordinary `split` uses the match kernels for explicit separators and a run
  scanner for whitespace. C creates the list, retains its temporary GC root
  through statement cleanup and transfers each new field into the list.
  `join` on ordinary heap lists checks the total size in C and uses the
  concatenation kernel to fill each separator/item pair. Singleton sharing,
  packed string vectors, dynamic representations, the flat character fast path
  and dedicated owned-list methods retain native behavior.
  The [sequence fixture](runtime_selfhost_sequences.py)
  checks round trips, empty fields, split limits, binary data and threshold cases.
- ASCII classification handles digit, letter, space, upper, lower, alphanumeric
  and ASCII checks. Non-ASCII character classes can fall back to C.
- Both method dispatchers use shared kernels for ASCII upper/lower, capitalize,
  swapcase, ASCII-only title, and directional strip. Non-ASCII title and
  non-ASCII string strip sets retain the native behavior. Byte sets can contain
  NUL or high bytes. A negative set length selects default ASCII whitespace;
  an explicit empty set strips nothing. Unchanged results retain the original
  object. The report lists private kernels separately from public entry points.
- `ord` decodes one scalar. `str_cp_encode` returns bytes through the existing C
  output buffer. The probe compares the encoded stream for every Unicode scalar
  against CPython and decodes it back. This is not a replacement for the codecs.
- `str` and `bytes` concatenate using a shared writer, except for the opt-in
  eight-byte fused hash path. Binary slices and lowercase `bytes.hex()` write
  directly into fresh payloads. UTF-8 slices use a byte offset and a code-point
  stride. For multibyte input the kernel first measures with capacity `-1`,
  then fills exactly that many bytes. Full/suffix slices and single-character
  strings keep the original ownership, view and interning paths.

The private `w` argument is a write-only `ptr[u8]` followed by its capacity.
The adapter never passes a borrowed object as output. It transfers the new
allocation to the temporary stack during construction and takes it back only
after checking the byte count, trailing NUL and public length. A failed fill
must not be published. The [writer probe](runtime_selfhost_write_probe.c)
exposes private symbols in a disposable copy only. It uses read-only input,
guard pages at both ends and short capacities to test the output contract.
The [slice fixture](runtime_selfhost_slices.py) checks public lengths and UTF-8
bytes against CPython with both runtimes and both caller optimization levels.

The `--text` probe checks two guarded buffers against CPython for binary inputs,
empty needles, negative bounds and both sides of the search cutoff. The normal
pilot runs this automatically. No default build or packaging target is changed.

### R3 list and range kernels

The [container kernels](../runtime/selfhost/containers.py) borrow read-only
`ptr[int]` list words. The [adapter](runtime_selfhost_containers.c) passes only
validated lists and scalar range fields. Integer and IEEE binary64 membership,
integer index/count and scalar list reversal use the new scans. Generic element
kinds, string sets, packed representations, allocation, ownership and exception
paths stay in C. Ranges share arithmetic for containment, inclusive sums with
wrapping words, `any` and `all`. The [container fixture](runtime_selfhost_containers.py)
compares public results with CPython at both optimization levels.

The private `q` argument is a borrowed read-only `ptr[int]` word span. The private
`o` argument is a write-only `ptr[int]` followed by its capacity; the adapter
writes only fresh list buffers and publishes their length after checking the
kernel count. Containers below eight elements and ranges shorter than eight
keep the tight C loops, so call setup does not dominate small inputs.

### R4 list and range reductions

The [reduction kernels](../runtime/selfhost/reductions.py) cover integer list
sums, IEEE binary64 list sums with Neumaier compensation, integer min/max,
in-place list reversal and float range sums. The
[adapter](runtime_selfhost_reductions.c) validates storage and keeps ownership,
allocation and exception paths in C. Lists below eight elements and ranges
shorter than eight keep the tight C loops. The native AVX2 paths for integer
sum, min and max stay in C; when AVX2 is unavailable or disabled, their scalar
fallbacks enter the kernels. The [reduction fixture](runtime_selfhost_reductions.py)
compares public results with CPython at both optimization levels and with AVX2
enabled and disabled.

The private `g` argument is a borrowed read-only `ptr[float]` span. The private
`m` argument is a borrowed read-write `ptr[int]` span; the checker permits only
indexed word loads and stores, so the kernel cannot escape or slice it. The
integer min/max runtime calls are emitted only at `-O2`, so generated-code
direct-call checks require them at `-O2` while the C probe requires them for
both runtimes.

### R5 formatting and rounding

The [formatting kernels](../runtime/selfhost/formatting.py) implement unsigned
decimal digits, lowercase base conversion and half-even integer rounding with
`u64` arithmetic. The [adapter](runtime_selfhost_formatting.c) keeps string
allocation, interning, small-int caching, nanbox untagging and base prefix
writing in C. Decimal kernels measure with capacity `-1` before filling a fresh
string payload; the [formatting fixture](runtime_selfhost_formatting.py)
compares decimal text, base conversions, `round` and fused decimal
concatenation with CPython at both optimization levels.

`pa_i64_to_buf` and `pa_u64_to_buf` are internal buffer helpers reached through
C callers such as `print` and the small-int cache, so the generated-code
direct-call check skips them while the C probe calls them directly. O2 decimal
concatenation fusion emits `pa_str_concat_i64` only at `-O2`, matching the
same tier rule as integer min/max. The writer probe checks output guard pages,
short capacities and exact byte counts for both formatting kernels.

### P2 service kernels

The P2 packages extend the pilot across service modules while keeping C
ownership, allocation, error messages and platform calls:

- `stdlib_bytes`: repeat, base64, hex decoding and integer/byte conversion.
- `path_str`: pure POSIX path scans for `os.path` and `Path` getters; Windows
  and filesystem operations keep their original C paths.
- `fmt_repr`: string repr escaping, format-spec parsing and integer/bool
  padding writers.
- `datetime`: calendar validation, date/timedelta arithmetic and comparisons.
- `random`: MT19937 seeding/transition, getrandbits, randbelow, uniform,
  shuffle, `randbytes`, auto time seeding, global `random.*` helpers and libm
  distributions; all 33 `pa_random_*` entry points share one `g_rng` backed by
  the self-hosted MT19937 kernels.
- `buffer_complex`: scalar buffer accessors for `elem_kind` 0/1/2 (int64,
  float64, int32, float32) and scalar complex arithmetic.
- `json_escape`: JSON string escaping kernel wired into `pa_json_dumps`,
  `pa_json_dump`, `pa_json_dumps_any`, `pa_json_dumps_any_flags` and
  `pa_json_dump_any` (plus the localized `pilot_json_escape_str` helper).
- `math_isclose`: scalar `math.isclose` predicate and tolerance validation.

The checker maps `x` to read-write `ptr[u32]` and `r` to read-write
`ptr[float]`, in addition to the existing read-only `g` float pointer. Kernels that mask `u32`
or `u64` values before shifts keep the C word semantics. Each package ships a
standalone verification script `bootstrap/test_runtime_selfhost_<pkg>.py`;
`bootstrap/runtime_selfhost.py` links all packages into the same candidate,
runs every package oracle against CPython at `-O0` and `-O2` for both runtimes,
and checks exports, imports, symbol binding and bridge-to-kernel calls. Bridge
`original_*` fallbacks are allowed to be unused, and random/math_isclose public
signatures are registered through the package `UNCATALOGED` tables because they
are native dispatch entries outside the logical call catalog.

### P1 core-data packages

The P1 packages extend the pilot into the core data path:

- `list_slice`: list copy, repeat, slice, extend, insert, delete and in-place
  repeat; ownership, kind-2 bitmaps and float conversions remain in C.
- `str_extra`: remaining string methods (`zfill`, justification, affix removal,
  tuple affix tests, `expandtabs`, `splitlines`, `rsplit`). Its wrapper is
  chained from the existing `pa_str_method` bridge through the private
  `pilot_str_method_extra` helper so both method batches share one public
  dispatch entry.
- `str_parse`: `int()` and Clinger fast-path `float()` parsing; invalid syntax
  and non-Clinger paths fall back to the original C functions for exact error
  messages and `strtod` behavior.
- `sort_scalar`: scalar `int64`/`uint64` sorting and `minmax` scans for
  `list.sort`, `sort_by` and `minmax_by_keys`.
- `list_compare_extra`: word-array equality and membership scans for
  `pa_list_eq` and `pa_list_contains`.
- `dict_int`: `mix64` hashing and open-addressed integer dictionary lookup.
- `dict_set_extra`: string dictionary probing and byte comparison, IEEE-754
  `float` hashing, order-slot walks and set equality/subset checks.
- `class_dyn`: migrated to the `class_dyn_mod.py` self-hosted module
  (qualname tail, class name/repr, instance type/default str, named-class
  checks and `super` lookup); cached slot/fn and guard fast paths live in
  `dyn_finish` and `class_guard_nested`.
- `bigint_core`: arbitrary-precision magnitude compare, add, sub, schoolbook
  multiply and normalization (using read-only `ptr[u32]` mode `z` alongside
  read-write `ptr[u32]` mode `x`).
- `bigint_ops`: BigInt bit length, single-limb division, Knuth D multi-limb
  division (via `pilot_big_divmod_multi` from `bigint_extra`), infinite two's
  complement bitwise ops, shifts and power-of-two base digit formatting.
- `bigint_extra`: pure 64-bit Knuth Algorithm D multi-limb division helpers
  (used by `pa_big_truediv`), float conversion/comparison bit extraction and
  BigInt text parsing/accumulation; invalid syntax falls back to the original C
  implementation for exact error messages.

### P3 algorithmic packages and C boundary

- `deque`: ring-buffer copy/grow, rotation, reversal and insert/remove shifting;
  allocation, GC insertion barriers, RC ownership and `list_value_eq` stay in C.
- `str_codec`: ASCII fast-scan, encoding name normalization (packed in `u64`),
  Latin-1 expansion and UTF-8/ASCII decoding for `pa_bytes_decode`,
  `pa_bytes_decode_ex` and `pa_str_encode_ex`; exact `UnicodeDecodeError`,
  `UnicodeEncodeError` and `LookupError` formatting fall back to original C.
- `json_parser`: whitespace skipping, strict JSON number lexing, `\uXXXX` hex
  decoding and two-pass JSON string validation/unescaping for `pa_json_loads`,
  `pa_json_parse` and `pa_json_load`; diagnostic formatting and `strtod` stay in C.
- `itertools_core`: iterative odometer, combination (with/without replacement),
  lexicographic Narayana `r`-permutation index progression and `int`/`float`
  prefix-sum kernels for `pa_itertools_*`.
- `re_match_escape`: `pa_re_escape` byte escaping writer and `rt_re_match.c`
  capture-bounds, codepoint offset and group-name equality kernels.
- `any_nanbox`: pure NaN-boxing bit-manipulation kernels for
  `pa_nanbox_encode_{none,bool}`, `pa_nanbox_int_lenient`,
  `pa_nanbox_untag_value`, `pa_nanbox_tagged_ptr`, `pa_nanbox_untag_ptr_raw`
  and `pa_any_encode_heap`.
- `str_list_misc`: forward/reverse byte search for `pa_find_bytes` and
  `pa_str_partition`, plus length-mismatch scanning for `pa_zip_star_strict`.
- `bigint_finish`: remaining `rt_big.c` exports (`from_i64`, `from_u64`,
  `to_i64`, `cmp_i64`, `eq`, `truth`, `from_f64`, `not`, `pow`, `pow_mod`,
  `round`), bringing `rt_big.c` to 32/32 bound exports.
- `slice_range`: range accessors, sequence-semantic `pa_range_eq`, min/max and
  materialization, bytes pack/unpack/zero-fill, `pa_slice_bound_opt` and
  `pa_str_contains`.
- `math_extra`: Shewchuk exact `fsum`, `comb`/`perm`, `prod`/`sumprod`, `dist`,
  `floor_div` adjustment, `float_mod`, `fabs`, `copysign`, `is_integer`, `ulp`,
  `pa_bytes_at` and `pa_int_from_f64_check`.
- `str_repr_bytes`: two-pass CPython-exact `b'...'` quoting and escaping writer
  for `pa_repr_bytes`.
- `str_numconv_extra`: decimal rounding writer for `pa_round_f64`, fractional
  hex padding for `pa_float_hex`, `pa_str_from_bool` and `pa_str_from_none`.
- `deque_finish`: remaining `rt_deque.c` ring-buffer exports (21/21 bound).
- `slice_finish`: slice markers/fields, `pa_list_slice_assign`,
  `pa_list_slice_del`, `pa_str_to_list`, `pa_str_wrap_list`, `pa_range_new` and
  `pa_range_repr` (`rt_slice.c` 31/31 bound).
- `str_numconv_finish`: trailing-whitespace trim for `pa_float_fromhex` and
  shortest-round-trip decimal assembly for `pa_str_from_f64` (`rt_str_numconv.c`
  16/16 bound).
- `dict_set_ops`: set algebra and key conversion/checking wrappers closing
  `rt_dict_set.c` (9/9 bound).
- `datetime_finish`: calendar/strftime/sentinel-strip and timedelta division
  wrappers (`rt_datetime.c` 24/25 bound; `pa_datetime_now` keeps host clock).
- `stdlib_finish`: remaining `itertools`/`collections.Counter` wrappers closing
  `rt_stdlib.c` (17/17 bound).
- `any_types`: dynamic tag/type-code classification, ref-retention predicates
  and Optional/singleton helpers closing `rt_any_types.c` (20/20 bound).
- `list_iter_core`: `zip`/`enumerate`/`pa_any_as_list` sizing and element-kind
  kernels (`rt_list_iter.c` 9/11 bound; selftest helpers stay in C).
- `list_text_sb`: string-builder capacity/copy/delta kernels for
  `pa_sb_append{,2}` and `pa_sb_finish{,2}`.
- `format_extra`: float/bigint grouping, `%`-format digit writer, truthiness
  dispatch and remaining wrappers closing `rt_format.c` (11/11 bound).
- `path_pure`: POSIX `PurePosixPath` normalization, parent/suffix/name/relative
  scans and comparison wrappers (`rt_path.c` 15/29 bound; filesystem syscalls
  stay in C).
- `math_ratio`: IEEE-754 power-of-two ratio reduction, `ldexp` clamping,
  float-to-int domain checks and `floor`/`ceil`/`trunc`/`frexp`/`modf`/`fma`/
  `remainder`/`nextafter` wrappers.
- `str_repr_finish`: kind dispatch and single-tuple comma rules closing
  `rt_str_repr.c` (8/8 bound).
- `sha256`: pure SHA-256 block compression and lowercase hex formatting closing
  `rt_hash.c` (2/2 bound).
- `complex_finish`: remaining complex wrappers and formatting mode kernel
  closing `rt_complex.c` (13/13 bound).
- `buffer_finish`: element-size kernel and lifecycle wrappers closing
  `rt_buffer.c` (9/9 bound).
- `templ_core`: PEP 750 `Template`/`Interpolation` wrappers and decimal repr
  writer closing `rt_templ.c` (10/10 bound).
- `list_compare_finish`: pointer-equality fast scan closing
  `rt_list_compare.c` (7/7 bound).
- `sort_finish`: non-mutating sorted wrapper length gate closing `rt_sort.c`
  (5/5 bound).
- `class_guard_nested`: migrated to the `class_guard_nested_mod.py` self-hosted
  module (`pa_dyn_check`, `pa_dyn_check_dict`, `pa_dyn_check_nested` with the
  descriptor parser in-module).
- `any_num_cmp`: migrated to the `any_num_cmp_mod.py` self-hosted module
  (mixed int/float comparison, dynamic arithmetic/bit-op classification,
  NaN-box tag classification, decode/boxing helpers); the four 16-byte
  `PaAnyPair` `*_t` returns keep thin wrappers in `any_finish`.
- `dict_core`: core dictionary/set operations closing `rt_dict.c` (41/41 bound).
- `list_core`: list index/grow/plan/bitmap/fill kernels (`rt_list.c` 17/24
  bound; allocation, pools and ITUPLE suffix stay in C).
- `str_methods_finish`: single-pass capwords, UTF-8 codepoint scan/decode and
  packed/span split wrappers closing `rt_str_methods.c` (6/6 bound) and
  `pa_len_bytes` closing `rt_str_bytes.c` (7/7 bound).
- `str_codec_finish`: encode share check and codec argument type-name
  classification closing `rt_str_codec.c` (5/5 bound).
- `os_path_finish`: join separator writer, relative-path component writer and
  tilde expansion closing `rt_os_path.c` (12/12 bound); `abspath`/`realpath`
  keep `getcwd` and libc path resolution.
- `closure_finish`: capture-count validation and payload allocation closing
  `rt_closure.c` (1/1 bound).
- `del_finish`: non-reentrant `__del__` hook dispatch closing `rt_del.c`
  (1/1 bound).
- `str_core_finish`: codepoint validation for `chr`, identity intern and the
  per-mutator text-arena pool helpers closing `rt_str.c` (11/11 bound).
- `list_text_finish`: packed string-vector arena wrappers (`set`, `append`,
  `get`, `snapshot`, `push_span`) closing `rt_list_text.c` (9/9 bound).
- `time_finish`: timespec conversion, timestamp range validation, civil-date/
  month-length/weekday kernels and libc clock/calendar wrappers closing
  `rt_time.c` (17/17 bound).
- `class_container_finish`: dynamic iteration, indexing, length, membership,
  set/delete-index and dict-item dispatch closing `rt_class_container.c`
  (8/8 bound).
- `json_finish`: dynamic JSON helper opcode dispatch with truthiness, type
  name, length and access decision kernels closing `rt_json.c` (1/1 bound).
- `math_finish`: result overflow/domain bit classification, libm domain
  predicates and the remaining trig/exp/log/power/hyperbolic/erf/gamma
  wrappers, binding the last 33 `pa_math_*` exports in `rt_math.c` (the
  `pa_sys_*`, `pa_panic*` and `pa_print_*` helpers in that unit stay in C).
- `re_finish`: regex compiler, cache, backtracking VM and cursor/sub/findall/
  split/expand wrappers closing `rt_re.c` (20/20 remaining exports, all
  `pa_re_*` now bound); word/fold/UTF-8 step/class bitmap primitives run as
  kernels.
- `class_finish`: object/struct allocation, instance checks, dunder dispatch,
  class registry, exception/complex/str predicates and dynamic attribute
  wrappers closing `rt_class.c` (27/27 remaining exports, all `pa_class_*`/
  instance helpers bound); `class_dyn_mod.py` reads the shared cid-name registry.
- `core_str_finish`: immortal single-byte/True/False/None tables, BMP/astral
  codepoint caches, small-int decimal cache and cstr wrappers closing
  `rt_core_str.c` (9/9 bound).
- `dyn_finish`: dynamic dispatch, inline call-site caches, attribute chain,
  property/field/method/kwargs and native-path wrappers closing `rt_dyn.c`
  (18/18 remaining exports; cached slot/fn fast paths moved here from retired
  `class_dyn.c`).
- `lang_finish`: exception-class singletons/subclass checks, qualname method
  registry, zero-arg dynamic dispatch and file-like instance wrappers migrated
  to `lang_finish_mod.py` (29/31 exports); `pa_exc_info`/`pa_tb_frames` stay
  in the thin C bridge because they wrap TLS `current_exc` and malloc-owned
  traceback RC objects.
- `any_finish`: float-box direct-mapped cache with lazy GC roots, statistics
  init/dump and nanbox mode switches closing the remaining 6 exports of
  `rt_any.c`, plus the 16-byte `PaAnyPair` return wrappers for
  `any_num_cmp_mod.py` (all `pa_any_*`/nanbox helpers bound).
- `core_print_finish`: recursive print mutex, value-kind dispatch kernel and
  `pa_print_cpy_value` wrapper closing `rt_core_print.c` (4/4 bound).
- `list_finish`: list/tuple allocation, append kind/bitmap tracking, bitmap
  drop and ITUPLE suffix recycling wrappers closing the remaining 7 exports of
  `rt_list.c` (24/24 bound; buffer pooling stays in C).
- `functools_finish`: reduce start-index/empty-error kernels and closure
  trampolines closing `rt_functools.c` (4/4 bound).
- `fd_finish`: fd range validation kernel and `pa_asyncio_wait_fd` wrapper
  closing `rt_fd.c` (1/1 bound; poll loop stays in C).
- `async_await_finish`: gather result-kind normalization kernel and
  `pa_asyncio_gather` wrapper closing `rt_async_await.c` (1/1 bound; awaitable
  helpers stay in C).
- `async_timer_finish`: delay/overflow and timeout-state kernels with
  sleep/wait_for/Timeout wrappers closing `rt_async_timer.c` (6/6 bound; timer
  queue stays in C).
- `agen_finish`: async-generator awaitable validation/default-flag kernels and
  anext/asend/aclose/athrow wrappers closing `rt_agen.c` (5/5 bound; driver
  stays in C).
- `async_finish`: event-loop timeout/state kernels with run/rethrow wrappers
  closing `rt_async.c` (2/2 bound; scheduling helpers stay in C).
- `task_finish`: task, future, lock, event, queue, semaphore and taskgroup
  wrappers closing `rt_task.c` (43/43 bound); result-kind, cancel-defer,
  queue-full/empty and semaphore-permit decisions run as kernels.
- `gen_finish`: generator/coroutine frame, builtin iterator and PEP 479
  wrappers closing `rt_gen.c` (20/20 bound); frame magic, await magic, dynamic
  scalar boxing and default-flag decisions run as kernels.
- `path_finish`: filesystem Path wrappers closing the remaining 14 exports of
  `rt_path.c` (29/29 bound); glob segment matching and dot-name checks run as
  kernels.
- `os_finish`: filesystem/fd `os` wrappers closing `rt_os.c` (28/28 bound);
  stat mode classification decisions run as kernels.
- `os_system_finish`: process, environment and system wrappers closing
  `rt_os_system.c` (18/18 bound); CPU-count, urandom and env-name validation
  decisions run as kernels.
- `file_finish`: file object wrappers closing `rt_file.c` (25/25 bound); mode
  parsing, access flags, newline normalization and byte equality run as
  kernels.
- `tempstack_finish`: temporary-stack wrappers closing `rt_tempstack.c` (6/6
  bound); cleanup mark validation and take-scan decisions run as kernels.
- `weakref_finish`: weakref side-table wrappers closing `rt_core_weakref.c`
  (6/6 bound); match and shared-reuse decisions run as kernels.
- `diag_finish`: RC/exception diagnostic wrappers closing `rt_diag.c` (9/9
  bound); allocation filter decisions run as kernels.
- `debug_finish`: traceback registry, capture and print wrappers closing
  `rt_debug.c` (9/9 bound); commit keep/trim policy runs as a kernel.
- `core_unknown_finish`: unknown-value RC and heap probe wrappers closing
  `rt_core_unknown.c` (5/5 bound); address range/alignment decisions run as a
  kernel.
- `sys_finish`: print, panic and sys wrappers closing the remaining 24 exports
  of `rt_math.c`; bytes quoting/escape classes, float-info slots and
  recursion-limit validation run as kernels.
- `datetime_now_finish`: nanosecond-to-microsecond kernel and host-clock
  wrapper closing `rt_datetime.c` (25/25 bound).
- `exc_finish`: exception values, handler stack, raise/unwind and traceback
  attachment wrappers closing `rt_exc.c` (60/60 bound); exception-name
  comparison runs as a kernel. The bridge takes over `rt_exc.c` non-pa
  helpers so all units share one handler/exception-value state.
- `core_finish`: allocator, GC deferral, heap routing, RC index, string
  slab/pool, module import and remaining wrappers closing `rt_core.c` (20/20
  bound); suffix-view size checking runs as a kernel. The bridge takes over
  `rt_core.c` non-pa allocator/GC symbols so all units share one pool and
  index state.

Low-level runtime modules that depend on atomics, TLS, `setjmp`/`longjmp`,
stack/register scanning, OS syscalls or platform ABI (`rt_rc.c`, `rt_gc.c`,
`rt_eh.c`, `rt_vthread.c`, `rt_net.c`, `rt_subprocess_*.c`, `rt_cffi.c` and
Win64 shims) stay in C outside the leaf-kernel pilot.

## Building

### Linux x86-64

Run from the repository root:

```sh
bash bootstrap/bootstrap.sh
./build/native/pyadamas --version
cmake --build build/native
```

Daily development and local acceptance build only the current platform by
default. CI accepts each platform on its native runner for pull requests, pushes
to master, and manual `native-compiler` runs. To cross-compile on Linux, install
MinGW-w64 and explicitly run
`cmake --build build/native --target pyadamas_rt_win64`.

### Linux AArch64 (scalar subset)

Cross-compiling the Linux AArch64 **scalar subset** on Linux x86-64 requires
`aarch64-linux-gnu-gcc`, a target static libc, and `qemu-aarch64`; reconfigure
CMake after installing the toolchain:

```sh
cmake -S . -B build/native -G Ninja
cmake --build build/native --target compiler pyadamas_rt_arm64
python3 tools/check_arm64_target.py build/native/pyadamas
build/native/pyadamas run --target=arm64 -O2 example.py
```

`arm64`, `aarch64`, and `aarch64-linux` refer to the same target. Use
`PYADAMAS_ARM64_CC`, `PYADAMAS_ARM64_AS`, and `PYADAMAS_ARM64_RT` to specify the
cross compiler, assembler, and target runtime library; CMake accepts
`-DPYADAMAS_ARM64_CC=/path/to/compiler`. `asm` and `build -c` do not need the
runtime library. `run` executes via QEMU user mode, not a virtual machine.

The subset supports integers, booleans, double-precision floats, static string
output, control flow, direct scalar calls, recursion, and eliminable local tuple
projections. It uses AAPCS64, 16-byte stack alignment, and static ELF linking.
This is not yet an ARM64 native self-host: there is no general heap runtime,
classes, exceptions, coroutines, or extension module support; unsupported IR
raises an error and does not fall back to the host emitter.

### Windows x86-64

Run from the repository root (requires CMake 3.28+, Ninja, MinGW-w64 GCC, and
Python 3.10+):

```powershell
cmake -S . -B build/win -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build/win -j 8
.\build\win\pyadamas.exe --version
python bootstrap/verify_win64.py build/win --cc (Get-Command gcc.exe).Source
python tools/win_smoke.py build/win/pyadamas.exe
```

Windows fixed-point verification uses the current compiler as stage1, generates
stage2 and stage3 generation by generation in a new directory, requires 22 units
with zero cache hits per generation, and checks that object and PE digests match
exactly across two generations. The report is written to
`build/win/bootstrap/win64-fixedpoint.json`. After a Linux cross build, `--wine`
can be used explicitly and the report is marked `wine`.

### Linux to Win64 cross-acceptance

Install MinGW-w64 and Wine; if GCC uses emulated TLS, also install a Clang with a
Windows GNU target:

```sh
cmake -G Ninja -S . -B build/win-cross -DPYADAMAS_TARGET=win64
cmake --build build/win-cross --target compiler
python3 bootstrap/verify_win64.py build/win-cross --wine
python3 tools/win64_corpus.py --compiler build/native/pyadamas \
    --runtime build/win-cross/rt_win64_full.a --work build/win-cross/cases \
    --json build/win-cross/corpus.json
```

Corpus acceptance cross-compiles PE files with the Linux compiler and executes
them under Wine; it is not equivalent to native Windows CI. By default it runs
the full corpus item by item, including POSIX-only cases, without skipping
differences, and exits non-zero on mismatches. `--case` can be repeated. Cross
libraries (zlib, curl, OpenBLAS) can be supplemented with headers and library
paths through a MinGW wrapper specified by `--cc`; corresponding DLLs, Windows
Python, and the C compiler are provided via `WINEPATH`. The first-generation
compiler uses the non-TLS libraries required by the locked seed; later programs
and self-host generations use the PE TLS runtime.

## Seeds and caching

- The [current lock](seed.lock) corresponds to the Linux seed
  `pyadamas-linux-x86_64.xz` and the Windows seed
  `pyadamas-win64-x86_64.xz`, storing the latest accepted self-host artifacts.
  Canonical IR, assembly, and rejection-diagnostic comparisons also use this
  seed. Seed archives are no longer stored in the repository; they are
  downloaded on demand according to `seed_url` / `win64_seed_url` in the lock
  file: the Linux seed is published in
  [bootstrap-seeds-20261230](https://github.com/Mcd0LUO/PyAdamas/releases/tag/bootstrap-seeds-20261230)
  and the Win64 seed remains in
  [bootstrap-seeds-20261226](https://github.com/Mcd0LUO/PyAdamas/releases/tag/bootstrap-seeds-20261226),
  downloaded into the local cache (Linux `~/.cache/pyadamas/seeds`, Windows
  `%LOCALAPPDATA%\PyAdamas\seeds`).
- `build.py` extracts into a private temporary directory and verifies chunk by
  chunk before setting executable permissions. Both downloaded archives and
  extracted artifacts are verified with SHA-256; failure aborts. Use
  `PYADAMAS_SEED_CACHE` to specify the cache directory, `PYADAMAS_SEED_MIRROR` to
  specify the mirror base URL, and `PYADAMAS_OFFLINE=1` to forbid network access
  (diagnostics give local paths and cache state when a seed is missing);
  `-DPYADAMAS_SEED=/absolute/path` specifying a bare binary or `.xz` takes
  precedence over cache/download and must match the selected lock (unless
  `-DPYADAMAS_ALLOW_UNPINNED_SEED=ON` is passed explicitly). Hashes protect
  integrity, not trust in the source tree and publisher.
- If a custom seed was specified before, pass `-DPYADAMAS_SEED=` to clear the old
  path. The build report records the version, commit, and actual seed digests.

## Partitioned self-build and parallelism

- By default the build uses **partitioned self-build**: the selected native seed
  compiles 22 independent inputs in parallel (the entry plus 21 function units;
  the canonical constants are `bootstrap/units.py::DEFAULT_SHARDS` /
  `UNIT_COUNT`), while the C toolchain builds `rt.o`. The entry is the sole owner
  of globals, initialization, and vtables. Units link by stable symbols; the
  build fails if layout fingerprints differ. The official compiler is replaced
  only after compilation and version checks succeed.
- The production planner parses core modules from the
  [module contract](interfaces.py), orders them by
  [load dependencies](module_graph.py), then generates inputs the seed can
  compile using provider signatures. The entry keeps the shared ABI; each work
  object belongs to exactly one logical module, queryable via the `module` field
  in `objects.json`. `python3 bootstrap/test_build.py` compares inputs, symbols,
  and fingerprints with the frontend and core module discovery order reversed.
  The serial L5 remains independently as a reference.
- `PYADAMAS_BOOTSTRAP_JOBS` is a CMake variable controlling seed process
  concurrency (0 automatic, 1-22 manual); it is independent of
  `cmake --build ... -j`. On resource-constrained machines use
  `bash bootstrap/bootstrap.sh -DPYADAMAS_BOOTSTRAP_JOBS=4`. Work queue
  concurrency does not change partition numbers or link order.
- Monolithic compilation can explicitly set `PYADAMAS_CODEGEN_JOBS=4` (serial by
  default, Linux x86-64, applies to `-O0`); use `PYADAMAS_CODEGEN_TRACE=1` to
  confirm actual parallelism. It is independent of the 22-unit
  `PYADAMAS_BOOTSTRAP_JOBS`. When manually exporting the compiler monolith, pass
  `--abi-dir` pointing to the source directory to
  `tools/selfhost_manifest.py --emit compiler`.
- On top of the above backend process count, `PYADAMAS_PARALLEL_LOWER=1` can
  generate IR for functions and class methods of eligible large monoliths in
  parallel. Both phases share the same concurrency budget and do not change
  defaults for ordinary programs.
- `PYADAMAS_PARALLEL_PARSE=1` can try parallel lexing and parsing for large
  monoliths; measure first. Turning it off does not disable backend and lowering.
  For large full two-link builds using `--integrated-as`, monolithic self-build
  can also assemble in segments in parallel and link sequentially. Ordinary user
  programs still use the original assembler.
- `-DPYADAMAS_SERIAL_BOOTSTRAP=ON` explicitly selects the original monolithic L5
  path; using a separate build directory is recommended. The default path does
  not fall back automatically; this is a comparison option, not a way to fix a
  broken cache.
- The build directory's `bootstrap/build.json` stores artifact fingerprints;
  `bootstrap/objects.json` stores the object build plan, timings, hits, and class
  layout summaries for the current round. No manual cache clearing is needed;
  build in a new directory to measure a true cold start.
- `PYADAMAS_BUILD_DIR` specifies the build directory, and `BUILD_JOBS` controls
  concurrency. To run outside the repository, use
  `cmake --install build/native --prefix /absolute/path`, or set
  `PYADAMAS_STDLIB_DIR` to this repository's `stdlib/`.
- When changing the compiler, do not concatenate manually in filename order. New
  shards must be registered in `tools/selfhost_manifest.py`; the mapping from
  logical names to physical paths is in `tools/compiler_layout.py`. The
  `tools/selfhost_*` names are reserved for existing tool callers, not a second
  compiler.

## Validation and updates

- `bash tools/checkall.sh --dev` only builds the candidate and the host runtime
  library. The bare command defaults to smoke; during development use `--micro`
  or `--case filename.py`. `--merge` performs a single uncached production
  self-build and runs the REQUIRED+EXTRA core set O0/O2 two-tier corpus and full
  oracle comparison with a frozen candidate; it does not claim to have reached a
  fixed point.
- Release `--release` (equivalent to `--merge --full --both`) forces two
  independent cold chains; for single-chain investigation use `--fixedpoint` or
  `--fixedpoint --units`. Shard order checks require Git history. See
  [testing.md](../docs/development/testing.md) for tiers and timing and
  [cli.md](../docs/guide/cli.md) for gate commands.
- Short-program timing is independent of the gate.
  `python3 bootstrap/profile_short.py --prepare --probe build/phase-probe --entry --json build/phase-first.json`
  builds an isolated probe and by default runs paired two-tier two-entry
  measurements on the six micro cases. See
  [testing.md](../docs/development/testing.md) for the measurement methodology.
- Optional `-DPYADAMAS_COMPACT_RT=ON` pre-merges read-only runtime sections under
  GNU ld; the default keeps per-function layout. `pyadamas build-batch` accepts
  tab-separated `-O0`, `-O2`, or `-O3`, source file, and output path per line,
  returning a status code per line. `-O3` is an independent tier: after `inline`
  in the original `-O2` pipeline it appends one `escape` (33 passes by default)
  without changing `-O2` scheduling.
- `PYADAMAS_LINKER=lld` selects `ld.lld` from PATH only for final linking of user
  programs; disabled by default. Two-tier validation uses `--linker lld`. Use
  commands such as `python3 tools/selfhost_manifest.py --group opt` to view file
  paths; [architecture.md](../docs/design/architecture.md) describes the source
  layout and naming mapping, and exception tables must remain compatible with
  the linked layout.
- The merge tier (at least 12 slots) builds the native target and then completes
  the remaining default targets concurrently. O0/O2 reuse an isolated
  build-batch compiler parent process via `--resident` by default;
  `--no-resident` switches to standalone launches. Optional
  `--linker lld --link-plan` speeds up linking through ELF comparison link
  arguments. Neither reuses program results; the release tier still uses
  standalone launches.
- To upgrade the seed, build a candidate with the existing seed and keep its
  version and fingerprints, run the independent two-tier corpus and
  three-generation fixed point, then review separately; upload the new archive
  as a new `bootstrap-seeds-<date>` GitHub Release asset (old seed releases stay
  immutable), then update `seed_file`, `seed_sha256`, and `seed_url` (and the
  `win64_*` fields) in the lock file. Never promote unverified output
  automatically to the next seed. Platforms without an existing Linux seed still
  need a bootstrap port first. On Linux x86-64 the candidate links the
  self-hosted `rt.o` built by `runtime_selfhost_build.py`; run the runtime
  pilot before promoting a seed.

## Known bottlenecks and hard TODOs

The following work involves cross-module contracts and ABI changes and is kept
as a direction for independent follow-up optimization:

- **D (direct object emission / `--integrated-as` for unit paths)**: currently
  `parallel.Build.compile` first generates `.s` from the seed, then
  `bootstrap/objects.py` rewrites `.LfN` symbol aliases and invokes the external
  assembler to produce `.o`. Follow-up work can evaluate having the
  backend/assembly adapter emit COFF/ELF `.o` directly or enabling integrated
  assembly for partitioned units (see the `--integrated-as` constraints above),
  avoiding full `.s` materialization, regex rewriting, and a second process
  launch while preserving the `objects.split` / `debug_table` / `.LfN`
  name-binding contract.
- **E (shared declarations and interface summary binary cache)**: currently
  `plan()` in `bootstrap/units.py` assembles full shared class declarations,
  global slots, and function signature stub text for every unit (units `0..21`),
  causing concurrent seed processes to repeat lexing, parsing, and type checking
  of the same large preamble interfaces. Follow-up work can explore planning a
  type/class layout image once and reusing interface snapshots across unit
  processes (must strictly preserve determinism and `objects.validate_objects`
  layout validation).
- **F (unit-count scaling and Windows planning cache, landed)**: the unit count
  is 22 (`bootstrap/units.py::DEFAULT_SHARDS = 21`, `CMakeLists.txt` synced to
  `RANGE 0 21`), with deterministic LPT balanced bin packing inside modules
  (`lower` split into 8 shards), and `units.py` clears directly nested function
  bodies and caches `module_graph.parse` (`units-v2`). At 25 units and above,
  repeated shared declarations and fixed `u00/entry` overhead stop further
  speedup; further scaling requires **E** above or a cross-process cold parse
  pool.
