# 73 — canonical 全链：AST → 忠实 stage0 IR → asm（R30）

> 状态：2026-12-11，R30 自举轮（goal round 3），分支 `p38-lower3`，基线 `7e949351`。
> 本文数字全部在本分支实跑（stage0 = 主仓库 `build/lead/pyadamas`，Release，同机）。
> 复现：`bash tools/selfhost_asm_diff.sh <stage0> --canonical`。

## 1. 目标与结论

R29 留下两个半成品：`selfhost/pa_compiler.py` 有自己的 native 后端（可运行但**与 stage0 asm 不逐字节**），
`selfhost/asm.py` 能把 stage0 `ir -O0` 文本发射成与 stage0 `asm -O0` 逐字节相同的汇编，
但缺一个把 pa 侧 AST 变成**忠实 stage0 IR 文本**的 lower 段（R29 README §4 的负结论）。

本轮补上 `selfhost/lower.py`（pa 写的 IR 文本生成器），并把 pa_compiler 接通 **canonical 全链**：

```
src.py ──parser.py(AST)──> lower.py(忠实 IR 文本) ──> asm.py(IR -> x86-64) ──> out.s
stage0 `ir -O0`  ───────────────(逐字节 diff)──────────────┘
stage0 `asm -O0` ─────────────────────────────────────(逐字节 diff)──> ref.s
```

| 口径 | 结果 |
|---|---|
| **中间 IR 逐字节**（lower 产出的 IR vs stage0 `ir -O0`） | **29/29**，合计 **2351 行 IR** 全同 |
| **asm 逐字节**（canonical 全链 vs stage0 `asm -O0`） | **29/29**，合计 **15970 行 asm**，0 diff |
| GNU `as --64` 语法校验 | 29/29 通过 |
| 发射确定性（同一源码两次 canonical） | 29/29 逐字节相同 |
| 运行等价（stage0 `build -O0` 产物 stdout vs CPython 3.14） | 29/29 一致 |
| e2e（`tools/selfhost_e2e.sh`，默认 native 后端） | 15/15，与 R29 相同 |
| e2e 用例在 canonical 下的覆盖 | 5/15 可 lower（其中 4 个 IR+asm 逐字节；1 个 elif 行号差异，见 §6） |
| canonical 单例编译（parse+lower+IR 写盘+asm 发射，含进程启动） | 平均 **3998us/例**（29 例） |

结论：**「AST→IR→asm」全链在 int 子集上与 stage0 逐字节一致**，R29 §4 的负结论清除；
canonical 与 native 两条后端并存（默认仍是 R29 native，理由见 §5.2）。

## 2. 管线与用法

### 2.1 源码拼接（amalgamation）

`lower.py` 不是独立编译单元，和 R28/R29 一样并入单二进制：

```bash
{ awk '/^def main\(\) -> int:$/{exit} {print}' selfhost/parser.py;
  awk '/^def main\(\) -> int:$/{exit} {print}' selfhost/asm.py;
  cat selfhost/lower.py;
  cat selfhost/pa_compiler.py; } > /tmp/pa_compiler_src.py
build/lead/pyadamas build -O1 -o /tmp/pa_compiler /tmp/pa_compiler_src.py
```

拼接后 **7177 行**（parser 2897 + asm 1838 + lower 1670 + pa_compiler 806，去各自尾部 main 后实测）；
stage0 `build -O1` 一次通过（lower.py 本身就是合法 pa：类型标注、无 dict/闭包/默认参数）。

### 2.2 三种模式

```
/tmp/pa_compiler <src.py> <out.s> [--stats] [--mode=native|canonical|auto]
```

| 模式 | 行为 | 默认 |
|---|---|---|
| `native` | R29 自带后端（`%rax`/`%rbp` 槽位；支持 `// %`、str print 等） | **是**（保持 R29 行为；自包含 .s 可直接 `cc`） |
| `canonical` | AST → `lower.py` → 忠实 stage0 IR 文本 → `asm.py`；**同时把 IR 写 `<out.s>.ir`** 便于对拍诊断 | 否 |
| `auto` | 先 canonical，lower 因结构不支持抛 `ValueError` 时回退 native | 否 |

canonical 的 .s 与 stage0 `asm -O0` 逐字节相同，因此它面向 **pyadamas runtime**（`build` 内部会链接），
不能像 native 路径那样直接 `cc -O0 out.s -o bin`（缺 `pa_*` 运行期符号；R29 asm harness 同样只做 `as --64` 校验）。
默认保持 `native` 正是为了不破坏 R29 文档里的 `cc` 手跑流程。

