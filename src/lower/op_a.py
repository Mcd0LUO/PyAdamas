# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_op_a.py —— 比较/相等/ifexp 降级前置。
# 顺序契约：lower_op.py → lower_op_a.py → lower_op_eq.py → lower_print.py
# ── R43-SPLIT-HEADER 结束 ──
def gen_big_compare(m: IrMod, f: IrFn, env: Env, n: Node, kind: str,
                    lt: str, rt: str) -> int:
    # compare_ops：big/big、big/int 走 pa_big_cmp；big/float 用精确
    # 混比 pa_big_cmp_f64（NaN=-2，序比较再与「!= -2」取 and）。
    exp: str = m.expect
    m.expect = ""
    ct_a: str = lt
    ct_b: str = rt
    a: int = -1
    b: int = -1
    if is_u64_const_leaf(n.kids[0]) and lt == "u64":
        ct_a = "big"
        a = gen_big_value(m, f, env, n.kids[0])
    else:
        a = gen_expr(m, f, env, n.kids[0])
    if is_u64_const_leaf(n.kids[1]) and rt == "u64":
        ct_b = "big"
        b = gen_big_value(m, f, env, n.kids[1])
    else:
        b = gen_expr(m, f, env, n.kids[1])
    m.expect = exp
    return big_compare_values(m, f, kind, a, b, ct_a, ct_b)


def big_compare_values(m: IrMod, f: IrFn, kind: str, a: int, b: int,
                       lt: str, rt: str) -> int:
    if lt == IR_FLOAT or rt == IR_FLOAT:
        lb: bool = False
        if lt == "big":
            lb = True
        bv: int = -1
        fv: int = -1
        if lb:
            bv = a
            fv = b
        else:
            bv = b
            fv = a
        cv: int = e_call_rt(m, f, "pa_big_cmp_f64", IR_INT, [bv, fv])
        zero: int = e_const_int(m, f, 0)
        if kind in ("eq", "ne"):
            return e_cmp(m, f, kind, cv, zero)
        ordk: str = kind
        if not lb:
            ordk = reflected_kind(kind)
        c1: int = e_cmp(m, f, ordk, cv, zero)
        neg2: int = e_const_int(m, f, -2)
        c2: int = e_cmp(m, f, "ne", cv, neg2)
        return e_bin_ty(m, f, "and", IR_BOOL, c1, c2)
    a = coerce(m, f, a, lt, "big")
    b = coerce(m, f, b, rt, "big")
    cv2: int = e_call_rt(m, f, "pa_big_cmp", IR_INT, [a, b])
    return e_cmp(m, f, kind, cv2, e_const_int(m, f, 0))




def any_arith_code(op: str) -> int:
    # any_arith_op（与 runtime/rt_any.c 的 PA_ANY_ARITH 对应）。
    if op == "+":
        return 0
    if op == "-":
        return 1
    if op == "*":
        return 2
    if op == "/":
        return 3
    if op == "//":
        return 4
    if op == "%":
        return 5
    unsup("unknown-domain arithmetic op " + op)
    return -1


def any_big_binary_code(op: str) -> int:
    # expr_ops lower_any_big_binary 的 opcode（PA_ANY_BIG_*，rt_any.c）：
    # & | ^ ** << >> 在 unknown 域走 pa_any_big_binary（needs_dynamic_big 时）。
    if op == "&":
        return 0
    if op == "|":
        return 1
    if op == "^":
        return 2
    if op == "**":
        return 3
    if op == "<<":
        return 4
    if op == ">>":
        return 5
    return -1


def any_big_desc(imports_ctx: PyImportContext, t: str) -> int:
    # lower_any_big_binary 的 desc：u64 操作数用 'u'（无符号语义），其余
    # 与 any_desc 同口径（该常量只影响 -O0 IR 形态；asm 侧 tag 按 vreg 类型重算）。
    if t == "u64":
        return 117
    return any_desc_of(imports_ctx, t)


def any_cmp_code(kind: str) -> int:
    # any_cmp_op（Eq/Ne/Lt/Le/Gt/Ge → 0..5）。
    i: int = relation_kind(kind)
    if i >= 0:
        return RELATIONS[i].dynamic
    unsup("unknown-domain comparison op " + kind)
    return -1


def any_cmp_prep(m: IrMod, f: IrFn, v: int, t: str) -> int:
    # 0.953：unknown 比较里的 None/bool 操作数先规范装箱，描述符随之变 unknown。
    if t == IR_NONE or t == IR_BOOL:
        return coerce(m, f, v, t, "unknown")
    return v


def any_cmp_desc(imports_ctx: PyImportContext, t: str) -> int:
    if t == IR_NONE or t == IR_BOOL:
        return any_desc_of(imports_ctx, "unknown")
    return any_desc_of(imports_ctx, t)


def any_desc_of(imports_ctx: PyImportContext, t: str) -> int:
    # 静态域描述符（'x' 未知 / 'f' float / 's' str /
    # 'b' big / 'i' int,bool,None / 'o' 其它堆）。
    if t in ("", "unknown") or ty_opt_inner(t) == "unknown":
        return 120
    if t == IR_FLOAT:
        return 102
    if t == IR_STR:
        return 115
    if t == "big":
        return 98
    if t == IR_INT or t == IR_BOOL or t == IR_NONE:
        return 105
    if is_heap(imports_ctx, t) == 1:
        return 111
    return 105


# ──用户类/模块类的运算符 dunder（静态类型面）───────────────────────────
# dunder_binop_ret / dunder_unary_ret：类实例
# 有一元/二元 dunder 时，表达式静态类型 = 方法声明的返回类型。降级层
# （lower_op.gen_dunder_binop / gen_dunder_unary）用同一套判据发 vcall。
def dunder_binop_names(op: str) -> list[str]:
    # [正向名, 反射名]（dunder_binop_ret 的 tbl：+ - * / // % **）。
    if op == "+":
        return ["__add__", "__radd__"]
    if op == "-":
        return ["__sub__", "__rsub__"]
    if op == "*":
        return ["__mul__", "__rmul__"]
    if op == "/":
        return ["__truediv__", "__rtruediv__"]
    if op == "//":
        return ["__floordiv__", "__rfloordiv__"]
    if op == "%":
        return ["__mod__", "__rmod__"]
    if op == "**":
        return ["__pow__", "__rpow__"]
    if op == "@":
        return ["__matmul__", "__rmatmul__"]
    return []


