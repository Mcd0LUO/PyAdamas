# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# lower_gen2.py：生成器元素推断、委托迭代、挂起帧及关闭清理。
# 顺序契约：lower_gen.py → lower_gen2.py → lower_closure.py（各 harness 用显式文件列表按序 cat）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def fresh_has(f: IrFn, v: int) -> bool:
    # 仅查询，引用的转移由后续 store 处理。
    return v in f.fresh

def gen_iter_elem_ty(m: IrMod, env: Env, itn: Node) -> str:
    # 生成器 body 里 for 循环变量的窄类型推断（Y 推导用）：range→int、
    # 内建容器/str/bytes/生成器→元素类型、已知生成器函数调用→元素类型。
    # 脱糖合成的 range(...) 是 LABELED/Call（parser 原生是 CALL/Call）；
    # 两种形态都要认（typecheck 的 iter_elem 口径）。
    if itn.kind == "CALL" or node_class(itn) == "Call":
        fk: list[Node] = maybe_grp(itn, "func:")
        if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head == "Name(range)":
            return IR_INT
        if len(fk) == 1 and is_name_expr(fk[0]):
            fi: int = fn_find(m, head_args(fk[0].head))
            if fi > 0:
                rt0: str = m.fn_info[fi - 1].abi_return
                el0: str = generator_elem_ty(rt0)
                if el0 != "":
                    return el0
        return ""
    if is_name_expr(itn):
        vi: int = env.find(head_args(itn.head))
        if vi < 0:
            return ""
        t: str = env.tys[vi]
        if ty_is_dict_ty(t):
            return m.semantic.types.dict_key(t)
        if t == IR_STR:
            return IR_STR
        if t == "bytes":
            return IR_INT
        if t == "unknown":
            return "unknown"
        if ty_is_list_ty(t) == 1:
            li: str = m.semantic.types.list_element(t)
            if li != "":
                return li
        el1: str = generator_elem_ty(t)
        if el1 != "":
            return el1
        if ty_is_tuple_ty(t) == 1:
            ets: list[str] = m.semantic.types.tuple_elements(t)
            if ets:
                return ets[0]
        return ""
    if itn.kind == "LEAF" and itn.head[0:9] == "Constant(":
        inner: str = const_inner(itn.head)
        if len(inner) > 1 and inner[0] == "b" and (inner[1] == chr(34) or inner[1] == chr(39)):
            return IR_INT
        if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
            return IR_STR
        return ""
    if itn.kind == "SEQ" and itn.head in ("List", "Tuple"):
        element_type: str = ""
        for item in itn.kids:
            item_type: str = gen_value_ty(m.imports, env, item)
            if not item_type:
                return ""
            element_type = gen_join_elem(element_type, item_type) if element_type else item_type
            if not element_type:
                return ""
        return element_type
    # set 字面量：迭代出的是元素（typecheck iter_elem 的 set 分支）。
    if itn.kind == "SEQ" and itn.head == "Set":
        if len(itn.kids) == 0:
            return "unknown"
        t1: str = gen_value_ty(m.imports, env, itn.kids[0])
        if t1 == "":
            return ""
        return t1
    # dict 字面量：迭代出的是键（typecheck iter_elem 的 dict 分支）。
    if itn.kind == "LABELED" and itn.head == "Dict":
        ks: list[Node] = maybe_grp(itn, "key:")
        if not ks:
            return "unknown"
        t2: str = gen_value_ty(m.imports, env, ks[0])
        if t2 == "":
            return ""
        return t2
    if itn.kind == "CALL" or node_class(itn) == "Call":
        # range()/已知生成器函数调用由上面的 CALL 分支处理；其它调用不定型。
        return ""
    return ""

def yield_join(m: IrMod, left: str, right: str) -> str:
    # A yield is a transfer, not an arithmetic promotion.
    if m.policy.dynamic_values and left != "" and right != "" and left != right:
        return "unknown"
    return gen_join_elem(left, right)


def gen_infer_elem_ty_env(m: IrMod, env: Env, body: list[Node]) -> str:
    # 已知局部环境（形参/self）时的 Y 推导主体：收集局部类型 + join 各 yield 值
    # （yield from 取委托源元素类型）。
    gen_ann_collect(m, env, body)
    yields: list[Node] = []
    gen_yields_collect(body, yields)
    result: str = ""
    for item in yields:
        item_type: str = IR_NONE
        if item.head == "YieldFrom":
            # 委托源未知时无法推断；普通 yield 未知时仍保留生成器类型。
            if not item.kids:
                return ""
            item_type = gen_iter_elem_ty(m, env, item.kids[0])
            if not item_type:
                return ""
        elif item.kids:
            item_type = gen_value_ty(m.imports, env, item.kids[0])
            if not item_type:
                item_type = "unknown"
        result = yield_join(m, result, item_type)
        if not result:
            result = "unknown"
    return result

def gen_for_src_ok(itn: Node) -> int:
    # 生成器 body 里 for 迭代源的白名单：range(1~3 个简单实参，步长可动态
    # （脱糖合成的 range(rs, re, step) 三个实参都是形参名/表达式）
    # 或任意简单标量表达式（str/list/generator 名字等，由降级期按类型分流）。
    if itn.kind == "CALL" or node_class(itn) == "Call":
        fk: list[Node] = maybe_grp(itn, "func:")
        if len(fk) != 1:
            return 0
        if fk[0].kind == "LEAF" and fk[0].head == "Name(range)":
            args: list[Node] = maybe_grp(itn, "args:")
            if len(args) < 1 or len(args) > 3:
                return 0
            for arg in args:
                if not gen_expr_ok(arg):
                    return 0
            return 1
    return gen_expr_ok(itn)

