# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


def emit_param_prolog(m: IrMod, f: IrFn) -> None:
    # inc_params: at entry, for each heap param in order emit `load.slot + pa_rc_inc`;
    # read-only params later have this pair removed by finalize_param_borrows (leaving a
    # load-only vreg hole), written params keep it. Both forms consume one vreg; numbering must match.
    f.param_slots = f.params
    i: int = 0
    while i < len(f.param_ty):
        if is_heap(m.imports, f.param_ty[i]) == 1:
            if param_slot_stored(f, f.params[i]):
                lv: int = e_load_slot(m, f, f.params[i], f.param_ty[i])
                rc_inc(m, f, lv)
            else:
                fn_alloc(f)
        elif ty_union_domain(f.param_ty[i]) == 1:
            # Unknown params are owned by the param slot (unknown branch of inc_params):
            # entry always retains (finalize_param_borrows only removes the heap form),
            # exit release_slots emits dec_unknown + zero by owned.
            # Explicit union types (TyKind::Unknown + member table) are also in the unknown
            # domain and take the same branch (narrow_walrus_isinstance etc.).
            # load.slot IR type uses the param's own text (union params emit "A | B";
            # plain unknown params stay "unknown").
            lvu: int = e_load_slot(m, f, f.params[i], f.param_ty[i])
            rc_inc_unknown(m, f, lvu)
            f.ownership.acquire(f.params[i])
        i += 1


def collect_global_names(stmts: list[Node], out: list[str]) -> None:
    # Global declarations in a function body: these names must not be hoisted as locals
    # (same as typecheck hoist_globals). Used only to exclude global names from local slots.
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LEAF" and st.head[0:7] == "Global ":
            j: int = 0
            while j < len(st.imp_names):
                nmg: str = st.imp_names[j]
                v: int = 0
                foundg: bool = False
                while v < len(out):
                    if out[v] == nmg:
                        foundg = True
                    v += 1
                if not foundg:
                    out.append(nmg)
                j += 1
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:":
                    collect_global_names(st.groups[j].kids, out)
                j += 1
        elif k == "WHILE":
            collect_global_names(grp(st, "body:"), out)
            og: list[Node] = maybe_grp(st, "orelse:")
            if og:
                collect_global_names(og, out)
        elif k == "FOR":
            collect_global_names(grp(st, "body:"), out)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if og2:
                collect_global_names(og2, out)
        elif k == "TRY":
            collect_global_names(grp(st, "body:"), out)
            j = 0
            while j < len(st.groups):
                if st.groups[j].label[0:7] == "except ":
                    collect_global_names(st.groups[j].kids, out)
                elif st.groups[j].label == "finally:":
                    collect_global_names(st.groups[j].kids, out)
                j += 1
            collect_global_names(st.elsebody, out)
        i += 1


def gen_range_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # -O0 instruction order for range():
    #   start=const0 -> eval arg0 -> step=const1 -> (2+ args rotate start/stop) ->
    #   eval step for 3 args; finally pa_range_new(start, stop, step) (push_temp).
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 3:
        unsup("range() 参数个数")
    start: int = e_const_int(m, f, 0)
    stop: int = gen_expr(m, f, env, args[0])
    at0: str = expr_type(m, env, args[0])
    stop = coerce(m, f, stop, at0, IR_INT)
    step: int = e_const_int(m, f, 1)
    if len(args) >= 2:
        start = stop
        stop = gen_expr(m, f, env, args[1])
        at1: str = expr_type(m, env, args[1])
        stop = coerce(m, f, stop, at1, IR_INT)
    if len(args) == 3:
        step = gen_expr(m, f, env, args[2])
        at2: str = expr_type(m, env, args[2])
        step = coerce(m, f, step, at2, IR_INT)
    v: int = e_call_rt(m, f, "pa_range_new", "range[int]", [start, stop, step])
    rc_temp_push_borrowed(m, f, v)
    return v


# A numeric payload has no spare null sentinel. Keep homogeneous defaults
# static, but join missing or heterogeneous results in the dynamic domain.
def dict_mixed_default(m: IrMod, env: Env, args: list[Node], vt: str) -> bool:
    if not m.policy.dynamic_values or len(args) != 2 or vt == "unknown":
        return False
    dt: str = expr_type(m, env, args[1])
    if dt == vt or (dt == IR_NONE and is_heap(m.imports, vt) == 1):
        return False
    return vt in (IR_INT, IR_BOOL, IR_FLOAT, IR_STR, "bytes")


def dict_dynamic_result(m: IrMod, f: IrFn, env: Env, args: list[Node], vt: str,
                        base: int, key: int, op: str) -> int:
    fallback: int = e_call_rt(m, f, "pa_dyn_none", "unknown", []) if len(args) == 1 else -1
    if len(args) == 2:
        fallback = gen_expr(m, f, env, args[1])
        pin_borrow(m, f, fallback)
        fallback = coerce(m, f, fallback, expr_type(m, env, args[1]), "unknown")
    flags: int = -1 if is_heap(m.imports, vt) == 1 else dynamic_scalar_flags(vt)
    value: int = e_call_rt(m, f, op, "unknown", [base, key, fallback, e_const_int(m, f, flags)])
    rc_temp_push_unknown(m, f, value)
    return value


def dict_scalar_join(m: IrMod, env: Env, args: list[Node], vt: str) -> bool:
    if len(args) == 1:
        return m.policy.dynamic_values and vt in (IR_INT, IR_BOOL, IR_FLOAT)
    return dict_mixed_default(m, env, args, vt)


