# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
def infer_targets(m: IrMod, env: Env, st: Node, ty: str) -> None:
    j: int = 0
    while j < len(st.groups):
        if st.groups[j].label == "target:":
            tg: Node = st.groups[j].kids[0]
            if is_attribute_expr(tg):
                j += 1
                continue
            if tg.kind == "BIN" and tg.head == "Subscript":
                j += 1
                continue
            if tg.kind == "SEQ" and tg.head == "Tuple":
                infer_tuple_targets(m, env, tg, ty)
                j += 1
                continue
            if not is_name_expr(tg):
                unsup("non-name assignment target")
            nm0: str = head_args(tg.head)
            if env.find(nm0) < 0:
                env.set(nm0, ty)
            else:
                # Binding None is weak: later concrete assignments retype the variable.
                # Scoped to variable rebinding so general joins keep their None semantics.
                if env.get(nm0) == IR_NONE and ty_is_list_ty(ty) == 1:
                    env.set(nm0, ann_optional_of(ty))
                elif env.get(nm0) == IR_NONE:
                    env.set(nm0, ty)
                else:
                    env.set(nm0, infer_join(env.get(nm0), ty))
        j += 1

def infer_join(a: str, b: str) -> str:
    # Variable type is fixed after first concrete binding (int->float rejected);
    # bool->int is allowed and normalizes the slot type to int.
    if a == b:
        return a
    if complex_pair(a, b):
        return "complex"
    if (a == IR_INT and b == IR_BOOL) or (a == IR_BOOL and b == IR_INT):
        return IR_INT
    # Keep bound type: int literal into float coerces; float into int fails
    # closed during coercion.
    return a

