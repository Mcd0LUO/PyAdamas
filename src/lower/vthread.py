# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

def vt_isolated() -> int:
    return 1 if os.getenv("PYADAMAS_VT_ISOLATE") != None else 0


def vt_chan_ty(n: Node) -> str:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 2 or call_has_keywords(n) == 1 or args[0].head[0:5] != "Name(":
        unsup("make_chan expects (element type, capacity)")
    et: str = head_args(args[0].head)
    if et == IR_BOOL:
        et = IR_INT
    if et != IR_INT and et != IR_FLOAT and et != IR_STR and et != "unknown":
        unsup("make_chan element type " + et)
    if (et == IR_STR or et == "unknown") and vt_isolated() == 1:
        unsup("isolated channels require scalar elements")
    return "chan[" + et + "]"


def vt_builtin(m: IrMod, f: IrFn, env: Env, n: Node, name: str) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if name == "make_chan":
        ty: str = vt_chan_ty(n)
        if expr_type(m, env, args[1]) != IR_INT:
            unsup("make_chan capacity must be int")
        cap: int = gen_expr(m, f, env, args[1])
        kind: int = own_kind_of(m.imports, ty[5:len(ty) - 1])
        ch: int = e_call_rt(m, f, "pa_chan_new", ty, [e_const_int(m, f, kind), cap])
        rc_temp_push(m, f, ch)
        return ch
    if len(args) != 1 or call_has_keywords(n) == 1:
        unsup(name + " expects one argument")
    want: str = "vthread" if name == "join" else IR_INT
    if expr_type(m, env, args[0]) != want:
        unsup(name + " argument must be " + want)
    e_call_rt_void(m, f, "pa_vt_" + name, [gen_expr(m, f, env, args[0])])
    return e_const_none(m, f)


def vt_method(m: IrMod, f: IrFn, env: Env, n: Node, recv: Node, ty: str, attr: str) -> int:
    et: str = ty[5:len(ty) - 1]
    args: list[Node] = maybe_grp(n, "args:")
    if call_has_keywords(n) == 1:
        unsup("channel keyword arguments")
    ch: int = gen_expr(m, f, env, recv)
    if attr == "send" and len(args) == 1:
        src: str = expr_type(m, env, args[0])
        if (src != et and et != "unknown" and not (et == IR_FLOAT and src == IR_INT)
                and not (src == "unknown" and et == IR_INT)):
            unsup("cannot send " + src + " to " + ty)
        v: int = coerce(m, f, gen_expr(m, f, env, args[0]), src, et)
        if et == IR_FLOAT:
            e_call_rt_void(m, f, "pa_chan_send_f", [ch, v])
        else:
            retain_elem_kind(m, f, v, own_kind_of(m.imports, et), src)
            e_call_rt_void(m, f, "pa_chan_send", [ch, v])
        return e_const_none(m, f)
    if attr == "recv" and len(args) == 0:
        rt: str = "pa_chan_recv_f" if et == IR_FLOAT else "pa_chan_recv"
        res: int = e_call_rt(m, f, rt, et, [ch])
        rc_method_result(m, f, res, et)
        return res
    unsup("channel method or arity: " + attr)
    return -1


def vt_check_transfers(f: IrFn, args: list[int], types: list[str]) -> None:
    if vt_isolated() == 0:
        return
    # Both binders have flattened defaults and keywords; exclude the callee.
    i: int = 0
    while i < len(args):
        t: str = types[i]
        if t == "unknown":
            t = fn_vty(f, args[i])
        if (t != IR_INT and t != IR_BOOL and t != IR_FLOAT and t != IR_NONE and
                t != "vthread" and not t.startswith("chan[") and t != "unknown"):
            unsup("isolated go cannot transfer " + t)
        i += 1


