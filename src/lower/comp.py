# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# List, set and dict comprehensions lower directly to nested loops (no generator synthesis).
#
# Each comprehension level binds its target name; tuple unpacking requires a known fixed length.
#
# Comprehension scope: bind for-target names to function local slots (kept out of
# typecheck's variable table). Analysis and emission share the lexical frame; on failure it is discarded with the module.
def comp_scope_push(m: IrMod) -> None:
    m.semantic.scopes.append(BindingScope())


def comp_scope_pop(m: IrMod) -> None:
    m.semantic.scopes.pop()


def comp_slot_find(m: IrMod, nm: str) -> int:
    i: int = len(m.semantic.scopes) - 1
    while i >= 0:
        scope: BindingScope = m.semantic.scopes[i]
        pos: int = scope.find(nm)
        if pos >= 0:
            return scope.slots[pos]
        i -= 1
    return -1


def comp_slot_ty_find(m: IrMod, nm: str) -> str:
    i: int = len(m.semantic.scopes) - 1
    while i >= 0:
        scope: BindingScope = m.semantic.scopes[i]
        pos: int = scope.find(nm)
        if pos >= 0:
            return scope.types[pos]
        i -= 1
    return ""


def comp_slot_bind(m: IrMod, f: IrFn, nm: str, ty: str) -> int:
    s: int = fn_slot_new(f, ty)
    m.semantic.scopes[-1].bind(nm, ty, s)
    return s


def comp_slot_lookup(m: IrMod, nm: str) -> int:
    return m.semantic.scopes[-1].find(nm)


def comp_slot_bind_or_set(m: IrMod, f: IrFn, nm: str, ty: str) -> int:
    scope: BindingScope = m.semantic.scopes[-1]
    j: int = scope.find(nm)
    if j < 0:
        return comp_slot_bind(m, f, nm, ty)
    slot: int = fn_slot_new(f, ty)
    scope.types[j] = ty
    scope.slots[j] = slot
    return slot


def comp_nkids(n: Node, label: str) -> list[Node]:
    return maybe_grp(n, label)


def comp_first(n: Node, label: str) -> Node:
    ks: list[Node] = maybe_grp(n, label)
    if not ks:
        return empty_node()
    return ks[0]


def comp_gens_of(n: Node) -> list[Node]:
    # ListComp/DictComp: kids are all Comprehension; SetComp/GeneratorExp: kids[0] is the element.
    if n.kind == "LC" or n.kind == "DCMP":
        return n.kids
    if n.kind == "SCGE":
        out: list[Node] = []
        i: int = 1
        while i < len(n.kids):
            out.append(n.kids[i])
            i += 1
        return out
    return []


def comp_elt_of(n: Node) -> Node:
    if n.kind == "LC":
        return comp_first(n, "elt:")
    if n.kind == "SCGE":
        if len(n.kids) > 0:
            return n.kids[0]
        return empty_node()
    return empty_node()


def comp_expr_ty(m: IrMod, env: Env, n: Node) -> str:
    # Comprehension static type: list[elt] / set[elt] / dict[key, val].
    if n.kind == "LC":
        comp_type_scope_push(m, env, n)
        e: Node = comp_elt_of(n)
        if e.kind == "":
            comp_type_scope_pop(m)
            return "list[unknown]"
        t: str = "list[" + expr_type(m, env, e) + "]"
        comp_type_scope_pop(m)
        return t
    if n.kind == "SCGE":
        comp_type_scope_push(m, env, n)
        e2: Node = comp_elt_of(n)
        if e2.kind == "":
            comp_type_scope_pop(m)
            return "set[unknown]"
        t2: str = "set[" + expr_type(m, env, e2) + "]"
        comp_type_scope_pop(m)
        return t2
    if n.kind == "DCMP":
        comp_type_scope_push(m, env, n)
        kt: str = expr_type(m, env, comp_first(n, "key:"))
        vt: str = expr_type(m, env, comp_first(n, "value:"))
        t3: str = "dict[" + kt + ", " + vt + "]"
        comp_type_scope_pop(m)
        return t3
    unsup("expression kind " + n.kind)
    return ""


def comp_type_scope_push(m: IrMod, env: Env, n: Node) -> None:
    # Type pre-binding: bind each for-target name to its iterable element type in scope
    # (slot -1 placeholder) so the element expression can type-check; real slots are filled at emit.
    comp_scope_push(m)
    comp_prebind_current(m, env, comp_gens_of(n))


def comp_prebind_current(m: IrMod, env: Env, gens: list[Node]) -> None:
    g: int = 0
    while g < len(gens):
        it: Node = comp_first(gens[g], "iter:")
        sty: str = expr_type(m, env, it)
        ety: str = comp_iter_elem_ty(m.imports, sty)
        if gens[g].head == "Comprehension async":
            ety = aiter_info(m.imports, sty)[1]
        tg: Node = comp_first(gens[g], "target:")
        if is_name_expr(tg):
            m.semantic.scopes[-1].bind(head_args(tg.head), ety, -1)
        elif tg.kind == "SEQ" and tg.head == "Tuple":
            fields: list[str] = comp_target_parts(m.imports, tg, ety)
            ti: int = 0
            while ti < len(fields):
                m.semantic.scopes[-1].bind(head_args(tg.kids[ti].head), fields[ti], -1)
                ti += 1
        g += 1


def comp_type_scope_pop(m: IrMod) -> None:
    comp_scope_pop(m)


