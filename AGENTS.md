# AGENTS.md — Notes for contributors and coding agents

> Goal: **get trustworthy results with the fewest commands**. Builds and tests
> are not cheap (a full `--merge` takes about 2 minutes, `--release` longer), so
> knowing *when* to run *what* matters more than running everything.
> Current commands and tiers are defined by
> [docs/development/testing.md](docs/development/testing.md),
> [bootstrap/README.md](bootstrap/README.md), and
> `python3 bootstrap/gate.py --help`.
> The host Python must be **3.14+** (gate/bootstrap unit tests rely on PEP 649;
> WSL's `python3` may be 3.13, so invoke `python3.14` explicitly).

## 0. Priorities

**Package management (mangling/interface coordinates, `check --imports` package
mapping, local-name vs package-name conflicts, provider `modules`) and pya-lsp
always come last.**
Before them, work only on: compiler correctness (silent wrong values and false
diagnostics must be fixed) -> semantic gaps -> performance. Those two areas have
the widest interface surface and are the most likely to be reworked as semantics
evolve.

## 1. Most common pitfalls

1. **Do not run full ASan unnecessarily**: the gate does not include ASan; run it
   only when changing `runtime/` memory paths or fixing UAF/out-of-bounds bugs
   (section 3).
2. **The gate includes both O0 and O2**: `--light`/`--release`/`--win64` cover the
   full corpus; `--merge` is the `REQUIRED+EXTRA` core set;
   `--micro`/`--smoke`/`--case` are subsets. `tools/difftest.sh` is an old tool
   and must not replace `--merge`.
3. **Prefer existing scripts** (section 5) over hand-rolled `find | xargs` or
   filename-based concatenation.
4. **Run the gate once per merge**: `bash tools/checkall.sh --merge` before
   merging, `--release` for releases; do not mix tiers or run everything after
   every line changed.
5. **Fast feedback**: `--dev` (build only), `--micro`, `--case <filename>` (names
   a `tests/run` case or one of the 10 fixed named cases). `--merge` cannot be
   combined with `--dev/--micro/--smoke/--quick/--light/--fixedpoint/--case`
   (argument error).

## 2. Build and gate

`tools/checkall.sh` forwards to `bootstrap/gate.py`; the default build directory
is `build/native` (`PYADAMAS_BUILD_DIR` overrides it) and the default tier is
`smoke`.

```bash
bash bootstrap/bootstrap.sh      # first run / seed change: build build/native/pyadamas from the locked seed
cmake --build build/native       # incremental rebuild after compiler/runtime changes
bash tools/checkall.sh --dev     # build only
bash tools/checkall.sh --micro   # small two-tier set
bash tools/checkall.sh --case scalar_ops_strings.py
bash tools/checkall.sh --plan    # show the plan only
bash tools/checkall.sh --merge   # pre-merge: 22 cold self-build units + core two-tier corpus + full oracle comparison
bash tools/checkall.sh --release # release: two independent three-generation cold fixed points
bash tools/checkall.sh --win64   # native Windows only: standalone Win64 acceptance (default build/win)
```

- Tier combinations, `--base/--no-build/--linker/--resident`, `--win64` (Linux
  CTest 8 items / Win64 3 items, `win_smoke` 60 items, full corpus, three-generation
  fixed point) and report semantics are described in
  [docs/development/testing.md](docs/development/testing.md); `--win64` writes
  `gate-win64.json` and does not replace Linux `--merge`.
- **Do not share report directories**: concurrent runs need separate
  `PYADAMAS_BUILD_DIR` values (the gate has no directory lock); `--merge`'s
  `selfbuild.json` is a single self-build (`selfbuilt`), not a fixed-point proof.
- **Reports carry a snapshot fingerprint**: `gate-*.json` records commit, dirty
  compiler paths, seed pin, shard digest (`shards_sha256`) and toolchain in
  `fingerprint` plus `snapshot_clean`. Strict tiers (`--merge/--full/--fixedpoint/--win64`)
  refuse a `build.json` whose seed or `shards_sha256` no longer matches, and
  refuse a dirty compiler tree unless `--allow-dirty` is passed explicitly (such
  a report is marked non-release evidence). See
  [docs/development/testing.md](docs/development/testing.md#reports-and-artifacts).
- **Running `--merge` under WSL**: `/mnt/d` (9p) is slow enough that
  `semantic_diff` can exhaust its 120s budget; copy to WSL ext4 (e.g.
  `/tmp/pa-gate`), build and run there, and verify `gate-merge.json`'s
  `binary_sha256` matches the current binary.
- The gate does not include ASan/`--perf`/netbench; other Windows flows are in
  [bootstrap/README.md](bootstrap/README.md) and CI.

## 3. ASan: when it is required

The current gate has no ASan; ASan instruments only **generated code**, not the
compiler itself. The selfhost frontend supports only `-O0`/`-O2`/`-O3` (`-O1` is
an error).

- When changing `runtime/` memory layout, RC/GC, allocators, indices, adding or
  removing heap object kinds, changing RC kinds/GC roots, or fixing UAF/OOB bugs,
  enable ASan for generated code. Single case:
  `build/native/pyadamas build --asan -O2 -o /tmp/t case.py`, then
  `ASAN_OPTIONS=detect_leaks=0 /tmp/t`. There is no full-suite ASan harness;
  the gate does not include ASan.
- When changing only type checking/lowering/backend/optimizer: no full ASan; at
  most run `--asan` once on the affected case.
- When changing only docs/benchmarks/test scripts: do not run ASan.

## 4. O0/O2 and diffs

- `--smoke`/`--micro`/`--case` cover subsets; `--light`/`--release` cover the full
  `tests/run` corpus (plus `tests/compiler` oracle fixtures); `--merge` runs both
  **O0 and O2** on the core set and compares behavior/oracle results, which is the
  main way to catch silent optimizer bugs.
- `tools/difftest.sh` is a manual O0/O2 comparison tool, not part of gate/CI;
  its results do not replace gate reports.
- **Changes to `src/` compiler sources require `--merge`**; use `--case`/`--micro`
  while developing, but `--merge` is authoritative. Doc/script-only changes do
  not need it. Comment-only changes in `src/`/`runtime/` still change line
  metadata and `binary_sha256`, so rebuild incrementally and make the report match
  the current binary.

## 5. Tools and source discipline

| Entry point | Purpose |
|---|---|
| `tools/checkall.sh` / `bootstrap/gate.py` | Native gate |
| `bootstrap/README.md` | Seeds, offline builds, caching/parallelism, Windows flow |
| `tools/dev.py` / `tools/impact.py` | Change-surface focus, callers, and test suggestions (see `tools/README.md`) |
| `tools/selfhost_manifest.py` | Concatenation manifest and logical groups (single source of order) |
| `tests/check_size.sh` | Shard coverage, 1200-line limit, and split contracts |
| `tools/table_suite.py` | P0 regression index runner (`tests/p0/`) |
| `tools/compile_suite.py` | `fail`/`strict`/`unsupported`/`modules` suites (`compile_suite` lane) |
| `tools/win_corpus.py` | Win64 full corpus acceptance (records skipped reasons explicitly) |
| `tools/check_docs_links.py` | Relative Markdown link check (manual) |
| `tools/check_src_lint.py` | Static lint and comment audit over concatenated sources |

- `src/` holds selfhost shards (<= 1200 lines), not standalone modules; the
  concatenation order comes only from `selfhost_manifest.py`. The `current` seed
  lock key in `bootstrap/build.py` is a tool contract and must not be removed;
  do not use `R43-SPLIT-HEADER`/`R39-SPLIT-HEADER` or `# R<number>:` round
  headers; comments are concise English and reference current files or design
  docs.
- After editing `src/` shards run `bash tests/check_size.sh` (validates shard
  headers, line limits, and top-level declarations; change fingerprints are no
  longer tracked).
- The top of `tools/README.md` lists current entry points; the rest is historical
  and old paths such as `build/lead`, `selfhost/`, and `tests/selfhost/` do not
  represent the current tree.

## 6. Writing tests

- **New tests are not numbered**; use meaningful filenames. The two-tier behavior
  corpus lives in `tests/run/*.py` plus 10 fixed named cases
  = `select_cases(full=True)`. `tests/compiler/` fixtures (`asm_cases`,
  `e2e_cases`, `io_cases`, etc.) are checked by `bootstrap/check_cases.py`
  (oracle lane) and CTest.
- Do not use `f<number>` prefixes; do not print wall-clock time; output must be
  byte-comparable with CPython, and sort when order is nondeterministic.

## 7. Commit and documentation discipline

- **Only the lead writes CHANGELOG**; agents do not edit it or bump versions.
  Unreleased entries are not written as `## [...]` (the version comes from the
  first `## [` entry).
- **Agents do not push**; the lead handles merges and pushes. Keep `git add`/
  `commit` scoped to the intended paths to avoid sweeping up unrelated changes.
- Do not touch `build/release/` (if present, 0.271 comparison) or `pya-lsp/` (if
  present, separate repository).
- Documentation numbers must come from actual runs with stated methodology;
  superseded per-round records are deleted, leaving only current contracts and
  current measured baselines. Check links with `tools/check_docs_links.py`.

## 8. Directory map

`src/{frontend,typecheck,ir,lower,opt,backend,driver,shared}/` are compiler
shards (concatenation order in the manifest); `runtime/` is the C11 runtime;
`stdlib/` holds `.py` standard library modules and `sigs/*.pysig`;
`bootstrap/` holds seed bootstrap and gate scripts; `tests/run/` is the main
two-tier behavior corpus, `tests/compiler/` holds oracle/comparison fixtures,
`tests/p0/` holds the extracted P0 regression cases, `tests/fail`/`strict`/
`unsupported`/`modules` are run by `tools/compile_suite.py`; `tools/` holds
developer infrastructure; documentation starts at `docs/index.md`.
