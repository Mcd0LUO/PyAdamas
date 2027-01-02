# Development Guide

The compiler source is a set of PyAdamas shards under `src/` built from a fixed
seed; `CMakeLists.txt` enables only C for building the native compiler and
runtime. The former C++ compiler and its tooling are no longer applicable to
the current tree.

## Environment

| Dependency | Version / notes | Purpose |
|---|---|---|
| Python | 3.14+ (gate/unit tests rely on PEP 649 deferred annotations; pure build scripts run on 3.10+) | Source concatenation, build scripts, gate, and tools |
| CMake + Ninja | CMake 3.28+ | Configure and build the native compiler and C runtime |
| C11 compiler + binutils | gcc / clang / MinGW-w64 | Compile the runtime, assemble, and link generated programs |
| Linux CI extras | libcurl, libopenblas, zlib and development headers | Runtime and standard-library components |

A C++ compiler is no longer required. Windows dependencies and steps are in
[bootstrap/README.md](../../bootstrap/README.md).

## Build

First checkout or after a seed change:

```bash
bash bootstrap/bootstrap.sh
./build/native/pyadamas --version
cmake --build build/native
```

- `bootstrap/bootstrap.sh` unpacks and verifies the seed, configures
  `build/native`, and builds the native compiler. After changing `src/` or
  `runtime/`, rebuild incrementally with `cmake --build build/native`. Never
  concatenate compiler sources by filename; the order comes from
  [tools/selfhost_manifest.py](../../tools/selfhost_manifest.py).
- The default build directory is `build/native`; `PYADAMAS_BUILD_DIR` selects an
  independent directory. `tools/checkall.sh` configures Release in its own
  build directory; if you also use CMake presets (`dev` -> `build/native`,
  `release` -> `build/native-release`), do not share a directory with a running
  gate.
- Runtime sources are independent translation units. CMake consumes compiler
  depfiles for each ordinary, ASan and allocator-debug object, including
  private headers. All three variants apply the fortify override only to
  `rt_exc.c`. Build the optional variants with
  `cmake --build build/native --target pyadamas_rt_asan pyadamas_rt_debug`.
  With `BUILD_TESTING=ON`, the debug target also links a small executable
  to catch unresolved symbols that a relocatable link permits. Run it with
  `PYADAMAS_CANARY=2 build/native/list_self_suffix_debug_test`.
- Native Win64 objects also emit depfiles. The cross-build archive depends
  on runtime and shim headers and delegates rebuilding to its archive script.
- Seeds, caching, partitioned self-builds, parallelism, and Windows bootstrap
  are in [bootstrap/README.md](../../bootstrap/README.md).
- **Reproducible artifacts.** CMake targets and the self-hosted bridge
  compiler in `bootstrap/runtime_selfhost.py` compile C with
  `-ffile-prefix-map`/`-fmacro-prefix-map`/`-fdebug-prefix-map` mapping the
  repository root to `.`; ELF links pass `--build-id=none` and PE links
  `--no-insert-timestamp`; `rt_win64_full.a` is archived with `ar rcsD`
  (fixed member order/mtime/owner). `tools/make_release.sh` and
  `tools/make_release_win.py` write through
  [tools/repro_archive.py](../../tools/repro_archive.py): sorted members,
  `uid/gid = 0`, normalized modes and timestamps (`SOURCE_DATE_EPOCH`, default
  0; zip clamps to 1980-01-01), so re-running a release produces byte-identical
  archives. `tools/test_repro_archive.py` guards these rules.

## Tests and fast feedback

Current acceptance entry points and tiers are in
[testing.md](testing.md). The most common commands:

```bash
bash tools/checkall.sh --dev                 # build only
bash tools/checkall.sh --micro               # small two-tier set
bash tools/checkall.sh --case scalar_ops_strings.py   # name a tests/run case or one of 10 fixed named cases (by basename)
bash tools/checkall.sh --merge               # pre-merge: one cold self-build + full two-tier corpus and oracle comparison
bash tools/checkall.sh --release             # release: two independent three-generation cold fixed points
ctest --test-dir build/native --no-tests=error --output-on-failure
bash tests/check_size.sh
python3 tools/check_docs_links.py            # relative Markdown link check (manual)
```

- CTest currently has 8 items on Linux and 3 on native Windows (3 runtime tests
  on Linux + compiler smoke + `pyadamas_value_and_handoff` +
  `pyadamas_register_liveness` + 2 Linux-only path tests).
- The main behavior corpus is `tests/run/*.py` (1022 files) plus 10 fixed named
  cases, run by the gate at both O0 and O2. `tests/compiler/` fixtures
  (`asm_cases`, `e2e_cases`, `e2e_neg_cases`, `io_cases`, `io_neg_cases`, etc.)
  are checked by `bootstrap/check_cases.py` (oracle lane) against the seed and
  CPython; 9 `standalone_cases` are included in the gate corpus.
- `tests/p0/` holds the P0 regression cases (indexed by `tests/table/manifest.json`
  and run by `tools/table_suite.py`); `tests/fail`, `tests/strict`,
  `tests/unsupported`, and `tests/modules` are run by `tools/compile_suite.py`
  in the gate's `compile_suite` lane.
- `tools/difftest.sh` remains a manual comparison tool only and is not part of
  the current gate/CI chain.
- **ASan**: the gate does not include ASan. When changing `runtime/` RC/GC,
  allocators, or memory layout, or investigating UAF/OOB bugs, enable ASan for
  generated code: `build/native/pyadamas build --asan -O2 -o /tmp/t case.py`
  (the selfhost frontend supports `-O0`/`-O2`/`-O3`, not `-O1`), then run with
  `ASAN_OPTIONS=detect_leaks=0`. There is no full-suite ASan harness; the gate
  does not include ASan. Doc/script/type-checker-only changes do not need ASan.

