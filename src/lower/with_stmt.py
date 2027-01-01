# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

def gen_for_range_call(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node,
                       iter_n: Node) -> None:
    # lower_for_range: range(...) as iteration source. Constant step uses a
    # direction-known counting loop; dynamic step uses lower_for_range_core(dyn_step=true)
    # (direction resolved at runtime). In coroutine/generator frames vregs do not live across
    # suspension, so bounds/step go into frame slots (coro_* convention).
    args: list[Node] = range_call_args(iter_n)
    if not is_name_expr(tg):
        # lower_for_range/range_obj: range loop variable must be a name.
        unsup("for-loop variable must be a name for range()")
    # Slice-copy idiom: for k in range(lo,hi): dst.append(src[k]) -> one bulk copy
    # (tried before evaluating arguments). Failed matches leave no trace.
    if lower_copy_range_idiom(m, f, env, n, tg, args):
        return
    step: int = 1
    neg: bool = False
    dyn: bool = False
    if len(args) == 3:
        sn: Node = args[2]
        if is_const_int_node(sn) == 0:
            dyn = True
        else:
            step = const_int_node(sn)
            if step == 0:
                unsup("range step zero")
            if step < 0:
                neg = True
    start: int = 0
    if len(args) == 1:
        start = e_const_int(m, f, 0)
    else:
        start = gen_expr(m, f, env, args[0])
    stop_arg: Node = args[0]
    if len(args) > 1:
        stop_arg = args[1]
    stop: int = gen_expr(m, f, env, stop_arg)
    if dyn:
        step_v: int = gen_expr(m, f, env, args[2])
        gen_for_range_dyn(m, f, env, n, tg, start, stop, step_v)
        return
    ctr: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, ctr, start)
    stop_slot: int = coro_stop_slot(m, f, stop)
    cond: int = fn_new_block(f, "for.cond")
    body: int = fn_new_block(f, "for.body")
    incr: int = fn_new_block(f, "for.incr")
    end: int = fn_new_block(f, "for.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if og:
        orelse = fn_new_block(f, "for.else")
    # Loop watermark mark: once at body entry and at incr/orelse/end cleanup;
    # when the loop's net pushes are 0 the whole scaffold is deleted (leaving vreg holes).
    pushes_before_loop: int = f.rc_pushes
    loop_mark: list[int] = coro_loop_mark_emit(m, f)
    e_jump(m, f, cond)
    fn_switch(f, cond)
    cv: int = e_load_slot(m, f, ctr, IR_INT)
    cmp_kind: str = "lt"
    if neg:
        cmp_kind = "gt"
    cc: int = e_cmp(m, f, cmp_kind, cv, coro_stop_load(m, f, stop, stop_slot))
    e_branch(m, f, cc, body, orelse)
    fn_switch(f, body)
    coro_loop_clean(m, f, loop_mark)
    iv: int = e_load_slot(m, f, ctr, IR_INT)
    gen_assign_to(m, f, env, tg, iv, IR_INT)
    f.loops_end.append(end)
    f.loops_cont.append(incr)
    f.loops_ck.append(len(f.cleanups))
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
    f.loops_ck.pop()
    if not fn_term(f):
        e_jump(m, f, incr)
    fn_switch(f, incr)
    coro_loop_clean(m, f, loop_mark)
    iv2: int = e_load_slot(m, f, ctr, IR_INT)
    step_c: int = e_const_int(m, f, step)
    iv3: int = e_bin(m, f, "add", iv2, step_c)
    e_store_slot(m, f, ctr, iv3)
    e_jump(m, f, cond)
    fn_switch(f, orelse)
    coro_loop_clean(m, f, loop_mark)
    if og:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)
    coro_loop_clean(m, f, loop_mark)
    coro_loop_done(m, f, loop_mark, pushes_before_loop)

# async for catches StopAsyncIteration only when fetching the next item; body exceptions propagate.
def aiter_meth_ty(ty: str, attr: str) -> str:
    if attr == "aclose":
        return mk_coro_ty(IR_NONE)
    if attr in ("__anext__", "asend", "athrow"):
        return mk_coro_ty(asyncgen_inner(ty))
    unsup("async generator method " + attr)
    return ""