def comp_has_call(n: Node) -> bool:
    # Syntactic approximation of side_effect_seq_: calls (including desugar LABELED Call)
    # bump side_effect_seq_, deciding whether the comprehension condition re-reads len each round.
    if n.kind == "":
        return False
    if n.kind == "CALL":
        return True
    if n.kind == "LABELED" and n.head == "Call":
        return True
    i: int = 0
    while i < len(n.kids):
        if comp_has_call(n.kids[i]):
            return True
        i += 1
    i = 0
    while i < len(n.groups):
        kids: list[Node] = n.groups[i].kids
        j: int = 0
        while j < len(kids):
            if comp_has_call(kids[j]):
                return True
            j += 1
        i += 1
    return False


def comp_level_side_effect(gens: list[Node], res: list[Node], gi: int) -> bool:
    # se_gen_start rule: this level's se starts after element load/target store, so calls in
    # this level's iter do not count; element expressions (including nested comprehensions),
    # this and deeper ifs, and calls in deeper iters all count.
    i: int = 0
    while i < len(res):
        if comp_has_call(res[i]):
            return True
        i += 1
    j: int = gi
    while j < len(gens):
        gn: Node = gens[j]
        a: int = 0
        while a < len(gn.groups):
            if gn.groups[a].label == "if:":
                b: int = 0
                while b < len(gn.groups[a].kids):
                    if comp_has_call(gn.groups[a].kids[b]):
                        return True
                    b += 1
            a += 1
        j += 1
    j = gi + 1
    while j < len(gens):
        it: Node = comp_first(gens[j], "iter:")
        if it.kind != "" and comp_has_call(it):
            return True
        j += 1
    return False


def comp_iter_ok(sty: str) -> bool:
    if ty_is_list_ty(sty) == 1 or ty_is_tuple_ty(sty) == 1 or ty_is_dict_ty(sty):
        return True
    if ty_is_set_ty(sty) or ty_is_range_ty(sty) or sty == IR_STR:
        return True
    return False


def comp_iter_elem_ty(imports_ctx: PyImportContext, sty: str) -> str:
    # Element type resolution (list/tuple/str/dict/set/range).
    if sty == IR_STR:
        return IR_STR
    # User-class iterables (__iter__ returning a generator) materialized to list: element domain
    # (user_iter_to_list_v branch: elem_out = generator element type).
    uct: str = user_iter_list_ty(imports_ctx, sty)
    if uct != "":
        return imports_ctx.semantic.types.list_element(uct)
    cct: str = classic_iter_elem_ty(imports_ctx, sty)
    if cct != "":
        return imports_ctx.semantic.types.list_element(cct)
    if ty_is_dict_ty(sty):
        kt: str = imports_ctx.semantic.types.dict_key(sty)
        return kt
    if ty_is_set_ty(sty):
        et: str = imports_ctx.semantic.types.set_element(sty)
        if et == "":
            return "unknown"
        return et
    if ty_is_range_ty(sty):
        return IR_INT
    if ty_is_list_ty(sty) == 1:
        et2: str = imports_ctx.semantic.types.list_element(sty)
        if et2 == "":
            return "unknown"
        return et2
    if ty_is_tuple_ty(sty) == 1:
        # Fixed heterogeneous tuples fall back to unknown (different element kinds -> unknown);
        # variadic tuple[T, ...] uses T.
        ets: list[str] = imports_ctx.semantic.types.tuple_elements(sty)
        n: int = len(ets)
        if n == 0:
            return "unknown"
        if n > 1 and ets[n - 1] == "...":
            return ets[0]
        homo: bool = True
        i: int = 1
        while i < n:
            if ets[i] != ets[0]:
                homo = False
            i += 1
        if homo:
            return ets[0]
        return "unknown"
    return "unknown"


def comp_patch_len(m: IrMod, f: IrFn, cond: int, cmp_pos: int, seq: int) -> None:
    # List form of patch_cond_reload_len: insert `%ln = len %seq` into cond and replace the
    # cmp right operand (vreg allocated after the loop body, numbered at the current watermark).
    insts: list[Rec] = f.blocks[cond].insts
    if cmp_pos < 0 or cmp_pos >= len(insts):
        return
    ln_now: int = fn_alloc(f)
    r_ln: Rec = rec_unary("len", seq)
    r_ln.dst = ln_now
    rec_seal(r_ln)
    r_ln.typ = IR_INT
    r_ln.line = 0
    insts.insert(cmp_pos, r_ln)
    cc: Rec = insts[cmp_pos + 1]
    if len(cc.uses) != 2:
        unsup("invalid comprehension comparison")
    cc.uses[1] = ln_now
    rec_seal(cc)


def comp_emit_result(m: IrMod, f: IrFn, env: Env, ckind: int, rty: str,
                     elem_ty: str, val_ty: str, acc: int,
                     elt_n: Node, key_n: Node, val_n: Node) -> None:
    if ckind == 2:
        # Dict comprehension: key/value each evaluated -> coerce -> move_fresh/retain -> DictSet.
        kty: str = expr_type(m, env, key_n)
        k: int = gen_expr(m, f, env, key_n)
        k = coerce(m, f, k, kty, elem_ty)
        if take_owned_fresh(m, f, k, elem_ty, kty) == 0:
            retain_elem_kind(m, f, k, own_kind_of(m.imports, elem_ty), kty)
        vty: str = expr_type(m, env, val_n)
        v: int = gen_expr(m, f, env, val_n)
        v = coerce(m, f, v, vty, val_ty)
        if take_owned_fresh(m, f, v, val_ty, vty) == 0:
            retain_elem_kind(m, f, v, own_kind_of(m.imports, val_ty), vty)
        e_call_rt_void(m, f, "pa_dict_set", [acc, k, v])
        return
    ety: str = expr_type(m, env, elt_n)
    v2: int = gen_expr(m, f, env, elt_n)
    v2 = coerce(m, f, v2, ety, elem_ty)
    if ckind == 1:
        # Set comprehension: retain element, then DictSet(acc, elem, const 0).
        if take_owned_fresh(m, f, v2, elem_ty, ety) == 0:
            retain_elem_kind(m, f, v2, own_kind_of(m.imports, elem_ty), ety)
        z: int = e_const_int(m, f, 0)
        e_call_rt_void(m, f, "pa_dict_set", [acc, v2, z])
        return
    # List comprehension: store_list_elem (container kind bookkeeping) + ListAppend(acc, v, heap_arg).
    owned: int = take_owned_fresh(m, f, v2, elem_ty, ety)
    store_list_elem_pa(m, f, acc, rty, v2, ety, owned)
    e_call_rt_void(m, f, "pa_list_append",
                   [acc, v2, e_const_int(m, f, heap_arg_of(m.imports, elem_ty))])


