# 模块重组路线（2026-11-22 起）

## 1. 现状基线（实测，2026-11-22）

| 指标 | 值 |
|---|---|
| 源文件 | 124 个 `.cpp` + 49 个 `.h`，共约 73,900 行 |
| 超 1000 行的文件 | 19 个（前几名卡在 1190–1195，紧贴 1200 硬限制） |
| `AsmGen` | 约 300 个方法、**161 个字段**，实现散在 **29 个 `.cpp`** |
| `Lowerer` | 约 224 个方法、**97 个字段**，实现散在 **43 个 `.cpp`** |
| `backend/impl.h` | 1191 行，被 **33 个 TU** include（含 81 处内联函数体） |
| `lower/impl.h` | 1114 行，被 **44 个 TU** include |
| 改 `backend/impl.h` 一行 | 重编译 **33 个 TU，53.7 秒** |
| 改一个普通 `.cpp` | 重编译 **1 个 TU，8.2 秒** |
| 文件级可变 `static` | **1 个**（几乎无全局状态） |
| `codegen` ↔ `typecheck` 反向依赖 | **0**（阶段边界干净） |

**判断**：阶段级（lexer→parser→desugar→typecheck→lower→opt→codegen）是干净的，
问题在**类级聚合**——所有碎片都挂在三个巨型类上。

## 2. 五步计划

- [x] **第 0 步 · 让约束有名有姓**（2026-11-22 完成，见 §3）
- [x] **第 1 步 · 拆头文件**（2026-11-22 完成，见 §5）
      ⚠ 原定验收「改 regalloc 头后重编译 TU ≤ 8」**没有达成，也达不成** ——
      见 §5.1 的更正：单个类的声明拆成几个头不改变重编译代价，那条要等第 2 步。
      实际达成的是「改被搬走的函数体 = 1 个 TU」（54.3 s → 7.9 s）。
- [~] **第 2 步 · AsmGen 拆组合对象**（进行中，5/7）
      ✅ `Frame`（帧布局 + 帧记录）—— 2026-11-22 完成，见 §6
      ✅ `Emitter`（输出缓冲 / 标签号 / 行缓冲）—— 2026-11-22 完成，见 §6.4
      ✅ `TagLower`（tag 影子类型 + 零开销异常状态）—— 2026-11-22 完成，见 §6.5
      ✅ `RegAlloc`（槽/跨块 vreg 提升状态）—— 2026-11-22 完成，见 §6.7
      ✅ `VectPlanner`（codegen_vect* 主体，约 2500 行）—— 2026-11-23 完成，见 §6.8
      ⬜ `RegAlloc`（全局分配 / 扫描 / live range splitting）
      ⬜ `TagLower`（shadow tag / 直调 tag ABI / 零开销异常）
      验收：单类方法数 ≤ 60、字段数 ≤ 40。

      **A5 实测（VectPlanner 抽完后，ccache 关、`-j4`）**：改
      `src/opt/vect_planner_loop.cpp` 一行 = **1 个 TU / 7.76 s**；改
      `src/backend/core.h` 一行 = **31 个 TU / 55.16 s**。这就是「方法搬进
      独立协作对象」相对「方法挂在类体头文件里」的兑现：向量化器主体从
      「改一行 30 个 TU」变成「改一行 1 个 TU」，约 **1:7**。
- [ ] **第 3 步 · 目录按阶段分**：`src/{driver,front,ir,low,opt,gen}/`（纯移动）。
- [ ] **第 4 步 · Lowerer 拆分**（优先级低于 AsmGen：它职责更单一）。
- [ ] **第 5 步 · 换闸门**：1200 行限制保留，新增「单类方法数 ≤ 60 / 字段数 ≤ 40 /
      头文件扇入 ≤ 15」三条结构指标，脚本化进 `tests/check_size.sh`。

## 3. 第 0 步（已完成）：约束有名有姓

### 问题

向量化器的核心判据以前是 `try_vect_loop` 里的匿名 lambda：

```cpp
auto int_ok = [](VK k) { return k == VK::InvI || k == VK::VecI; };
```

它没有名字、没有注释、没有测试，而且**漏了 `VK::J`**（归纳变量）。后果：任何
「j 参与算术」的循环整段判 Fail，持续了多个版本没人发现 —— 直到 0.391 排查
`spectral_norm` 时才发现。

### 做法

| 文件 | 内容 |
|---|---|
| `src/common/intmath.h`（新） | `is_pow2` / `pow2_log2`：标量除法强度削减与向量化判据**共用一份算法** |
| `src/opt/vect_rules.h`（新） | `enum class VK` + `int_operand_ok` / `float_operand_ok` / `index_affine_ok` / `reducible_ok`，每条带「为什么」的注释 |
| `src/opt/vect_rules_test.cpp`（新） | 40 条 `static_assert` 真值表，**每次构建都验证** |
| `backend/vect.h` | 枚举改成 `using VK = vect::VK;`，类内写法不变 |
| `backend/vect.cpp` | 两个 lambda 换成具名判据 |
| `backend/div.h` | `pow2_log2` 不再自己实现，复用 `common/intmath.h`（保留 uint64 域与 2^63 边界） |

