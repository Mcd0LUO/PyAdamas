# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_exc.py ——异常展开重写对齐：stage0 cpp-final:src/lower/exc.cpp 的
# try/except/finally 降级（collect_zero_cost_tries 形状判定 + lower_try 分派 +
# lower_except_dispatch + lower_finally 双变体 + lower_try_zero_cost）。
# 顺序契约：lower_stmt_z.py → lower_raise.py → lower_exc.py → lower_assert.py（各 harness
# 用 selfhost_manifest.py 的显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

# ── collect_zero_cost_tries：逐 try 形状判定（stage0 exc.cpp 同名函数）────────
# 遍历顺序与语义：函数级先排除可挂起函数（is_coro 对生成器/协程都为 1）；
# 其余按 pre-order 逐个 try 判：finally 自己或「跨在 finally 保护区里的早退」
# 直接排除；体内/各 except 体（protected_by_fin 时还有 else 体）不得有 with、
# 富异常 raise、多位置/星号 raise。
def zc_raise_rich(m: IrMod, env: Env, ex: Node) -> bool:
    # stage0 collect_zero_cost_tries 的 Raise 分支：raise 目标是富异常（有
    # 字段/方法）时没有 _Unwind 版 → 排除出零开销集合。
    # 形状判定发生在 handler 体降级之前：名字尚未绑定（except as 的绑定名）
    # 时按非富异常处理（stage0 用 typecheck 静态类型，此时该名类型是
    # Exception，本来也就不是富异常）。
    if is_name_expr(ex):
        if env.find(head_args(ex.head)) < 0:
            return False
    ty: str = expr_type(m, env, ex)
    rci: int = cls_find(m.imports, ty)
    if rci >= 0 and m.imports.registry.items[rci].is_exc == 1 and m.imports.registry.items[rci].rich == 1:
        return True
    return False


def zc_bad_list(m: IrMod, env: Env, stmts: list[Node], pf: int) -> int:
    i: int = 0
    while i < len(stmts):
        if zc_bad_one(m, env, stmts[i], pf) == 1:
            return 1
        i += 1
    return 0


def zc_bad_one(m: IrMod, env: Env, n: Node, pf: int) -> int:
    k: str = n.kind
    if k == "WITH":
        # with 用 setjmp 保护 __exit__，与 _Unwind 混用不可靠 → 一律退出零开销。
        return 1
    if k == "BIN" and n.head == "Return":
        # 提前离开 finally 保护区（内联 finally 的指令不能仍落在已离开的 LSDA 中）。
        return pf
    if k == "LEAF" and (n.head == "Break" or n.head == "Continue"):
        return pf
    if k == "BIN" and n.head == "Raise":
        if len(n.kids) >= 1:
            if zc_raise_rich(m, env, n.kids[0]):
                return 1
        if len(n.kids) >= 1 and n.kids[0].kind == "CALL":
            args: list[Node] = maybe_grp(n.kids[0], "args:")
            if len(args) > 1:
                return 1
            for item in args:
                aj: Node = item
                if aj.kind == "BIN" and aj.head[0:7] == "Starred":
                    return 1
                if aj.kind == "LEAF" and aj.head[0:8] == "Starred(":
                    return 1
    if k == "TRY":
        # 嵌套 try：walk_stmt_tree 会下探它的 body/handler/else/finally（本层
        # try 自己的 finally 体不在 scan 范围里，由 try_is_zero_cost 控制）。
        if zc_bad_list(m, env, grp(n, "body:"), pf) == 1:
            return 1
        j2: int = 0
        while j2 < len(n.groups):
            lab: str = n.groups[j2].label
            if lab.startswith("except ") or lab == "finally:":
                if zc_bad_list(m, env, n.groups[j2].kids, pf) == 1:
                    return 1
            j2 += 1
        return zc_bad_list(m, env, n.elsebody, pf)
    if k == "IF":
        j3: int = 0
        while j3 < len(n.groups):
            if n.groups[j3].label != "branch(test):":
                if zc_bad_list(m, env, n.groups[j3].kids, pf) == 1:
                    return 1
            j3 += 1
        return 0
    if k in ("WHILE", "FOR"):
        if zc_bad_list(m, env, maybe_grp(n, "body:"), pf) == 1:
            return 1
        return zc_bad_list(m, env, maybe_grp(n, "orelse:"), pf)
    if k == "MATCH":
        j4: int = 0
        while j4 < len(n.groups):
            if zc_bad_list(m, env, n.groups[j4].kids, pf) == 1:
                return 1
            j4 += 1
        return 0
    if k == "CLASSDEF":
        return zc_bad_list(m, env, maybe_grp(n, "body:"), pf)
    return 0


