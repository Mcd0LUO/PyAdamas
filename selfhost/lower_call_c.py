# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_call_c.py —— R74 从 lower_call.py 尾段切出（原行 1191-1227：
# gen_call 内建/容器调用降级尾段；纯文本切片，<=1200 行硬限）。
# 顺序契约：lower_call.py → lower_call_c.py → lower_call_a.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
        avo: int = gen_expr(m, f, env, argso[0])
        # 返回值是 int：stage0 不 push_temp。
        return e_call_rt(m, f, "pa_ord", IR_INT, [avo])
    if cnm == "chr":
        argsc: list[Node] = maybe_grp(n, "args:")
        if len(argsc) != 1:
            unsup("chr argument count")
        atc: str = expr_type(m, env, argsc[0])
        if atc != IR_INT and atc != IR_BOOL:
            unsup("chr(" + atc + ")")
        avc: int = gen_expr(m, f, env, argsc[0])
        avc = coerce(m, f, avc, atc, IR_INT)
        # 返回值是新串：stage0 只 push_temp（不登记 fresh）。
        rvc: int = e_call_rt(m, f, "pa_chr", IR_STR, [avc])
        rc_temp_push_borrowed(m, f, rvc)
        return rvc
    if cnm == "sorted":
        args8: list[Node] = maybe_grp(n, "args:")
        if len(args8) != 1:
            unsup("sorted argument count")
        st8: str = sorted_input_ty(m, env, args8[0])
        # R73 B13：sorted(str)/sorted(unknown) 按 seq_as_list 物化后的类型排序。
        st8n: str = sorted_norm_ty(st8)
        rev8: int = 0
        keyn8: Node = Node()
        hask8: int = 0
        ig8: int = 0
        while ig8 < len(n.groups):
            gl: str = n.groups[ig8].label
            if gl[0:8] == "keyword " and gl != "args:":
                if gl == "keyword key:":
                    kws8: list[Node] = n.groups[ig8].kids
                    if len(kws8) != 1:
                        unsup("sorted key shape")
                    keyn8 = kws8[0]
                    hask8 = 1
                    ig8 += 1
                    continue
            # R62 T-COV B17：sorted(key=) —— 先按 key 建键表，再 pa_list_sorted_by。
            et8: str = sk_seq_elem_ty(st8n)
            if et8 == "":
                unsup("sorted on " + st8)
            out8: str = st8n
            if ty_is_list_ty(st8n) == 0:
                out8 = "list[" + et8 + "]"
            kinfo8: list[str] = ["unknown", "unknown", "-1", "0"]
            sk_key_info(m, env, keyn8, et8, kinfo8)
            sop8: int = -1
            if kinfo8[2] != "-1":
                sop8 = int(kinfo8[2])
            keys8: int = sk_build_keys(m, f, env, sv8, et8, keyn8, kinfo8[0],
                                       kinfo8[1], sop8, int(kinfo8[3]))
            # stage0 builtin_seq.cpp：key= 路径的 reverse 用 ~kind 编码（负数 =
            # 按键降序，相等键仍按原下标升序），不再排完再 pa_list_reverse。
            kav8: int = seq_sort_kind(kinfo8[0])
            if rev8 == 1:
                kav8 = -kav8 - 1
            kdv8: int = e_const_int(m, f, kav8)
            dcs8: int = e_const_str(m, f, intern_str(m, seq_sort_desc(kinfo8[0])))
            r8k: int = e_call_rt(m, f, "pa_list_sorted_by", out8,
                                 [sv8, keys8, kdv8, dcs8])
            rc_temp_push_borrowed(m, f, r8k)
            return r8k
        kind8: int = 0
        keytxt8: str = ""
        out8b: str = st8n
        if ty_is_list_ty(st8n) == 1:
            kind8 = sorted_kind_ty(st8n)
            keytxt8 = sorted_key_text(st8n)
        elif ty_is_tuple_ty(st8) == 1:
            # R62 T-COV B17：sorted(tuple) —— stage0 seq_as_list 直接把 tuple
            # 交给 pa_sorted_list（运行期 tuple/list 同表示），结果 list[元素]。
            et8t: str = sk_seq_elem_ty(st8)
            if et8t == "":
                unsup("sorted on " + st8)
