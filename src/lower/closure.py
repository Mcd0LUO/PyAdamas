# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_closure.py ——新增段（T-COV-2：嵌套函数/闭包子集）。
# 顺序契约：lower_gen2.py → lower_closure.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# T-COV-2：嵌套函数 + 堆闭包（cell）子集。
#
# stage0 口径（cpp-final:src/lower/lower.cpp compute_closure_meta + lower_funcdef、
# cpp-final:src/lower/impl_util.cpp create_cells、impl_slots.cpp read_cell/write_cell/read_env、
# impl_inline.cpp cell_for_capture）：
#   * 被任何子孙函数引用的外层局部名 -> cell（单元素 list，元素=原类型；槽类型
#     list[T]）；创建顺序与 env 顺序都按**名字字典序**（stage0 std::set）。
#   * 嵌套 def 有捕获时：func.code + pa_closure_new(code, ncap) + 每个 env 项
#     field.set closure+16+8*i = cell（rc_inc）。
#   * 嵌套函数体内 env 读取：load env 槽（unknown，入口由 %r10 写入）→
#     field.get +16+8*i → index.get[0]；env 槽是本函数最后一个槽。
#   * cell 读/写：load cell 槽 → index.get/set[0]；写时按堆元素 retain。
# 未建模（fail-closed）：跨两层捕获、有捕获且自递归的闭包、方法内嵌套 def。


def sort_uniq(names: list[str]) -> list[str]:
    # stage0 的 cell/env 顺序 = std::set<std::string>（字典序）。手写去重 +
    # 插入排序（pa 子集不依赖 sorted(str)）。
    out: list[str] = []
    i: int = 0
    while i < len(names):
        if idx_in_list(names[i], out) < 0:
            out.append(names[i])
        i += 1
    i = 1
    while i < len(out):
        j: int = i
        while j > 0:
            if out[j - 1] > out[j]:
                tmp: str = out[j]
                out[j] = out[j - 1]
                out[j - 1] = tmp
                j -= 1
            else:
                break
        i += 1
    return out


def cap_expr_names(n: Node, out: list[str]) -> None:
    if n.kind == "LEAF":
        if n.head[0:5] == "Name(":
            out.append(head_args(n.head))
        return
    i: int = 0
    while i < len(n.kids):
        cap_expr_names(n.kids[i], out)
        i += 1
    i = 0
    while i < len(n.groups):
        cap_expr_names_list(n.groups[i].kids, out)
        i += 1
    cap_expr_names_list(n.elsebody, out)


def cap_expr_names_list(ns: list[Node], out: list[str]) -> None:
    i: int = 0
    while i < len(ns):
        cap_expr_names(ns[i], out)
        i += 1


def cap_stmt_names(st: Node, out: list[str]) -> None:
    # 语句序：递归标签组；嵌套 def 的函数体不扫（属于被嵌套函数自己）。
    if st.kind == "FUNCDEF":
        return
    if st.kind == "LEAF":
        cap_expr_names(st, out)
        return
    cap_expr_names_list(st.kids, out)
    i: int = 0
    while i < len(st.groups):
        cap_expr_names_list(st.groups[i].kids, out)
        i += 1
    cap_expr_names_list(st.elsebody, out)


def cap_stmt_names_list(ns: list[Node], out: list[str]) -> None:
    i: int = 0
    while i < len(ns):
        cap_stmt_names(ns[i], out)
        i += 1


def child_defs(stmts: list[Node], out: list[Node]) -> None:
    # 直接嵌套 def（含 if/while/for/try/with 体内；不进 def/class 体）。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "FUNCDEF":
            out.append(st)
        elif k in ("IF", "WHILE", "FOR", "TRY", "WITH", "MATCH"):
            j: int = 0
            while j < len(st.groups):
                child_defs(st.groups[j].kids, out)
                j += 1
            child_defs(st.elsebody, out)
        i += 1


def local_without_nonlocals(body: list[Node], names: list[str]) -> list[str]:
    # Assignment to a declared nonlocal writes its parent cell, not a new slot.
    nonlocals: list[str] = []
    for st in body:
        if st.kind == "LEAF" and st.head[0:9] == "Nonlocal ":
            for nm in st.imp_names:
                nonlocals.append(nm)
    if not nonlocals:
        return names
    kept: list[str] = []
    for name in names:
        if idx_in_list(name, nonlocals) < 0:
            kept.append(name)
    return kept


def def_local_names(n: Node) -> list[str]:
    out: list[str] = []
    # 嵌套 def 的局部名含完整 ABI 形参面（*args/**kwargs 的名字也是局部绑定；
    # contextlib 的 helper(*args) 需要按名字参与捕获分析）。
    pn: list[str] = abi_param_names(n)
    i: int = 0
    while i < len(pn):
        out.append(pn[i])
        i += 1
    hoist_collect(grp(n, "body:"), out)
    return local_without_nonlocals(grp(n, "body:"), out)


def nested_free_names(fn: Node, out: list[str]) -> None:
    body: list[Node] = grp(fn, "body:")
    locals0: list[str] = def_local_names(fn)
    globals0: list[str] = []
    collect_global_names(body, globals0)
    names: list[str] = []
    cap_stmt_names_list(body, names)
    kids: list[Node] = []
    child_defs(body, kids)
    for child in kids:
        # Child defaults execute in this scope, not in the child body.
        cap_expr_names_list(child.defaults, names)
        cap_expr_names_list(child.kw_defaults, names)
        nested_free_names(child, names)
    for nm in names:
        if idx_in_list(nm, locals0) < 0 and idx_in_list(nm, globals0) < 0:
            out.append(nm)


