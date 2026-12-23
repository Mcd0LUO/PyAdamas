# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_raise.py —— setjmp1 新增段：lower_stmt.py 尾段按原行序切出（for-dict 降级 +
# G15 异常处理/raise 降级 → 单文件 <=1200 行硬限）；逻辑不变，纯文本切片。
# 顺序契约：lower_stmt.py → lower_raise.py → lower_stmt2.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

def iter_m_param_ty(imports_ctx: PyImportContext, ity: str, name: str, pos: int) -> str:
    # 方法第 pos 个显式形参（不含 self）的静态类型；未注解/未建模返回 ""。
    if ty_is_cls(imports_ctx, ity):
        ci: int = cls_find(imports_ctx, ity)
        mi: int = cls_method_find(imports_ctx.registry.items[ci], name)
        if mi < 0:
            return ""
        if pos + 1 >= len(imports_ctx.registry.items[ci].method_ptys[mi]):
            return ""
        return imports_ctx.registry.items[ci].method_ptys[mi][pos + 1]
    pci: int = pymodcls_by_ty(imports_ctx, ity)
    if pci < 0:
        return ""
    row: int = pymodcls_method_row(imports_ctx, pci, name)
    if row < 0:
        return ""
    if pos >= len(imports_ctx.methods[row].signature.params):
        return ""
    return imports_ctx.methods[row].signature.params[pos]


def gen_for_iter_class(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node,
                       it: int, it_ty: str, et: str) -> None:
    # stage0 Lowerer::lower_for_iter_class 的逐句复刻。注意 handler push 这里
    # **不走** e_push_handler（stage0 直接 call_runtime(HandlerPush) 不置
    # has_handlers → asm 的 regalloc hazard 判据不生效，逐字节契约要求一致）。
    next_try: int = fn_new_block(f, "for.iter.next")
    fetch: int = fn_new_block(f, "for.iter.fetch")
    land: int = fn_new_block(f, "for.iter.land")
    reraise_b: int = fn_new_block(f, "for.iter.reraise")
    body: int = fn_new_block(f, "for.iter.body")
    end: int = fn_new_block(f, "for.iter.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if og:
        orelse = fn_new_block(f, "for.iter.else")
    hs_slot: int = fn_slot_new(f, IR_INT)
    e_jump(m, f, next_try)
    fn_switch(f, next_try)
    h: int = e_call_rt(m, f, "pa_handler_push", IR_INT, [])
    e_store_slot(m, f, hs_slot, h)
    sj: int = e_setjmp_handler(m, f, hs_slot)
    e_branch(m, f, sj, land, fetch)
    fn_switch(f, fetch)
    slot: int = iter_m_slot(m.imports, it_ty, "__next__")
    ev: int = e_vcall(m, f, slot, et, [it])
    e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs_slot, IR_INT)])
    if is_heap(m.imports, et) == 1:
        # stage0 push_temp（不是 def_heap）：进临时栈但不进 fresh —— 随后
        # store_global 的 move_fresh 不命中，走 retain（rc_inc）。
        rc_temp_push_borrowed(m, f, ev)
    gen_assign_to(m, f, env, tg, ev, et)
    # 局部循环变量按元素类型流敏感窄化；全局保持声明的静态类型（stage0
    # 的全局类型不随循环变量回写：print(全局) 按 unknown 走 pa_print_any）。
    for_target_set_env(m, f, env, tg, et, 1)
    e_jump(m, f, body)
    fn_switch(f, land)
    e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs_slot, IR_INT)])
    stop_s: int = e_const_str(m, f, intern_str(m, "StopIteration"))
    mm: int = e_call_rt(m, f, "pa_exc_matches", IR_BOOL, [stop_s])
    stop_ok: int = fn_new_block(f, "for.iter.stop")
    e_branch(m, f, mm, stop_ok, reraise_b)
    fn_switch(f, reraise_b)
    e_call_rt_void(m, f, "pa_exc_reraise", [])
    e_end_unreachable(m, f)
    fn_switch(f, stop_ok)
    e_call_rt_void(m, f, "pa_exc_clear", [])
    e_jump(m, f, orelse)
    fn_switch(f, body)
    f.loops_end.append(end)
    f.loops_cont.append(next_try)
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
    if not fn_term(f):
        e_jump(m, f, next_try)
    fn_switch(f, orelse)
    if og:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)


