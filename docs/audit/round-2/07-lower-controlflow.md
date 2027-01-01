# 07 lower 控制流/异常/生成器/异步/借用检查（第二轮）

- 审计日期：2027-01-01
- 基线：`5d4bc06f..8aecaa18`，并核对当前工作树未提交改动
- 范围：`src/lower/` 下第一轮指定的 20 个文件；未修改源码、测试或构建产物

## 覆盖范围

第二轮重点复核 `5d4bc06f..HEAD` 中本分区的 9 个改动文件：

| 文件 | 主要变化 |
|---|---|
| `src/lower/with_stmt.py` | 同步 `__exit__` 真实异常类/异常值 ABI 的门控；复杂 `with as` 目标走编译期拒绝；异步路径仍使用字符串槽 |
| `src/lower/stmt2.py` | rich 异常执行 `raise e from cause` 时改为显式 `unsup()` |
| `src/lower/raises.py` | from-import rich 异常的 except 绑定类型改用模块限定的 `layouts[idx].ty`；新增 bytes 转字符串分支 |
| `src/lower/stmt.py` | 动态下标写入的 key/value 所有权处理；Optional 容器迭代类型收窄 |
| `src/lower/vthread.py` | 支持 `from module import func` 形式的 `go` 绑定 |
| `src/lower/borrow.py` | 将 `pa_class_eq_any` 加入纯运行时调用白名单 |
| `src/lower/gen.py` | 生成器表达式 walrus 提升出的 `Global`/`Nonlocal` 声明可被视为生成语句 |
| `src/lower/ir.py` | `type[...]` 比较改用 `pa_class_eq_any`，避免跨模块类包装器指针不同导致误判 |
| `src/lower/match.py` | 新增 `mt_scan_pat_names()` 辅助扫描函数 |

其余 `stmt_a.py`、`assertions.py`、`exc.py`、`fill.py`、`closure.py`、`generator_frames.py`、`coro.py`、`async_calls.py`、`async_ops.py`、`transport.py`、`ir_a.py` 在该区间没有提交级改动；第二轮对异常展开、生成器关闭、异步调用和借用分析的关键调用链做了回归扫描。

工作树中另有 `src/lower/intbytes.py` 修改，但它不在本轮指定的 20 个文件范围内，未纳入审计结论。

本轮运行的轻量脚本：

- `docs/audit/round-2/scripts/07-lower-controlflow/cpython_with_raise_semantics.py`
- 用途：用本机 CPython 3.13.16 对照验证复杂 `with` 目标赋值异常时的 `__exit__` 调用、`__exit__` 参数类型，以及 rich 异常 `raise ... from cause` 的 CPython 行为。
- 结果：4 组断言全部通过，输出 `all CPython reference assertions passed`。

这些脚本只证明 CPython 参考语义；由于本轮禁止编译/运行 PyAdamas 产物，未验证最终生成代码的运行时行为、引用计数或 ASan 结果。

## 第一轮发现复核

