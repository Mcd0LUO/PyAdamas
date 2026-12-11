# 83 — R35 自举 stage2：类成员堆类型（str/list 字段 + 堆签名）+ f-string 进 canonical（IR+asm 108/108 逐字节）

> 状态：R35（goal round 8）并行子代理 heapfields；分支 `p43-heapfields`；基线 `2562411e`；2026-12-11。
> stage0 = 主仓库 `build/lead/pyadamas`（唯一构建者；本轮**未构建 C++ 编译器**、未改 `src/`/`runtime/`）。
> 改动面：`selfhost/lower.py`（+195/−60）、`selfhost/asm.py`（+124）、14 个 `tests/selfhost/asm_cases/*`
> （11 个 `cls_heap_*` + 3 个 `fstr_*`）、`tools/selfhost_gap_census.py`（注解支持口径同步）。

## 0. 结论（先看这个）

| 口径 | R34 基线 | 本轮 |
|---|---|---|
| canonical IR+asm 逐字节（`tests/selfhost/asm_cases`） | 95/95（78761 行 asm） | ✅ **109/109**（+14 用例；**101756 行 asm**） |
| R29 IR→asm 模式（同一批用例） | 95/95 | ✅ **109/109** 逐字节 |
| native e2e / 负例 | 36/36 / 25/25 | ✅ 36/36 / 25/25（零回归） |
| io e2e（R33） | 10/10 + auto + fail-closed + 负例 3/3 | ✅ 全绿（零回归） |
| tests/run 真语料 canonical 接受 | 15/738（13 条逐字节） | 15/738（13 条逐字节，**持平**；见 §6 负结论） |
| `lexer.py` 首 blocker | `class member type Name(str) (field Lexer.src)` | **`annotation Name(float)`**（`fmt_float_value(v: float)`） |

**一句话**：R34 留下的第一墙——**类成员的堆类型**——已拆：`str`/`list[int]`/`list[str]`/`dict[str,str]`/`类实例`
字段的读写 RC 口径、堆类型方法形参与返回、ctor 包装的堆形参、类元数据 `.Ldtor`/`.Lgcrel` 全部进 canonical 并逐字节；
顺带把 **f-string（无转换/无格式说明）** 进 canonical。`lexer.py` 的 **21/21 字段注解（含 8 个堆字段）与 33/33 方法签名
（22 个堆签名）已通过 pre-scan**，首 blocker 前移到顶层 helper 的 `float` 注解。

## 1. 类成员堆类型（lower.py / asm.py）

### 1.1 IR 形态（stage0 `ir -O0` 探针，逐字节契约）

| 构造 | IR（`ir -O0`，全部由用例钉住） |
|---|---|
| 堆字段写 `self.s = v` | `%r = load.slot v` → `%o = load.slot self` → `pa_rc_inc(%r)` → `%old = field.get %o+off` → `field.set %o+off = %r` → `pa_rc_dec(%old)` |
| 堆字段写 fresh RHS（`self.xs = [..]`、`self.s = self.s + w`、`A(...)`） | 先 `pa_rc_temp_take(%r)`（move_fresh，净 push −1），不 inc；其后同上一行 |
| 堆字段读 | `field.get %base+off`（**借用**，不 inc）；赋值/返回处按调用点规则 inc 或 take |
| `int`/`bool` 字段 | 原样（只 `field.set`/`field.get`，无 RC） |
| `__init__` 堆形参 → ctor 包装 | 包装入口 `%fn_mark` 后**每个堆形参占 1 个借用 vreg 空洞**（inc_params 的 load/inc 被 borrow 收尾删除）；出口 `release_slots` 只留 `const.int 0` 残影；顺序 = `obj.new` → 形参 load → `vcall` → `rc_temp_take` → `rc_cleanup` → 零值残影 → `return` |
| 方法堆返回（`-> str/list[...]`） | `return` 走 own_return_value：fresh 值 `pa_rc_temp_take`，借用值 `pa_rc_inc`；随后 `rc_cleanup(fn_mark)` + `release_slots` |
| `list[str]` 字面量 | 元素逐个 retain（`const.str` 静态串 → `pa_rc_inc`）×N → `list.new{...}` → `pa_rc_temp` |
| `list[str]` append | `pa_list_append(base, v, 1)`（第 3 参 = 堆元素 kind；元素先 retain）；`list[int]` 仍是 `(base, v, 0)` |
| `list[str]` 下标写 | 值 → 基址 → 下标 → `pa_rc_inc(v)` → `index.set base[idx] = v`（旧元素由运行期 `pa_list_set` 按 kind 释放） |
| 类元数据 dtor/gcrel | 有堆字段的类：`.Lvtmeta<i>` 第 9/10 字从 `0/0` 变成 `.Ldtor<i>/.Lgcrel<i>`，并在 `.file 1` 之后、函数体之前按类序发射 dtor（`pa_rc_dec` 逐个堆字段）+ gcrel（`pa_gc_unref_child`）；`obj.new` 的 `pa_obj_new` 调用**不变**（dtor 从实例头改走元数据后本就不用传） |

