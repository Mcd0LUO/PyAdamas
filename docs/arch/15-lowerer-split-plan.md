# 15 — Lowerer 拆分计划（P2-1）

> 范围：`src/lower/impl.h` 的 `class Lowerer`（P1 基线 292 个方法 / 39 个字段，实现散在 71 个 TU、30,624 行）。
> 本文给：拆分设计（按语义域的 6 个候选协作对象）+ Phase 1（纯状态分组）落地结果。
> 先例：AsmGen 的 5 个协作对象（[modularization.md](../modularization.md) §6）——只搬「状态 + 不依赖
> 发射器的计算」，需要发指令的留在原类读 `collab_.x`，验收看**产物等价**而不是「看着没改逻辑」。

## 1. 判断：先搬状态，再搬对象

- Lowerer 的问题不是文件行数（最大单文件 1147/1200），而是 **39 个字段跨域平铺在 1 个类体里**、
  292 个方法没有一个随域收拢的落点：加一条语义要改 >5 个 lower 文件（00-overview §3.3 的触发条件）。
- 收益**不在编译时间**：方法体本来就在 .cpp，改一行已只需重编 1 个 TU（modularization.md §5.1）。
  收益在①并行 agent 的合并冲突半径；②新增语义时不用在 292 个方法里找位置；③评审可读性。
- 因此分两步：**Phase 1 只搬状态**（纯机械、asm 逐字节可证）→ Phase 2 逐个抽协作对象。
  每个 Phase 2 对象独立立项/独立验收；挡住「为拆而拆」的用 §4 清单。

## 2. Phase 1 落地（本轮，已提交）

新增 `src/lower/lower_state.h`（119 行）：5 个**纯状态 struct**（无构造/析构/虚函数/成员函数，
不引用 Lowerer），`Lowerer` 只各持一个实例，访问点写成 `域_.字段`。

| struct | 字段数 | 内容 |
|---|---|---|
| `ModuleState` | 11 | 模块常量、导入别名/外部全局/导入类/原生别名、全局名表、函数表、闭包树 |
| `ClassState` | 5 | 类名→ClassInfo、类号、类属性隐藏全局、sealed 判定、方法帧→运行时类 |
| `GenState` | 2 | 推导式挂起约束（comp_ctx_node_）、close 路径重放深度 |
| `ExcState` | 1 | 零开销 try 保护区栈（ZcRegion） |
| `RcState` | 2 | 早返回漏 dec 的补齐站点、releasing_at_return_ 标志 |

`NativeRef` / `EarlyReleaseSite` / `ZcRegion` 三个辅助类型一并搬出类体。

| 指标（口径） | 改前 | 改后 |
|---|---|---|
| `tools/check_structure.py` 字段（类体顶层无括号声明） | 39 | **21** |
| 类内实际数据成员 | 39 | **23** |
| `src/lower/impl.h` 行数 | 681 | **642** |
| Lowerer 方法（该脚本口径含注释里的 `Lowerer::` 提及） | 292 | 291〔1〕 |
| 字段访问点改名 | — | 201 处（23 个 .cpp + `impl.h` 内联体；另 1 处注释提及；纯插入 `域_.` 前缀） |

〔1〕无方法增删：唯一差是一条注释里的 `Lowerer::module_aliases_` 提及被改写，该启发式不再把它当方法。

本地验证（代理不构建，按 round 规则只做可静态验证的部分）：71 个 lower TU 用 lead 的
真实编译 flag（含 `-Werror -Wshadow`）`-fsyntax-only` 全绿；23 个改动文件的逐行 diff 机器校验
「新增行 == 删除行只做字段前缀替换」通过；`check_structure.py` / `check_size.sh` 通过。
build / asm 逐字节 / suite / difftest 由 lead 统一验收。

## 3. Phase 2 候选协作对象（6 个，按建议顺序）

