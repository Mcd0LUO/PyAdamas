# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
def zip_strict_args(m: IrMod, f: IrFn, env: Env, sn: Node) -> list[int]:
    # Evaluate strict kwarg after positional args; default or literal False returns empty.
    if sn.kind == "":
        return []
    sv: int = gen_expr(m, f, env, sn)
    return [truth_val(m, f, env, sv, expr_type(m, env, sn))]

def zip_rows_ty(elems: list[str]) -> str:
    # zip() is empty; zip(x) yields 1-tuples; 2+ args yield fixed-length tuples.
    if len(elems) == 0:
        return "list[unknown]"
    if len(elems) == 1:
        return "list[tuple[" + elems[0] + "]]"
    s: str = "list[tuple[" + elems[0]
    i: int = 1
    while i < len(elems):
        s += ", " + elems[i]
        i += 1
    return s + "]]"

def gen_dynattr_reflect_unknown(m: IrMod, f: IrFn, env: Env, n: Node, cnm: str) -> int:
    dyn_meta_enable(m.imports, -1, 1 if m.policy.dynamic_values else 0)
    args: list[Node] = grp(n, "args:")
    obj: int = gen_expr(m, f, env, args[0])
    nm: int = gen_expr(m, f, env, args[1])
    if cnm == "hasattr":
        return e_call_rt(m, f, "pa_dyn_has_attr", IR_BOOL, [obj, nm])
    if cnm == "setattr":
        vsrc: str = expr_type(m, env, args[2])
        vv: int = gen_expr(m, f, env, args[2])
        bv: int = coerce(m, f, vv, vsrc, "unknown")
        e_call_rt_void(m, f, "pa_dyn_set_attr", [obj, nm, bv])
        return e_const_none(m, f)
    if len(args) == 2:
        gv: int = e_call_rt(m, f, "pa_dyn_get_attr_need", "unknown", [obj, nm])
    else:
        dv: int = gen_expr(m, f, env, args[2])
        gv = e_call_rt(m, f, "pa_dyn_get_attr_or", "unknown", [obj, nm, dv])
    rc_temp_push_unknown(m, f, gv)
    return gv

def enum_expr_elem_ty(scope_ctx: PyImportContext, sty: str) -> str:
    # For fixed tuples, enumerate keeps element type only when homogeneous; else unknown.
    if sty == IR_STR:
        return IR_STR
    if sty == "bytes":
        return IR_INT
    if ty_is_list_ty(sty) == 1:
        return scope_ctx.semantic.types.list_element(sty)
    if ty_is_dict_ty(sty):
        return scope_ctx.semantic.types.dict_key(sty)
    if ty_is_range_ty(sty):
        return IR_INT
    if sty.startswith("set[") and sty[len(sty) - 1] == "]":
        return sty[4:len(sty) - 1]
    if ty_is_tuple_ty(sty) == 1:
        ets: list[str] = scope_ctx.semantic.types.tuple_elements(sty)
        if not ets:
            return "unknown"
        i: int = 1
        while i < len(ets):
            if ets[i] != ets[0]:
                return "unknown"
            i += 1
        return ets[0]
    return "unknown"


def enum_for_elem_ty(scope_ctx: PyImportContext, sty: str) -> str:
    # Do not interpret heterogeneous tuple rows using position 0's type.
    if sty == IR_STR:
        return IR_STR
    if ty_is_list_ty(sty) == 1:
        return scope_ctx.semantic.types.list_element(sty)
    if ty_is_dict_ty(sty):
        return scope_ctx.semantic.types.dict_key(sty)
    if sty.startswith("set[") and sty[len(sty) - 1] == "]":
        return sty[4:len(sty) - 1]
    if ty_is_tuple_ty(sty) == 1:
        return tuple_iter_elem_ty(scope_ctx, sty)
    return "unknown"


def countable_ty(sty: str) -> bool:
    if ty_is_list_ty(sty) == 1:
        return True
    if ty_is_tuple_ty(sty) == 1:
        return True
    if sty == IR_STR:
        return True
    if ty_is_dict_ty(sty):
        return True
    if sty.startswith("set[") and sty[len(sty) - 1] == "]":
        return True
    return False


def builtin_name_free(m: IrMod, f: IrFn, nm: str) -> bool:
    if fn_find(m, nm) > 0:
        return False
    if fn_slot_find(f, nm) >= 0:
        return False
    return not (gfind(m, nm) >= 0)

