# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_builtin3.py —— R60：lower_builtin2.py 尾段按原行序切出（B13 扩展后 >1200 行）。
# 顺序契约：lower_builtin2.py → lower_builtin3.py → lower_expr.py。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译。
# ── R43-SPLIT-HEADER 结束 ──
    ty: str = "list[tuple[int, " + se[0] + "]]"
    v: int = -1
    if len(args) == 2:
        v = e_call_rt(m, f, "pa_enumerate_list_start", ty, [x, estart])
    else:
        v = e_call_rt(m, f, "pa_enumerate_list", ty, [x])
    rc_temp_push_borrowed(m, f, v)
    return v

def gen_reversed_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 builtin_seq.cpp reversed：源物化成 list 后 pa_list_reversed
    # （类 __reversed__ / deque 分支未建模 → fail-closed）。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("reversed() takes exactly one argument")
    se: list[str] = [""]
    # 空 list 字面量实参保持元素洞 list[unknown]（与 enumerate/zip 同口径）。
    x: int = zip_seq_lower(m, f, env, args[0], se)
    ty: str = "list[" + se[0] + "]"
    v: int = e_call_rt(m, f, "pa_list_reversed", ty, [x])
    rc_temp_push_borrowed(m, f, v)
    return v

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
