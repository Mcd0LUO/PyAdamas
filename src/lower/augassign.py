# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

AUGMENTED_OPERATORS: dict[str, str] = {
    "+=": "add", "-=": "sub", "*=": "mul", "/=": "div",
    "//=": "floordiv", "%=": "mod", "**=": "pow",
    "&=": "and", "|=": "or", "^=": "xor", "<<=": "shl", ">>=": "shr",
}

def aug_bin_kind(op: str) -> str:
    kind: str = AUGMENTED_OPERATORS.get(op, "")
    if not kind:
        unsup("augassign op " + op)
    return kind

def aug_bin_sym(op: str) -> str:
    return op[0:len(op) - 1]

def aug_result_ty(op: str, cur: str, vt: str) -> str:
    sym: str = aug_bin_sym(op)
    if sym == "/":
        return IR_FLOAT
    if cur == "big" or vt == "big":
        return "big"
    if cur == IR_FLOAT or vt == IR_FLOAT:
        return IR_FLOAT
    return IR_INT

def aug_widen_one(op: str, cur: str, vt: str) -> str:
    # Monotonic widening only: int/bool -> float/big, int -> big.
    if cur == "" or cur == "unknown" or vt == "" or vt == "unknown":
        return cur
    nw: str = aug_result_ty(op, cur, vt)
    if nw == cur:
        return cur
    if (cur == IR_INT or cur == IR_BOOL) and (nw == IR_FLOAT or nw == "big"):
        return nw
    return cur

def aug_widen_target(m: IrMod, env: Env, tg: Node, vt: str, op: str) -> None:
    if vt in ("", "unknown"):
        return
    if is_name_expr(tg):
        nm: str = head_args(tg.head)
        vi: int = env.find(nm)
        if vi >= 0:
            nw0: str = aug_widen_one(op, env.tys[vi], vt)
            if nw0 != env.tys[vi]:
                env.set(nm, nw0)
            return
        gi: int = gfind(m, nm)
        if gi >= 0:
            nw1: str = aug_widen_one(op, m.globals_t[gi], vt)
            if nw1 != m.globals_t[gi]:
                m.globals_t[gi] = nw1
        return
    if is_attribute_expr(tg):
        attr: str = tg.head[11:len(tg.head) - 1]
        bt: str = expr_type(m, env, tg.kids[0])
        ci: int = cls_find(m.imports, bt)
        if ci < 0:
            return
        fi: int = cls_field_find(m.imports.registry.items[ci], attr)
        if fi < 0:
            return
        nwf: str = aug_widen_one(op, m.imports.registry.items[ci].field_tys[fi], vt)
        if nwf != m.imports.registry.items[ci].field_tys[fi]:
            m.imports.registry.items[ci].field_tys[fi] = nwf
        return
    if tg.kind == "BIN" and tg.head == "Subscript" and len(tg.kids) == 2:
        base: Node = tg.kids[0]
        if not is_name_expr(base):
            return
        nm2: str = head_args(base.head)
        bt2: str = expr_type(m, env, base)
        vi2: int = env.find(nm2)
        if vi2 < 0:
            return
        nw2: str = aug_widen_container(m.imports, bt2, vt)
        if nw2 != "" and nw2 != bt2:
            env.set(nm2, nw2)
        return

def aug_widen_container(scope_ctx: PyImportContext, cty: str, vt: str) -> str:
    if ty_is_list_ty(cty) == 1:
        et: str = scope_ctx.semantic.types.list_element(cty)
        nwe: str = aug_widen_one("+=", et, vt)
        if nwe != et and nwe != "":
            return "list[" + nwe + "]"
        return ""
    if ty_is_dict_ty(cty):
        kt: str = scope_ctx.semantic.types.dict_key(cty)
        vte: str = scope_ctx.semantic.types.dict_value(cty)
        nwv: str = aug_widen_one("+=", vte, vt)
        if nwv != vte and nwv != "":
            return "dict[" + kt + ", " + nwv + "]"
        return ""
    return ""


