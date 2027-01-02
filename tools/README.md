# Developer Tools

Utilities for building, testing, measuring, and maintaining the self-hosted
PyAdamas compiler. Run commands from the repository root.

- The compiler build directory defaults to `build/native` (`PYADAMAS_BUILD_DIR`
  overrides it); `--win64` uses `build/win`.
- `pyadamas` below means a built compiler, normally `build/native/pyadamas`.
  Tools marked `PYA-native` are written in the PyAdamas subset and run with a
  built compiler (`build/native/pyadamas run tools/<tool>.py ...` or
  `pyadamas run tools/<tool>.py ...` when it is on `PATH`).
- Host scripts require Python 3.14+ where PEP 649 deferred annotations matter
  (gate and unit tests); pure build scripts run on Python 3.10+.
- Exit codes are 0 for success, 1 for a check failure or mismatch, and 2 for a
  usage, environment, or build error unless a tool states otherwise.

Related documents: [architecture](../docs/design/architecture.md),
[compiler structure](../docs/design/compiler-structure.md),
[runtime](../docs/design/runtime.md), [GC](../docs/design/gc.md),
[exceptions](../docs/design/exceptions.md), [PGO](../docs/design/pgo.md),
[LTO](../docs/design/lto.md),
[M:N concurrency](../docs/design/mn-concurrency.md),
[network library](../docs/design/net.md),
[testing and gates](../docs/development/testing.md),
[debugging](../docs/development/debugging.md),
[semantics audit](../docs/development/semantics-audit.md),
[development guide](../docs/development/development.md),
[bootstrap and seeds](../bootstrap/README.md), and
[source conventions](../src/README.md).

## Core workflow

### Native gate: checkall.sh and bootstrap/gate.py

`tools/checkall.sh` forwards to `bootstrap/gate.py`. It probes `python3` and
`python`, skipping the Windows `WindowsApps/python3` store placeholder that
returns exit code 49 and falling back to a working `python`.

```bash
bash tools/checkall.sh --dev                 # build only
bash tools/checkall.sh --micro               # small two-tier set
bash tools/checkall.sh --case scalar_ops_strings.py   # one tests/run case or fixed named case
bash tools/checkall.sh --plan                # show the plan only
bash tools/checkall.sh --merge               # pre-merge: one cold self-build + core corpus
bash tools/checkall.sh --release             # release: both cold fixed points + full corpus
bash tools/checkall.sh --win64               # native Windows standalone acceptance
```

| Tier | Extra self-builds | Purpose |
|---|---:|---|
| `--dev` | 0 | Build the local compiler and runtime only; does not report tests as passing |
| no argument or `--smoke` | 0 | Default: short behavior checks, no self-build |
| `--micro` / `--case NAME.py` | 0 | Small dual-tier set or named cases; `--case` is repeatable |
| `--quick` | 0 | Local core regression |
| `--light` / `--no-fixedpoint` | 0 | Full dual-tier corpus and oracle comparison; no fixed point or cold self-build |
| `--merge` | 1 | One cold self-build (22 units, no cache) + `REQUIRED+EXTRA` core dual-tier corpus (322 cases) + full oracle comparison |
| `--release` / `--full` | 3 + 3 | Full corpus and both cold three-generation fixed points |
| `--fixedpoint` | fixed-point lane | Monolithic fixed point; add `--units` for the production partition or `--both` for both |
| `--win64` | Win64 fixed point | Native Windows acceptance; default `build/win`, report `gate-win64.json` |

- `--merge --full` (or `--merge --full --both`) is equivalent to `--release`.
- `--merge` cannot be combined with `--dev`, `--micro`, `--smoke`, `--quick`,
  `--light`, `--fixedpoint`, or `--case`; it reports an argument error and
  never silently degrades to a subset.
- `--win64` is standalone (optionally with `--jobs`, `--no-build`, `--plan`);
  on non-Windows hosts only `--win64 --plan` is allowed to view the plan.
- `--plan` prints lanes and whether a self-build is needed; it does not build
  or run checks.
- `--case` names a `tests/run` file or one of the 10 fixed named special cases
  by basename; it does not select from `tests/compiler`.

Options:

- `--jobs N`: concurrency budget (default `BUILD_JOBS` or available CPUs;
  `--plan` prints the actual allocation; large machines may reduce slots under
  a shared budget).
- `--no-build`: skip the build when the target is ready (not valid with
  `--dev`).
- `--base REV`: validate that a Git baseline exists; never trims the suite.
- `--history-dir DIR`: prior coverage times for work order (default: build
  directory).
- `--linker lld`: use `ld.lld` only for the two program-test lanes.
- `--link-plan`: preflight isolated LLD command reuse; requires `--linker lld`
  outside release.
- `--resident` / `--no-resident`: reuse or avoid isolated build-batch compiler
  supervisors in program-test lanes. Default is on for `--merge`; release
  always uses fresh drivers. Not available for `--dev`, `--release`, or
  `--fixedpoint`.
- `--integrated-as`: use the Clang integrated assembler in the L5 proof.
- `--units` / `--both`: explicit production-partition proof or both
  independent fixed points; fixed-point options require merge, full, or
  fixedpoint.

Environment:

- `PYADAMAS_BUILD_DIR`: build directory (`build/native`; `build/win` for
  `--win64`).
- `BUILD_JOBS`: default job count.
- `CHECKALL_FIXEDPOINT_FRESH=1`: force fresh fixed-point evidence.
- `CHECKALL_AFFINITY=0`: disable CPU affinity tuning.
- `CHECKALL_EQ_JOBS`, `CHECKALL_SELF_GC_MB`, `CHECKALL_CODEGEN_JOBS`, and
  `CHECKALL_GUARD_JOBS`: fixed-point lane tuning. The gate sets
  `CHECKALL_EQ_JOBS`, `CHECKALL_CODEGEN_JOBS`, and `CHECKALL_GUARD_JOBS` for
  its fixed-point tasks; `CHECKALL_SELF_GC_MB` can be set by the caller.

Reports and caveats:

- `gate-merge.json` and `gate-full.json` are separate reports; `--win64` writes
  `gate-win64.json` and does not replace Linux `--merge`. Judge by the current
  command's exit code and the matching report; old reports in the directory are
  not current results.
- `selfbuild.json` from `--merge` records one fresh self-build and concludes
  `selfbuilt`, not a verified fixed point.
- Do not share report directories between concurrent acceptance runs; the gate
  has no directory lock. Use separate `PYADAMAS_BUILD_DIR` values.
- Running `--merge` under WSL: `/mnt/d` (9p) can make `semantic_diff` exhaust
  its 120-second budget. Copy to WSL ext4 (for example `/tmp/pa-gate`), build
  and run there, and confirm `gate-merge.json` `binary_sha256` matches the
  current binary.
- The gate does not include ASan, `--perf`, or netbench. Windows flows are in
  [bootstrap/README.md](../bootstrap/README.md) and CI.
- `--win64` runs the layout check, `test_win_corpus.py`, native CTest (3
  items), `win_smoke.py` (60 items), Win64 O0/O2 full corpus, and a Win64
  native three-generation fixed point. It does not include the Linux `.s`
  golden comparison, SysV-specific backend tests, or POSIX-only corpus cases.
- Exit status is 0 when all lanes pass and nonzero on failure. See
  [testing.md](../docs/development/testing.md) for the full contract.

### dev.py (PYA-native)

Small source and IR checks. Typical usage:

```sh
pyadamas run tools/dev.py selftest
PYADAMAS_BUILD_DIR=build/native build/native/pyadamas run tools/dev.py focus src/lower/match.py
pyadamas run tools/dev.py affected
pyadamas run tools/dev.py affected src/lower/base.py tests/run/scalar_ops_strings.py
pyadamas run tools/dev.py test build/native/pyadamas
pyadamas run tools/dev.py test build/native/pyadamas src/lower/base.py
pyadamas run tools/dev.py defs FunctionInfo src/shared/*.py
pyadamas run tools/dev.py refs FunctionInfo src/shared/*.py src/lower/*.py
pyadamas run tools/dev.py callers gen_close_replay src/lower/*.py
pyadamas run tools/dev.py ir build/example.s.ir
pyadamas run tools/dev.py probe build/native/pyadamas
pyadamas run tools/dev.py diagnose build/native/build.log
pyadamas run tools/dev.py fingerprints build/native/layout.log
pyadamas run tools/dev.py fingerprint-patch build/native/layout.log lower "reason" > build/native/lower.patch
pyadamas run tools/seed_probe.py
```

