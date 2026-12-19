# 133 — R60 T-COV covasync3：B07 async 余项第二波（spill/任意位置 await、asyncio 原语方法表、协程控制流）（2026-12-12）

> 轨：T-COV / covasync3。基线 master `67e220a6`（M2 85.7%（419/489）、canonical 513/513、corpus accepted 211/748）；分支 `p60-cov-async3`。
> 结论：**B07 async 从「整句位置 await + 字节级最小协程」推进到「任意表达式位置 await（spill）+ asyncio 原语方法表 + 协程控制流（while/for-range/raise/try/with）」**——canonical **513→518/518**（新增 5 例 IR+asm 逐字节 + run-ok），corpus accepted **211→212/748**（解锁 `136_async_queue_float.py`，IR+asm 逐字节）；其余 28 例 async 语料的阻断项逐条记录（§5，全部在 B07 之外或未建模的 asyncgen/async with/try-await）。

## 1. 实跑数字（本 worktree；stage0 = 主仓库 `build/lead/pyadamas`）

| 指标 | 结果 | 口径 |
|---|---|---|
| canonical | **518/518**（IR+asm 逐字节；561,969 行 asm） | `bash tools/selfhost_asm_diff.sh <stage0> --canonical --run-sample 5`（pass=518 fail=0 ir_ok=518 runtime_sampled=414 runtime_ok=104） |
| 新增 canonical | **+5**：`async_await_expr.py`（跨挂起 spill/嵌套 await）、`async_prim_methods.py`（Event/Lock/Queue/Semaphore 注解+方法）、`async_loop_expr.py`（while/for-range + 循环内 await）、`async_try_raise.py`（raise + try/except）、`async_with_stmt.py`（普通 with） | 5/5 IR+asm 逐字节 + RUN-OK（stdout 与 CPython 逐字节） |
| corpus accepted | **212/748**（IR 202、asm 199；+1） | `python3 tools/selfhost_corpus_gaps.py --pa-compiler <pc>`；解锁 `136_async_queue_float.py`（IR+asm 逐字节） |
| B07 首错仍 rejected | 28 例（首错分类见 §5） | 同上 |
| split 等价 | 通过（lower 组 29→**30 段**：新增 `lower_async2.py`；lower/asm 白名单指纹重算） | `python3 tools/selfhost_split_check.py` |
| check_size | 通过 | `bash tests/check_size.sh` |
| L5 自编译 accept 冒烟 | 通过：`selfhost_splice.py gen` 的 L5 拼合件（去重后）被 pa_compiler canonical 接受，产物 **88,197,859 字节** asm（43.1s） | `./pa_compiler l5work/amal/L5_full.py out.s --mode=canonical` |

**M2 口径（本轨不动 M2）**：新增 5 例均含 `gen.*` op，`--opt=pipe` 仍 fail-closed（`ir_model: unknown IR op 'gen.state'`）→ pipe 排除数 24→29、分母 513+5−29 = **489 不变**，M2 仍 419/489（85.7%）；本条验证了「24 例 pipe fail-closed 是 IR 文本模型缺口、与 lower 覆盖面无关」。

## 2. 建模内容（selfhost；runtime/C++ 零改动）

### 2.1 跨挂起 spill（`lower_gen.py`：`spill_across_suspends`，stage0 `lower/gen_spill.cpp` 移植）

- 背景：resume 每次调用重建 C 栈帧，await 后栈上 vreg 即失效；R57 子集靠「await 只在整句位置」规避，本波把它变成通用机制。
- 算法逐条对齐 C++：块内 use/def（读集 = 指令文本 `=` 右侧的 `%N`；无 dst 的全算读）→ 后继（挂起块的后继 = 续跑块，`state=K` 查 gen_states/gen_cont）→ 支配集（入口只支配自己，迭代收缩）→ live_in/live_out 不动点 → 对每个 `gen.await/gen.yield` 块取续跑块 live-in，并用**支配过滤**（vreg 非 SSA：只溢出「定义块支配挂起点」的值）→ 槽在帧体降级之后分配（命名槽/固定槽/体内临时槽之后，槽号与 stage0 同序）。
- 指令形态：挂起前 `_ = call.rt pa_rc_inc(%v)`（堆）或 `pa_rc_inc_unknown`（unknown）→ `store.slot sN, %v`，插入位置在**最后一个 `pa_rc_cleanup` 之前**；续跑块首插 `%v = load.slot sN`（行号 0，无 @ 注解）→ `_ = call.rt pa_rc_temp(%v)`（堆；unknown 用 `pa_rc_temp_unknown`）→ 堆槽再补 `%z = const.int 0` + `store.slot sN, %z`（槽不再持有引用）。
- 效果：await 可出现在任意子表达式（二元/比较/布尔/调用实参/嵌套 await），跨挂起活跃值自动落帧槽；canonical `async_await_expr.py` 覆盖 `1 + await f()`、`f(await g(), await h())`、`(await a()) + (await b())*2`、`print(await f(), await g())` 四形态 IR 逐字节。

