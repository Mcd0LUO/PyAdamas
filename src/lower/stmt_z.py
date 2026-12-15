# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_stmt_z.py —— R59：lower_stmt.py 尾段按原行序切出（m4-parity/cov 合并后 >1200 行）。
# 顺序契约：lower_stmt.py → lower_stmt_z.py → lower_raise.py → lower_stmt2.py。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译。
# ── R43-SPLIT-HEADER 结束 ──
# ── R73 P0：显式标注类型在 for 目标重绑定下的保持（stage0 typecheck 口径）──
# stage0 里 `x: float` 的声明类型在一次 for 目标赋值后不变（store 点按声明类型
# coerce）；未标注变量被不同类型重绑定才降级 unknown。infer/gen 期把「显式标注」
# 名字记进 env.ann / FOR_HOLE_NAMES，for 目标写入时据此 pin。
FOR_HOLE_NAMES: list[str] = []

def for_hole_reset() -> None:
    while len(FOR_HOLE_NAMES) > 0:
        FOR_HOLE_NAMES.pop()

def for_hole_add(nm: str) -> None:
    i: int = 0
    while i < len(FOR_HOLE_NAMES):
        if FOR_HOLE_NAMES[i] == nm:
            return
        i += 1
    FOR_HOLE_NAMES.append(nm)

def for_hole_has(nm: str) -> int:
    i: int = 0
    while i < len(FOR_HOLE_NAMES):
        if FOR_HOLE_NAMES[i] == nm:
            return 1
        i += 1
    return 0

def env_ann_add(env: Env, nm: str) -> None:
    i: int = 0
    while i < len(env.ann):
        if env.ann[i] == nm:
            return
        i += 1
    env.ann.append(nm)

def env_ann_has(env: Env, nm: str) -> int:
    i: int = 0
    while i < len(env.ann):
        if env.ann[i] == nm:
            return 1
        i += 1
    return 0

def ann_name_has(stmts: list[Node], nm: str) -> int:
    # 作用域内（跳过嵌套 def/class）是否有该名的显式注解（stage0 hoist 口径）。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "FUNCDEF" or k == "CLASSDEF":
            i += 1
            continue
        if k == "LABELED" and st.head == "AnnAssign":
            tg: list[Node] = maybe_grp(st, "target:")
            if len(tg) == 1 and tg[0].kind == "LEAF" and tg[0].head[0:5] == "Name(":
                if head_args(tg[0].head) == nm:
                    return 1
        elif k == "IF" or k == "WHILE" or k == "FOR" or k == "TRY" or k == "WITH":
            j: int = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if (lab == "body:" or lab == "orelse:" or lab[0:7] == "except " or
                        lab == "finally:"):
                    if ann_name_has(st.groups[j].kids, nm) == 1:
                        return 1
                j += 1
            if k == "TRY" and ann_name_has(st.elsebody, nm) == 1:
                return 1
        i += 1
    return 0

def ann_scan_locals(stmts: list[Node], env: Env) -> None:
    # 函数体/模块体（跳过嵌套 def/class）的显式标注名预扫进 env.ann。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "FUNCDEF" or k == "CLASSDEF":
            i += 1
            continue
        if k == "LABELED" and st.head == "AnnAssign":
            tg: list[Node] = maybe_grp(st, "target:")
            if len(tg) == 1 and tg[0].kind == "LEAF" and tg[0].head[0:5] == "Name(":
                env_ann_add(env, head_args(tg[0].head))
        elif k == "IF" or k == "WHILE" or k == "FOR" or k == "TRY" or k == "WITH":
            j: int = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if (lab == "body:" or lab == "orelse:" or lab[0:7] == "except " or
                        lab == "finally:"):
                    ann_scan_locals(st.groups[j].kids, env)
                j += 1
            if k == "TRY":
                ann_scan_locals(st.elsebody, env)
        i += 1

def for_target_ok(tg: Node) -> int:
    # R60：for 目标面 = 单名或元组解包（元素递归，只收名字/元组）。stage0
    # assign_to 还收下标/属性目标，但循环变量窄化不覆盖它们，本子集 fail-closed。
    if tg.kind == "SEQ" and tg.head == "Tuple":
        i: int = 0
        while i < len(tg.kids):
            if for_target_ok(tg.kids[i]) == 0:
                return 0
            i += 1
        return 1
    if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
        return 1
    return 0


def for_target_ty(m: IrMod, f: IrFn, env: Env, tg: Node) -> str:
    # 循环目标的声明类型（stage0 tc_.type_of(f.target)；unknown 表示无标注）。
    # R60：元组解包目标的类型 = 各元素类型组成的 tuple[...]（typecheck 的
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
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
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


