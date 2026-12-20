# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_stmt.py —— selfhost/lower_stmt.py 第 1/2 段（原行 1-1057，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_stmt.py → lower_mod.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# ── 局部类型推断（顺序与 typecheck 的语句遍历一致）─────────────────────
def infer_targets(m: IrMod, env: Env, st: Node, ty: str) -> None:
    j: int = 0
    while j < len(st.groups):
        if st.groups[j].label == "target:":
            tg: Node = st.groups[j].kids[0]
            if is_attribute_expr(tg):
                j += 1
                continue
            if tg.kind == "BIN" and tg.head == "Subscript":
                j += 1
                continue
            if tg.kind == "SEQ" and tg.head == "Tuple":
                infer_tuple_targets(m, env, tg, ty)
                j += 1
                continue
            if not is_name_expr(tg):
                unsup("non-name assignment target")
            nm0: str = head_args(tg.head)
            if env.find(nm0) < 0:
                env.set(nm0, ty)
            else:
                # p0-c：`x = None` 绑定的 None 是**弱类型**（stage0 typecheck：
                # 后续具体类型赋值把变量重新定型/升级 —— `rv = None; if f: rv = s`
                # 的槽与 expr 类型都变 str）。只作用于变量重绑定（不污染通用 join：
                # chain/unpack 等类型 join 的 None 语义与 stage0 join 不同）。
                if env.get(nm0) == IR_NONE and ty_is_list_ty(ty) == 1:
                    env.set(nm0, ann_optional_of(ty))
                elif env.get(nm0) == IR_NONE:
                    env.set(nm0, ty)
                else:
                    env.set(nm0, infer_join(env.get(nm0), ty))
        j += 1

def infer_join(a: str, b: str) -> str:
    # typecheck 的变量类型在一次绑定后固定（int→float 重绑定被 typecheck 拒绝）；
    # bool→int 合法，槽类型归一为 int。
    if a == b:
        return a
    if complex_pair(a, b):
        return "complex"
    if (a == IR_INT and b == IR_BOOL) or (a == IR_BOOL and b == IR_INT):
        return IR_INT
    # 其余保持已绑定类型：float 变量赋 int 字面量需要 coerce（annotated 场景）；
    # int 变量赋 float 值在 stage0 typecheck 已拒绝，这里后续 coerce fail-closed。
    return a

