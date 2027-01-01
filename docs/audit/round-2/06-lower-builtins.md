# 06 lower 内建函数、内建模块与导入（第二轮）

## 覆盖范围

- 第一轮 13 个目标文件为：
  - `src/lower/builtin2.py`、`builtin2_a.py`、`builtin3.py`
  - `print_call.py`、`io_calls.py`、`json_calls.py`、`process_calls.py`
  - `itertools.py`、`listsuffix.py`、`sets.py`、`comp.py`
  - `imports.py`、`cimport.py`
- `git diff --stat 5d4bc06f..HEAD` 显示本分区只有 4 个文件发生提交改动：
  - `builtin2.py`、`builtin2_a.py`、`builtin3.py`、`print_call.py`
  - 未提交工作树改动不包含这些 `src/lower` 目标文件。
- 本轮重新读取了上述 4 个文件的当前实现及相关调用链；其余 9 个文件通过 `git diff` 确认自基线以来无改动，并对第一轮结论涉及的当前行号做了抽查。
- 为确认调用顺序和 CPython 边界，编写并运行：
  - `docs/audit/round-2/scripts/06-lower-builtins/verify_eval_order_and_kwargs.py`
  - 分别使用本机 CPython 3.13.16 与 3.14.11 运行；结果一致：
    - `enumerate(source(), start=start())` 与 `sum(source(), start=start())` 的实际求值顺序均为 `iterable` 后 `start`。
    - `enumerate(x, **{})`、`sum(x, **{})` 在 CPython 中可正常执行。
    - 两个值相等但分别构造的 float 对象，`id(a) == id(b)` 为 `False`。
    - `{}.pop("missing-key")` 的 `KeyError.args == ("missing-key",)`。
- 未运行 PyAdamas 编译器、gate、构建或任何生成二进制；本轮只有独立 CPython 脚本。

## 第一轮发现复核

| 编号 | 第一轮级别 | 标题 | 第二轮状态 | 现行证据（file:line） | 验证方式 | 备注 |
|---|---|---|---|---|---|---|
| 1 | P0 | `enumerate()` / `sum()` 的 `start=` 关键字被忽略且表达式不求值 | **部分修复** | `src/lower/builtin2_a.py:135-169`、`341-354`；`src/lower/builtin3.py:4-11`；类型推断入口 `src/lower/builtin2.py:758-759` | 静态核对 + CPython 脚本 | 关键字值绑定、重复参数和未知关键字报错已补上，并有 `tests/run/builtin_keyword_start.py` 覆盖结果。但 `enumerate` 仍先求 `start` 再求可迭代对象，违反 CPython 调用参数顺序；详见第二轮新发现 P1。`sum` 的顺序正确。 |
| 2 | P1 | 静态类型已知时 `isinstance()` 第一参数被跳过 | **已修复** | `src/lower/builtin2.py:138-149` | 静态核对 | 静态折叠前已执行 `gen_expr(m, f, env, maybe_grp(n, "args:")[0])`，副作用和异常传播路径恢复。回归用例 `tests/p0/test_module_side_effects/224/main.py:7-12` 仍存在；本轮未构建运行。 |
| 3 | P2 | `print(flush=0/None/未知值)` 未按真值判断 | **部分修复** | 普通单求值路径：`src/lower/print_call.py:374-409`、`426-450`；真值转换：`src/lower/op_a.py:620-648` | 静态核对；CPython 真值语义由既有测试覆盖 | 正常编译策略 `EmissionPolicy(False)` 下，`None` 直接跳过，非 `True` 的值经 `truth_val()` 生成运行时真值分支；新增 `tests/run/print_flush_truthiness.py`。但 legacy 规范化序列化路径 `print_call.py:378-387` 仍只排除字面量 `False`，动态 `0`/`None`/空容器会无条件 flush。该路径仅在 `EmissionPolicy(True)` 时启用，普通 gate/O0/O2 路径为单求值。 |
| 4 | P2 | `id(float)` 用哈希冒充对象身份 | **已变化** | `src/lower/builtin3.py:164-173`；文档 `docs/reference/language.md:753` | 静态核对 + CPython 脚本 | 实现已从错误哈希改为编译期 `unsup("id(float)")`，不再静默产生错误身份值；但合法 CPython 的 `id(float)` 仍不能编译，属于明确的兼容性限制，而非完整语义修复。脚本确认两个相等 float 可具有不同 id。 |
| 5 | P2 | 字典缺失键的 `KeyError` 丢失键值 | **仍存在（有意保留）** | `src/lower/sets.py:644-661`；运行时 `runtime/selfhost/dict_mod.py:1674-1685`；文档 `docs/reference/compatibility.md:83`、`265` | 静态核对 + CPython 脚本 | 有默认值的 `pop` 路径正确；无默认值时仍抛固定 `"key not found"`，异常参数不是实际键。文档明确记录“alignment needs key repr dispatch, low benefit”。 |
| 6 | P2 | `subprocess.run(text=False)` 仍返回文本层，字节模式不完整 | **仍存在（有意保留）** | `src/lower/process_calls.py:35-43`、`135-143`、`253-256`；文档 `docs/reference/compatibility.md:55` | 静态核对；未运行 PyAdamas | `text` 标志仍传入运行时，但 `CompletedProcess.stdout/stderr` 类型固定为 `str`；文档明确“captured streams are always `str` (`text=False` does not return `bytes`)”。本轮未提交的 `runtime/rt_subprocess_posix.c` 改动只涉及 PATH/cwd/可执行文件解析和 FD 关闭，未改变文本/字节语义。 |
| 7 | P2 | `json.loads(s, second_arg)` 是 PyAdamas sample 扩展，不是 CPython `cls` | **仍存在（有意保留）** | `src/lower/json_calls.py:185-196`；文档 `docs/reference/compatibility.md:69` | 静态核对 | 第二参数仍只做类型采样，不生成表达式代码；文档明确签名为 `loads(text, sample)`，并要求 sample 为静态已知结构。真实 CPython `cls/object_hook/parse_int` 等自定义解码器能力仍不兼容。 |

