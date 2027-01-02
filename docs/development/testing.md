# Testing and Gates

Daily builds, behavior verification, and release self-bootstrap are separate operations. "Self-build" in this document means: after a candidate compiler is generated, that candidate compiles the compiler itself. It does not include building the candidate from the seed, nor compiling test programs.

The entry point is `bash tools/checkall.sh` (which forwards to `bootstrap/gate.py`); authoritative options are `python3 bootstrap/gate.py --help` and `--plan`.

## Command tiers

| `bash tools/checkall.sh` argument | Extra self-builds | Purpose |
|---|---:|---|
| `--dev` | 0 | Build the local compiler and runtime only; does not report tests as passing |
| no argument or `--smoke` | 0 | Local CTest, layout, tools, and dual-tier smoke checks; this is the default tier |
| `--micro` / `--case name.py` | 0 | Small dual-tier set or named cases; `--case` can be repeated |
| `--quick` | 0 | Local core regression |
| `--light` | 0 | Full dual-tier corpus and oracle comparison; no fixed point, no cold self-build |
| `--merge` | 1 | Cold-build 22 units from the current source with no cache and verify the new compiler; the candidate also runs the `REQUIRED+EXTRA` core dual-tier corpus (currently 322 cases) and the full oracle comparison; use `--light`/`--release` for the full dual-tier corpus |
| `--release` / `--full` | 3 + 3 | Additionally requires monolithic and production-partition three-generation, no-cache, byte-for-byte fixed points and full behavior equivalence |
| `--win64` | Candidate plus two rebuilds; compare stage 2 with stage 3 | Standalone acceptance tier for native Windows hosts only: layout, `win_corpus` policy unit tests, native CTest (3 items), `win_smoke` (60 items), Win64 O0/O2 full corpus, and Win64 native three-generation fixed point |

- **`--merge` cannot be combined with other tiers**: `--merge --dev/--micro/--smoke/--quick/--light/--fixedpoint/--case` reports an argument error immediately and does not silently degrade to a subset. `--merge --full` (and `--merge --full --both`) is still equivalent to the release tier.
- **O0/O2 corpus tiers**: the flexible O0/O2 lane of `--merge` runs only the `REQUIRED+EXTRA` core set so that pre-merge feedback stays usable under a shared budget; the full `tests/run` dual-tier corpus still runs in `--light`, `--release`, and `--win64`. Report validation checks the exact case list for each mode, so the core set is never passed off as the full set.
- **`--win64` is an independent native Windows tier, not a Win64 alias for `--merge`**: it can only be used standalone (optionally with `--jobs/--no-build/--plan`) and cannot be combined with `--merge/--full/--case` or link/fixed-point switches; on non-Windows hosts only `--win64 --plan` is allowed to view the plan, while actual execution errors out. The default build directory for `--win64` is **`build/win`** (`PYADAMAS_BUILD_DIR` overrides it), and the report is written to **`gate-win64.json`**, never `gate-merge.json`.
- `--fixedpoint` checks the monolithic fixed point alone, `--fixedpoint --units` the production partition, and `--fixedpoint --both` both. `--units`, `--both`, and `--integrated-as` are explicit fixed-point options and cannot be used to speed up a single merge; single-chain releases are not supported.
- `--plan` only lists the plan. `--jobs N` sets the concurrency budget (defaults to `BUILD_JOBS` or available CPUs; `--plan` prints the actual allocation, and merge/light/full may reduce slots under the shared budget on large machines). `--base REV` only validates that the baseline exists and does not trim the corpus. `--no-build` skips the build when the target is ready (except for `--dev`). By default `--merge` reuses an isolated build-batch parent compiler process at O0/O2 to avoid per-case startup cost; `--no-resident` disables this. Program results and standalone packages are still verified per case, and total concurrency remains bounded by the `--jobs` slots.
- The default build directory is `build/native` (`build/win` for `--win64`); `PYADAMAS_BUILD_DIR` selects an independent build directory. **Do not share a report directory between concurrent acceptance runs** (the gate currently has no directory lock).

```bash
bash tools/checkall.sh --dev              # build only
bash tools/checkall.sh --micro            # small dual-tier set
bash tools/checkall.sh --case scalar_ops_strings.py
bash tools/checkall.sh --plan             # show the plan / whether a self-build is needed
bash tools/checkall.sh --merge            # pre-merge: one cold self-build + core dual-tier corpus and full oracle comparison
bash tools/checkall.sh --release          # release: two independent three-generation cold fixed points
bash tools/checkall.sh --merge --full --both   # equivalent to --release

ctest --test-dir build/native --no-tests=error --output-on-failure   # Linux: 8 items
ctest --test-dir build/win --no-tests=error --output-on-failure      # native Windows: 3 items
bash tests/check_size.sh

# Native Windows local acceptance (no WSL required):
python bootstrap/gate.py --win64 --jobs 8
# or: bash tools/checkall.sh --win64 --jobs 8
```

