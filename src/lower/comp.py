# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_comp.py —— B10：推导式（LC/SetComp/DictComp）表达式级降级段；
# 追加在 lower 组尾（依赖 lower_expr/lower_expr2/lower_op/lower_set/lower_raise 的助手）。
# 顺序契约：lower 组尾 → pc 组（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# 列表、集合和字典推导式直接降级到嵌套循环，不合成生成器。
#
# 推导式逐层绑定目标名；元组解包要求已知固定长度。
#
# comp 作用域：用 comp_slots_ 栈把 for 目标名字绑到函数局部槽（不进 typecheck
# 的变量表）。语义分析与发射共享模块内的词法帧，失败时随模块一起丢弃。
def comp_scope_push(m: IrMod) -> None:
    m.semantic.scopes.append(BindingScope())


def comp_scope_pop(m: IrMod) -> None:
    m.semantic.scopes.pop()


def comp_slot_find(m: IrMod, nm: str) -> int:
    i: int = len(m.semantic.scopes) - 1
    while i >= 0:
        scope: BindingScope = m.semantic.scopes[i]
        pos: int = scope.find(nm)
        if pos >= 0:
            return scope.slots[pos]
        i -= 1
    return -1


def comp_slot_ty_find(m: IrMod, nm: str) -> str:
    i: int = len(m.semantic.scopes) - 1
    while i >= 0:
        scope: BindingScope = m.semantic.scopes[i]
        pos: int = scope.find(nm)
        if pos >= 0:
            return scope.types[pos]
        i -= 1
    return ""


def comp_slot_bind(m: IrMod, f: IrFn, nm: str, ty: str) -> int:
    s: int = fn_slot_new(f, ty)
    m.semantic.scopes[-1].bind(nm, ty, s)
    return s


def comp_slot_lookup(m: IrMod, nm: str) -> int:
    return m.semantic.scopes[-1].find(nm)


def comp_slot_bind_or_set(m: IrMod, f: IrFn, nm: str, ty: str) -> int:
    scope: BindingScope = m.semantic.scopes[-1]
    j: int = scope.find(nm)
    if j < 0:
        return comp_slot_bind(m, f, nm, ty)
    slot: int = fn_slot_new(f, ty)
    scope.types[j] = ty
    scope.slots[j] = slot
    return slot


def comp_nkids(n: Node, label: str) -> list[Node]:
    return maybe_grp(n, label)


def comp_first(n: Node, label: str) -> Node:
    ks: list[Node] = maybe_grp(n, label)
    if not ks:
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
    # typecheck 的推导式静态类型：list[elt] / set[elt] / dict[key, val]。
    if n.kind == "LC":
        comp_type_scope_push(m, env, n)
        e: Node = comp_elt_of(n)
        if e.kind == "":
            comp_type_scope_pop(m)
            return "list[unknown]"
        t: str = "list[" + expr_type(m, env, e) + "]"
        comp_type_scope_pop(m)
        return t
    if n.kind == "SCGE":
        comp_type_scope_push(m, env, n)
        e2: Node = comp_elt_of(n)
        if e2.kind == "":
            comp_type_scope_pop(m)
            return "set[unknown]"
        t2: str = "set[" + expr_type(m, env, e2) + "]"
        comp_type_scope_pop(m)
        return t2
    if n.kind == "DCMP":
        comp_type_scope_push(m, env, n)
        kt: str = expr_type(m, env, comp_first(n, "key:"))
        vt: str = expr_type(m, env, comp_first(n, "value:"))
        t3: str = "dict[" + kt + ", " + vt + "]"
        comp_type_scope_pop(m)
        return t3
    unsup("expression kind " + n.kind)
    return ""


def comp_type_scope_push(m: IrMod, env: Env, n: Node) -> None:
    # 类型预绑：把每一层 for 目标名字按迭代源元素类型绑进作用域（槽号 -1 占位），
    # 让元素表达式里的 for 目标名字能算出静态类型；真正的槽号在发射时回填。
    comp_scope_push(m)
    comp_prebind_current(m, env, comp_gens_of(n))


def comp_prebind_current(m: IrMod, env: Env, gens: list[Node]) -> None:
    g: int = 0
    while g < len(gens):
        it: Node = comp_first(gens[g], "iter:")
        sty: str = expr_type(m, env, it)
        ety: str = comp_iter_elem_ty(m.imports, sty)
        if gens[g].head == "Comprehension async":
            ety = aiter_info(m.imports, sty)[1]
        tg: Node = comp_first(gens[g], "target:")
        if is_name_expr(tg):
            m.semantic.scopes[-1].bind(head_args(tg.head), ety, -1)
        elif tg.kind == "SEQ" and tg.head == "Tuple":
            fields: list[str] = comp_target_parts(m.imports, tg, ety)
            ti: int = 0
            while ti < len(fields):
                m.semantic.scopes[-1].bind(head_args(tg.kids[ti].head), fields[ti], -1)
                ti += 1
        g += 1