def infer_stmt(m: IrMod, env: Env, st: Node) -> None:
    k: str = st.kind
    if k == "LEAF" and (st.head[0:11] == "ImportFrom(" or st.head[0:7] == "Import "):
        # B04：函数体内原生 import 绑定在推断期可见；纯 Python
        # 模块类（from decimal import Decimal）也要在推断期绑定（注解解析
        # 要按类名查模块类表），故传当前模块源路径。
        inf_coll_bind(env, st, m.srcpath)
        return
    if k == "LABELED":
        h: str = st.head
        if h == "AnnAssign":
            ty: str = ann_ty(grp(st, "annotation:")[0])
            tg: Node = grp(st, "target:")[0]
            # G21：self.x：T = v —— stage0 把它当字段标注（add_implicit_field
            # want=ann）。目标不绑定局部名，降级走 gen_assign_to 的属性路径。
            if is_attribute_expr(tg):
                return
            if not is_name_expr(tg):
                unsup("non-name annotated target")
            # B01：裸容器注解洞的局部回填（使用点证据，见 lower_infer2.py）。
            lhv: str = lh_get(st.line, head_args(tg.head))
            if lhv != "" and lh_shell_ok(ty, lhv):
                ty = lhv
            env.set(head_args(tg.head), ty)
            return
        if h == "Assign":
            vals: list[Node] = grp(st, "value:")
            # G11：目标类型作为空容器字面量的期望类型（infer 阶段同口径）。
            expi: str = m.expect
            tgx: Node = grp(st, "target:")[0]
            exptx: str = assign_target_ty(m, env, tgx)
            if exptx != "":
                m.expect = exptx
            ty2: str = expr_type(m, env, vals[0])
            m.expect = expi
            # B01：空容器字面量的局部元素洞回填（仅新绑定名；lower_infer2）。
            if is_name_expr(tgx) and lh_lit_kind(vals[0]) != "":
                nmx: str = head_args(tgx.head)
                if env.find(nmx) < 0:
                    lhv2: str = lh_get(st.line, nmx)
                    if lhv2 != "" and lh_lit_ok(lh_lit_kind(vals[0]), ty2, lhv2):
                        ty2 = lhv2
            infer_targets(m, env, st, ty2)
            # P0 283：下标写目标的容器元素槽加宽（stage0 stmt_assign ->
            # assign(subscript) 的 merge_elem/widen_slot；普通赋值也要建模）。
            sub_assign_widen(m, env, st, ty2)
            return
        if h.startswith("AugAssign("):
            # augassign 不引入新名字：目标必须已在 env（局部）或全局表里。
            # G20：属性/下标目标不绑定名字（与 Assign 的 infer_targets 同口径）。
            tg3: Node = grp(st, "target:")[0]
            vn3: Node = grp(st, "value:")[0]
            # T-COV B18：stage0 typecheck stmt_aug_assign 的槽加宽 ——
            # rt = binop_type(cur, vt) 后 assign(target, rt) 会把变量/元素/字段
            # 的槽加宽成结果类型（int += float → float）。infer 阶段同步。
            aug_widen_target(m, env, tg3, expr_type(m, env, vn3), h[10:len(h) - 1])
            if is_attribute_expr(tg3):
                return
            if tg3.kind == "BIN" and tg3.head == "Subscript":
                return
            if not is_name_expr(tg3):
                unsup("non-name augassign target")
            if env.find(head_args(tg3.head)) < 0 and gfind(m, head_args(tg3.head)) < 0:
                unsup("augassign to unknown name " + head_args(tg3.head))
            return
        if h == "Assert":
            # B02：assert 语句（test 判真；msg 在降级期求值转 str）。
            expr_type(m, env, st.kids[0])
            mg: list[Node] = maybe_grp(st, "msg:")
            if mg:
                expr_type(m, env, mg[0])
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
        if og:
            infer_stmts(m, env, og)
    elif k == "FOR":
        tg2: Node = grp(st, "target:")[0]
        if not for_target_ok(tg2):
            unsup("non-name for target")
        it2: Node = grp(st, "iter:")[0]
        if st.head == "For async":
            aet: str = aiter_info(expr_type(m, env, it2))[1]
            for_target_infer(m, env, tg2, aet)
            infer_stmts(m, env, grp(st, "body:"))
            infer_stmts(m, env, maybe_grp(st, "orelse:"))
            return
        fty2: str = IR_INT
        is_rng2: bool = False
        if it2.kind == "CALL":
            rfk2: list[Node] = grp(it2, "func:")
            if len(rfk2) == 1 and rfk2[0].kind == "LEAF" and rfk2[0].head == "Name(range)":
                is_rng2 = True
        if not is_rng2:
            ity2: str = expr_type(m, env, it2)
            if ty_is_cls(ity2) or pymodcls_is_ty(ity2):
                # 类实例迭代循环变量类型（infer_module_globals 同口径：__iter__
                # 原始注解 list[T] 时元素 T，其余 unknown）；局部走流敏感窄化。
                fty2 = "unknown"
                if iter_m_total(ity2, "__iter__", 0):
                    rit2: str = iter_m_ret(ity2, "__iter__")
                    if ty_is_list_ty(rit2) == 1:
                        eit2: str = container_elem_ty(rit2)
                        if eit2 != "":
                            fty2 = eit2
                    elif generator_elem_ty(rit2) != "":
                        fty2 = generator_elem_ty(rit2)
                    elif (ty_is_cls(rit2) or pymodcls_is_ty(rit2)) and iter_m_total(rit2, "__next__", 0):
                        fty2 = iter_m_ret(rit2, "__next__")
                for_target_infer(m, env, tg2, fty2)
                infer_stmts(m, env, grp(st, "body:"))
                og2b: list[Node] = maybe_grp(st, "orelse:")
                if og2b:
                    infer_stmts(m, env, og2b)
                return
            # heapval：循环变量类型 = 容器元素类型（list[类]/list[list]/…）；str 产单码点 str。
            ety2: str = container_elem_ty2(ity2)
            if ety2 != "":
                fty2 = ety2
            elif ity2 == IR_STR:
                fty2 = IR_STR
            elif ity2 == "bytes":
                fty2 = IR_INT
            elif ity2 == IR_FILE:
                # 文件对象迭代行值 str（stage0 lower_for_file 口径）。
                fty2 = IR_STR
            elif ty_is_tuple_ty(ity2) == 1:
                ets2: list[str] = tuple_elem_tys(ity2)
                if not ets2:
                    unsup("for iterable type " + ity2)
                fty2 = ets2[0]
                ei2: int = 1
                while ei2 < len(ets2):
                    if ets2[ei2] != fty2:
                        unsup("for iterable type " + ity2)
                    ei2 += 1
            elif ty_is_dict_ty(ity2) or ty_is_set_ty(ity2):
                fty2 = keyed_elem_ty(ity2)
            elif ty_is_list_ty(ity2) == 1 and list_inner_ty(ity2) == "unknown":
                # covunk：list[unknown] 迭代 → 循环变量 unknown。
                fty2 = "unknown"
            elif generator_elem_ty(ity2) != "":
                # T-COV B08：生成器迭代的循环变量 = generator[Y] 的 Y。
                fty2 = generator_elem_ty(ity2)
            elif ty_is_range_ty(ity2):
                # range 对象作迭代源（stage0 iter_elem(Range) = int）。
                fty2 = IR_INT
            elif ity2 == "unknown":
                # cover1：unknown 可迭代源（for m in <any>）→ 循环变量 unknown
                # （stage0 typecheck 对 pa_any_iter_list 的元素域就是 unknown）。
                fty2 = "unknown"
            elif ity2 == "collections.deque":
                fty2 = IR_INT  # B04：deque 物化 list[int] 后迭代
            else:
                eci3: int = enum_cls_of_ty(ity2)
                if eci3 >= 0:
                    fty2 = CLASSES[eci3].name
                else:
                    eci3m: int = pymodcls_enum_of_class_ty(ity2)
                    if eci3m >= 0:
                        fty2 = PM_C_NAME[eci3m]
                    else:
                        unsup("for iterable type " + ity2)
        for_target_infer(m, env, tg2, fty2)
        infer_stmts(m, env, grp(st, "body:"))
        og2: list[Node] = maybe_grp(st, "orelse:")
        if og2:
            infer_stmts(m, env, og2)
    elif k == "FUNCDEF":
        # T-COV-2：嵌套 def 的局部类型 = func(形参) -> 返回；槽在 hoist 里
        # T-COV covinf：形参/返回取 precompute 表（缺注解已由推断回填）。
        env.set(head_args(st.head), nested_def_fty(m, st))
    elif k == "TRY":
        infer_stmts(m, env, grp(st, "body:"))
        gi: int = 0
        ec: int = 0
        while gi < len(st.groups):
            lab: str = st.groups[gi].label
            if lab.startswith("except "):
                # R-COV：handler 绑定名在 infer 阶段也要有类型，否则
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
                            env.drop_at(vix)
                else:
                    infer_stmts(m, env, st.groups[gi].kids)
            elif lab == "finally:":
                infer_stmts(m, env, st.groups[gi].kids)
            gi += 1
        infer_stmts(m, env, st.elsebody)
    elif k == "WITH":
        # with ... as x 的 x 类型 = __enter__ 返回类型（文件对象是 file）；
        # 先推断 as 目标（stage0 typecheck 的 hoist 顺序：as 名在 body 之前），
        # 再走 with.body。
        if len(st.labels) != 0 and len(st.labels) != len(st.kids):
            unsup("with: mixed/tuple as targets")
        gi = 0
        while gi < len(st.kids):
            tgl: str = with_item_target(st, gi)
            if tgl != "":
                et_w: str = ""
                if st.head == "With async":
                    et_w = awith_info(m, env, st.kids[gi])[2]
                else:
                    et_w = with_enter_ret_ty(m, env, st.kids[gi])
                if env.find(tgl) < 0:
                    env.set(tgl, et_w)
            gi += 1
        infer_stmts(m, env, grp(st, ""))
    elif k == "MATCH":
        gi = 0
        while gi < len(st.groups):
            infer_stmts(m, env, st.groups[gi].kids)
            gi += 1

def infer_stmts(m: IrMod, env: Env, stmts: list[Node]) -> None:
    i: int = 0
    while i < len(stmts):
        infer_stmt(m, env, stmts[i])
        i += 1