def dunder_lk_sig_ok(scope_ctx: PyImportContext, ci: Cls, mi: int, nargs: int) -> bool:
    # dunder_call 的签名判据（普通方法、无 *args/**kwargs、位置形参个数
    # = self + nargs）；返回类型是否可用由调用方判。
    ow: int = ci.lk_owner[mi]
    oi: int = ci.lk_own[mi]
    if ow < 0 or oi < 0 or ow >= len(scope_ctx.registry.items):
        return False
    if oi >= len(scope_ctx.registry.items[ow].method_meta):
        return False
    meta: list[int] = scope_ctx.registry.items[ow].method_meta[oi]
    if len(meta) < 4:
        return False
    if meta[0] != nargs or meta[1] != 0 or meta[2] != 0 or meta[3] != 0:
        return False
    return len(ci.lk_ptys[mi]) == nargs + 1


def pm_cls_assignable_ty(imports_ctx: PyImportContext, pt: str, aty: str) -> int:
    # assignable 的模块类单继承子集（形参类 ← 实参类沿基类链可达）。
    if pt == aty:
        return 1
    ci: int = pymodcls_by_ty(imports_ctx, aty)
    if ci < 0:
        return 0
    mod: str = imports_ctx.layouts[ci].mod
    cur: int = ci
    while cur >= 0:
        if imports_ctx.layouts[cur].name == pt:
            return 1
        if pymodcls_base_ci(imports_ctx, cur) < 0:
            return 0
        cur = pymodcls_base_ci(imports_ctx, cur)
    return 0


def dunder_arg_ok(imports_ctx: PyImportContext, pt: str, aty: str) -> int:
    # dunder_call 的实参可赋值判据：形参是具体类时实参必须可赋值，
    # unknown/未类型化放行（由用户保证）；非类形参不做检查。
    # 形参是显式联合（"Q | float"，落在 unknown 值域）时直接放行
    # （dunder_call 的判据只看 TyKind::Class，联合不是类 → continue），装箱由
    # 调用点的 coerce 负责（union → unknown：float 走 pa_any_from_f64）。
    if pt != "unknown" and ty_union_domain(pt) == 1:
        return 1
    if cls_find(imports_ctx, pt) >= 0:
        if aty in ("unknown", ""):
            return 1
        if cls_find(imports_ctx, aty) < 0:
            return 0
        return cls_assignable_ty(imports_ctx, pt, aty)
    if pymodcls_by_ty(imports_ctx, pt) >= 0:
        if aty in ("unknown", ""):
            return 1
        return pm_cls_assignable_ty(imports_ctx, pt, aty)
    return 1


def dunder_side_ret(imports_ctx: PyImportContext, st: str, ot: str, name: str) -> str:
    # 一类一侧的 dunder 可用性 + 返回类型；"" = 该侧没有可用实现。
    ci: int = cls_find(imports_ctx, st)
    if ci >= 0:
        if imports_ctx.registry.items[ci].is_exc == 1:
            return ""
        mi: int = cls_lk_find(imports_ctx.registry.items[ci], name)
        if mi < 0 or not dunder_lk_sig_ok(imports_ctx, imports_ctx.registry.items[ci], mi, 1):
            return ""
        if dunder_arg_ok(imports_ctx, imports_ctx.registry.items[ci].lk_ptys[mi][1], ot) == 0:
            return ""
        r: str = imports_ctx.registry.items[ci].lk_rets[mi]
        if r == "":
            return "unknown"
        return r
    pci: int = pymodcls_by_ty(imports_ctx, st)
    if pci >= 0:
        row: int = pymodcls_method_row(imports_ctx, pci, name)
        if row < 0 or imports_ctx.methods[row].kind != 0:
            return ""
        if len(imports_ctx.methods[row].signature.params) != 1:
            return ""
        if imports_ctx.methods[row].signature.params[0][0:1] == "*":
            return ""
        if dunder_arg_ok(imports_ctx, imports_ctx.methods[row].signature.params[0], ot) == 0:
            return ""
        if imports_ctx.methods[row].signature.ret == "":
            return ""
        return imports_ctx.methods[row].signature.ret
    return ""


def dunder_binop_ret(imports_ctx: PyImportContext, op: str, lt: str, rt: str) -> str:
    # dunder_binop_ret：先左操作数的正向 dunder，再右操作数的反射版。
    nm: list[str] = dunder_binop_names(op)
    if not nm:
        return ""
    r: str = dunder_side_ret(imports_ctx, lt, rt, nm[0])
    if r != "":
        return r
    return dunder_side_ret(imports_ctx, rt, lt, nm[1])


def dunder_unary_name(op: str) -> str:
    # lower_unary / typecheck UnaryOp 的指派（not 不走 dunder）。
    if op == "-":
        return "__neg__"
    if op == "+":
        return "__pos__"
    if op == "~":
        return "__invert__"
    return ""


def dunder_unary_ret(imports_ctx: PyImportContext, name: str, t: str) -> str:
    # dunder_unary_ret：self 之外无位置形参的一元 dunder 的返回类型。
    if name == "":
        return ""
    ci: int = cls_find(imports_ctx, t)
    if ci >= 0:
        if imports_ctx.registry.items[ci].is_exc == 1:
            return ""
        mi: int = cls_lk_find(imports_ctx.registry.items[ci], name)
        if mi < 0 or not dunder_lk_sig_ok(imports_ctx, imports_ctx.registry.items[ci], mi, 0):
            return ""
        r: str = imports_ctx.registry.items[ci].lk_rets[mi]
        if r == "":
            return "unknown"
        return r
    pci: int = pymodcls_by_ty(imports_ctx, t)
    if pci >= 0:
        row: int = pymodcls_method_row(imports_ctx, pci, name)
        if row < 0 or imports_ctx.methods[row].kind != 0 or len(imports_ctx.methods[row].signature.params) != 0:
            return ""
        if imports_ctx.methods[row].signature.ret == "":
            return ""
        return imports_ctx.methods[row].signature.ret
    return ""


