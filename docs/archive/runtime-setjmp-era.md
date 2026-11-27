# 运行时 · 异常（setjmp/longjmp 口径）

> **归档注记（2026-11-27）**
> - 原出处：`docs/runtime.md` 的 §异常（0.287–0.300 期的文档快照；内容实质上是 0.202 表驱动默认化之前的 setjmp 口径，一直没跟着更新）。
> - 口径：setjmp/longjmp + handler 记录；现行默认路径是 Itanium LSDA / personality 的表驱动展开（见 [../runtime.md](../runtime.md) 的 §异常）。
> - 为什么归档：这一段描述的是已被取代的旧机制，逐字保留供历史对照；归档后不再修改，需要更正历史事实时在文件头追加注记。

### 异常

异常不参与 RC/GC：handler 记录和异常对象都是 `malloc` 的普通内存。

- **handler 记录**：`{jmp_buf env; PyAdamasHandler* prev; int64_t mark; PyAdamasFrame* frame}`，
  `env` 必须在开头，生成代码把记录指针直接交给 `setjmp`。全局
  `handler_top` 维护 LIFO 链；`mark` 是压入时刻的临时值栈水位，
  `frame` 是压入时刻的帧栈顶。
- **帧记录**：普通函数在序言压一条 `PyAdamasFrame {prev; n; void* slots[]}`
  （槽地址数组），正常返回前弹栈，全局 `pa_frame_top` 串成链。
  `raise` 的 `exc_longjmp` 先调 `pa_frame_unwind(handler_top->frame)`
  沿链释放被跳过帧里持有引用的堆槽（先清空再 `rc_dec`，可重入），
  再 `longjmp`。生成器/协程的槽在堆帧里，由帧销毁负责，不压记录。
- **异常对象**：`{char* type; char* message}`，只保存内置异常名和消息。
  `pending_exc` 是待处理异常，`current_exc` 是当前 `except` 体正在处理
  的异常；`pa_exc_accept` / `pa_exc_done` 维护这层上下文。
- **匹配**：`pa_exc_matches` 按内置异常继承表（KeyError → LookupError
  → Exception 等）判断；未知名字默认按 Exception 子类处理。
- **展开**：landing pad 先 `pa_handler_leave` 弹出记录并
  `pa_rc_cleanup(mark)`，再分派。被跳过函数帧的局部引用已在
  `pa_frame_unwind` 里释放，不再依赖保守 GC 兜底。
- **未捕获**：打印 `PyAdamas: uncaught <type>: <message>` 后 `exit(1)`。