```bash
# canonical 手跑（env 与 asm harness 相同的 10 个固定开关下）
src=$(realpath tests/selfhost/asm_cases/params_add.py)
PYADAMAS_NO_RA=1 ... /tmp/pa_compiler "$src" /tmp/x.s --mode=canonical --stats
diff /tmp/x.s.ir <(build/lead/pyadamas ir -O0 "$src")   # 空 = IR 逐字节
diff /tmp/x.s   <(build/lead/pyadamas asm -O0 "$src")  # 空 = asm 逐字节
```

## 3. 反推出的 stage0 IR 契约（lower.py 的规格）

### 3.1 模块头 / 数据段

* `; globals: N`、`global g<i> <name> : <ty>`：全局**按模块体语句顺序**（`hoist_globals`/`scan_globals`）
  先分配，`__name__`/`__file__` 最后追加（因此它们是 g<last-1>/g<last>）；
* `string #0 = "__main__" (pub 8)`、`string #1 = "<绝对源路径>" (pub <码点数>)`；
  IR 文本要求源路径与传给 stage0 的完全一致（harness 统一 `realpath`）；
* 类型串：`int` / `bool` / `str` / `None` / `func(int, int) -> int`（`type_name_impl` 口径）。

### 3.2 vreg 编号：每语句 1 个空洞（最容易错复刻点）

stage0 lower 在 `stmt()` 入口发一条 `%m = call.rt pa_rc_mark()`，语句内没有堆临时值时
该指令在出口被 `erase_mark` 删除——但 **vreg 编号已经被消耗**，于是每条语句在 IR 里留下
**1 个空洞**；同理 `while`/`for` 另有 1 个 `loop_mark` 空洞，模块/函数入口有 1 个 `fn_mark` 空洞：

```
__pa_main: %0=fn_mark,  %1..%4=__name__/__file__ 初始化, %5=def 语句 mark, %6=func.addr ...
用户函数:  %0=fn_mark,  %1=第 1 条语句 mark, 函数体可见 vreg 从 %2 起
```

`selfhost/asm.py` 的槽分配把「死 vreg」统一塞进末尾哨兵槽（`n_vreg_slots` +1），
所以空洞数目直接影响帧布局——**vreg 编号必须逐位相同，asm 才可能逐字节相同**。

### 3.3 局部槽号顺序 = `std::unordered_map` 迭代顺序

typecheck 的 `Scope::vars` 是 `std::unordered_map<std::string, Symbol>`；lower 按它的迭代顺序
给「非形参局部名」分配槽号（形参先按位置占 s0..）。本文件在 pa 里复刻了：

1. `std::hash<std::string>` = libstdc++ `_Hash_bytes`（murmur64A，seed `0xc70f6907`，按 UTF-8 字节）；
2. `_Prime_rehash_policy` 的桶增长（首插→13，14→29，30→59，60→127……）；
3. libstdc++ `_Hashtable` 的**单条前向链表 + 桶指向前驱**迭代语义（新桶首插到链表头，
   旧桶内插到桶首前驱之后，rehash 按旧迭代顺序重插）。

验证方式：C++ 小程序打印同一批名字的 `unordered_map` 迭代顺序，与 pa 的 `um_order` 逐组比对
（含 13/14/30 元素跨 rehash 的用例）。这是本轮最隐蔽的契约：直接按「声明顺序」编号会在
`expr_if`/`locals_arith`/`spill_locals`/`while_*` 等用例上错 2~9 个槽号。

### 3.4 `__pa_main` 固定序列

```
%0 = fn_mark 空洞（随后删）
%1 = const.str #0; _ = pa_rc_inc(%1); %2 = load.global __name__; store.global __name__, %1; _ = pa_rc_dec(%2)
%3 = const.str #1; ...（__file__ 同形）
每条顶层语句：语句 mark 空洞 + 语句本体
每个 def 语句：func.addr f<i> → pa_rc_inc → load.global g<fn> → store.global → pa_rc_dec
   （func.addr 的行号 = 函数体最后一条语句行，stage0 的 cur_line_ 是全局游标，编译完函数体后未复位）
模块尾：const.int 0（返回值）→ pa_vt_shutdown → 每个堆全局 load.global + pa_rc_dec
        → pa_gc_shutdown → pa_rc_shutdown → return
```

注意 `release_globals` 只释放 heap 类型（`func(...)`/`str`）全局；int 全局不产生 RC 指令。

