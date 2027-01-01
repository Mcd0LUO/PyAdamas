# 05 lower 调用、参数、推断与序列操作（第二轮）

## 覆盖范围

- 复审文件仍限定为 `src/lower/` 下：
  `call.py`、`call_a.py`、`call_b.py`、`call_c.py`、`call_gen.py`、`call2.py`、
  `infer.py`、`container_inference.py`、`promote.py`、`methodargs.py`、
  `indirect.py`、`sequence_ops.py`。
- 只读抽样了 `src/lower/arg_plan.py`、`src/lower/methodargs.py`、
  `src/typecheck/methods.py`，用于确认星号参数、关键字和类型检查的前置条件；未审计这些文件的无关逻辑。
- 基线 `5d4bc06f..HEAD=8aecaa18` 中，本分区只有 4 个文件发生变化：

  | 文件 | 改动量 | 主要内容 |
  |---|---:|---|
  | `src/lower/call.py` | +6/-0 | Optional 实参类型放宽；file 方法关键字 fail-closed |
  | `src/lower/call2.py` | +20/-0 | dict/bytes 关键字拒绝；动态 `*args` 尾部切片 |
  | `src/lower/call_gen.py` | +2/-0 | bytes 关键字拒绝 |
  | `src/lower/indirect.py` | +42/-2 | 间接函数值路径的 positional-only 槽位、tuple/list 尾部入 `*args` |

- 当前工作树中，上述 12 个 lower 文件没有未提交修改；`src/lower/intbytes.py`
  虽有未提交改动，但不属于本分区，未审查。
- 运行的轻量脚本：
  `docs/audit/round-2/scripts/05-lower-call/verify_cpython_semantics.py`
  。仅使用宿主 CPython 3.13.16 标准库，不导入 PyAdamas 产物、不编译、不写仓库其他位置。
- 未运行 gate、测试套件、构建、`--merge` 或任何 PyAdamas 二进制；以下运行时结论均为
  CPython 语义对照，PyAdamas 自身的端到端行为仍需构建后确认。

## 第一轮发现复核

本轮统计：第一轮正式 P1 共 **2** 条，状态为 **部分修复 1 条、已变化 1 条**；
没有正式编号的 P2。另复核第一轮末尾 2 条“备注/待验证线索”：
**仍存在 1 条、已变化 1 条**。

因此按全部 4 行复核表统计：**已修复 0、部分修复 1、仍存在 1、已变化 2、无法确认 0**。
其中“已变化”的 P1-01 同时包含严重度修正：原报告把 CPython 非法关键字调用当成了合法调用。