def infer_stmt(m: IrMod, env: Env, st: Node) -> None:
    k: str = st.kind
    if k == "LEAF" and (st.head[0:11] == "ImportFrom(" or st.head[0:7] == "Import "):
        # Bind native imports and pure Python module classes during inference so
        # annotations can resolve imported class names in the current module.
        inf_coll_bind(m.imports, env, st, m.srcpath)
        return
    if k == "LABELED":
        h: str = st.head
        if h == "AnnAssign":
            ty: str = ann_ty(m.imports, grp(st, "annotation:")[0])
            tg: Node = grp(st, "target:")[0]
            # self.x: T = v registers a field annotation without binding a local name.
            if is_attribute_expr(tg):
                return
            if not is_name_expr(tg):
                unsup("non-name annotated target")
            # Backfill bare container annotation holes from local use-site evidence.
            lhv: str = m.semantic.lookup_fill(st.line, head_args(tg.head))
            if lhv != "" and lh_shell_ok(ty, lhv):
                ty = lhv
            env.set(head_args(tg.head), ty)
            return
        if h == "Assign":
            vals: list[Node] = grp(st, "value:")
            # Propagate target type as expected type for empty container literals.
            expi: str = m.expect
            tgx: Node = grp(st, "target:")[0]
            exptx: str = assign_target_ty(m, env, tgx)
            if exptx != "":
                m.expect = exptx
            ty2: str = expr_type(m, env, vals[0])
            m.expect = expi
            # Backfill empty container literal element holes for newly bound names.
            if is_name_expr(tgx) and lh_lit_kind(vals[0]) != "":
                nmx: str = head_args(tgx.head)
                if env.find(nmx) < 0:
                    lhv2: str = m.semantic.lookup_fill(st.line, nmx)
                    if lhv2 != "" and lh_lit_ok(lh_lit_kind(vals[0]), ty2, lhv2):
                        ty2 = lhv2
            infer_targets(m, env, st, ty2)
            # Widen container element slot on subscript assignment.
            sub_assign_widen(m, env, st, ty2)
            return
        if h.startswith("AugAssign("):
            # AugAssign does not introduce names; attribute/subscript targets skip binding.
            tg3: Node = grp(st, "target:")[0]
            vn3: Node = grp(st, "value:")[0]
            # Widen target slot to the binary op result type (e.g. int += float -> float).
            aug_widen_target(m, env, tg3, expr_type(m, env, vn3), h[10:len(h) - 1])
            if is_attribute_expr(tg3):
                return
            if tg3.kind == "BIN" and tg3.head == "Subscript":
                return
            if not is_name_expr(tg3):
                unsup("non-name augassign target")
            if env.find(head_args(tg3.head)) < 0 and gfind(m, head_args(tg3.head)) < 0:
                unsup("augassign to unknown name " + head_args(tg3.head))
            return
        if h == "Assert":
            expr_type(m, env, st.kids[0])
            mg: list[Node] = maybe_grp(st, "msg:")
            if mg:
                expr_type(m, env, mg[0])
            return
        unsup("statement " + h)
    elif k == "IF":
        j: int = 0
        while j < len(st.groups):
            if st.groups[j].label == "body:":
                infer_stmts(m, env, st.groups[j].kids)
            elif st.groups[j].label == "orelse:":
                # Infer bindings inside the else branch as well (matches hoist).
                infer_stmts(m, env, st.groups[j].kids)
            j += 1
    elif k == "WHILE":
        infer_stmts(m, env, grp(st, "body:"))
        og: list[Node] = maybe_grp(st, "orelse:")
        if og:
            infer_stmts(m, env, og)
    elif k == "FOR":
        tg2: Node = grp(st, "target:")[0]
        if not for_target_ok(tg2):
            unsup("non-name for target")
        it2: Node = grp(st, "iter:")[0]
        if st.head == "For async":
            aet: str = aiter_info(m.imports, expr_type(m, env, it2))[1]
            for_target_infer(m, env, tg2, aet)
            infer_stmts(m, env, grp(st, "body:"))
            infer_stmts(m, env, maybe_grp(st, "orelse:"))
            return
        fty2: str = IR_INT
        is_rng2: bool = False
        if it2.kind == "CALL":
            rfk2: list[Node] = grp(it2, "func:")
            if len(rfk2) == 1 and rfk2[0].kind == "LEAF" and rfk2[0].head == "Name(range)":
                is_rng2 = True
        if not is_rng2:
            ity2: str = expr_type(m, env, it2)
            if ty_opt_inner(ity2) != "":
                # gen_if narrows Optional containers for iteration; inference only
                # needs the container element type and must keep the wide slot type.
                ity2 = ty_opt_inner(ity2)
            if ty_is_cls(m.imports, ity2) or pymodcls_is_ty(m.imports, ity2):
                # Class-instance iteration yields T when __iter__ annotates list[T], else unknown.
                fty2 = "unknown"
                if iter_m_total(m.imports, ity2, "__iter__", 0):
                    rit2: str = iter_m_ret(m.imports, ity2, "__iter__")
                    if ty_is_list_ty(rit2) == 1:
                        eit2: str = container_elem_ty(m.imports, rit2)
                        if eit2 != "":
                            fty2 = eit2
                    elif generator_elem_ty(rit2) != "":
                        fty2 = generator_elem_ty(rit2)
                    elif (ty_is_cls(m.imports, rit2) or pymodcls_is_ty(m.imports, rit2)) and iter_m_total(m.imports, rit2, "__next__", 0):
                        fty2 = iter_m_ret(m.imports, rit2, "__next__")
                for_target_infer(m, env, tg2, fty2)
                infer_stmts(m, env, grp(st, "body:"))
                og2b: list[Node] = maybe_grp(st, "orelse:")
                if og2b:
                    infer_stmts(m, env, og2b)
                return
            ety2: str = container_elem_ty2(m.imports, ity2)
            if ety2 != "":
                fty2 = ety2
            elif ity2 == IR_STR:
                fty2 = IR_STR
            elif ity2 == "bytes":
                fty2 = IR_INT
            elif ity2 == IR_FILE:
                # Iterating a file object yields str lines.
                fty2 = IR_STR
            elif ty_is_tuple_ty(ity2) == 1:
                fty2 = tuple_iter_elem_ty(m.imports, ity2)
            elif ty_is_dict_ty(ity2) or ty_is_set_ty(ity2):
                fty2 = keyed_elem_ty(m.imports, ity2)
            elif ty_is_list_ty(ity2) == 1 and m.semantic.types.list_element(ity2) == "unknown":
                fty2 = "unknown"
            elif generator_elem_ty(ity2) != "":
                # Generator iteration yields Y from generator[Y].
                fty2 = generator_elem_ty(ity2)
            elif ty_is_range_ty(ity2):
                fty2 = IR_INT
            elif ity2 == "unknown":
                # Iterating an unknown source yields unknown elements.
                fty2 = "unknown"
            elif ity2 == "collections.deque":
                fty2 = IR_INT  # Materialize deque as list[int] before iterating.
            else:
                eci3: int = enum_cls_of_ty(m.imports, ity2)
                if eci3 >= 0:
                    fty2 = m.imports.registry.items[eci3].name
                else:
                    eci3m: int = pymodcls_enum_of_class_ty(m.imports, ity2)
                    if eci3m >= 0:
                        fty2 = m.imports.layouts[eci3m].ty
                    else:
                        unsup("for iterable type " + ity2)
        for_target_infer(m, env, tg2, fty2)
        infer_stmts(m, env, grp(st, "body:"))
        og2: list[Node] = maybe_grp(st, "orelse:")
        if og2:
            infer_stmts(m, env, og2)
    elif k == "FUNCDEF":
        # Nested def slot type comes from the precomputed signature table.
        env.set(head_args(st.head), nested_def_fty(m, st))
    elif k == "TRY":
        infer_stmts(m, env, grp(st, "body:"))
        gi: int = 0
        ec: int = 0
        while gi < len(st.groups):
            lab: str = st.groups[gi].label
            if lab.startswith("except "):
                # Keep handler binding type in env so e.args/e.__cause__ type in handler body.
                hn: str = strip_sp_l(lab[7:len(lab) - 1])
                hty: Node = Node()
                if ec < len(st.exc_types):
                    hty = st.exc_types[ec]
                ec += 1
                if hn != "":
                    bty: str = exc_handler_bind_ty(m.imports, hty)
                    vi_h: int = env.find(hn)
                    if vi_h >= 0:
                        saved_h: str = env.tys[vi_h]
                        env.set(hn, bty)
                        infer_stmts(m, env, st.groups[gi].kids)
                        env.set(hn, saved_h)
                    else:
                        env.set(hn, bty)
                        infer_stmts(m, env, st.groups[gi].kids)
                        vix: int = env.find(hn)
                        if vix >= 0:
                            env.drop_at(vix)
                else:
                    infer_stmts(m, env, st.groups[gi].kids)
            elif lab == "finally:":
                infer_stmts(m, env, st.groups[gi].kids)
            gi += 1
        infer_stmts(m, env, st.elsebody)
    elif k == "WITH":
        # Infer with ... as target before body (matches hoist order).
        if len(st.labels) != 0 and len(st.labels) != len(st.kids):
            unsup("with: mixed/tuple as targets")
        gi = 0
        while gi < len(st.kids):
            tgl: str = with_item_target(st, gi)
            if tgl != "":
                et_w: str = ""
                if st.head == "With async":
                    et_w = awith_info(m, env, st.kids[gi])[2]
                else:
                    et_w = with_enter_ret_ty(m, env, st.kids[gi])
                if env.find(tgl) < 0:
                    env.set(tgl, et_w)
            gi += 1
        infer_stmts(m, env, grp(st, ""))
    elif k == "MATCH":
        gi = 0
        while gi < len(st.groups):
            infer_stmts(m, env, st.groups[gi].kids)
            gi += 1