### 3.5 语句 / 表达式

* `AnnAssign`/`Assign`：先求值再 store（局部 `store.slot`，全局 `store.global`）；纯声明 `x: int` 无 IR；
* `if`：块创建顺序 `if.end` →（每分支）`if.then`、`if.next`/`if.else`，branch 后才 switch；
* `while`：块顺序 `while.cond/body/end/[else]`，先 `jump cond`，cond 处**重设 cur_line=while 行**；
* `for range`：`start=const.int 0`/求值 → stop 求值 → `ctr=new_temp_slot(int)` → `store.slot ctr, start`
  → 4~5 块 → body 首 `load ctr` + 赋给循环变量，incr 块 `load ctr; const.int 1; bin.add; store ctr; jump cond`；
* `print(int)`：`pa_print_lock` → `first=new_temp_slot(int)` → `store.slot first, 1` → 每个实参一组
  `print.sep`/`print.item` 块（先 branch 再 sep，item 里求值 + `pa_print_i64` + `first=0`）→
  `pa_print_end` → `pa_print_unlock` → `const.none`；
* `and`/`or`：`and.end` 块先建，结果落 borrow 槽（int/bool 只一个槽），`and.rhs`/`and.next` 按需；
* `return`：`return %v`（无返回注解时 `return none`）；`call.direct`：先 `load.global` 取被调函数值（死 vreg），
  再按实参顺序求值，最后 `%d = call.direct f<i>(...)`（对应 stage0 `opt/devirt.cpp` 在 -O0 也生效的直调改写）；
* 行号：`cur_line_` 是全局游标——`stmt()` 设为语句行，`expr()` 入口会设为表达式行；IF 的后续分支
  （elif）不复位，所以**elif 条件行 = 上一分支体最后一行**（stage0 自身行为，见 §6）。

## 4. 实现（`selfhost/lower.py`，1670 行 pa）

| 段 | 内容 |
|---|---|
| `u_hash`/`u_mul64`/`u_lshr`/`u_utf8`/`u_pow2_mod`/`u_mod` | libstdc++ `std::hash<std::string>`（64 位无符号语义，pa int 是 i64：桶下标按补码无符号取模） |
| `UMap` | 复刻 `unordered_map` 的迭代顺序（单链表 + 桶前驱 + prime rehash） |
| `IrMod`/`IrFn`/`BBlk`/`Rec` | IR 文本内存模型（vreg/槽/块/行号/类型注解） |
| `fn_def`/`fn_emit`/`e_*` | 指令发射原语（`%d = ...` / `_ = call.rt ...`、类型/行号注解） |
| `gen_expr` | int 表达式：常量/名字/`+ - *`/一元 `-`/单段比较/`and`/`or`/直接调用/`print(int)`/if 分支条件 |
| `compile_fn` | 形参槽 → `hoist_collect` 局部名 → 类型推断 → `um_order` 槽号 → `fn_mark` → 语句体 |
| `dump_ir` | 与 `src/ir/ir.cpp` `dump_ir` 逐字节同格式（含 ` ; <ty> @<line>` 注解） |

所有不支持的结构在**发射任何 IR 之前**或发射点抛 `ValueError`（→ `pa_compiler` exit 2）：
float/str 值、容器、类、异常、生成器、`// % **`、链式比较、嵌套 def、闭包、默认参数、
`*args/**kwargs`、import、装饰器；`elif` 的行号差异见 §6。

## 5. 实测

### 5.1 canonical 全链（29 个 int 用例）

```bash
bash tools/selfhost_asm_diff.sh /src/luo-proj/pyadamas/build/lead/pyadamas --canonical
# 末行：selfhost lower canonical: pass=29 fail=0 ir_ok=29 runtime_ok=29 runtime_skip=0 total_asm_lines=15970
```

| 用例组 | IR 行数 | asm 行数 | 结果 |
|---|---|---|---|
| c0_empty / c1..c8（9 个 R28 旧例） | 合计 620 | 合计 4174 | IR+asm 逐字节 |
| 20 个 R29 新增例（参数/局部/if/while/for/递归/调用/print/全局/10 局部溢出） | 合计 1731 | 合计 11796 | IR+asm 逐字节 |

默认 ir 模式（R29 契约）保持原样：`selfhost asm diff: pass=29 fail=0 ... total_asm_lines=15970`。

### 5.2 为什么默认仍是 native