def classic_iter_elem_ty(imports_ctx: PyImportContext, ity: str) -> str:
    # 仅识别 __iter__ 返回另一个带 __next__ 的类/模块类迭代器。生成器仍由
    # 既有 user_iter_list_ty/user_iter_to_list_v 处理；其它容器和动态
    # unknown 不在本专用分支中扩大支持面。
    if not (ty_is_cls(imports_ctx, ity) or pymodcls_is_ty(imports_ctx, ity)):
        return ""
    if not iter_m_total(imports_ctx, ity, "__iter__", 0):
        return ""
    it_ty: str = iter_m_ret(imports_ctx, ity, "__iter__")
    if generator_elem_ty(it_ty) != "":
        return ""
    if not (ty_is_cls(imports_ctx, it_ty) or pymodcls_is_ty(imports_ctx, it_ty)):
        return ""
    if not iter_m_total(imports_ctx, it_ty, "__next__", 0):
        return ""
    et: str = iter_m_ret(imports_ctx, it_ty, "__next__")
    if et == "":
        et = "unknown"
    return "list[" + et + "]"


def user_class_iter_to_list(m: IrMod, f: IrFn, env: Env, arg: Node,
                            ct: str) -> int:
    it_ty: str = iter_m_ret(m.imports, ct, "__iter__")
    obj: int = gen_expr(m, f, env, arg)
    return user_class_iter_to_list_v(m, f, obj, ct, it_ty)


def user_class_iter_to_list_v(m: IrMod, f: IrFn, obj: int, ct: str,
                              it_ty: str) -> int:
    # 与 gen_for_iter_class 使用同一套 __next__/StopIteration 异常边，但把
    # 循环体换成 list.append。迭代器返回值和每个元素都经临时槽持有。
    et: str = iter_m_ret(m.imports, it_ty, "__next__")
    if et == "":
        et = "unknown"
    lt: str = "list[" + et + "]"
    ko: int = heap_kind_const(m.imports, et)
    out: int = e_call_rt(m, f, "pa_list_new", lt,
                         [e_const_int(m, f, 0), e_const_int(m, f, ko)])
    rc_temp_push_borrowed(m, f, out)

    it: int = e_vcall(m, f, iter_m_slot(m.imports, ct, "__iter__"),
                      it_ty, [obj])
    push_call_ret(m, f, it, it_ty)
    it_slot: int = fn_slot_new(f, it_ty)
    store_gen_slot(m, f, it_slot, it, it_ty)

    next_try: int = fn_new_block(f, "classic_iter.next")
    fetch: int = fn_new_block(f, "classic_iter.fetch")
    land: int = fn_new_block(f, "classic_iter.land")
    reraise_b: int = fn_new_block(f, "classic_iter.reraise")
    end: int = fn_new_block(f, "classic_iter.end")

    e_jump(m, f, next_try)
    fn_switch(f, next_try)
    hs_slot: int = fn_slot_new(f, IR_INT)
    handler: int = e_call_rt(m, f, "pa_handler_push", IR_INT, [])
    e_store_slot(m, f, hs_slot, handler)
    sj: int = e_setjmp_handler(m, f, hs_slot)
    e_branch(m, f, sj, land, fetch)

    fn_switch(f, fetch)
    ev: int = e_vcall(m, f, iter_m_slot(m.imports, it_ty, "__next__"),
                      et, [e_load_slot(m, f, it_slot, it_ty)])
    e_call_rt_void(m, f, "pa_handler_leave",
                   [e_load_slot(m, f, hs_slot, IR_INT)])

    ev_slot: int = fn_slot_new(f, et)
    store_gen_slot(m, f, ev_slot, ev, et)
    if is_heap(m.imports, et) == 1:
        rc_dec(m, f, ev)
    elif et == "unknown":
        rc_dec_unknown(m, f, ev)
    ev2: int = e_load_slot(m, f, ev_slot, et)
    if is_heap(m.imports, et) == 1:
        rc_inc(m, f, ev2)
    elif et == "unknown":
        rc_inc_unknown(m, f, ev2)
    e_call_rt_void(m, f, "pa_list_append",
                   [out, ev2, e_const_int(m, f, ko)])
    e_jump(m, f, next_try)

    fn_switch(f, land)
    e_call_rt_void(m, f, "pa_handler_leave",
                   [e_load_slot(m, f, hs_slot, IR_INT)])
    stop_s: int = e_const_str(m, f, intern_str(m, "StopIteration"))
    matches: int = e_call_rt(m, f, "pa_exc_matches", IR_BOOL, [stop_s])
    stop_ok: int = fn_new_block(f, "classic_iter.stop")
    e_branch(m, f, matches, stop_ok, reraise_b)

    fn_switch(f, reraise_b)
    e_call_rt_void(m, f, "pa_exc_reraise", [])
    e_end_unreachable(m, f)

    fn_switch(f, stop_ok)
    e_call_rt_void(m, f, "pa_exc_clear", [])
    e_jump(m, f, end)
    fn_switch(f, end)
    return out


