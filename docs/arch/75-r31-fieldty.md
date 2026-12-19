# 75 — R31 隐式字段单态定型（`PYADAMAS_FIELD_TY`）：binary_trees callgrind Ir −13.8%

> 目标（R27 short2 遗留）：`Node.left` 这类**没写标注的实例字段**在 `self.left = left`
> 之后停在 `unknown`，让 attr 读 / RC / GC 帧记录走动态路径。本轮在类型检查层做
> 「隐式字段单态定型」：所有写点都是本类方法内 self 写、值类型已知且完全相同时把
> 字段定型，否则 fail-closed 保持 unknown。默认开，`PYADAMAS_FIELD_TY=0` 逐字节回退。

## 0. 闸门

- full：suite **805/0**、difftest **735/0**、bench-12x4 **48/48 逐字节**、cache_key、
  binary_size、win64、mn_skeleton 全绿；check_size（文档数字）同步更新后通过。
- 自举对拍不受影响：`selfhost_check_diff` **857/869 = 98.6%**（与 R30 相同；正例 752/752、
  false-pos 0）；canonical 用例集无类，IR/asm 逐字节对拍不变（未重跑，改动只在 typecheck 类型，
  不影响 parser/lower 的 IR 形态，需下轮全闸门复核）。
- 定向 ASan（`build --asan binary_trees` + `ASAN_OPTIONS=detect_leaks=0`）：8191，rc=0。
  本项不改 runtime，按 AGENTS §3 不跑全量 ASan。

## 1. 问题与判据

`add_implicit_field` 的 join 规则是「任一边 unknown 就保持 unknown」：第一轮检查时
无标注形参还是 unknown（单态回填要等调用点），字段从此永久 unknown。以
`bench/compare/binary_trees.py` 为例，`Node.left/right` 的实际写点只有 `__init__` 的
`self.left = left`，但 IR 里 `field.get` 全是 unknown → `__init__` 每轮发保守 GC 帧记录、
旧值释放走 `pa_rc_dec_unknown`。

定型判据（**全部满足才定型，任一不确定就保持 unknown**，实现见
`src/typecheck/fieldtype.cpp` 文件头）：

1. 声明类：本模块定义（有 AST `ClassDef`）、complete、非 open、**无基类/额外基类/
   layout base**、非 dataclass/enum/异常类、`needs_dict=false`、无类装饰器、
   无 `__setattr__/__delattr__`、**没有子类**（子类写继承字段会让写集不全）；
2. 字段是本类声明的隐式字段（显式标注/继承字段不动）；
3. 所有写点都是「声明类自己的方法里写 self.x」（外部 `obj.x=`、子类写继承字段记 bad）；
4. 每个写点值类型已知且非 `None`；
5. 所有写点值类型**完全相同**（`type_eq`，不做 join/拓宽）；
6. 本轮字段最终类型与证据一致；
7. 类型可跨轮重映射（只允许标量/容器/local class；含导入类/struct/函数签名丢弃）。

## 2. 跨轮 replay 与收敛

`TypeChecker::check` 本来就有「本轮推断 → 新建 checker 从头重放」的 result-hints 循环
（`src/typecheck/infer.cpp`）。字段定型复用同一条循环：

- 每轮在类体检查**之前**按 hints 预建带类型的隐式字段 → 先读后写的方法也看得到类型；
- 每轮结束汇总写点证据，与上一轮 hints 比较；不同就再跑一轮（`type_eq` 比较，
  ClassInfo 指针按 AST `ClassDef*` 身份重映射）；
- 宽限轮：`self.n = self.n + 1` 这类写点的值类型要等字段定型后才可信，允许带 bad
  写点先给一次 hint；下一轮 bad 仍在 → 该字段永久放弃（`field_hint_retried_`）；
- 8 轮不收敛 → 丢弃全部 hints、回到全 unknown 的旧行为（fail-closed，绝不带着
  半收敛的字段类型降级）。787 文件语料实测 replay 轮数分布：1 轮 689、2 轮 89、3 轮 9。

空容器字面量（`self.data = []`）在 hint 轮按字段类型填洞（与显式字段在 stmt.cpp 的
处理同口径），否则 `join(list[int], list[洞])` 会退化成 `list[unknown]` 造成 hint 震荡；
这是实现中唯一发现的收敛障碍（hashlib/hmac 曾 8 轮不收敛）。

