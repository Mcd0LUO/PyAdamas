# Cross-platform layer: one target selection drives the whole build chain

> Status: target facts, request-scoped tools, assembler-sensitive object keys
> and Win64 incremental builds are implemented. The target describes a
> runtime profile, not proof of an installed or runnable artifact.

## 1. Status and evidence

| Finding | Status | Evidence |
|---|---|---|
| Win64 cross builds rebuilt every runtime object when any header changed | Fixed | [CMakeLists.txt](../../CMakeLists.txt) `pa_runtime_object`/`pa_runtime_parts`/`pa_win64_cross_runtime` emit one rule per C input with `-MMD -MF ... -MQ ...`, `DEPFILE`, the job pool and launcher; [build_win64_rt.sh](../../tools/build_win64_rt.sh) tracks per-object `.d` files, rebuilds PCH only when its depfile is stale, keys `compiler.key`, and archives the explicit `objs` array instead of `OBJ_DIR/*.o` |
| Module cache key included link-only variables and missed target-specific assembler choices | Fixed | [mod.py](../../src/driver/mod.py) `cli_mod_compile` adds only the assembler selected for the current target (`spec.as_env`/`spec.as_default` or target C compiler) and drops `AS`, `CC`, `CC_FLAGS`, `CROSS_CC`, `WIN64_AS`, `WIN64_RT`; `cli_compiler_stamp` includes the `boxed-optionals` layout tag |
| Target and host policy | Implemented | [TargetFacts](../../src/shared/facts.py) separates C long width, OS constants, scalar runtime and zero-cost exceptions. |
| Target selection | Implemented | [Request binding](../../src/driver/win.py) rejects empty or invalid explicit names and normalizes supported aliases. |
| Artifact capabilities | Profile implemented | Scalar ARM and full x86 policies are distinct. Minimal Windows artifacts remain link-time constrained. |

Verification: Linux -> Win64 produced eight COFF assembly samples, three
compile-only objects and a PE32+ executable; all 15 Wine runs matched.
AArch64 pure emission passed, but cross GCC and QEMU were not installed.

## 2. Why Win64 cross builds came first

[CMakeLists.txt](../../CMakeLists.txt) already generated depfiles per object
for regular Linux and native Windows builds. For Linux cross builds of Win64,
the outer rule only watched the whole archive, and
[build_win64_rt.sh](../../tools/build_win64_rt.sh) rebuilt the PCH on every
entry and used the newest header (`NEWEST_H`) to judge all objects stale. Even
a private header used by one unit rebuilt all 48 C inputs. Measured dependency
scope on Linux x86_64 (Clang `-MM`, deduplicated per object):

| Edited header | Actual transitive consumers | Candidates in the old script |
|---|---:|---:|
| [rt_tempstack_internal.h](../../runtime/rt_tempstack_internal.h) | 1 | 48 |
| [rt_gc_internal.h](../../runtime/rt_gc_internal.h) | 2 | 48 |
| [rt_rc_internal.h](../../runtime/rt_rc_internal.h) | 3 | 48 |
| [rt_internal.h](../../runtime/rt_internal.h) | 46 | 48 |
| [ws2_lazy.h](../../runtime/win_shim/ws2_lazy.h) | 47 | 48 |

These are dependency scopes, not speedup factors. Private headers now invalidate
only their consumers through compiler depfiles. Public-header scope is still
large; shrinking it (for example moving the Winsock lazy-load table and
inline `pa_poll` out of the common `rt_internal.h` path into a Windows adapter
unit) remains design-only and must preserve lazy socket loading and the
distinction between socket, CRT fd and HANDLE.

### Implemented build changes

1. **Per-object rules in CMake.** `pa_runtime_object` adds `JOB_POOL`, the
   compiler launcher, `-ffp-contract=off`, section flags, warnings, fortify
   handling for `rt_exc`, `-MMD -MF <obj>.d -MQ <obj>` and `DEPFILE`.
   `pa_runtime_parts` applies it to Linux; `pa_win64_cross_runtime` applies it
   to Win64 cross units, including `win_shim.c` and an optional per-unit
   `-include` PCH dependency only when the source begins with
   `#include "rt_internal.h"`.
2. **Standalone script.** `tools/build_win64_rt.sh` writes `compiler.key`, uses
   `-MMD` depfiles and an `is_stale` check based on recorded prerequisites,
   builds the PCH only when stale, and archives the explicit `objs` array.
   It remains for standalone callers; CMake cross builds no longer invoke a
   nested shell build.