### 验证

- 反向验证：故意把 `VK::J` 从 `int_operand_ok` 删掉 → 构建**立刻** `static assertion failed`；
  恢复后重建通过。这条规则从此不可能再被静默改坏。
- 行为中性：12 个基准输出与 CPython 全一致；matmul 指令数 10,605,901 → 10,605,949
  （+48 条，链接/对齐噪声）；向量化触发数不变（matmul 4、spectral_norm 2、470=44、472=41）。
- 闸门：369 ran ok、difftest 348/0、check_size 通过。

## 4. 度量口径

改前改后都按这两条量，别用「感觉」：

```bash
# 改一个头文件的重编译代价（关 ccache，否则看不出真实增量）
cp src/backend/impl.h /tmp/b; echo "// x" >> src/backend/impl.h
CCACHE_DISABLE=1 /usr/bin/time -f "%e 秒" cmake --build build/lead -j4
cp /tmp/b src/backend/impl.h

# 类规模
awk "/^class AsmGen/,0" src/backend/impl.h | grep -cE "^\s+[A-Za-z_:<>,\* &]+ [a-z_][A-Za-z0-9_]*\s*(=|;)"
```

**注意**：`touch` 不会触发重编译（ninja 按 mtime 判），必须真改内容；
而且改完要恢复内容再量下一个，否则恢复动作本身会让下一次测量失真（踩过）。
## 5. 第 1 步（已完成）：拆 `backend/impl.h`

### 5.1 先更正一条错误的验收标准

路线图原本写「拆完头文件后，改 regalloc 相关头只需重编译 ≤ 8 个 TU」。
**这条是错的**：一个类的声明拆成几个头文件，不会减少重编译 —— 任何实现该类
任一方法的 TU 都需要**完整的类定义**。实测确认：

| 改动 | 重编译 | 耗时 |
|---|---|---|
| 改被搬走的函数体（`backend/impl.cpp`） | **1 个 TU** | **7.9 s** |
| 改薄壳 `backend/impl.h` 一行 | 30 个 TU | 55.0 s |
| 改 `backend/regalloc.h` 一行 | 30 个 TU | 54.6 s |

所以「33 → 8」必须等**第 2 步**把 `AsmGen` 拆成多个对象之后才可能。
第 1 步的真实收益只有一条：**改那 41 个有逻辑的函数体从 54 s 变成 8 s**。

### 5.2 结果

| 文件 | 行数 | 内容 |
|---|---|---|
| `src/backend/impl.h` | 1192 → **249** | 薄壳：public 开关 + 23 个核心字段 + 4 个类体片段 include |
| `src/backend/core.h` | 507 | 位置状态 / 输出辅助 / 目标指示符 / 函数·块·指令·对象·调用 |
| `src/backend/regalloc.h` | 101 | 全局寄存器分配 / live range splitting |
| `src/backend/frame_members.h` | 90 | 栈槽分配 / 帧记录 / 帧布局·尾声 |
| `src/backend/tag.h` | 129 | shadow tag / 直调 tag ABI / 零开销异常 |
| `src/backend/impl.cpp` | 276（新） | 41 个搬出来的函数体 |

**内联体：搬 41 / 留 40。** 留下的都是每行发射路径上的：`line`（13/40 行，
每行发射入口）、`fresh_label`、`func_label`、`slot_mop`（34 行，查表核心）、
`src_mop`、`dst_mop`、`mem_mop` 一族，以及 9 个一行 `set_*` 开关和 21 个一行 getter。
判据是「被别的内联函数调用 / 在热路径上」。

类体成员程序化比对：原 320 个 = 新 5 个文件拼起来 320 个，missing/extra 均为空。
`backend/vect.h` / `backend/emit.h` 仍是**在类体内 `#include`**
的片段，机制不变（类体里不许出现 `namespace` / `#include` —— 踩过）。

### 5.3 验证

| 项 | 结果 |
|---|---|
| 构建 | 绿 |
| 普通套件 | 369 ran ok，0 fail |
| difftest | 348/0 |
| ASan | 369 ran ok，0 报告 |
| check_size | 通过（最大新文件 507 行） |
| 12 基准 × 3 优化档 | 输出与 CPython 全一致；指令数最大偏差 +0.17%（`binary_trees`，小程序的固有噪声） |
| 向量化触发数 | 不变（matmul 4、spectral_norm 2、470=44、472=41、473=17） |

更强的证据是**生成汇编逐字节相同**：15 个输入 × 3 档（45 份）md5 全同，
`tests/run` 全部 349 个用例 -O2 汇编 md5 全同。

### 5.4 没做的事

- `backend/impl.h` 里 13 个**文件级** `inline` 自由函数（`reg32`/`reg8` 各 26 行等）
  不在「类成员」口径内，未动 —— 后续可选收益。
