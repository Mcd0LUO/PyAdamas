# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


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
        # Sync generator return enters yield-from as unknown; box None/bool/float (ints stay raw).
        if rv0 >= 0:
            rtd0: str = rty0
            if rtd0 == "":
                rtd0 = "unknown"
            rv0 = coerce(m, f, rv0, rtd0, "unknown")
            rty0 = f.vtypes[rv0]
        # Spill return value to a temp frame slot before cleanups run so cleanup
        # cannot release a returned binding (e.g. except E as e: return e) before gen_finish.
        if rv0 >= 0 and len(f.cleanups) > 0:
            rt1: str = rty0
            if rt1 == "":
                rt1 = "unknown"
            rs1: int = fn_slot_new(f, rt1)
            if is_heap(m.imports, rt1) == 1:
                store_tmp_slot(m, f, rs1, rv0, rt1)
            elif rt1 == "unknown":
                old1: int = e_load_slot(m, f, rs1, rt1)
                rc_inc_unknown(m, f, rv0)
                e_store_slot(m, f, rs1, rv0)
                rc_dec_unknown(m, f, old1)
                f.ownership.acquire(rs1)
            else:
                e_store_slot(m, f, rs1, rv0)
            emit_cleanup_exits(m, f, env, 0)
            gen_finish(m, f, e_load_slot(m, f, rs1, rt1), rt1)
            return
        emit_cleanup_exits(m, f, env, 0)
        gen_finish(m, f, rv0, rty0)
        return
    if f.gen_kind == 3:  # Async generator evaluates return value but passes no operand to gen_finish.
        emit_cleanup_exits(m, f, env, 0)
        gen_finish(m, f, -1, "")
        return
    # Spill coroutine return to a frame slot before cleanups (cleanups may await).
    rs0: int = -1
    if rv0 >= 0:
        rs0 = fn_slot_new(f, rty0)
        # Retain borrowed values (e.g. const.str) when storing into temp frame slot.
        store_tmp_slot(m, f, rs0, rv0, rty0)
    emit_cleanup_exits(m, f, env, 0)
    if rs0 >= 0:
        rv0 = e_load_slot(m, f, rs0, rty0)
    gen_finish(m, f, rv0, rty0)
def bind_nested_async(m: IrMod, f: IrFn, env: Env, n: Node, nm: str, fi: int,
                      fidx: int) -> None:
    # Nested async def emits resume + wrapper slots and stores closure env in frame.
    child: ChildCaps = next_child_caps(f)
    caps: list[ClosureEntry] = child.entries
    if ty_is_asyncgen(m.fn_info[fi - 1].abi_return):
        unsup("nested async function")
    compile_coro_pair(m, nm + "_" + str(fidx), fidx, m.fn_info[fi - 1].abi_return,
                      grp(n, "body:"), abi_param_names(n), m.fn_info[fi - 1].params,
                      2, caps, checked_captures(f, caps), m.body_plans[fi])
    suspend_defaults(m, f, env, fi, nm, fidx + 1, caps)


def gen_funcdef_async_hook(m: IrMod, f: IrFn, env: Env, n: Node, nm: str,
                           fi: int, fidx: int) -> None:
    if f.idx != 0:
        if async_genexpr_def(n):
            bind_async_genexpr(m, f, n, nm, fi, fidx)
            return
        bind_nested_async(m, f, env, n, nm, fi, fidx)
        return
    if ty_is_asyncgen(m.fn_info[fi - 1].abi_return):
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
    # Returns vreg, or -2 for non-asyncio attributes.
    if not is_attribute_expr(fn0):
        return -2
    amod: str = mod_node_module(m.imports, fn0.kids[0])
    if amod != "asyncio":
        return -2
    return gen_asyncio_call(m, f, env, n, fn0.head[11:len(fn0.head) - 1])
def ann_async_attr_ty(mod: str, nm: str) -> str:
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


def ann_async_sub_ty(imports_ctx: PyImportContext, base: Node, arg: Node) -> str:
    # Normalize Coroutine/Task/Future/AsyncGenerator and asyncio.Queue[T] annotations.
    if is_attribute_expr(base):
        mod: str = mod_node_module(imports_ctx, base.kids[0])
        nm0: str = base.head[11:len(base.head) - 1]
        if mod == "asyncio" and nm0 == "Queue":
            return "asyncio.Queue[" + ann_ty(imports_ctx, arg) + "]"
        return ""
    if not is_name_expr(base):
        return ""
    bn: str = head_args(base.head)
    if bn == "Coroutine":
        if arg.kind != "SEQ":
            return mk_coro_ty(ann_ty(imports_ctx, arg))
        if arg.kind != "SEQ" or arg.head != "Tuple" or len(arg.kids) != 3:
            unsup("annotation Coroutine shape")
        return mk_coro_ty(ann_ty(imports_ctx, arg.kids[2]))
    if bn == "Task":
        return mk_task_ty(ann_ty(imports_ctx, arg))
    if bn == "Future":
        return mk_future_ty(ann_ty(imports_ctx, arg))
    if bn == "AsyncGenerator":
        if arg.kind == "SEQ" and arg.head == "Tuple" and len(arg.kids) > 0:
            return "asyncgen[" + ann_ty(imports_ctx, arg.kids[0]) + "]"
        return "asyncgen[" + ann_ty(imports_ctx, arg) + "]"
    return ""


def asyncio_prim_base(t: str) -> str:
    if t in ("asyncio.Event", "asyncio.Lock", "asyncio.Semaphore"):
        return t
    if t == "asyncio.Queue":
        return "asyncio.Queue"
    if t.startswith("asyncio.Queue[") and t[len(t) - 1:len(t)] == "]":
        return "asyncio.Queue"
    return ""


def asyncio_queue_elem(t: str) -> str:
    if t.startswith("asyncio.Queue[") and t[len(t) - 1:len(t)] == "]":
        return t[14:len(t) - 1]
    return "unknown"


def asyncio_prim_meth_ret(rt: str, attr: str) -> str:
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
    if b in ("asyncio.Lock", "asyncio.Semaphore"):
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
    if attr in ("empty", "full"):
        return IR_BOOL
    if attr == "join":
        return mk_future_ty(IR_NONE)
    if attr in ("task_done", "put_nowait"):
        return IR_NONE
    if attr == "get_nowait":
        return asyncio_queue_elem(rt)
    unsup("'asyncio.Queue' has no method '" + attr + "'")
    return ""


def asyncio_prim_receiver_meth_ret(m: IrMod, env: Env, n: Node) -> str:
    fk: list[Node] = maybe_grp(n, "func:")
    if len(fk) != 1:
        return ""
    fn0: Node = fk[0]
    if not is_attribute_expr(fn0):
        return ""
    rt: str = ""
    try:
        rt = expr_type(m, env, fn0.kids[0])
    except ValueError:
        return ""
    return asyncio_prim_meth_ret(rt, fn0.head[11:len(fn0.head) - 1])


def asyncio_prim_arg1(m: IrMod, f: IrFn, env: Env, n: Node, et: str) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("asyncio.Queue method takes exactly one argument")
    aty: str = expr_type(m, env, args[0])
    av: int = gen_expr(m, f, env, args[0])
    return coerce(m, f, av, aty, et)


def gen_asyncio_prim_method(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                            attr: str) -> int:
    # Receiver is evaluated at the call site before arguments.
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
            if args:
                unsup("asyncio.Event.wait() takes no arguments")
            v0: int = e_call_rt(m, f, "pa_event_wait", mk_future_ty(IR_BOOL), [recv])
            rc_temp_push_borrowed(m, f, v0)
            return v0
        if attr == "set":
            if args:
                unsup("asyncio.Event.set() takes no arguments")
            e_call_rt_void(m, f, "pa_event_set", [recv])
            return e_const_none(m, f)
        if attr == "is_set":
            if args:
                unsup("asyncio.Event.is_set() takes no arguments")
            return e_call_rt(m, f, "pa_event_is_set", IR_BOOL, [recv])
        unsup("'asyncio.Event' has no method '" + attr + "'")
    if b in ("asyncio.Lock", "asyncio.Semaphore"):
        pre: str = "pa_lock_"
        if b == "asyncio.Semaphore":
            pre = "pa_sem_"
        if attr == "acquire":
            if args:
                unsup(b + ".acquire() takes no arguments")
            v1: int = e_call_rt(m, f, pre + "acquire", mk_future_ty(IR_BOOL), [recv])
            rc_temp_push_borrowed(m, f, v1)
            return v1
        if attr == "release":
            if args:
                unsup(b + ".release() takes no arguments")
            e_call_rt_void(m, f, pre + "release", [recv])
            return e_const_none(m, f)
        if attr == "locked":
            if args:
                unsup(b + ".locked() takes no arguments")
            return e_call_rt(m, f, pre + "locked", IR_BOOL, [recv])
        unsup("'" + b + "' has no method '" + attr + "'")
    if attr == "put":
        av0: int = asyncio_prim_arg1(m, f, env, n, et)
        v2: int = e_call_rt(m, f, "pa_queue_put", mk_future_ty(IR_NONE), [recv, av0])
        rc_temp_push_borrowed(m, f, v2)
        return v2
    if attr == "get":
        if args:
            unsup("asyncio.Queue.get() takes no arguments")
        v3: int = e_call_rt(m, f, "pa_queue_get", mk_future_ty(et), [recv])
        rc_temp_push_borrowed(m, f, v3)
        return v3
    if attr == "qsize":
        if args:
            unsup("asyncio.Queue.qsize() takes no arguments")
        return e_call_rt(m, f, "pa_queue_qsize", IR_INT, [recv])
    if attr in ("empty", "full"):
        if args:
            unsup("asyncio.Queue." + attr + "() takes no arguments")
        return e_call_rt(m, f, "pa_queue_" + attr, IR_BOOL, [recv])
    if attr == "join":
        if args:
            unsup("asyncio.Queue.join() takes no arguments")
        v4: int = e_call_rt(m, f, "pa_queue_join", mk_future_ty(IR_NONE), [recv])
        rc_temp_push_borrowed(m, f, v4)
        return v4
    if attr == "task_done":
        if args:
            unsup("asyncio.Queue.task_done() takes no arguments")
        e_call_rt_void(m, f, "pa_queue_task_done", [recv])
        return e_const_none(m, f)
    if attr == "put_nowait":
        av1: int = asyncio_prim_arg1(m, f, env, n, et)
        e_call_rt_void(m, f, "pa_queue_put_nowait", [recv, av1])
        return e_const_none(m, f)
    if attr == "get_nowait":
        if args:
            unsup("asyncio.Queue.get_nowait() takes no arguments")
        v5: int = e_call_rt(m, f, "pa_queue_get_nowait", "unknown", [recv])
        # Runtime returns a raw machine word; emit mov to attach static type (except unknown).
        if et != "unknown":
            return e_mov(m, f, v5, et)
        return v5
    unsup("'asyncio.Queue' has no method '" + attr + "'")
    return -1


# asyncio member signatures for from-import global type text.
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


def asyncio_imp_ty(name: str) -> str:
    for row in ASYNCIO_IMP_TYS:
        separator: int = row.find("|")
        if separator >= 0 and row[:separator] == name:
            return row[separator + 1:]
    return ""