# Call real class constructor only on classmethod first param, never on instances.
def cm_ctor_gen(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, ci: Cls) -> int:
    if env.class_receiver == "" or fn0.head != "Name(" + env.class_receiver + ")":
        return -1
    if ci.is_exc == 1 or len(f.params) == 0 or param_slot_stored(f, f.params[0]):
        unsup("invalid or reassigned classmethod receiver")
    # Runtime class may be a subclass; constructor signature must come from declared class.
    for child in m.imports.registry.items:
        if child.cid != ci.cid and mi_mro_has(child.mro, ci.cid) == 1:
            if "__init__" in child.methods:
                unsup("inherited classmethod with overridden constructor")
    cls_v: int = gen_expr(m, f, env, fn0)
    cls_t: int = e_mov(m, f, cls_v, "type[" + ci.name + "]")
    ctor: int = e_call_rt(m, f, "pa_class_ctor", IR_INT, [cls_t])
    mi: int = cls_lk_find(ci, "__init__")
    avs: list[int] = []
    pins: list[int] = []
    if mi >= 0:
        if is_class_factory_method(m.imports.registry.items[ci.lk_owner[mi]].method_defs[ci.lk_own[mi]]) == 1:
            unsup("classmethod constructor")
        avs = method_payload(m, f, env, n, ci, mi, pins)
    elif len(maybe_grp(n, "args:")) != 0 or call_has_keywords(n) == 1:
        unsup("factory constructor takes no arguments")
    res: int = e_call_ind(m, f, ctor, ci.name, avs)
    rc_temp_push(m, f, res)
    release_arguments(m, f, pins)
    return res


def builtin_is_empty_dict_lit(n: Node) -> bool:
    return n.head == "Dict" and len(n.groups) == 0 and len(n.kids) == 0


def builtin_single_keyword(n: Node, fname: str, kw: str) -> Node:
    # Return the value node of the one supported keyword; ignore empty **{}
    # and reject non-empty ** unpacking and other keywords.
    out: Node = empty_node()
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab.startswith("keyword "):
            if lab == "keyword **:":
                kv_star: list[Node] = n.groups[ig].kids
                if len(kv_star) == 1 and builtin_is_empty_dict_lit(kv_star[0]):
                    ig += 1
                    continue
                unsup(fname + "() does not support ** unpacking")
            if lab != "keyword " + kw + ":":
                unsup(fname + "() got an unexpected keyword argument '" + lab[8:len(lab) - 1] + "'")
            kv: list[Node] = n.groups[ig].kids
            if len(kv) != 1:
                unsup(fname + "() keyword shape")
            if out.kind != "":
                unsup(fname + "() got multiple values for keyword argument '" + kw + "'")
            out = kv[0]
        ig += 1
    return out


def enumerate_effective_args(n: Node) -> list[Node]:
    # enumerate(iterable, start=0): only start may be passed by keyword.
    args: list[Node] = maybe_grp(n, "args:")
    sk: Node = builtin_single_keyword(n, "enumerate", "start")
    if sk.kind != "":
        if len(args) == 2:
            unsup("enumerate() got multiple values for argument 'start'")
        if len(args) != 1:
            unsup("enumerate() takes 1 or 2 arguments")
        out: list[Node] = [args[0], sk]
        return out
    if len(args) < 1 or len(args) > 2:
        unsup("enumerate() takes 1 or 2 arguments")
    return args


