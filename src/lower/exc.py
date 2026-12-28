# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

# Zero-cost try eligibility: exclude suspendable functions; exclude tries with
# early exits across finally protection, with statements, rich exception raises,
# or multi-arg/star raises.
def zc_raise_rich(m: IrMod, env: Env, ex: Node) -> bool:
    # Rich exceptions (with fields/methods) have no _Unwind path; unbound names at
    # scan time are treated as non-rich.
    if is_name_expr(ex):
        if env.find(head_args(ex.head)) < 0:
            return False
    ty: str = expr_type(m, env, ex)
    rci: int = cls_find(m.imports, ty)
    if rci >= 0 and m.imports.registry.items[rci].is_exc == 1 and m.imports.registry.items[rci].rich == 1:
        return True
    return False


def zc_bad_list(m: IrMod, env: Env, stmts: list[Node], pf: int) -> int:
    i: int = 0
    while i < len(stmts):
        if zc_bad_one(m, env, stmts[i], pf) == 1:
            return 1
        i += 1
    return 0


def zc_bad_one(m: IrMod, env: Env, n: Node, pf: int) -> int:
    k: str = n.kind
    if k == "WITH":
        # with uses setjmp for __exit__; exclude from zero-cost unwinding.
        return 1
    if k == "BIN" and n.head == "Return":
        # Early exit leaving finally protection would misplace inline finally outside LSDA.
        return pf
    if k == "LEAF" and (n.head == "Break" or n.head == "Continue"):
        return pf
    if k == "BIN" and n.head == "Raise":
        if len(n.kids) >= 1:
            if zc_raise_rich(m, env, n.kids[0]):
                return 1
        if len(n.kids) >= 1 and n.kids[0].kind == "CALL":
            args: list[Node] = maybe_grp(n.kids[0], "args:")
            if len(args) > 1:
                return 1
            for item in args:
                aj: Node = item
                if aj.kind == "BIN" and aj.head[0:7] == "Starred":
                    return 1
                if aj.kind == "LEAF" and aj.head[0:8] == "Starred(":
                    return 1
    if k == "TRY":
        # A try's own finally body is excluded from scan (controlled by try_is_zero_cost).
        if zc_bad_list(m, env, grp(n, "body:"), pf) == 1:
            return 1
        j2: int = 0
        while j2 < len(n.groups):
            lab: str = n.groups[j2].label
            if lab.startswith("except ") or lab == "finally:":
                if zc_bad_list(m, env, n.groups[j2].kids, pf) == 1:
                    return 1
            j2 += 1
        return zc_bad_list(m, env, n.elsebody, pf)
    if k == "IF":
        j3: int = 0
        while j3 < len(n.groups):
            if n.groups[j3].label != "branch(test):":
                if zc_bad_list(m, env, n.groups[j3].kids, pf) == 1:
                    return 1
            j3 += 1
        return 0
    if k in ("WHILE", "FOR"):
        if zc_bad_list(m, env, maybe_grp(n, "body:"), pf) == 1:
            return 1
        return zc_bad_list(m, env, maybe_grp(n, "orelse:"), pf)
    if k == "MATCH":
        j4: int = 0
        while j4 < len(n.groups):
            if zc_bad_list(m, env, n.groups[j4].kids, pf) == 1:
                return 1
            j4 += 1
        return 0
    if k == "CLASSDEF":
        return zc_bad_list(m, env, maybe_grp(n, "body:"), pf)
    return 0


def try_is_zero_cost(m: IrMod, env: Env, n: Node, pf: int) -> int:
    # pf: whether this try is lexically inside a finally-protected region.
    if not m.options.target.zero_cost_eh:
        return 0
    if zc_bad_list(m, env, grp(n, "body:"), pf) == 1:
        return 0
    i: int = 0
    while i < len(n.groups):
        lab: str = n.groups[i].label
        if lab.startswith("except "):
            if zc_bad_list(m, env, n.groups[i].kids, pf) == 1:
                return 0
        i += 1
    if pf == 1:
        if zc_bad_list(m, env, n.elsebody, pf) == 1:
            return 0
    return 1


