# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# lower_stmt_z.py：作用域注解、循环目标绑定与删除。
# 顺序契约：lower_stmt.py → lower_stmt_z.py → lower_raise.py → lower_stmt2.py。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译。
# ── R43-SPLIT-HEADER 结束 ──
# 显式标注固定循环目标的类型，未标注目标可由使用证据细化。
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

        # 不跨入嵌套函数和类；try 的 else 单独保存在 elsebody。
        if stmt.kind not in ("IF", "WHILE", "FOR", "TRY", "WITH", "MATCH"):
            continue
        for group in stmt.groups:
            label: str = group.label
            if label in ("", "body:", "orelse:", "finally:") or label.startswith("except "):
                ann_scan_locals(group.kids, env)
        if stmt.kind == "TRY":
            ann_scan_locals(stmt.elsebody, env)


def for_target_ok(tg: Node) -> bool:
    # 循环目标的窄化只覆盖名字和递归元组解包。
    if tg.kind == "SEQ" and tg.head == "Tuple":
        for child in tg.kids:
            if not for_target_ok(child):
                return False
        return True
    return tg.kind == "LEAF" and tg.head.startswith("Name(")


def for_target_ty(m: IrMod, f: IrFn, env: Env, tg: Node) -> str:
    # 循环目标的声明类型（tc_.type_of(f.target)；unknown 表示无标注）。
    # 元组解包目标的类型 = 各元素类型组成的 tuple[...]（typecheck 的
    # TupleExpr 类型口径）；缺类型元素按 unknown 补。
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
    # iter_elem 的窄子集：元组解包目标的逐元素来源类型。"" = 不可解包。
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
    # infer 阶段的 for 目标类型写入（typecheck stmt_for 的 collect_target_types
    # + assign 窄子集）：ty = 本轮迭代元素类型；元组目标按 unpack_types 逐元素。
    # infer 在槽分配之前，没有 IrFn（局部/全局都由 hoist 扫描决定），一律写 env。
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
            # P0：显式标注的声明类型不被 for 目标覆盖（typecheck 的
            # 标注变量赋值走 coerce，槽类型不变；body 内按声明类型检查）。
            return
        env.set(nmf, ty)
        return
    unsup("non-name for target")


def for_target_set_env(m: IrMod, f: IrFn, env: Env, tg: Node, ty: str,
                       local_only: int) -> None:
    # for 目标的类型写入（typecheck stmt_for 的 collect_target_types +
    # assign 窄子集）：ty = 本轮迭代元素类型；元组目标按 unpack_types 逐元素。
    # local_only=1 时只写局部槽名（全局循环变量不回写 env：全局静态
    # 类型不随循环变量变）。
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
            # P0：显式标注目标：body 内按声明类型（store 点已按槽类型 coerce）。
            return
        env.set(nm, ty)
        return
    unsup("non-name for target")


def for_target_infer_globals(m: IrMod, env: Env, tg: Node, ty: str) -> None:
    # 模块级 for 目标的全局槽类型推断（hoist_globals + typecheck 的
    # collect_target_types 口径）：与 for_target_infer 同形，但只登记模块级
    # 全局（gfind；首次绑定才定型，与模块级其它绑定同口径）。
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
                    # P0：迭代源还是洞（list[unknown]）→ 记洞，供 refine_stmts
                    # 在洞细化后回填；类型冲突导致的 unknown 不在此列（不得回填）。
                    m.loop_holes.add(nm)
            elif cur != ty:
                # P0：显式标注的全局声明类型固定。
                if nm in m.annotated_globals:
                    env.set(nm, cur)
                    return
                # declare：同名循环目标跨轮绑定不同具体类型 → 槽退化
                # unknown（循环体仍按本轮元素类型检查）。
                if cur != "unknown" and ty != "unknown" and cur != IR_NONE and ty != IR_NONE:
                    m.globals_t[gi] = "unknown"
                    env.set(nm, "unknown")
        return
    unsup("non-name for target")

def del_target_name(m: IrMod, f: IrFn, nm: str) -> None:
    if not delete_cell(m, f, nm):
        clear_target_name(m, f, nm, 1)


def clear_target_name(m: IrMod, f: IrFn, nm: str, checked: int) -> None:
    # delete_target(Name) 的 clear_slot：先 load 旧值 → store 0，再按
    # 所有权判据释放旧值（外部审计批次：unknown 槽按 owned 判、堆槽按
    # slot_unknown 走注册表 dec；借用槽（borrow_slots）不释放）。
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
        # BoolOp 借用槽（st_->borrow_slots）不持有引用，不释放。
        if s in f.ownership.borrowed:
            return
        if ty == "unknown":
            # !ty || TyKind::Unknown —— owned 才释放，走注册表 dec。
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
    # T==Unknown || globals[gi].maybe_unknown 走注册表 dec。selfhost 的
    # IrMod 未建模 maybe_unknown（既有缺口），只能按 unknown 类型判。
    if gty == "unknown":
        rc_dec_unknown(m, f, oldg)
    elif is_heap(m.imports, gty) == True:
        rc_dec(m, f, oldg)

def gen_delete(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # del 目标：名字（全局/局部槽）+ dict/下标/切片（同）；
    # 属性删除仍 fail-closed。
    i: int = 0
    while i < len(n.kids):
        tg: Node = n.kids[i]
        if is_name_expr(tg):
            del_target_name(m, f, head_args(tg.head))
        elif tg.kind == "BIN" and tg.head == "Subscript":
            # delete_target(Subscript)：先求值基址；dict 键分支 coerce 键
            # 后 pa_dict_remove；list 切片分支 pa_list_slice_del（缺省端点
            # INT64_MIN 哨兵）；list 下标分支 coerce 到 int 后 pa_list_del_index。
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
            # 属性删除（Attribute 分支）——
            # property deleter 按声明类的 @del: 槽发 vcall；普通字段写 None
            # （store_field 的 retain/旧值释放口径）。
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