def gen_enumerate_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # Evaluate iterable before start (CPython order); keep frozen seed order only
    # under --mode=canonical (single_evaluation=False) for oracle replay.
    args: list[Node] = enumerate_effective_args(n)
    estart: int = -1
    if not m.policy.single_evaluation:
        estart = e_const_int(m, f, 0)
        if len(args) == 2:
            st0: str = expr_type(m, env, args[1])
            if st0 != IR_INT and st0 != IR_BOOL:
                unsup("enumerate() start must be an int")
            sv0: int = gen_expr(m, f, env, args[1])
            estart = coerce(m, f, sv0, st0, IR_INT)
    se: list[str] = [""]
    # Keep empty list literal arg as list[unknown] so outer expect cannot specialize it.
    x: int = 0
    if args[0].kind == "SEQ" and args[0].head == "List" and len(args[0].kids) == 0:
        ex0: str = m.expect
        m.expect = "list[unknown]"
        x = seq_as_list_lower(m, f, env, args[0], se)
        m.expect = ex0
    else:
        x = seq_as_list_lower(m, f, env, args[0], se)
    if m.policy.single_evaluation:
        estart = e_const_int(m, f, 0)
        if len(args) == 2:
            # Pin materialized list in a temp slot across start evaluation.
            x_ty: str = "list[" + se[0] + "]"
            x_slot: int = fn_slot_new(f, x_ty)
            store_tmp_slot(m, f, x_slot, x, x_ty)
            st: str = expr_type(m, env, args[1])
            if st != IR_INT and st != IR_BOOL:
                unsup("enumerate() start must be an int")
            sv: int = gen_expr(m, f, env, args[1])
            estart = coerce(m, f, sv, st, IR_INT)
            x = e_load_slot(m, f, x_slot, x_ty)
    ty: str = "list[tuple[int, " + se[0] + "]]"
    v: int = -1
    if len(args) == 2:
        v = e_call_rt(m, f, "pa_enumerate_list_start", ty, [x, estart])
    else:
        v = e_call_rt(m, f, "pa_enumerate_list", ty, [x])
    rc_temp_push_borrowed(m, f, v)
    return v

def gen_reversed_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # Class __reversed__ and deque are unmodeled here (fail closed).
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("reversed() takes exactly one argument")
    base: str = expr_type(m, env, args[0])
    if iter_m_total(m.imports, base, "__reversed__", 0):
        rt: str = iter_m_ret(m.imports, base, "__reversed__")
        recv: int = gen_expr(m, f, env, args[0])
        rv: int = e_vcall(m, f, iter_m_slot(m.imports, base, "__reversed__"), rt, [recv])
        rc_method_result(m, f, rv, rt)
        return rv
    if classic_iter_elem_ty(m.imports, base) != "":
        # Pure iterators without __reversed__/sequence protocol must raise TypeError.
        unsup("reversed() over iterator without __reversed__: " + base)
    se: list[str] = [""]
    # Keep empty list literal arg as list[unknown].
    x: int = zip_seq_lower(m, f, env, args[0], se)
    ty: str = "list[" + se[0] + "]"
    v: int = e_call_rt(m, f, "pa_list_reversed", ty, [x])
    rc_temp_push_borrowed(m, f, v)
    return v

def for_pair_target_tys(m: IrMod, env: Env, iter_n: Node, ity: str) -> list[str]:
    # Module-level shadowing check only; f does not exist yet during inference/slot typing.
    out: list[str] = []
    if iter_n.kind == "CALL":
        fk: list[Node] = maybe_grp(iter_n, "func:")
        if len(fk) == 1 and is_name_expr(fk[0]):
            bnm: str = head_args(fk[0].head)
            args: list[Node] = maybe_grp(iter_n, "args:")
            free: bool = True
            if fn_find(m, bnm) > 0 or gfind(m, bnm) >= 0:
                free = False
            if free and bnm == "enumerate":
                if len(args) == 1:
                    sty: str = expr_type(m, env, args[0])
                    if countable_ty(sty):
                        out.append(IR_INT)
                        out.append(enum_for_elem_ty(m.imports, sty))
                        return out
                if len(args) >= 1:
                    out.append(IR_INT)
                    if args[0].kind == "SEQ" and args[0].head == "List" and len(args[0].kids) == 0:
                        out.append("unknown")
                    else:
                        out.append(enum_expr_elem_ty(m.imports, expr_type(m, env, args[0])))
                    return out
            if free and bnm == "zip" and len(args) == 2:
                aty: str = expr_type(m, env, args[0])
                bty: str = expr_type(m, env, args[1])
                if countable_ty(aty) and countable_ty(bty):
                    out.append(enum_for_elem_ty(m.imports, aty))
                    out.append(enum_for_elem_ty(m.imports, bty))
                    return out
    if ty_is_tuple_ty(ity) == 1:
        ets: list[str] = m.semantic.types.tuple_elements(ity)
        if len(ets) == 2:
            out.append(ets[0])
            out.append(ets[1])
    return out


