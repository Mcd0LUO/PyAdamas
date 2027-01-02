# 19 · 编译器架构的现代模式综述

> 只读探索；未跑基准。数字均来自 `docs/opt-explore/BRIEF.md`，代码按当前磁盘快照引用。

## 0. 汇总卡片

- **根因**：高层 Python 语义、容器/调用效应、循环与数组事实分散在 opcode、槽位、MemorySSA-lite、调用摘要和 `o2_*` 专用规则中；后端保留高层语义并直接模式匹配，数值内核越复杂越难组合。
- **最大参照（非承诺）**：A5 9133.0ms→C++ 138.4ms（约 66 倍）；A7 6185.3ms→385.5ms（约 16 倍）。前提是减少 runtime call、装箱/守卫、边界与索引开销，并改善布局、向量化和寄存器分配。难度 **L**。
- **Top4 模式**：①结构化访问/效应事实与渐进降低（MLIR）；②有界等式饱和/声明式选择（egg、egglog、aegraph、ISLE）；③轻量机器 SSA 与代码选择（MIR/QBE/libFirm）；④AOT profile 特化（PGO、版本化守卫、离线内联）。
- **优先级**：P0 统一 shape/stride/element/effect 事实并做窄域规则原型，扩展 PGO；P1 结构化循环/容器 lowering、机器级 IR 与指令选择；P2 所有权/region 优化、有限 AOT 多版本特化。**不做 JIT**。

## 1. 结论摘要

1. PyAdamas 是带函数/槽位/定义类型的高层块级 IR，不是全程 SSA：类型在参数、`slot_tys` 和定义指令上（`src/ir/model.py:85-129`）；PHI 仅由 `scalar_ssa` 临时生成且不离开该模块，并有闭包、EH、生成器、写回和规模限制（`src/ir/scalar.py:1-3,36-55`）。
2. 内存分析有 effect、memory token、alias location，但偏保守：槽位/全局可较可靠判异，动态容器、未知指针、堆字段和元素通常 `MayAlias`；未知调用、异常、分配、逃逸常成为屏障（`src/ir/memoryssa.py:1-14,76-127,146-204`）。
3. 优化由固定 pass 顺序、显式分析依赖和后端专用变换共同组成；O2 有 32 pass，`o2_idx/o2_vec/o2_append/o2_fpwin/o2_ra*` 等承担大量热路径（`src/opt/registry.py:20-29,43-76,108-160`；`docs/design/roadmap.md:48-52`）。
4. 后端从高层 `IRInst` 直接构造 `MachineInst`，保留原 opcode、类型、槽位、分支和来源；已有寄存器区间、帧、ABI 和调度信息，但缺少独立、稳定的目标级指令选择/机器优化分层（`src/backend/machine.py:48-78,113-162`；`src/backend/function_body.py:46-65`）。
5. 首要赌注不应是整体换 IR 或引入 MLIR，而应是一个数值/数组内核上的**结构化访问与效应事实 + 可验证窄域重写**。架构收益需实测，不能把 C++ 时间当作必然目标。

## 2. 现状与证据

管线为 AST→类型事实→lower→IR/opt→后端→汇编，且职责边界不是导入隔离，`lower`、`opt`、`backend` 间仍有反向调用；规模约为 lower 4.8 万行、backend 1.8 万行、opt 1.2 万行（`docs/design/architecture.md:13-31,63-77`；`docs/design/compiler-structure.md:9-16`）。

IR 覆盖容器、字段、索引、运行时调用、异常、生成器、异步和 GC 等 Python 语义，而非纯机器运算（`src/ir/model.py:22-48`）。`IRInst` 只有定义处带 `typ`，并保留 `dst/operands/uses/line/origin/guarded_index` 等分析与内联信息（`src/ir/model.py:91-106`）。

内存位置虽有 `heap.field`、root 和 offset（`memoryssa.py:76-101`），但别名函数对非 slot/global 位置直接返回 `MAY`，字段偏移与数组元素尚未形成完整字段/索引敏感 points-to（`memoryssa.py:114-127`）。已知 `call.rt` 可按运行时条目得到读写、异常、分配效应；直接调用默认读写/异常，未知外部、虚调用、导入等得到全效应（`memoryssa.py:186-204`）。