def compute_child_caps(m: IrMod, env: Env, pnames: list[str], body: list[Node], f: IrFn) -> None:
    # 每个直接嵌套 def 的 env（从本函数捕获的名字，字典序）+ 本函数 cell 集合。
    kids: list[Node] = []
    child_defs(body, kids)
    cells: list[str] = []
    i: int = 0
    while i < len(kids):
        g: Node = kids[i]
        gl: list[str] = def_local_names(g)
        refs: list[str] = []
        nested_free_names(g, refs)
        caps: list[str] = []
        j: int = 0
        gname: str = head_args(g.head)
        while j < len(refs):
            nm: str = refs[j]
            # stage0 compute_closure_meta：free_refs 排除函数自身（自引用走
            # env/静态闭包，不建 cell）。
            if idx_in_list(nm, gl) < 0 and idx_in_list(nm, pnames) >= 0 and nm != gname:
                caps.append(nm)
            elif idx_in_list(nm, gl) < 0 and idx_in_list(nm, f.caps) >= 0:
                caps.append(nm)
            j += 1
        caps = sort_uniq(caps)
        tys: list[str] = []
        anns: list[int] = []
        j = 0
        while j < len(caps):
            tys.append(env.get(caps[j]))
            an: int = 1 if env_ann_has(env, caps[j]) else 0
            if an == 0:
                ci: int = idx_in_list(caps[j], f.caps)
                if ci >= 0 and ci < len(f.cap_ann):
                    an = f.cap_ann[ci]
            anns.append(an)
            if idx_in_list(caps[j], f.caps) < 0 and idx_in_list(caps[j], cells) < 0:
                cells.append(caps[j])
            j += 1
        f.child_caps.append(ChildCaps(gname, caps, tys, anns))
        i += 1
    f.cell_names = sort_uniq(cells)
    f.cell_tys = []
    f.cell_ann = []
    i = 0
    while i < len(f.cell_names):
        f.cell_tys.append(env.get(f.cell_names[i]))
        an2: int = 1 if env_ann_has(env, f.cell_names[i]) else 0
        if an2 == 0:
            ci2: int = idx_in_list(f.cell_names[i], f.caps)
            if ci2 >= 0 and ci2 < len(f.cap_ann):
                an2 = f.cap_ann[ci2]
        f.cell_ann.append(an2)
        if cell_needs_check(body, f, f.cell_names[i]):
            f.checked_cells.append(f.cell_names[i])
        i += 1


# A cell that can be empty uses list length as its binding bit. This travels
# with the cell through all aliases, without reserving a payload sentinel.
def cell_has_delete(body: list[Node], name: str) -> bool:
    for st in body:
        if st.kind == "BIN" and st.head == "Delete":
            names: list[str] = []
            cap_expr_names_list(st.kids, names)
            if idx_in_list(name, names) >= 0:
                return True
        for group in st.groups:
            lab: str = group.label
            if lab.startswith("except ") and strip_sp_l(lab[7:len(lab) - 1]) == name:
                return True
            if cell_has_delete(group.kids, name):
                return True
        if cell_has_delete(st.elsebody, name):
            return True
    return False


def cell_needs_check(body: list[Node], f: IrFn, name: str) -> bool:
    if cell_has_delete(body, name):
        return True
    if idx_in_list(name, f.pnames) >= 0:
        return False
    # Retain the original one-element lowering only for a dominating direct
    # binding before any possible reference (including nested definitions).
    for st in body:
        if st.kind == "FUNCDEF" and head_args(st.head) == name:
            return False
        if st.kind == "LABELED" and (st.head == "Assign" or st.head == "AnnAssign"):
            targets: list[Node] = maybe_grp(st, "target:")
            vals: list[Node] = maybe_grp(st, "value:")
            if len(targets) == 1 and targets[0].head == "Name(" + name + ")" and len(vals) == 1:
                rhs: list[str] = []
                cap_expr_names(vals[0], rhs)
                if idx_in_list(name, rhs) < 0:
                    return False
        refs: list[str] = []
        cap_expr_names(st, refs)
        if idx_in_list(name, refs) >= 0:
            return True
    return True


def checked_captures(f: IrFn, caps: list[str]) -> list[str]:
    out: list[str] = []
    for name in caps:
        if idx_in_list(name, f.checked_cells) >= 0:
            out.append(name)
    return out


def check_cell(m: IrMod, f: IrFn, cell: int, name: str, free: int) -> None:
    if idx_in_list(name, f.checked_cells) < 0:
        return
    ok: int = fn_new_block(f, "cell.bound")
    fail: int = fn_new_block(f, "cell.empty")
    e_branch(m, f, e_len(m, f, cell), ok, fail)
    fn_switch(f, fail)
    if free == 1:
        mod_raise_type_msg(m, f, "NameError", "cannot access free variable '" + name + "' where it is not associated with a value in enclosing scope")
    else:
        mod_raise_type_msg(m, f, "UnboundLocalError", "cannot access local variable '" + name + "' where it is not associated with a value")
    fn_switch(f, ok)


def store_cell(m: IrMod, f: IrFn, cell: int, name: str, ty: str, v: int) -> None:
    if idx_in_list(name, f.checked_cells) < 0:
        e_index_set(m, f, cell, e_const_int(m, f, 0), v)
        return
    replace: int = fn_new_block(f, "cell.replace")
    first: int = fn_new_block(f, "cell.first")
    done: int = fn_new_block(f, "cell.done")
    e_branch(m, f, e_len(m, f, cell), replace, first)
    fn_switch(f, first)
    word: int = v
    if ty == IR_FLOAT:
        word = e_mov(m, f, v, IR_INT)
    kind: int = heap_arg_of(ty)
    if ty_union_domain(ty) == 1:
        kind = 2
    e_call_rt_void(m, f, "pa_list_append", [cell, word, e_const_int(m, f, kind)])
    e_jump(m, f, done)
    fn_switch(f, replace)
    e_index_set(m, f, cell, e_const_int(m, f, 0), v)
    e_jump(m, f, done)
    fn_switch(f, done)


