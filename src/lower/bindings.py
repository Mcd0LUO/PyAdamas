# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# Explicit annotations fix loop target types; unannotated targets may be refined by usage evidence.
def env_ann_add(env: Env, name: str) -> None:
    if name not in env.ann:
        env.ann.append(name)


def env_ann_has(env: Env, name: str) -> bool:
    return name in env.ann


def ann_scan_locals(stmts: list[Node], env: Env) -> None:
    for stmt in stmts:
        if stmt.kind == "LABELED" and stmt.head == "AnnAssign":
            targets: list[Node] = maybe_grp(stmt, "target:")
            if len(targets) != 1:
                continue
            target: Node = targets[0]
            if target.kind != "LEAF" or not target.head.startswith("Name("):
                continue
            env_ann_add(env, head_args(target.head))
            continue

        # Do not cross into nested functions/classes; try else is stored separately in elsebody.
        if stmt.kind not in ("IF", "WHILE", "FOR", "TRY", "WITH", "MATCH"):
            continue
        for group in stmt.groups:
            label: str = group.label
            if label in ("", "body:", "orelse:", "finally:") or label.startswith("except "):
                ann_scan_locals(group.kids, env)
        if stmt.kind == "TRY":
            ann_scan_locals(stmt.elsebody, env)


def for_target_ok(tg: Node) -> bool:
    # Loop target narrowing covers only names and recursive tuple unpacking.
    if tg.kind == "SEQ" and tg.head == "Tuple":
        for child in tg.kids:
            if not for_target_ok(child):
                return False
        return True
    return tg.kind == "LEAF" and tg.head.startswith("Name(")


def for_target_ty(m: IrMod, f: IrFn, env: Env, tg: Node) -> str:
    # Declared type of a loop target (unknown = unannotated). A tuple unpack target gets
    # tuple[...] of element types; missing element types default to unknown.
    if tg.kind == "SEQ" and tg.head == "Tuple":
        ts: str = "tuple["
        i: int = 0
        while i < len(tg.kids):
            t: str = for_target_ty(m, f, env, tg.kids[i])
            if t == "":
                t = "unknown"
            if i > 0:
                ts += ", "
            ts += t
            i += 1
        return ts + "]"
    if not is_name_expr(tg):
        return ""
    nm: str = head_args(tg.head)
    sl: int = fn_slot_find(f, nm)
    if sl >= 0:
        return f.slot_ty[sl]
    gi: int = gfind(m, nm)
    if gi >= 0:
        return m.globals_t[gi]
    vi: int = env.find(nm)
    if vi >= 0:
        return env.tys[vi]
    return ""


def for_unpack_elem_ty(imports_ctx: PyImportContext, ty: str) -> str:
    # Narrow iter_elem subset: per-element source type for tuple unpack targets. "" = not unpackable.
    if ty == "unknown" or ty == "" or ty == IR_NONE:
        return "unknown"
    if ty_is_cls(imports_ctx, ty) or pymodcls_is_ty(imports_ctx, ty):
        return "unknown"
    if ty == IR_STR:
        return IR_STR
    if ty == "bytes":
        return IR_INT
    if ty_is_list_ty(ty) == 1:
        e: str = container_elem_ty(imports_ctx, ty)
        if e == "":
            e = imports_ctx.semantic.types.list_element(ty)
        if e == "":
            e = "unknown"
        return e
    if ty_is_dict_ty(ty):
        return imports_ctx.semantic.types.dict_key(ty)
    if ty_is_range_ty(ty):
        return IR_INT
    g: str = generator_elem_ty(ty)
    if g != "":
        return g
    if len(ty) > 4 and ty.startswith("set["):
        return ty[4:len(ty) - 1]
    return ""