def aiter_meth(m: IrMod, f: IrFn, env: Env, n: Node, recv: Node, ty: str, attr: str) -> int:
    rt: str = aiter_meth_ty(ty, attr)
    args: list[Node] = maybe_grp(n, "args:")
    count: int = 1 if attr in ("asend", "athrow") else 0
    if len(args) != count or call_has_keywords(n) == 1:
        unsup("async generator arguments: " + attr)
    argv: list[int] = [gen_expr(m, f, env, recv)]
    sym: str = "pa_asyncgen_anext"
    if attr == "aclose":
        sym = "pa_asyncgen_aclose"
    elif attr == "asend":
        sym = "pa_asyncgen_asend"
        aty_s: str = expr_type(m, env, args[0])
        val: int = gen_expr(m, f, env, args[0])
        val = coerce(m, f, val, aty_s, "unknown")
        vt: str = fn_vty(f, val)
        if is_heap(m.imports, vt):
            rc_inc(m, f, val)
        elif ty_union_domain(vt) == 1 or aty_s == "unknown" or ty_opt_inner(aty_s) != "":
            rc_inc_unknown(m, f, val)
        argv.append(val)
    elif attr == "athrow":
        sym = "pa_asyncgen_athrow"
        arg: Node = args[0]
        if arg.head[0:5] == "Name(" and is_exc_name(head_args(arg.head)):
            name: str = head_args(arg.head)
            exc: int = e_call_rt(m, f, "pa_exc_value_new", name,
                                 [e_const_str(m, f, intern_str(m, name)), e_const_int(m, f, 0)])
            rc_temp_push(m, f, exc)
            argv.append(exc)
        else:
            if not is_exc_name(expr_type(m, env, arg)):
                unsup("athrow expects an exception")
            argv.append(gen_expr(m, f, env, arg))
    result: int = e_call_rt(m, f, sym, rt, argv)
    rc_temp_push(m, f, result)
    return result


def aiter_slot(scope_ctx: PyImportContext, ty: str, name: str) -> int:
    ci: int = cls_find(scope_ctx, ty)
    if ci < 0:
        return -1
    mi: int = cls_lk_find(scope_ctx.registry.items[ci], name)
    if mi < 0 or not dunder_lk_sig_ok(scope_ctx, scope_ctx.registry.items[ci], mi, 0):
        return -1
    return scope_ctx.registry.items[ci].lk_slots[mi]


def aiter_info(scope_ctx: PyImportContext, ty: str) -> list[str]:
    # [iterator type, element type]; __aiter__ is sync, __anext__ returns a coroutine.
    seq: str = ty
    if aiter_slot(scope_ctx, ty, "__aiter__") >= 0:
        seq = cls_lk_ret(scope_ctx.registry.items[cls_find(scope_ctx, ty)], "__aiter__")
    et: str = asyncgen_inner(seq)
    if aiter_slot(scope_ctx, seq, "__anext__") >= 0:
        et = coroutine_inner(cls_lk_ret(scope_ctx.registry.items[cls_find(scope_ctx, seq)], "__anext__"))
    if et == "":
        unsup("async for iterator " + ty)
    return [seq, et]


def gen_async_for(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    blocks: list[int] = async_for_enter(m, f, env, n, 0)
    f.loops_end.append(blocks[2])
    f.loops_cont.append(blocks[0])
    f.loops_ck.append(len(f.cleanups))
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_ck.pop()
    f.loops_cont.pop()
    f.loops_end.pop()
    async_for_finish(m, f, env, n, blocks)


def async_for_enter(m: IrMod, f: IrFn, env: Env, n: Node, comp: int) -> list[int]:
    # Shared by statements and comprehensions: fetch, suspend, and catch only iteration stop.
    if f.gen_kind < 2:
        unsup("async for outside coroutine")
    it: Node = grp(n, "iter:")[0]
    ty: str = expr_type(m, env, it)
    info: list[str] = aiter_info(m.imports, ty)
    seq: int = gen_expr(m, f, env, it)
    slot: int = aiter_slot(m.imports, ty, "__aiter__")
    if slot >= 0:
        seq = e_vcall(m, f, slot, info[0], [seq])
        rc_temp_push(m, f, seq)
    ss: int = fn_slot_new(f, info[0])
    store_tmp_slot(m, f, ss, seq, info[0])
    et: str = info[1]
    again: int = fn_new_block(f, "afor.next")
    fetch: int = fn_new_block(f, "afor.fetch")
    land: int = fn_new_block(f, "afor.land")
    rethrow: int = fn_new_block(f, "afor.reraise")
    body: int = fn_new_block(f, "afor.body")
    endb: int = fn_new_block(f, "afor.end")
    stop: int = fn_new_block(f, "afor.stop")
    e_jump(m, f, again)
    fn_switch(f, again)
    # Like the sync iteration protocol, this local setjmp creates no zero-cost EH region.
    # Keep the function's existing handler flag to avoid blocking resume block layout.
    hs: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, hs, e_call_rt(m, f, "pa_handler_push", IR_INT, []))
    e_branch(m, f, e_setjmp_handler(m, f, hs), land, fetch)
    clean_push(f, "handler", hs, [])
    fn_switch(f, fetch)
    obj: int = e_load_slot(m, f, ss, info[0])
    co: int = -1
    ns: int = aiter_slot(m.imports, info[0], "__anext__")
    if ns >= 0:
        co = e_vcall(m, f, ns, mk_coro_ty(et), [obj])
    else:
        co = e_call_rt(m, f, "pa_asyncgen_anext", mk_coro_ty(et), [obj])
    rc_temp_push(m, f, co)
    val: int = async_suspend_owned(m, f, co, et)
    clean_pop(f)
    e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs, IR_INT)])
    async_result_temp(m, f, val, et)
    if comp == 1:
        comp_bind_item(m, f, n, val, et)
    else:
        target: Node = grp(n, "target:")[0]
        gen_assign_to(m, f, env, target, val, et)
        for_target_set_env(m, f, env, target, et, 0)
    e_jump(m, f, body)
    fn_switch(f, land)
    e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs, IR_INT)])
    nm: int = e_const_str(m, f, intern_str(m, "StopAsyncIteration"))
    e_branch(m, f, e_call_rt(m, f, "pa_exc_matches", IR_BOOL, [nm]), stop, rethrow)
    fn_switch(f, rethrow)
    e_call_rt_void(m, f, "pa_exc_reraise", [])
    end_unreachable(f)
    fn_switch(f, body)
    return [again, stop, endb]