### 2.2 asyncio 原语方法表（新段 `lower_async2.py`，stage0 `lower/method/method_native.cpp` 口径）

- 注解：`asyncio.Queue[T]`（→ `asyncio.Queue[T]`）、裸 `asyncio.Queue/Event/Lock/Semaphore/Timeout/TaskGroup`（→ stage0 type_name_impl 文本，裸 Queue = `asyncio.Queue[unknown]`）；`Coroutine[A,B,R]→coroutine[R]`、`Task[T]→task[T]`、`Future[T]→future[T]`、`AsyncGenerator[Y,S]→asyncgen[Y]`。
- 构造：`asyncio.Queue()` 的静态结果类型取标注目标（stage0 `pending_queue_ty_` 口径），`pa_queue_new(maxsize, queue_kind)` 两实参形态/顺序同 stage0（含 maxsize 默认 `const.int 0` 先发、第二实参在 asm 侧按 i1 截断丢弃的既有契约）。
- 方法（结果类型 + rt 直调，接收者先于实参求值）：Event `wait→future[bool]`/`set→None`/`is_set→bool`；Lock/Semaphore `acquire→future[bool]`/`release→None`/`locked→bool`；Queue `put→future[None]`（实参按元素类型 coerce，int→float 发 `convert`）/`get→future[T]`/`qsize`/`empty`/`full`/`join`/`task_done`/`put_nowait`/`get_nowait→T`（运行时机器字返回，非 unknown 元素域补 `mov` 静态类型 = stage0 `retype`）。
- asm：新增 18 个 rt 入口注册（普通 ABI，i1/i2/none），见 `asm_func.py` 段尾。
- 解锁：`136_async_queue_float.py`（Queue[float]/Queue[str] 注解 + put/get/put_nowait/get_nowait + 两处 print(await ...) 的 spill）IR+asm 逐字节。

### 2.3 协程控制流（`lower_stmt/lower_mod/lower_async`）

- **while / for-range**：stage0 对可挂起函数走 `is_generator` 分支——不建 `rc_mark` 水位（vreg 空洞都没有），循环入口/增量/else/end 改发 `cleanup_gen_mark`（帧 mark 槽）；range 上界 vreg 落临时槽（`stop_slot`）每轮条件重读。自举侧用 `coro_loop_mark_emit/coro_loop_clean/coro_loop_done/coro_stop_slot/coro_stop_load` 五助手切换（普通函数路径逐字节不变）。
- **augassign / raise**：直接走通用降级（协程与普通函数同形；raise 只是表达式+终止）。
- **try/except**：可挂起函数整体排除零开销 try（stage0 `collect_zero_cost_tries` 的永久降级），固定走老 setjmp 路径；`try_is_zero_cost` 的协程分支在 `gen_try` 拦截。
- **普通 with**：stage0 `stmt_with.cpp` 无 is_generator 分支，协程与普通函数同形。
- 边界（本轮仍 fail-closed）：`try/finally`（协程 close 路径重放 + `g.close`/handler rearm 未建模）、**含 await 的 try/with 体内**（需要挂起点 cleanup 快照 + `g.arm` 重挂）、非 range 的 `for`（序列迭代的协程水位/续跑未建模）、async with / async for / async def 里 yield（asyncgen 协议）。

## 3. 其余 async 语料 28 例阻断归因（R60 pa_compiler 首错）

