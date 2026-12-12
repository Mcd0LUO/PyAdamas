# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_builtin3.py —— R60：lower_builtin2.py 尾段按原行序切出（B13 扩展后 >1200 行）。
# 顺序契约：lower_builtin2.py → lower_builtin3.py → lower_expr.py。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译。
# ── R43-SPLIT-HEADER 结束 ──
    a: int = gen_expr(m, f, env, args[0])
    b: int = gen_expr(m, f, env, args[1])
    na: int = e_len(m, f, a)
    nb: int = e_len(m, f, b)
    n_slot: int = fn_slot_new(f, IR_INT)
    na_slot: int = fn_slot_new(f, IR_INT)
    nb_slot: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, na_slot, na)
    e_store_slot(m, f, nb_slot, nb)
    pick_a: int = fn_new_block(f, "for.zip.a")
    pick_b: int = fn_new_block(f, "for.zip.b")
    after: int = fn_new_block(f, "for.zip.min")
    lt: int = e_cmp(m, f, "lt", na, nb)
    e_branch(m, f, lt, pick_a, pick_b)
    fn_switch(f, pick_a)
    e_store_slot(m, f, n_slot, na)
    e_jump(m, f, after)
    fn_switch(f, pick_b)
    e_store_slot(m, f, n_slot, nb)
    e_jump(m, f, after)
    fn_switch(f, after)
    idx: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, idx, e_const_int(m, f, 0))
    acp: int = -1
    bcp: int = -1
    if aty == IR_STR:
        acp = fn_slot_new(f, IR_INT)
        aoff: int = fn_slot_new(f, IR_INT)
        e_slot_addr(m, f, acp)
        e_slot_addr(m, f, aoff)
        e_store_slot(m, f, acp, e_const_int(m, f, -1))
        e_store_slot(m, f, aoff, e_const_int(m, f, 0))
    if bty == IR_STR:
        bcp = fn_slot_new(f, IR_INT)
        boff: int = fn_slot_new(f, IR_INT)
        e_slot_addr(m, f, bcp)
        e_slot_addr(m, f, boff)
        e_store_slot(m, f, bcp, e_const_int(m, f, -1))
        e_store_slot(m, f, boff, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "for.zip.cond")
    body: int = fn_new_block(f, "for.zip.body")
    incr: int = fn_new_block(f, "for.zip.incr")
    end: int = fn_new_block(f, "for.zip.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if len(og) > 0:
        orelse = fn_new_block(f, "for.zip.else")
    pushes_before_loop: int = f.rc_pushes
    loop_mark: list[int] = rc_mark_emit(m, f)
    e_jump(m, f, cond)
    fn_switch(f, cond)
    m.cur_line = n.line
    cv: int = e_load_slot(m, f, idx, IR_INT)
    limit: int = e_load_slot(m, f, n_slot, IR_INT)
    cc: int = e_cmp(m, f, "lt", cv, limit)
    e_branch(m, f, cc, body, orelse)
    fn_switch(f, body)
    rc_cleanup(m, f, loop_mark[0])
    iv: int = e_load_slot(m, f, idx, IR_INT)
    eva: int = 0
    evb: int = 0
    if aty == IR_STR:
        acur: int = e_slot_addr(m, f, acp)
        eva = e_call_rt(m, f, "pa_str_char_at_cursor", IR_STR, [a, iv, acur])
        rc_temp_push_borrowed(m, f, eva)
    else:
        eva = e_index_get(m, f, a, iv, ea)
    if bty == IR_STR:
        bcur: int = e_slot_addr(m, f, bcp)
        evb = e_call_rt(m, f, "pa_str_char_at_cursor", IR_STR, [b, iv, bcur])
        rc_temp_push_borrowed(m, f, evb)
    else:
        evb = e_index_get(m, f, b, iv, eb)
    gen_assign_to(m, f, env, tg.kids[0], eva, ea)
    gen_assign_to(m, f, env, tg.kids[1], evb, eb)
    ea_tc: str = enum_expr_elem_ty(aty)
    eb_tc: str = enum_expr_elem_ty(bty)
    if tg.kids[0].kind == "LEAF" and tg.kids[0].head[0:5] == "Name(":
        env.set(head_args(tg.kids[0].head), ea_tc)
    if tg.kids[1].kind == "LEAF" and tg.kids[1].head[0:5] == "Name(":
        env.set(head_args(tg.kids[1].head), eb_tc)
    f.loops_end.append(end)
    f.loops_cont.append(incr)
    f.loops_ck.append(len(f.ck_kind))
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
    f.loops_ck.pop()
    if not fn_term(f):
        e_jump(m, f, incr)
    fn_switch(f, incr)
    rc_cleanup(m, f, loop_mark[0])
    iv2: int = e_load_slot(m, f, idx, IR_INT)
    one: int = e_const_int(m, f, 1)
    iv3: int = e_bin(m, f, "add", iv2, one)
    e_store_slot(m, f, idx, iv3)
    e_jump(m, f, cond)
    fn_switch(f, orelse)
    if len(og) > 0:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)
    rc_cleanup(m, f, loop_mark[0])
    if f.rc_pushes == pushes_before_loop:
        rc_mark_erase(f, loop_mark)


