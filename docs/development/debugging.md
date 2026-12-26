# Debugging Memory Issues

`--asan` recompiles only `runtime/*.c` into an instrumented runtime; generated assembly is not instrumented at all. Bugs such as masked-vectorizer out-of-bounds writes or reads from the wrong slot therefore pass silently under ASan. The allocator debug switches described here catch heap out-of-bounds writes in ordinary test runs with zero instrumentation. Both switches are off by default, and when they are off the runtime object is byte-identical to the build without them (see "Why the default is zero-cost"), so behavior and performance are unchanged.

Related documents: [testing.md](testing.md) for gate tiers and ASan usage in the gate workflow, [development.md](development.md) for the compiler CLI debugging overview, [../design/runtime.md](../design/runtime.md) for object layout and RC/GC paths, and [../design/gc.md](../design/gc.md) for root registration and conservative mode.

## Current driver status

The runtime-side debug allocator and `PYADAMAS_CANARY`/`PYADAMAS_GUARD` are still present: `rt_allocdbg.o` is built by the CMake target `pyadamas_rt_debug`. However, the self-host driver (`src/driver/cli.py`) currently recognizes only `PYADAMAS_RT_O` and `PYADAMAS_RT_ASAN_O` and does not automatically switch to the debug runtime based on these two environment variables (that was behavior of the removed C++ driver `cpp-final:src/driver/build.cpp`). When using the switches manually, point `PYADAMAS_RT_O` at `rt_allocdbg.o` (see "Usage"). `tests/run_tests.sh` and `tests/memdebug/run_demo.sh` build `rt_allocdbg.o` on demand, but automatic selection is not wired into the self-host driver.

## Usage

```bash
# Build the debug runtime on demand (not part of the default build):
cmake --build build/native --target pyadamas_rt_debug

# Tail canary: 32-byte guard band after the object, checked on free
PYADAMAS_RT_O=build/native/rt_allocdbg.o PYADAMAS_CANARY=1 \
    build/native/pyadamas run tests/run/520_alloc_churn.py

# Canary plus header-word check (detects stomped size/kind)
PYADAMAS_RT_O=build/native/rt_allocdbg.o PYADAMAS_CANARY=2 ...

# Guard page: per-object mmap with a PROT_NONE page right after the object
PYADAMAS_RT_O=build/native/rt_allocdbg.o PYADAMAS_GUARD=1 ...

# Legacy full suite (canary overhead is small, so the full suite is feasible; GUARD is for subsets)
PYADAMAS_RT_O=build/native/rt_allocdbg.o PYADAMAS_TEST_JOBS=16 PYADAMAS_CANARY=1 \
    bash tests/run_tests.sh build/native build/native/pyadamas
PYADAMAS_RT_O=build/native/rt_allocdbg.o PYADAMAS_TEST_FILTER='[0-2]*' PYADAMAS_TEST_JOBS=16 PYADAMAS_GUARD=1 \
    bash tests/run_tests.sh build/native build/native/pyadamas
```

Environment variables are read at compile (link) time: the old C++ driver used them to link `rt_allocdbg.o` (the allocator-debug runtime) instead of `rt.o`; the program then reads them again at run time to choose canary/guard mode. On POSIX the mode is cached per thread, so the environment is read once per thread. The self-host driver currently has no automatic selection step, so specify `rt_allocdbg.o` explicitly with `PYADAMAS_RT_O` as shown above.

The debug runtime is no longer part of the default build: first run `cmake --build <build-dir> --target pyadamas_rt_debug`. `tests/run_tests.sh` builds the target on demand when `PYADAMAS_CANARY` or `PYADAMAS_GUARD` is non-empty, but because the self-host driver does not select the debug runtime automatically, `PYADAMAS_RT_O` must still point at `<build-dir>/rt_allocdbg.o`.

Demo (shipped in the repository; runs all three modes):

```bash
PYADAMAS_RT_O=build/native/rt_allocdbg.o bash tests/memdebug/run_demo.sh
```

`run_demo.sh` uses `build/native/pyadamas` by default and builds `pyadamas_rt_debug` on demand when its build directory has a CMake cache.

