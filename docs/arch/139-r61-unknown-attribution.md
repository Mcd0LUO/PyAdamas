# 137 — R61 B01 unknown/类型洞根轨：归因 + 局部集装箱回填实现（2026-12-12）

> 轨：cov-b01（R61 覆盖批次，B01 unknown/类型洞根轨）。基线 master `a38d6614`（R60 末，
> 已验证全绿）。worktree 分支 `p61-b01`。本轨产出 = 本文 + `selfhost/lower_infer2.py`
> 新段（局部/形参容器类型洞回填）+ unknown 域字段支持 + 拆分/清单元数据同步。
> 所有数字为本机实跑，口径写在各节。

## 0. 结论摘要

| 项 | 基线 a38d6614 | 本轨末 | 变化 |
|---|---|---|---|
| corpus accepted（tests/run 748，stage0_skip 2） | 264 | **280** | **+16** |
| accepted 且 IR 逐字节 | 242 | **251** | +9 |
| accepted 且 asm 逐字节 | 238 | **247** | +9 |
| canonical（tests/selfhost/asm_cases） | 572/572 | **572/572** | 0 |
| 已 accepted 用例回退 | — | **0**（264 全保留，IR/asm 逐字节无误伤） | — |
| selfhost_split_check | OK | **OK**（6 组；lower 41 段；lower_infer2.py 617 行） | — |

改动面：`selfhost/lower_infer2.py`（新段）、`lower_ir/lower_decl/lower_import/lower_mod/
lower_mod2/lower_stmt/lower_pymodcls/asm/asm_func` 接入、`tools/selfhost_manifest.py` +
`tools/selfhost_split_check.py` 段清单/指纹同步。**未改** `src/**`（故不触发 T1 difftest）。

关键负结论（选型依据）：

1. **B01 的直接首错只有 5 例，真正的杠杆在「unknown 洞把下游能力门提前挡住」**：
   本轮 466 例 rejected 里，unknown 相关首错 85 例、AST 侧带 unknown 来源构造的 145+ 例；
   归因后选「局部/形参容器类型洞回填」+「unknown 域字段」，不碰 unknown 值域运算/动态分派。
2. **补一族只把首错后移**：B15 42→25、B20 16→8、B02 60→55，但 B18 33→38、B07 18→20、
   B22 14→15、B99 8→10 —— 17+8+5 例里有 13 例被下一道门（coerce/boolop/async/lambda/模块成员）接住。
3. **unknown 元素域（`list[object]` 混合 append）不是本轮可低成本做的**：需要 append 的 unknown
   元素所有权/kind2 建模，语料里 331_type_tags_rc / append_fill_heap 等仍 fail-closed。

## 1. 归因：unknown 洞按来源分类（466 rejected，scan 见 §5）

### 1.1 首错族（unknown 文本相关，85 例）

| 首错族 | 数量 | 代表例 |
|---|---|---|
| 模块成员表未建模（`unknown name X`） | 21 | 232_json_hard.py、182_dynamic_call_float.py |
| 函数值/内建未建模（`call to unknown function`） | 21 | 156_dynamic_attr.py、id()/getattr/vars 等 |
| 显式注解解码为 unknown（object/Any/前向引用/未知名） | 18 | 196_guarded_vcall.py、239_p3_minor.py、350_traceback_exc_info.py |
| 其他 unknown 值域（append/augassign/isinstance/coerce/回退） | 25 | 331_type_tags_rc.py、166_stdlib_collections_abc.py、328_type_tags_isinstance.py |

注：`unknown name`/`call to unknown function` 属 B04/B13/B26 的影子（模块表/函数值），
不是 B01 本体；B01 本体 = 注解/洞的解码与回填（后三类 + 被掩蔽的 B02/B15/B20 子族）。

### 1.2 按来源分类（CPython AST 机械证据，互有重叠；分母 = 466 rejected）

