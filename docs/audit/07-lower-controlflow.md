# 07 lower 控制流 / 异步 / 借用检查

## 覆盖范围

- 深读并跟踪完整控制流路径的文件：`stmt_a.py`、`exc.py`、`raises.py`、`with_stmt.py`、`generator_frames.py`、`async_ops.py`、`async_calls.py`、`borrow.py`、`closure.py`、`vthread.py`、`fill.py`、`assertions.py`、`stmt2.py`、`coro.py`。
- 做函数/类结构扫描，并对高风险分支抽样阅读的文件：`stmt.py`、`match.py`、`gen.py`、`transport.py`、`ir.py`、`ir_a.py`。
- 上述 20 个指定文件均已纳入结构检查；未形成可报告缺陷的文件不代表“逐行证明无问题”，只表示本次静态审计没有找到满足证据标准的具体缺陷。
- 为核对异常对象 ABI，只读查看了 `runtime_selfhost_exc_finish.c`、`runtime_selfhost_task_finish.c` 的相关运行时实现；未修改仓库，未执行会写入 `build/` 的编译命令。CPython 参考行为使用系统解释器做了只读小实验。

## 发现

### [P1] `with` 目标赋值抛异常时，`__exit__` 尚未注册，清理协议被跳过

- **位置**：
  - `src/lower/with_stmt.py:619-640`（同步 `with`）
  - `src/lower/with_stmt.py:530-552`（`async with`）
- **类别**：静默错误 / 异常路径资源清理缺失
- **证据**：

  同步路径先调用 `__enter__`，随后立即给目标赋值；异常处理器和 `with` cleanup 是在赋值之后才安装、入栈：

  ```python
  ev: int = e_vcall(m, f, en_slot, en_ret, [mgr_v])
  if is_heap(m.imports, en_ret):
      rc_temp_push(m, f, ev)
  if tgt != "":
      gen_assign_to(m, f, env, with_name_node(tgt), ev, en_ret)

  hs: int = e_push_handler(m, f)
  sj: int = e_setjmp_handler(m, f, hs)
  ...
  clean_push(f, "with", hs, [])
  with_save_info(f, ms, int(info[3]), info[4], int(info[5]))
  ```

  `async with` 同样先 await `__aenter__`，再执行目标赋值，之后才 `e_push_handler`、`clean_push`：

  ```python
  entered: int = async_suspend_value(m, f, aw, info[2])
  if target != "":
      gen_assign_to(m, f, env, with_name_node(target), entered, info[2])
  ...
  hs: int = e_push_handler(m, f)
  ...
  clean_push(f, "awith", hs, [])
  ```

  因此，只要 `__enter__` 已成功返回，但目标赋值在解包、下标写入、属性写入等过程中抛出异常，异常展开时当前 `with` 还没有对应的 handler/cleanup entry，`emit_cleanup_exits()` 和 `gen_with_item()` 的异常 landing 都不会调用它的 `__exit__`/`__aexit__`。

  CPython 3.13 的只读对照实验确认：`__enter__` 成功后，即使异常发生在 `as` 目标的下标赋值中，`__exit__` 仍会收到该异常：

  ```text
  enter
  exit IndexError
  raised IndexError
  ```

- **触发场景**：

  ```python
  class CM:
      def __enter__(self):
          return 1

      def __exit__(self, et, ev, tb):
          print("exit", et.__name__)
          return False

  items = [0]
  with CM() as items[5]:
      pass
  ```

  更常见的是动态长度序列解包：

  ```python
  with CM() as (a, b):
      ...
  ```

  当 `__enter__` 返回的序列长度与目标不一致时，赋值阶段抛出 `ValueError`；属性或下标赋值也可能抛出 `AttributeError`、`IndexError`、`TypeError` 等。

- **影响**：
  - 文件、锁、网络连接、事务等上下文管理器的清理方法被跳过，可能造成句柄/锁/连接泄漏或事务未回滚。
  - `__exit__` 对赋值阶段异常的抑制、日志记录和转换逻辑也不会执行，最终异常传播路径与 CPython 不一致。
  - 对 `async with`，还可能导致异步锁、信号量或自定义异步资源在赋值异常时不释放。
- **修复建议**：在确认 `__enter__`/`__aenter__` 成功后、执行 `gen_assign_to()` 前安装异常 handler 并注册 cleanup；`__enter__` 自身失败时仍不应调用 `__exit__`。可通过“已进入”标志或两阶段 cleanup 保证只有进入成功后的异常路径调用退出协议。
- **置信度**：高。控制流顺序和 CPython 行为均已静态/只读运行确认；未实际编译 PyAdamas 二进制，因此没有验证最终生成的机器码。