# An except-as target may be the only binding of a captured name. Allocate
# it in the owner before compiling the child, not in a handler-only shadow.
def captured_handlers(imports_ctx: PyImportContext, body: list[Node], names: list[str], env: Env, refs: list[str]) -> None:
    for st in body:
        if st.kind == "FUNCDEF" or st.kind == "CLASSDEF":
            continue
        hi: int = 0
        for group in st.groups:
            lab: str = group.label
            if lab.startswith("except "):
                nm: str = strip_sp_l(lab[7:len(lab) - 1])
                if nm != "" and idx_in_list(nm, refs) >= 0 and idx_in_list(nm, names) < 0:
                    if env.find(nm) < 0 and idx_in_list(nm, env.declared_globals) < 0:
                        names.append(nm)
                        env.set(nm, exc_handler_bind_ty(imports_ctx, st.exc_types[hi]))
                hi += 1
            captured_handlers(imports_ctx, group.kids, names, env, refs)
        captured_handlers(imports_ctx, st.elsebody, names, env, refs)


def hoist_handler_cells(m: IrMod, body: list[Node], names: list[str], env: Env) -> None:
    children: list[Node] = []
    child_defs(body, children)
    refs: list[str] = []
    for child in children:
        refs.extend(child_free_names(m, child))
    if refs:
        captured_handlers(m.imports, body, names, env, refs)


def exc_shadow_clear(m: IrMod, f: IrFn, s: int) -> None:
    # Cleanup must also work after an explicit del inside the handler.
    for entry in f.cells:
        if entry.slot == s:
            cell: int = e_load_slot(m, f, s, f.slot_ty[s])
            clear: int = fn_new_block(f, "except.cell.clear")
            done: int = fn_new_block(f, "except.cell.done")
            e_branch(m, f, e_len(m, f, cell), clear, done)
            fn_switch(f, clear)
            e_call_rt_void(m, f, "pa_list_del_index", [cell, e_const_int(m, f, 0)])
            e_jump(m, f, done)
            fn_switch(f, done)
            return
    # Clear except-as shadow slot with const 0 so it marks slot_unknown and releases via registry.
    f.ownership.mark_dynamic(s)
    z: int = e_const_int(m, f, 0)
    old: int = e_load_slot(m, f, s, f.slot_ty[s])
    local_clear(m, f, s, z)
    rc_dec_unknown(m, f, old)


def exc_collect_handlers(m: IrMod, n: Node, hnames: list[str],
                         hbodies: list[list[Node]], htypes: list[Node]) -> None:
    gi: int = 0
    while gi < len(n.groups):
        lab: str = n.groups[gi].label
        if lab.startswith("except "):
            hnames.append(strip_sp_l(lab[7:len(lab) - 1]))
            hbodies.append(n.groups[gi].kids)
        gi += 1
    gi = 0
    while gi < len(hnames):
        if gi < len(n.exc_types):
            htypes.append(n.exc_types[gi])
        else:
            htypes.append(Node())
        gi += 1


def gen_try(m: IrMod, f: IrFn, env: Env, n: Node, inside_fin: int = 0) -> None:
    # try/except/else/finally lowers as outer try/finally wrapping inner try/except/else.
    has_fin: int = has_group(n, "finally:")
    pf: int = 0
    if has_fin == 1 or f.under_fin > 0:
        pf = 1
    protect: int = 0
    if inside_fin == 0 and has_fin == 1:
        protect = 1
    hnames: list[str] = []
    hbodies: list[list[Node]] = []
    htypes: list[Node] = []
    exc_collect_handlers(m, n, hnames, hbodies, htypes)
    if protect == 0 and len(hnames) == 0:
        f.under_fin += pf
        gen_stmts(m, f, env, grp(n, "body:"))
        gen_stmts(m, f, env, n.elsebody)
        f.under_fin -= pf
        return
    zc: int = 0
    if f.is_coro == 0:
        zc = try_is_zero_cost(m, env, n, pf)
    if zc == 1:
        gen_try_zc(m, f, env, n, protect, pf)
        return
    # Local setjmp fallback may nest inside table-driven regions; raise targets nearest handler.
    depth: int = f.zc_depth
    f.zc_depth = 0
    if protect == 1:
        gen_finally(m, f, env, n)
        f.zc_depth = depth
        return
    gen_try_legacy(m, f, env, n, hnames, hbodies, htypes, pf)
    f.zc_depth = depth


