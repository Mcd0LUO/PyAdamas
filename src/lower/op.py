# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_op.py ——从 lower_op.py 按行序切出（lower_op/lower_print/lower_op_method 三段拼回原顺序；<=1200 行硬限，无逻辑改动）。
# 顺序契约：lower_expr.py → lower_op.py → lower_print.py → lower_op_method.py → lower_call.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

# ── cov：容器元素级加宽（list/set → big 分支 + 元素类型差异）───────────────
def cont_kind(ty: str) -> int:
    if ty_is_list_ty(ty) == 1:
        return 1
    if ty_is_tuple_ty(ty) == 1:
        return 2
    if ty_is_dict_ty(ty):
        return 3
    if ty_is_set_ty(ty):
        return 4
    return 0


def elem_domain_diff(a: str, b: str) -> int:
    # 元素类型差异的 diff：float/big 的槽表示域不同就要逐元素转换。
    if a == "" or b == "" or a == "unknown" or b == "unknown":
        return 0
    af: int = 0
    if a == IR_FLOAT:
        af = 1
    bf: int = 0
    if b == IR_FLOAT:
        bf = 1
    ab: int = 0
    if a == "big":
        ab = 1
    bb: int = 0
    if b == "big":
        bb = 1
    if af != bf or ab != bb:
        return 1
    return 0


def bad_elem_ty(scope_ctx: PyImportContext, from_ty: str, to_ty: str) -> int:
    fk: int = cont_kind(from_ty)
    tk: int = cont_kind(to_ty)
    if fk == 0 or fk != tk:
        return 0
    if fk == 2:
        # 元组由 coerce 的重建分支逐元素转换。
        return 0
    if fk == 1:
        se: str = scope_ctx.semantic.types.list_element(from_ty)
        de: str = scope_ctx.semantic.types.list_element(to_ty)
        if se == "" or de == "":
            return 0
        if elem_domain_diff(se, de) == 1:
            return 1
        sk: int = cont_kind(se)
        if sk != 0 and sk == cont_kind(de):
            return bad_elem_nested(scope_ctx, se, de)
        return 0
    if fk == 3 or fk == 4:
        return bad_elem_members(scope_ctx, from_ty, to_ty, fk)
    return 0
def promote_container_pa(m: IrMod, f: IrFn, v: int, from_ty: str, to_ty: str) -> int:
    # 容器元素加宽：list[int|bool|float|str] → list[big] 与
    # set[...] → set[big] 的拷贝循环（新容器逐元素类型转换 + retain + 写入）。
    fk: int = cont_kind(from_ty)
    tk: int = cont_kind(to_ty)
    if fk == 1 and tk == 1:
        de: str = m.semantic.types.list_element(to_ty)
        if de != "big":
            return -1
        se: str = m.semantic.types.list_element(from_ty)
        if se != IR_INT and se != IR_BOOL and se != IR_FLOAT and se != IR_STR:
            return -1
        out: int = e_call_rt(m, f, "pa_list_new", to_ty,
                            [e_const_int(m, f, 0), e_const_int(m, f, seq_list_kind(m.imports, to_ty))])
        rc_temp_push_borrowed(m, f, out)
        out_slot: int = fn_slot_new(f, to_ty)
        store_tmp_slot(m, f, out_slot, out, to_ty)
        src_slot: int = fn_slot_new(f, from_ty)
        store_tmp_slot(m, f, src_slot, v, from_ty)
        n_slot: int = fn_slot_new(f, IR_INT)
        store_tmp_slot(m, f, n_slot, e_len(m, f, e_load_slot(m, f, src_slot, from_ty)), IR_INT)
        i_slot: int = fn_slot_new(f, IR_INT)
        store_tmp_slot(m, f, i_slot, e_const_int(m, f, 0), IR_INT)
        cond: int = fn_new_block(f, "promote.list.cond")
        body: int = fn_new_block(f, "promote.list.body")
        end: int = fn_new_block(f, "promote.list.end")
        e_jump(m, f, cond)
        fn_switch(f, cond)
        cc: int = e_cmp(m, f, "lt", e_load_slot(m, f, i_slot, IR_INT),
                       e_load_slot(m, f, n_slot, IR_INT))
        e_branch(m, f, cc, body, end)
        fn_switch(f, body)
        ev: int = e_index_get(m, f, e_load_slot(m, f, src_slot, from_ty),
                             e_load_slot(m, f, i_slot, IR_INT), se)
        ce: int = coerce(m, f, ev, se, de)
        rc_inc(m, f, ce)
        e_call_rt_void(m, f, "pa_list_append",
                       [e_load_slot(m, f, out_slot, to_ty), ce, e_const_int(m, f, own_kind_of(m.imports, de))])
        inc: int = e_bin_ty(m, f, "add", IR_INT, e_load_slot(m, f, i_slot, IR_INT),
                           e_const_int(m, f, 1))
        e_store_slot(m, f, i_slot, inc)
        e_jump(m, f, cond)
        fn_switch(f, end)
        return e_load_slot(m, f, out_slot, to_ty)
    if fk == 4 and tk == 4:
        de2: str = m.semantic.types.set_element(to_ty)
        if de2 != "big":
            return -1
        se2: str = m.semantic.types.set_element(from_ty)
        if se2 != IR_INT and se2 != IR_BOOL and se2 != IR_FLOAT and se2 != IR_STR:
            return -1
        out2: int = e_call_rt(m, f, "pa_dict_new", to_ty, set_ctor_args(m, f, de2))
        rc_temp_push_borrowed(m, f, out2)
        out_slot2: int = fn_slot_new(f, to_ty)
        store_tmp_slot(m, f, out_slot2, out2, to_ty)
        src_slot2: int = fn_slot_new(f, from_ty)
        store_tmp_slot(m, f, src_slot2, v, from_ty)
        keys_ty: str = "list[" + se2 + "]"
        keys: int = e_call_rt(m, f, "pa_dict_keys", keys_ty,
                              [e_load_slot(m, f, src_slot2, from_ty)])
        rc_temp_push_borrowed(m, f, keys)
        keys_slot: int = fn_slot_new(f, keys_ty)
        store_tmp_slot(m, f, keys_slot, keys, keys_ty)
        n_slot2: int = fn_slot_new(f, IR_INT)
        store_tmp_slot(m, f, n_slot2, e_len(m, f, e_load_slot(m, f, keys_slot, keys_ty)), IR_INT)
        i_slot2: int = fn_slot_new(f, IR_INT)
        store_tmp_slot(m, f, i_slot2, e_const_int(m, f, 0), IR_INT)
        cond2: int = fn_new_block(f, "promote.set.cond")
        body2: int = fn_new_block(f, "promote.set.body")
        end2: int = fn_new_block(f, "promote.set.end")
        e_jump(m, f, cond2)
        fn_switch(f, cond2)
        cc2: int = e_cmp(m, f, "lt", e_load_slot(m, f, i_slot2, IR_INT),
                        e_load_slot(m, f, n_slot2, IR_INT))
        e_branch(m, f, cc2, body2, end2)
        fn_switch(f, body2)
        kv: int = e_index_get(m, f, e_load_slot(m, f, keys_slot, keys_ty),
                             e_load_slot(m, f, i_slot2, IR_INT), se2)
        nk: int = coerce(m, f, kv, se2, de2)
        rc_inc(m, f, nk)
        e_call_rt_void(m, f, "pa_dict_set",
                       [e_load_slot(m, f, out_slot2, to_ty), nk, e_const_int(m, f, 0)])
        inc2: int = e_bin_ty(m, f, "add", IR_INT, e_load_slot(m, f, i_slot2, IR_INT),
                            e_const_int(m, f, 1))
        e_store_slot(m, f, i_slot2, inc2)
        e_jump(m, f, cond2)
        fn_switch(f, end2)
        return e_load_slot(m, f, out_slot2, to_ty)
    return -1