### [P1] 自定义 `__exit__` / `__aexit__` 未收到真实异常对象，`exc_type`、`exc`、`traceback` 的 ABI 与 CPython 不一致

- **位置**：
  - `src/lower/with_stmt.py:404-420`（同步 `__exit__` 参数构造）
  - `src/lower/with_stmt.py:423-438`（调用 `__exit__`）
  - `src/lower/with_stmt.py:477-502`（异步 `__aexit__` 参数构造）
  - `src/lower/with_stmt.py:559-570`（异步异常 landing）
  - 对照：`src/lower/exc.py:283-300` 已在普通 `except` 绑定中使用 `pa_exc_accept_instance()`/`pa_exc_accept_value()` 获取真实异常值。
- **类别**：静默错误 / 异常协议与 ABI 不一致
- **证据**：

  异常路径上，第一个和第二个参数分别是新建的类型名字符串和异常消息字符串；第三个参数不是 traceback：

  ```python
  if exceptional == 1 and i == 0:
      ts = e_call_rt(m, f, "pa_exc_type_name", IR_STR, [])
      ...
      rc_temp_push_borrowed(m, f, ts)

  elif exceptional == 1 and i == 1:
      ms = e_call_rt(m, f, "pa_exc_message", IR_STR, [])
      ...
      rc_temp_push_borrowed(m, f, ms)

  else:
      nv = e_const_none(m, f)
      ...
      args.append(nv)
  ```

  异步路径同样只保存类型名和消息：

  ```python
  ts = awith_exception_slot(m, f, "pa_exc_type_name")
  msgs = awith_exception_slot(m, f, "pa_exc_message")
  active = e_call_rt(m, f, "pa_exc_accept", IR_STR, [])
  rc_dec(m, f, active)
  keep = awith_exit(m, f, ms, slot, info[4], argc, ts, msgs)
  ```

  因此，未标注或使用 `object` 形参的自定义退出方法，其 `exc_type` 实际是 `str`，`exc` 实际也是消息 `str`，traceback 位置为 `None`（若形参被推断/标注为 `int`，`None` 还可能按当前转换规则变成整数 0）。这与 CPython 的 `(type, exception_instance, traceback)` 协议不同。

- **触发场景**：

  ```python
  class CM:
      def __exit__(self, exc_type, exc, tb):
          if isinstance(exc, ValueError):
              print("value error")
              return True
          return False

  with CM():
      raise ValueError("boom")
  ```

  CPython 会进入 `isinstance(exc, ValueError)` 为真的分支；当前 lower 传入的是消息字符串 `"boom"`，该判断为假，且返回值为 `False`，异常继续传播。依赖异常对象属性、异常类型层级、`__cause__`、traceback 或 `isinstance()` 的 `__exit__` 逻辑都会得到错误结果。

- **影响**：
  - 上下文管理器无法根据真实异常类型或异常字段决定是否抑制、转换、记录或回滚。
  - 异常对象上的自定义属性、链式异常和 traceback 信息丢失；现有测试只覆盖了 `str`/`int` 形式的简化参数（如 `tests/run/with_class_ctx.py`），没有覆盖真实异常 introspection。
  - 若项目当前只支持“类型名 + 消息”的受限模型，也应在类型检查或 lower 阶段明确拒绝真实异常对象形参/操作，而不是静默生成不匹配的调用约定。
- **修复建议**：在异常 landing 中按异常是否为 rich/flat 分别使用 `pa_exc_accept_instance()` 或 `pa_exc_accept_value()`，把异常对象、类型对象和可用 traceback 信息按 `__exit__` ABI 传入；调用结束后释放调用方引用。若暂时不支持 traceback 或 rich exception 字段，应显式 `unsup()` 并给出可诊断错误。
- **置信度**：高（参数构造和运行时函数签名的静态证据明确）。严重度为 P1 的前提是把 `with` 协议视为完整 CPython 兼容面；若该简化 ABI 是有意限定的子集，则应降级为“缺少 fail-closed 诊断的 P2 兼容性缺口”。

### [P2] 自定义 rich 异常执行 `raise e from cause` 时，显式 cause 未传入抛出路径

