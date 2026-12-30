# 06 lower 内建函数、内建模块与导入

## 覆盖范围

- 已完整阅读以下 13 个目标文件：
  - `src/lower/builtin2.py`
  - `src/lower/builtin2_a.py`
  - `src/lower/builtin3.py`
  - `src/lower/print_call.py`
  - `src/lower/io_calls.py`
  - `src/lower/json_calls.py`
  - `src/lower/process_calls.py`
  - `src/lower/itertools.py`
  - `src/lower/listsuffix.py`
  - `src/lower/sets.py`
  - `src/lower/comp.py`
  - `src/lower/imports.py`
  - `src/lower/cimport.py`
- 为确认调用链和类型检查行为，抽样阅读了目标文件之外的：
  - `src/lower/call_gen.py`、`src/lower/call_a.py`、`src/lower/call.py`
  - `src/typecheck/methods.py`、`src/typecheck/main.py`、`src/typecheck/expr.py`
  - `runtime/selfhost/dict_mod.py`、`runtime/posix/rt_subprocess_posix.c`
  - `tests/p0/test_module_side_effects/224/main.py`、`tests/run/enumerate_start.py`
- `imports.py` 的实际内容是类字段推断、外部属性写标记、模块类 ABI/MRO 辅助；**不是 `import`/`from ... import` 语句的名称解析或循环导入处理**。因此，循环导入、相对导入、模块加载顺序的真实实现不在本分区已读代码中，不能据此给出结论；相关线索见文末。
- `listsuffix.py`、`comp.py`、`io_calls.py`、`itertools.py` 中发现的多数不支持形态均显式调用 `unsup(...)`，属于编译期拒绝；本次没有把这些有意的 fail-closed 限制单列为“静默错误”。

## 发现

### [P0] `enumerate()` 和 `sum()` 的合法关键字参数被忽略，且关键字表达式不求值

- **位置**：
  - `src/lower/builtin2_a.py:135-163`（`enumerate`）
  - `src/lower/builtin3.py:4-13`（`sum`）
  - `src/lower/builtin2.py:842-843`（`enumerate` 分派）
  - `src/typecheck/methods.py:904-921`、`src/typecheck/main.py:238-256`（内建调用未做这两个函数的关键字校验/绑定）
- **类别**：静默错误值 / 调用参数求值顺序
- **证据**：

  `enumerate` 只读取位置参数，没有扫描 `n.groups` 中的 `keyword start:`：

  ```python
  args: list[Node] = maybe_grp(n, "args:")
  if len(args) < 1 or len(args) > 2:
      unsup("enumerate() takes 1 or 2 arguments")
  estart: int = e_const_int(m, f, 0)
  if len(args) == 2:
      ...
      sv: int = gen_expr(m, f, env, args[1])
  ```

  因而下面的关键字形式仍只会按默认起点 `0` 生成：

  ```python
  list(enumerate(xs, start=5))
  ```

  `sum` 同样只从 `args:` 取位置参数；`start=` 关键字不会进入 `args`，也没有任何关键字分组检查：

  ```python
  args: list[Node] = maybe_grp(n, "args:")
  if len(args) < 1 or len(args) > 2:
      unsup("sum argument count")
  ...
  if generator_elem_ty(seq_ty) != "":
      return sum_generator(m, f, env, args, seq_ty, acc_ty)
  ```

  类型检查侧对一般内建函数只特殊处理 `print` 的关键字；`enumerate`、`sum` 没有对应的 `FuncSig` 关键字校验，因此不会在编译期拒绝这些调用。

  已用宿主 CPython 3.14 确认：

  ```text
  sum([1], start=2) == 3
  list(enumerate([1], start=2)) == [(2, 1)]
  ```

- **触发场景**：

  ```python
  print(list(enumerate(["a", "b"], start=10)))
  print(sum([1, 2, 3], start=100))

  def side():
      print("start evaluated")
      return 100

  print(sum([1, 2], start=side()))
  ```

  预期分别为 `[(10, 'a'), (11, 'b')]`、`106`，并先输出 `start evaluated`；当前静态调用链下关键字表达式被跳过，结果可能分别为 `[(0, 'a'), (1, 'b')]`、`6`。
- **影响**：合法 CPython 调用产生错误数值；若 `start` 是带副作用的表达式，其副作用和可能抛出的异常也会被遗漏。
- **修复建议**：为这两个内建建立关键字名到 AST 节点的绑定，按 CPython 求值顺序处理位置参数和关键字参数；对未知关键字、重复关键字和参数数量错误显式报错。若短期不支持关键字，应在类型检查或 lower 入口 `unsup`，不能静默忽略。
- **置信度**：高（静态调用链和 CPython 行为均已确认；未运行 PyAdamas 编译器做最终二进制复现，因为本次约束禁止写 `build/`）。

