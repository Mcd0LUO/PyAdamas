# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

# Container element widening (list/set -> big branch + element type differences).
def cont_kind(ty: str) -> int:
    if ty_is_list_ty(ty) == 1:
        return 1
    if ty_is_tuple_ty(ty) == 1:
        return 2
    if ty_is_dict_ty(ty):
        return 3
    if ty_is_set_ty(ty):
        return 4
    return 0


def elem_domain_diff(a: str, b: str) -> int:
    # Element type domain diff: differing float/big slot representation domains need element-wise conversion.
    if a == "" or b == "" or a == "unknown" or b == "unknown":
        return 0
    af: int = 0
    if a == IR_FLOAT:
        af = 1
    bf: int = 0
    if b == IR_FLOAT:
        bf = 1
    ab: int = 0
    if a == "big":
        ab = 1
    bb: int = 0
    if b == "big":
        bb = 1
    if af != bf or ab != bb:
        return 1
    return 0


def bad_elem_ty(scope_ctx: PyImportContext, from_ty: str, to_ty: str) -> int:
    fk: int = cont_kind(from_ty)
    tk: int = cont_kind(to_ty)
    if fk == 0 or fk != tk:
        return 0
    if fk == 2:
        # Tuples are converted element-wise by coerce's rebuild branch.
        return 0
    if fk == 1:
        se: str = scope_ctx.semantic.types.list_element(from_ty)
        de: str = scope_ctx.semantic.types.list_element(to_ty)
        if se == "" or de == "":
            return 0
        if elem_domain_diff(se, de) == 1:
            return 1
        sk: int = cont_kind(se)
        if sk != 0 and sk == cont_kind(de):
            return bad_elem_nested(scope_ctx, se, de)
        return 0
    if fk == 3 or fk == 4:
        return bad_elem_members(scope_ctx, from_ty, to_ty, fk)
    return 0
def promote_container_pa(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str) -> int:
    # Container element widening: copy loop for list[int|bool|float|str] -> list[big]
    # and set[...] -> set[big] (new container, per-element conversion + retain + store).
    fk: int = cont_kind(from_ty)
    tk: int = cont_kind(to_ty)
    if fk == 1 and tk == 1:
        de: str = m.semantic.types.list_element(to_ty)
        if de != "big":
            return -1
        se: str = m.semantic.types.list_element(from_ty)
        if se != IR_INT and se != IR_BOOL and se != IR_FLOAT and se != IR_STR:
            return -1
        out: int = e_call_rt(m, f, "pa_list_new", to_ty,
                            [e_const_int(m, f, 0), e_const_int(m, f, seq_list_kind(m.imports, to_ty))])
        rc_temp_push_borrowed(m, f, out)
        out_slot: int = fn_slot_new(f, to_ty)
        store_tmp_slot(m, f, out_slot, out, to_ty)
        src_slot: int = fn_slot_new(f, from_ty)
        store_tmp_slot(m, f, src_slot, v, from_ty)
        n_slot: int = fn_slot_new(f, IR_INT)
        store_tmp_slot(m, f, n_slot, e_len(m, f, e_load_slot(m, f, src_slot, from_ty)), IR_INT)
        i_slot: int = fn_slot_new(f, IR_INT)
        store_tmp_slot(m, f, i_slot, e_const_int(m, f, 0), IR_INT)
        cond: int = fn_new_block(f, "promote.list.cond")
        body: int = fn_new_block(f, "promote.list.body")
        end: int = fn_new_block(f, "promote.list.end")
        e_jump(m, f, cond)
        fn_switch(f, cond)
        cc: int = e_cmp(m, f, "lt", e_load_slot(m, f, i_slot, IR_INT),
                       e_load_slot(m, f, n_slot, IR_INT))
        e_branch(m, f, cc, body, end)
        fn_switch(f, body)
        ev: int = e_index_get(m, f, e_load_slot(m, f, src_slot, from_ty),
                             e_load_slot(m, f, i_slot, IR_INT), se)
        ce: int = coerce(m, f, ev, se, de)
        rc_inc(m, f, ce)
        e_call_rt_void(m, f, "pa_list_append",
                       [e_load_slot(m, f, out_slot, to_ty), ce, e_const_int(m, f, own_kind_of(m.imports, de))])
        inc: int = e_bin_ty(m, f, "add", IR_INT, e_load_slot(m, f, i_slot, IR_INT),
                           e_const_int(m, f, 1))
        e_store_slot(m, f, i_slot, inc)
        e_jump(m, f, cond)
        fn_switch(f, end)
        return e_load_slot(m, f, out_slot, to_ty)
    if fk == 4 and tk == 4:
        de2: str = m.semantic.types.set_element(to_ty)
        if de2 != "big":
            return -1
        se2: str = m.semantic.types.set_element(from_ty)
        if se2 != IR_INT and se2 != IR_BOOL and se2 != IR_FLOAT and se2 != IR_STR:
            return -1
        out2: int = e_call_rt(m, f, "pa_dict_new", to_ty, set_ctor_args(m, f, de2))
        rc_temp_push_borrowed(m, f, out2)
        out_slot2: int = fn_slot_new(f, to_ty)
        store_tmp_slot(m, f, out_slot2, out2, to_ty)
        src_slot2: int = fn_slot_new(f, from_ty)
        store_tmp_slot(m, f, src_slot2, v, from_ty)
        keys_ty: str = "list[" + se2 + "]"
        keys: int = e_call_rt(m, f, "pa_dict_keys", keys_ty,
                              [e_load_slot(m, f, src_slot2, from_ty)])
        rc_temp_push_borrowed(m, f, keys)
        keys_slot: int = fn_slot_new(f, keys_ty)
        store_tmp_slot(m, f, keys_slot, keys, keys_ty)
        n_slot2: int = fn_slot_new(f, IR_INT)
        store_tmp_slot(m, f, n_slot2, e_len(m, f, e_load_slot(m, f, keys_slot, keys_ty)), IR_INT)
        i_slot2: int = fn_slot_new(f, IR_INT)
        store_tmp_slot(m, f, i_slot2, e_const_int(m, f, 0), IR_INT)
        cond2: int = fn_new_block(f, "promote.set.cond")
        body2: int = fn_new_block(f, "promote.set.body")
        end2: int = fn_new_block(f, "promote.set.end")
        e_jump(m, f, cond2)
        fn_switch(f, cond2)
        cc2: int = e_cmp(m, f, "lt", e_load_slot(m, f, i_slot2, IR_INT),
                        e_load_slot(m, f, n_slot2, IR_INT))
        e_branch(m, f, cc2, body2, end2)
        fn_switch(f, body2)
        kv: int = e_index_get(m, f, e_load_slot(m, f, keys_slot, keys_ty),
                             e_load_slot(m, f, i_slot2, IR_INT), se2)
        nk: int = coerce(m, f, kv, se2, de2)
        rc_inc(m, f, nk)
        e_call_rt_void(m, f, "pa_dict_set",
                       [e_load_slot(m, f, out_slot2, to_ty), nk, e_const_int(m, f, 0)])
        inc2: int = e_bin_ty(m, f, "add", IR_INT, e_load_slot(m, f, i_slot2, IR_INT),
                            e_const_int(m, f, 1))
        e_store_slot(m, f, i_slot2, inc2)
        e_jump(m, f, cond2)
        fn_switch(f, end2)
        return e_load_slot(m, f, out_slot2, to_ty)
    return -1
