# R145 表示决策：统一动态标签与显式所有权

> 决策日期：2026-12-16。输入是 [R144 动态值矩阵审计](dynamic-values.md)；状态：**已决定，尚未实现**。
> R144 的 `PYADAMAS_RC_ANYINT` 是局部修复，不是本决策的完成态。

## 1. 问题

R144 的矩阵证明，单靠"在需要时加一个盒"无法同时满足身份、相等、真值、哈希、算术和所有权：

- 裸 `None`、`False`、`0` 在 `object`/`unknown` 域基础表示相同（见审计第 4.1 节）；
- 整数盒在 `dict[object]`/`set[object]` 被规范化为裸 0 后与 `None` 合并（审计第 4.2 节）；
- `unknown` → 静态 `int`/`bool` 的隐式转换不拆盒，泄漏堆指针（审计第 4.3 节）；
- 闭包捕获/默认值里的字面量 0 仍无法与 `None` 区分（审计第 4.5 节）；
- `str`、`repr`、哈希、JSON、索引、RC 各自维护一份"这是不是一个整数盒"的判断，`json.len` 的遗漏就是这种重复的直接后果。

这些不是可以在单个消费者上补齐的 bug，而是"动态值没有统一标签和所有权"这一表示问题的表现。R145 必须先定表示，再改生产者和消费者。

## 2. 决策

**采用 16 字节的显式标签联合（tagged union）作为类型擦除边界上的统一动态值表示**，由标签决定所有权。

```c
typedef struct PaDynamic {
    uint32_t tag;     /* 低 8 位为种类；高位保留给所有权/来源标记 */
    uint64_t payload; /* int64 位模式、double 位模式、对象偏移或小整数 */
    uint32_t reserved;
} PaDynamic;          /* 16 字节，按 8 字节对齐 */
```

标签至少区分：`NONE`、`BOOL_FALSE`、`BOOL_TRUE`、`INT64`、`FLOAT64`、`STR`、`BIGINT`、`LIST`、`DICT`、`SET`、`TUPLE`、`CLOSURE`、`INSTANCE`、`JSON_NULL`、`JSON_BOOL`、`OPAQUE`。`int64` 和 `double` 的 64 位全都放在 `payload`，不再依赖位模式探针或特殊 NaN 区间。`NONE`、`BOOL`、`INT64`、`FLOAT64` 是内联标签，**不拥有堆内存**；`big`、`str` 和所有容器/实例/闭包是 `HEAP` 标签，动态值拥有其引用。

单点实现：新建头文件 `runtime/pa_dyn.h`（或并入 `rt_internal.h` 的公开段）定义 `PaDynamic` 构造、标签判定、`pa_dyn_retain`、`pa_dyn_release`、`pa_dyn_move` 和静态/动态编解码入口；编译器降级、AOT 代码、JSON、容器、闭包、字段和诊断都必须调用同一套入口。生产者/消费者不得再直接检查 `PyAdamasRc.kind` 来猜动态种类。真正的 `big` 仍可保留现有 `PYADAMAS_RC_BIGINT` 对象，但动态层只通过 `BIGINT` 标签持有它。

### 2.1 边界与静态值

- 静态 `int`/`bool`/`float` 局部变量和形参保持机器字；进入动态槽（`object`/`unknown` 形参、返回值、动态容器、动态字段、`*args`/`**kwargs` 的动态项）时，由调用点/降级点生成 `PaDynamic`。
- 静态 `int`/`bool` 从动态值接收时必须先解标签；不兼容的标签抛 `TypeError`，不得把盒指针当整数。R144 审计第 4.3 节的泄漏路径在 R145 必须消失。
- 闭包捕获和默认值在构造闭包时按静态类型编码；字面量 0 也生成 `INT64` 标签，`None` 生成 `NONE`，因此 `is None` 不再取决于它经过了几条路径。

### 2.2 容器

**所有容器的元素/键槽改为 `PaDynamic`**（list/tuple 元素、dict 键和值、set 元素），不保留"静态容器按裸元素存、被当作动态容器时零拷贝重解释"的路径。这是本决策的关键取舍：

- 现有 8 字节容器槽与 16 字节 `PaDynamic` 不兼容，因此必须改变槽宽；不能只改动态容器，否则就会重现 0.950 的"`list[int]` 被当 `list[unknown]` 传入后裸 int 被误读"（见 [nan-boxing-design.md](nan-boxing-design.md) 的 0.950 节）。
- 静态访问器（`pa_list_get_i64` 等）仍保留快速路径：先验证标签，再取 `payload`，`int64` 算术继续按项目规则回绕；慢路径经 `PaDynamic` 解标签。
- 所有元素写入经过同一编码入口，因此 `list[int]` 的写入也产生 `INT64` 标签。类型检查已经知道元素类型时，标签是冗余信息，但它保证容器对象一旦进入 `unknown` 域，内容不需要任何重解释或复制。这避免了边界拷贝带来的别名语义变化（CPython 中同一 list 被两个视图共享；拷贝会破坏这一点）。
- 代价是容器内存和拷贝带宽上升、静态容器热路径多一次标签校验；按路线图，R145 的性能工作暂停，先以正确性为目标。是否在后续阶段为"从不逃逸到动态域"的容器保留裸布局，必须作为单独优化重新评估，不得在本决策实现时偷偷保留两条表示。

