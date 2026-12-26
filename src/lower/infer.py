# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


def inf_ret_or_empty(imports_ctx: PyImportContext, n: Node) -> str:
    # Unannotated return uses empty string until inferred.
    rg: list[Node] = maybe_grp(n, "returns:")
    if not rg:
        return ""
    return ann_ty(imports_ctx, rg[0])


def inf_fn_fty(m: IrMod, fi: int, rf: str) -> str:
    # Inference-time variant of fn_fty: nested defs may not have inferred return
    # types yet when registered as local function values. Empty rf means no
    # annotation and no return (formatted as None to match fn_fty).
    if rf != "":
        return fn_fty(m, fi)
    # Never mutate the shared ABI while formatting an unresolved closure.
    return fn_signature_text(m, fi, "unknown")


def inf_env_copy(src: Env) -> Env:
    out: Env = Env()
    out.names = src.names[:]
    out.tys = src.tys[:]
    # The source and copy share one immutable prefix. Later writes are local.
    # Nested copies duplicate just the small overlay, not every module global.
    if len(src.prefix) == 0:
        src.prefix = src.idx
        src.idx = {}
    out.prefix = src.prefix
    out.idx = src.idx.copy()
    return out


def inf_env_set_opt(env: Env, name: str, ty: str) -> None:
    if ty != "":
        env.set(name, ty)


def inf_ty_safe(m: IrMod, env: Env, n: Node) -> str:
    # Read-only narrow expression typing; unmodeled forms record empty string.
    try:
        return expr_type(m, env, n)
    except ValueError:
        return ""


def inf_join(a: str, b: str) -> str:
    if a == "":
        return b
    if b == "":
        return a
    if a == b:
        return a
    if is_num_ty(a) == 1 and is_num_ty(b) == 1:
        if a == IR_FLOAT or b == IR_FLOAT:
            return IR_FLOAT
        return IR_INT
    return ""


def inf_iter_elem_ty(imports_ctx: PyImportContext, ity: str) -> str:
    if ity == "":
        return ""
    if ty_is_range_ty(ity):
        return IR_INT
    ety: str = container_elem_ty(imports_ctx, ity)
    if ety != "":
        return ety
    if ity == IR_STR:
        return IR_STR
    if ity == "bytes":
        return IR_INT
    return ""


def inf_coll_bind(imports_ctx: PyImportContext, env: Env, st: Node, srcpath: str = "") -> None:
    # Function-local from-import of collections constructors registers a local func binding.
    if st.head[0:7] == "Import ":
        # Register native module aliases lazily; validation happens during lowering.
        imports: list[PyImportItem] = pymod_parse_import_head(st.head)
        ji: int = 0
        while ji < len(imports):
            mni: str = pymod_canon_name(imports_ctx, srcpath, imports[ji].mod)
            if pymod_is_module(imports_ctx, mni):
                if pymod_ensure(imports_ctx, srcpath, mni):
                    pymod_alias_add(imports_ctx, imports[ji].bind, mni)
            elif mod_is_native(imports[ji].mod):
                mod_alias_add(imports_ctx, imports[ji].bind, imports[ji].mod)
            ji += 1
        return
    mod_scan_import_from(imports_ctx, st)
    md0: str = st.head[11:len(st.head) - 1]
    md0 = pymod_canon_name(imports_ctx, srcpath, md0)
    j0: int = 0
    while j0 < len(st.labels):
        # Load the module so later annotations can resolve imported class names.
        if pymod_is_module(imports_ctx, md0):
            if pymod_ensure(imports_ctx, srcpath, md0):
                mem0: str = st.labels[j0]
                nm1: str = mem0
                if j0 < len(st.imp_names):
                    nm1 = st.imp_names[j0]
                if (md0 == "itertools" and it_native_member(mem0)) or (md0 == "functools" and ft_native_member(mem0)):
                    pymod_from_register_bind(imports_ctx, md0, nm1, mem0)
                    inf_env_set_opt(env, nm1, pymod_from_ty(imports_ctx, nm1))
                    j0 += 1
                    continue
                cci_i: int = pymodcls_of_attr(imports_ctx, md0, mem0)
                if cci_i >= 0:
                    inf_env_set_opt(env, nm1, imports_ctx.layouts[cci_i].ty)
                    pymod_from_register_bind(imports_ctx, md0, nm1, mem0)
                    j0 += 1
                    continue
                ci1: int = pymod_const_idx(imports_ctx, md0, mem0)
                if ci1 >= 0:
                    inf_env_set_opt(env, nm1, imports_ctx.constants[ci1].ty)
                    pymod_from_register_bind(imports_ctx, md0, nm1, mem0)
                    j0 += 1
                    continue
                fi1: int = pymod_fn_row(imports_ctx, md0, mem0)
                if fi1 >= 0:
                    inf_env_set_opt(env, nm1,
                                    pymod_ftype(imports_ctx.functions[fi1].params, imports_ctx.functions[fi1].defaults,
                                                imports_ctx.functions[fi1].ret))
                    pymod_from_register_bind(imports_ctx, md0, nm1, mem0)
                    j0 += 1
                    continue
                sub0: str = md0 + "." + mem0
                if pymod_is_module(imports_ctx, sub0):
                    if pymod_ensure(imports_ctx, srcpath, sub0):
                        pymod_alias_add(imports_ctx, nm1, sub0)
            j0 += 1
            continue
        if coll_is_member(md0, st.labels[j0]):
            nm0: str = st.labels[j0]
            if j0 < len(st.imp_names):
                nm0 = st.imp_names[j0]
            inf_env_set_opt(env, nm0, coll_glob_ty(st.labels[j0]))
        j0 += 1