def for_target_infer(m: IrMod, env: Env, tg: Node, ty: str) -> None:
    # Inference-phase for target typing: ty = iteration element type; tuple targets go
    # element-wise. Inference runs before slot allocation (no IrFn; locals/globals come
    # from hoist scanning), so it always writes env.
    if tg.kind == "SEQ" and tg.head == "Tuple":
        k: int = len(tg.kids)
        if ty_is_tuple_ty(ty) == 1:
            ets: list[str] = m.semantic.types.tuple_elements(ty)
            variadic: bool = False
            if len(ets) > 0 and ets[len(ets) - 1] == "...":
                variadic = True
            if variadic:
                i0: int = 0
                while i0 < k:
                    for_target_infer(m, env, tg.kids[i0], ets[0])
                    i0 += 1
                return
            if len(ets) != k:
                i1: int = 0
                while i1 < k:
                    for_target_infer(m, env, tg.kids[i1], "unknown")
                    i1 += 1
                return
            i2: int = 0
            while i2 < k:
                for_target_infer(m, env, tg.kids[i2], ets[i2])
                i2 += 1
            return
        e: str = for_unpack_elem_ty(m.imports, ty)
        if e == "":
            unsup("for target unpack over " + ty)
        i3: int = 0
        while i3 < k:
            for_target_infer(m, env, tg.kids[i3], e)
            i3 += 1
        return
    if is_name_expr(tg):
        nmf: str = head_args(tg.head)
        if env_ann_has(env, nmf) and env.find(nmf) >= 0:
            # Explicitly annotated declared types are not overwritten by for targets
            # (annotated assignment coerces; slot type unchanged; body checks declared type).
            return
        env.set(nmf, ty)
        return
    unsup("non-name for target")


def for_target_set_env(m: IrMod, f: IrFn, env: Env, tg: Node, ty: str,
                       local_only: int) -> None:
    # For target typing: ty = iteration element type; tuple targets go element-wise.
    # local_only=1 writes local slot names only (global loop variables are not written
    # back to env: the global static type does not follow the loop variable).
    if tg.kind == "SEQ" and tg.head == "Tuple":
        k: int = len(tg.kids)
        if ty_is_tuple_ty(ty) == 1:
            ets: list[str] = m.semantic.types.tuple_elements(ty)
            variadic: bool = False
            if len(ets) > 0 and ets[len(ets) - 1] == "...":
                variadic = True
            if variadic:
                i0: int = 0
                while i0 < k:
                    for_target_set_env(m, f, env, tg.kids[i0], ets[0], local_only)
                    i0 += 1
                return
            if len(ets) != k:
                i1: int = 0
                while i1 < k:
                    for_target_set_env(m, f, env, tg.kids[i1], "unknown", local_only)
                    i1 += 1
                return
            i2: int = 0
            while i2 < k:
                for_target_set_env(m, f, env, tg.kids[i2], ets[i2], local_only)
                i2 += 1
            return
        e: str = for_unpack_elem_ty(m.imports, ty)
        if e == "":
            unsup("for target unpack over " + ty)
        i3: int = 0
        while i3 < k:
            for_target_set_env(m, f, env, tg.kids[i3], e, local_only)
            i3 += 1
        return
    if is_name_expr(tg):
        nm: str = head_args(tg.head)
        if local_only == 1 and fn_slot_find(f, nm) < 0:
            return
        if env_ann_has(env, nm) and env.find(nm) >= 0:
            # Explicitly annotated target: body uses the declared type (store sites already coerce).
            return
        env.set(nm, ty)
        return
    unsup("non-name for target")


