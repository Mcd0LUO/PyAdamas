# 156 — R67 IR 内存交接：可行性测量与设计（R68 施工依据；R68 落地 / R69 翻默认）（2026-12-13）

> 背景：R66 T-SPEED 把 irparse 再降 18.2% 后 ×2s 目标仍未达（见 [155-r66-results.md](155-r66-results.md) §5），
> 并把「IR 内存交接」列为 R67 独立任务；[127-r58-tspeed-batch.md](127-r58-tspeed-batch.md) §4.1 曾把
> `lower → IR 文本 → irparse → asm` 的文本往返列为「最大单点」，并预估「自编译可再省 30–40% 内部时间」。
> 本轮**不改 src/runtime/selfhost 行为代码**，只做同窗口测量与两条路线设计，供 R68 施工。

## 0. 结论摘要（先看这里）

1. **R66 tip（8838b5c0）实测 L5 自编译 = 63.46 s（plain 墙钟；内部各相和 59.86 s）**，逐相：
   **lower 55.2%、frontend 12.1%、analyze 17.8%、emit 9.1%、
   irparse 4.6%**、asmmeta 0.2%、join 0.8%、写盘合计 ~0.2%。
   → **irparse 已只有 ~4–5% wall**（R59 `pc_irfast` 快加载后）。127 §4.1 的「30–40% 内部时间」
   是 R58 旧 `parse_ir` 口径（当时 IR 重解析占 57.3%、L5 28.4s），**在当前树上不成立（负结论，见 §7）**。
2. 文本往返的可测部分（dump_ir 文本装配 + `.ir` 写盘 + irparse）合计 **3.50 s ≈ 5.5% wall**；
   其中逐指令解析（`irf_inst_line`）占 irparse 的 64.3%。
3. 收益分档（L5 自编译，同窗口）：
   - **路线 B**（保留文本契约/调试路径，默认内存交接；R69 起 `.ir` 默认仍落盘保契约，`CANON_IR_TEXT=0` 可关）：**1.2–1.7 s ≈ 1.8–2.7% wall**
     （省 dump_ir + 写盘 + irparse 的文本层；适配器仍付逐指令解析）。**工作量 ~0.5–1 人日，风险低**。
   - **路线 A**（结构化发射：lower 直接构造 Module/Inst，文本只为调试/契约）：区间 **2.6–3.9 s ≈ 4.1–6.1% wall**
     （上界 = 文本往返全量 + 指令文本构建；文本构建成本按微基准 371.8 ms 折算）。
     **工作量 ~1.5–2.5 人日，风险高**（88 个发射点 / 40+ 个 `e_*` 助手 + 每段 ≤1200 行拆分纪律）。
4. **建议 R68 先落地 B**（开关默认关→A/B 后再翻默认；`.ir` 契约测试开调试模式），同窗口量出 B 的真实收益，
  再决定 A 是否值得；**不建议**为 572 语料 harness 做 handoff（进程开销占其 wall 57.8%，见 §3/§7）。
   **R68 已落地、R69 已翻默认**（A1 = 交接 + `.ir` 落盘，`PYADAMAS_IR_HANDOFF=0` 回退；实测回填见 §4.4/§4.4.1）。

## 1. 测量口径与环境

| 项 | 值 |
|---|---|
| 仓库 / tip | `pyadamas` master **8838b5c0**（R66 末：T5 全绿、fixedpoint PASS）；worktree `/src/luo-proj/.wt/r67-irhandoff` 分支 `r67-irhandoff` |
| stage0 | `/src/luo-proj/pyadamas/build/lead/pyadamas`（R66 tip 构建） |
| L5 拼合件 | `/tmp/r67ih/amal/L5_full.py`，3,093,489 B，sha256 `ec141325…c3a0fa6`（tools/selfhost_splice.py gen，AST+token 双校验通过） |
| pa_bin / pa_bin_prof | 由 stage0 `build -O2` 编 L5 / L5_prof，sha256 `4cf12b67…` / `3f779cc9…`（构建记录见 `<work>/results/build.json`） |
| 机器 | 96 核共享机；测量窗口 loadavg **6.96 / 7.45 / 7.77**（03:32 采样；R67 并行轨 r67-m4-tail2/r67-cov-b02/r67-flake-163 同期在跑，round2 起负载升到 ≥20，仅作噪声对照） |
| 测量工具 | `tools/pa_speed_profile.py build`（L5 拼合 + pa_bin + 10 相插桩 pa_bin_prof，插桩透明性校验）+ 本轮新增 `tools/ir_handoff_probe.py`（L5 自编译逐相 + dump/逐指令解析计时变体 + 语料级委托） |
| 数据文件 | `<work>/results/l5_handoff.json`、`<work>/results/profile_asm.json`；本文数字由上述 JSON + 一次性 render 脚本（work 目录）生成，口径见 §8 |

**相定义**（插桩点在 `compile_canonical`，与 `pa_speed_profile.py` INSTR_PATCHES 一致）：

| 相 | 区间 | 内容 |
|---|---|---|
| read | t0→t0a | `read_source(srcpath)` |
| frontend | t0a→t1 | `parse_source` + `desugar_module` |
| lower | t1→t2a | `lower_sync_opt_level` + `lower_module_ir`（**含 IR 指令文本构建与 `dump_ir` 文本装配/join**） |
| irwrite | t2a→t2 | 打开/写入/关闭 `<out>.ir`（文本已由 lower 返回） |
| irparse | t2→t2c | `irf_load_module(irtxt)`（IR 文本 → asm `Module` 对象；含逐指令解析） |
| asmmeta | t2c→t2b | bigs/imports/handler/gen 池交接 + `irf_scan_src(源文本)` + 类元数据（`build_class_meta`） |
| analyze | t2b→t2bb | `analyze_func` × 全部函数 |
| emit | t2d→t2f | `emit_module(m)` → asm 行 `list[str]` |
| join | t2f→t2e | `"\n".join(asm_lines) + "\n"` |
| asmwrite | t2e→t3 | 打开/写入/关闭 `<out>`（`.s`，112.8 MB） |

