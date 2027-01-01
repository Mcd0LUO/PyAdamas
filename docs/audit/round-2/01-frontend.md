# 01 frontend（第二轮）

- 审计日期：2027-01-01
- 基线：`HEAD = 8aecaa18`，并检查工作树；`src/frontend/` 无未提交修改（`git status --short -- src/frontend` 为空）
- 范围：`src/frontend/` 全部 10 个文件（`atom.py`、`lexer.py`、`parse.py`、`parser.py`、`parser_main.py`、`parser_methods2.py`、`desugar.py`、`desugar_dataclass.py`、`class_desugar.py`、`frontend.py`）
- 方式：`git log/diff`、当前磁盘代码逐点核对、宿主 CPython 3.13.16/3.14.11 行为对照；另以只读方式在内存中拼接当前 parser/desugar 分片执行最小 AST 探针。未构建、未运行 gate/`--merge`/编译产物、未修改源码或测试、未提交。

## 覆盖范围

### 第一轮之后的 frontend 改动

`5d4bc06f..HEAD` 中 frontend 由 3 个提交触及：`9aa509dd`、`fe838042`、`c5901edb`。统计为 8 个文件、`+265/-30`：

| 文件 | 主要变化 |
|---|---|
| `atom.py` | 新增 `comp_iter/nest_depth` 状态；with 复杂目标写入 sentinel；推导式 iter 中海象给出专用错误 |
| `class_desugar.py` | 类体注解赋值也可转 lambda；生成器海象目标提升为 `Nonlocal/Global` 并补未知类型注解；新增递归辅助函数 |
| `desugar_dataclass.py` | dataclass 装饰器参数解析与拒绝；`field()` 选项 fail-closed；字段别名收集/使用/删除统一为本地绑定；`__post_init__` 调用；dc0 影子名处理 |
| `lexer.py` | 字符串前缀白名单（含 PEP 750 的 `t/tr/rt`） |
| `parse.py` | 同步新增两个 parser 状态字段 |
| `parser.py` | bytes 八进制越界报错；字符串前缀白名单；EOF 行继续保护 |
| `parser_main.py` | 捕获 `RecursionError` |
| `parser_methods2.py` | 星号/位置参数/括号/容器/下标/推导式 iter 的海象上下文；原子嵌套计数 |

`desugar.py`、`frontend.py` 本身在该区间没有提交改动。

### 本轮脚本

均位于 `docs/audit/round-2/scripts/01-frontend/`：

- `cpython_edge_probe.py`：CPython 3.13/3.14 前缀、bytes 转义、海象、类体推导式、嵌套推导式作用域、EOF、嵌套深度、dataclass 语义对照；输出保存为 `probe-output-313.txt`、`probe-output-314.txt`。
- `run_parser_shards.py`：按当前实际文件名和 `src/shared/compare.py`、`src/shared/number.py` 在内存中执行词法/语法分片，不生成可执行文件；输出 `parser-probe-output.txt`。
- `run_desugar_shards.py`：继续加载 `desugar.py`、`class_desugar.py`、`desugar_dataclass.py`，检查生成器海象作用域、dataclass 别名导入和 `__post_init__` AST；输出 `desugar-probe-output.txt`。

这些脚本只使用宿主 CPython 与只读源码文本；没有 import 或运行 PyAdamas 编译产物。

## 第一轮发现复核

第一轮本分区正式发现为 **P0=0、P1=0、P2=10**。另在第一轮备注中记录了 with 目标、编码声明、AST dump 路径、manifest 文件名漂移、浮点文本精度等跨模块线索；其中 with 目标在其他分区 P1 修复中一并处理，本轮在表后更新。