def dict_get_ty(m: IrMod, env: Env, n: Node, bty: str) -> str:
    ad: list[Node] = maybe_grp(n, "args:")
    if dict_scalar_join(m, env, ad, m.semantic.types.dict_value(bty)):
        return "unknown"
    if len(ad) == 1:
        return m.semantic.types.dict_value(bty) + " | None"
    if len(ad) != 2:
        unsup("dict.get 参数个数")
    return m.semantic.types.dict_value(bty)


def gen_dict_get(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, bty: str) -> int:
    # Evaluate recv first; key/default coerce to the dict key/value types;
    # one arg -> pa_dict_get_opt(recv, key), two args ->
    # pa_dict_get_or(recv, key, default).
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1 and len(args) != 2:
        unsup("dict.get 参数个数")
    kt: str = m.semantic.types.dict_key(bty)
    vt: str = m.semantic.types.dict_value(bty)
    base: int = eval_before_args(m, f, env, fn0.kids[0], args, 0)
    kty: str = expr_type(m, env, args[0])
    decl_cross_guard(kty, kt, "dict.get key")
    kv: int = eval_before_args(m, f, env, args[0], args, 1)
    kv = coerce_receiver(m, f, kv, kty, kt)
    if dict_scalar_join(m, env, args, vt):
        return dict_dynamic_result(m, f, env, args, vt, base, kv, "pa_dict_get_scalar")
    if len(args) == 1:
        return e_call_rt(m, f, "pa_dict_get_opt", vt + " | None", [base, kv])
    dty: str = expr_type(m, env, args[1])
    dv: int = gen_expr(m, f, env, args[1])
    dv = coerce_receiver(m, f, dv, dty, vt)
    return e_call_rt(m, f, "pa_dict_get_or", vt, [base, kv, dv])


def bytes_method_ret_ty(attr: str) -> str:
    # Return type for bytes methods (bytes methods reuse str's StrOp opcodes at
    # the byte level; only the result is typed bytes).
    if attr in ("hex", "decode"):
        return IR_STR
    if (attr == "upper" or attr == "lower" or attr == "capitalize" or
            attr == "title" or attr == "swapcase" or attr == "strip" or
            attr == "lstrip" or attr == "rstrip" or attr == "replace" or
            attr == "join"):
        return "bytes"
    if attr == "split":
        return "list[bytes]"
    if attr in ("find", "rfind", "rindex", "index", "count"):
        return IR_INT
    if attr in ("isascii", "startswith", "endswith"):
        return IR_BOOL
    unsup("bytes method ." + attr)
    return ""


def bm_arity(attr: str, args: list[Node], lo: int, hi: int) -> None:
    if len(args) < lo or len(args) > hi:
        unsup("bytes." + attr + " arity")


def bm_arg_bytes(m: IrMod, f: IrFn, env: Env, args: list[Node], i: int,
                 attr: str) -> int:
    if i >= len(args):
        unsup("bytes." + attr + " missing bytes argument")
    t: str = expr_type(m, env, args[i])
    if t != IR_STR and t != "bytes":
        unsup("bytes." + attr + " bytes argument type")
    return gen_expr(m, f, env, args[i])


def bm_arg_int(m: IrMod, f: IrFn, env: Env, args: list[Node], i: int,
               dflt: int, attr: str) -> int:
    if i >= len(args):
        return e_const_int(m, f, dflt)
    t: str = expr_type(m, env, args[i])
    if t != IR_INT and t != IR_BOOL:
        unsup("bytes." + attr + " int argument type")
    return coerce(m, f, gen_expr(m, f, env, args[i]), t, IR_INT)


def emit_bytes_method(m: IrMod, f: IrFn, recv: int, op: int, ret: str,
                      a0: int, a1: int, a2: int) -> int:
    # Emit helper for bytes methods: same shape as emit_str_method,
    # but calls pa_bytes_method (missing args filled with const 0).
    opv: int = e_const_int(m, f, op)
    if a0 < 0:
        a0 = e_const_int(m, f, 0)
    if a1 < 0:
        a1 = e_const_int(m, f, 0)
    if a2 < 0:
        a2 = e_const_int(m, f, 0)
    v: int = e_call_rt(m, f, "pa_bytes_method", ret, [recv, opv, a0, a1, a2])
    if is_heap(m.imports, ret) == 1:
        rc_temp_push_borrowed(m, f, v)
    return v


