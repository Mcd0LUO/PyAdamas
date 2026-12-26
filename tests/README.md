# Tests

Test layout, how to run each suite, and rules for adding cases. Acceptance
tiers and gate lanes are described in
[docs/development/testing.md](../docs/development/testing.md); commands and
options live in [docs/guide/cli.md](../docs/guide/cli.md) and
[tools/README.md](../tools/README.md).

## Layout

| Path | Purpose | Runner |
|---|---|---|
| `run/` | Behavior corpus: one Python program per file with a `# --- expect ---` block | gate `O0`/`O2` lanes (`tools/selfhost_standalone.py`) |
| `compiler/` | Oracle fixtures: `asm_cases` (pinned-seed assembly/IR), `e2e_cases`, `e2e_neg_cases`, `io_cases`, `io_neg_cases`, `standalone_cases`, `l5_accept_cases` | gate `oracle` lane (`bootstrap/check_cases.py`), standalone corpus, `tools/selfhost_l5_accept.sh` |
| `p0/` | P0 regression cases: `tests/p0/<method>/<id>/main.py` plus optional module files | `tools/table_suite.py --suite p0` (CTest `pyadamas_value_and_handoff`) |
| `fail/` | `check`-time rejections: first line `# expect: <fragment>` | `tools/compile_suite.py --suite fail` (gate `compile_suite` lane) |
| `strict/` | `build`-time rejections: first line `# expect: <fragment>` | `tools/compile_suite.py --suite strict` |
| `unsupported/` | Unsupported diagnostics: first line `# unsupported: <fragment>` | `tools/compile_suite.py --suite unsupported` |
| `modules/` | Multi-module projects: `<name>/main.py` with an expect block | `tools/compile_suite.py --suite modules` |
| `runtime/` | C runtime unit tests | CTest (`pyadamas_*` tests) |
| `diff/` | Random differential generators | `bootstrap/semantic_diff.py` (gate lane), `python3 tests/diff/run_diff.py` |
| `exc/` | Exception/LSDA fixtures: `z1_rt/` (personality + hand-written LSDA), `z2_codegen/` (zero-cost `try` shape matrix), `sem_baseline.sh` | scripts in `exc/` (manual; Linux) |
| `bench/` | Standard-library micro benchmarks | `tests/bench/run_bench.py` |
| `cdecl/`, `cfi/`, `memdebug/`, `pkg/`, `compatibility/`, `dylib/` | Manual fixtures for C declarations, CFI unwinding, allocator debugging, packaging, and native libraries | scripts in those directories |

Top-level files are unit tests and manual regression scripts; active gate/CTest
entries are `check_size.sh`, `test_train_splice.py`, `test_train_refs.py`,
`test_p0_regressions.py`, `test_register_liveness.py`, `test_vector_paths.py`,
and `test_application_paths.py`.

## Common commands

```bash
bash tools/checkall.sh --case scalar_ops_strings.py   # one tests/run case or a fixed named case
bash tools/checkall.sh --micro                        # small two-tier set
bash tools/checkall.sh --merge                        # pre-merge gate
python3 tools/compile_suite.py --compiler build/native/pyadamas --runtime build/native/rt.o --jobs 8
python3 tools/table_suite.py --compiler build/native/pyadamas --suite p0 --jobs 8
python3 tools/table_suite.py --check-manifest
ctest --test-dir build/native --no-tests=error --output-on-failure
```

`tools/compile_suite.py` runs `fail`, `strict`, `unsupported`, and `modules`
together by default; pass `--suite fail` (repeatable) to select a subset, and
`--opt 0 --opt 2` to choose the module optimization levels (default both).

## Adding cases

- **Behavior tests** go in `tests/run/` with a meaningful, unnumbered filename.
  End the file with `# --- expect ---` followed by expected stdout lines
  prefixed with `# ` (or `#` for an empty line). Output must be deterministic and
  comparable with CPython; sort when order is nondeterministic. Optional header
  switches such as `# pyadamas: type-tags`, `# pyadamas: lang-gaps`, or
  `# pyadamas: vt-isolate` are read from the first 8 lines.
- **Compile-time rejections** go in `tests/fail/` (reported by `check`) or
  `tests/strict/` (reported by `build`); the first line is
  `# expect: <substring>` and the diagnostic must contain that substring.
- **Unsupported constructs** go in `tests/unsupported/` with
  `# unsupported: <substring>`; `check` must report it and `build` must fail.
- **Multi-module tests** go in `tests/modules/<name>/` with `main.py` and any
  imported modules; `main.py` carries the expect block.
- **P0 regressions** live under `tests/p0/<method>/<id>/main.py` and are indexed
  in `tests/table/manifest.json`. Run `python3 tools/table_suite.py --check-manifest`
  after adding or moving a P0 case. The manifest is an index only; do not embed
  source text or expected output in it.
- Do not use numeric filename prefixes, do not print wall-clock time, and do not
  encode round or version archaeology in comments. Comments are concise English.
- Oracle fixtures under `tests/compiler/asm_cases/` are compared byte-for-byte
  against the pinned seed; generated assembly contains `.loc 1 <line>`
  directives, so keep the line count of these fixtures stable when editing
  comments.

## Removed legacy harnesses

`tests/run_tests.sh`, `tests/gate/*.list`, `tests/eh/` (C++ emitter golden test),
and `tests/exc/z2_rt/` (old runtime frame-cleanup fixture) were removed when the
suites moved to the native gate and the current self-hosted runtime ABI.
`tests/run_tests.sh`-era cases whose compile-time expectations no longer exist
in the production self-hosted compiler (which does not run the separate
`typecheck` group) were removed; the remaining rejection suites are covered by
`tools/compile_suite.py` in the `compile_suite` gate lane.
