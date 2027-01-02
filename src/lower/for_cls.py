# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


def for_seq_elem_ty(imports_ctx: PyImportContext, ity: str, kind: int) -> str:
    # Element type of lower_for_seq (computed before evaluating the sequence;
    # failure fails closed with no IR emitted). kind: 0 list/AnyIterList, 1 str,
    # 2 bytes (materialized first), 3 tuple, 4 deque. container_elem_ty2 also covers
    # native class elements (list[pathlib.Path]).
    ety: str = container_elem_ty2(imports_ctx, ity)
    if kind == 0 and ety == "":
        # list[unknown] (empty list hole not refined) is iterable with unknown
        # element type (lower_for_seq list branch: index.get ; unknown).
        if ty_is_list_ty(ity) == 1 and imports_ctx.semantic.types.list_element(ity) == "unknown":
            return "unknown"
    if kind == 1:
        return IR_STR
    if kind == 4:
        return IR_INT  # deque materializes to list[int] then iterates
    if kind == 3:
        # tuple[T, ...] variadic form iterates T (helper in lower_io.py).
        ety = tuple_iter_elem_ty(imports_ctx, ity)
        if ety == "":
            unsup("for iterable type " + ity)
    return ety


def builtin_list_seq(m: IrMod, f: IrFn, env: Env, an: Node, ty: str) -> int:
    # builtin list(range)/list(deque): materialize to a list first; range is copied
    # via pa_list_copy (fresh, returned directly), deque's to_list is already a new list.
    v: int = gen_expr(m, f, env, an)
    if ty == "collections.deque":
        rv0: int = e_call_rt(m, f, "pa_deque_to_list", "list[int]", [v])
        rc_temp_push_borrowed(m, f, rv0)
        return rv0
    rv1: int = e_call_rt(m, f, "pa_range_to_list", "list[int]", [v])
    rc_temp_push_borrowed(m, f, rv1)
    cp: int = e_call_rt(m, f, "pa_list_copy", "list[int]", [rv1])
    rc_temp_push_borrowed(m, f, cp)
    return cp


def gen_sequence_body(m: IrMod, f: IrFn, env: Env, body: list[Node]) -> None:
    # A leading constructor store dominates the rest of a straight-line body.
    # The slot may have been inferred from a later annotated container binding.
    # Retype only this pointer-backed local, never the loop iterator or numeric slots.
    if len(body) > 1 and body[0].head == "Assign":
        first: Node = body[0]
        tg: list[Node] = maybe_grp(first, "target:")
        rhs: Node = grp(first, "value:")[0]
        if len(tg) == 1 and tg[0].head[0:5] == "Name(" and rhs.kind == "CALL":
            nm: str = head_args(tg[0].head)
            s: int = fn_slot_find(f, nm)
            if s >= 0 and env.find(nm) >= 0 and ty_is_dict_ty(env.get(nm)):
                specific: str = expr_type(m, env, rhs)
                if natcls_is_heap_ty(specific) or pymodcls_by_ty(m.imports, specific) >= 0:
                    names: list[str] = []
                    written_names(body[1:len(body)], names, 0)
                    if idx_in_list(nm, names) < 0:
                        gen_stmts(m, f, env, [first])
                        saved: list[str] = narrow_push(env, nm, specific)
                        gen_stmts(m, f, env, body[1:len(body)])
                        narrow_pop(env, nm, saved)
                        return
    gen_stmts(m, f, env, body)


