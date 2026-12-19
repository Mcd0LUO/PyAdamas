# 11 · 抽象合理度与阶段契约（A 组评审）

> 评审对象：pyadamas @ HEAD `6f975ff8`（自述 0.954 开发中；brief 写的 `5307291d` 之后又合入了一笔 isinstance 修复，与主题无关）。
> 评审范围：概念/单一真相/接口诚实度/抽象税/阶段契约。不含架构演进（B 组）与编译复杂度实测（C 组），跨组依赖处显式标注【C 组】。
> 工作纪律：未修改任何编译器/运行期/测试代码；唯一写操作是本文件。未跑全量构建/套件。所有数字标注实测命令或 commit。

## 0. TL;DR

### 0.1 评分卡（1–5，证据见 §1/§3）

| 维度 | 分 | 一句话依据 |
|---|---|---|
| 概念单一真相 | **2.5** | 同一个「类型」有四套表示（`TyKind` 61 项 / 运行期 RC kind ≈42 / `PaTag` 13 / `PaTypeCode` 14）；函数签名有 4 条来源；内建方法 `StrOp` 靠**枚举顺序**与 C 代码位置耦合、无任何检查。 |
| 接口诚实度 | **3.5** | 大量 fail-fast：未知接口 tag 直接抛（`ir/module.cpp:650`）、`verify_ir` 8 条不变量、strict contract 0.872 起默认开。扣分项：`Operand::kind` 名义上是「带 tag 的索引」实为写多读少的死元信息（`docs/ir-verify.md:53` 自认「基本不会报」）；`is_unknown()` 被 union 复用后名不副实。 |
| 抽象税（变更成本） | **2.5** | 实测 commit：加一个 str 方法 4 个文件；加一条 IR 指令 16 个文件；加一个 `TyKind` 32 个文件。改一个内建签名没有单点。 |
| 分层/模块边界 | **2.5** | `tools/check_layers.sh` 只查 7 条边且通过，但实际存在 `opt↔backend` 12 条 include 边、`typecheck→driver` 14 条、`common↔ir` 成环；`opt/` 里 2929 行是后端向量化器（占 opt 31%）。 |
| 可扩展性 | **3.0** | 三条扩展路径成熟度差异极大：native `.pysig` 路径 3–5 文件且有 4 道生成物闸门；内建方法路径 4 文件但跨语言位置耦合；类型/IR 路径 16–32 文件。 |
| 不变量可执行性 | **3.0** | `verify_ir`/`rtfn` 生成物检查/contract 都是可执行的；但 RC 所有权约定只写在注释、`slot_owned` 只有一条弱检查、布局字节公式二次推导、位置 ABI 无检查。 |

综合：**2.8 / 5**。判据不是「抽象少」，而是「概念有单一落点、接口不说谎、变更成本与语义半径匹配」——当前阶段边界（lexer→parser→typecheck→lower→IR→asm）是干净的，问题集中在**类型与签名这两个跨阶段概念的表示碎片化**、以及**反向后门没有被闸门覆盖**。

### 0.2 三条最高杠杆建议

**R1 · 把「类型内核」下沉到 `common/type.h`，并加一张 per-kind traits 表**
- 做什么：把 `TyKind`/`Type`/`TypePtr`/工厂/`type_eq`/`is_unknown`/`ir_is_heap` 以及「kind→{是否堆, 运行期 tag, wire tag, 显示名}」收敛成 `common/type.h` + 一张 `ty_kind_traits` 表；`typecheck/types.h` 只留 `FuncInfo/ClassInfo/StructInfo`（它们才依赖 AST）；`ir/types.h`、`common/tag_defs.h`、`common/block_bitset.h` 只 include 新内核。
- 收益：`typecheck/typecheck.h`/`types.h` 传递扇入 184/211 → 估算 ≈60；`ir/types.h` 161 → 估算 ≈60–80；消掉 `common↔ir` 环；新增一个 `TyKind` 从 32 个文件（实测 commit `32cc2124`）降到「enum 1 行 + traits 1 行 + 运行期 1 处 + 测试」。
- 成本：纯移动 1–2 天 + traits 化 1–2 天（enc/dec 有带子类型的 payload，需要 `payload_shape` 字段，不能纯表驱动）。
- 风险：中低。include 迁移期会出现前向声明/ODR 类问题（`refactor-plan.md` 记录过 `kInt32` 两次定义的 ODR 事故）；**验收必须是默认产物 asm 逐字节不变** + 全 TU `-fsyntax-only`。

**R2 · 把 `opt/vect_planner*`（2929 行）搬回 `backend/`，并删掉跨模块 friend 与死 include**
- 做什么：`src/opt/vect_planner*`（8 个文件，2929 行）与 `vect_rules*` 物理移到 `src/backend/`；`backend/impl.h:203,207` 的 `friend class VectPlanner` / `friend struct VectPlanner::Loop` 改为公开访问器；删掉 `lower/class.cpp:6`、`lower/class_misc.cpp:6` 的 `#include "opt/opt.h"`（实测两文件无 opt 符号引用）。
- 收益：模块 include 图回到单向（`opt→backend` 10 条、`backend→opt` 2 条归零）；`check_layers.sh` 才敢加 `opt`↔`backend` 双向检查；改向量化器只重编 1 个 TU（`docs/modularization.md` A5 实测 7.76s vs 改 `backend/core.h` 55.16s）。
- 成本：半天（纯移动 + CMakeLists + 2 处 friend）。风险：低；验收：12 基准 asm 逐字节不变 + `check_size` 通过。

**R3 · 补三条便宜的可执行一致性闸门（对应三类静默错值）**
- 做什么：(a) `tools/check_str_ops.py`：解析 `ir/ops.h` 的 `StrOp` 顺序与 `runtime/rt_str.c:1518` `pa_str_method` 的 `case N:`，要求一一对应（当前 42 vs 41，`Decode` 无 case，靠人肉）；(b) `ir/verify.cpp` 增加 per-op 操作数角色表（`Operand.kind` 变成 verify 的输入）与「指令 `ty` 和 `vreg_ty` 一致」检查（`docs/ir-verify.md` 已把它列为已知未覆盖）；(c) 把 `gen_rtfn.py --check-groups` 扩到「`.def` 编组 arity == `runtime/rt_internal.h` 原型 arity」。
- 收益：三类静默错值（StrOp 中间插一项→整片方法串号；pass 改写 op 不同步 kind；RtFn 编组与 C 原型 arity 不符）从「靠 677 个用例碰」变成「闸门直接报」。
- 成本：1–2 天（都是脚本/校验器，不改产物）。风险：低；验收：故意注入错误能报红（沿用 `docs/ir-verify.md` 的 PA_VERIFY_DEMO 自检法）。

---

## 1. 量化现状（本报告实测/复核）