def gen_asyncio_call(m: IrMod, f: IrFn, env: Env, n: Node, member: str) -> int:
    if call_has_keywords(n) == 1:
        unsup("asyncio." + member + "() does not take keyword arguments")
    args: list[Node] = maybe_grp(n, "args:")
    if member == "run":
        if len(args) != 1:
            unsup("asyncio.run() takes exactly one coroutine")
        cty: str = expr_type(m, env, args[0])
        if not ty_is_coroutine(cty) and cty != "unknown":
            unsup("asyncio.run() expects a coroutine")
        rty: str = asyncio_run_vreg_ty(cty)
        v: int = gen_expr(m, f, env, args[0])
        r: int = e_call_rt(m, f, "pa_asyncio_run", rty, [v])
        if is_heap(m.imports, rty):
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
        if args:
            unsup("asyncio.Future() takes no arguments")
        r3: int = e_call_rt(m, f, "pa_asyncio_future_new", mk_future_ty("unknown"), [])
        rc_temp_push_borrowed(m, f, r3)
        return r3
    if member == "Event":
        if args:
            unsup("asyncio.Event() takes no arguments")
        r4: int = e_call_rt(m, f, "pa_event_new", "asyncio.Event", [])
        rc_temp_push_borrowed(m, f, r4)
        return r4
    if member == "Lock":
        if args:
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
                            [maxsize, e_const_int(m, f, queue_kind_of_ty(m.imports, qt))])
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
        if args:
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
    if member in ("wait_readable", "wait_writable"):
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
            ckok = own_kind_of(m.imports, ckel)
        r12: int = e_call_rt(m, f, "pa_asyncio_create_task", ckty,
                             [ckv, e_const_int(m, f, ckok)])
        rc_temp_push_borrowed(m, f, r12)
        return r12
    if member == "gather":
        gty: str = asyncio_gather_ret_ty(m, env, args)
        vals: list[int] = []
        for arg in args:
            gather_value: int = gen_expr(m, f, env, arg)
            value_type: str = f.vtypes[gather_value]
            if is_heap(m.imports, value_type):
                rc_inc(m, f, gather_value)
            elif value_type == "unknown":
                rc_inc_unknown(m, f, gather_value)
            vals.append(gather_value)
        L: int = e_list_new(m, f, vals, "list[unknown]")
        rc_temp_push_borrowed(m, f, L)
        rl: str = coroutine_inner(gty)
        gkind: int = e_const_int(m, f, list_kind_filled_ty(m.imports, rl))
        r13: int = e_call_rt(m, f, "pa_asyncio_gather", gty, [L, gkind])
        rc_temp_push_borrowed(m, f, r13)
        return r13
    unsup("asyncio." + member + " is not supported by the code generator yet")
    return -1


def ty_is_task_ty(t: str) -> bool:
    return t == "task" or t.startswith("task[")


def ty_is_future_ty(t: str) -> bool:
    return t == "future" or t.startswith("future[")


def task_future_method_ret_ty(attr: str) -> str:
    # Only done/cancel/cancelled are modeled on Task/Future here; others fail closed.
    if attr in ("done", "cancel", "cancelled"):
        return IR_BOOL
    unsup("task/future object has no method '" + attr + "'")
    return ""


# Task/Future methods: result defines unknown vreg and pushes temp stack only for
# heap/unknown; exception returns 'Exception | None' on temp stack; Future setters
# retain heap/unknown arguments.
def tf_attr_ok(attr: str, is_task: bool) -> bool:
    # Future write methods are disallowed on Task regardless of method-table slot.
    if attr in ("done", "cancel", "cancelled", "result", "exception"):
        return True
    return not is_task and attr in ("set_result", "set_exception", "add_done_callback")

def tf_exc_value_ty(scope_ctx: PyImportContext, t: str) -> bool:
    # Both builtin and user exception instances are passed as exception objects.
    if is_exc_name(t):
        return True
    cix: int = cls_find(scope_ctx, t)
    if cix >= 0 and scope_ctx.registry.items[cix].is_exc == 1 and scope_ctx.registry.items[cix].rich == 1:
        return True
    return False

def tf_attr_ret(m: IrMod, env: Env, n: Node) -> str:
    fk: list[Node] = maybe_grp(n, "func:")
    if len(fk) != 1:
        return ""
    fn0: Node = fk[0]
    if not is_attribute_expr(fn0):
        return ""
    attr: str = fn0.head[11:len(fn0.head) - 1]
    if not tf_attr_ok(attr, False):
        return ""
    try:
        bt: str = expr_type(m, env, fn0.kids[0])
    except ValueError:
        return ""
    is_task: bool = ty_is_task_ty(bt)
    if not is_task and not ty_is_future_ty(bt):
        return ""
    if not tf_attr_ok(attr, is_task):
        return ""
    if attr in ("done", "cancel", "cancelled"):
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
    # Ownership handoff: heap uses rc_inc, unknown uses rc_inc_unknown, scalars are no-ops.
    vt: str = f.vtypes[v]
    if is_heap(m.imports, vt):
        rc_inc(m, f, v)
    elif vt == "unknown":
        rc_inc_unknown(m, f, v)

