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