def vt_spawn_pymod_values(m: IrMod, f: IrFn, callee: int, fi: int,
                          argv0: list[int], atys0: list[str]) -> int:
    vt_check_transfers(f, argv0, atys0)
    params: list[str] = m.imports.functions[fi].params
    defs: list[str] = m.imports.functions[fi].defaults
    ret: str = m.imports.functions[fi].ret
    fty: str = pymod_ftype(params, defs, ret)
    idx: int = ft_wrap_fidx(m)
    wf: IrFn = IrFn(idx, "__pa_go_pymod_" + str(idx), IR_NONE)
    m.vt_wrappers.append(wf)
    fn_new_block(wf, "entry")
    fn_switch(wf, 0)
    wf.fn_mark = e_call_rt(m, wf, "pa_rc_mark", IR_INT, [])
    wf.env_slot = fn_slot_new(wf, "unknown")
    wf.captures.append(ClosureEntry("", fty, 0))
    captured: list[int] = [callee]
    argv: list[int] = []
    i: int = 0
    while i < len(argv0):
        # argv0 and atys0 are flattened together, unlike the signature with its * marker.
        wf.captures.append(ClosureEntry("", atys0[i], 0))
        captured.append(argv0[i])
        argv.append(env_read(m, wf, i + 1))
        i += 1
    target: int = env_read(m, wf, 0)
    result: int = e_call_ind(m, wf, target, ret, argv)
    if is_heap(m.imports, ret):
        rc_dec(m, wf, result)
    elif ret == "unknown":
        rc_dec_unknown(m, wf, result)
    e_return(m, wf, e_const_none(m, wf))
    code: int = builder_def(m, f, IR_INT, rec_reference("func.code", idx))
    count: int = e_const_int(m, f, len(captured))
    cl: int = e_call_rt(m, f, "pa_closure_new", fty, [code, count])
    rc_temp_push_borrowed(m, f, cl)
    i = 0
    while i < len(captured):
        ty: str = wf.captures[i].ty
        v: int = captured[i]
        retain_elem_kind(m, f, v, own_kind_of(m.imports, ty), ty)
        cell: int = e_list_new(m, f, [v], "list[" + ty + "]")
        rc_temp_push(m, f, cell)
        rc_inc(m, f, cell)
        e_field_set(m, f, cl, 16 + 8 * i, cell)
        i += 1
    h: int = e_call_rt(m, f, "pa_vt_spawn", "vthread", [cl])
    rc_temp_push(m, f, h)
    rc_temp_take(m, f, cl)
    return h


def vt_go_pymod(m: IrMod, f: IrFn, env: Env, call: Node, mod: str, member: str,
                from_nm: str) -> int:
    fi: int = pymod_fn_row(m.imports, mod, member)
    if fi < 0:
        unsup("go import " + mod + " member " + member + " (module member table not modeled)")
    params: list[str] = m.imports.functions[fi].params
    defs: list[str] = m.imports.functions[fi].defaults
    ret: str = m.imports.functions[fi].ret
    fn: Node = grp(call, "func:")[0]
    callee: int = -1
    if from_nm != "":
        # from-import binding: same slot/global load as pymod_call_bound.
        fty: str = pymod_ftype(params, defs, ret)
        gi: int = gfind(m, from_nm)
        si: int = fn_slot_find(f, from_nm)
        if si >= 0 or gi < 0:
            if si < 0:
                unsup("from-import " + from_nm + "  (binding global missing)")
            callee = local_read(m, f, si, fty)
        else:
            callee = e_load_global(m, f, gi, fty)
    else:
        callee = pymod_fn_value(m, f, fn.kids[0], mod, member)
    args: list[Node] = maybe_grp(call, "args:")
    kw_name: list[str] = []
    kw_node: list[Node] = []
    i: int = 0
    while i < len(call.groups):
        lab: str = call.groups[i].label
        if lab.startswith("keyword "):
            kw_name.append(lab[8:len(lab) - 1])
            kw_node.append(call.groups[i].kids[0])
        i += 1
    npos: int = 0
    while npos < len(params):
        if params[npos][0:1] == "*":
            break
        npos += 1
    vals: list[int] = []
    hasv: list[int] = []
    atys: list[str] = []
    i = 0
    while i < len(params):
        vals.append(-1)
        hasv.append(0)
        atys.append("")
        i += 1
    pos: int = 0
    while pos < len(args):
        if pos >= npos:
            unsup("go import " + mod + " member " + member + "  (too many positional arguments)")
        pty0: str = params[pos]
        exp_p0: str = m.expect
        m.expect = pty0
        aty0: str = pymod_actual_type(m, f, env, fi, pos, args[pos])
        av0: int = gen_expr(m, f, env, args[pos])
        m.expect = exp_p0
        vals[pos] = av0
        hasv[pos] = 1
        atys[pos] = aty0
        pos += 1
    j: int = 0
    while j < len(kw_name):
        pi: int = -1
        k2: int = 0
        while k2 < len(params):
            if params[k2] != "*":
                if pymod_param_name(m.imports, fi, k2) == kw_name[j]:
                    pi = k2
            k2 += 1
        if pi < 0:
            unsup("go import " + mod + " member " + member + "  (unknown keyword argument " + kw_name[j] + ")")
        if hasv[pi] == 1:
            unsup("go import " + mod + " member " + member + "  (duplicate argument " + kw_name[j] + ")")
        pty1: str = params[pi]
        exp_p1: str = m.expect
        m.expect = pty1
        aty1: str = pymod_actual_type(m, f, env, fi, pi, kw_node[j])
        av1: int = gen_expr(m, f, env, kw_node[j])
        m.expect = exp_p1
        vals[pi] = av1
        hasv[pi] = 1
        atys[pi] = aty1
        j += 1
    i = 0
    while i < len(params):
        if hasv[i] == 1 and atys[i] != params[i]:
            vals[i] = bind_coerce_ty(m, f, vals[i], atys[i], params[i])
            atys[i] = params[i]
        i += 1
    argv0: list[int] = []
    avatys: list[str] = []
    i = 0
    while i < len(params):
        pty: str = params[i]
        if pty == "*":
            i += 1
            continue
        if pty.startswith("*"):
            unsup("go import " + mod + " member " + member + " (unsupported *args)")
        if hasv[i] == 0:
            if i < len(defs) and defs[i] != "":
                if defs[i] == "x":
                    unsup("go import " + mod + " member " + member + " default value is not literalizable")
                vals[i] = pymod_call_default(m, f, fn, callee, i, pty, defs[i])
            else:
                unsup("go import " + mod + " member " + member + "  (too few arguments)")
        argv0.append(vals[i])
        avatys.append(params[i])
        i += 1
    return vt_spawn_pymod_values(m, f, callee, fi, argv0, avatys)


