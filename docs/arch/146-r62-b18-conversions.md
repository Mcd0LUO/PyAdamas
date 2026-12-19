# 146 — R62 T-COV B18：运算/转换族（coerce/BoolOp/AugAssign 槽加宽）

> 轨：r62-cov-b18（R62 覆盖波）。基线 master `fb3a9daf`（R61 末：corpus accepted 315、
> IR 逐字节 279、asm 逐字节 275、canonical 572/572）。分支 `r62-cov-b18`。
> 所有数字为实测（同一台机器 `build/r62` stage0 = `fb3a9daf` 的 C++ 编译器，sha16
> `f93880213d8d3951`；口径 = `tools/selfhost_corpus_gaps.py` / `selfhost_asm_diff.sh` 的
> 固定 -O0 简化开关 + `-O0` 对拍）。

## 0. 结论（先读这段）

| 项 | 基线（fb3a9daf） | **本轨末** | 增量 |
|---|---|---|---|
| corpus accepted | 315/748 | **332/748** | **+17** |
| IR 逐字节 | 279 | **283** | +4 |
| asm 逐字节 | 275 | **278** | +3 |
| B18 首错桶 | 40 例 | **14 例** | −26 |
| canonical（572 例 IR+asm） | 572/572 | **572/572** | 0 回归 |

- 解锁 17 例（集合差 cur−base，**lost 0**）：其中 `10_rc` / `422_aug_assign_float` /
  `491_bool_unary_arith` 三例 **IR+asm 全逐字节**；`421_boolop_mixed_numeric` IR 逐字节、
  asm 差 1 处（调用点栈布局/槽提升序，见 §4）；其余 13 例 accepted 但 IR 仍有差
  （根因是 B01 unknown 推断/rc 记账债，非 B18 转换面；见 §3 逐例归因）。
- `--merge --light` 全绿（T0 suite 242/0 失败、difftest 173 例 0 不一致、T4-AST 743/743、
  T4-canonical 572/572、check_size / binary_size / win64 / mn 全 PASS，TOTAL 1:36.73）。
- 负结论见 §5：datetime/fractions/decimal 模块类运算、用户类 `__add__`/一元 dunder、
  `list[int]`→`list[big]` 元素级提升、`cast_u8` 族、`int(str, base)`、链式比较仍是缺口。

## 1. 分诊（基线 B18 = 40 例首错实测）

`python3 tools/selfhost_corpus_gaps.py --rescan` 在基线树实测 B18=40 例首错，按首错归 5 族：

| 族 | 例 | 缺的能力 | 本轨处理 |
|---|---|---|---|
| coerce 矩阵 | 15 | `Lowerer::coerce` 只建模 int↔float；unknown↔float 装箱/解盒、Optional 剥壳、定宽 Convert、非数值直通全 fail-closed | **全量移植**（§2.1） |
| boolop/真值 | 3 | BoolOp 只支持 int/bool/str/float 同域；混合域 join=unknown、float 装箱槽、unknown 真值未建模 | **全量移植**（§2.2） |
| augassign | 5 | 目标槽加宽（int += float）/unknown RHS/big 目标未建模 | **全量移植**（§2.3） |
| binary/unary 非 int | 14 | datetime/timedelta/fractions/decimal 模块类运算、用户类 dunder（`__add__`/`__neg__`）、big 一元/u64 字面量一元 | **未做**（§5） |
| 其他 | 3 | ifexp int/str join、`str(u64)`、bool 下标、`int(str, base)` | 部分做（u64/bool 下标，§2.4） |

## 2. 实现（改动文件）

### 2.1 coerce 全量对齐 stage0 `Lowerer::coerce`（`selfhost/lower_base.py` + 尾段切分）

按 `src/lower/expr_convert.cpp:273` 的分支顺序逐条移植：
1. 数值标量：定宽目标（u64）恒发 `convert`；float 目标从定宽发 `convert`；其余 `from_int==to_int`
   直通（bool↔int、u64→int 无指令），否则 `convert`（含 **float→int**）。