## Debugging

The compiler CLI (`./build/native/pyadamas --help`):

| Goal | Command |
|---|---|
| Compilability / diagnostics | `build/native/pyadamas check x.py` |
| Compile and run | `build/native/pyadamas run -O0 x.py` (or `-O2`) |
| Emit assembly | `build/native/pyadamas asm -O0 -o x.s x.py` |
| Build an executable only | `build/native/pyadamas build -O2 -o x x.py` |
| Dependency graph | `build/native/pyadamas deps --json x.py` |
| Debug a generated program | `pyadamas build x.py -o x && gdb ./x` |
| ASan for generated code | `build/native/pyadamas build --asan -O2 -o /tmp/prog x.py` |
| Environment variables | environment section of `pyadamas --help` |

Old `tokens` / `ast` / `types` / `ir` diagnostic commands are not part of the
current CLI; inspect IR comments in `asm` output or use the existing
tests/harnesses.

Memory debugging switches (canary, guard pages, ASan) are described in
[debugging.md](debugging.md).

## Code style

Follow the surrounding code; there is no formatter. Detailed conventions are in
[src/README.md](../../src/README.md). Hard rules:

- **Comments explain why**, not what; prefer referencing the current file or a
  design document instead of recording commit history.
- **Do not add `# R<number>:` round headers.** Design records by round number
  are not kept in the tree; describe behavior directly.
- **Single-source metadata.** `src/opt/registry.py` holds one `PASS_SPECS`
  table (name, declared analysis needs, CFG preservation, opt-in flag);
  `IR_PASS_ORDER`, `OPT_IN_PASS_ORDER`, `pass_needs`, `pass_preserves_cfg` and
  `ir_pass_registered` derive from it, and unknown names fail closed instead of
  falling back to another pass's counters. `quick` is the honest name of the
  fixed fold/inline/licm/ilv/bce subset (`all` stays as a legacy alias for
  existing `--opt=all` checks). `src/shared/facts.py` owns the single writers
  and checkers for the parallel vreg fact vectors
  (`frame_record_vreg_traits`/`check_frame_facts`,
  `append_inline_slot`/`append_inline_vreg`/`check_inline_facts`).
  `python3 bootstrap/runtime_signatures.py --selfhost` (also invoked by
  `bootstrap/runtime_selfhost.py`) ties `kernel_*` bridge externs and `pa_*`
  ABI table names to `runtime/selfhost/*.py` definitions and C declarations.
  New cross-module symbols must be listed in `bootstrap/interfaces.py`.
- **No dead code.** Keep error messages consistent and give a next step when a
  capability is rejected; new predicates return `bool`, and do not turn indices,
  tri-states, ownership, or ABI flags into booleans.
- New `src/` shards must compile with both the repository seed and the current
  compiler; name shards by responsibility, not meaningless `_a`/`2` suffixes.
- The automatic rewrite tool
  [modernize_compiler.py](../../tools/modernize_compiler.py) previews by default;
  review the diff before writing. Rules and limits are in `src/README.md`.

### Size check

`bash tests/check_size.sh` verifies that the manifest covers `src/**/*.py`,
each compiler shard is at most 1200 lines, and the split contract holds
(shard headers, group order, syntax, unique top-level declarations). It also
checks the Linux runtime manifest for missing, extra or duplicate C units.
Keep `PYADAMAS_RT_PARTS` on one line for the TSan builder.

`bash tests/check_size.sh --runtime-sizes` lists all runtime C sources and
headers, including platform subdirectories. The 1200-line threshold is
advisory for the runtime, not a reason to split related code mechanically.
Check documentation links separately with `python3 tools/check_docs_links.py`.

## Extending the compiler

Whether adding syntax, a type rule, an IR instruction, or a builtin, follow the
selfhost source flow:

1. **Locate the stage and shard**: `python3 tools/selfhost_manifest.py --list`
   shows logical groups; `python3 tools/selfhost_manifest.py --group <group>`
   shows the real files. Responsibilities: `frontend/` lexing/parsing/
   desugaring, `typecheck/` type checking, `lower/` lowering, `ir/` IR model,
   `opt/` optimization passes, `backend/` assembly emission, `driver/`
   CLI/caching/linking; shared rules live in `shared/`.
2. **Modify or add a shard**: keep the file at or under 1200 lines. Register new
   shards in [tools/selfhost_manifest.py](../../tools/selfhost_manifest.py);
   update [tools/compiler_layout.py](../../tools/compiler_layout.py) if a
   logical-name-to-path mapping is needed. Never infer concatenation order from
   directory listing or filenames.
3. **Preserve seed compatibility**: `src/` sources must compile with both the
   repository seed and the current compiler; use only syntax supported by the
   current language subset.
4. **Add tests**: behavior cases go into `tests/run/` (no numeric prefixes,
   byte-comparable with CPython, included in both gate tiers);
   `tests/compiler/` fixtures cover seed/oracle contracts; runtime C behavior or
   rejection coverage goes into existing CTest targets or test scripts. Use
   `bash tools/checkall.sh --case <filename>` for a single case, then
   `bash tools/checkall.sh --merge` before merging.
5. **Sync documentation**: update the matching `docs/` document when semantics,
   IR, or runtime contracts change, then run `bash tests/check_size.sh` and
   `python3 tools/check_docs_links.py`. Never write numbers that were not
   actually measured.