# Class-key dunder slots (same convention as dunder slots).
def dict_dunder_slots(scope_ctx: PyImportContext, kt: str) -> list[int]:
    # When a user class key defines both __hash__ and __eq__ (plain methods with usable
    # slots) return [hash_slot, eq_slot], else [-1, -1]: runtime dispatches by instance
    # with key_kind=3 (a class with __eq__ but no __hash__ raises unhashable TypeError).
    out: list[int] = [-1, -1]
    ci: int = cls_find(scope_ctx, kt)
    if ci < 0:
        return out
    cl: Cls = scope_ctx.registry.items[ci]
    hi: int = cls_lk_find(cl, "__hash__")
    ei: int = cls_lk_find(cl, "__eq__")
    if hi < 0 or ei < 0:
        return out
    if cl.lk_kinds[hi] != 0 or cl.lk_kinds[ei] != 0:
        return out
    if len(cl.lk_ptys[hi]) != 1 or len(cl.lk_ptys[ei]) != 2:
        return out
    if cl.lk_slots[hi] < 0 or cl.lk_slots[ei] < 0:
        return out
    out[0] = cl.lk_slots[hi]
    out[1] = cl.lk_slots[ei]
    return out


# A plain dictionary conversion preserves the pointer, not the payload ABI.
# Bind the representation while each value of the literal can still be coerced.
def dynamic_dict_literal(n: Node, want: str) -> bool:
    if n.kind == "DCMP" and ty_is_dict_ty(want):
        return True
    if n.kind == "LABELED" and n.head == "Dict" and ty_is_dict_ty(want):
        return True
    return False

def dict_update_op(scope_ctx: PyImportContext, dst: str, src: str, where: str = "dict update") -> str:
    # Bulk write copies only the outer container; keys keep the target hash domain and values are converted to the actual storage representation.
    if not ty_is_dict_ty(src):
        unsup(where + " requires a dictionary, got " + src)
    kt: str = scope_ctx.semantic.types.dict_key(dst)
    sk: str = scope_ctx.semantic.types.dict_key(src)
    vt: str = scope_ctx.semantic.types.dict_value(dst)
    sv: str = scope_ctx.semantic.types.dict_value(src)
    if sk != kt:
        if kt != "unknown" or sk not in (IR_INT, IR_STR):
            unsup(where + " key type mismatch: " + sk + " -> " + kt)
    if sv == vt:
        return "pa_dict_update"
    if vt == "unknown":
        if sv == IR_FLOAT:
            return "pa_dict_update_f64"
        if sv == IR_BOOL:
            return "pa_dict_update_bool"
        if sv == IR_NONE:
            return "pa_dict_update_none"
        return "pa_dict_update"
    if vt == IR_FLOAT and sv in (IR_INT, IR_BOOL):
        return "pa_dict_update_i2f"
    check_dynamic_list_alias(sv, vt)
    if sv == "list[float]" and vt == "list[unknown]":
        # Share only lists tagged with the float representation; elements are not copied or rewritten.
        return "pa_dict_update"
    unsup(where + " value type mismatch: " + sv + " -> " + vt)
    return ""


def dict_source_op(m: IrMod, env: Env, dst: str, source: Node, where: str) -> str:
    if source.head == "Dict" and not source.groups:
        return "pa_dict_update"
    return dict_update_op(m.imports, dst, expr_type(m, env, source), where)


def gen_dict_literal(m: IrMod, f: IrFn, env: Env, n: Node, want: str) -> int:
    if n.kind == "DCMP":
        return gen_comp(m, f, env, n, want)
    # Dict lowering: pa_dict_new(hash_kind, key_own, val_own, hslot, eslot), then
    # pa_dict_set / pa_dict_update in source order (`**` unpacking); heap keys/values
    # get one retain_elem reference first. With a non-empty want, construct using the
    # target storage type (typed literal: `d = {1:1}` widened by AugAssign to
    # dict[int,float] needs the value converted).
    ty: str = want
    if ty == "":
        ty = expr_type(m, env, n)
    kt: str = m.semantic.types.dict_key(ty)
    vt: str = m.semantic.types.dict_value(ty)
    if kt == "" or vt == "":
        unsup("dict literal type")
    kk: int = e_const_int(m, f, hash_key_kind_of(m, kt))
    ko: int = e_const_int(m, f, own_kind_of(m.imports, kt))
    vo: int = e_const_int(m, f, own_kind_of(m.imports, vt))
    # Class keys pass the __hash__ and __eq__ slot numbers; -1 dynamic dispatch when no static slot.
    dsl: list[int] = dict_dunder_slots(m.imports, kt)
    hs: int = e_const_int(m, f, dsl[0])
    es: int = e_const_int(m, f, dsl[1])
    d: int = e_call_rt(m, f, "pa_dict_new", ty, [kk, ko, vo, hs, es])
    mark_dict_typed(m, f, d, ty)
    # Dict lowering uses push_temp (not def_heap): slot stores retain rather than take.
    rc_temp_push_borrowed(m, f, d)
    gi: int = 0
    while gi < len(n.groups):
        lab: str = n.groups[gi].label
        if lab == "unpack:":
            gi += 1
            uvn: Node = n.groups[gi].kids[0]
            if uvn.head == "Dict" and not uvn.groups:
                gi += 1
                continue
            gen_dict_unpack(m, f, env, d, ty, uvn)
            gi += 1
            continue
        if lab != "key:":
            gi += 1
            continue
        kn: Node = n.groups[gi].kids[0]
        gi += 1
        vn: Node = n.groups[gi].kids[0]
        gi += 1
        kty: str = expr_type(m, env, kn)
        if want != "":
            decl_cross_guard(kty, kt, "dict literal key")
            if split_container_args(kty) is not None and split_container_args(kt) is not None:
                check_list_actual(m, f, env, kn, kty, kt)
        k: int = gen_expr(m, f, env, kn)
        k = coerce_receiver(m, f, k, kty, kt)
        # Dict lowering: retain_elem only when move_fresh fails (unknown domain retains
        # conservatively by registry; fresh heap values are taken by the container, scalars are not retained).
        if take_owned_fresh(m, f, k, kt, kty) == 0:
            retain_elem_kind(m, f, k, own_kind_of(m.imports, kt), kty)
        vty: str = expr_type(m, env, vn)
        if boxed_list_literal(vn, vty, vt):
            v: int = gen_list_typed_literal(m, f, env, vn, vt, 1)
            vty = vt
        else:
            if want != "":
                decl_cross_guard(vty, vt, "dict literal value")
                if split_container_args(vty) is not None and split_container_args(vt) is not None:
                    check_list_actual(m, f, env, vn, vty, vt)
            v = gen_expr(m, f, env, vn)
        if bad_elem_ty(m.imports, vty, vt) == 1:
            pv: int = promote_container(m, f, v, vty, vt)
            if pv < 0:
                unsup("dict literal value conversion not supported: " + vty + " -> " + vt)
            v = pv
            vty = vt
        v = coerce_receiver(m, f, v, vty, vt)
        if take_owned_fresh(m, f, v, vt, vty) == 0:
            retain_elem_kind(m, f, v, own_kind_of(m.imports, vt), vty)
        e_call_rt_void(m, f, "pa_dict_set", [d, k, v])
    return d