def gen_for_seq_iter(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node, it: int,
                     ity: str, kind: int, ety: str) -> None:
    # Common suffix of lower_for_seq after the sequence is evaluated (and holds its
    # loop-time ref). Shared by directly iterable sources and "class __iter__ returns
    # container/AnyIterList"; the latter's __iter__ result is pushed to the temp stack
    # as fresh by dunder_call, no extra ownership needed.
    it_ty: str = ity
    if kind == 2:
        # Iterate bytes directly via pa_bytes_at instead of materializing a list[int].
        ety = IR_INT
    elif kind == 4:
        # deque materializes to list[int] and iterates as a normal list (element type int).
        xs: int = e_call_rt(m, f, "pa_deque_to_list", "list[int]", [it])
        rc_temp_push_borrowed(m, f, xs)
        it = xs
        ety = IR_INT
        kind = 0
        it_ty = "list[int]"
    nv: int = e_len(m, f, it)  # dead vreg (list); the str cond uses it as the bound
    seq_slot: int = -1
    n_slot: int = -1
    if f.is_coro == 1:
        # In generators vregs do not live across yield: sequence and length must go in
        # frame slots and be reloaded each time (is_generator branch of lower_for_seq).
        seq_slot = fn_slot_new(f, it_ty)
        store_tmp_slot(m, f, seq_slot, it, it_ty)
        n_slot = fn_slot_new(f, IR_INT)
        e_store_slot(m, f, n_slot, nv)
    ctr: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, ctr, e_const_int(m, f, 0))
    cp: int = -1
    if kind == 1:
        # new_str_cursor: two int temp slots (codepoint cursor / byte offset); emit two
        # dead slot.addr then store -1/0; address-taken slots skip register promotion (SlotAddr).
        cp = fn_slot_new(f, IR_INT)
        coff: int = fn_slot_new(f, IR_INT)
        e_slot_addr(m, f, cp)
        e_slot_addr(m, f, coff)
        e_store_slot(m, f, cp, e_const_int(m, f, -1))
        e_store_slot(m, f, coff, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "for.cond")
    body: int = fn_new_block(f, "for.body")
    incr: int = fn_new_block(f, "for.incr")
    end: int = fn_new_block(f, "for.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if og:
        orelse = fn_new_block(f, "for.else")
    pushes_before_loop: int = f.rc_pushes
    loop_mark: list[int] = coro_loop_mark_emit(m, f)
    bdata_slot: int = -1
    blen_slot: int = -1
    if kind == 2 and m.options.level >= 1 and f.is_coro == 0:
        # Hoist immutable bytes (data, len) once before the loop so the body uses pa_bytes_at_h.
        bdata_slot = fn_slot_new(f, IR_INT)
        blen_slot = fn_slot_new(f, IR_INT)
        z0: int = e_const_int(m, f, 0)
        e_store_slot(m, f, bdata_slot, z0)
        e_store_slot(m, f, blen_slot, z0)
        bh_ok: int = fn_new_block(f, "for.bhdr")
        e_branch(m, f, e_cmp(m, f, "ne", it, z0), bh_ok, cond)
        fn_switch(f, bh_ok)
        e_store_slot(m, f, bdata_slot, e_field_get(m, f, it, 24, IR_INT))
        e_store_slot(m, f, blen_slot, e_field_get(m, f, it, 8, IR_INT))
    e_jump(m, f, cond)
    fn_switch(f, cond)
    m.cur_line = n.line
    cv: int = e_load_slot(m, f, ctr, IR_INT)
    nval: int = nv
    if n_slot >= 0:
        nval = e_load_slot(m, f, n_slot, IR_INT)
    cc_rec: Rec = rec_pair("cmp.lt", cv, nval)
    cc_rec.typ = IR_BOOL
    cc_rec.line = n.line
    cc: int = fn_alloc(f)
    cc_rec.dst = cc
    # List length is refreshed after the loop body has allocated its registers.
    rec_seal(cc_rec)
    f.blocks[cond].insts.append(cc_rec)
    e_branch(m, f, cc, body, orelse)
    fn_switch(f, body)
    coro_loop_clean(m, f, loop_mark)
    iv: int = e_load_slot(m, f, ctr, IR_INT)
    sv: int = it
    if seq_slot >= 0:
        sv = e_load_slot(m, f, seq_slot, it_ty)
    ev: int = -1
    # -O2 unchecked marker (opt_level>=1): record the index.get position to rewrite
    # after the loop body is lowered (criterion below).
    load_blk: int = -1
    load_pos: int = 0
    if (kind == 0 or kind == 3) and m.options.level >= 1 and f.is_coro == 0:
        load_blk = f.cur
        load_pos = len(f.blocks[load_blk].insts)
    if kind == 3 and ety == "unknown":
        ev = tuple_dynamic_get(m, f, sv, iv, ity)
    elif kind == 0 or kind == 3:
        ev = e_index_get(m, f, sv, iv, ety)
    elif kind == 2:
        if bdata_slot >= 0:
            ev = e_call_rt(m, f, "pa_bytes_at_h", IR_INT,
                           [sv, iv, e_load_slot(m, f, bdata_slot, IR_INT),
                            e_load_slot(m, f, blen_slot, IR_INT)])
        else:
            ev = e_call_rt(m, f, "pa_bytes_at", IR_INT, [sv, iv])
    else:
        curp: int = e_slot_addr(m, f, cp)
        ev = e_call_rt(m, f, "pa_str_char_at_cursor", IR_STR, [sv, iv, curp])
        # str_char_at: def + push_temp (not in fresh_vregs) -> slot store retains.
        rc_temp_push_borrowed(m, f, ev)
    gen_assign_to(m, f, env, tg, ev, ety)
    # Static type of the loop var in the body = current iteration element type
    # (flow-sensitive narrowing; when the same var iterates different containers in
    # branches, field offsets must follow the current container).
    for_target_set_env(m, f, env, tg, ety, 0)
    f.loops_end.append(end)
    f.loops_cont.append(incr)
    f.loops_ck.append(len(f.cleanups))
    gen_sequence_body(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
    f.loops_ck.pop()
    if load_blk >= 0 and m.options.level >= 1:
        # If before the load there is only "index slot read + empty rc_cleanup" (i < len
        # just proven by the condition, container cannot have changed), rewrite
        # index.get to unchecked. There is also a side_effect_seq_ branch; this subset
        # only matches body_load_first, otherwise conservatively unmarked (unmarked
        # degrades to -O0 shape, never wrong values).
        pre: list[Rec] = f.blocks[load_blk].insts
        body_load_first: bool = True
        kp: int = 0
        while kp < load_pos:
            p: Rec = pre[kp]
            if not ((p.op == "load.slot" and p.dst == iv) or
                        (p.op == "call.rt" and p.operands.symbol == "pa_rc_cleanup")):
                body_load_first = False
                break
            kp += 1
        if body_load_first and load_pos < len(pre):
            rec_el: Rec = pre[load_pos]
            if rec_el.op == "index.get":
                rec_el.op = "index.get.unchecked"
                rec_seal(rec_el)
    if not fn_term(f):
        e_jump(m, f, incr)
    if kind == 0:
        # Loop body may have side effects (change list length) -> len in the condition
        # is reloaded each round: patch_cond_reload_len allocates a len_now vreg after
        # the body (line 0), inserts it before cond's cmp and replaces cmp's right operand.
        sv2: int = -1
        if seq_slot >= 0:
            # Generator: reload seq from the frame slot (seq_slot branch of patch_cond_reload_len).
            sv2 = fn_alloc(f)
        ln_now: int = fn_alloc(f)
        if sv2 >= 0:
            r_ld: Rec = rec_storage("load.slot", seq_slot, -1)
            r_ld.dst = sv2
            rec_seal(r_ld)
            r_ld.typ = it_ty
            r_ld.line = 0
        r_ln: Rec = rec_unary("len", sv2 if sv2 >= 0 else it)
        r_ln.dst = ln_now
        rec_seal(r_ln)
        r_ln.typ = IR_INT
        r_ln.line = 0
        if sv2 >= 0:
            # patch_cond_reload_len: pre = [load.slot seq, len] inserted together before
            # cond's cmp (fixed order; vreg numbering is already seq_cond -> len_now).
            pos_ins: int = len(f.blocks[cond].insts) - 2
            f.blocks[cond].insts.insert(pos_ins, r_ln)
            f.blocks[cond].insts.insert(pos_ins, r_ld)
        else:
            f.blocks[cond].insts.insert(len(f.blocks[cond].insts) - 2, r_ln)
        cc_rec.uses[1] = ln_now
        rec_seal(cc_rec)
    fn_switch(f, incr)
    coro_loop_clean(m, f, loop_mark)
    iv2: int = e_load_slot(m, f, ctr, IR_INT)
    one: int = e_const_int(m, f, 1)
    iv3: int = e_bin(m, f, "add", iv2, one)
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


def gen_for_any_iter(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node) -> None:
    # Unknown branch of lower_for_seq: materialize by runtime kind into list[unknown]
    # (pa_any_iter_list) then run the normal index loop; element domain unknown.
    m.cur_line = n.line
    seq: int = gen_expr(m, f, env, grp(n, "iter:")[0])
    xs: int = e_call_rt(m, f, "pa_any_iter_list", "list[unknown]", [seq])
    # call_runtime(AnyIterList) returns a new heap object -> push_temp (not fresh).
    rc_temp_push_borrowed(m, f, xs)
    gen_for_seq_iter(m, f, env, n, tg, xs, "list[unknown]", 0, "unknown")


def gen_for_gen(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node, seq: int,
                seq_ty: str) -> None:
    # Per-statement port of lower_for_gen (streaming generator iteration via pa_gen_next_opt).
    et: str = generator_elem_ty(seq_ty)
    if et == "":
        et = "unknown"
    seq_slot: int = -1
    if f.is_coro == 1:
        # In generators vregs do not live across yield: sequence goes in a frame slot and is reloaded each time.
        seq_slot = fn_slot_new(f, seq_ty)
        store_tmp_slot(m, f, seq_slot, seq, seq_ty)
    ok_slot: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, ok_slot, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "for.gen.cond")
    body: int = fn_new_block(f, "for.gen.body")
    end: int = fn_new_block(f, "for.gen.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if og:
        orelse = fn_new_block(f, "for.gen.else")
    loop_mark: list[int] = coro_loop_mark_emit(m, f)
    e_jump(m, f, cond)
    fn_switch(f, cond)
    # Clean the previous round first (this round's ev is not produced yet, so cleaning here does not free it wrongly).
    coro_loop_clean(m, f, loop_mark)
    okp: int = e_slot_addr(m, f, ok_slot)
    sq: int = seq
    if seq_slot >= 0:
        sq = e_load_slot(m, f, seq_slot, seq_ty)
    ev: int = e_call_rt(m, f, "pa_gen_next_opt", "unknown", [sq, okp])
    # retype from lower_for_gen: machine-word returns get a static type (mov) so later
    # store/retain follow the element heap kind (skipped when et=unknown).
    if et != "unknown":
        ev = e_mov(m, f, ev, et)
    # Generator next: machine-word return, static type can only be unknown; heap
    # elements push_temp (not fresh), unknown elements use conservative RcTempUnknown.
    if is_heap(m.imports, et) == 1:
        rc_temp_push_borrowed(m, f, ev)
    elif et == "unknown":
        rc_temp_push_unknown(m, f, ev)
    okv: int = e_load_slot(m, f, ok_slot, IR_INT)
    e_branch(m, f, okv, body, orelse)
    fn_switch(f, body)
    gen_assign_to(m, f, env, tg, ev, et)
    for_target_set_env(m, f, env, tg, et, 0)
    f.loops_end.append(end)
    f.loops_cont.append(cond)
    f.loops_ck.append(len(f.cleanups))
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
    f.loops_ck.pop()
    if not fn_term(f):
        e_jump(m, f, cond)
    fn_switch(f, orelse)
    coro_loop_clean(m, f, loop_mark)
    if og:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)


def gen_for_iter_cont(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node, it: int,
                      it_ty: str) -> None:
    # Continuation branch of lower_for_seq after calling __iter__: dispatch on the
    # return type (Generator -> generator loop; Unknown -> AnyIterList; builtin
    # container -> sequence loop; classes with __next__ are handled upstream by
    # gen_for_iter_class).
    m.cur_line = n.line
    if generator_elem_ty(it_ty) != "":
        gen_for_gen(m, f, env, n, tg, it, it_ty)
        return
    if it_ty == "unknown":
        xs: int = e_call_rt(m, f, "pa_any_iter_list", "list[unknown]", [it])
        rc_temp_push_borrowed(m, f, xs)
        gen_for_seq_iter(m, f, env, n, tg, xs, "list[unknown]", 0, "unknown")
        return
    if ty_is_list_ty(it_ty) == 1:
        if container_elem_ty(m.imports, it_ty) == "":
            # __iter__ returning list[unknown]: loop var is unknown (same as direct source).
            if m.semantic.types.list_element(it_ty) != "unknown":
                unsup("for element type " + it_ty)
        gen_for_seq_iter(m, f, env, n, tg, it, it_ty, 0, for_seq_elem_ty(m.imports, it_ty, 0))
        return
    if it_ty == IR_STR:
        gen_for_seq_iter(m, f, env, n, tg, it, it_ty, 1, IR_STR)
        return
    if it_ty == "bytes":
        gen_for_seq_iter(m, f, env, n, tg, it, it_ty, 2, IR_INT)
        return
    if ty_is_tuple_ty(it_ty) == 1:
        gen_for_seq_iter(m, f, env, n, tg, it, it_ty, 3,
                         for_seq_elem_ty(m.imports, it_ty, 3))
        return
    # dict/set and other return types need dict version slots / iteration size-change checks, not modeled here.
    unsup("cannot iterate over " + it_ty + " (__iter__ result not modeled)")


def push_call_ret(m: IrMod, f: IrFn, v: int, ty: str) -> None:
    # def_heap: definite heap values returned by user calls go to the temp stack and
    # are marked fresh; unknown uses conservative RcTempUnknown (not fresh).
    if ty == "unknown":
        rc_temp_push_unknown(m, f, v)
        return
    if is_heap(m.imports, ty) == 1:
        rc_temp_push(m, f, v)


def heap_kind_const(imports_ctx: PyImportContext, t: str) -> int:
    # own_kind / heap_arg: 0 non-heap / 1 heap / 2 unknown / 4 float.
    if t in ("unknown", ""):
        return 2
    if t == IR_FLOAT:
        return 4
    if is_heap(imports_ctx, t) == 1:
        return 1
    return 0


def store_gen_slot(m: IrMod, f: IrFn, slot: int, v: int, ty: str) -> None:
    # store_slot (temp slot): fresh heap value is taken, otherwise retained; release
    # the old value before overwrite (heap slot rc_dec / unknown slot rc_dec_unknown).
    if is_heap(m.imports, ty) == 1:
        if fresh_take(f, v) == 1:
            rc_temp_take(m, f, v)
            f.rc_pushes -= 1
        else:
            rc_inc(m, f, v)
        old: int = e_load_slot(m, f, slot, ty)
        e_store_slot(m, f, slot, v)
        rc_dec(m, f, old)
        return
    if ty == "unknown":
        moved0: bool = False
        if fresh_take(f, v) == 1:
            rc_temp_take(m, f, v)
            f.rc_pushes -= 1
            moved0 = True
        else:
            rc_inc_unknown(m, f, v)
        oldu: int = e_load_slot(m, f, slot, ty)
        e_store_slot(m, f, slot, v)
        rc_dec_unknown(m, f, oldu)
        if moved0 or slot < len(f.ownership.acquired):
            f.ownership.acquire(slot)
        return
    e_store_slot(m, f, slot, v)


def user_iter_list_ty(imports_ctx: PyImportContext, ity: str) -> str:
    # Static result type of list(class instance): user_iter_to_list only materializes
    # classes whose __iter__ returns a generator -> list[Y]. Otherwise "" (caller fails closed).
    if ty_is_cls(imports_ctx, ity) or pymodcls_is_ty(imports_ctx, ity):
        if not iter_m_total(imports_ctx, ity, "__iter__", 0):
            return ""
        et: str = generator_elem_ty(iter_m_ret(imports_ctx, ity, "__iter__"))
        if et == "":
            return ""
        return "list[" + et + "]"
    return ""


def user_iter_to_list(m: IrMod, f: IrFn, env: Env, arg: Node, ct: str) -> int:
    # Per-statement port of user_iter_to_list_v + emit_gen_for_each: call __iter__ to
    # get the generator, collect via pa_gen_next_opt into a new list.
    it_ty: str = iter_m_ret(m.imports, ct, "__iter__")
    obj: int = gen_expr(m, f, env, arg)
    return user_iter_to_list_v(m, f, obj, ct)


def user_iter_to_list_v(m: IrMod, f: IrFn, obj: int, ct: str) -> int:
    # Per-statement port of user_iter_to_list_v (used when the call site already holds
    # the object value; avoids re-evaluating the arg).
    it_ty: str = iter_m_ret(m.imports, ct, "__iter__")
    it: int = e_vcall(m, f, iter_m_slot(m.imports, ct, "__iter__"), it_ty, [obj])
    push_call_ret(m, f, it, it_ty)
    et: str = generator_elem_ty(it_ty)
    if et == "":
        et = "unknown"
    lt: str = "list[" + et + "]"
    ko: int = heap_kind_const(m.imports, et)
    z0: int = e_const_int(m, f, 0)
    ok: int = e_const_int(m, f, ko)
    out: int = e_call_rt(m, f, "pa_list_new", lt, [z0, ok])
    rc_temp_push_borrowed(m, f, out)
    g_slot: int = fn_slot_new(f, it_ty)
    store_gen_slot(m, f, g_slot, it, it_ty)
    ok_slot: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, ok_slot, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "genfor.cond")
    body: int = fn_new_block(f, "genfor.body")
    end: int = fn_new_block(f, "genfor.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    okp: int = e_slot_addr(m, f, ok_slot)
    ev: int = e_call_rt(m, f, "pa_gen_next_opt", "unknown",
                        [e_load_slot(m, f, g_slot, it_ty), okp])
    if et != "unknown":
        # retype: machine-word return gets a static type (mov) so store_slot retains as heap.
        ev = e_mov(m, f, ev, et)
    okv: int = e_load_slot(m, f, ok_slot, IR_INT)
    e_branch(m, f, okv, body, end)
    fn_switch(f, body)
    ev_slot: int = fn_slot_new(f, et)
    store_gen_slot(m, f, ev_slot, ev, et)
    # Element ref moved into the slot, auto-released when overwritten next round; body borrows the slot value.
    if is_heap(m.imports, et) == 1:
        rc_dec(m, f, ev)
    elif et == "unknown":
        rc_dec_unknown(m, f, ev)
    ev2: int = e_load_slot(m, f, ev_slot, et)
    if is_heap(m.imports, et) == 1:
        rc_inc(m, f, ev2)
    elif et == "unknown":
        rc_inc_unknown(m, f, ev2)
    kc: int = e_const_int(m, f, ko)
    e_call_rt_void(m, f, "pa_list_append", [out, ev2, kc])
    e_jump(m, f, cond)
    fn_switch(f, end)
    return out


def gen_class_getitem(m: IrMod, f: IrFn, env: Env, n: Node, bt: str) -> int:
    # When the static type is a subscriptable class (user/module class), dispatch via
    # dunder __getitem__ (vcall, def_heap return + arg coerced to param type).
    # Own method first; inherited __getitem__ falls back to the lk_* table.
    if not iter_m_total(m.imports, bt, "__getitem__", 1):
        lci: int = cls_find(m.imports, bt)
        if lci >= 0 and lk_dunder_total(m.imports.registry.items[lci], "__getitem__", 1):
            clg: Cls = m.imports.registry.items[lci]
            objg: int = gen_expr(m, f, env, n.kids[0])
            idx_tyg: str = "slice"
            idxg: int = -1
            if is_slice_node(n.kids[1]):
                idxg = gen_slice_value(m, f, env, n.kids[1])
            else:
                idx_tyg = expr_type(m, env, n.kids[1])
                idxg = gen_expr(m, f, env, n.kids[1])
            ptg: str = lk_param_ty(clg, "__getitem__", 0)
            if ptg != "":
                idxg = coerce(m, f, idxg, idx_tyg, ptg)
            retg: str = lk_ret_of(clg, "__getitem__")
            rg: int = e_vcall(m, f, lk_slot_of(clg, "__getitem__"), retg,
                              [objg, idxg])
            push_call_ret(m, f, rg, retg)
            return rg
        unsup("subscript base type " + bt)
    obj: int = gen_expr(m, f, env, n.kids[0])
    idx_ty: str = "slice"
    idx: int = -1
    if is_slice_node(n.kids[1]):
        idx = gen_slice_value(m, f, env, n.kids[1])
    else:
        idx_ty = expr_type(m, env, n.kids[1])
        idx = gen_expr(m, f, env, n.kids[1])
    pt: str = iter_m_param_ty(m.imports, bt, "__getitem__", 0)
    if pt != "":
        idx = coerce(m, f, idx, idx_ty, pt)
    ret: str = iter_m_ret(m.imports, bt, "__getitem__")
    r: int = e_vcall(m, f, iter_m_slot(m.imports, bt, "__getitem__"), ret, [obj, idx])
    push_call_ret(m, f, r, ret)
    return r


def pymod_ann_const(imports_ctx: PyImportContext, h: str, mod: str) -> str:
    # Name resolution for forward-reference string annotations ("TarFile" / "Price")
    # in pure-Python module interfaces: typecheck resolves string annotations as names
    # (class/alias/builtin).
    inner: str = const_inner(h)
    if len(inner) < 2:
        return "unknown"
    c0: str = inner[0]
    if c0 != chr(34) and c0 != chr(39):
        return "unknown"
    nm: str = decode_str_inner(inner[1:len(inner) - 1])
    if nm == "int":
        return IR_INT
    if nm == "bool":
        return IR_BOOL
    if nm == "str":
        return IR_STR
    if nm == "float":
        return IR_FLOAT
    if nm == "bytes":
        return "bytes"
    if nm == "u64":
        return "u64"
    if nm == "big":
        return "big"
    if nm == "None":
        return IR_NONE
    if nm == "list":
        return "list[unknown]"
    if nm == "dict":
        return "dict[unknown, unknown]"
    if nm == "tuple":
        return "tuple[unknown]"
    if nm == "set":
        return "set[unknown]"
    key: str = mod + "." + nm
    i: int = 0
    while i < len(imports_ctx.classes):
        if imports_ctx.classes[i] == key:
            cci_f: int = pymodcls_of_attr(imports_ctx, mod, nm)
            if cci_f >= 0:
                return imports_ctx.layouts[cci_f].ty
            return pymodcls_type(mod, nm)
        i += 1
    return "unknown"


def sorted_kind_ty(imports_ctx: PyImportContext, ty: str) -> int:
    # Element kind of a backend sorted call (2nd arg of pa_sorted_list):
    # int/bool=0, float=1, str=2, class/unknown/bytes/dict=3, big/tuple/list=4, u64=5;
    # -1 for non-list / unmodeled elements (caller fails closed).
    if ty_is_list_ty(ty) == 0:
        return -1
    et: str = imports_ctx.semantic.types.list_element(ty)
    if et == "":
        return -1
    if et == IR_INT or et == IR_BOOL:
        return 0
    if et == IR_FLOAT:
        return 1
    if et == IR_STR:
        return 2
    if et == "u64":
        return 5
    if (et == "big" or ty_is_tuple_ty(et) == 1 or ty_is_list_ty(et) == 1 or
            is_fixed_wide_ty(et)):
        return 4
    if ty_is_cls(imports_ctx, et) or pymodcls_is_ty(imports_ctx, et) or et in ("bytes", "pathlib.Path", "unknown") or ty_is_dict_ty(et):
        return 3
    return -1


def e_call_value(m: IrMod, f: IrFn, callee: int, ty: str, args: list[int]) -> int:
    v: int = e_call_ind(m, f, callee, ty, args)
    if ty == "unknown":
        rc_temp_push_unknown(m, f, v)
    elif is_heap(m.imports, ty) == 1:
        rc_temp_push(m, f, v)
    return v


def sorted_key_text(scope_ctx: PyImportContext, ty: str) -> str:
    # 3rd arg of pa_sorted_list = runtime compare descriptor string for the element
    # type. sort_desc rule: only sort_kind==4 (big/tuple/list) has a descriptor;
    # scalars/classes/unknown (kind 0/1/2/3/5/6) are "".
    et: str = scope_ctx.semantic.types.list_element(ty)
    if et == "big":
        return "b"
    if ty_is_tuple_ty(et) == 1 or ty_is_list_ty(et) == 1:
        td: str = ty_sort_desc(scope_ctx, et)
        if td == "":
            unsup("sorted on " + ty + " (element type descriptor)")
        return td
    return ""


def ty_sort_desc(scope_ctx: PyImportContext, t: str) -> str:
    # Single-type encoding of the pa_sorted_list descriptor: i/f/s scalars,
    # u = unsigned u64, b = big, l+sub = list/variadic tuple, t+arity+per-position =
    # fixed tuple, x = machine word (unknown/class/other). "" = budget exceeded.
    return ty_sort_desc_d(scope_ctx, t, 0)


# Remaining for-iterable source dispatch (enumerate/zip fast paths, range object, tuple targets).
def is_countable_ty(ty: str) -> int:
    # is_countable: the sequence fast path only accepts list/tuple/str/dict/set
    # (bytes/generator/range/file/deque materialize).
    if ty_is_list_ty(ty) == 1:
        return 1
    if ty_is_tuple_ty(ty) == 1:
        return 1
    if ty == IR_STR:
        return 1
    if ty_is_dict_ty(ty):
        return 1
    if len(ty) > 4 and ty.startswith("set["):
        return 1
    return 0


def count_elem_ty(scope_ctx: PyImportContext, ty: str) -> str:
    # ety for lower_for_enumerate/zip: str -> str; other containers take sub[0]
    # (list element / tuple homogeneous or dynamic / dict key / set element).
    if ty == IR_STR:
        return IR_STR
    if ty_is_list_ty(ty) == 1:
        e: str = scope_ctx.semantic.types.list_element(ty)
        if e == "":
            e = "unknown"
        return e
    if ty_is_tuple_ty(ty) == 1:
        return tuple_iter_elem_ty(scope_ctx, ty)
    if ty_is_dict_ty(ty):
        return scope_ctx.semantic.types.dict_key(ty)
    if len(ty) > 4 and ty.startswith("set["):
        return ty[4:len(ty) - 1]
    return "unknown"


def pair_target_ok(tg: Node) -> bool:
    # can_destructure(t, 2) || target is a single name (bind_iter_pair builds a tuple
    # of the two values then assigns).
    if is_name_expr(tg):
        return True
    if tg.kind == "SEQ" and tg.head == "Tuple" and len(tg.kids) == 2:
        i: int = 0
        while i < 2:
            k: Node = tg.kids[i]
            if not is_name_expr(k):
                return False
            i += 1
        return True
    return False


def call_no_keywords(n: Node) -> bool:
    # Fast path requires no keyword args.
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab.startswith("keyword "):
            return False
        ig += 1
    return True


def countable_call_src(m: IrMod, env: Env, n: Node) -> int:
    # Fast-path source check: single arg whose static type is a countable builtin container.
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        return 0
    return is_countable_ty(expr_type(m, env, args[0]))


def pair_tuple_kind(imports_ctx: PyImportContext, aty: str, bty: str) -> int:
    # list_kind(tuple[a, b]): one(x)=unknown->3/heap->1/else 0; same kind -> that
    # kind; different -> 2. build_seq_vregs merges 3 into 2.
    k1: int = 3
    if aty not in ("unknown", ""):
        if is_heap(imports_ctx, aty):
            k1 = 1
        else:
            k1 = 0
    k2: int = 3
    if bty not in ("unknown", ""):
        if is_heap(imports_ctx, bty):
            k2 = 1
        else:
            k2 = 0
    if k1 != k2:
        return 2
    return k1


def retain_pair_elem(m: IrMod, f: IrFn, v: int, ty: str) -> None:
    # retain_elem(v, kind!=0): retain by the value's static type (heap rc_inc,
    # unknown rc_inc_unknown, scalar no instrumentation).
    if is_heap(m.imports, ty):
        rc_inc(m, f, v)
        return
    if ty in ("unknown", ""):
        rc_inc_unknown(m, f, v)


def bind_iter_pair(m: IrMod, f: IrFn, env: Env, tg: Node, a: int, aty: str,
                   b: int, bty: str) -> None:
    # bind_iter_pair: a single-name target builds a tuple of the two values then
    # assigns; a two-name target assigns each directly (no tuple).
    if is_name_expr(tg):
        tt: str = "tuple[" + aty + ", " + bty + "]"
        kind: int = pair_tuple_kind(m.imports, aty, bty)
        if kind == 3:
            kind = 2
        vals: list[int] = [a, b]
        tys: list[str] = [aty, bty]
        fresh_vals: list[int] = []
        if kind != 0:
            i: int = 0
            while i < 2:
                v: int = vals[i]
                if fresh_take(f, v) == 1:
                    fresh_vals.append(v)
                else:
                    retain_pair_elem(m, f, v, tys[i])
                i += 1
        tup: int = e_tuple_new(m, f, vals, tt)
        rc_temp_push(m, f, tup)
        i = 0
        while i < len(fresh_vals):
            rc_temp_take(m, f, fresh_vals[i])
            i += 1
        gen_assign_to(m, f, env, tg, tup, tt)
        return
    kids: list[Node] = tg.kids
    gen_assign_to(m, f, env, kids[0], a, aty)
    gen_assign_to(m, f, env, kids[1], b, bty)


def gen_for_enumerate(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node,
                      call_n: Node) -> None:
    # Per-statement port of lower_for_enumerate: direct counted loop without
    # materializing [index, value] tuples; dict/set sources get length+version guards.
    if f.is_coro == 1:
        unsup("enumerate loop inside suspendable function")
    args: list[Node] = maybe_grp(call_n, "args:")
    sty: str = expr_type(m, env, args[0])
    ety: str = count_elem_ty(m.imports, sty)
    m.cur_line = n.line
    seq: int = gen_expr(m, f, env, args[0])
    n_slot: int = fn_slot_new(f, IR_INT)
    nv: int = e_len(m, f, seq)
    e_store_slot(m, f, n_slot, nv)
    idx: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, idx, e_const_int(m, f, 0))
    cp: int = -1
    if sty == IR_STR:
        cp = fn_slot_new(f, IR_INT)
        coff: int = fn_slot_new(f, IR_INT)
        e_slot_addr(m, f, cp)
        e_slot_addr(m, f, coff)
        e_store_slot(m, f, cp, e_const_int(m, f, -1))
        e_store_slot(m, f, coff, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "for.enum.cond")
    body: int = fn_new_block(f, "for.enum.body")
    incr: int = fn_new_block(f, "for.enum.incr")
    end: int = fn_new_block(f, "for.enum.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if og:
        orelse = fn_new_block(f, "for.enum.else")
    loop_mark: list[int] = rc_mark_emit(m, f)
    pushes_before: int = f.rc_pushes
    ver: int = -1
    if ty_is_dict_ty(sty):
        ver = fn_slot_new(f, IR_INT)
        dv: int = e_call_rt(m, f, "pa_dict_version", IR_INT, [seq])
        e_store_slot(m, f, ver, dv)
    e_jump(m, f, cond)
    fn_switch(f, cond)
    if ty_is_dict_ty(sty) or (len(sty) > 4 and sty.startswith("set[")):
        cur_n: int = e_len(m, f, seq)
        nv2: int = e_load_slot(m, f, n_slot, IR_INT)
        ne: int = e_cmp(m, f, "ne", cur_n, nv2)
        changed: int = fn_new_block(f, "for.iter.changed")
        okb: int = fn_new_block(f, "for.iter.ok")
        e_branch(m, f, ne, changed, okb)
        fn_switch(f, changed)
        if ty_is_dict_ty(sty):
            e_raise_runtime(m, f, "dictionary changed size during iteration")
        else:
            e_raise_runtime(m, f, "Set changed size during iteration")
        fn_switch(f, okb)
        if ty_is_dict_ty(sty):
            curv: int = e_call_rt(m, f, "pa_dict_version", IR_INT, [seq])
            oldv: int = e_load_slot(m, f, ver, IR_INT)
            ve: int = e_cmp(m, f, "ne", curv, oldv)
            kch: int = fn_new_block(f, "for.iter.keys")
            kok: int = fn_new_block(f, "for.iter.keys_ok")
            e_branch(m, f, ve, kch, kok)
            fn_switch(f, kch)
            e_raise_runtime(m, f, "dictionary keys changed during iteration")
            fn_switch(f, kok)
    cv: int = e_load_slot(m, f, idx, IR_INT)
    nv3: int = e_load_slot(m, f, n_slot, IR_INT)
    cc: int = e_cmp(m, f, "lt", cv, nv3)
    e_branch(m, f, cc, body, orelse)
    fn_switch(f, body)
    rc_cleanup(m, f, loop_mark[0])
    iv: int = e_load_slot(m, f, idx, IR_INT)
    ev: int = -1
    if ty_is_dict_ty(sty) or (len(sty) > 4 and sty.startswith("set[")):
        ev = e_call_rt(m, f, "pa_dict_key_at", ety, [seq, iv])
    elif sty == IR_STR:
        curp: int = e_slot_addr(m, f, cp)
        ev = e_call_rt(m, f, "pa_str_char_at_cursor", IR_STR, [seq, iv, curp])
        rc_temp_push_borrowed(m, f, ev)
    elif ty_is_tuple_ty(sty) == 1 and ety == "unknown":
        ev = tuple_dynamic_get(m, f, seq, iv, sty)
    else:
        ev = e_index_get(m, f, seq, iv, ety)
    bind_iter_pair(m, f, env, tg, iv, IR_INT, ev, ety)
    for_target_set_env(m, f, env, tg, "tuple[" + IR_INT + ", " + ety + "]", 0)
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
    iv2: int = e_load_slot(m, f, idx, IR_INT)
    one: int = e_const_int(m, f, 1)
    iv3: int = e_bin(m, f, "add", iv2, one)
    e_store_slot(m, f, idx, iv3)
    e_jump(m, f, cond)
    fn_switch(f, orelse)
    if og:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)
    rc_cleanup(m, f, loop_mark[0])
    if f.rc_pushes == pushes_before:
        rc_mark_erase(f, loop_mark)