def infer_stmts(m: IrMod, env: Env, stmts: list[Node]) -> None:
    i: int = 0
    while i < len(stmts):
        infer_stmt(m, env, stmts[i])
        i += 1

def assign_target_ty(m: IrMod, env: Env, tg: Node) -> str:
    # Static type of an assignment target (empty string if unknown).
    if is_name_expr(tg):
        nm: str = head_args(tg.head)
        vi: int = env.find(nm)
        if vi >= 0:
            return env.tys[vi]
        gi: int = gfind(m, nm)
        if gi >= 0:
            return m.globals_t[gi]
        return ""
    if is_attribute_expr(tg):
        attr: str = tg.head[11:len(tg.head) - 1]
        mod_t: str = pymod_node_module(m.imports, tg.kids[0])
        if mod_t != "":
            ci_t: int = pymod_const_idx(m.imports, mod_t, attr)
            if ci_t >= 0:
                return m.imports.constants[ci_t].ty
            return ""
        # Class-name receiver write (C.x = v); class names are not values.
        rcn: Node = tg.kids[0]
        if is_name_expr(rcn):
            ccn: str = head_args(rcn.head)
            ccin: int = cls_find(m.imports, ccn)
            if ccin >= 0:
                if cls_cattr_owner(m.imports, m.imports.registry.items[ccin], attr) >= 0:
                    return cls_cattr_ty(m.imports, m.imports.registry.items[ccin], attr)
                return ""
        bty: str = expr_type(m, env, tg.kids[0])
        # Class-object receiver write (cls.attr = v in @classmethod).
        if bty.startswith("type["):
            cct: int = cls_find(m.imports, bty[5:len(bty) - 1])
            if cct >= 0 and cls_cattr_owner(m.imports, m.imports.registry.items[cct], attr) >= 0:
                return cls_cattr_ty(m.imports, m.imports.registry.items[cct], attr)
            return ""
        ci: int = cls_find(m.imports, bty)
        if ci < 0:
            return ""
        fi: int = cls_field_find(m.imports.registry.items[ci], attr)
        if fi < 0:
            return ""
        return m.imports.registry.items[ci].field_tys[fi]
    if tg.kind == "BIN" and tg.head == "Subscript":
        if len(tg.kids) == 2 and is_slice_node(tg.kids[1]):
            return ""
        bt: str = expr_type(m, env, tg.kids[0])
        if m.semantic.types.dict_key(bt) != "":
            return m.semantic.types.dict_value(bt)
        return container_elem_ty(m.imports, bt)
    return ""