def gen_bytes_method_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                          attr: str) -> int:
    # Bytes method surface (op codes share str's StrOp values).
    # decode is handled earlier by the existing branch in call_a.
    args: list[Node] = maybe_grp(n, "args:")
    ret: str = bytes_method_ret_ty(attr)
    if attr == "hex":
        bm_arity(attr, args, 0, 0)
        recvh: int = gen_expr(m, f, env, fn0.kids[0])
        vh: int = e_call_rt(m, f, "pa_bytes_hex", IR_STR, [recvh])
        rc_temp_push_borrowed(m, f, vh)
        return vh
    if (attr == "upper" or attr == "lower" or attr == "capitalize" or
            attr == "title" or attr == "swapcase"):
        bm_arity(attr, args, 0, 0)
        op0: int = 0
        if attr == "lower":
            op0 = 1
        elif attr == "capitalize":
            op0 = 21
        elif attr == "title":
            op0 = 22
        elif attr == "swapcase":
            op0 = 36
        recv0: int = gen_expr(m, f, env, fn0.kids[0])
        return emit_bytes_method(m, f, recv0, op0, ret, -1, -1, -1)
    if attr in ("strip", "lstrip", "rstrip"):
        bm_arity(attr, args, 0, 1)
        base: int = 2
        if attr == "lstrip":
            base = 3
        elif attr == "rstrip":
            base = 4
        recv1: int = gen_expr(m, f, env, fn0.kids[0])
        if not args:
            return emit_bytes_method(m, f, recv1, base, ret, -1, -1, -1)
        chars: int = bm_arg_bytes(m, f, env, args, 0, attr)
        return emit_bytes_method(m, f, recv1, base + 3, ret, chars, -1, -1)
    if attr == "replace":
        bm_arity(attr, args, 2, 3)
        recv2: int = gen_expr(m, f, env, fn0.kids[0])
        old: int = bm_arg_bytes(m, f, env, args, 0, attr)
        nw: int = bm_arg_bytes(m, f, env, args, 1, attr)
        cnt: int = bm_arg_int(m, f, env, args, 2, -1, attr)
        return emit_bytes_method(m, f, recv2, 11, ret, old, nw, cnt)
    if attr == "split":
        bm_arity(attr, args, 0, 2)
        recv3: int = gen_expr(m, f, env, fn0.kids[0])
        if not args:
            return emit_bytes_method(m, f, recv3, 8, ret, -1, -1, -1)
        sep: int = bm_arg_bytes(m, f, env, args, 0, attr)
        mx: int = bm_arg_int(m, f, env, args, 1, -1, attr)
        return emit_bytes_method(m, f, recv3, 9, ret, sep, mx, -1)
    if attr in ("find", "rfind", "rindex", "index"):
        bm_arity(attr, args, 1, 3)
        opf: int = 12
        if attr == "rfind":
            opf = 13
        elif attr == "rindex":
            opf = 35
        elif attr == "index":
            opf = 47
        recv4: int = gen_expr(m, f, env, fn0.kids[0])
        sub: int = bm_arg_bytes(m, f, env, args, 0, attr)
        st4: int = bm_arg_int(m, f, env, args, 1, 0, attr)
        en4: int = bm_arg_int(m, f, env, args, 2, 9223372036854775807, attr)
        return emit_bytes_method(m, f, recv4, opf, ret, sub, st4, en4)
    if attr == "isascii":
        bm_arity(attr, args, 0, 0)
        recv5: int = gen_expr(m, f, env, fn0.kids[0])
        return emit_bytes_method(m, f, recv5, 34, ret, -1, -1, -1)
    if attr == "count":
        bm_arity(attr, args, 1, 3)
        recv6: int = gen_expr(m, f, env, fn0.kids[0])
        sub6: int = bm_arg_bytes(m, f, env, args, 0, attr)
        st6: int = bm_arg_int(m, f, env, args, 1, 0, attr)
        en6: int = bm_arg_int(m, f, env, args, 2, 9223372036854775807, attr)
        return emit_bytes_method(m, f, recv6, 16, ret, sub6, st6, en6)
    if attr in ("startswith", "endswith"):
        bm_arity(attr, args, 1, 1)
        op7: int = 14
        if attr == "endswith":
            op7 = 15
        recv7: int = gen_expr(m, f, env, fn0.kids[0])
        pfx: int = bm_arg_bytes(m, f, env, args, 0, attr)
        return emit_bytes_method(m, f, recv7, op7, ret, pfx, -1, -1)
    if attr == "join":
        bm_arity(attr, args, 1, 1)
        oty_j: str = expr_type(m, env, args[0])
        if ty_is_list_ty(oty_j) == 0 and ty_is_tuple_ty(oty_j) == 0:
            unsup("bytes.join() argument type " + oty_j)
        recv8: int = gen_expr(m, f, env, fn0.kids[0])
        parts: int = gen_expr(m, f, env, args[0])
        return emit_bytes_method(m, f, recv8, 10, ret, parts, -1, -1)
    unsup("bytes method ." + attr)
    return 0


def pymod_box_unknown_float_args(m: IrMod, f: IrFn, params: list[str],
                                 hasv: list[int], atys: list[str],
                                 argv: list[int]) -> None:
    # Final bind_args pass (after defaults): float args for unknown params
    # are boxed in the unknown domain (CPYFLOAT box + RcTempUnknown, statement cleanup frees it).
    i: int = 0
    j: int = 0
    while i < len(params):
        if params[i] != "*":
            if hasv[i] == 1 and params[i] == "unknown" and atys[i] == IR_FLOAT:
                v: int = e_call_rt(m, f, "pa_any_from_f64", "unknown", [argv[j]])
                rc_temp_push_unknown(m, f, v)
                fresh_add(f, v)
                argv[j] = v
            j += 1
        i += 1

# Key-table mechanism for sorted(key=) / list.sort(key=).
# Build a key table (list[key type]) element-wise with the key
# function, then pass it to pa_list_sorted_by /
# pa_list_sort_by_inplace for runtime sorting (the key table is temp-stack managed).
def sk_str_op_of(key_node: Node, et: str) -> int:
    # Bound methods on a type name such as key=str.lower: emit a StrMethod call
    # (StrOp encoding; str elements only).
    if et != IR_STR:
        return -1
    if not is_attribute_expr(key_node):
        return -1
    if len(key_node.kids) != 1 or key_node.kids[0].kind != "LEAF":
        return -1
    if key_node.kids[0].head[0:5] != "Name(":
        return -1
    if head_args(key_node.kids[0].head) != "str":
        return -1
    op: str = key_node.head[11:len(key_node.head) - 1]
    if op == "upper":
        return 0
    if op == "lower":
        return 1
    if op == "strip":
        return 2
    if op == "lstrip":
        return 3
    if op == "rstrip":
        return 4
    if op == "capitalize":
        return 21
    if op == "title":
        return 22
    if op == "swapcase":
        return 36
    return -1


