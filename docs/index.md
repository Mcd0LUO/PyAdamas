# PyAdamas 文档

这套文档回答四个问题：**这门语言是什么**、**编译器怎么实现的**、**为什么这么做**、**怎么改它**。

如果你是第一次打开这个仓库，先读根目录的 [README](../README.md)；README 只有门面，细节都在这里。

## 文档地图

**[R144 之后的长期路线图](long-term-roadmap.md)**：近期六轮、阶段依赖、验收标准及暂缓事项。

| 文档 | 回答什么问题 | 主要对应的源码 |
|---|---|---|
| [architecture.md](architecture.md) | 整体怎么切分？各阶段之间靠什么契约衔接？ | `src/main.cpp` `src/driver/build.cpp` |
| [language.md](language.md) | 支持哪些语法？类型规则是什么？语义和 Python 哪里不一样？ | `syntax/lexer.h` `syntax/parser.cpp` `typecheck*.cpp` |
| [ir.md](ir.md) | IR 长什么样？每条指令什么语义？AST 怎么降级成它？ | `ir/ir.h` `lower*.cpp` |
| [codegen.md](codegen.md) | 汇编怎么生成？栈帧和调用约定怎么定的？ | `codegen*.cpp` |
| [stack-alignment.md](stack-alignment.md) | 栈对齐违规查到了哪两处 ABI 根因？`-mstackrealign` 为什么能撤掉？ | `src/backend/block.cpp` `src/backend/codegen.cpp` |
| [arch/149-runtime-audit-brief.md](arch/149-runtime-audit-brief.md) | **运行时审计简报（R63）**：44 个 .c 模块地图、RC/GC/异常/vthread/IO 不变量、11 项已知债、审计检查清单与命令 | `runtime/**` |
| [runtime.md](runtime.md) | 编译产物运行时依赖什么？对象在内存里怎么摆？ | `runtime/rt_*.c` |
| [unknown-convergence.md](unknown-convergence.md) | unknown 到底贵在哪？为什么「局部变量推不出来」不是主要矛盾？真正的杠杆（泛型 + 分别编译）被什么卡住？ | src/typecheck/ stdlib/heapq.py |
| [unknown-semantics-audit.md](unknown-semantics-audit.md) | 「类型/种类未知」时运行时为什么容易退化成指针语义？今天修了哪 4 个 bug、还剩哪些缺口？ | `runtime/rt_dict.c` `runtime/rt_list.c` `runtime/rt_any.c` |
| [dynamic-values.md](dynamic-values.md) | R144 动态值矩阵：None/False/0/浮点/字符串/big 经局部、参数、返回、闭包、容器、键、字段、JSON 和模块全局槽的实测结果，以及已修/未修的边界 | `runtime/rt_any.c` `runtime/rt_dict.c` `runtime/rt_json.c` `tests/run/dynamic_integer_boxes.py` |
| [r145-representation.md](r145-representation.md) | R145 表示决策记录：为什么改用统一 16 字节标签联合而不是继续加盒或 NaN-boxing，标签如何决定所有权、容器槽和 ABI/缓存如何迁移 | `runtime/pa_dyn.h`（计划） |
| [semantics-audit-playbook.md](semantics-audit-playbook.md) | 语义审计怎么做：穷举对拍、先查文档、UB 期望、找全同类点位、标准流程 | `tests/` `docs/compatibility.md` |
| [compatibility.md](compatibility.md) | 和 CPython 的差异清单，以及正确性是怎么验证的 | `tests/` |
| [development.md](development.md) | 怎么构建、怎么测、怎么调试、加功能要动哪几处 | `CMakeLists.txt` `tests/` |
| [error-codes.md](error-codes.md) | 诊断码怎么分族、`--json-diagnostics` 的 stderr 契约、加新码要动哪几处？ | `src/driver/util.h` `tests/diag_json.sh` |
| [roadmap.md](roadmap.md) | 现在做到哪、下一步做什么、为什么是这个顺序 | — |
| [zero-cost-exceptions.md](zero-cost-exceptions.md) | 零开销异常怎么做？LSDA / personality 的实测格式与 Z1-Z5 路线 | `runtime/rt_personality.c` `tests/exc/` `tools/lsda_ref/` |
| [exc-semantics.md](exc-semantics.md) | 现行 try/except/finally/with 语义到底是什么？改成表驱动会丢什么？ | `runtime/rt_exc.c` `src/lower/exc.cpp` |
| [exc-frame-cleanup.md](exc-frame-cleanup.md) | 展开 / longjmp 时被跳过帧的局部引用怎么回收？ | `runtime/rt_exc.c` `runtime/rt_core.c` |
| [mem-rc-header.md](mem-rc-header.md) | RC 头 64 字节花在哪？为什么**不能**单做 48 字节？（评估，未实现） | `runtime/rt_internal.h` `src/backend/codegen.cpp` |
| [exc-path-performance.md](exc-path-performance.md) | 抛出路径为什么比 setjmp 慢 7×？B 与分配侧**均已证否**，A 的施工图 | `runtime/rt_personality.c` `runtime/rt_eh.c` |
| [regalloc.md](regalloc.md) | 寄存器分配为什么没带来性能收益？第三层 / 块级分裂为什么被判负？全局提升为何最终以「入口私有标量全局」落地？ | `src/backend/regalloc.cpp` |
| [fwd-temp-design.md](fwd-temp-design.md) | 热点整数循环的临时值栈往返到底贵在哪？为什么「单次使用 + 相邻」就够安全、不需要更多寄存器？ | `src/backend/fuse.cpp` `src/backend/block.cpp` |
| [experiment-switches.md](experiment-switches.md) | **实验开关结账表**：每个开关的默认值、结论（默认开/保持 opt-in/删代码）、证据与触发条件；A/B 工具 `tools/flagbench.sh` 的用法 | `src/main.cpp`、`runtime/rt_core.c` |
| [vectorization-coverage.md](vectorization-coverage.md) | 向量化覆盖率：当前 5/12 命中（含 masked）、7 个 0 触发基准各自的第一道拒绝门（IR 证据）与逐条判负 | `backend/vect*.cpp`、`backend/masked.cpp`、`src/opt/vect_planner_loop.cpp` |
| [regalloc-architecture.md](regalloc-architecture.md) | 精确 LiveInterval / SpillPlacement / SplitKit 三层怎么设计？池容量实验后为什么第三层正式放弃？ | `src/backend/regalloc.cpp` |
| [bounds-elimination-attempt.md](bounds-elimination-attempt.md) | 边界检查消除（ranged loop versioning）做到哪一步、克隆阶段为什么回退？上界收益是多少？ | `src/opt/loop.cpp` |
| [heap-slot-promotion.md](heap-slot-promotion.md) | 堆槽进寄存器的 GC 障碍假设为什么是错的？放行后为什么反而慢 5.5%？ | `src/lower/impl_slots.cpp` `runtime/rt_core.c` |
| [ivsr-negative-result.md](ivsr-negative-result.md) | 归纳变量强度削减（IVSR）为什么在 nbody 上运行时间退步 15.7%？ | `src/opt/loop.cpp` |
| [str-codepoints.md](str-codepoints.md) | 字符串码点语义 S1/S2 做了什么、S3 还剩什么？ | `runtime/rt_str.c` `src/lower/builtin/builtin.cpp` |
| [stdlib-gaps.md](stdlib-gaps.md) | 51 个常用 CPython 模块哪些可用、哪些卡在编译器能力上？ | `stdlib/*.py` `src/driver/build.cpp` |
| [self-hosting.md](self-hosting.md) | 自举铺路：三类语料实测缺口审计、Top 缺口排序、P0–P2 阶段计划与 fixed-point 验收口径 | `src/typecheck/` `stdlib/` `tools/` |
| [R75 自举独立验收](arch/177-r75-standalone.md) | 如何区分默认回退、无 C++ 独立运行和固定点？791 例行为对照、反例与剩余阻塞 | `tools/selfhost_standalone.py` `tools/selfhost_switch_verify.py` |
| [R76 自举模块链接](arch/178-r76-module-link.md) | 去掉 stage0 后能独立交付多少？模块闭包、类型标签、引用计数反例和后续缺口 | `selfhost/pc_mod.py` `tools/selfhost_standalone.py` |
| [R77 自举 C 绑定](arch/179-r77-cimport.md) | 哪些 C 声明、数值和缓冲区调用能脱离 stage0？ABI 限制、模块缓存与完整语料结果 | `selfhost/lower_cimport.py` `selfhost/asm_data.py` `tools/selfhost_cli_e2e.py` |
| [R78 类工厂与标准库](arch/180-r78-factories.md) | 继承工厂、归档、JSON、队列和异常回溯的独立运行结果与回退差异 | `selfhost/lower_methodargs.py` `selfhost/lower_json.py` `tools/selfhost_standalone.py` |
| [R79 虚拟线程与模式匹配](arch/181-r79-threads.md) | 无 stage0 双档 531/791；生成器帧、捕获提交、并发复验和多调度器偏差 | `selfhost/lower_vthread.py` `selfhost/lower_match.py` `tools/selfhost_standalone.py` |
| [R80 异步与动态类型](arch/182-r80-async.md) | 无 stage0 双档 575/791；异步生成器关闭、动态方法与实例字典、装箱所有权和回退边界 | `selfhost/lower_coro.py` `selfhost/lower_with.py` `tools/selfhost_standalone.py` |
| [R81 自举开发与异步迭代](arch/183-r81-async-iteration.md) | 用 R80 自举种子构建下一版；异步推导式、迭代器、惰性表达式与回退边界 | `selfhost/lower_comp.py` `selfhost/lower_coro.py` `selfhost/lower_with.py` |
| [R82 绑定方法与标准库](arch/184-r82-bound-methods.md) | 闭包接收者、日志方法展开、归档与十进制模块、弱引用计数与默认接管 | `selfhost/lower_op_method_a.py` `selfhost/lower_methodargs.py` `selfhost/asm.py` |
| [R83 默认多模块链接](arch/185-r83-checked-modules.md) | 逐模块等价检查、隔离缓存、默认接管与回退诊断 | `tools/pyadamas_selfhost.sh` `tools/selfhost_switch_verify.py` |
| [R84 完整入口与优化档](arch/186-r84-closure-entry.md) | 闭包入口逐字节核验、模块方法分派、带标签列表追加、增量自动摘要 | `tools/selfhost_delta.py` `tools/pyadamas_selfhost.sh` |
| [R85 自举构建与行为验收](arch/187-r85-behavior.md) | 默认单次构建、可选严格对拍、运行结果对照、独立覆盖 | `tools/pyadamas_selfhost.sh` `tools/selfhost_switch_verify.py` |
| [R90 分区自编与等待成本](arch/194-r90-compiler-units.md) | 冷启动、接口分区、缓存失效、串行对照和完整性验收。 |
| [R91 原生验收与双固定点](arch/195-r91-acceptance.md) | 开发短集、并发调度、逐代核验、实测与未达目标。 |
| [R92 编译与完整验收提速](arch/196-r92-performance.md) | 同输入汇编、冷构建与双链实测、剩余瓶颈。 |
| [R93 类型推断与双链验收提速](arch/197-r93-performance.md) | 推断短路、汇编文本复用、拼合与并发实测，含未改善项。 |
| [R94 新种子与独立交叉验证](arch/198-r94-seed.md) | R93 默认引导、R89 历史对照、构建耗时与整轮持平的原因。 |
| [R95 单体并行后端](arch/199-r95-parallel-codegen.md) | 函数级有序并行、自编串并行对照、回退与三代验收。 |
| [R96 函数与方法并行降级](arch/200-r96-parallel-lowering.md) | 同版本四组对照、双链实际进程证据与两条失败项复测。 |
| [R97 并行前端、汇编和用例隔离](arch/201-r97-parallel-front-assembly.md) | 同一模块解析与链接分工、计时与 HTTP 稳定性、首轮全绿及前端实测边界。 |
| [R98 原生验收分级与旧工具清理](arch/202-r98-native-gates.md) | 开发零额外自编、合并单次自编、发布双链，及下轮实测依据。 |
| [R99 短程序分阶段测量](arch/203-r99-short-profile.md) | 936 对冷暖编译、独立程序启动诊断、链接与 O2 优化的实测占比及跨缓存异常。 |
| [R100 冷暖一致性与批编译](arch/204-r100-batch-link.md) | 修复跨模块释放、可选紧凑链接、优化遍归因、常驻构建与共享调度。 |
| [R101 循环分析、LLD 和文件名整理](arch/205-r101-loop-link-layout.md) | 循环事实复用、快跳、可选 LLD，及合并首轮 60.86 秒。 |
| [R102 合并架构与重复工作](arch/206-r102-merge-architecture.md) | 默认目标并发、模块去重、增量支配、隔离常驻与短期链接计划。 |
| [R103 O2 结构化交接](arch/207-r103-o2-handoff.md) | 直传边界、分层耗时、回溯栈差异与定向修复。 |
| [R104 编译器边界与修改成本](arch/208-r104-compiler-contracts.md) | 比较契约、目标条件码、优化遍注册与调度、参考检查器去重。 |
| [R105 编译上下文](arch/209-r105-compilation-context.md) | 构建与文件生命周期、依赖重启、IR 及调试元数据交接。 |
| [R106 降级结果与工作区分离](arch/210-r106-lowering-facts.md) | 模块自有符号、类布局、函数帧事实及交错编译验证。 |
| [R107 模块级后端类型查询](arch/211-r107-target-types.md) | ABI 标记、共享类型与独立纯 IR 汇编入口。 |
| [R108 模块身份与发射状态](arch/212-r108-output-plan.md) | 入口与库模块双向嵌套、输出计划及内联增量的归属。 |
| [R109 优化器工作区](arch/213-r109-optimizer-workspaces.md) | 内联、CSE、条件链和模块统计隔离。 |
| [运行性能调研](arch/214-r109-execution-study.md) | 17 项原样执行对照，混合子类分派、数值循环与寄存器敏感性。 |
| [R110 运行优化](arch/215-r110-runtime-fast-paths.md) | 同族接收者、连续整数乘加、队列元组借用及 17 项原样对照。 |
| [R111 浮点循环](arch/216-r111-ordered-float-loops.md) | 浮点更新窗口、顺序归约、17 项原样计时与 21 组浮点对照。 |
| [R112 容器循环](arch/217-r112-container-loops.md) | 对象遍历、整数回溯、浮点只读投影；17 项原样实测与取舍。 |
| [R113 应用热点](arch/218-r113-application-hotspots.md) | 字符串、字典、队列与稳定排序的实现、A/B 和回退验证。 |
| [R113 多语言基准](arch/219-r113-cross-language.md) | 经典算法三语言与真实程序双语言；逐项最小值、中位数及噪声审计。 |
| [R114 通用优化与迁移验证](arch/220-r114-general-optimizations.md) | 前向注解、循环读取、整数值复用与独立程序复验。 |
| [R114 多语言复核](arch/221-r114-language-results.md) | 原样二叉树加入，12 项经典三语言与 6 项真实程序双语言。 |
| [R115 泛化审计](arch/222-r115-generalization-audit.md) | 审计 R110–R113，移除整块元组模板，分列原样、等价和盲测结果。 |
| [R116 共享归约分析](arch/223-r116-shared-folds.md) | 局部和全局对象聚合、保序浮点表达式、10 项盲测与字符串布局实测。 |
| [R117 紧凑字符串](arch/224-r117-compact-strings.md) | 32 B 动态载荷、15 B 内联、兼容性与内存验证。 |
| [R117 对比 Go](arch/225-r117-go-string-memory.md) | 60 万条动态/共享字符串的三方驻留内存。 |
| [R118 专用字符串页与后缀共享](arch/226-r118-string-slabs.md) | 48 B 有效元数据、切片保留成本、三方 RSS 和原程序对照。 |
| [R119 私有字符串列表对齐 Go](arch/227-r119-packed-string-vectors.md) | 非逃逸证明、连续存储、混合随机访问与共享成本。 |
| [R120 文本所有权与运行库架构](arch/228-r120-text-storage.md) | 列表与字典共用字符区、分词、只读传参、分配热点及三方实测。 |
| [R121 打印顺序与只读跨度](arch/229-r121-print-spans.md) | 打印保活、紧凑键、批量 RC、多参数摘要及回归审计。 |
| [R123 动态字典与跨线程回收](arch/230-r123-p0-correctness.md) | R122 审计两项 P0 的修复、独立语义真值与并发回执矩阵。 |
| [R124 寄存器分配与活跃区间](arch/231-r124-register-liveness.md) | CFG 区间共享、混合浮点安全区、动态栈操作与三方基准。 |
| [R125 有界浮点列表更新](arch/232-r125-float-windows.md) | 步幅寻址、直接投影、算术链与递归优化的实测取舍。 |
| [R126 递归帧与受保护的条件合并](arch/233-r126-guarded-recursion.md) | 入口范围证明、整数条件融合、递归基例、紧凑帧及三方实测。 |
| [R127 向量与保序计算](arch/234-r127-vector-paths.md) | 掩码迭代、AVX2 归约和整数更新、运行期回退及实测。 |
| [R128 四路迭代与整数循环](arch/235-r128-portable-batches.md) | 分派对照、整数流、双端交换以及缓存分块探索。 |
| [R129 真实应用与性能收尾](arch/236-r129-application-finish.md) | 字符串、词频、对象分派与队列的正式对照及回归结果。 |
| [原生编译器交接与开发成本](arch/193-native-handoff.md) | C++ 归档、固定种子离线构建、测试与性能复现。 |
| [R89 原生全覆盖](arch/192-r89-full-native.md) | 两档原生和独立包装器均为 791/791；在 732 项基础上新增 59 项，零退化，冷自举验证通过。 |
| [R89 原生覆盖与固定点](arch/191-r89-native.md) | R88 禁回退自编，两档独立 732/791（+39，−0）；生成器、闭包、结构体、动态库和方法装饰；冷固定点复验。 |
| [R88 禁回退原生开发](arch/190-r88-native.md) | R87 直接自编 R88，独立双档 693/791（+32，−0）；枚举、日期、迭代与 C 接口 | `selfhost/` |
| [R87 类作用域与原生绑定](arch/189-r87-refactor.md) | 函数内类布局、类方法与属性、回调、时间和系统记录；两档新增 23 项，独立接管 661/791 |
| [R86 三组独立覆盖](arch/188-r86-batch.md) | 模块桥接、函数字段、闭包捕获与数据类；106 项逐例验收 | `tools/selfhost_standalone.py` |
| [nightly-summary.md](nightly-summary.md) | 2026-11-22/23 夜间迭代 + 白天语义审计的总账：模块化、性能两张表、向量化覆盖、bug 清单、剩余工作 | — |
| [big-landing.md](big-landing.md) | 定宽大整数 `big` 怎么落地？静态/动态接入与剩余缺口 | `src/typecheck/` `runtime/rt_big.c` |
| [testing.md](testing.md) | 全闸门怎么跑：原生验收分级、并行度、性能基线与并发安全 | `tools/checkall.sh` `tests/` |
| [next-round-plan.md](next-round-plan.md) | 当前轮路线图（0.72x 起）：从哪继续、每项怎么验收、每轮闸门（0.471–0.518 轮次已归档） | — |
| [package-management-design.md](package-management-design.md) | 包管理要解决什么、先行者机制对照、候选设计与六阶段路线；**实现留在本仓库，不单开项目** | `src/driver/` `src/main.cpp` |
| [archive/README.md](archive/README.md) | 已轮转出去的旧文档索引 | — |