def for_target_infer_globals(m: IrMod, env: Env, tg: Node, ty: str) -> None:
    # Module-level for target global slot type inference: same shape as for_target_infer,
    # but registers only module-level globals (gfind; fixed on first binding).
    if tg.kind == "SEQ" and tg.head == "Tuple":
        k: int = len(tg.kids)
        if ty_is_tuple_ty(ty) == 1:
            ets: list[str] = m.semantic.types.tuple_elements(ty)
            variadic: bool = False
            if len(ets) > 0 and ets[len(ets) - 1] == "...":
                variadic = True
            if variadic:
                i0: int = 0
                while i0 < k:
                    for_target_infer_globals(m, env, tg.kids[i0], ets[0])
                    i0 += 1
                return
            if len(ets) != k:
                i1: int = 0
                while i1 < k:
                    for_target_infer_globals(m, env, tg.kids[i1], "unknown")
                    i1 += 1
                return
            i2: int = 0
            while i2 < k:
                for_target_infer_globals(m, env, tg.kids[i2], ets[i2])
                i2 += 1
            return
        e: str = for_unpack_elem_ty(m.imports, ty)
        if e == "":
            unsup("for target unpack over " + ty)
        i3: int = 0
        while i3 < k:
            for_target_infer_globals(m, env, tg.kids[i3], e)
            i3 += 1
        return
    if is_name_expr(tg):
        nm: str = head_args(tg.head)
        gi: int = gfind(m, nm)
        if gi >= 0:
            cur: str = m.globals_t[gi]
            if cur == "":
                m.globals_t[gi] = ty
                env.set(nm, ty)
                if ty == "unknown":
                    # Iteration source is still a hole (list[unknown]): record the hole for
                    # refine_stmts backfill after hole refinement; unknown from type conflicts
                    # is excluded.
                    m.loop_holes.add(nm)
            elif cur != ty:
                # Explicitly annotated global declared type is fixed.
                if nm in m.annotated_globals:
                    env.set(nm, cur)
                    return
                # Same-named loop target bound to different concrete types across iterations
                # degrades the slot to unknown (body still checks the current element type).
                if cur != "unknown" and ty != "unknown" and cur != IR_NONE and ty != IR_NONE:
                    m.globals_t[gi] = "unknown"
                    env.set(nm, "unknown")
        return
    unsup("non-name for target")

def del_target_name(m: IrMod, f: IrFn, nm: str) -> None:
    if not delete_cell(m, f, nm):
        clear_target_name(m, f, nm, 1)


def clear_target_name(m: IrMod, f: IrFn, nm: str, checked: int) -> None:
    # clear_slot for delete_target(Name): load old value -> store 0, then release the old
    # value by ownership criteria (unknown slots by owned, heap slots by slot_unknown use
    # registry dec; borrowed slots are not released).
    s: int = fn_slot_find(f, nm)
    if s >= 0:
        ty: str = f.slot_ty[s]
        old: int = 0
        if checked == 1:
            old = local_read(m, f, s, ty)
        else:
            old = e_load_slot(m, f, s, ty)
        z0: int = e_const_int(m, f, 0)
        local_clear(m, f, s, z0)
        # BoolOp borrowed slots hold no reference; do not release.
        if s in f.ownership.borrowed:
            return
        if ty == "unknown":
            # Unknown type: release only when owned, using registry dec.
            if s < len(f.ownership.acquired) and f.ownership.acquired[s] == 1:
                rc_dec_unknown(m, f, old)
            return
        if is_heap(m.imports, ty) == True:
            if s < len(f.ownership.dynamic) and f.ownership.dynamic[s] != 0:
                rc_dec_unknown(m, f, old)
            else:
                rc_dec(m, f, old)
        return
    gi: int = gfind(m, nm)
    if gi < 0:
        unsup("del of unknown name " + nm)
    gty: str = m.globals_t[gi]
    oldg: int = e_load_global(m, f, gi, gty)
    zg: int = e_const_int(m, f, 0)
    e_store_global_raw(m, f, gi, zg)
    # Unknown type or maybe_unknown global uses registry dec; IrMod does not model
    # maybe_unknown yet, so only the type is checked.
    if gty == "unknown":
        rc_dec_unknown(m, f, oldg)
    elif is_heap(m.imports, gty) == True:
        rc_dec(m, f, oldg)

