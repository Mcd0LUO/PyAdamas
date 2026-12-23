# P36 性能基线重建准备

本目录保存 P36 的独立规范实现、输入/工作量定义、结构校验、长版生成器与历史 realistic 快照。旧 `bench/realistic/`、`bench/compare/` 和已有 `RESULTS-*` 不覆盖、不删除；新旧边界见 `p36_manifest.json` 的 `boundary`。

> 2026-12-23 状态：本轮标准库长尾第一批实现/构建/回归占用机器，且长版 N 尚未校准，正式 15 轮安静环境基线顺延到实现稳定后执行；排期说明见 `docs/long-term-roadmap.md` 的 P36 条目。

## 本轮已做的正确性验证

仅执行小规模（默认 `N=8`）编译、运行、LF 归一化逐字节比较和结构检查；**没有执行正式计时、15 轮基线或长版运行**。

```powershell
$env:PYADAMAS_NO_PROGCACHE = "1"
$env:PYADAMAS_CODEGEN_JOBS = "1"
$env:PYADAMAS_STDLIB_DIR = (Resolve-Path "stdlib").Path
python bench/p36/run_p36.py
```

结果：`6/6 cases passed`；机器可读结果在 `build/p36/bin/validation.json`，人类可读摘要在 `build/p36/bin/validation.md`。

## 输入与工作量

- 确定性 LCG：`x = (x * 1103515245 + 12345) mod 2^31`；每个外层迭代 `r` 从 `seed=r` 重新开始。
- 六个规范任务的固定内层工作量：对象分派 100 个形状/轮、记忆化 25 个键/轮、排序 500 条/轮、队列 200 tick/轮、词频 400 词/轮、字符串 60 字符/轮。
- `input_manifest.json` 记录 `N=8` 的 LF 规范化期望输出 SHA-256。长版只改变外层 `N`，不改变生成规则、内层规模或输出协议。

## 长版生成

长版 N 是安静环境校准前的规划值，不是实测性能结果：

```powershell
python bench/p36/generate_long.py --all
```

- P36 长版：`generated/long/<py|go|cpp|c|rust>/<task>.<ext>`
- 旧经典 12 项长版：`generated/classic_long/<py|go|cpp|c|rust>/<case>.<ext>`

生成器不修改原始 `bench/compare` 或 `bench/realistic` 源码。长版尚未编译或运行；正式运行前应先做一次小规模 smoke，再在安静环境校准 N。

## 安静环境正式基线（P35 收尾后）

以下命令是**后续正式测量方案**；本轮未运行，避免与并行 P35 验证争抢资源：

```powershell
& "D:\env\python311\python.exe" "D:\code\py\PyAdamas\tools\multilang_bench.py" `
  --suite p36 `
  --source-dir "D:\code\py\PyAdamas\bench\p36\generated\long" `
  --lang-layout --max-opt --rounds 15 `
  --json "D:\code\py\PyAdamas\build\p36\p36-long.json" `
  --md "D:\code\py\PyAdamas\build\p36\p36-long.md"
```

经典 12 项的长版可单独执行：

```powershell
& "D:\env\python311\python.exe" "D:\code\py\PyAdamas\tools\multilang_bench.py" `
  --suite classic `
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
