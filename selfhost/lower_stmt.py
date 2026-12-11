# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_stmt.py —— selfhost/lower_stmt.py 第 1/2 段（原行 1-1057，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_stmt.py → lower_mod.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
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
            if ty_is_cls(ity2) == 1 or pymodcls_is_ty(ity2) == 1:
                # R50：类实例迭代的循环变量类型（与 infer_module_globals 同口径：
                # __iter__ 原始返回注解为 list[T] 时元素是 T，其余 unknown）。
                fty2 = "unknown"
                # 函数内局部变量走 typecheck 流敏感窄化：__iter__ 返回 self（或
                # 含 __next__ 的类）且 __next__ 返回类型已建模时，循环变量就是该
                # 元素类型；__iter__ 注解为 list[T] 时元素是 T；其余 unknown。
                if iter_m_total(ity2, "__iter__", 0) == 1:
                    rit2: str = iter_m_ret(ity2, "__iter__")
                    if ty_is_list_ty(rit2) == 1:
                        eit2: str = container_elem_ty(rit2)
                        if eit2 != "":
                            fty2 = eit2
                    elif (ty_is_cls(rit2) == 1 or pymodcls_is_ty(rit2) == 1) and iter_m_total(rit2, "__next__", 0) == 1:
                        fty2 = iter_m_ret(rit2, "__next__")
                env.set(head_args(tg2.head), fty2)
                infer_stmts(m, env, grp(st, "body:"))
                og2b: list[Node] = maybe_grp(st, "orelse:")
                if len(og2b) > 0:
                    infer_stmts(m, env, og2b)
                return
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
    elif k == "WITH":
        # R50：with ... as x 的 x 类型 = __enter__ 返回类型（文件对象是 file）；
        # 先推断 as 目标（stage0 typecheck 的 hoist 顺序：as 名在 body 之前），
        # 再走 with.body。
        if len(st.labels) != 0 and len(st.labels) != len(st.kids):
            unsup("with: mixed/tuple as targets")
        gi = 0
        while gi < len(st.kids):
            tgl: str = with_item_target(st, gi)
            if tgl != "":
                et_w: str = with_enter_ret_ty(m, env, st.kids[gi])
                if env.find(tgl) < 0:
                    env.set(tgl, et_w)
            gi += 1
        infer_stmts(m, env, grp(st, ""))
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
            unsup("subscript base type (assignment)")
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
            # R48：模块类实例的注解字段写入（field.set + retain/dec 口径）。
            pci: int = pymodcls_by_ty(bt)
            if pci >= 0:
                pymodcls_field_set(m, f, env, tg, v, vty, pci, attr)
                return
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
    if m.globals_t[gi] == "unknown":
        # R50：unknown 全局按源类型决定 retain 口径（stage0 store_global）。
        store_global_src(m, f, gi, v, vty)
    else:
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


def del_target_name(m: IrMod, f: IrFn, nm: str) -> None:
    # stage0 delete_target(Name)：先 load 旧值 → store 0 → 堆类型 rc_dec 旧值。
    s: int = fn_slot_find(f, nm)
    if s >= 0:
        ty: str = f.slot_ty[s]
        old: int = e_load_slot(m, f, s, ty)
        z0: int = e_const_int(m, f, 0)
        e_store_slot(m, f, s, z0)
        if is_heap(ty) == True:
            rc_dec(m, f, old)
        return
    gi: int = gfind(m, nm)
    if gi < 0:
        unsup("del of unknown name " + nm)
    gty: str = m.globals_t[gi]
    oldg: int = e_load_global(m, f, gi, gty)
    zg: int = e_const_int(m, f, 0)
    e_store_global_raw(m, f, gi, zg)
    if is_heap(gty) == True:
        rc_dec(m, f, oldg)