def comp_type_scope_pop(m: IrMod) -> None:
    comp_scope_pop(m)


def comp_has_call(n: Node) -> bool:
    # side_effect_seq_ 的语法近似：调用（含 desugar 合成的 LABELED Call）
    # 会 ++side_effect_seq_，据此决定推导式条件里的 len 是否每轮重读。
    if n.kind == "":
        return False
    if n.kind == "CALL":
        return True
    if n.kind == "LABELED" and n.head == "Call":
        return True
    i: int = 0
    while i < len(n.kids):
        if comp_has_call(n.kids[i]):
            return True
        i += 1
    i = 0
    while i < len(n.groups):
        kids: list[Node] = n.groups[i].kids
        j: int = 0
        while j < len(kids):
            if comp_has_call(kids[j]):
                return True
            j += 1
        i += 1
    return False


def comp_level_side_effect(gens: list[Node], res: list[Node], gi: int) -> bool:
    # se_gen_start 口径：本层 se 起点在元素装载/目标写之后，
    # 因此本层 iter 的调用不算；元素表达式（含嵌套推导式整棵子树）、本层及更深层
    # 的 if、更深层的 iter 里的调用都算。
    i: int = 0
    while i < len(res):
        if comp_has_call(res[i]):
            return True
        i += 1
    j: int = gi
    while j < len(gens):
        gn: Node = gens[j]
        a: int = 0
        while a < len(gn.groups):
            if gn.groups[a].label == "if:":
                b: int = 0
                while b < len(gn.groups[a].kids):
                    if comp_has_call(gn.groups[a].kids[b]):
                        return True
                    b += 1
            a += 1
        j += 1
    j = gi + 1
    while j < len(gens):
        it: Node = comp_first(gens[j], "iter:")
        if it.kind != "" and comp_has_call(it):
            return True
        j += 1
    return False


def comp_iter_ok(sty: str) -> bool:
    if ty_is_list_ty(sty) == 1 or ty_is_tuple_ty(sty) == 1 or ty_is_dict_ty(sty):
        return True
    if ty_is_set_ty(sty) or ty_is_range_ty(sty) or sty == IR_STR:
        return True
    return False


def comp_iter_elem_ty(imports_ctx: PyImportContext, sty: str) -> str:
    # 元素类型判定（list/tuple/str/dict/set/range）。
    if sty == IR_STR:
        return IR_STR
    # 0.952：用户类可迭代对象（__iter__ 返回生成器）物化成 list 后的元素域
    # （user_iter_to_list_v 分支：elem_out = 生成器元素类型）。
    uct: str = user_iter_list_ty(imports_ctx, sty)
    if uct != "":
        return imports_ctx.semantic.types.list_element(uct)
    cct: str = classic_iter_elem_ty(imports_ctx, sty)
    if cct != "":
        return imports_ctx.semantic.types.list_element(cct)
    if ty_is_dict_ty(sty):
        kt: str = imports_ctx.semantic.types.dict_key(sty)
        return kt
    if ty_is_set_ty(sty):
        et: str = imports_ctx.semantic.types.set_element(sty)
        if et == "":
            return "unknown"
        return et
    if ty_is_range_ty(sty):
        return IR_INT
    if ty_is_list_ty(sty) == 1:
        et2: str = imports_ctx.semantic.types.list_element(sty)
        if et2 == "":
            return "unknown"
        return et2
    if ty_is_tuple_ty(sty) == 1:
        # 定长异构 tuple 退 unknown（元素 kind 不同 → unknown），
        # 变长 tuple[T, ...] 按 T。
        ets: list[str] = imports_ctx.semantic.types.tuple_elements(sty)
        n: int = len(ets)
        if n == 0:
            return "unknown"
        if n > 1 and ets[n - 1] == "...":
            return ets[0]
        homo: bool = True
        i: int = 1
        while i < n:
            if ets[i] != ets[0]:
                homo = False
            i += 1
        if homo:
            return ets[0]
        return "unknown"
    return "unknown"