def async_for_finish(m: IrMod, f: IrFn, env: Env, n: Node, blocks: list[int]) -> None:
    again: int = blocks[0]
    stop: int = blocks[1]
    endb: int = blocks[2]
    if not fn_term(f):
        e_jump(m, f, again)
    fn_switch(f, stop)
    e_call_rt_void(m, f, "pa_exc_clear", [])
    gen_stmts(m, f, env, maybe_grp(n, "orelse:"))
    if not fn_term(f):
        e_jump(m, f, endb)
    fn_switch(f, endb)


# With statement lowering.
#
# IR shape (-O0 with simplified flags, fixed env in tools/selfhost_asm_diff.sh):
#   three blocks with.body / with.land / with.end + handler_push/setjmp/branch; normal path
#   handler_leave + __exit__(None,None,None) + jump end; landing pad (setjmp != 0)
#   handler_leave + __exit__(exc_type_name, exc_message, None) + branch: truthy __exit__
#   result -> pa_exc_clear + jump end (suppress), else pa_exc_reraise + dead block.
# The file-object branch has no suppress branch (reraise after close).
# Early exits (return/break/continue through with) use pa_handler_discard + __exit__(None*n)
# (emit_cleanup_exits With/FileClose branches).
#
# Unmodeled cases fail closed: Optional managers (extra guard_not_none instruction),
# __enter__ with parameters, decorated __enter__/__exit__, mixed as targets
# (the parser flattens as names into n.labels, so mixed forms cannot map per item).


def with_name_node(nm: str) -> Node:
    # as target name -> Name leaf node (the desugar group is not in the canonical
    # compiler concatenation, so do not use mk_name; parser Node sets only kind/head, line 0).
    nd: Node = Node()
    nd.kind = "LEAF"
    nd.head = "Name(" + nm + ")"
    return nd


def with_item_target(n: Node, idx: int) -> str:
    # WITH node: kids = context expressions of each item; labels = flattened as target names.
    # The parser only records names (collect_target_heads), so positional mapping works when
    # all items have as or none do; mixed/tuple-unpack forms fail closed at gen_with entry.
    if len(n.labels) == 0:
        return ""
    return n.labels[idx]


def with_mgr_ctx_ty(m: IrMod, env: Env, ctx: Node) -> str:
    ct: str = expr_type(m, env, ctx)
    # strip_optional + guard_not_none: an Optional manager adds a runtime guard_not_none
    # instruction; unmodeled here, so fail closed rather than emit wrong IR.
    if ct.find(" | ") >= 0:
        unsup("optional with-manager type " + ct)
    if ct == "":
        unsup("cannot infer with-manager type")
    return ct


