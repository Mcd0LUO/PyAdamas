# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_call_c.py —— R74 从 lower_call.py 尾段切出（原行 1191-1227：
# gen_call 内建/容器调用降级尾段；纯文本切片，<=1200 行硬限）。
# 顺序契约：lower_call.py → lower_call_c.py → lower_call_a.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
    if cnm == "repr":
        args7: list[Node] = maybe_grp(n, "args:")
        if len(args7) != 1:
            unsup("repr argument count")
        rt7: str = expr_type(m, env, args7[0])
        if ty_is_tuple_ty(rt7) == 1:
            # R73 B17：repr(tuple) = str(tuple)（stage0 builtin_text.cpp tuple_text）。
            rv7t: int = gen_expr(m, f, env, args7[0])
            return tuple_repr_v(m, f, rv7t, rt7)
        if pymodcls_by_ty(rt7) >= 0:
            # R48：repr(模块类实例) → vcall __repr__。
            return pymodcls_dunder_str(m, f, env, args7[0], rt7, "__repr__")
        if rt7 == "unknown":
            # R49：repr(unknown) → pa_repr_any（字符串带引号）。
            rv7u: int = gen_expr(m, f, env, args7[0])
            r7u: int = e_call_rt(m, f, "pa_repr_any", IR_STR, [rv7u])
            rc_temp_push_borrowed(m, f, r7u)
            return r7u
        if rt7 == "big":
            # R56 covunk：stage0 repr(big) = pa_big_str + push_temp（与 str 同形）。
            rv7b: int = gen_expr(m, f, env, args7[0])
            r7b: int = e_call_rt(m, f, "pa_big_str", IR_STR, [rv7b])
            rc_temp_push(m, f, r7b)
            return r7b
        if rt7[0:5] == "type[":
            # R71 B06：repr(类对象) = pa_class_repr（stage0 convert_to ClassObj 分支）。
            rv7k: int = gen_expr(m, f, env, args7[0])
            r7k: int = e_call_rt(m, f, "pa_class_repr", IR_STR, [rv7k])
            rc_temp_push_borrowed(m, f, r7k)
            return r7k
        if rt7 == IR_INT or rt7 == IR_BOOL or rt7 == "u64" or rt7 == IR_FLOAT:
            # R56 covunk：stage0 convert_to(标量→Str) = convert %v ; str + push_temp。
            rv7n: int = gen_expr(m, f, env, args7[0])
            r7n: int = explicit_convert(m, f, rv7n, rt7, IR_STR)
            rc_temp_push(m, f, r7n)
            return r7n
        if lg_on() == 1 and (ty_is_list_ty(rt7) == 1 or ty_is_dict_ty(rt7) == 1 or
                             rt7 == "bytes"):
            # R59 m4-parity：lang_gaps 下静态容器/bytes 的 repr 走运行期探针
            # （stage0 builtin_text.cpp 的 lang_gaps 分支；dataclass 合成 __repr__
            # 的字段 repr 用）：list/dict → pa_repr_any，bytes → pa_repr_bytes。
            rv7c: int = gen_expr(m, f, env, args7[0])
            fn7: str = "pa_repr_any"
            if rt7 == "bytes":
                fn7 = "pa_repr_bytes"
            r7c: int = e_call_rt(m, f, fn7, IR_STR, [rv7c])
            rc_temp_push(m, f, r7c)
            return r7c
        lci7: int = cls_find(rt7)
        if lg_on() == 1 and lci7 >= 0:
            # R59 fix：repr(用户类实例) = vcall __repr__（stage0 expr_dunder.cpp；
            # dataclass 合成使该槽必然存在；无 __repr__ 仍 fail-closed）。
            mi7: int = cls_method_find(CLASSES[lci7], "__repr__")
            if mi7 < 0:
                unsup("repr on " + rt7 + " without __repr__")
            rv7r: int = gen_expr(m, f, env, args7[0])
            r7r: int = e_vcall(m, f, CLASSES[lci7].method_slots[mi7], IR_STR, [rv7r])
            rc_temp_push(m, f, r7r)
            return r7r
        if ty_is_tuple_ty(rt7) == 1:
            # stage0 builtin_text.cpp：repr(tuple) → tuple_text。
            return gen_tuple_text(m, f, env, args7[0], rt7)
        if rt7 != IR_STR:
            unsup("repr on " + rt7)
        rv7: int = gen_expr(m, f, env, args7[0])
        r7: int = e_call_rt(m, f, "pa_repr_str", IR_STR, [rv7])
        rc_temp_push_borrowed(m, f, r7)
        return r7
    if cnm == "format":
        # R37 G13：format(v[, spec]) → pa_fmt_*(v, spec)（def_heap：写槽 take）。
        argsf: list[Node] = maybe_grp(n, "args:")
        if len(argsf) == 1:
            return format_one_arg(m, f, env, argsf[0])
        if len(argsf) != 2:
            unsup("format argument count")
        atf: str = expr_type(m, env, argsf[0])
        stf: str = expr_type(m, env, argsf[1])
        if stf != IR_STR:
            unsup("format spec type " + stf)
        fnf: str = fmt_fn_for(atf)
        vf: int = gen_expr(m, f, env, argsf[0])
        sf: int = gen_expr(m, f, env, argsf[1])
        rf: int = e_call_rt(m, f, fnf, IR_STR, [vf, sf])
        rc_temp_push(m, f, rf)
        return rf
    if cnm == "ord":
        argso: list[Node] = maybe_grp(n, "args:")
        if len(argso) != 1:
            unsup("ord argument count")
        ato: str = expr_type(m, env, argso[0])
        if ato != IR_STR:
            unsup("ord(" + ato + ")")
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