def delete_cell(m: IrMod, f: IrFn, name: str) -> bool:
    pos: int = idx_in_list(name, f.cell_names)
    cell: int = -1
    free: int = 0
    if pos >= 0:
        cell = e_load_slot(m, f, f.cell_slots[pos], "list[" + f.cell_tys[pos] + "]")
    else:
        pos = idx_in_list(name, f.caps)
        if pos < 0:
            return False
        cell = env_cell(m, f, pos, f.cap_tys[pos])
        free = 1
    check_cell(m, f, cell, name, free)
    e_call_rt_void(m, f, "pa_list_del_index", [cell, e_const_int(m, f, 0)])
    return True


def zero_value(m: IrMod, f: IrFn, ty: str) -> int:
    # stage0 impl_util.cpp zero_value：int/bool/u64 -> 0，float -> 0.0，其余 None。
    if ty == IR_FLOAT:
        return e_const_float(m, f, 0.0)
    if ty == IR_INT or ty == IR_BOOL or ty == "u64":
        return e_const_int(m, f, 0)
    return e_const_none(m, f)


def emit_cells(m: IrMod, f: IrFn) -> None:
    # Parameters start bound. A possibly empty local starts with no element;
    # only proven bindings can use the original one-element placeholder.
    i: int = 0
    while i < len(f.cell_names):
        nm: str = f.cell_names[i]
        ty: str = f.cell_tys[i]
        cell_ty: str = "list[" + ty + "]"
        init: int = 0
        from_param: bool = False
        ps: int = fn_slot_find(f, nm)
        if idx_in_list(nm, f.pnames) >= 0 and ps >= 0:
            init = e_load_slot(m, f, ps, ty)
            from_param = True
        elif idx_in_list(nm, f.checked_cells) < 0:
            init = zero_value(m, f, ty)
        # unknown 域初值（object/Any 形参）也要按注册表补一份引用；
        # list.new 接管元素所有权，裸标量不需要。
        if from_param:
            if is_heap(ty) == 1:
                rc_inc(m, f, init)
            elif ty == "unknown" or ty_union_domain(ty) == 1:
                rc_inc_unknown(m, f, init)
        cell: int = -1
        if not from_param and idx_in_list(nm, f.checked_cells) >= 0:
            cell = e_list_new(m, f, [], cell_ty)
        else:
            cell = e_list_new(m, f, [init], cell_ty)
        rc_temp_push(m, f, cell)
        if fresh_take(f, cell) == 1:
            rc_temp_take(m, f, cell)
            f.rc_pushes -= 1
        old: int = e_load_slot(m, f, f.cell_slots[i], cell_ty)
        e_store_slot(m, f, f.cell_slots[i], cell)
        rc_dec(m, f, old)
        i += 1


def cell_read(m: IrMod, f: IrFn, i: int) -> int:
    ty: str = f.cell_tys[i]
    cell_ty: str = "list[" + ty + "]"
    base: int = e_load_slot(m, f, f.cell_slots[i], cell_ty)
    check_cell(m, f, base, f.cell_names[i], 0)
    idx: int = e_const_int(m, f, 0)
    return e_index_get(m, f, base, idx, ty)


def cell_write(m: IrMod, f: IrFn, i: int, v: int, vty: str) -> None:
    # stage0 impl_slots.cpp write_cell：coerce -> load cell -> retain_elem ->
    # index.set(cell, 0, v)（const 0 在 retain 之后发）。
    ty: str = f.cell_tys[i]
    cell_ty: str = "list[" + ty + "]"
    decl: int = 0
    if i >= 0 and i < len(f.cell_ann):
        decl = f.cell_ann[i]
    v = coerce_declared(m, f, v, vty, ty, decl)
    base: int = e_load_slot(m, f, f.cell_slots[i], cell_ty)
    # stage0 impl_rc.h retain_elem 只做 rc_inc（不 move_fresh/take）：临时栈那份
    # 引用留给语句水位 cleanup。unknown 域必须走注册表保守 retain（值可能是
    # 未装箱整数），否则 cell 里的 float 盒在语句 cleanup 后被释放（UAF）。
    if is_heap(ty) == 1:
        rc_inc(m, f, v)
    elif ty == "unknown" or ty_union_domain(ty) == 1:
        rc_inc_unknown(m, f, v)
    store_cell(m, f, base, f.cell_names[i], ty, v)


def env_cell(m: IrMod, f: IrFn, i: int, ty: str) -> int:
    env: int = e_load_slot(m, f, f.env_slot, "unknown")
    return e_field_get(m, f, env, 16 + 8 * i, "list[" + ty + "]")


def env_read(m: IrMod, f: IrFn, i: int) -> int:
    ty: str = f.cap_tys[i]
    c: int = env_cell(m, f, i, ty)
    if i < len(f.caps):
        check_cell(m, f, c, f.caps[i], 1)
    idx: int = e_const_int(m, f, 0)
    return e_index_get(m, f, c, idx, ty)


def env_write(m: IrMod, f: IrFn, i: int, v: int, vty: str) -> None:
    ty: str = f.cap_tys[i]
    decl: int = 0
    if i >= 0 and i < len(f.cap_ann):
        decl = f.cap_ann[i]
    v = coerce_declared(m, f, v, vty, ty, decl)
    c: int = env_cell(m, f, i, ty)
    if is_heap(ty) == 1:
        rc_inc(m, f, v)
    elif ty == "unknown" or ty_union_domain(ty) == 1:
        rc_inc_unknown(m, f, v)
    store_cell(m, f, c, f.caps[i], ty, v)


def emit_nested_bind(m: IrMod, f: IrFn, env: Env, n: Node, fidx: int, fty: str) -> None:
    # 嵌套 def：先编译被嵌套函数（stage0 在函数体降级到 def 语句时编译并 append
    # mod_.funcs），再在外层局部槽里绑定静态闭包（func.addr）或堆闭包
    # （func.code + pa_closure_new + env cell 填入）。
    nm: str = head_args(n.head)
    child: ChildCaps = next_child_caps(f)
    caps: list[str] = child.names
    captys: list[str] = child.tys
    capann: list[int] = child.ann
    fi: int = fn_find_at(m, nm, fidx)
    defaults: list[int] = nested_default_cells(m, f, env, fi, len(caps))
    compile_fn(m, n, fi, 1, caps, captys, capann, checked_captures(f, caps))
    f.value_defs[nm] = fi
    bind_nested_func(m, f, nm, fidx, fty, caps, defaults)


