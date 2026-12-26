# bench/selfhost - self-host build-scale benchmark corpus

Corpus and measurement scripts answering "how long does the pa compiler take to compile large programs, and where is the inflection point"; the artifacts are used for compile-time and cold self-build accounting (P37 in [docs/design/roadmap.md](../../docs/design/roadmap.md)).

## Files

| Path | Contents | Checked in |
|---|---|---|
| `gen_scale.py` | Corpus generator (reproducible; construction and naming rules in the file header) | yes |
| `run_scale.py` | Measurement script: median of 3 cold-build reps + peak RSS + artifact/output consistency | yes |
| `core_stdlib.py` | Real corpus base: 43 `stdlib/*.py` modules merged into one module (7546 lines) | yes |
| `scale_10k.py` | Single module with 10k lines (1 core + filler + driver) | yes |
| `scale_{30,60,100}k.py` | Single module with 30/60/100k lines | no (generated, ~6 MB) |
| `axis_blocks_k*.py` | One function with K sequential if branches (block axis) | no (generated, ~0.3 MB) |
| `axis_funcs_m*.py` | Single module with M small functions (function axis) | no (generated, ~0.9 MB) |
| `selfhost_sim/nmod35/` | 35 modules / 98129 lines + main importing all (self-host build shape) | no (generated, ~3.4 MB) |
| `results.json` / `results.md` | Raw data and table of the latest measurement | yes |

Large files are not checked in (the largest existing repo file is <1 MB); one command regenerates them (~20 s):

```bash
python3 bench/selfhost/gen_scale.py all          # generate all corpora
python3 bench/selfhost/run_scale.py \
    --pyadamas build/native/pyadamas --reps 3    # generate + full measurement (~8 min)
```

## Methodology reminders

- Measurements must bypass caches: each rep uses a fresh `PYADAMAS_CACHE_DIR` + `PYADAMAS_NO_PROGCACHE=1` + `--rebuild`; running `build` manually hits progcache (~0.04 s, not compile time).
- Multi-module builds are parallel by default (`PYADAMAS_JOBS=min(8,cores)`); for serial methodology explicitly set `PYADAMAS_JOBS=1`.
- The real stdlib corpus as "project modules" does not satisfy the export contract (a few stdlib modules themselves rely on lenient contracts, e.g. weakref), so `selfhost_sim` measurements use `PYADAMAS_STRICT_CONTRACT=0`; contract checking is an independent static scan and does not affect the compile throughput this report cares about.