### 1.2 实现要点

- `lower.py`：`ann_ty` 支持 `list[str]`/`dict[str, str]`；新增 `sup_ty`（类成员允许类型集）
  与 `container_elem_ty`；`cls_ann_ty` 改走 `ann_ty + sup_ty`（未知类型名/float 仍 fail-closed）；
  新增 `retain_elem`/`store_field`（复刻 stage0 `move_fresh`+`store_field` 的 inc/take/旧值 dec 顺序）；
  `gen_assign_to` 属性/下标写走堆路径；list 字面量按元素类型 retain；`append` 支持 `list[str]`；
  `compile_ctor` 补堆形参借用空洞与 `release_heap_slots`；
- `asm.py`：`Src` 增 `cls_field_tys`（从源码注解补类型，IR dump 的 `class` 行只有字段数）；
  `field_heap_of` 判定堆字段位（str/list/dict/类名 → 1，int/bool → 0，其余 fail-closed）；
  `build_class_meta` 填 `cls_field_heap/cls_has_dtor`；`emit_class_meta` 按位发 `.Ldtor/.Lgcrel` 引用；
  新增 `emit_class_dtors`（与 `backend/codegen.cpp` 同文本/同顺序，SysV 口径）。

## 2. f-string（lower.py / asm.py，无 `!r`/`!s`/`!a`、无格式说明）

IR 形态（`lower_joined`）：`acc = const.str ""`（恒发，常为死 vreg）→ 逐段 piece：
字面量段 `const.str`（空段跳过）、`FormattedValue` 段 `raw = expr(value)` → `spec = const.str ""` →
`pa_fmt_i64/bool/str(raw, spec)` + `pa_rc_temp`（= stage0 `def_heap`：fresh take 快路径）→
段间 `pa_str_concat(acc, piece)` + `pa_rc_temp`（= stage0 `call_runtime+push_temp`：**不 fresh**，写槽走 retain）。

**行号坑（逐字节契约的一部分）**：f-string 内嵌表达式由子解析器从 **行 1** 重新编号，stage0
`cur_line_` 被改写成 1 后**不恢复**——所以 f-string 之后同一语句内的指令行号是 1，直到遇到下一个
表达式节点（= 语句行）/下个语句。`lower.py` 新增 `IrMod.expr_line`：`gen_stmt` 置为语句行、
`gen_expr` 入口复位 `cur_line`、`gen_joined` 对内嵌表达式临时置 1 并在结束后恢复 `expr_line`
（`cur_line` 保持 1）。`asm.py` 只需把 `pa_fmt_i64/pa_fmt_bool/pa_fmt_str` 加进 `GENERIC_RTS`。

## 3. 新增用例（14 个，全部 IR+asm 双逐字节 + 运行等价）

