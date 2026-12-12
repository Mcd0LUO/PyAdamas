# 142 — R62 M4 子轨：虚调用去虚拟化（devirt）移植（2026-12-12）

> 基线 master `fb3a9daf`（R61 末）。worktree 分支 `r62-m4-devirt`。本轨只做 stage0 后端在
> `opt_level>=2`（INLINE_OPT 默认开）对 `vcall` 的**去虚拟化发射**（`src/backend/vcall_inline.cpp`
> 的 `gen_guarded_vcall`：叶子整数方法内联 `int_leaf` + INLINE_OPT P2 守卫直调），
> 不改 C++、不改 runtime、不改 lower/opt pass。
> 所有数字为本机实跑；stage0 = 本树 `build/r62/pyadamas`（clean，无实验补丁）；
> pa = `tools/selfhost_manifest.py --emit compiler` 拼接源经 stage0 `build -O1` 构建。
> 语料 `tests/selfhost/asm_cases` 572 例；参考 env = [140](140-r61-m4-ra.md) 的 contract env
> （canonical -O0 简化开关）+ `PYADAMAS_STDLIB`；asm 逐字节 = pa `<src> <out> --mode=canonical
> --opt-level=2` 的 `.s` 与 stage0 `asm -O2` 的 stdout 相同（两侧同一绝对路径）。

## 0. 结论摘要

| 指标（572 例 canonical，contract env） | R61 末 | 本轮 |
|---|---|---|
| **pa -O2 asm == stage0 -O2 asm（默认口径）** | **198/572** | **248/572（43.4%）** |
| 其中 devirt 标记例（stage0 -O2 asm 含守卫序列） | 104/572 | 104/572 |
| devirt 标记例中本轮修复 | — | **50（+50 例，零回归）** |
| devirt+layout 两形态都去掉后可匹配（组合上限，见 §3） | — | **337/572（58.9%）** |
| canonical -O0（IR+asm 逐字节） | 572/572，674,736 行 | **572/572，674,736 行（零回归）** |
| pa -O2 asm 可被 GNU as 独立汇编 | 572/572 | 572/572 |

- **+50 例，且与 nodevirt 归因实验的「devirt 独占阻塞」集合完全一致**（逐例核对）：
  修复集合 == 归因预测集合，无一个额外命中也无回归。
- **没有达到任务给的 +80 目标**：devirt 标记 104 例里只有 50 例是「devirt 是唯一剩余差异」；
  另 14 例同时被块布局 pass 阻塞（两者都移植后会一起转绿），剩余 40 例被
  opt>=1 的其它后端形态阻塞（`list.append` 内联 19、`list[i]` 带上界检查内联 26、
  形参入口寄存器直通 6、FP 提升/向量化等组合）。见 §3 的逐例归因。

## 1. 复刻对象（stage0 -O2 的 devirt 形态）

stage0 `backend/ops.cpp` 的 `IrOp::VCall` 在 `opt_ >= 2` 时先试 `gen_guarded_vcall`
（`src/backend/vcall_inline.cpp`），命中以下两形态之一则**整条 vcall 换成守卫序列**，
否则原样发 `call *slot(%r11)`：

1. **叶子整数方法内联**（`int_leaf`，与 INLINE_OPT 无关，-O2 恒开）：接收者静态类在
   本模块；候选类 = 该类及其子类闭包内该 vtable 槽的实现，函数体是**精确**的三类小形态
   （整块匹配，不跳过任何指令）：
   - `const.int` 返回（`def m(self)->int: return 7`）；
   - 单字段读 `return self.x`（LoadSlot + FieldLoad，off>=8、8 对齐、off/8<=n_fields）；
   - 两字段 add/sub/mul `return self.a + self.b`（6 条指令整块）。
   候选最多 4 个类、按实现指针去重/分组（覆盖类数降序、同数按首现序稳定排序）。
   发射形态：`self->vtable[slot]` 装到 `%r11`，逐组 `leaq .LfNe(%rip), %r10; cmpq %r10,
   %r11; je hit`，然后**慢路径 = 原 vcall 逐字节**（`jmp done`），每个命中标签内联叶子体。
2. **INLINE_OPT P2 守卫直调**（`gen_guarded_vcall_direct`）：非叶子小方法的
   monomorphic/dimorphic 调用点（候选类 <=2，超过 2 个候选**整点放弃**）；候选函数
   条件 = 实参数匹配（形参数 == 显式实参数+1）、非生成器/无 env 槽/无 handler/无 EH
   区域、指令数 <=32、块数 <=4。命中路径发 `call .LfNe`（入口别名直调），
   失败回退原 vcall；两条路径的实参装填/结果落盘与间接版逐字节一致。

守卫比较的是 **vtable 槽里的实际实现指针**（与 stage0 同一安全论证）：指针相同 ⇒
慢路径会调到同一入口 ⇒ 快路径与慢路径逐条等价；闭包外接收者/替换类实例必然失配 →
回退原 vcall，语义不变。整个守卫序列发射在 VCall 指令位置（EH 保护区覆盖快/慢路径）。

