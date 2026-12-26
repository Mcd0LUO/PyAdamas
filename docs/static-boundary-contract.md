# 静态边界契约与动态车道（0.868 起的总设计）

> **状态说明（2026-12-19）**：本文是 0.868–0.911 期间的总设计记录，M1–M4 的部分计划已被后续实现替代或否决；动态值的当前实现是 **8 字节动态域规范单例盒（0.953.0）**（`None`/`bool` 规范单例，整数裸字；[dynamic-representation.md](dynamic-representation.md)），16 字节 `PaDynamic`、容器槽宽与跨模块 ABI 迁移未实施；**NaN-boxing 方案已否决**（见该文）；路线图与验收口径以 [long-term-roadmap.md](long-term-roadmap.md) 为准；R144 历史矩阵见 [archive/dynamic-values-r144.md](archive/dynamic-values-r144.md)。

> 0.859–0.866 的跨模块 bug（窄化只在模块内、ABI 不一致、容器元素 unknown、回调 float 错值）
> 不是彼此独立的缺陷，而是同一组架构缺口：**分离编译 + 单模块推断 + 非统一 unknown 表示**。
> 本文是收敛方案：静态边界契约（Go 式信息完整）+ 显式 Any 动态车道（Java/C# invokedynamic 式
> 调用点缓存）+ 统一表示；同时给出 RC/GC 到去 GIL、减少 RC 的路线与测试体系策略。
>
> 兼容性：**没有兼容包袱**，测试语料可重写、可删除；旧接口/旧缓存允许失效。

## 1. 总原则

1. **不允许隐式 unknown 跨边界**。信息不完整只有两种合法结果：补类型（标注/推断/whole-program）
   走静态车道；显式 `Any` 走动态车道。
2. **静态车道零兜底**：完整签名 + 固定 ABI + 静态 vcall；不再有「猜一个 ABI」「按位传 float 再
   用标志解释」的路径。
3. **动态车道是一等机制，不是补丁**：所有 `Any` 调用点共用一个通用的「运行期按名字解析 +
   inline cache」通道；不为某种形状单独发明协议。
4. **表示层服务语义**：`Any` 值必须有唯一确定的表示（M4 用 NaN-boxing；此前临时沿用 CPYFLOAT
   装箱，但只允许出现在 `Any` 域）。
5. **正确性 > 语义 > 性能**；每步都可回退、都有回归用例、都进闸门。

## 2. 分层模型

| 层 | 触发条件 | 实现 | 性能 |
|---|---|---|---|
| 静态快路径 | 类型完整（标注/推断收敛） | 现有 ABI + vcall / 直调 | 最快 |
| 显式 Any（动态车道） | 用户写 `Any` | 名字表 + 运行期解析 + 单态 inline cache | 稳态接近静态 |
| 编译错误 | 隐式 unknown 且没有 Any | 可执行诊断（加标注或标 Any） | — |

## 3. M1：契约核心（0.868 已落地骨架）

- `PYADAMAS_STRICT_CONTRACT=1` 时检查模块导出面：模块级函数/全局、类的方法与字段；
  `unknown`（含容器/联合里的 unknown 成员、未收敛返回类型）→ 报错：
  `契约：导出函数 'f' 的形参 'x' 类型未知（请加标注…）`；
- 默认关（等语料标注完成再默认打开）；`tests/fail/contract_untyped_export.py` 为负例，
  `tests/run/contract_typed_ok.py` 为正例；
- 下一步：删除调用点单态回填（0.864 只冻结了导入签名，M1 把它改成「缺信息=报错」），
  并把契约检查接到 build 依赖模块与 `--imports` 全链路。

## 4. M2：显式 Any 语义

- 语法：`x: Any`（类型检查器里已有 `ann_unknown` 语义，用于 argparse 之类 API）；
- Any 允许：传参、存容器、打印、比较、`isinstance` 窄化；
- Any **禁止**直接成员访问/下标/算术（除非运行期操作已实现且安全）→ 必须窄化或显式接受动态
  车道（M3 的调用点）；