| 编号 | 第一轮级别 | 标题 | 第二轮状态 | 现行证据（file:line） | 验证方式 | 备注 |
|---|---|---|---|---|---|---|
| 07-1 | P1 | `with` 目标赋值异常时 `__exit__` 尚未注册 | **部分修复** | 复杂/下标/解包目标：`src/frontend/atom.py:318-324` 注入 `__pa_invalid_with_target__`；`src/lower/with_stmt.py:626-630` 对该 sentinel 调用 `unsup()`；回归测试 `tests/unsupported/with_complex_target.py`。简单名目标仍在 handler 前赋值：同步 `src/lower/with_stmt.py:655-671`，异步 `src/lower/with_stmt.py:572-580`。显式类型转换可在赋值时抛异常：`src/lower/stmt.py:597-602`、`src/lower/base_a.py:293-301`。 | 静态调用链；CPython 脚本验证下标/解包目标在 CPython 中会调用 `__exit__`。未运行 PyAdamas 二进制。 | 第一轮最常见的复杂目标场景已 fail-closed。窄残留是：简单局部名/全局名本身的普通写入通常不抛异常，但当 `__enter__`/`__aenter__` 返回动态或 `object` 值、目标有显式标量类型且运行时转换失败时，`pa_any_to_i64` 等转换仍可能在 `e_push_handler()` 前抛出。该残留的实际可达性取决于类型推断是否允许动态值进入显式标量边界；本轮未编译验证，当前严重度更接近 **P2**。`docs/reference/compatibility.md:37` 中“简单名 store 不能 raise”的表述没有覆盖编译器插入的运行时类型转换。 |
| 07-2 | P1 | 自定义 `__exit__`/`__aexit__` 未收到真实异常对象、traceback 缺失 | **部分修复** | 同步门控：`src/lower/with_stmt.py:407-459`。`language_gaps=1` 且第一参数为无注解/`unknown`/`object`/`Any` 时，第一参数使用 `pa_exc_class_obj()`；第二参数对 rich 异常使用 `pa_exc_accept_instance()`，其他异常使用 `pa_exc_accept_value(IR_EXC)`。门控默认值：`src/lower/imports.py:1046-1070`，无环境变量时由 dataclass/`traceback` import 启发式决定，`PYADAMAS_LANG_GAPS` 可显式覆盖。异步路径仍固定读取类型名和消息字符串：`src/lower/with_stmt.py:515-540`、`599-608`。第三参数在所有已读分支中均为 `None`/`e_const_none`：`src/lower/with_stmt.py:455-459`、`532-536`。 | 静态代码与运行时 ABI 阅读；CPython 脚本确认参考行为是真实类、异常实例和非 `None` traceback。未运行 PyAdamas 生成代码。 | 这是“条件性修复 + 已文档化限制”，不是完全修复：(1) 默认启发式关闭或显式 `PYADAMAS_LANG_GAPS=0` 时仍是旧字符串 ABI；(2) 标注为 `str`、普通内置异常名或非 rich 具体异常类的参数可能仍走字符串路径；(3) `async with __aexit__` 没有接入真实异常类/值；(4) traceback 对象仍未传递；(5) 异步生成器 `aclose()` 遇到可挂起的 `async with` 清理仍 fail-closed，见 `src/lower/generator_frames.py:1018-1021`，文档见 `docs/reference/compatibility.md:37,43`。现有 `tests/run/async_with_aexit_exception.py` 主要验证异常传播和临时字符串释放，没有断言 `__aexit__` 收到真实异常对象。 |
| 07-3 | P2 | rich 异常执行 `raise e from cause` 时 cause 被丢弃 | **已变化** | rich 分支现在显式拒绝 cause：`src/lower/stmt2.py:96-102`；回归测试 `tests/unsupported/rich_exception_from_cause.py`。flat 异常路径仍把 cause 传给 cause-aware 运行时入口：`src/lower/stmt2.py:116-121`。 | 静态阅读；CPython 脚本确认 CPython 会设置 `__cause__` 与 `__suppress_context__`。未运行 PyAdamas 二进制。 | 行为已从“静默丢失异常链”变为“编译期不支持”，不再产生错误的运行时异常元数据；但合法 CPython 程序仍会被拒绝。`docs/reference/compatibility.md:29,31` 仍笼统描述 `raise ... from cause` 可用，未明确 rich 异常例外，见第二轮新发现 N2。 |

### 第一轮备注的复核

- **`asyncio.Event` 特殊分支**：`src/lower/with_stmt.py:492-496` 仍把 `asyncio.Event` 识别为异步上下文管理器，`562-568` 调用 `pa_event_wait()`；非 Lock/Semaphore 的退出回退仍在 `519-521` 使用 `pa_sem_release()`。系统 CPython 3.13.16 中 `asyncio.Event` 没有 `__aenter__`/`__aexit__`。该分支是否可达仍取决于类型检查和 stdlib 元数据是否提前拒绝，本轮没有构建或运行，因此继续列为**无法确认的低置信线索**，不升级为正式缺陷。
- **异常路径字符串 RC**：同步 `with_emit_exit_call()` 仍对类型名/消息调用临时引用保持；异步 landing 在 `src/lower/with_stmt.py:605-608` 显式释放两个字符串槽。未发现新的确定性泄漏。
- **生成器/协程 `finally`、`aclose`、`throw`**：`src/lower/generator_frames.py:1012-1035` 对不可暂停的 `awith` 清理显式 `unsup()`；`src/lower/async_ops.py:840-843` 的显式 `aclose` 走 throw 分发。文档已把“`aclose` 不 await `async with __aexit__`”列为限制。未找到可证明的 double-free/UAF。
- **借用分析**：`borrow.py:21-37` 仅把 `pa_class_eq_any` 加入纯运行时调用白名单。原有“用户调用、容器写入、异常 handler、generator/coro 等场景整体放弃优化”的保守策略未发生实质改变；本轮仍未发现能在该保守前提之外证明的错误释放。
- **跨模块 rich 异常槽位**：`raises.py:517-549` 对 from-import rich 异常使用 `imports_ctx.layouts[idx].ty`，对本模块 rich 异常仍使用 `registry.items[cix].name`。静态方向与“后端按 layout 限定类型分类帧”的注释一致，但缺少跨模块异常运行测试/ASan 验证，不能视为已证明修复正确。