def comp_patch_len(m: IrMod, f: IrFn, cond: int, cmp_pos: int, seq: int) -> None:
    # patch_cond_reload_len 的列表形态：cond 里插 `%ln = len %seq` 并替换
    # cmp 的右操作数（vreg 在循环体之后分配，编号沿用当前水位）。
    insts: list[Rec] = f.blocks[cond].insts
    if cmp_pos < 0 or cmp_pos >= len(insts):
        return
    ln_now: int = fn_alloc(f)
    r_ln: Rec = rec_unary("len", seq)
    r_ln.dst = ln_now
    rec_seal(r_ln)
    r_ln.typ = IR_INT
    r_ln.line = 0
    insts.insert(cmp_pos, r_ln)
    cc: Rec = insts[cmp_pos + 1]
    if len(cc.uses) != 2:
        unsup("invalid comprehension comparison")
    cc.uses[1] = ln_now
    rec_seal(cc)


def comp_emit_result(m: IrMod, f: IrFn, env: Env, ckind: int, rty: str,
                     elem_ty: str, val_ty: str, acc: int,
                     elt_n: Node, key_n: Node, val_n: Node) -> None:
    if ckind == 2:
        # dict 推导式：key/value 各自求值 → coerce → move_fresh/retain → DictSet。
        kty: str = expr_type(m, env, key_n)
        k: int = gen_expr(m, f, env, key_n)
        k = coerce(m, f, k, kty, elem_ty)
        if take_owned_fresh(m, f, k, elem_ty, kty) == 0:
            retain_elem_kind(m, f, k, own_kind_of(m.imports, elem_ty), kty)
        vty: str = expr_type(m, env, val_n)
        v: int = gen_expr(m, f, env, val_n)
        v = coerce(m, f, v, vty, val_ty)
        if take_owned_fresh(m, f, v, val_ty, vty) == 0:
            retain_elem_kind(m, f, v, own_kind_of(m.imports, val_ty), vty)
        e_call_rt_void(m, f, "pa_dict_set", [acc, k, v])
        return
    ety: str = expr_type(m, env, elt_n)
    v2: int = gen_expr(m, f, env, elt_n)
    v2 = coerce(m, f, v2, ety, elem_ty)
    if ckind == 1:
        # set 推导式：元素 retain 后 DictSet(acc, elem, const 0)。
        if take_owned_fresh(m, f, v2, elem_ty, ety) == 0:
            retain_elem_kind(m, f, v2, own_kind_of(m.imports, elem_ty), ety)
        z: int = e_const_int(m, f, 0)
        e_call_rt_void(m, f, "pa_dict_set", [acc, v2, z])
        return
    # list 推导式：store_list_elem（容器种类记账）+ ListAppend(acc, v, heap_arg)。
    owned: int = take_owned_fresh(m, f, v2, elem_ty, ety)
    store_list_elem_pa(m, f, acc, rty, v2, ety, owned)
    e_call_rt_void(m, f, "pa_list_append",
                   [acc, v2, e_const_int(m, f, heap_arg_of(m.imports, elem_ty))])


def comp_target_parts(scope_ctx: PyImportContext, tg: Node, et: str) -> list[str]:
    if tg.kind != "SEQ" or tg.head != "Tuple" or ty_is_tuple_ty(et) == 0:
        unsup("comprehension requires a fixed tuple target")
    parts: list[str] = scope_ctx.semantic.types.tuple_elements(et)
    if len(parts) == 0 or len(parts) != len(tg.kids) or parts[len(parts) - 1] == "...":
        unsup("comprehension tuple arity")
    for item in tg.kids:
        if not is_name_expr(item):
            unsup("nested comprehension target")
    return parts