| 编号 | 第一轮级别 | 标题 | 第二轮状态 | 现行证据（file:line） | 验证方式 | 备注 |
|---|---|---|---|---|---|---|
| P1-01 | P1（本轮建议降为 P2 错误处理/兼容性） | 多个内建方法专用 lower 忽略关键字参数 | **已变化**：从“静默忽略”改为编译期 `unsup` 拒绝；但第一轮所述“合法关键字”前提不成立 | `src/lower/call2.py:136-138`、`152-153`、`245-246`；`src/lower/call.py:205-206`、`231-232`、`245-246`；`src/lower/call_gen.py:134-135`。拒绝用例：`tests/unsupported/dict_get_keyword.py:1-4`、`tests/unsupported/file_seek_keyword.py:1-4`、`tests/unsupported/bytes_find_keyword.py:1-4` | 静态核对 + 宿主 CPython 脚本实测 | `dict.get(key, default=...)`、`file.seek(pos, whence=...)`、`bytes.find/count/replace` 的这些可选参数在 CPython 3.13 中均为 positional-only；直接传关键字或 `**mapping` 都会抛 `TypeError`。因此当前编译期拒绝与 CPython 的“非法调用”方向一致，不再产生错误默认值。差异是 PyAdamas 在编译期报错，而 CPython 在运行时抛异常；这属于错误时机/诊断兼容性，而非合法 Python 程序的静默错值。用户自定义函数、普通方法的关键字绑定不在此结论内。 |
| P1-02 | P1 | 未知元素类型动态 `*args` 后接位置参数时，尾部元素可能丢失；短序列可能提前越界 | **部分修复**：超长序列尾部已补入 `*args`；“序列不足且后续显式参数补位”的残余仍在 | 直接函数路径：`src/lower/call2.py:818-856`；方法路径：`src/lower/methodargs.py:441-477`、尾部转换 `596-614`；间接函数值路径：`src/lower/indirect.py:241-307`。未知类型不合并：`src/lower/call_b.py:306-320`；非末尾 `*args` 不启用 deferred：`src/lower/arg_plan.py:18-22`。回归：`tests/run/call_varargs_tail.py:1-41` | 静态调用链 + CPython 脚本；未运行 PyAdamas 编译产物 | 新增切片逻辑解决“固定参数填满后，多余元素未进入 `*args`”的主问题。但 `while pos_i < npos` 仍按目标固定槽位数持续 `e_index_get`，没有先判断动态序列长度，也没有为后续显式位置参数预留槽位。CPython 实测 `two(*[1], 2) == (1, 2, ())`、`optional(*[1], 3) == (1, 3, ())`。当序列是静态未知元素类型、被调函数有 `*args`、且星号后还有显式位置参数时，仍可能在处理后续字面量前越界，或把后续参数错误追加到 `*args`。若元素类型已推断为 `int` 等具体类型，`positional_segments` 会合并参数并可能走 `fixed_star`；现有回归中的短序列用例因此不能证明“未知元素 + 不足序列”分支已覆盖。 |
| 备注 1 | 未正式定级（推断能力线索） | `lh_call_expect` 只看位置参数，关键字传入的空容器缺少反向元素证据 | **仍存在**（但仍未证实会产生静默错值） | `src/lower/container_inference.py:269-305`：函数分支 `273-286` 与方法分支 `287-306` 均只遍历 `args`；调用点收集位置组在 `339-342`。`src/lower/container_inference.py` 自 `5d4bc06f` 以来无改动 | 静态核对；未构造并编译 PyAdamas 用例 | `f(items=[])` 这类关键字实参不会通过该函数获得容器元素推断证据。当前未知容器通常仍走动态路径，因此不能定性为确定的错误值；更像类型推断/候选类型填充缺口，可能表现为额外类型错误、动态转换或未优化的运行时路径。建议后续用 `def f(xs: list[int]) -> None` 与 `f(items=[])` 组合做端到端确认。 |
| 备注 2 | 未正式定级（类型检查线索） | 内建方法关键字名/重复关键字校验不完整 | **已变化**：lower 已对本轮列出的 positional-only 方法统一 fail-closed；通用类型检查也存在关键字和 positional-only 校验，但未证明所有内建签名都进入该路径 | lower 证据同 P1-01。通用签名校验：`src/typecheck/methods.py:869-923` 收集关键字，`972-1054` 校验重复关键字、未知关键字、positional-only 关键字及缺失参数；`src/typecheck/main.py:2-60` 对函数/方法调用调用 `check_call_sig` | 静态核对 + CPython 语义脚本；未运行 PyAdamas 类型检查/构建 | 对本轮列出的 `dict.get`、file、bytes 方法，即使类型检查未识别关键字，lower 也会拒绝，因而不再存在第一轮描述的静默忽略。但“所有内建方法签名是否都带正确 `posonly`/关键字信息”没有做全量验证；`**dict` 的关键字合并路径也未在本分区端到端运行。 |

第一轮“已审但未形成确认缺陷”的方向本轮复核如下：

- `promote.py:73-104` 的 `int/bool -> float` 容器转换仍只处理明确数值元素；`unknown` 元素不会被当作可直接 reinterpret 的数值，未发现把整数位模式误读为 double 的新路径。
- `infer.py`、`sequence_ops.py` 自基线以来无改动；本轮未发现可确认的切片/拼接/重复静默错误。运行时切片边界、负索引和引用计数实现位于本分区之外，仍需构建/运行验证。
- `call.py:110-113` 新增的 Optional 实参放宽仅在**目标形参本身是 `Optional[T]`** 时接受 `None`、`T` 或 `T|None`；静态条件没有把 `None` 放行给非 Optional 形参。未发现新的误放行缺陷。

## 第二轮新发现

本轮未发现新的 P0 或 P1。以下 2 条为 P2 级边界/兼容性或旧回退路径隐患；第 1 条与 P1-02 的修复边界直接相关，第 2 条置信度较低，因为默认调用绑定主路径可能已提前接管。

### [P2] 未知元素动态序列展开到具体元素类型的 `*args` 时，尾部切片后仍可能整体转换失败

- **位置**：
  - `src/lower/call2.py:843-856`
  - `src/lower/methodargs.py:465-476`、`596-614`
  - `src/lower/indirect.py:295-307`
  - 类型转换限制：`src/lower/promote.py:77-83`、`99-104`
