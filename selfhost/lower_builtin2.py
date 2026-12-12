# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_builtin2.py —— R58 T-COV（B13 内建函数面）：isinstance/type/zip/
# min/max/divmod 与类型名方法（int.from_bytes/float.fromhex/bytes.fromhex）。
# 顺序契约：lower 组末段（lower_closure.py 之后）；新增纯函数段，无模块级初始化。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# 类型名当值（stage0 typecheck 的 type 对象子集）：只建模标量/内建容器类型名。
TYPE_VALUE_NAMES: list[str] = ["int", "bool", "float", "str", "bytes", "object",
                               "list", "dict", "tuple"]


def type_value_name(nm: str) -> str:
    i: int = 0
    while i < len(TYPE_VALUE_NAMES):
        if TYPE_VALUE_NAMES[i] == nm:
            return nm
        i += 1
    return ""


def ty_tag_name(ty: str) -> str:
    # IR 静态类型 -> 运行期 type 对象的名字串（stage0 TyKind -> RTTI 名）。
    if ty == IR_INT or ty == "u64":
        return "int"
    if ty == IR_BOOL:
        return "bool"
    if ty == IR_FLOAT:
        return "float"
    if ty == IR_STR:
        return "str"
    if ty == "bytes":
        return "bytes"
    if ty == IR_NONE:
        return "NoneType"
    if ty == "big":
        return "int"
    if ty_is_list_ty(ty) == 1:
        return "list"
    if ty_is_dict_ty(ty) == 1:
        return "dict"
    if ty_is_tuple_ty(ty) == 1:
        return "tuple"
    return ""


def gen_type_value(m: IrMod, f: IrFn, nm: str) -> int:
    # 类型名当值：stage0 发 const.str(名字) + mov -> type（与 type(x) 同形）。
    v: int = e_const_str(m, f, intern_str(m, nm))
    return e_mov(m, f, v, "type")


def unresolved_name_ty(m: IrMod, env: Env, nm: str) -> str:
    if type_value_name(nm) != "":
        return "type"
    unsup("unknown name " + nm)
    return ""


def gen_unresolved_name(m: IrMod, f: IrFn, nm: str) -> int:
    if type_value_name(nm) != "":
        return gen_type_value(m, f, nm)
    unsup("unknown name " + nm)
    return 0


def isinstance_static_ok(ty: str, tag: str) -> int:
    # 返回 -1 = 静态域未建模（fail-closed）；否则 0/1 = stage0 常量折叠结果
    # （CPython isinstance 语义）。
    if ty == "unknown" or ty == "":
        return -1
    if tag == "object":
        return 1
    if ty == IR_INT or ty == "u64" or ty == "big":
        if tag == "int":
            return 1
        return 0
    if ty == IR_BOOL:
        if tag == "int" or tag == "bool":
            return 1
        return 0
    if ty == IR_FLOAT:
        if tag == "float":
            return 1
        return 0
    if ty == IR_STR:
        if tag == "str":
            return 1
        return 0
    if ty == "bytes":
        if tag == "bytes":
            return 1
        return 0
    if ty_is_list_ty(ty) == 1:
        if tag == "list":
            return 1
        return 0
    if ty_is_dict_ty(ty) == 1:
        if tag == "dict":
            return 1
        return 0
    if ty_is_tuple_ty(ty) == 1:
        if tag == "tuple":
            return 1
        return 0
    return -1


def isinstance_args(m: IrMod, env: Env, n: Node) -> int:
    # 校验并返回折叠结果；-1 = 不折叠（调用方 fail-closed）。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 2:
        return -1
    ty: str = expr_type(m, env, args[0])
    tn: Node = args[1]
    if tn.kind != "LEAF" or tn.head[0:5] != "Name(":
        return -1
    tag: str = head_args(tn.head)
    if type_value_name(tag) == "":
        return -1
    return isinstance_static_ok(ty, tag)


def gen_isinstance_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    r: int = isinstance_args(m, env, n)
    if r < 0:
        unsup("isinstance on non-static type domain")
    # stage0 常量折叠后**不求值实参**（实测 print(isinstance(f(), int)) 无调用指令）。
    return e_const_bool(m, f, r)


def gen_type_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("type argument count")
    tn: str = ty_tag_name(expr_type(m, env, args[0]))
    if tn == "":
        unsup("type() of unmodeled type domain")
    # stage0：先求值操作数（副作用保留），再 const.str(类型名) + mov。
    gen_expr(m, f, env, args[0])
    return gen_type_value(m, f, tn)


def type_name_of_expr(m: IrMod, env: Env, n: Node) -> str:
    # type(x) 或类型名当值 的静态类型名；其余返回 ""。
    if n.kind == "LEAF" and n.head[0:5] == "Name(":
        return type_value_name(head_args(n.head))
    if n.kind == "CALL":
        fk: list[Node] = grp(n, "func:")
        if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head[0:5] == "Name(":
            if head_args(fk[0].head) == "type":
                args: list[Node] = maybe_grp(n, "args:")
                if len(args) == 1:
                    return ty_tag_name(expr_type(m, env, args[0]))
    return ""


def gen_type_compare(m: IrMod, f: IrFn, env: Env, n: Node, kind: str) -> int:
    # stage0：两个 type 操作数先各自求值，比较按静态类型名折叠成 const bool。
    if kind != "eq" and kind != "ne":
        unsup("type comparison " + kind)
    ta: str = type_name_of_expr(m, env, n.kids[0])
    tb: str = type_name_of_expr(m, env, n.kids[1])
    if ta == "" or tb == "":
        unsup("type comparison on unmodeled domain")
    gen_expr(m, f, env, n.kids[0])
    gen_expr(m, f, env, n.kids[1])
    eq: int = 0
    if ta == tb:
        eq = 1
    if kind == "ne":
        return e_const_bool(m, f, 1 - eq)
    return e_const_bool(m, f, eq)


def seq_elem_ty_l(ty: str) -> str:
    if ty == IR_STR:
        return IR_STR
    if ty == "bytes":
        return IR_INT
    if ty_is_list_ty(ty) == 1:
        return list_inner_ty(ty)
    if ty_is_dict_ty(ty) == 1:
        return dict_key_ty(ty)
    if ty[0:4] == "set[" and ty[len(ty) - 1] == "]":
        return ty[4:len(ty) - 1]
    if ty_is_range_ty(ty) == 1:
        return IR_INT
    if ty_is_tuple_ty(ty) == 1:
        ets: list[str] = tuple_elem_tys(ty)
        if len(ets) == 2 and ets[1] == "...":
            return ets[0]
        if len(ets) >= 1:
            i: int = 1
            while i < len(ets):
                if ets[i] != ets[0]:
                    # R60 B13：异构定长 tuple 作为 zip/enumerate 实参时，
                    # stage0 typecheck 的元素类型 join 退化成 unknown
                    # （枚举/zip 结果类型 list[tuple[..., unknown]]）。
                    return "unknown"
                i += 1
            return ets[0]
    if ty == "unknown":
        return "unknown"
    unsup("iterable type " + ty)
    return ""