def zip_guard(m: IrMod, f: IrFn, sty: str, val: int, entry_slot: int,
              ver_slot: int) -> None:
    # Nested guard of lower_for_zip: compare length first (changed size), then version
    # for dict (keys changed); block names repeat on both sources.
    changed: int = fn_new_block(f, "for.zip.changed")
    after_size: int = fn_new_block(f, "for.zip.after_size")
    cur: int = e_len(m, f, val)
    old: int = e_load_slot(m, f, entry_slot, IR_INT)
    ne: int = e_cmp(m, f, "ne", cur, old)
    e_branch(m, f, ne, changed, after_size)
    fn_switch(f, changed)
    if ty_is_dict_ty(sty):
        e_raise_runtime(m, f, "dictionary changed size during iteration")
    else:
        e_raise_runtime(m, f, "Set changed size during iteration")
    fn_switch(f, after_size)
    if ty_is_dict_ty(sty) and ver_slot >= 0:
        curv: int = e_call_rt(m, f, "pa_dict_version", IR_INT, [val])
        oldv: int = e_load_slot(m, f, ver_slot, IR_INT)
        ve: int = e_cmp(m, f, "ne", curv, oldv)
        kch: int = fn_new_block(f, "for.zip.keys_changed")
        kok: int = fn_new_block(f, "for.zip.keys_ok")
        e_branch(m, f, ve, kch, kok)
        fn_switch(f, kch)
        e_raise_runtime(m, f, "dictionary keys changed during iteration")
        fn_switch(f, kok)


