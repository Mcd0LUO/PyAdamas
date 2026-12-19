# 131 — R59 m4-parity：L5 跨实现差异按族修复（lang_gaps / method_register / dataclass / ptag）

> 轨道 T-PARITY（战役 [124](124-selfhost-replace-cpp-plan.md) M4 门 G8.4/G8.5）。基线 master `d707f1b0`，
> 工作树 `.wt/p459-m4-parity`。改动面：`selfhost/`（lower/asm 的 lang_gaps 与 type_tags 发射）+ 本文件 +
> `tools/selfhost_split_check.py` 白名单。**本轮按用户指令不跑 canonical/fixedpoint/build/difftest/ASan**：
> 语义全部从 C++ 参考实现逐句推导，静态自检见 §6；数字除特别标注外均为 **R57 缓存产物（/tmp/p427prodspeed）**
> 上的实测分解与据此的投影，oracle 由 lead 批末统一跑。

## 0. 结论（先看这个）

1. **lang_gaps 模式已在 canonical 路径落地（lower 侧完整、asm 侧大半）**：触发判定（装饰器形态）、
   `pa_lang_gaps_enable()`、类方法运行期登记（`pa_method_register`）、`from dataclasses import dataclass`
   的 native import 全局、dataclass `__repr__`/`__eq__` 合成、堆槽 `slot_unknown` 口径全部按 stage0 复刻。
2. **P2（type_tags）发射已落地核心部分**：函数序言 ptag 侧信道清零、直调点「每形参一字」tag 数组 +
   `pa_ptag_in/len` 装填/清零、虚调用点清零、lang_gaps 帧 `debug_name` 重建。
3. **小探针上 IR 已可逐字节**：`p6`（dataclass+init/repr/eq+直调）与 `p7`（+list 字段/循环/多直调）的
   ref/pa **IR 文本 0 差异**（64-bit 常量归一化后；见 §6）；**asm 仅差 eq 函数本体**（p6：2420 vs 2372，
   −48 行；其余函数逐字节一致）。7 个既有 canonical 用例（无 dataclass）IR+asm 逐字节无回归。
4. **L5 的 G8.5 投影：asm 行差 −110,201 → ≈ −22k（−80%）**（分解见 §5）。剩余大头是 52 个含
   `pa_any_*` 动态分派函数的 unknown 域差异（stage0 单遍 typecheck 的 forward-ref unknown），
   属于「unknown 域建模」覆盖缺口，不是本轮 lang_gaps 语义缺口。

## 1. lang_gaps 触发语义（stage0 `src/main.cpp` 0.951）

- 判据：模块**顶层**某个 `ClassDef` 的**装饰器**是 dataclass 形态 —— `Name(dataclass)` /
  `Attribute(*.dataclass)` / 这两种的 `Call`（`@dataclass(...)`）；且编译文件是项目文件（非 stdlib /
  `python3.x` 路径）。canonical 输入都显式项目文件，pa 只复刻装饰器判据（stdlib 豁免不建模）。
- 命中后 stage0：typecheck 全局放宽（P4 语言缺口，强制 `type_tags=true` —— 即使
  `PYADAMAS_TYPE_TAGS=0`，见 `main.cpp` 的 `if (prog.lang_gaps && …) prog.type_tags = true`）；
  lower 入口发 `pa_lang_gaps_enable`、类定义处登记方法、dataclass 展开；asm 按 type_tags 形态发射。
- pa 实现：`selfhost/lower_import.py` 的 `lg_setup/lg_on/lower_lang_gaps`（`LANG_GAPS` 进程级状态），
  在 `lower_module_ir` 最前面（`cls_clear` 之前）判定，供 prescan/mod_scan/asm 三处使用。

## 2. A1：方法登记 + 运行期门控（lower）

stage0 `lower/class_lower.cpp`（0.951）：类定义点（方法体编译完、ctor 包装之前）按**声明序**对每个
`MethodKind::Normal`/`PropertyGetter`、未装饰、`slot>=0` 的方法发 `pa_method_register(qual, name, slot)`，
`qual = runtime_name + "." + 类名`；**FileLike 类（同时有 read+write 方法面）无条件登记**，其余类只在
lang_gaps 门控开时登记。pa 在 `gen_classdef` 的同一位置复刻（`lg_on() || read+write`）。

静态核对（当前 L5）：顶层类 56 个、方法登记 **422** 次（= R57 G8 实测 422）、distinct 方法名 **332**
（R57 实测 332）、其中 9 个已在旧字符串池 → 新增串 **323**（R57 实测 323）。字符串插入顺序 =
「qual、按声明序的方法名」，与 ref 的池序一致。