def assign_target_ty(m: IrMod, env: Env, tg: Node) -> str:
    # 赋值目标的静态类型（空容器字面量的期望类型来源）。推不出返回空串。
    if is_name_expr(tg):
        nm: str = head_args(tg.head)
        vi: int = env.find(nm)
        if vi >= 0:
            return env.tys[vi]
        gi: int = gfind(m, nm)
        if gi >= 0:
            return m.globals_t[gi]
        return ""
    if is_attribute_expr(tg):
        attr: str = tg.head[11:len(tg.head) - 1]
        mod_t: str = pymod_node_module(tg.kids[0])
        if mod_t != "":
            ci_t: int = pymod_const_idx(mod_t, attr)
            if ci_t >= 0:
                return PY_CNST_TY[ci_t]
            return ""
        # cov-class：类名接收者的类属性写（`C.x = v`；类名不是可求值的值）。
        rcn: Node = tg.kids[0]
        if is_name_expr(rcn):
            ccn: str = head_args(rcn.head)
            ccin: int = cls_find(ccn)
            if ccin >= 0:
                if cls_cattr_owner(CLASSES[ccin], attr) >= 0:
                    return cls_cattr_ty(CLASSES[ccin], attr)
                return ""
        bty: str = expr_type(m, env, tg.kids[0])
        # 类对象值接收者（@classmethod 的 cls.attr 写）的类型 = 类属性类型。
        if bty.startswith("type["):
            cct: int = cls_find(bty[5:len(bty) - 1])
            if cct >= 0 and cls_cattr_owner(CLASSES[cct], attr) >= 0:
                return cls_cattr_ty(CLASSES[cct], attr)
            return ""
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
# ──类实例下标写（__setitem__ vcall）的公共发射 ──────────────────
def gen_cls_setitem(m: IrMod, f: IrFn, env: Env, tg: Node, v: int, vty: str,
                    bt: str, lk: int) -> None:
    # 求值序（stage0 expr_assign_target.cpp）：值（调用方已算）→ 基址 → 键；
    # 实参按形参类型 coerce。lk=0 用自有方法表，lk=1 用继承展开表（lk_*）。
    ci: Cls = Cls(-1, "")
    if lk == 1:
        ci = CLASSES[cls_find(bt)]
    basec: int = eval_before_effect(m, f, env, tg.kids[0], tg.kids[1])
    ktc: str = expr_type(m, env, tg.kids[1])
    idxc: int = gen_expr(m, f, env, tg.kids[1])
    if lk == 1:
        kpc: str = lk_param_ty(ci, "__setitem__", 0)
        if kpc != "":
            idxc = coerce(m, f, idxc, ktc, kpc)
        vpc: str = lk_param_ty(ci, "__setitem__", 1)
        if vpc != "":
            v = coerce(m, f, v, vty, vpc)
        rtc: str = lk_ret_of(ci, "__setitem__")
        rvc: int = e_vcall(m, f, lk_slot_of(ci, "__setitem__"), rtc,
                          [basec, idxc, v])
        push_call_ret(m, f, rvc, rtc)
        return
    kpc = iter_m_param_ty(bt, "__setitem__", 0)
    if kpc != "":
        idxc = coerce(m, f, idxc, ktc, kpc)
    vpc = iter_m_param_ty(bt, "__setitem__", 1)
    if vpc != "":
        v = coerce(m, f, v, vty, vpc)
    rtc = iter_m_ret(bt, "__setitem__")
    rvc = e_vcall(m, f, iter_m_slot(bt, "__setitem__"), rtc, [basec, idxc, v])
    push_call_ret(m, f, rvc, rtc)

def gen_assign_subscript(m: IrMod, f: IrFn, env: Env, tg: Node, v: int, vty: str) -> None:
    base_ty: str = expr_type(m, env, tg.kids[0])
    if base_ty in ("buffer[float]", "buffer[int]"):
        gen_buffer_store(m, f, env, tg, base_ty, v, vty)
        return
    ptr_elem_ty: str = ty_ptr_inner(base_ty)
    if ptr_elem_ty != "":
        # C 指针下标写 p[i] = v（stage0 PtrStore：先判空、再 *(p+i)）。
        # 值已在调用方求值（stage0 同序），这里只补基址/下标。
        if struct_find(ptr_elem_ty) >= 0:
            unsup("ptr[struct] scalar store " + ptr_elem_ty)
        base_p: int = eval_before_effect(m, f, env, tg.kids[0], tg.kids[1])
        base_p = ptr_none_guard(m, f, base_p)
        itp: str = expr_type(m, env, tg.kids[1])
        idx_p: int = gen_expr(m, f, env, tg.kids[1])
        idx_p = coerce(m, f, idx_p, itp, IR_INT)
        v = coerce(m, f, v, vty, ptr_elem_ty)
        ptr_elem_store(m, f, base_p, idx_p, v, ptr_elem_ty)
        return
    if len(tg.kids) == 2 and is_slice_node(tg.kids[1]):
        # stage0 expr_assign_target.cpp 的切片赋值：目标 list/tuple/unknown；
        # RHS list/tuple/str/unknown（str 先 pa_str_to_list 转 list[str]）。
        if (ty_is_list_ty(base_ty) == 0 and ty_is_tuple_ty(base_ty) == 0 and
                base_ty != "unknown"):
            unsup("slice assign base " + base_ty)
        if (ty_is_list_ty(vty) == 0 and ty_is_tuple_ty(vty) == 0 and
                vty != IR_STR and vty != "unknown"):
            unsup("cannot assign " + vty + " to a slice")
        obj0: int = eval_before_effect(m, f, env, tg.kids[0], tg.kids[1])
        sl0: Node = tg.kids[1]
        st1: int = slice_bound(m, f, env, sl0, "lower:")
        en1: int = slice_bound(m, f, env, sl0, "upper:")
        sp1: int = slice_bound(m, f, env, sl0, "step:")
        src0: int = v
        if vty == IR_STR:
            src0 = e_call_rt(m, f, "pa_str_to_list", "list[str]", [v])
            rc_temp_push(m, f, src0)
        e_call_rt_void(m, f, "pa_list_slice_assign",
                       [obj0, st1, en1, sp1, src0])
        return
    if ty_is_cls(base_ty) or pymodcls_is_ty(base_ty):
        # cover1：类实例下标写 → __setitem__ vcall（stage0
        # expr_assign_target.cpp 的 TyKind::Class 分支）。求值序：值（调用方
        # 已算）→ 基址 → 键；实参按形参类型 coerce。
        # 自有方法优先；继承来的 __setitem__ 走 lk_* 展开表（子类
        # 实例的 vtable 槽指向基类实现，按声明类形参类型 coerce）。
        if iter_m_total(base_ty, "__setitem__", 2):
            gen_cls_setitem(m, f, env, tg, v, vty, base_ty, 0)
            return
        lci: int = cls_find(base_ty)
        if lci >= 0 and lk_dunder_total(CLASSES[lci], "__setitem__", 2):
            gen_cls_setitem(m, f, env, tg, v, vty, base_ty, 1)
            return
        unsup("subscript base type (assignment) " + base_ty)
    if dict_key_ty(base_ty) != "":
        # G11：dict 下标写 → 先求基址、再求键；堆键/堆值 retain 后
        # pa_dict_set（stage0 expr_assign_target.cpp 同序）。
        key_ty: str = dict_key_ty(base_ty)
        value_ty: str = dict_val_ty(base_ty)
        dict_base: int = eval_before_effect(m, f, env, tg.kids[0], tg.kids[1])
        kt0: str = expr_type(m, env, tg.kids[1])
        key: int = gen_expr(m, f, env, tg.kids[1])
        key = coerce_receiver(m, f, key, kt0, key_ty)
        v = coerce_receiver(m, f, v, vty, value_ty)
        # stage0 expr_assign_target 的 dict 写：move_fresh 成功则把临时栈
        # 那份引用转给容器，否则 retain_elem(v, own_kind(元素类型)) —— 再按
        # vreg 静态类型分派（堆 rc_inc / unknown 注册表 retain / 标量无动作）。
        if take_owned_fresh(m, f, key, key_ty, dict_vty(f, key)) == 0:
            retain_dict_elem(m, f, key, key_ty)
        if take_owned_fresh(m, f, v, value_ty, dict_vty(f, v)) == 0:
            retain_dict_elem(m, f, v, value_ty)
        e_call_rt_void(m, f, "pa_dict_set", [dict_base, key, v])
        return
    if base_ty == "unknown":
        # T-COV B15：unknown 接收者的下标写走运行期 pa_any_setindex
        # （stage0 expr_assign_target 的 !ot || Unknown 分支）：float 值先
        # CPYFLOAT 装箱；新值所有权按 "容器持有一份引用" 交接。
        base_u: int = eval_before_effect(m, f, env, tg.kids[0], tg.kids[1])
        ktu: str = expr_type(m, env, tg.kids[1])
        idx_u: int = gen_expr(m, f, env, tg.kids[1])
        idx_u = coerce(m, f, idx_u, ktu, IR_INT)
        if vty == IR_FLOAT:
            v = e_call_rt(m, f, "pa_any_from_f64", "unknown", [v])
            rc_temp_push_unknown(m, f, v)
            vty = "unknown"
        if take_owned_fresh(m, f, v, "unknown", vty) == 0:
            if vty == "unknown":
                rc_inc_unknown(m, f, v)
            elif is_heap(vty) == 1:
                rc_inc(m, f, v)
        e_call_rt_void(m, f, "pa_any_setindex", [base_u, idx_u, v])
        return
    gen_assign_sequence(m, f, env, tg, v, vty, base_ty)