def comp_bind_item(m: IrMod, f: IrFn, g: Node, ev: int, ety: str) -> None:
    tg: Node = comp_first(g, "target:")
    if is_name_expr(tg):
        nm: str = head_args(tg.head)
        cs: int = comp_slot_bind_or_set(m, f, nm, ety)
        comp_store_target(m, f, cs, ev, ety)
    elif tg.kind == "SEQ" and tg.head == "Tuple":
        parts: list[str] = comp_target_parts(m.imports, tg, ety)
        i: int = 0
        while i < len(parts):
            item: int = e_index_get(m, f, ev, e_const_int(m, f, i), parts[i])
            ci: int = comp_slot_bind_or_set(m, f, head_args(tg.kids[i].head), parts[i])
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
    if ty_is_list_ty(ty) == 0 and not ty_is_range_ty(ty):
        unsup("synchronous iterable in async comprehension: " + ty)
    et: str = comp_iter_elem_ty(m.imports, ty)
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
    if ty_is_range_ty(ty):
        count = e_call_rt(m, f, "pa_range_len", IR_INT, [seq])
    else:
        count = e_len(m, f, seq)
    e_branch(m, f, e_cmp(m, f, "lt", pos, count), body, end)
    fn_switch(f, body)
    item: int = -1
    if ty_is_range_ty(ty):
        item = e_call_rt(m, f, "pa_range_get", et, [seq, pos])
    elif ty_is_tuple_ty(ty) == 1 and et == "unknown":
        item = tuple_dynamic_get(m, f, seq, pos, ty)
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
    # 递归降级第 gi 层 for（gen(gi)）。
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
    if is_heap(m.imports, sty) == 1 and fresh_take(f, seq) == 0:
        # 迭代源是借用（变量/属性读）时补一份引用交给临时栈，
        # 循环期间持有；新分配的值已在临时栈上。
        rc_inc(m, f, seq)
        e_call_rt_void(m, f, "pa_rc_temp", [seq])
        f.rc_pushes += 1
    if sty == "bytes":
        seq = e_call_rt(m, f, "pa_bytes_to_list", "list[int]", [seq])
        rc_temp_push(m, f, seq)
        sty = "list[int]"
    if sty == "unknown" or sty == "":
        # unknown 迭代源运行期按种类物化成 list[unknown]。
        xs: int = e_call_rt(m, f, "pa_any_iter_list", "list[unknown]", [seq])
        rc_temp_push_borrowed(m, f, xs)
        seq = xs
        sty = "list[unknown]"
    eci_c: int = enum_cls_of_ty(m.imports, sty)
    if eci_c >= 0:
        # 枚举类对象在推导式里迭代（enum 类对象分支）：
        # 物化成员表后按 list 迭代。
        seq = enum_member_list(m, f, m.imports.registry.items[eci_c])
        sty = "list[" + m.imports.registry.items[eci_c].name + "]"
    eci_cm: int = pymodcls_enum_of_class_ty(m.imports, sty)
    if eci_cm >= 0:
        seq = pymodcls_enum_member_list(m, f, eci_cm)
        sty = "list[" + m.imports.layouts[eci_cm].name + "]"
    # 0.952：用户类可迭代对象（__iter__ 返回生成器）先物化成 list
    # （user_iter_to_list_v 分支；与内置构造函数
    # list/sorted/sum/... 走同一个 helper，口径一致）。
    if ty_is_cls(m.imports, sty) or pymodcls_is_ty(m.imports, sty):
        uct: str = user_iter_list_ty(m.imports, sty)
        if uct != "":
            uq: int = user_iter_to_list_v(m, f, seq, sty)
            seq = uq
            sty = uct
        else:
            # 经典 __iter__/__next__ 源复用已求值的 seq 物化成 list，
            # 后续按下标循环与非局部 dict/set 推导式共用同一套语义。
            cct: str = classic_iter_elem_ty(m.imports, sty)
            if cct != "":
                seq = classic_iter_val_list(m, f, seq, sty)
                sty = cct
    if not comp_iter_ok(sty):
        unsup("cannot iterate over '" + sty + "' in a comprehension")
    ety: str = comp_iter_elem_ty(m.imports, sty)
    nv: int = e_len(m, f, seq)
    is_range: bool = False
    if ty_is_range_ty(sty):
        nv = e_call_rt(m, f, "pa_range_len", IR_INT, [seq])
        is_range = True
    is_dict_seq: bool = False
    is_set_seq: bool = False
    if ty_is_dict_ty(sty):
        is_dict_seq = True
    if ty_is_set_ty(sty):
        is_set_seq = True
    idx: int = fn_slot_new(f, IR_INT)
    e_store_slot(m, f, idx, e_const_int(m, f, 0))
    is_str: bool = False
    cp: int = -1
    if sty == IR_STR:
        # new_str_cursor：码点游标 + 字节偏移两个 int 临时槽（先取地址）。
        is_str = True
        cp = fn_slot_new(f, IR_INT)
        coff: int = fn_slot_new(f, IR_INT)
        e_slot_addr(m, f, cp)
        e_slot_addr(m, f, coff)
        e_store_slot(m, f, cp, e_const_int(m, f, -1))
        e_store_slot(m, f, coff, e_const_int(m, f, 0))
    ver: int = -1
    if is_dict_seq:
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
    if is_dict_seq or is_set_seq:
        # 迭代中容器大小变化 → 运行期 RuntimeError（可被 except 捕获）。
        cur_len: int = e_len(m, f, seq)
        ne: int = e_cmp(m, f, "ne", cur_len, nv)
        changed: int = fn_new_block(f, "comp.iter.changed")
        okb: int = fn_new_block(f, "comp.iter.ok")
        e_branch(m, f, ne, changed, okb)
        fn_switch(f, changed)
        if is_dict_seq:
            e_raise_runtime(m, f, "dictionary changed size during iteration")
        else:
            e_raise_runtime(m, f, "Set changed size during iteration")
        e_end_unreachable(m, f)
        fn_switch(f, okb)
        if is_dict_seq:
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
    if is_range:
        ev = e_call_rt(m, f, "pa_range_get", ety, [seq, iv])
    elif is_dict_seq or is_set_seq:
        ev = e_call_rt(m, f, "pa_dict_key_at", ety, [seq, iv])
    elif is_str:
        curp: int = e_slot_addr(m, f, cp)
        ev = e_call_rt(m, f, "pa_str_char_at_cursor", IR_STR, [seq, iv, curp])
        rc_temp_push_borrowed(m, f, ev)
    elif ty_is_tuple_ty(sty) == 1 and ety == "unknown":
        ev = tuple_dynamic_get(m, f, seq, iv, sty)
    else:
        ev = e_index_get(m, f, seq, iv, ety)
    comp_bind_item(m, f, g, ev, ety)
    comp_filter(m, f, env, g, incr)
    comp_gen_level(m, f, env, gens, gi + 1, ckind, rty, elem_ty, val_ty, acc,
                   elt_n, key_n, val_n)
    # 循环体有调用副作用、且迭代源是 list 时：条件里的 len 每轮重读
    # （patch_cond_reload_len 同口径）。
    res: list[Node] = []
    if ckind == 2:
        res.append(key_n)
        res.append(val_n)
    else:
        res.append(elt_n)
    if ty_is_list_ty(sty) == 1 and comp_level_side_effect(gens, res, gi):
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