def gen_yfrom_src_ok(itn: Node) -> int:
    # yield from 委托源：序列字面量（list/tuple 元素简单）/ bytes/str 常量，
    # 或普通简单表达式（名字/range()/生成器调用等）。
    if itn.kind == "SEQ" and itn.head in ("List", "Tuple"):
        for item in itn.kids:
            if not gen_expr_ok(item):
                return 0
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
    pt: list[str] = m.fn_info[i].params
    k: int = 0
    while k < len(pn) and k < len(pt):
        if pt[k] != "":
            env.set(pn[k], pt[k])
        k += 1
    y: str = gen_infer_elem_ty_env(m, env, grp(node, "body:"))
    if y not in ("", "unknown"):
        m.fn_info[i].abi_return = "generator[" + y + "]"
        m.semantic.refine_call(i, m.fn_info[i].abi_return)


def gen_finalize_y(m: IrMod) -> None:
    # infer_missing_annot 之后：未注解 Generator[...] 的生成器按回填后的形参类型
    # 重算元素类型（typecheck 的 return hole 细化；调用点类型快照保留
    # 在 fn_call_rets）。
    i: int = 0
    while i < len(m.fn_names):
        if m.fn_gen[i] == 1 and m.fn_info[i].pending_yield:
            n: Node = m.fn_nodes[i]
            body: list[Node] = grp(n, "body:")
            env: Env = Env()
            pn: list[str] = abi_param_names(n)
            pt: list[str] = m.fn_info[i].params
            k: int = 0
            while k < len(pn) and k < len(pt):
                if pt[k] != "":
                    env.set(pn[k], pt[k])
                k += 1
            # 嵌套生成器的元素表达式可能引用外层作用域（被捕获的形参
            # `outer(n)` 或外层推导式循环变量 `x`）。把父函数的形参/局部类型
            # 垫在下面，本函数自己的参数再覆盖；没有父项（模块级）时不变。
            pidx: int = 0
            if i < len(m.fn_info):
                pidx = m.fn_info[i].parent
            if pidx > 0 and pidx <= len(m.fn_nodes):
                pnode: Node = m.fn_nodes[pidx - 1]
                penv: Env = Env()
                ppn: list[str] = abi_param_names(pnode)
                ppt: list[str] = m.fn_info[pidx - 1].params
                pk: int = 0
                while pk < len(ppn) and pk < len(ppt):
                    if ppt[pk] != "":
                        penv.set(ppn[pk], ppt[pk])
                    pk += 1
                gen_ann_collect(m, penv, grp(pnode, "body:"))
                pk = 0
                while pk < len(env.names):
                    penv.set(env.names[pk], env.tys[pk])
                    pk += 1
                env = penv
            y: str = gen_infer_elem_ty_env(m, env, body)
            if y != "":
                m.fn_info[i].abi_return = "generator[" + y + "]"
                # 调用点类型快照同步（否则调用点仍看到第一阶段的
                # generator[unknown]，sum/any/all 等按元素域分派的调用点
                # 会误判成「元素类型未知」而拒编）。
                if i < len(m.fn_info):
                    m.semantic.refine_call(i, m.fn_info[i].abi_return)
            m.fn_info[i].pending_yield = False
        else:
            # 非「两阶段生成器」：调用点类型 = typecheck 侧返回类型。ret 为 null
            # 的未注解无 return 函数按 None（ABI 侧仍是 unknown，262 两表口径）。
            if i < len(m.fn_info):
                if i < len(m.fn_info) and m.fn_info[i].implicit_none:
                    m.semantic.refine_call(i, "None")
                else:
                    m.semantic.refine_call(i, m.fn_info[i].abi_return)
        i += 1

def emit_yield_v(m: IrMod, f: IrFn, v: int, vt: str) -> int:
    # Lowerer::emit_yield（lower_yield/lower_yield_from 共用）。
    # 0.953：generator[unknown] 的 yield 值进入动态域，None/bool 要按规范
    # 单例盒编码（静态 yield 表达式类型仍是原类型，不能直接裸 0 交出去）。
    if f.gen_yield_ty == "unknown" and (
            vt == IR_NONE or vt == IR_BOOL or vt == IR_FLOAT or (
                ty_opt_inner(vt) != "" and ty_opt_inner(vt) != IR_NONE
                and ty_opt_inner(vt) != "unknown"
                and is_num_ty(ty_opt_inner(vt)) == 0)):
        v = coerce_receiver(m, f, v, vt, "unknown")
        vt = "unknown"
    if is_heap(m.imports, vt):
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
    builder_emit(m, f, rec_frame("gen.yield", v, sid, -1))
    fn_switch(f, cont)
    return builder_def(m, f, "unknown", rec_simple("gen.sent"))


def record_delegate(f: IrFn, resume_block: int, exception_slot: int, child_slot: int) -> None:
    # Ordinary yields and delegated yields share the same suspension index.
    index: int = len(f.gen_states) - 1
    while len(f.delegates) < index:
        f.delegates.append(YieldDelegate(-1, -1, -1))
    f.delegates.append(YieldDelegate(resume_block, exception_slot, child_slot))


def delegate_at(f: IrFn, index: int) -> YieldDelegate:
    if index >= 0 and index < len(f.delegates):
        return f.delegates[index]
    return YieldDelegate(-1, -1, -1)


def gen_close_child(m: IrMod, f: IrFn, gslot: int) -> int:
    # close 委托的子生成器：
    # 在一个 setjmp 保护区里调 pa_gen_close；子生成器 finally 抛出的异常
    # 取成异常值存进 pend 槽（所有权转移），本帧清理跑完后由调用方重抛
    # （CPython：close 期间的异常要向外传播，不能被吞掉）。
    pend_slot: int = fn_slot_new(f, "unknown")
    e_store_slot(m, f, pend_slot, e_const_int(m, f, 0))
    hs: int = e_push_handler(m, f)
    sj: int = e_setjmp_handler(m, f, hs)
    ok_b: int = fn_new_block(f, "g.close.child")
    land_b: int = fn_new_block(f, "g.close.child.land")
    replay_b: int = fn_new_block(f, "g.close.replay")
    e_branch(m, f, sj, land_b, ok_b)
    fn_switch(f, ok_b)
    e_call_rt_void(m, f, "pa_gen_close", [e_load_slot(m, f, gslot, "unknown")])
    e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs, IR_INT)])
    e_jump(m, f, replay_b)
    fn_switch(f, land_b)
    e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs, IR_INT)])
    # 子生成器 finally 抛出的异常：取成异常值存进 pend 槽（所有权转移）。
    pv: int = e_call_rt(m, f, "pa_exc_take_value", "unknown", [])
    e_store_slot(m, f, pend_slot, pv)
    e_jump(m, f, replay_b)
    fn_switch(f, replay_b)
    return pend_slot