- 声明层面的重编译代价没变（30 个 TU），这不是第 1 步的目标，是第 2 步的。
## 6. 第 2 步（进行中）：AsmGen 拆协作对象

### 6.1 已完成：`Frame`（帧布局 + 帧记录）

新文件 `src/backend/frame.h`（60 行）：`class Frame` 持有原来散在 AsmGen 里的帧状态 ——

| 类别 | 成员 |
|---|---|
| 布局量（5） | `out_bytes` `locals` `pad` `bytes` `cfa_off` |
| 帧记录（6） | `owned` `owned_unknown` `scan` `scan_words` `scan_mask` |
| 方法（2） | `vreg_slot_off(slot, n_slots)`、`layout(total_slots, n_saved_regs)` |

**为什么只拆到「数据 + 纯计算」**：`frame_alloc` / `emit_epilogue` / `outgoing_bytes` /
`build_frame_scan_info` 会发指令、读 `target_abi()`、`call_ptag_words()`，硬搬进去
会变成一堆反向依赖。它们留在 AsmGen，改为读 `frame_.*`。这条边界是刻意的。

AsmGen 侧只留两个一行转发（`vreg_slot_off` / `layout_frame`），**52 处字段用法**
改成 `frame_.x`，调用点写法不变。

### 6.2 模式（后面四个照抄）

1. 只搬**状态 + 不依赖发射器**的计算；需要发指令的留在 AsmGen 读 `collab_.x`；
2. AsmGen 留一行转发，避免改动大量调用点；
3. 验证用**产物等价**（12 基准输出 + 指令数），不是靠"看着没改逻辑"。

### 6.3 验证

| 项 | 结果 |
|---|---|
| 构建 | 绿 |
| 普通套件 | 369 ran ok |
| difftest | 348/0 |
| ASan | 369 ran ok、0 报告 |
| check_size | 通过 |
| 12 基准输出 | 全一致 |
| 12 基准指令数 | 除 `binary_trees` −0.27%（4.7M 指令的小程序固有噪声）外全部 ±0.000% |
### 6.4 已完成：`Emitter`（输出侧状态）

新文件 `src/backend/emitter.h`：`class Emitter` 持有三样输出侧状态 ——

| 成员 | 说明 |
|---|---|
| `out`（MachFunc） | 结构化 Machine 层缓冲 |
| `label_id` | `.Lxxx` 的编号，每次 emit_function 归零 |
| `line_buf` | `line()` 的前导 tab 缓冲（复用容量避免每行一次分配） |

**≈391 处**用法改成 `emit_.x`，横跨 10 个文件，调用点写法不变。`pos_` 特意**没搬**：
它在别的类里也有 29 处同名使用，且语义是「当前指令在块内的下标」，不属于发射缓冲。

验证：构建绿 / 369 ran ok / difftest 348/0 / ASan 369 ran ok 0 报告 / check_size 通过；
12 基准输出全一致，指令数除 `binary_trees` +0.20%（同前，小程序的链接布局噪声）外全部 ±0.000%。

发射方法（`emit0/1/2`、`line`、`directive`、`op_*` 工厂）仍留在 AsmGen 读 `emit_.*`。
等下次把它们整体搬过来，`Emitter` 才名副其实地成为「发射器」。
### 6.5 已完成：`TagLower`（tag + 零开销异常状态）

新文件 `src/backend/tag_lower.h`：14 个字段搬进去 ——

| 类别 | 成员 |
|---|---|
| tag（7） | `tags_enabled` `type_tags` `n_tag_words` `vreg_tag` `slot_tag` `vreg_tag_mem` `slot_tag_mem` |
| EH（7） | `eh_plans`（含 `EhPlanRec` 结构）+ 三个标签表 + 三个取用序号 |

**约 149 处**用法改成 `tag_.x`，横跨 15 个文件。`EhPlanRec` 是 TagLower 内嵌类型，
外部引用改写成 `TagLower::EhPlanRec`（只有 `backend/codegen.cpp` 一处）。

验证：构建绿 / 369 ran ok / difftest 348/0 / ASan 369 ran ok 0 报告 / check_size 通过；
12 基准输出全一致，指令数全部 ±0.000%（`binary_trees` +0.03%，在噪声内）。

### 6.6 剩余（未做）

- **`RegAlloc`**（全局分配 / 扫描 / live range splitting）：约 20 个字段，
  `slot_reg_` / `fp_promoted_*` / `fp_live_*` / `slot_reg_cand_` 互相纠缠，且
  `slot_reg_` 在**每条指令的操作数取值路径**上 —— 拆它需要一轮完整预算。
- **`VectPlanner`**：原列在这里，已在阶段 A（0.402–0.406）完成，见 §6.8。
### 6.7 已完成：`RegAlloc`（槽提升状态）

新文件 `src/backend/reg_alloc.h`：12 个字段 ——

