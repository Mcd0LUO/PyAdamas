# 16 — P2-2 并行设计：import 的 needs_dict 与函数级 codegen（2026-12-09）

> 结论先行：
> ① 带 import 模块的 emit 不能靠「加锁/原子」修：`ClassInfo::needs_dict` 是**跨模块共享可变状态**，front 与 lower 两个阶段都写，写后可见性就是串行语义（本文 §2 有实测）。
> ② 确定性路线只有一条：**每模块独立需求集合 + 全局单调合并（一次求最小不动点）**；`DAG 逐层不动点` 与它收敛到同一个 U，等价且没必要。
> ③ 函数级 codegen 的 IR 独立性成立，但被三个模块级单调量（fresh_label / lsda_index / dbg_entries）耦合，实测收益上限仅 ≈13%（单模块 1000 函数）；**先做模块级 codegen 并行**，函数级留到单文件延迟成为目标之后。
> 本文只做设计与 spike 证据；不改默认路径、不加开关。

## 1. 事实基线

- 流水线（`src/driver/build.cpp`）：`build_unit = front(parse+typecheck+接口) → emit(lower+opt+codegen) → finish(as+接口/manifest 落盘)`。默认 JOBS=1 全串行；`PYADAMAS_JOBS>1` 只并行 finish（as）；`PYADAMAS_JOBS_EMIT=1` 只把**无 import 的自包含模块**整段放 worker（build.cpp:660-724）。
- `p.order` = 依赖后序 DFS，且同一模块的多个依赖按**名字排序**（build.cpp:196 `std::map`）→ p.order 确定性、与源码 `import` 书写顺序无关。
- 实测墙钟（本机 48 核，JOBS 上限 8，`--rebuild`，合成语料放 /tmp；`PYADAMAS_TIMING=1` 只做诊断）：

| 语料 | JOBS=1 | JOBS=8 | JOBS=8+EMIT=1 |
|---|---|---|---|
| flat 128（自包含、每模块 1 类 2 函数） | 1.95s | 0.43s | 0.37s |
| flat 128（全部 import base） | 1.62s | 0.37s | 0.39s |
| heavy 64（每模块 12 类、24 个方法 + 12 函数，全部 import base） | 2.96s | 0.80s | 0.82s |
| heavy 64 自包含孪生（同函数体、去 import） | 2.88s | 0.78s | **0.57s** |
| 真实 stdlib 小程序（3 个 py 模块） | 0.15s | 0.12s | 0.14s |

- 结论：emit 并行收益 ∝ 每模块 emit 占其生成成本的比例。heavy 自包含孪生 A/B 给出本 workload 的**收益上限 0.78→0.57s（−0.21s，−27%）**；flat 小模块只有 0.06s。真实小项目的 as/link 占大头，收益近 0。
- 单模块大文件（`asm` 模式实测）：1000 个平凡函数 check 5.6ms / lower 51.5ms / codegen 64.6ms；完整 build 0.44s，其中 `as` 0.21s。

## 2. needs_dict 依赖图（完整）

- 语义：`bool needs_dict`（typecheck/types.h:386）= 实例末尾多一个动态属性 dict 槽。布局在定义模块 lower 的 `collect_classes` 按**本地 ClassInfo 链**算 `dict_off`（lower/lower.cpp:305-308）；运行期经 vtable 元数据 `vt[-5]` 取（runtime/rt_class.c:463-475），无槽时 `pa_attr_set` **直接 panic**（rt_class.c:852-854）。
- 跨模块共享：`from m import C` 直接把定义模块 `ModuleInfo::classes[name].cls` 指针绑进类型（typecheck/stmt_import.cpp:243-245），而 `program_module` 对同一模块始终返回 `p.units[m]->info`（driver/build_units.cpp:23-46）→ **同一接口记录被所有导入方共享（不是拷贝）**；例外是二段导入：A→B re-export 时 B 的 front 会在 B 的 info 里新建一份 flat 副本（build_units.cpp:114-260）。
- 写点 10 处（全部 `= true`，只增不减）：
  - front 4：typecheck/builtin.cpp:496（非字面量名）、:520（hasattr 缺静态成员）、:545（setattr 缺）、:556（getattr 带缺省且缺）；
  - lower 6：lower/builtin/builtin_reflect.cpp:456/509/539/572、lower/expr_assign.cpp:637、lower/expr_assign_target.cpp:408。