def seq_as_list_lower(m: IrMod, f: IrFn, env: Env, arg: Node, out: list[str]) -> int:
    # stage0 seq_as_list：先求值，再按静态种类物化（str/bytes/dict/range）；
    # list/tuple 原样。out[0] 返回元素类型。
    ty: str = expr_type(m, env, arg)
    v: int = gen_expr(m, f, env, arg)
    if ty_is_list_ty(ty) == 1:
        out[0] = list_inner_ty(ty)
        return v
    if ty_is_tuple_ty(ty) == 1:
        out[0] = seq_elem_ty_l(ty)
        return v
    if ty == IR_STR:
        out[0] = IR_STR
        r: int = e_call_rt(m, f, "pa_str_to_list", "list[str]", [v])
        rc_temp_push(m, f, r)
        return r
    if ty == "bytes":
        out[0] = IR_INT
        r = e_call_rt(m, f, "pa_bytes_to_list", "list[int]", [v])
        rc_temp_push(m, f, r)
        return r
    if ty_is_dict_ty(ty) == 1:
        et: str = dict_key_ty(ty)
        out[0] = et
        r = e_call_rt(m, f, "pa_dict_keys", "list[" + et + "]", [v])
        rc_temp_push(m, f, r)
        return r
    if ty_is_range_ty(ty) == 1:
        # stage0 value_as_list 的 Range 分支：pa_range_to_list。
        out[0] = IR_INT
        r = e_call_rt(m, f, "pa_range_to_list", "list[int]", [v])
        rc_temp_push(m, f, r)
        return r
    if ty == "unknown":
        out[0] = "unknown"
        r = e_call_rt(m, f, "pa_any_iter_list", "list[unknown]", [v])
        rc_temp_push(m, f, r)
        return r
    unsup("cannot iterate in builtin: " + ty)
    return v


def gen_zip_keywords(m: IrMod, f: IrFn, n: Node) -> None:
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab[0:8] == "keyword ":
            if lab != "keyword strict:":
                unsup("zip unexpected keyword")
            kv: list[Node] = n.groups[ig].kids
            if len(kv) != 1:
                unsup("zip keyword shape")
            hd: str = kv[0].head
            if hd != "Constant(False)":
                unsup("zip(strict=...) requires literal False")
            e_const_bool(m, f, 0)
        ig += 1


def zip_seq_lower(m: IrMod, f: IrFn, env: Env, arg: Node, out: list[str]) -> int:
    # 空 list 字面量作 zip 实参时 stage0 保持元素洞 list[unknown]（typed literal）。
    if arg.kind == "SEQ" and arg.head == "List" and len(arg.kids) == 0:
        ex: str = m.expect
        m.expect = "list[unknown]"
        v: int = seq_as_list_lower(m, f, env, arg, out)
        m.expect = ex
        return v
    return seq_as_list_lower(m, f, env, arg, out)


def gen_zip_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    gen_zip_keywords(m, f, n)
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) == 1 and args[0].kind == "BIN" and args[0].head == "Starred":
        inner: list[Node] = args[0].kids
        if len(inner) != 1:
            unsup("zip starred shape")
        outer: int = gen_expr(m, f, env, inner[0])
        out: int = e_call_rt(m, f, "pa_zip_star", "list[unknown]", [outer])
        rc_temp_push_borrowed(m, f, out)
        return out
    if len(args) != 2:
        unsup("zip argument count")
    se1: list[str] = [""]
    se2: list[str] = [""]
    ex0: str = m.expect
    a: int = zip_seq_lower(m, f, env, args[0], se1)
    b: int = zip_seq_lower(m, f, env, args[1], se2)
    m.expect = ex0
    ty: str = "list[tuple[" + se1[0] + ", " + se2[0] + "]]"
    v: int = e_call_rt(m, f, "pa_zip2_list", ty, [a, b])
    rc_temp_push_borrowed(m, f, v)
    return v


def gen_divmod_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 2:
        unsup("divmod argument count")
    at: str = expr_type(m, env, args[0])
    bt: str = expr_type(m, env, args[1])
    et: str = IR_INT
    if at == "big" or bt == "big":
        et = "big"
    elif at == IR_FLOAT or bt == IR_FLOAT:
        unsup("divmod on float")
    a: int = gen_expr(m, f, env, args[0])
    a = coerce(m, f, a, at, et)
    b: int = gen_expr(m, f, env, args[1])
    b = coerce(m, f, b, bt, et)
    qv: int = 0
    mv: int = 0
    if et == "big":
        qv = e_call_rt(m, f, "pa_big_floordiv", "big", [a, b])
        mv = e_call_rt(m, f, "pa_big_mod", "big", [a, b])
    else:
        qv = fn_def(m, f, IR_INT, "bin.floordiv " + vs(a) + ", " + vs(b))
        mv = fn_def(m, f, IR_INT, "bin.mod " + vs(a) + ", " + vs(b))
    ty: str = "tuple[" + et + ", " + et + "]"
    v: int = e_tuple_new(m, f, [qv, mv], ty)
    rc_temp_push(m, f, v)
    return v


def divmod_ret_ty(m: IrMod, env: Env, n: Node) -> str:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 2:
        unsup("divmod argument count")
    at: str = expr_type(m, env, args[0])
    bt: str = expr_type(m, env, args[1])
    et: str = IR_INT
    if at == "big" or bt == "big":
        et = "big"
    elif at == IR_FLOAT or bt == IR_FLOAT:
        unsup("divmod on float")
    return "tuple[" + et + ", " + et + "]"


def minmax_args(m: IrMod, env: Env, n: Node) -> int:
    # 校验 min/max 形态：返回 1 = key=len 路径，0 = 普通路径；-1 = 不建模。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1:
        return -1
    keyn: Node = Node()
    has_key: int = 0
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab[0:8] == "keyword ":
            if lab != "keyword key:":
                return -1
            kv: list[Node] = n.groups[ig].kids
            if len(kv) != 1:
                return -1
            keyn = kv[0]
            has_key = 1
        ig += 1
    if has_key == 1:
        if len(args) != 1:
            return -1
        if keyn.kind != "LEAF" or keyn.head != "Name(len)":
            return -1
        return 1
    return 0


def minmax_ret_ty(m: IrMod, env: Env, n: Node) -> str:
    kind: int = minmax_args(m, env, n)
    if kind < 0:
        unsup("min/max form not modeled")
    args: list[Node] = maybe_grp(n, "args:")
    if kind == 1:
        ty: str = expr_type(m, env, args[0])
        e: str = seq_elem_ty_l(ty)
        if e == "unknown":
            unsup("min/max(key=) on unknown element domain")
        return e
    if len(args) == 1:
        ty = expr_type(m, env, args[0])
        e = seq_elem_ty_l(ty)
        if e == "unknown":
            unsup("min/max on unknown element domain")
        return e
    # 多实参：数值提升（任一 float → float；bool/int → int）；同质 str。
    acc: str = ""
    i: int = 0
    while i < len(args):
        at: str = expr_type(m, env, args[i])
        if at == IR_BOOL:
            at = IR_INT
        if at != IR_INT and at != IR_FLOAT and at != IR_STR:
            unsup("min/max argument type " + at)
        if acc == "":
            acc = at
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