| # | 事实 | 实测值 | 取数方式（可复现） |
|---|---|---|---|
| 1 | 源码规模 | 96,094 行；211 `.cpp` + 84 `.h` | `wc -l $(find src -name '*.h' -o -name '*.cpp') \| tail -1`；`find src -name '*.cpp' \| wc -l` |
| 2 | 传递 include 扇入（211 个 .cpp） | `common/pa_format.h` 201、`common/ast.h` 197、`syntax/parser.h` 193、`typecheck/typecheck.h` **184**、`typecheck/types.h` **184**、`ir/rtfn.h` 163、`ir/types.h` **161**、`ir/module.h` **156**、`lower/impl.h` 71、`backend/impl.h` 43 | 按 `#include "..."` 图 BFS 闭包后统计（本报告附录给取数方式；与 lead 给的 /tmp/incgraph.py 数字一致） |
| 3 | 头文件直连扇入 | `typecheck/typecheck.h` 42 个文件直接 include；`driver/build.h` 27 | `grep -rl '#include "typecheck/typecheck.h"' src \| wc -l` |
| 4 | `ir/types.h → typecheck/typecheck.h` | `src/ir/types.h:12`、`src/ir/module.h:15` 两处 | `grep -n 'typecheck/typecheck.h' src/ir/*.h` |
| 5 | `typecheck → driver` 反向边 | **14 个 `.cpp`** include `driver/build.h`；其中真用到其声明的只有 3 处（`builtin_sigs.cpp` 定义 `builtin_module/reject_message`；`stmt_import.cpp:254`、`typecheck_sig.cpp:256` 调用 `reject_message`） | `grep -rl 'driver/build.h' src/typecheck \| wc -l` + `grep -rn 'reject_message' src/typecheck` |
| 6 | 反向边实证 | 把 `typecheck/stmt.cpp` 的 `#include "driver/build.h"` 删掉后 `-fsyntax-only` **通过**（exit 0） | `/tmp/stmt_nodrv.cpp` + compile_commands 的 flags 复跑 |
| 7 | `opt`↔`backend` | `opt→backend` 10 条（全在 `vect_planner*`）；`backend→opt` 2 条（`backend/impl.h:40,45`）；`opt/` 9421 行里 `vect_*` 占 **2929 行（31%）** | for 目录循环统计；`wc -l src/opt/vect_* \| tail -1` |
| 8 | 跨模块 friend | `backend/impl.h:203` `friend class VectPlanner;`、`:207` `friend struct VectPlanner::Loop;` | `grep -n 'friend' src/backend/impl.h` |
| 9 | `common→ir` 环 | `common/tag_defs.h:19`、`common/block_bitset.h:19` 都 `#include "ir/types.h"`；而 `ir→common` 有 8 条 | 目录循环统计 |
| 10 | 类型概念基数 | `TyKind` **61** 项（`typecheck/types.h:22`）；运行期 RC kind **约 42**（`runtime/rt_internal.h:434–492`）；`PaTag` **13**；`PaTypeCode` **14**（`common/tag_defs.h:23,65`） | 枚举目视 + awk 计数 |
| 11 | 签名的来源 | 4 条：AST→`FuncInfo`（`typecheck/types.h:205`）、pysig→`SigFunc`（`cimport/native_sigs.h`）、硬编码 `typecheck/builtin_sigs.cpp`（36 个 `func("...")`）、`rtfn.def` 的 RtFn ABI。另加内建方法的**第 5 条**：`StrOp`+`pa_str_method` 位置约定 | `grep -c 'RTFN(' src/ir/rtfn.def`、`grep -oE 'func\("[a-z_]+' src/typecheck/builtin_sigs.cpp \| sort -u \| wc -l` |
| 12 | `FuncInfo` 跨模块只编码一部分 | `FuncInfo` 27 字段 / 14 bool、`Param` 13 字段 / 8 bool；`enc_sig`（`ir/module.cpp`）只编码 8 个 FuncInfo 字段与 4 个 Param 字段 | 结构体字段 vs enc_sig 体逐项对照 |
| 13 | 接口 wire 格式 | `kModuleFormatVersion = 20`（`ir/module.h:80`）；类型 tag 手工编号 0..47（有跳号，如 46 未用）；未知 tag **抛异常**（`ir/module.cpp:650`） | `grep -n 'e.u8(' src/ir/module.cpp`；`sed -n '525,650p' src/ir/module.cpp` |
| 14 | RtFn 注册表 | 773 条 `RTFN(`；`rtfn_names.h` 773 个 case（生成）；`backend/call_rt.cpp` 773 个 case；4 道检查挂在 `tests/check_size.sh:93–108` | `grep -c '^RTFN(' src/ir/rtfn.def` 等 |
| 15 | 内建方法位置 ABI | `StrOp` 42 项（`ir/ops.h:64`）vs `pa_str_method` 运行期 case 编号 0..41（缺 33=`Decode`，23–27 有重复标签）；**无检查脚本** | 本报告脚本比对 `ir/ops.h` 与 `rt_str.c:1518` |
| 16 | 错误载体 | 6 种：`LexError`（`syntax/lexer.h:26`）、`ParseError`（`syntax/parser.h:26`）、`Diag`（`typecheck/tc_state.h:12`）、`LowerError`（`lower/lower.h:19`）、contract 返回 `vector<string>`（无位置，`main.cpp:183` 按 `0:0` 打印）、运行期 `pa_panic*`（7 处） | `grep` 各结构体 |
| 17 | 错误发射点 | typecheck 侧 442 行 `err(`；lower 侧同类约 670 行 `err(` | `grep -rn 'err(' src/typecheck \| wc -l` |
| 18 | Lowerer 体量 | `impl.h` 679 行、`class Lowerer`（:46）约 250 个成员函数声明、26 个数据字段；被 71 个 TU 传递 include | 启发式计数（成员声明行）；`docs/modularization.md` 历史值 97 字段/224 方法 |
| 19 | RC 约定的可执行性 | `slot_owned` 在 `verify.cpp` 只有 1 条检查（owned⇒堆/unknown）；所有权约定正文在 `lower/impl_rc.h:8–11` 注释；跨语言 kind 数字协议 6 套（`list_kind:147`/`write_kind:220`/`own_kind:211`/`key_kind:199`/`sort_kind:230`/`queue_kind:136`） | `sed -n '1,60p' src/lower/impl_rc.h` |
| 20 | 布局公式的副本 | 实例字节数在 3 处各自推导：`lower/lower.cpp:306`（`dict_off`）、`backend/call.cpp:209`（`8*(n_fields+1)+...`）、`ir/types.h:364` 注释；`ClassInfo::obj_size()`（`types.h:530`）**无调用者** | `grep -rn '8 \* (.*n_fields' src`；`grep -rn obj_size src` |
| 21 | 开关面 | 编译器 `src` 唯一 `PYADAMAS_*` **91** 个（出现 328 次、107 个 `getenv` 读点）；`runtime` 129 个；`docs/experiment-switches.md` 只登记 **33** 个（≈src+runtime 去重 220 的 15%，与 lead 的 234/33≈14% 同口径）；`Program`（`driver/build.h`）有 19 个 bool + 2 个 int 开关，且每个都要求手工参与模块缓存失效 | `grep -rhoE 'PYADAMAS_[A-Z0-9_]+' src \| sort -u \| wc -l` 等 |
| 22 | 变更税（真实 commit） | 加 `str.swapcase()` = **4** 文件（`364a9089`）；加一条 IR 指令（IndexLoadUnchecked）= **16** 文件（`18b21bb6`，其中 src 11）；加 t-string 语法/类型 = **20** 文件（`e35adf42`）；加 `TyKind::Big`+ConstBig = **32** 文件（`32cc2124`）；多继承 thunk = 6 文件（`a960474b`） | `git show --stat --oneline <hash>` |
| 23 | 类布局的二次解释 | `ir/module.cpp:709` 在**接口导出**里直接走 `ClassInfo::layout_base` 链拼字段顺序；`lower/lower.cpp:301` 算 named field 偏移；`backend/call.cpp:209` 再算实例大小 | `sed -n '700,725p' src/ir/module.cpp` |

### 1.1 与 brief 已知数字的对账

- 目录行数、最大单文件 1199、`check_layers.sh` 通过：**复核一致**。
- 「`check_layers.sh` 只检查 5 条边」→ **实际是 7 条**（`tools/check_layers.sh:23–29`：syntax→typecheck/lower、typecheck→lower/backend、lower→backend/driver、opt→driver）。不影响 brief 的结论：真正成问题的 `opt↔backend`、`typecheck→driver`、`ir→typecheck`、`ir→driver`、`common→ir` 都不在检查范围内。
- 「`PYADAMAS_*` 668 个」：用「唯一名字」口径复现不出来。实测 src 唯一 **91**、runtime 唯一 **129**、`src`+`runtime` 去重约 **220**（brief 的 668/234 更像「出现次数」或另一快照）。本报告一律用唯一名口径并给出命令。

---

## 2. 评估框架：为什么用这 6 个维度

评审对象是「概念到实现的映射质量」，不是代码风格。选维度时要求每个维度都能回答三件事：**这个抽象保护什么不变量 / 删掉它会怎样 / 换一种设计的成本**。

