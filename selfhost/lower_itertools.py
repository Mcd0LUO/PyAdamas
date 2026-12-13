# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_itertools.py —— R60 T-COV B04 余项：itertools 原生成员（chain/islice/
# repeat/product/permutations/combinations/combinations_with_replacement/zip_longest/
# accumulate）的 rt 直调降级 + NativePython 模块（原生成员 + stdlib/itertools.py 扩展层）
# 的 import/from-import 接线。
# 顺序契约：lower_natcls.py → lower_itertools.py → lower_expr.py（各 harness 用显式文件
# 列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
        return -1
    av: int = gen_expr(m, f, env, an)
    rv: int = e_call_rt(m, f, fn, IR_STR, [av])
    rc_temp_push_borrowed(m, f, rv)
    return rv
# ── R60 T-COV B04：itertools 原生成员（stage0 src/lower/module/import_native_iter.cpp）──
# stage0 口径：itertools 是 ModuleKind::NativePython（原生成员由 lower_itertools 直调
# rt，扩展层 stdlib/itertools.py 的函数走模块编译管线）。本段：
#   * IT_GLOB：from-import 绑定名的全局 func 文本（stage0 builtin_sigs.cpp）；
#   * it_call_ret：调用点特化结果类型（stage0 typecheck/call_modules.cpp itertools_call）；
#   * it_gen：IR 形态（pack_seqs 借用表 / list_kind / seq_as_list 物化，逐字节照抄）；
#   * IT_IMP：from-import 绑定表（原生成员无 import 语句 IR，调用点直调 rt）。
# 形态不匹配一律 fail-closed。

# 成员|全局 func 文本（stage0 hoist_globals 实测）。
IT_GLOB: list[str] = [
    "chain|func(list[unknown], list[unknown]) -> list[unknown]",
    "repeat|func(list[unknown], int) -> list[unknown]",
    "product|func(*list[unknown]) -> list[unknown]",
    "zip_longest|func(*list[unknown]) -> list[unknown]",
    "permutations|func(list[unknown], int=?) -> list[unknown]",
    "combinations|func(list[unknown], int) -> list[unknown]",
    "combinations_with_replacement|func(list[unknown], int) -> list[unknown]",
    "accumulate|func(list[unknown]) -> list[unknown]",
    "islice|func(list[unknown], int) -> list[unknown]",
]

# from-import 绑定名 → itertools（原生成员）；值为成员名。
IT_IMP_N: list[str] = []
IT_IMP_M: list[str] = []


def it_native_member(member: str) -> int:
    i: int = 0
    while i < len(IT_GLOB):
        if mod_row_parts(IT_GLOB[i])[0] == member:
            return 1
        i += 1
    return 0


def it_glob_ty(member: str) -> str:
    i: int = 0
    while i < len(IT_GLOB):
        p: list[str] = mod_row_parts(IT_GLOB[i])
        if p[0] == member:
            return p[1]
        i += 1
    return ""


def it_imp_add(bind: str, member: str) -> None:
    i: int = 0
    while i < len(IT_IMP_N):
        if IT_IMP_N[i] == bind:
            IT_IMP_M[i] = member
            return
        i += 1
    IT_IMP_N.append(bind)
    IT_IMP_M.append(member)


def it_imp_find(bind: str) -> int:
    i: int = 0
    while i < len(IT_IMP_N):
        if IT_IMP_N[i] == bind:
            return i
        i += 1
    return -1


def it_imp_member(bind: str) -> str:
    i: int = it_imp_find(bind)
    if i < 0:
        return ""
    return IT_IMP_M[i]


def it_reset() -> None:
    while len(IT_IMP_N) > 0:
        IT_IMP_N.pop()
        IT_IMP_M.pop()


# ── 类型（stage0 itertools_call 的 -O0 可见子集）──────────────────────
def it_elem_of(ty: str) -> str:
    if ty_is_list_ty(ty) == 1:
        return list_inner_ty(ty)
    return "unknown"


def it_join_all(elems: list[str]) -> str:
    if len(elems) == 0:
        return "unknown"
    et: str = elems[0]
    i: int = 1
    while i < len(elems):
        et = infer_join(et, elems[i])
        i += 1
    return et


