# 前端缺口与 unknown 来源（总账）

> 正文只写**当前口径、当前结论与仍未修的缺口**；§8 保留分支 fe2（0.500 起）的取证记录（历史）。
> 分轮记录：[frontend-fixes.md](frontend-fixes.md)（0.498 轮）、[unknown-convergence.md](unknown-convergence.md)
> （0.713–0.725 unknown 收敛台账与下一步入口）、[compatibility.md](compatibility.md)「三、验证手段」（基线采集与旧表）。
>
> 现状（0.72x，2026-11-27）：CPython 3.14 标准库 626 个 `.py` 四口径 **626/626、507/626、509/626、173/626**
> （§0）；default 口径 119 个文件不通过（旧 top-10 簇的现状见 §1）。unknown 的主要代价来自
> **泛型函数 + 分别编译**（container 基准 14/18 的未知元素 append 全部来自 `stdlib/heapq.py`），
> 不是局部变量推断（§2）；0.719–0.725 的局部修法已全部回退/证伪（§3）。仍未修的缺口见 §6。

## 0. 基线口径（唯一一套）

四个口径只由一条命令产出（脚本 0.507 引入；此前三个代理各量过一次，628/626 文件集与
495/496/499 三个默认数字的差异不再逐条解释）：

```bash
bash tools/frontend_baseline.sh                 # 默认 /usr/lib/python3.14 + build/lead/pyadamas
bash tools/frontend_baseline.sh <stdlib 目录> <pyadamas 路径>
```

脚本本体与口径注释：[tools/frontend_baseline.sh](../tools/frontend_baseline.sh)。

口径：`syntax` = `check --syntax`（只做词法/语法）；`default` = `check`（当前默认，strict names）；
`old` = `check --no-imports --lenient-names`（0.171 时代旧范式）；`imports` = `check --imports`
（加载 import 图查模块属性；签名表不全时**会误杀**，只给需要属性检查的工具用，别当 lint）。

**本轮实测（2026-11-27，HEAD 8099cc5，编译器 0.723，CPython 3.14 标准库 626 个 `.py`；0.726/0.727 只改了 opt/lexer 的字面量宽度规则与跨模块默认值，0.728 只改构建系统，均未触碰前端推断，基线不受影响）**：

| 口径 | 通过 | 说明 |
|---|---|---|
| syntax | **626/626** | 语法全过 |
| default | **507/626** | 当前默认口径；即 119 个文件不通过 |
| old | **509/626** | 与 0.171 旧范式可比 |
| imports | **173/626** | opt-in；会误杀 |

**历史记录**（只列有出处的；每条带版本/日期与文件集。跨文件集/跨 CPython 版本**不逐文件比较**）：

| 版本（日期） | 文件集 | syntax | default | old | imports | 出处/备注 |
|---|---|---|---|---|---|---|
| 0.486（2026-11-24） | 628 | 623/628 | 480/623 | 505/623 | 155/623（**下界**） | CHANGELOG 0.486；`--imports` 是 opt-in 回退版 |
| 0.499（2026-11-25） | 626 | 621/626 | 495/626 | 500/626 | — | CHANGELOG 0.499；`T\|None` 窄化 + 未判空诊断，默认比 0.498 少 6 个 |
| 0.502（2026-11-25） | 628 | — | — | — | 164/623 | CHANGELOG 0.502；循环 import 的 UAF 修好，155 的旧「下界」作废；default 499/623 见 0.501 |
| 0.66x（2026-11-27） | 626 | 626/626 | 507 | 509 | 173 | CHANGELOG 0.664/0.665；0.663 的 imports 117 是 A3 误报、已回退 |
| 本轮（2026-11-27） | 626 | 626/626 | 507 | 509 | 173 | `tools/frontend_baseline.sh` 实测；与 0.66x 逐项相同 |

读表说明：
- 0.498 的类体方法别名把 628 口径 default 从 480/623 提到 **500/623**（并消掉 27 个文件的 `undefined name`）；
  0.500 的补表只影响 `--imports`，default 保持 500/623（CHANGELOG 0.500）。
- 0.501 修掉三类窄化假阳性后，628 口径 default **495/623 → 499/623**（CHANGELOG 0.501）；
  所以 0.502 之后的默认基线是 499/623。