def gen_cls_setitem(m: IrMod, f: IrFn, env: Env, tg: Node, v: int, vty: str,
                    bt: str, lk: int) -> None:
    # Order: rhs (already evaluated), base, key. Coerce args to declared param
    # types. lk=0 uses own methods, lk=1 uses inherited flattened table (lk_*).
    ci: Cls = Cls(-1, "")
    if lk == 1:
        ci = m.imports.registry.items[cls_find(m.imports, bt)]
    basec: int = eval_before_effect(m, f, env, tg.kids[0], tg.kids[1])
    if is_slice_node(tg.kids[1]):
        ktc: str = "slice"
        idxc: int = gen_slice_value(m, f, env, tg.kids[1])
    else:
        ktc = expr_type(m, env, tg.kids[1])
        idxc = gen_expr(m, f, env, tg.kids[1])
    if lk == 1:
        kpc: str = lk_param_ty(ci, "__setitem__", 0)
        if kpc != "":
            idxc = coerce(m, f, idxc, ktc, kpc)
        vpc: str = lk_param_ty(ci, "__setitem__", 1)
        if vpc != "":
            v = coerce(m, f, v, vty, vpc)
        rtc: str = lk_ret_of(ci, "__setitem__")
        rvc: int = e_vcall(m, f, lk_slot_of(ci, "__setitem__"), rtc,
                          [basec, idxc, v])
        push_call_ret(m, f, rvc, rtc)
        return
    kpc = iter_m_param_ty(m.imports, bt, "__setitem__", 0)
    if kpc != "":
        idxc = coerce(m, f, idxc, ktc, kpc)
    vpc = iter_m_param_ty(m.imports, bt, "__setitem__", 1)
    if vpc != "":
        v = coerce(m, f, v, vty, vpc)
    rtc = iter_m_ret(m.imports, bt, "__setitem__")
    rvc = e_vcall(m, f, iter_m_slot(m.imports, bt, "__setitem__"), rtc, [basec, idxc, v])
    push_call_ret(m, f, rvc, rtc)

def gen_assign_subscript(m: IrMod, f: IrFn, env: Env, tg: Node, v: int, vty: str) -> None:
    if len(tg.kids) == 2 and mod_is_environ_ref(m.imports, tg.kids[0]) and not is_slice_node(tg.kids[1]):
        # os.environ[k] = v: rhs is already evaluated and pinned by caller if base
        # may reenter. Evaluate key once and write directly to process env without
        # allocating a temporary snapshot dict.
        kty0: str = expr_type(m, env, tg.kids[1])
        kv0: int = gen_expr(m, f, env, tg.kids[1])
        kv0 = coerce(m, f, kv0, kty0, IR_STR)
        vv0: int = coerce(m, f, v, vty, IR_STR)
        e_call_rt_void(m, f, "pa_os_environ_set", [kv0, vv0])
        return
    base_ty: str = expr_type(m, env, tg.kids[0])
    if base_ty in ("buffer[float]", "buffer[f32]", "buffer[int]", "buffer[i32]"):
        gen_buffer_store(m, f, env, tg, base_ty, v, vty)
        return
    ptr_elem_ty: str = ty_ptr_inner(base_ty)
    if ptr_elem_ty != "":
        # C pointer store p[i] = v: rhs already evaluated; null-check only Optional pointers.
        base_p: int = eval_before_effect(m, f, env, tg.kids[0], tg.kids[1])
        if ty_opt_inner(base_ty) != "":
            base_p = ptr_none_guard(m, f, base_p)
        itp: str = expr_type(m, env, tg.kids[1])
        idx_p: int = gen_expr(m, f, env, tg.kids[1])
        idx_p = coerce(m, f, idx_p, itp, IR_INT)
        psi: int = struct_find(m.semantic.c_imports, ptr_elem_ty)
        if psi >= 0:
            if struct_base_ty(m.semantic.c_imports, vty) != ptr_elem_ty:
                unsup("ptr[struct] store expects " + ptr_elem_ty)
            layout_p: CLayout = m.semantic.c_imports.layouts[psi]
            off_p: int = idx_p
            if layout_p.size != 1:
                off_p = e_bin_ty(m, f, "mul", IR_INT, idx_p, e_const_int(m, f, layout_p.size))
            dst_p: int = e_bin_ty(m, f, "add", IR_INT, base_p, off_p)
            struct_copy_into(m, f, dst_p, v, layout_p)
            return
        v = coerce(m, f, v, vty, ptr_elem_ty)
        ptr_elem_store(m, f, base_p, idx_p, v, ptr_elem_ty)
        return
    if ty_is_cls(m.imports, base_ty) or pymodcls_is_ty(m.imports, base_ty):
        # Instance __setitem__ (including slice assignment). Own methods take
        # priority; inherited ones use the lk_* flattened table and coerce to the
        # declaring class's parameter types.
        if iter_m_total(m.imports, base_ty, "__setitem__", 2):
            gen_cls_setitem(m, f, env, tg, v, vty, base_ty, 0)
            return
        lci: int = cls_find(m.imports, base_ty)
        if lci >= 0 and lk_dunder_total(m.imports.registry.items[lci], "__setitem__", 2):
            gen_cls_setitem(m, f, env, tg, v, vty, base_ty, 1)
            return
        unsup("subscript base type (assignment) " + base_ty)
    if len(tg.kids) == 2 and is_slice_node(tg.kids[1]):
        # Slice assignment allows list, tuple, and unknown targets.
        # Str RHS is converted via pa_str_to_list first.
        if (ty_is_list_ty(base_ty) == 0 and ty_is_tuple_ty(base_ty) == 0 and
                base_ty != "unknown"):
            unsup("slice assign base " + base_ty)
        if (ty_is_list_ty(vty) == 0 and ty_is_tuple_ty(vty) == 0 and
                vty != IR_STR and vty != "unknown"):
            unsup("cannot assign " + vty + " to a slice")
        obj0: int = eval_before_effect(m, f, env, tg.kids[0], tg.kids[1])
        sl0: Node = tg.kids[1]
        st1: int = slice_bound(m, f, env, sl0, "lower:")
        en1: int = slice_bound(m, f, env, sl0, "upper:")
        sp1: int = slice_bound(m, f, env, sl0, "step:")
        src0: int = prepare_list_bulk_write(m, f, env, tg.kids[0], base_ty, vty, v)
        if vty == IR_STR:
            src0 = e_call_rt(m, f, "pa_str_to_list", "list[str]", [v])
            rc_temp_push(m, f, src0)
        e_call_rt_void(m, f, "pa_list_slice_assign",
                       [obj0, st1, en1, sp1, src0])
        return
    if m.semantic.types.dict_key(base_ty) != "":
        # Evaluate base then key; retain heap key and value before pa_dict_set.
        key_ty: str = m.semantic.types.dict_key(base_ty)
        value_ty: str = m.semantic.types.dict_value(base_ty)
        dict_base: int = eval_before_effect(m, f, env, tg.kids[0], tg.kids[1])
        kt0: str = expr_type(m, env, tg.kids[1])
        # Explicitly annotated dicts enforce key/value types; unannotated dicts widen.
        dict_open: bool = is_name_expr(tg.kids[0]) and not name_declared_ann(m, f, env, head_args(tg.kids[0].head))
        if not dict_open:
            if key_ty != "unknown":
                decl_cross_guard(kt0, key_ty, "subscript key")
            if value_ty != "unknown" and vty != IR_NONE:
                decl_cross_guard(vty, value_ty, "subscript value")
        key: int = gen_expr(m, f, env, tg.kids[1])
        key = coerce_receiver(m, f, key, kt0, key_ty)
        v = coerce_receiver(m, f, v, vty, value_ty)
        # Dict store transfers fresh temp ownership to the container; otherwise
        # retain by vreg static type (heap rc_inc, unknown rc_inc_unknown, scalar no-op).
        if take_owned_fresh(m, f, key, key_ty, dict_vty(f, key)) == 0:
            retain_dict_elem(m, f, key, key_ty)
        if take_owned_fresh(m, f, v, value_ty, dict_vty(f, v)) == 0:
            retain_dict_elem(m, f, v, value_ty)
        e_call_rt_void(m, f, "pa_dict_set", [dict_base, key, v])
        return
    if base_ty == "unknown":
        # Unknown-receiver subscript store uses pa_any_setindex; box float values
        # and hand one reference to the container.
        base_u: int = eval_before_effect(m, f, env, tg.kids[0], tg.kids[1])
        ktu: str = expr_type(m, env, tg.kids[1])
        if ktu == "big":
            unsup("big integer key on unknown subscript assignment")
        idx_u: int = gen_expr(m, f, env, tg.kids[1])
        # pa_dict_set takes one owned key reference; retain fresh heap keys.
        if take_owned_fresh(m, f, idx_u, ktu, dict_vty(f, idx_u)) == 0:
            if ktu == "unknown":
                rc_inc_unknown(m, f, idx_u)
            elif is_heap(m.imports, ktu) == 1:
                rc_inc(m, f, idx_u)
        idx_u = coerce(m, f, idx_u, ktu, IR_INT)
        if vty == IR_FLOAT:
            v = e_call_rt(m, f, "pa_any_from_f64", "unknown", [v])
            rc_temp_push_unknown(m, f, v)
            vty = "unknown"
        if take_owned_fresh(m, f, v, "unknown", vty) == 0:
            if vty == "unknown":
                rc_inc_unknown(m, f, v)
            elif is_heap(m.imports, vty) == 1:
                rc_inc(m, f, v)
        e_call_rt_void(m, f, "pa_any_setindex", [base_u, idx_u, v])
        return
    gen_assign_sequence(m, f, env, tg, v, vty, base_ty)

