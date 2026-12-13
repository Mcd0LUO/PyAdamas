# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_op.py —— R49：从 lower_op.py 按行序切出（lower_op/lower_print/lower_op_method 三段拼回原顺序；<=1200 行硬限，无逻辑改动）。
# 顺序契约：lower_expr.py → lower_op.py → lower_print.py → lower_op_method.py → lower_call.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def gen_dict_literal(m: IrMod, f: IrFn, env: Env, n: Node, want: str) -> int:
    # stage0 lower_dict：pa_dict_new(hash_kind, key_own, val_own, hslot, eslot)
    # 后按源码顺序逐个 pa_dict_set / pa_dict_update（`**` 解包）；堆键/堆值先
    # retain_elem 一份引用。want 非空时按目标存储类型构造（stage0 typed literal：
    # `d = {1:1}` 的 d 槽被 AugAssign 加宽成 dict[int,float] 后值要 convert）。
    ty: str = want
    if ty == "":
        ty = expr_type(m, env, n)
    kt: str = dict_key_ty(ty)
    vt: str = dict_val_ty(ty)
    if kt == "" or vt == "":
        unsup("dict literal type")
    kk: int = e_const_int(m, f, hash_key_kind_of(kt))
    ko: int = e_const_int(m, f, own_kind_of(kt))
    vo: int = e_const_int(m, f, own_kind_of(vt))
    hs: int = e_const_int(m, f, -1)
    es: int = e_const_int(m, f, -1)
    d: int = e_call_rt(m, f, "pa_dict_new", ty, [kk, ko, vo, hs, es])
    # stage0 lower_dict 用 push_temp（不是 def_heap）：写槽走 retain 而非 take。
    rc_temp_push_borrowed(m, f, d)
    gi: int = 0
    while gi < len(n.groups):
        lab: str = n.groups[gi].label
        if lab == "unpack:":
            gi += 1
            uvn: Node = n.groups[gi].kids[0]
            if ty_is_dict_ty(expr_type(m, env, uvn)) == 0:
                unsup("dict unpack non-dict")
            uv: int = gen_expr(m, f, env, uvn)
            e_call_rt_void(m, f, "pa_dict_update", [d, uv])
            gi += 1
            continue
        if lab != "key:":
            gi += 1
            continue
        kn: Node = n.groups[gi].kids[0]
        gi += 1
        vn: Node = n.groups[gi].kids[0]
        gi += 1
        kty: str = expr_type(m, env, kn)
        k: int = gen_expr(m, f, env, kn)
        k = coerce(m, f, k, kty, kt)
        # stage0 lower_dict：move_fresh 失败才 retain_elem（unknown 域按注册表
        # 保守 retain；fresh 堆值被容器 take 走，标量域不 retain）。
        if take_owned_fresh(m, f, k, kt, kty) == 0:
            retain_elem_kind(m, f, k, own_kind_of(kt), kty)
        vty: str = expr_type(m, env, vn)
        v: int = gen_expr(m, f, env, vn)
        v = coerce(m, f, v, vty, vt)
        if take_owned_fresh(m, f, v, vt, vty) == 0:
            retain_elem_kind(m, f, v, own_kind_of(vt), vty)
        e_call_rt_void(m, f, "pa_dict_set", [d, k, v])
    return d


def big_bin_rt(op: str) -> str:
    if op == "+":
        return "pa_big_add"
    if op == "-":
        return "pa_big_sub"
    if op == "*":
        return "pa_big_mul"
    if op == "//":
        return "pa_big_floordiv"
    if op == "%":
        return "pa_big_mod"
    if op == "**":
        return "pa_big_pow"
    if op == "&":
        return "pa_big_and"
    if op == "|":
        return "pa_big_or"
    if op == "^":
        return "pa_big_xor"
    if op == "<<":
        return "pa_big_lshift"
    if op == ">>":
        return "pa_big_rshift"
    if op == "/":
        return "pa_big_truediv"
    unsup("big binary op " + op)
    return ""


def gen_big_binop(m: IrMod, f: IrFn, env: Env, n: Node, op: str,
                  lt: str, rt: str) -> int:
    # stage0 lower_big_binary：两侧先求值，再按 AST 类型逐个加宽到 big；
    # 运算全走 pa_big_*（真除 / 是 pa_big_truediv，结果 float）。
    rty: str = arith_ty(lt, rt, op)
    exp: str = m.expect
    m.expect = ""
    at: str = lt
    bt: str = rt
    a: int = -1
    b: int = -1
    if is_u64_const_leaf(n.kids[0]) == 1 and lt == "u64":
        at = "big"
        a = gen_big_value(m, f, env, n.kids[0])
    else:
        a = gen_expr(m, f, env, n.kids[0])
    if is_u64_const_leaf(n.kids[1]) == 1 and rt == "u64":
        bt = "big"
        b = gen_big_value(m, f, env, n.kids[1])
    else:
        b = gen_expr(m, f, env, n.kids[1])
    m.expect = exp
    fn: str = big_bin_rt(op)
    a = coerce(m, f, a, at, "big")
    b = coerce(m, f, b, bt, "big")
    if rty == IR_FLOAT:
        return e_call_rt(m, f, fn, IR_FLOAT, [a, b])
    r: int = e_call_rt(m, f, fn, "big", [a, b])
    rc_temp_push(m, f, r)
    return r