CTest item counts differ by platform: Linux registers 8 items (3 runtime tests + compiler smoke + 4 Python-driven tests), while native Windows registers 3 items (compiler smoke + `pyadamas_value_and_handoff` + `pyadamas_register_liveness`); `ctest --test-dir <build> -N` is authoritative. `pyadamas_vector_paths` and `pyadamas_application_paths` assert SysV/AT&T assembly text labels (such as `.Lstream_pack_`, `.Lchar_run_`, and `imulq .Ldivm_`); the Win64 backend has no corresponding labels, so they are mounted only under `NOT WIN32`. The two scripts mounted to Windows normalize CRLF to LF when comparing CPython reference output with program output; the `os.path.join` case in `test_p0_regressions.py` expects the fixed value `aa/bb` (PyAdamas `os.path.join` uses `/` on all platforms), so its expected value no longer drifts with the host Python platform separator.

`tools/checkall.sh` and `tests/check_size.sh` probe the candidate interpreter before invoking it, automatically skip the Windows `WindowsApps/python3` store placeholder stub that returns exit code 49, and fall back to an available `python`; Windows Git Bash therefore does not need a manual `python3` shim.

## Reports and artifacts

- The merge-tier `selfbuild.json` records one fresh self-build's 22 units, the candidate and runtime identity, and execution results; its conclusion is `selfbuilt`, not `verified`.
- `gate-merge.json` and `gate-full.json` are stored separately. Judge results by the current command's exit code and the matching tier report; do not treat old fixed-point reports left in the directory as current results.
- **Snapshot fingerprint.** Every `gate-*.json` report carries `fingerprint` and `snapshot_clean`: `git_head`, `git_dirty`/`dirty_paths`/`dirty_count` for compiler-relevant inputs (`src/`, `runtime/`, `stdlib/`, `bootstrap/runtime_selfhost*.py|*.c`, `bootstrap/runtime_signatures.py`, `bootstrap/seed.lock`, `bootstrap/pa_jobs_win.c`, `bootstrap/compact_rt.ld`, `tools/selfhost_manifest.py`, `tools/compiler_layout.py`, `CMakeLists.txt`), the pinned seed from `bootstrap/seed.lock` next to the seed recorded in `build.json` (`seed_sha256`/`seed_commit` vs `build_seed_*`), the manifest-ordered shard digest (`shards_sha256` from `python tools/selfhost_manifest.py --shards-sha256`, stored in `build.json` since the fingerprint change), `source_sha256`/`binary_sha256`/`rt_sha256` copied from `build.json`, `started_at`, and tool versions (`cc`, `ld`, `cmake`, `python`, `host`). Collection costs about 0.6 s on Windows (git calls plus three `--version` spawns) and runs once at gate entry, not per lane or per case.
- **Freshness is fail-closed at gate entry.** Before any lane starts, `gate.py` refuses (exit before the first build/lane) when `build.json`'s `seed_sha256`/`seed_commit` differ from `bootstrap/seed.lock`, or when `build.json`'s `shards_sha256` is missing or differs from the current shard digest (sources edited after the last build; a `build.json` from an older build script has no `shards_sha256`). `--merge`/`--full`/`--fixedpoint`/`--win64` are strict tiers and additionally require a clean git tree and git metadata; `--allow-dirty` overrides only the dirty-tree refusal and records `dirty_override=true`, `snapshot_clean=false`. Non-strict tiers (`--smoke`, `--micro`, `--quick`, `--case`, `--light`) still record the fingerprint and only warn. Treat a report as release evidence only when `snapshot_clean=true` and `failures=[]`.
- **Stable report names plus history.** Report files keep their fixed names (`gate-merge.json`, `gate-win64.json`, …) for existing consumers; `write_report` also atomically stores a copy under `<build-dir>/history/<commit12>-<name>` (for example `history/a0860764abcd-gate-merge.json`; `nogit-…` when no commit is available).
- `--win64` writes `gate-win64.json` and also produces `bootstrap/win64-fixedpoint.json` plus `win-corpus-0.json` / `win-corpus-2.json`. `gate.py` validates that: the compiler and runtime sha256 match their values before the run and the compiler matches `bootstrap/build.json`; the two corpus reports' case lists are **exactly equal, file by file**, to `selfhost_standalone.select_cases(full=True)` (currently 1032 files); `ok + skipped == selected` with no failure status; skip reasons come only from the fixed whitelist (`posix-only`, `requires-openblas`, `requires-curl`, `symlink-privilege`); and the fixed-point lane not only requires `verify_win64.py` to exit 0, but also re-checks `win64-fixedpoint.json` for `passed=true`, `stage1` equal to the current compiler hash, and equal `source`/`objects`/`binary` across stage2/stage3.
- Boundary between `--win64` and Linux `--merge`: `--win64` does not include the Linux `.s` golden-byte comparison (`oracle`), SysV-specific backend/RA unit tests, the `--mode=native` `-ldl -lpthread` link path, or POSIX-only corpus cases. It replaces the single cold self-build with a Win64 native three-generation fixed point. **Therefore a green `--win64` proves Win64 native semantics, bootstrap fixed point, and cross-platform corpus behavior; it must not be reported as Linux `--merge` passing.** Cross-platform merging still depends on Linux `--merge` (or the GitHub CI `ubuntu-latest` job).
- `--plan` does not build or run checks; it is used to confirm which lanes will run and whether a self-build is needed.

