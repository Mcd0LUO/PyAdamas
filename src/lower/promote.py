# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# Container element-domain promotion (bad_elem / promote_container).
# Rebuilds containers element-by-element across numeric domains (e.g.
# list[int] -> list[float]) so int bits are never misread as doubles.
# Reading int bits as double would silently misread values (e.g. 5e-324); emit a copy loop instead.
def bad_elem1(from_ty: str, to_ty: str) -> int:
    # Returns nonzero when element domains differ (float/big).
    if from_ty == "" or to_ty == "" or from_ty == "unknown" or to_ty == "unknown":
        return 0
    if (from_ty == IR_FLOAT) != (to_ty == IR_FLOAT):
        return 1
    if (from_ty == "big") != (to_ty == "big"):
        return 1
    return 0

def bad_elem_container(scope_ctx: PyImportContext, from_ty: str, to_ty: str) -> int:
    # Returns 1 when two same-kind containers have differing element domains.
    if ty_is_list_ty(from_ty) == 1 and ty_is_list_ty(to_ty) == 1:
        fe: str = scope_ctx.semantic.types.list_element(from_ty)
        te: str = scope_ctx.semantic.types.list_element(to_ty)
        if bad_elem1(fe, te) == 1:
            return 1
        if cont_kind(fe) != 0 and cont_kind(fe) == cont_kind(te):
            return bad_elem_nested(scope_ctx, fe, te)
        return 0
    if ty_is_dict_ty(from_ty) and ty_is_dict_ty(to_ty):
        kf: str = scope_ctx.semantic.types.dict_key(from_ty)
        kt: str = scope_ctx.semantic.types.dict_key(to_ty)
        vf: str = scope_ctx.semantic.types.dict_value(from_ty)
        vt: str = scope_ctx.semantic.types.dict_value(to_ty)
        if bad_elem1(kf, kt) == 1 or bad_elem1(vf, vt) == 1:
            return 1
        if cont_kind(kf) != 0 and cont_kind(kf) == cont_kind(kt) and bad_elem_nested(scope_ctx, kf, kt) == 1:
            return 1
        if cont_kind(vf) != 0 and cont_kind(vf) == cont_kind(vt) and bad_elem_nested(scope_ctx, vf, vt) == 1:
            return 1
        return 0
    if ty_is_set_ty(from_ty) and ty_is_set_ty(to_ty):
        se: str = scope_ctx.semantic.types.set_element(from_ty)
        de: str = scope_ctx.semantic.types.set_element(to_ty)
        if bad_elem1(se, de) == 1:
            return 1
        if cont_kind(se) != 0 and cont_kind(se) == cont_kind(de):
            return bad_elem_nested(scope_ctx, se, de)
        return 0
    return 0

def bad_elem_tuple(scope_ctx: PyImportContext, from_ty: str, to_ty: str) -> int:
    # Fixed-length same-arity tuples compare element-by-element.
    fe: list[str] = scope_ctx.semantic.types.tuple_elements(from_ty)
    te: list[str] = scope_ctx.semantic.types.tuple_elements(to_ty)
    if len(fe) != len(te) or len(fe) == 0:
        return 0
    if fe[len(fe) - 1] == "..." or te[len(te) - 1] == "...":
        return 0
    i: int = 0
    while i < len(fe):
        if bad_elem1(fe[i], te[i]) == 1:
            return 1
        if cont_kind(fe[i]) != 0 and cont_kind(fe[i]) == cont_kind(te[i]) and bad_elem_nested(scope_ctx, fe[i], te[i]) == 1:
            return 1
        i += 1
    return 0

def bad_elem_nested(scope_ctx: PyImportContext, from_ty: str, to_ty: str) -> int:
    fk: int = cont_kind(from_ty)
    if fk == 0 or fk != cont_kind(to_ty):
        return 0
    if fk == 2:
        return bad_elem_tuple(scope_ctx, from_ty, to_ty)
    return bad_elem_container(scope_ctx, from_ty, to_ty)

