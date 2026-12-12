# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_async.py —— R57 新增段：async/await 最小协程子集（lower gen.* 状态机、
# asyncio run/sleep、gen 元数据侧通道；从 lower_mod2/lower_base 尾部切出保各自 <=1200 行）。
# 顺序契约：lower_mod2.py → lower_async.py → lower_closure.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# R57 T-COV async：生成器/协程元数据池（gen.new 的 n_slots/resume/frame_kind
# 与 gcrel 槽种类；每生成器一行 "<n_slots>|<resume_fidx>|<frame_kind>|<slot>:<kind>,..."）。
GEN_META_POOL: list[str] = []
# 每函数一标志（下标 = IR 函数下标）：1 = resume 函数（gen 帧 ABI），0 = 普通。
GEN_FUNC_POOL: list[int] = []


def lower_gen_meta() -> list[str]:
    out: list[str] = []
    i: int = 0
    while i < len(GEN_META_POOL):
        out.append(GEN_META_POOL[i])
        i += 1
    return out


def lower_gen_func_flags() -> list[int]:
    out: list[int] = []
    i: int = 0
    while i < len(GEN_FUNC_POOL):
        out.append(GEN_FUNC_POOL[i])
        i += 1
    return out

# ── R57 T-COV async/await（B07 最小子集）──────────────────────────────
# 背景：stage0 把 async def 降级成「resume 状态机 + 创建包装」两个函数
#（src/lower/gen_suspend.cpp compile_suspendable_function），挂起点用 gen.* IR
# op（gen.new/gen.set/gen.state/gen.closing/gen.exc/gen.sent/gen.await/
# gen.done/gen.rethrow），见 docs/arch/128-r57-covasync2-b07-async.md。
# 本段只建模可证明的最小子集（其余一律 fail-closed 到 "async function"，
# 保持 corpus_gaps 的 B07 归桶口径）：
#   * 模块级 async def（async 方法/嵌套 async 不建模）；
#   * 体内无 try/with/finally/for/while/yield/raise/delete/match/嵌套 def/class；
#   * 形参与返回是标量域（int/bool/float/u64/None；堆形参/堆返回不建模）；
#   * await 只出现在「整句位置」：表达式语句 / 单名赋值 RHS / return /
#     print(...) 的直接实参；awaitable 只接受模块级协程调用或 asyncio.sleep；
#   * asyncio 只建模 run/sleep（native asyncio 成员，stage0 call_asyncio.cpp）。
# 跨挂起活跃值的 spill（stage0 spill_across_suspends）不在子集内：上述位置
# 形态下活值都在帧槽（局部变量），续跑块 live-in 为空，不需要 spill。


def async_unsup() -> None:
    # 归桶口径：未建模的 async 形态保持 R56 首错文本（corpus_gaps B07 规则）。
    unsup("async function")


def coroutine_inner(t: str) -> str:
    # "coroutine[T]" -> "T"（非协程返回 ""）。
    if t[0:10] == "coroutine[" and t[len(t) - 1:len(t)] == "]":
        return t[10:len(t) - 1]
    return ""


def ty_is_coroutine(t: str) -> int:
    if t == "coroutine" or t[0:10] == "coroutine[":
        return 1
    return 0


def await_result_ty(t: str) -> str:
    # stage0：await 的静态类型 = 协程元素类型；unknown 保持 unknown。
    inner: str = coroutine_inner(t)
    if inner != "":
        return inner
    if t == "unknown" or t == "":
        return "unknown"
    async_unsup()
    return "unknown"


def async_scalar_ty(t: str) -> int:
    # 本子集的标量域（堆类型不建模：堆形参/堆局部/堆返回的槽释放口径未复刻）。
    if t == IR_INT or t == IR_BOOL or t == IR_FLOAT or t == IR_NONE:
        return 1
    if t == "u64":
        return 1
    return 0


