# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# Type names as values (subset of type objects): only scalar/builtin container type names are modeled.
TYPE_VALUE_NAMES: list[str] = ["int", "bool", "float", "str", "bytes", "object",
                               "list", "dict", "tuple"]
def type_value_name(nm: str) -> str:
    i: int = 0
    while i < len(TYPE_VALUE_NAMES):
        if TYPE_VALUE_NAMES[i] == nm:
            return nm
        i += 1
    return ""
def ty_tag_name(ty: str) -> str:
    # IR static type -> runtime type object name string (TyKind -> RTTI name).
    if ty in ("tstring.template", "tstring.interpolation"):
        return "Template" if ty == "tstring.template" else "Interpolation"
    if ty == IR_INT or ty == "u64":
        return "int"
    if ty == IR_BOOL:
        return "bool"
    if ty == IR_FLOAT:
        return "float"
    if ty == IR_STR:
        return "str"
    if ty == "bytes":
        return "bytes"
    if ty == IR_NONE:
        return "NoneType"
    if ty == "big":
        return "int"
    if ty_is_list_ty(ty) == 1:
        return "list"
    if ty_is_dict_ty(ty):
        return "dict"
    if ty_is_tuple_ty(ty) == 1:
        return "tuple"
    return ""
def gen_type_value(m: IrMod, f: IrFn, nm: str) -> int:
    # Type name as value: emit const.str(name) + mov -> type (same shape as type(x)).
    v: int = e_const_str(m, f, intern_str(m, nm))
    return e_mov(m, f, v, "type")
def unresolved_name_ty(m: IrMod, env: Env, nm: str) -> str:
    if type_value_name(nm) != "":
        return "type"
    # Builtin exception class in value position (lang_gaps ExcClassObj branch;
    # e.g. `error: Any = ValueError` in stdlib/calendar.py). Static type type[<name>].
    if is_exc_name(nm):
        return "type[" + nm + "]"
    unsup("unknown name " + nm)
    return ""

def gen_unresolved_name(m: IrMod, f: IrFn, nm: str) -> int:
    if type_value_name(nm) != "":
        return gen_type_value(m, f, nm)
    # Builtin exception class as value -> fetch the class object singleton by name at runtime (+1, temp stack).
    if is_exc_name(nm):
        ecv: int = e_const_str(m, f, intern_str(m, nm))
        eco: int = e_call_rt(m, f, "pa_exc_class_obj", "type[" + nm + "]", [ecv])
        rc_temp_push(m, f, eco)
        return eco
    unsup("unknown name " + nm)
    return 0

def isinstance_static_ok(ty: str, tag: str) -> int:
    # Returns -1 = static domain unmodeled (fail-closed); else 0/1 = constant-folded result
    # (CPython isinstance semantics).
    if ty in ("unknown", ""):
        return -1
    if tag == "object":
        return 1
    if ty == IR_INT or ty == "u64" or ty == "big":
        if tag == "int":
            return 1
        return 0
    if ty == IR_BOOL:
        if tag in ("int", "bool"):
            return 1
        return 0
    if ty == IR_FLOAT:
        if tag == "float":
            return 1
        return 0
    if ty == IR_STR:
        if tag == "str":
            return 1
        return 0
    if ty == "bytes":
        if tag == "bytes":
            return 1
        return 0
    if ty_is_list_ty(ty) == 1:
        if tag == "list":
            return 1
        return 0
    if ty_is_dict_ty(ty):
        if tag == "dict":
            return 1
        return 0
    if ty_is_tuple_ty(ty) == 1:
        if tag == "tuple":
            return 1
        return 0
    return -1

def isinstance_args(m: IrMod, env: Env, n: Node) -> int:
    # Validate and return the folded result; -1 = do not fold (caller fail-closed).
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 2:
        return -1
    ty: str = expr_type(m, env, args[0])
    tn: Node = args[1]
    if is_name_expr(tn):
        tag: str = head_args(tn.head)
        tci: int = cls_find(m.imports, tag)
        if tci >= 0:
            # User class target (statically folded by class id/MRO).
            if ty == tag:
                return 1
            if ty == "unknown":
                return -1
            tci2: int = cls_find(m.imports, ty)
            if tci2 >= 0 and mi_mro_has(m.imports.registry.items[tci2].mro, tci) == 1:
                return 1
            return 0
        # Variable-form class object values (static type type[C]) fold against the target class too.
        cvt: str = ty_opt_strip(expr_type(m, env, tn))
        if cvt.startswith("type["):
            cnv: str = cvt[5:len(cvt) - 1]
            if ty == cnv:
                return 1
            if ty == "unknown":
                return -1
            return 0
        if type_value_name(tag) == "":
            return -1
        return isinstance_static_ok(ty, tag)
    return -1

def gen_isinstance_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # Unknown-typed receivers use the runtime tag probe
    # (unknown branch; see builtin3).
    iprobe: int = isinstance_unknown_probe(m, f, env, n)
    if iprobe >= 0:
        return iprobe
    r: int = isinstance_args(m, env, n)
    if r < 0:
        unsup("isinstance on non-static type domain")
    # After constant folding, args are NOT evaluated (print(isinstance(f(), int)) emits no call).
    return e_const_bool(m, f, r)

def gen_type_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("type argument count")
    tn: str = ty_tag_name(expr_type(m, env, args[0]))
    if tn == "":
        unsup("type() of unmodeled type domain")
    # Evaluate the operand first (keep side effects), then const.str(type name) + mov.
    gen_expr(m, f, env, args[0])
    return gen_type_value(m, f, tn)

def type_name_of_expr(m: IrMod, env: Env, n: Node) -> str:
    # Static type name of type(x) or a type name used as a value; otherwise "".
    if is_name_expr(n):
        return type_value_name(head_args(n.head))
    if n.kind == "CALL":
        fk: list[Node] = grp(n, "func:")
        if len(fk) == 1 and is_name_expr(fk[0]):
            if head_args(fk[0].head) == "type":
                args: list[Node] = maybe_grp(n, "args:")
                if len(args) == 1:
                    return ty_tag_name(expr_type(m, env, args[0]))
    return ""