| 来源类 | 文件数 | 代表例（3-5） | 本轮 |
|---|---|---|---|
| **无注解形参**（模块函数/方法/闭包） | 145 | 09_class.py、101_dunder_item.py、10_rc.py、118_suspend_expr.py、11_closure.py | 部分：仅「裸容器形参」走使用点回填；标量形参的 body-use 推断**未做** |
| **空容器洞**（`x=[]` / `d={}` / `x: list=[]`） | 39 list + 14 dict + 8 裸注解 | 151_gc_generations.py、279_gc_incr_midwrite.py、260_dict_hole_fill.py、135_hetero_tuple.py、503_async_cancel.py | **已做**（§3.1）：局部/形参；模块级由既有 refine_empty_globals 覆盖 |
| **推导式**（list/set/dict/genexpr） | 32 | 120_comp_lambda.py、19_comprehension.py、66_genexpr.py、133_asyncgen_expr.py、149_rc_move.py | 未做：B10 推导式元素类型推断独立轨 |
| **模块成员**（模块成员表/模块类/成员常量） | 21+（B04 首错 51） | 232_json_hard.py、273_shutil_tree.py、250_argparse_basic.py | 未做：B04 轨（本轨不碰模块表） |
| **泛型/注解形态**（容器注解域、union/Optional、Callable、定宽别名） | 18 显式 unknown + 55 B02 首错 | 196_guarded_vcall.py、367_fixed_int_u64_sort.py、ann_deque_generic.py、231_float_dict.py | 未做：B02/B15 注解矩阵轨 |
| **object/Any 显式 unknown 域**（等价于 unknown 注解/字段） | 28 | 246_unknown_rc_re_empty.py、247_unknown_float_tag.py、261_is_none_msgs.py、262_unknown_call_own.py、265_object_slot_upgrade.py | **部分**：字段面已支持（§3.2）；值域运算/容器元素域未做 |
| **隐式字段 None join**（`self.next = None`） | 16 B20 首错 | 13_gc.py、160_gc_scan_narrow.py、279_gc_incr_midwrite.py、497_class_semantics.py | **已做**（§3.2）：字段定型 unknown；多数用例被下游门挡住（lambda/id/动态属性） |

## 2. 首错迁移（掩蔽实证：本轮前后同工具重扫）

| 首错文本/族 | 前 | 后 |
|---|---|---|
| `append on list[unknown]` | 4 | **0** |
| `append value type` | 19 | **3** |
| `annotation class member type unknown (...)` | 11 | **0** |
| `implicit field ...` | 16 | **8** |
| `subscript base type (assignment)` | 4 | 2 |
| 桶 B15 容器面 | 42 | **25** |
| 桶 B20 字段隐式推断 | 16 | **8** |
| 桶 B02 注解形态 | 60 | 55 |
| 桶 B18 运算/转换（被后移的下一道门） | 33 | 38 |
| 桶 B07 async / B22 语句 / B10 推导式 / B13 内建 | 18/14/21/18 | 20/15/22/19 |

结论：本轨把「unknown/洞」这道门前移清了约 30 例的命中，其中 16 例直接转 accepted，
其余被下一道门接住（coerce 矩阵 / async / lambda / 模块成员 / 动态属性）。

## 3. 已做实现

### 3.1 局部/形参容器类型洞的使用点回填（新段 `selfhost/lower_infer2.py`，617 行）

**语义来源**：stage0 typecheck 对 `x = []` / `x: list = []` / `d = {}` / `d: dict = {}`
和裸容器形参记「元素洞」，按同作用域使用点单类型收敛回填（Append/元素写/调用点/返回
注解/字面量元素）。pa lower 是注解驱动的：此前裸注解停在 `list[unknown]`（append 直接
fail-closed）、无注解空表默认 `list[int]`（元素类型不符时 append/传参 fail-closed）。

**证据集**（同作用域，`lh_scan_node`）：

- `x.append(v)` / `x.insert(i, v)` → v 的静态类型；`x.extend(s)` → s 的元素类型；
- `x[i] = v`（list 洞）/ `d[k] = v`（dict 洞）→ 元素/键/值类型；
- 调用点期望类型：实参是候选名且被调函数（唯一同名）该位置形参已是具体容器 → 元素类型；
  方法调用按接收者静态类查 `method_ptys`（self 偏移 1）；
- 返回注解期望类型：`return x` 且函数注解为具体 `list[T]`/`dict[K,V]`；
- AnnAssign 期望类型（`y: list[int] = x`）+ 字面量元素类型（`x: list = [1, 2]`）；
- 证据环境补强：`for i in range(...)` 循环变量 int、容器/dict 键元素类型（`lh_env_fors`）。

