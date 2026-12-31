# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
def gen_cls_method_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                        ci: Cls, attr: str) -> int:
    mi: int = cls_lk_find(ci, attr)
    if mi < 0:
        hook: str = callable_member_sig(ci, attr)
        if hook != "":
            return call_hook_value(m, f, env, n, fn0, hook)
        unsup("class " + ci.name + " has no method " + attr)
    own_c: int = ci.lk_owner[mi]
    own_j: int = ci.lk_own[mi]
    if own_c <= -2:
        # Imported base method: signature/slot from module table, receiver is local instance.
        return pymodcls_method_call(m, f, env, n, fn0, -2 - own_c, attr)
    mkind: int = ci.lk_kinds[mi]
    raw0: Node = fn0.kids[0]
    if mkind == 1:
        # @staticmethod evaluates receiver for side effects only; class receivers call
        # statically while instance receivers use vcall.static.
        cls_recv: bool = False
        if expr_type(m, env, raw0)[0:5] == "type[":
            cls_recv = True
        if cls_recv:
            return call_static_method(m, f, env, n, ci, mi, -1)
        recv_s: int = gen_expr(m, f, env, raw0)
        return call_static_method(m, f, env, n, ci, mi, recv_s)
    if mkind == 2:
        ccn2: str = cm_receiver_cls(m.imports, ci, raw0, env)
        if (is_name_expr(raw0) and
                raw0.head == "Name(" + ccn2 + ")"):
            return call_cmethod_on(m, f, env, n, ci, mi, ccn2)
        return call_cmethod_inst(m, f, env, n, ci, mi, ccn2, raw0)
    if mkind == 3:
        unsup("property getter used as a call")
    if is_class_factory_method(m.imports.registry.items[own_c].method_defs[own_j]) == 1:
        return call_class_method(m, f, env, n, fn0.kids[0], ci, mi)
    if not meth_simple(m.imports.registry.items[own_c].method_meta[own_j]) or needs_binding(m, n) == 1:
        return meth_call_abi(m, f, env, n, fn0, ci, mi)
    if call_has_keywords(n) == 1:
        unsup("class method keyword argument")
    want: list[str] = ci.lk_ptys[mi]
    args: list[Node] = maybe_grp(n, "args:")
    # Base.method(receiver, ...) must call the named base directly, not dispatch virtually.
    raw: Node = fn0.kids[0]
    direct: bool = False
    recv: int = -1
    # Unbound class call (C.m(obj, ...)): check static type since class name may be bound as type[C].
    raw_is_cls: bool = False
    # Receiver layout class (first arg for unbound calls) drives non-layout-base delta adjustment.
    self_cid: int = ci.cid
    if raw.kind == "LEAF" and raw.head == "Name(" + ci.name + ")":
        if env.find(ci.name) < 0 or expr_type(m, env, raw) == "type[" + ci.name + "]":
            raw_is_cls = True
    if raw_is_cls:
        if len(args) == 0 or cls_assignable_ty(m.imports, ci.name, expr_type(m, env, args[0])) == 0:
            unsup("invalid unbound receiver: " + ci.name)
        direct = True
        self_cid = cls_find(m.imports, ty_opt_strip(expr_type(m, env, args[0])))
        recv = gen_expr(m, f, env, args[0])
        args = args[1:len(args)]
    else:
        recv = gen_expr(m, f, env, raw)
    if len(args) != len(want) - 1:
        unsup("method argument count mismatch: " + ci.name + "." + attr)
    pins: list[int] = []
    pin_argument(m, f, recv, pins)
    argv: list[int] = [recv]
    i: int = 0
    while i < len(args):
        # Empty list literal args take the parameter type.
        expw: str = m.expect
        m.expect = want[i + 1]
        aty: str = ""
        av: int = -1
        if want[i + 1] == "big":
            aty = "big"
            av = gen_big_value(m, f, env, args[i])
        elif dynamic_dict_literal(args[i], want[i + 1]):
            av = gen_dict_literal(m, f, env, args[i], want[i + 1])
            aty = want[i + 1]
        else:
            aty = expr_type(m, env, args[i])
            av = gen_expr(m, f, env, args[i])
        m.expect = expw
        pin_argument(m, f, av, pins)
        # Container element mismatches use promote_container; scalars use coerce; others fail closed.
        wv0: str = want[i + 1]
        if ty_is_list_ty(wv0) == 1 or (aty != wv0 and ty_is_dict_ty(wv0) and ty_is_dict_ty(aty)):
            argv.append(bind_method_list_arg(m, f, env, ci, mi, i, args[i], av, aty, wv0))
            i += 1
            continue
        if bad_elem_container(m.imports, aty, wv0) == 1:
            pcm: int = promote_container(m, f, av, aty, wv0)
            if pcm < 0:
                unsup("method argument type mismatch: " + attr +
                      " want=" + wv0 + " got=" + aty)
            av = pcm
        elif aty != wv0:
            hole: bool = False
            if aty == "unknown" or wv0 == "unknown" or aty == "" or wv0 == "":
                hole = True
            elif (is_num_ty(aty) == 1 and is_num_ty(wv0) == 1) or (aty == IR_BOOL and wv0 == IR_INT):
                hole = True
            elif ty_is_dict_ty(aty) and ty_is_dict_ty(wv0):
                hole = True
            elif ty_is_set_ty(aty) and ty_is_set_ty(wv0):
                hole = True
            elif ty_is_tuple_ty(aty) == 1 and ty_is_tuple_ty(wv0) == 1:
                hole = True
            elif (ty_opt_inner(wv0) != "" and (aty == IR_NONE or aty == ty_opt_inner(wv0) or
                                               ty_opt_inner(aty) == ty_opt_inner(wv0))):
                # T / T|None / None passed to an Optional[T] method parameter.
                hole = True
            elif cls_assignable_ty(m.imports, wv0, aty) == 1:
                hole = True
            if not hole:
                unsup("method argument type mismatch: " + attr +
                      " want=" + wv0 + " got=" + aty)
        av = coerce(m, f, av, aty, wv0)
        argv.append(av)
        i += 1
    rty: str = ci.lk_rets[mi]
    slot: int = ci.lk_slots[mi]
    fidx: int = -1
    # Imported modules allow external subclasses; only explicit base calls or sealed entry classes devirtualize.
    if (direct or (m.identity.entry == 1 and cls_sealed(m.imports, ci))) and slot >= 0 and slot < len(ci.vtable):
        fidx = ci.vtable[slot]
    if direct and fidx < 0:
        unsup("unresolved unbound method: " + attr)
    res: int = -1
    if fidx >= 0:
        # Skip delta adjustment when the vtable slot holds a thunk (delta is already baked in).
        want_cid: int = own_c
        if mi_is_thunk_fidx(m, fidx):
            want_cid = ci.cid
        argv[0] = mi_call_self_adjust(m, f, argv[0], self_cid, want_cid)
        res = e_call_direct(m, f, fidx, rty, argv)
    else:
        res = e_vcall(m, f, slot, rty, argv)
    rc_method_result(m, f, res, rty)
    release_arguments(m, f, pins)
    return res
