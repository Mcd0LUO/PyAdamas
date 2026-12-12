# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_stmt_z.py —— R59：lower_stmt.py 尾段按原行序切出（m4-parity/cov 合并后 >1200 行）。
# 顺序契约：lower_stmt.py → lower_stmt_z.py → lower_raise.py → lower_stmt2.py。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译。
# ── R43-SPLIT-HEADER 结束 ──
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
        env.set(head_args(tg.head), ty)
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
            elif cur != ty:
                # stage0 declare：同名循环目标跨轮绑定不同具体类型 → 槽退化
                # unknown（循环体仍按本轮元素类型检查）。
                if cur != "unknown" and ty != "unknown" and cur != IR_NONE and ty != IR_NONE:
                    m.globals_t[gi] = "unknown"
                    env.set(nm, "unknown")
        return
    unsup("non-name for target")

def del_target_name(m: IrMod, f: IrFn, nm: str) -> None:
    # stage0 delete_target(Name)：先 load 旧值 → store 0 → 堆类型 rc_dec 旧值。
    s: int = fn_slot_find(f, nm)
    if s >= 0:
        ty: str = f.slot_ty[s]
        old: int = e_load_slot(m, f, s, ty)
        z0: int = e_const_int(m, f, 0)
        e_store_slot(m, f, s, z0)
        if is_heap(ty) == True:
            rc_dec(m, f, old)
        return
    gi: int = gfind(m, nm)
    if gi < 0:
        unsup("del of unknown name " + nm)
    gty: str = m.globals_t[gi]
    oldg: int = e_load_global(m, f, gi, gty)
    zg: int = e_const_int(m, f, 0)
    e_store_global_raw(m, f, gi, zg)
    if is_heap(gty) == True:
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