def comp_target_parts(scope_ctx: PyImportContext, tg: Node, et: str) -> list[str]:
    if tg.kind != "SEQ" or tg.head != "Tuple" or ty_is_tuple_ty(et) == 0:
        unsup("comprehension requires a fixed tuple target")
    parts: list[str] = scope_ctx.semantic.types.tuple_elements(et)
    if len(parts) == 0 or len(parts) != len(tg.kids) or parts[len(parts) - 1] == "...":
        unsup("comprehension tuple arity")
    for item in tg.kids:
        if not is_name_expr(item):
            unsup("nested comprehension target")
    return parts


def comp_bind_item(m: IrMod, f: IrFn, g: Node, ev: int, ety: str) -> None:
    tg: Node = comp_first(g, "target:")
    if is_name_expr(tg):
        nm: str = head_args(tg.head)
        cs: int = comp_slot_bind_or_set(m, f, nm, ety)
        comp_store_target(m, f, cs, ev, ety)
    elif tg.kind == "SEQ" and tg.head == "Tuple":
        parts: list[str] = comp_target_parts(m.imports, tg, ety)
        i: int = 0
        while i < len(parts):
            item: int = e_index_get(m, f, ev, e_const_int(m, f, i), parts[i])
            ci: int = comp_slot_bind_or_set(m, f, head_args(tg.kids[i].head), parts[i])
            comp_store_target(m, f, ci, item, parts[i])
            i += 1
    else:
        unsup("non-name for target in a comprehension")


def comp_filter(m: IrMod, f: IrFn, env: Env, g: Node, incr: int) -> None:
    gi2: int = 0
    while gi2 < len(g.groups):
        if g.groups[gi2].label == "if:":
            kn: int = 0
            while kn < len(g.groups[gi2].kids):
                cn: Node = g.groups[gi2].kids[kn]
                ct: str = expr_type(m, env, cn)
                c2: int = gen_expr(m, f, env, cn)
                c2 = truth_val(m, f, env, c2, ct)
                okb2: int = fn_new_block(f, "comp.if")
                e_branch(m, f, c2, okb2, incr)
                fn_switch(f, okb2)
                kn += 1
        gi2 += 1