- 0.663 记录里 default/old 相对更早基线（516/518）差 9 个：0.664 用 0.646 二进制逐文件 diff，
  定位到其中 5 个是 A8-5「实例方法当值」新诊断（`check` 更诚实，不是能力退化），其余未逐项归因。
- 完整采集命令、`--imports` 为什么不能默认开、以及 628 口径的失败簇旧表，都在
  [compatibility.md](compatibility.md)「三、验证手段」→「前端鲁棒性基线」；本页不再重复。

## 1. 失败簇：0.486/0.498 旧口径 123 个失败文件的现状

> 旧表（0.486 口径：5 个语法失败 + 118 个旧范式类型失败 = 123 个文件；按首条错误归类的 top-10 与
> top-3 判负的完整版在 [compatibility.md](compatibility.md)「三、验证手段」→「前端鲁棒性基线」）。现在 default 口径是
> **507/626**（119 个文件不通过），簇的**数量已不能直接沿用**——本轮没有重新分类统计，下表数量是
> 0.486 历史值，只用来对「同一类缺口是否已修」。

| # | 簇（历史数量） | 现状（按 CHANGELOG 0.633–0.723 更新） |
|---|---|---|
| 1 | 生成器表达式类型（14） | 未修。0.498 口径的根因（`(f(x) for x in xs)` 被推成 `func(...)->None`）在 0.633–0.723 没有对应修复；0.638 只修了 desugar 作用域（嵌套生成器捕获外层变量导致的 `undefined name`）。 |
| 2 | `X\|None` 没有窄化（11） | **基础窄化已落地**：0.499 `T\|None` 真窄化 + 未判空诊断，0.501 修 walrus/`isinstance`/模块全局三类假阳性，0.679 修 `assert` 窄化泄漏出块，0.680 补内置类型的 `isinstance` 窄化。旧根因「isinstance/walrus 未做」已不成立；剩余逐例未重审。 |
| 3 | enum/`__new__`/运行期构造（9） | **部分**：0.654 跨模块 enum 可按值构造/可迭代/可 `len`（A8-4），0.655 收紧 enum 实参类型检查；`__new__` 与运行期构造的类仍未建模。 |
| 4 | `undefined name`（9） | **部分**：0.637 补作用域扫描三类绑定（`match` case 捕获、`:=`、`del`），0.638 修嵌套生成器捕获外层变量；条件导入/平台分支定义仍是动态语义，判负（§6 第 7 项）。 |
| 5 | 动态属性（7） | **主因已修**：0.664 定义 `__getattr__`/`__getattribute__` 的类未知属性不再误报；遗留 C 扩展类的 `__getattr__` 静态查不到（如 `pyexpat._ClosedParser.ErrorColumnNumber`，CHANGELOG 0.664 已记）。 |
| 6 | 装饰后的协议 dunder（4） | 未修；表示限制（装饰后不回填），见 [language.md](language.md)。 |
| 7 | 不可切片（4） | 与簇 2 同源的窄化缺口；基础窄化落地后需重测，本轮未重新分类。 |
| 8 | property 与字段同名（4） | 未修；「注解即布局」的取舍（故意限制），见 [language.md](language.md)。 |
| 9 | unknown 参与算术（4） | 未修；属 unknown 域的静默语义（§5）。 |
| 10 | 协作式多继承 `super()`（3） | 静态解析仍未建模（0.508 只把 MI 虚调用 thunk 落地，`super()` 的 delta 记「未做」）；跨模块继承本身自 0.139/0.140 起支持。 |

> 「已修/部分」只表示**对应机制落地**，不等于该簇文件现在全绿——旧簇数量没有重算。

## 2. unknown 从哪来（2026-11-27 口径，取代 0.499 旧表）

> 0.499 那张旧表把「默认 `check` 不解析模块成员」的模式差异当成接口表缺失（`json.dumps` / `sys.argv[0]`
> 在 `--imports` 下本来就是 `str`），0.500 已更正、取证保留在 §8.1；本节按 0.713–0.725 的新实测重写。

**一句话结论：当前 unknown 的主要代价不来自「局部变量推不出来」，而来自「泛型函数 + 分别编译」。**
逐项证据、被证伪的假设与排查入口在 [unknown-convergence.md](unknown-convergence.md)（0.713–0.725 台账），
全过程见 [unknown-convergence-plan.md](unknown-convergence-plan.md)。