2. 类指针之间无指令；容器同族指针无指令（保留原 list/dict/set/tuple unknown 洞规则）。
3. unknown 域：float→unknown 装箱 `pa_any_from_f64` + `pa_rc_temp_unknown`；unknown→float
   解盒 `pa_any_to_f64`；其余 unknown 与非数值目标机器字直通。
4. big 进出（原逻辑保留）。
5. **Optional 剥壳**（stage0 `TypeKind::Optional` 入口剥壳）：`X | None` 两侧都剥后再递归；
   None → Optional[T] 直通。解锁 261/566/deep_nest_destroy/gc_major_during_del/
   narrow_none_reassign/optional_numeric_convert 这一族。
6. `Path → str`（`pa_path_str`）。
7. 尾部非数值直通（stage0：`!num(from) || !num(to)` → v）：int→str、list[int]→list[float]、
   tuple→bytes、int→dict 等边界从此与 stage0 同口径（不再 fail-closed）。

另：`pa_any_to_f64`/`pa_any_to_i64` 注册进 asm 的 `GENERIC_RTS`（%rdi 实参、%xmm0/%rax
返回；`gen_rt_i1` 组口径）；`lower_base` 尾段挪入 `lower_base_a`（行限）。

### 2.2 BoolOp 全 join / 装箱 / unknown 真值（`selfhost/lower_expr.py`、`lower_op.py`、`lower_mod.py`）

- `expr_type(BoolOp)`：实现 stage0 typecheck 的 BoolOp 类型规则（`src/typecheck/expr.cpp`）：
  逐操作数 join（`boolop_join_ty`：int/bool→int、容器同壳逐元素 join、`list[unknown]` 与
  `list[T]` 洞填充、join(T,None)=Optional[T]）；**任一侧 big + 其它域 → unknown**、
  **float 与 int/bool 混 → unknown**（运行期动态分派）。
- `gen_boolop`：按 stage0 `lower_boolop` 逐行复刻 —— int/bool 单槽、其余双槽（tmp 判真/
  tmp_out 结果）、float→unknown 结果槽 **CPYFLOAT 装箱**（`pa_any_from_f64` + `rc_temp_unknown`）、
  `has_big` 独立分支（单槽 + 逐操作数 coerce）。
- `truth_val`：unknown/未定型值 → `pa_truth_unknown`（stage0 `TruthAny`）。
- `Return` 的 `own_return_value` 判据改用 **coerce 后 vreg 静态类型**（stage0 `vreg_ty(v)`；
  修掉 unknown→float 解盒后多发 `pa_rc_inc_unknown`）。
- asm 帧记录（`selfhost/asm_analysis.py`）：unknown 槽的 owned 判据补 `pa_rc_dec_unknown`
  出口释放序列；无释放的 unknown 借用槽（BoolOp/IfExp 的 `new_borrow_slot`）进 scan 清单
  （orq $2）而不是 owned_unknown（orq $1）。

### 2.3 AugAssign 槽加宽（`lower_stmt`/`lower_mod`/`lower_mod2`/`lower_infer2`）

stage0 typecheck `stmt_aug_assign`：`rt = binop_type(cur, vt)` 后 `assign(target, rt)` 会把
**变量槽/容器元素/类字段/全局**加宽成结果类型（且缓存目标表达式类型）。移植：
- `infer_stmt` 的 AugAssign 分支调 `aug_widen_target`（Name 局部/全局、self.field、
  `list[T]`/`dict[K,V]` 元素）；`infer_module_globals` 的模块级 AugAssign 调 `aug_widen_global`
  （env 与 `m.globals_t` 同步）；
- **模块级/类字段预扫 `aug_prescan_module`**（`lower_mod2.lower_module_ir` 在 `setup_globals` 后、
  任何函数 lowering 之前）：stage0 的 typecheck 先于全量 lower，`g += 0.5` 的全局与
  `self.v += 0.5` 的字段必须在模块体/其它函数降级前定稿。逐函数 best-effort（ValueError 跳过），
  模块级异常不得破坏既有程序（`print_borrow` 回归的根因，见 §4）。