- **位置**：`src/lower/stmt2.py:93-106`
- **类别**：静默错误 / 异常链元数据错误
- **证据**：

  rich 异常实例分支会求值 cause，但返回值被丢弃；随后 `pa_raise_instance` 只接收异常实例和类型名：

  ```python
  if ((cix >= 0 and ... rich == 1) or
      (module_ci >= 0 and ... rich == 1)):
      inst = gen_expr(m, f, env, exc)
      if has_cause == 1:
          raise_cause_v(m, f, env, cause)
      key: str = exc_local_key(m, ty)
      ...
      e_call_rt_void(m, f, "pa_raise_instance", [inst, nv0])
      return
  ```

  相比之下，flat 异常分支会把 `cause0` 传给 `pa_raise_value_from` 一类运行时入口（`stmt2.py:116-119`）：

  ```python
  cause0: int = e_const_int(m, f, 0)
  if has_cause == 1:
      cause0 = raise_cause_v(m, f, env, cause)
  e_call_rt_void(m, f, raise_rt_name(f), [obj0, cause0])
  ```

  `raise_cause_v()` 对真实异常主要做类型校验并原样返回，`None` 转换为哨兵 `1`；它本身不把 cause 关联到待抛出的 rich 实例。因此 rich 路径缺少设置 `__cause__`、`__suppress_context__` 或调用 cause-aware raise API 的步骤。

- **触发场景**：

  ```python
  class MyError(Exception):
      def __init__(self, code):
          super().__init__("error")
          self.code = code

  try:
      raise ValueError("inner")
  except ValueError as inner:
      raise MyError(42) from inner
  ```

  当 `MyError` 因自定义 `__init__`/字段而被归类为 rich exception 时，抛出的新异常不会记录显式 cause，也不会按 `raise ... from` 的语义抑制隐式 context。

- **影响**：
  - 异常链打印、`exc.__cause__`、`exc.__suppress_context__` 以及依赖 cause 的错误处理与 CPython 不一致。
  - 通常不直接造成内存破坏或控制流跳转错误，因此定为 P2；但对结构化错误诊断和重试/聚合逻辑可能产生实际影响。
- **修复建议**：为 rich exception 增加 cause-aware 抛出路径，或在 `pa_raise_instance_prep()` 之后、`longjmp` 之前设置 cause 与 suppress 状态；需要正确处理 cause 的额外引用、`None` 哨兵和与隐式 context 的优先级。
- **置信度**：高（lower 调用序列和 flat/rich 分支差异明确）；未运行 PyAdamas 编译验证最终异常对象字段。

## 备注 / 待验证线索

- `src/lower/with_stmt.py:457`、`524-530`、`538-540`、`481-484` 把 `asyncio.Event` 作为特殊异步上下文管理器处理：enter 使用 `pa_event_wait`，exit 对非 Lock/Semaphore 情况回退到 `pa_lock_release`。系统 CPython 3.13 的 `asyncio.Event` 没有 `__aenter__`/`__aexit__`（只读检查确认）。这条路径是否可达取决于类型检查和内置模块元数据是否提前拒绝 `async with asyncio.Event()`；若可达，会产生与 CPython 不同的运行时行为或错误类型。因未验证 typecheck/stdlib 元数据，未列为正式发现。
- 异常路径上的临时字符串引用计数未发现确定性泄漏：`with_emit_exit_call()` 对 `pa_exc_type_name()`/`pa_exc_message()` 的结果调用了 `rc_temp_push_borrowed()`，同步异常 landing 还会经过 `pa_handler_leave()`/handler mark 清理；异步路径在 `awith_exit()` 后显式释放两个 slot（`with_stmt.py:568-570`）。
- 生成器/协程的 `finally`、`aclose()`、`throw()` 与 `async with` 交错时，代码对不可暂停的异步清理使用显式 `unsup()`（如 `generator_frames.py:1053-1065`、`1020-1021`）。这属于 fail-closed 限制，而不是已确认的错误释放；本次未找到可证明的 double-free/UAF。
- 借用分析 `borrow.py` 对用户调用、未白名单 runtime call、`index.set`/`field.set`、generator/coro、异常 handler、取地址和用户类值均采取整体放弃优化的保守策略；未发现能在这些前提之外证明成立的错误元素释放。
- 本次没有发现可形成报告的 P0 内存破坏、越界或并发数据竞争；但这只覆盖指定 lower 文件及其直接调用的运行时 ABI 线索，不代表 runtime/stdlib/backend 整体无缺陷。
