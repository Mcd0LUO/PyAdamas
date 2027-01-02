# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Since `0.953.0` the project uses [Semantic Versioning 2.0.0](https://semver.org/):
versions are `MAJOR.MINOR.PATCH` and release tags are `vX.Y.Z`. During `0.x` the
public interface is not frozen: new capabilities or breaking changes bump MINOR,
backward-compatible fixes bump PATCH; `1.0.0` marks the first stable public
interface. Historical `0.952` and earlier version numbers are preserved as-is.

Early stages were not recorded entry by entry; from `0.4` onward entries are
recorded individually.

> **Historical archive**: per-version records for `0.952` and earlier were
> removed with the archive cleanup; this file keeps `0.953` and later.

<!-- Entries for 0.559-0.632 were lost in a file rollback on 2026-11-26 and were
not recovered; see `git log --oneline 0.559..0.632`. -->

## [0.956.0.20270102] - 2027-01-02

- **Compiler, optimizer & backend (Waves 12–18, 25–26, 28)**:
  - **Shared facts & loop hoisting**: centralized indexable container
    descriptors (`src/shared/facts.py`), propagated `mov` nonnegativity
    (`src/backend/nn.py`), and fixed sibling-loop hoisting in both
    `bptr_function` and `lptr_function` (`src/opt/lptr.py`), eliminating
    per-iteration buffer checks in sequential loops.
  - **Code generation & ABI**: enabled Win64 callee-saved `XMM10-15`, `u64`
    constant globals, immediate shifts, dominator `bytes_at` CSE, Win64
    `count_batches`, out-of-line cold paths for RC/append/str_index/encode and
    buffer/bytes checks, generalized multi-accumulator `ifconv` (preserving
    `escape4` matching), and intra-block `%rsp` spill-forwarding peephole with
    GPR copy-alias tracking (`src/backend/function_body.py`).
  - **Correctness fixes**: fixed `gen_buffer_rt` unsound `elem_kind` caching
    in `st.buf_ok` (`src/backend/emit.py`, preventing 8B `movsd` overwrites on
    `buffer_f32`), fixed `pa_str_partition` RC double-free
    (`runtime/selfhost/str_util_mod.py`), and added exact `int64` overflow
    checks in `math_mod.py` (`factorial` `n > 20`, `comb`, `perm`, and `prod`
    including `0` short-circuit and `INT64_MIN`).
- **Runtime & memory (Waves 19–20, 22–24, 26–30)**:
  - **Concurrency & networking**: O(1) `vthread` run-queue head cursor
    (`runtime/rt_vthread.c`), O(1) async `Lock`/`Queue`/`Semaphore` waiter FIFO
    (`bootstrap/runtime_selfhost_task_finish.c`), and Win64 stream recv/send
    buffering (`runtime/rt_net_win.c`).
  - **GC & scratch reuse**: precise `INSTANCE` pointer bitmaps
    (`src/backend/asm.py`, `runtime/rt_gc.c`), dict/set capacity reservation
    and smaller-side `set.intersection`, full-`i64` `dict_set_fast_i64` when
    pure int keys, and TLS scratch reuse across `dict_mod`, `os_mod`,
    `path_mod`, `str_methods_mod`, `buffer_mod`, `json_mod`, `str_numconv_mod`,
    `math_mod`, and `re_match_mod`.
  - **Strings, JSON & native stdlib leaf kernels**: hybrid `_sb_copy` memcpy
    (`k >= 16`), `memchr`/`memmem` short-needle dispatch, single-alloc
    `os.path.join`/`abspath`, 2-digit shift-mul `i64` formatting and binary
    digit-count tree, single-pass JSON string escaping with direct float
    formatting, and native `list[int]` leaf kernels for `heapq`
    (`heappush`, `heappop`, `heappush_max`, `heappop_max`, `heapify`,
    `heapify_max`, `heappushpop`, `heapreplace`, `heappushpop_max`,
    `heapreplace_max`) and `bisect` (`bisect_left`, `bisect_right`, `bisect`).
- **Stdlib & tooling (Waves 21–22, infrastructure)**:
  - Eliminated O(n^2) concatenation and repeated parsing in `logging`,
    `hashlib`, `configparser`, and `argparse`; coalesced `http.client` sends;
    added Win64 `PROCESS_MEMORY_COUNTERS` Peak RSS to `bench/pinbench.py`;
    fingerprinted gate reports with commit/seed/shard digests and unified pass
    registry / `vreg` facts; fixed Win64 UTF-8 argv/env, `lstat`/`unlink`/
    `EISDIR`, and Linux→Win64 cross-compile CI (actions cache v6).

