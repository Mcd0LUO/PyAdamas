# Runtime correctness audit and module boundaries

> Status: the listed correctness findings are fixed and covered by regression
> tests. Section 2 describes the concurrency coverage and its limits. The
> ownership map in section 3 complements the [Lower boundary review](lower-review.md).
> Language semantics and object lifetimes come first; splits do not change ABI.

## 1. Status and evidence

Snapshot: `runtime` has 113 C/header files and 45,980 physical lines; 5 files
exceed 1,200 lines (9,125 lines total). 1,200 is a screening line only;
[check_size.sh](../../tests/check_size.sh) now also checks that the Linux
runtime manifest in [CMakeLists.txt](../../CMakeLists.txt) matches the actual
`runtime/*.c` sources and prints advisory size information.

| Finding | Status | Evidence |
|---|---|---|
| Regex `sub`/`subn`/callback/split loops skipped characters after an empty match instead of retrying at the same position | Fixed | [rt_re.c](../../runtime/rt_re.c) shared cursor `run_subprogram` with `reject_empty` retry position; `re_skip_char` removed; [regex_empty_retry.py](../../tests/run/regex_empty_retry.py), [regex_negative_counts.py](../../tests/run/regex_negative_counts.py) |
| Regex negative `count`/`maxsplit` were treated as unlimited | Fixed | [rt_re.c](../../runtime/rt_re.c) count/maxsplit handling for module functions and compiled patterns; [regex_negative_counts.py](../../tests/run/regex_negative_counts.py) |
| Regex `lastindex`/`lastgroup` used the highest participating group | Fixed | [rt_re.c](../../runtime/rt_re.c) records group completion order for the VM; [regex_nested_lastgroup.py](../../tests/run/regex_nested_lastgroup.py) |
| Regex VM/cache state was global and `pa_re_purge` was empty | Fixed | `ReCtx` holds per-match flags/cursor; `re_cache` uses pointer slots with `atomic_flag` locking, refcounted leases and stamps; `pa_re_purge` releases entries; [rt_internal.h](../../runtime/rt_internal.h) comment synchronized; [regex_reentrant_purge.py](../../tests/run/regex_reentrant_purge.py), [runtime_parallel_regex.py](../../tests/run/runtime_parallel_regex.py) |
| Datetime lost microseconds on add/diff/construct/replace/format | Fixed | [rt_datetime.c](../../runtime/rt_datetime.c) stores `microsecond` in `PyAdamasDateTime`, normalizes timedelta conversion and formats fractional seconds; [datetime_microsecond_roundtrip.py](../../tests/run/datetime_microsecond_roundtrip.py), [datetime_replace_fields.py](../../tests/run/datetime_replace_fields.py) |
| Datetime construction/arithmetic lacked year bounds | Fixed | [rt_datetime.c](../../runtime/rt_datetime.c) `dt_make` rejects years outside `1..9999`; overflow raises `OverflowError`; [datetime_year_bounds.py](../../tests/run/datetime_year_bounds.py) |
| Sort could observe a modified list or lose key ownership after user comparisons | Fixed | [rt_sort.c](../../runtime/rt_sort.c) `PaSortContext`, index permutation and scratch workspace, compare-all-then-check-length, `list modified during sort` error, stable reverse; [sort_nested_comparator.py](../../tests/run/sort_nested_comparator.py), [sort_path_key.py](../../tests/run/sort_path_key.py), [runtime_parallel_sort.py](../../tests/run/runtime_parallel_sort.py), [sort_allocation_failure.c](../../tests/runtime/sort_allocation_failure.c) |
| `splitlines` only recognized CR/LF | Fixed | [rt_str_common.h](../../runtime/rt_str_common.h) `sm_splitlines` handles `\v`, `\f`, `0x1c..0x1e`, `0x85`, `0x2028`, `0x2029`, `keepends` and text/bytes differences; [str_splitlines_boundaries.py](../../tests/run/str_splitlines_boundaries.py), [bytes_splitlines_boundaries.py](../../tests/run/bytes_splitlines_boundaries.py), [splitlines_keepends.py](../../tests/run/splitlines_keepends.py), [splitlines_long_input.py](../../tests/run/splitlines_long_input.py), [stdlib_splitlines.py](../../tests/run/stdlib_splitlines.py) |
| Mixed int/float/big comparison and dictionary keys lost precision | Fixed | [rt_any.c](../../runtime/rt_any.c) `numeric_compare`, `pa_num_cmp_i64_f64`, `pa_num_cmp_words`, `pa_num_probe_key`; [rt_dict.c](../../runtime/rt_dict.c) key hash/equality; [op_a.py](../../src/lower/op_a.py) exact mixed comparison gated by `numeric_protocol`; [dynamic_numeric_precision.py](../../tests/run/dynamic_numeric_precision.py), [container_numeric_precision.py](../../tests/run/container_numeric_precision.py), [static_numeric_precision.py](../../tests/run/static_numeric_precision.py), [numeric_lookup_precision.py](../../tests/run/numeric_lookup_precision.py), [big_numeric_precision.py](../../tests/run/big_numeric_precision.py) |
| Runtime caches and weakref ownership under isolated M:N concurrency | Fixed for audited paths | [rt_core_str.c](../../runtime/rt_core_str.c), [rt_core_weakref.c](../../runtime/rt_core_weakref.c), [rt_gc_internal.h](../../runtime/rt_gc_internal.h), [rt_any.c](../../runtime/rt_any.c), [rt_dyn.c](../../runtime/rt_dyn.c), [rt_vthread.c](../../runtime/rt_vthread.c); [runtime_parallel_caches.py](../../tests/run/runtime_parallel_caches.py) |
| Dynamic list equality rejected deep acyclic values | Fixed | [rt_list_compare.c](../../runtime/rt_list_compare.c) `eq_lists` tracks active pairs instead of a depth cutoff; [container_eq_deep.py](../../tests/run/container_eq_deep.py), [container_eq_cycle.py](../../tests/run/container_eq_cycle.py) |
| Explicit-separator `rsplit` grew a scratch array per hit | Fixed | [rt_str_methods.c](../../runtime/rt_str_methods.c) appends suffixes directly and reverses the result once; [str_rsplit.py](../../tests/run/str_rsplit.py) |
| Runtime module split | Integrated | Section 3 documents module ownership and deliberate exceptions to the size guideline |