| Command | Behavior |
|---|---|
| `selftest` | Validate valid/invalid IR and resource fixtures; 0 ok, 1 failed |
| `refs NAME FILE...` | ASCII word-boundary search; skips full-line comments; no scope parsing; 0 found, 1 none, 2 missing name |
| `defs NAME FILE...` | Single-line `def`, `async def`, and `class` declarations; 0 found, 1 none |
| `callers NAME FILE...` | Line-based direct calls and nearest function declaration; skips comments, single-line strings, and attribute calls; multi-line strings, aliases, nested scopes, and dynamic dispatch need manual review |
| `ir FILE...` | Text IR function closure, duplicate blocks, explicit jump targets, target count, and undefined registers (no dominance analysis); exit 1 if errors |
| `probe COMPILER` | Run short-circuit, generator, and method-alias cases at both optimization tiers; reports failures individually; not a fixed-point substitute |
| `diagnose LOG...` | Print the first error marker (`error:`, `failed:`, `segmentation fault`, `mismatch`, `unsupported:`, `fail ...`) and the next 3 lines per log; returns 1 if a marker is found; no match does not mean build success, use the original process exit code |
| `fingerprints LOG` | Read full `bash tests/check_size.sh` output; list groups whose rebuilt sha256 mismatches; 0 log reported success, 1 mismatch, 2 incomplete or missing success record; never approves new hashes |
| `fingerprint-patch LOG GROUP REASON` | Emit a unified diff for one group; use the full current log, review, check with `git apply --check`, apply, then rerun the split check; returns 2 if the digest is not unique or already registered |
| `focus [PATH...]` | Select and deduplicate cases by path; no paths reads worktree changes; runs `checkall.sh --case` incrementally in both tiers; stdlib cases are selected by module name from tracked cases; no match returns 2; heuristic selection can miss cross-module and dynamic references; merge and release still need the full gate |
| `affected [PATH...]` | Print selected cases and a gate suggestion (`--merge` for `src/` or `runtime/`; `--release` for other non-doc paths; `--quick` for docs/tests only; `runtime: ASan` for `runtime/`); no paths reads staged, unstaged, and untracked non-ignored changes vs `HEAD`; explicit paths bypass Git; does not run the gate |
| `test COMPILER [PATH...]` | Run affected-selected cases with the given compiler; check non-empty `# --- expect ---` output at O0 and O2; stop at first failure; accepts repo-root-relative paths only; no match or missing expect returns 2; quick feedback only, not a merge gate |

`PYADAMAS_VERIFY_IR=1` verifies the Lower handoff and each optimization pass
input/output (structure, parameters and slots, cached read sets, frame markers,
and reachable register definitions). `PYADAMAS_VERIFY_IR=2` also parses and
re-emits canonical IR text and requires byte-identical output. Direct-call
summary checks cover handlers and RC watermark parameters unconditionally
consumed by entry blocks. `python3 bootstrap/test_build.py` includes bad-IR and
ownership counterexamples.

### impact.py (PYA-native)

Reverse caller index for the compiler fragments in `src/`.

```sh
pyadamas run tools/impact.py gen_close_replay
pyadamas run tools/impact.py src/opt/registry.py
pyadamas run tools/impact.py --types
pyadamas run tools/impact.py --state
```

- Usage is `impact.py SYMBOL | src/path.py | --types | --state`.
- Starting from a top-level function or fragment, it traverses direct callers
  and prints one path per first discovery. It parses single-line, non-attribute
  calls only; same-name symbols, dynamic dispatch, and multi-line strings need
  manual review. Ambiguous or missing definitions return 2.
- `--types` lists type-related static call sites by name; it cannot infer cost.
- `--state` counts module-level containers and `global` statements; it cannot
  prove whether cross-compilation pollution exists.

### architecture.py (PYA-native)

```sh
pyadamas run tools/architecture.py [BASE]
```

Generates the compiler architecture and trend snapshot from Git. It reads
`HEAD` and an optional baseline and ignores uncommitted code. It counts
physical source lines, top-level declarations, and direct-call candidates;
multi-line strings, dynamic dispatch, and scope shadowing can skew results.
Do not use metric decreases as an acceptance condition. Duplicate detection
lists only top-level functions with single-line signatures, compares bodies of
at least five lines while ignoring blank lines and full-line comments, and
keeps indentation and literals; identical bodies with different contracts need
manual judgment. The checked-in snapshot is
[compiler-structure.md](../docs/design/compiler-structure.md).

### clean_cache.sh and sync-server.sh

- `bash tools/clean_cache.sh` cleans the module/program cache. Default keeps
  the newest 200 `progcache` entries and newest 100 entry entries; `--all`
  clears everything; `--prog-only` clears only `progcache`. Set
  `PYA_BUILD_DIR` to the build directory (for example `build/native`);
  `KEEP_PROG` and `KEEP_ENTRY` override retention counts.
- `tools/sync-server.sh` syncs the checkout over rsync/ssh. `--dry-run` lists
  files, `--pull` pulls back, and `--build` pushes then builds incrementally
  remotely. `PYADAMAS_SYNC_TARGET=user@host:/path` is required;
  `PYADAMAS_SYNC_KEY` and `PYADAMAS_SYNC_PORT` are optional. Build output,
  caches, objects, logs, and editor noise are excluded.

## Source and manifest tools

| Tool | Purpose |
|---|---|
| `selfhost_manifest.py` | Single source of truth for compiler shard concatenation order |
| `compiler_layout.py` | Maps logical shard names to physical paths under `src/` |
| `selfhost_split_check.py` | Static contract checks for shard line limits, headers, concatenation, and unique top-level names |
| `check_src_lint.py` | Assemble and lint the concatenated compiler source |
| `modernize_compiler.py` | Preview or apply conservative selfhost rewrites |
| `audit_structure.py` | Report long, deeply nested, wide, or container-heavy review candidates |
| `audit_int_predicates.py` | Report `int` functions whose returns are only literal 0/1 |
| `resident_build.py` | Library for isolated `build-batch` compiler supervisors |
| `link_plan.py` | Library for extracting and verifying a host GCC/LLD link plan |

- `selfhost_manifest.py` defines groups `shared`, `facts`, `lexer`, `parser`,
  `desugar`, `typecheck`, `asm`, `lower`, `ir`, `opt`, `arm`, and `pc`. All
  harnesses read order from this module; never glob or sort shard names.
  ```bash
  python3 tools/selfhost_manifest.py --list
  python3 tools/selfhost_manifest.py --group asm
  python3 tools/selfhost_manifest.py --emit compiler
  python3 tools/selfhost_manifest.py --emit asm_ir
  python3 tools/selfhost_manifest.py --emit-modules DIR
  python3 tools/selfhost_manifest.py --shards-sha256   # freshness digest recorded in build.json
  ```
  `--shards-sha256` prints the SHA-256 over manifest-ordered
  `(relative path, shard content)` pairs; `bootstrap/build.py` stores it as
  `shards_sha256` in `build.json`, and `bootstrap/gate.py` compares it before
  running any lane (see `docs/development/testing.md`).
  `--emit compiler` accepts repeatable `--extra-src PATH` (inserted between
  `lower` and `pc`, tail `main` trimmed) and `--abi-dir DIR` (writes Linux
  process declarations beside the compiler source). With no arguments it prints
  help and returns 2.
- `compiler_layout.py` is a library module with `source_path(name, root=src)`.
  Prefixes map `backend` to `asm_`, `driver` to `pc_`, `frontend` to `parser_`,
  `typecheck` to `tc_`, `ir` to `ir_`, `lower` to `lower_`, `opt` to `opt_`,
  and `shared` to `shared_`; unregistered names raise `ValueError`.
- `selfhost_split_check.py [--quiet]` checks: every shard is at most 1200
  lines; no legacy split-header markers remain; concatenation yields valid
  Python with no duplicate top-level declarations. Exit 0 pass, 1 contract
  failure, 2 missing file or environment error.
- `check_src_lint.py` assembles the canonical compiler via the manifest,
  replaces the `cimport _pa_jobs` line with a same-line Python stub, verifies
  syntax, and runs `ruff` on the assembled file. Options: `--check-emit` (stop
  after syntax check), `--audit-comments` (report legacy compiler references
  and non-English comment counts across `src`, `runtime`, `bootstrap`, and
  `tools`), `--complexity` (report-only C901), `--strict-complexity`,
  `--max-complexity N` (default 25). Blocking rules are `E9,F63,F7,F82`.
  Exit 0 pass, 1 syntax, blocking `ruff`, round-comment, or strict-complexity
  failure, 2 `ruff` missing unless `--check-emit` is set.
- `modernize_compiler.py` previews by default; `--write` is explicit and never
  changes split hashes. Select `--group GROUP` (repeatable), `--rule RULE`
  (repeatable; default rules are `clear`, `flag`, `affix`, `member`, `truth`),
  or `--all-rules` to include loop and condition style changes. `--diff` prints
  unified diffs. Rules and limits are in [src/README.md](../src/README.md).
- `audit_structure.py [--group GROUP]... [--list]` reports functions with more
  than 100 lines, nesting depth over 5, or more than 8 non-`self`/`cls`
  parameters, plus module-level containers. It is a review aid, never a style
  gate.
