# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_comp.py —— R66 B10：推导式（LC/SetComp/DictComp）表达式级降级段；
# 追加在 lower 组尾（依赖 lower_expr/lower_expr2/lower_op/lower_set/lower_raise 的助手）。
# 顺序契约：lower 组尾 → pc 组（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# selfhost/lower_comp.py —— 推导式表达式级降级（R66 B10，新增段，lower 组尾）。
#
# 目标：把 AST 里的 ListComp/SetComp/DictComp 直接降级成与 stage0 `ir -O0` 逐字节
# 相同的 IR（stage0 src/lower/comp.cpp 的同步最小分支逐句复刻），而不是靠 desugar
# 转成生成器表达式（生成器表达式走 gen 专用路径，canonical 需要先支持 gen 帧）。
#
# 子集（全部 fail-closed，绝不静默错值）：
#   * 迭代源：list/tuple/str/dict/set/range/unknown（unknown 物化成 list[unknown]）；
#   * 单层/多层 for、任意个 if 过滤器、名字 for 目标（tuple 目标暂 fail-closed）；
#   * 元素类型来自 expr_type（list/set/dict 容器类型）；coerce/所有权口径同 stage0。
#   * 不支持：async 推导式、生成器/用户类/枚举类当迭代源、生存器/协程函数内的推导式
#     （stage0 有 is_generator/挂起专用分支）——遇到一律 unsup。
#
# comp 作用域：stage0 用 comp_slots_ 栈把 for 目标名字绑到函数局部槽（不进 typecheck
# 的变量表）。本段用 COMP_SLOT_* 三层平行栈复刻；lower_expr 的名字读点先查这里。
COMP_SLOT_NAMES: list[list[str]] = []
COMP_SLOT_TYS: list[list[str]] = []
COMP_SLOT_VALS: list[list[int]] = []


def comp_scope_push() -> None:
    COMP_SLOT_NAMES.append([])
    COMP_SLOT_TYS.append([])
    COMP_SLOT_VALS.append([])


def comp_scope_pop() -> None:
    COMP_SLOT_NAMES.pop()
    COMP_SLOT_TYS.pop()
    COMP_SLOT_VALS.pop()


def comp_slot_find(nm: str) -> int:
    # stage0 comp_slot：从最内层 comp 作用域往外找 for 目标名字的槽号。
    i: int = len(COMP_SLOT_NAMES) - 1
    while i >= 0:
        j: int = len(COMP_SLOT_NAMES[i]) - 1
        while j >= 0:
            if COMP_SLOT_NAMES[i][j] == nm:
                return COMP_SLOT_VALS[i][j]
            j -= 1
        i -= 1
    return -1


def comp_slot_ty_find(nm: str) -> str:
    # comp 作用域里 for 目标名字的静态类型（expr_type 的 Name 分支用）。
    i: int = len(COMP_SLOT_NAMES) - 1
    while i >= 0:
        j: int = len(COMP_SLOT_NAMES[i]) - 1
        while j >= 0:
            if COMP_SLOT_NAMES[i][j] == nm:
                return COMP_SLOT_TYS[i][j]
            j -= 1
        i -= 1
    return ""


def comp_slot_bind(f: IrFn, nm: str, ty: str) -> int:
    s: int = fn_slot_new(f, ty)
    COMP_SLOT_NAMES[len(COMP_SLOT_NAMES) - 1].append(nm)
    COMP_SLOT_TYS[len(COMP_SLOT_TYS) - 1].append(ty)
    COMP_SLOT_VALS[len(COMP_SLOT_VALS) - 1].append(s)
    return s


def comp_slot_lookup(nm: str) -> int:
    # 只查最内层作用域（prebind 的类型占位在同层，外层名字不应被本层改写）。
    i: int = len(COMP_SLOT_NAMES) - 1
    j: int = len(COMP_SLOT_NAMES[i]) - 1
    while j >= 0:
        if COMP_SLOT_NAMES[i][j] == nm:
            return j
        j -= 1
    return -1


def comp_slot_bind_or_set(f: IrFn, nm: str, ty: str) -> int:
    # prebind 只写类型（槽号 -1 占位）；真正发射时再分配槽号并回填。
    i: int = len(COMP_SLOT_NAMES) - 1
    j: int = comp_slot_lookup(nm)
    if j >= 0:
        s: int = fn_slot_new(f, ty)
        COMP_SLOT_TYS[i][j] = ty
        COMP_SLOT_VALS[i][j] = s
        return s
    return comp_slot_bind(f, nm, ty)



def comp_nkids(n: Node, label: str) -> list[Node]:
    return maybe_grp(n, label)


def comp_first(n: Node, label: str) -> Node:
    ks: list[Node] = maybe_grp(n, label)
    if len(ks) == 0:
        return empty_node()
    return ks[0]


def comp_gens_of(n: Node) -> list[Node]:
    # ListComp/DictComp：kids 全是 Comprehension；SetComp/GeneratorExp：kids[0] 是元素。
    if n.kind == "LC" or n.kind == "DCMP":
        return n.kids
    if n.kind == "SCGE":
        out: list[Node] = []
        i: int = 1
        while i < len(n.kids):
            out.append(n.kids[i])
            i += 1
        return out
    return []


def comp_elt_of(n: Node) -> Node:
    if n.kind == "LC":
        return comp_first(n, "elt:")
    if n.kind == "SCGE":
        if len(n.kids) > 0:
            return n.kids[0]
        return empty_node()
    return empty_node()


def comp_expr_ty(m: IrMod, env: Env, n: Node) -> str:
    # stage0 typecheck 的推导式静态类型：list[elt] / set[elt] / dict[key, val]。
    if n.kind == "LC":
        comp_type_scope_push(m, env, n)
        e: Node = comp_elt_of(n)
        if e.kind == "":
            comp_type_scope_pop()
            return "list[unknown]"
        t: str = "list[" + expr_type(m, env, e) + "]"
        comp_type_scope_pop()
        return t
    if n.kind == "SCGE":
        comp_type_scope_push(m, env, n)
        e2: Node = comp_elt_of(n)
        if e2.kind == "":
            comp_type_scope_pop()
            return "set[unknown]"
        t2: str = "set[" + expr_type(m, env, e2) + "]"
        comp_type_scope_pop()
        return t2
    if n.kind == "DCMP":
        comp_type_scope_push(m, env, n)
        kt: str = expr_type(m, env, comp_first(n, "key:"))
        vt: str = expr_type(m, env, comp_first(n, "value:"))
        t3: str = "dict[" + kt + ", " + vt + "]"
        comp_type_scope_pop()
        return t3
    unsup("expression kind " + n.kind)
    return ""