def gen_for_zip(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node,
                call_n: Node) -> None:
    # Per-statement port of lower_for_zip: two cursors + min(len) bound; dict/set
    # sources get "a then b" iteration guards (b untouched when a is exhausted).
    if f.is_coro == 1:
        unsup("zip loop inside suspendable function")
    args: list[Node] = maybe_grp(call_n, "args:")
    aty_s: str = expr_type(m, env, args[0])
    bty_s: str = expr_type(m, env, args[1])
    ea: str = count_elem_ty(m.imports, aty_s)
    eb: str = count_elem_ty(m.imports, bty_s)
    m.cur_line = n.line
    a: int = gen_expr(m, f, env, args[0])
    b: int = gen_expr(m, f, env, args[1])
    la: int = e_len(m, f, a)
    lb: int = e_len(m, f, b)
    n_slot: int = fn_slot_new(f, IR_INT)
    na_slot: int = fn_slot_new(f, IR_INT)
    nb_slot: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, na_slot, la)
    e_store_slot(m, f, nb_slot, lb)
    va: int = -1
    vb: int = -1
    if ty_is_dict_ty(aty_s):
        va = fn_slot_new(f, IR_INT)
        dva: int = e_call_rt(m, f, "pa_dict_version", IR_INT, [a])
        e_store_slot(m, f, va, dva)
    if ty_is_dict_ty(bty_s):
        vb = fn_slot_new(f, IR_INT)
        dvb: int = e_call_rt(m, f, "pa_dict_version", IR_INT, [b])
        e_store_slot(m, f, vb, dvb)
    pick_a: int = fn_new_block(f, "for.zip.a")
    pick_b: int = fn_new_block(f, "for.zip.b")
    after: int = fn_new_block(f, "for.zip.min")
    lt: int = e_cmp(m, f, "lt", la, lb)
    e_branch(m, f, lt, pick_a, pick_b)
    fn_switch(f, pick_a)
    e_store_slot(m, f, n_slot, la)
    e_jump(m, f, after)
    fn_switch(f, pick_b)
    e_store_slot(m, f, n_slot, lb)
    e_jump(m, f, after)
    fn_switch(f, after)
    idx: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, idx, e_const_int(m, f, 0))
    acur: int = -1
    bcur: int = -1
    if aty_s == IR_STR:
        acur = fn_slot_new(f, IR_INT)
        acoff: int = fn_slot_new(f, IR_INT)
        e_slot_addr(m, f, acur)
        e_slot_addr(m, f, acoff)
        e_store_slot(m, f, acur, e_const_int(m, f, -1))
        e_store_slot(m, f, acoff, e_const_int(m, f, 0))
    if bty_s == IR_STR:
        bcur = fn_slot_new(f, IR_INT)
        bcoff: int = fn_slot_new(f, IR_INT)
        e_slot_addr(m, f, bcur)
        e_slot_addr(m, f, bcoff)
        e_store_slot(m, f, bcur, e_const_int(m, f, -1))
        e_store_slot(m, f, bcoff, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "for.zip.cond")
    body: int = fn_new_block(f, "for.zip.body")
    incr: int = fn_new_block(f, "for.zip.incr")
    end: int = fn_new_block(f, "for.zip.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if og:
        orelse = fn_new_block(f, "for.zip.else")
    loop_mark: list[int] = rc_mark_emit(m, f)
    pushes_before: int = f.rc_pushes
    e_jump(m, f, cond)
    fn_switch(f, cond)
    if (ty_is_dict_ty(aty_s) or (len(aty_s) > 4 and aty_s.startswith("set["))
            or ty_is_dict_ty(bty_s) or (len(bty_s) > 4 and bty_s.startswith("set["))):
        if ty_is_dict_ty(aty_s) or (len(aty_s) > 4 and aty_s.startswith("set[")):
            zip_guard(m, f, aty_s, a, na_slot, va)
            next_ab: int = fn_new_block(f, "for.zip.chk_b")
            iv_a: int = e_load_slot(m, f, idx, IR_INT)
            na_v: int = e_load_slot(m, f, na_slot, IR_INT)
            c1: int = e_cmp(m, f, "lt", iv_a, na_v)
            e_branch(m, f, c1, next_ab, orelse)
            fn_switch(f, next_ab)
        if ty_is_dict_ty(bty_s) or (len(bty_s) > 4 and bty_s.startswith("set[")):
            zip_guard(m, f, bty_s, b, nb_slot, vb)
            body_ab: int = fn_new_block(f, "for.zip.chk_ok")
            iv_b: int = e_load_slot(m, f, idx, IR_INT)
            nb_v: int = e_load_slot(m, f, nb_slot, IR_INT)
            c2: int = e_cmp(m, f, "lt", iv_b, nb_v)
            e_branch(m, f, c2, body_ab, orelse)
            fn_switch(f, body_ab)
    iv0: int = e_load_slot(m, f, idx, IR_INT)
    n_v: int = e_load_slot(m, f, n_slot, IR_INT)
    cc: int = e_cmp(m, f, "lt", iv0, n_v)
    e_branch(m, f, cc, body, orelse)
    fn_switch(f, body)
    rc_cleanup(m, f, loop_mark[0])
    iv: int = e_load_slot(m, f, idx, IR_INT)
    eva: int = -1
    if ty_is_dict_ty(aty_s) or (len(aty_s) > 4 and aty_s.startswith("set[")):
        eva = e_call_rt(m, f, "pa_dict_key_at", ea, [a, iv])
    elif aty_s == IR_STR:
        acurp: int = e_slot_addr(m, f, acur)
        eva = e_call_rt(m, f, "pa_str_char_at_cursor", IR_STR, [a, iv, acurp])
        rc_temp_push_borrowed(m, f, eva)
    elif ty_is_tuple_ty(aty_s) == 1 and ea == "unknown":
        eva = tuple_dynamic_get(m, f, a, iv, aty_s)
    else:
        eva = e_index_get(m, f, a, iv, ea)
    evb: int = -1
    if ty_is_dict_ty(bty_s) or (len(bty_s) > 4 and bty_s.startswith("set[")):
        evb = e_call_rt(m, f, "pa_dict_key_at", eb, [b, iv])
    elif bty_s == IR_STR:
        bcurp: int = e_slot_addr(m, f, bcur)
        evb = e_call_rt(m, f, "pa_str_char_at_cursor", IR_STR, [b, iv, bcurp])
        rc_temp_push_borrowed(m, f, evb)
    elif ty_is_tuple_ty(bty_s) == 1 and eb == "unknown":
        evb = tuple_dynamic_get(m, f, b, iv, bty_s)
    else:
        evb = e_index_get(m, f, b, iv, eb)
    bind_iter_pair(m, f, env, tg, eva, ea, evb, eb)
    for_target_set_env(m, f, env, tg, "tuple[" + ea + ", " + eb + "]", 0)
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
    iv2: int = e_load_slot(m, f, idx, IR_INT)
    one: int = e_const_int(m, f, 1)
    iv3: int = e_bin(m, f, "add", iv2, one)
    e_store_slot(m, f, idx, iv3)
    e_jump(m, f, cond)
    fn_switch(f, orelse)
    if og:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)
    rc_cleanup(m, f, loop_mark[0])
    if f.rc_pushes == pushes_before:
        rc_mark_erase(f, loop_mark)


