# 05 lower 调用、参数、推断与序列操作

## 覆盖范围

- 已完整阅读 `src/lower/` 下指定的 12 个文件：
  `call.py`、`call_a.py`、`call_b.py`、`call_c.py`、`call_gen.py`、`call2.py`、
  `infer.py`、`container_inference.py`、`promote.py`、`methodargs.py`、
  `indirect.py`、`sequence_ops.py`。
- 为确认调用绑定条件，只读抽样了同目录 `arg_plan.py`，并为确认类型检查是否提前拦截关键字参数，抽样了 `src/typecheck/main.py`；未审计这些文件的其他逻辑。
- 未运行构建或测试，未修改仓库源码；以下结论基于当前磁盘内容和静态调用链推演。

## 发现

### [P1] 多个内建方法的专用 lower 只读取位置参数，合法关键字参数被静默忽略

- **位置**：
  - `src/lower/call2.py:147-172`（`dict.get`）
  - `src/lower/call_gen.py:158-159`（将 `dict.get` 路由到专用实现）
  - `src/lower/call.py:250-263`（`file.seek`）
  - `src/lower/call2.py:275-314`（`bytes.replace/find/rfind/index/count` 的可选边界参数）
  - 对应路由：`src/lower/call_gen.py:122-129`、`src/lower/call_gen.py:154`
- **类别**：静默错误 / 调用参数绑定。
- **证据**：

  `dict.get` 的专用路径只收集 `args:` 位置参数，完全不检查 `keyword ...:` 组：

  ```python
  args: list[Node] = maybe_grp(n, "args:")
  if len(args) != 1 and len(args) != 2:
      unsup("dict.get argument count")
  ...
  if len(args) == 1:
      opt_op: str = "pa_dict_get_opt_numeric" if numeric else "pa_dict_get_opt"
      return e_call_rt(m, f, opt_op, vt + " | None", [base, kv])
  ```

  因此 `d.get("missing", default=42)` 只有一个位置参数时，会按“未提供 default”生成返回 `None` 的路径；关键字参数表达式也不会被求值。

  `file.seek` 同样只从位置参数取 `whence`：

  ```python
  if attr == "seek":
      if len(args) < 1 or len(args) > 2:
          unsup("file.seek argument count")
      ...
      wv: int = 0
      if len(args) > 1:
          ...
          wv = coerce(m, f, wv, wt, IR_INT)
      else:
          wv = e_const_int(m, f, 0)
      return e_call_rt(m, f, "pa_file_seek", IR_INT, [recv, ov, wv])
  ```

  `bytes.find` / `bytes.count` 的 `start`、`end` 以及 `bytes.replace` 的 `count` 也采用相同模式：

  ```python
  st4: int = bm_arg_int(m, f, env, args, 1, 0, attr)
  en4: int = bm_arg_int(m, f, env, args, 2, 9223372036854775807, attr)
  ```

  ```python
  cnt: int = bm_arg_int(m, f, env, args, 2, -1, attr)
  ```

  这些调用在进入通用关键字绑定前就被 `call_gen.py` 的方法分派拦截。抽样看到的类型检查逻辑对 `dict.get`、`file.seek` 和 bytes 方法主要检查返回类型，没有按关键字名执行 `check_call_sig`；因此这些合法关键字通常不会在类型检查阶段被拒绝。

- **触发场景**：

  ```python
  d = {"a": 1}
  print(d.get("missing", default=42))

  f = open("x", "rb")
  f.seek(0, whence=2)

  b"abcabc".find(b"a", start=1)
  b"abcabc".count(b"a", start=1, end=4)
  b"aaa".replace(b"a", b"b", count=1)
  ```

- **影响**：
  - `dict.get(key, default=...)` 在键不存在时返回 `None`，而不是调用方传入的默认值；若默认值表达式含副作用，该表达式也不会执行。
  - `file.seek(offset, whence=...)` 忽略 `whence`，固定按 `SEEK_SET` 计算位置。
  - `bytes.find/count` 忽略 `start/end`，搜索范围或计数边界错误；`replace(..., count=n)` 忽略限制次数，可能替换全部匹配。
  - 对“必需参数全部按位置提供、可选参数使用关键字”的常见写法，编译器不会报“unexpected keyword”，而是生成错误语义。仅把所有参数都写成关键字、导致位置参数数量为 0 时，才可能得到 arity 编译错误；这不是稳定的关键字校验。
- **修复建议**：
  让这些快捷路径复用统一的 `plan_binding` / `meth_bind_args` 关键字绑定，或至少显式遍历 `n.groups` 中的 `keyword <name>:` 组，将 `default`、`whence`、`start`、`end`、`count` 映射到对应槽位；未知关键字和重复关键字应报错。参数求值顺序仍需保持接收者、位置参数、关键字参数按源码顺序执行。
- **置信度**：高（静态调用链和 Python 语法/语义均明确；未运行编译器做端到端复现）。

### [P1] 未知元素类型的动态 `*args` 后再跟位置参数时，`*args` 的多余元素可能丢失

- **位置**：
  - `src/lower/call2.py:812-838`（模块函数直接绑定路径）
  - `src/lower/arg_plan.py:18-22`（`BindingPlan.deferred_star` 的非末尾星号判断）
  - `src/lower/call_b.py:315-320`（未知元素类型不做位置段合并）
  - 对照正确实现：`src/lower/methodargs.py:445-477`