1. **概念单一真相**：对每个概念数「独立表示」的个数。一个概念 1 份表示 = 改一处；2 份 = 必须人肉同步；≥3 份 = 迟早漂移。这是本组的核心指标。
2. **接口诚实度**：接口是否让「失败」可见。判据：错误是 fail-fast 还是静默降级；类型/签名是否在边界处显式缩小；「注释承诺」与「机器检查」的比例。
3. **抽象税**：一次真实变更要触碰的文件数 × 必须跑过的闸门数。用 git 历史的真实 commit 度量（比主观打分硬）。
4. **分层/模块边界**：include 图的跨目录边，尤其是**反向边**与**环**；以及「代码物理位置是否等于职责位置」。单个 include 边不吓人，成环/双向才吓人。
5. **可扩展性**：三条最常走的扩展路径（加 native 函数 / 加内建方法 / 加类型或 IR 指令）各自的文件数、是否有生成物/检查、是否数据驱动。
6. **不变量的可执行性**：抽象声称保护的不变量，有没有检查器/生成器/闸门在跑；还是只活在注释和 review 里。

分数不是「越少抽象越高」：本仓库很多抽象是**恰好够用**的（见 §5 保留清单），扣分只扣在「概念多份表示且无机器同步」与「反向依赖未进闸门」两类。

---
## 3. 逐项分析（14 项）

### A1 · 类型概念有四种表示，且没有一张总表（严重度：高）

**症状**：同一个「类型」在四个地方各有一套封闭枚举，互相之间靠人工 switch 翻译：静态 `TyKind`（61 项，`typecheck/types.h:22`）→ 机器类（`ir_is_heap`，`ir/types.h:558`）→ shadow tag（`PaTag` 13 项，`common/tag_defs.h:23`）→ 运行期对象 kind（RC kind ≈42 项，`runtime/rt_internal.h:434`）/ `PaTypeCode` 14 项。
**证据**：① `ir/types.h` 自身有 94 个 `case TyKind::`，`typecheck/query.h` 76 个（`type_name_impl`），`lower/impl_util.cpp` 72 个（`py_type_name`），`ir/module.cpp` 61 个（接口 wire 编解码），`common/tag_defs.h` 11 个（`static_tag_of`）——仅这 5 处就 ≈314 个 case。② `PaTag` 与 `PA_TAG_*` 的同步方式写在注释里：「与 `runtime/rt_any.c` 的 `PA_TAG_*` 逐字对应」（`tag_defs.h:20`），没有 `static_assert` 或生成物。③ 新增 `TyKind` 的历史 commit `32cc2124`（Big）改了 **32 个文件**。
**补充事实（IR 侧的同构性）**：IR 没有独立的类型格——`IRFunction::vreg_ty`/`slot_ty` 的元素就是前端 `TypePtr`（`ir/types.h:216,224`），「机器类」由 `ir_is_heap` + `slot_owned`/`slot_unknown` 三个正交判断推导。**判断**：静态类型作为 IR 类型格的唯一真相是成立的（不会出现两套 IR 类型分叉），代价是 IR 被迫依赖前端类型图（A11 的 `ir→typecheck` 边），且「机器表示」属性散在 `ir_is_heap`/tag/lower 的 6 套 kind 协议里（A7）。**删掉 traits 会怎样**：每一层继续各留一份 switch——A1 统计的 314 个 case 就是现状。

**根因**：`TyKind` 定义在 `typecheck/`（前端层），但「我的机器表示是什么」这个问题同时被 IR（`ir_is_heap`）、后端（tag）、运行期（RC kind）需要。定义位置与消费位置错配，于是每个消费方各自维护一份投影。
**方案（最小）**：把 `TyKind`/`Type`/`TypePtr`/`is_unknown`/`type_eq`/`ir_is_heap` 移到 `common/type.h`；新增 `struct TyKindTraits { bool heap; PaTag tag; uint8_t wire_tag; const char* name; }` 与 `constexpr TyKindTraits kTyTraits[]`，让 `ir_is_heap`、`static_tag_of`、`enc/dec_type` 的**标量分支**、`type_name_impl` 都查表。带子类型的 kind（List/Dict/Func/Optional/Class…）保留分支，表里用 `payload_shape` 枚举。
**换掉的成本**：如果改成「Type 值语义 + arena 索引」是另一个量级的重构（见 A3），不划算；traits 表是成本最低的单一真相。
**成本/风险/验收**：见 R1。验收：新增一个 only-标量 `TyKind` 只需改 enum+traits+runtime，`grep -c 'case TyKind::'` 总数下降 ≥60%；默认 asm 逐字节不变。

### A2 · unknown 作为 top type 是「诚实的政策」，但 `is_unknown()` 这个谓词在说谎（严重度：中高）

**症状**：`TyKind::Unknown` 同时承担 4 个含义：推断失败的洞（`fresh_hole`）、top type（`assignable` 双侧放行）、联合类型（`Unknown` + 非空 `sub`，`types.h:876–883` 明说「刻意复用 Unknown」）、运行期动态值域。
**证据**：`is_unknown(t)` 的实现是 `!t || t->kind == TyKind::Unknown`（`query.h:24`），但对 union 也返回 true；因此 `join.h` 里每个用 `is_unknown` 的点都要先判 `is_union_ty`（`join.h:14,18,28,48,223,227,229,242,372–381` 共 10 处），`type_name_impl` 也要先判（`query.h:46`）。**谓词名承诺「这是 unknown」，实际含义是「这是 top 或 union」**。`docs/unknown-convergence.md` 已确认真正的杠杆是「泛型 + 分别编译」而不是补推断，且 `grep TypeVar src/typecheck` 为零。
**根因**：为了零代码生成改动而复用 `Unknown` 的机器表示是对的；错的是把表示复用提升成类型语义复用，且没有把「洞/union/动态」在 API 上分开。
**方案（最小）**：不改表示，只改 API：① 新增 `is_opaque_unknown(t)`（`kind==Unknown && sub.empty()`）与 `is_union_ty`，把 `assignable/join/type_name` 里的 10 处 `is_unknown` 换成语义明确的三态判定；② 给 `TyKind::Unknown` 的三种形态加一个 debug 断言辅助（`assert_known_unknown_shape`），在 `verify` 或 typecheck 收尾跑。
**不做什么**：不要引入真正的 `TyKind::Union` 改变机器表示（会碰 lower/codegen，且 union 表示已被证明能工作）；不要重做「局部变量推断」（`unknown-convergence.md` §5 判负）。
**成本**：0.5–1 天（机械替换 + 回归）。**风险**：低（纯谓词替换，但漏一处会把 union 当 unknown，必须用 677 用例 + 单测覆盖）。**验收**：`grep -n 'is_unknown' src/typecheck/join.h` 不再与 `is_union_ty` 混排；`x: int | str = 1.5` 仍报错（现有回归）。

### A3 · `TypePtr` 是 shared_ptr、`ClassInfo*` 是裸指针：所有权抽象是诚实的，但每加一条边都要人肉补寿命（严重度：中）

**证据**：`Type::cls`/`st` 裸指针 + `alive` 标志（`types.h:126–130,445–451`），所有权在 `TypeChecker::all_classes_`/`all_structs_`；为防悬空另有两处补丁：`retired_classes_`（重查轮旧一代，`typecheck.h` 附近注释）与 `ModuleInfo::imported_refs`（跨模块 `Type::cls` 寿命，`ir/module.h` 注释「代价是一条没写下来的隐含约定」）。`grep alive` 能查到调试断言，生产构建零开销。
**判断**：这是**正确且已诚实文档化**的取舍（用 shared_ptr 会成环：字段类型指回类）。问题不是设计，而是「约定靠文档 + 每个新持有者自觉」。
**方案（最小）**：不改成 arena（那是另一个项目）。① 在 `TypeChecker` 析构与 `ModuleInfo` 解码两处已有补丁，补一个统一的 `TypeLifetimeProbe`（debug 构建下登记 `cls` 指针，析构时断言无外部引用）或至少在 `pa_type_cls()`/ASan 套件里加一条回归用例；② `alive` 检查集中到一个 `checked_cls(t)` 访问器，禁止直接 `t->cls`（可分阶段：先加 `grep` 白名单）。
**成本**：1 天。**风险**：低。**验收**：`grep -rn '->cls' src/lower src/backend` 只剩访问器调用；ASan 目标用例过。

### A4 · 「类布局唯一真相」在 typecheck/lower 成立，但有 4 个二次解释点（严重度：中高）

