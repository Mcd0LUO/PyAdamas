# 架构

PyAdamas 编译器自身用 PyAdamas 编写，源码是 `src/` 下按清单拼合的 `.py` 分片，由固定种子经 [bootstrap/README.md](../bootstrap/README.md) 构建。原 C++ 编译器实现已归档到 [archive/architecture-cpp.md](archive/architecture-cpp.md)（git 引用 `cpp-final`）。

一句话：**前端、类型检查、降级、优化、后端、驱动按职责分区，全部编译进同一个自举命名空间；分段源码的拼合顺序由清单唯一决定。**

## 流水线

```
source.py
   │  src/frontend/   词法、语法、脱糖（lexer/parser/atom/desugar/class_desugar）
   ▼
AST
   │  src/typecheck/  类型检查、推断、窄化与接口规则
   ▼
AST + 类型/布局事实
   │  src/lower/      AST → IR（模块、类、导入、生成器/异步、内置调用）
   ▼
IRModule（src/ir/）+ 优化遍（src/opt/，入口与顺序在 registry.py / pipe.py）
   │  src/backend/    x86-64 汇编生成、寄存器分配与 ABI 适配
   ▼
GNU as 汇编
   │  src/driver/ + cc + runtime/rt.o
   ▼
可执行文件
```

完整命令由 `src/driver/` 提供（`build`、`run`、`asm`、`check`、`deps`、`build-batch`）。编译产物依赖 `runtime/` 的 C11 运行期（RC/GC、异常、容器、系统与并发），标准库在 `stdlib/`，自举与验收脚本在 `bootstrap/` 和 `tools/`。

## 源码组织

- **物理分片不是独立模块。** `src/` 当前 188 个 `.py` 分片，由 [tools/selfhost_manifest.py](../tools/selfhost_manifest.py) 按显式清单拼成一个命名空间后再编译；相邻分片可能跨越函数或类体，不能单独 import。物理名与拼合逻辑 ID 的映射在 [tools/compiler_layout.py](../tools/compiler_layout.py)。
- **1200 行硬限。** [tests/check_size.sh](../tests/check_size.sh) 校验 `src/**/*.py` 清单覆盖完整、每文件不超过 1200 行，并运行 [tools/selfhost_split_check.py](../tools/selfhost_split_check.py) 校验 R43 拆分契约（段头标记、顺序、剥头逆变换逐字节等价）。`R43-SPLIT-HEADER`/`R39-SPLIT-HEADER` 被工具精确匹配，属于契约而非普通注释。
- **分区职责。** `frontend/`（8 文件）、`typecheck/`（5）、`lower/`（80）、`ir/`（14）、`opt/`（28）、`backend/`（37）、`driver/`（10）、`shared/`（6）——截至 2026-12-26 的文件分布；`lower` 占编译器源码四成以上。职责命名与新增分片的写法约定见 [src/README.md](../src/README.md)。
- **自举兼容。** `src/` 源码必须能被仓库种子和新编译器同时编译；`bootstrap/build.py` 按默认分区自编 22 个单元，串行 L5 路径保留用于固定点和对照，详见 [bootstrap/README.md](../bootstrap/README.md)。

## 阶段边界与现状

设计上的职责顺序是 `frontend → typecheck → ir / lower → opt → backend → driver`，但这是职责分区，**不是文件系统的 import 隔离**：

- 当前拼合后的源码共享一个命名空间，没有 Python import 层检查；
- 直接调用图确实存在跨阶段调用（例如 `lower → backend/driver`、`opt → backend/lower`）。当前快照由 `python3 tools/architecture.py` 生成到 [compiler-structure.md](compiler-structure.md)，其中列出各目录行数、调用边与重复函数体候选。移动跨阶段 helper 前先看该图，不要假设“没有反向调用”。
- 边界与上下文契约按主题记在 `docs/arch/`：编译器边界见 [R104](arch/208-r104-compiler-contracts.md)，构建/文件生命周期见 [R105](arch/209-r105-compilation-context.md)，降级事实归属见 [R106](arch/210-r106-lowering-facts.md)，后端类型查询见 [R107](arch/211-r107-target-types.md)，输出计划与发射状态见 [R108](arch/212-r108-output-plan.md)，优化器工作区见 [R109](arch/213-r109-optimizer-workspaces.md)。`src/README.md` 与这些记录同步维护。

## 运行期与标准库

- `runtime/` 是 C11 运行期，按主题拆成 `rt_*.c`（RC/GC、容器、字符串、异常、并发、文件/网络、JSON、内建模块等）和共享内部头 `rt_internal.h`；Linux 的源列表在 `CMakeLists.txt` 的 `PYADAMAS_RT_PARTS`，Windows 另有 `rt_win*` 文件。
- `stdlib/` 提供内置的 `.py` 标准库与 `sigs/*.pysig` 声明式签名。C 运行期与标准库的接口、内存布局和异常约定在 `runtime/` 实现与对应设计文档中定义。

## 构建与验收

1. `bash bootstrap/bootstrap.sh` 用锁定的种子构建本机 `build/native/pyadamas`；后续 `cmake --build build/native` 做增量重建。
2. `bash tools/checkall.sh --dev` 只构建；`--micro`/`--case` 做快速行为验证；裸 `--merge` 做一次冷自编加 `REQUIRED+EXTRA` 核心双档语料（当前 216 例）和完整规范对照；`--release` 做两条独立三代冷固定点与完整双档语料。
3. 当前闸门选项、报告和限制见 [testing.md](testing.md)；开发流程、调试与代码风格见 [development.md](development.md)。

## 关键取舍

- **不生成 C，直接出 x86-64 汇编**：异常、自定义调用约定和对象布局不受 C 抽象限制，代价是栈帧、寄存器分配和符号约定都要自己维护。
- **前端宽、后端严**：类型检查对推断不出的代码退化为 `unknown` 并放行；真正做不了的形态留到降级或代码生成阶段拒绝，避免误杀真实代码。
- **IR 自带类型**：后端不回头查 AST/类型检查器；跨阶段需要保留的数据放在明确的 IR 模块事实中，而不是隐式全局状态。

历史 C++ 架构、数据所有权和旧阶段契约见 [archive/architecture-cpp.md](archive/architecture-cpp.md)。