| 类别 | 成员 |
|---|---|
| 槽提升（6） | `slot_reg` `fp_promoted_slots` `fp_promoted_vregs` `slot_fpidx` `fp_live_in` `fp_live_out` |
| 候选与掩码（6） | `slot_reg_cand` `slot_cand_is_fp` `slot_reg_cand_idx` `fp_spill_mask` `fp_mask_valid` `fp_live_off` |

约 174 处用法改成 `ra_.x`。**这块和前几块的区别**：`slot_reg` 在每条指令的操作数
取值路径上（`slot_mop` 每次查一次），所以除了产物等价还专门看指令数 —— 全部 ±0.000%，
证明多一层成员间接没有引入可见成本。

改名时踩到一个真坑：`backend/ra_opt.cpp` 名字不带 `codegen` 前缀，第一轮脚本没覆盖，
编译报错才发现。机械改名必须用「全 src 扫描 + 编译验证」，不能靠命名前缀猜。

### 6.8 已完成：`VectPlanner`（阶段 A，2026-11-23）

它和前面四块**不是一类东西**：前四块搬的是「状态」，方法留在 AsmGen；向量化器搬的
是「方法」，而每个方法体里都是 `emit2(...)` / `src_mop(...)` / `xmm_of(...)` 这样的
AsmGen 成员调用。设计决定（`docs/vect-planner-design.md`）：

- **三接口 + 反向引用**：`VectPlanner` 持有 `EmitSink&` / `ValueQuery&` / `SlotQuery&`
  三个纯虚接口（0.398/0.399），**外加** `AsmGen&` 用于少数非接口成员；`try_vect_loop`
  的每次调用状态收进嵌套的 `VectPlanner::Loop`（它持有 owner 引用）。
- 纯虚只落在**发射/查询**边界（每条指令几次），不在逐 lane 循环体里，所以没有可见成本。

**结果（阶段 A2–A4，0.403–0.406）**：

| 文件 | 行数 | 内容 |
|---|---|---|
| `src/opt/vect_planner.h` | 319 | `VectPlanner` + 嵌套 `Loop`（状态 + 方法声明）+ `VAffBase`/`VAccess`/`VRed` 等类型 |
| `src/opt/vect_planner.cpp` | 677 | `Loop` 方法（classify / xmm_of / take / list_* / 仿射分析 / 归约识别…） |
| `src/opt/vect_planner_loop.cpp` | 949 | `VectPlanner::try_loop` 主体（原 `try_vect_loop`，约 800 行） |
| `src/backend/vect.cpp` | 1178 → **59** | 只剩设计注释 + `vect_func_ok` + 一行转发 |
| `src/backend/vect_affine.cpp` | 141 → 58 | 分析/守卫/基址/装载全部搬走，只剩设计说明 |
| `src/backend/vect_jvec.cpp` / `_avx2.cpp` | 184 / 380 | 仍是 `AsmGen` 方法（`vect_jvec2` / `vect_avx2_emit` / `vect_alloc_temps` / `vect_mark_nonindex_uses`） |

**边界（诚实记录）**：阶段 A4 第 ④ 步「辅助文件跟着搬 + 删转发」**没有做**。那四个
文件的方法直接发指令、且被 `AsmGen` 的发射路径调用，按当前「三接口 + 反向引用」
的边界留在 `AsmGen` 更简单（`backend/vect.h` 里一行转发暴露给 `VectPlanner`）。
主体（`try_loop` + `Loop` 状态/方法）已全部搬完，这不算遗留缺口。

**A5 实测**：改 `opt/vect_planner_loop.cpp` 一行 = **1 个 TU / 7.76 s**；改
`backend/core.h` 一行 = **31 个 TU / 55.16 s**（ccache 关、`-j4`）→ **1:7**。

**验证**：每个阶段都按产物等价验收 —— 12 基准输出与 CPython 逐字节一致、
matmul/spectral_norm 汇编 md5 不变（`6eee8414…` / `58be63a7…`）、指令数在噪声内；
闸门 369 ran ok / difftest 348/0 / check_size 通过（后续轮次随新增用例涨到
374 ran ok / 353 用例）。

## 6.9 0.733 文件规模拆分（2026-11-29，目标第一条「模块化」）