- 隐式 unknown 的来源逐个封掉：未标注形参、容器元素、返回值、回调参数；
- 迁移策略：先用 `PYADAMAS_STRICT_CONTRACT` 把 stdlib/测试语料扫一遍，按诊断清单批量改。

## 5. M3：动态车道（名字表 + 调用点 inline cache）

### 5.1 元数据

- codegen 为每个类生成 `name → slot` 静态表（类元数据新增一项，不改变现有 10 字布局的偏移：
  放在 vtable 之后的独立表，或作为第 11 字的前置指针，实现时二选一并写进 docs/codegen.md）；
- 启动时把 vtable → 类描述符注册到运行期哈希表；
- 导入类 mirror 同样生成名字表（接口里方法名/slot 已有）。

### 5.2 调用协议

- `pa_dyn_resolve(obj, name)`：instance → vtable → 类描述符 → name→slot → 实现指针；
- 调用点：内联缓存 `{class_id, fn}`；命中直接调用（单态，稳态无查找）；未命中解析并回填，
  多态场景升级为 2–4 路 inline cache / 哈希回退；
- 参数/返回：复用统一调用约定；`Any` 域的 float 由表示层保证无歧义（M4 NaN-boxing 后连装箱
  都不需要）；
- 动态属性读写同理（attribute cache），可后置。

### 5.3 验收

- `first = xs[0]; first.get()`（0.866 场景）在 `xs: Any` 下可编译、可运行、结果正确；
- inline cache 命中率与稳态开销进 `tools/quickbench.sh` 基线；
- 与静态路径的对比：同一程序分别用标注/Any 写，语义逐字节一致。

## 6. M4：函数类型与 whole-program / NaN-boxing

- 函数类型语法：`f: Callable[[float, float], float]`（0.910）与等价的箭头语法
  `f: func(float, float) -> float`（0.911，可嵌套 `list[func(int) -> int]`）；lambda/函数字面量按
  期望类型做参数推断（实参位置、标注初始值、`return lambda`、容器字面量，0.911 完成）；
- `--whole-program`：所有可达模块合成一个编译单元，全局推断 + 调用点单态化，给未标注参数
  自动补出具体类型（减少写 Any 的压力）；release 仍可分离编译；
- NaN-boxing：`Any` 域用单一 64 位表示（int/float/bool/None 内联，堆指针带 tag），删除
  CPYFLOAT 装箱、TLS 标志协议与解盒探针；
- 验收：回调密集基准（numpy `_map2` 形状）Any 路径分配为 0，静态路径性能不回退。

## 7. RC/GC 到去 GIL（per-M 隔离堆）

### 7.1 现状（0.865 量测）

- vthread 钉 M、per-M run queue、codegen 引用的 per-M 全局已 TLS 化；
- `PYADAMAS_VT_STATS=1` 实测：mn 语料 crossM=0（普通容器/字符串不跨 M），跨 M 只在
  channel/vthread 句柄与模块级共享对象；
- GIL 下 CPU-bound 不随 M 扩展（iso_ms 70/79/80/72），这是 P2 要消除的部分。

### 7.2 目标结构

- **per-M 堆**：RC 链、GC 记账、池、索引按 M 一份（TLS/thread_local）；
- **heap-id**：RC 头已有 `pad` 字段（0.865 用作 owner），可扩展为 heap-id；共享对象
  （channel/vthread 句柄/模块全局对象）放**共享堆**，跨 M RC 操作用原子或 GIL 下切换；
- **GC 状态下沉**：`young_buf/old_bytes/gc_incr_*/leaf_page_tab/rc_page_tab/gc_work_buf` 进
  `PaHeap`；每 M 局部收集，不停其它 M；
- **去 GIL**：per-M 根表 + 局部收集完成后，用户代码段不再持全局锁；只保留共享堆/句柄操作的
  细粒度锁或原子。
- 验收：`tools/mn_cpu_scaling.sh` 的 iso_ms 随 M 近似线性下降（M=8 接近 1/8），mn 语料
  全绿 + ASan 全量。