def sub_assign_widen(m: IrMod, env: Env, st: Node, vt: str) -> None:
    # Subscript assignment widens container element slots (e.g. c[1] = 0.5).
    if vt in ("", "unknown"):
        return
    tg: Node = Node()
    j: int = 0
    while j < len(st.groups):
        if st.groups[j].label == "target:":
            tg = st.groups[j].kids[0]
        j += 1
    if tg.kind != "BIN" or tg.head != "Subscript" or len(tg.kids) != 2:
        return
    base: Node = tg.kids[0]
    if not is_name_expr(base):
        return
    nm: str = head_args(base.head)
    vi: int = env.find(nm)
    if vi < 0:
        return
    nw: str = aug_widen_container(m.imports, env.tys[vi], vt)
    if nw != "" and nw != env.tys[vi]:
        env.set(nm, nw)

def aug_widen_global(m: IrMod, env: Env, tg: Node, vt: str, op: str) -> None:
    if vt in ("", "unknown"):
        return
    if is_name_expr(tg):
        nm: str = head_args(tg.head)
        gi: int = gfind(m, nm)
        if gi >= 0:
            nw: str = aug_widen_one(op, m.globals_t[gi], vt)
            if nw != m.globals_t[gi]:
                m.globals_t[gi] = nw
                env.set(nm, nw)
        return
    if tg.kind == "BIN" and tg.head == "Subscript" and len(tg.kids) == 2:
        base: Node = tg.kids[0]
        if is_name_expr(base):
            nm2: str = head_args(base.head)
            gi2: int = gfind(m, nm2)
            if gi2 >= 0:
                bt2: str = m.globals_t[gi2]
                nw2: str = aug_widen_container(m.imports, bt2, vt)
                if nw2 != "" and nw2 != bt2:
                    m.globals_t[gi2] = nw2
                    env.set(nm2, nw2)
        return
    aug_widen_target(m, env, tg, vt, op)

def aug_prescan_stmts(m: IrMod, env: Env, stmts: list[Node]) -> None:
    # Pre-scan augassign widening before lowering bodies so globals/fields see final types.
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h.startswith("AugAssign("):
                tg: Node = grp(st, "target:")[0]
                val: Node = grp(st, "value:")[0]
                vt: str = expr_type(m, env, val)
                aug_widen_target(m, env, tg, vt, h[10:len(h) - 1])
        elif k == "FUNCDEF":
            pn: list[str] = abi_param_names(st)
            fi: int = fn_find(m, head_args(st.head))
            env2: Env = Env()
            if fi > 0:
                pt: list[str] = m.fn_info[fi - 1].params
                ai: int = 0
                while ai < len(pn) and ai < len(pt):
                    env2.set(pn[ai], pt[ai])
                    ai += 1
            try:
                aug_prescan_stmts(m, env2, grp(st, "body:"))
            except ValueError:
                pass
        elif k == "CLASSDEF":
            # Populate self=<class> and other params as unknown for method field widening.
            cnm: str = head_args(st.head)
            bs: list[Node] = grp(st, "body:")
            bi: int = 0
            while bi < len(bs):
                mth: Node = bs[bi]
                if mth.kind == "FUNCDEF":
                    envm: Env = Env()
                    pnm: list[str] = abi_param_names(mth)
                    pi: int = 0
                    while pi < len(pnm):
                        envm.set(pnm[pi], "unknown")
                        pi += 1
                    if pnm:
                        envm.set(pnm[0], cnm)
                    try:
                        aug_prescan_stmts(m, envm, grp(mth, "body:"))
                    except ValueError:
                        pass
                bi += 1
        elif k in ("IF", "WHILE", "FOR", "TRY", "WITH", "MATCH"):
            gi: int = 0
            while gi < len(st.groups):
                lab: str = st.groups[gi].label
                if (lab == "" or lab == "body:" or lab == "orelse:" or lab.startswith("except ") or
                        lab == "finally:"):
                    aug_prescan_stmts(m, env, st.groups[gi].kids)
                gi += 1
            if k == "TRY":
                aug_prescan_stmts(m, env, st.elsebody)
        i += 1