def comp_resume_level(m: IrMod, f: IrFn, env: Env, gens: list[Node], gi: int,
                      ckind: int, rty: str, elem_ty: str, val_ty: str, out: int,
                      elt_n: Node, key_n: Node, val_n: Node) -> None:
    # Suspension clears the temp stack. Accumulator and outer sync iterable live in frame slots, not borrowed across await.
    if gi == len(gens):
        comp_emit_result(m, f, env, ckind, rty, elem_ty, val_ty, e_load_slot(m, f, out, rty),
                         elt_n, key_n, val_n)
        return
    g: Node = gens[gi]
    if g.head == "Comprehension async":
        blocks: list[int] = async_for_enter(m, f, env, g, 1)
        comp_filter(m, f, env, g, blocks[0])
        comp_resume_level(m, f, env, gens, gi + 1, ckind, rty, elem_ty, val_ty, out,
                          elt_n, key_n, val_n)
        async_for_finish(m, f, env, g, blocks)
        return
    it: Node = comp_first(g, "iter:")
    ty: str = expr_type(m, env, it)
    if ty_is_list_ty(ty) == 0 and not ty_is_range_ty(ty):
        unsup("synchronous iterable in async comprehension: " + ty)
    et: str = comp_iter_elem_ty(m.imports, ty)
    src: int = fn_slot_new(f, ty)
    store_gen_slot(m, f, src, gen_expr(m, f, env, it), ty)
    idx: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, idx, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "acomp.cond")
    body: int = fn_new_block(f, "acomp.body")
    incr: int = fn_new_block(f, "acomp.incr")
    end: int = fn_new_block(f, "acomp.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    seq: int = e_load_slot(m, f, src, ty)
    pos: int = e_load_slot(m, f, idx, IR_INT)
    count: int = -1
    if ty_is_range_ty(ty):
        count = e_call_rt(m, f, "pa_range_len", IR_INT, [seq])
    else:
        count = e_len(m, f, seq)
    e_branch(m, f, e_cmp(m, f, "lt", pos, count), body, end)
    fn_switch(f, body)
    item: int = -1
    if ty_is_range_ty(ty):
        item = e_call_rt(m, f, "pa_range_get", et, [seq, pos])
    elif ty_is_tuple_ty(ty) == 1 and et == "unknown":
        item = tuple_dynamic_get(m, f, seq, pos, ty)
    else:
        item = e_index_get(m, f, seq, pos, et)
    comp_bind_item(m, f, g, item, et)
    comp_filter(m, f, env, g, incr)
    comp_resume_level(m, f, env, gens, gi + 1, ckind, rty, elem_ty, val_ty, out,
                      elt_n, key_n, val_n)
    if not fn_term(f):
        e_jump(m, f, incr)
    fn_switch(f, incr)
    cur: int = e_load_slot(m, f, idx, IR_INT)
    e_store_slot(m, f, idx, e_bin(m, f, "add", cur, e_const_int(m, f, 1)))
    e_jump(m, f, cond)
    fn_switch(f, end)


def comp_gen_level(m: IrMod, f: IrFn, env: Env, gens: list[Node], gi: int,
                   ckind: int, rty: str, elem_ty: str, val_ty: str, acc: int,
                   elt_n: Node, key_n: Node, val_n: Node) -> None:
    # Recursively lower for-level gi (gen(gi)).
    if gi >= len(gens):
        comp_emit_result(m, f, env, ckind, rty, elem_ty, val_ty, acc,
                         elt_n, key_n, val_n)
        return
    g: Node = gens[gi]
    if g.head != "Comprehension":
        unsup("async comprehension")
    it_n: Node = comp_first(g, "iter:")
    sty: str = expr_type(m, env, it_n)
    seq: int = gen_expr(m, f, env, it_n)
    if is_heap(m.imports, sty) == 1 and fresh_take(f, seq) == 0:
        # When the iterable source is borrowed (var/attr read), retain a ref on the temp stack
        # for the loop duration; freshly allocated values are already on the temp stack.
        rc_inc(m, f, seq)
        e_call_rt_void(m, f, "pa_rc_temp", [seq])
        f.rc_pushes += 1
    if sty == "bytes":
        seq = e_call_rt(m, f, "pa_bytes_to_list", "list[int]", [seq])
        rc_temp_push(m, f, seq)
        sty = "list[int]"
    if sty == "unknown" or sty == "":
        # Unknown iterable source materializes to list[unknown] by runtime kind.
        xs: int = e_call_rt(m, f, "pa_any_iter_list", "list[unknown]", [seq])
        rc_temp_push_borrowed(m, f, xs)
        seq = xs
        sty = "list[unknown]"
    eci_c: int = enum_cls_of_ty(m.imports, sty)
    if eci_c >= 0:
        # Iterating an enum class object in a comprehension:
        # materialize its member list and iterate as a list.
        seq = enum_member_list(m, f, m.imports.registry.items[eci_c])
        sty = "list[" + m.imports.registry.items[eci_c].name + "]"
    eci_cm: int = pymodcls_enum_of_class_ty(m.imports, sty)
    if eci_cm >= 0:
        seq = pymodcls_enum_member_list(m, f, eci_cm)
        sty = "list[" + m.imports.layouts[eci_cm].name + "]"
    # User-class iterables (__iter__ returning a generator) materialize to list first
    # (user_iter_to_list_v branch; shares the same helper as builtins
    # list/sorted/sum/...).
    if ty_is_cls(m.imports, sty) or pymodcls_is_ty(m.imports, sty):
        uct: str = user_iter_list_ty(m.imports, sty)
        if uct != "":
            uq: int = user_iter_to_list_v(m, f, seq, sty)
            seq = uq
            sty = uct
        else:
            # Classic __iter__/__next__ sources reuse the evaluated seq, materializing it to list;
            # indexed looping then shares the same semantics as non-local dict/set comprehensions.
            cct: str = classic_iter_elem_ty(m.imports, sty)
            if cct != "":
                seq = classic_iter_val_list(m, f, seq, sty)
                sty = cct
    if not comp_iter_ok(sty):
        unsup("cannot iterate over '" + sty + "' in a comprehension")
    ety: str = comp_iter_elem_ty(m.imports, sty)
    nv: int = e_len(m, f, seq)
    is_range: bool = False
    if ty_is_range_ty(sty):
        nv = e_call_rt(m, f, "pa_range_len", IR_INT, [seq])
        is_range = True
    is_dict_seq: bool = False
    is_set_seq: bool = False
    if ty_is_dict_ty(sty):
        is_dict_seq = True
    if ty_is_set_ty(sty):
        is_set_seq = True
    idx: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, idx, e_const_int(m, f, 0))
    is_str: bool = False
    cp: int = -1
    if sty == IR_STR:
        # new_str_cursor: codepoint cursor and byte offset in two int temp slots (addresses taken first).
        is_str = True
        cp = fn_slot_new(f, IR_INT)
        coff: int = fn_slot_new(f, IR_INT)
        e_slot_addr(m, f, cp)
        e_slot_addr(m, f, coff)
        e_store_slot(m, f, cp, e_const_int(m, f, -1))
        e_store_slot(m, f, coff, e_const_int(m, f, 0))
    ver: int = -1
    if is_dict_seq:
        ver = fn_slot_new(f, IR_INT)
        dv: int = e_call_rt(m, f, "pa_dict_version", IR_INT, [seq])
        e_store_slot(m, f, ver, dv)
    cond: int = fn_new_block(f, "comp.cond")
    body: int = fn_new_block(f, "comp.body")
    incr: int = fn_new_block(f, "comp.incr")
    end: int = fn_new_block(f, "comp.end")
    mark: list[int] = rc_mark_emit(m, f)
    pushes_before: int = f.rc_pushes
    e_jump(m, f, cond)
    fn_switch(f, cond)
    if is_dict_seq or is_set_seq:
        # Container size change during iteration -> runtime RuntimeError (catchable by except).
        cur_len: int = e_len(m, f, seq)
        ne: int = e_cmp(m, f, "ne", cur_len, nv)
        changed: int = fn_new_block(f, "comp.iter.changed")
        okb: int = fn_new_block(f, "comp.iter.ok")
        e_branch(m, f, ne, changed, okb)
        fn_switch(f, changed)
        if is_dict_seq:
            e_raise_runtime(m, f, "dictionary changed size during iteration")
        else:
            e_raise_runtime(m, f, "Set changed size during iteration")
        e_end_unreachable(m, f)
        fn_switch(f, okb)
        if is_dict_seq:
            curv: int = e_call_rt(m, f, "pa_dict_version", IR_INT, [seq])
            oldv: int = e_load_slot(m, f, ver, IR_INT)
            ve: int = e_cmp(m, f, "ne", curv, oldv)
            kch: int = fn_new_block(f, "comp.iter.keys")
            kok: int = fn_new_block(f, "comp.iter.keys_ok")
            e_branch(m, f, ve, kch, kok)
            fn_switch(f, kch)
            e_raise_runtime(m, f, "dictionary keys changed during iteration")
            e_end_unreachable(m, f)
            fn_switch(f, kok)
    cv: int = e_load_slot(m, f, idx, IR_INT)
    cc: int = e_cmp(m, f, "lt", cv, nv)
    cmp_pos: int = len(f.blocks[cond].insts) - 1
    e_branch(m, f, cc, body, end)
    fn_switch(f, body)
    rc_cleanup(m, f, mark[0])
    iv: int = e_load_slot(m, f, idx, IR_INT)
    ev: int = -1
    if is_range:
        ev = e_call_rt(m, f, "pa_range_get", ety, [seq, iv])
    elif is_dict_seq or is_set_seq:
        ev = e_call_rt(m, f, "pa_dict_key_at", ety, [seq, iv])
    elif is_str:
        curp: int = e_slot_addr(m, f, cp)
        ev = e_call_rt(m, f, "pa_str_char_at_cursor", IR_STR, [seq, iv, curp])
        rc_temp_push_borrowed(m, f, ev)
    elif ty_is_tuple_ty(sty) == 1 and ety == "unknown":
        ev = tuple_dynamic_get(m, f, seq, iv, sty)
    else:
        ev = e_index_get(m, f, seq, iv, ety)
    comp_bind_item(m, f, g, ev, ety)
    comp_filter(m, f, env, g, incr)
    comp_gen_level(m, f, env, gens, gi + 1, ckind, rty, elem_ty, val_ty, acc,
                   elt_n, key_n, val_n)
    # When the loop body has call side effects and the source is a list, the condition re-reads
    # len each round (same as patch_cond_reload_len).
    res: list[Node] = []
    if ckind == 2:
        res.append(key_n)
        res.append(val_n)
    else:
        res.append(elt_n)
    if ty_is_list_ty(sty) == 1 and comp_level_side_effect(gens, res, gi):
        comp_patch_len(m, f, cond, cmp_pos, seq)
    if not fn_term(f):
        e_jump(m, f, incr)
    fn_switch(f, incr)
    rc_cleanup(m, f, mark[0])
    cv2: int = e_load_slot(m, f, idx, IR_INT)
    one: int = e_const_int(m, f, 1)
    cv3: int = e_bin(m, f, "add", cv2, one)
    e_store_slot(m, f, idx, cv3)
    e_jump(m, f, cond)
    fn_switch(f, end)
    rc_cleanup(m, f, mark[0])
    if f.rc_pushes == pushes_before:
        rc_mark_erase(f, mark)