其中 [regalloc-architecture.md](regalloc-architecture.md) 的 §8、[bounds-elimination-attempt.md](bounds-elimination-attempt.md)、
[heap-slot-promotion.md](heap-slot-promotion.md)、[ivsr-negative-result.md](ivsr-negative-result.md) 是**有意保留的负面结论**
（方案未落地或已回退），不要当成待办去「补完」。

变更记录在根目录 [CHANGELOG.md](../CHANGELOG.md)（0.450 之前已归档：0.200–0.449 见
[archive/changelog-0.450-0.799.md](archive/changelog-0.450-0.799.md)，0.200–0.449 见 [archive/changelog-0.200-0.449.md](archive/changelog-0.200-0.449.md)，0.100–0.199 见
[archive/changelog-0.100-0.199.md](archive/changelog-0.100-0.199.md)，0.41–0.99 见
[archive/changelog-0.41-0.99.md](archive/changelog-0.41-0.99.md)，0.40 及更早见
[archive/changelog-0.40.md](archive/changelog-0.40.md)），参与开发的规矩见
[CONTRIBUTING.md](../CONTRIBUTING.md)。

### 其余设计与落地记录（按主题，避免主表过长）

- **R55 collatz 融合（2026-12-12）**：[arch/121-r55-collatz.md](arch/121-r55-collatz.md)（**`PYADAMAS_PARITY_FUSE` 默认开**：奇偶分派循环的「奇数臂 + 后续偶数步」融合 —— 奇数臂算出的值奇偶性可证为偶时，把偶数臂的 `//2` 与计数 `+1` 融进奇数臂（等价 g++ 对 Collatz 的算法级融合，判据为纯 IR 形状 + 局部奇偶格，无源码特判）；collatz cachegrind Ir **−22.0%**、条件分支 **−32.5%**、误预测不变，pin A/B 墙钟 **−5.2% / −1.6%** 两窗口，pa/C++ **1.06 → 0.99–1.01**（官方 pin 窗口 0.99），≤1.03 目标达成；`=0` 逐字节回退；12 基准 + 6 realistic **18 个产物 17 个二进制逐字节相同**（仅 collatz 变化）、tests/run 748 文件 asm 全同；suite 817/0、difftest 747/0、T5 13:00 除当时未登记的 pass 契约项外全绿、fixedpoint P1==P2）
- **夜间轮汇总（0.499–0.514）**：[nightly-2026-11-25.md](nightly-2026-11-25.md)（这一夜做了什么、判负清单、还剩什么）
- **多继承布局**：[mi-layout.md](mi-layout.md)（非主基类方法的字段偏移静默错值：实测、根因、两条修法与验收）
- **装饰器建模**：[decorator-modeling-design.md](decorator-modeling-design.md)（contextmanager/singledispatch/types.coroutine 的三种合成类型与分步验收）
- **类型窄化**：[type-narrowing.md](type-narrowing.md)（`T \| None` 窄化支持的模式、6 个已知假阳性与边界）
- **前端缺口与 unknown**：[frontend-gaps.md](frontend-gaps.md)（628 文件基线、失败簇、unknown 来源与修法总账）
- **数值与表示**：[numeric-types-design.md](numeric-types-design.md)（定宽整数 / 类型标签的设计）、
  [numeric-types-landing.md](numeric-types-landing.md)（P1 定宽整数落地）、
  [type-tags-landing.md](type-tags-landing.md)（P2 unknown 运行期标签）、
  [p3-tagged-union-design.md](p3-tagged-union-design.md)、[p3-1b-landing.md](p3-1b-landing.md)、
  [p2-container-tag-eval.md](p2-container-tag-eval.md)、[unknown-repr-design.md](unknown-repr-design.md)
- **后端与优化**：[borrow-loop-design.md](borrow-loop-design.md)（借用细化）、
  [ra-opt-design.md](ra-opt-design.md)（callee-saved 提升增强）、[intloop-design.md](intloop-design.md)、
  [inline-devirt-design.md](inline-devirt-design.md)、[simd-vectorization-design.md](simd-vectorization-design.md)
  （特化模板，0.480 已删）、[vect-planner-design.md](vect-planner-design.md)、
  [vectorization-generalization.md](vectorization-generalization.md)
- **并发与运行时**：[concurrent-cycle-gc-design.md](concurrent-cycle-gc-design.md)（B 路线设计）、
  [gc-concurrent-mark-design.md](gc-concurrent-mark-design.md)（阶段 1 落地）、
  [go-concurrent-gc-study.md](go-concurrent-gc-study.md)、[vthread-design.md](vthread-design.md)（虚拟线程原型）、[mn-concurrency-design.md](mn-concurrency-design.md)（真 M:N 路线）、[static-boundary-contract.md](static-boundary-contract.md)（静态边界契约 + 显式 Any 动态车道 + RC/GC 去 GIL 总设计）、[m3-dynamic-call-plan.md](m3-dynamic-call-plan.md)（M3 动态方法调用 lowering 设计）、[nan-boxing-design.md](nan-boxing-design.md)（M4 NaN-boxing 编码提案与量测）、[contract-migration.md](contract-migration.md)（契约迁移清单与进度）、[targets.md](targets.md)（目标平台矩阵：SysV / Win64）、[avx512-plan.md](avx512-plan.md)（AVX-512 8-lane 计划）、
  [memory-debug.md](memory-debug.md)（ASan/canary/guard 实战）、[ir-verify.md](ir-verify.md)
- **构建 / 速度 / 模块化**：[compile-speed.md](compile-speed.md)、[compile-speed-throughput.md](compile-speed-throughput.md)、
  [modularization.md](modularization.md)、[refactor-plan.md](refactor-plan.md)（剩余三个大文件的拆分方案与已验证的障碍）
- **互操作与生态**：[cpybridge-design.md](cpybridge-design.md)（CPython 桥，仅作逃生口）、
  [cffi-design.md](cffi-design.md)、[package-management-design.md](package-management-design.md)、
  [lang-gaps-landing.md](lang-gaps-landing.md)、[native-stdlib-cookbook.md](native-stdlib-cookbook.md)、[net-lib-design.md](net-lib-design.md)（C 网络库与 go 原语兼容）、
  [stdlib-batch1.md](stdlib-batch1.md)、[stdlib-batch2.md](stdlib-batch2.md)、[stdlib-batch3.md](stdlib-batch3.md)、
  [stdlib-batch4.md](stdlib-batch4.md)、[stdlib-batch6.md](stdlib-batch6.md)、[stdlib-batch7.md](stdlib-batch7.md)
  （批次 5 不存在）、[stdlib-round2.md](stdlib-round2.md)（标准库第二轮优化）
- **weakref 施工图**：[weakref-design.md](weakref-design.md)（旁表 + 释放 hook，不改 RC 头布局；threading 前置条件评估）
- **R54 深链析构爆栈修复（2026-12-12）**：[arch/118-r54-rcdestroy.md](arch/118-r54-rcdestroy.md)（**P0 正确性：嵌套容器链式析构 C 递归爆栈**。基线 8 MiB 主栈 5.5 万层 OK / 6 万 SIGSEGV、vthread 256 KiB 栈 1.5 千/2 千同崩（R53 发现，gdb 17.47 万帧 `list_destroy→pa_rc_dec_slow`，与 unroll 层无关）；修复 = dtor 深度闸 128 + 每线程显式回收栈迭代回灌（`rc_release_zeroed` 共用释放本体，延迟点在 rc_unlink 前 → GC 可见性不变），链式结构析构顺序逐位不变、**分叉结构 >128 层有 CPython-trashcan 同类顺序偏差**（已登记）；顺带修「`__del__` 级联中途 major GC 把半死父容器的兄弟子树当垃圾 free」的既有 UAF（基线 ASan 确定性复现）。1e6 层显式 drop/退出 rc=0、vthread 10 万层（含 64 KiB 栈）OK、ASan leak check 干净；全量套件 817/0（普通与 T2 ASan 各一次）、difftest 747/0、`--merge`（T0+T2）与 T5 全绿；18 基准 pin-min A/B 无回退（min 0.98–1.01，dtor 热点 queue_sim/obj_dispatch/dict_wordfreq 在噪声带内）；无开关（默认行为修复，build_cache 由 rt.o 摘要分桶））
- **并行默认化评估（2026-12-09）**：[arch/21-parallel-default.md](arch/21-parallel-default.md)（4 类语料 × 4 模式交替实测、失败路径/内存峰值；建议 JOBS+CODEGEN 默认、EMIT2 保持 opt-in）
- **甩开 Go：性能归因与路线（讨论稿，2026-12-09）**：[arch/24-beating-go.md](arch/24-beating-go.md)（指令数口径、容器/RA 热点、R1–R8 路线）
- **更优雅的架构：LLVM 可吸收清单与扬弃（讨论稿，2026-12-09）**：[arch/25-architecture-evolution.md](arch/25-architecture-evolution.md)（MIR/RA、PassManager、Options、扬弃清单）
 - **MIR 层 + live-interval 寄存器分配原型（P-A，2026-12-09）**：[arch/26-mir-design.md](arch/26-mir-design.md)（MIR 数据模型、IR→MIR 转换子集、区间包络、线性扫描 RA、verifier、接线与回退点）