## Native Windows acceptance (`--win64`)

### What runs and how it is judged

`bash tools/checkall.sh --win64` (on Windows, `python bootstrap/gate.py --win64` can also be run directly) first runs a Ninja build for `build/win` (the Win64 acceptance flow requires a full `rt_win64_full.a`, built by the `pyadamas_rt_win64` target from the shared C parts plus the self-hosted runtime modules compiled to COFF), then runs 7 lanes concurrently and writes `build/win/gate-win64.json`:

- `layout`: `bash tests/check_size.sh` (compiler split contracts and 1200-line limit, Linux runtime unit coverage and advisory runtime sizes).
- `test_win_corpus`: `python tools/test_win_corpus.py` (pure-logic unit tests for `tools/win_corpus.py` skip classification and the `verify_report` validator, 4 tests).
- `ctest`: `ctest --test-dir build/win --no-tests=error --output-on-failure` (native **3 items**). On Windows the `pyadamas_value_and_handoff` group has a 900-second timeout: P0 cases have been migrated into the unified table-driven manifest (`tests/table/manifest.json`, executed through `tools/table_suite.py`, with `PYADAMAS_TEST_JOBS` overriding concurrency); per-assertion timeouts, subprocess timeouts, and the Linux 180-second cap are unchanged.
- `win_smoke`: `python tools/win_smoke.py build/win/pyadamas.exe` (**60 items**).
- `fixedpoint`: `python bootstrap/verify_win64.py build/win --jobs <fp_jobs>`: uses the current `pyadamas.exe` as stage1 to generate stage2, then stage2 to generate stage3 (2 fresh generations), with 22 units and `PYADAMAS_NO_CACHE=1` giving zero cache hits; the 22 object files and the PE executable of stage2/stage3 are byte-identical; writes `build/win/bootstrap/win64-fixedpoint.json`. `gate.py` additionally checks `passed=true`, `stage1 == compiler sha256 before the run`, and equal `source`/`objects`/`binary` for stage2/stage3.
- `O0` and `O2`: `python tools/win_corpus.py --opt 0|2` compiles with the current `pyadamas.exe build --target=win64` and runs the PE directly (checking the `MZ` header); it merges stderr against `# --- expect ---` (`nqueens` has fixed `"14200\n"`), injects the same per-case compile/run environment variables as Linux `--merge` via `matrix.case_env` (such as `PYADAMAS_TYPE_TAGS`, `PYADAMAS_LANG_GAPS`, and `PYADAMAS_VT_ISOLATE`), and provides a `tests/` junction and a `README.md` copy in the working directory; the two fixed-port/directory cases are serialized by a lock within the same process. Compile failure, non-zero exit, timeout, output overflow, or stdout mismatch fails the lane.

The full corpus calls `selfhost_standalone.select_cases(full=True)` directly (the same as Linux `--light`/`--release`; it grows and shrinks with `tests/run`): currently **1032** files = 1022 `tests/run/*.py` files plus 10 fixed named special cases (`nqueens` and 9 under `tests/compiler/standalone_cases`). Report validation is strict: `selected` and the filename list exactly match the full set, `totals` contains only `ok`/`skipped` and `ok + skipped == selected`, skip reasons come only from the fixed whitelist, the sha256 of the compiler and `rt_win64_full.a` match before and after the run and across reports, and `build/win/bootstrap/build.json`'s `binary_sha256` matches the compiler. The Windows host currently lacks symlink creation privilege (the process probe fails), so the 3 `requires-symlink` cases are recorded as `symlink-privilege` skipped; on Windows machines with developer mode or administrator privilege, those 3 automatically become real runs and are no longer skipped.

### Current measured baseline: native Windows

- Machine and tools: Intel64 with 32 logical CPUs, Windows `10.0.26300`, host Python 3.14.11, MinGW-w64 GCC 16.2.0, CMake + Ninja.
- `python bootstrap/gate.py --win64 --no-build` (jobs=16): **exit code 0**, total time **61.37s**, `gate-win64.json` has `failures=[]` and `fixedpoint_passed=true`; `binary_sha256=3f450f0ba97b28c8badcab8c9e89d4c1cf4b57b76d04b217edbb5a553c955100`.
- Lanes (measured on an earlier 939-case corpus): `layout` passed (188 source files <=1200 lines, `selfhost_split_check: OK`, 14.19s); `test_win_corpus` 4/4; `ctest` **7/7** (13.60s); `win_smoke` **60/60** (10.01s); `fixedpoint` passed (22 units with zero cache hits, stage2/stage3 objects and PE byte-identical, 49.88s); `O0` and `O2` both `selected=939, ok=921, skipped=18, failed=0` (44.27s / 48.88s; skip reasons: `posix-only` 11, `symlink-privilege` 3, `requires-openblas` 2, `requires-curl` 2).