def build_sort_keys_len(m: IrMod, f: IrFn, x: int, se: str) -> int:
    # stage0 build_sort_keys 的 key=len 分支（键表 list[int]）。
    z1: int = e_const_int(m, f, 0)
    z2: int = e_const_int(m, f, 0)
    keys: int = e_call_rt(m, f, "pa_list_new", "list[int]", [z1, z2])
    rc_temp_push(m, f, keys)
    idx: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, idx, e_const_int(m, f, 0))
    nv: int = e_len(m, f, x)
    cond: int = fn_new_block(f, "sortkey.cond")
    body: int = fn_new_block(f, "sortkey.body")
    end: int = fn_new_block(f, "sortkey.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    iv: int = e_load_slot(m, f, idx, IR_INT)
    more: int = e_cmp(m, f, "lt", iv, nv)
    e_branch(m, f, more, body, end)
    fn_switch(f, body)
    iv2: int = e_load_slot(m, f, idx, IR_INT)
    ev: int = e_index_get(m, f, x, iv2, se)
    ev2: int = coerce(m, f, ev, se, "unknown")
    kv: int = e_len(m, f, ev2)
    zero: int = e_const_int(m, f, 0)
    e_call_rt_void(m, f, "pa_list_append", [keys, kv, zero])
    iv3: int = e_load_slot(m, f, idx, IR_INT)
    one: int = e_const_int(m, f, 1)
    nv2: int = e_bin(m, f, "add", iv3, one)
    e_store_slot(m, f, idx, nv2)
    e_jump(m, f, cond)
    fn_switch(f, end)
    return keys


def minmax_cmp(m: IrMod, f: IrFn, is_min: int, ev: int, cur: int, ty: str) -> int:
    if ty == IR_INT or ty == IR_BOOL:
        if is_min == 1:
            return e_cmp(m, f, "lt", ev, cur)
        return e_cmp(m, f, "gt", ev, cur)
    if ty == IR_FLOAT:
        if is_min == 1:
            return e_cmp(m, f, "lt", ev, cur)
        return e_cmp(m, f, "gt", ev, cur)
    if ty == IR_STR:
        if is_min == 1:
            return e_cmp(m, f, "lt", ev, cur)
        return e_cmp(m, f, "gt", ev, cur)
    unsup("min/max compare on " + ty)
    return 0


def gen_minmax_key(m: IrMod, f: IrFn, env: Env, n: Node, is_min: int,
                   best: int, acc_ty: str) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    se: list[str] = [""]
    x: int = seq_as_list_lower(m, f, env, args[0], se)
    if se[0] == "unknown":
        unsup("min/max(key=) on unknown element domain")
    gi: int = gadd(m, "len", "unknown")
    e_load_global(m, f, gi, "unknown")
    keys: int = build_sort_keys_len(m, f, x, se[0])
    kindv: int = e_const_int(m, f, 0)
    descv: int = e_const_str(m, f, intern_str(m, ""))
    fv: int = 0
    if is_min == 0:
        fv = 1
    flagv: int = e_const_int(m, f, fv)
    v: int = e_call_rt(m, f, "pa_minmax_by_keys", acc_ty, [x, keys, kindv, descv, flagv])
    rc_temp_push_borrowed(m, f, v)
    return v


def gen_minmax_single(m: IrMod, f: IrFn, env: Env, n: Node, is_min: int,
                      best: int, acc_ty: str) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    seq_ty: str = expr_type(m, env, args[0])
    elem_ty: str = seq_elem_ty_l(seq_ty)
    se: list[str] = [""]
    seq: int = seq_as_list_lower(m, f, env, args[0], se)
    conv_ty: str = "list[" + se[0] + "]"
    # str/bytes/dict/range 物化后按 list 走；list/tuple 保持原类型。
    if ty_is_list_ty(seq_ty) == 1 or ty_is_tuple_ty(seq_ty) == 1:
        conv_ty = seq_ty
    if conv_ty[0:5] != "list[":
        unsup("min/max iterable " + conv_ty)
    seq_slot: int = fn_slot_new(f, conv_ty)
    store_gen_slot(m, f, seq_slot, seq, conv_ty)
    nv: int = e_len(m, f, seq)
    n_slot: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, n_slot, nv)
    empty: int = fn_new_block(f, "minmax.empty")
    nonempty: int = fn_new_block(f, "minmax.nonempty")
    done: int = fn_new_block(f, "minmax.done")
    zero: int = e_const_int(m, f, 0)
    is_empty: int = e_cmp(m, f, "eq", nv, zero)
    e_branch(m, f, is_empty, empty, nonempty)
    fn_switch(f, empty)
    ev1: int = e_const_str(m, f, intern_str(m, "ValueError"))
    msg: str = "min() iterable argument is empty"
    if is_min == 0:
        msg = "max() iterable argument is empty"
    ev2: int = e_const_str(m, f, intern_str(m, msg))
    e_call_rt_void(m, f, "pa_raise", [ev1, ev2])
    e_end_unreachable(m, f)
    fn_switch(f, nonempty)
    z2: int = e_const_int(m, f, 0)
    sv1: int = e_load_slot(m, f, seq_slot, conv_ty)
    first0: int = e_index_get(m, f, sv1, z2, elem_ty)
    first: int = coerce(m, f, first0, elem_ty, acc_ty)
    store_gen_slot(m, f, best, first, acc_ty)
    idx_slot: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, idx_slot, e_const_int(m, f, 1))
    cond: int = fn_new_block(f, "minmax.cond")
    body: int = fn_new_block(f, "minmax.body")
    choose: int = fn_new_block(f, "minmax.choose")
    nxt: int = fn_new_block(f, "minmax.next")
    end: int = fn_new_block(f, "minmax.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    cv: int = e_load_slot(m, f, idx_slot, IR_INT)
    cv2: int = e_load_slot(m, f, n_slot, IR_INT)
    cc: int = e_cmp(m, f, "lt", cv, cv2)
    e_branch(m, f, cc, body, end)
    fn_switch(f, body)
    iv: int = e_load_slot(m, f, idx_slot, IR_INT)
    sv2: int = e_load_slot(m, f, seq_slot, conv_ty)
    ev: int = e_index_get(m, f, sv2, iv, elem_ty)
    evc: int = coerce(m, f, ev, elem_ty, acc_ty)
    cur: int = e_load_slot(m, f, best, acc_ty)
    take: int = minmax_cmp(m, f, is_min, evc, cur, acc_ty)
    e_branch(m, f, take, choose, nxt)
    fn_switch(f, choose)
    store_gen_slot(m, f, best, evc, acc_ty)
    e_jump(m, f, nxt)
    fn_switch(f, nxt)
    iv2: int = e_load_slot(m, f, idx_slot, IR_INT)
    one: int = e_const_int(m, f, 1)
    nv2: int = e_bin(m, f, "add", iv2, one)
    e_store_slot(m, f, idx_slot, nv2)
    e_jump(m, f, cond)
    fn_switch(f, end)
    e_jump(m, f, done)
    fn_switch(f, done)
    return e_load_slot(m, f, best, acc_ty)


def gen_minmax_call(m: IrMod, f: IrFn, env: Env, n: Node, is_min: int) -> int:
    acc_ty: str = minmax_ret_ty(m, env, n)
    best: int = fn_slot_new(f, acc_ty)
    kind: int = minmax_args(m, env, n)
    if kind < 0:
        unsup("min/max form not modeled")
    args: list[Node] = maybe_grp(n, "args:")
    if kind == 1:
        return gen_minmax_key(m, f, env, n, is_min, best, acc_ty)
    if len(args) == 1:
        return gen_minmax_single(m, f, env, n, is_min, best, acc_ty)
    v0: int = gen_expr(m, f, env, args[0])
    t0: str = expr_type(m, env, args[0])
    v0 = coerce(m, f, v0, t0, acc_ty)
    store_gen_slot(m, f, best, v0, acc_ty)
    i: int = 1
    while i < len(args):
        vi: int = gen_expr(m, f, env, args[i])
        ti: str = expr_type(m, env, args[i])
        vi = coerce(m, f, vi, ti, acc_ty)
        cur: int = e_load_slot(m, f, best, acc_ty)
        take: int = minmax_cmp(m, f, is_min, vi, cur, acc_ty)
        choose: int = fn_new_block(f, "minmax.choose")
        nxt: int = fn_new_block(f, "minmax.next")
        e_branch(m, f, take, choose, nxt)
        fn_switch(f, choose)
        store_gen_slot(m, f, best, vi, acc_ty)
        e_jump(m, f, nxt)
        fn_switch(f, nxt)
        i += 1
    return e_load_slot(m, f, best, acc_ty)


def gen_type_attr_call(m: IrMod, f: IrFn, env: Env, n: Node, tname: str,
                       attr: str) -> int:
    # stage0 lower/call.cpp：类型名上的 from_bytes/fromhex（未绑定方法白名单）。
    args: list[Node] = maybe_grp(n, "args:")
    if tname == "int" and attr == "from_bytes":
        if len(args) < 1 or len(args) > 2:
            unsup("int.from_bytes argument count")
        bv: int = gen_expr(m, f, env, args[0])
        little: int = e_const_int(m, f, 0)
        if len(args) == 2:
            on: Node = args[1]
            order: str = ""
            if on.kind == "LEAF" and on.head[0:9] == "Constant(":
                inner: str = const_inner(on.head)
                if len(inner) > 1 and (inner[0] == chr(34) or inner[0] == chr(39)):
                    order = decode_str_inner(inner[1:len(inner) - 1])
            elif on.kind == "LEAF" and on.head[0:5] == "Name(":
                order = head_args(on.head)
            if order != "big" and order != "little":
                unsup("int.from_bytes byteorder")
            if order == "little":
                little = e_const_int(m, f, 1)
            else:
                little = e_const_int(m, f, 0)
        return e_call_rt(m, f, "pa_int_from_bytes", IR_INT, [bv, little])
    if tname == "float" and attr == "fromhex":
        if len(args) != 1:
            unsup("float.fromhex argument count")
        sv: int = gen_expr(m, f, env, args[0])
        return e_call_rt(m, f, "pa_float_fromhex", IR_FLOAT, [sv])
    if tname == "bytes" and attr == "fromhex":
        if len(args) != 1:
            unsup("bytes.fromhex argument count")
        sv2: int = gen_expr(m, f, env, args[0])
        return e_call_rt(m, f, "pa_bytes_fromhex", "bytes", [sv2])
    unsup("unbound method '" + tname + "." + attr + "()'")
    return 0


def type_attr_call_ty(m: IrMod, env: Env, fn0: Node, n: Node) -> str:
    # 类型名方法调用的静态结果类型；返回 "" = 不归此路径。
    base: Node = fn0.kids[0]
    if base.kind != "LEAF" or base.head[0:5] != "Name(":
        return ""
    tname: str = type_value_name(head_args(base.head))
    if tname == "":
        return ""
    attr: str = fn0.head[11:len(fn0.head) - 1]
    if tname == "int" and attr == "from_bytes":
        return IR_INT
    if tname == "float" and attr == "fromhex":
        return IR_FLOAT
    if tname == "bytes" and attr == "fromhex":
        return "bytes"
    unsup("unbound method '" + tname + "." + attr + "()'")
    return ""


def zip_arg_elem_ty(m: IrMod, env: Env, arg: Node) -> str:
    if arg.kind == "SEQ" and arg.head == "List" and len(arg.kids) == 0:
        return "unknown"
    return seq_elem_ty_l(expr_type(m, env, arg))


def builtin_misc_ty(m: IrMod, env: Env, n: Node, cnm: str) -> str:
    irt: str = instance_call_ret_ty(m, env, cnm)
    if irt != "":
        return irt
    if cnm == "isinstance":
        if isinstance_args(m, env, n) < 0:
            unsup("isinstance on non-static type domain")
        return IR_BOOL
    if cnm == "type":
        args: list[Node] = maybe_grp(n, "args:")
        if len(args) != 1:
            unsup("type argument count")
        if ty_tag_name(expr_type(m, env, args[0])) == "":
            unsup("type() of unmodeled type domain")
        return "type"
    if cnm == "zip":
        args: list[Node] = maybe_grp(n, "args:")
        if len(args) == 1 and args[0].kind == "BIN" and args[0].head == "Starred":
            return "list[unknown]"
        if len(args) != 2:
            unsup("zip argument count")
        e1: str = zip_arg_elem_ty(m, env, args[0])
        e2: str = zip_arg_elem_ty(m, env, args[1])
        return "list[tuple[" + e1 + ", " + e2 + "]]"
    if cnm == "min" or cnm == "max":
        return minmax_ret_ty(m, env, n)
    if cnm == "divmod":
        return divmod_ret_ty(m, env, n)
    # R60 B13 余项：bool()/hex()/oct()/bin()（stage0 builtin_text.cpp）。
    if cnm == "bool":
        argsb: list[Node] = maybe_grp(n, "args:")
        if len(argsb) > 1:
            unsup("bool argument count")
        return IR_BOOL
    if cnm == "hex" or cnm == "oct" or cnm == "bin":
        argsh: list[Node] = maybe_grp(n, "args:")
        if len(argsh) != 1:
            unsup(cnm + " argument count")
        return IR_STR
    if cnm == "enumerate":
        return enumerate_ret_ty(m, env, n)
    unsup("call to unknown function " + cnm)
    return ""


def gen_builtin_misc(m: IrMod, f: IrFn, env: Env, n: Node, cnm: str) -> int:
    if cnm == "isinstance":
        return gen_isinstance_call(m, f, env, n)
    if cnm == "type":
        return gen_type_call(m, f, env, n)
    if cnm == "zip":
        return gen_zip_call(m, f, env, n)
    if cnm == "min":
        return gen_minmax_call(m, f, env, n, 1)
    if cnm == "max":
        return gen_minmax_call(m, f, env, n, 0)
    if cnm == "divmod":
        return gen_divmod_call(m, f, env, n)
    if cnm == "bool":
        return gen_builtin_bool(m, f, env, n)
    if cnm == "hex":
        return gen_hex_oct_bin(m, f, env, n, 16)
    if cnm == "oct":
        return gen_hex_oct_bin(m, f, env, n, 8)
    if cnm == "bin":
        return gen_hex_oct_bin(m, f, env, n, 2)
    if cnm == "enumerate":
        return gen_enumerate_call(m, f, env, n)
    unsup("call to unknown function " + cnm)
    return 0


# ── R58 B13：实例调用 __call__ / 元组解包赋值 / 隐式全局扫描 ──────────────
def gen_instance_call_lower(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                            ci: Cls) -> int:
    # stage0 lower_call：静态类型是类实例的调用走 __call__ vcall
    # （先求值接收者，再按形参 coerce 求值实参；堆返回 push_temp）。
    if call_has_keywords(n) == 1:
        unsup("__call__ keyword argument")
    mi: int = cls_lk_find(ci, "__call__")
    if mi < 0:
        unsup("'" + ci.name + "' object is not callable")
    want: list[str] = ci.lk_ptys[mi]
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != len(want) - 1:
        unsup("__call__ argument count mismatch: " + ci.name)
    recv: int = gen_expr(m, f, env, fn0)
    argv: list[int] = [recv]
    i: int = 0
    while i < len(args):
        aw: str = want[i + 1]
        expw: str = m.expect
        m.expect = aw
        av: int = -1
        if aw == "big":
            av = gen_big_value(m, f, env, args[i])
        else:
            av = gen_expr(m, f, env, args[i])
        m.expect = expw
        aty: str = expr_type(m, env, args[i])
        if aty != aw:
            if not (aty == IR_BOOL and aw == IR_INT):
                unsup("__call__ argument type mismatch: " + ci.name)
        argv.append(av)
        i += 1
    rty: str = ci.lk_rets[mi]
    slot: int = ci.lk_slots[mi]
    res: int = e_vcall(m, f, slot, rty, argv)
    if is_heap(rty) == 1:
        rc_temp_push(m, f, res)
    return res


def instance_call_ret_ty(m: IrMod, env: Env, cnm: str) -> str:
    # 名字绑定到类实例（__call__）时的静态结果类型；返回 "" = 不归此路径。
    ty0: str = ""
    vi: int = env.find(cnm)
    if vi >= 0:
        ty0 = env.tys[vi]
    else:
        gi: int = gfind(m, cnm)
        if gi >= 0:
            ty0 = m.globals_t[gi]
    if ty0 == "":
        return ""
    ci: int = cls_find(ty0)
    if ci < 0:
        return ""
    mi: int = cls_lk_find(CLASSES[ci], "__call__")
    if mi < 0:
        unsup("'" + ty0 + "' object is not callable")
    return CLASSES[ci].lk_rets[mi]


def indirect_call_ty(m: IrMod, env: Env, n: Node, fn0: Node) -> str:
    # 非名字被调者（下标取出的类实例）的静态结果类型。
    if fn0.kind == "BIN" and fn0.head == "Subscript":
        cty: str = expr_type(m, env, fn0)
        ci: int = cls_find(cty)
        if ci >= 0:
            mi: int = cls_lk_find(CLASSES[ci], "__call__")
            if mi < 0:
                unsup("'" + cty + "' object is not callable")
            return CLASSES[ci].lk_rets[mi]
    unsup("indirect call")
    return ""


def gen_tuple_unpack(m: IrMod, f: IrFn, env: Env, tg: Node, v: int, vty: str) -> None:
    # 元组/列表解包赋值（stage0 expr_assign_target 的 Tuple 目标）：逐元素
    # const.int(i) + index.get 后递归赋值（求值序 = 目标从左到右）。
    ttys: list[str] = tuple_elem_tys(vty)
    if len(ttys) != len(tg.kids):
        unsup("tuple unpack arity mismatch")
    i: int = 0
    while i < len(tg.kids):
        iv: int = e_const_int(m, f, i)
        ev: int = e_index_get(m, f, v, iv, ttys[i])
        gen_assign_to(m, f, env, tg.kids[i], ev, ttys[i])
        i += 1


def scan_add_target(tg: Node, out: list[str]) -> None:
    # stage0 hoist_globals 的目标扫描（含元组解包递归）。
    if tg.kind == "SEQ" and tg.head == "Tuple":
        i: int = 0
        while i < len(tg.kids):
            scan_add_target(tg.kids[i], out)
            i += 1
        return
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        return
    nm: str = head_args(tg.head)
    i = 0
    while i < len(out):
        if out[i] == nm:
            return
        i += 1
    out.append(nm)


def infer_tuple_targets(m: IrMod, env: Env, tg: Node, ty: str) -> None:
    # 函数内元组解包目标的类型推断（stage0 typecheck 逐元素定型）。
    ttys: list[str] = tuple_elem_tys(ty)
    if len(ttys) != len(tg.kids):
        unsup("tuple unpack arity mismatch")
    k: int = 0
    while k < len(tg.kids):
        ck: Node = tg.kids[k]
        if ck.kind != "LEAF" or ck.head[0:5] != "Name(":
            unsup("non-name assignment target")
        nm: str = head_args(ck.head)
        if env.find(nm) < 0:
            env.set(nm, ttys[k])
        else:
            env.set(nm, infer_join(env.get(nm), ttys[k]))
        k += 1


def hoist_add_target2(tg: Node, out: list[str]) -> None:
    # lower_call.hoist_add_target 的实现（含元组解包递归；属性/下标目标不绑定名字）。
    if tg.kind == "SEQ" and tg.head == "Tuple":
        i0: int = 0
        while i0 < len(tg.kids):
            hoist_add_target2(tg.kids[i0], out)
            i0 += 1
        return
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        if tg.kind != "BIN" or (tg.head[0:11] != "Attribute(." and tg.head != "Subscript"):
            unsup("destructuring / non-name assignment target")
        return
    nm: str = head_args(tg.head)
    i: int = 0
    while i < len(out):
        if out[i] == nm:
            return
        i += 1
    out.append(nm)


def instance_call_type(m: IrMod, env: Env, f: IrFn, fn0: Node) -> str:
    # 被调者为类实例时的静态类名；"" = 不归 __call__ 路径。
    if fn0.kind == "LEAF" and fn0.head[0:5] == "Name(":
        nm_ic: str = head_args(fn0.head)
        if (fn_slot_find(f, nm_ic) >= 0 or gfind(m, nm_ic) >= 0) and cls_find(nm_ic) < 0:
            bty_ic: str = expr_type(m, env, fn0)
            if cls_find(bty_ic) >= 0:
                return bty_ic
        return ""
    if fn0.kind == "BIN" and fn0.head == "Subscript":
        # R60 cov-class：类泛型下标 `C[int](...)` 是构造，不是实例 __call__。
        if len(fn0.kids) == 2 and fn0.kids[0].kind == "LEAF" and fn0.kids[0].head[0:5] == "Name(":
            if cls_find(head_args(fn0.kids[0].head)) >= 0:
                return ""
        bty_i2: str = expr_type(m, env, fn0)
        if cls_find(bty_i2) >= 0:
            return bty_i2
    return ""


def type_attr_target(fn0: Node) -> str:
    # 类型名方法调用的接收者类型名（int/float/bytes）；"" = 不归此路径。
    tb0: Node = fn0.kids[0]
    if tb0.kind == "LEAF" and tb0.head[0:5] == "Name(":
        return type_value_name(head_args(tb0.head))
    return ""


# ── R60 B13：bool()/hex()/oct()/bin() 内建调用（stage0 builtin_text.cpp）────
def gen_to_bool(m: IrMod, f: IrFn, v: int, from_ty: str) -> int:
    # stage0 convert_to(v, from, bool)：
    #   bool → 恒等；big → pa_big_truth；complex → pa_complex_truth；
    #   unknown → pa_truth_unknown；其余（int/float/str/bytes/list/dict/
    #   tuple/set/None/range）→ 一条 convert（asm 侧 emit_truth 分派）。
    if from_ty == IR_BOOL:
        return v
    if from_ty == "big":
        return e_call_rt(m, f, "pa_big_truth", IR_BOOL, [v])
    if from_ty == "complex":
        return e_call_rt(m, f, "pa_complex_truth", IR_BOOL, [v])
    if from_ty == "unknown":
        return e_call_rt(m, f, "pa_truth_unknown", IR_BOOL, [v])
    if ty_is_cls(from_ty) == 1 or pymodcls_is_ty(from_ty) == 1 or natcls_is_ty(from_ty) == 1:
        unsup("bool() of class instance")
    return fn_def(m, f, IR_BOOL, "convert " + vs(v))


def gen_builtin_bool(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 1:
        unsup("bool argument count")
    if len(args) == 0:
        return e_const_int_ty(m, f, 0, IR_BOOL)
    at: str = expr_type(m, env, args[0])
    av: int = gen_expr(m, f, env, args[0])
    return gen_to_bool(m, f, av, at)


def gen_hex_oct_bin(m: IrMod, f: IrFn, env: Env, n: Node, base: int) -> int:
    # stage0 builtin_text.cpp hex/bin/oct：
    #   big → pa_big_to_base(big, base)；u64 → pa_uint_to_base(v, base)（无 convert）；
    #   其余数值先 coerce 到 int（float 发 convert）→ pa_int_to_base(v, base)；
    #   结果 str 是新堆值，push_temp 口径 = borrowed。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("hex/oct/bin argument count")
    at: str = expr_type(m, env, args[0])
    av: int = gen_expr(m, f, env, args[0])
    fn: str = ""
    if at == "big":
        fn = "pa_big_to_base"
    elif at == "u64":
        fn = "pa_uint_to_base"
    elif at == IR_INT or at == IR_BOOL:
        fn = "pa_int_to_base"
    elif at == IR_FLOAT:
        # stage0：先 coerce（float→int 一条 convert）再发 const base
        # （IR 指令序 expr → convert → const.int base → call）。
        av = explicit_convert(m, f, av, at, IR_INT)
        fn = "pa_int_to_base"
    else:
        unsup("hex/oct/bin of " + at)
    bv: int = e_const_int(m, f, base)
    rv: int = e_call_rt(m, f, fn, IR_STR, [av, bv])
    rc_temp_push_borrowed(m, f, rv)
    return rv


# ── R60 B13：enumerate()（表达式形态 + for 头部直取特化）────────────────────
def enum_expr_elem_ty(sty: str) -> str:
    # stage0 typecheck 的 enumerate 结果元素类型（list[tuple[int, E]] 的 E）：
    # str→str、list[T]→T、dict[K,V]→K、bytes/range→int、set[T]→T；
    # 定长 tuple 只在**同构**时取元素类型，异构退化成 unknown（join 失败）；
    # 其余（含未知）→ unknown。与 stage0 实测 IR 逐条对齐（c_enum3/4/6）。
    if sty == IR_STR:
        return IR_STR
    if sty == "bytes":
        return IR_INT
    if ty_is_list_ty(sty) == 1:
        return list_inner_ty(sty)
    if ty_is_dict_ty(sty) == 1:
        return dict_key_ty(sty)
    if ty_is_range_ty(sty) == 1:
        return IR_INT
    if sty[0:4] == "set[" and sty[len(sty) - 1] == "]":
        return sty[4:len(sty) - 1]
    if ty_is_tuple_ty(sty) == 1:
        ets: list[str] = tuple_elem_tys(sty)
        if len(ets) == 0:
            return "unknown"
        i: int = 1
        while i < len(ets):
            if ets[i] != ets[0]:
                return "unknown"
            i += 1
        return ets[0]
    return "unknown"


def enum_for_elem_ty(sty: str) -> str:
    # stage0 lower_for_enumerate 的 ety（快路径 index.get 的静态类型）：
    # str→str、其余取 sub[0]（list/dict/set 的元素/键类型；定长 tuple 的
    # 首个元素类型；range 不在 countable 集内）。sub 空的种类 → unknown。
    if sty == IR_STR:
        return IR_STR
    if ty_is_list_ty(sty) == 1:
        return list_inner_ty(sty)
    if ty_is_dict_ty(sty) == 1:
        return dict_key_ty(sty)
    if sty[0:4] == "set[" and sty[len(sty) - 1] == "]":
        return sty[4:len(sty) - 1]
    if ty_is_tuple_ty(sty) == 1:
        ets: list[str] = tuple_elem_tys(sty)
        if len(ets) > 0:
            return ets[0]
    return "unknown"


def countable_ty(sty: str) -> int:
    # stage0 is_countable：按下标直取的元素容器（list/tuple/str/dict/set）。
    if ty_is_list_ty(sty) == 1:
        return 1
    if ty_is_tuple_ty(sty) == 1:
        return 1
    if sty == IR_STR:
        return 1
    if ty_is_dict_ty(sty) == 1:
        return 1
    if sty[0:4] == "set[" and sty[len(sty) - 1] == "]":
        return 1
    return 0


def builtin_name_free(m: IrMod, f: IrFn, nm: str) -> int:
    # stage0 is_builtin：名字没有被用户函数/局部槽/全局绑定遮蔽。
    if fn_find(m, nm) > 0:
        return 0
    if fn_slot_find(f, nm) >= 0:
        return 0
    if gfind(m, nm) >= 0:
        return 0
    return 1


def enumerate_ret_ty(m: IrMod, env: Env, n: Node) -> str:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 2:
        unsup("enumerate argument count")
    if len(args) == 2:
        st: str = expr_type(m, env, args[1])
        if st != IR_INT and st != IR_BOOL:
            unsup("enumerate start type " + st)
    ety: str = "unknown"
    if not (args[0].kind == "SEQ" and args[0].head == "List" and len(args[0].kids) == 0):
        ety = enum_expr_elem_ty(expr_type(m, env, args[0]))
    return "list[tuple[int, " + ety + "]]"


def gen_enumerate_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 builtin_seq enumerate：
    #   const_int(0)（1 参时是死 vreg，2 参时被 start 覆盖）→ [start 求值 +
    #   coerce] → seq_as_list(实参) → pa_enumerate_list[_start](seq[, start])。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 2:
        unsup("enumerate argument count")
    estart: int = e_const_int(m, f, 0)
    if len(args) == 2:
        at2: str = expr_type(m, env, args[1])
        if at2 != IR_INT and at2 != IR_BOOL:
            unsup("enumerate start type " + at2)
        sv: int = gen_expr(m, f, env, args[1])
        estart = coerce(m, f, sv, at2, IR_INT)
    se: list[str] = [""]
    # 空 list 字面量作 enumerate 实参时 stage0 保持元素洞 list[unknown]
    # （typed literal；与 zip 的 zip_seq_lower 同口径）。
    x: int = 0
    if args[0].kind == "SEQ" and args[0].head == "List" and len(args[0].kids) == 0:
        ex0: str = m.expect
        m.expect = "list[unknown]"
        x = seq_as_list_lower(m, f, env, args[0], se)
        m.expect = ex0
    else:
        x = seq_as_list_lower(m, f, env, args[0], se)
    rty: str = "list[tuple[int, " + se[0] + "]]"
    if len(args) == 2:
        rv: int = e_call_rt(m, f, "pa_enumerate_list_start", rty, [x, estart])
    else:
        rv = e_call_rt(m, f, "pa_enumerate_list", rty, [x])
    rc_temp_push_borrowed(m, f, rv)
    return rv


def gen_for_enum(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node, iter_n: Node) -> None:
    # stage0 lower_for_enumerate 的直取快路径（不物化 [下标,值] 元组表）：
    #   seq = expr(arg) → n=len(seq) 落槽 → idx=0 落槽 → [str 双游标槽] →
    #   水位 mark → for.enum.cond/body/incr/end（body 里 i=idx、v=元素）。
    # 循环净 push 为 0 时整条 mark 脚手架删除（只留 vreg 空洞）。
    arg: Node = maybe_grp(iter_n, "args:")[0]
    sty: str = expr_type(m, env, arg)
    ety: str = enum_for_elem_ty(sty)
    # 快路径的 lower 元素类型（index.get 的静态类型）必须与 typecheck 窄化型
    # 一致：异构定长 tuple 源会让 stage0 先建 unknown 槽再被 store 升级成
    # int（slot_unknown 标记只存在于 stage0 进程内，IR 文本不携带）——pa 的
    # asm 帧记录无法复刻 → fail-closed（canonical 不接受，而非静默错产物）。
    if enum_expr_elem_ty(sty) != ety:
        unsup("for-enumerate over heterogeneous tuple source")
    m.cur_line = n.line
    seq: int = gen_expr(m, f, env, arg)
    nv: int = e_len(m, f, seq)
    n_slot: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, n_slot, nv)
    idx: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, idx, e_const_int(m, f, 0))
    cp: int = -1
    if sty == IR_STR:
        # stage0 new_str_cursor：两个 int 槽（码点游标/字节偏移），先发两条
        # dead slot.addr 再存 -1/0。
        cp = fn_slot_new(f, IR_INT)
        coff: int = fn_slot_new(f, IR_INT)
        e_slot_addr(m, f, cp)
        e_slot_addr(m, f, coff)
        e_store_slot(m, f, cp, e_const_int(m, f, -1))
        e_store_slot(m, f, coff, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "for.enum.cond")
    body: int = fn_new_block(f, "for.enum.body")
    incr: int = fn_new_block(f, "for.enum.incr")
    end: int = fn_new_block(f, "for.enum.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if len(og) > 0:
        orelse = fn_new_block(f, "for.enum.else")
    pushes_before_loop: int = f.rc_pushes
    loop_mark: list[int] = rc_mark_emit(m, f)
    e_jump(m, f, cond)
    fn_switch(f, cond)
    m.cur_line = n.line
    cv: int = e_load_slot(m, f, idx, IR_INT)
    limit: int = e_load_slot(m, f, n_slot, IR_INT)
    cc: int = e_cmp(m, f, "lt", cv, limit)
    e_branch(m, f, cc, body, orelse)
    fn_switch(f, body)
    rc_cleanup(m, f, loop_mark[0])
    iv: int = e_load_slot(m, f, idx, IR_INT)
    ev: int = 0
    if sty == IR_STR:
        curp: int = e_slot_addr(m, f, cp)
        ev = e_call_rt(m, f, "pa_str_char_at_cursor", IR_STR, [seq, iv, curp])
        rc_temp_push_borrowed(m, f, ev)
    else:
        ev = e_index_get(m, f, seq, iv, ety)
    # stage0 bind_iter_pair：元组目标逐元素 assign_to（先 i 后 v）。
    gen_assign_to(m, f, env, tg.kids[0], iv, IR_INT)
    gen_assign_to(m, f, env, tg.kids[1], ev, ety)
    # 流敏感窄化用 **typecheck** 的元素类型（快路径下可能与 lower 的
    # index.get 静态类型不同：异构 tuple 源 → typecheck 退 unknown，lower
    # 取 sub[0]；print/属性分派按 typecheck 口径走 pa_print_any）。
    ety_tc: str = enum_expr_elem_ty(sty)
    if tg.kids[0].kind == "LEAF" and tg.kids[0].head[0:5] == "Name(":
        env.set(head_args(tg.kids[0].head), IR_INT)
    if tg.kids[1].kind == "LEAF" and tg.kids[1].head[0:5] == "Name(":
        env.set(head_args(tg.kids[1].head), ety_tc)
    f.loops_end.append(end)
    f.loops_cont.append(incr)
    f.loops_ck.append(len(f.ck_kind))
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
    f.loops_ck.pop()
    if not fn_term(f):
        e_jump(m, f, incr)
    fn_switch(f, incr)
    rc_cleanup(m, f, loop_mark[0])
    iv2: int = e_load_slot(m, f, idx, IR_INT)
    one: int = e_const_int(m, f, 1)
    iv3: int = e_bin(m, f, "add", iv2, one)
    e_store_slot(m, f, idx, iv3)
    e_jump(m, f, cond)
    fn_switch(f, orelse)
    if len(og) > 0:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)
    rc_cleanup(m, f, loop_mark[0])
    if f.rc_pushes == pushes_before_loop:
        rc_mark_erase(f, loop_mark)


