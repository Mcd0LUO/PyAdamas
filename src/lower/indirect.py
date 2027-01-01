# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


def gen_value_varargs_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                           et: str, ret: str) -> int:
    # Positional args of a func(*T) -> R value (including *seq expansion) pack into one list[T]; return type stays R.
    if len(maybe_grp(n, "keywords:")) > 0:
        unsup("call of varargs function value with keyword arguments")
    args: list[Node] = maybe_grp(n, "args:")
    calee: int = gen_expr(m, f, env, fn0)
    lty: str = "list[" + et + "]"
    kind: int = heap_arg_of(m.imports, et)
    lst: int = -1
    i: int = 0
    while i < len(args):
        a: Node = args[i]
        if a.kind == "BIN" and a.head == "Starred":
            inner: Node = a.kids[0]
            stt: str = expr_type(m, env, inner)
            sv: int = gen_expr(m, f, env, inner)
            if lst < 0:
                z0: int = e_const_int(m, f, 0)
                zk: int = e_const_int(m, f, kind)
                lst = e_call_rt(m, f, "pa_list_new", lty, [z0, zk])
                rc_temp_push(m, f, lst)
            if stt == IR_STR:
                sl: int = e_call_rt(m, f, "pa_str_to_list", "list[str]", [sv])
                rc_temp_push_borrowed(m, f, sl)
                sv = sl
                stt = "list[str]"
            elif not (ty_is_list_ty(stt) == 1 or ty_is_tuple_ty(stt) == 1 or stt == "unknown"):
                unsup("cannot expand " + stt + " into *args")
            e_call_rt_void(m, f, "pa_list_extend", [lst, sv])
            i += 1
            continue
        at: str = expr_type(m, env, a)
        av: int = gen_expr(m, f, env, a)
        av = coerce(m, f, av, at, et)
        if lst < 0:
            z0b: int = e_const_int(m, f, 0)
            zkb: int = e_const_int(m, f, kind)
            lst = e_call_rt(m, f, "pa_list_new", lty, [z0b, zkb])
            rc_temp_push(m, f, lst)
        if is_heap(m.imports, et) == 1:
            rc_inc(m, f, av)
        elif et == "unknown":
            if is_heap(m.imports, at) == 1:
                rc_inc(m, f, av)
            elif at == "unknown":
                rc_inc_unknown(m, f, av)
        e_call_rt_void(m, f, "pa_list_append", [lst, av, e_const_int(m, f, kind)])
        i += 1
    if lst < 0:
        z0c: int = e_const_int(m, f, 0)
        zkc: int = e_const_int(m, f, kind)
        lst = e_call_rt(m, f, "pa_list_new", lty, [z0c, zkc])
        rc_temp_push(m, f, lst)
    # pymod_call_value already registers a dynamic return.
    res: int = pymod_call_value(m, f, calee, [lst], ret)
    if is_heap(m.imports, ret) == 1:
        rc_temp_push(m, f, res)
    elif ret == "unknown" and not m.policy.owned_temporaries:
        rc_temp_push_unknown(m, f, res)
    return res