## Modes

On POSIX, `PYADAMAS_GUARD` non-empty and not `0` selects guard mode; otherwise `PYADAMAS_CANARY` non-empty and not `0` selects canary mode (`2` enables the header check, any other non-zero value selects mode 1); empty or `0` disables the debug allocator. On Windows only canary mode is available (no mmap guard page); see [targets.md](../reference/targets.md).

### Tail canary (`PYADAMAS_CANARY=1` or `2`)

- Each `rc_alloc*` object gets a 32-byte guard band after the payload: the first 16 bytes are fixed to `0xC5`, and the next 16 bytes store the allocation-time `size`/`kind` in mode 2.
- On free (RC drop to zero, GC sweep, orphan blocks, and pool/cache fallback release all go through `pa_dbg_free`), the band is checked byte by byte; any modification panics. The panic reports `kind`, `size`, the byte offset within the guard band, and the expected and actual bytes, with ASCII fields such as `kind=0 size=104 offset=0 expected=0xc5 actual=0x5a` (the runtime currently formats the surrounding message text in Chinese).
- `kind` is a `PYADAMAS_RC_*` value (0=str, 1=list, 2=obj, 4=dict, 5=instance, ...), `size` is the payload byte count, and the offset is the byte index within the guard band.
- Mode 2 additionally checks the header word: `size`/`kind` match the values recorded at allocation, and `rc` is not the immortal sentinel; a stomped header word is reported on free.
- **Checked only on free**: after an out-of-bounds write and before the object is freed, the program is not interrupted (and the heap outside the canary is not protected; the demo relies on the panic on free). If an object is never freed before process exit, the write is not detected (module-level slots are freed at exit, so this is usually fine).

### Guard page (`PYADAMAS_GUARD=1`)

- Each object gets its own `mmap` of data pages followed immediately by a `PROT_NONE` page; the payload tail sits at the end of the data pages, so an out-of-bounds write hits the guard page and raises SIGSEGV immediately (earlier and more precise than the canary).
- Freed with `munmap` through the same free hook; all RC/GC paths share it.
- Cost: at least 2 pages (8 KiB) per object plus an mmap/mprotect/munmap syscall; memory and time overhead are both large (suitable only for small-scale tests or reproduction). See "Measured baseline".
- Known limitation: the payload start remains 16-byte aligned, so there can be up to 15 bytes of tail slack between the object end and the guard page; only writes that are large enough or far enough hit the page. Use canary mode to catch the exact first out-of-bounds byte.

## Coverage

All objects go through the single allocator `rc_alloc_core` in `runtime/rt_core.c` (`rc_alloc` / `rc_alloc_ex` / `rc_alloc_untracked` / `rc_alloc_untracked_ex` are just different entry points), so one hook covers all of them:

| Object | Entry point |
|---|---|
| str / bytes (including SSO short strings) | `str_alloc_raw` -> `rc_alloc` |
| list / tuple (including small lists with inline buffers) | `pa_list_new*` -> `rc_alloc_ex` |
| dict / set | `pa_dict_new` / `set_from_list` -> `rc_alloc(_ex)` |
| class instances / closures / range / struct | generated code `ObjNew` / `ClosureNew` etc. -> `rc_alloc` |
| generator frames / coroutines / await objects | `rt_gen.c` / `rt_async.c` -> `rc_alloc` |
| exception values / exception classes | `rt_exc.c` -> `rc_alloc` |
| big (limbs inline in the block) | `rt_big.c` -> `rc_alloc_ex` |
| CPython bridge float boxes / dynamic JSON null/bool boxes | `rc_alloc` (small leaf objects) |
| container secondary malloc buffers (list->data, dict->entries/order/index) | **not covered** (plain malloc, not through the RC allocator) |
| generated-code stack / frame inline slots / static literals | **not covered** (not on the heap) |

Note: when `--asan` and canary/guard are both given, **ASan wins** (links `rt_asan.o`); the allocator rewrite and ASan instrumentation are mutually exclusive, so do not enable both.

