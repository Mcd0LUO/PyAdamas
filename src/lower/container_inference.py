# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


def infer_validate(m: IrMod) -> None:
    # Fail-closed check after inference: missing annotations (still "") or
    # unsupported types are rejected; error text keeps the existing bucket wording.
    # Hole filling may overwrite async return shells; restore coroutine[...]/asyncgen[...].
    async_retype_rets(m)
    fi: int = 0
    while fi < len(m.fn_nodes):
        node: Node = m.fn_nodes[fi]
        nm: str = m.fn_names[fi]
        pn: list[str] = abi_param_names(node)
        pt: list[str] = m.fn_info[fi].params
        k: int = 0
        while k < len(pn) and k < len(pt):
            if pt[k] == "":
                unsup("cannot infer parameter type of " + nm + "." + pn[k])
            # Inferred unknown / func(...) may enter lower; other unsupported
            # types still fail closed.

            if sup_ty_final(m.imports, pt[k]) == 0:
                unsup("non-int parameter type " + pt[k])
            k += 1
        if m.fn_info[fi].abi_return == "":
            unsup("cannot infer return type of " + nm)
        # Generator functions: fn_rets is generator[elem] (shares the dual
        # function slot with coroutines, fn_async also set; branch on fn_gen first).
        if fi < len(m.fn_gen) and m.fn_gen[fi] == 1:
            gie: str = gen_decl_elem_ty(m.imports, m.fn_info[fi].abi_return)
            if gie == "":
                gen_unsup("generator element type")
            if sup_ty_final(m.imports, gie) == 0:
                gen_unsup("generator element type " + gie)
            fi += 1
            continue
        # Async functions: fn_rets is coroutine[elem]; validate the element type
        # (fail-closed text keeps the async function bucket).
        if fi < len(m.fn_async) and m.fn_async[fi] == 1:
            # asyncgen: fn_rets is asyncgen[Y]; validate the element type (unknown allowed).
            if ty_is_asyncgen(m.fn_info[fi].abi_return):
                agie: str = asyncgen_inner(m.fn_info[fi].abi_return)
                if agie == "":
                    async_unsup()
                if agie != "unknown" and sup_ty_final(m.imports, agie) == 0:
                    async_unsup()
                fi += 1
                continue
            inner: str = coroutine_inner(m.fn_info[fi].abi_return)
            if inner == "":
                async_unsup()
            if sup_ty_final(m.imports, inner) == 0:
                async_unsup()
            fi += 1
            continue
        if sup_ty_final(m.imports, m.fn_info[fi].abi_return) == 0:
            unsup("non-int return type " + m.fn_info[fi].abi_return)
        fi += 1
    ci: int = 0
    while ci < len(m.imports.registry.items):
        cl: Cls = m.imports.registry.items[ci]
        mj: int = 0
        while mj < len(cl.methods):
            mn: str = cl.methods[mj]
            pn2: list[str] = cl.method_pnames[mj]
            pt2: list[str] = cl.method_ptys[mj]
            k2: int = 0
            while k2 < len(pn2) and k2 < len(pt2):
                if k2 > 0:
                    if pt2[k2] == "":
                        unsup("cannot infer parameter type of " + cl.name + "." + mn + "." + pn2[k2])
                    if sup_ty_final(m.imports, pt2[k2]) == 0:
                        unsup("annotation class member type " + pt2[k2] + " (param " + cl.name + "." + mn + "." + pn2[k2] + ")")
                k2 += 1
            if cl.method_rets[mj] == "":
                unsup("cannot infer return type of " + cl.name + "." + mn)
            # Generator method returns generator[Y] (dual function slot; same as module-level generators).
            if cl.method_flags[mj].is_generator:
                gie_m: str = gen_decl_elem_ty(m.imports, cl.method_rets[mj])
                if gie_m == "":
                    gen_unsup("generator element type")
                if sup_ty_final(m.imports, gie_m) == 0:
                    gen_unsup("generator element type " + gie_m)
                mj += 1
                continue
            # Async method returns coroutine[elem]; validate only the element type
            # (fail-closed text keeps the async function bucket).
            if method_is_async(cl, mj):
                inner_m: str = coroutine_inner(cl.method_rets[mj])
                if inner_m == "" or not async_scalar_ty(inner_m):
                    async_unsup()
                mj += 1
                continue
            if sup_ty_final(m.imports, cl.method_rets[mj]) == 0:
                unsup("method return type " + cl.method_rets[mj] + " (" + cl.name + "." + mn + ")")
            mj += 1
        ci += 1
