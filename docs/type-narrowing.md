# 类型窄化（`T | None`）设计记录（0.498）

## 目标与不变量

- 窄化**只影响静态类型**，不改变运行期表示：`T | None` 仍是 `TyKind::Optional`，槽里还是
  8 字节字（int/指针），窄化只是把 `Symbol::ty` 在某个语句区间内换成内层类型。
- 与 `typing.Optional[T]` 共用同一套语义（两者都解析成 `TyKind::Optional`）。
- 窄化是**保守**的：只认能静态证明的模式，认不出来就保持原类型（不误杀）。

## 支持的模式

| # | 模式 | 测试 |
|---|---|---|
| 1 | `if x is not None:` / `if x is None: ... else:` 两个分支内 | `tests/run/narrow_optional.py`（one/three） |
| 2 | 提前返回：`if x is None: return ...` 之后余下部分非 None | 同上（two） |
| 3 | 真值：`if xs:`（容器/可选容器）分支内去掉 None | 同上（four） |
| 4 | `assert x is not None` | 同上（five） |
| 5 | 短路：`if b is not None and b.v > 0:` 的右操作数/分支体 | 同上（six）；`narrow_all` 收集全部合取项 |
| 6 | 多层联合：`int \| str \| None` 只去掉 None，剩下 `int \| str` | `tests/narrow_optional_static.py` |
| 7 | 窄化后重赋值：`x = other` 后类型更新，不固化窄化结果 | `tests/run/narrow_optional.py`（eight/nine） |
| 8 | 循环体：`while cur is not None:` 体内 cur 非 None | `tests/run/09_class.py`（既有用例） |
| 9 | 属性：`if self.x is not None:` 之后 `self.x.foo()` | `tests/09_class.py`（既有用例） |

## 收紧：未判空就使用 `T | None` 报错

```
def f(x: int | None) -> int:
    return x + 1
# error: 'x' may be None here; check it first (if x is not None:) or use assert
```

覆盖的「使用」：二元算术/比较（排序比较，`is`/`==` 判空本身不算）、一元运算、属性访问、
下标。**不覆盖**函数实参（`assignable` 对 `Optional[T]` 仍然反向放宽，避免大面积误杀）。

## 实现要点

- `narrow_on(cond, truthy)` 识别 `is [not] None`、`not`、裸名字真值、单层属性，返回
  `Narrowing`（记录 `Symbol*` 的旧类型 + 属性键）；`narrow_all` 负责 `and`/`or` 的合取/析取
  展开（`A and B` 为真 ⇒ 两者都真；`A or B` 为假 ⇒ 两者都假）。
- `stmt_if`：每个分支先 `restore_types()` → 求值条件 → `narrow_all` → 检查分支体 →
  **先 `merge_in()` 再恢复窄化**（顺序反了会让分支末尾的确定类型被 Optional 覆盖回去）；
  隐式空 `else` 也按「条件为假」窄化。
- `stmts()`：单分支且分支必离开时，按「条件为假」窄化后续语句（提前返回模式）。
- `stmt_while`：循环体按「条件为真」窄化；退出后不反向窄化（可能零次执行）。
- `declare()`：给 `T | None` 标注的变量赋确定值后，槽类型更新为确定类型（否则
  `if x is None: x = 0` 的分支合并会把 Optional 并回来）。只对 Optional 生效，
  其它标注（float 等）的槽语义不变。

## 已知边界（不在本次范围）

- **跨模块**：函数签名里的联合/Optional **不序列化成员表**（`enc_type` 对带成员表的 Unknown
  走 unknown 码），跨模块调用退化成 unknown —— check 比 build 宽，符合「宁可漏报」。
- `unknown` 上的下标/方法调用仍按动态放行（另一条任务线在做）。
- `isinstance` 窄化、walrus（`(x := d.get(k)) is None`）**未实现**：CPython 标准库里有 3 例
  因此被误报（graphlib/pyclbr 等），已记录；实现方向是在 `narrow_on` 里加 `NamedExpr` 与
  `isinstance` 分支。
- C 结构体/联合指针的 `T | None`（cimport 返回值）**不报**「may be None」：那是裸指针的
  可空性，不是 Python None 语义（否则 104_cstruct/215_c_float32/527_union_array 会被误杀）。
## 已修的三类假阳性（0.501，分支 fe3）

0.499 的真窄化在 628 文件语料上多拒了 6 个文件。本轮修了两类、外加一条模块级
规则，默认口径 **495 → 500/623**：

