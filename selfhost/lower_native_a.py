# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_native_a.py —— R74 从 lower_native.py 尾段切出（原行 1191-1204：
# deque/range 长度与 rng-首参成员余项；纯文本切片，<=1200 行硬限）。
# 顺序契约：lower_native.py → lower_native_a.py → lower_native2.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
        if len(args) != 0:
            unsup("deque.copy 实参数")
        recv8: int = gen_expr(m, f, env, fn0.kids[0])
        v8: int = e_call_rt(m, f, "pa_deque_copy", "collections.deque", [recv8])
        rc_temp_push_borrowed(m, f, v8)
        return v8
    unsup("原生模块类 collections.deque 没有方法 " + attr)
    return -1
def seq_len_gen(m: IrMod, f: IrFn, env: Env, an: Node, ty: str) -> int:
    # len(range)/len(deque) 的 rt 直调（stage0 builtin_seq）。
    v: int = gen_expr(m, f, env, an)
    if ty == "collections.deque":
        return e_call_rt(m, f, "pa_deque_len", IR_INT, [v])
    return e_call_rt(m, f, "pa_range_len", IR_INT, [v])


def mod_scan_extra(st: Node, i: int, mod: str, name: str) -> int:
    if mod != "sys" and mod != "json":
        return 0
    bind: str = name
    if i < len(st.imp_names):
        bind = st.imp_names[i]
    if mod == "sys" and name == "argv":
        mod_glob_add(bind, "list[str]")
        return 1
    if mod != "json" or (name != "parse" and name != "stringify"):
        return 0
    mod_glob_add(bind, "func(str) -> unknown" if name == "parse" else "func(unknown) -> str")
    MOD_IMP_FN_N.append(bind)
    MOD_IMP_FN_M.append(mod)
    MOD_IMP_FN_F.append(name)
    return 1
