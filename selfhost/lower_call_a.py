# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_call_a.py —— selfhost/lower_call.py 尾段（R60 行限再切，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_call.py → lower_call_a.py → lower_call2.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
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
    return gen_call_bind(m, f, env, n, fn0, fi, cnm)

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
