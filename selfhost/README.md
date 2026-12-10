# selfhost/ —— pa 自举编译器（R29：前端 + 原生后端串联，端到端对拍）

R29 在 R28 三件套（`lexer.py` / `parser.py` / `asm.py`）之上新增**统一入口**
`selfhost/pa_compiler.py` 与**端到端对拍** `tools/selfhost_e2e.sh`：把 pa 源码
编译成 x86-64 汇编、`cc` 链接运行，输出与 CPython 逐字节一致；并默认用 stage0
交叉校验同一份源码（证明用例是合法 pa、两边语义一致）。

## 1. 构建方式（源码拼接 / amalgamation）

`pa_compiler.py` 不是独立编译单元（pa 无 include、且 R28 模块尾部都有 `sys.exit(main())`，
无法 import）。构建脚本按固定顺序拼接成一个源文件，再由 stage0 编译成**单二进制**：

```
selfhost/parser.py   去掉尾部 `def main()...`（保留 Lexer/Parser/Node/Group）   # 复用 R28 前端
selfhost/asm.py      去掉尾部 `def main()...`（保留 IR 解析/发射全部函数）      # 复用 R28 后端（本轮未接通，见 §4）
selfhost/pa_compiler.py  驱动：AST 子集判定 + lower + x86-64 发射               # R29 新增
```

- 构建：`bash tools/selfhost_e2e.sh`（脚本内部完成拼接 + stage0 `build -O2`，然后跑用例）。
- 手工构建：

```bash
{ awk '/^def main\(\) -> int:$/{exit} {print}' selfhost/parser.py;
  awk '/^def main\(\) -> int:$/{exit} {print}' selfhost/asm.py;
  cat selfhost/pa_compiler.py; } > /tmp/pa_compiler_src.py
build/lead/pyadamas build -O2 -o /tmp/pa_compiler /tmp/pa_compiler_src.py
/tmp/pa_compiler tests/selfhost/e2e_cases/rec_fact.py /tmp/x.s --stats
cc -O0 -o /tmp/x /tmp/x.s && /tmp/x
```

- 规模：拼接后 **4497 行**；stage0 `-O2` 构建**首次 0.77s、modcache 命中 0.03s**（实测）。

## 2. 子集与正确性策略

本轮 native 后端只接受 `-O0 简单程序`子集，**不支持的一律 exit 2**（绝不静默产出错值）：

支持：int 标量（locals/参数/返回值）、`+ - * // %`（含 Python 负数 floor 语义）、一元 `- not`、
比较（单段）、`and`/`or`/`not` 短路、`if/elif/else`、`while` + `break`/`continue`、
函数调用/递归/互递归（System V 前 6 个整数参数）、`print(int)` / `print("str")` / `print()`。

拒绝（exit 2，消息定位到 AST 节点）：float/非 int 注解、list/dict/tuple/class/装饰器/import、
`for`、链式比较、默认参数/变参、>6 参数、`print(bool)`（CPython 打 `True/False`）、
可能缺 return 的函数（保守判定：末语句必须 return，或 if 全分支 + else 都 return）。

类型检查边界（本轮最小）：只校验 `int`/无返回注解；参数注解在 R28 parser 的 dump 里是 `<annot>`
占位（不保存），因此参数类型未校验——**这是 desugar/typecheck 自举要补的第一块**。

## 3. 实测（2026-12-11，本分支；stage0 = 主仓库 `build/lead/pyadamas`，同机）

复现：`bash tools/selfhost_e2e.sh`（连续跑 2 次均 15/15；耗时波动 <5%）。

| 用例（`tests/selfhost/e2e_cases/`，15 个） | 覆盖点 | 结果 |
|---|---|---|
| arith_basic / arith_neg / augassign | 四则、floor 整除/取模（负数）、`+= -= *= //= %=` | OK |
| control_if / control_while / logic_ops | if/elif/else、while+break/continue、and/or/not 短路 | OK |
| func_basic / rec_fact / rec_fib / rec_mutual | 参数/返回、嵌套调用、递归、互递归 | OK |
| loop_nested / gcd / while_break | 嵌套循环、循环不变式、`while True`+break | OK |
| print_forms / top_level | `print()`/str/int、顶层语句（含顶层 while/if） | OK |