- `audit_int_predicates.py [--list]` counts `-> int` and `-> bool` functions
  and lists `-> int` functions whose returns are only literal 0/1. It is a
  review aid, not an automatic conversion list.
- `resident_build.py` provides local build-batch supervisors
  (`pyadamas build-batch`). No test program, ELF, or compiler state is reused;
  used by the gate and standalone runner. It has no standalone CLI.
- `link_plan.py` extracts and verifies a host GCC/LLD link plan once per
  isolated package via `prepare(package, env)`. It preserves the LSDA section
  constraint, compares the `ld.lld` result hash with `cc`, and returns `None`
  to fall back to `cc` when unavailable or mismatched; never fails a test.

Run `bash tests/check_size.sh` after changing or adding `src/` shards. It
checks manifest coverage, the 1200-line limit, and the split contract.

## Test runners

### table_suite.py

Runner for the P0 regression index (`tests/table/manifest.json`, sources under
`tests/p0/<method>/<id>/main.py`). The manifest is an index: each entry points
to `source` plus options/reject metadata; run cases carry their `# --- expect ---`
block in the source file. The runner merges cases by topic into a few
executables, runs each case in isolation, and emits a unified JSON report.

```bash
python3 tools/table_suite.py --compiler build/native/pyadamas --suite p0 --json build/table.json
python3 tools/table_suite.py --suite p0 --topic p0_test_alias_copied --opt 0 --opt 2
python3 tools/table_suite.py --case p0/test_alias_copied/001 --list
```

Options: `--manifest PATH`, `--compiler PATH` (default
`build/win/pyadamas.exe` on Windows, otherwise `build/native/pyadamas`),
`--runtime PATH`, `--suite NAME` (repeatable), `--topic NAME` (repeatable),
`--case ID` (repeatable), `--opt 0|2|3` (repeatable), `--jobs N` (default
`PYADAMAS_TEST_JOBS` or min(8, CPUs)), `--timeout 30`, `--compile-timeout 180`,
`--work DIR`, `--modcache DIR`, `--fast-cc PATH`, `--json PATH`, `--list`,
`--check-manifest`, `--no-bundle`, `--bundled-only`, `--include-legacy`,
`--with-openblas`, and `--with-curl`.

- On Windows, `PYADAMAS_CC` or `--fast-cc` selects the link accelerator;
  `PYADAMAS_MODCACHE` or `--modcache` selects a shared module cache.
- Allowed skip reasons are `posix-only`, `requires-openblas`, `requires-curl`,
  `symlink-privilege`, and `legacy-drift`. Legacy cases are skipped unless
  `--include-legacy` is given.
- A bundle compile failure falls back to independent per-case compilation.
  Report verification checks schema, selected count, states, and skip reasons.
- Exit 0 when no case failed; 1 otherwise.

### compile_suite.py

Compile-time rejection and multi-module suite runner used by the gate's
`compile_suite` lane (`bootstrap/gate.py`). Suites:

- `tests/fail`: `check` must fail with a diagnostic containing the first-line
  `# expect: <fragment>`.
- `tests/strict`: `build` must fail with a diagnostic containing the first-line
  `# expect: <fragment>`.
- `tests/unsupported`: `check` reports `# unsupported: <fragment>` and `build`
  fails.
- `tests/modules`: each `<name>/main.py` compiles and runs at the requested
  optimization levels (`--opt 0`, `--opt 2`); stdout matches its expect block,
  and a multi-module project must populate the isolated module cache.

```bash
python3 tools/compile_suite.py --compiler build/native/pyadamas --runtime build/native/rt.o --jobs 8
python3 tools/compile_suite.py --suite fail --opt 2 --jobs 4 --json build/compile-suite.json
```

Exit 0 when every selected case passes, 1 otherwise, 2 on usage/environment
errors.

### difftest.sh (manual comparison only)

`bash tools/difftest.sh [compiler]` compiles the same source at `-O0` and `-O2`
and compares output to catch silent optimization bugs. It is not part of the
gate or CI and must not replace `--merge`.

- Environment: `PYADAMAS_TEST_JOBS` (parallelism, default `nproc`),
  `PYADAMAS_TEST_FILTER` (case glob filter).
- Each case uses an isolated temporary directory.
- First-pass `DIFF`/`BUILDFAIL` cases are rerun serially once; a consistent
  rerun is reported as a flake, not a failure.
- Negative `f*` cases and `*_perf` cases are skipped (the former are expected
  to fail compilation; the latter have different wall-clock behavior by tier).

### Selfhost acceptance and verification

`selfhost_standalone.py` validates the no-reference distribution and native
seed. Default runs the fixed baseline set with checked-in expectations; `--all`
includes the full `tests/run` coverage census and uses checked-in expectations
or an explicit external oracle (`--stage0`) for additional cases; `--require-all`
also fails on unsupported cases.

```bash
python3 tools/selfhost_standalone.py --seed build/seed/seed --rt-o build/native/rt.o
python3 tools/selfhost_standalone.py --seed build/seed/seed --rt-o build/native/rt.o \
    --all --stage0 build/native/pyadamas --opt 2 --json build/standalone.json
```

Options: `--seed`, `--rt-o` (both required), `--stage0` (reference for
additional cases in `--all` only), `--jobs 6`, `--json PATH`, `--history PATH`
(prior successful same-opt report for ordering), `--opt 0|2|3` (default 2),
`--linker lld`, `--link-plan` (requires `--linker lld`), `--resident`,
`--fingerprint` (print fingerprint and exit 0), `--subset micro|smoke`,
`--case NAME` (repeatable), `--no-bundle`, and `--bundle-size 32` (minimum 2).
It runs `native` and `standalone` lanes, plus a `pipe` lane for
`loop_jump_threading.py` at O2. `--all` permits explicit `reject` or
`module_reject` for non-required cases; other failures, mismatches, timeouts,
or reference failures return nonzero. Exit 0 no failures, 1 otherwise.

`selfhost_switch_verify.py` checks an installed artifacts directory
(`bin/pyadamas*`, `bin/rt.o`, `manifest.json`): canonical -O0 asm/IR
byte-for-byte against the reference, e2e/io against CPython 3, and a
`tests/run` build+run sample compared with a pure reference compiler at the
same tier. It counts self-hosted and fallback runs from actual wrapper markers;
build failures and timeouts always fail. On output mismatch both sides rerun
once and an unstable result is not counted as PASS.

```bash
python3 tools/selfhost_switch_verify.py --artifacts DIR --json OUT \
    [--quick] [--jobs 8] [--no-tests-run] [--tests-run-target N] [--ref-cache DIR]
```

`--tests-run-target` defaults to 26 (`-O0`; `-O2` takes half; 0 = full).
`--quick` uses a smaller canonical/e2e subset. `SELFHOST_SWITCH_REF_CACHE`
enables the reference artifact cache. Pregen mode (`--stage0`, `--cases`,
`--out`, `--opt 0|1|2`, `--names basename|stem`, `--timeout 120`) writes
reference `.ir`/`.asm` files for `selfhost_asm_diff.sh`. Exit 0 all pass, 1 any
case failed, 2 environment or argument error. Treat `selfhost_pass` and
`fallback_reasons` separately; a pass with fallback is not independent
coverage.

`selfhost_splice.py` generates layered splices and runs layered acceptance.
Subcommands are `gen` (default), `l5base`, and `stage1`; common options are
`--work DIR`, `--keep`, `--mains drop|keep`, and `--json PATH`.

- `gen`: generate L0..L5 single files, per-layer drivers, and the
  rename/validation manifest without invoking the reference compiler.
  `--l5-only` plans only L5; `--parallel-layers` validates smaller layers
  concurrently with L5; `--no-cache` disables the `PYADAMAS_TRAIN_SPLICE_CACHE`
  incremental cache. Final L5 checks always run.
- `l5base`: build L5 with the reference compiler and check tokens/ast/check
  parity; `--stage0` (or `PYADAMAS_STAGE0`), `--corpus-limit 0`, `--jobs 8`,
  `--canonical` (IR/asm byte comparison on `tests/compiler/asm_cases`),
  `--check-diff` (check differential over `tests/run`, `tests/fail`,
  `tests/strict`).
- `stage1`: layered acceptance; `--stage0`, `--pa-compiler`, `--corpus-limit`,
  `--jobs`, `--hook-self-check`, `--require-stage1`, `--require-stage1-full`,
  `--no-l5`, `--l5-check-diff`, `--no-g-cases`.
- Exit 0 pass, 1 diff or required milestone not reached, 2 environment or
  splice failure.

Thin wrappers: `selfhost_stage1_frontend.sh` runs `selfhost_splice.py stage1`;
`selfhost_l5_baseline.sh` runs `selfhost_splice.py l5base`. Both pass through
options and use the same exit codes.