## 3. 实测

| 指标 | 改动前 | 改动后（默认开） | 变化 |
|---|---|---|---|
| binary_trees callgrind Ir（-O2） | 4,854,426 | **4,186,244** | **−13.76%** |
| 其中 `__init__` 保守 GC 帧记录 | 每轮 11 条 + GC 期扫描 | 整段消失（函数无 unknown） | — |
| 其中旧值释放 | `pa_rc_dec_unknown` ×2/节点 | `pa_rc_dec` / `pa_gc_unref_child` | — |
| 只有标量字段的类 dtor/gcrel | 生成（处理 unknown 字段） | 不生成（无堆字段） | — |

- **对照验证**：把 `Node.left/right` 手写成 `left: "Optional[Node]"` 标注（不改类型检查）
  得到同样的 4,186,244 Ir —— 收益来自字段类型本身，不是新代码路径。
- **12 基准 asm 差异清单**（默认开 vs `=0`）：只有 binary_trees（555 行 diff）；collatz、
  fannkuch、fasta、fib、mandelbrot、matmul、nbody、nqueens、sieve、spectral_norm、wordfreq
  逐字节相同；7 个 realistic 例（queue_sim/str_build/obj_dispatch/sort_struct/dict_wordfreq/
  rec_memo）也逐字节相同。
- **`=0` 回退**：binary_trees 的 asm 与改动前基线逐字节相同。
- **墙钟**：binary_trees 单次 ≈3.3–4.3ms 中进程启动占 ≈2.5–3.5ms，共享机 load 7–13 下
  min-of-60 交替 A/B 只有 ≈2–4%（方向与 Ir 一致，噪声内）；pin（pa/Go min 比）约
  **1.15 → 1.13**，**未达到 <1.05 的目标** —— 剩余差距被启动开销吃掉，需另做启动/退出路径
  优化（本项收益在 Ir 层面已兑现）。
- **编译时间**：stdlib 51 文件 `check` 扫全量 on/off = 0.99（噪声内）；787 文件 replay
  轮数分布见 §2，约 12% 文件多跑 1 轮。
- **诊断不变**：`selfhost_check_diff` 一致率与 R30 完全相同；`frontend_baseline`
  626 个 CPython stdlib 文件 on/off 四口径完全一致：syntax **626/626**、default **502/626**、
  old **504/626**、imports **167/626**（零诊断回退）。

## 4. 边界 / 风险 / 负结论

- **不能关 rc_index（关键负结论）**：`ir_module_needs_unknown_index` 对 `ClassNew`
  （运行期类对象创建）是硬依赖；把 binary_trees 的字段全部显式标注后依然不发射
  `pa_disable_unknown_index`。字段定型的收益来自 unknown RC/GC 帧记录路径，
  不是「索引维护」——R27 short2 的 −25% 估算里有一部分落不到本机制上。
- fail-closed 面的残留风险：跨模块给「定义模块推断出的字段」写不同类型的值会变成
  编译错误（以前 unknown 放行）；本模块看不见的动态写（`setattr`/`unknown` 接收者）
  由类级条件（needs_dict / 子类 / 外部写记录）挡住；跨模块写语义上是「接口字段类型
  变具体」的既有契约，非法写变成报错而不是静默错值。
- 未做：`self.x = None` 初始化的字段（Optional 表示/None 写点语义需单独论证）；
  带基类/子类的类（保守放弃）；导入类字段（跨模块 ClassInfo 身份，放弃）。
- 真语料覆盖：tests/run 736 + stdlib 51 + selfhost 869 文件 check 全绿；suite/difftest 见 §0。

## 5. 代码组织

- 新文件 `src/typecheck/fieldtype.cpp`（约 400 行）：证据/候选/宽限轮/跨轮重映射；
- `src/typecheck/{types,typecheck}.h`：`ClassInfo::def`、`FieldInfo::hinted`、跨轮状态；
  `func.cpp`（add_implicit_field 记录证据 + hint 轮填洞）、`stmt.cpp`（外部写记 bad）、
  `classdef.cpp`（预建 hint 字段）、`typecheck.cpp`（骨架登记 def）、`infer.cpp`（replay 循环）；
- 开关进 `tools/config_registry.def` 与 `build_cache.cpp` 缓存键；`=0` 逐字节回退。