注：**handler 交接、bigs/imports/gen 池在 R39/R46/R57/R60 已经_process 内直传**（`.ir` 文本不含这些表），
文本往返只剩「核心 IR（funcs/blocks/insts/槽/类/字符串池）」一段——这是本轮能省的边界。
插桩透明性：pa_bin_prof 与 pa_bin 的 `.s`+`.ir` 逐字节一致（每轮校验，rounds 内记录 `prof_s_equal_plain=true`）。

## 2. L5 自编译逐相数据（min 轮）

| 相 | us | ms | 内部占比 | wall 占比 |
|---|---|---|---|---|
| read | 28,088 | 28.1 | 0.0% | 0.0% |
| frontend | 7,231,455 | 7,231.5 | 12.1% | 11.4% |
| **lower** | 33,058,566 | **33,058.6** | **55.2%** | **52.1%** |
| irwrite | 26,447 | 26.4 | 0.0% | 0.0% |
| **irparse** | 2,730,182 | **2,730.2** | **4.6%** | **4.3%** |
| asmmeta | 116,251 | 116.3 | 0.2% | 0.2% |
| analyze | 10,649,762 | 10,649.8 | 17.8% | 16.8% |
| emit | 5,430,147 | 5,430.1 | 9.1% | 8.6% |
| join（asm） | 506,566 | 506.6 | 0.8% | 0.8% |
| asmwrite | 81,133 | 81.1 | 0.1% | 0.1% |
| **内部合计** | — | **59,858.6** | 100% | 94.3% |
| **plain 墙钟** | — | **63,460.9** | — | 100% |

- 产物：`.s` 112,834,030 B（5,339,092 行，md5 `b5a11078…`）；`.ir` 29,052,908 B（701,667 条指令行、57,078 块、2,790 函数）。
- 轮次：round1 plain 63,460.9 ms（采用）；round2 plain 85,612.6 ms / 内部 169,244.5 ms——**外部并行 T5 负载冲击**（loadavg ≥20），
  只用于说明噪声量级，不参与结论。另有一次隔离 plain 59.7 s（loadavg ~7，单独一轮），说明同窗口波动约 6%。墙钟−内部差（1.6–8.6 s 视窗口）含进程启动、运行期初始化、退出清理与窗口噪声，**不作精确口径**。
- 解读：`lower` 的 55.2% 里，**IR 指令文本构建是 handoff 可触达的部分**（指令格式化 + `dump_ir` 装配），
  其余是 lowering 语义逻辑（推断/layout/thunk/RC 记账），属于 lower 性能轨（独立任务），不在本文收益里。

### 2.1 文本往返拆解（dump/instparse 计时变体）

在 `L5_prof` 生成的副本上追加三组纯计时（只写 stderr）：`dump_ir` 起止、`irf_load_module` 内
`irf_inst_line` 调用区间累加、prof 行追加 `instparse_us`。**单独跑一轮**（无法在采用轮同跑：插桩会
改变 `compile_canonical` 外围代码布局，见下方负结论），该轮 wall **60,187.7 ms** / 内部 57,160.9 ms，
产物 `.s` md5 = `b5a11078…` 与 plain 轮**逐字节相同**（透明性成立）。同一次运行内：

| 项 | ms | 说明 |
|---|---|---|
| irparse 全量（本轮） | 2,669.2 | `irf_load_module`；含逐指令计时插桩的少量开销 |
| 逐指令解析 instparse | **1,717.4** | 占本轮 irparse **64.3%**（计时开销使其略偏高；真实约 62–64%） |
| 文本层（irparse − instparse） | ~951.8 | 29 MB 文本 split + 头部/类/池解析 + Func/Block/Param 构造 |
| dump_ir 文本装配 | **744.8** | 单次调用：headers + 逐行 `"  "+r.text+note` + `chr(10).join`（29 MB 文本） |
| irwrite | 25.0 | 写 29 MB `.ir` |

按上表折算到采用轮（wall 63,460.9 ms）：instparse ≈ 2,730.2 × 64.3% ≈ **1,756 ms**；
**文本往返可测上界 = dump 744.8 + irwrite 26.4 + irparse 2,730.2 = 3,501.4 ms（5.52% wall）**。

复跑验证（同一脚本 `tools/ir_handoff_probe.py l5 --dump-only`，同日窗口、wall 57,787.1 ms）：**dump_ir 737.3 ms /
instparse 1,740.7 ms（占 irparse 64.7%）/ irparse 2,689.8 ms**，与上表差 <1.5%——分解可复现；命令见 §8。

> **负结论（方法学，R68 前置度量要避坑）**：最初把计时语句插在 `dump_ir`/`lower_module_ir` 内，
> pa 自编译产物在**运行期**报 `TypeError: dynamic method call: invalid receiver`（小输入与大输入都复现；
> 只加 `_td0: float = time.perf_counter()` 也会）。根因不是锚点，而是 **L5 拼合件里 `import time`
> 在 pc 段（lower 段文本之后）**：pa canonical 对「先使用、后 import」的模块级名字生成 dynamic 调用，
> 运行期 receiver 无效。把 `import time` 提到全文件最前后插桩即正常。该问题已修进
> `tools/ir_handoff_probe.py`（`DUMP_PATCHES` 首项预插 `import time`），并在 §7 记为 R68 前必读。

## 3. 语料级相分布（572 asm 例）