def gen_delete(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # del 目标：只建模名字（全局/局部槽）；下标/属性删除仍 fail-closed。
    i: int = 0
    while i < len(n.kids):
        tg: Node = n.kids[i]
        if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
            del_target_name(m, f, head_args(tg.head))
        elif tg.kind == "SEQ" and (tg.head == "Tuple" or tg.head == "List"):
            j: int = 0
            while j < len(tg.kids):
                kt: Node = tg.kids[j]
                if kt.kind == "LEAF" and kt.head[0:5] == "Name(":
                    del_target_name(m, f, head_args(kt.head))
                else:
                    unsup("del target")
                j += 1
        else:
            unsup("del target")
        i += 1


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
    # R49 P0：while i < N: xs.append(v); i += 1 的批量填充惯用法（stage0
    # lower_append_fill_idiom 同口径）。匹配失败无副作用，退回通用 while 降级。
    if lower_append_fill_idiom(m, f, env, n) == 1:
        return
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
        unsup("non-name for target")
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
        if ty_is_cls(ity) == 1 or pymodcls_is_ty(ity) == 1:
            # R50：用户类/模块类的经典迭代器协议（stage0 lower_for_seq 的
            # TyKind::Class 分支）：先调 __iter__，返回含 __next__ 的类实例时
            # 每轮在 handler 保护区里调 __next__（老 setjmp 路径）。
            gen_for_iter_proto(m, f, env, n, tg, iter_n, ity)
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
    # 循环水位 mark（stage0 lower_for）：body 入口 + incr/orelse/end 各一次
    # cleanup；循环净 push 为 0 时整条脚手架删除（只留 vreg 空洞）。R48 P0：
    # 循环体里产生临时堆值（try/except、str 转换等）时 stage0 保留水位，
    # 此前 pa 恒删 → IR 不逐字节。
    pushes_before_loop: int = f.rc_pushes
    loop_mark: list[int] = rc_mark_emit(m, f)
    e_jump(m, f, cond)
    fn_switch(f, cond)
    cv: int = e_load_slot(m, f, ctr, IR_INT)
    cmp_kind: str = "lt"
    if neg == 1:
        cmp_kind = "gt"
    cc: int = e_cmp(m, f, cmp_kind, cv, stop)
    e_branch(m, f, cc, body, orelse)
    fn_switch(f, body)
    rc_cleanup(m, f, loop_mark[0])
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
    rc_cleanup(m, f, loop_mark[0])
    iv2: int = e_load_slot(m, f, ctr, IR_INT)
    step_v: int = e_const_int(m, f, step)
    iv3: int = e_bin(m, f, "add", iv2, step_v)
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


# ── R50：用户类/模块类经典迭代器协议（stage0 gen_for.cpp lower_for_iter_class）──
def cls_ret_scan(stmts: list[Node], self_nm: str) -> int:
    # -1 = 出现非 self 的 return（不可推断）；0 = 没有任何 return；1 = 全部 return self。
    res: int = 0
    i: int = 0
    while i < len(stmts):
        sn: Node = stmts[i]
        k: str = sn.kind
        r2: int = 0
        if k == "BIN" and sn.head == "Return":
            if len(sn.kids) != 1:
                return -1
            e0: Node = sn.kids[0]
            if e0.kind != "LEAF" or e0.head != "Name(" + self_nm + ")":
                return -1
            res = 1
        elif k == "IF":
            j: int = 0
            while j < len(sn.groups):
                if sn.groups[j].label != "branch(test):":
                    r2 = cls_ret_scan(sn.groups[j].kids, self_nm)
                    if r2 < 0:
                        return -1
                    if r2 == 1:
                        res = 1
                j += 1
        elif k == "WHILE" or k == "FOR":
            r2 = cls_ret_scan(maybe_grp(sn, "body:"), self_nm)
            if r2 < 0:
                return -1
            if r2 == 1:
                res = 1
            r2 = cls_ret_scan(maybe_grp(sn, "orelse:"), self_nm)
            if r2 < 0:
                return -1
            if r2 == 1:
                res = 1
        elif k == "TRY":
            r2 = cls_ret_scan(grp(sn, "body:"), self_nm)
            if r2 < 0:
                return -1
            if r2 == 1:
                res = 1
            j = 0
            while j < len(sn.groups):
                labw: str = sn.groups[j].label
                if labw[0:7] == "except " or labw == "finally:":
                    r2 = cls_ret_scan(sn.groups[j].kids, self_nm)
                    if r2 < 0:
                        return -1
                    if r2 == 1:
                        res = 1
                j += 1
            r2 = cls_ret_scan(sn.elsebody, self_nm)
            if r2 < 0:
                return -1
            if r2 == 1:
                res = 1
        elif k == "WITH":
            r2 = cls_ret_scan(maybe_grp(sn, "body:"), self_nm)
            if r2 < 0:
                return -1
            if r2 == 1:
                res = 1
        i += 1
    return res


def cls_method_ret_inferred(ci: Cls, mi: int) -> str:
    # 未注解方法的返回类型推断（stage0 typecheck join(rets) 的最小子集）：
    # 只认「方法体所有 return 都是 self」→ 类自身；其余 fail-closed（返回 ""）。
    ret: str = ci.method_rets[mi]
    # 用户类方法的无注解返回在 ret_ty 里是 None（不是 ""）：先按 None 走推断；
    # 真返回 None 的方法扫描不到 self return，原样返回 None。
    if ret != "" and ret != IR_NONE:
        return ret
    self_nm: str = "self"
    if len(ci.method_pnames[mi]) > 0:
        self_nm = ci.method_pnames[mi][0]
    if cls_ret_scan(grp(ci.method_defs[mi], "body:"), self_nm) == 1:
        return ci.name
    return ret


def iter_m_nparams(ity: str, name: str) -> int:
    # 方法除 self 外的显式形参数（未建模返回 -1）。
    if ty_is_cls(ity) == 1:
        ci: int = cls_find(ity)
        mi: int = cls_method_find(CLASSES[ci], name)
        if mi < 0:
            return -1
        return len(CLASSES[ci].method_ptys[mi]) - 1
    pci: int = pymodcls_by_ty(ity)
    if pci < 0:
        return -1
    row: int = pymodcls_method_row(pci, name)
    if row < 0:
        return -1
    return len(PM_M_PTYS[row])


def iter_m_total(ity: str, name: str, nparams: int) -> int:
    # 方法可当迭代器协议用（stage0 dunder_call / lower_for_iter_class 判据）：
    # 普通方法、槽可用、返回类型已建模、除 self 外无位置形参。
    if ty_is_cls(ity) == 1:
        ci: int = cls_find(ity)
        if ci < 0:
            return 0
        mi: int = cls_method_find(CLASSES[ci], name)
        if mi < 0:
            return 0
        if len(CLASSES[ci].method_ptys[mi]) != nparams + 1:
            return 0
        if cls_method_ret_inferred(CLASSES[ci], mi) == "":
            return 0
        return 1
    pci: int = pymodcls_by_ty(ity)
    if pci < 0:
        return 0
    row: int = pymodcls_method_row(pci, name)
    if row < 0:
        return 0
    if PM_M_KIND[row] != 0:
        return 0
    if len(PM_M_PTYS[row]) != nparams:
        return 0
    if PM_M_RET[row] == "":
        return 0
    return 1


def iter_m_ret(ity: str, name: str) -> str:
    if ty_is_cls(ity) == 1:
        ci: int = cls_find(ity)
        mi: int = cls_method_find(CLASSES[ci], name)
        return cls_method_ret_inferred(CLASSES[ci], mi)
    pci: int = pymodcls_by_ty(ity)
    row: int = pymodcls_method_row(pci, name)
    return PM_M_RET[row]


def iter_ann_ret(ity: str, name: str) -> str:
    # __iter__ 的**原始注解**返回类型（hoist 全局推断口径；不做推断）。
    if ty_is_cls(ity) == 1:
        ci: int = cls_find(ity)
        mi: int = cls_method_find(CLASSES[ci], name)
        return CLASSES[ci].method_rets[mi]
    pci: int = pymodcls_by_ty(ity)
    row: int = pymodcls_method_row(pci, name)
    return PM_M_RET_ANN[row]


def iter_m_slot(ity: str, name: str) -> int:
    if ty_is_cls(ity) == 1:
        ci: int = cls_find(ity)
        mi: int = cls_method_find(CLASSES[ci], name)
        return CLASSES[ci].method_slots[mi]
    pci: int = pymodcls_by_ty(ity)
    row: int = pymodcls_method_row(pci, name)
    return PM_M_SLOT[row]


def for_target_ty(m: IrMod, f: IrFn, env: Env, tg: Node) -> str:
    # 循环目标的声明类型（stage0 tc_.type_of(f.target)；unknown 表示无标注）。
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        return ""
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


def iter_m_param_ty(ity: str, name: str, pos: int) -> str:
    # 方法第 pos 个显式形参（不含 self）的静态类型；未注解/未建模返回 ""。
    if ty_is_cls(ity) == 1:
        ci: int = cls_find(ity)
        mi: int = cls_method_find(CLASSES[ci], name)
        if mi < 0:
            return ""
        if pos + 1 >= len(CLASSES[ci].method_ptys[mi]):
            return ""
        return CLASSES[ci].method_ptys[mi][pos + 1]
    pci: int = pymodcls_by_ty(ity)
    if pci < 0:
        return ""
    row: int = pymodcls_method_row(pci, name)
    if row < 0:
        return ""
    if pos >= len(PM_M_PTYS[row]):
        return ""
    return PM_M_PTYS[row][pos]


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
    if len(og) > 0:
        orelse = fn_new_block(f, "for.iter.else")
    hs_slot: int = fn_slot_new(f, IR_INT)
    e_jump(m, f, next_try)
    fn_switch(f, next_try)
    h: int = e_call_rt(m, f, "pa_handler_push", IR_INT, [])
    e_store_slot(m, f, hs_slot, h)
    sj: int = e_setjmp_handler(m, f, hs_slot)
    e_branch(m, f, sj, land, fetch)
    fn_switch(f, fetch)
    slot: int = iter_m_slot(it_ty, "__next__")
    ev: int = e_vcall(m, f, slot, et, [it])
    e_call_rt_void(m, f, "pa_handler_leave", [e_load_slot(m, f, hs_slot, IR_INT)])
    if is_heap(et) == 1:
        # stage0 push_temp（不是 def_heap）：进临时栈但不进 fresh —— 随后
        # store_global 的 move_fresh 不命中，走 retain（rc_inc）。
        rc_temp_push_borrowed(m, f, ev)
    gen_assign_to(m, f, env, tg, ev, et)
    if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
        # 局部循环变量按元素类型流敏感窄化；全局保持声明的静态类型（stage0
        # 的全局类型不随循环变量回写：print(全局) 按 unknown 走 pa_print_any）。
        nmt: str = head_args(tg.head)
        if fn_slot_find(f, nmt) >= 0:
            env.set(nmt, et)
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
    if len(og) > 0:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)