def ty_is_generator_ty(t: str) -> int:
    # generator[Y] / generator（无参）判定。
    if t == "generator":
        return 1
    if len(t) > 10 and t.startswith("generator[") and t[len(t) - 1] == "]":
        return 1
    return 0


def gen_yfrom_store_ev(m: IrMod, f: IrFn, slot: int, ev: int) -> None:
    # lower_yield_from 的 own_result + store_slot(unknown 槽)：
    # pa_gen_send_opt/pa_gen_throw_opt 返回的是新引用，先交给临时栈
    # （RcTempUnknown），再 retain 一份写进帧槽；覆盖旧值前按注册表释放。
    # 少了 retain 这一份，子生成器 gen.done 的 release_slots 会把移交给
    # 调用方的完成值一起释放（exc_binding_cleanup：freed object）。
    rc_temp_push_unknown(m, f, ev)
    old: int = e_load_slot(m, f, slot, "unknown")
    rc_inc_unknown(m, f, ev)
    e_store_slot(m, f, slot, ev)
    rc_dec_unknown(m, f, old)
    f.ownership.acquire(slot)


def gen_yield_from_gen(m: IrMod, f: IrFn, env: Env, vt: str, sub: int,
                       et: str) -> int:
    # lower_yield_from 的 Generator 分支（委托子生成器）：
    #   * 子生成器帧存进 sub_slot（slot.addr 取址后传给 pa_gen_send_opt /
    #     pa_gen_throw_opt 的 ok 出参）；
    #   * send 路：把本帧收到的 sent 值（gen.sent）转发给子生成器；
    #   * throw 路：帧里挂起的异常（gen.take.exc）转给子生成器；
    #   * 子生成器的产出值在本帧挂起（emit_yield），完成值（return 值）
    #     作为 yield from 表达式的值。
    # 委托挂起点被 throw() 命中时，gen_dispatch_throw 取走帧里的异常并跳回
    # 本委托循环的 cond（delegate_cond 口径）。
    result: int = builder_def(m, f, "unknown", rec_simple("const.none"))
    sub_slot: int = fn_slot_new(f, vt)
    # 子生成器帧是 RC 堆值：走 store_gen_slot（fresh take / 否则 retain，覆盖前
    # 释放旧值），不能用 store_tmp_slot（后者对 unknown 槽不释放旧值）。
    store_gen_slot(m, f, sub_slot, sub, vt)
    ok_slot: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, ok_slot, e_const_int(m, f, 0))
    # 结果槽：产出值与完成值可能不同型（完成值是子生成器的 return 值），
    # 统一按 unknown 收。
    ev_slot: int = fn_slot_new(f, "unknown")
    # 待转发给子生成器的异常（PyAdamasException* 机器字）。
    exc_slot: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, exc_slot, e_const_int(m, f, 0))
    # Recompute the out pointer on every resume, including exception dispatch.
    cond: int = fn_new_block(f, "yfrom.cond")
    scond: int = fn_new_block(f, "yfrom.send")
    tcond: int = fn_new_block(f, "yfrom.throw")
    body: int = fn_new_block(f, "yfrom.body")
    end: int = fn_new_block(f, "yfrom.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    # 有待转发的异常 -> 走 throw 路；否则走 send 路。
    pend: int = e_load_slot(m, f, exc_slot, IR_INT)
    e_branch(m, f, pend, tcond, scond)
    # send 路：把本帧收到的值转发给子生成器。
    fn_switch(f, scond)
    sent: int = builder_def(m, f, "unknown", rec_simple("gen.sent"))
    ev1: int = e_call_rt(m, f, "pa_gen_send_opt", "unknown",
                         [e_load_slot(m, f, sub_slot, vt), sent, e_slot_addr(m, f, ok_slot)])
    gen_yfrom_store_ev(m, f, ev_slot, ev1)
    e_branch(m, f, e_load_slot(m, f, ok_slot, IR_INT), body, end)
    # throw 路：把帧里挂起的异常交给子生成器（所有权转移）。
    fn_switch(f, tcond)
    excp: int = e_load_slot(m, f, exc_slot, IR_INT)
    e_store_slot(m, f, exc_slot, e_const_int(m, f, 0))
    ev2: int = e_call_rt(m, f, "pa_gen_throw_opt", "unknown",
                         [e_load_slot(m, f, sub_slot, vt), excp, e_slot_addr(m, f, ok_slot)])
    gen_yfrom_store_ev(m, f, ev_slot, ev2)
    e_branch(m, f, e_load_slot(m, f, ok_slot, IR_INT), body, end)
    # body：子生成器的产出值在本帧挂起（yield 出去）。
    fn_switch(f, body)
    cleanup_gen_mark(m, f)
    evv: int = e_load_slot(m, f, ev_slot, "unknown")
    if f.gen_yield_ty == "unknown" and et in (IR_FLOAT, IR_BOOL, IR_NONE):
        emit_yield_v(m, f, e_mov(m, f, evv, et), et)
    else:
        emit_yield_v(m, f, evv, "unknown")
    # 登记本挂起点为委托挂起点（throw 分发用）。
    record_delegate(f, cond, exc_slot, sub_slot)
    e_jump(m, f, cond)
    # end：子生成器结束，ev_slot 里是它的 return 值（yield from 的值）。
    fn_switch(f, end)
    return e_load_slot(m, f, ev_slot, "unknown")

def gen_yield_from(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # lower_yield_from 的序列形态（list/tuple/str + range/bytes
    # 归一化）：下标循环 + 逐元素 emit_yield。生成器委托形态（GenSendOpt/
    # GenThrowOpt/delegate 分发）暂不在子集内（fail-closed）。
    if f.is_coro != 1:
        unsup("expr bin Yield outside generator")
    operand: Node = n.kids[0]
    vt: str = expr_type(m, env, operand)
    sub: int = gen_expr(m, f, env, operand)
    if not m.policy.generator_protocol:
        result: int = builder_def(m, f, "unknown", rec_simple("const.none"))
    else:
        result = e_call_rt(m, f, "pa_dyn_none", "unknown", [])
    if ty_is_range_ty(vt):
        # range → list[unknown]（RangeToList，元素类型退回 unknown）。
        xs: int = e_call_rt(m, f, "pa_range_to_list", "list[unknown]", [sub])
        rc_temp_push_borrowed(m, f, xs)
        sub = xs
        vt = "list[unknown]"
    elif vt == "bytes":
        xs2: int = e_call_rt(m, f, "pa_bytes_to_list", "list[int]", [sub])
        rc_temp_push_borrowed(m, f, xs2)
        sub = xs2
        vt = "list[int]"
    if ty_is_generator_ty(vt) == 1:
        # 生成器委托形态（lower_yield_from 的 Generator 分支）。
        # 子生成器逐元素转发：pa_gen_send_opt 驱动一步（ok=0 表示子生成器结束，
        # 此时返回值是它的 return 值），产出值在本帧挂起（emit_yield）。
        # throw() 注入的异常走 pa_gen_throw_opt 转给子生成器（
        # delegate_cond/delegate_exc_slot 口径：挂起点被 throw 命中时把帧里的
        # 异常取走、跳回委托循环的 cond 改走 throw 路）。
        return gen_yield_from_gen(m, f, env, vt, sub, generator_elem_ty(vt))
    if ty_is_dict_ty(vt):
        # yield from dict —— 迭代出的是键（CPython 口径）。按键序取元素。
        kt: str = m.semantic.types.dict_key(vt)
        if kt == "":
            gen_unsup("yield from " + vt)
        nk: int = e_len(m, f, sub)
        dk_slot: int = fn_slot_new(f, vt)
        store_tmp_slot(m, f, dk_slot, sub, vt)
        kn_slot: int = fn_slot_new(f, IR_INT)
        if m.policy.generator_protocol:
            nk = e_call_rt(m, f, "pa_dict_version", IR_INT, [sub])
        e_store_slot(m, f, kn_slot, nk)
        ki_slot: int = fn_slot_new(f, IR_INT)
        e_store_slot(m, f, ki_slot, e_const_int(m, f, 0))
        kcond: int = fn_new_block(f, "yfrom.dict.cond")
        kbody: int = fn_new_block(f, "yfrom.dict.body")
        kindr: int = fn_new_block(f, "yfrom.dict.incr")
        kend: int = fn_new_block(f, "yfrom.dict.end")
        e_jump(m, f, kcond)
        fn_switch(f, kcond)
        kiv: int = e_load_slot(m, f, ki_slot, IR_INT)
        knv: int = e_load_slot(m, f, kn_slot, IR_INT)
        if m.policy.generator_protocol:
            current: int = e_load_slot(m, f, dk_slot, vt)
            version: int = e_call_rt(m, f, "pa_dict_version", IR_INT, [current])
            changed: int = fn_new_block(f, "yfrom.changed")
            valid: int = fn_new_block(f, "yfrom.valid")
            e_branch(m, f, e_cmp(m, f, "ne", version, knv), changed, valid)
            fn_switch(f, changed)
            e_raise_runtime(m, f, "dictionary keys changed during iteration")
            fn_switch(f, valid)
            knv = e_len(m, f, current)
        e_branch(m, f, e_cmp(m, f, "lt", kiv, knv), kbody, kend)
        fn_switch(f, kbody)
        cleanup_gen_mark(m, f)
        dsv: int = e_load_slot(m, f, dk_slot, vt)
        kev: int = e_call_rt(m, f, "pa_dict_key_at", kt, [dsv, kiv])
        ksent: int = emit_yield_v(m, f, kev, kt)
        if m.policy.generator_protocol:
            e_call_rt_void(m, f, "pa_check_seq_send", [ksent])
        e_jump(m, f, kindr)
        fn_switch(f, kindr)
        cleanup_gen_mark(m, f)
        kiv2: int = e_load_slot(m, f, ki_slot, IR_INT)
        e_store_slot(m, f, ki_slot, e_bin(m, f, "add", kiv2, e_const_int(m, f, 1)))
        e_jump(m, f, kcond)
        fn_switch(f, kend)
        return e_call_rt(m, f, "pa_dyn_none", "unknown", [])
    if vt != IR_STR and ty_is_list_ty(vt) == 0 and ty_is_tuple_ty(vt) == 0:
        gen_unsup("yield from " + vt)
    et: str = "unknown"
    if vt == IR_STR:
        et = IR_STR
    elif ty_is_list_ty(vt) == 1:
        li: str = m.semantic.types.list_element(vt)
        if li != "":
            et = li
    else:
        ets: list[str] = m.semantic.types.tuple_elements(vt)
        if ets:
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
        # new_str_cursor：两个 int 槽（码点游标/字节偏移），先发两条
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
    if m.policy.generator_protocol and ty_is_list_ty(vt) == 1:
        nv = e_len(m, f, e_load_slot(m, f, seq_slot, vt))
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
    sent_seq: int = emit_yield_v(m, f, ev, et)
    if m.policy.generator_protocol:
        e_call_rt_void(m, f, "pa_check_seq_send", [sent_seq])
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
    # gen_to_list：生成器 → list[Y]（pa_gen_next_opt 逐个收进
    # 新列表；调用点已求值生成器值，所有权随 push_temp/fresh 口径）。
    gt: str = expr_type(m, env, it_n)
    et: str = generator_elem_ty(gt)
    if et == "":
        et = "unknown"
    lt: str = "list[" + et + "]"
    gen: int = gen_expr(m, f, env, it_n)
    ko: int = heap_kind_const(m.imports, et)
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
    # retain_elem(ev, ko)：kind==0 直接跳过；堆元素 rc_inc、unknown 元素
    # rc_inc_unknown（不做 fresh take）。
    if ko != 0:
        if is_heap(m.imports, et) == 1:
            rc_inc(m, f, ev)
        elif et == "unknown":
            rc_inc_unknown(m, f, ev)
    lv: int = e_load_slot(m, f, l_slot, lt)
    kc: int = e_const_int(m, f, ko)
    e_call_rt_void(m, f, "pa_list_append", [lv, ev, kc])
    if is_heap(m.imports, et) == 1:
        rc_dec(m, f, ev)
    elif et == "unknown":
        rc_dec_unknown(m, f, ev)
    e_jump(m, f, cond)
    fn_switch(f, end)
    return e_load_slot(m, f, l_slot, lt)

def builtin_iter_kind(ty: str) -> int:
    if ty_is_list_ty(ty) == 1 or ty_is_tuple_ty(ty) == 1:
        return 0
    if ty_is_dict_ty(ty):
        return 1
    if ty_is_set_ty(ty):
        return 2
    if ty == IR_STR:
        return 3
    if ty == "bytes":
        return 4
    if ty_is_range_ty(ty):
        return 5
    if ty == "unknown":
        return 6
    return -1


def builtin_iter_type(imports_ctx: PyImportContext, ty: str) -> str:
    et: str = seq_elem_ty_l(imports_ctx, ty)
    return "generator[" + et + "]"


def iterator_has_boxed_none(m: IrMod, env: Env, item: Node) -> int:
    if item.head != "Call":
        return 0
    funcs: list[Node] = maybe_grp(item, "func:")
    args: list[Node] = maybe_grp(item, "args:")
    if len(funcs) != 1:
        return 0
    if funcs[0].head == "Attribute(.close)" and len(funcs[0].kids) == 1:
        return ty_is_generator_ty(expr_type(m, env, funcs[0].kids[0]))
    if funcs[0].head == "Name(next)" and len(args) == 2 and coll_is_none_arg(args[1]):
        et: str = generator_elem_ty(expr_type(m, env, args[0]))
        if et != "" and et != "unknown" and et != IR_NONE:
            return 1
    return 0


# Must match pa_dynamic_scalar. Integer zero is a value, not an exhaustion bit.
def dynamic_scalar_flags(ty: str) -> int:
    if ty == IR_FLOAT:
        return 1
    if ty == IR_BOOL:
        return 8
    if ty == IR_NONE:
        return 16
    return 0


def next_result_type(m: IrMod, env: Env, args: list[Node], et: str) -> str:
    if len(args) == 2 and expr_type(m, env, args[1]) != et:
        return "unknown"
    return et


def custom_next_default(m: IrMod, f: IrFn, env: Env, args: list[Node], ty: str) -> int:
    et: str = iter_m_ret(m.imports, ty, "__next__")
    obj: int = eval_before_args(m, f, env, args[0], args, 1)
    fallback: int = gen_expr(m, f, env, args[1])
    pin_borrow(m, f, fallback)
    joined: str = next_result_type(m, env, args, et)
    fallback = coerce(m, f, fallback, expr_type(m, env, args[1]), joined)
    result: int = fn_slot_new(f, joined)
    hs: int = e_push_handler(m, f)
    land: int = fn_new_block(f, "next.land")
    fetch: int = fn_new_block(f, "next.fetch")
    stop: int = fn_new_block(f, "next.stop")
    fail: int = fn_new_block(f, "next.raise")
    end: int = fn_new_block(f, "next.end")
    e_branch(m, f, e_setjmp_handler(m, f, hs), land, fetch)
    fn_switch(f, fetch)
    value: int = e_vcall(m, f, iter_m_slot(m.imports, ty, "__next__"), et, [obj])
    e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs, IR_INT)])
    # Conversion is outside the handler: only __next__ may signal exhaustion.
    if joined == "unknown" and et != "unknown":
        if et == IR_FLOAT:
            value = e_call_rt(m, f, "pa_any_from_f64", "unknown", [value])
        else:
            value = coerce(m, f, value, et, joined)
    e_store_slot(m, f, result, value)
    e_jump(m, f, end)
    fn_switch(f, land)
    e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs, IR_INT)])
    exc: int = e_const_str(m, f, intern_str(m, "StopIteration"))
    e_branch(m, f, e_call_rt(m, f, "pa_exc_matches", IR_BOOL, [exc]), stop, fail)
    fn_switch(f, fail)
    e_call_rt_void(m, f, "pa_exc_reraise", [])
    e_end_unreachable(m, f)
    fn_switch(f, stop)
    e_call_rt_void(m, f, "pa_exc_clear", [])
    if is_heap(m.imports, joined):
        rc_inc(m, f, fallback)
    elif joined == "unknown":
        rc_inc_unknown(m, f, fallback)
    e_store_slot(m, f, result, fallback)
    e_jump(m, f, end)
    fn_switch(f, end)
    out: int = e_load_slot(m, f, result, joined)
    if is_heap(m.imports, joined):
        e_store_slot(m, f, result, zero_value(m, f, joined))
        rc_temp_push_borrowed(m, f, out)
    elif joined == "unknown":
        e_store_slot(m, f, result, e_const_int(m, f, 0))
        rc_temp_push_unknown(m, f, out)
    return out


