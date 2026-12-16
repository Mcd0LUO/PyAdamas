# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_async2.py —— R60 T-COV covasync3 段：asyncio 原语实例方法表
# （Event/Lock/Queue/Semaphore 的注解/类型/rt 直调降级；Task/Future 方法沿用 R59，
# 模块成员调用 gen_asyncio_call 同段；从 lower_async 中段切出保 <=1200 行）。
# 顺序契约：lower_async.py → lower_async2.py → lower_gen.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──


def gen_return_coro_hook(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    rv0: int = -1
    rty0: str = ""
    if len(n.kids) > 0:
        rv0 = gen_expr(m, f, env, n.kids[0])
        rty0 = f.vtypes[rv0]
        if rv0 >= 0 and f.gen_async_result != "":
            rv0 = coerce(m, f, rv0, rty0, f.gen_async_result)
            rty0 = f.vtypes[rv0]
    if f.gen_kind == 1:
        # R73 T-COV B08：同步生成器 return 值（stage0 lower Return 的生成器分支）
        # ——先跑清理、不 coerce，直接 gen_finish(v, vreg_ty(v))。
        # R89：清理非空时不能直接跑——`except E as e: return e` 的清理会先
        # 释放 e，随后 gen_finish 的 rc_inc 打在已释放对象上
        # （exc_binding_cleanup）。按 stage0 的 (is_coroutine ||
        # !cleanups.empty()) 分支：返回值先落临时帧槽接管一份引用，跑完
        # 清理再装回交给 gen_finish。
        if rv0 >= 0 and len(f.ck_kind) > 0:
            rt1: str = rty0
            if rt1 == "":
                rt1 = "unknown"
            rs1: int = fn_slot_new(f, rt1)
            if is_heap(rt1) == 1:
                store_tmp_slot(m, f, rs1, rv0, rt1)
            elif rt1 == "unknown":
                old1: int = e_load_slot(m, f, rs1, rt1)
                rc_inc_unknown(m, f, rv0)
                e_store_slot(m, f, rs1, rv0)
                rc_dec_unknown(m, f, old1)
                f.slot_owned[rs1] = 1
            else:
                e_store_slot(m, f, rs1, rv0)
            emit_cleanup_exits(m, f, env, 0)
            gen_finish(m, f, e_load_slot(m, f, rs1, rt1), rt1)
            return
        emit_cleanup_exits(m, f, env, 0)
        gen_finish(m, f, rv0, rty0)
        return
    if f.gen_kind == 3:  # 异步生成器：return 值只求值，gen_finish 不带操作数
        emit_cleanup_exits(m, f, env, 0)
        gen_finish(m, f, -1, "")
        return
    # 协程：返回值要送到 await 处；清理里可能有 await（vreg 不跨挂起），
    # 先落帧槽、再跑清理、最后装回（stage0 lower Return 的协程分支同序）。
    rs0: int = -1
    if rv0 >= 0:
        rs0 = fn_slot_new(f, rty0)
        # stage0 new_temp_slot + store_slot：堆返回值的槽要 retain/覆盖释放
        #（const.str 等借用值也必须 inc，否则下一轮覆盖 dec 会少一份）。
        store_tmp_slot(m, f, rs0, rv0, rty0)
    emit_cleanup_exits(m, f, env, 0)
    if rs0 >= 0:
        rv0 = e_load_slot(m, f, rs0, rty0)
    gen_finish(m, f, rv0, rty0)
def bind_nested_async(m: IrMod, f: IrFn, env: Env, n: Node, nm: str, fi: int,
                      fidx: int) -> None:
    # R89：嵌套 async def（装饰器工厂里的 async wrapper 等）= resume/创建包装
    # 两个函数槽 + 闭包捕获（与嵌套同步 def、嵌套生成器同口径：捕获名字按
    # child_cap_names 建 cell，闭包 env 由 wrapper 的 %r10 写进帧槽）。
    ck: int = f.child_cap_cur
    f.child_cap_cur = ck + 1
    caps: list[str] = []
    captys: list[str] = []
    if ck >= 0 and ck < len(f.child_cap_names):
        caps = f.child_cap_names[ck]
        captys = f.child_cap_tys[ck]
    if ty_is_asyncgen(m.fn_rets[fi - 1]) == 1:
        unsup("nested async function")
    compile_coro_pair(m, nm + "_" + str(fidx), fidx, m.fn_rets[fi - 1],
                      grp(n, "body:"), arg_pos_params(n), m.fn_params[fi - 1],
                      2, caps, captys, checked_captures(f, caps))
    suspend_defaults(m, f, env, fi, nm, fidx + 1, caps)


def gen_funcdef_async_hook(m: IrMod, f: IrFn, env: Env, n: Node, nm: str,
                           fi: int, fidx: int) -> None:
    if f.idx != 0:
        if async_genexpr_def(n) == 1:
            bind_async_genexpr(m, f, n, nm, fi, fidx)
            return
        bind_nested_async(m, f, env, n, nm, fi, fidx)
        return
    if ty_is_asyncgen(m.fn_rets[fi - 1]) == 1:
        compile_asyncgen_fn(m, n, fi)
    else:
        compile_async_fn(m, n, fi)
    afty: str = fn_fty(m, fi)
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
# ── R60 T-COV covasync3：asyncio 原语实例方法表（stage0 lower/method/ ──
# method_native.cpp 的 AsyncEvent/AsyncLock/AsyncQueue/AsyncSemaphore 分支；
# 类型文本 = typecheck 的 coroutine/task/future/[None] 口径）。
def ann_async_attr_ty(mod: str, nm: str) -> str:
    # 模块限定 asyncio 原语注解（stage0 type_name_impl 文本）；非原语返回 ""。
    if mod != "asyncio":
        return ""
    if nm == "Event":
        return "asyncio.Event"
    if nm == "Lock":
        return "asyncio.Lock"
    if nm == "Queue":
        return "asyncio.Queue[unknown]"
    if nm == "Semaphore":
        return "asyncio.Semaphore"
    if nm == "Timeout":
        return "asyncio.Timeout"
    if nm == "TaskGroup":
        return "asyncio.TaskGroup"
    return ""


def ann_async_sub_ty(base: Node, arg: Node) -> str:
    # 协程/任务/Future/异步生成器与 asyncio.Queue[T] 的下标注解：
    #   Coroutine[A, B, R] -> coroutine[R]；Task[T] -> task[T]；
    #   Future[T] -> future[T]；AsyncGenerator[Y, S] -> asyncgen[Y]；
    #   asyncio.Queue[T] -> asyncio.Queue[T]（stage0 type_name_impl 文本）。
    if base.kind == "BIN" and base.head[0:11] == "Attribute(.":
        mod: str = mod_node_module(base.kids[0])
        nm0: str = base.head[11:len(base.head) - 1]
        if mod == "asyncio" and nm0 == "Queue":
            return "asyncio.Queue[" + ann_ty(arg) + "]"
        return ""
    if base.kind != "LEAF" or base.head[0:5] != "Name(":
        return ""
    bn: str = head_args(base.head)
    if bn == "Coroutine":
        if arg.kind != "SEQ":
            return mk_coro_ty(ann_ty(arg))
        if arg.kind != "SEQ" or arg.head != "Tuple" or len(arg.kids) != 3:
            unsup("annotation Coroutine shape")
        return mk_coro_ty(ann_ty(arg.kids[2]))
    if bn == "Task":
        return mk_task_ty(ann_ty(arg))
    if bn == "Future":
        return mk_future_ty(ann_ty(arg))
    if bn == "AsyncGenerator":
        if arg.kind == "SEQ" and arg.head == "Tuple" and len(arg.kids) > 0:
            return "asyncgen[" + ann_ty(arg.kids[0]) + "]"
        return "asyncgen[" + ann_ty(arg) + "]"
    return ""


def asyncio_prim_base(t: str) -> str:
    # 原语接收者族名（asyncio.Queue[...] -> asyncio.Queue）；非原语返回 ""。
    if t == "asyncio.Event" or t == "asyncio.Lock" or t == "asyncio.Semaphore":
        return t
    if t == "asyncio.Queue":
        return "asyncio.Queue"
    if t[0:14] == "asyncio.Queue[" and t[len(t) - 1:len(t)] == "]":
        return "asyncio.Queue"
    return ""


def asyncio_queue_elem(t: str) -> str:
    # asyncio.Queue[T] 的元素类型；裸 Queue 返回 unknown（stage0 mk_async_queue）。
    if t[0:14] == "asyncio.Queue[" and t[len(t) - 1:len(t)] == "]":
        return t[14:len(t) - 1]
    return "unknown"


def asyncio_prim_meth_ret(rt: str, attr: str) -> str:
    # 原语方法的结果类型（stage0 typecheck call_method_async_）。
    b: str = asyncio_prim_base(rt)
    if b == "":
        return ""
    if b == "asyncio.Event":
        if attr == "wait":
            return mk_future_ty(IR_BOOL)
        if attr == "set":
            return IR_NONE
        if attr == "is_set":
            return IR_BOOL
        unsup("'asyncio.Event' has no method '" + attr + "'")
    if b == "asyncio.Lock" or b == "asyncio.Semaphore":
        if attr == "acquire":
            return mk_future_ty(IR_BOOL)
        if attr == "release":
            return IR_NONE
        if attr == "locked":
            return IR_BOOL
        unsup("'" + b + "' has no method '" + attr + "'")
    if attr == "put":
        return mk_future_ty(IR_NONE)
    if attr == "get":
        return mk_future_ty(asyncio_queue_elem(rt))
    if attr == "qsize":
        return IR_INT
    if attr == "empty" or attr == "full":
        return IR_BOOL
    if attr == "join":
        return mk_future_ty(IR_NONE)
    if attr == "task_done" or attr == "put_nowait":
        return IR_NONE
    if attr == "get_nowait":
        return asyncio_queue_elem(rt)
    unsup("'asyncio.Queue' has no method '" + attr + "'")
    return ""


def asyncio_prim_receiver_meth_ret(m: IrMod, env: Env, n: Node) -> str:
    # `recv.attr(...)` 里 recv 是 asyncio 原语时的结果类型；否则 ""。
    fk: list[Node] = maybe_grp(n, "func:")
    if len(fk) != 1:
        return ""
    fn0: Node = fk[0]
    if fn0.kind != "BIN" or fn0.head[0:11] != "Attribute(.":
        return ""
    rt: str = ""
    try:
        rt = expr_type(m, env, fn0.kids[0])
    except ValueError:
        return ""
    return asyncio_prim_meth_ret(rt, fn0.head[11:len(fn0.head) - 1])


def asyncio_prim_arg1(m: IrMod, f: IrFn, env: Env, n: Node, et: str) -> int:
    # Queue.put/put_nowait 的实参：按元素类型 coerce（stage0 coerce(...)）。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("asyncio.Queue method takes exactly one argument")
    aty: str = expr_type(m, env, args[0])
    av: int = gen_expr(m, f, env, args[0])
    return coerce(m, f, av, aty, et)


def gen_asyncio_prim_method(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                            attr: str) -> int:
    # stage0 lower_method_native 的原语分支：接收者先求值（调用点已含），再实参。
    if call_has_keywords(n) == 1:
        unsup("asyncio primitive method does not take keyword arguments")
    recv_ty: str = expr_type(m, env, fn0.kids[0])
    b: str = asyncio_prim_base(recv_ty)
    if b == "":
        unsup("asyncio primitive method receiver " + recv_ty)
    et: str = asyncio_queue_elem(recv_ty)
    args: list[Node] = maybe_grp(n, "args:")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    if b == "asyncio.Event":
        if attr == "wait":
            if len(args) != 0:
                unsup("asyncio.Event.wait() takes no arguments")
            v0: int = e_call_rt(m, f, "pa_event_wait", mk_future_ty(IR_BOOL), [recv])
            rc_temp_push_borrowed(m, f, v0)
            return v0
        if attr == "set":
            if len(args) != 0:
                unsup("asyncio.Event.set() takes no arguments")
            e_call_rt_void(m, f, "pa_event_set", [recv])
            return e_const_none(m, f)
        if attr == "is_set":
            if len(args) != 0:
                unsup("asyncio.Event.is_set() takes no arguments")
            return e_call_rt(m, f, "pa_event_is_set", IR_BOOL, [recv])
        unsup("'asyncio.Event' has no method '" + attr + "'")
    if b == "asyncio.Lock" or b == "asyncio.Semaphore":
        pre: str = "pa_lock_"
        if b == "asyncio.Semaphore":
            pre = "pa_sem_"
        if attr == "acquire":
            if len(args) != 0:
                unsup(b + ".acquire() takes no arguments")
            v1: int = e_call_rt(m, f, pre + "acquire", mk_future_ty(IR_BOOL), [recv])
            rc_temp_push_borrowed(m, f, v1)
            return v1
        if attr == "release":
            if len(args) != 0:
                unsup(b + ".release() takes no arguments")
            e_call_rt_void(m, f, pre + "release", [recv])
            return e_const_none(m, f)
        if attr == "locked":
            if len(args) != 0:
                unsup(b + ".locked() takes no arguments")
            return e_call_rt(m, f, pre + "locked", IR_BOOL, [recv])
        unsup("'" + b + "' has no method '" + attr + "'")
    if attr == "put":
        av0: int = asyncio_prim_arg1(m, f, env, n, et)
        v2: int = e_call_rt(m, f, "pa_queue_put", mk_future_ty(IR_NONE), [recv, av0])
        rc_temp_push_borrowed(m, f, v2)
        return v2
    if attr == "get":
        if len(args) != 0:
            unsup("asyncio.Queue.get() takes no arguments")
        v3: int = e_call_rt(m, f, "pa_queue_get", mk_future_ty(et), [recv])
        rc_temp_push_borrowed(m, f, v3)
        return v3
    if attr == "qsize":
        if len(args) != 0:
            unsup("asyncio.Queue.qsize() takes no arguments")
        return e_call_rt(m, f, "pa_queue_qsize", IR_INT, [recv])
    if attr == "empty" or attr == "full":
        if len(args) != 0:
            unsup("asyncio.Queue." + attr + "() takes no arguments")
        return e_call_rt(m, f, "pa_queue_" + attr, IR_BOOL, [recv])
    if attr == "join":
        if len(args) != 0:
            unsup("asyncio.Queue.join() takes no arguments")
        v4: int = e_call_rt(m, f, "pa_queue_join", mk_future_ty(IR_NONE), [recv])
        rc_temp_push_borrowed(m, f, v4)
        return v4
    if attr == "task_done":
        if len(args) != 0:
            unsup("asyncio.Queue.task_done() takes no arguments")
        e_call_rt_void(m, f, "pa_queue_task_done", [recv])
        return e_const_none(m, f)
    if attr == "put_nowait":
        av1: int = asyncio_prim_arg1(m, f, env, n, et)
        e_call_rt_void(m, f, "pa_queue_put_nowait", [recv, av1])
        return e_const_none(m, f)
    if attr == "get_nowait":
        if len(args) != 0:
            unsup("asyncio.Queue.get_nowait() takes no arguments")
        v5: int = e_call_rt(m, f, "pa_queue_get_nowait", "unknown", [recv])
        # stage0 lower_method_native：运行时按机器字返回，retype 补静态类型
        # （mov %v；unknown 元素域不需要 mov）。
        if et != "unknown":
            return e_mov(m, f, v5, et)
        return v5
    unsup("'asyncio.Queue' has no method '" + attr + "'")
    return -1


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
        rty: str = asyncio_run_vreg_ty(cty)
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
        if m.expect[0:14] == "asyncio.Queue[" and m.expect[len(m.expect) - 1:len(m.expect)] == "]":
            qt = m.expect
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


# ── R80 T-COV 任务/Future 方法面：stage0 lower_method_task/lower_method_future ──
# 口径（src/lower/method/method_native.cpp；阶段 0 实测 -O0）：
#   * Task/Future 的 done/cancel/cancelled：call_runtime(fn, bool, {recv})；
#   * task.result/future.result：CallRt 以 **unknown** 定义 vreg（stage0 def(t_unknown)），
#     元素类型是堆 → push_temp（borrowed），unknown → push_temp_unknown，标量不压栈；
#   * task.exception/future.exception：call_runtime(fn, "Exception | None", {recv})，
#     结果恒为堆 → push_temp；
#   * Future.set_result(v)：先求值 v（不 coerce），堆/unknown 值 rc_inc(-unknown)，
#     再 call.void pa_future_set_result(recv, v)，返回 const.none；
#   * Future.set_exception(v)：异常对象走 _value；消息串走字符串入口；
#   * Future.add_done_callback(cb)：cb 先 rc_inc(-unknown)，再
#     call.void pa_future_add_callback(recv, cb)，返回 const.none。
TF_METHS: list[str] = [
    "done", "cancel", "cancelled", "result", "exception",
    "set_result", "set_exception", "add_done_callback",
]

def tf_attr_ok(attr: str, is_task: int) -> int:
    # Task/Future 方法名集合（stage0 typecheck call_method_async_ 的两个分支）：
    # set_result/set_exception/add_done_callback 只在 Future 上存在。
    i: int = 0
    while i < len(TF_METHS):
        if TF_METHS[i] == attr:
            if is_task == 1 and i >= 5:
                return 0
            return 1
        i += 1
    return 0

def tf_meth_attr(attr: str) -> int:
    # lower_call.py 分派闸门的判据（接收者族由调用点按静态类型判）。
    return tf_attr_ok(attr, 0)

def tf_exc_value_ty(t: str) -> int:
    # 内建异常（ValueError 等）和用户异常实例均以异常对象传入。
    if is_exc_name(t) == 1:
        return 1
    cix: int = cls_find(t)
    if cix >= 0 and CLASSES[cix].is_exc == 1 and CLASSES[cix].rich == 1:
        return 1
    return 0

def tf_attr_ret(m: IrMod, env: Env, n: Node) -> str:
    # Task/Future 方法调用的静态结果类型（stage0 call_method_async_ 的 elem() 口径）：
    # done/cancel/cancelled -> bool；result -> 接收者元素类型（裸 task/future → unknown）；
    # exception -> "Exception | None"；Future 三个写入方法 -> None；非本族返回 ""。
    fk: list[Node] = maybe_grp(n, "func:")
    if len(fk) != 1:
        return ""
    fn0: Node = fk[0]
    if fn0.kind != "BIN" or fn0.head[0:11] != "Attribute(.":
        return ""
    attr: str = fn0.head[11:len(fn0.head) - 1]
    if tf_attr_ok(attr, 0) == 0:
        return ""
    try:
        bt: str = expr_type(m, env, fn0.kids[0])
    except ValueError:
        return ""
    is_task: int = ty_is_task_ty(bt)
    if is_task == 0 and ty_is_future_ty(bt) == 0:
        return ""
    if tf_attr_ok(attr, is_task) == 0:
        return ""
    if attr == "done" or attr == "cancel" or attr == "cancelled":
        return IR_BOOL
    if attr == "result":
        et: str = ty_awaitable_elem(bt)
        if et == "":
            return "unknown"
        return et
    if attr == "exception":
        return IR_EXC_OPT
    return IR_NONE

def tf_rc_own(m: IrMod, f: IrFn, v: int) -> None:
    # stage0 的「值面所有权交接」：堆值 rc_inc、unknown 域 rc_inc_unknown、标量不动。
    vt: str = f.vtypes[v]
    if is_heap(vt):
        rc_inc(m, f, v)
    elif vt == "unknown":
        rc_inc_unknown(m, f, v)

def gen_task_future_method(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                           is_task: int) -> int:
    # stage0 method.cpp：接收者先求值，再按 attr 走 lower_method_task/future。
    attr: str = fn0.head[11:len(fn0.head) - 1]
    recv_ty: str = expr_type(m, env, fn0.kids[0])
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    args: list[Node] = maybe_grp(n, "args:")
    if attr == "done" or attr == "cancel" or attr == "cancelled":
        if len(args) != 0:
            unsup("task." + attr + "() takes no arguments")
        sym: str = "pa_asyncio_task_" + attr
        if is_task == 0:
            sym = "pa_future_" + attr
        return e_call_rt(m, f, sym, IR_BOOL, [recv])
    if attr == "result" or attr == "exception":
        if len(args) != 0:
            unsup("task." + attr + "() takes no arguments")
        pre: str = "pa_asyncio_task_"
        if is_task == 0:
            pre = "pa_future_"
        if attr == "exception":
            rv: int = e_call_rt(m, f, pre + "exception", IR_EXC_OPT, [recv])
            rc_temp_push_borrowed(m, f, rv)
            return rv
        # stage0：vreg 以 unknown 定义，再按元素类型选临时栈（堆/unknown 才压栈）。
        v: int = e_call_rt(m, f, pre + "result", "unknown", [recv])
        et: str = ty_awaitable_elem(recv_ty)
        if is_heap(et):
            rc_temp_push_borrowed(m, f, v)
        elif et == "unknown" or et == "":
            rc_temp_push_unknown(m, f, v)
        return v
    if is_task == 0 and attr == "set_result":
        if len(args) != 1:
            unsup("future.set_result() takes exactly one argument")
        av: int = gen_expr(m, f, env, args[0])
        tf_rc_own(m, f, av)
        e_call_rt_void(m, f, "pa_future_set_result", [recv, av])
        return e_const_none(m, f)
    if is_task == 0 and attr == "set_exception":
        if len(args) != 1:
            unsup("future.set_exception() takes exactly one argument")
        ev: int = gen_expr(m, f, env, args[0])
        ety: str = f.vtypes[ev]
        sym2: str = "pa_future_set_exception"
        if tf_exc_value_ty(ety) == 1:
            sym2 = "pa_future_set_exception_value"
        elif ety != IR_STR:
            unsup("future.set_exception value type " + ety)
        e_call_rt_void(m, f, sym2, [recv, ev])
        return e_const_none(m, f)
    if is_task == 0 and attr == "add_done_callback":
        if len(args) != 1:
            unsup("future.add_done_callback() takes exactly one argument")
        cb: int = gen_expr(m, f, env, args[0])
        tf_rc_own(m, f, cb)
        e_call_rt_void(m, f, "pa_future_add_callback", [recv, cb])
        return e_const_none(m, f)
    unsup("task/future object has no method '" + attr + "'")
    return -1

# ── R60 covasync3：协程帧里的循环水位（stage0 lower_while/lower_for_range_core ──
# 的 is_generator 分支：不建 rc_mark 水位，改用 cleanup_gen_mark；循环内临时堆值
# 的清理点因此与普通函数不同）。
def coro_loop_mark_emit(m: IrMod, f: IrFn) -> list[int]:
    if f.is_coro == 1:
        return [0, 0, 0]
    return rc_mark_emit(m, f)


def coro_loop_clean(m: IrMod, f: IrFn, mark: list[int]) -> None:
    if f.is_coro == 1:
        cleanup_gen_mark(m, f)
        return
    rc_cleanup(m, f, mark[0])


def coro_loop_done(m: IrMod, f: IrFn, mark: list[int], pushes_before: int) -> None:
    if f.is_coro == 1:
        return
    if f.rc_pushes == pushes_before:
        rc_mark_erase(f, mark)


def coro_stop_slot(m: IrMod, f: IrFn, stop: int) -> int:
    # 生成器/协程里 vreg 不跨挂起存活：range 上界必须落槽（stage0 同口径）。
    if f.is_coro == 1:
        s: int = fn_slot_new(f, IR_INT)
        e_store_slot(m, f, s, stop)
        return s
    return -1


def coro_stop_load(m: IrMod, f: IrFn, stop: int, slot: int) -> int:
    if slot < 0:
        return stop
    return e_load_slot(m, f, slot, IR_INT)
# ── R59 T-COV B08：生成器（yield）最小子集 ──────────────────────────────
# stage0 把「含 yield 的 def」降级成「resume 状态机 + 创建包装」两个函数
#（src/lower/gen_suspend.cpp compile_suspendable_function，frame_kind=0），
# 挂起点发 gen.yield（src/lower/gen.cpp emit_yield），创建包装发 gen.new/gen.set。
# 生成器帧 ABI 与 R57 协程同一条（asm 侧 covasync2 已建模），本段只补 lower 侧。
# 子集边界（其余一律按既有「expr bin Yield」文本 fail-closed，保持 corpus B08 归桶）：
#   * 仅模块级 def；body 必须含 yield；参数限标量域（int/bool/float/u64/None）且已注解；
#   * 返回注解必须是 Generator[Y, ...] / Generator[Y]（ann_ty 已解码成 generator[Y]），
#     Y 限 int/bool/float/None/u64/str；
#   * body 只允许：yield 表达式语句（挂起值可任意表达式，挂起位置只此一种）、
#     标量简单表达式语句、单名标量赋值/标注赋值、`return`（无值）、`pass`、if/else；
#     不含 while/for/yield from（子集外 → yield 处正常 fail-closed）、try/with/raise/
#     delete/match/嵌套 def/class/global/async；
#   * 生成器帧槽限标量域（堆帧槽释放口径未建模时 fail-closed）。


def gen_unsup(msg: str) -> None:
    # 已判定为生成器但形态超出子集：文本前缀保留 corpus_gaps B08 归桶口径。
    unsup("expr bin Yield (generator subset: " + msg + ")")


# R80：close 重放深度（0=正常降级；1=正在发射 g.close 的 finally 重放）。
# close 通过重放 finally 体清理；体里还有挂起点时 CPython 报 RuntimeError
# "generator ignored GeneratorExit"，而不是真的再挂起一次（stage0 gen.cpp
# reject_suspend_in_close）。用全局计数而不是 IrFn 新字段：字段定义在
# lower_base.py（本段不拥有），全局在单线程编译里等价。
GEN_CLOSE_REPLAY: list[int] = [0]




def gen_decl_elem_ty(rtx: str) -> str:
    # generator[Y] -> Y（只认标量/str/None 元素面；非生成器/复杂元素面返回 ""）。
    if len(rtx) < 12:
        return ""
    if rtx[0:10] != "generator[":
        return ""
    if rtx[len(rtx) - 1:len(rtx)] != "]":
        return ""
    inner: str = rtx[10:len(rtx) - 1]
    if inner == "":
        return ""
    if inner == IR_STR:
        return inner
    if inner == "unknown":
        return inner
    if async_scalar_ty(inner) == 1:
        return inner
    # R89：生成器元素也可以是函数值（推导式里的 lambda 合成生成器直接 yield
    # 闭包；[lambda: ... for ...] 形态）。函数值在帧槽里是堆指针，跨挂起由
    # 帧注册表持有，与普通堆槽同口径。
    if inner[0:5] == "func(":
        return inner
    # R89：生成器元素也可以是容器（dict 推导式合成生成器 yield (k, v) 元组，
    # 以及内层按 list/set 推导式合成的情形）。元素面仍按 sup_ty_final 收窄，
    # 不支持的容器元素继续 fail-closed。
    if (ty_is_tuple_ty(inner) == 1 or ty_is_list_ty(inner) == 1 or
            ty_is_dict_ty(inner) == 1 or ty_is_set_ty(inner) == 1):
        if sup_ty_final(inner) == 1:
            return inner
    return ""
