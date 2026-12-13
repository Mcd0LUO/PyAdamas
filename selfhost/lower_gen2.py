# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_gen2.py —— R60 新增段：生成器扩展（循环 body 接线在 lower_stmt/
# lower_for_cls；本段承载元素类型两阶段/gen.yield 挂起原语/yield from 序列形态/
# list(gen)·next(gen)·send 调用面/生成器方法 compile 对）。为保 lower_gen.py <=1200
# 行硬限按原行序切出（纯文本切片，无逻辑改动）。
# 顺序契约：lower_gen.py → lower_gen2.py → lower_closure.py（各 harness 用显式文件列表按序 cat）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def fresh_has(f: IrFn, v: int) -> int:
    # stage0 fresh_vregs.count(v)：只查询不取走（move_fresh 留给后续 store）。
    i: int = 0
    while i < len(f.fresh):
        if f.fresh[i] == v:
            return 1
        i += 1
    return 0

def gen_iter_elem_ty(m: IrMod, env: Env, itn: Node) -> str:
    # 生成器 body 里 for 循环变量的窄类型推断（Y 推导用）：range→int、
    # 内建容器/str/bytes/生成器→元素类型、已知生成器函数调用→元素类型。
    if itn.kind == "CALL":
        fk: list[Node] = maybe_grp(itn, "func:")
        if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head == "Name(range)":
            return IR_INT
        if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head[0:5] == "Name(":
            fi: int = fn_find(m, head_args(fk[0].head))
            if fi > 0:
                rt0: str = m.fn_rets[fi - 1]
                el0: str = generator_elem_ty(rt0)
                if el0 != "":
                    return el0
        return ""
    if itn.kind == "LEAF" and itn.head[0:5] == "Name(":
        vi: int = env.find(head_args(itn.head))
        if vi < 0:
            return ""
        t: str = env.tys[vi]
        if t == IR_STR:
            return IR_STR
        if t == "bytes":
            return IR_INT
        if t == "unknown":
            return "unknown"
        if ty_is_list_ty(t) == 1:
            li: str = list_inner_ty(t)
            if li != "":
                return li
        el1: str = generator_elem_ty(t)
        if el1 != "":
            return el1
        if ty_is_tuple_ty(t) == 1:
            ets: list[str] = tuple_elem_tys(t)
            if len(ets) > 0:
                return ets[0]
        return ""
    if itn.kind == "LEAF" and itn.head[0:9] == "Constant(":
        inner: str = const_inner(itn.head)
        if len(inner) > 1 and inner[0] == "b" and (inner[1] == chr(34) or inner[1] == chr(39)):
            return IR_INT
        if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
            return IR_STR
        return ""
    if itn.kind == "SEQ" and (itn.head == "List" or itn.head == "Tuple"):
        out: str = ""
        i: int = 0
        while i < len(itn.kids):
            t0: str = gen_value_ty(env, itn.kids[i])
            if t0 == "":
                return ""
            if out == "":
                out = t0
            else:
                out = gen_join_elem(out, t0)
                if out == "":
                    return ""
            i += 1
        return out
    if itn.kind == "CALL":
        # range()/已知生成器函数调用由上面的 CALL 分支处理；其它调用不定型。
        return ""
    return ""

def gen_infer_elem_ty_env(m: IrMod, env: Env, body: list[Node]) -> str:
    # 已知局部环境（形参/self）时的 Y 推导主体：收集局部类型 + join 各 yield 值
    # （yield from 取委托源元素类型）。
    gen_ann_collect(m, env, body)
    ys: list[Node] = []
    gen_yields_collect(body, ys)
    if len(ys) == 0:
        return ""
    out: str = ""
    i = 0
    while i < len(ys):
        y: Node = ys[i]
        t2: str = IR_NONE
        if y.head == "YieldFrom":
            # yield from：委托源的元素类型（stage0 typecheck 把 yield from 的
            # 产出类型并入生成器元素 join）。
            if len(y.kids) < 1:
                return ""
            t2 = gen_iter_elem_ty(m, env, y.kids[0])
            if t2 == "":
                return ""
        elif len(y.kids) > 0:
            t2 = gen_value_ty(env, y.kids[0])
            if t2 == "":
                # R73 T-COV B08：yield 值定不出类型 -> stage0 typecheck 的 join 口径
                # 是 unknown（生成器元素类型 generator[unknown]），不再整函数放弃。
                t2 = "unknown"
        if out == "":
            out = t2
        else:
            j2: str = gen_join_elem(out, t2)
            if j2 == "":
                # 不可 join（如 int + str）：stage0 join = unknown。
                out = "unknown"
            else:
                out = j2
        i += 1
    return out

