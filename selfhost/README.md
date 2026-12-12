# selfhost/ —— pa 自举编译器（R32：canonical 全链 73/73 逐字节；帧记录 + str/list/print + 容器循环进子集）

R30 在 R29（`parser.py` + `desugar.py` + `typecheck.py` + `asm.py` + `pa_compiler.py` 端到端 15/15）
之上补上最后一块：**`selfhost/lower.py`**（pa 写的 AST → stage0 `-O0` IR 文本生成器），
并把 `pa_compiler.py` 接通 **canonical 全链**：

```
src.py ──parser.py(AST)──> lower.py(忠实 IR 文本) ──> asm.py(IR -> x86-64) ──> out.s
stage0 `ir -O0`  ───────────────(逐字节 diff)──────────────┘
stage0 `asm -O0` ─────────────────────────────────────(逐字节 diff)──> ref.s
```

**结果**：canonical 全链在 `tests/selfhost/asm_cases/` 的 **73/73** 个用例上，
中间 IR 与 stage0 `ir -O0` **和**最终 asm 与 stage0 `asm -O0` 都**逐字节一致**
（合计 53800 行 asm，0 diff）；R29 的 IR→asm 模式同样 73/73，e2e（默认 native）36/36 零回归。
R32 把子集扩到**帧记录**（堆槽 owned/scan_mask、尾声弹记录）与 **str/list 运行时调用**
（print(str)/str 拼接/列表字面量/下标读改写/append/len/RC 内联序列）、顶层堆全局的
引用计数口径；细节见 `docs/arch/77-r32-asm4.md`（R31 见 `75-r31-asm3.md`）。
R31 把子集扩到 `// %`（含常数除数魔数强度削减）、`& | ^ << >>`、`**`、`not`/`~`、
AugAssign、bool 返回、顶层 for；细节见 `docs/arch/75-r31-asm3.md`，R30 契约反推见
`docs/arch/73-r30-lower.md`。
R33 给 **native 后端**补运行期 I/O 与 str 数据面：`sys.argv`（list[str]）、`import sys`、
`sys.exit/sys.stdout/sys.stderr`、`open`（文本 r/w/a + encoding/newline/errors）与
`read/readline/write/close/flush`、`ord/chr`、str 下标/切片/比较/20 个 str 方法、`list[str]`、
`bool` 注解与 bool 上下文 `and/or`；e2e 在 `tests/selfhost/io_cases/` + `tools/selfhost_io_e2e.sh`
（**10/10** 与 CPython 逐字节；auto 回退 10/10、canonical fail-closed 10/10、负例 3/3）。既有 36/36 +
25/25 与 canonical 73/73 逐字节无回归；`lexer.py` 首 blocker 前进到 `ClassDef(Lexer)`。
细节与缺口量化见 `docs/arch/79-r33-ioglue.md`，静态普查 `tools/selfhost_gap_census.py`。