# ──类键的 dunder 槽（dunder 槽同口径）──
def dict_dunder_slots(scope_ctx: PyImportContext, kt: str) -> list[int]:
    # 用户类键同时定义了 __hash__ 与 __eq__（普通方法、槽可用）时返回
    # [hash_slot, eq_slot]，否则 [-1, -1]：运行期按 key_kind=3 的实例分派
    # （没有 __hash__ 只有 __eq__ 的类按 CPython 抛 unhashable TypeError）。
    out: list[int] = [-1, -1]
    ci: int = cls_find(scope_ctx, kt)
    if ci < 0:
        return out
    cl: Cls = scope_ctx.registry.items[ci]
    hi: int = cls_lk_find(cl, "__hash__")
    ei: int = cls_lk_find(cl, "__eq__")
    if hi < 0 or ei < 0:
        return out
    if cl.lk_kinds[hi] != 0 or cl.lk_kinds[ei] != 0:
        return out
    if len(cl.lk_ptys[hi]) != 1 or len(cl.lk_ptys[ei]) != 2:
        return out
    if cl.lk_slots[hi] < 0 or cl.lk_slots[ei] < 0:
        return out
    out[0] = cl.lk_slots[hi]
    out[1] = cl.lk_slots[ei]
    return out


# A plain dictionary conversion preserves the pointer, not the payload ABI.
# Bind the representation while each value of the literal can still be coerced.
def dynamic_dict_literal(n: Node, want: str) -> bool:
    if n.kind == "DCMP" and ty_is_dict_ty(want):
        return True
    if n.kind == "LABELED" and n.head == "Dict" and ty_is_dict_ty(want):
        return True
    return False

def dict_update_op(scope_ctx: PyImportContext, dst: str, src: str, where: str = "dict update") -> str:
    # 批量写入只复制外层；键必须沿用目标哈希域，值按实际存储表示转换。
    if not ty_is_dict_ty(src):
        unsup(where + " requires a dictionary, got " + src)
    kt: str = scope_ctx.semantic.types.dict_key(dst)
    sk: str = scope_ctx.semantic.types.dict_key(src)
    vt: str = scope_ctx.semantic.types.dict_value(dst)
    sv: str = scope_ctx.semantic.types.dict_value(src)
    if sk != kt:
        if kt != "unknown" or sk not in (IR_INT, IR_STR):
            unsup(where + " key type mismatch: " + sk + " -> " + kt)
    if sv == vt:
        return "pa_dict_update"
    if vt == "unknown":
        if sv == IR_FLOAT:
            return "pa_dict_update_f64"
        if sv == IR_BOOL:
            return "pa_dict_update_bool"
        if sv == IR_NONE:
            return "pa_dict_update_none"
        return "pa_dict_update"
    if vt == IR_FLOAT and sv in (IR_INT, IR_BOOL):
        return "pa_dict_update_i2f"
    check_dynamic_list_alias(sv, vt)
    if sv == "list[float]" and vt == "list[unknown]":
        # 只共享带浮点表示标记的列表，不复制或改写其中的元素。
        return "pa_dict_update"
    unsup(where + " value type mismatch: " + sv + " -> " + vt)
    return ""


def dict_source_op(m: IrMod, env: Env, dst: str, source: Node, where: str) -> str:
    if source.head == "Dict" and not source.groups:
        return "pa_dict_update"
    return dict_update_op(m.imports, dst, expr_type(m, env, source), where)


def gen_dict_literal(m: IrMod, f: IrFn, env: Env, n: Node, want: str) -> int:
    if n.kind == "DCMP":
        return gen_comp(m, f, env, n, want)
    # 字典降级：pa_dict_new(hash_kind, key_own, val_own, hslot, eslot)
    # 后按源码顺序逐个 pa_dict_set / pa_dict_update（`**` 解包）；堆键/堆值先
    # retain_elem 一份引用。want 非空时按目标存储类型构造（typed literal：
    # `d = {1:1}` 的 d 槽被 AugAssign 加宽成 dict[int,float] 后值要 convert）。
    ty: str = want
    if ty == "":
        ty = expr_type(m, env, n)
    kt: str = m.semantic.types.dict_key(ty)
    vt: str = m.semantic.types.dict_value(ty)
    if kt == "" or vt == "":
        unsup("dict literal type")
    kk: int = e_const_int(m, f, hash_key_kind_of(m, kt))
    ko: int = e_const_int(m, f, own_kind_of(m.imports, kt))
    vo: int = e_const_int(m, f, own_kind_of(m.imports, vt))
    # 类键传递 __hash__ 和 __eq__ 的槽号；没有静态槽时用 -1 动态分派。
    dsl: list[int] = dict_dunder_slots(m.imports, kt)
    hs: int = e_const_int(m, f, dsl[0])
    es: int = e_const_int(m, f, dsl[1])
    d: int = e_call_rt(m, f, "pa_dict_new", ty, [kk, ko, vo, hs, es])
    # 字典降级用 push_temp（不是 def_heap）：写槽走 retain 而非 take。
    rc_temp_push_borrowed(m, f, d)
    gi: int = 0
    while gi < len(n.groups):
        lab: str = n.groups[gi].label
        if lab == "unpack:":
            gi += 1
            uvn: Node = n.groups[gi].kids[0]
            if uvn.head == "Dict" and not uvn.groups:
                gi += 1
                continue
            update: str = dict_source_op(m, env, ty, uvn, "dict unpack")
            uv: int = gen_expr(m, f, env, uvn)
            e_call_rt_void(m, f, update, [d, uv])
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
        if want != "":
            decl_cross_guard(kty, kt, "dict literal key")
        k: int = gen_expr(m, f, env, kn)
        k = coerce_receiver(m, f, k, kty, kt)
        # 字典降级：move_fresh 失败才 retain_elem（unknown 域按注册表
        # 保守 retain；fresh 堆值被容器 take 走，标量域不 retain）。
        if take_owned_fresh(m, f, k, kt, kty) == 0:
            retain_elem_kind(m, f, k, own_kind_of(m.imports, kt), kty)
        vty: str = expr_type(m, env, vn)
        if boxed_list_literal(vn, vty, vt):
            v: int = gen_list_typed_literal(m, f, env, vn, vt, 1)
            vty = vt
        else:
            if want != "":
                decl_cross_guard(vty, vt, "dict literal value")
            v = gen_expr(m, f, env, vn)
        if bad_elem_ty(m.imports, vty, vt) == 1:
            pv: int = promote_container(m, f, v, vty, vt)
            if pv < 0:
                unsup("dict literal value conversion not supported: " + vty + " -> " + vt)
            v = pv
            vty = vt
        v = coerce_receiver(m, f, v, vty, vt)
        if take_owned_fresh(m, f, v, vt, vty) == 0:
            retain_elem_kind(m, f, v, own_kind_of(m.imports, vt), vty)
        e_call_rt_void(m, f, "pa_dict_set", [d, k, v])
    return d


