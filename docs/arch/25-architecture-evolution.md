# 25 — 更优雅的架构：可替换的层、可验证的契约、可借鉴的 LLVM（讨论稿，2026-12-09）

> 一句话：**七阶段流水线是对的，不要推倒；未来的优雅性来自三件事——
> ① 在 IR 和 asm 之间补上真正的机器层（MIR）并让寄存器分配/调度成为可替换的层；
> ② 把「一堆手写函数」升级为「PassManager + AnalysisManager + Verifier」；
> ③ 把散落的 95 个 env 开关收敛成结构化 Options，并保留生成式闸门。**
> 本文只讨论，不改代码；`.ref_proj/llvm-project` 是可读的 LLVM 参考。

## 0. 判断架构好坏的四条标准（本项目的口径）

1. **可替换性**：换掉一层（RA/指令选择/文件格式）不需要改其他层；
2. **可验证性**：每个阶段边界有不变量检查，加优化不靠「跑基准碰运气」；
3. **可迭代性**：加一个优化 = 写一个 pass + 一条 lit 测试，而不是改 3 个上帝类；
4. **可解释性**：性能/编译时间的变化能归因到某一层、某一个 pass。

## 1. 现状体检（实测数字，2026-12-09）

| 维度 | 现状 | 风险/信号 |
|---|---|---|
| 规模 | `lower` 31.0k 行/81 文件，`backend` 19.3k/71，`runtime` 40.0k/50，`typecheck` 16.8k/47，`ir` 5.2k/17，`opt` 6.8k/20 | 复杂度集中在 lower/backend |
| 扇入 | `typecheck/typecheck.h` **41/214**、`lower/impl.h` 70 | P0–P2 已从 184 降到 41，局部性明显改善 |
| 上帝类 | Lowerer 275 方法、AsmGen 212 方法/59 字段 | P2 已拆 ClassLowerer/状态组/单模块三段；计划见 15 |
| 后端表示 | IR（三地址 + 可变槽 + vreg）→ **直接拼 asm 文本**（MItem）→ 外部 `as` | 没有 MIR、没有指令调度、没有 MC；RA 只有「整函数常驻 6 槽 + 块内借用 r8–r11」（`docs/regalloc.md`） |
| 优化器 | 24 个 pass 的顺序契约（`tools/check_pass_order.py`），手写函数 | 无 analysis manager / 无失效管理 / 无 per-function pipeline；分析结果随 pass 重复计算 |
| 正确性护栏 | difftest、cache_key 行为闸门、结构/文档数字闸门、asm hash | 强于多数同类项目，但 **pass 级单测**缺（只有端到端 golden） |
| 配置 | 95 条 `PYADAMAS_*` 注册、71 个手写 `getenv` | 有 registry/`--strict` 闸门兜底，但仍是「散落 + 字符串解析」 |
| 运行时 | RC + 增量 GC（40k 行 C），`go-concurrent-gc-study.md` 论证了不能全盘 Go GC | RC 流量是性能债（见 24），但确定性析构是语言承诺 |
| 编译期 | 模块缓存 + 并行默认（P4），全缓存命中 build 14ms | 已经不错；`as` 每模块 2–5ms 是剩余税 |
| 类型/真相 | `ClassInfo` 是布局唯一真相；`TypePtr` 池化；`TcQuery` 窄接口 | 好设计，保持 |

## 2. LLVM 可吸收清单（按 ROI，不照搬）

> 参考版本：`.ref_proj/llvm-project`（codon-20.1.7 fork）。列文件只作为「读哪里」，不是要求对齐实现。

