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
