# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_async.py —— R57 新增段：async/await 最小协程子集（lower gen.* 状态机、
# asyncio run/sleep、gen 元数据侧通道；从 lower_mod2/lower_base 尾部切出保各自 <=1200 行）。
# 顺序契约：lower_mod2.py → lower_async.py → lower_closure.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# R57 T-COV async：生成器/协程元数据池（gen.new 的 n_slots/resume/frame_kind
# 与 gcrel 槽种类；每生成器一行 "<n_slots>|<resume_fidx>|<frame_kind>|<slot>:<kind>,..."）。
GEN_META_POOL: list[str] = []
# 每函数一标志（下标 = IR 函数下标）：1 = resume 函数（gen 帧 ABI），0 = 普通。
GEN_FUNC_POOL: list[int] = []


def lower_gen_meta() -> list[str]:
    out: list[str] = []
    i: int = 0
    while i < len(GEN_META_POOL):
        out.append(GEN_META_POOL[i])
        i += 1
    return out


def lower_gen_func_flags() -> list[int]:
    out: list[int] = []
    i: int = 0
    while i < len(GEN_FUNC_POOL):
        out.append(GEN_FUNC_POOL[i])
        i += 1
    return out

# ── R57 T-COV async/await（B07 最小子集）──────────────────────────────
# 背景：stage0 把 async def 降级成「resume 状态机 + 创建包装」两个函数
#（src/lower/gen_suspend.cpp compile_suspendable_function），挂起点用 gen.* IR
# op（gen.new/gen.set/gen.state/gen.closing/gen.exc/gen.sent/gen.await/
# gen.done/gen.rethrow），见 docs/arch/128-r57-covasync2-b07-async.md。
# 本段只建模可证明的最小子集（其余一律 fail-closed 到 "async function"，
# 保持 corpus_gaps 的 B07 归桶口径）：
#   * 模块级 async def（async 方法/嵌套 async 不建模）；
#   * 体内无 try/with/finally/for/while/yield/raise/delete/match/嵌套 def/class；
#   * 形参与返回是标量域（int/bool/float/u64/None；堆形参/堆返回不建模）；
#   * await 只出现在「整句位置」：表达式语句 / 单名赋值 RHS / return /
#     print(...) 的直接实参；awaitable 只接受模块级协程调用或 asyncio.sleep；
#   * asyncio 只建模 run/sleep（native asyncio 成员，stage0 call_asyncio.cpp）。
# 跨挂起活跃值的 spill（stage0 spill_across_suspends）不在子集内：上述位置
# 形态下活值都在帧槽（局部变量），续跑块 live-in 为空，不需要 spill。


def async_unsup() -> None:
    # 归桶口径：未建模的 async 形态保持 R56 首错文本（corpus_gaps B07 规则）。
    unsup("async function")


def async_prim_heap(t: str) -> int:
    # R59 B07：任务/Future/asyncio 原语都是 RC 堆值（stage0 traits heap 口径）；
    # 文本 = typecheck/query.h 的 type_name_impl（task[T]/future[T]/asyncio.*）。
    if t == "task" or t[0:5] == "task[" or t == "future" or t[0:7] == "future[":
        return 1
    if (t == "asyncio.Event" or t == "asyncio.Lock" or t == "asyncio.Semaphore" or
            t == "asyncio.Timeout" or t == "asyncio.TaskGroup" or
            t == "asyncio.Queue" or t[0:14] == "asyncio.Queue["):
        return 1
    return 0


def async_method_ret(rt: str) -> str:
    # async 方法的存储返回类型 = coroutine[元素类型]（未注解 → fail-closed，文本沿用
    # async function 归桶口径）。
    if rt == "":
        async_unsup()
    return "coroutine[" + rt + "]"


def method_is_async(ci: Cls, j: int) -> int:
    if ci.method_defs[j].head.find(" async") >= 0:
        return 1
    return 0


def coroutine_inner(t: str) -> str:
    # "coroutine[T]" -> "T"（非协程返回 ""）。
    if t[0:10] == "coroutine[" and t[len(t) - 1:len(t)] == "]":
        return t[10:len(t) - 1]
    return ""


def ty_is_coroutine(t: str) -> int:
    if t == "coroutine" or t[0:10] == "coroutine[":
        return 1
    return 0


def ty_awaitable_elem(t: str) -> str:
    # R59 B07：awaitable 的元素类型（stage0 typecheck await：coroutine/task/
    # future 的结果类型 = sub[0]）；非 awaitable 返回 ""。
    if t == "coroutine" or t[0:10] == "coroutine[":
        return coroutine_inner(t)
    if t[0:5] == "task[" and t[len(t) - 1:len(t)] == "]":
        return t[5:len(t) - 1]
    if t[0:7] == "future[" and t[len(t) - 1:len(t)] == "]":
        return t[7:len(t) - 1]
    return ""


def ty_is_awaitable(t: str) -> int:
    if ty_is_coroutine(t) == 1:
        return 1
    if ty_awaitable_elem(t) != "":
        return 1
    return 0


def await_result_ty(t: str) -> str:
    # stage0：await 的静态类型 = awaitable 的元素类型（coroutine/task/future）；
    # unknown 保持 unknown。
    inner: str = ty_awaitable_elem(t)
    if inner != "":
        return inner
    if ty_is_coroutine(t) == 1:
        return "unknown"
    if t == "unknown" or t == "":
        return "unknown"
    async_unsup()
    return "unknown"


def async_scalar_ty(t: str) -> int:
    # 本子集的标量域（堆类型不建模：堆形参/堆局部/堆返回的槽释放口径未复刻）。
    if t == IR_INT or t == IR_BOOL or t == IR_FLOAT or t == IR_NONE:
        return 1
    if t == "u64":
        return 1
    return 0