def promote_container(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str) -> int:
    # Returns -1 if unmodeled; promotes list[int|bool] -> list[float].
    if ty_is_tuple_ty(from_ty) == 1 and ty_is_tuple_ty(to_ty) == 1:
        return coerce(m, f, v, from_ty, to_ty)
    if ty_is_list_ty(from_ty) == 1 and ty_is_list_ty(to_ty) == 1:
        fe: str = m.semantic.types.list_element(from_ty)
        te: str = m.semantic.types.list_element(to_ty)
        if (fe == IR_INT or fe == IR_BOOL) and te == IR_FLOAT:
            return promote_list_i2f(m, f, v, from_ty, to_ty, fe, te)
        if cont_kind(fe) != 0 and cont_kind(fe) == cont_kind(te):
            return promote_list_nested(m, f, v, from_ty, to_ty, fe, te)
    if ty_is_dict_ty(from_ty) and ty_is_dict_ty(to_ty):
        kf: str = m.semantic.types.dict_key(from_ty)
        kt: str = m.semantic.types.dict_key(to_ty)
        vf: str = m.semantic.types.dict_value(from_ty)
        vt: str = m.semantic.types.dict_value(to_ty)
        if kf == kt and kf in (IR_INT, IR_BOOL, IR_FLOAT) and vf in (IR_INT, IR_BOOL) and vt == IR_FLOAT:
            result: int = coll_dict_new(m, f, to_ty)
            e_call_rt_void(m, f, "pa_dict_update_i2f", [result, v])
            return result
        if (kf == IR_STR and kt == IR_STR and
                (vf == IR_INT or vf == IR_BOOL) and vt == IR_FLOAT):
            return promote_dict_str_i2f(m, f, v, from_ty, to_ty, kt, vf, vt)
        if (kf == kt and kf in (IR_INT, IR_BOOL, IR_FLOAT, IR_STR) and
                cont_kind(vf) != 0 and cont_kind(vf) == cont_kind(vt)):
            return promote_dict_nested(m, f, v, from_ty, to_ty, kt, vf, vt)
    if ty_is_set_ty(from_ty) and ty_is_set_ty(to_ty):
        sef: str = m.semantic.types.set_element(from_ty)
        set_t: str = m.semantic.types.set_element(to_ty)
        if (sef == IR_INT or sef == IR_BOOL) and set_t == IR_FLOAT:
            return promote_set_i2f(m, f, v, from_ty, to_ty, sef, set_t)
    return -1


def promote_dict_str_i2f(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str,
                         kt: str, vf: str, vt: str) -> int:
    # Promote dict[str, int|bool] -> dict[str, float] without converting keys.
    kk: int = hash_key_kind_of(m, kt)
    out: int = e_call_rt(m, f, "pa_dict_new", to_ty,
                         [e_const_int(m, f, kk), e_const_int(m, f, own_kind_of(m.imports, kt)),
                          e_const_int(m, f, own_kind_of(m.imports, vt)),
                          e_const_int(m, f, -1), e_const_int(m, f, -1)])
    mark_dict_typed(m, f, out, to_ty)
    rc_temp_push_borrowed(m, f, out)
    out_s: int = fn_slot_new(f, to_ty)
    rc_inc(m, f, out)
    e_store_slot(m, f, out_s, out)
    src_s: int = fn_slot_new(f, from_ty)
    rc_inc(m, f, v)
    e_store_slot(m, f, src_s, v)
    keys_ty: str = "list[" + kt + "]"
    keys: int = e_call_rt(m, f, "pa_dict_keys", keys_ty,
                          [e_load_slot(m, f, src_s, from_ty)])
    rc_temp_push_borrowed(m, f, keys)
    keys_s: int = fn_slot_new(f, keys_ty)
    rc_inc(m, f, keys)
    e_store_slot(m, f, keys_s, keys)
    n_s: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, n_s, e_len(m, f, e_load_slot(m, f, keys_s, keys_ty)))
    i_s: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, i_s, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "promote.cond")
    body: int = fn_new_block(f, "promote.body")
    end: int = fn_new_block(f, "promote.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    cc: int = e_cmp(m, f, "lt", e_load_slot(m, f, i_s, IR_INT),
                    e_load_slot(m, f, n_s, IR_INT))
    e_branch(m, f, cc, body, end)
    fn_switch(f, body)
    key: int = e_index_get(m, f, e_load_slot(m, f, keys_s, keys_ty),
                           e_load_slot(m, f, i_s, IR_INT), kt)
    oldv: int = e_call_rt(m, f, "pa_dict_get", vf,
                          [e_load_slot(m, f, src_s, from_ty), key])
    newv: int = coerce(m, f, oldv, vf, vt)
    # New dict needs its own reference to each key (keys list still borrows).
    retain_elem_kind(m, f, key, own_kind_of(m.imports, kt), kt)
    e_call_rt_void(m, f, "pa_dict_set",
                   [e_load_slot(m, f, out_s, to_ty), key, newv])
    inc: int = e_bin(m, f, "add", e_load_slot(m, f, i_s, IR_INT),
                     e_const_int(m, f, 1))
    e_store_slot(m, f, i_s, inc)
    e_jump(m, f, cond)
    fn_switch(f, end)
    return e_load_slot(m, f, out_s, to_ty)


