# 128 — R57 T-COV covasync2：B07 async/await 最小协程子集（lower gen.* + asm gen 帧 ABI）（2026-12-12）

> 轨：T-COV / covasync2。基线 master `93b26608`，已 rebase 到 master `137fd866`；分支 `p427-covasync2`。
> 结论一句话：**B07 async/await 从「整体不可降级」推进到「最小协程子集全链逐字节」**——
> `asyncio_run_repeat.py` 成为第一个 IR+asm 逐字节的 B07 用例（rebase 后 accepted 174→175，
> B07 24→23），新增 canonical **7** 例（IR+asm 逐字节 + run-ok）；**6–10 例目标未达成**，
> 其余 23 例按依赖类别逐条记录（见 §4），全部卡在 B07 之外的桶（async 方法/asyncgen/
> async with/for/Task/Future/cancel/asyncio 模块类）。

## 1. 实跑数字（本 worktree，stage0=主仓库 build/lead/pyadamas）

| 指标 | 结果 | 口径 |
|---|---|---|
| canonical | **477/477**（rebase 后旧 470 + 新 7）IR+asm 逐字节，run-ok 477/477，498,676 行 asm | `bash tools/selfhost_asm_diff.sh <stage0> --canonical` |
| corpus accepted | **175/748**（IR 175、asm 175，accepted 全部逐字节；新 master 已修旧账 `vect_stride_scatter`）；新增 `asyncio_run_repeat.py` | `python3 tools/selfhost_corpus_gaps.py --pa-compiler <pc>` |
| B07 桶 | **24→23** | 同上（B07 首错 `async function`/`async method`） |
| 自写探针 | IR **16/16**、IR+asm **16/16** 逐字节 | 单 await/双 await/if 内 await/print(await)/多协程/asyncio.sleep |
| check_size | 通过（selfhost 各段 ≤1200：lower_mod 1200、lower_mod2 942、lower_async 612、lower_base 1198、asm_analysis 1195…） | `bash tests/check_size.sh` |
| split 等价 | 通过（lower 组 25 段；lower/asm/pa_compiler 三组后置改动指纹已登记） | `python3 tools/selfhost_split_check.py` |
| stage2 fixed-point | 见 §6（checkall --fixedpoint） | P1==P2 |

## 2. 建模内容（selfhost；runtime 零改动——C 运行期 rt_async.c/rt_gen.c 本来就有）

**lower（AST→IR 文本）**：

- 新增 `selfhost/lower_async.py` 段（R57；从 lower_mod2/lower_base 尾部切出，保各段 ≤1200）：
  协程状态机/asyncio run+sleep/gen 元数据侧通道/asyncio 调用分派；
- `precompute`：async def 占 **两个**函数槽（resume @fidx、创建包装 @fidx+1，stage0
  `compile_suspendable_function` 的 add_func 顺序），返回类型 `coroutine[T]`；
- `compile_async_fn`：resume 状态机 + wrapper。块分配顺序/命名与 stage0 一致：
  `g.entry/g.start/[体块]/g.await*/g.close.default/g.close.dispatch/g.dispatch/
  g.throw.dispatch/g.not.closing/g.disp/g.throw.arm/g.throw.disp`；槽顺序 = 形参 →
  局部（字典序）→ mark → exc_cur/exc_top/exc_tok →（return 首次出现时的返回槽）；
  state id 从 **1** 起；入口块指令在 body/close 之后发射（vreg 编号因此与 stage0 同序）；
- `gen.*` IR op 发射：`gen.new/gen.set/gen.state/gen.closing/gen.exc/gen.sent/
  gen.await/gen.done/gen.rethrow`（文本形态逐字符同 stage0 dump）；
- await 挂起点：`rc_inc`(所有权交 out) → `exc_leave` → `cleanup_gen_mark` → `gen.await`
  → 续跑块 `gen.sent`；语句级无 mark vreg（`is_generator` 口径），临时栈用 gen_mark 槽收尾；
- 协程内用户调用保持**间接** `call %callee(...)`（stage0 devirt 跳过可挂起函数；实证 p4/p6）；
- asyncio native 成员最小表：`run -> pa_asyncio_run`、`sleep -> pa_asyncio_sleep`（float coerce）；
- fail-closed 统一 `unsupported: async function`（保持 corpus_gaps B07 归桶口径）。

**asm（IR→x86-64）**：

