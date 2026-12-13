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
        if at != IR_INT and at != IR_BOOL:
            unsup("range() 实参类型 " + at)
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
    if lts == "big" or rts == "big":
        return gen_big_binop(m, f, env, n, op, lts, rts)
    if lt == "unknown" or rt == "unknown":
        # stage0 expr_ops lower_binop 的 unknown 域分支：任一侧 unknown 且结果
        # 类型 unknown → pa_any_arith(aop, l, r, any_desc(l), any_desc(r))，
        # 结果 unknown 走 push_temp_unknown（静态类型可能是整数也可能是堆盒）。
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


def gen_big_compare(m: IrMod, f: IrFn, env: Env, n: Node, kind: str,
                    lt: str, rt: str) -> int:
    # stage0 compare_ops：big/big、big/int 走 pa_big_cmp；big/float 用精确
    # 混比 pa_big_cmp_f64（NaN=-2，序比较再与「!= -2」取 and）。
    exp: str = m.expect
    m.expect = ""
    ct_a: str = lt
    ct_b: str = rt
    a: int = -1
    b: int = -1
    if is_u64_const_leaf(n.kids[0]) == 1 and lt == "u64":
        ct_a = "big"
        a = gen_big_value(m, f, env, n.kids[0])
    else:
        a = gen_expr(m, f, env, n.kids[0])
    if is_u64_const_leaf(n.kids[1]) == 1 and rt == "u64":
        ct_b = "big"
        b = gen_big_value(m, f, env, n.kids[1])
    else:
        b = gen_expr(m, f, env, n.kids[1])
    m.expect = exp
    if lt == IR_FLOAT or rt == IR_FLOAT:
        lb: int = 0
        if lt == "big":
            lb = 1
        bv: int = -1
        fv: int = -1
        if lb == 1:
            bv = a
            fv = b
        else:
            bv = b
            fv = a
        cv: int = e_call_rt(m, f, "pa_big_cmp_f64", IR_INT, [bv, fv])
        zero: int = e_const_int(m, f, 0)
        if kind == "eq" or kind == "ne":
            return e_cmp(m, f, kind, cv, zero)
        ordk: str = kind
        if lb == 0:
            if kind == "lt":
                ordk = "gt"
            elif kind == "le":
                ordk = "ge"
            elif kind == "gt":
                ordk = "lt"
            elif kind == "ge":
                ordk = "le"
        c1: int = e_cmp(m, f, ordk, cv, zero)
        neg2: int = e_const_int(m, f, -2)
        c2: int = e_cmp(m, f, "ne", cv, neg2)
        return e_bin_ty(m, f, "and", IR_BOOL, c1, c2)
    a = coerce(m, f, a, ct_a, "big")
    b = coerce(m, f, b, ct_b, "big")
    cv2: int = e_call_rt(m, f, "pa_big_cmp", IR_INT, [a, b])
    return e_cmp(m, f, kind, cv2, e_const_int(m, f, 0))




def any_arith_code(op: str) -> int:
    # stage0 expr_ops.cpp any_arith_op（与 runtime/rt_any.c 的 PA_ANY_ARITH 对应）。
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


def any_cmp_code(kind: str) -> int:
    # stage0 compare_ops.cpp any_cmp_op（Eq/Ne/Lt/Le/Gt/Ge → 0..5）。
    if kind == "eq":
        return 0
    if kind == "ne":
        return 1
    if kind == "lt":
        return 2
    if kind == "le":
        return 3
    if kind == "gt":
        return 4
    if kind == "ge":
        return 5
    unsup("unknown-domain comparison op " + kind)
    return -1


def any_desc_of(t: str) -> int:
    # stage0 lower/any_desc.h：静态域描述符（'x' 未知 / 'f' float / 's' str /
    # 'b' big / 'i' int,bool,None / 'o' 其它堆）。
    if t == "" or t == "unknown":
        return 120
    if t == IR_FLOAT:
        return 102
    if t == IR_STR:
        return 115
    if t == "big":
        return 98
    if t == IR_INT or t == IR_BOOL or t == IR_NONE:
        return 105
    if is_heap(t) == 1:
        return 111
    return 105
