# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_with.py —— R50：With 语句降级（__enter__/__exit__ 正常路径 + setjmp
# 异常路径；文件对象走 pa_file_close；早退（return/break/continue）走 handler_discard）。
# 顺序契约：lower_stmt.py → lower_with.py → lower_mod.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

def gen_for_range_call(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node,
                       iter_n: Node) -> None:
    # stage0 lower_for_range：range(...) 作迭代源。常量步长走方向已知的计数
    # 循环；动态步长走 lower_for_range_core(dyn_step=true)（运行期定方向）。
    # 协程/生成器帧里 vreg 不跨挂起存活：上界/步长落帧槽（coro_* 口径）。
    args: list[Node] = range_call_args(iter_n)
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        # stage0 lower_for_range/range_obj：range 循环变量必须是名字。
        unsup("for-loop variable must be a name for range()")
    step: int = 1
    neg: int = 0
    dyn: int = 0
    if len(args) == 3:
        sn: Node = args[2]
        if is_const_int_node(sn) == 0:
            dyn = 1
        else:
            step = const_int_node(sn)
            if step == 0:
                unsup("range step zero")
            if step < 0:
                neg = 1
    start: int = 0
    if len(args) == 1:
        start = e_const_int(m, f, 0)
    else:
        start = gen_expr(m, f, env, args[0])
    stop_arg: Node = args[0]
    if len(args) > 1:
        stop_arg = args[1]
    stop: int = gen_expr(m, f, env, stop_arg)
    if dyn == 1:
        step_v: int = gen_expr(m, f, env, args[2])
        gen_for_range_dyn(m, f, env, n, tg, start, stop, step_v)
        return
    ctr: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, ctr, start)
    stop_slot: int = coro_stop_slot(m, f, stop)
    cond: int = fn_new_block(f, "for.cond")
    body: int = fn_new_block(f, "for.body")
    incr: int = fn_new_block(f, "for.incr")
    end: int = fn_new_block(f, "for.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if len(og) > 0:
        orelse = fn_new_block(f, "for.else")
    # 循环水位 mark（stage0 lower_for）：body 入口 + incr/orelse/end 各一次
    # cleanup；循环净 push 为 0 时整条脚手架删除（只留 vreg 空洞）。
    pushes_before_loop: int = f.rc_pushes
    loop_mark: list[int] = coro_loop_mark_emit(m, f)
    e_jump(m, f, cond)
    fn_switch(f, cond)
    cv: int = e_load_slot(m, f, ctr, IR_INT)
    cmp_kind: str = "lt"
    if neg == 1:
        cmp_kind = "gt"
    cc: int = e_cmp(m, f, cmp_kind, cv, coro_stop_load(m, f, stop, stop_slot))
    e_branch(m, f, cc, body, orelse)
    fn_switch(f, body)
    coro_loop_clean(m, f, loop_mark)
    iv: int = e_load_slot(m, f, ctr, IR_INT)
    gen_assign_to(m, f, env, tg, iv, IR_INT)
    f.loops_end.append(end)
    f.loops_cont.append(incr)
    f.loops_ck.append(len(f.ck_kind))
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
    f.loops_ck.pop()
    if not fn_term(f):
        e_jump(m, f, incr)
    fn_switch(f, incr)
    coro_loop_clean(m, f, loop_mark)
    iv2: int = e_load_slot(m, f, ctr, IR_INT)
    step_c: int = e_const_int(m, f, step)
    iv3: int = e_bin(m, f, "add", iv2, step_c)
    e_store_slot(m, f, ctr, iv3)
    e_jump(m, f, cond)
    fn_switch(f, orelse)
    coro_loop_clean(m, f, loop_mark)
    if len(og) > 0:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)
    coro_loop_clean(m, f, loop_mark)
    coro_loop_done(m, f, loop_mark, pushes_before_loop)