## 2. 已做（本轨交付，全部 -O0 零调用）

新增自举段 `selfhost/asm_o2_devirt.py`（396 行）：
- 判据复刻：`dv_class_index`/`dv_base_in_mro`（cls_mro 子类闭包）、`dv_has_eh`/
  `dv_handler_flag`（候选函数门禁）、`dv_field_ok`/`dv_int_leaf`（三类叶子形态，
  含 `params.size()==1`、`params[0]` 类类型、`ret==int`、单块、`return` 最后一条）、
  `dv_leaf_candidates`（第 5 个候选整点放弃）、`dv_direct_func_ok`（P2 候选门禁）、
  `dv_emit_leaf`/`dv_emit_direct`（守卫序列 + 叶子体 + 慢路径 + 直调快路径）、
  `o2_try_guarded_vcall`（入口判据 + 路径选择，`ASM_OPT2==0` 直接返回 0）。
- 标签分配顺序与 stage0 完全一致：`vleafdone`/`vleafhit`、`vdcallend`/`vdcallhit`
  的 `fresh_label` 调用点与 `std::stable_sort`/去重顺序逐条对齐（逐字节前提）。
- 接线：`selfhost/asm_func.py` 的 `gen_vcall` 增加 `keep_int_result`/`direct_fn` 两参
  （直调目标 `entry_ref(fn)`、结果留 `%rax` 不落 dst），`gen_inst` 的 `vcall` 分支先走
  `o2_try_guarded_vcall`、未命中再发原 `gen_vcall`。
- `tools/selfhost_manifest.py` asm 组顺序插入 `asm_o2_devirt.py`（asm_o2.py 后、
  asm_emit_alu.py 前）；`tools/selfhost_split_check.py` 拆分段列表 + 后置改动指纹
  `00d6b12f7addf549`（`python3 tools/selfhost_split_check.py` 全 EQUAL、行限全 <=1200）。

## 3. 测量与归因

### 3.1 默认口径

| 项 | 数值 |
|---|---|
| pa -O2 asm 逐字节 | **248/572（43.4%）**；基线（本轨改动前同环境实测）198/572 |
| 修复集合 vs 归因预测集合 | **完全一致（50 == 50）**；`m1_equal - m0_equal` 与
  「stage0 打开 devirt 关掉其它」归因实验的独占集合逐例相同 |
| 回归集合 | **0**（原 198 例全部仍逐字节） |

> 基线口径说明：140/141 号文档记录 R61 末默认口径为 192/572；本轮在 `fb3a9daf`
> 上以同一 contract env 复测为 **198/572**（差 6 例，属于 R61 收尾合并/测量窗口差，
> 非本轨引入）。本轨所有前后数字都在同一进程环境内复测，结论不受影响。

### 3.2 devirt 标记例的归因（104 例）

判据：stage0 clean `asm -O2` 输出含 `cmpq %r10, %r11` 守卫比较（= 命中 devirt 的例；
共 104 例，与 141 号文档「devirt 103 例」同口径）。三类：

| 类别 | 例数 | 说明 |
|---|---|---|
| **devirt 独占** | **50** | 本轮修复；去掉 devirt 后 stage0 asm 与 pa 逐字节相同 |
| devirt + layout（两者都需） | 14 | 块布局 pass 未移植；单独去 devirt 或单独去 layout 都不够 |
| devirt + 其它后端形态 | 40 | 见下，被 opt>=1 的其它未移植形态阻塞 |

两类特殊形态实测分布（stage0 clean asm）：`guarded direct call` 103 例、
叶子内联（`vleafdone`）4 例（const/field/add 三种叶子形态都出现）；
`try_fuse_guarded_vcall_add`（`total += s.area()` 的 R26 融合，`guarded return in %rax`）
在 572 例中 **0 命中**，故本轨未实现该融合（见 §4）。

40 例「devirt + 其它」的阻塞形态（按 ref 缺失行标记计数，逐例可多标）：
`list[i]` 带上界检查的内联装载（`opt_>=1`，`src/backend/call.cpp gen_index_load`）26 例；
`list.append` 内联快路径（`opt_>=1`，`inline_containers.cpp gen_append_inline`）19 例；
形参入口寄存器直通（R36 param pin）6 例（`cls_global_instance`/`cls_implicit_local`/
`cls_implicit_ctor_param`/`cls_implicit_call_local`/`cls_method_args`/`tuple_class_mixed`，
差异只有序言 pushq/参数槽 3~10 行）；其余为 FP 提升/向量化/tag 组合。

### 3.3 组合潜力（与 layout 轨合并后）

用未提交的归因 harness（临时 patch stage0：`PYADAMAS_R62_NODEVIRT` 关 devirt；
`PYADAMAS_BLOCK_LAYOUT=0` 关布局）在 572 例上测四口径 vs pa 基线（无 devirt/无 layout）：

