# Target Platforms

PyAdamas supports two fully implemented targets, `x86_64-sysv` (Linux) and
`x86_64-win64` (native Windows / MinGW-w64), plus an experimental
`aarch64-linux` target. Win64 supports native builds and execution,
cross-compiled `.exe` output, M>1 concurrency, networking, and virtual threads.

## Support matrix

| Capability | `x86_64-sysv` (Linux) | `x86_64-win64` (Windows) |
|---|---|---|
| Code generation (calling convention / shadow space / register pools) | Yes | Yes (`--target=win64`; native Windows builds default to it) |
| `asm` output | ELF as | COFF as |
| `build -c/--compile-only` | ELF `.o` | COFF `.o` |
| Executable linking | ELF | PE32+ (links `rt_win64_full.a`) |
| Runtime (containers / classes / exceptions / generators / JSON / regex / stdlib) | Yes | Yes (full runtime static library + `runtime/win_shim/`) |
| Zero-cost exceptions / CFI / traceback | Yes (Itanium LSDA + custom personality) | setjmp fallback (`gnu_cfi=0`); uncaught backtrace CFA via SEH `_Unwind_Backtrace` |
| M:N concurrency / vthread / net | Yes | Yes (`PA_MT_TLS` native TLS; M=1 default, M>1 per-M heap without GIL; net on Winsock2) |
| Generated-code ASan (`--asan`) | Yes | No (`TargetSpec` `asan_ok=0`) |
| Linux -> Win64 cross-compilation | - | Yes (requires MinGW-w64; cross runtime needs a toolchain with native TLS support) |

## Building and verifying on Windows (`x86_64`)

Requirements: CMake 3.28+, Ninja, MinGW-w64 GCC, Python 3.10+ (the native
`--win64` gate and unit tests need 3.14+; see
[testing.md](../development/testing.md)). CI uses the MSYS2 UCRT64 toolchain.

```powershell
cmake -S . -B build/win -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build/win -j 4
.\build\win\pyadamas.exe --version
ctest --test-dir build/win --no-tests=error --output-on-failure
python tools/win_smoke.py build/win/pyadamas.exe
python bootstrap/verify_win64.py build/win --cc (Get-Command gcc.exe).Source
```

- Build outputs include `pyadamas.exe`, the minimal runtime `rt_win_min.o`, the
  full runtime `rt_win64_full.a`, and `rt_win64_seed.a` for pre-TLS seed
  transitions.
- Native Windows CTest registers runtime tests, `pyadamas_compiler_smoke`,
  `pyadamas_value_and_handoff`, and `pyadamas_register_liveness`.
- `bootstrap/verify_win64.py` uses the current compiler as stage1, generates
  stage2/stage3 in a fresh directory, requires 22 units with zero cache hits per
  generation, and checks that objects and PE digests match across generations;
  it writes `build/win/bootstrap/win64-fixedpoint.json`.
- `tools/win_smoke.py` covers `-O0/-O2` builds, arguments/exit codes, UTF-8 paths
  and newlines, and behavior cases compared byte-for-byte against `expect` or
  CPython.

## Using `--target=win64`

```bash
# Emit assembly only (COFF as)
pyadamas asm --target=win64 foo.py > foo.s
x86_64-w64-mingw32-as -o foo.obj foo.s

# Compile to an object file only (COFF)
pyadamas build --target=win64 -c foo.py -o foo.obj

# Link a PE32+ .exe directly (needs rt_win64_full.a; runnable on Linux with wine)
pyadamas build --target=win64 foo.py -o foo.exe

# Point at a cross toolchain not on PATH
PYADAMAS_CROSS_CC=/path/to/x86_64-w64-mingw32-gcc pyadamas build --target=win64 -c foo.py -o foo.obj
```

- Toolchain/runtime environment variables: `PYADAMAS_CROSS_CC` (gcc for a
  non-default target), `PYADAMAS_WIN64_AS`, `PYADAMAS_WIN64_RT` (full runtime
  static library path, also accepts `PYADAMAS_WIN64_RT_A`). When unset, the
  compiler searches for `rt_win64_full.a` / `win64/rt_win64_full.a` next to the
  compiler, in parent directories, `lib/pyadamas`, `share/pyadamas/lib`, and the
  current directory, falling back to `rt_win_min.o`.
- A missing runtime object produces an explicit link error; no fake output is
  produced silently.
- To cross-build the runtime on Linux:
  `cmake --build build/native --target pyadamas_rt_win64`, then run
  `PYADAMAS_BIN=build/native/pyadamas PYADAMAS_WIN64_RT=build/native/rt_win64_full.a bash tools/check_win64_target.sh`
  for asm/`build -c`/link/PE checks (steps requiring MinGW or wine are skipped
  when unavailable). This check is not part of the local `gate.py`/`checkall.sh`
  chain; CI runs it in the `cross-win64` job.

## Known boundaries

- **Exceptions**: zero-cost exceptions are emitted only for `gnu_cfi` targets;
  Win64 uses the setjmp fallback, with SEH unwinding used for uncaught backtrace
  CFA queries.
- **ASan**: `--asan` applies to SysV targets only; on Windows the available
  memory diagnostic switch is `PYADAMAS_CANARY` (no mmap guard page).
- **`cimport` LLP64 boundary**: `cdecl` emits `long`/`unsigned long` at the
  target ABI width (LP64: 8 bytes; LLP64: `int32`/`uint32`). Portable `.cpya`
  files should spell `int32`/`uint32` explicitly; fixed-width types are
  unaffected.
- **Test coverage**: some POSIX-only / LP64 / symlink / OpenBLAS / libcurl cases
  are skipped or tagged in the Win64 corpus. See
  [testing.md](../development/testing.md) for the current Win64 gate results and
  skip reasons.