canonical 的 asm 与 stage0 `asm -O0` 逐字节相同 ⇒ 它必须与 pyadamas runtime 一起链接（`build` 做这件事），
而 R29 `tools/selfhost_e2e.sh` 与 README §1 的手跑流程是 `cc -O0 out.s -o bin`（native 后端自包含、走 libc）。
把默认切成 canonical 会让 e2e 的 `cc` 链接失败（未定义 `pa_*`，实测 rec_fact/rec_fib/control_if 等）。
因此 canonical 是**显式选择**；e2e 默认路径与 R29 完全相同（15/15、耗时同量级）。

### 5.3 反向证据（e2e 用例在 canonical 下）

15 个 e2e 用例中 10 个超出 lower 子集（`//` ×2、`%` ×1、`+=` ×6、`not` ×1、str print ×1），
4 个 IR+asm 逐字节（func_basic/rec_fact/rec_fib/rec_mutual），1 个（control_if）仅 elif 条件行号差 1 行
（语义/asm 除去调试表之外相同，见 §6）。这符合「e2e 是更宽子集、canonical 是逐字节子集」的分工。

## 6. 边界 / 未验证 / 风险

1. **elif 分支行号**：stage0 `lower_if` 后续分支不复位 `cur_line_`，但 stage0 的 AST 表达式节点带
   自己的行号（`expr()` 入口会更新 `cur_line_ = e.line`）；pa 侧 R28 parser 只给**语句**记录行号，
   表达式节点 `line=0`，于是 elif 条件在 IR 里会落后一行。asm 只在 `.loc`/调试表上不同，语义不受影响；
   任何逐字节 harness 都会报出来（不会静默错值）。修它需要给 pa parser 的表达式节点补行号（跨文件改动，
   本轮未做）。同理**跨行表达式**的行号也只近似。
2. **非 ASCII 源路径**：IR 头 `string #1` 的 pub 是码点数、内容按 UTF-8 落盘，本轮实现正确；
   但 `selfhost/asm.py` 的 `str_hash` 按「每个码点低字节」算，非 ASCII 路径下 .s 的字符串 hash 会漂
   （R29 已存在的限制，不是本轮引入）。仓库内绝对路径全 ASCII。
3. **canonical 不能直接 `cc` 链接**（缺 runtime）：见 §5.2；`as --64` 校验已覆盖语法/重定位。
4. **子集窄**：只覆盖 int/bool 标量（+ 顶层 int 全局、直接调用、print(int)、if/while/for-range）。
   str/容器/类/异常/浮点/生成器/`// % **`/链式比较/闭包/嵌套 def/默认参数/导入全部 exit 2。
5. **契约绑定 stage0 版本**：IR 文本是 stage0 调试 dump，vreg 编号/空洞/槽序/devirt 行为都依赖当前
   stage0（子集开关固定为 `PYADAMAS_NO_RA=1` 等 10 个）。stage0 codegen 或 lower 改动会破坏逐字节
   对拍——这是自举的固有契约，harness 应进 CI 闸门。
6. 未改 C++/runtime/opt（纯 pa + shell + 文档），因此未跑 ASan/difftest（按 AGENTS.md §3/§4 无需）。

## 7. 复现

```bash
STAGE0=/src/luo-proj/pyadamas/build/lead/pyadamas
# canonical 全链（29 用例：IR 逐字节 + asm 逐字节 + as + 确定性 + 运行等价）
bash tools/selfhost_asm_diff.sh "$STAGE0" --canonical
# R29 的 IR->asm 模式（保持不变）
bash tools/selfhost_asm_diff.sh "$STAGE0"
# e2e（默认 native 后端）
bash tools/selfhost_e2e.sh "$STAGE0"
```

## 8. TODO（下一轮入口）

1. 给 pa parser 的表达式节点补行号（修 elif/跨行表达式行号），把 e2e 的 control_if 也做到 IR 逐字节；
2. ~~`lower.py` 扩 `+=`/`not`/`// %`~~ —— **R31 已完成**（详见 [75-r31-asm3.md](75-r31-asm3.md)：
   `// %` 的 idivq/常数除数强度削减序列、位运算、`**`、`not`/`~`、AugAssign、bool 返回；
   canonical asm 用例 29→50 全逐字节）；
3. str/容器/类的 IR 形态（同时需要 asm.py 支持 `call.rt` 更多族与堆槽 RC 序列）；
4. 默认环境（不 pin 10 个开关）的 asm 逐字节（R29 §8.5 的 asm3 工作项）；
5. canonical 的 .s 与 runtime 目标文件链接 → 完整自举闭环（fixpoint：pa_compiler 编译自身）。

