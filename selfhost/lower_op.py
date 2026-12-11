# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_op.py —— selfhost/lower_expr.py 第 2/3 段（原行 977-1834，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_expr.py → lower_op.py → lower_call.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def gen_dict_literal(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 lower_dict：pa_dict_new(hash_kind, key_own, val_own, hslot, eslot)
    # 后逐个 pa_dict_set；堆键/堆值先 retain_elem 一份引用。
    ty: str = expr_type(m, env, n)
    kt: str = dict_key_ty(ty)
    vt: str = dict_val_ty(ty)
    if kt == "" or vt == "":
        unsup("dict literal type")
    kk: int = e_const_int(m, f, key_kind_of(kt))
    ko: int = e_const_int(m, f, own_kind_of(kt))
    vo: int = e_const_int(m, f, own_kind_of(vt))
    hs: int = e_const_int(m, f, -1)
    es: int = e_const_int(m, f, -1)
    d: int = e_call_rt(m, f, "pa_dict_new", ty, [kk, ko, vo, hs, es])
    # stage0 lower_dict 用 push_temp（不是 def_heap）：写槽走 retain 而非 take。
    rc_temp_push_borrowed(m, f, d)
    ks: list[Node] = grp_all(n, "key:")
    vs: list[Node] = grp_all(n, "value:")
    i: int = 0
    while i < len(ks):
        k: int = gen_expr(m, f, env, ks[i])
        k = coerce(m, f, k, expr_type(m, env, ks[i]), kt)
        if is_heap(kt) == 1:
            retain_elem(m, f, k)
        v: int = gen_expr(m, f, env, vs[i])
        v = coerce(m, f, v, expr_type(m, env, vs[i]), vt)
        if is_heap(vt) == 1:
            retain_elem(m, f, v)
        e_call_rt_void(m, f, "pa_dict_set", [d, k, v])
        i += 1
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
    if op == "+" and lt == IR_STR and rt == IR_STR:
        a1: int = gen_expr(m, f, env, n.kids[0])
        b1: int = gen_expr(m, f, env, n.kids[1])
        v1: int = e_bin_ty(m, f, "add", IR_STR, a1, b1)
        rc_temp_push(m, f, v1)
        return v1
    if lt == "big" or rt == "big":
        return gen_big_binop(m, f, env, n, op, lt, rt)
    if is_num_ty(lt) == 0 or is_num_ty(rt) == 0:
        unsup("binary op " + op + " on non-int")
    rty: str = arith_ty(lt, rt, op)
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