def gen_sys_exit(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # sys.exit accepts int, str, None, or no args.
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab.startswith("keyword ") and lab != "args:":
            unsup("sys.exit keyword argument")
        ig += 1
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 1:
        unsup("sys.exit argument count")
    if not args:
        e_call_rt_void(m, f, "pa_sys_exit", [e_const_int(m, f, 0)])
        return e_const_none(m, f)
    at: str = expr_type(m, env, args[0])
    if at == IR_STR:
        avs: int = gen_expr(m, f, env, args[0])
        e_call_rt_void(m, f, "pa_sys_exit_str", [avs])
        return e_const_none(m, f)
    if at == IR_NONE:
        # Evaluate None literal arg for order before calling exit(0).
        gen_expr(m, f, env, args[0])
        e_call_rt_void(m, f, "pa_sys_exit", [e_const_int(m, f, 0)])
        return e_const_none(m, f)
    if at != IR_INT and at != IR_BOOL:
        unsup("sys.exit(" + at + ")")
    av: int = gen_expr(m, f, env, args[0])
    av = coerce(m, f, av, at, IR_INT)
    e_call_rt_void(m, f, "pa_sys_exit", [av])
    return e_const_none(m, f)

def gen_time_perf_counter(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # time.perf_counter() calls pa_time_perf_counter() returning float in %xmm0.
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab.startswith("keyword ") and lab != "args:":
            unsup("time.perf_counter keyword argument")
        ig += 1
    args: list[Node] = maybe_grp(n, "args:")
    if args:
        unsup("time.perf_counter argument count")
    return e_call_rt(m, f, "pa_time_perf_counter", IR_FLOAT, [])
def gen_file_write(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab.startswith("keyword ") and lab != "args:":
            unsup("file.write keyword argument")
        ig += 1
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("file.write argument count")
    at: str = expr_type(m, env, args[0])
    if at != IR_STR and at != "unknown":
        unsup("file.write(" + at + ")")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    av: int = gen_expr(m, f, env, args[0])
    return e_call_rt(m, f, "pa_file_write", IR_INT, [recv, av])

def gen_file_read(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    # read/readline/readlines default size to -1 and push returned heap value to temp stack.
    if call_has_keywords(n) == 1:
        unsup("file method keyword argument")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 1:
        unsup("file." + attr + " argument count")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    nv: int = 0
    if not args:
        nv = e_const_int(m, f, -1)
    else:
        at: str = expr_type(m, env, args[0])
        av: int = gen_expr(m, f, env, args[0])
        nv = coerce(m, f, av, at, IR_INT)
    if attr == "readlines":
        rvl: int = e_call_rt(m, f, "pa_file_readlines", "list[str]", [recv, nv])
        rc_temp_push_borrowed(m, f, rvl)
        return rvl
    fn: str = "pa_file_read"
    if attr == "readline":
        fn = "pa_file_readline"
    rv: int = e_call_rt(m, f, fn, IR_STR, [recv, nv])
    rc_temp_push_borrowed(m, f, rv)
    return rv

def gen_file_close(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    # close/flush return void; expression statements append const.none.
    if call_has_keywords(n) == 1:
        unsup("file method keyword argument")
    args: list[Node] = maybe_grp(n, "args:")
    if args:
        unsup("file." + attr + " argument count")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    fn: str = "pa_file_close"
    if attr == "flush":
        fn = "pa_file_flush"
    e_call_rt_void(m, f, fn, [recv])
    return e_const_none(m, f)


def gen_file_misc(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    if call_has_keywords(n) == 1:
        unsup("file method keyword argument")
    args: list[Node] = maybe_grp(n, "args:")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    if attr in ("tell", "fileno"):
        if args:
            unsup("file." + attr + " argument count")
        rtn: str = "pa_file_tell"
        if attr == "fileno":
            rtn = "pa_file_fileno"
        return e_call_rt(m, f, rtn, IR_INT, [recv])
    if attr == "seek":
        if len(args) < 1 or len(args) > 2:
            unsup("file.seek argument count")
        ot: str = expr_type(m, env, args[0])
        ov: int = gen_expr(m, f, env, args[0])
        ov = coerce(m, f, ov, ot, IR_INT)
        wv: int = 0
        if len(args) > 1:
            wt: str = expr_type(m, env, args[1])
            wv = gen_expr(m, f, env, args[1])
            wv = coerce(m, f, wv, wt, IR_INT)
        else:
            wv = e_const_int(m, f, 0)
        return e_call_rt(m, f, "pa_file_seek", IR_INT, [recv, ov, wv])
    if attr == "truncate":
        if len(args) > 1:
            unsup("file.truncate argument count")
        sv: int = e_const_int(m, f, -1)
        if len(args) == 1:
            st: str = expr_type(m, env, args[0])
            sv = gen_expr(m, f, env, args[0])
            sv = coerce(m, f, sv, st, IR_INT)
        return e_call_rt(m, f, "pa_file_truncate", IR_INT, [recv, sv])
    if (attr == "isatty" or attr == "readable" or attr == "writable" or
            attr == "seekable"):
        if args:
            unsup("file." + attr + " argument count")
        rfn: str = "pa_file_isatty"
        if attr == "readable":
            rfn = "pa_file_readable"
        elif attr == "writable":
            rfn = "pa_file_writable"
        elif attr == "seekable":
            rfn = "pa_file_seekable"
        return e_call_rt(m, f, rfn, IR_BOOL, [recv])
    if attr == "writelines":
        if len(args) != 1:
            unsup("file.writelines argument count")
        lt: str = expr_type(m, env, args[0])
        if ty_is_list_ty(lt) == 0 and ty_is_tuple_ty(lt) == 0:
            unsup("file.writelines(" + lt + ")")
        lv: int = gen_expr(m, f, env, args[0])
        e_call_rt_void(m, f, "pa_file_writelines", [recv, lv])
        return e_const_none(m, f)
    unsup("file method ." + attr)
    return e_const_int(m, f, 0)


OPEN_PARAMS: list[str] = ["file", "mode", "buffering", "encoding", "errors",
                          "newline", "closefd", "opener"]

def open_param_index(nm: str) -> int:
    i: int = 0
    while i < len(OPEN_PARAMS):
        if OPEN_PARAMS[i] == nm:
            return i
        i += 1
    return -1

def open_newline_const(n: Node) -> int:
    # open() newline must be a literal (None, "", "\n", "\r", "\r\n") mapped to 0..4.
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        unsup("open newline must be a literal")
    inner: str = const_inner(n.head)
    if inner == "None":
        return 0
    if len(inner) < 2:
        unsup("open newline value")
    q: str = inner[0]
    if q != chr(34) and q != chr(39):
        unsup("open newline value")
    s: str = decode_str_inner(inner[1:len(inner) - 1])
    if not s:
        return 1
    if s == chr(10):
        return 2
    if s == chr(13):
        return 3
    if s == chr(13) + chr(10):
        return 4
    unsup("open newline value")
    return 0

def check_file_text_option(m: IrMod, f: IrFn, v: int, ty: str, what: str) -> None:
    if v < 0 or ty == IR_STR or ty == IR_NONE:
        return
    if ty not in ("unknown", "object"):
        unsup("open " + what + " type " + ty)
    # Validate object arg is None (0) or str before passing to pa_file_config.
    check: int = fn_new_block(f, "open.option.check")
    check2: int = fn_new_block(f, "open.option.check2")
    bad: int = fn_new_block(f, "open.option.bad")
    ok: int = fn_new_block(f, "open.option.ok")
    e_jump(m, f, check)
    fn_switch(f, check)
    e_branch(m, f, e_call_rt(m, f, "pa_any_is_none", IR_BOOL, [v]), ok, check2)
    fn_switch(f, check2)
    e_branch(m, f, e_call_rt(m, f, "pa_is_str", IR_BOOL, [v]), ok, bad)
    fn_switch(f, bad)
    mod_raise_type_msg(m, f, "TypeError", "open " + what + " must be str or None")
    e_jump(m, f, ok)
    fn_switch(f, ok)


def gen_open(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # open() evaluates positional then keyword args in order (including dropped newline);
    # calls pa_file_config when encoding or errors is provided.
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 8:
        unsup("open argument count")
    bound: list[int] = []
    bty: list[str] = []
    bnode: list[Node] = []
    i: int = 0
    while i < 8:
        bound.append(-1)
        bty.append("")
        bnode.append(Node())
        i += 1
    i = 0
    while i < len(args):
        if args[i].kind == "BIN" and args[i].head == "Starred":
            unsup("open starred argument")
        bound[i] = gen_expr(m, f, env, args[i])
        bty[i] = expr_type(m, env, args[i])
        bnode[i] = args[i]
        i += 1
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab.startswith("keyword "):
            if lab == "keyword **:":
                unsup("open **kwargs")
            kname: str = lab[8:len(lab) - 1]
            kidx: int = open_param_index(kname)
            if kidx < 0:
                unsup("open unexpected keyword " + kname)
            if bound[kidx] >= 0:
                unsup("open multiple values for " + kname)
            kv: list[Node] = n.groups[ig].kids
            if len(kv) != 1:
                unsup("open keyword shape")
            bound[kidx] = gen_expr(m, f, env, kv[0])
            bty[kidx] = expr_type(m, env, kv[0])
            bnode[kidx] = kv[0]
        ig += 1
    if bound[0] < 0:
        unsup("open missing file argument")
    if bound[7] >= 0:
        unsup("open opener argument")
    # Path args convert via pa_path_str; unknown args use pa_any_path_str probe.
    if bty[0] == "pathlib.Path":
        pv0: int = e_call_rt(m, f, "pa_path_str", IR_STR, [bound[0]])
        rc_temp_push(m, f, pv0)
        bound[0] = pv0
    elif bty[0] == "unknown":
        pv0u: int = e_call_rt(m, f, "pa_any_path_str", IR_STR, [bound[0]])
        rc_temp_push(m, f, pv0u)
        bound[0] = pv0u
    elif bty[0] != IR_STR and bty[0] != IR_INT:
        unsup("open path type " + bty[0])
    mode: int = 0
    if bound[1] < 0:
        mode = e_const_int(m, f, 0)
    else:
        if bty[1] != IR_STR:
            unsup("open mode type " + bty[1])
        mode = bound[1]
    buffering: int = 0
    if bound[2] < 0:
        buffering = e_const_int(m, f, -1)
    else:
        buffering = coerce(m, f, bound[2], bty[2], IR_INT)
    nl: int = 0
    if bound[5] >= 0:
        nl = open_newline_const(bnode[5])
    closefd: int = 0
    if bound[6] < 0:
        closefd = e_const_int(m, f, 1)
    else:
        closefd = coerce(m, f, bound[6], bty[6], IR_INT)
    pathv: int = bound[0]
    fdv: int = 0
    if bty[0] == IR_INT:
        # open(fd) emits path constant 0 after closefd and passes fd as arg 2.
        fdv = bound[0]
        pathv = e_const_int(m, f, 0)
    else:
        fdv = e_const_int(m, f, -1)
    nlv: int = e_const_int(m, f, nl)
    check_file_text_option(m, f, bound[3], bty[3], "encoding")
    check_file_text_option(m, f, bound[4], bty[4], "errors")
    v: int = e_call_rt(m, f, "pa_file_open", IR_FILE,
                       [pathv, fdv, mode, buffering, nlv, closefd])
    rc_temp_push_borrowed(m, f, v)
    if bound[3] >= 0 or bound[4] >= 0:
        encv: int = bound[3] if bound[3] >= 0 else e_const_int(m, f, 0)
        errv: int = bound[4] if bound[4] >= 0 else e_const_int(m, f, 0)
        e_call_rt_void(m, f, "pa_file_config", [v, encv, errv])
    return v

def name_val_ty(m: IrMod, env: Env, nm: str) -> str:
    vi: int = env.find(nm)
    if vi >= 0:
        return env.tys[vi]
    gi: int = gfind(m, nm)
    if gi >= 0:
        return m.globals_t[gi]
    return ""

def gen_dyn_unknown_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    # Unknown callee: evaluate callee then args, box float args with pa_any_from_f64,
    # and register unknown return via RcTempUnknown.
    if call_has_keywords(n) == 1:
        unsup("dynamic call keyword argument")
    args: list[Node] = maybe_grp(n, "args:")
    callee: int = gen_expr(m, f, env, fn0)
    argvs: list[int] = []
    boxed: bool = False
    i: int = 0
    while i < len(args):
        if args[i].kind == "BIN" and args[i].head == "Starred":
            unsup("dynamic call *args")
        aty: str = expr_type(m, env, args[i])
        av: int = gen_expr(m, f, env, args[i])
        if aty == IR_FLOAT:
            av = e_call_rt(m, f, "pa_any_from_f64", "unknown", [av])
            rc_temp_push_unknown(m, f, av)
            boxed = True
        argvs.append(av)
        i += 1
    res: int = e_call_ind(m, f, callee, "unknown", argvs)
    if boxed:
        m.facts.dyn_box_sites.append(str(f.idx) + ":" + str(res))
    rc_temp_push_unknown(m, f, res)
    return res