### [P1] 静态类型已知时，`isinstance()` 第一参数的副作用和异常被整体跳过

- **位置**：`src/lower/builtin2.py:138-148`
- **类别**：静默错误 / 异常与副作用遗漏
- **证据**：

  ```python
  def gen_isinstance_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
      iprobe: int = isinstance_unknown_probe(m, f, env, n)
      if iprobe >= 0:
          return iprobe
      r: int = isinstance_args(m, env, n)
      if r < 0:
          unsup("isinstance on non-static type domain")
      # After constant folding, args are NOT evaluated (print(isinstance(f(), int)) emits no call).
      return e_const_bool(m, f, r)
  ```

  `isinstance_args()` 只读取第一参数的静态类型；当类型可折叠为 `True` 或 `False` 时，函数直接返回常量，没有调用 `gen_expr(m, f, env, args[0])`。这与 `gen_type_call()` 形成对比：后者明确先求值操作数：

  ```python
  # Evaluate the operand first (keep side effects), then const.str(type name) + mov.
  gen_expr(m, f, env, args[0])
  ```

  仓库中已有回归用例 `tests/p0/test_module_side_effects/224/main.py`，其预期是调用 `side()` 并输出：

  ```python
  def side():
      global x
      x += 1
      return 1

  print(isinstance(side(), int))
  ```

  预期输出包含 `side` 和 `True`。当前 lower 的注释明确表示不会发射该调用；除非存在本次未找到的、在 AST/IR 生成前的通用调用副作用提升阶段，否则该用例与当前实现冲突。全仓检索未发现通用的“调用参数提升为临时变量”预处理。
- **触发场景**：第一参数是带全局写入、I/O、锁、异常等副作用的调用，且返回类型可被静态推断为 `int`、`str`、用户类等：

  ```python
  def maybe_raise() -> int:
      print("before check")
      raise RuntimeError("boom")

  if isinstance(maybe_raise(), int):
      ...
  ```

- **影响**：CPython 会先执行 `maybe_raise()`，因此应输出副作用或传播 `RuntimeError`；PyAdamas 可能直接使用折叠结果，导致副作用丢失、异常被吞掉或控制流改变。
- **修复建议**：在静态折叠前无条件求值第一参数；若结果不再使用，可交给后续死代码消除判断。也可以仅在确认参数无副作用且不会抛异常时跳过代码生成，但当前代码没有相应的纯度/异常分析。
- **置信度**：高（lower 调用链直接可见）；未实际执行编译器复现。该问题与现有 P0 测试期望存在表面冲突，建议优先用当前工作树运行该单测或生成 IR 做一次只读验证。

### [P2] `print(..., flush=0/None/未知真值)` 未按 CPython 真值判断跳过 flush

- **位置**：`src/lower/print_call.py:374-389`；类型检查接受任意类型的 `flush`：`src/typecheck/main.py:246-253`
- **类别**：CPython 边界差异 / I/O 时序
- **证据**：

  ```python
  if kw_flush[0].head != "Constant(False)":
      skip_flush: int = -1
      if flush_v >= 0 and expr_type(m, env, kw_flush[0]) == IR_BOOL:
          do_flush: int = fn_new_block(f, "print.flush")
          skip_flush = fn_new_block(f, "print.flushed")
          e_branch(m, f, flush_v, do_flush, skip_flush)
          fn_switch(f, do_flush)
      if fslot >= 0:
          e_call_rt_void(m, f, "pa_file_flush", [file_reg])
      else:
          e_call_rt_void(m, f, "pa_print_flush", [])
  ```

  只有字面量 `False` 被特殊跳过；只有静态类型为 `bool` 的动态表达式才生成真值分支。`0`、`None`、空容器或 `unknown` 类型的 falsy 值仍会无条件调用 flush。CPython 的 `print(..., flush=...)` 会对 `flush` 做布尔真值判断，`flush=0`、`flush=None` 均不强制刷新。
- **触发场景**：

  ```python
  print("buffered", flush=0)
  print("buffered", flush=None)
  x: object = False
  print("buffered", flush=x)
  ```

- **影响**：普通文本输出内容可能相同，但管道、套接字、交互式终端或依赖写入时机的程序会出现额外刷新、延迟/即时行为差异；在块缓冲文件或非阻塞 I/O 场景下可能影响可观察时序。
- **修复建议**：对非 `bool` 表达式先执行真值转换（或生成与 `truth_val` 等价的分支），再决定是否调用 flush；不要把“不是字面量 `False`”等同于“真值”。
- **置信度**：高。

### [P2] `id(float)` 使用位哈希，不能表示 CPython 的对象身份