def sk_builtin_of(m: IrMod, env: Env, key_node: Node) -> int:
    # key=len / key=abs: builtins have no closure object, so emit a special path (no call).
    if not is_name_expr(key_node):
        return 0
    nm: str = head_args(key_node.head)
    if nm not in ("len", "abs"):
        return 0
    if fn_find(m, nm) > 0:
        return 0
    if env.find(nm) >= 0:
        return 0
    if nm == "len":
        return 1
    return 2


def sk_key_info(m: IrMod, env: Env, key_node: Node, et: str, out: list[str]) -> None:
    # out = [key type, key function param type, str method op (-1 none), builtin flag 0/1/2].
    sop: int = sk_str_op_of(key_node, et)
    if sop >= 0:
        out[0] = IR_STR
        out[1] = IR_STR
        out[2] = str(sop)
        out[3] = "0"
        return
    b: int = sk_builtin_of(m, env, key_node)
    out[3] = str(b)
    if b == 1:
        out[0] = IR_INT
        out[1] = "unknown"
        return
    if b == 2:
        if et == IR_FLOAT:
            out[0] = IR_FLOAT
        else:
            out[0] = IR_INT
        out[1] = et
        return
    fty: str = expr_type(m, env, key_node)
    parts: list[str] = m.semantic.types.signature(fty)
    if len(parts) != 2:
        unsup("sorted 'key' must be a function taking one argument")
    out[0] = parts[1]
    out[1] = parts[0]
    # Identity lambda (key=lambda x: x) has key domain = sequence element domain. Lambda
    # params are not inferred from call sites, so expr_type degrades to unknown (key compare
    # uses machine words, sorting u64 as signed); the identity body's key type is necessarily
    # the element domain, so use et directly. Never guess for non-identity bodies.
    if out[0] == "unknown":
        ident: bool = False
        if is_name_expr(key_node):
            knm: str = head_args(key_node.head)
            if knm.find("__pyadamas$lambda_") == 0:
                kfi: int = fn_find(m, knm)
                if kfi > 0 and kfi - 1 < len(m.fn_nodes):
                    kps: list[str] = m.fn_info[kfi - 1].params
                    kbd: list[Node] = maybe_grp(m.fn_nodes[kfi - 1], "body:")
                    kpn: list[str] = abi_param_names(m.fn_nodes[kfi - 1])
                    if len(kpn) == 1 and len(kbd) == 1:
                        kb: Node = kbd[0]
                        if kb.head == "Return" and len(kb.kids) == 1:
                            ke: Node = kb.kids[0]
                            if (is_name_expr(ke) and
                                    head_args(ke.head) == kpn[0]):
                                ident = True
        if ident:
            out[0] = et
            out[1] = et


def sk_seq_elem_ty(scope_ctx: PyImportContext, ty: str) -> str:
    # Element type of sorted input: list takes its element; homogeneous fixed tuple takes the first
    # element domain (seq_as_list elem_out; runtime tuple and list share representation).
    if ty_is_list_ty(ty) == 1:
        return scope_ctx.semantic.types.list_element(ty)
    if ty_is_tuple_ty(ty) == 1:
        ets: list[str] = scope_ctx.semantic.types.tuple_elements(ty)
        e0: str = ""
        i: int = 0
        while i < len(ets):
            t: str = ets[i]
            if t == "...":
                i += 1
                continue
            if e0 == "":
                e0 = t
            elif e0 != t:
                return "unknown"
            i += 1
        return e0
    return ""


def fn_fty(m: IrMod, fi: int) -> str:
    return fn_signature_text(m, fi, m.fn_info[fi - 1].abi_return)


def fn_signature_text(m: IrMod, fi: int, result_ty: str) -> str:
    # Function type text (type_name rules):
    # positional params carry =? default marker; kwonly inserts "*,"; *args -> "*T"; **kwargs -> "**T".
    # @contextmanager: the decorated name's type is the wrapper signature
    # (*args unknown -> _GeneratorContextManager).
    if cm_func_has(m, fi) == 1:
        return cm_wrap_ty()
    meta: list[int] = fn_meta(m, fi)
    ps: list[str] = meth_abi_order(m.fn_info[fi - 1].params, meta)
    npos: int = meta[0]
    nkw: int = meta[1]
    hv: int = meta[2]
    hk: int = meta[3]
    pdefs: list[int] = meta[4:len(meta)]
    s: str = "func("
    first: bool = True
    i: int = 0
    while i < npos:
        if not first:
            s += ", "
        ptxt: str = ps[i]
        if ptxt == "":
            ptxt = "unknown"
        s += ptxt
        if pdefs[i] == 1:
            s += "=?"
        first = False
        i += 1
    if nkw > 0:
        if not first:
            s += ", "
        s += "*"
        first = False
        i = 0
        while i < nkw:
            s += ", "
            ktxt: str = ps[npos + i]
            if ktxt == "":
                ktxt = "unknown"
            s += ktxt
            if pdefs[npos + i] == 1:
                s += "=?"
            i += 1
    if hv == 1:
        if not first:
            s += ", "
        s += "*"
        s += m.semantic.types.list_element(ps[npos + nkw])
        first = False
    if hk == 1:
        if not first:
            s += ", "
        s += "**"
        din: str = dict_inner_ty(ps[npos + nkw + hv])
        p: int = din.find(", ")
        if p >= 0:
            s += din[p + 2:len(din)]
        else:
            s += "unknown"
        first = False
    s += ") -> "
    # When FuncInfo.ret is null (no annotation and no return), the type text
    # uses None (the ABI return type is unknown).
    if fi - 1 < len(m.fn_info) and m.fn_info[fi - 1].implicit_none:
        s += IR_NONE
    else:
        s += result_ty
    return s