def gen_dict_pairs_call(m: IrMod, f: IrFn, env: Env, n: Node,
                        argsd: list[Node], tyd: str) -> int:
    # Class key __hash__/__eq__ slots are unmodeled for dict(pairs) (fail closed).
    ktd2: str = m.semantic.types.dict_key(tyd)
    vtd2: str = m.semantic.types.dict_value(tyd)
    if ktd2 == "" or vtd2 == "":
        unsup("dict() pair element type")
    if ty_is_cls(m.imports, ktd2) or pymodcls_is_ty(m.imports, ktd2):
        unsup("dict() from pairs with class key (__hash__ slot not modeled)")
    sed: list[str] = [""]
    xsd: int = seq_as_list_lower(m, f, env, argsd[0], sed)
    kkd2: int = 9 if ktd2 == "big" else key_kind_of(ktd2)
    ad1: int = e_const_int(m, f, kkd2)
    ad2: int = e_const_int(m, f, own_kind_of(m.imports, ktd2))
    ad3: int = e_const_int(m, f, own_kind_of(m.imports, vtd2))
    ad4: int = e_const_int(m, f, -1)
    ad5: int = e_const_int(m, f, -1)
    dpd: int = e_call_rt(m, f, "pa_dict_from_pairs", tyd,
                         [xsd, ad1, ad2, ad3, ad4, ad5])
    mark_dict_typed(m, f, dpd, tyd)
    rc_temp_push_borrowed(m, f, dpd)
    return dpd


def classic_iter_val_list(m: IrMod, f: IrFn, v: int, ty: str) -> int:
    # Invoke __iter__ once for an already-evaluated argument and materialize via classic protocol.
    it_ty: str = iter_m_ret(m.imports, ty, "__iter__")
    return user_class_iter_to_list_v(m, f, v, ty, it_ty)


def agg_seq_ty(m: IrMod, env: Env, arg: Node) -> str:
    # Empty list literal uses list[unknown] rather than default list[int] expect.
    if arg.kind == "SEQ" and arg.head == "List" and len(arg.kids) == 0:
        return "list[unknown]"
    st: str = expr_type(m, env, arg)
    uct: str = user_iter_list_ty(m.imports, st)
    if uct != "":
        return uct
    cct: str = classic_iter_elem_ty(m.imports, st)
    if cct != "":
        return cct
    return expr_type(m, env, arg)

def gen_agg_seq(m: IrMod, f: IrFn, env: Env, arg: Node) -> int:
    # Emit empty list literal arg as typed list[unknown].
    if arg.kind == "SEQ" and arg.head == "List" and len(arg.kids) == 0:
        ex: str = m.expect
        m.expect = "list[unknown]"
        v: int = gen_expr(m, f, env, arg)
        m.expect = ex
        return v
    st: str = expr_type(m, env, arg)
    if user_iter_list_ty(m.imports, st) != "":
        return user_iter_to_list(m, f, env, arg, st)
    if classic_iter_elem_ty(m.imports, st) != "":
        return user_class_iter_to_list(m, f, env, arg, st)
    return gen_expr(m, f, env, arg)


def sum_num_domain(et: str) -> str:
    # sum keeps float/big domains; other numeric/non-numeric elements accumulate as int.
    if et == IR_FLOAT:
        return IR_FLOAT
    if et == "big":
        return "big"
    return IR_INT


def sum_promote_ty(res: str, st: str) -> str:
    # promote: big dominates everything; float dominates int.
    if res == "big" or st == "big":
        return "big"
    if res == IR_FLOAT or st == IR_FLOAT:
        return IR_FLOAT
    return IR_INT


def sum_effective_args(n: Node) -> list[Node]:
    # sum(iterable, /, start=0): start may be positional or keyword.
    args: list[Node] = maybe_grp(n, "args:")
    sk: Node = builtin_single_keyword(n, "sum", "start")
    if sk.kind != "":
        if len(args) == 2:
            unsup("sum() got multiple values for argument 'start'")
        if len(args) != 1:
            unsup("sum argument count")
        out: list[Node] = [args[0], sk]
        return out
    if len(args) < 1 or len(args) > 2:
        unsup("sum argument count")
    return args