`PYADAMAS_TYPE_STATS=1` 实测（0.713 首测，0.723 用反汇编复核代价）：

| 程序 | 类型统计 | 未知元素 append 影响 |
|---|---|---|
| container 基准 | `container_elem` 7 + `local_unknown` 8 + `call_*` 9 | **14/18（78%）** |
| gcbench 基准 | `container_elem` 2 | 1/11（9%） |
| interp2（多模块真实程序） | `local_unknown` 21；**零 import 类、零 container_elem** | 1/49（2%） |
| oopbench | — | 0/6（0%） |

- **统计数 ≠ 代价**：interp2 的 21 处大多是「if 分支内定义、分支内使用」，不影响生成代码；
  真正影响生成代码的是 container 的 14/18。
- **container 那 14/18 全部来自 `stdlib/heapq.py`** 的 `nlargest`/`nsmallest`/`merge`：它们是泛型函数
  （元素类型由调用方决定），`iterable: list` 是裸容器 → `for x in iterable` 的元素类型未知 →
  `ks.append(key(x))` 成为 unknown 元素 append。
- **两个架构事实（为什么现在修不了）**：① 没有类型变量——`grep TypeVar src/typecheck/` 为零，
  `ret_specialized` 只服务硬编码的 `random.choice`；② 分别编译切断反向传播——heapq.py 单独编译时
  元素类型是洞，调用点填的是**接口副本**里的洞，改不到 heapq 已编译的函数体。这不是注解缺失或
  标记缺失，是「泛型 + 分别编译」的组合缺口。
- **当前状态**：0.719–0.722 的局部推断修法（if 合并/定值分析）全部回退；0.725 实测「本模块内调用点
  填洞 + `sig_dirty` 重查」也不生效——下一步是三个排查入口，见 [unknown-convergence.md](unknown-convergence.md) §8。
  唯一值得做的方向是让泛型函数在分别编译下拿到实参类型（§6 第 10 项）；验收口径：container 的
  unknown 元素 append **14 → 个位数**。

## 3. 已证伪的方向（不要再走）

### 3.1 装饰器保留原签名（0.500 判负）

宽/窄两版都试过，**628 语料默认口径 500 → 496**：4 个文件分别是 `@types.coroutine`（生成器变 awaitable）、
`@singledispatch`（返回带 `.register` 的包装）、`@contextmanager`（生成器变上下文管理器）。「装饰器不改变
签名」在本项目语料里不成立；安全落地必须先给已知装饰器建模返回类型（见 [decorator-modeling-design.md](decorator-modeling-design.md)），
完整取证见 §8.3。

### 3.2 unknown 收敛：已证伪的假设（0.713–0.723）

| 方向 | 证伪方式 | 结论 |
|---|---|---|
| 形参无注解是 unknown 主因 | 0.716 读 `lexer.py` 第一行：`tokenize(src: str, ...)` 本来有注解 | 假设不成立 |
| while 循环 join 污染 / str 下标推断差 / 模块级全局循环（`for k in KW`） | 0.716/0.717 最小复现 | 全为零 unknown |
| 统计是重查轮中间态 | 0.717 `round-boundary` 标记实测 | 每单元只跑一轮，21 处是真 unknown |
| 让具体类型穿过 if 合并（`restore_types` 放过 unknown） | 0.720：interp2 局部 unknown 21→0，但运行期崩、套件 600/602 | 回退；根因是槽的存储表示不能变 |
| A/B/C 定值分析接线（含把 unknown 占位算未定值） | 0.722：套件 600/602、600/602、598/602 全不达标 | 全回退；`read_ty` 分离是后续设计，但 0.723 判定它修的是非问题 |

### 3.3 其它与前端相关的判负

- `typing.Sequence`/`Iterable` → 函数体内 `list[T]`（0.506）：类型层全绿但降级层跟着变，
  `sum_iter({6,7})` 输出 `0 0`（CPython `13 6`）——静默错值，比 unknown 更糟。见 §8.7。
- `unknown` 下标编译期禁掉（0.498）：全仓 195 处（193 读/2 写，36 文件）会编不过，改为运行期分派，
  见 [frontend-fixes.md](frontend-fixes.md) §3。
- 条件导入 / `globals().update()`（4 个文件，§6 第 7 项）；默认参数在 `def` 点求值（6 个文件，§6 第 6 项）。