def gen_assign_sequence(m: IrMod, f: IrFn, env: Env, tg: Node, v: int, vty: str, base_ty: str) -> None:
    elem_ty: str = container_elem_ty_unk(m.imports, base_ty)
    if elem_ty == "":
        unsup("subscript base type (assignment) " + base_ty)
    lk0: int = seq_list_kind(m.imports, base_ty)
    if lk0 < 0:
        unsup("subscript base type (assignment) " + base_ty)
    # Subscript store evaluation order: rhs (caller), base, index.
    base: int = eval_before_effect(m, f, env, tg.kids[0], tg.kids[1])
    ity_w: str = expr_type(m, env, tg.kids[1])
    idx: int = gen_expr(m, f, env, tg.kids[1])
    idx = coerce_index_i64(m, f, idx, ity_w)
    stored_ty: str = vty
    if elem_ty == "unknown" and vty == IR_FLOAT:
        # Box float when storing into an unknown element domain.
        v = e_call_rt(m, f, "pa_any_from_f64", "unknown", [v])
        rc_temp_push_unknown(m, f, v)
        fresh_add(f, v)
        stored_ty = "unknown"
    else:
        # Explicitly annotated lists enforce element type; unannotated lists widen.
        if elem_ty != "unknown" and vty != IR_NONE:
            if not (is_name_expr(tg.kids[0]) and not name_declared_ann(m, f, env, head_args(tg.kids[0].head))):
                check_dynamic_list_alias(vty, elem_ty)
                decl_cross_guard(vty, elem_ty, "subscript element")
        v = coerce_receiver(m, f, v, vty, elem_ty)
        if m.policy.dynamic_values and vty == "unknown" and (elem_ty == IR_INT or elem_ty == IR_BOOL):
            stored_ty = elem_ty
        if vty == IR_INT and elem_ty == IR_FLOAT:
            stored_ty = IR_FLOAT
    owned0: int = take_owned_fresh(m, f, v, elem_ty, stored_ty)
    store_list_elem_pa(m, f, base, base_ty, v, stored_ty, owned0)
    e_index_set(m, f, base, idx, v)