def gen_type_compare(m: IrMod, f: IrFn, env: Env, n: Node, kind: str) -> int:
    # Evaluate both type operands first; the comparison folds to const bool by static type names.
    if kind not in ("eq", "ne"):
        unsup("type comparison " + kind)
    ta: str = type_name_of_expr(m, env, n.kids[0])
    tb: str = type_name_of_expr(m, env, n.kids[1])
    if ta == "" or tb == "":
        # Type aliases are first-class values, not necessarily syntactic names.
        left: int = gen_expr(m, f, env, n.kids[0])
        right: int = gen_expr(m, f, env, n.kids[1])
        return e_cmp(m, f, kind, e_mov(m, f, left, IR_STR), e_mov(m, f, right, IR_STR))
    gen_expr(m, f, env, n.kids[0])
    gen_expr(m, f, env, n.kids[1])
    eq: int = 0
    if ta == tb:
        eq = 1
    if kind == "ne":
        return e_const_bool(m, f, 1 - eq)
    return e_const_bool(m, f, eq)

def seq_elem_ty_l(imports_ctx: PyImportContext, ty: str) -> str:
    if ty == IR_STR:
        return IR_STR
    if ty == "bytes":
        return IR_INT
    # Element type of user-class iterables (__iter__ returning a generator) =
    # materialized list element domain (user_iter_to_list elem_out).
    uct: str = user_iter_list_ty(imports_ctx, ty)
    if uct != "":
        return imports_ctx.semantic.types.list_element(uct)
    cct: str = classic_iter_elem_ty(imports_ctx, ty)
    if cct != "":
        return imports_ctx.semantic.types.list_element(cct)
    if ty_is_list_ty(ty) == 1:
        return imports_ctx.semantic.types.list_element(ty)
    if ty_is_dict_ty(ty):
        return imports_ctx.semantic.types.dict_key(ty)
    if ty.startswith("set[") and ty[len(ty) - 1] == "]":
        return ty[4:len(ty) - 1]
    if ty_is_range_ty(ty):
        return IR_INT
    if ty == "tuple[]":
        return "unknown"
    if ty_is_tuple_ty(ty) == 1:
        ets: list[str] = imports_ctx.semantic.types.tuple_elements(ty)
        if len(ets) == 2 and ets[1] == "...":
            return ets[0]
        if len(ets) >= 1:
            i: int = 1
            while i < len(ets):
                if ets[i] != ets[0]:
                    # Heterogeneous fixed tuples as zip/enumerate args degrade the element-type
                    # join to unknown (result type list[tuple[..., unknown]]).
                    return "unknown"
                i += 1
            return ets[0]
    g: str = generator_elem_ty(ty)
    if g != "":
        return g
    if ty == "unknown":
        return "unknown"
    unsup("iterable type " + ty)
    return ""
    if ty == "unknown":
        return "unknown"
    unsup("iterable type " + ty)
    return ""

def seq_as_list_lower(m: IrMod, f: IrFn, env: Env, arg: Node, out: list[str]) -> int:
    # seq_as_list: evaluate first, then materialize by static kind (str/bytes/dict/range);
    # list/tuple pass through. out[0] returns the element type.
    ty: str = expr_type(m, env, arg)
    v: int = gen_expr(m, f, env, arg)
    if ty_is_list_ty(ty) == 1:
        out[0] = m.semantic.types.list_element(ty)
        return v
    if ty_is_tuple_ty(ty) == 1:
        out[0] = seq_elem_ty_l(m.imports, ty)
        return tuple_iteration_source(m, f, v, ty, out[0])
    if ty == IR_STR:
        out[0] = IR_STR
        r: int = e_call_rt(m, f, "pa_str_to_list", "list[str]", [v])
        rc_temp_push(m, f, r)
        return r
    if ty == "bytes":
        out[0] = IR_INT
        r = e_call_rt(m, f, "pa_bytes_to_list", "list[int]", [v])
        rc_temp_push(m, f, r)
        return r
    if ty_is_dict_ty(ty):
        et: str = m.semantic.types.dict_key(ty)
        out[0] = et
        r = e_call_rt(m, f, "pa_dict_keys", "list[" + et + "]", [v])
        rc_temp_push(m, f, r)
        return r
    if len(ty) > 4 and ty.startswith("set["):
        # Set and Dict share pa_dict_keys materialization.
        et2: str = ty[4:len(ty) - 1]
        out[0] = et2
        r2: int = e_call_rt(m, f, "pa_dict_keys", "list[" + et2 + "]", [v])
        rc_temp_push(m, f, r2)
        return r2
    if ty_is_range_ty(ty):
        # Range branch: pa_range_to_list.
        out[0] = IR_INT
        r = e_call_rt(m, f, "pa_range_to_list", "list[int]", [v])
        rc_temp_push(m, f, r)
        return r
    if ty == "unknown":
        out[0] = "unknown"
        r = e_call_rt(m, f, "pa_any_iter_list", "list[unknown]", [v])
        rc_temp_push(m, f, r)
        return r
    # Generator: collect elements into a new list (seq_as_list Generator branch /
    # gen_to_list materialization path).
    ge: str = generator_elem_ty(ty)
    if ge != "":
        out[0] = ge
        r = gen_to_list_v(m, f, env, arg)
        return r
    # User-class iterables (__iter__ returning a generator) materialize to list first
    # (seq_as_list user_iter_to_list branch; shares the same helper as
    # list/sorted/sum/...).
    uct: str = user_iter_list_ty(m.imports, ty)
    if uct != "":
        out[0] = m.semantic.types.list_element(uct)
        r = user_iter_to_list_v(m, f, v, ty)
        return r
    cct2: str = classic_iter_elem_ty(m.imports, ty)
    if cct2 != "":
        out[0] = m.semantic.types.list_element(cct2)
        return classic_iter_val_list(m, f, v, ty)
    unsup("cannot iterate in builtin: " + ty)
    return v

def gen_zip_keywords(m: IrMod, f: IrFn, n: Node) -> Node:
    strict_node: Node = empty_node()
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab.startswith("keyword "):
            if lab != "keyword strict:":
                unsup("zip unexpected keyword")
            kv: list[Node] = n.groups[ig].kids
            if len(kv) != 1:
                unsup("zip keyword shape")
            if kv[0].kind == "LEAF" and kv[0].head == "Constant(False)":
                e_const_bool(m, f, 0)
            else:
                strict_node = kv[0]
        ig += 1
    return strict_node