def gen_for_zip(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node, iter_n: Node) -> None:
    # stage0 lower_for_zip 的直取快路径（双游标，不建元组表）：
    #   a/b 求值 → na=len(a)、nb=len(b) → n=min(na,nb)（分支选择）→ idx=0
    #   → [str 各自游标槽] → 水位 mark → for.zip.cond/body/incr/end。
    args: list[Node] = maybe_grp(iter_n, "args:")
    aty: str = expr_type(m, env, args[0])
    bty: str = expr_type(m, env, args[1])
    ea: str = enum_for_elem_ty(aty)
    eb: str = enum_for_elem_ty(bty)
    if enum_expr_elem_ty(aty) != ea or enum_expr_elem_ty(bty) != eb:
        unsup("for-zip over heterogeneous tuple source")
    m.cur_line = n.line
    a: int = gen_expr(m, f, env, args[0])
    b: int = gen_expr(m, f, env, args[1])
    na: int = e_len(m, f, a)
    nb: int = e_len(m, f, b)
    n_slot: int = fn_slot_new(f, IR_INT)
    na_slot: int = fn_slot_new(f, IR_INT)
    nb_slot: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, na_slot, na)
    e_store_slot(m, f, nb_slot, nb)
    pick_a: int = fn_new_block(f, "for.zip.a")
    pick_b: int = fn_new_block(f, "for.zip.b")
    after: int = fn_new_block(f, "for.zip.min")
    lt: int = e_cmp(m, f, "lt", na, nb)
    e_branch(m, f, lt, pick_a, pick_b)
    fn_switch(f, pick_a)
    e_store_slot(m, f, n_slot, na)
    e_jump(m, f, after)
    fn_switch(f, pick_b)
    e_store_slot(m, f, n_slot, nb)
    e_jump(m, f, after)
    fn_switch(f, after)
    idx: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, idx, e_const_int(m, f, 0))
    acp: int = -1
    bcp: int = -1
    if aty == IR_STR:
        acp = fn_slot_new(f, IR_INT)
        aoff: int = fn_slot_new(f, IR_INT)
        e_slot_addr(m, f, acp)
        e_slot_addr(m, f, aoff)
        e_store_slot(m, f, acp, e_const_int(m, f, -1))
        e_store_slot(m, f, aoff, e_const_int(m, f, 0))
    if bty == IR_STR:
        bcp = fn_slot_new(f, IR_INT)
        boff: int = fn_slot_new(f, IR_INT)
        e_slot_addr(m, f, bcp)
        e_slot_addr(m, f, boff)
        e_store_slot(m, f, bcp, e_const_int(m, f, -1))
        e_store_slot(m, f, boff, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "for.zip.cond")
    body: int = fn_new_block(f, "for.zip.body")
    incr: int = fn_new_block(f, "for.zip.incr")
    end: int = fn_new_block(f, "for.zip.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if len(og) > 0:
        orelse = fn_new_block(f, "for.zip.else")
    pushes_before_loop: int = f.rc_pushes
    loop_mark: list[int] = rc_mark_emit(m, f)
    e_jump(m, f, cond)
    fn_switch(f, cond)
    m.cur_line = n.line
    cv: int = e_load_slot(m, f, idx, IR_INT)
    limit: int = e_load_slot(m, f, n_slot, IR_INT)
    cc: int = e_cmp(m, f, "lt", cv, limit)
    e_branch(m, f, cc, body, orelse)
    fn_switch(f, body)
    rc_cleanup(m, f, loop_mark[0])
    iv: int = e_load_slot(m, f, idx, IR_INT)
    eva: int = 0
    evb: int = 0
    if aty == IR_STR:
        acur: int = e_slot_addr(m, f, acp)
        eva = e_call_rt(m, f, "pa_str_char_at_cursor", IR_STR, [a, iv, acur])
        rc_temp_push_borrowed(m, f, eva)
    else:
        eva = e_index_get(m, f, a, iv, ea)
    if bty == IR_STR:
        bcur: int = e_slot_addr(m, f, bcp)
        evb = e_call_rt(m, f, "pa_str_char_at_cursor", IR_STR, [b, iv, bcur])
        rc_temp_push_borrowed(m, f, evb)
    else:
        evb = e_index_get(m, f, b, iv, eb)
    gen_assign_to(m, f, env, tg.kids[0], eva, ea)
    gen_assign_to(m, f, env, tg.kids[1], evb, eb)
    ea_tc: str = enum_expr_elem_ty(aty)
    eb_tc: str = enum_expr_elem_ty(bty)
    if tg.kids[0].kind == "LEAF" and tg.kids[0].head[0:5] == "Name(":
        env.set(head_args(tg.kids[0].head), ea_tc)
    if tg.kids[1].kind == "LEAF" and tg.kids[1].head[0:5] == "Name(":
        env.set(head_args(tg.kids[1].head), eb_tc)
    f.loops_end.append(end)
    f.loops_cont.append(incr)
    f.loops_ck.append(len(f.ck_kind))
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
    f.loops_ck.pop()
    if not fn_term(f):
        e_jump(m, f, incr)
    fn_switch(f, incr)
    rc_cleanup(m, f, loop_mark[0])
    iv2: int = e_load_slot(m, f, idx, IR_INT)
    one: int = e_const_int(m, f, 1)
    iv3: int = e_bin(m, f, "add", iv2, one)
    e_store_slot(m, f, idx, iv3)
    e_jump(m, f, cond)
    fn_switch(f, orelse)
    if len(og) > 0:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)
    rc_cleanup(m, f, loop_mark[0])
    if f.rc_pushes == pushes_before_loop:
        rc_mark_erase(f, loop_mark)