- **typed literal 容器构造**：`Assign` 的容器字面量在目标存储类型（`storage_ty`）与字面量同容器
  种类时按 want 构造（stage0 `stmt.cpp` typed_literal → `lower_list_like(want)`/`lower_dict(want)`）：
  `gen_list_typed_literal`（复用 R50 实现）、`gen_dict_literal(..., want)`（新参数）。`d = {1:1}`
  在 `d[1] += 0.5` 后按 `dict[int,float]` 构造并逐值 convert。决策函数 `typed_container_want`
  落 `lower_infer2`（行限）。
- `gen_augassign`：float 目标支持 unknown RHS（两次 `pa_any_to_f64`，stage0 convert_to+tail 双转换
  口径）；int 目标两侧按目标类型 `coerce`（unknown 直通、float→int Convert）；**big 目标**
  `lower_big_binary` 等价（`big_bin_rt` + `coerce` 到 big + `rc_temp_push` + assign）。

### 2.4 其他小项

- **一元 +**（491）：typecheck 类型（bool→int）的 `un.pos`；big 恒等。expr_type + gen。
- **str(u64)**（334 部分）：`convert` 到 str（asm `pa_str_from_u64`）。
- **bool 下标**（491 的 xs[True]）：bool 是 int 子类型，下标 coerce 无指令 → 放行。
- **f-string u64**：`fmt_fn_for(u64) = pa_fmt_u64`（334 的后续门）。

### 2.5 拆分段行限（`tools/selfhost_split_check.py` 指纹同步）

改动使 4 段超 1200 行硬限，按「邻段纯文本再切」处理（拼接顺序不变，manifest 列表不变）：
`lower_stmt.py`→`lower_stmt_a.py`（尾部 237 行）、`lower_ir.py`→`lower_decl.py`（50）、
`lower_op.py`→`lower_op_eq.py`（73）、`lower_mod.py`→`lower_mod_a.py`（251）；
`fn_vty`/`own_ret_ty`/`typed_container_want` 落 `lower_infer2.py`。`POST_SPLIT_EDITS` 的
lower / asm 组指纹已同步（lower `3773a71503c0d459`、asm `3fdd9cb2252a2e54`）。

## 3. 解锁清单（17 例，cur−base 集合差；lost 0）

| 用例 | 首错族 | IR 逐字节 | asm 逐字节 |
|---|---|---|---|
| 10_rc | B18 boolop | ✅ | ✅ |
| 422_aug_assign_float | B18 augassign | ✅ | ✅ |
| 491_bool_unary_arith | B18 unary | ✅ | ✅ |
| 421_boolop_mixed_numeric | B18 boolop | ✅ | ❌ |
| 260_dict_hole_fill | B18 coerce | ❌ | ❌ |
| 283_simd | B18 coerce | ❌ | ❌ |
| 329_type_tags_repr | B18 unknown↔float | ❌ | ❌ |
| 331_type_tags_rc | B18 coerce | ❌ | ❌ |
| 380_statistics | B18 list[float] | ❌ | ❌ |
| 426_boolop_truthiness | B18 boolop | ❌ | ❌ |
| 487_append_list_rc | B18 int→str | ❌ | ❌ |
| 562_for_rebind_types | B18 unknown↔float | ❌ | ❌ |
| 566_entry_global_borrow | B18 Optional/None | ❌ | ❌ |
| any_callback_float_ret | B18 unknown↔float | ❌ | ❌ |
| deep_nest_destroy | B18 None→list | ❌ | ❌ |
| gc_major_during_del | B18 None→list | ❌ | ❌ |
| net_udp | B18 int→str | ❌ | ❌ |

**13 例 accepted-but-IR-diff 的归因**（与 R61 质量债同源，非本轮转换面）：
- 全局/槽/容器元素类型推断差异（stage0 unknown 收敛 vs pa 具体类型）：260/283/329/331/380/
  487/562/566/deep_nest/gc_major/net_udp/426；
- unknown 域的 rc kind / mark 记账（pa_rc_inc vs pa_rc_temp_take、pa_rc_dec vs
  pa_rc_dec_unknown）：260/gc_major/net_udp；
