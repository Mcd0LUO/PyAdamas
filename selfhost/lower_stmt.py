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
            if tg.kind == "SEQ" and tg.head == "Tuple":
                infer_tuple_targets(m, env, tg, ty)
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
    if k == "LEAF" and (st.head[0:11] == "ImportFrom(" or st.head[0:7] == "Import "):
        inf_coll_bind(env, st)  # R60 B04：函数体内原生 import 绑定在推断期可见
        return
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
        it2: Node = grp(st, "iter:")[0]
        # R60 B13：for i, v in enumerate/zip(...) 的元组目标逐元素定型
        # （stage0 typecheck 的 tuple 目标口径；嵌套体照常递归推断）。
        if tg2.kind == "SEQ" and tg2.head == "Tuple" and len(tg2.kids) == 2:
            pty2: list[str] = for_pair_target_tys(m, env, it2, expr_type(m, env, it2))
            if len(pty2) != 2:
                unsup("for tuple target type")
            pj2: int = 0
            while pj2 < 2:
                ck20: Node = tg2.kids[pj2]
                if ck20.kind != "LEAF" or ck20.head[0:5] != "Name(":
                    unsup("non-name for target")
                env.set(head_args(ck20.head), pty2[pj2])
                pj2 += 1
            infer_stmts(m, env, grp(st, "body:"))
            og2x: list[Node] = maybe_grp(st, "orelse:")
            if len(og2x) > 0:
                infer_stmts(m, env, og2x)
            return
        if tg2.kind != "LEAF" or tg2.head[0:5] != "Name(":
            unsup("non-name for target")
        fty2: str = IR_INT
        is_rng2: int = 0
        if it2.kind == "CALL":
            rfk2: list[Node] = grp(it2, "func:")
            if len(rfk2) == 1 and rfk2[0].kind == "LEAF" and rfk2[0].head == "Name(range)":
                is_rng2 = 1
        if is_rng2 == 0:
            ity2: str = expr_type(m, env, it2)
            if ty_is_cls(ity2) == 1 or pymodcls_is_ty(ity2) == 1:
                # R50：类实例迭代循环变量类型（infer_module_globals 同口径：__iter__
                # 原始注解 list[T] 时元素 T，其余 unknown）；局部走流敏感窄化。
                fty2 = "unknown"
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
            # R38 heapval：循环变量类型 = 容器元素类型（list[类]/list[list]/…）；str 产单码点 str。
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
            elif ty_is_list_ty(ity2) == 1 and list_inner_ty(ity2) == "unknown":
                # R56 covunk：list[unknown] 迭代 → 循环变量 unknown。
                fty2 = "unknown"
            elif generator_elem_ty(ity2) != "":
                # R59 T-COV B08：生成器迭代的循环变量 = generator[Y] 的 Y。
                fty2 = generator_elem_ty(ity2)
            elif ity2 == "unknown":
                # R52 cover1：unknown 可迭代源（for m in <any>）→ 循环变量 unknown
                # （stage0 typecheck 对 pa_any_iter_list 的元素域就是 unknown）。
                fty2 = "unknown"
            elif ity2 == "collections.deque":
                fty2 = IR_INT  # R60 B04：deque 物化 list[int] 后迭代
            else:
                unsup("for iterable type " + ity2)
        env.set(head_args(tg2.head), fty2)
        infer_stmts(m, env, grp(st, "body:"))
        og2: list[Node] = maybe_grp(st, "orelse:")
        if len(og2) > 0:
            infer_stmts(m, env, og2)
    elif k == "FUNCDEF":
        # R56 T-COV-2：嵌套 def 的局部类型 = func(形参) -> 返回；槽在 hoist 里
        # R57 T-COV covinf：形参/返回取 precompute 表（缺注解已由推断回填）。
        env.set(head_args(st.head), nested_def_fty(m, st))
    elif k == "TRY":
        infer_stmts(m, env, grp(st, "body:"))
        gi: int = 0
        ec: int = 0
        while gi < len(st.groups):
            lab: str = st.groups[gi].label
            if lab[0:7] == "except ":
                # R57 R-COV：handler 绑定名在 infer 阶段也要有类型，否则
                # e.args/e.__cause__ 在 handler 赋值语句的 infer 里解析不到。
                hn: str = strip_sp_l(lab[7:len(lab) - 1])
                hty: Node = Node()
                if ec < len(st.exc_types):
                    hty = st.exc_types[ec]
                ec += 1
                if hn != "":
                    bty: str = exc_handler_bind_ty(hty)
                    vi_h: int = env.find(hn)
                    if vi_h >= 0:
                        saved_h: str = env.tys[vi_h]
                        env.set(hn, bty)
                        infer_stmts(m, env, st.groups[gi].kids)
                        env.set(hn, saved_h)
                    else:
                        env.set(hn, bty)
                        infer_stmts(m, env, st.groups[gi].kids)
                        vix: int = env.find(hn)
                        if vix >= 0:
                            env.names.pop(vix)
                            env.tys.pop(vix)
                else:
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
        # R60 cov-class：类名接收者的类属性写（`C.x = v`；类名不是可求值的值）。
        rcn: Node = tg.kids[0]
        if rcn.kind == "LEAF" and rcn.head[0:5] == "Name(":
            ccn: str = head_args(rcn.head)
            ccin: int = cls_find(ccn)
            if ccin >= 0:
                if cls_cattr_owner(CLASSES[ccin], attr) >= 0:
                    return cls_cattr_ty(CLASSES[ccin], attr)
                return ""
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
        if ty_is_cls(bt0) == 1 or pymodcls_is_ty(bt0) == 1:
            # R52 cover1：类实例下标写 → __setitem__ vcall（stage0
            # expr_assign_target.cpp 的 TyKind::Class 分支）。求值序：值（调用方
            # 已算）→ 基址 → 键；实参按形参类型 coerce。
            if iter_m_total(bt0, "__setitem__", 2) == 0:
                unsup("subscript base type (assignment) " + bt0)
            basec: int = gen_expr(m, f, env, tg.kids[0])
            ktc: str = expr_type(m, env, tg.kids[1])
            idxc: int = gen_expr(m, f, env, tg.kids[1])
            kpc: str = iter_m_param_ty(bt0, "__setitem__", 0)
            if kpc != "":
                idxc = coerce(m, f, idxc, ktc, kpc)
            vpc: str = iter_m_param_ty(bt0, "__setitem__", 1)
            if vpc != "":
                v = coerce(m, f, v, vty, vpc)
            rtc: str = iter_m_ret(bt0, "__setitem__")
            rvc: int = e_vcall(m, f, iter_m_slot(bt0, "__setitem__"), rtc,
                              [basec, idxc, v])
            push_call_ret(m, f, rvc, rtc)
            return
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
        # R60 cov-class：类名接收者的类属性写（stage0 class_attr_store 口径）。
        rc5: Node = tg.kids[0]
        if rc5.kind == "LEAF" and rc5.head[0:5] == "Name(":
            cn5: str = head_args(rc5.head)
            cci5: int = cls_find(cn5)
            if cci5 >= 0:
                cls_cattr_store(m, f, CLASSES[cci5], attr, v, vty)
                return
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
    if tg.kind == "SEQ" and tg.head == "Tuple":
        gen_tuple_unpack(m, f, env, tg, v, vty)
        return
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        unsup("assignment target")
    nm: str = head_args(tg.head)
    # R56 T-COV-2：cell/env 写（lower_closure.capture_assign）。
    if capture_assign(m, f, nm, v, vty) == 1:
        return
    s: int = fn_slot_find(f, nm)
    if s >= 0:
        ty2: str = f.slot_ty[s]
        v = coerce(m, f, v, vty, ty2)
        if ty2 == "unknown":
            # R52 cover1：stage0 store_slot 的 unknown 槽分支（impl_slots.cpp）：
            # 槽持有一份引用（fresh 堆值 take；unknown 源 rc_inc_unknown；堆源
            # rc_inc；标量源不 retain），覆盖旧值前按注册表释放。
            movedu: int = 0
            if fresh_take(f, v) == 1:
                rc_temp_take(m, f, v)
                f.rc_pushes -= 1
                movedu = 1
            if movedu == 0:
                if vty == "unknown" or vty == "":
                    rc_inc_unknown(m, f, v)
                elif is_heap(vty) == 1:
                    rc_inc(m, f, v)
            oldu2: int = e_load_slot(m, f, s, ty2)
            e_store_slot(m, f, s, v)
            rc_dec_unknown(m, f, oldu2)
            # stage0 slot_owned：只有「搬走/堆源/unknown 源」算槽持有引用。
            if movedu == 1 or vty == "unknown" or vty == "" or is_heap(vty) == 1:
                f.slot_owned[s] = 1
            return
        if is_heap(ty2):
            # 堆局部槽持有引用：fresh 值 take 转移，否则 retain；覆盖前 dec 旧值。
            if fresh_take(f, v) == 1:
                rc_temp_take(m, f, v)
                f.rc_pushes -= 1
            elif vty == "unknown" or vty == "":
                rc_inc_unknown(m, f, v)   # R59：stage0 retain_for_store 的 unknown 源分支
            else:
                rc_inc(m, f, v)
            if vty == "" or is_heap(vty) == 0:
                f.slot_unknown[s] = 1   # R59：stage0 store_slot 的 !ir_is_heap(src) 口径
            old2: int = e_load_slot(m, f, s, ty2)
            e_store_slot(m, f, s, v)
            # R57 R-COV：可选异常槽（Exception | None）按 stage0 的槽口径用
            # 注册表 dec（slot 可能存标量 0/None）。
            if ty2 == IR_EXC_OPT or f.slot_unknown[s] == 1:
                rc_dec_unknown(m, f, old2)
            else:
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
    if ty_is_list_ty(tty) == 1:
        # R56 covmod：list += / *= 是**原地**操作（stage0 stmt_assign.cpp：
        # ListExtend / ListInplaceRepeat），不产生新值、不再赋值。
        if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
            unsup("list augassign on non-name target")
        if op == "+=":
            if ty_is_list_ty(vty) == 0 and ty_is_tuple_ty(vty) == 0:
                unsup("list augassign rhs " + vty)
        elif op == "*=":
            if vty != IR_INT and vty != IR_BOOL:
                unsup("list augassign rhs " + vty)
        else:
            unsup("augassign on list: " + op)
        cur0: int = gen_expr(m, f, env, tg)
        rv0: int = gen_expr(m, f, env, val)
        if op == "+=":
            e_call_rt_void(m, f, "pa_list_extend", [cur0, rv0])
        else:
            rv0 = coerce(m, f, rv0, vty, IR_INT)
            e_call_rt_void(m, f, "pa_list_inplace_repeat", [cur0, rv0])
        return
    if tty == IR_STR:
        # R56 covmod：str += str / str *= int（stage0 stmt_assign.cpp 显式分派）。
        # 不可变，非原地；结果按「非 fresh」处理（rc_inc 后写回目标）。
        if op != "+=" and op != "*=":
            unsup("augassign on str: " + op)
        if tg.kind != "LEAF":
            unsup("str augassign on non-name target")
        nm: str = head_args(tg.head)
        if op == "+=":
            if vty != IR_STR:
                unsup("augassign str rhs " + vty)
        elif vty != IR_INT and vty != IR_BOOL:
            unsup("augassign str rhs " + vty)
        sl: int = fn_slot_find(f, nm)
        if sl >= 0:
            a1: int = gen_expr(m, f, env, tg)
            b1: int = gen_expr(m, f, env, val)
            if op == "*=":
                b1 = coerce(m, f, b1, vty, IR_INT)
                v1: int = e_call_rt(m, f, "pa_str_repeat", IR_STR, [a1, b1])
            else:
                v1 = e_call_rt(m, f, "pa_str_concat", IR_STR, [a1, b1])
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
        if op == "*=":
            b = coerce(m, f, b, vty, IR_INT)
            v0: int = e_call_rt(m, f, "pa_str_repeat", IR_STR, [a, b])
        else:
            v0 = e_call_rt(m, f, "pa_str_concat", IR_STR, [a, b])
        rc_inc(m, f, v0)
        old: int = e_load_global(m, f, gi, IR_STR)
        e_store_global_raw(m, f, gi, v0)
        rc_dec(m, f, old)
        return
    if tty == "bytes":
        # R56 covmod：bytes += bytes / bytes *= int（stage0 同 str 口径）。
        if op != "+=" and op != "*=":
            unsup("augassign on bytes: " + op)
        if tg.kind != "LEAF":
            unsup("bytes augassign on non-name target")
        nmb: str = head_args(tg.head)
        if op == "+=":
            if vty != "bytes":
                unsup("augassign bytes rhs " + vty)
        elif vty != IR_INT and vty != IR_BOOL:
            unsup("augassign bytes rhs " + vty)
        slb: int = fn_slot_find(f, nmb)
        if slb >= 0:
            ab: int = gen_expr(m, f, env, tg)
            bb: int = gen_expr(m, f, env, val)
            if op == "*=":
                bb = coerce(m, f, bb, vty, IR_INT)
                vb: int = e_call_rt(m, f, "pa_bytes_repeat", "bytes", [ab, bb])
            else:
                vb = e_call_rt(m, f, "pa_bytes_concat", "bytes", [ab, bb])
            rc_inc(m, f, vb)
            oldb: int = e_load_slot(m, f, slb, "bytes")
            e_store_slot(m, f, slb, vb)
            rc_dec(m, f, oldb)
            return
        gib: int = gfind(m, nmb)
        if gib < 0:
            unsup("augassign to unknown global " + nmb)
        ag: int = gen_expr(m, f, env, tg)
        bg: int = gen_expr(m, f, env, val)
        if op == "*=":
            bg = coerce(m, f, bg, vty, IR_INT)
            vg: int = e_call_rt(m, f, "pa_bytes_repeat", "bytes", [ag, bg])
        else:
            vg = e_call_rt(m, f, "pa_bytes_concat", "bytes", [ag, bg])
        rc_inc(m, f, vg)
        oldg: int = e_load_global(m, f, gib, "bytes")
        e_store_global_raw(m, f, gib, vg)
        rc_dec(m, f, oldg)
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