## 8. 减少 RC + 混合 GC

- **可消除的 RC**：借用检查（已有 borrow_opt）、函数参数/返回的 move 语义、逃逸分析（局部对象
  不计数）、编译期已知独占的对象省 inc/dec；
- **混合可调 GC 策略**：RC 管无环 + 分代/增量/惰性组合：
  `PYADAMAS_GC_STRATEGY=rc|rc+gen|rc+gen+incr|lazy` 之类开关（具体命名实现时定）；
  小对象走 per-M 池 + 分代；大对象/长寿命走 mark-sweep 区间；
- 度量：`--perf` 指令数、`PYADAMAS_VT_STATS` 分配/释放比、GC 暂停时间；
- 原则：先量化再换策略，任何策略变更都要有 A/B 数字。

## 9. 测试体系策略（0.867 起步）

- `--quick` 只跑 `tests/gate/quick.list`（run 子集）+ 全部 fail/strict/modules；`--full` 全量；
- `tools/test_audit.sh` 找近重复/未覆盖；**允许删除、合并、重写用例**——目标是语义覆盖而不是
  历史条数；
- 新功能/新修 bug：正例进 quick（或 pattern），负例进 fail/strict；跨模块矩阵单独维护
  （`tests/modules/` 扩充：参数/返回/回调/容器/继承/float/unknown 形状组合）。

## 10. 实施顺序（里程碑）

1. M1 契约骨架（已起步）：契约检查 opt-in、build/check 全链路、删调用点回填（改为报错）；
2. M2 Any 语法与规则；用契约模式扫描 stdlib/测试语料并批量标注，契约默认打开；
3. M3 名字表 + 动态解析 + inline cache；0.866 场景转绿；
4. 里程碑 R：per-M 堆 + GC 状态下沉 + 去 GIL（P2 主线），iso_ms 验收；
5. M4 函数类型/期望推断/whole-program/NaN-boxing（与 R 可并行）；
6. RC 削减 + 混合 GC 策略（在 R 之后，按度量推进）；
7. 测试语料按 audit 结果持续精简；quick 保持 ≤60s。

## 11. 风险与回退

- 契约默认打开会大面积报错：分阶段（opt-in → stdlib 达标 → 默认）；
- per-M 堆跨 M 引用：heap-id + 共享堆白名单 + 运行期检测（`PYADAMAS_VT_STATS`）；
- inline cache 代码体积/抖动：先单态，多态回退哈希；
- NaN-boxing 改动面大：独立分支验证，静态路径性能必须不回退。

### M1b / M2 起步（0.869）

- **M1b：严格契约模式关闭调用点单态回填**。`PYADAMAS_STRICT_CONTRACT=1` 下，未标注形参不再按调用点
  回填 ABI（0.864 的「导入签名冻结」扩展到本模块）；缺信息一律由契约检查报错。顺带修了
  `p.ty == null` 在非回填路径上的空指针（此前被回填掩盖）。
- **依赖模块契约检查**：默认只查入口模块；迁移期用 `PYADAMAS_STRICT_CONTRACT_DEPS=1` 打开依赖/
  stdlib 的契约扫描（现在会让 stdlib/typing.py 等未标注代码报错，这是迁移清单）。
- **M2 起步：显式 `Any`**。参数 `x: Any` 已按 `ann_unknown` 放行（原用于 argparse 之类的语义）；
  新增 `-> Any` 返回标记 `ret_ann_unknown`，契约检查放行——显式动态值合法，隐式 unknown 仍报错。
- 用例：`tests/fail/contract_backfill_disabled.py`（strict 下回填关闭 → 报错）、
  `tests/run/any_annotation_ok.py`（Any 参数/返回在 strict 下通过）。

## 0.870 更新：边界收敛与迁移进度

- **入口豁免**：契约只约束库模块导出面；入口程序默认不查（迁移期 `PYADAMAS_STRICT_CONTRACT_ENTRY=1`
  可强开）。`build` 用 `!u.is_entry`，`check` 默认豁免。
