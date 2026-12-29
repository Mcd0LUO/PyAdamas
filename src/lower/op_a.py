# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
def gen_big_compare(m: IrMod, f: IrFn, env: Env, n: Node, kind: str,
                    lt: str, rt: str) -> int:
    # Preserve the operand domains until the exact comparison is selected.
    exp: str = m.expect
    m.expect = ""
    ct_a: str = lt
    ct_b: str = rt
    a: int = -1
    b: int = -1
    if is_u64_const_leaf(n.kids[0]) and lt == "u64":
        ct_a = "big"
        a = gen_big_value(m, f, env, n.kids[0])
    else:
        a = gen_expr(m, f, env, n.kids[0])
    if is_u64_const_leaf(n.kids[1]) and rt == "u64":
        ct_b = "big"
        b = gen_big_value(m, f, env, n.kids[1])
    else:
        b = gen_expr(m, f, env, n.kids[1])
    m.expect = exp
    return big_compare_values(m, f, kind, a, b, ct_a, ct_b)


def mixed_int_float(m: IrMod, left: str, right: str) -> bool:
    # The frozen seed format predates exact mixed comparisons.
    if not m.policy.numeric_protocol:
        return False
    return ((left == IR_FLOAT and right in (IR_INT, "i64", "u64")) or
            (right == IR_FLOAT and left in (IR_INT, "i64", "u64")))


def integer_float_compare(m: IrMod, f: IrFn, kind: str, a: int, b: int,
                          lt: str, rt: str) -> int:
    # Reflect the comparison, not the evaluation order or the unordered code.
    left_int: bool = lt != IR_FLOAT
    iv: int = a if left_int else b
    fv: int = b if left_int else a
    it: str = lt if left_int else rt
    if it == "u64":
        iv = big_from_u64(m, f, iv)
    sym: str = "pa_big_cmp_f64" if it in ("big", "u64") else "pa_num_cmp_i64_f64"
    cv: int = e_call_rt(m, f, sym, IR_INT, [iv, fv])
    zero: int = e_const_int(m, f, 0)
    if kind in ("eq", "ne"):
        return e_cmp(m, f, kind, cv, zero)
    ordk: str = kind if left_int else reflected_kind(kind)
    hit: int = e_cmp(m, f, ordk, cv, zero)
    ordered: int = e_cmp(m, f, "ne", cv, e_const_int(m, f, -2))
    return e_bin_ty(m, f, "and", IR_BOOL, hit, ordered)


def big_compare_values(m: IrMod, f: IrFn, kind: str, a: int, b: int,
                       lt: str, rt: str) -> int:
    if m.policy.numeric_protocol and (is_dyn_ty(lt) or is_dyn_ty(rt)):
        op: int = e_const_int(m, f, any_cmp_code(kind))
        da: int = e_const_int(m, f, any_cmp_desc(m.imports, lt))
        db: int = e_const_int(m, f, any_cmp_desc(m.imports, rt))
        return e_call_rt(m, f, "pa_any_cmp", IR_BOOL, [op, a, b, da, db])
    if lt == IR_FLOAT or rt == IR_FLOAT:
        return integer_float_compare(m, f, kind, a, b, lt, rt)
    a = coerce(m, f, a, lt, "big")
    b = coerce(m, f, b, rt, "big")
    cv2: int = e_call_rt(m, f, "pa_big_cmp", IR_INT, [a, b])
    return e_cmp(m, f, kind, cv2, e_const_int(m, f, 0))


def any_arith_code(op: str) -> int:
    # any_arith_op (matches PA_ANY_ARITH in runtime/rt_any.c).
    if op == "+":
        return 0
    if op == "-":
        return 1
    if op == "*":
        return 2
    if op == "/":
        return 3
    if op == "//":
        return 4
    if op == "%":
        return 5
    unsup("unknown-domain arithmetic op " + op)
    return -1


def any_big_binary_code(op: str) -> int:
    # Opcodes of lower_any_big_binary (PA_ANY_BIG_*, rt_any.c):
    # & | ^ ** << >> in the unknown domain use pa_any_big_binary when needs_dynamic_big.
    if op == "&":
        return 0
    if op == "|":
        return 1
    if op == "^":
        return 2
    if op == "**":
        return 3
    if op == "<<":
        return 4
    if op == ">>":
        return 5
    return -1


def any_big_desc(imports_ctx: PyImportContext, t: str) -> int:
    # desc for lower_any_big_binary: u64 operands use 'u' (unsigned semantics),
    # others same as any_desc (affects -O0 IR shape only; asm recomputes tags by vreg type).
    if t == "u64":
        return 117
    return any_desc_of(imports_ctx, t)


def any_cmp_code(kind: str) -> int:
    # any_cmp_op (Eq/Ne/Lt/Le/Gt/Ge -> 0..5).
    i: int = relation_kind(kind)
    if i >= 0:
        return RELATIONS[i].dynamic
    unsup("unknown-domain comparison op " + kind)
    return -1


def any_cmp_prep(m: IrMod, f: IrFn, v: int, t: str) -> int:
    # None/bool operands in unknown comparisons are boxed first; the descriptor becomes unknown.
    if t == IR_NONE or t == IR_BOOL:
        return coerce(m, f, v, t, "unknown")
    return v


def any_cmp_desc(imports_ctx: PyImportContext, t: str) -> int:
    if t == IR_NONE or t == IR_BOOL:
        return any_desc_of(imports_ctx, "unknown")
    return any_desc_of(imports_ctx, t)


def any_desc_of(imports_ctx: PyImportContext, t: str) -> int:
    # Static domain descriptor ('x' unknown / 'f' float / 's' str /
    # 'b' big / 'i' int,bool,None / 'o' other heap).
    if t in ("", "unknown") or ty_opt_inner(t) == "unknown":
        return 120
    if t == IR_FLOAT:
        return 102
    if t == IR_STR:
        return 115
    if t == "big":
        return 98
    if t == IR_INT or t == IR_BOOL or t == IR_NONE:
        return 105
    if is_heap(imports_ctx, t) == 1:
        return 111
    return 105