## 3. B/C：dataclass `__repr__`/`__eq__` 合成与 import 全局（lower）

- `__repr__`：`"Name(" + "f=" + repr(self.f) + ", " + … + ")"`（左深 BinOp），字段 repr 分派：
  str→`pa_repr_str`、容器(dict/list/bytes)在 lang_gaps 下→`pa_repr_any`/`pa_repr_bytes`（stage0
  `builtin_text.cpp` 的 lang_gaps 分支）、标量→`convert … str`；每步 push_temp、末尾 take。
- `__eq__`：`if isinstance(other, Name): __pa_dc_o: Name = other; return self.f == __pa_dc_o.f and …; return False`。
  `other` **无注解** → typecheck 后 unknown 域（isinstance 走运行期 `pa_is_instance_of(值, 类 id)`，
  类 id = `fnv1a64("__main__."+类名)` 的有符号 int64）；字段比较：str→`cmp.eq`、int→`cmp.eq`、
  list→`pa_list_eq(a, b, 元素链)`（stage0 `expr_ops_eq` 的 `append_elem_chain`：i/s/f/b/l/d/x）。
- 合成节点全部 `line = 类定义行`；方法按 init→repr→eq 顺序注入类体（已有同名方法不覆盖）。
- `from dataclasses import dataclass`（lang_gaps）**不再被 prescan 丢弃**：lower 语句处发
  `import.module <dataclasses>` + extern 全局 `dataclasses.dataclass` 装载 + 绑定全局写入（函数成员
  = inc/raw store/dec 旧值），类型 `func(unknown=?, **unknown) -> unknown`（globals 序与 ref 一致）。
- 堆槽 `slot_unknown`（stage0 `store_slot`）：堆槽收到 unknown/非堆源 → 覆盖释放与出口释放改用
  `pa_rc_dec_unknown`；unknown 源 retain 用 `pa_rc_inc_unknown`（`retain_for_store` 口径）。
- asm 侧同步：dataclass 合成方法补进类元数据方法表（asm_parse 的源码重扫），vtable/`.Lvtnames` 与
  ref 的 330→332 对齐。

## 4. ptag / P2（type_tags）发射语义（asm）

stage0（`tag.cpp`/`block.cpp`/`call.cpp`/`call_abi.cpp`）在 `type_tags` 构建下：

| 位置 | 发射 | 数量口径（L5） |
|---|---|---|
| 函数序言（无带 tag 形参） | `movq $0, %fs:pa_ptag_in@tpoff` + `…len@tpoff` | 2 行/函数（1601 函数） |
| 直调点 | 每个形参一字 tag 数组（静态 tag 立即数 / unknown vreg 读 tag 字）；`lea base,%r10; ptag_in`；`movq $N, ptag_len`；call 后清一对 | 4 行 ptag + N 行填数 |
| 虚/裸地址调用点 | 只清一对（不传数组） | 2 行/点（528 vcall） |
| 带 tag 形参的函数 | `$pt/$pb` 双入口 gadget + 序言 `emit_ptag_param_load`（11 行+每 tag 形参 2 行） | 仅 unknown 形参函数（L5：2 个 eq） |
| unknown 返回函数 | `%rdx` 返回 tag | 视函数签名 |
| 帧 | tag 区 = unknown 命名槽 + unknown vreg 各一字；`outgoing_bytes += 8*ptag_words` | tag.cpp/block.cpp |
| 静态 tag 映射（P2） | None=6 Bool=7 Int=1 Float=2 Str=4 Bytes=10 Tuple=8 Set=9 type/ClassObj=11 Big=12 其余堆=5 unknown/Optional/定宽=0 | `common/tag_defs.h` |

pa 实现位置：`asm_parse_meta.Module.type_tags`、`asm_parse.parse_ir` 同步 `ASM_TYPE_TAGS`、
`asm_sort.py`（tag 映射/`fn_ptag_words`/`call_ptag_words_direct`/`emit_ptag_call_pre|post`）、
`asm_analysis` 的出参区扩容、`asm_emit.gen_call_direct`、`asm_func` 的序言清零与 `fn_name` 帧名重建。
门控关（无 dataclass）时所有分支不发 → 既有 canonical asm 逐字节不变（§6 已抽样验证）。

## 5. G8 差异分解与投影（R57 缓存 L5，43,102 行）