| Tool | Usage and behavior |
|---|---|
| `selfhost_asm_diff.sh` | `bash tools/selfhost_asm_diff.sh [compiler] [case_dir] [--canonical\|--ir\|--corpus] [--run-sample N] [--jobs N]`. Compares self-built emitter IR/asm byte-for-byte against reference -O0 under the contract environment. Default case dir is `tests/compiler/asm_cases`; `--corpus` uses `tests/run`. `SELFHOST_ASM_JOBS` (default 16), `SELFHOST_ASM_PROBE`. `--run-sample N` (positive, default 1 = all). Exit 0 pass, 1 mismatch/failure, 2 contract/environment error. |
| `selfhost_e2e.sh` | `bash tools/selfhost_e2e.sh [pyadamas] [case_glob]`. End-to-end native parity: build `pa_compiler` from the manifest, emit `.s`, link with `cc` and `rt.o`, run, and compare stdout/rc with CPython; checks deterministic double emission and reference cross-check (`SELFHOST_E2E_STAGE0=0` disables). Negative cases in `tests/compiler/e2e_neg_cases/` must exit 2, print `pa_compiler:` on stderr, and produce no `.s`. `SELFHOST_E2E_RT_O` overrides runtime object. Exit 0 pass, 1 failure, 2 missing environment. |
| `selfhost_io_e2e.sh` | `bash tools/selfhost_io_e2e.sh [compiler]`. Runtime I/O subset e2e (native, canonical, auto fallback, reference cross-check) over `tests/compiler/io_cases`. `SELFHOST_E2E_RT_O`. Exit 0 pass, 1 failure, 2 missing environment. |
| `selfhost_check_diff.sh` | `bash tools/selfhost_check_diff.sh [--limit N] [--stage0 P] [--work D] [--refresh] [--threshold P]`. Compares exit-code class and first `: error:` line number (skipping `note:`) across `tests/run`, `tests/fail`, and `tests/strict`; unsupported semantics pass conservatively and missed negatives are reported. Default threshold 85.0%. Exit 0 agreement at or above threshold, 1 below, 2 environment/build error. |
| `selfhost_l5_accept.sh` | `bash tools/selfhost_l5_accept.sh [compiler] [case_dir]`. Builds `pa_compiler` with the reference compiler at `-O2`, requires canonical acceptance of `tests/compiler/l5_accept_cases/`, links with `cc -O0` and `rt.o`, and compares stdout with CPython. Dataclass expansion depends on the reference compiler, so output is not required to match reference -O0 byte-for-byte. Exit 0 pass, 1 failure, 2 environment/build error. |
| `selfhost_stage1_probe.py` / `.sh` | Layered frontend milestone probe: builds L0..L3 reference baselines, attempts `pa_compiler` canonical/native compilation, runs a minimal repro matrix and gap census. Options `--stage0`, `--pa-compiler`, `--corpus-limit 30`, `--work`, `--accept-bin`, `--keep`. Exit 0 probe finished and reference baseline diff 100%, 1 baseline differs, 2 environment/build error. |
| `selfhost_refs.py` | Library `RefPack` caches reference `asm`/`ir` outputs keyed by toolchain, reference compiler, case/deps, env, contract, and path; enabled by `--ref-cache` or `SELFHOST_SWITCH_REF_CACHE`. CLI pregen: `--stage0 --cases DIR --out DIR [--cache DIR] [--jobs 8] [--opt 0\|1\|2] [--names basename\|stem] [--timeout 120] [--quiet]`. Exit 0 all ok, 1 some cases failed, 2 argument/environment error. |
| `selfhost_delta.py` | `BEFORE AFTER [--json FILE] [--limit 3]` compares two verification runs (`out0.json`, `out2.json`, `delivery.json`); `--asm FOLDER` compares paired `ref/` and `self/` module caches. Reports transitions, gained/lost cases, regressions, and fallback moves. Exits nonzero on regressions, lost cases, differences, or invalid data. |
| `selfhost_cli_e2e.py` | CLI acceptance for the self-hosted frontend seed. Options `--seed`, `--stage0`, `--cases`, `--accepted 24`, `--min-accepted 20`, `--rejected 3`, `--scan-cap 240`, `--work`, `--json`. Checks accepted `asm`/`build`/`run` against reference `-O0`, rejected `check`/`build`/`run` nonzero with diagnostics, `deps --json`, `--help`/`--version`, unknown options, `-O2`/`-O3` accepted, and `-O1`/`-Os`/`-Ofast` rejected. Exit 0 pass, 1 below threshold, 2 environment/argument error. |
| `selfhost_module_e2e.py` | Module compile-chain acceptance. Options `--seed`, `--stage0`, `--cases`, `--from-matrix`, `--work`, `--jobs 8`, `--scan-cap 0`, `--min-pass 20`, `--json`, `--check-table`, `--keep`. Builds candidates with seed `-O0` (rc=3 means unsupported), compares stdout/rc with reference `build -O0`, and optionally checks module-table drift. Exit 0 passed, 1 not passed, 2 environment/argument error. |
| `selfhost_fallback_matrix.py` | Read-only fallback matrix over `tests/run`. Subcommands `matrix` (accept/reject/parity matrix, `matrix.json` + summary), `fallback` (representative samples and automatic fallback output parity), `bugs` (serial recheck and contract attribution), `summary`. Pass `--stage0`, `--seed`, `--rt-o`, `--work`, `--jobs`, `--limit`, timeouts, `--pa-extra`, `--no-parity`. Exit 0 ok (matrix differences are data), 1 fallback mismatch, 2 environment/argument error. |
| `p0_guard.py` | Correctness blind-spot guard. Modes `check`, `direct`, `wrapper`, `list`, `selftest`; options `--stage0`, `--seed`, `--pa`, `--rt-o`, `--opt 0\|2`, `--only GLOB`, `--verbose`, `--json`, `--dump-known`. Compares reference, wrapper fallback, and direct self-hosted output against a known wrong-value baseline that may only shrink. Type-tags cases are marked KNOWN-NO-FALLBACK because the wrapper equivalence gate cannot observe the case-level switch. Exit 0 all PASS/KNOWN/FIXED, 1 any FAIL, 2 environment/argument error. |
| `test_selfhost_standalone.py`, `test_selfhost_switch_verify.py`, `test_resident_build.py` | CPython unit tests for standalone isolation/classification, switch-verify sampling and fallback accounting, and resident driver protocol. |
| `test_win_corpus.py`, `test_p22_bench.py`, `test_multilang_bench.py` | Pure-logic unit tests for Win64 skip/report validation, the opt-in pipeline benchmark, and the cross-language benchmark. |

## Performance and measurement

### Compiler comparison and PGO

`compare_compilers.py` (Linux) compares two or more trusted local compilers by
assembly output, median paired compile time, and process peak RSS. The output
path must be a new JSON file, and the output directory must allow execution of
temporary copies.

```bash
python3 tools/compare_compilers.py --cpu 26 --rounds 16 --json build/results.json \
    base=build/before/pyadamas new=build/after/pyadamas control=build/before/pyadamas
```

- The first `label=path` is the baseline. Duplicate labels, fewer than two
  compilers, non-positive rounds, or an existing JSON path are rejected.
- Default inputs are 10 cases from `tests/run` (`decimal_arith_format_context`, `stdlib_statistics_compare`,
  `vect_stride_scatter`, `exc_direct_shapes`, `match_pattern_basics`, `match_class_patterns`,
  `generator_frame_binding`, `dynamic_typed_boundaries`,
  `closure_unpacked_names`, `augassign_target_once`); `--case NAME` is
  repeatable.
- It pins the process to `--cpu`, copies binaries to equal-length names in one
  temporary directory, warms up once, rotates order, reverses every other
  cycle, fixes `PYADAMAS_CODEGEN_JOBS=1`, `PYADAMAS_NO_PROGCACHE=1`, and
  `PYADAMAS_STDLIB_DIR`, and runs `asm` for O0/O2. Different assembly SHA-256
  or a failed process raises an error.
- JSON records compiler hashes, round numbers, per-sample time, RSS, and
  assembly hashes. Report the median and the median per-round change from the
  baseline. Do not infer a single-rule effect from cross-batch absolute values.

`pgo.py` provides offline PGO for single-file `x86_64-sysv` `-O2`/`-O3` entry
programs. `train` builds an instrumented executable, links a private counter
helper, runs it once, and writes a text profile bound to source, opt level,
target, and CFG. `build` consumes the profile only as layout branch
probabilities in the backend layout pass and emits no probes.

```bash
python3 tools/pgo.py train --compiler build/native/pyadamas --source src.py \
    --opt 2 --profile /tmp/hot.pgo -- 1
python3 tools/pgo.py build --compiler build/native/pyadamas --source src.py \
    --opt 2 --profile /tmp/hot.pgo --output /tmp/hot --asm /tmp/hot.s
```