def gen_assign_sequence(m: IrMod, f: IrFn, env: Env, tg: Node, v: int, vty: str, base_ty: str) -> None:
    elem_ty: str = container_elem_ty_unk(base_ty)
    if elem_ty == "":
        unsup("subscript base type (assignment) " + base_ty)
    lk0: int = seq_list_kind(base_ty)
    if lk0 < 0:
        unsup("subscript base type (assignment) " + base_ty)
    # stage0 的下标写入求值序：值（调用方已算）→ 基址 → 下标。
    base: int = eval_before_effect(m, f, env, tg.kids[0], tg.kids[1])
    ity_w: str = expr_type(m, env, tg.kids[1])
    idx: int = gen_expr(m, f, env, tg.kids[1])
    idx = coerce_index_i64(m, f, idx, ity_w)
    stored_ty: str = vty
    if elem_ty == "unknown" and vty == IR_FLOAT:
        # 未知元素域写入：float 必须装箱（stage0 coerce(float, unknown)）。
        v = e_call_rt(m, f, "pa_any_from_f64", "unknown", [v])
        rc_temp_push_unknown(m, f, v)
        fresh_add(f, v)
        stored_ty = "unknown"
    else:
        v = coerce_receiver(m, f, v, vty, elem_ty)
        if m.legacy_canonical == 0 and vty == "unknown" and (elem_ty == IR_INT or elem_ty == IR_BOOL):
            stored_ty = elem_ty
        if vty == IR_INT and elem_ty == IR_FLOAT:
            stored_ty = IR_FLOAT
    owned0: int = take_owned_fresh(m, f, v, elem_ty, stored_ty)
    store_list_elem_pa(m, f, base, base_ty, v, stored_ty, owned0)
    e_index_set(m, f, base, idx, v)

def gen_assign_attr(m: IrMod, f: IrFn, env: Env, tg: Node, v: int, vty: str) -> None:
    attr: str = tg.head[11:len(tg.head) - 1]
    # 纯 Python 模块全局写回（util.base = 20 / lib.value = "new"）：
    # extern 全局 store，所有权口径与模块全局写入一致。
    mod_w: str = pymod_node_module(tg.kids[0])
    if mod_w != "":
        ci_w: int = pymod_const_idx(mod_w, attr)
        if ci_w < 0:
            unsup("import " + mod_w + " member " + attr + " assignment (模块成员表未建模)")
        ty_w: str = PY_CNST_TY[ci_w]
        v = coerce(m, f, v, vty, ty_w)
        gi_w: int = pymod_extern_global(m, mod_w, attr, ty_w)
        store_global_known(m, f, gi_w, v)
        return
    # cov-class：类名接收者的类属性写（stage0 class_attr_store 口径）。
    receiver: Node = tg.kids[0]
    if receiver.kind == "LEAF" and receiver.head.startswith("Name("):
        class_name: str = head_args(receiver.head)
        class_idx: int = cls_find(class_name)
        if class_idx >= 0:
            cls_cattr_store(m, f, CLASSES[class_idx], attr, v, vty)
            return
    # C 全局变量写回（.cpya 的 extern var）：c.optind = 7。
    if len(CABI_ALIASES) > 0 and receiver.kind == "LEAF" and receiver.head.startswith("Name("):
        cvi: int = cabi_member(tg, env, 0)
        if cvi >= 0 and CABI_SIGS[cvi] == "#V":
            cabi_store_extern(m, f, CABI_VALUES[cvi], v)
            return
    bt: str = expr_type(m, env, tg.kids[0])
    # 类对象值接收者的类属性写（@classmethod 的 cls.attr = v）：
    # 按运行期类对象同一性派发（无派生覆盖时退化为静态 COW 存储）。
    if bt.startswith("type["):
        type_idx: int = cls_find(bt[5:len(bt) - 1])
        if type_idx >= 0 and cls_cattr_owner(CLASSES[type_idx], attr) >= 0:
            class_value: int = gen_expr(m, f, env, tg.kids[0])
            cls_cattr_store_dyn_cls(m, f, CLASSES[type_idx], attr, v, vty, class_value)
            return
    # struct/ptr[struct] 字段写（值已算；基址随后求值）。
    sbw: str = struct_base_ty(bt)
    if sbw != "":
        fgw: int = struct_field_idx(sbw, attr)
        if fgw < 0:
            unsup("struct '" + sbw + "' has no field '" + attr + "'")
        base_w: int = gen_expr(m, f, env, tg.kids[0])
        v = coerce(m, f, v, vty, ST_F_TYS[fgw])
        e_struct_field_set(m, f, base_w, ST_F_OFFS[fgw], ST_F_SIZES[fgw], v,
                           ST_F_KINDS[fgw])
        return
    ci: int = cls_find(ty_opt_strip(bt))
    if ci < 0:
        # 模块类实例的注解字段写入（field.set + retain/dec 口径）。
        pci: int = pymodcls_by_ty(ty_opt_strip(bt))
        if pci >= 0:
            if pymodcls_field_ty(pci, attr) == "" and PM_C_DYN[pci] == 1:
                # 动态属性类：静态字段缺失 → 运行期 dict 写（AttrSet）。
                pymodcls_dyn_set(m, f, env, tg, v, vty, attr)
                return
            pymodcls_field_set(m, f, env, tg, v, vty, pci, attr)
            return
        if ty_union_domain(bt) == 1:
            gen_dynattr_unknown_store(m, f, env, tg, v, vty, attr)
            return
        unsup("attribute assignment base " + bt)
    field_idx: int = cls_field_find(CLASSES[ci], attr)
    if field_idx < 0:
        # property setter —— 写属性走 setter 槽（vcall）。
        if prop_setter_idx(CLASSES[ci], attr) >= 0:
            call_prop_setter(m, f, env, tg.kids[0], v, vty, CLASSES[ci], attr)
            return
        gen_attr_dyn_store(m, f, env, tg, v, vty, ci, attr)
        return
    # stage0 的字段写入求值序：值（调用方已算）→ 基址。
    fty: str = CLASSES[ci].field_tys[field_idx]
    base: int = gen_expr(m, f, env, tg.kids[0])
    v = coerce_declared(m, f, v, vty, fty, cls_field_annotated(ci, attr))
    store_field(m, f, fty, base, 8 * (1 + field_idx), v, vty)