Verification: `cc -std=gnu11 -O2 -ffp-contract=off -Wall -Wextra -Werror -I runtime -fsyntax-only`
on the 78 Linux units and `bootstrap/runtime_signatures.py` layout/signature
checks passed at audit time; `bash tools/checkall.sh --merge` passes with the
new runtime tests. Platform-specific (Win64/ASan/TSan) runs remain separate.

## 2. Existing implementations to keep and verify

| Existing implementation | Acceptance to keep |
|---|---|
| [rt_any.c](../../runtime/rt_any.c) numeric comparison, [rt_dict.c](../../runtime/rt_dict.c) keys and [op_a.py](../../src/lower/op_a.py) mixed comparison | `i = 9007199254740993`, `d = 9007199254740992.0`: `i == d`, `i > d`, `d in [i]` are `False, True, False`. Keep reflection, NaN, dynamic tags, containers and hash consistency covered; distinguish seed compatibility via `numeric_protocol` |
| [rt_sort.c](../../runtime/rt_sort.c) `PaSortContext`, path families and shared permutation workspace | Plain/key sort, stable reverse, nested sort and exception cleanup. `[Path("z"), Path("a")]` sorted by identity key gives `a, z`; allocation failure must not silently drop keys |
| [CMakeLists.txt](../../CMakeLists.txt) `pa_runtime_object` depfiles and per-source fortify | In an isolated build directory, changing a private header rebuilds only actual consumers; cover normal, ASan, Debug, Win64 and seed variants. Declared depfiles are not an incremental-build measurement |
| [rt_core.c](../../runtime/rt_core.c) RC page hints and [rt_core_str.c](../../runtime/rt_core_str.c) integer-string cache | [rc_page_hint.py](../../tests/run/rc_page_hint.py); audit M:N and reentrancy before treating any `static` as safe |

