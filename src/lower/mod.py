# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_mod.py ——语句降级（try/for/函数/类/全局扫描；从原 lower_mod.py 切出第一段）。
# 顺序契约：lower_stmt.py → lower_mod.py → lower_mod2.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# ── B06：类对象值模型（stage0 need_class_obj / ClassObj 值面）──────────
def cls_val_used_list(ns: list[Node], cname: str) -> int:
    i: int = 0
    while i < len(ns):
        if cls_val_used(ns[i], cname) == 1:
            return 1
        i += 1
    return 0


def cls_val_used(n: Node, cname: str) -> int:
    # 类名在**值位置**出现 = stage0 typecheck 的 value_used（need_class_obj）。
    # 跳过注解组（类型注解里的类名不是值）与 class 的基类表（cls_used_as_base 口径）。
    if n.kind == "LEAF" and n.head == "Name(" + cname + ")":
        return 1
    if len(n.dec_exprs) > 0 and cls_val_used_list(n.dec_exprs, cname) == 1:
        return 1
    if n.kind == "CLASSDEF":
        return cls_val_used_list(grp(n, "body:"), cname)
    i: int = 0
    while i < len(n.groups):
        lab: str = n.groups[i].label
        if lab.startswith("annotation:") or lab.startswith("returns:"):
            i += 1
            continue
        if cls_val_used_list(n.groups[i].kids, cname) == 1:
            return 1
        i += 1
    return cls_val_used_list(n.kids, cname)