def builtin_name_shadowed(m: IrMod, env: Env, nm: str) -> bool:
    # Name is shadowed by a user function/local slot/global binding; checks only env and
    # function table, avoiding misreading synthetic len/abs globals (gadd) as user bindings.
    if fn_find(m, nm) > 0:
        return True
    return env.find(nm) >= 0


def user_name_bound(m: IrMod, f: IrFn, env: Env, nm: str) -> bool:
    # User-binding check at a name call site (same as builtin_name_shadowed, plus local slots).
    if fn_find(m, nm) > 0:
        return True
    if fn_slot_find(f, nm) >= 0:
        return True
    return env.find(nm) >= 0


def shadowed_call_ret_ty(m: IrMod, env: Env, n: Node, fn0: Node, cnm: str) -> str:
    # Call result type after a user binding shadows a builtin name (dispatch order matches gen_call_bound_name).
    fi_g: int = fn_find(m, cnm)
    if (fi_g > 0 and m.fn_gen[fi_g - 1] == 1 and env.find(cnm) < 0 and
            cm_func_has(m, fi_g) == 0):
        return m.semantic.call_type(fi_g - 1)
    vfty: str = value_func_ty(m, env, cnm)
    if vfty != "":
        result_id: int = m.semantic.types.resolve(vfty).result
        if result_id < 0:
            unsup("call of non-function value " + cnm)
        return m.semantic.types.nodes[result_id].text
    fi: int = fn_find(m, cnm)
    if env.find(cnm) >= 0 or gfind(m, cnm) >= 0:
        pci_c: int = pymodcls_by_ty(m.imports, expr_type(m, env, fn0))
        if pci_c >= 0:
            row_c: int = pymodcls_method_row(m.imports, pci_c, "__call__")
            if row_c >= 0:
                if m.imports.methods[row_c].signature.ret != "":
                    return m.imports.methods[row_c].signature.ret
    if fi > 0:
        return m.semantic.call_type(fi - 1)
    if name_val_ty(m, env, cnm) == "unknown":
        return "unknown"
    if is_exc_name(cnm):
        return cnm
    return builtin_misc_ty(m, env, n, cnm)


def sk_build_keys(m: IrMod, f: IrFn, env: Env, seq: int, et: str, key_node: Node,
                  kret: str, pty: str, sop: int, bkind: int) -> int:
    # build_sort_keys: key table list[kret] (fill kind from list_kind_filled).
    # Evaluate the key function value first: builtin len/abs also emit this dead instruction (-O0 byte-exact order).
    fnv: int = -1
    if sop < 0:
        if bkind == 1:
            gil: int = gadd(m, "len", "unknown")
            e_load_global(m, f, gil, "unknown")
        elif bkind == 2:
            gia: int = gadd(m, "abs", "unknown")
            e_load_global(m, f, gia, "unknown")
        else:
            fnv = gen_expr(m, f, env, key_node)
    keys_ty: str = "list[" + kret + "]"
    kfill: int = list_kind_filled_ty(m.imports, keys_ty)
    z0: int = e_const_int(m, f, 0)
    kf: int = e_const_int(m, f, kfill)
    keys: int = e_call_rt(m, f, "pa_list_new", keys_ty, [z0, kf])
    rc_temp_push(m, f, keys)
    idx: int = fn_slot_new(f, IR_INT)
    z1: int = e_const_int(m, f, 0)
    e_store_slot(m, f, idx, z1)
    nv: int = e_len(m, f, seq)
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
    ev: int = e_index_get(m, f, seq, iv2, et)
    ev = coerce(m, f, ev, et, pty)
    kv: int = 0
    if sop >= 0:
        opv: int = e_const_int(m, f, sop)
        z2: int = e_const_int(m, f, 0)
        z3: int = e_const_int(m, f, 0)
        z4: int = e_const_int(m, f, 0)
        kv = e_call_rt(m, f, "pa_str_method", IR_STR, [ev, opv, z2, z3, z4])
    elif bkind == 1:
        kv = e_len(m, f, ev)
    elif bkind == 2:
        if kret == IR_FLOAT:
            kv = e_call_rt(m, f, "pa_math_fabs", IR_FLOAT, [ev])
        else:
            kv = e_call_rt(m, f, "pa_abs_i64", IR_INT, [ev])
    else:
        # devirt_module rewrites indirect calls with a unique global function value and
        # matching arg/return ABI to call.direct (the load.global evaluating the key function
        # stays as a dead instruction). Use the same criterion to pick a direct call.
        kfidx: int = -1
        if is_name_expr(key_node):
            knm: str = head_args(key_node.head)
            kfi: int = fn_find(m, knm)
            if (m.identity.entry == 1 and kfi > 0 and gfind(m, knm) >= 0 and et == pty and
                    kret == m.fn_info[kfi - 1].abi_return and m.fn_async[kfi - 1] == 0 and
                    m.fn_gen[kfi - 1] == 0):
                kfidx = m.fn_expected[kfi - 1] + m.fn_async[kfi - 1]
        if kfidx >= 0:
            kv = e_call_direct(m, f, kfidx, kret, [ev])
        else:
            kv = e_call_ind(m, f, fnv, kret, [ev])
        if kret == "unknown":
            rc_temp_push_unknown(m, f, kv)
        elif is_heap(m.imports, kret) == 1:
            rc_temp_push(m, f, kv)
    owned: int = take_owned_fresh(m, f, kv, kret, kret)
    store_list_elem_pa(m, f, keys, keys_ty, kv, kret, owned)
    hv: int = e_const_int(m, f, heap_arg_of(m.imports, kret))
    e_call_rt_void(m, f, "pa_list_append", [keys, kv, hv])
    iv3: int = e_load_slot(m, f, idx, IR_INT)
    one: int = e_const_int(m, f, 1)
    nv2: int = e_bin(m, f, "add", iv3, one)
    e_store_slot(m, f, idx, nv2)
    e_jump(m, f, cond)
    fn_switch(f, end)
    return keys


