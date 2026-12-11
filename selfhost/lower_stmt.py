# ── R39-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_stmt.py —— R39 从 selfhost/lower.py 拆出的第 3/3 段（按原文件行序切分，无逻辑改动）。
# 顺序契约：lower_base.py → lower_expr.py → lower_stmt.py（各 harness 用显式文件列表 cat，禁止 glob 排序）。
# 职责：语句降级：赋值/控制流/for/异常/函数与类定义/全局推断/模块汇总 dump_ir 与入口。
# 注意：本文件不是独立程序；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R39-SPLIT-HEADER 结束 ──
# ── 局部类型推断（顺序与 typecheck 的语句遍历一致）─────────────────────
def infer_targets(m: IrMod, env: Env, st: Node, ty: str) -> None:
    j: int = 0
    while j < len(st.groups):
        if st.groups[j].label == "target:":
            tg: Node = st.groups[j].kids[0]
            if tg.kind == "BIN" and tg.head[0:11] == "Attribute(.":
                j += 1
                continue
            if tg.kind == "BIN" and tg.head == "Subscript":
                j += 1
                continue
            if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
                unsup("non-name assignment target")
            nm0: str = head_args(tg.head)
            if env.find(nm0) < 0:
                env.set(nm0, ty)
            else:
                env.set(nm0, infer_join(env.get(nm0), ty))
        j += 1


def infer_join(a: str, b: str) -> str:
    # typecheck 的变量类型在一次绑定后固定（int→float 重绑定被 typecheck 拒绝）；
    # bool→int 合法，槽类型归一为 int。
    if a == b:
        return a
    if (a == IR_INT and b == IR_BOOL) or (a == IR_BOOL and b == IR_INT):
        return IR_INT
    # 其余保持已绑定类型：float 变量赋 int 字面量需要 coerce（annotated 场景）；
    # int 变量赋 float 值在 stage0 typecheck 已拒绝，这里后续 coerce fail-closed。
    return a


def infer_stmt(m: IrMod, env: Env, st: Node) -> None:
    k: str = st.kind
    if k == "LABELED":
        h: str = st.head
        if h == "AnnAssign":
            ty: str = ann_ty(grp(st, "annotation:")[0])
            tg: Node = grp(st, "target:")[0]
            # R38 G21：self.x: T = v —— stage0 把它当字段标注（add_implicit_field
            # want=ann）。目标不绑定局部名，降级走 gen_assign_to 的属性路径。
            if tg.kind == "BIN" and tg.head[0:11] == "Attribute(.":
                return
            if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
                unsup("non-name annotated target")
            env.set(head_args(tg.head), ty)
            return
        if h == "Assign":
            vals: list[Node] = grp(st, "value:")
            # R37 G11：目标类型作为空容器字面量的期望类型（infer 阶段同口径）。
            expi: str = m.expect
            tgx: Node = grp(st, "target:")[0]
            exptx: str = assign_target_ty(m, env, tgx)
            if exptx != "":
                m.expect = exptx
            ty2: str = expr_type(m, env, vals[0])
            m.expect = expi
            infer_targets(m, env, st, ty2)
            return
        if h[0:10] == "AugAssign(":
            # augassign 不引入新名字：目标必须已在 env（局部）或全局表里。
            # R37 G20：属性/下标目标不绑定名字（与 Assign 的 infer_targets 同口径）。
            tg3: Node = grp(st, "target:")[0]
            if tg3.kind == "BIN" and tg3.head[0:11] == "Attribute(.":
                return
            if tg3.kind == "BIN" and tg3.head == "Subscript":
                return
            if tg3.kind != "LEAF" or tg3.head[0:5] != "Name(":
                unsup("non-name augassign target")
            if env.find(head_args(tg3.head)) < 0 and gfind(m, head_args(tg3.head)) < 0:
                unsup("augassign to unknown name " + head_args(tg3.head))
            return
        unsup("statement " + h)
    elif k == "IF":
        j: int = 0
        while j < len(st.groups):
            if st.groups[j].label == "body:":
                infer_stmts(m, env, st.groups[j].kids)
            elif st.groups[j].label == "orelse:":
                # 与 hoist 同口径：else 体的绑定也要推断类型（stage0 同）。
                infer_stmts(m, env, st.groups[j].kids)
            j += 1
    elif k == "WHILE":
        infer_stmts(m, env, grp(st, "body:"))
        og: list[Node] = maybe_grp(st, "orelse:")
        if len(og) > 0:
            infer_stmts(m, env, og)
    elif k == "FOR":
        tg2: Node = grp(st, "target:")[0]
        if tg2.kind != "LEAF" or tg2.head[0:5] != "Name(":
            unsup("non-name for target")
        it2: Node = grp(st, "iter:")[0]
        fty2: str = IR_INT
        is_rng2: int = 0
        if it2.kind == "CALL":
            rfk2: list[Node] = grp(it2, "func:")
            if len(rfk2) == 1 and rfk2[0].kind == "LEAF" and rfk2[0].head == "Name(range)":
                is_rng2 = 1
        if is_rng2 == 0:
            ity2: str = expr_type(m, env, it2)
            # R38 heapval：循环变量类型 = 容器元素类型（list[类]/list[list]/…）；
            # str 迭代产出单码点 str。
            ety2: str = container_elem_ty(ity2)
            if ety2 != "":
                fty2 = ety2
            elif ity2 == IR_STR:
                fty2 = IR_STR
            elif ity2 == "bytes":
                fty2 = IR_INT
            elif ty_is_tuple_ty(ity2) == 1:
                ets2: list[str] = tuple_elem_tys(ity2)
                if len(ets2) == 0:
                    unsup("for iterable type " + ity2)
                fty2 = ets2[0]
                ei2: int = 1
                while ei2 < len(ets2):
                    if ets2[ei2] != fty2:
                        unsup("for iterable type " + ity2)
                    ei2 += 1
            elif ty_is_dict_ty(ity2) == 1:
                fty2 = dict_key_ty(ity2)
            else:
                unsup("for iterable type " + ity2)
        env.set(head_args(tg2.head), fty2)
        infer_stmts(m, env, grp(st, "body:"))
        og2: list[Node] = maybe_grp(st, "orelse:")
        if len(og2) > 0:
            infer_stmts(m, env, og2)
    elif k == "FUNCDEF":
        unsup("nested function definition")
    elif k == "TRY":
        infer_stmts(m, env, grp(st, "body:"))
        gi: int = 0
        while gi < len(st.groups):
            lab: str = st.groups[gi].label
            if lab[0:7] == "except ":
                infer_stmts(m, env, st.groups[gi].kids)
            elif lab == "finally:":
                infer_stmts(m, env, st.groups[gi].kids)
            gi += 1
        infer_stmts(m, env, st.elsebody)
    elif k == "BIN":
        pass


def infer_stmts(m: IrMod, env: Env, stmts: list[Node]) -> None:
    i: int = 0
    while i < len(stmts):
        infer_stmt(m, env, stmts[i])
        i += 1


def assign_target_ty(m: IrMod, env: Env, tg: Node) -> str:
    # 赋值目标的静态类型（空容器字面量的期望类型来源）。推不出返回空串。
    if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
        nm: str = head_args(tg.head)
        vi: int = env.find(nm)
        if vi >= 0:
            return env.tys[vi]
        gi: int = gfind(m, nm)
        if gi >= 0:
            return m.globals_t[gi]
        return ""
    if tg.kind == "BIN" and tg.head[0:11] == "Attribute(.":
        attr: str = tg.head[11:len(tg.head) - 1]
        bty: str = expr_type(m, env, tg.kids[0])
        ci: int = cls_find(bty)
        if ci < 0:
            return ""
        fi: int = cls_field_find(CLASSES[ci], attr)
        if fi < 0:
            return ""
        return CLASSES[ci].field_tys[fi]
    if tg.kind == "BIN" and tg.head == "Subscript":
        bt: str = expr_type(m, env, tg.kids[0])
        if dict_key_ty(bt) != "":
            return dict_val_ty(bt)
        return container_elem_ty(bt)
    return ""