- 读点 9 处：front 3（typecheck/expr_attr.cpp:386、typecheck/stmt.cpp:509、typecheck/builtin.cpp:562）；lower 2（lower.cpp:306 本地子类布局、builtin_reflect.cpp:617 `vars()` 合并 dict）；接口导出 2（build_units.cpp:129-130 二段导入 re-export 时拷贝、check.cpp:89 check 侧平铺）；序列化 2（ir/module.cpp:757 编码 / :905 解码，格式 v11→v12）。
- 当前串行默认的可见性规则：**p.order 中更早模块 front/lower 的写入，对更晚模块的 front/lower 可见**；后写者不可见则报 E2001/走静态路径。
- spike 实证（prebuilt `build/lead/pyadamas` 0.952，源码放 /tmp，未进仓）：
  a) 同一对模块只改**文件名**（写者 `mod_aaa`/`mod_zzz2`，只影响 p.order 中位置）：写者在前 → 编译通过；写者在后 → 后置模块 `o.x` 直接读报 ``'C' object has no attribute 'x'``（typecheck/expr_attr.cpp:386 的 needs_dict 门）。
  b) 写者用 `__getattr__` 类上的 missing-attr 读（front 不写、**lower 写** at expr_assign.cpp:637）：后置模块 `class D(mod_a.C)` 的 asm 随之变——`dict_off` 8→0、dtor/gcrel 有无；运行期由「setattr 打印 5」变 panic。**lower 同样参与可见顺序语义**，所以「只并行 front 之外的 codegen」不足。
  c) 跨模块 setattr 只有在**定义模块自己** needs_dict=true 时正确；导入方写只改共享 flat 记录，改不了定义模块已生成的 vtable → 运行期 `setattr() on an object without dynamic attributes`。→ 任何确定性方案都要回答「需求是否回传给定义模块的布局」。
- 语料覆盖：`tests/modules` 57 个目录里 `setattr/getattr/hasattr/vars(` **0 命中** → 该语义今天无测试覆盖，改动只能靠合成 spike + 全语料 asm/行为对比兜。

## 3. 方案 A：每模块独立需求属性 + 一次全局合并

- 做法：front/lower 不再直接写共享 flat ClassInfo，改为每模块记录 `set<(origin_module, class_name)>` 需求（本地类可立即置位）；所有模块 front 完成后**一次合并**：对每个 flat 记录 + 定义模块的本地 ClassInfo 置位（随后重编码接口）；此后 lower/codegen 只读。
- 确定性证明（三个前提，S0 可审计）：
  P1 **单调**：10 个写点全是 false→true，无清除。
  P2 **写激活与 needs_dict 无关**：写点分支只看 AST/静态类型/字段表/open/complete/是否本地类；读点只影响「unknown vs 报错/动态路径」，不 gate 后续写点。⇒ 每模块需求集 D_m 是 (源码, 依赖接口) 的纯函数，与遍历顺序无关。
  P3 读只依赖合并后的全局值。
  则 U = ∪D_m 是单调系统的最小不动点，与调度无关；串行现状只是 U 的一个 p.order 前缀特例。
- 代价：① 严格实现要**两轮 front**（首轮宽松收集需求，合并后按全局值重跑才能得到一致的诊断/类型）；② 合并后接口字节变化 ⇒ 依赖方 cache key 变化，模式位必须进缓存键（否则跨模式误命中）；③ `check` 侧另有平铺类表（check.cpp:89）要同语义。
- **简化路径（本方案第一刀）**：若 S0 证明「lower 的写点集合 ⊆ front 写点集合」（即 lower 写全是 front 已置位的重复），则只需 front 冻结、lower 只读，**无需两轮 front / 全局合并，产物与现状逐字节一致**。

## 4. 方案 B：DAG 上按 p.order 的确定性不动点

- 定义：在 import DAG 上迭代 F(flag) = flag ∪ {本层各模块在全局可见 flag 下算出的需求}；由 P1/P2，F 单调，迭代 ≤DAG 深度收敛到最小不动点。
- 结论：B 收敛到的就是 A 的 U，**一次合并即可，B 不必要**；只有当「需求激活依赖其他模块需求」（非单调/互相递归）时才需要 B——本分析不满足。
- 若目标是「逐字节复刻串行 p.order 可见性」：写后可见把顺序写死，不存在并行调度。⇒ 「并行」与「与现状完全字节等价」只能取其一，验收里必须写清楚（方案 A/B 对顺序敏感程序会产生**更好但不相同**的产物）。

## 5. 推荐施工序列（每步可独立回退，全部默认关）