**症状**：`docs/architecture.md:57` 的承诺是「降级器只读 ClassInfo，不自己算偏移」，实际：
1. `lower/lower.cpp:306` 算 `dict_off = 8*(n_fields+1)`；② `backend/call.cpp:209` 再算实例大小 `8*(n_fields+1)+(dict_off?8:0)`；③ `ir/types.h:364` 注释再写一遍公式；④ `ir/module.cpp:709` 在**接口编码**里直接走 `ClassInfo::layout_base` 链拼字段顺序（IR 层读前端布局对象）。另外 `ClassInfo::obj_size()`（`types.h:530`）是**死代码**。
**证据**：`grep -rn '8 \* (.*n_fields' src`；`grep -rn obj_size src`（0 个调用者）。跨模块祖先还有三套表示：`ClassAncestor`（`typecheck/types.h:431`）、`IRClassExtBase`（`ir/types.h:310`）、运行期 mirror 元数据；这不是冗余，是分别编译的必要物化，但编码规则（负数下标表示外部祖先，`ir/types.h:352`）只写在注释里。
**根因**：字段偏移与实例大小的**派生量**没有函数化，谁需要谁顺手写一遍；接口导出放在了 IR 层，绕过了 typecheck 的查询接口。
**正面对照（不要动）**：vtable 没有被二次计算——`ClassInfo.methods[i].slot` 是槽号唯一真相，lower 只按它填 `IRClass.vtable`，后端只按 `IRClass.vtable` 发地址；跨模块继承用 `vtable_ext` 符号表达式（`ir/types.h:345`）。这是「唯一真相」承诺兑现得最好的部分，A4 的漏点只在**字段偏移/实例大小的派生量**与**接口导出**。

**方案（最小）**：① 在 `ir/types.h` 加 `inline int64_t instance_bytes(const IRClass&)` 与 `inline int FieldOffset(int idx)`，`lower.cpp`/`backend/call.cpp`/`ir/types.h` 三处改为调用；② 接口导出改由 typecheck 产出扁平的 `ExportedField {name, ty, default}` 列表（新增一个 `ClassInfo::layout_fields()` 方法），`ir/module.cpp` 只编码列表，不再 include/使用 `layout_base`；③ 删死代码 `obj_size()` 或改名为 `instance_bytes` 供①用。
**成本**：1–2 天。**风险**：中（接口编码改动必须 bump `kModuleFormatVersion` 20→21，旧缓存失效逻辑已有先例）。**验收**：`grep -rn 'n_fields + 1' src` 只剩一处；跨模块派生类用例（tests/modules 里类继承用例）全过；`cmp` 旧/新 asm（同一程序）逐字节一致。

### A5 · 函数签名 4+1 条来源：触点计数实验（`len` / `str.split` / `math.sqrt` / `sys.exit`）（严重度：高）

**事实表**（每个格子 = 必须改的文件:行；【】= 该层职责）：

| 函数 | typecheck 规则 | 签名声明 | 降级 | 运行期 ABI/实现 | 计数 |
|---|---|---|---|---|---|
| `len(x)` | `typecheck/builtin.cpp:166`、`builtin_sigs.cpp:581`、`call.cpp:592`（内建名清单） | 同上（硬编码） | `lower/builtin/builtin_seq.cpp:8` + 另 15+ 处直接发 `IrOp::Len` | `IrOp::Len`（`ir/ops.h:113`）→ `backend/ops.cpp:188` + `backend/regalloc_temp.cpp:40`；unknown 走 `pa_any_len` | **6–8 个文件**，跨 4 层 |
| `str.split` | `typecheck/call_method_table.cpp:40`（方法名集合）、`call_method.cpp:491,512,772`（arity/返回类型） | **无声明**：签名硬编码在 typecheck | `lower/method/method_str.cpp:91`、`method_misc.cpp:162` | `StrOp::SplitWs/SplitSep`（`ir/ops.h:73–74`）→ `runtime/rt_str.c:1518` `case 8/9` | **5–6 个文件**，跨 4 层，三份签名拷贝 |
| `math.sqrt` | `stdlib/sigs/math.pysig`（唯一签名来源） | `ir/rtfn.def:286` + `rtfn.h` 枚举 + `call_rt.cpp` case | `lower/module/import_native.cpp`（通用路径，无 per-func 代码） | `runtime/rt_math.c:8` | **4 个文件**（pysig/rtfn.def/rtfn.h/call_rt.cpp）+ runtime 1 个；无 typecheck 代码 |
| `sys.exit` | `stdlib/sigs/sys.pysig:29` **和** `builtin_sigs.cpp:126` 两处声明（按名字 merge，pysig 覆盖） | — | 通用 native 路径 | `runtime/rt_sys.c` | 2 份签名声明，改签名时旧 fallback 会静默过期 |

**判断**：native 模块路径是**正面样板**（声明即数据、类型语法复用前端、路径即模块名、符号按约定推导、4 道生成物闸门）；内建方法与内建函数路径是**反面样板**：同一个方法的「名字集合 / arity+返回类型 / 参数编组 / 运行期 opcode」分居 3 个文件，且 typecheck 与 lower 之间**没有任何共享声明**——`StrOp` 只是一个整数。
**证据**：`sys.exit` 在 `stdlib/sigs/sys.pysig:29` 与 `src/typecheck/builtin_sigs.cpp:126` 各有一份（`os.close`、`time.sleep` 同样重复）；`builtin_sigs.cpp` 共 36 个硬编码 `func("...")`；pysig 侧共 151 个 `def`。
**根因**：签名概念没有单一 IDL：用户函数用 AST，native 函数用 `.pysig`，内建模块用 C++ 硬编码，内建方法用三处硬编码，运行期 ABI 用 `.def`。每种都有理由，但**内建方法这一支没有沉淀成数据**。
**方案（最小）**：① 先加 `tools/check_sigs.py`：交叉检查 `builtin_sigs.cpp` 硬编码名 ∩ `stdlib/sigs/*.pysig`（报告「同一签名有两处」，当前已命中 3 个：`sys.exit`/`os.close`/`time.sleep`），并检查 `.pysig` 的 `def` 与 `lower/module/import_native.cpp` 的符号推导是否一致；② 中期把内建方法（str/list/dict/set）抽成 `builtin_methods.def`（名字 → arity 范围 → 返回类型 → opcode），由脚本生成 typecheck 的名字/arity 表与 lower 的 dispatch 表，运行期 C 仍手写但 case 编号由生成器检查（见 A9/R3）。
**换一种设计（签名统一到一份 .def）成本**：内建方法（估算 ≈40×4 个方法条目）、生成器 ≈300 行；成本约 1–2 周，但能消掉 3 份拷贝且顺带解决 A9。**不建议**把用户函数也纳入（AST 是唯一来源且工作良好）。
**验收**：新增一个 str 方法只改 `.def` + runtime（不改 typecheck/lower 的 C++）；`check_sigs.py` 报 0 处重复。

### A6 · IR 抽象：enum + 胖 `Inst` 是够用的，但「语义」被切成 4 份且 per-op 契约表缺失（严重度：中高）

**症状**：`Inst` 是 24 字段的万能结构（`ir/types.h:79–123`：dst/a/b/c/imm/fimm/idx/target/target2/ty/args/cargs/fwidth/funsigned…），同一条指令的语义分散在 lower（怎么发）、opt（怎么改）、backend（怎么翻）、`ir/ir.cpp`（怎么打印）、`ir/verify.cpp`（查什么）五处。
**证据**：`case IrOp::` 的分布：`ir/ir.cpp` 76、`backend/ops.cpp` 62、`ir/verify.cpp` 21、`backend/regalloc_temp.cpp` 28、`opt/loop.cpp` 37、`opt/fold.cpp` 32；加一条 IR 指令的历史成本 **16 个文件**（`18b21bb6`）。`Operand::kind` 的设计意图（`ir/types.h:24–38`）是「debug 构建里断言 kind 与 op 匹配」，实际只有 `ir/ir.cpp:114` 在 `PYADAMAS_IR_CHECK=1` 时查，且 `docs/ir-verify.md:53` 自认「基本不会报」；`verify.cpp:159` 明确不信任 kind。
**`lower/ops_map.h` 的判读**：名字像「IR 算子语义表」，实际内容是 `Tok→BinKind/CmpKind`、`aug_to_bin`、`ConstVal/as_const` 与 `ClosureMeta`（`lower/ops_map.h:13–127`）——它是「降级器内部的前端→IR 小工具头」，不是 op 注册表（真正的 op 语义表是本项要新增的 `ir/op_roles.h`）。建议改名为 `lower/frontend_map.h` 以免误导；删掉它不会改变任何语义（内容可并入 `impl.h`），保留的 129 行独立头的价值是避免 `impl.h` 继续膨胀。