| 口径 | 结果 |
|---|---|
| 端到端（编译→cc 链接→运行） | **15/15 通过**：stdout 与 CPython 逐字节相同、退出码相同 |
| .s 确定性 | 15/15：同一源码发射两次逐字节相同 |
| stage0 交叉校验 | 15/15：同一份 pa 源码经 stage0 `build -O0` 运行，输出同样等于 CPython |
| 负例（不支持子集） | 5/5 exit 2 且给出定位消息（for/list/float/bool print/缺 return） |
| 编译器各段耗时（15 例平均） | parse **652us**（前端：词法+语法） / lower **196us** / emit **126us** → 全编译 **~0.97ms/例** |
| `cc -O0` 汇编链接 | **~52ms/例**（整链主要成本在 cc，不在自举编译器） |
| 运行（编译产物） | ~12ms/例（含进程启动；用例本身毫秒级） |

说明：`parse` 含读源码 + R28 `Lexer` + `Parser`；`lower+emit` 是本轮新增的原生后端。
编译产物 `%rax/%rbp` 槽位模型：局部变量/参数/临时量全部在 rbp 负偏移帧内，`rsp` 恒定 16B 对齐
（call 前无需再对齐；表达式临时量用预分配槽，不用 push/pop），因此递归/嵌套调用安全。

## 4. 负结论：`asm.py` 逐字节路径本轮**未接通**

目标里「与 stage0 `asm -O0` 逐字节 diff」本轮**未达成**（负结论，附原因与前置工作）：

1. R28 `asm.py` 的输入是 **stage0 `ir -O0` 文本 IR**，且子集极窄：单基本块、无命名槽
   （无参数/无局部变量）、无 runtime 调用（无 print/call.user）、仅 int/str/func 三类值、
   `+ - *` 与一元 `-`。native 后端要覆盖 if/while/函数/递归/print，必然超出该子集 →
   直接接 `asm.py` 不可行；即使接通，也只能覆盖「无输出」的平凡函数，无法做行为对拍。
2. 若要按「pa lower → 忠实 IR 文本 → asm.py 发射」走通，需要**逐字节复刻 stage0 `ir -O0`
   文本**（本轮已反推出模板，下一轮可直接用）：
   - 模块头：`; globals: N`、`global g<i> <name> : <ty>`、`string #0 = "__main__" (pub 8)`、
     `string #1 = "<绝对源路径>" (pub <len+1>)`；
   - `__pa_main` 固定模板：`__name__`/`__file__` 各 inc/dec 初始化 → 每个用户函数
     `func.addr f<i>` + `store.global` + RC inc/dec → `const.int 0` → shutdown 序列；
   - **vreg 编号坑**：每个 `func.addr` 之前会**跳号 1 个 vreg**（g0 段 %6,%7 → 下一个从 %9 起），
     用户函数体 vreg 从 **%2** 起（%1 被隐藏占用）；
   - 用户函数单块无槽：`func f1 <name>_<defline>() -> int {` / `  slots:` / `bb0 (entry):` 缩进 2 空格、
     指令带 `  ; <ty>` 类型注释，最后 `}`。
3. 前置依赖：`asm.py` 子集扩展（多基本块/命名槽/runtime 调用）由 R29 的 asm2 线（`p37-asm2`）推进；
   本文件已把 `asm.py` 并入单二进制，接通只需补 `selfhost/lower.py`（AST→IR 文本）+ 打开 canonical 模式。

## 5. 路线图 / TODO（按优先级）

1. **忠实 IR 生成器 `selfhost/lower.py`（P0）**：AST→stage0 `-O0` IR 文本，canonical 模式接 `asm.py`，
   把「asm 逐字节」从 0 推到 asm2 子集覆盖度；反推模板见 §4。
2. **desugar + typecheck 子集（P0）**：lambda/genexp/for/with/try、自定义装饰器、dataclass、
   big-int 字面量改写、参数注解校验（R28 ast 对拍剩 53 个差异的主因）。