# Operator dunders of user/module classes (static type surface).
# dunder_binop_ret / dunder_unary_ret: when a class instance has a unary/binary
# dunder, the expression's static type is the declared return type. The lowering
# (lower_op.gen_dunder_binop / gen_dunder_unary) uses the same criteria to emit vcall.
def dunder_binop_names(op: str) -> list[str]:
    # [forward name, reflected name] (dunder_binop_ret table: + - * / // % **).
    if op == "+":
        return ["__add__", "__radd__"]
    if op == "-":
        return ["__sub__", "__rsub__"]
    if op == "*":
        return ["__mul__", "__rmul__"]
    if op == "/":
        return ["__truediv__", "__rtruediv__"]
    if op == "//":
        return ["__floordiv__", "__rfloordiv__"]
    if op == "%":
        return ["__mod__", "__rmod__"]
    if op == "**":
        return ["__pow__", "__rpow__"]
    if op == "@":
        return ["__matmul__", "__rmatmul__"]
    return []


def dunder_lk_sig_ok(scope_ctx: PyImportContext, ci: Cls, mi: int, nargs: int) -> bool:
    # Signature criteria for dunder_call (plain method, no *args/**kwargs,
    # positional param count = self + nargs); the caller checks the return type.
    ow: int = ci.lk_owner[mi]
    oi: int = ci.lk_own[mi]
    if ow < 0 or oi < 0 or ow >= len(scope_ctx.registry.items):
        return False
    if oi >= len(scope_ctx.registry.items[ow].method_meta):
        return False
    meta: list[int] = scope_ctx.registry.items[ow].method_meta[oi]
    if len(meta) < 4:
        return False
    if meta[0] != nargs or meta[1] != 0 or meta[2] != 0 or meta[3] != 0:
        return False
    return len(ci.lk_ptys[mi]) == nargs + 1


def pm_cls_assignable_ty(imports_ctx: PyImportContext, pt: str, aty: str) -> int:
    # Single-inheritance subset of module-class assignability (param class is
    # reachable from arg class along the base chain).
    if pt == aty:
        return 1
    ci: int = pymodcls_by_ty(imports_ctx, aty)
    if ci < 0:
        return 0
    mod: str = imports_ctx.layouts[ci].mod
    cur: int = ci
    while cur >= 0:
        if imports_ctx.layouts[cur].name == pt:
            return 1
        if pymodcls_base_ci(imports_ctx, cur) < 0:
            return 0
        cur = pymodcls_base_ci(imports_ctx, cur)
    return 0


def dunder_arg_ok(imports_ctx: PyImportContext, pt: str, aty: str) -> int:
    # Arg assignability for dunder_call: a concrete class param requires an
    # assignable arg; unknown/untyped passes (user's responsibility); non-class
    # params are not checked. An explicit union param ("Q | float", in the
    # unknown domain) passes directly (not a class); boxing is the call site's
    # coerce job (union -> unknown: float goes through pa_any_from_f64).
    if pt != "unknown" and ty_union_domain(pt) == 1:
        return 1
    if cls_find(imports_ctx, pt) >= 0:
        if aty in ("unknown", ""):
            return 1
        if cls_find(imports_ctx, aty) < 0:
            return 0
        return cls_assignable_ty(imports_ctx, pt, aty)
    if pymodcls_by_ty(imports_ctx, pt) >= 0:
        if aty in ("unknown", ""):
            return 1
        return pm_cls_assignable_ty(imports_ctx, pt, aty)
    return 1


def dunder_side_ret(imports_ctx: PyImportContext, st: str, ot: str, name: str) -> str:
    # Dunder availability + return type for one class/side; "" = no usable impl.
    ci: int = cls_find(imports_ctx, st)
    if ci >= 0:
        if imports_ctx.registry.items[ci].is_exc == 1:
            return ""
        mi: int = cls_lk_find(imports_ctx.registry.items[ci], name)
        if mi < 0 or not dunder_lk_sig_ok(imports_ctx, imports_ctx.registry.items[ci], mi, 1):
            return ""
        if dunder_arg_ok(imports_ctx, imports_ctx.registry.items[ci].lk_ptys[mi][1], ot) == 0:
            return ""
        r: str = imports_ctx.registry.items[ci].lk_rets[mi]
        if r == "":
            return "unknown"
        return r
    pci: int = pymodcls_by_ty(imports_ctx, st)
    if pci >= 0:
        row: int = pymodcls_method_row(imports_ctx, pci, name)
        if row < 0 or imports_ctx.methods[row].kind != 0:
            return ""
        if len(imports_ctx.methods[row].signature.params) != 1:
            return ""
        if imports_ctx.methods[row].signature.params[0][0:1] == "*":
            return ""
        if dunder_arg_ok(imports_ctx, imports_ctx.methods[row].signature.params[0], ot) == 0:
            return ""
        if imports_ctx.methods[row].signature.ret == "":
            return ""
        return imports_ctx.methods[row].signature.ret
    return ""


def dunder_binop_ret(imports_ctx: PyImportContext, op: str, lt: str, rt: str) -> str:
    # dunder_binop_ret: left operand's forward dunder first, then right's reflected one.
    nm: list[str] = dunder_binop_names(op)
    if not nm:
        return ""
    r: str = dunder_side_ret(imports_ctx, lt, rt, nm[0])
    if r != "":
        return r
    return dunder_side_ret(imports_ctx, rt, lt, nm[1])


def dunder_unary_name(op: str) -> str:
    # Mapping for lower_unary / typecheck UnaryOp (not does not use dunders).
    if op == "-":
        return "__neg__"
    if op == "+":
        return "__pos__"
    if op == "~":
        return "__invert__"
    return ""


class UnaryTarget:
    def __init__(self, slot: int, result: str, error: str) -> None:
        self.slot: int = slot
        self.result: str = result
        self.error: str = error


NO_UNARY_TARGET: UnaryTarget = UnaryTarget(-1, "", "")