**根因**：IR 是「带类型的可变槽 SSA 形状」（`docs/ir.md` 的理由成立，不要动），但缺一张**逐 op 的操作数角色表**（哪个字段是 def、哪些是 use、idx 属于哪张表、imm 编码什么），于是角色知识散落在每个 switch 里。
**方案（最小）**：加 `ir/op_roles.h`：`struct OpRole { OperandRole dst, a, b, c; IndexKind idx; bool terminator; bool has_result; }` + `constexpr OpRole kOpRoles[]`。三处消费：`IRFunction::for_each_operand`、`verify.cpp` 的逐一校验、`ir/ir.cpp` 的文本打印统一走表。**不做**大改（不引入显式 use-def 指令类、不上 SSA——`docs/ir.md`/§4 判负）。
**换一种设计（IR 带显式 use-def、每条指令一个类）成本**：≈8–12k 行 IR 层重写 + 全部 24 个 pass 适配，收益（支配关系检查、更强 verifier）可用 op_roles 表 + 支配树增量拿到，不划算。
**成本**：2–3 天（表 62 项 × 4 角色）。**风险**：中低（表写错会让 verifier 误报；先用「现有 677 用例跑 `PYADAMAS_VERIFY_IR=1` 零违规」当验收基线，`docs/ir-verify.md` 已有基线）。**验收**：`verify_ir` 覆盖「ty 与 vreg_ty 一致」「operand 角色」；删掉 `Operand::kind` 或让它成为 verify 的权威输入二选一。

### A7 · 降级器是「一个 250 方法的大 builder」，RC 所有权约定只在注释里（严重度：中高）

**证据**：`lower/impl.h` 679 行、`class Lowerer`（:46）约 250 个成员函数声明、26 个数据字段、被 71 个 TU 传递 include；所有权约定「槽/全局/字段/列表元素持有引用；load/field.get/list.get 只是借用；每个新堆值 rc=1 进临时栈，语句边界统一清理」写在 `impl_rc.h:8–11`。`slot_owned`/`move_fresh`/`push_temp`/`retain_for_store`/`release_slots` 的约定散见该文件注释（:29–46、:267–301、:319–328）；`verify.cpp` 对 `slot_owned` 只有一条「owned ⇒ 堆/unknown」检查。
**判断**：**正面**：字段数已从 `docs/modularization.md` 记录的 97 降到 26（第 1/2 步拆分生效，不要重做）；`impl_rc.h` 把 RC 原语集中成一节，比散落好得多。**负面**：它是「自由函数集合 + 约定靠自觉」，不是「隐藏 RC 细节的 builder」——调用者仍要自己决定 `move_fresh`/`push_temp`/`release_*` 的时机，6 套跨语言数字 kind 协议（`impl_rc.h:136,147,199,211,220,230`）没有任何编译期或闸门检查。
**根因**：RC 插入本质是数据流问题，但当前是单遍源码序 + 手工记账，为了性能（避免临时值/水位开销）保留了手工快路径。
**方案（最小，不改算法）**：① 把 6 套 kind 收敛到 `lower/rc_kinds.h` 的 `enum class`，并在 `runtime/rt_internal.h` 加 `static_assert` 或生成一个 `rc_kinds_check.c`（C11 `_Static_assert`）对齐数值——跨语言协议变成可编译检查；② 给 `move_fresh`/`push_temp` 增加 debug 计数平衡断言（`fresh_vregs` 与 `rc_pushes` 已有计数，补「函数出口 fresh 必须为空」）；③ 不重提 `Lowerer` 拆分（`docs/modularization.md` 第 4 步已排期，重复提案违反纪律）。
**成本**：2 天。**风险**：低（只加断言/枚举）。**验收**：全量用例开 debug 断言零触发；`rc_kinds` 两侧数值失配时编译失败。

### A8 · RtFn 注册表：773 条单一来源基本成功，缺口在「C 原型 arity」（严重度：低，正面为主）

**证据**：`rtfn.def` 773 条；`rtfn_names.h` 由 `tools/gen_rtfn.py` 生成 773 个 case；`backend/call_rt.cpp` 773 个 case；4 道检查（`--check-enum`/`--check-runtime`/`--check-groups`/`--check`）挂在 `tests/check_size.sh:93–108`。这是全仓库**唯一**一条「数据文件 → 生成物 → 多消费方」完整闭环。
**缺口**：① `--check-groups` 只比对 `.def` 的编组与 `call_rt.cpp` 的 case 分组，不比对 `runtime/rt_internal.h` 的**函数原型 arity**——`FileOpen` 的 N2 bug（`call_rt.cpp` 注释：误放 i4 组，newline/closefd 读到垃圾）正是这类错误，而现有闸门查的是错误发生后的结果；② 返回类型/float 参数顺序无检查（注释里的 `-> f64` 是文档）。
**方案（最小）**：扩展 `gen_rtfn.py`：从 `runtime/rt_internal.h` 的 `pa_*` 原型正则抽取参数个数，与 `.def` 编组 `i1..i6/f1..f3/none` 的 arity 比对（不要求类型精确，只要个数）；放进同一处闸门。
**成本**：半天。**风险**：低（正则漏判的函数加入白名单）。**验收**：故意把一个 `i4` 改成 `i5`，闸门报红。

### A9 · `StrOp` 与运行期 case 编号是**无检查的位置 ABI**（严重度：高，最便宜的高价值修复）

**症状**：`enum class StrOp`（`ir/ops.h:64`）的注释写「序号必须与 `runtime/rt_obj.c` 的 `pa_str_method` 一致」——路径已过期（实现实际在 `runtime/rt_str.c:1518`），且没有脚本检查。运行期 `switch (op)` 用裸数字 `case 0:`…`case 41:`，42 个枚举值里 33=`Decode` 无 case、23–27 是共享实现的多标签。
**后果**：在枚举**中间**插入一个方法（最自然的写法）会静默地把之后全部方法串号——`upper` 调成 `lower` 这类错值不会崩，只会输出错。对照：RtFn 有 4 道检查，StrOp 一道也没有。
**方案（最小）**：`tools/check_str_ops.py` 20 行：从 `ops.h` 抽枚举顺序，从 `rt_str.c` 抽 `case N:`，输出「枚举项 i ↔ case i 注释是否匹配」，接入 `tests/check_size.sh`。中期若做 A5 的 `builtin_methods.def`，让运行期侧也由生成器产出 case 标签（`#define PA_STR_UPPER 0` 这类），把位置耦合变成符号耦合。
**成本**：脚本半天；生成器化 2–3 天。**风险**：零（只加检查）。**验收**：在 `StrOp` 中间插一项，闸门立即报红。

### A10 · 错误模型 6 种载体，没有共享的「位置/诊断」抽象（严重度：中）

**证据**：`LexError`/`ParseError` 是异常且只带 `(line,col)`（文件由调用方拼）；`Diag`（`tc_state.h:12`）与 `LowerError`（`lower.h:19`）字段完全同构 `{line,col,msg}` 却是两个类型；contract 检查返回 `vector<string>`（无位置，`main.cpp:183` 按 `0:0` 报告）；运行期是 `pa_panic*`（7 处，靠 DWARF 定位）。统一渲染只有 `driver/util.cpp:82` 的 `report(path, source, line, col, msg)`。
**判断**：四套积累模型（异常/收集/返回列表/直接退出）本身**合理**——`docs/architecture.md:45,99–110` 的解释（词法语法首错即停，类型/降级一次报完）成立，不要统一成一种控制流。**问题只是「诊断值」没有共享类型**，导致：无位置诊断、severity/错误码/warning 无处安放、contract 与 Diag 的渲染路径各写一遍。
**方案（最小）**：`common/diag.h`：`struct Loc {uint32_t file=0, line=0, col=0;}` + `struct Diagnostic {Loc; Severity; std::string code; std::string msg;}`；让 `Diag`/`LowerError` 变成 `Diagnostic` 的别名（或直接用），`Lex/ParseError` 携带 `Diagnostic`，contract 返回 `vector<Diagnostic>`。**不改**控制流（异常/收集策略不动）。
**成本**：2–3 天（约 15 个文件）。**风险**：低。**验收**：`grep -rn '0:0: error'` 消失；warning 机制可加而不改调用点；输出格式与现有测试快照一致。