def try_is_zero_cost(m: IrMod, env: Env, n: Node, pf: int) -> int:
    # pf = 本 try 词法上是否处在 finally 保护区内（自带 finally 或外层有）。
    if m.options.win64 == 1:
        return 0
    if zc_bad_list(m, env, grp(n, "body:"), pf) == 1:
        return 0
    i: int = 0
    while i < len(n.groups):
        lab: str = n.groups[i].label
        if lab.startswith("except "):
            if zc_bad_list(m, env, n.groups[i].kids, pf) == 1:
                return 0
        i += 1
    if pf == 1:
        if zc_bad_list(m, env, n.elsebody, pf) == 1:
            return 0
    return 1


# An except-as target may be the only binding of a captured name. Allocate
# it in the owner before compiling the child, not in a handler-only shadow.
def captured_handlers(imports_ctx: PyImportContext, body: list[Node], names: list[str], env: Env, refs: list[str]) -> None:
    for st in body:
        if st.kind == "FUNCDEF" or st.kind == "CLASSDEF":
            continue
        hi: int = 0
        for group in st.groups:
            lab: str = group.label
            if lab.startswith("except "):
                nm: str = strip_sp_l(lab[7:len(lab) - 1])
                if nm != "" and idx_in_list(nm, refs) >= 0 and idx_in_list(nm, names) < 0:
                    if env.find(nm) < 0 and idx_in_list(nm, env.declared_globals) < 0:
                        names.append(nm)
                        env.set(nm, exc_handler_bind_ty(imports_ctx, st.exc_types[hi]))
                hi += 1
            captured_handlers(imports_ctx, group.kids, names, env, refs)
        captured_handlers(imports_ctx, st.elsebody, names, env, refs)


def hoist_handler_cells(m: IrMod, body: list[Node], names: list[str], env: Env) -> None:
    children: list[Node] = []
    child_defs(body, children)
    refs: list[str] = []
    for child in children:
        refs.extend(child_free_names(m, child))
    if refs:
        captured_handlers(m.imports, body, names, env, refs)


def exc_shadow_clear(m: IrMod, f: IrFn, s: int) -> None:
    # Cleanup must also work after an explicit del inside the handler.
    for entry in f.cells:
        if entry.slot == s:
            cell: int = e_load_slot(m, f, s, f.slot_ty[s])
            clear: int = fn_new_block(f, "except.cell.clear")
            done: int = fn_new_block(f, "except.cell.done")
            e_branch(m, f, e_len(m, f, cell), clear, done)
            fn_switch(f, clear)
            e_call_rt_void(m, f, "pa_list_del_index", [cell, e_const_int(m, f, 0)])
            e_jump(m, f, done)
            fn_switch(f, done)
            return
    # stage0 store_slot(shadow, const_int(0))：堆槽收到非堆源 → slot_unknown 置位，
    # 旧值按注册表释放。except as 绑定槽单独持有引用，传播异常前先清掉。
    f.ownership.mark_dynamic(s)
    z: int = e_const_int(m, f, 0)
    old: int = e_load_slot(m, f, s, f.slot_ty[s])
    local_clear(m, f, s, z)
    rc_dec_unknown(m, f, old)


def exc_collect_handlers(m: IrMod, n: Node, hnames: list[str],
                         hbodies: list[list[Node]], htypes: list[Node]) -> None:
    gi: int = 0
    while gi < len(n.groups):
        lab: str = n.groups[gi].label
        if lab.startswith("except "):
            hnames.append(strip_sp_l(lab[7:len(lab) - 1]))
            hbodies.append(n.groups[gi].kids)
        gi += 1
    gi = 0
    while gi < len(hnames):
        if gi < len(n.exc_types):
            htypes.append(n.exc_types[gi])
        else:
            htypes.append(Node())
        gi += 1