def gen_assign_attr(m: IrMod, f: IrFn, env: Env, tg: Node, v: int, vty: str) -> None:
    attr: str = tg.head[11:len(tg.head) - 1]
    # Write back to a pure Python module global via extern store.
    mod_w: str = pymod_node_module(m.imports, tg.kids[0])
    if mod_w != "":
        ci_w: int = pymod_const_idx(m.imports, mod_w, attr)
        if ci_w < 0:
            unsup("import " + mod_w + " member " + attr + " assignment (module member table not modeled)")
        ty_w: str = m.imports.constants[ci_w].ty
        v = coerce(m, f, v, vty, ty_w)
        pymod_access(m, f, tg.kids[0], mod_w, attr, ty_w, v)
        return
    receiver: Node = tg.kids[0]
    if receiver.kind == "LEAF" and receiver.head.startswith("Name("):
        class_name: str = head_args(receiver.head)
        class_idx: int = cls_find(m.imports, class_name)
        if class_idx >= 0:
            cls_cattr_store(m, f, m.imports.registry.items[class_idx], attr, v, vty)
            return
    if m.semantic.c_imports.aliases and receiver.kind == "LEAF" and receiver.head.startswith("Name("):
        cvi: int = cabi_member(m, tg, env, 0)
        if cvi >= 0 and m.semantic.c_imports.rows[cvi].signature == "#V":
            cabi_store_extern(m, f, m.semantic.c_imports.rows[cvi].value, v)
            return
    bt: str = expr_type(m, env, tg.kids[0])
    # cls.attr = v dispatches by runtime class object identity (or static COW
    # storage when no subclass overrides it).
    if bt.startswith("type["):
        type_idx: int = cls_find(m.imports, bt[5:len(bt) - 1])
        if type_idx >= 0 and cls_cattr_owner(m.imports, m.imports.registry.items[type_idx], attr) >= 0:
            class_value: int = gen_expr(m, f, env, tg.kids[0])
            cls_cattr_store_dyn_cls(m, f, m.imports.registry.items[type_idx], attr, v, vty, class_value)
            return
    # struct/ptr[struct] field store: value already evaluated, base next.
    sbw: str = struct_base_ty(m.semantic.c_imports, bt)
    if sbw != "":
        write_field: CField = struct_field(m.semantic.c_imports, sbw, attr)
        base_w: int = gen_expr(m, f, env, tg.kids[0])
        if write_field.kind.startswith("T"):
            wsi: int = struct_find(m.semantic.c_imports, write_field.kind[1:])
            if wsi < 0 or struct_base_ty(m.semantic.c_imports, vty) != write_field.kind[1:]:
                unsup("struct field '" + attr + "' expects " + write_field.ty)
            dfw: int = builder_def(m, f, write_field.ty, rec_field("field.addr", base_w, write_field.offset, -1))
            struct_copy_into(m, f, dfw, v, m.semantic.c_imports.layouts[wsi])
            return
        if write_field.kind == "b":
            v = ptr_unwrap_none(m, f, v, vty)
        else:
            v = coerce(m, f, v, vty, write_field.ty)
        e_struct_field_set(m, f, base_w, write_field.offset, write_field.size, v, write_field.kind)
        return
    ci: int = cls_find(m.imports, ty_opt_strip(bt))
    if ci < 0:
        pci: int = pymodcls_by_ty(m.imports, ty_opt_strip(bt))
        if pci >= 0:
            if pymodcls_field_ty(m.imports, pci, attr) == "" and m.imports.layouts[pci].dynamic == 1:
                # Dynamic-attr class: missing static field falls back to runtime dict (AttrSet).
                pymodcls_dyn_set(m, f, env, tg, v, vty, attr)
                return
            pymodcls_field_set(m, f, env, tg, v, vty, pci, attr)
            return
        if ty_union_domain(bt) == 1:
            gen_dynattr_unknown_store(m, f, env, tg, v, vty, attr)
            return
        unsup("attribute assignment base " + bt)
    field_idx: int = cls_field_find(m.imports.registry.items[ci], attr)
    if field_idx < 0:
        if prop_setter_idx(m.imports.registry.items[ci], attr) >= 0:
            call_prop_setter(m, f, env, tg.kids[0], v, vty, m.imports.registry.items[ci], attr)
            return
        gen_attr_dyn_store(m, f, env, tg, v, vty, ci, attr)
        return
    # Field store evaluation order: value (caller), base.
    fty: str = m.imports.registry.items[ci].field_tys[field_idx]
    if bad_elem_ty(m.imports, vty, fty) == 1:
        promoted_f: int = promote_container_pa(m, f, v, vty, fty)
        if promoted_f < 0:
            promoted_f = promote_container(m, f, v, vty, fty)
        if promoted_f < 0:
            unsup("field element conversion not supported: " + vty + " -> " + fty)
        v = promoted_f
    base: int = gen_expr(m, f, env, tg.kids[0])
    layout: Cls = m.imports.registry.items[ci]
    kind: str = "implicit field " if attr in layout.imp_names else "field "
    v = coerce_declared(m, f, v, vty, fty, cls_field_annotated(m.imports, ci, attr),
                        1, kind + layout.name + "." + attr)
    store_field(m, f, fty, base, 8 * (1 + field_idx), v, vty)