### A11 · 反向依赖逐条判读：哪些是「合理下沉」，哪些是「职责错位」（严重度：高）

| 边 | 次数 | 判读 | 最小修法 |
|---|---|---|---|
| `typecheck → driver`（`driver/build.h`） | 14 个 `.cpp` | **职责错位（历史 umbrella include）**。只有 3 处真用到 `build.h` 的声明；`typecheck/stmt.cpp` 删掉该 include 后 `-fsyntax-only` 通过。这使 typecheck 通过 `build.h` 间接依赖 `Program`（19 个开关）与 IR。 | 把 `builtin_module`/`reject_message` 声明移到 `typecheck/builtin_decl.h`；删 11 处 include。**成本 0.5 天**。 |
| `ir → typecheck`（`ir/types.h:12`、`ir/module.h:15`） | 2 | **混合**：IR 需要 `TypePtr/ClassInfo/FuncInfo`（合理），但 include 的是**整个 TypeChecker**（765 行）并传递到 AST/parser/cimport（`typecheck/typecheck.h` 头部 include `common/ast.h`、`cimport/cimport.h`、`syntax/lexer.h`、`syntax/parser.h`）。 | R1 的类型内核下沉；`ModuleInfo` 需要的 `ClassInfo/FuncInfo` 留在 typecheck 但另立轻头。**成本 1–2 天**（R1 的一部分）。 |
| `common → ir`（`tag_defs.h:19`、`block_bitset.h:19`） | 2 | **层级倒置**：common 是最底层却 include IR，形成 `common↔ir` 环。原因是 `TyKind` 定义在 typecheck。 | R1 后变成 `common → common/type.h`，环消失。 |
| `opt ↔ backend` | 10 + 2 | **代码放错目录**：`opt/vect_planner*` 是后端（直接用 `AsmGen` 的 `op_imm/op_reg/mreg_operand`、是 `AsmGen` 的 friend）。不是设计耦合，是文件位置错。 | R2 纯移动。 |
| `ir → driver`（`ir/deps_json.h:11`、`ir/deps_json.cpp:9`） | 2 | **工具放错层**：`deps_json` 是驱动侧产物（输出依赖图 JSON），却放在 `ir/`。 | 移到 `driver/`（或 `tools/`）。**成本 0.5 天**。 |
| `lower → opt`（`lower.cpp:5`、`class.cpp:6`、`class_misc.cpp:6`） | 3 | 1 条合理（lower 跑优化管道），2 条**死 include**（class/class_misc 无 opt 符号引用）。 | 删 2 条 include。 |
| `typecheck → ir` | 25 | **合理**：typecheck 用 `ModuleInfo`（跨模块接口）；但方向使 `typecheck` 与 `ir` 谁在下面的问题变复杂。 | 长期：`ModuleInfo` 属于「接口层」而非 IR；R1 之后可把 `module.h` 的接口模型独立成 `iface/`。**P2**。 |
| `cimport → typecheck`（`native_sigs.h:54`） | 1 | **合理且被低估**：pysig 复用前端 parser + `TypeChecker::parse_annotation_for_decl`，保证「类型语法只有一份」（`native_sigs.h` 头部注释明确列为设计目标）。代价是 cimport 在依赖序上高于 typecheck。 | 不改；在 `docs/architecture.md` 的依赖图里显式画这条边并说明。 |
| `backend → ir` / `driver → *` | 9 / 全部 | 合理。 | 保持。 |

**根因**：`check_layers.sh` 只列了「向后禁止」7 条，**依赖图的正向部分从未被枚举**，所以「common↔ir 环」「opt↔backend 双向」「typecheck→driver」都能长期存活。
**方案（最小）**：把 `check_layers.sh` 扩成「允许边白名单」的全量检查（约 12 条允许边，其余全部报错），并在 `docs/architecture.md` 同步画图。**成本 0.5 天**，但会把 A11 表中的所有问题变成 CI 红。

### A12 · 开关治理：91 个唯一环境变量、19 个 `Program` 开关，每个都要手工参与缓存失效（严重度：中）

**证据**：见 §1 #21。`driver/build.h` 的 `Program` 是一张 145 行的「开关 + 缓存键」混合体：每个 flag 注释都写「必须写进模块缓存清单参与失效」（如 `zero_cost_exc`/`ra_opt`/`vect`/`loop_opt`/`inline_opt`/`borrow_opt`/`str_iadd`/`list_suffix`/`type_tags`/`lang_gaps`/`big`），新增一个开关要同时改：`main.cpp`（解析）、`build.h`（字段）、`build_cache.cpp`（manifest 行）、`program_opts.cpp`（按需探测）。这是**抽象税在元层**：为了做实验，实验设施本身也在产生耦合。
**判断**：`docs/experiment-switches.md` 的「每个开关三种结论（默认开/保持 opt-in/删代码）」治理制度是**优秀的**；缺的是结构支持。
**方案（最小）**：把「实验开关」收敛成一张 `FeatureFlag` 表：`{env name, Program 字段指针, manifest key, 默认值, 说明}`，`main.cpp`/缓存清单/`--help` 全部由表驱动。新增开关 = 表里一行。**成本**：2–3 天（约 20 个开关先迁移，不需要一次全迁）。**风险**：中（缓存失效漏一个 = 静默旧产物；用「迁移前后 manifest 逐字节一致」验收）。**验收**：新增一个 test flag 只改表；`grep 'manifest' build_cache.cpp` 不再出现 flag 列表。

### A13 · 抽象税汇总：三条扩展路径的真实文件数（严重度：中，结论导向）

| 场景 | 历史 commit / 现状 | 文件数 | 必跑闸门 | 税评 |
|---|---|---|---|---|
| 加一个 str 方法（已有名字集合内） | `364a9089`（swapcase） | **4**（ops.h、method_str.cpp、rt_str.c、测试） | check_size + 套件 + difftest | **低**（若走 A9 的 .def 生成可再降） |
| 加一条 IR 指令 | `18b21bb6`（IndexLoadUnchecked） | **16**（src 11：ir.h/ir.cpp、codegen 3、lower 5、tests/docs） | 全套 + difftest + 12 基准 | **中高**（op_roles 表可降到 ~6） |
| 加一种静态类型（TyKind） | `32cc2124`（Big） | **32** | 全套 + difftest + ASan（运行期表示变化） | **高**（R1 + traits 可降到 ~8） |
| 加一个 native 模块函数 | 现状机制 | **4–5**（pysig、rtfn.def、rtfn.h、call_rt.cpp、runtime C） | 生成物 4 检查 + 套件 | **低**（机器可查，格式固定） |
| 改一个类字段布局 | `41da443d`（dl 元数据）/`a960474b`（MI thunk） | 3–6 | 全套 + difftest + 接口版本 bump | **中**（A4 收敛后更低） |

结论：**税不是均匀的**。数据驱动路径（native/pysig、RtFn）的税已经很低；「代码分支驱动」路径（内建方法、IR op、TyKind）的税高，而且高的部分**主要来自缺少表**，不是来自语义复杂度本身。

### A14 · 跨模块类元数据三套表示：必要物化，但编码规则藏在负数下标里（严重度：低）