def gen_comp(m: IrMod, f: IrFn, env: Env, n: Node, want: str = "") -> int:
    # 推导式表达式降级入口（gen_expr 的 LC/SCGE(SetComp)/DCMP 分派）。
    # 显式 await 暂不支持；只按 async for 的协议挂起。
    if async_subtree_has_await(n, 0):
        unsup("nested suspension inside a comprehension")
    suspended: bool = False
    gens: list[Node] = comp_gens_of(n)
    for item in gens:
        if item.head == "Comprehension async":
            suspended = True
    ckind: int = 0
    if n.kind == "SCGE":
        if n.head != "SetComp":
            unsup("generator expression lowering (desugar did not rewrite)")
        ckind = 1
    elif n.kind == "DCMP":
        ckind = 2
    rty: str = comp_expr_ty(m, env, n)
    if ckind == 2 and want != "" and want != rty:
        dict_update_op(m.imports, want, rty, "dict comprehension")
        rty = want
    elem_ty: str = "unknown"
    val_ty: str = "unknown"
    elt_n: Node = empty_node()
    key_n: Node = empty_node()
    val_n: Node = empty_node()
    acc: int = -1
    if ckind == 2:
        elem_ty = m.semantic.types.dict_key(rty)
        val_ty = m.semantic.types.dict_value(rty)
        if elem_ty == "":
            elem_ty = "unknown"
        if val_ty == "":
            val_ty = "unknown"
        key_n = comp_first(n, "key:")
        val_n = comp_first(n, "value:")
        kk: int = e_const_int(m, f, set_hash_key_kind(m, elem_ty))
        ko: int = e_const_int(m, f, own_kind_of(m.imports, elem_ty))
        vo: int = e_const_int(m, f, own_kind_of(m.imports, val_ty))
        hs: int = e_const_int(m, f, -1)
        es: int = e_const_int(m, f, -1)
        acc = e_call_rt(m, f, "pa_dict_new", rty, [kk, ko, vo, hs, es])
        mark_dict_typed(m, f, acc, rty)
        rc_temp_push_borrowed(m, f, acc)
    elif ckind == 1:
        elt_n = comp_elt_of(n)
        elem_ty = m.semantic.types.set_element(rty)
        if elem_ty == "":
            elem_ty = expr_type(m, env, elt_n)
        acc = e_call_rt(m, f, "pa_dict_new", rty, set_ctor_args(m, f, elem_ty))
        rc_temp_push_borrowed(m, f, acc)
    else:
        elt_n = comp_elt_of(n)
        elem_ty = m.semantic.types.list_element(rty)
        if elem_ty == "":
            elem_ty = expr_type(m, env, elt_n)
        acc = e_list_new(m, f, [], rty)
        rc_temp_push(m, f, acc)
    if not gens:
        unsup("comprehension without generators")
    comp_scope_push(m)
    comp_prebind_current(m, env, gens)
    if suspended:
        out: int = fn_slot_new(f, rty)
        store_gen_slot(m, f, out, acc, rty)
        comp_resume_level(m, f, env, gens, 0, ckind, rty, elem_ty, val_ty, out,
                          elt_n, key_n, val_n)
        # 槽保留一份直至帧清理；本次表达式借用槽中的累积结果。
        acc = e_load_slot(m, f, out, rty)
    else:
        comp_gen_level(m, f, env, gens, 0, ckind, rty, elem_ty, val_ty, acc,
                       elt_n, key_n, val_n)
    comp_scope_pop(m)
    return acc


