# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

def iter_m_param_ty(imports_ctx: PyImportContext, ity: str, name: str, pos: int) -> str:
    # Static type of the pos-th explicit method param (excluding self); unannotated/unmodeled returns "".
    if ty_is_cls(imports_ctx, ity):
        ci: int = cls_find(imports_ctx, ity)
        mi: int = cls_method_find(imports_ctx.registry.items[ci], name)
        if mi < 0:
            return ""
        if pos + 1 >= len(imports_ctx.registry.items[ci].method_ptys[mi]):
            return ""
        return imports_ctx.registry.items[ci].method_ptys[mi][pos + 1]
    pci: int = pymodcls_by_ty(imports_ctx, ity)
    if pci < 0:
        return ""
    row: int = pymodcls_method_row(imports_ctx, pci, name)
    if row < 0:
        return ""
    if pos >= len(imports_ctx.methods[row].signature.params):
        return ""
    return imports_ctx.methods[row].signature.params[pos]


def gen_for_iter_class(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node,
                       it: int, it_ty: str, et: str) -> None:
    # Matches reference behavior line by line. Note handler push here does NOT
    # go through e_push_handler (a direct pa_handler_push call does not set
    # has_handlers, so the regalloc hazard rule stays inactive); the byte-exact
    # IR contract requires this.
    next_try: int = fn_new_block(f, "for.iter.next")
    fetch: int = fn_new_block(f, "for.iter.fetch")
    land: int = fn_new_block(f, "for.iter.land")
    reraise_b: int = fn_new_block(f, "for.iter.reraise")
    body: int = fn_new_block(f, "for.iter.body")
    end: int = fn_new_block(f, "for.iter.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if og:
        orelse = fn_new_block(f, "for.iter.else")
    hs_slot: int = fn_slot_new(f, IR_INT)
    e_jump(m, f, next_try)
    fn_switch(f, next_try)
    h: int = e_call_rt(m, f, "pa_handler_push", IR_INT, [])
    e_store_slot(m, f, hs_slot, h)
    sj: int = e_setjmp_handler(m, f, hs_slot)
    e_branch(m, f, sj, land, fetch)
    fn_switch(f, fetch)
    slot: int = iter_m_slot(m.imports, it_ty, "__next__")
    ev: int = e_vcall(m, f, slot, et, [it])
    e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs_slot, IR_INT)])
    if is_heap(m.imports, et) == 1:
        # push_temp (not def_heap): goes on the temp stack but not fresh, so the
        # following store_global move_fresh misses and takes the retain path.
        rc_temp_push_borrowed(m, f, ev)
    gen_assign_to(m, f, env, tg, ev, et)
    # Local loop vars narrow flow-sensitively to the element type; globals keep
    # their declared static type (printing a global goes through pa_print_any as unknown).
    for_target_set_env(m, f, env, tg, et, 1)
    e_jump(m, f, body)
    fn_switch(f, land)
    e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs_slot, IR_INT)])
    stop_s: int = e_const_str(m, f, intern_str(m, "StopIteration"))
    mm: int = e_call_rt(m, f, "pa_exc_matches", IR_BOOL, [stop_s])
    stop_ok: int = fn_new_block(f, "for.iter.stop")
    e_branch(m, f, mm, stop_ok, reraise_b)
    fn_switch(f, reraise_b)
    e_call_rt_void(m, f, "pa_exc_reraise", [])
    e_end_unreachable(m, f)
    fn_switch(f, stop_ok)
    e_call_rt_void(m, f, "pa_exc_clear", [])
    e_jump(m, f, orelse)
    fn_switch(f, body)
    f.loops_end.append(end)
    f.loops_cont.append(next_try)
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
    if not fn_term(f):
        e_jump(m, f, next_try)
    fn_switch(f, orelse)
    if og:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)


def classic_iter_elem_ty(imports_ctx: PyImportContext, ity: str) -> str:
    # Only recognizes __iter__ returning another class/module-class iterator with
    # __next__. Generators are still handled by user_iter_list_ty /
    # user_iter_to_list_v; other containers and dynamic unknown are not widened here.
    if not (ty_is_cls(imports_ctx, ity) or pymodcls_is_ty(imports_ctx, ity)):
        return ""
    if not iter_m_total(imports_ctx, ity, "__iter__", 0):
        return ""
    it_ty: str = iter_m_ret(imports_ctx, ity, "__iter__")
    if generator_elem_ty(it_ty) != "":
        return ""
    if not (ty_is_cls(imports_ctx, it_ty) or pymodcls_is_ty(imports_ctx, it_ty)):
        return ""
    if not iter_m_total(imports_ctx, it_ty, "__next__", 0):
        return ""
    et: str = iter_m_ret(imports_ctx, it_ty, "__next__")
    if et == "":
        et = "unknown"
    return "list[" + et + "]"