**证据**：`ClassAncestor {module,name,qualname}`（typecheck）→ `IRClassExtBase {vtable_symbol, own_slots_symbol, qualname}`（IR）→ 运行期 mirror 元数据；`IRClass::mro` 用「负数下标 = -(ext_bases 下标+1)」编码本地类与导入祖先的交错（`ir/types.h:352`）；`IRNamedMethod::flags` 用 6 个 bit 位编码「有 float 形参/float 返回/varargs/kwonly/kwargs/不可动态调用」（`ir/types.h:325`）。
**判断**：**三套表示是分别编译的必然**（定义模块导出符号，导入方物化 mirror），不是抽象税；扣分点是位域和负下标编码只活在注释与 codegen 的位运算里，`backend` 侧没有具名常量。
**方案（最小）**：`ir/types.h` 里把 flags 改成 `struct MethodFlags {bool has_f64_param:1; ...}` 位域或具名常量 `kNamedMethodHasFloatParam = 1<<0`；`mro` 的负数编码加 `static int32_t ext_ref(int i)`/`bool is_ext(int32_t)` 访问器并在 `module.cpp`/`codegen` 统一用。**成本 0.5 天**。**风险**：纯可读性改动，须保证 asm 逐字节不变。

---
## 4. 目标状态与迁移序列

### 4.1 目标状态（可验收的三句话）

1. **两个跨阶段概念各有一份真相**：类型内核（`TyKind/Type/traits`）在 `common/`，签名声明（`.pysig`/内置声明）有明确优先级与生成物；其余层只做投影，不做二次定义。
2. **模块边界=白名单**：`check_layers.sh` 从「禁止 7 条」变成「允许全部边」，任何新反向边在 CI 立刻红；`opt↔backend`、`common↔ir`、`typecheck→driver` 归零。
3. **不变量可执行**：IR 每条指令的角色与类型一致有 verifier；跨语言数字协议（StrOp/RtFn/RC kind）有生成器或 check 脚本；诊断有共享 `Loc`。

### 4.2 P0（不改变任何产物/语义，0.5–1 天级，先做能解锁检查的）

| # | 动作 | 收益 | 依赖 | 验收 |
|---|---|---|---|---|
| P0-1 | 删 11 处 `typecheck/*.cpp` 的 `driver/build.h`；把 `builtin_module/reject_message` 声明移到 `typecheck/builtin_decl.h` | typecheck 不再依赖 `Program`；为全量白名单减一条大边 | 无 | `grep -rl driver/build.h src/typecheck` 只剩 0–2 个真使用点；构建通过 |
| P0-2 | 删 `lower/class.cpp:6`、`lower/class_misc.cpp:6` 的 `opt/opt.h` | 少 2 条假反向边（实测无符号引用） | 无 | 构建通过；`grep -n 'opt_' src/lower/class*.cpp` 为空 |
| P0-3 | `opt/vect_planner*`（2929 行）移到 `backend/`，拆 `friend` | 消掉 `opt↔backend` 双向 12 条边；模块图恢复单向 | 无 | 12 基准 asm 逐字节不变；check_size 通过 |
| P0-4 | 新增 `tools/check_str_ops.py` 接入 `tests/check_size.sh` | 把无检查的位置 ABI 变成闸门 | 无 | 故意中间插项→闸门红 |
| P0-5 | 扩 `check_layers.sh` 为允许边白名单（仅在 P0-1..P0-3 之后才能全绿） | 反向依赖不再能悄悄存活 | P0-1..P0-3 | 全仓检查通过；人为加一条 `ir→driver` 会红 |

P0 的排序理由：P0-1/2/3 是把**已经违规但便宜的边**清掉，P0-5 才有意义；否则白名单会立刻大面积红，无法合入。

### 4.3 P1（1–3 天级，改变结构但不改变默认产物）

| # | 动作 | 收益 | 依赖 | 验收 |
|---|---|---|---|---|
| P1-1 | 类型内核下沉 `common/type.h`（`TyKind/Type/TypePtr/工厂/type_eq/is_unknown` + `ir_is_heap`） | 扇入 184→估算≈60；`common↔ir` 环消失；IR 不再看见 TypeChecker/AST | P0-1（少一条反向边，迁移冲突面更小） | 全 TU `-fsyntax-only`；默认 12 基准 asm 逐字节不变；传递扇入数字重跑 |
| P1-2 | `ty_kind_traits` 表（heap/tag/wire/name） | 新增 `TyKind` 32→≈8 文件；`static_tag_of`/`ir_is_heap`/`type_name`/wire 标量分支收敛 | P1-1 | 新加一个 only-标量 kind 的演练：只改 enum+traits+runtime+测试 |
| P1-3 | `ir/op_roles.h` + verifier 扩到「操作数角色 + ty 一致性」 | 补 `docs/ir-verify.md` 已列的已知未覆盖；新 IR op 16→≈6 文件 | 无 | 现有 677 用例 `PYADAMAS_VERIFY_IR=1` 零违规（已有基线）；故意写坏一条指令能报 |
| P1-4 | `common/diag.h` 统一诊断值（不改控制流） | contract 的 0:0、warning/错误码有位置；`Diag`/`LowerError` 去重 | 无 | 输出格式与现有测试一致；`grep '0:0: error'` 消失 |
| P1-5 | 布局派生量函数化（`instance_bytes`/`layout_fields`）+ 接口导出租给 typecheck | A4 的 4 个二次解释点收敛到 1；`ir/module.cpp` 不再读 `ClassInfo::layout_base` | 无（接口格式 bump 21） | 跨模块继承用例全过；旧/新 asm 同程序 `cmp` 一致 |
| P1-6 | `FeatureFlag` 表（先迁 `Program` 的 19 个 bool） | 新增实验开关 = 表一行；缓存失效不再人肉 | 无 | 迁移前后 manifest 逐字节一致；新增 test flag 只改表 |

### 4.4 P2（1 周级，最后做；依赖 P0/P1 的结果）

| # | 动作 | 依赖 | 说明 |
|---|---|---|---|
| P2-1 | `builtin_methods.def` + 生成 typecheck 名字/arity 表、lower dispatch 表、运行期 case 标签 | P0-4、A5 的 `check_sigs.py` | 把内建方法三份拷贝收成一份；运行期 C 仍手写，但编号由生成器给出符号常量 |
| P2-2 | 把 `ModuleInfo`/`ImportedClass` 从 `ir/` 拆出为 `iface/`（或 `common/iface.h`） | P1-1 | 让 `typecheck→ir` 25 条边变成 `typecheck→iface`；IR 与 typecheck 互相不再 include |
| P2-3 | wire 编解码生成化（从 traits/类型定义生成 enc/dec） | P1-2 | 手工 tag 已迭代 20 版，能走；是否值得生成需要 owner 权衡（见 §6） |
| P2-4 | `operator int32_t()` 隐式转换删除（Operand 迁移收尾） | P1-3 | `ir/types.h:57–62` 自述是过渡手段；删掉后漏写 kind 变编译错误 |
| — | Lowerer 拆分（第 4 步） | — | **不在本报告排期**：`docs/modularization.md` 已列为第 4 步，重复提案违反评审纪律；本报告只补 RC 约定检查（A7）作为拆分前的前置安全网 |

### 4.5 依赖链（先做什么才能解锁什么）

```
P0-1/2/3（清边） ──► P0-5（全量白名单闸门）──► 后续任何 include 改动都有自动验证
      │
      └─► P1-1（类型内核）──► P1-2（traits）──► P2-3（wire 生成）
                                  └─► P2-2（iface 拆分）
P0-4（StrOp check）──► P2-1（builtin_methods.def 生成器）
P1-3（op_roles）──► P2-4（删隐式转换）
P1-4（Diag）/P1-5（布局）/P1-6（flag 表）互相独立，可并行。
```

---

## 5. 保留清单：哪些设计是对的，明确不要动

