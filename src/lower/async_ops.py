# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

def lower_file_ir(path: str) -> str:
    return lower_source_text(read_source(path), path)

# resume and creator wrapper share slot layout; clear temps and detach handlers before await/yield,
# rearm on resume. Generators also record cleanup actions for reverse execution on close.
# Async iteration and async context managers share async_suspend_value.


def sig_heap_ok(t: str) -> bool:
    # Generator/asyncgen/coroutine values are RC heap types; passing them as
    # params/fields/returns needs no value-level lowering (handled by yield/await).
    if t == "generator" or t.startswith("generator["):
        return True
    if t == "asyncgen" or t.startswith("asyncgen["):
        return True
    if t == "coroutine" or t.startswith("coroutine["):
        return True
    return False


def async_unsup() -> None:
    unsup("async function")


def async_method_ret(rt: str) -> str:
    # Stored return type of an async method is coroutine[T]; unannotated fails closed.
    if rt == "":
        async_unsup()
    return "coroutine[" + rt + "]"


def method_is_async(ci: Cls, j: int) -> bool:
    return ci.method_defs[j].head.find(" async") >= 0


def coroutine_inner(t: str) -> str:
    if t.startswith("coroutine[") and t[len(t) - 1:len(t)] == "]":
        return t[10:len(t) - 1]
    return ""


def ty_is_coroutine(t: str) -> bool:
    if t == "coroutine" or t.startswith("coroutine["):
        return True
    return False


def ty_awaitable_elem(t: str) -> str:
    # Return element type T of coroutine/task/future, or "" if not awaitable.
    if t == "coroutine" or t.startswith("coroutine["):
        return coroutine_inner(t)
    if t.startswith("task[") and t[len(t) - 1:len(t)] == "]":
        return t[5:len(t) - 1]
    if t.startswith("future[") and t[len(t) - 1:len(t)] == "]":
        return t[7:len(t) - 1]
    return ""


def ty_is_awaitable(t: str) -> bool:
    if ty_is_coroutine(t):
        return True
    return ty_awaitable_elem(t) != ""


def await_result_ty(t: str) -> str:
    inner: str = ty_awaitable_elem(t)
    if inner != "":
        return inner
    if ty_is_coroutine(t):
        return "unknown"
    if t in ("unknown", ""):
        return "unknown"
    async_unsup()
    return "unknown"


def async_scalar_ty(t: str) -> bool:
    # Scalar-only subset; heap params/locals/returns are not modeled here.
    if t == IR_INT or t == IR_BOOL or t == IR_FLOAT or t == IR_NONE:
        return True
    return t == "u64"


# Supported asyncio module members; unlisted members fail closed.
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


def asyncio_member_name(imports_ctx: PyImportContext, n: Node) -> str:
    fk: list[Node] = maybe_grp(n, "func:")
    if len(fk) != 1:
        return ""
    fn0: Node = fk[0]
    if not is_attribute_expr(fn0):
        return ""
    if mod_node_module(imports_ctx, fn0.kids[0]) != "asyncio":
        return ""
    return fn0.head[11:len(fn0.head) - 1]


def async_call_shape_ok(imports_ctx: PyImportContext, e: Node) -> int:
    # Whitelist call shapes in value/await position; lowering checks types fail-closed.
    if e.kind != "CALL":
        return 0
    fk: list[Node] = maybe_grp(e, "func:")
    if len(fk) != 1:
        return 0
    fn0: Node = fk[0]
    if is_name_expr(fn0):
        return 1
    if is_attribute_expr(fn0):
        member: str = asyncio_member_name(imports_ctx, e)
        if member != "":
            return asyncio_name_ok(member)
        return 1
    return 0


def async_awaitable_ok(imports_ctx: PyImportContext, e: Node) -> None:
    # await operands allow value expressions; gen_await validates awaitable type statically.
    if is_name_expr(e):
        return
    if e.kind == "CALL" and async_call_shape_ok(imports_ctx, e) == 1:
        return
    async_unsup()