3. **native 后端扩展（P1，一步一个负例→实现）**：str 值语义 + RC、list/dict/tuple、float、`for`、
   全局变量、多参数（>6，栈传参）、函数值/闭包、imports/包。
4. **性能（P2）**：现 native 后端 0.97ms/例（前端 652us 占 2/3）；目标是先去掉每例进程启动开销
   （批量模式），再对 parse 段做增量/缓存。
5. **自举闭环（P3）**：用 pa_compiler 编译 pa_compiler 自身（fixpoint），前置：imports/包、f-string、
   容器与类、stdlib 子集；构建规模数据见 `docs/arch/69-selfhost-scale.md`（100k 行 pa 编译 ~5s/J=8）。

---

以下为 R28 `parser.py` 原文档（保留）：

# selfhost/parser.py —— 前端自举第二步：pa 写的解析器

基线 `a3d4ea2e`（R28 轮，分支 `p36-parser-pa`）。用 pyadamas 语言（pa）实现
「Python 子集源码 → AST dump」，输出与 stage0（`build/lead/pyadamas`，C++）
**逐字节一致**。

## 1. 结构

- `Tok`：`kind: str / text: str / line: int / col: int`（另有 `ival/fval/raw` 辅助）。
  `kind` 取值：`NAME` / `INT` / `INTU64` / `INTBIG` / `FLOAT` / `COMPLEX` /
  `STRING` / `BYTES` / `FSTRING` / `TSTRING` / `NEWLINE` / `INDENT` / `DEDENT` /
  `END`；关键字直接用关键字文本（`def`/`if`/…），运算符/定界符用其文本（`+`/`(`…）。
  该接口与 C++ `common/token.h` 同构，后续可把 `Lexer` 换成独立的 `selfhost/lexer.py`。
- `Lexer`：缩进敏感词法（逻辑行、INDENT/DEDENT、字符串前缀 r/b/f/u/t、三引号、
  转义解码、f-string 原文保留、数字进制/下划线/u64/big 文本通道）。
- `Parser`：递归下降 + 优先级爬升；覆盖 Python 子集语句/表达式、装饰器、class、
  try/with、match/case 模式（模式本身丢弃，dump 只输出 case guard 与 body）、
  f-string 子解析、lambda、推导式、注解（含 `func(...) -> R` 箭头擦除）。
- AST 用 `Node(kind/head/params/labels/kids/groups)` + `Group(label/kids)` 通用
  表示（pa 无泛型，不做每节点一个类），`dump_node` 按 `kind` 分派，布局逐字节
  对齐 `src/common/ast_dump.cpp`。
- 输出走 `open(/dev/stdout, w, encoding=latin-1)`：字节字面量里的 0x80-0xFF 用
  U+E080+byte 占位后再按 latin-1 落盘，普通文本按 UTF-8 展开，保证 `Constant(b"...")`
  的原始字节与 C++ 侧一致。

## 2. 实测（2026-12-11，本分支；stage0 = 主仓库 build/lead/pyadamas）

复现：`bash tools/selfhost_ast_diff.sh --stage0 <stage0>`（golden 首次 ~70s，缓存后 ~27s）。

| 口径 | 结果 |
|---|---|
| `tests/run` 中 stage0 `ast` 成功文件（730/735） | **677 通过 / 92.7% 逐字节相同** |
| 其中 parser-scope 差异 | **0**（分类器口径见脚本头注释） |
| 剩余 53 个差异 | 全部是 dump 前的后处理改写（脱糖/类型检查），非解析器范围 |
| pa 解析器 vs C++ **裸解析**（私有 raw dump helper：lexer+parser+dump，不含 desugar/typecheck） | **730/730 = 100%** |
| CPython 3.14 顶层 `*.py`（157 文件） vs 裸解析 | **157/157 = 100%** |
| CPython 3.14 全量 `*.py`（递归 626 文件） vs 裸解析 | **626/626 = 100%** |
| 仓库 `stdlib/*.py` + `tools/*.py` + `bench/*.py` + `tests/modules/*.py`（73 文件） vs 裸解析 | **73/73 = 100%** |
| 编译（stage0 build parser.py） | ~25-40ms |
| 运行（每文件，后者为 stage0 ast 同机基线） | 17.3ms / 14.3ms |