- **位置**：`src/lower/builtin3.py:164-173`
- **类别**：CPython 边界差异 / 对象身份
- **证据**：

  ```python
  def gen_id_call(...):
      ...
      t0: str = expr_type(m, env, args[0])
      v0: int = gen_expr(m, f, env, args[0])
      if t0 == IR_FLOAT:
          return e_call_rt(m, f, "pa_hash_f64", IR_INT, [v0])
      return e_mov(m, f, v0, IR_INT)
  ```

  CPython 的 `id(x)` 返回对象的内存地址；两个值相等但不是同一个 float 对象时，`id` 通常不同。当前 float 采用未装箱标量表示，代码改用 `pa_hash_f64`，因此相同位模式会得到相同结果。
- **触发场景**：

  ```python
  a = float(input())
  b = float(input())  # 输入两次相同数值，且运行时构造为不同对象
  print(id(a) == id(b))
  ```

  CPython 可能输出 `False`，编译器可能输出 `True`。
- **影响**：依赖 `id()` 做对象身份判断、弱引用键、调试输出或与 C 扩展交互的代码可能得到错误结果。该问题通常不会改变普通数值计算，因此定为 P2。
- **修复建议**：若运行时没有稳定的 float 对象地址，应在无法保持对象身份时显式 `unsup("id(float)")`；若必须支持，则需要为 float 分配稳定的装箱对象并返回其地址，而不是使用哈希。
- **置信度**：高（语义差异明确）；具体是否能由当前 IR/运行时获得真实地址，需要结合 float 装箱策略确认。

### [P2] 字典缺失键的 `KeyError` 参数丢失实际键值

- **位置**：
  - `src/lower/sets.py:626-637`（无默认值的 `dict.pop`）
  - `runtime/selfhost/dict_mod.py:1648-1653`（实际错误消息）
- **类别**：异常类型/错误信息不一致
- **证据**：

  ```python
  if dflt_sd < 0:
      # CPython: KeyError(key)
      e_call_rt_void(m, f, "pa_dict_pop", [d, kk])
      e_store_slot(m, f, out_slot, e_const_int(m, f, 0))
      e_jump(m, f, done)
  ```

  运行时在找不到键时抛出固定消息：

  ```python
  if e < 0:
      pa_raise_str(exc, "KeyError", "key not found")
  ```

  宿主 CPython 3.14 的实际异常参数为键本身：

  ```text
  KeyError: 'x'
  e.args == ('x',)
  ```

- **触发场景**：

  ```python
  d = {}
  d.pop("missing")
  ```

- **影响**：异常类型仍是 `KeyError`，但 `e.args` 和格式化后的错误消息不含键，依赖 `str(exc)`、异常参数或错误日志比对的测试/运维逻辑会出现差异。
- **修复建议**：让字典删除/查找失败路径把键的 repr 或原始键值传给异常构造器，使 `KeyError` 参数与 CPython 一致；至少在文档中明确当前简化为固定消息。
- **置信度**：高。

### [P2] `subprocess.run(..., text=False)` 仍返回文本层，且 `stdout/stderr` 静态类型固定为 `str`

- **位置**：
  - `src/lower/process_calls.py:35-43`（`CompletedProcess.stdout/stderr` 类型表）
  - `src/lower/process_calls.py:117-143`（`text` 关键字被求值并传入运行时标志）
  - `src/lower/process_calls.py:253-256`（`Popen` 注释明确“PyAdamas subprocess always returns text”）
- **类别**：CPython 边界差异 / 字节与文本模式
- **证据**：

  ```python
  "subprocess|CompletedProcess|stdout|pa_subprocess_stdout|str|1|",
  "subprocess|CompletedProcess|stderr|pa_subprocess_stderr|str|1|",
  ```

  ```python
  elif kn == "text":
      textv = coerce(m, f, gen_expr(m, f, env, vn), vt, IR_BOOL)
  ```

  虽然 `text` 被转换为运行时标志，但返回类型和注释表明当前实现没有为 `text=False` 提供 bytes 结果分支。仓库测试 `tests/run/subprocess_input_text_more.py:22-24` 也明确记录：

  ```python
  # Without text=True CPython returns bytes; PyAdamas carries them as str.
  ```

- **触发场景**：

  ```python
  r = subprocess.run(["cat"], input=b"\x00\xff", capture_output=True)
  print(type(r.stdout))
  print(r.stdout.decode("utf-8"))
  ```

  CPython 默认 `text=False`，`r.stdout` 是 `bytes`；PyAdamas 侧按字符串表示，非法 UTF-8 输入的解码行为和 `.decode()` 方法链均可能不同。
