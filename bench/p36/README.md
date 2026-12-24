# P36 性能基线重建准备

本目录保存 P36 的独立规范实现、输入/工作量定义、结构校验、长版生成器与历史 realistic 快照。旧 `bench/realistic/`、`bench/compare/` 和已有 `RESULTS-*` 不覆盖、不删除；新旧边界见 `p36_manifest.json` 的 `boundary`。

> 2026-12-24 状态：长版 N 已在安静环境校准（PyAdamas -O3 目标 0.5–1.2s），五语言长版正确性校验 6/6 通过；P36 六任务与经典 12 项长版的正式 15 轮安静环境基线均已执行完成（报告 `build/p36/p36-long.json`/`.md` 与 `build/p36/classic-long.json`/`.md`，摘要见 [docs/testing.md](../../docs/testing.md)）；P37 编译/冷自编成本核算首轮亦已完成。

## 正确性验证

小规模（默认 `N=8`）与校准后长版（`--long`）均执行五语言编译、运行、LF 归一化逐字节比较和结构检查，不做计时：

```powershell
$env:PYADAMAS_NO_PROGCACHE = "1"
$env:PYADAMAS_CODEGEN_JOBS = "1"
$env:PYADAMAS_STDLIB_DIR = (Resolve-Path "stdlib").Path
python bench/p36/run_p36.py
python bench/p36/run_p36.py --long --timeout 120
```

结果：2026-12-24 实测小规模 `6/6 cases passed`、长版 `6/6 cases passed`；机器可读结果在 `build/p36/bin/validation.json` 与 `validation-long.json`，人类可读摘要在对应 `.md`。

## 输入与工作量

- 确定性 LCG：`x = (x * 1103515245 + 12345) mod 2^31`；每个外层迭代 `r` 从 `seed=r` 重新开始。
- 六个规范任务的固定内层工作量：对象分派 100 个形状/轮、记忆化 25 个键/轮、排序 500 条/轮、队列 200 tick/轮、词频 400 词/轮、字符串 60 字符/轮。
- `input_manifest.json` 记录 `N=8` 的 LF 规范化期望输出 SHA-256。长版只改变外层 `N`，不改变生成规则、内层规模或输出协议。

## 长版生成

长版 N 已在 2026-12-24 安静环境校准（`p36_manifest.json` 的 `long_n`）：`obj_dispatch=40000`、`rec_memo=450000`、`sort_struct=3700`、`queue_sim=40000`、`dict_wordfreq=14000`、`str_build=220000`；校准前临时 N 实测 PyAdamas -O3 为 `obj_dispatch` 57.6s、`rec_memo` 1.73s、`sort_struct` 4.22s、`queue_sim` 2.57s、`dict_wordfreq` 3.45s、`str_build` 1.18s，按线性外层工作量缩放后校准值实测为 0.90–1.05s，均在目标区间 [0.5, 1.2]s。

```powershell
python bench/p36/generate_long.py --all
```

- P36 长版：`generated/long/<py|go|cpp|c|rust>/<task>.<ext>`
- 旧经典 12 项长版：`generated/classic_long/<py|go|cpp|c|rust>/<case>.<ext>`

生成器不修改原始 `bench/compare` 或 `bench/realistic` 源码。P36 长版已通过五语言正确性校验；经典 12 项长版也在 2026-12-24 完成 N 校准（固定核实测 PyAdamas `-O3` 0.492–1.316s：`fib`/`spectral_norm` 略高于 1.2s、`wordfreq` 略低于 0.5s，其余 9 项在 [0.5,1.2]s 内；全部五语言同 N 且输出一致）。

## 安静环境正式基线（2026-12-24 已执行）

以下命令已在 2026-12-24 安静环境执行完成（宿主 Python 3.14.11，`--compiler build/win/pyadamas.exe`，固定核 31，15 轮、warmup 1、`--max-opt`、CPython oracle 3 次一致性检查）；报告为 `build/p36/p36-long.json` 与 `build/p36/p36-long.md`，机器/哈希/结果摘要记录在 [docs/testing.md](../../docs/testing.md)。

```powershell
& "C:\Program Files\Python314\python.exe" "D:\code\py\PyAdamas\tools\multilang_bench.py" `
  --suite p36 --compiler "D:\code\py\PyAdamas\build\win\pyadamas.exe" `
  --source-dir "D:\code\py\PyAdamas\bench\p36\generated\long" `
  --lang-layout --max-opt --rounds 15 `
  --json "D:\code\py\PyAdamas\build\p36\p36-long.json" `
  --md "D:\code\py\PyAdamas\build\p36\p36-long.md"
```

经典 12 项长版已于 2026-12-24 用同一固定核/15 轮/`--max-opt` 环境执行完成（报告 `build/p36/classic-long.json` / `.md`；全部 12×5 语言输出与 oracle 一致且无噪声排除）：

```powershell
& "C:\Program Files\Python314\python.exe" "D:\code\py\PyAdamas\tools\multilang_bench.py" `
  --suite classic --compiler "D:\code\py\PyAdamas\build\win\pyadamas.exe" `
  --source-dir "D:\code\py\PyAdamas\bench\p36\generated\classic_long" `
  --lang-layout --max-opt --rounds 15 `
  --json "D:\code\py\PyAdamas\build\p36\classic-long.json" `
  --md "D:\code\py\PyAdamas\build\p36\classic-long.md"
```

默认 `--suite classic` 且不传 `--source-dir` 时仍读取旧 `bench/compare` 与 `bench/compare/ports`，保留旧 12 项默认行为。若机器支持固定核心，可在确认该核心空闲后追加 `--pin-cpu <id>`。

## 排名与展示边界

- `primary`：六个 P36 规范任务。五语言均须通过编译、LF 输出比较和专用结构校验；聚合还要求采样数与噪声规则合格。
- `display_only` / 不进入主聚合：`variants/variants.json` 中的 7 个非同构或复杂度不同的变体，以及旧 realistic 语义。
- 旧 `queue_sim`、`dict_wordfreq`、`str_build` 定义仅作为历史快照；P36 修正版位于 `cases/`，不覆盖旧文件。