def for_unpack_elem_ty(ty: str) -> str:
    # stage0 iter_elem 的窄子集：元组解包目标的逐元素来源类型。"" = 不可解包。
    if ty == "unknown" or ty == "" or ty == IR_NONE:
        return "unknown"
    if ty_is_cls(ty) == 1 or pymodcls_is_ty(ty) == 1:
        return "unknown"
    if ty == IR_STR:
        return IR_STR
    if ty == "bytes":
        return IR_INT
    if ty_is_list_ty(ty) == 1:
        e: str = container_elem_ty(ty)
        if e == "":
            e = list_inner_ty(ty)
        if e == "":
            e = "unknown"
        return e
    if ty_is_dict_ty(ty) == 1:
        return dict_key_ty(ty)
    if ty_is_range_ty(ty) == 1:
        return IR_INT
    g: str = generator_elem_ty(ty)
    if g != "":
        return g
    if len(ty) > 4 and ty[0:4] == "set[":
        return ty[4:len(ty) - 1]
    return ""


def for_target_infer(m: IrMod, env: Env, tg: Node, ty: str) -> None:
    # infer 阶段的 for 目标类型写入（stage0 typecheck stmt_for 的 collect_target_types
    # + assign 窄子集）：ty = 本轮迭代元素类型；元组目标按 unpack_types 逐元素。
    # infer 在槽分配之前，没有 IrFn（局部/全局都由 hoist 扫描决定），一律写 env。
    if tg.kind == "SEQ" and tg.head == "Tuple":
        k: int = len(tg.kids)
        if ty_is_tuple_ty(ty) == 1:
            ets: list[str] = tuple_elem_tys(ty)
            variadic: int = 0
            if len(ets) > 0 and ets[len(ets) - 1] == "...":
                variadic = 1
            if variadic == 1:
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
        e: str = for_unpack_elem_ty(ty)
        if e == "":
            unsup("for target unpack over " + ty)
        i3: int = 0
        while i3 < k:
            for_target_infer(m, env, tg.kids[i3], e)
            i3 += 1
        return
    if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
        nmf: str = head_args(tg.head)
        if env_ann_has(env, nmf) == 1 and env.find(nmf) >= 0:
            # R73 P0：显式标注的声明类型不被 for 目标覆盖（stage0 typecheck 的
            # 标注变量赋值走 coerce，槽类型不变；body 内按声明类型检查）。
            return
        env.set(nmf, ty)
        return
    unsup("non-name for target")


def for_target_set_env(m: IrMod, f: IrFn, env: Env, tg: Node, ty: str,
                       local_only: int) -> None:
    # for 目标的类型写入（stage0 typecheck stmt_for 的 collect_target_types +
    # assign 窄子集）：ty = 本轮迭代元素类型；元组目标按 unpack_types 逐元素。
    # local_only=1 时只写局部槽名（全局循环变量不回写 env：stage0 全局静态
    # 类型不随循环变量变）。
    if tg.kind == "SEQ" and tg.head == "Tuple":
        k: int = len(tg.kids)
        if ty_is_tuple_ty(ty) == 1:
            ets: list[str] = tuple_elem_tys(ty)
            variadic: int = 0
            if len(ets) > 0 and ets[len(ets) - 1] == "...":
                variadic = 1
            if variadic == 1:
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
        e: str = for_unpack_elem_ty(ty)
        if e == "":
            unsup("for target unpack over " + ty)
        i3: int = 0
        while i3 < k:
            for_target_set_env(m, f, env, tg.kids[i3], e, local_only)
            i3 += 1
        return
    if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
        nm: str = head_args(tg.head)
        if local_only == 1 and fn_slot_find(f, nm) < 0:
            return
        if env_ann_has(env, nm) == 1 and env.find(nm) >= 0:
            # R73 P0：显式标注目标：body 内按声明类型（store 点已按槽类型 coerce）。
            return
        env.set(nm, ty)
        return
    unsup("non-name for target")


def for_target_infer_globals(m: IrMod, env: Env, tg: Node, ty: str) -> None:
    # 模块级 for 目标的全局槽类型推断（stage0 hoist_globals + typecheck 的
    # collect_target_types 口径）：与 for_target_infer 同形，但只登记模块级
    # 全局（gfind；首次绑定才定型，与模块级其它绑定同口径）。
    if tg.kind == "SEQ" and tg.head == "Tuple":
        k: int = len(tg.kids)
        if ty_is_tuple_ty(ty) == 1:
            ets: list[str] = tuple_elem_tys(ty)
            variadic: int = 0
            if len(ets) > 0 and ets[len(ets) - 1] == "...":
                variadic = 1
            if variadic == 1:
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
        e: str = for_unpack_elem_ty(ty)
        if e == "":
            unsup("for target unpack over " + ty)
        i3: int = 0
        while i3 < k:
            for_target_infer_globals(m, env, tg.kids[i3], e)
            i3 += 1
        return
    if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
        nm: str = head_args(tg.head)
        gi: int = gfind(m, nm)
        if gi >= 0:
            cur: str = m.globals_t[gi]
            if cur == "":
                m.globals_t[gi] = ty
                env.set(nm, ty)
                if ty == "unknown":
                    # R73 P0：迭代源还是洞（list[unknown]）→ 记洞，供 refine_stmts
                    # 在洞细化后回填；类型冲突导致的 unknown 不在此列（不得回填）。
                    for_hole_add(nm)
            elif cur != ty:
                # R73 P0：显式标注的全局声明类型固定（stage0 typecheck 口径）。
                if ann_name_has(m.mod_body, nm) == 1:
                    env.set(nm, cur)
                    return
                # stage0 declare：同名循环目标跨轮绑定不同具体类型 → 槽退化
                # unknown（循环体仍按本轮元素类型检查）。
                if cur != "unknown" and ty != "unknown" and cur != IR_NONE and ty != IR_NONE:
                    m.globals_t[gi] = "unknown"
                    env.set(nm, "unknown")
        return
    unsup("non-name for target")