def with_mgr_info(m: IrMod, env: Env, ctx: Node) -> list[str]:
    # Returns [kind, enter_slot, enter_ret, exit_slot, exit_ret, exit_nargs, mgr_ty]:
    #   kind = "file" / "cls" (in-module CLASSES) / "pm" (pure-Python module class);
    #   enter/exit_slot are vcall slot numbers ("-1" means file object uses pa_file_close).
    ct: str = with_mgr_ctx_ty(m, env, ctx)
    if ct == IR_FILE:
        return ["file", "-1", IR_FILE, "-1", IR_NONE, "0", ct]
    ci: int = cls_find(m.imports, ct)
    if ci >= 0:
        cl: Cls = m.imports.registry.items[ci]
        mi_en: int = cls_method_find(cl, "__enter__")
        mi_ex: int = cls_method_find(cl, "__exit__")
        if mi_en < 0 or mi_ex < 0:
            unsup("with manager " + ct + " lacks __enter__/__exit__")
        en_ret: str = cl.method_rets[mi_en]
        ex_ret: str = cl.method_rets[mi_ex]
        npos_en: int = len(cl.method_ptys[mi_en]) - 1
        npos_ex: int = len(cl.method_ptys[mi_ex]) - 1
        if npos_en > 0:
            # bind_args would supply default arguments to __enter__; unmodeled.
            unsup("__enter__ with parameters: " + ct)
        if npos_ex < 0:
            unsup("__exit__ signature: " + ct)
        return ["cls", str(cl.method_slots[mi_en]), en_ret,
                str(cl.method_slots[mi_ex]), ex_ret, str(npos_ex), ct]
    pci: int = pymodcls_by_ty(m.imports, ct)
    if pci >= 0:
        row_en: int = pymodcls_method_row(m.imports, pci, "__enter__")
        row_ex: int = pymodcls_method_row(m.imports, pci, "__exit__")
        if row_en < 0 or row_ex < 0:
            unsup("with manager " + ct + " lacks __enter__/__exit__")
        if m.imports.methods[row_en].kind != 0 or m.imports.methods[row_ex].kind != 0:
            unsup("decorated __enter__/__exit__: " + ct)
        en_ret2: str = m.imports.methods[row_en].signature.ret
        ex_ret2: str = m.imports.methods[row_ex].signature.ret
        if en_ret2 == "":
            unsup("__enter__ return type unknown: " + ct)
        if ex_ret2 == "":
            ex_ret2 = IR_NONE
        if len(m.imports.methods[row_en].signature.params) > 0:
            unsup("__enter__ with parameters: " + ct)
        return ["pm", str(m.imports.methods[row_en].slot), en_ret2,
                str(m.imports.methods[row_ex].slot), ex_ret2, str(len(m.imports.methods[row_ex].signature.params)), ct]
    unsup("with requires a class instance with __enter__/__exit__ (got " + ct + ")")
    return []


def with_enter_ret_ty(m: IrMod, env: Env, ctx: Node) -> str:
    # For type inference: static type of the as target (file object -> file; class ->
    # __enter__ return type; module class -> method table return type).
    info: list[str] = with_mgr_info(m, env, ctx)
    if info[0] == "file":
        return IR_FILE
    return info[2]


def with_emit_file_close(m: IrMod, f: IrFn, mgr_slot: int) -> int:
    # emit_exit_call FileClose branch: pa_file_close + const_bool(false)
    # (the bool result is unused on both paths but the instruction must be emitted).
    e_call_rt_void(m, f, "pa_file_close", [e_load_slot(m, f, mgr_slot, IR_FILE)])
    return e_const_bool(m, f, 0)


def with_method_ptys(imports_ctx: PyImportContext, ct: str, name: str, nargs: int) -> list[str]:
    # Parameter types (excluding self) of with protocol methods (__exit__/__aexit__) for
    # encoding None/exception-name args across the dynamic/static boundary: unknown params
    # receive the None singleton box; static Optional[T] etc. keep raw 0.
    out: list[str] = []
    if nargs <= 0:
        return out
    ci: int = cls_find(imports_ctx, ct)
    if ci >= 0:
        cl: Cls = imports_ctx.registry.items[ci]
        mi: int = cls_lk_find(cl, name)
        if mi >= 0:
            ps: list[str] = cl.lk_ptys[mi]
            i: int = 1
            while i < len(ps) and len(out) < nargs:
                out.append(ps[i])
                i += 1
    else:
        pci: int = pymodcls_by_ty(imports_ctx, ct)
        if pci >= 0:
            row: int = pymodcls_method_row(imports_ctx, pci, name)
            if row >= 0:
                ps2: list[str] = imports_ctx.methods[row].signature.params
                i = 0
                while i < len(ps2) and len(out) < nargs:
                    out.append(ps2[i])
                    i += 1
    while len(out) < nargs:
        out.append("")
    return out