## Why the default is zero-cost

- Debug code exists only in `rt_allocdbg.o`, compiled with `-DPYADAMAS_ALLOC_DEBUG=1`; in the default `rt.o` the hook macros expand to the byte-identical `malloc(sizeof(PyAdamasRc) + size)` / `free(h)`.
- Verification method (measured on this repository):
  - **Runtime object byte-identical**: in a clean worktree, the default `rt.o` built with the patch and the `rt.o` rebuilt after reverting `runtime/rt_core.c` compare byte-for-byte with `cmp` (the same holds for a single object built with `cc -O2 ... rt_core.c`).
  - **Performance**: `tools/checkall.sh --perf` (an older 12-benchmark gate tier, not part of the current gate; see [testing.md](testing.md)) passed on the patched build (warn=0 fail=0, deviations within +/-0.6% and attributable to acquisition noise).
  - **Generated programs byte-identical**: from the **same repository path**, the pre-change compiler binary and the post-change compiler each built 12 benchmarks with `build --rebuild -O2`, and all artifact pairs compared identical with `cmp`; this is stronger than "same instruction count" (identical machine code necessarily has identical instruction counts). The comparison must use the same path: generated programs embed the source file's absolute path (for debug info and backtraces), so building the same code in another directory differs by a few bytes; that is not a code difference (measured differences across worktree paths were entirely path strings).
  - Direct `perf stat -e instructions:u` shows about +/-0.1% run-to-run jitter for the same code (ASLR changes heap addresses, so malloc/branches take different paths), so "identical item by item" is established by **binary identity**; the 12 measured deltas are within that jitter (see "Measured baseline").
- A runtime `if (canary_on)` would add a branch on every allocation/free and could not reach "identical item by item", which is why the runtime object is selected at link time.

## Measured baseline

Environment: `-O2 --rebuild`, `perf stat -e instructions:u`, pinned to a core, minimum of 3 rounds (the same methodology as the 12 benchmarks in `bench/compare`).

| Benchmark | Before | After (default off) | Generated program |
|---|---:|---:|---|
| binary_trees | 4,725,477 | 4,722,439 | byte-identical |
| collatz | 81,504,558 | 81,504,564 | byte-identical |
| fannkuch | 34,927,047 | 34,927,049 | byte-identical |
| fasta | 5,956,376 | 5,956,375 | byte-identical |
| fib | 130,640,168 | 130,640,176 | byte-identical |
| mandelbrot | 44,080,496 | 44,080,498 | byte-identical |
| matmul | 10,127,390 | 10,127,392 | byte-identical |
| nbody | 109,040,711 | 109,040,721 | byte-identical |
| nqueens | 339,789,090 | 339,789,123 | byte-identical |
| sieve | 19,631,899 | 19,631,900 | byte-identical |
| spectral_norm | 94,638,028 | 94,638,034 | byte-identical |
| wordfreq | 251,337,105 | 251,337,138 | byte-identical |

Note: the +/-0.1% difference between two `perf` acquisitions is measurement noise (repeating the same binary also varies); identical artifact binaries are the hard evidence for zero overhead.

Legacy `tests/run_tests.sh` suite baseline (422 cases at measurement time, clean worktree, same machine, `PYADAMAS_TEST_JOBS=16`; the current gate corpus is larger):

| Mode | Scope | Result | Time | Peak RSS |
|---|---|---|---|---|
| default | full | 422 cases passed, 0 failed | 1:00 | 128 MB |
| `PYADAMAS_CANARY=1` | full | 422 cases passed, 0 failed | 1:05 | 140 MB |
| default | `[0-2]*` subset | 192 cases passed | 0:27 | 127 MB |
| `PYADAMAS_GUARD=1` | `[0-2]*` subset | 192 cases passed | 1:09 | 1.72 GB |