def async_awaitable_ok(e: Node) -> None:
    # await 的操作数只接受：模块级协程函数的直接调用 / asyncio.sleep(...)。
    if e.kind != "CALL":
        async_unsup()
    fk: list[Node] = grp(e, "func:")
    if len(fk) != 1:
        async_unsup()
    fn0: Node = fk[0]
    if fn0.kind == "BIN" and fn0.head[0:11] == "Attribute(.":
        amod: str = mod_node_module(fn0.kids[0])
        if amod != "asyncio":
            async_unsup()
        member: str = fn0.head[11:len(fn0.head) - 1]
        if member != "sleep":
            async_unsup()
        return
    if fn0.kind == "LEAF" and fn0.head[0:5] == "Name(":
        # 名字解析（是否协程）在降级时按全局类型再确认（gen_await 的类型检查）。
        return
    async_unsup()


def async_simple_expr(e: Node) -> int:
    # 非 await 的「简单标量表达式」白名单（不产生堆值/协程）：常量（非 str/
    # bytes）、名字、算术/比较/布尔/一元/条件表达式、print(...) 调用。
    if e.kind == "LEAF":
        h: str = e.head
        if h[0:5] == "Name(":
            return 1
        if h[0:9] == "Constant(":
            inner: str = const_inner(h)
            if inner == "None" or inner == "True" or inner == "False":
                return 1
            if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
                return 0
            if len(inner) > 1 and inner[0] == "b":
                return 0
            return 1
        return 0
    if e.kind == "SEQ":
        return 0
    if e.kind == "CALL":
        fk: list[Node] = grp(e, "func:")
        if len(fk) != 1:
            return 0
        fn0: Node = fk[0]
        if fn0.kind != "LEAF" or fn0.head != "Name(print)":
            return 0
        args: list[Node] = maybe_grp(e, "args:")
        i: int = 0
        while i < len(args):
            if async_simple_expr(args[i]) == 0:
                return 0
            i += 1
        return 1
    if e.kind == "BIN":
        h = e.head
        if h[0:11] == "Attribute(." or h == "Subscript":
            return 0
        if h == "Await" or h[0:7] == "Yield(" or h == "YieldFrom":
            return 0
        if h[0:9] == "JoinedStr":
            return 0
    i = 0
    while i < len(e.kids):
        if async_simple_expr(e.kids[i]) == 0:
            return 0
        i += 1
    i = 0
    while i < len(e.groups):
        j: int = 0
        while j < len(e.groups[i].kids):
            if async_simple_expr(e.groups[i].kids[j]) == 0:
                return 0
            j += 1
        i += 1
    return 1


def async_check_await(e: Node) -> None:
    # await 必须占满一个表达式位置（整句/赋值 RHS/return 值/print 实参）。
    if e.kind == "BIN" and e.head == "Await":
        async_awaitable_ok(e.kids[0])
        return
    async_unsup()


def async_check_value(e: Node) -> None:
    # 允许 await 的位置：值本身是 Await，或简单标量表达式。
    if e.kind == "BIN" and e.head == "Await":
        async_awaitable_ok(e.kids[0])
        return
    if async_simple_expr(e) == 0:
        async_unsup()