def bind_callback_defaults(m: IrMod, f: IrFn, env: Env, n: Node, fn: Node, ty: str) -> int:
    # Name, subscript, and returned function objects are evaluated once; full positional calls take the original path.
    args: list[Node] = maybe_grp(n, "args:")
    parts: list[str] = m.semantic.types.signature(ty)
    size: int = len(parts) - 1
    keywords: bool = call_has_keywords(n) == 1
    if size <= 0 or len(args) > size or (len(args) == size and not keywords):
        return -2
    params: list[str] = []
    for item in parts[:size]:
        if item.startswith("*"):
            return -2
        params.append(ty_param_default(item)[0])
    ret: str = parts[size]
    abi: str = ty_func(params, ret)
    rows: list[int] = m.imports.callback_rows.get(abi, [])
    for arg in args:
        if arg.head == "Starred":
            return -2
    local: list[int] = []
    for j, info in enumerate(m.fn_info):
        if info.parent != 0 and j + 1 not in m.default_offsets:
            continue
        if info.abi_return == ret and same_str_list(info.params, params):
            meta: list[int] = fn_meta(m, j + 1)
            if meta[0] == size and meta[1] + meta[2] + meta[3] == 0 and 1 in meta[4:]:
                local.append(j + 1)
    if not rows and not local:
        return -2
    names: list[str] = m.imports.functions[rows[0]].names if rows else fn_pnames_of(m, local[0])
    if keywords:
        for candidate in rows:
            if not same_str_list(names, m.imports.functions[candidate].names):
                unsup("ambiguous callback keyword names")
        for fi in local:
            if not same_str_list(names, fn_pnames_of(m, fi)):
                unsup("ambiguous callback keyword names")
    callee: int = gen_expr(m, f, env, fn)
    pins: list[int] = []
    pin_argument(m, f, callee, pins)
    values: list[int] = [-1] * size
    for pos, arg0 in enumerate(args):
        v: int = gen_expr(m, f, env, arg0)
        pin_argument(m, f, v, pins)
        src: str = expr_type(m, env, arg0)
        check_list_actual(m, f, env, arg0, src, params[pos])
        values[pos] = bind_coerce_ty(m, f, v, src, params[pos])
    for group in n.groups:
        if group.label.startswith("keyword "):
            key: str = group.label[8:len(group.label) - 1]
            index: int = idx_in_list(key, names)
            if index < 0 or index >= size or values[index] >= 0:
                unsup("invalid callback keyword: " + key)
            value: int = gen_expr(m, f, env, group.kids[0])
            pin_argument(m, f, value, pins)
            src = expr_type(m, env, group.kids[0])
            check_list_actual(m, f, env, group.kids[0], src, params[index])
            values[index] = bind_coerce_ty(m, f, value, src, params[index])
    for i in range(size):
        if values[i] < 0:
            choices: list[int] = []
            for target in local:
                if fn_meta(m, target)[4 + i] == 1:
                    choices.append(target)
            values[i] = alias_default(m, f, env, choices, i, params[i], callee, rows)
    result: int = e_call_ind(m, f, callee, ret, values)
    release_arguments(m, f, pins)
    rc_method_result(m, f, result, ret)
    return result