## 4. 为什么是「大批」：传染 + 无边界

- **传染**：unknown 参与任何运算/调用/下标后仍是 unknown；函数返回 unknown → 调用方全 unknown。
  少数源头即可污染整条调用链，所以数量级远大于「真的推不出来」的点。
- **无边界**：`isinstance`/`T|None` 窄化只在 0.499/0.501/0.679/0.680 覆盖了用户类与内置类型的一层；
  unknown 接收者上取成员/下标仍**全放行**（`unknown.nope()`、`unknown[0]` 都不报错；0.498 起下标只是
  改成运行期分派，静态仍不报）。污染扩散时**一声不响**——这是它比「报错」更危险的地方。

## 5. 代价

**性能**（0.497 页位图之后的 pprint perf 分布，**历史实测**——之后 RC 头/GC/优化都有变动，未重测）：

| 项 | 占比 |
|---|---|
| `rc_index_has`（是不是堆对象的探测） | 11.5% |
| `pa_rc_dec_slow` | 5.6% |
| `rc_alloc_core` | 4.4% |
| `rc_index_del` | 3.7% |
| **合计内存管理簿记** | **≈25%**（页位图之前是 44%） |

每操作成本（同一轮历史数据）：`list[int]`（已知类型）约 **25 ns**/次；`list`（unknown 元素，装箱 + RC + 索引）约 **65–75 ns**/次。

**正确性**（历史上表现为「静默错」而不是「报错」；下列各项的现状已按 CHANGELOG 更新）：
- `unknown` 下标按机器语义解码 → 段错误或垃圾值：0.498 改运行期分派（`pa_any_index`），0.516 补
  `pa_any_setindex/delindex`；剩余缺口是大整数下标（仍段错误）与 bytes 无运行期标签。
- `Fraction + 0.5`（0.487）判负：`isinstance` 无法区分未装箱 double 与 int/big，运行期把 double 位模式
  当 BigInt 指针读、每次结果不同——已回退。
- 多继承非首基类的方法体字段偏移：0.507/0.508 的 adjustor thunk 与 0.651 的 `mi_block_offset` 修掉了
  直调/虚调/显式基类调用的偏移错误；默认护栏仍拒两状态基类（CHANGELOG 0.508/0.651）。
- `T | None` 未判空即用：0.499 起有窄化 + 编译期诊断，0.679 修 `assert` 泄漏——现在会**报错**，而不是运行时崩。

## 6. 修法清单（按性价比，标状态）

| # | 修法 | 状态（0.72x） | 误杀/风险 |
|---|---|---|---|
| 1 | 补齐原生/库接口表 | **已做**：0.500 补 36 项（missing 130→94）；0.502 修 `--imports` UAF（155→164）；0.511–0.517 再补 sys/re/operator/random/json 共 12 项；0.518 又补 fd/stat/sys 常量一批。剩余量未重新汇总（旧稿 0.517 口径 85 项，分类见 §8.5） | 零 |
| 2 | 装饰器保留原签名 | **判负**（0.500：628 口径 500→496）；后续只对 `@contextmanager` 按名字文本建模（0.540），其余未知装饰器仍 unknown；设计见 [decorator-modeling-design.md](decorator-modeling-design.md) | — |
| 3 | `except as e` 给异常类型 | **已做**（0.500，含 `except (A, B)` 分支同型）；成员访问**不收紧**（CPython 允许给异常实例挂属性，见 §8.4） | 零 |
| 4 | `typing.Sequence/Iterable` 映射 | **判负**（0.506）：函数体内 `list[T]` 会改变降级层容器快速路径，`sum_iter({6,7})` 输出 `0 0`（CPython `13 6`），静默错值 | — |
| 5 | `isinstance` 窄化 | **已做**：0.501 用户类，0.680 内置类型；0.679 修 `assert` 窄化泄漏出块 | 低 |
| 6 | 默认参数在 `def` 点求值（6 个文件） | 判负（要新机制） | — |
| 7 | 条件导入 / `globals().update()`（4 个文件） | 判负（动态语义） | — |
| 8 | `unknown` 下标 | **运行期分派已做**（0.498 `pa_any_index`；0.516 `pa_any_setindex/delindex`）；编译期禁掉判负（195 处，见 §3.3） | — |
| 9 | `unknown` 大整数下标 / `bytes` 标签 | 未做，待 P2 标签默认开 | — |
| 10 | **泛型函数在分别编译下拿到实参类型**（当前主推） | 未做；0.719–0.722 的替代路径全部回退，0.725 模块内填洞不生效；排查入口见 [unknown-convergence.md](unknown-convergence.md) §8 | 推断放宽，错判会**静默错值**——必须 difftest + 套件兜底 |
| 11 | bound method 当值（§8.8） | 未做；`check` 过、`build` 报「attribute access is only supported as a method call」；B1-min 判负（接收者在调用点重放会静默错值） | — |