- **R5 结果（2026-12-09）**：[arch/37-r5-results.md](arch/37-r5-results.md)（向量尾 hi-only 再发、上界折叠；nbody Ir −24%）
- **R7 结果（2026-12-09）**：[arch/42-r7-results.md](arch/42-r7-results.md)（nbody 余量、前向融合、str(int) 驻留；wordfreq −29%）
- **R26 strbuild4 结果（2026-12-10）**：[arch/67-r26-strbuild4-results.md](arch/67-r26-strbuild4-results.md)（str_build join/append 所有权融合：Ir −4.8%、墙钟 −9.9%、pa/Go 1.88→~1.69）
- **R31 自举 asm3（2026-12-11）**：[arch/75-r31-asm3.md](arch/75-r31-asm3.md)（`// %` 除法序列 + 常数除数魔数强度削减 + 位运算/`**`/`not`/AugAssign；canonical asm 50/50 逐字节、e2e canonical 接受 5/36→14/36；tests/run 真语料持平 1/736，负结论与下一层缺口）
- **R32 自举 asm4（2026-12-11）**：[arch/77-r32-asm4.md](arch/77-r32-asm4.md)（帧记录 owned/scan/scan_mask + str/list 运行时调用 + RC 内联序列 + libstdc++ std::sort 复刻；canonical asm 50/50→73/73 逐字节、e2e canonical 接受 14/36→23/36；tests/run 1/736→5/736，负结论与下一层缺口）
- **R30 自举 canonical 全链（2026-12-11）**：[arch/73-r30-lower.md](arch/73-r30-lower.md)（`selfhost/lower.py`：AST→忠实 stage0 IR→asm，29/29 中间 IR 与 asm 双逐字节；e2e 15/15 零回归）
- **R39 自举 drain1（2026-12-11）**：[arch/91-r39-drain1.md](arch/91-r39-drain1.md)（隐式字段空 list 类型洞使用点回填 + list()/len_bytes/int(str)/float(str)/str(int) + 空 list 实参定型；canonical 291→302/302 逐字节；stage1 L1 首错推进到 asm std::sort 墙）
- **R33 仿射指针（2026-12-11）**：[arch/79-r33-affine-ptr.md](arch/79-r33-affine-ptr.md)（仿射下标强度削减 + 装载→Bin 内存操作数融合 + and_chain 真分支修复；nqueens pin 1.138→0.612、墙钟 −45.9%、Bcm −68.5%；17/19 例 asm 不变、三开关 =0 逐字节回退）
- **R43 自举源全量拆分（2026-12-11）**：[arch/97-r43-splitall.md](arch/97-r43-splitall.md)（**selfhost/ 全部 .py 纳入 1200 行硬限**：29 段纯文本按原行序切片 + 每段 R43-SPLIT-HEADER 顺序契约；`tools/selfhost_manifest.py` 成为拼接顺序单一事实来源；剥头拼回 == 基线逐字节（6 组）、每段 ≤1200；stage1 6/6、L5 全口径、canonical 335/335、stage2 fixed-point P1==P2 保持）
- **R39 自举源拆分（2026-12-11）**：[arch/91-r39-split.md](arch/91-r39-split.md)（asm.py 5755→4 段、lower.py 6801→3 段，每段 ≤2440 行；显式拼接顺序契约 + 剥头逆变换 sha256 逐字节等价；canonical 309/309、IR 309/309 与拆分前一致；typecheck.py 留 R40）
- **R48 ILV 预研（tier C 第三个 pass 候选，2026-12-11）**：[arch/102-r48-ilv-presearch.md](arch/102-r48-ilv-presearch.md)（**ILV=version_bounds_affine 预研判定可行（非判负）**：ILV 单独 canonical **0/387**（判据要求 off/基址循环外支配头，必须 LICM 前置；pa LICM==C++ LICM **398/398 逐字节**）→ LICM→ILV 命中 bench **1/12（nqueens）** + tests/run **1/739（295_intloop_thread）**；A/B nqueens **−24%~−31%**（min 0.2154→0.1589 / 0.2161→0.1492），LICM→BCE 链上 −26.6%；受控链单 pass oracle（新增 `tools/selfhost_ilv_presstudy.py`，临时 worktree 自动构建/还原）+ 双实现口径；框架评估：复用 LICM CFG/dom + BCE shape_inert/op_safe，新增守卫/克隆 ~700–900 行、估 2.5–4h；命中面窄、C++ fold_all 与 pa opt_fold 非逐字节（149/389）的 oracle 缺口、实现建议见 §4/§5）
- **R47 BCE（tier C 第二个 pass，2026-12-11）**：[arch/101-r47-bce.md](arch/101-r47-bce.md)（**C++ `loop_bound_bce_function`（R22 while-BCE）移植成 pa `selfhost/opt_bce.py`（812 行）+ `--opt=bce|all`**（默认关、零回归）；循环头 `iv < bound` + bound 可追溯到 `len(base)` ⇒ 体入口 `index.get` 改 unchecked；配套 `il_loop_op_safe` + `shape_inert` 移植；**与 C++ R22 单 pass 差分 oracle 368/368 逐字节**（临时 worktree env 门控，自动构建/还原）、双实现 368/368、A-B 运行 368/368、不动点 368/368；默认路径 IR/asm 368/368 逐字节；canonical IR 命中率 **1/368**（每条命中省 ~7 条动态指令）→ BCE 在 canonical IR 上单 pass 收益极低，判负结论见 §0/§6）
- **R46 LICM（tier C 首个 pass，2026-12-11）**：[arch/99-r46-licm.md](arch/99-r46-licm.md)（**C++ `licm_function` 移植成 pa `selfhost/opt_licm.py`（735 行）+ `--opt=licm|all`**（默认关、零回归）；支配集/自然循环/preheader 插入 + 安全判据逐条对应；**与 C++ LICM 单 pass 差分 oracle 363/363 逐字节**（临时 worktree env 门控，自动构建/还原）、双实现 363/363、A-B 运行 363/363、不动点 363/363；默认路径 IR/asm 363/363 逐字节；`--opt=all` fold->licm 同口径；tier C 首 pass 工时复盘 ~3.5–4h 与 R45 估时吻合）
- **R51 生产 -O2 内联链 A/B（2026-12-12）**：[arch/106-r51-inline-ab.md](arch/106-r51-inline-ab.md)（`PYADAMAS_NO_INLINE` 默认关 A/B 逃生门：默认 asm 32/32 + 12 基准产物 12/12 逐字节；15 轮 pin ABBA：spectral_norm 关内联 **Ir ×8.25 / 墙钟 ×3.89**、collatz ×1.078，8/12 基准产物字节相同，realistic 中性偏小回退；`INLINE_OPT=1` 仅 fib −7.5%；difftest 744/0×2、T5 全绿 TOTAL 11:37）
- **R53 SELF_UNROLL_LAYERS=2 默认化（2026-12-12）**：[arch/112-r53-unroll.md](arch/112-r53-unroll.md)（**默认层 2 落地、显式 `=1` 逐字节回单层**：栈深度安全专测——1e6 深递归两层都可捕获 RecursionError、未捕获 stderr 逐字节相同、814 套件×2 全绿、difftest 744/0；触发深度 layer2/layer1 ×0.765–×1.556 且只作用于已命中函数；18 基准 17 例产物不变、fib **−20.2%**、**fib pa/C++ 1.32 [1.3146,1.3311]**；T5 全绿 TOTAL 11:46、canonical 417/417、fixedpoint P1==P2）
- **R53 fannkuch 前缀移位 BCE（2026-12-12）**：[arch/113-r53-fannkuch.md](arch/113-r53-fannkuch.md)（**`PYADAMAS_SHIFT_BCE` 默认开**：`while j<i: a[j]=a[j+1]; j+=1`（C++ 侧被 g++ 变 memmove 的同一处）→ 入口守卫 `i<len(a)` 后走 unchecked 克隆循环（base data 指针由 list_data_ptr 外提、失败回原检查循环）；新增槽级 **kind0 静态证明**（R33/R53 共用）使 fannkuch 免运行期 kind 守卫；fannkuch callgrind Ir **−3.70%**（16,549,283→15,937,759，移位三行 −39.1%）、pin 15 轮 A/B 三窗口 **min −2.4/−4.5/−9.1%**、pa/C++ 1.34→**1.31 / 1.28 / 1.24**（C 窗口 1.239 严格达标 ≤1.27；B 1.278 差 0.008、A 1.311 未达 → 接近未稳定达标；残差=`temp=[]` 23% Ir 分配 churn）；**附带修复 R33 守卫链 off-by-one（kind 守卫此前从未执行）**；全语料 asm 765 文件仅 2 变化（fannkuch + dual_iv 测试）、12 基准+realistic 无回退；逃逸/栈化预研（2–4 人日、预估 −8~−12%）+ fresh-list 融合替代（0.5–1 人日、−6~−8%）见 §7）
- **R54 fannkuch 残差：fresh-list prologue + copy_range 融合（2026-12-12）**：[arch/116-r54-fannkuch.md](arch/116-r54-fannkuch.md)（**`PYADAMAS_FRESH_SLICE` 默认开**：外层循环 `temp = []` 的 fresh prologue（`list.new{}` + rc_temp/take + 旧值 load/store/dec）与紧随的 R32 while 形态 copy_range 同块相邻时融合 —— 删 prologue，改发 `pa_list_slice_reuse_ok` + `pa_list_slice_reuse`（运行期 `rc==1` 时复用旧表 data 缓冲一次 memcpy，等价「新建+拷贝+释放」，无需逃逸分析）；fannkuch callgrind Ir **−16.35%**（15,937,740→13,331,325；分配 churn 3.47M→1.62M），附带**条件读值复用**（`while xs[K]!=C: x=xs[K]` 复用条件块的 vreg，temp[0] 第二次读 −88.9%）；pin A/B 三窗口墙钟 **−4.5~−7.9%**、pa/C++ 1.30→**1.24–1.26**（**目标 ≤1.2 未达，负结论**：flip 循环分支误预测主导，Ir→墙钟 ≈1:3）；全语料 asm **761 文件仅 fannkuch 变化**、T5 全绿、全量 ASan 绿；逃逸/栈化预研更新：churn 去掉后栈化增量缩到 −1.5~2.5% → 建议不做）
- **R55 fannkuch fresh-slice 单调用化（2026-12-12）**：[arch/120-r55-fannkuch.md](arch/120-r55-fannkuch.md)（**`PYADAMAS_FRESH_SLICE` 默认开的实现收敛**：R54 的 `pa_list_slice_reuse_ok` + `pa_list_slice_reuse` 两入口合并成单次 `pa_list_slice_reuse_do`（判定 + 就地 memcpy + 写 len 一次完成，不可复用返回 0 走原分配块），复用路径不再写回目标槽并消除旧表 vreg 跨调用活跃区间（带写回版本反 +343k Ir）；fannkuch callgrind 总 Ir **−5.29%**（13,331,401→12,625,831；reuse 家族 −27.5%）、分支 −60,477（误预测不变 185.8k）；pin A/B 两窗口墙钟 min **−3.7~−4.0%** / median −2.4~−2.8%、CPU min −3.5~−4.0%；**pa/C++ 1.22→1.18，目标 ≤1.15 未达（负结论）**：剩余为 flip 内层/`while temp[0]!=0` 数据依赖分支，需值域/长度事实传播而非 churn 优化；诊断变体「前缀移位→memmove」判负（−2.5%）；全语料 asm **792 文件仅 fannkuch 变**、`PYADAMAS_FRESH_SLICE=0` 逐字节回退、T5 全绿、全量 ASan 绿；fannkuch 至此 Ir −20.8%（15.94M→12.63M）而墙钟 −9.2%，Ir→墙钟 ≈1:2.8）
- **R54 fib 残差：TRMA pass 实现与判负（2026-12-12）**：[arch/117-r54-fibtail.md](arch/117-r54-fibtail.md)（**实现通用尾递归模加法 pass**（`tailr1_function`，PASS-ORDER #4，`PYADAMAS_TAILR1` opt-in 默认关、0=产物逐字节回退）：判据=纯标量单参数双自递归 + 加法树 + 尾模调用 `f(n-k)`，变换成累加器循环（int64 回绕下加法结合/交换 ⇒ 逐位等价），levels 2–8 用原始 4 块体做嵌套内联（线性代码增长）；**语义验证**：TRMA=1 全量 difftest **744/0**、定向 fib/f3/回绕/深递归 -O0 vs -O2 逐字节、深递归仍抛可捕获 RecursionError；**性能判负**：pin **L1 1.80× / L2 1.41× / L8 1.52×** vs 现状 **1.32–1.34×**（g++ = 1.00）——pa 调用成本（叶子无帧快路径，9.5–16 Ir/节点）低于累加器循环成本（12–14 Ir/节点），调用数 1.72M→76k 也救不回 Ir 75.1M/代码膨胀；对照「classic 递归内联深度 4/5」静态更好（Ir 63.8M、误预测 465k）但 asm 2120 行墙钟不改善 ⇒ 剩余空间不在调用数；**fib ≤1.2 未达成，建议下一步转线性递推迭代（语义面需 lead 拍板）**；作用面仅 fib.py，默认关 12+6 基准 asm 逐字节相同）
- **自举替换 C++ 战役计划（2026-12-12）**：[arch/124-selfhost-replace-cpp-plan.md](arch/124-selfhost-replace-cpp-plan.md)（M1 覆盖 100% → M2 pa -O2 管线逐字节 → M3 -O2 fixed-point → M4 切换生产；fib 不做语义变换）
- **生产二进制管线与 -O2 fixed-point 判据草案（T-PROD，2026-12-12）**：[arch/122-selfhost-o2-bootstrap-draft.md](arch/122-selfhost-o2-bootstrap-draft.md)（stage0 -O2 编 L5 → `pa_bin` 11.52 MB；canonical 417/417 逐字节、P1==P2 / stage2==stage3 / 行为等价 12/12；生产候选 vs 自举 -O0 代码 −20.2% 体积、L5 自编译 1.25×；**M3 阻断**：pa 无 -O2 档且 CLI 静默忽略 -O2、`--opt=all` vs stage0 -O2 采样 IR/asm 0/5；**新发现 L5 自身跨实现 parity 在 -O0 下不成立**（globals 1363 vs 1361、string 池 3633 vs 3288）→ -O2 fixed-point 需先补「编译器源作语料」对拍）
- **R60 M2 差归因 + inline 幽灵 vreg 修复（2026-12-12）**：[arch/133-r60-m2-attribution.md](arch/133-r60-m2-attribution.md)（M2 419/489→**441/489（90.2%）**：`opt_inline` 把内联后真实 vreg 计数（含幽灵）回写 `vreg_size`，22 例编号差全部消失、原 419 例零回归；70 例逐字节差分族 = **lowering 34 / inline 幽灵编号 22 / thread_jump #23 9 / inline env_slot 5**；24 例 pipe fail-closed = 23 IR 文本模型缺 `gen.*` op + 1 asm 缺 `pa_dict_try_get`；**口径修正**：#23 thread_jump_blocks 是 C++ -O2 默认开（loop_opt=3），「默认开缺口 0」实为 1；给出 M2 100% 剩余阻塞清单与逐项修复位置；`selfhost_optpipe_check.py` 增 `[8] --m2-attr` 一键归因）
- **R60 M3 -O2 fixed-point harness 草案（2026-12-12）**：[arch/133-r60-m3-draft.md](arch/133-r60-m3-draft.md)（新增 `tools/bootstrap_o2_fixedpoint.py`：stage0 -O2 编 L5 → P1b、pa -O2 发射 L5 → A1/P2b、两代 fixed-point 判据 G0–G11。**首测**：生产 L5 driver 无 -O2 入口（rc=2/rc=3 fail-closed）；full 链被 asm 发射器未建模 `pa_dict_try_get` 阻断（-O2 IR 22.98MB 已产出）；safe 链（26/29 pass）A1==A2、P2b==P3b、行为等价 6/6+6/6 **全 PASS**；M2@L5 IR 函数级逐字节 258 个（同名配对 258/782=33.0%，f 序号口径 258/2217=11.6%），canonical 85.7% 不能外推到 L5；跨实现二进制 G10 预期 FAIL（+53% 体积））
- **R62 M4 布局 pass + 形参直通（2026-12-12）**：[arch/145-r62-m4-layout.md](arch/145-r62-m4-layout.md)（`selfhost/asm_o2_layout.py` 逐位复刻 `backend/layout.cpp` 块发射顺序（CFG/支配/循环深度/静态频率/IR 序先验/Kuhn 匹配/破环/链拼接/对齐链）+ `selfhost/asm_o2_pin.py` 复刻 `backend/param_pin.cpp` 形参入口寄存器直通；pa -O2 asm 与 stage0 -O2 逐字节 **198→273（+75，47.7%）→301/572（52.6%，+pin 28）**、**零回退**；块发射顺序 568/572、`.p2align` 571/572 逐函数一致（其余 4/1 例有独立原因）；-O0 canonical **572/572、674,736 行零回归**；剩余 271 例分族=devirt 80/下标内联 78/其它 76/浮点提升 22/RA 11/caller-saved 4；新增 `tools/selfhost_o2_asm_match.py`）
- **R61 M4 后端 -O2 第一批（2026-12-12）**：[arch/140-r61-m4-ra.md](arch/140-r61-m4-ra.md)（RA/前向/相邻融合第一批：pa -O2 asm 与 stage0 -O2 逐字节 **0→192/572（33.6%）**，受控口径 427/572（74.7%）；-O0 零回归；剩余阻塞=devirt/下标内联/布局 pass/caller-saved 池）
- **R61 结果（2026-12-12）**：[arch/141-r61-results.md](arch/141-r61-results.md)（9 并行轨：M2 **89.5%→99.3%**、M3-**VERIFIED**（B1 打通）、M4 -O2 asm 0→**192/572**、覆盖 264→**315/748（42.1%）**、canonical 572/572、T5 PASS）
- **R67 IR 内存交接可行性（2026-12-13）**：[arch/156-r67-ir-handoff.md](arch/156-r67-ir-handoff.md)（L5 自编译逐相实测（63.46 s / 内部 59.86 s：lower 55.2%、frontend 12.1%、analyze 17.8%、emit 9.1%、**irparse 4.6%**）+ 572 asm 语料相分布（irparse 10.7% 内部、进程开销 57.8% wall）；文本往返实测拆解（dump_ir 744.8 ms、irparse 2,730.2 ms 中逐指令解析 64.3%、.ir 写盘 26.4 ms）；内存交接收益：上界 **3.50 s = 5.5% wall**，B 路线 1.2–1.7 s（1.8–2.7%）、A 路线 2.6–3.9 s（4.1–6.1%）→ **127 §4.1「30–40% 内部时间」同窗口不成立（负结论）**；A/B 两路线改动面/工作量/风险 + R68 施工清单；新增只读 `tools/ir_handoff_probe.py`；不改 src/runtime/selfhost 行为）
- **R73 G3 性能门实测审计（2026-12-13）**：[arch/168-r73-perf-audit.md](arch/168-r73-perf-audit.md)（**G3 未达；12 基准实测 + 逐项归因**：wrapper 交付面 9/12 回退、运行期中位 1.01×/最差 1.71×（mandelbrot）；ungated 自举 -O2 中位 **1.49×**/最差 **4.15×**（nbody），asm 与生产 -O2 逐字节 **0/12**、与契约 env **3/12**；nqueens 自举 -O2 **SIGSEGV rc=139**、wordfreq -O2 asm fail-closed；归因消融：**VECT 未移植**（matmul/nbody/spectral 3.47/4.17/2.53×）、**RA 未移植**（fib 1.23/mandelbrot 1.68×，且这两例门已通过=当前交付唯二超阈值），其余开关 ≤1.2×；回退/门控成本在编译期（bench 2.31×、大例 1.40–3.62×、765 例中位 2.0×，回退率 78.4%，大例浪费上界 ~0.43s）；R74 排序=RA→VECT→nqueens 正确性→peephole→编译期缓存，并建议 G3 拆 asm/runtime/structural/compile 四子门；不改编译器行为）
- **R74 结果（2026-12-13）**：[arch/176-r74-results.md](arch/176-r74-results.md)（**P0 13→1（修 13：类装饰器/with 文件 reraise/typed list 装盒/洞填充/全局 join/tuple 转换/None 重定型；剩 40_mro_super）、M2 572/572=100%、canonical 572/572、M4 571/572、L5 自编译 −19.2%、外部审计批次合并（suite 855/ASan 855/difftest 784/异常基线 45/45→后 861/790）、模块链 parity 25→72、RA 生产档 fib 1.014×、T5 PASS 11:49；新硬门 = -O2 生产档接管率仅 2%、G3 性能、nqueens SIGSEGV**)
- **R74 默认翻转就绪度复核 + PR 清单（2026-12-13）**：[arch/173-r74-switch-readiness.md](arch/173-r74-switch-readiness.md)（**G0–G5 本树全套实跑：G0/G1 PASS，G2/G3/G4/G5 GAP → 默认翻转不通过**；G0 seed 同路径重建 sha 稳定 `4d8c318d…` + P1==P2 **5,759,737 行** + stage2==stage3 + 行为等价 16/16；G1 canonical **572/572**、M4 **569/572**、e2e/io **46/46**、tests/run **775/778×2 档 0 不一致**（自举 -O0 275 / -O2 176）；G2 canonical 接受 **458/778=58.87%**、可运行 **360=46.27%**、P0 **13（3 SIGSEGV）**、回退演练 64/64；G3 生产 env asm **0/9**、契约 3/12、交付面 fib 1.12/mandelbrot 1.36、ungated matmul 2.90/nbody 4.66、**nqueens 自举 -O2 SIGSEGV 硬门**；G4 CLI 24/24+3/3、meta 5/6（--asan 缺 rt_asan.o）、回滚 10 层 60 断言 PASS、`ci_selfhost --full` **PASS 186s**；G5 仅 **1 次** nightly PASS → 需连续 ≥7 晚；附**精确剩余清单 / 人工批准项 / 翻转+四层回滚步骤 / 默认翻转 PR 清单**（本轮不翻默认）；另发现 **`p0_guard` 当前 rc=1**（-O0 9/11、-O2 8/11，R73 修复后工具/基线未同步，主树同版本复现，非产品回归））
- **R72 结果（2026-12-13）**：[arch/167-r72-results.md](arch/167-r72-results.md)（**自举切换通道落地并全量验证**：selfhost_switch build/verify/enable/install/disable + wrapper 等价性闸/自动回退；最终树 canonical 572/572、e2e 46/46、tests/run 764/767（-O0 自举 261/-O2 167）、T5 PASS 13:57；**M4 48.6%→99.1% 恢复**（debug_origin 进程内交接）；自举 CLI（build/run/asm/check/deps）；回退矩阵 440/767 需回退、P0 17 例；默认前端仍未翻）
- **R72 自举切换工程开关与自动回退（2026-12-13）**：[arch/164-r72-selfhost-switch.md](arch/164-r72-selfhost-switch.md)（**Phase 1/2 落地：自举可作发布/构建链默认前端 + 失败自动回退 C++ stage0**。新增 `tools/selfhost_switch.sh`（`--build/--install/--enable/--disable/--status/--verify/--dry-run`）、`tools/pyadamas_selfhost.sh`（自举优先薄驱动：build/run/asm 的 -O0/-O2 + check；其余模式/档位回退）、`tools/selfhost_switch_verify.py`，`make_release.sh --with-selfhost` 双前端发布布局；**关键设计=等价性闸**（自举 asm 必须与 stage0 同档 asm 在 canonical 契约 env 下逐字节一致才交付）——无闸抽样 96 例中自举接受 39 例有 3 例静默错值（SIMD/file IO/type_tags，后者 SIGSEGV），开闸后 39 自举/57 回退/0 不一致；实跑：seed **21,479,296B**、canonical -O0 **572/572**（asm+IR 逐字节）、e2e/io **46/46**、tests/run 全量 **-O0 764/767（自举 261/回退 503）**、**-O2 764/767（121/643）**、**0 输出不一致**、dry-run 零写盘、`--disable` 干净回退、双前端发布包 9.3M（单 C++ 前端 4.5M）；**限制**：自举实际接管仅 -O0 261/767、-O2 121/767（M1 覆盖/M4 -O2 48.6% 未达，162 号 G2/G3 硬门仍未达），-O1/-O3 与 deps 等恒回退，stage0 回退沿用编译期 rt.o 绝对路径；不改 selfhost 行为代码）

