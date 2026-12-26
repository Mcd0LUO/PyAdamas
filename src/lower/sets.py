# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_set.py —— cov-set：set/frozenset 容器面 + dict 方法余项（新增段）。
# 顺序契约：lower_builtin2.py → lower_set.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# 集合元素类型、方法、运算和比较。
def keyed_elem_ty(scope_ctx: PyImportContext, ty: str) -> str:
    # for/infer 共用的「按键迭代容器」元素类型：dict -> key，set -> 元素。
    if ty_is_set_ty(ty):
        return scope_ctx.semantic.types.set_element(ty)
    return scope_ctx.semantic.types.dict_key(ty)


def set_hash_key_kind(m: IrMod, et: str) -> int:
    # hash_key_kind：静态 big 键与动态 big 模式下的 unknown 键走 9
    # （raw-or-big 运行时分派；实现在 lower_expr.hash_key_kind_of）。
    return hash_key_kind_of(m, et)


def set_literal_elem_ty(m: IrMod, env: Env, n: Node) -> str:
    # set 字面量的元素类型（typecheck 对 SetExpr 各元素做 join）：
    # int/bool 归一 int，数值域出现 float 则整体 float，其余不同退 unknown。
    et: str = IR_INT
    if len(n.kids) > 0:
        et = expr_type(m, env, n.kids[0])
        if et == IR_NONE:
            # 0.953：None 元素与 list 字面量同口径，join 退化成 unknown
            # （再由 coerce 把 None/bool 规范装箱）。
            et = "unknown"
        # cov：big 元素（`{1180591620717411303424}`） SetExpr join 同口径。
        if et != IR_INT and et != IR_STR and et != IR_BOOL and et != IR_FLOAT and et != "unknown" and et != "big":
            if (not ty_is_cls(m.imports, et) and ty_is_list_ty(et) != 1 and not ty_is_dict_ty(et) and
                    ty_is_tuple_ty(et) != 1 and not ty_is_set_ty(et) and et[0:5] != "func("):
                unsup("set literal element type " + et)
    i: int = 0
    while i < len(n.kids):
        ti: str = expr_type(m, env, n.kids[i])
        if ti == IR_NONE:
            ti = "unknown"
        if ti != et:
            if et == "unknown" or ti == "unknown":
                et = "unknown"
            elif (et == IR_FLOAT and ti in (IR_INT, IR_BOOL)) or (ti == IR_FLOAT and et in (IR_INT, IR_BOOL)):
                et = IR_FLOAT
            elif (et == IR_INT and ti == IR_BOOL) or (et == IR_BOOL and ti == IR_INT):
                et = IR_INT
            else:
                et = "unknown"
        i += 1
    return et


def set_literal_ty(m: IrMod, env: Env, n: Node) -> str:
    if m.expect[0:4] == "set[":
        return m.expect
    if len(n.kids) == 0:
        return "set[unknown]"
    return "set[" + set_literal_elem_ty(m, env, n) + "]"


def set_ctor_args(m: IrMod, f: IrFn, et: str) -> list[int]:
    # DictNew 实参序：(hash_key_kind, key_own, val_own, hslot, eslot)；
    # set 的值全为 dummy int 0（val_own=0）。类元素口径传
    # __hash__/__eq__ 槽号（无 dunder 时 -1，运行期 kind 3 动态分派）。
    dsl: list[int] = dict_dunder_slots(m.imports, et)
    return [e_const_int(m, f, set_hash_key_kind(m, et)),
            e_const_int(m, f, own_kind_of(m.imports, et)),
            e_const_int(m, f, 0),
            e_const_int(m, f, dsl[0]),
            e_const_int(m, f, dsl[1])]


def gen_empty_set(m: IrMod, f: IrFn, ty: str) -> int:
    et: str = m.semantic.types.set_element(ty)
    d: int = e_call_rt(m, f, "pa_dict_new", ty, set_ctor_args(m, f, et))
    rc_temp_push_borrowed(m, f, d)
    return d


def set_retain_elem(m: IrMod, f: IrFn, v: int, et: str, src_ty: str) -> None:
    # lower_set 的所有权：move_fresh 失败后 retain_elem(kind) 按
    # **vreg 自身静态类型**分派（堆 -> rc_inc，unknown -> rc_inc_unknown）。
    if et == "unknown":
        if is_heap(m.imports, src_ty) == 1:
            fresh_take(f, v)
            rc_inc(m, f, v)
        elif src_ty == "unknown":
            fresh_take(f, v)
            rc_inc_unknown(m, f, v)
        return
    if is_heap(m.imports, et) == 1:
        retain_elem(m, f, v)