## 7. 相关文档

- unknown 收敛的结论版台账与下一步：[unknown-convergence.md](unknown-convergence.md)；
  排查全过程：[unknown-convergence-plan.md](unknown-convergence-plan.md)
- unknown 的运行期语义与剩余缺口：[unknown-semantics-audit.md](unknown-semantics-audit.md)
- 基线采集、`--imports` 决策与 628 口径失败簇旧表：[compatibility.md](compatibility.md)「三、验证手段」→「前端鲁棒性基线」
- 0.498 那一轮的完整记录与判负证据：[frontend-fixes.md](frontend-fixes.md)
- 装饰器建模（待做）：[decorator-modeling-design.md](decorator-modeling-design.md)
- 表示层与 `unknown` 的机器语义：[numeric-types-design.md](numeric-types-design.md)
- 路线图条目 3.8（类体方法别名，已修）、3.11（窄化跟进，见 [type-narrowing.md](type-narrowing.md)）

## 8. 历史落地记录：分支 fe2（0.500 起）——补表 / 装饰器签名 / except 绑定

> 以下为 0.499–0.536 期间的取证与判负记录，保留作证据；**当前结论已并入 §1–§6**。
> 本节数字都按当时的 628/626 口径标注，不要和 §0 的 2026-11-27 实测混比。

### 8.1 取证方法与一个口径修正（0.500）

探针：对每个成员生成 `import M; x = M.member; x.nope()`，跑 `check --imports`。
命中 `'T' object has no method 'nope'` = 类型已知；`module 'M' has no attribute`
= 表里没有；无报错 = unknown。**必须在 `--imports` 模式下量**：默认 `check` 单文件
不加载模块接口（`stmt_import` 里 `module_lookup_ == nullptr` 时直接 declare unknown），
此时**所有**模块成员都是 unknown —— 0.499 那一版的「unknown 来源」表把这一点混进了「接口表缺失」，
例如 `json.dumps` / `sys.argv[0]` 在 `--imports` 下本来就是 `str`，0.500 实测确认：

| 表达式 | 0.499 记录 | 0.500 实测（`--imports`） |
|---|---|---|
| `json.dumps({...})` | unknown | **str**（已建模） |
| `json.loads(s, sample)` | unknown | 动态：按 sample 的类型（保留，见 §8.5 末尾） |
| `sys.argv[0]` | unknown | **str**（已建模） |
| `@deco def g()->int` 的 `g()` | unknown | unknown（0.500 **判负**：保留签名在 628 语料上 500→496，见 §8.3） |
| `except ValueError as e` 的 `e` | unknown | **ValueError**（本来就有类型；「unknown」是**成员访问宽松**造成的观感，见 §8.4） |

审计范围：16 个原生模块 358 个成员（sys/os/os.path/time/json/math/random/re/
collections/pathlib/datetime/subprocess/functools/operator/itertools/asyncio）。
改前 **missing 130 / unknown 27**（`os.path` 的 24 个是探针写法的假阳性：
`import os.path` 后取 `os.path.join` 不算模块成员；正确写法见 §8.2 末尾）。

### 8.2 补表：常数 / 运行期函数 / `itertools.batched`（0.500）

只补能确定类型、且**运行期真的有值/实现**的成员（补类型但不实现 = 静默 0/None，
禁止）：