def gen_for_iter_proto(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node,
                       iter_n: Node, ity: str) -> None:
    # stage0 lower_for_seq 的 TyKind::Class 分支：序列求值 + 循环期持有引用 →
    # 调 __iter__（heap 返回进临时栈）→ 返回类型含 __next__ 时走经典协议。
    if not iter_m_total(m.imports, ity, "__iter__", 0):
        unsup("for iterable type " + ity + " (no usable __iter__)")
    m.cur_line = n.line
    seq: int = gen_expr(m, f, env, iter_n)
    if is_heap(m.imports, ity) == 1 and fresh_take(f, seq) == 0:
        rc_inc(m, f, seq)
        e_call_rt_void(m, f, "pa_rc_temp", [seq])
        f.rc_pushes += 1
    it_ty: str = iter_m_ret(m.imports, ity, "__iter__")
    it: int = e_vcall(m, f, iter_m_slot(m.imports, ity, "__iter__"), it_ty, [seq])
    if is_heap(m.imports, it_ty) == 1:
        rc_temp_push(m, f, it)
    elif it_ty == "unknown":
        # stage0 dunder_call 的 def_heap：unknown 返回走保守 RcTempUnknown。
        rc_temp_push_unknown(m, f, it)
    if ty_is_cls(m.imports, it_ty) or pymodcls_is_ty(m.imports, it_ty):
        if iter_m_total(m.imports, it_ty, "__next__", 0):
            et: str = iter_m_ret(m.imports, it_ty, "__next__")
            if is_name_expr(tg):
                tt: str = for_target_ty(m, f, env, tg)
                if tt not in ("", "unknown"):
                    et = tt
            gen_for_iter_class(m, f, env, n, tg, it, it_ty, et)
            return
    # cover1：__iter__ 返回 generator/list/str/bytes/tuple/unknown 的续接
    # 路径（stage0 lower_for_seq 在 dunder 之后按返回类型继续；dict/set 仍未建模）。
    gen_for_iter_cont(m, f, env, n, tg, it, it_ty)
def gen_for_seq(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node, iter_n: Node,
                kind: int) -> None:
    # heapval：stage0 lower_for_seq 的逐字节复刻（序列求值 + 循环期持有一份
    # 引用）。循环体公共后缀见 lower_for_cls.gen_for_seq_iter（cover1 抽出，
    # 供「类 __iter__ 返回内建容器」的续接路径共用；两条路径的后缀 IR 完全同形）。
    ity: str = expr_type(m, env, iter_n)
    ety: str = for_seq_elem_ty(m.imports, ity, kind)
    m.cur_line = n.line
    it: int = gen_expr(m, f, env, iter_n)
    if fresh_take(f, it) == 0:
        # 借用序列补一份引用交给临时栈（循环期间持有，语句边界 cleanup 释放）；
        # 新分配的值已经在临时栈上，无需再补。
        rc_inc(m, f, it)
        e_call_rt_void(m, f, "pa_rc_temp", [it])
        f.rc_pushes += 1
    gen_for_seq_iter(m, f, env, n, tg, it, ity, kind, ety)

def e_end_unreachable(m: IrMod, f: IrFn) -> None:
    # stage0 end_unreachable：raise 之后开一个无终结指令的死块（块名 unreachable）。
    fn_switch(f, fn_new_block(f, "unreachable"))


def e_raise_runtime(m: IrMod, f: IrFn, msg: str) -> None:
    # stage0 raise_rt(Raise)：pa_raise(const str "RuntimeError", const str msg)；
    # 零开销 try 保护区内映射成 _Unwind 版 pa_eh_raise（raise_rt 的 zc 口径）。
    t: int = e_const_str(m, f, intern_str(m, "RuntimeError"))
    mv: int = e_const_str(m, f, intern_str(m, msg))
    if f.zc_depth > 0:
        e_call_rt_void(m, f, "pa_eh_raise", [t, mv])
        return
    e_call_rt_void(m, f, "pa_raise", [t, mv])