### Isolated workers, deep lists and right splits

Weakref nodes belong to the heap selected by `pa_cur_m`, not the OS thread
performing sweep. M0 may collect a parked worker’s heap. The startup path
enables the death hook and publishes None and boolean singletons before
starting workers. Lookup remains borrowed; this does not permit transferring
weakrefs or arbitrary mutable targets between heaps. The resurrection test
[weakref_resurrection_count.py](../../tests/run/weakref_resurrection_count.py)
checks invalidation after final death, including reentrant creation.

BMP hits use acquire loads. Misses and astral lookup/rehash serialize
registration before publication. Leaf registration no longer temporarily
changes the process-wide read-only index mode. Concurrent workers bypass
the boxed-float cache and the mutable string index. Dynamic call sites and
dunder caches are worker-local. These are targeted checks, not a proof of
race freedom for diagnostic counters, third-party extensions or all platforms.

Linux x86-64: `tools/tsan_build.sh` on `runtime_parallel_caches.py` exposed
a race in `str_cp_index_on` before the concurrent-mode bypass. After moving
the bypass, three runs each at `PYADAMAS_VT_M=2,4,8` with isolation enabled
and `TSAN_OPTIONS=halt_on_error=1` completed without reports. TSan instruments
runtime C, not generated assembly. Separate `--asan -O2` runs with leak
detection disabled covered this case, weakref resurrection, both list cases
and `str_rsplit.py`. ASan forces single-worker execution.

Dynamic list equality uses an explicit stack. Identity wins; a repeated active
pair returns false, preserving the intentional cycle policy. Completed sibling
pairs are not cycles. A 128-level equal pair and membership both returned
false before the change and now agree with CPython. The active path scan
uses linear space and can take quadratic time on a single deep chain.

Local `rsplit` probe: Linux x86-64, O2, eight alternating process runs per
binary, median wall time including startup. Splitting `"xy," * 50000` on
`,` 60 times and summing result lengths produced `3000060` in both builds.
The median was 190.55 ms before and 131.85 ms after. This measures a dense
separator workload only; the whitespace algorithm is unchanged.

## 3. Split by responsibility, not by line number

The Path pilot moved the private `PyAdamasPath` layout, magic value, platform
helpers, `path_destroy`, `pa_any_path_str` and `pa_path_*` to
[rt_path.c](../../runtime/rt_path.c). A Path still owns its string; the RC
dispatch table, constructor pinning and exception cleanup are unchanged.
No new external helper is required. The Linux variants, TSan and
[netbench](../../tools/netbench/build_rt.sh) use the CMake parts list. The
Win64 build discovers both sources through its existing runtime glob.

On Linux x86-64 the sorted `nm -g --defined-only` type/name pairs matched
before and after the move (57 for the two units combined, 1,432 for the
runtime object). MinGW object symbols also matched. The full Win64 cross
archive contains both objects; this does not verify execution on Windows.
The core gate covers [mixed datetime and Path](../../tests/run/datetime_pathlib_values.py),
[Unicode text and bytes](../../tests/run/pathlib_nonascii_text.py) and
[recursive globbing](../../tests/run/pathlib_rglob.py). All three also ran
under ASan at O2 with leak detection disabled.

The sorting unit owns Timsort, tuple plans, dynamic key classification,
stable permutations and keyed min/max. The five existing entries are
`pa_list_sort`, `pa_sorted_list`, `pa_list_sort_by_inplace`,
`pa_list_sorted_by` and `pa_minmax_by_keys`. The pool, bitmap invalidation
and list destruction stay in [rt_list.c](../../runtime/rt_list.c).
[rt_list_internal.h](../../runtime/rt_list_internal.h) shares the capacity
rounding allowance and the bit-preserving float decoder, not mutable state.