def custom_next_type(m: IrMod, env: Env, args: list[Node], ty: str) -> str:
    if (ty_is_cls(m.imports, ty) or pymodcls_is_ty(m.imports, ty)) and iter_m_total(m.imports, ty, "__next__", 0):
        et: str = iter_m_ret(m.imports, ty, "__next__")
        if et != "" and et != "unknown":
            return next_result_type(m, env, args, et)
    unsup("incompatible default for custom iterator")
    return ""


def gen_next_default(m: IrMod, f: IrFn, env: Env, args: list[Node], et: str) -> int:
    gv: int = eval_before_args(m, f, env, args[0], args, 1)
    ty: str = next_result_type(m, env, args, et)
    dt: str = expr_type(m, env, args[1])
    dv: int = gen_expr(m, f, env, args[1])
    pin_borrow(m, f, dv)
    dv = coerce(m, f, dv, dt, ty)
    if ty == IR_FLOAT:
        dv = e_mov(m, f, dv, IR_INT)
    own: int = e_const_int(m, f, own_kind_of(m.imports, ty))
    flags: int = dynamic_scalar_flags(et) if ty == "unknown" else 0
    if dt == IR_NONE and ty == "unknown":
        flags += 2
        if et == IR_INT:
            flags += 4
    box: int = e_const_int(m, f, flags)
    v: int = e_call_rt(m, f, "pa_next_default", "unknown", [gv, dv, own, box])
    if ty != "unknown":
        v = e_mov(m, f, v, ty)
    if is_heap(m.imports, ty) == 1:
        rc_temp_push_borrowed(m, f, v)
    elif ty == "unknown":
        rc_temp_push_unknown(m, f, v)
    return v