def try_for_pair_special(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node,
                         iter_n: Node) -> int:
    # for <2 名元组目标> in enumerate(...) / zip(...) 的分派：
    #   1 = 已按 stage0 快路径或「物化 + 通用循环」降级；0 = 不归此路径。
    if tg.kind != "SEQ" or tg.head != "Tuple" or len(tg.kids) != 2:
        return 0
    if iter_n.kind != "CALL":
        return 0
    fk: list[Node] = maybe_grp(iter_n, "func:")
    if len(fk) != 1 or fk[0].kind != "LEAF" or fk[0].head[0:5] != "Name(":
        return 0
    bnm: str = head_args(fk[0].head)
    if bnm != "enumerate" and bnm != "zip":
        return 0
    if call_has_keywords(iter_n) == 1:
        return 0
    if builtin_name_free(m, f, bnm) == 0:
        return 0
    args: list[Node] = maybe_grp(iter_n, "args:")
    if bnm == "enumerate":
        if len(args) == 2:
            st: str = expr_type(m, env, args[1])
            if st != IR_INT and st != IR_BOOL:
                return 0
        if len(args) == 1:
            sty: str = expr_type(m, env, args[0])
            if countable_ty(sty) == 1:
                if ty_is_dict_ty(sty) == 1 or sty[0:4] == "set[":
                    unsup("for-enumerate over dict/set (迭代守卫未建模)")
                gen_for_enum(m, f, env, n, tg, iter_n)
                return 1
        ity: str = expr_type(m, env, iter_n)
        if ty_is_list_ty(ity) == 1:
            # 2 参形态 stage0 走通用物化循环（tuple 目标解包）。
            gen_for_seq(m, f, env, n, tg, iter_n, 0)
            return 1
        return 0
    if len(args) == 2:
        aty: str = expr_type(m, env, args[0])
        bty: str = expr_type(m, env, args[1])
        if countable_ty(aty) == 1 and countable_ty(bty) == 1:
            if (ty_is_dict_ty(aty) == 1 or aty[0:4] == "set[" or
                    ty_is_dict_ty(bty) == 1 or bty[0:4] == "set["):
                unsup("for-zip over dict/set (迭代守卫未建模)")
            gen_for_zip(m, f, env, n, tg, iter_n)
            return 1
    ity2: str = expr_type(m, env, iter_n)
    if ty_is_list_ty(ity2) == 1:
        gen_for_seq(m, f, env, n, tg, iter_n, 0)
        return 1
    return 0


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