### Current measured baseline: Linux `--merge` under WSL

- `python3.14 bootstrap/gate.py --merge --jobs 4` (WSL Debian, independent copy on native ext4 at `/tmp/pa-gate` with the same contents as the source tree): **exit code 0**, `Native gate: 103.03s; failed=[]`; `binary_sha256=c21d5f7a0aa404c3b5a50bf884c84cf9a1950f625396dc89f5cea51735cc7baf` (matches the `/mnt/d` build).
- Key lanes: `oracle` (asm 572 + e2e 36 + io 10 + e2e_neg 26 + io_neg 3 all passed, 27.21s); `semantic_diff` 24 programs / 0 failures (13.71s); `selfbuild` passed (22 units in a single cold self-build, 44.49s); `O0`/`O2` each 206 cases + 10 specials all ok (42.18s / 42.18s); `test_codegen` 41 OK (18.42s); `layout` (3.03s); CTest 8/8 passed (13.16s).
- Notes: running the same tier directly on `/mnt/d` (9p filesystem) makes `semantic_diff` finish only 18/24 programs within its 120s budget (0 failures) and therefore fail; inside WSL, `python3` is 3.13, so `python3.14` must be used or several unit tests fail with `NameError` from PEP 649 deferred annotations.

## Semantic diff

For daily development, run `python3 bootstrap/semantic_diff.py --dev` from the repository root. This first invokes `bash tools/checkall.sh --dev`, then runs 16 fixed programs and 2 seeds for each of 4 generator families, 24 programs in total. **Build and verification share a 235-second budget**; a timeout returns 2 and never reports green after skipping remaining cases. The original `checkall.sh --dev` still only builds.

```bash
python3 bootstrap/semantic_diff.py --dev                       # build + small set
python3 bootstrap/semantic_diff.py --seeds 0                   # already built: matrix only
python3 bootstrap/semantic_diff.py --asan --seeds 0            # on demand: fixed dual-tier matrix + leak check
python3 bootstrap/semantic_diff.py --seed 0 --seeds 32         # manually extend to 144 programs
python3 bootstrap/semantic_diff.py --seed 7 --seeds 1 --only branches-7 --shrink 24
```

- `--asan` uses the configured local build directory, builds `pyadamas_rt_asan` on demand, and enables ASan, leak checking, and a 1 MiB GC threshold only for native programs. The report records the actual `rt_asan.o` digest, and building the runtime counts toward the total budget; without the flag the instrumented runtime is not built.
- The [matrix and generators](../../tests/diff/semantic_cases.py) cover signed floor division and modulo, dynamic singletons, slicing, map updates, aliasing and bounds, closures, evaluation order, exceptions, generator close, and async cleanup. Generators are seeded independently by family name and seed and produce bounded integer expressions, container operations, branch/loop programs, and iterator programs. Only common semantics are compared; [declared differences](../reference/compatibility.md) are not a promise of CPython equivalence.
- The [runner](../../bootstrap/semantic_diff.py) uses CPython as the reference, builds and executes native O0/O2 artifacts, and compares exit status and full stdout bytes. Samples print exception types and cleanup order explicitly; stack trace text is not compared. Return 0 means all samples agree; 1 means a difference, singleton timeout, or reference failure (classified); 2 means the overall budget was exhausted or a tool error occurred.
- Reports go to an isolated `semantics-*` subdirectory of the build directory by default; `--build-dir` or `PYADAMAS_BUILD_DIR` selects the build, and `--out` selects a new report directory. The report includes interpreter versions, candidate/runtime/source digests, and both tiers' results. Failures keep the original program; `--shrink N` tries at most N reduced candidates only for reproducible, non-timeout compiler differences, then replays once. It requires the reference program to still succeed, the failure kind in both tiers to be unchanged, and checks the first differing line or compile diagnostic. The result is not guaranteed to be globally minimal.
- `--merge` and `--release` additionally run the fixed small set (single slot, 120-second budget) and the runner unit tests, without large-scale generation or shrinking. The development budget does not include independent merge and release acceptance.

## Compile diagnostics and optimization pass debugging

`check` and `asm` support `--diagnostics=json`. Text diagnostics remain the default. Source errors are written to stderr line by line with fields `severity`, `code`, `stage`, `path`, `range`, `message`, and `hint`. Lines and columns are 1-based, and the end position is exclusive. The lexer uses the scan cursor, the parser locates the current token (decoded strings mark only the starting character), and lowering marks the whole line when it has a current line. When there is no reliable location, `range` is `null`. CLI usage, external tools, and standalone trace logs are not part of this format.