# ── R56 covmod：序列重复/拼接、dict 合并、range 值域（stage0 expr_ops/builtin_seq）──
def builtin_dict_ty(m: IrMod, env: Env, n: Node) -> str:
    # R60 cov-set：内建 dict()/dict(d)/dict(pairs)/dict(**kwargs) 的静态结果类型
    # （stage0 typecheck 口径；空实参在带注解期望时取注解类型，见实现）。
    db0: list[Node] = maybe_grp(n, "args:")
    if len(db0) == 0 and m.expect[0:5] == "dict[":
        return m.expect
    return builtin_dict_call_ty(m, env, n)


def builtin_divmod_ty(m: IrMod, env: Env, n: Node) -> str:
    # R57 T-COV：内建 divmod 的静态结果类型（任一实参 big → 两侧加宽到 big，
    # 元组元素类型 big；否则 int/bool 域 → 同构 int 元组）。
    dm0: list[Node] = maybe_grp(n, "args:")
    if len(dm0) != 2:
        unsup("divmod argument count")
    dmt0: str = expr_type(m, env, dm0[0])
    dmt1: str = expr_type(m, env, dm0[1])
    if dmt0 == "big" or dmt1 == "big":
        return "tuple[big, big]"
    if (dmt0 == IR_INT or dmt0 == IR_BOOL) and (dmt1 == IR_INT or dmt1 == IR_BOOL):
        return "tuple[int, int]"
    unsup("divmod on " + dmt0 + "/" + dmt1)
    return ""