def aug_prescan_module(m: IrMod, body: list[Node]) -> None:
    try:
        aug_prescan_stmts(m, Env(), body)
    except ValueError:
        pass

def environ_augassign(m: IrMod, f: IrFn, env: Env, tg: Node, val: Node, op: str) -> None:
    # Evaluate os.environ[k] key once, retain it across RHS allocation, read, compute, write back.
    if op != "+=" and op != "*=":
        unsup("os.environ subscript augassign op " + op)
    vty: str = expr_type(m, env, val)
    kty: str = expr_type(m, env, tg.kids[1])
    kv: int = gen_expr(m, f, env, tg.kids[1])
    kv = coerce(m, f, kv, kty, IR_STR)
    # Retain an extra key ref on temp stack to survive subsequent allocations.
    print_pin(m, f, kv, IR_STR)
    cur: int = e_call_rt(m, f, "pa_os_environ_get_req", IR_STR, [kv])
    rc_temp_push_borrowed(m, f, cur)
    rv: int = gen_expr(m, f, env, val)
    res: int = -1
    if op == "+=":
        if vty != IR_STR:
            unsup("os.environ += rhs must be str")
        res = e_call_rt(m, f, "pa_str_concat", IR_STR, [cur, rv])
    else:
        if vty != IR_INT and vty != IR_BOOL:
            unsup("os.environ *= rhs must be int")
        rv = coerce(m, f, rv, vty, IR_INT)
        res = e_call_rt(m, f, "pa_str_repeat", IR_STR, [cur, rv])
    rc_temp_push_borrowed(m, f, res)
    e_call_rt_void(m, f, "pa_os_environ_set", [kv, res])