def compare_chain(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # The original (uncoerced) right value becomes the next left operand.
    # Only a true comparison reaches the block evaluating the next operand.
    end: int = fn_new_block(f, "compare.end")
    result: int = fn_slot_new(f, IR_BOOL)
    lt: str = expr_type(m, env, n.kids[0])
    a: int = gen_expr(m, f, env, n.kids[0])
    for i in range(len(n.labels)):
        pos: int = relation_token(n.labels[i])
        if pos < 0:
            unsup("comparison chain operator " + n.labels[i])
        scalar: str = RELATIONS[pos].kind
        rt: str = expr_type(m, env, n.kids[i + 1])
        b: int = gen_expr(m, f, env, n.kids[i + 1])
        hit: int = -1
        if lt == IR_STR and rt == IR_STR:
            hit = e_cmp(m, f, scalar, a, b)
        elif lt == "big" or rt == "big":
            hit = big_compare_values(m, f, scalar, a, b, lt, rt)
        elif is_dyn_ty(lt) or is_dyn_ty(rt):
            # 链式比较中任一侧为 unknown 时按运行时标签分派，例如 yield 的 send 值。
            cop: int = any_cmp_code(scalar)
            ca0: int = any_cmp_prep(m, f, a, lt)
            cb0: int = any_cmp_prep(m, f, b, rt)
            cdl: int = e_const_int(m, f, any_cmp_desc(m.imports, lt))
            cdr: int = e_const_int(m, f, any_cmp_desc(m.imports, rt))
            hit = e_call_rt(m, f, "pa_any_cmp", IR_BOOL,
                            [e_const_int(m, f, cop), ca0, cb0, cdl, cdr])
        elif is_num_ty(lt) == 1 and is_num_ty(rt) == 1:
            ty: str = int_promote_ty(lt, rt)
            if is_fp_ty_l(lt) or is_fp_ty_l(rt):
                ty = IR_FLOAT
            hit = e_cmp(m, f, scalar, coerce(m, f, a, lt, ty), coerce(m, f, b, rt, ty))
        else:
            unsup("comparison chain " + lt + " / " + rt)
        e_store_slot(m, f, result, hit)
        if i + 1 < len(n.labels):
            more: int = fn_new_block(f, "compare.rhs")
            e_branch(m, f, hit, more, end)
            fn_switch(f, more)
            a = b
            lt = rt
    e_jump(m, f, end)
    fn_switch(f, end)
    return e_load_slot(m, f, result, IR_BOOL)


def gen_compare(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    if len(n.labels) < 1 or len(n.kids) != len(n.labels) + 1:
        unsup("malformed comparison")
    if len(n.labels) > 1:
        return compare_chain(m, f, env, n)
    op: str = n.labels[0]
    # type(expr) == T / != T 的常量折叠（-O0 实测形态）：
    # 先求值 expr（值丢弃）→ const.str(expr 静态类型名) + mov ; type →
    # const.str(目标类型名) + mov ; type → 比较结果按名字相等直接 const bool。
    if op in ("==", "!="):
        tc0: Node = n.kids[0]
        tc1: Node = n.kids[1]
        if tc0.kind != "CALL":
            tc0 = n.kids[1]
            tc1 = n.kids[0]
        fkg: list[Node] = maybe_grp(tc0, "func:")
        if (tc0.kind == "CALL" and len(fkg) == 1 and fkg[0].kind == "LEAF" and
                fkg[0].head == "Name(type)" and tc1.kind == "LEAF" and
                tc1.head[0:5] == "Name(" and head_args(tc1.head) != "type"):
            targ: list[Node] = maybe_grp(tc0, "args:")
            if len(targ) != 1:
                unsup("type argument count")
            stt: str = expr_type(m, env, targ[0])
            snt: str = ty_static_name(stt)
            nmt: str = head_args(tc1.head)
            if snt != "" and nmt in ("int", "str", "float", "bool", "bytes", "list", "dict", "tuple"):
                gen_expr(m, f, env, targ[0])
                e1: int = e_const_str(m, f, intern_str(m, snt))
                builder_def(m, f, "type", rec_unary("mov", e1))
                e2: int = e_const_str(m, f, intern_str(m, nmt))
                builder_def(m, f, "type", rec_unary("mov", e2))
                eqv: int = 0
                if snt == nmt:
                    eqv = 1
                if op == "!=":
                    eqv = 1 - eqv
                return e_const_bool(m, f, eqv)
    if op in ("in", "not in"):
        return gen_contains(m, f, env, n, op)
    if op in ("is", "is not"):
        return gen_identity_compare(m, f, env, n, op)
    pos: int = relation_token(op)
    if pos < 0:
        unsup("comparison op " + op)
    kind: str = RELATIONS[pos].kind
    lt: str = expr_type(m, env, n.kids[0])
    rt: str = expr_type(m, env, n.kids[1])
    # B13：type 对象比较（type(x) == int 等）按静态类型名常量折叠。
    if lt == "type" or rt == "type":
        if lt != "type" or rt != "type":
            unsup("type comparison with " + lt + "/" + rt)
        return gen_type_compare(m, f, env, n, kind)
    if op in ("==", "!="):
        return gen_eq_ne(m, f, env, n, kind)
    # 以下只剩大小比较（< <= > >=）。lower_cmp_single 的顺序：
    # dunder __lt__/__le__/__gt__/__ge__ → 容器编译期报错 → str/bytes →
    # big → unknown 域 → 数值域。
    dcv: int = gen_dunder_cmp(m, f, env, n, kind)
    if dcv >= 0:
        return dcv
    # G12：str 比较（< <= > >=）在 IR 里仍是 cmp.*（操作数是 str），
    # 内容比较由后端（pa_str_cmp）完成；这里只放行类型。
    if lt == IR_STR or rt == IR_STR:
        if lt != IR_STR or rt != IR_STR:
            unsup("comparison str with " + lt + "/" + rt)
        a0: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
        b0: int = gen_expr(m, f, env, n.kids[1])
        return e_cmp(m, f, kind, a0, b0)
    # bytes 比较（IR 同为 cmp.*，后端走 pa_bytes_cmp）。
    if lt == "bytes" or rt == "bytes":
        if lt != "bytes" or rt != "bytes":
            unsup("comparison bytes with " + lt + "/" + rt)
        ab0: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
        bb0: int = gen_expr(m, f, env, n.kids[1])
        return e_cmp(m, f, kind, ab0, bb0)
    # datetime / timedelta 的按值比较（
    # datetime/timedelta 分支）：三路比较入口 + 与 0 比较。必须放在
    # 「数值域」判定之前 —— dt/td 不是数值类型。
    if natcls_dt_ty(lt) == 1 or natcls_dt_ty(rt) == 1 or \
            natcls_td_ty(lt) == 1 or natcls_td_ty(rt) == 1:
        dcv2: int = natcls_dt_cmp_gen(m, f, env, n, kind, lt, rt)
        if dcv2 >= 0:
            return dcv2
        unsup("comparison on datetime/timedelta")
    # 容器的大小比较：在 lower 期报 "ordering comparison on ... is not
    # supported by the code generator yet" 并给常量；canonical 语料不会出现
    # （自己就拒绝），这里 fail-closed。
    if ty_is_list_ty(lt) == 1 or ty_is_list_ty(rt) == 1:
        unsup("comparison list with " + lt + "/" + rt)
    if ty_is_seq_ty(lt) == 1 or ty_is_seq_ty(rt) == 1:
        unsup("tuple ordering comparison")
    if ty_is_dict_ty(lt) or ty_is_dict_ty(rt):
        unsup("dict ordering comparison")
    if ty_is_set_ty(lt) or ty_is_set_ty(rt):
        # cov-set：set 的 </<=/>/>=（pa_set_cmp，mode Le/Lt/Ge/Gt）。
        if not ty_is_set_ty(lt) or not ty_is_set_ty(rt):
            unsup("comparison set with " + lt + "/" + rt)
        return gen_set_compare(m, f, env, n, op, lt, rt)
    if lt == "big" or rt == "big":
        return gen_big_compare(m, f, env, n, kind, lt, rt)
    if is_dyn_ty(lt) or is_dyn_ty(rt):
        # compare_ops：任一侧 unknown → pa_any_cmp(cop, l, r, desc(l), desc(r))
        # （按运行期标签分派 int/boxed float/str 混比）。
        cop: int = any_cmp_code(kind)
        ca: int = any_cmp_prep(m, f, gen_expr(m, f, env, n.kids[0]), lt)
        cb: int = any_cmp_prep(m, f, gen_expr(m, f, env, n.kids[1]), rt)
        cv: int = e_const_int(m, f, cop)
        cdl: int = e_const_int(m, f, any_cmp_desc(m.imports, lt))
        cdr: int = e_const_int(m, f, any_cmp_desc(m.imports, rt))
        return e_call_rt(m, f, "pa_any_cmp", IR_BOOL, [cv, ca, cb, cdl, cdr])
    if is_num_ty(lt) == 0 or is_num_ty(rt) == 0:
        unsup("comparison on non-int")
    cty: str = IR_INT
    if is_fp_ty_l(lt) or is_fp_ty_l(rt):
        cty = IR_FLOAT
    # Mixed fixed-width operands follow the same promotion as arithmetic:
    # e.g. i8(-1) compared with u8(255) must first convert to u8.
    if cty != IR_FLOAT and (is_fixed_wide_ty(lt) or is_fixed_wide_ty(rt)):
        cty = int_promote_ty(lt, rt)
    a: int = gen_expr(m, f, env, n.kids[0])
    b: int = gen_expr(m, f, env, n.kids[1])
    a = coerce(m, f, a, lt, cty)
    b = coerce(m, f, b, rt, cty)
    return e_cmp(m, f, kind, a, b)


def is_dyn_ty(t: str) -> bool:
    return t == "unknown" or ty_opt_inner(t) == "unknown"


def gen_contains(m: IrMod, f: IrFn, env: Env, n: Node, op: str) -> int:
    # lower Compare(In/NotIn)：先求左值再求右值，容器是右操作数。
    lt: str = expr_type(m, env, n.kids[0])
    rt: str = expr_type(m, env, n.kids[1])
    v: int = gen_expr(m, f, env, n.kids[0])
    r: int = gen_expr(m, f, env, n.kids[1])
    return contains_emit(m, f, lt, rt, v, r, op)


def contains_emit(m: IrMod, f: IrFn, lt: str, rt: str, v: int, r: int, op: str) -> int:
    # 已求值的 v-in-r 降级（gen_contains 与 operator.contains 共用；实参求值
    # 顺序由调用方保证）。
    flag: int = -1
    kty: str = m.semantic.types.dict_key(rt)
    ety: str = m.semantic.types.list_element(rt)
    if kty != "":
        v = coerce_receiver(m, f, v, lt, kty)
        flag = e_call_rt(m, f, "pa_dict_contains", IR_BOOL, [r, v])
    elif ty_is_set_ty(rt):
        # cov-set：`x in <set>` 走 pa_dict_contains（键按元素类型 coerce）。
        setet: str = m.semantic.types.set_element(rt)
        v = coerce_receiver(m, f, v, lt, setet)
        flag = e_call_rt(m, f, "pa_dict_contains", IR_BOOL, [r, v])
    elif ety != "":
        v = coerce_receiver(m, f, v, lt, ety)
        if ety == IR_INT or ety == IR_BOOL:
            flag = e_call_rt(m, f, "pa_list_contains_i64", IR_BOOL, [r, v])
        elif ety == IR_FLOAT:
            flag = e_call_rt(m, f, "pa_list_contains_f64", IR_BOOL, [r, v])
        elif ety == IR_STR:
            flag = e_call_rt(m, f, "pa_list_contains_str", IR_BOOL, [r, v])
        elif ety == "big":
            flag = e_call_rt(m, f, "pa_list_contains", IR_BOOL,
                             [r, v, e_const_int(m, f, 4)])
        elif ety == "unknown" or ty_is_cls(m.imports, ety):
            # cov-unk：list[unknown] 的 in —— compare_ops
            # 通用入口 ListContains(recv, value, key_kind=3)，运行期按元素
            # 实际种类做内容比较（未知种类不再退化成指针比较）。
            # P0：value 已在 ety 分支上方按 ety 统一 coerce 过一次，
            # 这里不再二次装箱（双重 pa_any_from_f64 让 NaN 同一性丢失）。
            flag = e_call_rt(m, f, "pa_list_contains", IR_BOOL,
                             [r, v, e_const_int(m, f, 3)])
        else:
            unsup("in list[" + ety + "]")
    elif ty_is_tuple_ty(rt) == 1:
        # 模块链：固定 tuple 的 `x in ("s", "p", "c")`（stdlib/struct.py）——
        # compare_ops 对 Tuple 走通用 ListContains(r, v, key_kind(et))
        # （同构元素；key_kind：0=int/bool、1=str、2=float、3=其它）。
        tes: list[str] = m.semantic.types.tuple_elements(rt)
        if len(tes) == 0 or tes[len(tes) - 1] == "...":
            unsup("in tuple[str, str, str]")
        ck0: int = key_kind_of(tes[0])
        ei0: int = 1
        while ei0 < len(tes):
            if key_kind_of(tes[ei0]) != ck0:
                ck0 = 3
                break
            ei0 += 1
        v = coerce_receiver(m, f, v, lt, tes[0])
        flag = e_call_rt(m, f, "pa_list_contains", IR_BOOL,
                         [r, v, e_const_int(m, f, ck0)])
    elif ty_is_range_ty(rt) and (lt == IR_INT or lt == IR_BOOL):
        flag = e_call_rt(m, f, "pa_range_contains", IR_BOOL, [r, v])
    elif rt == IR_STR or (rt == "bytes" and lt == "bytes"):
        flag = e_call_rt(m, f, "pa_str_contains", IR_BOOL, [r, v])
    elif ty_is_cls(m.imports, rt) or pymodcls_is_ty(m.imports, rt):
        # `x in <类实例>` → dunder __contains__ 的 vcall（
        # TyKind::Class 分支：实参 coerce 到形参类型、
        # 返回类型必须是 bool）。
        if not iter_m_total(m.imports, rt, "__contains__", 1):
            unsup("in " + rt + " (no usable __contains__)")
        wty: str = iter_m_param_ty(m.imports, rt, "__contains__", 0)
        if wty not in ("", "unknown"):
            v = coerce(m, f, v, lt, wty)
        flag = e_vcall(m, f, iter_m_slot(m.imports, rt, "__contains__"), IR_BOOL, [r, v])
    elif rt == "unknown":
        # T-COV cov-unk：容器静态类型 unknown（多态退化的裸 unknown）→
        # compare_ops 的 AnyContains 运行期分派（str/dict/set/list/
        # tuple/range 都支持，非容器抛 TypeError）。
        flag = e_call_rt(m, f, "pa_any_contains", IR_BOOL, [r, v])
    else:
        unsup("in " + rt)
    if op == "not in":
        flag = e_un_not(m, f, flag)
    return flag


def truth_val(m: IrMod, f: IrFn, env: Env, v: int, ty: str) -> int:
    # int/bool 的真值就是值本身（truth_bool 对这两类不加 IR）。
    if ty == IR_INT or ty == IR_BOOL:
        return v
    # float 真值：直接把 float vreg 交给 branch（0.0 假 / NaN 真由后端判）。
    if ty == IR_FLOAT:
        return v
    # str 真值：truth_bool 对 str 不加 IR，branch 直接吃 str vreg；
    # 后端对堆类型发 `cmpq $0, (%rax)`（测 +0 的 len），空串为假。
    if ty == IR_STR:
        return v
    if (ty_is_list_ty(ty) == 1 or ty_is_dict_ty(ty) or
            ty_is_tuple_ty(ty) == 1 or ty_is_set_ty(ty)):
        # cov-set：list/tuple/dict/set 的静态真值 = 容器指针本身（后端按
        # +0 的 len 探针判空；与 str 的 branch 直接吃 vreg 同口径）。
        return v
    if ty == "big":
        # truth_bool：big → pa_big_truth（零为假）。
        return e_call_rt(m, f, "pa_big_truth", IR_BOOL, [v])
    # T-COV B04：Optional 真值（re.Match | None 等）→ 运行期 pa_truth_unknown
    # （truth_bool 的 Optional 分支）。
    if len(ty) > 7 and ty[len(ty) - 7:len(ty)] == " | None":
        return e_call_rt(m, f, "pa_truth_unknown", IR_BOOL, [v])
    # unknown/未定型值的真值 → 运行期按标签判（truth_bool
    # 的 Unknown 分支 → TruthAny：机器字可能是 int/空串/空容器/None）。
    if ty in ("unknown", ""):
        return e_call_rt(m, f, "pa_truth_unknown", IR_BOOL, [v])
    if cls_find(m.imports, ty) >= 0:
        return class_bool_value(m, f, v, ty)
    unsup("truth value of " + ty)
    return v


def boolop_join_ty(scope_ctx: PyImportContext, a: str, b: str) -> str:
    # typecheck join_into 的本子集移植（BoolOp 逐对 join 用）。
    if a == b:
        return a
    if a == "unknown" or b == "unknown":
        return "unknown"
    an: bool = False
    if a == IR_INT or a == IR_BOOL or a == IR_FLOAT or a == "big":
        an = True
    bn: bool = False
    if b == IR_INT or b == IR_BOOL or b == IR_FLOAT or b == "big":
        bn = True
    if an and bn:
        if a == "big" or b == "big":
            return "big"
        if a == IR_FLOAT or b == IR_FLOAT:
            return IR_FLOAT
        return IR_INT
    if ty_is_list_ty(a) == 1 and ty_is_list_ty(b) == 1:
        ae: str = scope_ctx.semantic.types.list_element(a)
        be: str = scope_ctx.semantic.types.list_element(b)
        # 空 list 字面量的元素洞（unknown）与具体元素 join → 具体（fill_hole 口径）。
        if ae == "unknown":
            return b
        if be == "unknown":
            return a
        return "list[" + boolop_join_ty(scope_ctx, ae, be) + "]"
    if ty_is_dict_ty(a) and ty_is_dict_ty(b):
        ak: str = scope_ctx.semantic.types.dict_key(a)
        bk: str = scope_ctx.semantic.types.dict_key(b)
        av: str = scope_ctx.semantic.types.dict_value(a)
        bv: str = scope_ctx.semantic.types.dict_value(b)
        if ak == "unknown":
            ak = bk
        if bk == "unknown":
            bk = ak
        if av == "unknown":
            av = bv
        if bv == "unknown":
            bv = av
        return "dict[" + boolop_join_ty(scope_ctx, ak, bk) + ", " + boolop_join_ty(scope_ctx, av, bv) + "]"
    if ty_is_set_ty(a) and ty_is_set_ty(b):
        ae2: str = a[4:len(a) - 1]
        be2: str = b[4:len(b) - 1]
        if ae2 == "unknown":
            return b
        if be2 == "unknown":
            return a
        return "set[" + boolop_join_ty(scope_ctx, ae2, be2) + "]"
    if ty_is_tuple_ty(a) == 1 and ty_is_tuple_ty(b) == 1:
        ea: list[str] = scope_ctx.semantic.types.tuple_elements(a)
        eb: list[str] = scope_ctx.semantic.types.tuple_elements(b)
        if len(ea) != len(eb):
            return "unknown"
        out: str = "tuple["
        ei: int = 0
        while ei < len(ea):
            if ei > 0:
                out += ", "
            out += boolop_join_ty(scope_ctx, ea[ei], eb[ei])
            ei += 1
        return out + "]"
    # join(T, None) = Optional[T]。
    if a == IR_NONE or b == IR_NONE:
        o: str = a
        if b != IR_NONE:
            o = b
        if ty_opt_inner(o) != "":
            return o
        return o + " | None"
    return "unknown"


def gen_boolop(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # lower_boolop 的逐块移植：join 类型是
    # int/bool 时单槽；其余双槽（tmp 存操作数原值判真，tmp_out 存结果值）；
    # 任一侧 big 时走单槽 + 逐操作数 coerce 的独立分支。
    ty: str = expr_type(m, env, n)
    op: str = head_args(n.head)
    is_and: bool = False
    if op == "and":
        is_and = True
    elif op == "or":
        is_and = False
    else:
        unsup("boolop " + op)
    two_slots: bool = True
    if ty == IR_INT or ty == IR_BOOL:
        two_slots = False
    tmp: int = fn_slot_new(f, ty)
    if two_slots:
        f.ownership.borrow(tmp)
    tmp_out: int = tmp
    if two_slots:
        tmp_out = fn_slot_new(f, ty)
        f.ownership.borrow(tmp_out)
    tag: str = "and"
    if not is_and:
        tag = "or"
    end: int = fn_new_block(f, tag + ".end")
    has_big: bool = False
    # 旧 canonical 序列化保留同类型内置标量的中间块。只有这种情况
    # 才能安全地再次测试原值；混合类型、用户对象必须直接短路。
    legacy_chain: bool = not m.policy.single_evaluation and ty in ("str", "bool", "int")
    hbi: int = 0
    while hbi < len(n.kids):
        operand_type: str = expr_type(m, env, n.kids[hbi])
        if operand_type != ty:
            legacy_chain = False
        if operand_type == "big":
            has_big = True
        hbi += 1
    if has_big:
        i0: int = 0
        while i0 < len(n.kids):
            vt0: str = expr_type(m, env, n.kids[i0])
            v0: int = gen_expr(m, f, env, n.kids[i0])
            e_store_slot(m, f, tmp, coerce(m, f, v0, vt0, ty))
            if i0 + 1 == len(n.kids):
                e_jump(m, f, end)
            else:
                rhs0: int = fn_new_block(f, tag + ".rhs")
                bv0: int = truth_val(m, f, env, v0, vt0)
                if is_and:
                    e_branch(m, f, bv0, rhs0, end)
                else:
                    e_branch(m, f, bv0, end, rhs0)
                fn_switch(f, rhs0)
            i0 += 1
        fn_switch(f, end)
        return e_load_slot(m, f, tmp, ty)
    acc_ty: str = expr_type(m, env, n.kids[0])
    acc: int = gen_expr(m, f, env, n.kids[0])
    e_store_slot(m, f, tmp, acc)
    if two_slots:
        if ty == IR_FLOAT:
            e_store_slot(m, f, tmp_out, coerce(m, f, acc, acc_ty, ty))
        elif acc_ty == IR_FLOAT and ty == "unknown":
            # float 进 unknown 结果槽要装箱（CPYFLOAT），否则真值/重载按裸位模式。
            bx: int = e_call_rt(m, f, "pa_any_from_f64", "unknown", [acc])
            rc_temp_push_unknown(m, f, bx)
            e_store_slot(m, f, tmp_out, bx)
        else:
            e_store_slot(m, f, tmp_out, acc)
    i: int = 1
    while i < len(n.kids):
        load_ty: str = acc_ty
        if ty == IR_FLOAT:
            load_ty = ty
        cur: int = e_load_slot(m, f, tmp, load_ty)
        rhs: int = fn_new_block(f, tag + ".rhs")
        stop: int = end
        if legacy_chain and i + 1 < len(n.kids):
            stop = fn_new_block(f, tag + ".next")
        bv: int = truth_val(m, f, env, cur, load_ty)
        if is_and:
            e_branch(m, f, bv, rhs, stop)
        else:
            e_branch(m, f, bv, stop, rhs)
        fn_switch(f, rhs)
        v: int = gen_expr(m, f, env, n.kids[i])
        acc_ty = expr_type(m, env, n.kids[i])
        e_store_slot(m, f, tmp, v)
        if two_slots:
            if ty == IR_FLOAT:
                e_store_slot(m, f, tmp_out, coerce(m, f, v, acc_ty, ty))
            elif acc_ty == IR_FLOAT and ty == "unknown":
                bx2: int = e_call_rt(m, f, "pa_any_from_f64", "unknown", [v])
                rc_temp_push_unknown(m, f, bx2)
                e_store_slot(m, f, tmp_out, bx2)
            else:
                e_store_slot(m, f, tmp_out, v)
        if stop != end:
            e_jump(m, f, stop)
            fn_switch(f, stop)
        i += 1
    e_jump(m, f, end)
    fn_switch(f, end)
    return e_load_slot(m, f, tmp_out, ty)


def complex_pair(a: str, b: str) -> bool:
    if a == "complex" and (b == "complex" or b == IR_INT or b == IR_BOOL or b == IR_FLOAT):
        return True
    if b == "complex" and (a == IR_INT or a == IR_BOOL or a == IR_FLOAT):
        return True
    return False


def ifexp_join(tb: str, to: str) -> str:
    if tb == to:
        return tb
    if tb == "unknown" or to == "unknown":
        return "unknown"
    if complex_pair(tb, to):
        return "complex"
    if (tb == IR_INT or tb == IR_BOOL) and (to == IR_INT or to == IR_BOOL):
        return IR_INT
    if tb == IR_FLOAT or to == IR_FLOAT:
        if tb == IR_BOOL or to == IR_BOOL:
            unsup("ifexp bool/float mix")
        return IR_FLOAT
    # 空容器洞与具体容器统一：list[T] / list[unknown] → list[T]。
    if tb.startswith("list[") and to.startswith("list[") and tb.endswith("]") and to.endswith("]"):
        eb0: str = tb[5:len(tb) - 1]
        eo0: str = to[5:len(to) - 1]
        if eb0 == "unknown":
            return to
        if eo0 == "unknown":
            return tb
    if tb.startswith("dict[") and to.startswith("dict[") and tb.endswith("]") and to.endswith("]"):
        if tb[5:len(tb) - 1] == "unknown, unknown":
            return to
        if to[5:len(to) - 1] == "unknown, unknown":
            return tb
    unsup("ifexp branch types " + tb + " / " + to)
    return IR_INT


def ifexp_leaf_none(n: Node) -> int:
    if n.kind == "LEAF" and n.head == "Constant(None)":
        return 1
    return 0


def ifexp_same_expr(a: Node, b: Node) -> bool:
    # 同一表达式的结构比较（名称/属性链）；只用于 ifexp 的 None 窄化。
    if a.kind != b.kind:
        return False
    if a.kind == "LEAF":
        return a.head == b.head
    if a.kind == "BIN":
        if a.head != b.head or len(a.kids) != len(b.kids):
            return False
        i: int = 0
        while i < len(a.kids):
            if not ifexp_same_expr(a.kids[i], b.kids[i]):
                return False
            i += 1
        return True
    return False


def ifexp_none_test(test: Node) -> int:
    # 1 = x is not None（true 分支 x 非 None）/ 2 = x is None /
    # 3 = None is not x / 4 = None is x；0 = 其它条件。
    if test.head[0:8] != "Compare":
        return 0
    if len(test.labels) != 1 or len(test.kids) != 2:
        return 0
    op: str = test.labels[0]
    if op not in ("is", "is not"):
        return 0
    ln: int = ifexp_leaf_none(test.kids[0])
    rn: int = ifexp_leaf_none(test.kids[1])
    if rn == 1 and ln == 0:
        return 1 if op == "is not" else 2
    if ln == 1 and rn == 0:
        return 3 if op == "is not" else 4
    return 0


def ifexp_narrow_ty(m: IrMod, env: Env, n: Node, want_body: int) -> str:
    # typecheck 的条件窄化子集：x is not None 的 true 分支（或
    # x is None 的 false 分支）把 Optional[X] 窄成 X。只做表达式级判定
    # （分支就是被测试的那个名字/属性链），不猜其它控制流。
    body: Node = grp(n, "body:")[0]
    orelse: Node = grp(n, "orelse:")[0]
    cur: Node = body
    if want_body == 0:
        cur = orelse
    t: str = expr_type(m, env, cur)
    test: Node = grp(n, "test:")[0]
    kind: int = ifexp_none_test(test)
    if kind == 0:
        return t
    recv: Node = test.kids[0]
    if kind == 3 or kind == 4:
        recv = test.kids[1]
    if not ifexp_same_expr(recv, cur):
        return t
    strip: bool = False
    if want_body == 1 and (kind == 1 or kind == 3):
        strip = True
    if want_body == 0 and (kind == 2 or kind == 4):
        strip = True
    if not strip:
        return t
    inner: str = ty_opt_inner(t)
    if inner != "":
        return inner
    return t


def ifexp_ty(m: IrMod, env: Env, n: Node) -> str:
    if n.line > 0:
        m.cur_line = n.line
    try:
        return ifexp_join(ifexp_narrow_ty(m, env, n, 1), ifexp_narrow_ty(m, env, n, 0))
    except ValueError:
        if n.line > 0:
            m.policy.fail_line = n.line
        raise


def ifexp_coerce_ty(m: IrMod, f: IrFn, v: int, t: str, want: str) -> int:
    if t == want:
        return v
    # bool 是 int 的子类型：coerce(bool -> int) 在 -O0 IR 里是空操作。
    if want == "unknown":
        return coerce(m, f, v, t, want)
    if want == "complex":
        return coerce(m, f, v, t, want)
    if t == IR_BOOL and want == IR_INT:
        return v
    if t == IR_INT and want == IR_FLOAT:
        return builder_def(m, f, IR_FLOAT, rec_unary("convert", v))
    unsup("ifexp branch coerce " + t + " -> " + want)
    return v


def ifexp_coerce(m: IrMod, f: IrFn, env: Env, n: Node, v: int, want: str) -> int:
    t: str = expr_type(m, env, n)
    return ifexp_coerce_ty(m, f, v, t, want)


def bad_elem_members(scope_ctx: PyImportContext, from_ty: str, to_ty: str, fk: int) -> int:
    # dict 的键/值与 set 元素也递归比较容器表示；仅同 kind 的嵌套容器需要转换。
    if fk == 3:
        kf: str = scope_ctx.semantic.types.dict_key(from_ty)
        kt: str = scope_ctx.semantic.types.dict_key(to_ty)
        vf: str = scope_ctx.semantic.types.dict_value(from_ty)
        vt: str = scope_ctx.semantic.types.dict_value(to_ty)
        if elem_domain_diff(kf, kt) == 1 or elem_domain_diff(vf, vt) == 1:
            return 1
        if cont_kind(kf) != 0 and cont_kind(kf) == cont_kind(kt) and bad_elem_nested(scope_ctx, kf, kt) == 1:
            return 1
        if cont_kind(vf) != 0 and cont_kind(vf) == cont_kind(vt) and bad_elem_nested(scope_ctx, vf, vt) == 1:
            return 1
        return 0
    sf: str = scope_ctx.semantic.types.set_element(from_ty)
    st: str = scope_ctx.semantic.types.set_element(to_ty)
    if elem_domain_diff(sf, st) == 1:
        return 1
    if cont_kind(sf) != 0 and cont_kind(sf) == cont_kind(st) and bad_elem_nested(scope_ctx, sf, st) == 1:
        return 1
    return 0


def gen_ifexp(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # lower_ifexp：先分配借槽（new_borrow_slot），
    # 再求 test、发 branch；两分支 coerce 到 join 类型后 store.slot，end 块
    # load.slot。块名完全一致（IR 逐字节契约的一部分）。
    test: Node = grp(n, "test:")[0]
    body: Node = grp(n, "body:")[0]
    orelse: Node = grp(n, "orelse:")[0]
    ty: str = ifexp_ty(m, env, n)
    bty: str = ifexp_narrow_ty(m, env, n, 1)
    oty: str = ifexp_narrow_ty(m, env, n, 0)
    tmp: int = fn_slot_new(f, ty)
    # ifexp 的 join 槽是 new_borrow_slot（借用槽），不是 owned 局部槽。
    # 必须登记到 f.borrow_slots，否则 release_heap_slots 会在函数出口对**借用值**
    # 再发一次 load/dec -> 双重释放（stage2 自举时 SIGSEGV/refcount panic：
    # 源码里 `x if cond else y` 的堆结果就是这个形态）。出口对借用槽
    # 一条指令都不发（连 load/dec/清零都没有），这里。
    f.ownership.borrow(tmp)
    c: int = gen_expr(m, f, env, test)
    c = truth_val(m, f, env, c, expr_type(m, env, test))
    then_b: int = fn_new_block(f, "ifexp.then")
    else_b: int = fn_new_block(f, "ifexp.else")
    end_b: int = fn_new_block(f, "ifexp.end")
    e_branch(m, f, c, then_b, else_b)
    fn_switch(f, then_b)
    bv: int = gen_expr(m, f, env, body)
    bv = ifexp_coerce_ty(m, f, bv, bty, ty)
    e_store_slot(m, f, tmp, bv)
    e_jump(m, f, end_b)
    fn_switch(f, else_b)
    ov: int = gen_expr(m, f, env, orelse)
    ov = ifexp_coerce_ty(m, f, ov, oty, ty)
    e_store_slot(m, f, tmp, ov)
    e_jump(m, f, end_b)
    fn_switch(f, end_b)
    return e_load_slot(m, f, tmp, ty)
    # lower_ifexp：先分配借槽（new_borrow_slot），
    # 再求 test、发 branch；两分支 coerce 到 join 类型后 store.slot，end 块
    # load.slot。块名完全一致（IR 逐字节契约的一部分）。
    test: Node = grp(n, "test:")[0]
    body: Node = grp(n, "body:")[0]
    orelse: Node = grp(n, "orelse:")[0]
    ty: str = ifexp_join(expr_type(m, env, body), expr_type(m, env, orelse))
    tmp: int = fn_slot_new(f, ty)
    # ifexp 的 join 槽是 new_borrow_slot（借用槽），不是 owned 局部槽。
    # 必须登记到 f.borrow_slots，否则 release_heap_slots 会在函数出口对**借用值**
    # 再发一次 load/dec -> 双重释放（stage2 自举时 SIGSEGV/refcount panic：
    # 源码里 `x if cond else y` 的堆结果就是这个形态）。出口对借用槽
    # 一条指令都不发（连 load/dec/清零都没有），这里。
    f.ownership.borrow(tmp)
    c: int = gen_expr(m, f, env, test)
    c = truth_val(m, f, env, c, expr_type(m, env, test))
    then_b: int = fn_new_block(f, "ifexp.then")
    else_b: int = fn_new_block(f, "ifexp.else")
    end_b: int = fn_new_block(f, "ifexp.end")
    e_branch(m, f, c, then_b, else_b)
    fn_switch(f, then_b)
    bv: int = gen_expr(m, f, env, body)
    bv = ifexp_coerce(m, f, env, body, bv, ty)
    e_store_slot(m, f, tmp, bv)
    e_jump(m, f, end_b)
    fn_switch(f, else_b)
    ov: int = gen_expr(m, f, env, orelse)
    ov = ifexp_coerce(m, f, env, orelse, ov, ty)
    e_store_slot(m, f, tmp, ov)
    e_jump(m, f, end_b)
    fn_switch(f, end_b)
    return e_load_slot(m, f, tmp, ty)