def narrow_opt_exc(m: IrMod, env: Env, cond: Node) -> list[str]:
    # R57 R-COV：x is None / x is not None 对可选异常变量（Exception | None）的
    # 窄化（stage0 typecheck 的流敏感窄化子集）：then/else 各给一个类型。
    # 返回 [name, ty_then, ty_else]；不适用返回空表。
    if cond.kind != "CMP" or len(cond.labels) != 1 or len(cond.kids) != 2:
        return []
    op: str = cond.labels[0]
    if op != "is" and op != "is not":
        return []
    a: Node = cond.kids[0]
    b: Node = cond.kids[1]
    nm: str = ""
    other: Node = Node()
    if a.kind == "LEAF" and a.head[0:5] == "Name(":
        nm = head_args(a.head)
        other = b
    elif b.kind == "LEAF" and b.head[0:5] == "Name(":
        nm = head_args(b.head)
        other = a
    else:
        return []
    if other.kind != "LEAF" or other.head[0:9] != "Constant(":
        return []
    if const_inner(other.head) != "None":
        return []
    vi: int = env.find(nm)
    if vi >= 0:
        if env.tys[vi] != IR_EXC_OPT:
            return []
    else:
        gi: int = gfind(m, nm)
        if gi < 0 or m.globals_t[gi] != IR_EXC_OPT:
            return []
    out: list[str] = []
    out.append(nm)
    if op == "is":
        out.append(IR_NONE)
        out.append(IR_EXC)
    else:
        out.append(IR_EXC)
        out.append(IR_NONE)
    return out