## 第二轮新发现

### [P1] `enumerate()` 的 `start` 表达式仍先于可迭代对象求值

- **位置**：`src/lower/builtin2_a.py:172-191`
- **类别**：调用参数求值顺序 / 异常与副作用顺序
- **证据**：

  ```python
  def gen_enumerate_call(...):
      # Evaluate start before materializing source for pa_enumerate_list[_start].
      args = enumerate_effective_args(n)
      estart = e_const_int(m, f, 0)
      if len(args) == 2:
          ...
          sv = gen_expr(m, f, env, args[1])
          estart = coerce(...)
      ...
      x = seq_as_list_lower(m, f, env, args[0], se)
  ```

  CPython 按源码顺序先求位置参数 `iterable`，再求关键字参数 `start`。本机 3.13/3.14 实测：

  ```text
  enumerate-eval-order: ok result=[(10, 'a'), (11, 'b')]
  events=['iterable', 'start']
  ```

  因此当两个表达式都有副作用或会抛异常时，当前 lower 可能先执行 `start`。例如 `start` 中先打印/修改全局状态，而 `iterable` 随后抛异常，可观察顺序和异常传播均与 CPython 不同。

  `for ... in enumerate(...)` 的直接优化路径还会因关键字参数存在而关闭：`src/lower/for_cls.py:1146-1155` 中 `call_no_keywords(iter_n)` 为假后回退到通用调用 lowering；该通用路径最终同样进入 `gen_enumerate_call()`，所以不会绕过此顺序问题。`sum()` 没有相同问题：其生成器、普通序列和标量循环路径均先处理 `args[0]`，再处理 `start`（`builtin3.py:27-37`、`45-67`、`builtin2_a.py:373-381`）。

- **触发场景**：

  ```python
  def source():
      print("iterable")
      raise RuntimeError("source failed")

  def start():
      print("start")
      return 10

  list(enumerate(source(), start=start()))
  ```

  CPython 先输出 `iterable` 并传播 `RuntimeError`；当前生成代码的静态顺序会先求 `start`。