def gen_assign_local(m: IrMod, f: IrFn, env: Env, nm: str, s: int, v: int, vty: str) -> None:
    slot_ty: str = f.slot_ty[s]
    dyn_assign_check(m, f, v, vty, slot_ty)
    # cov：容器元素跨数值域（list[int] -> list[big] 等）逐元素重建
    # （stage0 expr_assign_target 的 bad_elem + promote_container）。
    if bad_elem_ty(vty, slot_ty) == 1:
        promoted: int = promote_container_pa(m, f, v, vty, slot_ty)
        if promoted >= 0:
            v = promoted
    v = coerce_declared(m, f, v, vty, slot_ty, 1 if env_ann_has(env, nm) else 0)
    if slot_ty == "unknown" and vty == IR_FLOAT:
        vty = fn_vty(f, v)  # 装箱后是 unknown：按盒子的类型 retain / 释放。
    # stage0 impl_slots.cpp P3-1b：unknown/堆值流入「已升级的非堆槽」→
    # 特化失效回退 unknown（槽声明类型随之改动，记 slot_unknown）。之后
    # 本条 store 与所有后续写点都按 unknown 槽口径记账（retain/旧值释放/
    # 出口释放全走注册表 dec）。
    if slot_ty != "unknown" and is_heap(slot_ty) == 0 and \
            (vty == "unknown" or vty == "" or is_heap(vty) == 1):
        f.slot_ty[s] = "unknown"
        slot_ty = "unknown"
        f.slot_unknown[s] = 1
    # 0.953：unknown 动态槽保持动态域表示，不在写点状态机里升级成标量；
    # 否则跨分支写点会按不同表示混用同一槽（None/bool 未装箱泄漏成 0）。
    upgraded: bool = False
    if slot_ty == "unknown":
        # M4：stage0 store_slot 的 unknown 槽分支同样置 slot_unknown。
        f.slot_unknown[s] = 1
        # cover1：stage0 store_slot 的 unknown 槽分支（impl_slots.cpp）：
        # 槽持有一份引用（fresh 堆值 take；unknown 源 rc_inc_unknown；堆源
        # rc_inc；标量源不 retain），覆盖旧值前按注册表释放。
        moved: bool = False
        if fresh_take(f, v) == 1:
            rc_temp_take(m, f, v)
            f.rc_pushes -= 1
            moved = True
        if not moved:
            if vty == "unknown" or vty == "":
                rc_inc_unknown(m, f, v)
            elif is_heap(vty) == 1:
                rc_inc(m, f, v)
        old_unknown: int = e_load_slot(m, f, s, slot_ty)
        e_store_slot(m, f, s, v)
        rc_dec_unknown(m, f, old_unknown)
        # stage0 slot_owned：只有「搬走/堆源/unknown 源」算槽持有引用。
        if moved or vty == "unknown" or vty == "" or is_heap(vty) == 1:
            f.slot_owned[s] = 1
        return
    if is_heap(slot_ty):
        # 堆局部槽持有引用：fresh 值 take 转移，否则 retain；覆盖前 dec 旧值。
        if fresh_take(f, v) == 1:
            rc_temp_take(m, f, v)
            f.rc_pushes -= 1
        elif vty == "unknown" or vty == "":
            rc_inc_unknown(m, f, v)   # stage0 retain_for_store 的 unknown 源分支
        else:
            rc_inc(m, f, v)
        if vty == "" or is_heap(vty) == 0:
            f.slot_unknown[s] = 1   # stage0 store_slot 的 !ir_is_heap(src) 口径
        old_heap: int = e_load_slot(m, f, s, slot_ty)
        e_store_slot(m, f, s, v)
        # R-COV：可选异常槽（Exception | None）按 stage0 的槽口径用
        # 注册表 dec（slot 可能存标量 0/None）。
        if slot_ty == IR_EXC_OPT or f.slot_unknown[s] == 1:
            rc_dec_unknown(m, f, old_heap)
        else:
            rc_dec(m, f, old_heap)
        return
    if upgraded and f.slot_owned[s] == 1:
        old_owned: int = e_load_slot(m, f, s, slot_ty)
        rc_dec_unknown(m, f, old_owned)
    e_store_slot(m, f, s, v)

def gen_assign_global(m: IrMod, f: IrFn, env: Env, nm: str, v: int, vty: str) -> None:
    gi: int = gfind(m, nm)
    if gi < 0:
        unsup("assignment to unknown global " + nm)
    dyn_assign_check(m, f, v, vty, m.globals_t[gi])
    # cov：容器元素跨数值域的全局写入同样逐元素重建。
    if bad_elem_ty(vty, m.globals_t[gi]) == 1:
        promoted: int = promote_container_pa(m, f, v, vty, m.globals_t[gi])
        if promoted >= 0:
            v = promoted
    if env_ann_has(env, nm) or nm in m.annotated_globals:
        v = coerce_receiver(m, f, v, vty, m.globals_t[gi])
    else:
        v = coerce(m, f, v, vty, m.globals_t[gi])
    # B02：联合类型全局（stage0 文本 "A | B"，全局表在本轮按 unknown 口径
    # 存储/释放）与 unknown 全局走同一 store 路径。
    if m.globals_t[gi] == "unknown" or ty_union_domain(m.globals_t[gi]) == 1:
        # unknown 全局按源类型决定 retain 口径（stage0 store_global）。
        # cov：源类型口径取 **coerce 后 vreg 的静态类型**（stage0 用
        # vreg_ty(v)）：float 装箱成 unknown、big 保持 big 等场合与 AST 类型不同。
        store_global_src(m, f, gi, v, fn_vty(f, v))
    else:
        store_global(m, f, gi, v)