**收敛/保守性**：同作用域最多 4 轮（本轮回填的名字类型进下一轮证据环境，覆盖
「list 里装 list」「`rest=[]` 后 append `pending[k]`」链式形态）；证据不足/未定型/
不一致/遇到未建模方法 → 不填（保持 fail-closed）。全局名/捕获名不作为候选。

**应用点**：`lower_module_ir` 在 `fill_bare_list_holes` 之后、`gen_finalize_y/infer_validate`
之前跑 `infer_param_use_holes`（裸容器形参 body-use 回填）→ `infer_local_holes`；
`infer_stmt`（AnnAssign 洞覆盖 / Assign 新绑定空字面量覆盖）与 `gen_stmt_inner`
（Assign 分支经 env 目标类型生效）取用。

**效果**：本类直接贡献 15 例 accepted（原首错 `append value type`/`subscript base
type (assignment)`/`append on list[unknown]`）：295_intloop_thread、377/479/480/481/483_vect*、
513_strided_clear、borrow_shrink_queue、borrow_shrink_uaf、container_eq_nested_unknown、
container_eq_unknown_elem、list_suffix_rebuild、str_const_cmp、tuple_inline_pool、while_bound_bce；
其中 8 例 IR+asm 与 stage0 逐字节一致。

### 3.2 unknown 域字段（object/Any 注解 + None join 隐式字段）

- `lower_decl.cls_ann_ty`：`object`/`Any` 注解（ann_ty → unknown）不再 fail-closed；
- `lower_import.imp_rhs_ty/imp_add_write`：隐式字段初值/写点 `None`（或 None↔T join）→ 字段
  类型 unknown（stage0 add_implicit_field 的 None join → TyKind::Unknown 口径），unknown 吸收
  其它写点；
- `lower_ir.store_field`：unknown 字段走 `store_field_unknown`（move_fresh / retain_for_store
  （堆源 rc_inc、unknown 源 rc_inc_unknown、标量不 retain）→ field.load/set → rc_dec_unknown
  旧值；stage0 impl_slots.cpp 同口径）；
- asm 侧 `field_heap_of`：unknown 字段 → **2**（stage0 field_heap 的 unknown 位），
  析构/GC gcrel 用 `pa_rc_dec_unknown`（codegen.cpp 同口径）；
- 效果：B20 首错 16→8、`annotation class member type unknown` 11→0、`implicit field` 16→8；
  **直接 accepted +1**（161_gc_conservative_equiv，IR/asm 不逐字节）；其余被 lambda（13_gc）、
  id()（160）、动态属性（257/279）、构造初值 call（96/430）等下游门挡住 —— 证明「补一族只把
  首错后移」。

## 4. 未做 / 负结论（供 R62 排期）

1. **调用点 → 形参的跨作用域联合定点未做**：`fill_bare_list_holes` 只用模块级窄类型做证据，
   局部变量类型这时还没定，所以 `def count_nonzero(buf: list)` + 实参是函数内 `buf=[]`+append
   的形态仍停在 list[unknown]。需要「局部回填 ⇄ 参数回填」交替到不动点；本轮新 accepted 里
   8 例 IR 不逐字节（161、513、borrow_shrink_*、container_eq_*、list_suffix_rebuild、
   while_bound_bce）主要原因就是这类参数洞。预期收益：修 IR 逐字节 ~5-8 例 + 若干新 accepted。
2. **方法形参的 body-use 推断未做**：B02 剩 5 例 `class member type unknown (param ...)`
   （257/264/265/435/451）+ dynattr_arity 等；stage0 用体上下文（`self.v + x` → x int）反推。
   需要按方法体表达式上下文推断标量域，与 B18 窄化同源。
3. **unknown 元素域容器**（`list[object]`/混合字面量 → `list[unknown]`）的 append/下标/迭代仍
   fail-closed（331_type_tags_rc、append_fill_heap、96_unknown_rc）；需要 unknown 元素所有权
   （rc_inc_unknown / take 口径）与 kind2 位图语义，成本 M-L，建议随 B18/容器轨做。
4. **`container_elem_ty` 白名单**未含 bytes/u64/big/set（顺带解释余下 `append on list[bytes]` 2 例）；
   本轮未动（改动面涉及容器写路径，需单独验证）。
