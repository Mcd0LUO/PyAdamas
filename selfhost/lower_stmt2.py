# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_stmt2.py —— R50：语句降级尾部（raise/generate/store_exc_slot，从 lower_stmt.py 按行序切出第二段）。
# 顺序契约：lower_stmt.py → lower_stmt2.py → lower_mod.py → lower_mod2.py（显式文件列表按序 cat，禁止 glob）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def gen_raise(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    kids: list[Node] = n.kids
    # handler 体里登记的内联 finally 体：显式/裸 raise 前都要先跑一遍
    #（CPython 语义；stage0 exc_raise.cpp）。
    fi: int = find_cleanup(f, "fin")
    if len(kids) == 0:
        if len(n.kids) > 1:
            unsup("raise from")
        if fi >= 0:
            emit_cleanup_exits(m, f, env, fi)
        nm: str = "pa_reraise"
        if f.zc_depth > 0:
            nm = "pa_eh_reraise"
        e_call_rt_void(m, f, nm, [])
        return
    if len(kids) > 1:
        unsup("raise from")
    if fi >= 0:
        emit_cleanup_exits(m, f, env, fi)
    exc: Node = kids[0]
    if exc.kind == "CALL":
        fk: list[Node] = maybe_grp(exc, "func:")
        if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head[0:5] == "Name(":
            cname: str = head_args(fk[0].head)
            if is_exc_name(cname) == 1:
                gen_raise_ctor(m, f, env, exc, cname)
                return
        if len(fk) == 1:
            # R48：raise queue.Full("msg") —— 模块扁平异常按异常名 + 消息抛
            #（stage0 exc_raise.cpp：msg 先求值，type 后发，pa_[eh_]raise(type,msg)）。
            en0: str = pymodcls_exc_of_node(fk[0])
            if en0 != "":
                gen_raise_exc_mod(m, f, env, exc, en0)
                return
    if exc.kind == "BIN" and exc.head[0:11] == "Attribute(.":
        en1: str = pymodcls_exc_of_node(exc)
        if en1 != "":
            gen_raise_exc_mod(m, f, env, exc, en1)
            return
    ty: str = expr_type(m, env, exc)
    if ty != IR_EXC:
        unsup("raise requires an exception instance (got " + ty + ")")
    v: int = gen_expr(m, f, env, exc)
    c0: int = e_const_int(m, f, 0)
    e_call_rt_void(m, f, raise_rt_name(f), [v, c0])


def store_exc_slot(m: IrMod, f: IrFn, s: int, v: int) -> None:
    # stage0 store_slot（堆槽）：retain 一份 → 读旧值 → 写 → dec 旧值。
    retain_elem(m, f, v)
    old: int = e_load_slot(m, f, s, IR_EXC)
    e_store_slot(m, f, s, v)
    rc_dec(m, f, old)
