# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_stmt2.py —— R50：语句降级尾部（raise/generate/store_exc_slot，从 lower_stmt.py 按行序切出第二段）。
# 顺序契约：lower_stmt.py → lower_stmt2.py → lower_mod.py → lower_mod2.py（显式文件列表按序 cat，禁止 glob）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def nested_def_fty(m: IrMod, st: Node) -> str:
    # R57 T-COV covinf：嵌套 def 的 func(...) 类型取 precompute 推断表
    #（缺注解形参/返回已回填），不重解码注解。(名字, 行) 定位（推断期的
    # infer_stmts 早于嵌套 def 的编译，不能按 m.funcs 长度定位）。
    nm: str = head_args(st.head)
    i: int = 0
    while i < len(m.fn_names):
        if m.fn_names[i] == nm and m.fn_lines[i] == st.line:
            return fn_fty(m, i + 1)
        i += 1
    unsup("nested function not precomputed: " + nm)
    return ""


def ir_int_at(s: str, i: int) -> int:
    v: int = 0
    while i < len(s):
        c: str = s[i]
        if c < "0" or c > "9":
            break
        v = v * 10 + (ord(c) - 48)
        i += 1
    return v


def ir_blk_term(b: BBlk) -> int:
    if len(b.insts) == 0:
        return 0
    last: Rec = b.insts[len(b.insts) - 1]
    if last.op == "jump" or last.op == "branch" or last.op == "return":
        return 1
    if last.op == "call.rt" and is_noreturn_rt(last.text) == 1:
        return 1
    return 0


def ir_remap_bb_text(text: str, to_new: list[int]) -> str:
    # IR 文本里的块下标（jump bbN / branch %v, bbA, bbB）按新块序重编。
    if text[0:7] == "jump bb":
        old: int = ir_int_at(text, 7)
        if old + 1 <= len(to_new):
            return "jump bb" + str(to_new[old])
        return text
    if text[0:7] == "branch ":
        p1: int = text.find(", bb")
        if p1 < 0:
            return text
        b1: int = ir_int_at(text, p1 + 4)
        p2: int = text.find(", bb", p1 + 2)
        if p2 < 0:
            return text
        b2: int = ir_int_at(text, p2 + 4)
        return (text[0:p1] + ", bb" + str(to_new[b1]) + ", bb" +
                str(to_new[b2]))
    return text


def ir_relocate_early_fin(f: IrFn) -> None:
    # R75：stage0 删除 relocate_early_fin_blocks（零开销 finally 改由外层
    # lower_finally 承担，不再把 finalbody 内联进早退块）。自举侧保留同名空
    # 实现，只为维持拆分段顶层名字序列（tools/selfhost_split_check.py 口径）。
    return


def raise_cause_v(m: IrMod, f: IrFn, env: Env, c: Node) -> int:
    # stage0 lower_cause：先求 cause 表达式（副作用/求值序），显式 None 用哨兵
    # const.int 1（0 = 省略 from，保留旧 cause）。
    cty: str = expr_type(m, env, c)
    v: int = gen_expr(m, f, env, c)
    if cty == IR_NONE:
        return e_const_int(m, f, 1)
    if cty != "" and cty != "unknown" and is_exc_value_ty(cty) != 1:
        unsup("raise from requires an exception or None")
    return v



def gen_raise(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # stage0 Lowerer::lower_raise：先异常对象、后 cause；富异常实例 / 扁平异常值 /
    # 按注册名抛出三条路径（形状判据见 lower_raise.gen_raise_ctor/_exc_mod）。
    kids: list[Node] = n.kids
    if len(kids) == 0:
        # 裸 raise：直接 pa_[eh_]reraise（当前异常由运行时维护）。
        nm: str = "pa_reraise"
        if f.zc_depth > 0:
            nm = "pa_eh_reraise"
        e_call_rt_void(m, f, nm, [])
        return
    exc: Node = kids[0]
    has_cause: int = 0
    cause: Node = Node()
    if len(kids) > 1:
        has_cause = 1
        cause = kids[1]
    # stage0 的 expr(*r.exc) 会把 cur_line 设成异常表达式节点行。
    m.cur_line = exc.line
    m.expr_line = exc.line
    ty: str = expr_type(m, env, exc)
    # 富异常（自定义异常类有字段/方法）：构造真实例后抛实例。
    cix: int = cls_find(ty)
    if cix >= 0 and CLASSES[cix].is_exc == 1 and CLASSES[cix].rich == 1:
        inst: int = gen_expr(m, f, env, exc)
        if has_cause == 1:
            raise_cause_v(m, f, env, cause)
        nv0: int = e_const_str(m, f, intern_str(m, ty))
        e_call_rt_void(m, f, "pa_raise_instance", [inst, nv0])
        return
    # 扁平异常值：xt 是 Exception，或 xt 是平异常类且名字形态不是异常类名
    # （实例变量）；裸类名/直接构造仍按注册名抛出。
    flat_val: int = 0
    if ty == IR_EXC or is_exc_name(ty) == 1:
        flat_val = 1
    else:
        ciy: int = cls_find(ty)
        if ciy >= 0 and CLASSES[ciy].is_exc == 1 and CLASSES[ciy].rich == 0:
            ctor: Node = exc
            if exc.kind == "CALL":
                fkc: list[Node] = maybe_grp(exc, "func:")
                if len(fkc) == 1:
                    ctor = fkc[0]
            cname_v: list[str] = [""]
            named: int = 0
            if ctor.kind == "LEAF" and ctor.head[0:5] == "Name(":
                named = exc_type_name_self(m, f, head_args(ctor.head), cname_v)
            elif ctor.kind == "BIN" and ctor.head[0:11] == "Attribute(.":
                if pymodcls_exc_of_node(ctor) != "":
                    named = 1
            if named == 0:
                flat_val = 1
    if flat_val == 1:
        gen_raise_ctor(m, f, env, exc, has_cause, cause)
        return
    gen_raise_exc_mod(m, f, env, exc, has_cause, cause)


def store_exc_slot(m: IrMod, f: IrFn, s: int, v: int, ty: str) -> None:
    # stage0 store_slot（堆槽）：retain 一份 → 读旧值 → 写 → dec 旧值。
    retain_elem(m, f, v)
    old: int = e_load_slot(m, f, s, ty)
    e_store_slot(m, f, s, v)
    rc_dec(m, f, old)