def gen_for_iter_proto(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node,
                       iter_n: Node, ity: str) -> None:
    # stage0 lower_for_seq 的 TyKind::Class 分支：序列求值 + 循环期持有引用 →
    # 调 __iter__（heap 返回进临时栈）→ 返回类型含 __next__ 时走经典协议。
    if iter_m_total(ity, "__iter__", 0) == 0:
        unsup("for iterable type " + ity + " (no usable __iter__)")
    m.cur_line = n.line
    seq: int = gen_expr(m, f, env, iter_n)
    if is_heap(ity) == 1 and fresh_take(f, seq) == 0:
        rc_inc(m, f, seq)
        e_call_rt_void(m, f, "pa_rc_temp", [seq])
        f.rc_pushes += 1
    it_ty: str = iter_m_ret(ity, "__iter__")
    it: int = e_vcall(m, f, iter_m_slot(ity, "__iter__"), it_ty, [seq])
    if is_heap(it_ty) == 1:
        rc_temp_push(m, f, it)
    if ty_is_cls(it_ty) == 1 or pymodcls_is_ty(it_ty) == 1:
        if iter_m_total(it_ty, "__next__", 0) == 1:
            et: str = iter_m_ret(it_ty, "__next__")
            tt: str = for_target_ty(m, f, env, tg)
            if tt != "" and tt != "unknown":
                et = tt
            gen_for_iter_class(m, f, env, n, tg, it, it_ty, et)
            return
    # 其余 __iter__ 返回类型（list/str/dict/generator/unknown）的续接路径本轮
    # 未建模：fail-closed，绝不发错 IR。

    unsup("cannot iterate over " + ity + ": __iter__ result not modeled")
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
    # R50 With：四个附属数组与 ck_kind 等长（非 with 项填占位值）。
    f.ck_mgr.append(-1)
    f.ck_exit.append(-1)
    f.ck_ret.append("")
    f.ck_nargs.append(0)


