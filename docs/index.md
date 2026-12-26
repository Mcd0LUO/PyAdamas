# PyAdamas 文档

这套文档回答四个问题：**这门语言是什么**、**编译器怎么实现的**、**为什么这么做**、**怎么改它**。

如果你是第一次打开这个仓库，先读根目录的 [README](../README.md)；README 只有门面，细节都在这里。

## 当前主线（先读这三个）

- [bootstrap/README.md](../bootstrap/README.md)：从锁定种子构建本机编译器、缓存/分区自编与 Windows 流程。
- [testing.md](testing.md)：当前原生验收入口、分级命令、报告与并行限制。
- [CONTRIBUTING.md](../CONTRIBUTING.md)：底线、提交流程与风格入口。

代理/贡献者的具体操作约定见 [AGENTS.md](../AGENTS.md)；编译器写法与源码组织见 [src/README.md](../src/README.md)；开发流程与调试见 [development.md](development.md)。

## 当前文档

| 文档 | 回答什么问题 | 主要对应的源码 |
|---|---|---|
| [architecture.md](architecture.md) | 当前编译器怎么分区、怎么拼合、怎么构建验收？历史 C++ 架构在 [archive/architecture-cpp.md](archive/architecture-cpp.md) | `src/` `bootstrap/` `tools/selfhost_manifest.py` |
| [language.md](language.md) | 支持哪些语法？类型规则是什么？语义和 Python 哪里不一样？ | `src/frontend/` `src/typecheck/` |
| [runtime.md](runtime.md) | 编译产物运行时依赖什么？对象在内存里怎么摆？ | `runtime/rt_*.c` |
| [compatibility.md](compatibility.md) | 和 CPython 的差异清单，以及正确性是怎么验证的 | `tests/` |
| [compiler-issues-summary.md](compiler-issues-summary.md) | pya-dogfood 编译器问题汇总：01–16、18–20、22、23 及第三节 3 项限制已修复；其余限制与规避见文末 | `src/` `runtime/` |
| [testing.md](testing.md) | 当前原生验收：分级命令、报告、构建目录与并发限制；C++ 时期旧闸门见 [archive/testing-cpp.md](archive/testing-cpp.md) | `tools/checkall.sh` `bootstrap/gate.py` `tests/` |
| [development.md](development.md) | 当前怎么构建、怎么测、怎么调试、加功能要动哪几处；旧 C++ 说明见 [archive/development-cpp.md](archive/development-cpp.md) | `CMakeLists.txt` `bootstrap/` `tests/` |
| [compiler-structure.md](compiler-structure.md) | 自动生成的编译器结构快照（行数/调用边/重复函数体候选）；由 `tools/architecture.py` 生成 | `src/` |
| [long-term-roadmap.md](long-term-roadmap.md) | 纯 AOT 路线、语义审计与阶段验收 | — |
| [dynamic-representation.md](dynamic-representation.md) | 动态值表示当前实现：8 字节规范单例盒（0.953.0）、`int \| None` 的 `pa_dyn_none()` 表示（#20），以及未迁移的 16 字节方案/容器槽边界 | `runtime/rt_any.c` `runtime/rt_json.c` `src/lower/` |
| [container-boundary.md](container-boundary.md) | 容器边界契约：来源 × 目标 × 操作矩阵，静态/动态别名拒绝、运行期检查、共享/复制与失败后状态 | `src/lower/` `runtime/rt_class.c` |
| [compiler-style-refactor.md](compiler-style-refactor.md) | 编译器写法重构：长函数、编译时间与产物大小的前后对照 | `src/` |
| [semantics-audit-playbook.md](semantics-audit-playbook.md) | 语义审计怎么做：穷举对拍、先查文档、找全同类点位、标准流程 | `tests/` `docs/compatibility.md` |
| [zero-cost-exceptions.md](zero-cost-exceptions.md) | 零开销异常怎么做？LSDA / personality 的实测格式与演进 | `runtime/rt_personality.c` `tests/exc/` `tools/lsda_ref/` |
| [memory-debug.md](memory-debug.md) | 分配器调试开关、canary/guard page 与生成程序 ASan 实战 | `runtime/` `tests/` |
| [targets.md](targets.md) | 目标平台支持矩阵（x86-64 SysV / Win64）：能力、Windows 构建与验证、已知边界 | `runtime/` `src/backend/` |
| [type-narrowing.md](type-narrowing.md) | `T \| None` 窄化支持的模式、已知假阳性与边界 | `src/typecheck/` |
| [static-boundary-contract.md](static-boundary-contract.md) | 静态边界契约、显式 Any 动态车道与 RC/GC 并发总设计（0.868–0.911 记录；动态表示以 [dynamic-representation.md](dynamic-representation.md) 为准） | `src/` `runtime/` |
| [weakref-design.md](weakref-design.md) | weakref 最小切片设计与实现（0.953.0 已落地，见 `stdlib/weakref.py`） | `runtime/` |
| [m3-dynamic-call-plan.md](m3-dynamic-call-plan.md) | 动态方法调用的 lowering 设计 | `src/lower/` |
| [net-lib-design.md](net-lib-design.md) | C 网络库设计与 go 原语兼容 | `runtime/rt_net.c` |
| [vthread-design.md](vthread-design.md) | 虚拟线程（M=1 协作式有栈线程）设计与原型；M>1 见 [mn-concurrency-design.md](mn-concurrency-design.md) | `runtime/rt_vthread.c` `src/lower/vthread.py` |
| [mn-concurrency-design.md](mn-concurrency-design.md) | 真 M:N 并发路线与无 GIL 设计 | `runtime/` |
| [concurrent-cycle-gc-design.md](concurrent-cycle-gc-design.md) | 保留 RC 的并发循环 GC（B 路线）设计 | `runtime/rt_core.c` |
| [gc-concurrent-mark-design.md](gc-concurrent-mark-design.md) | 并发循环 GC 阶段 1：M=1 增量标记与混合写屏障 | `runtime/` |
| [go-concurrent-gc-study.md](go-concurrent-gc-study.md) | Go 式并发 GC 研究（pyadamas 运行时设计输入） | `runtime/` |