def it_kw_repeat(n: Node) -> int:
    # product(repeat=N)：N 必须是非负整数字面量（stage0 同口径）。
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl[0:8] == "keyword " and gl != "args:":
            if gl == "keyword repeat:":
                kv: list[Node] = n.groups[ig].kids
                if len(kv) != 1 or kv[0].kind != "LEAF" or kv[0].head[0:9] != "Constant(":
                    unsup("itertools.product() repeat must be a literal")
                return int(const_inner(kv[0].head))
        ig += 1
    return 1


def it_has_fill(n: Node) -> int:
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl[0:8] == "keyword " and gl != "args:":
            if gl == "keyword fillvalue:":
                return 1
            unsup("itertools 关键字 " + gl[8:len(gl) - 1])
        ig += 1
    return 0


def it_fill_node(n: Node) -> Node:
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl == "keyword fillvalue:":
            kv: list[Node] = n.groups[ig].kids
            if len(kv) == 1:
                return kv[0]
        ig += 1
    unsup("itertools.zip_longest() fillvalue 形态")
    return n


def it_call_ret(m: IrMod, env: Env, n: Node, member: str) -> str:
    # itertools 可迭代实参没有形参类型回填：空 list 字面量停在 list[unknown]。
    ex: str = coll_expect_off(m)
    ty: str = it_call_ret_inner(m, env, n, member)
    m.expect = ex
    return ty


def it_call_ret_inner(m: IrMod, env: Env, n: Node, member: str) -> str:
    # stage0 itertools_call 的结果类型特化（chain=join / product=定长 tuple /
    # permutations 族=tuple[E, ...] / zip_longest=Optional 列 / 其余=实参基因）。
    args: list[Node] = maybe_grp(n, "args:")
    if member == "chain":
        elems: list[str] = []
        i: int = 0
        while i < len(args):
            elems.append(it_elem_of(expr_type(m, env, args[i])))
            i += 1
        return "list[" + it_join_all(elems) + "]"
    if member == "islice":
        if len(args) >= 1 and ty_is_list_ty(expr_type(m, env, args[0])) == 1:
            return expr_type(m, env, args[0])
        return "list[unknown]"
    if member == "product":
        elems2: list[str] = []
        i = 0
        while i < len(args):
            elems2.append(it_elem_of(expr_type(m, env, args[i])))
            i += 1
        rn: int = it_kw_repeat(n)
        # stage0（repeat_n != 1 才展开）：repeat=0 结果元组为空（[()]），
        # repeat=1 原样；只有 >1 才把元素列重复 N 份。
        rep: list[str] = []
        r: int = 0
        while r < rn:
            i = 0
            while i < len(elems2):
                rep.append(elems2[i])
                i += 1
            r += 1
        if rn == 1:
            rep = elems2
        txt: str = "tuple[" + it_csv_ty(rep) + "]"
        return "list[" + txt + "]"
    if member == "permutations" or member == "combinations" or member == "combinations_with_replacement":
        et2: str = "unknown"
        if len(args) >= 1:
            et2 = it_elem_of(expr_type(m, env, args[0]))
        return "list[tuple[" + et2 + ", ...]]"
    if member == "zip_longest":
        cols: list[str] = []
        i = 0
        while i < len(args):
            cols.append(it_elem_of(expr_type(m, env, args[i])) + " | None")
            i += 1
        return "list[tuple[" + it_csv_ty(cols) + "]]"
    if member == "accumulate":
        if len(args) != 1:
            return "list[unknown]"
        return expr_type(m, env, args[0])
    if member == "repeat":
        if len(args) != 2:
            return "list[unknown]"
        return "list[" + expr_type(m, env, args[0]) + "]"
    unsup("itertools." + member + " 未建模")
    return ""


def it_imp_call_ret(m: IrMod, env: Env, n: Node, cnm: str) -> str:
    # from-import 绑定名调用的结果类型（itertools 原生成员）。
    mem: str = it_imp_member(cnm)
    if mem == "":
        return ""
    return it_call_ret(m, env, n, mem)


def it_csv_ty(parts: list[str]) -> str:
    s: str = ""
    i: int = 0
    while i < len(parts):
        if i > 0:
            s += ", "
        s += parts[i]
        i += 1
    return s