| 类 | 根因 | 修法 | 语料里被修的文件 |
|---|---|---|---|
| walrus | `if (n := d.get(k)) is not None:` 的判断对象是 `NamedExpr`，`narrow_on` 只认 `Name`，被赋名的 n 没被窄化 | `narrow_name_of()`：条件里取名字时同时认 `NamedExpr` 的 target（`is`/`is not None`、裸真值、`isinstance` 第一参都走它） | `graphlib.py`（`(nodeinfo := n2i.get(node)) is None` 提前返回之后） |
| `isinstance` | 没有 refinement，`if isinstance(x, C)` 之后 `x` 仍是联合 | `narrow_isinstance()`：真值分支收窄成 C（联合里必须有一个与之兼容的类成员，否则不动）；假值分支去掉「C 或其子类」的成员（去空了就不动）。只认用户类对象 + `Name`/walrus 目标，内置类型/元组形式/属性目标一律保守 | `pyclbr.py`（`isinstance(parent, Class)` 之后 `parent.methods[...]`） |
| 模块级「先定义后初始化」 | 模块级未标注名字的条件赋值（`_P = None if cond else 92`）会把类型并成 `T \| None`，之后 `a < _P` 报「可能为 None」 | 模块级未标注名字不因分支里的 None 并回 Optional（与既有「模块级 None 占位 → unknown」同一条口径）；`declare()` 与 `stmt_if` 的分支合并两处都做 | 语料里另有 3 个文件转绿（`multiprocessing/util.py` 的 `_SUN_PATH_MAX` 仍受下一节限制） |

回归：`tests/run/narrow_walrus_isinstance.py`（walrus 两种极性 + isinstance 两分支 + Optional 组合，正反输出对齐 CPython），并加进 `tests/opt_levels.sh`（-O0/-O1/-O2 都跑）。

### 仍剩下的假阳性（不同根因，本轮不做）

| 文件 | 现象 | 根因 | 要做的事 |
|---|---|---|---|
| `base64.py:482` | `acc * 85 + _b85dec[c]` 报可能为 None | `[None] * 256` + 逐个写 int → 元素类型 `int \| None`；代码**故意**在 None 时靠 `except TypeError` 兜底 | 要么承认「try/except TypeError 里的 Optional 算术」是合法模式，要么让容器占位元素（`[None]*n`）单独跟踪「已填充」区间 —— 后者是新的流分析层 |
| `xml/dom/pulldom.py:110` | `self.lastEvent[1]` 报容器可能为 None | 字段先赋 `[None, None]`、再把 `lastEvent[1]`（元素类型 None）赋回字段 → 字段变成 `list \| None` | 同上的容器占位问题（字段版） |
| `modulefinder.py:442` | `parent.__name__` 报可能为 None | `determine_parent()` 未标注、有 `return None` 分支，推断成 `Module \| None`；调用点靠外部不变量（level != 0） | 需要跨函数的「不变量/契约」信息，静态上判不出来 —— 这是真 Optional，不是窄化缺陷 |
| `multiprocessing/util.py:182` | `sun_path_len < _SUN_PATH_MAX` | `_SUN_PATH_MAX` 走 if/elif/else（108 / 104 / `None if os.name=='nt' else 92`），模块级合并后仍是 `int \| None` | 同上（条件定义 + 平台常量） |

### 3.12：`if xs:` 对空 list 在 -O0 崩溃 —— 不可复现

按 `xs: list[int] = []` + `if xs:` 在 -O0/-O1/-O2 三个档位实测，**都不崩**（输出正确）；
扩展覆盖 list/dict/set/str/tuple、字段、参数、全局、walrus、`and` 链、`while`、
生成器内、`try` 内、`not`/`bool()`/`len()` 共 20+ 形状全绿；0.498 构建（cb217e0）
同样不崩。回归 `tests/run/empty_container_truth.py` 已进 `tests/opt_levels.sh`
（ctest 的 `pyadamas_opt_levels` 会跑 -O0/-O1/-O2）。

顺带记一个**真实存在**的既有崩溃（与本条无关）：`check --imports` 在循环 import 的
文件上栈溢出（`encode_module_interface → enc_sig → enc_sig …`），0.498/0.500 都崩
（sched.py、random.py、threading.py 等 20+ 文件），需要给签名编码加递归保护。

## R12（0.952 之后）：赋值感知的 None 收窄（`PYADAMAS_NARROW_FLOW`，默认开）

0.498 的窄化只认 `is not None` 方向：`if v is None:` 的**真值分支**不改类型，
而 `declare()` 对「Optional 槽 ← 确定值」因为 `assignable(Optional[T], T)` 成立而早退、
保持 Optional，于是分支合并 `join(Optional[T], T)` 还是 Optional：