- **R72 自举默认+自动回退覆盖矩阵（2026-12-13）**：[arch/165-r72-fallback-matrix.md](arch/165-r72-fallback-matrix.md)（tests/run 767 例矩阵：C++ stage0 **767/767 接受**；seed canonical **接受 425（55.4%）**，其中可运行 **327（42.6%）**、**拒绝 342（44.6%，28 桶）**、**接受但链接失败 98（12.8%；97 缺模块符号 + 1 汇编错误）** → 回退覆盖 **440/767=57.4%**；回退演练 **64/64**（48 拒绝分层覆盖 28 桶 + 16 链接失败）回退产物 stdout+rc 与纯 C++ 全等、二进制 sha 相同，失败 pa 尝试 median 20ms；**P0 盲区 17 例（5.2% 可运行 / 2.2% 全集）**：12 lowering_divergence + 4 contract_mask（M2/M4 契约口径掩盖生产默认语义，**不能外推**）+1 mixed（5 SIGSEGV），附 3 个最小复现；`--opt-level=2` 口径 P0 升至 20（新增 5 例 -O2 发射/优化 bug）；不改编译器行为）
- **R73 自举前端 CI / 发布 / 回滚演练（2026-12-13）**：[arch/169-r73-ci-rollback.md](arch/169-r73-ci-rollback.md)（**不改编译器行为，把 R72 切换通道接进 CI/发布/回滚**：新增 `tools/ci_selfhost.sh`（seed 构建→切换验收→回退矩阵→阈值→artifact manifest，五步流水线，实跑 PASS 113s：build 55s/verify 7s/matrix 49s/package 1s，含 9.3MB artifacts 包 + schema `pyadamas-ci-selfhost/1`）；阈值基线 `tools/selfhost_ci_baseline.json`（canonical 接受 **425/767=55.41%**、P0 **17**、fallback parity **32/32**、stage0 拒绝 0；5 项 PASS/FAIL）；`.github/workflows/selfhost.yml` 新 advisory 非阻塞 lane + `release.yml` seed 构建/快速验收/artifact 上传（均 continue-on-error，release 包仍单 C++ 前端）；新增 `tools/selfhost_rollback_drill.sh` 回滚四层实跑 **PASS 13.7s（10 层、60 条用例断言 0 失败）**：坏 seed→自动回退 stdout+rc == 纯 stage0、NO_FALLBACK fail-closed、FORCE_STAGE0/--enable+--disable/换回 stage0 二进制/revert 提交；全量验收 canonical **572/572**、e2e **46/46**、抽样 26/26+13/13；`--dry-run` 零写盘、退出码 0/1/2）
- **R71 结果（2026-12-13）**：[arch/163-r71-results.md](arch/163-r71-results.md)（**运行期审计 P0–P3 修复批次合入**（62 文件 +1253/−336；suite/ASan 837、difftest 766、canonical 572、fixedpoint PASS、T5 PASS 11:58）；**lower 名字查找缓存 L5 自编译 -6.1~-16.4s**；联合族 IR/asm **+5/+4**、类对象值模型 **+2 accepted（425/767=55.4%）**；⚠ **M4 99.1%→48.6%**（stage0 后端新增 debug_origin 调试来源元数据，asm 侧待 R72 交接对齐）；自举切换就绪度 162 号文档 + seed 脚本）
- **R72 自举编译器用户 CLI（2026-12-13）**：[arch/166-r72-selfhost-cli.md](arch/166-r72-selfhost-cli.md)（自举 seed 新增 `build/run/asm/check/deps/--help/--version` 用户 CLI（`selfhost/pc_cli.py` 新段；canonical -O0 发射 + as/cc 链接 + rt.o 同目录定位）；L5 splice full driver 前置 `cli_main` 分派、check 探针改名 `check_probe`；**验收**：accepted 24 例 build+run stdout 与 C++ stage0 逐字节一致、rejected 3/3 fail-closed、deps --json 可解析、canonical 572/572、fixedpoint PASS、split/行限过；负结论：**模块 import 的 build/run rc=3 fail-closed**（自举只发单文件 .s，模块编译链待补，回退 stage0）、-O1/-O2 rc=3、`139_class_decorator` 暴露 canonical 类对象语义缺口（R71 IR-diff 债））
- **R70 结果（2026-12-13）**：[arch/161-r70-results.md](arch/161-r70-results.md)（**IR 交接生产默认 A2**：L5 自编译同窗口 **-4.57s/-7.1%**（.s 逐字节不变；需 .ir 的 23 个 harness 显式开契约）；M4 **99.0%→99.1%**（NN 池进程内交接修 div-const 路径）；**ptag ABI asm 路径补齐（asm +6 例）** + 262 ABI-ret/call-ret 拆分；del/切片赋值覆盖 **accepted 415→423（55.1%）**、IR 346 / asm 340；T5 PASS 12:18）
- **R71 默认编译器切换就绪度评估（2026-12-13）**：[arch/162-r71-selfhost-switch-plan.md](arch/162-r71-selfhost-switch-plan.md)（**结论：暂不翻默认**。条件清单：M4 **567/572=99.1%**（5 例 VECT B–F）、M2 可测 **560/560**（全集 560/572，12 例不可测）、fixedpoint **PASS**（P1==P2 5,475,319 行）、覆盖 **423/767=55.1%**、12 基准 asm 仅 3/12 与 stage0 -O2 逐字节（pa -O2/C++ -O2 中位 1.45×）→ **用户面 4 硬门未达**；新增 `tools/selfhost_seed.sh`（seed 生成/`--verify` 固定点 sha 校验/`--dry-run`，本树 PASS：seed 21.34MB、stage2==stage3）；三阶段切换（双工具链→seed 闸门/CLI/发布→默认+回滚）、验收判据与风险；不改行为代码）
- **R69 结果（2026-12-13）**：[arch/160-r69-results.md](arch/160-r69-results.md)（M4 **98.4%→99.0%（566/572，+3）**：VECT 模板 A 最小子集 asm_o2_vec 段；**IR 内存交接翻默认 A1**（irparse -0.59s，产物逐字节不变）；IR 质量债 **+7/+5**（devirt_module 移植/dict 未知键 retain/pa_any_index 注册等）；B02 联合/unknown/isinstance 窄化 **+9 accepted（54.1%）**；另定位并恢复 `/tmp` tmpfs 写满事故（TMPDIR=build/tmp 防护 + path_dynamic_receiver 测试修复）；T5 PASS 11:18）
- **R68 结果（2026-12-13）**：[arch/158-r68-results.md](arch/158-r68-results.md)（M4 **97.7%→98.4%（563/572，+4）**、**IR 内存交接 B 路线落地**（默认关；L5 A/B -1.8~-4.2s/-5.8~-6.8%，产物逐字节不变；canonical/fixedpoint 两态验证）、IR 质量债 **+5/+3**（196/sorted ~kind/lambda 行注记/bytes bin.add）、B05 多继承打通（lower_inherit 段；devirt_guard 全链逐字节，+2 accepted）、覆盖 406/767（52.9%）、T5 PASS 11:24）
- **R69 M4 向量化预算 + 归约模板 A（2026-12-13）**：[arch/159-r69-vect-budget.md](arch/159-r69-vect-budget.md)（剩余 8 例向量化族预算评估：整族 7,255 行 C++/最小子集 ≈2,300 行 → 单轨不可行；但 3 例 8 个块同构为「int 归约 acc+=不变量」模板 A（88 行，SSE2+AVX2 unroll4+AVX-512 三段）→ 新增 `selfhost/asm_o2_vec.py`（325 行，严格 IR 子集判据 + 逐字节模板发射，-O2 门控/-O0 零调用）**M4 563→566/572（99.0%，+3 零新增失配：global_stmt/while_nested/for_list_nested）**、-O0 canonical 572/572 与 674,961 行零回归、split/check_size 过；VECT 全族上界 570/572，for_zip 另需 RA caller-saved、calls_div_args 另需 nn 元数据；剩余 5 例模板 B–F 估 8–12h（R70 不建议常规排入））
- **R67 结果（2026-12-13）**：[arch/157-r67-results.md](arch/157-r67-results.md)（M4 **97.2%→97.7%（559/572）**、覆盖 **394→404/767（52.7%）**、M2 100%、canonical 572/572、**modcache target 竞态修复**（R66 的 163 TLS/csv_quoting 偶发失败根因；stress 40 轮 0 失败）、IR 内存交接测量（156 号文档：irparse 仅 4.3% wall，R58 旧口径过时；R68 走 B 路线 1.2–1.7s）、T5 PASS 11:04）
- **R66 结果（2026-12-13）**：[arch/155-r66-results.md](arch/155-r66-results.md)（M4 **95.3%→97.2%（556/572，+11，零新增失配）**、覆盖 **377→394/767（51.4%）**、M2 100%、canonical 572/572、**P0 ENTRY_PEEL 极性静默错值修复**（C++ jcc 选择 + selfhost 同步 + 回归用例）、fixedpoint 基线 RED 的 1 行 unknown 下标修复（P1==P2 5.34M 行）、覆盖轨恢复 R62 丢失挂钩、T-SPEED irparse -18.2%（产物逐字节不变；×2s 目标未达，转 R67 IR 内存交接）、夜间 T5 脚本草案（tools/nightly_t5.sh + 154 号文档）、T5 PASS 11:32）
- **R65 结果（2026-12-13）**：[arch/153-r65-results.md](arch/153-r65-results.md)（运行期 P0 批次合入（异常保存作用域/GC 根/unknown 真值/with 异常语义/pow big/win_shim）+ selfhost 异常降级对齐（canonical 572/572、fixedpoint PASS）+ 修回调混合 ABI/浮点盒散列 2 真实 bug；suite 817→**835/0**、ASan 0、difftest 765/0；T-SPEED：`pa_compiler batch` 572 例 **4.75×**（负结论：对拍 harness 预批处理更慢已 revert）；4 个外部工作树归档清理）
- **R64 结果（2026-12-13）**：[arch/152-r64-results.md](arch/152-r64-results.md)（M4 **93.7%→95.3%**、覆盖 **373/759（49.1%）**、M2 100%、canonical 572/572、自举修复合入、运行时修复补丁合入（suite 828/0）、T5 PASS 12:26；含 T5 假 PASS/netbench 假回退的闸门修复）
- **R64 M4 残族归因（2026-12-12）**：[arch/151-r64-m4-vecstrip.md](arch/151-r64-m4-vecstrip.md)（ord 融合 +5、浮点实参/生成器 scan +4 → M4 **95.3%**；剩余 27 例逐族归因：向量化 7/入口剥离 3/常数除模 3/帧槽偏移 6 等）
- **R63 结果（2026-12-12）**：[arch/150-r63-results.md](arch/150-r63-results.md)（6 小任务并行：M4 **81.8%→93.7%**、覆盖 348→**362/748（48.4%）**、M2 100%、canonical 572/572、T5 PASS（4:13）；含 R62 中止 B02 的拆分重做）
- **R62 结果（2026-12-12）**：[arch/148-r62-results.md](arch/148-r62-results.md)（8 并行轨：M2 **100%**、M4 **33.6%→81.8%**、覆盖 315→**348/748（46.5%）**、canonical 572/572、T5 PASS；cov-b02 中止未合并）
- **R62 M4 下标内联快路径（2026-12-12）**：[arch/142-r62-m4-idx.md](arch/142-r62-m4-idx.md)（新增 asm_o2_idx.py 段：checked index.get/index.set 的 -O2 内联（边界检查 + data 直取 / kind+位图快路径 / str 下标 pa_char_tab 直查）逐句复刻；default 口径 pa -O2 asm **198/572（34.6%）→260/572（45.5%，+62 例）**、-O0 canonical 572/572 与 674,736 行零回归、as --64 572/572、发射确定性 572/572；剩余首差：layout 127 / devirt 75 / **append 内联 38（新发现）** / 浮点提升 20）
 - **R62 M4 devirt 子轨（2026-12-12）**：[arch/143-r62-m4-devirt.md](arch/143-r62-m4-devirt.md)（默认口径 pa -O2 asm **198→248/572（43.4%）**：104 个 devirt 标记例中 50 例独占修复（与归因预测逐例一致、零回归）；与 layout 轨合并后 **337/572（58.9%，+64 边际）**；-O0 canonical 572/572 零回归；vcall-add 融合/多继承 thunk 等未做清单）