## [0.955.0.20270102] - 2027-01-02

- **Compiler & optimizer generalization (Waves 1–11)**:
  - **Register allocation & Win64 ABI**: enabled 8 callee-saved GPRs on Win64
    (adding `%rsi`/`%rdi` in `src/backend/abi.py`, `analysis.py`, `o2_ra2.py`,
    `machine_frame.py`, `emit.py`, with safe fallbacks in `o2_append.py`) and
    added dominator-based loop-depth weighting to `o2_ra2.py`.
  - **Loop hoisting & zero-copy bytes**: hoisted loop-invariant
    `PaBuffer`/`bytes` `(data, len)` pairs with guarded preheaders and inline
    `-O2` `_h` fast paths (`src/opt/lptr.py`, `src/backend/emit.py`,
    `src/backend/o2_idx_tail.py`, `src/backend/nn.py`); elided
    `pa_bytes_slice` allocations when slices are used solely for `len()` or
    `bytes.count()`; added borrowed bytes-slice dict bump
    (`pa_dict_bump_bytes_range`, `src/opt/dict.py`).
  - **RC & object allocation**: added leaf scalar instance allocation
    (`pa_obj_new_leaf` in `class_mod.py` / `gen_obj_new`, tracking lazily
    allocated `__dict__` and dynamic heap fields); added module-analyzed
    read-only borrowed parameter field RC elision (`src/opt/rc.py`, handling
    indirect calls safely, intra-block fresh `obj.new` initialization writes,
    and both 3- and 5-instruction field assignment forms); raised inlining
    budgets in `src/opt/inline.py`.
  - **Backend & runtime fast paths**: added inline `-O2` `gen_buffer_rt`,
    `gen_bytes_rt` (reusing `buf_ok` across `bkey` kinds), and ASCII
    `gen_str_encode_rt`; lowered `for c in bytes` via `pa_bytes_at`
    (`src/lower/for_cls.py`); added `dict[int, int]` leaf alloc, inline
    `pa_dict_pop`, radix sort, `pa_dict_bump_str` inline probe, inlined
    `pa_bytes_slice` bound normalization, 1-byte `memchr` in `bytes.count`,
    branchless `pa_bytes_from_list`, 2-digit `pa_str_from_i64` / fast
    `pa_str_to_i64`, direct `pa_os_read`, `PaChan` O(1) ring buffer, and
    open-addressed non-blocking socket tracking in `runtime/rt_net_win.c`
    (`PYADAMAS_NET_WIN_FASTIO=0` restores legacy mode).
  - **Runtime & contract fixes**: routed `dict_pool_put`/`inst_pool_put`
    through `rc_leaf_free` and registered `gc_leaf_mode` objects in
    `rc_index_put_leaf` (`bootstrap/runtime_selfhost_core_finish.c`), fixing
    `0xC0000374` slab-pointer frees on Win64; refactored `opt_cli_parse` in
    `src/opt/pipe.py` to `match` + `opt_cli_set_preset`; updated
    `bootstrap/test_build.py` to validate and skip compiler-internal `bufh`
    `_h` pseudo-symbols during C export checks.
  - **Bootstrap seeds**: promoted verified Wave 11 stage2 seeds for Linux and
    Win64 x86-64 in GitHub Release `bootstrap-seeds-20270102` (both passing
    3-generation cold 22-unit fixed points).

- **Win64 self-hosted runtime restored**: the `pyadamas_rt_win64` target now builds
  `rt_win64_full.a` from the same sources as Linux `rt.o` (13 shared C parts,
  18 C bridges, 19 leaf kernels, 51 self-hosted modules) through a COFF branch
  of `bootstrap/runtime_selfhost.py` / `runtime_selfhost_modules.py` and the new
  `bootstrap/runtime_selfhost_win64_build.py`. `runtime/win_shim/posix_compat.c`
  provides the POSIX entry points the shared kernels call with the Linux data
  layouts they were written against (`stat`/`statvfs`/`tm`/`poll`/`dirent`/
  `iconv`, UTF-8 path wrappers for the CRT file calls, `stdin`/`stdout`/`stderr`/
  `environ` data symbols; `clock_gettime`/`nanosleep`/recursive `pthread_mutex_*`
  shims remove the libwinpthread DLL dependency, `fseeko`/`ftello`/`lseek` are
  64-bit, and `stat` fills `st_dev`/`st_ino` from the Win32 volume serial and
  file index so `os.path.samefile` works). Export/import closure is checked
  against `bootstrap/win64_rt_exports.txt` and `bootstrap/win64_rt_imports.txt`.