def gen_assign_to(m: IrMod, f: IrFn, env: Env, tg: Node, v: int, vty: str) -> None:
    if tg.kind == "BIN":
        if may_reenter(tg.kids[0]) or (tg.head == "Subscript" and may_reenter(tg.kids[1])):
            pin_borrow(m, f, v)
        if tg.head == "Subscript":
            gen_assign_subscript(m, f, env, tg, v, vty)
            return
        if tg.head.startswith("Attribute(."):
            gen_assign_attr(m, f, env, tg, v, vty)
            return
    if tg.kind == "SEQ" and tg.head == "Tuple":
        gen_tuple_unpack(m, f, env, tg, v, vty)
        return
    if tg.kind != "LEAF" or not tg.head.startswith("Name("):
        unsup("assignment target")
    nm: str = head_args(tg.head)
    # T-COV-2：cell/env 写（lower_closure.capture_assign）。
    if capture_assign(m, f, nm, v, vty):
        return
    s: int = fn_slot_find(f, nm)
    if s >= 0:
        gen_assign_local(m, f, env, nm, s, v, vty)
    else:
        gen_assign_global(m, f, env, nm, v, vty)

AUGMENTED_OPERATORS: dict[str, str] = {
    "+=": "add", "-=": "sub", "*=": "mul", "/=": "div",
    "//=": "floordiv", "%=": "mod", "**=": "pow",
    "&=": "and", "|=": "or", "^=": "xor", "<<=": "shl", ">>=": "shr",
}

def aug_bin_kind(op: str) -> str:
    kind: str = AUGMENTED_OPERATORS.get(op, "")
    if not kind:
        unsup("augassign op " + op)
    return kind

def aug_bin_sym(op: str) -> str:
    return op[0:len(op) - 1]

def aug_result_ty(op: str, cur: str, vt: str) -> str:
    # stage0 binop_type 的数值域子集（AugAssign 的 rt；用于目标槽加宽）。
    sym: str = aug_bin_sym(op)
    if sym == "/":
        return IR_FLOAT
    if cur == "big" or vt == "big":
        return "big"
    if cur == IR_FLOAT or vt == IR_FLOAT:
        return IR_FLOAT
    return IR_INT

def aug_widen_one(op: str, cur: str, vt: str) -> str:
    # 只沿加宽方向更新：int/bool → float/big、int → big（stage0 widen_slot 口径）。
    if cur == "" or cur == "unknown" or vt == "" or vt == "unknown":
        return cur
    nw: str = aug_result_ty(op, cur, vt)
    if nw == cur:
        return cur
    if (cur == IR_INT or cur == IR_BOOL) and (nw == IR_FLOAT or nw == "big"):
        return nw
    return cur

def aug_widen_target(m: IrMod, env: Env, tg: Node, vt: str, op: str) -> None:
    # stage0 typecheck stmt_aug_assign：assign(target, binop_type(cur, vt)) 把
    # 变量槽/容器元素/类字段的类型加宽（int += float → float）。
    if vt in ("", "unknown"):
        return
    if is_name_expr(tg):
        nm: str = head_args(tg.head)
        vi: int = env.find(nm)
        if vi >= 0:
            nw0: str = aug_widen_one(op, env.tys[vi], vt)
            if nw0 != env.tys[vi]:
                env.set(nm, nw0)
            return
        gi: int = gfind(m, nm)
        if gi >= 0:
            nw1: str = aug_widen_one(op, m.globals_t[gi], vt)
            if nw1 != m.globals_t[gi]:
                m.globals_t[gi] = nw1
        return
    if is_attribute_expr(tg):
        attr: str = tg.head[11:len(tg.head) - 1]
        bt: str = expr_type(m, env, tg.kids[0])
        ci: int = cls_find(bt)
        if ci < 0:
            return
        fi: int = cls_field_find(CLASSES[ci], attr)
        if fi < 0:
            return
        nwf: str = aug_widen_one(op, CLASSES[ci].field_tys[fi], vt)
        if nwf != CLASSES[ci].field_tys[fi]:
            CLASSES[ci].field_tys[fi] = nwf
        return
    if tg.kind == "BIN" and tg.head == "Subscript" and len(tg.kids) == 2:
        base: Node = tg.kids[0]
        if not is_name_expr(base):
            return
        nm2: str = head_args(base.head)
        bt2: str = expr_type(m, env, base)
        vi2: int = env.find(nm2)
        if vi2 < 0:
            return
        nw2: str = aug_widen_container(bt2, vt)
        if nw2 != "" and nw2 != bt2:
            env.set(nm2, nw2)
        return

def aug_widen_container(cty: str, vt: str) -> str:
    # list[T] / dict[K,V] 的元素加宽（返回新容器类型文本；不改返回空串）。
    if ty_is_list_ty(cty) == 1:
        et: str = list_inner_ty(cty)
        nwe: str = aug_widen_one("+=", et, vt)
        if nwe != et and nwe != "":
            return "list[" + nwe + "]"
        return ""
    if ty_is_dict_ty(cty):
        kt: str = dict_key_ty(cty)
        vte: str = dict_val_ty(cty)
        nwv: str = aug_widen_one("+=", vte, vt)
        if nwv != vte and nwv != "":
            return "dict[" + kt + ", " + nwv + "]"
        return ""
    return ""


def sub_assign_widen(m: IrMod, env: Env, st: Node, vt: str) -> None:
    # P0 283：普通赋值（非 AugAssign）的下标写目标同样会把容器元素槽加宽：
    # stage0 typecheck stmt_assign -> assign(subscript, vt) 的 merge_elem ->
    # widen_slot（c[1] = 0.5 使 list[int] -> list[float]，字面量 c = [0,0,0,0]
    # 因共享 Type 对象随后按 list[float] 发射）。此前只对 AugAssign 建模。
    if vt in ("", "unknown"):
        return
    tg: Node = Node()
    j: int = 0
    while j < len(st.groups):
        if st.groups[j].label == "target:":
            tg = st.groups[j].kids[0]
        j += 1
    if tg.kind != "BIN" or tg.head != "Subscript" or len(tg.kids) != 2:
        return
    base: Node = tg.kids[0]
    if not is_name_expr(base):
        return
    nm: str = head_args(base.head)
    vi: int = env.find(nm)
    if vi < 0:
        return
    nw: str = aug_widen_container(env.tys[vi], vt)
    if nw != "" and nw != env.tys[vi]:
        env.set(nm, nw)