def gen_set_literal(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # lower_set：pa_dict_new 后逐个求值元素、coerce 到元素类型、
    # retain、pa_dict_set(s, e, const 0)。
    ty: str = set_literal_ty(m, env, n)
    et: str = m.semantic.types.set_element(ty)
    d: int = e_call_rt(m, f, "pa_dict_new", ty, set_ctor_args(m, f, et))
    rc_temp_push_borrowed(m, f, d)
    i: int = 0
    while i < len(n.kids):
        aty: str = expr_type(m, env, n.kids[i])
        decl_cross_guard(aty, et, "set literal element")
        v: int = gen_expr(m, f, env, n.kids[i])
        v = coerce_receiver(m, f, v, aty, et)
        set_retain_elem(m, f, v, et, fn_vty(f, v))
        z: int = e_const_int(m, f, 0)
        e_call_rt_void(m, f, "pa_dict_set", [d, v, z])
        i += 1
    return d


def set_op_rt(op: str) -> str:
    if op == "|":
        return "pa_set_union"
    if op == "&":
        return "pa_set_intersection"
    if op == "-":
        return "pa_set_difference"
    if op == "^":
        return "pa_set_symdiff"
    unsup("set operator " + op)
    return ""


def gen_set_binop(m: IrMod, f: IrFn, env: Env, n: Node, op: str,
                  lt: str, rt: str) -> int:
    result: str = set_pair_type(m.imports, lt, rt)
    a: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
    b: int = gen_expr(m, f, env, n.kids[1])
    a = set_storage_arg(m, f, a, lt, result)
    b = set_storage_arg(m, f, b, rt, result)
    v: int = e_call_rt(m, f, set_op_rt(op), result, [a, b])
    rc_temp_push(m, f, v)
    return v


def gen_set_compare(m: IrMod, f: IrFn, env: Env, n: Node, op: str,
                    lt: str, rt: str) -> int:
    a: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
    b: int = gen_expr(m, f, env, n.kids[1])
    joined: str = set_pair_type(m.imports, lt, rt)
    a = set_storage_arg(m, f, a, lt, joined)
    b = set_storage_arg(m, f, b, rt, joined)
    if op in ("==", "!="):
        v: int = e_call_rt(m, f, "pa_set_eq", IR_BOOL, [a, b])
        if op == "!=":
            return e_un_not(m, f, v)
        return v
    mode: int = 0
    if op == "<":
        mode = 1
    elif op == ">=":
        mode = 2
    elif op == ">":
        mode = 3
    elif op != "<=":
        unsup("set comparison " + op)
    mv: int = e_const_int(m, f, mode)
    return e_call_rt(m, f, "pa_set_cmp", IR_BOOL, [a, b, mv])


def gen_set_method_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                        attr: str, args: list[Node], rty: str) -> int:
    # lower_method_set。
    et: str = m.semantic.types.set_element(rty)
    if attr == "add":
        m_arity(attr, args, 1, 1)
        recv: int = eval_before_args(m, f, env, fn0.kids[0], args, 0)
        aty: str = expr_type(m, env, args[0])
        decl_cross_guard(aty, et, "set.add")
        v: int = gen_expr(m, f, env, args[0])
        v = coerce_receiver(m, f, v, aty, et)
        # 给容器独立引用，调用方的临时引用留给语句清理。
        vty: str = et
        if v < len(f.vtypes):
            vty = f.vtypes[v]
        if is_heap(m.imports, vty) == 1:
            rc_inc(m, f, v)
        elif vty == "unknown":
            rc_inc_unknown(m, f, v)
        z: int = e_const_int(m, f, 0)
        e_call_rt_void(m, f, "pa_dict_set", [recv, v, z])
        return e_const_none(m, f)
    if attr in ("remove", "discard"):
        m_arity(attr, args, 1, 1)
        recv2: int = gen_expr(m, f, env, fn0.kids[0])
        aty2: str = expr_type(m, env, args[0])
        v2: int = gen_expr(m, f, env, args[0])
        v2 = coerce(m, f, v2, aty2, et)
        flag: int = 0
        if attr == "discard":
            flag = 1
        fv: int = e_const_int(m, f, flag)
        e_call_rt_void(m, f, "pa_dict_remove", [recv2, v2, fv])
        return e_const_none(m, f)
    if attr == "pop":
        m_arity(attr, args, 0, 0)
        recv3: int = gen_expr(m, f, env, fn0.kids[0])
        v3: int = e_call_rt(m, f, "pa_dict_pop_last", et, [recv3])
        if et == "unknown":
            rc_temp_push_unknown(m, f, v3)
        elif is_heap(m.imports, et) == 1:
            rc_temp_push_borrowed(m, f, v3)
        return v3
    if attr == "clear":
        m_arity(attr, args, 0, 0)
        recv4: int = gen_expr(m, f, env, fn0.kids[0])
        e_call_rt_void(m, f, "pa_dict_clear", [recv4])
        return e_const_none(m, f)
    if attr == "copy":
        m_arity(attr, args, 0, 0)
        recv5: int = gen_expr(m, f, env, fn0.kids[0])
        v5: int = e_call_rt(m, f, "pa_dict_copy", rty, [recv5])
        rc_temp_push_borrowed(m, f, v5)
        return v5
    if attr == "update":
        recv6: int = eval_before_args(m, f, env, fn0.kids[0], args, 0)
        if not args:
            return e_const_none(m, f)
        if len(args) != 1:
            unsup("set.update argument count")
        ov: int = set_operand(m, f, env, args[0], rty)
        e_call_rt_void(m, f, "pa_dict_update", [recv6, ov])
        return e_const_none(m, f)
    if attr in ("difference_update", "intersection_update", "symmetric_difference_update"):
        m_arity(attr, args, 1, 1)
        recv7: int = eval_before_args(m, f, env, fn0.kids[0], args, 0)
        ov2: int = set_operand(m, f, env, args[0], rty)
        fn7: str = "pa_set_difference_update"
        if attr == "intersection_update":
            fn7 = "pa_set_intersect_update"
        elif attr == "symmetric_difference_update":
            fn7 = "pa_set_symdiff_update"
        e_call_rt_void(m, f, fn7, [recv7, ov2])
        return e_const_none(m, f)
    if attr in ("union", "intersection", "difference", "symmetric_difference"):
        m_arity(attr, args, 1, 1)
        result8: str = set_pair_type(m.imports, rty, expr_type(m, env, args[0]))
        recv8: int = eval_before_args(m, f, env, fn0.kids[0], args, 0)
        ov3: int = set_operand(m, f, env, args[0], result8)
        recv8 = set_storage_arg(m, f, recv8, rty, result8)
        fn8: str = "pa_set_union"
        if attr == "intersection":
            fn8 = "pa_set_intersection"
        elif attr == "difference":
            fn8 = "pa_set_difference"
        elif attr == "symmetric_difference":
            fn8 = "pa_set_symdiff"
        # 规范序列化的空集操作仍按两侧严格 join 标注临时值。
        if not m.policy.dynamic_values:
            result8 = set_join_ty(m.imports, rty, expr_type(m, env, args[0]))
        v8: int = e_call_rt(m, f, fn8, result8, [recv8, ov3])
        rc_temp_push(m, f, v8)
        return v8
    if attr in ("issubset", "issuperset", "isdisjoint"):
        m_arity(attr, args, 1, 1)
        pair: str = set_pair_type(m.imports, rty, expr_type(m, env, args[0]))
        recv9: int = eval_before_args(m, f, env, fn0.kids[0], args, 0)
        ov4: int = set_operand(m, f, env, args[0], pair)
        recv9 = set_storage_arg(m, f, recv9, rty, pair)
        if attr == "isdisjoint":
            inter: int = e_call_rt(m, f, "pa_set_intersection", rty, [recv9, ov4])
            rc_temp_push(m, f, inter)
            empty: int = e_call_rt(m, f, "pa_set_difference", rty, [recv9, recv9])
            rc_temp_push(m, f, empty)
            return e_call_rt(m, f, "pa_set_eq", IR_BOOL, [inter, empty])
        u: int = e_call_rt(m, f, "pa_set_union", rty, [recv9, ov4])
        rc_temp_push(m, f, u)
        rhs: int = ov4
        if attr == "issuperset":
            rhs = recv9
        return e_call_rt(m, f, "pa_set_eq", IR_BOOL, [u, rhs])
    unsup("set method ." + attr)
    return 0


def gen_augassign_keyed(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node,
                        tty: str) -> None:
    # set/dict 的增量赋值是**原地**操作（set |=/+= 走
    # DictUpdate，&=/-=/^= 走专门的原地集合运算；dict 只有 |=），不产生新值。
    h: str = n.head
    op: str = h[10:len(h) - 1]
    val: Node = grp(n, "value:")[0]
    if not m.policy.single_evaluation and tg.kind != "LEAF":
        unsup("set/dict augassign on non-name target")
    okop: bool = False
    fn: str = "pa_dict_update"
    if ty_is_set_ty(tty):
        if op in ("|=", "+="):
            okop = True
        elif op == "&=":
            okop = True
            fn = "pa_set_intersect_update"
        elif op == "-=":
            okop = True
            fn = "pa_set_difference_update"
        elif op == "^=":
            okop = True
            fn = "pa_set_symdiff_update"
    elif op == "|=":
        okop = True
        fn = dict_source_op(m, env, tty, val, "dict |=")
    if not okop:
        unsup("augassign on " + tty + ": " + op)
    cur: int = aug_read(m, f, env, tg)
    rv: int = set_operand(m, f, env, val, tty) if ty_is_set_ty(tty) else gen_expr(m, f, env, val)
    e_call_rt_void(m, f, fn, [cur, rv])
    if m.policy.single_evaluation and aug_writeback(f, tg):
        gen_assign_to(m, f, env, tg, cur, tty)