def gen_next_v(m: IrMod, f: IrFn, env: Env, arg: Node) -> int:
    # builtin_seq next(generator)：pa_gen_next → unknown 机器字 → retype(et)，
    # 堆元素进临时栈（借用口径）、unknown 元素保守 RcTempUnknown。
    gt: str = expr_type(m, env, arg)
    et: str = generator_elem_ty(gt)
    if et == "":
        et = "unknown"
    gv: int = gen_expr(m, f, env, arg)
    v: int = e_call_rt(m, f, "pa_gen_next", "unknown", [gv])
    if et != "unknown":
        v = e_mov(m, f, v, et)
    if is_heap(m.imports, et) == 1:
        rc_temp_push_borrowed(m, f, v)
    elif et == "unknown":
        rc_temp_push_unknown(m, f, v)
    return v

def gen_method_detect(m: IrMod, ci_name: str, b: Node, rt: str) -> str:
    # 方法级生成器判定：命中返回 generator[Y]（预扫描期调用，必须无副作用）。
    body: list[Node] = grp(b, "body:")
    if cov_has_yield_block(body) == 0:
        return ""
    y: str = gen_decl_elem_ty(m.imports, rt)
    if y == "":
        env: Env = Env()
        i: int = 0
        while i < len(b.args_info):
            a: ArgRec = b.args_info[i]
            if (a.kind == "posonly" or a.kind == "arg" or a.kind == "kwonly") and i > 0:
                t: str = hole_ann_safe(m.imports, a.ann)
                if t != "":
                    env.set(a.name, t)
            elif a.kind == "vararg" and i > 0:
                t = hole_ann_safe(m.imports, a.ann)
                if t == "":
                    t = "unknown"
                env.set(a.name, "list[" + t + "]")
            elif a.kind == "kwarg" and i > 0:
                t = hole_ann_safe(m.imports, a.ann)
                if t == "":
                    t = "unknown"
                env.set(a.name, "dict[str, " + t + "]")
            i += 1
        if len(b.args_info) > 0:
            env.set(b.args_info[0].name, ci_name)
        y = gen_infer_elem_ty_env(m, env, body)
        if y == "":
            return ""
    if not gen_block_ok(body):
        return ""
    return "generator[" + y + "]"