| Code | Stage |
|---|---|
| E1001 / E1002 / E1101 | Lexing / syntax / desugaring |
| E2001 | Lowering and semantic checks |
| E3001 / E3002 / E3101 | IR verification / optimization / backend |
| E4001 / E4005 / E4006 / E4101 | Debug options / input / stage snapshot / module resolution |

```bash
build/native/pyadamas check --diagnostics=json example.py
trace_dir=$(mktemp -d)
PYADAMAS_VERIFY_IR=2 PYADAMAS_DUMP_DIR="$trace_dir" PYADAMAS_PASS_TRACE=1 \
  build/native/pyadamas asm -O2 -o example.s example.py
PYADAMAS_PASS_LIMIT=2 build/native/pyadamas check -O2 example.py
python3 tools/bisect_passes.py --json report.json -- build/native/pyadamas check -O2 example.py
```

- `PYADAMAS_VERIFY_IR=1` verifies pipeline input and every pass output, and verifies the lowering result when there is no optimization; `2` additionally parses and re-emits the canonical IR text and requires byte-identical output. This check does not prove that execution results are equivalent before and after optimization.
- `PYADAMAS_DUMP_DIR` must be an existing writable directory; use a fresh empty directory for each invocation. It saves the entry's `parse.ast`, `desugar.ast`, `lower.ir`, and `output.s`, and with optimization also `input.ir`, `pass-<index>-<pass-name>.ir`, and `optimized.ir`. Files with the same name are overwritten and old snapshots are not cleaned up. Contents may include source code and literals.
- `PYADAMAS_PASS_TRACE=1` writes the four stages and the time (microseconds) of each actually dispatched pass to stderr. Pass timing excludes post-verification and snapshots. Do not combine it with JSON diagnostics. `PYADAMAS_PASS_LIMIT=N` runs only the first N passes of the entry's default optimization pipeline (`-O2` 32 passes, `-O3` 33 passes), counting repeated passes separately; 0 still keeps the lowering and backend policy of the selected tier and is not O0. Dependent modules are not truncated.
- The [bisect tool](../../tools/bisect_passes.py) uses an independent cache per run, requires the command to compile a single entry, forwards stderr, returns 0 when correct, and returns non-zero when the failure reproduces. For wrong-value problems, wrap compilation, execution, and result comparison. It assumes by default that after a failing prefix all longer prefixes also fail; add `--linear` when that does not hold. Exit 0 means a triggering boundary was found (not a proof of root cause), 1 means no boundary, and 2 means a log, signal, timeout, or command error.
- [Architecture negative cases](../../bootstrap/test_arch_contracts.py) cover transitive dependencies, state isolation, IR round-trip, analysis cache, ABI, and ownership; [tool negative cases](../../bootstrap/test_bisect_passes.py) cover non-contiguous traces, duplicate passes, endpoints, and non-monotonic failures. Both are reported independently in the native gate.

## Compile-time regression checks

On an idle machine, run [compare_compile.py](../../bootstrap/compare_compile.py) with two built compilers; the baseline must be saved before this build. Do not run it concurrently with a self-build or corpus gate.

```bash
python3 bootstrap/compare_compile.py "$BASELINE" build/native/pyadamas \
    --repeat 9 --phases --max-regression 5 --json build/native/compile-comparison.json
```

- Each compiler is warmed up once, and each pair swaps order. On Linux both are pinned to the same logical CPU, with a single codegen worker and the program cache disabled. `help` measures the entire help command including startup and exit, not pure initialization time. O0 and O2 each measure the `asm` wall time of the six `bench/compare` inputs, excluding linking and execution.
- Compute the median for each input separately, then sum by group for comparison. `--max-regression` is a percentage; for example, 5 means any group increasing by more than 5% writes the report and returns 1. Without it the tool only reports; performance noise is not mixed into correctness gates.
- `--phases` requires both compilers to support P12; it runs three extra phase-probe rounds separately and does not mix them into wall-clock samples. It requires each version's uninstrumented output to be stable and identical to that version's traced assembly; across versions output may change due to semantic fixes, and digests are written to the report while behavior is still verified by the corpus gate. Omit this flag when comparing against older versions.
- To analyze a specific optimization pass, assembly, or link step, create private probes with [profile_short.py](../../bootstrap/profile_short.py) `--prepare --probe <new dir>`. Its instrumented compiler and the baseline compiler must produce byte-identical executables.

## Opt-in analysis passes and standalone O3

`sccp`, `gvn`, and `dse` are explicit opt-in passes and are not in the default `-O2`, `-O3`, `pipe`, `pipe3`, or `all` pipelines. `escape` is off by default in `-O2`, `pipe`, and `all`, and runs only in the standalone `-O3` tier as an extension of the `-O2` original order: one `escape` immediately after `inline`, with the rest unchanged, for 33 passes total; `-O2` remains 32 passes. `-O3`, `--opt-level=3`, and the full alias `--opt=pipe3` all set `level="3"`, `opt2=1`, and `passes="pipe3"`; `--opt=pipe` keeps historical behavior; `--lower-opt=3` still only adjusts lowering. `opt_pipe_plan(strict)` keeps the O2 interface, and `opt_pipeline_plan(name, strict)` is shared by diagnostics and the run entry. O3 reports `opt=pipe3 passes=33` with `opt=escape ...` and the original `scalar_ssa` and other reports; the upper bound of `PYADAMAS_PASS_LIMIT` follows the actual plan (O2 32, O3 33). `-O1`, `-Os`, and `-Ofast` are still explicitly rejected. Default artifacts are not claimed to be byte-identical (no full before/after byte comparison was done). These passes are selected through the low-level legacy CLI (`--help` does not list these names):