| 相 | ms（572 例合计） | 内部占比 | wall 占比 |
|---|---|---|---|
| **wall** | **11,596.0** | — | 100% |
| 进程开销（启动+初始化+退出） | 6,700.2 | — | **57.8%** |
| **内部合计** | **4,895.8** | 100% | 42.2% |
| read | 71.1 | 1.5% | 0.6% |
| frontend | 716.2 | 14.6% | 6.2% |
| **lower** | 2,102.9 | **43.0%** | 18.1% |
| irwrite | 44.3 | 0.9% | 0.4% |
| **irparse** | 525.6 | **10.7%** | 4.5% |
| asmmeta | 26.0 | 0.5% | 0.2% |
| analyze | 441.5 | 9.0% | 3.8% |
| emit | 885.6 | 18.1% | 7.6% |
| join | 42.7 | 0.9% | 0.4% |
| asmwrite | 39.9 | 0.8% | 0.3% |

同窗口 stage0 对照：asm -O0 4,784.5 ms / asm -O2 4,660.6 ms → **pa_wall/stage0_O2 = 2.49×**（pa 小文件编译仍明显慢于 C++，差距主要在进程开销与 IR 文本往返）。

- 语料级 wall 的主体是**进程开销**（每例起一个新 pa_bin；startup 占 57.8% wall），
  handoff 只作用于内部相，对 harness wall 的影响 = 内部占比 × 内部节省。
- R66 T-SPEED 的 irparse 微优化（-18.2%）已在树内：本轮 irparse 占内部 10.7%。

## 4. 内存交接收益模型（不是只减 irparse）

### 4.1 可省 / 不可省

```text
现状:  AST → lower(IrMod + 逐指令 text) → dump_ir(文本) → 写 .ir → irf_load_module(文本→Module) → asm
可省:  dump_ir 装配 + .ir 写盘 + IR 文本 → Module 的文本层（split/headers/note）；结构化发射还可省
       逐指令文本格式化与 irf_inst 解析
不可省: lower 语义、asm 的 analyze/emit/join/写 .s（不在交接面）、源文本快扫 irf_scan_src（asmmeta；
        lower 未导出 names/lines/classes，本轮不做）、-O2 的 IR 文本 opt 管线（opt_apply 在文本域）
```

### 4.2 收益公式与数字（L5，采用轮）

设 dump = dump_ir 实测、inst = 逐指令解析折回值、fmt = 指令文本构建微基准（701k 行典型 IR 文本 + join，pa -O2 本机构建）：

| 档 | 公式 | ms | wall 占比 | 对应改动 |
|---|---|---|---|---|
| 仅 irparse 继续微优化（对照） | irparse | 2,730.2 | 4.3% | 已到收益尾部（R66 -18.2%） |
| **B：默认内存交接**（文本契约保留为调试路径） | dump + irwrite + (irparse − inst) | **1.2–1.7** | **1.8–2.7%** | lower 导出 IrMod + `irf_from_lower` 适配器 + `.ir` 落盘开关 |
| **A：结构化发射 + 无文本默认** | dump + irwrite + irparse + fmt − 残差 | **2.6–3.9**（区间 2.6–3.9 s） | **4.1–6.1%** | B 的全部 + 88 个发射点/40+ `e_*` 助手结构化 |

说明：
- B 的适配器仍逐条 `irf_inst(r.text, r.typ, r.line)`（**逐指令解析照付**），只省文本 split/header/note 层与 dump/写盘；
  若适配器改成 `irf_inst` 直调（跳过 `split_note`）可再省 ~10% inst（未计入 B 的保守值）。
- A 的 fmt 由微基准折算（`371.8` ms 为 701k 行基准，含 `\n".join`），区间按 0.7–1.3× 计；
  残差 = 注释/失败路径仍需少量文本（~8 个 op 的 asm 注释与 `ins.text` 失败信息）。
- **风险调整后建议按 B 的实测值决策**：A 的增量（inst + fmt ≈ 2.1 s ≈ 3.3% wall）
  不足以抵消 88 个发射点的长期维护风险，除非 R68 的 T_IRFMT 消融实测确认 fmt 显著高于微基准。

### 4.3 语料级（572）

- 语料级文本往返全量 = irparse 525.6 + irwrite 44.3 + dump 47.4（按 L5 的 dump/lower 比例估）= **617.3 ms** = 内部 12.6% / wall 5.3%；但 B 档适配器仍付逐指令解析（约 64% irparse），实际可省 **167–279 ms = 内部 3.4–5.7% / wall 1.4–2.4%**。**收益太小**：语料 harness 的正确结论是不做（负结论 §7）。
- M4/canonical 的进程级并行（16 路）已把 wall 摊薄到 startup 主导；handoff 对 M4 门禁耗时无可测价值。

### 4.4 R68 实测回填（路线 B 落地后，2026-12-13；施工分支 r68-irhandoff-b @ f9d9f2f8/d7dfa36f，基于 61a4b677）

> 口径：worktree 私有 stage0 `build/r68-irhandoff-b/pyadamas` + `tools/pa_speed_profile.py build --work /tmp/r68ih`
> 的 pa_bin（L5 拼合件 3,106,632 B）；`tools/ir_handoff_probe.py l5 --handoff`（A0 文本路径+.ir / A1 交接+.ir /
> A2 交接+不落 .ir）与 `corpus --handoff`。共享机 loadavg **5.8–12.6**（远大于收益本体，见噪声结论）；
> 产物：`/tmp/r68ih/results/handoff_ab_l5.json`、`handoff_ab_corpus.json`。

**L5 自编译（同窗口 min 轮）**：

