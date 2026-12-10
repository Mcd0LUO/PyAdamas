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
