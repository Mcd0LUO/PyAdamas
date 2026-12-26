# P36 performance baseline rebuild preparation

This directory holds the independent canonical implementations, input/workload definitions, structural validators, long-version generator, and historical realistic snapshots for P36. The old `bench/realistic/`, `bench/compare/`, and existing `RESULTS-*` are neither overwritten nor deleted; the new/old boundary is in `p36_manifest.json` under `boundary`.

> Status 2026-12-24: long-version N has been calibrated in a quiet environment (PyAdamas -O3 target 0.5-1.2 s), and five-language long-version correctness passes 6/6. Formal 15-round quiet-environment baselines for the six P36 tasks and the classic 12-item long versions have been run (reports `build/p36/p36-long.json`/`.md` and `build/p36/classic-long.json`/`.md`; raw reports under `build/p36/` are not checked in, current status in [docs/design/roadmap.md](../../docs/design/roadmap.md)); the first round of P37 compile/cold self-build accounting is also complete.

## Correctness verification

Both small scale (default `N=8`) and calibrated long versions (`--long`) run five-language compilation, execution, LF-normalized byte comparison, and structural checks; no timing:

```powershell
$env:PYADAMAS_NO_PROGCACHE = "1"
$env:PYADAMAS_CODEGEN_JOBS = "1"
$env:PYADAMAS_STDLIB_DIR = (Resolve-Path "stdlib").Path
python bench/p36/run_p36.py
python bench/p36/run_p36.py --long --timeout 120
```

Results: measured on 2026-12-24, small scale `6/6 cases passed`, long version `6/6 cases passed`; machine-readable results are in `build/p36/bin/validation.json` and `validation-long.json`, human-readable summaries in the corresponding `.md`.

## Inputs and workload

- Deterministic LCG: `x = (x * 1103515245 + 12345) mod 2^31`; each outer iteration `r` restarts from `seed=r`.
- Fixed inner workload for the six canonical tasks: object dispatch 100 shapes/round, memoization 25 keys/round, sorting 500 records/round, queue 200 ticks/round, word frequency 400 words/round, string 60 characters/round.
- `input_manifest.json` records SHA-256 of LF-normalized expected output for `N=8`. Long versions only change outer `N`, not the generation rules, inner sizes, or output protocol.

## Long-version generation

Long-version N was calibrated on 2026-12-24 in a quiet environment (`long_n` in `p36_manifest.json`): `obj_dispatch=40000`, `rec_memo=450000`, `sort_struct=3700`, `queue_sim=40000`, `dict_wordfreq=14000`, `str_build=220000`. Before calibration, provisional N measured PyAdamas -O3 at `obj_dispatch` 57.6s, `rec_memo` 1.73s, `sort_struct` 4.22s, `queue_sim` 2.57s, `dict_wordfreq` 3.45s, `str_build` 1.18s; after linear scaling of outer work, the calibrated values measured 0.90-1.05s, all in the target range [0.5, 1.2]s.

```powershell
python bench/p36/generate_long.py --all
```

- P36 long versions: `generated/long/<py|go|cpp|c|rust>/<task>.<ext>`
- Old classic 12 long versions: `generated/classic_long/<py|go|cpp|c|rust>/<case>.<ext>`

The generator does not modify original `bench/compare` or `bench/realistic` sources. P36 long versions pass five-language correctness; the classic 12 long versions also completed N calibration on 2026-12-24 (fixed-core measured PyAdamas `-O3` 0.492-1.316s: `fib`/`spectral_norm` slightly above 1.2s, `wordfreq` slightly below 0.5s, the other 9 within [0.5, 1.2]s; all five languages use the same N and produce identical output).

## Formal quiet-environment baseline (run 2026-12-24)

The following commands were run on 2026-12-24 in a quiet environment (host Python 3.14.11, `--compiler build/win/pyadamas.exe`, pinned core 31, 15 rounds, warmup 1, `--max-opt`, CPython oracle 3-run consistency check); reports are `build/p36/p36-long.json` and `build/p36/p36-long.md` (raw reports under `build/p36/` are not checked in; current status in [docs/design/roadmap.md](../../docs/design/roadmap.md)).

```powershell
& "C:\Program Files\Python314\python.exe" "D:\code\py\PyAdamas\tools\multilang_bench.py" `
  --suite p36 --compiler "D:\code\py\PyAdamas\build\win\pyadamas.exe" `
  --source-dir "D:\code\py\PyAdamas\bench\p36\generated\long" `
  --lang-layout --max-opt --rounds 15 `
  --json "D:\code\py\PyAdamas\build\p36\p36-long.json" `
  --md "D:\code\py\PyAdamas\build\p36\p36-long.md"
```

The classic 12 long versions were run on 2026-12-24 in the same pinned-core/15-round/`--max-opt` environment (reports `build/p36/classic-long.json` / `.md`; all 12x5 language outputs match the oracle with no noise exclusions):

```powershell
& "C:\Program Files\Python314\python.exe" "D:\code\py\PyAdamas\tools\multilang_bench.py" `
  --suite classic --compiler "D:\code\py\PyAdamas\build\win\pyadamas.exe" `
  --source-dir "D:\code\py\PyAdamas\bench\p36\generated\classic_long" `
  --lang-layout --max-opt --rounds 15 `
  --json "D:\code\py\PyAdamas\build\p36\classic-long.json" `
  --md "D:\code\py\PyAdamas\build\p36\classic-long.md"
```

Default `--suite classic` without `--source-dir` still reads the old `bench/compare` and `bench/compare/ports`, preserving the old 12-item default behavior. If the machine supports a pinned core, add `--pin-cpu <id>` after confirming the core is idle.

## Ranking and display boundary

- `primary`: six P36 canonical tasks. All five languages must pass compilation, LF output comparison, and the specialized structural validator; aggregation also requires valid sample counts and noise rules.
- `display_only` / excluded from primary aggregation: the 7 non-isomorphic or different-complexity variants in `variants/variants.json`, plus old realistic semantics.
- The old `queue_sim`, `dict_wordfreq`, and `str_build` definitions are kept only as historical snapshots; the P36 corrected versions live in `cases/` and do not overwrite old files.
