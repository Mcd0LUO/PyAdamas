# 04 lower-expr-op 表达式与运算符审计

## 覆盖范围

- 完整或近完整细读：`expr.py`、`expr_a.py`、`expr_gen.py`、`expr2.py`、`augassign.py`、`conversion.py`、`op_a.py`、`op_eq.py`。
- 按函数清单、分支和关键调用链细读：`expr_type.py`、`op.py`、`op_method.py`、`op_method_a.py`；其中 `expr_type.py` 后半、两个 method 分片的非运算符方法为抽样阅读。
- 为确认求值顺序、异常路径、运行时表示和当前策略，只读交叉核对了 `stmt_a.py`、`base_a.py`、`body_analysis.py`、`typecheck/methods.py`、`typecheck/typecheck.py`、`typecheck/main.py`、`frontend/desugar_dataclass.py`、`inherit.py`、`backend/emit_alu.py` 以及 `runtime/selfhost/` 下相关实现。
- 未运行构建或测试；以下结论基于当前磁盘源码的静态调用链。

## 发现

### [P1] dataclass 字段级 `compare=False` / `repr=False` 元数据被静默丢弃，生成的 `__eq__`、`__repr__` 与 CPython 不一致

- **位置**：
  - `src/lower/expr2.py:230-247`（`__eq__` 对 `dc_fields_of()` 返回的全部字段做比较）
  - `src/lower/expr2.py:185-190`（`__repr__` 同样遍历全部字段）
  - `src/typecheck/main.py:711-714`（`field()` 只检查 `kw_only`）
  - `src/frontend/desugar_dataclass.py:686-695`（处理默认值后清空原始 `field(...)` 调用，未保留 `compare`、`repr` 等关键字）
- **类别**：静默错误 / 语言语义契约违背。
- **证据**：

  生成相等方法时没有字段比较开关：

  ```python
  fnames: list[str] = dc_fields_of(bs)
  ...
  while j < len(fnames):
      cmp = new_node("CMP", "Compare")
      cmp.labels.append("==")
      cmp.kids.append(dc_self_attr(fnames[j], line))
      ...
      cmp.kids.append(rhs)
      conj.kids.append(cmp)
  ```

  类型检查对 `field()` 的关键字只拒绝 `kw_only`：

  ```python
  elif ffc == 'field':
      for g5 in fval.groups:
          if g5.label.startswith('keyword ') and ... == 'kw_only':
              self.fail(..., "dataclasses.field() option 'kw_only' is not supported ...")
  ```

  前端展开默认值时，无默认值或带默认值的 `field()` 节点最终都会被替换/清空；`compare=False`、`repr=False` 没有进入任何字段元数据结构。

- **触发场景**：

  ```python
  from dataclasses import dataclass, field

  @dataclass
  class C:
      x: int
      y: int = field(compare=False)

  assert C(1, 1) == C(1, 2)
  ```

  CPython 中 `y` 不参与相等比较，断言成立；当前编译器的合成 `__eq__` 会比较 `y`，因此得到 `False`。同类问题也适用于 `field(repr=False)`：合成 `__repr__` 仍会输出该字段。

- **影响**：合法 dataclass 程序产生错误的相等性/表示结果，且没有编译诊断。该问题比一般“不支持的方法”更隐蔽，因为 `field()` 调用本身合法、默认值和构造函数也能正常展开。
- **修复建议**：要么在 dataclass 展开时保留 `compare`、`repr`、`hash`、`init` 等字段选项并让 `dc_eq_node` / `dc_repr_node` 过滤；要么在类型检查或前端明确拒绝尚未实现的字段级选项（例如 `field(compare=False)`），不能继续静默忽略。
- **置信度**：高。静态链路完整：`field()` 的 `**kwargs` 被接受，前端未读取这些关键字，lower 又遍历全部注解字段。未实际编译运行是因为审计约束禁止写构建产物。

### [P2] `bool + float` 等混合算术在类型检查通过后由 lower 拒绝，且 `/` 与 `+`、`//` 的行为不一致

- **位置**：
  - `src/typecheck/methods.py:639-642`：`bool` 属于数值类型，`float` 参与时结果为 `float`。
  - `src/typecheck/typecheck.py:326-327`：`is_num_kind('bool')` 为真。
  - `src/lower/op.py:1167-1173`：二元运算进入 `binary_type()`、操作数生成和 `numeric_bin()`。
  - 实际拒绝点在指定范围外的 `src/lower/base_a.py:141-153`：

    ```python
    def arith_ty(lt: str, rt: str, op: str) -> str:
        # ...
        if op == "/":
            return IR_FLOAT
        # ...
        if is_fp_ty_l(lt) or is_fp_ty_l(rt):
            if lt == IR_BOOL or rt == IR_BOOL:
                unsup("bool/float arithmetic")
            return IR_FLOAT
    ```