def inf_fn_find_node(m: IrMod, st: Node) -> int:
    # Match nested defs by (name, line) because the compiler function table is flat
    # and multiple closure factories may share inner function names.
    nm: str = head_args(st.head)
    i: int = fn_find(m, nm) - 1
    while i >= 0 and i < len(m.fn_names):
        if m.fn_names[i] == nm and m.fn_info[i].line == st.line:
            return i + 1
        i += 1
    return -1


def inf_collect_locals(m: IrMod, env: Env, stmts: list[Node]) -> None:
    # Narrow local env skips nested def/class bodies.
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED" and st.head == "AnnAssign":
            tg: list[Node] = maybe_grp(st, "target:")
            if len(tg) == 1 and is_name_expr(tg[0]):
                at: str = inf_ann_safe(m.imports, grp(st, "annotation:")[0])
                inf_env_set_opt(env, head_args(tg[0].head), at)
        elif k == "LABELED" and st.head == "Assign":
            tg2: list[Node] = maybe_grp(st, "target:")
            vg: list[Node] = maybe_grp(st, "value:")
            if len(tg2) == 1 and len(vg) == 1 and is_name_expr(tg2[0]):
                if decor_apply_shape(vg[0]):
                    # Decorator rebinding (f = D(f)) advances in statement order during call-evidence
                    # scanning; do not pre-overwrite f with the wrapped type or self-referential
                    # varargs wrappers will pollute D's parameter evidence.
                    i += 1
                    continue
                # Keep existing type for empty list literals; otherwise leave a hole.
                hold: str = inf_empty_list_hole(vg[0])
                if hold != "":
                    if env.find(head_args(tg2[0].head)) < 0:
                        env.set(head_args(tg2[0].head), hold)
                else:
                    vt: str = inf_ty_safe(m, env, vg[0])
                    inf_env_set_opt(env, head_args(tg2[0].head), vt)
            elif (len(tg2) == 1 and len(vg) == 1 and tg2[0].kind == "BIN" and
                    tg2[0].head == "Subscript" and len(tg2[0].kids) == 2):
                # Widen container element type on subscript assignment (e.g. c[1] = 0.5).
                vt2: str = inf_ty_safe(m, env, vg[0])
                if vt2 not in ("", "unknown"):
                    base2: Node = tg2[0].kids[0]
                    if is_name_expr(base2):
                        vi2: int = env.find(head_args(base2.head))
                        if vi2 >= 0:
                            nw2: str = aug_widen_container(m.imports, env.tys[vi2], vt2)
                            if nw2 != "" and nw2 != env.tys[vi2]:
                                env.set(head_args(base2.head), nw2)
        elif k == "LEAF" and (st.head.startswith("ImportFrom(") or st.head.startswith("Import ")):
            inf_coll_bind(m.imports, env, st, m.srcpath)
        elif k == "FUNCDEF":
            # Register unique nested defs as local function values even before their return
            # type is inferred, so closure factories can infer a func(...) -> R return type.
            # Empty rf is treated as unknown here; params with holes block registration.
            nmf: str = head_args(st.head)
            ff: int = inf_fn_find_node(m, st)
            if ff > 0:
                pf: list[str] = m.fn_info[ff - 1].params
                rf: str = m.fn_info[ff - 1].abi_return
                okf: bool = True
                kf: int = 0
                # Unannotated params of nested defs and desugared lambdas use an unknown view
                # when formatting the function value type, without mutating param types so later
                # call-site evidence can still fill holes. Do not apply to module-level defs, or
                # callers would freeze globals as unknown before setup_globals runs.
                synth_lam: bool = False
                if nmf.startswith("__pyadamas$lambda_"):
                    synth_lam = True
                while kf < len(pf):
                    if pf[kf] == "":
                        okf = False
                    kf += 1
                if not okf:
                    if (gfind(m, nmf) < 0 or nmf.startswith("__pyadamas$lambda_") or
                            nmf.startswith("__pyadamas$gen_")):
                        synth_lam = True
                if synth_lam:
                    saved_pf: list[str] = m.fn_info[ff - 1].params
                    view_pf: list[str] = []
                    kf = 0
                    while kf < len(saved_pf):
                        if saved_pf[kf] == "":
                            view_pf.append("unknown")
                        else:
                            view_pf.append(saved_pf[kf])
                        kf += 1
                    m.fn_info[ff - 1].params = view_pf
                    env.set(nmf, inf_fn_fty(m, ff, rf))
                    m.fn_info[ff - 1].params = saved_pf
                elif okf:
                    env.set(nmf, inf_fn_fty(m, ff, rf))
        elif k == "FOR":
            tg3: list[Node] = maybe_grp(st, "target:")
            ig: list[Node] = maybe_grp(st, "iter:")
            if len(tg3) == 1 and len(ig) == 1 and is_name_expr(tg3[0]):
                ity: str = inf_ty_safe(m, env, ig[0])
                ety: str = inf_iter_elem_ty(m.imports, ity)
                if ety != "":
                    env.set(head_args(tg3[0].head), ety)
            # enumerate and zip pair unpacking preserves element types from the iterator.
            if (len(tg3) == 1 and len(ig) == 1 and tg3[0].kind == "SEQ" and
                    tg3[0].head == "Tuple" and len(tg3[0].kids) == 2):
                pty: list[str] = for_pair_target_tys(m, env, ig[0],
                                                     inf_ty_safe(m, env, ig[0]))
                if len(pty) == 2:
                    pj: int = 0
                    while pj < 2:
                        ck2: Node = tg3[0].kids[pj]
                        if is_name_expr(ck2):
                            inf_env_set_opt(env, head_args(ck2.head), pty[pj])
                        pj += 1
            inf_collect_locals(m, env, grp(st, "body:"))
            og: list[Node] = maybe_grp(st, "orelse:")
            if og:
                inf_collect_locals(m, env, og)
        elif k in ("IF", "WHILE", "TRY", "WITH", "MATCH"):
            j: int = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if lab == "" or lab == "body:" or lab == "orelse:" or lab.startswith("except ") or lab == "finally:":
                    inf_collect_locals(m, env, st.groups[j].kids)
                j += 1
            if k == "TRY":
                inf_collect_locals(m, env, st.elsebody)
        i += 1