PGO 当前只记录块计数并影响分支布局；训练探针、profile 校验、CFG 绑定和失效规则明确，最终二进制无探针，且限入口、x86-64 SysV、O2/O3、不与 LTO 组合（`docs/design/pgo.md:8-30,31-48`）。Roadmap 称 PGO 尚无稳定广泛收益，LTO 仅在严格证明的整数叶调用上有效（`docs/design/roadmap.md:42-45`）。

基准呈结构性分化：A1 269.9ms 对 C++ 263.6ms，但 A2 797.1/102.2、A5 9133.0/138.4、A7 6185.3/385.5；H2 1930.1/107.1。本次无 perf、调用计数或热点采样，不能把差距精确归因到单个 pass 或 runtime 函数。

## 3. 根因（推断，未做采样）

1. 容器、索引、方法、异常、生成器和 RC 过早降为通用 runtime call，后续只能靠形状、调用摘要和模式重新推断。
2. 动态别名、字段/元素不敏感和未知调用抑制 CSE、DSE、LICM、load forwarding、边界消除与容器内联。
3. pass 顺序、分析失效、IR 文本往返、守卫组、RC/EH/生成器约束和后端专用规则耦合，新增变换的验证成本高。
4. 高层 opcode 同时承担语义、ABI、检查和调度；地址模式、向量、寄存器、栈帧与块布局相互牵制。
5. 纯 AOT 缺少真实输入反馈；现有 PGO 尚未覆盖内联、调用目标、形状/类型守卫、循环计数和冷路径。
6. 标准库与运行时表示可能独立造成差距。本次未审计 typed array、CSV/JSON、排序等覆盖，不能把问题一律归为编译器 IR。

## 4. 可借鉴模式

| 模式/系统 | 机制、适配成本与判断 |
|---|---|
| **Sea-of-Nodes/C2；V8 Turboshaft** `[1][2][3]` | C2 用显式数据/控制边和延迟调度；V8 因动态语言的 effect/control 链、调试和编译成本回到 CFG。PyAdamas 已有块、槽位和异常/生成器控制流，**不建议整体改无块图**；可吸收显式依赖、效应和版本化分析。成本 L，收益不确定。 |
| **egg/egglog；aegraph/ISLE** `[4][5][6][7]` | e-graph 保留多等价项并按成本提取；egglog 结合 Datalog 条件分析；ISLE 用声明式规则做选择。适合先覆盖算术、地址、已知无异常索引/load/store 和形状条件，不适合立刻建模全部 Python 副作用。需规范化、饱和上限、效应谓词、成本模型和反例测试；成本 M–L。ISLE 风格可后续替代部分重复 `o2_*` 模式。 |
| **MLIR 渐进降低** `[8][9][10]` | 多层方言、区域、类型转换和转换目标允许高层操作与低层操作共存。PyAdamas 不必引入 MLIR 框架，但应建立内部层级和 lowering barrier：Python 容器/方法→数组/循环/形状→索引/向量/地址→机器指令。成本 L；先做 A2/A5/A7 或 B/H 窄域，避免一次性迁移。 |
| **MIR/QBE/libFirm** `[11][12][13]` | MIR 是 Medium IR，O2 内部做 CFG/SSA/GVN/DSE/LICM/RA 等；QBE 是轻量 SSA IL；libFirm 是图式 SSA，以 memory value 表达内存依赖。可用于机器级 PHI、副本、地址、调度和寄存器演进。现有 `MachineFunction` 已具雏形，但 ABI、RC、EH、生成器和 Win64 帧定制深，整体替换风险高；成本 L，主要改善后端代码生成，未必解决 runtime-call 主导热点。题面“RV8 MIR”未找到专门权威论文，可核实证据是 MIR 官方仓库及 rv8 讨论；不把传闻当结论。 |
| **region/effect、所有权：Koka/Perceus、Rust** `[14][15][16][17]` | Koka 用效应类型处理异常/异步，Perceus 在显式控制流上插入精确 RC 并做复用；Rust 在 MIR 上做借用检查，同时 MIR 也优化，最终大量工作交给 LLVM。PyAdamas 的动态别名、GC/RC、异常和协程不能直接套用借用拒绝规则；优先消费 effect、位置、逃逸和生命周期事实。成本 M–L，RC/对象复用收益需实测，不应阻塞数值内核。 |
| **多级 IR：HIR/THIR/MIR/LLVM** `[18][19][20]` | Rust 先类型检查和去糖，再得到完全显式类型的 CFG/MIR，最后转 LLVM；类型、形状和布局信息不应在早期降低中丢失。PyAdamas 可先统一 `slot_tys`、`typ`、`shape`、帧/内联/闭包事实和 IR 版本，再定义稳定层级。成本 M–L；价值在 pass 解耦、可测试性和 AOT 特化，而非新增一个 IR 名字。 |
| **PGO/离线特化** `[21][22][23]` | 代表性 profile 可指导内联、布局、循环、分支、调用目标和守卫特化。Go 官方称 1.22 代表性 PGO 收益约 2–14%，但不能外推 PyAdamas；现有 PGO 仅布局。下一步可扩展调用/形状/类型反馈、多工作负载合并、版本化函数和冷路径，保留通用慢路径。成本 M，收益需按 ≥2 倍阈值验证。 |
| **JIT/tracing/tiering** `[24][25][26]` | LuaJIT/PyPy/TraceMonkey 用热路径追踪、守卫、类型特化、OSR 和去优化获取运行时反馈；特定论文有显著加速，但不代表通用比例。Roadmap 明确纯 AOT、无 JIT/重编译/解释器回退（`docs/design/roadmap.md:8-14`）。AOT 可模拟离线 profile、静态形状/类型版本、守卫快速路径、AOT 内联缓存和 LTO，但不能获得未知类型发现、无限形态、OSR、去优化和持续重编译。**不建议破坏 AOT 决策。** |