- **类别**：编译期契约不一致 / 合法 CPython 输入被拒绝。
- **证据**：

  ```python
  # typecheck 接受：
  if is_num_kind(l.k) and is_num_kind(r.k):
      if l.k == 'float' or r.k == 'float':
          return Ty('float')
  ```

  ```python
  # lower 对 +、-、*、//、% 等返回 float 前先拒绝 bool：
  if is_fp_ty_l(lt) or is_fp_ty_l(rt):
      if lt == IR_BOOL or rt == IR_BOOL:
          unsup("bool/float arithmetic")
      return IR_FLOAT
  ```

  但 `/` 在更早的分支直接返回 `float`，所以 `True / 1.0` 不会触发同一拒绝；这造成同一类型域内不同运算符的支持面不一致。

- **触发场景**：

  ```python
  def f(x: float) -> float:
      return True + x
  ```

  CPython 结果为 `2.0`；当前静态类型检查推断为 `float`，lower 阶段却抛出不支持错误。`True // x`、`True % x` 等也会走该拒绝路径。

- **影响**：这是 fail-closed 的编译期拒绝，不会产生错误数值；但与 `bool` 是 `int` 子类型、机器表示为 `0/1` 的语言契约不一致，也使类型检查与 lower 的错误位置/诊断不一致。
- **修复建议**：优先把 `bool` 作为整数域参与 usual arithmetic conversion（在进入 float 路径时显式转换为 `float`），并删除 `bool/float arithmetic` 特例；若产品决定不支持该组合，则应在类型检查阶段给出统一、可读的诊断，并同时明确 `/` 的例外原因。
- **置信度**：高。类型检查、lower 分派和 `bool` 表示均已核对；未实际执行编译。

### [P2] 静态 `float` 真除法仍直接生成 `divsd`，除零时产生 `inf`/`nan` 而不是 `ZeroDivisionError`

- **位置**：
  - `src/lower/op.py:355-364`
  - 后端实际发射点在指定范围外的 `src/backend/emit_alu.py:786-794`
- **类别**：错误处理缺失 / 与 CPython 异常语义不一致。
- **证据**：

  ```python
  def numeric_bin(m, f, kind, ty, a, b):
      if ty == IR_FLOAT and m.policy.numeric_protocol:
          # True division retains the language's IEEE divsd semantics.
          if kind == "floordiv":
              return e_call_rt(m, f, "pa_math_floor_div", ty, [a, b])
          if kind == "mod":
              return e_call_rt(m, f, "pa_math_float_mod", ty, [a, b])
          if kind == "pow":
              return e_call_rt(m, f, "pa_math_float_pow", ty, [a, b])
      return e_bin_ty(m, f, kind, ty, a, b)
  ```

  真除法没有对应的零值检查，最终后端为：

  ```python
  if bop == BIN_ADD or bop == BIN_SUB or bop == BIN_MUL or bop == BIN_DIV:
      mn = selected
      ...
      move_fp(st, "%xmm0", sa)
      emit2(st, mn, sb, "%xmm0")
  ```

- **触发场景**：

  ```python
  x = 1.0
  y = 0.0
  print(x / y)  # 当前路径预期为 inf；CPython 抛出 ZeroDivisionError
  ```

  `0.0 / 0.0` 同理得到 `nan`，且 `try/except ZeroDivisionError` 无法捕获。

- **影响**：数值校验失败时可能静默传播 `inf`/`nan`；这是当前已记录的未决差异之一（见 `docs/reference/compatibility.md:205-239`），但代码证据表明它仍存在于真除法路径。
- **修复建议**：在 float 真除法前增加分母为零的运行时检查并调用 `pa_panic_div0`/等价异常构造；或者统一走带检查的运行时函数。若确认保留 IEEE 语义，则应在语言文档中把“真除法不抛零除”从“未决项”改为明确的有意契约。
- **置信度**：高。`numeric_protocol` 当前为开启状态，整数除法的零检查也已存在；未运行原生程序验证输出。

### [P3] `bytes` 表达式的显式 `!s` / `!r` 转换走通用字符串助手时被拒绝，而默认 f-string 格式化支持 bytes

- **位置**：
  - `src/lower/op_eq.py:168-180`
  - 缺失分支在指定范围外的 `src/lower/raises.py:701-725`