def try_for_pair_special(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node,
                         iter_n: Node) -> int:
    # for <2 名元组目标> in enumerate(...) / zip(...) 的分派：
    #   1 = 已按 stage0 快路径或「物化 + 通用循环」降级；0 = 不归此路径。
    if tg.kind != "SEQ" or tg.head != "Tuple" or len(tg.kids) != 2:
        return 0
    if iter_n.kind != "CALL":
        return 0
    fk: list[Node] = maybe_grp(iter_n, "func:")
    if len(fk) != 1 or fk[0].kind != "LEAF" or fk[0].head[0:5] != "Name(":
        return 0
    bnm: str = head_args(fk[0].head)
    if bnm != "enumerate" and bnm != "zip":
        return 0
    if call_has_keywords(iter_n) == 1:
        return 0
    if builtin_name_free(m, f, bnm) == 0:
        return 0
    args: list[Node] = maybe_grp(iter_n, "args:")
    if bnm == "enumerate":
        if len(args) == 2:
            st: str = expr_type(m, env, args[1])
            if st != IR_INT and st != IR_BOOL:
                return 0
        if len(args) == 1:
            sty: str = expr_type(m, env, args[0])
            if countable_ty(sty) == 1:
                if ty_is_dict_ty(sty) == 1 or sty[0:4] == "set[":
                    unsup("for-enumerate over dict/set (迭代守卫未建模)")
                gen_for_enum(m, f, env, n, tg, iter_n)
                return 1
        ity: str = expr_type(m, env, iter_n)
        if ty_is_list_ty(ity) == 1:
            # 2 参形态 stage0 走通用物化循环（tuple 目标解包）。
            gen_for_seq(m, f, env, n, tg, iter_n, 0)
            return 1
        return 0
    if len(args) == 2:
        aty: str = expr_type(m, env, args[0])
        bty: str = expr_type(m, env, args[1])
        if countable_ty(aty) == 1 and countable_ty(bty) == 1:
            if (ty_is_dict_ty(aty) == 1 or aty[0:4] == "set[" or
                    ty_is_dict_ty(bty) == 1 or bty[0:4] == "set["):
                unsup("for-zip over dict/set (迭代守卫未建模)")
            gen_for_zip(m, f, env, n, tg, iter_n)
            return 1
    ity2: str = expr_type(m, env, iter_n)
    if ty_is_list_ty(ity2) == 1:
        gen_for_seq(m, f, env, n, tg, iter_n, 0)
        return 1
    return 0


def for_pair_target_tys(m: IrMod, env: Env, iter_n: Node, ity: str) -> list[str]:
    # for <2 名元组目标> in enumerate/zip(...) 的逐元素静态类型（探测用；
    # 推断/槽定型阶段 f 还不存在，只用模块级 fn/global 判「内建未被遮蔽」）。
    out: list[str] = []
    if iter_n.kind == "CALL":
        fk: list[Node] = maybe_grp(iter_n, "func:")
        if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head[0:5] == "Name(":
            bnm: str = head_args(fk[0].head)
            args: list[Node] = maybe_grp(iter_n, "args:")
            free: int = 1
            if fn_find(m, bnm) > 0 or gfind(m, bnm) >= 0:
                free = 0
            if free == 1 and bnm == "enumerate":
                if len(args) == 1:
                    sty: str = expr_type(m, env, args[0])
                    if countable_ty(sty) == 1:
                        out.append(IR_INT)
                        out.append(enum_for_elem_ty(sty))
                        return out
                if len(args) >= 1:
                    out.append(IR_INT)
                    if args[0].kind == "SEQ" and args[0].head == "List" and len(args[0].kids) == 0:
                        out.append("unknown")
                    else:
                        out.append(enum_expr_elem_ty(expr_type(m, env, args[0])))
                    return out
            if free == 1 and bnm == "zip" and len(args) == 2:
                aty: str = expr_type(m, env, args[0])
                bty: str = expr_type(m, env, args[1])
                if countable_ty(aty) == 1 and countable_ty(bty) == 1:
                    out.append(enum_for_elem_ty(aty))
                    out.append(enum_for_elem_ty(bty))
                    return out
    if ty_is_tuple_ty(ity) == 1:
        ets: list[str] = tuple_elem_tys(ity)
        if len(ets) == 2:
            out.append(ets[0])
            out.append(ets[1])
    return out


def gen_dict_pairs_call(m: IrMod, f: IrFn, env: Env, n: Node,
                        argsd: list[Node], tyd: str) -> int:
    # R60 B13：dict(可迭代的 (k, v) 对)：stage0 builtin dict 的 DictFromPairs 形态
    # (seq, hash_key_kind, own_key, own_val, hslot, eslot)；类键的
    # __hash__/__eq__ vcall 槽未建模 → fail-closed。
    ktd2: str = dict_key_ty(tyd)
    vtd2: str = dict_val_ty(tyd)
    if ktd2 == "" or vtd2 == "":
        unsup("dict() pair element type")
    if ty_is_cls(ktd2) == 1 or pymodcls_is_ty(ktd2) == 1:
        unsup("dict() from pairs with class key (__hash__ 槽未建模)")
    sed: list[str] = [""]
    xsd: int = seq_as_list_lower(m, f, env, argsd[0], sed)
    kkd2: int = 9 if ktd2 == "big" else key_kind_of(ktd2)
    ad1: int = e_const_int(m, f, kkd2)
    ad2: int = e_const_int(m, f, own_kind_of(ktd2))
    ad3: int = e_const_int(m, f, own_kind_of(vtd2))
    ad4: int = e_const_int(m, f, -1)
    ad5: int = e_const_int(m, f, -1)
    dpd: int = e_call_rt(m, f, "pa_dict_from_pairs", tyd,
                         [xsd, ad1, ad2, ad3, ad4, ad5])
    rc_temp_push_borrowed(m, f, dpd)
    return dpd