def gen_builtin_divmod(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # R57 T-COV：内建 divmod(a, b)（stage0 builtin 的 -O0 形态）：两侧先求值、
    # 再按 AST 类型加宽到 big（int 路径无 coerce），商/余各发一条 bin/pa_big_*，
    # 结果 tuple.new 进临时栈（商/余本身不单独进临时栈，与 stage0 同）。
    dd: list[Node] = maybe_grp(n, "args:")
    if len(dd) != 2:
        unsup("divmod argument count")
    at: str = expr_type(m, env, dd[0])
    bt: str = expr_type(m, env, dd[1])
    if at == "big" or bt == "big":
        # stage0 builtin divmod 的 -O0 序：每个操作数求值后**立即**加宽到 big
        # （divmod(7, a) 的 const.int/pa_big_from_i64 在 load.global a 之前）。
        a: int = gen_expr(m, f, env, dd[0])
        a = coerce(m, f, a, at, "big")
        b: int = gen_expr(m, f, env, dd[1])
        b = coerce(m, f, b, bt, "big")
        q: int = e_call_rt(m, f, "pa_big_floordiv", "big", [a, b])
        r: int = e_call_rt(m, f, "pa_big_mod", "big", [a, b])
        t: int = e_tuple_new(m, f, [q, r], "tuple[big, big]")
        rc_temp_push(m, f, t)
        return t
    if (at != IR_INT and at != IR_BOOL) or (bt != IR_INT and bt != IR_BOOL):
        unsup("divmod on " + at + "/" + bt)
    a2: int = gen_expr(m, f, env, dd[0])
    a2 = coerce(m, f, a2, at, IR_INT)
    b2: int = gen_expr(m, f, env, dd[1])
    b2 = coerce(m, f, b2, bt, IR_INT)
    q2: int = e_bin(m, f, "floordiv", a2, b2)
    r2: int = e_bin(m, f, "mod", a2, b2)
    t2: int = e_tuple_new(m, f, [q2, r2], "tuple[int, int]")
    rc_temp_push(m, f, t2)
    return t2


# R57 T-COV：内建类型对象的静态名字（type(x) 载荷 / isinstance 目标判定口径）。
def ty_static_name(t: str) -> str:
    if t == IR_INT:
        return "int"
    if t == IR_STR:
        return "str"
    if t == IR_FLOAT:
        return "float"
    if t == IR_BOOL:
        return "bool"
    if t == "bytes":
        return "bytes"
    if ty_is_list_ty(t) == 1:
        return "list"
    if ty_is_dict_ty(t) == 1:
        return "dict"
    if ty_is_tuple_ty(t) == 1:
        return "tuple"
    return ""


def exc_isinstance_builtin_name(tn: Node) -> str:
    # R60 cov-exc2：isinstance 目标为**内建异常名**（stage0 builtin_reflect 的
    # 0.954 分支；含 BaseException/OSError/... 全表）→ 返回异常名串。
    if tn.kind != "LEAF" or tn.head[0:5] != "Name(":
        return ""
    nm: str = head_args(tn.head)
    if is_exc_name(nm) == 1:
        return nm
    return ""


def exc_isinstance_class_name(tn: Node) -> str:
    # R60 cov-exc2：isinstance 目标为**自定义/模块异常类**（stage0
    # target->is_exception_class 分支）：返回类原名串（不含模块限定）。
    if tn.kind == "LEAF" and tn.head[0:5] == "Name(":
        nm2: str = head_args(tn.head)
        cix2: int = cls_find(nm2)
        if cix2 >= 0 and CLASSES[cix2].is_exc == 1:
            return nm2
        fr: int = pymod_from_row(nm2)
        if fr >= 0 and PY_FROM_KIND[fr] == 3:
            ci2: int = pymodcls_exc_lookup(PY_FROM_MOD[fr], PY_FROM_MEM[fr])
            if ci2 >= 0:
                return PM_C_NAME[ci2]
        return ""
    return pymodcls_exc_of_node(tn)


def tt_type_code(nm: str) -> int:
    # stage0 common/tag_defs.h PaTypeCode：isinstance 目标的运行期类型码
    #（pa_any_type_is 第三实参）。下标序 = PaTypeCode 值序；未建模名字 -1。
    codes: list[str] = ["bool", "int", "float", "str", "bytes",
                        "list", "dict", "tuple", "set"]
    i: int = 0
    while i < len(codes):
        if codes[i] == nm:
            return i + 1
        i += 1
    return -1

def gen_builtin_isinstance(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # R57 T-COV：内建 isinstance(x, T)（stage0 builtin_reflect 的 -O0 常量折叠）：
    # 静态类型可判定时**不求值实参**，直接 const bool（与 stage0 -O0 逐字节同形）。
    # 目标只认内建类型名；类目标走运行期 pa_is_instance_of，本子集未建模 → fail-closed。
    ia: list[Node] = maybe_grp(n, "args:")
    if len(ia) != 2:
        unsup("isinstance argument count")
    tn: Node = ia[1]
    st: str = expr_type(m, env, ia[0])
    # R60 cov-exc2：isinstance 的异常类目标（stage0 builtin_reflect 的三个异常
    # 分支：内建异常名 / 自定义异常类 / 模块异常类）→ 运行期 pa_is_exc(值, 类名串)。
    # 静态已知非异常类型 → const false（**不求值**实参，stage0 同口径）。
    eb: str = exc_isinstance_builtin_name(tn)
    ec: str = ""
    if eb == "":
        ec = exc_isinstance_class_name(tn)
    if eb != "" or ec != "":
        okx: int = 0
        if st == "unknown" or st == IR_EXC or is_exc_name(st) == 1:
            okx = 1
        elif eb != "":
            # 内建异常名目标：stage0 的 0.954 分支还接受 Class 静态类型（富异常
            # 实例/普通类实例/模块类实例）→ 运行期判（运行期给 false）。
            if ty_is_cls(st) == 1 or pymodcls_is_ty(st) == 1 or pymodcls_is_exc_ty(st) == 1:
                okx = 1
            elif natcls_is_ty(st) == 1:
                okx = 1
        nmx: str = eb
        if nmx == "":
            nmx = ec
        if okx == 0:
            return e_const_bool(m, f, 0)
        vx: int = gen_expr(m, f, env, ia[0])
        sx: int = e_const_str(m, f, intern_str(m, nmx))
        return e_call_rt(m, f, "pa_is_exc", IR_BOOL, [vx, sx])
    if tn.kind != "LEAF" or tn.head[0:5] != "Name(":
        unsup("isinstance target shape")
    nm: str = head_args(tn.head)
    tgt: str = ty_static_name(st)
    hit: int = 0
    if nm == "object":
        # R58 B13：object 目标恒真（stage0 静态折叠口径）。
        return e_const_bool(m, f, 1)
    if nm == "int":
        if st == IR_BOOL:
            hit = 1
        elif tgt == "int":
            hit = 1
    elif nm == "bool" or nm == "str" or nm == "float" or nm == "bytes":
        if tgt == nm:
            hit = 1
    elif nm == "list" or nm == "dict" or nm == "tuple":
        if tgt == nm:
            hit = 1
    elif nm == "set":
        # R74 模块链：copy.py 的 isinstance(x, set)（stage0 builtin_reflect
        # 的 kind_is(Set) 分支；此前漏 set 目标 → fail-closed）。
        if tgt == "set":
            hit = 1
    elif cls_find(nm) >= 0:
        # R59 m4-parity：类目标（stage0 builtin_reflect 的 Class 分支）——运行期
        # pa_is_instance_of(值, 类 id)。类 id = fnv1a64("__main__." + 类名) 的
        # 有符号 int64（stage0 module_symbols 的类 id 口径）。
        v: int = gen_expr(m, f, env, ia[0])
        cid: int = e_const_int(m, f, cls_id_hash(mod_runtime_name() + "." + nm))
        return e_call_rt(m, f, "pa_is_instance_of", IR_BOOL, [v, cid])
    else:
        # R71 B06：变量形式的类对象值（静态类型 type[C]）目标按类折叠
        # （stage0 的 ClassObj 目标分支：静态已知时 const bool）。
        cvt9: str = class_val_ty(m, env, tn)
        if cvt9 != "":
            cnv9: str = cvt9[5:len(cvt9) - 1]
            if st == cnv9:
                return e_const_bool(m, f, 1)
            if st != "unknown" and cls_find(st) >= 0:
                tci9: int = cls_find(st)
                if mi_mro_has(CLASSES[tci9].mro, cls_find(cnv9)) == 1:
                    return e_const_bool(m, f, 1)
            if st == "unknown":
                v9: int = gen_expr(m, f, env, ia[0])
                cid9: int = e_const_int(m, f, cls_id_hash(mod_runtime_name() + "." + cnv9))
                return e_call_rt(m, f, "pa_is_instance_of", IR_BOOL, [v9, cid9])
            return e_const_bool(m, f, 0)
        unsup("isinstance target " + nm)
    if tgt == "" and hit == 0:
        # R60 cov-exc2：静态类型已定型（异常值/类实例/None/函数值/...）却不属于
        # 任何已建模的内建类型族 → stage0 的 kind_is 全不命中 → const false
        #（object 目标已在上面恒真返回；type 目标仍 fail-closed）。
        if st == "":
            unsup("isinstance of " + st)
        if ty_union_domain(st) == 1:
            # R73 P0（生产 type_tags 档）：stage0 builtin_reflect 的 P2 分支 ——
            # unknown 值域的内建目标改走运行期标签判定 pa_any_type_is(v, 0, code)，
            # 而非 TYPE_TAGS=0 契约档的探针/const false 口径（后者对 int/bool/
            # bytes/None/tuple/set 静默恒假，见 docs/arch/165 §4.4）。
            if lower_type_tags() == 1:
                code: int = tt_type_code(nm)
                if code >= 0:
                    vtt: int = gen_expr(m, f, env, ia[0])
                    return e_call_rt(m, f, "pa_any_type_is", IR_BOOL,
                                     [vtt, e_const_int(m, f, 0),
                                      e_const_int(m, f, code)])
            # R69 B02：unknown 值域（含显式联合）静态类型 —— stage0 builtin_reflect
            # 在 TYPE_TAGS 关闭（canonical 口径）下的分支：可运行期探针的内建走
            # pa_is_str/pa_is_seq/pa_is_dict/pa_is_complex/pa_any_is_float（求值实参）；
            # 判不准的内建（int/bool/bytes/range/type/...）const false（不求值）。
            if nm == "str":
                return e_call_rt(m, f, "pa_is_str", IR_BOOL, [gen_expr(m, f, env, ia[0])])
            if nm == "list" or nm == "tuple":
                return e_call_rt(m, f, "pa_is_seq", IR_BOOL, [gen_expr(m, f, env, ia[0])])
            if nm == "dict":
                return e_call_rt(m, f, "pa_is_dict", IR_BOOL, [gen_expr(m, f, env, ia[0])])
            if nm == "complex":
                return e_call_rt(m, f, "pa_is_complex", IR_BOOL, [gen_expr(m, f, env, ia[0])])
            if nm == "float":
                return e_call_rt(m, f, "pa_any_is_float", IR_BOOL, [gen_expr(m, f, env, ia[0])])
            return e_const_bool(m, f, 0)
        return e_const_bool(m, f, 0)
    return e_const_bool(m, f, hit)


def ty_is_range_ty(t: str) -> int:
    if t == "range":
        return 1
    if len(t) > 6 and t[0:6] == "range[" and t[len(t) - 1] == "]":
        return 1
    return 0


def range_attr_ty(attr: str) -> str:
    # range 的三个只读属性（stage0 RtFn::RangeFirst/Step/Stop）。
    if attr == "start" or attr == "stop" or attr == "step":
        return IR_INT
    unsup("range attribute ." + attr)
    return ""


def range_call_ty(m: IrMod, env: Env, n: Node) -> str:
    # stage0 typecheck：range(start,stop,step) 实参必须是数值域，结果 range[int]。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 3:
        unsup("range() 参数个数")
    i: int = 0
    while i < len(args):
        at: str = expr_type(m, env, args[i])
        # R74 模块链：unknown 实参按 int 域直通（stage0 typecheck 允许 unknown，
        # coerce(unknown→int) 是机器字直通；stdlib/calendar.py 的推导式循环）。
        if at != IR_INT and at != IR_BOOL and at != "unknown":
            unsup("range() 实参类型 " + at + " @line " + str(m.cur_line))
        i += 1
    return "range[int]"


def seq_ty_ok(t: str) -> int:
    if t == IR_STR or t == "bytes":
        return 1
    if ty_is_list_ty(t) == 1 or ty_is_tuple_ty(t) == 1:
        return 1
    return 0


def seq_rep_ty(t: str) -> str:
    # 重复结果类型（stage0 typecheck 口径）：str/bytes/list 原样；同构 tuple
    # → tuple[E, ...]（变长）。
    if t == IR_STR or t == "bytes":
        return t
    if ty_is_list_ty(t) == 1:
        return t
    ets: list[str] = tuple_elem_tys(t)
    if len(ets) == 2 and ets[1] == "...":
        return t
    if len(ets) >= 1:
        i: int = 1
        while i < len(ets):
            if ets[i] != ets[0]:
                unsup("tuple repeat on heterogeneous " + t)
            i += 1
        return "tuple[" + ets[0] + ", ...]"
    unsup("tuple repeat on " + t)
    return ""


def seq_concat_ty(lt: str, rt: str) -> str:
    # list+list 同基因；tuple+tuple 逐元素拼接（stage0 typecheck 的定长展开）。
    if ty_is_list_ty(lt) == 1 and ty_is_list_ty(rt) == 1:
        if list_inner_ty(lt) != list_inner_ty(rt):
            unsup("list concat elem mismatch: " + lt + " + " + rt)
        return lt
    if ty_is_tuple_ty(lt) == 1 and ty_is_tuple_ty(rt) == 1:
        ea: list[str] = tuple_elem_tys(lt)
        eb: list[str] = tuple_elem_tys(rt)
        if (len(ea) == 2 and ea[1] == "...") or (len(eb) == 2 and eb[1] == "..."):
            if len(ea) == 2 and len(eb) == 2 and ea[0] == eb[0]:
                return "tuple[" + ea[0] + ", ...]"
            unsup("tuple concat with variadic")
        s: str = "tuple["
        i: int = 0
        while i < len(ea):
            if i > 0:
                s += ", "
            s += ea[i]
            i += 1
        i = 0
        while i < len(eb):
            s += ", " + eb[i]
            i += 1
        return s + "]"
    return ""


def binop_seq_ty(op: str, lt: str, rt: str) -> str:
    if op == "*":
        if (rt == IR_INT or rt == IR_BOOL) and seq_ty_ok(lt) == 1:
            return seq_rep_ty(lt)
        if (lt == IR_INT or lt == IR_BOOL) and seq_ty_ok(rt) == 1:
            return seq_rep_ty(rt)
        return ""
    if op == "+":
        return seq_concat_ty(lt, rt)
    if op == "|":
        if dict_key_ty(lt) != "" and dict_key_ty(rt) != "":
            return lt
    return ""


def gen_seq_repeat(m: IrMod, f: IrFn, env: Env, n: Node, lt: str, rt: str) -> int:
    # stage0 expr_ops.cpp：两侧按序求值，再把次数 coerce 到 int，调
    # Str/Bytes/List Repeat；结果 def_heap（push_temp + fresh）。
    a: int = gen_expr(m, f, env, n.kids[0])
    b: int = gen_expr(m, f, env, n.kids[1])
    seq_ty: str = lt
    seq_v: int = a
    cnt_v: int = b
    cnt_ty: str = rt
    if seq_ty_ok(rt) == 1:
        seq_ty = rt
        seq_v = b
        cnt_v = a
        cnt_ty = lt
    cnt_v = coerce(m, f, cnt_v, cnt_ty, IR_INT)
    rty: str = seq_rep_ty(seq_ty)
    fn: str = "pa_list_repeat"
    if seq_ty == IR_STR:
        fn = "pa_str_repeat"
    elif seq_ty == "bytes":
        fn = "pa_bytes_repeat"
    v: int = e_call_rt(m, f, fn, rty, [seq_v, cnt_v])
    rc_temp_push(m, f, v)
    return v


def gen_seq_concat(m: IrMod, f: IrFn, env: Env, n: Node, lt: str, rt: str) -> int:
    # stage0 expr_ops.cpp：list/tuple 拼接 = ListCopy(左) → push_temp+fresh →
    # ListExtend(拷贝, 右)。拷贝的 IR 类型标注为**结果类型**（stage0 同）。
    a: int = gen_expr(m, f, env, n.kids[0])
    b: int = gen_expr(m, f, env, n.kids[1])
    rty: str = seq_concat_ty(lt, rt)
    if rty == "":
        unsup("seq concat " + lt + " + " + rt)
    v: int = e_call_rt(m, f, "pa_list_copy", rty, [a])
    rc_temp_push(m, f, v)
    e_call_rt_void(m, f, "pa_list_extend", [v, b])
    return v


def gen_dict_union(m: IrMod, f: IrFn, env: Env, n: Node, lt: str) -> int:
    # stage0 expr_ops.cpp：dict | dict = DictCopy(左) → push_temp+fresh →
    # DictUpdate(拷贝, 右)。
    a: int = gen_expr(m, f, env, n.kids[0])
    b: int = gen_expr(m, f, env, n.kids[1])
    v: int = e_call_rt(m, f, "pa_dict_copy", lt, [a])
    rc_temp_push(m, f, v)
    e_call_rt_void(m, f, "pa_dict_update", [v, b])
    return v


# ── R79：用户类/模块类的算术运算符（stage0 lower/expr_dunder.cpp 的
# lower_dunder_binop + dunder_call 的 -O0 形态）────────────────────────────
def emit_cls_dunder2(m: IrMod, f: IrFn, ci: Cls, mi: int, recv: int,
                     other: int, aty: str) -> int:
    # 二元 dunder：实参按形参类型 coerce 后 vcall；返回堆值走 def_heap 口径
    # （rc_temp + fresh），标量域不登记。
    av: int = coerce(m, f, other, aty, ci.lk_ptys[mi][1])
    ret: str = ci.lk_rets[mi]
    if ret == "":
        unsup("class " + ci.name + "." + ci.lk_names[mi] + " return type not inferred")
    res: int = e_vcall(m, f, ci.lk_slots[mi], ret, [recv, av])
    rc_method_result(m, f, res, ret)
    return res


def emit_pm_dunder2(m: IrMod, f: IrFn, ci: int, row: int, recv: int,
                    other: int, aty: str) -> int:
    # 模块类二元 dunder（方法表 PM_*；槽 = 模块内方法名首现序）。
    pt: str = PM_M_PTYS[row][0]
    ret: str = PM_M_RET[row]
    if ret == "":
        unsup("module class " + PM_C_NAME[ci] + "." + PM_M_NAME[row] +
              " return type not annotated")
    if pt != "" and pt != "unknown" and pt != aty:
        other = coerce(m, f, other, aty, pt)
    res: int = e_vcall(m, f, PM_M_SLOT[row], ret, [recv, other])
    rc_method_result(m, f, res, ret)
    return res


def gen_dunder_binop_side(m: IrMod, f: IrFn, env: Env, n: Node, st: str,
                          ot: str, name: str, mirror: int) -> int:
    # 一侧（mirror=0 左操作数正向 / =1 右操作数反射）的 dunder 分派；
    # -1 = 没有可用实现（调用方继续 stage0 的后续分支）。
    ci: int = cls_find(st)
    if ci >= 0 and CLASSES[ci].is_exc == 0:
        mi: int = cls_lk_find(CLASSES[ci], name)
        if mi < 0 or dunder_lk_sig_ok(CLASSES[ci], mi, 1) == 0:
            return -1
        if dunder_arg_ok(CLASSES[ci].lk_ptys[mi][1], ot) == 0:
            return -1
        va: int = gen_expr(m, f, env, n.kids[0])
        vb: int = gen_expr(m, f, env, n.kids[1])
        if mirror == 1:
            return emit_cls_dunder2(m, f, CLASSES[ci], mi, vb, va, ot)
        return emit_cls_dunder2(m, f, CLASSES[ci], mi, va, vb, ot)
    pci: int = pymodcls_by_ty(st)
    if pci >= 0:
        row: int = pymodcls_method_row(pci, name)
        if row < 0 or PM_M_KIND[row] != 0 or len(PM_M_PTYS[row]) != 1:
            return -1
        if PM_M_PTYS[row][0][0:1] == "*":
            return -1
        if dunder_arg_ok(PM_M_PTYS[row][0], ot) == 0:
            return -1
        va2: int = gen_expr(m, f, env, n.kids[0])
        vb2: int = gen_expr(m, f, env, n.kids[1])
        if mirror == 1:
            return emit_pm_dunder2(m, f, pci, row, vb2, va2, ot)
        return emit_pm_dunder2(m, f, pci, row, va2, vb2, ot)
    return -1


def gen_dunder_binop(m: IrMod, f: IrFn, env: Env, n: Node, op: str,
                     lt: str, rt: str) -> int:
    # stage0 lower_dunder_binop：先左操作数的 __add__ 等，再右操作数的 __radd__
    # 等；两侧先左后右求值（IR 顺序与 stage0 一致）。
    nm: list[str] = dunder_binop_names(op)
    if len(nm) == 0:
        return -1
    r: int = gen_dunder_binop_side(m, f, env, n, lt, rt, nm[0], 0)
    if r >= 0:
        return r
    return gen_dunder_binop_side(m, f, env, n, rt, lt, nm[1], 1)


def gen_dunder_unary_named(m: IrMod, f: IrFn, env: Env, arg: Node,
                           oty: str, name: str) -> int:
    # 一元 dunder（__neg__/__pos__/__invert__/__abs__）：先求值操作数再 vcall，
    # 返回类型 = 方法声明返回类型（堆值 def_heap 口径）。
    ci: int = cls_find(oty)
    if ci >= 0 and CLASSES[ci].is_exc == 0:
        mi: int = cls_lk_find(CLASSES[ci], name)
        if mi < 0 or dunder_lk_sig_ok(CLASSES[ci], mi, 0) == 0:
            return -1
        ret: str = CLASSES[ci].lk_rets[mi]
        if ret == "":
            ret = "unknown"
        v: int = gen_expr(m, f, env, arg)
        res: int = e_vcall(m, f, CLASSES[ci].lk_slots[mi], ret, [v])
        rc_method_result(m, f, res, ret)
        return res
    pci: int = pymodcls_by_ty(oty)
    if pci >= 0:
        row: int = pymodcls_method_row(pci, name)
        if row < 0 or PM_M_KIND[row] != 0 or len(PM_M_PTYS[row]) != 0:
            return -1
        ret2: str = PM_M_RET[row]
        if ret2 == "":
            unsup("module class " + PM_C_NAME[pci] + "." + name +
                  " return type not annotated")
        v2: int = gen_expr(m, f, env, arg)
        res2: int = e_vcall(m, f, PM_M_SLOT[row], ret2, [v2])
        rc_method_result(m, f, res2, ret2)
        return res2
    return -1


def gen_dunder_unary(m: IrMod, f: IrFn, env: Env, n: Node, op: str) -> int:
    # stage0 lower_unary 的类实例分支；-1 = 非类/无实现（走原有数值路径）。
    name: str = dunder_unary_name(op)
    if name == "":
        return -1
    oty: str = expr_type(m, env, n.kids[0])
    # R80：unknown 值域的一元 ~（stage0 lower_unary：needs_dynamic_big 时
    # AnyInvert(v, any_desc)，运行期按标签分派 big/int；结果 push_temp_unknown，
    # -O0 无 tag 变体，desc 常量只影响 IR 形态）。
    if op == "~" and PROG_FLAGS[0] == 1 and ty_union_domain(oty) == 1:
        vu: int = gen_expr(m, f, env, n.kids[0])
        uv: int = e_call_rt(m, f, "pa_any_invert", "unknown",
                            [vu, e_const_int(m, f, any_desc_of("unknown"))])
        rc_temp_push_unknown(m, f, uv)
        return uv
    return gen_dunder_unary_named(m, f, env, n.kids[0], oty, name)


def gen_binop(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    op: str = head_args(n.head)
    kind: str = ""
    if op == "+":
        kind = "add"
    elif op == "-":
        kind = "sub"
    elif op == "*":
        kind = "mul"
    elif op == "/":
        kind = "div"
    elif op == "//":
        kind = "floordiv"
    elif op == "%":
        kind = "mod"
    elif op == "**":
        kind = "pow"
    elif op == "&":
        kind = "and"
    elif op == "|":
        kind = "or"
    elif op == "^":
        kind = "xor"
    elif op == "<<":
        kind = "shl"
    elif op == ">>":
        kind = "shr"
    else:
        unsup("binary op " + op + " (IR 形态超出 asm.py 子集)")
    lt: str = expr_type(m, env, n.kids[0])
    rt: str = expr_type(m, env, n.kids[1])
    # R63 B02：Optional 操作数的值面分派按内层类型（stage0 窄化后的 expr
    # 静态类型）；IR 类型文本/coerce 仍用原 Optional 形态（槽类型不变）。
    lts: str = ty_opt_strip(lt)
    rts: str = ty_opt_strip(rt)
    # stage0 expr_ops lower_binop：str/bytes 的 % 先于 Path/序列分支处理。
    if op == "%" and (lt == IR_STR or lt == "bytes"):
        return gen_percent_format(m, f, env, n, lt)
    # R57 T-COV B04：Path / str → pa_path_join（stage0 expr_ops.cpp 的 Path
    # __truediv__ 分支；结果 push_temp + fresh，写槽走 take）。
    if op == "/" and lt == "pathlib.Path":
        if rt != IR_STR:
            unsup("Path / " + rt)
        pv0: int = gen_expr(m, f, env, n.kids[0])
        sv0: int = gen_expr(m, f, env, n.kids[1])
        pj: int = e_call_rt(m, f, "pa_path_join", "pathlib.Path", [pv0, sv0])
        rc_temp_push(m, f, pj)
        return pj
    if op == "+" and lt == IR_STR and rt == IR_STR:
        a1: int = gen_expr(m, f, env, n.kids[0])
        b1: int = gen_expr(m, f, env, n.kids[1])
        v1: int = e_bin_ty(m, f, "add", IR_STR, a1, b1)
        rc_temp_push(m, f, v1)
        return v1
    if op == "+" and lt == "bytes" and rt == "bytes":
        # stage0 expr_ops.cpp：bytes + bytes 与 str + str 同走通用 Bin（bin.add，
        # 结果类型 bytes），不是 pa_bytes_concat（那是 += 的 stmt_assign 形态）。
        ab1: int = gen_expr(m, f, env, n.kids[0])
        bb1: int = gen_expr(m, f, env, n.kids[1])
        vb1: int = e_bin_ty(m, f, "add", "bytes", ab1, bb1)
        rc_temp_push(m, f, vb1)
        return vb1
    sq: str = binop_seq_ty(op, lts, rts)
    if sq != "":
        if op == "*":
            return gen_seq_repeat(m, f, env, n, lts, rts)
        if op == "|":
            return gen_dict_union(m, f, env, n, lts)
        return gen_seq_concat(m, f, env, n, lts, rts)
    if ty_is_set_ty(lts) == 1 and ty_is_set_ty(rts) == 1:
        if op == "|" or op == "&" or op == "-" or op == "^":
            return gen_set_binop(m, f, env, n, op, lts, rts)
        unsup("binary op " + op + " on sets")
    # 用户类/模块类实例的算术运算（stage0 expr_ops.cpp：list/dict 分支之后、
    # complex/big/unknown/数值分支之前；先左操作数再右操作数反射版）。
    if (ty_is_cls(lts) == 1 or ty_is_cls(rts) == 1 or
            pymodcls_is_ty(lts) == 1 or pymodcls_is_ty(rts) == 1):
        dbv: int = gen_dunder_binop(m, f, env, n, op, lts, rts)
        if dbv >= 0:
            return dbv
    if lts == "big" or rts == "big":
        return gen_big_binop(m, f, env, n, op, lts, rts)
    if lt == "unknown" or rt == "unknown":
        # stage0 expr_ops lower_binop 的 unknown 域分支：任一侧 unknown 且结果
        # 类型 unknown → pa_any_arith(aop, l, r, any_desc(l), any_desc(r))，
        # 结果 unknown 走 push_temp_unknown（静态类型可能是整数也可能是堆盒）。
        # R80：needs_dynamic_big 时先试 lower_any_big_binary —— & | ^ ** << >>
        # 走 pa_any_big_binary(code, l, r, desc(l), desc(r))，运行期按 big/int/u64
        # 分派（400_big_dynamic_ops 的 object & object / object ** 2）。
        if PROG_FLAGS[0] == 1:
            bcode: int = any_big_binary_code(op)
            if bcode >= 0:
                ba: int = gen_expr(m, f, env, n.kids[0])
                bb: int = gen_expr(m, f, env, n.kids[1])
                bop: int = e_const_int(m, f, bcode)
                bdl: int = e_const_int(m, f, any_big_desc(lts))
                bdr: int = e_const_int(m, f, any_big_desc(rts))
                bv: int = e_call_rt(m, f, "pa_any_big_binary", "unknown",
                                    [bop, ba, bb, bdl, bdr])
                rc_temp_push_unknown(m, f, bv)
                return bv
        aop: int = any_arith_code(op)
        ua: int = gen_expr(m, f, env, n.kids[0])
        ub: int = gen_expr(m, f, env, n.kids[1])
        opv: int = e_const_int(m, f, aop)
        dl: int = e_const_int(m, f, any_desc_of(lt))
        dr: int = e_const_int(m, f, any_desc_of(rt))
        uv: int = e_call_rt(m, f, "pa_any_arith", "unknown", [opv, ua, ub, dl, dr])
        rc_temp_push_unknown(m, f, uv)
        return uv
    if is_num_ty(lts) == 0 or is_num_ty(rts) == 0:
        unsup("binary op " + op + " on non-int")
    rty: str = arith_ty(lts, rts, op)
    # stage0：两侧先求值，再按 AST 类型逐个 coerce 到结果类型（-O0 口径）。
    a: int = gen_expr(m, f, env, n.kids[0])
    b: int = gen_expr(m, f, env, n.kids[1])
    a = coerce(m, f, a, lt, rty)
    b = coerce(m, f, b, rt, rty)
    return e_bin_ty(m, f, kind, rty, a, b)