def async_check_stmt(st: Node) -> None:
    k: str = st.kind
    if k == "LABELED":
        h: str = st.head
        if h == "Assign":
            vals: list[Node] = grp(st, "value:")
            tg: Node = grp(st, "target:")[0]
            if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
                async_unsup()
            async_check_value(vals[0])
            return
        if h == "AnnAssign":
            tg2: Node = grp(st, "target:")[0]
            if tg2.kind != "LEAF" or tg2.head[0:5] != "Name(":
                async_unsup()
            tgty: str = ann_ty(grp(st, "annotation:")[0])
            if async_scalar_ty(tgty) == 0:
                async_unsup()
            vv: list[Node] = maybe_grp(st, "value:")
            if len(vv) > 0:
                async_check_value(vv[0])
            return
        async_unsup()
    if k == "BIN":
        if st.head == "ExprStmt":
            v: Node = st.kids[0]
            if v.kind == "BIN" and v.head == "Await":
                async_awaitable_ok(v.kids[0])
                return
            if v.kind == "CALL":
                fk: list[Node] = grp(v, "func:")
                if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head == "Name(print)":
                    args: list[Node] = maybe_grp(v, "args:")
                    i: int = 0
                    while i < len(args):
                        if args[i].kind == "BIN" and args[i].head == "Await":
                            async_awaitable_ok(args[i].kids[0])
                        elif async_simple_expr(args[i]) == 0:
                            async_unsup()
                        i += 1
                    return
            async_unsup()
        if st.head == "Return":
            if len(st.kids) > 0:
                async_check_value(st.kids[0])
            return
        async_unsup()
    if k == "LEAF":
        if st.head == "Pass":
            return
        async_unsup()
    if k == "IF":
        i: int = 0
        while i < len(st.groups):
            g: Group = st.groups[i]
            if g.label == "branch(test):":
                if async_simple_expr(g.kids[0]) == 0:
                    async_unsup()
            else:
                j: int = 0
                while j < len(g.kids):
                    async_check_stmt(g.kids[j])
                    j += 1
            i += 1
        return
    async_unsup()


def async_body_ok(n: Node) -> None:
    # async def 的最小可用子集校验（fail-closed 统一报 "async function"）。
    r: str = ret_ty(n)
    if async_scalar_ty(r) == 0:
        async_unsup()
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            t: str = ann_ty(a.ann)
            if async_scalar_ty(t) == 0:
                async_unsup()
        i += 1
    body: list[Node] = grp(n, "body:")
    i = 0
    while i < len(body):
        async_check_stmt(body[i])
        i += 1


def cleanup_gen_mark(m: IrMod, f: IrFn) -> None:
    # stage0 Lowerer::cleanup_gen_mark：临时栈水位从帧槽读回后 cleanup。
    if f.gen_mark_slot < 0:
        return
    mv: int = e_load_slot(m, f, f.gen_mark_slot, IR_INT)
    rc_cleanup(m, f, mv)


def exc_enter_coro(m: IrMod, f: IrFn) -> None:
    # stage0 Lowerer::exc_enter（gen_suspend 版）：把本帧的异常上下文挂上。
    c: int = e_slot_addr(m, f, f.gen_exc_cur)
    t: int = e_slot_addr(m, f, f.gen_exc_top)
    tok: int = e_call_rt(m, f, "pa_exc_enter", IR_INT, [c, t])
    e_store_slot(m, f, f.gen_exc_tok, tok)


def exc_leave_coro(m: IrMod, f: IrFn) -> None:
    c: int = e_slot_addr(m, f, f.gen_exc_cur)
    t: int = e_slot_addr(m, f, f.gen_exc_top)
    tok: int = e_load_slot(m, f, f.gen_exc_tok, IR_INT)
    e_call_rt_void(m, f, "pa_exc_leave", [c, t, tok])


def gen_finish(m: IrMod, f: IrFn, v: int, rty: str) -> None:
    # stage0 Lowerer::gen_finish：返回值交接 -> 清临时栈 -> 释放帧槽 -> 摘异常
    # 上下文 -> gen.done（无返回值时 gen.done 不带操作数）。
    if v >= 0 and is_heap(rty):
        rc_inc(m, f, v)
    cleanup_gen_mark(m, f)
    release_heap_slots(m, f)
    exc_leave_coro(m, f)
    if v >= 0:
        fn_emit(m, f, "gen.done", "gen.done " + vs(v))
    else:
        fn_emit(m, f, "gen.done", "gen.done")