BIG_BINARY_RUNTIME: dict[str, str] = {
    "+": "pa_big_add", "-": "pa_big_sub", "*": "pa_big_mul",
    "/": "pa_big_truediv", "//": "pa_big_floordiv", "%": "pa_big_mod",
    "**": "pa_big_pow", "<<": "pa_big_lshift", ">>": "pa_big_rshift",
    "&": "pa_big_and", "|": "pa_big_or", "^": "pa_big_xor",
}


def big_bin_rt(op: str) -> str:
    runtime: str = BIG_BINARY_RUNTIME.get(op, "")
    if not runtime:
        unsup("big binary op " + op)
    return runtime


def gen_big_binop(m: IrMod, f: IrFn, env: Env, n: Node, op: str,
                  lt: str, rt: str) -> int:
    # lower_big_binary：两侧先求值，再按 AST 类型逐个加宽到 big；
    # 运算全走 pa_big_*（真除 / 是 pa_big_truediv，结果 float）。
    rty: str = binary_type(m.imports, op, lt, rt)
    exp: str = m.expect
    m.expect = ""
    at: str = lt
    bt: str = rt
    a: int = -1
    b: int = -1
    if is_u64_const_leaf(n.kids[0]) and lt == "u64":
        at = "big"
        a = gen_big_value(m, f, env, n.kids[0])
    else:
        a = gen_expr(m, f, env, n.kids[0])
    if is_u64_const_leaf(n.kids[1]) and rt == "u64":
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


# ── covmod：序列重复/拼接、dict 合并、range 值域（表达式运算/序列内建）──
def builtin_dict_ty(m: IrMod, env: Env, n: Node) -> str:
    # cov-set：内建 dict()/dict(d)/dict(pairs)/dict(**kwargs) 的静态结果类型
    # （typecheck 口径；空实参在带注解期望时取注解类型，见实现）。
    db0: list[Node] = maybe_grp(n, "args:")
    if (len(db0) == 0 or m.policy.call_binding) and m.expect[0:5] == "dict[":
        return m.expect
    return builtin_dict_call_ty(m, env, n)


def numeric_bin(m: IrMod, f: IrFn, kind: str, ty: str, a: int, b: int) -> int:
    if ty == IR_FLOAT and m.policy.numeric_protocol:
        # True division retains the language’s IEEE divsd semantics.
        if kind == "floordiv":
            return e_call_rt(m, f, "pa_math_floor_div", ty, [a, b])
        if kind == "mod":
            return e_call_rt(m, f, "pa_math_float_mod", ty, [a, b])
        if kind == "pow":
            return e_call_rt(m, f, "pa_math_float_pow", ty, [a, b])
    return e_bin_ty(m, f, kind, ty, a, b)


def builtin_divmod_ty(m: IrMod, env: Env, n: Node) -> str:
    # T-COV：内建 divmod 的静态结果类型（任一实参 big → 两侧加宽到 big，
    # 元组元素类型 big；否则 int/bool 域 → 同构 int 元组）。
    dm0: list[Node] = maybe_grp(n, "args:")
    if len(dm0) != 2:
        unsup("divmod argument count")
    dmt0: str = expr_type(m, env, dm0[0])
    dmt1: str = expr_type(m, env, dm0[1])
    if (dmt0 == IR_FLOAT or dmt1 == IR_FLOAT) and is_num_ty(dmt0) == 1 and is_num_ty(dmt1) == 1:
        return "tuple[float, float]"
    if dmt0 == "big" or dmt1 == "big":
        return "tuple[big, big]"
    if (dmt0 == IR_INT or dmt0 == IR_BOOL) and (dmt1 == IR_INT or dmt1 == IR_BOOL):
        return "tuple[int, int]"
    unsup("divmod on " + dmt0 + "/" + dmt1)
    return ""