def zip_seq_lower(m: IrMod, f: IrFn, env: Env, arg: Node, out: list[str]) -> int:
    # An empty list literal as a zip arg keeps the list[unknown] element hole (typed literal).
    if arg.kind == "SEQ" and arg.head == "List" and len(arg.kids) == 0:
        ex: str = m.expect
        m.expect = "list[unknown]"
        v: int = seq_as_list_lower(m, f, env, arg, out)
        m.expect = ex
        return v
    return seq_as_list_lower(m, f, env, arg, out)

def gen_zip_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    strict_node: Node = gen_zip_keywords(m, f, n)
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) == 1 and args[0].kind == "BIN" and args[0].head == "Starred":
        inner: list[Node] = args[0].kids
        if len(inner) != 1:
            unsup("zip starred shape")
        outer: int = gen_expr(m, f, env, inner[0])
        out: int = e_call_rt(m, f, "pa_zip_star_strict" if strict_node.kind != "" else "pa_zip_star", "list[unknown]", [outer] + zip_strict_args(m, f, env, strict_node))
        rc_temp_push_borrowed(m, f, out)
        return out
    if len(args) != 2:
        # For 0/1/3+ args, materialize each arg to a list into rows, then pa_zipn_list.
        rows_ty: str = "list[list[unknown]]"
        n_v: int = e_const_int(m, f, len(args))
        k_v: int = e_const_int(m, f, 1)
        rows: int = e_call_rt(m, f, "pa_list_new", rows_ty, [n_v, k_v])
        rc_temp_push_borrowed(m, f, rows)
        elems: list[str] = []
        i1: int = 0
        while i1 < len(args):
            se9: list[str] = [""]
            col: int = zip_seq_lower(m, f, env, args[i1], se9)
            elems.append(se9[0])
            # retain_elem(col, 1): rc_inc by col's vreg type (containers/new lists are heap);
            # each arg re-emits const.int 1 (-O0 does not CSE).
            rc_inc(m, f, col)
            one9: int = e_const_int(m, f, 1)
            e_call_rt_void(m, f, "pa_list_append", [rows, col, one9])
            i1 += 1
        vt: str = zip_rows_ty(elems)
        # Return call_runtime directly (do NOT push_temp): the for-source pair is
        # completed by lower_for_seq's borrowed-sequence retain.
        return e_call_rt(m, f, "pa_zipn_list_strict" if strict_node.kind != "" else "pa_zipn_list", vt, [rows] + zip_strict_args(m, f, env, strict_node))
    se1: list[str] = [""]
    se2: list[str] = [""]
    ex0: str = m.expect
    a: int = zip_seq_lower(m, f, env, args[0], se1)
    b: int = zip_seq_lower(m, f, env, args[1], se2)
    m.expect = ex0
    ty: str = "list[tuple[" + se1[0] + ", " + se2[0] + "]]"
    v: int = e_call_rt(m, f, "pa_zip2_list_strict" if strict_node.kind != "" else "pa_zip2_list", ty, [a, b] + zip_strict_args(m, f, env, strict_node))
    rc_temp_push_borrowed(m, f, v)
    return v

def gen_divmod_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 2:
        unsup("divmod argument count")
    at: str = expr_type(m, env, args[0])
    bt: str = expr_type(m, env, args[1])
    et: str = IR_INT
    if at == "big" or bt == "big":
        et = "big"
    elif at == IR_FLOAT or bt == IR_FLOAT:
        unsup("divmod on float")
    a: int = gen_expr(m, f, env, args[0])
    a = coerce(m, f, a, at, et)
    b: int = gen_expr(m, f, env, args[1])
    b = coerce(m, f, b, bt, et)
    qv: int = 0
    mv: int = 0
    if et == "big":
        qv = e_call_rt(m, f, "pa_big_floordiv", "big", [a, b])
        mv = e_call_rt(m, f, "pa_big_mod", "big", [a, b])
    else:
        qv = builder_def(m, f, IR_INT, rec_pair("bin.floordiv", a, b))
        mv = builder_def(m, f, IR_INT, rec_pair("bin.mod", a, b))
    ty: str = "tuple[" + et + ", " + et + "]"
    v: int = e_tuple_new(m, f, [qv, mv], ty)
    rc_temp_push(m, f, v)
    return v

def divmod_ret_ty(m: IrMod, env: Env, n: Node) -> str:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 2:
        unsup("divmod argument count")
    at: str = expr_type(m, env, args[0])
    bt: str = expr_type(m, env, args[1])
    et: str = IR_INT
    if at == "big" or bt == "big":
        et = "big"
    elif at == IR_FLOAT or bt == IR_FLOAT:
        unsup("divmod on float")
    return "tuple[" + et + ", " + et + "]"

def minmax_args(m: IrMod, env: Env, n: Node) -> int:
    # Validate min/max form: 1 = key=len path, 0 = normal path; -1 = not modeled.
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1:
        return -1
    keyn: Node = Node()
    has_key: bool = False
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab.startswith("keyword "):
            if lab != "keyword key:":
                return -1
            kv: list[Node] = n.groups[ig].kids
            if len(kv) != 1:
                return -1
            keyn = kv[0]
            has_key = True
        ig += 1
    if has_key:
        if len(args) != 1:
            return -1
        if keyn.kind != "LEAF" or keyn.head != "Name(len)":
            return -1
        return 1
    return 0

def minmax_ret_ty(m: IrMod, env: Env, n: Node) -> str:
    kind: int = minmax_args(m, env, n)
    if kind < 0:
        unsup("min/max form not modeled")
    args: list[Node] = maybe_grp(n, "args:")
    if kind == 1:
        ty: str = expr_type(m, env, args[0])
        e: str = seq_elem_ty_l(m.imports, ty)
        return e
    if len(args) == 1:
        # min/max([]) always raises ValueError and never reads elements; give the reduce slot a concrete type.
        if is_empty_list_lit(args[0]) or (args[0].head == "Tuple" and len(args[0].kids) == 0):
            return IR_INT
        ty = expr_type(m, env, args[0])
        e = seq_elem_ty_l(m.imports, ty)
        if e == "unknown":
            unsup("min/max on unknown element domain")
        return e
    # Multiple args: numeric promotion (big absorbs; any float -> float; bool/int -> int); homogeneous str.
    return minmax_multi_ret_ty(m, env, n)

