# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


def natcls_pat_sub(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    args: list[Node] = re_mod_args(n, "re.Pattern", attr)
    if len(args) < 2 or len(args) > 3:
        unsup("re.Pattern." + attr + "() needs 2-3 arguments")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    tv: int = -1
    cnt: int = -1
    rty0: str = expr_type(m, env, args[0])
    if attr == "sub":
        # Pattern.sub evaluates text, default count, then repl; IR arg order is recv/repl/text/count.
        tty: str = expr_type(m, env, args[1])
        tv = coerce(m, f, gen_expr(m, f, env, args[1]), tty, IR_STR)
        cnt = e_const_int(m, f, 0)
        if len(args) == 3:
            cty: str = expr_type(m, env, args[2])
            cnt = coerce(m, f, gen_expr(m, f, env, args[2]), cty, IR_INT)
    if rty0 != IR_STR and (attr != "sub" or not rty0.startswith("func(")):
        unsup("re.Pattern." + attr + "() repl is neither str nor a function")
    rv: int = gen_expr(m, f, env, args[0])
    if attr != "sub":
        # Pattern.subn evaluates repl, text, then count.
        tty2: str = expr_type(m, env, args[1])
        tv = coerce(m, f, gen_expr(m, f, env, args[1]), tty2, IR_STR)
        cnt = e_const_int(m, f, 0)
        if len(args) == 3:
            cty2: str = expr_type(m, env, args[2])
            cnt = coerce(m, f, gen_expr(m, f, env, args[2]), cty2, IR_INT)
    if attr == "sub" and rty0 != IR_STR:
        # Callable repl uses pa_re_sub_fn; runtime pins Match across callback calls.
        vf: int = e_call_rt(m, f, "pa_re_sub_fn", IR_STR, [recv, rv, tv, cnt])
        rc_temp_push_borrowed(m, f, vf)
        return vf
    if attr == "subn":
        v2: int = e_call_rt(m, f, "pa_re_subn", "tuple[str, int]", [recv, rv, tv, cnt])
        rc_temp_push_borrowed(m, f, v2)
        return v2
    v: int = e_call_rt(m, f, "pa_re_sub", IR_STR, [recv, rv, tv, cnt])
    rc_temp_push_borrowed(m, f, v)
    return v


def natcls_pat_split(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    args: list[Node] = re_mod_args(n, "re.Pattern", "split")
    if len(args) < 1 or len(args) > 2:
        unsup("re.Pattern.split() needs 1-2 arguments")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    tty: str = expr_type(m, env, args[0])
    tv: int = gen_expr(m, f, env, args[0])
    tv = coerce(m, f, tv, tty, IR_STR)
    ms: int = e_const_int(m, f, 0)
    if len(args) == 2:
        mty: str = expr_type(m, env, args[1])
        mvv: int = gen_expr(m, f, env, args[1])
        ms = coerce(m, f, mvv, mty, IR_INT)
    v: int = e_call_rt(m, f, "pa_re_split", "list[str]", [recv, tv, ms])
    rc_temp_push_borrowed(m, f, v)
    return v
def natcls_match_group(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    if natcls_kw_count(n) != 0:
        unsup("re.Match.group() takes no keyword arguments")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 1:
        # re.Match.group(1, 2, ...) builds a list of fresh capture strings (rc=1)
        # passed directly to pa_list_append (list takes ownership), then retyped as tuple[str, ...].
        recv0: int = gen_expr(m, f, env, fn0.kids[0])
        lst: int = e_call_rt(m, f, "pa_list_new", "list[str]",
                             [e_const_int(m, f, len(args)), e_const_int(m, f, 1)])
        rc_temp_push(m, f, lst)
        gi: int = 0
        while gi < len(args):
            gty: str = expr_type(m, env, args[gi])
            gv: int = gen_expr(m, f, env, args[gi])
            if gty == IR_STR:
                gs: int = e_call_rt(m, f, "pa_re_group_str", IR_STR, [recv0, gv])
            else:
                gv = coerce(m, f, gv, gty, IR_INT)
                gs = e_call_rt(m, f, "pa_re_group", IR_STR, [recv0, gv])
            # Fresh element ref is transferred directly to pa_list_append (no push_temp).
            e_call_rt_void(m, f, "pa_list_append",
                           [lst, gs, e_const_int(m, f, 1)])
            gi += 1
        # Retype list vreg as tuple[str, ...] via mov without changing ownership.
        return e_mov(m, f, lst, "tuple[str, ...]")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    if len(args) == 1:
        aty: str = expr_type(m, env, args[0])
        av: int = gen_expr(m, f, env, args[0])
        if aty == IR_STR:
            v: int = e_call_rt(m, f, "pa_re_group_str", IR_STR, [recv, av])
            rc_temp_push_borrowed(m, f, v)
            return v
        av = coerce(m, f, av, aty, IR_INT)
        v2: int = e_call_rt(m, f, "pa_re_group", IR_STR, [recv, av])
        rc_temp_push_borrowed(m, f, v2)
        return v2
    z: int = e_const_int(m, f, 0)
    v3: int = e_call_rt(m, f, "pa_re_group", IR_STR, [recv, z])
    rc_temp_push_borrowed(m, f, v3)
    return v3


def natcls_str_conv_fn(ty: str) -> str:
    if ty == "datetime":
        return "pa_datetime_str"
    if ty == "timedelta":
        return "pa_timedelta_str"
    if ty == "pathlib.Path":
        return "pa_path_str"
    return ""


def natcls_fmt_fn(ty: str) -> str:
    # Formatted Path values convert via pa_path_str before str formatting.
    if ty == "pathlib.Path":
        return "str"
    return ""


def natcls_scan_modfn_ty(row: str) -> str:
    return natcls_modfn_ty_text(natcls_row_parts(row))


def natcls_binop_ret(op: str, lt: str, rt: str) -> str:
    if op == "/" and lt == "pathlib.Path" and rt == IR_STR:
        return "pathlib.Path"
    return ""


def natcls_callee_ret(m: IrMod, env: Env, n: Node, fn0: Node) -> str:
    # Return type for mod.Cls/mod.fn calls; k==3 delegates collections factories by args.
    k: int = natcls_modfn_from_attr(m.imports, fn0)
    if k == 1:
        return natcls_ir_ty(mod_node_module(m.imports, fn0.kids[0]),
                            fn0.head[11:len(fn0.head) - 1])
    if k == 2:
        return natcls_modfn_ret_ty(m, env, n, mod_node_module(m.imports, fn0.kids[0]),
                                   fn0.head[11:len(fn0.head) - 1])
    if k == 3:
        return coll_ret_ty(m, env, n, fn0.head[11:len(fn0.head) - 1])
    if k == 4:
        return sp_call_ret(m, env, n, fn0)
    return ""


def natcls_imp_call_ty(m: IrMod, env: Env, n: Node, cnm: str) -> str:
    cm: str = coll_imp_member(m.imports, cnm)
    if cm != "":
        return coll_ret_ty(m, env, n, cm)
    ctor: PySymbolBinding = natcls_imp_cls_find(m.imports, cnm)
    if ctor.kind == NATIVE_CLASS:
        return natcls_ir_ty(ctor.mod, ctor.member)
    factory: PySymbolBinding = natcls_imp_fn_find(m.imports, cnm)
    if factory.kind == NATIVE_FACTORY:
        if factory.mod == "subprocess":
            if factory.member == "Popen":
                return SP_POPEN_TY
            if factory.member == "run":
                return SP_CLS_TY
        return natcls_modfn_ret_ty(m, env, n, factory.mod, factory.member)
    return ""


def natcls_callee_gen(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    # Return -1 when not handled here (caller falls back).
    k: int = natcls_modfn_from_attr(m.imports, fn0)
    if k == 0:
        return -1
    mod: str = mod_node_module(m.imports, fn0.kids[0])
    nm: str = fn0.head[11:len(fn0.head) - 1]
    if k == 1:
        return natcls_ctor_gen(m, f, env, n, mod, nm)
    if k == 3:
        return coll_gen(m, f, env, n, nm)
    if k == 4:
        return sp_call_gen(m, f, env, n, fn0)
    return natcls_modfn_gen(m, f, env, n, mod, nm)


def natcls_imp_gen(m: IrMod, f: IrFn, env: Env, n: Node, cnm: str) -> int:
    cm: str = coll_imp_member(m.imports, cnm)
    if cm != "":
        return coll_gen(m, f, env, n, cm)
    ctor: PySymbolBinding = natcls_imp_cls_find(m.imports, cnm)
    if ctor.kind == NATIVE_CLASS:
        return natcls_ctor_gen(m, f, env, n, ctor.mod, ctor.member)
    factory: PySymbolBinding = natcls_imp_fn_find(m.imports, cnm)
    if factory.kind == NATIVE_FACTORY:
        if factory.mod == "subprocess":
            if factory.member == "Popen":
                return sp_popen_gen(m, f, env, n)
            if factory.member == "run":
                return sp_run_gen(m, f, env, n)
        return natcls_modfn_gen(m, f, env, n, factory.mod, factory.member)
    return -1


def natcls_str_conv_gen(m: IrMod, f: IrFn, env: Env, an: Node, ty: str) -> int:
    fn: str = natcls_str_conv_fn(natcls_strip_opt(ty))
    if fn == "":
        return -1
    av: int = gen_expr(m, f, env, an)
    rv: int = e_call_rt(m, f, fn, IR_STR, [av])
    rc_temp_push_borrowed(m, f, rv)
    return rv
# Native itertools members dispatch directly to runtime calls; stdlib/itertools.py
# extensions compile normally. Native from-imports still resolve via py_lookup.

IT_GLOB: dict[str, str] = {
    "chain": "func(list[unknown], list[unknown]) -> list[unknown]",
    "repeat": "func(list[unknown], int) -> list[unknown]",
    "product": "func(*list[unknown]) -> list[unknown]",
    "zip_longest": "func(*list[unknown]) -> list[unknown]",
    "permutations": "func(list[unknown], int=?) -> list[unknown]",
    "combinations": "func(list[unknown], int) -> list[unknown]",
    "combinations_with_replacement": "func(list[unknown], int) -> list[unknown]",
    "accumulate": "func(list[unknown]) -> list[unknown]",
    "islice": "func(list[unknown], int) -> list[unknown]",
}


def it_native_member(member: str) -> bool:
    return member in IT_GLOB


def it_glob_ty(member: str) -> str:
    return IT_GLOB.get(member, "")


def it_imp_add(imports_ctx: PyImportContext, bind: str, member: str) -> None:
    pymod_from_add(imports_ctx, bind, "itertools", member, 4, it_glob_ty(member))


def it_imp_find(imports_ctx: PyImportContext, bind: str) -> bool:
    return it_imp_member(imports_ctx, bind) != ""


def it_imp_member(imports_ctx: PyImportContext, bind: str) -> str:
    return pymod_intrinsic_member(imports_ctx, bind, "itertools")


def pymod_intrinsic_member(imports_ctx: PyImportContext, bind: str, mod: str) -> str:
    binding: PySymbolBinding = py_lookup(imports_ctx, bind)
    if binding.kind == 4 and binding.mod == mod:
        return binding.member
    return ""


def it_elem_of(scope_ctx: PyImportContext, ty: str) -> str:
    if ty_is_list_ty(ty) == 1:
        return scope_ctx.semantic.types.list_element(ty)
    return "unknown"


def it_join_all(elems: list[str]) -> str:
    if not elems:
        return "unknown"
    et: str = elems[0]
    i: int = 1
    while i < len(elems):
        et = infer_join(et, elems[i])
        i += 1
    return et


def it_kw_repeat(n: Node) -> int:
    # product(repeat=N) requires a non-negative integer literal.
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl.startswith("keyword ") and gl != "args:":
            if gl == "keyword repeat:":
                kv: list[Node] = n.groups[ig].kids
                if len(kv) != 1 or kv[0].kind != "LEAF" or kv[0].head[0:9] != "Constant(":
                    unsup("itertools.product() repeat must be a literal")
                return int(const_inner(kv[0].head))
        ig += 1
    return 1


def it_has_fill(n: Node) -> bool:
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl.startswith("keyword ") and gl != "args:":
            if gl == "keyword fillvalue:":
                return True
            unsup("itertools keyword " + gl[8:len(gl) - 1])
        ig += 1
    return False


def it_fill_node(n: Node) -> Node:
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl == "keyword fillvalue:":
            kv: list[Node] = n.groups[ig].kids
            if len(kv) == 1:
                return kv[0]
        ig += 1
    unsup("itertools.zip_longest() fillvalue form")
    return n


def it_call_ret(m: IrMod, env: Env, n: Node, member: str) -> str:
    # Empty list literal args remain list[unknown] (no param-type backfill).
    ex: str = coll_expect_off(m)
    ty: str = it_call_ret_inner(m, env, n, member)
    m.expect = ex
    return ty


def it_call_ret_inner(m: IrMod, env: Env, n: Node, member: str) -> str:
    args: list[Node] = maybe_grp(n, "args:")
    if member == "chain":
        elems: list[str] = []
        i: int = 0
        while i < len(args):
            elems.append(it_elem_of(m.imports, expr_type(m, env, args[i])))
            i += 1
        return "list[" + it_join_all(elems) + "]"
    if member == "islice":
        if len(args) >= 1 and ty_is_list_ty(expr_type(m, env, args[0])) == 1:
            return expr_type(m, env, args[0])
        return "list[unknown]"
    if member == "product":
        elems2: list[str] = []
        i = 0
        while i < len(args):
            elems2.append(it_elem_of(m.imports, expr_type(m, env, args[i])))
            i += 1
        rn: int = it_kw_repeat(n)
        # Only expand repeat_n != 1: repeat=0 yields [()], repeat=1 unchanged, >1 repeats N times.
        rep: list[str] = []
        r: int = 0
        while r < rn:
            i = 0
            while i < len(elems2):
                rep.append(elems2[i])
                i += 1
            r += 1
        if rn == 1:
            rep = elems2
        txt: str = "tuple[" + it_csv_ty(rep) + "]"
        return "list[" + txt + "]"
    if member in ("permutations", "combinations", "combinations_with_replacement"):
        et2: str = "unknown"
        if len(args) >= 1:
            et2 = it_elem_of(m.imports, expr_type(m, env, args[0]))
        return "list[tuple[" + et2 + ", ...]]"
    if member == "zip_longest":
        cols: list[str] = []
        i = 0
        while i < len(args):
            cols.append(it_elem_of(m.imports, expr_type(m, env, args[i])) + " | None")
            i += 1
        return "list[tuple[" + it_csv_ty(cols) + "]]"
    if member == "accumulate":
        if len(args) != 1:
            return "list[unknown]"
        return expr_type(m, env, args[0])
    if member == "repeat":
        if len(args) != 2:
            return "list[unknown]"
        return "list[" + expr_type(m, env, args[0]) + "]"
    unsup("itertools." + member + " not modeled")
    return ""


def it_imp_call_ret(m: IrMod, env: Env, n: Node, cnm: str) -> str:
    mem: str = it_imp_member(m.imports, cnm)
    if mem == "":
        return ""
    return it_call_ret(m, env, n, mem)


def it_csv_ty(parts: list[str]) -> str:
    s: str = ""
    i: int = 0
    while i < len(parts):
        if i > 0:
            s += ", "
        s += parts[i]
        i += 1
    return s


def it_is_fromiter(imports_ctx: PyImportContext, fn0: Node) -> bool:
    if not is_attribute_expr(fn0):
        return False
    if fn0.head[11:len(fn0.head) - 1] != "from_iterable":
        return False
    in0: Node = fn0.kids[0]
    if not is_attribute_expr(in0):
        return False
    if in0.head[11:len(in0.head) - 1] != "chain":
        return False
    return pymod_node_module(imports_ctx, in0.kids[0]) == "itertools"


def it_fromiter_ret(m: IrMod, env: Env, n: Node) -> str:
    # chain.from_iterable always types its result as list[unknown].
    return "list[unknown]"


def it_fromiter_gen(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("itertools.chain.from_iterable() argument count")
    out: list[str] = ["unknown"]
    outer: int = seq_as_list_lower(m, f, env, args[0], out)
    v: int = e_call_rt(m, f, "pa_iter_chain_from_iterable", "list[unknown]", [outer])
    rc_temp_push_borrowed(m, f, v)
    return v


def it_one_kind(imports_ctx: PyImportContext, t: str) -> int:
    if t == "unknown":
        return 3
    k: str = t
    if len(k) > 7 and k[len(k) - 7:len(k)] == " | None":
        k = k[0:len(k) - 7]
    if is_heap(imports_ctx, k) == 1:
        return 1
    return 0


def it_merge_kinds(ks: list[int]) -> int:
    if not ks:
        return 3
    k: int = ks[0]
    i: int = 1
    while i < len(ks):
        if ks[i] != k:
            return 2
        i += 1
    return k


def it_tuple_elem_kind(imports_ctx: PyImportContext, fields: list[str]) -> int:
    # list_kind for list[tuple[...]]; empty tuple (product()) uses kind 2.
    if not fields:
        return 2
    ks: list[int] = []
    i: int = 0
    while i < len(fields):
        ks.append(it_one_kind(imports_ctx, fields[i]))
        i += 1
    return it_merge_kinds(ks)


def it_const_nonneg(n: Node) -> int:
    # Only non-negative int literals qualify; bool/float/str/UnaryOp emit runtime checks.
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        return 0
    txt: str = leaf_name(n)
    if txt in ("True", "False"):
        return 0
    if const_kind(txt) != "int":
        return 0
    return int(txt) >= 0


def it_check_nonneg(m: IrMod, f: IrFn, v: int, msg: str) -> None:
    # Emit runtime non-negative guard raising on negative values (noreturn branch).
    z: int = e_const_int(m, f, 0)
    neg: int = e_cmp(m, f, "lt", v, z)
    bad: int = fn_new_block(f, "iter.negative")
    ok: int = fn_new_block(f, "iter.nonneg")
    e_branch(m, f, neg, bad, ok)
    fn_switch(f, bad)
    mod_raise_type_msg(m, f, "ValueError", msg)
    e_jump(m, f, ok)
    fn_switch(f, ok)


def it_maxlen_check(m: IrMod, f: IrFn, v: int, n: Node) -> int:
    # Normalize explicit deque maxlen: v | (v >> 63) maps all negatives (including
    # INT64_MIN, which collides with the omitted sentinel) to -1 for runtime ValueError.
    if it_const_nonneg(n) == 1:
        return v
    c63: int = e_const_int(m, f, 63)
    sh: int = e_bin(m, f, "shr", v, c63)
    return e_bin(m, f, "or", v, sh)


def it_pack_seqs(m: IrMod, f: IrFn, env: Env, args: list[Node]) -> int:
    # Borrowed list[unknown] packed via pa_list_new(0, 0) + pa_list_append.
    z0: int = e_const_int(m, f, 0)
    z1: int = e_const_int(m, f, 0)
    seqs: int = e_call_rt(m, f, "pa_list_new", "list[unknown]", [z0, z1])
    rc_temp_push_borrowed(m, f, seqs)
    i: int = 0
    while i < len(args):
        at: str = expr_type(m, env, args[i])
        if ty_is_list_ty(at) == 0 and at != "unknown":
            unsup("itertools argument must be a list (" + at + ")")
        av: int = gen_expr(m, f, env, args[i])
        h0: int = e_const_int(m, f, 0)
        e_call_rt_void(m, f, "pa_list_append", [seqs, av, h0])
        i += 1
    return seqs


def it_arg_list(m: IrMod, env: Env, an: Node, what: str) -> int:
    at: str = expr_type(m, env, an)
    if ty_is_list_ty(at) == 0 and at != "unknown":
        unsup("itertools." + what + " argument must be a list (" + at + ")")
    return 1


def it_gen(m: IrMod, f: IrFn, env: Env, n: Node, member: str) -> int:
    ex: str = coll_expect_off(m)
    v: int = it_gen_inner(m, f, env, n, member)
    m.expect = ex
    return v


def it_gen_inner(m: IrMod, f: IrFn, env: Env, n: Node, member: str) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    ret: str = it_call_ret(m, env, n, member)
    if member == "chain":
        if len(args) < 2:
            unsup("itertools.chain() needs at least 2 arguments")
        # pa_itertools_chain reads raw list headers, so generators/non-list iterators
        # cannot be passed directly; unknown/other args keep dynamic materialization.
        i: int = 0
        while i < len(args):
            it_arg_list(m, env, args[i], "chain")
            i += 1
        if it_has_fill(n):
            pass
        kind: int = list_kind_filled_ty(m.imports, ret)
        acc: int = gen_expr(m, f, env, args[0])
        i = 1
        while i < len(args):
            av: int = gen_expr(m, f, env, args[i])
            kv: int = e_const_int(m, f, kind)
            acc = e_call_rt(m, f, "pa_itertools_chain", ret, [acc, av, kv])
            rc_temp_push_borrowed(m, f, acc)
            i += 1
        return acc
    if member == "islice":
        if len(args) != 2 and len(args) != 3:
            unsup("itertools.islice() argument count")
        out: list[str] = ["unknown"]
        xs: int = seq_as_list_lower(m, f, env, args[0], out)
        start: int = e_const_int(m, f, 0)
        stop: int = e_const_int(m, f, 0)
        if len(args) == 2:
            stop = coerce(m, f, gen_expr(m, f, env, args[1]),
                          expr_type(m, env, args[1]), IR_INT)
            if it_const_nonneg(args[1]) == 0:
                it_check_nonneg(m, f, stop,
                                "Indices for islice() must be None or an integer: "
                                "0 <= x <= sys.maxsize.")
        else:
            start = coerce(m, f, gen_expr(m, f, env, args[1]),
                           expr_type(m, env, args[1]), IR_INT)
            stop = coerce(m, f, gen_expr(m, f, env, args[2]),
                          expr_type(m, env, args[2]), IR_INT)
            if it_const_nonneg(args[1]) == 0:
                it_check_nonneg(m, f, start,
                                "Indices for islice() must be None or an integer: "
                                "0 <= x <= sys.maxsize.")
            if it_const_nonneg(args[2]) == 0:
                it_check_nonneg(m, f, stop,
                                "Indices for islice() must be None or an integer: "
                                "0 <= x <= sys.maxsize.")
        step: int = e_const_int(m, f, 1)
        v: int = e_call_rt(m, f, "pa_list_slice", ret, [xs, start, stop, step])
        rc_temp_push_borrowed(m, f, v)
        return v
    if member == "repeat":
        if len(args) != 2:
            unsup("itertools.repeat() argument count")
        v0: int = gen_expr(m, f, env, args[0])
        n0: int = coerce(m, f, gen_expr(m, f, env, args[1]),
                         expr_type(m, env, args[1]), IR_INT)
        kv0: int = e_const_int(m, f, list_kind_filled_ty(m.imports, ret))
        r0: int = e_call_rt(m, f, "pa_itertools_repeat", ret, [v0, n0, kv0])
        rc_temp_push_borrowed(m, f, r0)
        return r0
    if member == "product":
        fields: list[str] = []
        i: int = 0
        while i < len(args):
            fields.append(it_elem_of(m.imports, expr_type(m, env, args[i])))
            i += 1
        rn: int = it_kw_repeat(n)
        # Only expand repeat_n != 1: repeat=0 yields [()], repeat=1 unchanged, >1 repeats N times.
        rep: list[str] = []
        r: int = 0
        while r < rn:
            i = 0
            while i < len(fields):
                rep.append(fields[i])
                i += 1
            r += 1
        if rn == 1:
            rep = fields
        seqs: int = it_pack_seqs(m, f, env, args)
        kv2: int = e_const_int(m, f, it_tuple_elem_kind(m.imports, rep))
        rv2: int = e_const_int(m, f, rn)
        v2: int = e_call_rt(m, f, "pa_itertools_product", ret, [seqs, kv2, rv2])
        rc_temp_push_borrowed(m, f, v2)
        return v2
    if member in ("permutations", "combinations", "combinations_with_replacement"):
        if member == "permutations":
            if len(args) != 1 and len(args) != 2:
                unsup("itertools.permutations() argument count")
        else:
            if len(args) != 2:
                unsup("itertools." + member + "() argument count")
        it_arg_list(m, env, args[0], member)
        pool: int = gen_expr(m, f, env, args[0])
        rv: int = e_const_int(m, f, -1)
        if len(args) > 1:
            rv = coerce(m, f, gen_expr(m, f, env, args[1]),
                        expr_type(m, env, args[1]), IR_INT)
            # permutations uses -1 as omitted-r sentinel; explicit negatives are checked at entry.
            if member == "permutations" and it_const_nonneg(args[1]) == 0:
                it_check_nonneg(m, f, rv, "r must be non-negative")
        et: str = it_elem_of(m.imports, expr_type(m, env, args[0]))
        kv3: int = e_const_int(m, f, it_tuple_elem_kind(m.imports, [et]))
        sym: str = "pa_itertools_permutations"
        if member == "combinations":
            sym = "pa_itertools_combinations"
        if member == "combinations_with_replacement":
            sym = "pa_itertools_combinations_wr"
        v3: int = e_call_rt(m, f, sym, ret, [pool, rv, kv3])
        rc_temp_push_borrowed(m, f, v3)
        return v3
    if member == "zip_longest":
        if not args:
            unsup("itertools.zip_longest() needs arguments")
        seqs2: int = it_pack_seqs(m, f, env, args)
        cols: list[str] = []
        i = 0
        while i < len(args):
            cols.append(it_elem_of(m.imports, expr_type(m, env, args[i])) + " | None")
            i += 1
        kv4: int = e_const_int(m, f, it_tuple_elem_kind(m.imports, cols))
        if it_has_fill(n):
            fv: int = gen_expr(m, f, env, it_fill_node(n))
            v4: int = e_call_rt(m, f, "pa_itertools_zip_longest_fill", ret,
                                [seqs2, kv4, fv])
            rc_temp_push_borrowed(m, f, v4)
            return v4
        all_opt_int: bool = len(cols) > 0
        ci_z: int = 0
        while ci_z < len(cols):
            if ty_opt_inner(cols[ci_z]) != IR_INT:
                all_opt_int = False
            ci_z += 1
        if all_opt_int and m.policy.dynamic_values:
            nfv: int = e_call_rt(m, f, "pa_dyn_none", "unknown", [])
            v5i: int = e_call_rt(m, f, "pa_itertools_zip_longest_fill", ret,
                                 [seqs2, kv4, nfv])
            rc_temp_push_borrowed(m, f, v5i)
            return v5i
        v5: int = e_call_rt(m, f, "pa_itertools_zip_longest", ret, [seqs2, kv4])
        rc_temp_push_borrowed(m, f, v5)
        return v5
    if member == "accumulate":
        if len(args) != 1:
            unsup("itertools.accumulate() argument count")
        it_arg_list(m, env, args[0], member)
        et2: str = it_elem_of(m.imports, expr_type(m, env, args[0]))
        fl: int = 0
        if et2 == IR_FLOAT:
            fl = 1
        xs2: int = gen_expr(m, f, env, args[0])
        kv5: int = e_const_int(m, f, fl)
        v6: int = e_call_rt(m, f, "pa_itertools_accumulate", ret, [xs2, kv5])
        rc_temp_push_borrowed(m, f, v6)
        return v6
    unsup("itertools." + member + " is not supported")
    return -1

# datetime/timedelta arithmetic and three-way comparisons dispatch to runtime helpers.
def natcls_dt_ty(ty: str) -> int:
    return 1 if ty == "datetime" else 0


def natcls_td_ty(ty: str) -> int:
    return 1 if ty == "timedelta" else 0


def natcls_dt_arith_ret(op: str, lt: str, rt: str) -> str:
    # Return "" for unsupported datetime/timedelta operand combinations (fail closed).
    ldt: int = natcls_dt_ty(lt)
    rdt: int = natcls_dt_ty(rt)
    ltd: int = natcls_td_ty(lt)
    rtd: int = natcls_td_ty(rt)
    if op == "-":
        if ldt == 1 and rdt == 1:
            return "timedelta"
        if ldt == 1 and rtd == 1:
            return "datetime"
        if ltd == 1 and rtd == 1:
            return "timedelta"
        return ""
    if op == "+":
        if ldt == 1 and rtd == 1:
            return "datetime"
        if ltd == 1 and rdt == 1:
            return "datetime"
        if ltd == 1 and rtd == 1:
            return "timedelta"
        return ""
    if op == "*":
        if ltd == 1 and rt == IR_INT:
            return "timedelta"
        if lt == IR_INT and rtd == 1:
            return "timedelta"
        return ""
    if op == "/":
        if ltd == 1 and rt == IR_INT:
            return "timedelta"
        if ltd == 1 and rtd == 1:
            return IR_FLOAT
        return ""
    if op == "//":
        if ltd == 1 and rt == IR_INT:
            return "timedelta"
        if ltd == 1 and rtd == 1:
            return IR_INT
        return ""
    return ""


def natcls_dt_arith_gen(m: IrMod, f: IrFn, env: Env, n: Node, op: str,
                         lt: str, rt: str) -> int:
    # Evaluates lhs then rhs; returns -1 if not applicable.
    ret: str = natcls_dt_arith_ret(op, lt, rt)
    if ret == "":
        return -1
    ldt: int = natcls_dt_ty(lt)
    rdt: int = natcls_dt_ty(rt)
    ltd: int = natcls_td_ty(lt)
    rtd: int = natcls_td_ty(rt)
    lv: int = gen_expr(m, f, env, n.kids[0])
    rv: int = gen_expr(m, f, env, n.kids[1])
    if op == "-" and ldt == 1 and rdt == 1:
        v: int = e_call_rt(m, f, "pa_datetime_diff", "timedelta", [lv, rv])
        rc_temp_push(m, f, v)
        return v
    if (op in ("+", "-")) and ldt == 1 and rtd == 1:
        # sub=1 selects subtraction in pa_datetime_add_delta.
        sub: int = e_const_int(m, f, 1 if op == "-" else 0)
        v2: int = e_call_rt(m, f, "pa_datetime_add_delta", "datetime", [lv, rv, sub])
        rc_temp_push(m, f, v2)
        return v2
    if op == "+" and ltd == 1 and rdt == 1:
        v3: int = e_call_rt(m, f, "pa_datetime_add_delta", "datetime", [rv, lv, e_const_int(m, f, 0)])
        rc_temp_push(m, f, v3)
        return v3
    if (op in ("+", "-")) and ltd == 1 and rtd == 1:
        sym: str = "pa_timedelta_add" if op == "+" else "pa_timedelta_sub"
        v4: int = e_call_rt(m, f, sym, "timedelta", [lv, rv])
        rc_temp_push(m, f, v4)
        return v4
    if op == "*" and (ltd == 1 or rtd == 1):
        td: int = lv if ltd == 1 else rv
        k: int = rv if ltd == 1 else lv
        v5: int = e_call_rt(m, f, "pa_timedelta_mul", "timedelta", [td, k])
        rc_temp_push(m, f, v5)
        return v5
    if (op in ("/", "//")) and ltd == 1:
        if rtd == 1:
            sym2: str = "pa_timedelta_truediv_td" if op == "/" else "pa_timedelta_floordiv_td"
            rty2: str = IR_FLOAT if op == "/" else IR_INT
            return e_call_rt(m, f, sym2, rty2, [lv, rv])
        if rt == IR_INT:
            sym3: str = "pa_timedelta_truediv_int" if op == "/" else "pa_timedelta_floordiv_int"
            v6: int = e_call_rt(m, f, sym3, "timedelta", [lv, rv])
            rc_temp_push(m, f, v6)
            return v6
    return -1


def natcls_dt_cmp_gen(m: IrMod, f: IrFn, env: Env, n: Node, kind: str,
                       lt: str, rt: str) -> int:
    # Same-type three-way compare against 0; returns -1 if not applicable.
    if lt != rt:
        return -1
    is_dt: int = natcls_dt_ty(lt)
    is_td: int = natcls_td_ty(lt)
    is_path: int = 1 if lt == "pathlib.Path" else 0
    if is_dt == 0 and is_td == 0 and is_path == 0:
        return -1
    sym: str = "pa_path_cmp" if is_path == 1 else ("pa_datetime_cmp" if is_dt == 1 else "pa_timedelta_cmp")
    lv: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
    rv: int = gen_expr(m, f, env, n.kids[1])
    cv: int = e_call_rt(m, f, sym, IR_INT, [lv, rv])
    z: int = e_const_int(m, f, 0)
    return e_cmp(m, f, kind, cv, z)