A plain merge borrows a buffer once through `list_buf_grow` on a zeroed
scalar workspace with no RC header. It must not grow that workspace again.
`list_destroy` returns the actual rounded capacity. Comparisons that can run
user code continue to borrow the permutation owner’s temp-stack-backed
scratch. There is no new RC allocation while a plain sort holds a data pointer.

The Linux runtime retained all 1,432 global type/name pairs. The MinGW
relocatable link retained all 91 pairs after coalescing COFF reference slots.
[sort_merge_workspace.py](../../tests/run/sort_merge_workspace.py) covers
the 64-element merge threshold and 8 KiB pool boundary. This case,
[tuple_list_sort.py](../../tests/run/tuple_list_sort.py), nested comparisons,
Path keys and parallel sorting matched their expected output under O2 ASan
with leak detection disabled. The parallel case also passed runtime TSan at
M=2,4,8. `CodegenTests.test_sort_workspace_failure` checks both mutation
and copy entry points with an injected allocation failure.

The list split keeps the pool and final release of text arenas in the storage
unit. Only the reduction unit defines the CPU flags and their constructor.
The five list units together retained the original 67 Linux global type/name
pairs and 86 MinGW pairs after relocatable linking. The complete Linux runtime
still has 1,432 pairs. The full Win64 cross archive includes all five units.

[list_reduce_boundaries.py](../../tests/run/list_reduce_boundaries.py) checks
signed min/max and sum with a start value across four-lane boundaries. It
passed with default dispatch and with `PYADAMAS_AVX2=0` and `PYADAMAS_AVX512=0`.
O2 ASan output matched expectations for this case, compensated float sum,
strict and starred zip, enumerate starts, multibyte builders, deep equality
and cycles (leak detection disabled).

### Ownership map

The split follows state and resource lifetimes. The last column explains why
related operations are still together. New units use existing ABI entries;
private headers carry shared layouts and stateless helpers, not mutable caches.

