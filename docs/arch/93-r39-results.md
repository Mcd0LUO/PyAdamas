# 93 — R39 结果：stage1-frontend 4/5 层被 pa 编译器接受（L3 tokens 739/739 + ast 734/734）；12 基准全部 ≤0.95；canonical 316/316；验证分层落地（2026-12-11）

> 十一轨：**自举**（drain0 L0 接受 → drain1 L1 接受 → biglit L2/L3 接受 = stage1-frontend 4/5；L4 只剩 `str.split`）· **拆分**（asm 4 段/lower 3 段逐字节等价）· **性能**（bt2 binary_trees 1.02→0.85、qsim16 E2 默认开、jcc2 地址反馈工具、net8 stream M=8 +20–25%）· **工具**（`checkall --merge` T0–T5、L4 缺口清单）。

## 0. 闸门

- full：suite **808/0**、difftest **738/0**、bench-12x4 48/48、win64、mn_skeleton、cache_key、check_size（含文档数字）全绿。
- **全量 ASan 808/0**（runtime 改动：bt2 RC/GC 快路径 + net8 recv 快路径）。
- **net 门禁 PASS**（netbench A/B M=1/4/8 ×7 + 缩放 + 稳定性 120/120）。
- 自举 harness：canonical **316/316**（337,275 行 asm）、e2e 36/36+负例 25/25、io e2e 10/10（canonical 10/10）、ast 734/734、check 872/872、fixedpoint --quick OK。

## 1. ⭐ 自举重大里程碑：L0/L1/L2/L3 全部被 pa 编译器接受

`tools/selfhost_stage1_frontend.sh` 最终实测：**accepted = 4/5**。

| 层 | 结果 | 钩子里程碑 |
|---|---|---|
| L0_lexer（1001 行） | **ACCEPT** | tokens 739/739 vs stage0 |
| L1_parser（2967 行） | **ACCEPT** | ast_raw 739/739（语义 681 同 + 53 desugar-scope 预期差异） |
| L2_frontend（4761 行） | **ACCEPT** | ast 734/734 |
| L3_full（5756 行） | **ACCEPT** | **tokens 739/739 + ast 734/734** |
| L4_typecheck（9160 行） | 未接受 | 首错 `method call .split`（typecheck.py 7 处）；其余 20 个构造全部 accepted |

**L0（drain0）**：`cast_i64` 内建、float(str)、IR 文本读入改 newline 空串（stage0 Constant::quote 不转义 CR）、**libstdc++ std::sort 深度耗尽后 `__partial_sort` 回退逐条复刻**（L0 的 349 活区间必触发）、if/elif 条件行号、u64 算术（divq/mod/shrq、2 的幂常数除数）。
**L1（drain1）**：**空 list 隐式字段类型洞回填**（两阶段 prescan：写点证据→使用点回填→布局定稿，单态唯一才回填；stage0 对声明类外读 clone_holey 的语义差异已记录）、list(str)/list(list[T])、len_bytes、int(str)/float(str)、str(int/bool)、空 list 字面量按形参定型。
**L2/L3（biglit）**：**const.big + `.Lbig` 池**（十进制归一化含 0x/0o/0b/_/u64 后缀、limb 表/对齐/`pa_register_literals` 计数、装载）、big 类型面（coerce/算术/位运算/真除/比较含 NaN 逻辑/转换/print/真值）、**typed literal 三形态逐字节**（AnnAssign 折叠负数=const.big+pa_big_neg、实参/字段/return accept_literal_into、big 上下文 u64 大字面量改写）、类指针间 coerce 无指令、循环变量按容器元素类型流敏感窄化；含 big 模块不发 `pa_disable_unknown_index`（stage0 needs_dynamic_big）。

**canonical 净增 25 例 → 316/316 逐字节**（drain0 7 + drain1 11 + biglit 7，含 big_literal/arith/compare/convert/func/class/loop）。

**下一堵墙（唯一）**：L4 `str.split`（`pa_str_method SPLIT` + list[str] 返回 + rc_temp）→ L4 接受后 stage1-frontend 完整；随后是 **L5 = 整个 21k 行编译器**（把 lower/asm 段加进拼接）→ stage2 fixed-point。

## 2. 自举巨型文件拆分（asm 4 段 / lower 3 段）

- `asm.py` 5755 → `asm_parse` 1413 / `asm_analysis` 1239 / `asm_emit` 1750 / `asm` 1377；`lower.py` 6801 → `lower_base` 2440 / `lower_expr` 2321 / `lower_stmt` 2058；纯文本按原行序切分、零逻辑改动、显式顺序契约。
- 等价性证明：`tools/selfhost_split_check.py` 剥头后按序拼回 == 原文件**逐字节**；同步全部拼接入口（asm_diff/e2e/io_e2e/bootstrap/probe/corpus_report/checkall）。
- 顺带修复 `stderr_note` canonical：`asm_emit.py` 补 R15 str(int)<10 驻留表快路径（`pa_char_tab`）→ io e2e canonical 10/10。

## 3. 性能：binary_trees 1.02→0.85（bt2）、queue_sim 1.07→1.05