| 参考口径 | 逐字节例数 | 相对基线 |
|---|---|---|
| stage0 clean（devirt+layout 都开） | 198 | — |
| 关 layout | 273 | +75（layout 独占） |
| 关 devirt | 248 | +50（devirt 独占，= 本轮） |
| 关 devirt+layout | **337（58.9%）** | +139（两者合计；14 例需两者同时移植） |

⇒ **layout 轨合并后本轨的边际增量 = +64 例**（50 独占 + 14 共有），两者合并即
**337/572（58.9%）**，超过 R62 默认口径 50% 的目标（前提：layout 端口逐字节）。
14 例共有：`async_method_await` `cls_if_method` `dict_class_field` `dict_class_for`
`dict_class_in` `for_iter_user_class` `for_list_class_break` `for_list_class_else`
`gen_method_iter` `str_cmp_eq_lit` `tag_arith` `tag_arith_loop` `tag_cmp` `tag_tagstore`。

## 4. 负结论 / 未做

1. **devirt 单独只能 +50，达不到 +80**：104 个 devirt 标记例中 54 例还有非 devirt 差异；
   devirt 是必要非充分条件。+80 需要同时移植至少 `list` 下标内联（opt>=1）或
   append 内联（opt>=1）之一族。
2. **vcall-add 融合未做**：`try_fuse_guarded_vcall_add`（`total += s.area()` → 守卫 +
   `addq`/`vcall.add.inplace` 融合）在 572 例 canonical 语料 0 命中；其判据还要复用
   `can_fuse`/`can_fuse_global` 的槽/全局融合面。L5 自编译源（-O2 端到端）可能命中，
   属后续工作中的尾部形态。
3. **MI thunk 的 delta 修正未建模**：叶子路径在 stage0 里对多继承 adjustor thunk 会先
   补 delta（`mi_thunk_delta`）；pa 的 asm 解析没有 thunk 元数据。canonical 572 例无多继承
   thunk 形态（单继承/类布局），故按 delta=0 发射；遇到多继承会**保守失配**（不会静默错发，
   因为守卫比较实际实现指针，命中路径 delta 错才会错——当前只在单继承语料上验证）。
4. **`PYADAMAS_INLINE_OPT=0` 的 -O2 口径未区分**：-O2 下 pa 侧 `ASM_OPT2==1` 即按 INLINE_OPT
   默认开发射 P2；参考 env 未设该开关，故同一口径。用显式 `=0` 的 stage0 对拍会差 P2 段。
5. **IR 级 devirt（P8 `PYADAMAS_DEVIRT_GUARD` / `PYADAMAS_DEVIRT_VCALL`）不做**：两者
   默认关，canonical IR 无 `guard_fn` 标注，不在 -O2 默认发射面。
6. **未跑**：difftest / ASan / T5（本轨只改 pa 的 -O2 发射，-O0 与 canonical 契约不变）；
   -O2 产物只做逐字节与可汇编校验，未做运行等价抽查（快路径与慢路径等价性由 stage0 的
   同一安全论证保证，且 572 例 asm 由 stage0 基准对照）。

## 5. 复现

    git -C /src/luo-proj/pyadamas worktree add /src/luo-proj/.wt/r62-m4-devirt -b r62-m4-devirt fb3a9daf
    cd /src/luo-proj/.wt/r62-m4-devirt
    cmake -S . -B build/r62 -G Ninja -DCMAKE_BUILD_TYPE=Release && cmake --build build/r62 -j8

    # pa = manifest 拼接源经 stage0 build -O1
    python3 tools/selfhost_manifest.py --emit compiler > /tmp/pa_src.py
    build/r62/pyadamas build -O1 -o /tmp/pa /tmp/pa_src.py

    # 逐例对拍（contract env = docs/arch/135 的 SIMPLIFY_ENV + PYADAMAS_STDLIB）
    #   stage0: build/r62/pyadamas asm -O2 <case> > /tmp/a.s
    #   pa:     /tmp/pa <case> /tmp/b.s --mode=canonical --opt-level=2
    #   cmp /tmp/a.s /tmp/b.s   # 期望 248/572 相同

    # -O0 零回归
    bash tools/selfhost_asm_diff.sh build/r62/pyadamas --canonical   # pass=572 fail=0

## 6. 交付物

- `selfhost/asm_o2_devirt.py`（新增段，396 行）：devirt 判据 + 发射（见 §2）。
- `selfhost/asm_func.py`：`gen_vcall` 加 `keep_int_result`/`direct_fn` 参数；`gen_inst`
  的 `vcall` 分支接 `o2_try_guarded_vcall`。
- `tools/selfhost_manifest.py`：asm 组顺序插入新段。
- `tools/selfhost_split_check.py`：拆分段列表 + 后置改动指纹 `00d6b12f7addf549`。
- 本文件。
