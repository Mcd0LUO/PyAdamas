# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


def ft_cb_float_ok(ft: str) -> bool:
    # Callback accepts double args when both params are float/unknown.
    ps: list[str] = ft_cb_params(ft)
    if len(ps) < 2:
        return False
    i: int = 0
    while i < 2:
        if ps[i] != IR_FLOAT and ps[i] != "unknown":
            return False
        i += 1
    return True


def ft_elem_fp_like(elem: str) -> bool:
    if elem == "" or elem == "unknown" or elem == IR_FLOAT or elem == IR_INT or elem == IR_BOOL:
        return True
    return False


def ft_join(a: str, b: str) -> str:
    # Join for reduce initial value: int+float -> float; unknown absorbs.
    if a == b:
        return a
    if a == "unknown" or b == "unknown":
        return "unknown"
    if a == IR_NONE:
        return b + " | None"
    if b == IR_NONE:
        return a + " | None"
    fa: int = 0
    if a == IR_FLOAT:
        fa = 1
    fb: int = 0
    if b == IR_FLOAT:
        fb = 1
    if fa != fb:
        other: str = a
        if fa == 1:
            other = b
        if other == IR_INT or other == IR_BOOL:
            return IR_FLOAT
    return "unknown"


def ft_reduce_ret(m: IrMod, env: Env, n: Node) -> str:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 2 or len(args) > 3:
        return "unknown"
    ft: str = expr_type(m, env, args[0])
    elem: str = iter_elem_ty_of(m.imports, expr_type(m, env, args[1]))
    base: str = elem
    if ft_cb_fp(ft) == 1 and ft_elem_fp_like(elem):
        base = IR_FLOAT
    if len(args) == 3:
        return ft_join(base, expr_type(m, env, args[2]))
    return base


def ft_call_ret(m: IrMod, env: Env, n: Node, member: str) -> str:
    # Return type for native functools members; decorator-only members return unknown.
    if member == "reduce":
        return ft_reduce_ret(m, env, n)
    if member == "partial":
        return ft_partial_ret(m, env, n)
    return "unknown"


def ft_imp_call_ret(m: IrMod, env: Env, n: Node, cnm: str) -> str:
    mem: str = ft_imp_member(m.imports, cnm)
    if mem == "":
        return ""
    return ft_call_ret(m, env, n, mem)