def gen_try(m: IrMod, f: IrFn, env: Env, n: Node, inside_fin: int = 0) -> None:
    # stage0 Lowerer::lower_try：try/except/else/finally 等价于外层 try/finally
    # 包住内层 try/except/else；inside_fin 只由 finally 包装自己递归传 1。
    has_fin: int = has_group(n, "finally:")
    pf: int = 0
    if has_fin == 1 or f.under_fin > 0:
        pf = 1
    protect: int = 0
    if inside_fin == 0 and has_fin == 1:
        protect = 1
    hnames: list[str] = []
    hbodies: list[list[Node]] = []
    htypes: list[Node] = []
    exc_collect_handlers(m, n, hnames, hbodies, htypes)
    if protect == 0 and len(hnames) == 0:
        f.under_fin += pf
        gen_stmts(m, f, env, grp(n, "body:"))
        gen_stmts(m, f, env, n.elsebody)
        f.under_fin -= pf
        return
    zc: int = 0
    if f.is_coro == 0:
        zc = try_is_zero_cost(m, env, n, pf)
    if zc == 1:
        gen_try_zc(m, f, env, n, protect, pf)
        return
    # 局部 setjmp 回退也可能嵌套在表驱动区，raise 必须先由最近的 handler 接住。
    depth: int = f.zc_depth
    f.zc_depth = 0
    if protect == 1:
        gen_finally(m, f, env, n)
        f.zc_depth = depth
        return
    gen_try_legacy(m, f, env, n, hnames, hbodies, htypes, pf)
    f.zc_depth = depth


def gen_try_legacy(m: IrMod, f: IrFn, env: Env, n: Node, hnames: list[str],
                   hbodies: list[list[Node]], htypes: list[Node],
                   pf: int) -> None:
    # stage0 lower_try 的老 setjmp 路径（无 finally 或已在 finally 体内）：
    # handler 保护区 + landing 块交给 lower_except_dispatch 分发。
    hs: int = e_push_handler(m, f)
    sj: int = e_setjmp_handler(m, f, hs)
    body_b: int = fn_new_block(f, "try.body")
    land: int = fn_new_block(f, "try.land")
    end: int = fn_new_block(f, "try.end")
    else_b: int = end
    if len(n.elsebody) > 0:
        else_b = fn_new_block(f, "try.else")
    e_branch(m, f, sj, land, body_b)
    fn_switch(f, body_b)
    clean_push(f, "handler", hs, [])
    f.under_fin += pf
    gen_stmts(m, f, env, grp(n, "body:"))
    f.under_fin -= pf
    clean_pop(f)
    if not fn_term(f):
        e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs, IR_INT)])
        e_jump(m, f, else_b)
    fn_switch(f, land)
    e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs, IR_INT)])
    gen_except_dispatch(m, f, env, n, end, else_b, hnames, hbodies, htypes, pf)


def gen_exceptional_finally(m: IrMod, f: IrFn, env: Env,
                            fin: list[Node]) -> None:
    # stage0 lower_try_zero_cost 的异常 finally 段：清理代码能再进入 try/except，
    # 不能把待重抛异常留在共享 pending 槽；建立活动异常，正常落下就裸重抛。
    ev: int = e_call_rt(m, f, "pa_exc_accept", IR_STR, [])
    rc_dec(m, f, ev)
    clean_push(f, "done", -1, [])
    gen_stmts(m, f, env, fin)
    clean_pop(f)
    if not fn_term(f):
        e_call_rt_void(m, f, "pa_reraise", [])