5. **模块级全局 None/空容器 join**：deep_nest_destroy（`node=[]…node=None` → stage0 unknown）、
   278/280（`cur: unknown`）仍 fail-closed；要复刻 stage0 全局 join（None 吸收/列表洞 join）
   还需要 verify 逐字节，风险高于收益。
6. **推导式元素 unknown**（B10 32 例）、**隐式字段 `= []` 使用点证据**（60_param_types、
   65_classattrs、holey_field_refine；依赖方法形参推断 + classmethod）、**unknown receiver 动态
   属性/调用**（257/279、dyn_method_any_container、zip_star_unpack）均未做。

## 5. 复现与验证（本机，worktree `/src/luo-proj/.wt/p61-b01`，分支 `p61-b01`）

```bash
# 构建（主仓库 lead 构建的 stage0 作为种子）
cmake -S . -B build/r61 -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build build/r61 -j8
# 语料扫描（口径同 tools/selfhost_corpus_gaps.py；stage0 = 主仓库 build/lead/pyadamas）
python3 tools/selfhost_corpus_gaps.py --stage0 /src/luo-proj/pyadamas/build/lead/pyadamas \
    --work build/r61-scan5 --jobs 20 --rescan --tsv build/r61-scan5/gaps.tsv
# 基线对照（同一工具/base 树）：baseline accepted 264 / IR 242 / asm 238
# 本轨：accepted 280 / IR 251 / asm 247
# canonical 572（IR+asm 逐字节，674,736 行 asm）
bash tools/selfhost_asm_diff.sh build/r61/pyadamas --canonical
# split 等价/行限/指纹
python3 tools/selfhost_split_check.py
# 日常合闸（T0 + T4-CANON/E2E/IO/FIXEDPOINT；无 src/ 改动 → 无 T1 difftest）
bash tools/checkall.sh --merge
```

实测记录：

- corpus：748 文件，stage0_skip 2，accepted 280（+16）、IR 251（+9）、asm 247（+9）；
  accepted 集合 264→280 无丢失、无 IR/asm 逐字节误伤；
- canonical：pass=572 fail=0 skip=0 ir_ok=572 runtime_ok=572，asm 674,736 行（与 R60 末一致）；
- split_check：OK（6 组逆变换 EQUAL + 41 段 lower 全部 <=1200 行 + lower_infer2.py 头块契约）；
- --merge（PYADAMAS_BIN=build/r61/pyadamas SUITE_BUILD_DIR=build/gfix bash tools/checkall.sh --merge --no-build，共享机上另有 2 个并发闸门，负载偏高）：**全部通过**（TOTAL 8:35.61）——
  T0：suite 242 ran ok/0 失败、difftest 173 例/0 不一致、check_size/binary_size/win64/mn PASS；
  T4：AST 743/743、CHECK 881/881、CANON 572/572（IR+asm 逐字节）、E2E 36/36+26/26、IO 10/10、
  FIXPOINT PASS（P1==P2 4,636,923 行逐字节、stage2==stage3、行为等价 16/16）。

## 6. 文件清单

- 新增：`selfhost/lower_infer2.py`（617 行；R43-SPLIT-HEADER 顺序契约：lower_infer.py →
  lower_infer2.py → lower_for_cls.py）
- 修改：`selfhost/lower_ir.py`（store_field unknown 分支转 helper，行限内）、
  `selfhost/lower_decl.py`（cls_ann_ty 允许 unknown 字段）、`selfhost/lower_import.py`
  （隐式字段 None→unknown / unknown 吸收）、`selfhost/lower_mod.py`（store_field 传源类型）、
  `selfhost/lower_mod2.py`（回填 pass 接线）、`selfhost/lower_stmt.py`（infer_stmt 两处取用 +
  store_field 源类型）、`selfhost/lower_pymodcls.py`（store_field 源类型）、
  `selfhost/asm.py` / `selfhost/asm_func.py`（field_heap=2 + dtor/gcrel pa_rc_dec_unknown）、
  `tools/selfhost_manifest.py` / `tools/selfhost_split_check.py`（新段登记 + 后置改动指纹）
- 工具产物（不入库）：`build/r61-scan*/`（本轮 scan 报告/tsv）