- **豁免规则**（避免把「转发/实现细节」当接口）：import 绑定名跳过（契约由定义模块负责）；
  `self.x` 推断出来的隐式字段跳过；未标注但推断收敛的字段仍按收敛类型检查。
- **显式动态递归判定**：注解任意位置出现 `Any`/`object`/`unknown` → 显式动态，放行
  （`dict[object,int]`、`Generator[unknown]`、`Value | Any` 等）。
- 迁移进度（2026-11-30，`tools/contract_scan.sh --deps`）：
  - `tests/modules`：**55/55 契约通过**（1 个 `check --imports` 非契约 artifact）；
  - `tests/run`：**557/624 通过**，62 个契约失败集中在 stdlib（typing 63 处、abc、itertools、
    functools、copy、argparse…）与少数用未标注库的用例 —— 这是 M2 的批次清单；
  - 下一步：按「stdlib 批次 → run 语料批次」清，清完再把契约默认打开（保留 `=0` 逃生门）。

### M2 迁移进度（0.871）

- 显式动态判定收紧到「整条注解是裸容器」；`list[str]` 保持具体类型（修回 f56 回归）。
- stdlib 0 契约错误；module 用例 0 契约失败；run 批 608/624（余 11 个 helper 库待清）。
- 迁移完成后契约默认打开，再进入 M3 动态车道。

### 契约默认打开（0.872）

- 项目库模块默认检查；`=0` 关闭；stdlib/CPython 依赖默认豁免（DEPS 迁移开关）。
- `=1` 严格模式 = 关闭调用点回填；默认模式暂时保留回填（等空路径清完再合并）。
- 语料 622/624、0 契约失败；dunder 形参豁免。

### M3 第一步完成（0.873）

- 类元数据名字表 + 模块注册表 + 运行期 MRO 解析（`pa_dyn_lookup`/`pa_dyn_lookup_slot`）；
- 单元测试 `pyadamas_dyn_meta`；e2e 注册验证（PYADAMAS_DEBUG_DYN=1）。
- 下一步：调用点 inline cache（单态缓存 + 多态回退）与 unknown 接收者方法调用的 lowering。

### M3 中间层（0.874）

- 单态 inline cache（`pa_dyn_slot_cached`/`pa_dyn_fn_cached`）+ ctest 覆盖；
- 动态调用 lowering 设计定稿：`DynResolveSite` + 统一调用约定 + per-method 动态入口包装器 +
  名字表可调用性标记（argc/float → 运行期 TypeError）。见 docs/m3-dynamic-call-plan.md。

### M3 第二步完成（0.875）

- unknown/联合接收者方法调用走动态车道：`pa_dyn_resolve_site`（单态缓存 + MRO 解析 +
  可调用性校验）+ 统一调用约定；0.866 的跨模块容器场景转绿（`tests/modules/xmod_dyn_container`）。
- 安全边界：float 签名/varargs/kwonly/kwargs/argc 不匹配 → 运行期 TypeError；方法缺失 →
  AttributeError；不静默错值。
- 修正元数据索引：稳定类 id = `meta[7]`（`meta[8]/[9]` 是 dtor/gcrel）。

### M3 属性读 + 多态 cache（0.877）

- unknown/联合接收者属性读走动态车道（普通字段，沿 MRO 链）；property/dict 暂不支持 → AttributeError。
- 动态调用点 cache 升级为 2 路多态（满后覆盖第 2 路，语义正确）。
- 剩余：per-method 动态入口包装器（放开 float 签名）、动态属性写、property/dict。

### M3 收尾（0.878）

- 动态方法调用支持 float 形参/返回（动态入口包装器，SysV；含 int→float 自动转换与 float 返回装箱）；
- M3 完成项：名字表/注册/MRO 解析/2 路 cache/方法调用（含 float）/字段读；
- 登记剩余：动态属性写、property/dict 属性、>5 参动态调用、Win64 包装器、>2 路 cache。

### M3 字段写（0.879）

