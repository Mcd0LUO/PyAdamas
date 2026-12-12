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
            return ty_func(m.fn_params[i], m.fn_rets[i])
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
    # stage0 lower.cpp relocate_early_fin_blocks：把 fin.early 块挪到函数末尾
    # （所有 EH 区间之外），重编块下标；无终结符的旧块按原 fallthrough 补 jump。
    moves: list[int] = f.early_fin_blocks
    if len(moves) == 0:
        return
    n: int = len(f.blocks)
    moved: list[int] = []
    i: int = 0
    while i < n:
        moved.append(0)
        i += 1
    i = 0
    while i < len(moves):
        b: int = moves[i]
        if b >= 0 and b < n:
            moved[b] = 1
        i += 1
    order: list[int] = []
    i = 0
    while i < n:
        if moved[i] == 0:
            order.append(i)
        i += 1
    i = 0
    while i < len(moves):
        b = moves[i]
        if b >= 0 and b < n:
            order.append(b)
        i += 1
    if len(order) != n or len(order) == 0 or order[0] != 0:
        while len(f.early_fin_blocks) > 0:
            f.early_fin_blocks.pop()
        return
    to_new: list[int] = []
    i = 0
    while i < n:
        to_new.append(-1)
        i += 1
    i = 0
    while i < n:
        to_new[order[i]] = i
        i += 1
    nb: list[BBlk] = []
    i = 0
    while i < n:
        nb.append(f.blocks[order[i]])
        i += 1
    f.blocks = nb
    i = 0
    while i < n:
        b2: BBlk = f.blocks[i]
        j: int = 0
        while j < len(b2.insts):
            r2: Rec = b2.insts[j]
            if r2.op == "jump" or r2.op == "branch":
                r2.text = ir_remap_bb_text(r2.text, to_new)
            j += 1
        if ir_blk_term(b2) == 0:
            oldi: int = order[i]
            if oldi + 1 < n:
                want: int = to_new[oldi + 1]
                if want != i + 1:
                    jr: Rec = Rec()
                    jr.op = "jump"
                    jr.text = "jump bb" + str(want)
                    b2.insts.append(jr)
        i += 1
    while len(f.early_fin_blocks) > 0:
        f.early_fin_blocks.pop()


def raise_cause_v(m: IrMod, f: IrFn, env: Env, c: Node) -> int:
    # stage0 lower_raise：cause 先求值（None → const.int 0；其余必须是异常值）。
    cty: str = expr_type(m, env, c)
    if cty == IR_NONE:
        return e_const_int(m, f, 0)
    if is_exc_value_ty(cty) != 1:
        unsup("raise from requires an exception or None")
    return gen_expr(m, f, env, c)


