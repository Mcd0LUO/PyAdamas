# PyAdamas Documentation

This documentation answers four questions: **what the language is**, **how the
compiler is implemented**, **why it is designed this way**, and **how to work on
it**.

If you are new to the repository, start with the [README](../README.md); details
live here.

## Start here

- [Getting started](guide/getting-started.md): build or install the compiler and
  compile your first program.
- [Language tour](guide/language-tour.md): a hands-on tour of the language.
- [Testing and gates](development/testing.md): current acceptance commands and
  tiers.
- [Development guide](development/development.md): how to build, debug, and
  extend the compiler.
- [Contributing](../CONTRIBUTING.md) and [AGENTS.md](../AGENTS.md): ground rules
  and working agreements.

## Guide

| Document | What it covers |
|---|---|
| [Getting started](guide/getting-started.md) | Building from source, running programs, and the basic workflow |
| [Language tour](guide/language-tour.md) | Syntax and features with practical examples |
| [CLI reference](guide/cli.md) | Commands, options, targets, and environment variables |
| [Packages](guide/packages.md) | `pyadamas.toml`, lock files, fetching, offline builds, and the source store |
| [Standard library](guide/stdlib.md) | Bundled modules, native signatures, C glue, and limitations |

## Reference

| Document | What it covers | Main sources |
|---|---|---|
| [Language reference](reference/language.md) | Lexical rules, grammar subset, type system, and evaluation semantics | `src/frontend/`, `src/typecheck/` |
| [CPython compatibility](reference/compatibility.md) | Deliberate semantic differences, unsupported constructs, and verification methods | `tests/` |
| [Targets](reference/targets.md) | Target platform matrix (`x86_64-sysv`, `x86_64-win64`) and cross-compilation | `runtime/`, `src/backend/` |
| [Type narrowing](reference/type-narrowing.md) | `T \| None` narrowing patterns, false positives, and boundaries | `src/typecheck/` |
| [Container boundary](reference/container-boundary.md) | Static/dynamic container boundary matrix, runtime checks, and failure guarantees | `src/lower/`, `runtime/selfhost/` |
| [Dynamic representation](reference/dynamic-representation.md) | 8-byte canonical singleton boxes and remaining container/ABI boundaries | `runtime/selfhost/`, `runtime/rt_api_values.h`, `src/lower/` |
| [Known issues](reference/known-issues.md) | Current limitations, semantic gaps, and workarounds | `src/`, `runtime/`, `stdlib/` |

## Design