def gen_assign_local(m: IrMod, f: IrFn, env: Env, nm: str, s: int, v: int, vty: str) -> None:
    slot_ty: str = f.slot_ty[s]
    dyn_assign_check(m, f, v, vty, slot_ty)
    # Rebuild container element-by-element across numeric domains (e.g. int->big).
    if bad_elem_ty(m.imports, vty, slot_ty) == 1:
        promoted: int = promote_container_pa(m, f, v, vty, slot_ty)
        if promoted < 0:
            promoted = promote_container(m, f, v, vty, slot_ty)
        if promoted < 0:
            unsup("variable element conversion not supported: " + vty + " -> " + slot_ty)
        v = promoted
    ann_ok: int = 1 if name_declared_ann(m, f, env, nm) else 0
    if ann_ok == 1 and (slot_ty == "unknown" or slot_ty == "") and vty != IR_NONE:
        vi: int = env.find(nm)
        if vi >= 0:
            declared_value_guard(m, vty, env.tys[vi], "variable '" + nm + "'")
    v = coerce_declared(m, f, v, vty, slot_ty, 1 if env_ann_has(env, nm) else 0, ann_ok)
    # Coercion can change domain (unbox/box); track slot fallback and RC using
    # the resulting vreg's actual static type, not the declared/AST type.
    vt_after: str = fn_vty(f, v)
    if vt_after != "":
        vty = vt_after
    # Storing an unknown or heap value into a specialized non-heap slot reverts
    # the slot to unknown (slot_unknown). All subsequent stores and releases
    # then use registry-based retain/dec.
    if slot_ty != "unknown" and is_heap(m.imports, slot_ty) == 0 and \
            (vty == "unknown" or vty == "" or is_heap(m.imports, vty) == 1):
        f.slot_ty[s] = "unknown"
        slot_ty = "unknown"
        f.ownership.mark_dynamic(s)
    # Keep unknown slots in dynamic representation; never promote them to scalar
    # at a store site or divergent branches will mix boxed and unboxed values.
    upgraded: bool = False
    if slot_ty == "unknown":
        # Unknown slot store also marks slot_unknown.
        f.ownership.mark_dynamic(s)
        # Unknown slot holds one owned ref (take fresh heap, retain unknown/heap,
        # scalar no-op) and releases the previous value via registry dec.
        moved: bool = False
        if fresh_take(f, v) == 1:
            rc_temp_take(m, f, v)
            f.rc_pushes -= 1
            moved = True
        if not moved:
            if vty == "unknown" or vty == "":
                rc_inc_unknown(m, f, v)
            elif is_heap(m.imports, vty) == 1:
                rc_inc(m, f, v)
        old_unknown: int = e_load_slot(m, f, s, slot_ty)
        e_store_slot(m, f, s, v)
        rc_dec_unknown(m, f, old_unknown)
        # Slot owns a ref only when value was moved or came from heap/unknown.
        if moved or vty == "unknown" or vty == "" or is_heap(m.imports, vty) == 1:
            f.ownership.acquire(s)
        return
    if is_heap(m.imports, slot_ty):
        # Heap local slot takes fresh values or retains borrowed ones; dec old value.
        if fresh_take(f, v) == 1:
            rc_temp_take(m, f, v)
            f.rc_pushes -= 1
        elif vty == "unknown" or vty == "":
            rc_inc_unknown(m, f, v)   # unknown source retain
        else:
            rc_inc(m, f, v)
        if vty == "" or is_heap(m.imports, vty) == 0:
            f.ownership.mark_dynamic(s)   # non-heap source
        old_heap: int = e_load_slot(m, f, s, slot_ty)
        e_store_slot(m, f, s, v)
        # Optional exception slot uses registry dec because it may hold scalar 0/None.
        if slot_ty == IR_EXC_OPT or f.ownership.dynamic[s] == 1:
            rc_dec_unknown(m, f, old_heap)
        else:
            rc_dec(m, f, old_heap)
        return
    if upgraded and f.ownership.acquired[s] == 1:
        old_owned: int = e_load_slot(m, f, s, slot_ty)
        rc_dec_unknown(m, f, old_owned)
    e_store_slot(m, f, s, v)