# R59 B07：asyncio 模块成员表（stage0 typecheck/call_modules.cpp 的 asyncio_call
# 名单 + lower/call_asyncio.cpp）。未列的成员保持 fail-closed（模块成员表口径）。
ASYNCIO_MEMBERS: list[str] = [
    "run", "sleep", "gather", "create_task", "Future", "Event", "Lock",
    "Queue", "Semaphore", "TaskGroup", "timeout", "wait_for",
    "wait_readable", "wait_writable",
]


def asyncio_name_ok(member: str) -> int:
    i: int = 0
    while i < len(ASYNCIO_MEMBERS):
        if ASYNCIO_MEMBERS[i] == member:
            return 1
        i += 1
    return 0


def asyncio_member_name(n: Node) -> str:
    # `asyncio.<member>(...)` 的成员名；非 asyncio 模块调用返回 ""。
    fk: list[Node] = maybe_grp(n, "func:")
    if len(fk) != 1:
        return ""
    fn0: Node = fk[0]
    if fn0.kind != "BIN" or fn0.head[0:11] != "Attribute(.":
        return ""
    if mod_node_module(fn0.kids[0]) != "asyncio":
        return ""
    return fn0.head[11:len(fn0.head) - 1]


def async_call_shape_ok(e: Node) -> int:
    # 值/await 位置的调用形态白名单：名字调用（模块级函数/原生函数）与属性
    # 调用（asyncio 成员或类实例方法）。类型面与降级面由 gen 层 fail-closed
    # （await 的类型检查失败仍走 async_unsup → B07 归桶口径）。
    if e.kind != "CALL":
        return 0
    fk: list[Node] = maybe_grp(e, "func:")
    if len(fk) != 1:
        return 0
    fn0: Node = fk[0]
    if fn0.kind == "LEAF" and fn0.head[0:5] == "Name(":
        return 1
    if fn0.kind == "BIN" and fn0.head[0:11] == "Attribute(.":
        member: str = asyncio_member_name(e)
        if member != "":
            return asyncio_name_ok(member)
        return 1
    return 0


def async_awaitable_ok(e: Node) -> None:
    # await 的操作数：R57 只允许「协程函数直接调用 / asyncio.sleep」；R59 放宽
    # 到整句位置的值面（名字 / 调用）；awaitable 类型由 gen_await 按静态类型
    # 校验（stage0 typecheck 的 await 结果类型 = coroutine/task/future 的 sub[0]）。
    if e.kind == "LEAF" and e.head[0:5] == "Name(":
        return
    if e.kind == "CALL" and async_call_shape_ok(e) == 1:
        return
    async_unsup()


def async_simple_expr(e: Node) -> int:
    # 非 await 的「简单标量表达式」白名单（不产生堆值/协程）：常量（非 str/
    # bytes）、名字、算术/比较/布尔/一元/条件表达式、print(...) 调用。
    if e.kind == "LEAF":
        h: str = e.head
        if h[0:5] == "Name(":
            return 1
        if h[0:9] == "Constant(":
            inner: str = const_inner(h)
            if inner == "None" or inner == "True" or inner == "False":
                return 1
            if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
                return 0
            if len(inner) > 1 and inner[0] == "b":
                return 0
            return 1
        return 0
    if e.kind == "SEQ":
        return 0
    if e.kind == "CALL":
        fk: list[Node] = grp(e, "func:")
        if len(fk) != 1:
            return 0
        fn0: Node = fk[0]
        if fn0.kind != "LEAF" or fn0.head != "Name(print)":
            # R59 B07：值位置的普通调用（协程/任务构造、同步函数调用）——
            # 具体指令形态由 gen_call 生成，gen 不支持的形态在此前已 fail-closed。
            return async_call_shape_ok(e)
        args: list[Node] = maybe_grp(e, "args:")
        i: int = 0
        while i < len(args):
            if async_simple_expr(args[i]) == 0:
                return 0
            i += 1
        return 1
    if e.kind == "BIN":
        h = e.head
        if h[0:11] == "Attribute(.":
            # R59 B07：方法体里的 `self.<字段>` 读（标量字段；堆字段的槽释放
            # 口径由 gen 层处理）。只放行 self 接收者，其它属性保持 fail-closed。
            b0: Node = e.kids[0]
            if b0.kind == "LEAF" and b0.head == "Name(self)":
                return 1
            return 0
        if h == "Subscript":
            return 0
        if h == "Await" or h[0:7] == "Yield(" or h == "YieldFrom":
            return 0
        if h[0:9] == "JoinedStr":
            return 0
    i = 0
    while i < len(e.kids):
        if async_simple_expr(e.kids[i]) == 0:
            return 0
        i += 1
    i = 0
    while i < len(e.groups):
        j: int = 0
        while j < len(e.groups[i].kids):
            if async_simple_expr(e.groups[i].kids[j]) == 0:
                return 0
            j += 1
        i += 1
    return 1


def async_check_await(e: Node) -> None:
    # await 必须占满一个表达式位置（整句/赋值 RHS/return 值/print 实参）。
    if e.kind == "BIN" and e.head == "Await":
        async_awaitable_ok(e.kids[0])
        return
    async_unsup()


def async_check_value(e: Node) -> None:
    # 允许 await 的位置：值本身是 Await，或简单标量表达式。
    if e.kind == "BIN" and e.head == "Await":
        async_awaitable_ok(e.kids[0])
        return
    if async_simple_expr(e) == 0:
        async_unsup()