def comp_store_target(m: IrMod, f: IrFn, slot: int, ev: int, ety: str) -> None:
    # store_slot 的 comp 目标槽形态：堆槽 retain 后覆盖旧值
    # 并释放旧值；unknown 槽走注册表口径；标量槽裸存。
    if is_heap(m.imports, ety) == 1:
        rc_inc(m, f, ev)
        old: int = e_load_slot(m, f, slot, ety)
        e_store_slot(m, f, slot, ev)
        rc_dec(m, f, old)
        f.ownership.acquire(slot)
        return
    if ety in ("unknown", ""):
        rc_inc_unknown(m, f, ev)
        oldu: int = e_load_slot(m, f, slot, "unknown")
        e_store_slot(m, f, slot, ev)
        rc_dec_unknown(m, f, oldu)
        f.ownership.acquire(slot)
        f.ownership.mark_dynamic(slot)
        return
    e_store_slot(m, f, slot, ev)


# ── B10：列表字面量里的 * 展开（lower_list_like 的 has_star 分支）──
def star_elem_ty(m: IrMod, env: Env, n: Node) -> str:
    # `[*x, ...]` 里 *x 对元素类型 join 的贡献：list[T] -> T；tuple 同构/变长 -> T，
    # 异构 -> unknown；unknown -> unknown。
    if len(n.kids) == 0:
        return "unknown"
    vt: str = expr_type(m, env, n.kids[0])
    if ty_is_list_ty(vt) == 1:
        it: str = m.semantic.types.list_element(vt)
        if it == "":
            return "unknown"
        return it
    if ty_is_tuple_ty(vt) == 1:
        ets: list[str] = m.semantic.types.tuple_elements(vt)
        if not ets:
            return "unknown"
        if len(ets) > 1 and ets[len(ets) - 1] == "...":
            return ets[0]
        homo: bool = True
        i: int = 1
        while i < len(ets):
            if ets[i] != ets[0]:
                homo = False
            i += 1
        if homo:
            return ets[0]
        return "unknown"
    if vt == "unknown":
        return "unknown"
    unsup("'*' unpacking expects a list, got '" + vt + "'")
    return ""


def gen_star_list_lit(m: IrMod, f: IrFn, env: Env, n: Node, ty: str) -> int:
    # lower_list_like 的 has_star 分支逐句复刻：
    # pa_list_new(cap, ek) 后逐段 append/extend（元素所有权类别同普通字面量）。
    ek: int = seq_list_kind(m.imports, ty)
    if ek == 3:
        ek = 2
    cap: int = e_const_int(m, f, len(n.kids))
    kc: int = e_const_int(m, f, ek)
    acc: int = e_call_rt(m, f, "pa_list_new", ty, [cap, kc])
    if m.policy.owned_temporaries:
        rc_temp_push(m, f, acc)
    inner: str = m.semantic.types.list_element(ty)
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
            elem: str = sk_seq_elem_ty(m.imports, vt)
            if inner == "unknown" and elem == IR_FLOAT and m.policy.dynamic_values:
                append_boxed_floats(m, f, acc, seg)
            elif inner == "unknown" and elem in (IR_BOOL, IR_NONE) and m.policy.dynamic_values:
                append_boxed_scalars(m, f, acc, seg, elem)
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


