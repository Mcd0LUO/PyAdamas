# pyadamas self-host build-scale measurements (generated)

env: pyadamas 0.952 / Linux-7.0.0-44-generic-x86_64-with-glibc2.43, nproc=96, reps=3 (median wall, max RSS).

## startup floor (hello world)

| corpus | wall_s | wall_min | RSS_kb | bin_bytes | out_sha |
|---|---|---|---|---|---|
| hello.py (1 line) | 0.07 | 0.07 | 15004 | 242800 | 5891b5b522d5df08 |

## single-module scale (real stdlib core x copies + filler)

| corpus | wall_s | wall_min | RSS_kb | bin_bytes | out_sha |
|---|---|---|---|---|---|
| scale_10k (lines=10000, funcs=957, max_br=44) | 1.67 | 1.65 | 145636 | 3976648 | 1095d0999809e2ce |
| scale_30k (lines=30000, funcs=2884, max_br=44) | 5.28 | 5.25 | 399412 | 10322944 | a4fec09df7d654cc |
| scale_60k (lines=60000, funcs=5524, max_br=44) | 11.69 | 11.60 | 727784 | 20584936 | 77784623c4669015 |
| scale_100k (lines=100000, funcs=8877, max_br=44) | 20.91 | 20.89 | 1241636 | 34758624 | df52dbb7445bd19f |

## axis A: blocks in ONE function (sequential if-branches)

| K ifs | lines | O2 wall_s | O2 min | O0 wall_s | opt delta_s | RSS_kb | ratio O2/O0 |
|---|---|---|---|---|---|---|---|
| 160 | 326 | 0.09 | 0.09 | 0.08 | 0.01 | 14980 | 1.1 |
| 320 | 646 | 0.11 | 0.10 | 0.09 | 0.02 | 15036 | 1.2 |
| 640 | 1286 | 0.17 | 0.15 | 0.12 | 0.05 | 15044 | 1.4 |
| 1280 | 2566 | 0.31 | 0.31 | 0.15 | 0.16 | 28592 | 2.1 |
| 2560 | 5126 | 0.93 | 0.93 | 0.27 | 0.66 | 73396 | 3.4 |
| 5120 | 10246 | 3.59 | 3.58 | 0.59 | 3.00 | 237656 | 6.1 |

## axis B: small functions per module

| M funcs | lines | O2 wall_s | O2 min | O0 wall_s | opt delta_s | RSS_kb |
|---|---|---|---|---|---|---|
| 250 | 2260 | 0.28 | 0.28 | 0.23 | 0.05 | 25400 |
| 500 | 4510 | 0.46 | 0.46 | 0.39 | 0.07 | 41404 |
| 1000 | 9010 | 0.90 | 0.89 | 0.71 | 0.19 | 74284 |
| 2000 | 18010 | 1.92 | 1.91 | 1.54 | 0.38 | 138724 |
| 4000 | 36010 | 4.11 | 4.07 | 3.13 | 0.98 | 268684 |

## self-host build simulation: 35 modules / 98129 lines

| mode | wall_s | wall_min | RSS_kb | bin_bytes | out_sha |
|---|---|---|---|---|---|
| JOBS=1 | 14.06 | 14.03 | 307032 | 33083192 | caf62117e216046d |
| JOBS=8(default) | 4.96 | 4.93 | 541272 | 33083192 | caf62117e216046d |
| J8+EMIT3 | 5.90 | 5.90 | 716064 | 33083192 | caf62117e216046d |

warm program-cache rebuild (same source, cache populated): 0.35s (hit=True)

sample module mod_17.py (2820 lines): median 0.55s, RSS 53324 KB