def gen_for_set(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node,
                iter_n: Node) -> None:
    # lower_for_seq 的 Set 分支：与 dict 迭代同形，但只查「大小变化」
    # （无 key 版本槽），元素取 pa_dict_key_at 的借用引用。
    ity: str = expr_type(m, env, iter_n)
    et: str = m.semantic.types.set_element(ity)
    if et == "":
        unsup("set element type " + ity)
    m.cur_line = n.line
    it: int = gen_expr(m, f, env, iter_n)
    if fresh_take(f, it) == 0:
        rc_inc(m, f, it)
        e_call_rt_void(m, f, "pa_rc_temp", [it])
        f.rc_pushes += 1
    nv: int = e_len(m, f, it)
    ctr: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, ctr, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "for.cond")
    body: int = fn_new_block(f, "for.body")
    incr: int = fn_new_block(f, "for.incr")
    end: int = fn_new_block(f, "for.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if og:
        orelse = fn_new_block(f, "for.else")
    loop_mark: list[int] = rc_mark_emit(m, f)
    pushes_before_loop: int = f.rc_pushes
    e_jump(m, f, cond)
    fn_switch(f, cond)
    m.cur_line = n.line
    cur_len: int = e_len(m, f, it)
    ne: int = e_cmp(m, f, "ne", cur_len, nv)
    changed: int = fn_new_block(f, "for.iter.changed")
    okb: int = fn_new_block(f, "for.iter.ok")
    e_branch(m, f, ne, changed, okb)
    fn_switch(f, changed)
    e_raise_runtime(m, f, "Set changed size during iteration")
    e_end_unreachable(m, f)
    fn_switch(f, okb)
    m.cur_line = n.line
    cv: int = e_load_slot(m, f, ctr, IR_INT)
    cc: int = fn_alloc(f)
    cc_rec: Rec = rec_pair("cmp.lt", cv, nv)
    cc_rec.typ = IR_BOOL
    cc_rec.line = n.line
    cc_rec.dst = cc
    rec_seal(cc_rec)
    f.blocks[okb].insts.append(cc_rec)
    e_branch(m, f, cc, body, orelse)
    fn_switch(f, body)
    rc_cleanup(m, f, loop_mark[0])
    iv: int = e_load_slot(m, f, ctr, IR_INT)
    ev: int = e_call_rt(m, f, "pa_dict_key_at", et, [it, iv])
    gen_assign_to(m, f, env, tg, ev, et)
    if is_name_expr(tg):
        env.set(head_args(tg.head), et)
    f.loops_end.append(end)
    f.loops_cont.append(incr)
    f.loops_ck.append(len(f.cleanups))
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
    f.loops_ck.pop()
    if not fn_term(f):
        e_jump(m, f, incr)
    fn_switch(f, incr)
    rc_cleanup(m, f, loop_mark[0])
    iv2: int = e_load_slot(m, f, ctr, IR_INT)
    one: int = e_const_int(m, f, 1)
    iv3: int = e_bin(m, f, "add", iv2, one)
    e_store_slot(m, f, ctr, iv3)
    e_jump(m, f, cond)
    fn_switch(f, orelse)
    rc_cleanup(m, f, loop_mark[0])
    if og:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)
    rc_cleanup(m, f, loop_mark[0])
    if f.rc_pushes == pushes_before_loop:
        rc_mark_erase(f, loop_mark)


def gen_for_keyed(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node,
                  iter_n: Node, ity: str) -> None:
    if ty_is_set_ty(ity):
        gen_for_set(m, f, env, n, tg, iter_n)
        return
    gen_for_dict(m, f, env, n, tg, iter_n)