# ── R50：With 语句降级（stage0 lower/stmt_with.cpp 逐句对齐）────────────────
#
# IR 形态（stage0 -O0 + 简化开关，见 tools/selfhost_asm_diff.sh 的固定 env）：
#   with.body / with.land / with.end 三块 + handler_push/setjmp/branch；正常路径
#   handler_leave + __exit__(None,None,None) + jump end；landing pad（setjmp 非 0）
#   handler_leave + __exit__(exc_type_name, exc_message, None) + branch：__exit__
#   返回真值 → pa_exc_clear + jump end（抑制），否则 pa_exc_reraise + 死块。
# 文件对象分支没有 suppress 分支（close 后直接 reraise）。
# 早退（return/break/continue 穿过 with）用 pa_handler_discard + __exit__(None×n)
# （stage0 emit_cleanup_exits 的 With/FileClose 分支）。
#
# 未建模一律 fail-closed：async with、Optional 管理器（guard_not_none 的额外指令）、
# 带参 __enter__、装饰后的 __enter__/__exit__（类装饰器本就不在 CLASSES 子集）、
# 混合 as 目标（parser 只把 as 名平铺进 n.labels，混合形态无法按 item 对应）。


def with_name_node(nm: str) -> Node:
    # as 目标名 -> Name 叶节点（desugar 组不在 canonical 编译器拼接里，不能借
    # mk_name；parser 的 Node 构造只填 kind/head，行号 0 不参与 IR 行号）。
    nd: Node = Node()
    nd.kind = "LEAF"
    nd.head = "Name(" + nm + ")"
    return nd


def with_item_target(n: Node, idx: int) -> str:
    # WITH 节点：kids = 各 item 的 context 表达式；labels = 平铺的 as 目标名。
    # parser 只登记名字（collect_target_heads），全部 item 带 as 或全不带时可按
    # 序对应；混合/元组解包形态在 gen_with 入口 fail-closed。
    if len(n.labels) == 0:
        return ""
    return n.labels[idx]


def with_mgr_ctx_ty(m: IrMod, env: Env, ctx: Node) -> str:
    ct: str = expr_type(m, env, ctx)
    # stage0 strip_optional + guard_not_none：Optional 管理器多一条运行期判空
    # 指令（guard_not_none），本段未建模 → fail-closed，绝不静默发错 IR。
    if ct.find(" | ") >= 0:
        unsup("optional with-manager type " + ct)
    if ct == "":
        unsup("cannot infer with-manager type")
    return ct


def with_mgr_info(m: IrMod, env: Env, ctx: Node) -> list[str]:
    # 返回 [kind, enter_slot, enter_ret, exit_slot, exit_ret, exit_nargs, mgr_ty]：
    #   kind = "file" / "cls"（模块内 CLASSES）/ "pm"（纯 Python 模块类）；
    #   enter/exit_slot 是 vcall 槽号（"-1" 表示文件对象走 pa_file_close）。
    ct: str = with_mgr_ctx_ty(m, env, ctx)
    if ct == IR_FILE:
        return ["file", "-1", IR_FILE, "-1", IR_NONE, "0", ct]
    ci: int = cls_find(ct)
    if ci >= 0:
        cl: Cls = CLASSES[ci]
        mi_en: int = cls_method_find(cl, "__enter__")
        mi_ex: int = cls_method_find(cl, "__exit__")
        if mi_en < 0 or mi_ex < 0:
            unsup("with manager " + ct + " lacks __enter__/__exit__")
        en_ret: str = cl.method_rets[mi_en]
        ex_ret: str = cl.method_rets[mi_ex]
        npos_en: int = len(cl.method_ptys[mi_en]) - 1
        npos_ex: int = len(cl.method_ptys[mi_ex]) - 1
        if npos_en > 0:
            # stage0 bind_args 会给 __enter__ 补默认实参；未建模。
            unsup("__enter__ with parameters: " + ct)
        if npos_ex < 0:
            unsup("__exit__ signature: " + ct)
        return ["cls", str(cl.method_slots[mi_en]), en_ret,
                str(cl.method_slots[mi_ex]), ex_ret, str(npos_ex), ct]
    pci: int = pymodcls_by_ty(ct)
    if pci >= 0:
        row_en: int = pymodcls_method_row(pci, "__enter__")
        row_ex: int = pymodcls_method_row(pci, "__exit__")
        if row_en < 0 or row_ex < 0:
            unsup("with manager " + ct + " lacks __enter__/__exit__")
        if PM_M_KIND[row_en] != 0 or PM_M_KIND[row_ex] != 0:
            unsup("decorated __enter__/__exit__: " + ct)
        en_ret2: str = PM_M_RET[row_en]
        ex_ret2: str = PM_M_RET[row_ex]
        if en_ret2 == "":
            unsup("__enter__ return type unknown: " + ct)
        if ex_ret2 == "":
            ex_ret2 = IR_NONE
        if len(PM_M_PTYS[row_en]) > 0:
            unsup("__enter__ with parameters: " + ct)
        return ["pm", str(PM_M_SLOT[row_en]), en_ret2,
                str(PM_M_SLOT[row_ex]), ex_ret2, str(len(PM_M_PTYS[row_ex])), ct]
    unsup("with requires a class instance with __enter__/__exit__ (got " + ct + ")")
    return []