- Options: `--compiler`, `--source`, `--opt`, `--target` (default
  `x86_64-sysv`), `--profile`; `train` adds `--train-exe` and trailing program
  arguments; `build` adds `--output` and optional `--asm`.
- The tool sets `PYADAMAS_PGO_*` variables for the compiler and verifies the
  consumption confirmation strictly: missing confirmation, `ignored`,
  `no_hit`, `used_branches <= 0`, CFG/block mismatch, or bypassed parallel
  codegen fail explicitly.
- `PYADAMAS_LTO=1` is rejected; PGO and LTO cannot be combined. See
  [pgo.md](../docs/design/pgo.md) and [lto.md](../docs/design/lto.md).

### Single-machine benchmarks

| Tool | Usage and notes |
|---|---|
| `abbench.sh` | `bash tools/abbench.sh [BASE_REF] [suite] [REPS]`. Compares the current workspace against a Git revision. Builds the baseline in a separate worktree, alternates measurements, reports median and p25, and builds cases with `--rebuild`. `suite` is `realistic`, `classic`, or `all`; `BURST` averages back-to-back runs; set `PYADAMAS_BIN` to the compiler under test. Requires `taskset`. |
| `quickbench.sh` | `bash tools/quickbench.sh [case ...]`. Runs the best of N runs for `bench/realistic` cases (default `queue_sim str_build`). `PYADAMAS_BIN`, `REP` (default 5), `OUT` (default `/tmp/pyadamas-quickbench`). Prints best milliseconds and the first 40 bytes of output; missing cases or build failures return nonzero. |
| `flagbench.sh` | `bash tools/flagbench.sh ENV_NAME suite_or_files [REPS] [BURST]`. Toggles one environment variable on the same compiler and source, uses separate `PYADAMAS_CACHE_DIR` and `--rebuild` per side, checks byte-identical output first, shuffles order and swaps odd/even rounds, and reports median and p25. `PYADAMAS_BIN`; default `REPS=15`, `BURST=5`. |
| `rebench.py` | `python3 tools/rebench.py --base BIN --cur BIN [--reps 7] [--case NAME]`. Builds `bench/re/bench_re.py` with both compilers using `--rebuild`, pins the first available cpuset core, alternates order with odd/even swap, and reports median/p25 percent changes. |
| `pin_ab.py` | `python3 tools/pin_ab.py ROUNDS CPU\|auto LABEL=PATH ...` (at least two candidates). Paired wall-clock A/B of prebuilt binaries using the pin-min protocol: picks a free logical CPU, pins it, runs every binary once per round in rotating order reversed on odd rounds (ABBA), and reports min, median, and median paired per-round ratio (p25/p75 covering 1.0 means noise). Requires `taskset`. |
| `multilang_bench.py` | Cross-language benchmark for `classic`, `realistic`, or `p36` suites. `--compiler`, `--json`, `--md`, `--suite`, `--source-dir`, `--lang-layout`, `--rounds`, `--max-opt`, `--pin-cpu auto`, `--rustc`, `--go`, `--cc`, `--cxx`, `--cases`, `--timeout`. CPython is only a correctness oracle; timed languages are PyAdamas, Go, C++, C, and Rust when ports exist. Reuses `bench/pinbench.py` (pinned core, warmup, interleaved rounds, wall and CPU time); median/min above 1.10 is marked noisy and excluded from aggregates. Compile/link time is measured separately. `PYADAMAS_BIN` selects the compiler. |
| `p22_bench.py` | Same-machine benchmark for opt-in pipeline passes. Compares the real `--opt-level=2 --opt=pipe` product with an explicit chain extracted from `opt_pipe_plan` (verified byte-equal), a chain inserting `sccp,gvn,dse` before `scalar_ssa`, and a third variant adding `escape`. Options `--compiler`, `--rt`, `--cc`, `--sample-dir`, `--samples`, `--variants baseline,p22,escape`, `--rounds 7`, `--warmup 1`, `--timeout 60`, `--time-budget 900`, `--min-run-ms 20`, `--json`, `--pin-cpu`, `--no-pin`, `--work-dir`. Fails closed on mismatches, timeouts, hash drift, nondeterministic output, or an existing JSON file. |
| `codon_cmp.py` | External comparison against a local Codon 0.20.7 checkout: `--rounds 5`, optional case names, `--out`. Pins the first cpuset core, swaps A/B order each round, and takes the minimum per side. Both outputs must match CPython byte-for-byte; unsupported cases are noted. |
| `strindex_bench.sh` | `bash tools/strindex_bench.sh [--size N] [--corpus FILE] [--flag-off]`. Measures non-ASCII string indexing/slicing on a synthesized mostly-ASCII corpus (default 581422 bytes) and reports wall time and peak RSS. `PYADAMAS` selects the compiler; `PYADAMAS_BENCH_OUT` selects the output directory. Exit 0 finished (judge numbers), 2 argument/build error. |
| `as_profile.py` | `python3 tools/as_profile.py [copies] [repeats]` (defaults 300 and 3). Times `check`, `asm`, `as`, and `build -O2` on `tests/run/scalar_ops_strings.py` repeated N times and prints median milliseconds. The `asm` subcommand streams megabytes of assembly to stdout and is much slower than codegen; estimate codegen as build total minus `as` minus `check`. `PYADAMAS_BIN` selects the compiler. |
| `jcc_audit.py` | Audits conditional branches crossing or ending on 32-byte (or `--align 64`) boundaries. Options `--profile`, `--callgrind FILE`, `--min-exec 100000`, `--min-taken 10000`, `--align 32`, `--suggest LO HI`, `--json`. Exit 1 when a hot and taken crossing branch exists; 0 otherwise. Requires `objdump`; `--profile` uses valgrind callgrind. |
| `jcc_layout.py` | Opt-in two-pass address-feedback padding pipeline. Subcommands `audit`, `patch`, `check`. `patch` maps hot taken crossing branches back to module cache `mod.s`, inserts `.space D,0x90` at dead points, searches D, relinks from cache, and verifies output and filtered instruction-sequence equivalence. It patches only generated module assembly; runtime `rt.o` branches are out of scope. Uses private cache directories. |
| `innerloop_pad.py` | Opt-in search for a dead-zone padding delta on hot loops of depth at least 2. Subcommand `search` with `--bench`, `--compiler`, `--cache`, `--work`, `--deltas 1-63`, `--cpu auto`, `--rounds 7`, `--finalists 3`, `--final-rounds 31`, `-o`, `--json`. Uses the `PYADAMAS_INNERLOOP_PAD` switch, paired pin-min ratios, and requires byte-identical stdout for every candidate. |
| `mn_cpu_scaling.sh` | `bash tools/mn_cpu_scaling.sh [build-dir]`. Reports vthread wall clock at M=1/2/4/8 for CPU-bound and sleep-bound workloads, plus isolated-mode scalar timing (`PYADAMAS_VT_ISOLATE=1`). `PYADAMAS` overrides the compiler path. See [mn-concurrency.md](../docs/design/mn-concurrency.md). |
| `mn_stress_loop.sh` | `bash tools/mn_stress_loop.sh [count] [M]`. Repeats the M:N stress case to count intermittent failures. |

### Network benchmarks (`netbench/`)

`tools/netbench/bench_netio.py` is a deterministic four-scenario benchmark
(`pp`, `stream`, `udp`, `fanin`) controlled by `NIO_KIND`, `NIO_PAIRS`,
`NIO_WORKERS`, `NIO_ROUNDS`, and `NIO_SIZE`; it prints integer counts.
`tools/netbench/gate.py` is the repeatable A/B gate: the same `.s` is linked
against baseline and candidate runtime objects without rebuilding the
compiler, runs alternate A/B with CPU pinning over multiple rounds, and judges
by the paired per-round median ratio (`pair_x`). Exceeding thresholds returns
nonzero. `--stability N` runs repeated stability checks across M=1/3/8.
`build_rt.sh` relinks runtime objects and `check_rt.sh` compares case outputs
between old and new `rt.o`. For matching partitions, the candidate recompiles
the core, math, network and vthread families. When the partitions differ,
set `PYADAMAS_CANDIDATE_BUILD` to the separately built candidate directory
and use `gate.py --baseline-build DIR` to compare two complete `rt.o` files.

```bash
python3 tools/netbench/gate.py --runs 7 --ms 1,3,8
python3 tools/netbench/gate.py --stability 100 --stability-only --ms 1,3,8
bash tools/netbench/check_rt.sh /tmp/netout
```