def promote_list_nested(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str,
                        fe: str, te: str) -> int:
    # Recursively promote nested container elements and retain heap refs.
    lk: int = seq_list_kind(m.imports, to_ty)
    out: int = e_call_rt(m, f, "pa_list_new", to_ty,
                         [e_const_int(m, f, 0), e_const_int(m, f, lk)])
    rc_temp_push_borrowed(m, f, out)
    out_s: int = fn_slot_new(f, to_ty)
    store_tmp_slot(m, f, out_s, out, to_ty)
    src_s: int = fn_slot_new(f, from_ty)
    store_tmp_slot(m, f, src_s, v, from_ty)
    n_s: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, n_s, e_len(m, f, e_load_slot(m, f, src_s, from_ty)))
    i_s: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, i_s, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "promote.nlist.cond")
    body: int = fn_new_block(f, "promote.nlist.body")
    end: int = fn_new_block(f, "promote.nlist.end")
    loop_mark: list[int] = rc_mark_emit(m, f)
    e_jump(m, f, cond)
    fn_switch(f, cond)
    c1: int = e_cmp(m, f, "lt", e_load_slot(m, f, i_s, IR_INT),
                    e_load_slot(m, f, n_s, IR_INT))
    e_branch(m, f, c1, body, end)
    fn_switch(f, body)
    rc_cleanup(m, f, loop_mark[0])
    ev: int = e_index_get(m, f, e_load_slot(m, f, src_s, from_ty),
                          e_load_slot(m, f, i_s, IR_INT), fe)
    cv: int = promote_container(m, f, ev, fe, te)
    if cv < 0:
        unsup("nested list element conversion not supported: " + fe + " -> " + te)
    if is_heap(m.imports, te) == 1:
        retain_elem_kind(m, f, cv, own_kind_of(m.imports, te), te)
    e_call_rt_void(m, f, "pa_list_append",
                   [e_load_slot(m, f, out_s, to_ty), cv,
                    e_const_int(m, f, heap_arg_of(m.imports, te))])
    inc: int = e_bin(m, f, "add", e_load_slot(m, f, i_s, IR_INT),
                     e_const_int(m, f, 1))
    e_store_slot(m, f, i_s, inc)
    e_jump(m, f, cond)
    fn_switch(f, end)
    rc_cleanup(m, f, loop_mark[0])
    return e_load_slot(m, f, out_s, to_ty)

def promote_dict_nested(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str,
                        kt: str, vf: str, vt: str) -> int:
    # Copy outer dict and recursively promote values when simple key domain matches.
    dargs: list[int] = [e_const_int(m, f, hash_key_kind_of(m, kt)),
                        e_const_int(m, f, own_kind_of(m.imports, kt)),
                        e_const_int(m, f, own_kind_of(m.imports, vt)),
                        e_const_int(m, f, -1), e_const_int(m, f, -1)]
    out: int = e_call_rt(m, f, "pa_dict_new", to_ty, dargs)
    mark_dict_typed(m, f, out, to_ty)
    rc_temp_push_borrowed(m, f, out)
    out_s: int = fn_slot_new(f, to_ty)
    store_tmp_slot(m, f, out_s, out, to_ty)
    src_s: int = fn_slot_new(f, from_ty)
    store_tmp_slot(m, f, src_s, v, from_ty)
    keys_ty: str = "list[" + kt + "]"
    keys: int = e_call_rt(m, f, "pa_dict_keys", keys_ty,
                          [e_load_slot(m, f, src_s, from_ty)])
    rc_temp_push_borrowed(m, f, keys)
    keys_s: int = fn_slot_new(f, keys_ty)
    store_tmp_slot(m, f, keys_s, keys, keys_ty)
    n_s: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, n_s, e_len(m, f, e_load_slot(m, f, keys_s, keys_ty)))
    i_s: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, i_s, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "promote.ndict.cond")
    body: int = fn_new_block(f, "promote.ndict.body")
    end: int = fn_new_block(f, "promote.ndict.end")
    loop_mark: list[int] = rc_mark_emit(m, f)
    e_jump(m, f, cond)
    fn_switch(f, cond)
    c1: int = e_cmp(m, f, "lt", e_load_slot(m, f, i_s, IR_INT),
                    e_load_slot(m, f, n_s, IR_INT))
    e_branch(m, f, c1, body, end)
    fn_switch(f, body)
    rc_cleanup(m, f, loop_mark[0])
    key: int = e_index_get(m, f, e_load_slot(m, f, keys_s, keys_ty),
                           e_load_slot(m, f, i_s, IR_INT), kt)
    oldv: int = e_call_rt(m, f, "pa_dict_get", vf,
                          [e_load_slot(m, f, src_s, from_ty), key])
    cv: int = promote_container(m, f, oldv, vf, vt)
    if cv < 0:
        unsup("nested dict value conversion not supported: " + vf + " -> " + vt)
    retain_elem_kind(m, f, key, own_kind_of(m.imports, kt), kt)
    if is_heap(m.imports, vt) == 1:
        retain_elem_kind(m, f, cv, own_kind_of(m.imports, vt), vt)
    e_call_rt_void(m, f, "pa_dict_set",
                   [e_load_slot(m, f, out_s, to_ty), key, cv])
    inc: int = e_bin(m, f, "add", e_load_slot(m, f, i_s, IR_INT),
                     e_const_int(m, f, 1))
    e_store_slot(m, f, i_s, inc)
    e_jump(m, f, cond)
    fn_switch(f, end)
    rc_cleanup(m, f, loop_mark[0])
    return e_load_slot(m, f, out_s, to_ty)