def user_class_iter_to_list(m: IrMod, f: IrFn, env: Env, arg: Node,
                            ct: str) -> int:
    it_ty: str = iter_m_ret(m.imports, ct, "__iter__")
    obj: int = gen_expr(m, f, env, arg)
    return user_class_iter_to_list_v(m, f, obj, ct, it_ty)


def user_class_iter_to_list_v(m: IrMod, f: IrFn, obj: int, ct: str,
                              it_ty: str) -> int:
    # Same __next__/StopIteration exception edges as gen_for_iter_class, but the
    # loop body is list.append. Iterator result and each element are held in temp slots.
    et: str = iter_m_ret(m.imports, it_ty, "__next__")
    if et == "":
        et = "unknown"
    lt: str = "list[" + et + "]"
    ko: int = heap_kind_const(m.imports, et)
    out: int = e_call_rt(m, f, "pa_list_new", lt,
                         [e_const_int(m, f, 0), e_const_int(m, f, ko)])
    rc_temp_push_borrowed(m, f, out)

    it: int = e_vcall(m, f, iter_m_slot(m.imports, ct, "__iter__"),
                      it_ty, [obj])
    push_call_ret(m, f, it, it_ty)
    it_slot: int = fn_slot_new(f, it_ty)
    store_gen_slot(m, f, it_slot, it, it_ty)

    next_try: int = fn_new_block(f, "classic_iter.next")
    fetch: int = fn_new_block(f, "classic_iter.fetch")
    land: int = fn_new_block(f, "classic_iter.land")
    reraise_b: int = fn_new_block(f, "classic_iter.reraise")
    end: int = fn_new_block(f, "classic_iter.end")

    e_jump(m, f, next_try)
    fn_switch(f, next_try)
    hs_slot: int = fn_slot_new(f, IR_INT)
    handler: int = e_call_rt(m, f, "pa_handler_push", IR_INT, [])
    e_store_slot(m, f, hs_slot, handler)
    sj: int = e_setjmp_handler(m, f, hs_slot)
    e_branch(m, f, sj, land, fetch)

    fn_switch(f, fetch)
    ev: int = e_vcall(m, f, iter_m_slot(m.imports, it_ty, "__next__"),
                      et, [e_load_slot(m, f, it_slot, it_ty)])
    e_call_rt_void(m, f, "pa_handler_leave",
                   [e_load_slot(m, f, hs_slot, IR_INT)])

    ev_slot: int = fn_slot_new(f, et)
    store_gen_slot(m, f, ev_slot, ev, et)
    if is_heap(m.imports, et) == 1:
        rc_dec(m, f, ev)
    elif et == "unknown":
        rc_dec_unknown(m, f, ev)
    ev2: int = e_load_slot(m, f, ev_slot, et)
    if is_heap(m.imports, et) == 1:
        rc_inc(m, f, ev2)
    elif et == "unknown":
        rc_inc_unknown(m, f, ev2)
    e_call_rt_void(m, f, "pa_list_append",
                   [out, ev2, e_const_int(m, f, ko)])
    e_jump(m, f, next_try)

    fn_switch(f, land)
    e_call_rt_void(m, f, "pa_handler_leave",
                   [e_load_slot(m, f, hs_slot, IR_INT)])
    stop_s: int = e_const_str(m, f, intern_str(m, "StopIteration"))
    matches: int = e_call_rt(m, f, "pa_exc_matches", IR_BOOL, [stop_s])
    stop_ok: int = fn_new_block(f, "classic_iter.stop")
    e_branch(m, f, matches, stop_ok, reraise_b)

    fn_switch(f, reraise_b)
    e_call_rt_void(m, f, "pa_exc_reraise", [])
    e_end_unreachable(m, f)

    fn_switch(f, stop_ok)
    e_call_rt_void(m, f, "pa_exc_clear", [])
    e_jump(m, f, end)
    fn_switch(f, end)
    return out