- `gate.py` options: `--worktree`, `--baseline-build`, `--out`, `--runs 3`,
  `--ms 1,3,8`, `--only SUBSTR`, `--pin auto`, `--timeout 120`,
  `--max-regress 8.0`, `--stability N`, `--stability-max-fail-pct 1.0`,
  `--stability-only`, `--json`, `--scale-max-regress 10.0`,
  `--scale-est pair|min|med`, `--scale-min-base 1.25`, `--scale-baseline FILE`,
  `--retry-rounds 2`. Exit 0 no regression beyond threshold, 1 regression or
  failure.
- `scaling.py` measures M=1/2/4/8 wall and CPU scaling (`--runs 5`, `--ms`,
  `--json`); `stress.py` runs M>1 stability, wake-latency, and functional
  consistency matrices (`--iters 100`, `--base`, `--latency`, `--functional`,
  `--json`); `bench_netlat.py` samples ping-pong RTT percentiles; `ab.py` is a
  compatibility shim forwarding to `gate.py`.
- Changes to `runtime/rt_net.c` or `runtime/rt_vthread.c` should include a
  `gate.py` table. See [net.md](../docs/design/net.md).

### Selfhost optimization and measurement harnesses

These tools compare a compiler built from the concatenated sources against a
reference compiler (pass `--stage0 build/native/pyadamas` or set
`PYADAMAS_STAGE0`). They do not modify compiler or runtime sources.

| Tool | Usage and behavior |
|---|---|
| `pa_speed_profile.py` | Subcommands `build`, `profile`, `batch`, `all`. Options `--work` (default `PYADAMAS_SPEED_WORK` or `/tmp/paspeed`), `--stage0`, `--pa`, `--pa-prof`, `--reps 3`, `--rounds 3`, `--corpus bench\|asm\|run\|all`, `--run-sample 24`, `--verify-cases 8`, `--regen`. Instruments only the L5 copy under `--work` with fail-closed anchors; `build` verifies transparency, `profile` breaks down phases, `batch` compares single-process `batch` mode with per-file CLI and verifies byte-identical output. |
| `pc_irfast_check.py` | Static equivalence check for IR text fast loading and source scanning. Options `--ir PATH` (repeatable), `--src PATH` (repeatable), `--reps 1`, `--quiet`, `--from-lower`, `--l5 PATH`, `--from-lower-limit 0`, `--strict-cpy`. Compares old and new parser fields; lower rejects in CPython are listed as `CPY-DIFF` (fails with `--strict-cpy`). Exit 0 pass, 1 mismatch, 2 input/environment error. |
| `ir_handoff_probe.py` | Read-only measurement of IR memory handoff. Subcommands `l5`, `corpus`, `all`; options `--work` (default `PYADAMAS_SPEED_WORK` or `/tmp/paspeed-r67`), `--stage0`, `--rounds 2`, `--reps 2`, `--l5 PATH`, `--dump`, `--dump-only`, `--handoff`. Build first with `pa_speed_profile.py build --work ... --regen`. Exit 0 measurement completed with matching artifacts, 1 artifact or anchor mismatch, 2 environment/argument error. |
| `selfhost_o2_asm_match.py` | Byte-exact match rate of `pa -O2` assembly against reference `-O2` assembly over `tests/compiler/asm_cases`. Options `--stage0`, `--pa`, `--work`, `--cases`, `--jobs 16`, `--refresh`, `--list`, `--diff CASE`, `--as` (GNU `as --64` per case), `--require N` (exit 1 below threshold), `--json`. Exit 0 measured, 1 `--require` missed or `--as` failure, 2 environment/build error. |
| `selfhost_o2_contract_check.py` | Checks the `--emit-level` CLI contract on a pa binary: `o0` matches no-flag output byte-for-byte, `o2` fails closed with rc=3, stderr containing `not ready`, and no `.s`, and unknown values or flags return rc=2; covers both entry forms. Options `--pa` (required), `--src`, `--json`. Exit 0 all pass, 1 failure, 2 environment error. |
| `selfhost_l5_parity.py` | Subcommands `report` (IR/asm diff classification and parity gates) and `speed` (pa pipeline vs reference `-O2` throughput). Options `--work` (default `PYADAMAS_PRODBIN_WORK` or `/tmp/prodbin`), `--stage0`, `--pa`, `--l5`, `--regen`, `--reuse`, `--json`, `--rounds 3`, `--cases 12`, `--benches`, `--no-attribution`, `--rt-o`. Both sides must receive the same absolute path. Exit 0 all gates pass, 1 differences, 2 environment/emit error. |
| `pa_o2_e2e.py` | Modes `corpus`, `bench`, `all`. Runs `tests/compiler/asm_cases` at `-O0` and `--opt-level=2`, checks fail-closed attribution and byte parity with reference IR/asm, and optionally compares `-O2` IR under the production default environment (`--prod-env-ref`). `bench` compares the pa canonical subset with reference and g++ `-O2` using pin-min wall time, callgrind Ir, and correctness; `--hybrid` separates backend-flag gaps from asm emission quality. Options `--stage0`, `--work` (default `/tmp/pa-o2-e2e`), `--jobs 12`, `--json`, `--md`, `--rounds 15`, `--pin-cpu auto`, `--no-callgrind`, `--hybrid`, `--keep`. Exit 0 measurement completed (failure details in report), 2 environment/build error. |
| `prodbin_pipeline.py` | Subcommands `build`, `canonical`, `selfapply`, `speed`, `all`. Builds production candidates (`pa_bin` from reference `-O2`, `pa_bin_o0` control), runs canonical corpus diff, self-apply fixed point (generation-1 and generation-2 asm equal, `stage2==stage3` binaries equal, behavioral equivalence), and compile-speed comparison. Options `--work` (default `PYADAMAS_PRODBIN_WORK` or `/tmp/prodbin`), `--stage0`, `--pa`, `--rt-o`, `--jobs 16`, `--limit 0`, `--regen`, `--no-o0`, `--no-determinism`, `--no-batch`, `--equiv-limit 12`, `--equiv-jobs 4`, `--no-equiv`, `--no-diag-l5-ref`, `--no-l5`, `--fresh-l5`. `--work` must be a fixed absolute path because source paths enter outputs. |
| `bootstrap_o2_fixedpoint.py` | `-O2` fixed-point harness. Subcommands `all` and phases `gen`, `build`, `caps`, `sample`, `emit_full`, `refs`, `parity`, `emit_safe`, `relink`, `det_full`, `equiv`, `summary`. Options `--work` (default `PYADAMAS_M3_WORK` or `/tmp/m3-o2-fixedpoint`), `--stage0`, `--rt-o`, `--force`, `--no-build-det`, `--sample 24`, `--equiv 6`, `--emit-timeout 3600`, `--det-full`, `--keep-artifacts`. Fixed-point criteria compare two full emissions (`A1==A2`), two relinked binaries (generation-2 and generation-3), and behavior equivalence, with a safe control chain. Large artifacts are deleted unless `--keep-artifacts`. |
| `selfhost_optpipe_check.py` | One-shot verification of the self-hosted `-O2` pipeline framework and `ifconv` port: zero regression at default path, Python reference vs pa `--opt` output, idempotence, structure checks, optional oracle diff (`--oracle PATH` or `--build-oracle`), semantic A/B, gains, and parity progress (`--no-m2` skips progress; `--m2-attr` attributes unequal cases). `--stage0`, `--cases`, `--work`, `--jobs 10`, `--no-run`, `--keep`, `--oracle-out`, `--m2-attr-json`. Exit 0 all green, 1 differences/failures, 2 environment/build error. |
| `selfhost_optspike.py` | Verifies the opt-in `--opt=fold` pass for zero regression, IR/asm size deltas, and A/B output equivalence. Options `--stage0`, `--cases`, `--corpus`, `--work`, `--jobs 8`, `--no-corpus`. Exit 0 pass, 1 mismatch/failure, 2 environment/build error. |
| `selfhost_bce_check.py` | Verifies the self-hosted BCE pass: default-path zero regression, Python reference vs pa `--opt=bce`, optional oracle diff, A/B semantics, idempotence, gain stats, optional `--pipeline` (`--opt=all`), and a corpus sample. Options `--stage0`, `--cases`, `--corpus`, `--work`, `--jobs 8`, `--oracle`, `--build-oracle`, `--no-run`, `--no-corpus`, `--no-pipeline`, `--keep`. Exit 0 all green, 1 differences, 2 environment/build error. |
| `selfhost_licm_check.py` | Verifies the self-hosted LICM pass against baseline IR/asm, Python reference, optional oracle, and A/B output. Same option shape as `selfhost_bce_check.py`. Exit 0 pass, 1 mismatch, 2 environment/build error. |
| `selfhost_irframe_check.py` | Verifies structured IR round-trip (parse to emit) across the Python reference, compiled driver, and canonical output. Options `--stage0`, `--cases`, `--work`, `--jobs 8`, `--reps 3`, `--no-compiled`, `--no-pa`, `--opt-ab`, `--keep`. Exit 0 pass, 1 mismatch, 2 environment/build error. |
| `selfhost_l4_gaps.py`, `selfhost_l5_gaps.py` | Read-only gap lists for the L4 typecheck layer and L5 whole-compiler layer. Options `--stage0`, `--pa-compiler`, `--work`, `--json`; `selfhost_l5_gaps.py` also has `--rounds 12`, `--no-chase`, `--markdown`. |
| `selfhost_gap_census.py` | Static AST census of supported and missing constructs against the pa compiler subset; no pass/fail decision. Usage `python3 tools/selfhost_gap_census.py [file ...]` (default `src/frontend/lexer.py`). |
| `selfhost_corpus_gaps.py` | Read-only corpus triage: classify canonical rejections, audit AST evidence, and validate minimal repros. Options `--stage0`, `--corpus`, `--pa-compiler`, `--work`, `--jobs`, `--limit`, `--rebuild`, `--rescan`, `--classify-only`, `--json`, `--tsv`, `--md`, `--reps 10`, `--audit`, `--explain PATH`, `--repro`, `--repro-out`, `--qdebt`, `--qdebt-json`, `--qdebt-md`. Exit 0 ok, 1 repro mismatch, 2 environment/build error. |
| `selfhost_corpus_report.py` | `python3 tools/selfhost_corpus_report.py [compiler] [case_dir] [--all] [--files]`. Summarizes canonical accept/reject counts and groups rejection reasons by first stderr line. |