def ft_reduce_gen(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if call_has_keywords(n) == 1:
        unsup("functools.reduce() does not take keyword arguments")
    if len(args) < 2 or len(args) > 3:
        unsup("functools.reduce() expects 2 or 3 arguments")
    ft: str = expr_type(m, env, args[0])
    if ft != "unknown" and not ft.startswith("func("):
        unsup("functools.reduce() expects a function")
    rt: str = ft_reduce_ret(m, env, n)
    xt: str = expr_type(m, env, args[1])
    elem0: str = iter_elem_ty_of(m.imports, xt)
    cb_fp: int = ft_cb_fp(ft)
    if cb_fp == 0:
        ps: list[str] = ft_cb_params(ft)
        if len(ps) >= 2:
            f0: int = 0
            if ps[0] == IR_FLOAT:
                f0 = 1
            f1: int = 0
            if ps[1] == IR_FLOAT:
                f1 = 1
            if f0 != f1:
                unsup("reduce() callback must take two float parameters or none")
    if cb_fp == 1 and not ft_elem_fp_like(elem0):
        unsup("reduce() over non-numeric elements cannot use a float callback")
    # Evaluation order: f, iterable, initial.
    fv: int = gen_expr(m, f, env, args[0])
    outp: list[str] = [""]
    xs: int = seq_as_list_lower(m, f, env, args[1], outp)
    elem: str = outp[0]
    use_fp: bool = False
    if rt == IR_FLOAT or cb_fp == 1:
        use_fp = True
    if use_fp and elem != IR_FLOAT and elem != "unknown":
        if not ft_cb_float_ok(ft):
            unsup("reduce() over mixed int/float requires a float callback")
        conv: int = promote_container(m, f, xs, "list[" + elem + "]", "list[float]")
        if conv < 0:
            unsup("reduce() over this element type is not supported yet")
        xs = conv
    has_init: int = 0
    if len(args) == 3:
        has_init = 1
    if use_fp:
        init: int = e_const_float(m, f, 0.0)
    else:
        init = e_const_int(m, f, 0)
    if has_init == 1:
        ity: str = expr_type(m, env, args[2])
        iv: int = gen_expr(m, f, env, args[2])
        init = coerce(m, f, iv, ity, rt)
    hflag: int = e_const_int(m, f, has_init)
    sym: str = "pa_functools_reduce"
    if use_fp:
        sym = "pa_functools_reduce_f"
    v: int = e_call_rt(m, f, sym, rt, [fv, xs, init, hflag])
    if is_heap(m.imports, rt) == True:
        rc_temp_push_borrowed(m, f, v)
    return v


def ft_gen(m: IrMod, f: IrFn, env: Env, n: Node, member: str) -> int:
    if member == "reduce":
        return ft_reduce_gen(m, f, env, n)
    if member == "wraps":
        unsup("functools.wraps() is only supported as a decorator")
    if member == "partial":
        return ft_partial_gen(m, f, env, n)
    if member == "lru_cache":
        unsup("functools.lru_cache() is only supported as a decorator")
    unsup("functools." + member + " is not supported")
    return -1


def ft_imp_gen(m: IrMod, f: IrFn, env: Env, n: Node, cnm: str) -> int:
    return ft_gen(m, f, env, n, ft_imp_member(m.imports, cnm))
def pymod_va_empty(m: IrMod, f: IrFn, vty: str) -> int:
    # Always pass an empty list when no *args are supplied (lazy vararg list).
    lty: str = "list[" + vty + "]"
    vk: int = seq_list_kind(m.imports, lty)
    if vk == 3:
        vk = 2
    z: int = e_const_int(m, f, 0)
    k: int = e_const_int(m, f, vk)
    l: int = e_call_rt(m, f, "pa_list_new", lty, [z, k])
    rc_temp_push(m, f, l)
    return l


def pymod_va_arg(m: IrMod, f: IrFn, vlist: int, v: int, aty: str, vty: str) -> int:
    # Pack *args: eval, coerce, retain per elem kind, lazily allocate list, append.
    v = coerce(m, f, v, aty, vty)
    lty: str = "list[" + vty + "]"
    vk: int = seq_list_kind(m.imports, lty)
    if vk == 3:
        vk = 2
    if vk != 0:
        # Static heap elements always rc_inc (temp stack retains its own ref until statement boundary).
        if is_heap(m.imports, aty) == 1:
            rc_inc(m, f, v)
        else:
            rc_inc_unknown(m, f, v)
    if vlist < 0:
        vlist = pymod_va_empty(m, f, vty)
    hk: int = e_const_int(m, f, heap_arg_of(m.imports, vty))
    e_call_rt_void(m, f, "pa_list_append", [vlist, v, hk])
    return vlist


def pymod_from_slot_bind(m: IrMod, f: IrFn, nm: str, ty: str, mod: str, mem: str) -> None:
    # Each local binding owns one slot, including assignments in separate branches.
    sl: int = fn_slot_find(f, nm)
    if sl < 0:
        sl = fn_slot_new(f, ty)
        f.slot_names[sl] = nm
    elif f.slot_ty[sl] != ty:
        unsup("incompatible local imports: " + nm)
    ge: int = pymod_extern_global(m, mod, mem, ty)
    v: int = e_load_global(m, f, ge, ty)
    old: int = e_load_slot(m, f, sl, ty)
    e_store_slot(m, f, sl, v)
    if is_heap(m.imports, ty) == True or ty == "unknown":
        rc_inc(m, f, v)
        rc_dec(m, f, old)


def pymod_bind_one(m: IrMod, f: IrFn, env: Env, mod0: str, bind: str,
                   mem: str, top: bool) -> None:
    r: PySymbolBinding = pymod_from_row(m.imports, bind)
    if r.kind == 0:
        pymod_from_register_bind(m.imports, mod0, bind, mem)
        r = pymod_from_row(m.imports, bind)
    if r.kind == 0:
        unsup("from-import " + mod0 + " member " + mem + " (module member table not modeled)")
    kind: int = r.kind
    ty: str = r.ty
    if mod0 == "typing" and typing_alias_heap(mem) == 1:
        env.set(bind, ty)
        return
    if not top:
        if kind == 3:
            ci3: int = pymodcls_of_attr(m.imports, mod0, mem)
            sl3: int = fn_slot_new(f, ty)
            f.slot_names[sl3] = bind
            if ci3 >= 0 and m.imports.layouts[ci3].is_exc == 1 and m.imports.layouts[ci3].rich == 0:
                # Flat module exceptions have no exported class global; bind placeholder 0.
                e_store_slot(m, f, sl3, e_const_int(m, f, 0))
            else:
                obj3: int = pymodcls_class_object(m, f, ci3)
                rc_inc(m, f, obj3)
                e_store_slot(m, f, sl3, obj3)
            env.set(bind, ty)
            return
        if kind == 4:
            env.set(bind, ty)
            return
        pymod_from_slot_bind(m, f, bind, ty, mod0, mem)
        if kind == 1:
            pymod_record_choice(m, f, bind, pymod_fn_row(m.imports, mod0, mem))
        env.set(bind, ty)
        return
    gi: int = gfind(m, bind)
    if gi < 0:
        unsup("from-import " + mod0 + " member " + mem + "  (binding global missing)")
    if kind == 1:
        pymod_record_choice(m, f, bind, pymod_fn_row(m.imports, mod0, mem))
        ge: int = pymod_extern_global(m, mod0, mem, ty)
        v: int = e_load_global(m, f, ge, ty)
        rc_inc(m, f, v)
        old: int = e_load_global(m, f, gi, ty)
        e_store_global_raw(m, f, gi, v)
        rc_dec(m, f, old)
    elif kind == 2:
        ge2: int = pymod_extern_global(m, mod0, mem, ty)
        v2: int = e_load_global(m, f, ge2, ty)
        e_store_global_raw(m, f, gi, v2)
    elif kind == 3:
        ci5: int = pymodcls_of_attr(m.imports, mod0, mem)
        if ci5 >= 0 and m.imports.layouts[ci5].is_exc == 1 and m.imports.layouts[ci5].rich == 0:
            e_store_global_raw(m, f, gi, e_const_int(m, f, 0))
        else:
            obj4: int = pymodcls_class_object(m, f, ci5)
            store_global(m, f, gi, obj4)


def pymod_fromimport(m: IrMod, f: IrFn, n: Node, env: Env) -> bool:
    # Emit import.module and bindings for pure-Python from-import; return 0 for native.
    raw0: str = n.head[11:len(n.head) - 1]
    mod0: str = pymod_canon_name(m.imports, m.srcpath, raw0)
    if not pymod_is_module(m.imports, mod0):
        return False
    if not pymod_ensure(m.imports, m.srcpath, mod0):
        unsup("from-import " + raw0 + "  (module source not found or interface extraction failed)")
    top: bool = mod_is_toplevel_label(m, f.label)
    pymod_emit_import(m, f, mod0)
    labs: list[str] = n.labels
    binds: list[str] = n.imp_names
    j: int = 0
    while j < len(labs):
        mem: str = labs[j]
        bind: str = mem
        if j < len(binds):
            bind = binds[j]
        if mem == "*":
            if not top:
                unsup("from-import " + mod0 + " * (function scope)")
            pymod_star_register(m.imports, mod0)
            pubs: list[str] = pymod_public_members(m.imports, mod0)
            k: int = 0
            while k < len(pubs):
                pubn: str = pubs[k]
                pymod_bind_one(m, f, env, mod0, pubn, pubn, True)
                k += 1
            j += 1
            continue
        if pymod_has_member(m.imports, mod0, mem):
            pymod_from_register_bind(m.imports, mod0, bind, mem)
            pymod_bind_one(m, f, env, mod0, bind, mem, top)
        else:
            sub: str = mod0 + "." + mem
            if pymod_is_module(m.imports, sub):
                if not pymod_ensure(m.imports, m.srcpath, sub):
                    unsup("from-import " + sub + "  (module source not found or interface extraction failed)")
                pymod_emit_alias(m, f, bind, sub)
            else:
                unsup("from-import " + mod0 + " member " + mem + " (module member table not modeled)")
        j += 1
    return True
# Imported pure-Python module classes: constructor uses extern global
# pyadamas$<mod>$v$0$n$<Cls>, methods use module-global vcall slot order,
# attributes read field.get at 8*(1+idx), and flat exceptions match by name.

def pymodcls_mangle(s: str) -> str:
    if s == "":
        return "_0"
    out: str = ""
    i: int = 0
    while i < len(s):
        c: str = s[i]
        o: int = ord(c)
        alnum: bool = False
        if o >= 48 and o <= 57:
            alnum = True
        if o >= 65 and o <= 90:
            alnum = True
        if o >= 97 and o <= 122:
            alnum = True
        if alnum:
            out += c
        elif c == "_":
            out += "_1"
        elif c == ".":
            out += "_2"
        elif c == "-":
            out += "_3"
        elif c == "@":
            out += "_5"
        else:
            out += "_4"
            out += "0123456789abcdef"[o >> 4]
            out += "0123456789abcdef"[o & 15]
        i += 1
    return out


def pymodcls_symbol(mod: str, cls: str) -> str:
    # Format constructor symbol pyadamas$<enc(mod)>$v$0$n$<Cls>.
    return "pyadamas$" + pymodcls_mangle(mod) + "$v$0$n$" + cls


def pymodcls_key(mod: str, cls: str) -> str:
    return mod + "." + cls


def pymodcls_find(imports_ctx: PyImportContext, key: str) -> int:
    return imports_ctx.layout_index.get(key, -1)


def pymodcls_of_attr(imports_ctx: PyImportContext, mod: str, member: str) -> int:
    return pymodcls_find(imports_ctx, pymodcls_key(mod, member))


def pymodcls_slot_space(imports_ctx: PyImportContext, mod: str) -> PyMethodSlots:
    if mod not in imports_ctx.slot_spaces:
        imports_ctx.slot_spaces[mod] = PyMethodSlots()
    return imports_ctx.slot_spaces[mod]


def pymodcls_slot(imports_ctx: PyImportContext, mod: str, key: str) -> int:
    space: PyMethodSlots = pymodcls_slot_space(imports_ctx, mod)
    if key not in space.by_name:
        space.reserve(key, space.next_slot)
    return space.by_name[key]


def pymodcls_slot_reserve(imports_ctx: PyImportContext, mod: str, key: str, val: int) -> None:
    space: PyMethodSlots = pymodcls_slot_space(imports_ctx, mod)
    space.reserve(key, val)


def pymodcls_kind_of_dec(decs: list[Node]) -> int:
    # Recognize only property/staticmethod/classmethod and x.setter/deleter/getter.
    kind: int = 0
    i: int = 0
    while i < len(decs):
        d: Node = decs[i]
        dn: str = ""
        if is_name_expr(d):
            dn = head_args(d.head)
            if dn == "property":
                kind = 3
            elif dn == "staticmethod":
                kind = 1
            elif dn == "classmethod":
                kind = 2
            else:
                return 9
        elif is_attribute_expr(d):
            dn = d.head[11:len(d.head) - 1]
            if dn == "setter":
                kind = 4
            elif dn == "deleter":
                kind = 5
            elif dn == "getter":
                kind = 3
            else:
                return 9
        else:
            return 9
        i += 1
    return kind


def pymodcls_scan_method(imports_ctx: PyImportContext, ci: int, fn: Node) -> None:
    mod: str = imports_ctx.layouts[ci].mod
    mn: str = head_args(fn.head)
    # Method decorators live in FUNCDEF's 'decorator:' group, not dec_exprs.
    kind: int = pymodcls_kind_of_dec(grp_all(fn, "decorator:"))
    ret: str = ""
    if kind != 9:
        # Skip self/cls parameter for non-static methods.
        skip: int = 1
        if kind == 1:
            skip = 0
        npos: int = 0
        ndef: int = len(fn.defaults)
        i0: int = 0
        while i0 < len(fn.args_info):
            a0: ArgRec = fn.args_info[i0]
            if a0.kind == "arg" or a0.kind == "posonly":
                npos += 1
            i0 += 1
        if npos < skip:
            kind = 9
        params: list[str] = []
        defs: list[str] = []
        pnames: list[str] = []
        kidx: int = 0
        started_kw: bool = False
        has_va: bool = False
        has_kw: int = 0
        i: int = 0
        npos_seen: int = 0
        while i < len(fn.args_info) and kind != 9:
            a: ArgRec = fn.args_info[i]
            k: str = a.kind
            pty: str = "unknown"
            ann_n: Node = a.ann
            if ann_n.kind == "" and ann_n.head == "" and i < len(fn.pannot):
                # Synthesized FUNCDEFs (e.g. @dataclass __init__) store annotations in pannot.
                ann_n = fn.pannot[i]
            if ann_n.kind != "" or ann_n.head != "":
                pty = pymod_ann_ty(imports_ctx, ann_n, mod)
            if k == "vararg":
                # Encode *args as "*<elem_ty>" in ABI params (packed into list[<elem_ty>] at call sites).
                params.append("*" + pty)
                defs.append("")
                pnames.append(a.name)
                has_va = True
                i += 1
                continue
            if k == "kwarg":
                # Encode **kwargs as "**<elem_ty>" (packed into dict[str, <elem_ty>] at call sites).
                params.append("**" + pty)
                defs.append("")
                pnames.append(a.name)
                has_kw = 1
                i += 1
                continue
            if npos_seen < skip:
                npos_seen += 1
                i += 1
                continue
            if k == "kwonly":
                # Omit "*" separator when *args is already present.
                if not started_kw and not has_va:
                    params.append("*")
                    defs.append("")
                    pnames.append("")
                    started_kw = True
                params.append(pty)
                pnames.append(a.name)
                denc: str = ""
                if kidx < len(fn.kw_defaults):
                    denc = pymod_default_enc(imports_ctx, fn.kw_defaults[kidx])
                defs.append(denc)
                kidx += 1
            else:
                npos_seen += 1
                params.append(pty)
                pnames.append(a.name)
                denc2: str = ""
                if i >= npos - ndef:
                    di: int = i - (npos - ndef)
                    if di >= 0 and di < ndef:
                        denc2 = pymod_default_enc(imports_ctx, fn.defaults[di])
                defs.append(denc2)
            i += 1
    params2: list[str] = []
    defs2: list[str] = []
    pnames2: list[str] = []
    ret_ann: str = ""
    if kind != 9:
        params2 = params
        defs2 = defs
        pnames2 = pnames
        rg: list[Node] = maybe_grp(fn, "returns:")
        if rg:
            ret = pymod_ann_ty(imports_ctx, rg[0], mod)
        if mn == "__init__":
            # __init__ return type is always None.
            ret = IR_NONE
        ret_ann = ret
        if ret == "" and mn != "__init__":
            ret = pymodcls_infer_ret(imports_ctx, ci, fn, pnames2, params2)
        if (ret == "" or ret == IR_NONE) and mn != "__init__":
            # Methods containing yield return generator[Y].
            if pymodcls_has_yield(grp(fn, "body:")):
                ret = "generator[unknown]"
    else:
        ret = ""
    # Intern slot even for unmodeled methods so subsequent slot numbers do not drift.
    skey: str = mn
    if kind == 3:
        skey = "@get:" + mn
    elif kind == 4:
        skey = "@set:" + mn
    elif kind == 5:
        skey = "@del:" + mn
    slot: int = pymodcls_slot(imports_ctx, mod, skey)
    key: str = imports_ctx.layouts[ci].key + "." + skey
    signature: PyFunctionSignature = PyFunctionSignature(key, params2, defs2, pnames2, ret)
    signature.record_list_params(fn)
    imports_ctx.methods.append(PyModuleMethod(ci, mn, skey, kind, slot, signature, ret_ann))


def pymodcls_imp_ty(imports_ctx: PyImportContext, ci: int, name: str) -> str:
    for field in imports_ctx.layouts[ci].implicit:
        if field.name == name:
            return field.ty
    return ""


def pymodcls_scan_implicit(imports_ctx: PyImportContext, ci: int, fn: Node) -> None:
    # Append inferred implicit fields in sorted order after explicit fields to match
    # defining-module field offsets.
    self_nm: str = "self"
    if len(fn.args_info) > 0:
        self_nm = fn.args_info[0].name
    pn: list[str] = []
    pt: list[str] = []
    i: int = 0
    while i < len(fn.args_info):
        a: ArgRec = fn.args_info[i]
        pn.append(a.name)
        aty: str = ""
        if a.ann.kind != "" or a.ann.head != "":
            aty = pymod_ann_ty(imports_ctx, a.ann, imports_ctx.layouts[ci].mod)
        pt.append(aty)
        i += 1
    pymodcls_implicit_walk(imports_ctx, ci, self_nm, pn, pt, grp(fn, "body:"))


def pymodcls_implicit_add(imports_ctx: PyImportContext, ci: int, attr: str, ty: str) -> None:
    if ty == "" or ty == IR_NONE:
        return
    if pymodcls_imp_ty(imports_ctx, ci, attr) == "":
        imports_ctx.layouts[ci].implicit.append(PyClassField(attr, ty))


def pymodcls_implicit_walk(imports_ctx: PyImportContext, ci: int, self_nm: str, pn: list[str], pt: list[str],
                           stmts: list[Node]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "LABELED" and st.head == "Assignment":
            # Parser may tag "self.x: int = v" with head AnnAssign.
            pass
        elif st.kind == "LABELED" and st.head == "AnnAssign":
            tg: list[Node] = grp(st, "target:")
            ann: list[Node] = maybe_grp(st, "annotation:")
            if len(tg) == 1 and len(ann) == 1 and is_attribute_expr(tg[0]):
                base: Node = tg[0].kids[0]
                if is_name_expr(base) and head_args(base.head) == self_nm:
                    attr: str = tg[0].head[11:len(tg[0].head) - 1]
                    fty: str = pymod_ann_ty(imports_ctx, ann[0], imports_ctx.layouts[ci].mod)
                    pymodcls_implicit_add(imports_ctx, ci, attr, fty)
        elif st.kind == "LABELED" and st.head == "Assign":
            tg2: list[Node] = grp(st, "target:")
            vals: list[Node] = grp(st, "value:")
            if len(tg2) == 1 and len(vals) == 1:
                if is_attribute_expr(tg2[0]):
                    base2: Node = tg2[0].kids[0]
                    if is_name_expr(base2) and head_args(base2.head) == self_nm:
                        attr2: str = tg2[0].head[11:len(tg2[0].head) - 1]
                        enc: str = pymod_default_enc(imports_ctx, vals[0])
                        if enc not in ("", "x"):
                            fty2: str = pymod_default_ty(enc)
                            pymodcls_implicit_add(imports_ctx, ci, attr2, fty2)
                        elif is_name_expr(vals[0]):
                            rv: str = head_args(vals[0].head)
                            j: int = 0
                            while j < len(pn):
                                if pn[j] == rv and j < len(pt):
                                    pymodcls_implicit_add(imports_ctx, ci, attr2, pt[j])
                                j += 1
        j2: int = 0
        while j2 < len(st.groups):
            lab: str = st.groups[j2].label
            if lab in ("body:", "orelse:", "finalbody:"):
                pymodcls_implicit_walk(imports_ctx, ci, self_nm, pn, pt, st.groups[j2].kids)
            j2 += 1
        i += 1


def pymodcls_implicit_layout(imports_ctx: PyImportContext, ci: int) -> None:
    # Explicit fields keep declaration order; implicit fields sort and must not duplicate.
    layout: PyClassLayout = imports_ctx.layouts[ci]
    ordered: list[PyClassField] = []
    for field in layout.implicit:
        pos: int = 0
        while pos < len(ordered) and ordered[pos].name < field.name:
            pos += 1
        ordered.insert(pos, field)
    for item in ordered:
        found: bool = False
        for declared in layout.fields:
            if declared.name == item.name:
                found = True
                break
        if not found:
            layout.fields.append(item)


def pymodcls_ty_join(a: str, b: str) -> str:
    if a == b:
        return a
    if a == "" or a == "unknown" or b == "" or b == "unknown":
        return "unknown"
    if (a == IR_INT and b == IR_BOOL) or (a == IR_BOOL and b == IR_INT):
        return IR_INT
    return "unknown"


def pymodcls_ty_expr(imports_ctx: PyImportContext, ci: int, env: Env, n: Node) -> str:
    if n.kind == "LEAF":
        h: str = n.head
        if h.startswith("Name("):
            nm: str = head_args(h)
            vi: int = env.find(nm)
            if vi >= 0:
                return env.tys[vi]
            if nm == "self" or nm == "cls":
                return imports_ctx.layouts[ci].ty
            return "unknown"
        if h.startswith("Constant("):
            enc: str = pymod_default_enc(imports_ctx, n)
            ty: str = pymod_default_ty(enc)
            if ty == "":
                return "unknown"
            return ty
        return "unknown"
    if n.kind == "SEQ" and n.head == "List":
        et: str = "unknown"
        i: int = 0
        while i < len(n.kids):
            et = pymodcls_ty_join(et, pymodcls_ty_expr(imports_ctx, ci, env, n.kids[i]))
            i += 1
        return "list[" + et + "]"
    if n.kind == "CALL":
        fk: list[Node] = grp(n, "func:")
        if len(fk) == 1:
            fn0: Node = fk[0]
            if is_attribute_expr(fn0):
                attr: str = fn0.head[11:len(fn0.head) - 1]
                bt: str = pymodcls_ty_expr(imports_ctx, ci, env, fn0.kids[0])
                if bt == imports_ctx.layouts[ci].ty:
                    r: str = pymodcls_method_ret(imports_ctx, ci, attr)
                    if r != "":
                        return r
            if is_name_expr(fn0):
                nm: str = head_args(fn0.head)
                if nm == "len" or nm == "int" or nm == "ord" or nm == "abs":
                    return IR_INT
                if nm == "str" or nm == "repr" or nm == "chr" or nm == "format":
                    return IR_STR
                if nm == "bool" or nm == "isinstance" or nm == "callable":
                    return IR_BOOL
                if nm == "float":
                    return IR_FLOAT
                if nm == "print":
                    return IR_NONE
                r2: str = pymodcls_method_ret(imports_ctx, ci, nm)
                if r2 != "":
                    return r2
                fkey: str = imports_ctx.layouts[ci].mod + "." + nm
                fidx: int = imports_ctx.fn_index.get(fkey, -1)
                if fidx >= 0 and imports_ctx.functions[fidx].ret != "":
                    return imports_ctx.functions[fidx].ret
        return "unknown"
    if n.kind != "BIN" and n.kind != "CMP":
        return "unknown"
    h2: str = n.head
    if h2.startswith("UnaryOp("):
        op: str = head_args(h2)
        if op == "not":
            return IR_BOOL
        if len(n.kids) != 1:
            return "unknown"
        return pymodcls_ty_expr(imports_ctx, ci, env, n.kids[0])
    if h2 == "Compare":
        return IR_BOOL
    if h2.startswith("BoolOp("):
        acc: str = ""
        i = 0
        while i < len(n.kids):
            t2: str = pymodcls_ty_expr(imports_ctx, ci, env, n.kids[i])
            if acc == "":
                acc = t2
            else:
                acc = pymodcls_ty_join(acc, t2)
            i += 1
        if acc == "":
            return "unknown"
        return acc
    if h2.startswith("BinOp("):
        op2: str = head_args(h2)
        if len(n.kids) != 2:
            return "unknown"
        lt: str = pymodcls_ty_expr(imports_ctx, ci, env, n.kids[0])
        rt: str = pymodcls_ty_expr(imports_ctx, ci, env, n.kids[1])
        if op2 == "/":
            return IR_FLOAT
        if lt == IR_FLOAT or rt == IR_FLOAT:
            return IR_FLOAT
        if lt == "big" or rt == "big":
            return "big"
        if lt == IR_INT or lt == IR_BOOL:
            if rt == IR_INT or rt == IR_BOOL:
                return IR_INT
        return "unknown"
    if h2 == "Subscript":
        bt2: str = pymodcls_ty_expr(imports_ctx, ci, env, n.kids[0])
        if bt2 == IR_STR:
            return IR_STR
        et2: str = container_elem_ty(imports_ctx, bt2)
        if et2 == "":
            return "unknown"
        return et2
    if h2.startswith("Attribute(."):
        attr2: str = h2[11:len(h2) - 1]
        bt3: str = pymodcls_ty_expr(imports_ctx, ci, env, n.kids[0])
        if bt3 == imports_ctx.layouts[ci].ty:
            fty2: str = pymodcls_field_ty(imports_ctx, ci, attr2)
            if fty2 != "":
                return fty2
            ity2: str = pymodcls_imp_ty(imports_ctx, ci, attr2)
            if ity2 != "":
                return ity2
        return "unknown"
    return "unknown"


def pymodcls_infer_walk(imports_ctx: PyImportContext, ci: int, env: Env, stmts: list[Node], rets: list[str]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign":
                vals: list[Node] = grp(st, "value:")
                ty: str = "unknown"
                if len(vals) == 1:
                    ty = pymodcls_ty_expr(imports_ctx, ci, env, vals[0])
                tg: list[Node] = grp(st, "target:")
                j: int = 0
                while j < len(tg):
                    if is_name_expr(tg[j]):
                        env.set(head_args(tg[j].head), ty)
                    j += 1
            elif h == "AnnAssign":
                tg2: list[Node] = grp(st, "target:")
                if len(tg2) == 1 and is_name_expr(tg2[0]):
                    at: str = pymod_ann_ty(imports_ctx, grp(st, "annotation:")[0], imports_ctx.layouts[ci].mod)
                    env.set(head_args(tg2[0].head), at)
        elif k == "BIN":
            if st.head == "Return":
                rty: str = IR_NONE
                if len(st.kids) > 0:
                    rty = pymodcls_ty_expr(imports_ctx, ci, env, st.kids[0])
                rets.append(rty)
        elif k == "IF":
            j2: int = 0
            while j2 < len(st.groups):
                g: Group = st.groups[j2]
                if g.label == "branch(test):":
                    if j2 + 1 < len(st.groups):
                        pymodcls_infer_walk(imports_ctx, ci, env, st.groups[j2 + 1].kids, rets)
                    j2 += 2
                elif g.label == "orelse:":
                    pymodcls_infer_walk(imports_ctx, ci, env, g.kids, rets)
                    j2 += 1
                else:
                    j2 += 1
        elif k == "WHILE":
            pymodcls_infer_walk(imports_ctx, ci, env, grp(st, "body:"), rets)
        elif k == "FOR":
            tg3: list[Node] = grp(st, "target:")
            if len(tg3) == 1 and is_name_expr(tg3[0]):
                ity: str = pymodcls_ty_expr(imports_ctx, ci, env, grp(st, "iter:")[0])
                et3: str = container_elem_ty(imports_ctx, ity)
                if et3 == "":
                    et3 = "unknown"
                env.set(head_args(tg3[0].head), et3)
            pymodcls_infer_walk(imports_ctx, ci, env, grp(st, "body:"), rets)
        elif k == "TRY":
            pymodcls_infer_walk(imports_ctx, ci, env, grp(st, "body:"), rets)
            j3: int = 0
            while j3 < len(st.groups):
                lab: str = st.groups[j3].label
                if lab.startswith("except ") or lab == "finally:":
                    pymodcls_infer_walk(imports_ctx, ci, env, st.groups[j3].kids, rets)
                j3 += 1
            pymodcls_infer_walk(imports_ctx, ci, env, st.elsebody, rets)
        i += 1


def pymodcls_infer_ret(imports_ctx: PyImportContext, ci: int, fn: Node, pnames: list[str], ptys: list[str]) -> str:
    # Infer unannotated return type by joining return exprs; no return -> None.
    env: Env = Env()
    if len(fn.args_info) > 0:
        env.set(fn.args_info[0].name, imports_ctx.layouts[ci].ty)
    i: int = 0
    while i < len(pnames):
        env.set(pnames[i], ptys[i])
        i += 1
    rets: list[str] = []
    pymodcls_infer_walk(imports_ctx, ci, env, grp(fn, "body:"), rets)
    if not rets:
        return IR_NONE
    acc: str = rets[0]
    i = 1
    while i < len(rets):
        acc = pymodcls_ty_join(acc, rets[i])
        i += 1
    if acc == "":
        return "unknown"
    return acc


def pymodcls_has_yield(stmts: list[Node]) -> bool:
    # Methods containing yield type as generator[unknown], not None.
    i: int = 0
    while i < len(stmts):
        n: Node = stmts[i]
        if n.kind == "FUNCDEF" or n.kind == "LAMBDA":
            i += 1
            continue
        if n.kind == "BIN" and (n.head == "Yield" or n.head == "YieldFrom"):
            return True
        j: int = 0
        while j < len(n.groups):
            if pymodcls_has_yield(n.groups[j].kids):
                return True
            j += 1
        if pymodcls_has_yield(n.kids):
            return True
        i += 1
    return False


# Detect dynamic-attribute classes (needs_dict) so getattr/setattr/hasattr/delattr
# and vars use the runtime dynamic dict slot.
def pymodcls_dyn_name_literal(n: Node) -> bool:
    if n.kind == "LEAF" and n.head[0:9] == "Constant(":
        inner: str = const_inner(n.head)
        if len(inner) > 1 and (inner[0] == chr(34) or inner[0] == chr(39)):
            return True
    return False


def pymodcls_dyn_call_self(self_nm: str, n: Node) -> bool:
    if n.kind == "CALL":
        fg: list[Node] = maybe_grp(n, "func:")
        ag: list[Node] = maybe_grp(n, "args:")
        if len(fg) == 1 and is_name_expr(fg[0]):
            cnm: str = head_args(fg[0].head)
            if (cnm == "setattr" or cnm == "getattr" or cnm == "hasattr" or
                    cnm == "delattr") and len(ag) >= 2:
                r0: Node = ag[0]
                if is_name_expr(r0):
                    if head_args(r0.head) == self_nm:
                        if cnm == "setattr":
                            # Match defining-module lowering: any setattr(self, ...) including literals enables needs_dict.
                            return True
                        if not pymodcls_dyn_name_literal(ag[1]):
                            return True
    i: int = 0
    while i < len(n.kids):
        if pymodcls_dyn_call_self(self_nm, n.kids[i]):
            return True
        i += 1
    i = 0
    while i < len(n.groups):
        j: int = 0
        while j < len(n.groups[i].kids):
            if pymodcls_dyn_call_self(self_nm, n.groups[i].kids[j]):
                return True
            j += 1
        i += 1
    return False


def pymodcls_dyn_scan_class(imports_ctx: PyImportContext, ci: int) -> int:
    if ci >= len(imports_ctx.layouts):
        return 0
    st: Node = imports_ctx.layouts[ci].node
    body: list[Node] = grp(st, "body:")
    i: int = 0
    while i < len(body):
        b: Node = body[i]
        if b.kind == "FUNCDEF":
            self_nm: str = "self"
            if len(b.args_info) > 0:
                self_nm = b.args_info[0].name
            if pymodcls_dyn_call_self(self_nm, b):
                return 1
        i += 1
    return 0


def pymodcls_chain(imports_ctx: PyImportContext, ci: int) -> list[int]:
    # Base chain is ordered root-first so layout fields run root to derived.
    rev: list[int] = []
    cur: int = ci
    while cur >= 0:
        rev.append(cur)
        cur = pymodcls_base_ci(imports_ctx, cur)
    out: list[int] = []
    i: int = len(rev) - 1
    while i >= 0:
        out.append(rev[i])
        i -= 1
    return out


def pymodcls_scan_body(imports_ctx: PyImportContext, ci: int, st: Node) -> None:
    bs: list[Node] = grp(st, "body:")
    layout: PyClassLayout = imports_ctx.layouts[ci]
    layout.method_start = len(imports_ctx.methods)
    j: int = 0
    while j < len(bs):
        b: Node = bs[j]
        if b.kind == "LABELED" and b.head == "AnnAssign":
            tg: Node = grp(b, "target:")[0]
            if not is_name_expr(tg):
                layout.unsupported = 1
            else:
                ft: str = pymod_ann_ty(imports_ctx, grp(b, "annotation:")[0], layout.mod)
                layout.fields.append(PyClassField(head_args(tg.head), ft))
        elif b.kind == "FUNCDEF":
            pymodcls_scan_method(imports_ctx, ci, b)
            pymodcls_scan_implicit(imports_ctx, ci, b)
        elif b.kind == "LABELED" and b.head == "Assign":
            # Untyped class attrs share __pa_cattr_<Cls>_<name> globals from defining module.
            tgs: list[Node] = grp(b, "target:")
            vals: list[Node] = grp(b, "value:")
            if len(tgs) == 1 and len(vals) == 1 and is_name_expr(tgs[0]):
                if head_args(tgs[0].head) == "__match_args__":
                    layout.match_args = match_args_lit(vals[0])[:]
                elif layout.is_enum == 1:
                    # Enum class assignments declare int-literal members in __pa_cattr_<Cls>_<name>.
                    if not enum_member_lit(vals[0]):
                        layout.unsupported = 1
                    else:
                        mn_e: str = head_args(tgs[0].head)
                        layout.members.append(PyEnumEntry(mn_e, enum_member_val(vals[0])))
                        layout.attributes.append(PyClassField(mn_e, layout.ty))
                else:
                    enc: str = pymod_default_enc(imports_ctx, vals[0])
                    aty: str = pymod_default_ty(enc)
                    if aty != "" and aty != IR_NONE:
                        layout.attributes.append(PyClassField(head_args(tgs[0].head), aty))
                    else:
                        layout.unsupported = 1
            else:
                layout.unsupported = 1
        elif b.kind == "LEAF" and b.head == "Pass":
            pass
        elif b.kind == "LEAF" and b.head[0:9] == "Constant(":
            pass
        elif b.kind == "BIN" and b.head == "ExprStmt":
            pass
        else:
            layout.unsupported = 1
        j += 1
    layout.method_count = len(imports_ctx.methods) - layout.method_start