按 1200 行硬限制的下一步：把贴线文件按**职责**切出独立 TU（纯移动，不改行为）。

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/lower/exc.cpp` | 1167 | `src/lower/delete_ops.cpp`（`delete_target` + `lower_delete`，156 行） | **1021** |
| `src/typecheck/typecheck.cpp` | 1198 | `src/typecheck/literal.cpp`（`literal_of_expr`，169 行） | **1048** |

做法：脚本按函数边界整段剪切（保留原文件的 include 头部与 `namespace pyadamas` 包裹），
新文件加入 `PYADAMAS_SOURCES`；每个新文件都是独立 TU，改它只重编 1 个 TU。

**验收**：构建通过、套件 603-0、difftest 546-0、check_size 通过；全量 clean build **122.6 s**（0.732 为 122.1 s，同噪声；拆 TU 不减少总工作量，收益是「改一个文件只重编一个 TU」和给后续拆分腾空间）。

**剩余 >1000 行文件**（下一批目标）：`lower/expr_ops.cpp` 1199、`lower/borrow.cpp` 1193、
`lower/method/method.cpp` 1166、`opt/vect_planner_loop.cpp` 1151、`driver/build.cpp` 1145、
`typecheck/stmt_forms.cpp` 1131、`typecheck/types.h` 1118、`driver/lock.cpp` 1089、
`typecheck/call_method.cpp` 1071。

下一批计划：`expr_ops.cpp` 的 `lower_cmp_single` + `lower_compare`（~415 行）搬到
`lower/compare_ops.cpp` 前，先把静态 helper `any_desc` 提成共享小头（`lower/any_desc.h`，
expr_ops 与 compare_ops 共用）；`stmt_forms.cpp` 的 import/cimport 语句处理（~160 行）
可独立成 `typecheck/stmt_import.cpp`。

## 6.10 0.734 模块化第二批（expr_ops → compare_ops、stmt_forms → stmt_import）

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/lower/expr_ops.cpp` | 1199 | `lower/compare_ops.cpp`（`lower_cmp_single` + `lower_compare` + `any_cmp_op`，439 行） | **757** |
| `src/lower/any_desc.h` | — | 新增共享小头（`any_desc`，41 行）：`expr_ops` 的 binop/unary 与 `compare_ops` 都要用，避免复制静态 helper | — |
| `src/typecheck/stmt_forms.cpp` | 1131 | `typecheck/stmt_import.cpp`（`stmt_import` / `stmt_cimport` / `stmt_import_from`，272 行） | **877** |

做法同 §6.9：函数边界整段剪切 + 原 include 头部；`any_desc` 因两边共用而提成 `inline` 小头；
新 TU 加入 `PYADAMAS_SOURCES`。

**验收**：构建通过、套件 603-0、difftest 546-0、check_size 通过；全量 clean build **123.8 s**（0.733 为 122.6 s，同噪声；TU 数 +2）。

**剩余 >1000 行文件**（按大小）：`lower/borrow.cpp` 1193、`lower/method/method.cpp` 1166、
`opt/vect_planner_loop.cpp` 1151、`driver/build.cpp` 1145、`typecheck/types.h` 1118、`driver/lock.cpp` 1089、
`typecheck/call_method.cpp` 1071、`ir/module.cpp` 1070、`backend/ops.cpp` 1064、`lower/expr_assign.cpp` 1055、
`syntax/desugar.cpp` 1051。

下一批建议：`lower/borrow.cpp`（borrow 分析/RC 插入可拆两个 TU：分析 vs 改写）、
`typecheck/types.h`（类型结构声明与格式化/工具函数分离）、`driver/lock.cpp`（lock 渲染 vs resolve）。

## 6.11 0.737 模块化第三批（lock.cpp → lock_util.cpp）

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/driver/lock.cpp` | 1089 | `src/driver/lock_util.cpp`（237 行，含 include）+ `src/driver/lock_util.h`（29 行内部头）：
  | | `is_hex64` / `canonical_dir` / `generic_rel` / `quote` / `parse_quoted` / `tokenize` /
  | | `field_value` / `relative_path_ok` / `json_quote` / `collect_files` | **891** |

做法：把纯文本解析/路径工具整段搬到独立 TU，内部头只给锁模块用；`lock.cpp` 用
`using namespace lock_util;` 保持调用点不变。`tree_hash`（公开 API）留在 `lock.cpp`，
只调用搬走的 `collect_files`。

**验收**：构建通过、套件 606-0、difftest 549-0、check_size 通过；全量 clean build 见下一条。

**剩余 >1000 行文件**：`lower/borrow.cpp` 1193（单个 `BorrowPass` 类 + 匿名命名空间，
拆分需要先给类提内部头，下一批做）、`lower/method/method.cpp` 1166、
`opt/vect_planner_loop.cpp` 1151、`driver/build.cpp` 1145、`typecheck/types.h` 1118、
`typecheck/call_method.cpp` 1071、`ir/module.cpp` 1070。

## 6.12 0.739 拆分：build.cpp → link_win64.cpp

给 Win64 加链接支持后 `driver/build.cpp` 涨到 1203 行（硬限 1200），按职责拆出：

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/driver/build.cpp` | 1203 | `src/driver/link_win64.cpp`（PE32+ 交叉链接：交叉 gcc + rt_win_min.o + 缺运行期报错，~60 行）+ `link_win64.h` | **1166** |

`build.cpp` 里只留一行 `if (target != sysv) return link_win64_program(p, output);`。

## 6.13 0.745 拆分：borrow.cpp → borrow_classify.cpp + borrow_internal.h