def gen_for_iter_proto(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node,
                       iter_n: Node, ity: str) -> None:
    # Class iterable: evaluate the sequence + hold a ref for the loop, call
    # __iter__ (heap result goes on the temp stack), then use the classic
    # protocol when the result type has __next__.
    if not iter_m_total(m.imports, ity, "__iter__", 0):
        unsup("for iterable type " + ity + " (no usable __iter__)")
    m.cur_line = n.line
    seq: int = gen_expr(m, f, env, iter_n)
    if is_heap(m.imports, ity) == 1 and fresh_take(f, seq) == 0:
        rc_inc(m, f, seq)
        e_call_rt_void(m, f, "pa_rc_temp", [seq])
        f.rc_pushes += 1
    it_ty: str = iter_m_ret(m.imports, ity, "__iter__")
    it: int = e_vcall(m, f, iter_m_slot(m.imports, ity, "__iter__"), it_ty, [seq])
    if is_heap(m.imports, it_ty) == 1:
        rc_temp_push(m, f, it)
    elif it_ty == "unknown":
        # def_heap: an unknown return uses the conservative RcTempUnknown path.
        rc_temp_push_unknown(m, f, it)
    if ty_is_cls(m.imports, it_ty) or pymodcls_is_ty(m.imports, it_ty):
        if iter_m_total(m.imports, it_ty, "__next__", 0):
            et: str = iter_m_ret(m.imports, it_ty, "__next__")
            if is_name_expr(tg):
                tt: str = for_target_ty(m, f, env, tg)
                if tt not in ("", "unknown"):
                    et = tt
            gen_for_iter_class(m, f, env, n, tg, it, it_ty, et)
            return
    # Continuation when __iter__ returns generator/list/str/bytes/tuple/unknown
    # (dispatch continues by return type; dict/set are still unmodeled).
    gen_for_iter_cont(m, f, env, n, tg, it, it_ty)
def gen_for_seq(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node, iter_n: Node,
                kind: int) -> None:
    # Byte-exact match of the reference sequence loop: evaluate the sequence and
    # hold a ref for the loop. The shared loop suffix is gen_for_seq_iter (shared
    # with the class __iter__ returning a builtin container path; same suffix IR).
    ity: str = expr_type(m, env, iter_n)
    ety: str = for_seq_elem_ty(m.imports, ity, kind)
    m.cur_line = n.line
    it: int = gen_expr(m, f, env, iter_n)
    if fresh_take(f, it) == 0:
        # A borrowed sequence gets an extra ref on the temp stack (held during
        # the loop, released at statement cleanup); a fresh value is already there.
        rc_inc(m, f, it)
        e_call_rt_void(m, f, "pa_rc_temp", [it])
        f.rc_pushes += 1
    gen_for_seq_iter(m, f, env, n, tg, it, ity, kind, ety)

def e_end_unreachable(m: IrMod, f: IrFn) -> None:
    # After a raise, open a dead block with no terminator (block name unreachable).
    fn_switch(f, fn_new_block(f, "unreachable"))


def e_raise_runtime(m: IrMod, f: IrFn, msg: str) -> None:
    # pa_raise(const str "RuntimeError", const str msg); inside a zero-cost try
    # protected region this maps to the _Unwind variant pa_eh_raise.
    t: int = e_const_str(m, f, intern_str(m, "RuntimeError"))
    mv: int = e_const_str(m, f, intern_str(m, msg))
    if f.zc_depth > 0:
        e_call_rt_void(m, f, "pa_eh_raise", [t, mv])
        return
    e_call_rt_void(m, f, "pa_raise", [t, mv])