- **Windows path semantics for the self-hosted runtime**: `os_path_mod.py`,
  `path_pure_mod.py`, `path_mod.py` and `os_mod.py` branch on the new
  `pa_host_is_windows()` runtime query and apply ntpath/WindowsPath rules on
  Win64: drive letters and UNC shares, roots, drive-aware `join`/`split`/
  `dirname`/`basename`/`splitext`/`normpath`/`abspath`/`relpath`/`expanduser`,
  Path `parts`/`parent`/`parents`/`with_suffix`/`with_name`/`relative_to`/
  case-insensitive comparison, glob and `mkdir(parents=True)` separators. The
  output separator style follows the input (`/` stays `/`, `\\` stays `\\`) to
  keep the existing corpus expectations; POSIX branches are unchanged.
- **Runtime C retirement & CMake cleanup**: retired 65 `runtime/rt_*.c` units
  (21 previously dropped + 44 folded into `bootstrap/runtime_selfhost_*.c`),
  leaving 13 Linux low-level C units in `PYADAMAS_RT_PARTS` plus 2 Win64
  reference files (`rt_win32_init.c`, `rt_win_abi.c`). Rewrote `CMakeLists.txt`
  (287 lines) around the self-hosted Linux `rt.o` build, dropping broken/retired
  targets (`pyadamas_rt_win64`, `pyadamas_rt_asan`, `pyadamas_rt_debug`,
  `pyadamas_rt_selfhost`, `dyn_meta_test`).
- **Self-hosted runtime Phase 0 (non-leaf module pipeline)**: added
  `runtime/selfhost/rt_abi.cpya` and `bootstrap/runtime_selfhost_modules.py`
  to compile non-leaf PyAdamas modules (cross-function calls, immortal string
  literals, `cimport` externs, private `.bss` globals) directly into `rt.o`
  without C bridges or `src/` changes.
- **Self-hosted runtime Phase 1 (complete)**: migrated 15 C bridges (plus
  shrinking `runtime_selfhost_functools_finish.c` to the 2 register-ABI
  trampolines `pa_call2`/`pa_call2_f`) into 8 PyAdamas modules (`hash_mod.py`,
  `math_mod.py`, `complex_mod.py`, `buffer_mod.py`, `sha256_mod.py`,
  `functools_mod.py`, `bigint_mod.py`, `random_mod.py`), eliminating all 4
  `original_*` BigInt text-parsing fallbacks.
- **Self-hosted runtime Phase 3 & Phase 4 (Wave 1+2 — clean/non-AVX subset)**:
  migrated 15 additional C bridges (5 P3 + 10 P4) into 7 PyAdamas modules
  (`str_util_mod.py`, `str_repr_mod.py`, `deque_mod.py`, `itertools_mod.py`,
  `range_sb_mod.py`, `set_zip_mod.py`, `list_core_mod.py`), replacing `qsort`
  in `most_common` with a stable pure-PyAdamas merge sort.