def gen_comp(m: IrMod, f: IrFn, env: Env, n: Node, want: str = "") -> int:
    # Comprehension lowering entry (gen_expr dispatch for LC/SCGE(SetComp)/DCMP).
    # Explicit await is unsupported; suspension follows only the async for protocol.
    if async_subtree_has_await(n, 0):
        unsup("nested suspension inside a comprehension")
    suspended: bool = False
    gens: list[Node] = comp_gens_of(n)
    for item in gens:
        if item.head == "Comprehension async":
            suspended = True
    ckind: int = 0
    if n.kind == "SCGE":
        if n.head != "SetComp":
            unsup("generator expression lowering (desugar did not rewrite)")
        ckind = 1
    elif n.kind == "DCMP":
        ckind = 2
    rty: str = comp_expr_ty(m, env, n)
    if ckind == 2 and want != "" and want != rty:
        dict_update_op(m.imports, want, rty, "dict comprehension")
        rty = want
    elem_ty: str = "unknown"
    val_ty: str = "unknown"
    elt_n: Node = empty_node()
    key_n: Node = empty_node()
    val_n: Node = empty_node()
    acc: int = -1
    if ckind == 2:
        elem_ty = m.semantic.types.dict_key(rty)
        val_ty = m.semantic.types.dict_value(rty)
        if elem_ty == "":
            elem_ty = "unknown"
        if val_ty == "":
            val_ty = "unknown"
        key_n = comp_first(n, "key:")
        val_n = comp_first(n, "value:")
        kk: int = e_const_int(m, f, set_hash_key_kind(m, elem_ty))
        ko: int = e_const_int(m, f, own_kind_of(m.imports, elem_ty))
        vo: int = e_const_int(m, f, own_kind_of(m.imports, val_ty))
        hs: int = e_const_int(m, f, -1)
        es: int = e_const_int(m, f, -1)
        acc = e_call_rt(m, f, "pa_dict_new", rty, [kk, ko, vo, hs, es])
        mark_dict_typed(m, f, acc, rty)
        rc_temp_push_borrowed(m, f, acc)
    elif ckind == 1:
        elt_n = comp_elt_of(n)
        elem_ty = m.semantic.types.set_element(rty)
        if elem_ty == "":
            elem_ty = expr_type(m, env, elt_n)
        acc = e_call_rt(m, f, "pa_dict_new", rty, set_ctor_args(m, f, elem_ty))
        rc_temp_push_borrowed(m, f, acc)
    else:
        elt_n = comp_elt_of(n)
        elem_ty = m.semantic.types.list_element(rty)
        if elem_ty == "":
            elem_ty = expr_type(m, env, elt_n)
        acc = e_list_new(m, f, [], rty)
        rc_temp_push(m, f, acc)
    if not gens:
        unsup("comprehension without generators")
    comp_scope_push(m)
    comp_prebind_current(m, env, gens)
    if suspended:
        out: int = fn_slot_new(f, rty)
        store_gen_slot(m, f, out, acc, rty)
        comp_resume_level(m, f, env, gens, 0, ckind, rty, elem_ty, val_ty, out,
                          elt_n, key_n, val_n)
        # The slot keeps a reference until frame cleanup; this expression borrows the accumulated result from it.
        acc = e_load_slot(m, f, out, rty)
    else:
        comp_gen_level(m, f, env, gens, 0, ckind, rty, elem_ty, val_ty, acc,
                       elt_n, key_n, val_n)
    comp_scope_pop(m)
    return acc