def inf_body_node(stmts: list[Node]) -> Node:
    # Synthetic node wrapping a statement list for recursive inference.
    n: Node = Node()
    n.kind = "SEQ"
    n.head = "InferBody"
    i: int = 0
    while i < len(stmts):
        n.kids.append(stmts[i])
        i += 1
    return n


def inf_global_names(body: list[Node], m: IrMod) -> None:
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "LABELED" and st.head == "Assign":
            tg0: list[Node] = maybe_grp(st, "target:")
            if len(tg0) == 1 and is_name_expr(tg0[0]):
                nm0: str = head_args(tg0[0].head)
                if gfind(m, nm0) < 0:
                    m.globals_n.append(nm0)
                    m.globals_t.append("")
        elif st.kind == "FOR":
            tg: list[Node] = maybe_grp(st, "target:")
            if len(tg) == 1 and is_name_expr(tg[0]):
                nm: str = head_args(tg[0].head)
                if gfind(m, nm) < 0:
                    m.globals_n.append(nm)
                    m.globals_t.append("")
            inf_global_names(grp(st, "body:"), m)
        elif st.kind in ("IF", "WHILE", "TRY", "WITH", "MATCH"):
            j: int = 0
            while j < len(st.groups):
                inf_global_names(st.groups[j].kids, m)
                j += 1
            if st.kind == "TRY":
                inf_global_names(st.elsebody, m)
        i += 1


def inf_empty_list_hole(n: Node) -> str:
    if n.kind == "SEQ" and n.head == "List" and len(n.kids) == 0:
        return "list[unknown]"
    if n.kind == "SEQ" and n.head == "Dict" and len(n.kids) == 0:
        return "dict[unknown, unknown]"
    return ""


def imp_rhs_ext_ty(scope_ctx: PyImportContext, n: Node, pn: list[str], pt: list[str], ns: list[str],
                   ts: list[str], ci: Cls, cn: list[str], cty: list[str],
                   ctx: str) -> str:
    # Returns '' if unhandled, or 'unknown' for a dynamically boxed field.
    k: str = n.kind
    h: str = n.head
    if k == "LABELED" and h == "Dict":
        return "unknown"
    if k == "SEQ" and h == "Set":
        return "unknown"
    if k == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        if len(fk) == 1 and is_name_expr(fk[0]):
            cnm: str = head_args(fk[0].head)
            if cnm in ("len", "ord", "int"):
                return IR_INT
            if cnm == "float":
                return IR_FLOAT
            if cnm in ("str", "chr", "repr", "format"):
                return IR_STR
            if cnm == "bytes":
                return "bytes"
            if cnm in ("list", "dict", "set", "tuple", "frozenset", "range", "object", "bytearray"):
                return "unknown"
        return ""
    if k == "BIN" and h == "Subscript":
        bt: str = imp_rhs_ty(scope_ctx, n.kids[0], pn, pt, ns, ts, ci, cn, cty, ctx)
        return scope_ctx.semantic.types.subscript_result(bt, is_slice_node(n.kids[1]))
    if k == "LABELED" and h == "IfExp":
        bt1: str = imp_rhs_ty(scope_ctx, grp(n, "body:")[0], pn, pt, ns, ts, ci, cn, cty, ctx)
        bt2: str = imp_rhs_ty(scope_ctx, grp(n, "orelse:")[0], pn, pt, ns, ts, ci, cn, cty, ctx)
        if bt1 == "unknown" or bt2 == "unknown":
            return "unknown"
        return imp_branch_ty(bt1, bt2)
    return ""