| 变体 | min wall ms | Δ vs A0 | 逐字节证据 |
|---|---|---|---|
| A0（基线：文本解析 + .ir 落盘） | **62,201.7** | — | `.s` md5 `762693472c64`；`.ir` md5 `d91f39c4829b` |
| A1（交接，.ir 仍落盘 = 契约模式） | **57,993.0** | **-4,208.7 ms（-6.77%）** | `.s`/`.ir` 与 A0 全等 |
| A2（交接，不落 .ir = 生产形态） | **58,586.1** | **-3,615.6 ms（-5.81%）** | `.s` 与 A0 全等；无 `.ir`（预期） |

顺序平衡复测（A0/A2 成对相邻 ×3 轮取 min）：A0 57,551 / A2 55,729 → **-1,822 ms**；三对差 7,894 / -72 /
5,383 ms → **单轮墙钟噪声 ±1–8 s，绝对值受共享机负载主导**（同窗口 loadavg 波动 5.8→12.6）。

**相级插桩（pa_bin_prof，同窗口顺序 A0→A1→A2，单位 us）**：

| 相 | A0 | A1 | A2 | 解读 |
|---|---|---|---|---|
| lower | 30,562,018 | 29,589,040 | 28,453,270 | A1→A2 -1.14 s = 省 dump_ir 文本装配（含顺序漂移） |
| irwrite | 33,491 | 26,456 | 2 | A2 不落 .ir（实测 ~0） |
| irparse | 2,252,609 | **1,533,864** | 1,481,100 | A0→A1 **-0.72 s = 省文本层**；余下 = 逐指令解析照付 |
| frontend/analyze/emit/join | 8.44/9.76/5.06/0.52 s | 7.35/9.92/5.08/0.51 s | 7.15/9.66/5.05/0.45 s | 顺序漂移量级 ~1 s，说明单轮 wall 差含系统漂移 |

- **结论**：B 路线实测与 §4.2 区间（1.2–1.7 s）一致 —— 文本层 0.72 s + dump ~0.7–1.0 s + 写盘 0.03 s ≈
  **1.5–1.75 s**；同窗口 min 轮差（1.8–4.2 s）均 > 1.2 s 目标，但绝对值不可跨窗口比（只可比比值）。
  A1 与 A2 的 min 轮差（0.59 s，A2 反而略慢）在噪声内：**本窗口无法分辨 CANON_IR_TEXT=0 的增量**，
  但相级 lower/irwrite 已证 dump 与写盘确实被省掉，生产形态仍建议 `CANON_IR_TEXT=0`。
- 语料级（572 asm_cases，`pa_bin batch` 单进程，2 轮 min）：A0 2,277.5 / A1 2,297.0 / A2 **2,157.2 ms**
  （A2 **-120.3 ms / -5.3%**）；三变体 572 例 `.s` 聚合 md5 `8967af3a29f6` 全等 → **batch 单进程连续编译
  IrMod 池无状态泄漏**；与 §4.3 判断一致：进程开销主导，harness 不做交接。

**正确性回归（R68 施工验收）**：

1. canonical 572/572：`PYADAMAS_IR_HANDOFF=0/1` 各跑一次 `tools/selfhost_asm_diff.sh --canonical`：
   `pass=572 fail=0 skip=0 ir_ok=572`（交接开时 IR+asm 仍逐字节相同）。
2. fixedpoint：官方 `bootstrap_fixedpoint2.sh --fixedpoint`（默认关）**PASS**：P1==P2（5,354,632 行 asm）、
   stage2==stage3、行为等价 16/16；**交接开**（handoff=1 + CANON_IR_TEXT=0）手工复现：P1==P2
   （asm md5 `762693472c64`）+ stage2==stage3 + 行为等价 8/8（stage1 vs stage2，canonical，stdout+rc+asm）。
3. `--opt=*` 路径交接**不生效**（`opt_apply` 在 IR 文本域）：`--opt=fold` 时 handoff=0/1 的 `.s`/`.ir` md5 全等。
4. 静态判据：`tools/pc_irfast_check.py --from-lower` = 585 例同源两路 Module 全字段相等（572 asm_cases
   全过 + 13/20 tests/run）；7 例 tests/run 在 CPython 下 lower 行为与 pa 不同（结构体/cimport/注解类
   用例），单列 CPY-DIFF（非交接差异；真实 pa 端到端已由 1/2 覆盖）。L5 的静态 from-lower 未跑：
   CPython 解释执行 L5 的 lower 需 >15 min（且需补 pa 内建），L5 由端到端逐字节（上述 1/2）覆盖。

**开关语义（R69 起）**：`PYADAMAS_IR_HANDOFF`（默认 **1** = 内存交接；`=0` 回退旧文本解析路径）控制
Module 来源；`CANON_IR_TEXT`（默认 1）控制 `.ir` 落盘（`=0` = 生产形态 A2，只写 `.s`）。交接生效条件 =
快路径开 + 交接开 + 无 `--opt` 文本优化管线；每次 `compile_canonical` 开头重设（batch 不泄漏）。
默认与回退两态的 `.s`/`.ir` 逐字节相同（R69 A/B 实测见 §4.4.1）。

### 4.4.1 R69 翻默认回填（A1 生产路径，2026-12-13；分支 r69-irhandoff-default）

> 口径：worktree `/src/luo-proj/.wt/r69-irhandoff-default`（master 4b21ec88，无 C++/runtime 改动），
> stage0 = 私有 `build/r69-irhandoff-default/pyadamas`；L5 拼合件 3,129,234 B
> （`tools/pa_speed_profile.py build --work /tmp/r69ih --regen`，pa_bin = stage0 `build -O2`）；
> 同窗口 A/B：`tools/ir_handoff_probe.py l5 --handoff --rounds 2`（A0 = 显式 `PYADAMAS_IR_HANDOFF=0`；
> A1 = 不设环境变量 = R69 生产默认；A2 = 默认 + `CANON_IR_TEXT=0`）+ `pa_bin_prof` 相级插桩
> （A1/A0 交替 2+2 轮）+ 顺序平衡成对复测（A0/A1 相邻 ×2）。共享机 loadavg 5.9–12.6（另有 R69 并行轨）。
> 产物：`/tmp/r69ih/results/handoff_ab_l5.json`、`handoff_ab_corpus.json`。