def clean_pop(f: IrFn) -> None:
    f.ck_kind.pop()
    f.ck_slot.pop()
    f.ck_body.pop()
    f.ck_mgr.pop()
    f.ck_exit.pop()
    f.ck_ret.pop()
    f.ck_nargs.pop()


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
        elif k == "handler":
            # stage0 emit_cleanup_exits 的 Handler 项：早退（return/break/continue
            # 穿出老 setjmp 保护区）先 HandlerDiscard（不 leave，异常路径由 land
            # 块的 HandlerLeave 负责）。
            e_call_rt_void(m, f, "pa_handler_discard",
                           [e_load_slot(m, f, f.ck_slot[i], IR_INT)])
        elif k == "with":
            # stage0 emit_cleanup_exits 的 With 分支：先弹 handler 再调 __exit__
            #（__exit__ 自己抛的异常应交给外层，不能被本 with 再抓一次）。
            # FileClose 分支：弹 handler + pa_file_close。
            hs: int = f.ck_slot[i]
            e_call_rt_void(m, f, "pa_handler_discard", [e_load_slot(m, f, hs, IR_INT)])
            if f.ck_exit[i] < 0:
                with_emit_file_close(m, f, f.ck_mgr[i])
            else:
                with_emit_exit_call(m, f, f.ck_mgr[i], f.ck_exit[i], f.ck_ret[i],
                                    f.ck_nargs[i], 0)
        i -= 1