def async_simple_expr(imports_ctx: PyImportContext, e: Node) -> int:
    # Simple non-await scalar expression whitelist (excludes str/bytes heap values).
    if e.kind == "LEAF":
        h: str = e.head
        if h[0:5] == "Name(":
            return 1
        if h[0:9] == "Constant(":
            inner: str = const_inner(h)
            if inner in ("None", "True", "False"):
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
            return async_call_shape_ok(imports_ctx, e)
        args: list[Node] = maybe_grp(e, "args:")
        i: int = 0
        while i < len(args):
            if async_simple_expr(imports_ctx, args[i]) == 0:
                return 0
            i += 1
        return 1
    if e.kind == "BIN":
        h = e.head
        if h[0:11] == "Attribute(.":
            # Allow scalar self.<field> reads in methods; reject non-self receivers.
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
        if async_simple_expr(imports_ctx, e.kids[i]) == 0:
            return 0
        i += 1
    i = 0
    while i < len(e.groups):
        j: int = 0
        while j < len(e.groups[i].kids):
            if async_simple_expr(imports_ctx, e.groups[i].kids[j]) == 0:
                return 0
            j += 1
        i += 1
    return 1


def async_check_stmt(st: Node) -> None:
    k: str = st.kind
    if k == "LABELED":
        h: str = st.head
        if h == "Assign":
            tg: Node = grp(st, "target:")[0]
            if is_attribute_expr(tg):
                return
            if not is_name_expr(tg):
                async_unsup()
            return
        if h == "AnnAssign":
            tg2: Node = grp(st, "target:")[0]
            if not is_name_expr(tg2):
                async_unsup()
            return
        if h.startswith("AugAssign("):
            return
        async_unsup()
    if k == "BIN":
        if st.head == "ExprStmt":
            return
        if st.head == "Return":
            return
        if st.head == "Raise":
            return
        if st.head == "Delete":
            for target in st.kids:
                if not is_name_expr(target):
                    async_unsup()
            return
        async_unsup()
    if k == "LEAF":
        if st.head == "Pass" or st.head == "Break" or st.head == "Continue":
            # Early break/continue exits emit cleanups via loop_brk/loop_cont.
            return
        async_unsup()
    if k == "IF":
        i: int = 0
        while i < len(st.groups):
            g: Group = st.groups[i]
            if g.label == "branch(test):":
                pass
            else:
                j: int = 0
                while j < len(g.kids):
                    async_check_stmt(g.kids[j])
                    j += 1
            i += 1
        return
    if k in ("WHILE", "FOR"):
        i = 0
        while i < len(st.groups):
            g2: Group = st.groups[i]
            if g2.label == "body:" or g2.label == "orelse:":
                j2: int = 0
                while j2 < len(g2.kids):
                    async_check_stmt(g2.kids[j2])
                    j2 += 1
            i += 1
        return
    if k == "TRY":
        # try/except uses setjmp; finally uses the suspendable state-machine
        # path via gen_finally's is_coro branch (pend slot + ExcDone.pending_slot).
        i = 0
        while i < len(st.groups):
            g3: Group = st.groups[i]
            j3: int = 0
            while j3 < len(g3.kids):
                async_check_stmt(g3.kids[j3])
                j3 += 1
            i += 1
        return
    if k == "WITH":
        # Both with and async with are admitted; handlers are snapshotted across suspend.
        i = 0
        while i < len(st.groups):
            g4: Group = st.groups[i]
            if g4.label == "":
                j4: int = 0
                while j4 < len(g4.kids):
                    async_check_stmt(g4.kids[j4])
                    j4 += 1
            i += 1
        return
    # Nested coroutine bodies are independently checked by _check_func_stream.
    if k == "FUNCDEF" and st.head.find(" async") >= 0:
        return
    async_unsup()


def async_subtree_has_await(n: Node, depth: int) -> bool:
    # Only allow the comprehension's own async iteration; nested suspends clear outer temps.
    if (n.kind == "BIN" and n.head == "Await") or (depth > 1 and n.head == "Comprehension async"):
        return True
    if n.kind == "FUNCDEF" or n.kind == "CLASSDEF" or n.kind == "LAMBDA":
        return False
    i: int = 0
    while i < len(n.kids):
        if async_subtree_has_await(n.kids[i], depth + 1):
            return True
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        k2: int = 0
        while k2 < len(gk):
            if async_subtree_has_await(gk[k2], depth + 1):
                return True
            k2 += 1
        j += 1
    return False