- **常量（编译期字面量，`stdlib/sigs/*.pysig`）**：
  sys `platform`/`version`/`byteorder`/`maxunicode`/`hexversion`/`api_version`/
  `dont_write_bytecode`；os `name`/`curdir`/`pardir`/`altsep`/`pathsep`/`extsep`/
  `devnull`；re `A`/`ASCII`/`U`/`UNICODE`/`NOFLAG`；datetime `MINYEAR`/`MAXYEAR`。
  值按目标平台（Linux x86-64）与项目对标的 CPython 3.14.4 固定（`python3` 实测核对）。
  `sys.version_info` 是五元组，pysig 常量语法只收标量，走 `builtin_value` 里
  的 `MakeTuple`（(3, 14, 4, "final", 0)）。
- **运行期函数（新 RtFn + C 实现 + pysig）**：os `getuid`/`geteuid`/`getppid`/
  `urandom`/`strerror`/`replace`（复用 rename 符号）；time `time_ns`/`monotonic_ns`/
  `perf_counter_ns`/`process_time`；random `randbytes`（与 CPython 同一字消耗，
  同种子逐字节一致）；sys `intern`；re `purge`（no-op，语义等价）。
- **stdlib 源**：`itertools.batched`（eager list 版本，元素按 CPython 口径是 tuple），
  与其它 itertools 扩展函数同一模型。

改后：**missing 130 → 97，unknown 27 → 28**（`os.altsep` 是 None，探针对 None 接收者
天然放行 —— 不是 unknown）。

注意：CHANGELOG 0.500 的正式记录是 **missing 130 → 94**（补 36 项）；本节的 97 是当时另一套计数，
差 3 未复核，引用余量时以 CHANGELOG 与 `--imports` 重测为准。

`os.path` 用正确写法复核全部已知：
`from os import path as osp; x = osp.join; x.nope()` → `'func(...) -> str' object has
no method 'nope'`。

### 8.3 装饰器保留原签名 —— 判负（0.500）

试过的两个版本（都在 `typecheck/func.cpp` 的装饰器链里）：

1. **宽版本**：装饰器是未知 callable、或返回未标注包装函数时，沿用被装饰函数自己的
   签名（参数 + 返回类型）；能静态看出具体返回类型时仍按它替换。
2. **窄版本**：只对未知 callable 保留。

两个版本在 **628 文件语料上都 500 → 496**，回归文件与根因：

| 文件 | 报错 | 根因 |
|---|---|---|
| `asyncio/tasks.py` | `'generator[None]' object is not awaitable`（`await __sleep0()`） | `@types.coroutine` 把生成器函数变成 awaitable |
| `importlib/resources/_common.py` | `'func(...) -> unknown' object has no method 'register'` | `@singledispatch` 的装饰结果带 `.register`，不是原函数 |
| `pkgutil.py` | 同上（`iter_importer_modules.register`） | 同上 |
| `test/support/import_helper.py` | `'generator' object has no method '__enter__'` | `@contextmanager` 把生成器函数变成上下文管理器 |

结论：**「装饰器不改变签名」这个前提在本项目的语料里不成立**。标准库/用户代码里
`contextmanager`、`types.coroutine`、`singledispatch`、`functools.cached_property`
一类装饰器**确实**改变签名或返回类型；保留原签名 = 把「全部放行（unknown）」变成
「按一个不成立的前提检查」，必然新增拒绝，触红线。

**要做什么才能安全落地**：给每个已知装饰器建模返回类型（`contextmanager` 的返回
是 `_GeneratorContextManager`，`singledispatch` 返回带 `register` 的包装对象，
`types.coroutine` 返回 awaitable…），即 §6 清单第 1 项（补表）在装饰器上的延伸；
未知装饰器只能继续 unknown。代价：每个装饰器一条规则 + 类型系统里要有对应的
class/可调用模型；收益是「被装饰函数仍有类型」，但不是零误杀，需要逐条语料验证。

现状（master 行为）保留：装饰后的符号是 unknown；`@lru_cache` 仍是恒等。


### 8.4 `except E as e`：本来就绑定了 E

复核：`except ValueError as e` 的 `e` 静态类型是 `Exception[ValueError]`（富异常类是
真实例），所以 `need_int(e)` 会报 `got 'ValueError'`（`tests/strict/
except_e_is_exception_type.py`）；富异常类的方法面**已经**是严格的
（`e.bogus()` 报 `'MyErr' object has no method 'bogus'`）；`e.args` / `str(e)` 可用
（内置异常的 args 是 `tuple[str]`）。0.499 观察到的「e 是 unknown」来自**成员访问
宽松**：`call_method.cpp` 对 `TyKind::Exception` 的方法调用一律放行成 unknown。
**不收紧**（负结论）：CPython 允许给异常实例挂任意属性（`e.user_id = 1` 是常见写法），
把内置异常值的成员表做成封闭集会拒绝合法代码 —— 与「不许新增拒绝」红线冲突。