def gen_except_dispatch(m: IrMod, f: IrFn, env: Env, n: Node, end: int,
                        else_b: int, hnames: list[str],
                        hbodies: list[list[Node]], htypes: list[Node],
                        pf: int) -> None:
    # stage0 Lowerer::lower_except_dispatch：分发链 + handler 体（绑定槽 +
    # 独立 setjmp 保护 + ExcDone 清理项）+ else 体。
    hb_blocks: list[int] = []
    bare: bool = False
    hi: int = 0
    while hi < len(hnames):
        hb: int = fn_new_block(f, "except.body")
        hb_blocks.append(hb)
        if bare:
            hi += 1
            continue
        if htypes[hi].kind != "":
            mres: int = gen_exc_match(m, f, htypes[hi])
            nxt: int = fn_new_block(f, "except.next")
            e_branch(m, f, mres, hb, nxt)
            fn_switch(f, nxt)
        else:
            bare = True
            e_jump(m, f, hb)
        hi += 1
    if not bare:
        # 下一层不一定仍是表驱动；运行时按实际 handler 深度选择展开方式。
        e_call_rt_void(m, f, "pa_exc_reraise", [])
        end_unreachable(f)
    hi = 0
    while hi < len(hb_blocks):
        fn_switch(f, hb_blocks[hi])
        bty0: str = exc_handler_bind_ty(m.imports, htypes[hi])
        shadow: int = -1
        cell_pos: int = closure_index(hnames[hi], f.cells)
        if hnames[hi] != "":
            ev: int = 0
            if bty0 != IR_EXC:
                ev = e_call_rt(m, f, "pa_exc_accept_instance", bty0, [])
            else:
                ev = e_call_rt(m, f, "pa_exc_accept_value", IR_EXC, [])
            if cell_pos >= 0:
                cell_ty: str = f.cells[cell_pos].ty
                flat: bool = False
                if bty0 == IR_EXC and is_exc_value_ty(m.imports, cell_ty):
                    flat = True
                if cell_ty != bty0 and cell_ty != "unknown" and not flat:
                    unsup("incompatible captured exception target " + hnames[hi])
                shadow = f.cells[cell_pos].slot
                cell_write(m, f, cell_pos, ev, bty0)
            else:
                shadow = fn_slot_new(f, bty0)
                store_exc_slot(m, f, shadow, ev, bty0)
            rc_dec(m, f, ev)
        else:
            # 建立活动异常以支持裸重抛，不为未绑定的 except 构造值对象。
            ev2: int = e_call_rt(m, f, "pa_exc_accept", IR_STR, [])
            rc_dec(m, f, ev2)
        saved_t: str = ""
        has_saved: bool = False
        hide_slot: int = -1
        keep_local: bool = False
        if shadow >= 0 and cell_pos < 0:
            # 绑定名与已有局部同名（先绑定再 except E as e）。stage0 用作用域
            # 映射（comp_slots_）把绑定名指向新槽，处理体结束弹层后外层映射恢复。
            # 自举侧按 slot_names 线性解析，故在处理体发射窗口内把旧槽临时改名，
            # 处理体结束再改回：绑定期间的读写都落到新槽，恢复后同 stage0 的弹出。
            prev_slot: int = fn_slot_find(f, hnames[hi])
            # except E as x replaces x, and leaves it unbound on every exit.
            # The shadow owns the exception; discard the prior local once on
            # entry, without treating a previously absent value as a read.
            if f.idx != 0:
                if prev_slot >= 0:
                    clear_target_name(m, f, hnames[hi], 0)
                elif idx_in_list(hnames[hi], env.declared_globals) < 0:
                    # Reuse the cleared shadow for reads after the handler.
                    keep_local = True
            if prev_slot >= 0:
                hide_slot = prev_slot
                f.slot_names[prev_slot] = hnames[hi] + "$shadowed"
            vi0: int = env.find(hnames[hi])
            if vi0 >= 0:
                saved_t = env.tys[vi0]
                has_saved = True
            env.set(hnames[hi], bty0)
            f.slot_names[shadow] = hnames[hi]
        clean_push(f, "done", shadow, [])
        # 名称槽独立持有引用。保护 handler 体：即使在同帧被外层接住，也先
        # 清掉槽再传播异常。先 Accept 后 push，故 landing 仍须配对 ExcDone。
        depth: int = f.zc_depth
        hs: int = -1
        if shadow >= 0:
            hs = e_push_handler(m, f)
            guard_land: int = fn_new_block(f, "except.cleanup")
            bound: int = fn_new_block(f, "except.bound")
            sj2: int = e_setjmp_handler(m, f, hs)
            e_branch(m, f, sj2, guard_land, bound)
            fn_switch(f, guard_land)
            e_call_rt_void(m, f, "pa_handler_leave",
                           [e_load_slot(m, f, hs, IR_INT)])
            exc_shadow_clear(m, f, shadow)
            e_call_rt_void(m, f, "pa_exc_done", [])
            e_call_rt_void(m, f, "pa_exc_reraise", [])
            fn_switch(f, bound)
            clean_push(f, "handler", hs, [])
            f.zc_depth = 0
        f.under_fin += pf
        gen_stmts(m, f, env, hbodies[hi])
        f.under_fin -= pf
        if shadow >= 0:
            f.zc_depth = depth
            clean_pop(f)   # handler guard
            if cell_pos >= 0:
                env.set(hnames[hi], f.cells[cell_pos].ty)
            elif keep_local:
                env.set(hnames[hi], bty0)
            elif has_saved:
                env.set(hnames[hi], saved_t)
            else:
                vi2: int = env.find(hnames[hi])
                if vi2 >= 0:
                    env.drop_at(vi2)
            if not keep_local and cell_pos < 0:
                f.slot_names[shadow] = ""
            if hide_slot >= 0:
                f.slot_names[hide_slot] = hnames[hi]
            if not fn_term(f):
                e_call_rt_void(m, f, "pa_handler_leave",
                               [e_load_slot(m, f, hs, IR_INT)])
                exc_shadow_clear(m, f, shadow)
        clean_pop(f)   # done
        if not fn_term(f):
            e_call_rt_void(m, f, "pa_exc_done", [])
            e_jump(m, f, end)
        hi += 1
    if else_b != end:
        fn_switch(f, else_b)
        f.under_fin += pf
        gen_stmts(m, f, env, n.elsebody)
        f.under_fin -= pf
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)