def comp_store_target(m: IrMod, f: IrFn, slot: int, ev: int, ety: str) -> None:
    # comp target-slot form of store_slot: heap slots retain then overwrite old value
    # and release it; unknown slots use registry rules; scalar slots store directly.
    if is_heap(m.imports, ety) == 1:
        rc_inc(m, f, ev)
        old: int = e_load_slot(m, f, slot, ety)
        e_store_slot(m, f, slot, ev)
        rc_dec(m, f, old)
        f.ownership.acquire(slot)
        return
    if ety in ("unknown", ""):
        rc_inc_unknown(m, f, ev)
        oldu: int = e_load_slot(m, f, slot, "unknown")
        e_store_slot(m, f, slot, ev)
        rc_dec_unknown(m, f, oldu)
        f.ownership.acquire(slot)
        f.ownership.mark_dynamic(slot)
        return
    e_store_slot(m, f, slot, ev)


# List literal * unpacking (has_star branch of lower_list_like).
def star_elem_ty(m: IrMod, env: Env, n: Node) -> str:
    # Contribution of *x in `[*x, ...]` to the element-type join: list[T] -> T; homogeneous/variadic
    # tuple -> T, heterogeneous -> unknown; unknown -> unknown.
    if len(n.kids) == 0:
        return "unknown"
    vt: str = expr_type(m, env, n.kids[0])
    if ty_is_list_ty(vt) == 1:
        it: str = m.semantic.types.list_element(vt)
        if it == "":
            return "unknown"
        return it
    if ty_is_tuple_ty(vt) == 1:
        ets: list[str] = m.semantic.types.tuple_elements(vt)
        if not ets:
            return "unknown"
        if len(ets) > 1 and ets[len(ets) - 1] == "...":
            return ets[0]
        homo: bool = True
        i: int = 1
        while i < len(ets):
            if ets[i] != ets[0]:
                homo = False
            i += 1
        if homo:
            return ets[0]
        return "unknown"
    if vt == "unknown":
        return "unknown"
    unsup("'*' unpacking expects a list, got '" + vt + "'")
    return ""


def gen_star_list_lit(m: IrMod, f: IrFn, env: Env, n: Node, ty: str) -> int:
    # has_star branch of lower_list_like: pa_list_new(cap, ek) then
    # append/extend per segment (element ownership kind same as normal literals).
    ek: int = seq_list_kind(m.imports, ty)
    if ek == 3:
        ek = 2
    cap: int = e_const_int(m, f, len(n.kids))
    kc: int = e_const_int(m, f, ek)
    acc: int = e_call_rt(m, f, "pa_list_new", ty, [cap, kc])
    if m.policy.owned_temporaries:
        rc_temp_push(m, f, acc)
    inner: str = m.semantic.types.list_element(ty)
    i: int = 0
    while i < len(n.kids):
        kid: Node = n.kids[i]
        if kid.kind == "BIN" and kid.head == "Starred":
            vnode: Node = kid.kids[0]
            vt: str = expr_type(m, env, vnode)
            if (ty_is_list_ty(vt) == 0 and ty_is_tuple_ty(vt) == 0 and
                    vt != "unknown"):
                unsup("'*' unpacking expects a list, got '" + vt + "'")
            seg: int = gen_expr(m, f, env, vnode)
            elem: str = sk_seq_elem_ty(m.imports, vt)
            if inner == "unknown" and elem == IR_FLOAT and m.policy.dynamic_values:
                append_boxed_floats(m, f, acc, seg)
            elif inner == "unknown" and elem in (IR_BOOL, IR_NONE) and m.policy.dynamic_values:
                append_boxed_scalars(m, f, acc, seg, elem)
            else:
                e_call_rt_void(m, f, "pa_list_extend", [acc, seg])
            i += 1
            continue
        kty: str = expr_type(m, env, kid)
        v: int = gen_expr(m, f, env, kid)
        if inner != "":
            v = coerce(m, f, v, kty, inner)
        retain_elem_kind(m, f, v, ek, kty)
        kb: int = e_const_int(m, f, ek)
        e_call_rt_void(m, f, "pa_list_append", [acc, v, kb])
        i += 1
    return acc