def gen_compare(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    if len(n.labels) != 1 or len(n.kids) != 2:
        unsup("chained comparison")
    op: str = n.labels[0]
    # R57 T-COV：type(expr) == T / != T 的常量折叠（stage0 -O0 实测形态）：
    # 先求值 expr（值丢弃）→ const.str(expr 静态类型名) + mov ; type →
    # const.str(目标类型名) + mov ; type → 比较结果按名字相等直接 const bool。
    if op == "==" or op == "!=":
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
            gen_expr(m, f, env, targ[0])
            stt: str = expr_type(m, env, targ[0])
            snt: str = ty_static_name(stt)
            if snt == "":
                unsup("type() of " + stt)
            nmt: str = head_args(tc1.head)
            if nmt != "int" and nmt != "str" and nmt != "float" and nmt != "bool" and nmt != "bytes" and nmt != "list" and nmt != "dict" and nmt != "tuple":
                unsup("type() comparison with " + nmt)
            e1: int = e_const_str(m, f, intern_str(m, snt))
            fn_def(m, f, "type", "mov " + vs(e1))
            e2: int = e_const_str(m, f, intern_str(m, nmt))
            fn_def(m, f, "type", "mov " + vs(e2))
            eqv: int = 0
            if snt == nmt:
                eqv = 1
            if op == "!=":
                eqv = 1 - eqv
            return e_const_bool(m, f, eqv)
    kind: str = ""
    if op == "<":
        kind = "lt"
    elif op == "<=":
        kind = "le"
    elif op == ">":
        kind = "gt"
    elif op == ">=":
        kind = "ge"
    elif op == "==":
        kind = "eq"
    elif op == "!=":
        kind = "ne"
    elif op == "in" or op == "not in":
        return gen_contains(m, f, env, n, op)
    elif op == "is" or op == "is not":
        return gen_identity_compare(m, f, env, n, op)
    else:
        unsup("comparison op " + op)
    lt: str = expr_type(m, env, n.kids[0])
    rt: str = expr_type(m, env, n.kids[1])
    # R58 B13：type 对象比较（type(x) == int 等）按静态类型名常量折叠。
    if lt == "type" or rt == "type":
        if lt != "type" or rt != "type":
            unsup("type comparison with " + lt + "/" + rt)
        return gen_type_compare(m, f, env, n, kind)
    if op == "==" or op == "!=":
        return gen_eq_ne(m, f, env, n, kind)
    # 以下只剩大小比较（< <= > >=）。stage0 lower_cmp_single 的顺序：
    # dunder __lt__/__le__/__gt__/__ge__ → 容器编译期报错 → str/bytes →
    # big → unknown 域 → 数值域。
    dcv: int = gen_dunder_cmp(m, f, env, n, kind)
    if dcv >= 0:
        return dcv
    # R37 G12：str 比较（< <= > >=）在 IR 里仍是 cmp.*（操作数是 str），
    # 内容比较由后端（pa_str_cmp）完成；这里只放行类型。
    if lt == IR_STR or rt == IR_STR:
        if lt != IR_STR or rt != IR_STR:
            unsup("comparison str with " + lt + "/" + rt)
        a0: int = gen_expr(m, f, env, n.kids[0])
        b0: int = gen_expr(m, f, env, n.kids[1])
        return e_cmp(m, f, kind, a0, b0)
    # R57 T-COV：bytes 比较（stage0 IR 同为 cmp.*，后端走 pa_bytes_cmp）。
    if lt == "bytes" or rt == "bytes":
        if lt != "bytes" or rt != "bytes":
            unsup("comparison bytes with " + lt + "/" + rt)
        ab0: int = gen_expr(m, f, env, n.kids[0])
        bb0: int = gen_expr(m, f, env, n.kids[1])
        return e_cmp(m, f, kind, ab0, bb0)
    # 容器的大小比较：stage0 在 lower 期报 "ordering comparison on ... is not
    # supported by the code generator yet" 并给常量；canonical 语料不会出现
    # （stage0 自己就拒绝），这里 fail-closed。
    if ty_is_list_ty(lt) == 1 or ty_is_list_ty(rt) == 1:
        unsup("comparison list with " + lt + "/" + rt)
    if ty_is_seq_ty(lt) == 1 or ty_is_seq_ty(rt) == 1:
        unsup("tuple ordering comparison")
    if ty_is_dict_ty(lt) == 1 or ty_is_dict_ty(rt) == 1:
        unsup("dict ordering comparison")
    if ty_is_set_ty(lt) == 1 or ty_is_set_ty(rt) == 1:
        # R60 cov-set：set 的 </<=/>/>=（stage0 pa_set_cmp，mode Le/Lt/Ge/Gt）。
        if ty_is_set_ty(lt) == 0 or ty_is_set_ty(rt) == 0:
            unsup("comparison set with " + lt + "/" + rt)
        return gen_set_compare(m, f, env, n, op, lt, rt)
    if lt == "big" or rt == "big":
        return gen_big_compare(m, f, env, n, kind, lt, rt)
    if lt == "unknown" or rt == "unknown":
        # stage0 compare_ops：任一侧 unknown → pa_any_cmp(cop, l, r, desc(l), desc(r))
        # （按运行期标签分派 int/boxed float/str 混比）。
        cop: int = any_cmp_code(kind)
        ca: int = gen_expr(m, f, env, n.kids[0])
        cb: int = gen_expr(m, f, env, n.kids[1])
        cv: int = e_const_int(m, f, cop)
        cdl: int = e_const_int(m, f, any_desc_of(lt))
        cdr: int = e_const_int(m, f, any_desc_of(rt))
        return e_call_rt(m, f, "pa_any_cmp", IR_BOOL, [cv, ca, cb, cdl, cdr])
    if is_num_ty(lt) == 0 or is_num_ty(rt) == 0:
        unsup("comparison on non-int")
    cty: str = IR_INT
    if is_fp_ty_l(lt) == 1 or is_fp_ty_l(rt) == 1:
        cty = IR_FLOAT
    if lt == "u64" or rt == "u64":
        # R74 cov：u64 与其它整数比较按 stage0 int_promote 统一到提升类型
        # （同宽 signed+unsigned → unsigned；u64 恒为 64 位 → 较窄侧升 u64）。
        if is_fp_ty_l(lt) == 0 and is_fp_ty_l(rt) == 0:
            cty = int_promote_ty(lt, rt)
        else:
            cty = IR_FLOAT
    a: int = gen_expr(m, f, env, n.kids[0])
    b: int = gen_expr(m, f, env, n.kids[1])
    a = coerce(m, f, a, lt, cty)
    b = coerce(m, f, b, rt, cty)
    return e_cmp(m, f, kind, a, b)


def dict_key_ty(ty: str) -> str:
    # "dict[str, int]" -> "str"（key 类型）；非 dict 返回空串。
    if ty[0:5] != "dict[":
        return ""
    cpos: int = ty.find(",")
    if cpos < 0:
        return ""
    return ty[5:cpos]


def list_elem_ty_of(ty: str) -> str:
    # "list[int]" -> "int"；非 list 返回空串。
    if ty[0:5] != "list[":
        return ""
    return ty[5:len(ty) - 1]


def gen_contains(m: IrMod, f: IrFn, env: Env, n: Node, op: str) -> int:
    # stage0 lower Compare(In/NotIn)：先求左值再求右值，容器是右操作数。
    lt: str = expr_type(m, env, n.kids[0])
    rt: str = expr_type(m, env, n.kids[1])
    v: int = gen_expr(m, f, env, n.kids[0])
    r: int = gen_expr(m, f, env, n.kids[1])
    flag: int = -1
    kty: str = dict_key_ty(rt)
    ety: str = list_elem_ty_of(rt)
    if kty != "":
        v = coerce(m, f, v, lt, kty)
        flag = e_call_rt(m, f, "pa_dict_contains", IR_BOOL, [r, v])
    elif ty_is_set_ty(rt) == 1:
        # R60 cov-set：`x in <set>` 走 pa_dict_contains（键按元素类型 coerce）。
        setet: str = set_elem_ty(rt)
        if setet != "unknown":
            v = coerce(m, f, v, lt, setet)
        flag = e_call_rt(m, f, "pa_dict_contains", IR_BOOL, [r, v])
    elif ety != "":
        v = coerce(m, f, v, lt, ety)
        if ety == IR_INT or ety == IR_BOOL:
            flag = e_call_rt(m, f, "pa_list_contains_i64", IR_BOOL, [r, v])
        elif ety == IR_FLOAT:
            flag = e_call_rt(m, f, "pa_list_contains_f64", IR_BOOL, [r, v])
        elif ety == IR_STR:
            flag = e_call_rt(m, f, "pa_list_contains_str", IR_BOOL, [r, v])
        elif ety == "unknown":
            # R59 T-COV cov-unk：list[unknown] 的 in —— stage0 compare_ops
            # 通用入口 ListContains(recv, value, key_kind=3)，运行期按元素
            # 实际种类做内容比较（未知种类不再退化成指针比较）。
            # R73 P0：value 已在 ety 分支上方按 ety 统一 coerce 过一次，
            # 这里不再二次装箱（双重 pa_any_from_f64 让 NaN 同一性丢失）。
            flag = e_call_rt(m, f, "pa_list_contains", IR_BOOL,
                             [r, v, e_const_int(m, f, 3)])
        else:
            # R74 cov: stage0 compare_ops 的 List/Tuple 通用入口 —— 元素类型
            # 没有特化入口时（big/用户类/容器等）发 ListContains(recv, value,
            # key_kind)（key_kind: 0 int/bool、1 str、2 float、4 big、3 其它）。
            flag = e_call_rt(m, f, "pa_list_contains", IR_BOOL,
                             [r, v, e_const_int(m, f, seq_cmp_kind(ety))])
    elif ty_is_range_ty(rt) == 1:
        # R74 cov: `x in range(...)` → stage0 compare_ops 的 RangeContains(r, l)。
        v = coerce(m, f, v, lt, IR_INT)
        flag = e_call_rt(m, f, "pa_range_contains", IR_BOOL, [r, v])
    elif rt == IR_STR:
        flag = e_call_rt(m, f, "pa_str_contains", IR_BOOL, [r, v])
    elif rt == "bytes":
        # R74 cov: bytes 与 str 同走 StrContains（stage0 Str/Bytes 同分支）。
        if lt != IR_STR and lt != "bytes" and lt != "unknown":
            unsup("in bytes with " + lt)
        flag = e_call_rt(m, f, "pa_str_contains", IR_BOOL, [r, v])
    elif ty_is_cls(rt) == 1 or pymodcls_is_ty(rt) == 1:
        # R50：`x in <类实例>` → dunder __contains__ 的 vcall（stage0
        # compare_ops.cpp 的 TyKind::Class 分支：实参 coerce 到形参类型、
        # 返回类型必须是 bool）。
        if iter_m_total(rt, "__contains__", 1) == 0:
            unsup("in " + rt + " (no usable __contains__)")
        wty: str = iter_m_param_ty(rt, "__contains__", 0)
        if wty != "" and wty != "unknown":
            v = coerce(m, f, v, lt, wty)
        flag = e_vcall(m, f, iter_m_slot(rt, "__contains__"), IR_BOOL, [r, v])
    elif rt == "unknown":
        # R59 T-COV cov-unk：容器静态类型 unknown（多态退化的裸 unknown）→
        # stage0 compare_ops 的 AnyContains 运行期分派（str/dict/set/list/
        # tuple/range 都支持，非容器抛 TypeError）。
        flag = e_call_rt(m, f, "pa_any_contains", IR_BOOL, [r, v])
    else:
        unsup("in " + rt)
    if op == "not in":
        flag = e_un_not(m, f, flag)
    return flag


def truth_val(m: IrMod, f: IrFn, env: Env, v: int, ty: str) -> int:
    # int/bool 的真值就是值本身（stage0 truth_bool 对这两类不加 IR）。
    if ty == IR_INT or ty == IR_BOOL:
        return v
    # float 真值：stage0 直接把 float vreg 交给 branch（0.0 假 / NaN 真由后端判）。
    if ty == IR_FLOAT:
        return v
    # str 真值：stage0 truth_bool 对 str 不加 IR，branch 直接吃 str vreg；
    # 后端对堆类型发 `cmpq $0, (%rax)`（测 +0 的 len），空串为假。
    if ty == IR_STR:
        return v
    if (ty_is_list_ty(ty) == 1 or ty_is_dict_ty(ty) == 1 or
            ty_is_tuple_ty(ty) == 1 or ty_is_set_ty(ty) == 1):
        # R60 cov-set：list/tuple/dict/set 的静态真值 = 容器指针本身（后端按
        # +0 的 len 探针判空；与 str 的 branch 直接吃 vreg 同口径）。
        return v
    if ty == "big":
        # stage0 truth_bool：big → pa_big_truth（零为假）。
        return e_call_rt(m, f, "pa_big_truth", IR_BOOL, [v])
    # R60 T-COV B04：Optional 真值（re.Match | None 等）→ 运行期 pa_truth_unknown
    #（stage0 truth_bool 的 Optional 分支）。
    if len(ty) > 7 and ty[len(ty) - 7:len(ty)] == " | None":
        return e_call_rt(m, f, "pa_truth_unknown", IR_BOOL, [v])
    # R62 T-COV B18：unknown/未定型值的真值 → 运行期按标签判（stage0 truth_bool
    # 的 Unknown 分支 → TruthAny：机器字可能是 int/空串/空容器/None）。
    if ty == "unknown" or ty == "":
        return e_call_rt(m, f, "pa_truth_unknown", IR_BOOL, [v])
    unsup("truth value of " + ty)
    return v


def boolop_join_ty(a: str, b: str) -> str:
    # stage0 typecheck join_into 的本子集移植（BoolOp 逐对 join 用）。
    if a == b:
        return a
    if a == "unknown" or b == "unknown":
        return "unknown"
    an: int = 0
    if a == IR_INT or a == IR_BOOL or a == IR_FLOAT or a == "big":
        an = 1
    bn: int = 0
    if b == IR_INT or b == IR_BOOL or b == IR_FLOAT or b == "big":
        bn = 1
    if an == 1 and bn == 1:
        if a == "big" or b == "big":
            return "big"
        if a == IR_FLOAT or b == IR_FLOAT:
            return IR_FLOAT
        return IR_INT
    if ty_is_list_ty(a) == 1 and ty_is_list_ty(b) == 1:
        ae: str = list_inner_ty(a)
        be: str = list_inner_ty(b)
        # 空 list 字面量的元素洞（unknown）与具体元素 join → 具体（fill_hole 口径）。
        if ae == "unknown":
            return b
        if be == "unknown":
            return a
        return "list[" + boolop_join_ty(ae, be) + "]"
    if ty_is_dict_ty(a) == 1 and ty_is_dict_ty(b) == 1:
        ak: str = dict_key_ty(a)
        bk: str = dict_key_ty(b)
        av: str = dict_val_ty(a)
        bv: str = dict_val_ty(b)
        if ak == "unknown":
            ak = bk
        if bk == "unknown":
            bk = ak
        if av == "unknown":
            av = bv
        if bv == "unknown":
            bv = av
        return "dict[" + boolop_join_ty(ak, bk) + ", " + boolop_join_ty(av, bv) + "]"
    if ty_is_set_ty(a) == 1 and ty_is_set_ty(b) == 1:
        ae2: str = a[4:len(a) - 1]
        be2: str = b[4:len(b) - 1]
        if ae2 == "unknown":
            return b
        if be2 == "unknown":
            return a
        return "set[" + boolop_join_ty(ae2, be2) + "]"
    if ty_is_tuple_ty(a) == 1 and ty_is_tuple_ty(b) == 1:
        ea: list[str] = tuple_elem_tys(a)
        eb: list[str] = tuple_elem_tys(b)
        if len(ea) != len(eb):
            return "unknown"
        out: str = "tuple["
        ei: int = 0
        while ei < len(ea):
            if ei > 0:
                out += ", "
            out += boolop_join_ty(ea[ei], eb[ei])
            ei += 1
        return out + "]"
    # join(T, None) = Optional[T]（stage0 join.h）。
    if a == IR_NONE or b == IR_NONE:
        o: str = a
        if b != IR_NONE:
            o = b
        if ty_opt_inner(o) != "":
            return o
        return o + " | None"
    return "unknown"


def gen_boolop(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 lower_boolop 的逐块移植（src/lower/expr_ops.cpp:525）：join 类型是
    # int/bool 时单槽；其余双槽（tmp 存操作数原值判真，tmp_out 存结果值）；
    # 任一侧 big 时走单槽 + 逐操作数 coerce 的独立分支。
    ty: str = expr_type(m, env, n)
    op: str = head_args(n.head)
    is_and: int = 0
    if op == "and":
        is_and = 1
    elif op == "or":
        is_and = 0
    else:
        unsup("boolop " + op)
    two_slots: int = 1
    if ty == IR_INT or ty == IR_BOOL:
        two_slots = 0
    tmp: int = fn_slot_new(f, ty)
    if two_slots == 1:
        f.borrow_slots.append(tmp)
    tmp_out: int = tmp
    if two_slots == 1:
        tmp_out = fn_slot_new(f, ty)
        f.borrow_slots.append(tmp_out)
    tag: str = "and"
    if is_and == 0:
        tag = "or"
    end: int = fn_new_block(f, tag + ".end")
    has_big: int = 0
    hbi: int = 0
    while hbi < len(n.kids):
        if expr_type(m, env, n.kids[hbi]) == "big":
            has_big = 1
        hbi += 1
    if has_big == 1:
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
                if is_and == 1:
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
    if two_slots == 1:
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
        nxt: int = end
        if i + 1 < len(n.kids):
            nxt = fn_new_block(f, tag + ".next")
        bv: int = truth_val(m, f, env, cur, load_ty)
        if is_and == 1:
            e_branch(m, f, bv, rhs, nxt)
        else:
            e_branch(m, f, bv, nxt, rhs)
        fn_switch(f, rhs)
        v: int = gen_expr(m, f, env, n.kids[i])
        acc_ty = expr_type(m, env, n.kids[i])
        e_store_slot(m, f, tmp, v)
        if two_slots == 1:
            if ty == IR_FLOAT:
                e_store_slot(m, f, tmp_out, coerce(m, f, v, acc_ty, ty))
            elif acc_ty == IR_FLOAT and ty == "unknown":
                bx2: int = e_call_rt(m, f, "pa_any_from_f64", "unknown", [v])
                rc_temp_push_unknown(m, f, bx2)
                e_store_slot(m, f, tmp_out, bx2)
            else:
                e_store_slot(m, f, tmp_out, v)
        e_jump(m, f, nxt)
        if nxt == end:
            i += 1
            break
        fn_switch(f, nxt)
        i += 1
    fn_switch(f, end)
    return e_load_slot(m, f, tmp_out, ty)


def ifexp_join(tb: str, to: str) -> str:
    if tb == to:
        return tb
    if (tb == IR_INT or tb == IR_BOOL) and (to == IR_INT or to == IR_BOOL):
        return IR_INT
    if tb == IR_FLOAT or to == IR_FLOAT:
        if tb == IR_BOOL or to == IR_BOOL:
            unsup("ifexp bool/float mix")
        return IR_FLOAT
    unsup("ifexp branch types " + tb + " / " + to)
    return IR_INT


def ifexp_coerce(m: IrMod, f: IrFn, env: Env, n: Node, v: int, want: str) -> int:
    t: str = expr_type(m, env, n)
    if t == want:
        return v
    # bool 是 int 的子类型：stage0 的 coerce(bool→int) 在 -O0 IR 里是空操作。
    if t == IR_BOOL and want == IR_INT:
        return v
    if t == IR_INT and want == IR_FLOAT:
        return fn_def(m, f, IR_FLOAT, "convert " + vs(v))
    unsup("ifexp branch coerce " + t + " -> " + want)
    return v


def gen_ifexp(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 lower/expr_container.cpp lower_ifexp：先分配借槽（new_borrow_slot），
    # 再求 test、发 branch；两分支 coerce 到 join 类型后 store.slot，end 块
    # load.slot。块名与 stage0 完全一致（IR 逐字节契约的一部分）。
    test: Node = grp(n, "test:")[0]
    body: Node = grp(n, "body:")[0]
    orelse: Node = grp(n, "orelse:")[0]
    ty: str = ifexp_join(expr_type(m, env, body), expr_type(m, env, orelse))
    tmp: int = fn_slot_new(f, ty)
    # R42：ifexp 的 join 槽是 new_borrow_slot（借用槽），不是 owned 局部槽。
    # 必须登记到 f.borrow_slots，否则 release_heap_slots 会在函数出口对**借用值**
    # 再发一次 load/dec -> 双重释放（stage2 自举时 SIGSEGV/refcount panic：
    # 源码里 `x if cond else y` 的堆结果就是这个形态）。stage0 出口对借用槽
    # 一条指令都不发（连 load/dec/清零都没有），这里与 stage0 对齐。
    f.borrow_slots.append(tmp)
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