def gen_for_src_ok(itn: Node) -> int:
    # 生成器 body 里 for 迭代源的白名单：range(1~3 个简单实参，步长须常量)
    # 或任意简单标量表达式（str/list/generator 名字等，由降级期按类型分流）。
    if itn.kind == "CALL":
        fk: list[Node] = maybe_grp(itn, "func:")
        if len(fk) != 1:
            return 0
        if fk[0].kind == "LEAF" and fk[0].head == "Name(range)":
            args: list[Node] = maybe_grp(itn, "args:")
            if len(args) < 1 or len(args) > 3:
                return 0
            i: int = 0
            while i < len(args):
                if gen_expr_ok(args[i]) == 0:
                    return 0
                i += 1
            if len(args) == 3:
                if args[2].kind != "LEAF" or args[2].head[0:9] != "Constant(":
                    return 0
            return 1
    return gen_expr_ok(itn)

def gen_yfrom_src_ok(itn: Node) -> int:
    # yield from 委托源：序列字面量（list/tuple 元素简单）/ bytes/str 常量，
    # 或普通简单表达式（名字/range()/生成器调用等）。
    if itn.kind == "SEQ" and (itn.head == "List" or itn.head == "Tuple"):
        i: int = 0
        while i < len(itn.kids):
            if gen_expr_ok(itn.kids[i]) == 0:
                return 0
            i += 1
        return 1
    if itn.kind == "LEAF" and itn.head[0:9] == "Constant(":
        inner: str = const_inner(itn.head)
        if len(inner) > 1 and inner[0] == "b" and (inner[1] == chr(34) or inner[1] == chr(39)):
            return 1
        if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
            return 1
        return 0
    return gen_expr_ok(itn)

def refine_genexpr_y(m: IrMod, i: int) -> None:
    node: Node = m.fn_nodes[i]
    env: Env = Env()
    pn: list[str] = abi_param_names(node)
    pt: list[str] = m.fn_params[i]
    k: int = 0
    while k < len(pn) and k < len(pt):
        if pt[k] == "":
            return
        env.set(pn[k], pt[k])
        k += 1
    y: str = gen_infer_elem_ty_env(m, env, grp(node, "body:"))
    if y != "" and y != "unknown":
        m.fn_rets[i] = "generator[" + y + "]"
        m.fn_call_rets[i] = m.fn_rets[i]


def gen_finalize_y(m: IrMod) -> None:
    # infer_missing_annot 之后：未注解 Generator[...] 的生成器按回填后的形参类型
    # 重算元素类型（stage0 typecheck 的 return hole 细化；调用点类型快照保留
    # 在 fn_call_rets）。
    i: int = 0
    while i < len(m.fn_names):
        if m.fn_gen[i] == 1 and m.fn_gen_pending[i] == 1:
            n: Node = m.fn_nodes[i]
            body: list[Node] = grp(n, "body:")
            env: Env = Env()
            pn: list[str] = abi_param_names(n)
            pt: list[str] = m.fn_params[i]
            k: int = 0
            while k < len(pn) and k < len(pt):
                if pt[k] != "":
                    env.set(pn[k], pt[k])
                k += 1
            y: str = gen_infer_elem_ty_env(m, env, body)
            if y != "":
                m.fn_rets[i] = "generator[" + y + "]"
            m.fn_gen_pending[i] = 0
        else:
            # 非「两阶段生成器」：调用点类型 = typecheck 侧返回类型。ret 为 null
            # 的未注解无 return 函数按 None（ABI 侧仍是 unknown，262 两表口径）。
            if i < len(m.fn_call_rets):
                if i < len(m.fn_ret_null) and m.fn_ret_null[i] == 1:
                    m.fn_call_rets[i] = "None"
                else:
                    m.fn_call_rets[i] = m.fn_rets[i]
        i += 1