def compile_gen_method(m: IrMod, ci: Cls, j: int, fi: int) -> int:
    # 生成器方法：class_lower 经 compile_function_body → compile_suspendable
    # _function(owner 非空)；resume 在 fi、创建包装在 fi+1，vtable 槽指向包装。
    label: str = ci.name + "_" + ci.methods[j] + "_" + str(fi)
    gty: str = ci.method_rets[j]
    if gen_decl_elem_ty(m.imports, gty) == "":
        gen_unsup("generator element type " + gty)
    compile_gen_pair(m, label, fi, gty, grp(ci.method_defs[j], "body:"),
                     ci.method_pnames[j], ci.method_ptys[j], [], [], ci.body_plans[j])
    return fi + 1

def compile_gen_pair(m: IrMod, label: str, fidx: int, gty: str, body: list[Node],
                     pn: list[str], pt: list[str], caps: list[ClosureEntry],
                     checked: list[str], plan: BodyPlan) -> None:
    # resume 与创建包装共享已定型的参数和帧槽。
    resume: IrFn = IrFn(fidx, label + "$resume", IR_NONE)
    m.funcs.append(resume)
    wrapper: IrFn = IrFn(fidx + 1, label, gty)
    m.funcs.append(wrapper)
    # 对协程/生成器统一置 is_generator（语句 mark 抑制/return 钩子同一口径），
    # 本实现复用协程的 is_coro 钩子（gen_stmt_coro_hook / gen_return_coro_hook）。
    resume.is_coro = 1
    resume.gen_kind = 1
    resume.gen_yield_ty = gen_decl_elem_ty(m.imports, gty)
    # state id 从 1 起（0 保留给「未启动」的隐式状态）。
    resume.gen_state_next = 1
    gen_state_snap_init(resume)
    entry: int = fn_new_block(resume, "g.entry")
    start: int = fn_new_block(resume, "g.start")
    fn_switch(resume, start)
    resume.pnames = pn
    i: int = 0
    while i < len(pn):
        s: int = fn_slot_new(resume, pt[i])
        resume.slot_names[s] = pn[i]
        resume.params.append(s)
        resume.param_ty.append(pt[i])
        i += 1
    # 嵌套生成器将闭包环境保存在帧槽内。创建包装写入该槽，退出和 GC 按动态引用释放。
    if caps:
        es: int = fn_slot_new(resume, "unknown")
        resume.env_slot = es
        resume.ownership.acquire(es)
        resume.captures = caps
        resume.checked_cells = checked
    env: Env = bind_body_plan(m, resume, plan)
    # 帧内固定槽：mark -> exc_cur -> exc_top -> exc_tok。
    resume.gen_mark_slot = fn_slot_new(resume, IR_INT)
    resume.gen_exc_cur = fn_slot_new(resume, IR_INT)
    resume.gen_exc_top = fn_slot_new(resume, IR_INT)
    resume.gen_exc_tok = fn_slot_new(resume, IR_INT)
    # unknown 形参：创建包装 gen.set 前 retain 过一份，槽归帧所有（
    # slot_owned 标位），出口/close 路径按注册表释放。
    i = 0
    while i < len(resume.slot_ty):
        if not gen_frame_slot_ok(m.imports, resume.slot_ty[i]):
            gen_unsup("frame slot type " + resume.slot_ty[i])
        i += 1
    i = 0
    while i < len(resume.params):
        t0: str = resume.param_ty[i]
        if t0 == "unknown":
            resume.ownership.acquire(resume.params[i])
        i += 1
    # 被内层捕获的本帧形参/局部在第一次启动时建 cell（
    # compile_suspendable_function 的 create_cells()，位置在 mark/exc 槽之后、
    # stmts(f.body) 之前；跨挂起由帧槽注册表持有）。
    emit_cells(m, resume)
    try:
        gen_stmts(m, resume, env, body)
    except ValueError:
        # 生成器 body 里的未建模形态：保持 corpus B08 归桶文本前缀。
        gen_unsup("body lowering")
    # compile_suspendable_function：body 降级之后、gen_finish 之前做
    # 跨挂起溢出。生成器路径此前漏了这一步——yield 出现在子表达式里时
    # （three(1, (yield 1), 3)），挂起前已求值的实参/局部不落帧槽，续跑后按
    # 旧 vreg 读到的是帧指针（118_suspend_expr 的错值）。
    spill_across_suspends(m, resume)
    # body 降级期可能新分配帧槽（print 标志等）：再校验一次槽类型面。
    i = 0
    while i < len(resume.slot_ty):
        if not gen_frame_slot_ok(m.imports, resume.slot_ty[i]):
            gen_unsup("frame slot type " + resume.slot_ty[i])
        i += 1
    if not fn_term(resume):
        gen_finish(m, resume, -1, "")
    # close 路径：有 handler 快照的挂起点先生成 g.close 块，
    # 再统一 close.default。
    close_blocks: list[int] = []
    close_states: list[int] = []
    gen_close_replay(m, resume, env, close_blocks, close_states)
    close_default: int = fn_new_block(resume, "g.close.default")
    fn_switch(resume, close_default)
    cleanup_gen_mark(m, resume)
    release_heap_slots(m, resume)
    exc_leave_coro(m, resume)
    builder_emit(m, resume, rec_simple("gen.done"))
    # 入口分发（入口块指令在 body/close 之后发射：vreg 编号因此同序）。
    fn_switch(resume, entry)
    mk: int = e_call_rt(m, resume, "pa_rc_mark", IR_INT, [])
    e_store_slot(m, resume, resume.gen_mark_slot, mk)
    exc_enter_coro(m, resume)
    st_v: int = builder_def(m, resume, IR_INT, rec_simple("gen.state"))
    cl_v: int = builder_def(m, resume, IR_INT, rec_simple("gen.closing"))
    close_disp: int = fn_new_block(resume, "g.close.dispatch")
    normal_disp: int = fn_new_block(resume, "g.dispatch")
    throw_disp: int = fn_new_block(resume, "g.throw.dispatch")
    after_close: int = fn_new_block(resume, "g.not.closing")
    e_branch(m, resume, cl_v, close_disp, after_close)
    fn_switch(resume, after_close)
    exc_v: int = builder_def(m, resume, IR_INT, rec_simple("gen.exc"))
    e_branch(m, resume, exc_v, throw_disp, normal_disp)
    # 正常恢复分发：state == id -> （有 handler 快照先重挂）续跑块。
    cur: int = gen_dispatch_norm(m, resume, st_v, normal_disp)
    fn_switch(resume, cur)
    e_jump(m, resume, start)
    # 异常注入分发：重挂 handler 后在各挂起点重抛。
    tcur: int = gen_dispatch_throw(m, resume, st_v, throw_disp)
    fn_switch(resume, tcur)
    builder_emit(m, resume, rec_simple("gen.rethrow"))
    # close 分发：有 handler 快照的挂起点走 g.close 块。
    gen_dispatch_close(m, resume, st_v, close_disp, close_states, close_blocks,
                         close_default)
    guard_frame_locals(m, resume, start, close_states, close_blocks)
    # 创建包装：槽表与 resume 完全一致（cw->params/cw->slot_ty 拷贝）。
    i = 0
    while i < len(resume.slot_ty):
        fn_slot_new(wrapper, resume.slot_ty[i])
        wrapper.slot_names[i] = resume.slot_names[i]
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
    gv: int = builder_def(m, wrapper, gty, rec_frame("gen.new", -1, gidx, -1))
    i = 0
    while i < len(wrapper.params):
        s2: int = wrapper.params[i]
        t2: str = wrapper.param_ty[i]
        pv: int = e_load_slot(m, wrapper, s2, t2)
        if is_heap(m.imports, t2):
            rc_inc(m, wrapper, pv)
        elif t2 == "unknown":
            rc_inc_unknown(m, wrapper, pv)
        builder_emit(m, wrapper, rec_frame("gen.set", gv, s2, pv))
        i += 1
    if resume.env_slot >= 0:
        # 闭包环境：wrapper 从 %r10（mark_env_funcs 判定的 env 槽）取出，retain
        # 一份写进帧；resume 从同号槽读（这份引用归帧所有）。
        # wrapper.env_slot 同步登记：asm 侧经 lower_env_slots() 显式通道拿到该槽
        # （生成器包装的形参常是 unknown，文本推断会与 unknown 形参歧义）。
        wrapper.env_slot = resume.env_slot
        ev: int = e_load_slot(m, wrapper, resume.env_slot, "unknown")
        rc_inc_unknown(m, wrapper, ev)
        builder_emit(m, wrapper, rec_frame("gen.set", gv, resume.env_slot, ev))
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
            if i < len(resume.ownership.acquired) and resume.ownership.acquired[i] == 1:
                kd = 2
        elif is_heap(m.imports, sty2):
            # 堆槽：收到过非堆/unknown 源（slot_unknown）时帧销毁按注册表释放。
            if i < len(resume.ownership.dynamic) and resume.ownership.dynamic[i] == 1:
                kd = 2
            else:
                kd = 1
        if kd != 0:
            if ks != "":
                ks += ","
            ks += str(i) + ":" + str(kd)
        i += 1
    m.gen_meta.append(str(len(resume.slot_ty)) + "|" + str(fidx) + "|0|" + ks)
    py_scope_leave(m.imports)