0.500 只补了 `except (A, B) as e` 的类型解析：所有分支解析成同一个类型时用那个类型
（含富异常类），否则退到 `Exception` 基类（多类型的方法面是交集，静态上不硬造 union）。


### 8.5 仍然缺的（旧稿 0.517 口径；没有运行期实现，补类型会变成静默 0/None，所以不补）

原表 97 项（旧稿口径；CHANGELOG 0.500 记为 94），**0.511–0.517 已补 12 项**（`sys.getrecursionlimit/setrecursionlimit`、`re.subn`、
`operator.index/length_hint/setitem/delitem`、`random.normalvariate/betavariate` 等六个分布、`json.dump/load`）。
0.518 又落了一批 fd/stat/sys 常量，**之后没有重新汇总**，所以「剩 85 项」是旧稿口径、不是现状。下表状态已按 CHANGELOG 0.518 更新。

| 类 | 例子 | 要动什么 | 状态 |
|---|---|---|---|
| 文件描述符/系统调用 | os `open`/`read`/`write`/`lseek`/`dup`/`fdopen`/`waitpid`/`kill`/`times`/`getloadavg`/`scandir`/`popen`、`O_*` 常量 | 新运行期面（fd 抽象） | **部分已落地（0.518：open/read/write/lseek/dup/fdopen + 8 个 `O_*`）；其余未在 CHANGELOG 找到落地记录** |
| 结构性返回值 | os `stat`/`lstat`/`uname`；time `struct_time`/`strptime` | 新 struct/namedtuple 模型 | **部分已落地（0.518：`os.stat`/`lstat`）；`os.uname`、`time.struct_time`/`strptime` 未做** |
| 解释器身份 | sys `prefix`/`path`/`implementation`/`flags`/`float_info`/`modules`（`getsizeof` 已判负、`getrecursionlimit` 已做） | 运行期需要「解释器」概念 | **部分已落地（0.518：`prefix`/`exec_prefix`/`path`）；`implementation`/`flags`/`float_info`/`modules` 未做** |
| 惰性对象 | itertools `count`/`cycle`；`chain.from_iterable` | 本项目 itertools 是 eager list 模型 | 未做 |
| 类/异常对象 | collections `namedtuple`/`ChainMap`/`UserDict`；pathlib `PurePath`；datetime `time`/`timezone`/`UTC`；re `error`；asyncio `Timeout` | 运行期类工厂 | 未做 |
| 子进程面 | subprocess `call`/`check_call`/`check_output`/`getoutput`/异常类 | 运行期子进程协议 | 未做 |
| 其它 | operator `methodcaller`；functools `total_ordering`/`singledispatch`；sys trace 钩子 | 各自的小实现，收益低（`methodcaller`/`total_ordering` 已判负） | 未做 |

`json.dumps` 是 `str`；`json.loads` 保持「按 sample 推断」（`json.loads(text, sample)` 的 sample 决定返回类型）。
`os.environ` 是只读快照 `dict[str,str]`，写入在降级层显式报错（既有行为）。

### 8.6 语料实测（分支 fe2 验收口径，改前 / 改后）

| 语料 | 口径 | 改前 | 改后 | 回归 |
|---|---|---|---|---|
| CPython 3.14.4 标准库 626 文件 | `check --syntax` | 621 | 621 | — |
| 同上 | `check`（默认） | 495/626 | **499/626** | 0 新拒绝（`tools/frontend_baseline.sh` 口径） |
| 本仓库 907 个 `.py`（不含 build/） | `check`（默认） | 780 | **789** | 0 |

上表是分支 fe2 整个开发期间的验收记录：改前 495/626 与 0.499 的记录一致，改后 499/626 与 0.518 的
记录一致（本仓库 780→789 同 0.505→0.517 的测量，文件数也从 898 个涨到 907 个）。所以改前/改后
**不是同一基线的前后对比**，不能当作「补表带来 +4」的证据。该轮补表自身的结论是 CHANGELOG 0.500 的 628 口径
**500/623 → 500/623**（零回归、零新增通过，补表只影响 `--imports`/build 模式，默认 `check`
不解析模块成员）。