def gen_raise(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    kids: list[Node] = n.kids
    # handler 体里登记的内联 finally 体：显式/裸 raise 前都要先跑一遍
    #（CPython 语义；stage0 exc_raise.cpp）。
    fi: int = find_cleanup(f, "fin")
    if len(kids) == 0:
        if fi >= 0:
            emit_cleanup_exits(m, f, env, fi)
        nm: str = "pa_reraise"
        if f.zc_depth > 0:
            nm = "pa_eh_reraise"
        e_call_rt_void(m, f, nm, [])
        return
    if fi >= 0:
        emit_cleanup_exits(m, f, env, fi)
    exc: Node = kids[0]
    # R57 R-COV：raise ... from ...（stage0 先求 cause，再按 exc 类型分派；
    # 富异常/多参分支里 cause 求值后丢弃 —— 逐字复刻 stage0 行为）。
    has_cause: int = 0
    cause: int = 0
    if len(kids) > 1:
        has_cause = 1
        cause = raise_cause_v(m, f, env, kids[1])
    # stage0 的 expr(*r.exc) 会把 cur_line 设成异常表达式节点行（finally 体内联
    # 会改掉 cur_line，这里复位）。
    m.cur_line = exc.line
    m.expr_line = exc.line
    if exc.kind == "CALL":
        fk: list[Node] = maybe_grp(exc, "func:")
        if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head[0:5] == "Name(":
            cname: str = head_args(fk[0].head)
            cix: int = cls_find(cname)
            if cix >= 0 and CLASSES[cix].is_exc == 1 and CLASSES[cix].rich == 1:
                # 富异常：构造真实例后抛实例（stage0 RaiseInstance）。
                inst: int = gen_construct(m, f, env, CLASSES[cix], exc)
                nv: int = e_const_str(m, f, intern_str(m, cname))
                e_call_rt_void(m, f, "pa_raise_instance", [inst, nv])
                return
            if is_exc_name(cname) == 1:
                gen_raise_ctor(m, f, env, exc, cname, has_cause, cause)
                return
            if cix >= 0:
                if CLASSES[cix].is_exc == 1:
                    # R55 cover2：平自定义异常类按名抛出（stage0 exc_raise.cpp
                    # 的模块异常类分支：msg 先求值，再发 type 常量）。
                    gen_raise_exc_mod(m, f, env, exc, cname, has_cause, cause)
                    return
                unsup("raise of non-exception class " + cname)
        if len(fk) == 1:
            # R48：raise queue.Full("msg") —— 模块扁平异常按异常名 + 消息抛
            #（stage0 exc_raise.cpp：msg 先求值，type 后发，pa_[eh_]raise(type,msg)）。
            en0: str = pymodcls_exc_of_node(fk[0])
            if en0 != "":
                gen_raise_exc_mod(m, f, env, exc, en0, has_cause, cause)
                return
    if exc.kind == "BIN" and exc.head[0:11] == "Attribute(.":
        en1: str = pymodcls_exc_of_node(exc)
        if en1 != "":
            gen_raise_exc_mod(m, f, env, exc, en1, has_cause, cause)
            return
    # 裸异常类名（无调用）：raise MyError / raise ValueError from None —— stage0
    # 的 name 分支：msg 缺省 const.str ""，按名抛；带 cause 时构造异常值再抛。
    if exc.kind == "LEAF" and exc.head[0:5] == "Name(":
        nm2: str = head_args(exc.head)
        if is_exc_name(nm2) == 1:
            gen_raise_exc_mod(m, f, env, exc, nm2, has_cause, cause)
            return
        cix2: int = cls_find(nm2)
        if cix2 >= 0 and CLASSES[cix2].is_exc == 1:
            if CLASSES[cix2].rich == 1:
                unsup("raise of a rich exception class name")
            gen_raise_exc_mod(m, f, env, exc, nm2, has_cause, cause)
            return
    ty: str = expr_type(m, env, exc)
    if is_exc_value_ty(ty) == 1:
        v: int = gen_expr(m, f, env, exc)
        cv: int = cause
        if has_cause == 0:
            cv = e_const_int(m, f, 0)
        e_call_rt_void(m, f, raise_rt_name(f), [v, cv])
        return
    cix3: int = cls_find(ty)
    if cix3 >= 0 and CLASSES[cix3].is_exc == 1 and CLASSES[cix3].rich == 1:
        # 富异常实例值：raise e（静态类型 = 富异常类）。
        v2: int = gen_expr(m, f, env, exc)
        nv2: int = e_const_str(m, f, intern_str(m, ty))
        e_call_rt_void(m, f, "pa_raise_instance", [v2, nv2])
        return
    unsup("raise requires an exception instance (got " + ty + ")")


def store_exc_slot(m: IrMod, f: IrFn, s: int, v: int, ty: str) -> None:
    # stage0 store_slot（堆槽）：retain 一份 → 读旧值 → 写 → dec 旧值。
    retain_elem(m, f, v)
    old: int = e_load_slot(m, f, s, ty)
    e_store_slot(m, f, s, v)
    rc_dec(m, f, old)