def inf_scan_append_evidence(m: IrMod, gty: Env, n: Node, enames: list[str],
                             emulti: list[int], etypes: list[str]) -> None:
    if n.kind == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        args: list[Node] = maybe_grp(n, "args:")
        if len(fk) == 1 and is_attribute_expr(fk[0]):
            attr: str = fk[0].head[11:len(fk[0].head) - 1]
            b: Node = fk[0].kids[0]
            if attr == "append" and len(args) == 1 and is_name_expr(b):
                nm: str = head_args(b.head)
                vi: int = -1
                for i, item in enumerate(enames):
                    if item == nm:
                        vi = i
                if vi >= 0:
                    et: str = inf_ty_safe(m, gty, args[0])
                    if et == "":
                        emulti[vi] = 1
                    else:
                        etypes[vi] = inf_join(etypes[vi], et)
                        if etypes[vi] == "":
                            emulti[vi] = 1
    i2: int = 0
    while i2 < len(n.kids):
        inf_scan_append_evidence(m, gty, n.kids[i2], enames, emulti, etypes)
        i2 += 1
    j2: int = 0
    while j2 < len(n.groups):
        gk: list[Node] = n.groups[j2].kids
        i3: int = 0
        while i3 < len(gk):
            inf_scan_append_evidence(m, gty, gk[i3], enames, emulti, etypes)
            i3 += 1
        j2 += 1


def inf_globals_narrow(m: IrMod, body: list[Node], gty: Env) -> None:
    # Temporary module-scope table cleared after inference; setup_globals finalizes types.
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "FUNCDEF":
            nm: str = head_args(st.head)
            fi: int = fn_find(m, nm)
            if fi > 0 and gfind(m, nm) < 0:
                m.globals_n.append(nm)
                m.globals_t.append(fn_fty(m, fi))
        elif st.kind == "CLASSDEF":
            nm2: str = head_args(st.head)
            if gfind(m, nm2) < 0:
                m.globals_n.append(nm2)
                m.globals_t.append(nm2)
        elif st.kind == "LABELED" and st.head == "AnnAssign":
            tg: list[Node] = maybe_grp(st, "target:")
            if len(tg) == 1 and is_name_expr(tg[0]):
                at: str = inf_ann_safe(m.imports, grp(st, "annotation:")[0])
                if at != "" and gfind(m, head_args(tg[0].head)) < 0:
                    m.globals_n.append(head_args(tg[0].head))
                    m.globals_t.append(at)
        i += 1
    inf_global_names(body, m)
    i = 0
    while i < len(m.globals_n):
        gty.set(m.globals_n[i], m.globals_t[i])
        i += 1
    rnd: int = 0
    while rnd < 2:
        i = 0
        while i < len(body):
            st = body[i]
            if st.kind == "LABELED" and st.head == "Assign":
                tg2: list[Node] = maybe_grp(st, "target:")
                vg: list[Node] = maybe_grp(st, "value:")
                if len(tg2) == 1 and len(vg) == 1 and is_name_expr(tg2[0]):
                    gi: int = gfind(m, head_args(tg2[0].head))
                    if gi >= 0 and m.globals_t[gi] == "":
                        vt: str = inf_empty_list_hole(vg[0])
                        if vt == "":
                            vt = inf_ty_safe(m, gty, vg[0])
                        if vt != "":
                            m.globals_t[gi] = vt
                            gty.set(m.globals_n[gi], vt)
            i += 1
        rnd += 1
    enames: list[str] = []
    emulti: list[int] = []
    etypes: list[str] = []
    i = 0
    while i < len(m.globals_n):
        if m.globals_t[i] == "list[unknown]":
            enames.append(m.globals_n[i])
            emulti.append(0)
            etypes.append("")
        i += 1
    if enames:
        inf_scan_append_evidence(m, gty, inf_body_node(body), enames, emulti, etypes)
        i = 0
        while i < len(enames):
            if emulti[i] == 0 and etypes[i] != "":
                gi2: int = gfind(m, enames[i])
                if gi2 >= 0:
                    m.globals_t[gi2] = "list[" + etypes[i] + "]"
                    gty.set(enames[i], m.globals_t[gi2])
            i += 1


def infer_ev_add(m: IrMod, fi: int, pos: int, ty: str) -> None:
    m.semantic.evidence.observe(fi, pos, m.semantic.types.intern(ty))