def gen_for_dict(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node, iter_n: Node) -> None:
    # heapval：stage0 lower_for_seq 的 dict 形态（按键插入序迭代 key）。
    # 条件块里先查「大小变化 → RuntimeError」，再查「key 集合变化 → RuntimeError」
    # （pa_dict_version 版本槽），之后才是 i < len 的下标循环；key_at 返回借用。
    ity: str = expr_type(m, env, iter_n)
    kty: str = m.semantic.types.dict_key(ity)
    if kty == "":
        unsup("dict key type " + ity)
    m.cur_line = n.line
    it: int = gen_expr(m, f, env, iter_n)
    if fresh_take(f, it) == 0:
        rc_inc(m, f, it)
        e_call_rt_void(m, f, "pa_rc_temp", [it])
        f.rc_pushes += 1
    nv: int = e_len(m, f, it)
    ctr: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, ctr, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "for.cond")
    body: int = fn_new_block(f, "for.body")
    incr: int = fn_new_block(f, "for.incr")
    end: int = fn_new_block(f, "for.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if og:
        orelse = fn_new_block(f, "for.else")
    loop_mark: list[int] = rc_mark_emit(m, f)
    pushes_before_loop: int = f.rc_pushes
    # 版本槽：入口处记一次 pa_dict_version（循环内变 key 集合 → RuntimeError）。
    ver: int = fn_slot_new(f, IR_INT)
    ver0: int = e_call_rt(m, f, "pa_dict_version", IR_INT, [it])
    e_store_slot(m, f, ver, ver0)
    e_jump(m, f, cond)
    fn_switch(f, cond)
    m.cur_line = n.line
    cur_len: int = e_len(m, f, it)
    ne: int = e_cmp(m, f, "ne", cur_len, nv)
    changed: int = fn_new_block(f, "for.iter.changed")
    okb: int = fn_new_block(f, "for.iter.ok")
    e_branch(m, f, ne, changed, okb)
    fn_switch(f, changed)
    e_raise_runtime(m, f, "dictionary changed size during iteration")
    e_end_unreachable(m, f)
    fn_switch(f, okb)
    cur_v: int = e_call_rt(m, f, "pa_dict_version", IR_INT, [it])
    old_v: int = e_load_slot(m, f, ver, IR_INT)
    ve: int = e_cmp(m, f, "ne", cur_v, old_v)
    kch: int = fn_new_block(f, "for.iter.keys")
    kok: int = fn_new_block(f, "for.iter.keys_ok")
    e_branch(m, f, ve, kch, kok)
    fn_switch(f, kch)
    e_raise_runtime(m, f, "dictionary keys changed during iteration")
    e_end_unreachable(m, f)
    fn_switch(f, kok)
    m.cur_line = n.line
    cv: int = e_load_slot(m, f, ctr, IR_INT)
    cc: int = fn_alloc(f)
    cc_rec: Rec = rec_pair("cmp.lt", cv, nv)
    cc_rec.typ = IR_BOOL
    cc_rec.line = n.line
    cc_rec.dst = cc
    rec_seal(cc_rec)
    f.blocks[kok].insts.append(cc_rec)
    e_branch(m, f, cc, body, orelse)
    fn_switch(f, body)
    rc_cleanup(m, f, loop_mark[0])
    iv: int = e_load_slot(m, f, ctr, IR_INT)
    ev: int = e_call_rt(m, f, "pa_dict_key_at", kty, [it, iv])
    gen_assign_to(m, f, env, tg, ev, kty)
    for_target_set_env(m, f, env, tg, kty, 0)
    f.loops_end.append(end)
    f.loops_cont.append(incr)
    f.loops_ck.append(len(f.cleanups))
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
    f.loops_ck.pop()
    if not fn_term(f):
        e_jump(m, f, incr)
    fn_switch(f, incr)
    rc_cleanup(m, f, loop_mark[0])
    iv2: int = e_load_slot(m, f, ctr, IR_INT)
    one: int = e_const_int(m, f, 1)
    iv3: int = e_bin(m, f, "add", iv2, one)
    e_store_slot(m, f, ctr, iv3)
    e_jump(m, f, cond)
    fn_switch(f, orelse)
    rc_cleanup(m, f, loop_mark[0])
    if og:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)
    rc_cleanup(m, f, loop_mark[0])
    if f.rc_pushes == pushes_before_loop:
        rc_mark_erase(f, loop_mark)


# ── G15：异常处理（raise / try-except-finally，零开销表驱动路径）───────────
# 与 stage0 cpp-final:src/lower/exc.cpp 的 lower_try_zero_cost 逐句对齐：保护区标记
# eh.begin/eh.end/eh.landing.pad、临时水位清理、异常分发链与 landing pad 里
# 的 finally 内联，全部按同一顺序发 IR。


def has_group(n: Node, label: str) -> int:
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label == label:
            return 1
        i += 1
    return 0


def end_unreachable(f: IrFn) -> None:
    # stage0 end_unreachable：noreturn 调用之后建一个死块占位（当前块已
    # 终止，Jump 会被丢弃），后续 switch_to 用它当落点。
    fn_new_block(f, "unreachable")