def gen_for_range_dyn(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node,
                      start: int, stop: int, step: int) -> None:
    # lower_for_range_core(dyn_step=true): direction decided at runtime (one extra
    # branch in the loop); step 0 raises ValueError at range() evaluation. Upper
    # bound/step go in slots in coroutine frames.
    ctr: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, ctr, start)
    stop_slot: int = coro_stop_slot(m, f, stop)
    step_slot: int = -1
    if f.is_coro == 1:
        step_slot = fn_slot_new(f, IR_INT)
        e_store_slot(m, f, step_slot, step)
    sv0: int = step
    if step_slot >= 0:
        sv0 = e_load_slot(m, f, step_slot, IR_INT)
    zc: int = e_cmp(m, f, "eq", sv0, e_const_int(m, f, 0))
    zero_b: int = fn_new_block(f, "range.step.zero")
    ok_b: int = fn_new_block(f, "range.step.ok")
    e_branch(m, f, zc, zero_b, ok_b)
    fn_switch(f, zero_b)
    tv: int = e_const_str(m, f, intern_str(m, "ValueError"))
    mv: int = e_const_str(m, f, intern_str(m, "range() arg 3 must not be zero"))
    e_call_rt_void(m, f, "pa_raise", [tv, mv])
    e_jump(m, f, ok_b)
    fn_switch(f, ok_b)
    cond: int = fn_new_block(f, "for.cond")
    body: int = fn_new_block(f, "for.body")
    incr: int = fn_new_block(f, "for.incr")
    end: int = fn_new_block(f, "for.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if og:
        orelse = fn_new_block(f, "for.else")
    loop_mark: list[int] = coro_loop_mark_emit(m, f)
    pushes_before: int = f.rc_pushes
    e_jump(m, f, cond)
    fn_switch(f, cond)
    cv: int = e_load_slot(m, f, ctr, IR_INT)
    stop_v: int = coro_stop_load(m, f, stop, stop_slot)
    sv: int = step
    if step_slot >= 0:
        sv = e_load_slot(m, f, step_slot, IR_INT)
    sp: int = e_cmp(m, f, "gt", sv, e_const_int(m, f, 0))
    cpos: int = fn_new_block(f, "for.cond.lt")
    cneg: int = fn_new_block(f, "for.cond.gt")
    e_branch(m, f, sp, cpos, cneg)
    fn_switch(f, cpos)
    cc1: int = e_cmp(m, f, "lt", cv, stop_v)
    e_branch(m, f, cc1, body, orelse)
    fn_switch(f, cneg)
    cc2: int = e_cmp(m, f, "gt", cv, stop_v)
    e_branch(m, f, cc2, body, orelse)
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
    stv: int = step
    if step_slot >= 0:
        stv = e_load_slot(m, f, step_slot, IR_INT)
    iv3: int = e_bin(m, f, "add", iv2, stv)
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
    coro_loop_done(m, f, loop_mark, pushes_before)

def gen_for_range_obj(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node,
                      iter_n: Node) -> None:
    # lower_for_range_obj: read bounds from the range object and yield one by one without materializing.
    if not is_name_expr(tg):
        unsup("for-loop variable must be a name for range()")
    m.cur_line = n.line
    r: int = gen_expr(m, f, env, iter_n)
    start: int = e_call_rt(m, f, "pa_range_first", IR_INT, [r])
    stop: int = e_call_rt(m, f, "pa_range_stop", IR_INT, [r])
    step: int = e_call_rt(m, f, "pa_range_step", IR_INT, [r])
    gen_for_range_dyn(m, f, env, n, tg, start, stop, step)


def for_pair_fast(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node,
                  iter_n: Node) -> bool:
    # enumerate/zip fast-path dispatch for a for source (the first two special cases
    # of lower_for_seq). Returns 1 = lowered.
    if iter_n.kind != "CALL":
        return False
    if not pair_target_ok(tg):
        return False
    if not call_no_keywords(iter_n):
        return False
    fk: list[Node] = grp(iter_n, "func:")
    if len(fk) != 1 or fk[0].kind != "LEAF":
        return False
    hd: str = fk[0].head
    if hd == "Name(enumerate)" and fn_find(m, "enumerate") <= 0:
        if countable_call_src(m, env, iter_n) == 1:
            gen_for_enumerate(m, f, env, n, tg, iter_n)
            return True
        return False
    if hd == "Name(zip)" and fn_find(m, "zip") <= 0:
        za: list[Node] = maybe_grp(iter_n, "args:")
        if len(za) == 2:
            if (is_countable_ty(expr_type(m, env, za[0])) == 1
                    and is_countable_ty(expr_type(m, env, za[1])) == 1):
                gen_for_zip(m, f, env, n, tg, iter_n)
                return True
    return False