- **R62 M2 收尾（2026-12-12）**：[arch/144-r62-m2-borrow.md](arch/144-r62-m2-borrow.md)（borrow_opt 移植 + inline handler 门禁：M2 **99.3%→100%（572/572）**、pipe fail-closed 0、canonical 572/572 不回归、corpus 315/279/275 不变、fixedpoint PASS；borrow 只移植 PARAM 根，其余根/接收者证明 fail-closed）
- **R61 质量债归因（2026-12-12）**：[arch/138-r61-qdebt-attribution.md](arch/138-r61-qdebt-attribution.md)（264 accepted 中 22 例 IR 不逐字节：推断类型差 14 / rc 记账 6 / lowering 形态 1 / 文本差 1；Top5 清零建议）
- **R62 T-COV B05 标准库/file-io 面（2026-12-12）**：[arch/147-r62-cov-b05.md](arch/147-r62-cov-b05.md)（非 ASCII bytes 字面量的**原始字节 IR 池**口径（bytes 直通串 + 池项字节级 quote/parse + u_utf8 encode 口径）、for 文件对象迭代/readlines、pathlib 元素迭代、变长 tuple、f-string Convert；corpus accepted 315→**327（+12）**、IR 逐字节 279→290、canonical 572/572、fixedpoint PASS；含 2 例新增 IR 债归因与 subprocess 留待后续的负结论）
- **R61 M3 打通：生产 -O2 driver 入口 + full -O2 链 fixed point（2026-12-12）**：[arch/137-r61-m3-driver.md](arch/137-r61-m3-driver.md)（`tools/selfhost_splice.py` 的 L5 full driver 增加 `--opt-level=1|2` / `--opt-report` / `--opt-strict` 解析（复用 `opt_cli_parse`；未知参数仍 rc=2、`--emit-level=o2` 仍 rc=3 fail-closed）→ **B1 打通**：生产 P1b 对 `--opt-level=2` 从 rc=2 `unknown option` 变 **rc=0 passes=30**，R57 契约 13/13；B2 已在 R61 基线（R60 m2-dictasm）修复。**M3-VERIFIED**：full -O2 链（30 pass）**A1==A2**（asm 94,048,153B / 4,564,020 行逐字节）、**P2b==P3b**（28,080,344B）、全量 L5 双发射确定性、行为等价 6/6+6/6；safe 控制链（27 pass）同绿；G5 M2@L5 263/793（33.2%）、G10 跨实现二进制预期 FAIL（+55.4%，M4 门）；默认 -O0 零回归（12 asm_cases 逐字节 + 18 前端模式相同）、`checkall --merge` PASS（T0+T4-FIXPOINT 3:35.53）；harness v2 去 shim、`emit_full` 升级为完整 A1/P2b/A2/P3b fixed point）
- **R60 结果（2026-12-12）**：[arch/136-r60-results.md](arch/136-r60-results.md)（15 并行轨：M2 **85.7%→89.5%**、pipe fail-closed 0；覆盖 211→**264/748（35.3%）**；canonical 513→**572/572**；fixedpoint/T5 PASS；emit 相 40.5→32.1s（1.27×）；M3 harness + G0–G11；M2 归因/语料分诊 R61 路线图）
- **R59 结果（2026-12-12）**：[arch/132-r59-results.md](arch/132-r59-results.md)（超级并行 12 轨：M2 **85.7%**（默认开槽全补齐）、覆盖 199→**211**、canonical 494→**513/513**、fixedpoint PASS；IR 快加载 35.9s→1.9s；lang_gaps/ptag/dataclass 建模）
- **R60 T-PERF-O2：pa `--opt-level=2` 端到端产物/性能审计（2026-12-12）**：[arch/135-r60-pa-o2-e2e.md](arch/135-r60-pa-o2-e2e.md)（canonical 513 例 -O2 **端到端产出 asm 512/513**；**M2 IR 逐字节 464/512=90.6%**（R59 基线 67e220a6 上为 419/489=85.7%），但**与 stage0 `asm -O2` 逐字节 0/512**、生产默认 env 下 IR 也 0/512；bench 12 基准 canonical 可编译 **7/12**、-O2 端到端 **6/12**（wordfreq 卡在 asm rt 表 `pa_dict_bump`）；pa -O2 相对 -O0 墙钟中位 **1.11×**（Ir 1.29×）vs stage0 -O2 **3.07×**（Ir 4.84×），pa -O2 比 stage0 -O2 慢 **3.77×**、比 C++ -O2 慢 **2.90×**；collatz 1.35×、fib **1.00×**、spectral_norm 0.77×（-O2 反成负收益），fannkuch 无法 canonical 编译；根因 = pa asm 后端仍是 canonical -O0 类（缺 RA/向量化/fwd/inline_opt 后端），hybrid 分解发射段中位 **2.33×**、后端段中位 **1.27×**；阻塞 B1–B9（L5 无 --opt 入口、M2 口径非产物口径、-O2 开关契约缺失、后端移植、asm -O2 IR 发射对齐、rt 表、IR 缺口归因、lower 覆盖、--opt-strict 误门）；工具 `tools/pa_o2_e2e.py`）
- **R60 T-COV covasync3：B07 async 余项第二波（2026-12-12）**：[arch/133-r60-covasync3-b07-2.md](arch/133-r60-covasync3-b07-2.md)（跨挂起 **spill**（支配集/活性/帧槽落取）+ await 放宽到任意表达式位置；asyncio 原语 **Event/Lock/Queue/Semaphore** 注解+方法表；协程控制流 while/for-range/raise/try/with（无 await 体内）；canonical **513→518/518**（+5 例逐字节）、accepted **211→212/748**（解锁 136）；其余 28 例 asyncgen/async with/try-await 负结论逐条归因）
- **R57–R58 结果（2026-12-12）**：[arch/130-r57-r58-results.md](arch/130-r57-r58-results.md)（M2 21.3%→**74.9%**；覆盖 163→**199/748（26.6%）**；canonical 494/494；stage1 6/6、fixedpoint PASS；修 L5 拼合/1200 行两个 master 阻塞；吞吐剖析 IR 文本往返 57%）
- **R59 m4-parity：L5 G8 逐族修复（2026-12-12）**：[arch/131-r59-lang-gaps-ptag.md](arch/131-r59-lang-gaps-ptag.md)（lang_gaps 触发/方法登记/import 全局/dataclass repr+eq/**type_tags ptag ABI** 落地；小探针 IR 逐字节、asm 仅剩 eq 函数；L5 asm 行差投影 −110k→≈−22k（−80%）；剩余 = unknown 域 52 函数。**合并后 fixedpoint 回归修复**：IR 快加载路径补 P2 交接 + lang_gaps 单 TU 模块占位定义（stage2 链接）；`--fixedpoint` PASS、canonical 513/513、l5_accept 5/5）
- **R55–R56 结果（2026-12-12）**：[arch/125-r55-r56-results.md](arch/125-r55-r56-results.md)（fannkuch 1.18、collatz 1.01；战役第一波：覆盖 133→163、canonical 455/455、pa -O2 管线框架+ifconv oracle 413/413、M2 14.5%、生产二进制草案+G8 门）
- **R57 T-PROD/T-SPEED：G8 跨实现 parity + pa -O2 CLI 契约 + 编译吞吐（2026-12-12）**：[arch/126-r57-l5-parity-cli.md](arch/126-r57-l5-parity-cli.md)（G8 工具把 L5 差异归因到 lang_gaps 模式/dataclass synth/import 全局/前向类型 4 类、无残余；`--emit-level=o0|o2` 契约 13/13（o2 fail-closed rc=3）；canonical 455/455、stage1 6/6、fixedpoint PASS）
- **R57 T-COV async/await 最小协程子集（2026-12-12）**：[arch/128-r57-covasync2-b07-async.md](arch/128-r57-covasync2-b07-async.md)（B07：lower `gen.*` 状态机 + asm `%r15` gen 帧 ABI/gcrel + asyncio.run/sleep；canonical 477/477、B07 24→23、accepted 175/175 逐字节；其余 23 例逐类负结论）
- **R54 结果（2026-12-12）**：[arch/119-r54-results.md](arch/119-r54-results.md)（深链析构 trashcan 修 SIGSEGV+UAF；FRESH_SLICE fannkuch 1.21、Ir −16.4%；TRMA 判负 fib 保持 1.32）
- **R56 T-OPT：pa -O2 管线框架 + ifconv 移植（2026-12-12）**：[arch/123-r56-optpipe.md](arch/123-r56-optpipe.md)（`--opt=pipe`/`--opt-level=2` 可扩展管线 + ifconv 单 pass oracle、licm→ifconv 受控链逐字节；M2 进度与缺口槽表见文档）
- **R57 T-OPT：M2 基础设施补齐 + forward_slot_loads 移植（2026-12-12）**：[arch/126-r57-optpipe2.md](arch/126-r57-optpipe2.md)（setjmp/func.code op 模型、幽灵 vreg 尺寸与 has_handlers 进程内交接 → `--opt=*` 455/455；forward_slot_loads/forward_global_loads 单 pass oracle 455/455；M2 14.5%→21.3%，缺口 24→21 槽）
- **R58 T-SPEED：自举二进制编译吞吐剖析 + 单进程 batch（2026-12-12）**：[arch/127-r58-tspeed-batch.md](arch/127-r58-tspeed-batch.md)（pa_bin 相分布：12 基准进程开销 34%、tests/run 抽样 19%，内部最大项为 IR 文本重解析 23.6%（run）/32.9%（bench）/57.3%（L5 自编译）；L5 自编译 pa 52.8s vs C++ -O2 5.45s（9.7×）；L5 driver 新增 `batch <src> <out> ...` 单进程多文件模式，455 canonical 3.29s→1.80s（1.83×）逐字节一致；canonical 455/455、stage1 6/6、stage2 fixed-point PASS）
- **R57c T-OPT：rc_redundant_pairs + rc_immortal_elide 移植（2026-12-12）**：[arch/127-r57c-opt-rc.md](arch/127-r57c-opt-rc.md)（C++ rc.cpp 两个槽 #27/#30：temp/temp_take 成对抵消 + 恒 immortal/NULL 值的 RC 调用删除（数据流 + rc_mark_elide）；字符串池 is_bytes 进程内交接（ir_set_opt_meta 第三参）；单 pass oracle r/m/rm **455/455** 逐字节（changed 152/190/247），双实现 1365/1365、A/B 554/554；**M2 21.3%→42.0%（191/455），缺口 21→19 槽**；canonical 455/455、fixed-point P1==P2）
- **R58 T-OPT：fold 口径补齐 + self_unroll 移植（2026-12-12，rebase master `2d96a8f4`）**：[arch/127-r58-optsmall.md](arch/127-r58-optsmall.md)（fold 单 pass oracle **455/455**：DCE nv 改 C++ `vreg_ty.size()` 口径 + Cmp/Convert/un.not/float/定宽回绕/完整 `inst_is_pure` 全补；self_unroll #5 移植（受控链 oracle 450/455，5 例为 inline `env_slot` 文本不可见既有差）；base-455 单轨 M2 21.3%→32.3%（缺口 21→20 槽、归因 fold +47/self_unroll +3）；**与 rc/rotate 合并口径（canonical 470）42.0%→74.9%（352/470）、缺口 16 槽**；default 路径零回归、stage1 6/6、fixedpoint PASS）
- **R53 结果（2026-12-12）**：[arch/115-r53-results.md](arch/115-r53-results.md)（SELF_UNROLL_LAYERS=2 默认（fib −20.2%、pa/C++ 1.33）；SHIFT_BCE 默认（fannkuch 1.28、Ir −3.7%）+ R33 守卫 off-by-one 修复；check.cpp 拆分单点 −79%）
- **R52 结果（2026-12-12）**：[arch/111-r52-results.md](arch/111-r52-results.md)（INLINE_OPT 进 -O2 默认 fib −7.7%、pa/C++ 1.80→1.67；SELF_UNROLL_LAYERS=2 opt-in fib 1.32；覆盖 129→133；driver 头链 check.cpp −9.2%）
- **R53 check.cpp 按功能拆分（2026-12-12）**：[arch/114-r53-checkcpp.md](arch/114-r53-checkcpp.md)（check.cpp 422 行按功能拆 3 TU（入口/加载/接口拍平）+ `check_internal.h`，纯代码移动（函数体逐字节；接口拍平入参收窄为 `const Scope*` 以守住 typecheck.h 传递扇入 45）；隔离单编 check.cpp **7.60→1.60 s（−79%）**、`check_load` 5.49（−28%）、`check_info` 4.07（−46%），**3 TU 合计 +46.8%**（同一头链解析 3 次）→ 编辑延迟局部化而非编译更快，R52 “新 TU 首编≈拆出节省”对 3-way 不成立；clean J16 CPU +0.2%（±2% 噪声内）；asm **856/856**、check/check --imports **745/745** 逐字节；T5 全绿）
- **R51 结果（2026-12-12）**：[arch/108-r51-results.md](arch/108-r51-results.md)（生产 -O2 内联链 A/B：spectral_norm ×3.89、collatz ×1.078、INLINE_OPT fib −7.5%；P3 tag ABI 收口 canonical 414/414、asm 129=IR 129；编译速度 clean J16 80.7–81.9s −19%）
- **R52 INLINE_OPT 进 -O2 默认 + fib 专项（2026-12-12）**：[arch/109-r52-inlineopt.md](arch/109-r52-inlineopt.md)（**INLINE_OPT 默认化落地 -O2**（显式 `=0` 关）：15 轮 pin ABBA 12 基准 + realistic 无非负回退（15/18 产物逐字节相同、A/A 噪声带 ±0.6%），fib **−7.7%**；**fib pa/C++ 1.80→1.67–1.68**（两窗口，达到 ≤1.75/≤1.7）；残差根因 = g++ `tailr1` 尾递归模加法算法变换（Ir ×1.38、条件误预测 ×1.99），非序言；门限矩阵：`inline#1` 48/12/24/256 与 fib 无关、`self_unroll` 层 1 界已命中、唯一杠杆是层数 → `PYADAMAS_SELF_UNROLL_LAYERS=2` opt-in 实测 fib 再 **−20.8%**、pa/C++ **1.32**；difftest 744/0×2、T5 全绿）
- **R50 结果（2026-12-12）**：[arch/105-r50-results.md](arch/105-r50-results.md)（With 语句/legacy setjmp/for 类迭代落地：canonical 410/410、accepted 129；tier C inline oracle 404/404、命中 236/404）
- **R51 编译速度核查（2026-12-12）**：[arch/107-r51-compile-speed.md](arch/107-r51-compile-speed.md)（C++ clean J16 **81.9/80.7 s**（vs R36 100.8 s：wall −19.3%、CPU −19.0%）、warm clean 1.06 s；Top5 TU 仅占 4.9% → 拆 TU 不降 clean 三轮复现；编译器编用户程序同语料 A/B **+8.8%**（轻微回退）；自举 fixedpoint 冷跑 131.3 s 与 R50 持平）
- **R49 结果（2026-12-12）**：[arch/104-r49-results.md](arch/104-r49-results.md)（accepted 89→116、IR/asm 115/115；tier C ILV oracle 404/404 逐字节、nqueens −26.5%；模块类收尾 +26）
- **R52 driver 头链瘦身（2026-12-12）**：[arch/110-r52-headers.md](arch/110-r52-headers.md)（-H/-ftime-report 归因：check.cpp 9.2 s 的时间在 build.h→<memory>/<filesystem> 链而非 423 行源码；最小瘦身=拆 build_check.h/timing.h、modules.h 前置声明、去 5 TU 未用重头；driver 簇隔离单编 −4.6%（check −9.2%、build_units −9.6%）、touch 增量 check −11%、asm **856/856 逐字节不变**；clean CPU 仅 −0.3% → “clean −2~3%”不可达，替代=拆 check.cpp/PCH）
- **R48 结果（2026-12-11）**：[arch/103-r48-results.md](arch/103-r48-results.md)（P0 批 2：accepted 子集 IR/asm 全逐字节；B04 模块类第一版 accepted 89；ILV 预研 nqueens −24~31%；修 fixedpoint 指纹误 cache hit）
- **R47 结果（2026-12-11）**：[arch/101-r47-results.md](arch/101-r47-results.md)（P0 dict 逐字节修复；B04 扩量 accepted 48→72、canonical 387/387；第二个 tier C BCE oracle 368/368 但性能向判负）
- **R46 结果（2026-12-11）**：[arch/100-r46-results.md](arch/100-r46-results.md)（注解解析面扩展 B02 118→75；纯 Python stdlib 模块编译管线 accepted 43→48；首个 tier C LICM 与 C++ 单 pass 363/363 逐字节；canonical 368/368）
- **R45 结果（2026-12-11）**：[arch/98-r45-results.md](arch/98-r45-results.md)（语料网关 B03/B04：accepted 38→43、B04 179→72；结构化 IR 框架 348/348 parse→emit 逐字节 + opt_fold 迁移；stage1-full 全绿、P1==P2）
- **R43–R44 结果（2026-12-11）**：[arch/97-r43-r44-results.md](arch/97-r43-r44-results.md)（selfhost 全量拆分 29 段 ≤1200 行；stage2 fixed-point 进闸门（T4-FIXPOINT，缓存 0.8s/冷 100s）；优化器移植 spike：单 pass 15–20min → 30 pass 14–22 轮；语料 27 桶缺口分类首批 B03+B04）
- **R42 结果（2026-12-11）**：[arch/96-r42-results.md](arch/96-r42-results.md)（🏆 **stage2 fixed-point 达成：P1==P2 逐字节 2,006,187 行 asm、stage2==stage3 二进制相同**；stdlib cwd 修复；queue_sim 地址反馈 1.0469）
 - **R44 optspike：优化器移植可行性 spike（2026-12-11）**：[arch/97-r44-optspike.md](arch/97-r44-optspike.md)（**1 个 C++ pass（fold+DCE）端到端移植成 pa**：`selfhost/opt_fold.py` 439 行 + `--opt=fold` opt-in（默认关、零回归）；已 rebase 到 R43 splitall 行并改为 **manifest `opt` 组单一拼接来源**；canonical **335/335 A/B 语义等价 + IR 指令 −3.79% / asm −1.05%**、tests/run accepted 38/38；实现保真（pa 输出==Python 参考 335/335、幂等 0/335）；**单位工时 ≈15–20 min/pass → 30 pass 估 58–110 agent-h / 14–22 轮（4–5 路并行）**，附 pa 语言缺口清单）
- **R41 结果（2026-12-11）**：[arch/95-r41-results.md](arch/95-r41-results.md)（⭐ **stage1-full 达成：pa 编译器编译整个 27186 行自身源码，accepted 6/6；L5 tokens/ast/check 739/739/739 + IR/asm 334/334**；stage2 首次自应用成功、第二代冒烟 segfault 待修）
- **R42 stdlibpath（2026-12-11）**：[arch/96-r42-stdlibpath.md](arch/96-r42-stdlibpath.md)（stage0 `.pysig` 查找去掉 cwd 依赖（R38b 回归）：`sigs_dir()` 改 `pyadamas::stdlib_dir()`，从任意 cwd 编译一致、cwd 里的旧 sigs 不再影响产物；12 基准 asm 逐字节不变、difftest 738/0、full 闸门全绿）
- **R42/qsim18 热循环地址控制（2026-12-11）**：[arch/95-r42-qsim18.md](arch/95-r42-qsim18.md)（queue_sim 内层 while（depth=2）平移族 0..63B：墙钟 **0.988–1.316**、两窗口 r=0.999、Ir/Bc/Bcm 不变；**自然对齐判负**（循环头 32B +25.4%、16B 中性）；可复现 δ=35–38 −1.0~1.3%；机制 `PYADAMAS_INNERLOOP_PAD`（死区填充，opt-in/fail-closed）+ `tools/innerloop_pad.py` 两遍地址反馈；**pa/Go 1.0565 → 1.0469（<1.05 达成，余量薄）**；**判据实验：E1+RA 单独中性 1.054，E1+δ 1.017–1.021（两窗口）→ qsim17 假设闭合**；默认关 18/18 逐字节回退、difftest 738/0、T5 闸门全绿）
- **R40 结果（2026-12-11）**：[arch/94-r40-results.md](arch/94-r40-results.md)（⭐ stage1-frontend 达成（5/5 层被 pa 编译器接受）；L5 全编译器拼接基线 100%、缺口 7 项；stage2 确定性审计 19 条 + fixed-point harness 就绪）
- **R39 结果（2026-12-11）**：[arch/93-r39-results.md](arch/93-r39-results.md)（**stage1-frontend 4/5 层被 pa 编译器接受：L3 tokens 739/739+ast 734/734**；canonical 316/316；12 基准全部 ≤0.95（bt2 binary_trees 0.85）；checkall --merge 分层）
- **R40 stage1-frontend 收尾（2026-12-11）**：[arch/94-r40-stage1-frontend.md](arch/94-r40-stage1-frontend.md)（**L4_typecheck 被 pa 编译器接受 → stage1-frontend 达成（accepted 5/5）**：`str.split` 三形态 + `str(异常值)` + typecheck.py `parse_sig` latent bug 修复；L4 钩子 check 739/739、check_diff 872/872、canonical 318/318、e2e/io/ast 零回归）
- **R40 stage2 预研（2026-12-11）**：[arch/94-r40-stage2-prep.md](arch/94-r40-stage2-prep.md)（确定性契约审计 19 条 + `tools/bootstrap_fixedpoint2.sh` stage2 fixed-point harness（`--selftest` 5/5、未就绪 exit 3、L5 落地后 `--amalgam` 直接验收）+ 风险清单；stage2 仍 fail-closed：canonical 首错 `class decorator`；**R41 §9 追加**：源路径入产物契约定案——同内容异路径 5/7 个行位置差异（L5 1.4M 行 asm 同）、方案 a 归一化判负（`__file__` 用户语义）、方案 b 同绝对路径采纳，harness 加 [3.5/8] 探针 + amalgam sha guard + 内嵌源路径检查 + selftest 7/7）
- **R40 stage1-full 预研（2026-12-11）**：[arch/94-r40-stage1-full-prep.md](arch/94-r40-stage1-full-prep.md)（**L5 = 整个自举编译器拼接 26751 行**；stage0 基线 100%：tokens 739/739 + ast 734/734 + canonical 316/316 IR/asm 逐字节，构建 6.0s；pa_compiler 对 L5 首错 = `@dataclass` 类装饰器（非 str.split——类预扫描先于方法体），缺口 8 项（7 类）含最小 repro/期望 IR；合并 l4split 后预演 canonical 318/318、缺口降至 7 项（6 类）；`--require-stage1-full`/`--l5-check-diff`）
- **R40/qsim17 E1+RA 协同（2026-12-11）**：[arch/94-r40-qsim17.md](arch/94-r40-qsim17.md)（queue_sim Ir **−4.44%（284.17M）达标**，但配对墙钟 **+13.9%** 判负；RA caller 池/块内 load.slot/直接寻址等 5 项 opt-in 默认关，=0 逐字节回退）
- **R38 结果（2026-12-11）**：[arch/90-r38-results.md](arch/90-r38-results.md)（canonical 291/291、构建三件套（路径宏/win64/热 TU 4.04s）、queue_sim 1.07、JCC 归因负结论、验证分层立项）
- **R37 结果（2026-12-11）**：[arch/88-r37-results.md](arch/88-r37-results.md)（canonical 211/211、ARG_HOIST 修复默认开 fib 0.83、ccache 跨 worktree 95.7%、stage1 L0 推进到 open）
- **R38 G8 自举文件 I/O（2026-12-11）**：[arch/89-r38-g8file.md](arch/89-r38-g8file.md)（canonical open/read/readline/write/flush/close + file 槽 RC 口径 + sys.stdin/sys.exit(str) + 堆形参重绑定 + list 切片；canonical 235/235 逐字节、io e2e canonical 接受 10/10；stage1 L0 首墙 open→Raise/G15；with-open 负结论）
- **R38 queue_sim 布局/JCC 归因（2026-12-11）**：[arch/89-r38-qsim14-jcc-layout.md](arch/89-r38-qsim14-jcc-layout.md)（64 偏移族 + JCC 32B 越界模型 R²=0.97；queue_sim 基线热分支已干净、布局余量≈1%；热路径 no-taken 重排有 1–2% 潜力但需地址反馈 δ 管线；负结论 + `tools/jcc_audit.py`/`pin_ab.py`）
- **R39 JCC 地址反馈 padding（2026-12-11）**：[arch/91-r39-jcc2-address-feedback.md](arch/91-r39-jcc2-address-feedback.md)（callgrind→mod.s 死点 padding 两遍管线；obj_dispatch −4.4%、dict 噪声；运行期 rt.o 热分支不可达 + 静态可安全标热收益 <0.2% → opt-in 负结论；`tools/jcc_layout.py`）
- **R38 heapval（2026-12-11）**：[arch/89-r38-heapval.md](arch/89-r38-heapval.md)（G1/G2/G3 值面：list[类]/tuple[类]/dict[str,类] 读写与 for-in（list/str/bytes/dict）、RC 逐字节；canonical 211→238/238、定向矩阵 31/31）
- **R36 结果（2026-12-11）**：[arch/86-r36-results.md](arch/86-r36-results.md)（canonical 153/153、stage1 探针 20 项缺口、queue_sim 1.09、fib 0.82、12 基准全部 ≤0.98）
- **R35 结果（2026-12-11）**：[arch/84-r35-results.md](arch/84-r35-results.md)（12 基准全部 <1.01；dict 0.66/sort 0.67/str_build 1.00；fib 0.85；canonical 109/109）
- **R34 结果（2026-12-11）**：[arch/82-r34-results.md](arch/82-r34-results.md)（12 基准全部 ≤Go：nqueens 0.61/fasta 0.95/fannkuch 0.95/binary_trees 1.03；str_build 1.03；canonical 95/95）
- **R33 结果（2026-12-11）**：[arch/80-r33-results.md](arch/80-r33-results.md)（nqueens 0.61、fannkuch 1.00、binary_trees 1.06；canonical 83/83；io e2e 10/10）
- **R32 结果（2026-12-11）**：[arch/78-r32-results.md](arch/78-r32-results.md)（canonical 73/73、启动 −19.4%、fasta/sieve/fib 反超 Go、cache 路径键修复）
- **R33 自举运行期 I/O（2026-12-11）**：[arch/79-r33-ioglue.md](arch/79-r33-ioglue.md)（native open/read/write/ord/chr/sys.argv/str 数据面；io e2e 10/10、auto 10/10、canonical fail-closed 10/10、负例 3/3；lexer.py 首 blocker→ClassDef，缺口量化）
- **R33 退出全局根释放改道 RcDecExit（2026-12-11）**：[arch/79-r33-exit-dec-elide.md](arch/79-r33-exit-dec-elide.md)（修 R27 回滚：借用分析认 RcDecExit；binary_trees Ir −17.4%、墙钟 −8.3%，obj_dispatch 恢复基线）
- **R33 双 IV 对消循环 BCE（2026-12-11）**：[arch/79-r33-dual-iv-bce.md](arch/79-r33-dual-iv-bce.md)（fannkuch swap 循环检查型下标版本化：Ir −19.9%、墙钟 −11.5%、pa/Go 1.05→~1.00）
- **R31 结果（2026-12-11）**：[arch/76-r31-results.md](arch/76-r31-results.md)（canonical 50/50、typecheck 100%、stage1 fixed-point、queue_sim 1.17、binary_trees 1.12）
- **R30 自举 canonical（2026-12-11）**：[arch/74-r30-selfhost.md](arch/74-r30-selfhost.md)（canonical IR+asm 29/29 逐字节、ast 731/731、typecheck 98.6%、e2e 36/36、str_build 1.23、net M>1 spin）
- **R29 自举前端链（2026-12-11）**：[arch/72-r29-selfhost.md](arch/72-r29-selfhost.md)（脱糖 99.3%、typecheck 93.4%、asm 29/29、e2e 15/15、str 下标 O(n²)→O(n)）
- **R28 自举启动（2026-12-11）**：[arch/70-r28-selfhost.md](arch/70-r28-selfhost.md)（pa 词法/语法/asm 原型逐字节对拍；构建规模基座：100k 行 J=8 冷 4.96s、热 0.35s；增量 0.1–1s）
- **R29 自举前端脱糖（2026-12-11）**：[arch/71-r29-desugar.md](arch/71-r29-desugar.md)（pa 重写 desugar：ast 对拍 92.7%→99.3%（725/730），parser/脱糖差异 0；剩 5 个 dataclass 展开属 typecheck）
- **R27 结果（2026-12-10）**：[arch/68-r27-results.md](arch/68-r27-results.md)（fib 0.93 反超 Go、queue_sim 1.37、str_build 1.48、net M≥4 缩放判据；EXIT_DEC_ELIDE 回滚）
- **R26 结果（2026-12-10）**：[arch/67-r26-results.md](arch/67-r26-results.md)（obj_dispatch 0.81、queue_sim 1.51、str_build 1.59、nqueens 1.13）
- **R25 结果（2026-12-10）**：[arch/66-r25-results.md](arch/66-r25-results.md)（fasta 1.01、dict_wordfreq 1.04、queue_sim 归因更正、nqueens R9 遗留 bug）
- **R24 结果（2026-12-10）**：[arch/64-r24-results.md](arch/64-r24-results.md)（None 静默错值修复、binary_trees 1.10、sieve 0.91、fannkuch 1.09、str_build 1.87）
- **R23 结果（2026-12-10）**：[arch/63-r23-results.md](arch/63-r23-results.md)（自举 16/16、nqueens 1.16、fib Ir 反超、str_build 2.04；fannkuch 优化因 RC bug 默认关）
- **R22 结果（2026-12-10）**：[arch/62-r22-results.md](arch/62-r22-results.md)（queue_sim 1.59×、自举 14/16、pin-min 口径、构建 −7%）
- **R21 结果（2026-12-10）**：[arch/60-r21-results.md](arch/60-r21-results.md)（queue_sim 1.76×、nbody SLP −6.17%、M>1 发送聚合、自举 12/16）
- **R22 墙钟口径（2026-12-10）**：[arch/61-r22-benchpin.md](arch/61-r22-benchpin.md)（pin-min 协议进脚本：绑空闲核+提频+15 轮 ABBA+污染重测；12 基准/realistic 可信表）
- **R22 M>1「挂死」根因（2026-12-10）**：[arch/61-r22-mt-hang-rootcause.md](arch/61-r22-mt-hang-rootcause.md)（R21 记录的挂死 = 用例先 join 后 recv 的自身死锁，非运行期缺陷；用例已修）
- **R20 结果（2026-12-10）**：[arch/59-r20-results.md](arch/59-r20-results.md)（stream 发送聚合、queue_sim −27.9%、nbody 奇尾标量、自举 10/16；-g 默认关）
- **R19 结果（2026-12-10）**：[arch/58-r19-results.md](arch/58-r19-results.md)（nqueens 守卫链默认开、nbody sqrt 守卫削减、内联元组池修复、默认 -O2；queue_sim −22.7%、sort_struct −34%）
- **R18 结果（2026-12-10）**：[arch/57-r18-results.md](arch/57-r18-results.md)（GIL 彻底移除、AVX2 4-lane double、常量循环展开；spectral −51.1%、nbody −21.7%）
- **R17 结果（2026-12-10）**：[arch/55-r17-results.md](arch/55-r17-results.md)（UTF-8 码点修复、GIL+spin 修正、nbody sqrtpd、自举 16/16；nbody 实测已快于 Go）
- **R18 常量循环展开（unrollconst，2026-12-10）**：[arch/56-r18-unrollconst.md](arch/56-r18-unrollconst.md)（常量 trip 外层循环全展开 + 仿射基址 coef==0 守卫拆分；nbody Ir −21.7%）
- **R16 结果（2026-12-10）**：[arch/54-r16-results.md](arch/54-r16-results.md)（EXPORT_INFER 根因修复、M>1 spin、签名表、release-o2；net M=8 2.05~2.09×）
- **R15 结果（2026-12-10）**：[arch/53-r15-results.md](arch/53-r15-results.md)（str 内联、net 收包缓冲、块内临时池修复；str_build −15.4%、net stream +14~29%）
- **R14 结果（2026-12-10）**：[arch/51-r14-results.md](arch/51-r14-results.md)（借用分析默认开、join/list-suffix、大页、dataclass v3；obj_dispatch −49%、queue_sim −33%）
- **R13 结果（2026-12-10）**：[arch/50-r13-results.md](arch/50-r13-results.md)（布局 IR 先验、dict 计数融合、4-lane 展开、假值窄化；sieve −27.4%、wordfreq −23.3%、nqueens 墙钟 −15.8%）
- **R12 结果（2026-12-10）**：[arch/49-r12-results.md](arch/49-r12-results.md)（循环旋转、RA 冷块降权、跨步散射、append 堆泛化、None 窄化；nqueens −12.0%、sieve −30.4%）
- **R11 结果（2026-12-10）**：[arch/48-r11-results.md](arch/48-r11-results.md)（append 填充、块布局、slot copy、no-GIL RC、自举审计；sieve −57.9%、collatz −21.1%）
- **R10 结果（2026-12-10）**：[arch/47-r10-results.md](arch/47-r10-results.md)（对齐/立即数/短串快路径、M>1 网络、PCH 评估；sieve −15.4%、wordfreq −11.8%）
- **R9 结果（2026-12-10）**：[arch/46-r9-results.md](arch/46-r9-results.md)（sieve −22.3%、nqueens −5.8%、编译头文件清理）
- **R8 结果（2026-12-10）**：[arch/45-r8-results.md](arch/45-r8-results.md)（整数测试融合/幂除、守卫值缓存、SSO 串快路径；collatz −25.8%、wordfreq −15.1%）
- **R8 整数热点指令选择（2026-12-09）**：[arch/43-r8-testfuse.md](arch/43-r8-testfuse.md)（零值测试融合 + 幂除就地算；collatz Ir 预测 −25.84%，其余 11 例 ±0）
- **R6 结果（2026-12-09）**：[arch/40-r6-results.md](arch/40-r6-results.md)（向量体死值/装载合并 + 守卫减量；nbody Ir −6.54%）
- **R7 nbody 剩余热点（2026-12-09）**：[arch/41-r7-nbody-rest.md](arch/41-r7-nbody-rest.md)（不变量广播死值过滤 + 跨组不交叠证明后的装载合并；nbody Ir −5.58%，asm 探针口径）
- **R6 守卫减量（2026-12-09）**：[arch/39-r6-guard-opt.md](arch/39-r6-guard-opt.md)（守卫端点直算 + 编译期常量比较；nbody Ir −3.20%，其余 11 用例逐字节不变）
- **R5 尾处理设计（2026-12-09）**：[arch/35-r5-tail-fast.md](arch/35-r5-tail-fast.md)；**上界折叠**：[arch/36-r5-vect-hoist.md](arch/36-r5-vect-hoist.md)
- **R4 结果（2026-12-09）**：[arch/34-r4-results.md](arch/34-r4-results.md)（R4b 默认开、nbody 死值判定 −15.6%）
- **R3 向量化回归修复（2026-12-09）**：[arch/33-r3-vector-regression.md](arch/33-r3-vector-regression.md)（浮点 list kind 守卫：spectral Ir −69.8%、nbody −46.6%）
- **优化全开基准（2026-12-09）**：[arch/32-all-opt-bench.md](arch/32-all-opt-bench.md)（11 个 opt-in 开关全开：墙钟表 + 确定性指令数对照）
- **P10 结果（2026-12-09）**：[arch/31-p10-results.md](arch/31-p10-results.md)（R2b 收口、R4b 落地、MIR 第三次判负并回退）
- **P8 结果（2026-12-09）**：[arch/29-p8-results.md](arch/29-p8-results.md)（R2b BCE、R4 评估、MIR P-A2、devirt 守卫）
- **P6 结果（2026-12-09）**：[arch/27-p6-results.md](arch/27-p6-results.md)（devirt 静态特化、P0 三项、R4/R2 原型、MIR 首版判负留档）
- **R2b 默认化评估（2026-12-09）**：[arch/30-bce-default.md](arch/30-bce-default.md)（`PYADAMAS_BCE` 默认开的 12 基准 Ir/墙钟、全闸门 flag-on、向量化丢失与 nqueens 旧版本化回退两处负结论；建议维持 opt-in）
- **R4 默认化评估（2026-12-09）**：[arch/28-inline-strdict-default.md](arch/28-inline-strdict-default.md)（`PYADAMAS_INLINE_STRDICT` 默认开的收益/税、全闸门 flag-on、失败路径、缓存键一次性失效与 R4b 收口建议）
- **P5 结果（2026-12-09）**：[arch/23-p5-results.md](arch/23-p5-results.md)（P0 收尾：内建 getattr/hasattr、unknown 方法调用；p1 遗留 devirt 移植；旧分支结账）
- **P4 结果（2026-12-09）**：[arch/22-p4-results.md](arch/22-p4-results.md)（动态属性补全、S2 两轮 front + mode3 并行、并行默认化评估）
- **P3 结果（2026-12-09）**：[arch/20-p3-results.md](arch/20-p3-results.md)（P0 动态属性派发、S1 重叠流水、S2 全局合并、build.cpp 拆分）
- **P2-C/S1 结果（2026-12-09）**：[arch/19-p2c-s1-results.md](arch/19-p2c-s1-results.md)（S1 判负回退、动态属性静默错值发现、动态属性用例）
- **P2-B 结果（2026-12-09）**：[arch/18-p2b-results.md](arch/18-p2b-results.md)（codegen 并行 −28~33%、S0 审计 PASS、ClassLowerer 抽取）
- **P2-A 结果（2026-12-09）**：[arch/17-p2a-results.md](arch/17-p2a-results.md)（扇入 39、Lowerer 字段 21、codegen 判负回退、并行设计结论）
- **P2-1 Lowerer 拆分计划（2026-12-09）**：[arch/15-lowerer-split-plan.md](arch/15-lowerer-split-plan.md)（6 个候选协作对象、不拆清单、Phase 1 状态分组）
- **P0/P1 收尾（2026-12-09）**：[arch/14-p1-closeout.md](arch/14-p1-closeout.md)（最终数字、交付清单、明确结案项与经验）
- **P2-2 并行设计（2026-12-09）**：[arch/16-parallel-design.md](arch/16-parallel-design.md)（import 的 needs_dict 确定性不动点、函数级 codegen 独立性；spike 实测与施工序列）
- **设计评审（2026-12-08 第二轮）**：[arch/00-overview.md](arch/00-overview.md)（抽象合理度 / 架构优雅度 / 编译复杂度；三份子报告与 P0–P2 迁移序列）
- **性能方向（2026-12-08 三路研讨）**：[perf/00-overview.md](perf/00-overview.md)（消 RC / 消 GC / 消对象 / 确定性的技术全景、三份子报告、P0–P2 路线与立项门槛）
- **语料 / 流程 / 历史**：[daily-corpus.md](daily-corpus.md)（日常语料口径）、
  [iteration-roadmap.md](iteration-roadmap.md)、[optimization-roadmap.md](optimization-roadmap.md)、
  [nightly-roadmap.md](nightly-roadmap.md)、[overnight-plan.md](overnight-plan.md)、
  [strfix-rc-early-return.md](strfix-rc-early-return.md)

## 按角色选读

**只想用它写程序**：language.md → compatibility.md（看哪些写法会被拒）→ README 的用法一节。

**想改编译器**：architecture.md → 你要动的那一层的文档 → development.md 的「扩展 checklist」。

**想看设计取舍**：architecture.md 的「关键取舍」→ ir.md 的「为什么不是 SSA」→ codegen.md 的「为什么不做全局寄存器分配」。

## 术语

文档里反复出现这几个词，先说清楚：

| 术语 | 含义 |
|---|---|
| **槽位（slot）** | 一个局部变量的固定归属：栈帧里的某个偏移，或被提升后占的常驻寄存器。形参也是槽 |
| **提升（promotion）** | 把局部变量从栈槽挪到常驻寄存器：整型/指针用 callee-saved，浮点只在无调用函数里用 `xmm8`–`xmm15` |
| **vreg** | 虚拟寄存器，三地址码里每个中间值一个编号（dump 里写成 `%3`） |
| **降级（lower）** | AST → IR 的过程，把树形结构拍平成基本块 + 线性指令 |
| **机器类** | 后端关心的粗分类：整数类（i64）、浮点类（f64）、指针类 |
| **unknown** | 类型推断失败时的占位类型；任何涉及它的检查都放行 |
| **vtable** | 每个类一张静态方法表，对象头第一个字段指向它；槽号在编译期确定 |
| **RC 头** | 堆对象前面 64 字节的隐藏头（注册表、rc、dtor/release、GC 元数据）；负载指针和字段偏移不变 |
| **临时值栈** | 运行时保存表达式临时堆值的栈，按 mark 在语句 / 循环 / 函数边界清理 |
| **cell** | 被闭包捕获的局部变量的存储，就是一个单元素 `list[T]` |
| **闭包对象** | 函数值的运行时形态：`[code, n_caps, cell…]`；无捕获函数用静态闭包 |
| **GC / 循环收集** | 分代收集（minor trial-deletion + major 标记-清扫），回收 RC 处理不了的环和 unknown 引用；按存活堆大小自适应阈值触发（下限 2MB）；完全标注的程序里字符串/无堆字段实例不进链，容器子节点按静态类型直接标记，纯类型化帧不扫整段栈 |
| **脱糖** | 解析后把 `lambda` 改写成合成嵌套 `def` 再进入类型检查 |
| **字典索引表** | 字典 = 密集 entries（插入顺序）+ int32 开放寻址索引；查找先走 4 字节索引，扩容只重建索引 |
| **切片哨兵** | 缺省切片边界传 `INT64_MIN` 给运行时，由 `slice.indices` 归一化 |
| **基线** | 拿 CPython 标准库当输入跑前端得到的通过率，用来防回归 |

## 文档的维护规则

文档和代码不同步比没有文档更糟。以下改动**必须**同步对应文档，否则视为没做完：

| 改动 | 必须更新 |
|---|---|
| 新增 / 修改 IR 指令、`RtFn`、降级规则 | ir.md（指令表 + 降级规则） |
| 新增 / 修改运行时函数、对象布局 | runtime.md（函数表 + 布局） |
| 改调用约定、栈帧布局、槽位复用策略 | codegen.md |
| 改语言语义、类型规则、拒绝清单 | language.md；影响兼容性的一并更新 compatibility.md |
| 改测试的数量或格式 | development.md 的测试一节、README 的验证表 |
| 完成 roadmap 上的一项 | roadmap.md 更新现状/技术债，CHANGELOG.md 记一条 |

写文档的硬要求：**不确定的数字不要写**，能跑一遍验证的就跑一遍。README 和 compatibility.md 里的每个数字都应该能由文档中给出的命令复现。

## 当前状态

当前状态（对应 CHANGELOG **0.951**）：流水线 `源码 → 词法 → AST → lambda 脱糖 → 类型检查 → IR → x86-64 汇编 → 可执行文件` 已打通。语言面/类型规则见 [language.md](language.md)，标准库覆盖见 [stdlib-gaps.md](stdlib-gaps.md)，逐版本变更见 [CHANGELOG.md](../CHANGELOG.md)。M4 NaN-boxing 基础设施已完成、int-tag 实验模式与默认路径全量对齐但仍 opt-in，见 [nan-boxing-design.md](nan-boxing-design.md) §8。

验证现状（2026-12-07 在 0.951 树上实跑；耗时随机器浮动，不写死）：

| 门 | 命令 | 现状 |
|---|---|---|
| **一键闸门** | `bash tools/checkall.sh --quick --jobs 8` | **全部 PASS**（增量构建 0.09s + 套件 43.88s + difftest 19.00s + check_size 5.23s + win64_target 7.78s + avx512_vect 1.20s + mn_skeleton 4.26s，TOTAL 1:21.44；quick 子集口径：套件 199 / difftest 137） |
| 运行用例（全量） | `PYADAMAS_TEST_JOBS=8 bash tests/run_tests.sh build/lead build/lead/pyadamas` | **658 ran ok / 0 失败**（0.951 修好了 487/488/503、tarfile 组、521、dict/set 相等） |
| 差分对拍 | `bash tools/difftest.sh build/lead/pyadamas` | **584 个用例、1 个差异**：521_stdlib_c 在 -O0/-O2 均 BUILDFAIL（`sorted(key=)` 拒绝 `functools.cmp_to_key` 返回值），两侧同因；其余 0 不一致（并行度 ≤8，见 [testing.md](testing.md)） |
| ctest | `ctest --test-dir build/lead` | **12 项、12 通过**（0.951 修完全部既有失败后 `pyadamas_suite` 也转绿） |
| 体积 | `bash tests/check_size.sh` | **通过**（全仓库无文件超过 1200 行） |
| 内存（**默认不跑**） | 见 [semantics-audit-playbook.md](semantics-audit-playbook.md) §13 | 仅当改动触及 `runtime/` 内存路径或 lowering 所有权时定点跑 |
| 前端基线 | `bash tools/frontend_baseline.sh` | 626 个文件：syntax **626/626**、default **504/626**、old **506/626**、imports **173/626**（2026-12-07；default/old 各比 0.951 少 1，见下）|

> default/old 从 505/507 降到 **504/506** 是 **0.951 有意的语义收紧**：未标注变量不允许在 int 与 float 之间换表示（会静默错值，见 [language.md](language.md)）。新增失败仅 `ctypes/util.py` 一个文件（它先算 float 再覆盖成 int）。

- 用例规模（`ls` 实测，2026-12-06）：`tests/run` 585、`tests/fail` 107、正例 13、`tests/strict` 19、`tests/unsupported` 1、`tests/modules` 57 个目录。
- 当前主线待办（unknown 收敛、GC 并发结账等）见 [next-round-plan.md](next-round-plan.md)；技术债与设计取舍见 [roadmap.md](roadmap.md)；当前主线的实测结论见 [unknown-convergence.md](unknown-convergence.md) 与 [concurrent-cycle-gc-design.md](concurrent-cycle-gc-design.md) §8–9。
- 性能：12 基准 instructions:u 基线在 `tools/perf_baseline.txt`（最后更新于 0.470 末期 HEAD `44ca045`，与当前 HEAD 有既有漂移，判定前先和 `bench/compare/` 对照）；开关结账见 [experiment-switches.md](experiment-switches.md)。

旧口径（0.470 闸门记录、当时语言面清单与 0.158–0.242 里程碑）已归档到 [archive/index-status-0.470.md](archive/index-status-0.470.md)。
- **R74 M4 生产档 RA 移植（2026-12-13）**：[arch/174-r74-m4-ra.md](arch/174-r74-m4-ra.md)（**命门：stage0 默认是命名槽线性扫描，pa 此前只复刻了 PYADAMAS_NO_RA=1 的频次路径**；新增 `selfhost/asm_o2_ra2.py` 段（528 行：`assign_slot_regs_linear`/`build_slot_liveness`/`linear_scan_pool` 整型池+浮点池 + 只读槽别名 `RA_SLOTALIAS` + Optional/联合 vreg 口径修正）；生产档（`PYADAMAS_NO_RA` 未设）pa -O2 asm 与 stage0 同 RA 配置 **565/572 逐字节**（fib/mandelbrot **逐字节相同**；剩 3 例 VECT + 4 例帧记录 owned_unknown，**0 例纯 RA**）；**fib 墙钟 1.237→1.030×、Ir 1.071→1.027×**；**负结论/口径更正：mandelbrot 的 1.68× 是 VECT 不是 RA**（`NO_RA=1` 与 `VECT=0` Ir 只差 11 条：65,855,408 vs 65,855,397；RA 补到逐字节后仍 1.497×），且 stage0 `ra_caller_on` 实际默认关（140 号文档过时）；canonical -O0 **572/572**（674,953 行零变化）、契约 -O2 产物 **572/572 与基线相同 → M4 569/572 不回退**、fixed-point PASS、split/size OK）