`src/lower/borrow.cpp` 涨到 1193 行（硬限 1200），按职责拆出：

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/lower/borrow.cpp` | 1193 | `borrow_classify.cpp`（运行时调用分类 `classify_rt`、`is_fresh_alloc`、`is_container_ty`、`contains_class`、`entry_private_globals_of`，272 行）+ `borrow_internal.h`（32 行声明；`Root` 结构移入头） | **923** |

这些函数是纯分析工具，不碰 Lowerer/Ctx 状态；`BorrowPass` 主体留在 borrow.cpp。

## 6.14 0.751 拆分：method.cpp → method_cimport.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/lower/method/method.cpp` | 1166 | `method_cimport.cpp`（266 行：`struct_abi` SysV chunk 分类 + `Lowerer::lower_cimport_call`） | **912** |

`struct_abi` 只被 cimport 调用点使用且与其强耦合，两者一起搬；纯搬迁、无行为改动。

## 6.15 0.753 拆分：build.cpp → build_manifest.cpp/.h

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/driver/build.cpp` | 1166 | `build_manifest.h`（59 行：`Manifest` + 声明）+ `build_manifest.cpp`（226 行：读写/失效判定） | **952** |

纯搬迁、无行为改动；清单格式与「字段缺失/版本不符即判定失效、保守重编」语义不变。

## 6.16 0.754 拆分：method.cpp → method_super.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/lower/method/method.cpp` | 912 | `method_super.cpp`（133 行：`lower_super_call`）+ `method_internal.h`（共享 `mi_block_offset`） | **789** |

纯搬迁、无行为改动。

## 6.17 0.759 拆分：ir/module.cpp → module_symbols.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/ir/module.cpp` | 1070 | `module_symbols.cpp`（121 行：fnv1a64/hex64/mangle_component/module_version + module_*_symbol 系列） | **966** |

声明本来就在 `ir/module.h`，纯定义搬迁、无行为改动。

## 6.18 0.760 拆分：backend/ops.cpp → ops_cmp.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/backend/ops.cpp` | 1064 | `ops_cmp.cpp`（415 行：emit_truth/gen_cmp/gen_cmp_fp/gen_convert/fp_temp_op_ok） | **663** |

纯搬迁、无行为改动；`gen_eh_*` 留在 ops.cpp。

## 6.19 0.762 拆分：lower/expr_assign.cpp → expr_assign_target.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/lower/expr_assign.cpp` | 1055 | `expr_assign_target.cpp`（406 行：`Lowerer::assign_to`） | **660** |

纯搬迁、无行为改动；`Lowerer::expr` 留在原文件。

## 6.20 0.778 拆分：backend/call_rt.cpp → call_rt_helpers.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/backend/call_rt.cpp` | 970 | `call_rt_helpers.cpp`（142 行：RtFn 实参放置与小包装发射） | **841** |

纯搬迁、无行为改动；`gen_rt_args` 分派大 switch 留在原文件。

## 7. 待拆分：`opt/loop.cpp`（1046 行）两步计划（0.783 立项）

1. 抽 `opt/loop_internal.h` + `loop_cfg.cpp`：`Cfg`、`compute_dom`、`dom_has`、`numeric_ty`、`hoist_loop`、`version_bounds_loop`（纯 CFG/支配关系与循环变换，无 pass 入口）；
2. 再搬 `optdetail` 的 licm/version_bounds/rotate 三个 pass 到 `loop_passes.cpp`；
每步以套件 614 + difftest 557 全绿为门槛。0.783 的整段搬迁尝试因 optdetail 依赖匿名命名空间 helper 失败，已回退。

## 6.21 0.791 拆分：lower/exc.cpp → exc_raise.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/lower/exc.cpp` | 1021 | `exc_raise.cpp`（210 行：`Lowerer::lower_raise`） | **821** |

纯搬迁、无行为改动；except 匹配/try/finally/assert/零开销 try 收集留在原文件。

## 6.22 0.792 拆分：typecheck/call_method.cpp → call_method_table.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/typecheck/call_method.cpp` | 1071 | `call_method_table.cpp`（142 行：has_method/imported_base_in_mro/super_method） | **944** |

纯搬迁、无行为改动；`method_call` 主体留在原文件。

## 6.23 0.793 拆分：lower/call.cpp → call_list_adapt.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/lower/call.cpp` | 996 | `call_list_adapt.cpp`（73 行：seq_as_list/value_as_list/lower_struct_builtin/lower_struct_construct） | **935** |

纯搬迁、无行为改动；bind_args/构造/枚举按值/lower_call 留在原文件。

## 6.24 0.795 拆分：typecheck/typecheck.cpp → typecheck_sig.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/typecheck/typecheck.cpp` | 1048 | `typecheck_sig.cpp`（259 行：yield 检测 helper + `build_sig`） | **809** |

纯搬迁、无行为改动。

## 6.25 0.796 拆分：typecheck/call_modules.cpp → call_modules_json.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/typecheck/call_modules.cpp` | 1028 | `call_modules_json.cpp`（125 行：`TypeChecker::json_call`） | **915** |