R57 实测（`/tmp/p427prodspeed`）：IR globals 1478/1476、strings 3782/3435、funcs 1601/1597、
IR 行 436,029/432,548、asm **3,075,947/2,965,746（差 −110,201）**。按本轮实现逐族分解：

| 族 | 行数 | 覆盖情况 |
|---|---|---|
| ptag 侧信道（序言 2×1601） | 3,202 | **已实现** |
| ptag 直调点（4×11,829） | 47,316 | **已实现** |
| 直调 tag 数组填数（26,351 字，静态 tag 1 行/字） | ≈26,351 | **已实现** |
| 虚调用点清零（2×528） | 1,056 | **已实现** |
| `pa_method_register`（422×2） | 844 | **已实现** |
| `pa_lang_gaps_enable` | 2 | **已实现** |
| dataclass 4 函数 asm | 3,638 | **已实现**（repr/eq 合成） |
| 缺失字符串 347×16 行（323 方法名 + 22 repr 串 + 2 import） | 5,552 | **已实现** |
| 类/vtable/globals 派生（含 332 vtable） | ≈539 | **已实现** |
| **小计（预期消除）** | **≈88,500** | **−80.3%** |
| 剩余：52 个 `pa_any_*` 函数（unknown 动态分派 + 其 tag 槽/内联 RC 差异） | ≈11,000 | 未覆盖（unknown 域） |
| 剩余：eq 函数本体（`$pt` gadget/param load/tag 槽 owned_unknown/`type_tags` 版 rc 内联） | ≈0.5k | 部分（语义已对、asm 未逐字节） |
| 剩余：其它 unknown vreg 函数的 tag 内联/帧记录 | ≈10k | 未覆盖 |

**投影**：R57 口径 asm 行差 110,201 → **≈22k（−79.7%）**；IR 行差 −3,481 → 仅剩 any 函数体与
unknown 域形态（≈数百行）。R58 后 L5 从 43,102 → 51,483 行（+19%），绝对数按同比例放大，oracle 以
lead 批末实测为准。

## 6. 静态自检（本轮实际执行，非闸门）

1. `python3 tools/selfhost_splice.py gen --work /tmp/m4parity`：AST+token 双校验通过、各层顶层重名 0。
2. `python3 tools/selfhost_split_check.py`：6 组逆变换 + 顺序契约 + 行限全过（白名单 3 组 sha 已更新）。
3. **小探针逐字节对照**（自举编译器以 CPython 运行，注入 `len_bytes/cast_u64/cast_i64` 三个 pyadamas
   内建 shim；64-bit 常量按补码归一化后比较）：
   - `p6`（dataclass 全合成 + 直调）：IR 270/270 **0 差异**；asm 2420/2372，差异全部落在 eq 函数。
   - `p7`（+list 字段 list_eq、循环、多直调）：IR 377/377 **0 差异**；asm 3027/2977，同上。
   - 7 个 `tests/selfhost/asm_cases` 用例（无 dataclass）：IR+asm **逐字节 0 差异**（回归安全）。
4. `bash tests/check_size.sh`：通过（各拆分段 ≤1200 行）。

## 7. 待 oracle 验证（lead 批末）

1. **canonical 494/494 无回归**：门控关路径逐分支未变，但 `slot_unknown`/`tag_src` 等共享路径已动；
   预期无变化（7 例抽样已验证），全量请复核。
2. **L5 canonical 可编译且 IR/asm 近似值**：期望 IR 行差降到数百、asm 行差 ≈−80%；若 pa 在 L5 上
   新触发 **fail-closed**（例如某处的 `repr(list[list[str]])`/`isinstance` 形态），需按首错修正。
3. **stage2 fixed-point**：pa 产物现在额外包含 `pa_lang_gaps_enable`/`pa_method_register`/ptag 指令流；
   语义应为「stage1 二进制做同样事」（stage1 由 stage0 以 lang_gaps 编译），P1==P2 与 stage2==stage3
   需实跑确认。**风险点**：ptag 数组写入的是调用点出参区（`8*nstack(%rsp)`），帧长由
   `outgoing_bytes+8*ptag_words` 保证；p6/p7 探针帧完全对齐，但 L5 规模需 fixedpoint 复核。
4. **dataclass 语义**：`__repr__` 的容器 repr 走 `pa_repr_any`（lang_gaps 口径）、`__eq__` 的
   `pa_is_instance_of`/`pa_list_eq` 与 stage0 同；selfhost 自身不使用 Inst/Src 的 repr/eq，行为等价
   抽样应通过。

## 8. 已知未覆盖（后续轨）