| # | 对象 | 边界（文件 / 代表方法） | 共享状态 | 迁移风险 |
|---|---|---|---|---|
| 1 | **ClassObj**（类/枚举） | `class.cpp` 703 + `class_misc.cpp` 229 + `mi_thunk.cpp` 152 + `method_super/value` 345；`lower_classdef` / `class_attr_*` / `enum_member_list` / `build_mi_thunk` / 类值构造 | ClassState 5 字段、`mod_state_.imported_classes_`、`FuncCtx.class_self_*` | 低—中：ClassInfo 是 typecheck 只读产物；导入类跨模块登记有可见顺序语义（P1 结案项 2），拆时只搬读侧 |
| 2 | **ExcCtx**（异常） | `exc.cpp` 822 + `exc_raise.cpp` 211 + `stmt_with.cpp` 的 handler/cleanup 栈；`lower_try*` / `lower_finally` / `lower_raise` / `collect_zero_cost_tries` / cleanup exits | ExcState、`FuncCtx.handlers/Cleanup`、`gen_state_.close_replay_depth_`（交叉） | 中：零开销异常的表形状与 `backend/eh_emit.cpp` 同一跨阶段契约，**单方面搬不动**；setjmp 老路径必须逐字节保留 |
| 3 | **GenCtx**（生成器/协程） | `gen*.cpp` + `stmt_async.cpp` + `call_asyncio.cpp` + `vthread.cpp` ≈ 2,618 行；`compile_suspendable_function` / `lower_yield` / `lower_await` / `gen_finish` / `lower_for_gen` | GenState、FuncCtx 挂起帧/溢写字段、异常域的 handler 快照 | 中—高：`spill_across_suspends` 依赖 backend 帧布局（跨阶段 ABI）；close/GeneratorExit 与异常域交叉，必须在 ExcCtx 之后 |
| 4 | **RcOwner**（RC/所有权） | `impl_rc.h` 335 行内联声明 + `impl_slots.cpp` 483 + `impl_util.cpp` 311 + `borrow*.cpp` 1,203；retain/release/`move_fresh`/mark-cleanup/`release_slots`/`emit_return` | FuncCtx 的 `fresh_vregs`/`rc_pushes`/`slot_owned`/borrow 位、RcState、每条指令的 RC 角色 | 高：最热路径（每条 load/store）+ 循环 mark 消除依赖净 push 计数；与容器 kind 判定交叉。收益也最大，等前三个把接口摸清后再动 |
| 5 | **ContainerCodec**（容器/序列） | `expr_container.cpp` 583 + `aggregate*.cpp` 781 + `comp.cpp` 581 + `list_suffix.cpp` 251；`lower_list_like/dict/set/subscript`、聚合惯用法 | 无自有字段（`pending_*` 属调用域）；只读静态类型 + RC kind | 低—中：元素 retain/release 契约归 RcOwner，先定 kind 接口再搬；无状态、可与其他对象并行 |
| 6 | **CallBridge**（调用/内建） | `call*.cpp` 1,864 + `builtin/` 2,550 + `method/` 3,795 + `print*.cpp` 936 ≈ 9,145 行 | `mod_state_` 的导入/原生别名表、`pending_queue_ty_`/`pending_ctor_ty_`、`next_dyn_site_` | 最高（面最大、20+ 文件、绝大多数方法无状态）；收益最低。建议**不整体抽对象**，只抽「内建符号/签名解析」窄接口，其余留 Lowerer |

顺序理由：低耦合、状态已收拢的先做（1、2）；与跨阶段 ABI 纠缠的（3）放中间；热路径且影响全场的
（4）在其接口稳定后做；无状态的（5）可并行；面最大收益最低的（6）最后或拒绝。每个对象一个
commit、只搬方法体 + 状态，出现「必须同时改 backend」即停（回到 §4）。

## 4. 明确不拆（与 asm / 后端语义强耦合）

1. **IR 构造内核**（`emit` / `def` / `alloc` / `cur` / `new_block` / `switch_to` / `const_*` / `load_slot` /
   `store_slot*`）：每个域都调用它，拆成协作对象只会让所有域反向依赖；它应保持核心，协作对象只经窄接口调用。
2. **零开销异常 ABI**（EhBegin/EhEnd/landing pad 形状、LSDA 表）：与 `backend/eh_emit.cpp` 是同一份契约，
   要动只能 lower+backend 同轮立项，不在本计划内。
3. **挂起帧溢写**（`spill_across_suspends`）：依赖 backend 的帧布局/槽提升（`Frame`/`RegAlloc`），
   属跨阶段 ABI；等 backend 先暴露稳定查询接口。
4. **运行期符号 / ABI 映射**（`call_runtime` / `RtFn` / `native_fn`）：与 runtime C ABI 和 `rtfn.def` 同源，
   抽成对象会把 ABI 决定散到两处。
5. **表示开关**（`nanbox_*` / `type_tags` / `want_f64_ret_`）：必须与 codegen 单一真相，不拆。
6. **ZcRegion 的 raise 快路径消费者**：`dump` 里还没有消费者（step 2 未立项），现在拆无收益。