def gen_try_legacy(m: IrMod, f: IrFn, env: Env, n: Node, hnames: list[str],
                   hbodies: list[list[Node]], htypes: list[Node],
                   pf: int) -> None:
    hs: int = e_push_handler(m, f)
    sj: int = e_setjmp_handler(m, f, hs)
    body_b: int = fn_new_block(f, "try.body")
    land: int = fn_new_block(f, "try.land")
    end: int = fn_new_block(f, "try.end")
    else_b: int = end
    if len(n.elsebody) > 0:
        else_b = fn_new_block(f, "try.else")
    e_branch(m, f, sj, land, body_b)
    fn_switch(f, body_b)
    clean_push(f, "handler", hs, [])
    f.under_fin += pf
    gen_stmts(m, f, env, grp(n, "body:"))
    f.under_fin -= pf
    clean_pop(f)
    if not fn_term(f):
        e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs, IR_INT)])
        e_jump(m, f, else_b)
    fn_switch(f, land)
    e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs, IR_INT)])
    gen_except_dispatch(m, f, env, n, end, else_b, hnames, hbodies, htypes, pf)


def gen_exceptional_finally(m: IrMod, f: IrFn, env: Env,
                            fin: list[Node]) -> None:
    # Establish active exception instead of shared pending slot so finally can enter nested try/except.
    ev: int = e_call_rt(m, f, "pa_exc_accept", IR_STR, [])
    rc_dec(m, f, ev)
    clean_push(f, "done", -1, [])
    gen_stmts(m, f, env, fin)
    clean_pop(f)
    if not fn_term(f):
        e_call_rt_void(m, f, "pa_reraise", [])


def gen_except_dispatch(m: IrMod, f: IrFn, env: Env, n: Node, end: int,
                        else_b: int, hnames: list[str],
                        hbodies: list[list[Node]], htypes: list[Node],
                        pf: int) -> None:
    hb_blocks: list[int] = []
    bare: bool = False
    hi: int = 0
    while hi < len(hnames):
        hb: int = fn_new_block(f, "except.body")
        hb_blocks.append(hb)
        if bare:
            hi += 1
            continue
        if htypes[hi].kind != "":
            mres: int = gen_exc_match(m, f, htypes[hi])
            nxt: int = fn_new_block(f, "except.next")
            e_branch(m, f, mres, hb, nxt)
            fn_switch(f, nxt)
        else:
            bare = True
            e_jump(m, f, hb)
        hi += 1
    if not bare:
        # Next outer handler may not be table-driven; runtime picks unwind mode by handler depth.
        e_call_rt_void(m, f, "pa_exc_reraise", [])
        end_unreachable(f)
    hi = 0
    while hi < len(hb_blocks):
        fn_switch(f, hb_blocks[hi])
        bty0: str = exc_handler_bind_ty(m.imports, htypes[hi])
        shadow: int = -1
        cell_pos: int = closure_index(hnames[hi], f.cells)
        if hnames[hi] != "":
            ev: int = 0
            if bty0 != IR_EXC:
                ev = e_call_rt(m, f, "pa_exc_accept_instance", bty0, [])
            else:
                ev = e_call_rt(m, f, "pa_exc_accept_value", IR_EXC, [])
            if cell_pos >= 0:
                cell_ty: str = f.cells[cell_pos].ty
                flat: bool = False
                if bty0 == IR_EXC and is_exc_value_ty(m.imports, cell_ty):
                    flat = True
                if cell_ty != bty0 and cell_ty != "unknown" and not flat:
                    unsup("incompatible captured exception target " + hnames[hi])
                shadow = f.cells[cell_pos].slot
                cell_write(m, f, cell_pos, ev, bty0)
            else:
                shadow = fn_slot_new(f, bty0)
                store_exc_slot(m, f, shadow, ev, bty0)
            rc_dec(m, f, ev)
        else:
            # Set active exception for bare re-raise without constructing a value for unbound except.
            ev2: int = e_call_rt(m, f, "pa_exc_accept", IR_STR, [])
            rc_dec(m, f, ev2)
        saved_t: str = ""
        has_saved: bool = False
        hide_slot: int = -1
        keep_local: bool = False
        if shadow >= 0 and cell_pos < 0:
            # Temporarily rename any shadowed outer local slot while emitting the handler body
            # so reads/writes target the fresh except-as shadow slot, then restore afterward.
            prev_slot: int = fn_slot_find(f, hnames[hi])
            # except E as x replaces x, and leaves it unbound on every exit.
            # The shadow owns the exception; discard the prior local once on
            # entry, without treating a previously absent value as a read.
            if f.idx != 0:
                if prev_slot >= 0:
                    clear_target_name(m, f, hnames[hi], 0)
                elif idx_in_list(hnames[hi], env.declared_globals) < 0:
                    # Reuse the cleared shadow for reads after the handler.
                    keep_local = True
            if prev_slot >= 0:
                hide_slot = prev_slot
                f.slot_names[prev_slot] = hnames[hi] + "$shadowed"
            vi0: int = env.find(hnames[hi])
            if vi0 >= 0:
                saved_t = env.tys[vi0]
                has_saved = True
            env.set(hnames[hi], bty0)
            f.slot_names[shadow] = hnames[hi]
        clean_push(f, "done", shadow, [])
        # Handler slot owns its reference; clear it before propagating. Push after Accept,
        # so landing still pairs with ExcDone.
        depth: int = f.zc_depth
        hs: int = -1
        if shadow >= 0:
            hs = e_push_handler(m, f)
            guard_land: int = fn_new_block(f, "except.cleanup")
            bound: int = fn_new_block(f, "except.bound")
            sj2: int = e_setjmp_handler(m, f, hs)
            e_branch(m, f, sj2, guard_land, bound)
            fn_switch(f, guard_land)
            e_call_rt_void(m, f, "pa_handler_leave",
                           [e_load_slot(m, f, hs, IR_INT)])
            exc_shadow_clear(m, f, shadow)
            e_call_rt_void(m, f, "pa_exc_done", [])
            e_call_rt_void(m, f, "pa_exc_reraise", [])
            fn_switch(f, bound)
            clean_push(f, "handler", hs, [])
            f.zc_depth = 0
        f.under_fin += pf
        gen_stmts(m, f, env, hbodies[hi])
        f.under_fin -= pf
        if shadow >= 0:
            f.zc_depth = depth
            clean_pop(f)
            if cell_pos >= 0:
                env.set(hnames[hi], f.cells[cell_pos].ty)
            elif keep_local:
                env.set(hnames[hi], bty0)
            elif has_saved:
                env.set(hnames[hi], saved_t)
            else:
                vi2: int = env.find(hnames[hi])
                if vi2 >= 0:
                    env.drop_at(vi2)
            if not keep_local and cell_pos < 0:
                f.slot_names[shadow] = ""
            if hide_slot >= 0:
                f.slot_names[hide_slot] = hnames[hi]
            if not fn_term(f):
                e_call_rt_void(m, f, "pa_handler_leave",
                               [e_load_slot(m, f, hs, IR_INT)])
                exc_shadow_clear(m, f, shadow)
        clean_pop(f)
        if not fn_term(f):
            e_call_rt_void(m, f, "pa_exc_done", [])
            e_jump(m, f, end)
        hi += 1
    if else_b != end:
        fn_switch(f, else_b)
        f.under_fin += pf
        gen_stmts(m, f, env, n.elsebody)
        f.under_fin -= pf
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)