**正式发现统计：已修复 0 条；部分修复 2 条；仍存在 0 条；已变化 1 条；无法确认 0 条。** 另有 1 条第一轮低置信备注继续无法确认，若干异步生成器/异常 ABI 限制已文档化。

## 第二轮新发现

### [P2] unknown 接收者的动态下标写入在 `big -> int` 转换后可能丢失原始堆键引用，并截断大整数键

- **位置**：
  - `src/lower/stmt.py:446-461`
  - `src/lower/base_a.py:180-183`
  - `src/lower/sequence_ops.py:656-664`（`take_owned_fresh()` 的临时所有权转移语义）
  - `runtime/selfhost/dict_mod.py:1026-1038,1045-1053,1103-1104`
  - 类型可达性：`src/typecheck/expr.py:1035-1053` 对 `unknown`/union 接收者直接放行，不检查键类型。
- **类别**：RC/GC 引用计数泄漏；受限动态字典键语义不一致
- **证据**：

  `unknown` 字典下标写入会先对键做所有权保留，然后把键转换为 `IR_INT`，最后把转换后的标量传给 `pa_any_setindex()`：

  ```python
  ktu: str = expr_type(m, env, tg.kids[1])
  idx_u: int = gen_expr(m, f, env, tg.kids[1])
  # pa_dict_set takes one owned key reference; retain fresh heap keys.
  if take_owned_fresh(m, f, idx_u, ktu, dict_vty(f, idx_u)) == 0:
      if ktu == "unknown":
          rc_inc_unknown(m, f, idx_u)
      elif is_heap(m.imports, ktu) == 1:
          rc_inc(m, f, idx_u)
  idx_u = coerce(m, f, idx_u, ktu, IR_INT)
  ...
  e_call_rt_void(m, f, "pa_any_setindex", [base_u, idx_u, v])
  ```

  `big` 是堆类型（`src/shared/type_rules.py:200-203`，`src/lower/base_a.py:3-16`），而 `big -> int` 转换只是读取低 64 位，不释放输入：

  ```python
  def pa_big_to_i64(a: int) -> int:
      ...
      ad = _big_limbs(a)
      v: u64 = ad[0]
      if na >= 2:
          hi: u64 = ad[1]
          v = v | (hi << 32)
      ...
      return v
  ```

  字典插入新键时直接保存传入的 `key`，没有额外 `pa_rc_inc`；覆盖旧键时才按键所有权释放旧值（`runtime/selfhost/dict_mod.py:1026-1053`）。这说明 `pa_dict_set()` 依赖调用方转移一份键引用。

  对普通 `unknown` 键，`coerce()` 通常保持原动态字，`rc_inc_unknown()` 或临时栈转移与 `pa_dict_set()` 的消费语义匹配。但对具体 `big` 键，转换后的 `i64` 不再是原始堆对象：

  - 若原始 `big` 是表达式产生的临时值，`take_owned_fresh()` 已把它从临时栈移除；转换函数不释放它，`pa_any_setindex()`/`pa_dict_set()` 收到的是截断后的整数标量，因此原始 `big` 引用泄漏。
  - 若原始 `big` 来自已有变量，`take_owned_fresh()` 返回 0 后新增的 `rc_inc()` 没有对应的释放；转换和字典写入都不消费原始 `big`，同样形成一次额外引用。
  - 若运行时在 `pa_any_setindex()` 中因键域不支持而抛出异常，已经转移或增加的原始键引用也不会由该次字典写入释放。
  - 即使忽略 RC，`pa_big_to_i64()` 对超过 64 位的整数做截断；CPython 字典以完整 `big int` 的哈希/相等性作为键，因此该动态下标路径还可能产生错误的键映射或查找结果。

- **触发场景**：

  ```python
  # d 的静态类型为 unknown，或来自未标注的动态返回值；
  # k 经 cast_big()/内部 big 类型路径成为堆大整数。
  d[cast_big(10**100)] = value
  ```

  类型检查对 `unknown` 字典接收者不执行键类型约束，因此该组合可能进入 lower。普通 Python 整数字面量若仍被推断为机器整数、没有实际 `big` 堆表示，通常不触发；该问题依赖显式/内部大整数类型或运行时装箱路径。

- **影响**：
  - 窄触发条件下的堆内存/RC 泄漏和异常展开路径上的引用失衡；
  - 大整数动态字典键被截断，可能导致键冲突、查找错误或与 CPython 语义不一致。
  - 未观察到越界写、double-free 或 UAF；当前证据是引用计数与值表示不匹配。