def comp_type_scope_push(m: IrMod, env: Env, n: Node) -> None:
    # 类型预绑：把每一层 for 目标名字按迭代源元素类型绑进作用域（槽号 -1 占位），
    # 让元素表达式里的 for 目标名字能算出静态类型；真正的槽号在发射时回填。
    comp_scope_push()
    comp_prebind_current(m, env, comp_gens_of(n))


def comp_prebind_current(m: IrMod, env: Env, gens: list[Node]) -> None:
    g: int = 0
    while g < len(gens):
        it: Node = comp_first(gens[g], "iter:")
        sty: str = expr_type(m, env, it)
        ety: str = comp_iter_elem_ty(sty)
        if gens[g].head == "Comprehension async":
            ety = aiter_info(sty)[1]
        tg: Node = comp_first(gens[g], "target:")
        if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
            COMP_SLOT_NAMES[len(COMP_SLOT_NAMES) - 1].append(head_args(tg.head))
            COMP_SLOT_TYS[len(COMP_SLOT_TYS) - 1].append(ety)
            COMP_SLOT_VALS[len(COMP_SLOT_VALS) - 1].append(-1)
        elif tg.kind == "SEQ" and tg.head == "Tuple":
            fields: list[str] = comp_target_parts(tg, ety)
            ti: int = 0
            while ti < len(fields):
                COMP_SLOT_NAMES[len(COMP_SLOT_NAMES) - 1].append(head_args(tg.kids[ti].head))
                COMP_SLOT_TYS[len(COMP_SLOT_TYS) - 1].append(fields[ti])
                COMP_SLOT_VALS[len(COMP_SLOT_VALS) - 1].append(-1)
                ti += 1
        g += 1


def comp_type_scope_pop() -> None:
    comp_scope_pop()


def comp_has_call(n: Node) -> int:
    # stage0 side_effect_seq_ 的语法近似：调用（含 desugar 合成的 LABELED Call）
    # 会 ++side_effect_seq_，据此决定推导式条件里的 len 是否每轮重读。
    if n.kind == "":
        return 0
    if n.kind == "CALL":
        return 1
    if n.kind == "LABELED" and n.head == "Call":
        return 1
    i: int = 0
    while i < len(n.kids):
        if comp_has_call(n.kids[i]) == 1:
            return 1
        i += 1
    i = 0
    while i < len(n.groups):
        kids: list[Node] = n.groups[i].kids
        j: int = 0
        while j < len(kids):
            if comp_has_call(kids[j]) == 1:
                return 1
            j += 1
        i += 1
    return 0


def comp_level_side_effect(gens: list[Node], res: list[Node], gi: int) -> int:
    # stage0 comp.cpp 的 se_gen_start 口径：本层 se 起点在元素装载/目标写之后，
    # 因此本层 iter 的调用不算；元素表达式（含嵌套推导式整棵子树）、本层及更深层
    # 的 if、更深层的 iter 里的调用都算。
    i: int = 0
    while i < len(res):
        if comp_has_call(res[i]) == 1:
            return 1
        i += 1
    j: int = gi
    while j < len(gens):
        gn: Node = gens[j]
        a: int = 0
        while a < len(gn.groups):
            if gn.groups[a].label == "if:":
                b: int = 0
                while b < len(gn.groups[a].kids):
                    if comp_has_call(gn.groups[a].kids[b]) == 1:
                        return 1
                    b += 1
            a += 1
        j += 1
    j = gi + 1
    while j < len(gens):
        it: Node = comp_first(gens[j], "iter:")
        if it.kind != "" and comp_has_call(it) == 1:
            return 1
        j += 1
    return 0


def comp_iter_ok(sty: str) -> int:
    if ty_is_list_ty(sty) == 1 or ty_is_tuple_ty(sty) == 1 or ty_is_dict_ty(sty) == 1:
        return 1
    if ty_is_set_ty(sty) == 1 or ty_is_range_ty(sty) == 1 or sty == IR_STR:
        return 1
    return 0


def comp_iter_elem_ty(sty: str) -> str:
    # stage0 comp.cpp 的元素类型判定（list/tuple/str/dict/set/range）。
    if sty == IR_STR:
        return IR_STR
    # 0.952：用户类可迭代对象（__iter__ 返回生成器）物化成 list 后的元素域
    #（stage0 comp.cpp 的 user_iter_to_list_v 分支：elem_out = 生成器元素类型）。
    uct: str = user_iter_list_ty(sty)
    if uct != "":
        return list_inner_ty(uct)
    if ty_is_dict_ty(sty) == 1:
        kt: str = dict_key_ty(sty)
        return kt
    if ty_is_set_ty(sty) == 1:
        et: str = set_elem_ty(sty)
        if et == "":
            return "unknown"
        return et
    if ty_is_range_ty(sty) == 1:
        return IR_INT
    if ty_is_list_ty(sty) == 1:
        et2: str = list_inner_ty(sty)
        if et2 == "":
            return "unknown"
        return et2
    if ty_is_tuple_ty(sty) == 1:
        # 定长异构 tuple 退 unknown（stage0：元素 kind 不同 → unknown），
        # 变长 tuple[T, ...] 按 T。
        ets: list[str] = tuple_elem_tys(sty)
        n: int = len(ets)
        if n == 0:
            return "unknown"
        if n > 1 and ets[n - 1] == "...":
            return ets[0]
        homo: int = 1
        i: int = 1
        while i < n:
            if ets[i] != ets[0]:
                homo = 0
            i += 1
        if homo == 1:
            return ets[0]
        return "unknown"
    return "unknown"


def comp_patch_len(m: IrMod, f: IrFn, cond: int, cmp_pos: int, seq: int) -> None:
    # stage0 patch_cond_reload_len 的列表形态：cond 里插 `%ln = len %seq` 并替换
    # cmp 的右操作数（vreg 在循环体之后分配，编号沿用当前水位）。
    insts: list[Rec] = f.blocks[cond].insts
    if cmp_pos < 0 or cmp_pos >= len(insts):
        return
    ln_now: int = fn_alloc(f)
    r_ln: Rec = Rec()
    r_ln.op = "len"
    r_ln.text = vs(ln_now) + " = len " + vs(seq)
    r_ln.dst = ln_now
    r_ln.typ = IR_INT
    r_ln.line = 0
    insts.insert(cmp_pos, r_ln)
    cc: Rec = insts[cmp_pos + 1]
    old: str = cc.text
    pos: int = old.rfind(", ")
    if pos < 0:
        return
    cc.text = old[0:pos + 2] + vs(ln_now)