- **影响**：正常且无副作用的参数只影响指令生成顺序，不改变数值；但副作用顺序、资源申请/释放、日志和异常选择会与 CPython 不一致。该问题是第一轮“关键字被忽略”修复后仍保留的求值顺序缺口。
- **修复建议**：先对 `args[0]` 求值并保存，再处理 `start`；或在参数绑定阶段按 CPython 调用顺序生成所有参数，最后构造 `pa_enumerate_list[_start]`。同时增加带打印顺序的回归用例，覆盖表达式调用和 `for` 循环回退路径。
- **置信度**：高。参数顺序由当前源码直接证明，CPython 行为由独立脚本实测；未编译运行 PyAdamas。

### [P2] `enumerate()` / `sum()` 对空的 `**{}` 解包也直接拒绝

- **位置**：`src/lower/builtin2_a.py:135-153`，尤其是：

  ```python
  if lab == "keyword **:":
      unsup(fname + "() does not support ** unpacking")
  ```

- **类别**：CPython 边界差异 / 合法语法的编译期拒绝
- **证据**：

  `builtin_single_keyword()` 在检查具体的 `start=` 前，无条件拒绝任何 `keyword **:` 组。即使解包字典在编译期为空且不包含任何实际关键字，也会进入 `unsup()`。CPython 3.13/3.14 实测：

  ```text
  enumerate-empty-star-kwargs: ok result=[(0, 'a')]
  sum-empty-star-kwargs: ok result=1
  ```

- **触发场景**：

  ```python
  list(enumerate(["a"], **{}))
  sum([1], **{})
  ```

- **影响**：这是 fail-closed 的编译期错误，不会产生错误数值或内存破坏；但它拒绝了 CPython 接受的空关键字解包，且与“只支持 `start` 关键字”的报错信息相比，用户无法从错误中看出空字典本可忽略。动态 `**kwargs` 或非空字典仍属于未实现能力。
- **修复建议**：若 AST/类型信息可确认解包对象是静态空字典，可跳过该关键字组；否则保留当前拒绝，但错误信息可明确为“不支持 `**` 关键字解包”。不需要为任意动态映射实现完整关键字绑定。
- **置信度**：中。CPython 语义已实测；PyAdamas parser 是否将 `**{}` 保留为 `keyword **:` 组、以及空字典节点的具体形态，本轮未编译验证。按现有 parser 分组约定，代码路径成立的可能性高。

## 仍存疑 / 无法验证

1. **循环导入、相对导入和模块缓存仍未在本分区证实。** `src/lower/imports.py` 本轮确认仍主要承担类字段推断、外部写标记和 `pymod` 类 ABI/MRO 元数据；实际 `Import`/`ImportFrom` 名称解析、相对层级和循环导入部分初始化更可能在 `pymod*.py`、模块导入运行时或语义分析中。该跨分区线索需要对应文件的审计继续追踪。
2. **`cimport` 的 Windows 链接参数仍无法确认。** `src/lower/cimport.py:357-372` 对裸 `.lib` 名称生成 `-l<name>` 的问题在本轮未改动；是否能被实际链接器接受依赖 MSVC/lld-link/MinGW 配置。按约束未做构建或链接实验，因此未列为确定缺陷。
3. **第一轮 P2 的运行时异常文本、subprocess bytes 模式和 JSON `cls` 兼容性均未做 PyAdamas 执行验证。** 这些条目当前都有静态代码或官方兼容性文档支持；若后续允许运行生成二进制，建议优先验证 `dict.pop("missing")` 的 `exc.args`、`subprocess.run(text=False)` 的返回类型，以及 `json.loads` 对真实 decoder 类的诊断。
4. 本轮未发现 `listsuffix.py`、`sets.py` 迭代版本检查、`comp.py` 推导式作用域/短路、`io_calls.py` 文件迭代等区域在基线后的新改动；这些文件在 `5d4bc06f..HEAD` 中没有提交差异，未提交工作树也未修改它们。