def with_emit_exit_call(m: IrMod, f: IrFn, mgr_slot: int, exit_slot: int,
                        exit_ret: str, nargs: int, exceptional: int) -> int:
    # emit_exit_call class branch: args filled by exceptional with
    # exc_type_name / exc_message / None; manager slot loaded by its type (falls back to
    # slot type after t_unknown). Heap __exit__ results go to the temp stack via def_heap.
    ptys: list[str] = with_method_ptys(m.imports, f.slot_ty[mgr_slot], "__exit__", nargs)
    args: list[int] = []
    accepted: int = 0
    i: int = 0
    # Legacy string ABI stays active when lang-gaps is off or the parameter is
    # annotated str/other static types; lang-gaps dynamic __exit__ params get
    # real exception class/value objects.
    lg: int = m.facts.language_gaps
    while i < nargs:
        if exceptional == 1 and i == 0:
            real0: int = 0
            if lg == 1 and (ptys[i] == "" or ptys[i] == "unknown" or ptys[i] == "object" or ptys[i] == "Any"):
                real0 = 1
            if real0 == 0:
                ts: int = e_call_rt(m, f, "pa_exc_type_name", IR_STR, [])
                if ptys[i] != "":
                    ts = coerce(m, f, ts, IR_STR, ptys[i])
                rc_temp_push_borrowed(m, f, ts)
                args.append(ts)
            else:
                tn: int = e_call_rt(m, f, "pa_exc_type_name", IR_STR, [])
                rc_temp_push_borrowed(m, f, tn)
                eco: int = e_call_rt(m, f, "pa_exc_class_obj", "type[object]", [tn])
                rc_temp_push(m, f, eco)
                if ptys[i] != "" and ptys[i] != "unknown" and ptys[i] != "object" and ptys[i] != "Any":
                    eco = coerce(m, f, eco, "type[object]", ptys[i])
                args.append(eco)
        elif exceptional == 1 and i == 1:
            pty1: str = ptys[i]
            real1: int = 0
            richx: int = 0
            if lg == 1 and (pty1 == "" or pty1 == "unknown" or pty1 == "object" or pty1 == "Any"):
                real1 = 1
            elif lg == 1 and pty1 != "":
                ci_r: int = cls_find(m.imports, pty1)
                if ci_r >= 0 and m.imports.registry.items[ci_r].is_exc == 1 and m.imports.registry.items[ci_r].rich == 1:
                    richx = 1
                    real1 = 1
            if real1 == 0:
                ms: int = e_call_rt(m, f, "pa_exc_message", IR_STR, [])
                if pty1 != "":
                    ms = coerce(m, f, ms, IR_STR, pty1)
                rc_temp_push_borrowed(m, f, ms)
                args.append(ms)
            else:
                ev: int = 0
                if richx == 1:
                    ev = e_call_rt(m, f, "pa_exc_accept_instance", pty1, [])
                else:
                    ev = e_call_rt(m, f, "pa_exc_accept_value", IR_EXC, [])
                accepted = 1
                rc_temp_push(m, f, ev)
                if pty1 != "" and pty1 != "unknown" and pty1 != "object" and pty1 != "Any" and pty1 != IR_EXC and richx == 0:
                    ev = coerce(m, f, ev, IR_EXC, pty1)
                args.append(ev)
        else:
            nv: int = e_const_none(m, f)
            if ptys[i] != "":
                nv = coerce(m, f, nv, IR_NONE, ptys[i])
            args.append(nv)
        i += 1
    if exceptional == 1 and accepted == 0:
        # emit_exit_call: __exit__ may throw and catch exceptions itself. Extract args
        # first, then move the original exception into its own scope (returned str is a fresh
        # heap string, released directly).
        ev0: int = e_call_rt(m, f, "pa_exc_accept", IR_STR, [])
        rc_dec(m, f, ev0)
    argv: list[int] = []
    argv.append(e_load_slot(m, f, mgr_slot, f.slot_ty[mgr_slot]))
    i = 0
    while i < len(args):
        argv.append(args[i])
        i += 1
    rt: str = exit_ret
    if rt == "":
        rt = IR_NONE
    v: int = e_vcall(m, f, exit_slot, rt, argv)
    if is_heap(m.imports, rt):
        rc_temp_push(m, f, v)
    return v


def with_save_info(f: IrFn, mgr_slot: int, exit_slot: int, exit_ret: str,
                   exit_nargs: int) -> None:
    # After clean_push, store this item's cleanup info at the stack top (used by early-exit emit_cleanup_exits).
    entry: CleanupEntry = f.cleanups[-1]
    entry.manager = mgr_slot
    entry.exit_slot = exit_slot
    entry.exit_type = exit_ret
    entry.exit_args = exit_nargs


def awith_info(m: IrMod, env: Env, ctx: Node) -> list[str]:
    # [manager type, enter slot, inner enter result, exit slot, coroutine, nargs]
    ty: str = with_mgr_ctx_ty(m, env, ctx)
    if ty in ("asyncio.Lock", "asyncio.Semaphore", "asyncio.Event"):
        return [ty, "-1", IR_BOOL, "-1", IR_NONE, "0"]
    ci: int = cls_find(m.imports, ty)
    if ci < 0:
        unsup("async with manager " + ty)
    cl: Cls = m.imports.registry.items[ci]
    en: int = cls_lk_find(cl, "__aenter__")
    ex: int = cls_lk_find(cl, "__aexit__")
    if en < 0 or ex < 0:
        unsup("async with protocol: " + ty)
    er: str = coroutine_inner(cl.lk_rets[en])
    xr: str = coroutine_inner(cl.lk_rets[ex])
    argc: int = len(cl.lk_ptys[ex]) - 1
    if er == "" or (xr != IR_BOOL and xr != IR_NONE) or argc > 3:
        unsup("async with method type: " + ty)
    if not dunder_lk_sig_ok(m.imports, cl, en, 0) or not dunder_lk_sig_ok(m.imports, cl, ex, argc):
        unsup("async with method parameters: " + ty)
    return [ty, str(cl.lk_slots[en]), er, str(cl.lk_slots[ex]), cl.lk_rets[ex], str(argc)]


