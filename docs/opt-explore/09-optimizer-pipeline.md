# 09 · 优化器管线：顺序、开关、分析缓存与缺失项

## 0. 汇总卡片

- **根因**：固定历史槽位缺少跨 pass 反馈；SCCP/GVN/DSE 与 O2 escape 因收益证据不足默认关闭，而分析失效和内联/循环/内存事实的组合仍主要靠人工二轮、函数内迭代。
- **最大收益估计（估算）**：B1 为 **591.5ms**；SCCP/GVN/DSE/escape 两样本零命中，关 scalar SSA 的 9 轮差异约 0.4%，近期估算 **580–595ms（±2%）**。C++ 155.9ms 为字符串、容器、RC、后端和运行时的全栈差距，不能记为 pass 收益。度量 **S–M**，扩 pass/迭代/跨模块 **M–L**。
- **现代模式（≤4）**：LLVM New PM 分析缓存与精确失效；文本 pipeline/DAG 与级别预设；worklist/不动点和 e-graph；AOT PGO、调用效应/区域摘要驱动的内联、布局与 LTO。
- **优先级**：P0 做 pass 耗时/命中/分析重建统计和依赖失效校验；P1 做有界函数级 fixpoint、受控二次内联、O3 实验包与消融；P2 做 pipeline DAG、跨模块效果摘要和 profile/ML 决策。

## 1. 结论

1. 实际 O2 为 **32 项**：首尾各一次 `fold`、29 个非空历史槽和终端 `scalar_ssa`；O3 仅在首次 `inline` 后插入 `escape`，共 **33 项**（`src/opt/pipe.py:49,73,96`；`bootstrap/test_codegen.py:637,646`）。`src/opt/registry.py:20` 的 28 项 `IR_PASS_ORDER` 是旧遍历表。
2. SCCP、受限 GVN、跨块 DSE 不进 O2/O3/pipe/pipe3/all；escape 只在 O3 首次 inline 后运行。`tailr1`、`inline_tuple_load` 为空，`dedup_block_loads`、`cse#2` 是 `loop_opt&4` 缺口。`exc_direct` 有实现且被调度，但只改写特定 EH 布局，历史 `default-off` 标签不是运行时开关。
3. 分析按函数、调用图、效应、所有权等缓存；`pass_needs()` 主要供 trace，实际失效只分“保留 CFG”和“全清”，CFG 保留时仍清所有权、调用效应、shape 和内存定义（`src/opt/registry.py:43,79,149`；`src/ir/analysis.py:251,268,285`）。
4. fold、forward、SCCP、LICM、unroll、vbounds、调用效应传播等已有内部循环/worklist，但 `opt_pipe_run()` 对整条管线只跑一遍；没有 fold↔SCCP↔GVN↔DSE↔LICM↔inline 的外层不动点（`src/opt/pipe.py:155`）。
5. 默认跨函数优化限于单模块内联；LTO 是显式、严格封闭世界的整数叶函数替换且不与 PGO 组合，PGO 目前只影响块布局（`src/driver/lto.py:1`；`docs/design/pgo.md:1`）。

## 2. 现状与证据

### 2.1 入口和观测手段

O2/O3 分别映射 `pipe`/`pipe3`，O0 不挂 IR pass（`src/driver/base.py:604`）。优化在 lowering 后执行，LTO hook 位于优化后、后端发射前（`src/driver/irfast.py:966,984`；`src/driver/compiler.py:1106,1123`）。

`PYADAMAS_PASS_TRACE=1` 输出每 pass 微秒；`PYADAMAS_PASS_LIMIT=N` 截断；`PYADAMAS_VERIFY_IR=1/2` 逐 pass 校验，`2` 还做 IR 文本往返。没有 `--opt-stats`；最接近的是 `--opt-report`、`PYADAMAS_TRACE_ANALYSES=1` 和 `tools/p22_bench.py`（`docs/development/testing.md:113,122,144`；`src/driver/diagnostics.py:104`）。

### 2.2 O2/O3 顺序

多数 pass 是模块入口、逐函数处理；“作用”为主要对象。`scalar_replace`/`scalar_ssa` 会被调度，但非 x86_64 因 `scalar_enabled=0` 直接 no-op（`src/driver/irfast.py:971`；`src/ir/scalar.py:452`；`src/ir/replace.py:107`）。