def del_target_name(m: IrMod, f: IrFn, nm: str) -> None:
    if delete_cell(m, f, nm) == 0:
        clear_target_name(m, f, nm, 1)


def clear_target_name(m: IrMod, f: IrFn, nm: str, checked: int) -> None:
    # stage0 delete_target(Name) 的 clear_slot：先 load 旧值 → store 0，再按
    # 所有权判据释放旧值（R75 外部审计批次：unknown 槽按 owned 判、堆槽按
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
        # R75：BoolOp 借用槽（stage0 st_->borrow_slots）不持有引用，不释放。
        bs: int = 0
        k: int = 0
        while k < len(f.borrow_slots):
            if f.borrow_slots[k] == s:
                bs = 1
            k += 1
        if bs == 1:
            return
        if ty == "unknown":
            # stage0：!ty || TyKind::Unknown —— owned 才释放，走注册表 dec。
            if s < len(f.slot_owned) and f.slot_owned[s] == 1:
                rc_dec_unknown(m, f, old)
            return
        if is_heap(ty) == True:
            if s < len(f.slot_unknown) and f.slot_unknown[s] != 0:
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
    # stage0：T==Unknown || globals[gi].maybe_unknown 走注册表 dec。selfhost 的
    # IrMod 未建模 maybe_unknown（既有缺口），只能按 unknown 类型判。
    if gty == "unknown":
        rc_dec_unknown(m, f, oldg)
    elif is_heap(gty) == True:
        rc_dec(m, f, oldg)

def gen_delete(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # del 目标：名字（全局/局部槽）+ dict/下标/切片（同 stage0 delete_ops.cpp）；
    # 属性删除仍 fail-closed。
    i: int = 0
    while i < len(n.kids):
        tg: Node = n.kids[i]
        if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
            del_target_name(m, f, head_args(tg.head))
        elif tg.kind == "BIN" and tg.head == "Subscript":
            # stage0 delete_target(Subscript)：先求值基址；dict 键分支 coerce 键
            # 后 pa_dict_remove；list 切片分支 pa_list_slice_del（缺省端点
            # INT64_MIN 哨兵）；list 下标分支 coerce 到 int 后 pa_list_del_index。
            bt: str = expr_type(m, env, tg.kids[0])
            if ty_is_dict_ty(bt) != 0:
                kty: str = dict_key_ty(bt)
                obj: int = gen_expr(m, f, env, tg.kids[0])
                kt_s: str = expr_type(m, env, tg.kids[1])
                idx: int = gen_expr(m, f, env, tg.kids[1])
                idx = coerce(m, f, idx, kt_s, kty)
                z0: int = e_const_int(m, f, 0)
                e_call_rt_void(m, f, "pa_dict_remove", [obj, idx, z0])
            elif len(tg.kids) == 2 and is_slice_node(tg.kids[1]) == 1:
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
        elif tg.kind == "BIN" and tg.head[0:11] == "Attribute(.":
            # R89：属性删除（stage0 delete_ops.cpp 的 Attribute 分支）——
            # property deleter 按声明类的 @del: 槽发 vcall；普通字段写 None
            # （store_field 的 retain/旧值释放口径）。
            attr_d: str = tg.head[11:len(tg.head) - 1]
            bt_d: str = ty_opt_strip(expr_type(m, env, tg.kids[0]))
            ci_d: int = cls_find(bt_d)
            if ci_d < 0:
                unsup("del attribute on " + bt_d)
            dj: int = prop_deleter_idx(CLASSES[ci_d], attr_d)
            if dj >= 0:
                own_d: int = CLASSES[ci_d].prop_deleter_owners.get(attr_d, ci_d)
                ocl: Cls = CLASSES[own_d]
                recv_d: int = gen_expr(m, f, env, tg.kids[0])
                e_vcall(m, f, ocl.method_slots[dj], IR_NONE, [recv_d])
            else:
                fj: int = cls_field_find(CLASSES[ci_d], attr_d)
                if fj < 0:
                    unsup("del attribute ." + attr_d + " on " + bt_d)
                recv_f: int = gen_expr(m, f, env, tg.kids[0])
                nv_f: int = e_const_none(m, f)
                store_field(m, f, CLASSES[ci_d].field_tys[fj], recv_f,
                            8 * (1 + fj), nv_f, IR_NONE)
        elif tg.kind == "SEQ" and (tg.head == "Tuple" or tg.head == "List"):
            j: int = 0
            while j < len(tg.kids):
                kt: Node = tg.kids[j]
                if kt.kind == "LEAF" and kt.head[0:5] == "Name(":
                    del_target_name(m, f, head_args(kt.head))
                else:
                    unsup("del target")
                j += 1
        else:
            unsup("del target")
        i += 1