def desugar_call_ok(n: Node) -> bool:
    # desugar 合成的 Call 只有生成器表达式（__pyadamas$gen_N）可以进 lower；
    # 装饰器应用（`f = deco(f)`）单独识别（见 decorator_apply_name），
    # 只放行 desugar_class.unknown_decorators 合成的精确形态，不无条件放行。
    ks: list[Node] = maybe_grp(n, "func:")
    if len(ks) != 1:
        return False
    f: Node = ks[0]
    # 函数装饰器重绑定 `f = d(f)` 的**通用**形态（d 是属性装饰器
    # `@m.outer` 或带参工厂 `@make_adder(100)` 的合成调用）：脱糖产物是
    # LABELED/Call，唯一位置实参是 Name(被装饰函数)。parser 的用户调用是
    # CALL 节点，不会走到这里；其余脱糖合成调用的 func 是内建名，也不满足
    # 「实参恰为单个 Name」的形态。必须放在 Name 形状检查之前（func 可以是
    # Attribute / 嵌套 Call）。
    if n.kind == "LABELED" and n.head == "Call":
        ags2: list[Node] = maybe_grp(n, "args:")
        if (len(ags2) == 1 and ags2[0].kind == "LEAF" and
                ags2[0].head[0:5] == "Name("):
            return True
    if not is_name_expr(f):
        return False
        # 生成器表达式合成函数 + desugar 内建的 list/set/dict/range 合成调用：
        # 后者只在生成器表达式/含 lambda 推导式脱糖里出现（gen 面未建模，会在
        # 生成器降级处 fail-closed），不构成静默错误代码风险。
    if f.head[0:20] == "Name(__pyadamas$gen_":
        return True
    if (f.head == "Name(range)" or f.head == "Name(list)" or
            f.head == "Name(set)" or f.head == "Name(dict)"):
        return True
    return decorator_apply_name(n) != ""


def hash_key_kind_of(m: IrMod, t: str) -> int:
    # hash_key_kind：静态 big 键 → 9；needs_dynamic_big
    # （本模块语法上提到 big）下的 unknown 键 → 9 —— 运行期按值哈希 +
    # pa_big_eq 的 raw-or-big 分派；其余按 key_kind（0 int/bool、1 str、
    # 2 float、3 其它）。 qdebt：401 的 dict/set unknown 键。
    if t == "big":
        return 9
    if m.semantic.dynamic_big and t == "unknown":
        return 9
    return key_kind_of(t)


def ann_mentions_big(n: Node) -> bool:
    # annotation_mentions_big：只跟类型位置 ——
    # Name(big)；下标/列表元素/BinOp(|) 两侧由通用 kids 递归覆盖。
    # （字符串前向注解的子解析未建模：少置位只会让该文件的 IR 停在旧形态，
    # 不会产生误直调/误哈希。）
    if n.kind == "LEAF":
        return n.head == "Name(big)"
    i: int = 0
    while i < len(n.kids):
        if ann_mentions_big(n.kids[i]):
            return True
        i += 1
    return False


def dynbig_scan(m: IrMod, n: Node) -> None:
    # Parser::mentions_big 的三处语法特征（parse 期置位）：
    #   1) 超出 u64 的整数字面量（脱糖后是 Constant(big <dec>)）；
    #   2) cast_big(...) 调用；
    #   3) 注解里提到 big（AnnAssign annotation / 形参注解 / 返回注解）。
    # Program::needs_dynamic_big = 任一模块提到 big；canonical 只编单模块，
    # 因此本模块的语法特征就是整程序的标志（qdebt：401 的键 kind 9）。
    if m.semantic.dynamic_big:
        return
    h: str = n.head
    if n.kind == "LEAF":
        if h.startswith("Constant(") and h[9:13] == "big ":
            m.semantic.dynamic_big = True
        return
    if n.kind == "LABELED" and h == "AnnAssign":
        g: list[Node] = maybe_grp(n, "annotation:")
        if len(g) > 0 and ann_mentions_big(g[0]):
            m.semantic.dynamic_big = True
            return
    if n.kind == "FUNCDEF":
        i: int = 0
        while i < len(n.pannot):
            if n.pannot[i].kind != "" and ann_mentions_big(n.pannot[i]):
                m.semantic.dynamic_big = True
                return
            i += 1
        rg: list[Node] = maybe_grp(n, "returns:")
        if len(rg) > 0 and ann_mentions_big(rg[0]):
            m.semantic.dynamic_big = True
            return
    if n.kind == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        if len(fk) == 1 and fk[0].kind == "LEAF" and fk[0].head == "Name(cast_big)":
            m.semantic.dynamic_big = True
            return
    i: int = 0
    while i < len(n.kids):
        dynbig_scan(m, n.kids[i])
        if m.semantic.dynamic_big:
            return
        i += 1
    i = 0
    while i < len(n.groups):
        gk: list[Node] = n.groups[i].kids
        j: int = 0
        while j < len(gk):
            dynbig_scan(m, gk[j])
            if m.semantic.dynamic_big:
                return
            j += 1
        i += 1


def dynbig_scan_stmts(m: IrMod, body: list[Node]) -> None:
    # The scan is module-local, even when a previous compilation failed.
    i: int = 0
    while i < len(body):
        dynbig_scan(m, body[i])
        if m.semantic.dynamic_big:
            return
        i += 1