def async_check_stmt(st: Node) -> None:
    k: str = st.kind
    if k == "LABELED":
        h: str = st.head
        if h == "Assign":
            vals: list[Node] = grp(st, "value:")
            tg: Node = grp(st, "target:")[0]
            if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
                async_unsup()
            async_check_value(vals[0])
            return
        if h == "AnnAssign":
            tg2: Node = grp(st, "target:")[0]
            if tg2.kind != "LEAF" or tg2.head[0:5] != "Name(":
                async_unsup()
            tgty: str = ann_ty(grp(st, "annotation:")[0])
            if async_scalar_ty(tgty) == 0:
                async_unsup()
            vv: list[Node] = maybe_grp(st, "value:")
            if len(vv) > 0:
                async_check_value(vv[0])
            return
        async_unsup()
    if k == "BIN":
        if st.head == "ExprStmt":
            v: Node = st.kids[0]
            if v.kind == "BIN" and v.head == "Await":
                async_awaitable_ok(v.kids[0])
                return
            if v.kind == "CALL":
                fk: list[Node] = grp(v, "func:")
                if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head == "Name(print)":
                    args: list[Node] = maybe_grp(v, "args:")
                    i: int = 0
                    while i < len(args):
                        if args[i].kind == "BIN" and args[i].head == "Await":
                            async_awaitable_ok(args[i].kids[0])
                        elif async_simple_expr(args[i]) == 0:
                            async_unsup()
                        i += 1
                    return
            async_unsup()
        if st.head == "Return":
            if len(st.kids) > 0:
                async_check_value(st.kids[0])
            return
        async_unsup()
    if k == "LEAF":
        if st.head == "Pass":
            return
        async_unsup()
    if k == "IF":
        i: int = 0
        while i < len(st.groups):
            g: Group = st.groups[i]
            if g.label == "branch(test):":
                if async_simple_expr(g.kids[0]) == 0:
                    async_unsup()
            else:
                j: int = 0
                while j < len(g.kids):
                    async_check_stmt(g.kids[j])
                    j += 1
            i += 1
        return
    async_unsup()


def async_body_ok(n: Node) -> None:
    # async def 的最小可用子集校验（fail-closed 统一报 "async function"）。
    r: str = ret_ty(n)
    if async_scalar_ty(r) == 0:
        async_unsup()
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            t: str = ann_ty(a.ann)
            # R59 B07 修复：协程形参允许 RC 堆类型（类实例/容器）：创建包装对堆形参
            # 入口 retain 写进帧槽、resume 出口 release_slots 释放（stage0 同口径）。
            if async_scalar_ty(t) == 0 and is_heap(t) == 0:
                async_unsup()
        i += 1
    body: list[Node] = grp(n, "body:")
    i = 0
    while i < len(body):
        async_check_stmt(body[i])
        i += 1


def cleanup_gen_mark(m: IrMod, f: IrFn) -> None:
    # stage0 Lowerer::cleanup_gen_mark：临时栈水位从帧槽读回后 cleanup。
    if f.gen_mark_slot < 0:
        return
    mv: int = e_load_slot(m, f, f.gen_mark_slot, IR_INT)
    rc_cleanup(m, f, mv)


def exc_enter_coro(m: IrMod, f: IrFn) -> None:
    # stage0 Lowerer::exc_enter（gen_suspend 版）：把本帧的异常上下文挂上。
    c: int = e_slot_addr(m, f, f.gen_exc_cur)
    t: int = e_slot_addr(m, f, f.gen_exc_top)
    tok: int = e_call_rt(m, f, "pa_exc_enter", IR_INT, [c, t])
    e_store_slot(m, f, f.gen_exc_tok, tok)


def exc_leave_coro(m: IrMod, f: IrFn) -> None:
    c: int = e_slot_addr(m, f, f.gen_exc_cur)
    t: int = e_slot_addr(m, f, f.gen_exc_top)
    tok: int = e_load_slot(m, f, f.gen_exc_tok, IR_INT)
    e_call_rt_void(m, f, "pa_exc_leave", [c, t, tok])


def gen_finish(m: IrMod, f: IrFn, v: int, rty: str) -> None:
    # stage0 Lowerer::gen_finish：返回值交接 -> 清临时栈 -> 释放帧槽 -> 摘异常
    # 上下文 -> gen.done（无返回值时 gen.done 不带操作数）。
    if v >= 0 and is_heap(rty):
        rc_inc(m, f, v)
    cleanup_gen_mark(m, f)
    release_heap_slots(m, f)
    exc_leave_coro(m, f)
    if v >= 0:
        fn_emit(m, f, "gen.done", "gen.done " + vs(v))
    else:
        fn_emit(m, f, "gen.done", "gen.done")