def gen_task_future_method(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                           is_task: bool) -> int:
    attr: str = fn0.head[11:len(fn0.head) - 1]
    recv_ty: str = expr_type(m, env, fn0.kids[0])
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    args: list[Node] = maybe_grp(n, "args:")
    if attr in ("done", "cancel", "cancelled"):
        if args:
            unsup("task." + attr + "() takes no arguments")
        sym: str = "pa_asyncio_task_" + attr
        if not is_task:
            sym = "pa_future_" + attr
        return e_call_rt(m, f, sym, IR_BOOL, [recv])
    if attr in ("result", "exception"):
        if args:
            unsup("task." + attr + "() takes no arguments")
        pre: str = "pa_asyncio_task_"
        if not is_task:
            pre = "pa_future_"
        if attr == "exception":
            rv: int = e_call_rt(m, f, pre + "exception", IR_EXC_OPT, [recv])
            rc_temp_push_borrowed(m, f, rv)
            return rv
        v: int = e_call_rt(m, f, pre + "result", "unknown", [recv])
        et: str = ty_awaitable_elem(recv_ty)
        if is_heap(m.imports, et):
            rc_temp_push_borrowed(m, f, v)
        elif et in ("unknown", ""):
            rc_temp_push_unknown(m, f, v)
        return v
    if not is_task and attr == "set_result":
        if len(args) != 1:
            unsup("future.set_result() takes exactly one argument")
        av: int = gen_expr(m, f, env, args[0])
        tf_rc_own(m, f, av)
        e_call_rt_void(m, f, "pa_future_set_result", [recv, av])
        return e_const_none(m, f)
    if not is_task and attr == "set_exception":
        if len(args) != 1:
            unsup("future.set_exception() takes exactly one argument")
        ev: int = gen_expr(m, f, env, args[0])
        ety: str = f.vtypes[ev]
        sym2: str = "pa_future_set_exception"
        if tf_exc_value_ty(m.imports, ety):
            sym2 = "pa_future_set_exception_value"
        elif ety != IR_STR:
            unsup("future.set_exception value type " + ety)
        e_call_rt_void(m, f, sym2, [recv, ev])
        return e_const_none(m, f)
    if not is_task and attr == "add_done_callback":
        if len(args) != 1:
            unsup("future.add_done_callback() takes exactly one argument")
        cb: int = gen_expr(m, f, env, args[0])
        tf_rc_own(m, f, cb)
        e_call_rt_void(m, f, "pa_future_add_callback", [recv, cb])
        return e_const_none(m, f)
    unsup("task/future object has no method '" + attr + "'")
    return -1

# Coroutines use cleanup_gen_mark instead of rc_mark for loop temporary cleanup.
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
    # Range upper bound must live in a frame slot because vregs do not cross suspend points.
    if f.is_coro == 1:
        s: int = fn_slot_new(f, IR_INT)
        e_store_slot(m, f, s, stop)
        return s
    return -1


def coro_stop_load(m: IrMod, f: IrFn, stop: int, slot: int) -> int:
    if slot < 0:
        return stop
    return e_load_slot(m, f, slot, IR_INT)
# Generator lowering emits resume + wrapper functions sharing the coroutine frame ABI.
# Unsupported generator shapes fail closed with the corpus yield diagnostic prefix.


def gen_unsup(msg: str) -> None:
    # Preserve the diagnostic prefix for unsupported generator shapes.
    unsup("expr bin Yield (generator subset: " + msg + ")")



def gen_decl_elem_ty(imports_ctx: PyImportContext, rtx: str) -> str:
    if len(rtx) < 12:
        return ""
    if not rtx.startswith("generator["):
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
    if async_scalar_ty(inner):
        return inner
    # Function-value generator elements are heap pointers held by the frame registry.
    if inner.startswith("func("):
        return inner
    # Container elements are narrowed by sup_ty_final; unsupported ones fail closed.
    if (ty_is_tuple_ty(inner) == 1 or ty_is_list_ty(inner) == 1 or
            ty_is_dict_ty(inner) or ty_is_set_ty(inner)):
        if sup_ty_final(imports_ctx, inner) == 1:
            return inner
    return ""