def bind_nested_func(m: IrMod, f: IrFn, nm: str, fidx: int, fty: str,
                     caps: list[str], defaults: list[int]) -> None:
    # 嵌套 def 在调用方局部/外层 cell 里的绑定（emit_nested_bind 的后半段；
    # 嵌套生成器编译完 resume+包装后走同一段）。
    cellpos: int = idx_in_list(nm, f.cell_names)
    static: int = 1 if len(caps) == 0 and m.funcs[fidx].env_slot < 0 else 0
    if cellpos >= 0 and static == 1:
        # 被捕获的嵌套函数名本身是外层 cell：绑定写 cell（不是 locals 槽）。
        fv0: int = e_func_addr(m, f, fidx, fty)
        cell_write(m, f, cellpos, fv0, fty)
        return
    s: int = fn_slot_find(f, nm)
    if s < 0:
        unsup("nested function slot missing: " + nm)
    ty2: str = f.slot_ty[s]
    if static == 1:
        fv: int = e_func_addr(m, f, fidx, fty)
        if is_heap(ty2):
            rc_inc(m, f, fv)
            old: int = e_load_slot(m, f, s, ty2)
            e_store_slot(m, f, s, fv)
            rc_dec(m, f, old)
        else:
            e_store_slot(m, f, s, fv)
        return
    code: int = fn_def(m, f, IR_INT, "func.code f" + str(fidx))
    ncap: int = e_const_int(m, f, len(caps) + len(defaults))
    cl: int = e_call_rt(m, f, "pa_closure_new", fty, [code, ncap])
    rc_temp_push(m, f, cl)
    if cellpos >= 0:
        cell_write(m, f, cellpos, cl, fty)
    else:
        rc_inc(m, f, cl)
        old2: int = e_load_slot(m, f, s, ty2)
        e_store_slot(m, f, s, cl)
        rc_dec(m, f, old2)
    i: int = 0
    while i < len(caps):
        ci: int = idx_in_list(caps[i], f.cell_names)
        cv: int = -1
        if ci >= 0:
            cv = e_load_slot(m, f, f.cell_slots[ci], "list[" + f.cell_tys[ci] + "]")
        else:
            outer: int = idx_in_list(caps[i], f.caps)
            if outer < 0 or f.env_slot < 0:
                unsup("closure capture of non-cell: " + caps[i])
            cv = env_cell(m, f, outer, f.cap_tys[outer])
        rc_inc(m, f, cv)
        e_field_set(m, f, cl, 16 + 8 * i, cv)
        i += 1
    for cell in defaults:
        rc_inc(m, f, cell)
        e_field_set(m, f, cl, 16 + 8 * i, cell)
        i += 1


def names_all_of(pn: list[str], hn: list[str]) -> list[str]:
    # 形参 + hoisted 名（stage0 typecheck 的局部名集合；捕获判定用）。
    out: list[str] = []
    i: int = 0
    while i < len(pn):
        out.append(pn[i])
        i += 1
    i = 0
    while i < len(hn):
        if idx_in_list(hn[i], out) < 0:
            out.append(hn[i])
        i += 1
    return out


def all_names(pn: list[str], hn: list[str]) -> list[str]:
    return names_all_of(pn, hn)


def prealloc_param_cells(f: IrFn, pn: list[str]) -> None:
    # 形参被捕获：cell 槽紧跟形参槽之后（stage0 add_param 的 cell slot）。
    i: int = 0
    while i < len(f.cell_names):
        if idx_in_list(f.cell_names[i], pn) >= 0:
            f.cell_slots.append(fn_slot_new(f, "list[" + f.cell_tys[i] + "]"))
        else:
            f.cell_slots.append(-1)
        i += 1


def alloc_local_slot(env: Env, f: IrFn, nm: str) -> None:
    # 局部槽分配：cell 名用 list[原类型] 槽（并回填 cell_slots）。
    ty: str = env.get(nm)
    ci2: int = idx_in_list(nm, f.cell_names)
    if ci2 >= 0:
        ty = "list[" + f.cell_tys[ci2] + "]"
    s2: int = fn_slot_new(f, ty)
    f.slot_names[s2] = nm
    if ci2 >= 0:
        f.cell_slots[ci2] = s2


def alloc_env_slot(f: IrFn, nested: int, legacy: int) -> None:
    # 有捕获的嵌套函数：env 槽最后分配（unknown；入口 %r10 写入、借用不释放）。
    if len(f.caps) > 0 or (nested == 1 and legacy == 0):
        f.env_slot = fn_slot_new(f, "unknown")
        f.borrow_slots.append(f.env_slot)


def capture_read(m: IrMod, f: IrFn, nm: str) -> int:
    # 名字读取：cell（本函数被捕获局部）/ env（本函数从外层捕获）→ vreg；否则 -1。
    ci: int = idx_in_list(nm, f.cell_names)
    if ci >= 0:
        return cell_read(m, f, ci)
    ci = idx_in_list(nm, f.caps)
    if ci >= 0:
        return env_read(m, f, ci)
    return -1


def capture_assign(m: IrMod, f: IrFn, nm: str, v: int, vty: str) -> bool:
    # 名字写入：cell/env 命中返回 1（已发射）；否则 0。
    ci: int = idx_in_list(nm, f.cell_names)
    if ci >= 0:
        cell_write(m, f, ci, v, vty)
        return True
    ci = idx_in_list(nm, f.caps)
    if ci >= 0:
        env_write(m, f, ci, v, vty)
        return True
    return False