def gen_method_rt(m: IrMod, label: str, b: Node, rt: str, asy_m: int) -> list[str]:
    # prescan 期方法返回类型：生成器方法返回 generator[Y]（含注解 Generator[Y]
    # 与 yield 推导）；返回 [最终返回类型, 生成器标记字符串]。
    gm_ann: str = ""
    if asy_m < 0 and rt[0:10] == "generator[" and gen_decl_elem_ty(m.imports, rt) != "":
        gm_ann = rt
        rt = ""
    if rt != "" and sup_ty(m.imports, rt) == 0:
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
    # 生成器对象方法调用的静态结果类型：
    # __next__/send → 元素类型；close → None；其余 fail-closed。
    if attr in ("__next__", "send", "throw"):
        return generator_elem_ty(bty)
    if attr == "close":
        return IR_NONE
    unsup("generator method ." + attr)
    return ""

# Snapshot stack membership at suspension; later pushes and pops must not change it.
def gen_ck_capture(f: IrFn) -> None:
    snapshot: list[CleanupEntry] = []
    for entry in f.cleanups:
        snapshot.append(entry)
    f.close_snapshots.append(snapshot)


def replay_finally(m: IrMod, f: IrFn, env: Env, entry: CleanupEntry) -> None:
    restore_loop: bool = not f.loops_end and entry.break_target >= 0
    if restore_loop:
        f.loops_end.append(entry.break_target)
        f.loops_cont.append(entry.continue_target)
        f.loops_ck.append(entry.loop_depth)
    gen_stmts(m, f, env, entry.body)
    if restore_loop:
        f.loops_end.pop()
        f.loops_cont.pop()
        f.loops_ck.pop()