def gen_finally(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # stage0 Lowerer::lower_finally：非可挂起函数内联两份 finalbody；可挂起
    # 函数共用一套状态机，异常入口建立活动异常、帧槽只记是否需要重抛。
    fin: list[Node] = maybe_grp(n, "finally:")
    hs: int = e_push_handler(m, f)
    sj: int = e_setjmp_handler(m, f, hs)
    if f.is_coro == 0:
        body_b: int = fn_new_block(f, "finally.body")
        land: int = fn_new_block(f, "finally.land")
        end: int = fn_new_block(f, "finally.end")
        e_branch(m, f, sj, land, body_b)
        fn_switch(f, body_b)
        clean_push(f, "finally", hs, fin)
        gen_try(m, f, env, n, 1)
        clean_pop(f)
        if not fn_term(f):
            e_call_rt_void(m, f, "pa_handler_leave",
                           [e_load_slot(m, f, hs, IR_INT)])
            gen_stmts(m, f, env, fin)
            e_jump(m, f, end)
        fn_switch(f, land)
        e_call_rt_void(m, f, "pa_handler_leave",
                       [e_load_slot(m, f, hs, IR_INT)])
        # 清理代码能再进入 try/except，不能把待重抛异常留在共享 pending 槽。
        ev0: int = e_call_rt(m, f, "pa_exc_accept", IR_STR, [])
        rc_dec(m, f, ev0)
        clean_push(f, "done", -1, [])
        gen_stmts(m, f, env, fin)
        clean_pop(f)
        if not fn_term(f):
            e_call_rt_void(m, f, "pa_reraise", [])
            end_unreachable(f)
        fn_switch(f, end)
        return
    pend: int = fn_slot_new(f, IR_INT)
    body_b2: int = fn_new_block(f, "finally.body")
    land2: int = fn_new_block(f, "finally.land")
    fin_b: int = fn_new_block(f, "finally.fin")
    end2: int = fn_new_block(f, "finally.end")
    e_branch(m, f, sj, land2, body_b2)
    fn_switch(f, body_b2)
    clean_push(f, "finally", hs, fin)
    gen_try(m, f, env, n, 1)
    clean_pop(f)
    if not fn_term(f):
        e_call_rt_void(m, f, "pa_handler_leave",
                       [e_load_slot(m, f, hs, IR_INT)])
        e_store_slot(m, f, pend, e_const_int(m, f, 0))
        e_jump(m, f, fin_b)
    fn_switch(f, land2)
    e_call_rt_void(m, f, "pa_handler_leave",
                   [e_load_slot(m, f, hs, IR_INT)])
    ev1: int = e_call_rt(m, f, "pa_exc_accept", IR_STR, [])
    rc_dec(m, f, ev1)
    e_store_slot(m, f, pend, e_const_int(m, f, 1))
    e_jump(m, f, fin_b)
    fn_switch(f, fin_b)
    clean_push(f, "done", -1, [])
    f.cleanups[-1].pending_slot = pend
    gen_stmts(m, f, env, fin)
    clean_pop(f)
    if not fn_term(f):
        rethrow: int = fn_new_block(f, "finally.rethrow")
        pv: int = e_load_slot(m, f, pend, IR_INT)
        e_branch(m, f, pv, rethrow, end2)
        fn_switch(f, rethrow)
        e_call_rt_void(m, f, "pa_reraise", [])
    fn_switch(f, end2)


def gen_try_zc(m: IrMod, f: IrFn, env: Env, n: Node, has_fin: int,
               pf: int) -> None:
    # stage0 Lowerer::lower_try_zero_cost：外层只跑 finally；内层才分派
    # handler 和 else。landing pad 只做 EhLand + EhLeave + 水位清理。
    # stage0：函数里只要有一条零开销 try，IR 函数就置 has_handlers（槽提升/
    # 序言清零/循环优化的 hazard 门禁与老路径同口径；ifconv 等 pass 因此整函数跳过）。
    f.has_handlers = 1
    hnames: list[str] = []
    hbodies: list[list[Node]] = []
    htypes: list[Node] = []
    exc_collect_handlers(m, n, hnames, hbodies, htypes)
    else_block: int = -1
    if has_fin == 0 and len(n.elsebody) > 0:
        else_block = fn_new_block(f, "try.else")
    fin_block: int = -1
    if has_fin == 1:
        fin_block = fn_new_block(f, "try.finally")
    body_b: int = fn_new_block(f, "try.body")
    mark: int = e_call_rt(m, f, "pa_rc_mark", IR_INT, [])
    mark_slot: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, mark_slot, mark)
    try_entry: int = f.cur
    e_jump(m, f, body_b)
    fn_switch(f, body_b)
    builder_emit(m, f, rec_simple("eh.begin"))
    clean_push(f, "zc", mark_slot, [])
    f.zc_depth += 1
    if has_fin == 1:
        gen_try(m, f, env, n, 1)
    else:
        f.under_fin += pf
        gen_stmts(m, f, env, grp(n, "body:"))
        f.under_fin -= pf
    f.zc_depth -= 1
    clean_pop(f)
    body_end: int = fn_new_block(f, "try.body.end")
    land: int = fn_new_block(f, "try.land")
    f.blocks[try_entry].local_land = land
    end: int = fn_new_block(f, "try.end")
    if not fn_term(f):
        e_jump(m, f, body_end)
    fn_switch(f, body_end)
    builder_emit(m, f, rec_simple("eh.end"))
    mv: int = e_load_slot(m, f, mark_slot, IR_INT)
    rc_cleanup(m, f, mv)
    tgt: int = end
    if has_fin == 1:
        tgt = fin_block
    elif else_block >= 0:
        tgt = else_block
    e_jump(m, f, tgt)
    # landing pad：personality 把展开包装指针放进 %rax；pa_eh_land 取回。
    fn_switch(f, land)
    builder_emit(m, f, rec_simple("eh.landing.pad"))
    e_call_rt_void(m, f, "pa_eh_land", [])
    e_call_rt_void(m, f, "pa_eh_leave", [])
    mv2: int = e_load_slot(m, f, mark_slot, IR_INT)
    rc_cleanup(m, f, mv2)
    if has_fin == 0:
        gen_except_dispatch(m, f, env, n, end,
                            else_block if else_block >= 0 else end,
                            hnames, hbodies, htypes, pf)
        return
    # 异常路径：先建立活动异常，允许 finally 自己捕获异常或裸重抛。
    gen_exceptional_finally(m, f, env, maybe_grp(n, "finally:"))
    fn_switch(f, fin_block)
    gen_stmts(m, f, env, maybe_grp(n, "finally:"))
    if not fn_term(f):
        e_jump(m, f, end)
    fn_switch(f, end)