def clean_push(f: IrFn, kind: str, slot: int, body: list[Node]) -> None:
    entry: CleanupEntry = CleanupEntry(kind, slot, body)
    if kind == "finally" and f.loops_end:
        entry.break_target = f.loops_end[-1]
        entry.continue_target = f.loops_cont[-1]
        if f.loops_ck:
            entry.loop_depth = f.loops_ck[-1]
    f.cleanups.append(entry)


def clean_pop(f: IrFn) -> None:
    f.cleanups.pop()


def find_cleanup(f: IrFn, kind: str) -> int:
    for index in range(len(f.cleanups) - 1, -1, -1):
        if f.cleanups[index].kind == kind:
            return index
    return -1


def emit_inline_finally(m: IrMod, f: IrFn, env: Env, index: int) -> None:
    saved: list[CleanupEntry] = f.cleanups
    entry: CleanupEntry = saved[index]
    # A return inside finally must not re-enter this same cleanup.
    f.cleanups = saved[:index]
    ends: list[int] = f.loops_end
    conts: list[int] = f.loops_cont
    depths: list[int] = f.loops_ck
    f.loops_end = []
    f.loops_cont = []
    f.loops_ck = []
    # A nested return may originate in a different loop from the try.
    if entry.break_target >= 0:
        f.loops_end.append(entry.break_target)
        f.loops_cont.append(entry.continue_target)
        f.loops_ck.append(entry.loop_depth)
    gen_stmts(m, f, env, entry.body)
    f.loops_end = ends
    f.loops_cont = conts
    f.loops_ck = depths
    f.cleanups = saved


def emit_with_cleanup(m: IrMod, f: IrFn, entry: CleanupEntry) -> None:
    if entry.exit_slot < 0:
        with_emit_file_close(m, f, entry.manager)
    else:
        with_emit_exit_call(m, f, entry.manager, entry.exit_slot, entry.exit_type, entry.exit_args, 0)


def emit_cleanup_exits(m: IrMod, f: IrFn, env: Env, down_to: int) -> None:
    # stage0 stmt_with.cpp emit_cleanup_exits：内到外，只发射不改编译期栈。
    for i in range(len(f.cleanups) - 1, down_to - 1, -1):
        entry: CleanupEntry = f.cleanups[i]
        if entry.kind == "done":
            # ExcDone：绑定槽先清掉（独立持有引用）；可挂起 finally 的异常入口
            # 还带 pending 标志（早退时要重抛）。
            b: int = entry.slot
            if b >= 0:
                exc_shadow_clear(m, f, b)
            pend: int = entry.pending_slot
            nxt: int = -1
            if pend >= 0:
                done_b: int = fn_new_block(f, "finally.done")
                nxt = fn_new_block(f, "finally.exit")
                pv: int = e_load_slot(m, f, pend, IR_INT)
                e_branch(m, f, pv, done_b, nxt)
                fn_switch(f, done_b)
            e_call_rt_void(m, f, "pa_exc_done", [])
            if nxt >= 0:
                e_jump(m, f, nxt)
                fn_switch(f, nxt)
        elif entry.kind == "zc":
            e_call_rt_void(m, f, "pa_eh_leave", [])
            rc_cleanup(m, f, e_load_slot(m, f, entry.slot, IR_INT))
        elif entry.kind in ("handler", "finally", "with", "awith"):
            # Discard before __exit__ so its own exceptions reach the outer handler.
            e_call_rt_void(m, f, "pa_handler_discard", [e_load_slot(m, f, entry.slot, IR_INT)])
            if entry.kind == "finally":
                emit_inline_finally(m, f, env, i)
            elif entry.kind == "with":
                emit_with_cleanup(m, f, entry)
            elif entry.kind == "awith":
                # Do not capture a discarded handler during the await.
                prior: list[CleanupEntry] = f.cleanups
                f.cleanups = prior[:i]
                awith_exit(m, f, entry.manager, entry.exit_slot, entry.exit_type, entry.exit_args, -1, -1)
                f.cleanups = prior