def with_enter_ret_ty(m: IrMod, env: Env, ctx: Node) -> str:
    # 类型推断用：as 目标的静态类型（文件对象 as f → file；类 → __enter__ 返回类型；
    # 模块类 → 方法表返回类型）。
    info: list[str] = with_mgr_info(m, env, ctx)
    if info[0] == "file":
        return IR_FILE
    return info[2]


def with_emit_file_close(m: IrMod, f: IrFn, mgr_slot: int) -> int:
    # stage0 emit_exit_call 的 FileClose 分支：pa_file_close + const_bool(false)
    #（返回的 bool 在两条路径上都只发不用，指令必须发）。
    e_call_rt_void(m, f, "pa_file_close", [e_load_slot(m, f, mgr_slot, IR_FILE)])
    return e_const_bool(m, f, 0)


def with_emit_exit_call(m: IrMod, f: IrFn, mgr_slot: int, exit_slot: int,
                        exit_ret: str, nargs: int, exceptional: int) -> int:
    # stage0 emit_exit_call 的类分支：实参按 exceptional 填
    # exc_type_name / exc_message / None；管理器槽按槽类型 load（stage0 传
    # t_unknown 后回退槽类型）。__exit__ 返回堆值时 def_heap 进临时栈。
    args: list[int] = []
    i: int = 0
    while i < nargs:
        if exceptional == 1 and i == 0:
            ts: int = e_call_rt(m, f, "pa_exc_type_name", IR_STR, [])
            # stage0 push_temp：进临时栈但**不进** fresh（不是新分配值）。
            rc_temp_push_borrowed(m, f, ts)
            args.append(ts)
        elif exceptional == 1 and i == 1:
            ms: int = e_call_rt(m, f, "pa_exc_message", IR_STR, [])
            rc_temp_push_borrowed(m, f, ms)
            args.append(ms)
        else:
            args.append(e_const_none(m, f))
        i += 1
    if exceptional == 1:
        # stage0 emit_exit_call：__exit__ 可以自行抛出并捕获异常。先提取参数，
        # 再让原异常进入独立作用域（返回的 str 是新建堆串，直接释放）。
        ev0: int = e_call_rt(m, f, "pa_exc_accept", IR_STR, [])
        rc_dec(m, f, ev0)
    argv: list[int] = []
    argv.append(e_load_slot(m, f, mgr_slot, f.slot_ty[mgr_slot]))
    i = 0
    while i < len(args):
        argv.append(args[i])
        i += 1
    rt: str = exit_ret
    if rt == "":
        rt = IR_NONE
    v: int = e_vcall(m, f, exit_slot, rt, argv)
    if is_heap(rt):
        rc_temp_push(m, f, v)
    return v


def with_save_info(f: IrFn, mgr_slot: int, exit_slot: int, exit_ret: str,
                   exit_nargs: int) -> None:
    # clean_push 之后把本项的清理信息填到栈顶（早退路径 emit_cleanup_exits 用）。
    i: int = len(f.ck_kind) - 1
    f.ck_mgr[i] = mgr_slot
    f.ck_exit[i] = exit_slot
    f.ck_ret[i] = exit_ret
    f.ck_nargs[i] = exit_nargs