def gen_for_dict(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node, iter_n: Node) -> None:
    # Dict iteration (keys in insertion order). The condition block first checks
    # size change -> RuntimeError, then key-set change -> RuntimeError (via the
    # pa_dict_version slot), then the i < len index loop; key_at returns a borrow.
    ity: str = expr_type(m, env, iter_n)
    kty: str = m.semantic.types.dict_key(ity)
    if kty == "":
        unsup("dict key type " + ity)
    m.cur_line = n.line
    it: int = gen_expr(m, f, env, iter_n)
    if fresh_take(f, it) == 0:
        rc_inc(m, f, it)
        e_call_rt_void(m, f, "pa_rc_temp", [it])
        f.rc_pushes += 1
    nv: int = e_len(m, f, it)
    ctr: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, ctr, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "for.cond")
    body: int = fn_new_block(f, "for.body")
    incr: int = fn_new_block(f, "for.incr")
    end: int = fn_new_block(f, "for.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if og:
        orelse = fn_new_block(f, "for.else")
    loop_mark: list[int] = rc_mark_emit(m, f)
    pushes_before_loop: int = f.rc_pushes
    # Version slot: record pa_dict_version at entry (key set change in loop -> RuntimeError).
    ver: int = fn_slot_new(f, IR_INT)
    ver0: int = e_call_rt(m, f, "pa_dict_version", IR_INT, [it])
    e_store_slot(m, f, ver, ver0)
    e_jump(m, f, cond)
    fn_switch(f, cond)
    m.cur_line = n.line
    cur_len: int = e_len(m, f, it)
    ne: int = e_cmp(m, f, "ne", cur_len, nv)
    changed: int = fn_new_block(f, "for.iter.changed")
    okb: int = fn_new_block(f, "for.iter.ok")
    e_branch(m, f, ne, changed, okb)
    fn_switch(f, changed)
    e_raise_runtime(m, f, "dictionary changed size during iteration")
    e_end_unreachable(m, f)
    fn_switch(f, okb)
    cur_v: int = e_call_rt(m, f, "pa_dict_version", IR_INT, [it])
    old_v: int = e_load_slot(m, f, ver, IR_INT)
    ve: int = e_cmp(m, f, "ne", cur_v, old_v)
    kch: int = fn_new_block(f, "for.iter.keys")
    kok: int = fn_new_block(f, "for.iter.keys_ok")
    e_branch(m, f, ve, kch, kok)
    fn_switch(f, kch)
    e_raise_runtime(m, f, "dictionary keys changed during iteration")
    e_end_unreachable(m, f)
    fn_switch(f, kok)
    m.cur_line = n.line
    cv: int = e_load_slot(m, f, ctr, IR_INT)
    cc: int = fn_alloc(f)
    cc_rec: Rec = rec_pair("cmp.lt", cv, nv)
    cc_rec.typ = IR_BOOL
    cc_rec.line = n.line
    cc_rec.dst = cc
    rec_seal(cc_rec)
    f.blocks[kok].insts.append(cc_rec)
    e_branch(m, f, cc, body, orelse)
    fn_switch(f, body)
    rc_cleanup(m, f, loop_mark[0])
    iv: int = e_load_slot(m, f, ctr, IR_INT)
    ev: int = e_call_rt(m, f, "pa_dict_key_at", kty, [it, iv])
    gen_assign_to(m, f, env, tg, ev, kty)
    for_target_set_env(m, f, env, tg, kty, 0)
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
    rc_cleanup(m, f, loop_mark[0])
    iv2: int = e_load_slot(m, f, ctr, IR_INT)
    one: int = e_const_int(m, f, 1)
    iv3: int = e_bin(m, f, "add", iv2, one)
    e_store_slot(m, f, ctr, iv3)
    e_jump(m, f, cond)
    fn_switch(f, orelse)
    rc_cleanup(m, f, loop_mark[0])
    if og:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)
    rc_cleanup(m, f, loop_mark[0])
    if f.rc_pushes == pushes_before_loop:
        rc_mark_erase(f, loop_mark)


# Exception handling (raise / try-except-finally, zero-cost table-driven path).
# Same IR order as the reference: protected-region markers
# eh.begin/eh.end/eh.landing.pad, temp water-mark cleanup, exception dispatch
# chain, and inline finally in the landing pad.


def has_group(n: Node, label: str) -> int:
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label == label:
            return 1
        i += 1
    return 0


def end_unreachable(f: IrFn) -> None:
    # After a noreturn call, create a dead placeholder block (the current block is
    # already terminated, so the Jump is dropped); later switch_to lands there.
    fn_new_block(f, "unreachable")


def clean_push(f: IrFn, kind: str, slot: int, body: list[Node]) -> None:
    entry: CleanupEntry = CleanupEntry(kind, slot, body)
    if kind == "finally" and f.loops_end:
        entry.break_target = f.loops_end[-1]
        entry.continue_target = f.loops_cont[-1]
        if f.loops_ck:
            entry.loop_depth = f.loops_ck[-1]
    f.cleanups.append(entry)


def clean_pop(f: IrFn) -> None:
    f.cleanups.pop()