def exc_match_one(m: IrMod, f: IrFn, e: Node) -> int:
    # 模块扁平异常类（except queue.Empty）按异常名匹配（stage0 同口径）。
    en: str = pymodcls_exc_of_node(m, e)
    if en != "":
        s0: int = e_const_str(m, f, intern_str(m, en))
        return e_call_rt(m, f, "pa_exc_matches", IR_BOOL, [s0])
    # T-COV B07：模块表里的**内置异常别名**（asyncio.TimeoutError /
    # CancelledError 是内置异常的同义词，stage0 builtin_sigs.cpp 挂进模块表）；
    # except mod.Exc 落到同名内置异常的 pa_exc_matches。
    if is_attribute_expr(e):
        mod1: str = mod_node_module(m.imports, e.kids[0])
        if mod1 == "asyncio" or mod1 == "subprocess":
            # subprocess.TimeoutExpired/CalledProcessError/SubprocessError 按内建异常名
            # 匹配；非异常成员（如 subprocess.PIPE）is_exc_name 为假，继续走报错。
            at1: str = e.head[11:len(e.head) - 1]
            if is_exc_name(at1):
                s1: int = e_const_str(m, f, intern_str(m, at1))
                return e_call_rt(m, f, "pa_exc_matches", IR_BOOL, [s1])
    if not is_name_expr(e):
        unsup("except requires a built-in exception name")
    nm: str = head_args(e.head)
    if not is_exc_name(nm):
        # cover2：平自定义异常类按类名匹配（运行期 pa_exc_register 登记了
        # 父子名，pa_exc_matches 走名字链）。
        cix: int = cls_find(m.imports, nm)
        if cix < 0 or m.imports.registry.items[cix].is_exc == 0:
            # from-import 绑定的**模块异常类**（from urllib.error import
            # URLError）同样按运行期登记的类原名匹配（富/扁平都算）。
            men: str = pymodcls_exc_name_of_binding(m.imports, nm)
            if men == "":
                unsup("except of non-builtin exception " + nm)
            nm = men
        else:
            nm = exc_local_key(m, nm)
    s: int = e_const_str(m, f, intern_str(m, nm))
    return e_call_rt(m, f, "pa_exc_matches", IR_BOOL, [s])


def gen_exc_match(m: IrMod, f: IrFn, e: Node) -> int:
    # stage0 lower_exc_match：单类型一次 matches；tuple 逐项 matches 后 bin.or
    # （首项之前的 acc 是 const bool False）。
    if e.kind == "SEQ" and e.head == "Tuple":
        acc: int = e_const_bool(m, f, 0)
        i: int = 0
        while i < len(e.kids):
            m1: int = exc_match_one(m, f, e.kids[i])
            acc = e_bin(m, f, "or", acc, m1)
            i += 1
        return acc
    return exc_match_one(m, f, e)


def exc_handler_bind_ty(imports_ctx: PyImportContext, ht: Node) -> str:
    # R-COV：except [as e] 的绑定类型（stage0 typecheck stmt_try.cpp 的
    # resolve_exc）：富异常类 → 类实例类型；其余（内建/平异常类）→ Exception。
    # 元组 handler：逐项解析，全部是同一个富异常类时才用它，否则 Exception。
    if is_name_expr(ht):
        nm: str = head_args(ht.head)
        if is_exc_name(nm):
            return IR_EXC
        row: PySymbolBinding = pymod_from_row(imports_ctx, nm)
        if row.kind == 3:
            idx: int = pymodcls_of_attr(imports_ctx, row.mod, row.member)
            if idx >= 0 and imports_ctx.layouts[idx].is_exc == 1 and imports_ctx.layouts[idx].rich == 1 and imports_ctx.layouts[idx].unsupported == 0:
                return nm
        cix: int = cls_find(imports_ctx, nm)
        if cix >= 0 and imports_ctx.registry.items[cix].is_exc == 1 and imports_ctx.registry.items[cix].rich == 1:
            return imports_ctx.registry.items[cix].name
        return IR_EXC
    if ht.kind == "SEQ" and ht.head == "Tuple":
        same: str = ""
        i: int = 0
        while i < len(ht.kids):
            one: str = exc_handler_bind_ty(imports_ctx, ht.kids[i])
            if one == IR_EXC:
                return IR_EXC
            if same == "":
                same = one
            elif same != one:
                return IR_EXC
            i += 1
        return same
    return IR_EXC


def raise_rt_name(f: IrFn) -> str:
    # stage0 raise_rt：保护区里用 _Unwind 版（pa_eh_*），否则老 setjmp 版。
    if f.zc_depth > 0:
        return "pa_eh_raise_value_from"
    return "pa_raise_value_from"


def gen_raise_ctor(m: IrMod, f: IrFn, env: Env, exc: Node, has_cause: int,
                   cause: Node) -> None:
    # stage0 lower_raise 的扁平异常值分支（内建异常构造 / Exception 变量 /
    # 平自定义异常实例）：先求异常对象（表达式降级已含 ExcValueNew 口径），
    # 再求 cause，最后 RaiseValueFrom。
    v0: int = gen_expr(m, f, env, exc)
    cv0: int = 0
    if has_cause == 1:
        cv0 = raise_cause_v(m, f, env, cause)
    else:
        cv0 = e_const_int(m, f, 0)
    e_call_rt_void(m, f, raise_rt_name(f), [v0, cv0])


