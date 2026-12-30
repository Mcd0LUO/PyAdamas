# 01 frontend（词法 / 语法 / 脱糖）

- 审计日期：2026-12-30
- 审计对象：`D:\code\py\PyAdamas\src\frontend\` 下 10 个文件，工作树当前磁盘内容
- 审计方式：逐文件通读 + 只读 CPython 3.13 小实验（临时文件仅放 `%TEMP%`，已清理）；未修改仓库任何文件，未运行构建

## 覆盖范围

完整通读（非抽样）：

- `lexer.py`（894 行，独立的 canonical token dump 词法器，自带 `main()`）
- `parser.py`（约 1019 行，真实编译器词法器 + `Tok/Node/Group/ArgRec`、数字扫描辅助、字符串/转义）
- `parse.py`（248 行，`Parser` 方法分发桩）
- `atom.py`（约 1180 行，语句/函数/类/try/with/匹配/表达式优先级等 `_Parser_*` 实现）
- `parser_methods2.py`（约 901 行，调用/下标/推导式/f-string/赋值目标）
- `parser_main.py`（约 198 行，`parse_source/read_source/dump_module` 与独立 CLI）
- `desugar.py`（约 818 行，AST 遍历、常量折叠、作用域收集、lambda/genexp/map/filter/slice 等）
- `class_desugar.py`（约 877 行，装饰器/类体/方法/lambda 与生成器脱糖）
- `desugar_dataclass.py`（790 行，`dc=1` 全量展开与 `dc=0` 精简展开）
- `frontend.py`（26 行，AST dump 入口）

为核实调用链与影响面，只读顺带查看（不属于 frontend 范围，仅用于确认“下游是否兜底”）：

- `src/shared/number.py`（数字字面量扫描/进制/前导零/下划线）
- `src/driver/compiler.py:1087`（实际编译以 `desugar_module(mod, 0, srcpath)` 调用）
- `src/typecheck/main.py:615-641`（dataclass 选项的显式报错）
- `src/tools/selfhost_manifest.py:28-30, 229-236, 359-403`（shard 拼接顺序）
- `src/lower/expr_gen.py`、`src/lower/expr_type.py`、`src/lower/assertions.py`、`src/typecheck/stmt.py`、`src/typecheck/methods.py`（确认 `NamedExpr` 下游有处理）

未覆盖：`lower/`、`typecheck/`、`runtime/`、`stdlib/` 的完整逻辑（仅按上述线索定点检索）。

## 发现

### [P2] 生成器表达式中的海象赋值未提升到外层作用域，可能被当作合成生成函数的局部变量

- **位置**：`src/frontend/class_desugar.py:746-819`（`desugar_genexpr`）；作用域收集见 `src/frontend/desugar.py:609`（`NamedExpr` 的 `target` 角色）、`class_desugar.py:421-425`（`desugar_funcdef` 的 `collect_scope_binds`）
- **类别**：静默错误 / 脱糖语义不等价（待 lower 联调最终确认）
- **证据**：生成器的元素表达式与条件被原样放进合成函数体，海象目标没有任何提升或 `nonlocal` 标记：

  ```python
  y: Node = mk_bin('Yield', [elt])          # elt 内可能含 (y := x)
  es: Node = mk_bin('ExprStmt', [y])
  body: list[Node] = [es]
  ...
  fr.groups = [mk_group('target:', [tgt]),
               mk_group('iter:', [itarg]),
               mk_group('body:', body)]    # y 的赋值物理上位于生成器函数内
  ```

  而 `NamedExpr` 被当作普通“目标名”参与作用域绑定收集（`desugar.py:609`）：

  ```python
  'NamedExpr': [fr_first('target', 1), fr_kids('expr', 1, 1)],
  ```

  对照 CPython（实测，Python 3.13.16）：

  ```python
  def f():
      g = (y := x for x in range(3))
      list(g)
      return y          # 输出 2
  ```

  PEP 572 规定推导式（含生成器表达式）元素/条件中的赋值目标绑定在**外层函数作用域**，推导式自身的迭代变量才是推导式局部；只有最外层迭代表达式在创建生成器时于外层求值。PyAdamas 对最外层 `iter` 做了外层求值（`class_desugar.py:761-775`），但 `elt`/`if` 中的 `NamedExpr` 仍随 `Yield` 落入合成函数。

- **触发场景**：`(y := x for x in seq)` 后在生成器外读取 `y`，或生成器内/外对 `y` 有不同绑定（闭包、`nonlocal` 等）。
- **影响**：若 lower/typecheck 按常规“嵌套函数内赋值即局部”处理，外层 `y` 可能保持未绑定（编译期类型/绑定报错）或读到错误槽位；生成器延迟执行时差异更明显。列表/集合/字典推导式在不含 lambda 时不生成函数（`desugar_expr` 仅在 `GEN_EXPR` 或含 lambda 的推导式上走该路径），不受此具体问题影响，但含 lambda 的列表推导也可能走“先转生成器函数”的同一机制。
- **修复建议**：脱糖时收集生成器 `elt/ifs` 中的 `NamedExpr` 目标，将其赋值提升（或为合成函数生成等价的外层 cell/`nonlocal` 契约），并保证迭代惰性与求值顺序不变；至少在无法提升时显式报错而非生成错误作用域。
- **置信度**：**中**。前端 AST 形态与 CPython 作用域规则的偏离是确定的；但 `src/lower/expr_gen.py`、`src/typecheck/stmt.py` 等下游确实存在 `NamedExpr` 处理，是否在闭包/cell 生成阶段做了跨函数提升，未在本分区完整验证。建议用编译产物运行上述最小用例确认；若 lower 已特殊提升则降级或关闭。

### [P2] 两处海象运算符的语法限制被放宽：星号实参未加括号、推导式迭代量加括号也允许

- **位置**：
  - `src/frontend/parser_methods2.py:79-84`（调用 `*args` 分支显式打开 `walrus_ok`）
  - `src/frontend/parser_methods2.py:418-432`（`parse_comp_for` 用 `parse_or()` 解析迭代量）配合 `src/frontend/parser_methods2.py:282-287`（`parse_paren` 进入括号时把 `walrus_ok` 置 1）
- **类别**：错误语法被接受（兼容性 / 潜在错编译）
- **证据**：

  ```python
  # 调用参数中的 * 分支
  wc0: int = self.walrus_ok
  self.walrus_ok = 1
  st.kids.append(self.parse_namedexpr())   # f(*x := 1) 因此通过
  self.walrus_ok = wc0
  ```

  推导式迭代量走 `parse_or()`，但括号内的 `parse_paren` 会重新允许海象：

  ```python
  one_group(n, 'iter:', self.parse_or())   # [z for z in (y := range(2))]
  ```

  CPython 3.13 实测：

  - `f(*x := 1)` → `SyntaxError: invalid syntax`；`f(*(x := 1))` 合法。
  - `[z for z in (y := range(2))]`、集合/字典推导的同类写法均为
    `SyntaxError: assignment expression cannot be used in a comprehension iterable expression`（即使加了括号；普通 `for` 语句的括号迭代量则合法）。
- **触发场景**：把 CPython 明确拒绝的海象写法传给编译器；前端不报错，后续可能生成错误 IR 或在更深处产生难诊断错误。
- **影响**：静默接受非法语法（不会改变合法程序结果，但违背“语法错误必须尽早报出”的契约），也可能让依赖精确报错的测试/语义对比出现假通过。
- **修复建议**：
  1. `*` 实参分支不要无条件把 `walrus_ok` 置 1；仅在已进入括号（`parse_paren`）时允许，或与 CPython 一样要求括号。
  2. 推导式最外层 `for` 的迭代表达式禁止海象，且该限制不能被外层括号重置（可在 `parse_comp_for` 期间用独立的“推导式 iter 上下文”标志，括号内仍禁止）。
- **置信度**：**高**（代码路径与 CPython 实测均确认）。

### [P2] `from dataclasses import field/asdict as 别名` 时，导入可能被错误删除且别名调用无法识别

- **位置**：`src/frontend/desugar_dataclass.py:413-429`（只按原始名收集）、`:431-440`（使用扫描只认 `Name(field)`/`Name(asdict)`）、`:757-788`（按原始 label 删除并覆写 `imp_names`）；`field` 调用识别见 `:131-141`、`:647-671`
- **类别**：工具链 / 错误处理（合法代码被误删导入，可能导致未定义名或编译失败）
- **证据**：

  ```python
  def dc0_scan_names(n: Node, out: list[str]) -> None:
      if n.kind == 'LEAF':
          if n.head == "Name(field)" or n.head == "Name(asdict)":
              ...
  ```

  ```python
  for lb in st.labels:
      if lb == 'asdict' and dc0_has_str(used, 'asdict') == 0:
          changed = True; continue
      if lb == 'field' and dc0_has_str(used, 'field') == 0:
          changed = True; continue
      nl.append(lb)
  ...
  st.labels = nl
  st.imp_names = nl
  ```

  对 `from dataclasses import field as f`，解析结果是 `labels=['field']`、`imp_names=['f']`（`parser_methods2.py` 的 import 别名处理）。使用处的节点是 `Name(f)`，因此：

  - `DC0_FROM_FIELD` 记录的是 `'field'`，但 `used` 永远不会包含 `'field'`；
  - 清理阶段把该导入整项删除（若只有这一个名字则整条 `ImportFrom` 被移除），同时把 `imp_names` 覆写为不含别名的新列表；
  - `dc_callee_name()` 对 `f(...)` 返回 `'f'` 而非 `'field'`（`:131-141` 只识别裸名 `field` 和 `dataclasses.field` 属性），dataclass 字段展开会走到普通默认值分支；`f(default=...)` 是 Call，`dc0_fold_const` 无法折叠（`:529-543`），`dc0_expand_class` 在 `:668-671` 直接 `return`，保留原 `f(...)` 表达式。

  `asdict as ad` 同理：`dc0_attr_ok`（`:478-486`）只认 `asdict` 或 `dataclasses.<alias>.asdict`，不认 `ad`；导入却可能在 `:762-776` 被删。

- **触发场景**：`from dataclasses import field as f`（或 `asdict as ad`）后在 `@dataclass` 类中使用 `f(default=...)`/`f(default_factory=...)`，或调用 `ad(...)`；即使类因动态默认值而放弃展开，导入删除仍然发生。
- **影响**：保留下来的 `f`/`ad` 引用失去导入绑定，可能在 lower/类型阶段报未定义名，或在运行时 `NameError`；这是对合法别名写法的误拒绝/错误改写。
- **修复建议**：导入收集与“是否仍被使用”的判定统一基于**绑定别名**（`imp_names`/`asname`），而不是原始导入名；`dc_callee_name`/`dc0_attr_ok` 应把“原始名 + 本地别名”映射起来。删除导入前先确认所有别名均无引用，且类展开放弃时不要提前删除仍被 AST 引用的导入。
- **置信度**：**高**（AST 数据流可直接推出；未跑完整编译器，建议用 `from dataclasses import field as f` 的最小文件做一次编译验证）。

### [P2] `dc=1` AST 展开忽略 `init/repr/eq/order` 等装饰器参数，会无条件生成 `__init__/__repr__/__eq__`

- **位置**：`src/frontend/desugar_dataclass.py:195-249`（只判断是否 `@dataclass`，不读装饰器关键字）、`:251-303`（按“用户是否已定义”决定生成）
- **类别**：脱糖语义不等价（仅影响 `dc=1` 输出 / AST 自检；实际编译走 `dc=0`）
- **证据**：

  ```python
  for dec in st.decorators:
      if dc_is_dataclass_decorator(dec) == 1:
          is_dc = True
  ...
  if not has_init:      # 未检查 @dataclass(init=False)
      ...
      body.append(dc_funcdef('__init__', ...))
  if not has_repr:      # 未检查 repr=False
      body.append(dc_funcdef('__repr__', ...))
  if not has_eq:        # 未检查 eq=False
      body.append(dc_funcdef('__eq__', ...))
  ```

  CPython 中 `@dataclass(init=False)` 不生成 `__init__`，`repr=False`/`eq=False` 分别不生成对应方法；`order=True` 还会生成比较方法、`unsafe_hash=True` 生成 `__hash__`。

- **触发场景**：用 `frontend.py`（默认 `desugar_module(mod)` 即 `dc=1`，见 `frontend.py:12`）dump 一个带这些选项的数据类，或任何以 `dc=1` 做规范化 AST 对比的流程。
- **影响**：生成的 AST 比 CPython 多方法/多字段处理，可能导致 AST oracle 误判，或让依赖该 AST 的后续工具做出错误假设。实际代码生成路径 `driver/compiler.py:1087` 使用 `dc=0`；而 `typecheck/main.py:631-635` 对 `order/kw_only/slots/unsafe_hash/init=False/repr=False/eq=False` 直接 `fail(...)` 拒绝，因此**不会**把这些选项静默编译成错误产物。
- **修复建议**：`expand_dc_class` 解析装饰器关键字并与 `has_init/has_repr/has_eq` 取交集；或在 `dc=1` 模式下对不支持的选项同样显式报错，避免生成与 CPython 不一致的 AST。
- **置信度**：**高**（代码行为确定）；实际编译影响有限，已注明下游有显式 lang-gap 报错。

### [P2] `frozen=True` 在 `dc=0` 下被降级为裸 `@dataclass`，前端不生成任何不可变写入检查

- **位置**：`src/frontend/desugar_dataclass.py:336-337`（注释明示 “frozen is not statically enforced”）、`:518-527`（`dc0_dec_call_ok` 仅允许 `frozen` 关键字）、`:685-690`（把带参数的装饰器替换成裸 `dataclass`）；类型侧 `src/typecheck/main.py:636-638` 仅校验值是否为布尔字面量，不拒绝 `True`
- **类别**：脱糖语义缺口 / 静默行为差异（特定选项）
- **证据**：

  ```python
  # - @dataclass(frozen=True) -> bare @dataclass (frozen is not statically enforced)
  ...
  if dn.kind == 'CALL' or head.kind == 'BIN':
      hm: Node = head
      if head.kind == 'BIN':
          hm = mk_name('dataclass')
      st.dec_exprs = [hm]
      st.decorators = st.dec_exprs
  ```

  全仓检索未发现 `FrozenInstanceError` 或数据类字段写入拦截（`frozen` 的其余命中均为无关的 “frozen snapshot/seed”）。

- **触发场景**：`@dataclass(frozen=True)` 的类在编译产物中执行 `obj.x = 1`。
- **影响**：CPython 会在赋值时抛 `dataclasses.FrozenInstanceError`；当前路径很可能允许修改（除非 lower/运行时另有未检索到的兜底）。这是文档化的 lang-gap，但类型检查没有像 `init=False` 等选项那样直接拒绝，因此用户得不到“不支持”的编译错误，而是得到行为不同的可执行文件。
- **修复建议**：要么在 `typecheck/main.py` 对 `frozen=True` 也显式报“暂不支持”（与现有 lang-gap 一致），要么在生成的 `__setattr__`/字段赋值路径实现冻结检查；并在文档中明确当前边界。
- **置信度**：**中**。前端丢弃参数与类型检查放行是确定的；lower/runtime 是否通过其它机制实现冻结未在本分区完整验证，建议对编译后的 `frozen` 数据类做一次赋值运行验证。

### [P2] 字节字面量八进制转义越界未做范围检查，与独立词法器行为不一致；`\u` 在 bytes 中的告警级别也不同

- **位置**：`src/frontend/parser.py:278-287`（真实编译器词法器）对比 `src/frontend/lexer.py:872`（canonical dump 词法器会 `raise ValueError`）；bytes 的 `\u/\U` 见 `parser.py:262-264`
- **类别**：边界值 / 词法兼容（错误处理不一致）
- **证据**：

  ```python
  # parser.py decode_escape()
  if e >= '0' and e <= '7':
      v2: int = ord(e) - 48
      ...
      if is_bytes:
          return (chr(v2), p)     # 没有 v2 > 255 检查
  ```

  而 `lexer.py`：

  ```python
  if self.is_bytes and v > 255:
      raise ValueError("octal escape value ... outside of range 0-255")
  ```

  CPython 3.13 实测 `b'\777'` 仅给 `SyntaxWarning: invalid octal escape sequence`，结果为 `b'\xff'`（按字节截断/回绕）；`b'\u00e9'` 给 `SyntaxWarning: invalid escape sequence '\u'` 并保留反斜杠文本（退出码 0）。

- **触发场景**：`b'\777'`、`b'\uXXXX'` 等历史上非法/现在仅告警的转义；以及通过 `decode_escapes` 得到码点 >255 的字符后进入 `quote_bytes`（`parser_methods2.py:878` 只对 128–255 做私用区映射，`>255` 分支原样保留）。
- **影响**：编译器对同一输入可能硬报错、截断为单字节或产生非字节字符的编码/下游异常；与 CPython 3.13 的告警+保留/回绕行为不一致，且两套词法器结论不同。CPython 未来版本可能把无效转义升级为错误，因此需要明确目标版本策略。
- **修复建议**：统一两个词法器的转义规则；若目标是 CPython 3.14，按目标版本决定“报错”或“告警+兼容取值”，并让 `quote_bytes`/lower 对 `>255` 的 bytes 码点显式报错而非依赖编码副作用。
- **置信度**：**中**（代码与 3.13 实测确定；实际下游字节编码结果需编译验证）。

### [P2] 字符串前缀组合未校验，`fb"..."`/`fu"..."` 等 CPython 非法前缀被当作合法 f-string

- **位置**：`src/frontend/parser.py:771` 起的 `scan_token` 前缀扫描（`is_prefix_char` 允许 `r/b/f/u/t`，循环最多 2 个字符）；`scan_string` 按 `is_f_/is_t_/is_raw_/is_bytes_` 分支
- **类别**：错误语法被接受（兼容性）
- **证据**：前缀扫描只判断“是否为前缀字符 + 其后是否为引号”，没有实现 CPython 的合法组合白名单；`scan_string` 中 f 分支优先于 bytes 分支，因此 `fb"x"` 会进入 f-string 解析（bytes 标记被忽略），`fu"..."` 同理。`t` 是项目自定义模板前缀（`is_prefix_char` 含 `t/T`），其组合（如 `ft`）属于扩展语法，需与标准前缀区分。

  CPython 3.13 实测：`fb"a{b}"`、`fu"a{b}"` 均为 `SyntaxError`；`rf"..."` 合法。

- **触发场景**：拼写错误或依赖旧版本/其它实现的前缀组合（如 `fb`、`bu`、`bf`、`ru` 等）。
- **影响**：非法源码被接受；因 f-string 与 bytes 语义不同，可能产生错误 AST/代码生成，或在更下游以难懂的内部异常失败。合法程序不受影响。
- **修复建议**：按目标 Python 版本实现前缀组合校验（标准组合：`r`、`b`、`f`、`u` 及 `rb/br`、`rf/fr`；`u` 与 `f` 的组合按目标版本确认），自定义 `t` 前缀单独放行且不得与标准前缀语义混淆；非法组合在词法阶段报 `SyntaxError`。
- **置信度**：**高**（代码与实测一致）；`t` 前缀为有意扩展，报告仅针对标准 `f/b/u` 非法组合。

### [P2] 行继续符位于 EOF 时触发 `TypeError`，且 CLI 只捕获 `ValueError/IndexError`，错误诊断退化为 traceback

- **位置**：`src/frontend/parser.py:989-999`；CLI 捕获见 `src/frontend/frontend.py:16-24`（`parser_main.py:187-196` 同样只捕 `ValueError`）
- **类别**：错误处理缺失 / 健壮性
- **证据**：

  ```python
  if c == chr(92):
      self.adv()
      if ord(self.peek(0)) == 13:   # 已在 EOF 时 peek(0) == ''
          self.adv()
      if ord(self.peek(0)) == 10:
          ...
      else:
          raise ValueError('unexpected character after line continuation')
  ```

  `peek()` 在越界时返回 `''`（`parser.py` 的 `peek` 实现），`ord('')` 抛 `TypeError`，而不是预期的 `ValueError`。`frontend.main` 只捕获 `ValueError` 与 `IndexError`，因此该输入会以未捕获异常和 Python traceback 退出（退出码非 0，但错误位置/消息不是语法诊断）。

- **触发场景**：源文件最后一个有效字符是反斜杠（`src = "\\\n"` 或无结尾换行的 `\`）。
- **影响**：编译器/前端工具对畸形输入的错误处理不一致；在被驱动脚本、gate 或语义对比 harness 调用时，可能被误判为编译器内部崩溃而非“源码语法错误”。同类未捕获异常（`KeyError`、`AttributeError` 等）若由畸形 AST 触发，也会走相同路径。
- **修复建议**：在 `ord(...)` 前先 `self.at_end()` 判定并抛带行列的 `ValueError`（如 “unexpected EOF after line continuation”）；CLI 可考虑统一捕获前端已知异常族（或 `Exception` 后输出干净诊断），但不要吞掉真正的内部错误。
- **置信度**：**高**（控制流与异常类型确定；未实际运行，因只读且需构造文件，逻辑上必现）。

### [P2] 递归深度保护只覆盖二元运算符链，嵌套括号/调用/下标/容器/推导式/ lambda 仍可能耗尽 Python 递归栈

- **位置**：`src/frontend/atom.py:1173-1178`（`_Parser_chain_guard`，阈值 800）与各表达式层调用点（`:1018, 1034, 1079, 1097, 1109, 1121, 1133, 1145, 1157`）；方法桩见 `parse.py:180-183`。全 frontend 未发现 `sys.setrecursionlimit` 或针对原子嵌套的深度计数（全仓仅 `src/lower/native.py:238` 把 `setrecursionlimit` 作为运行时内建映射字符串）
- **类别**：健壮性 / 资源耗尽（可能的崩溃或拒绝服务）
- **证据**：

  ```python
  def _Parser_chain_guard(self: Parser, cnt: int) -> None:
      # Enforce the 800-level left-associative chain limit ...
      if cnt > 800:
          raise ValueError(...)
  ```

  该计数只在二元/比较/布尔等左结合表达式循环中递增；`parse_paren`、`parse_call`、`parse_subscript_slice`、`parse_list_or_comp`、`parse_dict_or_set`、`parse_lambda`、`parse_funcdef` 等都是相互递归的递归下降函数，没有对应的嵌套深度上限或 `RecursionError` 兜底。

- **触发场景**：构造极深嵌套，例如 `((((...1...))))`、连续 `f(f(...))`、`a[0][0]...`、深层列表/字典/推导式或嵌套函数/类。
- **影响**：宿主为 CPython 时可能抛 `RecursionError`（它是 `RuntimeError`，不被 `frontend.py` 的 `ValueError/IndexError` 捕获），产生 traceback；自举产物是原生编译二进制时，过深递归可能表现为原生栈溢出/进程崩溃。对正常规模源码无影响，主要是恶意或生成式畸形输入的可用性问题。
- **修复建议**：为“语法嵌套深度”设置与目标运行时栈匹配的统一计数器（进入原子/调用/下标/容器/函数体时增减），超限给明确 `SyntaxError`/编译错误；或在 CLI/驱动层捕获 `RecursionError` 并转换为带位置的诊断。注意阈值应覆盖整个递归路径而不仅是运算符链。
- **置信度**：**中**。递归缺乏深度防护是确定的；实际触发阈值与原生栈后果取决于宿主/编译选项，未做压测。

## 备注 / 待验证线索

- **类体顶层赋值的 RHS 不做表达式脱糖（含嵌套 lambda/推导式）**：`class_desugar.py:356-358`（`desugar_assign` 在 `class_body=True` 时直接 return）与 `:386-388`（`desugar_ann_assign` 同样 return）。脱糖前仅 `class_body_lambda`（`:190`）把**顶层且直接是 Lambda** 的 `name = lambda ...` 转成方法函数；形如 `x = [lambda i=i: ... for i in ...]`、`x = {k: (lambda: k)()}` 的类属性 RHS 不会在前端完成 lambda 提升/推导式改写。是否为有意设计（类体由专门的运行时/lower 路径处理）需结合 `src/lower/decl.py`、`src/lower/borrow.py` 等确认；若 lower 不支持残留 `Lambda`/推导节点，会表现为编译失败而非错误值。**低置信度**，未把它列为确定缺陷。
- **浮点常量 AST 头使用 `.6g` 精度，真实值放在 `ftext`**：`parser_methods2.py:184, 193, 539`。例如 `Constant(123456789.0)` 的 head 是 6 位有效数字格式，而 17 位往返文本在 `Tok.ftext`/节点 `ftext`。若 typecheck/lower 有任何分支按 `head` 字符串解析浮点（而非 `ftext`/数值槽），大浮点或高精度常量可能丢精度；本次未在 lower 找到明确误用，建议作为跨模块检查点。
- **`match/case` 与 `except*` 的支持边界**：`atom.py:614` 有 `_Parser_parse_match`，`parse.py:102-106` 暴露 `looks_like_match_stmt/parse_match`；`except*` 未看到专门语法分支。结构模式（类模式、字典模式、序列模式、守卫）被解析成表达式形态后，是否全部被 lower/typecheck 接受或显式拒绝，需另查 `typecheck`/`lower`。若存在“解析通过但下游静默按普通表达式处理”的模式，应升级为正式发现；本次未证实错误编译。
- **非 ASCII 标识符按任意 `ord>=128` 放行**：`parser.py:451-460` 与 `lexer.py:352` 附近。CPython 使用 XID_Start/XID_Continue，某些 Unicode 字符（如部分标点/符号）不是合法标识符；当前会接受。影响是诊断/代码生成兼容性（可能生成非法 C 标识符），非合法程序的数值错误，故列为低优先级。
- **编码声明/coding cookie 与默认编码**：`parser_main.py:147-149` 的 `read_source` 用 `open(path, 'r')` 未指定 `encoding`（Windows 主机随区域设置），而 `lexer.py:151` 与 `frontend` 路径使用 UTF-8；两者对非 UTF-8 或带 `# -*- coding: ... -*-` 声明的文件行为不同（coding cookie 当前未实现）。BOM 去除与 `\r\n`/`\r` 归一化在两处都有（`parser_main.py:151-165`）。
- **AST dump 硬编码 `/dev/stdout` 与 latin-1**：`parser_main.py:168-177`。在原生 Windows 上直接运行 AST dump CLI 可能因 `/dev/stdout` 不存在而失败（项目主流程多在 WSL/构建脚本中调用，故影响有限）；`frontend.py` 也只捕获 `ValueError/IndexError`，未覆盖 `UnicodeError` 之外的其它异常。
- **shard 文件名与 manifest 不一致（疑似未提交重命名进行中）**：`tools/selfhost_manifest.py:29-30` 仍列出 `parser_parse.py`、`parser_atom.py`、`desugar_class.py`，而磁盘实际为 `parse.py`、`atom.py`、`class_desugar.py`；`parser_main.py:139/147/168` 定义 `parse_source/read_source/dump_module`，但 `frontend.py:3` 从 `parser` 导入它们（`parser.py` 未定义这些符号）。在 manifest 拼接的单一产物里符号可解析；若直接 `python src/frontend/frontend.py file.py` 运行且没有额外的重命名映射/引导拷贝，可能 `ImportError`。是否有构建期映射或当前工作树正处于重命名中间态，需由构建/工具链分区确认。这属于工程/工具链问题，不影响本次对磁盘源码语义的判断。
- **两套词法器并存且已出现漂移**：`lexer.py` 是按字节列输出 canonical token 文本的独立工具（自带 `main()`，`lexer.py:883`），真实编译器使用 `parser.py` 的 `Lexer`（字符列、`Tok` 数值字段）。除上述八进制转义外，NUL 截断（`lexer.py` 把 detail 截到第一个 `\0`）、列计数（字节 vs 字符）等也不同。长期建议明确单一事实源或在测试中交叉校验。