3. **Module cache key.** `cli_mod_compile` now keys object cache entries by
   the actual assembler selected for the target and the boxed-optional layout
   stamp, while link-only library paths and runners do not invalidate objects.
   A cache hit still restores `cimport` link needs.

## 3. Applying the same principle to the compiler

Existing [TargetSpec / TargetABI](../../src/backend/abi.py),
[BuildContext](../../src/driver/base.py) and
[MachineCall](../../src/backend/machine_abi.py) are reused, not replaced
by a new platform registry. `TargetSpec` is the target definition; a plan is
the result selected for this request. The compiler and CMake resolve at their
own build entry; the build system does not have to execute a not-yet-bootstrapped
compiler.

| Information | Decision owner and consumer | Must not be conflated |
|---|---|---|
| `Host` | Driver handles processes, temp dirs, path references, file locks and executable runner | Cross-compiling on Linux still uses Linux file locks; the produced program sees Windows `os.name` |
| `TargetFacts` | Driver extracts C `long` width, OS constants, exception policy and available runtime from the target for Lower | [C declarations](../../src/lower/cabi_types.py), [builtin constants](../../src/lower/native.py) and [exception selection](../../src/lower/exc.py) consume independent facts, especially "not Windows" != "full exception runtime" |
| `MachineABI` | Backend handles registers, stack, returns, object format, unwinding and TLS relocations | Share call-argument classification, not return-address and frame formulas across architectures |
| `ToolchainPlan` | Driver lazily resolves assembler, compiler, linker, runtime and runner for the request | Pure `asm` needs no target runtime; `build -c` needs no runner; cross-linking does not need host execution; keep existing diagnostic priority |

The final target is bound before module probing. Invalid CLI options and environment values fail; a valid CLI selection overrides the environment.

**The cache must consume the plan, not copy an environment-variable list.**
The module cache now includes `build.target` and the selected assembler
identity; future toolchain plan fields (assembler identity, representation/ABI
version, codegen options) should flow into the object key through the plan.
Keep source, dependency, optimization and type-tag inputs; link-only library
paths and runners must not invalidate unchanged objects. Cache hits still
restore `cimport` link needs.

## 4. Constraints and verification

- **Shared classification, not one backend for all.** On CPython 3.14.4, load
  the ABI and MachineCall shards with `runpy.run_path` and run
  `MachineCall(abi, types).verify(abi, types)` for every `TARGET_SPECS` entry.
  For mixed parameters `int, float, int, float, int`, the last position is
  SysV `%rdx`, Win64 `stack+32`, AArch64 `x2`; ten integers have `stack_area`
  32, 80 and 16 bytes (model values before final frame alignment). Existing
  `incoming_offset` assumes an x86 return address on the stack; the
  [ARM emitter](../../src/backend/aarch64.py) converts call-side offsets using
  the 16-byte saved FP/LR area. Do not apply the x86 formula to ARM.
- **Capabilities are per artifact.** The two full targets in the
  [platform matrix](../reference/targets.md) and the
  [AArch64 scalar runtime](../../runtime/arm64/scalar.c) differ. AArch64 keeps
  its independent projection, scalar and immutable-literal restrictions; do
  not link the host runtime just because the output is ELF. Win64 minimal is
  not full. Unsupported combinations should be rejected at a decidable stage,
  keeping the backend final check.
- **Review method.** On the audit host, `x86_64-w64-mingw32-gcc -dumpversion`
  was `13-win32`; the script TLS probe selected Clang 21.1.8. The dependency
  table above came from `clang --target=x86_64-w64-windows-gnu
  -fno-emulated-tls -mstackrealign -Wno-ignored-attributes
  -Wno-unknown-attributes -std=c11 -O2 -ffp-contract=off -Iruntime
  -Iruntime/win_shim -MM runtime/*.c runtime/win_shim/win_shim.c`; no Windows
  PCH, link or execution was performed and the host lacked AArch64 GCC/QEMU.
- Follow-up changes reuse the ABI/interleaved-target tests in
  [test_build.py](../../bootstrap/test_build.py), then
  [Win64 cross-check](../../tools/check_win64_target.sh),
  [native Windows acceptance](../development/testing.md) and the
  [ARM64 ELF/QEMU check](../../tools/check_arm64_target.py). Record syntax,
  object format, link, execution and bootstrap separately; missing tools or
  skipped scripts are not passes. The shared boundary with the
  [Lower review](lower-review.md) and [Runtime review](runtime-review.md) is:
  platform differences are handled only by the layer that owns the decision.