**L5 自编译（同窗口 min 轮，probe A/B）**：

| 变体 | min wall ms | Δ vs A0 | 逐字节证据 |
|---|---|---|---|
| A0（`PYADAMAS_IR_HANDOFF=0` 回退：文本解析 + .ir 落盘） | **56,919.0** | — | `.s` md5 `b890f588fdfa`；`.ir` md5 `c4ca7f88f7b9` |
| A1（**默认**：内存交接 + .ir 仍落盘 = 契约形态） | **59,042.6** | +2,123.6 ms（本窗口噪声内偏高，见下） | `.s`/`.ir` 与 A0 全等 |
| A2（生产形态：交接 + 不落 .ir） | **55,235.2** | **-1,683.8 ms** | `.s` 与 A0 全等；无 `.ir`（预期） |

**相级定位（pa_bin_prof；A1/A0 交替 2+2 轮，同窗口）**：

| 相 | A0（两轮） | A1（两轮） | 解读 |
|---|---|---|---|
| irparse（IR→Module 构造） | 2,227,975 / 2,265,364 us | **1,577,351 / 1,730,276 us** | A1 **-0.59 s = 省文本层**（29 MB split/headers/note）；逐指令 `irf_inst` 照付 |
| lower（含 dump_ir 文本装配） | 31.05 / 31.49 s | 34.35 / 32.12 s | 两态同付 dump（`.ir` 契约）；轮间漂移 ±1–3 s |
| analyze+emit+join（应恒定） | 16.13 / 16.26 s | 16.22 / 16.09 s | 恒定 → 相级对比可归一 |

- **结论（口径修正）**：默认 A1 的物理收益 = 只省「IR 文本 → Module」的文本层解析，相级 **-0.59 s**
  （2.25 → 1.65 s）；`dump_ir` 文本装配与 `.ir` 写盘仍付（`CANON_IR_TEXT` 默认 1 保契约）。因此
  **任务预期的 -1.5~-1.7 s 对应 A2（`CANON_IR_TEXT=0`：额外省 dump ~0.7–1.0 s + 写盘 ~0.03 s）**，
  本窗口 A2 min 轮 **-1.68 s** 与 §4.2 的 1.2–1.7 s 区间一致；只翻交接开关（A1）拿不到这 1 s。
- **wall 噪声声明（负结论）**：本窗口共享机多轨并行，同输入 A0 四轮 56.9–72.3 s、A1 四轮 58.4–59.2 s；
  probe 两轮 A1 单轮偏高 0.8–1.7 s、平衡成对两对 Δwall 3.3/13.4 s。A1 与 A0 的 wall 差（-0.6 s 量级）
  被 ±1–15 s 窗口噪声完全淹没，**不作收益判据**；A1 收益以相级 irparse（-0.59 s，两轮可重复）为准，
  A2 以 min 轮 -1.68 s 为准。

**正确性 / 回归（默认态，R69 验收）**：

1. canonical 572/572（**默认与回退两态**）：`bash tools/selfhost_asm_diff.sh build/r69-irhandoff-default/pyadamas --canonical`
   与 `PYADAMAS_IR_HANDOFF=0 ...` 均为 `pass=572 fail=0 skip=0 ir_ok=572 runtime_ok=572 total_asm_lines=674961`
   （IR+asm 与 stage0 逐字节；两态产物逐字节相同）。pa_compiler 构建缓存键随源码自动换 key：首轮冷构 ~24 s，
   回退轮 `cache hit`。
2. fixedpoint（**默认**）`bash tools/bootstrap_fixedpoint2.sh --stage0 ... --fixedpoint`：**PASS** ——
   P1==P2（5,373,341 行 asm 逐字节，sha256 `79887b8e0c94f2df…`）、stage2==stage3（`a38395ac39239034…`）、
   行为等价 16/16（diff=0）；P1/P2 目录均落 29 MB `.ir`（默认契约成立）；新指纹写入 fixedpoint 缓存。
3. suite：`bash tests/run_tests.sh ...` rc=0、**837 `ran ok`**、0 失败标记（与 R68 T5 同数）。
4. prodbin（`tools/prodbin_pipeline.py canonical --pa /tmp/r69ih/bin/pa_bin`，pa_bin 即默认交接编译的 L5）：
   `files=572 ref_ok=572 accepted=572 ir_ok=572 asm_ok=572 as_ok=572 det_ok=572 rejected=0 broken=0`
   （batch 单进程，wall 1.9 s）→ 依赖 `.ir` 的生产管线在默认态全绿。
5. corpus 扫描（`selfhost_asm_diff.sh --corpus`，tests/run 767 例，默认态）：
   `files=767 stage0_skip=2 accepted=406 ir_identical=332 asm_identical=323 rejected=359`
   —— 与 R68 master 基线（accepted 406/767、IR 332、asm 323）完全一致，`.ir` 契约无漂移。
6. 静态 from-lower 判据（`tools/pc_irfast_check.py --from-lower`）：585 例同源两路 Module 全字段相等
   （572 asm_cases + 13/20 tests/run），7 例 CPY-DIFF（CPython 侧 lower 限制，非交接差异，与 R68 同数），rc=0。
7. 语料级 batch A/B（`corpus --handoff --reps 2`，pa_bin batch 单进程）：572 例 `.s` 聚合 md5 `bb570e07ef07`
   三变体全等 → 无状态泄漏；绝对值受窗口负载主导（本轮 A0 两轮 4.9/5.9 s、A1 2.2/5.4 s，R68 对照 2.28/2.30/2.16 s），
   **语料级收益不可判、也无回归**；与 §4.3 判断一致（进程开销主导，harness 不做交接）。

