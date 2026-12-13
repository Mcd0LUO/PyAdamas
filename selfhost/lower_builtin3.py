# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_builtin3.py —— R60：lower_builtin2.py 尾段按原行序切出（B13 扩展后 >1200 行）。
# 顺序契约：lower_builtin2.py → lower_builtin3.py → lower_expr.py。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译。
# ── R43-SPLIT-HEADER 结束 ──
    ty: str = "list[tuple[int, " + se[0] + "]]"
    v: int = -1
    if len(args) == 2:
        v = e_call_rt(m, f, "pa_enumerate_list_start", ty, [x, estart])
    else:
        v = e_call_rt(m, f, "pa_enumerate_list", ty, [x])
    rc_temp_push_borrowed(m, f, v)
    return v

def gen_reversed_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 builtin_seq.cpp reversed：源物化成 list 后 pa_list_reversed
    # （类 __reversed__ / deque 分支未建模 → fail-closed）。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("reversed() takes exactly one argument")
    se: list[str] = [""]
    # 空 list 字面量实参保持元素洞 list[unknown]（与 enumerate/zip 同口径）。
    x: int = zip_seq_lower(m, f, env, args[0], se)
    ty: str = "list[" + se[0] + "]"
    v: int = e_call_rt(m, f, "pa_list_reversed", ty, [x])
    rc_temp_push_borrowed(m, f, v)
    return v

def for_pair_target_tys(m: IrMod, env: Env, iter_n: Node, ity: str) -> list[str]:
    # for <2 名元组目标> in enumerate/zip(...) 的逐元素静态类型（探测用；
    # 推断/槽定型阶段 f 还不存在，只用模块级 fn/global 判「内建未被遮蔽」）。
    out: list[str] = []
    if iter_n.kind == "CALL":
        fk: list[Node] = maybe_grp(iter_n, "func:")
        if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head[0:5] == "Name(":
            bnm: str = head_args(fk[0].head)
            args: list[Node] = maybe_grp(iter_n, "args:")
            free: int = 1
            if fn_find(m, bnm) > 0 or gfind(m, bnm) >= 0:
                free = 0
            if free == 1 and bnm == "enumerate":
                if len(args) == 1:
                    sty: str = expr_type(m, env, args[0])
                    if countable_ty(sty) == 1:
                        out.append(IR_INT)
                        out.append(enum_for_elem_ty(sty))
                        return out
                if len(args) >= 1:
                    out.append(IR_INT)
                    if args[0].kind == "SEQ" and args[0].head == "List" and len(args[0].kids) == 0:
                        out.append("unknown")
                    else:
                        out.append(enum_expr_elem_ty(expr_type(m, env, args[0])))
                    return out
            if free == 1 and bnm == "zip" and len(args) == 2:
                aty: str = expr_type(m, env, args[0])
                bty: str = expr_type(m, env, args[1])
                if countable_ty(aty) == 1 and countable_ty(bty) == 1:
                    out.append(enum_for_elem_ty(aty))
                    out.append(enum_for_elem_ty(bty))
                    return out
    if ty_is_tuple_ty(ity) == 1:
        ets: list[str] = tuple_elem_tys(ity)
        if len(ets) == 2:
            out.append(ets[0])
            out.append(ets[1])
    return out


def gen_dict_pairs_call(m: IrMod, f: IrFn, env: Env, n: Node,
                        argsd: list[Node], tyd: str) -> int:
    # R60 B13：dict(可迭代的 (k, v) 对)：stage0 builtin dict 的 DictFromPairs 形态
    # (seq, hash_key_kind, own_key, own_val, hslot, eslot)；类键的
    # __hash__/__eq__ vcall 槽未建模 → fail-closed。
    ktd2: str = dict_key_ty(tyd)
    vtd2: str = dict_val_ty(tyd)
    if ktd2 == "" or vtd2 == "":
        unsup("dict() pair element type")
    if ty_is_cls(ktd2) == 1 or pymodcls_is_ty(ktd2) == 1:
        unsup("dict() from pairs with class key (__hash__ 槽未建模)")
    sed: list[str] = [""]
    xsd: int = seq_as_list_lower(m, f, env, argsd[0], sed)
    kkd2: int = 9 if ktd2 == "big" else key_kind_of(ktd2)
    ad1: int = e_const_int(m, f, kkd2)
    ad2: int = e_const_int(m, f, own_kind_of(ktd2))
    ad3: int = e_const_int(m, f, own_kind_of(vtd2))
    ad4: int = e_const_int(m, f, -1)
    ad5: int = e_const_int(m, f, -1)
    dpd: int = e_call_rt(m, f, "pa_dict_from_pairs", tyd,
                         [xsd, ad1, ad2, ad3, ad4, ad5])
    rc_temp_push_borrowed(m, f, dpd)
    return dpd


# ── R73 B13：sum(iterable[, start]) 的静态结果类型与降级（stage0 aggregate_reduce.cpp）──
def agg_seq_ty(m: IrMod, env: Env, arg: Node) -> str:
    # stage0 typecheck：空 list 字面量的元素域是洞（list[unknown]），聚合降级
    # 按 tc_.type_of(args[0]) 取（aggregate_reduce.cpp lower_sum/lower_anyall）。
    # 不能走 expr_type 的「空 list 无 expect → 默认 list[int]」近似：sum([], 0.5)
    # 会让分派/槽类型漂移成 list[int]，与 stage0 的通用标量回路形态不同。
    if arg.kind == "SEQ" and arg.head == "List" and len(arg.kids) == 0:
        return "list[unknown]"
    return expr_type(m, env, arg)

def gen_agg_seq(m: IrMod, f: IrFn, env: Env, arg: Node) -> int:
    # 空 list 字面量实参按 typed literal list[unknown] 生成（与 enumerate/zip 的
    # m.expect 口径一致），避免外层 expect 把它定型成具体元素域。
    if arg.kind == "SEQ" and arg.head == "List" and len(arg.kids) == 0:
        ex: str = m.expect
        m.expect = "list[unknown]"
        v: int = gen_expr(m, f, env, arg)
        m.expect = ex
        return v
    return gen_expr(m, f, env, arg)


def sum_num_domain(et: str) -> str:
    # stage0 typecheck builtin.cpp sum：浮点域保持 float、big 保持 big；其余数值域
    # （int/bool/定宽）与非数值元素统一按 int 累加（C 整数提升口径）。
    if et == IR_FLOAT:
        return IR_FLOAT
    if et == "big":
        return "big"
    return IR_INT


def sum_promote_ty(res: str, st: str) -> str:
    # stage0 promote：big 吸收一切；float 优先于 int。
    if res == "big" or st == "big":
        return "big"
    if res == IR_FLOAT or st == IR_FLOAT:
        return IR_FLOAT
    return IR_INT