## 5. 演进路线

**阶段 0：事实层与回放基线。** 扩展 `ir/model.py`、`analysis.py`、`memoryssa.py`、`calls.py`、`flow.py`、`ownership.py`、`opt/registry.py`；统一记录维度、步长、元素宽度、容器根、偏移、边界、读写/别名、调用效应、异常/RC/生成器屏障、循环计数和 profile 权重。验证用现有测试、IR 往返、汇编、固定输入输出和多次计时；本任务未执行。直接收益是分析精度和可维护性，不承诺运行时提速。

**阶段 1：第一个架构赌注——热循环访问描述符 + 有界规则。** 只选 A2/A5/A7 中一个内核，基于 shape/stride/dtype/index/effect 事实做地址简化、边界消除、load/store 转发、循环不变量、掩码/向量或专用 runtime 调用替换。规则可先落在 `bce/licm/fwd/gvn/cse` 或 `o2_idx/o2_vec/o2_append/o2_fpwin`；条件不成立必须回退。成本 M–L。若能减少运行时调用、检查和索引计算，估算可能在有利内核上产生显著倍数，但只有实测达到 2 倍才作强结论；C++ 时间仅为上限参照。

**阶段 2：结构化 lower 与机器层/PGO。** 在 `lower/` 保留数组、容器、迭代器和循环的高层语义，完成融合、布局、向量化、边界和增长策略后再降指针/长度/偏移；演进 `machine.py`、`function_body.py`、`emit*.py`、`o2_ra*`、`machine_schedule.py` 的 SSA/PHI、副本、地址模式、调度和寄存器分配。PGO 扩展到内联、调用目标、分支、循环和形状特化，并继续强制版本、CFG 绑定、多负载合并和安全忽略。成本 L；对 runtime/标准库主导的 B/H 用例，必须同步改 runtime 与 self-host 实现。

## 6. 验证与度量

- 语义：`tests/run`、容器边界、异常、生成器/异步、RC 销毁顺序、递归、闭包、LTO；数值用例固定浮点顺序、溢出和容差。
- IR：开启 `PYADAMAS_VERIFY_IR`，必要时 `=2` 做文本往返；保存 pass 前后 IR、最终汇编和机器码差异，每个新变换可独立关闭。
- 性能：固定机器、输入、warmup、重复次数和 min 口径；小实验仅限现有编译器和几十行脚本、单次约 2 秒。差异不足 2 倍不宣称显著，1.5 倍内记为噪声/未定论。
- 编译成本：记录编译时长、RSS、IR 行数、分析命中/失效、汇编体积、溢出和代码尺寸。
- PGO：覆盖不同输入和 profile 合并；验证源码/CFG/opt/target 不匹配时拒绝或忽略，最终二进制无探针，PGO 与 LTO 互斥。
- 范围：先单内核或单管道，不外推全部 39 项；若热点在字典、字符串、JSON、网络或并发 runtime，转入对应专项。