def aug_widen_global(m: IrMod, env: Env, tg: Node, vt: str, op: str) -> None:
    # 模块级 AugAssign 的全局槽加宽（env 与 m.globals_t 同步）。
    if vt in ("", "unknown"):
        return
    if is_name_expr(tg):
        nm: str = head_args(tg.head)
        gi: int = gfind(m, nm)
        if gi >= 0:
            nw: str = aug_widen_one(op, m.globals_t[gi], vt)
            if nw != m.globals_t[gi]:
                m.globals_t[gi] = nw
                env.set(nm, nw)
        return
    if tg.kind == "BIN" and tg.head == "Subscript" and len(tg.kids) == 2:
        base: Node = tg.kids[0]
        if is_name_expr(base):
            nm2: str = head_args(base.head)
            gi2: int = gfind(m, nm2)
            if gi2 >= 0:
                bt2: str = m.globals_t[gi2]
                nw2: str = aug_widen_container(bt2, vt)
                if nw2 != "" and nw2 != bt2:
                    m.globals_t[gi2] = nw2
                    env.set(nm2, nw2)
        return
    aug_widen_target(m, env, tg, vt, op)

def aug_prescan_stmts(m: IrMod, env: Env, stmts: list[Node]) -> None:
    # T-COV B18：stage0 typecheck 的 AugAssign 槽加宽在全量 lowering 之前生效，
    # 所以模块全局/类字段的加宽要在模块体/函数体降级之前先扫一遍（best-effort）。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h.startswith("AugAssign("):
                tg: Node = grp(st, "target:")[0]
                val: Node = grp(st, "value:")[0]
                vt: str = expr_type(m, env, val)
                aug_widen_target(m, env, tg, vt, h[10:len(h) - 1])
        elif k == "FUNCDEF":
            # aug 预扫描的环境也覆盖 *args/**kwargs/kwonly（嵌套变参包装）。
            pn: list[str] = abi_param_names(st)
            fi: int = fn_find(m, head_args(st.head))
            env2: Env = Env()
            if fi > 0:
                pt: list[str] = m.fn_info[fi - 1].params
                ai: int = 0
                while ai < len(pn) and ai < len(pt):
                    env2.set(pn[ai], pt[ai])
                    ai += 1
            try:
                aug_prescan_stmts(m, env2, grp(st, "body:"))
            except ValueError:
                pass
        elif k == "CLASSDEF":
            # 类方法：形参表不在 函数形参类型（方法名不唯一）——按 self=类名、
            # 其余 unknown 建环境，足够给字段加宽用。
            cnm: str = head_args(st.head)
            bs: list[Node] = grp(st, "body:")
            bi: int = 0
            while bi < len(bs):
                mth: Node = bs[bi]
                if mth.kind == "FUNCDEF":
                    envm: Env = Env()
                    pnm: list[str] = abi_param_names(mth)
                    pi: int = 0
                    while pi < len(pnm):
                        envm.set(pnm[pi], "unknown")
                        pi += 1
                    if pnm:
                        envm.set(pnm[0], cnm)
                    try:
                        aug_prescan_stmts(m, envm, grp(mth, "body:"))
                    except ValueError:
                        pass
                bi += 1
        elif k in ("IF", "WHILE", "FOR", "TRY", "WITH", "MATCH"):
            gi: int = 0
            while gi < len(st.groups):
                lab: str = st.groups[gi].label
                if (lab == "" or lab == "body:" or lab == "orelse:" or lab.startswith("except ") or
                        lab == "finally:"):
                    aug_prescan_stmts(m, env, st.groups[gi].kids)
                gi += 1
            if k == "TRY":
                aug_prescan_stmts(m, env, st.elsebody)
        i += 1

def aug_prescan_module(m: IrMod, body: list[Node]) -> None:
    try:
        aug_prescan_stmts(m, Env(), body)
    except ValueError:
        pass