def gen_await(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 Lowerer::lower_await + suspend_on_awaitable：
    #   awaitable 所有权交给 out -> 摘异常上下文 -> 清临时栈 -> gen.await ->
    #   续跑块入口 gen.sent（事件循环把结果引用转进来）。
    if f.is_coro != 1:
        async_unsup()
    aw: Node = n.kids[0]
    wt: str = expr_type(m, env, aw)
    if ty_is_coroutine(wt) == 0 and wt != "unknown":
        async_unsup()
    wv: int = gen_expr(m, f, env, aw)
    if is_heap(wt):
        rc_inc(m, f, wv)
    elif wt == "unknown":
        rc_inc_unknown(m, f, wv)
    exc_leave_coro(m, f)
    cleanup_gen_mark(m, f)
    sid: int = f.gen_state_next
    f.gen_state_next += 1
    cont: int = fn_new_block(f, "g.await")
    f.gen_states.append(sid)
    f.gen_cont.append(cont)
    fn_emit(m, f, "gen.await", "gen.await " + vs(wv) + ", state=" + str(sid))
    fn_switch(f, cont)
    rt: str = await_result_ty(wt)
    return fn_def(m, f, rt, "gen.sent")


def asyncio_run_ret_ty(cty: str) -> str:
    # stage0 call_asyncio.cpp：run 的结果类型 = 协程元素类型；unknown/float 退化成
    # unknown（float 结果按机器字位模式返回，不能当 float 值解释）。
    inner: str = coroutine_inner(cty)
    if inner == "":
        return "unknown"
    if inner == IR_FLOAT or inner == "unknown":
        return "unknown"
    return inner


def asyncio_attr_ret(m: IrMod, env: Env, n: Node) -> str:
    # asyncio.<member>(...) 的静态结果类型（非 asyncio 调用返回 ""）。
    fk: list[Node] = grp(n, "func:")
    if len(fk) != 1:
        return ""
    fn0: Node = fk[0]
    if fn0.kind != "BIN" or fn0.head[0:11] != "Attribute(.":
        return ""
    amod: str = mod_node_module(fn0.kids[0])
    if amod != "asyncio":
        return ""
    member: str = fn0.head[11:len(fn0.head) - 1]
    if member == "sleep":
        return "coroutine[None]"
    if member == "run":
        args: list[Node] = maybe_grp(n, "args:")
        if len(args) != 1:
            unsup("asyncio.run() takes exactly one coroutine")
        return asyncio_run_ret_ty(expr_type(m, env, args[0]))
    unsup("asyncio." + member + "() (B07 最小子集：run/sleep)")
    return ""


def gen_asyncio_call(m: IrMod, f: IrFn, env: Env, n: Node, member: str) -> int:
    # stage0 call_asyncio.cpp 的 run/sleep 两条专路径（逐指令同形）。
    if member == "run":
        args: list[Node] = maybe_grp(n, "args:")
        if len(args) != 1:
            unsup("asyncio.run() takes exactly one coroutine")
        cty: str = expr_type(m, env, args[0])
        rty: str = asyncio_run_ret_ty(cty)
        v: int = gen_expr(m, f, env, args[0])
        r: int = e_call_rt(m, f, "pa_asyncio_run", rty, [v])
        if is_heap(rty):
            rc_temp_push(m, f, r)
        return r
    if member == "sleep":
        args = maybe_grp(n, "args:")
        if len(args) != 1:
            unsup("asyncio.sleep() takes exactly one argument")
        sty: str = expr_type(m, env, args[0])
        sv: int = gen_expr(m, f, env, args[0])
        sv = coerce(m, f, sv, sty, IR_FLOAT)
        r2: int = e_call_rt(m, f, "pa_asyncio_sleep", "coroutine[None]", [sv])
        rc_temp_push(m, f, r2)
        return r2
    unsup("asyncio." + member + "() (B07 最小子集：run/sleep)")
    return -1


def compile_async_fn(m: IrMod, n: Node, fi: int) -> None:
    # stage0 compile_suspendable_function 的最小协程版：先 append resume（fidx），
    # 再 append 创建包装（fidx+1）；槽/块/vreg 的分配顺序与 stage0 逐条一致。
    nm: str = m.fn_names[fi - 1]
    fidx: int = m.fn_expected[fi - 1]
    cty: str = m.fn_rets[fi - 1]
    art: str = coroutine_inner(cty)
    if art == "":
        async_unsup()
    resume: IrFn = IrFn(fidx, nm + "_" + str(fidx) + "$resume", IR_NONE)
    m.funcs.append(resume)
    wrapper: IrFn = IrFn(fidx + 1, nm + "_" + str(fidx), cty)
    m.funcs.append(wrapper)
    resume.is_coro = 1
    resume.gen_async_result = art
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
    gen_stmts(m, resume, env, body)
    if not fn_term(resume):
        gen_finish(m, resume, -1, "")
    # close 路径（本子集无 with/try/finally 清理块）：统一 close.default。
    close_default: int = fn_new_block(resume, "g.close.default")
    fn_switch(resume, close_default)
    cleanup_gen_mark(m, resume)
    release_heap_slots(m, resume)
    exc_leave_coro(m, resume)
    fn_emit(m, resume, "gen.done", "gen.done")
    # 入口分发（stage0 入口块指令在 body/close 之后发射：vreg 编号同序）。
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
    # 异常注入分发：挂起点重抛（本子集无 handler 重挂/委托）。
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
    gv: int = fn_def(m, wrapper, cty, "gen.new g" + str(gidx))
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
    # asm 侧通道：gen.new 的 n_slots/resume/frame_kind + gcrel 的槽释放种类。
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
    m.gen_meta.append(str(len(resume.slot_ty)) + "|" + str(fidx) + "|1|" + ks)


# ── R57 T-COV async：lower_mod 钩子体（提取到段尾保持 lower_mod <=1200 行）──
def gen_stmt_coro_hook(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    cpush0: int = f.rc_pushes
    gen_stmt_inner(m, f, env, n)
    if f.rc_pushes != cpush0 and not fn_term(f):
        cleanup_gen_mark(m, f)


def gen_return_coro_hook(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    rv0: int = -1
    rty0: str = ""
    if len(n.kids) > 0:
        rv0 = gen_expr(m, f, env, n.kids[0])
        rty0 = f.vtypes[rv0]
        if rv0 >= 0 and f.gen_async_result != "":
            rv0 = coerce(m, f, rv0, rty0, f.gen_async_result)
            rty0 = f.vtypes[rv0]
    if rv0 >= 0:
        rs0: int = fn_slot_new(f, rty0)
        e_store_slot(m, f, rs0, rv0)
        rv0 = e_load_slot(m, f, rs0, rty0)
    gen_finish(m, f, rv0, rty0)


def gen_funcdef_async_hook(m: IrMod, f: IrFn, n: Node, nm: str,
                           fi: int, fidx: int) -> None:
    if f.idx != 0:
        unsup("nested async function")
    compile_async_fn(m, n, fi)
    afty: str = ty_func(m.fn_params[fi - 1], m.fn_rets[fi - 1])
    afv: int = e_func_addr(m, f, fidx + 1, afty)
    agi: int = gfind(m, nm)
    if agi < 0:
        unsup("function global not found: " + nm)
    store_global(m, f, agi, afv)


def asyncio_attr_try(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    # asyncio.<member>(...) 调用分派：返回 vreg；非 asyncio attribute 返回 -2。
    if fn0.kind != "BIN" or fn0.head[0:11] != "Attribute(.":
        return -2
    amod: str = mod_node_module(fn0.kids[0])
    if amod != "asyncio":
        return -2
    return gen_asyncio_call(m, f, env, n, fn0.head[11:len(fn0.head) - 1])