def find_cleanup(f: IrFn, kind: str) -> int:
    for index in range(len(f.cleanups) - 1, -1, -1):
        if f.cleanups[index].kind == kind:
            return index
    return -1


def emit_inline_finally(m: IrMod, f: IrFn, env: Env, index: int) -> None:
    saved: list[CleanupEntry] = f.cleanups
    entry: CleanupEntry = saved[index]
    # A return inside finally must not re-enter this same cleanup.
    f.cleanups = saved[:index]
    ends: list[int] = f.loops_end
    conts: list[int] = f.loops_cont
    depths: list[int] = f.loops_ck
    f.loops_end = []
    f.loops_cont = []
    f.loops_ck = []
    # A nested return may originate in a different loop from the try.
    if entry.break_target >= 0:
        f.loops_end.append(entry.break_target)
        f.loops_cont.append(entry.continue_target)
        f.loops_ck.append(entry.loop_depth)
    gen_stmts(m, f, env, entry.body)
    f.loops_end = ends
    f.loops_cont = conts
    f.loops_ck = depths
    f.cleanups = saved


def emit_with_cleanup(m: IrMod, f: IrFn, entry: CleanupEntry) -> None:
    if entry.exit_slot < 0:
        with_emit_file_close(m, f, entry.manager)
    else:
        with_emit_exit_call(m, f, entry.manager, entry.exit_slot, entry.exit_type, entry.exit_args, 0)


def emit_cleanup_exits(m: IrMod, f: IrFn, env: Env, down_to: int) -> None:
    # Inner to outer: emit only, do not mutate the compile-time stack.
    for i in range(len(f.cleanups) - 1, down_to - 1, -1):
        entry: CleanupEntry = f.cleanups[i]
        if entry.kind == "done":
            # ExcDone: clear the binding slot first (it holds its own ref); a
            # suspendable finally exception entry also has a pending flag
            # (re-raise on early exit).
            b: int = entry.slot
            if b >= 0:
                exc_shadow_clear(m, f, b)
            pend: int = entry.pending_slot
            nxt: int = -1
            if pend >= 0:
                done_b: int = fn_new_block(f, "finally.done")
                nxt = fn_new_block(f, "finally.exit")
                pv: int = e_load_slot(m, f, pend, IR_INT)
                e_branch(m, f, pv, done_b, nxt)
                fn_switch(f, done_b)
            e_call_rt_void(m, f, "pa_exc_done", [])
            if nxt >= 0:
                e_jump(m, f, nxt)
                fn_switch(f, nxt)
        elif entry.kind == "zc":
            e_call_rt_void(m, f, "pa_eh_leave", [])
            rc_cleanup(m, f, e_load_slot(m, f, entry.slot, IR_INT))
        elif entry.kind in ("handler", "finally", "with", "awith"):
            # Discard before __exit__ so its own exceptions reach the outer handler.
            e_call_rt_void(m, f, "pa_handler_discard", [e_load_slot(m, f, entry.slot, IR_INT)])
            if entry.kind == "finally":
                emit_inline_finally(m, f, env, i)
            elif entry.kind == "with":
                emit_with_cleanup(m, f, entry)
            elif entry.kind == "awith":
                # Do not capture a discarded handler during the await.
                prior: list[CleanupEntry] = f.cleanups
                f.cleanups = prior[:i]
                awith_exit(m, f, entry.manager, entry.exit_slot, entry.exit_type, entry.exit_args, -1, -1)
                f.cleanups = prior