```python
v = d.get(k)          # v: list[int] | None
if v is None:
    v = [0]           # 槽类型仍是 list[int] | None
len(v)                # error: object of type 'list[int] | None' has no len()
```

R12 起两条规则（默认开；`PYADAMAS_NARROW_FLOW=0` 完全回退旧行为，抽样 asm 逐字节相同）：

1. **`is None` 方向**：只对 Optional / 含 None 成员的联合，把槽窄化成 `None` 类型；
   分支内赋值因此走 `declare()` 的「None 占位 → 确定类型」路径。标注 Optional 的
   变量同样适用（`v: list[int] | None` + `if v is None: v = []`；为此 `declare()`
   新增「None 收窄槽被赋值 → 换成赋值类型」一条，槽宽不变）。非可空具体类型的
   防御性 `if x is None:` 不收窄（不把分支体变成一片错误）。
2. **`or` 去 None**：`a or b` 只在 a 为假时求 b，None 是假值 ⇒ 非末位操作数的 None
   不可能是结果，结果类型按去 None 后的类型参与 join：`v = d.get(k) or []` 从此是
   `list[int]`。`and` 不变（左侧的 None 可能是结果）。

回归：`tests/run/narrow_none_reassign.py`（19 个函数：list/str/int/tuple/class、
`is not None`/`assert`/提前返回/else/walrus/标注 Optional/链式 `or`/重赋值，
CPython 3.14 逐字节，-O0..-O3 与 ASan 均一致）。仍不覆盖的形态见下。

### 实测（2026-12-10，本机；同机同语料 A/B）

| 口径 | 基线 145d12cc | R12 | 说明 |
|---|---|---|---|
| `tools/*.py` 15 个仓库工具 `check` 报错总数 | 77 | **64** | 全量错误聚类下降 13 |
| 其中 `may be None` | 13 | **0** | 全部集中在 `tools/audit_dict_writes.py` 的 `st = objs.get(key)` 之后的 13 处使用 |
| 上述工具 `build` 通过 | 2/15 | 2/15 | 其余被 dataclass v1（类类型字段/order 等）、pathlib 等**别的**缺口挡住（R14 已补 frozen/常量默认） |
| CPython 3.14 stdlib `default` | 503/626 | **504/626** | 新增转绿：`pickletools.py`（`def dis(..., memo=None)` 里 `if memo is None: memo = {}`，与 2490 行 `len(memo)`） |
| 同上 `old`（`--no-imports --lenient-names`） | 505/626 | **506/626** | 同上 |
| 同上 `syntax` / `imports` | 626/626 / 169/626 | 626/626 / 169/626 | 无变化 |
| 全量套件 / 全量 difftest | 765/0 / 696/0 | **766/0 / 697/0** | +1 新用例 |
| 12 基准 asm（-O2） | — | **12/12 逐字节相同** | 新规则不碰这些程序，无性能影响 |

### 仍未覆盖（同族，下一步）

| 形态 | 现象 | 根因 / 修法方向 |
|---|---|---|
| `if not v: v.append(...)`（分支内**不**赋值） | `len(v)` / 方法调用仍报 may be None（`tests/unsupported/narrow_falsy_use.py` 钉住） | Optional 的假值既可能是 None 也可能是空容器：收窄成内层类型会放行 None 的属性/方法调用（错值），收窄成 None 会误杀空容器用法。R13 只解决「分支内赋值」的形态（见下节），不赋值时无法安全收窄 |
| `if self.v is None: self.v = ...` | 属性目标只做 `is not None` 方向的 `attr_refine_`；`is None` 分支的赋值不换字段类型 | 属性赋值走类字段路径，需要属性侧的收窄-赋值联动 |
| 循环体里的收窄+赋值外泄 | `for/while` 体里 `if v is None: v = []` 之后，循环**零次执行**时 v 仍是 None，但出口静态类型已是 list（既有语义：只有 for 目标变量有 join 回填） | 正确修法是循环出口 merge（入口类型 ⊔ 体末类型）。**基线已存在**：标注 Optional 的同类程序 145d12cc 上同样编译通过并在零次迭代时段错误（rc=139，本轮实测），不是本改动引入 |

## R13（0.952 之后）：假值守卫的赋值即定型 + Optional 真值（`PYADAMAS_NARROW_FALSY` / `PYADAMAS_UNKNOWN_DIV`，默认开）

### 1. `if not v:` 的赋值即定型