剩余 53 个差异的类别（均为 C++ 在 `parser.parse()` 之后的改写，本 pa 解析器不做）：

- lambda / 生成器表达式脱糖成合成嵌套函数（`__pyadamas$lambda_N` / `$gen_N`）；
- `map`/`filter` 改写成推导式、`slice(...)` 下标折成 `SliceExpr`；
- dataclass 展开（`__init__`/`__repr__`/`__eq__`）；
- 自定义装饰器应用成 `f = deco(f)` 形式的 Assign；
- typecheck 把 int 字面量改写成 `Constant(big ...)`、折叠 `-big`。

要做到 100% 与 stage0 `ast` 一致，需要把 `syntax/desugar.cpp` 与相关 typecheck
改写也移植过来（建议下一轮独立做：`selfhost/desugar.py`），不是本文件的目标。

## 3. 非 ASCII 性能修复（R28 收尾）

pa 的 `str` 按 UTF-8 存储，**含非 ASCII 的字符串上 `s[i]` 是 O(n) 扫描**（ASCII 串
走 O(1) 快路径）。直接按 `src[i]` 逐字符扫描会让「源码里只要出现一个非 ASCII 字符」
的语料退化成 O(n²)：实测 CPython 的 `pydoc_data/topics.py`（581KB，含弯引号）
30s 未完成、RSS 7.7GB。修法：

- `Lexer.__init__` 用 `len_bytes(src) != len(src)` 判定含非 ASCII，若是就一次性
  `list(src)` 成 char 列表，`peek/adv/切片` 全部改走 char 列表（O(1) 索引）；
  ASCII 语料保持零拷贝快路径（不建 char 列表）。
- `decode_escapes` 同样对「含非 ASCII 的 token 文本」做 char 列表快路径。

修复后 `topics.py`：**132ms 完成且与裸解析逐字节一致**（此前 30s+ 不收敛）。

## 4. 未完成 / TODO（按优先级）

1. **脱糖（syntax/desugar.cpp，~1.2k 行）未移植**：lambda → `__pyadamas$lambda_N`、
   生成器表达式 → `__pyadamas$gen_N`、`map`/`filter` → 推导式、下标里的 `slice(...)`
   → `SliceExpr`。这是剩余 53 个 ast 差异的主因（约 40 个文件）。
2. **typecheck 期 AST 改写未移植**：dataclass 展开（`__init__`/`__repr__`/`__eq__`，5 文件）、
   自定义装饰器应用成 `f = deco(f)` Assign（4-5 文件）、int 字面量在 big 上下文改写成
   `Constant(big ...)` 与 `-big` 折叠（9 文件）。
3. **大 f-string 的非 ASCII 性能**：`parse_fstring_values` 仍对 token 文本直接 `s[i]`
   索引；大体积且含非 ASCII 的 f-string 可能 O(n²)（语料中未触发，暂记录）。
4. **bytes 字面量 >0xFF 码点源码写法**未覆盖；`/dev/stdout` + latin-1 输出为非 Linux
   平台限制（`print` 无法输出任意字节，故走该路径）。
5. **错误恢复**：解析失败统一 exit 2（stderr 一行），不做 stage0 同款诊断/行列。

## 5. 未验证 / 风险

- 只按「能被 stage0 解析」的语料对拍；pa 解析器自身对非法输入不做错误恢复，
  解析失败统一 exit 2（stderr 一行消息），diff 脚本记为 parse-error。
- `bytes` 字面量按 ASCII + latin-1 字节域表示；源码里 bytes 字面量含 >0xFF 码点
  的写法（非法 UTF-8 字节串）未覆盖。
- 大整数（u64/big）只在字面量层面对齐；typecheck 的 big 上下文改写不在范围内。
- 输出经 `/dev/stdout` + latin-1 编码；非 Linux 平台（无 /dev/stdout）需要换实现。