def exc_match_one(m: IrMod, f: IrFn, e: Node) -> int:
    # Module flat exception class (except queue.Empty) matches by exception name.
    en: str = pymodcls_exc_of_node(m, e)
    if en != "":
        s0: int = e_const_str(m, f, intern_str(m, en))
        return e_call_rt(m, f, "pa_exc_matches", IR_BOOL, [s0])
    # Builtin exception aliases in the module table (asyncio.TimeoutError /
    # CancelledError are synonyms of builtin exceptions); except mod.Exc falls
    # through to pa_exc_matches with the builtin exception name.
    if is_attribute_expr(e):
        mod1: str = mod_node_module(m.imports, e.kids[0])
        if mod1 == "asyncio" or mod1 == "subprocess":
            # subprocess.TimeoutExpired/CalledProcessError/SubprocessError match
            # by builtin exception name; non-exception members (e.g. subprocess.PIPE)
            # fail is_exc_name and keep the error path.
            at1: str = e.head[11:len(e.head) - 1]
            if is_exc_name(at1):
                s1: int = e_const_str(m, f, intern_str(m, at1))
                return e_call_rt(m, f, "pa_exc_matches", IR_BOOL, [s1])
    if not is_name_expr(e):
        unsup("except requires a built-in exception name")
    nm: str = head_args(e.head)
    if not is_exc_name(nm):
        # Flat custom exception classes match by class name (runtime
        # pa_exc_register registers parent/child names; pa_exc_matches walks the name chain).
        cix: int = cls_find(m.imports, nm)
        if cix < 0 or m.imports.registry.items[cix].is_exc == 0:
            # A module exception class bound by from-import (from urllib.error
            # import URLError) also matches by its runtime-registered original name
            # (rich or flat).
            men: str = pymodcls_exc_name_of_binding(m.imports, nm)
            if men == "":
                unsup("except of non-builtin exception " + nm)
            nm = men
        else:
            nm = exc_local_key(m, nm)
    s: int = e_const_str(m, f, intern_str(m, nm))
    return e_call_rt(m, f, "pa_exc_matches", IR_BOOL, [s])


def gen_exc_match(m: IrMod, f: IrFn, e: Node) -> int:
    # Single type: one matches call; tuple: per-item matches then bin.or
    # (acc starts as const bool False).
    if e.kind == "SEQ" and e.head == "Tuple":
        acc: int = e_const_bool(m, f, 0)
        i: int = 0
        while i < len(e.kids):
            m1: int = exc_match_one(m, f, e.kids[i])
            acc = e_bin(m, f, "or", acc, m1)
            i += 1
        return acc
    return exc_match_one(m, f, e)


def exc_handler_bind_ty(imports_ctx: PyImportContext, ht: Node) -> str:
    # Binding type of except [as e]: rich exception class -> class instance type;
    # otherwise (builtin/flat exception class) -> Exception. Tuple handler: resolve
    # each item; use it only when all are the same rich exception class, else Exception.
    if is_name_expr(ht):
        nm: str = head_args(ht.head)
        if is_exc_name(nm):
            return IR_EXC
        row: PySymbolBinding = pymod_from_row(imports_ctx, nm)
        if row.kind == 3:
            idx: int = pymodcls_of_attr(imports_ctx, row.mod, row.member)
            if idx >= 0 and imports_ctx.layouts[idx].is_exc == 1 and imports_ctx.layouts[idx].rich == 1 and imports_ctx.layouts[idx].unsupported == 0:
                # Use the canonical imported class type (module-qualified); backend frame
                # classification keys on layout ty, not the local alias spelling.
                return imports_ctx.layouts[idx].ty
        cix: int = cls_find(imports_ctx, nm)
        if cix >= 0 and imports_ctx.registry.items[cix].is_exc == 1 and imports_ctx.registry.items[cix].rich == 1:
            return imports_ctx.registry.items[cix].name
        return IR_EXC
    if ht.kind == "SEQ" and ht.head == "Tuple":
        same: str = ""
        i: int = 0
        while i < len(ht.kids):
            one: str = exc_handler_bind_ty(imports_ctx, ht.kids[i])
            if one == IR_EXC:
                return IR_EXC
            if same == "":
                same = one
            elif same != one:
                return IR_EXC
            i += 1
        return same
    return IR_EXC


def raise_rt_name(f: IrFn) -> str:
    # Inside a protected region use the _Unwind variant (pa_eh_*), else the setjmp variant.
    if f.zc_depth > 0:
        return "pa_eh_raise_value_from"
    return "pa_raise_value_from"


def gen_raise_ctor(m: IrMod, f: IrFn, env: Env, exc: Node, has_cause: int,
                   cause: Node) -> None:
    # Flat exception value branch (builtin exception construction / Exception
    # variable / flat custom exception instance): evaluate the exception object
    # first, then cause, then RaiseValueFrom.
    v0: int = gen_expr(m, f, env, exc)
    cv0: int = 0
    if has_cause == 1:
        cv0 = raise_cause_v(m, f, env, cause)
    else:
        cv0 = e_const_int(m, f, 0)
    e_call_rt_void(m, f, raise_rt_name(f), [v0, cv0])