def gen_with(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    if n.head != "With":
        # async with：__aenter__/__aexit__ + 挂起快照（suspend_on_awaitable），
        # 本段未建模。
        unsup("async with")
    ni: int = len(n.kids)
    if ni == 0:
        unsup("with without items")
    if len(n.labels) != 0 and len(n.labels) != ni:
        unsup("with: mixed/tuple as targets")
    wbody: list[Node] = grp(n, "")
    gen_with_item(m, f, env, n, 0, wbody)


def gen_with_item(m: IrMod, f: IrFn, env: Env, n: Node, idx: int,
                  wbody: list[Node]) -> None:
    ni: int = len(n.kids)
    if idx >= ni:
        gen_stmts(m, f, env, wbody)
        return
    ctx: Node = n.kids[idx]
    tgt: str = with_item_target(n, idx)
    info: list[str] = with_mgr_info(m, env, ctx)
    kind: str = info[0]
    mgr_ty: str = info[6]
    mgr: int = gen_expr(m, f, env, ctx)
    ms: int = fn_slot_new(f, mgr_ty)
    store_tmp_slot(m, f, ms, mgr, mgr_ty)
    en_ret: str = info[2]
    if kind == "file":
        # stage0 File 分支：as f 绑定的是文件对象本身（不是 __enter__ 结果）。
        if tgt != "":
            gen_assign_to(m, f, env, with_name_node(tgt), mgr, mgr_ty)
    else:
        en_slot: int = int(info[1])
        mgr_v: int = e_load_slot(m, f, ms, mgr_ty)
        ev: int = e_vcall(m, f, en_slot, en_ret, [mgr_v])
        if is_heap(en_ret):
            rc_temp_push(m, f, ev)
        if tgt != "":
            gen_assign_to(m, f, env, with_name_node(tgt), ev, en_ret)
    # stage0 Lowerer::push_handler + setjmp_handler（R50 原语段提供）：
    # e_push_handler 会置 IrFn.has_handlers=1（asm 的 setjmp handler-hazard
    # 槽不提升判据），handler 槽按槽号顺序分配（IR 逐字节）。
    hs: int = e_push_handler(m, f)
    sj: int = e_setjmp_handler(m, f, hs)
    # 块创建顺序 = stage0：body → land → end（在 body 内容之前）。
    body: int = fn_new_block(f, "with.body")
    land: int = fn_new_block(f, "with.land")
    endb: int = fn_new_block(f, "with.end")
    e_branch(m, f, sj, land, body)
    fn_switch(f, body)
    clean_push(f, "with", hs, [])
    if kind == "file":
        with_save_info(f, ms, -1, IR_NONE, 0)
    else:
        with_save_info(f, ms, int(info[3]), info[4], int(info[5]))
    gen_with_item(m, f, env, n, idx + 1, wbody)
    clean_pop(f)
    if not fn_term(f):
        e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs, IR_INT)])
        if kind == "file":
            with_emit_file_close(m, f, ms)
        else:
            with_emit_exit_call(m, f, ms, int(info[3]), info[4], int(info[5]), 0)
        e_jump(m, f, endb)
    fn_switch(f, land)
    e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs, IR_INT)])
    if kind == "file":
        # stage0 的 landing pad 对 FileClose 同样发 const.bool(false) + branch
        #（抑制分支是死代码但指令照发），rethrow 走新的裸重抛 pa_reraise。
        keepf: int = with_emit_file_close(m, f, ms)
        suppress_f: int = fn_new_block(f, "with.suppress")
        rethrow_f: int = fn_new_block(f, "with.rethrow")
        e_branch(m, f, keepf, suppress_f, rethrow_f)
        fn_switch(f, suppress_f)
        e_call_rt_void(m, f, "pa_exc_done", [])
        e_jump(m, f, endb)
        fn_switch(f, rethrow_f)
        e_call_rt_void(m, f, "pa_reraise", [])
        end_unreachable(f)
    else:
        keep: int = with_emit_exit_call(m, f, ms, int(info[3]), info[4], int(info[5]), 1)
        suppress: int = fn_new_block(f, "with.suppress")
        rethrow: int = fn_new_block(f, "with.rethrow")
        e_branch(m, f, keep, suppress, rethrow)
        fn_switch(f, suppress)
        e_call_rt_void(m, f, "pa_exc_done", [])
        e_jump(m, f, endb)
        fn_switch(f, rethrow)
        e_call_rt_void(m, f, "pa_reraise", [])
        end_unreachable(f)
    fn_switch(f, endb)