def exc_match_one(m: IrMod, f: IrFn, e: Node) -> int:
    # R48：模块扁平异常类（except queue.Empty）按异常名匹配（stage0 同口径）。
    en: str = pymodcls_exc_of_node(e)
    if en != "":
        s0: int = e_const_str(m, f, intern_str(m, en))
        return e_call_rt(m, f, "pa_exc_matches", IR_BOOL, [s0])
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


def gen_raise_exc_mod(m: IrMod, f: IrFn, env: Env, exc: Node, en: str) -> None:
    # stage0 exc_raise.cpp 的模块异常类分支：msg = 唯一位置实参（转 str），
    # 缺省 const.str ""；随后发 type 常量；最后 pa_[eh_]raise(type, msg)。
    msg: int = -1
    if exc.kind == "CALL":
        if has_group(exc, "keywords:") == 1:
            unsup("raise does not accept keyword arguments")
        args: list[Node] = maybe_grp(exc, "args:")
        if len(args) > 1:
            # R50：多位置实参（stage0 exc_raise.cpp 的 RaiseArgs 分支）：
            # 逐个 convert_to(str) 收集成 list[str]，最后 pa_raise_args(type, list)。
            gen_raise_args_multi(m, f, env, args, en)
            return
        if len(args) == 1:
            aty: str = expr_type(m, env, args[0])
            if aty != IR_STR:
                unsup("exception message type " + aty)
            msg = gen_expr(m, f, env, args[0])
    if msg < 0:
        msg = e_const_str(m, f, intern_str(m, ""))
    tv: int = e_const_str(m, f, intern_str(m, en))
    # 按名抛出（stage0 exc_raise.cpp 的 Raise 分支）：保护区里用 pa_eh_raise，
    # 否则 pa_raise —— 不是 ValueFrom 变体。
    nm_rt: str = "pa_raise"
    if f.zc_depth > 0:
        nm_rt = "pa_eh_raise"
    e_call_rt_void(m, f, nm_rt, [tv, msg])


def convert_to_str(m: IrMod, f: IrFn, v: int, from_ty: str) -> int:
    # stage0 Lowerer::convert_to 的 str 目标可见子集（多参 raise 的实参字符串化）。
    # 数值源走 convert 指令（asm 侧已复刻 str(int) 内联/浮点分支），异常值走
    # pa_exc_value_str，big 走 pa_big_str；新堆串进临时栈（str(int) 结果口径 =
    # def_heap：push_temp + fresh）。
    if from_ty == IR_STR:
        return v
    if from_ty == IR_EXC:
        r: int = e_call_rt(m, f, "pa_exc_value_str", IR_STR, [v])
        rc_temp_push_borrowed(m, f, r)
        return r
    if from_ty == "big":
        r2: int = e_call_rt(m, f, "pa_big_str", IR_STR, [v])
        rc_temp_push(m, f, r2)
        return r2
    if (from_ty == IR_INT or from_ty == IR_BOOL or from_ty == "u64" or
            from_ty == IR_FLOAT or from_ty == IR_NONE):
        r3: int = fn_def(m, f, IR_STR, "convert " + vs(v))
        rc_temp_push(m, f, r3)
        return r3
    unsup("exception argument type " + from_ty)
    return v


def gen_raise_args_multi(m: IrMod, f: IrFn, env: Env, args: list[Node], en: str) -> None:
    # stage0 exc_raise.cpp 多位置实参 raise 的逐句复刻：
    #   %l = call.rt pa_list_new(n, 1) ; rc_temp(%l)
    #   每个实参：求值 → convert_to(str) → retain_elem(kind=1) → pa_list_append(%l, s, 1)
    #   %t = const.str <异常名> ; call.rt pa_raise_args(%t, %l)
    n: int = len(args)
    avail: int = e_call_rt(m, f, "pa_list_new", "list[str]",
                          [e_const_int(m, f, n), e_const_int(m, f, 1)])
    rc_temp_push(m, f, avail)
    i: int = 0
    while i < n:
        aty: str = expr_type(m, env, args[i])
        av: int = gen_expr(m, f, env, args[i])
        sm: int = convert_to_str(m, f, av, aty)
        # stage0 retain_elem(kind=1)：堆值只补一份引用（**不**走 fresh take ——
        # 与 move_fresh 不同，convert 出的新串仍留在临时栈上）。
        rc_inc(m, f, sm)
        k1: int = e_const_int(m, f, 1)
        e_call_rt_void(m, f, "pa_list_append", [avail, sm, k1])
        i += 1
    tv: int = e_const_str(m, f, intern_str(m, en))
    e_call_rt_void(m, f, "pa_raise_args", [tv, avail])