def vt_go(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    if len(n.kids) != 1 or n.kids[0].kind != "CALL":
        unsup("go requires a function call")
    call: Node = n.kids[0]
    func: Node = grp(call, "func:")[0]
    if is_attribute_expr(func) and len(func.kids) == 1:
        mod: str = pymod_node_module(m.imports, func.kids[0])
        if mod != "":
            member: str = func.head[11:len(func.head) - 1]
            return vt_go_pymod(m, f, env, call, mod, member, "")
    if func.head[0:5] != "Name(":
        unsup("go requires a known function")
    name: str = head_args(func.head)
    fi: int = fn_find(m, name)
    if fi <= 0 or fn_name_count(m, name) != 1 or m.fn_async[fi - 1] != 0:
        # A from-imported ordinary function is spawned through its module member row.
        fr: PySymbolBinding = pymod_from_row(m.imports, name)
        if fr.kind == 1:
            return vt_go_pymod(m, f, env, call, fr.mod, fr.member, name)
        unsup("go requires an unambiguous ordinary function: " + name)
    if f.self_name != name and expr_type(m, env, func) != fn_fty(m, fi):
        unsup("go function signature mismatch: " + name)
    return gen_call_bind(m, f, env, call, func, fi, name, 1)


def vt_spawn(m: IrMod, f: IrFn, fi: int, callee: int, args: list[int]) -> int:
    vt_check_transfers(f, args, m.fn_info[fi - 1].params)
    # Keep prescanned indices for regular defs/methods/ctors; append wrapper bodies at end.
    idx: int = ft_wrap_fidx(m)
    wf: IrFn = IrFn(idx, "__pa_go_" + str(idx), IR_NONE)
    m.vt_wrappers.append(wf)
    fn_new_block(wf, "entry")
    fn_switch(wf, 0)
    wf.fn_mark = e_call_rt(m, wf, "pa_rc_mark", IR_INT, [])
    wf.env_slot = fn_slot_new(wf, "unknown")
    fty: str = fn_fty(m, fi)
    wf.captures.append(ClosureEntry("", fty, 0))
    target: int = env_read(m, wf, 0)
    captured: list[int] = [callee]
    argv: list[int] = []
    i: int = 0
    while i < len(args):
        at: str = m.fn_info[fi - 1].params[i]
        if at == "unknown":
            at = fn_vty(f, args[i])
        wf.captures.append(ClosureEntry("", at, 0))
        captured.append(args[i])
        argv.append(env_read(m, wf, i + 1))
        i += 1
    # Threads discard return values but must take and release the returned reference.
    rt: str = m.fn_info[fi - 1].abi_return
    result: int = e_call_ind(m, wf, target, rt, argv)
    if is_heap(m.imports, rt):
        rc_dec(m, wf, result)
    elif rt == "unknown":
        rc_dec_unknown(m, wf, result)
    e_return(m, wf, e_const_none(m, wf))
    code: int = builder_def(m, f, IR_INT, rec_reference("func.code", idx))
    count: int = e_const_int(m, f, len(captured))
    cl: int = e_call_rt(m, f, "pa_closure_new", fty, [code, count])
    rc_temp_push_borrowed(m, f, cl)
    i = 0
    while i < len(captured):
        ty: str = wf.captures[i].ty
        v: int = captured[i]
        retain_elem_kind(m, f, v, own_kind_of(m.imports, ty), ty)
        cell: int = e_list_new(m, f, [v], "list[" + ty + "]")
        rc_temp_push(m, f, cell)
        rc_inc(m, f, cell)
        e_field_set(m, f, cl, 16 + 8 * i, cell)
        i += 1
    h: int = e_call_rt(m, f, "pa_vt_spawn", "vthread", [cl])
    rc_temp_push(m, f, h)
    rc_temp_take(m, f, cl)
    return h