def gen_dict_fromkeys(m: IrMod, f: IrFn, env: Env, n: Node, args: list[Node]) -> int:
    # dict.fromkeys(iterable[, value]) —— seq_as_list 物化
    # 后 DictNew + 循环 DictSet（键按容器所有权 retain；值每轮 retain）。
    if len(args) < 1 or len(args) > 2:
        unsup("dict.fromkeys argument count")
    # 空 list 字面量的元素洞保持 unknown。
    empty_lit: bool = False
    if args[0].kind == "SEQ" and args[0].head == "List" and len(args[0].kids) == 0:
        empty_lit = True
    exp0: str = m.expect
    if empty_lit:
        m.expect = "unknown"
    x: int = gen_seq_as_list(m, f, env, args[0])
    if empty_lit:
        m.expect = exp0
    kt: str = "unknown"
    if not empty_lit:
        kt = keyed_list_elem_ty(m, env, args[0])
    vt: str = IR_NONE
    vv: int = 0
    if len(args) == 2:
        vty: str = expr_type(m, env, args[1])
        vv = gen_expr(m, f, env, args[1])
        vt = vty
    else:
        vv = e_const_none(m, f)
    dty: str = "dict[" + kt + ", " + vt + "]"
    kk: int = e_const_int(m, f, set_hash_key_kind(m, kt))
    ko: int = e_const_int(m, f, own_kind_of(m.imports, kt))
    vo: int = e_const_int(m, f, own_kind_of(m.imports, vt))
    hs: int = e_const_int(m, f, -1)
    es: int = e_const_int(m, f, -1)
    d: int = e_call_rt(m, f, "pa_dict_new", dty, [kk, ko, vo, hs, es])
    mark_dict_typed(m, f, d, dty)
    rc_temp_push_borrowed(m, f, d)
    nv: int = e_len(m, f, x)
    idx: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, idx, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "fromkeys.cond")
    body: int = fn_new_block(f, "fromkeys.body")
    end: int = fn_new_block(f, "fromkeys.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    lt_c: int = e_cmp(m, f, "lt", e_load_slot(m, f, idx, IR_INT), nv)
    e_branch(m, f, lt_c, body, end)
    fn_switch(f, body)
    k: int = e_index_get(m, f, x, e_load_slot(m, f, idx, IR_INT), kt)
    if is_heap(m.imports, kt) == 1:
        rc_inc(m, f, k)
    elif kt == "unknown":
        rc_inc_unknown(m, f, k)
    if is_heap(m.imports, vt) == 1:
        rc_inc(m, f, vv)
    elif vt == "unknown":
        rc_inc_unknown(m, f, vv)
    e_call_rt_void(m, f, "pa_dict_set", [d, k, vv])
    inc: int = e_bin(m, f, "add", e_load_slot(m, f, idx, IR_INT), e_const_int(m, f, 1))
    e_store_slot(m, f, idx, inc)
    e_jump(m, f, cond)
    fn_switch(f, end)
    return d

def set_from_list_args(m: IrMod, f: IrFn, et: str) -> list[int]:
    # set_from_list(src, hash_key_kind, key_own, hslot, eslot)（无 val_own）。
    dsl: list[int] = dict_dunder_slots(m.imports, et)
    return [e_const_int(m, f, set_hash_key_kind(m, et)),
            e_const_int(m, f, own_kind_of(m.imports, et)),
            e_const_int(m, f, dsl[0]),
            e_const_int(m, f, dsl[1])]


def iter_elem_ty_of(imports_ctx: PyImportContext, st: str) -> str:
    # 可迭代源的元素类型（typecheck iter_elem 口径；用于 set()/fromkeys）。
    # 0.952：用户类可迭代对象（__iter__ 返回生成器）物化成 list 后的元素域
    # （user_iter_to_list 的 elem_out 口径）。
    uct: str = user_iter_list_ty(imports_ctx, st)
    if uct == "": uct = classic_iter_elem_ty(imports_ctx, st)
    if uct != "":
        return imports_ctx.semantic.types.list_element(uct)
    if ty_is_list_ty(st) == 1:
        return imports_ctx.semantic.types.list_element(st)
    if ty_is_tuple_ty(st) == 1:
        return tuple_iter_elem_ty(imports_ctx, st)
    if st == IR_STR:
        return IR_STR
    if st == "bytes":
        return IR_INT
    if ty_is_dict_ty(st) or ty_is_set_ty(st):
        return keyed_elem_ty(imports_ctx, st)
    if ty_is_range_ty(st):
        return IR_INT
    if st == "unknown":
        return "unknown"
    ge: str = generator_elem_ty(st)
    if ge != "":
        return ge
    return ""


def keyed_list_elem_ty(m: IrMod, env: Env, arg: Node) -> str:
    st: str = expr_type(m, env, arg)
    et: str = iter_elem_ty_of(m.imports, st)
    if et == "":
        unsup("iterable type " + st)
    return et


def gen_seq_as_list(m: IrMod, f: IrFn, env: Env, arg: Node) -> int:
    # value_as_list：list/tuple 原样返回，其余物化成 list（结果进临时栈）。
    st: str = expr_type(m, env, arg)
    if ty_is_list_ty(st) == 1 or ty_is_tuple_ty(st) == 1:
        return gen_expr(m, f, env, arg)
    x: int = gen_expr(m, f, env, arg)
    if st == IR_STR:
        lv: int = e_call_rt(m, f, "pa_str_to_list", "list[str]", [x])
        rc_temp_push_borrowed(m, f, lv)
        return lv
    if st == "bytes":
        bv: int = e_call_rt(m, f, "pa_bytes_to_list", "list[int]", [x])
        rc_temp_push_borrowed(m, f, bv)
        return bv
    if ty_is_dict_ty(st) or ty_is_set_ty(st):
        et: str = keyed_elem_ty(m.imports, st)
        kv: int = e_call_rt(m, f, "pa_dict_keys", "list[" + et + "]", [x])
        rc_temp_push_borrowed(m, f, kv)
        return kv
    if ty_is_range_ty(st):
        rv: int = e_call_rt(m, f, "pa_range_to_list", "list[int]", [x])
        rc_temp_push_borrowed(m, f, rv)
        return rv
    if st == "unknown":
        uv: int = e_call_rt(m, f, "pa_any_iter_list", "list[unknown]", [x])
        rc_temp_push_borrowed(m, f, uv)
        return uv
    # 0.952：用户类可迭代对象物化成 list。
    if user_iter_list_ty(m.imports, st) != "":
        return user_iter_to_list_v(m, f, x, st)
    if classic_iter_elem_ty(m.imports, st) != "":
        return classic_iter_val_list(m, f, x, st)
    # 生成器：逐元素收进新 list（value_as_list 的 Generator 分支 /
    # gen_to_list 的物化路径）。
    ge2: str = generator_elem_ty(st)
    if ge2 != "":
        return gen_to_list_v(m, f, env, arg)
    unsup("seq_as_list(" + st + ")")
    return x


def builtin_set_ty(m: IrMod, env: Env, n: Node) -> str:
    # 内建 set()/frozenset() 的静态结果类型：空实参在带注解期望时取注解类型
    # 否则 set[unknown]；单实参按 iter_elem 推导。
    ss: list[Node] = maybe_grp(n, "args:")
    if not ss:
        if m.expect[0:4] == "set[":
            return m.expect
        return "set[unknown]"
    if len(ss) != 1:
        unsup("set argument count")
    st: str = expr_type(m, env, ss[0])
    et: str = iter_elem_ty_of(m.imports, st)
    if et == "":
        unsup("set(" + st + ")")
    return "set[" + et + "]"


def gen_builtin_set(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # 空实参 = DictNew；单实参 =
    # seq_as_list 物化后 pa_set_from_list。
    ty: str = builtin_set_ty(m, env, n)
    et: str = m.semantic.types.set_element(ty)
    ss: list[Node] = maybe_grp(n, "args:")
    if not ss:
        return gen_empty_set(m, f, ty)
    if et == "unknown" and ty_is_tuple_ty(expr_type(m, env, ss[0])) == 1:
        return set_operand(m, f, env, ss[0], ty)
    x: int = gen_seq_as_list(m, f, env, ss[0])
    d: int = e_call_rt(m, f, "pa_set_from_list", ty,
                       [x] + set_from_list_args(m, f, et))
    rc_temp_push_borrowed(m, f, d)
    return d


def dict_method_ret_ty(scope_ctx: PyImportContext, attr: str, rty: str) -> str:
    kt: str = scope_ctx.semantic.types.dict_key(rty)
    vt: str = scope_ctx.semantic.types.dict_value(rty)
    if attr == "copy":
        return rty
    if attr == "popitem":
        return "tuple[" + kt + ", " + vt + "]"
    if attr in ("pop", "setdefault"):
        return vt
    if attr == "keys":
        return "list[" + kt + "]"
    if attr == "values":
        return "list[" + vt + "]"
    if attr == "items":
        return "list[tuple[" + kt + ", " + vt + "]]"
    if attr in ("update", "clear"):
        return IR_NONE
    return ""


def dict_retain_val(m: IrMod, f: IrFn, v: int, vt: str, src_ty: str) -> None:
    if is_heap(m.imports, vt) == 1:
        retain_elem(m, f, v)
    elif vt == "unknown":
        if is_heap(m.imports, src_ty) == 1:
            fresh_take(f, v)
            rc_inc(m, f, v)
        elif src_ty == "unknown":
            fresh_take(f, v)
            rc_inc_unknown(m, f, v)


def own_kind_ty(imports_ctx: PyImportContext, ty: str) -> int:
    # own_kind：1 堆 / 2 unknown（保守 retain） / 0 非堆标量。
    if is_heap(imports_ctx, ty) == 1:
        return 1
    if ty == "unknown":
        return 2
    return 0


def dict_retain_own(m: IrMod, f: IrFn, v: int, ty: str, own: int) -> None:
    # retain_elem(v, own_kind(ty))：own=0 无操作；vreg 实际类型是堆
    # → rc_inc；是 unknown → rc_inc_unknown（保守，整数安全）。
    if own == 0:
        return
    vt: str = f.vtypes[v] if v < len(f.vtypes) else ""
    if is_heap(m.imports, vt) == 1:
        rc_inc(m, f, v)
        return
    if vt == "unknown":
        rc_inc_unknown(m, f, v)


def gen_dict_method_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                         attr: str, args: list[Node], rty: str) -> int:
    # lower_method_dict 余项
    # （get 在 gen_call 的专门路径；items/keys/values 已有实现）。
    kt: str = m.semantic.types.dict_key(rty)
    vt: str = m.semantic.types.dict_value(rty)
    if attr in ("items", "keys", "values"):
        m_arity(attr, args, 0, 0)
        rtd: str = method_ret_ty(m, env, attr, rty)
        symd: str = "pa_dict_keys"
        if attr == "items":
            symd = "pa_dict_items"
        elif attr == "values":
            symd = "pa_dict_values"
        recvd: int = gen_expr(m, f, env, fn0.kids[0])
        vd: int = e_call_rt(m, f, symd, rtd, [recvd])
        rc_temp_push_borrowed(m, f, vd)
        return vd
    if attr == "copy":
        m_arity(attr, args, 0, 0)
        recv: int = gen_expr(m, f, env, fn0.kids[0])
        v: int = e_call_rt(m, f, "pa_dict_copy", rty, [recv])
        rc_temp_push_borrowed(m, f, v)
        return v
    if attr == "clear":
        m_arity(attr, args, 0, 0)
        recv2: int = gen_expr(m, f, env, fn0.kids[0])
        e_call_rt_void(m, f, "pa_dict_clear", [recv2])
        return e_const_none(m, f)
    if attr == "popitem":
        m_arity(attr, args, 0, 0)
        recv3: int = gen_expr(m, f, env, fn0.kids[0])
        rt: str = "tuple[" + kt + ", " + vt + "]"
        v3: int = e_call_rt(m, f, "pa_dict_popitem", rt, [recv3])
        rc_temp_push_borrowed(m, f, v3)
        return v3
    if attr == "pop":
        m_arity(attr, args, 1, 2)
        recv4: int = eval_before_args(m, f, env, fn0.kids[0], args, 0)
        kty: str = expr_type(m, env, args[0])
        decl_cross_guard(kty, kt, "dict.pop key")
        kv: int = eval_before_args(m, f, env, args[0], args, 1)
        kv = coerce_receiver(m, f, kv, kty, kt)
        if dict_mixed_default(m, env, args, vt):
            return dict_dynamic_result(m, f, env, args, vt, recv4, kv, "pa_dict_pop_dynamic")
        has: int = e_const_int(m, f, 0)
        dv: int = e_const_int(m, f, 0)
        if len(args) == 2:
            has = e_const_int(m, f, 1)
            dty: str = expr_type(m, env, args[1])
            dv = gen_expr(m, f, env, args[1])
            dv = coerce_receiver(m, f, dv, dty, vt)
            dict_retain_own(m, f, dv, vt, own_kind_ty(m.imports, vt))
        v4: int = e_call_rt(m, f, "pa_dict_pop", vt, [recv4, kv, has, dv])
        if is_heap(m.imports, vt) == 1:
            rc_temp_push_borrowed(m, f, v4)
        elif vt == "unknown":
            rc_temp_push_unknown(m, f, v4)
        return v4
    if attr == "update":
        if m.policy.call_binding and call_has_keywords(n) == 1:
            return gen_dict_update_keywords(m, f, env, n, fn0, args, rty)
        recv5: int = eval_before_args(m, f, env, fn0.kids[0], args, 0)
        if len(args) > 1:
            unsup("dict.update argument count")
        if len(args) == 1:
            ov: int = gen_expr(m, f, env, args[0])
            e_call_rt_void(m, f, dict_source_op(m, env, rty, args[0], "dict.update"), [recv5, ov])
        ig: int = 0
        while ig < len(n.groups):
            lab: str = n.groups[ig].label
            if lab.startswith("keyword ") and lab != "args:":
                kn: str = lab[8:len(lab) - 1]
                kval: Node = n.groups[ig].kids[0]
                kc: int = e_const_str(m, f, intern_str(m, kn))
                if is_heap(m.imports, kt) == 1 or kt == "unknown":
                    rc_inc(m, f, kc)
                vty: str = expr_type(m, env, kval)
                vv: int = gen_expr(m, f, env, kval)
                vv = coerce_receiver(m, f, vv, vty, vt)
                dict_retain_val(m, f, vv, vt, vty)
                e_call_rt_void(m, f, "pa_dict_set", [recv5, kc, vv])
            ig += 1
        return e_const_none(m, f)
    if attr == "setdefault":
        # setdefault：一次 DictTryGet（值出口用指令 idx 帧槽，IR 文本不带 idx，由 asm 反推），
        # 未命中才 pa_dict_set；两路径汇合后读值槽、清零、按新引用交出。
        m_arity(attr, args, 2, 2)
        recvsd: int = eval_before_args(m, f, env, fn0.kids[0], args, 0)
        kty_sd: str = expr_type(m, env, args[0])
        decl_cross_guard(kty_sd, kt, "dict.setdefault key")
        key_sd: int = eval_before_args(m, f, env, args[0], args, 1)
        key_sd = coerce_receiver(m, f, key_sd, kty_sd, kt)
        dty_sd: str = expr_type(m, env, args[1])
        decl_cross_guard(dty_sd, vt, "dict.setdefault value")
        check_list_actual(m, f, env, args[1], dty_sd, vt)
        dflt_sd: int = gen_expr(m, f, env, args[1])
        dflt_sd = coerce_receiver(m, f, dflt_sd, dty_sd, vt)
        out_slot: int = fn_slot_new(f, vt)
        hit_sd: int = e_call_rt(m, f, "pa_dict_try_get", IR_BOOL,
                                [recvsd, key_sd])
        add_b: int = fn_new_block(f, "dict.setdefault.add")
        done_b: int = fn_new_block(f, "dict.setdefault.done")
        e_branch(m, f, hit_sd, done_b, add_b)
        fn_switch(f, add_b)
        dict_retain_own(m, f, key_sd, kt, own_kind_ty(m.imports, kt))
        dict_retain_own(m, f, dflt_sd, vt, own_kind_ty(m.imports, vt))
        e_call_rt_void(m, f, "pa_dict_set", [recvsd, key_sd, dflt_sd])
        e_store_slot(m, f, out_slot, dflt_sd)
        e_jump(m, f, done_b)
        fn_switch(f, done_b)
        v_sd: int = e_load_slot(m, f, out_slot, vt)
        e_store_slot(m, f, out_slot, e_const_int(m, f, 0))
        if is_heap(m.imports, vt) == 1:
            # 交出「新引用」的惯用形态（rc_inc + push_temp + fresh）。
            rc_inc(m, f, v_sd)
            rc_temp_push(m, f, v_sd)
        return v_sd
    unsup("dict method ." + attr)
    return 0


def gen_print_set(m: IrMod, f: IrFn, v: int, aty: str) -> None:
    # print_set(-O0 IR)：set[unknown] 走
    # 「空 -> set() / 非空 -> <set object>」探针；已知元素域走 keys 列表循环。
    et: str = m.semantic.types.set_element(aty)
    if et in ("unknown", ""):
        nv: int = e_len(m, f, v)
        z: int = e_const_int(m, f, 0)
        isz: int = e_cmp(m, f, "eq", nv, z)
        empty: int = fn_new_block(f, "print.empty")
        nonempty: int = fn_new_block(f, "print.nonempty")
        end: int = fn_new_block(f, "print.empty.end")
        e_branch(m, f, isz, empty, nonempty)
        fn_switch(f, empty)
        e_call_rt_void(m, f, "pa_print_str", [e_const_str(m, f, intern_str(m, "set()"))])
        e_jump(m, f, end)
        fn_switch(f, nonempty)
        e_call_rt_void(m, f, "pa_print_str", [e_const_str(m, f, intern_str(m, "<set object>"))])
        e_jump(m, f, end)
        fn_switch(f, end)
        return
    if print_elem_ok(m.imports, et) == 0:
        unsup("print set element " + et)
    keys: int = e_call_rt(m, f, "pa_dict_keys", "list[" + et + "]", [v])
    rc_temp_push_borrowed(m, f, keys)
    nv2: int = e_len(m, f, keys)
    z2: int = e_const_int(m, f, 0)
    isz2: int = e_cmp(m, f, "eq", nv2, z2)
    empty2: int = fn_new_block(f, "print.set.empty")
    nonempty2: int = fn_new_block(f, "print.set.nonempty")
    end2: int = fn_new_block(f, "print.set.end")
    e_branch(m, f, isz2, empty2, nonempty2)
    fn_switch(f, empty2)
    e_call_rt_void(m, f, "pa_print_str", [e_const_str(m, f, intern_str(m, "set()"))])
    e_jump(m, f, end2)
    fn_switch(f, nonempty2)
    e_call_rt_void(m, f, "pa_print_str", [e_const_str(m, f, intern_str(m, "{"))])
    idx: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, idx, e_const_int(m, f, 0))
    nv3: int = e_len(m, f, keys)
    cond: int = fn_new_block(f, "print.each.cond")
    bodyb: int = fn_new_block(f, "print.each.body")
    comma: int = fn_new_block(f, "print.each.comma")
    elem: int = fn_new_block(f, "print.each.elem")
    end3: int = fn_new_block(f, "print.each.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    more_v: int = e_cmp(m, f, "lt", e_load_slot(m, f, idx, IR_INT), nv3)
    e_branch(m, f, more_v, bodyb, end3)
    fn_switch(f, bodyb)
    nz_v: int = e_cmp(m, f, "gt", e_load_slot(m, f, idx, IR_INT), e_const_int(m, f, 0))
    e_branch(m, f, nz_v, comma, elem)
    fn_switch(f, comma)
    e_call_rt_void(m, f, "pa_print_str", [e_const_str(m, f, intern_str(m, ", "))])
    e_jump(m, f, elem)
    fn_switch(f, elem)
    ev: int = e_index_get(m, f, keys, e_load_slot(m, f, idx, IR_INT), et)
    e_load_slot(m, f, idx, IR_INT)
    gen_print_elem(m, f, ev, et)
    inc: int = e_bin(m, f, "add", e_load_slot(m, f, idx, IR_INT), e_const_int(m, f, 1))
    e_store_slot(m, f, idx, inc)
    e_jump(m, f, cond)
    fn_switch(f, end3)
    e_call_rt_void(m, f, "pa_print_str", [e_const_str(m, f, intern_str(m, "}"))])
    e_jump(m, f, end2)
    fn_switch(f, end2)

def sorted_input_ty(m: IrMod, env: Env, arg: Node) -> str:
    # cov-set：sorted(set) 的结果类型是 list[元素]（seq_as_list 后排序）。
    st: str = expr_type(m, env, arg)
    if ty_is_set_ty(st):
        return "list[" + m.semantic.types.set_element(st) + "]"
    # 用户类可迭代对象先物化成 list（__iter__ 返回生成器走 user_iter_to_list，
    # 经典 __next__ 协议走 classic_iter 收集，与 list/sum/... 同一口径）。
    uct: str = user_iter_list_ty(m.imports, st)
    if uct == "": uct = classic_iter_elem_ty(m.imports, st)
    if uct != "":
        return uct
    # 生成器：物化成 list[Y]（seq_as_list 的 Generator 分支）。
    ge: str = generator_elem_ty(st)
    if ge != "":
        return "list[" + ge + "]"
    return st


def sorted_input_val(m: IrMod, f: IrFn, env: Env, arg: Node) -> int:
    # cov-set：set 实参先物化成 keys 列表（value_as_list 的 DictKeys +
    # push_temp），再交给 pa_sorted_list。
    st: str = expr_type(m, env, arg)
    if ty_is_set_ty(st):
        x: int = gen_expr(m, f, env, arg)
        et: str = m.semantic.types.set_element(st)
        kv: int = e_call_rt(m, f, "pa_dict_keys", "list[" + et + "]", [x])
        rc_temp_push_borrowed(m, f, kv)
        return kv
    # 0.952：用户类可迭代对象物化成 list。
    if user_iter_list_ty(m.imports, st) != "":
        return user_iter_to_list(m, f, env, arg, st)
    if classic_iter_elem_ty(m.imports, st) != "":
        return user_class_iter_to_list(m, f, env, arg, st)
    # 生成器：物化成 list[Y]（seq_as_list 的 Generator 分支 /
    # gen_to_list 的物化路径）。
    ge2: str = generator_elem_ty(st)
    if ge2 != "":
        return gen_to_list_v(m, f, env, arg)
    return gen_expr(m, f, env, arg)

def join_elem_ty(a: str, b: str) -> str:
    # typecheck join 的标量域口径（集合方法结果元素类型用）。
    if a == b:
        return a
    if a == "unknown" or b == "unknown":
        return "unknown"
    # 只有数值可以提升为 float。与字符串或容器混合必须落到动态机器字，
    # 否则字典以非拥有的 double 槽储存对象指针，且浮点读出时没有装箱。
    if (a == IR_FLOAT and (b == IR_INT or b == IR_BOOL)) or (b == IR_FLOAT and (a == IR_INT or a == IR_BOOL)):
        return IR_FLOAT
    if ((a == IR_INT or a == IR_BOOL) and (b == IR_INT or b == IR_BOOL)):
        return IR_INT
    return "unknown"


def set_join_ty(scope_ctx: PyImportContext, rty: str, aty: str) -> str:
    a: str = scope_ctx.semantic.types.set_element(rty)
    return "set[" + join_elem_ty(a, scope_ctx.semantic.types.set_element(aty)) + "]"

def set_expr_join_ty(scope_ctx: PyImportContext, rty: str, aty: str) -> str:
    return set_pair_type(scope_ctx, rty, aty)


def dict_kwargs(n: Node) -> list[Node]:
    # 调用点的关键字值列表（dict(**kwargs)/update(**kwargs) 用）。
    out: list[Node] = []
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab.startswith("keyword ") and lab != "args:":
            out.append(n.groups[ig].kids[0])
        ig += 1
    return out


def dict_kwarg_names(n: Node) -> list[str]:
    out: list[str] = []
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab.startswith("keyword ") and lab != "args:":
            out.append(lab[8:len(lab) - 1])
        ig += 1
    return out


def builtin_dict_call_ty(m: IrMod, env: Env, n: Node) -> str:
    # typecheck builtin dict 的静态结果类型。
    args: list[Node] = maybe_grp(n, "args:")
    kws: list[Node] = dict_kwargs(n)
    if len(args) == 1:
        at: str = expr_type(m, env, args[0])
        if ty_is_dict_ty(at):
            return at
        et: str = iter_elem_ty_of(m.imports, at)
        if ty_is_tuple_ty(et) == 1:
            ets: list[str] = m.semantic.types.tuple_elements(et)
            if len(ets) == 2:
                return "dict[" + ets[0] + ", " + ets[1] + "]"
        if ty_is_list_ty(et) == 1:
            inner: str = m.semantic.types.list_element(et)
            if ty_is_tuple_ty(inner) == 1:
                ets2: list[str] = m.semantic.types.tuple_elements(inner)
                if len(ets2) == 2:
                    return "dict[" + ets2[0] + ", " + ets2[1] + "]"
        if et == IR_STR:
            return "dict[str, str]"
        return "dict[unknown, unknown]"
    if len(args) == 0 and len(kws) > 0:
        return dict_ctor_keywords(m, env, n)
    return "dict[unknown, unknown]"


def gen_builtin_dict_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # 同型字典浅拷贝；不同表示和关键字合并统一走 dict_ctor_merge。
    args: list[Node] = maybe_grp(n, "args:")
    kws: list[Node] = dict_kwargs(n)
    knames: list[str] = dict_kwarg_names(n)
    tyd: str = builtin_dict_call_ty(m, env, n)
    if m.policy.call_binding and not args and kws:
        return dict_ctor_merge(m, f, env, n, builtin_dict_ty(m, env, n), -1, tyd)
    if m.expect[0:5] == "dict[" and len(args) == 0:
        # pending_ctor_ty_：AnnAssign 的注解决定空/关键字构造的种类。
        tyd = m.expect
    kt: str = m.semantic.types.dict_key(tyd)
    vt: str = m.semantic.types.dict_value(tyd)
    if len(args) > 1:
        unsup("dict argument count")
    if len(args) == 0 and len(kws) == 0:
        kk: int = e_const_int(m, f, set_hash_key_kind(m, kt))
        ko: int = e_const_int(m, f, own_kind_of(m.imports, kt))
        vo: int = e_const_int(m, f, own_kind_of(m.imports, vt))
        hs: int = e_const_int(m, f, -1)
        es: int = e_const_int(m, f, -1)
        d: int = e_call_rt(m, f, "pa_dict_new", tyd, [kk, ko, vo, hs, es])
        mark_dict_typed(m, f, d, tyd)
        rc_temp_push_borrowed(m, f, d)
        return d
    if not args:
        # dict(**kwargs)：键恒为 str（硬编码 1,1,vo，两个独立常量）。
        kk1: int = e_const_int(m, f, 1)
        ko1: int = e_const_int(m, f, 1)
        vo2: int = e_const_int(m, f, own_kind_of(m.imports, vt))
        hs2: int = e_const_int(m, f, -1)
        es2: int = e_const_int(m, f, -1)
        d2: int = e_call_rt(m, f, "pa_dict_new", tyd, [kk1, ko1, vo2, hs2, es2])
        mark_dict_typed(m, f, d2, tyd)
        rc_temp_push_borrowed(m, f, d2)
        i: int = 0
        while i < len(kws):
            vty: str = expr_type(m, env, kws[i])
            vv: int = gen_expr(m, f, env, kws[i])
            vv = coerce_receiver(m, f, vv, vty, vt)
            if is_heap(m.imports, vt) == 1:
                retain_elem(m, f, vv)
            elif vt == "unknown":
                if is_heap(m.imports, vty) == 1:
                    fresh_take(f, vv)
                    rc_inc(m, f, vv)
                elif vty == "unknown":
                    fresh_take(f, vv)
                    rc_inc_unknown(m, f, vv)
            kc: int = e_const_str(m, f, intern_str(m, knames[i]))
            e_call_rt_void(m, f, "pa_dict_set", [d2, kc, vv])
            i += 1
        return d2
    aty: str = expr_type(m, env, args[0])
    if ty_is_dict_ty(aty):
        av: int = gen_expr(m, f, env, args[0])
        if m.policy.call_binding and (kws or (ty_is_dict_ty(m.expect) and m.expect != aty)):
            return dict_ctor_merge(m, f, env, n, builtin_dict_ty(m, env, n), av, aty)
        rv: int = e_call_rt(m, f, "pa_dict_copy", aty, [av])
        rc_temp_push_borrowed(m, f, rv)
        return rv
    if (ty_is_list_ty(aty) == 0 and ty_is_tuple_ty(aty) == 0 and
            not ty_is_set_ty(aty) and not ty_is_range_ty(aty) and
            generator_elem_ty(aty) == "" and
            classic_iter_elem_ty(m.imports, aty) == ""):
        unsup("dict(" + aty + ")")
    xs: int = gen_seq_as_list(m, f, env, args[0])
    kk2: int = e_const_int(m, f, set_hash_key_kind(m, kt))
    ko2: int = e_const_int(m, f, own_kind_of(m.imports, kt))
    vo3: int = e_const_int(m, f, own_kind_of(m.imports, vt))
    hs3: int = e_const_int(m, f, -1)
    es3: int = e_const_int(m, f, -1)
    d3: int = e_call_rt(m, f, "pa_dict_from_pairs", tyd, [xs, kk2, ko2, vo3, hs3, es3])
    mark_dict_typed(m, f, d3, tyd)
    rc_temp_push_borrowed(m, f, d3)
    if m.policy.call_binding and (kws or (ty_is_dict_ty(m.expect) and m.expect != tyd)):
        return dict_ctor_merge(m, f, env, n, builtin_dict_ty(m, env, n), d3, tyd)
    return d3

def dict_literal_ty_full(m: IrMod, env: Env, n: Node) -> str:
    # dict 字面量的静态类型（typecheck：显式键/值 + `**` 解包源类型
    # 逐个 join；空 dict 取期望类型（注解），否则 dict[unknown, unknown]）。
    kt: str = ""
    vt: str = ""
    seen: bool = False
    gi: int = 0
    while gi < len(n.groups):
        lab: str = n.groups[gi].label
        if lab == "unpack:":
            gi += 1
            uvn: Node = n.groups[gi].kids[0]
            udt: str = expr_type(m, env, uvn)
            if ty_is_dict_ty(udt):
                ukt: str = m.semantic.types.dict_key(udt)
                uvt: str = m.semantic.types.dict_value(udt)
                kt = ukt if not seen else join_elem_ty(kt, ukt)
                vt = uvt if not seen else join_elem_ty(vt, uvt)
                seen = True
            gi += 1
            continue
        if lab != "key:":
            gi += 1
            continue
        kn: Node = n.groups[gi].kids[0]
        gi += 1
        vn: Node = n.groups[gi].kids[0]
        gi += 1
        ekt: str = expr_type(m, env, kn)
        evt: str = expr_type(m, env, vn)
        # 同质 bool 和 None 保留类型（JSON 描述符区分 bool/int 和 null）。
        # 用户类实例可作键（dict[K,V] 用类 __hash__/__eq__ 槽，
        # key_kind=3；运行期按 vtable dunder 表分派）。
        if (ekt != IR_STR and ekt != IR_INT and ekt != IR_FLOAT and
                ekt != IR_BOOL and ekt != IR_NONE and ekt != "big" and
                not is_fixed_wide_ty(ekt) and not ty_is_cls(m.imports, ekt)):
            unsup("dict key type " + ekt)
        if (evt != IR_INT and evt != IR_STR and evt != IR_FLOAT and evt != IR_BOOL and
                evt != IR_NONE and evt != "unknown" and is_heap(m.imports, evt) == 0):
            unsup("dict value type " + evt)
        kt = ekt if not seen else join_elem_ty(kt, ekt)
        vt = evt if not seen else join_elem_ty(vt, evt)
        seen = True
    if not seen:
        if m.expect[0:5] == "dict[":
            return m.expect
        # 无上下文的空 dict 字面量，推导类型是
        # dict[unknown, unknown]（pa_dict_new(3, 2, 2, -1, -1) 同形）。
        return "dict[unknown, unknown]"
    return "dict[" + kt + ", " + vt + "]"


def dict_fromkeys_args(n: Node) -> list[Node]:
    # cov-set：dict.fromkeys(iterable[, value]) 的实参列表（value= 关键字归一）。
    args: list[Node] = maybe_grp(n, "args:")
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab.startswith("keyword ") and lab != "args:":
            if lab[8:len(lab) - 1] != "value":
                unsup("dict.fromkeys keyword")
            args.append(n.groups[ig].kids[0])
        ig += 1
    return args


def dict_fromkeys_ret_ty(m: IrMod, env: Env, n: Node) -> str:
    # cov-set：dict.fromkeys 的静态结果类型 dict[K, V]（V 缺省 None）。
    dd0: list[Node] = maybe_grp(n, "args:")
    if len(dd0) < 1:
        unsup("dict.fromkeys argument count")
    ktf: str = keyed_list_elem_ty(m, env, dd0[0])
    vtf: str = IR_NONE
    if len(dd0) >= 2:
        vtf = expr_type(m, env, dd0[1])
    return "dict[" + ktf + ", " + vtf + "]"


def set_to_list_ty(scope_ctx: PyImportContext, ty: str) -> str:
    # list(set) 的静态结果类型（typecheck：list[元素]）。
    return "list[" + scope_ctx.semantic.types.set_element(ty) + "]"

# -- P0 deep_nest：module-level global reassignment type join (declare semantics) --
# moved from lower_op_method.py tail (1200-line hard limit); resolved by name at runtime.
def container_family(ty: str) -> int:
    # 容器族编号（list=1/dict=2/set=3/tuple=4；非容器 0）。用于
    # declare 的 join 判据：跨族/容器 vs 非容器冲突会退化成 unknown。
    if ty_is_list_ty(ty) == 1:
        return 1
    if ty_is_dict_ty(ty):
        return 2
    if ty_is_set_ty(ty):
        return 3
    if ty_is_tuple_ty(ty) == 1:
        return 4
    return 0


def mod_assign_join(m: IrMod, nm: str, cur: str, vty: str) -> str:
    # P0：模块级重复赋值的全局槽类型（hoist_globals 取收尾符号类型）。
    # 兼容的小集合外一律退化成 unknown —— 语义等同typecheck 把变量
    # 类型提升为 unknown（`_ = str` 后 `_ = int` 等）。
    if cur == "":
        return vty
    if cur == vty or vty == "":
        return cur
    if nm in m.annotated_globals:
        # P0：显式标注全局的声明类型固定（typecheck 对标注变量
        # 赋值走 coerce，槽类型不变；`g: float = 1.5; g = 2` 仍是 float）。
        return cur
    # P0 deep_nest：declare 的顺序是「sym 为 None/unknown → 直接换型」，
    # 之后才是 assignable/join。此前 cur==unknown 保持 unknown 会把后续具体值
    # 挡掉（会换成具体类型）。
    if cur == "None":
        return vty
    if vty == "None":
        # declare：assigning_none 在换型/join 之前直返（保持已有类型；
        # 只清空不回写）。此前把它当容器族冲突 -> unknown，72_sorted_key 的
        # t=(1,) 后 t=None 让 tuple 全局退化成 unknown（repr 变 [1]）。
        return cur
    if cur == "unknown":
        return vty
    if vty == "unknown":
        return "unknown"
    if (cur == IR_INT and vty == IR_BOOL) or (cur == IR_BOOL and vty == IR_INT):
        return IR_INT
    if ty_is_cls(m.imports, cur) and ty_is_cls(m.imports, vty):
        return cur
    if cur.startswith("func(") and vty.startswith("func("):
        return cur
    # P0 deep_nest：容器族冲突（list <-> dict/set/tuple）或容器 vs 非容器
    # 的未标注全局。declare 落到 join(...) = unknown；此前保持旧容器
    # 类型（注释里的「容器/类/func 冲突保持旧类型」）会让 store/load 的 RC
    # 口径错位 —— deep_nest 的 node 跨 list/dict/int 重赋值后运行期
    # double-free。同族不同元素（list[unknown] vs list[list[unknown]]）仍按
    # assignable 保持旧类型。
    cf: int = container_family(cur)
    vf: int = container_family(vty)
    if (cf != 0 or vf != 0) and cf != vf:
        return "unknown"
    if nm in m.empty_literals:
        return cur
    if cur.startswith("list[") and vty.startswith("list["):
        if cur[5:len(cur) - 1] == vty[5:len(vty) - 1]:
            return cur
    if cur.startswith("dict[") and vty.startswith("dict["):
        old_val: str = m.semantic.types.dict_value(cur)
        new_val: str = m.semantic.types.dict_value(vty)
        if m.semantic.types.dict_key(cur) == m.semantic.types.dict_key(vty) and old_val == new_val:
            return cur
        # A global has one slot layout. Never truncate float literals into a
        # previously inferred integer dictionary (or lose bool identity).
        if (m.policy.dynamic_values and old_val != new_val and
                old_val in (IR_INT, IR_FLOAT, IR_BOOL) and new_val in (IR_INT, IR_FLOAT, IR_BOOL)):
            unsup("incompatible numeric dictionary rebinding: " + nm + " (" + cur + " -> " + vty + ")")
    # P0：只有标量域互斥（str/bytes vs int/float/bool，如 `_ = str` 后
    # `_ = int`）才退化成 unknown；类/func 冲突保持旧类型（拒绝
    # 或走各自专路径，激进 unknown 会打断既有的 append/dict 降级）。
    sc: int = 0
    if (cur == IR_INT or cur == IR_BOOL or cur == IR_FLOAT or cur == IR_STR or
            cur == "bytes"):
        sc += 1
    if (vty == IR_INT or vty == IR_BOOL or vty == IR_FLOAT or vty == IR_STR or
            vty == "bytes"):
        sc += 1
    if sc == 2:
        ni: int = 0
        if cur == IR_INT or cur == IR_BOOL or cur == IR_FLOAT:
            ni += 1
        if vty == IR_INT or vty == IR_BOOL or vty == IR_FLOAT:
            ni += 1
        if ni != 2:
            return "unknown"
    return cur