def gen_compare(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    if len(n.labels) != 1 or len(n.kids) != 2:
        unsup("chained comparison")
    op: str = n.labels[0]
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
    else:
        unsup("comparison op " + op)
    lt: str = expr_type(m, env, n.kids[0])
    rt: str = expr_type(m, env, n.kids[1])
    # R37 G12：str 比较（==/!=/< /<=/>/>=）在 IR 里仍是 cmp.*（操作数是 str），
    # 内容比较由后端（pa_str_eq / pa_str_cmp）完成；这里只放行类型。
    if lt == IR_STR or rt == IR_STR:
        if lt != IR_STR or rt != IR_STR:
            unsup("comparison str with " + lt + "/" + rt)
        a0: int = gen_expr(m, f, env, n.kids[0])
        b0: int = gen_expr(m, f, env, n.kids[1])
        return e_cmp(m, f, kind, a0, b0)
    if lt == "big" or rt == "big":
        return gen_big_compare(m, f, env, n, kind, lt, rt)
    if is_num_ty(lt) == 0 or is_num_ty(rt) == 0:
        unsup("comparison on non-int")
    cty: str = IR_INT
    if is_fp_ty_l(lt) == 1 or is_fp_ty_l(rt) == 1:
        cty = IR_FLOAT
    if lt == "u64" or rt == "u64":
        if lt != "u64" or rt != "u64":
            unsup("mixed u64/int comparison")
        cty = "u64"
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
    elif ety != "":
        v = coerce(m, f, v, lt, ety)
        if ety == IR_INT or ety == IR_BOOL:
            flag = e_call_rt(m, f, "pa_list_contains_i64", IR_BOOL, [r, v])
        elif ety == IR_FLOAT:
            flag = e_call_rt(m, f, "pa_list_contains_f64", IR_BOOL, [r, v])
        elif ety == IR_STR:
            flag = e_call_rt(m, f, "pa_list_contains_str", IR_BOOL, [r, v])
        else:
            unsup("in list[" + ety + "]")
    elif rt == IR_STR:
        flag = e_call_rt(m, f, "pa_str_contains", IR_BOOL, [r, v])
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
    if ty == "big":
        # stage0 truth_bool：big → pa_big_truth（零为假）。
        return e_call_rt(m, f, "pa_big_truth", IR_BOOL, [v])
    unsup("truth value of " + ty)
    return v


def gen_boolop(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    ty: str = expr_type(m, env, n)
    if ty != IR_INT and ty != IR_BOOL and ty != IR_STR and ty != IR_FLOAT:
        unsup("boolop on " + ty)
    op: str = head_args(n.head)
    is_and: int = 0
    if op == "and":
        is_and = 1
    elif op == "or":
        is_and = 0
    else:
        unsup("boolop " + op)
    # stage0 lower_boolop：结果 join 类型是 int/bool 时只需 1 个槽（判真与结果同槽）；
    # 其余（str/float）需要 2 个 borrow 槽——tmp 存操作数原值（判真用），tmp_out
    # 存结果值。两个槽都是 new_borrow_slot：退栈不释放、帧记录不登记 owned。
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
    acc_ty: str = expr_type(m, env, n.kids[0])
    acc: int = gen_expr(m, f, env, n.kids[0])
    e_store_slot(m, f, tmp, acc)
    if two_slots == 1:
        # float join 时结果槽存 coerce 到 join 类型的值；同类型 str/float 无 op。
        if ty == IR_FLOAT and acc_ty == IR_INT:
            unsup("boolop int|float join (unknown 槽/装箱未建模)")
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
            if ty == IR_FLOAT and acc_ty == IR_INT:
                unsup("boolop int|float join (unknown 槽/装箱未建模)")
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


def fmt_fn_for(ty: str) -> str:
    if ty == IR_INT:
        return "pa_fmt_i64"
    if ty == IR_BOOL:
        return "pa_fmt_bool"
    if ty == IR_STR:
        return "pa_fmt_str"
    if ty == IR_FLOAT:
        return "pa_fmt_f64"
    unsup("f-string format of " + ty)
    return ""


def gen_joined(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 lower/expr_convert.cpp lower_joined（f-string）：先发空串 seed →
    # 逐段 piece（常量 const.str；FormattedValue 走 pa_fmt_*）→ 段间
    # pa_str_concat。行号口径：内嵌表达式在 f-string 子解析器里从 1 起，
    # stage0 的 cur_line 被改写后**不恢复**（后续指令沿用，直到下个语句/目标
    # 复位）。
    return gen_joined_parts(m, f, env, n)


def gen_joined_parts(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    acc: int = e_const_str(m, f, intern_str(m, ""))
    first: int = 1
    i: int = 0
    while i < len(n.kids):
        part: Node = n.kids[i]
        piece: int = -1
        if part.kind == "LEAF" and part.head[0:9] == "Constant(":
            inner: str = const_inner(part.head)
            if len(inner) == 0 or (inner[0] != chr(34) and inner[0] != chr(39)):
                unsup("non-string literal in f-string")
            txt: str = decode_str_inner(inner[1:len(inner) - 1])
            if len(txt) > 0:
                piece = e_const_str(m, f, intern_str(m, txt))
        elif part.kind == "FMT":
            ch: str = head_args(part.head)
            eq: int = ch.find("=")
            if eq < 0:
                unsup("f-string conversion shape")
            conv: int = int(ch[eq + 1:])
            if conv != -1:
                unsup("f-string conversion")
            val: Node = grp(part, "value:")[0]
            vty: str = expr_type(m, env, val)
            fn: str = fmt_fn_for(vty)
            prev: int = m.expr_line
            m.expr_line = 1
            m.cur_line = 1
            rawv: int = gen_expr(m, f, env, val)
            # stage0：spec 先默认 const.str("")，有格式说明时再按 JoinedStr
            # 递归 lower（空串 seed 也要发；常量序号/指令序逐字节复刻）。
            spec: int = e_const_str(m, f, intern_str(m, ""))
            fsv: list[Node] = maybe_grp(part, "format_spec:")
            if len(fsv) > 0:
                spec = gen_joined_parts(m, f, env, fsv[0])
            piece = e_call_rt(m, f, fn, IR_STR, [rawv, spec])
            rc_temp_push(m, f, piece)
            m.expr_line = prev
        else:
            unsup("f-string part")
        if first == 1:
            acc = piece
            first = 0
        else:
            acc = e_call_rt(m, f, "pa_str_concat", IR_STR, [acc, piece])
            rc_temp_push_borrowed(m, f, acc)
        i += 1
    return acc


def gen_print(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # R49：sep=/end=/flush= 关键字（stage0 lower/print_call.cpp -O0 口径）；
    # file= 未建模（fail-closed）。
    kw_sep: list[Node] = []
    kw_end: list[Node] = []
    kw_flush: list[Node] = []
    i2: int = 0
    while i2 < len(n.groups):
        lab2: str = n.groups[i2].label
        if lab2[0:8] == "keyword " and lab2 != "args:":
            kn2: str = lab2[8:len(lab2) - 1]
            if kn2 == "sep":
                kw_sep.append(n.groups[i2].kids[0])
            elif kn2 == "end":
                kw_end.append(n.groups[i2].kids[0])
            elif kn2 == "flush":
                kw_flush.append(n.groups[i2].kids[0])
            else:
                unsup("print keyword argument " + kn2)
        i2 += 1
    e_call_rt_void(m, f, "pa_print_lock", [])
    # sep 在参数前求值一次落槽（str 临时槽，函数出口 release_heap_slots 释放）。
    sep_slot: int = -1
    if len(kw_sep) > 0:
        sv: int = gen_expr(m, f, env, kw_sep[0])
        sep_slot = fn_slot_new(f, IR_STR)
        store_tmp_slot(m, f, sep_slot, sv, IR_STR)
    first: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, first, e_const_int(m, f, 1))
    args: list[Node] = maybe_grp(n, "args:")
    i: int = 0
    while i < len(args):
        need: int = fn_new_block(f, "print.sep")
        done: int = fn_new_block(f, "print.item")
        flag: int = e_load_slot(m, f, first, IR_INT)
        e_branch(m, f, flag, done, need)
        fn_switch(f, need)
        if sep_slot >= 0:
            e_call_rt_void(m, f, "pa_print_str", [e_load_slot(m, f, sep_slot, IR_STR)])
        else:
            e_call_rt_void(m, f, "pa_print_sep", [])
        e_jump(m, f, done)
        fn_switch(f, done)
        v: int = gen_expr(m, f, env, args[i])
        aty: str = expr_type(m, env, args[i])
        if aty == IR_STR:
            e_call_rt_void(m, f, "pa_print_str", [v])
        elif aty == IR_INT:
            e_call_rt_void(m, f, "pa_print_i64", [v])
        elif aty == IR_BOOL:
            e_call_rt_void(m, f, "pa_print_bool", [v])
        elif aty == IR_FLOAT:
            e_call_rt_void(m, f, "pa_print_f64", [v])
        elif aty == "u64":
            e_call_rt_void(m, f, "pa_print_u64", [v])
        elif aty == "big":
            # stage0 print_value：big → pa_big_str + push_temp + print_str。
            bs: int = e_call_rt(m, f, "pa_big_str", IR_STR, [v])
            rc_temp_push(m, f, bs)
            e_call_rt_void(m, f, "pa_print_str", [bs])
        elif ty_is_tuple_ty(aty) == 1 or ty_is_list_ty(aty) == 1:
            gen_print_seq(m, f, v, aty, ty_is_tuple_ty(aty))
        elif ty_is_dict_ty(aty) == 1:
            gen_print_dict(m, f, v, aty)
        elif aty == "bytes":
            # stage0 print_value：bytes → pa_print_bytes(v)。
            e_call_rt_void(m, f, "pa_print_bytes", [v])
        elif aty == "unknown":
            # R48：unknown 域动态打印（stage0 print_value 的 pa_print_any）。
            e_call_rt_void(m, f, "pa_print_any", [v])
        elif aty == IR_NONE:
            # stage0 print_value：None → pa_print_none()（无实参）。
            e_call_rt_void(m, f, "pa_print_none", [])
        elif is_exc_name(aty) == 1:
            # stage0 print_value：异常值 → pa_exc_value_str + push_temp + print_str。
            es: int = e_call_rt(m, f, "pa_exc_value_str", IR_STR, [v])
            rc_temp_push(m, f, es)
            e_call_rt_void(m, f, "pa_print_str", [es])
        else:
            unsup("print(" + aty + ")")
        e_store_slot(m, f, first, e_const_int(m, f, 0))
        i += 1
    # end 在参数全部输出后才求值（然后才是 flush 求值/调用）。
    if len(kw_end) > 0:
        ev: int = gen_expr(m, f, env, kw_end[0])
        e_call_rt_void(m, f, "pa_print_str", [ev])
    else:
        e_call_rt_void(m, f, "pa_print_end", [])
    if len(kw_flush) > 0:
        gen_expr(m, f, env, kw_flush[0])
        skipf: int = 0
        if kw_flush[0].kind == "LEAF" and kw_flush[0].head == "Constant(False)":
            skipf = 1
        if skipf == 0:
            e_call_rt_void(m, f, "pa_print_flush", [])
    e_call_rt_void(m, f, "pa_print_unlock", [])
    return e_const_none(m, f)




def print_elem_op(ety: str) -> str:
    # stage0 lower/print_seq.cpp print_elem：容器元素按 repr 语义打印。
    if ety == IR_STR:
        return "repr"
    if ety == IR_INT:
        return "i64"
    if ety == IR_BOOL:
        return "bool"
    if ety == IR_FLOAT:
        return "f64"
    if ety == "u64":
        return "u64"
    if ety == "big":
        return "big"
    # R48 P0：unknown 元素域（空 list 的洞未细化，如 list[unknown]）按 repr 打印
    # （stage0 lower/print_seq.cpp print_elem 的 unknown 分支：pa_print_any_repr）。
    if ety == "unknown":
        return "any_repr"
    return ""


def gen_print_elem(m: IrMod, f: IrFn, ev: int, ety: str) -> None:
    mode: str = print_elem_op(ety)
    if mode == "":
        # R49：容器元素的递归 print_value（stage0 print_elem 的 else 分支：
        # list/tuple 元素走 print_seq 递归、None/bytes 有独立 rt 调用）。
        if ty_is_list_ty(ety) == 1:
            gen_print_seq(m, f, ev, ety, 0)
            return
        if ty_is_tuple_ty(ety) == 1:
            gen_print_seq(m, f, ev, ety, 1)
            return
        if ty_is_dict_ty(ety) == 1:
            gen_print_dict(m, f, ev, ety)
            return
        if ety == IR_NONE:
            e_call_rt_void(m, f, "pa_print_none", [])
            return
        if ety == "bytes":
            e_call_rt_void(m, f, "pa_print_bytes", [ev])
            return
    if mode == "repr":
        # CPython 打印容器用元素 repr：字符串带引号。
        rs: int = e_call_rt(m, f, "pa_repr_str", IR_STR, [ev])
        rc_temp_push(m, f, rs)
        e_call_rt_void(m, f, "pa_print_str", [rs])
        return
    if mode == "i64":
        e_call_rt_void(m, f, "pa_print_i64", [ev])
        return
    if mode == "bool":
        e_call_rt_void(m, f, "pa_print_bool", [ev])
        return
    if mode == "f64":
        e_call_rt_void(m, f, "pa_print_f64", [ev])
        return
    if mode == "u64":
        e_call_rt_void(m, f, "pa_print_u64", [ev])
        return
    if mode == "big":
        bs: int = e_call_rt(m, f, "pa_big_str", IR_STR, [ev])
        rc_temp_push(m, f, bs)
        e_call_rt_void(m, f, "pa_print_str", [bs])
        return
    if mode == "any_repr":
        e_call_rt_void(m, f, "pa_print_any_repr", [ev])
        return
    unsup("print sequence element " + ety)


def print_elem_ok(ety: str) -> int:
    # 容器元素是否可打印：标量（print_elem_op）+ 嵌套容器 / None / bytes。
    if print_elem_op(ety) != "":
        return 1
    if ty_is_list_ty(ety) == 1 or ty_is_tuple_ty(ety) == 1:
        return 1
    if ty_is_dict_ty(ety) == 1:
        return 1
    if ety == IR_NONE or ety == "bytes":
        return 1
    return 0


def gen_print_dict(m: IrMod, f: IrFn, v: int, aty: str) -> None:
    # 复刻 stage0 lower/print_seq.cpp print_dict(-O0 IR)：{key: value, ...}。
    # 键/值都按 repr 语义；未知元素域走 pa_repr_dict_any（运行期探针分派）。
    ps: list[str] = ty_split_top(aty[5:len(aty) - 1])
    if len(ps) != 2:
        unsup("print(" + aty + ")")
    kt: str = ps[0]
    vt: str = ps[1]
    if kt == "unknown" or vt == "unknown":
        sun: int = e_call_rt(m, f, "pa_repr_dict_any", IR_STR, [v])
        rc_temp_push_borrowed(m, f, sun)
        e_call_rt_void(m, f, "pa_print_str", [sun])
        return
    e_call_rt_void(m, f, "pa_print_str", [e_const_str(m, f, intern_str(m, "{"))])
    keys: int = e_call_rt(m, f, "pa_dict_keys", "list[" + kt + "]", [v])
    rc_temp_push_borrowed(m, f, keys)
    vals: int = e_call_rt(m, f, "pa_dict_values", "list[" + vt + "]", [v])
    rc_temp_push_borrowed(m, f, vals)
    idx: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, idx, e_const_int(m, f, 0))
    nv: int = e_len(m, f, keys)
    cond: int = fn_new_block(f, "print.each.cond")
    bodyb: int = fn_new_block(f, "print.each.body")
    comma: int = fn_new_block(f, "print.each.comma")
    elem: int = fn_new_block(f, "print.each.elem")
    end: int = fn_new_block(f, "print.each.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    more_v: int = e_cmp(m, f, "lt", e_load_slot(m, f, idx, IR_INT), nv)
    e_branch(m, f, more_v, bodyb, end)
    fn_switch(f, bodyb)
    nz_v: int = e_cmp(m, f, "gt", e_load_slot(m, f, idx, IR_INT), e_const_int(m, f, 0))
    e_branch(m, f, nz_v, comma, elem)
    fn_switch(f, comma)
    e_call_rt_void(m, f, "pa_print_str", [e_const_str(m, f, intern_str(m, ", "))])
    e_jump(m, f, elem)
    fn_switch(f, elem)
    ev: int = e_index_get(m, f, keys, e_load_slot(m, f, idx, IR_INT), kt)
    iv: int = e_load_slot(m, f, idx, IR_INT)
    gen_print_elem(m, f, ev, kt)
    e_call_rt_void(m, f, "pa_print_str", [e_const_str(m, f, intern_str(m, ": "))])
    vv: int = e_index_get(m, f, vals, iv, vt)
    gen_print_elem(m, f, vv, vt)
    inc: int = e_bin(m, f, "add", e_load_slot(m, f, idx, IR_INT), e_const_int(m, f, 1))
    e_store_slot(m, f, idx, inc)
    e_jump(m, f, cond)
    fn_switch(f, end)
    e_call_rt_void(m, f, "pa_print_str", [e_const_str(m, f, intern_str(m, "}"))])

def gen_print_seq(m: IrMod, f: IrFn, v: int, aty: str, is_tuple: int) -> None:
    # 复刻 stage0 lower/print_seq.cpp 的 print_seq(-O0 IR)：
    #   开括号 -> idx 槽 -> len -> cond/body/comma/elem/end 五块循环
    #   （body 内 idx>0 时打 ", "，elem 打元素 repr）-> 闭括号。
    # 只建模**元素同构**的 list/tuple（异构定长 tuple 的按常量下标展开路径
    # 未建模，fail-closed）。
    ets: list[str] = []
    if is_tuple == 1:
        ets = tuple_elem_tys(aty)
    else:
        ets = [list_inner_ty(aty)]
    if len(ets) == 0:
        unsup("print(" + aty + ")")
    ety: str = ets[0]
    hetero: int = 0
    j0: int = 1
    while j0 < len(ets):
        if ets[j0] != ety:
            hetero = 1
        j0 += 1
    if is_tuple == 1 and hetero == 1:
        # stage0 print_seq：异构定长 tuple 按常量下标展开，每个元素用自己
        # 的静态类型打印（loop 体只能承载单一静态类型）。
        e_call_rt_void(m, f, "pa_print_str",
                       [e_const_str(m, f, intern_str(m, "("))])
        j1: int = 0
        while j1 < len(ets):
            if j1 > 0:
                e_call_rt_void(m, f, "pa_print_str",
                               [e_const_str(m, f, intern_str(m, ", "))])
            ety1: str = ets[j1]
            if print_elem_ok(ety1) == 0:
                unsup("print sequence element " + ety1)
            ev1: int = e_index_get(m, f, v, e_const_int(m, f, j1), ety1)
            gen_print_elem(m, f, ev1, ety1)
            j1 += 1
        if len(ets) == 1:
            e_call_rt_void(m, f, "pa_print_str",
                           [e_const_str(m, f, intern_str(m, ","))])
        e_call_rt_void(m, f, "pa_print_str",
                       [e_const_str(m, f, intern_str(m, ")"))])
        return
    if print_elem_ok(ety) == 0:
        unsup("print sequence element " + ety)
    if is_tuple == 1:
        e_call_rt_void(m, f, "pa_print_str",
                       [e_const_str(m, f, intern_str(m, "("))])
    else:
        e_call_rt_void(m, f, "pa_print_str",
                       [e_const_str(m, f, intern_str(m, "["))])
    idx: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, idx, e_const_int(m, f, 0))
    nv: int = e_len(m, f, v)
    cond: int = fn_new_block(f, "print.each.cond")
    bodyb: int = fn_new_block(f, "print.each.body")
    comma: int = fn_new_block(f, "print.each.comma")
    elem: int = fn_new_block(f, "print.each.elem")
    end: int = fn_new_block(f, "print.each.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    more_v: int = e_cmp(m, f, "lt", e_load_slot(m, f, idx, IR_INT), nv)
    e_branch(m, f, more_v, bodyb, end)
    fn_switch(f, bodyb)
    nz_v: int = e_cmp(m, f, "gt", e_load_slot(m, f, idx, IR_INT),
                      e_const_int(m, f, 0))
    e_branch(m, f, nz_v, comma, elem)
    fn_switch(f, comma)
    e_call_rt_void(m, f, "pa_print_str",
                   [e_const_str(m, f, intern_str(m, ", "))])
    e_jump(m, f, elem)
    fn_switch(f, elem)
    ev: int = e_index_get(m, f, v, e_load_slot(m, f, idx, IR_INT), ety)
    # stage0 print_each 把 load_slot(idx) 作为回调第二实参求值（值未使用但
    # 指令必须发）——IR 逐字节要求这条 load。
    e_load_slot(m, f, idx, IR_INT)
    gen_print_elem(m, f, ev, ety)
    inc: int = e_bin(m, f, "add", e_load_slot(m, f, idx, IR_INT),
                     e_const_int(m, f, 1))
    e_store_slot(m, f, idx, inc)
    e_jump(m, f, cond)
    fn_switch(f, end)
    if is_tuple == 1 and len(ets) == 1:
        e_call_rt_void(m, f, "pa_print_str",
                       [e_const_str(m, f, intern_str(m, ","))])
    if is_tuple == 1:
        e_call_rt_void(m, f, "pa_print_str",
                       [e_const_str(m, f, intern_str(m, ")"))])
    else:
        e_call_rt_void(m, f, "pa_print_str",
                       [e_const_str(m, f, intern_str(m, "]"))])
# ── str/int 方法调用（复刻 stage0 lower/method/method_str.cpp 的 -O0 IR）───
# pa_str_method(recv, op, a0, a1, a2)：操作码见 src/ir/ops.h 的 StrOp（序号必须
# 与 runtime/rt_obj.c 一致）。这里只覆盖「静态返回标量/str、无关键字实参」的方法。
def method_attr_name(fn0: Node) -> str:
    h: str = fn0.head
    return h[11:len(h) - 1]


def method_ret_ty(m: IrMod, env: Env, attr: str, rty: str) -> str:
    if rty == IR_STR:
        if attr == "isascii" or attr == "isdigit" or attr == "isalpha" or attr == "isspace":
            return IR_BOOL
        if attr == "isupper" or attr == "islower" or attr == "isalnum":
            return IR_BOOL
        if attr == "startswith" or attr == "endswith":
            return IR_BOOL
        if attr == "find" or attr == "rfind" or attr == "count":
            return IR_INT
        if attr == "upper" or attr == "lower" or attr == "casefold" or attr == "capitalize":
            return IR_STR
        if attr == "title" or attr == "swapcase":
            return IR_STR
        if attr == "strip" or attr == "lstrip" or attr == "rstrip":
            return IR_STR
        if attr == "expandtabs" or attr == "zfill":
            return IR_STR
        if attr == "replace" or attr == "removeprefix" or attr == "removesuffix":
            return IR_STR
        if attr == "ljust" or attr == "rjust" or attr == "center":
            return IR_STR
        if attr == "join":
            return IR_STR
        # R40 L4：str.split 返回 list[str]（RC 堆对象，元素 str）。
        if attr == "split":
            return "list[str]"
    if rty == IR_INT or rty == IR_BOOL:
        if attr == "bit_count" or attr == "bit_length":
            return IR_INT
    # R37 G14：list.pop / list.insert。
    if container_elem_ty(rty) != "":
        if attr == "pop":
            return container_elem_ty(rty)
        if attr == "insert":
            return IR_NONE
    unsup("method call ." + attr)
    return IR_INT


def m_arg_str(m: IrMod, f: IrFn, env: Env, args: list[Node], i: int, attr: str) -> int:
    if i >= len(args):
        unsup("method ." + attr + " missing str argument")
    if expr_type(m, env, args[i]) != IR_STR:
        unsup("method ." + attr + " str argument type")
    return gen_expr(m, f, env, args[i])


def m_arg_int(m: IrMod, f: IrFn, env: Env, args: list[Node], i: int,
              dflt: int, attr: str) -> int:
    if i >= len(args):
        return e_const_int(m, f, dflt)
    t: str = expr_type(m, env, args[i])
    if t != IR_INT and t != IR_BOOL:
        unsup("method ." + attr + " int argument type")
    return gen_expr(m, f, env, args[i])


def m_arity(attr: str, args: list[Node], lo: int, hi: int) -> None:
    if len(args) < lo or len(args) > hi:
        unsup("method ." + attr + " arity")


def emit_str_method(m: IrMod, f: IrFn, recv: int, op: int, ret: str,
                    a0: int, a1: int, a2: int) -> int:
    opv: int = e_const_int(m, f, op)
    if a0 < 0:
        a0 = e_const_int(m, f, 0)
    if a1 < 0:
        a1 = e_const_int(m, f, 0)
    if a2 < 0:
        a2 = e_const_int(m, f, 0)
    v: int = e_call_rt(m, f, "pa_str_method", ret, [recv, opv, a0, a1, a2])
    if is_heap(ret):
        rc_temp_push_borrowed(m, f, v)
    return v


def gen_method_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab[0:8] == "keyword " and lab != "args:":
            unsup("method keyword argument")
        ig += 1
    args: list[Node] = maybe_grp(n, "args:")
    rty: str = expr_type(m, env, fn0.kids[0])
    if rty == IR_STR:
        ret: str = method_ret_ty(m, env, attr, rty)
        # 无参方法：stage0 在 emit_op 内先造 op 常量、再补 3 个 0 实参。
        op: int = -1
        if attr == "isascii":
            op = 34
        elif attr == "isdigit":
            op = 23
        elif attr == "isalpha":
            op = 24
        elif attr == "isspace":
            op = 25
        elif attr == "isupper":
            op = 26
        elif attr == "islower":
            op = 27
        elif attr == "isalnum":
            op = 28
        elif attr == "upper":
            op = 0
        elif attr == "lower" or attr == "casefold":
            op = 1
        elif attr == "capitalize":
            op = 21
        elif attr == "title":
            op = 22
        elif attr == "swapcase":
            op = 36
        if op >= 0:
            m_arity(attr, args, 0, 0)
            recv0: int = gen_expr(m, f, env, fn0.kids[0])
            return emit_str_method(m, f, recv0, op, ret, -1, -1, -1)
        if attr == "strip" or attr == "lstrip" or attr == "rstrip":
            m_arity(attr, args, 0, 1)
            base: int = 2
            if attr == "lstrip":
                base = 3
            elif attr == "rstrip":
                base = 4
            recv1: int = gen_expr(m, f, env, fn0.kids[0])
            if len(args) == 0:
                return emit_str_method(m, f, recv1, base, ret, -1, -1, -1)
            chars: int = m_arg_str(m, f, env, args, 0, attr)
            return emit_str_method(m, f, recv1, base + 3, ret, chars, -1, -1)
        if attr == "expandtabs":
            m_arity(attr, args, 0, 1)
            recv2: int = gen_expr(m, f, env, fn0.kids[0])
            tabsz: int = m_arg_int(m, f, env, args, 0, 8, attr)
            return emit_str_method(m, f, recv2, 37, ret, tabsz, -1, -1)
        if attr == "zfill":
            m_arity(attr, args, 1, 1)
            recv3: int = gen_expr(m, f, env, fn0.kids[0])
            width: int = m_arg_int(m, f, env, args, 0, 0, attr)
            return emit_str_method(m, f, recv3, 17, ret, width, -1, -1)
        if attr == "removeprefix" or attr == "removesuffix":
            m_arity(attr, args, 1, 1)
            op2: int = 29
            if attr == "removesuffix":
                op2 = 30
            recv4: int = gen_expr(m, f, env, fn0.kids[0])
            aff: int = m_arg_str(m, f, env, args, 0, attr)
            return emit_str_method(m, f, recv4, op2, ret, aff, -1, -1)
        if attr == "find" or attr == "rfind":
            m_arity(attr, args, 1, 3)
            op3: int = 12
            if attr == "rfind":
                op3 = 13
            recv5: int = gen_expr(m, f, env, fn0.kids[0])
            sub: int = m_arg_str(m, f, env, args, 0, attr)
            start: int = m_arg_int(m, f, env, args, 1, 0, attr)
            endv: int = m_arg_int(m, f, env, args, 2, 9223372036854775807, attr)
            return emit_str_method(m, f, recv5, op3, ret, sub, start, endv)
        if attr == "count":
            m_arity(attr, args, 1, 3)
            recv6: int = gen_expr(m, f, env, fn0.kids[0])
            sub2: int = m_arg_str(m, f, env, args, 0, attr)
            start2: int = m_arg_int(m, f, env, args, 1, 0, attr)
            endv2: int = m_arg_int(m, f, env, args, 2, 9223372036854775807, attr)
            return emit_str_method(m, f, recv6, 16, ret, sub2, start2, endv2)
        if attr == "startswith" or attr == "endswith":
            m_arity(attr, args, 1, 1)
            op4: int = 14
            if attr == "endswith":
                op4 = 15
            recv7: int = gen_expr(m, f, env, fn0.kids[0])
            pfx: int = m_arg_str(m, f, env, args, 0, attr)
            return emit_str_method(m, f, recv7, op4, ret, pfx, -1, -1)
        if attr == "ljust" or attr == "rjust" or attr == "center":
            m_arity(attr, args, 1, 2)
            op5: int = 18
            if attr == "rjust":
                op5 = 19
            elif attr == "center":
                op5 = 20
            recv8: int = gen_expr(m, f, env, fn0.kids[0])
            w2: int = m_arg_int(m, f, env, args, 0, 0, attr)
            fill: int = -1
            if len(args) == 2:
                fill = m_arg_str(m, f, env, args, 1, attr)
            return emit_str_method(m, f, recv8, op5, ret, w2, fill, -1)
        if attr == "replace":
            m_arity(attr, args, 2, 3)
            recv9: int = gen_expr(m, f, env, fn0.kids[0])
            old: int = m_arg_str(m, f, env, args, 0, attr)
            new: int = m_arg_str(m, f, env, args, 1, attr)
            cnt: int = m_arg_int(m, f, env, args, 2, -1, attr)
            return emit_str_method(m, f, recv9, 11, ret, old, new, cnt)
        if attr == "join":
            # R37 G13：sep.join(list[str]) → pa_str_method(sep, op=10, list)。
            m_arity(attr, args, 1, 1)
            aty_j: str = expr_type(m, env, args[0])
            if aty_j != "list[str]":
                unsup("join argument type " + aty_j)
            recvj: int = gen_expr(m, f, env, fn0.kids[0])
            listj: int = gen_expr(m, f, env, args[0])
            return emit_str_method(m, f, recvj, 10, ret, listj, -1, -1)
        if attr == "split":
            # R40 L4：str.split —— 返回 list[str]（RC 堆对象）。
            # stage0 -O0 IR 口径（常量创建顺序 = 参数求值顺序，op 常量在 emit_op
            # 内、晚于 a0/a1）：
            #   split()          → SplitWs=8,   a0/a1/a2 = 0
            #   split(sep[, n])  → SplitSep=9,  a0=sep, a1=maxsplit（默认 -1）
            #   split(None[, n]) → SplitWsMax=40, a0=maxsplit（默认 -1）
            m_arity(attr, args, 0, 2)
            recvs: int = gen_expr(m, f, env, fn0.kids[0])
            if len(args) == 0:
                return emit_str_method(m, f, recvs, 8, ret, -1, -1, -1)
            t_sp: str = expr_type(m, env, args[0])
            if t_sp == IR_NONE:
                mxs: int = m_arg_int(m, f, env, args, 1, -1, attr)
                return emit_str_method(m, f, recvs, 40, ret, mxs, -1, -1)
            seps: int = m_arg_str(m, f, env, args, 0, attr)
            mxs2: int = m_arg_int(m, f, env, args, 1, -1, attr)
            return emit_str_method(m, f, recvs, 9, ret, seps, mxs2, -1)
    if rty == IR_INT or rty == IR_BOOL:
        if attr == "bit_count" or attr == "bit_length":
            m_arity(attr, args, 0, 0)
            recv10: int = gen_expr(m, f, env, fn0.kids[0])
            nm: str = "pa_int_bit_count"
            if attr == "bit_length":
                nm = "pa_int_bit_length"
            return e_call_rt(m, f, nm, IR_INT, [recv10])
    # R37 G14：list.pop([idx]) / list.insert(idx, value)。pop 先取元素（借用），
    # 堆元素补 rc_inc + 登记临时栈（del 会释放容器那份引用），再删；insert 对
    # 堆值先 retain 再带元素种类调 pa_list_insert。
    ety14: str = container_elem_ty(rty)
    if ety14 != "":
        if attr == "pop":
            m_arity(attr, args, 0, 1)
            recv11: int = gen_expr(m, f, env, fn0.kids[0])
            idx11: int = -1
            if len(args) == 0:
                lv11: int = e_len(m, f, recv11)
                one11: int = e_const_int(m, f, 1)
                idx11 = e_bin(m, f, "sub", lv11, one11)
            else:
                it11: str = expr_type(m, env, args[0])
                idx11 = gen_expr(m, f, env, args[0])
                idx11 = coerce(m, f, idx11, it11, IR_INT)
            ev11: int = e_index_get(m, f, recv11, idx11, ety14)
            if is_heap(ety14) == 1:
                rc_inc(m, f, ev11)
                e_call_rt_void(m, f, "pa_rc_temp", [ev11])
                f.rc_pushes += 1
            e_call_rt_void(m, f, "pa_list_del_index", [recv11, idx11])
            return ev11
        if attr == "insert":
            m_arity(attr, args, 2, 2)
            recv12: int = gen_expr(m, f, env, fn0.kids[0])
            it12: str = expr_type(m, env, args[0])
            idx12: int = gen_expr(m, f, env, args[0])
            idx12 = coerce(m, f, idx12, it12, IR_INT)
            vt12: str = expr_type(m, env, args[1])
            exp12: str = m.expect
            m.expect = ety14
            vv12: int = gen_expr(m, f, env, args[1])
            m.expect = exp12
            vv12 = coerce(m, f, vv12, vt12, ety14)
            if is_heap(ety14) == 1:
                retain_elem(m, f, vv12)
            kd12: int = e_const_int(m, f, own_kind_of(ety14))
            e_call_rt_void(m, f, "pa_list_insert", [recv12, idx12, vv12, kd12])
            return e_const_none(m, f)
    unsup("method call ." + attr)
    return 0


def call_has_keywords(n: Node) -> int:
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl[0:8] == "keyword " and gl != "args:":
            return 1
        ig += 1
    return 0


def refine_gelem(m: IrMod, env: Env, gi: int, et: str) -> None:
    # 把一个 `list[unknown]` 全局的元素类型按使用证据细化（stage0 typecheck 的
    # 洞回填在 -O0 canonical 子集里的可见形态）。证据未知/空串时不动。
    if et == "" or et == "unknown":
        return
    cur: str = m.globals_t[gi]
    if cur[0:5] != "list[":
        return
    inner: str = cur[5:len(cur) - 1]
    if inner == "unknown":
        m.globals_t[gi] = "list[" + et + "]"
        env.set(m.globals_n[gi], m.globals_t[gi])
        return
    jt: str = infer_join(inner, et)
    if jt != inner:
        m.globals_t[gi] = "list[" + jt + "]"
        env.set(m.globals_n[gi], m.globals_t[gi])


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
                    if gi >= 0 and m.globals_t[gi] == "list[unknown]":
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
                                refine_gelem(m, env, gfind(m, head_args(base.head)), vt)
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


def refine_empty_globals(m: IrMod, env: Env, stmts: list[Node]) -> None:
    # 按模块级语句顺序收集 list[unknown] 全局的细化证据（stage0 typecheck 的
    # 洞回填口径：append/insert/extend 的元素类型、已知 list[T] 形参的实参、
    # 下标写/重绑定的值类型）。无证据时保持 list[unknown]（542_bisect_accept
    # 里 `b = []` 只被未知签名函数消费，stage0 就停在 list[unknown]）。
    refine_stmts(m, env, stmts)