- resume 函数的 **gen 帧 ABI**：序言 `pushq %r15; movq %rdi,%r15; subq pad`（%rdi =
  pa_gen_new 分配的堆帧）；命名槽 `8*(10+s)(%r15)`；只有 %r15 进 callee-saved；
  不压 PyAdamasFrame/不做命名槽提升/不落形参；尾声 `addq pad; popq %r15; ret` + CFI；
- `gen.new` 四实参（n_slots/resume/gcrel/frame_kind）与 `.LgengcrelN` 帧释放函数
  （槽种类 1=堆/2=unknown owned/3=exc_cur/4=exc_top 来自 lower 侧通道）；
- `gen.set`（基址 %rax + 值暂存 %rcx）、`gen.state/closing/exc`（0/40/64(%r15)）、
  `gen.sent`（16）、`gen.await/gen.yield`（值→24、state→0、await 置 status=3）、
  `gen.done`（值→24、status=1）、`gen.rethrow`（pa_coro_rethrow+ud2）；
- resume 无闭包 shim（闭包描述符 `.LclosN` 直指 `.LfN`）；wrapper 是普通函数（有 shim）；
- asm 符号 `$` → `_`（stage0 sanitize 口径）。

**侧通道**（IR dump 不含，canonical 进程内传递；纯 IR 模式 fail-closed）：
`lower_gen_meta()` 每生成器一行 `n_slots|resume_fidx|frame_kind|slot:kind,...`、
`lower_gen_func_flags()` 每函数 1=resume；pa_compiler 在 analyze 前 `apply_gen_meta(m)`。

## 3. 子集边界（fail-closed）

- 仅**模块级** async def（async 方法未建模：several B07 首错仍为 `async method`）；
- 体内无 try/with/finally/for/while/yield/raise/delete/match/嵌套 def/class；
- 形参/返回限标量域（int/bool/float/u64/None；堆形参/堆返回未建模）；
- await 仅允许「整句位置」：表达式语句、单名赋值 RHS、return、print(...) 直接实参；
  awaitable 仅模块级协程直接调用或 asyncio.sleep(...)；
- 跨挂起活跃值 spill（stage0 `spill_across_suspends` 的支配集/活性分析）未移植——
  上述位置形态下续跑块 live-in 为空（活值都在帧槽），实测 16/16 探针 + corpus 用例
  无需 spill；需要 spill 的形态（如 `x + await f()`）在子集外 fail-closed。

## 4. 其余 23 例 B07 逐类归因（新 pa_compiler 首错/依赖）

| 类别 | 例子 | 依赖（B07 之外） |
|---|---|---|
| async 方法（首错 `async method`） | 24_async、26_async_lang、435_async_with_exception、451_coroutine_cancel_gc_release、131_async_aiter | 类方法 resume/wrapper（async 方法 ABI）+ async with/for；24 另需 gather/from-import/with |
| async generator / async for（首错 `async function`） | 26、29_async_comp、125x? 124_asyncgen_await、131、133_asyncgen_expr、31_asyncgen_proto、32_exception_value、502_async_semantics | B08 生成器（yield 帧/GenYield）+ asyncgen 协议 + async for |
| 常规生成器（B08） | 118_suspend_expr、119_gen_except_suspend、129_finally_jump、153_traceback、154_nested_await、307_borrow_gen | B08 yield/生成器帧 + finally 重放 |
| Task/Future/cancel/timeout | 25_task、27_runtime、503_async_cancel、568_asyncio_timeout_error、451、502 | asyncio 成员表全量（create_task/gather/Future/wait_for/wait_readable/cancel）+ 泄漏/取消语义 |
| asyncio 模块类 | 136_async_queue_float | `asyncio.Queue[...]` 注解 + Queue()/put/get/put_nowait/get_nowait（模块类 + await 方法调用） |
| asyncio 原语 async with | async_with_annotated | Lock/Semaphore + async with |

→ 任何 6–10 例解锁都需要先补 **async 方法** 或 **B08 生成器**（XL 桶），不是本子集的
线性延伸；按依赖闭包，本子集的上界就是 1 例（asyncio_run_repeat）。

## 5. 新 canonical 用例（tests/selfhost/asm_cases/，7 例）

`async_noop_return.py`（无挂起点+asyncio.run）、`async_await_call.py`（单 await）、
`async_await_sleep.py`（await sleep 整句）、`async_await_chain.py`（双顺序挂起点）、
`async_await_if.py`（if 分支内挂起）、`async_await_print.py`（print(await)）、
`async_two_defs.py`（多协程函数下标）。全部 IR+asm 逐字节 + run-ok。

## 6. 闸门（本 worktree 实跑）