def gen_augassign(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # stage0 的 AugAssign 形态：先 load 目标，再求值 RHS，bin 运算，写回目标。
    h: str = n.head
    op: str = h[10:len(h) - 1]
    tg: Node = grp(n, "target:")[0]
    if tg.kind == "BIN" and (tg.head[0:11] == "Attribute(." or tg.head == "Subscript"):
        tg = aug_target(m, f, env, tg)
    elif not is_name_expr(tg):
        unsup("non-name augassign target")
    tty: str = expr_type(m, env, tg)
    val: Node = grp(n, "value:")[0]
    vty: str = expr_type(m, env, val)
    if ty_is_set_ty(tty) or ty_is_dict_ty(tty):
        gen_augassign_keyed(m, f, env, n, tg, tty)
        return
    if ty_is_list_ty(tty) == 1:
        if m.legacy_canonical == 1 and tg.head == "Subscript" and is_slice_node(tg.kids[1]):
            unsup("list augassign on slice target")
        if op == "+=":
            if ty_is_list_ty(vty) == 0 and ty_is_tuple_ty(vty) == 0:
                unsup("list augassign rhs " + vty)
        elif op == "*=":
            if vty != IR_INT and vty != IR_BOOL:
                unsup("list augassign rhs " + vty)
        else:
            unsup("augassign on list: " + op)
        cur0: int = aug_read(m, f, env, tg)
        rv0: int = gen_expr(m, f, env, val)
        if op == "+=":
            e_call_rt_void(m, f, "pa_list_extend", [cur0, rv0])
        else:
            rv0 = coerce(m, f, rv0, vty, IR_INT)
            e_call_rt_void(m, f, "pa_list_inplace_repeat", [cur0, rv0])
        if m.legacy_canonical == 0 and aug_writeback(f, tg):
            gen_assign_to(m, f, env, tg, cur0, tty)
        return
    if m.legacy_canonical == 0 and (tty == IR_STR or tty == "bytes"):
        aug_text(m, f, env, tg, val, tty, vty, op)
        return
    if tty == IR_STR:
        # covmod：str += str / str *= int（stage0 stmt_assign.cpp 显式分派）。
        # concat/repeat return one owned reference. Move it to the destination.
        if op not in ("+=", "*="):
            unsup("augassign on str: " + op)
        if tg.kind != "LEAF":
            # 写回会重新求值基址和下标，只接受没有副作用的简单形式。
            if (tg.head != "Subscript" or len(tg.kids) != 2 or
                    tg.kids[0].head[0:5] != "Name(" or tg.kids[1].kind != "LEAF" or
                    val.kind != "LEAF"):
                unsup("complex str augassign target or rhs")
            if op == "+=":
                if vty != IR_STR:
                    unsup("augassign str rhs " + vty)
            elif vty != IR_INT and vty != IR_BOOL:
                unsup("augassign str rhs " + vty)
            a2: int = gen_expr(m, f, env, tg)
            b2: int = gen_expr(m, f, env, val)
            v2: int = -1
            if op == "*=":
                b2 = coerce(m, f, b2, vty, IR_INT)
                v2 = e_call_rt(m, f, "pa_str_repeat", IR_STR, [a2, b2])
            else:
                v2 = e_call_rt(m, f, "pa_str_concat", IR_STR, [a2, b2])
            rc_temp_push(m, f, v2)
            gen_assign_to(m, f, env, tg, v2, IR_STR)
            return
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
            if m.legacy_canonical == 1:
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
        if m.legacy_canonical == 1:
            rc_inc(m, f, v0)
        old: int = e_load_global(m, f, gi, IR_STR)
        e_store_global_raw(m, f, gi, v0)
        rc_dec(m, f, old)
        return
    if tty == "bytes":
        # covmod：bytes += bytes / bytes *= int（stage0 同 str 口径）。
        if op not in ("+=", "*="):
            unsup("augassign on bytes: " + op)
        if tg.kind != "LEAF":
            # 模块链：属性目标 self.buf += data（hashlib SHA256）——stage0
            # lower_aug_assign 同形：expr(target)=field.get 旧值 → expr(rhs) →
            # BytesConcat/BytesRepeat → assign_to（属性分支 store_field 的
            # retain/旧值释放口径）。
            if is_attribute_expr(tg):
                ab0: int = gen_expr(m, f, env, tg)
                bb0: int = gen_expr(m, f, env, val)
                vb0: int = -1
                if op == "*=":
                    bb0 = coerce(m, f, bb0, vty, IR_INT)
                    vb0 = e_call_rt(m, f, "pa_bytes_repeat", "bytes", [ab0, bb0])
                else:
                    vb0 = e_call_rt(m, f, "pa_bytes_concat", "bytes", [ab0, bb0])
                if m.legacy_canonical == 0:
                    rc_temp_push(m, f, vb0)
                gen_assign_to(m, f, env, tg, vb0, "bytes")
                return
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
            if m.legacy_canonical == 1:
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
        if m.legacy_canonical == 1:
            rc_inc(m, f, vg)
        oldg: int = e_load_global(m, f, gib, "bytes")
        e_store_global_raw(m, f, gib, vg)
        rc_dec(m, f, oldg)
        return
    if tty == IR_FLOAT:
        # Unbox once. Only historical canonical text repeats the conversion.
        bop0: str = aug_bin_kind(op)
        if bop0 not in ("add", "sub", "mul", "div", "floordiv", "mod", "pow"):
            unsup("float augassign op " + op)
        cur0: int = gen_expr(m, f, env, tg)
        rv0: int = gen_expr(m, f, env, val)
        if vty == "unknown":
            rv0 = e_call_rt(m, f, "pa_any_to_f64", IR_FLOAT, [rv0])
        elif vty == IR_INT or vty == IR_BOOL:
            rv0 = coerce(m, f, rv0, vty, tty)
        elif vty != IR_FLOAT:
            unsup("augassign rhs type " + vty)
        cur0 = coerce(m, f, cur0, tty, IR_FLOAT)
        if m.legacy_canonical == 1:
            rv0 = coerce(m, f, rv0, vty, IR_FLOAT)
        r1: int = numeric_bin(m, f, bop0, IR_FLOAT, cur0, rv0)
        gen_assign_to(m, f, env, tg, r1, IR_FLOAT)
        return
    if tty == "big":
        # T-COV B18：big 目标的增量赋值 = lower_big_binary + assign_to
        # （stage0 stmt_assign.cpp 的 ty->kind == Big 分支）。
        sym: str = op[0:len(op) - 1]
        rfn: str = big_bin_rt(sym)
        cur1: int = aug_read(m, f, env, tg)
        rv1: int = gen_expr(m, f, env, val)
        cur1 = coerce(m, f, cur1, "big", "big")
        rv1 = coerce(m, f, rv1, vty, "big")
        rty1: str = "big"
        if sym == "/":
            rty1 = IR_FLOAT
        rbig: int = e_call_rt(m, f, rfn, rty1, [cur1, rv1])
        if rty1 == "big":
            rc_temp_push(m, f, rbig)
        gen_assign_to(m, f, env, tg, rbig, rty1)
        return
    if (ty_is_cls(tty) or ty_is_cls(vty) or
            pymodcls_is_ty(tty) or pymodcls_is_ty(vty)):
        # 类实例目标的增量赋值（stage0 lower_aug_assign 的 cls_involved
        # 分支）：__i<op>__ 优先、其次正向 dunder、最后右侧反射版；结果按普通
        # 赋值写回目标（目标槽可能按 join 口径退化成 unknown）。
        da: list[str] = gen_dunder_aug(m, f, env, tg, tty, val, vty, op)
        if da:
            rv_aug: int = int(da[0])
            rt_aug: str = da[1]
            aug_dunder_retype(m, f, env, tg, tty, rt_aug)
            gen_assign_to(m, f, env, tg, rv_aug, rt_aug)
            return
    if tty != IR_INT and not is_fixed_wide_ty(tty):
        unsup("augassign on " + tty)
    if vty != IR_INT and vty != IR_BOOL and vty != "unknown" and not is_fixed_wide_ty(vty):
        unsup("augassign rhs type " + vty)
    cur: int = gen_expr(m, f, env, tg)
    rv: int = gen_expr(m, f, env, val)
    # stage0 数值域 tail：两侧按目标类型 coerce（unknown 直通、float→int 发
    # convert），再发 bin（结果类型 = 目标类型）。
    # 定宽整数（u64 等）目标按自身类型收发（stage0 is_int_kind 分支含 u64）。
    nty: str = tty
    cur = coerce(m, f, cur, tty, nty)
    rv = coerce(m, f, rv, vty, nty)
    r: int = e_bin_ty(m, f, aug_bin_kind(op), nty, cur, rv)
    gen_assign_to(m, f, env, tg, r, nty)

def gen_stmts(m: IrMod, f: IrFn, env: Env, stmts: list[Node]) -> None:
    i: int = 0
    while i < len(stmts):
        gen_stmt(m, f, env, stmts[i])
        i += 1

def narrow_opt_exc(m: IrMod, env: Env, cond: Node) -> list[str]:
    # R-COV：x is None / x is not None 对可选异常变量（Exception | None）的
    # 窄化（stage0 typecheck 的流敏感窄化子集）：then/else 各给一个类型。
    # 返回 [name, ty_then, ty_else]；不适用返回空表。
    if cond.kind != "CMP" or len(cond.labels) != 1 or len(cond.kids) != 2:
        return []
    op: str = cond.labels[0]
    if op not in ("is", "is not"):
        return []
    a: Node = cond.kids[0]
    b: Node = cond.kids[1]
    nm: str = ""
    other: Node = Node()
    if is_name_expr(a):
        nm = head_args(a.head)
        other = b
    elif is_name_expr(b):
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