def narrow_push(env: Env, nm: str, ty: str) -> list[str]:
    # 进入窄化区间：返回 [was_local, saved_ty]（was_local=0 表示新增 env 项）。
    vi: int = env.find(nm)
    if vi >= 0:
        out: list[str] = ["1"]
        out.append(env.tys[vi])
        env.set(nm, ty)
        return out
    env.set(nm, ty)
    out2: list[str] = ["0", ""]
    return out2

def narrow_pop(env: Env, nm: str, st: list[str]) -> None:
    if st[0] == "1":
        env.set(nm, st[1])
        return
    vi: int = env.find(nm)
    if vi >= 0:
        env.names.pop(vi)
        env.tys.pop(vi)

def gen_if(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    end: int = fn_new_block(f, "if.end")
    i: int = 0
    # 上一分支条件的 else 侧窄化（elif 链/else 落在同一路径上）。
    pend_n: str = ""
    pend_t: str = ""
    while i < len(n.groups):
        g: Group = n.groups[i]
        if g.label == "branch(test):":
            if i + 1 >= len(n.groups):
                unsup("malformed if")
            # 分支条件按「分支自身」的行号发射：stage0 对 elif 展开成嵌套 If，
            # 自举 AST 每个分支的行号记在 branch_lines（第 i//2 个分支）。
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
            nv: list[str] = narrow_opt_exc(m, env, g.kids[0])
            then_n: str = ""
            then_t: str = ""
            next_n: str = ""
            next_t: str = ""
            if len(nv) == 3:
                then_n = nv[0]
                then_t = nv[1]
                next_n = nv[0]
                next_t = nv[2]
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
            sp_st: list[str] = []
            if pend_n != "":
                sp_st = narrow_push(env, pend_n, pend_t)
            st_st: list[str] = []
            if then_n != "":
                st_st = narrow_push(env, then_n, then_t)
            gen_stmts(m, f, env, n.groups[i + 1].kids)
            if then_n != "":
                narrow_pop(env, then_n, st_st)
            if pend_n != "":
                narrow_pop(env, pend_n, sp_st)
            if not fn_term(f):
                e_jump(m, f, end)
            fn_switch(f, next_b)
            pend_n = next_n
            pend_t = next_t
            i += 2
        elif g.label == "orelse:":
            sp_st2: list[str] = []
            if pend_n != "":
                sp_st2 = narrow_push(env, pend_n, pend_t)
            gen_stmts(m, f, env, g.kids)
            if pend_n != "":
                narrow_pop(env, pend_n, sp_st2)
            pend_n = ""
            pend_t = ""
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
    # R56 covmod：while i<N: dst.append(src[i]); i+=1 → pa_list_copy_range
    #（stage0 lower_copy_range_while_idiom；匹配失败退回通用 while）。
    if lower_copy_range_while_idiom(m, f, env, n) == 1:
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
    loop_mark: list[int] = coro_loop_mark_emit(m, f)
    e_jump(m, f, cond)
    fn_switch(f, cond)
    m.cur_line = n.line
    pushes_before_cond: int = f.rc_pushes
    c: int = gen_expr(m, f, env, grp(n, "cond:")[0])
    cty: str = expr_type(m, env, grp(n, "cond:")[0])
    c = truth_val(m, f, env, c, cty)
    e_branch(m, f, c, body, orelse)
    fn_switch(f, body)
    coro_loop_clean(m, f, loop_mark)
    f.loops_end.append(end)
    f.loops_cont.append(cond)
    f.loops_ck.append(len(f.ck_kind))
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
    f.loops_ck.pop()
    if not fn_term(f):
        e_jump(m, f, cond)
    fn_switch(f, orelse)
    coro_loop_clean(m, f, loop_mark)
    if len(og) > 0:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)
    coro_loop_done(m, f, loop_mark, pushes_before_cond)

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
    iter_n: Node = grp(n, "iter:")[0]
    # R60 B13：for i, v in enumerate(xs) / zip(xs, ys) 的元组目标特化
    # （stage0 lower_for_enumerate/lower_for_zip 的直取快路径；2 参 enumerate
    # 等不能快取的形态走通用物化循环 + tuple 解包）。
    if tg.kind == "SEQ" and tg.head == "Tuple" and len(tg.kids) == 2:
        if try_for_pair_special(m, f, env, n, tg, iter_n) == 1:
            return
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        unsup("non-name for target")
    is_range: int = 0
    if iter_n.kind == "CALL":
        rfk: list[Node] = grp(iter_n, "func:")
        if len(rfk) == 1 and rfk[0].kind == "LEAF" and rfk[0].head == "Name(range)":
            is_range = 1
    if is_range == 0 and f.is_coro == 1:
        unsup("coroutine for over sequence")
    if is_range == 0:
        ity: str = expr_type(m, env, iter_n)
        # R59 T-COV B08：生成器迭代（stage0 lower_for_seq 的 Generator 分支：
        # 迭代源求值 + 循环期持有一份引用后走 lower_for_gen 的流式取值）。
        if generator_elem_ty(ity) != "":
            gen_for_generator(m, f, env, n, tg, iter_n, ity)
            return
        # R38 heapval：序列迭代（list[...] / str）统一走 index 循环
        # （stage0 lower_for_seq）。元素是堆值（str/类/list/dict/tuple）时
        # 循环变量按借用 rc_inc 一次再覆盖旧值 —— 与 list[str] 同口径。
        if ty_is_list_ty(ity) == 1:
            if container_elem_ty(ity) == "":
                # R56 covunk：list[unknown] 迭代（元素域是洞，stage0 循环变量 unknown）。
                if list_inner_ty(ity) == "unknown":
                    gen_for_seq(m, f, env, n, tg, iter_n, 0)
                    return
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
        if ity == "collections.deque":
            # R60 B04：deque 迭代先 pa_deque_to_list 物化（stage0 lower_for_seq）。
            gen_for_seq(m, f, env, n, tg, iter_n, 4)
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
        if ity == "unknown":
            # R52 cover1：unknown 可迭代源 → AnyIterList 物化 + list[unknown]
            # index 循环（stage0 lower_for_seq 的 Unknown 分支）。
            gen_for_any_iter(m, f, env, n, tg)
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
    # cleanup；循环净 push 为 0 时整条脚手架删除（只留 vreg 空洞）。R48 P0：
    # 循环体里产生临时堆值（try/except、str 转换等）时 stage0 保留水位，
    # 此前 pa 恒删 → IR 不逐字节。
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
    step_v: int = e_const_int(m, f, step)
    iv3: int = e_bin(m, f, "add", iv2, step_v)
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