def sum_builtin_ret_ty(m: IrMod, env: Env, n: Node) -> str:
    args: list[Node] = sum_effective_args(n)
    st: str = expr_type(m, env, args[0])
    res: str = sum_num_domain(seq_elem_ty_l(m.imports, st))
    if ty_is_tuple_ty(st) == 1:
        ets: list[str] = m.semantic.types.tuple_elements(st)
        if len(ets) > 0 and not (len(ets) == 2 and ets[1] == "..."):
            res = sum_num_domain(ets[0])
            ti: int = 1
            while ti < len(ets):
                res = sum_promote_ty(res, sum_num_domain(ets[ti]))
                ti += 1
    if len(args) == 2:
        at: str = expr_type(m, env, args[1])
        res = sum_promote_ty(res, at)
    return res


def sum_hetero_tuple(m: IrMod, f: IrFn, env: Env, args: list[Node],
                     seq_ty: str, ets: list[str], acc_ty: str) -> int:
    # Unroll heterogeneous fixed-tuple sum so each slot is read with its own type.
    seqv: int = gen_agg_seq(m, f, env, args[0])
    seq_slot: int = fn_slot_new(f, seq_ty)
    store_tmp_slot(m, f, seq_slot, seqv, seq_ty)
    startv: int = 0
    if acc_ty == IR_FLOAT:
        startv = e_const_float(m, f, 0.0)
    elif acc_ty == "big":
        startv = e_const_big(m, f, "0")
    else:
        startv = e_const_int(m, f, 0)
    if len(args) == 2:
        stb: str = expr_type(m, env, args[1])
        svb: int = gen_expr(m, f, env, args[1])
        startv = coerce(m, f, svb, stb, acc_ty)
    acc_slot: int = fn_slot_new(f, acc_ty)
    store_tmp_slot(m, f, acc_slot, startv, acc_ty)
    sv: int = e_load_slot(m, f, seq_slot, seq_ty)
    ti: int = 0
    while ti < len(ets):
        ev: int = e_index_get(m, f, sv, e_const_int(m, f, ti), ets[ti])
        evc: int = coerce(m, f, ev, ets[ti], acc_ty)
        if acc_ty == "big":
            bcur: int = e_load_slot(m, f, acc_slot, acc_ty)
            badd: int = e_call_rt(m, f, "pa_big_add", "big", [bcur, evc])
            e_store_slot(m, f, acc_slot, badd)
            rc_dec(m, f, bcur)
        else:
            cur: int = e_load_slot(m, f, acc_slot, acc_ty)
            addv: int = e_bin_ty(m, f, "add", acc_ty, cur, evc)
            store_tmp_slot(m, f, acc_slot, addv, acc_ty)
        ti += 1
    return e_load_slot(m, f, acc_slot, acc_ty)


def sum_generator(m: IrMod, f: IrFn, env: Env, args: list[Node], gt: str, acc: str) -> int:
    # Build generator and evaluate start before consuming items (no length or index).
    et: str = generator_elem_ty(gt)
    if (et != IR_INT and et != IR_BOOL and et != IR_FLOAT) or acc == "big":
        unsup("sum generator element type " + et)
    it: int = gen_expr(m, f, env, args[0])
    src: int = fn_slot_new(f, gt)
    store_gen_slot(m, f, src, it, gt)
    init: int = -1
    if len(args) == 2:
        sty: str = expr_type(m, env, args[1])
        if sty != IR_INT and sty != IR_BOOL and sty != IR_FLOAT:
            unsup("sum generator start " + sty)
        init = coerce(m, f, gen_expr(m, f, env, args[1]), sty, acc)
    elif acc == IR_FLOAT:
        init = e_const_float(m, f, 0.0)
    else:
        init = e_const_int(m, f, 0)
    total: int = fn_slot_new(f, acc)
    e_store_slot(m, f, total, init)
    ok: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, ok, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "sum.gen.next")
    body: int = fn_new_block(f, "sum.gen.body")
    done: int = fn_new_block(f, "sum.gen.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    v: int = e_call_rt(m, f, "pa_gen_next_opt", "unknown",
                       [e_load_slot(m, f, src, gt), e_slot_addr(m, f, ok)])
    e_branch(m, f, e_load_slot(m, f, ok, IR_INT), body, done)
    fn_switch(f, body)
    add: int = coerce(m, f, e_mov(m, f, v, et), et, acc)
    e_store_slot(m, f, total, e_bin_ty(m, f, "add", acc, e_load_slot(m, f, total, acc), add))
    e_jump(m, f, cond)
    fn_switch(f, done)
    return e_load_slot(m, f, total, acc)