def gen_delete(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # del targets: names (global/local slot), dict/index/slice; attribute deletion stays fail-closed.
    i: int = 0
    while i < len(n.kids):
        tg: Node = n.kids[i]
        if is_name_expr(tg):
            del_target_name(m, f, head_args(tg.head))
        elif tg.kind == "BIN" and tg.head == "Subscript":
            # delete_target(Subscript): evaluate the base; dict keys coerce then
            # pa_dict_remove; list slice uses pa_list_slice_del (omitted bounds INT64_MIN
            # sentinel); list index coerces to int then pa_list_del_index.
            bt: str = expr_type(m, env, tg.kids[0])
            if ty_is_dict_ty(bt):
                kty: str = m.semantic.types.dict_key(bt)
                obj: int = gen_expr(m, f, env, tg.kids[0])
                kt_s: str = expr_type(m, env, tg.kids[1])
                idx: int = gen_expr(m, f, env, tg.kids[1])
                idx = coerce(m, f, idx, kt_s, kty)
                z0: int = e_const_int(m, f, 0)
                e_call_rt_void(m, f, "pa_dict_remove", [obj, idx, z0])
            elif len(tg.kids) == 2 and is_slice_node(tg.kids[1]):
                if ty_is_list_ty(bt) == 0 and bt != "unknown":
                    unsup("del target")
                obj2: int = gen_expr(m, f, env, tg.kids[0])
                sl: Node = tg.kids[1]
                st0: int = slice_bound(m, f, env, sl, "lower:")
                en0: int = slice_bound(m, f, env, sl, "upper:")
                sp0: int = slice_bound(m, f, env, sl, "step:")
                e_call_rt_void(m, f, "pa_list_slice_del", [obj2, st0, en0, sp0])
            elif ty_is_list_ty(bt) != 0:
                obj3: int = gen_expr(m, f, env, tg.kids[0])
                it_s: str = expr_type(m, env, tg.kids[1])
                idx3: int = gen_expr(m, f, env, tg.kids[1])
                idx3 = coerce(m, f, idx3, it_s, IR_INT)
                e_call_rt_void(m, f, "pa_list_del_index", [obj3, idx3])
            else:
                unsup("del target")
        elif is_attribute_expr(tg):
            # Attribute deletion: property deleter emits vcall on the declaring class
            # @del: slot; plain fields store None (store_field retain/old-value release).
            attr_d: str = tg.head[11:len(tg.head) - 1]
            bt_d: str = ty_opt_strip(expr_type(m, env, tg.kids[0]))
            ci_d: int = cls_find(m.imports, bt_d)
            if ci_d < 0:
                unsup("del attribute on " + bt_d)
            dj: int = prop_deleter_idx(m.imports.registry.items[ci_d], attr_d)
            if dj >= 0:
                own_d: int = m.imports.registry.items[ci_d].prop_deleter_owners.get(attr_d, ci_d)
                ocl: Cls = m.imports.registry.items[own_d]
                recv_d: int = gen_expr(m, f, env, tg.kids[0])
                e_vcall(m, f, ocl.method_slots[dj], IR_NONE, [recv_d])
            else:
                fj: int = cls_field_find(m.imports.registry.items[ci_d], attr_d)
                if fj < 0:
                    unsup("del attribute ." + attr_d + " on " + bt_d)
                recv_f: int = gen_expr(m, f, env, tg.kids[0])
                nv_f: int = e_const_none(m, f)
                store_field(m, f, m.imports.registry.items[ci_d].field_tys[fj], recv_f,
                            8 * (1 + fj), nv_f, IR_NONE)
        elif tg.kind == "SEQ" and (tg.head == "Tuple" or tg.head == "List"):
            j: int = 0
            while j < len(tg.kids):
                kt: Node = tg.kids[j]
                if is_name_expr(kt):
                    del_target_name(m, f, head_args(kt.head))
                else:
                    unsup("del target")
                j += 1
        else:
            unsup("del target")
        i += 1