def replay_close_stack(m: IrMod, f: IrFn, env: Env, entries: list[CleanupEntry], delegate: int) -> None:
    f.replaying_close = True
    # Defer a child close failure until all enclosing cleanup suites have run.
    pending: int = -1
    if delegate >= 0:
        pending = gen_close_child(m, f, delegate)
    for index in range(len(entries) - 1, -1, -1):
        entry: CleanupEntry = entries[index]
        if entry.kind == "awith":
            unsup("async with across generator close")
        elif entry.kind == "with":
            emit_with_cleanup(m, f, entry)
        elif entry.kind == "finally":
            replay_finally(m, f, env, entry)
    f.replaying_close = False
    # Detached handlers are freed in capture order, after replay in reverse order.
    for handler in entries:
        if ck_runtime_handler(handler.kind):
            e_call_rt_void(m, f, "pa_handler_free", [e_load_slot(m, f, handler.slot, IR_INT)])
    if pending >= 0:
        e_call_rt_void(m, f, "pa_exc_reraise_value_if", [e_load_slot(m, f, pending, "unknown")])
    cleanup_gen_mark(m, f)
    release_heap_slots(m, f)
    exc_leave_coro(m, f)


def gen_close_replay(m: IrMod, f: IrFn, env: Env, close_blocks: list[int],
                     close_states: list[int], sync_only: bool = False) -> None:
    # Replaying finally may emit additional suspension states (yield from).
    cursor: int = 0
    while cursor < len(f.gen_states):
        index: int = cursor
        state: int = f.gen_states[index]
        cursor += 1
        entries: list[CleanupEntry] = []
        if index < len(f.close_snapshots):
            entries = f.close_snapshots[index]
        delegate: int = delegate_at(f, index).child_slot
        needs_close: bool = delegate >= 0
        has_except: bool = False
        may_suspend: bool = False
        for entry in entries:
            if sync_only:
                if entry.kind == "awith":
                    may_suspend = True
                elif entry.kind == "finally":
                    for stmt in entry.body:
                        if async_subtree_has_await(stmt, 2) or stmt.head in ("For async", "With async"):
                            may_suspend = True
            if entry.kind == "handler":
                has_except = True
            if ck_runtime_handler(entry.kind):
                needs_close = True
        if not needs_close or may_suspend:
            continue
        block: int = fn_new_block(f, "g.close")
        fn_switch(f, block)
        if has_except and delegate < 0 and m.policy.generator_protocol:
            # A suspended except suite can consume GeneratorExit and return.
            gen_arm_handlers(m, f, gen_snap_hs(f, index), gen_snap_hl(f, index), "g.close.arm")
            mod_raise_type_msg(m, f, "GeneratorExit", "")
        else:
            replay_close_stack(m, f, env, entries, delegate)
        builder_emit(m, f, rec_simple("gen.done"))
        close_blocks.append(block)
        close_states.append(state)