纯搬迁、无行为改动。

## 6.26 0.797 拆分：opt/intloop_bce.cpp → shape_inert.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/opt/intloop_bce.cpp` | 973 | `shape_inert.cpp`（80 行：`optdetail::shape_inert_functions`） | **911** |

纯搬迁、无行为改动。

## 6.27 0.798 拆分：typecheck/expr.cpp → expr_ops.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/typecheck/expr.cpp` | 897 | `expr_ops.cpp`（220 行：compare_type/subscript_type/iter_elem） | **689** |

纯搬迁、无行为改动。

## 6.28 0.799 拆分：lower/class.cpp → class_misc.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/lower/class.cpp` | 842 | `class_misc.cpp`（172 行：enum_member_list/compile_ctor_wrapper 等） | **684** |

纯搬迁、无行为改动；`lower_classdef` 主体留在原文件。

## 6.29 0.800 拆分：lower/print.cpp → print_call.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/lower/print.cpp` | 912 | `print_call.cpp`（229 行：`Lowerer::lower_print`） | **693** |

纯搬迁、无行为改动。

## 6.30 0.801 拆分：backend/regalloc.cpp → regalloc_report.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/backend/regalloc.cpp` | 903 | `regalloc_report.cpp`（225 行：slot_range_has_call/report_interval_precision/linear_scan_pool） | **697** |

纯搬迁、无行为改动。

## 6.31 0.802 拆分：syntax/expr.cpp → expr_fstring.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/syntax/expr.cpp` | 965 | `expr_fstring.cpp`（238 行：parse_fstring/parse_fstring_expr） | **727** |

纯搬迁、无行为改动。

## 6.32 0.803 拆分：backend/block.cpp → block_shim.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/backend/block.cpp` | 940 | `block_shim.cpp`（159 行：single_use_in_block/is_deferable_const/invalidate_slot/emit_closure_shim） | **801** |

纯搬迁、无行为改动。

## 6.33 0.804 拆分：lower/module/import_misc.cpp → import_misc_time.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/lower/module/import_misc.cpp` | 961 | `import_misc_time.cpp`（367 行：lower_datetime/lower_pathlib/lower_json） | **603** |

纯搬迁、无行为改动。

## 6.34 0.805 拆分：backend/codegen.cpp → codegen_eh.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/backend/codegen.cpp` | 899 | `codegen_eh.cpp`（110 行：prepare_eh_plan/emit_eh_directives_for_current/emit_eh_tables/generate_asm） | **803** |

纯搬迁、无行为改动。

## 6.35 0.806 拆分：typecheck/call_modules.cpp → call_modules_cm.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/typecheck/call_modules.cpp` | 915 | `call_modules_cm.cpp`（87 行：contextmanager_func_type/is_contextmanager_expr/is_lru_cache_expr） | **841** |

纯搬迁、无行为改动。

## 6.36 0.807 拆分：opt/vect_planner.cpp → vect_planner_pred.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/opt/vect_planner.cpp` | 899 | `vect_planner_pred.cpp`（255 行：inv_int_ok/inv_int_pred/pshufd/classify/xmm_of） | **662** |

纯搬迁、无行为改动。

## 6.37 0.808 拆分：typecheck/stmt_forms.cpp → stmt_try.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/typecheck/stmt_forms.cpp` | 877 | `stmt_try.cpp`（202 行：stmt_try/stmt_with/stmt_raise/stmt_assert/stmt_delete） | **694** |

纯搬迁、无行为改动。

## 7.1 剩余大文件的拆分可行性盘点（0.809 实测）

| 文件 | 行数 | 结论 |
|---|---|---|
| `opt/vect_planner_loop.cpp` | 1164 | **单函数** `VectPlanner::try_loop`，机械拆分不可行；需要先提炼子阶段（分类/发射/收尾）再拆。 |
| `syntax/desugar.cpp` | 1051 | 单个匿名命名空间（33–1044）+ `desugar_lambdas`；helper 互相依赖，需先建 `desugar_internal.h`。 |
| `opt/loop.cpp` | 1046 | 计划见 §7：先抽 `loop_internal.h` + `loop_cfg.cpp`。 |
| `cimport/cdecl_parse.cpp` | 1000 | 匿名 helper（22–928）+ `cdecl_process`；helper 组内互相依赖，需 internal header。 |
| `ir/module.cpp` | 966 | 匿名 `enc_*`/`dec_*` helper + 两个接口函数；需 internal header 才能拆 decode。 |
| `typecheck/call_method.cpp` | 944 | 只剩 `method_call` 单函数。 |
| `lower/borrow.cpp` | 923 | 匿名命名空间 89–916 + 一个入口；同上。 |
| `opt/intloop_bce.cpp` | 911 | 匿名 IL 分析 helper 组 + 入口；同上。 |