**bt2 RC/GC 快路径三件套**（`PYADAMAS_RC_FASTPATH` 默认开，=0 全回退）：同页 put 缓存（页位图定位缓存，3 条失效规则）、GC 记账去原子（单线程单堆普通读写）、退出时 release 跳过（粘性「从未出现非永生 untracked/leaf」）。
- binary_trees Ir **3.31M→2.82M（−14.6%）**；官方 pin **1.02→0.85**（N=12，15 轮）；12 基准其余 ±0.3% 内；realistic 无回退；全量 ASan 808/0；difftest 738/0。

**qsim16 E2 内联元组定偏移读**（`PYADAMAS_ITUP_LOAD` 默认开，=0 回退）：函数内可证内联元组（tuple.new ≤8/本地 list 只 append 内联元组）打 `inline_tuple_base`，后端 `base+48+8*idx` 直接寻址并走 Cmp/Bin 融合；queue_sim Ir **303.63M→297.03M（−2.18%）**、配对墙钟 **−1.0~1.2%**（3 窗同向），18 例中只有 queue_sim asm 变化（其余逐字节相同）；realistic queue_sim **1.07→1.05**、str_build 0.99。**E1 判负**（list_ptr 跨块提升 +19.4M Ir：RA 保不住新跨块 vreg，2 个全部落栈）。

**jcc2 JCC 地址反馈工具**（opt-in，无默认机制）：callgrind 热 taken 越界审计 + 死点 padding δ 搜索 → obj_dispatch 单点 2 字节填充 **−4.4%**（两窗 2.6–4.4%）；静态规则覆盖不足（18 例仅 2 例可静态标热，obj_dispatch/dict 热点是前向 je）→ 不默认开，工具入 `tools/jcc_layout.py`。

**net8 stream M>1 快路径**（`PYADAMAS_NET_RECVFAST` 默认开，=0 回退）：折叠资格判定先无锁窥视 `rb->cap`（>8KB 整段跳过）、wait-first 空缓冲探测并入主锁。A/B：stream-8B M=8 **1.20x**（复核 1.25x）、stream-64B M=4 1.13x、stream-4KB M=4 1.17x；M=1 0.98–1.01；pp M=8 0.93x 经 `=0` 对照证明为布局噪声。net 门禁 PASS。

**nsplit**：native_sigs 拆 2 TU（parse 512 / api 188），热 TU **8.80→4.08s（−54%）**，中位增量不变；clean J16 配对 −1.18%/−0.92%（噪声带）→ 拆 TU 不降 clean 总 CPU 结论第三轮复现；静载真 Top TU 修正为 main.cpp 9.18s。

## 4. 验证分层工具落地（checkall --merge）

- T0 quick（总是）→ T1 codegen（+difftest 全量+bench-12x4）→ T2 runtime（+ASan 全量）→ T3 net（+门禁）→ T4 selfhost（按文件映射单 harness，canonical run-ok 每 5 例抽 1）→ T5 `--full`（full+net+自举 5 项+pin/realistic）。
- 实测：只改 docs **73.5s**（full 149.9s）；只改 backend 90.9s；只改 runtime 150.2s（含 ASan 808 例 69.8s）；只改 selfhost/lower 206.5s（T4-CANON 51.4s）。`--plan` 可预演、无编译器可用；未知路径保守升 T1。

## 5. 12 基准 pin-min（R39 收尾，15 轮，loadavg 4.6–9.0）

| 用例 | PyAdamas | Go | pa/Go |
|---|---|---|---|
| nqueens | 39.5 ms | 64.7 | **0.61** |
| wordfreq | 13.7 ms | 22.1 | **0.62** |
| mandelbrot | 11.3 ms | 17.5 | **0.65** |
| nbody | 7.2 ms | 10.0 | **0.72** |
| matmul | 4.1 ms | 5.3 | **0.77** |
| fasta | 3.7 ms | 4.5 | **0.83** |
| fib | 14.6 ms | 17.4 | **0.84** |
| spectral_norm | 13.3 ms | 15.9 | **0.84** |
| binary_trees | 3.5 ms | 4.1 | **0.85** |
| collatz | 13.7 ms | 15.6 | **0.88** |
| sieve | 5.6 ms | 6.3 | **0.89** |
| fannkuch | 5.6 ms | 5.9 | **0.95** |

**12 基准 pa/Go 0.61–0.95（全部明显低于 Go）**；realistic：dict 0.66、sort 0.66、rec 0.65、obj 0.83、str_build 0.99、**queue_sim 1.05**（唯一 >1.0）。

## 6. 下一步（R40）

1. **stage1-frontend 收尾**：L4 唯一缺口 `str.split` → L4 接受 + check 739/739 与 872/872 对拍；随后 **L5 = 整个编译器（+lower/asm 段）自编译** → stage1-full。
2. **stage2 fixed-point**：pa 编译器编译自身 → 产物再编译自身 → 输出逐字节一致；构建缓存/确定性契约先立。
3. queue_sim 1.05（E1+RA 协同：caller-saved 分配/热跨块 vreg 优先级）；JCC δ 管线扩展到静态可标热的部分。
4. 自举源 typecheck.py 拆段（5184 行）/pa_compiler 驱动拆分；native_sigs parse TU 6.9s 再拆（可选）。