## 5. 每个对象的验收口径（照抄 AsmGen 先例）

- **结构**：对象方法数 ≤60、字段 ≤40；`check_structure.py` 预算只降不升（改完同步把预算调小）。
- **等价**：build 绿；`tests/run` 全部 -O2 汇编 md5 逐字节相同；12 基准 × 各优化档输出与 CPython 全一致、
  指令数偏差 ≤0.1%；suite/difftest/check_size/check_doc_numbers 绿。
- **局部性**：改被搬走的方法体 = 1 个 TU；改 Lowerer 核心头仍全量重编，这是已知且接受的代价（§5.1 先例）。
- **判负条件**：为等价必须改后端/运行期，或引入虚接口落在逐指令路径上（可见成本）→ 回滚，记入 §4。

## 6. 待办（本轮之后）

1. lead 验收 Phase 1（build / asm 逐字节 / suite / difftest）；通过后把 `FIELD_BUDGET['Lowerer']` 从 39 调低
   到本轮实测值（跨 scope，留给 lead 改）。
2. 本文入 `docs/index.md`（lead 可代做，避免与并行子代理的 docs/index.md 改动冲突）。
3. Phase 2 按 §3 顺序逐对象立项；每个对象先在本文补一节「边界/状态/风险/验收」再动手。

## 7. R15 进度复核（2026-12-10）：Phase 2 #1 已落地，下一步 ExcCtx

**复核结论**：Phase 2 #1（ClassObj）已在 P2-B3（`200ec25c`）落地，本轮不再重复抽取。证据：

- `src/lower/class_lower.{h,cpp}`（68 + 932 行）承载 15 个类/枚举域方法；Lowerer 方法 **291→275**、
  `impl.h` **642→629**、`lower/impl.h` 传递扇入 **71→70**（[18-p2b-results.md](18-p2b-results.md) §1）。
- `tools/check_structure.py` 预算已同步：`METHOD_BUDGET['Lowerer']=280`、`FIELD_BUDGET['Lowerer']=21`、
  `FANIN_BUDGET['lower/impl.h']=70`；当前实测 275 / 21 / 70，均在预算内。
- 因此 R9 §4 记分板上的 `lower/impl.h 70/70` 已是「ClassLowerer 抽离后」的口径，余量在方法数（275/280），
  不在字段数（21 顶格，新增字段必须先拆）。

**下一步（按 §3 仍为 #2 ExcCtx）**：第一个可独立验收的切片不碰发射器、不碰零开销异常 ABI——
只搬「纯分类查询」三个方法：`rich_exc_handler` / `exc_type_name` / `exc_class_name`（`exc.cpp:25-144`，
约 150 行，全部是编译期判定、零 emit；调用点 `exc_raise.cpp:137/143/153`、`method_native.cpp:556/619`）。

分步：

1. 新增 `src/lower/exc_ctx.{h,cpp}`：`class ExcClassifier`，只持 `Lowerer&`、无自有状态（照 ClassLowerer
   先例，`friend class ExcClassifier`）。
2. 为不占 `FIELD_BUDGET['Lowerer']` 余量（21/21 已顶格），**按调用点临时构造** `ExcClassifier(*this)`，
   不新增 Lowerer 字段；方法体原样搬走，调用点语义不变。
3. 同步把 `METHOD_BUDGET['Lowerer']` 从 280 调低到实测值（只降不升），并在 §3 #2 补一节
   「边界/状态/风险/验收」。
4. 验收照 §5：build 绿、`tests/run` 全量 -O2 汇编 md5 逐字节相同、suite/difftest/check_size/docs 绿。
5. 之后才是 `lower_try*` / `lower_finally` / `collect_zero_cost_tries` —— 它们与 `backend/eh_emit.cpp`
   的 landing-pad/LSDA 契约同源，按 §4.2 必须 lower+backend 同轮立项，不在这个切片内。

**编译速度相关性（负结论预告）**：Phase 2 抽对象改的是「一个方法体落在哪个 TU」，不改变总预处理量；
R15 实测热 TU 时间 60–76% 在 `-O3` IPA（见 [compile-speed.md](../compile-speed.md) §16.2），
所以这类重构对 clean build 基本中性，收益仍是 §1 所说的合并冲突半径与新增语义的可读性，不要用它换编译速度。