| 抽象/结构 | 为什么对 | 不要做什么 |
|---|---|---|
| 七阶段单向流水线 + 三种错误控制流（异常/收集/退出） | `docs/architecture.md:45,99–110` 的不对称论证成立：词法语法首错即停，类型/降级一次报完；四套控制流不是错误，缺的只是共享的**值类型**（A10） | 不要统一成单一异常模型；不要为了「一致」把 typecheck 改成抛异常 |
| `ClassInfo` 是布局唯一真相 + `Type::cls` 裸指针 | 字段布局/vtable 槽/MRO 都在 `ClassInfo`；裸指针避免 `shared_ptr` 环，且 `alive` 调试断言存在（`types.h:126–130,445–451`） | 不要改成 `shared_ptr`（成环）；不要为 A4 的 4 个漏点重做布局系统，函数化派生量即可 |
| `TypePtr = shared_ptr<Type>` + 标量单例池 | 指针等值 = 类型相等（`type_eq` 先比指针），标量单例让判断便宜且稳定；`locked`/双重 `sub` 语义有注释（`types.h:120–148`） | 不要改 value semantics/arena（A3 已论证另一个量级）；不要删单例 |
| 「不是 SSA，是可变槽位 + vreg」 | `docs/ir.md:13` 有实测：普通函数 202 个 vreg、0 个多重定义——vreg 天生 SSA 形状，只差槽位层；上 SSA 的收益大半已由稳定 `Inst::id`/`Block::id`/`block_by_id` 拿到 | **明确不复提案 SSA/phi**；也不重提图着色/LiveInterval 第三层（`docs/next-round-plan.md:365` 已判负并删除） |
| `Operand` 带 tag 的**方向** | 让索引语义自文档化，为 verifier 铺路；隐式转换是刻意的渐进迁移（`ir/types.h:24–38`） | 不要回退到裸 int32；也不要在没有 op_roles 表之前强行删隐式转换（P2-4 排最后） |
| `rtfn.def` + `tools/gen_rtfn.py` 的 4 道检查 | 全仓唯一「数据文件→生成物→多消费方+机器检查」的完整闭环；正是 A9/A8 想推广的模式 | 不要再手写第二个 RtFn 表；新运行时函数必须走 `.def` |
| `stdlib/sigs/*.pysig` 复用前端 lexer/parser/annotation | 「类型语法全项目只有一份」（`native_sigs.h` 头部设计目标）；路径即模块名，杜绝声明名/文件名不一致；失败硬退出 | 不要为 pysig 另写一套类型语法；不要把 native 实现搬回 C++ 硬编码 |
| 二进制模块接口 + FNV-1a + `kModuleFormatVersion=20`/`kModuleAbiVersion=2` + 解码 fail-fast | 接口 hash 可复现（源路径不进接口）、版本不匹配即重编、未知 tag 直接抛（`ir/module.cpp:650`）——比 JSON/text 接口可靠 | 不要改成可读格式（会引入解析歧义/性能税）；不要跳过版本 bump |
| 模块严格 contract（0.872 起默认开） | 把「unknown 作为 top type」限制在模块内部，导出面禁止隐式 unknown（`docs/contract-migration.md`）；这是 A2 的边界补丁，方向正确 | 不要因为 A2 的谓词问题弱化 contract |
| `check_size` 1200 行硬限 + 函数 300 行警告 + `docs/modularization.md` 五步制度 | 所有文件已 ≤1200；历史拆分 40+ 次、每次都有 asm/测试验收记录；第 2 步 5/7 完成 | 不要重提「按目录按阶段分」之前的旧状态；第 3/4/5 步按既有计划推进即可 |
| 实验开关「默认开/保持 opt-in/删代码」三结论制度 + 判负文化 | `docs/experiment-switches.md` 逐条有证据与触发条件；`next-round-plan §3/§4` 的判负清单避免重复踩坑 | 不要给已判负项（RA_OPT 默认化、NaN-boxing 默认、GC 阶段 2、IVSR、0.719 定值分析等）重新排期 |
| pass 注册点 + `opt_stats_run` 统计（24 个 pass） | 优化遍有统一注册与「哪些遍真改了 IR」的统计（`src/opt/opt.cpp`）；这是 pass 管理的基础设施 | 不要绕开注册点直接调用单遍；新 pass 应带 stats 名字 |
| `typecheck/query.h + join.h + promote.h` 的规则集中 | 类型判定/显示/join/提升规则各自一个头，`types.h` 末尾按序 include（`types.h:1119–1123`），规则没有散落 | 不要在业务文件里再写第二份 assignable；A2 只改谓词 API，不动规则本体 |

---

## 6. 开放问题（需要 lead/owner 拍板，≤5 条）

1. **类型内核下沉是否值得做？** 它会让一次「改 `typecheck/types.h`」从 184 个 TU 重编译（`docs/modularization.md` A5 实测改 `backend/core.h` 一行 = 31 TU/55s）降到约 60 个 TU；代价是 1–2 天纯移动 + 一次全量重编译窗口。若近期要冻结架构，收益仍在；若只做 0.954 收尾，也可只做 P0 的低风险部分。**建议做 P1-1**。
2. **`opt/vect_planner` 是「搬去 backend」还是「架构上承认 codegen-planning 阶段」？** 纯移动不改一句逻辑；但文档里的七阶段图需要同步（否则下一个人又会把向量化器放回 opt）。这取决于 owner 是否想改 `docs/architecture.md` 的阶段定义。
3. **内建方法要不要上 `builtin_methods.def`（1–2 周）？** 收益：消掉 typecheck/lower/runtime 三份签名拷贝 + A9 的位置 ABI；成本：新生成器 + 40×4 方法条目迁移 + 运行期文件改标签。若短期不打算大改内建方法，退化为「只加 check 脚本」（2 天）也够。
4. **模块接口 wire 格式继续手工编号还是生成化？** 手工编号已到 `kModuleFormatVersion=20`，每次加类型手动分配 tag（当前 0..47，有跳号）；生成化能消除 enc/dec 不同步，但需要引入「类型定义的 DSL/反射」。`docs/next-round-plan.md` 没排过这项，属于新决策。
5. **`PYADAMAS_VERIFY_IR` 是否在 dev/debug 构建默认开？** 它已在 `tests/run_tests.sh:44` 全量跑（基线零违规），但每次编译多一次全函数扫描。是否默认开取决于【C 组】编译时间常数与 owner 的 CI 预算。

---

## 附录 · 复现命令

```bash
# 1) 传递 include 扇入（211 个 .cpp；方法：#include 图 BFS 闭包）
python3 - <<'PY'  # 见本报告评审时脚本 /tmp/fan_in2.py；核心是 BFS 后统计 header 命中的 .cpp 数
PY

# 2) 反向依赖
grep -rl '#include "driver/build.h"' src/typecheck | wc -l          # 14
grep -rn 'typecheck/typecheck.h' src/ir/*.h                          # ir/types.h:12, ir/module.h:15
grep -rn 'friend' src/backend/impl.h | head                           # :203,:207 VectPlanner
for d in common syntax typecheck ir lower opt backend driver cimport; do ...; done  # 目录边统计（本报告 §1 #7）

# 3) 类型概念基数
awk '/enum class TyKind/,/^};/' src/typecheck/types.h | grep -c '^    [A-Z]'   # 61
grep -c 'case TyKind::' src/ir/types.h src/typecheck/query.h src/lower/impl_util.cpp src/ir/module.cpp

# 4) 位置 ABI（A9）
# ops.h 的 StrOp 顺序 vs rt_str.c:1518 pa_str_method 的 case N——见报告 §1 #15 的比对脚本思路

# 5) 生成物闭环（A8，正面）
grep -c '^RTFN(' src/ir/rtfn.def                                    # 773
python3 tools/gen_rtfn.py --check-enum && python3 tools/gen_rtfn.py --check-groups \
  && python3 tools/gen_rtfn.py --check-runtime && python3 tools/gen_rtfn.py --check

# 6) 变更税（A13）
git show --stat --oneline 364a9089   # str.swapcase: 4 files
git show --stat --oneline 18b21bb6   # 新 IR 指令: 16 files
git show --stat --oneline 32cc2124   # TyKind::Big: 32 files

# 7) 开关面（A12）
grep -rhoE 'PYADAMAS_[A-Z0-9_]+' src | sort -u | wc -l               # 91
grep -rhoE 'PYADAMAS_[A-Z0-9_]+' runtime | sort -u | wc -l           # 129
grep -ohE 'PYADAMAS_[A-Z0-9_]+' docs/experiment-switches.md | sort -u | wc -l  # 33

# 8) 层检查现状
grep -n '^check ' tools/check_layers.sh                              # 7 条
```

> 说明：本报告的「事实」均可由上述命令或 `path:line` 复核；「判断」是评审意见；「建议」的成本为**估算**，未在实际分支上验证。