def gen_exc_value(m: IrMod, f: IrFn, env: Env, n: Node, cname: str) -> int:
    # cov-exc2：内建异常值构造（非 raise 的表达式位置），复刻 stage0
    # cpp-final:src/lower/call.cpp 的扁平异常构造口径：
    #   0 参 → %t = const.str <type>; %z = const.int 0; %v = pa_exc_value_new(t, z)
    #   1 参 → 实参求值 + convert_to(str) 当 message
    #   多参 → list[str] 收集（retain_elem kind=1）后 pa_exc_value_new_args
    # 构造结果是 def_heap（rc_temp + fresh，写槽时 move_fresh take）。
    key: str = cname
    if cls_find(m.imports, cname) >= 0:
        key = exc_local_key(m, cname)
    tv: int = e_const_str(m, f, intern_str(m, key))
    if has_group(n, "keywords:") == 1:
        unsup("exception value does not accept keyword arguments")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 1:
        avail: int = e_call_rt(m, f, "pa_list_new", "list[str]",
                              [e_const_int(m, f, len(args)), e_const_int(m, f, 1)])
        rc_temp_push(m, f, avail)
        i: int = 0
        while i < len(args):
            aty0: str = expr_type(m, env, args[i])
            av0: int = gen_expr(m, f, env, args[i])
            sm0: int = convert_to_str(m, f, av0, aty0)
            rc_inc(m, f, sm0)
            k1: int = e_const_int(m, f, 1)
            e_call_rt_void(m, f, "pa_list_append", [avail, sm0, k1])
            i += 1
        v0: int = e_call_rt(m, f, "pa_exc_value_new_args", cname, [tv, avail])
        rc_temp_push(m, f, v0)
        return v0
    msg: int = e_const_int(m, f, 0)
    if len(args) == 1:
        aty: str = expr_type(m, env, args[0])
        msg = convert_to_str(m, f, gen_expr(m, f, env, args[0]), aty)
    v: int = e_call_rt(m, f, "pa_exc_value_new", cname, [tv, msg])
    rc_temp_push(m, f, v)
    return v


def raise_msg_bad_ty(scope_ctx: PyImportContext, aty: str) -> bool:
    # stage0 exc_raise.cpp：消息位实参不能是容器/类/函数（诊断错误而非静默）。
    if aty.startswith("list[") or aty.startswith("tuple[") or aty.startswith("dict[") or aty.startswith("set["):
        return True
    if aty.startswith("func"):
        return True
    return cls_find(scope_ctx, aty) >= 0


def gen_raise_exc_mod(m: IrMod, f: IrFn, env: Env, exc: Node, has_cause: int,
                      cause: Node) -> None:
    # stage0 lower_raise 的按注册名抛出分支（裸类名 / 直接构造 / 模块属性
    # 异常名）。先求异常表达式里的消息位实参，再求 cause。
    ename: list[str] = [""]
    msg: int = -1
    if is_name_expr(exc):
        nm1: str = head_args(exc.head)
        if exc_type_name_self(m, f, nm1, ename) != 1:
            unsup("raise requires an exception name or instance")
    elif is_attribute_expr(exc):
        en1: str = pymodcls_exc_of_node(m, exc)
        if en1 == "":
            unsup("raise requires an exception name or instance")
        ename[0] = en1
    elif exc.kind == "CALL":
        fk: list[Node] = maybe_grp(exc, "func:")
        if len(fk) != 1:
            unsup("raise func shape")
        fn: Node = fk[0]
        if is_name_expr(fn):
            if exc_type_name_self(m, f, head_args(fn.head), ename) != 1:
                unsup("raise requires an exception name or instance")
        elif is_attribute_expr(fn):
            en2: str = pymodcls_exc_of_node(m, fn)
            if en2 == "":
                unsup("raise requires an exception name or instance")
            ename[0] = en2
        else:
            unsup("raise requires an exception name or instance")
        if has_group(exc, "keywords:") == 1:
            unsup("raise does not accept keyword arguments")
        args: list[Node] = maybe_grp(exc, "args:")
        if len(args) > 1:
            gen_raise_args_multi(m, f, env, args, ename[0], has_cause, cause)
            return
        if len(args) == 1:
            aty: str = expr_type(m, env, args[0])
            if raise_msg_bad_ty(m.imports, aty):
                unsup("exception message must be a string or scalar")
            av: int = gen_expr(m, f, env, args[0])
            msg = convert_to_str(m, f, av, aty)
    else:
        unsup("raise requires an exception name or instance")
    if msg < 0:
        msg = e_const_int(m, f, 0)
    if has_cause == 1:
        tv: int = e_const_str(m, f, intern_str(m, ename[0]))
        it: int = e_call_rt(m, f, "pa_exc_value_new", ename[0], [tv, msg])
        rc_temp_push(m, f, it)
        cv2: int = raise_cause_v(m, f, env, cause)
        e_call_rt_void(m, f, raise_rt_name(f), [it, cv2])
        return
    tv2: int = e_const_str(m, f, intern_str(m, ename[0]))
    nm_rt: str = "pa_raise"
    if f.zc_depth > 0:
        nm_rt = "pa_eh_raise"
    e_call_rt_void(m, f, nm_rt, [tv2, msg])


