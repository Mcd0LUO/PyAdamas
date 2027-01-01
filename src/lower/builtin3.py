# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


def gen_sum_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # Homogeneous int/float list/tuple sum uses runtime reductions; fixed-width,
    # big, and unknown domains fall back to the scalar loop.
    args: list[Node] = sum_effective_args(n)
    acc_ty: str = sum_builtin_ret_ty(m, env, n)
    seq_ty: str = agg_seq_ty(m, env, args[0])
    if generator_elem_ty(seq_ty) != "":
        return sum_generator(m, f, env, args, seq_ty, acc_ty)
    if ty_is_tuple_ty(seq_ty) == 1:
        tets: list[str] = m.semantic.types.tuple_elements(seq_ty)
        if len(tets) > 1 and tets[1] != "...":
            ht_i: int = 1
            ht_diff: int = 0
            while ht_i < len(tets):
                if tets[ht_i] != tets[0]:
                    ht_diff = 1
                    break
                ht_i += 1
            if ht_diff == 1:
                return sum_hetero_tuple(m, f, env, args, seq_ty, tets, acc_ty)
    et: str = seq_elem_ty_l(m.imports, seq_ty)
    ints: bool = False
    floats: bool = False
    if ty_is_list_ty(seq_ty) == 1 or ty_is_tuple_ty(seq_ty) == 1:
        if (et == IR_INT or et == IR_BOOL) and (acc_ty == IR_INT or acc_ty == IR_BOOL):
            ints = True
        if et == IR_FLOAT and acc_ty == IR_FLOAT:
            floats = True
    if ty_is_range_ty(seq_ty):
        if acc_ty == IR_FLOAT:
            floats = True
        elif acc_ty == IR_INT:
            ints = True
        else:
            unsup("range sum accumulator " + acc_ty)
    if ints or floats:
        seqv: int = gen_agg_seq(m, f, env, args[0])
        startv: int = -1
        if floats:
            startv = e_const_float(m, f, 0.0)
        else:
            startv = e_const_int(m, f, 0)
        if len(args) == 2:
            st2: str = expr_type(m, env, args[1])
            sv2: int = gen_expr(m, f, env, args[1])
            startv = coerce(m, f, sv2, st2, acc_ty)
        sym: str = "pa_list_sum_i64"
        if floats:
            sym = "pa_list_sum_f64"
        if ty_is_range_ty(seq_ty):
            sym = "pa_range_sum_f64" if floats else "pa_range_sum_i64"
        return e_call_rt(m, f, sym, acc_ty, [seqv, startv])
    # Scalar loop blocks: sum.cond / sum.body / sum.incr / sum.end.
    seqv2: int = gen_agg_seq(m, f, env, args[0])
    seq_slot: int = fn_slot_new(f, seq_ty)
    # Manage temp slots with take/retain/old-dec ownership; a bare store
    # would double-free against the temp-stack watermark.
    store_tmp_slot(m, f, seq_slot, seqv2, seq_ty)
    nv: int = e_len(m, f, seqv2)
    n_slot: int = fn_slot_new(f, IR_INT)
    store_tmp_slot(m, f, n_slot, nv, IR_INT)
    idx_slot: int = fn_slot_new(f, IR_INT)
    store_tmp_slot(m, f, idx_slot, e_const_int(m, f, 0), IR_INT)
    acc_slot: int = fn_slot_new(f, acc_ty)
    startv2: int = 0
    if acc_ty == IR_FLOAT:
        startv2 = e_const_float(m, f, 0.0)
    elif acc_ty == "big":
        startv2 = e_const_big(m, f, "0")
    else:
        startv2 = e_const_int(m, f, 0)
    if len(args) == 2:
        st2b: str = expr_type(m, env, args[1])
        sv2b: int = gen_expr(m, f, env, args[1])
        startv2 = coerce(m, f, sv2b, st2b, acc_ty)
    store_tmp_slot(m, f, acc_slot, startv2, acc_ty)
    cond: int = fn_new_block(f, "sum.cond")
    body: int = fn_new_block(f, "sum.body")
    incr: int = fn_new_block(f, "sum.incr")
    end: int = fn_new_block(f, "sum.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    cv: int = e_load_slot(m, f, idx_slot, IR_INT)
    nvv: int = e_load_slot(m, f, n_slot, IR_INT)
    cc: int = e_cmp(m, f, "lt", cv, nvv)
    e_branch(m, f, cc, body, end)
    fn_switch(f, body)
    sv: int = e_load_slot(m, f, seq_slot, seq_ty)
    iv: int = e_load_slot(m, f, idx_slot, IR_INT)
    ev: int = e_index_get(m, f, sv, iv, et)
    evc: int = coerce(m, f, ev, et, acc_ty)
    if acc_ty == "big":
        bcur: int = e_load_slot(m, f, acc_slot, acc_ty)
        badd: int = e_call_rt(m, f, "pa_big_add", "big", [bcur, evc])
        # pa_big_add returns an owned value, not a temporary borrow.
        e_store_slot(m, f, acc_slot, badd)
        rc_dec(m, f, bcur)
    else:
        cur: int = e_load_slot(m, f, acc_slot, acc_ty)
        addv: int = e_bin_ty(m, f, "add", acc_ty, cur, evc)
        store_tmp_slot(m, f, acc_slot, addv, acc_ty)
    e_jump(m, f, incr)
    fn_switch(f, incr)
    iv2: int = e_load_slot(m, f, idx_slot, IR_INT)
    one: int = e_const_int(m, f, 1)
    nv2: int = e_bin(m, f, "add", iv2, one)
    store_tmp_slot(m, f, idx_slot, nv2, IR_INT)
    e_jump(m, f, cond)
    fn_switch(f, end)
    return e_load_slot(m, f, acc_slot, acc_ty)


def tuple_scalar_kind(et: str) -> int:
    # Tuple text fast path supports int, float, str, bool, and None.
    if et == IR_INT:
        return 0
    if et == IR_FLOAT:
        return 1
    if et == IR_STR:
        return 2
    if et == IR_BOOL:
        return 3
    if et == IR_NONE:
        return 4
    return -1


def tuple_text_concat(m: IrMod, f: IrFn, a: int, b: int) -> int:
    # pa_str_concat pushes a fresh owned string onto the temp stack.
    s: int = e_call_rt(m, f, "pa_str_concat", IR_STR, [a, b])
    rc_temp_push(m, f, s)
    return s


def gen_tuple_text(m: IrMod, f: IrFn, env: Env, arg: Node, tt: str) -> int:
    # Homogeneous scalars use pa_repr_tuple; empty tuple concatenates "(" + ")";
    # heterogeneous or non-scalar tuples fail closed.
    ets: list[str] = m.semantic.types.tuple_elements(tt)
    if len(ets) == 2 and ets[1] == "...":
        v0: str = ets[0]
        k0: int = tuple_scalar_kind(v0)
        if k0 < 0:
            unsup("repr() of a variadic tuple with element type '" + v0 + "'")
        tv0: int = gen_expr(m, f, env, arg)
        r0: int = e_call_rt(m, f, "pa_repr_tuple", IR_STR,
                            [tv0, e_const_int(m, f, k0)])
        rc_temp_push(m, f, r0)
        return r0
    if not ets:
        c0: int = e_const_str(m, f, intern_str(m, "("))
        c1: int = e_const_str(m, f, intern_str(m, ")"))
        return tuple_text_concat(m, f, c0, c1)
    et: str = ets[0]
    same: bool = True
    i: int = 1
    while i < len(ets):
        if ets[i] != et:
            same = False
        i += 1
    if not same:
        unsup("repr() of a heterogeneous tuple")
    k: int = tuple_scalar_kind(et)
    if k < 0:
        unsup("repr() of tuple with element type '" + et + "'")
    tv: int = gen_expr(m, f, env, arg)
    r: int = e_call_rt(m, f, "pa_repr_tuple", IR_STR, [tv, e_const_int(m, f, k)])
    rc_temp_push(m, f, r)
    return r


def gen_id_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # Evaluate id arg first; other values retype to int. Float has no stable
    # object identity in the unboxed representation, so fail closed.
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("id argument count")
    t0: str = expr_type(m, env, args[0])
    if t0 == IR_FLOAT:
        unsup("id(float)")
    v0: int = gen_expr(m, f, env, args[0])
    return e_mov(m, f, v0, IR_INT)


def tuple_ctor_ret_ty(m: IrMod, env: Env, n: Node) -> str:
    # Empty tuple is tuple[]; tuple(iterable) is tuple[elem, ...].
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 1:
        unsup("tuple argument count")
    if not args:
        return "tuple[]"
    t0: str = expr_type(m, env, args[0])
    if t0 == IR_STR:
        return "tuple[str, ...]"
    if t0 == "bytes":
        return "tuple[int, ...]"
    if ty_is_list_ty(t0) == 1:
        return "tuple[" + m.semantic.types.list_element(t0) + ", ...]"
    if ty_is_tuple_ty(t0) == 1:
        return "tuple[" + seq_elem_ty_l(m.imports, t0) + ", ...]"
    if ty_is_set_ty(t0):
        return "tuple[" + m.semantic.types.set_element(t0) + ", ...]"
    if ty_is_range_ty(t0) or t0 == "collections.deque":
        return "tuple[int, ...]"
    ult: str = user_iter_list_ty(m.imports, t0)
    if ult != "":
        return "tuple[" + m.semantic.types.list_element(ult) + ", ...]"
    classic_ty: str = classic_iter_elem_ty(m.imports, t0)
    if classic_ty != "":
        return "tuple[" + m.semantic.types.list_element(classic_ty) + ", ...]"
    if generator_elem_ty(t0) != "":
        return "tuple[" + generator_elem_ty(t0) + ", ...]"
    unsup("tuple(" + t0 + ")")
    return ""


def gen_tuple_ctor(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # Materialize iterable as a list and retype to tuple (same representation);
    # copy list/tuple sources first.
    args: list[Node] = maybe_grp(n, "args:")
    rty: str = tuple_ctor_ret_ty(m, env, n)
    if not args:
        tv0: int = e_tuple_new(m, f, [], rty)
        rc_temp_push(m, f, tv0)
        return tv0
    t0: str = expr_type(m, env, args[0])
    if t0 == IR_STR:
        av: int = gen_expr(m, f, env, args[0])
        rv: int = e_call_rt(m, f, "pa_str_to_list", "list[str]", [av])
        rc_temp_push_borrowed(m, f, rv)
        return e_mov(m, f, rv, rty)
    if t0 == "bytes":
        avb: int = gen_expr(m, f, env, args[0])
        rvb: int = e_call_rt(m, f, "pa_bytes_to_list", "list[int]", [avb])
        rc_temp_push_borrowed(m, f, rvb)
        return e_mov(m, f, rvb, rty)
    if ty_is_set_ty(t0):
        avs: int = gen_expr(m, f, env, args[0])
        ets: str = m.semantic.types.set_element(t0)
        rvs: int = e_call_rt(m, f, "pa_dict_keys", "list[" + ets + "]", [avs])
        rc_temp_push_borrowed(m, f, rvs)
        return e_mov(m, f, rvs, rty)
    if ty_is_list_ty(t0) == 1 or ty_is_tuple_ty(t0) == 1:
        avl: int = gen_expr(m, f, env, args[0])
        rvl: int = e_call_rt(m, f, "pa_list_copy", rty, [avl])
        rc_temp_push_borrowed(m, f, rvl)
        return rvl
    if ty_is_range_ty(t0) or t0 == "collections.deque":
        rvr: int = builtin_list_seq(m, f, env, args[0], t0)
        return e_mov(m, f, rvr, rty)
    ult: str = user_iter_list_ty(m.imports, t0)
    if ult != "":
        rvu: int = user_iter_to_list(m, f, env, args[0], t0)
        return e_mov(m, f, rvu, rty)
    if classic_iter_elem_ty(m.imports, t0) != "":
        rvc: int = user_class_iter_to_list(m, f, env, args[0], t0)
        return e_mov(m, f, rvc, rty)
    if generator_elem_ty(t0) != "":
        rvg: int = gen_to_list_v(m, f, env, args[0])
        return e_mov(m, f, rvg, rty)
    unsup("tuple(" + t0 + ")")
    return 0

def builtin_misc_ty_ext(m: IrMod, env: Env, n: Node, cnm: str) -> str:
    # Result types for id()/tuple()/hash()/any()/all() (called before fallback).
    # weakref creation takes 1 or 2 args; read and count take 1.
    if cnm in ("_weakref_new", "_weakref_get"):
        return "unknown"
    if cnm == "_weakref_count":
        return IR_INT
    it0: str = intrin_ret_ty(cnm)
    if it0 != "":
        return it0
    if cnm == "id":
        return IR_INT
    if cnm == "tuple":
        return tuple_ctor_ret_ty(m, env, n)
    if cnm in ("any", "all"):
        return IR_BOOL
    if cnm == "hash":
        return IR_INT
    if cnm in ("getattr", "setattr", "hasattr"):
        return dynattr_reflect_builtin_ty(m, env, n, cnm)
    if cnm in ("vars", "__pyadamas$asdict"):
        return vars_ret_ty(m, env, n)
    return ""


def gen_builtin_misc_ext(m: IrMod, f: IrFn, env: Env, n: Node, cnm: str) -> int:
    # Lowering dispatch for id/tuple/hash/any/all (-1 = not handled here).
    if cnm == "_weakref_new":
        return gen_weakref_new(m, f, env, n)
    if cnm == "_weakref_get":
        return gen_weakref_get(m, f, env, n)
    if cnm == "_weakref_count":
        return gen_weakref_count(m, f, env, n)
    if intrin_ret_ty(cnm) != "":
        return gen_intrin_call(m, f, env, n, cnm)
    if cnm == "id":
        return gen_id_call(m, f, env, n)
    if cnm == "tuple":
        return gen_tuple_ctor(m, f, env, n)
    if cnm == "any":
        return gen_anyall_call(m, f, env, n, 1)
    if cnm == "all":
        return gen_anyall_call(m, f, env, n, 0)
    if cnm == "hash":
        return gen_hash_call(m, f, env, n)
    if cnm in ("getattr", "setattr", "hasattr"):
        return gen_dynattr_reflect_builtin(m, f, env, n, cnm)
    if cnm in ("vars", "__pyadamas$asdict"):
        return gen_vars_call(m, f, env, n)
    return -1


# Weakref creation passes payload and shared flags.
# _weakref_new returns an owned side-table heap value typed unknown; register
# it via pa_rc_temp_unknown and mark fresh so container takes can adopt it.
def gen_weakref_new(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 2:
        unsup("_weakref_new() takes one or two arguments")
    tv: int = gen_expr(m, f, env, args[0])
    sv: int = -1
    if len(args) == 2:
        sv = gen_expr(m, f, env, args[1])
    else:
        sv = e_const_int(m, f, 1)
    rv: int = e_call_rt(m, f, "pa_weakref_new", "unknown", [tv, sv])
    rc_temp_push_unknown(m, f, rv)
    fresh_add(f, rv)
    return rv


def gen_weakref_get(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("_weakref_get() takes exactly one argument")
    r: int = gen_expr(m, f, env, args[0])
    return e_call_rt(m, f, "pa_weakref_get", "unknown", [r])


def gen_weakref_count(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("_weakref_count() takes exactly one argument")
    r: int = gen_expr(m, f, env, args[0])
    return e_call_rt(m, f, "pa_weakref_count", IR_INT, [r])


def gen_hash_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # Float hashes separately; kind 0 int/bool, 1 str, -1 dynamic.
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("hash argument count")
    at: str = expr_type(m, env, args[0])
    hash_method: UnaryTarget = unary_target(m.imports, "__hash__", at)
    if hash_method.result == IR_INT:
        return emit_unary_target(m, f, env, args[0], hash_method)
    av: int = gen_expr(m, f, env, args[0])
    if at == IR_FLOAT:
        return e_call_rt(m, f, "pa_hash_f64", IR_INT, [av])
    kind: int = -1
    if at == IR_INT or at == IR_BOOL:
        kind = 0
    elif at == IR_STR:
        kind = 1
    elif at == "big":
        kind = hash_key_kind_of(m, at)
    elif at != "unknown":
        unsup("hash of " + at)
    kk: int = e_const_int(m, f, kind)
    return e_call_rt(m, f, "pa_hash_value", IR_INT, [kk, av])


def anyall_generator(m: IrMod, f: IrFn, env: Env, args: list[Node], gt: str,
                     is_any: int) -> int:
    # Generators iterate lazily so any/all short-circuit without exhausting them.
    et: str = generator_elem_ty(gt)
    if et == "":
        et = "unknown"
    it: int = gen_expr(m, f, env, args[0])
    src: int = fn_slot_new(f, gt)
    store_gen_slot(m, f, src, it, gt)
    result: int = fn_slot_new(f, IR_BOOL)
    init: int = 0
    if is_any == 0:
        init = 1
    e_store_slot(m, f, result, e_const_bool(m, f, init))
    ok: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, ok, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "anyall.gen.next")
    body: int = fn_new_block(f, "anyall.gen.body")
    stop: int = fn_new_block(f, "anyall.gen.stop")
    end: int = fn_new_block(f, "anyall.gen.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    ev: int = e_call_rt(m, f, "pa_gen_next_opt", "unknown",
                        [e_load_slot(m, f, src, gt), e_slot_addr(m, f, ok)])
    if et != "unknown":
        ev = e_mov(m, f, ev, et)
    if is_heap(m.imports, et) == 1:
        rc_temp_push_borrowed(m, f, ev)
    elif is_dyn_ty(et):
        rc_temp_push_unknown(m, f, ev)
    e_branch(m, f, e_load_slot(m, f, ok, IR_INT), body, end)
    fn_switch(f, body)
    # Unknown elements may be boxed bool singletons (non-null False box), so
    # test dynamic truthiness before short-circuiting.
    tv: int = ev
    if is_dyn_ty(et):
        tv = e_call_rt(m, f, "pa_truth_unknown", IR_BOOL, [ev])
    if is_any == 1:
        e_branch(m, f, tv, stop, cond)
    else:
        e_branch(m, f, tv, cond, stop)
    fn_switch(f, stop)
    e_store_slot(m, f, result, e_const_bool(m, f, is_any))
    e_jump(m, f, end)
    fn_switch(f, end)
    return e_load_slot(m, f, result, IR_BOOL)


def gen_anyall_call(m: IrMod, f: IrFn, env: Env, n: Node, is_any: int) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("any/all argument count")
    seq_ty: str = agg_seq_ty(m, env, args[0])
    elem_ty: str = seq_elem_ty_l(m.imports, seq_ty)
    conv: int = -1
    if seq_ty == "bytes":
        sv0: int = gen_expr(m, f, env, args[0])
        conv = e_call_rt(m, f, "pa_bytes_to_list", "list[int]", [sv0])
        rc_temp_push(m, f, conv)
        seq_ty = "list[int]"
        elem_ty = IR_INT
    elif seq_ty == IR_STR:
        sv1: int = gen_expr(m, f, env, args[0])
        conv = e_call_rt(m, f, "pa_str_to_list", "list[str]", [sv1])
        rc_temp_push(m, f, conv)
        seq_ty = "list[str]"
        elem_ty = IR_STR
    if generator_elem_ty(seq_ty) != "":
        # Preserve short-circuit semantics for generators.
        return anyall_generator(m, f, env, args, seq_ty, is_any)
    if ty_is_range_ty(seq_ty):
        rfn: str = "pa_range_any" if is_any == 1 else "pa_range_all"
        return e_call_rt(m, f, rfn, IR_BOOL, [gen_expr(m, f, env, args[0])])
    seq: int = -1
    if conv >= 0:
        seq = conv
    else:
        seq = gen_agg_seq(m, f, env, args[0])
    seq_slot: int = fn_slot_new(f, seq_ty)
    # Take fresh heap value into the temp slot to prevent watermark leftover
    # double-frees at function exit.
    store_tmp_slot(m, f, seq_slot, seq, seq_ty)
    nv: int = e_len(m, f, seq)
    n_slot: int = fn_slot_new(f, IR_INT)
    store_tmp_slot(m, f, n_slot, nv, IR_INT)
    idx_slot: int = fn_slot_new(f, IR_INT)
    store_tmp_slot(m, f, idx_slot, e_const_int(m, f, 0), IR_INT)
    result: int = fn_slot_new(f, IR_BOOL)
    init: int = 0
    if is_any == 0:
        init = 1
    e_store_slot(m, f, result, e_const_bool(m, f, init))
    cond: int = fn_new_block(f, "anyall.cond")
    body: int = fn_new_block(f, "anyall.body")
    incr: int = fn_new_block(f, "anyall.incr")
    stop: int = fn_new_block(f, "anyall.stop")
    end: int = fn_new_block(f, "anyall.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    cv: int = e_load_slot(m, f, idx_slot, IR_INT)
    nvv: int = e_load_slot(m, f, n_slot, IR_INT)
    cc: int = e_cmp(m, f, "lt", cv, nvv)
    e_branch(m, f, cc, body, end)
    fn_switch(f, body)
    sv: int = e_load_slot(m, f, seq_slot, seq_ty)
    iv: int = e_load_slot(m, f, idx_slot, IR_INT)
    ev: int = -1
    if ty_is_dict_ty(seq_ty) or ty_is_set_ty(seq_ty):
        ev = e_call_rt(m, f, "pa_dict_key_at", elem_ty, [sv, iv])
    else:
        ev = e_index_get(m, f, sv, iv, elem_ty)
    if is_any == 1:
        if is_dyn_ty(elem_ty):
            tv2: int = e_call_rt(m, f, "pa_truth_unknown", IR_BOOL, [ev])
            e_branch(m, f, tv2, stop, incr)
        else:
            e_branch(m, f, ev, stop, incr)
    else:
        if is_dyn_ty(elem_ty):
            tv3: int = e_call_rt(m, f, "pa_truth_unknown", IR_BOOL, [ev])
            e_branch(m, f, tv3, incr, stop)
        else:
            e_branch(m, f, ev, incr, stop)
    fn_switch(f, stop)
    e_store_slot(m, f, result, e_const_bool(m, f, is_any))
    e_jump(m, f, end)
    fn_switch(f, incr)
    iv2: int = e_load_slot(m, f, idx_slot, IR_INT)
    one: int = e_const_int(m, f, 1)
    nv2: int = e_bin(m, f, "add", iv2, one)
    e_store_slot(m, f, idx_slot, nv2)
    e_jump(m, f, cond)
    fn_switch(f, end)
    return e_load_slot(m, f, result, IR_BOOL)
def big_abs_call(m: IrMod, f: IrFn, av: int) -> int:
    # Big-int abs returns a fresh heap value pushed onto the temp stack.
    rv: int = e_call_rt(m, f, "pa_big_abs", "big", [av])
    rc_temp_push(m, f, rv)
    return rv


def gen_static_dir(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if call_has_keywords(n) == 1 or len(args) > 1:
        unsup("dir arguments")
    names: list[str] = []
    if not args:
        domain: list[str] = f.slot_names
        if f.idx == 0:
            domain = m.globals_n
        for key in domain:
            if key != "" and key.find("$") < 0 and idx_in_list(key, names) < 0:
                names.append(key)
    else:
        ci: int = cls_find(m.imports, expr_type(m, env, args[0]))
        if ci < 0 or not cls_sealed(m.imports, m.imports.registry.items[ci]) or cls_lk_find(m.imports.registry.items[ci], "__dir__") >= 0:
            unsup("dir needs a closed class")
        gen_expr(m, f, env, args[0])
        for field in m.imports.registry.items[ci].fields:
            names.append(field)
        for method in m.imports.registry.items[ci].methods:
            if idx_in_list(method, names) < 0:
                names.append(method)
    vals: list[int] = []
    for value in sorted(names):
        vals.append(e_const_str(m, f, intern_str(m, value)))
    result: int = e_list_new(m, f, vals, "list[str]")
    rc_temp_push(m, f, result)
    return result


def minmax_big_cmp(m: IrMod, f: IrFn, is_min: int, ev: int, cur: int) -> int:
    # Big comparison uses pa_big_cmp(cand, cur) compared against 0.
    cv: int = e_call_rt(m, f, "pa_big_cmp", IR_INT, [ev, cur])
    z: int = e_const_int(m, f, 0)
    if is_min == 1:
        return e_cmp(m, f, "lt", cv, z)
    return e_cmp(m, f, "gt", cv, z)
def minmax_multi_ret_ty(m: IrMod, env: Env, n: Node) -> str:
    # Multi-arg min/max joins types; big absorbs other numeric domains.
    args: list[Node] = maybe_grp(n, "args:")
    acc: str = ""
    i: int = 0
    while i < len(args):
        at: str = expr_type(m, env, args[i])
        if at == IR_BOOL:
            at = IR_INT
        if at == "unknown" or acc == "unknown":
            acc = "unknown"
            i += 1
            continue
        if at != IR_INT and at != IR_FLOAT and at != IR_STR and at != "big" and not is_fixed_wide_ty(at):
            unsup("min/max argument type " + at)
        if acc == "":
            acc = at
        elif acc == "big" or at == "big":
            acc = "big"
        elif acc == at:
            pass
        elif acc == IR_INT and at == IR_FLOAT:
            acc = IR_FLOAT
        elif acc == IR_FLOAT and at == IR_INT:
            pass
        else:
            unsup("min/max argument type mix")
        i += 1
    return acc
def format_one_arg(m: IrMod, f: IrFn, env: Env, arg: Node) -> int:
    # Without a format spec, convert big int directly to string.
    at: str = expr_type(m, env, arg)
    if at != "big":
        unsup("format() with one argument on " + at)
    av: int = gen_expr(m, f, env, arg)
    rv: int = e_call_rt(m, f, "pa_big_str", IR_STR, [av])
    rc_temp_push(m, f, rv)
    return rv
# Internal __pa_* stdlib intrinsics lowered as runtime calls with plain ABI
# (heap returns pushed onto the temp stack as borrowed).
def intrin_ret_ty(cnm: str) -> str:
    if cnm == "__pa_any_items":
        return "list[unknown]"
    if cnm in ("__pa_b64encode", "__pa_b64decode", "__pa_sha256"):
        return "bytes"
    if cnm in ("__pa_sha256_hex", "__pa_capwords"):
        return IR_STR
    if cnm == "__pa_exc_is_a":
        return IR_BOOL
    if cnm == "__pa_close":
        return IR_NONE
    if cnm == "__pa_tb_frames":
        return "list[tuple[" + IR_STR + ", " + IR_INT + ", " + IR_STR + "]]"
    # Low-level weakref primitives (_weakref_new/get -> unknown, count -> int).
    if cnm in ("_weakref_new", "_weakref_get"):
        return "unknown"
    if cnm == "_weakref_count":
        return IR_INT
    return ""

def gen_intrin_call(m: IrMod, f: IrFn, env: Env, n: Node, cnm: str) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if cnm == "__pa_any_items":
        if len(args) != 1:
            unsup("__pa_any_items() takes exactly one argument")
        a0: int = gen_expr(m, f, env, args[0])
        r0: int = e_call_rt(m, f, "pa_any_dict_items", "list[unknown]",
                           [a0, e_const_int(m, f, 0)])
        rc_temp_push_borrowed(m, f, r0)
        return r0
    if cnm == "__pa_b64encode":
        if len(args) != 2:
            unsup("__pa_b64encode() takes exactly two arguments")
        b0: int = gen_expr(m, f, env, args[0])
        b1: int = coerce(m, f, gen_expr(m, f, env, args[1]),
                        expr_type(m, env, args[1]), IR_INT)
        rb: int = e_call_rt(m, f, "pa_b64encode", "bytes", [b0, b1])
        rc_temp_push_borrowed(m, f, rb)
        return rb
    if cnm == "__pa_b64decode":
        if len(args) != 1:
            unsup("__pa_b64decode() takes exactly one argument")
        c0: int = gen_expr(m, f, env, args[0])
        rc: int = e_call_rt(m, f, "pa_b64decode", "bytes", [c0])
        rc_temp_push_borrowed(m, f, rc)
        return rc
    if cnm in ("__pa_sha256", "__pa_sha256_hex"):
        if len(args) != 1:
            unsup(cnm + "() takes exactly one argument")
        d0: int = gen_expr(m, f, env, args[0])
        rd: int = -1
        if cnm == "__pa_sha256":
            rd = e_call_rt(m, f, "pa_sha256_digest", "bytes", [d0])
        else:
            rd = e_call_rt(m, f, "pa_sha256_hex", IR_STR, [d0])
        rc_temp_push_borrowed(m, f, rd)
        return rd
    if cnm == "__pa_capwords":
        if len(args) != 1:
            unsup("__pa_capwords() takes exactly one argument")
        e0: int = gen_expr(m, f, env, args[0])
        re0: int = e_call_rt(m, f, "pa_str_capwords", IR_STR, [e0])
        rc_temp_push_borrowed(m, f, re0)
        return re0
    if cnm == "__pa_tb_frames":
        if len(args) != 1:
            unsup("__pa_tb_frames() takes exactly one argument")
        t0: int = gen_expr(m, f, env, args[0])
        rt0: int = e_call_rt(m, f, "pa_tb_frames", intrin_ret_ty(cnm), [t0])
        rc_temp_push_borrowed(m, f, rt0)
        return rt0
    if cnm == "__pa_exc_is_a":
        if len(args) != 2:
            unsup("__pa_exc_is_a() takes exactly two arguments")
        x0: int = gen_expr(m, f, env, args[0])
        x1: int = gen_expr(m, f, env, args[1])
        return e_call_rt(m, f, "pa_exc_class_is_a", IR_BOOL, [x0, x1])
    if cnm == "__pa_close":
        if len(args) != 1:
            unsup("__pa_close() takes exactly one argument")
        o0: int = gen_expr(m, f, env, args[0])
        mn: int = e_const_str(m, f, intern_str(m, "close"))
        e_call_rt_void(m, f, "pa_method_call0", [o0, mn])
        return e_const_none(m, f)
    if cnm == "_weakref_new":
        if len(args) < 1 or len(args) > 2:
            unsup("_weakref_new() takes one or two arguments")
        a0w: int = gen_expr(m, f, env, args[0])
        sh: int = e_const_int(m, f, 1)
        if len(args) == 2:
            sh = gen_expr(m, f, env, args[1])
            sh = coerce(m, f, sh, expr_type(m, env, args[1]), IR_INT)
        rn: int = e_call_rt(m, f, "pa_weakref_new", "unknown", [a0w, sh])
        rc_temp_push_unknown(m, f, rn)
        fresh_add(f, rn)
        return rn
    if cnm in ("_weakref_get", "_weakref_count"):
        if len(args) != 1:
            unsup(cnm + "() takes exactly one argument")
        r0: int = gen_expr(m, f, env, args[0])
        if cnm == "_weakref_count":
            return e_call_rt(m, f, "pa_weakref_count", IR_INT, [r0])
        return e_call_rt(m, f, "pa_weakref_get", "unknown", [r0])
    unsup("intrinsic " + cnm)
    return 0


# Literal attr name on a local static field; dicts/class attrs/hooks dispatch.
def reflect_attr_lit(n: Node) -> str:
    # Decoded attr name when arg 2 is a str literal, else "" (runtime chain).
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 2:
        return ""
    if args[1].kind != "LEAF" or args[1].head[0:9] != "Constant(":
        return ""
    raw: str = const_inner(args[1].head)
    if len(raw) < 2 or raw[0] != chr(34) or raw[len(raw) - 1] != chr(34):
        return ""
    return decode_str_inner(raw[1:len(raw) - 1])


def reflect_name_const(m: IrMod, f: IrFn, name: str) -> int:
    return e_const_str(m, f, intern_str(m, name))


def reflect_receiver(m: IrMod, env: Env, n: Node, cnm: str) -> int:
    # Validate arg count/kwargs; return unwrapped receiver class index or -1.
    args: list[Node] = maybe_grp(n, "args:")
    lo: int = 3 if cnm == "setattr" else 2
    hi: int = 3 if cnm == "getattr" else lo
    if len(args) < lo or len(args) > hi:
        unsup(cnm + "() argument count")
    if call_has_keywords(n) == 1:
        unsup(cnm + " keyword arguments")
    return cls_find(m.imports, ty_opt_strip(expr_type(m, env, args[0])))


def reflect_field(m: IrMod, env: Env, n: Node, cnm: str) -> list[int]:
    # Returns [cls_idx, field_idx, non_field_bit]; field_idx == -1 means dynamic
    # path (non-literal name or missing static field). Static hits stay closed-layout.
    ci: int = reflect_receiver(m, env, n, cnm)
    name: str = reflect_attr_lit(n)
    fi: int = -1
    mem: int = 0
    if ci >= 0 and name != "":
        cl: Cls = m.imports.registry.items[ci]
        if prop_getter_idx(cl, name) >= 0:
            return [ci, -1, 2]
        fi2: int = cls_field_find(cl, name)
        if fi2 >= 0:
            if not cls_sealed(m.imports, cl) or len(cl.bases) > 1 or cl.is_exc == 1:
                unsup(cnm + " requires a closed class layout")
            fi = fi2
        elif cls_lk_find(cl, name) >= 0 or cls_cattr_owner(m.imports, cl, name) >= 0:
            # Methods/properties/class attrs: hasattr is True; getattr/setattr fail closed.
            mem = 1
            if cnm != "hasattr":
                unsup(cnm + " on a non-field class member")
    return [ci, fi, mem]


def pymodcls_reflect_ty(imports_ctx: PyImportContext, ci: int, n: Node, cnm: str) -> str:
    # Static type of getattr/setattr/hasattr on dynamic-attr module classes.
    name: str = reflect_attr_lit(n)
    if cnm == "hasattr":
        return IR_BOOL
    if cnm == "setattr":
        return IR_NONE
    if name != "":
        ft: str = pymodcls_field_ty(imports_ctx, ci, name)
        if ft != "":
            return ft
        prow: int = pymodcls_method_row(imports_ctx, ci, name)
        if prow >= 0 and imports_ctx.methods[prow].kind == 3:
            if imports_ctx.methods[prow].signature.ret == "":
                unsup("module class property " + imports_ctx.layouts[ci].name + "." + name +
                      " return type not annotated")
            return imports_ctx.methods[prow].signature.ret
    return "unknown"


def pymodcls_reflect_gen(m: IrMod, f: IrFn, env: Env, n: Node, cnm: str,
                         ci: int) -> int:
    # Module-class reflection: static hits use layout; everything else uses
    # runtime AttrGet/AttrSet/AttrHas and the dynamic attr chain.
    args: list[Node] = grp(n, "args:")
    name: str = reflect_attr_lit(n)
    if name != "":
        ft: str = pymodcls_field_ty(m.imports, ci, name)
        prow: int = pymodcls_method_row(m.imports, ci, name)
        if cnm == "hasattr":
            obj0: int = gen_expr(m, f, env, args[0])
            if ft != "" or prow >= 0:
                return e_const_bool(m, f, 1)
            return e_call_rt(m, f, "pa_attr_has", IR_BOOL,
                             [obj0, reflect_name_const(m, f, name)])
        if cnm == "setattr":
            obj1: int = gen_expr(m, f, env, args[0])
            if ft != "":
                off1: int = pymodcls_field_off(m.imports, ci, name)
                vty1: str = expr_type(m, env, args[2])
                v1: int = coerce(m, f, gen_expr(m, f, env, args[2]), vty1, ft)
                store_field(m, f, ft, obj1, off1, v1, ft)
                return e_const_none(m, f)
            if prow >= 0:
                unsup("setattr() on a module class method")
            vty2: str = expr_type(m, env, args[2])
            bv2: int = coerce(m, f, gen_expr(m, f, env, args[2]), vty2, "unknown")
            e_call_rt_void(m, f, "pa_attr_set",
                           [obj1, reflect_name_const(m, f, name), bv2])
            return e_const_none(m, f)
        obj2: int = gen_expr(m, f, env, args[0])
        if ft != "":
            off2: int = pymodcls_field_off(m.imports, ci, name)
            return e_field_get(m, f, obj2, off2, ft)
        if prow >= 0:
            unsup("getattr() of module class method must be called with ()")
        dfl: int = e_const_int(m, f, 0)
        if len(args) == 3:
            dfl = gen_expr(m, f, env, args[2])
        return e_call_rt(m, f, "pa_attr_get", "unknown",
                         [obj2, reflect_name_const(m, f, name), dfl])
    obj3: int = gen_expr(m, f, env, args[0])
    nm: int = gen_expr(m, f, env, args[1])
    if cnm == "hasattr":
        return e_call_rt(m, f, "pa_dyn_has_attr", IR_BOOL, [obj3, nm])
    if cnm == "setattr":
        vty3: str = expr_type(m, env, args[2])
        bv3: int = coerce(m, f, gen_expr(m, f, env, args[2]), vty3, "unknown")
        e_call_rt_void(m, f, "pa_attr_set", [obj3, nm, bv3])
        return e_const_none(m, f)
    if len(args) != 3:
        gv1: int = e_call_rt(m, f, "pa_dyn_get_attr_need", "unknown", [obj3, nm])
        rc_temp_push_unknown(m, f, gv1)
        return gv1
    dfl3: int = gen_expr(m, f, env, args[2])
    gv2: int = e_call_rt(m, f, "pa_dyn_get_attr_or", "unknown", [obj3, nm, dfl3])
    rc_temp_push_unknown(m, f, gv2)
    return gv2


def pymodcls_vars_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # Dynamic-attr module-class vars(): copy static fields in layout order, then
    # merge runtime dict (pa_attr_dict_view is borrowed; NULL skipped).
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("vars() takes exactly one argument")
    pci: int = pymodcls_by_ty(m.imports, ty_opt_strip(expr_type(m, env, args[0])))
    if pci < 0 or m.imports.layouts[pci].dynamic == 0:
        unsup("vars() argument must be a class instance")
    chain: list[int] = pymodcls_chain(m.imports, pci)
    ii: int = 0
    while ii < len(chain):
            ii += 1
    ty: str = "dict[str, unknown]"
    d: int = e_call_rt(m, f, "pa_dict_new", ty,
                       [e_const_int(m, f, 1), e_const_int(m, f, 1),
                        e_const_int(m, f, 2), e_const_int(m, f, -1),
                        e_const_int(m, f, -1)])
    rc_temp_push(m, f, d)
    obj: int = gen_expr(m, f, env, args[0])
    ci2: int = 0
    while ci2 < len(chain):
        cc: int = chain[ci2]
        fi: int = 0
        while fi < len(m.imports.layouts[cc].fields):
            off: int = 8 * (1 + m.imports.layouts[cc].field_base + fi)
            fv: int = e_field_get(m, f, obj, off, m.imports.layouts[cc].fields[fi].ty)
            vu: int = e_mov(m, f, fv, "unknown")
            rc_inc_unknown(m, f, vu)
            e_call_rt_void(m, f, "pa_dict_set",
                           [d, reflect_name_const(m, f, m.imports.layouts[cc].fields[fi].name), vu])
            fi += 1
        ci2 += 1
    ad: int = e_call_rt(m, f, "pa_attr_dict_view", ty, [obj])
    nz: int = e_cmp(m, f, "ne", ad, e_const_int(m, f, 0))
    merge: int = fn_new_block(f, "vars.dyn")
    end: int = fn_new_block(f, "vars.dyn.end")
    e_branch(m, f, nz, merge, end)
    fn_switch(f, merge)
    e_call_rt_void(m, f, "pa_dict_update", [d, ad])
    e_jump(m, f, end)
    fn_switch(f, end)
    return d


def dynattr_reflect_builtin_ty(m: IrMod, env: Env, n: Node, cnm: str) -> str:
    pos: list[int] = reflect_field(m, env, n, cnm)
    args: list[Node] = maybe_grp(n, "args:")
    pci: int = pymodcls_by_ty(m.imports, ty_opt_strip(expr_type(m, env, args[0])))
    if pci >= 0:
        if m.imports.layouts[pci].dynamic != 1 and cnm == "setattr":
            unsup(cnm + "() on a non-dynamic module class")
        return pymodcls_reflect_ty(m.imports, pci, n, cnm)
    if cnm == "hasattr":
        return IR_BOOL
    if cnm == "setattr":
        return IR_NONE
    if pos[2] == 2:
        cl: Cls = m.imports.registry.items[pos[0]]
        attr: str = reflect_attr_lit(n)
        owner: int = cl.prop_getter_owners.get(attr, cl.cid)
        return m.imports.registry.items[owner].method_rets[prop_getter_idx(cl, attr)]
    if pos[1] >= 0:
        return m.imports.registry.items[pos[0]].field_tys[pos[1]]
    if pos[0] < 0:
        rt0: str = expr_type(m, env, args[0])
        if rt0 == "unknown" or ty_union_domain(rt0) == 1:
            return "unknown" if cnm == "getattr" else (IR_BOOL if cnm == "hasattr" else IR_NONE)
        unsup(cnm + "() is only supported on class instances")
    # Dynamic reflection results land as t_unknown.
    return "unknown"


def reflect_scalar_has(ty: str, name: str) -> int:
    # Same closed member sets as TypeChecker::has_method. Unknown receivers
    # and dynamic attribute names are handled by the normal reflection path.
    if name == "":
        return -1
    if ty != IR_STR and ty != IR_INT and ty != IR_BOOL and ty != IR_FLOAT:
        return -1
    nums: list[str] = [
        "bit_length", "to_bytes", "from_bytes", "as_integer_ratio", "conjugate", "hex",
        "fromhex", "is_integer", "numerator", "denominator", "real", "imag",
    ]
    text: list[str] = [
        "upper", "lower", "strip", "lstrip", "rstrip", "split",
        "rsplit", "join", "replace", "find", "rfind", "startswith",
        "endswith", "format", "isdigit", "isalpha", "isspace", "isupper",
        "islower", "title", "capitalize", "count", "index", "zfill",
        "ljust", "rjust", "center", "encode", "removeprefix", "removesuffix",
        "splitlines", "casefold", "swapcase", "partition", "rpartition", "isnumeric",
        "isalnum", "isdecimal", "isidentifier", "isprintable", "istitle", "expandtabs",
        "translate", "maketrans", "format_map", "isascii",
    ]
    if ty == IR_STR:
        return 1 if idx_in_list(name, text) >= 0 else 0
    return 1 if idx_in_list(name, nums) >= 0 else 0


def gen_dynattr_reflect_builtin(m: IrMod, f: IrFn, env: Env, n: Node, cnm: str) -> int:
    pos: list[int] = reflect_field(m, env, n, cnm)
    args: list[Node] = grp(n, "args:")
    fi: int = pos[1]
    name: str = reflect_attr_lit(n)
    pci: int = pymodcls_by_ty(m.imports, ty_opt_strip(expr_type(m, env, args[0])))
    if pci >= 0:
        if m.imports.layouts[pci].dynamic != 1 and cnm == "setattr":
            unsup(cnm + "() on a non-dynamic module class")
        return pymodcls_reflect_gen(m, f, env, n, cnm, pci)
    if pos[2] == 2:
        cl: Cls = m.imports.registry.items[pos[0]]
        if cnm == "hasattr":
            gen_expr(m, f, env, args[0])
            return e_const_bool(m, f, 1)
        if cnm == "getattr" and len(args) == 2:
            return call_prop_getter(m, f, env, args[0], cl, name)
        if cnm != "setattr":
            unsup("property getattr with default")
        objp: int = gen_expr(m, f, env, args[0])
        valp: int = gen_expr(m, f, env, args[2])
        prop_store_value(m, f, objp, valp, expr_type(m, env, args[2]), cl, name)
        return e_const_none(m, f)
    if fi >= 0:
        # Static fields use field.get/field.set without enabling dynamic metadata.
        obj0: int = gen_expr(m, f, env, args[0])
        if cnm == "hasattr":
            return e_const_bool(m, f, 1)
        # Preserve default-argument side effects even on a static field hit.
        value0: int = -1
        if len(args) == 3:
            value0 = gen_expr(m, f, env, args[2])
        ty0: str = m.imports.registry.items[pos[0]].field_tys[fi]
        if cnm == "setattr":
            src0: str = expr_type(m, env, args[2])
            if src0 != ty0 and not (src0 == IR_INT and ty0 == IR_FLOAT):
                unsup("setattr field type mismatch: " + src0 + " vs " + ty0)
            value0 = coerce(m, f, value0, src0, ty0)
            store_field(m, f, ty0, obj0, 8 * (1 + fi), value0, ty0)
            return e_const_none(m, f)
        return e_field_get(m, f, obj0, 8 * (1 + fi), ty0)
    if pos[0] < 0:
        rt0: str = expr_type(m, env, args[0])
        if rt0 == "unknown" or ty_union_domain(rt0) == 1:
            return gen_dynattr_reflect_unknown(m, f, env, n, cnm)
        if cnm == "hasattr":
            ans: int = reflect_scalar_has(expr_type(m, env, args[0]), name)
            if ans >= 0:
                gen_expr(m, f, env, args[0])
                return e_const_bool(m, f, ans)
        unsup(cnm + "() is only supported on class instances")
    if pos[2] == 1:
        # hasattr hit on method/property/class attr keeps receiver side effects -> True.
        gen_expr(m, f, env, args[0])
        return e_const_bool(m, f, 1)
    # Dynamic attr chain requires module-level field-type and method-kind metadata.
    dyn_meta_enable(m.imports, pos[0], 1)
    obj: int = gen_expr(m, f, env, args[0])
    if cnm == "hasattr":
        if name == "":
            nmh: int = gen_expr(m, f, env, args[1])
            return e_call_rt(m, f, "pa_dyn_has_attr", IR_BOOL, [obj, nmh])
        return e_call_rt(m, f, "pa_attr_has", IR_BOOL,
                         [obj, reflect_name_const(m, f, name)])
    if cnm == "setattr":
        nms: int = -1
        if name == "":
            nms = gen_expr(m, f, env, args[1])
        else:
            nms = reflect_name_const(m, f, name)
        vsrc: str = expr_type(m, env, args[2])
        vv: int = coerce(m, f, gen_expr(m, f, env, args[2]), vsrc, "unknown")
        e_call_rt_void(m, f, "pa_attr_set", [obj, nms, vv])
        return e_const_none(m, f)
    if name == "":
        nmg: int = gen_expr(m, f, env, args[1])
        if len(args) == 2:
            gv: int = e_call_rt(m, f, "pa_dyn_get_attr_need", "unknown", [obj, nmg])
            rc_temp_push_unknown(m, f, gv)
            return gv
        dfg: int = gen_expr(m, f, env, args[2])
        gv2: int = e_call_rt(m, f, "pa_dyn_get_attr_or", "unknown", [obj, nmg, dfg])
        rc_temp_push_unknown(m, f, gv2)
        return gv2
    dfl: int = -1
    if len(args) == 3:
        dfl = gen_expr(m, f, env, args[2])
    else:
        dfl = e_const_int(m, f, 0)
    return e_call_rt(m, f, "pa_attr_get", "unknown",
                     [obj, reflect_name_const(m, f, name), dfl])


def dyn_needs_dict(scope_ctx: PyImportContext, ci: int) -> int:
    # Check the class's own needs_dict flag, not the base chain.
    if ci < 0:
        return 0
    return scope_ctx.registry.items[ci].needs_dict


def dynattr_hook_vcall(m: IrMod, f: IrFn, env: Env, n: Node, ci: int, slot: int,
                       dunder: str, attr: str) -> int:
    # VCall obj.<dunder>(name); heap results pushed to temp (unknown -> RcTempUnknown).
    rt: str = cls_lk_ret(m.imports.registry.items[ci], dunder)
    if rt == "":
        rt = "unknown"
    obj: int = gen_expr(m, f, env, n.kids[0])
    nmc: int = reflect_name_const(m, f, attr)
    v: int = e_vcall(m, f, slot, rt, [obj, nmc])
    rc_method_result(m, f, v, rt)
    return v


def gen_dynattr_class_get(m: IrMod, f: IrFn, env: Env, n: Node, ci: int, attr: str) -> int:
    # Missing static attr: __getattribute__ overrides all reads; __getattr__
    # checks instance dict first when needs_dict is set. Returns -1 if no hook.
    cl: Cls = m.imports.registry.items[ci]
    ga: int = cls_lk_slot(cl, "__getattribute__")
    if ga >= 0:
        return dynattr_hook_vcall(m, f, env, n, ci, ga, "__getattribute__", attr)
    s: int = cls_lk_slot(cl, "__getattr__")
    if s < 0:
        return -1
    if dyn_needs_dict(m.imports, ci) == 0:
        return dynattr_hook_vcall(m, f, env, n, ci, s, "__getattr__", attr)
    rt: str = cls_lk_ret(cl, "__getattr__")
    if rt == IR_FLOAT:
        unsup("float-returning __getattr__ dynamic read")
    if rt == "":
        rt = "unknown"
    obj: int = gen_expr(m, f, env, n.kids[0])
    nmc: int = reflect_name_const(m, f, attr)
    sl: int = e_const_int(m, f, s)
    v: int = e_call_rt(m, f, "pa_dyn_attr_get", rt, [obj, nmc, sl])
    if rt == "unknown":
        rc_temp_push_unknown(m, f, v)
    return v


def gen_dynattr_getattribute(m: IrMod, f: IrFn, env: Env, n: Node, ci: int, attr: str) -> int:
    # __getattribute__ takes priority over static fields, class attrs, and methods.
    if ci < 0:
        return -1
    ga: int = cls_lk_slot(m.imports.registry.items[ci], "__getattribute__")
    if ga < 0:
        return -1
    return dynattr_hook_vcall(m, f, env, n, ci, ga, "__getattribute__", attr)


def gen_attr_dyn_get(m: IrMod, f: IrFn, env: Env, n: Node, ci: int, attr: str) -> int:
    # Missing static attr without hook reads runtime dict (borrowed unknown, default 0).
    dyn_meta_enable(m.imports, ci, 1)
    obj: int = gen_expr(m, f, env, n.kids[0])
    return e_call_rt(m, f, "pa_attr_get", "unknown",
                     [obj, reflect_name_const(m, f, attr), e_const_int(m, f, 0)])


def gen_attr_dyn_store(m: IrMod, f: IrFn, env: Env, tg: Node, v: int, vty: str,
                       ci: int, attr: str) -> None:
    # Missing static attr write goes to runtime dict (box float; dict retains).
    dyn_meta_enable(m.imports, ci, 1)
    obj: int = gen_expr(m, f, env, tg.kids[0])
    bv: int = coerce(m, f, v, vty, "unknown")
    e_call_rt_void(m, f, "pa_attr_set", [obj, reflect_name_const(m, f, attr), bv])


def gen_dynattr_unknown_get(m: IrMod, f: IrFn, env: Env, n: Node, attr: str) -> int:
    # Unknown/union attr read returns an owned ref (pushed to temp stack) and
    # requires module-level dynamic field-type metadata.
    dyn_meta_enable(m.imports, -1, 0)
    obj: int = gen_expr(m, f, env, n.kids[0])
    v: int = e_call_rt(m, f, "pa_dyn_get_attr", "unknown",
                       [obj, reflect_name_const(m, f, attr)])
    rc_temp_push_unknown(m, f, v)
    return v


def gen_dynattr_unknown_store(m: IrMod, f: IrFn, env: Env, tg: Node, v: int,
                              vty: str, attr: str) -> None:
    # Unknown/union attr write uses runtime inc/dec/barrier; box float first.
    dyn_meta_enable(m.imports, -1, 1 if m.policy.dynamic_values else 0)
    obj: int = gen_expr(m, f, env, tg.kids[0])
    bv: int = coerce(m, f, v, vty, "unknown")
    e_call_rt_void(m, f, "pa_dyn_set_attr", [obj, reflect_name_const(m, f, attr), bv])


def vars_ret_ty(m: IrMod, env: Env, n: Node) -> str:
    # Returns dict[str, unknown] since field types are heterogeneous.
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("vars() takes exactly one argument")
    tyv: str = ty_opt_strip(expr_type(m, env, args[0]))
    if cls_find(m.imports, tyv) < 0:
        pvi: int = pymodcls_by_ty(m.imports, tyv)
        if pvi < 0 or m.imports.layouts[pvi].dynamic == 0:
            unsup("vars() argument must be a class instance")
    return "dict[str, unknown]"


def gen_vars_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # Build dict before evaluating receiver; retype/retain each field in layout
    # order, then merge runtime dict if enabled (borrowed view; NULL skipped).
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("vars() takes exactly one argument")
    ci: int = cls_find(m.imports, ty_opt_strip(expr_type(m, env, args[0])))
    if ci < 0:
        return pymodcls_vars_call(m, f, env, n)
    cl: Cls = m.imports.registry.items[ci]
    if grp(n, "func:")[0].head == "Name(__pyadamas$asdict)":
        if cl.name not in m.semantic.dataclasses:
            unsup("asdict requires a dataclass instance")
    ty: str = "dict[str, unknown]"
    d: int = e_call_rt(m, f, "pa_dict_new", ty,
                       [e_const_int(m, f, 1), e_const_int(m, f, 1),
                        e_const_int(m, f, 2), e_const_int(m, f, -1),
                        e_const_int(m, f, -1)])
    rc_temp_push(m, f, d)
    obj: int = gen_expr(m, f, env, args[0])
    fi: int = 0
    while fi < len(cl.fields):
        fv: int = e_field_get(m, f, obj, 8 * (1 + fi), cl.field_tys[fi])
        vu: int = e_mov(m, f, fv, "unknown")
        rc_inc_unknown(m, f, vu)
        e_call_rt_void(m, f, "pa_dict_set",
                       [d, reflect_name_const(m, f, cl.fields[fi]), vu])
        fi += 1
    dyn: bool = False
    if cl.needs_dict == 1:
        dyn = True
    else:
        bi: int = 0
        while bi < len(cl.mro):
            if m.imports.registry.items[cl.mro[bi]].needs_dict == 1:
                dyn = True
            bi += 1
    if dyn:
        ad: int = e_call_rt(m, f, "pa_attr_dict_view", ty, [obj])
        nz: int = e_cmp(m, f, "ne", ad, e_const_int(m, f, 0))
        merge: int = fn_new_block(f, "vars.dyn")
        end: int = fn_new_block(f, "vars.dyn.end")
        e_branch(m, f, nz, merge, end)
        fn_switch(f, merge)
        e_call_rt_void(m, f, "pa_dict_update", [d, ad])
        e_jump(m, f, end)
        fn_switch(f, end)
    return d