# ── itertools.chain.from_iterable（stage0 lower/call.cpp 的语法形态特判）──
def it_is_fromiter(fn0: Node) -> int:
    # callee 是 `itertools.chain.from_iterable`（Attribute(Attribute(Name)))。
    if fn0.kind != "BIN" or fn0.head[0:11] != "Attribute(.":
        return 0
    if fn0.head[11:len(fn0.head) - 1] != "from_iterable":
        return 0
    in0: Node = fn0.kids[0]
    if in0.kind != "BIN" or in0.head[0:11] != "Attribute(.":
        return 0
    if in0.head[11:len(in0.head) - 1] != "chain":
        return 0
    if pymod_node_module(in0.kids[0]) != "itertools":
        return 0
    return 1


def it_fromiter_ret(m: IrMod, env: Env, n: Node) -> str:
    # stage0 typecheck：结果类型固定 mk_list(unknown)（不看实参元素）。
    return "list[unknown]"


def it_fromiter_gen(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("itertools.chain.from_iterable() 实参数")
    out: list[str] = ["unknown"]
    outer: int = seq_as_list_lower(m, f, env, args[0], out)
    v: int = e_call_rt(m, f, "pa_iter_chain_from_iterable", "list[unknown]", [outer])
    rc_temp_push_borrowed(m, f, v)
    return v


# ── 种类常量（stage0 list_kind / tuple_elem_kind）────────────────────
def it_one_kind(t: str) -> int:
    if t == "unknown":
        return 3
    k: str = t
    if len(k) > 7 and k[len(k) - 7:len(k)] == " | None":
        k = k[0:len(k) - 7]
    if is_heap(k) == 1:
        return 1
    return 0


def it_merge_kinds(ks: list[int]) -> int:
    if len(ks) == 0:
        return 3
    k: int = ks[0]
    i: int = 1
    while i < len(ks):
        if ks[i] != k:
            return 2
        i += 1
    return k


def it_tuple_elem_kind(fields: list[str]) -> int:
    # stage0 lower_itertools 的 tuple_elem_kind：list[T] 的 T=tuple 时的 list_kind。
    # 空 tuple（product() 无实参）实测是 2。
    if len(fields) == 0:
        return 2
    ks: list[int] = []
    i: int = 0
    while i < len(fields):
        ks.append(it_one_kind(fields[i]))
        i += 1
    return it_merge_kinds(ks)


def it_const_nonneg(n: Node) -> int:
    # stage0 const_nonneg：Constant(CK::Int) 且 i >= 0。bool/float/str 与
    # UnaryOp（-2 这类）都不算「常量非负」，要发运行期检查。
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        return 0
    txt: str = leaf_name(n)
    if txt == "True" or txt == "False":
        return 0
    if const_kind(txt) != "int":
        return 0
    return int(txt) >= 0


def it_check_nonneg(m: IrMod, f: IrFn, v: int, msg: str) -> None:
    # stage0 check_nonneg：const.int 0 → cmp.lt → branch(iter.negative, iter.nonneg)
    # → pa_raise/pa_eh_raise（noreturn，jump 被丢弃）→ 落点 iter.nonneg。
    z: int = e_const_int(m, f, 0)
    neg: int = e_cmp(m, f, "lt", v, z)
    bad: int = fn_new_block(f, "iter.negative")
    ok: int = fn_new_block(f, "iter.nonneg")
    e_branch(m, f, neg, bad, ok)
    fn_switch(f, bad)
    mod_raise_type_msg(m, f, "ValueError", msg)
    e_jump(m, f, ok)
    fn_switch(f, ok)


def it_maxlen_check(m: IrMod, f: IrFn, v: int, n: Node) -> int:
    # stage0 lower/import_stdlib_coll.cpp 的 deque 显式 maxlen 归一（两处调用点）：
    # 可证非负常量直接用；否则 v | (v >> 63)，负值（含 INT64_MIN，会与「省略」
    # 哨兵撞车）变 -1，交给 rt_deque.c 的构造检查抛 ValueError。
    if it_const_nonneg(n) == 1:
        return v
    c63: int = e_const_int(m, f, 63)
    sh: int = e_bin(m, f, "shr", v, c63)
    return e_bin(m, f, "or", v, sh)


# ── IR 生成（stage0 import_native_iter.cpp 的 -O0 形态）───────────────
def it_pack_seqs(m: IrMod, f: IrFn, env: Env, args: list[Node]) -> int:
    # 借用表 list[unknown]：pa_list_new(0,0) + 逐实参 pa_list_append(seqs, v, 0)。
    z0: int = e_const_int(m, f, 0)
    z1: int = e_const_int(m, f, 0)
    seqs: int = e_call_rt(m, f, "pa_list_new", "list[unknown]", [z0, z1])
    rc_temp_push_borrowed(m, f, seqs)
    i: int = 0
    while i < len(args):
        at: str = expr_type(m, env, args[i])
        if ty_is_list_ty(at) == 0 and at != "unknown":
            unsup("itertools 实参必须是 list（" + at + "）")
        av: int = gen_expr(m, f, env, args[i])
        h0: int = e_const_int(m, f, 0)
        e_call_rt_void(m, f, "pa_list_append", [seqs, av, h0])
        i += 1
    return seqs


def it_arg_list(m: IrMod, env: Env, an: Node, what: str) -> int:
    at: str = expr_type(m, env, an)
    if ty_is_list_ty(at) == 0 and at != "unknown":
        unsup("itertools." + what + " 实参必须是 list（" + at + "）")
    return 1


def it_gen(m: IrMod, f: IrFn, env: Env, n: Node, member: str) -> int:
    # 空 list 实参字面量停在 list[unknown]（stage0 同口径）。
    ex: str = coll_expect_off(m)
    v: int = it_gen_inner(m, f, env, n, member)
    m.expect = ex
    return v


def it_gen_inner(m: IrMod, f: IrFn, env: Env, n: Node, member: str) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    ret: str = it_call_ret(m, env, n, member)
    if member == "chain":
        if len(args) < 2:
            unsup("itertools.chain() 需要至少 2 个实参")
        if it_has_fill(n) == 1:
            pass
        kind: int = list_kind_filled_ty(ret)
        acc: int = gen_expr(m, f, env, args[0])
        i: int = 1
        while i < len(args):
            av: int = gen_expr(m, f, env, args[i])
            kv: int = e_const_int(m, f, kind)
            acc = e_call_rt(m, f, "pa_itertools_chain", ret, [acc, av, kv])
            rc_temp_push_borrowed(m, f, acc)
            i += 1
        return acc
    if member == "islice":
        if len(args) != 2 and len(args) != 3:
            unsup("itertools.islice() 实参数")
        out: list[str] = ["unknown"]
        xs: int = seq_as_list_lower(m, f, env, args[0], out)
        start: int = e_const_int(m, f, 0)
        stop: int = e_const_int(m, f, 0)
        if len(args) == 2:
            stop = coerce(m, f, gen_expr(m, f, env, args[1]),
                          expr_type(m, env, args[1]), IR_INT)
            if it_const_nonneg(args[1]) == 0:
                it_check_nonneg(m, f, stop,
                                "Indices for islice() must be None or an integer: "
                                "0 <= x <= sys.maxsize.")
        else:
            start = coerce(m, f, gen_expr(m, f, env, args[1]),
                           expr_type(m, env, args[1]), IR_INT)
            stop = coerce(m, f, gen_expr(m, f, env, args[2]),
                          expr_type(m, env, args[2]), IR_INT)
            if it_const_nonneg(args[1]) == 0:
                it_check_nonneg(m, f, start,
                                "Indices for islice() must be None or an integer: "
                                "0 <= x <= sys.maxsize.")
            if it_const_nonneg(args[2]) == 0:
                it_check_nonneg(m, f, stop,
                                "Indices for islice() must be None or an integer: "
                                "0 <= x <= sys.maxsize.")
        step: int = e_const_int(m, f, 1)
        v: int = e_call_rt(m, f, "pa_list_slice", ret, [xs, start, stop, step])
        rc_temp_push_borrowed(m, f, v)
        return v
    if member == "repeat":
        if len(args) != 2:
            unsup("itertools.repeat() 实参数")
        v0: int = gen_expr(m, f, env, args[0])
        n0: int = coerce(m, f, gen_expr(m, f, env, args[1]),
                         expr_type(m, env, args[1]), IR_INT)
        kv0: int = e_const_int(m, f, list_kind_filled_ty(ret))
        r0: int = e_call_rt(m, f, "pa_itertools_repeat", ret, [v0, n0, kv0])
        rc_temp_push_borrowed(m, f, r0)
        return r0
    if member == "product":
        fields: list[str] = []
        i: int = 0
        while i < len(args):
            fields.append(it_elem_of(expr_type(m, env, args[i])))
            i += 1
        rn: int = it_kw_repeat(n)
        # stage0（repeat_n != 1 才展开）：repeat=0 结果元组为空（[()]），
        # repeat=1 原样；只有 >1 才把元素列重复 N 份。
        rep: list[str] = []
        r: int = 0
        while r < rn:
            i = 0
            while i < len(fields):
                rep.append(fields[i])
                i += 1
            r += 1
        if rn == 1:
            rep = fields
        seqs: int = it_pack_seqs(m, f, env, args)
        kv2: int = e_const_int(m, f, it_tuple_elem_kind(rep))
        rv2: int = e_const_int(m, f, rn)
        v2: int = e_call_rt(m, f, "pa_itertools_product", ret, [seqs, kv2, rv2])
        rc_temp_push_borrowed(m, f, v2)
        return v2
    if member == "permutations" or member == "combinations" or member == "combinations_with_replacement":
        if member == "permutations":
            if len(args) != 1 and len(args) != 2:
                unsup("itertools.permutations() 实参数")
        else:
            if len(args) != 2:
                unsup("itertools." + member + "() 实参数")
        it_arg_list(m, env, args[0], member)
        pool: int = gen_expr(m, f, env, args[0])
        rv: int = e_const_int(m, f, -1)
        if len(args) > 1:
            rv = coerce(m, f, gen_expr(m, f, env, args[1]),
                        expr_type(m, env, args[1]), IR_INT)
            # stage0：permutations 的 -1 是「省略 r」哨兵，显式负数在入口
            # 检查（combinations 族由运行时 pa_raise 校验，此处不发）。
            if member == "permutations" and it_const_nonneg(args[1]) == 0:
                it_check_nonneg(m, f, rv, "r must be non-negative")
        et: str = it_elem_of(expr_type(m, env, args[0]))
        kv3: int = e_const_int(m, f, it_tuple_elem_kind([et]))
        sym: str = "pa_itertools_permutations"
        if member == "combinations":
            sym = "pa_itertools_combinations"
        if member == "combinations_with_replacement":
            sym = "pa_itertools_combinations_wr"
        v3: int = e_call_rt(m, f, sym, ret, [pool, rv, kv3])
        rc_temp_push_borrowed(m, f, v3)
        return v3
    if member == "zip_longest":
        if len(args) == 0:
            unsup("itertools.zip_longest() 需要实参")
        seqs2: int = it_pack_seqs(m, f, env, args)
        cols: list[str] = []
        i = 0
        while i < len(args):
            cols.append(it_elem_of(expr_type(m, env, args[i])) + " | None")
            i += 1
        kv4: int = e_const_int(m, f, it_tuple_elem_kind(cols))
        if it_has_fill(n) == 1:
            fv: int = gen_expr(m, f, env, it_fill_node(n))
            v4: int = e_call_rt(m, f, "pa_itertools_zip_longest_fill", ret,
                                [seqs2, kv4, fv])
            rc_temp_push_borrowed(m, f, v4)
            return v4
        v5: int = e_call_rt(m, f, "pa_itertools_zip_longest", ret, [seqs2, kv4])
        rc_temp_push_borrowed(m, f, v5)
        return v5
    if member == "accumulate":
        if len(args) != 1:
            unsup("itertools.accumulate() 实参数")
        it_arg_list(m, env, args[0], member)
        et2: str = it_elem_of(expr_type(m, env, args[0]))
        fl: int = 0
        if et2 == IR_FLOAT:
            fl = 1
        xs2: int = gen_expr(m, f, env, args[0])
        kv5: int = e_const_int(m, f, fl)
        v6: int = e_call_rt(m, f, "pa_itertools_accumulate", ret, [xs2, kv5])
        rc_temp_push_borrowed(m, f, v6)
        return v6
    unsup("itertools." + member + " is not supported")
    return -1