BIG_BINARY_RUNTIME: dict[str, str] = {
    "+": "pa_big_add", "-": "pa_big_sub", "*": "pa_big_mul",
    "/": "pa_big_truediv", "//": "pa_big_floordiv", "%": "pa_big_mod",
    "**": "pa_big_pow", "<<": "pa_big_lshift", ">>": "pa_big_rshift",
    "&": "pa_big_and", "|": "pa_big_or", "^": "pa_big_xor",
}


def big_bin_rt(op: str) -> str:
    runtime: str = BIG_BINARY_RUNTIME.get(op, "")
    if not runtime:
        unsup("big binary op " + op)
    return runtime


def gen_big_binop(m: IrMod, f: IrFn, env: Env, n: Node, op: str,
                  lt: str, rt: str) -> int:
    # lower_big_binary: evaluate both sides, then widen each to big by AST type;
    # all ops go through pa_big_* (true division `/` is pa_big_truediv, result float).
    rty: str = binary_type(m.imports, op, lt, rt)
    exp: str = m.expect
    m.expect = ""
    at: str = lt
    bt: str = rt
    a: int = -1
    b: int = -1
    if is_u64_const_leaf(n.kids[0]) and lt == "u64":
        at = "big"
        a = gen_big_value(m, f, env, n.kids[0])
    else:
        a = gen_expr(m, f, env, n.kids[0])
    if is_u64_const_leaf(n.kids[1]) and rt == "u64":
        bt = "big"
        b = gen_big_value(m, f, env, n.kids[1])
    else:
        b = gen_expr(m, f, env, n.kids[1])
    m.expect = exp
    fn: str = big_bin_rt(op)
    a = coerce(m, f, a, at, "big")
    b = coerce(m, f, b, bt, "big")
    if rty == IR_FLOAT:
        return e_call_rt(m, f, fn, IR_FLOAT, [a, b])
    r: int = e_call_rt(m, f, fn, "big", [a, b])
    rc_temp_push(m, f, r)
    return r


# Sequence repeat/concat, dict merge, range value domain (expression ops / sequence builtins).
def builtin_dict_ty(m: IrMod, env: Env, n: Node) -> str:
    # Static result type of builtin dict()/dict(d)/dict(pairs)/dict(**kwargs) (typecheck
    # convention; empty args take the annotated type when an annotation expectation exists).
    db0: list[Node] = maybe_grp(n, "args:")
    if (len(db0) == 0 or m.policy.call_binding) and m.expect[0:5] == "dict[":
        return m.expect
    return builtin_dict_call_ty(m, env, n)


def numeric_bin(m: IrMod, f: IrFn, kind: str, ty: str, a: int, b: int) -> int:
    if ty == IR_FLOAT and m.policy.numeric_protocol:
        # True division retains the language's IEEE divsd semantics.
        if kind == "floordiv":
            return e_call_rt(m, f, "pa_math_floor_div", ty, [a, b])
        if kind == "mod":
            return e_call_rt(m, f, "pa_math_float_mod", ty, [a, b])
        if kind == "pow":
            return e_call_rt(m, f, "pa_math_float_pow", ty, [a, b])
    return e_bin_ty(m, f, kind, ty, a, b)


def builtin_divmod_ty(m: IrMod, env: Env, n: Node) -> str:
    # Static result type of builtin divmod (either arg big -> both sides widen to big,
    # tuple element type big; else int/bool domain -> int tuple).
    dm0: list[Node] = maybe_grp(n, "args:")
    if len(dm0) != 2:
        unsup("divmod argument count")
    dmt0: str = expr_type(m, env, dm0[0])
    dmt1: str = expr_type(m, env, dm0[1])
    if (dmt0 == IR_FLOAT or dmt1 == IR_FLOAT) and is_num_ty(dmt0) == 1 and is_num_ty(dmt1) == 1:
        return "tuple[float, float]"
    if dmt0 == "big" or dmt1 == "big":
        return "tuple[big, big]"
    if (dmt0 == IR_INT or dmt0 == IR_BOOL) and (dmt1 == IR_INT or dmt1 == IR_BOOL):
        return "tuple[int, int]"
    unsup("divmod on " + dmt0 + "/" + dmt1)
    return ""