- **影响**：需要二进制管道、任意字节流、压缩数据或非 UTF-8 编码的子进程程序可能出现类型错误、解码异常或数据损坏。该限制在仓库测试注释中已被显式承认，属于兼容性缺口而非意外的未处理分支。
- **修复建议**：为 bytes 模式建立独立返回类型/运行时解码策略（保留原始字节），或在类型系统中明确把 `text=False` 标记为不支持；不应让静态类型始终声称 `str`。
- **置信度**：高（返回类型、运行时标志和既有注释一致）。

### [P2] `json.loads(s, second_arg)` 被实现为类型采样扩展，而不是 CPython 的 `cls` 参数

- **位置**：`src/lower/json_calls.py:185-196`
- **类别**：CPython 边界差异 / 调用参数副作用
- **证据**：

  ```python
  if name in ("parse", "loads"):
      if len(args) != 1 and not (len(args) == 2 and name == "loads"):
          unsup("json." + name + " argument count")
      ...
      if len(args) == 1:
          return json_result(m, f, "pa_json_parse", "unknown", [text])
      # sample is type-only; do not evaluate the second expression.
      ty: str = expr_type(m, env, args[1])
      ds: int = e_const_str(m, f, intern_str(m, json_desc(m.imports, ty, 1)))
      return json_result(m, f, "pa_json_loads", ty, [text, ds])
  ```

  CPython 的 `json.loads` 第二位置参数是 `cls`：

  ```python
  json.loads(s, cls=None, object_hook=None, ...)
  ```

  当前 PyAdamas 把第二个参数解释为“输出类型样本”，并且不发射该表达式的代码。仓库测试和 `json_desc()` 的类型约束表明这是有意的类型导向扩展；但对按 CPython 接口编写的代码，第二参数的运行时语义和求值副作用均不兼容。例如，若第二参数是一个返回受支持容器的副作用表达式，CPython 会把它作为 decoder class 调用并通常报 `TypeError`，PyAdamas 则会跳过副作用并按样本描述解析。若传入真实 `JSONDecoder` 类，通常会在 `json_desc()` 的不支持类型分支编译失败。
- **触发场景**：

  ```python
  json.loads(data, MyDecoder)
  json.loads(data, make_sample())
  ```

- **影响**：真实 decoder/hook 自定义无法按 CPython 方式工作；副作用表达式可能被省略。对 PyAdamas 自有 `loads(s, sample)` 协议而言这是设计选择，但需要在兼容性文档中明确，并在传入 CPython `cls` 时给出准确的编译期错误。
- **修复建议**：区分 PyAdamas 样本参数与 CPython `cls/object_hook/parse_int` 等参数；若继续使用位置第二参数作为样本，应在类型/文档中显著标注不是 CPython 兼容签名，或改用独立的类型标注机制。
- **置信度**：高（代码和测试均显示这是有意扩展）。

## 备注 / 待验证线索

1. **循环导入、相对导入和模块加载顺序不在本分区的直接证据范围内。** `src/lower/imports.py` 主要处理类字段推断、外部写标记和 `pymod` 类 ABI 元数据；实际 `Import` / `ImportFrom` 语句 lowering、模块缓存、循环导入时的部分初始化和相对导入层级解析更可能位于 `src/lower/pymod*.py`、模块导入运行时或语义分析模块。建议另开一路审计，重点检查：
   - 循环导入时类/函数符号是否在定义前被解析；
   - `from package import name` 对模块与属性的歧义；
   - `from . import x`、`from ..pkg import x` 的层级计算；
   - 导入语句副作用顺序与模块缓存命中。
2. `cimport.py:357-372` 的 `cabi_link_arg()` 会把不含 `/`、`\` 且后缀不在 `.c/.a/.so/.o/.dylib` 列表中的库名转换为 `-l<name>`；Windows 的 `.lib` 裸名也会进入该分支。`cabi_resolve_link_file()` 本身不按扩展名过滤，而 `cabi_load()` 会先尝试在声明目录/父目录/当前目录解析路径。是否会在具体 MSVC、lld-link 或 MinGW 工具链上失败，取决于链接器对 `-lfoo.lib` 的支持和库搜索路径；本次没有构建/链接验证，因此未列为确定缺陷。
3. `itertools.py` 中以下形态是显式不支持而非静默错误：单参数 `chain()`、`accumulate()` 的 `func/initial`、`islice()` 的部分 `None`/四参数形态、`product()` 的非字面量 `repeat` 等。若后续类型检查允许这些关键字或动态值到达 lower，可能表现为编译错误消息不精确；本次未发现能证明“错误结果”的路径。
4. `sets.py` 的集合/字典迭代修改检测与当前 CPython 3.14 的“dictionary keys changed during iteration”消息路径基本对应；`comp.py` 对嵌套生成器、filter 短路、字典推导版本检查和推导变量新 slot 的处理未见明显的变量泄漏或短路错误。