# Full argument binding at user function call sites.
# Positional args evaluate in order (extras pack into *args); keyword args bind by param name
# (unknown names go to **kwargs); missing positional/kwonly params fill from defaults;
# finally each arg coerces to the ABI param type.
def call_default_node(m: IrMod, fi: int, idx: int) -> Node:
    # idx is the ABI param index (pos or kwonly); returns an empty Node when there is no default.
    n: Node = m.fn_nodes[fi - 1]
    meta: list[int] = fn_meta(m, fi)
    npos: int = meta[0]
    nkw: int = meta[1]
    hv: int = meta[2]
    hk: int = meta[3]
    pdefs: list[int] = meta[4:len(meta)]
    if idx < npos:
        if pdefs[idx] == 0:
            return Node()
        nd: int = len(n.defaults)
        di: int = idx - (npos - nd)
        if di < 0 or di >= nd:
            return Node()
        return n.defaults[di]
    kj: int = idx - npos
    if pdefs[idx] == 0:
        return Node()
    cnt: int = 0
    ki: int = 0
    while ki < kj:
        if pdefs[npos + ki] == 1:
            cnt += 1
        ki += 1
    if cnt < len(n.kw_defaults):
        return n.kw_defaults[cnt]
    return Node()


def call_emit_default(m: IrMod, f: IrFn, env: Env, n: Node, pname: str, want: str) -> list[str]:
    # Emit an argument default (available subset: literal constants / module-level global names).
    # Returns [vreg, static type]; unemittable forms fail closed.
    out: list[str] = ["", ""]
    if n.kind == "":
        unsup("missing required argument '" + pname + "'")
    aty: str = expr_type(m, env, n)
    av: int = gen_expr(m, f, env, n)
    out[0] = str(av)
    out[1] = aty
    return out