# Local empty-container / bare-container annotation hole filling.
# typecheck records element holes for `x = []`, `x: list = []`, `d = {}`,
# `d: dict = {}` and bare container params, then fills them from same-scope use
# sites (append/insert/extend args, subscript stores, call/return expectations,
# literal elements). lower is annotation-driven: bare annotations stay at
# list[unknown] (append fails closed) and unannotated empty lists default to
# list[int]. Results are precomputed before lower, keyed by decl position + name.


def store_field_unknown(m: IrMod, f: IrFn, obj: int, off: int, v: int,
                        vty: str) -> None:
    # store_field unknown-domain branch: move_fresh(v, unknown) ->
    # retain_for_store (heap rc_inc / unknown rc_inc_unknown / scalar no retain) ->
    # load old value -> store -> rc_dec_unknown old value.
    # Called by lower_ir.store_field when the field type is unknown (destroy/GC
    # release via the field_heap=2 registry).
    moved: bool = False
    if fresh_take(f, v) == 1:
        rc_temp_take(m, f, v)
        f.rc_pushes -= 1
        moved = True
    if not moved:
        # The field write may have boxed a float as unknown; do not skip retain as a scalar.
        if ty_union_domain(fn_vty(f, v)) == 1 or vty == "":
            rc_inc_unknown(m, f, v)
        elif is_heap(m.imports, vty) == True:
            rc_inc(m, f, v)
    oldu: int = e_field_get(m, f, obj, off, "unknown")
    e_field_set(m, f, obj, off, v)
    rc_dec_unknown(m, f, oldu)


def lh_shell_ok(cur: str, fill: str) -> bool:
    if cur == "list[unknown]":
        return fill.startswith("list[")
    if cur == "dict[unknown, unknown]":
        return fill.startswith("dict[")
    return False


def lh_lit_ok(kind: str, ty: str, fill: str) -> bool:
    if kind not in ("list", "dict"):
        return False
    prefix: str = kind + "["
    return fill.startswith(prefix) and ty.startswith(prefix)


def lh_lit_kind(n: Node) -> str:
    if n.kind == "SEQ" and n.head == "List":
        return "list"
    if n.kind == "LABELED" and n.head == "Dict":
        return "dict"
    return ""


def lh_cand_find(cands: list[list[str]], name: str) -> int:
    for index, candidate in enumerate(cands):
        if candidate[0] == name:
            return index
    return -1


def lh_cand_add(cands: list[list[str]], line: int, name: str, kind: str) -> None:
    ci: int = lh_cand_find(cands, name)
    if ci >= 0:
        cands[ci].append(str(line))
        return
    row: list[str] = []
    row.append(name)
    row.append(kind)
    row.append(str(line))
    cands.append(row)


def lh_ann_explicit_unknown(n: Node) -> int:
    # Explicit list[object]/list[Any]/list[unknown] empty-literal elements are
    # already typed by typecheck (not holes). Check syntax only, to avoid decoding
    # annotations early (dict[...] Tuple children make ann_ty fail closed).
    if is_name_expr(n):
        nm0: str = head_args(n.head)
        if nm0 in ("object", "Any", "unknown"):
            return 1
        return 0
    if n.kind == "BIN" and n.head == "Subscript" and len(n.kids) == 2:
        a: Node = n.kids[1]
        if n.kids[0].head in ("Name(dict)", "Name(Dict)") and a.head == "Tuple" and len(a.kids) == 2:
            return lh_ann_explicit_unknown(a.kids[1])
        if a.kind == "BIN" and a.head == "Subscript" and len(a.kids) == 2 and hole_is_bare_list(a.kids[0]):
            return lh_ann_explicit_unknown(a)
        if is_name_expr(a):
            nm: str = head_args(a.head)
            if nm in ("object", "Any", "unknown"):
                return 1
    return 0