| Owner | Separate units | Boundary |
|---|---|---|
| [rt_str.c](../../runtime/rt_str.c) | [rt_str_repr.c](../../runtime/rt_str_repr.c), [rt_str_codec.c](../../runtime/rt_str_codec.c), [rt_str_numconv.c](../../runtime/rt_str_numconv.c), [rt_str_methods.c](../../runtime/rt_str_methods.c), [rt_str_bytes.c](../../runtime/rt_str_bytes.c) | Text arenas, basic operations and search; codepoint indexing stays with method dispatch. |
| [rt_json.c](../../runtime/rt_json.c) | [rt_json_parser.c](../../runtime/rt_json_parser.c), [rt_json_writer.c](../../runtime/rt_json_writer.c) | Dynamic access and conversion. The parser owns token positions; formatting options and sorting state belong to the writer. |
| [rt_dict.c](../../runtime/rt_dict.c) | [rt_dict_str.c](../../runtime/rt_dict_str.c), [rt_dict_set.c](../../runtime/rt_dict_set.c) | Order, growth, hash and equality. Specialized string probes share row encoding with generic storage. |
| [rt_any.c](../../runtime/rt_any.c) | [rt_any_types.c](../../runtime/rt_any_types.c) | Numeric decoding, comparison and float caches. Type predicates and dynamic ownership share one tag contract. |
| [rt_class.c](../../runtime/rt_class.c) | [rt_class_guard.c](../../runtime/rt_class_guard.c), [rt_class_container.c](../../runtime/rt_class_container.c) | Metadata, attributes and MRO, separate from annotation checks and dynamic collection access. |
| [rt_dyn.c](../../runtime/rt_dyn.c) | [rt_dyn_bound.c](../../runtime/rt_dyn_bound.c) | Lookup caches and invocation. Bound-method trampolines adapt the calling convention. |
| [rt_os.c](../../runtime/rt_os.c) | [rt_os_path.c](../../runtime/rt_os_path.c), [rt_os_system.c](../../runtime/rt_os_system.c) | Filesystem operations, descriptors and traversal. Path strings and process services are independent of Path objects. |
| [rt_subprocess.c](../../runtime/rt_subprocess.c) | [rt_subprocess_posix.c](../../runtime/rt_subprocess_posix.c), [rt_subprocess_win.c](../../runtime/rt_subprocess_win.c) | Result ownership and pipe accessors. Only one backend defines process creation, waiting and communication on each target. |
| [rt_net.c](../../runtime/rt_net.c) | [rt_net_win.c](../../runtime/rt_net_win.c) | POSIX descriptors, prefetch and send buffers stay with their park/resume logic. Winsock owns its own initialization and tracking. |
| [rt_vthread.c](../../runtime/rt_vthread.c) | [rt_vthread_switch.c](../../runtime/rt_vthread_switch.c) | Scheduling, blocked channels and intrusive wait queues share one owner. Register offsets are checked beside the switch assembly. |
| [rt_re.c](../../runtime/rt_re.c) | [rt_re_match.c](../../runtime/rt_re_match.c) | Compilation and cache misses share program analysis and destruction. One cursor owns the lease across callbacks. Match objects own copied captures and names. |
| [rt_async.c](../../runtime/rt_async.c) | [rt_async_await.c](../../runtime/rt_async_await.c), [rt_async_timer.c](../../runtime/rt_async_timer.c) | One process-wide root set and scheduler. Awaitable lifetime and gather move together; timer expiry and timeout cancellation share the timer implementation. |
| [rt_core.c](../../runtime/rt_core.c) | [rt_core_weakref.c](../../runtime/rt_core_weakref.c), [rt_core_str.c](../../runtime/rt_core_str.c), [rt_core_print.c](../../runtime/rt_core_print.c), [rt_core_gc_stats.c](../../runtime/rt_core_gc_stats.c), [rt_core_unknown.c](../../runtime/rt_core_unknown.c) | Allocation, slabs and the inline RC index update share bitmap, generation and TLS state. Cross-M pending frees drain on allocation and shutdown. Weakref nodes still belong to the selected heap. |
| [rt_exc.c](../../runtime/rt_exc.c) | None | Active handlers, exception roots, unwinding and shutdown cleanup use the same private state. Keep nonlocal jumps under the existing fortify exception. |

`format_double` now lives alongside `pa_str_from_f64` rather than in the event
loop. String and byte dispatch share one line-break rule but retain separate
length conventions. JSON parser and writer share descriptor scanning, depth
checks and buffer growth; the writer alone owns formatting options.

The five files above the advisory threshold are core (2,527), regex (2,062),
vthread (1,800), POSIX network (1,530) and exceptions (1,206). Splitting
them further would require explicit interfaces for their shared state.

### Internal interfaces

[rt_internal.h](../../runtime/rt_internal.h) remains the aggregate entry used by ABI probes and the
Win64 precompiled header. Narrow consumers can include a single interface:
the closure allocator uses [rt_api_memory.h](../../runtime/rt_api_memory.h), and the Win64
return bridge uses [rt_api_values.h](../../runtime/rt_api_values.h).

[rt_api_platform.h](../../runtime/rt_api_platform.h) supplies system shims. [rt_api_layout.h](../../runtime/rt_api_layout.h)
owns shared object layouts and the offsets used by generated code. Memory
uses the value tag predicates; [rt_api_containers.h](../../runtime/rt_api_containers.h) uses the
RC and temporary-root checks for borrowed strings. The other interfaces
depend only on layout: [rt_api_unwind.h](../../runtime/rt_api_unwind.h), [rt_api_concurrency.h](../../runtime/rt_api_concurrency.h), [rt_api_text.h](../../runtime/rt_api_text.h), [rt_api_stdlib.h](../../runtime/rt_api_stdlib.h).
The build suite compiles every interface separately with inline and external
RC calls, so accidental dependencies on aggregate include order fail early.