def comp_emit_result(m: IrMod, f: IrFn, env: Env, ckind: int, rty: str,
                     elem_ty: str, val_ty: str, acc: int,
                     elt_n: Node, key_n: Node, val_n: Node) -> None:
    if ckind == 2:
        # dict 推导式：key/value 各自求值 → coerce → move_fresh/retain → DictSet。
        kty: str = expr_type(m, env, key_n)
        k: int = gen_expr(m, f, env, key_n)
        k = coerce(m, f, k, kty, elem_ty)
        if take_owned_fresh(m, f, k, elem_ty, kty) == 0:
            retain_elem_kind(m, f, k, own_kind_of(elem_ty), kty)
        vty: str = expr_type(m, env, val_n)
        v: int = gen_expr(m, f, env, val_n)
        v = coerce(m, f, v, vty, val_ty)
        if take_owned_fresh(m, f, v, val_ty, vty) == 0:
            retain_elem_kind(m, f, v, own_kind_of(val_ty), vty)
        e_call_rt_void(m, f, "pa_dict_set", [acc, k, v])
        return
    ety: str = expr_type(m, env, elt_n)
    v2: int = gen_expr(m, f, env, elt_n)
    v2 = coerce(m, f, v2, ety, elem_ty)
    if ckind == 1:
        # set 推导式：元素 retain 后 DictSet(acc, elem, const 0)。
        if take_owned_fresh(m, f, v2, elem_ty, ety) == 0:
            retain_elem_kind(m, f, v2, own_kind_of(elem_ty), ety)
        z: int = e_const_int(m, f, 0)
        e_call_rt_void(m, f, "pa_dict_set", [acc, v2, z])
        return
    # list 推导式：store_list_elem（容器种类记账）+ ListAppend(acc, v, heap_arg)。
    owned: int = take_owned_fresh(m, f, v2, elem_ty, ety)
    store_list_elem_pa(m, f, acc, rty, v2, ety, owned)
    e_call_rt_void(m, f, "pa_list_append",
                   [acc, v2, e_const_int(m, f, heap_arg_of(elem_ty))])


def comp_target_parts(tg: Node, et: str) -> list[str]:
    if tg.kind != "SEQ" or tg.head != "Tuple" or ty_is_tuple_ty(et) == 0:
        unsup("comprehension requires a fixed tuple target")
    parts: list[str] = tuple_elem_tys(et)
    if len(parts) == 0 or len(parts) != len(tg.kids) or parts[len(parts) - 1] == "...":
        unsup("comprehension tuple arity")
    for item in tg.kids:
        if item.kind != "LEAF" or item.head[0:5] != "Name(":
            unsup("nested comprehension target")
    return parts


def comp_bind_item(m: IrMod, f: IrFn, g: Node, ev: int, ety: str) -> None:
    tg: Node = comp_first(g, "target:")
    if tg.kind == "LEAF" and tg.head[0:5] == "Name(":
        nm: str = head_args(tg.head)
        cs: int = comp_slot_bind_or_set(f, nm, ety)
        comp_store_target(m, f, cs, ev, ety)
    elif tg.kind == "SEQ" and tg.head == "Tuple":
        parts: list[str] = comp_target_parts(tg, ety)
        i: int = 0
        while i < len(parts):
            item: int = e_index_get(m, f, ev, e_const_int(m, f, i), parts[i])
            ci: int = comp_slot_bind_or_set(f, head_args(tg.kids[i].head), parts[i])
            comp_store_target(m, f, ci, item, parts[i])
            i += 1
    else:
        unsup("non-name for target in a comprehension")


def comp_filter(m: IrMod, f: IrFn, env: Env, g: Node, incr: int) -> None:
    gi2: int = 0
    while gi2 < len(g.groups):
        if g.groups[gi2].label == "if:":
            kn: int = 0
            while kn < len(g.groups[gi2].kids):
                cn: Node = g.groups[gi2].kids[kn]
                ct: str = expr_type(m, env, cn)
                c2: int = gen_expr(m, f, env, cn)
                c2 = truth_val(m, f, env, c2, ct)
                okb2: int = fn_new_block(f, "comp.if")
                e_branch(m, f, c2, okb2, incr)
                fn_switch(f, okb2)
                kn += 1
        gi2 += 1


def comp_resume_level(m: IrMod, f: IrFn, env: Env, gens: list[Node], gi: int,
                      ckind: int, rty: str, elem_ty: str, val_ty: str, out: int,
                      elt_n: Node, key_n: Node, val_n: Node) -> None:
    # 挂起会清临时栈。累积容器和外层同步迭代源由帧槽持有，不跨 await 借用。
    if gi == len(gens):
        comp_emit_result(m, f, env, ckind, rty, elem_ty, val_ty, e_load_slot(m, f, out, rty),
                         elt_n, key_n, val_n)
        return
    g: Node = gens[gi]
    if g.head == "Comprehension async":
        blocks: list[int] = async_for_enter(m, f, env, g, 1)
        comp_filter(m, f, env, g, blocks[0])
        comp_resume_level(m, f, env, gens, gi + 1, ckind, rty, elem_ty, val_ty, out,
                          elt_n, key_n, val_n)
        async_for_finish(m, f, env, g, blocks)
        return
    it: Node = comp_first(g, "iter:")
    ty: str = expr_type(m, env, it)
    if ty_is_list_ty(ty) == 0 and ty_is_range_ty(ty) == 0:
        unsup("synchronous iterable in async comprehension: " + ty)
    et: str = comp_iter_elem_ty(ty)
    src: int = fn_slot_new(f, ty)
    store_gen_slot(m, f, src, gen_expr(m, f, env, it), ty)
    idx: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, idx, e_const_int(m, f, 0))
    cond: int = fn_new_block(f, "acomp.cond")
    body: int = fn_new_block(f, "acomp.body")
    incr: int = fn_new_block(f, "acomp.incr")
    end: int = fn_new_block(f, "acomp.end")
    e_jump(m, f, cond)
    fn_switch(f, cond)
    seq: int = e_load_slot(m, f, src, ty)
    pos: int = e_load_slot(m, f, idx, IR_INT)
    count: int = -1
    if ty_is_range_ty(ty) == 1:
        count = e_call_rt(m, f, "pa_range_len", IR_INT, [seq])
    else:
        count = e_len(m, f, seq)
    e_branch(m, f, e_cmp(m, f, "lt", pos, count), body, end)
    fn_switch(f, body)
    item: int = -1
    if ty_is_range_ty(ty) == 1:
        item = e_call_rt(m, f, "pa_range_get", et, [seq, pos])
    else:
        item = e_index_get(m, f, seq, pos, et)
    comp_bind_item(m, f, g, item, et)
    comp_filter(m, f, env, g, incr)
    comp_resume_level(m, f, env, gens, gi + 1, ckind, rty, elem_ty, val_ty, out,
                      elt_n, key_n, val_n)
    if not fn_term(f):
        e_jump(m, f, incr)
    fn_switch(f, incr)
    cur: int = e_load_slot(m, f, idx, IR_INT)
    e_store_slot(m, f, idx, e_bin(m, f, "add", cur, e_const_int(m, f, 1)))
    e_jump(m, f, cond)
    fn_switch(f, end)