### 已用实验排除的疑似问题（避免重复上报）

- 十进制前导零：`00`、`000`、`00_0` 在 CPython 3.13 **合法**（值为 0），`01`/`007` 才报错；`src/shared/number.py` 的 `number_bad_leading_zero` 用“首个 0 后是否出现非零数字”判断，与实测一致。
- 下划线紧跟进制前缀：`0x_1`、`0x_10` 在 CPython 3.13 **合法**；仅尾部下划线 `0x1_` 报错。`number.py` 中 `base!=10 and i==2` 的特判正确。
- 关键字参数后接位置解包：`f(k=1, *args)` 合法（运行时才可能因重复键/类型报错）；`f(**kw, *args)` 才报 “iterable argument unpacking follows keyword argument unpacking”。`atom.py:431-452` 与 `parser_methods2.py:74-92` 的处理与实测一致。
- 裸 `*` 后直接 `**kw`：`def f(*, **kw)` 与 `def f(*,):` 均报 “named arguments must follow bare *”；`atom.py:453-455, 525-526` 正确。`*args` 之后的普通参数确实是 keyword-only（`kwonly=True`，`atom.py:451`），未漏标。
- PEP 758（Python 3.14）：无 `as` 的 `except A, B:` 合法；带 `as` 仍需括号。`atom.py` 对 `except A, B as e` 显式报错、对无 `as` 逗号列表构造 Tuple 的方向与官方说明一致（本机为 3.13，未直接执行 3.14，结论来自 3.14 What's New 与文档检索）。
- 括号内海象在普通 `for` 迭代量、函数默认值中合法、无括号非法；`parse_paren` 的开关恢复逻辑（如 `parser_methods2.py:282-309`、`atom.py:496-501`）符合 PEP 572。
- CRLF/CR 归一化、文件开头 BOM、三引号与 f-string 双层引号/花括号计数的主路径未见明显错误；f-string 中 `{{`/`}}` 转义与嵌套字符串状态机在 `lexer.py:650-720` 与 `parser_methods2.py:540-650` 两端均有处理。

## 自检声明

- 本报告所有“CPython 行为”均来自对系统 Python 3.13.16 的只读命令行实验（临时文件位于 `%TEMP%` 并已删除）；未对仓库执行写入、git 操作、依赖安装或构建。
- 标为“中/低置信度”的条目均写明了缺失的下游验证；未把仅风格、命名或无具体触发路径的建议计入发现。