def build_sort_keys_len(m: IrMod, f: IrFn, x: int, se: str) -> int:
    # key=len branch of build_sort_keys (key table list[int]).
    z1: int = e_const_int(m, f, 0)
    z2: int = e_const_int(m, f, 0)
    keys: int = e_call_rt(m, f, "pa_list_new", "list[int]", [z1, z2])
    rc_temp_push(m, f, keys)
    idx: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, idx, e_const_int(m, f, 0))
    nv: int = e_len(m, f, x)
    cond: int = fn_new_block(f, "sortkey.cond")
    body: int = fn_new_block(f, "sortkey.body")
    end: int = fn_new_block(f, "sortkey.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    iv: int = e_load_slot(m, f, idx, IR_INT)
    more: int = e_cmp(m, f, "lt", iv, nv)
    e_branch(m, f, more, body, end)
    fn_switch(f, body)
    iv2: int = e_load_slot(m, f, idx, IR_INT)
    ev: int = e_index_get(m, f, x, iv2, se)
    ev2: int = coerce(m, f, ev, se, "unknown")
    kv: int = e_len(m, f, ev2)
    zero: int = e_const_int(m, f, 0)
    e_call_rt_void(m, f, "pa_list_append", [keys, kv, zero])
    iv3: int = e_load_slot(m, f, idx, IR_INT)
    one: int = e_const_int(m, f, 1)
    nv2: int = e_bin(m, f, "add", iv3, one)
    e_store_slot(m, f, idx, nv2)
    e_jump(m, f, cond)
    fn_switch(f, end)
    return keys

def minmax_cmp(m: IrMod, f: IrFn, is_min: int, ev: int, cur: int, ty: str) -> int:
    if ty == IR_INT or ty == IR_BOOL:
        if is_min == 1:
            return e_cmp(m, f, "lt", ev, cur)
        return e_cmp(m, f, "gt", ev, cur)
    # Fixed-width integer elements (u64 uses unsigned compare; IR operand type sets the condition code).
    if is_fixed_wide_ty(ty):
        if is_min == 1:
            return e_cmp(m, f, "lt", ev, cur)
        return e_cmp(m, f, "gt", ev, cur)
    if ty == IR_FLOAT:
        if is_min == 1:
            return e_cmp(m, f, "lt", ev, cur)
        return e_cmp(m, f, "gt", ev, cur)
    if ty == IR_STR:
        if is_min == 1:
            return e_cmp(m, f, "lt", ev, cur)
        return e_cmp(m, f, "gt", ev, cur)
    if ty == "unknown":
        code: int = any_cmp_code("lt" if is_min == 1 else "gt")
        desc: int = e_const_int(m, f, any_desc_of(m.imports, ty))
        return e_call_rt(m, f, "pa_any_cmp", IR_BOOL, [e_const_int(m, f, code), ev, cur, desc, desc])
    return minmax_big_cmp(m, f, is_min, ev, cur)


def gen_minmax_key(m: IrMod, f: IrFn, env: Env, n: Node, is_min: int,
                   best: int, acc_ty: str) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    se: list[str] = [""]
    x: int = seq_as_list_lower(m, f, env, args[0], se)
    gi: int = gadd(m, "len", "unknown")
    e_load_global(m, f, gi, "unknown")
    keys: int = build_sort_keys_len(m, f, x, se[0])
    kindv: int = e_const_int(m, f, 0)
    descv: int = e_const_str(m, f, intern_str(m, ""))
    fv: int = 0
    if is_min == 0:
        fv = 1
    flagv: int = e_const_int(m, f, fv)
    v: int = e_call_rt(m, f, "pa_minmax_by_keys", acc_ty, [x, keys, kindv, descv, flagv])
    rc_temp_push_borrowed(m, f, v)
    return v


def gen_minmax_single(m: IrMod, f: IrFn, env: Env, n: Node, is_min: int,
                      best: int, acc_ty: str) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    seq_ty: str = expr_type(m, env, args[0])
    elem_ty: str = IR_INT if seq_ty == "tuple[]" else seq_elem_ty_l(m.imports, seq_ty)
    se: list[str] = [""]
    seq: int = seq_as_list_lower(m, f, env, args[0], se)
    conv_ty: str = "list[" + se[0] + "]"
    # str/bytes/dict/range materialize and run as list; list/tuple keep their type.
    if ty_is_list_ty(seq_ty) == 1 or ty_is_tuple_ty(seq_ty) == 1:
        conv_ty = seq_ty
    if ty_is_list_ty(conv_ty) == 0 and ty_is_tuple_ty(conv_ty) == 0:
        unsup("min/max iterable " + conv_ty)
    # -O2 SIMD reduce branch (opt_level>=2): int/bool list min/max call the runtime AVX2
    # reduce directly (float/str stay scalar to keep NaN/content comparison semantics;
    # dict/set/range do not materialize to list and skip this path). Placed after
    # evaluation (bytes/str materialization) and before scalar loop slot/block allocation.
    if (m.options.level >= 2 and (ty_is_list_ty(seq_ty) == 1 or seq_ty == "bytes")
            and (se[0] == IR_INT or se[0] == IR_BOOL)
            and (acc_ty == IR_INT or acc_ty == IR_BOOL)):
        sym_mm: str = "pa_list_min_i64"
        if is_min == 0:
            sym_mm = "pa_list_max_i64"
        return e_call_rt(m, f, sym_mm, acc_ty, [seq])
    # Scalar loop element loads skip bounds checks at -O2.
    unchk: int = opt_seq_unchk(m, seq_ty, conv_ty)
    seq_slot: int = fn_slot_new(f, conv_ty)
    store_gen_slot(m, f, seq_slot, seq, conv_ty)
    nv: int = e_len(m, f, seq)
    n_slot: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, n_slot, nv)
    empty: int = fn_new_block(f, "minmax.empty")
    nonempty: int = fn_new_block(f, "minmax.nonempty")
    done: int = fn_new_block(f, "minmax.done")
    zero: int = e_const_int(m, f, 0)
    is_empty: int = e_cmp(m, f, "eq", nv, zero)
    e_branch(m, f, is_empty, empty, nonempty)
    fn_switch(f, empty)
    ev1: int = e_const_str(m, f, intern_str(m, "ValueError"))
    msg: str = "min() iterable argument is empty"
    if is_min == 0:
        msg = "max() iterable argument is empty"
    ev2: int = e_const_str(m, f, intern_str(m, msg))
    e_call_rt_void(m, f, "pa_raise", [ev1, ev2])
    e_end_unreachable(m, f)
    fn_switch(f, nonempty)
    z2: int = e_const_int(m, f, 0)
    sv1: int = e_load_slot(m, f, seq_slot, conv_ty)
    first0: int = e_index_get_opt(m, f, sv1, z2, elem_ty, unchk)
    first: int = coerce(m, f, first0, elem_ty, acc_ty)
    store_gen_slot(m, f, best, first, acc_ty)
    idx_slot: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, idx_slot, e_const_int(m, f, 1))
    cond: int = fn_new_block(f, "minmax.cond")
    body: int = fn_new_block(f, "minmax.body")
    choose: int = fn_new_block(f, "minmax.choose")
    nxt: int = fn_new_block(f, "minmax.next")
    end: int = fn_new_block(f, "minmax.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    cv: int = e_load_slot(m, f, idx_slot, IR_INT)
    cv2: int = e_load_slot(m, f, n_slot, IR_INT)
    cc: int = e_cmp(m, f, "lt", cv, cv2)
    e_branch(m, f, cc, body, end)
    fn_switch(f, body)
    iv: int = e_load_slot(m, f, idx_slot, IR_INT)
    sv2: int = e_load_slot(m, f, seq_slot, conv_ty)
    ev: int = e_index_get_opt(m, f, sv2, iv, elem_ty, unchk)
    evc: int = coerce(m, f, ev, elem_ty, acc_ty)
    cur: int = e_load_slot(m, f, best, acc_ty)
    take: int = minmax_cmp(m, f, is_min, evc, cur, acc_ty)
    e_branch(m, f, take, choose, nxt)
    fn_switch(f, choose)
    store_gen_slot(m, f, best, evc, acc_ty)
    e_jump(m, f, nxt)
    fn_switch(f, nxt)
    iv2: int = e_load_slot(m, f, idx_slot, IR_INT)
    one: int = e_const_int(m, f, 1)
    nv2: int = e_bin(m, f, "add", iv2, one)
    e_store_slot(m, f, idx_slot, nv2)
    e_jump(m, f, cond)
    fn_switch(f, end)
    e_jump(m, f, done)
    fn_switch(f, done)
    return e_load_slot(m, f, best, acc_ty)


def gen_minmax_call(m: IrMod, f: IrFn, env: Env, n: Node, is_min: int) -> int:
    acc_ty: str = minmax_ret_ty(m, env, n)
    best: int = fn_slot_new(f, acc_ty)
    kind: int = minmax_args(m, env, n)
    if kind < 0:
        unsup("min/max form not modeled")
    args: list[Node] = maybe_grp(n, "args:")
    if kind == 1:
        return gen_minmax_key(m, f, env, n, is_min, best, acc_ty)
    if len(args) == 1:
        return gen_minmax_single(m, f, env, n, is_min, best, acc_ty)
    # Evaluate and pin every argument before the first comparison can raise.
    values: list[int] = []
    if acc_ty == "unknown":
        for j in range(len(args)):
            raw: int = eval_before_args(m, f, env, args[j], args, j + 1)
            values.append(coerce(m, f, raw, expr_type(m, env, args[j]), acc_ty))
    v0: int = values[0] if len(values) > 0 else gen_expr(m, f, env, args[0])
    t0: str = acc_ty if len(values) > 0 else expr_type(m, env, args[0])
    v0 = coerce(m, f, v0, t0, acc_ty)
    store_gen_slot(m, f, best, v0, acc_ty)
    i: int = 1
    while i < len(args):
        vi: int = values[i] if len(values) > 0 else gen_expr(m, f, env, args[i])
        ti: str = acc_ty if len(values) > 0 else expr_type(m, env, args[i])
        vi = coerce(m, f, vi, ti, acc_ty)
        cur: int = e_load_slot(m, f, best, acc_ty)
        take: int = minmax_cmp(m, f, is_min, vi, cur, acc_ty)
        choose: int = fn_new_block(f, "minmax.choose")
        nxt: int = fn_new_block(f, "minmax.next")
        e_branch(m, f, take, choose, nxt)
        fn_switch(f, choose)
        store_gen_slot(m, f, best, vi, acc_ty)
        e_jump(m, f, nxt)
        fn_switch(f, nxt)
        i += 1
    return e_load_slot(m, f, best, acc_ty)


def gen_type_attr_call(m: IrMod, f: IrFn, env: Env, n: Node, tname: str,
                       attr: str) -> int:
    # from_bytes/fromhex on type names (unbound method whitelist).
    args: list[Node] = maybe_grp(n, "args:")
    if tname == "int" and attr == "from_bytes":
        if len(args) < 1 or len(args) > 2:
            unsup("int.from_bytes argument count")
        bv: int = gen_expr(m, f, env, args[0])
        little: int = e_const_int(m, f, 0)
        if len(args) == 2:
            on: Node = args[1]
            order: str = ""
            if on.kind == "LEAF" and on.head[0:9] == "Constant(":
                inner: str = const_inner(on.head)
                if len(inner) > 1 and (inner[0] == chr(34) or inner[0] == chr(39)):
                    order = decode_str_inner(inner[1:len(inner) - 1])
            elif is_name_expr(on):
                order = head_args(on.head)
            if order != "big" and order != "little":
                unsup("int.from_bytes byteorder")
            if order == "little":
                little = e_const_int(m, f, 1)
            else:
                little = e_const_int(m, f, 0)
        return e_call_rt(m, f, "pa_int_from_bytes", IR_INT, [bv, little])
    if tname == "float" and attr == "fromhex":
        if len(args) != 1:
            unsup("float.fromhex argument count")
        sv: int = gen_expr(m, f, env, args[0])
        return e_call_rt(m, f, "pa_float_fromhex", IR_FLOAT, [sv])
    if tname == "bytes" and attr == "fromhex":
        if len(args) != 1:
            unsup("bytes.fromhex argument count")
        sv2: int = gen_expr(m, f, env, args[0])
        return e_call_rt(m, f, "pa_bytes_fromhex", "bytes", [sv2])
    if tname == "dict" and attr == "fromkeys":
        # dict.fromkeys(iterable[, value]).
        return gen_dict_fromkeys(m, f, env, n, dict_fromkeys_args(n))
    unsup("unbound method '" + tname + "." + attr + "()'")
    return 0


def type_attr_call_ty(m: IrMod, env: Env, fn0: Node, n: Node) -> str:
    # Static result type of a type-name method call; "" = not this path.
    base: Node = fn0.kids[0]
    if not is_name_expr(base):
        return ""
    tname: str = type_value_name(head_args(base.head))
    if tname == "":
        return ""
    attr: str = fn0.head[11:len(fn0.head) - 1]
    if tname == "int" and attr == "from_bytes":
        return IR_INT
    if tname == "float" and attr == "fromhex":
        return IR_FLOAT
    if tname == "bytes" and attr == "fromhex":
        return "bytes"
    if tname == "dict" and attr == "fromkeys":
        return dict_fromkeys_ret_ty(m, env, n)
    unsup("unbound method '" + tname + "." + attr + "()'")
    return ""


def zip_arg_elem_ty(m: IrMod, env: Env, arg: Node) -> str:
    if arg.kind == "SEQ" and arg.head == "List" and len(arg.kids) == 0:
        return "unknown"
    return seq_elem_ty_l(m.imports, expr_type(m, env, arg))

def builtin_misc_ty(m: IrMod, env: Env, n: Node, cnm: str) -> str:
    irt: str = instance_call_ret_ty(m, env, cnm)
    if irt != "":
        return irt
    if cnm == "isinstance":
        if isinstance_args(m, env, n) < 0:
            unsup("isinstance on non-static type domain")
        return IR_BOOL
    if cnm == "type":
        args: list[Node] = maybe_grp(n, "args:")
        if len(args) != 1:
            unsup("type argument count")
        if ty_tag_name(expr_type(m, env, args[0])) == "":
            unsup("type() of unmodeled type domain")
        return "type"
    if cnm == "id":
        return IR_INT
    if cnm == "input":
        return IR_STR
    if cnm == "tuple":
        return tuple_ctor_ret_ty(m, env, n)
    if cnm == "zip":
        args: list[Node] = maybe_grp(n, "args:")
        if len(args) == 1 and args[0].kind == "BIN" and args[0].head == "Starred":
            return "list[unknown]"
        if len(args) == 0:
            return "list[unknown]"
        zty: str = "list[tuple["
        iz: int = 0
        while iz < len(args):
            if iz > 0:
                zty += ", "
            zty += zip_arg_elem_ty(m, env, args[iz])
            iz += 1
        return zty + "]]"
    if cnm == "enumerate":
        ea: list[Node] = maybe_grp(n, "args:")
        if len(ea) < 1 or len(ea) > 2:
            unsup("enumerate argument count")
        # Element hole type of an empty list literal arg = unknown (empty literals get no
        # pending type; same as zip_arg_elem_ty).
        ee: str = "unknown"
        if len(ea[0].kids) > 0 or ea[0].kind != "SEQ" or ea[0].head != "List":
            ee = seq_elem_ty_l(m.imports, expr_type(m, env, ea[0]))
        return "list[tuple[int, " + ee + "]]"
    if cnm == "reversed":
        ra: list[Node] = maybe_grp(n, "args:")
        if len(ra) != 1:
            unsup("reversed argument count")
        re2: str = "unknown"
        if len(ra[0].kids) > 0 or ra[0].kind != "SEQ" or ra[0].head != "List":
            re2 = seq_elem_ty_l(m.imports, expr_type(m, env, ra[0]))
        return "list[" + re2 + "]"
    if cnm in ("min", "max"):
        return minmax_ret_ty(m, env, n)
    if cnm == "divmod":
        return divmod_ret_ty(m, env, n)
    # Remaining: bool()/hex()/oct()/bin().
    if cnm == "bool":
        argsb: list[Node] = maybe_grp(n, "args:")
        if len(argsb) > 1:
            unsup("bool argument count")
        return IR_BOOL
    if cnm in ("hex", "oct", "bin"):
        argsh: list[Node] = maybe_grp(n, "args:")
        if len(argsh) != 1:
            unsup(cnm + " argument count")
        return IR_STR
    if cnm in ("set", "frozenset"):
        return builtin_set_ty(m, env, n)
    # Explicit fixed-width integer casts cast_i8/.../cast_u64 (builtin cast_*).
    if cnm.startswith("cast"):
        return cast_ir_ty(cnm)
    mty: str = builtin_misc_ty_ext(m, env, n, cnm)
    if mty != "":
        return mty
    unsup("call to unknown function " + cnm)
    return ""


def gen_builtin_misc(m: IrMod, f: IrFn, env: Env, n: Node, cnm: str) -> int:
    if cnm == "isinstance":
        return gen_isinstance_call(m, f, env, n)
    if cnm == "type":
        return gen_type_call(m, f, env, n)
    if cnm == "zip":
        return gen_zip_call(m, f, env, n)
    if cnm == "min":
        return gen_minmax_call(m, f, env, n, 1)
    if cnm == "max":
        return gen_minmax_call(m, f, env, n, 0)
    if cnm == "divmod":
        return gen_divmod_call(m, f, env, n)
    if cnm == "bool":
        return gen_builtin_bool(m, f, env, n)
    if cnm == "hex":
        return gen_hex_oct_bin(m, f, env, n, 16)
    if cnm == "oct":
        return gen_hex_oct_bin(m, f, env, n, 8)
    if cnm == "bin":
        return gen_hex_oct_bin(m, f, env, n, 2)
    if cnm == "enumerate":
        return gen_enumerate_call(m, f, env, n)
    if cnm in ("set", "frozenset"):
        return gen_builtin_set(m, f, env, n)
    if cnm == "reversed":
        return gen_reversed_call(m, f, env, n)
    if cnm.startswith("cast"):
        return gen_cast_call(m, f, env, n, cnm)
    mex: int = gen_builtin_misc_ext(m, f, env, n, cnm)
    if mex >= 0:
        return mex
    unsup("call to unknown function " + cnm)
    return 0


# Instance __call__ invocation / tuple unpack assignment / implicit global scan.
def gen_instance_call_lower(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                            ci: Cls) -> int:
    # Call on a class-instance static type goes through __call__ vcall
    # (evaluate receiver first, then coerce args to params; heap result push_temp).
    # classmethod cls(...) is class construction, not instance __call__.
    cmv: int = cm_ctor_gen(m, f, env, n, fn0, ci)
    if cmv >= 0:
        return cmv
    if call_has_keywords(n) == 1:
        unsup("__call__ keyword argument")
    mi: int = cls_lk_find(ci, "__call__")
    if mi < 0:
        unsup("'" + ci.name + "' object is not callable")
    want: list[str] = ci.lk_ptys[mi]
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != len(want) - 1:
        unsup("__call__ argument count mismatch: " + ci.name)
    recv: int = gen_expr(m, f, env, fn0)
    argv: list[int] = [recv]
    i: int = 0
    while i < len(args):
        aw: str = want[i + 1]
        expw: str = m.expect
        m.expect = aw
        av: int = -1
        if aw == "big":
            av = gen_big_value(m, f, env, args[i])
        else:
            av = gen_expr(m, f, env, args[i])
        m.expect = expw
        aty: str = expr_type(m, env, args[i])
        if aty != aw:
            if not (aty == IR_BOOL and aw == IR_INT):
                unsup("__call__ argument type mismatch: " + ci.name)
        argv.append(av)
        i += 1
    rty: str = ci.lk_rets[mi]
    slot: int = ci.lk_slots[mi]
    res: int = e_vcall(m, f, slot, rty, argv)
    rc_method_result(m, f, res, rty)
    return res


def instance_call_ret_ty(m: IrMod, env: Env, cnm: str) -> str:
    # Static result type when a name binds to a class instance (__call__); "" = not this path.
    ty0: str = ""
    vi: int = env.find(cnm)
    if vi >= 0:
        ty0 = env.tys[vi]
    else:
        gi: int = gfind(m, cnm)
        if gi >= 0:
            ty0 = m.globals_t[gi]
    if ty0 == "":
        return ""
    ci: int = cls_find(m.imports, ty0)
    if ci < 0:
        return ""
    if env.class_receiver != "" and cnm == env.class_receiver:
        return ty0
    mi: int = cls_lk_find(m.imports.registry.items[ci], "__call__")
    if mi < 0:
        unsup("'" + ty0 + "' object is not callable")
    return m.imports.registry.items[ci].lk_rets[mi]


def indirect_call_ty(m: IrMod, env: Env, n: Node, fn0: Node) -> str:
    if fn0.kind == "BIN" and fn0.head == "Subscript":
        cty: str = expr_type(m, env, fn0)
        if cty in ("unknown", ""):
            # Unknown element domain (function/callable value from list[unknown]) -> dynamic call,
            # result unknown (same as the generic indirect-call path).
            return "unknown"
        ci: int = cls_find(m.imports, cty)
        if ci >= 0:
            mi: int = cls_lk_find(m.imports.registry.items[ci], "__call__")
            if mi < 0:
                unsup("'" + cty + "' object is not callable")
            rt: str = m.imports.registry.items[ci].lk_rets[mi]
            return rt if rt != "" else "unknown"
        pi: int = pymodcls_by_ty(m.imports, cty)
        if pi >= 0 and pymodcls_method_ret(m.imports, pi, "__call__") != "":
            return pymodcls_method_ret(m.imports, pi, "__call__")
    if expr_type(m, env, fn0) == "unknown":
        return "unknown"
    unsup("indirect call")
    return ""


def gen_tuple_unpack(m: IrMod, f: IrFn, env: Env, tg: Node, v: int, vty: str) -> None:
    # Tuple/list unpack assignment (Tuple target): per element, const.int(i) + index.get
    # then recursive assignment; element static type comes from the source sequence.
    k: int = len(tg.kids)
    v = unpack_source(m, f, v, vty, k)
    tuple_src: int = ty_is_tuple_ty(vty)
    list_src: bool = False
    ets: list[str] = []
    le: str = ""
    if tuple_src == 1:
        ets = m.semantic.types.tuple_elements(vty)
    elif ty_is_list_ty(vty) == 1:
        list_src = True
        le = m.semantic.types.list_element(vty)
        if le == "":
            le = "unknown"
    variadic: bool = False
    if tuple_src == 1 and len(ets) > 0 and ets[len(ets) - 1] == "...":
        variadic = True
    i: int = 0
    while i < k:
        et: str = "unknown"
        if tuple_src == 1:
            if variadic:
                et = ets[0]
            elif i < len(ets):
                et = ets[i]
        elif list_src:
            et = le
        iv: int = e_const_int(m, f, i)
        ev: int = e_index_get(m, f, v, iv, et)
        gen_assign_to(m, f, env, tg.kids[i], ev, et)
        if et == IR_EXC and tg.kids[i].head[0:5] == "Name(":
            exc_target: str = head_args(tg.kids[i].head)
            if not env_ann_has(env, exc_target) and (fn_slot_find(f, exc_target) >= 0 or f.idx == 0):
                env.set(exc_target, et)
        i += 1

def scan_add_target(tg: Node, out: list[str]) -> None:
    # hoist_globals target scan (including tuple unpack recursion).
    if tg.kind == "SEQ" and tg.head == "Tuple":
        i: int = 0
        while i < len(tg.kids):
            scan_add_target(tg.kids[i], out)
            i += 1
        return
    if not is_name_expr(tg):
        return
    nm: str = head_args(tg.head)
    i = 0
    while i < len(out):
        if out[i] == nm:
            return
        i += 1
    out.append(nm)


def infer_unpack_elem(m: IrMod, env: Env, tg: Node, ty: str) -> None:
    # Single-element unpack inference: bind the name; attribute/subscript subtargets bind no
    # local name (unpack_assign recurses into assign; write targets are checked during lowering).
    if tg.kind == "BIN" and (tg.head[0:11] == "Attribute(." or
                              tg.head == "Subscript"):
        return
    if not is_name_expr(tg):
        unsup("non-name assignment target")
    nm: str = head_args(tg.head)
    if env.find(nm) < 0:
        env.set(nm, ty)
    else:
        if ty == IR_EXC and env.get(nm) != IR_EXC and not env_ann_has(env, nm):
            env.set(nm, "unknown")
            return
        env.set(nm, infer_join(env.get(nm), ty))


def infer_tuple_targets(m: IrMod, env: Env, tg: Node, ty: str) -> None:
    ttys: list[str] = m.semantic.types.tuple_elements(ty)
    if ty == "unknown" or ty_is_list_ty(ty) == 1 or (len(ttys) == 2 and ttys[1] == "..."):
        le0: str = ttys[0] if ttys else m.semantic.types.list_element(ty)
        if le0 == "":
            le0 = "unknown"
        k0: int = 0
        while k0 < len(tg.kids):
            infer_unpack_elem(m, env, tg.kids[k0], le0)
            k0 += 1
        return
    if len(ttys) != len(tg.kids):
        unsup("tuple unpack arity mismatch: " + str(len(ttys)) + " vs " +
              str(len(tg.kids)) + " ty=" + ty)
    k: int = 0
    while k < len(tg.kids):
        infer_unpack_elem(m, env, tg.kids[k], ttys[k])
        k += 1


def hoist_add_target2(tg: Node, out: list[str]) -> None:
    # hoist_add_target implementation (including tuple unpack recursion; attribute/subscript targets bind no name).
    if tg.kind == "SEQ" and tg.head == "Tuple":
        i0: int = 0
        while i0 < len(tg.kids):
            hoist_add_target2(tg.kids[i0], out)
            i0 += 1
        return
    if not is_name_expr(tg):
        if tg.kind != "BIN" or (tg.head[0:11] != "Attribute(." and tg.head != "Subscript"):
            unsup("destructuring / non-name assignment target")
        return
    nm: str = head_args(tg.head)
    for item in out:
        if item == nm:
            return
    out.append(nm)


def instance_call_type(m: IrMod, env: Env, f: IrFn, fn0: Node) -> str:
    # Static class name when the callee is a class instance; "" = not the __call__ path.
    # Temporary instance call Made()(x): the callee is a construction/call expression;
    # if its static type is a class instance it also uses __call__ vcall.
    if fn0.kind == "CALL":
        bty_cc: str = ty_opt_strip(expr_type(m, env, fn0))
        if cls_find(m.imports, bty_cc) >= 0:
            return bty_cc
        return ""
    if is_name_expr(fn0):
        nm_ic: str = head_args(fn0.head)
        if (fn_slot_find(f, nm_ic) >= 0 or gfind(m, nm_ic) >= 0) and cls_find(m.imports, nm_ic) < 0:
            bty_ic: str = expr_type(m, env, fn0)
            if cls_find(m.imports, bty_ic) >= 0:
                return bty_ic
        return ""
    if fn0.kind == "BIN" and fn0.head == "Subscript":
        # Generic class subscript `C[int](...)` is construction, not instance __call__.
        if len(fn0.kids) == 2 and is_name_expr(fn0.kids[0]):
            if cls_find(m.imports, head_args(fn0.kids[0].head)) >= 0:
                return ""
        bty_i2: str = expr_type(m, env, fn0)
        if cls_find(m.imports, bty_i2) >= 0:
            return bty_i2
    return ""



def type_attr_target(fn0: Node) -> str:
    # Receiver type name of a type-name method call (int/float/bytes); "" = not this path.
    tb0: Node = fn0.kids[0]
    if is_name_expr(tb0):
        return type_value_name(head_args(tb0.head))
    return ""


def isinstance_unknown_probe(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # Runtime tag probe for isinstance(unknown, builtin type name)
    # (unknown branch; contract: PYADAMAS_TYPE_TAGS=0).
    # Returns -1 = not this path (caller uses static folding/fail-closed).
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 2:
        return -1
    if expr_type(m, env, args[0]) != "unknown":
        return -1
    tn: Node = args[1]
    if not is_name_expr(tn):
        return -1
    tag: str = head_args(tn.head)
    fnp: str = ""
    if tag == "str":
        fnp = "pa_is_str"
    elif tag in ("list", "tuple"):
        fnp = "pa_is_seq"
    elif tag == "dict":
        fnp = "pa_is_dict"
    elif tag == "complex":
        fnp = "pa_is_complex"
    elif tag == "float":
        fnp = "pa_any_is_float"
    if fnp == "":
        return -1
    obj: int = gen_expr(m, f, env, args[0])
    return e_call_rt(m, f, fnp, IR_BOOL, [obj])

# bool()/hex()/oct()/bin() builtin calls.
def gen_to_bool(m: IrMod, f: IrFn, v: int, from_ty: str) -> int:
    # convert_to(v, from, bool): bool identity/big/complex/unknown use rt, the rest one convert.
    if from_ty == IR_BOOL:
        return v
    if from_ty == "big":
        return e_call_rt(m, f, "pa_big_truth", IR_BOOL, [v])
    if from_ty == "complex":
        return e_call_rt(m, f, "pa_complex_truth", IR_BOOL, [v])
    if from_ty == "unknown" or numeric_optional(m, from_ty):
        return e_call_rt(m, f, "pa_truth_unknown", IR_BOOL, [v])
    if ty_is_cls(m.imports, from_ty) or pymodcls_is_ty(m.imports, from_ty) or natcls_is_ty(from_ty):
        return class_bool_value(m, f, v, from_ty)
    return builder_def(m, f, IR_BOOL, rec_unary("convert", v))


def gen_builtin_bool(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 1:
        unsup("bool argument count")
    if not args:
        return e_const_int_ty(m, f, 0, IR_BOOL)
    at: str = expr_type(m, env, args[0])
    av: int = gen_expr(m, f, env, args[0])
    return gen_to_bool(m, f, av, at)


def gen_hex_oct_bin(m: IrMod, f: IrFn, env: Env, n: Node, base: int) -> int:
    # hex/bin/oct: big -> big_to_base, u64 -> uint_to_base, else coerce int -> int_to_base.
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("hex/oct/bin argument count")
    at: str = expr_type(m, env, args[0])
    av: int = gen_expr(m, f, env, args[0])
    fn: str = ""
    if at == "big":
        fn = "pa_big_to_base"
    elif at == "u64":
        fn = "pa_uint_to_base"
    elif is_fixed_wide_ty(at):
        # Narrow fixed-width -> coerce to int (slot already holds canonical value, no instruction) -> signed
        # variant (only U64 is unsigned).
        av = coerce(m, f, av, at, IR_INT)
        fn = "pa_int_to_base"
    elif at == IR_INT or at == IR_BOOL:
        fn = "pa_int_to_base"
    elif at == IR_FLOAT:
        # Coerce first (float->int one convert) then emit const base
        # (IR order: expr -> convert -> const.int base -> call).
        av = explicit_convert(m, f, av, at, IR_INT)
        fn = "pa_int_to_base"
    else:
        unsup("hex/oct/bin of " + at)
    bv: int = e_const_int(m, f, base)
    rv: int = e_call_rt(m, f, fn, IR_STR, [av, bv])
    rc_temp_push_borrowed(m, f, rv)
    return rv


# enumerate() (expression form plus for-header direct-take specialization).