## Platform and Windows

- `win_corpus.py` (native Windows only): builds with the local `pyadamas.exe`
  using `--target=win64`, runs the PE directly, and compares merged
  stdout/stderr (CRLF normalized to LF) with `# --- expect ---` and built-in
  nqueens expectations. Selection matches `selfhost_standalone.select_cases`
  (`tests/run` plus 10 fixed named cases).
  ```bash
  python tools/win_corpus.py --opt 0
  python tools/win_corpus.py --opt 2 --json build/win/win-corpus-2.json
  ```
  Options: `--compiler` (default `build/win/pyadamas.exe`), `--runtime`
  (default sibling `rt_win64_full.a`), `--opt 0|2|3` (default 2), `--jobs`,
  `--timeout 30`, `--compile-timeout 180`, `--subset micro|smoke`, `--core`
  (REQUIRED+EXTRA core set; cannot combine with `--subset` or `--case`),
  `--case NAME` (repeatable), `--with-openblas`, `--with-curl`, `--work`,
  `--modcache`, `--fast-cc`, `--json`, `--no-bundle`, `--bundle-size 32`.
  Skip reasons are explicit and never counted as passed: tag `posix-only` maps
  to `posix-only`; `requires-openblas` or `requires-curl` apply unless opted
  in; `requires-symlink` maps to `symlink-privilege` when the process cannot
  create symlinks. `verify_report` rejects undeclared skip reasons, count
  mismatches, or compiler/runtime hash drift. Exit 0 no failures, 1 otherwise.
  On non-Windows hosts it exits with an error.
- `win_smoke.py`: `python tools/win_smoke.py [compiler] [--jobs N]
  [--fast-cc PATH] [--modcache DIR]`. Default compiler is
  `build/win/pyadamas.exe`. Runs 29 cases at O0 and O2 plus 2 argument/exit
  smoke checks (60 items), checks `deps --json` target `x86_64-win64`, checks
  `check`, uses an isolated module cache, and uses CPython or expect blocks as
  oracle. `PYADAMAS_TEST_JOBS`, `PYADAMAS_CC`, and `--fast-cc` affect
  parallelism and linking. Exit 0 pass, 1 failure.
- `win_fastcc.py`: shared Windows link accelerator library. It prepares a
  content-hash-cached `fastcc.exe` and precompiled `stdlib/*_glue.o`, calls
  `rust-lld`/`ld` directly, and falls back to gcc on unknown arguments, missing
  libraries, or no linker. Callers inject via `PYADAMAS_CC`/`PYADAMAS_WIN64_AS`
  or `fastcc_env()`. Environment: `PYADAMAS_WIN64_LLD`,
  `PYADAMAS_FASTCC_CACHE`, `PYADAMAS_NO_FASTCC=1`.
- `win64_corpus.py`: Linux-side cross-build and Wine comparison for real Win64
  PE output. Options `--cc`, `--compiler`, `--runtime`, `--work`, `--json`
  (required), `--jobs 8`, `--timeout 35`, `--case NAME`. Runs both O0 and O2
  over the full corpus unless `--case` is given; checks `MZ`, links against
  `rt_win64_full.a`, and reports states such as `build_error`, `timeout`,
  `runtime_error`, or `mismatch`. Exits nonzero if any case is not `ok`.
- `check_win64_target.sh`: checks Win64 asm/object emission, PE32+ linking,
  optional Wine run, and explicit missing-runtime error. Environment
  `PYADAMAS_BIN` (default `build/native/pyadamas`), `PYADAMAS_WIN64_AS`,
  `PYADAMAS_CROSS_CC`. Skips with exit 0 when the MinGW assembler or compiler
  is unavailable; exits 1 on check failure.
- `build_win64_rt.sh`: standalone parallel build of `rt_win64_full.a` (CMake
  cross-builds now compile the runtime as per-object rules with depfiles and
  PCH dependencies instead of calling this script). Environment overrides
  `CC`, `SRC_DIR`, `OBJ_DIR`, `OUT`, `AR`, `JOBS` (capped at 16),
  `LAUNCHER`, `WIN64_SEED_RT`, `WIN64_NATIVE_CLANG`. Rebuilds only stale
  objects from depfiles, archives exactly the current source list, and falls
  back to Clang when native PE TLS is required.
- `check_arm64_target.py`: `python3 tools/check_arm64_target.py COMPILER`.
  Compares Linux AArch64 ELF objects and programs under QEMU with CPython for
  the scalar subset.

## Diagnostics and debugging