def unary_target(imports_ctx: PyImportContext, name: str, t: str) -> UnaryTarget:
    if name == "":
        return NO_UNARY_TARGET
    ci: int = cls_find(imports_ctx, t)
    if ci >= 0:
        if imports_ctx.registry.items[ci].is_exc == 1:
            return NO_UNARY_TARGET
        mi: int = cls_lk_find(imports_ctx.registry.items[ci], name)
        if mi < 0 or not dunder_lk_sig_ok(imports_ctx, imports_ctx.registry.items[ci], mi, 0):
            return NO_UNARY_TARGET
        r: str = imports_ctx.registry.items[ci].lk_rets[mi]
        if r == "":
            r = "unknown"
        return UnaryTarget(imports_ctx.registry.items[ci].lk_slots[mi], r, "")
    pci: int = pymodcls_by_ty(imports_ctx, t)
    if pci >= 0:
        row: int = pymodcls_method_row(imports_ctx, pci, name)
        if row < 0 or imports_ctx.methods[row].kind != 0 or len(imports_ctx.methods[row].signature.params) != 0:
            return NO_UNARY_TARGET
        if imports_ctx.methods[row].signature.ret == "":
            return UnaryTarget(-1, "", "module class " + imports_ctx.layouts[pci].name + "." + name +
                               " return type not annotated")
        return UnaryTarget(imports_ctx.methods[row].slot, imports_ctx.methods[row].signature.ret, "")
    return NO_UNARY_TARGET


def dunder_unary_ret(imports_ctx: PyImportContext, name: str, t: str) -> str:
    # An unresolved annotation is diagnosed only at emission.
    target: UnaryTarget = unary_target(imports_ctx, name, t)
    return target.result