def comp_gen_level(m: IrMod, f: IrFn, env: Env, gens: list[Node], gi: int,
                   ckind: int, rty: str, elem_ty: str, val_ty: str, acc: int,
                   elt_n: Node, key_n: Node, val_n: Node) -> None:
    # 递归降级第 gi 层 for（stage0 comp.cpp 的 gen(gi)）。
    if gi >= len(gens):
        comp_emit_result(m, f, env, ckind, rty, elem_ty, val_ty, acc,
                         elt_n, key_n, val_n)
        return
    g: Node = gens[gi]
    if g.head != "Comprehension":
        unsup("async comprehension")
    it_n: Node = comp_first(g, "iter:")
    sty: str = expr_type(m, env, it_n)
    seq: int = gen_expr(m, f, env, it_n)
    if is_heap(sty) == 1 and fresh_take(f, seq) == 0:
        # stage0：迭代源是借用（变量/属性读）时补一份引用交给临时栈，
        # 循环期间持有；新分配的值已在临时栈上。
        rc_inc(m, f, seq)
        e_call_rt_void(m, f, "pa_rc_temp", [seq])
        f.rc_pushes += 1
    if sty == "bytes":
        seq = e_call_rt(m, f, "pa_bytes_to_list", "list[int]", [seq])
        rc_temp_push(m, f, seq)
        sty = "list[int]"
    if sty == "unknown" or sty == "":
        # stage0：unknown 迭代源运行期按种类物化成 list[unknown]。
        xs: int = e_call_rt(m, f, "pa_any_iter_list", "list[unknown]", [seq])
        rc_temp_push_borrowed(m, f, xs)
        seq = xs
        sty = "list[unknown]"
    eci_c: int = enum_cls_of_ty(sty)
    if eci_c >= 0:
        # R88：枚举类对象在推导式里迭代（stage0 comp.cpp 的 enum 类对象分支）：
        # 物化成员表后按 list 迭代。
        seq = enum_member_list(m, f, CLASSES[eci_c])
        sty = "list[" + CLASSES[eci_c].name + "]"
    # 0.952：用户类可迭代对象（__iter__ 返回生成器）先物化成 list
    # （stage0 comp.cpp 的 user_iter_to_list_v 分支；与内置构造函数
    # list/sorted/sum/... 走同一个 helper，口径一致）。
    if ty_is_cls(sty) == 1 or pymodcls_is_ty(sty) == 1:
        uct: str = user_iter_list_ty(sty)
        if uct != "":
            uq: int = user_iter_to_list_v(m, f, seq, sty)
            seq = uq
            sty = uct
    if comp_iter_ok(sty) == 0:
        unsup("cannot iterate over '" + sty + "' in a comprehension")
    ety: str = comp_iter_elem_ty(sty)
    nv: int = e_len(m, f, seq)
    is_range: int = 0
    if ty_is_range_ty(sty) == 1:
        nv = e_call_rt(m, f, "pa_range_len", IR_INT, [seq])
        is_range = 1
    is_dict_seq: int = 0
    is_set_seq: int = 0
    if ty_is_dict_ty(sty) == 1:
        is_dict_seq = 1
    if ty_is_set_ty(sty) == 1:
        is_set_seq = 1
    idx: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, idx, e_const_int(m, f, 0))
    is_str: int = 0
    cp: int = -1
    if sty == IR_STR:
        # stage0 new_str_cursor：码点游标 + 字节偏移两个 int 临时槽（先取地址）。
        is_str = 1
        cp = fn_slot_new(f, IR_INT)
        coff: int = fn_slot_new(f, IR_INT)
        e_slot_addr(m, f, cp)
        e_slot_addr(m, f, coff)
        e_store_slot(m, f, cp, e_const_int(m, f, -1))
        e_store_slot(m, f, coff, e_const_int(m, f, 0))
    ver: int = -1
    if is_dict_seq == 1:
        ver = fn_slot_new(f, IR_INT)
        dv: int = e_call_rt(m, f, "pa_dict_version", IR_INT, [seq])
        e_store_slot(m, f, ver, dv)
    cond: int = fn_new_block(f, "comp.cond")
    body: int = fn_new_block(f, "comp.body")
    incr: int = fn_new_block(f, "comp.incr")
    end: int = fn_new_block(f, "comp.end")
    mark: list[int] = rc_mark_emit(m, f)
    pushes_before: int = f.rc_pushes
    e_jump(m, f, cond)
    fn_switch(f, cond)
    if is_dict_seq == 1 or is_set_seq == 1:
        # 迭代中容器大小变化 → 运行期 RuntimeError（可被 except 捕获）。
        cur_len: int = e_len(m, f, seq)
        ne: int = e_cmp(m, f, "ne", cur_len, nv)
        changed: int = fn_new_block(f, "comp.iter.changed")
        okb: int = fn_new_block(f, "comp.iter.ok")
        e_branch(m, f, ne, changed, okb)
        fn_switch(f, changed)
        if is_dict_seq == 1:
            e_raise_runtime(m, f, "dictionary changed size during iteration")
        else:
            e_raise_runtime(m, f, "Set changed size during iteration")
        e_end_unreachable(m, f)
        fn_switch(f, okb)
        if is_dict_seq == 1:
            curv: int = e_call_rt(m, f, "pa_dict_version", IR_INT, [seq])
            oldv: int = e_load_slot(m, f, ver, IR_INT)
            ve: int = e_cmp(m, f, "ne", curv, oldv)
            kch: int = fn_new_block(f, "comp.iter.keys")
            kok: int = fn_new_block(f, "comp.iter.keys_ok")
            e_branch(m, f, ve, kch, kok)
            fn_switch(f, kch)
            e_raise_runtime(m, f, "dictionary keys changed during iteration")
            e_end_unreachable(m, f)
            fn_switch(f, kok)
    cv: int = e_load_slot(m, f, idx, IR_INT)
    cc: int = e_cmp(m, f, "lt", cv, nv)
    cmp_pos: int = len(f.blocks[cond].insts) - 1
    e_branch(m, f, cc, body, end)
    fn_switch(f, body)
    rc_cleanup(m, f, mark[0])
    iv: int = e_load_slot(m, f, idx, IR_INT)
    ev: int = -1
    if is_range == 1:
        ev = e_call_rt(m, f, "pa_range_get", ety, [seq, iv])
    elif is_dict_seq == 1 or is_set_seq == 1:
        ev = e_call_rt(m, f, "pa_dict_key_at", ety, [seq, iv])
    elif is_str == 1:
        curp: int = e_slot_addr(m, f, cp)
        ev = e_call_rt(m, f, "pa_str_char_at_cursor", IR_STR, [seq, iv, curp])
        rc_temp_push_borrowed(m, f, ev)
    else:
        ev = e_index_get(m, f, seq, iv, ety)
    comp_bind_item(m, f, g, ev, ety)
    comp_filter(m, f, env, g, incr)
    comp_gen_level(m, f, env, gens, gi + 1, ckind, rty, elem_ty, val_ty, acc,
                   elt_n, key_n, val_n)
    # 循环体有调用副作用、且迭代源是 list 时：条件里的 len 每轮重读
    #（stage0 comp.cpp 的 patch_cond_reload_len 同口径）。
    res: list[Node] = []
    if ckind == 2:
        res.append(key_n)
        res.append(val_n)
    else:
        res.append(elt_n)
    if ty_is_list_ty(sty) == 1 and comp_level_side_effect(gens, res, gi) == 1:
        comp_patch_len(m, f, cond, cmp_pos, seq)
    if not fn_term(f):
        e_jump(m, f, incr)
    fn_switch(f, incr)
    rc_cleanup(m, f, mark[0])
    cv2: int = e_load_slot(m, f, idx, IR_INT)
    one: int = e_const_int(m, f, 1)
    cv3: int = e_bin(m, f, "add", cv2, one)
    e_store_slot(m, f, idx, cv3)
    e_jump(m, f, cond)
    fn_switch(f, end)
    rc_cleanup(m, f, mark[0])
    if f.rc_pushes == pushes_before:
        rc_mark_erase(f, mark)