def awith_exit(m: IrMod, f: IrFn, ms: int, slot: int, rt: str, argc: int,
               ts: int, msgs: int) -> int:
    ty: str = f.slot_ty[ms]
    mgr: int = e_load_slot(m, f, ms, ty)
    if slot < 0:
        rel: str = "pa_lock_release" if ty == "asyncio.Lock" else "pa_sem_release"
        e_call_rt_void(m, f, rel, [mgr])
        return e_const_bool(m, f, 0)
    args: list[int] = [mgr]
    ptys: list[str] = with_method_ptys(m.imports, ty, "__aexit__", argc)
    i: int = 0
    while i < argc:
        if ts >= 0 and i < 2:
            av: int = e_load_slot(m, f, ts if i == 0 else msgs, IR_STR)
            if ptys[i] != "":
                av = coerce(m, f, av, IR_STR, ptys[i])
            args.append(av)
        else:
            nv: int = e_const_none(m, f)
            if ptys[i] != "":
                nv = coerce(m, f, nv, IR_NONE, ptys[i])
            args.append(nv)
        i += 1
    co: int = e_vcall(m, f, slot, rt, args)
    rc_temp_push(m, f, co)
    return async_suspend_value(m, f, co, coroutine_inner(rt))


def awith_exception_slot(m: IrMod, f: IrFn, sym: str) -> int:
    v: int = e_call_rt(m, f, sym, IR_STR, [])
    rc_temp_push_borrowed(m, f, v)
    s: int = fn_slot_new(f, IR_STR)
    store_tmp_slot(m, f, s, v, IR_STR)
    return s


def gen_awith_item(m: IrMod, f: IrFn, env: Env, n: Node, idx: int) -> None:
    if idx >= len(n.kids):
        gen_stmts(m, f, env, grp(n, ""))
        return
    ctx: Node = n.kids[idx]
    info: list[str] = awith_info(m, env, ctx)
    ty: str = info[0]
    ms: int = fn_slot_new(f, ty)
    store_tmp_slot(m, f, ms, gen_expr(m, f, env, ctx), ty)
    mgr: int = e_load_slot(m, f, ms, ty)
    aw: int = -1
    if int(info[1]) < 0:
        sym: str = "pa_lock_acquire"
        if ty == "asyncio.Semaphore":
            sym = "pa_sem_acquire"
        elif ty == "asyncio.Event":
            sym = "pa_event_wait"
        aw = e_call_rt(m, f, sym, mk_future_ty(IR_BOOL), [mgr])
    else:
        aw = e_vcall(m, f, int(info[1]), mk_coro_ty(info[2]), [mgr])
    rc_temp_push(m, f, aw)
    entered: int = async_suspend_value(m, f, aw, info[2])
    target: str = with_item_target(n, idx)
    if target != "":
        gen_assign_to(m, f, env, with_name_node(target), entered, info[2])
    if ty == "asyncio.Event":
        gen_awith_item(m, f, env, n, idx + 1)
        return
    hs: int = e_push_handler(m, f)
    sj: int = e_setjmp_handler(m, f, hs)
    body: int = fn_new_block(f, "awith.body")
    land: int = fn_new_block(f, "awith.land")
    endb: int = fn_new_block(f, "awith.end")
    e_branch(m, f, sj, land, body)
    fn_switch(f, body)
    cleanup_gen_mark(m, f)
    clean_push(f, "awith", hs, [])
    slot: int = int(info[3])
    argc: int = int(info[5])
    with_save_info(f, ms, slot, info[4], argc)
    gen_awith_item(m, f, env, n, idx + 1)
    clean_pop(f)
    if not fn_term(f):
        e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs, IR_INT)])
        awith_exit(m, f, ms, slot, info[4], argc, -1, -1)
        e_jump(m, f, endb)
    fn_switch(f, land)
    e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs, IR_INT)])
    # Preserve the original exception on the coroutine exception stack.
    # The two strings are arguments only, not a lossless rethrow payload.
    ts: int = awith_exception_slot(m, f, "pa_exc_type_name")
    msgs: int = awith_exception_slot(m, f, "pa_exc_message")
    active: int = e_call_rt(m, f, "pa_exc_accept", IR_STR, [])
    rc_dec(m, f, active)
    keep: int = awith_exit(m, f, ms, slot, info[4], argc, ts, msgs)
    for arg_slot in [ts, msgs]:
        rc_dec(m, f, e_load_slot(m, f, arg_slot, IR_STR))
        e_store_slot(m, f, arg_slot, e_const_int(m, f, 0))
    if slot >= 0 and coroutine_inner(info[4]) == IR_BOOL:
        suppress: int = fn_new_block(f, "awith.suppress")
        rethrow: int = fn_new_block(f, "awith.rethrow")
        e_branch(m, f, keep, suppress, rethrow)
        fn_switch(f, suppress)
        e_call_rt_void(m, f, "pa_exc_done", [])
        e_jump(m, f, endb)
        fn_switch(f, rethrow)
    e_call_rt_void(m, f, "pa_reraise", [])
    end_unreachable(f)
    fn_switch(f, endb)