def exc_local_key(m: IrMod, name: str) -> str:
    if m.identity.entry == 1:
        return name
    return pymodcls_key(m.identity.runtime_name, name)


def exc_type_name_self(m: IrMod, f: IrFn, nm: str, out: list[str]) -> int:
    # stage0 exc_type_name 的 Name 分支：内置异常名（未被本地/全局遮蔽）/
    # 本模块自定义异常类（out = 运行期注册名）。
    if is_exc_name(nm) and fn_slot_find(f, nm) < 0 and gfind(m, nm) < 0:
        out[0] = nm
        return 1
    ci: int = cls_find(m.imports, nm)
    if ci >= 0 and m.imports.registry.items[ci].is_exc == 1:
        out[0] = exc_local_key(m, m.imports.registry.items[ci].name)
        return 1
    men: str = pymodcls_exc_name_of_binding(m.imports, nm)
    if men != "":
        out[0] = men
        return 1
    return 0


def convert_to_str(m: IrMod, f: IrFn, v: int, from_ty: str) -> int:
    # stage0 Lowerer::convert_to 的 str 目标可见子集（多参 raise 的实参字符串化）。
    # 数值源走 convert 指令（asm 侧已复刻 str(int) 内联/浮点分支），异常值走
    # pa_exc_value_str，big 走 pa_big_str；新堆串进临时栈（str(int) 结果口径 =
    # def_heap：push_temp + fresh）。
    if from_ty == IR_STR:
        return v
    if from_ty == IR_EXC or is_exc_name(from_ty):
        r: int = e_call_rt(m, f, "pa_exc_value_str", IR_STR, [v])
        rc_temp_push_borrowed(m, f, r)
        return r
    if from_ty == "big":
        r2: int = e_call_rt(m, f, "pa_big_str", IR_STR, [v])
        rc_temp_push(m, f, r2)
        return r2
    if from_ty == "unknown":
        text: int = e_call_rt(m, f, "pa_str_any", IR_STR, [v])
        rc_temp_push(m, f, text)
        return text
    if (from_ty == IR_INT or from_ty == IR_BOOL or from_ty == "u64" or
            from_ty == IR_FLOAT or from_ty == IR_NONE):
        r3: int = builder_def(m, f, IR_STR, rec_unary("convert", v))
        rc_temp_push(m, f, r3)
        return r3
    unsup("exception argument type " + from_ty)
    return v


def gen_raise_args_multi(m: IrMod, f: IrFn, env: Env, args: list[Node], en: str,
                         has_cause: int, cause: Node) -> None:
    # stage0 exc_raise.cpp 多位置实参 raise 的逐句复刻（带 cause 时先建扁平
    # 异常值再 RaiseValueFrom；不带 cause 走 pa_raise_args）。
    n: int = len(args)
    avail: int = e_call_rt(m, f, "pa_list_new", "list[str]",
                          [e_const_int(m, f, n), e_const_int(m, f, 1)])
    rc_temp_push(m, f, avail)
    i: int = 0
    while i < n:
        aty: str = expr_type(m, env, args[i])
        av: int = gen_expr(m, f, env, args[i])
        sm: int = convert_to_str(m, f, av, aty)
        # stage0 retain_elem(kind=1)：堆值只补一份引用（**不**走 fresh take）。
        rc_inc(m, f, sm)
        k1: int = e_const_int(m, f, 1)
        e_call_rt_void(m, f, "pa_list_append", [avail, sm, k1])
        i += 1
    tv: int = e_const_str(m, f, intern_str(m, en))
    if has_cause == 1:
        v0: int = e_call_rt(m, f, "pa_exc_value_new_args", en, [tv, avail])
        rc_temp_push(m, f, v0)
        e_call_rt_void(m, f, raise_rt_name(f), [v0, raise_cause_v(m, f, env, cause)])
        return
    e_call_rt_void(m, f, "pa_raise_args", [tv, avail])