### 2.3 所有权

- 标签决定所有权，而不是变量的静态类型或调用点约定：内联标量标签不拥有；`HEAP` 标签拥有一个引用。
- 复制动态值（放入列表、返回、赋值给动态字段）用 `pa_dyn_retain`；移动（从函数返回所有权、存储到容器）用 `pa_dyn_move`；离开作用域用 `pa_dyn_release`。容器析构释放其所有拥有引用的元素/键，`NONE` 和整数标签不产生堆操作。
- 生产者负责产生带正确标签的值；消费者只按标签解释。`CPYFLOAT`、`JSONNULL`、`JSONBOOL`、`ANYINT` 等旧盒在迁移期作为 `PaDynamic` 的 `OPAQUE`/对应原生标签的兼容来源，新生产者不再创建它们。
- `dict[object]`/`set[object]` 中 `INT64` 0 与 `NONE` 是两个不同键；`dict[int, str]` 仍可按元素类型快速路径处理，但不得把标签丢掉后再写入无标签容器。`json.len` 等辅助函数统一由 `PaDynamic` 分派，不再各自探测 RC kind。

### 2.4 ABI、旧产物与缓存

1. 在编译器/运行期共享头中定义 `PYADAMAS_DYNAMIC_ABI`（从 1 开始）；`PaDynamic` 布局、标签值、调用约定或所有权的任何变化都递增它。函数签名中凡是出现 `object`/`unknown`、动态容器或动态闭包编码的接口，都在跨模块接口里记录该 ABI 号；模块链接时 ABI 不匹配必须报错，不能静默链接。
2. 模块缓存：`src/driver/mod.py` 的 `cli_mod_compile` 目前以 `cli_compiler_stamp()`（可执行文件大小/mtime/版本）、源路径、优化档、标签开关、相关 `PYADAMAS_*` 环境变量和源文本哈希组成键，**没有单独的动态表示 ABI 号**。实现时把 `PYADAMAS_DYNAMIC_ABI`（以及 `PaDynamic` 的尺寸/标签表版本）加进该键，并核查 `progcache` 同样失效；旧 `.mod.o`、旧模块缓存和旧程序缓存必须以新键未命中方式失效，或由清理脚本显式删除。验收时用旧缓存目录对照：在旧产物、旧 ABI 与当前运行期混用的情况下必须拒绝或失效，不能产生错误结果。
3. 跨模块 ABI/接口坐标属于包管理 P0-b 的范围，按 AGENTS 第 0 节排最后；这里只要求**表示 ABI** 先于模块接口稳定并进入缓存键，不提前实现包坐标。

## 3. 被否决的方案

| 方案 | 结论 | 理由 |
|---|---|---|
| 继续增加零散的特殊盒（本轮再做一个 BOXBOOL/BOXSTR） | **否决** | ANYINT、JSONNULL/JSONBOOL、CPYFLOAT 已经证明每加一个种类，就要在每个消费者和每个外层（容器、键、JSON、RC、诊断）里同步一次；无法保证 `is None`/`isinstance`/哈希/所有权在所有边界一致 |
| 8 字节 NaN-boxing | **否决（本阶段）** | 现有 [nan-boxing-design.md](nan-boxing-design.md) 的 int-tag 实验在 640/647 时仍净负性能，且 `0.950` 的 float-raw 被"静态 `list[int]` 零拷贝当 `list[unknown]` 用"阻塞；8 字节无法在保留 64 位 `int64` 的同时无装箱表达所有整数，若要为超过 48 位的整数装箱会与项目 int64 回绕语义和 RC 规则冲突。要重新启用必须先给出容器元素编码语义的独立决策，不能作为 R145 的默认方案 |
| 边界处逐元素复制转换 | **否决** | 共享同一容器的两个视图在 CPython 中看到彼此的修改；复制会改变别名/原地修改语义，是语义级改动而不是编码优化 |
| 保留静态容器裸槽 + 动态视图描述符 | **否决（本阶段）** | 需要给每个容器对象携带布局描述和同步规则，复杂度不低于统一 16 字节槽；且任何遗漏的路径都会重复 R144 的"裸 int 被误读"。本阶段不把它作为过渡期双表示 |

## 4. 迁移阶段（每阶段都可独立验收和回退）