- **Self-hosted runtime Phase 5 (complete) + Phase 6 Wave 1 + Phase 7 Wave 1–2**:
  migrated 22 C bridges into 19 PyAdamas modules (6,540 lines, 270 exports):
  Phase 5 retired all 13/13 bridges (12 pure P5 + `fd_finish.c` with P6W1) via
  `datetime_mod.py` (840 lines), `time_mod.py` (306), `path_pure_mod.py` (680),
  `os_system_mod.py` (246), `os_path_mod.py` (281), `os_mod.py` (466),
  `sys_mod.py` (269), `file_mod.py` (1,232), and `path_mod.py` (480); Phase 6
  Wave 1 added `async_await_mod.py` (269), `async_timer_mod.py` (228), and
  `fd_mod.py` (100); Phase 7 Waves 1–2 added `del_mod.py` (30),
  `closure_mod.py` (40), `any_nanbox_mod.py` (56), `templ_mod.py` (117),
  `class_container_mod.py` (341), `core_print_mod.py` (127), and
  `class_mod.py` (432). Extended `bootstrap/runtime_selfhost_modules.py` with
  `exported_bss`/`weak_bss` (`objcopy --globalize-symbol`/`--weaken-symbol`)
  and `.type @object`/`.size` directives so weak `.bss` symbols emit `V` in
  `nm`. Fixed five runtime parity bugs during sweep and audit:
  (1) `file_mod.py` used `str_new` instead of `str_new_bytes` in text mode so
  `pub` holds UTF-8 code-point lengths (`pathlib_nonascii_text.py`);
  (2) `sys_mod.py` fixed `pa_sys_float_info_i` slot order (`sys_float_info.py`);
  (3) `class_container_mod.py` corrected `PA_TAG_*` numbering and added
  `tag == 8/9/10` and `heap_kind == 40` in `pa_any_iter_list_t`;
  (4) fixed `PYADAMAS_EXCVAL_MAGIC` (`0x4558435600000001`) and
  `PYADAMAS_COMPLEX_MAGIC` (`0x434F4D5000000001`) plus `PyAdamasExcValue` size
  (72 bytes) in `class_mod.py`, `core_print_mod.py`, and `async_await_mod.py`
  (`exception_class_value_suppress.py`); and
  (5) fixed `free_attached_exception` trace offsets (56/64 instead of 24/32) in
  `async_await_mod.py`. Overall there are now 47 registered self-hosted
  runtime modules (27,236 lines, 735 exports); `bootstrap/runtime_selfhost_*.c`
  (excluding 2 probes) dropped from 100 files (39,501 lines) to 21 files
  (12,310 lines; 79 files / -27,191 lines retired; 23 files / 12,935 lines
  including 2 probes), with 17 irreducible low-level C bridges (TLS, `setjmp`,
  inline ASM trampolines, CPUID/SIMD, RC/GC core, unwind) and 4 deferred
  higher-level bridges (`class_dyn.c`, `lang_finish.c`,
  `class_guard_nested.c`, `any_num_cmp.c`). `rt.o` keeps all 1,439 exported
  symbols with zero undefined `pa_*` symbols and zero `src/` changes.
- **Self-hosted runtime Phase 3 & Phase 4 (complete — final closure)**:
  migrated all 15 remaining P3+P4 C bridges (`fmt_repr.c`, `format_extra.c`,
  `stdlib_bytes.c`, `text.c`, `str_core_finish.c`, `str_extra.c`,
  `str_methods_finish.c`, `dict_int.c`, `dict_set_extra.c`, `dict_core.c`,
  `containers.c`, `list_compare_extra.c`, `list_slice.c`, `slice_finish.c`,
  `list_finish.c`) into 6 PyAdamas modules (7,426 lines, 145 exports:
  `fmt_mod.py` 1,327 lines / 11; `bytes_mod.py` 908 lines / 11;
  `str_methods_mod.py` 1,893 lines / 19; `dict_mod.py` 1,790 lines / 61;
  `slice_mod.py` 886 lines / 27; `list_mod.py` 622 lines / 16). Added the
  3-instruction `pa_call_fn1` trampoline to
  `runtime_selfhost_functools_finish.c`, inlined `original_pa_list_reverse` and
  `original_pa_range_sum_f64` in `runtime_selfhost_reductions.c` (kept until P8
  because it owns `pa_cpu_avx2`/`pa_cpu_avx512` for O2 vectorization), and
  updated `bootstrap/test_tuple_pool.py` to inspect `list_mod.py`. Also fixed
  two runtime lowering/ABI bugs: (1) injected `movl $<n_xmm>, %eax` before
  `call snprintf` in `bootstrap/runtime_selfhost_modules.py` to satisfy SysV
  varargs ABI (`fmt_mod.py`, `str_util_mod.py`, `str_numconv_mod.py`); and
  (2) replaced `cimport` `ptr[T]` field reads in
  `runtime/selfhost/list_core_mod.py` with raw word loads (`_rd64`), removing
  all `pa_dyn_from_optional` calls (which turned NULL `heap_bits` into boxed
  `None` and corrupted adjacent heap metadata in `list_store_kind_metadata.py`).
  Overall there are now 28 self-hosted runtime modules (20,696 lines, 465
  exports); `bootstrap/runtime_selfhost_*.c` (excluding 2 probes) dropped from
  100 files (39,501 lines) to 43 files (18,979 lines; 57 files / -20,522 lines
  retired), and `rt.o` keeps all 1,439 exported symbols with zero name/type
  diffs and zero `src/` changes.