| Tool | Usage and behavior |
|---|---|
| `bisect_passes.py` | `python3 tools/bisect_passes.py [--linear] [--timeout 120] [--json FILE] -- COMMAND ...`. Locates a failing `-O2` pass prefix by running a deterministic command with a fresh module cache per probe. Signals, timeouts, and invalid traces abort the search. Binary search assumes failure persists through longer prefixes; use `--linear` for transient failures. Exit 0 triggering boundary found, 1 no boundary, 2 log/signal/timeout/command error. A boundary is not a root-cause proof. |
| `audit_dict_writes.py` | Audits `PYADAMAS_AUDIT_DICT_WRITES` logs (`=1` logs to stderr; `=<path>` appends to a file). Criterion: every lower write must have an earlier front write for the same `(pid, ClassInfo*)`; front reads that observe a value set only by lower are listed separately. Options `log`, `--json`, `--max-detail 20`, `--selftest`. Pass `--rebuild`, otherwise cache hits skip front/lower and the log stays empty. Exit 0 PASS, 1 FAIL, 2 INCONCLUSIVE or usage error. |
| `decfuzz.py` | `python3 tools/decfuzz.py [seed] [spec_count]`. Differential decimal fuzzing of `stdlib/decimal.py` against CPython 3.14; the golden side replaces `Decimal(float)` with `Decimal(repr(float))` to match the compiler's shortest-repr float construction. Exit 0 all match, 1 difference or process failure. |
| `decexpect.py` | `python3 tools/decexpect.py tests/run/NAME.py ...`. Generates `# --- expect ---` blocks for decimal tests using CPython 3.14 with the same float-construction shim. |
| `bigfuzz/` | `python3 tools/bigfuzz/big_fuzz.py [driver] [cases]` (default driver `build/big_fuzz`, 4000 cases). Differential fuzz of the big-integer runtime against CPython covering arithmetic, bitwise, shift, power, conversion, formatting, and parse operations. `big_fuzz.c` is the driver; `big_unit.c` is a standalone runtime unit test. Exit 0 all match, 1 mismatch, crash, or line-count mismatch. |
| `run_targeted_asan.sh` | `bash tools/run_targeted_asan.sh [--build-dir DIR] [--jobs N]`. Builds `pyadamas_rt_asan` on demand and runs 20 core memory/RC/GC/container/dispatch cases at `-O0` ASan plus `closure_cycle_gc_skips_finalizer.py` and `optional_int_none_zero.py` at `-O2` ASan, comparing against `# --- expect ---`. Uses `PYADAMAS_BUILD_DIR` and `BUILD_JOBS`. Exit 0 all pass, 1 mismatch, 2 missing compiler or usage error. See [debugging.md](../docs/development/debugging.md) and [GC](../docs/design/gc.md). |
| `tsan_build.sh` | `bash tools/tsan_build.sh TEST.py OUT_BIN [build-dir]`. Builds the runtime C with ThreadSanitizer and links one generated program for M>1 race detection; generated assembly is not instrumented. Run with `TSAN_OPTIONS='halt_on_error=0'` and optional `PYADAMAS_VT_ISOLATE=1 PYADAMAS_VT_M=8`. See [mn-concurrency.md](../docs/design/mn-concurrency.md). |
| `frontend_baseline.sh` | `bash tools/frontend_baseline.sh [stdlib_dir] [compiler]`. Collects frontend `check` pass counts over a CPython standard library across syntax, default, lenient/no-imports, and imports modes. |
| `test_audit.sh` | `bash tools/test_audit.sh [--hash]`. Informational audit of test scale, duplicate names, and normalized content hashes to find merge/delete candidates. |
| `clean_cache.sh`, `sync-server.sh` | See [Core workflow](#core-workflow). |

### LSDA reference (`lsda_ref/`)

Reference implementation and byte-level ground truth for `.eh_frame`/LSDA
layout. Uses only g++/binutils/Python and never touches `build/`. See
[exceptions.md](../docs/design/exceptions.md).

- `gen.sh`: rebuild LSDA reference artifacts and decoded dumps into the
  generated `out/` directory under `tools/lsda_ref/`.
- `check.sh`: reproducible hard assertions: recompiles reference and
  hand-written mini cases, re-decodes with `decode_eh_lsda.py`, compares
  against bytes hard-coded in `check_assert.py`, and asserts the link matrix
  for encodings.
- `decode_eh_lsda.py OBJ [--json] [--raw-hex HEX]`: decode `.eh_frame` and
  LSDA byte-by-byte from an ELF64 relocatable object.
- `check_assert.py`: assertion set consumed by `check.sh`.
- `crosscheck_m2.sh`: independent cross-check of LSDA bytes emitted by the
  hand-written fixtures under `tests/exc/z1_rt`; recompiles, decodes, compares
  PIE/non-PIE `.eh_frame` bytes, and runs the real `__gxx_personality_v0`.
- `mini*.S`, `probe_*.cpp`, and `crosscheck_m2/`: hand-written fixtures.
- `FINDINGS.md` and `CROSSCHECK_M2.md`: byte-level findings and cross-check
  results.

## Release helpers

| Tool | Usage and notes |
|---|---|
| `make_release.sh` | `bash tools/make_release.sh [native-build-directory]` (default `build/native-release`). Verifies `bootstrap/build.json` binary hash and dotted numeric version, stages with `cmake --install`, creates `pyadamas-<version>-linux-x86_64.tar.gz` with `README.md`, `LICENSE`, `NOTICE`, and `manifest.json`, and runs an unpacked `-O0`/`-O2` smoke. Writes the archive and `.sha256` to `PYADAMAS_DIST` or `dist/`. Exit 2 for usage or missing/invalid build metadata; nonzero for hash mismatch, invalid version, or smoke failure. |
| `make_release_win.py` | `python tools/make_release_win.py [build-directory]` (default `build/win`). Same checks for `pyadamas.exe`; creates `pyadamas-<version>-windows-x86_64.zip` with unpacked `bin/pyadamas.exe` smoke at `-O0`/`-O2`; writes `.zip` and `.sha256` to `PYADAMAS_DIST` or `dist/`. Exit 2 manifest/version error, 1 smoke failure. |
| `nightly_t5.sh` | Unattended release gate wrapper. Runs `checkall.sh --release` by default or `--smoke` with `--quick`; uses `flock` so only one run per checkout executes. Options `--dry-run`, `--quick`, `--wait[=SEC]`, `--base REV`, `--jobs N`, `--transfer DEST`, `--push`, `-h/--help`. Environment `NIGHTLY_DIR` (default `build/nightly`), `NIGHTLY_JOBS` (16), `NIGHTLY_BASE` (`origin/master`), `NIGHTLY_LOCK_WAIT`, `NIGHTLY_KEEP_DAYS` (14; 0 disables cleanup), `NIGHTLY_TRANSFER`, `NIGHTLY_PUSH_CMD`, `PYADAMAS_BUILD_DIR`, `NIGHTLY_LOCK`, `NIGHTLY_TMPDIR`. Artifacts go to `build/nightly/run-<timestamp>/` (`gate.log`, `result.json`, `failure/`) with a `latest` link; no transfer or push by default. Exit 0 pass, 1 gate failure, 2 usage/environment error, 4 gate passed but transfer/push failed, 75 lock busy. |
| `ci_selfhost.sh` | CI entry: `bash tools/ci_selfhost.sh [options]` runs `bash tools/checkall.sh --merge "$@"`. |
| `selfhost_seed.sh` | Compatibility wrapper: delegates to `bash bootstrap/bootstrap.sh "$@"`. |
| `selfhost_switch.sh` | Compatibility wrapper: `--build` runs `bootstrap/bootstrap.sh`, `--verify` runs `tools/checkall.sh --merge`, `--help` prints usage, and other arguments return 2. Rollback is not automatic. |
| `pyadamas_selfhost.sh` | Independent compatibility lane for canonical emitter settings and no secondary driver. Locates the driver from `PYADAMAS_SELFHOST_BIN`, a sibling `pyadamas-selfhost`, or `build/native/pyadamas`. Sets `PYADAMAS_NO_FALLBACK=1` and, for `build`/`build-batch`/`asm`/`run`, forces canonical environment settings and `CANON_IR_TEXT=1`. Exits 2 when the compiler is unavailable or when `PYADAMAS_FORCE_STAGE0=1` or `PYADAMAS_SELFHOST=0` is set. |
| `selfhost_train.py` | Single-host validation train over committed snapshots; never advances a branch. Subcommands `freeze REV`, `submit [REVS...] [--base] [--mode micro\|smoke\|merge\|full] [--label]`, `run [--once\|--watch] [--lane all\|fast\|gate] [--batch-size 4] [--split] [--jobs 8] [--build-jobs 6] [--timeout 1800]`, `status [--limit 20] [--json]`, `verify RUN REV [--base] [--full]`. State lives under `build/selfhost-train`; workers use `PYADAMAS_TRAIN_REF_CACHE` and `PYADAMAS_TRAIN_SPLICE_CACHE`. |
| `bootstrap_fixedpoint.sh` | Fixed-point probe from reference to stage1 and stage2: builds stage1 from the splice, checks functional and canonical parity, and probes stage2 self-application. Options `--stage0`, `--rt-o`, `--o-level`, `--max-cases N`, `--quick`, `--no-canonical`, `--work`, `--keep`, `--json`. Exit 0 stage1 verified and stage2 probe consistent, 1 failures or silent output, 2 environment/argument error. |
| `bootstrap_fixedpoint2.sh` | Fixed-point bootstrap harness: compares gen-1 and gen-2 compiler asm byte-for-byte, gen-2 and gen-3 linked binaries, and runtime/behavior parity. Options `--stage0`, `--rt-o`, `--o-level`, `--mode canonical\|native\|auto`, `--amalgam`, `--extra-src`, `--smoke-case`, `--corpus`, `--corpus-limit`, `--cc-flags`, `--work`, `--keep`, `--json`, `--selftest`, `--expect-not-ready`, `--require-fixedpoint`, `--fixedpoint`, `--full-equiv`, `--equiv-e2e`, `--equiv-bench`, `--equiv-mode`, `--no-equiv`, `--integrated-as`, `--standalone`, `--cache-dir`, `--no-cache`, `--keep-on-fail`, `--inject-diff p2\|bin\|equiv`. Clears inherited `PYADAMAS_*` variables, uses an isolated cache root, and uses a fixed intermediate object path so random temporary names never enter `.symtab`. Exit 0 verified, 3 not ready (fail-closed), 1 failure, 2 argument/environment error. Environment: `BOOTSTRAP_STAGE0`, `BOOTSTRAP_RT_O`, `CHECKALL_EQ_JOBS` (1), `CHECKALL_SELF_GC_MB` (2048), `CHECKALL_CODEGEN_JOBS` (1), `PYADAMAS_TRAIN_SPLICE_CACHE`. |
| `ccache_setup.sh` | `bash tools/ccache_setup.sh [--apply] [--stats] [--env [github]]`. Inspects, configures, or emits ccache environment settings. Default build auto-detects ccache (`PYADAMAS_USE_CCACHE=ON`). Recommended settings: `max_size=20G`, compression, hard links. `--env` emits cross-worktree settings; `--env github` emits an `actions/cache` snippet. |
| `ccache_wrapper.sh` | CMake compiler launcher used when `PYADAMAS_USE_CCACHE=ON`. Supplies `CCACHE_BASEDIR=<repo root>`, `CCACHE_NOHASHDIR=1`, `CCACHE_COMPRESS=true`, and `CCACHE_COMPILERCHECK=content` before `exec ccache "$@"`; explicit user variables win. `PYADAMAS_CCACHE_BASEDIR` overrides the repo root. Disable with `-DPYADAMAS_USE_CCACHE=OFF`. |