def gen_call_bind(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, fi: int,
                  cnm: str, spawn: int, force_ind: int = 0) -> int:
    # bind_args: evaluate callee first, then positional args, keyword args, defaults, coerce.
    meta: list[int] = fn_meta(m, fi)
    want: list[str] = meth_abi_order(m.fn_info[fi - 1].params, meta)
    pn: list[str] = meth_abi_order(fn_pnames_of(m, fi), meta)
    npos: int = meta[0]
    nkw: int = meta[1]
    hv: int = meta[2]
    hk: int = meta[3]
    callee: int = gen_expr(m, f, env, fn0)
    pins: list[int] = []
    if force_ind == 1:
        pin_argument(m, f, callee, pins)
        remember_choices(m, f, cnm, fi, callee)
    nb: int = npos + nkw
    pending: list[int] = []
    bound: list[int] = []
    bty: list[str] = []
    i: int = 0
    while i < nb:
        bound.append(-1)
        bty.append("")
        i += 1
    lty: str = ""
    vty: str = ""
    vk: int = 0
    vlist: int = -1
    if hv == 1:
        lty = want[npos + nkw]
        vty = m.semantic.types.list_element(lty)
        if vty == "":
            vty = "unknown"
        vk = list_kind_filled_ty(m.imports, lty)
    kdty: str = ""
    kwty: str = ""
    kown: int = 0
    kwd: int = -1
    if hk == 1:
        kdty = want[npos + nkw + hv]
        din: str = dict_inner_ty(kdty)
        p: int = din.find(", ")
        if p >= 0:
            kwty = din[p + 2:len(din)]
        else:
            kwty = "unknown"
        kown = own_kind_of(m.imports, kwty)
    args: list[Node] = positional_segments(m, env, n)
    np_sk: int = meth_nposonly(m.fn_nodes[fi - 1], 0)
    if invalid_static_call(m, f, env, n, pn, meta, np_sk):
        return zero_value(m, f, m.semantic.call_type(fi - 1))
    pos_i: int = 0
    i = 0
    while i < len(args):
        a: Node = args[i]
        if a.kind == "BIN" and a.head == "Starred":
            # Starred args have three paths: statically expand fixed tuples; while fixed positional
            # params are unfilled take list items; otherwise ListExtend into the *args pack list.
            inner: Node = a.kids[0]
            stt: str = expr_type(m, env, inner)
            if ty_is_tuple_ty(stt) == 1 and stt.find("...") < 0:
                ety_t: list[str] = m.semantic.types.tuple_elements(stt)
                tv: int = gen_expr(m, f, env, inner)
                jj: int = 0
                while jj < len(ety_t):
                    evt: int = e_index_get(m, f, tv, e_const_int(m, f, jj), ety_t[jj])
                    if pos_i < npos:
                        pin_argument(m, f, evt, pins)
                        bound[pos_i] = evt
                        bty[pos_i] = ety_t[jj]
                        pos_i += 1
                    elif hv == 1:
                        if vlist < 0:
                            z0: int = e_const_int(m, f, 0)
                            zk: int = e_const_int(m, f, vk)
                            vlist = e_call_rt(m, f, "pa_list_new", lty, [z0, zk])
                            rc_temp_push(m, f, vlist)
                        evc: int = coerce(m, f, evt, ety_t[jj], vty)
                        retain_elem_kind(m, f, evc, vk, ety_t[jj])
                        harg2: int = e_const_int(m, f, heap_arg_of(m.imports, vty))
                        e_call_rt_void(m, f, "pa_list_append", [vlist, evc, harg2])
                    else:
                        unsup("too many positional arguments for " + cnm)
                    jj += 1
                i += 1
                continue
            if (hv == 0 or (i + 1 == len(args) and pos_i < npos)) and m.policy.call_binding and (ty_is_list_ty(stt) == 1 or ty_is_tuple_ty(stt) == 1 or stt == "unknown"):
                pos_i = fixed_star(m, f, env, n, args, i, pos_i, npos, pn, stt, pending, bty)
                i += 1
                continue
            if pos_i < npos:
                s: int = gen_expr(m, f, env, inner)
                ety: str = ""
                if ty_is_list_ty(stt) == 1:
                    ety = m.semantic.types.list_element(stt)
                elif ty_is_tuple_ty(stt) == 1:
                    ety = sk_seq_elem_ty(m.imports, stt)
                elif stt == "unknown":
                    ety = "unknown"
                else:
                    unsup("cannot expand " + stt + " before fixed positional parameters")
                if ety == "":
                    ety = "unknown"
                idx2: int = 0
                while pos_i < npos:
                    pt2: str = want[pos_i]
                    raw2: int = e_index_get(m, f, s, e_const_int(m, f, idx2), ety)
                    bound[pos_i] = coerce(m, f, raw2, ety, pt2)
                    bty[pos_i] = ety
                    pos_i += 1
                    idx2 += 1
                i += 1
                continue
            if hv == 0:
                gen_expr(m, f, env, inner)
                unsup("function " + cnm + " does not accept a variable number of arguments")
            s = gen_expr(m, f, env, inner)
            if stt == IR_STR:
                sl: int = e_call_rt(m, f, "pa_str_to_list", "list[str]", [s])
                rc_temp_push_borrowed(m, f, sl)
                s = sl
                stt = "list[str]"
            elif not (ty_is_list_ty(stt) == 1 or ty_is_tuple_ty(stt) == 1 or
                      stt == "unknown"):
                unsup("cannot expand " + stt + " into *args")
            if vlist < 0:
                z0 = e_const_int(m, f, 0)
                zk = e_const_int(m, f, vk)
                vlist = e_call_rt(m, f, "pa_list_new", lty, [z0, zk])
                rc_temp_push(m, f, vlist)
            e_call_rt_void(m, f, "pa_list_extend", [vlist, s])
            i += 1
            continue
        if pos_i < npos:
            expw: str = m.expect
            m.expect = want[pos_i]
            aty: str = expr_type(m, env, a)
            check_dynamic_list_param(m, f, env, m.fn_nodes[fi - 1], pn[pos_i], a, aty, want[pos_i])
            av: int = -1
            if want[pos_i] == "big":
                aty = "big"
                av = gen_big_value(m, f, env, a)
            elif dynamic_dict_literal(a, want[pos_i]):
                av = gen_dict_literal(m, f, env, a, want[pos_i])
                aty = want[pos_i]
            elif boxed_list_literal(a, aty, want[pos_i]):
                av = gen_list_typed_literal(m, f, env, a, want[pos_i], 1)
                aty = want[pos_i]
            else:
                av = gen_expr(m, f, env, a)
            m.expect = expw
            pin_argument(m, f, av, pins)
            bound[pos_i] = av
            bty[pos_i] = aty
            pos_i += 1
            i += 1
            continue
        if hv == 0:
            unsup("too many positional arguments for " + cnm)
        aty = expr_type(m, env, a)
        expv: str = m.expect
        m.expect = vty
        av = gen_expr(m, f, env, a)
        m.expect = expv
        if vlist < 0:
            z0 = e_const_int(m, f, 0)
            zk = e_const_int(m, f, vk)
            vlist = e_call_rt(m, f, "pa_list_new", lty, [z0, zk])
            rc_temp_push(m, f, vlist)
        av = coerce(m, f, av, aty, vty)
        atye: str = aty
        if aty == IR_FLOAT and vty == "unknown":
            atye = "unknown"
        elif aty == IR_INT and vty == IR_FLOAT:
            atye = IR_FLOAT
        retain_elem_kind(m, f, av, vk, atye)
        harg: int = e_const_int(m, f, heap_arg_of(m.imports, vty))
        e_call_rt_void(m, f, "pa_list_append", [vlist, av, harg])
        pos_i += 1
        i += 1
    kwd = keyword_pack(m, f, env, n, kdty)
    packed: int = kwd
    i = 0
    while packed < 0 and i < len(n.groups):
        g: Group = n.groups[i]
        lab: str = g.label
        if not lab.startswith("keyword ") or lab == "args:":
            i += 1
            continue
        if lab == "keyword **:":
            unsup("dynamic call **kwargs")
        knm: str = lab[8:len(lab) - 1]
        kval: Node = g.kids[0]
        ki: int = -1
        j: int = np_sk
        while j < nb:
            if pn[j] == knm:
                ki = j
                break
            j += 1
        if ki >= 0:
            if bound[ki] != -1:
                unsup("got multiple values for argument '" + knm + "'")
            if dynamic_dict_literal(kval, want[ki]):
                bound[ki] = gen_dict_literal(m, f, env, kval, want[ki])
                bty[ki] = want[ki]
            elif kval.head == "List" and boxed_list_literal(kval, expr_type(m, env, kval), want[ki]):
                bound[ki] = gen_list_typed_literal(m, f, env, kval, want[ki], 1)
                bty[ki] = want[ki]
            else:
                bty[ki] = expr_type(m, env, kval)
                check_dynamic_list_param(m, f, env, m.fn_nodes[fi - 1], pn[ki], kval, bty[ki], want[ki])
                bound[ki] = gen_expr(m, f, env, kval)
            pin_argument(m, f, bound[ki], pins)
        elif hk == 1:
            if kwd < 0:
                d1: int = e_const_int(m, f, 1)
                d2: int = e_const_int(m, f, 1)
                d3: int = e_const_int(m, f, kown)
                dm1: int = e_const_int(m, f, -1)
                dm2: int = e_const_int(m, f, -1)
                kwd = e_call_rt(m, f, "pa_dict_new", kdty,
                                [d1, d2, d3, dm1, dm2])
                rc_temp_push(m, f, kwd)
            kty: str = expr_type(m, env, kval)
            kv: int = gen_expr(m, f, env, kval)
            kv = coerce(m, f, kv, kty, kwty)
            retain_elem_kind(m, f, kv, kown, kwty)
            kstr: int = e_const_str(m, f, intern_str(m, knm))
            e_call_rt_void(m, f, "pa_dict_set", [kwd, kstr, kv])
        else:
            unsup("unexpected keyword argument '" + knm + "'")
        i += 1
    # Defaults: positional params first (ascending), then kwonly params (ascending).
    if packed >= 0:
        bind_keyword_pack(m, f, env, packed, np_sk, pn, pending, bound, bty, meta, m.fn_nodes[fi - 1], want, fi, callee)
    else:
        bind_fixed_star(m, f, env, pending, bound, bty, meta, m.fn_nodes[fi - 1], want, pins, fi, callee)
    if hv == 1 and len(pending) > 0:
        vlist = star_tail(m, f, pending, lty)
    i = 0
    while i < nb:
        if bound[i] == -1:
            dn: Node = call_default_node(m, fi, i)
            dv: list[str] = default_argument(m, f, env, fi, i, dn, pn[i], want[i], callee)
            bound[i] = int(dv[0])
            bty[i] = dv[1]
        i += 1
    i = 0
    while i < nb:
        # Args with differing container element domains are promoted via promote_container first.
        bound[i] = bind_coerce_ty(m, f, bound[i], bty[i], want[i])
        i += 1
    argvs: list[int] = []
    abi_same: bool = True
    i = 0
    while i < nb:
        ft: str = bty[i]
        tt: str = want[i]
        if ft != tt:
            if not (ft == IR_INT and tt == IR_FLOAT):
                abi_same = False
        argvs.append(bound[i])
        i += 1
    if hv == 1:
        if vlist < 0:
            z0: int = e_const_int(m, f, 0)
            zk: int = e_const_int(m, f, vk)
            vlist = e_call_rt(m, f, "pa_list_new", lty, [z0, zk])
            rc_temp_push(m, f, vlist)
        argvs.insert(npos, vlist)
    if hk == 1:
        if kwd < 0:
            d1: int = e_const_int(m, f, 1)
            d2: int = e_const_int(m, f, 1)
            d3: int = e_const_int(m, f, kown)
            dm1: int = e_const_int(m, f, -1)
            dm2: int = e_const_int(m, f, -1)
            kwd = e_call_rt(m, f, "pa_dict_new", kdty, [d1, d2, d3, dm1, dm2])
            rc_temp_push(m, f, kwd)
        argvs.append(kwd)
    if spawn == 1:
        return vt_spawn(m, f, fi, callee, argvs)
    rtyv: str = m.semantic.call_type(fi - 1)
    res: int = 0
    # Imported-module global functions can be rewritten externally, so do not direct-call the first bound address.
    if force_ind == 0 and m.identity.entry == 1 and abi_same and f.is_coro == 0 and rtyv == m.fn_info[fi - 1].abi_return:
        res = e_call_direct(m, f, m.fn_expected[fi - 1] + m.fn_async[fi - 1],
                            rtyv, argvs)
    else:
        res = e_call_ind(m, f, callee, rtyv, argvs)
    if is_heap(m.imports, rtyv) == 1:
        rc_temp_push(m, f, res)
    elif rtyv == "unknown":
        rc_temp_push_unknown(m, f, res)
    release_arguments(m, f, pins)
    return res