## 7. 优先级

- **P0**：①版本化访问/效应/循环事实；②一个数值内核的有界规则或等式饱和原型；③扩展安全可回退的 PGO 决策。
- **P1**：①容器/数组/循环结构化 lowering；②机器 SSA、指令选择、寄存器和调度边界；③热门 runtime/self-host 算法与布局专项。
- **P2**：①RC/逃逸/复用与 region/effect 分析；②有限 AOT 类型/形状版本和守卫特化；③仅当 AOT 路线改变且离线特化被证伪后，再评估 JIT/tiering/OSR。

**最小可验证第一步**：选一个真实热循环，把 shape、stride、dtype、index、alias、call effect、异常/RC 屏障和循环计数变成可序列化事实，并接一条有界地址/索引规则；用输出、IR、汇编和重复计时决定是否继续。

## 8. 来源

1. HotSpot Sea-of-Nodes：<https://openjdk.org/groups/hotspot/docs/HotSpotGlossary.html>
2. V8 离开 Sea of Nodes：<https://github.com/v8/v8.dev/blob/main/src/blog/leaving-the-sea-of-nodes.md>
3. Turboshaft：<https://github.com/v8/v8/tree/main/src/compiler/turboshaft>
4. egg：<https://github.com/egraphs-good/egg>；论文 <https://arxiv.org/abs/2004.03082>
5. egglog：<https://arxiv.org/abs/2304.04332>；<https://github.com/egraphs-good/egglog>
6. Cranelift aegraph：<https://github.com/bytecodealliance/rfcs/blob/main/accepted/cranelift-egraph.md>
7. ISLE：<https://github.com/bytecodealliance/wasmtime/blob/main/cranelift/isle/docs/language-reference.md>
8. MLIR 术语：<https://mlir.llvm.org/getting_started/Glossary/>
9. MLIR 渐进降低：<https://mlir.llvm.org/docs/Tutorials/Toy/Ch-5/>
10. MLIR 到 LLVM：<https://github.com/llvm/llvm-project/blob/main/mlir/docs/TargetLLVMIR.md>
11. MIR：<https://github.com/vnmakarov/mir/blob/master/README.md>；管线 <https://github.com/vnmakarov/mir/blob/master/mir-gen.c>
12. QBE IL：<https://c9x.me/compile/doc/il.html>
13. libFirm：<https://pp.ipd.kit.edu/firm/Introduction.html>；<https://publikationen.bibliothek.kit.edu/1000025470/1978002>
14. Perceus：<https://dl.acm.org/doi/pdf/10.1145/3453483.3454032>
15. Koka：<https://koka-lang.github.io/koka/doc/book.html>
16. Rust 总览：<https://rustc-dev-guide.rust-lang.org/overview.html>
17. Rust MIR/借用：<https://rustc-dev-guide.rust-lang.org/mir/>、<https://rustc-dev-guide.rust-lang.org/borrow-check.html>
18. Rust HIR：<https://rustc-dev-guide.rust-lang.org/hir.html>
19. Rust MIR pass：<https://rustc-dev-guide.rust-lang.org/mir/passes.html>
20. Rust MIR 优化：<https://rustc-dev-guide.rust-lang.org/mir/optimizations.html>
21. Go PGO：<https://go.dev/doc/pgo>
22. GraalVM PGO：<https://docs.oracle.com/en/graalvm/jdk/22/docs/reference-manual/native-image/optimizations-and-performance/PGO/>
23. LLVM PGO：<https://llvm.org/docs/Profiling.html>
24. TraceMonkey：<https://dl.acm.org/doi/abs/10.1145/1543135.1542528>
25. PyPy 循环优化：<https://dl.acm.org/doi/abs/10.1145/2384577.2384586>
26. LuaJIT：<https://luajit.org/>