**0.809 试探结果**：先试 `ir/ir.cpp`（拆 `dump_ir`）失败——`dump_ir` 依赖文件内匿名 `ty_note`；再试 `lower/stmt_for.cpp`（拆 `lower_for_seq`）失败——依赖文件内 `can_destructure`/`is_countable`。两次均 `git checkout` 回退，未提交代码。
结论：后续拆分优先选「无匿名命名空间/无文件内 helper 依赖」的文件；其余先补 internal header。

## 6.38 0.810 拆分：backend/call.cpp → call_inst.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/backend/call.cpp` | 763 | `call_inst.cpp`（336 行：gen_call/gen_call_rt/gen_call_direct/gen_branch/gen_return/gen_setjmp） | **440** |

纯搬迁、无行为改动；该文件无匿名 helper 依赖。

## 6.39 0.811 拆分：lower/expr_ops.cpp → expr_ops_eq.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/lower/expr_ops.cpp` | 759 | `expr_ops_eq.cpp`（148 行：append_elem_chain/append_sort_desc/lower_container_eq） | **622** |

纯搬迁、无行为改动；拆出文件不需要 `any_desc.h`（去掉 include 以过 `-Werror=unused-function`）。

## 6.40 0.812 拆分：syntax/expr.cpp → expr_container.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/syntax/expr.cpp` | 727 | `expr_container.cpp`（189 行：parse_paren/parse_list_or_comp/parse_dict_or_set/parse_comp_for/parse_target_list） | **549** |

纯搬迁、无行为改动。

## 6.41 0.814 拆分：lower/method/method.cpp → method_value.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/lower/method/method.cpp` | 789 | `method_value.cpp`（210 行：bm_receiver_ok/lower_method_value） | **592** |

纯搬迁、无行为改动。

## 6.42 0.815 拆分：lower/aggregate.cpp → aggregate_reduce.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/lower/aggregate.cpp` | 662 | `aggregate_reduce.cpp`（366 行：lower_sum/lower_anyall） | **305** |

纯搬迁、无行为改动。

## 6.43 0.816 拆分：lower/expr_dunder.cpp → expr_convert.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/lower/expr_dunder.cpp` | 640 | `expr_convert.cpp`（480 行：convert_to/coerce/lower_joined） | **167** |

纯搬迁、无行为改动。

## 6.44 0.817 拆分：lower/gen_async.cpp → gen_suspend.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/lower/gen_async.cpp` | 679 | `gen_suspend.cpp`（485 行：compile_suspendable_function） | **203** |

纯搬迁、无行为改动。

## 6.45 0.818 拆分：typecheck/call_forms.cpp → call_value.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/typecheck/call_forms.cpp` | 655 | `call_value.cpp`（157 行：call_value） | **513** |

纯搬迁、无行为改动。

## 6.46 0.819 拆分：lower/print.cpp → print_seq.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/lower/print.cpp` | 693 | `print_seq.cpp`（370 行：print_seq/print_write/print_elem/print_each/print_empty_or_placeholder/print_dict/print_set） | **333** |

纯搬迁、无行为改动。

## 6.47 0.820 拆分：lower/gen.cpp → gen_for.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/lower/gen.cpp` | 615 | `gen_for.cpp`（209 行：gen_to_list/emit_gen_for_each/lower_for_gen） | **416** |

纯搬迁、无行为改动。

## 6.48 0.821 拆分：lower/module/import_native.cpp → import_native_iter.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/lower/module/import_native.cpp` | 593 | `import_native_iter.cpp`（229 行：lower_itertools/build_itemgetter） | **375** |

纯搬迁、无行为改动。

## 6.49 0.822 拆分：lower/module/import_stdlib.cpp → import_stdlib_coll.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/lower/module/import_stdlib.cpp` | 546 | `import_stdlib_coll.cpp`（133 行：lower_collections） | **422** |

纯搬迁、无行为改动。

## 6.50 0.823 拆分：backend/regalloc_temp.cpp → regalloc_cls.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/backend/regalloc_temp.cpp` | 557 | `regalloc_cls.cpp`（85 行：build_operand_caches/classify） | **492** |

纯搬迁、无行为改动。

## 6.51 0.827 拆分：syntax/expr.cpp → expr_atom.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/syntax/expr.cpp` | 549 | `expr_atom.cpp`（183 行：parse_atom） | **377** |

纯搬迁、无行为改动。

## 6.52 0.830 拆分：lower/expr.cpp → expr_promote.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/lower/expr.cpp` | 505 | `expr_promote.cpp`（388 行：promote_container） | **125** |

纯搬迁、无行为改动。

## 6.53 0.840 拆分：typecheck/typecheck.cpp → typecheck_decls.cpp

| 原文件 | 拆分前 | 拆出 | 拆分后 |
|---|---|---|---|
| `src/typecheck/typecheck.cpp` | 809 | `typecheck_decls.cpp`（250 行：bind_target/collect_fn_decls） | **579** |

纯搬迁、无行为改动。