def desugar_call_ok(n: Node) -> bool:
    # Of desugar-synthesized Calls only generator expressions (__pyadamas$gen_N) reach lower;
    # decorator applications (`f = deco(f)`) are recognized separately (decorator_apply_name),
    # allowing only the exact desugar_class.unknown_decorators shape, not unconditionally.
    ks: list[Node] = maybe_grp(n, "func:")
    if len(ks) != 1:
        return False
    f: Node = ks[0]
    # Generic function-decorator rebinding `f = d(f)` (d is an attribute decorator
    # `@m.outer` or a parameterized factory `@make_adder(100)`): the desugared form is
    # LABELED/Call with a single positional Name(decorated). User calls are parser
    # CALL nodes and never reach here; other desugared calls use builtin func names and
    # lack the single-Name-arg shape. Must precede the Name shape check (func may be
    # an Attribute or nested Call).
    if n.kind == "LABELED" and n.head == "Call":
        ags2: list[Node] = maybe_grp(n, "args:")
        if (len(ags2) == 1 and ags2[0].kind == "LEAF" and
                ags2[0].head[0:5] == "Name("):
            return True
    if not is_name_expr(f):
        return False
        # Generator-expression synthetic functions plus desugar builtin list/set/dict/range calls:
        # the latter appear only in generator-expression/lambda-comprehension desugaring
        # (unmodeled and rejected during generator lowering), so no silent wrong code.
    if f.head[0:20] == "Name(__pyadamas$gen_":
        return True
    if (f.head == "Name(range)" or f.head == "Name(list)" or
            f.head == "Name(set)" or f.head == "Name(dict)"):
        return True
    return decorator_apply_name(n) != ""


def hash_key_kind_of(m: IrMod, t: str) -> int:
    # hash_key_kind: static big key -> 9; unknown key under dynamic_big (module mentions
    # big) -> 9, hashed by value at runtime with pa_big_eq raw-or-big dispatch;
    # otherwise key_kind (0 int/bool, 1 str, 2 float, 3 other).
    if t == "big":
        return 9
    if m.semantic.dynamic_big and t == "unknown":
        return 9
    return key_kind_of(t)


def ann_mentions_big(n: Node) -> bool:
    # annotation_mentions_big: type positions only --
    # Name(big); subscripts/list elements/both sides of BinOp(|) are covered by kids recursion.
    # (String forward-annotation sub-parsing is unmodeled: under-setting only keeps the
    # file's IR in the old form and cannot cause wrong direct calls/hashing.)
    if n.kind == "LEAF":
        return n.head == "Name(big)"
    i: int = 0
    while i < len(n.kids):
        if ann_mentions_big(n.kids[i]):
            return True
        i += 1
    return False


def dynbig_scan(m: IrMod, n: Node) -> None:
    # Three syntactic mentions_big features:
    #   1) integer literals exceeding u64 (desugared as Constant(big <dec>));
    #   2) cast_big(...) calls;
    #   3) big in annotations (AnnAssign annotation / param annotation / return annotation).
    # Program-level dynamic_big = any module mentions big; canonical compiles a single
    # module, so this module's syntactic feature is the whole-program flag.
    if m.semantic.dynamic_big:
        return
    h: str = n.head
    if n.kind == "LEAF":
        if h.startswith("Constant(") and h[9:13] == "big ":
            m.semantic.dynamic_big = True
        return
    if n.kind == "LABELED" and h == "AnnAssign":
        g: list[Node] = maybe_grp(n, "annotation:")
        if len(g) > 0 and ann_mentions_big(g[0]):
            m.semantic.dynamic_big = True
            return
    if n.kind == "FUNCDEF":
        i: int = 0
        while i < len(n.pannot):
            if n.pannot[i].kind != "" and ann_mentions_big(n.pannot[i]):
                m.semantic.dynamic_big = True
                return
            i += 1
        rg: list[Node] = maybe_grp(n, "returns:")
        if len(rg) > 0 and ann_mentions_big(rg[0]):
            m.semantic.dynamic_big = True
            return
    if n.kind == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head == "Name(cast_big)":
            m.semantic.dynamic_big = True
            return
    i: int = 0
    while i < len(n.kids):
        dynbig_scan(m, n.kids[i])
        if m.semantic.dynamic_big:
            return
        i += 1
    i = 0
    while i < len(n.groups):
        gk: list[Node] = n.groups[i].kids
        j: int = 0
        while j < len(gk):
            dynbig_scan(m, gk[j])
            if m.semantic.dynamic_big:
                return
            j += 1
        i += 1


def dynbig_scan_stmts(m: IrMod, body: list[Node]) -> None:
    # The scan is module-local, even when a previous compilation failed.
    i: int = 0
    while i < len(body):
        dynbig_scan(m, body[i])
        if m.semantic.dynamic_big:
            return
        i += 1


def dict_vty(f: IrFn, v: int) -> str:
    # Static type text of a vreg (out of range -> empty = undetermined).
    if v < 0 or v >= len(f.vtypes):
        return ""
    return f.vtypes[v]


def retain_dict_elem(m: IrMod, f: IrFn, v: int, elem_ty: str) -> None:
    # Per-branch behavior of retain_elem(v, own_kind(elem_ty)):
    # kind 0 returns directly; dispatch by vreg static type -- heap source rc_inc, unknown
    # source registry retain (pa_rc_inc_unknown), scalar/float source no-op.
    kind: int = own_kind_of(m.imports, elem_ty)
    if kind == 0:
        return
    vt: str = dict_vty(f, v)
    if is_heap(m.imports, vt) == 1:
        rc_inc(m, f, v)
        return
    if vt in ("unknown", ""):
        rc_inc_unknown(m, f, v)