def compare_chain(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # The original (uncoerced) right value becomes the next left operand.
    # Only a true comparison reaches the block evaluating the next operand.
    end: int = fn_new_block(f, "compare.end")
    result: int = fn_slot_new(f, IR_BOOL)
    lt: str = expr_type(m, env, n.kids[0])
    a: int = gen_expr(m, f, env, n.kids[0])
    for i in range(len(n.labels)):
        pos: int = relation_token(n.labels[i])
        if pos < 0:
            unsup("comparison chain operator " + n.labels[i])
        scalar: str = RELATIONS[pos].kind
        rt: str = expr_type(m, env, n.kids[i + 1])
        b: int = gen_expr(m, f, env, n.kids[i + 1])
        hit: int = -1
        if lt == IR_STR and rt == IR_STR:
            hit = e_cmp(m, f, scalar, a, b)
        elif lt == "big" or rt == "big":
            hit = big_compare_values(m, f, scalar, a, b, lt, rt)
        elif is_dyn_ty(lt) or is_dyn_ty(rt):
            # In a chained comparison, an unknown side dispatches by runtime tag (e.g. yield send value).
            cop: int = any_cmp_code(scalar)
            ca0: int = any_cmp_prep(m, f, a, lt)
            cb0: int = any_cmp_prep(m, f, b, rt)
            cdl: int = e_const_int(m, f, any_cmp_desc(m.imports, lt))
            cdr: int = e_const_int(m, f, any_cmp_desc(m.imports, rt))
            hit = e_call_rt(m, f, "pa_any_cmp", IR_BOOL,
                            [e_const_int(m, f, cop), ca0, cb0, cdl, cdr])
        elif mixed_int_float(m, lt, rt):
            hit = integer_float_compare(m, f, scalar, a, b, lt, rt)
        elif is_num_ty(lt) == 1 and is_num_ty(rt) == 1:
            ty: str = int_promote_ty(lt, rt)
            if is_fp_ty_l(lt) or is_fp_ty_l(rt):
                ty = IR_FLOAT
            hit = e_cmp(m, f, scalar, coerce(m, f, a, lt, ty), coerce(m, f, b, rt, ty))
        else:
            unsup("comparison chain " + lt + " / " + rt)
        e_store_slot(m, f, result, hit)
        if i + 1 < len(n.labels):
            more: int = fn_new_block(f, "compare.rhs")
            e_branch(m, f, hit, more, end)
            fn_switch(f, more)
            a = b
            lt = rt
    e_jump(m, f, end)
    fn_switch(f, end)
    return e_load_slot(m, f, result, IR_BOOL)


def gen_compare(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    if len(n.labels) < 1 or len(n.kids) != len(n.labels) + 1:
        unsup("malformed comparison")
    if len(n.labels) > 1:
        return compare_chain(m, f, env, n)
    op: str = n.labels[0]
    # Constant folding of type(expr) == T / != T (-O0 shape):
    # evaluate expr (value discarded) -> const.str(expr static type name) + mov ; type
    # -> const.str(target type name) + mov ; type -> result is const bool by name equality.
    if op in ("==", "!="):
        tc0: Node = n.kids[0]
        tc1: Node = n.kids[1]
        if tc0.kind != "CALL":
            tc0 = n.kids[1]
            tc1 = n.kids[0]
        fkg: list[Node] = maybe_grp(tc0, "func:")
        if (tc0.kind == "CALL" and len(fkg) == 1 and fkg[0].kind == "LEAF" and
                fkg[0].head == "Name(type)" and tc1.kind == "LEAF" and
                tc1.head[0:5] == "Name(" and head_args(tc1.head) != "type"):
            targ: list[Node] = maybe_grp(tc0, "args:")
            if len(targ) != 1:
                unsup("type argument count")
            stt: str = expr_type(m, env, targ[0])
            snt: str = ty_static_name(stt)
            nmt: str = head_args(tc1.head)
            if snt != "" and nmt in ("int", "str", "float", "bool", "bytes", "list", "dict", "tuple"):
                gen_expr(m, f, env, targ[0])
                e1: int = e_const_str(m, f, intern_str(m, snt))
                builder_def(m, f, "type", rec_unary("mov", e1))
                e2: int = e_const_str(m, f, intern_str(m, nmt))
                builder_def(m, f, "type", rec_unary("mov", e2))
                eqv: int = 0
                if snt == nmt:
                    eqv = 1
                if op == "!=":
                    eqv = 1 - eqv
                return e_const_bool(m, f, eqv)
    if op in ("in", "not in"):
        return gen_contains(m, f, env, n, op)
    if op in ("is", "is not"):
        return gen_identity_compare(m, f, env, n, op)
    pos: int = relation_token(op)
    if pos < 0:
        unsup("comparison op " + op)
    kind: str = RELATIONS[pos].kind
    lt: str = expr_type(m, env, n.kids[0])
    rt: str = expr_type(m, env, n.kids[1])
    # type object comparison (type(x) == int etc.) folds by static type name.
    if lt == "type" or rt == "type":
        if lt != "type" or rt != "type":
            unsup("type comparison with " + lt + "/" + rt)
        return gen_type_compare(m, f, env, n, kind)
    if op in ("==", "!="):
        return gen_eq_ne(m, f, env, n, kind)
    # Only ordering comparisons (< <= > >=) remain. Order:
    # dunder __lt__/__le__/__gt__/__ge__ -> compile-time error for containers ->
    # str/bytes -> big -> unknown domain -> numeric domain.
    dcv: int = gen_dunder_cmp(m, f, env, n, kind)
    if dcv >= 0:
        return dcv
    # str comparisons (< <= > >=) stay cmp.* in IR (operands are str); the
    # backend (pa_str_cmp) compares contents; this only admits the types.
    if lt == IR_STR or rt == IR_STR:
        if lt != IR_STR or rt != IR_STR:
            unsup("comparison str with " + lt + "/" + rt)
        a0: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
        b0: int = gen_expr(m, f, env, n.kids[1])
        return e_cmp(m, f, kind, a0, b0)
    # bytes comparison (also cmp.* in IR; backend uses pa_bytes_cmp).
    if lt == "bytes" or rt == "bytes":
        if lt != "bytes" or rt != "bytes":
            unsup("comparison bytes with " + lt + "/" + rt)
        ab0: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
        bb0: int = gen_expr(m, f, env, n.kids[1])
        return e_cmp(m, f, kind, ab0, bb0)
    # By-value datetime/timedelta comparison: three-way compare entry + compare
    # with 0. Must come before the numeric-domain check since dt/td are not numeric.
    if natcls_dt_ty(lt) == 1 or natcls_dt_ty(rt) == 1 or \
            natcls_td_ty(lt) == 1 or natcls_td_ty(rt) == 1 or \
            lt == "pathlib.Path" or rt == "pathlib.Path":
        dcv2: int = natcls_dt_cmp_gen(m, f, env, n, kind, lt, rt)
        if dcv2 >= 0:
            return dcv2
        unsup("comparison on datetime/timedelta/Path")
    # Ordering comparison on containers: rejected at lower time; the canonical
    # corpus never contains it (rejected here), so fail-closed.
    if ty_is_list_ty(lt) == 1 or ty_is_list_ty(rt) == 1:
        unsup("comparison list with " + lt + "/" + rt)
    if ty_is_seq_ty(lt) == 1 or ty_is_seq_ty(rt) == 1:
        unsup("tuple ordering comparison")
    if ty_is_dict_ty(lt) or ty_is_dict_ty(rt):
        unsup("dict ordering comparison")
    if ty_is_set_ty(lt) or ty_is_set_ty(rt):
        # set </<=/>/>= (pa_set_cmp, mode Le/Lt/Ge/Gt).
        if not ty_is_set_ty(lt) or not ty_is_set_ty(rt):
            unsup("comparison set with " + lt + "/" + rt)
        return gen_set_compare(m, f, env, n, op, lt, rt)
    if lt == "big" or rt == "big":
        return gen_big_compare(m, f, env, n, kind, lt, rt)
    if is_dyn_ty(lt) or is_dyn_ty(rt):
        # Either side unknown -> pa_any_cmp(cop, l, r, desc(l), desc(r))
        # (dispatches by runtime tag for mixed int/boxed float/str comparisons).
        cop: int = any_cmp_code(kind)
        ca: int = any_cmp_prep(m, f, gen_expr(m, f, env, n.kids[0]), lt)
        cb: int = any_cmp_prep(m, f, gen_expr(m, f, env, n.kids[1]), rt)
        cv: int = e_const_int(m, f, cop)
        cdl: int = e_const_int(m, f, any_cmp_desc(m.imports, lt))
        cdr: int = e_const_int(m, f, any_cmp_desc(m.imports, rt))
        return e_call_rt(m, f, "pa_any_cmp", IR_BOOL, [cv, ca, cb, cdl, cdr])
    if is_num_ty(lt) == 0 or is_num_ty(rt) == 0:
        unsup("comparison on non-int")
    cty: str = IR_INT
    if is_fp_ty_l(lt) or is_fp_ty_l(rt):
        cty = IR_FLOAT
    # Mixed fixed-width operands follow the same promotion as arithmetic:
    # e.g. i8(-1) compared with u8(255) must first convert to u8.
    if cty != IR_FLOAT and (is_fixed_wide_ty(lt) or is_fixed_wide_ty(rt)):
        cty = int_promote_ty(lt, rt)
    a: int = gen_expr(m, f, env, n.kids[0])
    b: int = gen_expr(m, f, env, n.kids[1])
    if mixed_int_float(m, lt, rt):
        return integer_float_compare(m, f, kind, a, b, lt, rt)
    a = coerce(m, f, a, lt, cty)
    b = coerce(m, f, b, rt, cty)
    return e_cmp(m, f, kind, a, b)


def is_dyn_ty(t: str) -> bool:
    return t == "unknown" or ty_opt_inner(t) == "unknown"


def gen_contains(m: IrMod, f: IrFn, env: Env, n: Node, op: str) -> int:
    # Compare(In/NotIn): evaluate the left value then the right; the container is the right operand.
    lt: str = expr_type(m, env, n.kids[0])
    rt: str = expr_type(m, env, n.kids[1])
    v: int = gen_expr(m, f, env, n.kids[0])
    r: int = gen_expr(m, f, env, n.kids[1])
    return contains_emit(m, f, lt, rt, v, r, op)


def numeric_key_probe(m: IrMod, key: str, needle: str) -> bool:
    # Matching is not assignment: 1.5 must not probe 1, nor 2**53 + 1 probe 2**53.
    if not m.policy.numeric_protocol:
        return False
    if key == "big":
        return needle in (IR_FLOAT, "unknown")
    if key not in (IR_FLOAT, IR_INT, IR_BOOL, "i64"):
        return False
    if needle == "unknown" or needle == "big":
        return True
    return ((key == IR_FLOAT and needle in (IR_INT, IR_BOOL, "i64")) or
            (key != IR_FLOAT and needle == IR_FLOAT))


def dict_contains_value(m: IrMod, f: IrFn, r: int, v: int, key: str, needle: str) -> int:
    if numeric_key_probe(m, key, needle):
        v = coerce(m, f, v, needle, "unknown")
        return e_call_rt(m, f, "pa_dict_contains_numeric", IR_BOOL, [r, v])
    v = coerce_receiver(m, f, v, needle, key)
    return e_call_rt(m, f, "pa_dict_contains", IR_BOOL, [r, v])


def contains_emit(m: IrMod, f: IrFn, lt: str, rt: str, v: int, r: int, op: str) -> int:
    # Lower already-evaluated v-in-r (shared by gen_contains and
    # operator.contains; callers guarantee arg evaluation order).
    flag: int = -1
    kty: str = m.semantic.types.dict_key(rt)
    ety: str = m.semantic.types.list_element(rt)
    if kty != "":
        flag = dict_contains_value(m, f, r, v, kty, lt)
    elif ty_is_set_ty(rt):
        flag = dict_contains_value(m, f, r, v, m.semantic.types.set_element(rt), lt)
    elif ety != "":
        probe: int = seq_probe_kind(m, ety, lt)
        v = seq_probe_value(m, f, v, lt, ety, probe)
        if probe >= 5:
            flag = e_call_rt(m, f, "pa_list_contains", IR_BOOL, [r, v, e_const_int(m, f, probe)])
        elif ety == IR_INT or ety == IR_BOOL:
            flag = e_call_rt(m, f, "pa_list_contains_i64", IR_BOOL, [r, v])
        elif ety == IR_FLOAT:
            flag = e_call_rt(m, f, "pa_list_contains_f64", IR_BOOL, [r, v])
        elif ety == IR_STR:
            flag = e_call_rt(m, f, "pa_list_contains_str", IR_BOOL, [r, v])
        elif ety == "big":
            flag = e_call_rt(m, f, "pa_list_contains", IR_BOOL,
                             [r, v, e_const_int(m, f, probe)])
        elif ety == "unknown" or ty_is_cls(m.imports, ety):
            # list[unknown] containment uses the generic ListContains(recv,
            # value, key_kind=3); runtime compares by actual element kind (unknown
            # kinds no longer degrade to pointer comparison). value was already
            # coerced to ety above, so do not box again (double pa_any_from_f64
            # would break NaN identity).
            flag = e_call_rt(m, f, "pa_list_contains", IR_BOOL,
                             [r, v, e_const_int(m, f, 3)])
        else:
            unsup("in list[" + ety + "]")
    elif ty_is_tuple_ty(rt) == 1:
        # Fixed tuple containment `x in ("s", "p", "c")` (stdlib/struct.py):
        # generic ListContains(r, v, key_kind(et)) (homogeneous elements; key_kind:
        # 0=int/bool, 1=str, 2=float, 3=other).
        tes: list[str] = m.semantic.types.tuple_elements(rt)
        if len(tes) == 0 or tes[len(tes) - 1] == "...":
            unsup("in tuple[str, str, str]")
        ck0: int = key_kind_of(tes[0])
        ei0: int = 1
        while ei0 < len(tes):
            if key_kind_of(tes[ei0]) != ck0:
                ck0 = 3
                break
            ei0 += 1
        if ck0 == 0 or ck0 == 2:
            ck0 = seq_probe_kind(m, tes[0], lt)
        v = seq_probe_value(m, f, v, lt, tes[0], ck0)
        flag = e_call_rt(m, f, "pa_list_contains", IR_BOOL,
                         [r, v, e_const_int(m, f, ck0)])
    elif ty_is_range_ty(rt) and (lt == IR_INT or lt == IR_BOOL):
        flag = e_call_rt(m, f, "pa_range_contains", IR_BOOL, [r, v])
    elif rt == IR_STR or (rt == "bytes" and lt == "bytes"):
        flag = e_call_rt(m, f, "pa_str_contains", IR_BOOL, [r, v])
    elif ty_is_cls(m.imports, rt) or pymodcls_is_ty(m.imports, rt):
        # `x in <class instance>` -> vcall to dunder __contains__ (arg coerced to
        # the param type; return type must be bool).
        if not iter_m_total(m.imports, rt, "__contains__", 1):
            unsup("in " + rt + " (no usable __contains__)")
        wty: str = iter_m_param_ty(m.imports, rt, "__contains__", 0)
        if wty not in ("", "unknown"):
            v = coerce(m, f, v, lt, wty)
        flag = e_vcall(m, f, iter_m_slot(m.imports, rt, "__contains__"), IR_BOOL, [r, v])
    elif rt == "unknown":
        # Container static type unknown -> AnyContains runtime dispatch
        # (supports str/dict/set/list/tuple/range; non-containers raise TypeError).
        if m.policy.numeric_protocol and lt == IR_FLOAT:
            v = coerce(m, f, v, lt, "unknown")
        flag = e_call_rt(m, f, "pa_any_contains", IR_BOOL, [r, v])
    else:
        unsup("in " + rt)
    if op == "not in":
        flag = e_un_not(m, f, flag)
    return flag


def truth_val(m: IrMod, f: IrFn, env: Env, v: int, ty: str) -> int:
    # int/bool truth value is the value itself (truth_bool adds no IR for them).
    if ty == IR_INT or ty == IR_BOOL:
        return v
    # float truth: pass the float vreg straight to branch (0.0 false / NaN true judged by backend).
    if ty == IR_FLOAT:
        return v
    # The backend checks the length at +0 rather than the payload address.
    if ty in (IR_STR, "bytes"):
        return v
    if (ty_is_list_ty(ty) == 1 or ty_is_dict_ty(ty) or
            ty_is_tuple_ty(ty) == 1 or ty_is_set_ty(ty)):
        # list/tuple/dict/set truth value = the container pointer itself (backend
        # probes len at +0; same as str passing the vreg to branch).
        return v
    if ty == "big":
        # big -> pa_big_truth (zero is false).
        return e_call_rt(m, f, "pa_big_truth", IR_BOOL, [v])
    # Optional truth (re.Match | None etc.) -> runtime pa_truth_unknown.
    if len(ty) > 7 and ty[len(ty) - 7:len(ty)] == " | None":
        return e_call_rt(m, f, "pa_truth_unknown", IR_BOOL, [v])
    # unknown/untyped truth -> runtime by tag (the machine word may be int, empty
    # string, empty container, or None).
    if ty in ("unknown", ""):
        return e_call_rt(m, f, "pa_truth_unknown", IR_BOOL, [v])
    if cls_find(m.imports, ty) >= 0:
        return class_bool_value(m, f, v, ty)
    unsup("truth value of " + ty)
    return v


def boolop_join_ty(scope_ctx: PyImportContext, a: str, b: str) -> str:
    # Subset of typecheck join_into (used for pairwise BoolOp join).
    if a == b:
        return a
    if a == "unknown" or b == "unknown":
        return "unknown"
    an: bool = False
    if a == IR_INT or a == IR_BOOL or a == IR_FLOAT or a == "big":
        an = True
    bn: bool = False
    if b == IR_INT or b == IR_BOOL or b == IR_FLOAT or b == "big":
        bn = True
    if an and bn:
        if a == "big" or b == "big":
            return "big"
        if a == IR_FLOAT or b == IR_FLOAT:
            return IR_FLOAT
        return IR_INT
    if ty_is_list_ty(a) == 1 and ty_is_list_ty(b) == 1:
        ae: str = scope_ctx.semantic.types.list_element(a)
        be: str = scope_ctx.semantic.types.list_element(b)
        # Empty list literal element hole (unknown) joined with a concrete element -> concrete.
        if ae == "unknown":
            return b
        if be == "unknown":
            return a
        return "list[" + boolop_join_ty(scope_ctx, ae, be) + "]"
    if ty_is_dict_ty(a) and ty_is_dict_ty(b):
        ak: str = scope_ctx.semantic.types.dict_key(a)
        bk: str = scope_ctx.semantic.types.dict_key(b)
        av: str = scope_ctx.semantic.types.dict_value(a)
        bv: str = scope_ctx.semantic.types.dict_value(b)
        if ak == "unknown":
            ak = bk
        if bk == "unknown":
            bk = ak
        if av == "unknown":
            av = bv
        if bv == "unknown":
            bv = av
        return "dict[" + boolop_join_ty(scope_ctx, ak, bk) + ", " + boolop_join_ty(scope_ctx, av, bv) + "]"
    if ty_is_set_ty(a) and ty_is_set_ty(b):
        ae2: str = a[4:len(a) - 1]
        be2: str = b[4:len(b) - 1]
        if ae2 == "unknown":
            return b
        if be2 == "unknown":
            return a
        return "set[" + boolop_join_ty(scope_ctx, ae2, be2) + "]"
    if ty_is_tuple_ty(a) == 1 and ty_is_tuple_ty(b) == 1:
        ea: list[str] = scope_ctx.semantic.types.tuple_elements(a)
        eb: list[str] = scope_ctx.semantic.types.tuple_elements(b)
        if len(ea) != len(eb):
            return "unknown"
        out: str = "tuple["
        ei: int = 0
        while ei < len(ea):
            if ei > 0:
                out += ", "
            out += boolop_join_ty(scope_ctx, ea[ei], eb[ei])
            ei += 1
        return out + "]"
    # join(T, None) = Optional[T].
    if a == IR_NONE or b == IR_NONE:
        o: str = a
        if b != IR_NONE:
            o = b
        if ty_opt_inner(o) != "":
            return o
        return o + " | None"
    return "unknown"


def gen_boolop(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # Block-by-block port of lower_boolop: single slot when the join type is
    # int/bool; otherwise two slots (tmp holds the operand for truth, tmp_out the
    # result); any big side uses a separate single-slot branch with per-operand coerce.
    ty: str = expr_type(m, env, n)
    op: str = head_args(n.head)
    is_and: bool = False
    if op == "and":
        is_and = True
    elif op == "or":
        is_and = False
    else:
        unsup("boolop " + op)
    two_slots: bool = True
    if ty == IR_INT or ty == IR_BOOL:
        two_slots = False
    tmp: int = fn_slot_new(f, ty)
    if two_slots:
        f.ownership.borrow(tmp)
    tmp_out: int = tmp
    if two_slots:
        tmp_out = fn_slot_new(f, ty)
        f.ownership.borrow(tmp_out)
    tag: str = "and"
    if not is_and:
        tag = "or"
    end: int = fn_new_block(f, tag + ".end")
    has_big: bool = False
    # Legacy canonical serialization keeps intermediate blocks for same-type
    # builtin scalars. Only then is re-testing the original value safe; mixed
    # types and user objects must short-circuit directly.
    legacy_chain: bool = not m.policy.single_evaluation and ty in ("str", "bool", "int")
    hbi: int = 0
    while hbi < len(n.kids):
        operand_type: str = expr_type(m, env, n.kids[hbi])
        if operand_type != ty:
            legacy_chain = False
        if operand_type == "big":
            has_big = True
        hbi += 1
    if has_big:
        i0: int = 0
        while i0 < len(n.kids):
            vt0: str = expr_type(m, env, n.kids[i0])
            v0: int = gen_expr(m, f, env, n.kids[i0])
            e_store_slot(m, f, tmp, coerce(m, f, v0, vt0, ty))
            if i0 + 1 == len(n.kids):
                e_jump(m, f, end)
            else:
                rhs0: int = fn_new_block(f, tag + ".rhs")
                bv0: int = truth_val(m, f, env, v0, vt0)
                if is_and:
                    e_branch(m, f, bv0, rhs0, end)
                else:
                    e_branch(m, f, bv0, end, rhs0)
                fn_switch(f, rhs0)
            i0 += 1
        fn_switch(f, end)
        return e_load_slot(m, f, tmp, ty)
    acc_ty: str = expr_type(m, env, n.kids[0])
    acc: int = gen_expr(m, f, env, n.kids[0])
    e_store_slot(m, f, tmp, acc)
    if two_slots:
        if ty == IR_FLOAT:
            e_store_slot(m, f, tmp_out, coerce(m, f, acc, acc_ty, ty))
        elif acc_ty == IR_FLOAT and ty == "unknown":
            # float into an unknown result slot must be boxed, else truth/overload see raw bits.
            bx: int = e_call_rt(m, f, "pa_any_from_f64", "unknown", [acc])
            rc_temp_push_unknown(m, f, bx)
            e_store_slot(m, f, tmp_out, bx)
        else:
            e_store_slot(m, f, tmp_out, acc)
    i: int = 1
    while i < len(n.kids):
        load_ty: str = acc_ty
        if ty == IR_FLOAT:
            load_ty = ty
        cur: int = e_load_slot(m, f, tmp, load_ty)
        rhs: int = fn_new_block(f, tag + ".rhs")
        stop: int = end
        if legacy_chain and i + 1 < len(n.kids):
            stop = fn_new_block(f, tag + ".next")
        bv: int = truth_val(m, f, env, cur, load_ty)
        if is_and:
            e_branch(m, f, bv, rhs, stop)
        else:
            e_branch(m, f, bv, stop, rhs)
        fn_switch(f, rhs)
        v: int = gen_expr(m, f, env, n.kids[i])
        acc_ty = expr_type(m, env, n.kids[i])
        e_store_slot(m, f, tmp, v)
        if two_slots:
            if ty == IR_FLOAT:
                e_store_slot(m, f, tmp_out, coerce(m, f, v, acc_ty, ty))
            elif acc_ty == IR_FLOAT and ty == "unknown":
                bx2: int = e_call_rt(m, f, "pa_any_from_f64", "unknown", [v])
                rc_temp_push_unknown(m, f, bx2)
                e_store_slot(m, f, tmp_out, bx2)
            else:
                e_store_slot(m, f, tmp_out, v)
        if stop != end:
            e_jump(m, f, stop)
            fn_switch(f, stop)
        i += 1
    e_jump(m, f, end)
    fn_switch(f, end)
    return e_load_slot(m, f, tmp_out, ty)


def complex_pair(a: str, b: str) -> bool:
    if a == "complex" and (b == "complex" or b == IR_INT or b == IR_BOOL or b == IR_FLOAT):
        return True
    if b == "complex" and (a == IR_INT or a == IR_BOOL or a == IR_FLOAT):
        return True
    return False


def ifexp_join(tb: str, to: str) -> str:
    if tb == to:
        return tb
    if tb == "unknown" or to == "unknown":
        return "unknown"
    if complex_pair(tb, to):
        return "complex"
    if (tb == IR_INT or tb == IR_BOOL) and (to == IR_INT or to == IR_BOOL):
        return IR_INT
    if tb == IR_FLOAT or to == IR_FLOAT:
        if tb == IR_BOOL or to == IR_BOOL:
            unsup("ifexp bool/float mix")
        return IR_FLOAT
    # Unify empty container holes with concrete containers: list[T] / list[unknown] -> list[T].
    if tb.startswith("list[") and to.startswith("list[") and tb.endswith("]") and to.endswith("]"):
        eb0: str = tb[5:len(tb) - 1]
        eo0: str = to[5:len(to) - 1]
        if eb0 == "unknown":
            return to
        if eo0 == "unknown":
            return tb
    if tb.startswith("dict[") and to.startswith("dict[") and tb.endswith("]") and to.endswith("]"):
        if tb[5:len(tb) - 1] == "unknown, unknown":
            return to
        if to[5:len(to) - 1] == "unknown, unknown":
            return tb
    unsup("ifexp branch types " + tb + " / " + to)
    return IR_INT


def ifexp_leaf_none(n: Node) -> int:
    if n.kind == "LEAF" and n.head == "Constant(None)":
        return 1
    return 0


def ifexp_same_expr(a: Node, b: Node) -> bool:
    # Structural comparison of the same expression (name/attribute chain); only for ifexp None narrowing.
    if a.kind != b.kind:
        return False
    if a.kind == "LEAF":
        return a.head == b.head
    if a.kind == "BIN":
        if a.head != b.head or len(a.kids) != len(b.kids):
            return False
        i: int = 0
        while i < len(a.kids):
            if not ifexp_same_expr(a.kids[i], b.kids[i]):
                return False
            i += 1
        return True
    return False


def ifexp_none_test(test: Node) -> int:
    # 1 = x is not None (true branch: x not None) / 2 = x is None /
    # 3 = None is not x / 4 = None is x; 0 = other condition.
    if test.head[0:8] != "Compare":
        return 0
    if len(test.labels) != 1 or len(test.kids) != 2:
        return 0
    op: str = test.labels[0]
    if op not in ("is", "is not"):
        return 0
    ln: int = ifexp_leaf_none(test.kids[0])
    rn: int = ifexp_leaf_none(test.kids[1])
    if rn == 1 and ln == 0:
        return 1 if op == "is not" else 2
    if ln == 1 and rn == 0:
        return 3 if op == "is not" else 4
    return 0


def ifexp_narrow_ty(m: IrMod, env: Env, n: Node, want_body: int) -> str:
    # Conditional narrowing subset: the true branch of x is not None (or false
    # branch of x is None) narrows Optional[X] to X. Expression-level only (the
    # branch must be the tested name/attribute chain), no other control-flow guesses.
    body: Node = grp(n, "body:")[0]
    orelse: Node = grp(n, "orelse:")[0]
    cur: Node = body
    if want_body == 0:
        cur = orelse
    t: str = expr_type(m, env, cur)
    test: Node = grp(n, "test:")[0]
    kind: int = ifexp_none_test(test)
    if kind == 0:
        return t
    recv: Node = test.kids[0]
    if kind == 3 or kind == 4:
        recv = test.kids[1]
    if not ifexp_same_expr(recv, cur):
        return t
    strip: bool = False
    if want_body == 1 and (kind == 1 or kind == 3):
        strip = True
    if want_body == 0 and (kind == 2 or kind == 4):
        strip = True
    if not strip:
        return t
    inner: str = ty_opt_inner(t)
    if inner != "":
        return inner
    return t


def ifexp_ty(m: IrMod, env: Env, n: Node) -> str:
    if n.line > 0:
        m.cur_line = n.line
    try:
        return ifexp_join(ifexp_narrow_ty(m, env, n, 1), ifexp_narrow_ty(m, env, n, 0))
    except ValueError:
        if n.line > 0:
            m.policy.fail_line = n.line
        raise


def ifexp_coerce_ty(m: IrMod, f: IrFn, v: int, t: str, want: str) -> int:
    if m.policy.dynamic_values and t in (IR_BOOL, IR_FLOAT):
        physical: str = fn_vty(f, v)
        if boxed_optional(physical) and ty_opt_inner(physical) == t:
            v = coerce(m, f, v, physical, t)
    if t == want:
        return v
    # bool is a subtype of int: coerce(bool -> int) is a no-op in -O0 IR.
    if want == "unknown":
        return coerce(m, f, v, t, want)
    if want == "complex":
        return coerce(m, f, v, t, want)
    if t == IR_BOOL and want == IR_INT:
        return v
    if t == IR_INT and want == IR_FLOAT:
        return builder_def(m, f, IR_FLOAT, rec_unary("convert", v))
    unsup("ifexp branch coerce " + t + " -> " + want)
    return v


def ifexp_coerce(m: IrMod, f: IrFn, env: Env, n: Node, v: int, want: str) -> int:
    t: str = expr_type(m, env, n)
    return ifexp_coerce_ty(m, f, v, t, want)


def bad_elem_members(scope_ctx: PyImportContext, from_ty: str, to_ty: str, fk: int) -> int:
    # Dict keys/values and set elements also compare container representations;
    # only nested containers of the same kind need conversion.
    if fk == 3:
        kf: str = scope_ctx.semantic.types.dict_key(from_ty)
        kt: str = scope_ctx.semantic.types.dict_key(to_ty)
        vf: str = scope_ctx.semantic.types.dict_value(from_ty)
        vt: str = scope_ctx.semantic.types.dict_value(to_ty)
        if elem_domain_diff(kf, kt) == 1 or elem_domain_diff(vf, vt) == 1:
            return 1
        if cont_kind(kf) != 0 and cont_kind(kf) == cont_kind(kt) and bad_elem_nested(scope_ctx, kf, kt) == 1:
            return 1
        if cont_kind(vf) != 0 and cont_kind(vf) == cont_kind(vt) and bad_elem_nested(scope_ctx, vf, vt) == 1:
            return 1
        return 0
    sf: str = scope_ctx.semantic.types.set_element(from_ty)
    st: str = scope_ctx.semantic.types.set_element(to_ty)
    if elem_domain_diff(sf, st) == 1:
        return 1
    if cont_kind(sf) != 0 and cont_kind(sf) == cont_kind(st) and bad_elem_nested(scope_ctx, sf, st) == 1:
        return 1
    return 0


def gen_ifexp(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # Allocate the borrow slot first, then evaluate test and branch; both
    # branches coerce to the join type then store.slot, and the end block
    # load.slots. Block names match exactly (part of the byte-exact IR contract).
    test: Node = grp(n, "test:")[0]
    body: Node = grp(n, "body:")[0]
    orelse: Node = grp(n, "orelse:")[0]
    ty: str = ifexp_ty(m, env, n)
    bty: str = ifexp_narrow_ty(m, env, n, 1)
    oty: str = ifexp_narrow_ty(m, env, n, 0)
    tmp: int = fn_slot_new(f, ty)
    # The ifexp join slot is a borrow slot, not an owned local slot. It must be
    # registered in f.borrow_slots, else release_heap_slots emits another
    # load/dec for the borrowed value at function exit -> double free (self-host
    # SIGSEGV / refcount panic on `x if cond else y` heap results). The exit
    # emits nothing for borrow slots (no load/dec/clear).
    f.ownership.borrow(tmp)
    c: int = gen_expr(m, f, env, test)
    c = truth_val(m, f, env, c, expr_type(m, env, test))
    then_b: int = fn_new_block(f, "ifexp.then")
    else_b: int = fn_new_block(f, "ifexp.else")
    end_b: int = fn_new_block(f, "ifexp.end")
    e_branch(m, f, c, then_b, else_b)
    fn_switch(f, then_b)
    bv: int = gen_expr(m, f, env, body)
    bv = ifexp_coerce_ty(m, f, bv, bty, ty)
    e_store_slot(m, f, tmp, bv)
    e_jump(m, f, end_b)
    fn_switch(f, else_b)
    ov: int = gen_expr(m, f, env, orelse)
    ov = ifexp_coerce_ty(m, f, ov, oty, ty)
    e_store_slot(m, f, tmp, ov)
    e_jump(m, f, end_b)
    fn_switch(f, end_b)
    return e_load_slot(m, f, tmp, ty)
    # Allocate the borrow slot first, then evaluate test and branch; both
    # branches coerce to the join type then store.slot, and the end block
    # load.slots. Block names match exactly (part of the byte-exact IR contract).
    test: Node = grp(n, "test:")[0]
    body: Node = grp(n, "body:")[0]
    orelse: Node = grp(n, "orelse:")[0]
    ty: str = ifexp_join(expr_type(m, env, body), expr_type(m, env, orelse))
    tmp: int = fn_slot_new(f, ty)
    # The ifexp join slot is a borrow slot, not an owned local slot. It must be
    # registered in f.borrow_slots, else release_heap_slots emits another
    # load/dec for the borrowed value at function exit -> double free (self-host
    # SIGSEGV / refcount panic on `x if cond else y` heap results). The exit
    # emits nothing for borrow slots (no load/dec/clear).
    f.ownership.borrow(tmp)
    c: int = gen_expr(m, f, env, test)
    c = truth_val(m, f, env, c, expr_type(m, env, test))
    then_b: int = fn_new_block(f, "ifexp.then")
    else_b: int = fn_new_block(f, "ifexp.else")
    end_b: int = fn_new_block(f, "ifexp.end")
    e_branch(m, f, c, then_b, else_b)
    fn_switch(f, then_b)
    bv: int = gen_expr(m, f, env, body)
    bv = ifexp_coerce(m, f, env, body, bv, ty)
    e_store_slot(m, f, tmp, bv)
    e_jump(m, f, end_b)
    fn_switch(f, else_b)
    ov: int = gen_expr(m, f, env, orelse)
    ov = ifexp_coerce(m, f, env, orelse, ov, ty)
    e_store_slot(m, f, tmp, ov)
    e_jump(m, f, end_b)
    fn_switch(f, end_b)
    return e_load_slot(m, f, tmp, ty)