- 421 IR 逐字节但 asm 差 1 处：调用点 out_bytes/槽提升序（stage0 提升 s1→%rbp、pa 提升 s0），
  属 M4 后端槽分配 parity 面（canonical 572 不覆盖该形态）。

## 4. 负结论 / 过程中修掉的回归

- **print_borrow 回归（已修）**：模块级 AugAssign 加宽预扫对 RHS 做 eager `expr_type`，
  在「循环变量类型尚未定稿」的模块级 for-body 上抛 unsupported（s.area()），使基线 accepted
  的 print_borrow 变 rejected。修法 = 该分支 try/except 跳过（加宽是 best-effort，正文 lowering
  仍按原路径定稿）。修后 print_borrow 恢复 **IR+asm 逐字节**。教训：全局推断 pass 里不得
  提前求值正文原本不求值的表达式。
- **--merge --light（跳过 fixed-point）**：本轨按 lead 约定不跑 T5/ASan，T4 的 stage2
  fixed-point 留给 lead 的轮末 T5；canonical 572/572 与 T4-AST 743/743 已在本轨闸门内实测。

## 5. B18 剩余 14 例（未做，负结论/前置条件）

| 用例 | 首错 | 缺的能力（前置） |
|---|---|---|
| 143_datetime_timedelta / 146_datetime_extra | binary op - / // on non-int | datetime/timedelta **算术** rt 与类型（pa_datetime_diff/add_delta/timedelta_*）；lower_natcls 目前只有构造/字段 |
| 169_stdlib_fractions / 402_fraction_big / 534_fractions_accept / 535_decimal_accept / fractions_unary | binary op +/*/- on non-int | fractions.Fraction / decimal.Decimal 模块类（B04 模块类 + 运算 dunder） |
| 22_exception / 41_decorators / 497_class_semantics | binary op + on non-int | 用户类 __add__/__radd__/__iadd__ dunder 分派（lower_op 只有 eq/cmp dunder） |
| 176_unary_dunder | unary - on non-int | 用户类一元 dunder（__neg__/__pos__/__invert__）与 __bool__/__len__ 真值 |
| 438_big_const | unary - on non-int | u64/定宽字面量的一元定型 + big 折叠形态（-<u64 字面量>） |
| 278_gc_incr_cycle_churn | augassign rhs type dict[unknown, unknown] | 字典自环（d['self']=d）后 d[k] 值类型仍是 B01 unknown 洞 |
| minmax_key_len | ifexp branch types int / str | ifexp join 的 unknown 域（join(int,str)=unknown 槽 + print_any）；stage0 同形态可得 |
| 444_container_elem_widen | in list[big] | promote_container 的 list[int]→list[big] 元素级拷贝循环（src/lower/expr_promote.cpp，~60 行 IR 块） |
| 334_fixed_int_io_unknown | call to unknown function cast_u8 | 定宽整数 u8/u16/u32 的类型面（cast_u8 族、convert 到窄定宽）——独立 P1 面 |
| 261_is_none_msgs | int argument count | int(str, base) 双参形态（stage0 pa_str_to_i64(s,base)） |

## 6. 复现

```bash
# 语料分诊/接受数（口径与 --corpus 同）
python3 tools/selfhost_corpus_gaps.py --stage0 build/r62/pyadamas --work build/r62-gaps \
    --rescan --json build/r62-gaps/report.json --tsv build/r62-gaps/gaps.tsv
# canonical 572/572
bash tools/selfhost_asm_diff.sh build/r62/pyadamas --canonical
# 本轨闸门（跳过 T5/fixed-point；T0+T4）
PYADAMAS_BIN=$PWD/build/r62/pyadamas SUITE_BUILD_DIR=$PWD/build/r62 \
    bash tools/checkall.sh --merge --light --no-build
```

实测：corpus 748 例 accepted=332（IR=283、asm=278）、stage0_skip=2、rejected=414；
canonical pass=572 fail=0 ir_ok=572 total_asm_lines=674736；--merge --light TOTAL 1:36.73 全绿。