def closure_setup(m: IrMod, f: IrFn, n: Node, nested: int, fi: int,
                  caps: list[str], captys: list[str], cap_ann: list[int]) -> None:
    # 嵌套 def 的自引用（stage0 st_->self_def 口径）+ 捕获 env 登记 +
    # 有捕获自递归闭包（stage0 把 self 放进 env[0]）fail-closed。
    nm: str = m.fn_names[fi - 1]
    if nested == 1:
        f.self_name = nm
        f.self_idx = m.fn_expected[fi - 1]
        f.self_fty = fn_fty(m, fi)
        f.value_defs[nm] = fi
    f.caps = caps
    f.cap_tys = captys
    f.cap_ann = cap_ann


def try_indirect_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                      cnm: str, fi: int) -> int:
    # 需要按函数值间接调用的三种情形：同名多 def（没有单一已知目标）、被捕获的
    # 函数值（cell/env 里的闭包）、有捕获的嵌套 def（调用点必须传闭包环境 r10）。
    # 第四种：装饰器重绑定（`f = d(f)`）后的名字——槽/全局里是包装函数值，
    # 直调原 def 会拿到装饰前的函数（静默错值）。签名不匹配时回退原口径。
    if decor_rebound_has(cnm):
        dty0: str = decor_value_ty_get(cnm)
        if dty0 != "" and dty0 != fn_fty(m, fi):
            tb0: int = reb_call_typed(m, f, env, n, fn0, dty0, fi)
            if tb0 != -2:
                return tb0
        rb: int = reb_call_value(m, f, env, n, fn0, cnm, fi)
        if rb != -2:
            return rb
    ind: int = 1 if cnm == f.self_name and f.env_slot >= 0 else 0
    if fn_name_count(m, cnm) > 1:
        ind = 1
    if idx_in_list(cnm, f.cell_names) >= 0 or idx_in_list(cnm, f.caps) >= 0:
        ind = 1
    if ind == 0:
        i: int = 0
        while i < len(f.child_caps):
            if f.child_caps[i].name == cnm and len(f.child_caps[i].names) > 0:
                ind = 1
            i += 1
    if ind == 0:
        return -2
    amb: list[Node] = maybe_grp(n, "args:")
    # 同名多 def：fn_find 只给最后一个 def，参数个数可能属于别的同名嵌套 def。
    # 按实参个数在**同名 def**里重新定目标；只有候选唯一且类型面一致时才采用，
    # 有歧义仍 fail-closed（不猜目标，避免静默错值）。
    fir: int = fi
    wamb: list[str] = m.fn_info[fir - 1].params
    if len(amb) != len(wamb):
        fir = same_name_arity(m, cnm, len(amb))
        if fir <= 0:
            unsup("call argument count mismatch: " + cnm)
        wamb = m.fn_info[fir - 1].params
    cale: int = gen_expr(m, f, env, fn0)
    avamb: list[int] = []
    atamb: list[str] = []
    i = 0
    while i < len(amb):
        atamb.append(expr_type(m, env, amb[i]))
        avamb.append(gen_expr(m, f, env, amb[i]))
        i += 1
    i = 0
    while i < len(amb):
        avamb[i] = coerce(m, f, avamb[i], atamb[i], wamb[i])
        i += 1
    rtya: str = m.fn_info[fir - 1].abi_return
    resa: int = pymod_call_value(m, f, cale, avamb, rtya)
    if is_heap(rtya):
        rc_temp_push(m, f, resa)
    return resa


def same_name_arity(m: IrMod, nm: str, nargs: int) -> int:
    # 同名 def 中实参个数匹配的那一个；候选多于一个时必须形参/返回类型完全一致
    # （等价于唯一目标），否则返回 -1（调用点继续 fail-closed）。
    hit: int = -1
    i: int = 0
    while i < len(m.fn_names):
        if m.fn_names[i] == nm and len(m.fn_info[i].params) == nargs:
            if hit < 0:
                hit = i + 1
            elif (not same_str_list(m.fn_info[i].params, m.fn_info[hit - 1].params) or
                    m.fn_info[i].abi_return != m.fn_info[hit - 1].abi_return):
                return -1
        i += 1
    return hit


def same_str_list(a: list[str], b: list[str]) -> bool:
    if len(a) != len(b):
        return False
    for i, item in enumerate(a):
        if item != b[i]:
            return False
    return True


def reb_call_value(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                   cnm: str, fi: int) -> int:
    # 装饰器重绑定调用：callee 从名字的槽/全局装载（重绑定后 = 包装函数值），
    # 位置实参按原 def 的形参类型 coerce，结果类型沿用原 def 的返回类型
    # （stage0 的包装函数与被装饰函数 ABI 同形）。实参个数/形态不匹配时返回 -2，
    # 交回原直调口径（不新增拒绝面）。
    bfi: int = ft_bind_fi(cnm)
    if bfi > 0:
        return gen_call_bind(m, f, env, n, fn0, bfi, cnm, 0, 1)
    amb: list[Node] = maybe_grp(n, "args:")
    wamb: list[str] = m.fn_info[fi - 1].params
    kws: list[Node] = maybe_grp(n, "keywords:")
    if kws:
        return -2
    # 实参个数必须与 ABI 形参同形（带默认值的包装函数调用点 stage0 也拒绝，
    # 见 21_decorator 之外的 `add(a, b=1)` 形态）；不同形交回原直调口径。
    if len(amb) != len(wamb):
        return -2
    # 名字必须真的装载得到一个变量（局部槽/捕获/模块全局）；否则回退原直调口径，
    # 不把「只是别处有同名赋值」的名字变成新的拒绝面。
    if (fn_slot_find(f, cnm) < 0 and gfind(m, cnm) < 0 and
            idx_in_list(cnm, f.cell_names) < 0 and idx_in_list(cnm, f.caps) < 0):
        return -2
    cale: int = gen_expr(m, f, env, fn0)
    avamb: list[int] = []
    atamb: list[str] = []
    i: int = 0
    while i < len(amb):
        atamb.append(expr_type(m, env, amb[i]))
        avamb.append(gen_expr(m, f, env, amb[i]))
        i += 1
    i = 0
    while i < len(amb):
        avamb[i] = coerce(m, f, avamb[i], atamb[i], wamb[i])
        i += 1
    rtyb: str = m.fn_info[fi - 1].abi_return
    resb: int = pymod_call_value(m, f, cale, avamb, rtyb)
    if is_heap(rtyb):
        rc_temp_push(m, f, resb)
    return resb