def gen_with(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    ni: int = len(n.kids)
    if ni == 0:
        unsup("with without items")
    for wlab in n.labels:
        if wlab == "__pa_invalid_with_target__":
            unsup("with as target must be a name")
    if len(n.labels) != 0 and len(n.labels) != ni:
        unsup("with: mixed/tuple as targets")
    if n.head == "With async":
        if f.gen_kind < 2:
            unsup("async with outside coroutine")
        gen_awith_item(m, f, env, n, 0)
        return
    wbody: list[Node] = grp(n, "")
    gen_with_item(m, f, env, n, 0, wbody)


def with_bind_infallible(f: IrFn, tgt: str, vty: str) -> bool:
    if tgt == "":
        return True
    if closure_index(tgt, f.cells) >= 0 or closure_index(tgt, f.captures) >= 0:
        return False
    s: int = fn_slot_find(f, tgt)
    if s < 0 or f.slot_ty[s] != vty:
        return False
    return vty == IR_INT or vty == IR_BOOL or vty == IR_FLOAT


def gen_with_item(m: IrMod, f: IrFn, env: Env, n: Node, idx: int,
                  wbody: list[Node]) -> None:
    ni: int = len(n.kids)
    if idx >= ni:
        gen_stmts(m, f, env, wbody)
        return
    ctx: Node = n.kids[idx]
    tgt: str = with_item_target(n, idx)
    info: list[str] = with_mgr_info(m, env, ctx)
    kind: str = info[0]
    mgr_ty: str = info[6]
    mgr: int = gen_expr(m, f, env, ctx)
    ms: int = fn_slot_new(f, mgr_ty)
    store_tmp_slot(m, f, ms, mgr, mgr_ty)
    en_ret: str = info[2]
    bind_ty: str = mgr_ty if kind == "file" else en_ret
    bind_in_body: bool = tgt != "" and not with_bind_infallible(f, tgt, bind_ty)
    evs: int = -1
    if kind == "file":
        if tgt != "" and not bind_in_body:
            gen_assign_to(m, f, env, with_name_node(tgt), mgr, mgr_ty)
    else:
        en_slot: int = int(info[1])
        mgr_v: int = e_load_slot(m, f, ms, mgr_ty)
        ev: int = e_vcall(m, f, en_slot, en_ret, [mgr_v])
        if is_heap(m.imports, en_ret):
            rc_temp_push(m, f, ev)
        if tgt != "":
            if bind_in_body:
                evs = fn_slot_new(f, en_ret)
                store_tmp_slot(m, f, evs, ev, en_ret)
            else:
                gen_assign_to(m, f, env, with_name_node(tgt), ev, en_ret)
    # Lowerer::push_handler + setjmp_handler (from primitive shard):
    # e_push_handler sets IrFn.has_handlers=1 (used by asm's setjmp handler-hazard slot
    # promotion check); handler slots are allocated in slot order (byte-exact IR).
    hs: int = e_push_handler(m, f)
    sj: int = e_setjmp_handler(m, f, hs)
    # Block creation order: body -> land -> end (before body contents).
    body: int = fn_new_block(f, "with.body")
    land: int = fn_new_block(f, "with.land")
    endb: int = fn_new_block(f, "with.end")
    e_branch(m, f, sj, land, body)
    fn_switch(f, body)
    clean_push(f, "with", hs, [])
    if kind == "file":
        with_save_info(f, ms, -1, IR_NONE, 0)
    else:
        with_save_info(f, ms, int(info[3]), info[4], int(info[5]))
    # PEP 343: bind fallible `as` targets inside the protected region so a failing
    # store/coercion invokes __exit__ instead of bypassing the handler.
    if bind_in_body:
        if kind == "file":
            gen_assign_to(m, f, env, with_name_node(tgt), e_load_slot(m, f, ms, mgr_ty), mgr_ty)
        else:
            gen_assign_to(m, f, env, with_name_node(tgt), e_load_slot(m, f, evs, en_ret), en_ret)
    gen_with_item(m, f, env, n, idx + 1, wbody)
    clean_pop(f)
    if not fn_term(f):
        e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs, IR_INT)])
        if kind == "file":
            with_emit_file_close(m, f, ms)
        else:
            with_emit_exit_call(m, f, ms, int(info[3]), info[4], int(info[5]), 0)
        e_jump(m, f, endb)
    fn_switch(f, land)
    e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs, IR_INT)])
    if kind == "file":
        # FileClose landing pad: pa_file_close (result emitted but unused, no branch) +
        # direct pa_exc_reraise (rethrows pending_exc; not pa_reraise for active exception
        # scope, which would report "No active exception to reraise").
        with_emit_file_close(m, f, ms)
        e_call_rt_void(m, f, "pa_exc_reraise", [])
        end_unreachable(f)
    else:
        keep: int = with_emit_exit_call(m, f, ms, int(info[3]), info[4], int(info[5]), 1)
        # The backend branches directly on scalars and built-in containers.
        # Other exit results need the same truth protocol as an if test.
        result_ty: str = info[4]
        if result_ty == "bytes":
            keep = e_len(m, f, keep)
        elif ty_is_range_ty(result_ty):
            keep = e_call_rt(m, f, "pa_range_len", IR_INT, [keep])
        elif result_ty == "complex":
            keep = gen_to_bool(m, f, keep, result_ty)
        elif (result_ty == "unknown" or result_ty == "big" or cls_find(m.imports, result_ty) >= 0 or
              ty_opt_inner(result_ty) != ""):
            keep = truth_val(m, f, env, keep, result_ty)
        suppress: int = fn_new_block(f, "with.suppress")
        rethrow: int = fn_new_block(f, "with.rethrow")
        e_branch(m, f, keep, suppress, rethrow)
        fn_switch(f, suppress)
        e_call_rt_void(m, f, "pa_exc_done", [])
        e_jump(m, f, endb)
        fn_switch(f, rethrow)
        e_call_rt_void(m, f, "pa_reraise", [])
        end_unreachable(f)
    fn_switch(f, endb)