def gen_exc_value(m: IrMod, f: IrFn, env: Env, n: Node, cname: str) -> int:
    # Builtin exception value construction (non-raise expression position):
    #   0 args -> %t = const.str <type>; %z = const.int 0; %v = pa_exc_value_new(t, z)
    #   1 arg  -> evaluate arg + convert_to(str) as message
    #   many   -> collect in list[str] (retain_elem kind=1) then pa_exc_value_new_args
    # The result is def_heap (rc_temp + fresh; move_fresh take when stored to a slot).
    key: str = cname
    if cls_find(m.imports, cname) >= 0:
        key = exc_local_key(m, cname)
    tv: int = e_const_str(m, f, intern_str(m, key))
    if has_group(n, "keywords:") == 1:
        unsup("exception value does not accept keyword arguments")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 1:
        avail: int = e_call_rt(m, f, "pa_list_new", "list[str]",
                              [e_const_int(m, f, len(args)), e_const_int(m, f, 1)])
        rc_temp_push(m, f, avail)
        i: int = 0
        while i < len(args):
            aty0: str = expr_type(m, env, args[i])
            av0: int = gen_expr(m, f, env, args[i])
            sm0: int = convert_to_str(m, f, av0, aty0)
            rc_inc(m, f, sm0)
            k1: int = e_const_int(m, f, 1)
            e_call_rt_void(m, f, "pa_list_append", [avail, sm0, k1])
            i += 1
        v0: int = e_call_rt(m, f, "pa_exc_value_new_args", cname, [tv, avail])
        rc_temp_push(m, f, v0)
        return v0
    msg: int = e_const_int(m, f, 0)
    if len(args) == 1:
        aty: str = expr_type(m, env, args[0])
        msg = convert_to_str(m, f, gen_expr(m, f, env, args[0]), aty)
    v: int = e_call_rt(m, f, "pa_exc_value_new", cname, [tv, msg])
    rc_temp_push(m, f, v)
    return v


def raise_msg_bad_ty(scope_ctx: PyImportContext, aty: str) -> bool:
    # The message argument cannot be a container/class/function (diagnose, do not stay silent).
    if aty.startswith("list[") or aty.startswith("tuple[") or aty.startswith("dict[") or aty.startswith("set["):
        return True
    if aty.startswith("func"):
        return True
    return cls_find(scope_ctx, aty) >= 0


def gen_raise_exc_mod(m: IrMod, f: IrFn, env: Env, exc: Node, has_cause: int,
                      cause: Node) -> None:
    # Raise-by-registered-name branch (bare class name / direct construction /
    # module attribute exception name). Evaluate the message arg first, then cause.
    ename: list[str] = [""]
    msg: int = -1
    if is_name_expr(exc):
        nm1: str = head_args(exc.head)
        if exc_type_name_self(m, f, nm1, ename) != 1:
            unsup("raise requires an exception name or instance")
    elif is_attribute_expr(exc):
        en1: str = pymodcls_exc_of_node(m, exc)
        if en1 == "":
            unsup("raise requires an exception name or instance")
        ename[0] = en1
    elif exc.kind == "CALL":
        fk: list[Node] = maybe_grp(exc, "func:")
        if len(fk) != 1:
            unsup("raise func shape")
        fn: Node = fk[0]
        if is_name_expr(fn):
            if exc_type_name_self(m, f, head_args(fn.head), ename) != 1:
                unsup("raise requires an exception name or instance")
        elif is_attribute_expr(fn):
            en2: str = pymodcls_exc_of_node(m, fn)
            if en2 == "":
                unsup("raise requires an exception name or instance")
            ename[0] = en2
        else:
            unsup("raise requires an exception name or instance")
        if has_group(exc, "keywords:") == 1:
            unsup("raise does not accept keyword arguments")
        args: list[Node] = maybe_grp(exc, "args:")
        if len(args) > 1:
            gen_raise_args_multi(m, f, env, args, ename[0], has_cause, cause)
            return
        if len(args) == 1:
            aty: str = expr_type(m, env, args[0])
            if raise_msg_bad_ty(m.imports, aty):
                unsup("exception message must be a string or scalar")
            av: int = gen_expr(m, f, env, args[0])
            msg = convert_to_str(m, f, av, aty)
    else:
        unsup("raise requires an exception name or instance")
    if msg < 0:
        msg = e_const_int(m, f, 0)
    if has_cause == 1:
        tv: int = e_const_str(m, f, intern_str(m, ename[0]))
        it: int = e_call_rt(m, f, "pa_exc_value_new", ename[0], [tv, msg])
        rc_temp_push(m, f, it)
        cv2: int = raise_cause_v(m, f, env, cause)
        e_call_rt_void(m, f, raise_rt_name(f), [it, cv2])
        return
    tv2: int = e_const_str(m, f, intern_str(m, ename[0]))
    nm_rt: str = "pa_raise"
    if f.zc_depth > 0:
        nm_rt = "pa_eh_raise"
    e_call_rt_void(m, f, nm_rt, [tv2, msg])


