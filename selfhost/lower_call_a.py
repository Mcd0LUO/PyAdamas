# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_call_a.py —— selfhost/lower_call.py 尾段（R60 行限再切，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_call.py → lower_call_a.py → lower_call2.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
                if gl != "keyword reverse:":
                    unsup("sorted keyword")
                kv: list[Node] = n.groups[ig8].kids
                if len(kv) != 1:
                    unsup("sorted keyword reverse shape")
                ktxt: str = kv[0].head
                if ktxt == "Constant(True)":
                    rev8 = 1
                elif ktxt == "Constant(False)":
                    rev8 = 0
                else:
                    unsup("sorted reverse value")
            ig8 += 1
        sv8: int = sorted_src_value(m, f, env, args8[0], st8)
        if hask8 == 1:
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
            kind8 = seq_sort_kind(et8t)
            keytxt8 = seq_sort_desc(et8t)
            out8b = "list[" + et8t + "]"
        else:
            unsup("sorted on " + st8)
        if kind8 < 0:
            unsup("sorted on " + st8)
        # stage0 的 pa_sorted_list 第 2 实参 = 元素 kind（见 sorted_kind_ty）；
        # reverse=True 是排序后再发 pa_list_reverse（见 backend 的 sorted 调用序列）。
        kindv8: int = e_const_int(m, f, kind8)
        key8: int = e_const_str(m, f, intern_str(m, keytxt8))
        r8: int = e_call_rt(m, f, "pa_sorted_list", out8b, [sv8, kindv8, key8])
        rc_temp_push_borrowed(m, f, r8)
        if rev8 == 1:
            e_call_rt_void(m, f, "pa_list_reverse", [r8])
        return r8
    fi: int = fn_find(m, cnm)
    if fi <= 0:
        # R57 R-COV：函数值间接调用（局部/全局变量持有 func(...) -> R；
        # stage0 的 IR 形态 = %r = call %callee(args)）。按名直调优先（fn_find）。
        vfty2: str = value_func_ty(m, env, cnm)
        if vfty2 != "":
            fparts2: list[str] = ty_func_parts(vfty2)
            if len(fparts2) < 1:
                unsup("call of non-function value " + cnm)
            wantf: list[str] = fparts2[0:len(fparts2) - 1]
            retf: str = fparts2[len(fparts2) - 1]
            return gen_indirect_value_call(m, f, env, n, fn0, cnm, wantf, retf)
        # R59 T-COV cov-unk：未知签名的函数值（形参退化成 unknown 的回调/
        # 装饰器链）→ 动态调用（stage0 lower_call 的 !info 通用路径）。
        if name_val_ty(m, env, cnm) == "unknown":
            return gen_dyn_unknown_call(m, f, env, n, fn0)
        return gen_builtin_misc(m, f, env, n, cnm)
    ind_res: int = try_indirect_call(m, f, env, n, fn0, cnm, fi)
    if ind_res != -2:
        return ind_res
    # R62 T-COV B12/B13：完整实参绑定（关键字/默认值/*args/**kwargs 打包；
    # 实现见 lower_call2.gen_call_bind，与 stage0 src/lower/call.cpp 同口径）。
    return gen_call_bind(m, f, env, n, fn0, fi, cnm, 0)

# ── 局部名收集（复刻 typecheck hoist_scope_bindings 的遍历顺序）────────────
def hoist_add_target(tg: Node, out: list[str]) -> None:
    hoist_add_target2(tg, out)


def hoist_collect(stmts: list[Node], out: list[str]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign":
                j: int = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        hoist_add_target(st.groups[j].kids[0], out)
                    j += 1
            elif h == "AnnAssign" or h[0:10] == "AugAssign(":
                hoist_add_target(grp(st, "target:")[0], out)
            else:
