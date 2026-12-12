# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_gen.py —— R59 新增段：B08 生成器最小子集（module 级 def + yield 的
# resume 状态机 / 生成器堆帧 / for-gen 生成器迭代分支）。参考 stage0 src/lower/gen.cpp
# 的 lower_yield/emit_yield 与 gen_suspend.cpp 的 compile_suspendable_function(frame_kind=0)。
# 顺序契约：lower_async2.py → lower_gen.py → lower_closure.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# ── R59 T-COV B08：生成器（yield）最小子集 ──────────────────────────────
# stage0 把「含 yield 的 def」降级成「resume 状态机 + 创建包装」两个函数
#（src/lower/gen_suspend.cpp compile_suspendable_function，frame_kind=0），
# 挂起点发 gen.yield（src/lower/gen.cpp emit_yield），创建包装发 gen.new/gen.set。
# 生成器帧 ABI 与 R57 协程同一条（asm 侧 covasync2 已建模），本段只补 lower 侧。
# 子集边界（其余一律按既有「expr bin Yield」文本 fail-closed，保持 corpus B08 归桶）：
#   * 仅模块级 def；body 必须含 yield；参数限标量域（int/bool/float/u64/None）且已注解；
#   * 返回注解必须是 Generator[Y, ...] / Generator[Y]（ann_ty 已解码成 generator[Y]），
#     Y 限 int/bool/float/None/u64/str；
#   * body 只允许：yield 表达式语句（挂起值可任意表达式，挂起位置只此一种）、
#     标量简单表达式语句、单名标量赋值/标注赋值、`return`（无值）、`pass`、if/else；
#     不含 while/for/yield from（子集外 → yield 处正常 fail-closed）、try/with/raise/
#     delete/match/嵌套 def/class/global/async；
#   * 生成器帧槽限标量域（堆帧槽释放口径未建模时 fail-closed）。


def gen_unsup(msg: str) -> None:
    # 已判定为生成器但形态超出子集：文本前缀保留 corpus_gaps B08 归桶口径。
    unsup("expr bin Yield (generator subset: " + msg + ")")


def gen_decl_elem_ty(rtx: str) -> str:
    # generator[Y] -> Y（只认标量/str/None 元素面；非生成器/复杂元素面返回 ""）。
    if len(rtx) < 12:
        return ""
    if rtx[0:10] != "generator[":
        return ""
    if rtx[len(rtx) - 1:len(rtx)] != "]":
        return ""
    inner: str = rtx[10:len(rtx) - 1]
    if inner == "":
        return ""
    if inner == IR_STR:
        return inner
    if async_scalar_ty(inner) == 1:
        return inner
    return ""


def gen_frame_slot_ok(t: str) -> int:
    # 生成器 resume 帧的槽类型面：标量域（堆槽的 slot_heap/释放口径下一波再建模）。
    if async_scalar_ty(t) == 1:
        return 1
    if t == "unknown":
        return 1
    return 0


def gen_params_ok(n: Node) -> int:
    # 形参面：仅已注解的标量位置形参（varargs/kwonly/kwargs/未注解一律子集外）。
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind != "posonly" and a.kind != "arg":
            return 0
        t: str = hole_ann_safe(a.ann)
        if t == "":
            return 0
        if async_scalar_ty(t) == 0:
            return 0
        i += 1
    return 1


def gen_is_num_ty(t: str) -> int:
    # 数值域（int/bool/float）：join 规则与 stage0 typecheck 的窄子集对齐。
    if t == IR_INT or t == IR_BOOL or t == IR_FLOAT:
        return 1
    return 0


def gen_join_elem(a: str, b: str) -> str:
    # stage0 typecheck join 的窄子集：同类型直通；int/bool/float 数值域按
    # float 优先；u64 与其它类型混合、str/None 与其它类型混合一律 ""（未建模，
    # 语法上仍可定型但生成器元素类型会变成联合/unknown 的单子集外形态）。
    if a == "":
        return b
    if b == "":
        return a
    if a == b:
        return a
    if gen_is_num_ty(a) == 1 and gen_is_num_ty(b) == 1:
        if a == IR_FLOAT or b == IR_FLOAT:
            return IR_FLOAT
        return IR_INT
    return ""


def gen_value_ty(env: Env, e: Node) -> str:
    # 生成器元素类型的窄语法定型（仅用于「注解不是 Generator[...]」时从
    # yield 值推导 generator[Y]）：name/常量/数值算术/布尔/比较/一元/条件式；
    # 其余形态返回 ""（该 def 不按生成器建模，yield 处 fail-closed）。
    if e.kind == "LEAF":
        h: str = e.head
        if h[0:5] == "Name(":
            nm: str = head_args(h)
            vi: int = env.find(nm)
            if vi >= 0:
                return env.tys[vi]
            return ""
        if h[0:9] == "Constant(":
            inner: str = const_inner(h)
            if inner == "True" or inner == "False":
                return IR_BOOL
            if inner == "None":
                return IR_NONE
            if node_has_label(e, "float") == 1:
                return IR_FLOAT
            if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
                return IR_STR
            if len(inner) > 1 and inner[0] == "b":
                return ""
            if inner[0:4] == "big ":
                return ""
            if len(inner) > 3 and inner[len(inner) - 3:] == "u64":
                return "u64"
            return IR_INT
        return ""
    if e.kind != "BIN":
        return ""
    h2: str = e.head
    if h2 == "Compare":
        return IR_BOOL
    if h2[0:8] == "UnaryOp(":
        op2: str = head_args(h2)
        t2: str = gen_value_ty(env, e.kids[0])
        if t2 == "":
            return ""
        if op2 == "not":
            return IR_BOOL
        if op2 == "-" or op2 == "~":
            if t2 == IR_FLOAT and op2 == "-":
                return IR_FLOAT
            if gen_is_num_ty(t2) == 1:
                return IR_INT
        return ""
    if h2[0:6] == "BinOp(":
        op: str = head_args(h2)
        ta: str = gen_value_ty(env, e.kids[0])
        tb: str = gen_value_ty(env, e.kids[1])
        if ta == "" or tb == "":
            return ""
        if op == "+" and ta == IR_STR and tb == IR_STR:
            return IR_STR
        if op != "+" and op != "-" and op != "*" and op != "//" and op != "%" and op != "**":
            return ""
        if gen_is_num_ty(ta) == 1 and gen_is_num_ty(tb) == 1:
            if ta == IR_FLOAT or tb == IR_FLOAT:
                return IR_FLOAT
            return IR_INT
        return ""
    if h2[0:7] == "BoolOp(":
        out: str = ""
        i: int = 0
        while i < len(e.kids):
            t3: str = gen_value_ty(env, e.kids[i])
            if t3 != IR_INT and t3 != IR_BOOL:
                return ""
            if out == "":
                out = t3
            else:
                out = gen_join_elem(out, t3)
                if out == "":
                    return ""
            i += 1
        return out
    if h2 == "IfExp":
        body: list[Node] = maybe_grp(e, "body:")
        orelse: list[Node] = maybe_grp(e, "orelse:")
        if len(body) != 1 or len(orelse) != 1:
            return ""
        tb2: str = gen_value_ty(env, body[0])
        te2: str = gen_value_ty(env, orelse[0])
        if tb2 == "" or te2 == "":
            return ""
        return gen_join_elem(tb2, te2)
    return ""


def gen_ann_collect(env: Env, stmts: list[Node]) -> None:
    # 生成器 body 里的局部标注类型（Y 推导用；语句序无关，同名后者覆盖）。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED" and st.head == "AnnAssign":
            tg: list[Node] = maybe_grp(st, "target:")
            if len(tg) == 1 and tg[0].kind == "LEAF" and tg[0].head[0:5] == "Name(":
                t: str = hole_ann_safe(grp(st, "annotation:")[0])
                if t != "":
                    env.set(head_args(tg[0].head), t)
        elif k == "IF":
            j: int = 0
            while j < len(st.groups):
                if st.groups[j].label != "branch(test):":
                    gen_ann_collect(env, st.groups[j].kids)
                j += 1
        i += 1


def gen_yields_collect(stmts: list[Node], out: list[Node]) -> None:
    # 收集 body 里的 yield 表达式节点（body 白名单已把 yield 限制在 ExprStmt）。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "BIN" and st.head == "ExprStmt":
            v: Node = st.kids[0]
            if v.kind == "BIN" and v.head == "Yield":
                out.append(v)
        elif k == "IF":
            j: int = 0
            while j < len(st.groups):
                if st.groups[j].label != "branch(test):":
                    gen_yields_collect(st.groups[j].kids, out)
                j += 1
        i += 1


def gen_infer_elem_ty(n: Node, body: list[Node]) -> str:
    # 注解不是 Generator[...] 时（如 -> int / 无返回注解），stage0 typecheck 的
    # 生成器元素类型 = 各 yield 值类型的 join。本函数按窄语法定型 + join 复刻；
    # 任何 yield 值定型不出/join 落在子集外都返回 ""（该 def 不按生成器建模）。
    env: Env = Env()
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            t: str = hole_ann_safe(a.ann)
            if t != "":
                env.set(a.name, t)
        i += 1
    gen_ann_collect(env, body)
    ys: list[Node] = []
    gen_yields_collect(body, ys)
    if len(ys) == 0:
        return ""
    out: str = ""
    i = 0
    while i < len(ys):
        y: Node = ys[i]
        t2: str = IR_NONE
        if len(y.kids) > 0:
            t2 = gen_value_ty(env, y.kids[0])
            if t2 == "":
                return ""
        if out == "":
            out = t2
        else:
            j2: str = gen_join_elem(out, t2)
            if j2 == "":
                return ""
            out = j2
        i += 1
    return out


def gen_expr_ok(e: Node) -> int:
    # 标量简单表达式 + 不含 yield（挂起只允许整句位置；send 语义下一波）。
    if gen_expr_has_yield(e) == 1:
        return 0
    if async_simple_expr(e) == 1:
        return 1
    return 0


def gen_expr_has_yield(e: Node) -> int:
    # 表达式子树里是否含 yield/yield from（嵌套 def/class/推导式不算）。
    return cov_has_yield_node(e)


def gen_node_has_await(n: Node) -> int:
    # 表达式子树里是否含 await（普通生成器里 await 是语义错误；本编译器的 canonical
    # 路径没有 typecheck 段，必须在生成器子集判定里显式拒绝，避免发 gen.await）。
    if n.kind == "BIN" and n.head == "Await":
        return 1
    if n.kind == "FUNCDEF" or n.kind == "CLASSDEF" or n.kind == "LAMBDA":
        return 0
    i: int = 0
    while i < len(n.kids):
        if gen_node_has_await(n.kids[i]) == 1:
            return 1
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            if gen_node_has_await(gk[ii]) == 1:
                return 1
            ii += 1
        j += 1
    return 0


def gen_block_ok(stmts: list[Node]) -> int:
    i: int = 0
    while i < len(stmts):
        if gen_stmt_ok(stmts[i]) == 0:
            return 0
        if stmts[i].kind == "BIN" and stmts[i].head == "Return":
            # 同块 return 之后的语句是死代码（stage0 的终结块语义不建模），
            # 子集外 fail-closed（保留该 return 作为块尾）。
            if i + 1 != len(stmts):
                return 0
        i += 1
    return 1


def gen_stmt_ok(st: Node) -> int:
    # 生成器 body 的语句白名单（未列出的语句形态一律子集外，退回 yield 处 fail-closed）。
    k: str = st.kind
    if k == "LEAF":
        if st.head == "Pass":
            return 1
        return 0
    if k == "LABELED":
        h: str = st.head
        if h == "AnnAssign":
            tg: list[Node] = maybe_grp(st, "target:")
            if len(tg) != 1:
                return 0
            if tg[0].kind != "LEAF" or tg[0].head[0:5] != "Name(":
                return 0
            vals: list[Node] = maybe_grp(st, "value:")
            if len(vals) == 0:
                return 1
            return gen_expr_ok(vals[0])
        if h == "Assign":
            ntgt: int = 0
            j: int = 0
            while j < len(st.groups):
                if st.groups[j].label == "target:":
                    ntgt += 1
                    if st.groups[j].kids[0].kind != "LEAF" or st.groups[j].kids[0].head[0:5] != "Name(":
                        return 0
                j += 1
            if ntgt != 1:
                return 0
            vals2: list[Node] = maybe_grp(st, "value:")
            if len(vals2) != 1:
                return 0
            return gen_expr_ok(vals2[0])
        return 0
    if k == "BIN":
        h2: str = st.head
        if h2 == "ExprStmt":
            v: Node = st.kids[0]
            if v.kind == "BIN" and v.head == "Yield":
                # yield 表达式语句：挂起值允许任意可降级表达式，但不允许再嵌套 yield。
                if len(v.kids) > 0:
                    if gen_expr_has_yield(v.kids[0]) == 1:
                        return 0
                    if gen_node_has_await(v.kids[0]) == 1:
                        return 0
                return 1
            if v.kind == "BIN" and v.head == "YieldFrom":
                return 0
            return gen_expr_ok(v)
        if h2 == "Return":
            # 生成器 return 值语义（yield from 的返回值）未建模：只允许裸 return。
            if len(st.kids) == 0:
                return 1
            return 0
        return 0
    if k == "IF":
        j2: int = 0
        while j2 < len(st.groups):
            g: Group = st.groups[j2]
            if g.label == "branch(test):":
                if gen_expr_ok(g.kids[0]) == 0:
                    return 0
            else:
                if gen_block_ok(g.kids) == 0:
                    return 0
            j2 += 1
        return 1
    return 0


def gen_detect(n: Node, top: int, rtx: str) -> str:
    # precompute 期生成器判定：命中返回 generator[Y] 返回类型，否则 ""（退回普通
    # 函数路径，yield 处按既有文本 fail-closed）。必须无副作用：不抛异常。
    if top != 1:
        return ""
    if gen_params_ok(n) == 0:
        return ""
    body: list[Node] = grp(n, "body:")
    if cov_has_yield_block(body) == 0:
        return ""
    y: str = gen_decl_elem_ty(rtx)
    if y == "":
        # 注解不是 Generator[...]（或未注解）：从 yield 值推导元素类型。
        y = gen_infer_elem_ty(n, body)
        if y == "":
            return ""
    if gen_block_ok(body) == 0:
        return ""
    return "generator[" + y + "]"