def promote_set_i2f(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str,
                   se: str, de: str) -> int:
    # Promote set[int|bool] -> set[float] (set uses dict keys with value 0).
    out: int = e_call_rt(m, f, "pa_dict_new", to_ty, set_ctor_args(m, f, de))
    rc_temp_push_borrowed(m, f, out)
    out_s: int = fn_slot_new(f, to_ty)
    rc_inc(m, f, out)
    e_store_slot(m, f, out_s, out)
    src_s: int = fn_slot_new(f, from_ty)
    rc_inc(m, f, v)
    e_store_slot(m, f, src_s, v)
    keys_ty: str = "list[" + se + "]"
    keys: int = e_call_rt(m, f, "pa_dict_keys", keys_ty,
                          [e_load_slot(m, f, src_s, from_ty)])
    rc_temp_push_borrowed(m, f, keys)
    keys_s: int = fn_slot_new(f, keys_ty)
    rc_inc(m, f, keys)
    e_store_slot(m, f, keys_s, keys)
    n_s: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, n_s, e_len(m, f, e_load_slot(m, f, keys_s, keys_ty)))
    i_s: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, i_s, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "promote.cond")
    body: int = fn_new_block(f, "promote.body")
    end: int = fn_new_block(f, "promote.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    cc: int = e_cmp(m, f, "lt", e_load_slot(m, f, i_s, IR_INT),
                    e_load_slot(m, f, n_s, IR_INT))
    e_branch(m, f, cc, body, end)
    fn_switch(f, body)
    key: int = e_index_get(m, f, e_load_slot(m, f, keys_s, keys_ty),
                           e_load_slot(m, f, i_s, IR_INT), se)
    nk: int = coerce(m, f, key, se, de)
    e_call_rt_void(m, f, "pa_dict_set",
                   [e_load_slot(m, f, out_s, to_ty), nk, e_const_int(m, f, 0)])
    inc: int = e_bin(m, f, "add", e_load_slot(m, f, i_s, IR_INT),
                     e_const_int(m, f, 1))
    e_store_slot(m, f, i_s, inc)
    e_jump(m, f, cond)
    fn_switch(f, end)
    return e_load_slot(m, f, out_s, to_ty)