| # | LLVM 机制 | 读哪里 | 映射到 PyAdamas | 收益 | 成本 |
|---|---|---|---|---|---|
| A1 | **New PassManager**（analysis 缓存 + 失效 + per-function 循环） | `llvm/include/llvm/IR/PassManager.h` | 替换 24 点顺序契约：pass 声明「需要/保留哪些 analysis」，模块/函数/CGSCC 三层 | 加优化不再手工维护顺序；分析只算一次 | 2–3 人周 |
| A2 | **Machine IR**（MIR 非 SSA，与现有 vreg 语义天然贴合） | `llvm/include/llvm/CodeGen/MachineInstr.h`、`MachineBasicBlock.h` | IR → MIR：machine op + vreg + slot；asm 文本降级为调试输出 | RA/调度/窥孔有地基；见 24 的 R1 | 3–5 人周 |
| A3 | **LiveIntervals + RegAllocGreedy**（线性扫描/贪心） | `llvm/lib/CodeGen/LiveIntervals.cpp`、`RegAllocGreedy.cpp` | 取代「6 槽常驻 + 块内借用」；跨块/跨调用分配，spill 代价模型 | 标量循环 Ir −20~30%、IPC 提升 | 含在 A2 |
| A4 | **MachineVerifier** | `llvm/lib/CodeGen/MachineVerifier.cpp` | MIR 不变量：def-use、live interval、frame/slot 一致性，每 pass 后可开 | 把「跑基准才发现算错」变成「编译期报错」 | 0.5–1 人周 |
| A5 | **IR Verifier** | `llvm/lib/IR/Verifier.cpp` | 现有 `PYADAMAS_IR_CHECK` 只查 lowering 后；扩成每 pass 可选 | 同上 | 0.5 人周 |
| A6 | **Analysis 库**：LoopInfo / ScalarEvolution / LazyValueInfo / CaptureTracking / MemorySSA | `llvm/lib/Analysis/` | 循环结构、归纳变量、范围、逃逸、别名——bounds 版本化/RC 削减/SIMD 的前提 | 让「聪明的优化」有依据；见 24 的 R2/R3/R6 | 3–4 人周（分项） |
| A7 | **ADT**：SmallVector / StringRef / DenseMap / APInt / APFloat / Twine / Statistic | `llvm/include/llvm/ADT/` | 热路径少分配；诊断拼接；`-stats` 式 pass 效果统计 | 编译期 5–10%，代码更干净 | 1–2 人周（渐进） |
| A8 | **MC 层 + AsmPrinter**（直接出 .o，去 `as`） | `llvm/include/llvm/MC/MCCodeEmitter.h`、`llvm/lib/MC/` | 分阶段：先 MIR→asm，再可选 MC 编码/ELF 写出；复用 `PYADAMAS_LD_EXECUTABLE` | 编译期（每模块省 2–5ms）；可控 ABI/重定位 | 3–4 人周（可选） |
| A9 | **Inliner + InlineCost** | `llvm/include/llvm/Analysis/InlineCost.h`、`llvm/lib/Transforms/IPO/Inliner.cpp` | cost model + 跨函数；-O2 选择性内联（现在只有 -O3 的 `PYADAMAS_INLINE_OPT`） | 小函数热点 −5~15%（eval_a/steps） | 2 人周 |
| A10 | **lit + FileCheck** | `llvm/utils/lit/lit.py`、`llvm/utils/FileCheck/FileCheck.cpp` | pass 级单测：RUN 行 + 期望 IR；补现有 golden 的盲区 | 优化器可测试；迭代快 | 1–2 人周 |
| A11 | **CommandLine/Options** | `llvm/include/llvm/Support/CommandLine.h` | `PyadamasOptions` 结构 + `-mllvm` 式传参；env 仅作兼容映射；registry 仍生成 | 95 个开关收敛；A/B 更安全 | 1–2 人周 |
| A12 | **DwarfDebug / EHStreamer** | `llvm/lib/CodeGen/AsmPrinter/` | 现有手写 `.loc/.cfi/.lsda` 可对照收敛 | 调试信息/EH 更可维护 | 长期 |
| A13 | **CoroSplit** | `llvm/lib/Transforms/Coroutines/CoroSplit.cpp` | 对照现有 `gen_spill`（resume 多定义 vreg） | 协程设计输入 | 研究级 |
| A14 | **TableGen 式表驱动** | 现有 `rtfn.def`/`gen_rtfn.py` 已是同思路；LLVM 用 `X86CallingConv.td` 等 | 扩充到 ABI/指令表/legalize 规则 | 减少手写分叉 | 渐进 |

**吸收原则**：只吸收「机制」不吸收「规模」；每个机制必须能用现有闸门验收（asm 逐字节/difftest/bench 输出一致）。

## 3. 扬弃清单

### 3.1 保留（已经证明有效的部分）

- 七阶段单向流水线 + 「类型是唯一跨阶段载体」的契约（`docs/architecture.md`）；
- `ClassInfo` 作为布局唯一真相、`TypePtr` 池化；
- typed IR：vreg 单定义 + 可变槽位（`docs/ir.md` 已论证不上 SSA，MIR 也非 SSA，语义贴合）；
- `rtfn.def` + 生成器（运行时函数表单一来源）；
- 模块缓存/确定性并行/缓存键行为闸门（P1–P4 的成果）；
- 窄接口（`TcQuery`）与生成式闸门（结构预算/文档数字/config registry）；
- `--json-diagnostics` 与错误码体系（E1xxx–E5xxx）；
- difftest + bench-12x4 + asm hash 三道正确性护栏。

### 3.2 抛弃（accidental complexity）

- **「RA 不再投入」的结论**：`regalloc.md` 的实测结论在「6 槽常驻 + 块内借用」这代实现上成立，
  但 24 号的 Ir 数据表明该结论不能推广到 live-interval 级分配——要抛弃的是「这代 RA 够用」的假设，不是 RA 本身；