def gen_augassign(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    h: str = n.head
    op: str = h[10:len(h) - 1]
    tg: Node = grp(n, "target:")[0]
    if (tg.kind == "BIN" and tg.head == "Subscript" and len(tg.kids) == 2 and
            not is_slice_node(tg.kids[1]) and mod_is_environ_ref(m.imports, tg.kids[0])):
        # Intercept before aug_target snapshots the base into AUG_VALUE so writes hit real env.
        environ_augassign(m, f, env, tg, grp(n, "value:")[0], op)
        return
    if tg.kind == "BIN" and (tg.head[0:11] == "Attribute(." or tg.head == "Subscript"):
        tg = aug_target(m, f, env, tg)
    elif not is_name_expr(tg):
        unsup("non-name augassign target")
    tty: str = expr_type(m, env, tg)
    val: Node = grp(n, "value:")[0]
    vty: str = expr_type(m, env, val)
    if ty_is_set_ty(tty) or ty_is_dict_ty(tty):
        gen_augassign_keyed(m, f, env, n, tg, tty)
        return
    if ty_is_list_ty(tty) == 1:
        if not m.policy.single_evaluation and tg.head == "Subscript" and is_slice_node(tg.kids[1]):
            unsup("list augassign on slice target")
        if op == "+=":
            if ty_is_list_ty(vty) == 0 and ty_is_tuple_ty(vty) == 0:
                unsup("list augassign rhs " + vty)
        elif op == "*=":
            if vty != IR_INT and vty != IR_BOOL:
                unsup("list augassign rhs " + vty)
        else:
            unsup("augassign on list: " + op)
        cur0: int = aug_read(m, f, env, tg)
        rv0: int = gen_expr(m, f, env, val)
        if op == "+=":
            e_call_rt_void(m, f, "pa_list_extend", [cur0, rv0])
        else:
            rv0 = coerce(m, f, rv0, vty, IR_INT)
            e_call_rt_void(m, f, "pa_list_inplace_repeat", [cur0, rv0])
        if m.policy.single_evaluation and aug_writeback(f, tg):
            gen_assign_to(m, f, env, tg, cur0, tty)
        return
    if m.policy.single_evaluation and (tty == IR_STR or tty == "bytes"):
        aug_text(m, f, env, tg, val, tty, vty, op)
        return
    if ptr_augassign_gen(m, f, env, tg, val, tty, vty, op):
        return
    if tty == IR_STR:
        # concat/repeat return one owned reference. Move it to the destination.
        if op not in ("+=", "*="):
            unsup("augassign on str: " + op)
        if tg.kind != "LEAF":
            # Writeback re-evaluates base and subscript; allow only side-effect-free forms.
            if (tg.head != "Subscript" or len(tg.kids) != 2 or
                    tg.kids[0].head[0:5] != "Name(" or tg.kids[1].kind != "LEAF" or
                    val.kind != "LEAF"):
                unsup("complex str augassign target or rhs")
            if op == "+=":
                if vty != IR_STR:
                    unsup("augassign str rhs " + vty)
            elif vty != IR_INT and vty != IR_BOOL:
                unsup("augassign str rhs " + vty)
            a2: int = gen_expr(m, f, env, tg)
            b2: int = gen_expr(m, f, env, val)
            v2: int = -1
            if op == "*=":
                b2 = coerce(m, f, b2, vty, IR_INT)
                v2 = e_call_rt(m, f, "pa_str_repeat", IR_STR, [a2, b2])
            else:
                v2 = e_call_rt(m, f, "pa_str_concat", IR_STR, [a2, b2])
            rc_temp_push(m, f, v2)
            gen_assign_to(m, f, env, tg, v2, IR_STR)
            return
        nm: str = head_args(tg.head)
        if op == "+=":
            if vty != IR_STR:
                unsup("augassign str rhs " + vty)
        elif vty != IR_INT and vty != IR_BOOL:
            unsup("augassign str rhs " + vty)
        sl: int = fn_slot_find(f, nm)
        if sl >= 0:
            a1: int = gen_expr(m, f, env, tg)
            b1: int = gen_expr(m, f, env, val)
            if op == "*=":
                b1 = coerce(m, f, b1, vty, IR_INT)
                v1: int = e_call_rt(m, f, "pa_str_repeat", IR_STR, [a1, b1])
            else:
                v1 = e_call_rt(m, f, "pa_str_concat", IR_STR, [a1, b1])
            if not m.policy.single_evaluation:
                rc_inc(m, f, v1)
            old1: int = e_load_slot(m, f, sl, IR_STR)
            e_store_slot(m, f, sl, v1)
            rc_dec(m, f, old1)
            return
        gi: int = gfind(m, nm)
        if gi < 0:
            unsup("augassign to unknown global " + nm)
        a: int = gen_expr(m, f, env, tg)
        b: int = gen_expr(m, f, env, val)
        if op == "*=":
            b = coerce(m, f, b, vty, IR_INT)
            v0: int = e_call_rt(m, f, "pa_str_repeat", IR_STR, [a, b])
        else:
            v0 = e_call_rt(m, f, "pa_str_concat", IR_STR, [a, b])
        if not m.policy.single_evaluation:
            rc_inc(m, f, v0)
        old: int = e_load_global(m, f, gi, IR_STR)
        e_store_global_raw(m, f, gi, v0)
        rc_dec(m, f, old)
        return
    if tty == "bytes":
        if op not in ("+=", "*="):
            unsup("augassign on bytes: " + op)
        if tg.kind != "LEAF":
            if is_attribute_expr(tg):
                ab0: int = gen_expr(m, f, env, tg)
                bb0: int = gen_expr(m, f, env, val)
                vb0: int = -1
                if op == "*=":
                    bb0 = coerce(m, f, bb0, vty, IR_INT)
                    vb0 = e_call_rt(m, f, "pa_bytes_repeat", "bytes", [ab0, bb0])
                else:
                    vb0 = e_call_rt(m, f, "pa_bytes_concat", "bytes", [ab0, bb0])
                if m.policy.single_evaluation:
                    rc_temp_push(m, f, vb0)
                gen_assign_to(m, f, env, tg, vb0, "bytes")
                return
            unsup("bytes augassign on non-name target")
        nmb: str = head_args(tg.head)
        if op == "+=":
            if vty != "bytes":
                unsup("augassign bytes rhs " + vty)
        elif vty != IR_INT and vty != IR_BOOL:
            unsup("augassign bytes rhs " + vty)
        slb: int = fn_slot_find(f, nmb)
        if slb >= 0:
            ab: int = gen_expr(m, f, env, tg)
            bb: int = gen_expr(m, f, env, val)
            if op == "*=":
                bb = coerce(m, f, bb, vty, IR_INT)
                vb: int = e_call_rt(m, f, "pa_bytes_repeat", "bytes", [ab, bb])
            else:
                vb = e_call_rt(m, f, "pa_bytes_concat", "bytes", [ab, bb])
            if not m.policy.single_evaluation:
                rc_inc(m, f, vb)
            oldb: int = e_load_slot(m, f, slb, "bytes")
            e_store_slot(m, f, slb, vb)
            rc_dec(m, f, oldb)
            return
        gib: int = gfind(m, nmb)
        if gib < 0:
            unsup("augassign to unknown global " + nmb)
        ag: int = gen_expr(m, f, env, tg)
        bg: int = gen_expr(m, f, env, val)
        if op == "*=":
            bg = coerce(m, f, bg, vty, IR_INT)
            vg: int = e_call_rt(m, f, "pa_bytes_repeat", "bytes", [ag, bg])
        else:
            vg = e_call_rt(m, f, "pa_bytes_concat", "bytes", [ag, bg])
        if not m.policy.single_evaluation:
            rc_inc(m, f, vg)
        oldg: int = e_load_global(m, f, gib, "bytes")
        e_store_global_raw(m, f, gib, vg)
        rc_dec(m, f, oldg)
        return
    if tty == IR_FLOAT:
        # Unbox once; canonical text repeats the conversion.
        bop0: str = aug_bin_kind(op)
        if bop0 not in ("add", "sub", "mul", "div", "floordiv", "mod", "pow"):
            unsup("float augassign op " + op)
        cur0: int = gen_expr(m, f, env, tg)
        rv0: int = gen_expr(m, f, env, val)
        if vty == "unknown":
            rv0 = e_call_rt(m, f, "pa_any_to_f64", IR_FLOAT, [rv0])
        elif vty == IR_INT or vty == IR_BOOL:
            rv0 = coerce(m, f, rv0, vty, tty)
        elif vty != IR_FLOAT:
            unsup("augassign rhs type " + vty)
        cur0 = coerce(m, f, cur0, tty, IR_FLOAT)
        if not m.policy.single_evaluation:
            rv0 = coerce(m, f, rv0, vty, IR_FLOAT)
        r1: int = numeric_bin(m, f, bop0, IR_FLOAT, cur0, rv0)
        gen_assign_to(m, f, env, tg, r1, IR_FLOAT)
        return
    if tty == "big":
        sym: str = op[0:len(op) - 1]
        rfn: str = big_bin_rt(sym)
        cur1: int = aug_read(m, f, env, tg)
        rv1: int = gen_expr(m, f, env, val)
        cur1 = coerce(m, f, cur1, "big", "big")
        rv1 = coerce(m, f, rv1, vty, "big")
        rty1: str = "big"
        if sym == "/":
            rty1 = IR_FLOAT
        rbig: int = e_call_rt(m, f, rfn, rty1, [cur1, rv1])
        if rty1 == "big":
            rc_temp_push(m, f, rbig)
        gen_assign_to(m, f, env, tg, rbig, rty1)
        return
    if (ty_is_cls(m.imports, tty) or ty_is_cls(m.imports, vty) or
            pymodcls_is_ty(m.imports, tty) or pymodcls_is_ty(m.imports, vty)):
        # Class augmented assignment prefers __i<op>__, then forward dunder, then reflected dunder.
        da: list[str] = gen_dunder_aug(m, f, env, tg, tty, val, vty, op)
        if da:
            rv_aug: int = int(da[0])
            rt_aug: str = da[1]
            aug_dunder_retype(m, f, env, tg, tty, rt_aug)
            gen_assign_to(m, f, env, tg, rv_aug, rt_aug)
            return
    if tty != IR_INT and not is_fixed_wide_ty(tty):
        unsup("augassign on " + tty)
    if vty != IR_INT and vty != IR_BOOL and vty != "unknown" and not is_fixed_wide_ty(vty):
        unsup("augassign rhs type " + vty)
    cur: int = gen_expr(m, f, env, tg)
    rv: int = gen_expr(m, f, env, val)
    # Coerce operands to target type (including fixed ints such as u64) before emitting binop.
    nty: str = tty
    cur = coerce(m, f, cur, tty, nty)
    rv = coerce(m, f, rv, vty, nty)
    r: int = e_bin_ty(m, f, aug_bin_kind(op), nty, cur, rv)
    gen_assign_to(m, f, env, tg, r, nty)

def environ_del_target(m: IrMod, tg: Node) -> bool:
    if tg.kind != "BIN" or tg.head != "Subscript" or len(tg.kids) != 2:
        return False
    if is_slice_node(tg.kids[1]):
        return False
    return mod_is_environ_ref(m.imports, tg.kids[0])


def environ_del_one(m: IrMod, f: IrFn, env: Env, tg: Node) -> None:
    # Lower del os.environ[k] via a private native call preserving the module alias;
    # key is evaluated once.
    call: Node = new_node("CALL", "Call")
    call.line = tg.line
    fn: Node = new_node("BIN", "Attribute(._environ_unset)")
    fn.line = tg.line
    fn.kids.append(tg.kids[0].kids[0])
    one_group(call, "func:", fn)
    one_group(call, "args:", tg.kids[1])
    est: Node = new_node("BIN", "ExprStmt")
    est.line = tg.line
    est.kids.append(call)
    gen_stmt(m, f, env, est)


def gen_stmts(m: IrMod, f: IrFn, env: Env, stmts: list[Node]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "BIN" and st.head == "Delete":
            has_env: bool = False
            j: int = 0
            while j < len(st.kids):
                if environ_del_target(m, st.kids[j]):
                    has_env = True
                j += 1
            if has_env:
                # Process del targets left-to-right in source order.
                j = 0
                while j < len(st.kids):
                    tg: Node = st.kids[j]
                    if environ_del_target(m, tg):
                        environ_del_one(m, f, env, tg)
                    else:
                        one: Node = new_node("BIN", "Delete")
                        one.line = st.line
                        one.kids.append(tg)
                        gen_stmt(m, f, env, one)
                    j += 1
                i += 1
                continue
        gen_stmt(m, f, env, st)
        i += 1

def narrow_opt_exc(m: IrMod, env: Env, cond: Node) -> list[str]:
    # Flow-sensitive narrowing for Optional exception vars on 'is None' / 'is not None'.
    # Returns [name, ty_then, ty_else] or [].
    if cond.kind != "CMP" or len(cond.labels) != 1 or len(cond.kids) != 2:
        return []
    op: str = cond.labels[0]
    if op not in ("is", "is not"):
        return []
    a: Node = cond.kids[0]
    b: Node = cond.kids[1]
    nm: str = ""
    other: Node = Node()
    if is_name_expr(a):
        nm = head_args(a.head)
        other = b
    elif is_name_expr(b):
        nm = head_args(b.head)
        other = a
    else:
        return []
    if other.kind != "LEAF" or other.head[0:9] != "Constant(":
        return []
    if const_inner(other.head) != "None":
        return []
    vi: int = env.find(nm)
    if vi >= 0:
        if env.tys[vi] != IR_EXC_OPT:
            return []
    else:
        gi: int = gfind(m, nm)
        if gi < 0 or m.globals_t[gi] != IR_EXC_OPT:
            return []
    out: list[str] = []
    out.append(nm)
    if op == "is":
        out.append(IR_NONE)
        out.append(IR_EXC)
    else:
        out.append(IR_EXC)
        out.append(IR_NONE)
    return out

def narrow_push(env: Env, nm: str, ty: str) -> list[str]:
    # Returns [was_local, saved_ty] (was_local=0 means newly added env entry).
    vi: int = env.find(nm)
    if vi >= 0:
        out: list[str] = ["1"]
        out.append(env.tys[vi])
        env.set(nm, ty)
        return out
    env.set(nm, ty)
    out2: list[str] = ["0", ""]
    return out2