def gen_finally(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # Non-suspendable functions inline two copies of finalbody; suspendable functions
    # share a state machine using a frame slot for the pending re-raise flag.
    fin: list[Node] = maybe_grp(n, "finally:")
    hs: int = e_push_handler(m, f)
    sj: int = e_setjmp_handler(m, f, hs)
    if f.is_coro == 0:
        body_b: int = fn_new_block(f, "finally.body")
        land: int = fn_new_block(f, "finally.land")
        end: int = fn_new_block(f, "finally.end")
        e_branch(m, f, sj, land, body_b)
        fn_switch(f, body_b)
        clean_push(f, "finally", hs, fin)
        gen_try(m, f, env, n, 1)
        clean_pop(f)
        if not fn_term(f):
            e_call_rt_void(m, f, "pa_handler_leave",
                           [e_load_slot(m, f, hs, IR_INT)])
            gen_stmts(m, f, env, fin)
            e_jump(m, f, end)
        fn_switch(f, land)
        e_call_rt_void(m, f, "pa_handler_leave",
                       [e_load_slot(m, f, hs, IR_INT)])
        # Establish active exception so cleanup code can re-enter try/except safely.
        ev0: int = e_call_rt(m, f, "pa_exc_accept", IR_STR, [])
        rc_dec(m, f, ev0)
        clean_push(f, "done", -1, [])
        gen_stmts(m, f, env, fin)
        clean_pop(f)
        if not fn_term(f):
            e_call_rt_void(m, f, "pa_reraise", [])
            end_unreachable(f)
        fn_switch(f, end)
        return
    pend: int = fn_slot_new(f, IR_INT)
    body_b2: int = fn_new_block(f, "finally.body")
    land2: int = fn_new_block(f, "finally.land")
    fin_b: int = fn_new_block(f, "finally.fin")
    end2: int = fn_new_block(f, "finally.end")
    e_branch(m, f, sj, land2, body_b2)
    fn_switch(f, body_b2)
    clean_push(f, "finally", hs, fin)
    gen_try(m, f, env, n, 1)
    clean_pop(f)
    if not fn_term(f):
        e_call_rt_void(m, f, "pa_handler_leave",
                       [e_load_slot(m, f, hs, IR_INT)])
        e_store_slot(m, f, pend, e_const_int(m, f, 0))
        e_jump(m, f, fin_b)
    fn_switch(f, land2)
    e_call_rt_void(m, f, "pa_handler_leave",
                   [e_load_slot(m, f, hs, IR_INT)])
    ev1: int = e_call_rt(m, f, "pa_exc_accept", IR_STR, [])
    rc_dec(m, f, ev1)
    e_store_slot(m, f, pend, e_const_int(m, f, 1))
    e_jump(m, f, fin_b)
    fn_switch(f, fin_b)
    clean_push(f, "done", -1, [])
    f.cleanups[-1].pending_slot = pend
    gen_stmts(m, f, env, fin)
    clean_pop(f)
    if not fn_term(f):
        rethrow: int = fn_new_block(f, "finally.rethrow")
        pv: int = e_load_slot(m, f, pend, IR_INT)
        e_branch(m, f, pv, rethrow, end2)
        fn_switch(f, rethrow)
        e_call_rt_void(m, f, "pa_reraise", [])
    fn_switch(f, end2)


def gen_try_zc(m: IrMod, f: IrFn, env: Env, n: Node, has_fin: int,
               pf: int) -> None:
    # Any zero-cost try sets has_handlers to match hazard gates for slot/loop/ifconv passes.
    f.has_handlers = 1
    hnames: list[str] = []
    hbodies: list[list[Node]] = []
    htypes: list[Node] = []
    exc_collect_handlers(m, n, hnames, hbodies, htypes)
    else_block: int = -1
    if has_fin == 0 and len(n.elsebody) > 0:
        else_block = fn_new_block(f, "try.else")
    fin_block: int = -1
    if has_fin == 1:
        fin_block = fn_new_block(f, "try.finally")
    body_b: int = fn_new_block(f, "try.body")
    mark: int = e_call_rt(m, f, "pa_rc_mark", IR_INT, [])
    mark_slot: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, mark_slot, mark)
    try_entry: int = f.cur
    e_jump(m, f, body_b)
    fn_switch(f, body_b)
    builder_emit(m, f, rec_simple("eh.begin"))
    clean_push(f, "zc", mark_slot, [])
    f.zc_depth += 1
    if has_fin == 1:
        gen_try(m, f, env, n, 1)
    else:
        f.under_fin += pf
        gen_stmts(m, f, env, grp(n, "body:"))
        f.under_fin -= pf
    f.zc_depth -= 1
    clean_pop(f)
    body_end: int = fn_new_block(f, "try.body.end")
    land: int = fn_new_block(f, "try.land")
    f.blocks[try_entry].local_land = land
    end: int = fn_new_block(f, "try.end")
    if not fn_term(f):
        e_jump(m, f, body_end)
    fn_switch(f, body_end)
    builder_emit(m, f, rec_simple("eh.end"))
    mv: int = e_load_slot(m, f, mark_slot, IR_INT)
    rc_cleanup(m, f, mv)
    tgt: int = end
    if has_fin == 1:
        tgt = fin_block
    elif else_block >= 0:
        tgt = else_block
    e_jump(m, f, tgt)
    # Landing pad receives the unwind wrapper pointer in %rax (recovered by pa_eh_land).
    fn_switch(f, land)
    builder_emit(m, f, rec_simple("eh.landing.pad"))
    e_call_rt_void(m, f, "pa_eh_land", [])
    e_call_rt_void(m, f, "pa_eh_leave", [])
    mv2: int = e_load_slot(m, f, mark_slot, IR_INT)
    rc_cleanup(m, f, mv2)
    if has_fin == 0:
        gen_except_dispatch(m, f, env, n, end,
                            else_block if else_block >= 0 else end,
                            hnames, hbodies, htypes, pf)
        return
    # Establish active exception so finally can catch or bare re-raise.
    gen_exceptional_finally(m, f, env, maybe_grp(n, "finally:"))
    fn_switch(f, fin_block)
    gen_stmts(m, f, env, maybe_grp(n, "finally:"))
    if not fn_term(f):
        e_jump(m, f, end)
    fn_switch(f, end)