- **S0（0.5 人日，零产物变化）**：加诊断开关 `PYADAMAS_AUDIT_DICT_WRITES=1`（diagnostic/codegen=0，registry 登记）：在 6 个 lower 写点写前若 `!cls->needs_dict` 就打印 class + 站点。全套件 + 语料跑一遍，回答 §3 简化路径的前提。回退：删 3 个 cpp 的调用 + registry 一行。
- **S1（1–2 人日）**：front 仍按 p.order 串行 → **冻结**共享 ClassInfo（lower 写转断言）→ lower/codegen 上 worker 池 → finish 并行。收益上限：heavy 孪生 A/B −27%（front 串行会再吃掉其中 5–10%）；flat 小模块 ≈−15%。验收：`JOBS_EMIT=2` 产物与 JOBS=1 **逐字节相同**（S0 成立时可达）+ difftest + ctest + cache_key_test。回退：删新枚举分支，行为等同 =1。
- **S2（3–5 人日）**：方案 A 全量（两轮 front + 全局合并 + 接口重编码 + 缓存键模式位 + 修 §2c 定义模块布局）。验收：mode2 两次运行 asm 逐字节可复现；全语料行为一致，顺序敏感程序单列 diff 清单；全闸门。回退：`PYADAMAS_JOBS_EMIT=2` 默认关、clamp 回 =1。
- **S3（可选）**：front 按 DAG 层并行。front 实测占比低（heavy 1.8%、语料 8%），ROI 低，不建议本轮。

## 6. 函数级 codegen 独立性评估

- **独立的部分**：`IRFunction` 自包含（blocks/vregs/slots/params/ret/eh_regions 全部函数本地）；跨函数引用只经模块级**只读**表（strings/globals/funcs/classes/externs/bigs 下标与 IRClass 元数据）。codegen 无进程级可变状态——唯一 mutable static 是 P1-C2 已改成 `thread_local` 的行解析缓存（backend/core.h:80）。
- **状态机边界**：`AsmGen` = 模块级只读态（`m_`、`global_labels_`、选项、`tag_.tags_enabled`）+ 函数级可变态（`ra_`/`frame_`/`tag_` 位置状态，`emit_function` 开头重建，backend/block.cpp:185-322）。函数体尾部 `.pushsection .rodata`/`.popsection`（scanmask，block.cpp:564-581）是段平衡的，可整体搬进 chunk。
- **必须串行的部分**：全部模块级数据段（strings/bigs/strtab/globals/roots/ready/vtables/meta/own/names 表/静态闭包/del 标志）、每类 dtor+gcrel、生成器 gcrel、动态入口 wrapper、调试名表、callback trampoline、c_lazy、module init/main、EH 表/stack note、最终 `render`。
- **跨函数耦合的 4 个全局量**：① `emit_.label_id`（emitter.h:22-28）：`fresh_label` 从不复位（`Emitter::reset` 无调用点）→ 标签号=全模块发射顺序累积；② `tag_.eh_plans`/`lsda_index`（codegen_eh.cpp:42-47）：函数体内联 `.cfi_lsda .LLSDA<idx>`（eh_emit.cpp:172-174），idx 发射前必须已知；③ `dbg_entries_` 按函数顺序累积、模块尾统一发射（codegen.cpp:749-762）；④ 输出缓冲追加顺序。
- **最小可行子集（推荐先做）**：**模块级 codegen 并行**——即 S1 里 lower 串行后，把「所有模块的 codegen」整体放 worker 池（现有代码注释已宣称 codegen 无跨模块可变状态，本次核实成立）。它没有全局标签/ EH 索引问题，收益见 §1；单模块大文件不适用。
- **函数级若要做**：label 二选一——(i) 精确预算：dry-run 一遍 emit 统计每函数 fresh_label 数 → 标签号与串行完全一致（asm 逐字节不变），代价 codegen 2× CPU；(ii) 函数命名空间 `.L<tag>_<fi>_<n>` + 每函数 label 归零：约 3 行、无 2× 代价，但 asm 与默认串行不同（仅 .L 名，行为/objdump 语义不变），须作为独立模式。EH 的 lsda_index 可按「函数序 + eh_regions 非空」O(n) 预计算；dbg_entries 按函数收集后顺序拼接。**收益上限**：单模块 1000 函数 build 0.44s（as 0.21s、codegen 0.065s）→ 理想 8× 只省 ≈0.056s（13%），且 `as` 仍串行 → 不值得本轮做。

## 7. 未验证 / 风险 / 回退点

- 未验证：S0 的「lower⊆front 写」假设无实测；两轮 front 的语义/诊断变化未量化；接口重编码对缓存命中率影响未测；合成语料≠真实项目（tests/modules 无该语义覆盖）。
- 风险：跨模式缓存误命中（模式位必须进 cache 键与 registry，checker `--strict` 会查）；接口 hash 变化导致相邻模块批量重编；本文数字口径为本机 48 核、JOBS≤8 的墙钟，换机需重跑。
- 回退：所有改动都在默认关的 env 门后；每步闸门 = 「默认路径 asm 逐字节不变 + 全套件/difftest/ctest 全绿」，任一不满足停在 S0。
- 复现要点：`PYADAMAS_TIMING=1 PYADAMAS_JOBS=1 build/lead/pyadamas build --rebuild -o /tmp/x main.py` 看每模块 check/lower/codegen/as；换 `PYADAMAS_JOBS=8`、再加 `PYADAMAS_JOBS_EMIT=1` 对比墙钟；合成语料见 §1 描述（简单循环生成，未进仓）。