def emit_yield_v(m: IrMod, f: IrFn, v: int, vt: str) -> int:
    # stage0 Lowerer::emit_yield（lower_yield/lower_yield_from 共用）。
    if is_heap(vt):
        rc_inc(m, f, v)
    elif vt == "unknown":
        rc_inc_unknown(m, f, v)
    exc_leave_coro(m, f)
    cleanup_gen_mark(m, f)
    gen_suspend_handlers(m, f)
    sid: int = f.gen_state_next
    f.gen_state_next += 1
    cont: int = fn_new_block(f, "g.resume")
    f.gen_states.append(sid)
    f.gen_cont.append(cont)
    gen_snap_capture(f)
    gen_ck_capture(f)
    fn_emit(m, f, "gen.yield", "gen.yield " + vs(v) + ", state=" + str(sid))
    fn_switch(f, cont)
    return fn_def(m, f, "unknown", "gen.sent")

def gen_yield_from(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 gen.cpp lower_yield_from 的序列形态（list/tuple/str + range/bytes
    # 归一化）：下标循环 + 逐元素 emit_yield。生成器委托形态（GenSendOpt/
    # GenThrowOpt/delegate 分发）暂不在子集内（fail-closed）。
    if f.is_coro != 1:
        unsup("expr bin Yield outside generator")
    operand: Node = n.kids[0]
    vt: str = expr_type(m, env, operand)
    sub: int = gen_expr(m, f, env, operand)
    result: int = fn_def(m, f, "unknown", "const.none")
    if ty_is_range_ty(vt) == 1:
        # stage0：range → list[unknown]（RangeToList，元素类型退回 unknown）。
        xs: int = e_call_rt(m, f, "pa_range_to_list", "list[unknown]", [sub])
        rc_temp_push_borrowed(m, f, xs)
        sub = xs
        vt = "list[unknown]"
    elif vt == "bytes":
        xs2: int = e_call_rt(m, f, "pa_bytes_to_list", "list[int]", [sub])
        rc_temp_push_borrowed(m, f, xs2)
        sub = xs2
        vt = "list[int]"
    if vt != IR_STR and ty_is_list_ty(vt) == 0 and ty_is_tuple_ty(vt) == 0:
        gen_unsup("yield from " + vt)
    et: str = "unknown"
    if vt == IR_STR:
        et = IR_STR
    elif ty_is_list_ty(vt) == 1:
        li: str = list_inner_ty(vt)
        if li != "":
            et = li
    else:
        ets: list[str] = tuple_elem_tys(vt)
        if len(ets) > 0:
            et = ets[0]
    seq_slot: int = fn_slot_new(f, vt)
    store_tmp_slot(m, f, seq_slot, sub, vt)
    ln: int = e_len(m, f, sub)
    n_slot: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, n_slot, ln)
    idx_slot: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, idx_slot, e_const_int(m, f, 0))
    str_cur: int = -1
    if vt == IR_STR:
        # stage0 new_str_cursor：两个 int 槽（码点游标/字节偏移），先发两条
        # dead slot.addr 再存 -1/0。
        str_cur = fn_slot_new(f, IR_INT)
        coff: int = fn_slot_new(f, IR_INT)
        e_slot_addr(m, f, str_cur)
        e_slot_addr(m, f, coff)
        e_store_slot(m, f, str_cur, e_const_int(m, f, -1))
        e_store_slot(m, f, coff, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "yfrom.seq.cond")
    body: int = fn_new_block(f, "yfrom.seq.body")
    incr: int = fn_new_block(f, "yfrom.seq.incr")
    end: int = fn_new_block(f, "yfrom.seq.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    iv: int = e_load_slot(m, f, idx_slot, IR_INT)
    nv: int = e_load_slot(m, f, n_slot, IR_INT)
    cc: int = e_cmp(m, f, "lt", iv, nv)
    e_branch(m, f, cc, body, end)
    fn_switch(f, body)
    cleanup_gen_mark(m, f)
    sv: int = e_load_slot(m, f, seq_slot, vt)
    iv2: int = e_load_slot(m, f, idx_slot, IR_INT)
    ev: int = -1
    if vt == IR_STR:
        curp: int = e_slot_addr(m, f, str_cur)
        ev = e_call_rt(m, f, "pa_str_char_at_cursor", IR_STR, [sv, iv2, curp])
        rc_temp_push_borrowed(m, f, ev)
    else:
        ev = e_index_get(m, f, sv, iv2, et)
    emit_yield_v(m, f, ev, et)
    e_jump(m, f, incr)
    fn_switch(f, incr)
    cleanup_gen_mark(m, f)
    iv3: int = e_load_slot(m, f, idx_slot, IR_INT)
    one: int = e_const_int(m, f, 1)
    iv4: int = e_bin(m, f, "add", iv3, one)
    e_store_slot(m, f, idx_slot, iv4)
    e_jump(m, f, cond)
    fn_switch(f, end)
    return result

def gen_to_list_v(m: IrMod, f: IrFn, env: Env, it_n: Node) -> int:
    # stage0 gen_for.cpp gen_to_list：生成器 → list[Y]（pa_gen_next_opt 逐个收进
    # 新列表；调用点已求值生成器值，所有权随 push_temp/fresh 口径）。
    gt: str = expr_type(m, env, it_n)
    et: str = generator_elem_ty(gt)
    if et == "":
        et = "unknown"
    lt: str = "list[" + et + "]"
    gen: int = gen_expr(m, f, env, it_n)
    ko: int = heap_kind_const(et)
    z0: int = e_const_int(m, f, 0)
    zk: int = e_const_int(m, f, ko)
    out: int = e_call_rt(m, f, "pa_list_new", lt, [z0, zk])
    rc_temp_push_borrowed(m, f, out)
    l_slot: int = fn_slot_new(f, lt)
    store_gen_slot(m, f, l_slot, out, lt)
    g_slot: int = fn_slot_new(f, gt)
    store_gen_slot(m, f, g_slot, gen, gt)
    ok_slot: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, ok_slot, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "genlist.cond")
    body: int = fn_new_block(f, "genlist.body")
    end: int = fn_new_block(f, "genlist.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    okp: int = e_slot_addr(m, f, ok_slot)
    ev: int = e_call_rt(m, f, "pa_gen_next_opt", "unknown",
                        [e_load_slot(m, f, g_slot, gt), okp])
    if et != "unknown":
        ev = e_mov(m, f, ev, et)
    e_branch(m, f, e_load_slot(m, f, ok_slot, IR_INT), body, end)
    fn_switch(f, body)
    # stage0 retain_elem(ev, ko)：kind==0 直接跳过；堆元素 rc_inc、unknown 元素
    # rc_inc_unknown（不做 fresh take）。
    if ko != 0:
        if is_heap(et) == 1:
            rc_inc(m, f, ev)
        elif et == "unknown":
            rc_inc_unknown(m, f, ev)
    lv: int = e_load_slot(m, f, l_slot, lt)
    kc: int = e_const_int(m, f, ko)
    e_call_rt_void(m, f, "pa_list_append", [lv, ev, kc])
    if is_heap(et) == 1:
        rc_dec(m, f, ev)
    elif et == "unknown":
        rc_dec_unknown(m, f, ev)
    e_jump(m, f, cond)
    fn_switch(f, end)
    return e_load_slot(m, f, l_slot, lt)

def gen_next_v(m: IrMod, f: IrFn, env: Env, arg: Node) -> int:
    # stage0 builtin_seq next(generator)：pa_gen_next → unknown 机器字 → retype(et)，
    # 堆元素进临时栈（借用口径）、unknown 元素保守 RcTempUnknown。
    gt: str = expr_type(m, env, arg)
    et: str = generator_elem_ty(gt)
    if et == "":
        et = "unknown"
    gv: int = gen_expr(m, f, env, arg)
    v: int = e_call_rt(m, f, "pa_gen_next", "unknown", [gv])
    if et != "unknown":
        v = e_mov(m, f, v, et)
    if is_heap(et) == 1:
        rc_temp_push_borrowed(m, f, v)
    elif et == "unknown":
        rc_temp_push_unknown(m, f, v)
    return v

def gen_method_detect(m: IrMod, ci_name: str, b: Node, rt: str) -> str:
    # 方法级生成器判定：命中返回 generator[Y]（预扫描期调用，必须无副作用）。
    body: list[Node] = grp(b, "body:")
    if cov_has_yield_block(body) == 0:
        return ""
    y: str = gen_decl_elem_ty(rt)
    if y == "":
        env: Env = Env()
        i: int = 0
        while i < len(b.args_info):
            a: ArgRec = b.args_info[i]
            if (a.kind == "posonly" or a.kind == "arg") and i > 0:
                t: str = hole_ann_safe(a.ann)
                if t != "":
                    env.set(a.name, t)
            i += 1
        if len(b.args_info) > 0:
            env.set(b.args_info[0].name, ci_name)
        y = gen_infer_elem_ty_env(m, env, body)
        if y == "":
            return ""
    if gen_block_ok(body) == 0:
        return ""
    return "generator[" + y + "]"

def compile_gen_method(m: IrMod, ci: Cls, j: int, fi: int) -> int:
    # 生成器方法：stage0 class_lower 经 compile_function_body → compile_suspendable
    # _function(owner 非空)；resume 在 fi、创建包装在 fi+1，vtable 槽指向包装。
    label: str = ci.name + "_" + ci.methods[j] + "_" + str(fi)
    gty: str = ci.method_rets[j]
    if gen_decl_elem_ty(gty) == "":
        gen_unsup("generator element type " + gty)
    compile_gen_pair(m, label, fi, gty, grp(ci.method_defs[j], "body:"),
                     ci.method_pnames[j], ci.method_ptys[j], [], [])
    return fi + 1

def compile_gen_pair(m: IrMod, label: str, fidx: int, gty: str, body: list[Node],
                     pn: list[str], pt: list[str], caps: list[str],
                     captys: list[str]) -> None:
    # stage0 compile_suspendable_function(frame_kind=0) 的逐句复刻：先 append resume
    #（fidx），再 append 创建包装（fidx+1）；槽/块/vreg 的分配顺序与 stage0 一致。
    # 模块级生成器与生成器方法共用这一份（方法只是 label = Cls_meth_<fidx> 且
    # 第一个形参是 self）。
    resume: IrFn = IrFn(fidx, label + "$resume", IR_NONE)
    m.funcs.append(resume)
    wrapper: IrFn = IrFn(fidx + 1, label, gty)
    m.funcs.append(wrapper)
    # stage0 对协程/生成器统一置 is_generator（语句 mark 抑制/return 钩子同一口径），
    # 本实现复用 R57 协程的 is_coro 钩子（gen_stmt_coro_hook / gen_return_coro_hook）。
    resume.is_coro = 1
    resume.gen_kind = 1
    # stage0 的 state id 从 1 起（0 保留给「未启动」的隐式状态）。
    resume.gen_state_next = 1
    gen_state_snap_init(resume)
    gen_ck_init(resume)
    entry: int = fn_new_block(resume, "g.entry")
    start: int = fn_new_block(resume, "g.start")
    fn_switch(resume, start)
    resume.pnames = pn
    env: Env = Env()
    i: int = 0
    while i < len(pn):
        s: int = fn_slot_new(resume, pt[i])
        resume.slot_names[s] = pn[i]
        resume.params.append(s)
        resume.param_ty.append(pt[i])
        env.set(pn[i], pt[i])
        env_ann_add(env, pn[i])
        i += 1
    # R79：嵌套生成器的闭包环境槽（stage0 gen_suspend.cpp:98-104：resume 分配
    # env 槽、irf->env_slot 保持 -1；env 指针由创建包装 gen.set 进同号帧槽）。
    # 槽归帧所有（slot_owned=1 → gen_meta kd=2，出口/GC 按注册表 dec）。
    if len(caps) > 0:
        es: int = fn_slot_new(resume, "unknown")
        resume.env_slot = es
        resume.slot_owned[es] = 1
        resume.caps = caps
        resume.cap_tys = captys
        i = 0
        while i < len(caps):
            env.set(caps[i], captys[i])
            i += 1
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
    refine_empty_locals(m, env, body, gnames)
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
    # unknown 形参：创建包装 gen.set 前 retain 过一份，槽归帧所有（stage0
    # gen_suspend.cpp 的 slot_owned 标位），出口/close 路径按注册表释放。
    i = 0
    while i < len(resume.slot_ty):
        if gen_frame_slot_ok(resume.slot_ty[i]) == 0:
            gen_unsup("frame slot type " + resume.slot_ty[i])
        i += 1
    i = 0
    while i < len(resume.params):
        t0: str = resume.param_ty[i]
        if t0 == "unknown":
            resume.slot_owned[resume.params[i]] = 1
        i += 1
    try:
        gen_stmts(m, resume, env, body)
    except ValueError:
        # 生成器 body 里的未建模形态：保持 corpus B08 归桶文本前缀。
        gen_unsup("body lowering")
    # body 降级期可能新分配帧槽（print 标志等）：再校验一次槽类型面。
    i = 0
    while i < len(resume.slot_ty):
        if gen_frame_slot_ok(resume.slot_ty[i]) == 0:
            gen_unsup("frame slot type " + resume.slot_ty[i])
        i += 1
    if not fn_term(resume):
        gen_finish(m, resume, -1, "")
    # close 路径：有 handler 快照的挂起点先生成 g.close 块（stage0 同序），
    # 再统一 close.default。
    close_blocks: list[int] = []
    close_states: list[int] = []
    gen_close_replay(m, resume, env, close_blocks, close_states)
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
    # 正常恢复分发：state == id -> （有 handler 快照先重挂）续跑块。
    cur: int = gen_dispatch_norm(m, resume, st_v, normal_disp)
    fn_switch(resume, cur)
    e_jump(m, resume, start)
    # 异常注入分发：重挂 handler 后在各挂起点重抛。
    tcur: int = gen_dispatch_throw(m, resume, st_v, throw_disp)
    fn_switch(resume, tcur)
    fn_emit(m, resume, "gen.rethrow", "gen.rethrow")
    # close 分发：有 handler 快照的挂起点走 g.close 块。
    gen_dispatch_close(m, resume, st_v, close_disp, close_states, close_blocks,
                         close_default)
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
    if resume.env_slot >= 0:
        # 闭包环境：wrapper 从 %r10（mark_env_funcs 判定的 env 槽）取出，retain
        # 一份写进帧；resume 从同号槽读（这份引用归帧所有）。
        # wrapper.env_slot 同步登记：asm 侧经 lower_env_slots() 显式通道拿到该槽
        #（生成器包装的形参常是 unknown，文本推断会与 unknown 形参歧义）。
        wrapper.env_slot = resume.env_slot
        ev: int = e_load_slot(m, wrapper, resume.env_slot, "unknown")
        rc_inc_unknown(m, wrapper, ev)
        fn_emit(m, wrapper, "gen.set",
                "gen.set " + vs(gv) + ", s" + str(resume.env_slot) + ", " + vs(ev))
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
        elif sty2 == "unknown":
            if i < len(resume.slot_owned) and resume.slot_owned[i] == 1:
                kd = 2
        elif is_heap(sty2):
            # 堆槽：收到过非堆/unknown 源（slot_unknown）时帧销毁按注册表释放。
            if i < len(resume.slot_unknown) and resume.slot_unknown[i] == 1:
                kd = 2
            else:
                kd = 1
        if kd != 0:
            if ks != "":
                ks += ","
            ks += str(i) + ":" + str(kd)
        i += 1
    m.gen_meta.append(str(len(resume.slot_ty)) + "|" + str(fidx) + "|0|" + ks)

def gen_method_rt(m: IrMod, label: str, b: Node, rt: str, asy_m: int) -> list[str]:
    # prescan 期方法返回类型：生成器方法返回 generator[Y]（含注解 Generator[Y]
    # 与 yield 推导）；返回 [最终返回类型, 生成器标记字符串]。
    gm_ann: str = ""
    if asy_m < 0 and rt[0:10] == "generator[" and gen_decl_elem_ty(rt) != "":
        gm_ann = rt
        rt = ""
    if rt != "" and sup_ty(rt) == 0:
        unsup("method return type " + rt + " (" + label + ")")
    if asy_m >= 0:
        rt = async_method_ret(rt)
    gm: str = gm_ann
    if asy_m < 0 and gm_ann == "":
        ci_name2: str = label[0:label.find(".")]
        gm = gen_method_detect(m, ci_name2, b, rt)
    if gm != "":
        rt = gm
    out: list[str] = [rt, gm]
    return out


def gen_method_ret_ty2(attr: str, bty: str) -> str:
    # R61 T-COV B14：生成器对象方法调用的静态结果类型（stage0 lower_method_generator）：
    # __next__/send → 元素类型；close → None；其余 fail-closed。
    if attr == "__next__" or attr == "send" or attr == "throw":
        return generator_elem_ty(bty)
    if attr == "close":
        return IR_NONE
    unsup("generator method ." + attr)
    return ""

# ── R80：生成器 close 真实语义（stage0 src/lower/gen_suspend.cpp close 路径）──
# 挂起点除 handler 记录外还要快照「编译期 cleanup 栈」：finally 体（close 时按
# 内到外重放进 finally 体）、with 的 __exit__ 调用信息、handler 槽。close 路径
# 逐层重放后再释放摘下的 handler 记录、清水位/帧槽/异常上下文并 gen.done。
# 快照按 f.idx/state 下标存放（与 GEN_STATE_HS 同构）；条目字段放全局扁平表，
# 快照只存条目下标——避免深层嵌套容器类型在自举侧的类型面歧义。
GEN_CK_ENT: list[list[list[int]]] = []
GEN_CK_EK: list[str] = []
GEN_CK_ES: list[int] = []
GEN_CK_EB: list[list[Node]] = []
GEN_CK_EM: list[int] = []
GEN_CK_EX: list[int] = []
GEN_CK_ER: list[str] = []
GEN_CK_EN: list[int] = []

def gen_ck_grow(f: IrFn) -> None:
    while len(GEN_CK_ENT) <= f.idx:
        GEN_CK_ENT.append([])

def gen_ck_init(f: IrFn) -> None:
    gen_ck_grow(f)
    GEN_CK_ENT[f.idx] = []

def gen_ck_capture(f: IrFn) -> None:
    # 挂起点成立时快照当前 cleanup 栈（stage0 gs.cleanups 口径）。
    gen_ck_grow(f)
    es: list[int] = []
    i: int = 0
    while i < len(f.ck_kind):
        e: int = len(GEN_CK_EK)
        GEN_CK_EK.append(f.ck_kind[i])
        GEN_CK_ES.append(f.ck_slot[i])
        GEN_CK_EB.append(f.ck_body[i])
        GEN_CK_EM.append(f.ck_mgr[i])
        GEN_CK_EX.append(f.ck_exit[i])
        GEN_CK_ER.append(f.ck_ret[i])
        GEN_CK_EN.append(f.ck_nargs[i])
        es.append(e)
        i += 1
    GEN_CK_ENT[f.idx].append(es)

def gen_ck_ents(f: IrFn, i: int) -> list[int]:
    gen_ck_grow(f)
    if i < len(GEN_CK_ENT[f.idx]):
        return GEN_CK_ENT[f.idx][i]
    return []

def gen_close_replay(m: IrMod, f: IrFn, env: Env, close_blocks: list[int],
                     close_states: list[int]) -> None:
    # stage0 gen_suspend close 路径：对每个挂起点按 cleanup 快照内到外重放
    # with.__exit__ / finally 体，再统一释放摘下的 handler 记录并收尾。
    i: int = 0
    while i < len(f.gen_states):
        es: list[int] = gen_ck_ents(f, i)
        j: int = 0
        has_act: int = 0
        while j < len(es):
            if ck_runtime_handler(GEN_CK_EK[es[j]]) == 1:
                has_act = 1
            j += 1
        if has_act == 0:
            i += 1
            continue
        cb: int = fn_new_block(f, "g.close")
        fn_switch(f, cb)
        GEN_CLOSE_REPLAY[0] = 1
        j = len(es) - 1
        while j >= 0:
            e: int = es[j]
            k: str = GEN_CK_EK[e]
            if k == "awith":
                unsup("async with across generator close")
            if k == "with":
                if GEN_CK_EX[e] < 0:
                    with_emit_file_close(m, f, GEN_CK_EM[e])
                else:
                    with_emit_exit_call(m, f, GEN_CK_EM[e], GEN_CK_EX[e],
                                        GEN_CK_ER[e], GEN_CK_EN[e], 0)
            elif k == "finally":
                gen_stmts(m, f, env, GEN_CK_EB[e])
            j -= 1
        GEN_CLOSE_REPLAY[0] = 0
        j = 0
        while j < len(es):
            if ck_runtime_handler(GEN_CK_EK[es[j]]) == 1:
                e_call_rt_void(m, f, "pa_handler_free",
                               [e_load_slot(m, f, GEN_CK_ES[es[j]], IR_INT)])
            j += 1
        cleanup_gen_mark(m, f)
        release_heap_slots(m, f)
        exc_leave_coro(m, f)
        fn_emit(m, f, "gen.done", "gen.done")
        close_blocks.append(cb)
        close_states.append(f.gen_states[i])
        i += 1