### Integrated validation

The worktree snapshot uses `bash tests/check_size.sh --runtime-sizes`. Compare
the pre-split and integrated builds with `nm -g --defined-only` by type and
name, preserving multiplicity. The Linux object retained 1,432 definitions,
the Win64 cross archive retained 1,454 excluding linker `.refptr.*` slots,
and the compiler probe returned the same 1,039 signatures. Win64 was not
executed on Windows.

On Linux, 88 targeted programs matched checked-in output at both O0 and O2,
including process pipes, dynamic dispatch, timers, nested unwinding and
UTF-8 boundaries. Twenty O2 ASan cases ran with leak detection disabled.
The TSan-instrumented runtime ran `runtime_parallel_caches.py` under isolated
workers with M=2,4,8. These checks supplement rather than replace the gate.

Network spot check: `tools/netbench/gate.py --runs 5 --ms 1,4 --only stream-4KB`
linked identical assembly with the two complete runtime objects. Ratios are
the paired medians, not a general performance claim. The scaling criterion
did not apply because baseline scaling was below 1.25x.

| Workers | Baseline median (ms) | Candidate median (ms) | Paired ratio |
|---:|---:|---:|---:|
| 1 | 21.90 | 21.98 | 1.00x |
| 4 | 30.01 | 27.85 | 1.05x |

### Path and list unit sizes

| Current file | Lines | Responsibility |
|---|---:|---|
| [rt_datetime.c](../../runtime/rt_datetime.c) | 403 | Pilot complete: date, datetime and timedelta only |
| [rt_path.c](../../runtime/rt_path.c) | 986 | Pilot complete: path operations and platform adapters |
| [rt_list.c](../../runtime/rt_list.c) | 1,173 | Storage, buffer pools, mutation, RC and GC release |
| [rt_list_text.c](../../runtime/rt_list_text.c) | 182 | String vectors, arena growth and byte builders |
| [rt_list_iter.c](../../runtime/rt_list_iter.c) | 263 | Materialized zip/enumerate, strict checks and runtime self-tests |
| [rt_list_reduce.c](../../runtime/rt_list_reduce.c) | 179 | CPU dispatch, bit operations, integer reductions and compensated float sum |
| [rt_list_compare.c](../../runtime/rt_list_compare.c) | 216 | Dynamic and typed equality, membership, index and count |
| [rt_sort.c](../../runtime/rt_sort.c) | 690 | Complete: sort plans, comparators, stable permutation and keyed min/max |

### Execution constraints

1. For each batch list exported symbols, private state, ownership, exception
   cleanup and platform compile conditions. Use separate C translation units;
   update the Linux manifest, Windows glob,
   [TSan manifest reader](../../tools/tsan_build.sh) and
   [Win64 script](../../tools/build_win64_rt.sh). Preserve
   [RC external symbols](../../runtime/rt_rc.c) and private-header duties; do
   not copy pools or caches.
2. Pure moves do not change `pa_*` ABI, RC header, kind/op numbers, slot or
   field offsets, or destructor/GC release order. Memory layout, RC/GC, index
   and allocator changes need targeted ASan verification; concurrency items
   need M>1 and reentrancy checks separately.
3. Run relevant cases and O0/O2 differential tests per
   [testing](../development/testing.md), and `--merge` before merge; platform
   changes get separate Win64 acceptance. Exit criterion: one decision source
   per semantic rule, clear module-state owner and independently checkable
   boundaries; fewer lines is not correctness.

Compatibility differences remain documented separately in
[compatibility](../reference/compatibility.md); concurrency contracts are in
[M:N concurrency](mn-concurrency.md).