- **类别**：部分合法格式化场景不支持 / 同一功能的两条 lowering 路径不一致。
- **证据**：

  ```python
  if conv == 115:
      if vty != IR_STR:
          rawv = convert_to_str(m, f, rawv, vty)
      fn = "pa_fmt_str"
  elif conv == 114 or conv == 97:
      if vty == IR_STR:
          ...
      elif cls_find(m.imports, vty) >= 0:
          unsup("f-string conversion on class " + vty)
      else:
          rawv = convert_to_str(m, f, rawv, vty)
  ```

  `convert_to_str()` 处理了 `str`、异常、`big`、`unknown`、`int/bool/u64/float/none`，但没有 `bytes` 分支，最终执行：

  ```python
  unsup("exception argument type " + from_ty)
  ```

  相比之下，默认 f-string 路径的 `fmt_conv_fn()` 在后加载的 `src/lower/io_calls.py:189-198` 中明确把 `bytes` 映射到 `pa_repr_bytes`。

- **触发场景**：

  ```python
  b = b"abc"
  f"{b!s}"
  f"{b!r}"
  ```

  CPython 分别得到 `"b'abc'"` 和 `"b'abc'"`；当前显式转换路径会产生编译期 unsupported 错误，而 `f"{b}"` 本身可走 `pa_repr_bytes`。

- **影响**：不会产生错误数值，但 f-string 转换说明符的支持不完整且行为依赖是否显式写 `!s`/`!r`。
- **修复建议**：在 `convert_to_str()` 或 `gen_joined_parts()` 的转换分支中为 `bytes` 调用 `pa_repr_bytes`；或在类型检查阶段明确拒绝该组合并给出统一诊断。
- **置信度**：中高。静态调用链明确，但未实际编译；若后续有其他分片覆盖 `convert_to_str` 名称或在调用前重写 `!s` 节点，需要再做一次编译验证。

## 备注 / 待验证线索

### 已核查且未形成缺陷的高风险点

- **NaN 与 `-0.0` 比较**：静态 int/float 混合比较在 `op_a.py:493-526` 处理有序/无序比较；NaN 对所有有序关系和 `==` 为假、`!=` 为真的方向与 CPython 一致。运行时 float 取模的零符号修正位于 `runtime/selfhost/math_mod.py:327-333`。
- **bool/int/float 普通比较**：`op_a.py:358-364` 对数值域做统一提升；bool 的机器表示是 `0/1`，比较路径可覆盖。
- **容器相等**：`op_eq.py:643-667` 对 list/tuple 异构类型直接返回不等；`op_eq.py:703-720` 对静态 `str`/`bytes` 交叉比较返回 CPython 语义的常量结果。混合数值元素通过元素比较链处理，而不是简单按原始位模式比较。
- **增强赋值别名与副作用顺序**：`augassign.py:251-283` 对 attribute/subscript 目标先建立快照，再求值 RHS，最后写回；`stmt_a.py:20-55` 保存 base/index。list 的 `+=`/`*=` 是原地变更，字符串/bytes 则按不可变对象重新绑定。当前 `single_evaluation` 策略开启时，重复求值目标下标或属性的风险有明确防护。
- **链式比较短路**：`op_a.py:330-376` 先求当前右操作数，再用条件分支决定是否进入下一项；后续右操作数只在上一比较为真时生成。
- **普通赋值与调用参数顺序**：二元表达式通过 `eval_before_effect()` 固定左值临时结果后再求右值；f-string 的格式说明符在值和 `!s/!r/!a` 转换之后递归求值，符合 CPython 顺序。

### 已知有意差异或文档/代码待同步项

- `int` 为固定 64 位、加法/乘法溢出回绕、移位计数按 64 取模，属于 `docs/reference/language.md:47-49,143-160` 明确记录的契约；未作为新缺陷上报。负数移位计数的 CPython `ValueError` 差异没有在已读文档中单独展开，若主控需要可另开“边界异常”项。
- `docs/reference/compatibility.md:205-239` 仍称 float `//`、`%` 除零得到 `inf`/`nan`；但当前 `numeric_bin()` 已调用带零检查的 `pa_math_floor_div()` 和 `pa_math_float_mod()`（`runtime/selfhost/math_mod.py:314-333`），x64 整数除法也有除零和 `INT64_MIN / -1` 检查（`backend/emit_alu.py:645-678`）。这更像文档未随实现更新，属于文档分区线索。
- `docs/reference/compatibility.md:108-112` 称 `str` 与 `bytes` 比较会按 bytes 比较；当前静态类型路径 `op_eq.py:703-720` 明确返回 CPython 的跨域不等结果。该矛盾也建议由文档分区核实；当前代码行为更接近 CPython。
- `dataclass` 子类使用 `isinstance` 而非 CPython 生成代码中的精确类判断，但 `src/typecheck/main.py:661-662` 已明确拒绝 dataclass 继承，因此该差异在当前支持面内不可达，未单列发现。
- `list`/`tuple` 与自定义可迭代对象的 `+=`、bytes 与 `bytearray` 拼接等，当前对非静态 list/tuple/bytes 类型倾向于编译期 fail-closed；这是类型系统子集限制，而非静默错误。