**拆分纪律**：`pc_irfast.py` 873 行、`pa_compiler.py` 1200/1200（≤1200 硬限）；
`tools/selfhost_split_check.py` 的 `POST_SPLIT_EDITS[pa_compiler]` 已登记 rebuilt sha256 `57d38fdc4892d03f`，
split check 全绿（6 组逆变换 + 行限 + 顺序契约）。

**缓存键核验（§6.8）**：
- pa_compiler 构建缓存键 = sha256(manifest `--emit compiler` 拼合源码 + stage0 二进制 sha)（`tools/selfhost_asm_diff.sh:125`）：
  `IRHANDOFF_ON` 默认值改动改变拼合源码 → key 自动变化，**不会误用旧默认值（交接关）的缓存二进制**；一次冷构建后重新命中。
- `.ir` 内容与回退态逐字节相同（canonical 两态 + A/B md5 佐证）→ canonical harness 判定与 pa_compiler 缓存产物清单（`.ir` 仍在）不变。
- fixedpoint 指纹缓存包含 `selfhost/` 全部源码 sha（+ splice/manifest/stage0/rt.o）→ 本次自动失效真跑（输出「cache: 写入」新指纹），跑通后 ~1 s 复用。
- **结论：无需新增/修改任何缓存键**。生产形态 A2（`.ir` 缺失）本轮不进闸门默认；若将来翻 A2 默认，才需同步 pa_compiler
  缓存产物清单与 canonical `ir_ok` 判据（要求 `.ir` 存在）。

## 5. 两条路线设计

### 5.1 路线 B —— 保留文本契约，默认内存交接（推荐 R68 先做）

```text
AST → lower：IrMod（含 Rec.text，供调试/契约）→ LOWER_IRMOD_POOL 进程内交接
      → irf_from_lower(im)：Func/Block/Param/Inst 直接构造（逐条 irf_inst(r.text, r.typ, r.line)）
      → asm analyze/emit（与文本路径完全同构）
调试/契约模式（CANON_IR_TEXT=1，默认给 harness）：照旧 dump_ir → 写 .ir →（可选）再走旧 parse 校验
生产形态（CANON_IR_TEXT=0，可选）：跳过 dump_ir 与 .ir 落盘；fixedpoint P1/P2 只比 .s，不变
```

**改动面（估）**：

| 文件 | 改动 | 行数 |
|---|---|---|
| `selfhost/lower_mod2.py` | `lower_module_ir` 尾把 `IrMod` 存入新 pool（与 `BIG_POOL` 同机制）+ getter | +8–12 |
| `selfhost/pc_irfast.py` | 新增 `irf_from_lower(im) -> Module`（~90 行）+ `PC_IRHANDOFF_ON` 开关 | +100–130（719→~850，仍 ≤1200） |
| `selfhost/pa_compiler.py` | `compile_canonical` 的 IR 交接点（`if IRHANDOFF: m = irf_from_lower(lower_ir_handle()) else: m = irf_load_module(irtxt)`）；`.ir` 落盘门控 | +15–25 |
| `tools/selfhost_manifest.py` / `tools/selfhost_split_check.py` | **不改段/顺序**；`POST_SPLIT_EDITS` 的 `pa_compiler` 组重新登记 rebuilt 内容 sha（lower 组同理） | 登记项 |
| `tools/pc_irfast_check.py` | 增 `--from-lower` 模式：同一源码下 `irf_from_lower` 与 `irf_load_module` 的 Module **13 字段逐字段相等**（Inst.text/op/dst/uses/gidx/sidx/ival/tgt/tgt2/rt/func/typ/line + Module 全员） | +80–120 |
| `tools/ir_handoff_probe.py` | 已有（本轮交付）；R68 加 `--handoff` A/B 口径 | 小 |

**工作量**：0.5–1 人日（适配器 + 静态逐字段校验 + canonical/fixedpoint 回归）。

**判据（R68 验收）**：
1. `irf_from_lower` vs `irf_load_module` 逐字段等价：572 asm_cases + L5 自身 + 随机 20 例（`--verify-handoff` 模式，fail-closed）。
2. canonical：572/572 的 **IR 逐字节 + asm 逐字节**保持（调试模式开 `.ir`，与 stage0 `ir -O0` 对拍一致性不变）；
3. fixedpoint：P1==P2（asm 逐字节）、stage2==stage3、行为等价——**内存交接路径必须在 fixedpoint 下默认开**；
4. M3：`--opt-level=2` 路径**不启用** handoff（`opt_apply` 需要 IR 文本），`tools/bootstrap_o2_fixedpoint.py` G7 不变；
5. batch：572 例 `.s` 逐字节（R65 batch 语义）+ 单进程连续编译状态不泄漏（IrMod pool 每次 compile 重设）。

**风险**：
- 13 字段保真（尤其 `uses`：`irf_inst` 必须与文本路径逐字段一致；用规则 1 静态钉死）；
- `m.type_tags = lower_lang_gaps()` / `ASM_TYPE_TAGS[0]` 与 `pubs`/`cls_*` 是 `irf_load_module` 的隐藏副作用，适配器必须复刻（本文 §5.1 代码骨架）；
- 源快扫 `irf_scan_src` 仍要读源（asmmeta 0.2%），不在 B 范围；后续可让 lower 导出 names/lines 再省（收益 <1%，不做）。

**`.ir` 调试路径契约（B 的核心约定）**：`CANON_IR_TEXT=1` 时行为与今天**逐字节相同**（canonical harness/`pc_irfast_check` 用）；
R69 起**默认即此模式（A1）**：`.ir` 仍落盘（保 canonical harness/契约），Module 由内存交接直构；
可选生产形态（`CANON_IR_TEXT=0`，A2）只写 `.s`、跳过 dump_ir 与 `.ir` 落盘（§4.4.1 实测）。