# Direct-call only when a direct func.addr or uniquely written global proves the callee and the ABI matches.
def devirt_defs(f: IrFn) -> tuple[list[Rec], list[int]]:
    # Per-function definition table: flat = instructions with dst (block/order flattened),
    # didx = vreg -> flat index (last definition wins).
    flat: list[Rec] = []
    didx: list[int] = []
    i: int = 0
    while i < f.nv:
        didx.append(-1)
        i += 1
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[Rec] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            r: Rec = insts[ii]
            if r.dst >= 0 and r.dst < len(didx):
                didx[r.dst] = len(flat)
                flat.append(r)
            ii += 1
        bi += 1
    return (flat, didx)


def devirt_resolve(f: IrFn, flat: list[Rec], didx: list[int],
                   gf: list[list[int]], m: IrMod, v: int, allow_global: int) -> int:
    # Resolve a vreg to a known function index (FuncAddr / Mov alias chain /
    # LoadGlobal frozen global; depth limit 8, failure -1).
    depth: int = 0
    while v >= 0 and depth <= 8:
        if v >= len(didx):
            return -1
        di: int = didx[v]
        if di < 0:
            return -1
        r: Rec = flat[di]
        op: str = r.op
        if op == "func.addr":
            rec_sync(r)
            return r.operands.function
        if op == "mov":
            v = rec_value(r)
            depth += 1
            continue
        if op == "load.global":
            if allow_global == 0 or m.identity.entry == 0:
                return -1
            rec_sync(r)
            gi: int = r.operands.global_id
            if gi < 0 or gi >= len(gf):
                return -1
            if m.globals_t[gi][0:5] != "func(":
                return -1
            if extern_global_name(m.globals_n[gi]) == 1:
                return -1
            g: list[int] = gf[gi]
            if g[0] != 1 or g[1] != 1 or g[2] != 0 or g[3] < 0:
                return -1
            return g[3]
        return -1
    return -1


def devirt_globals(m: IrMod) -> list[list[int]]:
    # Global write facts: [stores, value_ok, addr_taken, fidx].
    gf: list[list[int]] = []
    i: int = 0
    while i < len(m.globals_t):
        row: list[int] = [0, 1, 0, -1]
        gf.append(row)
        i += 1
    fi: int = 0
    while fi < len(m.funcs):
        f: IrFn = m.funcs[fi]
        (flat, didx) = devirt_defs(f)
        bi: int = 0
        while bi < len(f.blocks):
            insts: list[Rec] = f.blocks[bi].insts
            ii: int = 0
            while ii < len(insts):
                r: Rec = insts[ii]
                if r.op == "store.global":
                    rec_sync(r)
                    gi: int = r.operands.global_id
                    if gi >= 0 and gi < len(gf):
                        row = gf[gi]
                        row[0] = row[0] + 1
                        v: int = rec_value(r)
                        fidx: int = devirt_resolve(f, flat, didx, gf, m, v, 0)
                        if fidx < 0:
                            row[1] = 0
                        elif row[3] < 0:
                            row[3] = fidx
                        elif row[3] != fidx:
                            row[1] = 0
                elif r.op == "global.addr":
                    rec_sync(r)
                    gi2: int = r.operands.global_id
                    if gi2 >= 0 and gi2 < len(gf):
                        gf[gi2][2] = 1
                ii += 1
            bi += 1
        fi += 1
    return gf


def devirt_gen_callee(m: IrMod, cidx: int) -> bool:
    # Skip both resume and creation-wrapper slots of generators/coroutines
    # (conservative is_generator check; gen_meta rows "gN|resume|...").
    i: int = 0
    while i < len(m.gen_meta):
        gparts: list[str] = m.gen_meta[i].split("|")
        if len(gparts) > 1:
            grf: int = int(gparts[1])
            if cidx == grf or cidx == grf + 1:
                return True
        i += 1
    return False


def devirt_callee_ok(m: IrMod, f: IrFn, r: Rec, cidx: int, args: list[int]) -> bool:
    # callee_matches: entry/generator/closure env/param count/per-arg types/result type.
    if cidx <= 0 or cidx >= len(m.funcs):
        return False
    c: IrFn = m.funcs[cidx]
    if c.is_coro != 0 or c.gen_kind != 0:
        return False
    if c.env_slot >= 0:
        return False
    if devirt_gen_callee(m, cidx):
        return False
    if len(args) != len(c.params):
        return False
    i: int = 0
    while i < len(args):
        if i >= len(c.param_ty):
            return False
        if dict_vty(f, args[i]) != c.param_ty[i]:
            return False
        i += 1
    if r.dst >= 0 and dict_vty(f, r.dst) != c.ret:
        return False
    return True


def devirt_irmod(m: IrMod) -> None:
    # Module-level devirt (Global/FuncAddr subset of devirt_module).
    gf: list[list[int]] = devirt_globals(m)
    fi: int = 0
    while fi < len(m.funcs):
        f: IrFn = m.funcs[fi]
        if len(f.blocks) > 0 and f.is_coro == 0 and f.gen_kind == 0:
            (flat, didx) = devirt_defs(f)
            bi: int = 0
            while bi < len(f.blocks):
                insts: list[Rec] = f.blocks[bi].insts
                ii: int = 0
                while ii < len(insts):
                    r: Rec = insts[ii]
                    if r.op == "call":
                        rec_sync(r)
                        if r.uses:
                            cidx: int = devirt_resolve(f, flat, didx, gf, m, r.uses[0], 1)
                            args: list[int] = r.uses[1:]
                            if cidx >= 0 and r.dst >= 0 and devirt_callee_ok(m, f, r, cidx, args):
                                r.op = "call.direct"
                                r.uses = args
                                r.operands.function = cidx
                                rec_seal(r)
                    ii += 1
                bi += 1
        fi += 1