def hoist_add_name(nm: str, out: list[str]) -> None:
    for item in out:
        if item == nm:
            return
    out.append(nm)

DECOR_REBOUND: list[str] = []

# 函数值绑定名 → 定义体函数下标（`g = <lambda/def 引用>`）。函数值调用的
# 默认值/仅关键字默认值只能来自定义体，这里按名字登记（保守：只在 ABI 形参
# 与调用点静态类型同形时采用）。
FNVAL_DEF_N: list[str] = []
FNVAL_DEF_I: list[int] = []


def fnval_def_reset() -> None:
    while len(FNVAL_DEF_N) > 0:
        FNVAL_DEF_N.pop()
        FNVAL_DEF_I.pop()


def fnval_def_add(nm: str, fi: int) -> None:
    if nm == "" or fi <= 0:
        return
    i: int = 0
    while i < len(FNVAL_DEF_N):
        if FNVAL_DEF_N[i] == nm:
            return
        i += 1
    FNVAL_DEF_N.append(nm)
    FNVAL_DEF_I.append(fi)


def fnval_def_find(nm: str) -> int:
    i: int = 0
    while i < len(FNVAL_DEF_N):
        if FNVAL_DEF_N[i] == nm:
            return FNVAL_DEF_I[i]
        i += 1
    return -1


def decorator_apply_name(n: Node) -> str:
    # 装饰器应用：desugar_class.unknown_decorators 把
    #   @d1 @d2 def f(...) ...  改写成  f = d1(d2(f))
    # 其中每个调用都是 mk_call(d, [mk_name(fname)]) —— 合成 LABELED/Call，
    # func: Name(d) 且只有 1 个位置实参 Name(fname)。用户源码里的调用一律是
    # parser 产出的 CALL 节点，因此该形态只可能来自装饰器脱糖；返回被重绑定的
    # 函数名（'' = 不是装饰器形态）。
    if n.kind != "LABELED" or n.head != "Call":
        return ""
    fs: list[Node] = maybe_grp(n, "func:")
    if len(fs) != 1:
        return ""
    f: Node = fs[0]
    if not is_name_expr(f):
        return ""
    if head_args(f.head) == "":
        return ""
    ags: list[Node] = maybe_grp(n, "args:")
    if len(ags) != 1:
        return ""
    a: Node = ags[0]
    if not is_name_expr(a):
        return ""
    return head_args(a.head)


# 装饰器重绑定后的**值类型**（`f = d(f)` 里 RHS 的静态类型）。普通装饰器
# 包装签名与被装饰函数同形，沿用原 def 的 ABI 即可（口径）；但变参包装
# `def wrap(*args)` 的签名是 func(*T) -> R，调用点必须把实参打成 list[T] 再
# 传一个实参（stage0 typecheck 把被装饰名定型成包装函数签名后 bind_args 的
# 同一形态）。按模块生命周期登记，调用点查表。
DECOR_VALUE_TY_N: list[str] = []
DECOR_VALUE_TY_T: list[str] = []


def decor_value_ty_reset() -> None:
    while len(DECOR_VALUE_TY_N) > 0:
        DECOR_VALUE_TY_N.pop()
        DECOR_VALUE_TY_T.pop()


def decor_value_ty_set(nm: str, ty: str) -> None:
    i: int = 0
    while i < len(DECOR_VALUE_TY_N):
        if DECOR_VALUE_TY_N[i] == nm:
            DECOR_VALUE_TY_T[i] = ty
            return
        i += 1
    DECOR_VALUE_TY_N.append(nm)
    DECOR_VALUE_TY_T.append(ty)


def decor_value_ty_get(nm: str) -> str:
    i: int = 0
    while i < len(DECOR_VALUE_TY_N):
        if DECOR_VALUE_TY_N[i] == nm:
            return DECOR_VALUE_TY_T[i]
        i += 1
    return ""


def decor_apply_shape(n: Node) -> bool:
    # 脱糖合成的装饰器应用（LABELED/Call，唯一位置实参是 Name）。
    if n.kind != "LABELED" or n.head != "Call":
        return False
    ags: list[Node] = maybe_grp(n, "args:")
    if len(ags) != 1:
        return False
    if not is_name_expr(ags[0]):
        return False
    return True


def decor_rebound_ty_scan(m: IrMod, env: Env, stmts: list[Node]) -> None:
    # 在 setup_globals 之后、任何函数体降级之前登记每个 `f = <装饰器调用>`
    # 的值类型（后写覆盖前写 = 从下到上最外层装饰器的结果）。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED" and st.head == "Assign":
            tg: list[Node] = maybe_grp(st, "target:")
            vs: list[Node] = maybe_grp(st, "value:")
            if (len(tg) == 1 and len(vs) == 1 and tg[0].kind == "LEAF" and
                    tg[0].head[0:5] == "Name(" and decor_apply_shape(vs[0])):
                nm: str = head_args(tg[0].head)
                if decor_rebound_has(nm):
                    funcs: list[Node] = maybe_grp(vs[0], "func:")
                    if len(funcs) == 1 and funcs[0].head[0:5] == "Name(":
                        owner: int = fn_find(m, head_args(funcs[0].head))
                        target: int = fn_find(m, nm)
                        if owner > 0 and target > 0 and decorator_apply_name(vs[0]) == nm:
                            prior: int = m.decor_targets.get(owner, target)
                            m.decor_targets[owner] = target if prior == target else -1
                    ty: str = ""
                    try:
                        ty = expr_type(m, env, vs[0])
                    except ValueError:
                        ty = ""
                    if ty[0:5] == "func(":
                        decor_value_ty_set(nm, ty)
        elif k in ("IF", "WHILE", "FOR", "TRY", "WITH", "MATCH"):
            j: int = 0
            while j < len(st.groups):
                decor_rebound_ty_scan(m, env, st.groups[j].kids)
                j += 1
            decor_rebound_ty_scan(m, env, st.elsebody)
        i += 1