| 阶段 | 内容 | 退出条件 |
|---|---|---|
| P0 记录与失败样本 | 本决策、矩阵、旧盒清单（`ANYINT`/`JSONNULL`/`JSONBOOL`/`CPYFLOAT`/`BIGINT`）和全量 848 例基线 | 文档和现有 848 例、ASan 全量、单代自举保持通过 |
| P1 统一 codec 与双解码 | 新增 `PaDynamic`/`pa_dyn_*`；旧 8 字节 producer 产生的值由动态入口按旧规则解码，旧消费者仍能读旧表示；不改容器布局 | 新 codec 单元测试 + 矩阵探针；普通/ASan 全量通过；旧产物仍可运行 |
| P2 动态 ABI 边界切换 | 函数 `object` 参数/返回值、动态字段、动态索引、JSON、闭包捕获/默认值改为 `PaDynamic`；调用点编码，静态局部保持机器字；模块接口带 `PYADAMAS_DYNAMIC_ABI` | 矩阵中 None/False/0/0.0/-0.0/空串/big/NaN 的身份、类型、算术、哈希在各边界正确；`unknown→int/bool` 无泄漏；O0/O2 与 standalone 一致；旧缓存失效验证通过 |
| P3 容器槽 16 字节化 | list/tuple/dict/set 槽改成 `PaDynamic`；动态键域不再需要"规范化盒键"；`dict[object]`/`set[object]` 区分 0 与 None；JSON 动态容器共用 | R144 审计的第 4.1–4.3 节全部关闭；`json.len`、打印、哈希、sorted、dict/set 由统一分派；全量 ASan/LSan 与单代自举通过 |
| P4 删除旧盒与特判 | 移除 `ANYINT`、JSON 盒、CPYFLOAT 特判；保留 BIGINT 对象但由 `BIGINT` 标签持有；删除逐文件的 kind 探针 | 没有重复的 `PYADAMAS_RC_ANYINT`/JSONNULL/JSONBOOL 分派；接口 ABI 再递增一次；缓存全部以新键重建 |
| P5 验收与结账 | 动态值矩阵、模块边界（本地导入可用后）、普通/ASan、O0/O2、门禁和自举 | 见第 5 节；否则回退到上一阶段，不保留双表示 |

迁移期间旧盒只是**入口兼容**，不是长期双轨：任何新逻辑都必须走 `PaDynamic`，旧盒只能作为解码输入。P4 后不再接受旧盒。

## 5. 验收标准

1. **动态矩阵**：`None`、`False`、`True`、`0`、`1`、`0.0`、`-0.0`、空串、普通串、`2.5`、big、NaN、±inf 经局部、参数、返回、闭包捕获、闭包默认值、类字段、list/tuple/dict/set 值、dict/set 键、JSON 动态路径和模块全局槽；逐格记录身份、相等、真值、`isinstance`、哈希、算术、打印、异常类别；结果与 CPython 语义（在项目已声明的设计差异内）一致，且不再有裸 0/None 的隐式合并。
2. **容器**：`dict[object]`/`set[object]` 中 `0`、`False`、`None` 按标签区分；`dict[int, str]` 写入不再出现双键/悬空键；元素修改经静态视图和动态视图可见；`alias` 行为与 CPython 一致；`sorted` 和哈希在混合/同值异型键上一致。
3. **转换**：`unknown`→静态 `int`/`bool` 对 `INT64`/`BOOL` 正确解标签，对其它标签抛 `TypeError`；不得再打印堆指针（R144 审计第 4.3 节）。
4. **边界**：内置/原生模块路径（`import json`）和本地模块（`import helper`）在支持后分别验证；模块接口带 `PYADAMAS_DYNAMIC_ABI`；旧 `.mod.o`/progcache 在 ABI 变化后不命中或明确拒绝。
5. **执行路径**：普通构建、带标签/动态路径、独立包（`tools/selfhost_standalone.py`）结果一致；`-O0`/`-O2`；全量 `tests/run` 848 例；ASan/LSan（全量和定向）；门禁 `--merge` 单代无缝自举 19 单元。
6. **所有权**：低 GC 阈值（`PYADAMAS_GC_THRESHOLD_MB=1`）下重复 retain/release 无泄漏、无重复析构；容器删除/重插、函数返回、闭包捕获和异常展开路径均可重复；ASan/LSan 无报告。
7. **回归保护**：R144 的 `tests/run/dynamic_integer_boxes.py`、R142 的迭代器默认值与空值用例、R143 的重入/生成器用例保持通过；审计第 4.6 节的双闭包 tuple SIGSEGV 继续保留最小复现，直到单独修复。

## 6. 本轮不做

- 不实现统一表示，不改容器槽宽，不改生产者和消费者；R144 的 ANYINT 保持现状。
- 不修 `dict[object]` 的 None/整数合并、`unknown→静态 int/bool` 泄漏、闭包字面量 0、模块导入、双闭包 tuple SIGSEGV；这些在 [审计第 4 节](dynamic-values.md) 有最小复现。
- 不重开性能测量或 NaN-boxing 实验；需要性能数据时等表示落地并稳定后再单独评估。
- 不改包管理 P0-b、`pya-lsp`、原始基准和发布目录。