# ── 语句降级 ────────────────────────────────────────────────────────
def gen_assign_to(m: IrMod, f: IrFn, env: Env, tg: Node, v: int, vty: str) -> None:
    if tg.kind == "BIN" and tg.head == "Subscript":
        bt0: str = expr_type(m, env, tg.kids[0])
        if dict_key_ty(bt0) != "":
            # R37 G11：dict 下标写 → 先求基址、再求键；堆键/堆值 retain 后
            # pa_dict_set（stage0 expr_assign_target.cpp 同序）。
            kty0: str = dict_key_ty(bt0)
            vty0d: str = dict_val_ty(bt0)
            base_d0: int = gen_expr(m, f, env, tg.kids[0])
            kt0: str = expr_type(m, env, tg.kids[1])
            idx_d0: int = gen_expr(m, f, env, tg.kids[1])
            idx_d0 = coerce(m, f, idx_d0, kt0, kty0)
            v = coerce(m, f, v, vty, vty0d)
            if is_heap(kty0) == 1:
                retain_elem(m, f, idx_d0)
            if is_heap(vty0d) == 1:
                retain_elem(m, f, v)
            e_call_rt_void(m, f, "pa_dict_set", [base_d0, idx_d0, v])
            return
        et0: str = container_elem_ty(bt0)
        if et0 == "":
            unsup("index assignment base type")
        # stage0 的下标写入求值序：值（调用方已算）→ 基址 → 下标。
        base: int = gen_expr(m, f, env, tg.kids[0])
        idx: int = gen_expr(m, f, env, tg.kids[1])
        v = coerce(m, f, v, vty, et0)
        if is_heap(et0):
            retain_elem(m, f, v)
        e_index_set(m, f, base, idx, v)
        return
    if tg.kind == "BIN" and tg.head[0:11] == "Attribute(.":
        attr: str = tg.head[11:len(tg.head) - 1]
        bt: str = expr_type(m, env, tg.kids[0])
        ci: int = cls_find(bt)
        if ci < 0:
            unsup("attribute assignment base " + bt)
        fi2: int = cls_field_find(CLASSES[ci], attr)
        if fi2 < 0:
            unsup("attribute ." + attr + " is not a field (class attribute assignment)")
        # stage0 的字段写入求值序：值（调用方已算）→ 基址。
        fty: str = CLASSES[ci].field_tys[fi2]
        base2: int = gen_expr(m, f, env, tg.kids[0])
        v = coerce(m, f, v, vty, fty)
        store_field(m, f, fty, base2, 8 * (1 + fi2), v)
        return
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        unsup("assignment target")
    nm: str = head_args(tg.head)
    s: int = fn_slot_find(f, nm)
    if s >= 0:
        ty2: str = f.slot_ty[s]
        v = coerce(m, f, v, vty, ty2)
        if is_heap(ty2):
            # 堆局部槽持有引用：fresh 值 take 转移，否则 retain；覆盖前 dec 旧值。
            if fresh_take(f, v) == 1:
                rc_temp_take(m, f, v)
                f.rc_pushes -= 1
            else:
                rc_inc(m, f, v)
            old2: int = e_load_slot(m, f, s, ty2)
            e_store_slot(m, f, s, v)
            rc_dec(m, f, old2)
            return
        e_store_slot(m, f, s, v)
        return
    gi: int = gfind(m, nm)
    if gi < 0:
        unsup("assignment to unknown global " + nm)
    v = coerce(m, f, v, vty, m.globals_t[gi])
    store_global(m, f, gi, v)


def aug_bin_kind(op: str) -> str:
    if op == "+=":
        return "add"
    if op == "-=":
        return "sub"
    if op == "*=":
        return "mul"
    if op == "/=":
        return "div"
    if op == "//=":
        return "floordiv"
    if op == "%=":
        return "mod"
    if op == "**=":
        return "pow"
    if op == "&=":
        return "and"
    if op == "|=":
        return "or"
    if op == "^=":
        return "xor"
    if op == "<<=":
        return "shl"
    if op == ">>=":
        return "shr"
    unsup("augassign op " + op)
    return ""