def reb_call_typed(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                   dty: str, fi: int) -> int:
    # 按装饰器结果的实际签名绑定调用实参（目前只放行「位置形参个数同形」与
    # 「纯 *args 变参包装」两种可证形态；其余交回原口径）。
    parts: list[str] = ty_func_parts(dty)
    if len(parts) < 2:
        return -2
    want: list[str] = parts[0:len(parts) - 1]
    ret: str = parts[len(parts) - 1]
    if len(maybe_grp(n, "keywords:")) > 0:
        return -2
    args: list[Node] = maybe_grp(n, "args:")
    i: int = 0
    while i < len(args):
        if args[i].kind == "BIN" and args[i].head == "Starred":
            return -2
        i += 1
    if len(want) == 1 and want[0] != "*" and want[0][0:1] == "*":
        et: str = want[0][1:len(want[0])]
        if et == "unknown":
            i = 0
            while i < len(args):
                if expr_type(m, env, args[i]) == IR_FLOAT:
                    return -2
                i += 1
        vals: list[int] = []
        tys: list[str] = []
        i = 0
        while i < len(args):
            at: str = expr_type(m, env, args[i])
            av: int = gen_expr(m, f, env, args[i])
            av = coerce(m, f, av, at, et)
            vals.append(av)
            tys.append(at)
            i += 1
        i = 0
        while i < len(vals):
            if is_heap(et) == 1:
                rc_inc(m, f, vals[i])
            elif et == "unknown":
                if is_heap(tys[i]) == 1:
                    rc_inc(m, f, vals[i])
                elif tys[i] == "unknown":
                    rc_inc_unknown(m, f, vals[i])
            i += 1
        lst: int = e_list_new(m, f, vals, "list[" + et + "]")
        rc_temp_push(m, f, lst)
        callee: int = gen_expr(m, f, env, fn0)
        res: int = pymod_call_value(m, f, callee, [lst], ret)
        if is_heap(ret) == 1:
            rc_temp_push(m, f, res)
        elif ret == "unknown":
            rc_temp_push_unknown(m, f, res)
        return res
    if len(want) != len(args):
        return -2
    callee2: int = gen_expr(m, f, env, fn0)
    avs: list[int] = []
    i = 0
    while i < len(args):
        at2: str = expr_type(m, env, args[i])
        av2: int = gen_expr(m, f, env, args[i])
        av2 = coerce(m, f, av2, at2, want[i])
        avs.append(av2)
        i += 1
    res2: int = pymod_call_value(m, f, callee2, avs, ret)
    if is_heap(ret) == 1:
        rc_temp_push(m, f, res2)
    elif ret == "unknown":
        rc_temp_push_unknown(m, f, res2)
    return res2


def decor_rebound_reset() -> None:
    # 每个模块编译前清空（precompute_funcs 入口调用）。
    DECOR_REBOUND.clear()


def decor_rebound_add(nm: str) -> None:
    if nm == "":
        return
    i: int = 0
    while i < len(DECOR_REBOUND):
        if DECOR_REBOUND[i] == nm:
            return
        i += 1
    DECOR_REBOUND.append(nm)


def decor_rebound_has(nm: str) -> bool:
    i: int = 0
    while i < len(DECOR_REBOUND):
        if DECOR_REBOUND[i] == nm:
            return True
        i += 1
    return False


def decor_rebound_target(m: IrMod, tg: Node) -> None:
    # 赋值为 NAME 且 NAME 同时是已扫描到的函数名 → 该名字在运行期是函数值变量
    # （stage0 typecheck 口径：被写的名字不再按直调目标处理——装饰器
    #  `f = d(f)` 只是其中一种来源）。
    if not is_name_expr(tg):
        return
    tn: str = head_args(tg.head)
    if tn == "":
        return
    if fn_find(m, tn) > 0:
        decor_rebound_add(tn)


def first_value_kid(st: Node) -> Node:
    vs: list[Node] = maybe_grp(st, "value:")
    if not vs:
        return Node()
    return vs[0]


def decor_fnval_bind(m: IrMod, tg: Node, val: Node) -> None:
    # `name = <函数名>`（lambda/嵌套 def 经脱糖后就是这条形态）→ 登记
    # name 的定义体下标，供函数值调用补默认值（形参同形校验在调用点做）。
    if not is_name_expr(tg):
        return
    if not is_name_expr(val):
        return
    tn: str = head_args(tg.head)
    vn: str = head_args(val.head)
    if tn == "" or vn == "":
        return
    fi: int = fn_find(m, vn)
    if fi <= 0:
        return
    fnval_def_add(tn, fi)


def decor_rebound_scan_stmt(m: IrMod, st: Node) -> None:
    # 扫描语句树，登记被赋值过的函数名（含装饰器脱糖的 `f = d(f)`）。
    # 嵌套 def 的体属于被嵌套函数自己，但其中的重绑定同样要登记（局部重绑定），
    # 所以 FUNCDEF 只跳过自身、继续扫 body。
    k: str = st.kind
    if k == "FUNCDEF":
        decor_rebound_scan_list(m, grp(st, "body:"))
        return
    if k == "LABELED":
        h: str = st.head
        if h == "Assign":
            j: int = 0
            while j < len(st.groups):
                if st.groups[j].label == "target:":
                    decor_rebound_target(m, st.groups[j].kids[0])
                    if len(st.groups[j].kids) == 1:
                        decor_fnval_bind(m, st.groups[j].kids[0],
                                         first_value_kid(st))
                j += 1
        elif h == "AnnAssign":
            decor_rebound_target(m, grp(st, "target:")[0])
            decor_fnval_bind(m, grp(st, "target:")[0], first_value_kid(st))
        elif h.startswith("AugAssign("):
            decor_rebound_target(m, grp(st, "target:")[0])
    elif k == "FOR":
        decor_rebound_target(m, grp(st, "target:")[0])
    j = 0
    while j < len(st.groups):
        decor_rebound_scan_list(m, st.groups[j].kids)
        j += 1
    decor_rebound_scan_list(m, st.elsebody)