### 5.2 路线 A —— lower 直接构造 Module 对象（结构化发射）

两条子设计：
- **A1 双表示**：保留 `Rec.text`（供 `.ir`/注释），另在 `fn_def`/`fn_emit` 处同步构造 asm `Inst`；
  `.ir` 关时跳过 text 构造（`IR_TEXT_ON` 门控），asm 直接得到 `Inst`。
- **A2 直造**：`fn_def`/`fn_emit` 改为接收 `(op, dst, uses, gidx, sidx, ival, tgt, tgt2, rt, func, typ, line)`，
  asm `Inst` 在 lower 内生成；`.ir` 调试时由 Inst 反渲染（渲染器必须与现文本逐字节一致）。推荐 A2，因为 A1 的 text 双写仍是主要成本。

**改动面（估）**：

| 对象 | 数量 | 说明 |
|---|---|---|
| `fn_def` / `fn_emit` 文本调用点 | **88** | `grep -c` 实测（lower_*.py）；外加 `e_*` 助手内部 10 处 |
| `e_*` 发射助手（lower_ir.py 等） | ~40 | 决定指令操作数的热路径；每个都要改成传结构字段 |
| 每段 ≤1200 行 | `lower_ir.py` **1197/1200** | 必拆新段（如 `lower_handoff.py`）→ `tools/selfhost_manifest.py` 的 `("lower", [...])` 与 `COMPILER_GROUPS` 顺序、`tools/selfhost_split_check.py` 的 `GROUPS`/`POST_SPLIT_EDITS`（新段 rebuilt sha 登记）同步；`tests/check_size.sh` 会挡 |
| asm 侧 | `Inst` dataclass 已是 13 字段 | 复用；`irf_inst` 的 op 分派可作为构造器语义参照 |
| `.ir` 反渲染器 | 1 个函数 | 只在调试模式跑；用 `tools/selfhost_asm_diff.sh --canonical`（IR 逐字节）与 `pc_irfast_check` 双重钉死 |

**工作量**：1.5–2.5 人日（结构化改造 + 反渲染器 + 全语料回归 + 拆分纪律同步）。
**风险（按严重度）**：
1. **文本契约**：`.ir` 与 stage0 `ir -O0` 逐字节是 canonical 572/572 的判据之一（`tools/selfhost_asm_diff.sh` 同时比 IR 和 asm）——反渲染器任何空格/note 差异都会红；
2. **-O2 路径不兼容**：`opt_apply` 在 IR 文本域；A 只能先覆盖 `-O0`（canonical/fixedpoint），M3 保持文本路径（两套路径并存 = 维护面翻倍）；
3. **88 个发射点改造面**：漏改一处 = 静默生成错误 Inst（比文本路径更隐蔽），必须靠逐字段等价与全语料 asm 逐字节兜底；
4. **拆分纪律**：新段登记/行数硬限/`POST_SPLIT_EDITS` sha 是硬约束（每步都要跑 `tools/selfhost_split_check.py`）。

### 5.3 对比表

| 维度 | 路线 B（文本适配器） | 路线 A（结构化） |
|---|---|---|
| L5 收益（wall） | **1.2–1.7 s / 1.8–2.7%** | **2.6–3.9 s / 4.1–6.1%**（区间 4.1–6.1%） |
| 工作量 | 0.5–1 人日 | 1.5–2.5 人日 |
| 改动面 | +~150 行、2 个既有段（无新段） | 88 发射点 + ~40 助手 + 新段 + manifest/split_check 同步 |
| 文本契约 | `.ir` 调试模式逐字节不变；默认不落盘 | 需反渲染器保证 `.ir` 逐字节；默认不落盘 |
| -O2/M3 | 不受影响（文本 opt 管线照旧） | 需双路径，-O2 仍走文本 |
| 回退开关 | `PYADAMAS_IR_HANDOFF=0` → 旧 `irf_load_module` | 同 B，且 `.ir` 渲染器可独立关 |
| 风险等级 | **低** | **高** |
| R68 建议 | **先做**（拿到真实收益数据） | 视 B 数据再做；大概率不做 |

## 6. R68 施工清单（B 优先，按序）

0. **前置度量**：在生成的 L5 副本上给 `fn_def`/`fn_emit` 的 body 构造点加 T_IRFMT 计时（只插桩副本，不改源），
   消融实测 fmt（当前用微基准 371.8 ms 估算）；若 fmt 明显高于区间，再评估 A。
1. **lower 导出**：`lower_mod2.py` 尾把 `IrMod` 存入 `LOWER_IRMOD_POOL`（替旧值、getter 同名于 `lower_big_pool` 风格），
   保持 `dump_ir` 与现有返回值不变（零行为差异）。
2. **适配器**：`pc_irfast.py` 新增 `irf_from_lower(im) -> Module`（字段映射见 §5.1 骨架）+ `IRHANDOFF_ON` 常量。
3. **静态判据**：扩 `tools/pc_irfast_check.py`（`--from-lower`）：同源码下两路 Module 全字段比对，逐用例 fail-closed；
   先跑 572 asm_cases + 20 tests/run + L5 自身。
4. **接线**：`pa_compiler.compile_canonical` 的 `m = ...` 交接点加开关；`.ir` 落盘由 `CANON_IR_TEXT`（默认 1 保持契约，
   生产/benchmark 显式 0）。先默认 `IRHANDOFF=0`，A/B 通过后翻 1；**R69 已翻默认 1（A1），见 §4.4.1**。