- **asm 文本作为唯一中间表示**：保留文本输出做调试/验收，但 codegen 内部应走 MIR 结构化表示；
- **24 点顺序契约**作为唯一 pass 编排：保留为「默认管线」的可读定义，但由 PassManager 执行与校验；
- **95 个 env 开关散落**：收敛为 Options + 生成映射；env 只做兼容；
- **上帝类表面**：Lowerer/AsmGen 继续按 15 号计划抽协作对象（不是重写，是搬家）；
- **per-case 特化**：已在 0.480 删除 SIMD 模板，纪律保持（24 §4）；
- **重复的构建/测试脚本逻辑**：`checkall/difftest/run_tests` 的用例发现/过滤/报告应共享一个库（长期）。

### 3.3 改造（Aufheben：保留价值、换掉形态）

| 旧形态 | 新形态 | 保留的内核 |
|---|---|---|
| IR → 手写 asm 文本 | IR → MIR → MC/asm | IR 的类型/槽语义；MIR 承接 RA/调度/编码 |
| 24 点 pass 顺序 | PassManager + 分析依赖 | 现有 pass 的语义与默认顺序 |
| 6 槽 + 块内借用 RA | live-interval 贪心/线性扫描 | 「小池 + spill 代价」的经验参数 |
| env 开关 + 手写 getenv | Options 结构 + 生成 registry | 现有闸门与 `--strict` 检查 |
| golden 端到端测试 | lit/FileCheck pass 单测 + 现有 gates | 端到端不可替代，作为最后防线 |
| RC（全量插桩） | RC + 逃逸/所有权削减 | 确定性析构的语言承诺 |

## 4. 目标架构（一张图）

```text
source.py
  → syntax (Lexer/Parser/Desugar)
  → typecheck (TypeChecker + 窄查询接口)
  → lower → IR (typed 3-address, vregs + mutable slots)
  → opt (PassManager + AnalysisManager: loop/range/alias/capture)
  → MIR (machine ops, vregs, live intervals)   ← 新增层
  → RA + scheduler + peephole (可替换策略)      ← 新增层
  → MC (encoder/object) → ld                    ← 可选替换 as

横切：Options（结构化）、Diagnostics（JSON）、Verifier（每层边界）、Stats（pass 效果）、Cache（模块/工具链身份）
```

## 5. 分阶段路线（与 24 的 R1–R8 对齐）

| 阶段 | 内容 | 对应 R | 退出条件 |
|---|---|---|---|
| **P-A** | MIR 骨架 + LiveIntervals + 贪心 RA + MachineVerifier；默认关，asm hash 门禁 | R1 | nbody/spectral Ir −20%+，全套件/difftest 绿，默认 asm 不变 |
| **P-B** | 容器内联 + 类型化容器 + 边界版本化 | R2 | nbody/spectral Ir 再 −20%+；输出逐字节 |
| **P-C** | 类型化数组上的 SIMD | R3 | nbody/spectral 墙钟 ≤ Go；bench-12x4 全绿 |
| **P-D** | PassManager + LoopInfo/SCEV/LVI/CaptureTracking；inliner cost model（R5/R6） | R5/R6 | 加 pass 不改 3 处以上；pass 级单测（lit） |
| **P-E** | 直接对象发射/MC（可选）+ Options 收敛 | R8 | 编译期再省；env 双轨一个版本内完成 |
| **P-F** | lit/FileCheck 基础设施 + stats 可视化 | — | 优化器改动可单测、可归因 |

## 6. 风险与反模式

1. **MIR 大爆炸**：不许一次性重写。做法：MIR 与现有 asm 路径并行（默认关），按 IR op 分批迁移，每批 asm hash/difftest 验收。
2. **过度抽象**：不引入 SSA（已有论证）；不把 LLVM 的图着色/SelectionDAG 整套搬来——只要机制，不要规模。
3. **配置双轨**：Options 与 env 并存必须限定一个版本周期，否则闸门会分叉。
4. **性能 vs 正确性**：任何 RA/调度/inline 改动都以 difftest + bench-12x4 输出逐字节为门槛；算术语义（NaN/溢出/顺序）单独列不可变式。
5. **测试债**：pass 级单测缺失时，先补 lit 再动优化器（P-D 前完成 P-F 的骨架）。

## 7. 留给讨论的三个决定

1. **是否上 MIR**？我的判断：**是**，但要按 P-A 的并行/默认关方式；它是 R1/R2/R3 的共同前提。
2. **是否去 `as`（MC 直接出对象）**？优先级低于 MIR；但它是编译期与「ABI 可替换」的长期解，建议 P-E 再定。
3. **PassManager 改到什么程度**？建议先做「pass 声明依赖 + 失效」的最小版，不追求 LLVM 的全部抽象。