def gen_await(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 Lowerer::lower_await + suspend_on_awaitable：
    #   awaitable 所有权交给 out -> 摘异常上下文 -> 清临时栈 -> gen.await ->
    #   续跑块入口 gen.sent（事件循环把结果引用转进来）。
    if f.is_coro != 1:
        async_unsup()
    aw: Node = n.kids[0]
    wt: str = expr_type(m, env, aw)
    rt: str = ""
    if ty_is_awaitable(wt) == 1:
        rt = await_result_ty(wt)
    elif wt == "unknown":
        rt = "unknown"
    else:
        async_unsup()
    wv: int = gen_expr(m, f, env, aw)
    wvt: str = f.vtypes[wv]
    if is_heap(wvt):
        rc_inc(m, f, wv)
    elif wvt == "unknown":
        rc_inc_unknown(m, f, wv)
    exc_leave_coro(m, f)
    cleanup_gen_mark(m, f)
    sid: int = f.gen_state_next
    f.gen_state_next += 1
    cont: int = fn_new_block(f, "g.await")
    f.gen_states.append(sid)
    f.gen_cont.append(cont)
    fn_emit(m, f, "gen.await", "gen.await " + vs(wv) + ", state=" + str(sid))
    fn_switch(f, cont)
    sent: int = fn_def(m, f, rt, "gen.sent")
    # stage0 suspend_on_awaitable：堆结果（list/tuple/dict/...）进临时栈，
    # 语句末由 gen_stmt_coro_hook 的 cleanup 释放。
    if is_heap(rt):
        rc_temp_push_borrowed(m, f, sent)
    return sent


def mk_coro_ty(t: str) -> str:
    return "coroutine[" + t + "]"


def mk_task_ty(t: str) -> str:
    return "task[" + t + "]"


def mk_future_ty(t: str) -> str:
    return "future[" + t + "]"


def mk_queue_ty(t: str) -> str:
    return "asyncio.Queue[" + t + "]"


def list_kind_filled_ty(t: str) -> int:
    # stage0 list_kind_filled(mk_list(T))：0 非堆 / 1 堆 / 2 mixed·unknown / 4 全 float。
    if t[0:5] == "list[" and t[len(t) - 1:len(t)] == "]":
        e: str = t[5:len(t) - 1]
        if e == "unknown":
            return 2
        if e == IR_FLOAT:
            return 4
        if is_heap(e):
            return 1
        return 0
    return 2


def queue_kind_of_ty(t: str) -> int:
    # stage0 queue_kind：元素 unknown/容器未知 → 1（引用域），非堆标量 → 0。
    if t[0:14] == "asyncio.Queue[" and t[len(t) - 1:len(t)] == "]":
        e: str = t[14:len(t) - 1]
        if e == "unknown":
            return 1
        if is_heap(e):
            return 1
        return 0
    return 1


def ty_join_narrow(a: str, b: str) -> str:
    # gather 元素类型的窄 join（stage0 join 的标量面）：同型/数值提升；合不了
    # 返回 ""（调用点 fail-closed，不猜类型）。
    if a == "":
        return b
    if b == "":
        return a
    if a == b:
        return a
    if is_num_ty(a) == 1 and is_num_ty(b) == 1:
        if a == IR_FLOAT or b == IR_FLOAT:
            return IR_FLOAT
        return IR_INT
    return ""


def asyncio_run_ret_ty(cty: str) -> str:
    # stage0 call_asyncio.cpp：run 的结果类型 = 协程元素类型；unknown/float 退化成
    # unknown（float 结果按机器字位模式返回，不能当 float 值解释）。
    inner: str = coroutine_inner(cty)
    if inner == "":
        return "unknown"
    if inner == IR_FLOAT or inner == "unknown":
        return "unknown"
    return inner


def asyncio_gather_ret_ty(m: IrMod, env: Env, args: list[Node]) -> str:
    # stage0 typecheck gather：结果 = coroutine[list[join(各实参结果类型)]]；
    # 非 awaitable 实参类型在 stage0 是类型错误，这里 fail-closed。
    elems: list[str] = []
    i: int = 0
    while i < len(args):
        at: str = expr_type(m, env, args[i])
        e: str = ty_awaitable_elem(at)
        if e == "" and at != "unknown":
            unsup("asyncio.gather() argument is not awaitable: " + at)
        elems.append(e)
        i += 1
    acc: str = ""
    i = 0
    while i < len(elems):
        if elems[i] == "":
            i += 1
            continue
        if acc == "":
            acc = elems[i]
        else:
            acc = ty_join_narrow(acc, elems[i])
            if acc == "":
                unsup("asyncio.gather() mixed element types")
        i += 1
    if acc == "":
        acc = "unknown"
    return mk_coro_ty("list[" + acc + "]")


def asyncio_call_ret(m: IrMod, env: Env, n: Node, member: str) -> str:
    # asyncio 成员调用的静态结果类型（stage0 typecheck/call_modules.cpp 的
    # asyncio_call）：模块属性调用与 from-import 绑定名共用。
    args: list[Node] = maybe_grp(n, "args:")
    if member == "run":
        if len(args) != 1:
            unsup("asyncio.run() takes exactly one coroutine")
        return asyncio_run_ret_ty(expr_type(m, env, args[0]))
    if member == "sleep":
        return mk_coro_ty(IR_NONE)
    if member == "Future":
        return mk_future_ty("unknown")
    if member == "Event":
        return "asyncio.Event"
    if member == "Lock":
        return "asyncio.Lock"
    if member == "Queue":
        return mk_queue_ty("unknown")
    if member == "Semaphore":
        return "asyncio.Semaphore"
    if member == "TaskGroup":
        return "asyncio.TaskGroup"
    if member == "timeout":
        return "asyncio.Timeout"
    if member == "wait_for":
        if len(args) != 2:
            unsup("asyncio.wait_for() takes exactly two arguments")
        e2: str = ty_awaitable_elem(expr_type(m, env, args[0]))
        if e2 == "":
            e2 = "unknown"
        return mk_coro_ty(e2)
    if member == "wait_readable" or member == "wait_writable":
        return mk_coro_ty(IR_NONE)
    if member == "create_task":
        if len(args) != 1:
            unsup("asyncio.create_task() takes exactly one coroutine")
        at3: str = expr_type(m, env, args[0])
        if (ty_is_coroutine(at3) == 0 and ty_is_task_ty(at3) == 0 and
                ty_is_future_ty(at3) == 0 and at3 != "unknown"):
            unsup("asyncio.create_task() expects a coroutine, got " + at3)
        e3: str = ty_awaitable_elem(at3)
        if e3 == "":
            e3 = "unknown"
        return mk_task_ty(e3)
    if member == "gather":
        return asyncio_gather_ret_ty(m, env, args)
    return ""


def asyncio_attr_ret(m: IrMod, env: Env, n: Node) -> str:
    # `asyncio.<member>(...)` 的静态结果类型（非 asyncio 调用返回 ""）。
    member: str = asyncio_member_name(n)
    if member == "":
        # R59 B07：Task/Future 的最小方法集（done/cancel/cancelled）返回 bool。
        return task_future_attr_ret(m, env, n)
    return asyncio_call_ret(m, env, n, member)


# stage0 builtin_sigs.cpp 的 asyncio 成员签名：from-import 绑定名的全局类型文本
# （与 IR dump 的 global 行逐字一致；gather 变长实参、Queue/Semaphore 默认值带 =?）。
ASYNCIO_IMP_TYS: list[str] = [
    "run|func(coroutine[unknown]) -> unknown",
    "sleep|func(float) -> coroutine[None]",
    "create_task|func(coroutine[unknown]) -> task[unknown]",
    "Future|func() -> future[unknown]",
    "Event|func() -> asyncio.Event",
    "Lock|func() -> asyncio.Lock",
    "Queue|func(int=?) -> asyncio.Queue[unknown]",
    "Semaphore|func(int=?) -> asyncio.Semaphore",
    "TaskGroup|func() -> asyncio.TaskGroup",
    "timeout|func(float) -> asyncio.Timeout",
    "wait_for|func(unknown, float) -> coroutine[unknown]",
    "wait_readable|func(int) -> coroutine[None]",
    "wait_writable|func(int) -> coroutine[None]",
    "gather|func(*unknown) -> coroutine[list[unknown]]",
]


def asyncio_imp_ty(nm: str) -> str:
    i: int = 0
    while i < len(ASYNCIO_IMP_TYS):
        row: str = ASYNCIO_IMP_TYS[i]
        p: int = row.find("|")
        if p >= 0 and row[:p] == nm:
            return row[p + 1:]
        i += 1
    return ""
def gen_asyncio_call(m: IrMod, f: IrFn, env: Env, n: Node, member: str) -> int:
    # stage0 call_asyncio.cpp 的 asyncio 成员专路径（逐指令同形；call_runtime +
    # push_temp = e_call_rt + rc_temp_push_borrowed）。
    if call_has_keywords(n) == 1:
        unsup("asyncio." + member + "() does not take keyword arguments")
    args: list[Node] = maybe_grp(n, "args:")
    if member == "run":
        if len(args) != 1:
            unsup("asyncio.run() takes exactly one coroutine")
        cty: str = expr_type(m, env, args[0])
        if ty_is_coroutine(cty) == 0 and cty != "unknown":
            unsup("asyncio.run() expects a coroutine")
        rty: str = asyncio_run_ret_ty(cty)
        v: int = gen_expr(m, f, env, args[0])
        r: int = e_call_rt(m, f, "pa_asyncio_run", rty, [v])
        if is_heap(rty):
            rc_temp_push_borrowed(m, f, r)
        return r
    if member == "sleep":
        if len(args) != 1:
            unsup("asyncio.sleep() takes exactly one argument")
        sty: str = expr_type(m, env, args[0])
        sv: int = gen_expr(m, f, env, args[0])
        sv = coerce(m, f, sv, sty, IR_FLOAT)
        r2: int = e_call_rt(m, f, "pa_asyncio_sleep", mk_coro_ty(IR_NONE), [sv])
        rc_temp_push_borrowed(m, f, r2)
        return r2
    if member == "Future":
        if len(args) != 0:
            unsup("asyncio.Future() takes no arguments")
        r3: int = e_call_rt(m, f, "pa_asyncio_future_new", mk_future_ty("unknown"), [])
        rc_temp_push_borrowed(m, f, r3)
        return r3
    if member == "Event":
        if len(args) != 0:
            unsup("asyncio.Event() takes no arguments")
        r4: int = e_call_rt(m, f, "pa_event_new", "asyncio.Event", [])
        rc_temp_push_borrowed(m, f, r4)
        return r4
    if member == "Lock":
        if len(args) != 0:
            unsup("asyncio.Lock() takes no arguments")
        r5: int = e_call_rt(m, f, "pa_lock_new", "asyncio.Lock", [])
        rc_temp_push_borrowed(m, f, r5)
        return r5
    if member == "Queue":
        if len(args) > 1:
            unsup("asyncio.Queue() takes at most one argument")
        maxsize: int = e_const_int(m, f, 0)
        if len(args) == 1:
            mqty: str = expr_type(m, env, args[0])
            mqv: int = gen_expr(m, f, env, args[0])
            maxsize = coerce(m, f, mqv, mqty, IR_INT)
        qt: str = mk_queue_ty("unknown")
        r6: int = e_call_rt(m, f, "pa_queue_new", qt,
                            [maxsize, e_const_int(m, f, queue_kind_of_ty(qt))])
        rc_temp_push_borrowed(m, f, r6)
        return r6
    if member == "Semaphore":
        if len(args) > 1:
            unsup("asyncio.Semaphore() takes at most one argument")
        value: int = e_const_int(m, f, 1)
        if len(args) == 1:
            svty: str = expr_type(m, env, args[0])
            svv: int = gen_expr(m, f, env, args[0])
            value = coerce(m, f, svv, svty, IR_INT)
        r7: int = e_call_rt(m, f, "pa_sem_new", "asyncio.Semaphore", [value])
        rc_temp_push_borrowed(m, f, r7)
        return r7
    if member == "TaskGroup":
        if len(args) != 0:
            unsup("asyncio.TaskGroup() takes no arguments")
        r8: int = e_call_rt(m, f, "pa_taskgroup_new", "asyncio.TaskGroup", [])
        rc_temp_push_borrowed(m, f, r8)
        return r8
    if member == "timeout":
        if len(args) != 1:
            unsup("asyncio.timeout() takes exactly one argument")
        toty: str = expr_type(m, env, args[0])
        tov: int = gen_expr(m, f, env, args[0])
        tov = coerce(m, f, tov, toty, IR_FLOAT)
        r9: int = e_call_rt(m, f, "pa_timeout_new", "asyncio.Timeout", [tov])
        rc_temp_push_borrowed(m, f, r9)
        return r9
    if member == "wait_for":
        if len(args) != 2:
            unsup("asyncio.wait_for() takes exactly two arguments")
        wfty: str = asyncio_attr_ret(m, env, n)
        awv: int = gen_expr(m, f, env, args[0])
        wsty: str = expr_type(m, env, args[1])
        wsv: int = gen_expr(m, f, env, args[1])
        wsv = coerce(m, f, wsv, wsty, IR_FLOAT)
        r10: int = e_call_rt(m, f, "pa_asyncio_wait_for", wfty, [awv, wsv])
        rc_temp_push_borrowed(m, f, r10)
        return r10
    if member == "wait_readable" or member == "wait_writable":
        if len(args) != 1:
            unsup("asyncio." + member + "() takes exactly one fd")
        fdt: str = expr_type(m, env, args[0])
        fdv: int = gen_expr(m, f, env, args[0])
        fdv = coerce(m, f, fdv, fdt, IR_INT)
        mode: int = 0
        if member == "wait_writable":
            mode = 1
        r11: int = e_call_rt(m, f, "pa_asyncio_wait_fd", mk_coro_ty(IR_NONE),
                             [fdv, e_const_int(m, f, mode)])
        rc_temp_push_borrowed(m, f, r11)
        return r11
    if member == "create_task":
        if len(args) != 1:
            unsup("asyncio.create_task() takes exactly one coroutine")
        ckty: str = asyncio_attr_ret(m, env, n)
        if ckty == "":
            unsup("asyncio.create_task() expects a coroutine")
        ckv: int = gen_expr(m, f, env, args[0])
        ckel: str = ty_awaitable_elem(ckty)
        ckok: int = 2
        if ckel != "":
            ckok = own_kind_of(ckel)
        r12: int = e_call_rt(m, f, "pa_asyncio_create_task", ckty,
                             [ckv, e_const_int(m, f, ckok)])
        rc_temp_push_borrowed(m, f, r12)
        return r12
    if member == "gather":
        gty: str = asyncio_gather_ret_ty(m, env, args)
        vals: list[int] = []
        i: int = 0
        while i < len(args):
            gv0: int = gen_expr(m, f, env, args[i])
            gvt: str = f.vtypes[gv0]
            if is_heap(gvt):
                rc_inc(m, f, gv0)
            elif gvt == "unknown":
                rc_inc_unknown(m, f, gv0)
            vals.append(gv0)
            i += 1
        L: int = e_list_new(m, f, vals, "list[unknown]")
        rc_temp_push_borrowed(m, f, L)
        rl: str = coroutine_inner(gty)
        gkind: int = e_const_int(m, f, list_kind_filled_ty(rl))
        r13: int = e_call_rt(m, f, "pa_asyncio_gather", gty, [L, gkind])
        rc_temp_push_borrowed(m, f, r13)
        return r13
    unsup("asyncio." + member + " is not supported by the code generator yet")
    return -1


def ty_is_task_ty(t: str) -> int:
    if t == "task" or t[0:5] == "task[":
        return 1
    return 0


def ty_is_future_ty(t: str) -> int:
    if t == "future" or t[0:7] == "future[":
        return 1
    return 0


def task_future_method_ret_ty(attr: str) -> str:
    # stage0 lower/method/method_native.cpp：Task/Future 的 done/cancel/cancelled
    # 都是 call_runtime(fn, bool, {recv})（本子集只建模这三个方法，其余 fail-closed）。
    if attr == "done" or attr == "cancel" or attr == "cancelled":
        return IR_BOOL
    unsup("task/future object has no method '" + attr + "'")
    return ""


def gen_task_future_method(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                           is_task: int) -> int:
    # stage0 method.cpp：接收者先求值，再按 attr 走 lower_method_task/future。
    attr: str = fn0.head[11:len(fn0.head) - 1]
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 0:
        unsup("task." + attr + "() takes no arguments")
    sym: str = "pa_asyncio_task_" + attr
    if is_task == 0:
        sym = "pa_future_" + attr
    return e_call_rt(m, f, sym, IR_BOOL, [recv])


def task_future_attr_ret(m: IrMod, env: Env, n: Node) -> str:
    # Task/Future 的 done/cancel/cancelled 结果类型（bool）；其它属性返回 ""。
    fk: list[Node] = maybe_grp(n, "func:")
    if len(fk) != 1:
        return ""
    fn0: Node = fk[0]
    if fn0.kind != "BIN" or fn0.head[0:11] != "Attribute(.":
        return ""
    at: str = fn0.head[11:len(fn0.head) - 1]
    if at != "done" and at != "cancel" and at != "cancelled":
        return ""
    try:
        bt: str = expr_type(m, env, fn0.kids[0])
    except ValueError:
        return ""
    if ty_is_task_ty(bt) == 1:
        return task_future_method_ret_ty(at)
    if ty_is_future_ty(bt) == 1:
        return task_future_method_ret_ty(at)
    return ""
def compile_coro_pair(m: IrMod, label: str, fidx: int, cty: str, body: list[Node],
                      pn: list[str], pt: list[str]) -> None:
    # stage0 compile_suspendable_function 的最小协程版：先 append resume（fidx，
    # 命名 label+"$resume"），再 append 创建包装（fidx+1，命名 label）；槽/块/vreg
    # 的分配顺序与 stage0 逐条一致。模块级协程与 async 方法共用这一份（方法只是
    # label = Cls_meth_<fidx> 且第一个形参是 self）。
    art: str = coroutine_inner(cty)
    if art == "":
        async_unsup()
    resume: IrFn = IrFn(fidx, label + "$resume", IR_NONE)
    m.funcs.append(resume)
    wrapper: IrFn = IrFn(fidx + 1, label, cty)
    m.funcs.append(wrapper)
    resume.is_coro = 1
    resume.gen_async_result = art
    # stage0 的 state id 从 1 起（0 保留给「未启动」的隐式状态）。
    resume.gen_state_next = 1
    entry: int = fn_new_block(resume, "g.entry")
    start: int = fn_new_block(resume, "g.start")
    fn_switch(resume, start)
    resume.pnames = pn
    env: Env = Env()
    i: int = 0
    while i < len(pn):
        s: int = fn_slot_new(resume, pt[i])
        resume.slot_names[s] = pn[i]
        resume.params.append(s)
        resume.param_ty.append(pt[i])
        env.set(pn[i], pt[i])
        i += 1
    hn: list[str] = []
    hoist_collect(body, hn)
    gnames: list[str] = []
    collect_global_names(body, gnames)
    if len(gnames) > 0:
        hn2: list[str] = []
        ig: int = 0
        while ig < len(hn):
            isg: int = 0
            jg: int = 0
            while jg < len(gnames):
                if gnames[jg] == hn[ig]:
                    isg = 1
                jg += 1
            if isg == 0:
                hn2.append(hn[ig])
            ig += 1
        hn = hn2
    infer_stmts(m, env, body)
    order: list[str] = um_order(all_names(pn, hn))
    i = 0
    while i < len(order):
        if idx_in_list(order[i], pn) < 0:
            alloc_local_slot(env, resume, order[i])
        i += 1
    # 帧内固定槽：mark -> exc_cur -> exc_top -> exc_tok（stage0 同序）。
    resume.gen_mark_slot = fn_slot_new(resume, IR_INT)
    resume.gen_exc_cur = fn_slot_new(resume, IR_INT)
    resume.gen_exc_top = fn_slot_new(resume, IR_INT)
    resume.gen_exc_tok = fn_slot_new(resume, IR_INT)
    gen_stmts(m, resume, env, body)
    if not fn_term(resume):
        gen_finish(m, resume, -1, "")
    # close 路径（本子集无 with/try/finally 清理块）：统一 close.default。
    close_default: int = fn_new_block(resume, "g.close.default")
    fn_switch(resume, close_default)
    cleanup_gen_mark(m, resume)
    release_heap_slots(m, resume)
    exc_leave_coro(m, resume)
    fn_emit(m, resume, "gen.done", "gen.done")
    # 入口分发（stage0 入口块指令在 body/close 之后发射：vreg 编号同序）。
    fn_switch(resume, entry)
    mk: int = e_call_rt(m, resume, "pa_rc_mark", IR_INT, [])
    e_store_slot(m, resume, resume.gen_mark_slot, mk)
    exc_enter_coro(m, resume)
    st_v: int = fn_def(m, resume, IR_INT, "gen.state")
    cl_v: int = fn_def(m, resume, IR_INT, "gen.closing")
    close_disp: int = fn_new_block(resume, "g.close.dispatch")
    normal_disp: int = fn_new_block(resume, "g.dispatch")
    throw_disp: int = fn_new_block(resume, "g.throw.dispatch")
    after_close: int = fn_new_block(resume, "g.not.closing")
    e_branch(m, resume, cl_v, close_disp, after_close)
    fn_switch(resume, after_close)
    exc_v: int = fn_def(m, resume, IR_INT, "gen.exc")
    e_branch(m, resume, exc_v, throw_disp, normal_disp)
    # 正常恢复分发：state == id -> 续跑块，否则落到下一个 g.disp。
    cur: int = normal_disp
    i = 0
    while i < len(resume.gen_states):
        fn_switch(resume, cur)
        cid: int = e_const_int(m, resume, resume.gen_states[i])
        cc: int = e_cmp(m, resume, "eq", st_v, cid)
        nextb: int = fn_new_block(resume, "g.disp")
        e_branch(m, resume, cc, resume.gen_cont[i], nextb)
        cur = nextb
        i += 1
    fn_switch(resume, cur)
    e_jump(m, resume, start)
    # 异常注入分发：挂起点重抛（本子集无 handler 重挂/委托）。
    tcur: int = throw_disp
    i = 0
    while i < len(resume.gen_states):
        fn_switch(resume, tcur)
        cid2: int = e_const_int(m, resume, resume.gen_states[i])
        cc2: int = e_cmp(m, resume, "eq", st_v, cid2)
        arm: int = fn_new_block(resume, "g.throw.arm")
        nxt: int = fn_new_block(resume, "g.throw.disp")
        e_branch(m, resume, cc2, arm, nxt)
        fn_switch(resume, arm)
        fn_emit(m, resume, "gen.rethrow", "gen.rethrow")
        tcur = nxt
        i += 1
    fn_switch(resume, tcur)
    fn_emit(m, resume, "gen.rethrow", "gen.rethrow")
    # close 分发：本子集无 close 清理块，直接落 close.default。
    fn_switch(resume, close_disp)
    e_jump(m, resume, close_default)
    # 创建包装：槽表与 resume 完全一致（stage0 cw->params/cw->slot_ty 拷贝）。
    i = 0
    while i < len(resume.slot_ty):
        wrapper.slot_ty.append(resume.slot_ty[i])
        wrapper.slot_owned.append(0)
        wrapper.slot_names.append(resume.slot_names[i])
        wrapper.slot_ids.append(i)
        i += 1
    i = 0
    while i < len(resume.params):
        wrapper.params.append(resume.params[i])
        wrapper.param_ty.append(resume.param_ty[i])
        i += 1
    fn_new_block(wrapper, "entry")
    fn_switch(wrapper, 0)
    gidx: int = m.gen_count
    m.gen_count += 1
    gv: int = fn_def(m, wrapper, cty, "gen.new g" + str(gidx))
    i = 0
    while i < len(wrapper.params):
        s2: int = wrapper.params[i]
        t2: str = wrapper.param_ty[i]
        pv: int = e_load_slot(m, wrapper, s2, t2)
        if is_heap(t2):
            rc_inc(m, wrapper, pv)
        elif t2 == "unknown":
            rc_inc_unknown(m, wrapper, pv)
        fn_emit(m, wrapper, "gen.set", "gen.set " + vs(gv) + ", s" + str(s2) + ", " + vs(pv))
        i += 1
    e_return(m, wrapper, gv)
    # asm 侧通道：gen.new 的 n_slots/resume/frame_kind + gcrel 的槽释放种类。
    ks: str = ""
    i = 0
    while i < len(resume.slot_ty):
        kd: int = 0
        sty2: str = resume.slot_ty[i]
        if i == resume.gen_exc_cur:
            kd = 3
        elif i == resume.gen_exc_top:
            kd = 4
        elif is_heap(sty2):
            kd = 1
        elif sty2 == "unknown":
            kd = 2
        if kd != 0:
            if ks != "":
                ks += ","
            ks += str(i) + ":" + str(kd)
        i += 1
    m.gen_meta.append(str(len(resume.slot_ty)) + "|" + str(fidx) + "|1|" + ks)


def compile_async_fn(m: IrMod, n: Node, fi: int) -> None:
    # 模块级协程：label = <名字>_<fidx>，形参/返回来自顶层函数表。
    nm: str = m.fn_names[fi - 1]
    fidx: int = m.fn_expected[fi - 1]
    cty: str = m.fn_rets[fi - 1]
    compile_coro_pair(m, nm + "_" + str(fidx), fidx, cty, grp(n, "body:"),
                      arg_pos_params(n), m.fn_params[fi - 1])


def async_method_body_ok(ci: Cls, j: int) -> None:
    # async 方法的最小可用子集：返回/形参标量域（self 除外），方法体语句形态与
    # 模块级协程同一白名单；任何未建模形态 fail-closed 到 "async function"。
    body: list[Node] = grp(ci.method_defs[j], "body:")
    rt: str = coroutine_inner(ci.method_rets[j])
    if async_scalar_ty(rt) == 0:
        async_unsup()
    i: int = 1
    while i < len(ci.method_ptys[j]):
        if async_scalar_ty(ci.method_ptys[j][i]) == 0 and is_heap(ci.method_ptys[j][i]) == 0:
            async_unsup()
        i += 1
    i = 0
    while i < len(body):
        async_check_stmt(body[i])
        i += 1


def compile_async_method(m: IrMod, ci: Cls, j: int, fi: int) -> int:
    # stage0 class_lower.cpp：async 方法经 compile_function_body →
    # compile_suspendable_function（owner 非空），返回创建包装的下标；vtable 槽
    # 指向包装（普通函数），方法体状态机是 resume（fi）。
    async_method_body_ok(ci, j)
    label: str = ci.name + "_" + ci.methods[j] + "_" + str(fi)
    compile_coro_pair(m, label, fi, ci.method_rets[j],
                      grp(ci.method_defs[j], "body:"),
                      ci.method_pnames[j], ci.method_ptys[j])
    return fi + 1


def ci_fn_slots(ci: Cls) -> int:
    # 类的自有方法占的顶层函数槽数：async 方法 = 2（resume + 创建包装），
    # 普通方法 = 1（stage0 compile_suspendable_function 先 add_func 两次）。
    n: int = 0
    i: int = 0
    while i < len(ci.methods):
        if method_is_async(ci, i) == 1:
            n += 2
        else:
            n += 1
        i += 1
    return n


# ── R57 T-COV async：lower_mod 钩子体（提取到段尾保持 lower_mod <=1200 行）──
def gen_stmt_coro_hook(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    cpush0: int = f.rc_pushes
    gen_stmt_inner(m, f, env, n)
    if f.rc_pushes != cpush0 and not fn_term(f):
        cleanup_gen_mark(m, f)


def gen_return_coro_hook(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    rv0: int = -1
    rty0: str = ""
    if len(n.kids) > 0:
        rv0 = gen_expr(m, f, env, n.kids[0])
        rty0 = f.vtypes[rv0]
        if rv0 >= 0 and f.gen_async_result != "":
            rv0 = coerce(m, f, rv0, rty0, f.gen_async_result)
            rty0 = f.vtypes[rv0]
    if rv0 >= 0:
        rs0: int = fn_slot_new(f, rty0)
        e_store_slot(m, f, rs0, rv0)
        rv0 = e_load_slot(m, f, rs0, rty0)
    gen_finish(m, f, rv0, rty0)


def gen_funcdef_async_hook(m: IrMod, f: IrFn, n: Node, nm: str,
                           fi: int, fidx: int) -> None:
    if f.idx != 0:
        unsup("nested async function")
    compile_async_fn(m, n, fi)
    afty: str = ty_func(m.fn_params[fi - 1], m.fn_rets[fi - 1])
    afv: int = e_func_addr(m, f, fidx + 1, afty)
    agi: int = gfind(m, nm)
    if agi < 0:
        unsup("function global not found: " + nm)
    store_global(m, f, agi, afv)


def asyncio_attr_try(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    # asyncio.<member>(...) 调用分派：返回 vreg；非 asyncio attribute 返回 -2。
    if fn0.kind != "BIN" or fn0.head[0:11] != "Attribute(.":
        return -2
    amod: str = mod_node_module(fn0.kids[0])
    if amod != "asyncio":
        return -2
    return gen_asyncio_call(m, f, env, n, fn0.head[11:len(fn0.head) - 1])