def gen_assign_global(m: IrMod, f: IrFn, env: Env, nm: str, v: int, vty: str) -> None:
    gi: int = gfind(m, nm)
    if gi < 0:
        unsup("assignment to unknown global " + nm)
    dyn_assign_check(m, f, v, vty, m.globals_t[gi])
    # Rebuild container globals element-by-element across numeric domains.
    if bad_elem_ty(m.imports, vty, m.globals_t[gi]) == 1:
        promoted: int = promote_container_pa(m, f, v, vty, m.globals_t[gi])
        if promoted < 0:
            promoted = promote_container(m, f, v, vty, m.globals_t[gi])
        if promoted < 0:
            unsup("global element conversion not supported: " + vty + " -> " + m.globals_t[gi])
        v = promoted
    if env_ann_has(env, nm) or nm in m.annotated_globals:
        if nm in m.annotated_globals:
            gdecl_ty: str = m.globals_t[gi]
            if gdecl_ty == "unknown" or gdecl_ty == "":
                vi: int = env.find(nm)
                if vi >= 0:
                    gdecl_ty = env.tys[vi]
            if not (m.globals_t[gi] == "unknown" and vty == IR_NONE):
                check_dynamic_list_alias(vty, gdecl_ty)
                declared_value_guard(m, vty, gdecl_ty, "global '" + nm + "'")
        v = coerce_receiver(m, f, v, vty, m.globals_t[gi])
    else:
        v = coerce(m, f, v, vty, m.globals_t[gi])
    # Union-typed globals are stored and released using the unknown path.
    if m.globals_t[gi] == "unknown" or ty_union_domain(m.globals_t[gi]) == 1:
        # Retain decision uses the post-coercion vreg static type (not AST type),
        # since boxing/promotion may have changed it.
        store_global_src(m, f, gi, v, fn_vty(f, v))
    else:
        store_global(m, f, gi, v)

def check_decl_list_call(m: IrMod, f: IrFn, env: Env, call: Node) -> None:
    # Static element check for annotated list.append(x); preserves eval order.
    if call.kind != "CALL":
        return
    fks: list[Node] = maybe_grp(call, "func:")
    if len(fks) != 1:
        return
    fn0: Node = fks[0]
    if not is_attribute_expr(fn0) or len(fn0.kids) != 1:
        return
    if fn0.head[11:len(fn0.head) - 1] != "append" or call_has_keywords(call) == 1:
        return
    args: list[Node] = maybe_grp(call, "args:")
    if len(args) != 1:
        return
    recv: Node = fn0.kids[0]
    nm: str = ""
    declared: bool = False
    if is_name_expr(recv):
        nm = head_args(recv.head)
        declared = name_declared_ann(m, f, env, nm)
    elif is_attribute_expr(recv) and len(recv.kids) == 1:
        # Static element check for annotated field.append(x).
        attr: str = recv.head[11:len(recv.head) - 1]
        bt0: str = expr_type(m, env, recv.kids[0])
        ci: int = cls_find(m.imports, ty_opt_strip(bt0))
        if ci >= 0 and cls_field_find(m.imports.registry.items[ci], attr) >= 0:
            declared = cls_field_annotated(m.imports, ci, attr) == 1
            nm = attr
    if not declared:
        return
    bty: str = ty_opt_strip(expr_type(m, env, recv))
    if ty_is_list_ty(bty) != 1:
        return
    et: str = m.semantic.types.list_element(bty)
    if et == "" or et == "unknown":
        return
    aty: str = expr_type(m, env, args[0])
    if aty != IR_NONE:
        decl_cross_guard(aty, et, "list.append of '" + nm + "'")


def gen_assign_to(m: IrMod, f: IrFn, env: Env, tg: Node, v: int, vty: str) -> None:
    if tg.kind == "BIN":
        if may_reenter(tg.kids[0]) or (tg.head == "Subscript" and may_reenter(tg.kids[1])):
            pin_borrow(m, f, v)
        if tg.head == "Subscript":
            gen_assign_subscript(m, f, env, tg, v, vty)
            return
        if tg.head.startswith("Attribute(."):
            gen_assign_attr(m, f, env, tg, v, vty)
            return
    if tg.kind == "SEQ" and tg.head == "Tuple":
        gen_tuple_unpack(m, f, env, tg, v, vty)
        return
    if tg.kind != "LEAF" or not tg.head.startswith("Name("):
        unsup("assignment target")
    nm: str = head_args(tg.head)
    if capture_assign(m, f, nm, v, vty):
        return
    s: int = fn_slot_find(f, nm)
    if s >= 0:
        gen_assign_local(m, f, env, nm, s, v, vty)
    else:
        gen_assign_global(m, f, env, nm, v, vty)