- Full canary mode is only about 8% slower and uses +9% memory compared with the default: each object has a 32-byte guard band.
- Guard mode uses 2 pages plus mmap/mprotect/munmap per object: about **2.6x the time and 13x the peak memory** -- suitable only for subsets or reproduction, do not enable it for full runs.
- The full `PYADAMAS_CANARY=1` run includes `tests/run/520_alloc_churn.py` (a dedicated allocation/free churn case) to confirm that the debug runtime has no false positives.
- ASan cross-check: `PYADAMAS_TEST_FILTER='520_*' PYADAMAS_TEST_ASAN=1` passes (the debug runtime itself is not ASan-instrumented; the two are not combined).
- Performance gate: `tools/checkall.sh --perf` (committed tool, 12-benchmark instruction counts) passed on a clean build of the patched compiler with warn=0 fail=0 (maximum deviation -0.57%, all others <=0.02%, within baseline acquisition noise).

## Demo: proof that out-of-bounds writes are caught

Four files under `tests/memdebug/` (**not part of the regular suite**):

- `oob.c`: `pa_memdbg_stomp(char* p, long off, long n)` writes `n` bytes of `0x5A` starting at `p+off` (deliberately out of bounds);
- `memdbg.cpya`: a `cimport` declaration that hands the `str` character pointer to C (Python code has no legal way to go out of bounds, so the demo borrows `cimport`);
- `demo.py`: builds a heap string with `len=63` (payload=104 bytes; `data[63]` is the trailing NUL, and **`data[64]` is exactly the first byte after the object**), and writes 8 bytes (stomps the canary) or 40 bytes (crosses the guard slack and hits the guard page) depending on the mode;
- `run_demo.sh`: three-stage verification script.

Measured output of `PYADAMAS_RT_O=build/native/rt_allocdbg.o bash tests/memdebug/run_demo.sh` (status lines translated; the canary panic is shown by its ASCII fields):

```
=== 1) default (both switches off): out-of-bounds write is a blind spot ===
exit=0 (the out-of-bounds write is not trapped; whether it corrupts anything depends on heap layout)

=== 2) PYADAMAS_CANARY=1: tail canary checked on free ===
pyadamas: runtime error: canary ...: kind=0 size=104 offset=0 expected=0xc5 actual=0x5a
len 63
still alive after oob write
first chars AAA
exit=1
CANARY OK: out-of-bounds write caught

=== 3) PYADAMAS_GUARD=1: PROT_NONE page immediately after object tail ===
exit=139 (139 = SIGSEGV, out-of-bounds write traps immediately)
GUARD OK: out-of-bounds write caught
```

## Implementation

| Location | Contents |
|---|---|
| Top `PYADAMAS_ALLOC_DEBUG` section of `runtime/rt_core.c` | canary/guard allocator and free-time checks; `PA_DBG_MALLOC` / `PA_DBG_FREE` / `PA_DBG_HEAD_INIT` hook macros |
| `rc_alloc_core`, `rc_leaf_free`, and the `*_pool_put` functions in `runtime/rt_core.c`; `pa_rc_dec_slow` in `runtime/rt_rc.c`; `gc_free_body` / `gc_free_body_fast_exit` in `runtime/rt_gc.c` | allocation and **all** release paths connect to the hooks; debug builds bypass pools and free directly |
| `pyadamas_rt_debug` target in `CMakeLists.txt` | recompiles the runtime with `-DPYADAMAS_ALLOC_DEBUG=1 -O2 -g` and combines it into `rt_allocdbg.o`; `PYADAMAS_RT_VARIANTS_ALL=ON` adds both variants to the default build |
| `pyadamas_rt_asan` target in `CMakeLists.txt` | recompiles the runtime with `-fsanitize=address` at `-O1 -g` and combines it into `rt_asan.o` (built on demand, not part of the default build) |
| `src/driver/cli.py` (self-host driver) | selects the runtime object only by `PYADAMAS_RT_O` / `PYADAMAS_RT_ASAN_O`; automatic switching based on `PYADAMAS_CANARY`/`PYADAMAS_GUARD` (behavior of the old C++ driver `cpp-final:src/driver/build.cpp`) is **not implemented**; point `PYADAMAS_RT_O` at `rt_allocdbg.o` manually |

## Case study: conservative GC heap-use-after-free