5. **回归**：`checkall --merge --light`；自举 canonical 572/572（IR+asm）；`--fixedpoint`（P1==P2 + stage2==stage3 + 行为等价）；
   `bootstrap_o2_fixedpoint.py` G7（保持文本 -O2 路径）；T5 轮末。
6. **度量**：`tools/ir_handoff_probe.py l5` + `corpus` 前后同窗口 A/B（`PYADAMAS_IR_HANDOFF=0/1`），把实测收益写回本文 §4。
7. **拆分纪律**：`POST_SPLIT_EDITS` 重新登记 `pa_compiler` / `lower` 组 rebuilt sha（改哪个段登记哪个），段行数 ≤1200，
   `python3 tools/selfhost_split_check.py` 必须绿。
8. **缓存键**：`PYADAMAS_IR_HANDOFF` 不改变 `.s`/`.ir` 内容（只改来源与落盘有无）→ **不加** stage0 codegen 缓存键；
   但若默认 `CANON_IR_TEXT=0` 改变 harness 缓存产物（`.ir` 缺失），需同步 `tools/checkall.sh` 的 pa_compiler 缓存键/产物清单。
   **R69 核验**：`IRHANDOFF_ON` 默认值变化会改变自举拼合源码 → `tools/selfhost_asm_diff.sh` 的 pa_compiler
   构建缓存键（= 拼合源码 sha + stage0 二进制 sha，line 125）自动换 key（一次冷构建后重新命中），不会误用旧
   默认值的二进制；`.ir` 内容不变 → canonical harness 判定不变。`bootstrap_fixedpoint2.sh` 的 fixedpoint 指纹
   缓存包含 `selfhost/` 全部源码 sha（+ splice/manifest/stage0/rt.o），同样自动失效重跑一次。**无需改缓存键。**

## 7. 负结论 / 不做清单

1. **127 §4.1 的「30–40% 内部时间」在当前树不成立**：那是 R58 旧 `parse_ir` 的 57.3% 口径；R59 `pc_irfast` 后 irparse 只剩 2.7–3.0 s（~4.3–4.6% wall），R66 又 -18.2%。**同窗口实测文本往返全量也只有 ~5.5% wall**。
2. **只做内存交接（B）的收益 ~1.8–2.7%，远小于 ×2s 目标**；×2s 的杠杆不在 IR 往返（见 §2：lower 55%、analyze 18%、emit 9%）。
3. **语料级（572 asm）不做 handoff**：内部可省 ~167–279 ms（wall 1.4–2.4%），进程开销占 57.9% 主导；M4/canonical harness 无感。
4. **单独继续优化 irparse 不做**：R66 已 -18.2%，剩余 2.7 s = 4.3% wall，微优化上限 <2%；R68 不应再投。
5. **asm 侧 join/写盘不做**：join 506.6 ms（0.8%）+ asmwrite 81.1 ms（0.1%）；`emit_module` 5,430 ms（9.1%）与 analyze 10,650 ms（17.8%）才是后端大头，属后端性能轨。
6. **-O2 / M3 链不享受内存交接**：`opt_apply` 在 IR 文本域，除非把 opt passes 迁到结构化 IR（更大工程，另立项）；A/B 都只覆盖 `-O0` canonical/fixedpoint。
7. **源快扫 `irf_scan_src` 不在 B 范围**（asmmeta 0.2%）；让 lower 导出 names/lines 的收益 <1%，不做。
8. **快照口径提醒**：本文一切绝对值都来自共享机同窗口（loadavg 6.96/7.45/7.77，03:32–03:39）；跨窗口只可比比值，不可比 ms。
9. **插桩纪律（R68 前置度量必读）**：pa canonical 对「先使用、后 import」的模块级名字生成 dynamic 调用，运行期报
   `TypeError: dynamic method call: invalid receiver`——在 L5 拼合件的 lower 段给 `dump_ir` / `lower_module_ir` 加计时
   （哪怕只加一个 `time.perf_counter()`）就会踩中，因为 `import time` 在 pc 段文本之后。修法：生成副本最前预插
   `import time`（`tools/ir_handoff_probe.py` 已内置）；R68 的 T_IRFMT/T_INST 前置度量必须复用该修法，否则会在
   「插桩导致产物异常」上误判。

## 8. 复现

```bash
# 1) 构建 L5 拼合件 + pa_bin + 插桩 pa_bin_prof（插桩透明性校验 8/8）
python3 tools/pa_speed_profile.py build --work /tmp/r67ih --regen

# 2) L5 自编译逐相（plain/prof 交错 2 轮取 min）+ dump/逐指令解析计时变体
python3 tools/ir_handoff_probe.py l5 --work /tmp/r67ih --rounds 2 --dump
#    已有 JSON 时只复测 dump/instparse 分解（~90 s，不再跑两轮 L5）：
python3 tools/ir_handoff_probe.py l5 --dump-only --work /tmp/r67ih

# 3) 572 asm 语料级相分布（委托 pa_speed_profile profile；reps=2）
python3 tools/ir_handoff_probe.py corpus --work /tmp/r67ih --reps 2
```

JSON：`/tmp/r67ih/results/{l5_handoff,profile_asm,post_measure}.json`（含 loadavg、binary sha256、逐轮数据）。
本文数字用 render 脚本从上述 JSON 生成（`render_numbers.py`，随 work 目录一次性使用；口径 = 上述命令）。

## 9. 交付物 / 未交付

- 交付：本文 + `tools/ir_handoff_probe.py`（只读测量脚本）+ `tools/README.md` 入口 + `docs/index.md` 索引；
  **未改** `src/`、`runtime/`、`selfhost/` 任何行为代码（`git diff --stat` 可证），未改 CHANGELOG/版本号。
- 未做：B 的实现（R68 施工）；语料级 dump 变体（只在 L5 上做了 dump/inst 分解，语料级用 irparse+irwrite 实测 + L5 比例外推）。