| Document | What it covers | Main sources |
|---|---|---|
| [Architecture](design/architecture.md) | Compiler pipeline, source layout, stage boundaries, and key trade-offs | `src/`, `bootstrap/`, `tools/selfhost_manifest.py` |
| [P0 cross-stage review](design/p0-review.md) | Optimization, IR verification, type checking, ownership and exception flow (中文) | `src/opt/`, `src/ir/`, `src/typecheck/`, `src/lower/`, `runtime/` |
| [P1 cross-stage review](design/p1-review.md) | Driver, bootstrap, runtime ABI, concurrency, LTO/PGO, C FFI and modules (中文) | `src/`, `bootstrap/`, `runtime/` |
| [P2 ecosystem review](design/p2-review.md) | Stdlib behavior, signature drift, CI, release, tooling, compiler costs and integration contracts (中文) | `stdlib/`, `tools/`, `.github/workflows/`, `src/driver/` |
| [Frontend review](design/frontend-review.md) | Literal precision, lazy evaluation, scope and syntax validation; status and evidence | `src/frontend/`, `src/typecheck/` |
| [Lower architecture review](design/lower-review.md) | Semantic decisions, emission boundaries, migration and verification; design-only plan | `src/lower/`, `src/shared/`, `src/driver/` |
| [Backend review](design/backend-review.md) | Branch semantics, constant proofs, machine ABI and emission probes; status and evidence | `src/backend/`, `src/driver/` |
| [Cross-platform review](design/platform-review.md) | Target selection, ABI boundaries and Win64 incremental builds; status and design plan | `src/backend/`, `src/driver/`, `runtime/` |
| [Runtime](design/runtime.md) | Object layout, RC header, ABI conventions, function table, memory model, and containers | `runtime/rt_*.c` |
| [Runtime review](design/runtime-review.md) | Correctness fixes and module split plan; status and evidence | `runtime/`, `CMakeLists.txt` |
| [Zero-cost exceptions](design/exceptions.md) | LSDA/personality design, unwinding contract, and phased implementation | `runtime/rt_eh.c`, `runtime/rt_personality.c`, `tests/exc/`, `tools/lsda_ref/` |
| [Garbage collection](design/gc.md) | RC + cycle collector, concurrent cycle GC design, incremental marking, and Go GC study notes | `runtime/rt_rc.c`, `runtime/rt_gc.c`, `runtime/selfhost/` |
| [Virtual threads](design/vthread.md) | M=1 cooperative stackful threads, context switching, and GC across stacks | `runtime/rt_vthread.c`, `src/lower/vthread.py` |
| [M:N concurrency](design/mn-concurrency.md) | True M:N concurrency without a GIL, per-M heaps, scheduling, and correctness points | `runtime/` |
| [Network library](design/net.md) | C network library API, `go` primitive compatibility, UDP/DNS, and platform notes | `runtime/rt_net.c`, `stdlib/sigs/net.pysig` |
| [Weak references](design/weakref.md) | Side-table weakref design, semantics mapping, and constraints | `runtime/`, `stdlib/weakref.py` |
| [Static boundary](design/static-boundary.md) | Static boundary contract, explicit dynamic lane, and RC/GC concurrency design | `src/`, `runtime/` |
| [Dynamic call lowering](design/m3-dynamic-call.md) | Dynamic method call lowering and inline caching | `src/lower/` |
| [LTO](design/lto.md) | Cross-module LTO for closed-world entry-import subsets | `src/driver/lto.py` |
| [PGO](design/pgo.md) | Offline profile-guided optimization for SysV O2/O3 | `src/`, `tools/` |
| [Compiler style refactor](design/compiler-style-refactor.md) | Long-function refactoring measurements and compiler size/compile-time data | `src/` |
| [Compiler structure](design/compiler-structure.md) | Generated snapshot of compiler structure (line counts, call edges, duplicate candidates) | `src/` |
| [Roadmap](design/roadmap.md) | Long-term priorities, phases, and acceptance rules | - |
| [Frontier compiler assessment](design/frontier-assessment.md) | Frontier capability map, PyAdamas status, and suggested bets (中文) | `src/`, `bench/`, `docs/` |

## Development

| Document | What it covers |
|---|---|
| [Development guide](development/development.md) | Environment, build, tests, debugging, style, and extension checklist |
| [Testing and gates](development/testing.md) | Command tiers, reports, native Windows `--win64`, semantic diff, and CI |
| [Gate efficiency review](development/gate-review.md) | Focused regression selection, evidence checks and scheduling experiments; status and evidence |
| [Debugging](development/debugging.md) | Allocator debugging switches, canaries, guard pages, and ASan |
| [Semantics audit](development/semantics-audit.md) | Methodology for exhaustive differential testing and semantic fixes |

## Documentation rules

- Current documentation (`README.md`, `docs/**/*.md`) describes only the current
  state, contracts, and next steps. Superseded per-round records are deleted;
  historical design records are not kept in the tree.
- When changing IR instructions, runtime functions, semantics, or calling
  conventions, update the matching document in the same change; otherwise the
  change is incomplete.
- Numbers in documentation must come from actual runs with the measurement
  method stated (file set, command, machine). Do not write estimates.
- Check relative links with `python3 tools/check_docs_links.py`.
- When referring to the removed C++ implementation, write
  `cpp-final:<repo-relative path>` (viewable with `git show cpp-final:<path>`)
  instead of naming `.cpp`/`.h` paths that do not exist in the current tree.