Under `PYADAMAS_GC_CONSERVATIVE=1`, `tests/run/161_gc_conservative_equiv.py` segfaulted. ASan produced this stack (line numbers omitted; `gc_free_body` and `gc_collect` live in `runtime/rt_gc.c` today):

```
READ of size 8 (heap-use-after-free)
  #0 pa_rc_inc_fast            runtime/rt_internal.h
  #1 pa_any_from_f64           runtime/rt_any.c
  #2 pyadamas_fn_4churn_4      tests/run/161_gc_conservative_equiv.py:38

freed by:
  #0 free
  #1 gc_free_body              runtime/rt_gc.c
  #2 gc_collect                runtime/rt_gc.c
  #3 rc_alloc_core             runtime/rt_core.c
  #4 pa_list_new               runtime/rt_list.c
```

That is, an allocation-triggered `gc_collect` collected an object that was immediately incremented by `pa_any_from_f64`.

Initial investigation: the runtime **does** scan registers (`gc_scan_registers` uses `_setjmp` to scan the `jmp_buf`; see `runtime/rt_gc.c`), and conservative mode also falls back to whole-frame scanning (when `f->scan_mask && !gc_conservative` is false, the whole frame is scanned). So the cause was not simply "registers are not scanned"; the more likely causes were:

- the conservative scan's **root set** did not match the actually live references (for example, an intermediate object was held only by a container under construction, and the construction order made it invisible at the scan point);
- or `gc_collect` triggered inside `rc_alloc_core` treated the object currently being allocated as unreachable because it had not yet been linked into the heap chain/index.

Suggested next steps at the time: print the freed object's kind/address in `gc_free_body` and compare it with the pointer in `pa_any_from_f64` to confirm whether the same object's RC header was being treated as a float box; then move the `gc_collect` trigger out of `rc_alloc_core` to after allocation completes and the object is linked, and check whether the crash disappears (the smallest suspicious point).

Status: **fixed**. Conservative mode remains opt-in (off by default), and both modes now produce the same output.

### Root cause and fix

**Root cause**: the constant float-box cache (`any_fcache[256]`) in `runtime/rt_any.c` is a reference held by a static global, but it was not registered in the GC root table. The default mode sweeps by RC, so boxes with `rc >= 1` are not collected; `PYADAMAS_GC_CONSERVATIVE=1` performs full reachability (ignoring RC), so a box held only by this static array was unreachable from the root set, was swept by `gc_collect`, and the next hit on the same slot called `pa_rc_inc` on a freed block. This explains why only conservative mode failed.

ASan showed it on both sides: the free point `gc_free_body <- gc_collect <- rc_alloc_core <- pa_list_new`, and the allocation point `any_float_box <- pa_any_from_f64` (the `previously allocated by` section).

**Fix**: register the **addresses** of the 256 slots as roots, following the same approach as `exc_root_slots` in `rt_exc.c`:

```c
static void* any_fcache_roots[ANY_FLOAT_CACHE_SLOTS];
static void any_fcache_roots_ensure(void) { ... pa_gc_add_roots(any_fcache_roots, N); }
```

Registration happens in `any_float_box()` (only once, on the first boxing): the hit path is hot and pays nothing, and before a hit there must have been a boxing, so the roots are already registered.

**Verification** (measured at fix time; current gate commands are in [testing.md](testing.md)):

- `PYADAMAS_GC_CONSERVATIVE=1` with `--asan` on case 161: rc=0, output byte-identical to the default mode (`900060`);
- the regression script `tests/gc_conservative.sh` runs case 161 in default and conservative modes and requires both to match the expected output and each other, so the failure cannot silently return;
- default mode was unaffected: generated assembly (`-O2`) for three benchmarks was byte-identical to master; the legacy suite passed 497/0; difftest 467/0; check_size passed; CTest 9/9.

Lesson: anywhere in the runtime that a static array or global cache holds heap objects must call `pa_gc_add_roots`. Registered roots include `exc_root_slots` (`runtime/rt_exc.c`) and `any_fcache_roots`; follow the same pattern when adding a cache.