| 类别 | 例 | 首错 / 依赖 |
|---|---|---|
| B08 同步生成器余项（不在 B07 内） | 118、153、154、307、94 | `next() on None` / `Yield outside generator` / `non-int return type generator[int]` → 这些文件的 sync def 生成器形态超出 R59 cov-gen 子集 |
| asyncgen / async for | 124、131、133、162、26、502、93、119、123、129、31、32 | `async function`（async def 含 yield / async for 依赖 asyncgen 协议）→ 未建模 |
| async with | 435、451、async_with_annotated | `async function` / 既有 `object` 注解类成员检查（`__aexit__` 的 `t: object`）先失败 → `async with` 未建模（`__aenter__/__aexit__` + 挂起快照） |
| try 内含 await | 503、568、30、25、27 等 | `async function` → 挂起点 handler 快照/close 块未建模（本轮只支持 try 内无 await） |
| 其它 | 24（with+for+raise+try 组合）、29/26（while+asyncfor+try+yield 组合） | 多缺口叠加 |

→ **负结论**：B07 剩余 28 例中以「asyncgen（async def+yield）+ async for」「async with」「try/finally 内 await」三类为主，均需 XL 级新机制（asyncgen 协议、`__aexit__` 清理快照、挂起点 handler 重挂/close 重放），不是本轮子集的线性延伸；本轮解锁上界就是 1 例（136）。

## 4. 新 canonical 用例（`tests/selfhost/asm_cases/`，5 例）

`async_await_expr.py`（任意位置 await + 跨挂起 spill）、`async_prim_methods.py`（Event/Lock/Queue/Semaphore + Queue[float]/Queue[str] 注解）、`async_loop_expr.py`（while/for-range，循环内含 await）、`async_try_raise.py`（raise + try/except）、`async_with_stmt.py`（普通 with）。全部 IR+asm 逐字节 + run-ok。

## 5. 坑（后续实现者必读）

- **1200 行硬限**：asyncio 原语表+注解+协程循环助手使 lower_async 超限，切出 `lower_async2.py` 段（manifest/split_check 的 lower 组 30 段；`lower_async2.py` 的位置在 lower_async 与 lower_gen 之间，函数在模块加载后解析，跨段前向引用无问题）。split 白名单 lower/asm 指纹已按实跑重算。
- 协程帧的循环水位是「不建 rc_mark」而不是「建了再删」：直接复用普通函数的 rc_mark_emit 会在 vreg 编号上多一个空洞 → IR 从循环后的每条指令开始全差。
- `Queue.get_nowait` 的 `retype` 必须发 `mov %v`（否则 float 元素按机器字当 int 打印错值，136 首轮就是这样 RUN-DIFF 成 `1` 而非 `1.0`）。
- asm 侧新增 rt 入口必须同时注册到 `GENERIC_RTS`（否则 `asm.py: error: unsupported call.rt: ...`）；pa_queue_new 的 i1 截断既有契约不要动。
- 协程 try 必须强制老 setjmp 路径（`gen_try` 先判 `f.is_coro`）：stage0 对 is_generator/is_coroutine 永久排除零开销 try，误走 zc 路径会静默发错 IR。

## 6. 闸门（本 worktree 实跑）

- `tools/selfhost_asm_diff.sh <stage0> --canonical --run-sample 5`：**518/518**（IR+asm 逐字节，0 fail；asm 561,969 行）；
- `tools/selfhost_corpus_gaps.py`：accepted **212/748**（IR 202 / asm 199）；
- `tools/selfhost_split_check.py`、`tests/check_size.sh`：通过；
- L5 自编译 accept 冒烟：通过（见 §1；fixedpoint/stage1 全套由 lead 批次末统一跑）。

## 7. 下一步建议

1. **挂起点 handler 快照 + close 重放**（try/finally 与 try 内 await）：`f.gen_states` 记录 cleanups、`g.close` 块、`g.close.dispatch`、正常/异常分发的 `g.arm` 重挂（`pa_handler_rearm` + setjmp）——一次解锁 503/568/30/25/27 的前置；
2. **asyncgen 协议**（async def+yield、`__anext__/asend/aclose`、async for）——覆盖 12 例；
3. **async with**（`__aenter__/__aexit__` + 挂起快照，stage0 `stmt_async.cpp`）——覆盖 435/451/async_with_annotated；
4. 顺带修既有「`t: object` 类成员注解」拒绝（430/451 的第一道墙，与本轮无关但卡住 async with 用例）。