- **类别**：静默错误 / 可变位置参数绑定。
- **证据**：

  当星号展开不是最后一个位置参数、且函数存在 `*args` 时，`deferred_star` 会返回 `False`：

  ```python
  if variadic == 1 and (index + 1 != len(self.positional) or filled >= self.npos):
      return False
  ```

  对未知元素类型的序列，`positional_segments` 也不会把 `*seq, later` 合并成一个合成列表：

  ```python
  et: str = sk_seq_elem_ty(m.imports, ty)
  if et in ("", "unknown"):
      return args
  ```

  随后 `gen_call_bind` 进入动态展开的固定参数填充分支。该分支只把 `pos_i < npos` 的元素写入固定形参，循环结束后直接处理下一个源码参数：

  ```python
  if pos_i < npos:
      s: int = gen_expr(m, f, env, inner)
      ...
      idx2: int = 0
      while pos_i < npos:
          pt2: str = want[pos_i]
          raw2: int = e_index_get(...)
          bound[pos_i] = coerce(...)
          bty[pos_i] = ety
          pos_i += 1
          idx2 += 1
      i += 1
      continue
  ```

  这里没有把 `idx2` 之后的剩余元素切片并追加到 `*args` 列表。之后的显式位置参数在 `pos_i == npos` 时才会被追加到 `vlist`。

  方法绑定路径则显式保留了尾部元素：

  ```python
  rs: int = e_call_rt(m, f, "pa_list_slice", stt,
                      [s, e_const_int(m, f, idx2),
                       e_const_int(m, f, INT64_MIN_V),
                       e_const_int(m, f, 1)])
  ...
  meth_star_extend(m, f, vlist, rs, stt, ety, vty, lty)
  ```

- **触发场景**：

  当被展开的是元素类型未知的动态序列（例如裸 `list` 注解、`list[unknown]` 或运行时动态值），且其后还有显式位置参数、被调用函数又有 `*args` 时：

  ```python
  def gather(a, *rest):
      return a, rest

  def call(xs: list):
      return gather(*xs, 4)

  print(call([1, 2, 3]))
  ```

  CPython 的语义是：

  ```python
  (1, (2, 3, 4))
  ```

  当前直接绑定路径下，`xs` 中填充固定参数 `a` 后的 `2, 3` 没有进入 `vlist`，后续字面量 `4` 反而成为 `*rest` 的主要内容；预期会得到类似 `(1, (4,))` 的错误结果。若序列短于固定参数数量，还可能在处理后续显式参数前发生越界访问或错误的 arity 诊断。

  对已推断出具体元素类型的 `list[int]`，`positional_segments` 会先把 `*xs` 和后续参数合并为一个列表展开，因此这条缺陷主要影响未知/动态容器类型；这也使其容易被现有强类型测试漏掉。

- **影响**：`*args` 接收的运行时参数数量和顺序错误，表现为静默丢值、参数错位、越界或与 CPython 不一致的异常。
- **修复建议**：
  在 `gen_call_bind` 的动态固定参数填充循环后，对 `hv == 1` 且仍有剩余序列元素的情况复用 `pa_list_slice` + 列表追加逻辑（与 `methodargs.py:465-476` 对齐）；或者让 `fixed_star` 统一处理“星号后仍有显式位置参数”的可变参数函数，按后续显式参数数量预留固定槽位。应补充裸 `list`/`list[unknown]`、星号后有一个或多个位置参数、序列超长/不足、默认参数等组合测试。
- **置信度**：高（控制流和方法路径的对照实现明确；未实际编译运行该最小程序，因此动态类型推断结果仍建议用构建产物做一次端到端确认）。

## 已审但未形成确认缺陷的方向

- **数值提升**：`promote.py` 对 `int/bool -> float` 的列表、字典、集合转换会新建容器并逐元素转换，避免把整数原始位模式当作 double；嵌套容器也有递归处理。`float/big` 与 `big/float` 的不支持组合通常返回 `-1` 或编译错误，未发现会静默 reinterpret 数值的路径。
- **参数推断冲突**：`infer.py` 对精确参数证据冲突的处理会把参数类型保留为未知或走动态语义，而不是在所有混合输入下强行选择一个标量 ABI；`inf_ret_join` 对 int/float 返回值的特殊处理也属于当前显式策略。
- **容器推断**：`container_inference.py` 对混合元素、未知元素、字典键/值缺失等情况通常设置 `bad` 或保留空类型，未发现把未知容器误标成具体类型后直接按错误存储布局读取的确定路径。
- **间接调用/动态分派**：`indirect.py` 对不支持的关键字、变长参数和元组展开有显式 `unsup` 或动态调用路径；未在本分区确认可导致静默错值的分支。
- **序列切片**：目标文件中的星号尾部切片使用 `INT64_MIN_V` 作为默认结束位置，调用形式与运行时切片接口一致；运行时负索引、步长和边界的最终实现不在本次指定文件范围内，未作独立验证。

## 备注 / 待验证线索

1. `container_inference.py:269-300` 的 `lh_call_expect` 只遍历 `maybe_grp(n, "args:")` 中的位置参数；若空容器以关键字传入（例如 `f(items=[])`)，不会通过该调用点获得形参元素类型证据。当前未知元素通常仍可走动态容器路径，因此不能直接定性为静默错值；但在“已知形参为具体容器、调用点需要反向推断局部空列表”的组合下，可能产生额外类型检查失败或动态转换。建议构造 `f(x=[])` 与 `x.append(...)` 的回归用例确认。
2. `src/typecheck/main.py:147-154`、`218-234` 对 `dict.get`、文件方法和 bytes 方法没有完整复用关键字签名检查；这是上述 P1 能通过类型检查的重要原因。后续修复应同时覆盖 lower 绑定和 typecheck 的关键字名/重复关键字校验，避免只在某个后端路径报错。
