# 89 — R38 heapval：G1/G2/G3 值面（list[类]/tuple[类]/dict[str,类]）与 for 迭代扩窗

> 分支 p47-heapval（基线 6f96aac7）；范围：自举 canonical 的 G1/G2/G3 值面与相关
> for 迭代（G16 延伸）。目标是把 **真 stage1-frontend**（pa_compiler 编译拼接后的
> lexer/parser/desugar）在 G8/G21 之后不再被容器值面挡住，同时保证 RC/GC 逐字节。

## 1. 结论

| 口径 | R37 基线 | R38 heapval |
|---|---|---|
| canonical 用例（IR+asm 逐字节 + CPython 运行等价） | 211/211（200688 行 asm） | **238/238（+27 例，241421 行 asm）** |
| 定向矩阵（G1/G2/G3 值面/迭代 31 例） | 16/25 | **31/31** |
| stage1 L0-L3 canonical 首错（官方 harness） | L0/L3=G8 open；L1/L2=G21 | 不变（非本批范围，见 §5） |
| L1_parser 在 G21 诊断修补后的下一堵墙 | `for iterable type bytes` | **`statement Raise`（G15）** |

零回归：既有 211 例 IR/asm 逐字节与总行数 200688 不变（仅新增 +27 例）；
`PYADAMAS_EXIT_DEC_ELIDE=0` 等 selfhost 简化开关契约未改，无新编译开关（无 registry/缓存键变更）。

## 2. 改动（selfhost/lower.py、selfhost/asm.py）

### 2.1 for 迭代扩窗（lower.py `gen_for_seq` / `gen_for_dict`）

逐字节复刻 stage0 `lower_for_seq` / `lower_for_range` 的循环脚手架：

- **list[任意元素]**（class/list/dict/tuple/标量）：按 `container_elem_ty` 派发到统一
  index 循环；元素借自容器（`index.get` → 写循环变量槽时 `pa_rc_inc` 再 `pa_rc_dec`
  旧值），cond 的 `len` 是 `patch_cond_reload_len` 在**循环体生成之后**分配的行号 0
  vreg（编号顺序逐字节）。
- **str 迭代**：顺序游标 `pa_str_char_at_cursor(seq, i, &cursor)`；`new_str_cursor`
  的两个 int 临时槽先发两条 dead `slot.addr`、再存 -1/0；每轮码点串 `push_temp`
  （**不进 fresh_vregs**）→ 循环变量槽走 retain。cond 直接用入口缓存的 len（不补丁）。
- **bytes 迭代**：先 `pa_bytes_to_list` 物化成 list[int]（临时栈持有一份）再走 list 路径。
- **同构 tuple 迭代**：同 list 下标循环但不补 len（tuple 长度不可变）；异构 tuple
  （stage0 元素类型推成 unknown）保持 fail-closed。
- **dict[str, 类] 迭代**（键插入序）：入口存 `pa_dict_version`；cond 先查「大小变化」
  （`len != 入口 len`）再查「键集合变化」（`pa_dict_version != 入口版本`），命中都发
  `pa_raise("RuntimeError", ...)` + 无终结死块（stage0 `end_unreachable`）；之后才是
  `i < len` 下标循环，元素 `pa_dict_key_at` 是借用（不再 rc_temp）。
- **循环水位 loop_mark**：body/incr/orelse/end 各一次 `pa_rc_cleanup(mark)`；循环体净
  push 与入口相同时整条脚手架删除（含 mark 指令，vreg 编号空洞保留）——`rc_mark_emit`/
  `rc_mark_erase` 与 stage0 `erase_cleanup` 同口径。R37 的 list 循环实现只覆盖
  「净 push 恒 0」形态，本批改为通用实现（体内有堆临时值的循环现在也逐字节正确）。

### 2.2 值面补齐

- `dict` 字面量值域放宽到堆类型（`dict[str, Node] = {"a": Node(1)}`）；`append`/
  `insert` 的空容器实参按目标元素类型定期望类型（`ds.append({})`）。
- `infer FOR` 的循环变量类型 = 容器元素类型（list[类]/list[list]/str/bytes/dict 键）。
- `list[类]` 的下标读写/pop/insert/嵌套/字段容器/参数返回在 R37 prescan 之上已可直接
  逐字节（本批补测试矩阵与回归用例）。

### 2.3 asm.py（后端发射器）

- 新增 IR 指令 `slot.addr`（`leaq 槽(%rsp) -> dst`，用于 str 迭代游标）；
  **取过地址的槽不参与命名槽提升**（stage0 `assign_slot_regs` 的 addr_taken 口径，
  score 不计），否则寄存器副本与地址写不一致。
- 新运行期调用白名单：`pa_str_char_at_cursor`、`pa_dict_version`、`pa_dict_key_at`、
  `pa_raise`、`pa_bytes_to_list`（均普通 ABI 调用）。
- `pa_disable_unknown_index` 口径补一条：模块出现 unknown 类型 vreg（str 游标 `slot.addr`
  产生）时**不得**关存活堆索引（stage0 `ir_module_needs_unknown_index` 同口径）；
  canonical 语料「无类 + 无 unknown」用例行为不变。