## 历史记录

- [archive/README.md](archive/README.md)：已轮转出去的旧文档索引。包含 C++ 编译器时期的测试/开发/架构说明，以及旧路线图、夜间记录、标准库批次、异常/GC/FFI 早期设计与评估记录。
- `docs/arch/`：按轮次编号的设计与验收记录（R90 起为原生自举时期，更早为 C++ 时期）。这些是历史证据，不是当前行为说明；当前行为以本页表格和 [language.md](language.md)、[runtime.md](runtime.md) 为准。
- 变更记录在根目录 [CHANGELOG.md](../CHANGELOG.md)（旧版本归档见 [archive/README.md](archive/README.md)），参与开发的规矩见 [CONTRIBUTING.md](../CONTRIBUTING.md)。

> 2026-12-18：只描述旧 C++ 编译器的实现/工具/优化文档已移除，仍有历史参考价值的旧文档已移入 `docs/archive/`；其文件不再随当前编译器维护。
> 2026-12-19：归档 C++ 时期的 Win64 移植上下文（`archive/win-port-context-cpp.md`）与 `targets.md` 的 0.738–0.842 逐版本记录（`archive/targets-0.738-0.842.md`），`targets.md` 改写为当前状态。
> 2026-12-26：归档 `testing.md` 的逐轮实测与阶段记录（`archive/testing-round-records.md`）和 R144 动态值矩阵审计（`archive/dynamic-values-r144.md`）；当前文档只保留现行命令、契约与当前实测基线。

## 文档的维护规则

- 当前文档（`README.md`、`docs/*.md`）只写当前状态、当前契约与下一步；完成并被新版本覆盖的逐版本记录移到 [archive/](archive/README.md)，归档文件不再修改（更正历史事实时只在文件头加注）。当前文档必须链接到对应归档。
- 改动 IR 指令、运行时函数、语义或调用约定时，同步更新上表对应文档，否则视为没做完。
- 文档里的数字必须实跑并写清口径（文件集、命令、机器）；不要写未经实跑的预估数。
- 相对链接用 `python3 tools/check_docs_links.py` 检查（手动，尚未接入门禁）。
- 引用已移除的 C++ 实现时写 `cpp-final:<仓库相对路径>`（用 `git show cpp-final:<路径>` 查看），不要写当前树中不存在的 `.cpp`/`.h` 路径。