def sorted_key_text(ty: str) -> str:
    # R56 covunk / R73 B13：pa_sorted_list 第 3 实参 = 元素类型的运行期比较描述串。
    # stage0 sort_desc 口径：只有元素 sort_kind==4（big/tuple/list）才有描述串，
    # 标量/类/unknown（kind 0/1/2/3/5/6）一律 ""。
    et: str = list_inner_ty(ty)
    if et == "big":
        return "b"
    if ty_is_tuple_ty(et) == 1 or ty_is_list_ty(et) == 1:
        td: str = ty_sort_desc(et)
        if td == "":
            unsup("sorted on " + ty + " (element type descriptor)")
        return td
    return ""


def ty_sort_desc(t: str) -> str:
    # pa_sorted_list 描述串的单类型编码（stage0 expr_ops_eq.cpp append_sort_desc
    # 逐条移植）：i/f/s 标量、u = u64 无符号、b = big、l+子 = list/变长 tuple、
    # t+arity+逐位置 = 定长 tuple、x = 机器字（unknown/类/其它）。"" = 预算超限。
    return ty_sort_desc_d(t, 0)


def ty_sort_desc_d(t: str, depth: int) -> str:
    if depth > 12:
        return ""
    if t == IR_INT or t == IR_BOOL or t == IR_NONE:
        return "i"
    if t == "u64":
        return "u"
    if t == IR_FLOAT:
        return "f"
    if t == IR_STR:
        return "s"
    if t == "big":
        return "b"
    if ty_is_list_ty(t) == 1:
        inner: str = list_inner_ty(t)
        if inner == "":
            inner = "unknown"
        sub: str = ty_sort_desc_d(inner, depth + 1)
        if sub == "":
            return ""
        return "l" + sub
    if ty_is_tuple_ty(t) == 1:
        ets: list[str] = tuple_elem_tys(t)
        if len(ets) == 2 and ets[1] == "...":
            # 变长 tuple：stage0 按 list 形态编码（'l' + 元素描述）。
            sub2: str = ty_sort_desc_d(ets[0], depth + 1)
            if sub2 == "":
                return ""
            return "l" + sub2
        if len(ets) == 0:
            # 裸/空 tuple：stage0 按变长形态（'l' + unknown 的 'x'）。
            return "lx"
        # stage0 backend：tuple 描述串 = "t" + 元素个数（1 字节原始值）+ 各元素描述。
        s: str = "t" + chr(len(ets))
        i: int = 0
        while i < len(ets):
            d: str = ty_sort_desc_d(ets[i], depth + 1)
            if d == "":
                return ""
            s += d
            i += 1
        return s
    # 定宽整数/类/bytes/unknown 等：stage0 default 编码 x（机器字比较）。
    return "x"


def sorted_norm_ty(st: str) -> str:
    # R73 B13：sorted(str)/sorted(unknown) 的排序输入类型 = stage0 seq_as_list
    # 物化后的 list[str]/list[unknown]（其余类型原样）。
    if st == IR_STR:
        return "list[str]"
    if st == "unknown":
        return "list[unknown]"
    return st


def sorted_src_value(m: IrMod, f: IrFn, env: Env, arg: Node, st: str) -> int:
    # sorted 输入求值：str/unknown 先物化成 list（新堆 list 进临时栈）；其余沿用
    # lower_set.sorted_input_val（set → keys 列表）。
    if st == IR_STR:
        v: int = gen_expr(m, f, env, arg)
        r: int = e_call_rt(m, f, "pa_str_to_list", "list[str]", [v])
        rc_temp_push_borrowed(m, f, r)
        return r
    if st == "unknown":
        v2: int = gen_expr(m, f, env, arg)
        r2: int = e_call_rt(m, f, "pa_any_iter_list", "list[unknown]", [v2])
        rc_temp_push_borrowed(m, f, r2)
        return r2
    return sorted_input_val(m, f, env, arg)