- **类别**：兼容性 / 动态容器转换 / fail-closed 边界。
- **证据**：新增尾部逻辑会把剩余序列切片后交给 `meth_star_extend`：

  ```python
  rs = e_call_rt(m, f, "pa_list_slice", stt,
                 [s, e_const_int(m, f, idx2),
                  e_const_int(m, f, INT64_MIN_V),
                  e_const_int(m, f, 1)])
  ...
  meth_star_extend(m, f, vlist, rs, stt, ety, vty, lty)
  ```

  `meth_star_extend` 只允许目标元素为 `unknown`、类继承 upcast，或通过 `promote_container` 转换。对于 `list[unknown] -> list[float]`（或其他非数值的具体目标元素类型），`promote_container` 没有 unknown 元素转换分支，返回 `-1`，随后：

  ```python
  if conv < 0:
      unsup("cannot expand " + stt + " into '*args' of " + lty)
  ```

  因此，当被展开序列的静态元素类型是 `unknown`、被调函数的 `*args` 是具体类型，并且进入该固定参数填充/尾部路径时，即使运行时元素实际为合法的 `float`/`int`，也可能在编译期得到 unsupported。切片为空时，当前代码仍会调用一次 `meth_star_extend`，所以该限制并不只在“确有尾部元素”时触发。

- **触发场景**：

  ```python
  def f(a: float, *rest: float) -> None: ...

  def g(xs: list) -> None:
      f(*xs)
  ```

  若 PyAdamas 将裸 `list` 保留为 `list[unknown]`，且该调用未被具体类型推断、`fixed_star` 或其他统一绑定路径接管，就可能到达上述拒绝路径。CPython 不检查形参注解，实际 `int`/`float` 值可以传入。

- **影响**：不会静默产生错误数值；失败方式是编译期 `unsup`。但它可能把 CPython 接受的动态异构/数值序列程序拒绝，且固定参数可能已有逐元素 coerce、尾部 `*args` 却缺少对应运行时元素转换，形成同一调用内的支持不对称。
- **修复建议**：若产品目标是支持动态 `list` 展开到具体数值 `*args`，应在尾部追加前增加逐元素运行时转换/装箱与类型检查，或在错误信息中明确该静态类型限制；若暂不支持，应在兼容性文档中记录“unknown 容器展开到具体 `*args` 元素类型”的限制，避免把它当作已完整修复的 `*args` 绑定。
- **置信度**：中。静态类型分支和 fail-closed 路径明确；但裸 `list` 是否总会被容器推断细化、该分支是否能在真实函数签名和调用形态下到达，未通过 PyAdamas 编译验证。

### [P2] 旧 indirect 函数值回退在 `*args` 与 keyword-only 默认参数共存时，存在 ABI 顺序和 `*args` 类型索引风险

- **位置**：
  - `src/lower/indirect.py:155-198`（meta、`wf`、`nfix`、`lty`）
  - `src/lower/indirect.py:239-307`（位置参数、`fill_end=npos`、尾部入 `vlist`）
  - `src/lower/indirect.py:339-362`（keyword-only 默认值与最终 `vlist` 追加）
  - 对照正确 ABI 重排：`src/lower/methodargs.py:67-87`、`562-594`；直接绑定的插入位置：`src/lower/call2.py:927-959`
- **类别**：调用 ABI / 关键字默认参数 / 间接分派。
- **证据**：`gen_indirect_value_call` 使用源顺序的 `wf`，但只把位置槽停止在 `npos`：

  ```python
  fill_end: int = nfix
  if dfi > 0 and m.policy.call_binding:
      fill_end = npos
  ```

  对 keyword-only 参数，默认值随后在 `339-344` 行写入 `avf`；函数末尾又在 `356-362` 行把 `vlist` 追加到 `avf`：

  ```python
  if pos_i < nfix and dfi > 0:
      while pos_i < nfix:
          ...
          avf.append(...)
  ...
  if dfi > 0 and hv == 1:
      ...
      avf.append(vlist)
  ```

  因而在“位置参数 + `*args` + keyword-only 默认参数”的源签名下，旧路径最终参数顺序可能是位置参数、keyword-only 默认值、`*args` list；而直接绑定路径的最终 ABI 是位置参数、`*args` list、keyword-only 值。与此同时，`lty = wf[npos + nkw]`（`indirect.py:209-214`）在 `*args` 后还有 keyword-only 参数时，可能取到最后一个 keyword-only 形参类型，而不是 `*args` 的 `list[T]` 类型。

  `meth_abi_order` 的注释和实现明确把源顺序 `(pos, *args, kwonly, **kwargs)` 转为内部绑定顺序；直接路径也在 `call2.py:943-949` 将 `vlist` 插入 `npos`。旧 indirect 路径没有调用该重排。