def gen_yield_dispatch(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # gen_expr 的 BIN 分派入口：Yield 走挂起；YieldFrom 子集外（同 B08 归桶文本）。
    if n.head == "YieldFrom":
        gen_unsup("yield from")
    return gen_yield_expr(m, f, env, n)


def gen_yield_expr(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 gen.cpp lower_yield / emit_yield：值所有权交 out -> 摘异常上下文 ->
    # 清临时栈 -> gen.yield -> 续跑块入口 gen.sent（send 值为 unknown 机器字）。
    if f.is_coro != 1:
        unsup("expr bin Yield outside generator")
    v: int = -1
    vt: str = IR_NONE
    if len(n.kids) > 0:
        v = gen_expr(m, f, env, n.kids[0])
        vt = expr_type(m, env, n.kids[0])
    else:
        v = e_const_none(m, f)
        vt = IR_NONE
    if is_heap(vt):
        rc_inc(m, f, v)
    elif vt == "unknown":
        rc_inc_unknown(m, f, v)
    exc_leave_coro(m, f)
    cleanup_gen_mark(m, f)
    sid: int = f.gen_state_next
    f.gen_state_next += 1
    cont: int = fn_new_block(f, "g.resume")
    f.gen_states.append(sid)
    f.gen_cont.append(cont)
    fn_emit(m, f, "gen.yield", "gen.yield " + vs(v) + ", state=" + str(sid))
    fn_switch(f, cont)
    return fn_def(m, f, "unknown", "gen.sent")


def gen_for_generator(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node, iter_n: Node,
                      ity: str) -> None:
    # stage0 lower_for_seq 的 Generator 分支前半：求值迭代源 + 循环期持有一份引用
    #（新分配值已在临时栈上，借用值补 rc_inc + pa_rc_temp）→ lower_for_gen。
    m.cur_line = n.line
    seq: int = gen_expr(m, f, env, iter_n)
    if fresh_take(f, seq) == 0:
        rc_inc(m, f, seq)
        e_call_rt_void(m, f, "pa_rc_temp", [seq])
        f.rc_pushes += 1
    gen_for_gen(m, f, env, n, tg, seq, ity)


def compile_gen_fn(m: IrMod, n: Node, fi: int) -> None:
    # stage0 compile_suspendable_function(frame_kind=0) 的逐句复刻：先 append resume
    #（fidx），再 append 创建包装（fidx+1）；槽/块/vreg 的分配顺序与 stage0 一致。
    nm: str = m.fn_names[fi - 1]
    fidx: int = m.fn_expected[fi - 1]
    gty: str = m.fn_rets[fi - 1]
    if gen_decl_elem_ty(gty) == "":
        gen_unsup("generator element type " + gty)
    resume: IrFn = IrFn(fidx, nm + "_" + str(fidx) + "$resume", IR_NONE)
    m.funcs.append(resume)
    wrapper: IrFn = IrFn(fidx + 1, nm + "_" + str(fidx), gty)
    m.funcs.append(wrapper)
    # stage0 对协程/生成器统一置 is_generator（语句 mark 抑制/return 钩子同一口径），
    # 本实现复用 R57 协程的 is_coro 钩子（gen_stmt_coro_hook / gen_return_coro_hook）。
    resume.is_coro = 1
    # stage0 的 state id 从 1 起（0 保留给「未启动」的隐式状态）。
    resume.gen_state_next = 1
    entry: int = fn_new_block(resume, "g.entry")
    start: int = fn_new_block(resume, "g.start")
    fn_switch(resume, start)
    pn: list[str] = arg_pos_params(n)
    pt: list[str] = m.fn_params[fi - 1]
    resume.pnames = pn
    env: Env = Env()
    i: int = 0
    while i < len(pn):
        s: int = fn_slot_new(resume, pt[i])
        resume.slot_names[s] = pn[i]
        resume.params.append(s)
        resume.param_ty.append(pt[i])
        env.set(pn[i], pt[i])
        i += 1
    body: list[Node] = grp(n, "body:")
    hn: list[str] = []
    hoist_collect(body, hn)
    gnames: list[str] = []
    collect_global_names(body, gnames)
    if len(gnames) > 0:
        hn2: list[str] = []
        ig: int = 0
        while ig < len(hn):
            isg: int = 0
            jg: int = 0
            while jg < len(gnames):
                if gnames[jg] == hn[ig]:
                    isg = 1
                jg += 1
            if isg == 0:
                hn2.append(hn[ig])
            ig += 1
        hn = hn2
    infer_stmts(m, env, body)
    order: list[str] = um_order(all_names(pn, hn))
    i = 0
    while i < len(order):
        if idx_in_list(order[i], pn) < 0:
            alloc_local_slot(env, resume, order[i])
        i += 1
    # 帧内固定槽：mark -> exc_cur -> exc_top -> exc_tok（stage0 同序）。
    resume.gen_mark_slot = fn_slot_new(resume, IR_INT)
    resume.gen_exc_cur = fn_slot_new(resume, IR_INT)
    resume.gen_exc_top = fn_slot_new(resume, IR_INT)
    resume.gen_exc_tok = fn_slot_new(resume, IR_INT)
    i = 0
    while i < len(resume.slot_ty):
        if gen_frame_slot_ok(resume.slot_ty[i]) == 0:
            gen_unsup("frame slot type " + resume.slot_ty[i])
        i += 1
    gen_stmts(m, resume, env, body)
    # body 降级期可能新分配帧槽（print 标志等）：再校验一次槽类型面。
    i = 0
    while i < len(resume.slot_ty):
        if gen_frame_slot_ok(resume.slot_ty[i]) == 0:
            gen_unsup("frame slot type " + resume.slot_ty[i])
        i += 1
    if not fn_term(resume):
        gen_finish(m, resume, -1, "")
    # close 路径（子集无 with/try/finally 清理块）：统一 close.default。
    close_default: int = fn_new_block(resume, "g.close.default")
    fn_switch(resume, close_default)
    cleanup_gen_mark(m, resume)
    release_heap_slots(m, resume)
    exc_leave_coro(m, resume)
    fn_emit(m, resume, "gen.done", "gen.done")
    # 入口分发（stage0 入口块指令在 body/close 之后发射：vreg 编号因此同序）。
    fn_switch(resume, entry)
    mk: int = e_call_rt(m, resume, "pa_rc_mark", IR_INT, [])
    e_store_slot(m, resume, resume.gen_mark_slot, mk)
    exc_enter_coro(m, resume)
    st_v: int = fn_def(m, resume, IR_INT, "gen.state")
    cl_v: int = fn_def(m, resume, IR_INT, "gen.closing")
    close_disp: int = fn_new_block(resume, "g.close.dispatch")
    normal_disp: int = fn_new_block(resume, "g.dispatch")
    throw_disp: int = fn_new_block(resume, "g.throw.dispatch")
    after_close: int = fn_new_block(resume, "g.not.closing")
    e_branch(m, resume, cl_v, close_disp, after_close)
    fn_switch(resume, after_close)
    exc_v: int = fn_def(m, resume, IR_INT, "gen.exc")
    e_branch(m, resume, exc_v, throw_disp, normal_disp)
    # 正常恢复分发：state == id -> 续跑块，否则落到下一个 g.disp。
    cur: int = normal_disp
    i = 0
    while i < len(resume.gen_states):
        fn_switch(resume, cur)
        cid: int = e_const_int(m, resume, resume.gen_states[i])
        cc: int = e_cmp(m, resume, "eq", st_v, cid)
        nextb: int = fn_new_block(resume, "g.disp")
        e_branch(m, resume, cc, resume.gen_cont[i], nextb)
        cur = nextb
        i += 1
    fn_switch(resume, cur)
    e_jump(m, resume, start)
    # 异常注入分发：生成器的 throw() 在挂起点重抛（本子集无 handler 重挂）。
    tcur: int = throw_disp
    i = 0
    while i < len(resume.gen_states):
        fn_switch(resume, tcur)
        cid2: int = e_const_int(m, resume, resume.gen_states[i])
        cc2: int = e_cmp(m, resume, "eq", st_v, cid2)
        arm: int = fn_new_block(resume, "g.throw.arm")
        nxt: int = fn_new_block(resume, "g.throw.disp")
        e_branch(m, resume, cc2, arm, nxt)
        fn_switch(resume, arm)
        fn_emit(m, resume, "gen.rethrow", "gen.rethrow")
        tcur = nxt
        i += 1
    fn_switch(resume, tcur)
    fn_emit(m, resume, "gen.rethrow", "gen.rethrow")
    # close 分发：本子集无 close 清理块，直接落 close.default。
    fn_switch(resume, close_disp)
    e_jump(m, resume, close_default)
    # 创建包装：槽表与 resume 完全一致（stage0 cw->params/cw->slot_ty 拷贝）。
    i = 0
    while i < len(resume.slot_ty):
        wrapper.slot_ty.append(resume.slot_ty[i])
        wrapper.slot_owned.append(0)
        wrapper.slot_names.append(resume.slot_names[i])
        wrapper.slot_ids.append(i)
        i += 1
    i = 0
    while i < len(resume.params):
        wrapper.params.append(resume.params[i])
        wrapper.param_ty.append(resume.param_ty[i])
        i += 1
    fn_new_block(wrapper, "entry")
    fn_switch(wrapper, 0)
    gidx: int = m.gen_count
    m.gen_count += 1
    gv: int = fn_def(m, wrapper, gty, "gen.new g" + str(gidx))
    i = 0
    while i < len(wrapper.params):
        s2: int = wrapper.params[i]
        t2: str = wrapper.param_ty[i]
        pv: int = e_load_slot(m, wrapper, s2, t2)
        if is_heap(t2):
            rc_inc(m, wrapper, pv)
        elif t2 == "unknown":
            rc_inc_unknown(m, wrapper, pv)
        fn_emit(m, wrapper, "gen.set", "gen.set " + vs(gv) + ", s" + str(s2) + ", " + vs(pv))
        i += 1
    e_return(m, wrapper, gv)
    # asm 侧通道：gen.new 的 n_slots/resume/frame_kind(0) + gcrel 的槽释放种类。
    ks: str = ""
    i = 0
    while i < len(resume.slot_ty):
        kd: int = 0
        sty2: str = resume.slot_ty[i]
        if i == resume.gen_exc_cur:
            kd = 3
        elif i == resume.gen_exc_top:
            kd = 4
        elif is_heap(sty2):
            kd = 1
        elif sty2 == "unknown":
            kd = 2
        if kd != 0:
            if ks != "":
                ks += ","
            ks += str(i) + ":" + str(kd)
        i += 1
    m.gen_meta.append(str(len(resume.slot_ty)) + "|" + str(fidx) + "|0|" + ks)


def gen_funcdef_gen_hook(m: IrMod, f: IrFn, n: Node, nm: str, fi: int,
                         fidx: int) -> None:
    # 模块级生成器 def：编译 resume+包装，函数值指向包装（stage0 同口径）。
    if f.idx != 0:
        gen_unsup("nested generator function")
    compile_gen_fn(m, n, fi)
    gfty: str = ty_func(m.fn_params[fi - 1], m.fn_rets[fi - 1])
    gfv: int = e_func_addr(m, f, fidx + 1, gfty)
    gi: int = gfind(m, nm)
    if gi < 0:
        unsup("function global not found: " + nm)
    store_global(m, f, gi, gfv)


# ── R60 T-COV covasync3：跨挂起 vreg 溢出（stage0 lower/gen_spill.cpp 移植）──
# resume 每次被调用都重建 C 栈帧：await/yield 之后栈上的 vreg 值就没了。续跑块的
# live-in 就是「挂起期间必须继续活着」的值——挂起前 retain 一份写进堆帧槽，恢复后
# 装回 vreg 并交给临时栈。槽在帧体降级之后分配（stage0 同序：形参槽/命名局部槽/
# mark/exc 固定槽/体内临时槽之后），因此槽号与 stage0 逐字节一致。
# 失效分析口径同 C++：块内 use/def + 挂起块的后继记为续跑块 + 支配集过滤（只溢出
# 「定义块支配挂起点」的 vreg；降低期 vreg 不是 SSA，后置块可能复用编号）。
def spill_vregs_of(text: str) -> list[int]:
    out: list[int] = []
    i: int = 0
    while i < len(text):
        if text[i] == "%":
            j: int = i + 1
            num: int = 0
            got: int = 0
            while j < len(text) and text[j] >= "0" and text[j] <= "9":
                num = num * 10 + ord(text[j]) - 48
                got = 1
                j += 1
            if got == 1:
                out.append(num)
                i = j
                continue
        i += 1
    return out


def spill_reads(r: Rec) -> list[int]:
    # 指令读的 vreg：有 dst 时只看 `=` 右侧（左侧是定义）；无 dst 的全算读。
    text: str = r.text
    if r.dst >= 0:
        p: int = text.find("=")
        if p >= 0:
            text = text[p + 1:]
    return spill_vregs_of(text)


def spill_bbs(text: str) -> list[int]:
    # 文本里的全部 `bbN` 块引用（jump/branch 目标）。
    out: list[int] = []
    i: int = 0
    while i + 1 < len(text):
        if text[i] == "b" and text[i + 1] == "b":
            j: int = i + 2
            num: int = 0
            got: int = 0
            while j < len(text) and text[j] >= "0" and text[j] <= "9":
                num = num * 10 + ord(text[j]) - 48
                got = 1
                j += 1
            if got == 1:
                out.append(num)
            i = j
            continue
        i += 1
    return out


def spill_state_of(text: str) -> int:
    # `gen.await %v, state=K` / `gen.yield %v, state=K` 的状态号。
    p: int = text.find("state=")
    if p < 0:
        return -1
    i: int = p + 6
    num: int = 0
    got: int = 0
    while i < len(text) and text[i] >= "0" and text[i] <= "9":
        num = num * 10 + ord(text[i]) - 48
        got = 1
        i += 1
    if got == 0:
        return -1
    return num


def spill_rec(op: str, text: str, dst: int, typ: str) -> Rec:
    r: Rec = Rec()
    r.op = op
    r.text = text
    r.dst = dst
    r.typ = typ
    r.line = 0
    return r


def spill_slot_index(vs: list[int], sls: list[int], v: int) -> int:
    i: int = 0
    while i < len(vs):
        if vs[i] == v:
            return sls[i]
        i += 1
    return -1


def spill_across_suspends(m: IrMod, f: IrFn) -> None:
    nb: int = len(f.blocks)
    nv: int = f.nv
    if nb == 0 or nv == 0 or len(f.gen_states) == 0:
        return
    use: list[list[int]] = []
    defd: list[list[int]] = []
    b: int = 0
    while b < nb:
        u: list[int] = []
        d: list[int] = []
        k: int = 0
        while k < nv:
            u.append(0)
            d.append(0)
            k += 1
        insts: list[Rec] = f.blocks[b].insts
        ii: int = 0
        while ii < len(insts):
            r: Rec = insts[ii]
            reads: list[int] = spill_reads(r)
            j: int = 0
            while j < len(reads):
                v0: int = reads[j]
                if v0 < nv and d[v0] == 0:
                    u[v0] = 1
                j += 1
            if r.dst >= 0 and r.dst < nv:
                d[r.dst] = 1
            ii += 1
        use.append(u)
        defd.append(d)
        b += 1
    succ: list[list[int]] = []
    b = 0
    while b < nb:
        ss: list[int] = []
        insts = f.blocks[b].insts
        if len(insts) == 0:
            if b + 1 < nb:
                ss.append(b + 1)
            succ.append(ss)
            b += 1
            continue
        last: Rec = insts[len(insts) - 1]
        if last.op == "jump":
            tg: list[int] = spill_bbs(last.text)
            if len(tg) > 0:
                ss.append(tg[0])
        elif last.op == "branch":
            tg2: list[int] = spill_bbs(last.text)
            if len(tg2) > 0:
                ss.append(tg2[0])
            if len(tg2) > 1:
                ss.append(tg2[1])
        elif last.op == "gen.yield" or last.op == "gen.await":
            sid: int = spill_state_of(last.text)
            k2: int = 0
            while k2 < len(f.gen_states):
                if f.gen_states[k2] == sid:
                    ss.append(f.gen_cont[k2])
                k2 += 1
        elif last.op == "return" or last.op == "gen.rethrow" or last.op == "gen.done":
            pass
        else:
            if b + 1 < nb:
                ss.append(b + 1)
        succ.append(ss)
        b += 1
    pred: list[list[int]] = []
    b = 0
    while b < nb:
        ps: list[int] = []
        s: int = 0
        while s < nb:
            k3: int = 0
            while k3 < len(succ[s]):
                if succ[s][k3] == b:
                    ps.append(s)
                k3 += 1
            s += 1
        pred.append(ps)
        b += 1
    dom: list[list[int]] = []
    b = 0
    while b < nb:
        row: list[int] = []
        d2: int = 0
        while d2 < nb:
            if b == 0 and d2 != 0:
                row.append(0)
            elif b != 0:
                row.append(1)
            else:
                row.append(1)
            d2 += 1
        dom.append(row)
        b += 1
    changed: int = 1
    while changed == 1:
        changed = 0
        b = 1
        while b < nb:
            nd: list[int] = []
            d3: int = 0
            while d3 < nb:
                nd.append(1)
                d3 += 1
            if len(pred[b]) > 0:
                p: int = 0
                while p < len(pred[b]):
                    pp: int = pred[b][p]
                    d3 = 0
                    while d3 < nb:
                        if dom[pp][d3] == 0:
                            nd[d3] = 0
                        d3 += 1
                    p += 1
            nd[b] = 1
            if nd != dom[b]:
                dom[b] = nd
                changed = 1
            b += 1
    live_in: list[list[int]] = []
    live_out: list[list[int]] = []
    b = 0
    while b < nb:
        li: list[int] = []
        lo: list[int] = []
        v: int = 0
        while v < nv:
            li.append(0)
            lo.append(0)
            v += 1
        live_in.append(li)
        live_out.append(lo)
        b += 1
    changed = 1
    while changed == 1:
        changed = 0
        b = nb - 1
        while b >= 0:
            out: list[int] = []
            v = 0
            while v < nv:
                out.append(0)
                v += 1
            s2: int = 0
            while s2 < len(succ[b]):
                ss2: int = succ[b][s2]
                v = 0
                while v < nv:
                    if live_in[ss2][v] == 1:
                        out[v] = 1
                    v += 1
                s2 += 1
            inn: list[int] = []
            v = 0
            while v < nv:
                val: int = use[b][v]
                if out[v] == 1 and defd[b][v] == 0:
                    val = 1
                inn.append(val)
                v += 1
            if out != live_out[b] or inn != live_in[b]:
                live_out[b] = out
                live_in[b] = inn
                changed = 1
            b -= 1
    spill_vs: list[int] = []
    spill_sl: list[int] = []
    b = 0
    while b < nb:
        insts = f.blocks[b].insts
        if len(insts) == 0:
            b += 1
            continue
        last = insts[len(insts) - 1]
        if last.op != "gen.yield" and last.op != "gen.await":
            b += 1
            continue
        sid = spill_state_of(last.text)
        c: int = -1
        k4: int = 0
        while k4 < len(f.gen_states):
            if f.gen_states[k4] == sid:
                c = f.gen_cont[k4]
            k4 += 1
        if c < 0 or c >= nb:
            b += 1
            continue
        live: list[int] = []
        v = 0
        while v < nv:
            if live_in[c][v] == 1:
                defined: int = 0
                d4: int = 0
                while d4 < nb and defined == 0:
                    if dom[b][d4] == 1:
                        dins: list[Rec] = f.blocks[d4].insts
                        kk: int = 0
                        while kk < len(dins):
                            if dins[kk].dst == v:
                                defined = 1
                                break
                            kk += 1
                    d4 += 1
                if defined == 1:
                    live.append(v)
            v += 1
        post: list[Rec] = []
        j2: int = 0
        while j2 < len(live):
            v2: int = live[j2]
            ty: str = f.vtypes[v2]
            slot: int = spill_slot_index(spill_vs, spill_sl, v2)
            if slot < 0:
                slot = fn_slot_new(f, ty)
                spill_vs.append(v2)
                spill_sl.append(slot)
            ld: Rec = spill_rec("load.slot", vs(v2) + " = load.slot s" + str(slot), v2, ty)
            post.append(ld)
            if is_heap(ty) == 1:
                post.append(spill_rec("call.rt",
                                      "_ = call.rt pa_rc_temp(" + vs(v2) + ")", -1, ""))
                z: int = f.nv
                f.nv += 1
                f.vtypes.append(IR_INT)
                post.append(spill_rec("const.int", vs(z) + " = const.int 0", z, IR_INT))
                post.append(spill_rec("store.slot", "store.slot s" + str(slot) +
                                      ", " + vs(z), -1, ""))
            elif ty == "unknown":
                post.append(spill_rec("call.rt", "_ = call.rt pa_rc_temp_unknown(" +
                                      vs(v2) + ")", -1, ""))
            j2 += 1
        if len(post) > 0:
            old: list[Rec] = f.blocks[c].insts
            merged: list[Rec] = []
            k5: int = 0
            while k5 < len(post):
                merged.append(post[k5])
                k5 += 1
            k5 = 0
            while k5 < len(old):
                merged.append(old[k5])
                k5 += 1
            f.blocks[c].insts = merged
        if len(live) == 0:
            b += 1
            continue
        cleanup_pos: int = -1
        i2: int = len(insts) - 2
        while i2 >= 0:
            r2: Rec = insts[i2]
            if r2.op == "call.rt" and r2.text.find("pa_rc_cleanup") >= 0:
                cleanup_pos = i2
                break
            i2 -= 1
        at: int = cleanup_pos
        if at < 0:
            at = len(insts) - 1
        pre: list[Rec] = []
        j3: int = 0
        while j3 < len(live):
            v3: int = live[j3]
            ty2: str = f.vtypes[v3]
            slot2: int = spill_slot_index(spill_vs, spill_sl, v3)
            if is_heap(ty2) == 1:
                pre.append(spill_rec("call.rt", "_ = call.rt pa_rc_inc(" + vs(v3) + ")",
                                     -1, ""))
            elif ty2 == "unknown":
                pre.append(spill_rec("call.rt", "_ = call.rt pa_rc_inc_unknown(" +
                                     vs(v3) + ")", -1, ""))
            pre.append(spill_rec("store.slot", "store.slot s" + str(slot2) + ", " +
                                 vs(v3), -1, ""))
            j3 += 1
        merged2: list[Rec] = []
        k6: int = 0
        while k6 < at:
            merged2.append(insts[k6])
            k6 += 1
        k6 = 0
        while k6 < len(pre):
            merged2.append(pre[k6])
            k6 += 1
        while at < len(insts):
            merged2.append(insts[at])
            at += 1
        f.blocks[b].insts = merged2
        b += 1