def sum_builtin_ret_ty(m: IrMod, env: Env, n: Node) -> str:
    # stage0 typecheck builtin.cpp：sum 结果类型 = 元素域提升（默认起始 0 是 int，
    # bool/定宽元素先提升成 int），再与第二实参 promote。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 2:
        unsup("sum argument count")
    st: str = expr_type(m, env, args[0])
    et: str = seq_elem_ty_l(st)
    res: str = sum_num_domain(et)
    if len(args) == 2:
        at: str = expr_type(m, env, args[1])
        res = sum_promote_ty(res, at)
    return res


def sum_generator(m: IrMod, f: IrFn, env: Env, args: list[Node], gt: str, acc: str) -> int:
    # 先创建生成器并求值 start，再逐项消费；生成器没有可用的长度和下标。
    et: str = generator_elem_ty(gt)
    if (et != IR_INT and et != IR_BOOL and et != IR_FLOAT) or acc == "big":
        unsup("sum generator element type " + et)
    it: int = gen_expr(m, f, env, args[0])
    src: int = fn_slot_new(f, gt)
    store_gen_slot(m, f, src, it, gt)
    init: int = -1
    if len(args) == 2:
        sty: str = expr_type(m, env, args[1])
        if sty != IR_INT and sty != IR_BOOL and sty != IR_FLOAT:
            unsup("sum generator start " + sty)
        init = coerce(m, f, gen_expr(m, f, env, args[1]), sty, acc)
    elif acc == IR_FLOAT:
        init = e_const_float(m, f, 0.0)
    else:
        init = e_const_int(m, f, 0)
    total: int = fn_slot_new(f, acc)
    e_store_slot(m, f, total, init)
    ok: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, ok, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "sum.gen.next")
    body: int = fn_new_block(f, "sum.gen.body")
    done: int = fn_new_block(f, "sum.gen.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    v: int = e_call_rt(m, f, "pa_gen_next_opt", "unknown",
                       [e_load_slot(m, f, src, gt), e_slot_addr(m, f, ok)])
    e_branch(m, f, e_load_slot(m, f, ok, IR_INT), body, done)
    fn_switch(f, body)
    add: int = coerce(m, f, e_mov(m, f, v, et), et, acc)
    e_store_slot(m, f, total, e_bin_ty(m, f, "add", acc, e_load_slot(m, f, total, acc), add))
    e_jump(m, f, cond)
    fn_switch(f, done)
    return e_load_slot(m, f, total, acc)