def gen_indirect_value_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                            cnm: str, wantf: list[str], retf: str) -> int:
    # Evaluate the callee first, then evaluate and convert positional args in order. *x fills fixed
    # slots first; remaining values pack per varargs rules. When a definition is found, fill defaults
    # from its declaration; wrapper *args forwards via a single list[T].
    bfi: int = ft_bind_fi(m.imports, cnm)
    if bfi > 0:
        return gen_call_bind(m, f, env, n, fn0, bfi, cnm, 0, 1)
    if len(wantf) == 1 and wantf[0] != "*" and wantf[0][0:1] == "*":
        return gen_value_varargs_call(m, f, env, n, fn0, wantf[0][1:len(wantf[0])], retf)
    dfi: int = fnval_def_find(m, cnm)
    aw0: list[Node] = maybe_grp(n, "args:")
    kw0: list[Node] = maybe_grp(n, "keywords:")
    npos: int = 0
    nkw: int = 0
    hv: int = 0
    hk: int = 0
    if dfi > 0:
        dm0: list[int] = fn_meta(m, dfi)
        npos = dm0[0]
        nkw = dm0[1]
        hv = dm0[2]
        hk = dm0[3]
        okd: bool = True
        if hk == 1 or len(kw0) > 0:
            okd = False
        if hv == 0 and len(aw0) > npos + nkw:
            okd = False
        dn0: Node = m.fn_nodes[dfi - 1]
        ndp: int = len(dn0.defaults)
        ndk: int = len(dn0.kw_defaults)
        jz: int = len(aw0)
        while jz < npos + nkw:
            if jz < npos:
                if jz < npos - ndp:
                    okd = False
            else:
                if jz - npos < nkw - ndk:
                    okd = False
            jz += 1
        if not okd:
            dfi = -1
            hv = 0
    wf: list[str] = []
    wd: list[str] = []
    if dfi > 0:
        wf = m.fn_info[dfi - 1].params
    else:
        i: int = 0
        while i < len(wantf):
            t: str = wantf[i]
            if t == "*" or t.startswith("*") or t.startswith("**"):
                unsup("call of function value with defaults/varargs: " + cnm)
            # Imported literals are raw interface values, not encoded bound-method tokens.
            pd: list[str] = ty_param_default(t)
            wf.append(pd[0])
            wd.append(pd[1])
            i += 1
    nfix: int = len(wf)
    if dfi > 0:
        nfix = npos + nkw
    calee: int = gen_expr(m, f, env, fn0)
    pins: list[int] = []
    pin_argument(m, f, calee, pins)
    argsf: list[Node] = maybe_grp(n, "args:")
    avf: list[int] = []
    pos_i: int = 0
    lty: str = ""
    vty: str = ""
    vk: int = 0
    vlist: int = -1
    if dfi > 0 and hv == 1:
        if nkw > 0:
            unsup("indirect call with '*args' and keyword-only parameters")
        lty = wf[npos + nkw]
        vty = m.semantic.types.list_element(lty)
        if vty == "":
            vty = "unknown"
        vk = list_kind_filled_ty(m.imports, lty)
    i = 0
    while i < len(argsf):
        a: Node = argsf[i]
        if a.kind == "BIN" and a.head == "Starred":
            inner: Node = a.kids[0]
            stt: str = expr_type(m, env, inner)
            if dfi > 0 and hv == 1 and pos_i >= npos:
                s2: int = gen_expr(m, f, env, inner)
                if stt == IR_STR:
                    sl2: int = e_call_rt(m, f, "pa_str_to_list", "list[str]", [s2])
                    rc_temp_push_borrowed(m, f, sl2)
                    s2 = sl2
                    stt = "list[str]"
                elif not (ty_is_list_ty(stt) == 1 or ty_is_tuple_ty(stt) == 1 or
                          stt == "unknown"):
                    unsup("cannot expand " + stt + " into *args")
                if vlist < 0:
                    z0a: int = e_const_int(m, f, 0)
                    zka: int = e_const_int(m, f, vk)
                    vlist = e_call_rt(m, f, "pa_list_new", lty, [z0a, zka])
                    rc_temp_push(m, f, vlist)
                e_call_rt_void(m, f, "pa_list_extend", [vlist, s2])
                i += 1
                continue
            if pos_i >= nfix:
                unsup("call argument count mismatch: " + cnm)
            fill_end: int = nfix
            if dfi > 0 and m.policy.call_binding:
                # Positional slots stop before keyword-only parameters.
                fill_end = npos
            if ty_is_tuple_ty(stt) == 1 and stt.find("...") < 0:
                ets: list[str] = m.semantic.types.tuple_elements(stt)
                tv: int = gen_expr(m, f, env, inner)
                j: int = 0
                while j < len(ets) and pos_i < fill_end:
                    ev: int = e_index_get(m, f, tv, e_const_int(m, f, j), ets[j])
                    avf.append(bind_value_arg(m, f, env, a, ev, ets[j], wf[pos_i]))
                    pos_i += 1
                    j += 1
                if j < len(ets) and dfi > 0 and hv == 1 and m.policy.call_binding:
                    # Tuple tail beyond fixed parameters feeds *args.
                    while j < len(ets):
                        ev2: int = e_index_get(m, f, tv, e_const_int(m, f, j), ets[j])
                        evc: int = coerce(m, f, ev2, ets[j], vty)
                        atye: str = ets[j]
                        if ets[j] == IR_FLOAT and vty == "unknown":
                            atye = "unknown"
                        elif ets[j] == IR_INT and vty == IR_FLOAT:
                            atye = IR_FLOAT
                        retain_elem_kind(m, f, evc, vk, atye)
                        if vlist < 0:
                            z0t: int = e_const_int(m, f, 0)
                            zkt: int = e_const_int(m, f, vk)
                            vlist = e_call_rt(m, f, "pa_list_new", lty, [z0t, zkt])
                            rc_temp_push(m, f, vlist)
                        hargt: int = e_const_int(m, f, heap_arg_of(m.imports, vty))
                        e_call_rt_void(m, f, "pa_list_append", [vlist, evc, hargt])
                        j += 1
                elif j < len(ets) and dfi > 0 and m.policy.call_binding:
                    unsup("too many positional arguments: " + cnm)
                i += 1
                continue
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
            while pos_i < fill_end:
                raw2: int = e_index_get(m, f, s, e_const_int(m, f, idx2), ety)
                avf.append(bind_value_arg(m, f, env, a, raw2, ety, wf[pos_i]))
                pos_i += 1
                idx2 += 1
            if dfi > 0 and hv == 1 and m.policy.call_binding:
                # Leftover sequence elements feed the *args list.
                rs: int = e_call_rt(m, f, "pa_list_slice", stt,
                                    [s, e_const_int(m, f, idx2),
                                     e_const_int(m, f, INT64_MIN_V),
                                     e_const_int(m, f, 1)])
                rc_temp_push_borrowed(m, f, rs)
                if vlist < 0:
                    z0s: int = e_const_int(m, f, 0)
                    zks: int = e_const_int(m, f, vk)
                    vlist = e_call_rt(m, f, "pa_list_new", lty, [z0s, zks])
                    rc_temp_push(m, f, vlist)
                meth_star_extend(m, f, vlist, rs, stt, ety, vty, lty)
            i += 1
            continue
        if dfi > 0 and hv == 1 and pos_i >= npos:
            aty2: str = expr_type(m, env, a)
            avv: int = gen_expr(m, f, env, a)
            avv = coerce(m, f, avv, aty2, vty)
            atye: str = aty2
            if aty2 == IR_FLOAT and vty == "unknown":
                atye = "unknown"
            elif aty2 == IR_INT and vty == IR_FLOAT:
                atye = IR_FLOAT
            retain_elem_kind(m, f, avv, vk, atye)
            if vlist < 0:
                z0b: int = e_const_int(m, f, 0)
                zkb: int = e_const_int(m, f, vk)
                vlist = e_call_rt(m, f, "pa_list_new", lty, [z0b, zkb])
                rc_temp_push(m, f, vlist)
            harg: int = e_const_int(m, f, heap_arg_of(m.imports, vty))
            e_call_rt_void(m, f, "pa_list_append", [vlist, avv, harg])
            pos_i += 1
            i += 1
            continue
        if pos_i >= nfix:
            unsup("call argument count mismatch: " + cnm)
        atf: str = expr_type(m, env, a)
        avv: int = gen_expr(m, f, env, a)
        pin_argument(m, f, avv, pins)
        avv = bind_value_arg(m, f, env, a, avv, atf, wf[pos_i])
        avf.append(avv)
        pos_i += 1
        i += 1
    if pos_i < nfix and dfi > 0:
        while pos_i < nfix:
            dn: Node = fnval_default_node(m, dfi, pos_i)
            evd: list[str] = call_emit_default(m, f, env, dn, "", wf[pos_i])
            avf.append(coerce(m, f, int(evd[0]), evd[1], wf[pos_i]))
            pos_i += 1
    if pos_i < len(wf) and dfi <= 0:
        while pos_i < len(wf):
            if pos_i >= len(wd) or wd[pos_i] == "":
                unsup("call argument count mismatch: " + cnm)
            if wd[pos_i] == "?":
                avf.append(pymod_alias_default(m, f, fn0, calee, pos_i, wf[pos_i]))
            else:
                avf.append(emit_default_token(m, f, wd[pos_i], wf[pos_i]))
            pos_i += 1
    if pos_i != nfix and not (dfi > 0 and hv == 1):
        unsup("call argument count mismatch: " + cnm)
    if dfi > 0 and hv == 1:
        if vlist < 0:
            z0c: int = e_const_int(m, f, 0)
            zkc: int = e_const_int(m, f, vk)
            vlist = e_call_rt(m, f, "pa_list_new", lty, [z0c, zkc])
            rc_temp_push(m, f, vlist)
        avf.append(vlist)
    result: int = e_call_ind(m, f, calee, retf, avf)
    if m.policy.owned_temporaries:
        rc_method_result(m, f, result, retf)
    release_arguments(m, f, pins)
    return result


def sk_sort_seq_ret(scope_ctx: PyImportContext, ty: str) -> str:
    # sorted(tuple) result type = list[element] (seq_as_list elem_out rule; list inputs keep the original type).
    et: str = sk_seq_elem_ty(scope_ctx, ty)
    if et == "":
        unsup("sorted on " + ty)
    return "list[" + et + "]"