- `bash tools/selfhost_asm_diff.sh <stage0> --canonical`：**477/477**，run-ok 477/477，498,676 行 asm；
- `checkall --fixedpoint`（PYADAMAS_BIN=主仓库 stage0）：**PASS**（P1==P2=1，**3,223,002 行逐字节**；
  stage2==stage3=1；行为等价 16/16；fixed-point 步骤 197s，与兄弟轨并发共享机负载）；
- `tools/selfhost_stage1_frontend.sh --require-stage1`：**PASS**——pa_compiler canonical 接受 **6/6**，
  stage1-frontend(L4) 与 stage1-full(L5) 达成，L5 canonical ref_ok **477/477**（check/ir/asm 全口径）；
- `tests/check_size.sh`、`tools/selfhost_split_check.py`：通过。

## 7. 下一波建议（按依赖排序）

1. **async 方法**（class_lower 里 async def 方法 → resume 方法 + 包装；方法 resume 的
   self 槽/闭包 env 与普通方法同口径）→ 可解锁 24/26/435/451 的前置；
2. **B08 生成器**（GenYield/生成器帧/for-gen 协议）→ 一次解锁 6 例 B07 + B08 其余；
3. **asyncio 成员表/模块类**（create_task/gather/Future/wait_for/Queue/Lock/Semaphore）→ 25/27/503/568/136/async_with_annotated；
4. spill_across_suspends（支配集 + 活性）：仅在 await 出现在子表达式/dfg 跨挂起时需要，
   实现前保持本子集的「整句位置」fail-closed 判据即可。

## 8. 坑（后续实现者必读）

- `asm.py` 的 `def main()` 之后内容会被 canonical splice **裁尾**（tools/selfhost_manifest.py）；
  新增 asm 助手函数不能放在 asm.py 尾部（本轮 apply_gen_meta/f_sym 因此移到 asm_func.py 尾）。
- 单文件 ≤1200 行硬限：本轮 lower_mod 触发超限，把 `compile_ctor`/`scan_add_name` 段移入
  lower_mod2、`gen_big_ann_value/gen_big_value` 移入 lower_expr2、`apply_gen_meta/f_sym`
  移入 asm_func（拆分段是纯文本切片，移动后需重算 split_check 白名单指纹）。
- 生成器 IR 的 `; slots:` 行仍包含**全部**槽（含堆帧里的命名槽），C 栈帧按
  `n_slots + n_vreg_slots` 预留（stage0 backend/block.cpp 同口径），命名槽在 C 栈上留空。
- R58 prodspeed 把 pa_compiler.py 尾段切到 pc_tail.py（`def main` 跨段）；selfhost_splice
  的 `cut_main=["pa_compiler.py"]` 只按单文件裁尾 → L5 拼合出孤儿 main 体（IndentationError；
  master 137fd866 可复现）。本轮修 `tools/selfhost_splice.py`：pa_compiler.py 改走
  `cut_main_join`（与后续 pc 段先拼再裁尾），对齐 selfhost_manifest.compiler_text 口径。
- 协程 wrapper 是**普通函数**（gen 帧 ABI 只属于 resume）；coroutine 是 RC 堆值
  （is_heap/ty_is_heap 已收录），临时栈/全局口径同 str/list。

## 9. rebase 记录（→ master `137fd866`，2026-12-12）

- 冲突 4 处：`docs/index.md`（兄弟轨 bullet 与本条并存）；`lower_decl.py`（covinf 的
  `_check_func_stream`/缺注解留 ""/嵌套递归 与 async 双槽叠加，协程槽 = 2 且 fn_rets 存
  `coroutine[元素类型]`、infer_validate 校验元素类型）；`lower_mod2.py`（VREG/STRBYTES 池
  与 GEN_META/GEN_FUNC 池并存）；`tools/selfhost_split_check.py`（白名单按实跑重算）。
- 结构：新增 `lower_async.py` 段（manifest/split_check 的 lower 组 24→25 段）；lower_call
  恢复 master 形态，asyncio.run/sleep 改由 lower_native 的 mod_resolve_attr/mod_call 分派
  （zero line delta），direct-call 目标 `expected + fn_async`、可挂起函数保持间接 call。
- 修复 master R58 pc_tail 拆分导致的 `selfhost_splice.py gen` L5 拼合回归（见 §8 坑）。
- 重跑闸门：canonical **477/477**、fixedpoint **PASS**（P1==P2 3,223,002 行）、stage1
  **6/6 接受 + L5 477/477**、check_size、split_check（25 段）、docs-links（579/0）全过。