def gen_comp(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # 推导式表达式降级入口（gen_expr 的 LC/SCGE(SetComp)/DCMP 分派）。
    # 显式 await 暂不支持；只按 async for 的协议挂起。
    if async_subtree_has_await(n, 0) == 1:
        unsup("nested suspension inside a comprehension")
    suspended: int = 0
    gens: list[Node] = comp_gens_of(n)
    i0: int = 0
    while i0 < len(gens):
        if gens[i0].head == "Comprehension async":
            suspended = 1
        i0 += 1
    ckind: int = 0
    if n.kind == "SCGE":
        if n.head != "SetComp":
            unsup("generator expression lowering (desugar did not rewrite)")
        ckind = 1
    elif n.kind == "DCMP":
        ckind = 2
    rty: str = comp_expr_ty(m, env, n)
    elem_ty: str = "unknown"
    val_ty: str = "unknown"
    elt_n: Node = empty_node()
    key_n: Node = empty_node()
    val_n: Node = empty_node()
    acc: int = -1
    if ckind == 2:
        elem_ty = dict_key_ty(rty)
        val_ty = dict_val_ty(rty)
        if elem_ty == "":
            elem_ty = "unknown"
        if val_ty == "":
            val_ty = "unknown"
        key_n = comp_first(n, "key:")
        val_n = comp_first(n, "value:")
        kk: int = e_const_int(m, f, set_hash_key_kind(elem_ty))
        ko: int = e_const_int(m, f, own_kind_of(elem_ty))
        vo: int = e_const_int(m, f, own_kind_of(val_ty))
        hs: int = e_const_int(m, f, -1)
        es: int = e_const_int(m, f, -1)
        acc = e_call_rt(m, f, "pa_dict_new", rty, [kk, ko, vo, hs, es])
        rc_temp_push_borrowed(m, f, acc)
    elif ckind == 1:
        elt_n = comp_elt_of(n)
        elem_ty = set_elem_ty(rty)
        if elem_ty == "":
            elem_ty = expr_type(m, env, elt_n)
        acc = e_call_rt(m, f, "pa_dict_new", rty, set_ctor_args(m, f, elem_ty))
        rc_temp_push_borrowed(m, f, acc)
    else:
        elt_n = comp_elt_of(n)
        elem_ty = list_elem_ty_of(rty)
        if elem_ty == "":
            elem_ty = expr_type(m, env, elt_n)
        acc = e_list_new(m, f, [], rty)
        rc_temp_push(m, f, acc)
    if len(gens) == 0:
        unsup("comprehension without generators")
    comp_scope_push()
    comp_prebind_current(m, env, gens)
    if suspended == 1:
        out: int = fn_slot_new(f, rty)
        store_gen_slot(m, f, out, acc, rty)
        comp_resume_level(m, f, env, gens, 0, ckind, rty, elem_ty, val_ty, out,
                          elt_n, key_n, val_n)
        # 槽保留一份直至帧清理；本次表达式借用槽中的累积结果。
        acc = e_load_slot(m, f, out, rty)
    else:
        comp_gen_level(m, f, env, gens, 0, ckind, rty, elem_ty, val_ty, acc,
                       elt_n, key_n, val_n)
    comp_scope_pop()
    return acc


def comp_store_target(m: IrMod, f: IrFn, slot: int, ev: int, ety: str) -> None:
    # stage0 store_slot 的 comp 目标槽形态（impl_slots.cpp）：堆槽 retain 后覆盖旧值
    # 并释放旧值；unknown 槽走注册表口径；标量槽裸存。
    if is_heap(ety) == 1:
        rc_inc(m, f, ev)
        old: int = e_load_slot(m, f, slot, ety)
        e_store_slot(m, f, slot, ev)
        rc_dec(m, f, old)
        f.slot_owned[slot] = 1
        return
    if ety == "unknown" or ety == "":
        rc_inc_unknown(m, f, ev)
        oldu: int = e_load_slot(m, f, slot, "unknown")
        e_store_slot(m, f, slot, ev)
        rc_dec_unknown(m, f, oldu)
        f.slot_owned[slot] = 1
        f.slot_unknown[slot] = 1
        return
    e_store_slot(m, f, slot, ev)


# ── R66 B10：列表字面量里的 * 展开（stage0 lower_list_like 的 has_star 分支）──
def star_elem_ty(m: IrMod, env: Env, n: Node) -> str:
    # `[*x, ...]` 里 *x 对元素类型 join 的贡献：list[T] -> T；tuple 同构/变长 -> T，
    # 异构 -> unknown；unknown -> unknown。
    if len(n.kids) == 0:
        return "unknown"
    vt: str = expr_type(m, env, n.kids[0])
    if ty_is_list_ty(vt) == 1:
        it: str = list_inner_ty(vt)
        if it == "":
            return "unknown"
        return it
    if ty_is_tuple_ty(vt) == 1:
        ets: list[str] = tuple_elem_tys(vt)
        if len(ets) == 0:
            return "unknown"
        if len(ets) > 1 and ets[len(ets) - 1] == "...":
            return ets[0]
        homo: int = 1
        i: int = 1
        while i < len(ets):
            if ets[i] != ets[0]:
                homo = 0
            i += 1
        if homo == 1:
            return ets[0]
        return "unknown"
    if vt == "unknown":
        return "unknown"
    unsup("'*' unpacking expects a list, got '" + vt + "'")
    return ""


def gen_star_list_lit(m: IrMod, f: IrFn, env: Env, n: Node, ty: str) -> int:
    # stage0 expr_container.cpp lower_list_like 的 has_star 分支逐句复刻：
    # pa_list_new(cap, ek) 后逐段 append/extend（元素所有权类别同普通字面量）。
    ek: int = seq_list_kind(ty)
    if ek == 3:
        ek = 2
    cap: int = e_const_int(m, f, len(n.kids))
    kc: int = e_const_int(m, f, ek)
    acc: int = e_call_rt(m, f, "pa_list_new", ty, [cap, kc])
    if m.legacy_canonical == 0:
        rc_temp_push(m, f, acc)
    inner: str = list_inner_ty(ty)
    i: int = 0
    while i < len(n.kids):
        kid: Node = n.kids[i]
        if kid.kind == "BIN" and kid.head == "Starred":
            vnode: Node = kid.kids[0]
            vt: str = expr_type(m, env, vnode)
            if (ty_is_list_ty(vt) == 0 and ty_is_tuple_ty(vt) == 0 and
                    vt != "unknown"):
                unsup("'*' unpacking expects a list, got '" + vt + "'")
            seg: int = gen_expr(m, f, env, vnode)
            if inner == "unknown" and sk_seq_elem_ty(vt) == IR_FLOAT and m.legacy_canonical == 0:
                append_boxed_floats(m, f, acc, seg)
            else:
                e_call_rt_void(m, f, "pa_list_extend", [acc, seg])
            i += 1
            continue
        kty: str = expr_type(m, env, kid)
        v: int = gen_expr(m, f, env, kid)
        if inner != "":
            v = coerce(m, f, v, kty, inner)
        retain_elem_kind(m, f, v, ek, kty)
        kb: int = e_const_int(m, f, ek)
        e_call_rt_void(m, f, "pa_list_append", [acc, v, kb])
        i += 1
    return acc


def desugar_call_ok(n: Node) -> int:
    # R66：desugar 合成的 Call 只有生成器表达式（__pyadamas$gen_N）可以进 lower；
    # R86：装饰器应用（`f = deco(f)`）单独识别（见 decorator_apply_name），
    # 只放行 desugar_class.unknown_decorators 合成的精确形态，不无条件放行。
    ks: list[Node] = maybe_grp(n, "func:")
    if len(ks) != 1:
        return 0
    f: Node = ks[0]
    # R89：函数装饰器重绑定 `f = d(f)` 的**通用**形态（d 是属性装饰器
    # `@m.outer` 或带参工厂 `@make_adder(100)` 的合成调用）：脱糖产物是
    # LABELED/Call，唯一位置实参是 Name(被装饰函数)。parser 的用户调用是
    # CALL 节点，不会走到这里；其余脱糖合成调用的 func 是内建名，也不满足
    # 「实参恰为单个 Name」的形态。必须放在 Name 形状检查之前（func 可以是
    # Attribute / 嵌套 Call）。
    if n.kind == "LABELED" and n.head == "Call":
        ags2: list[Node] = maybe_grp(n, "args:")
        if (len(ags2) == 1 and ags2[0].kind == "LEAF" and
                ags2[0].head[0:5] == "Name("):
            return 1
    if f.kind != "LEAF" or f.head[0:5] != "Name(":
        return 0
        # 生成器表达式合成函数 + desugar 内建的 list/set/dict/range 合成调用：
        # 后者只在生成器表达式/含 lambda 推导式脱糖里出现（gen 面未建模，会在
        # 生成器降级处 fail-closed），不构成静默错误代码风险。
    if f.head[0:20] == "Name(__pyadamas$gen_":
        return 1
    if (f.head == "Name(range)" or f.head == "Name(list)" or
            f.head == "Name(set)" or f.head == "Name(dict)"):
        return 1
    if decorator_apply_name(n) != "":
        return 1
    return 0


def hash_key_kind_of(t: str) -> int:
    # stage0 impl_rc.h hash_key_kind：静态 big 键 → 9；needs_dynamic_big
    #（本模块语法上提到 big）下的 unknown 键 → 9 —— 运行期按值哈希 +
    # pa_big_eq 的 raw-or-big 分派；其余按 key_kind（0 int/bool、1 str、
    # 2 float、3 其它）。R69 qdebt：401 的 dict/set unknown 键。
    if t == "big":
        return 9
    if PROG_FLAGS[0] == 1 and t == "unknown":
        return 9
    return key_kind_of(t)


def ann_mentions_big(n: Node) -> int:
    # stage0 syntax/func.cpp annotation_mentions_big：只跟类型位置 ——
    # Name(big)；下标/列表元素/BinOp(|) 两侧由通用 kids 递归覆盖。
    #（字符串前向注解的子解析未建模：少置位只会让该文件的 IR 停在旧形态，
    # 不会产生误直调/误哈希。）
    if n.kind == "LEAF":
        if n.head == "Name(big)":
            return 1
        return 0
    i: int = 0
    while i < len(n.kids):
        if ann_mentions_big(n.kids[i]) == 1:
            return 1
        i += 1
    return 0


def dynbig_scan(n: Node) -> None:
    # stage0 Parser::mentions_big 的三处语法特征（parse 期置位）：
    #   1) 超出 u64 的整数字面量（脱糖后是 Constant(big <dec>)）；
    #   2) cast_big(...) 调用；
    #   3) 注解里提到 big（AnnAssign annotation / 形参注解 / 返回注解）。
    # Program::needs_dynamic_big = 任一模块提到 big；canonical 只编单模块，
    # 因此本模块的语法特征就是整程序的标志（R69 qdebt：401 的键 kind 9）。
    if PROG_FLAGS[0] == 1:
        return
    h: str = n.head
    if n.kind == "LEAF":
        if h[0:9] == "Constant(" and h[9:13] == "big ":
            PROG_FLAGS[0] = 1
        return
    if n.kind == "LABELED" and h == "AnnAssign":
        g: list[Node] = maybe_grp(n, "annotation:")
        if len(g) > 0 and ann_mentions_big(g[0]) == 1:
            PROG_FLAGS[0] = 1
            return
    if n.kind == "FUNCDEF":
        i: int = 0
        while i < len(n.pannot):
            if n.pannot[i].kind != "" and ann_mentions_big(n.pannot[i]) == 1:
                PROG_FLAGS[0] = 1
                return
            i += 1
        rg: list[Node] = maybe_grp(n, "returns:")
        if len(rg) > 0 and ann_mentions_big(rg[0]) == 1:
            PROG_FLAGS[0] = 1
            return
    if n.kind == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head == "Name(cast_big)":
            PROG_FLAGS[0] = 1
            return
    i: int = 0
    while i < len(n.kids):
        dynbig_scan(n.kids[i])
        if PROG_FLAGS[0] == 1:
            return
        i += 1
    i = 0
    while i < len(n.groups):
        gk: list[Node] = n.groups[i].kids
        j: int = 0
        while j < len(gk):
            dynbig_scan(gk[j])
            if PROG_FLAGS[0] == 1:
                return
            j += 1
        i += 1


def dynbig_scan_stmts(body: list[Node]) -> None:
    # 模块语句列表入口（lower_module_ir 前的 lg_setup 调用）。
    i: int = 0
    while i < len(body):
        dynbig_scan(body[i])
        if PROG_FLAGS[0] == 1:
            return
        i += 1


def dict_vty(f: IrFn, v: int) -> str:
    # vreg 的静态类型文本（stage0 vreg_ty 口径；越界按空串 = 未定）。
    if v < 0 or v >= len(f.vtypes):
        return ""
    return f.vtypes[v]


def retain_dict_elem(m: IrMod, f: IrFn, v: int, elem_ty: str) -> None:
    # stage0 impl_rc.h retain_elem(v, own_kind(elem_ty)) 的逐分支口径：
    # kind 0 直返；按 vreg 静态类型分派 —— 堆源 rc_inc、unknown 源注册表
    # retain（pa_rc_inc_unknown）、标量/float 源无动作（401 dict 未知键）。
    kind: int = own_kind_of(elem_ty)
    if kind == 0:
        return
    vt: str = dict_vty(f, v)
    if is_heap(vt) == 1:
        rc_inc(m, f, v)
        return
    if vt == "unknown" or vt == "":
        rc_inc_unknown(m, f, v)

# ── R69 qdebt devirt：stage0 opt/devirt.cpp 的 devirt_module 移植 ────────────
# stage0 lower_module 在 lowering 完成后**无条件**跑 devirt_module（与优化等级
# 无关，-O0 也跑）：经全局/槽函数变量 + mov 别名链的间接 call 在「全局整模块
# 只写一次且值可解析成 func.addr、从未取地址、被调函数 ABI 与实参/返回类型
# 逐项一致」时改写成 call.direct。canonical 路径此前没移植该遍，导致
# 329_type_tags_repr / dynamic_print_values 等例的 IR 停在 `call %g(...)`。
# 本移植只做 Global / FuncAddr 两条证明路径（slot 路径需要 CFG 支配分析，
# 未移植 = 少直调，方向安全：under-trigger 不会误直调）。
def devirt_num(text: str, pos: int) -> int:
    # 从 pos 起解析十进制数字串；空串返回 -1。
    i: int = pos
    d: int = 0
    n: int = 0
    while i < len(text):
        c: str = text[i]
        if c < "0" or c > "9":
            break
        d = d * 10 + (ord(c) - 48)
        n += 1
        i += 1
    if n == 0:
        return -1
    return d


def devirt_after(text: str, prefix: str) -> int:
    # "<prefix><十进制>" 的数值（prefix 首次出现处）。
    p: int = text.find(prefix)
    if p < 0:
        return -1
    return devirt_num(text, p + len(prefix))


def devirt_last_vreg(text: str) -> int:
    # 文本里最后一个 %<n>（mov "mov %a"；store.global "store.global g0, %v"）。
    p: int = text.rfind("%")
    if p < 0:
        return -1
    return devirt_num(text, p + 1)


def devirt_call_callee(text: str) -> int:
    # "call %<n>(...)" 的被调值 vreg（call.direct/call.rt 不匹配）。
    p: int = text.find("call %")
    if p < 0:
        return -1
    return devirt_num(text, p + 6)


def devirt_call_args(text: str, lp: int) -> list[int]:
    # 调用实参 vreg 列表（lp = 实参左括号下标）。
    out: list[int] = []
    i: int = lp + 1
    while i < len(text):
        c: str = text[i]
        if c == "%":
            v: int = devirt_num(text, i + 1)
            if v < 0:
                return out
            out.append(v)
            i += 1
            while i < len(text) and text[i] >= "0" and text[i] <= "9":
                i += 1
            continue
        if c == ")":
            return out
        i += 1
    return out


def devirt_defs(f: IrFn) -> tuple[list[Rec], list[int]]:
    # 每函数定义表：flat = 有 dst 的指令（按块/序展开），didx = vreg -> flat 下标
    #（stage0 FuncFacts::defs 的「最后一次定义生效」口径）。
    flat: list[Rec] = []
    didx: list[int] = []
    i: int = 0
    while i < f.nv:
        didx.append(-1)
        i += 1
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[Rec] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            r: Rec = insts[ii]
            if r.dst >= 0 and r.dst < len(didx):
                didx[r.dst] = len(flat)
                flat.append(r)
            ii += 1
        bi += 1
    return (flat, didx)


def devirt_resolve(f: IrFn, flat: list[Rec], didx: list[int],
                   gf: list[list[int]], m: IrMod, v: int, allow_global: int) -> int:
    # 把 vreg 解析成已知函数下标（stage0 resolve_value：FuncAddr / Mov 别名链 /
    # LoadGlobal 冻结全局；深度上限 8、失败 -1）。
    depth: int = 0
    while v >= 0 and depth <= 8:
        if v >= len(didx):
            return -1
        di: int = didx[v]
        if di < 0:
            return -1
        r: Rec = flat[di]
        op: str = r.op
        if op == "func.addr":
            return devirt_after(r.text, "func.addr f")
        if op == "mov":
            v = devirt_last_vreg(r.text)
            depth += 1
            continue
        if op == "load.global":
            if allow_global == 0 or m.identity.entry == 0:
                return -1
            gi: int = devirt_after(r.text, "load.global g")
            if gi < 0 or gi >= len(gf):
                return -1
            if m.globals_t[gi][0:5] != "func(":
                return -1
            if extern_global_name(m.globals_n[gi]) == 1:
                return -1
            g: list[int] = gf[gi]
            if g[0] != 1 or g[1] != 1 or g[2] != 0 or g[3] < 0:
                return -1
            return g[3]
        return -1
    return -1


def devirt_globals(m: IrMod) -> list[list[int]]:
    # 全局写入事实（stage0 GlobalFact）：[stores, value_ok, addr_taken, fidx]。
    gf: list[list[int]] = []
    i: int = 0
    while i < len(m.globals_t):
        row: list[int] = [0, 1, 0, -1]
        gf.append(row)
        i += 1
    fi: int = 0
    while fi < len(m.funcs):
        f: IrFn = m.funcs[fi]
        (flat, didx) = devirt_defs(f)
        bi: int = 0
        while bi < len(f.blocks):
            insts: list[Rec] = f.blocks[bi].insts
            ii: int = 0
            while ii < len(insts):
                r: Rec = insts[ii]
                if r.op == "store.global":
                    gi: int = devirt_after(r.text, "store.global g")
                    if gi >= 0 and gi < len(gf):
                        row = gf[gi]
                        row[0] = row[0] + 1
                        v: int = devirt_last_vreg(r.text)
                        fidx: int = devirt_resolve(f, flat, didx, gf, m, v, 0)
                        if fidx < 0:
                            row[1] = 0
                        elif row[3] < 0:
                            row[3] = fidx
                        elif row[3] != fidx:
                            row[1] = 0
                elif r.op == "global.addr":
                    gi2: int = devirt_after(r.text, "global.addr g")
                    if gi2 >= 0 and gi2 < len(gf):
                        gf[gi2][2] = 1
                ii += 1
            bi += 1
        fi += 1
    return gf


def devirt_gen_callee(m: IrMod, cidx: int) -> int:
    # 生成器/协程的 resume 与创建包装双函数槽都跳过（stage0 callee.is_generator
    # 的保守口径；gen_meta 行 "gN|resume|..."）。
    i: int = 0
    while i < len(m.gen_meta):
        gparts: list[str] = m.gen_meta[i].split("|")
        if len(gparts) > 1:
            grf: int = int(gparts[1])
            if cidx == grf or cidx == grf + 1:
                return 1
        i += 1
    return 0


def devirt_callee_ok(m: IrMod, f: IrFn, r: Rec, cidx: int, args: list[int]) -> int:
    # stage0 callee_matches：入口/生成器/闭包环境/形参个数/实参逐项类型/结果类型。
    if cidx <= 0 or cidx >= len(m.funcs):
        return 0
    c: IrFn = m.funcs[cidx]
    if c.is_coro != 0 or c.gen_kind != 0:
        return 0
    if c.env_slot >= 0:
        return 0
    if devirt_gen_callee(m, cidx) == 1:
        return 0
    if len(args) != len(c.params):
        return 0
    i: int = 0
    while i < len(args):
        if i >= len(c.param_ty):
            return 0
        if dict_vty(f, args[i]) != c.param_ty[i]:
            return 0
        i += 1
    if r.dst >= 0 and dict_vty(f, r.dst) != c.ret:
        return 0
    return 1


def devirt_irmod(m: IrMod) -> None:
    # 模块级 devirt（stage0 devirt_module 的 Global/FuncAddr 子集）。
    gf: list[list[int]] = devirt_globals(m)
    fi: int = 0
    while fi < len(m.funcs):
        f: IrFn = m.funcs[fi]
        if len(f.blocks) > 0 and f.is_coro == 0 and f.gen_kind == 0:
            (flat, didx) = devirt_defs(f)
            bi: int = 0
            while bi < len(f.blocks):
                insts: list[Rec] = f.blocks[bi].insts
                ii: int = 0
                while ii < len(insts):
                    r: Rec = insts[ii]
                    if r.op == "call":
                        cv: int = devirt_call_callee(r.text)
                        if cv >= 0:
                            cidx: int = devirt_resolve(f, flat, didx, gf, m, cv, 1)
                            if cidx >= 0:
                                cp: int = r.text.find("call %")
                                lp: int = r.text.find("(", cp)
                                args: list[int] = []
                                if lp >= 0:
                                    args = devirt_call_args(r.text, lp)
                                if (devirt_callee_ok(m, f, r, cidx, args) == 1 and
                                        r.dst >= 0 and lp >= 0):
                                    r.op = "call.direct"
                                    r.text = ("%" + str(r.dst) + " = call.direct f" +
                                              str(cidx) + r.text[lp:len(r.text)])
                    ii += 1
                bi += 1
        fi += 1