def async_body_ok(m: IrMod, n: Node) -> None:
    # Validate minimal async def subset; bodies containing yield lower as asyncgen[Y].
    body: list[Node] = grp(n, "body:")
    agen_y: int = cov_has_yield_block(body)
    r: str = ret_ty(m.imports, n)
    if r == "" and agen_y == 0:
        if async_ret_missing_none(body):
            r = IR_NONE
        else:
            r = async_infer_ret(m, n, body)
    r = async_ret_fill(r)
    # Unknown return type is valid; coroutine results transfer as unknown words.
    if agen_y == 0 and not async_scalar_ty(r) and is_heap(m.imports, r) == 0 and r != "unknown":
        async_unsup()
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if (a.kind == "posonly" or a.kind == "arg" or a.kind == "kwonly") and not async_genexpr_def(n):
            t: str = ann_ty(m.imports, a.ann)
            # Empty annotation "" means unannotated; infer_missing_annot fills it or infer_validate rejects it.
            if (t != "" and not async_scalar_ty(t) and is_heap(m.imports, t) == 0 and
                    t != "unknown"):
                async_unsup()
        i += 1
    i = 0
    while i < len(body):
        async_check_stmt(body[i])
        i += 1


def cleanup_gen_mark(m: IrMod, f: IrFn) -> None:
    # Reload temp-stack watermark from frame slot before cleanup.
    if f.gen_mark_slot < 0:
        return
    mv: int = e_load_slot(m, f, f.gen_mark_slot, IR_INT)
    rc_cleanup(m, f, mv)


def exc_enter_coro(m: IrMod, f: IrFn) -> None:
    # Attach this frame's exception context on resume.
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
    # Transfer return value ownership before temp/slot cleanup and exc_leave,
    # since frame slots may hold the sole strong reference.
    # Sync generators and dynamic coroutines box bare returns as None singleton
    # so unknown-domain await/yield from does not observe raw 0.
    if m.policy.generator_protocol and v < 0 and (f.gen_kind == 1 or (f.gen_kind == 2 and is_dyn_ty(f.gen_async_result))):
        v = e_call_rt(m, f, "pa_dyn_none", "unknown", [])
        rty = "unknown"
    if v >= 0:
        if is_heap(m.imports, rty):
            rc_inc(m, f, v)
        elif rty == "unknown":
            rc_inc_unknown(m, f, v)
    cleanup_gen_mark(m, f)
    release_heap_slots(m, f)
    exc_leave_coro(m, f)
    if v >= 0:
        builder_emit(m, f, rec_unary("gen.done", v))
    else:
        builder_emit(m, f, rec_simple("gen.done"))


def async_suspend_owned(m: IrMod, f: IrFn, wv: int, rt: str) -> int:
    # Suspend on an awaitable: transfer awaitable ownership to out, detach exc
    # context, clear temps, detach handlers, emit gen.await, then gen.sent on resume.
    if f.replaying_close:
        unsup("await in generator close cleanup")
    wvt: str = f.vtypes[wv]
    if is_heap(m.imports, wvt):
        rc_inc(m, f, wv)
    elif wvt == "unknown":
        rc_inc_unknown(m, f, wv)
    exc_leave_coro(m, f)
    cleanup_gen_mark(m, f)
    gen_suspend_handlers(m, f)
    sid: int = f.gen_state_next
    f.gen_state_next += 1
    cont: int = fn_new_block(f, "g.await")
    f.gen_states.append(sid)
    f.gen_cont.append(cont)
    gen_snap_capture(f)
    if f.gen_kind == 3:
        gen_ck_capture(f)
    builder_emit(m, f, rec_frame("gen.await", wv, sid, -1))
    fn_switch(f, cont)
    return builder_def(m, f, rt, rec_simple("gen.sent"))


def async_result_temp(m: IrMod, f: IrFn, sent: int, rt: str) -> None:
    # Register only after leaving any handler that cleans the temporary stack.
    if is_heap(m.imports, rt):
        rc_temp_push_borrowed(m, f, sent)
    elif rt == "unknown" and m.policy.dynamic_values:
        rc_temp_push_unknown(m, f, sent)