- **Self-hosted runtime Phase 3 & Phase 4 (Wave 3+4 — codecs, numconv,
  list_text, Timsort)**: migrated 7 more C bridges (`str_codec.c`,
  `str_parse.c`, `formatting.c`, `str_numconv_finish.c`, `list_text_finish.c`,
  `sort_scalar.c`, `sort_finish.c`, 2,158 lines) into 4 PyAdamas modules
  (`str_codec_mod.py`, 381 lines; `list_text_mod.py`, 254 lines;
  `str_numconv_mod.py`, 573 lines; `sort_mod.py`, 952 lines; 26 exports) and
  added the localized 4-instruction raw function-pointer trampoline
  `pa_call_fn2` to `runtime_selfhost_functools_finish.c` for `__lt__` vtable
  dispatch. Overall there are now 22 self-hosted runtime modules (13,252
  lines, 320 exports); `bootstrap/runtime_selfhost_*.c` (excluding 2 probes)
  dropped from 100 files (39,501 lines) to 58 files (29,215 lines), and `rt.o`
  keeps all 1,439 exported symbols with zero name/type diffs. Remaining P3 (7
  files, 4,809 lines: `str_core_finish`, `text`, `fmt_repr`, `format_extra`,
  `str_extra`, `str_methods_finish`, `stdlib_bytes`) and P4 (9 files, 5,668
  lines: `dict_int`, `dict_set_extra`, `dict_core`, `containers`,
  `list_compare_extra`, `list_slice`, `slice_finish`, `list_finish`, plus
  `reductions` which owns `pa_cpu_avx2`/`pa_cpu_avx512` for O2 vectorization)
  remain pending.
- **Self-hosted runtime Phase 2 (complete — JSON + regex)**: migrated 5 C
  bridges (`json_escape.c`, `json_parser.c`, `json_finish.c`,
  `re_match_escape.c`, `re_finish.c`, 3,548 lines) into 3 PyAdamas modules
  (`json_mod.py`, 2,152 lines; `re_match_mod.py`, 277 lines; `re_mod.py`,
  2,419 lines; 41 exports incl. `regex_dtor`/`match_dtor`), replacing `qsort`
  + `__thread` globals in JSON `sort_keys` with a stable pure-PyAdamas merge
  sort, removing the retired `pilot_json_escape_str` localization hook, and
  backing the 8-slot regex cache with module-local `.bss` + `pthread_mutex_t`
  via `.data` pointer aliases in `runtime_selfhost_modules.py` (with zero new
  `rt.o` imports). Overall there are now 18 self-hosted runtime modules
  (11,092 lines, 294 exports); `bootstrap/runtime_selfhost_*.c` (excluding 2
  probes) dropped from 100 files (39,501 lines) to 65 files (31,353 lines),
  and `rt.o` keeps all 1,439 exported symbols with zero name/type diffs.
- **Known compiler issue discovered**: `pyadamas asm -O2` can clobber `%rax`
  with an immediate mask constant before saving a direct call's return value
  in `u[na] = _mag_lshift_bits(...) & 0xffffffff` (worked around in
  `bigint_mod.py` via a temporary local; `src/` not modified).

## [0.954.1.20261228] - 2026-12-28

- **Windows release acceptance**: protect live values from index scratch
  registers, distinguish files from missing directories, support native link
  copying, read modification times in UTC and verify Windows CRT archive modes.
  Run layout with Git Bash,
  prepare the corpus scratch directory, serialize shared paths and preserve
  diagnostics. The earlier 0.954.0 tag did not publish binaries.

## [0.954.0.20261228] - 2026-12-28

- **Compiler correctness**: reject malformed syntax, unchecked union narrowing,
  unrelated class arguments and reachable missing returns. Preserve high-half
  unsigned conversions, invalidate conflicting fold facts and check exceptional
  definitions at the protected region rather than block exit.
- **Lower and backend**: share binding and conversion plans, isolate receiver
  specialization from analysis, and emit x86 call protection without patching
  assembly. Preserve odd-sized aggregate tails and SysV packed/union ABI rules.
