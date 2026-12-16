# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_op_method_a.py —— R74 从 lower_op_method.py 尾段切出（原行 1189-1211：
# 全局空容器洞细化 refine_* 助手；纯文本切片，<=1200 行硬限）。
# 顺序契约：lower_op_method.py → lower_op_method_a.py → lower_call_b.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──


# R89：扁平异常类值当构造器（E = ValueError; E("x") / M = MyErr; M("x")）。
# stage0 lower/call.cpp 的 ExcClassValueNew(Args)：先求值类对象，再按位置实参
# 逐个 convert_to(str)（多实参走 list[str] + *_args 入口），结果为扁平异常值
# （静态类型 = 类名，is_exc_value_ty 可识别），新堆值进临时栈。
def gen_exc_class_value_ctor(m: IrMod, f: IrFn, env: Env, n: Node, en: str) -> int:
    fk: list[Node] = maybe_grp(n, "func:")
    cv: int = gen_expr(m, f, env, fk[0])
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 1:
        avail: int = e_call_rt(m, f, "pa_list_new", "list[str]",
                              [e_const_int(m, f, len(args)),
                               e_const_int(m, f, 1)])
        rc_temp_push(m, f, avail)
        i: int = 0
        while i < len(args):
            aty: str = expr_type(m, env, args[i])
            av: int = gen_expr(m, f, env, args[i])
            sm: int = convert_to_str(m, f, av, aty)
            rc_inc(m, f, sm)
            e_call_rt_void(m, f, "pa_list_append",
                           [avail, sm, e_const_int(m, f, 1)])
            i += 1
        r: int = e_call_rt(m, f, "pa_exc_class_value_new_args", en, [cv, avail])
        rc_temp_push(m, f, r)
        return r
    msg: int = e_const_int(m, f, 0)
    if len(args) == 1:
        aty2: str = expr_type(m, env, args[0])
        av2: int = gen_expr(m, f, env, args[0])
        msg = convert_to_str(m, f, av2, aty2)
    r2: int = e_call_rt(m, f, "pa_exc_class_value_new", en, [cv, msg])
    rc_temp_push(m, f, r2)
    return r2


def refine_expr(m: IrMod, env: Env, n: Node) -> None:
    # 表达式侧的空 list 全局细化证据：
    #   * g.append(x) / g.insert(i, x) / g.extend(list[T])
    #   * 把 g 作为实参传给形参类型已知为 list[T] 的用户函数。
    k: str = n.kind
    if k == "CALL":
        fk: list[Node] = grp(n, "func:")
        args: list[Node] = maybe_grp(n, "args:")
        if len(fk) == 1:
            fn0: Node = fk[0]
            if fn0.kind == "BIN" and fn0.head[0:11] == "Attribute(.":
                recv: Node = fn0.kids[0]
                if recv.kind == "LEAF" and recv.head[0:5] == "Name(":
                    gn: str = head_args(recv.head)
                    gi: int = gfind(m, gn)
                    if (gi >= 0 and m.globals_t[gi][0:5] == "list[" and
                            idx_in_list(m.globals_n[gi], EMPTY_GLOB_NAMES) >= 0):
                        # R73 P0：空 list 洞的 append 证据链式收集（首条证据填完后
                        # 仍要看到后续冲突证据 → 退化成 list[unknown]）。
                        attr: str = method_attr_name(fn0)
                        et: str = ""
                        if attr == "append" and len(args) >= 1:
                            et = expr_type(m, env, args[0])
                        elif attr == "insert" and len(args) >= 2:
                            et = expr_type(m, env, args[1])
                        elif attr == "extend" and len(args) >= 1:
                            at: str = expr_type(m, env, args[0])
                            if at[0:5] == "list[":
                                et = at[5:len(at) - 1]
                        refine_gelem(m, env, gi, et)
                    elif (gi >= 0 and m.globals_t[gi][0:5] == "dict[" and
                          method_attr_name(fn0) == "update" and len(args) >= 1):
                        # R61 T-COV B14：空 dict 全局经 g.update({...}) 细化键/值
                        # 类型（stage0 typecheck 按 update 字面量实参填洞）。
                        au: str = dict_literal_ty(m, env, args[0])
                        if au[0:5] == "dict[":
                            refine_gdict(m, env, gi, dict_key_ty(au), dict_val_ty(au))
            elif fn0.kind == "LEAF" and fn0.head[0:5] == "Name(":
                cnf: str = head_args(fn0.head)
                fi: int = fn_find(m, cnf)
                if fi > 0:
                    pt: list[str] = m.fn_params[fi - 1]
                    ai: int = 0
                    while ai < len(pt) and ai < len(args):
                        ag: Node = args[ai]
                        if ag.kind == "LEAF" and ag.head[0:5] == "Name(" and pt[ai][0:5] == "list[":
                            gia: int = gfind(m, head_args(ag.head))
                            if gia >= 0:
                                refine_gelem(m, env, gia, pt[ai][5:len(pt[ai]) - 1])
                        ai += 1
    i: int = 0
    while i < len(n.kids):
        refine_expr(m, env, n.kids[i])
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            refine_expr(m, env, gk[ii])
            ii += 1
        j += 1