def decor_rebound_scan_list(m: IrMod, stmts: list[Node]) -> None:
    i: int = 0
    while i < len(stmts):
        decor_rebound_scan_stmt(m, stmts[i])
        i += 1

def fnval_default_node(m: IrMod, fi: int, idx: int) -> Node:
    # 函数值调用补默认值取定义体 defaults/kw_defaults 的尾随规则
    # （desugar 合成的 lambda FUNCDEF 不带 parser 的 posd/kwd 标签，
    #  fn_meta 的默认标记在这里不可用；默认值本身仍在定义体上）。
    n: Node = m.fn_nodes[fi - 1]
    meta: list[int] = fn_meta(m, fi)
    npos: int = meta[0]
    nkw: int = meta[1]
    if idx < npos:
        nd: int = len(n.defaults)
        di: int = idx - (npos - nd)
        if di < 0 or di >= nd:
            return Node()
        return n.defaults[di]
    kj: int = idx - npos
    nkd: int = len(n.kw_defaults)
    ki: int = kj - (nkw - nkd)
    if ki < 0 or ki >= nkd:
        return Node()
    return n.kw_defaults[ki]

# ──@contextmanager（stage0 call_modules_cm 口径）───────────────────
# `@contextmanager def f(...) -> Y: ...` 在 def 点先绑定生成器函数值，再按
# stage0 lower.cpp 的装饰器链调用 `contextmanager(f)` 重绑定；被装饰后的名字
# 静态类型 = func(*unknown) -> _GeneratorContextManager（stage0 typecheck 的
# contextmanager_func_type），调用点把位置实参打包成 list[unknown]（*args ABI）。
CM_FI: list[int] = []
CM_NM: list[str] = []


def cm_reset() -> None:
    while len(CM_FI) > 0:
        CM_FI.pop()
        CM_NM.pop()


def cm_func_add(fi: int, nm: str) -> None:
    i: int = 0
    while i < len(CM_FI):
        if CM_FI[i] == fi:
            return
        i += 1
    CM_FI.append(fi)
    CM_NM.append(nm)


def cm_func_has(fi: int) -> int:
    i: int = 0
    while i < len(CM_FI):
        if CM_FI[i] == fi:
            return 1
        i += 1
    return 0


def cm_name_has(nm: str) -> bool:
    i: int = 0
    while i < len(CM_NM):
        if CM_NM[i] == nm:
            return True
        i += 1
    return False


def cm_wrap_ty() -> str:
    return "func(*unknown) -> _GeneratorContextManager"


def cm_dec_expr(d: Node) -> int:
    # contextlib.contextmanager：from contextlib import contextmanager 的裸名，
    # 或 import contextlib 后的模块属性。其它同名函数不算（pymod 表判定来源）。
    if is_name_expr(d):
        nm: str = head_args(d.head)
        fr: int = pymod_from_row(nm)
        if fr < 0:
            return 0
        if PY_FROM_MOD[fr] == "contextlib" and PY_FROM_MEM[fr] == "contextmanager":
            return 1
        return 0
    if is_attribute_expr(d):
        if d.head[11:len(d.head) - 1] != "contextmanager":
            return 0
        if pymod_node_module(d.kids[0]) == "contextlib":
            return 1
    return 0


def cm_dec_ok(fn: Node) -> int:
    ds: list[Node] = grp_all(fn, "decorator:")
    if len(ds) != 1:
        return 0
    return cm_dec_expr(ds[0])


def cm_dec_node(fn: Node) -> Node:
    ds: list[Node] = grp_all(fn, "decorator:")
    if len(ds) == 1:
        return ds[0]
    return Node()


def cm_apply(m: IrMod, f: IrFn, env: Env, n: Node, nm: str, gi: int, si: int) -> None:
    # def 点装饰器应用：callee 先求值（contextmanager 函数值），实参 = 刚绑定
    # 的生成器函数值；调用结果（包装闭包）重绑定到同名全局/局部槽。
    dec: Node = cm_dec_node(n)
    if dec.kind == "":
        unsup("contextmanager decorator shape: " + nm)
    wty: str = cm_wrap_ty()
    callee: int = gen_expr(m, f, env, dec)
    arg: int = -1
    if gi >= 0:
        arg = e_load_global(m, f, gi, wty)
    else:
        arg = e_load_slot(m, f, si, wty)
    res: int = pymod_call_value(m, f, callee, [arg], wty)
    rc_temp_push(m, f, res)
    if gi >= 0:
        store_global_src(m, f, gi, res, wty)
        return
    ty2: str = f.slot_ty[si]
    rc_inc(m, f, res)
    old: int = e_load_slot(m, f, si, ty2)
    e_store_slot(m, f, si, res)
    rc_dec(m, f, old)


def gen_cm_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    # 被 @contextmanager 重绑定后的名字调用：位置实参按 *args 打包成
    # list[unknown]（stage0 bind_args 的 vararg_list），返回包装类实例。
    if call_has_keywords(n) == 1:
        unsup("contextmanager call keyword argument")
    rty: str = "_GeneratorContextManager"
    callee: int = gen_expr(m, f, env, fn0)
    args: list[Node] = maybe_grp(n, "args:")
    vlist: int = -1
    i: int = 0
    while i < len(args):
        a: Node = args[i]
        if a.kind == "BIN" and a.head == "Starred":
            unsup("contextmanager call *args")
        at: str = expr_type(m, env, a)
        av: int = gen_expr(m, f, env, a)
        vlist = pymod_va_arg(m, f, vlist, av, at, "unknown")
        i += 1
    if vlist < 0:
        vlist = pymod_va_empty(m, f, "unknown")
    res: int = pymod_call_value(m, f, callee, [vlist], rty)
    if is_heap(rty) == 1:
        rc_temp_push(m, f, res)
    return res