- **触发场景**：静态类型不完全匹配、回调默认值候选或函数值分派未被 `gen_call_bind`/`bind_dynamic_value` 提前接管，而实际目标是带 `*args` 和 keyword-only 默认参数的函数值；调用不带显式关键字，但依赖 keyword-only 默认值。例如：

  ```python
  def f(a: int, *rest: int, k: str = "x") -> None: ...

  g = f
  g(1, 2, 3)
  ```

- **影响**：若该旧回退确实可达，可能把 `*args` 列表放在 keyword-only 标量之后，或按错误的容器类型创建/扩展列表，造成 ABI 错位、类型错误或运行时异常。当前未观察到静默输出错误的直接复现。
- **修复建议**：若保留 `gen_indirect_value_call` 作为 fallback，应复用 `meth_abi_order`/`fn_meta` 生成的参数顺序和 `*args` 类型索引；keyword-only 默认值应进入独立的关键字槽或按最终 ABI 插入，而不是在 `vlist` 之后追加。更稳妥的做法是在 `hv == 1 and nkw > 0` 且没有完整关键字绑定能力时显式 `unsup`，避免生成错误 ABI。
- **置信度**：低到中。代码顺序和索引风险成立，但默认 `call_binding=True` 下，简单函数值赋值通常会经 `src/lower/call_a.py:16-24` 或 `src/lower/call_b.py:64-79` 进入 `gen_call_bind`；导入函数的 `*args`/默认参数也可能在 `indirect.py:186-195` 提前拒绝。需要构造无法被直接绑定或 callback default 路径接管的真实函数值/导入签名，才能确认该 fallback 的可达性和实际异常表现。

## 仍存疑 / 无法验证

1. **P1-02 短星号序列的真实运行时行为未验证**：没有编译/运行 PyAdamas，无法确认越界读取是触发运行时 bounds error、返回哨兵值，还是被后续参数覆盖。`e_index_get` 的运行时语义和是否有长度检查位于本分区之外。
2. **未知类型的可达性未端到端确认**：裸 `list`、`list[unknown]`、函数参数推断、`positional_segments` 合并、`fixed_star` 与 `meth_star_extend` 之间的实际选择，需要用 PyAdamas 编译最小用例确认。现有 `tests/run/call_varargs_tail.py` 覆盖了推断为具体元素类型的长/短序列，但不能单独证明未知元素分支。
3. **P2-1 的类型检查放行情况未运行验证**：`src/typecheck/methods.py:890-923` 对未知星号序列设置 `star_unknown=1` 并跳过 `check_call_sig`；这提示类型检查可能不会拦截“未知序列展开到具体 `*args`”的签名不匹配，但实际 typecheck 输出和 lower 诊断顺序未运行。
4. **P2-2 旧 indirect fallback 的可达性未确认**：默认调用绑定可能已接管普通局部函数值；只有在函数签名推断不一致、导入回调/默认参数特殊形态或关闭 `call_binding` 等条件下才可能进入。需要构建后通过实际 IR/调用路径或新增回归用例确认。
5. **关键字校验的全量内建覆盖未完成**：本轮只独立确认 `dict.get`、file seek、bytes `find/count/replace` 的 CPython positional-only 语义和 lower 拒绝。其他内建方法、`**kwargs` 与 positional-only 参数组合、重复关键字的诊断时机仍需测试矩阵。
6. **容器关键字推断线索未形成错值结论**：`f(items=[])` 缺少反向元素证据是否只导致额外类型错误、动态降级或真实错误布局，需要端到端编译和运行；本轮没有把它升级为 P1/P2 确认缺陷。
7. **RC/借用和运行时切片边界**：新增尾部逻辑对源序列使用 borrowed temp 引用、向 `*args` 列表扩展；静态看与既有方法路径一致，但 `pa_list_slice`、`pa_list_extend` 的元素引用计数、负索引/步长和越界行为不在本次 12 个 lower 文件内，未做运行时或 C 实现审计。
8. **未提交的 `src/lower/intbytes.py` 不在范围**：它属于其他分区，本轮没有审查其修改或测试。