def promote_list_i2f(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str,
                     fe: str, te: str) -> int:
    # Build new list on temp stack; float elements are non-heap (heap_arg 4).
    lk: int = seq_list_kind(m.imports, to_ty)
    z0: int = e_const_int(m, f, 0)
    out: int = e_call_rt(m, f, "pa_list_new", to_ty, [z0, e_const_int(m, f, lk)])
    rc_temp_push(m, f, out)
    out_s: int = fn_slot_new(f, to_ty)
    # Retain an extra ref for the owned temp slot (creator ref stays on temp stack).
    rc_inc(m, f, out)
    e_store_slot(m, f, out_s, out)
    src_s: int = fn_slot_new(f, from_ty)
    # Retain an extra ref for the source slot (released at function exit).
    rc_inc(m, f, v)
    e_store_slot(m, f, src_s, v)
    n_s: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, n_s, e_len(m, f, e_load_slot(m, f, src_s, from_ty)))
    i_s: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, i_s, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "promote.list.cond")
    body: int = fn_new_block(f, "promote.list.body")
    end: int = fn_new_block(f, "promote.list.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    c1: int = e_cmp(m, f, "lt", e_load_slot(m, f, i_s, IR_INT),
                    e_load_slot(m, f, n_s, IR_INT))
    e_branch(m, f, c1, body, end)
    fn_switch(f, body)
    ev: int = e_index_get(m, f, e_load_slot(m, f, src_s, from_ty),
                         e_load_slot(m, f, i_s, IR_INT), fe)
    cv: int = coerce(m, f, ev, fe, te)
    e_call_rt_void(m, f, "pa_list_append",
                   [e_load_slot(m, f, out_s, to_ty), cv,
                    e_const_int(m, f, heap_arg_of(m.imports, te))])
    inc: int = e_bin(m, f, "add", e_load_slot(m, f, i_s, IR_INT),
                     e_const_int(m, f, 1))
    e_store_slot(m, f, i_s, inc)
    e_jump(m, f, cond)
    fn_switch(f, end)
    return e_load_slot(m, f, out_s, to_ty)

def set_storage_arg(m: IrMod, f: IrFn, v: int, src: str, dst: str) -> int:
    if src == dst:
        return v
    se: str = m.semantic.types.set_element(src)
    de: str = m.semantic.types.set_element(dst)
    if se in (IR_INT, IR_BOOL) and de == IR_FLOAT:
        return promote_set_i2f(m, f, v, src, dst, se, de)
    if se == de or (se == IR_BOOL and de == IR_INT):
        return v
    if (se == "unknown" and de == IR_FLOAT) or (de == "unknown" and se in (IR_FLOAT, IR_BOOL, IR_NONE)):
        converted: int = gen_empty_set(m, f, dst)
        flags: int = -1 if se == "unknown" else dynamic_scalar_flags(se)
        e_call_rt_void(m, f, "pa_set_convert_keys", [converted, v, e_const_int(m, f, flags)])
        return converted
    if se == "unknown" and de in (IR_INT, IR_STR):
        if m.policy.dynamic_values:
            code: int = e_const_int(m, f, tt_type_code(de))
            e_call_rt_void(m, f, "pa_set_check_keys", [v, code])
        return v
    if de == "unknown" and se in (IR_INT, IR_STR):
        return v
    unsup("set element mismatch: " + src + " -> " + dst)
    return -1


def set_operand(m: IrMod, f: IrFn, env: Env, arg: Node, dst: str) -> int:
    src: str = expr_type(m, env, arg)
    if ty_is_set_ty(src):
        return set_storage_arg(m, f, gen_expr(m, f, env, arg), src, dst)
    # Methods accept iterable, but set runtime calls require a real hash table.
    et: str = keyed_list_elem_ty(m, env, arg)
    if et == "unknown" and ty_is_tuple_ty(src) == 1 and not src.endswith(", ...]"):
        seq: int = gen_expr(m, f, env, arg)
        items: int = gen_empty_set(m, f, "set[unknown]")
        for i in range(len(m.semantic.types.tuple_elements(src))):
            key: int = tuple_dynamic_get(m, f, seq, e_const_int(m, f, i), src)
            rc_inc_unknown(m, f, key)
            e_call_rt_void(m, f, "pa_dict_set", [items, key, e_const_int(m, f, 0)])
        return set_storage_arg(m, f, items, "set[unknown]", dst)
    values: int = gen_seq_as_list(m, f, env, arg)
    ty: str = "set[" + et + "]"
    tmp: int = e_call_rt(m, f, "pa_set_from_list", ty, [values] + set_from_list_args(m, f, et))
    rc_temp_push_borrowed(m, f, tmp)
    return set_storage_arg(m, f, tmp, ty, dst)


def set_pair_type(scope_ctx: PyImportContext, lt: str, rt: str) -> str:
    if lt != rt and scope_ctx.semantic.types.set_element(lt) in (IR_INT, IR_BOOL):
        if iter_elem_ty_of(scope_ctx, rt) == IR_FLOAT:
            return "set[float]"
    return lt


def bind_coerce_ty(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str) -> int:
    # Two-step arg conversion: promote differing container domains, then coerce.
    # Preserve None placeholders used for default/clearing paths.
    if from_ty != IR_NONE:
        declared_value_guard(m, from_ty, to_ty, "argument")
    if bad_elem_container(m.imports, from_ty, to_ty) == 1:
        pc: int = promote_container(m, f, v, from_ty, to_ty)
        if pc < 0:
            unsup("argument element conversion not supported: " + from_ty +
                  " -> " + to_ty)
        v = pc
    return coerce_receiver(m, f, v, from_ty, to_ty)