def async_suspend_value(m: IrMod, f: IrFn, wv: int, rt: str) -> int:
    sent: int = async_suspend_owned(m, f, wv, rt)
    async_result_temp(m, f, sent, rt)
    return sent


def gen_await(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    if f.is_coro != 1:
        async_unsup()
    aw: Node = n.kids[0]
    wt: str = expr_type(m, env, aw)
    rt: str = ""
    if ty_is_awaitable(wt):
        rt = await_result_ty(wt)
    elif wt == "unknown":
        rt = "unknown"
    else:
        async_unsup()
    wv: int = gen_expr(m, f, env, aw)
    return async_suspend_value(m, f, wv, rt)


def mk_coro_ty(t: str) -> str:
    return "coroutine[" + t + "]"


def mk_task_ty(t: str) -> str:
    return "task[" + t + "]"


def mk_future_ty(t: str) -> str:
    return "future[" + t + "]"


def mk_queue_ty(t: str) -> str:
    return "asyncio.Queue[" + t + "]"


def list_kind_filled_ty(imports_ctx: PyImportContext, t: str) -> int:
    # List element kind: 0 non-heap, 1 heap, 2 mixed/unknown, 4 all float.
    if t.startswith("list[") and t[len(t) - 1:len(t)] == "]":
        e: str = t[5:len(t) - 1]
        if e == "unknown":
            return 2
        if e == IR_FLOAT:
            return 4
        if is_heap(imports_ctx, e):
            return 1
        return 0
    return 2


def queue_kind_of_ty(imports_ctx: PyImportContext, t: str) -> int:
    # Queue element kind: 1 for unknown/reference domain, 0 for non-heap scalars.
    if t.startswith("asyncio.Queue[") and t[len(t) - 1:len(t)] == "]":
        e: str = t[14:len(t) - 1]
        if e == "unknown":
            return 1
        if is_heap(imports_ctx, e):
            return 1
        return 0
    return 1


def ty_join_narrow(a: str, b: str) -> str:
    # Narrow join for gather element types; return "" if incompatible.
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
    # asyncio.run degrades float results to unknown (returned as raw word bits).
    inner: str = coroutine_inner(cty)
    if inner == "":
        return "unknown"
    if inner == "unknown":
        return "unknown"
    return inner


def asyncio_gather_ret_ty(m: IrMod, env: Env, args: list[Node]) -> str:
    # gather returns coroutine[list[join(elem_types)]]; non-awaitables fail closed.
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
    # Static result type for asyncio calls (shared by attr and from-import forms).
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
        # Annotated Queue assignment forwards target element type to constructor.
        if m.expect[0:14] == "asyncio.Queue[" and m.expect[len(m.expect) - 1:len(m.expect)] == "]":
            return m.expect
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
    if member in ("wait_readable", "wait_writable"):
        return mk_coro_ty(IR_NONE)
    if member == "create_task":
        if len(args) != 1:
            unsup("asyncio.create_task() takes exactly one coroutine")
        at3: str = expr_type(m, env, args[0])
        if (not ty_is_coroutine(at3) and not ty_is_task_ty(at3) and
                not ty_is_future_ty(at3) and at3 != "unknown"):
            unsup("asyncio.create_task() expects a coroutine, got " + at3)
        e3: str = ty_awaitable_elem(at3)
        if e3 == "":
            e3 = "unknown"
        return mk_task_ty(e3)
    if member == "gather":
        return asyncio_gather_ret_ty(m, env, args)
    return ""


def asyncio_attr_ret(m: IrMod, env: Env, n: Node) -> str:
    member: str = asyncio_member_name(m.imports, n)
    if member == "":
        pm: str = asyncio_prim_receiver_meth_ret(m, env, n)
        if pm != "":
            return pm
        return task_future_attr_ret(m, env, n)
    return asyncio_call_ret(m, env, n, member)


def task_future_attr_ret(m: IrMod, env: Env, n: Node) -> str:
    # Handles done/cancel/cancelled (bool); other Task/Future attrs live in lower_async2.tf_attr_ret.
    return tf_attr_ret(m, env, n)
# Per-resume handler snapshot (handler slot + landing pad) indexed by gen_states.
# Handlers are detached before suspend, rearmed with fresh setjmp on resume,
# and freed on close. Stored per resume function, not in a global pool.
def gen_state_snap_init(f: IrFn) -> None:
    f.suspend_slots.clear()
    f.suspend_lands.clear()




def gen_snap_land(f: IrFn, slot: int) -> int:
    # Find setjmp landing pad for slot: matching load.slot, setjmp, then branch.
    b: int = 0
    while b < len(f.blocks):
        ins: list[Rec] = f.blocks[b].insts
        j: int = 0
        while j + 1 < len(ins):
            r: Rec = ins[j]
            if r.op == "setjmp" and j >= 1:
                pv: Rec = ins[j - 1]
                if pv.op == "load.slot" and pv.operands.slot == slot:
                    br: Rec = ins[j + 1]
                    if br.op == "branch":
                        return br.operands.target
            j += 1
        b += 1
    return -1


def ck_runtime_handler(k: str) -> bool:
    # True if cleanup item holds a runtime handler record requiring detach/rearm/free.
    if k in ("handler", "finally", "with", "awith"):
        return True
    return False


def gen_suspend_handlers(m: IrMod, f: IrFn) -> None:
    # Detach active handlers inner-to-outer before suspending; g.arm rearms on resume.
    for index in range(len(f.cleanups) - 1, -1, -1):
        entry: CleanupEntry = f.cleanups[index]
        if ck_runtime_handler(entry.kind):
            e_call_rt_void(m, f, "pa_handler_suspend", [e_load_slot(m, f, entry.slot, IR_INT)])


def gen_snap_capture(f: IrFn) -> None:
    # Snapshot active handler cleanup entries at a suspend point.
    hs: list[int] = []
    hl: list[int] = []
    for entry in f.cleanups:
        if ck_runtime_handler(entry.kind):
            hs.append(entry.slot)
            hl.append(gen_snap_land(f, entry.slot))
    f.suspend_slots.append(hs)
    f.suspend_lands.append(hl)


def gen_snap_hs(f: IrFn, i: int) -> list[int]:
    if i < len(f.suspend_slots):
        return f.suspend_slots[i]
    return []


def gen_snap_hl(f: IrFn, i: int) -> list[int]:
    if i < len(f.suspend_lands):
        return f.suspend_lands[i]
    return []


def gen_close_handler_blocks(m: IrMod, f: IrFn, close_blocks: list[int],
                             close_states: list[int]) -> None:
    # Emit g.close block freeing snapshotted handlers in reverse before frame teardown.
    # Keep block/instruction order fixed to preserve vreg numbering.
    i: int = 0
    while i < len(f.gen_states):
        hs: list[int] = gen_snap_hs(f, i)
        if hs:
            cb: int = fn_new_block(f, "g.close")
            fn_switch(f, cb)
            j: int = len(hs) - 1
            while j >= 0:
                e_call_rt_void(m, f, "pa_handler_free", [e_load_slot(m, f, hs[j], IR_INT)])
                j -= 1
            cleanup_gen_mark(m, f)
            release_heap_slots(m, f)
            exc_leave_coro(m, f)
            builder_emit(m, f, rec_simple("gen.done"))
            close_blocks.append(cb)
            close_states.append(f.gen_states[i])
        i += 1


def gen_arm_handlers(m: IrMod, f: IrFn, hs: list[int], hl: list[int],
                     next_name: str) -> None:
    # Emit g.arm block: rearm handlers in snapshot order and re-establish setjmp.
    j: int = 0
    while j < len(hs):
        e_call_rt_void(m, f, "pa_handler_rearm", [e_load_slot(m, f, hs[j], IR_INT)])
        sj: int = e_setjmp_handler(m, f, hs[j])
        nb: int = fn_new_block(f, next_name)
        e_branch(m, f, sj, hl[j], nb)
        fn_switch(f, nb)
        j += 1


def gen_dispatch_norm(m: IrMod, f: IrFn, st_v: int, cur: int) -> int:
    # Normal resume dispatch: rearm handlers (if any) before jumping to resume block.
    i: int = 0
    while i < len(f.gen_states):
        fn_switch(f, cur)
        cid: int = e_const_int(m, f, f.gen_states[i])
        cc: int = e_cmp(m, f, "eq", st_v, cid)
        hs: list[int] = gen_snap_hs(f, i)
        target: int = f.gen_cont[i]
        if hs:
            target = fn_new_block(f, "g.arm")
        nextb: int = fn_new_block(f, "g.disp")
        e_branch(m, f, cc, target, nextb)
        if hs:
            fn_switch(f, target)
            gen_arm_handlers(m, f, hs, gen_snap_hl(f, i), "g.arm.next")
            e_jump(m, f, f.gen_cont[i])
        cur = nextb
        i += 1
    return cur


def gen_dispatch_throw(m: IrMod, f: IrFn, st_v: int, tcur: int) -> int:
    # Exception injection dispatch: rearm handlers before rethrowing at suspend point.
    i: int = 0
    while i < len(f.gen_states):
        fn_switch(f, tcur)
        cid: int = e_const_int(m, f, f.gen_states[i])
        cc: int = e_cmp(m, f, "eq", st_v, cid)
        arm: int = fn_new_block(f, "g.throw.arm")
        nextb: int = fn_new_block(f, "g.throw.disp")
        e_branch(m, f, cc, arm, nextb)
        fn_switch(f, arm)
        gen_arm_handlers(m, f, gen_snap_hs(f, i), gen_snap_hl(f, i), "g.throw.arm.next")
        # For yield from suspension, transfer exception out to delegate_cond
        # so it forwards via throw to the sub-generator instead of rethrowing here.
        delegation: YieldDelegate = delegate_at(f, i)
        dcond: int = delegation.resume_block
        if dcond >= 0:
            dexc: int = delegation.exception_slot
            excp: int = builder_def(m, f, IR_INT, rec_simple("gen.take.exc"))
            if dexc >= 0:
                e_store_slot(m, f, dexc, excp)
            e_jump(m, f, dcond)
        else:
            builder_emit(m, f, rec_simple("gen.rethrow"))
        tcur = nextb
        i += 1
    return tcur


def gen_dispatch_close(m: IrMod, f: IrFn, st_v: int, close_disp: int,
                       close_states: list[int], close_blocks: list[int],
                       close_default: int) -> None:
    fn_switch(f, close_disp)
    ccur: int = close_disp
    i: int = 0
    while i < len(close_states):
        fn_switch(f, ccur)
        cid: int = e_const_int(m, f, close_states[i])
        cc: int = e_cmp(m, f, "eq", st_v, cid)
        nextb: int = fn_new_block(f, "g.close.disp")
        e_branch(m, f, cc, close_blocks[i], nextb)
        ccur = nextb
        i += 1
    fn_switch(f, ccur)
    e_jump(m, f, close_default)


def compile_coro_pair(m: IrMod, label: str, fidx: int, cty: str, body: list[Node],
                      pn: list[str], pt: list[str], kind: int,
                      caps: list[ClosureEntry],
                      checked: list[str], plan: BodyPlan) -> None:
    # Coroutines and async generators share frame layout; wrapper only initializes frame.
    art: str = ""
    if kind == 3:
        art = asyncgen_inner(cty)
    else:
        art = coroutine_inner(cty)
    if art == "":
        async_unsup()
    resume: IrFn = IrFn(fidx, label + "$resume", IR_NONE)
    m.funcs.append(resume)
    wrapper: IrFn = IrFn(fidx + 1, label, cty)
    m.funcs.append(wrapper)
    resume.is_coro = 1
    resume.gen_kind = kind
    resume.gen_async_result = ""
    if kind == 2:
        resume.gen_async_result = art
    else:
        resume.gen_yield_ty = art
    # State IDs start at 1; 0 is reserved for unstarted frame.
    resume.gen_state_next = 1
    gen_state_snap_init(resume)
    entry: int = fn_new_block(resume, "g.entry")
    start: int = fn_new_block(resume, "g.start")
    fn_switch(resume, start)
    resume.pnames = pn
    i: int = 0
    while i < len(pn):
        s: int = fn_slot_new(resume, pt[i])
        resume.slot_names[s] = pn[i]
        resume.params.append(s)
        resume.param_ty.append(pt[i])
        i += 1
    # Env slot is allocated by resume and populated by wrapper; frame owns the ref.
    if caps:
        es: int = fn_slot_new(resume, "unknown")
        resume.env_slot = es
        resume.ownership.acquire(es)
        resume.captures = caps
        resume.checked_cells = checked
    env: Env = bind_body_plan(m, resume, plan)
    # Fixed frame slots: mark, exc_cur, exc_top, exc_tok.
    resume.gen_mark_slot = fn_slot_new(resume, IR_INT)
    resume.gen_exc_cur = fn_slot_new(resume, IR_INT)
    resume.gen_exc_top = fn_slot_new(resume, IR_INT)
    resume.gen_exc_tok = fn_slot_new(resume, IR_INT)
    # Captured locals/params create cells on first start after fixed frame slots.
    emit_cells(m, resume)
    gen_stmts(m, resume, env, body)
    spill_across_suspends(m, resume)
    if not fn_term(resume):
        gen_finish(m, resume, -1, "")
    close_blocks: list[int] = []
    close_states: list[int] = []
    if kind == 3:
        # Explicit aclose uses throw dispatch; refcount teardown replays non-suspending cleanups.
        gen_close_replay(m, resume, env, close_blocks, close_states, m.policy.generator_protocol)
    else:
        gen_close_handler_blocks(m, resume, close_blocks, close_states)
    close_default: int = fn_new_block(resume, "g.close.default")
    fn_switch(resume, close_default)
    cleanup_gen_mark(m, resume)
    release_heap_slots(m, resume)
    exc_leave_coro(m, resume)
    builder_emit(m, resume, rec_simple("gen.done"))
    # Emit entry dispatch after body/close to preserve vreg numbering order.
    fn_switch(resume, entry)
    mk: int = e_call_rt(m, resume, "pa_rc_mark", IR_INT, [])
    e_store_slot(m, resume, resume.gen_mark_slot, mk)
    exc_enter_coro(m, resume)
    st_v: int = builder_def(m, resume, IR_INT, rec_simple("gen.state"))
    cl_v: int = builder_def(m, resume, IR_INT, rec_simple("gen.closing"))
    close_disp: int = fn_new_block(resume, "g.close.dispatch")
    normal_disp: int = fn_new_block(resume, "g.dispatch")
    throw_disp: int = fn_new_block(resume, "g.throw.dispatch")
    after_close: int = fn_new_block(resume, "g.not.closing")
    e_branch(m, resume, cl_v, close_disp, after_close)
    fn_switch(resume, after_close)
    exc_v: int = builder_def(m, resume, IR_INT, rec_simple("gen.exc"))
    e_branch(m, resume, exc_v, throw_disp, normal_disp)
    cur: int = gen_dispatch_norm(m, resume, st_v, normal_disp)
    fn_switch(resume, cur)
    e_jump(m, resume, start)
    tcur: int = gen_dispatch_throw(m, resume, st_v, throw_disp)
    fn_switch(resume, tcur)
    builder_emit(m, resume, rec_simple("gen.rethrow"))
    gen_dispatch_close(m, resume, st_v, close_disp, close_states, close_blocks,
                       close_default)
    guard_frame_locals(m, resume, start, close_states, close_blocks)
    # Wrapper slot table must match resume exactly.
    i = 0
    while i < len(resume.slot_ty):
        fn_slot_new(wrapper, resume.slot_ty[i])
        wrapper.slot_names[i] = resume.slot_names[i]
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
    gv: int = builder_def(m, wrapper, cty, rec_frame("gen.new", -1, gidx, -1))
    i = 0
    while i < len(wrapper.params):
        s2: int = wrapper.params[i]
        t2: str = wrapper.param_ty[i]
        pv: int = e_load_slot(m, wrapper, s2, t2)
        if is_heap(m.imports, t2):
            rc_inc(m, wrapper, pv)
        elif t2 == "unknown":
            rc_inc_unknown(m, wrapper, pv)
        builder_emit(m, wrapper, rec_frame("gen.set", gv, s2, pv))
        i += 1
    if resume.env_slot >= 0:
        # Wrapper retains %r10 closure env into frame slot; asm reads it via lower_env_slots().
        wrapper.env_slot = resume.env_slot
        ev: int = e_load_slot(m, wrapper, resume.env_slot, "unknown")
        rc_inc_unknown(m, wrapper, ev)
        builder_emit(m, wrapper, rec_frame("gen.set", gv, resume.env_slot, ev))
    e_return(m, wrapper, gv)
    # Export gen.new metadata (n_slots/resume/frame_kind) and slot release kinds to asm.
    ks: str = ""
    i = 0
    while i < len(resume.slot_ty):
        kd: int = 0
        sty2: str = resume.slot_ty[i]
        if i == resume.gen_exc_cur:
            kd = 3
        elif i == resume.gen_exc_top:
            kd = 4
        elif is_heap(m.imports, sty2):
            kd = 1
        elif sty2 == "unknown":
            kd = 2
        if kd != 0:
            if ks != "":
                ks += ","
            ks += str(i) + ":" + str(kd)
        i += 1
    # frame_kind: 0 sync gen, 1 coroutine, 2 async gen (gen_kind - 1).
    m.gen_meta.append(str(len(resume.slot_ty)) + "|" + str(fidx) + "|" + str(kind - 1) + "|" + ks)
    py_scope_leave(m.imports)


def compile_async_fn(m: IrMod, n: Node, fi: int) -> None:
    nm: str = m.fn_names[fi - 1]
    fidx: int = m.fn_expected[fi - 1]
    cty: str = m.fn_info[fi - 1].abi_return
    compile_coro_pair(m, nm + "_" + str(fidx), fidx, cty, grp(n, "body:"),
                      abi_param_names(n), m.fn_info[fi - 1].params, 2, [], [], m.body_plans[fi])


def compile_asyncgen_fn(m: IrMod, n: Node, fi: int) -> None:
    # Module-level async gen shares compile_coro_pair (frame_kind=2, gen_kind=3).
    nm: str = m.fn_names[fi - 1]
    fidx: int = m.fn_expected[fi - 1]
    cty: str = m.fn_info[fi - 1].abi_return
    compile_coro_pair(m, nm + "_" + str(fidx), fidx, cty, grp(n, "body:"),
                      abi_param_names(n), m.fn_info[fi - 1].params, 3, [], [], m.body_plans[fi])


def async_method_body_ok(m: IrMod, ci: Cls, j: int) -> None:
    body: list[Node] = grp(ci.method_defs[j], "body:")
    rt: str = coroutine_inner(ci.method_rets[j])
    if rt == "":
        rt = async_infer_ret(m, ci.method_defs[j], body)
        if rt == "":
            if async_ret_missing_none(body):
                rt = IR_NONE
            else:
                async_unsup()
        rt = async_ret_fill(rt)
    if not async_scalar_ty(rt) and is_heap(m.imports, rt) == 0:
        async_unsup()
    i: int = 1
    while i < len(ci.method_ptys[j]):
        if (not async_scalar_ty(ci.method_ptys[j][i])
                and is_heap(m.imports, ci.method_ptys[j][i]) == 0
                and ci.method_ptys[j][i] != "unknown"):
            # __aexit__ object param is stored as an unknown word in the coroutine frame.
            async_unsup()
        i += 1
    i = 0
    while i < len(body):
        async_check_stmt(body[i])
        i += 1


def compile_async_method(m: IrMod, ci: Cls, j: int, fi: int) -> int:
    # Method slot points to creator wrapper; resume executes coroutine body.
    label: str = ci.name + "_" + ci.methods[j] + "_" + str(fi)
    compile_coro_pair(m, label, fi, ci.method_rets[j],
                      grp(ci.method_defs[j], "body:"),
                      ci.method_pnames[j], ci.method_ptys[j], 2, [], [], ci.body_plans[j])
    return fi + 1


def ci_fn_slots(ci: Cls) -> int:
    # Suspendable methods occupy 2 function slots (resume + wrapper); regular methods occupy 1.
    n: int = 0
    i: int = 0
    while i < len(ci.methods):
        if method_is_async(ci, i):
            n += 2
        elif ci.method_flags[i].is_generator:
            n += 2
        else:
            n += 1
        # Custom-decorated methods occupy one extra forwarding trampoline slot.
        if ci.method_kinds[i] == METHOD_DECORATED:
            n += 1
        i += 1
    return n


def gen_stmt_coro_hook(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    cpush0: int = f.rc_pushes
    gen_stmt_inner(m, f, env, n)
    if f.rc_pushes != cpush0 and not fn_term(f):
        cleanup_gen_mark(m, f)