def lh_collect_cands(stmts: list[Node], cands: list[list[str]]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED" and (st.head == "AnnAssign" or st.head == "Assign"):
            tg: list[Node] = maybe_grp(st, "target:")
            vg: list[Node] = maybe_grp(st, "value:")
            if len(tg) == 1 and len(vg) == 1 and is_name_expr(tg[0]):
                lk: str = lh_lit_kind(vg[0])
                if lk != "":
                    # Explicit container annotations (list[unknown]/dict[unknown, unknown])
                    # are the t_unknown() global singleton (fill_hole skips them) and
                    # must not be filled from use-site evidence; only bare `list`/`dict`
                    # annotations (fresh_hole) or unannotated empty literals are holes.
                    addc: bool = False
                    if st.head == "Assign":
                        if len(vg[0].kids) == 0:
                            addc = True
                    else:
                        ag0: list[Node] = maybe_grp(st, "annotation:")
                        if (len(ag0) == 1 and ag0[0].kind == "LEAF" and
                                ag0[0].head[0:5] == "Name("):
                            anm0: str = head_args(ag0[0].head)
                            if anm0 in ("list", "dict"):
                                addc = True
                    if addc:
                        lh_cand_add(cands, st.line, head_args(tg[0].head), lk)
        if k in ("IF", "WHILE", "FOR", "TRY", "WITH", "MATCH"):
            j: int = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if lab == "" or lab == "body:" or lab == "orelse:" or lab.startswith("except ") or lab == "finally:":
                    lh_collect_cands(st.groups[j].kids, cands)
                j += 1
            if k == "TRY":
                lh_collect_cands(st.elsebody, cands)
        i += 1


def lh_ev_list(etys: list[list[str]], bad: list[int], ci: int, ty: str) -> None:
    if ty in ("", "unknown"):
        bad[ci] = 1
        return
    etys[ci].append(ty)


def lh_ev_dict(ktys: list[list[str]], vtys: list[list[str]], bad: list[int],
               ci: int, kt: str, vt: str) -> None:
    if kt == "" or vt == "" or kt == "unknown" or vt == "unknown":
        bad[ci] = 1
        return
    ktys[ci].append(kt)
    vtys[ci].append(vt)


def lh_expect_add(imports_ctx: PyImportContext, cands: list[list[str]], etys: list[list[str]],
                  ktys: list[list[str]], vtys: list[list[str]],
                  bad: list[int], ci: int, pty: str) -> None:
    if pty in ("", "unknown"):
        return
    if cands[ci][1] == "list":
        if pty.startswith("list["):
            e: str = container_elem_ty(imports_ctx, pty)
            if e not in ("", "unknown"):
                etys[ci].append(e)
        return
    if ty_is_dict_ty(pty):
        kt: str = imports_ctx.semantic.types.dict_key(pty)
        vt: str = imports_ctx.semantic.types.dict_value(pty)
        if kt != "" and vt != "" and kt != "unknown" and vt != "unknown":
            ktys[ci].append(kt)
            vtys[ci].append(vt)


def lh_call_expect(m: IrMod, env: Env, n: Node, f0: Node, args: list[Node],
                   cands: list[list[str]], etys: list[list[str]],
                   ktys: list[list[str]], vtys: list[list[str]],
                   bad: list[int]) -> None:
    if is_name_expr(f0):
        cnm: str = head_args(f0.head)
        fi: int = fn_find(m, cnm)
        if fi > 0 and fn_name_count(m, cnm) == 1:
            pt0: list[str] = m.fn_info[fi - 1].params
            k0: int = 0
            while k0 < len(args) and k0 < len(pt0):
                an0: Node = args[k0]
                if is_name_expr(an0):
                    ci0: int = lh_cand_find(cands, head_args(an0.head))
                    if ci0 >= 0:
                        lh_expect_add(m.imports, cands, etys, ktys, vtys, bad, ci0, pt0[k0])
                k0 += 1
        return
    if is_attribute_expr(f0) and len(f0.kids) == 1:
        bt: str = inf_ty_safe(m, env, f0.kids[0])
        ci1: int = cls_find(m.imports, bt)
        if ci1 < 0:
            return
        mn: str = f0.head[11:len(f0.head) - 1]
        cl: Cls = m.imports.registry.items[ci1]
        mj: int = 0
        while mj < len(cl.methods):
            if cl.methods[mj] == mn:
                pt1: list[str] = cl.method_ptys[mj]
                k1: int = 1
                while k1 < len(args) + 1 and k1 < len(pt1):
                    an1: Node = args[k1 - 1]
                    if is_name_expr(an1):
                        ci2: int = lh_cand_find(cands, head_args(an1.head))
                        if ci2 >= 0:
                            lh_expect_add(m.imports, cands, etys, ktys, vtys, bad, ci2, pt1[k1])
                    k1 += 1
                return
            mj += 1


def lh_lit_ev(m: IrMod, env: Env, v: Node, cands: list[list[str]],
              etys: list[list[str]], ktys: list[list[str]],
              vtys: list[list[str]], bad: list[int], ci: int) -> None:
    if cands[ci][1] == "list":
        if v.kind == "SEQ" and v.head == "List":
            i: int = 0
            while i < len(v.kids):
                lh_ev_list(etys, bad, ci, inf_ty_safe(m, env, v.kids[i]))
                i += 1
        return
    if v.kind == "LABELED" and v.head == "Dict":
        gi: int = 0
        while gi < len(v.groups):
            if v.groups[gi].label == "key:":
                kn: Node = v.groups[gi].kids[0]
                gi += 1
                vn: Node = v.groups[gi].kids[0]
                lh_ev_dict(ktys, vtys, bad, ci, inf_ty_safe(m, env, kn),
                           inf_ty_safe(m, env, vn))
                gi += 1
                continue
            gi += 1


def lh_scan_node(m: IrMod, env: Env, n: Node, cands: list[list[str]],
                 etys: list[list[str]], ktys: list[list[str]],
                 vtys: list[list[str]], bad: list[int], ret_ty: str) -> None:
    if n.kind == "FUNCDEF" or n.kind == "CLASSDEF":
        return
    if n.kind == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        args: list[Node] = maybe_grp(n, "args:")
        if len(fk) == 1:
            f0: Node = fk[0]
            if is_attribute_expr(f0) and len(f0.kids) == 1:
                attr: str = f0.head[11:len(f0.head) - 1]
                b0: Node = f0.kids[0]
                if is_name_expr(b0):
                    ci: int = lh_cand_find(cands, head_args(b0.head))
                    if ci >= 0:
                        if cands[ci][1] == "list":
                            if attr in ("append", "insert"):
                                ai: int = 0
                                if attr == "insert":
                                    ai = 1
                                if len(args) <= ai:
                                    bad[ci] = 1
                                else:
                                    lh_ev_list(etys, bad, ci, inf_ty_safe(m, env, args[ai]))
                            elif attr == "extend":
                                if len(args) != 1:
                                    bad[ci] = 1
                                else:
                                    at: str = inf_ty_safe(m, env, args[0])
                                    if at.startswith("list["):
                                        lh_ev_list(etys, bad, ci, container_elem_ty(m.imports, at))
                                    else:
                                        bad[ci] = 1
                            elif (attr == "pop" or attr == "remove" or attr == "sort" or
                                  attr == "reverse" or attr == "clear" or attr == "count" or
                                  attr == "index" or attr == "copy"):
                                pass
                            else:
                                bad[ci] = 1
                        else:
                            if (attr == "get" or attr == "keys" or attr == "values" or
                                    attr == "items" or attr == "clear" or attr == "pop" or
                                    attr == "popitem" or attr == "setdefault" or attr == "copy"):
                                pass
                            else:
                                bad[ci] = 1
            lh_call_expect(m, env, n, f0, args, cands, etys, ktys, vtys, bad)
    if n.kind == "LABELED" and n.head == "Assign":
        tg: list[Node] = maybe_grp(n, "target:")
        vg: list[Node] = maybe_grp(n, "value:")
        if (len(tg) == 1 and len(vg) == 1 and tg[0].kind == "BIN" and
                tg[0].head == "Subscript" and len(tg[0].kids) == 2):
            b1: Node = tg[0].kids[0]
            if is_name_expr(b1):
                ci3: int = lh_cand_find(cands, head_args(b1.head))
                if ci3 >= 0:
                    if cands[ci3][1] == "dict":
                        lh_ev_dict(ktys, vtys, bad, ci3,
                                   inf_ty_safe(m, env, tg[0].kids[1]),
                                   inf_ty_safe(m, env, vg[0]))
                    else:
                        lh_ev_list(etys, bad, ci3, inf_ty_safe(m, env, vg[0]))
    if n.kind == "LABELED" and n.head == "AnnAssign":
        tg2: list[Node] = maybe_grp(n, "target:")
        vg2: list[Node] = maybe_grp(n, "value:")
        if len(tg2) == 1 and len(vg2) == 1 and is_name_expr(tg2[0]):
            ci4: int = lh_cand_find(cands, head_args(tg2[0].head))
            if ci4 >= 0:
                lh_lit_ev(m, env, vg2[0], cands, etys, ktys, vtys, bad, ci4)
                an: list[Node] = maybe_grp(n, "annotation:")
                if len(an) == 1 and is_name_expr(vg2[0]):
                    aty: str = inf_ann_safe(m.imports, an[0])
                    if aty != "":
                        ci5: int = lh_cand_find(cands, head_args(vg2[0].head))
                        if ci5 >= 0:
                            lh_expect_add(m.imports, cands, etys, ktys, vtys, bad, ci5, aty)
        if len(tg2) == 1 and len(vg2) == 1 and is_name_expr(vg2[0]):
            ci6: int = lh_cand_find(cands, head_args(vg2[0].head))
            if ci6 >= 0:
                an2: list[Node] = maybe_grp(n, "annotation:")
                if len(an2) == 1:
                    aty2: str = inf_ann_safe(m.imports, an2[0])
                    if aty2 != "":
                        lh_expect_add(m.imports, cands, etys, ktys, vtys, bad, ci6, aty2)
    if n.kind == "BIN" and n.head == "Return":
        if len(n.kids) == 1 and ret_ty != "" and is_name_expr(n.kids[0]):
            ci7: int = lh_cand_find(cands, head_args(n.kids[0].head))
            if ci7 >= 0:
                lh_expect_add(m.imports, cands, etys, ktys, vtys, bad, ci7, ret_ty)
    i: int = 0
    while i < len(n.kids):
        lh_scan_node(m, env, n.kids[i], cands, etys, ktys, vtys, bad, ret_ty)
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            lh_scan_node(m, env, gk[ii], cands, etys, ktys, vtys, bad, ret_ty)
            ii += 1
        j += 1


def lh_finalize(imports_ctx: PyImportContext, cands: list[list[str]], etys: list[list[str]],
                ktys: list[list[str]], vtys: list[list[str]],
                bad: list[int], filled: list[int]) -> None:
    i: int = 0
    while i < len(cands):
        if bad[i] == 0 and filled[i] == 0:
            if cands[i][1] == "list":
                if len(etys[i]) > 0:
                    ty: str = etys[i][0]
                    j: int = 1
                    while j < len(etys[i]):
                        ty = inf_join(ty, etys[i][j])
                        j += 1
                    if ty != "" and ty != "unknown" and sup_ty_final(imports_ctx, ty) == 1:
                        fill: str = "list[" + ty + "]"
                        imports_ctx.semantic.applied.append(i)
                        li: int = 2
                        while li < len(cands[i]):
                            imports_ctx.semantic.record_fill(int(cands[i][li]), cands[i][0], fill)
                            li += 1
            else:
                if len(ktys[i]) > 0 and len(vtys[i]) > 0:
                    kt: str = ktys[i][0]
                    j: int = 1
                    while j < len(ktys[i]):
                        kt = inf_join(kt, ktys[i][j])
                        j += 1
                    vt: str = vtys[i][0]
                    j = 1
                    while j < len(vtys[i]):
                        vt = inf_join(vt, vtys[i][j])
                        j += 1
                    if kt == IR_BOOL:
                        kt = IR_INT
                    if ((kt == IR_INT or kt == IR_STR) and vt != "" and
                            vt != "unknown" and sup_ty_final(imports_ctx, vt) == 1):
                        fill2: str = "dict[" + kt + ", " + vt + "]"
                        imports_ctx.semantic.applied.append(i)
                        li2: int = 2
                        while li2 < len(cands[i]):
                            imports_ctx.semantic.record_fill(int(cands[i][li2]), cands[i][0], fill2)
                            li2 += 1
        i += 1


def lh_env_for_one(m: IrMod, env: Env, tg: Node, ety: str) -> None:
    if ety in ("", "unknown"):
        return
    if tg.kind == "SEQ" and tg.head == "Tuple":
        ets: list[str] = m.semantic.types.tuple_elements(ety)
        if not ets:
            return
        k: int = 0
        while k < len(tg.kids) and k < len(ets):
            ck: Node = tg.kids[k]
            if is_name_expr(ck):
                inf_env_set_opt(env, head_args(ck.head), ets[k])
            k += 1
        return
    if is_name_expr(tg):
        inf_env_set_opt(env, head_args(tg.head), ety)


def lh_env_fors(m: IrMod, env: Env, stmts: list[Node]) -> None:
    # Evidence environment: types of for-loop target names (range->int / container
    # element / dict key). inf_collect_locals is conservative and leaves range loop
    # vars unregistered, degrading append args to untyped (evidence dropped).
    # Only loop vars that can be proven are added here.
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "FOR":
            tg: list[Node] = maybe_grp(st, "target:")
            ig: list[Node] = maybe_grp(st, "iter:")
            if len(tg) == 1 and len(ig) == 1:
                ity: str = inf_ty_safe(m, env, ig[0])
                ety: str = ""
                if ity.startswith("range[") or ity == "range":
                    ety = IR_INT
                else:
                    ety = inf_iter_elem_ty(m.imports, ity)
                    if ety == "" and ty_is_dict_ty(ity):
                        ety = m.semantic.types.dict_key(ity)
                lh_env_for_one(m, env, tg[0], ety)
            lh_env_fors(m, env, grp(st, "body:"))
            og: list[Node] = maybe_grp(st, "orelse:")
            if og:
                lh_env_fors(m, env, og)
        elif st.kind in ("IF", "WHILE", "WITH", "MATCH"):
            j: int = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if lab in ("", "body:", "orelse:"):
                    lh_env_fors(m, env, st.groups[j].kids)
                j += 1
        elif st.kind == "TRY":
            lh_env_fors(m, env, grp(st, "body:"))
            jt: int = 0
            while jt < len(st.groups):
                labt: str = st.groups[jt].label
                if labt.startswith("except ") or labt == "finally:" or labt == "orelse:":
                    lh_env_fors(m, env, st.groups[jt].kids)
                jt += 1
            lh_env_fors(m, env, st.elsebody)
        i += 1



# A call can contribute evidence only for a refinable parameter. Retain
# environments along the whole ancestor path when any nested call qualifies.
def inf_call_target(m: IrMod, fi: int) -> bool:
    for t in m.fn_info[fi-1].params:
        if inf_is_hole_ty(t) or t == "generator[unknown]":
            return True
    return False

def inf_contains_target(m: IrMod, n: Node) -> bool:
    if n.kind == "CLASSDEF":
        return False
    if n.kind == "CALL" or (n.kind == "LABELED" and n.head == "Call"):
        refs: list[Node] = maybe_grp(n, "func:")
        if len(refs) == 1 and is_name_expr(refs[0]):
            fi: int = fn_find(m, head_args(refs[0].head))
            if fi > 0 and inf_call_target(m, fi):
                return True
    for child in n.kids:
        if inf_contains_target(m, child):
            return True
    for g in n.groups:
        for part in g.kids:
            if inf_contains_target(m, part):
                return True
    return False

# No refinable parameter means no evidence pass at all.
def inf_needs_call_evidence(m: IrMod) -> bool:
    for function_info in m.fn_info:
        params: list[str] = function_info.params
        for t in params:
            if inf_is_hole_ty(t) or t == "generator[unknown]":
                return True
    return False


def lh_scope_run(m: IrMod, gty: Env, pn: list[str], pt: list[str],
                 stmts: list[Node], ret_ty: str, src: str) -> None:
    cands: list[list[str]] = []
    lh_collect_cands(stmts, cands)
    if not cands:
        return
    env: Env = inf_env_copy(gty)
    k: int = 0
    while k < len(pn) and k < len(pt):
        env.set(pn[k], pt[k])
        k += 1
    py_scope_enter(m.imports, pn, stmts)
    inf_collect_locals(m, env, stmts)
    lh_env_fors(m, env, stmts)
    gnames: list[str] = []
    collect_global_names(stmts, gnames)
    filled: list[int] = []
    i: int = 0
    while i < len(cands):
        if idx_in_list(cands[i][0], gnames) >= 0:
            filled.append(2)
        else:
            filled.append(0)
        i += 1
    # Multiple rounds: filled candidate types enter the evidence environment so
    # chained evidence (container of container, etc.) converges.
    rnd: int = 0
    while rnd < 4:
        etys: list[list[str]] = []
        ktys: list[list[str]] = []
        vtys: list[list[str]] = []
        bad: list[int] = []
        i = 0
        while i < len(cands):
            if filled[i] == 2:
                bad.append(1)
            else:
                bad.append(0)
            e1: list[str] = []
            etys.append(e1)
            e2: list[str] = []
            ktys.append(e2)
            e3: list[str] = []
            vtys.append(e3)
            i += 1
        i = 0
        while i < len(cands):
            if filled[i] == 1:
                fv0: str = m.semantic.lookup_fill(int(cands[i][2]), cands[i][0])
                if fv0 != "":
                    env.set(cands[i][0], fv0)
            i += 1
        m.semantic.applied.clear()
        for stmt in stmts:
            lh_scan_node(m, env, stmt, cands, etys, ktys, vtys, bad, ret_ty)
        lh_finalize(m.imports, cands, etys, ktys, vtys, bad, filled)
        if len(m.semantic.applied) == 0:
            break
        i = 0
        while i < len(m.semantic.applied):
            ai: int = m.semantic.applied[i]
            filled[ai] = 1
            fv1: str = m.semantic.lookup_fill(int(cands[ai][2]), cands[ai][0])
            if fv1 != "":
                env.set(cands[ai][0], fv1)
            i += 1
        rnd += 1
    py_scope_leave(m.imports)


def lh_param_run(m: IrMod, gty: Env, pn: list[str], pt: list[str],
                 definition: Node, ret_ty: str, skip0: int) -> None:
    # Bare container parameter holes: fill from use-site evidence in the function
    # body (use-site direction of fill_holes_recursive). Line 0 is the placeholder
    # key for non-local bindings; the caller consumes the fills afterwards.
    cands: list[list[str]] = []
    k: int = 0
    while k < len(pn) and k < len(pt):
        if k >= skip0:
            if pt[k] == "list[unknown]":
                if k >= len(definition.args_info) or lh_ann_explicit_unknown(definition.args_info[k].ann) == 0:
                    lh_cand_add(cands, 0, pn[k], "list")
            elif pt[k] == "dict[unknown, unknown]":
                lh_cand_add(cands, 0, pn[k], "dict")
        k += 1
    if not cands:
        return
    stmts: list[Node] = grp(definition, "body:")
    env: Env = inf_env_copy(gty)
    k = 0
    while k < len(pn) and k < len(pt):
        env.set(pn[k], pt[k])
        k += 1
    py_scope_enter(m.imports, pn, stmts)
    inf_collect_locals(m, env, stmts)
    lh_env_fors(m, env, stmts)
    etys: list[list[str]] = []
    ktys: list[list[str]] = []
    vtys: list[list[str]] = []
    bad: list[int] = []
    filled: list[int] = []
    i: int = 0
    while i < len(cands):
        bad.append(0)
        filled.append(0)
        e1: list[str] = []
        etys.append(e1)
        e2: list[str] = []
        ktys.append(e2)
        e3: list[str] = []
        vtys.append(e3)
        i += 1
    i = 0
    while i < len(stmts):
        lh_scan_node(m, env, stmts[i], cands, etys, ktys, vtys, bad, ret_ty)
        i += 1
    lh_finalize(m.imports, cands, etys, ktys, vtys, bad, filled)
    k = 0
    while k < len(pn) and k < len(pt):
        if k >= skip0:
            fv: str = m.semantic.lookup_fill(0, pn[k])
            if fv != "":
                pt[k] = fv
        k += 1
    # The non-local binding placeholder key (line 0) collides across functions:
    # clear fill entries right after this run.
    m.semantic.clear_fills()
    py_scope_leave(m.imports)


def infer_param_use_holes(m: IrMod, gty: Env) -> None:
    # Use-site filling for bare container parameter holes (module functions and
    # methods; the leading self param is skipped).
    m.semantic.clear_fills()
    for index, function in enumerate(m.fn_nodes):
        lh_param_run(m, gty, abi_param_names(function), m.fn_info[index].params,
                     function, m.fn_info[index].abi_return, 0)
    for cls in m.imports.registry.items:
        for method, definition in enumerate(cls.method_defs):
            lh_param_run(m, gty, cls.method_pnames[method], cls.method_ptys[method],
                         definition, cls.method_rets[method], 1)
    infer_sync_class_tables(m)


def infer_local_holes(m: IrMod, body: list[Node], gty: Env) -> None:
    # Use-site filling for local empty-container literals / bare-container
    # annotation holes (called before lower).
    m.semantic.clear_fills()
    for index, function in enumerate(m.fn_nodes):
        lh_scope_run(m, gty, abi_param_names(function), m.fn_info[index].params,
                     grp(function, "body:"), m.fn_info[index].abi_return, "fn")
    for cls in m.imports.registry.items:
        for method, definition in enumerate(cls.method_defs):
            lh_scope_run(m, gty, cls.method_pnames[method], cls.method_ptys[method],
                         grp(definition, "body:"), cls.method_rets[method], "method")

# Container typed-literal decision for Assign (want = storage_ty(target); same
# container kind as the literal -> lower_list_like / lower_dict(want)).
# Called from lower_mod's Assign branch (defined before lower_mod; resolves the
# symbol at runtime).
def typed_container_want(m: IrMod, f: IrFn, env: Env, v0: Node, ntgt: int,
                         want0: str) -> bool:
    if ntgt != 1:
        return False
    if v0.kind == "LABELED" and v0.head == "Dict" and want0.startswith("dict["):
        if m.semantic.types.dict_value(want0) != m.semantic.types.dict_value(dict_literal_ty(m, env, v0)):
            return True
        return False
    if (v0.kind == "SEQ" and v0.head == "List" and len(v0.kids) > 0 and
            want0.startswith("list[") and
            want0[5:len(want0) - 1] != list_elem_ty(m, env, v0)):
        return True
    return False

def own_ret_ty(f: IrFn, v: int, ast_ty: str) -> str:
    # Type criterion for own_return_value = static type of the vreg after coerce.
    t: str = fn_vty(f, v)
    if t == "":
        t = ast_ty
    return t

def node_has_bare_ann(n: Node, nm: str) -> bool:
    if n.kind == "LABELED" and n.head == "AnnAssign":
        tg: list[Node] = maybe_grp(n, "target:")
        ag: list[Node] = maybe_grp(n, "annotation:")
        if len(tg) == 1 and is_name_expr(tg[0]) and head_args(tg[0].head) == nm:
            if len(ag) == 1 and ag[0].kind == "LEAF" and ag[0].head in ("Name(list)", "Name(dict)"):
                return True
    i: int = 0
    while i < len(n.groups):
        gk: list[Node] = n.groups[i].kids
        j: int = 0
        while j < len(gk):
            if node_has_bare_ann(gk[j], nm):
                return True
            j += 1
        i += 1
    i = 0
    while i < len(n.kids):
        if node_has_bare_ann(n.kids[i], nm):
            return True
        i += 1
    i = 0
    while i < len(n.elsebody):
        if node_has_bare_ann(n.elsebody[i], nm):
            return True
        i += 1
    return False

def name_bare_container_ann(m: IrMod, f: IrFn, nm: str) -> bool:
    ast: Node = fn_ast_node(m, f)
    if ast.kind == "":
        return False
    i: int = 0
    while i < len(ast.args_info):
        a: ArgRec = ast.args_info[i]
        if a.name == nm:
            if a.ann.kind == "LEAF" and a.ann.head in ("Name(list)", "Name(dict)"):
                return True
            if i < len(ast.pannot) and ast.pannot[i].kind == "LEAF" and ast.pannot[i].head in ("Name(list)", "Name(dict)"):
                return True
            break
        i += 1
    return node_has_bare_ann(ast, nm)