def dict_ctor_keywords(m: IrMod, env: Env, n: Node) -> str:
    vt: str = ""
    for group in n.groups:
        if group.label.startswith("keyword "):
            ty: str = expr_type(m, env, group.kids[0])
            if group.label == "keyword **:":
                ty = m.semantic.types.dict_value(ty)
            vt = ty if vt == "" else join_elem_ty(vt, ty)
    return "dict[str, " + vt + "]"


def dict_ctor_merge(m: IrMod, f: IrFn, env: Env, n: Node, dst: str, src: int, ty: str) -> int:
    # Evaluate positional source before building kwargs table; never mutate input.
    kw: int = -1
    if call_has_keywords(n) == 1:
        if m.semantic.types.dict_key(dst) not in (IR_STR, "unknown"):
            unsup("dict constructor keyword requires string keys")
        pin_borrow(m, f, src)
        kw = keyword_pack(m, f, env, n, dst, True)
    if src < 0:
        return kw
    out: int = coll_dict_new(m, f, dst)
    op: str = dict_update_op(m.imports, dst, ty, "dict constructor")
    e_call_rt_void(m, f, op, [out, src])
    if kw >= 0:
        e_call_rt_void(m, f, "pa_dict_update", [out, kw])
    return out


def gen_dict_update_keywords(m: IrMod, f: IrFn, env: Env, n: Node, fn: Node,
                             args: list[Node], dst: str) -> int:
    # Evaluate all args and reject duplicate kwargs before mutating receiver.
    if len(args) > 1:
        unsup("dict.update argument count")
    if m.semantic.types.dict_key(dst) not in (IR_STR, "unknown"):
        unsup("dict.update keyword requires string keys")
    recv: int = gen_expr(m, f, env, fn.kids[0])
    pin_borrow(m, f, recv)
    src: int = -1
    op: str = ""
    if args:
        op = dict_source_op(m, env, dst, args[0], "dict.update")
        src = gen_expr(m, f, env, args[0])
        pin_borrow(m, f, src)
    kw: int = keyword_pack(m, f, env, n, dst, True)
    if src >= 0:
        e_call_rt_void(m, f, op, [recv, src])
    e_call_rt_void(m, f, "pa_dict_update", [recv, kw])
    return e_const_none(m, f)


def bind_value_arg(m: IrMod, f: IrFn, env: Env, value: Node, v: int, src: str, dst: str,
                   dynamic_list: bool = True) -> int:
    # Treat function values without a provable bare list as dynamic params.
    # Indirect calls and imported methods still require container promotion.
    if src != dst and ((ty_is_dict_ty(src) and ty_is_dict_ty(dst)) or (ty_is_set_ty(src) and ty_is_set_ty(dst))):
        if dynamic_list and ty_is_dict_ty(dst):
            check_list_actual(m, f, env, value, src, dst)
        return bind_coerce_ty(m, f, v, src, dst)
    if src != dst and ty_is_list_ty(dst) == 1:
        if dynamic_list:
            check_list_actual(m, f, env, value, src, dst)
        return bind_coerce_ty(m, f, v, src, dst)
    return coerce(m, f, v, src, dst)

# Zero-arg super(): bind signature statically by C3 order, dispatch dynamically.
def is_super_receiver(n: Node) -> bool:
    if n.kind != "CALL":
        return False
    fk: list[Node] = maybe_grp(n, "func:")
    if len(fk) != 1:
        return False
    if fk[0].kind != "LEAF" or fk[0].head != "Name(super)":
        return False
    if len(maybe_grp(n, "args:")) != 0:
        return False
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label[0:8] == "keyword ":
            return False
        i += 1
    return True

def super_declaring(scope_ctx: PyImportContext, f: IrFn, attr: str) -> int:
    # Pick the first class after owner in C3 MRO that declares the method for
    # static signature/slot; runtime dispatch still follows the object's MRO.
    if len(f.param_ty) == 0:
        return -1
    cur: int = cls_find(scope_ctx, f.param_ty[0])
    if cur < 0:
        return -1
    after: bool = False
    k: int = 0
    while k < len(scope_ctx.registry.items[cur].mro):
        c: int = scope_ctx.registry.items[cur].mro[k]
        if not after:
            if c == cur:
                after = True
            k += 1
            continue
        if cls_method_find(scope_ctx.registry.items[c], attr) >= 0:
            return c
        k += 1
    return -1