def gen_builtin_divmod(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # Builtin divmod(a, b) (builtin -O0 form): evaluate both sides, then widen to big
    # by AST type (no coerce on the int path); quotient/remainder each emit one
    # bin/pa_big_*; only the result tuple is pushed to the temp stack (tuple owns both).
    dd: list[Node] = maybe_grp(n, "args:")
    if len(dd) != 2:
        unsup("divmod argument count")
    at: str = expr_type(m, env, dd[0])
    bt: str = expr_type(m, env, dd[1])
    if at == "big" or bt == "big":
        # Builtin divmod -O0 order: widen each operand to big immediately after
        # evaluating it (divmod(7, a) emits const.int/pa_big_from_i64 before load.global a).
        a: int = gen_expr(m, f, env, dd[0])
        a = coerce(m, f, a, at, "big")
        b: int = gen_expr(m, f, env, dd[1])
        b = coerce(m, f, b, bt, "big")
        q: int = e_call_rt(m, f, "pa_big_floordiv", "big", [a, b])
        r: int = e_call_rt(m, f, "pa_big_mod", "big", [a, b])
        t: int = e_tuple_new(m, f, [q, r], "tuple[big, big]")
        rc_temp_push(m, f, t)
        return t
    if (at == IR_FLOAT or bt == IR_FLOAT) and is_num_ty(at) == 1 and is_num_ty(bt) == 1:
        x: int = coerce(m, f, gen_expr(m, f, env, dd[0]), at, IR_FLOAT)
        y: int = coerce(m, f, gen_expr(m, f, env, dd[1]), bt, IR_FLOAT)
        quot: int = numeric_bin(m, f, "floordiv", IR_FLOAT, x, y)
        rem: int = numeric_bin(m, f, "mod", IR_FLOAT, x, y)
        pair: int = e_tuple_new(m, f, [quot, rem], "tuple[float, float]")
        rc_temp_push(m, f, pair)
        return pair
    if (at != IR_INT and at != IR_BOOL) or (bt != IR_INT and bt != IR_BOOL):
        unsup("divmod on " + at + "/" + bt)
    a2: int = gen_expr(m, f, env, dd[0])
    a2 = coerce(m, f, a2, at, IR_INT)
    b2: int = gen_expr(m, f, env, dd[1])
    b2 = coerce(m, f, b2, bt, IR_INT)
    q2: int = e_bin(m, f, "floordiv", a2, b2)
    r2: int = e_bin(m, f, "mod", a2, b2)
    t2: int = e_tuple_new(m, f, [q2, r2], "tuple[int, int]")
    rc_temp_push(m, f, t2)
    return t2


# Static name of builtin type objects (type(x) payload / isinstance target convention).
def ty_static_name(t: str) -> str:
    if t == IR_INT or is_fixed_wide_ty(t):
        return "int"
    if t == IR_STR:
        return "str"
    if t == IR_FLOAT:
        return "float"
    if t == IR_BOOL:
        return "bool"
    if t == "bytes":
        return "bytes"
    if ty_is_list_ty(t) == 1:
        return "list"
    if ty_is_dict_ty(t):
        return "dict"
    if ty_is_tuple_ty(t) == 1:
        return "tuple"
    return ""


def exc_isinstance_builtin_name(tn: Node) -> str:
    # isinstance target is a builtin exception name (full table incl.
    # BaseException/OSError/...) -> return the exception name string.
    if not is_name_expr(tn):
        return ""
    nm: str = head_args(tn.head)
    if is_exc_name(nm):
        return nm
    return ""


def exc_isinstance_class_name(m: IrMod, tn: Node) -> str:
    if is_name_expr(tn):
        nm2: str = head_args(tn.head)
        cix2: int = cls_find(m.imports, nm2)
        if cix2 >= 0 and m.imports.registry.items[cix2].is_exc == 1:
            return exc_local_key(m, nm2)
        fr: PySymbolBinding = pymod_from_row(m.imports, nm2)
        if fr.kind == 3:
            ci2: int = pymodcls_exc_lookup(m.imports, fr.mod, fr.member)
            if ci2 >= 0:
                return m.imports.layouts[ci2].key
        return ""
    return pymodcls_exc_of_node(m, tn)


def class_bool_value(m: IrMod, f: IrFn, v: int, ty: str) -> int:
    ci: int = cls_find(m.imports, ty)
    if ci < 0:
        # __bool__ of pure Python module classes (decimal.Decimal etc.): module class
        # instances are handled as classes, bool(x) uses the same __bool__ slot.
        pci: int = pymodcls_by_ty(m.imports, ty)
        if pci >= 0:
            row: int = pymodcls_method_row(m.imports, pci, "__bool__")
            if row < 0 or m.imports.methods[row].kind != 0 or m.imports.methods[row].signature.ret != IR_BOOL:
                unsup("bool() of unmodeled class " + ty)
            return e_vcall(m, f, m.imports.methods[row].slot, IR_BOOL, [v])
        unsup("bool() of unmodeled class " + ty)
    cl: Cls = m.imports.registry.items[ci]
    bi: int = cls_lk_find(cl, "__bool__")
    if bi >= 0 and cl.lk_rets[bi] == IR_BOOL and len(cl.lk_ptys[bi]) == 1:
        return e_vcall(m, f, cl.lk_slots[bi], IR_BOOL, [v])
    if bi >= 0:
        unsup("__bool__ signature")
    li: int = cls_lk_find(cl, "__len__")
    if li < 0:
        return e_const_bool(m, f, 1)
    if len(cl.lk_ptys[li]) != 1 or cl.lk_rets[li] != IR_INT:
        unsup("__len__ signature")
    size: int = e_vcall(m, f, cl.lk_slots[li], IR_INT, [v])
    return e_cmp(m, f, "ne", size, e_const_int(m, f, 0))


def tuple_isinstance(m: IrMod, f: IrFn, env: Env, arg: Node, st: str, targets: Node) -> int:
    obj: int = gen_expr(m, f, env, arg)
    found: int = e_const_bool(m, f, 0)
    for item in targets.kids:
        if not is_name_expr(item):
            unsup("nested isinstance tuple")
        name: str = head_args(item.head)
        cid: int = cls_find(m.imports, name)
        if exc_isinstance_builtin_name(item) != "" and (is_exc_value_ty(m.imports, st) or st == "unknown"):
            target: int = e_const_str(m, f, intern_str(m, name))
            exc_hit: int = e_call_rt(m, f, "pa_is_exc", IR_BOOL, [obj, target])
            found = e_bin_ty(m, f, "or", IR_BOOL, found, exc_hit)
            continue
        if cid >= 0 and cls_find(m.imports, st) >= 0:
            bit: int = e_call_rt(m, f, "pa_is_instance_of", IR_BOOL, [obj, e_const_int(m, f, cls_id_hash(m.identity.runtime_name + "." + name))])
            found = e_bin_ty(m, f, "or", IR_BOOL, found, bit)
        elif name in ("object", "bytes", "str", "int", "bool", "float", "list", "tuple", "dict"):
            match0: int = isinstance_static_ok(st, name)
            if match0 < 0:
                unsup("isinstance tuple subject " + st)
            if match0 == 1:
                found = e_const_bool(m, f, 1)
        else:
            unsup("isinstance tuple member " + name)
    return found


def folded_isinstance(m: IrMod, f: IrFn, env: Env, subject: Node, hit: int) -> int:
    if m.policy.single_evaluation:
        gen_expr(m, f, env, subject)
    return e_const_bool(m, f, hit)


def gen_builtin_isinstance(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # Constant folding may elide the test but not evaluation of its subject.
    ia: list[Node] = maybe_grp(n, "args:")
    if len(ia) != 2:
        unsup("isinstance argument count")
    tn: Node = ia[1]
    st: str = expr_type(m, env, ia[0])
    if tn.kind == "SEQ" and tn.head == "Tuple":
        return tuple_isinstance(m, f, env, ia[0], st, tn)
    # isinstance exception-class targets (three exception branches: builtin exception
    # name / custom exception class / module exception class) -> runtime pa_is_exc(value, class name string).
    eb: str = exc_isinstance_builtin_name(tn)
    ec: str = ""
    if eb == "":
        ec = exc_isinstance_class_name(m, tn)
    if eb != "" or ec != "":
        okx: bool = False
        if st == "unknown" or st == IR_EXC or is_exc_name(st):
            okx = True
        elif eb != "":
            # Builtin exception name target: this branch also accepts static Class types
            # (rich exception instance / plain class instance / module class instance) ->
            # decided at runtime (yields false at runtime).
            if ty_is_cls(m.imports, st) or pymodcls_is_ty(m.imports, st) or pymodcls_is_exc_ty(m.imports, st):
                okx = True
            elif natcls_is_ty(st):
                okx = True
        nmx: str = eb
        if nmx == "":
            nmx = ec
        if not okx:
            return folded_isinstance(m, f, env, ia[0], 0)
        vx: int = gen_expr(m, f, env, ia[0])
        sx: int = e_const_str(m, f, intern_str(m, nmx))
        return e_call_rt(m, f, "pa_is_exc", IR_BOOL, [vx, sx])
    tcix: int = pymodcls_expr_class(m.imports, tn)
    if tcix >= 0:
        # Cross-module module class: class id uses the defining module cls.qual convention (module name.class name FNV-1a).
        vx2: int = gen_expr(m, f, env, ia[0])
        cidx: int = e_const_int(m, f, cls_id_hash(m.imports.layouts[tcix].key))
        return e_call_rt(m, f, "pa_is_instance_of", IR_BOOL, [vx2, cidx])
    if not is_name_expr(tn):
        unsup("isinstance target shape")
    nm: str = head_args(tn.head)
    abc_row: PySymbolBinding = pymod_from_row(m.imports, nm)
    if abc_row.kind > 0 and abc_row.mod == "collections.abc" and abc_row.kind == 3:
        abc_full: str = abc_row.mod + "." + abc_row.member
        abc_obj: int = gen_expr(m, f, env, ia[0])
        if st == IR_FLOAT:
            abc_obj = coerce(m, f, abc_obj, st, "unknown")
        abc_name: int = e_const_str(m, f, intern_str(m, abc_full))
        return e_call_rt(m, f, "pa_is_named_class", IR_BOOL, [abc_obj, abc_name])
    tgt: str = ty_static_name(st)
    hit: int = 0
    if nm == "object":
        # object target is always true (static folding convention).
        return folded_isinstance(m, f, env, ia[0], 1)
    if nm == "int":
        if st == IR_BOOL:
            hit = 1
        elif tgt == "int":
            hit = 1
    elif nm == "complex":
        if st == "complex":
            hit = 1
    elif nm in ("bool", "str", "float", "bytes"):
        if tgt == nm:
            hit = 1
    elif nm in ("list", "dict", "tuple", "slice"):
        if nm == "slice" and st == "unknown":
            return e_call_rt(m, f, "pa_is_slice", IR_BOOL, [gen_expr(m, f, env, ia[0])])
        if tgt == nm or (nm == "slice" and st == "slice"):
            hit = 1
    elif nm == "set":
        # Module chain: copy.py's isinstance(x, set) (reflection builtin kind_is(Set)
        # branch; the set target was previously missing -> fail-closed).
        if tgt == "set":
            hit = 1
    elif cls_find(m.imports, nm) >= 0:
        # Class target (reflection builtin Class branch) -> runtime
        # pa_is_instance_of(value, class id). Class id = fnv1a64("__main__." + class name)
        # as signed int64 (module symbol class id convention).
        v: int = gen_expr(m, f, env, ia[0])
        cid: int = e_const_int(m, f, cls_id_hash(m.identity.runtime_name + "." + nm))
        return e_call_rt(m, f, "pa_is_instance_of", IR_BOOL, [v, cid])
    else:
        # A statically known type[C] target can fold to a boolean constant.
        cvt9: str = class_val_ty(m, env, tn)
        if cvt9 != "":
            cnv9: str = cvt9[5:len(cvt9) - 1]
            pci9: int = pymodcls_by_ty(m.imports, cnv9)
            if pci9 >= 0:
                if st == cnv9:
                    return folded_isinstance(m, f, env, ia[0], 1)
                if st == "unknown" or pymodcls_is_ty(m.imports, st):
                    v9m: int = gen_expr(m, f, env, ia[0])
                    cid9m: int = e_const_int(m, f, cls_id_hash(m.imports.layouts[pci9].key))
                    return e_call_rt(m, f, "pa_is_instance_of", IR_BOOL, [v9m, cid9m])
                return folded_isinstance(m, f, env, ia[0], 0)
            if st == cnv9:
                return folded_isinstance(m, f, env, ia[0], 1)
            if st != "unknown" and cls_find(m.imports, st) >= 0:
                tci9: int = cls_find(m.imports, st)
                if mi_mro_has(m.imports.registry.items[tci9].mro, cls_find(m.imports, cnv9)) == 1:
                    return folded_isinstance(m, f, env, ia[0], 1)
            if st == "unknown":
                v9: int = gen_expr(m, f, env, ia[0])
                cid9: int = e_const_int(m, f, cls_id_hash(m.identity.runtime_name + "." + cnv9))
                return e_call_rt(m, f, "pa_is_instance_of", IR_BOOL, [v9, cid9])
            return folded_isinstance(m, f, env, ia[0], 0)
        unsup("isinstance target " + nm)
    if tgt == "" and hit == 0:
        # Static type is fixed (exception value / class instance / None / function value /
        # ...) but belongs to no modeled builtin type family -> kind_is hits nothing ->
        # const false (object target already returned true above; type target still fail-closed).
        if st == "":
            unsup("isinstance of " + st)
        if ty_union_domain(st) == 1:
            # Production type_tags mode: builtin targets in the unknown domain use the
            # runtime tag test pa_any_type_is(v, 0, code), rather than the probe/const
            # false convention of type_tags off (the latter is silently false for int/bool/
            # bytes/None/tuple/set, see historical design notes section 4.4).
            if m.facts.type_tags == 1:
                code: int = tt_type_code(nm)
                if code >= 0:
                    vtt: int = gen_expr(m, f, env, ia[0])
                    return e_call_rt(m, f, "pa_any_type_is", IR_BOOL,
                                     [vtt, e_const_int(m, f, 0),
                                      e_const_int(m, f, code)])
            # Static type in the unknown domain (incl. explicit unions): reflection builtin
            # branch with type_tags off (canonical convention): builtins with a runtime
            # probe use pa_is_str/pa_is_seq/pa_is_dict/pa_is_complex/pa_any_is_float
            # (evaluating the arg); undecidable builtins (int/bool/bytes/range/type/...)
            # are const false (no evaluation).
            if nm == "str":
                return e_call_rt(m, f, "pa_is_str", IR_BOOL, [gen_expr(m, f, env, ia[0])])
            if nm in ("list", "tuple"):
                return e_call_rt(m, f, "pa_is_seq", IR_BOOL, [gen_expr(m, f, env, ia[0])])
            if nm == "dict":
                return e_call_rt(m, f, "pa_is_dict", IR_BOOL, [gen_expr(m, f, env, ia[0])])
            if nm == "complex":
                return e_call_rt(m, f, "pa_is_complex", IR_BOOL, [gen_expr(m, f, env, ia[0])])
            if nm == "float":
                return e_call_rt(m, f, "pa_any_is_float", IR_BOOL, [gen_expr(m, f, env, ia[0])])
            return folded_isinstance(m, f, env, ia[0], 0)
        return folded_isinstance(m, f, env, ia[0], 0)
    return folded_isinstance(m, f, env, ia[0], hit)


def ty_is_range_ty(t: str) -> bool:
    if t == "range":
        return True
    if len(t) > 6 and t.startswith("range[") and t[len(t) - 1] == "]":
        return True
    return False


def range_attr_ty(attr: str) -> str:
    # The three read-only range attributes.
    if attr in ("start", "stop", "step"):
        return IR_INT
    unsup("range attribute ." + attr)
    return ""


def range_call_ty(m: IrMod, env: Env, n: Node) -> str:
    # typecheck: range(start,stop,step) args must be numeric domain, result range[int].
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 3:
        unsup("range() 参数个数")
    i: int = 0
    while i < len(args):
        at: str = expr_type(m, env, args[i])
        # Module chain: unknown args pass through as the int domain (typecheck allows
        # unknown; coerce(unknown->int) is a machine-word pass-through; stdlib/calendar.py comprehension loop).
        if at != IR_INT and at != IR_BOOL and at != "unknown":
            unsup("range() 实参类型 " + at + " @line " + str(m.cur_line))
        i += 1
    return "range[int]"


def seq_ty_ok(t: str) -> bool:
    if t == IR_STR or t == "bytes":
        return True
    if ty_is_list_ty(t) == 1 or ty_is_tuple_ty(t) == 1:
        return True
    return False


def seq_rep_ty(scope_ctx: PyImportContext, t: str) -> str:
    # Repeat result type (typecheck convention): str/bytes/list unchanged; homogeneous
    # tuple -> tuple[E, ...] (variadic).
    if t == IR_STR or t == "bytes":
        return t
    if ty_is_list_ty(t) == 1:
        return t
    ets: list[str] = scope_ctx.semantic.types.tuple_elements(t)
    if len(ets) == 2 and ets[1] == "...":
        return t
    if len(ets) >= 1:
        i: int = 1
        while i < len(ets):
            if ets[i] != ets[0]:
                unsup("tuple repeat on heterogeneous " + t)
            i += 1
        return "tuple[" + ets[0] + ", ...]"
    unsup("tuple repeat on " + t)
    return ""


def seq_concat_ty(scope_ctx: PyImportContext, lt: str, rt: str) -> str:
    # list+list same element type; tuple+tuple concatenates element-wise (typecheck fixed-length expansion).
    if ty_is_list_ty(lt) == 1 and ty_is_list_ty(rt) == 1:
        if scope_ctx.semantic.types.list_element(lt) != scope_ctx.semantic.types.list_element(rt):
            unsup("list concat elem mismatch: " + lt + " + " + rt)
        return lt
    if ty_is_tuple_ty(lt) == 1 and ty_is_tuple_ty(rt) == 1:
        ea: list[str] = scope_ctx.semantic.types.tuple_elements(lt)
        eb: list[str] = scope_ctx.semantic.types.tuple_elements(rt)
        if (len(ea) == 2 and ea[1] == "...") or (len(eb) == 2 and eb[1] == "..."):
            if len(ea) == 2 and len(eb) == 2 and ea[0] == eb[0]:
                return "tuple[" + ea[0] + ", ...]"
            unsup("tuple concat with variadic")
        s: str = "tuple["
        i: int = 0
        while i < len(ea):
            if i > 0:
                s += ", "
            s += ea[i]
            i += 1
        i = 0
        while i < len(eb):
            s += ", " + eb[i]
            i += 1
        return s + "]"
    return ""


def binop_seq_ty(scope_ctx: PyImportContext, op: str, lt: str, rt: str) -> str:
    if op == "*":
        if (rt == IR_INT or rt == IR_BOOL) and seq_ty_ok(lt):
            return seq_rep_ty(scope_ctx, lt)
        if (lt == IR_INT or lt == IR_BOOL) and seq_ty_ok(rt):
            return seq_rep_ty(scope_ctx, rt)
        return ""
    if op == "+":
        return seq_concat_ty(scope_ctx, lt, rt)
    if op == "|":
        if scope_ctx.semantic.types.dict_key(lt) != "" and scope_ctx.semantic.types.dict_key(rt) != "":
            return lt
    return ""


def gen_seq_repeat(m: IrMod, f: IrFn, env: Env, n: Node, lt: str, rt: str) -> int:
    # Evaluate both sides in order, coerce the count to int, call
    # Str/Bytes/List Repeat; result def_heap (push_temp + fresh).
    a: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
    b: int = gen_expr(m, f, env, n.kids[1])
    seq_ty: str = lt
    seq_v: int = a
    cnt_v: int = b
    cnt_ty: str = rt
    if seq_ty_ok(rt):
        seq_ty = rt
        seq_v = b
        cnt_v = a
        cnt_ty = lt
    cnt_v = coerce(m, f, cnt_v, cnt_ty, IR_INT)
    rty: str = seq_rep_ty(m.imports, seq_ty)
    fn: str = "pa_list_repeat"
    if seq_ty == IR_STR:
        fn = "pa_str_repeat"
    elif seq_ty == "bytes":
        fn = "pa_bytes_repeat"
    v: int = e_call_rt(m, f, fn, rty, [seq_v, cnt_v])
    rc_temp_push(m, f, v)
    return v


def gen_seq_concat(m: IrMod, f: IrFn, env: Env, n: Node, lt: str, rt: str) -> int:
    # list/tuple concat = list copy(left) -> push_temp+fresh -> list extend(copy, right).
    # The copy's IR type annotation is the result type.
    a: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
    b: int = gen_expr(m, f, env, n.kids[1])
    rty: str = seq_concat_ty(m.imports, lt, rt)
    if rty == "":
        unsup("seq concat " + lt + " + " + rt)
    v: int = e_call_rt(m, f, "pa_list_copy", rty, [a])
    rc_temp_push(m, f, v)
    e_call_rt_void(m, f, "pa_list_extend", [v, b])
    return v


def gen_dict_union(m: IrMod, f: IrFn, env: Env, n: Node, lt: str) -> int:
    # dict | dict = dict copy(left) -> push_temp+fresh -> DictUpdate(copy, right).
    a: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
    b: int = gen_expr(m, f, env, n.kids[1])
    v: int = e_call_rt(m, f, "pa_dict_copy", lt, [a])
    rc_temp_push(m, f, v)
    e_call_rt_void(m, f, dict_source_op(m, env, lt, n.kids[1], "dict union"), [v, b])
    return v


# User class / module class arithmetic operators:
# binary dunder lowering + -O0 form of dunder calls.
def emit_cls_dunder2(m: IrMod, f: IrFn, ci: Cls, mi: int, recv: int,
                     other: int, aty: str) -> int:
    # Binary dunder: coerce the arg to the param type then vcall; heap returns use
    # def_heap (rc_temp + fresh), scalars are not registered.
    av: int = coerce(m, f, other, aty, ci.lk_ptys[mi][1])
    ret: str = ci.lk_rets[mi]
    if ret == "":
        unsup("class " + ci.name + "." + ci.lk_names[mi] + " return type not inferred")
    res: int = e_vcall(m, f, ci.lk_slots[mi], ret, [recv, av])
    rc_method_result(m, f, res, ret)
    return res


def emit_pm_dunder2(m: IrMod, f: IrFn, ci: int, row: int, recv: int,
                    other: int, aty: str) -> int:
    # Module class binary dunder (method table PM_*; slot = first-seen order of method names in the module).
    pt: str = m.imports.methods[row].signature.params[0]
    ret: str = m.imports.methods[row].signature.ret
    if ret == "":
        unsup("module class " + m.imports.layouts[ci].name + "." + m.imports.methods[row].name +
              " return type not annotated")
    if (pt or "unknown") != aty:
        other = coerce(m, f, other, aty, pt or "unknown")
    res: int = e_vcall(m, f, m.imports.methods[row].slot, ret, [recv, other])
    rc_method_result(m, f, res, ret)
    return res


def gen_dunder_binop_side(m: IrMod, f: IrFn, env: Env, n: Node, st: str,
                          ot: str, name: str, mirror: int) -> int:
    # Dunder dispatch for one side (mirror=0 left operand forward / =1 right operand
    # reflected); returns -1 when no impl is available, letting the caller keep dispatching.
    ci: int = cls_find(m.imports, st)
    if ci >= 0 and m.imports.registry.items[ci].is_exc == 0:
        mi: int = cls_lk_find(m.imports.registry.items[ci], name)
        if mi < 0 or not dunder_lk_sig_ok(m.imports, m.imports.registry.items[ci], mi, 1):
            return -1
        if dunder_arg_ok(m.imports, m.imports.registry.items[ci].lk_ptys[mi][1], ot) == 0:
            return -1
        va: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
        vb: int = gen_expr(m, f, env, n.kids[1])
        if mirror == 1:
            return emit_cls_dunder2(m, f, m.imports.registry.items[ci], mi, vb, va, ot)
        return emit_cls_dunder2(m, f, m.imports.registry.items[ci], mi, va, vb, ot)
    pci: int = pymodcls_by_ty(m.imports, st)
    if pci >= 0:
        row: int = pymodcls_method_row(m.imports, pci, name)
        if row < 0 or m.imports.methods[row].kind != 0 or len(m.imports.methods[row].signature.params) != 1:
            return -1
        if m.imports.methods[row].signature.params[0][0:1] == "*":
            return -1
        if dunder_arg_ok(m.imports, m.imports.methods[row].signature.params[0], ot) == 0:
            return -1
        va2: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
        vb2: int = gen_expr(m, f, env, n.kids[1])
        if mirror == 1:
            return emit_pm_dunder2(m, f, pci, row, vb2, va2, ot)
        return emit_pm_dunder2(m, f, pci, row, va2, vb2, ot)
    return -1



# Augmented assignment on class instance targets (cls_involved branch of augmented assignment lowering).
def aug_dunder_pick(imports_ctx: PyImportContext, cl: Cls, name: str, oty: str) -> int:
    # Candidate method index (-1 = no usable impl): signature has 1 positional param
    # besides self and the arg type is compatible (dunder call arg_types criterion).
    mi: int = cls_lk_find(cl, name)
    if mi < 0 or not dunder_lk_sig_ok(imports_ctx, cl, mi, 1):
        return -1
    if dunder_arg_ok(imports_ctx, cl.lk_ptys[mi][1], oty) == 0:
        return -1
    return mi


def gen_dunder_aug(m: IrMod, f: IrFn, env: Env, tg: Node, tty: str, val: Node,
                   vty: str, op: str) -> list[str]:
    # Augmented assignment: __i<op>__ first, then the plain forward dunder, finally
    # the right operand's reflected version. Evaluate the target before the right side;
    # return [vreg text, result type], or an empty list when no impl is available.
    nm: list[str] = dunder_binop_names(aug_bin_sym(op))
    if not nm:
        return []
    iname: str = "__i" + nm[0][2:len(nm[0])]
    lci: int = cls_find(m.imports, tty)
    rci: int = cls_find(m.imports, vty)
    mi: int = -1
    mirror: bool = False
    if lci >= 0:
        mi = aug_dunder_pick(m.imports, m.imports.registry.items[lci], iname, vty)
        if mi < 0:
            mi = aug_dunder_pick(m.imports, m.imports.registry.items[lci], nm[0], vty)
    if mi < 0 and rci >= 0:
        mi = aug_dunder_pick(m.imports, m.imports.registry.items[rci], nm[1], tty)
        mirror = True
    if mi < 0:
        return []
    ci: Cls = m.imports.registry.items[lci]
    if mirror:
        ci = m.imports.registry.items[rci]
    cur: int = aug_read(m, f, env, tg)
    rv: int = gen_expr(m, f, env, val)
    res: int = -1
    if mirror:
        res = emit_cls_dunder2(m, f, ci, mi, rv, cur, tty)
    else:
        res = emit_cls_dunder2(m, f, ci, mi, cur, rv, vty)
    return [str(res), ci.lk_rets[mi]]


def aug_dunder_retype(m: IrMod, f: IrFn, env: Env, tg: Node, tty: str,
                      rty: str) -> None:
    # When the result type differs from the target's declared type (w += 2: W -> int),
    # the target slot degrades to unknown per typecheck's join convention (later reads
    # go dynamic). Attribute/subscript targets do not model slot widening -> fail-closed.
    if rty == tty or rty == "" or tty == "unknown":
        return
    if not is_name_expr(tg):
        unsup("augassign dunder result type " + rty + " on non-name target")
        return
    nm: str = head_args(tg.head)
    s: int = fn_slot_find(f, nm)
    if s >= 0:
        f.slot_ty[s] = "unknown"
        f.ownership.mark_dynamic(s)
        if env.find(nm) >= 0:
            env.set(nm, "unknown")
        return
    gi: int = gfind(m, nm)
    if gi < 0:
        unsup("augassign to unknown name " + nm)
    m.globals_t[gi] = "unknown"
    # Module-level globals are also registered in the module env by setup_globals
    # (expr_type checks env first), so the slot join degradation must sync to env or
    # later reads still lower using the old class type.
    if env.find(nm) >= 0:
        env.set(nm, "unknown")

def gen_dunder_binop(m: IrMod, f: IrFn, env: Env, n: Node, op: str,
                     lt: str, rt: str) -> int:
    # Binary dunder lowering: left operand's __add__ etc. first, then right operand's
    # __radd__ etc.; both sides evaluated left to right.
    nm: list[str] = dunder_binop_names(op)
    if not nm:
        return -1
    r: int = gen_dunder_binop_side(m, f, env, n, lt, rt, nm[0], 0)
    if r >= 0:
        return r
    return gen_dunder_binop_side(m, f, env, n, rt, lt, nm[1], 1)


def gen_dunder_unary_named(m: IrMod, f: IrFn, env: Env, arg: Node,
                           oty: str, name: str) -> int:
    # Unary dunder (__neg__/__pos__/__invert__/__abs__): evaluate the operand then
    # vcall; return type = declared method return type (heap values use def_heap).
    ci: int = cls_find(m.imports, oty)
    if ci >= 0 and m.imports.registry.items[ci].is_exc == 0:
        mi: int = cls_lk_find(m.imports.registry.items[ci], name)
        if mi < 0 or not dunder_lk_sig_ok(m.imports, m.imports.registry.items[ci], mi, 0):
            return -1
        ret: str = m.imports.registry.items[ci].lk_rets[mi]
        if ret == "":
            ret = "unknown"
        v: int = gen_expr(m, f, env, arg)
        res: int = e_vcall(m, f, m.imports.registry.items[ci].lk_slots[mi], ret, [v])
        rc_method_result(m, f, res, ret)
        return res
    pci: int = pymodcls_by_ty(m.imports, oty)
    if pci >= 0:
        row: int = pymodcls_method_row(m.imports, pci, name)
        if row < 0 or m.imports.methods[row].kind != 0 or len(m.imports.methods[row].signature.params) != 0:
            return -1
        ret2: str = m.imports.methods[row].signature.ret
        if ret2 == "":
            unsup("module class " + m.imports.layouts[pci].name + "." + name +
                  " return type not annotated")
        v2: int = gen_expr(m, f, env, arg)
        res2: int = e_vcall(m, f, m.imports.methods[row].slot, ret2, [v2])
        rc_method_result(m, f, res2, ret2)
        return res2
    return -1


def gen_dunder_unary(m: IrMod, f: IrFn, env: Env, n: Node, op: str) -> int:
    # Class instance branch of unary lowering; -1 = non-class / no impl (falls through to the numeric path).
    name: str = dunder_unary_name(op)
    if name == "":
        return -1
    oty: str = expr_type(m, env, n.kids[0])
    # Unary ~ in the unknown domain (dynamic big integers: AnyInvert(v, any_desc),
    # runtime dispatches big/int by tag; result push_temp_unknown, no tag variant at
    # -O0, the desc constant only affects IR shape).
    if op == "~" and m.semantic.dynamic_big and ty_union_domain(oty) == 1:
        vu: int = gen_expr(m, f, env, n.kids[0])
        uv: int = e_call_rt(m, f, "pa_any_invert", "unknown",
                            [vu, e_const_int(m, f, any_desc_of(m.imports, "unknown"))])
        rc_temp_push_unknown(m, f, uv)
        return uv
    return gen_dunder_unary_named(m, f, env, n.kids[0], oty, name)


def gen_binop(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    op: str = head_args(n.head)
    kind: str = ""
    if op == "+":
        kind = "add"
    elif op == "-":
        kind = "sub"
    elif op == "*":
        kind = "mul"
    elif op == "/":
        kind = "div"
    elif op == "//":
        kind = "floordiv"
    elif op == "%":
        kind = "mod"
    elif op == "**":
        kind = "pow"
    elif op == "@":
        kind = "matmul"
    elif op == "&":
        kind = "and"
    elif op == "|":
        kind = "or"
    elif op == "^":
        kind = "xor"
    elif op == "<<":
        kind = "shl"
    elif op == ">>":
        kind = "shr"
    else:
        unsup("binary op " + op + " (IR 形态超出 asm.py 子集)")
    lt: str = expr_type(m, env, n.kids[0])
    rt: str = expr_type(m, env, n.kids[1])
    # Optional operand value dispatch uses the inner type (narrowed expr static type);
    # IR type text/coerce still use the original Optional form (slot type unchanged).
    lts: str = ty_opt_strip(lt)
    rts: str = ty_opt_strip(rt)
    # Expression binary lowering: str/bytes % is handled before the Path/sequence branches.
    if op == "%" and (lt == IR_STR or lt == "bytes"):
        return gen_percent_format(m, f, env, n, lt)
    # Path / str -> pa_path_join (Path __truediv__ branch; result push_temp + fresh,
    # slot stores take).
    if op == "/" and lt == "pathlib.Path":
        if rt != IR_STR:
            unsup("Path / " + rt)
        pv0: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
        sv0: int = gen_expr(m, f, env, n.kids[1])
        pj: int = e_call_rt(m, f, "pa_path_join", "pathlib.Path", [pv0, sv0])
        rc_temp_push(m, f, pj)
        return pj
    if op == "+" and lt == IR_STR and is_exc_value_ty(m.imports, rt):
        prefix: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
        exc: int = gen_expr(m, f, env, n.kids[1])
        msg: int = e_call_rt(m, f, "pa_exc_value_str", IR_STR, [exc])
        rc_temp_push(m, f, msg)
        joined: int = e_bin_ty(m, f, "add", IR_STR, prefix, msg)
        rc_temp_push(m, f, joined)
        return joined
    if op == "+" and lt == IR_STR and rt == IR_STR:
        a1: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
        b1: int = gen_expr(m, f, env, n.kids[1])
        v1: int = e_bin_ty(m, f, "add", IR_STR, a1, b1)
        rc_temp_push(m, f, v1)
        return v1
    if op == "+" and lt == "bytes" and rt == "bytes":
        # bytes + bytes uses the generic Bin like str + str (bin.add, result type bytes),
        # not pa_bytes_concat (that is the += stmt_assign form).
        ab1: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
        bb1: int = gen_expr(m, f, env, n.kids[1])
        vb1: int = e_bin_ty(m, f, "add", "bytes", ab1, bb1)
        rc_temp_push(m, f, vb1)
        return vb1
    sq: str = binop_seq_ty(m.imports, op, lts, rts)
    if sq != "":
        if op == "*":
            return gen_seq_repeat(m, f, env, n, lts, rts)
        if op == "|":
            return gen_dict_union(m, f, env, n, lts)
        return gen_seq_concat(m, f, env, n, lts, rts)
    if ty_is_set_ty(lts) and ty_is_set_ty(rts):
        if op in ("|", "&", "-", "^"):
            return gen_set_binop(m, f, env, n, op, lts, rts)
        unsup("binary op " + op + " on sets")
    # User class / module class instance arithmetic (after list/dict branches, before
    # complex/big/unknown/numeric branches; left operand first, then right reflected).
    if (ty_is_cls(m.imports, lts) or ty_is_cls(m.imports, rts) or
            pymodcls_is_ty(m.imports, lts) or pymodcls_is_ty(m.imports, rts)):
        dbv: int = gen_dunder_binop(m, f, env, n, op, lts, rts)
        if dbv >= 0:
            return dbv
    if op == "@":
        unsup("binary op @ (IR 形态超出 asm.py 子集)")
    if complex_pair(lts, rts):
        cop: str = "add" if op == "+" else ("sub" if op == "-" else "mul")
        if op == "/":
            cop = "div"
        elif op not in ("+", "-", "*"):
            unsup("complex binary operator " + op)
        ca: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
        cb: int = gen_expr(m, f, env, n.kids[1])
        ca = coerce(m, f, ca, lt, "complex")
        cb = coerce(m, f, cb, rt, "complex")
        cv: int = e_call_rt(m, f, "pa_complex_" + cop, "complex", [ca, cb])
        rc_temp_push(m, f, cv)
        return cv
    # datetime / timedelta arithmetic: typecheck and lowering live in natcls_dt_arith_*
    # (direct runtime entry calls). Must come before the numeric-domain check -- dt/td
    # are not numeric types, otherwise this falls into unsup("binary op ... on non-int").
    if natcls_dt_ty(lts) == 1 or natcls_dt_ty(rts) == 1 or \
            natcls_td_ty(lts) == 1 or natcls_td_ty(rts) == 1:
        dv2: int = natcls_dt_arith_gen(m, f, env, n, op, lts, rts)
        if dv2 >= 0:
            return dv2
        unsup("binary op " + op + " on datetime/timedelta")
    if lts == "big" or rts == "big":
        return gen_big_binop(m, f, env, n, op, lts, rts)
    if is_dyn_ty(lt) or is_dyn_ty(rt):
        # Unknown domain branch of expression binary lowering: either side unknown and
        # result type unknown -> pa_any_arith(aop, l, r, any_desc(l), any_desc(r)); an
        # unknown result uses push_temp_unknown (static type may be int or a heap box).
        # With dynamic big integers, try the dynamic big binary op first -- & | ^ ** << >>
        # use pa_any_big_binary(code, l, r, desc(l), desc(r)), runtime dispatches by
        # big/int/u64 (big_int_dynamic_ops: object & object / object ** 2).
        if m.semantic.dynamic_big:
            bcode: int = any_big_binary_code(op)
            if bcode >= 0:
                ba: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
                bb: int = gen_expr(m, f, env, n.kids[1])
                bop: int = e_const_int(m, f, bcode)
                bdl: int = e_const_int(m, f, any_big_desc(m.imports, lts))
                bdr: int = e_const_int(m, f, any_big_desc(m.imports, rts))
                bv: int = e_call_rt(m, f, "pa_any_big_binary", "unknown",
                                    [bop, ba, bb, bdl, bdr])
                rc_temp_push_unknown(m, f, bv)
                return bv
        aop: int = any_arith_code(op)
        ua: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
        ub: int = gen_expr(m, f, env, n.kids[1])
        opv: int = e_const_int(m, f, aop)
        dl: int = e_const_int(m, f, any_cmp_desc(m.imports, lt))
        dr: int = e_const_int(m, f, any_cmp_desc(m.imports, rt))
        uv: int = e_call_rt(m, f, "pa_any_arith", "unknown", [opv, ua, ub, dl, dr])
        rc_temp_push_unknown(m, f, uv)
        return uv
    if is_num_ty(lts) == 0 or is_num_ty(rts) == 0:
        unsup("binary op " + op + " on non-int")
    rty: str = binary_type(m.imports, op, lts, rts)
    # Evaluate both sides, then coerce each to the result type by AST type (-O0 convention).
    a: int = gen_expr(m, f, env, n.kids[0])
    b: int = gen_expr(m, f, env, n.kids[1])
    a = coerce(m, f, a, lt, rty)
    b = coerce(m, f, b, rt, rty)
    return numeric_bin(m, f, kind, rty, a, b)