1. `$pt/$pb` 双入口 gadget + `emit_ptag_param_load` + 带 tag 形参的帧（L5：2 个 eq 函数）；
2. `type_tags=true` 下 `gen_rc_unknown_tagged`/`gen_any_tagged`/`emit_call_dst_tag` 的 tag 编码分支
   （52 个 any 函数 + 少量 unknown vreg 函数）；unknown 形参槽的 `owned_unknown` 帧记录口径；
3. 间接调用（`call` op）tag 数组 —— 当前 L5 的 pa IR 实测 0 个间接调用，暂无影响；
4. landing pad / setjmp 返回点的 ptag 清零（异常路径）；
5. **unknown 域根因**：stage0 单遍 typecheck 把「定义在函数之后的模块级全局」在使用处当 unknown，
   产生 `pa_any_len/index/cmp`（52 函数 / 48,036 行）。这不是 lang_gaps 语义，需 pa 复刻单遍口径或
   建模 unknown 域；本轮未动（G8.4/G8.5 逐字节的最后一道坎）。

## 9. 复现

```bash
# 静态自检
python3 tools/selfhost_splice.py gen --work /tmp/m4parity
python3 tools/selfhost_split_check.py && bash tests/check_size.sh
# 小探针 ref/pa 逐字节（不构建 pa_bin；pa 编译器以 CPython 运行 L5_full.py）
#   ref: stage0 按 tools/selfhost_splice.STAGE0_CONTRACT_ENV 跑 ir/asm -O0
#   pa : python3 L5_full.py canonical <probe.py> <out.s>（+ len_bytes/cast_* shim）
```

## 10. 合并后回归修复（fixedpoint stage2 link，2026-12-12）

本轨合入 master（`acc83220`）后 `--fixedpoint` 闸门 FAIL：`stage2 = as+cc(P1 + rt.o)` 链接报
`pyadamas$dataclasses$v$0$init/$ready/$g$dataclass` 未定义。两个独立根因：

1. **运行期 import 发射是单 TU 无法链接的（lead 已修，`213f5266`）**：lower 的
   `import.module dataclasses`（C 族）引用的模块对象属于外部构建产物（stage0 `build` 才编链），
   而 stage2/l5_accept 只链接 `rt.o`。master 的修法是**恢复 `from dataclasses import dataclass`
   的编译期消解**（装饰器在展开时消费，运行期绑定在 pa 子集里不可用）→ 不再有 import 引用，
   链接自然通过。本轮不去重开运行期发射：pa 的 dataclass 支持就是编译期语义。
2. **R59 T-SPEED 的 IR 快加载路径绕过了 P2 交接（本轮修）**：合并进来的
   `selfhost/pc_irfast.py`（`PC_IRFAST_ON=1` 默认）用 `irf_load_module` 取代 `asm.parse_ir`，
   而 R59 的 `m.type_tags = lower_lang_gaps()` + `ASM_TYPE_TAGS[0]` 交接只写在 `parse_ir` 里 →
   lang_gaps 构建下 asm 侧 ptag 发射**整体静默失效**（G8.5 的 ptag 族回退且无闸门报警）。
   修法：`irf_load_module` 末尾补同一交接。
3. **lang_gaps 用户类用法缺口（本轮修，l5_accept 回归暴露）**：dataclass 合成 `__repr__`/`__eq__`
   使「类实例作为字段」的用法进入 lower：`repr(类实例)` → vcall `__repr__`（stage0
   `expr_dunder.cpp dunder_str(prefer_repr=true)`）、类实例 `==`/`!=` → vcall `__eq__`
   （stage0 `compare_ops.cpp lower_dunder_eq`，左类优先/右镜像）。两者都只在 `lg_on()` 门控内
   启用，非 dataclass 程序不变。

实测（worktree 分支 `p459-m4-parity2`，base=`843a3c9e`，stage0=`build/lead/pyadamas`）：

- `CHECKALL_FIXEDPOINT_FRESH=1 bash tools/checkall.sh --fixedpoint`：**PASS（162.8s）** ——
  stage2 链接/构建通过、**P1==P2 4,141,304 行 asm 逐字节**、stage2==stage3、行为等价 16/16；
- `bash tools/selfhost_asm_diff.sh … --canonical --run-sample 5`：**513/513 pass**，IR+asm
  逐字节（run-ok 抽样）；
- `bash tools/selfhost_l5_accept.sh`：**5/5**（全部 dataclass 用例 canonical 接受 + 链接 + 运行
  与 CPython 逐字节一致；修复前 `dc_two_classes` 因 `repr(Point)`/`Point == Point` 缺口被拒）。