- **Runtime**: split implementation units, repair tuple-pool index maintenance,
  and cover sorting, regular expressions, numeric containers and concurrency.
- **Driver**: bind target facts and tools per request, reject invalid targets,
  and publish complete module generations with dependency resolution evidence.
- **Library**: distinguish missing log, clock and RNG arguments; handle extreme
  statistics values, calendar bounds, oversized bisect probes and merge keys.
- **Validation and distribution**: add risk-based local selection, bounded Gate
  scheduling, stricter rejection and fixed-point reports, and release jobs tied
  to one verified tag commit across both platforms.

## [0.953.5.20261226] - 2026-12-26

- **Bootstrap seeds externalized**: `bootstrap/seeds/` archives were removed from
  the repository and are hosted on GitHub Release `bootstrap-seeds-20261226`;
  `seed.lock` adds `seed_url` / `win64_seed_url`, and `bootstrap/build.py`
  downloads into a user cache on demand (`PYADAMAS_SEED_CACHE` overrides). Both
  download and extraction verify the lock file's SHA-256; `PYADAMAS_OFFLINE=1`,
  `PYADAMAS_SEED_MIRROR`, and the existing `-DPYADAMAS_SEED` local override are
  supported.
- **Old seed removal**: removed historical seed locks, seed files, historical
  seed assets from GitHub Releases, and the old seed selection; oracle and reject
  comparisons now use the current locked seed.
- **CI/release**: Linux/Windows/cross acceptance and release workflows cache
  seeds; the `0.953.4.20261226` release publishes both Linux tar.gz and Windows
  x86_64 zip assets.

## [0.953.4.20261226] - 2026-12-26

> This release uses the date-suffixed version `0.953.4.20261226`.

- **Calls and coroutines**: module-level coroutines, async generators, and sync
  generators uniformly support `*args`/`**kwargs`/keyword-only/default
  parameters; fixed leading arguments no longer lose type inference in `*args`
  expansion calls; added `tests/run/coroutine_param_forms.py` covering results,
  exception types, evaluation order, background task cleanup, and repeated event
  loop starts.
- **Semantic gaps and container boundary**: added static `dict[str,float]` /
  `dict[int,float]` tags and static `list[str]` immortal-literal recognition;
  fixed `Optional[float]` `is None` and argument printing under O2; added
  `optional_bool_float_counterexample.py`, `dynamic_guard_static_str_literals.py`,
  and cross-module container layout regressions; bare container annotation
  initialization, default `None` sentinels, and global `None` assignments no
  longer trigger container guards.
- **CI and release**: synced bootstrap unit tests for the CLI default `-O2`;
  release workflow adds Windows x86_64 build, CTest, smoke, and
  `pyadamas-*-windows-x86_64.zip` assets (`tools/make_release_win.py`).

## [0.953.3.20261226] - 2026-12-26

> This release uses the date-suffixed version `0.953.3.20261226`.

- **Package management P0**: added `pyadamas.toml` manifests and deterministic
  `pyadamas.lock` lock files; path dependencies, exact git tag/rev dependencies,
  `resolve` / `fetch` / `gc` commands, `--locked` verification, and `ModuleMap`
  compilation consumption; CLI help and usage switched to subcommand style.
- **Container boundary checks**: sharing storage between static concrete
  containers and mutable dynamic containers is rejected at compile time; dynamic
  list/dict values entering static parameters, return values, `extend`, slice
  assignment, and dict unpacking get runtime per-element/per-key checks that
  raise `TypeError` before mutation and leave the original object unchanged;
  added `tests/run/container_boundary_equiv.py` and cross-module regressions; see
  `docs/reference/container-boundary.md`.
- **Compiler issues (pya-dogfood)**: fixed 11-16, 18-20, 22, 23 (module member
  tables and re-exported class construction, compile-time rejection of cyclic
  imports, int/float multi-return branches and declared-slot ABI, ifexp holes,
  `*args` forwarding and slice, `type()`, `@`/`__matmul__` syntax gaps, `slice`
  object fields using Optional[int] (`None` for omitted fields), `int | None`
  using the immortal `pa_dyn_none()` singleton box to distinguish None from 0,
  negative quiet NaN in lists and `struct.pack("<d", nan)` low-byte bias); also
  fixed tuple scalar elements boxed into the unknown domain on mixed returns,
  user bindings shadowing builtins (`abs`/`round`/`len`/`str`/`max`/`sum`/
  `issubclass`, etc.), function-value parameter signature refresh and local
  function-value priority (added `tests/run/mixed_return_tuple_unknown.py`,
  `builtin_name_shadowing.py`, `function_value_param.py`); `Optional[bool]` /
  `Optional[float]` keep the original sentinel boundary; lowering changes are
  gated by `EmissionPolicy.dynamic_values` and `--mode=canonical` preserves the
  legacy serialization shape.