- 无终结指令的末块补兜底尾声（`xorl %eax,%eax; emit_epilogue()`，stage0 block.cpp
  同口径）——dict 迭代的 `end_unreachable` 死块会落在函数末尾。

## 3. 实测

复现：`bash tools/selfhost_asm_diff.sh $(pwd)/../pyadamas/build/lead/pyadamas --canonical`
（stage0 = 主仓库 build/lead/pyadamas 0.952，同机）。

- canonical：**238/238**（IR 逐字节 238、asm 逐字节 238、CPython 运行等价 238），
  合计 asm 行数 = 241421（既有 211 例 200688 行不变 + 新增 27 例 40733 行）。
- 新增用例（`tests/selfhost/asm_cases/`，命名不计编号）：
  `for_list_class_basic/build/break/field/methods/nested/param_ret`、
  `for_list_str_push`、`for_str_basic`、`for_str_push`、`for_bytes_basic`、
  `list_class_index_alias`、`list_class_pop_insert`、
  `dict_class_literal/in/field/for/list_for`、`for_dict_int/for_dict_str/for_dict_class_push`、
  `for_list_class_else`、`for_tuple_basic`、`tuple_class_mixed/3/param`。
- 定向矩阵 31/31（构造/append/下标读写/for-in/字段容器/参数返回/嵌套/pop/insert/别名
  /tuple 构造·解包·参数·同构迭代/dict 字面量·读写·in·字段·for·list[dict]/for-else/
  str·bytes 迭代/break·continue，均 IR+asm 逐字节 + 运行输出与 CPython 逐字节）。
  异构 tuple 迭代（stage0 推 unknown）保持 fail-closed（`unsup`，不静默错值）。
- **RC/GC 正确性判据**：上述例子的 IR 与 stage0 `ir -O0` 逐字节一致，即所有
  `pa_rc_inc/pa_rc_dec/pa_rc_temp/pa_rc_temp_take/pa_rc_cleanup` 序列、帧记录
  owned/scan_mask 位图、列表/字典/类实例的析构顺序完全同构；asm 逐字节一致进一步
  固定了内联 RC 序列与帧记录发射。运行等价（`build -O0` 可执行 stdout = CPython）
  覆盖了释放/复用路径。

## 4. for-in 语义与 RC 细节（契约）

- 序列先求值；若为借用（非 fresh）补 `pa_rc_inc + pa_rc_temp`（循环期间持有一份），
  语句边界 `pa_rc_cleanup` 释放。
- 元素写入循环变量槽：堆元素 `retain`（fresh 则 take）、覆盖前 `dec` 旧值；
  去糖后的循环变量槽按普通局部槽在出口释放。
- str 元素是**新分配**码点串：`pa_str_char_at_cursor` 返回值 `push_temp`（不进
  fresh_vregs）→ 写槽走 `rc_inc`（**不是** move_fresh），临时栈那份在每轮
  `cleanup(loop_mark)` 释放。
- dict 元素是容器内部借用：`pa_dict_key_at` 不 push_temp，写槽 `rc_inc`。

## 5. 未验证 / 风险 / 负结论

1. **stage1 官方首错未前进**：L0/L3 首错仍是 `call to unknown function open`（G8）、
   L1/L2 仍是 `attribute .ftext is not a field`（G21）——两者在源码序都早于 G1/G2/G3
   构造。诊断（只读副本、不改 selfhost 源）在打掉 G8/G21 后的墙序为：
   `heap parameter reassignment` → `slice of list[int]`（G19 剩余）→ `statement Raise`（G15）
   → `cast_i64`（未知内建）→ `float(str)` …… 即 G1/G2/G3 不是当前第一堵墙；
   本批保证这些墙之后到达的容器值面/迭代不再阻塞。L1 诊断（G21 修补）在本批把
   下一堵墙从 `for iterable type bytes` 推进到 `statement Raise`（G15）。
2. **dict 迭代的 RuntimeError 路径未做运行期验证**：构造「迭代中改 dict」需要
   异常捕获语义（G15 未落地），当前只验证了 IR/asm 与 stage0 逐字节同构；
   raise 死块的实际展开/栈清理依赖 stage0 运行期（asm 逐字节 ⇒ 与 stage0 产物等价）。
3. **fail-closed 面**：set/frozenset
   迭代、generator/自定义 `__iter__` 仍未建模（`unsup`，不静默错值）。
4. **无新编译开关**：本批全部是 selfhost pa 源码扩窗，不涉及 runtime/C++/优化遍，
   因此未跑 ASan/difftest（AGENTS §3/§4：未动 runtime/codegen）；canonical 逐字节
   是硬判据。canonical 语料里既有 211 例零回归、无 asm 行数变化。
5. `disable_unknown_index` 判定仍是对 stage0 `ir_module_needs_unknown_index` 的**保守
   子集近似**（本子集只可能出现 `slot.addr` 来源的 unknown vreg）；若后续 selfhost
   子集引入其它 unknown 来源，需按 stage0 的分项口径再收敛。