| 编号 | 第一轮级别 | 标题 | 第二轮状态 | 现行证据（file:line） | 验证方式 | 备注 |
|---|---|---|---|---|---|---|
| F1 | P2 | 生成器表达式海象目标未提升外层作用域 | **部分修复** | `class_desugar.py:838-868` 收集 `elt/if` 中的海象名并生成 `Nonlocal/Global`；`class_desugar.py:947-998` 为未知注解、目标收集和全局声明递归辅助；类体赋值提前返回仍在 `class_desugar.py:356-358,386-388` | 静态 + 内存 AST 探针 | 普通函数生成器已生成 `Nonlocal y` 与外层 `AnnAssign y: object`；嵌套生成器中，`Nonlocal y` 位于内层合成函数、`AnnAssign` 位于外层合成生成函数，结构与 CPython 嵌套作用域一致（宿主实测外层函数 `y=-1`）。但类体推导式仍不进入该提升逻辑，且 lower/cell 与延迟执行未构建验证。详见新发现 N1。 |
| F2 | P2 | 星号实参和推导式 iter 中括号海象被错误接受 | **已修复** | `parser_methods2.py:80-83`（`*` 分支置 `walrus_ok=0`）、`:115-121`（普通实参仅在非推导式 iter 时允许）、`:289-293,324-328,355-359,788-791`（括号/容器/下标在 `comp_iter>0` 时禁止）、`:445-448`（每个 `for` 的 iter 期间置 `comp_iter`）；专用报错在 `atom.py:873-877` | 内存 parser 探针 + CPython 3.13/3.14 | `f(*x := [1])`、`[z for z in (y := [1])]`、嵌套 `for` 的括号 iter 均被拒；`f(*(x := [1]))`、推导式 `if` 中海象仍接受。回归：`tests/fail/walrus_starred_call.py`、`tests/fail/walrus_comprehension_iterable.py`。 |
| F3 | P2 | `field/asdict` 别名导入可能被误删、别名调用无法识别 | **部分修复** | 本地别名收集 `desugar_dataclass.py:488-499`；使用扫描按 `DC0_FROM_FIELD/ASDICT` 的本地名 `:503-520`；`field` 调用识别 `:144-154`；`asdict` 属性/裸名识别 `:551-559`；影子名检查 `:539-549,818-829`；导入删除保留 `labels/imp_names` 对应关系 `:843-869`；dc0 字段展开前的影子/选项保护 `:720-722` | 内存 AST 探针 + 静态 | 实际 `dc=0` 路径中，`from ... import field as f, asdict as ad` 经展开和重写后，`field/asdict` 导入被删除而 `dataclass` 保留；`f(default=3)` 被正确转换。回归：`tests/run/dataclass_post_init_alias.py`。残留：`dc=1` AST 模式也调用 `dc0_collect_imports` 并把 `f` 识别为 `field`，但没有 dc0 的影子名保护，见 N3。 |
| F4 | P2 | `dc=1` 忽略 `init/repr/eq` 等 dataclass 装饰器参数 | **已修复（dc=1 AST 路径）** | `desugar_dataclass.py:231-257` 解析关键字、拒绝位置参数/未知选项/非布尔常量；`:289-294` 将 `init=False/repr=False/eq=False` 转成“不生成”标记；`:317-341,343-371` 按标记生成 `__init__/__repr__/__eq__`；不支持的字段选项在 `:168-178,302-303` 拒绝 | 静态 + 既有回归 | 实际编译走 `dc=0`，而类型检查仍对 `init=False/repr=False/eq=False/order/kw_only/slots/unsafe_hash` 等显式 fail-closed：`src/typecheck/main.py:729-736`；字段级 `compare/repr` 等在 `src/typecheck/main.py:809-818` 与 `src/lower/inherit.py:158-178` 拒绝。因此端到端仍不是 CPython 全语义支持，但不会再静默生成错误方法。字段选项回归：`tests/fail/dataclass_field_compare_unsupported.py`、`tests/fail/dataclass_field_repr_unsupported.py`。 |
| F5 | P2 | `frozen=True` 被降级，前端无不可变检查 | **仍存在（已声明的语言缺口）** | `desugar_dataclass.py:404-409` 注释明确不强制；dc0 装饰器仅接受 `frozen` 关键字 `:591-600`，随后把带参装饰器替换成裸 `dataclass`（`dc0_expand_class` 中 `st.dec_exprs=[]` 附近，约 `:758-763`）；类型检查只校验布尔字面量：`src/typecheck/main.py:734-736`。当前 frontend/lower 检索不到 `FrozenInstanceError` 或 `__setattr__` 冻结实现 | CPython 探针 + 静态 | 宿主 3.13/3.14 对 `C(1).x=2` 抛 `FrozenInstanceError`。PyAdamas 测试 `tests/run/dataclass_v3_frozen_const.py:1-4,22-27` 明确写明 “immutability is not statically enforced”，且只测试读取和可变字段 `tags.append`，未测试冻结字段赋值。属已接受缺口，但用户可见行为仍与 CPython 不同；未做编译运行验证。 |
| F6 | P2 | bytes 八进制越界未检查；bytes 中 `\u` 告警/报错策略不一致 | **部分修复（八进制已改为硬错误；`\u` 分歧仍在）** | parser 八进制检查 `parser.py:278-289`，其中 bytes 越界在 `:285-288`；独立 lexer 已有检查 `lexer.py:877-878`。bytes 中 `\u/\U` 仍在 `parser.py:268-271` 直接 `raise ValueError('invalid escape in bytes')` | 内存 parser 探针 + CPython 3.13/3.14 | `b'\777'` 现在被 PyAdamas 拒绝，回归 `tests/fail/bytes_octal_escape_range.py`；但宿主 CPython 3.13/3.14 仍只发 `SyntaxWarning` 并得到 `b'\xff'`，3.14 警告称未来会不工作。`b'\u00e9'` 同样是 CPython 警告后保留反斜杠文本，而 PyAdamas 硬错误。内部词法器一致性提高，但目标版本兼容策略仍需明确；未验证下游 bytes 编码副作用。 |
| F7 | P2 | 字符串前缀组合未校验，`fb/fu` 等被当合法 f-string | **已修复** | 真实词法器白名单 `parser.py:783-787`；canonical 词法器白名单 `lexer.py:467-471`；`scan_string` 语义分支 `parser.py:721-759` | 内存 parser 探针 + CPython 3.13/3.14 | `fb/fu/bf/bu/uf/ur/ru` 以及 `tf/ft/bt/tb/ut/tu/frt/rft` 均被拒；`r/u/b/f/t`、`br/rb/fr/rf/tr/rt` 接受。3.14 的 `t` 是 PEP 750 模板字符串前缀，白名单与宿主一致；`tf/ft` 在 3.14 也明确为非法组合。回归 `tests/fail/invalid_string_prefix.py`。 |
| F8 | P2 | EOF 行继续符导致 `TypeError`，CLI 捕获面不足 | **部分修复** | EOF/CR 后检查 `parser.py:996-1003`；parser CLI 捕获 `RecursionError`：`parser_main.py:187-198`。`frontend.py:16-24` 仍只捕获 `ValueError/IndexError` | 内存 parser 探针 + 静态 | 无换行的末尾 `\` 或 `\r` 现在得到 `ValueError`；`x = 1 + \` 后有 LF 且文件结束时，当前报 `unexpected token NEWLINE` 而非 EOF 文案，但仍是干净的 `ValueError`。独立 `lexer.py` 的原始/转义字符串扫描在 `lexer.py:627-632,657-662` 对末尾 `\` 走 `at_end()` 分支，不抛 `TypeError`，但会接受该畸形输入，两套词法器仍有行为差异。`frontend.py` 的 `RecursionError` 缺口见 N2。回归 `tests/fail/line_continuation_eof.py`。 |
| F9 | P2 | 递归深度保护仅覆盖二元链，嵌套括号/调用等可能栈溢出 | **部分修复** | 新增语句原子计数：`atom.py:90-96`；原子入口计数：`parser_methods2.py:159-164`；字段定义 `parse.py:12-13` 与 `atom.py:11-15`。旧二元链守卫仍在 `atom.py:1186-1190`（阈值 800）。parser CLI 捕获 `RecursionError`：`parser_main.py:196-198` | 内存 parser 探针（宿主 CPython 默认递归限制） | 探针在约 198 层嵌套括号/调用时先触发宿主 `RecursionError`，未到达 `nest_depth > 200` 的 `ValueError`；原因是每层 parser 递归包含多个 Python 函数帧，200 个语法节点的实际帧深度超过默认 recursion limit。CPython 3.13/3.14 的 C parser 可接受 200 层，约 250 层报 “too many nested parentheses”。原生自举产物的栈行为未测；`frontend.py` 仍不捕获 `RecursionError`。详见 N2。 |
| F10 | P2（低置信） | 类体顶层赋值 RHS 不做表达式脱糖，嵌套 lambda/推导式可能残留 | **部分修复** | 类体语句先尝试 `class_body_lambda`：`class_desugar.py:159-164`；现在同时接受 `Assign/AnnAssign`：`class_desugar.py:190-216`。但 `desugar_assign/desugar_ann_assign` 在 `class_body=True` 时仍直接返回：`class_desugar.py:356-358,386-388`；零位置参数 lambda 仍在 `:201-206` 被跳过 | 内存 AST 探针 + 静态 | 新增覆盖“带注解的直接 lambda 类属性”。但 `x = [lambda: ...]`、`x = {k: (lambda: k)()}` 等嵌套 RHS，以及类体推导式/海象，仍不会在 frontend 完成通用表达式脱糖。内存探针中类体生成器保留 1 个 `NamedExpr`，没有 `Nonlocal/Global` 或生成函数；是否由 lower/类体专用路径处理，仍需编译运行确认。类体海象本身是 CPython 语法错误，见 N1。 |

### 第一轮备注和跨模块线索的当前状态

- **with 复杂目标**：`atom.py:316-324` 对非简单名 `as` 目标写入 `__pa_invalid_with_target__`；lower 在 `src/lower/with_stmt.py` 入口 fail-closed（其他分区报告记录为约 `:625-628`），回归 `tests/unsupported/with_complex_target.py`。这是第一轮 lower/controlflow 分区的 P1-04，frontend 侧已形成明确 sentinel 契约；但“简单名目标赋值本身在异常路径是否早于 `__exit__` 注册”仍以 lower 分区结论为准，本轮未运行验证。
- **dataclass `__post_init__`**：frontend dc1/dc0 均在合成 `__init__` 末尾追加调用：`desugar_dataclass.py:337-338,802-803`。实际 dc0 无 `default_factory` 时不合成 init，而由 lower 生成；lower 也扫描并追加 `__post_init__`：`src/lower/inherit.py:244-261`。两条路径按“是否已有 `__init__`”互斥，静态未见重复调用。回归 `tests/run/dataclass_post_init_alias.py`，但未实际执行。
- **编码/coding cookie**：`parser_main.py:147-149` 仍以默认编码 `open(path, 'r')` 打开；`lexer.py:150-151` 显式 UTF-8。未实现 coding cookie。
- **AST dump 输出**：`parser_main.py:168-177` 仍硬编码 `/dev/stdout` 并使用 latin-1。
- **浮点精度**：dc0 常量折叠仍使用 `.6g` 生成 head、`.17e` 保存 `ftext`：`desugar_dataclass.py:610-615`；parser 数值扫描的同类文本字段未在本区间改动。是否有下游按 head 解析浮点仍需 lower/typecheck 分区确认。
- **非 ASCII 标识符、`match/case`、`except*`**：frontend 本区间没有针对这些点的修复提交；仍维持第一轮的低置信状态，需要编译/类型检查/lower 联合验证。
- **manifest 文件名漂移**：`tools/selfhost_manifest.py:29-30` 仍列 `parser_parse.py`、`parser_atom.py`、`desugar_class.py`，而磁盘文件为 `parse.py`、`atom.py`、`class_desugar.py`。本轮内存拼接使用的是当前真实文件名；实际构建/自举入口是否另有重命名或独立生成流程，需工具链/构建分区确认。`frontend.py:3` 仍从 `parser` 导入 `parse_source/read_source/dump_module`，在 manifest 拼接的同一模块中可解析；独立直接运行仍依赖拼接方式。

## 第二轮新发现

### [P2] 类体推导式中的海象目标未被 parser 拒绝，frontend 也不提升作用域

- **位置**：
  - 解析器只在推导式最外层 `for` 的 iter 上设置 `comp_iter`，没有类作用域海象限制：`parser_methods2.py:434-453`、`atom.py:873-877`。
  - 类体赋值 RHS 的通用脱糖提前返回：`class_desugar.py:356-358,386-388`；因此 F1 的生成器作用域收集 `class_desugar.py:838-868` 不会覆盖类体属性中的推导式。
- **类别**：错误语法被接受 / 脱糖作用域缺失（兼容性）
- **证据**：
  - CPython 3.13.16 与 3.14.11 均拒绝：
    - `class C: g = (y := i for i in range(2))`
    - `class C: g = [(y := i) for i in range(2)]`
    - 错误为 `SyntaxError: assignment expression within a comprehension cannot be used in a class body`。
  - 当前内存 parser 探针输出 `[ACCEPT]`，并生成 `CLASSDEF(C)`；dc=0 脱糖后仍有 1 个 `NamedExpr`，且没有 `Nonlocal/Global` 或合成生成函数：
    ```text
    class-body gen walrus (dc=0)
    NamedExpr=1 Nonlocal=[] Global=[]
    AnnAssign=0 ... class=ClassDef(C) funcs=[]
    ```
- **触发场景**：把 CPython 明确禁止的类体推导式海象写法交给 PyAdamas；例如：
  ```python
  class C:
      items = [(x := v) for v in range(3)]
  ```
- **影响**：parser/AST 层接受非法语法。若 lower 对类体推导式有独立实现，可能在更深层报错；若直接复用函数作用域或类命名空间语义，可能产生与 CPython 不同的绑定/求值结果。本轮未构建，无法确认最终是 fail-closed 还是错误代码生成。
- **修复建议**：在 parser 获得类作用域上下文，或在类体脱糖前显式检测推导式元素/条件中的 `NamedExpr` 并抛出与 CPython 一致的语法错误；至少应在类型检查/lower 入口 fail-closed，而不是保留未处理节点。增加 `tests/fail/class_comprehension_walrus.py`。
- **置信度**：语法接受与 CPython 差异为**高**（宿主双版本实测 + 当前 parser 内存执行）；最终代码生成后果为**中/低**（缺 lower 与编译运行证据）。

### [P2] 新递归深度计数器按“语法节点”阈值 200，但宿主 CPython 在约 198 层时先触发 `RecursionError`，且独立 frontend CLI 未捕获

- **位置**：
  - `atom.py:90-96`、`parser_methods2.py:159-164` 分别对语句和原子计数，阈值均为 `nest_depth > 200`。
  - `parser_main.py:196-198` 捕获 `RecursionError`；`frontend.py:16-24` 只捕获 `ValueError/IndexError`。
  - 旧二元表达式链保护为 800：`atom.py:1186-1190`。
- **类别**：健壮性 / 资源耗尽与诊断一致性
- **证据**：
  - 内存 parser 对 `f(` 与括号嵌套从 50 到 250 分层测试；198 层已经输出 `[RECURSION] maximum recursion depth exceeded`，因此新增的 `ValueError('maximum nesting depth exceeded')` 不一定先于宿主递归限制触发。
  - 同一批输入在宿主 CPython 3.13/3.14 的 C parser 中，200 层仍接受，250 层才报 `too many nested parentheses`。这说明 200 是为 PyAdamas 多帧递归和原生栈选择的保守值，但“阈值安全”不能只按节点数判断；每一层语法嵌套还包含 `parse_primary/parse_atom/...` 等多个 Python 帧。
  - 实际编译驱动若使用 `frontend.py` 的入口，`RecursionError` 不会转成统一的前端诊断；`parser_main` CLI 已处理，但两个入口行为不一致。
- **触发场景**：深度嵌套的括号、调用、下标、容器、推导式或嵌套函数/类（例如生成式 fuzz 输入、超大自动生成 AST）。
- **影响**：CPython 自举/开发路径上可能以 traceback 退出；原生编译产物的真实栈阈值和崩溃行为未测量。正常源码通常远低于该深度，因此定 P2。
- **修复建议**：
  1. 用实际帧成本标定阈值（或同时使用 `sys.setrecursionlimit` 与节点计数），保证抛出自定义 `ValueError` 而不是宿主 `RecursionError`；
  2. 在 `frontend.py` 和实际 driver 的前端异常边界统一捕获 `RecursionError`，转换为带源码位置的编译错误；
  3. 增加约 150/200/250 层的回归用例，区分“可接受的深嵌套”和“明确拒绝”的目标策略。
- **置信度**：对当前宿主 CPython 路径为**高**（脚本实测）；对原生 C 运行时栈和实际 driver 捕获范围为**中/低**（未构建运行）。

### [P2] `dc=1` AST 展开把被本地函数遮蔽的 `field` 别名误当作 dataclass 字段描述符，可能删除调用副作用

- **位置**：
  - `dc_callee_name()` 只要本地名出现在 `DC0_FROM_FIELD` 中就返回 `'field'`：`desugar_dataclass.py:144-154`。
  - `dc=1` 现在也调用 `dc0_collect_imports(m)`：`desugar_dataclass.py:397-399`，但 `expand_dc_class()` 没有 dc0 的影子名检查。
  - dc0 实际编译路径有影子保护：`desugar_dataclass.py:824-829` 计算 `field_ok`，并在字段展开前返回：`:720-722`；未使用导入的删除也基于本地别名：`:843-869`。
- **类别**：AST 工具链 / 脱糖语义不等价（仅 `dc=1` 或 `frontend.py` AST dump 路径）
- **证据**：构造如下最小源码：
  ```python
  from dataclasses import dataclass, field as f

  def f(default):
      print("side effect")
      return default

  @dataclass
  class C:
      x: int = f(default=3)
  ```
  内存执行 `desugar_module(mod, dc=1)` 后，`C` 生成的 `__init__` 体出现普通 `Assign`，类属性中的 `f(default=3)` 已被默认值 `3` 替换；即原始 `f()` 调用（包括其副作用和自定义返回值逻辑）不再保留。dc0 对同一类影子名会把 `field_ok` 置 0，并在 `dc0_expand_class` 中放弃字段展开，保留原调用，随后由 lower 以非字面量默认值等路径拒绝或处理。
- **触发场景**：`from dataclasses import field as f` 后，在同一模块作用域用 `def f(...)`、赋值或导入其他同名对象遮蔽该别名；随后使用 `f(...)` 作为类属性。
- **影响**：`frontend.py` 默认 `dc=1` 的 AST dump、规范化对比或依赖该 AST 的离线工具可能把用户自定义函数调用错误改写成 dataclass 默认值；实际 `dc=0` 编译路径有更保守的失败关闭，但仍可能产生不直观的下游错误。该问题不影响无遮蔽的常见别名用法。
- **修复建议**：在 `dc=1` 的 `expand_dc_class`/`dc_callee_name` 判定中复用 `dc0_shadowed(m, local)`，或在收集阶段为每个导入别名记录“是否被非 import 语句绑定”；被遮蔽时不要把调用识别为 `field()`，也不要把默认值移入合成 `__init__`。补 `tests/run` 或 `tests/fail` 的别名遮蔽用例（按实际支持策略决定是保留调用还是明确拒绝）。
- **置信度**：**中高**。AST 改写路径由当前代码和内存探针直接确认；是否有其他 AST 后处理在 `dc=1` 下恢复原始调用、以及该模式是否被现有测试覆盖，未做完整构建验证。

## 仍存疑 / 无法验证

1. **未运行 PyAdamas 编译产物、gate、测试套件或原生二进制**。`walrus_genexpr_scope.py`、`dataclass_post_init_alias.py`、`dataclass_v3_frozen_const.py`、`with_complex_target.py` 等均只做了静态/前端 AST 核对，预期 stdout 未实际执行。
2. **生成器海象的 cell、闭包、延迟求值和 `Nonlocal/Global` lowering**：内存 AST 能证明 frontend 生成了声明和注解，但 `src/lower`、`src/typecheck`、IR 验证与运行时是否完整支持这些合成函数的自由变量，仍需构建和运行确认。
3. **frozen 数据类赋值、`__post_init__` 继承、`default_factory` 与 `__init__` 合成的运行时顺序**：静态看到 lower 与 frontend 两条 init 生成路径互斥且都追加 post-init，但没有运行结果。
4. **递归深度的原生栈阈值与实际 driver 异常边界**：只验证了宿主 CPython 3.13 的帧递归；未测量 C 运行时/自举二进制栈，也未完整检查 `src/driver/compiler.py` 对 `RecursionError` 的捕获。
5. **`dc=0` 对 `init=False/repr=False/eq=False` 的最终用户行为**：类型检查明确 fail-closed；尚未运行确认错误码、退出码和测试 harness 归类是否与预期一致。
6. **编码 cookie、非 UTF-8 源文件、`/dev/stdout` 在 Windows 原生 CLI 的行为、manifest 旧文件名是否仍参与实际自举**：均为第一轮已记录的工程/工具链线索，本轮未在构建约束下验证；需要工具链/驱动分区或真实 Windows 构建确认。
7. 第一轮关于 `match/case`、`except*`、非 ASCII 标识符、浮点 `ftext` 精度的跨模块疑点，本轮未发现 frontend 改动触及相关解析/数值路径，状态延续第一轮；是否错误编译仍需 typecheck/lower/运行时联合验证。

## 统计

- 第一轮 10 条 P2：**已修复 3、部分修复 6、仍存在 1、已变化 0、无法确认 0**。
- 第二轮新发现：**P0 = 0，P1 = 0，P2 = 3**（类体推导式海象、递归阈值/CLI 捕获、dc=1 别名影子误展开）。