- **Docs**: synced `Optional[int]`/C pointer FFI boundary/22 units/939 cases and
  outdated comments; archived `testing.md` per-round records and
  `dynamic-values.md` historical audit (archive since removed); link check: 686
  links, 0 broken.
- **Verification**: Win64 `--win64` and Linux `--merge` gates all green (Win64
  61.37s; Linux WSL ext4 103.03s; Win64 O0/O2 921/921 ok + 18 skipped (939
  cases), Linux oracle 647 cases all pass, semantic_diff 24 programs 0 failures,
  selfbuild 44.49s).

## [0.953.2.20261225] - 2026-12-25

> This release uses the date-suffixed version `0.953.2.20261225`.

- **Dynamic type protocol**: `object`/`unknown` receivers support dynamic
  dispatch for property getter/setter; `getattr`/`setattr`/`hasattr` and dynamic
  method calls box bool/float return values; dynamic attribute writes can add
  missing fields to slotted classes and keep an explicit `AttributeError` when
  no slot exists.
- **Container semantics and promotion**: fixed silent wrong values caused by
  missed container promotion on local, global, and instance field assignments;
  added recursive promotion for nested list/dict and tuple elements and typed
  list/dict literal conversion; fixed use-after-free from key references not
  retained during string-key dict promotion.
- **Iterators and builtins**: support `zip(strict=True)`, `zip()`, `zip(x)`,
  strict-length error messages and `strict` evaluation order matching CPython;
  fixed generator/async generator cancellation, close, `yield from` cleanup, and
  lost elements during iterator GC trial evaluation.
- **Cross-module and exception paths**: fixed type propagation and dict numeric
  promotion for cross-module functions, inherited methods, and dynamic calls;
  strengthened exception context strings, async cleanup, and coroutine
  lifecycle.
- **Regressions and docs**: added dynamic attribute, container promotion, zip
  small-argument, async cancellation, and generator cleanup regressions; updated
  dynamic attribute support docs.

## [0.953.1] - 2026-12-25

- Fixed repeated inference of annotated instance fields during monolithic
  self-builds; subsequent assignments still follow field declarations.
- Added separate prefixes to two desugaring helpers to avoid collisions with
  same-named functions in lowering and driver stages.
- Float-window reference tests use the current build directory's runtime instead
  of historical build artifacts on the development machine.

## [0.953.0] - 2026-12-19

> **Dynamic `object`/`unknown` domains fully distinguish `None`/`False`/`0`, and
> the project switches to semantic versioning.**

- **Dynamic value representation**: the dynamic domain uses 8-byte canonical
  singleton boxes: `None` is the process-wide immutable `JSONNULL` box, `True`/
  `False` are the unique immutable `JSONBOOL` boxes, and integers (including
  `0`/`1`) remain raw machine words. Identity, equality, truthiness, hashing,
  container keys and membership, JSON, type introspection, and CPython
  alignment; static domains (including `Optional[int]`) keep the existing
  convention. See `docs/reference/dynamic-representation.md`.
- **Compiler/runtime support**: typed list literals and Optional target
  narrowing, generator/coroutine implicit returns, `with` cleanup, exception
  tracebacks, string `translate`, `dict.get` defaults, file config, and JSON
  dynamic values all use canonical boxes; added `dynamic_none_bool_identity.py`
  and other regressions.
- **Documentation cleanup**: archived C++-era Win64 port context and old targets
  per-version records; updated language, compatibility, type narrowing, runtime,
  and roadmap docs (584 links checked, 0 broken).
- **Versioning**: first use of `MAJOR.MINOR.PATCH` and `vX.Y.Z` release tags;
  `0.952` and earlier keep historical version numbers.

> **CHANGELOG rotation**: 0.800-0.952 (153 versions, 1922 lines) were removed
> with the archive cleanup (2026-12-26); this file keeps 0.953 and later; version
> derivation still uses the first `## [0.953.5.20261226]` entry.