def refine_stmts(m: IrMod, env: Env, stmts: list[Node]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign" or h[0:10] == "AugAssign(":
                vals: list[Node] = maybe_grp(st, "value:")
                vt: str = ""
                if len(vals) == 1:
                    vt = expr_type(m, env, vals[0])
                    # `b = []` 自身不是细化证据（expr_type 的默认 int 只表示
                    # 「洞未被填」）；重绑定成具体列表字面量才是证据。
                    if is_empty_list_lit(vals[0]) == 1:
                        vt = ""
                j: int = 0
                while j < len(st.groups):
                    lab: str = st.groups[j].label
                    if lab == "target:" and len(vt) > 0:
                        tg: Node = st.groups[j].kids[0]
                        if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
                            gi2: int = gfind(m, head_args(tg.head))
                            if gi2 >= 0 and vt[0:5] == "list[":
                                refine_gelem(m, env, gi2, vt[5:len(vt) - 1])
                        elif tg.kind == "BIN" and tg.head == "Subscript" and len(tg.kids) == 2:
                            base: Node = tg.kids[0]
                            if base.kind == "LEAF" and base.head[0:5] == "Name(":
                                gid: int = gfind(m, head_args(base.head))
                                refine_gelem(m, env, gid, vt)
                                if gid >= 0 and len(vt) > 0 and m.globals_t[gid][0:5] == "dict[":
                                    ktd: str = expr_type(m, env, tg.kids[1])
                                    # d[key] = d 不是值域的新证据，只收集键类型。
                                    if vals[0].kind == "LEAF" and vals[0].head == base.head:
                                        refine_gdict(m, env, gid, ktd, "")
                                    else:
                                        refine_gdict(m, env, gid, ktd, vt)
                    refine_expr(m, env, st.groups[j].kids[0])
                    j += 1
            else:
                j = 0
                while j < len(st.groups):
                    refine_expr(m, env, st.groups[j].kids[0])
                    j += 1
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                lab2: str = st.groups[j].label
                if lab2 == "body:" or lab2 == "orelse:":
                    refine_stmts(m, env, st.groups[j].kids)
                else:
                    refine_expr(m, env, st.groups[j].kids[0])
                j += 1
        elif k == "WHILE":
            refine_expr(m, env, grp(st, "cond:")[0])
            refine_stmts(m, env, grp(st, "body:"))
            og3: list[Node] = maybe_grp(st, "orelse:")
            if len(og3) > 0:
                refine_stmts(m, env, og3)
        elif k == "FOR":
            refine_expr(m, env, grp(st, "target:")[0])
            refine_expr(m, env, grp(st, "iter:")[0])
            # R56 covunk：模块级 for 的循环变量全局在 infer 期按**未细化**的
            # list[unknown] 记成 unknown；此处洞证据细化后再按迭代源元素类型回填
            # （stage0 typecheck 的模块循环变量类型口径）。
            tgf0: Node = grp(st, "target:")[0]
            if tgf0.kind == "LEAF" and tgf0.head[0:5] == "Name(":
                gif0: int = gfind(m, head_args(tgf0.head))
                if (gif0 >= 0 and m.globals_t[gif0] == "unknown" and
                        for_hole_has(head_args(tgf0.head)) == 1):
                    ityf0: str = expr_type(m, env, grp(st, "iter:")[0])
                    etyf0: str = ""
                    if ty_is_list_ty(ityf0) == 1:
                        if list_inner_ty(ityf0) != "unknown":
                            etyf0 = list_inner_ty(ityf0)
                    elif ityf0 == IR_STR:
                        etyf0 = IR_STR
                    elif ityf0 == "bytes":
                        etyf0 = IR_INT
                    if etyf0 != "":
                        m.globals_t[gif0] = etyf0
                        env.set(head_args(tgf0.head), etyf0)
            refine_stmts(m, env, grp(st, "body:"))
            og4: list[Node] = maybe_grp(st, "orelse:")
            if len(og4) > 0:
                refine_stmts(m, env, og4)
        elif k == "TRY":
            refine_stmts(m, env, grp(st, "body:"))
            j = 0
            while j < len(st.groups):
                lab3: str = st.groups[j].label
                if lab3[0:7] == "except " or lab3 == "finally:":
                    refine_stmts(m, env, st.groups[j].kids)
                j += 1
            refine_stmts(m, env, st.elsebody)
        elif k == "WITH":
            j = 0
            while j < len(st.kids):
                refine_expr(m, env, st.kids[j])
                j += 1
            j = 0
            while j < len(st.groups):
                refine_stmts(m, env, st.groups[j].kids)
                j += 1
        elif k == "FUNCDEF" or k == "CLASSDEF":
            pass
        else:
            j = 0
            while j < len(st.groups):
                refine_expr(m, env, st.groups[j].kids[0])
                j += 1
            # ExprStmt / Return / Raise 这类语句的表达式在 kids 里（parser
            # 的 BIN 语句节点），也要走一遍细化证据扫描。
            j = 0
            while j < len(st.kids):
                refine_expr(m, env, st.kids[j])
                j += 1
        i += 1


# A mixed, unannotated list can still have a closed receiver family. Count
# every reference, not just writes recognized by the ordinary hole pass.
class ReceiverFamily:
    def __init__(self, name: str) -> None:
        self.name: str = name
        self.classes: list[int] = []
        self.item: str = ""
        self.method: str = ""
        self.references: int = 0
        self.allowed: int = 0
        self.container: str = ""
        self.inside: int = 0
        self.valid: int = 1


def family_scan(info: ReceiverFamily, n: Node, receiver: int) -> None:
    if info.valid == 0:
        return
    if n.kind == "LEAF":
        if n.head == "Name(" + info.name + ")":
            info.references += 1
        if n.head in ["Name(setattr)", "Name(delattr)", "Name(globals)", "Name(exec)", "Name(eval)"]:
            info.valid = 0
        return
    if len(n.patterns) != 0 or len(n.imp_names) != 0:
        info.valid = 0
        return
    if n.kind == "CLASSDEF" and head_args(n.head) == info.name:
        info.valid = 0
        return
    if n.kind == "FUNCDEF":
        # Function bodies may capture a global. Parameters shadow it, but
        # defaults and decorators do not. Do not infer from calls in a closure.
        if head_args(n.head) == info.name:
            info.valid = 0
            return
        for arg in n.defaults:
            family_scan(info, arg, receiver)
        for kwarg in n.kw_defaults:
            family_scan(info, kwarg, receiver)
        for decorator in n.dec_exprs:
            family_scan(info, decorator, receiver)
        for param in n.args_info:
            if param.name == info.name:
                return
        for section in n.groups:
            for nested in section.kids:
                family_scan(info, nested, 2)
        return
    if n.kind == "LABELED" and n.head == "Assign":
        for side in n.groups:
            if side.label == "target:":
                for place in side.kids:
                    if place.head[0:11] == "Attribute(." and place.kids[0].kind == "LEAF" and cls_find(head_args(place.kids[0].head)) >= 0:
                        info.valid = 0
                        return
    if n.kind == "FOR" and receiver == 1:
        if grp(n, "iter:")[0].head == "Name(" + info.container + ")":
            info.inside = 1
            for loop_stmt in grp(n, "body:"):
                family_scan(info, loop_stmt, receiver)
            info.inside = 0
            for tail in maybe_grp(n, "orelse:"):
                family_scan(info, tail, receiver)
            return
    if n.kind == "FOR" and receiver == 0:
        it: Node = grp(n, "iter:")[0]
        if it.head == "Name(" + info.name + ")":
            tgt: Node = grp(n, "target:")[0]
            if info.item != "" or tgt.kind != "LEAF" or tgt.head[0:5] != "Name(":
                info.valid = 0
                return
            info.item = head_args(tgt.head)
            info.allowed += 1
    if receiver != 2 and n.kind == "CALL":
        attr: Node = grp(n, "func:")[0]
        if attr.kind == "BIN" and attr.head[0:11] == "Attribute(." and len(attr.kids) == 1:
            if attr.kids[0].head == "Name(" + info.name + ")":
                args: list[Node] = maybe_grp(n, "args:")
                method: str = method_attr_name(attr)
                if call_has_keywords(n) == 1:
                    info.valid = 0
                    return
                if receiver == 1:
                    if info.inside == 0 or len(args) != 0 or (info.method != "" and info.method != method):
                        info.valid = 0
                        return
                    info.method = method
                else:
                    if method != "append" or len(args) != 1 or args[0].kind != "CALL":
                        info.valid = 0
                        return
                    ctor: Node = grp(args[0], "func:")[0]
                    if ctor.kind != "LEAF" or ctor.head[0:5] != "Name(":
                        info.valid = 0
                        return
                    ci: int = cls_find(head_args(ctor.head))
                    if ci < 0:
                        info.valid = 0
                        return
                    if ci not in info.classes:
                        info.classes.append(ci)
                info.allowed += 1
    for kid in n.kids:
        family_scan(info, kid, receiver)
    for group in n.groups:
        for child in group.kids:
            family_scan(info, child, receiver)
    for extra in n.elsebody:
        family_scan(info, extra, receiver)
    for dec in n.dec_exprs:
        family_scan(info, dec, receiver)
    for exc in n.exc_types:
        family_scan(info, exc, receiver)


def family_common_base(ids: list[int], method: str) -> int:
    # Only local single-inheritance layouts with identical virtual ABI.
    base: int = ids[0]
    for cid in ids:
        while base >= 0 and cls_sub_of(cid, base) == 0:
            base = CLASSES[base].base_cid
        if base < 0:
            return -1
    slot: int = cls_lk_slot(CLASSES[base], method)
    if slot < 0 or cls_lk_ret(CLASSES[base], method) != "int":
        return -1
    for child_id in ids:
        for parent in CLASSES[child_id].mro:
            if parent < 0:
                return -1
            cl: Cls = CLASSES[parent]
            if (len(cl.bases) > 1 or len(cl.ext_bases) > 0 or cl.modcls_base != 0 or
                    cl.needs_dict == 1 or cl.is_enum == 1 or cl.is_exc == 1 or len(cl.dec_nodes) != 0):
                return -1
            if (method in cl.fields or method in cl.class_attrs or "__getattribute__" in cl.methods or
                    "__getattr__" in cl.methods or "__new__" in cl.methods or "__setattr__" in cl.methods):
                return -1
            if parent != base and cls_sub_of(parent, base) == 0:
                continue
            mi: int = cls_lk_find(cl, method)
            if mi < 0 or cl.lk_slots[mi] != slot or cl.lk_kinds[mi] != 0 or cl.lk_rets[mi] != "int":
                return -1
            if len(cl.lk_ptys[mi]) != 1 or cl.lk_owner[mi] < 0 or cl.lk_own[mi] < 0:
                return -1
            owner: Cls = CLASSES[cl.lk_owner[mi]]
            idx: int = cl.lk_own[mi]
            if owner.method_gen[idx] != 0 or len(owner.method_defs[idx].dec_exprs) > 0:
                return -1
            if meth_simple(owner.method_meta[idx]) == 0 or is_class_factory_method(owner.method_defs[idx]) == 1:
                return -1
    return base


def refine_receiver_lists(m: IrMod, env: Env, body: list[Node]) -> None:
    if m.identity.entry == 0 or len(CLASSES) < 2 or len(MIXED_GLOB_NAMES) == 0:
        return
    for st in body:
        if st.kind != "LABELED" or st.head != "Assign" or len(st.groups) != 2:
            continue
        left: Node = grp(st, "target:")[0]
        if left.kind != "LEAF" or left.head[0:5] != "Name(" or is_empty_list_lit(grp(st, "value:")[0]) == 0:
            continue
        name: str = head_args(left.head)
        if mixed_glob_has(name) == 0 or env_ann_has(env, name) == 1:
            continue
        gi: int = gfind(m, name)
        if gi < 0 or m.globals_t[gi] != "list[unknown]":
            continue
        info: ReceiverFamily = ReceiverFamily(name)
        for stmt in body:
            family_scan(info, stmt, 0)
        if info.valid == 0 or info.references != info.allowed + 1 or len(info.classes) < 2 or info.item == "":
            continue
        ti: int = gfind(m, info.item)
        if ti < 0 or m.globals_t[ti] != "unknown" or for_hole_has(info.item) == 0 or env_ann_has(env, info.item) == 1:
            continue
        use: ReceiverFamily = ReceiverFamily(info.item)
        use.container = name
        for line in body:
            family_scan(use, line, 1)
        if use.valid == 0 or use.method == "" or use.references != use.allowed:
            continue
        base: int = family_common_base(info.classes, use.method)
        if base < 0:
            continue
        ty: str = CLASSES[base].name
        m.globals_t[gi] = "list[" + ty + "]"
        m.globals_t[ti] = ty
        env.set(name, m.globals_t[gi])
        env.set(info.item, ty)


def refine_empty_globals(m: IrMod, env: Env, stmts: list[Node]) -> None:
    # 按模块级语句顺序收集 list[unknown] 全局的细化证据（stage0 typecheck 的
    # 洞回填口径：append/insert/extend 的元素类型、已知 list[T] 形参的实参、
    # 下标写/重绑定的值类型）。无证据时保持 list[unknown]（542_bisect_accept
    # 里 `b = []` 只被未知签名函数消费，stage0 就停在 list[unknown]）。
    refine_stmts(m, env, stmts)


# ── R80：unknown / 联合接收者的动态方法调用（stage0
# src/lower/method/method.cpp 的 lower_dynamic_method_call）────────────
# 接收者静态类型 unknown（Any / 容器元素 / 回调形参）或联合（C | D）时编译期
# 不知道命中哪个类的方法，改由运行期按 MRO 名字表解析槽号并做 2 路单态缓存
# （pa_dyn_resolve_site）。求值顺序与 stage0 一致：接收者先求值，再从左到右
# 求位置实参；float 实参按 unknown 域装箱（pa_any_from_f64），由方法入口
# 包装器（.Ldynw）解盒/装箱，返回统一按 unknown 域接管（rc_temp_push_unknown）。
# 站点号只需模块内唯一（运行期 g_dyn_sites 按站点索引；与 stage0 的
# next_dyn_site_ 同口径）。用单元素全局表做计数器：selfhost 子集只支持
# 值绑定，不依赖 `global` 语句。
DYN_SITE_N: list[int] = [0]


def dyn_site_next() -> int:
    s: int = DYN_SITE_N[0]
    DYN_SITE_N[0] = s + 1
    return s


def dyn_adapter_fn(m: IrMod, argc: int) -> int:
    # 静态转发函数 __pa$dynbound_<argc>(self, a0..a_{argc-1})（stage0
    # Lowerer::dyn_bound_adapter）：统一约定收 unknown 机器字，丢掉 self，
    # 从闭包捕获的 cell[0] 取目标可调用值，按原样转发 a0..；返回 unknown。
    # 附在函数表末尾（与 go 包装同一队列），FuncCode 按该下标发射。
    nm: str = "__pa$dynbound_" + str(argc)
    i: int = 0
    while i < len(m.vt_wrappers):
        if m.vt_wrappers[i].label == nm:
            return m.vt_wrappers[i].idx
        i += 1
    idx: int = m.fn_scan_count + len(m.vt_wrappers)
    wf: IrFn = IrFn(idx, nm, "unknown")
    m.vt_wrappers.append(wf)
    fn_new_block(wf, "entry")
    fn_switch(wf, 0)
    wf.fn_mark = fn_alloc(wf)
    k: int = 0
    while k <= argc:
        s: int = fn_slot_new(wf, "unknown")
        if k == 0:
            wf.slot_names[s] = "self"
        else:
            wf.slot_names[s] = "a" + str(k - 1)
        wf.params.append(s)
        wf.param_ty.append("unknown")
        k += 1
    # 闭包环境槽（入口 %r10 写入）：唯一捕获 = 运行期造的 [目标闭包] cell。
    wf.env_slot = fn_slot_new(wf, "unknown")
    wf.borrow_slots.append(wf.env_slot)
    wf.cap_tys.append("unknown")
    emit_param_prolog(m, wf)
    target: int = env_read(m, wf, 0)
    # float 实参在调用点已按 unknown 域装箱；目标 shim 需要 pa_dyn_argbox=1
    # 才会解盒（与 stage0 适配器内部调用的 dyn_boxed_args 同口径）。后端
    # gen_call_indirect 按函数名前缀 __pa$dynbound_ 在本次间接调用前置位、
    # 调用后复原（保存并清理被继承的 TLS），故这里不发射显式置位指令。
    argv: list[int] = []
    k = 1
    while k <= argc:
        argv.append(e_load_slot(m, wf, wf.params[k], "unknown"))
        k += 1
    res: int = e_call_ind(m, wf, target, "unknown", argv)
    rc_temp_push_unknown(m, wf, res)
    # 返回口径与普通函数 return 一致：unknown 返回 retain 一份，再收临时栈/
    # 释放形参槽，最后 return。
    rc_inc_unknown(m, wf, res)
    if wf.rc_pushes > 0 and wf.fn_mark >= 0:
        rc_cleanup(m, wf, wf.fn_mark)
        wf.fn_mark_used = 1
    release_heap_slots(m, wf)
    e_return(m, wf, res)
    if wf.fn_mark_used == 1:
        insert_fn_mark(wf, m.cur_line)
    return idx


def bound_value_type(cl: Cls, attr: str) -> str:
    # 绑定闭包保存 self；调用方签名只包含其余位置形参。R89：默认值按字面量
    # 编码进形参类型文本（见 method_bound_ptys），间接调用点补默认实参；
    # @staticmethod 值不绑定接收者，@classmethod 值绑定静态类对象。
    mi: int = cls_lk_find(cl, attr)
    if mi < 0:
        unsup("missing instance method: " + attr)
    pt: list[str] = cl.lk_ptys[mi]
    kind: int = cl.lk_kinds[mi]
    own: Cls = CLASSES[cl.lk_owner[mi]]
    j: int = cl.lk_own[mi]
    if cl.lk_rets[mi] == "":
        unsup("unknown bound method result: " + attr)
    if kind == 1:
        return ty_func(method_bound_ptys(own, j, pt, 0), cl.lk_rets[mi])
    if len(pt) < 1 or len(pt) > 6 or dunder_lk_sig_ok(cl, mi, len(pt) - 1) == 0:
        unsup("unsupported bound method signature: " + attr)
    return ty_func(method_bound_ptys(own, j, pt, 1), cl.lk_rets[mi])


def bound_wrapper(m: IrMod, cl: Cls, mi: int, attr: str) -> int:
    # 包装排在已预分配的函数之后。环境只持有一个接收者 cell，
    # 调用时按原槽虚派发，不能再次按名字查询实例字典。
    idx: int = m.fn_scan_count + len(m.vt_wrappers)
    ret: str = cl.lk_rets[mi]
    wf: IrFn = IrFn(idx, "__pa_bound_" + attr + "_" + str(idx), ret)
    m.vt_wrappers.append(wf)
    fn_new_block(wf, "entry")
    fn_switch(wf, 0)
    wf.fn_mark = fn_alloc(wf)
    pt: list[str] = cl.lk_ptys[mi]
    i: int = 1
    while i < len(pt):
        s: int = fn_slot_new(wf, pt[i])
        wf.params.append(s)
        wf.param_ty.append(pt[i])
        i += 1
    wf.env_slot = fn_slot_new(wf, "unknown")
    wf.borrow_slots.append(wf.env_slot)
    wf.cap_tys.append(cl.name)
    # 包装仅转发，不转移实参所有权；方法调用结果原样交还给闭包调用方。
    argv: list[int] = [env_read(m, wf, 0)]
    i = 0
    while i < len(wf.params):
        argv.append(e_load_slot(m, wf, wf.params[i], wf.param_ty[i]))
        i += 1
    res: int = e_vcall(m, wf, cl.lk_slots[mi], ret, argv)
    e_return(m, wf, res)
    insert_fn_mark(wf, m.cur_line)
    return idx


def bound_method_value(m: IrMod, f: IrFn, env: Env, base: Node, ci: int, attr: str) -> int:
    # R89：绑定值分种类 —— staticmethod 取函数地址（无接收者）、classmethod
    # 绑定静态类对象、普通/自定义装饰器方法走单捕获闭包（vtable 槽虚派发）。
    cl: Cls = CLASSES[ci]
    mi: int = cls_lk_find(cl, attr)
    if mi < 0:
        unsup("missing instance method: " + attr)
    kind: int = cl.lk_kinds[mi]
    if kind == 1:
        own: Cls = CLASSES[cl.lk_owner[mi]]
        j: int = cl.lk_own[mi]
        ty0: str = bound_value_type(cl, attr)
        gen_expr(m, f, env, base)
        return e_func_addr(m, f, own.method_fidx[j], ty0)
    if kind == 2:
        return classmethod_value(m, f, env, base, cl, attr, 1)
    ty: str = bound_value_type(cl, attr)
    obj: int = gen_expr(m, f, env, base)
    idx: int = bound_wrapper(m, cl, mi, attr)
    code: int = fn_def(m, f, IR_INT, "func.code f" + str(idx))
    v: int = e_call_rt(m, f, "pa_closure_new", ty, [code, e_const_int(m, f, 1)])
    rc_temp_push(m, f, v)
    rc_inc(m, f, obj)
    cell: int = e_list_new(m, f, [obj], "list[" + cl.name + "]")
    rc_temp_push(m, f, cell)
    rc_inc(m, f, cell)
    e_field_set(m, f, v, 16, cell)
    return v


# ── R89：绑定方法值的默认值编码 / @classmethod 值 / 内建容器方法绑定值 ──
# 类型文本里的默认值记号（紧跟形参类型，空格/逗号/括号安全字符集之外一律
# 百分号 + 4 位十六进制）：
#   =i123 int 字面量；=b1/=b0 bool；=n None；=s... 字符串；=? 有默认值但值未知
# 间接调用点（gen_indirect_value_call）按记号补默认实参（stage0 bind_args 口径）。
BM_SAFE: str = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_./-+"
BM_HEX: str = "0123456789abcdef"


def bm_hex4(v: int) -> str:
    return (BM_HEX[(v >> 12) & 15] + BM_HEX[(v >> 8) & 15] +
            BM_HEX[(v >> 4) & 15] + BM_HEX[v & 15])


def bm_hexval(c: str) -> int:
    return BM_HEX.find(c)


def bm_str_encode(s: str) -> str:
    # 字符串字面量默认值 → 类型文本里的安全记号（避免空格/逗号/引号/括号）。
    out: str = "s"
    i: int = 0
    while i < len(s):
        c: str = s[i]
        if BM_SAFE.find(c) >= 0:
            out = out + c
        else:
            out = out + "%" + bm_hex4(ord(c))
        i += 1
    return out


def bm_str_decode(body: str) -> str:
    out: str = ""
    i: int = 0
    while i < len(body):
        c: str = body[i]
        if c == "%" and i + 4 < len(body):
            hv: int = ((bm_hexval(body[i + 1]) << 12) + (bm_hexval(body[i + 2]) << 8) +
                       (bm_hexval(body[i + 3]) << 4) + bm_hexval(body[i + 4]))
            out = out + chr(hv)
            i += 5
        else:
            out = out + c
            i += 1
    return out


def default_lit_token(n: Node) -> str:
    # 默认实参必须是字面量（int/bool/None/str）；其余 fail-closed（不猜值）。
    if n.kind == "LEAF" and n.head[0:9] == "Constant(":
        inner: str = const_inner(n.head)
        if inner == "None":
            return "n"
        if inner == "True":
            return "b1"
        if inner == "False":
            return "b0"
        if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
            return bm_str_encode(decode_str_inner(inner[1:len(inner) - 1]))
        if (inner.find(".") < 0 and inner.find("e") < 0 and inner.find("big") < 0
                and inner.find("u64") < 0):
            return "i" + inner
    if n.kind == "BIN" and n.head == "UnaryOp(-)":
        sub: str = default_lit_token(n.kids[0])
        if len(sub) > 0 and sub[0] == "i":
            return "i-" + sub[1:len(sub)]
    unsup("bound method default must be a literal")
    return ""


def method_bound_ptys(own: Cls, j: int, pt: list[str], skip0: int) -> list[str]:
    # 绑定后的形参类型表：跳过 receiver（skip0 = 1），把字面量默认值编码进
    # 尾部形参的类型文本。仅关键字/*args/**kwargs 不在绑定值子集里。
    meta: list[int] = own.method_meta[j]
    if meta[1] != 0 or meta[2] != 0 or meta[3] != 0:
        unsup("bound method with keyword-only/varargs: " + own.name)
    dn: Node = own.method_defs[j]
    nd: int = len(dn.defaults)
    total: int = len(pt) - skip0
    if total < 0:
        total = 0
    if nd > total:
        nd = total
    out: list[str] = []
    i: int = skip0
    while i < len(pt):
        rel: int = i - skip0
        t: str = pt[i]
        if rel >= total - nd:
            di: int = rel - (total - nd)
            if di < 0 or di >= len(dn.defaults):
                unsup("bound method default mismatch: " + own.name + "." + own.methods[j])
            out.append(t + "=" + default_lit_token(dn.defaults[di]))
        else:
            out.append(t)
        i += 1
    return out


def ty_param_default(t: str) -> list[str]:
    # 形参类型文本 → [基础类型, 默认值记号]（无默认值记号 = ""）。
    p: int = -1
    q: int = len(t) - 1
    while q >= 0:
        if t[q] == "=":
            p = q
            break
        q -= 1
    if p < 0:
        return [t, ""]
    base: str = t[0:p]
    tok: str = t[p + 1:len(t)]
    if len(tok) == 0:
        return [t, ""]
    c0: str = tok[0]
    if c0 == "?" or c0 == "i" or c0 == "b" or c0 == "s" or tok == "n":
        return [base, tok]
    return [t, ""]


def emit_default_token(m: IrMod, f: IrFn, tok: str, want: str) -> int:
    # 间接调用点补默认实参：按记号发射字面量并 coerce 到形参类型。
    if tok == "n":
        return e_const_none(m, f)
    if tok == "b1" or tok == "b0":
        bv: int = 1
        if tok == "b0":
            bv = 0
        return coerce(m, f, e_const_bool(m, f, bv), IR_BOOL, want)
    c0: str = tok[0]
    if c0 == "i":
        return coerce(m, f, e_const_int(m, f, int(tok[1:len(tok)])), IR_INT, want)
    if c0 == "s":
        return e_const_str(m, f, intern_str(m, bm_str_decode(tok[1:len(tok)])))
    unsup("unsupported default token " + tok)
    return e_const_int(m, f, 0)


def classmethod_value_ty(cl: Cls, mi: int) -> str:
    # @classmethod 绑定值的函数类型（去掉 cls 形参；默认值按字面量编码）。
    own: Cls = CLASSES[cl.lk_owner[mi]]
    j: int = cl.lk_own[mi]
    if cl.lk_rets[mi] == "":
        unsup("unknown classmethod result: " + cl.lk_names[mi])
    return ty_func(method_bound_ptys(own, j, cl.lk_ptys[mi], 1), cl.lk_rets[mi])


def classmethod_wrapper(m: IrMod, own: Cls, fi: int, attr: str, ptys: list[str],
                        ret: str, cls_name: str) -> int:
    # 无捕获转发函数：收绑定后的实参，把静态类对象作为第 0 实参直调声明类的
    # 实现，返回其结果（与 bound_wrapper 同构，但没有 env cell）。
    idx: int = m.fn_scan_count + len(m.vt_wrappers)
    wf: IrFn = IrFn(idx, "__pa_cmbound_" + attr + "_" + str(idx), ret)
    m.vt_wrappers.append(wf)
    fn_new_block(wf, "entry")
    fn_switch(wf, 0)
    wf.fn_mark = fn_alloc(wf)
    i: int = 1
    while i < len(ptys):
        s: int = fn_slot_new(wf, ptys[i])
        wf.slot_names[s] = "a" + str(i - 1)
        wf.params.append(s)
        wf.param_ty.append(ptys[i])
        i += 1
    cg: int = gfind(m, "__pyadamas$class$" + cls_name)
    if cg < 0:
        unsup("class object global missing: " + cls_name)
    argv: list[int] = [e_load_global(m, wf, cg, "type[" + cls_name + "]")]
    i = 0
    while i < len(wf.params):
        argv.append(e_load_slot(m, wf, wf.params[i], wf.param_ty[i]))
        i += 1
    res: int = e_call_direct(m, wf, fi, ret, argv)
    e_return(m, wf, res)
    insert_fn_mark(wf, m.cur_line)
    return idx


def classmethod_value(m: IrMod, f: IrFn, env: Env, base: Node, cl: Cls, attr: str,
                      do_recv: int) -> int:
    # @classmethod 绑定值（stage0 method_value.cpp 的 class_recv 分支）：转发
    # 函数的 cls 实参 = 接收者的**静态类**对象（Base.make / p.make → Base）。
    mi: int = cls_lk_find(cl, attr)
    if mi < 0:
        unsup("class " + cl.name + " has no method " + attr)
    if cl.lk_kinds[mi] != 2:
        unsup("classmethod value kind mismatch: " + attr)
    own: Cls = CLASSES[cl.lk_owner[mi]]
    j: int = cl.lk_own[mi]
    fi: int = own.method_fidx[j]
    if fi < 0:
        unsup("classmethod called before definition: " + attr)
    ty: str = classmethod_value_ty(cl, mi)
    if do_recv == 1:
        gen_expr(m, f, env, base)
    idx: int = classmethod_wrapper(m, own, fi, attr, cl.lk_ptys[mi],
                                   cl.lk_rets[mi], cl.name)
    return e_func_addr(m, f, idx, ty)


def bbm_sig(ty: str, attr: str) -> list[str]:
    # 内建容器/str 方法的绑定值签名：[形参类型..., 返回类型]；空表 = 不建模。
    if ty_is_list_ty(ty) == 1:
        et: str = list_inner_ty(ty)
        if et == "":
            et = "unknown"
        if attr == "append":
            return [et, IR_NONE]
        if attr == "extend":
            return ["list[" + et + "]", IR_NONE]
        if attr == "insert":
            return [IR_INT, et, IR_NONE]
        if attr == "pop":
            return [IR_INT, et]
        if attr == "remove":
            return [et, IR_NONE]
        if attr == "clear" or attr == "reverse" or attr == "sort":
            return [IR_NONE]
        if attr == "copy":
            return ["list[" + et + "]"]
        if attr == "count" or attr == "index":
            return [et, IR_INT]
        return []
    if ty == IR_STR:
        if (attr == "upper" or attr == "lower" or attr == "strip" or
                attr == "lstrip" or attr == "rstrip" or attr == "title" or
                attr == "capitalize" or attr == "casefold"):
            return [IR_STR]
        if attr == "split" or attr == "rsplit":
            return [IR_STR, "list[str]"]
        if attr == "replace":
            return [IR_STR, IR_STR, IR_STR]
        if attr == "startswith" or attr == "endswith":
            return [IR_STR, IR_BOOL]
        if attr == "find" or attr == "rfind" or attr == "count":
            return [IR_STR, IR_INT]
        if attr == "join":
            return ["list[str]", IR_STR]
        return []
    return []


def builtin_bound_fty(ty: str, attr: str) -> str:
    # 内建容器/str 方法作函数值的静态类型（浅层类型面；不支持返回空串）。
    sig: list[str] = bbm_sig(ty, attr)
    if len(sig) == 0:
        return ""
    return ty_func(sig[0:len(sig) - 1], sig[len(sig) - 1])


def bbm_wrapper(m: IrMod, recv_ty: str, attr: str, ptys: list[str], rty: str) -> int:
    # 内建方法绑定值的转发包装：env cell[0] = 接收者；体内用合成 AST 按普通
    # 方法调用口径重新降级一次（gen_call 复用既有 list/str 方法实现）。
    idx: int = m.fn_scan_count + len(m.vt_wrappers)
    wf: IrFn = IrFn(idx, "__pa_bbound_" + attr + "_" + str(idx), rty)
    m.vt_wrappers.append(wf)
    fn_new_block(wf, "entry")
    fn_switch(wf, 0)
    wf.fn_mark = fn_alloc(wf)
    wf.pnames = ["self"]
    i: int = 0
    while i < len(ptys):
        s: int = fn_slot_new(wf, ptys[i])
        wf.slot_names[s] = "a" + str(i)
        wf.params.append(s)
        wf.param_ty.append(ptys[i])
        wf.pnames.append("a" + str(i))
        i += 1
    wf.env_slot = fn_slot_new(wf, "unknown")
    wf.borrow_slots.append(wf.env_slot)
    wf.cap_tys.append(recv_ty)
    rs: int = fn_slot_new(wf, recv_ty)
    wf.slot_names[rs] = "self"
    recv_v: int = env_read(m, wf, 0)
    # 帧记录里「非形参 + 有 store 的堆槽」按 owned 处理（每个出口 release）：
    # 这里槽持有一份自己的引用，与出口释放配平（否则接收者被闭包与出口各减一次）。
    rc_inc(m, wf, recv_v)
    e_store_slot(m, wf, rs, recv_v)
    wenv: Env = Env()
    wenv.set("self", recv_ty)
    i = 0
    while i < len(ptys):
        wenv.set("a" + str(i), ptys[i])
        i += 1
    at_n: Node = mk_bin("Attribute(." + attr + ")", [mk_name("self")])
    args_n: list[Node] = []
    i = 0
    while i < len(ptys):
        args_n.append(mk_name("a" + str(i)))
        i += 1
    call_n: Node = mk_call(at_n, args_n)
    call_n.kind = "CALL"  # 合成调用按 parser 的 CALL 形态（不是 desugar 合成）
    ret_n: Node = mk_bin("Return", [call_n])
    gen_stmt(m, wf, wenv, ret_n)
    if not fn_term(wf):
        e_return(m, wf, -1)
    if wf.fn_mark_used == 1 or (fn_term(wf) == 1 and wf.rc_pushes > 0):
        insert_fn_mark(wf, m.cur_line)
    return idx


def bbm_value(m: IrMod, f: IrFn, env: Env, base: Node, recv_ty: str, attr: str) -> int:
    # 绑定值表示与 bound_method_value 相同：单捕获堆闭包 + env cell[0] = 接收者。
    sig: list[str] = bbm_sig(recv_ty, attr)
    if len(sig) == 0:
        unsup("bound builtin method ." + attr + " on " + recv_ty)
    ptys: list[str] = sig[0:len(sig) - 1]
    rty: str = sig[len(sig) - 1]
    ty: str = ty_func(ptys, rty)
    obj: int = gen_expr(m, f, env, base)
    idx: int = bbm_wrapper(m, recv_ty, attr, ptys, rty)
    code: int = fn_def(m, f, IR_INT, "func.code f" + str(idx))
    v: int = e_call_rt(m, f, "pa_closure_new", ty, [code, e_const_int(m, f, 1)])
    rc_temp_push(m, f, v)
    rc_inc(m, f, obj)
    cell: int = e_list_new(m, f, [obj], "list[" + recv_ty + "]")
    rc_temp_push(m, f, cell)
    rc_inc(m, f, cell)
    e_field_set(m, f, v, 16, cell)
    return v
def callable_member_sig(cl: Cls, attr: str) -> str:
    field: int = cls_field_find(cl, attr)
    if field >= 0 and cls_lk_find(cl, "__getattribute__") < 0:
        ft: str = cl.field_tys[field]
        if ft[0:5] == "func(":
            return ft
        return ""
    return dyn_hook_sig(cl)


def dyn_hook_sig(cl: Cls) -> str:
    hook: str = cls_lk_ret(cl, "__getattribute__")
    if hook == "":
        hook = cls_lk_ret(cl, "__getattr__")
    if hook == "unknown" or hook[0:5] == "func(":
        return hook
    return ""


def call_hook_value(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, ty: str) -> int:
    # 先按属性规则读取，再调用结果；它也可能是不在实例堆索引中的全局函数。
    if ty == "unknown":
        return gen_dyn_unknown_call(m, f, env, n, fn0)
    dynamic: int = bind_dynamic_value(m, f, env, n, fn0, ty)
    if dynamic != -2:
        return dynamic
    sig: list[str] = ty_func_parts(ty)
    if len(sig) == 0 or call_has_keywords(n) == 1:
        unsup("unsupported indirect hook signature")
    result: int = gen_indirect_value_call(m, f, env, n, fn0, "attribute", sig[0:len(sig) - 1], sig[len(sig) - 1])
    rc_method_result(m, f, result, sig[len(sig) - 1])
    return result


def chained_call_type(m: IrMod, env: Env, fn0: Node) -> str:
    if fn0.kind == "BIN" and fn0.head == "Subscript":
        elem: str = expr_type(m, env, fn0)
        return elem if elem[0:5] == "func(" else ""
    if fn0.kind != "CALL":
        return ""
    ty: str = expr_type(m, env, fn0)
    if ty[0:5] == "func(":
        return ty
    target: Node = grp(fn0, "func:")[0]
    if ty == "unknown" and target.kind == "LEAF" and target.head == "Name(getattr)":
        return ty
    return ""


def indirect_ret_type(ty: str) -> str:
    if ty == "unknown":
        return ty
    sig: list[str] = ty_func_parts(ty)
    if len(sig) == 0:
        unsup("not a callable attribute")
    return sig[len(sig) - 1]


def dyn_method_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    # 元数据登记：方法 ABI（默认值/varargs/kwonly/kwargs 的运行期拒绝位）与
    # float 形参/返回包装器；方法调用路径不需要实例字典槽（need_dict=0）。
    dyn_meta_enable(-1, 0)
    args: list[Node] = maybe_grp(n, "args:")
    kw_name: list[str] = []
    kw_node: list[Node] = []
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab[0:8] == "keyword " and lab != "args:":
            if lab == "keyword **:" or len(n.groups[ig].kids) != 1:
                unsup("dynamic method call '" + attr + "' with **kwargs")
            kw_name.append(lab[8:len(lab) - 1])
            kw_node.append(n.groups[ig].kids[0])
        ig += 1
    if len(kw_name) > 0:
        # stage0 lower_dynamic_method_call 的关键字分支：接收者先求值，位置
        # 实参、关键字值从左到右，统一进 list[unknown]（float 装箱），关键字
        # 名用 0x1f 分隔；运行期 pa_dyn_call_kw 按原生方法形参名表绑定。
        recv0: Node = fn0.kids[0]
        self_v0: int = gen_expr(m, f, env, recv0)
        self_v0 = coerce(m, f, self_v0, expr_type(m, env, recv0), "unknown")
        all_nodes: list[Node] = []
        i0: int = 0
        while i0 < len(args):
            all_nodes.append(args[i0])
            i0 += 1
        i0 = 0
        while i0 < len(kw_node):
            all_nodes.append(kw_node[i0])
            i0 += 1
        vals: list[int] = []
        vfresh: list[int] = []
        i0 = 0
        while i0 < len(all_nodes):
            a: Node = all_nodes[i0]
            aty: str = expr_type(m, env, a)
            av: int = gen_expr(m, f, env, a)
            if aty == IR_FLOAT:
                av = e_call_rt(m, f, "pa_any_from_f64", "unknown", [av])
                rc_temp_push_unknown(m, f, av)
                fresh_add(f, av)
            else:
                av = coerce(m, f, av, aty, "unknown")
            if fresh_take(f, av) == 1:
                vfresh.append(av)
            elif is_heap(aty) == 1:
                rc_inc(m, f, av)
            elif aty == "unknown" or ty_union_domain(aty) == 1:
                rc_inc_unknown(m, f, av)
            vals.append(av)
            i0 += 1
        lst: int = e_list_new(m, f, vals, "list[unknown]")
        rc_temp_push(m, f, lst)
        i0 = 0
        while i0 < len(vfresh):
            rc_temp_take(m, f, vfresh[i0])
            i0 += 1
        kjoin: str = ""
        i0 = 0
        while i0 < len(kw_name):
            if i0 > 0:
                kjoin += chr(31)
            kjoin += kw_name[i0]
            i0 += 1
        npos: int = e_const_int(m, f, len(args))
        nkw: int = e_const_int(m, f, len(kw_name))
        namev0: int = e_const_str(m, f, intern_str(m, attr))
        knv: int = e_const_str(m, f, intern_str(m, kjoin))
        r0: int = e_call_rt(m, f, "pa_dyn_call_kw", "unknown",
                            [self_v0, namev0, npos, nkw, lst, knv])
        rc_temp_push_unknown(m, f, r0)
        return r0
    # Python 求值顺序：接收者先求值（stage0 的 VReg self = expr(*at.value)）。
    recv: Node = fn0.kids[0]
    self_v: int = gen_expr(m, f, env, recv)
    self_v = coerce(m, f, self_v, expr_type(m, env, recv), "unknown")
    argvs: list[int] = []
    i: int = 0
    while i < len(args):
        a: Node = args[i]
        if a.kind == "BIN" and a.head == "Starred":
            unsup("dynamic method call '" + attr + "' with *args expansion")
        aty: str = expr_type(m, env, a)
        if aty == "unknown" or ty_union_domain(aty) == 1:
            # stage0：被调签名未知，实参静态类型必须可知（float 需要装箱），
            # 否则运行期无法按值种类分派；fail-closed。
            unsup("dynamic method call '" + attr + "' needs a statically-known argument type")
        av: int = gen_expr(m, f, env, a)
        av = coerce(m, f, av, aty, "unknown")
        argvs.append(av)
        i += 1
    sitev: int = e_const_int(m, f, dyn_site_next())
    namev: int = e_const_str(m, f, intern_str(m, attr))
    argc: int = e_const_int(m, f, len(args))
    # 兜底适配器（实例 dict / __getattr__ 取到的已绑定可调用值）：实参数
    # <= 5（统一调用约定只有 6 个整型寄存器，含 self）；超过时传 0，运行期
    # 在该路径报清晰 TypeError，不会按错位寄存器静默错值。
    adap: int = e_const_int(m, f, 0)
    if len(args) <= 5:
        adap = fn_def(m, f, IR_INT, "func.code f" + str(dyn_adapter_fn(m, len(args))))
    clos: int = e_call_rt(m, f, "pa_dyn_resolve_site", "unknown",
                          [sitev, self_v, namev, argc, adap])
    # 站点统一约定：self 排第 0 个实参（未绑定方法体需要它）。
    call_args: list[int] = [self_v]
    i = 0
    while i < len(argvs):
        call_args.append(argvs[i])
        i += 1
    res: int = e_call_ind(m, f, clos, "unknown", call_args)
    rc_temp_push_unknown(m, f, res)
    return res


def str_affix_tuple(m: IrMod, f: IrFn, env: Env, fn0: Node, args: list[Node],
                    ret: str, op: int, attr: str) -> int:
    # R86：str.startswith/endswith(tuple) —— 静态定长 tuple 逐项发射单串
    # str 方法（op 14/15）再做布尔或；空 tuple 直接 False。元素类型必须都是
    # str（CPython 对非 str 元素首个命中前不报错，逐项 str 检查等价）；变长
    # tuple 的元素个数运行期才定，本轮 fail-closed。
    aty: str = ty_opt_strip(expr_type(m, env, args[0]))
    if aty == "tuple":
        # 裸 tuple 注解的元素域未知（空 tuple 字面量是 tuple[]），不能按空处理。
        unsup("method ." + attr + " untyped tuple argument")
    etys: list[str] = tuple_elem_tys(aty)
    i: int = 0
    while i < len(etys):
        if etys[i] == "...":
            unsup("method ." + attr + " variadic tuple argument")
        if etys[i] != IR_STR:
            unsup("method ." + attr + " tuple element type " + etys[i])
        i += 1
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    tv: int = gen_expr(m, f, env, args[0])
    res: int = e_const_bool(m, f, 0)
    i = 0
    while i < len(etys):
        ev: int = e_index_get(m, f, tv, e_const_int(m, f, i), IR_STR)
        bv: int = emit_str_method(m, f, recv, op, ret, ev, -1, -1)
        res = e_bin_ty(m, f, "or", IR_BOOL, res, bv)
        i += 1
    return res