| O2/O3 | pass | 作用与边界 |
|---:|---|---|
| 1/1 | `fold` | 常量、分支和纯 DCE；EH/生成器等保守退出 |
| 2/2 | `inline` | 模块内直接/可解析间接调用；受闭包、递归和帧事实限制 |
| —/**3** | **`escape`** | 临时 list/tuple/局部对象标量替换；O3 专属，需唯一所有权和无逃逸/异常/生成器等证明 |
| 3/4 | `self_unroll` | 有界纯标量自递归展开 |
| 4/5 | `exc_direct` | 特定 EH landing 布局直跳；不匹配则零变更 |
| 5/6 | `licm` | 循环不变量外提，最多 64 轮；排除异常、堆槽、寻址槽和潜在抛异常操作 |
| 6/7 | `forward_slot_loads` | 槽前向、拷贝传播、分支线程、死存储/全局 load 前向 |
| 7/8 | `unroll_const_loops` | 小常数 trip count 循环展开，有大小和 IV 限制 |
| 8/9 | `forward_global_loads` | 安全 RC helper 区间内的全局 load 前向 |
| 9/10 | `dict_bump` | 字典 `get`+自增融合为 bump 调用 |
| 10/11 | `dict_tryget` | `contains+get`、try-get diamond 融合 |
| 11/12 | `ifconv` | 简单累加 diamond 的 if 转换 |
| 12/13 | `gpromote` | 循环内标量全局提升；入口跨调用有特殊规则 |
| 13/14 | `dict_tryget`② | 对前次变换后的新模式再匹配 |
| 14/15 | `ifconv`② | 第二轮 if 转换 |
| 15/16 | `vbounds` | 有界循环索引版本化；最多 8 轮并重建 CFG/flow |
| 16/17 | `rotate_old` | 经典单块循环旋转 |
| 17/18 | `forward_slot_loads`② | 旋转/版本化后再简化槽和分支 |
| 18/19 | `cse` | 支配域可用表达式 CSE；store、调用、浮点等有保守规则 |
| 19/20 | `thread_jump_blocks` | 跳转块线程化；不删块，EH/生成器跳过 |
| 20/21 | `ilv` | 形状不变容器的仿射索引版本化，要求 LICM 先行 |
| 21/22 | `bce` | 形状不变循环边界检查消除 |
| 22/23 | `rotate_relaxed` | 一般循环旋转，位于 BCE/ILV 后 |
| 23/24 | `scalar_replace` | 局部 tuple 构造/投影替换；x86_64 才生效 |
| 24/25 | `rc_redundant_pairs` | 冗余 retain/release 和直线 tuple 读取优化 |
| 25/26 | `parity_fuse` | 奇偶分支和计数器更新融合 |
| 26/27 | `rc_unknown_specialize` | 静态类型证明下特化未知 RC 调用 |
| 27/28 | `rc_immortal_elide` | 消除已证明 immortal 值的 RC 调用 |
| 28/29 | `list_data_ptr` | 缓存循环内 list 数据指针；仅形状不变直接调用可保留 |
| 29/30 | `and_chain` | 短路 `and` 链转单分支，有深度/轮数上限 |
| 30/31 | `arg_hoist` | 纯且不抛的调用参数计算外提，最多 2000 轮 |
| 31/32 | `fold`尾 | 消费后续新常量、分支和死指令 |
| 32/33 | `scalar_ssa` | 标量槽转临时 SSA/phi；显式链必须最后，默认开，可用 `PYADAMAS_SCALAR_SSA=0` 关 |

35 个历史槽中，`rewrite_direct_calls`、第二个 `inline` 是 `~` 覆盖项；4 个空实现。29 个非空槽加首尾 fold 和终端 SSA 为 32（`src/opt/pipe.py:11,49,68,73`）。

### 2.3 默认关/历史缺口

| 项 | 原因与风险 |
|---|---|
| `sccp` | 仅标量常量域；EH/setjmp/生成器退出，不删不可达块或副作用调用（`src/opt/sccp.py:1,719`）。常量/宽度/phi 错误会扩散；默认前需多负载消融（`docs/design/roadmap.md:105,141`）。 |
| `gvn` | 仅支配域纯表达式、MemorySSA 标量槽 DEF 和严格字段场景；调用、循环、逃逸、EH、堆字段均保守（`src/opt/gvn.py:1,411`；`docs/development/testing.md:164`）。风险为别名错误、活跃区间变长和分析成本。 |
| `dse` | 依赖 MemorySSA、调用效应、所有权和 CFG 覆盖；可观察帧、异常、生成器、循环、逃逸和未知副作用放弃（`src/opt/dse.py:192,311`；`docs/development/testing.md:166`）。错误覆盖会删可观察 store 或破坏 RC/析构顺序。 |
| `escape` | O2 零命中；对象替换要求唯一分配/定义/清理、精确字段且无捕获、动态索引、异常和生成器（`src/opt/escape.py:1,609`；`src/opt/escape_local.py:1`）。O3 仅插一次，非完整逃逸分析（`docs/development/testing.md:167`；`docs/design/roadmap.md:42`）。 |
| `tailr1`、`inline_tuple_load` | 空实现且历史 gate 为 `default-off`；strict 只忽略缺失诊断，不会生成功能（`src/opt/pipe.py:15,43,68`）。尾递归还涉及帧、EH、生成器和 RC；tuple load 涉及别名、内联和引用计数。 |
| `dedup_block_loads`、`cse#2` | 空实现，gate 为 `loop_opt&4`；当前 Python 驱动未发现独立 `--loop-opt`，更像历史能力位（`src/opt/pipe.py:32,69`）。没有内存/循环效应证明时不能直接开启。 |
| `exc_direct` | 有实现、随 O2/O3 调度，但必须匹配 direct landing、栈配对和 handler 布局；否则零变更（`src/opt/exc.py:1,296`）。绕过形状检查可能跳过 cleanup 或错配异常处理。 |
| `scalar_ssa` | 默认位于终端；非 x86_64 no-op，x86_64 后端依赖 phi/mov 恢复归纳变量和非负事实。关闭会改变后端识别，不能当作普通性能开关（`src/ir/scalar.py:452`；`docs/design/generalization-dependencies.md:59`）。 |

### 2.4 跨模块、PGO 与实测

默认跨函数优化限于单模块 inline。LTO 显式开启，仅限 SysV、O2/O3、单一直接 import、无环整数单块叶函数、唯一绑定和严格支配证明，且不与 PGO 同开（`src/driver/lto.py:1,210,580`；`docs/design/lto.md:1,26`）。PGO 仅影响块布局（`docs/design/pgo.md:1,23`）。

两负载有 14 个槽零变更，SCCP/GVN/DSE/O3 escape 也为零；单次非基准 trace 的优化/后端约 **20.8/15.1ms**（`docs/design/generalization-dependencies.md:203`）。关 scalar SSA 的 9 轮中位数为 614.7 vs 617.3ms（约 0.4%，同文 `:73`）。B1 为 **591.5ms**、C++ 155.9ms（`docs/opt-explore/BRIEF.md:32`），但差距含容器、字符串、RC、运行时和代码生成。

## 3. 根因

1. **使能与消费缺少反馈**：后续循环、内存和 RC 变换产生的新常量、调用、别名或死存储，不会再触发 inline、SCCP/GVN/DSE 或 LICM；重复 dict/if/forward 槽是人工补偿。
2. **失效粒度粗**：`pass_needs()` 仅用于日志；CFG 保留也会清所有权、调用效应、shape 和内存事实，CFG 变化则清全部函数分析，易漏失效或过度重建。
3. **跨函数/profile 受限**：通用 IPO、调用点效应、内联成本、PGO 调用频率和模块摘要不完整；异常、生成器、异步、反射、动态容器和缓存进一步提高保守性。
4. **收益证据不足**：只有两个负载和单次 trace，缺逐函数命中、分析成本、RSS、代码大小和多轮分布。默认门槛是两个不同来源负载、关键项退化不超过 3% 且噪声外复测（`docs/design/roadmap.md:141`）。

## 4. 可借鉴模式

1. **分析管理器与精确失效**（LLVM New PM）：分析惰性请求、按 IR 单元缓存，pass 返回保留集合；分析依赖还要传递失效。来源：<https://releases.llvm.org/15.0.0/docs/NewPassManager.html>；<https://blog.llvm.org/posts/2021-03-26-the-new-pass-manager/>。落点：把 `src/opt/registry.py:43` 的字符串依赖升级为结构化依赖和 `PassResult`，由 `PassManager` 决定内存、调用效应、所有权、CFG 和 loop 失效。
2. **文本管线与级别预设**（LLVM PassBuilder）：支持 `module(function(...))`、嵌套作用单元、参数和默认 pipeline builder。来源：<https://llvm.org/docs/doxygen/classllvm_1_1PassBuilder.html>；<https://releases.llvm.org/16.0.0/docs/NewPassManager.html>。落点：保留 `PIPE_SLOTS` 兼容顺序，新增带依赖/参数/目标限制的 DAG；支持显式 `pipe3+memory`、`pipe3+inline` 实验包，而不是把所有实验塞成 env。
3. **worklist/不动点与 e-graph**（egg、Cranelift aegraph）：egg 用读写两阶段和延迟 rebuild 降低规则顺序敏感性；Cranelift 明确把 phase ordering、正确性和规则维护作为 e-graph 动机。来源：<https://arxiv.org/pdf/2004.03082v3>；<https://github.com/bytecodealliance/rfcs/blob/main/accepted/cranelift-egraph.md>。落点：先做函数级 dirty worklist 和有界轮次；纯标量算术/布尔片段再考虑等式重写。终端 SSA 前完成迭代，避免破坏 phi 约定。
4. **AOT profile、区域/效果摘要和 ML 决策**（LLVM PGO/MLGO、Rust region inference）：离线 profile 可指导布局、内联和调用优化；MLGO 是 AOT 模型而非运行时训练。来源：<https://llvm.org/docs/MLGO.html>；<https://llvm.org/docs/Profiling.html>；<https://rustc-dev-guide.rust-lang.org/borrow_check/region_inference.html>。落点：扩展 `src/backend/pgo.py` 的 callsite 计数和内联评分；把 `src/ir/calls.py`、`memoryssa.py`、`ownership.py` 扩展为参数修改、返回别名、RC、异常、取消和逃逸区域摘要；LTO 仍需版本/依赖/源哈希失效。

## 5. 落地建议

- **P0-1 统一统计（S）**：在 `src/opt/pipe.py:134` 记录每 pass 微秒、指令前后、变更函数、分析构建/命中、失效原因和回退原因；经 `src/driver/diagnostics.py` 输出 JSON。`--opt-report` 保留文本格式。只观测，不改 IR。
- **P0-2 依赖和失效契约（S–M）**：在 `src/opt/registry.py` 定义 `AnalysisKind`、`PassResult(changed, cfg, memory, call_graph, ownership, rc)`，让 `PassManager.run()` 按声明失效；为内存、调用效应和所有权加陈旧性测试。每步跑 `PYADAMAS_VERIFY_IR=2` 与 RC/EH/生成器/异步负例。
- **P0-3 消融矩阵（M）**：用 `tools/p22_bench.py` 对真实 O2/O3 做单 pass、组合、前缀、IR 哈希、可执行哈希、运行输出、编译时间和 RSS 对比。不得因两个负载零命中删槽，也不得据此默认开启 SCCP/GVN/DSE/escape。
- **P1-1 有界迭代（M–L）**：新增 `src/opt/fixpoint.py` 或等价机制；仅处理无 EH/生成器/动态反射且 RC 完整的 dirty 函数，设轮数、体积和时间预算，置于 SSA 前且可关，收益由 15 轮基准证明。
- **P1-2 二次内联（L）**：在早期 fold/self-unroll 和分支线程后、循环优化前做受限第二轮 inline；PGO 提供调用频率，缺失时回退启发式。LTO 扩展前先解决摘要失效、循环依赖和可变全局。
- **P1-3 O3 实验包（M）**：增加 `pipe3-memory`、`pipe3-inline` 等组合；现 `pipe3,sccp,...` 走普通逗号链，需显式组合语法。各包独立可回退，不改 O2 默认。
- **P2 DAG 与效果摘要（M/L）**：历史槽迁移为含作用单元、前置分析、目标和参数的声明式 DAG；扩展调用效应、生命周期区域、RC 与 profile 摘要，MLGO 放在特征和训练管线稳定后。

## 6. 验证与度量

- 顺序：固化 32/33、重复槽、escape 位置、SSA 终端和 `PASS_LIMIT`，同步 golden。
- 正确性：覆盖 SCCP/GVN/DSE/escape/MemorySSA/调用效应/LTO 及对应 native 测试；重点为 RC 顺序、异常、生成器、异步取消、负索引、容器增长和跨模块失效。
- 性能：同机同核至少 15 轮交错，报告中位数、极值、启动/编译/链接时间、RSS 和代码大小；1.5 倍内记噪声，退化超 3% 或不稳定则回退。
- 测量隔离：trace 与 JSON 不并发；正式计时关闭 report/dump/verify 或单列开销。AOT 红线：无 JIT、运行时重编译或解释器回退；profile/摘要不匹配时拒绝使用。

## 7. 优先级

1. **P0 最小第一步**：pass/analysis 结构化统计与失效契约校验。它不改默认 IR，却能把 20.8ms 单样本变成可定位、可消融的数据。
2. **P1**：在证据支持后做函数级 fixpoint、受控二次内联和 O3 实验包；必须带预算、dirty 粒度、独立开关和自动回退。
3. **P2**：pipeline DAG、区域/调用效应摘要、跨模块 LTO 与 profile/ML 反馈；收益面大，但依赖模块缓存、异步异常、循环依赖和训练数据，不应先于度量与正确性合同。