```bash
build/native/pyadamas prog.py prog.s --mode=canonical --opt=sccp --opt-report
build/native/pyadamas prog.py prog.s --mode=canonical --opt=gvn --opt-report
build/native/pyadamas prog.py prog.s --mode=canonical --opt=dse --opt-report
build/native/pyadamas prog.py prog.s --mode=canonical --opt=sccp,gvn,dse --opt-report
build/native/pyadamas prog.py prog.s --mode=canonical --opt=escape --opt-report
build/native/pyadamas prog.py prog.s --mode=canonical --opt=sccp,gvn,dse,escape,scalar_ssa --opt-report
build/native/pyadamas prog.py prog.s --mode=canonical --opt-level=3 --opt-report
build/native/pyadamas prog.py prog.s --mode=canonical --opt=pipe3 --opt-report
cc -o prog prog.s build/native/rt.o -lm -ldl -lpthread
```

Comma chains execute in the listed order, and `scalar_ssa` must be at the end of the chain. Single-pass reports are `opt=sccp folded_branches=N unreachable_blocks=N changed_funcs=N`, `opt=gvn reused_exprs=N reused_loads=N changed_funcs=N`, `opt=dse deleted_stores=N changed_funcs=N`, and `opt=escape lists=N tuples=N changed_funcs=N`; ` objects=N` is appended at the end of that line only when `objects` is non-zero, and zero objects keeps the original string. The first line of a chain report is `opt=chain <chain>`, followed by the corresponding single-pass report lines in chain order (even when counts are 0); chains without these passes keep the original output. The `build`/`run`/`asm` subcommands do not parse `--opt=`; use the `<src.py> <out.s>` form above when opt-in passes are needed.

Precision boundaries:

- Cross-block MemorySSA ([memoryssa.py](../../src/ir/memoryssa.py)) reuses across a merge token only when every reachable predecessor resolves to the same dominating DEF; single-edge writes, diamond double-writes, loop back edges (whether or not the loop body writes), unknown calls, possibly-throwing instructions, address-taken/escaping objects, EH/setjmp/generators, and landing pads are all MERGE/CLOBBER unknown barriers. Merge resolution uses a fresh memo per query and a depth limit of 64 (`MEM_RESOLVE_DEPTH`); exceeding the limit or hitting a cycle conservatively returns MERGE, avoiding exponential backtracking through write-free diamonds and deep stack overflow. Dynamic containers, unknown pointers, and external objects remain MayAlias; this is not a full heap MemorySSA.
- SCCP only folds provable branches in the scalar constant domain; exception/generator control flow conservatively exits, and unreachable blocks or side-effecting calls are not deleted.
- GVN reuses pure scalar expressions (scalar results of bin/un/cmp) and non-address-taken, non-escaping local scalar (int/bool/float) slot `load.slot` within the dominance scope; a load also requires the reaching token to be a DEF (`token_is_def`) and to dominate the current load; ENTRY/CLOBBER/MERGE/-1 are never reused. P24 allows GVN to reuse the above scalar slot loads on both sides of a `call.direct` that `ir_call_preserves_slots` proves safe; the call must be retained, the call still keeps generic CLOBBER access, and only MemorySSA's `resolve_token` query for non-address-taken/non-escaping scalar slots sees through that marker; DSE still treats the call as a barrier, and the standalone instruction effect API is unchanged. P25 further reuses duplicate `field.get` in the dominance region for the same fresh non-escaping instance, the same constant-aligned plain scalar field, and the same exact `field.set` DEF, counted into the existing `reused_loads`; it refuses when field layout, class name, single-definition, or lifetime evidence is missing, or when there is an unknown call, escape, loop crossing, mutation, writeback/guarded access, type mismatch, exception, or alias. Conservative profit filtering limits same-block distance, directly dominated child blocks, block instruction count, and live-in pressure, avoiding long live ranges or high-pressure regions that would affect existing local read fast paths.
- Heap field aliasing holds only for non-escaping, single-definition, CFG-provably non-looping fresh `obj.new` constant-aligned plain scalar fields: MemorySSA uses the current instance's own root+offset plus class field count and field scalar type evidence to decide same-field `MUST`, different-field or different-new-root `NO`; raw `mem_alias` returns only `MAY` for arbitrary `heap.field`. Unknown/dynamic/pointer/alias/redefinition/escape, cross-iteration identity, irreducible loops, and EH are all `MAY`; uncertain writes remain CLOBBER and cannot be treated as precise DEFs. There is no general heap GVN/DSE; only the above proven fresh scalar field `field.get` reuse (P25).
- DSE deletes pure scalar local stores overwritten by a later same-slot `store.slot`: provable both for adjacent accesses in the same block and for reverse must-overwrite across straight-jump/branch CFGs; it deletes only when every successor path proves an exact same-slot overwrite before any read, other write, escape, return, call, exception, or unknown side effect; loops where coverage cannot be proven keep the original write. Deletion preserves RHS evaluation. It rejects global/extern/pointer writes, heap/dynamic slots, address-taken/escape, intermediate reads/calls/exceptions/unknown side effects, `rw_slot`/`guarded_index`, and dynamic/overloaded cmp/branch; the legacy `store_dead_in_block` remains strictly same-block and its original boundary is unchanged.
- escape only deletes constant projections/lengths in direct temporary expressions: `[x, x + 1, x + 2][1]`, `[x, x + 1][0]`, `len([x, x + 1])`, and bool/int mixed scalar tuple constant projections (such as `(True, x, 7)[1]` and `(False, x)[1]`); `lists`/`tuples` are the numbers of statically deleted `list.new`/`tuple.new` instructions. It rejects local slot store-then-load, negative/dynamic indices, extra RC references, capture, unknown calls, multiple definitions, EH/generator, or `observable_frames`.
- escape can also delete field projections of direct temporary class instances after inlining (such as `Point(x, y).x`): it requires `obj.new` to be uniquely owned, a unique `new -> pa_rc_temp -> field.set -> field.get -> pa_rc_temp_take -> pa_rc_dec` sequence, no `rw_slot`/`guarded_index` in the observer, complete fields with exact value/read/declared type agreement, and a single-block constructor that only reads parameters, performs pure scalar operations, and writes its own scalar fields; the class must carry lowering's positive evidence of no base class, no class keywords, no decorators, and non-synthetic status, with a vtable containing exactly one entry pointing to the class's unique `__init__`, no extra methods/destructor/dynamic metadata/external slots. Raw-text IR or missing layout evidence is rejected; parameter evaluation and mark/cleanup are preserved. `objects` is the number of statically deleted `obj.new` instructions, counted in the separate `OptStats.escape_objects`, without changing the old three-field `escape` count API.
- escape also supports scalar replacement of non-escaping local objects in the same block or with a provably unique acyclic lifetime (such as `p = Point(x, y); return p.x + p.y` and repeated projections): object construction, field writes, and slot assignment must come from a single `obj.new`/single definition, the object block must dominate the assignment block, the assignment block must dominate all slot read/cleanup blocks, and the function must be acyclic; the slot type must exactly equal the class name and must not be a parameter slot, all fields must be strictly complete, scalar, and exact-type matched, and the slot may only see assignment of this object, old-value `load.slot`/`pa_rc_dec` pairing, field projection `load.slot`/`field.get`, final cleanup `load.slot`/`pa_rc_dec`/`const 0`/`store.slot 0`, and must hit cleanup on all paths. Aliasing/`slot.addr`, reassignment, passing the object to a call/escaping, capture, unknown object calls, destructor/reflection/dynamic fields, cross-iteration, EH/generator, multiple definitions, and `rw_slot`/`guarded_index` are rejected; only object allocation, field reads/writes, temporary stack `pa_rc_temp`/`pa_rc_temp_take`, and final object cleanup `load.slot`/`pa_rc_dec` are deleted, while parameter side effects and order, old slot value release, final zeroing, mark/cleanup, and RHS are preserved; the old temporary path and `objects` count are unchanged.
- `sccp`/`gvn`/`dse` do not enter default O2/O3; `escape` only runs by default in standalone O3 and does not enter default O2. O3 also does not provide full object elimination, full GVN/DSE, or performance promises. Native end-to-end compile-link-run comparisons are in [test_codegen.py](../../bootstrap/test_codegen.py) and [test_escape_native.py](../../bootstrap/test_escape_native.py) (including `--opt=gvn` positive/negative cases across safe calls); P25 field GVN native regressions are in [test_gvn_fields_native.py](../../bootstrap/test_gvn_fields_native.py), P26 DSE path regressions in [test_dse_paths_native.py](../../bootstrap/test_dse_paths_native.py), and P27 local object replacement reference and native regressions in [test_local_escape.py](../../bootstrap/test_local_escape.py) and [test_local_escape_native.py](../../bootstrap/test_local_escape_native.py); analysis-targeted tests are in [test_memoryssa.py](../../bootstrap/test_memoryssa.py), [test_sccp.py](../../bootstrap/test_sccp.py), [test_gvn_dse.py](../../bootstrap/test_gvn_dse.py), [test_escape.py](../../bootstrap/test_escape.py), and [test_p22_bench.py](../../tools/test_p22_bench.py).

### Same-machine pass benchmark