def gen_builtin_divmod(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # T-COV：内建 divmod(a, b)（内建的 -O0 形态）：两侧先求值、
    # 再按 AST 类型加宽到 big（int 路径无 coerce），商/余各发一条 bin/pa_big_*，
    # 只将结果元组压入临时栈，商和余数由元组持有。
    dd: list[Node] = maybe_grp(n, "args:")
    if len(dd) != 2:
        unsup("divmod argument count")
    at: str = expr_type(m, env, dd[0])
    bt: str = expr_type(m, env, dd[1])
    if at == "big" or bt == "big":
        # divmod 内建的 -O0 序：每个操作数求值后**立即**加宽到 big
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
    if (at == IR_FLOAT or bt == IR_FLOAT) and is_num_ty(at) == 1 and is_num_ty(bt) == 1:
        x: int = coerce(m, f, gen_expr(m, f, env, dd[0]), at, IR_FLOAT)
        y: int = coerce(m, f, gen_expr(m, f, env, dd[1]), bt, IR_FLOAT)
        quot: int = numeric_bin(m, f, "floordiv", IR_FLOAT, x, y)
        rem: int = numeric_bin(m, f, "mod", IR_FLOAT, x, y)
        pair: int = e_tuple_new(m, f, [quot, rem], "tuple[float, float]")
        rc_temp_push(m, f, pair)
        return pair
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


# T-COV：内建类型对象的静态名字（type(x) 载荷 / isinstance 目标判定口径）。
def ty_static_name(t: str) -> str:
    if t == IR_INT or is_fixed_wide_ty(t):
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
    if ty_is_dict_ty(t):
        return "dict"
    if ty_is_tuple_ty(t) == 1:
        return "tuple"
    return ""


def exc_isinstance_builtin_name(tn: Node) -> str:
    # cov-exc2：isinstance 目标为**内建异常名**（反射内建的
    # 分支；含 BaseException/OSError/... 全表）→ 返回异常名串。
    if not is_name_expr(tn):
        return ""
    nm: str = head_args(tn.head)
    if is_exc_name(nm):
        return nm
    return ""


def exc_isinstance_class_name(m: IrMod, tn: Node) -> str:
    if is_name_expr(tn):
        nm2: str = head_args(tn.head)
        cix2: int = cls_find(m.imports, nm2)
        if cix2 >= 0 and m.imports.registry.items[cix2].is_exc == 1:
            return exc_local_key(m, nm2)
        fr: PySymbolBinding = pymod_from_row(m.imports, nm2)
        if fr.kind == 3:
            ci2: int = pymodcls_exc_lookup(m.imports, fr.mod, fr.member)
            if ci2 >= 0:
                return m.imports.layouts[ci2].key
        return ""
    return pymodcls_exc_of_node(m, tn)


def tt_type_code(nm: str) -> int:
    # isinstance 目标的运行期类型码（pa_any_type_is 第三实参）。
    # 下标序 = 类型码值序；未建模名字 -1。
    codes: list[str] = ["bool", "int", "float", "str", "bytes",
                        "list", "dict", "tuple", "set"]
    for i, item in enumerate(codes):
        if item == nm:
            return i + 1
    return -1

def class_bool_value(m: IrMod, f: IrFn, v: int, ty: str) -> int:
    ci: int = cls_find(m.imports, ty)
    if ci < 0:
        # 纯 Python 模块类（decimal.Decimal 等）的 __bool__：
        # 模块类实例按类处理，bool(x) 走同一个 __bool__ 槽。
        pci: int = pymodcls_by_ty(m.imports, ty)
        if pci >= 0:
            row: int = pymodcls_method_row(m.imports, pci, "__bool__")
            if row < 0 or m.imports.methods[row].kind != 0 or m.imports.methods[row].signature.ret != IR_BOOL:
                unsup("bool() of unmodeled class " + ty)
            return e_vcall(m, f, m.imports.methods[row].slot, IR_BOOL, [v])
        unsup("bool() of unmodeled class " + ty)
    cl: Cls = m.imports.registry.items[ci]
    bi: int = cls_lk_find(cl, "__bool__")
    if bi >= 0 and cl.lk_rets[bi] == IR_BOOL and len(cl.lk_ptys[bi]) == 1:
        return e_vcall(m, f, cl.lk_slots[bi], IR_BOOL, [v])
    if bi >= 0:
        unsup("__bool__ signature")
    li: int = cls_lk_find(cl, "__len__")
    if li < 0:
        return e_const_bool(m, f, 1)
    if len(cl.lk_ptys[li]) != 1 or cl.lk_rets[li] != IR_INT:
        unsup("__len__ signature")
    size: int = e_vcall(m, f, cl.lk_slots[li], IR_INT, [v])
    return e_cmp(m, f, "ne", size, e_const_int(m, f, 0))


def tuple_isinstance(m: IrMod, f: IrFn, env: Env, arg: Node, st: str, targets: Node) -> int:
    obj: int = gen_expr(m, f, env, arg)
    found: int = e_const_bool(m, f, 0)
    for item in targets.kids:
        if not is_name_expr(item):
            unsup("nested isinstance tuple")
        name: str = head_args(item.head)
        cid: int = cls_find(m.imports, name)
        if exc_isinstance_builtin_name(item) != "" and (is_exc_value_ty(m.imports, st) or st == "unknown"):
            target: int = e_const_str(m, f, intern_str(m, name))
            exc_hit: int = e_call_rt(m, f, "pa_is_exc", IR_BOOL, [obj, target])
            found = e_bin_ty(m, f, "or", IR_BOOL, found, exc_hit)
            continue
        if cid >= 0 and cls_find(m.imports, st) >= 0:
            bit: int = e_call_rt(m, f, "pa_is_instance_of", IR_BOOL, [obj, e_const_int(m, f, cls_id_hash(m.identity.runtime_name + "." + name))])
            found = e_bin_ty(m, f, "or", IR_BOOL, found, bit)
        elif name in ("object", "bytes", "str", "int", "bool", "float", "list", "tuple", "dict"):
            match0: int = isinstance_static_ok(st, name)
            if match0 < 0:
                unsup("isinstance tuple subject " + st)
            if match0 == 1:
                found = e_const_bool(m, f, 1)
        else:
            unsup("isinstance tuple member " + name)
    return found


def folded_isinstance(m: IrMod, f: IrFn, env: Env, subject: Node, hit: int) -> int:
    if m.policy.single_evaluation:
        gen_expr(m, f, env, subject)
    return e_const_bool(m, f, hit)


def gen_builtin_isinstance(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # Constant folding may elide the test but not evaluation of its subject.
    ia: list[Node] = maybe_grp(n, "args:")
    if len(ia) != 2:
        unsup("isinstance argument count")
    tn: Node = ia[1]
    st: str = expr_type(m, env, ia[0])
    if tn.kind == "SEQ" and tn.head == "Tuple":
        return tuple_isinstance(m, f, env, ia[0], st, tn)
    # cov-exc2：isinstance 的异常类目标（反射内建的三个异常
    # 分支：内建异常名 / 自定义异常类 / 模块异常类）→ 运行期 pa_is_exc(值, 类名串)。
    eb: str = exc_isinstance_builtin_name(tn)
    ec: str = ""
    if eb == "":
        ec = exc_isinstance_class_name(m, tn)
    if eb != "" or ec != "":
        okx: bool = False
        if st == "unknown" or st == IR_EXC or is_exc_name(st):
            okx = True
        elif eb != "":
            # 内建异常名目标：该分支还接受 Class 静态类型（富异常
            # 实例/普通类实例/模块类实例）→ 运行期判（运行期给 false）。
            if ty_is_cls(m.imports, st) or pymodcls_is_ty(m.imports, st) or pymodcls_is_exc_ty(m.imports, st):
                okx = True
            elif natcls_is_ty(st):
                okx = True
        nmx: str = eb
        if nmx == "":
            nmx = ec
        if not okx:
            return folded_isinstance(m, f, env, ia[0], 0)
        vx: int = gen_expr(m, f, env, ia[0])
        sx: int = e_const_str(m, f, intern_str(m, nmx))
        return e_call_rt(m, f, "pa_is_exc", IR_BOOL, [vx, sx])
    tcix: int = pymodcls_expr_class(m.imports, tn)
    if tcix >= 0:
        # 跨模块模块类：类 id 与定义模块 cls.qual 同口径（模块名.类名 FNV-1a）。
        vx2: int = gen_expr(m, f, env, ia[0])
        cidx: int = e_const_int(m, f, cls_id_hash(m.imports.layouts[tcix].key))
        return e_call_rt(m, f, "pa_is_instance_of", IR_BOOL, [vx2, cidx])
    if not is_name_expr(tn):
        unsup("isinstance target shape")
    nm: str = head_args(tn.head)
    abc_row: PySymbolBinding = pymod_from_row(m.imports, nm)
    if abc_row.kind > 0 and abc_row.mod == "collections.abc" and abc_row.kind == 3:
        abc_full: str = abc_row.mod + "." + abc_row.member
        abc_obj: int = gen_expr(m, f, env, ia[0])
        if st == IR_FLOAT:
            abc_obj = coerce(m, f, abc_obj, st, "unknown")
        abc_name: int = e_const_str(m, f, intern_str(m, abc_full))
        return e_call_rt(m, f, "pa_is_named_class", IR_BOOL, [abc_obj, abc_name])
    tgt: str = ty_static_name(st)
    hit: int = 0
    if nm == "object":
        # B13：object 目标恒真（静态折叠口径）。
        return folded_isinstance(m, f, env, ia[0], 1)
    if nm == "int":
        if st == IR_BOOL:
            hit = 1
        elif tgt == "int":
            hit = 1
    elif nm == "complex":
        if st == "complex":
            hit = 1
    elif nm in ("bool", "str", "float", "bytes"):
        if tgt == nm:
            hit = 1
    elif nm in ("list", "dict", "tuple", "slice"):
        if nm == "slice" and st == "unknown":
            return e_call_rt(m, f, "pa_is_slice", IR_BOOL, [gen_expr(m, f, env, ia[0])])
        if tgt == nm or (nm == "slice" and st == "slice"):
            hit = 1
    elif nm == "set":
        # 模块链：copy.py 的 isinstance(x, set)（反射内建
        # 的 kind_is(Set) 分支；此前漏 set 目标 → fail-closed）。
        if tgt == "set":
            hit = 1
    elif cls_find(m.imports, nm) >= 0:
        # m4-parity：类目标（反射内建的 Class 分支）——运行期
        # pa_is_instance_of(值, 类 id)。类 id = fnv1a64("__main__." + 类名) 的
        # 有符号 int64（模块符号的类 id 口径）。
        v: int = gen_expr(m, f, env, ia[0])
        cid: int = e_const_int(m, f, cls_id_hash(m.identity.runtime_name + "." + nm))
        return e_call_rt(m, f, "pa_is_instance_of", IR_BOOL, [v, cid])
    else:
        # 静态已知的 type[C] 目标可以折叠成布尔常量。
        cvt9: str = class_val_ty(m, env, tn)
        if cvt9 != "":
            cnv9: str = cvt9[5:len(cvt9) - 1]
            pci9: int = pymodcls_by_ty(m.imports, cnv9)
            if pci9 >= 0:
                if st == cnv9:
                    return folded_isinstance(m, f, env, ia[0], 1)
                if st == "unknown" or pymodcls_is_ty(m.imports, st):
                    v9m: int = gen_expr(m, f, env, ia[0])
                    cid9m: int = e_const_int(m, f, cls_id_hash(m.imports.layouts[pci9].key))
                    return e_call_rt(m, f, "pa_is_instance_of", IR_BOOL, [v9m, cid9m])
                return folded_isinstance(m, f, env, ia[0], 0)
            if st == cnv9:
                return folded_isinstance(m, f, env, ia[0], 1)
            if st != "unknown" and cls_find(m.imports, st) >= 0:
                tci9: int = cls_find(m.imports, st)
                if mi_mro_has(m.imports.registry.items[tci9].mro, cls_find(m.imports, cnv9)) == 1:
                    return folded_isinstance(m, f, env, ia[0], 1)
            if st == "unknown":
                v9: int = gen_expr(m, f, env, ia[0])
                cid9: int = e_const_int(m, f, cls_id_hash(m.identity.runtime_name + "." + cnv9))
                return e_call_rt(m, f, "pa_is_instance_of", IR_BOOL, [v9, cid9])
            return folded_isinstance(m, f, env, ia[0], 0)
        unsup("isinstance target " + nm)
    if tgt == "" and hit == 0:
        # cov-exc2：静态类型已定型（异常值/类实例/None/函数值/...）却不属于
        # 任何已建模的内建类型族 → kind_is 全不命中 → const false
        # （object 目标已在上面恒真返回；type 目标仍 fail-closed）。
        if st == "":
            unsup("isinstance of " + st)
        if ty_union_domain(st) == 1:
            # P0（生产 type_tags 档）：反射内建的 P2 分支 ——
            # unknown 值域的内建目标改走运行期标签判定 pa_any_type_is(v, 0, code)，
            # 而非 type_tags 关闭（契约档）的探针/const false 口径（后者对 int/bool/
            # bytes/None/tuple/set 静默恒假，见 docs/arch/165 §4.4）。
            if m.facts.type_tags == 1:
                code: int = tt_type_code(nm)
                if code >= 0:
                    vtt: int = gen_expr(m, f, env, ia[0])
                    return e_call_rt(m, f, "pa_any_type_is", IR_BOOL,
                                     [vtt, e_const_int(m, f, 0),
                                      e_const_int(m, f, code)])
            # B02：unknown 值域（含显式联合）静态类型 —— 反射内建
            # 在 type_tags 关闭（canonical 口径）下的分支：可运行期探针的内建走
            # pa_is_str/pa_is_seq/pa_is_dict/pa_is_complex/pa_any_is_float（求值实参）；
            # 判不准的内建（int/bool/bytes/range/type/...）const false（不求值）。
            if nm == "str":
                return e_call_rt(m, f, "pa_is_str", IR_BOOL, [gen_expr(m, f, env, ia[0])])
            if nm in ("list", "tuple"):
                return e_call_rt(m, f, "pa_is_seq", IR_BOOL, [gen_expr(m, f, env, ia[0])])
            if nm == "dict":
                return e_call_rt(m, f, "pa_is_dict", IR_BOOL, [gen_expr(m, f, env, ia[0])])
            if nm == "complex":
                return e_call_rt(m, f, "pa_is_complex", IR_BOOL, [gen_expr(m, f, env, ia[0])])
            if nm == "float":
                return e_call_rt(m, f, "pa_any_is_float", IR_BOOL, [gen_expr(m, f, env, ia[0])])
            return folded_isinstance(m, f, env, ia[0], 0)
        return folded_isinstance(m, f, env, ia[0], 0)
    return folded_isinstance(m, f, env, ia[0], hit)


def ty_is_range_ty(t: str) -> bool:
    if t == "range":
        return True
    if len(t) > 6 and t.startswith("range[") and t[len(t) - 1] == "]":
        return True
    return False


def range_attr_ty(attr: str) -> str:
    # range 的三个只读属性（range 属性）。
    if attr in ("start", "stop", "step"):
        return IR_INT
    unsup("range attribute ." + attr)
    return ""


def range_call_ty(m: IrMod, env: Env, n: Node) -> str:
    # typecheck：range(start,stop,step) 实参必须是数值域，结果 range[int]。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 3:
        unsup("range() 参数个数")
    i: int = 0
    while i < len(args):
        at: str = expr_type(m, env, args[i])
        # 模块链：unknown 实参按 int 域直通（typecheck 允许 unknown，
        # coerce(unknown→int) 是机器字直通；stdlib/calendar.py 的推导式循环）。
        if at != IR_INT and at != IR_BOOL and at != "unknown":
            unsup("range() 实参类型 " + at + " @line " + str(m.cur_line))
        i += 1
    return "range[int]"


def seq_ty_ok(t: str) -> bool:
    if t == IR_STR or t == "bytes":
        return True
    if ty_is_list_ty(t) == 1 or ty_is_tuple_ty(t) == 1:
        return True
    return False


def seq_rep_ty(scope_ctx: PyImportContext, t: str) -> str:
    # 重复结果类型（typecheck 口径）：str/bytes/list 原样；同构 tuple
    # → tuple[E, ...]（变长）。
    if t == IR_STR or t == "bytes":
        return t
    if ty_is_list_ty(t) == 1:
        return t
    ets: list[str] = scope_ctx.semantic.types.tuple_elements(t)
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


def seq_concat_ty(scope_ctx: PyImportContext, lt: str, rt: str) -> str:
    # list+list 同基因；tuple+tuple 逐元素拼接（typecheck 的定长展开）。
    if ty_is_list_ty(lt) == 1 and ty_is_list_ty(rt) == 1:
        if scope_ctx.semantic.types.list_element(lt) != scope_ctx.semantic.types.list_element(rt):
            unsup("list concat elem mismatch: " + lt + " + " + rt)
        return lt
    if ty_is_tuple_ty(lt) == 1 and ty_is_tuple_ty(rt) == 1:
        ea: list[str] = scope_ctx.semantic.types.tuple_elements(lt)
        eb: list[str] = scope_ctx.semantic.types.tuple_elements(rt)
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


def binop_seq_ty(scope_ctx: PyImportContext, op: str, lt: str, rt: str) -> str:
    if op == "*":
        if (rt == IR_INT or rt == IR_BOOL) and seq_ty_ok(lt):
            return seq_rep_ty(scope_ctx, lt)
        if (lt == IR_INT or lt == IR_BOOL) and seq_ty_ok(rt):
            return seq_rep_ty(scope_ctx, rt)
        return ""
    if op == "+":
        return seq_concat_ty(scope_ctx, lt, rt)
    if op == "|":
        if scope_ctx.semantic.types.dict_key(lt) != "" and scope_ctx.semantic.types.dict_key(rt) != "":
            return lt
    return ""


def gen_seq_repeat(m: IrMod, f: IrFn, env: Env, n: Node, lt: str, rt: str) -> int:
    # 两侧按序求值，再把次数 coerce 到 int，调
    # Str/Bytes/List Repeat；结果 def_heap（push_temp + fresh）。
    a: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
    b: int = gen_expr(m, f, env, n.kids[1])
    seq_ty: str = lt
    seq_v: int = a
    cnt_v: int = b
    cnt_ty: str = rt
    if seq_ty_ok(rt):
        seq_ty = rt
        seq_v = b
        cnt_v = a
        cnt_ty = lt
    cnt_v = coerce(m, f, cnt_v, cnt_ty, IR_INT)
    rty: str = seq_rep_ty(m.imports, seq_ty)
    fn: str = "pa_list_repeat"
    if seq_ty == IR_STR:
        fn = "pa_str_repeat"
    elif seq_ty == "bytes":
        fn = "pa_bytes_repeat"
    v: int = e_call_rt(m, f, fn, rty, [seq_v, cnt_v])
    rc_temp_push(m, f, v)
    return v


def gen_seq_concat(m: IrMod, f: IrFn, env: Env, n: Node, lt: str, rt: str) -> int:
    # list/tuple 拼接 = 列表拷贝(左) → push_temp+fresh →
    # 列表扩展(拷贝, 右)。拷贝的 IR 类型标注为**结果类型**。
    a: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
    b: int = gen_expr(m, f, env, n.kids[1])
    rty: str = seq_concat_ty(m.imports, lt, rt)
    if rty == "":
        unsup("seq concat " + lt + " + " + rt)
    v: int = e_call_rt(m, f, "pa_list_copy", rty, [a])
    rc_temp_push(m, f, v)
    e_call_rt_void(m, f, "pa_list_extend", [v, b])
    return v


def gen_dict_union(m: IrMod, f: IrFn, env: Env, n: Node, lt: str) -> int:
    # dict | dict = 字典拷贝(左) → push_temp+fresh →
    # DictUpdate(拷贝, 右)。
    a: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
    b: int = gen_expr(m, f, env, n.kids[1])
    v: int = e_call_rt(m, f, "pa_dict_copy", lt, [a])
    rc_temp_push(m, f, v)
    e_call_rt_void(m, f, dict_source_op(m, env, lt, n.kids[1], "dict union"), [v, b])
    return v


# ──用户类/模块类的算术运算符（
# 二元 dunder 降级 + dunder 调用的 -O0 形态）────────────────────────────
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
    pt: str = m.imports.methods[row].signature.params[0]
    ret: str = m.imports.methods[row].signature.ret
    if ret == "":
        unsup("module class " + m.imports.layouts[ci].name + "." + m.imports.methods[row].name +
              " return type not annotated")
    if (pt or "unknown") != aty:
        other = coerce(m, f, other, aty, pt or "unknown")
    res: int = e_vcall(m, f, m.imports.methods[row].slot, ret, [recv, other])
    rc_method_result(m, f, res, ret)
    return res


def gen_dunder_binop_side(m: IrMod, f: IrFn, env: Env, n: Node, st: str,
                          ot: str, name: str, mirror: int) -> int:
    # 一侧（mirror=0 左操作数正向 / =1 右操作数反射）的 dunder 分派；
    # 没有可用实现时返回 -1，由调用者继续分派。
    ci: int = cls_find(m.imports, st)
    if ci >= 0 and m.imports.registry.items[ci].is_exc == 0:
        mi: int = cls_lk_find(m.imports.registry.items[ci], name)
        if mi < 0 or not dunder_lk_sig_ok(m.imports, m.imports.registry.items[ci], mi, 1):
            return -1
        if dunder_arg_ok(m.imports, m.imports.registry.items[ci].lk_ptys[mi][1], ot) == 0:
            return -1
        va: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
        vb: int = gen_expr(m, f, env, n.kids[1])
        if mirror == 1:
            return emit_cls_dunder2(m, f, m.imports.registry.items[ci], mi, vb, va, ot)
        return emit_cls_dunder2(m, f, m.imports.registry.items[ci], mi, va, vb, ot)
    pci: int = pymodcls_by_ty(m.imports, st)
    if pci >= 0:
        row: int = pymodcls_method_row(m.imports, pci, name)
        if row < 0 or m.imports.methods[row].kind != 0 or len(m.imports.methods[row].signature.params) != 1:
            return -1
        if m.imports.methods[row].signature.params[0][0:1] == "*":
            return -1
        if dunder_arg_ok(m.imports, m.imports.methods[row].signature.params[0], ot) == 0:
            return -1
        va2: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
        vb2: int = gen_expr(m, f, env, n.kids[1])
        if mirror == 1:
            return emit_pm_dunder2(m, f, pci, row, vb2, va2, ot)
        return emit_pm_dunder2(m, f, pci, row, va2, vb2, ot)
    return -1



# ──类实例目标的增量赋值（增量赋值降级的 cls_involved 分支）──
def aug_dunder_pick(imports_ctx: PyImportContext, cl: Cls, name: str, oty: str) -> int:
    # 候选方法下标（-1 = 没有可用实现）：签名除 self 外 1 个位置形参，且实参
    # 类型与形参兼容（dunder 调用的 arg_types 判据）。
    mi: int = cls_lk_find(cl, name)
    if mi < 0 or not dunder_lk_sig_ok(imports_ctx, cl, mi, 1):
        return -1
    if dunder_arg_ok(imports_ctx, cl.lk_ptys[mi][1], oty) == 0:
        return -1
    return mi


def gen_dunder_aug(m: IrMod, f: IrFn, env: Env, tg: Node, tty: str, val: Node,
                   vty: str, op: str) -> list[str]:
    # 增量赋值：__i<op>__ 优先，其次普通正向 dunder，最后右操作数的反射版
    # 增强赋值先求值目标，再求值右侧；
    # 返回 [vreg 文本, 结果类型]，无可用实现返回空表。
    nm: list[str] = dunder_binop_names(aug_bin_sym(op))
    if not nm:
        return []
    iname: str = "__i" + nm[0][2:len(nm[0])]
    lci: int = cls_find(m.imports, tty)
    rci: int = cls_find(m.imports, vty)
    mi: int = -1
    mirror: bool = False
    if lci >= 0:
        mi = aug_dunder_pick(m.imports, m.imports.registry.items[lci], iname, vty)
        if mi < 0:
            mi = aug_dunder_pick(m.imports, m.imports.registry.items[lci], nm[0], vty)
    if mi < 0 and rci >= 0:
        mi = aug_dunder_pick(m.imports, m.imports.registry.items[rci], nm[1], tty)
        mirror = True
    if mi < 0:
        return []
    ci: Cls = m.imports.registry.items[lci]
    if mirror:
        ci = m.imports.registry.items[rci]
    cur: int = aug_read(m, f, env, tg)
    rv: int = gen_expr(m, f, env, val)
    res: int = -1
    if mirror:
        res = emit_cls_dunder2(m, f, ci, mi, rv, cur, tty)
    else:
        res = emit_cls_dunder2(m, f, ci, mi, cur, rv, vty)
    return [str(res), ci.lk_rets[mi]]


def aug_dunder_retype(m: IrMod, f: IrFn, env: Env, tg: Node, tty: str,
                      rty: str) -> None:
    # 结果类型与目标声明类型不同（w += 2 的 W -> int）时，目标槽按
    # 类型检查的 join 口径退化成 unknown（之后读点走动态面）。属性/下标目标
    # 不建模槽加宽 -> fail-closed（不能把 int 写进堆字段）。
    if rty == tty or rty == "" or tty == "unknown":
        return
    if not is_name_expr(tg):
        unsup("augassign dunder result type " + rty + " on non-name target")
        return
    nm: str = head_args(tg.head)
    s: int = fn_slot_find(f, nm)
    if s >= 0:
        f.slot_ty[s] = "unknown"
        f.ownership.mark_dynamic(s)
        if env.find(nm) >= 0:
            env.set(nm, "unknown")
        return
    gi: int = gfind(m, nm)
    if gi < 0:
        unsup("augassign to unknown name " + nm)
    m.globals_t[gi] = "unknown"
    # 模块级全局在 setup_globals 里也登记进模块 env（expr_type 先查 env），
    # 槽的 join 退化必须同步到 env，否则后续读点仍按旧类类型降级。
    if env.find(nm) >= 0:
        env.set(nm, "unknown")

def gen_dunder_binop(m: IrMod, f: IrFn, env: Env, n: Node, op: str,
                     lt: str, rt: str) -> int:
    # 二元 dunder 降级：先左操作数的 __add__ 等，再右操作数的 __radd__
    # 等；两侧按从左到右的顺序求值。
    nm: list[str] = dunder_binop_names(op)
    if not nm:
        return -1
    r: int = gen_dunder_binop_side(m, f, env, n, lt, rt, nm[0], 0)
    if r >= 0:
        return r
    return gen_dunder_binop_side(m, f, env, n, rt, lt, nm[1], 1)


def gen_dunder_unary_named(m: IrMod, f: IrFn, env: Env, arg: Node,
                           oty: str, name: str) -> int:
    # 一元 dunder（__neg__/__pos__/__invert__/__abs__）：先求值操作数再 vcall，
    # 返回类型 = 方法声明返回类型（堆值 def_heap 口径）。
    ci: int = cls_find(m.imports, oty)
    if ci >= 0 and m.imports.registry.items[ci].is_exc == 0:
        mi: int = cls_lk_find(m.imports.registry.items[ci], name)
        if mi < 0 or not dunder_lk_sig_ok(m.imports, m.imports.registry.items[ci], mi, 0):
            return -1
        ret: str = m.imports.registry.items[ci].lk_rets[mi]
        if ret == "":
            ret = "unknown"
        v: int = gen_expr(m, f, env, arg)
        res: int = e_vcall(m, f, m.imports.registry.items[ci].lk_slots[mi], ret, [v])
        rc_method_result(m, f, res, ret)
        return res
    pci: int = pymodcls_by_ty(m.imports, oty)
    if pci >= 0:
        row: int = pymodcls_method_row(m.imports, pci, name)
        if row < 0 or m.imports.methods[row].kind != 0 or len(m.imports.methods[row].signature.params) != 0:
            return -1
        ret2: str = m.imports.methods[row].signature.ret
        if ret2 == "":
            unsup("module class " + m.imports.layouts[pci].name + "." + name +
                  " return type not annotated")
        v2: int = gen_expr(m, f, env, arg)
        res2: int = e_vcall(m, f, m.imports.methods[row].slot, ret2, [v2])
        rc_method_result(m, f, res2, ret2)
        return res2
    return -1


def gen_dunder_unary(m: IrMod, f: IrFn, env: Env, n: Node, op: str) -> int:
    # 一元降级的类实例分支；-1 = 非类/无实现（走原有数值路径）。
    name: str = dunder_unary_name(op)
    if name == "":
        return -1
    oty: str = expr_type(m, env, n.kids[0])
    # unknown 值域的一元 ~（一元降级：动态大整数时
    # AnyInvert(v, any_desc)，运行期按标签分派 big/int；结果 push_temp_unknown，
    # -O0 无 tag 变体，desc 常量只影响 IR 形态）。
    if op == "~" and m.semantic.dynamic_big and ty_union_domain(oty) == 1:
        vu: int = gen_expr(m, f, env, n.kids[0])
        uv: int = e_call_rt(m, f, "pa_any_invert", "unknown",
                            [vu, e_const_int(m, f, any_desc_of(m.imports, "unknown"))])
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
    elif op == "@":
        kind = "matmul"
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
    # B02：Optional 操作数的值面分派按内层类型（窄化后的 expr
    # 静态类型）；IR 类型文本/coerce 仍用原 Optional 形态（槽类型不变）。
    lts: str = ty_opt_strip(lt)
    rts: str = ty_opt_strip(rt)
    # 表达式运算二元降级：str/bytes 的 % 先于 Path/序列分支处理。
    if op == "%" and (lt == IR_STR or lt == "bytes"):
        return gen_percent_format(m, f, env, n, lt)
    # T-COV B04：Path / str → pa_path_join（Path
    # __truediv__ 分支；结果 push_temp + fresh，写槽走 take）。
    if op == "/" and lt == "pathlib.Path":
        if rt != IR_STR:
            unsup("Path / " + rt)
        pv0: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
        sv0: int = gen_expr(m, f, env, n.kids[1])
        pj: int = e_call_rt(m, f, "pa_path_join", "pathlib.Path", [pv0, sv0])
        rc_temp_push(m, f, pj)
        return pj
    if op == "+" and lt == IR_STR and is_exc_value_ty(m.imports, rt):
        prefix: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
        exc: int = gen_expr(m, f, env, n.kids[1])
        msg: int = e_call_rt(m, f, "pa_exc_value_str", IR_STR, [exc])
        rc_temp_push(m, f, msg)
        joined: int = e_bin_ty(m, f, "add", IR_STR, prefix, msg)
        rc_temp_push(m, f, joined)
        return joined
    if op == "+" and lt == IR_STR and rt == IR_STR:
        a1: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
        b1: int = gen_expr(m, f, env, n.kids[1])
        v1: int = e_bin_ty(m, f, "add", IR_STR, a1, b1)
        rc_temp_push(m, f, v1)
        return v1
    if op == "+" and lt == "bytes" and rt == "bytes":
        # bytes + bytes 与 str + str 同走通用 Bin（bin.add，
        # 结果类型 bytes），不是 pa_bytes_concat（那是 += 的 stmt_assign 形态）。
        ab1: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
        bb1: int = gen_expr(m, f, env, n.kids[1])
        vb1: int = e_bin_ty(m, f, "add", "bytes", ab1, bb1)
        rc_temp_push(m, f, vb1)
        return vb1
    sq: str = binop_seq_ty(m.imports, op, lts, rts)
    if sq != "":
        if op == "*":
            return gen_seq_repeat(m, f, env, n, lts, rts)
        if op == "|":
            return gen_dict_union(m, f, env, n, lts)
        return gen_seq_concat(m, f, env, n, lts, rts)
    if ty_is_set_ty(lts) and ty_is_set_ty(rts):
        if op in ("|", "&", "-", "^"):
            return gen_set_binop(m, f, env, n, op, lts, rts)
        unsup("binary op " + op + " on sets")
    # 用户类/模块类实例的算术运算（list/dict 分支之后、
    # complex/big/unknown/数值分支之前；先左操作数再右操作数反射版）。
    if (ty_is_cls(m.imports, lts) or ty_is_cls(m.imports, rts) or
            pymodcls_is_ty(m.imports, lts) or pymodcls_is_ty(m.imports, rts)):
        dbv: int = gen_dunder_binop(m, f, env, n, op, lts, rts)
        if dbv >= 0:
            return dbv
    if op == "@":
        unsup("binary op @ (IR 形态超出 asm.py 子集)")
    if complex_pair(lts, rts):
        cop: str = "add" if op == "+" else ("sub" if op == "-" else "mul")
        if op == "/":
            cop = "div"
        elif op not in ("+", "-", "*"):
            unsup("complex binary operator " + op)
        ca: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
        cb: int = gen_expr(m, f, env, n.kids[1])
        ca = coerce(m, f, ca, lt, "complex")
        cb = coerce(m, f, cb, rt, "complex")
        cv: int = e_call_rt(m, f, "pa_complex_" + cop, "complex", [ca, cb])
        rc_temp_push(m, f, cv)
        return cv
    # datetime / timedelta 的算术（datetime 分支）：
    # 类型检查与降级都在 natcls_dt_arith_* 里（直调运行期入口）。必须放在
    # 「数值域」判定之前 —— dt/td 不是数值类型，否则会掉到
    # unsup("binary op ... on non-int")。
    if natcls_dt_ty(lts) == 1 or natcls_dt_ty(rts) == 1 or \
            natcls_td_ty(lts) == 1 or natcls_td_ty(rts) == 1:
        dv2: int = natcls_dt_arith_gen(m, f, env, n, op, lts, rts)
        if dv2 >= 0:
            return dv2
        unsup("binary op " + op + " on datetime/timedelta")
    if lts == "big" or rts == "big":
        return gen_big_binop(m, f, env, n, op, lts, rts)
    if is_dyn_ty(lt) or is_dyn_ty(rt):
        # 表达式运算二元降级的 unknown 域分支：任一侧 unknown 且结果
        # 类型 unknown → pa_any_arith(aop, l, r, any_desc(l), any_desc(r))，
        # 结果 unknown 走 push_temp_unknown（静态类型可能是整数也可能是堆盒）。
        # 动态大整数时先试动态大整数二元运算 —— & | ^ ** << >>
        # 走 pa_any_big_binary(code, l, r, desc(l), desc(r))，运行期按 big/int/u64
        # 分派（400_big_dynamic_ops 的 object & object / object ** 2）。
        if m.semantic.dynamic_big:
            bcode: int = any_big_binary_code(op)
            if bcode >= 0:
                ba: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
                bb: int = gen_expr(m, f, env, n.kids[1])
                bop: int = e_const_int(m, f, bcode)
                bdl: int = e_const_int(m, f, any_big_desc(m.imports, lts))
                bdr: int = e_const_int(m, f, any_big_desc(m.imports, rts))
                bv: int = e_call_rt(m, f, "pa_any_big_binary", "unknown",
                                    [bop, ba, bb, bdl, bdr])
                rc_temp_push_unknown(m, f, bv)
                return bv
        aop: int = any_arith_code(op)
        ua: int = eval_before_effect(m, f, env, n.kids[0], n.kids[1])
        ub: int = gen_expr(m, f, env, n.kids[1])
        opv: int = e_const_int(m, f, aop)
        dl: int = e_const_int(m, f, any_cmp_desc(m.imports, lt))
        dr: int = e_const_int(m, f, any_cmp_desc(m.imports, rt))
        uv: int = e_call_rt(m, f, "pa_any_arith", "unknown", [opv, ua, ub, dl, dr])
        rc_temp_push_unknown(m, f, uv)
        return uv
    if is_num_ty(lts) == 0 or is_num_ty(rts) == 0:
        unsup("binary op " + op + " on non-int")
    rty: str = binary_type(m.imports, op, lts, rts)
    # 两侧先求值，再按 AST 类型逐个 coerce 到结果类型（-O0 口径）。
    a: int = gen_expr(m, f, env, n.kids[0])
    b: int = gen_expr(m, f, env, n.kids[1])
    a = coerce(m, f, a, lt, rty)
    b = coerce(m, f, b, rt, rty)
    return numeric_bin(m, f, kind, rty, a, b)