def super_method_ret_ty(m: IrMod, f: IrFn, fn0: Node) -> str:
    attr: str = fn0.head[11:len(fn0.head) - 1]
    cur: int = -1
    if len(f.param_ty) > 0:
        cur = cls_find(m.imports, f.param_ty[0])
    if cur >= 0 and m.imports.registry.items[cur].is_exc == 1 and attr == "__init__":
        return IR_NONE
    d: int = super_declaring(m.imports, f, attr)
    if d < 0:
        return ""
    j: int = cls_method_find(m.imports.registry.items[d], attr)
    if j < 0:
        return ""
    return m.imports.registry.items[d].method_rets[j]

def super_mod_row(imports_ctx: PyImportContext, f: IrFn, attr: str) -> int:
    # Walk imported base chain (leaf -> root) for super().
    if len(f.param_ty) == 0:
        return -1
    cur: int = cls_find(imports_ctx, f.param_ty[0])
    if cur < 0 or imports_ctx.registry.items[cur].modcls_base_ci < 0:
        return -1
    return pymodcls_method_owner(imports_ctx, imports_ctx.registry.items[cur].modcls_base_ci, attr)

def super_method_ret_ty_cls(m: IrMod, cname: str, attr: str) -> str:
    # Variant for expr_type using the current method's first-param type name.
    cur: int = cls_find(m.imports, cname)
    if cur < 0:
        return ""
    if m.imports.registry.items[cur].is_exc == 1 and attr == "__init__":
        return IR_NONE
    after: bool = False
    k: int = 0
    while k < len(m.imports.registry.items[cur].mro):
        c: int = m.imports.registry.items[cur].mro[k]
        if not after:
            if c == cur:
                after = True
            k += 1
            continue
        if cls_method_find(m.imports.registry.items[c], attr) >= 0:
            j: int = cls_method_find(m.imports.registry.items[c], attr)
            return m.imports.registry.items[c].method_rets[j]
        k += 1
    if m.imports.registry.items[cur].modcls_base_ci >= 0:
        row: int = pymodcls_method_owner(m.imports, m.imports.registry.items[cur].modcls_base_ci, attr)
        if row >= 0 and m.imports.methods[row].kind == 0:
            return m.imports.methods[row].signature.ret
    return ""