def exc_local_key(m: IrMod, name: str) -> str:
    if m.identity.entry == 1:
        return name
    return pymodcls_key(m.identity.runtime_name, name)


def exc_type_name_self(m: IrMod, f: IrFn, nm: str, out: list[str]) -> int:
    # Name branch: builtin exception name (not shadowed locally/globally) /
    # custom exception class of this module (out = runtime-registered name).
    if is_exc_name(nm) and fn_slot_find(f, nm) < 0 and gfind(m, nm) < 0:
        out[0] = nm
        return 1
    ci: int = cls_find(m.imports, nm)
    if ci >= 0 and m.imports.registry.items[ci].is_exc == 1:
        out[0] = exc_local_key(m, m.imports.registry.items[ci].name)
        return 1
    men: str = pymodcls_exc_name_of_binding(m.imports, nm)
    if men != "":
        out[0] = men
        return 1
    return 0


def convert_to_str(m: IrMod, f: IrFn, v: int, from_ty: str) -> int:
    # str target subset of convert_to (stringifying args of multi-arg raise).
    # Numeric sources use the convert instruction, exception values use
    # pa_exc_value_str, big uses pa_big_str; a new heap string goes on the temp
    # stack (def_heap: push_temp + fresh).
    if from_ty == IR_STR:
        return v
    if from_ty == IR_EXC or is_exc_name(from_ty):
        r: int = e_call_rt(m, f, "pa_exc_value_str", IR_STR, [v])
        rc_temp_push_borrowed(m, f, r)
        return r
    if from_ty == "big":
        r2: int = e_call_rt(m, f, "pa_big_str", IR_STR, [v])
        rc_temp_push(m, f, r2)
        return r2
    if from_ty == "bytes":
        rb: int = e_call_rt(m, f, "pa_repr_bytes", IR_STR, [v])
        rc_temp_push(m, f, rb)
        return rb
    if from_ty == "unknown":
        text: int = e_call_rt(m, f, "pa_str_any", IR_STR, [v])
        rc_temp_push(m, f, text)
        return text
    if (from_ty == IR_INT or from_ty == IR_BOOL or from_ty == "u64" or
            from_ty == IR_FLOAT or from_ty == IR_NONE):
        r3: int = builder_def(m, f, IR_STR, rec_unary("convert", v))
        rc_temp_push(m, f, r3)
        return r3
    unsup("exception argument type " + from_ty)
    return v


def gen_raise_args_multi(m: IrMod, f: IrFn, env: Env, args: list[Node], en: str,
                         has_cause: int, cause: Node) -> None:
    # Multi-positional-arg raise: with cause, build a flat exception value then
    # RaiseValueFrom; without cause, use pa_raise_args.
    n: int = len(args)
    avail: int = e_call_rt(m, f, "pa_list_new", "list[str]",
                          [e_const_int(m, f, n), e_const_int(m, f, 1)])
    rc_temp_push(m, f, avail)
    i: int = 0
    while i < n:
        aty: str = expr_type(m, env, args[i])
        av: int = gen_expr(m, f, env, args[i])
        sm: int = convert_to_str(m, f, av, aty)
        # retain_elem(kind=1): heap values only get one extra ref (no fresh take).
        rc_inc(m, f, sm)
        k1: int = e_const_int(m, f, 1)
        e_call_rt_void(m, f, "pa_list_append", [avail, sm, k1])
        i += 1
    tv: int = e_const_str(m, f, intern_str(m, en))
    if has_cause == 1:
        v0: int = e_call_rt(m, f, "pa_exc_value_new_args", en, [tv, avail])
        rc_temp_push(m, f, v0)
        e_call_rt_void(m, f, raise_rt_name(f), [v0, raise_cause_v(m, f, env, cause)])
        return
    e_call_rt_void(m, f, "pa_raise_args", [tv, avail])