- unknown/联合接收者的普通字段写走动态车道：运行期字段表 + inc 新值/dec 旧值/写屏障。
- 剩余登记：property 与动态 dict 的属性读写、>5 参动态调用、Win64 包装器、>2 路 cache。

### 0.910 进度（M4 起步）

- **已落地**：`Callable[[P...], R]` 注解在普通 Python 代码里解析成函数类型 `TyKind::Func`；模块接口表
  本来就支持 Func 序列化，所以函数值跨模块传递后按**静态签名**间接调用（不再走 unknown 装箱）。
- **已落地**：lambda 按期望类型推断形参——脱糖期从 `Callable[[...], R]` 标注里克隆形参类型 AST，
  挂到合成 FunctionDef 的形参上，覆盖「实参位置」与「`x: Callable[...] = lambda ...`」两种上下文。
- **实测**（100k 次跨模块 float 回调，单段，含进程启动 ~10ms）：Callable 版 12–14ms，`f: Any` 版约 24ms。
- **未做**：`func(P...) -> R` 箭头语法、`--whole-program`、NaN-boxing（后两者仍按原计划）。

### 0.911 进度（M4 第二步）

- **`func(P...) -> R` 箭头语法**：与 `Callable[[P...], R]` 等价，解析期直接改写成同一 AST；
  嵌套可用（`fs: list[func(int) -> int]`、`tuple[func(...) -> R, int]`）。
- **lambda 期望类型推断补全**：新增 `return lambda ...`（函数返回标注）与容器字面量元素
  （`list[func(int) -> int] = [lambda x: ...]`）两个上下文；连同 0.910 的实参位置/标注初始值，
  共四种上下文。
- 语法层工具拆到 `cpp-final:src/syntax/desugar_lambda_annot.{h,cpp}`（`cpp-final:src/syntax/desugar.cpp` 回到 1200 行硬限内）。
- 新增 `tests/run/func_type_arrow.py`（箭头语法 + 嵌套 + 返回/容器推断，输出 20/6/1.5 2.5/5/15 10/7 7）。

### 0.912 进度（M4 第三步）

- **类字段函数值**：`class C: cb: Callable[[int], int]`；方法里 `self.cb = lambda x: x + 1` 的 lambda
  按字段标注推断形参/返回（脱糖期记录类体字段标注）；`self.cb(n)` 在类型检查时按 Func 签名检查，
  降级层走普通函数值间接调用（不是方法查表）。
- 类字段是容器时同样生效：`fs: list[func(int) -> int]` + `self.fs = [lambda x: ..., ...]`。
- 实测生成的二进制里 `pa_dyn_resolve_site` / `pa_dyn_unbox_f64` 计数为 0（纯静态调用）。
- 新增 `tests/run/func_type_field.py`（输出 5 / 22）。

### 0.913 进度（M4 第四步）：导入函数/方法实参位置的 lambda 推断

**问题**：脱糖发生在类型检查之前，`apply(lambda x: x + 1, 3)` 里如果 `apply` 来自别的模块，
脱糖看不到它的 `Callable[[int], int]` 形参标注，lambda 形参会停在 unknown，并报
`got 'func(unknown) -> unknown'`。

**实现（调用点重查，不改既有推断语义）**：

- 合成 lambda 先按原行为在定义点检查（保留原有单态回填/推断行为），同时登记其定义作用域与
  「首次检查无诊断」；
- 调用点 `check_args` 拿到期望 Func 签名时，若该 lambda 形参仍是 unknown：把形参类型反向写成
  注解 AST（`int`/`float`/`list[...]`/`Callable[...]` 等），清掉旧签名缓存与符号后按具体类型
  **重查一次**函数体；首次检查有诊断的 lambda 不重查（避免重复报错）；
- 调用点拿到具体签名后不再重查。

**覆盖**：导入函数实参、导入类方法实参、内置高阶函数（如 `sorted(..., key=lambda ...)`）里的 lambda。
新增跨模块用例 `tests/modules/xmod_callback_import_lambda`（20 / 6 / 1.5 2.5 / 18）。