def gen_super_exc_init_args(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # Rich exception super().__init__ only evaluates args for side effects;
    # base exceptions have no real method table.
    args: list[Node] = maybe_grp(n, "args:")
    i: int = 0
    while i < len(args):
        gen_expr(m, f, env, args[i])
        i += 1
    i = 0
    while i < len(n.groups):
        g: Group = n.groups[i]
        if g.label[0:8] == "keyword ":
            k: int = 0
            while k < len(g.kids):
                gen_expr(m, f, env, g.kids[k])
                k += 1
        i += 1

def gen_super_method_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    if len(f.param_ty) == 0:
        unsup("super() outside a class method")
    cur: int = cls_find(m.imports, f.param_ty[0])
    if cur < 0:
        unsup("super() outside a known class")
    attr: str = fn0.head[11:len(fn0.head) - 1]
    if m.imports.registry.items[cur].is_exc == 1 and attr == "__init__":
        gen_super_exc_init_args(m, f, env, n)
        return e_const_none(m, f)
    d: int = super_declaring(m.imports, f, attr)
    if d < 0:
        row2: int = super_mod_row(m.imports, f, attr)
        if row2 < 0 or m.imports.methods[row2].kind != 0:
            unsup("super() has no method " + attr)
        ret2: str = m.imports.methods[row2].signature.ret
        if ret2 == "":
            unsup("super() method return type not annotated: " + attr)
        diag: str = "super()." + attr
        avs2: list[int] = pymodcls_bind_args(m, f, env, n, m.imports.methods[row2].signature, diag)
        recv2: int = e_load_slot(m, f, f.params[0], f.param_ty[0])
        e_const_str(m, f, intern_str(m, m.imports.registry.items[cur].qual))
        e_const_str(m, f, intern_str(m, attr))
        argv2: list[int] = [recv2]
        k2: int = 0
        while k2 < len(avs2):
            argv2.append(avs2[k2])
            k2 += 1
        res2: int = e_super_vcall(m, f, cur, m.imports.methods[row2].slot, ret2, argv2)
        rc_method_result(m, f, res2, ret2)
        return res2
    oci: Cls = m.imports.registry.items[d]
    j: int = cls_method_find(oci, attr)
    if j < 0:
        unsup("super() has no method " + attr)
    if oci.method_fidx[j] < 0:
        unsup("super() method not compiled: " + attr)
    want0: list[str] = oci.method_ptys[j]
    pn0: list[str] = oci.method_pnames[j]
    want: list[str] = []
    pnames: list[str] = []
    k: int = 1
    while k < len(pn0):
        pnames.append(pn0[k])
        want.append(want0[k])
        k += 1
    pins: list[int] = []
    avs: list[int] = meth_bind_args(m, f, env, n, want, pnames,
                                   oci.method_meta[j],
                                   oci.method_defs[j],
                                   meth_nposonly(oci.method_defs[j], 1), pins)
    recv: int = e_load_slot(m, f, f.params[0], f.param_ty[0])
    argv: list[int] = [recv]
    k = 0
    while k < len(avs):
        argv.append(avs[k])
        k += 1
    rty: str = oci.method_rets[j]
    # For a non-layout base (field offset > 0), shift self and direct-call its
    # implementation; never shift self before SuperVCall because runtime lookup
    # reads the object class from self.
    block: int = mi_block_offset(m.imports, cur, d)
    if block > 0 and d != cur:
        slot0: int = oci.method_slots[j]
        if slot0 >= 0 and slot0 < len(oci.vtable):
            tfidx: int = oci.vtable[slot0]
            if tfidx >= 0 and not mi_is_thunk_fidx(m, tfidx):
                argv[0] = mi_call_self_adjust(m, f, argv[0], cur, d)
                res: int = e_call_direct(m, f, tfidx, rty, argv)
                rc_method_result(m, f, res, rty)
                release_arguments(m, f, pins)
                return res
    # Emit owner qualified name and method name constants before super call.
    e_const_str(m, f, intern_str(m, m.imports.registry.items[cur].qual))
    e_const_str(m, f, intern_str(m, attr))
    res: int = e_super_vcall(m, f, cur, oci.method_slots[j], rty, argv)
    rc_method_result(m, f, res, rty)
    release_arguments(m, f, pins)
    return res


def tuple_box_targets(m: IrMod, fe: list[str], te: list[str], to_ty: str) -> tuple[list[str], str]:
    # Fixed tuples widening to bare tuple or tuple[unknown, ...] must box
    # float/bool/None elements instead of leaking raw bit patterns.
    if len(fe) > 0 and fe[len(fe) - 1] != "..." and (
            len(te) == 0 or (len(te) == 2 and te[0] == "unknown" and te[1] == "...")):
        need_box: bool = False
        bi: int = 0
        while bi < len(fe):
            ft: str = fe[bi]
            if ft == IR_FLOAT or (m.policy.dynamic_values and (ft == IR_BOOL or ft == IR_NONE)):
                need_box = True
            bi += 1
        if not need_box:
            return te, ""
        nt: list[str] = []
        bi = 0
        while bi < len(fe):
            nt.append("unknown")
            bi += 1
        return nt, "tuple[" + ", ".join(nt) + "]"
    return te, to_ty


def tuple_unknown_box_need(m: IrMod, ty: str) -> bool:
    fe: list[str] = m.semantic.types.tuple_elements(ty)
    if len(fe) == 0 or fe[len(fe) - 1] == "...":
        return False
    i: int = 0
    while i < len(fe):
        ft: str = fe[i]
        if ft == IR_FLOAT or ft == IR_BOOL or ft == IR_NONE:
            return True
        if ty_is_tuple_ty(ft) == 1 and tuple_unknown_box_need(m, ft):
            return True
        i += 1
    return False


def tuple_unknown_box(m: IrMod, f: IrFn, v: int, from_ty: str) -> int:
    # Fixed tuples entering unknown domain must box float/bool/None (including
    # nested tuples) so dynamic indexing reads tagged values.
    if not m.policy.dynamic_values:
        return v
    if not tuple_unknown_box_need(m, from_ty):
        return v
    fe: list[str] = m.semantic.types.tuple_elements(from_ty)
    te: list[str] = []
    bi: int = 0
    while bi < len(fe):
        ft: str = fe[bi]
        if ty_is_tuple_ty(ft) == 1 and tuple_unknown_box_need(m, ft):
            sub: list[str] = m.semantic.types.tuple_elements(ft)
            parts: list[str] = []
            sj: int = 0
            while sj < len(sub):
                parts.append("unknown")
                sj += 1
            te.append("tuple[" + ", ".join(parts) + "]")
        else:
            te.append("unknown")
        bi += 1
    return tuple_convert(m, f, v, from_ty, "tuple[" + ", ".join(te) + "]")