| 用例 | 钉住的形态 |
|---|---|
| `cls_heap_str_field` | str 字段：ctor 堆形参、字面量/形参写、读回、len |
| `cls_heap_str_concat` | `self.s = self.s + w`（fresh take 路径）+ int 字段混合 |
| `cls_heap_list_int` | `list[int]` 字段：字面量、append、下标读/写、len |
| `cls_heap_list_str` | `list[str]` 字段：字面量、append(flag=1)、下标读/写、方法返回 list |
| `cls_heap_mixed_fields` | int+str+list[int]+list[str] 四字段：元数据 named fields 全列 / dtor 只堆字段 |
| `cls_heap_method_sig` | 方法 str 形参/str 返回（无堆字段）：`w+w`、len、`#` 拼接 |
| `cls_heap_ctor_params` | `__init__(self, s: str, xs: list[int])`：ctor 包装 2 个堆形参借用空洞 |
| `cls_heap_field_local` | 堆字段读进堆局部槽（retain/dec）、返回借用值 inc |
| `cls_heap_two_classes` | 两个类各自堆字段：`.Ldtor0/.Ldtor1` 编号与顺序 |
| `cls_heap_class_field` | 类实例字段（`a: A`）：`obj.new` 写字段 fresh take、dtor 对类字段 dec |
| `cls_heap_list_bool` | `list[bool]` 字段：字面量、下标读、bool 返回 |
| `fstr_basic` | `f"{n}"`、`f"s={s}"`、`f"b={b}"`、多段拼接、纯字面量 f-string |
| `fstr_class_field` | f-string 写堆字段（retain 而不是 take）+ 读回 |
| `fstr_local_return` | f-string 赋局部（take）/注解局部/返回（own_return_value） |

## 4. 复现（同机 2026-12-11，48 核 Linux x86-64）

```bash
cd <worktree>
STAGE0=/src/luo-proj/pyadamas/build/lead/pyadamas
bash tools/selfhost_asm_diff.sh "$STAGE0" --canonical   # → pass=109 fail=0 ir_ok=109 runtime_ok=109 total_asm_lines=101756
bash tools/selfhost_asm_diff.sh "$STAGE0"                # → pass=109 fail=0（IR 模式同样 109/109）
SELFHOST_E2E_RT_O=/src/luo-proj/pyadamas/build/lead/rt.o bash tools/selfhost_e2e.sh "$STAGE0"  # 36/36 + 负例 25/25
bash tools/selfhost_io_e2e.sh "$STAGE0"                  # 10/10 + auto 10/10 + canonical fail-closed 10/10 + 负例 3/3
bash tools/selfhost_asm_diff.sh "$STAGE0" tests/run --corpus  # accepted=15 ir_identical=13（与基线持平）
```

首 blocker 复现（先按 harness 方式拼 `pa_compiler`）：`pa_compiler selfhost/lexer.py /tmp/x.s --mode=canonical`
→ `unsupported: annotation Name(float)`。

## 5. 「编译 selfhost/lexer.py 还差什么」更新（类成员墙已拆）

探针链（按模块声明序，前两步实测）：
1. `fmt_float_value(v: float)` 的 **float 注解** → `unsupported: annotation Name(float)`（新首 blocker）；
2. 把该注解临时改成 int 后 → `unsupported: statement leaf Import sys`（`import sys` 未建模）；
3. 再删 import 后 → `unsupported: call to unknown function ord`（canonical 未建模 `ord/chr`）；
4. 之后按静态 census 是：`bytes([...]).decode(...)`、`fmt_float_value` 的 float 局部/字面量、
   然后是 **类体**（dict 字面量/元素读写、str 下标/Slice、BoolOp 值语义、raise/ValueError、u64）。

静态 census（`tests/selfhost/asm_cases` 之外，`tools/selfhost_gap_census.py` + 本轮一次性脚本）：