def dict_vty(f: IrFn, v: int) -> str:
    # vreg 的静态类型文本（vreg_ty 口径；越界按空串 = 未定）。
    if v < 0 or v >= len(f.vtypes):
        return ""
    return f.vtypes[v]


def retain_dict_elem(m: IrMod, f: IrFn, v: int, elem_ty: str) -> None:
    # retain_elem(v, own_kind(elem_ty)) 的逐分支口径：
    # kind 0 直返；按 vreg 静态类型分派 —— 堆源 rc_inc、unknown 源注册表
    # retain（pa_rc_inc_unknown）、标量/float 源无动作（401 dict 未知键）。
    kind: int = own_kind_of(m.imports, elem_ty)
    if kind == 0:
        return
    vt: str = dict_vty(f, v)
    if is_heap(m.imports, vt) == 1:
        rc_inc(m, f, v)
        return
    if vt in ("unknown", ""):
        rc_inc_unknown(m, f, v)

# 仅在直接函数地址或唯一写入的全局值能证明 callee，且 ABI 匹配时直调。
def devirt_defs(f: IrFn) -> tuple[list[Rec], list[int]]:
    # 每函数定义表：flat = 有 dst 的指令（按块/序展开），didx = vreg -> flat 下标
    # （FuncFacts::defs 的「最后一次定义生效」口径）。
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
    # 把 vreg 解析成已知函数下标（resolve_value：FuncAddr / Mov 别名链 /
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
            rec_sync(r)
            return r.operands.function
        if op == "mov":
            v = rec_value(r)
            depth += 1
            continue
        if op == "load.global":
            if allow_global == 0 or m.identity.entry == 0:
                return -1
            rec_sync(r)
            gi: int = r.operands.global_id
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
    # 全局写入事实：[stores, value_ok, addr_taken, fidx]。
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
                    rec_sync(r)
                    gi: int = r.operands.global_id
                    if gi >= 0 and gi < len(gf):
                        row = gf[gi]
                        row[0] = row[0] + 1
                        v: int = rec_value(r)
                        fidx: int = devirt_resolve(f, flat, didx, gf, m, v, 0)
                        if fidx < 0:
                            row[1] = 0
                        elif row[3] < 0:
                            row[3] = fidx
                        elif row[3] != fidx:
                            row[1] = 0
                elif r.op == "global.addr":
                    rec_sync(r)
                    gi2: int = r.operands.global_id
                    if gi2 >= 0 and gi2 < len(gf):
                        gf[gi2][2] = 1
                ii += 1
            bi += 1
        fi += 1
    return gf


def devirt_gen_callee(m: IrMod, cidx: int) -> bool:
    # 生成器/协程的 resume 与创建包装双函数槽都跳过（callee.is_generator
    # 的保守口径；gen_meta 行 "gN|resume|..."）。
    i: int = 0
    while i < len(m.gen_meta):
        gparts: list[str] = m.gen_meta[i].split("|")
        if len(gparts) > 1:
            grf: int = int(gparts[1])
            if cidx == grf or cidx == grf + 1:
                return True
        i += 1
    return False


def devirt_callee_ok(m: IrMod, f: IrFn, r: Rec, cidx: int, args: list[int]) -> bool:
    # callee_matches：入口/生成器/闭包环境/形参个数/实参逐项类型/结果类型。
    if cidx <= 0 or cidx >= len(m.funcs):
        return False
    c: IrFn = m.funcs[cidx]
    if c.is_coro != 0 or c.gen_kind != 0:
        return False
    if c.env_slot >= 0:
        return False
    if devirt_gen_callee(m, cidx):
        return False
    if len(args) != len(c.params):
        return False
    i: int = 0
    while i < len(args):
        if i >= len(c.param_ty):
            return False
        if dict_vty(f, args[i]) != c.param_ty[i]:
            return False
        i += 1
    if r.dst >= 0 and dict_vty(f, r.dst) != c.ret:
        return False
    return True


def devirt_irmod(m: IrMod) -> None:
    # 模块级 devirt（devirt_module 的 Global/FuncAddr 子集）。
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
                        rec_sync(r)
                        if r.uses:
                            cidx: int = devirt_resolve(f, flat, didx, gf, m, r.uses[0], 1)
                            args: list[int] = r.uses[1:]
                            if cidx >= 0 and r.dst >= 0 and devirt_callee_ok(m, f, r, cidx, args):
                                r.op = "call.direct"
                                r.uses = args
                                r.operands.function = cidx
                                rec_seal(r)
                    ii += 1
                bi += 1
        fi += 1