def gen_sum_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 lower_sum：list/tuple 的同域 int/float 走运行时归约（pa_list_sum_*），
    # 其余（定宽/big/未知元素域）走通用标量回路（index.get + Bin add / BigAdd）。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 2:
        unsup("sum argument count")
    acc_ty: str = sum_builtin_ret_ty(m, env, n)
    seq_ty: str = agg_seq_ty(m, env, args[0])
    if generator_elem_ty(seq_ty) != "":
        return sum_generator(m, f, env, args, seq_ty, acc_ty)
    et: str = seq_elem_ty_l(seq_ty)
    ints: int = 0
    floats: int = 0
    if ty_is_list_ty(seq_ty) == 1 or ty_is_tuple_ty(seq_ty) == 1:
        if (et == IR_INT or et == IR_BOOL) and (acc_ty == IR_INT or acc_ty == IR_BOOL):
            ints = 1
        if et == IR_FLOAT and acc_ty == IR_FLOAT:
            floats = 1
    if ints == 1 or floats == 1:
        seqv: int = gen_agg_seq(m, f, env, args[0])
        startv: int = -1
        if floats == 1:
            startv = e_const_float(m, f, 0.0)
        else:
            startv = e_const_int(m, f, 0)
        if len(args) == 2:
            st2: str = expr_type(m, env, args[1])
            sv2: int = gen_expr(m, f, env, args[1])
            startv = coerce(m, f, sv2, st2, acc_ty)
        sym: str = "pa_list_sum_i64"
        if floats == 1:
            sym = "pa_list_sum_f64"
        return e_call_rt(m, f, sym, acc_ty, [seqv, startv])
    # 通用标量回路（stage0：临时槽 seq/n/idx/acc + sum.cond/body/incr/end 四块）。
    seqv2: int = gen_agg_seq(m, f, env, args[0])
    seq_slot: int = fn_slot_new(f, seq_ty)
    # R74 cov：临时槽按 stage0 new_temp_slot + store_slot 的所有权口径（fresh
    # take / 非 fresh retain + 旧值释放）——裸 store 会与临时栈水位双释放。
    store_tmp_slot(m, f, seq_slot, seqv2, seq_ty)
    nv: int = e_len(m, f, seqv2)
    n_slot: int = fn_slot_new(f, IR_INT)
    store_tmp_slot(m, f, n_slot, nv, IR_INT)
    idx_slot: int = fn_slot_new(f, IR_INT)
    store_tmp_slot(m, f, idx_slot, e_const_int(m, f, 0), IR_INT)
    acc_slot: int = fn_slot_new(f, acc_ty)
    startv2: int = 0
    if acc_ty == IR_FLOAT:
        startv2 = e_const_float(m, f, 0.0)
    elif acc_ty == "big":
        startv2 = e_const_big(m, f, "0")
    else:
        startv2 = e_const_int(m, f, 0)
    if len(args) == 2:
        st2b: str = expr_type(m, env, args[1])
        sv2b: int = gen_expr(m, f, env, args[1])
        startv2 = coerce(m, f, sv2b, st2b, acc_ty)
    store_tmp_slot(m, f, acc_slot, startv2, acc_ty)
    cond: int = fn_new_block(f, "sum.cond")
    body: int = fn_new_block(f, "sum.body")
    incr: int = fn_new_block(f, "sum.incr")
    end: int = fn_new_block(f, "sum.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    cv: int = e_load_slot(m, f, idx_slot, IR_INT)
    nvv: int = e_load_slot(m, f, n_slot, IR_INT)
    cc: int = e_cmp(m, f, "lt", cv, nvv)
    e_branch(m, f, cc, body, end)
    fn_switch(f, body)
    sv: int = e_load_slot(m, f, seq_slot, seq_ty)
    iv: int = e_load_slot(m, f, idx_slot, IR_INT)
    ev: int = e_index_get(m, f, sv, iv, et)
    evc: int = coerce(m, f, ev, et, acc_ty)
    if acc_ty == "big":
        bcur: int = e_load_slot(m, f, acc_slot, acc_ty)
        badd: int = e_call_rt(m, f, "pa_big_add", "big", [bcur, evc])
        store_tmp_slot(m, f, acc_slot, badd, acc_ty)
    else:
        cur: int = e_load_slot(m, f, acc_slot, acc_ty)
        addv: int = e_bin_ty(m, f, "add", acc_ty, cur, evc)
        store_tmp_slot(m, f, acc_slot, addv, acc_ty)
    e_jump(m, f, incr)
    fn_switch(f, incr)
    iv2: int = e_load_slot(m, f, idx_slot, IR_INT)
    one: int = e_const_int(m, f, 1)
    nv2: int = e_bin(m, f, "add", iv2, one)
    store_tmp_slot(m, f, idx_slot, nv2, IR_INT)
    e_jump(m, f, cond)
    fn_switch(f, end)
    return e_load_slot(m, f, acc_slot, acc_ty)


# ── R73 B13：tuple 的文本表示（repr/str）、tuple() 构造与 id() ─────────────
def tuple_scalar_kind(et: str) -> int:
    # stage0 builtin_text.cpp tuple_text 的 scalar_kind：int/float/str/bool/None。
    if et == IR_INT:
        return 0
    if et == IR_FLOAT:
        return 1
    if et == IR_STR:
        return 2
    if et == IR_BOOL:
        return 3
    if et == IR_NONE:
        return 4
    return -1


def tuple_text_concat(m: IrMod, f: IrFn, a: int, b: int) -> int:
    # stage0 tuple_repr_any 的 concat：pa_str_concat + push_temp（拥有新串）。
    s: int = e_call_rt(m, f, "pa_str_concat", IR_STR, [a, b])
    rc_temp_push(m, f, s)
    return s


def gen_tuple_text(m: IrMod, f: IrFn, env: Env, arg: Node, tt: str) -> int:
    # stage0 tuple_text：同构标量元素 → pa_repr_tuple(v, kind) 快路径；空元组
    # → "(" 与 ")" 的 pa_str_concat；异构/非标量元素未建模（fail-closed）。
    ets: list[str] = tuple_elem_tys(tt)
    if len(ets) == 2 and ets[1] == "...":
        v0: str = ets[0]
        k0: int = tuple_scalar_kind(v0)
        if k0 < 0:
            unsup("repr() of a variadic tuple with element type '" + v0 + "'")
        tv0: int = gen_expr(m, f, env, arg)
        r0: int = e_call_rt(m, f, "pa_repr_tuple", IR_STR,
                            [tv0, e_const_int(m, f, k0)])
        rc_temp_push(m, f, r0)
        return r0
    if len(ets) == 0:
        c0: int = e_const_str(m, f, intern_str(m, "("))
        c1: int = e_const_str(m, f, intern_str(m, ")"))
        return tuple_text_concat(m, f, c0, c1)
    et: str = ets[0]
    same: int = 1
    i: int = 1
    while i < len(ets):
        if ets[i] != et:
            same = 0
        i += 1
    if same == 0:
        unsup("repr() of a heterogeneous tuple")
    k: int = tuple_scalar_kind(et)
    if k < 0:
        unsup("repr() of tuple with element type '" + et + "'")
    tv: int = gen_expr(m, f, env, arg)
    r: int = e_call_rt(m, f, "pa_repr_tuple", IR_STR, [tv, e_const_int(m, f, k)])
    rc_temp_push(m, f, r)
    return r


def gen_id_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 builtin_reflect.cpp id()：先求值；float 走 pa_hash_f64（位模式哈希），
    # 其余值 retype 成 int（IR 只有 mov 改类型，无堆操作）。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("id argument count")
    t0: str = expr_type(m, env, args[0])
    v0: int = gen_expr(m, f, env, args[0])
    if t0 == IR_FLOAT:
        return e_call_rt(m, f, "pa_hash_f64", IR_INT, [v0])
    return e_mov(m, f, v0, IR_INT)


def tuple_ctor_ret_ty(m: IrMod, env: Env, n: Node) -> str:
    # stage0 typecheck builtin.cpp：tuple()/tuple(x) 的静态类型
    # （空 = tuple[]；否则 tuple[元素, ...]）。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 1:
        unsup("tuple argument count")
    if len(args) == 0:
        return "tuple[]"
    t0: str = expr_type(m, env, args[0])
    if t0 == IR_STR:
        return "tuple[str, ...]"
    if t0 == "bytes":
        return "tuple[int, ...]"
    if ty_is_list_ty(t0) == 1:
        return "tuple[" + list_inner_ty(t0) + ", ...]"
    if ty_is_tuple_ty(t0) == 1:
        return "tuple[" + seq_elem_ty_l(t0) + ", ...]"
    if ty_is_set_ty(t0) == 1:
        return "tuple[" + set_elem_ty(t0) + ", ...]"
    if ty_is_range_ty(t0) == 1 or t0 == "collections.deque":
        return "tuple[int, ...]"
    ult: str = user_iter_list_ty(t0)
    if ult != "":
        return "tuple[" + list_inner_ty(ult) + ", ...]"
    if generator_elem_ty(t0) != "":
        return "tuple[" + generator_elem_ty(t0) + ", ...]"
    unsup("tuple(" + t0 + ")")
    return ""


def gen_tuple_ctor(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 builtin_container.cpp 的 list/tuple 构造：seq_as_list 后 retype 成
    # tuple 类型（tuple 与 list 同表示）；list/tuple 来源复制一份，其余来源
    # （str/bytes/set/range/生成器/用户可迭代）物化后 retype。
    args: list[Node] = maybe_grp(n, "args:")
    rty: str = tuple_ctor_ret_ty(m, env, n)
    if len(args) == 0:
        tv0: int = e_tuple_new(m, f, [], rty)
        rc_temp_push(m, f, tv0)
        return tv0
    t0: str = expr_type(m, env, args[0])
    if t0 == IR_STR:
        av: int = gen_expr(m, f, env, args[0])
        rv: int = e_call_rt(m, f, "pa_str_to_list", "list[str]", [av])
        rc_temp_push_borrowed(m, f, rv)
        return e_mov(m, f, rv, rty)
    if t0 == "bytes":
        avb: int = gen_expr(m, f, env, args[0])
        rvb: int = e_call_rt(m, f, "pa_bytes_to_list", "list[int]", [avb])
        rc_temp_push_borrowed(m, f, rvb)
        return e_mov(m, f, rvb, rty)
    if ty_is_set_ty(t0) == 1:
        avs: int = gen_expr(m, f, env, args[0])
        ets: str = set_elem_ty(t0)
        rvs: int = e_call_rt(m, f, "pa_dict_keys", "list[" + ets + "]", [avs])
        rc_temp_push_borrowed(m, f, rvs)
        return e_mov(m, f, rvs, rty)
    if ty_is_list_ty(t0) == 1 or ty_is_tuple_ty(t0) == 1:
        avl: int = gen_expr(m, f, env, args[0])
        rvl: int = e_call_rt(m, f, "pa_list_copy", rty, [avl])
        rc_temp_push_borrowed(m, f, rvl)
        return rvl
    if ty_is_range_ty(t0) == 1 or t0 == "collections.deque":
        rvr: int = builtin_list_seq(m, f, env, args[0], t0)
        return e_mov(m, f, rvr, rty)
    ult: str = user_iter_list_ty(t0)
    if ult != "":
        rvu: int = user_iter_to_list(m, f, env, args[0], t0)
        return e_mov(m, f, rvu, rty)
    if generator_elem_ty(t0) != "":
        rvg: int = gen_to_list_v(m, f, env, args[0])
        return e_mov(m, f, rvg, rty)
    unsup("tuple(" + t0 + ")")
    return 0

def builtin_misc_ty_ext(m: IrMod, env: Env, n: Node, cnm: str) -> str:
    # R73 B13 余项：id()/tuple()/hash()/any()/all() 的静态结果类型（分派扩展；
    # 由 lower_builtin2 的 builtin_misc_ty 在 fallback 前调用）。
    # R75：weakref 底层原语（stage0 builtin_reflect.cpp 的 _weakref_new 1/2 实参、
    # _weakref_get/_weakref_count 单实参）。
    if cnm == "_weakref_new" or cnm == "_weakref_get":
        return "unknown"
    if cnm == "_weakref_count":
        return IR_INT
    it0: str = intrin_ret_ty(cnm)
    if it0 != "":
        return it0
    if cnm == "id":
        return IR_INT
    if cnm == "tuple":
        return tuple_ctor_ret_ty(m, env, n)
    if cnm == "any" or cnm == "all":
        return IR_BOOL
    if cnm == "hash":
        return IR_INT
    if cnm == "getattr" or cnm == "setattr" or cnm == "hasattr":
        return dynattr_reflect_builtin_ty(m, env, n, cnm)
    if cnm == "vars":
        return vars_ret_ty(m, env, n)
    return ""


def gen_builtin_misc_ext(m: IrMod, f: IrFn, env: Env, n: Node, cnm: str) -> int:
    # R73 B13 余项：id/tuple/hash/any/all 的降级分派（-1 = 不归此路径）。
    if cnm == "_weakref_new":
        return gen_weakref_new(m, f, env, n)
    if cnm == "_weakref_get":
        return gen_weakref_get(m, f, env, n)
    if cnm == "_weakref_count":
        return gen_weakref_count(m, f, env, n)
    if intrin_ret_ty(cnm) != "":
        return gen_intrin_call(m, f, env, n, cnm)
    if cnm == "id":
        return gen_id_call(m, f, env, n)
    if cnm == "tuple":
        return gen_tuple_ctor(m, f, env, n)
    if cnm == "any":
        return gen_anyall_call(m, f, env, n, 1)
    if cnm == "all":
        return gen_anyall_call(m, f, env, n, 0)
    if cnm == "hash":
        return gen_hash_call(m, f, env, n)
    if cnm == "getattr" or cnm == "setattr" or cnm == "hasattr":
        return gen_dynattr_reflect_builtin(m, f, env, n, cnm)
    if cnm == "vars":
        return gen_vars_call(m, f, env, n)
    return -1


# ── R75：weakref 底层原语（stage0 src/lower/builtin/builtin_reflect.cpp）──
# r75-ext-audit 把 WeakNew 改成两实参（payload, shared）、新增 WeakCount；
# _weakref_new 的结果是旁表节点（有所有权的堆值，静态类型 unknown），按
# push_temp_any_heap 口径发 pa_rc_temp_unknown 并登记 fresh（容器 take 可接管）。
def gen_weakref_new(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 2:
        unsup("_weakref_new() takes one or two arguments")
    tv: int = gen_expr(m, f, env, args[0])
    sv: int = -1
    if len(args) == 2:
        sv = gen_expr(m, f, env, args[1])
    else:
        sv = e_const_int(m, f, 1)
    rv: int = e_call_rt(m, f, "pa_weakref_new", "unknown", [tv, sv])
    rc_temp_push_unknown(m, f, rv)
    fresh_add(f, rv)
    return rv


def gen_weakref_get(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("_weakref_get() takes exactly one argument")
    r: int = gen_expr(m, f, env, args[0])
    return e_call_rt(m, f, "pa_weakref_get", "unknown", [r])


def gen_weakref_count(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("_weakref_count() takes exactly one argument")
    r: int = gen_expr(m, f, env, args[0])
    return e_call_rt(m, f, "pa_weakref_count", IR_INT, [r])


def gen_hash_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 builtin_reflect.cpp hash()：float → pa_hash_f64；int/bool →
    # pa_hash_value(kind=0)、str → kind=1；unknown 动态探测 kind=-1。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("hash argument count")
    at: str = expr_type(m, env, args[0])
    if dunder_unary_ret("__hash__", at) == IR_INT:
        return gen_dunder_unary_named(m, f, env, args[0], at, "__hash__")
    av: int = gen_expr(m, f, env, args[0])
    if at == IR_FLOAT:
        return e_call_rt(m, f, "pa_hash_f64", IR_INT, [av])
    kind: int = -1
    if at == IR_INT or at == IR_BOOL:
        kind = 0
    elif at == IR_STR:
        kind = 1
    elif at != "unknown":
        unsup("hash of " + at)
    kk: int = e_const_int(m, f, kind)
    return e_call_rt(m, f, "pa_hash_value", IR_INT, [kk, av])


def gen_anyall_call(m: IrMod, f: IrFn, env: Env, n: Node, is_any: int) -> int:
    # stage0 aggregate_reduce.cpp lower_anyall：短路迭代 any/all。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("any/all argument count")
    seq_ty: str = agg_seq_ty(m, env, args[0])
    elem_ty: str = seq_elem_ty_l(seq_ty)
    conv: int = -1
    if seq_ty == "bytes":
        sv0: int = gen_expr(m, f, env, args[0])
        conv = e_call_rt(m, f, "pa_bytes_to_list", "list[int]", [sv0])
        rc_temp_push(m, f, conv)
        seq_ty = "list[int]"
        elem_ty = IR_INT
    elif seq_ty == IR_STR:
        sv1: int = gen_expr(m, f, env, args[0])
        conv = e_call_rt(m, f, "pa_str_to_list", "list[str]", [sv1])
        rc_temp_push(m, f, conv)
        seq_ty = "list[str]"
        elem_ty = IR_STR
    if ty_is_range_ty(seq_ty) == 1 or generator_elem_ty(seq_ty) != "":
        unsup("any/all on range/generator")
    seq: int = -1
    if conv >= 0:
        seq = conv
    else:
        seq = gen_agg_seq(m, f, env, args[0])
    seq_slot: int = fn_slot_new(f, seq_ty)
    # stage0 new_temp_slot + store_slot：堆槽 fresh 值 take 转移（否则语句水位
    # 残留 → 出口 fn_mark cleanup 与槽释放双 dec：any([]) rc139）。
    store_tmp_slot(m, f, seq_slot, seq, seq_ty)
    nv: int = e_len(m, f, seq)
    n_slot: int = fn_slot_new(f, IR_INT)
    store_tmp_slot(m, f, n_slot, nv, IR_INT)
    idx_slot: int = fn_slot_new(f, IR_INT)
    store_tmp_slot(m, f, idx_slot, e_const_int(m, f, 0), IR_INT)
    result: int = fn_slot_new(f, IR_BOOL)
    init: int = 0
    if is_any == 0:
        init = 1
    e_store_slot(m, f, result, e_const_bool(m, f, init))
    cond: int = fn_new_block(f, "anyall.cond")
    body: int = fn_new_block(f, "anyall.body")
    incr: int = fn_new_block(f, "anyall.incr")
    stop: int = fn_new_block(f, "anyall.stop")
    end: int = fn_new_block(f, "anyall.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    cv: int = e_load_slot(m, f, idx_slot, IR_INT)
    nvv: int = e_load_slot(m, f, n_slot, IR_INT)
    cc: int = e_cmp(m, f, "lt", cv, nvv)
    e_branch(m, f, cc, body, end)
    fn_switch(f, body)
    sv: int = e_load_slot(m, f, seq_slot, seq_ty)
    iv: int = e_load_slot(m, f, idx_slot, IR_INT)
    ev: int = -1
    if ty_is_dict_ty(seq_ty) == 1 or ty_is_set_ty(seq_ty) == 1:
        ev = e_call_rt(m, f, "pa_dict_key_at", elem_ty, [sv, iv])
    else:
        ev = e_index_get(m, f, sv, iv, elem_ty)
    if is_any == 1:
        e_branch(m, f, ev, stop, incr)
    else:
        e_branch(m, f, ev, incr, stop)
    fn_switch(f, stop)
    e_store_slot(m, f, result, e_const_bool(m, f, is_any))
    e_jump(m, f, end)
    fn_switch(f, incr)
    iv2: int = e_load_slot(m, f, idx_slot, IR_INT)
    one: int = e_const_int(m, f, 1)
    nv2: int = e_bin(m, f, "add", iv2, one)
    e_store_slot(m, f, idx_slot, nv2)
    e_jump(m, f, cond)
    fn_switch(f, end)
    return e_load_slot(m, f, result, IR_BOOL)
def big_abs_call(m: IrMod, f: IrFn, av: int) -> int:
    # stage0 builtin_misc.cpp：abs(big) = pa_big_abs（新堆值，进临时栈）。
    rv: int = e_call_rt(m, f, "pa_big_abs", "big", [av])
    rc_temp_push(m, f, rv)
    return rv


def minmax_big_cmp(m: IrMod, f: IrFn, is_min: int, ev: int, cur: int) -> int:
    # stage0 lower_cmp_single 的 big 分支：pa_big_cmp(cand, cur) 后与 0 比较。
    cv: int = e_call_rt(m, f, "pa_big_cmp", IR_INT, [ev, cur])
    z: int = e_const_int(m, f, 0)
    if is_min == 1:
        return e_cmp(m, f, "lt", cv, z)
    return e_cmp(m, f, "gt", cv, z)
def minmax_multi_ret_ty(m: IrMod, env: Env, n: Node) -> str:
    # stage0 typecheck min/max 多实参：join 提升；big 吸收其它数值域。
    args: list[Node] = maybe_grp(n, "args:")
    acc: str = ""
    i: int = 0
    while i < len(args):
        at: str = expr_type(m, env, args[i])
        if at == IR_BOOL:
            at = IR_INT
        if at != IR_INT and at != IR_FLOAT and at != IR_STR and at != "big":
            unsup("min/max argument type " + at)
        if acc == "":
            acc = at
        elif acc == "big" or at == "big":
            acc = "big"
        elif acc == at:
            pass
        elif acc == IR_INT and at == IR_FLOAT:
            acc = IR_FLOAT
        elif acc == IR_FLOAT and at == IR_INT:
            pass
        else:
            unsup("min/max argument type mix")
        i += 1
    return acc
def format_one_arg(m: IrMod, f: IrFn, env: Env, arg: Node) -> int:
    # stage0 builtin_text.cpp：format(big) 无 spec → convert_to Big→Str（pa_big_str）。
    at: str = expr_type(m, env, arg)
    if at != "big":
        unsup("format() with one argument on " + at)
    av: int = gen_expr(m, f, env, arg)
    rv: int = e_call_rt(m, f, "pa_big_str", IR_STR, [av])
    rc_temp_push(m, f, rv)
    return rv
# ── R74 模块链：stdlib 内部 intrinsic（stage0 lower/builtin 的 __pa_* 专用名）──
# 这些名字只在 stdlib 源码里出现（base64/hashlib/string/pprint/traceback/contextlib），
# stage0 在 typecheck/lower 按名字特判并 call_runtime 到固定 rt 入口；本段复刻同一
# 组发射形态（普通 ABI：整型寄存器实参、%rax 返回；堆返回进临时栈 = borrowed）。
def intrin_ret_ty(cnm: str) -> str:
    if cnm == "__pa_any_items":
        return "list[unknown]"
    if cnm == "__pa_b64encode" or cnm == "__pa_b64decode" or cnm == "__pa_sha256":
        return "bytes"
    if cnm == "__pa_sha256_hex" or cnm == "__pa_capwords":
        return IR_STR
    if cnm == "__pa_exc_is_a":
        return IR_BOOL
    if cnm == "__pa_close":
        return IR_NONE
    if cnm == "__pa_tb_frames":
        return "list[tuple[" + IR_STR + ", " + IR_INT + ", " + IR_STR + "]]"
    # R74 模块链：weakref 底层原语（stage0 builtin_reflect；_weakref_new/get 结果
    # 类型 unknown，_weakref_count 为 int）。
    if cnm == "_weakref_new" or cnm == "_weakref_get":
        return "unknown"
    if cnm == "_weakref_count":
        return IR_INT
    return ""

def gen_intrin_call(m: IrMod, f: IrFn, env: Env, n: Node, cnm: str) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if cnm == "__pa_any_items":
        if len(args) != 1:
            unsup("__pa_any_items() takes exactly one argument")
        a0: int = gen_expr(m, f, env, args[0])
        r0: int = e_call_rt(m, f, "pa_any_dict_items", "list[unknown]",
                           [a0, e_const_int(m, f, 0)])
        rc_temp_push_borrowed(m, f, r0)
        return r0
    if cnm == "__pa_b64encode":
        if len(args) != 2:
            unsup("__pa_b64encode() takes exactly two arguments")
        b0: int = gen_expr(m, f, env, args[0])
        b1: int = coerce(m, f, gen_expr(m, f, env, args[1]),
                        expr_type(m, env, args[1]), IR_INT)
        rb: int = e_call_rt(m, f, "pa_b64encode", "bytes", [b0, b1])
        rc_temp_push_borrowed(m, f, rb)
        return rb
    if cnm == "__pa_b64decode":
        if len(args) != 1:
            unsup("__pa_b64decode() takes exactly one argument")
        c0: int = gen_expr(m, f, env, args[0])
        rc: int = e_call_rt(m, f, "pa_b64decode", "bytes", [c0])
        rc_temp_push_borrowed(m, f, rc)
        return rc
    if cnm == "__pa_sha256" or cnm == "__pa_sha256_hex":
        if len(args) != 1:
            unsup(cnm + "() takes exactly one argument")
        d0: int = gen_expr(m, f, env, args[0])
        rd: int = -1
        if cnm == "__pa_sha256":
            rd = e_call_rt(m, f, "pa_sha256_digest", "bytes", [d0])
        else:
            rd = e_call_rt(m, f, "pa_sha256_hex", IR_STR, [d0])
        rc_temp_push_borrowed(m, f, rd)
        return rd
    if cnm == "__pa_capwords":
        if len(args) != 1:
            unsup("__pa_capwords() takes exactly one argument")
        e0: int = gen_expr(m, f, env, args[0])
        re0: int = e_call_rt(m, f, "pa_str_capwords", IR_STR, [e0])
        rc_temp_push_borrowed(m, f, re0)
        return re0
    if cnm == "__pa_tb_frames":
        if len(args) != 1:
            unsup("__pa_tb_frames() takes exactly one argument")
        t0: int = gen_expr(m, f, env, args[0])
        rt0: int = e_call_rt(m, f, "pa_tb_frames", intrin_ret_ty(cnm), [t0])
        rc_temp_push_borrowed(m, f, rt0)
        return rt0
    if cnm == "__pa_exc_is_a":
        if len(args) != 2:
            unsup("__pa_exc_is_a() takes exactly two arguments")
        x0: int = gen_expr(m, f, env, args[0])
        x1: int = gen_expr(m, f, env, args[1])
        return e_call_rt(m, f, "pa_exc_class_is_a", IR_BOOL, [x0, x1])
    if cnm == "__pa_close":
        if len(args) != 1:
            unsup("__pa_close() takes exactly one argument")
        o0: int = gen_expr(m, f, env, args[0])
        mn: int = e_const_str(m, f, intern_str(m, "close"))
        e_call_rt_void(m, f, "pa_method_call0", [o0, mn])
        return e_const_none(m, f)
    if cnm == "_weakref_new":
        if len(args) < 1 or len(args) > 2:
            unsup("_weakref_new() takes one or two arguments")
        a0w: int = gen_expr(m, f, env, args[0])
        sh: int = e_const_int(m, f, 1)
        if len(args) == 2:
            sh = gen_expr(m, f, env, args[1])
            sh = coerce(m, f, sh, expr_type(m, env, args[1]), IR_INT)
        rn: int = e_call_rt(m, f, "pa_weakref_new", "unknown", [a0w, sh])
        rc_temp_push_unknown(m, f, rn)
        fresh_add(f, rn)
        return rn
    if cnm == "_weakref_get" or cnm == "_weakref_count":
        if len(args) != 1:
            unsup(cnm + "() takes exactly one argument")
        r0: int = gen_expr(m, f, env, args[0])
        if cnm == "_weakref_count":
            return e_call_rt(m, f, "pa_weakref_count", IR_INT, [r0])
        return e_call_rt(m, f, "pa_weakref_get", "unknown", [r0])
    unsup("intrinsic " + cnm)
    return 0


# 字面量属性名 + 本模块确定的静态字段。实例字典、类属性和动态钩子需要运行时分派。
def reflect_attr_lit(n: Node) -> str:
    # 第 2 实参是字符串字面量 → 解码后的属性名；否则 ""（stage0 走运行期链）。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 2:
        return ""
    if args[1].kind != "LEAF" or args[1].head[0:9] != "Constant(":
        return ""
    raw: str = const_inner(args[1].head)
    if len(raw) < 2 or raw[0] != chr(34) or raw[len(raw) - 1] != chr(34):
        return ""
    return decode_str_inner(raw[1:len(raw) - 1])


def reflect_name_const(m: IrMod, f: IrFn, name: str) -> int:
    # 字面量属性名的 const.str（stage0 const_str 的内联口径）。
    return e_const_str(m, f, intern_str(m, name))


def reflect_receiver(m: IrMod, env: Env, n: Node, cnm: str) -> int:
    # 参数个数/关键字（stage0 builtin_reflect.cpp：setattr 3、hasattr 2、
    # getattr 2..3）+ 接收者静态类型（Optional 内层）的类下标（-1 = 非类）。
    args: list[Node] = maybe_grp(n, "args:")
    lo: int = 3 if cnm == "setattr" else 2
    hi: int = 3 if cnm == "getattr" else lo
    if len(args) < lo or len(args) > hi:
        unsup(cnm + "() argument count")
    if call_has_keywords(n) == 1:
        unsup(cnm + " keyword arguments")
    return cls_find(ty_opt_strip(expr_type(m, env, args[0])))


def reflect_field(m: IrMod, env: Env, n: Node, cnm: str) -> list[int]:
    # [接收者类下标, 静态字段下标, 非字段成员位]；字段下标 -1 = 动态路径
    # （非字面量名 / 静态缺失字段）。静态命中仍按原先的封闭布局口径（产物
    # 逐字节不变）；动态路径只依赖运行期字段表/实例 dict，不要求封闭布局。
    ci: int = reflect_receiver(m, env, n, cnm)
    name: str = reflect_attr_lit(n)
    fi: int = -1
    mem: int = 0
    if ci >= 0 and name != "":
        cl: Cls = CLASSES[ci]
        fi2: int = cls_field_find(cl, name)
        if fi2 >= 0:
            if cls_sealed(cl) == 0 or len(cl.bases) > 1 or cl.is_exc == 1:
                unsup(cnm + " requires a closed class layout")
            fi = fi2
        elif cls_lk_find(cl, name) >= 0 or cls_cattr_owner(cl, name) >= 0:
            # 方法/property/类属性：hasattr 恒 True（stage0 f||prop||meth 静态判定）；
            # getattr/setattr 不在动态 dict 语义里，保持 fail-closed。
            mem = 1
            if cnm != "hasattr":
                unsup(cnm + " on a non-field class member")
    return [ci, fi, mem]


def dynattr_reflect_builtin_ty(m: IrMod, env: Env, n: Node, cnm: str) -> str:
    pos: list[int] = reflect_field(m, env, n, cnm)
    if cnm == "hasattr":
        return IR_BOOL
    if cnm == "setattr":
        return IR_NONE
    if pos[1] >= 0:
        return CLASSES[pos[0]].field_tys[pos[1]]
    if pos[0] < 0:
        unsup(cnm + "() is only supported on class instances")
    # 动态链（非字面量名 / 静态缺失字段）：stage0 DynGetAttrNeed/DynGetAttrOr
    # 与 AttrGet 的结果都按 t_unknown 落地。
    return "unknown"


def gen_dynattr_reflect_builtin(m: IrMod, f: IrFn, env: Env, n: Node, cnm: str) -> int:
    pos: list[int] = reflect_field(m, env, n, cnm)
    args: list[Node] = grp(n, "args:")
    fi: int = pos[1]
    name: str = reflect_attr_lit(n)
    if fi >= 0:
        # 静态字段：field.get / field.set（与原先逐字节一致，不触发动态元数据）。
        obj0: int = gen_expr(m, f, env, args[0])
        if cnm == "hasattr":
            return e_const_bool(m, f, 1)
        # 即使命中字段，缺省实参的副作用也必须保留。
        value0: int = -1
        if len(args) == 3:
            value0 = gen_expr(m, f, env, args[2])
        ty0: str = CLASSES[pos[0]].field_tys[fi]
        if cnm == "setattr":
            src0: str = expr_type(m, env, args[2])
            if src0 != ty0 and not (src0 == IR_INT and ty0 == IR_FLOAT):
                unsup("setattr field type mismatch: " + src0 + " vs " + ty0)
            value0 = coerce(m, f, value0, src0, ty0)
            store_field(m, f, ty0, obj0, 8 * (1 + fi), value0, ty0)
            return e_const_none(m, f)
        return e_field_get(m, f, obj0, 8 * (1 + fi), ty0)
    if pos[0] < 0:
        unsup(cnm + "() is only supported on class instances")
    if pos[2] == 1:
        # hasattr 命中方法/property/类属性：接收者求值副作用保留，结果恒 True。
        gen_expr(m, f, env, args[0])
        return e_const_bool(m, f, 1)
    # 动态属性链：模块级动态元数据（字段类型位/方法 kind 位）+ 实例 dict 槽。
    dyn_meta_enable(pos[0], 1)
    obj: int = gen_expr(m, f, env, args[0])
    if cnm == "hasattr":
        if name == "":
            nmh: int = gen_expr(m, f, env, args[1])
            return e_call_rt(m, f, "pa_dyn_has_attr", IR_BOOL, [obj, nmh])
        return e_call_rt(m, f, "pa_attr_has", IR_BOOL,
                         [obj, reflect_name_const(m, f, name)])
    if cnm == "setattr":
        nms: int = -1
        if name == "":
            nms = gen_expr(m, f, env, args[1])
        else:
            nms = reflect_name_const(m, f, name)
        vsrc: str = expr_type(m, env, args[2])
        vv: int = coerce(m, f, gen_expr(m, f, env, args[2]), vsrc, "unknown")
        e_call_rt_void(m, f, "pa_attr_set", [obj, nms, vv])
        return e_const_none(m, f)
    # getattr
    if name == "":
        nmg: int = gen_expr(m, f, env, args[1])
        if len(args) == 2:
            gv: int = e_call_rt(m, f, "pa_dyn_get_attr_need", "unknown", [obj, nmg])
            rc_temp_push_unknown(m, f, gv)
            return gv
        dfg: int = gen_expr(m, f, env, args[2])
        gv2: int = e_call_rt(m, f, "pa_dyn_get_attr_or", "unknown", [obj, nmg, dfg])
        rc_temp_push_unknown(m, f, gv2)
        return gv2
    dfl: int = -1
    if len(args) == 3:
        dfl = gen_expr(m, f, env, args[2])
    else:
        dfl = e_const_int(m, f, 0)
    return e_call_rt(m, f, "pa_attr_get", "unknown",
                     [obj, reflect_name_const(m, f, name), dfl])


# ── R80：动态属性读写入口（lower_expr / lower_stmt 调用；逐条对应 stage0
#    expr_assign.cpp 的 expr()/lower_dynattr_get_attr 与 expr_assign_target.cpp）──
def dyn_needs_dict(ci: int) -> int:
    # stage0 lower_dynattr_get_attr 判的是类**自己**的 needs_dict 位（不是基类链）。
    if ci < 0:
        return 0
    return CLASSES[ci].needs_dict


def dynattr_hook_vcall(m: IrMod, f: IrFn, env: Env, n: Node, ci: int, slot: int,
                       dunder: str, attr: str) -> int:
    # obj.<dunder>(name) 的一次 VCall（stage0 dynattr_attr_call）：返回类型取声明
    # 签名；堆结果按 def_heap 口径登记（unknown 走 RcTempUnknown）。
    rt: str = cls_lk_ret(CLASSES[ci], dunder)
    if rt == "":
        rt = "unknown"
    obj: int = gen_expr(m, f, env, n.kids[0])
    nmc: int = reflect_name_const(m, f, attr)
    v: int = e_vcall(m, f, slot, rt, [obj, nmc])
    rc_method_result(m, f, v, rt)
    return v


def gen_dynattr_class_get(m: IrMod, f: IrFn, env: Env, n: Node, ci: int, attr: str) -> int:
    # 类实例读「静态成员查不到」的属性（stage0 lower_dynattr_get_attr）：
    # __getattribute__ 覆盖所有读；否则 __getattr__ 在开 dict 槽时走运行期链
    # （实例 dict 优先），无 dict 槽时直调。返回 -1 = 该类没有可派发的钩子
    # （调用方回落 gen_attr_dyn_get 的动态表读）。
    cl: Cls = CLASSES[ci]
    ga: int = cls_lk_slot(cl, "__getattribute__")
    if ga >= 0:
        return dynattr_hook_vcall(m, f, env, n, ci, ga, "__getattribute__", attr)
    s: int = cls_lk_slot(cl, "__getattr__")
    if s < 0:
        return -1
    if dyn_needs_dict(ci) == 0:
        return dynattr_hook_vcall(m, f, env, n, ci, s, "__getattr__", attr)
    rt: str = cls_lk_ret(cl, "__getattr__")
    if rt == IR_FLOAT:
        unsup("float-returning __getattr__ dynamic read")
    if rt == "":
        rt = "unknown"
    obj: int = gen_expr(m, f, env, n.kids[0])
    nmc: int = reflect_name_const(m, f, attr)
    sl: int = e_const_int(m, f, s)
    v: int = e_call_rt(m, f, "pa_dyn_attr_get", rt, [obj, nmc, sl])
    if rt == "unknown":
        rc_temp_push_unknown(m, f, v)
    return v


def gen_dynattr_getattribute(m: IrMod, f: IrFn, env: Env, n: Node, ci: int, attr: str) -> int:
    # __getattribute__ 覆盖**所有**实例属性读（CPython 语义），必须在静态字段/
    # 类属性/方法解析**之前**派发（stage0 expr_assign.cpp 的 expr() 顶部）。
    # 返回 -1 = 该类没有 __getattribute__（调用方继续静态解析）。
    if ci < 0:
        return -1
    ga: int = cls_lk_slot(CLASSES[ci], "__getattribute__")
    if ga < 0:
        return -1
    return dynattr_hook_vcall(m, f, env, n, ci, ga, "__getattribute__", attr)


def gen_attr_dyn_get(m: IrMod, f: IrFn, env: Env, n: Node, ci: int, attr: str) -> int:
    # 类实例读静态缺失属性（无钩子）：运行期动态属性表（stage0 AttrGet：
    # t_unknown + 缺省 0，借用返回，不登记临时栈）。
    dyn_meta_enable(ci, 1)
    obj: int = gen_expr(m, f, env, n.kids[0])
    return e_call_rt(m, f, "pa_attr_get", "unknown",
                     [obj, reflect_name_const(m, f, attr), e_const_int(m, f, 0)])


def gen_attr_dyn_store(m: IrMod, f: IrFn, env: Env, tg: Node, v: int, vty: str,
                       ci: int, attr: str) -> None:
    # 类实例写静态缺失属性：运行期动态属性表（stage0 AttrSet；float 装箱进
    # unknown，dict 自己 retain 新值）。
    dyn_meta_enable(ci, 1)
    obj: int = gen_expr(m, f, env, tg.kids[0])
    bv: int = coerce(m, f, v, vty, "unknown")
    e_call_rt_void(m, f, "pa_attr_set", [obj, reflect_name_const(m, f, attr), bv])


def gen_dynattr_unknown_get(m: IrMod, f: IrFn, env: Env, n: Node, attr: str) -> int:
    # unknown/联合接收者的属性读（stage0 pa_dyn_get_attr）：结果拥有引用 →
    # 登记临时栈；模块级动态元数据（字段类型位）必须开启。
    dyn_meta_enable(-1, 0)
    obj: int = gen_expr(m, f, env, n.kids[0])
    v: int = e_call_rt(m, f, "pa_dyn_get_attr", "unknown",
                       [obj, reflect_name_const(m, f, attr)])
    rc_temp_push_unknown(m, f, v)
    return v


def gen_dynattr_unknown_store(m: IrMod, f: IrFn, env: Env, tg: Node, v: int,
                              vty: str, attr: str) -> None:
    # unknown/联合接收者的属性写（stage0 pa_dyn_set_attr）：运行期负责 inc 新值/
    # dec 旧值/写屏障；float 先装箱进 unknown。
    dyn_meta_enable(-1, 0)
    obj: int = gen_expr(m, f, env, tg.kids[0])
    bv: int = coerce(m, f, v, vty, "unknown")
    e_call_rt_void(m, f, "pa_dyn_set_attr", [obj, reflect_name_const(m, f, attr), bv])


# ── R80：vars(obj)（stage0 builtin_reflect.cpp 的 TyKind::Class 分支）──
def vars_ret_ty(m: IrMod, env: Env, n: Node) -> str:
    # 结果 dict[str, unknown]：字段类型各不相同，值统一放 unknown 域。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("vars() takes exactly one argument")
    if cls_find(ty_opt_strip(expr_type(m, env, args[0]))) < 0:
        unsup("vars() argument must be a class instance")
    return "dict[str, unknown]"


def gen_vars_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0：先建 dict，再求值接收者；字段按布局序逐条 retype(unknown) +
    # retain_elem(kind=2) + DictSet；类开了动态 dict 槽时最后合并运行期表
    # （pa_attr_dict_view 借用，NULL 跳过，DictUpdate 自己 retain 元素）。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("vars() takes exactly one argument")
    ci: int = cls_find(ty_opt_strip(expr_type(m, env, args[0])))
    if ci < 0:
        unsup("vars() argument must be a class instance")
    cl: Cls = CLASSES[ci]
    ty: str = "dict[str, unknown]"
    d: int = e_call_rt(m, f, "pa_dict_new", ty,
                       [e_const_int(m, f, 1), e_const_int(m, f, 1),
                        e_const_int(m, f, 2), e_const_int(m, f, -1),
                        e_const_int(m, f, -1)])
    rc_temp_push(m, f, d)
    obj: int = gen_expr(m, f, env, args[0])
    fi: int = 0
    while fi < len(cl.fields):
        fv: int = e_field_get(m, f, obj, 8 * (1 + fi), cl.field_tys[fi])
        vu: int = e_mov(m, f, fv, "unknown")
        rc_inc_unknown(m, f, vu)
        e_call_rt_void(m, f, "pa_dict_set",
                       [d, reflect_name_const(m, f, cl.fields[fi]), vu])
        fi += 1
    dyn: int = 0
    if cl.needs_dict == 1:
        dyn = 1
    else:
        bi: int = 0
        while bi < len(cl.mro):
            if CLASSES[cl.mro[bi]].needs_dict == 1:
                dyn = 1
            bi += 1
    if dyn == 1:
        ad: int = e_call_rt(m, f, "pa_attr_dict_view", ty, [obj])
        nz: int = e_cmp(m, f, "ne", ad, e_const_int(m, f, 0))
        merge: int = fn_new_block(f, "vars.dyn")
        end: int = fn_new_block(f, "vars.dyn.end")
        e_branch(m, f, nz, merge, end)
        fn_switch(f, merge)
        e_call_rt_void(m, f, "pa_dict_update", [d, ad])
        e_jump(m, f, end)
        fn_switch(f, end)
    return d