| 缺口 | 处数 | 说明 |
|---|---|---|
| **float** | 注解 1 + 局部 1 + 字面量 5 | canonical 全链未建模 f64（新首 blocker） |
| **import** | 1（`import sys`） | 模块 import 未建模 |
| **ord/chr 内置** | 22（8+7 调用点 + 关联） | canonical 未建模 |
| **u64** | 8 个局部注解 + 14 处引用（cast_i64×2/cast_u64×6） | 未建模（R34 同） |
| **dict 字面量/元素** | 类体 `Dict` 4；dict 字段元素读写是 `Subscript` 117 的一部分 | `{}`/`{k:v}` 与 `d[k]`/`d.get` 都未建模 |
| **str 下标/Slice** | `Subscript` 117（str 部分）+ `Slice` 10 | 未建模 |
| **BoolOp 值语义** | 类体 70（全文 76） | bool 上下文已支持，非 bool 值语义仍 fail-closed |
| **raise/try** | `Raise` 22 / `Try` 1 | 异常未建模（最大剩余块） |
| **tuple** | 4 | Tuple 字面量/解构未建模 |
| **f-string 格式说明** | 1 个 JoinedStr（7/8 已支持） | `f"{ln:4d}:{cl:<3d} {name:<12s}"` 的 spec 未建模 |
| **list[str] `join`** | 4 | str 方法子集未含 join |

类成员本身（本轮已全部进 pre-scan）：**字段 21/21**（int 10、bool 3、dict[str,str] 4、str 2、list[int] 1、list[str] 1
→ 堆字段 8/8）；**方法 33/33** 签名（堆签名 22/22：21 个 str 形参、7 个 str 返回；`__init__` 的 str 形参已建模）。

## 6. 负结论（如实记录）

- `tests/run` canonical 接受 **15/738（13 条逐字节）**，与 R34 基线同机实测**完全一致**：该目录的类语料用
  str 方法/继承/dataclass/异常，仍在 fail-closed 边界之外；本轮价值不在该计数，而在 13 个专门用例把
  「类成员堆类型」钉进 canonical。
- **dict 字段只做到「注解/签名可接受」，值面未建模**：`dict[str,str]` 字段的写需要 dict 字面量或 dict 值来源，
  本轮没有实现 `dict` 构造/元素读写，因此 `Lexer.kw/two_ops/...` 仍写不进去（census 已量化）。
- f-string 只支持**无转换、无格式说明**；内嵌表达式只支持单行（多行内嵌表达式的子解析器行号未建模——
  多行时 stage0 行号是 1..k，本轮按 1 一致，超出即可能 IR diff，harness 会报而不静默）。

## 7. 未验证 / 风险

1. **dictionary 字段路径未实测**：`field_heap_of` 对 `dict[...]` 判 1、dtor/gcrel 会发 dec，但没有任何用例能构造
   dict 值（缺 dict 字面量），因此该路径的**运行期正确性**无证据（只有注解/元数据形状按 typecheck 口径推）。
   一旦后续实现 dict 字面量，需补 `cls_heap_dict_field` 用例。
2. **类实例字段**只实测单层（`a: A`，A 由本模块定义）；跨类/自引用类型字段、被继承类字段未测（继承本就 fail-closed）。
3. **f-string 行号口径**按「内嵌表达式单行」建模；多行 f-string 内嵌表达式会与 stage0 行号分叉（harness 会报 IR diff）。
4. `list[bool]` 注解在 `ann_ty` 里接受，但没有专门用例（list 字面量按 int/str/bool 分支接受 bool 元素，未单独钉）。
5. **未跑 ASan/difftest**：本轮零 `runtime/`、零 C++/codegen 改动（只改 pa 写的 lower/asm + 测试 + census 脚本），
   按 AGENTS.md §3/§4 不需要；零回归证据 = canonical 109/109 + IR 模式 109/109 + e2e 36/36 + 负例 25/25 + io e2e 全绿。
6. `ast 733/733` / `typecheck 871/871` 本轮未重跑：`selfhost/parser.py`/`desugar.py`/`typecheck.py` 零改动，
   两个 harness 的输入都不到 lower/asm。

## 8. TODO（下一轮）

1. **float**（新首 blocker）：`f64` 类型进 lower（局部/形参/返回/字面量/算术/比较/print/转换），asm 侧 xmm 口径。
2. **import / ord / chr**：模块 import 与内置转换（R33 native 已有，canonical 未建模）。
3. **dict 值面**：dict 字面量 `{}`/`{k: v}`、`d[k]` 读写、`dict.get/keys/items`（配合 dict 字段 dtor 实测）。
4. **str 下标/Slice**（147/10）与 **BoolOp 值语义**（70）、**raise/try**（22/1）、**tuple**（4）。
5. `list[str].join`（4）。