0.498/R12 只覆盖 `is None` 方向；`if not v:` 的进入分支里，`T | None` 的 v 既可能
是 None 也可能是空容器，收窄成任何一个都不安全（收成 T 会放行 None 的方法调用，
收成 None 会误杀空容器用法）。R13 的做法是**只让赋值换型**：分支内类型保守地保持
`T | None`（`v.append(1)` 这类不赋值的用法照旧报 may be None），但分支内一旦赋值，
槽换成赋值的确切类型；出口 merge 于是得到 T：

```python
v = d.get(k)          # list[int] | None
if not v: v = [0]     # 分支内赋值 → 槽 = list[int]
len(v)                # 通过（旧行为：may be None / no len）
```

同族覆盖：`if v: ... else: v = ...`（else 是假值分支）、elif 链、walrus、嵌套分支。
不穿透循环（零次迭代时体外仍可能是 None，保守保持 Optional）与新作用域。

### 2. Optional 真值（None 与空容器）

窄化后槽的最终类型是 T，但条件处 v 仍可能是 None：旧 lowering 把 Optional 当指针
判空，容器真值走 `cmpq $0,(ptr)` 直接解引用 → `if not v: v = [0]` 传 None 时 SIGSEGV
（标注 Optional 的同类程序在基线同样崩溃，属于既有 codegen 缺陷）。同时空串/空容器
（非零指针）会被当成真：`f([])` 返回 1（CPython 0）。R13 起 Optional 的真值走运行期
`pa_truth_unknown`（按 RC kind 看 str/list/dict 长度；`None` 单例盒与整数 `0` 都为假，bool 单例盒按 payload），与 CPython 一致；
浮点/复数内层保持旧路径。

### 3. `object has no method 'read_text'`（`PYADAMAS_UNKNOWN_DIV`）

单文件 `check` 不解析 import：`pathlib.Path` 在 check 口径下是 unknown，而
`binop_type` 对「unknown 参与的 `/`」一律返回 float，于是 `ROOT / "x"` 变成 float，
下游 `.read_text()` / `.parent` 全报 "float object has no method ..." —— 这是
`tools/*.py` 语料最大的单点误报簇（13 条 no-method + 5 条 `/` 操作数）。R13 起
另一侧非数值（str/bytes/容器/Path/类实例）时 `/` 保持 unknown 走动态车道；
另一侧是数值时仍是 float（Python int/int 也是 float）。`Path / str` 本身仍走既有的
TyKind::Path 分支。

### 实测（2026-12-10，本机；同机 A/B：`build/lead` 基线 7549c591 vs 本轮）

| 口径 | 基线 | R13 | 说明 |
|---|---|---|---|
| `tools/*.py` 15 个工具 `check` 通过 | 9/15 | **11/15** | +`check_str_ops.py`、+`gen_rtfn.py` |
| 其中 `object has no method` | 13 | **0** | 全部是 pathlib 在 check 口径下的 float 误判 |
| 其中 `unsupported operand type(s) for /` | 5 | **0** | 同上 |
| `tests/run/*.py` check 通过 | 697/701 | **700/701** | 同一 701 文件语料；3 个 pathlib check 假阴性转绿（`341_io_stringio.py` 仍要 lang-gaps 门控）。加新用例后该目录 702 文件、701 通过 |
| `bench/realistic` + `bench/builtins` 60 个文件 asm（-O2） | — | **60/60 逐字节相同** | 两个开关默认开不碰这些程序 |
| `PYADAMAS_NARROW_FALSY=0 PYADAMAS_UNKNOWN_DIV=0` 的 asm | — | **60/60 同基线** | 回退口径逐字节相同 |
| 全量套件 / 全量 difftest | 766/0 / 697/0（R12 口径） | **exit 0 / 701/0** | `run_tests.sh`（run+unsupported+strict+fail+modules+cache）零失败（770 ran ok / 132 预期拒绝）；difftest 701 用例 0 不一致 |
| `tests/run/*.py` 701 文件 asm（-O2） | — | **698/701 相同**；3 个不同 | 差异来自 Optional 真值新路径（`narrow_optional`/`narrow_none_reassign`/`432_re_fullmatch_alternation`）；`=0` 时 701/701 相同 |

回归：`tests/run/narrow_falsy_reassign.py`（CPython 3.14.4 逐字节；-O0/-O2 同结果，
含空容器/None/空串真值）；反例 `tests/unsupported/narrow_falsy_use.py`（假值分支内
不赋值、直接当容器用 → 仍拒绝）；静态 `tests/narrow_optional_static.py`、
`tests/unknown_div_static.py`。