- **修复建议**：
  1. 对“转换后传给容器的表示与原始堆键不同”的情况，在转换后显式释放原始键；新鲜临时值已被 `take` 移除时，不能再依赖语句末尾临时栈清理。
  2. 更彻底的方案是让 unknown 容器的下标写入保留原始动态键，使用能接受 `unknown`/boxed 键的运行时入口完成哈希、装箱和所有权转移，而不是先强制转成 `i64`。
  3. 如果运行时只支持 `int`/`str` 等键域，应在类型检查或 lower 阶段对 `big`、不可哈希类型等明确 `unsup()`，避免静默截断和 RC 路径分歧。
  4. 增加动态字典大整数键、覆盖写入、异常抛出和 RC 统计/ASan 测试；本轮按约束未构建或运行。
- **置信度**：**中**。RC 所有权和转换实现的静态证据较强，但“unknown 接收者 + 实际 big 键 + 可到达的 `cast_big`/装箱路径”尚未通过编译运行或 RC 统计确认；也可能存在未读到的后端转换释放、运行时装箱或类型收窄机制。

### [P2] rich 异常的 `raise ... from cause` 已 fail-closed，但兼容性文档仍称该语法受支持

- **位置**：
  - 实现：`src/lower/stmt2.py:96-102`
  - 回归测试：`tests/unsupported/rich_exception_from_cause.py`
  - 文档：`docs/reference/compatibility.md:29`、`docs/reference/compatibility.md:31`
- **类别**：工具链/文档不一致；合法 CPython 程序的编译期拒绝
- **证据**：

  rich 异常分支现在对显式 cause 直接拒绝：

  ```python
  if has_cause == 1:
      unsup("raise rich exception from cause")
  ```

  但兼容性表仍写着：

  > `raise ... from cause` records `__cause__`

  以及 rich 异常“支持字段、方法、`__init__`”等能力，未同时声明 rich 异常上的显式 cause 目前是 unsupported。

- **触发场景**：用户在自定义 rich 异常（含自定义 `__init__`/字段的异常类）的 `except` 中执行 `raise MyError(...) from cause`。
- **影响**：文档可能让用户预期异常链可用；实际得到编译期 unsupported 诊断。该行为不会静默生成错误 cause，但属于已确认的兼容性缺口和文档同步问题。
- **修复建议**：
  - 短期在兼容性表和 `docs/design/exceptions.md` 中明确“rich 异常 + 显式 cause 暂不支持；flat 异常路径仍可传递 cause”；
  - 长期可在 cause-aware raise 运行时入口中设置 `__cause__`、`__suppress_context__`，并正确处理 cause 的额外引用、`None` 哨兵和隐式 context 优先级。
- **置信度**：高（当前源码、测试和文档文本均已直接核对）。

## 仍存疑 / 无法验证

1. **第一轮 P1-1 的窄残留未实际复现**：需要构建 PyAdamas 后构造“动态返回值/`object` 返回类型 + 已标注 `int` 目标 + 运行时非法转换”的最小程序，确认 `pa_any_to_i64()` 抛出时 `__exit__`/`__aexit__` 是否确实未注册。本轮禁止编译和运行生成二进制。
2. **动态下标 `big` 键的 RC 泄漏未运行确认**：需要 RC 统计、泄漏检测或 ASan；还需确认 `cast_big()`、大整数字面量和运行时装箱在真实类型推断下是否会产生 `big` 键，并确认字典键域选择逻辑。
3. **异步 `__aexit__` 真实异常 ABI 与 traceback**：静态确认异步路径仍为字符串槽和 `None` traceback，但未运行异步异常、`__aexit__` 抑制/重抛、异常对象字段访问的完整测试。`async with` 的 `language_gaps` 门控也未在生成代码上验证。
4. **`asyncio.Event` 特殊分支可达性**：需要类型检查/stdlib 元数据测试确认 `async with asyncio.Event()` 是在 typecheck 阶段拒绝，还是会进入 `pa_event_wait()`/`pa_sem_release()` 分支。
5. **跨模块 rich 异常 except 绑定**：`raises.py:517-549` 使用模块限定 `layout.ty` 的方向合理，但未运行跨模块导入异常、except 绑定、`isinstance()` 和 RC 测试；本模块 rich 异常仍使用短名，是否需要同样规范化取决于后端帧分类和模块命名空间约定。
6. **生成器/异步生成器 close 与 `async with` 交错**：现有文档记录了“`aclose()` 不 await `__aexit__`”和异步生成器悬挂时不等待退出的限制；本轮没有执行取消、`athrow()`、`aclose()` 和 finally 挂起组合的运行时验证。
7. **借用分析保守性**：本轮没有发现可证明的 UAF/double-free，但 `borrow.py` 的保守放弃不能证明所有借用场景安全；异常 longjmp、生成器挂起/恢复和跨模块类包装器仍需专项 RC 压力测试。
8. 工作树中的 `src/lower/intbytes.py` 不在指定 20 个文件内，未审查；其未提交改动可能由其他分区负责。