def gen_class_decos(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # 类装饰器：stage0 class_lower 的 need_class_obj 分支——类对象构造后按
    # 从下到上顺序调用装饰器，结果经隐藏全局 __pyadamas$classdeco$C 回写类值。
    cn: str = head_args(n.head)
    ci0: int = cls_find(cn)
    if ci0 < 0 or len(CLASSES[ci0].dec_nodes) == 0:
        return
    dgi: int = gfind(m, "__pyadamas$classdeco$" + cn)
    if dgi < 0:
        unsup("classdeco global missing: " + cn)
    decs: list[Node] = CLASSES[ci0].dec_nodes
    i: int = len(decs) - 1
    val: int = -1
    while i >= 0:
        dn: Node = decs[i]
        fi: int = -1
        dnm: str = ""
        if is_name_expr(dn):
            dnm = head_args(dn.head)
            fi = fn_find(m, dnm)
        if fi <= 0:
            # from-import 的模块函数作类装饰器（`@unique`；stage0
            # class_lower：装饰器求值后按「一个实参 = 类对象」调用）。
            fr0: int = pymod_from_row(dnm)
            if fr0 >= 0 and PY_FROM_KIND[fr0] == 1:
                val = pymod_deco_call(m, f, fr0, dgi)
                i -= 1
                continue
            unsup("class decorator must be a module-level function")
        # stage0 逐个求值装饰器表达式（加载函数值；call.direct 后该 vreg 不再用）。
        gen_expr(m, f, env, dn)
        arg0: int = e_load_global(m, f, dgi, "unknown")
        rty: str = "unknown"
        if fi - 1 < len(m.fn_info) and m.fn_info[fi - 1].abi_return != "":
            rty = m.fn_info[fi - 1].abi_return
        res: int = e_call_direct(m, f, m.fn_expected[fi - 1], rty, [arg0])
        rc_temp_push_unknown(m, f, res)
        store_global_src(m, f, dgi, res, "unknown")
        val = res
        i -= 1
    # P0：装饰器链结果存类全局（stage0 store_global 口径：unknown 源走
    # rc_inc_unknown/rc_dec_unknown；class 全局此时才登记，全局编号顺序同 stage0）。
    rc_inc_unknown(m, f, val)
    cgi: int = gadd(m, "__pyadamas$class$" + cn, "type[" + cn + "]")
    oldv: int = e_load_global(m, f, cgi, "type[" + cn + "]")
    e_store_global_raw(m, f, cgi, val)
    rc_dec_unknown(m, f, oldv)


def class_val_ty(m: IrMod, env: Env, n: Node) -> str:
    # B06：表达式静态类型是类对象值（type[C]）时返回该文本；否则 ""。
    # 名字、元组下标（如 sys.exc_info()[0]）均可能得到已知类对象。
    if n.head == "Subscript":
        item_ty: str = expr_type(m, env, n)
        if item_ty.startswith("type["):
            return item_ty
    if is_name_expr(n):
        nm: str = head_args(n.head)
        if is_exc_name(nm) and env.find(nm) < 0:
            return "type[" + nm + "]"
        if cls_find(nm) >= 0 and (gfind(m, "__pyadamas$class$" + nm) >= 0 or CLASSES[cls_find(nm)].is_exc == 1):
            return "type[" + nm + "]"
        t: str = ""
        vi: int = env.find(nm)
        if vi >= 0:
            t = env.tys[vi]
        else:
            gi: int = gfind(m, nm)
            if gi >= 0:
                t = m.globals_t[gi]
        if t != "":
            t = ty_opt_strip(t)
            if t[0:5] == "type[":
                return t
    return ""


def class_ref_name(m: IrMod, env: Env, n: Node) -> str:
    # B06：issubclass 目标的用户类名（静态类名或类对象值）；"" = 非用户类。
    if is_name_expr(n):
        nm: str = head_args(n.head)
        if cls_find(nm) >= 0:
            return nm
    cvt: str = class_val_ty(m, env, n)
    if cvt != "":
        return cvt[5:len(cvt) - 1]
    return ""


def gen_stmt(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    # 语句级临时栈水位（stage0 cpp-final:src/lower/stmt.cpp）：先分配 mark vreg；语句结束若
    # 临时栈净 push 数变了才发 %m = call.rt pa_rc_mark() + cleanup(m)，否则删。
    m.cur_line = n.line
    m.expr_line = n.line
    if f.is_coro == 1:
        gen_stmt_coro_hook(m, f, env, n)
        return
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

def is_empty_list_lit(n: Node) -> bool:
    if n.kind == "SEQ" and n.head == "List" and len(n.kids) == 0:
        return True
    return False

def is_int_const_leaf(n: Node) -> bool:
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        return False
    inner: str = const_inner(n.head)
    if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
        return False
    if inner in ("True", "False", "None"):
        return False
    if inner.startswith("big ") or len(inner) > 3 and inner.endswith("u64"):
        return False
    if inner.find(".") >= 0 or inner.find("e") >= 0:
        return False
    return True

def is_neg_int_const_leaf(n: Node) -> bool:
    # B02：-整型字面量（stage0 的 UnaryOp(USub) 形态）：期望定宽时 un.neg
    # 取期望宽度发射（456 的 `d: i16 = -12345` 口径）。
    if n.kind == "BIN" and n.head[0:8] == "UnaryOp(" and len(n.kids) == 1:
        if head_args(n.head) == "-" and is_int_const_leaf(n.kids[0]):
            return True
    return False

def is_big_typed_lit(n: Node) -> bool:
    # stage0 accept_literal_into 目标 Big 的形态：普通整型字面量，或一元 +/- 的
    # 整型字面量（一元节点被定型为 big、操作数仍是 int）。
    # T-COV：u64 大字面量（如 2**63）在 big 标注下也是 typed literal
    # （stage0 按无符号值改写为 CK::Big → const.big）。
    if is_int_const_leaf(n):
        return True
    if is_u64_const_leaf(n):
        return True
    if n.kind == "BIN" and n.head[0:8] == "UnaryOp(":
        op: str = head_args(n.head)
        if op in ("-", "+"):
            if len(n.kids) == 1 and is_int_const_leaf(n.kids[0]):
                return True
    return False

def gen_empty_list_want(m: IrMod, f: IrFn, want: str) -> int:
    # stage0 typed_literal：空 list 字面量按标注构造（list.new{} ; list[T]）。
    v: int = e_list_new(m, f, [], want)
    rc_temp_push(m, f, v)
    return v

def gen_list_typed_literal(m: IrMod, f: IrFn, env: Env, n: Node, want: str) -> int:
    # stage0 AnnAssign 的 typed literal（stmt.cpp lower_list_like(want)）——
    # 非空 list 字面量在「目标存储类型与字面量同容器种类」时按 want 构造：
    # 元素按 want 的元素类型 coerce，容器类型用 want（不是字面量自身推出的类型）。
    # 典型：`h: list = [1, 2]` 的 want=list[unknown]（裸 list 注解的洞），
    # 元素 int→unknown 是直通；`x: list[float] = [1, 2]` 元素 int→float 发 convert。
    et: str = want[5:len(want) - 1]
    vals: list[int] = []
    fresh_vals: list[int] = []
    ex_l: str = m.expect
    i: int = 0
    while i < len(n.kids):
        if n.kids[i].kind == "SEQ" and n.kids[i].head == "List":
            m.expect = et
        else:
            m.expect = ex_l
        ety: str = expr_type(m, env, n.kids[i])
        ev: int = gen_expr(m, f, env, n.kids[i])
        rty: str = et
        if et == "unknown":
            # stage0 coerce(x, unknown)：float→unknown 要 CPYFLOAT 装盒（push_temp
            # any_heap = 保守 temp + fresh，容器构造 take 走这份引用）；0.953：
            # None/bool 走规范单例盒；其余是机器字直通，vreg 的静态类型保持
            # 元素原类型。
            if ety == IR_FLOAT:
                ev = e_call_rt(m, f, "pa_any_from_f64", "unknown", [ev])
                rc_temp_push_unknown(m, f, ev)
                fresh_add(f, ev)
                # 装盒后 vreg 的静态类型是 unknown（不是 float）：所有权分类必须
                # 走 unknown 域才能命中 fresh_take → 容器构造后的 rc_temp_take。
                # P0 263：此前停在 ety=float，fresh 盒既没 take 也没 retain，
                # 临时栈与容器各释放一次 -> 运行期 rc double-free。
                rty = "unknown"
            elif ety == IR_NONE or ety == IR_BOOL or (
                    ty_opt_inner(ety) != "" and ty_opt_inner(ety) != IR_NONE
                    and is_num_ty(ty_opt_inner(ety)) == 0):
                ev = coerce(m, f, ev, ety, "unknown")
                rty = "unknown"
            else:
                rty = ety
        else:
            ev = coerce_receiver(m, f, ev, ety, et)
            if ety == "unknown":
                # stage0 retain_elem 的判据是 coerce 后 vreg 的静态类型：unknown →
                # 带标注元素类型（如 list[Reading] 里塞 Any 值）时 coerce 无指令，
                # vreg 仍按 unknown 记账，retain 走注册表（pa_rc_inc_unknown）。
                rty = "unknown"
        # 所有权类别与 stage0 retain_elem(v, list_kind(want)) 同口径：按 coerce
        # 后 vreg 的静态类型（heap / unknown / 标量）决定 retain。
        if is_heap(rty):
            if fresh_take(f, ev) == 1:
                fresh_vals.append(ev)
            else:
                rc_inc(m, f, ev)
        elif rty == "unknown":
            if fresh_take(f, ev) == 1:
                fresh_vals.append(ev)
            else:
                rc_inc_unknown(m, f, ev)
        vals.append(ev)
        i += 1
    m.expect = ex_l
    v: int = e_list_new(m, f, vals, want)
    rc_temp_push(m, f, v)
    i = 0
    while i < len(fresh_vals):
        rc_temp_take(m, f, fresh_vals[i])
        i += 1
    return v

def target_want_ty(m: IrMod, env: Env, f: IrFn, tg: Node) -> str:
    # 赋值/标注目标的静态类型（空 list 字面量的期望类型来源）。
    if is_name_expr(tg):
        nm: str = head_args(tg.head)
        # cell 名的存储槽类型是 list[T]，赋值目标类型仍是原类型 T。
        ci_cap: int = idx_in_list(nm, f.cell_names)
        if ci_cap >= 0:
            return f.cell_tys[ci_cap]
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
    if is_attribute_expr(tg):
        attr: str = tg.head[11:len(tg.head) - 1]
        mod_wt: str = pymod_node_module(tg.kids[0])
        if mod_wt != "":
            ci_wt: int = pymod_const_idx(mod_wt, attr)
            if ci_wt >= 0:
                return PY_CNST_TY[ci_wt]
            return ""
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
    # struct 声明已在 module 预扫建表，语句位置无运行期动作。
    if k == "STRUCTDEF":
        return
    if k == "LABELED":
        h: str = n.head
        if h == "AnnAssign":
            ann: Node = grp(n, "annotation:")[0]
            ty: str = ann_ty(ann)
            tgw0: Node = grp(n, "target:")[0]
            if ann.head == "Name(object)" or ann.head == "Name(Any)":
                if is_name_expr(tgw0):
                    dyn_slot: int = fn_slot_find(f, head_args(tgw0.head))
                    if dyn_slot >= 0:
                        f.ann_unknown[dyn_slot] = 1
            vals: list[Node] = maybe_grp(n, "value:")
            if not vals:
                # `p：Point` 只声明 —— 分配零填充 payload（未初始化 = 零）。
                if struct_find(ty) >= 0:
                    zobj: int = fn_def(m, f, ty, "struct.new " + str(struct_size(ty)))
                    rc_temp_push(m, f, zobj)
                    gen_assign_to(m, f, env, tgw0, zobj, ty)
                return
            # P0：裸 `x：list = []` 的注解没有元素类型，但 stage0 typecheck
            # 会按使用点把洞细化（x.append(1) → list[int]），lowering 按**细化后**
            # 的目标类型建表。目标当前类型已是具体 list[T] 时优先用它。
            if is_empty_list_lit(vals[0]) and ty[0:5] == "list[" and ty[5:len(ty) - 1] == "unknown":
                tgw: Node = grp(n, "target:")[0]
                want1: str = target_want_ty(m, env, f, tgw)
                if want1.startswith("list[") and want1[5:len(want1) - 1] != "unknown":
                    ty = want1
            v: int = -1
            vty0: str = ""
            exp0: str = m.expect
            m.expect = ty
            want_lit: str = ""
            typed_lit: bool = False
            if is_name_expr(tgw0):
                want_lit = target_want_ty(m, env, f, tgw0)
            # 非空 list 字面量的 typed literal（stage0 stmt.cpp：want = 目标
            # 存储类型，与字面量同容器种类时按 want 构造）。注解本身也是候选。
            if vals[0].kind == "SEQ" and vals[0].head == "List" and len(vals[0].kids) > 0:
                if want_lit[0:5] != "list[":
                    want_lit = ty
                if want_lit[0:5] == "list[":
                    typed_lit = True
            if is_empty_list_lit(vals[0]) and ty[0:5] == "list[":
                v = gen_empty_list_want(m, f, ty)
                vty0 = ty
            elif (vals[0].kind == "SEQ" and vals[0].head == "Tuple" and
                    len(vals[0].kids) == 0 and ty_is_tuple_ty(ty) == 1):
                # cov-set：空 tuple 字面量的 typed literal（目标存储类型 want）。
                v = e_tuple_new(m, f, [], ty)
                rc_temp_push(m, f, v)
                vty0 = ty
            elif typed_lit:
                v = gen_list_typed_literal(m, f, env, vals[0], want_lit)
                vty0 = want_lit
            elif dynamic_dict_literal(vals[0], ty):
                if not ty_is_dict_ty(want_lit):
                    want_lit = ty
                v = gen_dict_literal(m, f, env, vals[0], want_lit)
                vty0 = want_lit
            elif is_fixed_wide_ty(ty) and is_int_const_leaf(vals[0]):
                # stage0 typed literal：定宽标注下的整型常量直接以该宽度发射
                # （accept_literal_into；u64 大字面量走 gen_expr 的 u64 后缀路径）。
                v = e_const_int_ty(m, f, int(const_inner(vals[0].head)), ty)
                vty0 = ty
            elif ty == "big" and is_big_typed_lit(vals[0]):
                # G10：big 标注下的整型字面量 → const.big（stage0 desugar
                # fold_big_ann 的折叠形态；负字面量是 const.big + pa_big_neg）。
                v = gen_big_ann_value(m, f, env, vals[0])
                vty0 = "big"
            else:
                if vals[0].kind == "CALL" and vals[0].params == "":
                    vals[0].params = "lazy_ret:" + ty
                v = gen_expr(m, f, env, vals[0])
                vty0 = expr_type(m, env, vals[0])
                # B02：期望定宽的「-整型字面量」由 UnaryOp 发射成定宽 un.neg，
                # 这里把静态类型同步成目标宽度（否则会多发一条恒等 convert）。
                if vty0 == IR_INT and is_fixed_wide_ty(ty) and is_neg_int_const_leaf(vals[0]):
                    vty0 = ty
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
                if is_name_expr(tg_first) and is_attribute_expr(vals2[0]):
                    vnm0: str = head_args(tg_first.head)
                    vmod0: str = pymod_node_module(vals2[0].kids[0])
                    if vmod0 != "":
                        vmem0: str = vals2[0].head[11:len(vals2[0].head) - 1]
                        if pymod_fn_row(vmod0, vmem0) >= 0:
                            pymod_var_fn_add(vnm0, vmod0, vmem0)
            exp2: str = m.expect
            expt: str = ""
            if ntgt == 1:
                expt = assign_target_ty(m, env, tg_first)
                if expt != "":
                    m.expect = expt
                if want0 == "":
                    want0 = expt
            is_attr_tg: bool = False
            if ntgt == 1 and is_attribute_expr(tg_first):
                is_attr_tg = True
            if is_empty_list_lit(vals2[0]) and want0[0:5] == "list[":
                v2 = gen_empty_list_want(m, f, want0)
                vty2 = want0
            elif is_fixed_wide_ty(want0) and is_int_const_leaf(vals2[0]):
                # B02：已有定宽目标的赋值 = typed literal（stage0 accept_literal_into）。
                v2 = e_const_int_ty(m, f, int(const_inner(vals2[0].head)), want0)
                vty2 = want0
            elif typed_container_want(m, f, env, vals2[0], ntgt, want0):
                v2 = TW_V[len(TW_V) - 1]
                vty2 = TW_T[len(TW_T) - 1]
            elif expt == "big" and is_attr_tg and is_big_typed_lit(vals2[0]):
                # G10：stage0 对定宽/big 字段目标的字面量做 accept_literal_into；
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
            if ntgt == 1:
                note_function_value(m, f, tg_first, vals2[0])
            ft_assign_hook(m, n, vals2[0])
            return
        if h.startswith("AugAssign("):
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
        if n.head == "For async":
            gen_async_for(m, f, env, n)
        else:
            gen_for(m, f, env, n)
        return
    if k == "TRY":
        gen_try(m, f, env, n)
        return
    if k == "WITH":
        gen_with(m, f, env, n)
        return
    if k == "BIN":
        if n.head == "ExprStmt":
            gen_expr(m, f, env, n.kids[0])
            return
        if n.head == "Raise":
            gen_raise(m, f, env, n)
            return
        if n.head == "Assert":
            gen_assert(m, f, env, n)
            return
        if n.head == "Delete":
            gen_delete(m, f, env, n)
            return
        if n.head == "Return":
            if f.is_coro == 1:
                gen_return_coro_hook(m, f, env, n)
                return
            rv2: int = -1
            pending_ret: int = 0
            rty2: str = IR_NONE
            if len(n.kids) > 0:
                if is_empty_list_lit(n.kids[0]) and f.ret[0:5] == "list[":
                    rv2 = gen_empty_list_want(m, f, f.ret)
                    rty2 = f.ret
                elif is_fixed_wide_ty(f.ret) and is_int_const_leaf(n.kids[0]):
                    # B02：定宽返回类型的整型字面量直接以该宽度发射。
                    rv2 = e_const_int_ty(m, f, int(const_inner(n.kids[0].head)), f.ret)
                    rty2 = f.ret
                elif f.ret == "big" and is_big_typed_lit(n.kids[0]):
                    # G10：返回类型 big 的字面量 → const.big（accept_literal_into）。
                    rv2 = gen_big_value(m, f, env, n.kids[0])
                    rty2 = "big"
                elif dynamic_dict_literal(n.kids[0], f.ret):
                    rv2 = gen_dict_literal(m, f, env, n.kids[0], f.ret)
                    rty2 = f.ret
                else:
                    rv2 = gen_expr(m, f, env, n.kids[0])
                    rty2 = expr_type(m, env, n.kids[0])
                if f.ret != IR_NONE:
                    rv2 = coerce_receiver(m, f, rv2, rty2, f.ret)
                # T-COV B18：判据 = coerce 后 vreg 静态类型（stage0 vreg_ty）。
                rtv2: str = own_ret_ty(f, rv2, rty2)
                # T-COV：unknown 源按 stage0 own_return_value 发 RcIncUnknown。
                if rtv2 == "unknown":
                    rc_inc_unknown(m, f, rv2)
                elif is_heap(rtv2):
                    # own_return_value：fresh 值 take 转移（净 push 不减，与
                    # stage0 的直接 rc_temp_take 同口径），其余 retain 一份。
                    if fresh_take(f, rv2) == 1:
                        rc_temp_take(m, f, rv2)
                    else:
                        rc_inc(m, f, rv2)
                # A finally/exit can replace this return. Keep its owned value
                # on the temporary stack until cleanup actually falls through.
                if (find_cleanup(f, "finally") >= 0 or find_cleanup(f, "with") >= 0) and find_cleanup(f, "zc") < 0:
                    if is_heap(rtv2):
                        rc_temp_push_borrowed(m, f, rv2)
                        pending_ret = 1
                    elif rtv2 == "unknown":
                        rc_temp_push_unknown(m, f, rv2)
                        pending_ret = 2
            emit_cleanup_exits(m, f, env, 0)
            if pending_ret == 1:
                rc_temp_take(m, f, rv2)
            elif pending_ret == 2:
                rc_inc_unknown(m, f, rv2)
            if f.rc_pushes > 0 and f.fn_mark >= 0:
                rc_cleanup(m, f, f.fn_mark)
                f.fn_mark_used = 1
            record_early_site(m, f)
            release_heap_slots(m, f)
            e_return(m, f, rv2)
            return
        unsup("statement " + n.head)
    if k == "LEAF":
        if n.head[0:8] == "CImport ":
            if not mod_is_toplevel_label(m, f.label) or len(CABI_ALIASES) == 0:
                unsup("cimport outside module scope")
            return
        if n.head[0:7] == "Import ":
            # 网关：native 模块 import 只是名字声明，stage0 -O0 IR 不发指令
            # （语句级 mark vreg 空洞仍消耗一个，由 gen_stmt 统一分配）；别名/
            # 合法性已在 mod_scan_imports 校验。非 native 模块这里再兜底一次
            # （函数内 import 不走预扫描），保证不静默接受 import.module 形态。
            # 纯 Python stdlib 源模块（ModuleKind::Python）走模块编译管线
            # （pymod_gen_import：登记别名 + 发 import.module，stage0 同口径）。
            if pymod_gen_import(m, f, n):
                return
            nimp: int = mod_import_items(n.head)
            # T-COV B04：函数体内 import 原生模块（不走模块级预扫描）也要
            # 登记别名，否则函数内的 collections.Counter(...) 解析不到模块。
            ia0: int = 0
            while ia0 < nimp:
                mod_alias_add(MOD_ITEM_N[ia0], MOD_ITEM_M[ia0])
                ia0 += 1
            return
        if n.head[0:11] == "ImportFrom(":
            # 网关：native from-import。函数名绑定无 IR（stage0 同口径）；
            # 常量在 import 语句处初始化模块级全局（const + store.global）。
            # 纯 Python 模块 from-import（成员绑定全局 + 初始化 IR）。
            if lg_emit_dc_import(m, f, n):
                return
            if pymod_fromimport(m, f, n, env):
                return
            mod0: str = n.head[11:len(n.head) - 1]
            if mod0 == "":
                unsup("from-import (relative)")
            if not mod_is_native(mod0):
                unsup("from-import " + mod0)
            labs0: list[str] = n.labels
            if len(labs0) == 1:
                if labs0[0] == "*":
                    unsup("from-import " + mod0 + " *")
            j0: int = 0
            while j0 < len(labs0):
                nm0: str = labs0[j0]
                if mod0 == "c" or natcls_ctor_row(mod0, nm0) != "" or natcls_modfn_row(mod0, nm0) != "":
                    # T-COV B04：原生类构造器 / 原生模块函数：编译期别名，无 IR。
                    pass
                elif mod0 == "random" and rnd_imp_row(nm0) != "":
                    # random 的 rng 首参成员（getrandbits/randrange）：
                    # 编译期别名，无 IR（stage0 from-import 同口径）。
                    pass
                elif coll_is_member(mod0, nm0):
                    # T-COV B04：collections 构造型成员（Counter/defaultdict/
                    # OrderedDict）：编译期别名，无 IR（stage0 from-import 同口径）。
                    # 函数体内 from-import 不走模块级预扫描，这里补登记绑定名。
                    bnm: str = nm0
                    if j0 < len(n.imp_names):
                        bnm = n.imp_names[j0]
                    coll_imp_add(bnm, nm0)
                    pass
                elif mod0 == "json" and (nm0 in ("parse", "stringify")):
                    pass
                elif mod0 == "sys" and nm0 == "argv":
                    argname: str = nm0
                    if j0 < len(n.imp_names):
                        argname = n.imp_names[j0]
                    argidx: int = gfind(m, argname)
                    if argidx < 0 or not mod_is_toplevel_label(m, f.label):
                        unsup("sys.argv local import")
                    store_global(m, f, argidx, e_call_rt(m, f, "pa_sys_argv", "list[str]", []))
                elif mod0 == "os.path" and nm0 == "join":
                    pass
                elif mod0 == "asyncio" and asyncio_imp_ty(nm0) != "":
                    # B07：asyncio 成员（run/sleep/gather/Future/...）的函数名
                    # 绑定无 IR（stage0 编译期 native 别名同口径）。
                    pass
                elif mod0 == "operator" and op_scan_import(n, j0, nm0) == 1:
                    # operator 成员（编译期别名，无 IR；调用点按实参特化）。
                    pass
                elif mod_fn_row(mod0, nm0) == "":
                    if mod_const_row(mod0, nm0) == "":
                        unsup("from-import " + mod0 + " member " + nm0)
                    if not mod_is_toplevel_label(m, f.label):
                        unsup("from-import " + mod0 + " member " + nm0 +
                              " (函数内常量导入未建模)")
                    gv: int = mod_const_emit(m, f, mod0, nm0)
                    gi0: int = gfind(m, n.imp_names[j0] if j0 < len(n.imp_names) else nm0)
                    if gi0 < 0:
                        unsup("from-import " + mod0 + " member " + nm0)
                    store_global(m, f, gi0, gv)
                elif not mod_is_toplevel_label(m, f.label):
                    # 函数内 from-import 函数名：stage0 无 IR（编译期别名），接受。
                    pass
                j0 += 1
            return
        if n.head[0:9] == "Nonlocal ":
            for nv in n.imp_names:
                if idx_in_list(nv, f.caps) < 0:
                    unsup("nonlocal outside immediate parent " + nv)
            return
        if n.head[0:7] == "Global ":
            # global 声明只在类型检查阶段生效：stage0 的 -O0 IR 不发射指令，但语句级
            # mark vreg 空洞仍消耗一个 vreg（与 cpp-final:src/lower/stmt.cpp 的每语句 mark 同口径）。
            return
        if n.head == "Pass":
            return
        if n.head == "Break":
            if len(f.loops_end) == 0:
                unsup("break outside loop")
            # stage0 stmt.cpp Break：先跑到本循环进入点的 cleanup（含零开销
            # try 的 eh_leave + finalbody 早退块），再跳循环出口。
            if len(f.loops_ck) > 0:
                emit_cleanup_exits(m, f, env,
                                   f.loops_ck[len(f.loops_ck) - 1])
            e_jump(m, f, f.loops_end[len(f.loops_end) - 1])
            return
        if n.head == "Continue":
            if len(f.loops_cont) == 0:
                unsup("continue outside loop")
            if len(f.loops_ck) > 0:
                emit_cleanup_exits(m, f, env,
                                   f.loops_ck[len(f.loops_ck) - 1])
            e_jump(m, f, f.loops_cont[len(f.loops_cont) - 1])
            return
        unsup("statement leaf " + n.head)
    if k == "FUNCDEF":
        gen_funcdef(m, f, env, n)
        return
    if k == "CLASSDEF":
        gen_classdef(m, f, env, n)
        gen_class_decos(m, f, env, n)
        return
    if k == "MATCH":
        mt_gen_match(m, f, env, n)
        return
    unsup("statement kind " + k)

def gen_funcdef(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    nm: str = head_args(n.head)
    fi: int = fn_find(m, nm)
    if f.idx != 0:
        # 嵌套 def 允许跨作用域重名：用「名字 + 当前编译下标」唯一确定表项。
        fi = fn_find_at(m, nm, len(m.funcs))
    if fi <= 0:
        unsup("function not precomputed: " + nm)
    fidx: int = m.fn_expected[fi - 1]
    if len(m.funcs) != fidx:
        unsup("function index order mismatch: " + nm)
    if f.idx == 0:
        init_defaults(m, f, env, fi, n)
    # T-COV B08：生成器与协程都占两个函数槽，先用种类标记分流。
    if fi - 1 < len(m.fn_gen) and m.fn_gen[fi - 1] == 1:
        gen_funcdef_gen_hook(m, f, env, n, nm, fi, fidx)
        return
    if m.fn_async[fi - 1] == 1:
        gen_funcdef_async_hook(m, f, env, n, nm, fi, fidx)
        return
    fty: str = fn_fty(m, fi)
    if f.idx == 0:
        # 模块级 def：绑定到同名全局（stage0 lower_funcdef 的无捕获分支：
        # func.addr 静态闭包 + store_global 的 RC 口径）。
        if ft_has_lru_decorator(n) == 1:
            decor_rebound_add(nm)
        if len(m.lower_lanes) > fi and m.lower_lanes[fi] != 0:
            # Walk declarations in source order in every child. A skipped
            # function still occupies its global index and consumes any
            # pending constructor-release sites. No class body is skipped.
            if m.lower_lanes[fi] == 1:
                lower_skip_fn(m, IrFn(fidx, nm, m.fn_info[fi-1].abi_return))
            else:
                packet_state: list[int] = lower_start_packet(m)
                compile_fn(m, n, fi, 0, [], [], [], [])
                lower_end_packet(m, packet_state)
            return
        if len(m.packets) > fidx and m.packets[fidx] != "":
            restored: IrFn = IrFn(fidx, nm + "_" + str(fidx), m.fn_info[fi - 1].abi_return)
            lower_restore_body(m, restored)
        else:
            compile_fn(m, n, fi, 0, [], [], [], [])
        fv: int = e_func_addr(m, f, fidx, fty)
        gi: int = gfind(m, nm)
        if gi < 0:
            unsup("function global not found: " + nm)
        store_global(m, f, gi, fv)
        if cm_func_has(fi) == 1:
            cm_apply(m, f, env, n, nm, gi, -1)
        else:
            ft_apply_decorators(m, f, env, n, nm, fi, fty)
        return
    # 嵌套 def：函数编译 + 局部槽绑定（段 lower_closure.py）。
    if ft_has_lru_decorator(n) == 1:
        unsup("nested lru_cache decorator")
    emit_nested_bind(m, f, env, n, fidx, fty)
    if cm_func_has(fi) == 1:
        s_cm: int = fn_slot_find(f, nm)
        if s_cm < 0:
            unsup("contextmanager nested bind missing: " + nm)
        cm_apply(m, f, env, n, nm, -1, s_cm)

def local_native_imports(body: list[Node]) -> list[list[str]]:
    # A local import is visible to inference and emission in this body only.
    saved: list[list[str]] = []
    for st in body:
        if st.kind == "LEAF" and (st.head[0:7] == "Import " or st.head[0:11] == "ImportFrom("):
            if not saved:
                saved.append(MOD_IMP_FN_N[:])
                saved.append(MOD_IMP_FN_M[:])
                saved.append(MOD_IMP_FN_F[:])
                saved.append(MOD_ALIAS_N[:])
                saved.append(MOD_ALIAS_M[:])
                saved.append(MOD_GLOB_N[:])
                saved.append(MOD_GLOB_T[:])
                saved.append(NAT_IMP_N[:])
                saved.append(NAT_IMP_M[:])
                saved.append(NAT_IMP_C[:])
                saved.append(NAT_IMP_FN_N[:])
                saved.append(NAT_IMP_FN_M[:])
                saved.append(NAT_IMP_FN_F[:])
            if st.head[0:7] == "Import ":
                mod_scan_import_lazy(st.head)
            else:
                mod_scan_import_from(st)
    return saved


def restore_bindings(dst: list[str], old: list[str]) -> None:
    while dst:
        dst.pop()
    for value in old:
        dst.append(value)


def leave_local_imports(saved: list[list[str]]) -> None:
    if saved:
        restore_bindings(MOD_IMP_FN_N, saved[0])
        restore_bindings(MOD_IMP_FN_M, saved[1])
        restore_bindings(MOD_IMP_FN_F, saved[2])
        restore_bindings(MOD_ALIAS_N, saved[3])
        restore_bindings(MOD_ALIAS_M, saved[4])
        restore_bindings(MOD_GLOB_N, saved[5])
        restore_bindings(MOD_GLOB_T, saved[6])
        restore_bindings(NAT_IMP_N, saved[7])
        restore_bindings(NAT_IMP_M, saved[8])
        restore_bindings(NAT_IMP_C, saved[9])
        restore_bindings(NAT_IMP_FN_N, saved[10])
        restore_bindings(NAT_IMP_FN_M, saved[11])
        restore_bindings(NAT_IMP_FN_F, saved[12])


def compile_fn(m: IrMod, n: Node, fi: int, nested: int, caps: list[str],
               captys: list[str], cap_ann: list[int], checked: list[str]) -> None:
    nm: str = m.fn_names[fi - 1]
    fidx: int = m.fn_expected[fi - 1]
    f: IrFn = IrFn(fidx, nm + "_" + str(fidx), m.fn_info[fi - 1].abi_return)
    # T-COV-2：自引用 / 捕获 env 登记 / 有捕获自递归 fail-closed。
    closure_setup(m, f, n, nested, fi, caps, captys, cap_ann)
    f.checked_cells = checked
    m.funcs.append(f)
    # qdebt：stage0 合成 ctor 泄漏的 EarlyReleaseSite 由下一个
    # compile_function_body 消费（见 lower_borrow.leak_early_site）。
    consume_leaks(m, f)
    fn_new_block(f, "entry")
    fn_switch(f, 0)
    pn: list[str] = abi_param_names(n)
    # covunk：形参类型取预计算表（裸 list 洞已按调用点证据填充）；
    # 不能重解码注解，否则函数体仍按未填充的 list[unknown] 降级。
    pt: list[str] = m.fn_info[fi - 1].params
    f.pnames = pn
    env: Env = Env()
    i: int = 0
    while i < len(pn):
        s: int = fn_slot_new(f, pt[i])
        f.slot_names[s] = pn[i]
        f.params.append(s)
        f.param_ty.append(pt[i])
        env.set(pn[i], pt[i])
        env_ann_add(env, pn[i])
        i += 1
    # qdebt：*args 形参槽的 **load.slot 表达式类型**是 tuple[T, ...]（stage0
    # load_slot(slot, expr_type)：typecheck 的 vararg 类型；槽本身仍按 list[T]
    # 存储，slots 行不变）。记槽号供 Name 读取点换类型文本。
    i = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "vararg":
            sv: int = fn_slot_find(f, a.name)
            if sv >= 0:
                f.vararg_slots.append(sv)
        i += 1
    # A wrapper capturing a unique decorated callable can bind through
    # its definition, but must still invoke the captured object.
    if nested == 1 and fi <= len(PRECOMP_PARENT) and m.legacy_canonical == 0:
        parent: int = PRECOMP_PARENT[fi - 1]
        target: int = m.decor_targets.get(parent, -1)
        if target > 0 and factory_result(m, parent) == fi:
            names: list[str] = fn_pnames_of(m, parent)
            if len(names) == 1 and idx_in_list(names[0], f.caps) >= 0:
                # A preceding decorator may already have changed the ABI.
                captured: str = f.cap_tys[idx_in_list(names[0], f.caps)]
                if captured == fn_fty(m, target):
                    f.value_defs[names[0]] = target
    # 捕获名字按原类型进环境（读取点按 env 索引解码）。
    i = 0
    while i < len(f.caps):
        env.set(f.caps[i], f.cap_tys[i])
        i += 1
    body: list[Node] = grp(n, "body:")
    saved_imports: list[list[str]] = local_native_imports(body)
    hn: list[str] = []
    hoist_collect(body, hn)
    hn = local_without_nonlocals(body, hn)
    gnames: list[str] = []
    collect_global_names(body, gnames)
    if m.lower_count > 0 and len(gnames) != 0:
        unsup("parallel body declares globals")
    env.declared_globals = gnames
    if gnames:
        hn2: list[str] = []
        ig: int = 0
        while ig < len(hn):
            isg: bool = False
            for item in gnames:
                if item == hn[ig]:
                    isg = True
            if not isg:
                hn2.append(hn[ig])
            ig += 1
        hn = hn2
    refine_empty_locals(m, env, body, gnames)
    infer_stmts(m, env, body)
    hoist_handler_cells(body, hn, env)
    for global_nm in gnames:
        if gfind(m, global_nm) < 0 and env.find(global_nm) >= 0:
            gty_new: str = env.get(global_nm)
            if gty_new != "" and gty_new != IR_NONE:
                gadd(m, global_nm, gty_new)
    # T-COV-2：捕获分析（子函数 env + 本函数 cell 集合，字典序；lower_closure）。
    compute_child_caps(m, env, names_all_of(pn, hn), body, f)
    prealloc_param_cells(f, pn)
    order: list[str] = um_order(all_names(pn, hn))
    i = 0
    while i < len(order):
        nm2: str = order[i]
        if idx_in_list(nm2, pn) < 0:
            alloc_local_slot(env, f, nm2)
        i += 1
    alloc_env_slot(f, nested, m.legacy_canonical)
    # stage0 形参序言/入口 mark 的行注记 = 函数定义行（lambda 合成函数取其
    # 表达式行；普通 def 与父语句行一致，不改变既有形态）。
    m.cur_line = n.line
    f.fn_mark = fn_alloc(f)  # fn_mark（不产生临时值时只剩 vreg 空洞 %0）
    # 堆形参入口 retain/release 的最终形态由「函数体是否写过」决定。
    f.param_stored = param_stored_list(pn, pt, body)
    emit_param_prolog(m, f)
    # cell 创建（stage0 create_cells，位置在形参序言之后、函数体之前）。
    emit_cells(m, f)
    gen_stmts(m, f, env, body)
    if not fn_term(f):
        if f.rc_pushes > 0 and f.fn_mark >= 0:
            rc_cleanup(m, f, f.fn_mark)
            f.fn_mark_used = 1
        record_early_site(m, f)
        release_heap_slots(m, f)
        if is_dyn_ty(f.ret) or ty_union_domain(f.ret) == 1:
            rv_imp: int = e_call_rt(m, f, "pa_dyn_none", "unknown", [])
            e_return(m, f, rv_imp)
        else:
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
    guard_locals(m, f)
    leave_local_imports(saved_imports)


def for_fix_after_refine(m: IrMod, stmts: list[Node], env: Env) -> None:
    # P0：模块级空 dict 的键/值洞在 refine_empty_globals 之后才定型，
    # 而 for-target 全局的类型退化在 infer_module_globals 期间按**未细化**口径
    # 已算过（stage0 typecheck 是「先回填洞、后 hoist_globals」，顺序相反）。
    # 这里按细化后的可迭代类型重跑 for-target 登记：只把已具体化的冲突类型
    # 退化成 unknown（stage0 declare 同口径），其它全局不动。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "FOR":
            tgf: Node = grp(st, "target:")[0]
            itf: Node = grp(st, "iter:")[0]
            ftyf: str = ""
            try:
                ityf: str = expr_type(m, env, itf)
                if ty_is_dict_ty(ityf) or ty_is_set_ty(ityf):
                    ftyf = keyed_elem_ty(ityf)
                elif ty_is_list_ty(ityf) == 1:
                    ftyf = list_inner_ty(ityf)
                elif ty_is_tuple_ty(ityf) == 1:
                    ftyf = tuple_iter_elem_ty(ityf)
            except ValueError:
                ftyf = ""
            if ftyf != "":
                for_target_infer_globals(m, env, tgf, ftyf)
            j: int = 0
            while j < len(st.groups):
                for_fix_after_refine(m, st.groups[j].kids, env)
                j += 1
        elif k in ("IF", "WHILE", "TRY", "WITH", "MATCH"):
            j2: int = 0
            while j2 < len(st.groups):
                for_fix_after_refine(m, st.groups[j2].kids, env)
                j2 += 1
        i += 1

#. Workers own a frozen declaration snapshot. Transfer the original
# Rec fields, not a dump/reparse: hidden slot, ownership and vreg facts
# never appear in textual IR. Control separators are checked before use.
def lower_pack_ints(xs: list[int]) -> str:
    values: list[str] = []
    for x in xs:
        values.append(str(x))
    return ",".join(values)

def lower_unpack_ints(text: str) -> list[int]:
    out: list[int] = []
    if text != "":
        for field in text.split(","):
            out.append(int(field))
    return out

def lower_pack_body(m: IrMod, fn: IrFn, dyn: int) -> str:
    sep: str = chr(4)
    fields: list[str] = [str(m.cur_line), str(m.expr_line), str(fn.has_handlers),
        lower_pack_ints(fn.params), sep.join(fn.param_ty), sep.join(fn.slot_ty),
        lower_pack_ints(fn.slot_owned), lower_pack_ints(fn.slot_unknown),
        lower_pack_ints(fn.param_stored), lower_pack_ints(fn.borrow_slots),
        lower_pack_ints(fn.owned_false), sep.join(fn.vtypes), lower_pack_ints(fn.vnn),
        str(fn.nv), str(len(m.strings)), str(len(m.bigs)), sep.join(DYN_BOX_SITES[dyn:])]
    i: int = 0
    while i < len(m.strings):
        if m.strings[i].find(chr(3)) >= 0 or m.strings[i].find(chr(5)) >= 0:
            return ""
        fields.append(str(m.str_bytes[i]) + m.strings[i])
        i += 1
    for dec in m.bigs:
        fields.append(dec)
    header: str = chr(3).join(fields)
    fields.clear()
    weight: int = 0
    for block in fn.blocks:
        weight += len(block.insts)
        fields.append(block.name)
        fields.append(str(len(block.insts)))
        for r in block.insts:
            fields.append(r.op)
            fields.append(r.text)
            fields.append(str(r.dst))
            fields.append(r.typ)
            fields.append(str(r.line))
    wire: str = header + chr(5) + str(weight) + chr(5) + chr(3).join(fields)
    if wire.find(chr(1)) >= 0 or wire.find(chr(2)) >= 0:
        return ""
    return wire

def lower_remap_literal(text: str, indices: list[int]) -> str:
    off: int = text.find("#") + 1
    if off <= 0:
        unsup("missing literal reference")
    return text[:off] + str(indices[int(text[off:])])

def lower_restore_body(m: IrMod, fn: IrFn) -> None:
    parts: list[str] = m.packets[fn.idx].split(chr(5))
    m.packets[fn.idx] = ""
    m.lowered += 1
    fields: list[str] = parts[0].split(chr(3))
    sep: str = chr(4)
    m.cur_line = int(fields[0])
    m.expr_line = int(fields[1])
    fn.has_handlers = int(fields[2])
    fn.params = lower_unpack_ints(fields[3])
    if fields[4] != "":
        fn.param_ty = fields[4].split(sep)
    if fields[5] != "":
        fn.slot_ty = fields[5].split(sep)
    fn.slot_owned = lower_unpack_ints(fields[6])
    fn.slot_unknown = lower_unpack_ints(fields[7])
    fn.param_stored = lower_unpack_ints(fields[8])
    fn.borrow_slots = lower_unpack_ints(fields[9])
    fn.owned_false = lower_unpack_ints(fields[10])
    fn.vtypes = fields[11].split(sep)
    fn.vnn = lower_unpack_ints(fields[12])
    fn.nv = int(fields[13])
    if len(fn.vtypes) != fn.nv or len(fn.params) != len(fn.param_ty):
        unsup("invalid parallel function metadata")
    m.funcs.append(fn)
    LEAK_BLOCKS.clear()
    LEAK_OWNED.clear()
    strings: list[int] = []
    bigs: list[int] = []
    pos: int = 17
    while len(strings) < int(fields[14]):
        item: str = fields[pos]
        if item[0] == "0":
            strings.append(intern_str(m, item[1:]))
        else:
            strings.append(intern_bytes(m, item[1:]))
        pos += 1
    while len(bigs) < int(fields[15]):
        bigs.append(intern_big(m, fields[pos]))
        pos += 1
    if fields[16] != "":
        for note in fields[16].split(sep):
            DYN_BOX_SITES.append(note)
    fn.literal_ids = strings
    fn.big_ids = bigs
    fn.wire_weight = int(parts[1])
    fn.wire = parts[2]
    # Global facts, captures, loop metadata and dump output need eager IR.
    if (m.lazy_bodies == 0 or len(CLASSES) == 0 or
            fn.wire.find(chr(3) + "call" + chr(3)) >= 0 or fn.wire.find("store.global") >= 0 or
            fn.wire.find("global.addr") >= 0 or fn.wire.find("func.code") >= 0 or
            fn.wire.find("call.rt pa_any_") >= 0 or fn.wire.find("for.gen.body") >= 0 or
            fn.wire.find("for.iter.fetch") >= 0):
        lower_load_blocks(fn)

def lower_load_blocks(fn: IrFn) -> None:
    fields: list[str] = fn.wire.split(chr(3))
    fn.wire = ""
    fn.wire_weight = 0
    pos: int = 0
    while pos < len(fields):
        b: BBlk = BBlk(fields[pos])
        count: int = int(fields[pos+1])
        pos += 2
        while len(b.insts) < count:
            r: Rec = Rec()
            r.op = fields[pos]
            r.text = fields[pos+1]
            r.dst = int(fields[pos+2])
            r.typ = fields[pos+3]
            r.line = int(fields[pos+4])
            if r.op == "const.str":
                r.text = lower_remap_literal(r.text, fn.literal_ids)
            elif r.op == "const.big":
                r.text = lower_remap_literal(r.text, fn.big_ids)
            b.insts.append(r)
            pos += 5
        fn.blocks.append(b)
    if pos != len(fields):
        unsup("invalid parallel IR packet")


def lower_skip_fn(m: IrMod, stub: IrFn) -> None:
    m.funcs.append(stub)
    LEAK_BLOCKS.clear()
    LEAK_OWNED.clear()

def lower_start_packet(m: IrMod) -> list[int]:
    m.strings = []
    m.smap = {}
    m.str_bytes = []
    m.bigs = []
    return [len(m.globals_n), len(SLOT_NAMES), len(m.funcs), len(EARLY_FNS), len(DYN_BOX_SITES),
            len(FT_W_KIND), len(m.facts.imports), len(m.fn_names), len(FNVAL_DEF_N),
            len(m.facts.extern_vars)]

def lower_end_packet(m: IrMod, state: list[int]) -> None:
    before: int = state[2]
    if (len(m.funcs) != before + 1 or len(m.globals_n) != state[0] or len(SLOT_NAMES) != state[1] or
            len(FT_W_KIND) != state[5] or len(m.facts.imports) != state[6] or
            len(m.fn_names) != state[7] or len(FNVAL_DEF_N) != state[8] or
            len(m.facts.extern_vars) != state[9]):
        unsup("parallel function changed declarations")
    fn: IrFn = m.funcs[before]
    if len(fn.cell_names) != 0 or fn.env_slot >= 0 or len(m.vt_wrappers) != 0:
        unsup("parallel function requires module wrappers")
    fixup_early_range(m, state[3])
    data: str = lower_pack_body(m, fn, state[4])
    if data == "":
        unsup("invalid parallel IR")
    m.packets[before] = data