def ty_sort_desc_d(scope_ctx: PyImportContext, t: str, depth: int) -> str:
    if depth > 12:
        return ""
    if t == IR_INT or t == IR_BOOL or t == IR_NONE:
        return "i"
    if t == "u64":
        return "u"
    if t == IR_FLOAT:
        return "f"
    if t == IR_STR:
        return "s"
    if t == "big":
        return "b"
    if ty_is_list_ty(t) == 1:
        inner: str = scope_ctx.semantic.types.list_element(t)
        if inner == "":
            inner = "unknown"
        sub: str = ty_sort_desc_d(scope_ctx, inner, depth + 1)
        if sub == "":
            return ""
        return "l" + sub
    if ty_is_tuple_ty(t) == 1:
        ets: list[str] = scope_ctx.semantic.types.tuple_elements(t)
        if len(ets) == 2 and ets[1] == "...":
            # Variadic tuple encodes like a list ('l' + element descriptor).
            sub2: str = ty_sort_desc_d(scope_ctx, ets[0], depth + 1)
            if sub2 == "":
                return ""
            return "l" + sub2
        if not ets:
            # Bare/empty tuple uses the variadic form ('l' + 'x' for unknown).
            return "lx"
        # Backend tuple descriptor: "t" + element count (1 raw byte) + each element descriptor.
        s: str = "t" + chr(len(ets))
        i: int = 0
        while i < len(ets):
            d: str = ty_sort_desc_d(scope_ctx, ets[i], depth + 1)
            if d == "":
                return ""
            s += d
            i += 1
        return s
    # Fixed-width ints/classes/bytes/unknown etc.: default encoding x (machine-word compare).
    return "x"


def sorted_norm_ty(st: str) -> str:
    # Sort input type for sorted(str)/sorted(unknown) = list[str]/list[unknown] after
    # seq_as_list materialization (other types unchanged).
    if st == "bytes" or ty_is_range_ty(st):
        return "list[int]"
    if st == IR_STR:
        return "list[str]"
    if st == "unknown":
        return "list[unknown]"
    return st


def sorted_src_value(m: IrMod, f: IrFn, env: Env, arg: Node, st: str) -> int:
    # sorted input evaluation: str/unknown materialize to a list first (new heap list into
    # temp stack); others reuse lower_set.sorted_input_val (set -> keys list).
    if st == "bytes" or ty_is_range_ty(st):
        bv: int = gen_expr(m, f, env, arg)
        conv: str = "pa_bytes_to_list" if st == "bytes" else "pa_range_to_list"
        bl: int = e_call_rt(m, f, conv, "list[int]", [bv])
        rc_temp_push(m, f, bl)
        return bl
    if st == IR_STR:
        v: int = gen_expr(m, f, env, arg)
        r: int = e_call_rt(m, f, "pa_str_to_list", "list[str]", [v])
        rc_temp_push_borrowed(m, f, r)
        return r
    if st == "unknown":
        v2: int = gen_expr(m, f, env, arg)
        r2: int = e_call_rt(m, f, "pa_any_iter_list", "list[unknown]", [v2])
        rc_temp_push_borrowed(m, f, r2)
        return r2
    return sorted_input_val(m, f, env, arg)