def gen_augassign(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # stage0 的 AugAssign 形态：先 load 目标，再求值 RHS，bin 运算，写回目标。
    h: str = n.head
    op: str = h[10:len(h) - 1]
    tg: Node = grp(n, "target:")[0]
    # R37 G20：属性目标（self.x += v）——先 field.get 读旧值，写回走
    # gen_assign_to 的属性分支（set 前重新求值基址，stage0 指令序）。
    if tg.kind == "BIN" and tg.head[0:11] == "Attribute(.":
        pass
    elif tg.kind == "BIN" and tg.head == "Subscript":
        # R41 L5：下标目标（list[i] += v / dict[k] += v）——stage0 lower_aug_assign
        # 先按目标求值（下标读），再求值 RHS、bin，最后 assign_to 重新求值目标
        # （读-改-写；下标表达式被求值两次，stage0 -O0 指令序即如此）。
        pass
    elif tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        unsup("non-name augassign target")
    tty: str = expr_type(m, env, tg)
    val: Node = grp(n, "value:")[0]
    vty: str = expr_type(m, env, val)
    if tty == IR_STR:
        # str += str：stage0 走 pa_str_concat 运行时调用（str_iadd 专用路径），
        # 结果按「非 fresh」处理（rc_inc 后写回全局）。
        if op != "+=":
            unsup("augassign on str: " + op)
        if tg.kind != "LEAF":
            unsup("str augassign on non-name target")
        if vty != IR_STR:
            unsup("augassign str rhs " + vty)
        nm: str = head_args(tg.head)
        sl: int = fn_slot_find(f, nm)
        if sl >= 0:
            a1: int = gen_expr(m, f, env, tg)
            b1: int = gen_expr(m, f, env, val)
            v1: int = e_call_rt(m, f, "pa_str_concat", IR_STR, [a1, b1])
            rc_inc(m, f, v1)
            old1: int = e_load_slot(m, f, sl, IR_STR)
            e_store_slot(m, f, sl, v1)
            rc_dec(m, f, old1)
            return
        gi: int = gfind(m, nm)
        if gi < 0:
            unsup("augassign to unknown global " + nm)
        a: int = gen_expr(m, f, env, tg)
        b: int = gen_expr(m, f, env, val)
        v0: int = e_call_rt(m, f, "pa_str_concat", IR_STR, [a, b])
        rc_inc(m, f, v0)
        old: int = e_load_global(m, f, gi, IR_STR)
        e_store_global_raw(m, f, gi, v0)
        rc_dec(m, f, old)
        return
    if tty == IR_FLOAT:
        # stage0 lower_aug_assign：先按目标类型 coerce RHS，再走 binop 的
        # 「按 AST 类型 coerce 两侧」——int 常量因此出现两次 convert（逐字节契约）。
        if vty != IR_INT and vty != IR_FLOAT:
            unsup("augassign rhs type " + vty)
        bop0: str = aug_bin_kind(op)
        if bop0 != "add" and bop0 != "sub" and bop0 != "mul" and bop0 != "div" and bop0 != "floordiv" and bop0 != "mod" and bop0 != "pow":
            unsup("float augassign op " + op)
        cur0: int = gen_expr(m, f, env, tg)
        rv0: int = gen_expr(m, f, env, val)
        rv0 = coerce(m, f, rv0, vty, tty)
        cur0 = coerce(m, f, cur0, tty, IR_FLOAT)
        rv0 = coerce(m, f, rv0, vty, IR_FLOAT)
        r1: int = e_bin_ty(m, f, bop0, IR_FLOAT, cur0, rv0)
        gen_assign_to(m, f, env, tg, r1, IR_FLOAT)
        return
    if tty != IR_INT:
        unsup("augassign on " + tty)
    if vty != IR_INT and vty != IR_BOOL:
        unsup("augassign rhs type " + vty)
    cur: int = gen_expr(m, f, env, tg)
    rv: int = gen_expr(m, f, env, val)
    r: int = e_bin(m, f, aug_bin_kind(op), cur, rv)
    gen_assign_to(m, f, env, tg, r, IR_INT)


def gen_stmts(m: IrMod, f: IrFn, env: Env, stmts: list[Node]) -> None:
    i: int = 0
    while i < len(stmts):
        gen_stmt(m, f, env, stmts[i])
        i += 1


def gen_if(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    end: int = fn_new_block(f, "if.end")
    i: int = 0
    while i < len(n.groups):
        g: Group = n.groups[i]
        if g.label == "branch(test):":
            if i + 1 >= len(n.groups):
                unsup("malformed if")
            # 分支条件按「分支自身」的行号发射：stage0 对 elif 展开成嵌套 If，
            # 其 lineno 是 elif 关键字行（不是外层 if 行，也不是上一条语句行）。
            # 自举 AST 把一个 If 的多个分支存在同一节点里，行号由 parser 记在
            # branch_lines（第 i//2 个分支）。
            bi_line: int = i // 2
            if bi_line < len(n.branch_lines):
                m.cur_line = n.branch_lines[bi_line]
                # gen_expr 入口会用 m.expr_line 覆盖 cur_line（模拟 stage0 表达式
                # 节点自带行号）；elif 分支必须把它一起改成 elif 行，否则会被
                # 上一个语句的 expr_line（then 体最后一句）覆盖。
                m.expr_line = n.branch_lines[bi_line]
            c: int = gen_expr(m, f, env, g.kids[0])
            cty: str = expr_type(m, env, g.kids[0])
            c = truth_val(m, f, env, c, cty)
            then_b: int = fn_new_block(f, "if.then")
            has_more: int = 0
            has_else: int = 0
            if i + 2 < len(n.groups):
                if n.groups[i + 2].label == "branch(test):":
                    has_more = 1
                elif n.groups[i + 2].label == "orelse:":
                    has_else = 1
            next_b: int = end
            if has_more == 1:
                next_b = fn_new_block(f, "if.next")
            elif has_else == 1:
                next_b = fn_new_block(f, "if.else")
            e_branch(m, f, c, then_b, next_b)
            fn_switch(f, then_b)
            gen_stmts(m, f, env, n.groups[i + 1].kids)
            if not fn_term(f):
                e_jump(m, f, end)
            fn_switch(f, next_b)
            i += 2
        elif g.label == "orelse:":
            gen_stmts(m, f, env, g.kids)
            if not fn_term(f):
                e_jump(m, f, end)
            i += 1
        else:
            unsup("if group " + g.label)
    fn_switch(f, end)


def rc_mark_emit(m: IrMod, f: IrFn) -> list[int]:
    # rc_mark_at：在当前块尾发 `%m = call.rt pa_rc_mark()`，记下 (vreg, block, pos)
    # 供循环水位「完全无临时堆值时整条删除」用（vreg 编号空洞保留）。
    v: int = fn_alloc(f)
    b: int = f.cur
    r: Rec = Rec()
    r.op = "call.rt"
    r.text = vs(v) + " = call.rt pa_rc_mark()"
    r.dst = v
    r.typ = IR_INT
    r.line = m.cur_line
    f.blocks[b].insts.append(r)
    return [v, b, len(f.blocks[b].insts) - 1]


def rc_mark_erase(f: IrFn, info: list[int]) -> None:
    v: int = info[0]
    b: int = info[1]
    p: int = info[2]
    insts: list[Rec] = f.blocks[b].insts
    if p >= 0 and p < len(insts):
        if insts[p].op == "call.rt" and insts[p].dst == v:
            insts.pop(p)
    target: str = "_ = call.rt pa_rc_cleanup(" + vs(v) + ")"
    bi: int = 0
    while bi < len(f.blocks):
        src: list[Rec] = f.blocks[bi].insts
        dst: list[Rec] = []
        ii: int = 0
        while ii < len(src):
            if src[ii].op == "call.rt" and src[ii].text == target:
                ii += 1
                continue
            dst.append(src[ii])
            ii += 1
        f.blocks[bi].insts = dst
        bi += 1


def gen_while(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    cond: int = fn_new_block(f, "while.cond")
    body: int = fn_new_block(f, "while.body")
    end: int = fn_new_block(f, "while.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if len(og) > 0:
        orelse = fn_new_block(f, "while.else")
    # 循环水位 mark（stage0 lower_while）：body 入口 + orelse/end 各一次 cleanup；
    # 条件与循环体都不产生临时堆值时整条脚手架删除（只留 vreg 空洞）。
    loop_mark: list[int] = rc_mark_emit(m, f)
    e_jump(m, f, cond)
    fn_switch(f, cond)
    m.cur_line = n.line
    pushes_before_cond: int = f.rc_pushes
    c: int = gen_expr(m, f, env, grp(n, "cond:")[0])
    cty: str = expr_type(m, env, grp(n, "cond:")[0])
    c = truth_val(m, f, env, c, cty)
    e_branch(m, f, c, body, orelse)
    fn_switch(f, body)
    rc_cleanup(m, f, loop_mark[0])
    f.loops_end.append(end)
    f.loops_cont.append(cond)
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
    if not fn_term(f):
        e_jump(m, f, cond)
    fn_switch(f, orelse)
    rc_cleanup(m, f, loop_mark[0])
    if len(og) > 0:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)
    if f.rc_pushes == pushes_before_cond:
        rc_mark_erase(f, loop_mark)


def const_int_node(n: Node) -> int:
    if n.kind == "LEAF" and n.head[0:9] == "Constant(":
        inner: str = const_inner(n.head)
        if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
            unsup("expected int constant")
        if inner.find(".") >= 0 or inner.find("big") >= 0 or inner.find("u64") >= 0 or inner.find("e") >= 0:
            unsup("expected int constant")
        return int(inner)
    if n.kind == "BIN" and n.head == "UnaryOp(-)":
        return -const_int_node(n.kids[0])
    unsup("expected int constant")
    return 0


def range_call_args(n: Node) -> list[Node]:
    if n.kind != "CALL":
        unsup("for 迭代源（只支持 range）")
    fk: list[Node] = grp(n, "func:")
    if len(fk) != 1:
        unsup("range call shape")
    if fk[0].kind != "LEAF" or fk[0].head != "Name(range)":
        unsup("for 迭代源（只支持 range）")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 3:
        unsup("range() 参数个数（只支持 1~3）")
    if len(n.groups) > 2:
        unsup("range() keyword 参数")
    return args


def gen_for(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    tg: Node = grp(n, "target:")[0]
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        unsup("for target")
    iter_n: Node = grp(n, "iter:")[0]
    is_range: int = 0
    if iter_n.kind == "CALL":
        rfk: list[Node] = grp(iter_n, "func:")
        if len(rfk) == 1 and rfk[0].kind == "LEAF" and rfk[0].head == "Name(range)":
            is_range = 1
    if is_range == 0:
        ity: str = expr_type(m, env, iter_n)
        # R38 heapval：序列迭代（list[...] / str）统一走 index 循环
        # （stage0 lower_for_seq）。元素是堆值（str/类/list/dict/tuple）时
        # 循环变量按借用 rc_inc 一次再覆盖旧值 —— 与 list[str] 同口径。
        if ty_is_list_ty(ity) == 1:
            if container_elem_ty(ity) == "":
                unsup("for element type " + ity)
            gen_for_seq(m, f, env, n, tg, iter_n, 0)
            return
        if ity == IR_STR:
            gen_for_seq(m, f, env, n, tg, iter_n, 1)
            return
        if ty_is_dict_ty(ity) == 1:
            gen_for_dict(m, f, env, n, tg, iter_n)
            return
        if ity == "bytes":
            # stage0：bytes 迭代先物化成 list[int]（BytesToList）再走 list 路径。
            gen_for_seq(m, f, env, n, tg, iter_n, 2)
            return
        if ty_is_tuple_ty(ity) == 1:
            # stage0：定长 tuple 迭代按下标取；元素类型不同时 stage0 推 unknown
            # （本子集不建模 unknown 循环变量）→ 只支持同构 tuple，异构 fail-closed。
            gen_for_seq(m, f, env, n, tg, iter_n, 3)
            return
        unsup("for iterable type " + ity)
    args: list[Node] = range_call_args(iter_n)
    step: int = 1
    neg: int = 0
    if len(args) == 3:
        # 3 参 range：步长必须是整型常量（IR 的 cmp 方向/增量都按常量步长生成）。
        sn: Node = args[2]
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
    ctr: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, ctr, start)
    cond: int = fn_new_block(f, "for.cond")
    body: int = fn_new_block(f, "for.body")
    incr: int = fn_new_block(f, "for.incr")
    end: int = fn_new_block(f, "for.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if len(og) > 0:
        orelse = fn_new_block(f, "for.else")
    fn_alloc(f)  # loop_mark（vreg 空洞）
    e_jump(m, f, cond)
    fn_switch(f, cond)
    cv: int = e_load_slot(m, f, ctr, IR_INT)
    cmp_kind: str = "lt"
    if neg == 1:
        cmp_kind = "gt"
    cc: int = e_cmp(m, f, cmp_kind, cv, stop)
    e_branch(m, f, cc, body, orelse)
    fn_switch(f, body)
    iv: int = e_load_slot(m, f, ctr, IR_INT)
    gen_assign_to(m, f, env, tg, iv, IR_INT)
    f.loops_end.append(end)
    f.loops_cont.append(incr)
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
    if not fn_term(f):
        e_jump(m, f, incr)
    fn_switch(f, incr)
    iv2: int = e_load_slot(m, f, ctr, IR_INT)
    step_v: int = e_const_int(m, f, step)
    iv3: int = e_bin(m, f, "add", iv2, step_v)
    e_store_slot(m, f, ctr, iv3)
    e_jump(m, f, cond)
    fn_switch(f, orelse)
    if len(og) > 0:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)


def gen_for_seq(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node, iter_n: Node,
                kind: int) -> None:
    # R38 heapval：stage0 lower_for_seq 的逐字节复刻。
    #   kind=0 list[...]：index 循环 + 条件里每轮重读 len（patch_cond_reload_len）；
    #   kind=1 str      ：顺序游标 pa_str_char_at_cursor（每轮新码点串进临时栈）。
    # 循环水位 loop_mark：body/incr/orelse/end 各一次 cleanup；循环体净 push 为 0
    # 时整条脚手架删除（vreg 空洞保留）——与 stage0 erase_cleanup 同口径。
    ity: str = expr_type(m, env, iter_n)
    ety: str = container_elem_ty(ity)
    if kind == 1:
        ety = IR_STR
    if kind == 3:
        ets3: list[str] = tuple_elem_tys(ity)
        if len(ets3) == 0:
            unsup("for iterable type " + ity)
        ety = ets3[0]
        ei3: int = 1
        while ei3 < len(ets3):
            if ets3[ei3] != ety:
                unsup("for iterable type " + ity)
            ei3 += 1
    m.cur_line = n.line
    it: int = gen_expr(m, f, env, iter_n)
    if fresh_take(f, it) == 0:
        # 借用序列补一份引用交给临时栈（循环期间持有，语句边界 cleanup 释放）；
        # 新分配的值已经在临时栈上，无需再补。
        rc_inc(m, f, it)
        e_call_rt_void(m, f, "pa_rc_temp", [it])
        f.rc_pushes += 1
    if kind == 2:
        # stage0：bytes 物化成 list[int] 后按普通 list 迭代（元素类型 int）。
        xs: int = e_call_rt(m, f, "pa_bytes_to_list", "list[int]", [it])
        rc_temp_push_borrowed(m, f, xs)
        it = xs
        ety = IR_INT
        kind = 0
    nv: int = e_len(m, f, it)  # 死 vreg（list）；str 的 cond 拿它当上界
    ctr: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, ctr, e_const_int(m, f, 0))
    cp: int = -1
    if kind == 1:
        # stage0 new_str_cursor：两个 int 临时槽（码点游标/字节偏移），先发两条
        # dead slot.addr 再存 -1/0；取过地址的槽不参与寄存器提升（SlotAddr）。
        cp = fn_slot_new(f, IR_INT)
        coff: int = fn_slot_new(f, IR_INT)
        e_slot_addr(m, f, cp)
        e_slot_addr(m, f, coff)
        e_store_slot(m, f, cp, e_const_int(m, f, -1))
        e_store_slot(m, f, coff, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "for.cond")
    body: int = fn_new_block(f, "for.body")
    incr: int = fn_new_block(f, "for.incr")
    end: int = fn_new_block(f, "for.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if len(og) > 0:
        orelse = fn_new_block(f, "for.else")
    pushes_before_loop: int = f.rc_pushes
    loop_mark: list[int] = rc_mark_emit(m, f)
    e_jump(m, f, cond)
    fn_switch(f, cond)
    m.cur_line = n.line
    cv: int = e_load_slot(m, f, ctr, IR_INT)
    cc_rec: Rec = Rec()
    cc_rec.op = "cmp.lt"
    cc_rec.typ = IR_BOOL
    cc_rec.line = n.line
    cc: int = fn_alloc(f)
    cc_rec.dst = cc
    if kind == 0:
        # cond 的 len 是 patch_cond_reload_len 在**循环体生成之后**才分配的
        # vreg（行号 0，插在 cmp 之前、替换 cmp 右操作数）——编号必须照这个顺序。
        cc_rec.text = vs(cc) + " = cmp.lt " + vs(cv) + ", PENDING"
    else:
        # str/tuple/dict/set 不补 len：cond 直接用入口缓存的 len vreg。
        cc_rec.text = vs(cc) + " = cmp.lt " + vs(cv) + ", " + vs(nv)
    f.blocks[cond].insts.append(cc_rec)
    e_branch(m, f, cc, body, orelse)
    fn_switch(f, body)
    rc_cleanup(m, f, loop_mark[0])
    iv: int = e_load_slot(m, f, ctr, IR_INT)
    ev: int = -1
    if kind == 0 or kind == 3:
        ev = e_index_get(m, f, it, iv, ety)
    else:
        curp: int = e_slot_addr(m, f, cp)
        ev = e_call_rt(m, f, "pa_str_char_at_cursor", IR_STR, [it, iv, curp])
        # stage0 str_char_at：def + push_temp（**不进 fresh_vregs**）→ 写槽走 retain。
        rc_temp_push_borrowed(m, f, ev)
    gen_assign_to(m, f, env, tg, ev, ety)
    # 循环体里循环变量的静态类型 = 本轮迭代的元素类型（stage0 typecheck 的
    # 流敏感窄化；同一变量在多个分支迭代不同容器时，属性偏移必须按当前容器）。
    if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
        env.set(head_args(tg.head), ety)
    f.loops_end.append(end)
    f.loops_cont.append(incr)
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
    if not fn_term(f):
        e_jump(m, f, incr)
    if kind == 0:
        # 循环体可能有副作用（改列表长度）→ 条件里的 len 每轮重读：
        # patch_cond_reload_len 在 body 之后分配 len_now vreg（行号 0），
        # 插到 cond 的 cmp 之前并替换 cmp 的右操作数。
        ln_now: int = fn_alloc(f)
        r_ln: Rec = Rec()
        r_ln.op = "len"
        r_ln.text = vs(ln_now) + " = len " + vs(it)
        r_ln.dst = ln_now
        r_ln.typ = IR_INT
        r_ln.line = 0
        f.blocks[cond].insts.insert(len(f.blocks[cond].insts) - 2, r_ln)
        cc_rec.text = vs(cc) + " = cmp.lt " + vs(cv) + ", " + vs(ln_now)
    fn_switch(f, incr)
    rc_cleanup(m, f, loop_mark[0])
    iv2: int = e_load_slot(m, f, ctr, IR_INT)
    one: int = e_const_int(m, f, 1)
    iv3: int = e_bin(m, f, "add", iv2, one)
    e_store_slot(m, f, ctr, iv3)
    e_jump(m, f, cond)
    fn_switch(f, orelse)
    rc_cleanup(m, f, loop_mark[0])
    if len(og) > 0:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)
    rc_cleanup(m, f, loop_mark[0])
    if f.rc_pushes == pushes_before_loop:
        rc_mark_erase(f, loop_mark)


def e_end_unreachable(m: IrMod, f: IrFn) -> None:
    # stage0 end_unreachable：raise 之后开一个无终结指令的死块（块名 unreachable）。
    fn_switch(f, fn_new_block(f, "unreachable"))


def e_raise_runtime(m: IrMod, f: IrFn, msg: str) -> None:
    # stage0 raise_rt(Raise)：pa_raise(const str "RuntimeError", const str msg)。
    t: int = e_const_str(m, f, intern_str(m, "RuntimeError"))
    mv: int = e_const_str(m, f, intern_str(m, msg))
    e_call_rt_void(m, f, "pa_raise", [t, mv])


def gen_for_dict(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node, iter_n: Node) -> None:
    # R38 heapval：stage0 lower_for_seq 的 dict 形态（按键插入序迭代 key）。
    # 条件块里先查「大小变化 → RuntimeError」，再查「key 集合变化 → RuntimeError」
    # （pa_dict_version 版本槽），之后才是 i < len 的下标循环；key_at 返回借用。
    ity: str = expr_type(m, env, iter_n)
    kty: str = dict_key_ty(ity)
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
    if len(og) > 0:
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
    cc_rec: Rec = Rec()
    cc_rec.op = "cmp.lt"
    cc_rec.typ = IR_BOOL
    cc_rec.line = n.line
    cc: int = fn_alloc(f)
    cc_rec.dst = cc
    cc_rec.text = vs(cc) + " = cmp.lt " + vs(cv) + ", " + vs(nv)
    f.blocks[kok].insts.append(cc_rec)
    e_branch(m, f, cc, body, orelse)
    fn_switch(f, body)
    rc_cleanup(m, f, loop_mark[0])
    iv: int = e_load_slot(m, f, ctr, IR_INT)
    ev: int = e_call_rt(m, f, "pa_dict_key_at", kty, [it, iv])
    gen_assign_to(m, f, env, tg, ev, kty)
    if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
        env.set(head_args(tg.head), kty)
    f.loops_end.append(end)
    f.loops_cont.append(incr)
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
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
    if len(og) > 0:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)
    rc_cleanup(m, f, loop_mark[0])
    if f.rc_pushes == pushes_before_loop:
        rc_mark_erase(f, loop_mark)


# ── G15：异常处理（raise / try-except-finally，零开销表驱动路径）───────────
# 与 stage0 lower/exc.cpp 的 lower_try_zero_cost 逐句对齐：保护区标记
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
    f.ck_kind.append(kind)
    f.ck_slot.append(slot)
    f.ck_body.append(body)


def clean_pop(f: IrFn) -> None:
    f.ck_kind.pop()
    f.ck_slot.pop()
    f.ck_body.pop()


def find_cleanup(f: IrFn, kind: str) -> int:
    # 最内层指定 kind 的下标（stage0 的「从后往前找」）。
    i: int = len(f.ck_kind) - 1
    while i >= 0:
        if f.ck_kind[i] == kind:
            return i
        i -= 1
    return -1


def emit_cleanup_exits(m: IrMod, f: IrFn, env: Env, down_to: int) -> None:
    # stage0 stmt_with.cpp emit_cleanup_exits：内到外，只发射不改编译期栈。
    i: int = len(f.ck_kind) - 1
    while i >= down_to:
        k: str = f.ck_kind[i]
        if k == "done":
            e_call_rt_void(m, f, "pa_exc_done", [])
        elif k == "fin":
            body: list[Node] = f.ck_body[i]
            # stage0 跑内联 finally 体前把编译期栈截断到本项之前（避免重入）：
            # 体内 return/raise 的清理只看到更外层的项，之后恢复原栈。
            saved_k: list[str] = f.ck_kind
            saved_s: list[int] = f.ck_slot
            saved_b: list[list[Node]] = f.ck_body
            f.ck_kind = []
            f.ck_slot = []
            f.ck_body = []
            jj: int = 0
            while jj < i:
                f.ck_kind.append(saved_k[jj])
                f.ck_slot.append(saved_s[jj])
                f.ck_body.append(saved_b[jj])
                jj += 1
            j: int = 0
            while j < len(body):
                gen_stmt(m, f, env, body[j])
                j += 1
            f.ck_kind = saved_k
            f.ck_slot = saved_s
            f.ck_body = saved_b
        elif k == "zc":
            if len(f.ck_body[i]) > 0:
                # stage0 把 finalbody 挪到函数末尾的独立块（fin.early）再跑；
                # 块重排未建模 → fail-closed，绝不发错 IR。
                unsup("early exit through finally")
            e_call_rt_void(m, f, "pa_eh_leave", [])
            mv: int = e_load_slot(m, f, f.ck_slot[i], IR_INT)
            rc_cleanup(m, f, mv)
        i -= 1


def exc_match_one(m: IrMod, f: IrFn, e: Node) -> int:
    if e.kind != "LEAF" or e.head[0:5] != "Name(":
        unsup("except requires a built-in exception name")
    nm: str = head_args(e.head)
    if is_exc_name(nm) == 0:
        unsup("except of non-builtin exception " + nm)
    s: int = e_const_str(m, f, intern_str(m, nm))
    return e_call_rt(m, f, "pa_exc_matches", IR_BOOL, [s])


def gen_exc_match(m: IrMod, f: IrFn, e: Node) -> int:
    # stage0 lower_exc_match：单类型一次 matches；tuple 逐项 matches 后 bin.or
    #（首项之前的 acc 是 const bool False）。
    if e.kind == "SEQ" and e.head == "Tuple":
        acc: int = e_const_bool(m, f, 0)
        i: int = 0
        while i < len(e.kids):
            m1: int = exc_match_one(m, f, e.kids[i])
            acc = e_bin(m, f, "or", acc, m1)
            i += 1
        return acc
    return exc_match_one(m, f, e)


def raise_rt_name(f: IrFn) -> str:
    # stage0 raise_rt：保护区里用 _Unwind 版（pa_eh_*），否则老 setjmp 版。
    if f.zc_depth > 0:
        return "pa_eh_raise_value_from"
    return "pa_raise_value_from"


def gen_raise_ctor(m: IrMod, f: IrFn, env: Env, call: Node, cname: str) -> None:
    # stage0 lower/call.cpp 的扁平异常构造：
    #   %t = const.str <type>; %z = const.int 0; %m = <msg expr>;
    #   %v = call.rt pa_exc_value_new(%t, %m) ; rc_temp(%v);
    #   %c = const.int 0; call.rt pa_[eh_]raise_value_from(%v, %c)
    tv: int = e_const_str(m, f, intern_str(m, cname))
    zero: int = e_const_int(m, f, 0)
    args: list[Node] = maybe_grp(call, "args:")
    if has_group(call, "keywords:") == 1:
        unsup("raise does not accept keyword arguments")
    if len(args) > 1:
        unsup("multiple exception constructor arguments")
    msg: int = zero
    if len(args) == 1:
        aty: str = expr_type(m, env, args[0])
        if aty != IR_STR:
            unsup("exception message type " + aty)
        msg = gen_expr(m, f, env, args[0])
    v: int = e_call_rt(m, f, "pa_exc_value_new", cname, [tv, msg])
    rc_temp_push(m, f, v)
    c0: int = e_const_int(m, f, 0)
    e_call_rt_void(m, f, raise_rt_name(f), [v, c0])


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


def gen_try(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    body: list[Node] = grp(n, "body:")
    orelse: list[Node] = n.elsebody
    fin: list[Node] = maybe_grp(n, "finally:")
    has_fin: int = 0
    if has_group(n, "finally:") == 1:
        has_fin = 1
    # handler 名单：组标签 'except <name>:'，类型在 n.exc_types 里按顺序。
    hnames: list[str] = []
    hbodies: list[list[Node]] = []
    gi: int = 0
    while gi < len(n.groups):
        lab: str = n.groups[gi].label
        if lab[0:7] == "except ":
            hnames.append(strip_sp_l(lab[7:len(lab) - 1]))
            hbodies.append(n.groups[gi].kids)
        gi += 1
    htypes: list[Node] = []
    gi = 0
    while gi < len(hnames):
        if gi < len(n.exc_types):
            htypes.append(n.exc_types[gi])
        else:
            htypes.append(Node())
        gi += 1
    # 块创建顺序 = stage0 lower_try_zero_cost：else → finally → body。
    else_block: int = -1
    if len(orelse) > 0:
        else_block = fn_new_block(f, "try.else")
    fin_block: int = -1
    if has_fin == 1:
        fin_block = fn_new_block(f, "try.finally")
    body_b: int = fn_new_block(f, "try.body")
    mark: int = e_call_rt(m, f, "pa_rc_mark", IR_INT, [])
    mark_slot: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, mark_slot, mark)
    e_jump(m, f, body_b)
    fn_switch(f, body_b)
    fn_emit(m, f, "eh.begin", "eh.begin")
    clean_push(f, "zc", mark_slot, fin)
    f.zc_depth += 1
    gen_stmts(m, f, env, body)
    f.zc_depth -= 1
    clean_pop(f)
    body_end: int = fn_new_block(f, "try.body.end")
    land: int = fn_new_block(f, "try.land")
    end: int = fn_new_block(f, "try.end")
    if not fn_term(f):
        e_jump(m, f, body_end)
    fn_switch(f, body_end)
    fn_emit(m, f, "eh.end", "eh.end")
    mv: int = e_load_slot(m, f, mark_slot, IR_INT)
    rc_cleanup(m, f, mv)
    tgt: int = end
    if len(orelse) > 0:
        tgt = else_block
    elif has_fin == 1:
        tgt = fin_block
    e_jump(m, f, tgt)
    # landing pad：personality 把展开包装指针放进 %rax；pa_eh_land 取回。
    fn_switch(f, land)
    fn_emit(m, f, "eh.landing.pad", "eh.landing.pad")
    e_call_rt_void(m, f, "pa_eh_land", [])
    e_call_rt_void(m, f, "pa_eh_leave", [])
    mv2: int = e_load_slot(m, f, mark_slot, IR_INT)
    rc_cleanup(m, f, mv2)
    # 异常分发链（与 lower_try_core 的 land 块逐句一致）。
    hb_blocks: list[int] = []
    bare: int = 0
    hi: int = 0
    while hi < len(hnames):
        hb: int = fn_new_block(f, "except.body")
        hb_blocks.append(hb)
        if bare == 1:
            hi += 1
            continue
        if htypes[hi].kind != "":
            mres: int = gen_exc_match(m, f, htypes[hi])
            nxt: int = fn_new_block(f, "except.next")
            e_branch(m, f, mres, hb, nxt)
            fn_switch(f, nxt)
        else:
            bare = 1
            e_jump(m, f, hb)
        hi += 1
    if bare == 0:
        if has_fin == 1:
            gen_stmts(m, f, env, fin)
        if not fn_term(f):
            e_call_rt_void(m, f, "pa_eh_rethrow", [])
            end_unreachable(f)
    # handler 体。
    hi = 0
    while hi < len(hb_blocks):
        fn_switch(f, hb_blocks[hi])
        ev: int = e_call_rt(m, f, "pa_exc_accept_value", IR_EXC, [])
        shadow: int = -1
        saved_t: str = ""
        has_saved: int = 0
        vi0: int = -1
        if hnames[hi] != "":
            shadow = fn_slot_new(f, IR_EXC)
            store_exc_slot(m, f, shadow, ev)
            vi0 = env.find(hnames[hi])
            if vi0 >= 0:
                saved_t = env.tys[vi0]
                has_saved = 1
            env.set(hnames[hi], IR_EXC)
            # 绑定名解析成 shadow 槽（stage0 comp_slots_ 同口径）。已被同名
            # 局部/形参占用时 fail-closed（作用域遮蔽未建模）。
            if fn_slot_find(f, hnames[hi]) >= 0:
                unsup("except binding shadows an existing local: " + hnames[hi])
            f.slot_names[shadow] = hnames[hi]
        rc_dec(m, f, ev)
        clean_push(f, "done", -1, [])
        if has_fin == 1:
            clean_push(f, "fin", -1, fin)
        gen_stmts(m, f, env, hbodies[hi])
        if has_fin == 1:
            clean_pop(f)
        clean_pop(f)
        if shadow >= 0:
            if has_saved == 1:
                env.set(hnames[hi], saved_t)
            else:
                vi2: int = env.find(hnames[hi])
                if vi2 >= 0:
                    env.names.pop(vi2)
                    env.tys.pop(vi2)
            f.slot_names[shadow] = ""
        if fn_term(f):
            hi += 1
            continue
        e_call_rt_void(m, f, "pa_exc_done", [])
        jt: int = end
        if has_fin == 1:
            jt = fin_block
        e_jump(m, f, jt)
        hi += 1
    # try-else 体（保护区外）。
    if else_block >= 0:
        fn_switch(f, else_block)
        if has_fin == 1:
            clean_push(f, "fin", -1, fin)
        gen_stmts(m, f, env, orelse)
        if has_fin == 1:
            clean_pop(f)
        if not fn_term(f):
            jt2: int = end
            if has_fin == 1:
                jt2 = fin_block
            e_jump(m, f, jt2)
    # finally 正常路径。
    if has_fin == 1:
        fn_switch(f, fin_block)
        gen_stmts(m, f, env, fin)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)