### 8.7 0.506 复测：装饰器建模 / 协议标注 / 可变参数

**可变参数（已满足，无改动）**：`types` 显示未标注的是 `func(*unknown)`、标注的是 `func(*int)`，
函数体里 `*a` 声明为 `tuple[元素, ...]`（`len(a)`、`a[0]` 有边界），`**kw` 声明为
`dict[str, 元素]`。三条要求都已成立。

**协议标注（判负，已回退）**：试过「签名保持 unknown（任何可迭代实参都放行）+ 函数体参数按
`list[T]` 声明（`for x in seq` / `seq[i]` 拿到 T）」。类型检查层是成功的（`s: str = v` 会报
`annotated as 'str' but assigned 'int'`），但**降级层跟着变了**：`sum_iter({6, 7})` 与生成器
实参走 list 快速路径，实测输出 `0 0`（CPython `13 6`）——静默错值，比 unknown 更糟。
结论：函数体内参数类型不是纯类型检查层的量，它会改变 IR/降级。要做需要独立的「协议类型」
（typecheck 侧有元素类型、lowering 侧按 unknown 处理），或只给 `for`/下标提供元素类型而不改
容器表示。已在 0.506 回退，接口/语料均无改动。

**装饰器建模（未做）**：0.505 上这 4 个文件（`asyncio/tasks.py`、`importlib/resources/_common.py`、
`pkgutil.py`、`test/support/import_helper.py`）`check` **已经全部通过** —— 未知装饰器 → 符号
unknown，全程放宽。0.500 的判负结论仍成立（保留签名会误杀 `@contextmanager`/`@singledispatch`/
`@types.coroutine`）。要真正建模需要三个合成包装类：CM（`__enter__` 返回原生成器的 yield 类型、
`__exit__`）、singledispatch 包装（`register` + `__call__`）、`types.coroutine`（awaitable），0.506 时没有落地；后续只按名字文本建模了 `@contextmanager`（0.540）。

### 8.8 方法引用（bound method）——check 过、build 报错

```python
xs: list[float] = [1.0]
push = xs.append        # check ok
push(2.0)               # build: error: attribute access is only supported as a method call
```

- 现状：把方法引用存进变量/容器在 `check` 阶段放行，`build` 阶段被拒——两个口径不一致；
- 为什么没在 check 拦截：实测拦截会让 628 口径从 **499 掉到 484**（15 个文件真的这么写），
  属于不可接受的新增拒绝；
- 正确修法：降级支持 bound method 值（`(recv, slot)` 二元组 + 调用点拆包），不是一轮能安全做完的；
- 规避写法：直接 `xs.append(2.0)`。

**B1-min 实验结论（分支 `.wt/b1min` `9856751`，未合并）**：用「AST 指针 + 调用点重放」实现了
「局部变量 + 直接调用」，`push = xs.append; push(2.0)` 可编译且对拍正确，但**接收者在调用点求值**，
于是

```python
push = xs.append
xs = ys
push(2.0)      # CPython 改 xs；重放改 ys —— 静默错值
```

属于不可接受的静默分歧，未合并。628 口径收益为零（499 → 499，那 15 个文件都超出「局部变量 + 直接调用」）。
正确做法：绑定点把接收者**求值一次并存进隐藏槽**，调用点用槽里的值；这样不新增堆对象种类、
只多一个槽，工作量中等（要给 `lower_method_call` 一个「接收者来自槽」的入口，不能靠 `type_of` 反查）。

### 8.9 跨模块调用被装饰方法（0.536 前后）

- **0.535 及以前**：段错误（接口丢了 `decorated` 标记，导入方按普通方法走 vtable 空槽）；
- **0.536 起**：check 阶段报 `decorated method 'add' of imported class 'Calc' is not available across modules`；
- 同模块内装饰方法一直正常；
- 未做：跨模块**支持**它（需要把类属性里的闭包值跨模块导出，属于接口格式的第二类扩展，暂不做）；
- 另：函数值不能挂属性（`wrapper.calls = get_calls`）：check 过、build 报 `unsupported assignment target`，
  函数值是纯编译期实体；用闭包 cell 或模块级 dict 替代。