[tools/p22_bench.py](../../tools/p22_bench.py) measures opt-in pipelines against an identical explicit-chain baseline with interleaved runs on a single machine; samples are in `bench/p22/` (deterministic list/tuple temporary projections and `len`, branch locals, and arithmetic loops), and the targeted CPython unit tests are in [tools/test_p22_bench.py](../../tools/test_p22_bench.py). The tool first uses the real `opt_pipe_plan(False)` to extract the complete O2 pipeline (preserving pipeline-only passes such as `unroll_const_loops`/`vbounds`, duplicates, and the default order), builds an equal-length explicit-chain baseline, and byte-compares `.s`/IR for `--opt-level=2 --opt=pipe` and `--opt-level=2 --opt=<full chain>`; it fails closed if they differ. The main comparison uses that explicit baseline against a chain that inserts `sccp,gvn,dse` before the terminal `scalar_ssa`, and a chain that additionally appends `escape` (chain tail fixed as `sccp,gvn,dse,escape,scalar_ssa`).

Measurement methodology: the same logical core (auto-selected and pinned with `taskset` by default; `--no-pin` is only for smoke runs without `taskset`), a single codegen worker (`PYADAMAS_CODEGEN_JOBS=1`), and three variants interleaved with rotation/parity reversal each round; compile (emit `.s`), link (`cc` assemble and link `rt.o`), and run are timed separately, recording median, min/p10/max, per-round samples, and the median ratio to baseline. Timing rounds disable `--opt-report`; single-pass and chain counts are collected in a separate report compile (so report traversal does not pollute timing). It computes SHA-256 of the candidate compiler and `rt.o` at the start and end and fails closed if they change in between; it also records artifact sizes, `.s`/IR/executable SHA-256 (`.s`/IR must be identical every round; executable bytes may be non-deterministic because of the linker, so only the hash and a stability flag are recorded), compiler/runtime/sample SHA-256, platform and CPU information, and load average; it byte-compares every variant's run output with CPython and the baseline; it requires the median run time to be at least `--min-run-ms` (default 20ms; sample targets are tens to hundreds of ms); timeout, budget exhaustion, output mismatch, candidate or runtime hash drift, non-deterministic repeated `.s` or IR, or an existing JSON file all fail closed and never overwrite an old report.

Example (formal data is run by the lead; the tool does not build the compiler):

```bash
python3 tools/p22_bench.py --compiler build/native/pyadamas \
  --variants baseline,p22,escape --rounds 7 --warmup 1 \
  --json /tmp/p22-bench-new.json
python3 tools/p22_bench.py --compiler build/native/pyadamas \
  --variants baseline,p22 --rounds 1 --warmup 0 --min-run-ms 0 \
  --no-pin --json /tmp/p22-smoke-new.json
```

## Build and local fast feedback

First build, seeds, and Windows flows are in [bootstrap/README.md](../../bootstrap/README.md). Use `cmake --build build/native` or `bash tools/checkall.sh --dev` for daily incremental rebuilds. Development workflow, debugging commands, and source organization are in [development.md](development.md); a single case can be passed to `--case` by basename, currently matching the `tests/run` corpus and the 10 fixed named special cases (`select_cases(names=...)`), not the `tests/compiler` corpus.

Native Windows builds, CTest, `tools/win_smoke.py`, and `bootstrap/verify_win64.py` run in the `windows` job of GitHub Actions `selfhost.yml`; Linux Win64 cross-builds and assembly/object/PE smoke checks run in the `cross-win64` job. Neither is part of local `gate.py`/`checkall` acceptance. For a local cross-check when needed, first `cmake --build build/native --target pyadamas_rt_win64`, then run `PYADAMAS_BIN=build/native/pyadamas PYADAMAS_WIN64_RT=build/native/rt_win64_full.a bash tools/check_win64_target.sh` (full usage and known boundaries are in [targets.md](../reference/targets.md)).

The `compile_suite` lane runs `python tools/compile_suite.py` over `tests/fail`, `tests/strict`, `tests/unsupported`, and `tests/modules` (O2 in smoke/quick; O0 and O2 in merge/light/full). The diff script `tools/difftest.sh` remains a manual comparison tool and is not in the gate/CI chain; the current dual-tier corpus is driven inside the gate by `tools/selfhost_standalone.py`.

## Related documents

- [development.md](development.md): environment, build, debugging, style, and extension checklist.
- [debugging.md](debugging.md): allocator debugging switches (canary, guard pages), ASan usage, and test recipes.
- [semantics-audit.md](semantics-audit.md): methodology for exhaustive differential testing and semantic fixes.
- [../reference/targets.md](../reference/targets.md): target platform matrix and cross-compilation.
- [../reference/compatibility.md](../reference/compatibility.md): deliberate semantic differences and verification methods.
- [../reference/known-issues.md](../reference/known-issues.md): current limitations, semantic gaps, and workarounds.
- [../../bootstrap/README.md](../../bootstrap/README.md): seeds, offline builds, caching/parallelism, and Windows bootstrap.