def gen_stmt(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # 语句级临时栈水位（stage0 lower/stmt.cpp）：先分配 mark vreg；语句结束
    # 若临时栈净 push 数变了，才真的发 %m = call.rt pa_rc_mark() + cleanup(m)，
    # 否则 mark 指令被删、只剩 vreg 空洞。
    m.cur_line = n.line
    m.expr_line = n.line
    mark_v: int = fn_alloc(f)
    blk0: int = f.cur
    pos0: int = len(f.blocks[blk0].insts)
    pushes_before: int = f.rc_pushes
    gen_stmt_inner(m, f, env, n)
    if f.rc_pushes == pushes_before:
        return
    r: Rec = Rec()
    r.op = "call.rt"
    r.text = vs(mark_v) + " = call.rt pa_rc_mark()"
    r.dst = mark_v
    r.typ = IR_INT
    r.line = n.line
    f.blocks[blk0].insts.insert(pos0, r)
    if fn_term(f):
        # 终止语句（return/break）：cleanup 由 return 路径的 fn_mark 兜底，
        # 语句 mark 指令仍保留（stage0 stmt() 同口径）。
        return
    rc_cleanup(m, f, mark_v)


def is_empty_list_lit(n: Node) -> int:
    if n.kind == "SEQ" and n.head == "List" and len(n.kids) == 0:
        return 1
    return 0


def is_int_const_leaf(n: Node) -> int:
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        return 0
    inner: str = const_inner(n.head)
    if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
        return 0
    if inner == "True" or inner == "False" or inner == "None":
        return 0
    if inner[0:4] == "big " or len(inner) > 3 and inner[len(inner) - 3:] == "u64":
        return 0
    if inner.find(".") >= 0 or inner.find("e") >= 0:
        return 0
    return 1


def is_big_typed_lit(n: Node) -> int:
    # stage0 accept_literal_into 目标 Big 的形态：普通整型字面量，或一元 +/- 的
    # 整型字面量（一元节点被定型为 big、操作数仍是 int）。
    if is_int_const_leaf(n) == 1:
        return 1
    if n.kind == "BIN" and n.head[0:8] == "UnaryOp(":
        op: str = head_args(n.head)
        if op == "-" or op == "+":
            if len(n.kids) == 1 and is_int_const_leaf(n.kids[0]) == 1:
                return 1
    return 0


def gen_empty_list_want(m: IrMod, f: IrFn, want: str) -> int:
    # stage0 typed_literal：空 list 字面量按标注构造（list.new{} ; list[T]）。
    v: int = e_list_new(m, f, [], want)
    rc_temp_push(m, f, v)
    return v


def target_want_ty(m: IrMod, env: Env, f: IrFn, tg: Node) -> str:
    # 赋值/标注目标的静态类型（空 list 字面量的期望类型来源）。
    if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
        nm: str = head_args(tg.head)
        s: int = fn_slot_find(f, nm)
        if s >= 0:
            return f.slot_ty[s]
        gi: int = gfind(m, nm)
        if gi >= 0:
            return m.globals_t[gi]
        vi: int = env.find(nm)
        if vi >= 0:
            return env.tys[vi]
        return ""
    if tg.kind == "BIN" and tg.head[0:11] == "Attribute(.":
        attr: str = tg.head[11:len(tg.head) - 1]
        bt: str = expr_type(m, env, tg.kids[0])
        ci: int = cls_find(bt)
        if ci < 0:
            return ""
        fi: int = cls_field_find(CLASSES[ci], attr)
        if fi < 0:
            return ""
        return CLASSES[ci].field_tys[fi]
    if tg.kind == "BIN" and tg.head == "Subscript":
        bt2: str = expr_type(m, env, tg.kids[0])
        return container_elem_ty(bt2)
    return ""


def gen_stmt_inner(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    k: str = n.kind
    if k == "LABELED":
        h: str = n.head
        if h == "AnnAssign":
            ty: str = ann_ty(grp(n, "annotation:")[0])
            vals: list[Node] = maybe_grp(n, "value:")
            if len(vals) == 0:
                return
            v: int = -1
            vty0: str = ""
            exp0: str = m.expect
            m.expect = ty
            if is_empty_list_lit(vals[0]) == 1 and ty[0:5] == "list[":
                v = gen_empty_list_want(m, f, ty)
                vty0 = ty
            elif ty == "u64" and is_int_const_leaf(vals[0]) == 1:
                # stage0 typed literal：u64 标注下的整型常量直接以 u64 发射。
                v = e_const_int_ty(m, f, int(const_inner(vals[0].head)), "u64")
                vty0 = "u64"
            elif ty == "big" and is_big_typed_lit(vals[0]) == 1:
                # R39 G10：big 标注下的整型字面量 → const.big（stage0 desugar
                # fold_big_ann 的折叠形态；负字面量是 const.big + pa_big_neg）。
                v = gen_big_ann_value(m, f, env, vals[0])
                vty0 = "big"
            else:
                v = gen_expr(m, f, env, vals[0])
                vty0 = expr_type(m, env, vals[0])
            m.expect = exp0
            gen_assign_to(m, f, env, grp(n, "target:")[0], v, vty0)
            return
        if h == "Assign":
            vals2: list[Node] = grp(n, "value:")
            v2: int = -1
            vty2: str = ""
            want0: str = ""
            tg_first: Node = Node()
            ntgt: int = 0
            jw: int = 0
            while jw < len(n.groups):
                if n.groups[jw].label == "target:":
                    ntgt += 1
                    tg_first = n.groups[jw].kids[0]
                jw += 1
            if ntgt == 1:
                want0 = target_want_ty(m, env, f, tg_first)
            exp2: str = m.expect
            expt: str = ""
            if ntgt == 1:
                expt = assign_target_ty(m, env, tg_first)
                if expt != "":
                    m.expect = expt
                if want0 == "":
                    want0 = expt
            is_attr_tg: int = 0
            if ntgt == 1 and tg_first.kind == "BIN" and tg_first.head[0:11] == "Attribute(.":
                is_attr_tg = 1
            if is_empty_list_lit(vals2[0]) == 1 and want0[0:5] == "list[":
                v2 = gen_empty_list_want(m, f, want0)
                vty2 = want0
            elif expt == "big" and is_attr_tg == 1 and is_big_typed_lit(vals2[0]) == 1:
                # R39 G10：stage0 对定宽/big 字段目标的字面量做 accept_literal_into；
                # 属主字段目标的整型字面量直接以 const.big 发射。
                v2 = gen_big_value(m, f, env, vals2[0])
                vty2 = "big"
            else:
                v2 = gen_expr(m, f, env, vals2[0])
                vty2 = expr_type(m, env, vals2[0])
            m.expect = exp2
            j: int = 0
            while j < len(n.groups):
                if n.groups[j].label == "target:":
                    gen_assign_to(m, f, env, n.groups[j].kids[0], v2, vty2)
                j += 1
            return
        if h[0:10] == "AugAssign(":
            gen_augassign(m, f, env, n)
            return
        unsup("statement " + h)
    if k == "IF":
        gen_if(m, f, env, n)
        return
    if k == "WHILE":
        gen_while(m, f, env, n)
        return
    if k == "FOR":
        gen_for(m, f, env, n)
        return
    if k == "TRY":
        gen_try(m, f, env, n)
        return
    if k == "BIN":
        if n.head == "ExprStmt":
            gen_expr(m, f, env, n.kids[0])
            return
        if n.head == "Raise":
            gen_raise(m, f, env, n)
            return
        if n.head == "Return":
            rv2: int = -1
            rty2: str = IR_NONE
            if len(n.kids) > 0:
                if is_empty_list_lit(n.kids[0]) == 1 and f.ret[0:5] == "list[":
                    rv2 = gen_empty_list_want(m, f, f.ret)
                    rty2 = f.ret
                elif f.ret == "u64" and is_int_const_leaf(n.kids[0]) == 1:
                    rv2 = e_const_int_ty(m, f, int(const_inner(n.kids[0].head)), "u64")
                    rty2 = "u64"
                elif f.ret == "big" and is_big_typed_lit(n.kids[0]) == 1:
                    # R39 G10：返回类型 big 的字面量 → const.big（accept_literal_into）。
                    rv2 = gen_big_value(m, f, env, n.kids[0])
                    rty2 = "big"
                else:
                    rv2 = gen_expr(m, f, env, n.kids[0])
                    rty2 = expr_type(m, env, n.kids[0])
                if f.ret != IR_NONE:
                    rv2 = coerce(m, f, rv2, rty2, f.ret)
                if is_heap(rty2):
                    # own_return_value：fresh 值 take 转移（净 push 不减，与
                    # stage0 的直接 rc_temp_take 同口径），其余 retain 一份。
                    if fresh_take(f, rv2) == 1:
                        rc_temp_take(m, f, rv2)
                    else:
                        rc_inc(m, f, rv2)
            emit_cleanup_exits(m, f, env, 0)
            if f.rc_pushes > 0 and f.fn_mark >= 0:
                rc_cleanup(m, f, f.fn_mark)
                f.fn_mark_used = 1
            release_heap_slots(m, f)
            e_return(m, f, rv2)
            return
        unsup("statement " + n.head)
    if k == "LEAF":
        if n.head[0:7] == "Import ":
            # `import sys` 只是名字声明：stage0 -O0 IR 不发指令（语句级 mark
            # vreg 空洞仍消耗一个）。其它模块未建模 → fail-closed。
            if n.head == "Import sys":
                return
            # R41 L5：`import time` 同 sys 只是名字声明（time.perf_counter 由
            # lower_expr 的 native 调用映射发射）。
            if n.head == "Import time":
                return
            unsup("import " + n.head[7:])
        if n.head[0:11] == "ImportFrom(":
            unsup("from-import " + n.head[11:len(n.head) - 1])
        if n.head[0:7] == "Global ":
            # global 声明只在类型检查阶段生效：stage0 的 -O0 IR 不发射指令，但语句级
            # mark vreg 空洞仍消耗一个 vreg（与 lower/stmt.cpp 的每语句 mark 同口径）。
            return
        if n.head == "Pass":
            return
        if n.head == "Break":
            if len(f.loops_end) == 0:
                unsup("break outside loop")
            if len(f.ck_kind) > 0:
                unsup("break crossing exception region")
            e_jump(m, f, f.loops_end[len(f.loops_end) - 1])
            return
        if n.head == "Continue":
            if len(f.loops_cont) == 0:
                unsup("continue outside loop")
            if len(f.ck_kind) > 0:
                unsup("continue crossing exception region")
            e_jump(m, f, f.loops_cont[len(f.loops_cont) - 1])
            return
        unsup("statement leaf " + n.head)
    if k == "FUNCDEF":
        gen_funcdef(m, f, n)
        return
    if k == "CLASSDEF":
        gen_classdef(m, f, env, n)
        return
    unsup("statement kind " + k)


def gen_funcdef(m: IrMod, f: IrFn, n: Node) -> None:
    if f.idx != 0:
        unsup("nested function definition")
    nm: str = head_args(n.head)
    fi: int = fn_find(m, nm)
    if fi <= 0:
        unsup("function not precomputed: " + nm)
    fidx: int = m.fn_expected[fi - 1]
    if len(m.funcs) != fidx:
        unsup("function index order mismatch: " + nm)
    compile_fn(m, n, fi)
    fty: str = ty_func(m.fn_params[fi - 1], m.fn_rets[fi - 1])
    fv: int = e_func_addr(m, f, fidx, fty)
    gi: int = gfind(m, nm)
    if gi < 0:
        unsup("function global not found: " + nm)
    store_global(m, f, gi, fv)


def compile_fn(m: IrMod, n: Node, fi: int) -> None:
    nm: str = m.fn_names[fi - 1]
    fidx: int = m.fn_expected[fi - 1]
    f: IrFn = IrFn(fidx, nm + "_" + str(fidx), m.fn_rets[fi - 1])
    m.funcs.append(f)
    fn_new_block(f, "entry")
    fn_switch(f, 0)
    pn: list[str] = arg_pos_params(n)
    pt: list[str] = arg_pos_types(n)
    env: Env = Env()
    i: int = 0
    while i < len(pn):
        s: int = fn_slot_new(f, pt[i])
        f.slot_names[s] = pn[i]
        f.params.append(s)
        f.param_ty.append(pt[i])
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
    allnames: list[str] = []
    i = 0
    while i < len(pn):
        allnames.append(pn[i])
        i += 1
    i = 0
    while i < len(hn):
        j: int = 0
        found: int = 0
        while j < len(allnames):
            if allnames[j] == hn[i]:
                found = 1
            j += 1
        if found == 0:
            allnames.append(hn[i])
        i += 1
    order: list[str] = um_order(allnames)
    i = 0
    while i < len(order):
        nm2: str = order[i]
        is_param: int = 0
        j = 0
        while j < len(pn):
            if pn[j] == nm2:
                is_param = 1
            j += 1
        if is_param == 0:
            ty: str = env.get(nm2)
            s2: int = fn_slot_new(f, ty)
            f.slot_names[s2] = nm2
        i += 1
    f.fn_mark = fn_alloc(f)  # fn_mark（不产生临时值时只剩 vreg 空洞 %0）
    # 堆形参入口 retain/release 的最终形态由「函数体是否写过」决定。
    f.param_stored = param_stored_list(pn, pt, body)
    emit_param_prolog(m, f)
    gen_stmts(m, f, env, body)
    if not fn_term(f):
        if f.rc_pushes > 0 and f.fn_mark >= 0:
            rc_cleanup(m, f, f.fn_mark)
            f.fn_mark_used = 1
        release_heap_slots(m, f)
        e_return(m, f, -1)
    if f.fn_mark_used == 1 or (fn_term(f) == 1 and f.rc_pushes > 0):
        # 函数入口的水位 mark：rc_pushes>0 时保留（stage0 lower.cpp 同判据）。
        r0: Rec = Rec()
        r0.op = "call.rt"
        r0.text = vs(f.fn_mark) + " = call.rt pa_rc_mark()"
        r0.dst = f.fn_mark
        r0.typ = IR_INT
        r0.line = n.line
        f.blocks[0].insts.insert(0, r0)

def insert_fn_mark(f: IrFn, line: int) -> None:
    r0: Rec = Rec()
    r0.op = "call.rt"
    r0.text = vs(f.fn_mark) + " = call.rt pa_rc_mark()"
    r0.dst = f.fn_mark
    r0.typ = IR_INT
    r0.line = line
    f.blocks[0].insts.insert(0, r0)


def compile_method(m: IrMod, ci: Cls, j: int, fi: int) -> None:
    # 方法体：self 是第一个形参（类型=类名，借用），其余与顶层函数同口径。
    n: Node = ci.method_defs[j]
    label: str = ci.name + "_" + ci.methods[j] + "_" + str(fi)
    f: IrFn = IrFn(fi, label, ci.method_rets[j])
    m.funcs.append(f)
    fn_new_block(f, "entry")
    fn_switch(f, 0)
    entry_line: int = m.cur_line
    pn: list[str] = ci.method_pnames[j]
    pt: list[str] = ci.method_ptys[j]
    env: Env = Env()
    i: int = 0
    while i < len(pn):
        s: int = fn_slot_new(f, pt[i])
        f.slot_names[s] = pn[i]
        f.params.append(s)
        f.param_ty.append(pt[i])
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
    allnames: list[str] = []
    i = 0
    while i < len(pn):
        allnames.append(pn[i])
        i += 1
    i = 0
    while i < len(hn):
        j2: int = 0
        found: int = 0
        while j2 < len(allnames):
            if allnames[j2] == hn[i]:
                found = 1
            j2 += 1
        if found == 0:
            allnames.append(hn[i])
        i += 1
    order: list[str] = um_order(allnames)
    i = 0
    while i < len(order):
        nm2: str = order[i]
        is_param: int = 0
        j3: int = 0
        while j3 < len(pn):
            if pn[j3] == nm2:
                is_param = 1
            j3 += 1
        if is_param == 0:
            ty2: str = env.get(nm2)
            s2: int = fn_slot_new(f, ty2)
            f.slot_names[s2] = nm2
        i += 1
    f.fn_mark = fn_alloc(f)
    f.param_stored = param_stored_list(pn, pt, body)
    emit_param_prolog(m, f)
    gen_stmts(m, f, env, body)
    if not fn_term(f):
        if f.rc_pushes > 0 and f.fn_mark >= 0:
            rc_cleanup(m, f, f.fn_mark)
            f.fn_mark_used = 1
        release_heap_slots(m, f)
        e_return(m, f, -1)
    if f.fn_mark_used == 1:
        insert_fn_mark(f, entry_line)


def compile_ctor(m: IrMod, fmain: IrFn, ci: Cls) -> None:
    # __pa_new_<C>：obj.new → 字段默认值（子集无）→ vcall __init__ → 返回实例。
    fidx: int = len(m.funcs)
    fty: str = ty_func(ci.init_ptys, IR_NONE)
    f: IrFn = IrFn(fidx, "__pa_new_" + ci.name + "_" + str(fidx), ci.name)
    m.funcs.append(f)
    fn_new_block(f, "entry")
    fn_switch(f, 0)
    entry_line: int = m.cur_line
    i: int = 0
    while i < len(ci.init_pnames):
        s: int = fn_slot_new(f, ci.init_ptys[i])
        f.slot_names[s] = ci.init_pnames[i]
        f.params.append(s)
        f.param_ty.append(ci.init_ptys[i])
        i += 1
    f.fn_mark = fn_alloc(f)
    # ctor 的形参只用于 obj.new/vcall，从不写槽 → 全按只读形参（空洞）。
    emit_param_prolog(m, f)
    obj: int = e_obj_new(m, f, ci)
    args: list[int] = [obj]
    i = 0
    while i < len(f.params):
        args.append(e_load_slot(m, f, f.params[i], f.param_ty[i]))
        i += 1
    mi: int = cls_method_find(ci, "__init__")
    if mi >= 0 and ci.init_slot >= 0:
        e_vcall(m, f, ci.init_slot, ci.method_rets[mi], args)
    rc_temp_take(m, f, obj)
    if f.rc_pushes > 0 and f.fn_mark >= 0:
        rc_cleanup(m, f, f.fn_mark)
        f.fn_mark_used = 1
    release_heap_slots(m, f)
    e_return(m, f, obj)
    if f.fn_mark_used == 1:
        insert_fn_mark(f, entry_line)
    ci.ctor_fidx = fidx
    # 隐藏全局：__new 包装函数值 + 类对象槽（顺序：先 __new 后 __class）。
    ngi: int = gadd(m, "__pyadamas$new$" + ci.name, fty)
    fv: int = e_func_addr(m, fmain, fidx, fty)
    store_global(m, fmain, ngi, fv)
    gadd(m, "__pyadamas$class$" + ci.name, "type[" + ci.name + "]")


def gen_classdef(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    nm: str = head_args(n.head)
    ci0: int = cls_find(nm)
    if ci0 < 0:
        unsup("class not prescanned: " + nm)
    ci: Cls = CLASSES[ci0]
    if ci.ctor_fidx >= 0:
        unsup("duplicate class definition: " + nm)
    # 1) 方法体（声明序编译；vtable 槽在编译时填充 → 决定后续 devirt 形态）。
    j: int = 0
    while j < len(ci.methods):
        fi: int = len(m.funcs)
        compile_method(m, ci, j, fi)
        ci.method_fidx[j] = fi
        ci.vtable[ci.method_slots[j]] = fi
        if ci.methods[j] == "__init__":
            ci.init_fidx = fi
            ci.init_slot = ci.method_slots[j]
        j += 1
    # 2) ctor 包装（同时把 __new 函数值写进主函数当前帧）。
    compile_ctor(m, f, ci)
    # 3) 类对象注册（stage0 lower_classdef 尾段）。
    fty: str = ty_func(ci.init_ptys, IR_NONE)
    ngi: int = gfind(m, "__pyadamas$new$" + ci.name)
    if ngi < 0:
        unsup("ctor global missing: " + ci.name)
    ctor: int = e_load_global(m, f, ngi, fty)
    vtable: int = fn_def(m, f, IR_INT, "class.addr c" + str(ci.cid))
    cidv: int = e_const_int(m, f, ci.cid)
    namev: int = e_const_str(m, f, intern_str(m, ci.qual))
    cty: str = "type[" + ci.name + "]"
    obj: int = e_call_rt(m, f, "pa_class_new", cty, [cidv, ctor, vtable, namev])
    rc_temp_push_borrowed(m, f, obj)
    gci: int = gfind(m, "__pyadamas$class$" + ci.name)
    if gci < 0:
        unsup("class global missing: " + ci.name)
    store_global(m, f, gci, obj)


# ── 模块级全局扫描（复刻 lower hoist_globals / scan_globals）──────────────
def scan_add_name(tg: Node, out: list[str]) -> None:
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        return
    nm: str = head_args(tg.head)
    i: int = 0
    while i < len(out):
        if out[i] == nm:
            return
        i += 1
    out.append(nm)


def scan_globals(stmts: list[Node], out: list[str]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign":
                j: int = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        scan_add_name(st.groups[j].kids[0], out)
                    j += 1
            elif h == "AnnAssign" or h[0:10] == "AugAssign(":
                scan_add_name(grp(st, "target:")[0], out)
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:":
                    scan_globals(st.groups[j].kids, out)
                j += 1
        elif k == "WHILE":
            scan_globals(grp(st, "body:"), out)
            og: list[Node] = maybe_grp(st, "orelse:")
            if len(og) > 0:
                scan_globals(og, out)
        elif k == "FOR":
            scan_add_name(grp(st, "target:")[0], out)
            scan_globals(grp(st, "body:"), out)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if len(og2) > 0:
                scan_globals(og2, out)
        elif k == "FUNCDEF":
            nm: str = head_args(st.head)
            j2: int = 0
            while j2 < len(out):
                if out[j2] == nm:
                    break
                j2 += 1
            if j2 >= len(out):
                out.append(nm)
        elif k == "CLASSDEF":
            nmc: str = head_args(st.head)
            jc: int = 0
            foundc: int = 0
            while jc < len(out):
                if out[jc] == nmc:
                    foundc = 1
                jc += 1
            if foundc == 0:
                out.append(nmc)
        elif k == "LEAF" and st.head[0:7] == "Import ":
            # `import sys` 只是名字声明：不产生全局名（stage0 IR 的 globals
            # 表也只有 __name__/__file__/用户全局）。其它模块 fail-closed。
            # R41 L5：import time 同样只是名字声明，不产生全局名。
            if st.head != "Import sys" and st.head != "Import time":
                unsup("import " + st.head[7:])
        elif k == "LEAF" and st.head[0:11] == "ImportFrom(":
            unsup("from-import")
        i += 1


def find_module_ann(stmts: list[Node], name: str) -> Node:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "LABELED" and st.head == "AnnAssign":
            tg: Node = grp(st, "target:")[0]
            if tg.kind == "LEAF" and tg.head == "Name(" + name + ")":
                return grp(st, "annotation:")[0]
        i += 1
    return Node()


def infer_module_globals(m: IrMod, stmts: list[Node], env: Env) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "AnnAssign":
                tg: Node = grp(st, "target:")[0]
                if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
                    nm: str = head_args(tg.head)
                    ty: str = ann_ty(grp(st, "annotation:")[0])
                    gi: int = gfind(m, nm)
                    if gi >= 0 and m.globals_t[gi] == "":
                        m.globals_t[gi] = ty
                        env.set(nm, ty)
            elif h == "Assign":
                vals: list[Node] = grp(st, "value:")
                vty: str = expr_type(m, env, vals[0])
                j: int = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        tg2: Node = st.groups[j].kids[0]
                        if tg2.kind == "LEAF" and tg2.head[0:5] == "Name(":
                            nm2: str = head_args(tg2.head)
                            gi2: int = gfind(m, nm2)
                            if gi2 >= 0 and m.globals_t[gi2] == "":
                                m.globals_t[gi2] = vty
                                env.set(nm2, vty)
                            elif gi2 >= 0:
                                jt2: str = infer_join(m.globals_t[gi2], vty)
                                m.globals_t[gi2] = jt2
                                env.set(nm2, jt2)
                    j += 1
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:":
                    infer_module_globals(m, st.groups[j].kids, env)
                j += 1
        elif k == "WHILE":
            infer_module_globals(m, grp(st, "body:"), env)
        elif k == "FOR":
            tgf: Node = grp(st, "target:")[0]
            if tgf.kind != "LEAF" or tgf.head[0:5] != "Name(":
                unsup("non-name for target")
            nmf: str = head_args(tgf.head)
            gif: int = gfind(m, nmf)
            ftyf: str = IR_INT
            itf: Node = grp(st, "iter:")[0]
            is_rngf: int = 0
            if itf.kind == "CALL":
                rfkg: list[Node] = grp(itf, "func:")
                if len(rfkg) == 1 and rfkg[0].kind == "LEAF" and rfkg[0].head == "Name(range)":
                    is_rngf = 1
            if is_rngf == 0:
                ityf: str = expr_type(m, env, itf)
                if ityf == "list[float]":
                    ftyf = IR_FLOAT
                elif ityf != "list[int]" and ityf != "list[bool]" and ityf != "list[str]":
                    unsup("for iterable type " + ityf)
            if gif >= 0 and m.globals_t[gif] == "":
                m.globals_t[gif] = ftyf
                env.set(nmf, ftyf)
            infer_module_globals(m, grp(st, "body:"), env)
        i += 1


def setup_globals(m: IrMod, body: list[Node]) -> Env:
    names: list[str] = []
    scan_globals(body, names)
    i: int = 0
    while i < len(names):
        nm: str = names[i]
        fi: int = fn_find(m, nm)
        if cls_find(nm) >= 0:
            m.globals_n.append(nm)
            m.globals_t.append(nm)
        elif fi > 0:
            m.globals_n.append(nm)
            m.globals_t.append(ty_func(m.fn_params[fi - 1], m.fn_rets[fi - 1]))
        else:
            m.globals_n.append(nm)
            m.globals_t.append("")
        i += 1
    env: Env = Env()
    i = 0
    while i < len(names):
        gi: int = gfind(m, names[i])
        if m.globals_t[gi] != "":
            env.set(names[i], m.globals_t[gi])
        i += 1
    infer_module_globals(m, body, env)
    i = 0
    while i < len(names):
        gi = gfind(m, names[i])
        if m.globals_t[gi] == "":
            unsup("cannot infer type of global " + names[i])
        i += 1
    return env


# ── dump ───────────────────────────────────────────────────────────
def quote_ir(s: str) -> str:
    out: str = chr(34)
    i: int = 0
    while i < len(s):
        c: str = s[i]
        if c == chr(34):
            out += "\\" + chr(34)
        elif c == "\\":
            out += "\\\\"
        elif c == chr(10):
            out += "\\n"
        elif c == chr(9):
            out += "\\t"
        else:
            out += c
        i += 1
    return out + chr(34)


def dump_ir(m: IrMod) -> str:
    lines: list[str] = []
    lines.append("; globals: " + str(len(m.globals_n)))
    i: int = 0
    while i < len(m.globals_n):
        lines.append("global g" + str(i) + " " + m.globals_n[i] + " : " + m.globals_t[i])
        i += 1
    i = 0
    while i < len(m.strings):
        lines.append("string #" + str(i) + " = " + quote_ir(m.strings[i]) + " (pub " +
                     str(len(m.strings[i])) + ")")
        i += 1
    i = 0
    while i < len(CLASSES):
        cl: Cls = CLASSES[i]
        vl: str = ""
        j: int = 0
        while j < len(cl.vtable):
            vl += " f" + str(cl.vtable[j])
            j += 1
        lines.append("class c" + str(i) + " " + cl.name + " (" + str(len(cl.fields)) +
                     " fields, vtable:" + vl + ")")
        i += 1
    lines.append("")
    fi: int = 0
    while fi < len(m.funcs):
        f: IrFn = m.funcs[fi]
        ptxt: str = ""
        i = 0
        while i < len(f.params):
            if i > 0:
                ptxt += ", "
            ptxt += "s" + str(f.params[i]) + ":" + f.param_ty[i]
            i += 1
        lines.append("func f" + str(fi) + " " + f.label + "(" + ptxt + ") -> " + f.ret + " {")
        stxt: str = "  slots:"
        i = 0
        while i < len(f.slot_ty):
            stxt += " s" + str(i) + "=" + f.slot_ty[i]
            i += 1
        lines.append(stxt)
        bi: int = 0
        while bi < len(f.blocks):
            b: BBlk = f.blocks[bi]
            lines.append("bb" + str(bi) + " (" + b.name + "):")
            ii: int = 0
            while ii < len(b.insts):
                r: Rec = b.insts[ii]
                line: str = "  " + r.text
                note: str = ""
                if r.dst >= 0 and r.typ != "":
                    note = r.typ
                if r.line > 0:
                    if note != "":
                        note += " @" + str(r.line)
                    else:
                        note = "@" + str(r.line)
                if note != "":
                    line += "  ; " + note
                lines.append(line)
                ii += 1
            bi += 1
        lines.append("}")
        lines.append("")
        fi += 1
    return chr(10).join(lines) + chr(10)


# ── 入口 ───────────────────────────────────────────────────────────
def lower_module_ir(mod: Node, srcpath: str) -> str:
    if mod.kind != "SEQ" or mod.head != "Module":
        unsup("module AST shape")
    m: IrMod = IrMod(srcpath)
    body: list[Node] = mod.kids
    cls_clear()
    prescan_classes(body)
    precompute_funcs(m, body)
    env: Env = setup_globals(m, body)
    f0: IrFn = IrFn(0, "__pa_main", IR_INT)
    m.funcs.append(f0)
    fn_new_block(f0, "entry")
    fn_switch(f0, 0)
    f0.fn_mark = fn_alloc(f0)  # fn_mark（入口水位 mark 的 vreg %0）
    gi_name: int = gadd(m, "__name__", IR_STR)
    store_global(m, f0, gi_name, e_const_str(m, f0, intern_str(m, "__main__")))
    gi_file: int = gadd(m, "__file__", IR_STR)
    store_global(m, f0, gi_file, e_const_str(m, f0, intern_str(m, srcpath)))
    gen_stmts(m, f0, env, body)
    if not fn_term(f0):
        retv: int = e_const_int(m, f0, 0)
        if f0.rc_pushes > 0 and f0.fn_mark >= 0:
            rc_cleanup(m, f0, f0.fn_mark)
            f0.fn_mark_used = 1
        e_call_rt_void(m, f0, "pa_vt_shutdown", [])
        release_globals(m, f0)
        e_call_rt_void(m, f0, "pa_gc_shutdown", [])
        e_call_rt_void(m, f0, "pa_rc_shutdown", [])
        e_return(m, f0, retv)
    if f0.fn_mark_used == 1:
        # __pa_main 的入口 mark 行号为 0（IR dump 里 `; int` 不带 @N）。
        r1: Rec = Rec()
        r1.op = "call.rt"
        r1.text = vs(f0.fn_mark) + " = call.rt pa_rc_mark()"
        r1.dst = f0.fn_mark
        r1.typ = IR_INT
        r1.line = 0
        f0.blocks[0].insts.insert(0, r1)
    # R39 G10：big 字面量池（IR dump 不含）供 asm canonical 路径取用。
    while len(BIG_POOL) > 0:
        BIG_POOL.pop()
    i = 0
    while i < len(m.bigs):
        BIG_POOL.append(m.bigs[i])
        i += 1
    return dump_ir(m)


def lower_source_text(src: str, srcpath: str) -> str:
    mod: Node = parse_source(src)
    return lower_module_ir(mod, srcpath)


def lower_file_ir(path: str) -> str:
    return lower_source_text(read_source(path), path)