R38 把 **canonical 文件 I/O（G8）与 sys 剩余**补齐：`open`（位置/关键字实参，mode/buffering/
closefd/encoding/errors/newline，含 `pa_file_config`）、`read/readline`（含 size）、`write/flush/
`close`、file 槽的 owned/借用口径，以及 `sys.stdin`、`sys.exit(str)`；另修 **堆形参重绑定**
（`s = s[0:n]`：入口 retain + 出口 release，并修掉 str 形参 `+=` 的漏 retain 静默错值）与
**list 切片**（`pa_list_slice`，R38 附带把 L0 首墙再推过两格）。canonical **235/235**（211 旧 +
24 新）IR+asm 逐字节、runtime 等价；io e2e 10/10 且 **10/10 canonical 接受**（R37 是 1 接受）。
`stage1-frontend` 的 L0 首错从 `call to unknown function open`（G8）前进到 `statement Raise`
（G15）。细节见 `docs/arch/89-r38-g8file.md`（含 `with open` 的负结论：需要 EH 脚手架，L0 不用）。

## 0. R43 文件拆分（当前结构，2026-12-11）

R43 把 `selfhost/` 全部 `.py` 纳入与 `src/` 相同的**单文件 <=1200 行硬限**
（`tests/check_size.sh` 现在同时扫描 `selfhost/*.py`）：按**原行序纯文本切片** + 每段文件头
5 行 `R43-SPLIT-HEADER` 顺序契约注释，**零逻辑改动**。拼接顺序是硬契约：所有 harness 通过
`tools/selfhost_manifest.py` 取显式文件列表（禁止 glob 排序）；等价性由
`python3 tools/selfhost_split_check.py` 校验（剥离段头后拼回 == 基线原文件**逐字节**、
顶层名字序列一致、每段 <=1200 行）。

| 组 | 顺序 | 文件（行数） |
|---|---|---|
| 词法 | 1 | `lexer.py` 1001 |
| 语法 | 1-3 | `parser.py` 1143 -> `parser_parse.py` 1174 -> `parser_atom.py` 667 |
| 脱糖 | 1-2 | `desugar.py` 670 -> `desugar_class.py` 1133 |
| 类型检查 | 1-5 | `typecheck.py` 1075 -> `tc_decl.py` 1176 -> `tc_stmt.py` 1173 -> `tc_expr.py` 975 -> `tc_main.py` 812 |
| asm（IR->asm） | 1-8 | `asm_parse_meta.py` 817 -> `asm_parse.py` 833 -> `asm_sort.py` 349 -> `asm_analysis.py` 1165 -> `asm_emit_alu.py` 1160 -> `asm_emit.py` 1106 -> `asm_func.py` 817 -> `asm.py` 793 |
| lower（AST->IR） | 1-19 | `lower_base.py` -> `lower_ir.py` -> `lower_decl.py`（R50 setjmp1：lower_ir 尾段）-> `lower_import.py` -> `lower_native.py`（R45 网关：native 模块成员表）-> `lower_pymod.py`（R46：纯 Python stdlib 模块管线）-> `lower_pymodcls.py`（R48：模块类）-> `lower_natcls.py`（R57 T-COV covmisc1：原生模块类 datetime/pathlib/re/deque 的构造/方法/属性/模块函数 rt 直调表）-> `lower_expr.py` -> `lower_op.py` -> `lower_print.py` / `lower_op_method.py`（R49 拆分）-> `lower_call.py` -> `lower_fill.py`（while append 填充惯用法）-> `lower_stmt.py` -> `lower_raise.py` / `lower_stmt2.py`（R50 拆分）-> `lower_with.py`（R50：With 语句降级）-> `lower_mod.py` -> `lower_mod2.py` |
| 结构化 IR 框架（R45） | 1 | `ir_model.py` 1115（IR 文本 <-> Module/Func/Block/Inst 对象模型 + pass 注册/遍历/CFG/use-def/字符串池） |
| 优化 pass（R44/R45/R46/R47，opt-in） | 1-3 | `opt_fold.py` 262（fold+DCE，已迁移到 irframe 的 IRInst 级）+ `opt_licm.py` 736（R46 tier C：循环不变量外提，C++ `licm_function` 移植）+ `opt_bce.py` 812（R47 tier C：while-BCE，C++ `loop_bound_bce_function` 移植）；`pa_compiler --opt=fold|licm|bce|all`，默认关 |
| 驱动 | 1-3 | `pc_base.py` 377 -> `pc_native.py` 1077 -> `pa_compiler.py` 1153 |

顺序契约（canonical 全链；`tools/selfhost_manifest.py` 是唯一事实来源）：

```
parser 3 段（裁尾 main）
-> asm 8 段（asm.py 裁尾 main） -> lower 11 段（含 lower_native/lower_pymod/lower_pymodcls） -> ir 1 段 -> opt 2 段（opt_fold -> opt_licm） -> pc 3 段（pa_compiler.py 含 main）
-> asm 8 段（asm.py 裁尾 main） -> lower 11 段（含 lower_native/lower_pymod/lower_pymodcls） -> ir 1 段 -> opt 3 段（opt_fold -> opt_licm -> opt_bce） -> pc 3 段（pa_compiler.py 含 main）
```

- **L4 / L5 前端层**：`lexer.py` -> parser 3 段 -> `typecheck` 5 段（另有 `desugar` 2 段进 L2/L3/L5）。
- **IR 模式**（不动 lower/parser）：asm 8 段（含 `asm.py` 的 `main`）。
- 入口尾裁剪只发生在 `parser_atom.py` / `asm.py` / `pa_compiler.py` 的 `def main() -> int:`；
  `typecheck` 5 段在 splice 层按模块裁剪。
- 拆分段不是独立编译单元；module-build（`from parser import`）由 `--emit-modules` 生成
  整模块文件（`selfhost_check_diff.sh` / `selfhost_ast_diff.sh` / bootstrap 逐模块探针都走它）。
 - R44 另加 `opt` 组（`opt_fold.py`：fold+DCE pass，`--opt=fold` 默认关，产物零回归）。
 - R45 在 `lower` 与 `opt` 之间加 `ir` 组（`ir_model.py`：canonical IR 文本的结构化对象模型 +
   pass 框架；opt_fold 已迁移到它上面，默认路径零调用）。字节保真一键验证：
    `python3 tools/selfhost_irframe_check.py --opt-ab`；细节见
    [`docs/arch/98-r45-irframe.md`](../docs/arch/98-r45-irframe.md)。
 - R46 在 `opt` 组追加 `opt_licm.py`（LICM，`--opt=licm|all`；fold -> licm 与 C++ 固定 pass 顺序
   一致）：支配集/自然循环/preheader 插入 + 安全判据逐条对应 C++ `src/opt/loop.cpp`；
   与 C++ LICM 单 pass 差分 oracle **363/363 逐字节**、默认路径零回归 363/363。一键验证：
   `python3 tools/selfhost_licm_check.py --build-oracle`；细节见
   [`docs/arch/99-r46-licm.md`](../docs/arch/99-r46-licm.md)。
 - R46 在 `lower` 组加 `lower_pymod.py`：**纯 Python stdlib 源模块编译管线**（stage0
   `ModuleKind::Python` 口径）。`import <mod>` 发 `import.module`（每模块一次）；
   `<mod>.<常量>` 是 extern 全局 `load.global`（符号 `pyadamas$<mod>$v$0$g$<member>`）；
   `<mod>.<fn>(...)` 是 load.global 函数值 + 间接 `call`（实参序 = stage0 bind_args）；
   模块接口由**模块源码 AST 机械提取**（不逐模块特判）。canonical 契约新增简化开关
  `PYADAMAS_TYPE_TAGS=0`（P2 tag ABI 未建模），已同步到 `selfhost_asm_diff.sh` /
  `selfhost_corpus_gaps.py` / `selfhost_splice.py` 的 `STAGE0_CONTRACT_ENV`。
 - R48 在 `lower` 组追加 `lower_pymodcls.py`：**纯 Python stdlib 模块类**（B04 剩余大头）。
  stage0 口径（src/ir/module_symbols.cpp + src/lower/module/import.cpp）：模块类构造 =
  符号 `pyadamas$<mod>$v$0$n$<Cls>` 的 extern 全局（类型 = __init__ 调用签名 `func(...) -> None`）
  + 间接 call + def_heap；方法调用 = `vcall recv[slot]`（slot 按方法名在模块内首现序，
  property 用 @get:/@set:/@del: 键）；属性 = 注解字段 field.get/set；pass-only 异常类按
  异常名与 `pa_[eh_]raise` / `pa_exc_matches` 走扁平异常。类型/默认值由模块源码 AST
  机械提取（未注解返回类型不猜：调用即 fail-closed）。
- R57 T-COV covmisc1 在 `lower` 组追加 `lower_natcls.py`：**原生模块类**（datetime/date/
  timedelta、pathlib.Path、re.Pattern/re.Match、collections.deque）的构造/方法/属性/模块函数
  降级。stage0 口径（src/lower/module/import*.cpp + src/lower/method/method_native.cpp +
  method_misc.cpp 的 lower_method_regex/lower_method_match）：构造与方法都是**直调 rt 符号**
  （`pa_date_new`/`pa_datetime_field`/`pa_path_*`/`pa_re_*`），静态类型文本 = stage0 type_name
  （`datetime`/`timedelta`/`pathlib.Path`/`re.Pattern`/`re.Match`/`collections.deque`）。
  覆盖：构造（timedelta 单位归一化、datetime 6 参 const 缺省死指令、Path `/` 运算符）、
  方法/属性（堆返回 push_temp 非 fresh）、模块级 re 函数与 datetime.now/today、from-import
  原生类绑定（全局类型文本 = ctor 签名）。段序 = lower_pymodcls.py 之后、lower_expr.py 之前
  （依赖 lower_native 的 mod_* 表与 lower_ir/lower_base 发射原语，被 lower_expr/lower_call/
  lower_op/lower_print 调用）。
- R47 在 `opt` 组追加 `opt_bce.py`（**BCE 边界检查消除**，`--opt=bce|all`；`all` =
   fold -> licm -> bce，与 C++ 固定 pass 相对顺序一致）：C++ `src/opt/intloop_bce.cpp`
   的 R22 while-BCE（`loop_bound_bce_function`）逐判据移植 —— while 头块 `iv < bound`
   且 bound 可追溯到 `len(base)` 时，体入口块的检查型下标改 unchecked；配套移植
   `il_loop_op_safe`（循环体形状不变白名单）与 `shape_inert_functions`（opt/shape_inert.cpp）。
   与 C++ R22 单 pass 差分 oracle **368/368 逐字节**（临时 worktree env 门控，自动构建/
   清理、不提交 C++）、默认路径零回归 368/368。一键验证：
   `python3 tools/selfhost_bce_check.py --build-oracle`；细节见
   [`docs/arch/101-r47-bce.md`](../docs/arch/101-r47-bce.md)。
 - R47 同时补了 IR 框架对 R46 pymod 两种 canonical op（`import.module`、函数值间接
   `call`）的识别：此前 `--opt=*` 在 5 个 `stdlib_pymod_*` canonical 用例上 fail-closed。
- 细节、同步入口清单与验收见 [`docs/arch/97-r43-splitall.md`](../docs/arch/97-r43-splitall.md)；
  R39 的历史拆分说明见 [`docs/arch/91-r39-split.md`](../docs/arch/91-r39-split.md)。

## 1. 构建方式（源码拼接 / amalgamation）

`pa_compiler.py` 不是独立编译单元（pa 无 include、各模块尾部都有 `sys.exit(main())`，无法 import）。
构建脚本按固定顺序拼接成一个源文件，再由 stage0 编译成**单二进制**：

```
# 拼接顺序的唯一来源（显式文件列表，禁止 glob）；--emit compiler 已裁好 parser/asm 的入口尾。
python3 tools/selfhost_manifest.py --emit compiler > /tmp/pa_compiler_src.py
 #   parser 3 段 -> asm 8 段 -> lower 8 段 -> ir 1 段 -> opt 1 段 -> pc 3 段
# 其它入口：--emit asm_ir（IR 模式，asm 8 段含 main）、--group NAME（打印显式文件列表）、
#           --emit-modules DIR（module-build 用的 lexer/parser/desugar/typecheck/frontend 整模块）
build/lead/pyadamas build -O1 -o /tmp/pa_compiler /tmp/pa_compiler_src.py
```

`pa_compiler.py` 不是独立编译单元（pa 无 include、各模块尾部都有 `sys.exit(main())`，
无法 import）：构建脚本按固定顺序拼接成一个源文件，再由 stage0 编译成**单二进制**。


- 一键：`bash tools/selfhost_e2e.sh`（拼接 + stage0 构建 + e2e 对拍）、
  `bash tools/selfhost_asm_diff.sh <stage0> --canonical`（canonical 全链逐字节对拍）。
- 手工构建：`python3 tools/selfhost_manifest.py --emit compiler > /tmp/pa_compiler_src.py`（见上）。

---

> **以下为 R30/R29 原文存档（历史，数字与文件名已过时；当前结构/构建方式以上文 §0/§1 为准）。**

# selfhost/ —— pa 自举编译器（R30：for/list/float/str native 后端 + 端到端 36/36）

R30 在 R29 的统一入口（`parser.py` + `asm.py` + `pa_compiler.py` 源码拼接后由 stage0
编译成单二进制）上扩展 **native 后端子集**：新支持 `for range(...)`、`for x in list[int]`、
`list[int]` 字面量/append/len/下标读写/`+=`、float 基本算术/比较/函数参数与返回、str
字面量/`+`/`+=`/`len`/`str(int)`，以及多参数 `print` 与 bool 打印。字符串/列表/浮点
的**数据布局与打印**直接复用 stage0 runtime（`rt.o`）导出符号，不在自举后端里复刻
容器/浮点 repr。

## 附录 A. R30 构建方式（历史；当前见 §1）

`pa_compiler.py` 不是独立可编译单元（pa 无 include、且 R28 模块尾部都有 `sys.exit(main())`，
无法 import）。构建脚本按固定顺序拼接成一个源文件，再由 stage0 编译成**单二进制**：

```
# R43 起统一走 manifest（历史文件列表已失效）
python3 tools/selfhost_manifest.py --emit compiler > /tmp/pa_compiler_src.py
```

- 构建：`bash tools/selfhost_e2e.sh`（脚本内部完成拼接 + stage0 `build -O2`，然后跑用例）。
- 链接：native 后端调用 stage0 runtime 的导出符号，所以 e2e 链接命令是
  `cc -O0 -o case.bin case.s <stage0_dir>/rt.o -lm -lpthread -ldl`；脚本默认从
  stage0 编译器同目录取 `rt.o`，可用 `SELFHOST_E2E_RT_O=...` 覆盖。
- 手工构建/运行：

```bash
# R43 起统一走 manifest（历史文件列表已失效）
python3 tools/selfhost_manifest.py --emit compiler > /tmp/pa_compiler_src.py
build/lead/pyadamas build -O1 -o /tmp/pa_compiler /tmp/pa_compiler_src.py

# canonical：AST -> IR -> asm（IR 同时写 /tmp/x.s.ir，便于 diff）
/tmp/pa_compiler tests/selfhost/asm_cases/params_add.py /tmp/x.s --mode=canonical --stats

# native（默认，R29 行为）：自包含 .s，可直接 cc 链接
/tmp/pa_compiler tests/selfhost/e2e_cases/rec_fact.py /tmp/y.s
cc -O0 -o /tmp/y /tmp/y.s && /tmp/y
```

- 规模：拼接后 **7177 行**（parser 2897 + asm 1838 + lower 1670 + pa_compiler 806，去尾部 main 后）；
  stage0 `build -O1` 一次通过。

## 2. 模式 / 子集与正确性策略

```
pa_compiler <src.py> <out.s> [--stats] [--mode=native|canonical|auto]
```

| 模式 | 行为 | 默认 |
|---|---|---|
| `native` | R29 自带后端（`%rax`/`%rbp` 槽位），自包含 .s 可直接 `cc`；支持 `// %`、str print | **是** |
| `canonical` | AST → `lower.py` → 忠实 stage0 IR → `asm.py`；与 stage0 `asm -O0` **逐字节**（int 子集） | 否 |
| `auto` | 先 canonical，lower 不支持时回退 native | 否 |

canonical 的 .s 面向 **pyadamas runtime**（`build` 内部链接），不能直接 `cc`（缺 `pa_*` 符号）；
默认保持 `native` 以不破坏 R29 文档里的 `cc` 手跑流程。

canonical 子集（不支持的一律 exit 2，绝不静默错值）：int/bool 标量（形参/局部/返回值）、
顶层 int 全局、`+ - *`、一元 `-`、单段比较、`and`/`or`、`if/elif/else`（elif 行号见 §4）、
`while` + break/continue、`for range(1~2 参)`、顶层函数直接调用/递归/互递归、`print(int)`。
拒绝：float/str 值、容器、类、异常、生成器、`// % **`、链式比较、嵌套 def、闭包、默认参数、
`*args/**kwargs`、import、装饰器、`print(bool/str)`。

native 子集与 R29 相同（更宽）：见下方 R29 原文 §2（本文件保留历史）。

## 3. 实测（2026-12-11，R30 分支 `p38-lower3`；stage0 = 主仓库 `build/lead/pyadamas`，同机）

复现：`bash tools/selfhost_asm_diff.sh "$STAGE0" --canonical`。

| 口径 | 结果 |
|---|---|
| **中间 IR 逐字节**（lower vs stage0 `ir -O0`） | **29/29**（合计 2351 行 IR） |
| **asm 逐字节**（canonical 全链 vs stage0 `asm -O0`） | **29/29**（合计 15970 行 asm，0 diff） |
| GNU `as --64` 语法校验 / 确定性 / 运行等价 | 29/29 / 29/29 / 29/29 |
| R29 IR→asm 模式（默认 `--ir`） | 29/29，`total_asm_lines=15970`（与 R29 相同） |
| e2e（`tools/selfhost_e2e.sh`，默认 native） | **15/15**（与 R29 相同） |
| canonical 单例编译（parse+lower+IR 落盘+发射，含进程启动） | 平均 **3998us/例** |
| e2e 用例在 canonical 下 | 5/15 可 lower：4 个 IR+asm 逐字节，1 个仅 elif 行号差（见 §4） |

## 4. canonical 实现要点（契约反推，全文见 `docs/arch/73-r30-lower.md`）

1. **vreg 空洞**：stage0 每条语句入口发 `%m = call.rt pa_rc_mark()`，int 代码里随后 `erase_mark` 删除，
   但 vreg 编号已消耗 → 每语句 1 个空洞；while/for 另有 loop_mark 空洞，模块/函数入口 fn_mark 空洞（%0）。
   `asm.py` 把死 vreg 收进末尾哨兵槽，空洞数直接改帧布局 → 编号必须逐位复刻。
2. **局部槽号顺序 = `std::unordered_map` 迭代顺序**：`typecheck Scope::vars` 是 libstdc++ unordered_map，
   lower 按它给非形参局部编号。`lower.py` 复刻了 `_Hash_bytes`（murmur64A）、prime 桶增长与
   「单链表 + 桶前驱」迭代语义（含 rehash）；按声明顺序编号会在 expr_if/locals_arith/spill_locals/while_* 错号。
3. **`__pa_main` 固定序列**：`__name__`/`__file__` 初始化（const.str + rc_inc + load.global + store + rc_dec）→
   每条顶层语句 → 每个 def 的 `func.addr`+store.global 绑定（行号 = 函数体最后一行）→ `const.int 0` →
   `pa_vt_shutdown` → 每个堆全局 rc_dec → `pa_gc_shutdown` → `pa_rc_shutdown` → `return`。
4. **语句/表达式形态**：if 块序、while 块序与 cond 行号复位、for-range 的 ctr 临时槽/incr 块、
   print(int) 的 lock/first 槽/sep-item 块序列、and/or 的 borrow 槽与 `and.end`/`and.rhs` 块序、
   直接调用先 `load.global` 取被调值（死 vreg）再 `call.direct`（对应 stage0 -O0 也生效的 devirt）。
5. **已知边界**：elif 条件行号（pa parser 只记语句行，表达式节点 line=0；stage0 靠表达式行号复位），
   跨行表达式行号同理只近似 → 逐字节 harness 会报 IR diff，不会静默；非 ASCII 源路径在 asm.py 的
   `str_hash` 上有 R29 已存在的限制。

build/lead/pyadamas build -O2 -o /tmp/pa_compiler /tmp/pa_compiler_src.py
/tmp/pa_compiler tests/selfhost/e2e_cases/list_func.py /tmp/x.s --stats
cc -O0 -o /tmp/x /tmp/x.s build/lead/rt.o -lm -lpthread -ldl && /tmp/x
```

- 规模：`pa_compiler.py` **1882 行**（R29 745 行），拼接后 **6583 行**；stage0 `-O2`
  构建热缓存 **39ms**（首次 ~0.8s）。

## 2. 子集与正确性策略（R30）

不支持的一律 `raise ValueError` → exit 2（**fail-closed，绝不静默产出错值**）。

| 类别 | 支持 | 备注 |
|---|---|---|
| int | 局部/参数/返回、`+ - * // %`、一元 `- not`、比较、`and/or/not` 短路、`if/elif/else`、`while`、`break/continue`、函数/递归/互递归 | floor 整除/取模保持 Python 负数语义；`// %` 除零与 `INT_MIN // -1` 接 runtime panic（退出码与 stage0 一致） |
| float | 字面量、`+ - * /`、一元 `-`、比较（含 NaN 语义）、while/if 条件、函数参数/返回、`int(f)`/`float(i)`/`str(f)`、`print(f)` | `/` 含 int/int → float；float `// %` 不支持（exit 2）；`int(f)` 越界/NaN 接 runtime 域检查 |
| str | 字面量（含转义、UTF-8）、`print(s)`、`+`、`+=`、`len(s)`、`str(int)`、函数参数/返回 | 字面量 dump 文本解码回原值；控制字符（除 `\t`/`\n`）拒绝 |
| list[int] | 字面量、append、len、下标读（含负下标）、下标写、`+=`（字面量/列表变量/自拼接）、函数参数/返回 | 容器用 runtime `pa_list_*`；下标越界由 runtime raise（退出码 1） |
| for | `for i in range(...)`（1~3 参数、正/负步长）、`for x in list[int]`（变量/字面量） | 循环变量与迭代计数解耦（循环体改 target 不影响迭代次数，同 CPython）；正常耗尽后保留最后一次赋值；`for-else`/`async for` 拒绝 |
| print | `print()`、多参数（空格分隔）、int/float/str、bool 表达式打 `True/False` | 输出与 CPython 逐字节一致 |

类型规则（最小但足够发射正确指令）：变量首次出现必须能确定类型（注解 `int/float/str/None/list[int]`
或首次赋值推断）；参数/返回必须标注；窄化 int→float 自动 `cvtsi2sd`（与 pa 一致），
float→int 必须显式 `int()`；内置转换只认 `len/str/int/float/print/range`。

**float 字面量对齐（R30 的关键坑）**：R28 parser 的 dump 形状里 float 常量只保留
`format(fval,'.6g')` —— 整数值 float 会退化成 int 文本（`2.0` → `Constant(2)`），
>6 位有效数字会丢精度。`pa_compiler` 在 parse 后做一次「**源码 token 顺序 == AST 常量
先序**」的对齐：逐 token 计算 dump 期望文本比对，成功后把 float 常量节点 head 改写成
**源码原文**（交给 GNU as 的 `.double` 做正确舍入）。对不齐（文件含子集外结构导致常量
被丢弃/重排）一律 exit 2，不猜。

**runtime ABI**（生成代码直接 call，除 RC 外与 stage0 后端同一套布局）：

```
pa_str_from_cstr / pa_str_concat / pa_str_from_i64 / pa_str_from_f64 / pa_print_str / pa_print_f64
pa_list_new / pa_list_append / pa_list_get / pa_list_set        len = *(int64*)obj（list/str 通用 +0）
pa_panic_div0 / pa_panic_overflow / pa_int_from_f64_check       错误语义与 stage0 对齐
```

**RC 边界**：本后端不生成 inc/dec（对象只分配不释放）；e2e 用例是进程级短命程序，
语义/输出不受影响，但**不适合长跑或大分配**（内存持续增长）。后续接入 RC 需要先建模
栈槽所有权（见 §6）。

## 3. 负例清单（`tests/selfhost/e2e_neg_cases/`，25 个，harness 逐例校验 exit 2 + 无 .s 产出）

| 负例 | 拒绝点 |
|---|---|
| dict_literal / tuple_literal / list_float / list_str | 容器类型注解只支持 `list[int]` |
| class_definition / import_math / dict_method | 类 / import / 子集外方法 |
| lambda_value / fstring | lambda / f-string |
| try_except / while_else / async_def | try / while-else / async def |
| decorator / default_param / missing_return / none_return | 装饰器 / 默认参数 / 保守缺 return / `return None` 到 int |
| chained_compare / boolop_value | 链式比较 / `1 and 2` 值语义未建模 |
| str_index / str_compare / print_list / print_none | str 下标与比较 / print(list) / print(None) |
| float_floordiv | float `//` `%` |
| range_step_zero | 常量步长 0 |
| list_add | list + list（非原地） |

## 4. 实测（2026-12-11，R30 分支；stage0 = 主仓库 `build/lead/pyadamas`，同机）

复现：`bash tools/selfhost_e2e.sh`（默认 stage0=`build/lead/pyadamas`，rt.o 同目录）；
整套 harness（拼接+构建+36 正例+25 负例）**墙钟 ~11.7s**。

| 口径 | 结果 |
|---|---|
| 端到端（编译→cc 链接→运行） | **36/36 通过**：stdout 与 CPython 3 逐字节相同、退出码相同 |
| .s 确定性 | 36/36：同一源码发射两次逐字节相同 |
| stage0 交叉校验 | 36/36：同一份 pa 源码经 stage0 `build -O0` 运行，输出同样等于 CPython（证明用例是合法 pa） |
| 负例（fail-closed） | **25/25**：exit 2、stderr 有 `pa_compiler:` 前缀、不产出 .s |
| 编译器各段耗时（36 例平均） | parse **1285us** / lower **353us** / emit **146us** → 全编译 **~1.78ms/例** |
| `cc -O0` 汇编链接（含 rt.o） | **~99ms/例**（整链主要成本在 cc） |
| 运行（编译产物） | **~12.6ms/例**（含进程启动；用例本身毫秒级） |

`tests/selfhost/e2e_cases/` 36 个（R29 的 15 个 + R30 新增 21 个）：

| 用例（新增） | 覆盖点 |
|---|---|
| for_range / for_range_step / list_index_loop | range 1~3 参数、负步长、break/continue、嵌套、循环变量后置值、`range(len(xs))` |
| for_list / list_partition | 遍历 list[int]（变量/字面量）、按条件分组 |
| list_literal / list_append | 字面量、append、len、下标读写、负下标 |
| list_iadd / list_func / list_bubble_sort | `+=`（字面量/变量/自拼接）、list 参数/返回、冒泡排序 |
| float_arith / float_loop / float_func / float_compare / float_conv | float 四则/混合 int/循环/函数/比较/转换 |
| str_basic / str_build / str_function | str 字面量与转义/拼接/`+=`/len/`str(int)`/参数返回 |
| print_multi / bool_print | 多参数 print、bool 表达式 True/False |
| mixed_summary | int list + float 统计 + str 输出混合 |

编译产物仍是 `%rbp` 负偏移槽位模型（局部/参数/临时量；float 槽存 8 字节 double，
经 `movsd` 访问）；`rsp` 恒定 16B 对齐，表达式临时量用预分配槽（不用 push/pop），
递归/嵌套调用安全。函数调用走 System V：整数参数 `%rdi..%r9`、浮点参数 `%xmm0..%xmm7`，
float 返回值在 `%xmm0`。

真语料 fail-closed 扫描（ad-hoc 驱动，`tests/run` 736 个文件逐个 timeout 10s 编译）：
**4 个 accepted**（`455_divconst_pow2` / `514_masked_outer` / `52_range_bounds` /
`contract_typed_ok`，四者 stdout 均与 CPython 逐字节一致）、**732 个 exit 2**、
**0 崩溃 / 0 超时**（不支持的构造全部 fail-closed）。

## 5. 负结论 / 未覆盖（R30）

1. **表达式行号**：给 pa parser 的表达式节点补行号，消掉 elif/跨行表达式的 IR 行号差（e2e control_if 即可逐字节）。
2. **canonical 子集扩展（P1，与 asm3 联动）**：`+=`/`not` 先做（IR 形态简单），`// %` 需要 asm.py 支持除法序列；
   随后 str/容器/类的 IR 形态（需要 asm.py 支持堆槽 RC 序列与更多 `call.rt` 族）。
3. **默认环境逐字节**：去掉 10 个固定开关（`PYADAMAS_NO_RA=1` 等）的依赖，即 R29 §8.5 的 asm3 工作项。
4. **canonical 的 .s 与 runtime 链接**：完整自举闭环（fixpoint：pa_compiler 编译自身）的前置。
5. **desugar/typecheck 自举（P0，另一条线）**：lambda/genexp/for/with/try、dataclass、big-int 字面量改写、
   参数注解校验；目标 ast 对拍 730/730、typecheck 口径继续提升。
6. **native 后端扩展（P2）**：str 值语义 + RC、list/dict/tuple、float、`for`、多参数（>6，栈传参）、闭包、imports。
7. **性能（P3）**：native 0.97ms/例（前端约 2/3）；canonical 4.0ms/例（含 IR 文本落盘）；
   先去每例进程启动开销（批量模式），再对 parse 段做增量/缓存。

1. **canonical 路径（与 stage0 `asm -O0` 逐字节）仍未接通**：同 R29 结论，前置是
   `selfhost/lower.py`（AST→忠实 IR 文本）+ asm2 的多基本块/命名槽/runtime 调用扩展；
   本轮 native 后端继续绕开 IR 直接发射。理由与反推模板见 R29 文档
   `docs/arch/72-r29-selfhost.md` §4。
2. **容器/字符串值域仍窄**：只支持 `list[int]`；`print(list)`、str 下标/切片/比较、
   `list[str]`/`list[float]`、dict/tuple/set、`enumerate/min/max/abs`、异常/try/with、
   lambda/闭包、类/import 全部 exit 2。
3. **RC 不管理**（见 §2 末）：正确性不受影响，长跑/大分配会涨内存。
4. **错误语义只对齐退出码**：越界/除零经 runtime raise（exit 1，stderr 文案非 CPython
   traceback）；e2e 只对拍 stdout+退出码。int(float) 的 NaN/越界已接 runtime 域检查。
5. **float 字面量对齐依赖 dump 先序**：文件混入子集外结构时可能报 alignment 错误
   （仍是 exit 2，fail-closed，只是错误信息不够精确）。
6. **big/u64/complex 字面量**显式拒绝（R28 dump 对 big 有特殊文本，未建模）。

## 6. 路线图 / TODO（按优先级）

1. **值域扩展（P1）**：`print(list)` 的 CPython repr、str 下标/切片/比较、`list[str]`、
   dict/tuple 基础、`enumerate` 等常用内建。
2. **错误语义完整（P1）**：越界/除零/转换错误尽量走 runtime 同款异常路径（当前只有
   退出码对齐）；异常/with 支持。
3. **canonical lower.py（P0，同 R29）**：接通 asm 逐字节路径（依赖 asm2）。
4. **性能（P2）**：现 1.78ms/例，parse 占 72%（1285us/1784us）；目标是批量模式 + parse
   增量/缓存。
5. **自举闭环（P3）**：用 pa_compiler 编译 pa_compiler 自身（fixpoint），前置：imports/包、
   f-string、容器与类、stdlib 子集；构建规模数据见 `docs/arch/69-selfhost-scale.md`。


以下为 R28 `parser.py` 原文档（保留）：

# selfhost/parser.py —— 前端自举第二步：pa 写的解析器

# selfhost/ —— 前端自举：pa 写的词法 / 语法 / 脱糖（+ asm 原型）

基线 `8cdd999d`（R29 轮，分支 `p37-desugar`；R28 起于 `a3d4ea2e`）。目标是用 pyadamas
语言（pa）重写编译器前端：**Python 子集源码 → 词法 → 语法 → 脱糖 → AST dump**，
输出与 stage0（C++，`build/lead/pyadamas ast`）**逐字节一致**。

当前分支 R29 完成「脱糖」这一步：`tools/selfhost_ast_diff.sh` 从 R28 的 92.7%
（677/730）提升到 **99.3%（725/730）**，剩余 5 个全部是 dataclass 展开（typecheck 期
改写）—— 见 §3、§5。

## 1. 结构

| 文件 | 行数 | 作用 |
|---|---|---|
| `parser.py` | 2817 | `Tok`/`Lexer`（缩进敏感词法）+ `Parser`（递归下降/优先级爬升）+ `dump_node`（AST dump）。裸解析并与 stage0 裸解析 100% 对拍（R28）。函数/参数保留 `ArgRec` 结构（posonly/args/vararg/kwonly/kwarg、默认值、注解 AST），供脱糖使用。 |
| `desugar.py` | 1504 | 脱糖遍（R29，`Desugarer`）：与 `src/syntax/desugar*.cpp` 同构的 AST 改写，输入 `Node`/`Group` 通用 AST，原地改写。 |
| `frontend.py` | 26 | 入口：`read_source` → `parse_source` → `desugar.desugar_module` → `emit_module`（`pyadamas build -o ... selfhost/frontend.py`）。 |
| `asm.py` | 1046 | x86-64 asm 发射器原型（R28，`-O0` 子集 9/9 逐字节）。 |

AST 用 `Node(kind/head/params/labels/kids/groups)` + `Group(label/kids)` 通用表示
（pa 无泛型，不为每个 AST 节点建类）：`kind` 是**dump 形状**（LEAF/SEQ/BIN/LABELED/
CMP/LC/SCGE/DCMP/IF/WHILE/FOR/TRY/FUNCDEF/CLASSDEF/WITH/MATCH/LAMBDA/COMPREH/FMT），
`head` 是首行文本（如 `BinOp(+)`、`FunctionDef(foo) async`），dump 按形状分派，
布局逐字节对齐 `src/common/ast_dump.cpp`。脱糖按 `head` 前缀识别 AST 语义
（`node_class`），不引入第二套表示。

输出走 `open(/dev/stdout, w, encoding=latin-1)`：字节字面量里的 0x80-0xFF 用
U+E080+byte 占位后再按 latin-1 落盘，普通文本按 UTF-8 展开，保证
`Constant(b"...")` 的原始字节与 C++ 侧一致。

## 2. 脱糖遍（desugar.py，R29）

移植 `src/syntax/desugar.cpp` / `desugar_scan.cpp` / `desugar_lambda_annot.cpp` /
`desugar_fold.h` 的全部 AST 可见改写：

- **lambda → 合成嵌套函数** `__pyadamas$lambda_N` + `Name` 引用；合成 `FunctionDef`
  插在包含该表达式的那条语句之前（循环体里的 lambda 仍每次执行都创建新闭包）。
  形参结构（posonly/vararg/kwonly/默认值）完整保留。
- **生成器表达式 → 合成生成器函数** `__pyadamas$gen_N` + 一次调用；最外层 iterable
  在创建时求值。`range(...)` 源走快路径（传 start/stop/step，计数循环），字面量
  步长与动态步长分开；`comprehension async` 生成 `async` 合成函数。
- **含 lambda 的 list/set/dict 推导式 → `list()`/`set()`/`dict()` + 生成器表达式**
  （`has_lambda` / `any_async_gen` 两个扫描器与 C++ 同口径；内层生成器表达式也算
  「含 lambda」——它会被脱糖成独立函数，需要捕获循环变量）。
- **map/filter → 列表推导式**：`map(f, xs)` → `[f(x) for x in xs]`、
  `filter(f, xs)` / `filter(None, xs)`；名字被用户绑定过（`body_binds` 扫描，含
  walrus/模式捕获/import 别名）则不改写。
- **下标里的 `slice(a, b, c)` → `Slice`**；切片端点 `None` 删除（`xs[None:3]`）。
- **类体 `f = lambda self, ...` → 方法定义**（有位置形参才转换）。
- **未知简单名字装饰器 → `f = deco(f)`**（自下而上；已知装饰器 `staticmethod`/
  `property`/`dataclass`/`lru_cache` 等不搬；整栈都是未知简单名才搬，保持 Python
  自底向上的应用顺序）；`@global_enum` 类成员提升为模块级别名。
- **`x: big = <全常量整数表达式>` 精确折叠**：`+ - * // % ** << >> & | ^` 与一元
  正负号，用 pa 的 `big`（任意精度）算精确值，再按 `__int128` 边界判定 C++ 的
  `st=1/2` 语义；超 `__int128` 的 `**`/`<<` 按十进制串路径产出 `Constant(big <dec>)`，
  负值折成 `UnaryOp(-)` + 正 big。
- **lambda 形参期望类型推断**（语法层）：`Callable[[...], R]` / `func(...) -> R` 标注、
  已知本地函数第 i 个位置形参标注、函数返回标注、类字段标注、容器元素标注；
  只在合成 `FunctionDef` 形参上挂 `:<annot>` 标记（dump 只显示有无）。

顺序/作用域与 C++ 一致：每个语句先收集 `pre`（合成函数）再插到语句前；类体用
`class_body` 标志禁用表达式脱糖（字段默认值与类体生成器表达式不展开）；函数体
里绑定过 `range` 时该层生成器表达式不做 range 快路径（`allow_range_`，宁可少改写）。

## 3. 对拍口径与实测（2026-12-11，本分支）

复现：`bash tools/selfhost_ast_diff.sh --stage0 <stage0>`（默认 frontend 入口；
golden 首次 ~70s，缓存后 ~15s）。`--entry parser` 是 R28 的裸解析口径。

| 口径 | 结果 |
|---|---|
| `tests/run` 中 stage0 `ast` 成功文件（730/735；golden = stage0 `ast`） | **725 通过 / 99.3% 逐字节相同** |
| 其中 parser/desugar-scope 差异 | **0** |
| desugar-gap | **0**（脱糖改写已全部对齐） |
| 剩余 5 个差异 | **全部 dataclass 展开**（typecheck 期改写，`__pa_dc`/`__init__`/`__repr__`/`__eq__`，属下一阶段） |
| `--entry parser`（裸解析，R28 口径） | 677/730（92.7% vs stage0 `ast`；与 R28 相同） |
| parser.py 单独输出 vs R28 parser.py | **735/735 逐字节相同**（重构零回归） |
| CPython 3.14 顶层 `*.py`（157 文件，只冒烟） | 157/157 完成且输出非空（无崩溃；stage0 `ast` 对多数文件 typecheck 不过，无法逐字节比） |
| 构建 frontend.py（stage0 编译 pa → 二进制） | ~10–30ms（热缓存；`-O1`；含 parser+desugar 两个模块） |
| 运行（每文件；同驱动逐进程测，含进程启动） | frontend **9.66ms** / parser 8.52ms / stage0 `ast` 4.58ms |

R28 的 parser 单独口径（历史）：裸解析 vs stage0 裸解析 730/730、CPython 3.14 顶层
157/157、CPython 全量递归 626/626、仓库 stdlib+tools+bench 73/73；`tests/run` 中
stage0 `ast` 成功文件 677/730（92.7%，其余为 dump 前改写）。

## 4. CLI / 接口

```
build/lead/pyadamas build -O1 -o /tmp/frontend selfhost/frontend.py   # 只依赖 selfhost/ 内模块
/tmp/frontend <file.py>        # 输出同 stage0 `pyadamas ast <file.py>`
bash tools/selfhost_ast_diff.sh [--entry parser|frontend] [--limit N] [--stage0 PATH] [--work DIR] [--refresh]
bash tools/selfhost_tokens_diff.sh   # 词法对拍（R28）
bash tools/selfhost_asm_diff.sh      # asm 对拍（R28）
```

## 5. 边界 / 未验证 / 风险

- **dataclass 展开属于 typecheck 期改写**（`src/typecheck/dataclass.cpp`，~1k 行）：
  合成 `__init__`/`__repr__`/`__eq__` 等，是剩余 5 个差异的唯一来源，未在本文件移植。
- **big 上下文里 int 字面量升格**等 typecheck 期改写不在本文件范围；`ast` 目前语料
  里没有产生可见差异（typecheck 的 big 改写多发生在 build/lower 路径）。
- **parser.py 丢弃的 AST 片段**（R28 为 dump 而设计，不影响 dump）：class 关键字参数
  （`metaclass=...`）、try 的 else 体、except 类型表达式、match 的 pattern 与 guard、
  `assert` 的 msg、`with ... as` 目标。这些位置里出现 lambda/生成器表达式时脱糖会
  少提升合成函数；`tests/run` 语料未触发（725/730 已逐字节验证）。class 装饰器
  在 R29 已补存（`dec_exprs`，用于 lambda 提升与 `global_enum`）。
- 错误恢复：解析失败统一 exit 2（stderr 一行），不做 stage0 同款诊断/行列。
- bytes 字面量 >0xFF 码点源码写法未覆盖；`/dev/stdout` + latin-1 输出为非 Linux
  平台限制。

## 6. 未完成 / TODO（按优先级）

1. **typecheck 自举**：dataclass 展开、big 上下文升格等，把 ast 对拍推到 730/730。
2. 大 f-string 的非 ASCII 性能（`parse_fstring_values` 仍对 token 文本直接 `s[i]` 索引）。
3. 错误恢复（诊断/行列）与解析失败用例集。
4. 把 lexer.py 与 parser.py 合并成单文件入口（当前 parser.py 内含同构 Lexer）。