def inf_scan_calls_scope(m: IrMod, env: Env, stmts: list[Node]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        # Process decorator rebinding in statement order: record D's argument evidence
        # using the unwrapped type before updating the target name to D's return type.
        if st.kind == "LABELED" and st.head == "Assign":
            vs: list[Node] = maybe_grp(st, "value:")
            if len(vs) == 1 and decor_apply_shape(vs[0]):
                inf_scan_calls_node(m, env, vs[0])
                tg: list[Node] = maybe_grp(st, "target:")
                if (len(tg) == 1 and tg[0].kind == "LEAF" and
                        tg[0].head[0:5] == "Name("):
                    vt: str = decor_call_ret_ty(m, env, vs[0])
                    if vt != "":
                        env.set(head_args(tg[0].head), vt)
                i += 1
                continue
        inf_scan_calls_node(m, env, st)
        i += 1


def decor_call_ret_ty(m: IrMod, env: Env, n: Node) -> str:
    # Read D's ABI return directly for simple def names to avoid recursion when the
    # argument is the same global being rebound.
    fs: list[Node] = maybe_grp(n, "func:")
    if len(fs) == 1 and is_name_expr(fs[0]):
        dfi: int = fn_find(m, head_args(fs[0].head))
        if dfi > 0:
            r: str = m.fn_info[dfi - 1].abi_return
            if r != "":
                return r
    return inf_ty_safe(m, env, n)


def inf_scan_calls_node(m: IrMod, env: Env, n: Node) -> None:
    if n.kind == "FUNCDEF" or n.kind == "CLASSDEF":
        return
    # Synthetic genexpr calls also supply type evidence (keep list[float] distinct).
    if n.kind == "CALL" or (n.kind == "LABELED" and n.head == "Call" and desugar_call_ok(n)):
        inf_scan_one_call(m, env, n)
    i: int = 0
    while i < len(n.kids):
        inf_scan_calls_node(m, env, n.kids[i])
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            inf_scan_calls_node(m, env, gk[ii])
            ii += 1
        j += 1


def inf_scan_one_call(m: IrMod, env: Env, n: Node) -> None:
    fk: list[Node] = maybe_grp(n, "func:")
    if len(fk) != 1:
        return
    fn0: Node = fk[0]
    if not is_name_expr(fn0):
        return
    cnm: str = head_args(fn0.head)
    # Nested definitions use the same first name binding as fn_find.
    fi: int = fn_find(m, cnm)
    if fi <= 0 or not inf_call_target(m, fi):
        return
    # Record keyword arguments by parameter name instead of discarding the call site.
    pn_t: list[str] = []
    if fi > 0 and fi <= len(m.fn_nodes):
        pn_t = abi_param_names(m.fn_nodes[fi - 1])
    j: int = 0
    while j < len(n.groups):
        lab: str = n.groups[j].label
        if lab.startswith("keyword "):
            if lab == "keyword **:":
                j += 1
                continue
            knm: str = lab[8:len(lab) - 1]
            ki: int = -1
            kk: int = meth_nposonly(m.fn_nodes[fi - 1], 0)
            while kk < len(pn_t):
                if pn_t[kk] == knm:
                    ki = kk
                kk += 1
            kv: list[Node] = n.groups[j].kids
            if ki < 0 or len(kv) != 1:
                m.semantic.evidence.rejected.add(fi)
                return
            kt: str = inf_ty_safe(m, env, kv[0])
            if kt == "":
                m.semantic.evidence.rejected.add(fi)
                return
            infer_ev_add(m, fi, ki, kt)
        j += 1
    args: list[Node] = maybe_grp(n, "args:")
    k: int = 0
    pi: int = 0
    while k < len(args):
        an: Node = args[k]
        if an.kind == "BIN" and an.head == "Starred":
            # Expand fixed-length tuple *args positionally; empty tuple contributes no entries.
            inner: Node = an.kids[0]
            stt: str = inf_ty_safe(m, env, inner)
            if ty_is_tuple_ty(stt) == 1 and stt.find("...") < 0:
                ets: list[str] = m.semantic.types.tuple_elements(stt)
                jj: int = 0
                while jj < len(ets):
                    infer_ev_add(m, fi, pi + jj, ets[jj])
                    jj += 1
                pi += len(ets)
                k += 1
                continue
            break
        at: str = inf_ty_safe(m, env, an)
        if at == "":
            m.semantic.evidence.rejected.add(fi)
            return
        infer_ev_add(m, fi, pi, at)
        pi += 1
        k += 1


def infer_params_scope(m: IrMod, parent_env: Env, stmts: list[Node]) -> None:
    env: Env = inf_env_copy(parent_env)
    inf_collect_locals(m, env, stmts)
    inf_scan_calls_scope(m, env, stmts)
    i: int = 0
    while i < len(stmts):
        st = stmts[i]
        if st.kind == "FUNCDEF":
            nm2: str = head_args(st.head)
            fi2: int = fn_find(m, nm2)
            if fi2 > 0 and inf_contains_target(m, st):
                cenv: Env = inf_env_copy(env)
                pn: list[str] = abi_param_names(st)
                pt: list[str] = m.fn_info[fi2 - 1].params
                k: int = 0
                while k < len(pn) and k < len(pt):
                    inf_env_set_opt(cenv, pn[k], pt[k])
                    k += 1
                py_scope_enter(m.imports, pn, grp(st, "body:"))
                infer_params_scope(m, cenv, grp(st, "body:"))
                py_scope_leave(m.imports)
        i += 1


def inf_collect_rets(m: IrMod, stmts: list[Node], out: list[Node]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "FUNCDEF" or st.kind == "CLASSDEF":
            i += 1
            continue
        if st.kind == "BIN" and st.head == "Return":
            out.append(st)
        else:
            inf_collect_rets_node(m, st, out)
        i += 1


def inf_collect_rets_node(m: IrMod, n: Node, out: list[Node]) -> None:
    if n.kind == "FUNCDEF" or n.kind == "CLASSDEF":
        return
    if n.kind == "BIN" and n.head == "Return":
        out.append(n)
        return
    i: int = 0
    while i < len(n.kids):
        inf_collect_rets_node(m, n.kids[i], out)
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            inf_collect_rets_node(m, gk[ii], out)
            ii += 1
        j += 1


def inf_ret_join(a: str, b: str) -> str:
    # Do not silently widen mixed int/float returns to float; leave empty for unknown.
    if a == b:
        return a
    if is_num_ty(a) == 1 and is_num_ty(b) == 1:
        if (a == IR_FLOAT) != (b == IR_FLOAT):
            return ""
    return inf_join(a, b)


def inf_ret_of_stmts(m: IrMod, env: Env, stmts: list[Node], is_method: int) -> str:
    rets: list[Node] = []
    inf_collect_rets(m, stmts, rets)
    if not rets:
        if is_method == 1:
            return "unknown"
        return IR_NONE
    out: str = ""
    first: bool = True
    i: int = 0
    while i < len(rets):
        r: Node = rets[i]
        rt: str = IR_NONE
        if len(r.kids) > 0:
            rt = inf_ty_safe(m, env, r.kids[0])
            if rt == "":
                return ""
        if first:
            out = rt
            first = False
        else:
            out = inf_ret_join(out, rt)
            if out == "":
                return ""
        i += 1
    return out


def infer_returns_mod(m: IrMod, gty: Env) -> int:
    ch: int = 0
    fi: int = 0
    while fi < len(m.fn_nodes):
        if inf_ret_refinable(m.fn_info[fi].abi_return):
            node: Node = m.fn_nodes[fi]
            env: Env = inf_env_copy(gty)
            pn: list[str] = abi_param_names(node)
            pt: list[str] = m.fn_info[fi].params
            k: int = 0
            while k < len(pn) and k < len(pt):
                inf_env_set_opt(env, pn[k], pt[k])
                k += 1
            body: list[Node] = grp(node, "body:")
            py_scope_enter(m.imports, pn, body)
            inf_collect_locals(m, env, body)
            refine_empty_locals(m, env, body, [])
            rets0: list[Node] = []
            inf_collect_rets(m, body, rets0)
            if m.fn_info[fi].abi_return == "" and len(rets0) == 0 and m.fn_async[fi] == 0 and m.fn_gen[fi] == 0:
                # Unannotated functions with no return have unknown ABI ret and None call-site ret.
                m.fn_info[fi].abi_return = "unknown"
                m.fn_info[fi].implicit_none = True
                ch += 1
            else:
                rt: str = inf_ret_of_stmts(m, env, body, 0)
                if rt != "" and rt != m.fn_info[fi].abi_return:
                    take: bool = False
                    if m.fn_info[fi].abi_return == "":
                        take = True
                    elif ty_is_tuple_ty(rt) == 1 and rt.find("...") < 0:
                        # Cross-module callers reading `-> tuple` expect boxed unknown
                        # elements; refining to raw float/bool/None tuple bits corrupts it.
                        elts: list[str] = m.semantic.types.tuple_elements(rt)
                        has_raw: bool = False
                        ei: int = 0
                        while ei < len(elts):
                            et0: str = elts[ei]
                            if et0 == IR_FLOAT or (m.policy.dynamic_values and et0 in (IR_BOOL, IR_NONE)):
                                has_raw = True
                            ei += 1
                        take = not has_raw
                    elif (m.fn_info[fi].abi_return[0:5] == "func(" and rt.startswith("func(") and
                          m.fn_info[fi].abi_return != ""):
                        # Replace placeholder func(...) -> unknown return snapshots once the nested def
                        # return type is finalized.
                        oldp: list[str] = m.semantic.types.signature(m.fn_info[fi].abi_return)
                        if len(oldp) > 0 and oldp[len(oldp) - 1] == "unknown":
                            take = True
                    if take:
                        m.fn_info[fi].abi_return = rt
                        ch += 1
            py_scope_leave(m.imports)
        fi += 1
    return ch


def inf_ret_refinable(old: str) -> bool:
    # Re-infer functions with empty ret, unknown variadic tuple holes, or
    # unfinalized func(...) -> unknown nested-def snapshots.
    if old in ("", "tuple[unknown, ...]"):
        return True
    if old.startswith("func("):
        parts: list[str] = ty_func_parts(old)
        if len(parts) > 0 and parts[len(parts) - 1] == "unknown":
            return True
    return False


def inf_is_hole_ty(t: str) -> bool:
    # Bare container annotations represent element holes filled from unanimous calls.
    if t == "":
        return True
    if t in ("list[unknown]", "dict[unknown, unknown]"):
        return True
    if t.startswith("list[") or t.startswith("dict[") or t.startswith("tuple["):
        return t.find("list[unknown]") >= 0 or t.find("dict[unknown, unknown]") >= 0
    return False


def inf_hole_fill_ok(hole: str, ty: str) -> bool:
    # Require matching container shell when filling holes (never guess across shells).
    if hole == "list[unknown]":
        if ty.startswith("list["):
            return True
        return False
    if hole == "dict[unknown, unknown]":
        if ty.startswith("dict["):
            return True
        return False
    return True


def infer_params_mod(m: IrMod, gty: Env) -> int:
    m.semantic.evidence = ParameterEvidence()
    if not inf_needs_call_evidence(m):
        return 0
    infer_params_scope(m, gty, m.mod_body)
    ch: int = 0
    for row in m.semantic.evidence.positions:
        fi: int = row[0]
        pos: int = row[1]
        if row[2] >= 0 and fi not in m.semantic.evidence.rejected and fi > 0 and fi <= len(m.fn_info):
            pt: list[str] = m.fn_info[fi - 1].params
            # Only refine synthetic genexpr placeholder generator[unknown]; never alter explicit user params.
            synthetic: bool = False
            if m.fn_info[fi - 1].pending_yield and m.fn_names[fi - 1][0:15] == "__pyadamas$gen_":
                synthetic = True
            if pos < len(pt) and (inf_is_hole_ty(pt[pos]) or
                                  (synthetic and pt[pos] == "generator[unknown]") or
                                  pt[pos] == "generator[unknown]"):
                ty: str = m.semantic.types.nodes[row[2]].text
                # Explicit object/dynamic elements are not bare holes; do not rewrite signatures.
                args: list[ArgRec] = m.fn_nodes[fi - 1].args_info
                # Only specialize a syntactic hole with unanimous, shape-compatible evidence.
                # Explicit object elements and conflicting calls keep their dynamic ABI.
                if pt[pos] not in ("", "list[unknown]", "dict[unknown, unknown]", "generator[unknown]"):
                    # *args/**kwargs have an extra ABI container, not a nested source annotation.
                    if pos >= len(args) or args[pos].kind not in ("arg", "posonly", "kwonly"):
                        continue
                    if args[pos].ann.head != "Subscript" or not hole_ann_has(args[pos].ann):
                        continue
                    if hole_fill_ann(m, gty, args[pos].ann, ty) != ty:
                        continue
                if pt[pos] == "list[unknown]" and pos < len(args) and lh_ann_explicit_unknown(args[pos].ann) == 1:
                    continue
                if ty != "" and ty != pt[pos] and inf_hole_fill_ok(pt[pos], ty):
                    pt[pos] = ty
                    if synthetic:
                        refine_genexpr_y(m, fi - 1)
                    elif async_genexpr_def(m.fn_nodes[fi - 1]):
                        refine_async_genexpr(m, fi - 1)
                    ch += 1
    return ch


def infer_method_returns(m: IrMod, gty: Env) -> int:
    ch: int = 0
    ci: int = 0
    while ci < len(m.imports.registry.items):
        cl: Cls = m.imports.registry.items[ci]
        mj: int = 0
        while mj < len(cl.method_defs):
            if cl.method_rets[mj] == "":
                node: Node = cl.method_defs[mj]
                env: Env = inf_env_copy(gty)
                pn: list[str] = cl.method_pnames[mj]
                pt: list[str] = cl.method_ptys[mj]
                k: int = 0
                # First parameter of @classmethod is cls, not an instance.
                cmkind: int = 0
                if mj < len(cl.method_kinds):
                    cmkind = cl.method_kinds[mj]
                while k < len(pn) and k < len(pt):
                    ty: str = pt[k]
                    if k == 0 and cmkind != 1:
                        ty = cl.name
                        if cmkind == 2:
                            ty = "type[" + cl.name + "]"
                    inf_env_set_opt(env, pn[k], ty)
                    k += 1
                body: list[Node] = grp(node, "body:")
                py_scope_enter(m.imports, pn, body)
                inf_collect_locals(m, env, body)
                refine_empty_locals(m, env, body, [])
                rt: str = inf_ret_of_stmts(m, env, body, 1)
                if rt != "":
                    cl.method_rets[mj] = rt
                    ch += 1
                py_scope_leave(m.imports)
            mj += 1
        ci += 1
    return ch


def inf_name_used(body: list[Node], nm: str) -> bool:
    i: int = 0
    while i < len(body):
        if inf_name_used_node(body[i], nm):
            return True
        i += 1
    return False


def inf_name_used_node(n: Node, nm: str) -> bool:
    if is_name_expr(n) and head_args(n.head) == nm:
        return True
    if n.kind == "FUNCDEF" or n.kind == "CLASSDEF":
        return False
    i: int = 0
    while i < len(n.kids):
        if inf_name_used_node(n.kids[i], nm):
            return True
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            if inf_name_used_node(gk[ii], nm):
                return True
            ii += 1
        j += 1
    return False


def infer_unknown_unused_methods(m: IrMod) -> None:
    # Unannotated, never-referenced method params default to unknown (e.g. __exit__).
    ci: int = 0
    while ci < len(m.imports.registry.items):
        cl: Cls = m.imports.registry.items[ci]
        mj: int = 0
        while mj < len(cl.method_defs):
            node: Node = cl.method_defs[mj]
            pn: list[str] = cl.method_pnames[mj]
            pt: list[str] = cl.method_ptys[mj]
            body: list[Node] = grp(node, "body:")
            k: int = 0
            while k < len(pn) and k < len(pt):
                if k > 0 and pt[k] == "":
                    if not inf_name_used(body, pn[k]):
                        pt[k] = "unknown"
                k += 1
            mj += 1
        ci += 1


def infer_sync_class_tables(m: IrMod) -> None:
    ci: int = 0
    while ci < len(m.imports.registry.items):
        cl: Cls = m.imports.registry.items[ci]
        mj: int = 0
        while mj < len(cl.methods):
            if cl.methods[mj] == "__init__":
                while len(cl.init_ptys) > 0:
                    cl.init_ptys.pop()
                k: int = 1
                while k < len(cl.method_ptys[mj]):
                    cl.init_ptys.append(cl.method_ptys[mj][k])
                    k += 1
            mj += 1
        # Write finalized method signatures back into inherited lookup tables (lk_*),
        # keeping the MRO-selected owner. Imported bases use module interface signatures.
        pos: int = 0
        while pos < len(cl.lk_names):
            if cl.lk_owner[pos] <= -2:
                pos += 1
                continue
            owner: Cls = m.imports.registry.items[cl.lk_owner[pos]]
            mj = cl.lk_own[pos]
            cl.lk_rets[pos] = owner.method_rets[mj]
            cl.lk_ptys[pos] = owner.method_ptys[mj]
            cl.lk_pnames[pos] = owner.method_pnames[mj]
            pos += 1
        # Rebuild constructor parameter lists from finalized lk_* entries.
        ii: int = cls_lk_find(cl, "__init__")
        if ii >= 0 and cl.lk_owner[ii] >= 0:
            oi2: Cls = m.imports.registry.items[cl.lk_owner[ii]]
            oj2: int = cl.lk_own[ii]
            cl.init_meta = oi2.method_meta[oj2]
            while len(cl.init_pnames) > 0:
                cl.init_pnames.pop()
            while len(cl.init_ptys) > 0:
                cl.init_ptys.pop()
            k2: int = 1
            while k2 < len(cl.lk_pnames[ii]):
                cl.init_pnames.append(cl.lk_pnames[ii][k2])
                cl.init_ptys.append(cl.lk_ptys[ii][k2])
                k2 += 1
        ci += 1


def inf_fill_unknown(m: IrMod) -> None:
    # Remaining empty params/returns become unknown; unsupported uses fail closed in lowering.

    fi: int = 0
    while fi < len(m.fn_nodes):
        pt: list[str] = m.fn_info[fi].params
        k: int = 0
        while k < len(pt):
            if pt[k] == "":
                pt[k] = "unknown"
            k += 1
        if m.fn_info[fi].abi_return == "":
            m.fn_info[fi].abi_return = "unknown"
        fi += 1
    ci: int = 0
    while ci < len(m.imports.registry.items):
        cl: Cls = m.imports.registry.items[ci]
        mj: int = 0
        while mj < len(cl.methods):
            pt2: list[str] = cl.method_ptys[mj]
            k2: int = 0
            while k2 < len(pt2):
                if pt2[k2] == "":
                    pt2[k2] = "unknown"
                k2 += 1
            if cl.method_rets[mj] == "":
                cl.method_rets[mj] = "unknown"
            mj += 1
        ci += 1


def infer_defaults_fn(m: IrMod, st: Node) -> None:
    fi: int = fn_find(m, head_args(st.head))
    if fi <= 0:
        return
    pt: list[str] = m.fn_info[fi - 1].params
    meta: list[int] = abi_param_meta(st)
    npos: int = meta[0]
    nd: int = len(st.defaults)
    pi: int = 0
    kwc: int = 0
    k: int = 0
    while k < len(st.args_info) and k < len(pt):
        a: ArgRec = st.args_info[k]
        dn: Node = Node()
        if a.kind == "posonly" or a.kind == "arg":
            if meta[4 + pi] == 1:
                di: int = pi - (npos - nd)
                if di >= 0 and di < nd:
                    dn = st.defaults[di]
            pi += 1
        elif a.kind == "kwonly":
            if meta[4 + npos + kwc] == 1:
                if kwc < len(st.kw_defaults):
                    dn = st.kw_defaults[kwc]
                kwc += 1
        if a.ann.kind == "" and dn.head == "Constant(None)":
            pt[k] = "unknown"
        if pt[k] == "" and dn.kind != "":
            et: str = inf_ty_safe(m, Env(), dn)
            if et != "":
                pt[k] = et
        k += 1


def infer_defaults_stmts(m: IrMod, stmts: list[Node]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "FUNCDEF":
            infer_defaults_fn(m, st)
            infer_defaults_stmts(m, grp(st, "body:"))
        elif st.kind in ("IF", "WHILE", "FOR", "TRY", "WITH", "MATCH"):
            j: int = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if lab == "" or lab == "body:" or lab == "orelse:" or lab.startswith("except ") or lab == "finally:":
                    infer_defaults_stmts(m, st.groups[j].kids)
                j += 1
            if st.kind == "TRY":
                infer_defaults_stmts(m, st.elsebody)
        i += 1


def infer_defaults_mod(m: IrMod, body: list[Node]) -> None:
    infer_defaults_stmts(m, body)


def inf_refresh_fn_globals(m: IrMod, body: list[Node], gty: Env) -> None:
    # Refresh module function value types after each round so call sites see updated signatures.
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "FUNCDEF":
            nm: str = head_args(st.head)
            fi: int = fn_find(m, nm)
            if fi > 0:
                ft: str = fn_fty(m, fi)
                gi: int = gfind(m, nm)
                if gi >= 0:
                    m.globals_t[gi] = ft
                gty.set(nm, ft)
        i += 1


def infer_missing_annot(m: IrMod, body: list[Node]) -> None:
    m.mod_body = body
    gty: Env = Env()
    inf_globals_narrow(m, body, gty)
    rounds: int = 0
    while rounds < 4:
        ch: int = 0
        ch += infer_returns_mod(m, gty)
        inf_refresh_fn_globals(m, body, gty)
        ch += infer_params_mod(m, gty)
        inf_refresh_fn_globals(m, body, gty)
        ch += infer_method_returns(m, gty)
        if ch == 0:
            break
        rounds += 1
    # After call evidence and return inference, fill remaining unannotated params from literal defaults.
    infer_defaults_mod(m, body)
    infer_unknown_unused_methods(m)
    inf_fill_unknown(m)
    infer_sync_class_tables(m)
    # Clear temporary inference globals so setup_globals rebuilds them.
    reset_globals(m)


def sup_ty_final(imports_ctx: PyImportContext, t: str) -> int:
    # Allow inferred unknown and function-value types into lowering (unsupported ops fail closed).

    if t == "unknown":
        return 1
    if t.startswith("func("):
        return 1
    # asyncio primitives, tasks, and futures are RC heap signature types.
    if async_prim_heap(t) == 1:
        return 1
    return sup_ty(imports_ctx, t)
