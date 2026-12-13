# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_closure.py —— R56 新增段（T-COV-2：嵌套函数/闭包子集）。
# 顺序契约：lower_gen2.py → lower_closure.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# R56 T-COV-2：嵌套函数 + 堆闭包（cell）子集。
#
# stage0 口径（src/lower/lower.cpp compute_closure_meta + lower_funcdef、
# src/lower/impl_util.cpp create_cells、impl_slots.cpp read_cell/write_cell/read_env、
# impl_inline.cpp cell_for_capture）：
#   * 被任何子孙函数引用的外层局部名 -> cell（单元素 list，元素=原类型；槽类型
#     list[T]）；创建顺序与 env 顺序都按**名字字典序**（stage0 std::set）。
#   * 嵌套 def 有捕获时：func.code + pa_closure_new(code, ncap) + 每个 env 项
#     field.set closure+16+8*i = cell（rc_inc）。
#   * 嵌套函数体内 env 读取：load env 槽（unknown，入口由 %r10 写入）→
#     field.get +16+8*i → index.get[0]；env 槽是本函数最后一个槽。
#   * cell 读/写：load cell 槽 → index.get/set[0]；写时按堆元素 retain。
# 未建模（fail-closed）：跨两层捕获、有捕获且自递归的闭包、方法内嵌套 def。


def idx_in_list(nm: str, names: list[str]) -> int:
    i: int = 0
    while i < len(names):
        if names[i] == nm:
            return i
        i += 1
    return -1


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
        elif k == "IF" or k == "WHILE" or k == "FOR" or k == "TRY" or k == "WITH":
            j: int = 0
            while j < len(st.groups):
                child_defs(st.groups[j].kids, out)
                j += 1
            child_defs(st.elsebody, out)
        i += 1


def def_local_names(n: Node) -> list[str]:
    out: list[str] = []
    pn: list[str] = arg_pos_params(n)
    i: int = 0
    while i < len(pn):
        out.append(pn[i])
        i += 1
    hoist_collect(grp(n, "body:"), out)
    return out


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
        cap_stmt_names_list(grp(g, "body:"), refs)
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
                unsup("closure capture across two levels: " + nm)
            j += 1
        caps = sort_uniq(caps)
        tys: list[str] = []
        j = 0
        while j < len(caps):
            tys.append(env.get(caps[j]))
            if idx_in_list(caps[j], cells) < 0:
                cells.append(caps[j])
            j += 1
        f.child_names.append(gname)
        f.child_cap_names.append(caps)
        f.child_cap_tys.append(tys)
        i += 1
    f.cell_names = sort_uniq(cells)
    f.cell_tys = []
    i = 0
    while i < len(f.cell_names):
        f.cell_tys.append(env.get(f.cell_names[i]))
        i += 1


def zero_value(m: IrMod, f: IrFn, ty: str) -> int:
    # stage0 impl_util.cpp zero_value：int/bool/u64 -> 0，float -> 0.0，其余 None。
    if ty == IR_FLOAT:
        return e_const_float(m, f, 0.0)
    if ty == IR_INT or ty == IR_BOOL or ty == "u64":
        return e_const_int(m, f, 0)
    return e_const_none(m, f)


def emit_cells(m: IrMod, f: IrFn) -> None:
    # stage0 impl_util.cpp create_cells：每个 cell = 单元素 list；初值 = 形参值
    # 或类型零值；堆元素 retain 后 list.new；再按 fresh 堆值写槽口径落槽。
    i: int = 0
    while i < len(f.cell_names):
        nm: str = f.cell_names[i]
        ty: str = f.cell_tys[i]
        cell_ty: str = "list[" + ty + "]"
        init: int = 0
        from_param: int = 0
        ps: int = fn_slot_find(f, nm)
        if idx_in_list(nm, f.pnames) >= 0 and ps >= 0:
            init = e_load_slot(m, f, ps, ty)
            from_param = 1
        else:
            init = zero_value(m, f, ty)
        if from_param == 1 and is_heap(ty):
            rc_inc(m, f, init)
        cell: int = e_list_new(m, f, [init], cell_ty)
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
    idx: int = e_const_int(m, f, 0)
    return e_index_get(m, f, base, idx, ty)


def cell_write(m: IrMod, f: IrFn, i: int, v: int, vty: str) -> None:
    # stage0 impl_slots.cpp write_cell：coerce -> load cell -> retain_elem ->
    # index.set(cell, 0, v)（const 0 在 retain 之后发）。
    ty: str = f.cell_tys[i]
    cell_ty: str = "list[" + ty + "]"
    v = coerce(m, f, v, vty, ty)
    base: int = e_load_slot(m, f, f.cell_slots[i], cell_ty)
    # stage0 impl_rc.h retain_elem 只做 rc_inc（不 move_fresh/take）：临时栈那份
    # 引用留给语句水位 cleanup。
    if is_heap(ty):
        rc_inc(m, f, v)
    idx: int = e_const_int(m, f, 0)
    e_index_set(m, f, base, idx, v)


def env_cell(m: IrMod, f: IrFn, i: int, ty: str) -> int:
    env: int = e_load_slot(m, f, f.env_slot, "unknown")
    return e_field_get(m, f, env, 16 + 8 * i, "list[" + ty + "]")


def env_read(m: IrMod, f: IrFn, i: int) -> int:
    ty: str = f.cap_tys[i]
    c: int = env_cell(m, f, i, ty)
    idx: int = e_const_int(m, f, 0)
    return e_index_get(m, f, c, idx, ty)


def env_write(m: IrMod, f: IrFn, i: int, v: int, vty: str) -> None:
    ty: str = f.cap_tys[i]
    v = coerce(m, f, v, vty, ty)
    c: int = env_cell(m, f, i, ty)
    if is_heap(ty):
        rc_inc(m, f, v)
    idx: int = e_const_int(m, f, 0)
    e_index_set(m, f, c, idx, v)


def emit_nested_bind(m: IrMod, f: IrFn, n: Node, fidx: int, fty: str) -> None:
    # 嵌套 def：先编译被嵌套函数（stage0 在函数体降级到 def 语句时编译并 append
    # mod_.funcs），再在外层局部槽里绑定静态闭包（func.addr）或堆闭包
    # （func.code + pa_closure_new + env cell 填入）。
    if f.is_method == 1:
        unsup("nested function definition in method")
    nm: str = head_args(n.head)
    ck: int = f.child_cap_cur
    f.child_cap_cur = ck + 1
    caps: list[str] = []
    captys: list[str] = []
    if ck >= 0 and ck < len(f.child_cap_names):
        caps = f.child_cap_names[ck]
        captys = f.child_cap_tys[ck]
    if len(caps) > 0 and f.env_slot >= 0:
        unsup("nested def inside closure function")
    compile_fn(m, n, fn_find_at(m, nm, fidx), 1, caps, captys)
    bind_nested_func(m, f, nm, fidx, fty, caps)


def bind_nested_func(m: IrMod, f: IrFn, nm: str, fidx: int, fty: str,
                     caps: list[str]) -> None:
    # R79：嵌套 def 在调用方局部/外层 cell 里的绑定（emit_nested_bind 的后半段；
    # 嵌套生成器编译完 resume+包装后走同一段）。
    cellpos: int = idx_in_list(nm, f.cell_names)
    if cellpos >= 0 and len(caps) == 0:
        # 被捕获的嵌套函数名本身是外层 cell：绑定写 cell（不是 locals 槽）。
        fv0: int = e_func_addr(m, f, fidx, fty)
        cell_write(m, f, cellpos, fv0, fty)
        return
    s: int = fn_slot_find(f, nm)
    if s < 0:
        unsup("nested function slot missing: " + nm)
    ty2: str = f.slot_ty[s]
    if len(caps) == 0:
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
    ncap: int = e_const_int(m, f, len(caps))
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
        if ci < 0:
            unsup("closure capture of non-cell: " + caps[i])
        cty: str = f.cell_tys[ci]
        cv: int = e_load_slot(m, f, f.cell_slots[ci], "list[" + cty + "]")
        rc_inc(m, f, cv)
        e_field_set(m, f, cl, 16 + 8 * i, cv)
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


def alloc_env_slot(f: IrFn) -> None:
    # 有捕获的嵌套函数：env 槽最后分配（unknown；入口 %r10 写入、借用不释放）。
    if len(f.caps) > 0:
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


def capture_assign(m: IrMod, f: IrFn, nm: str, v: int, vty: str) -> int:
    # 名字写入：cell/env 命中返回 1（已发射）；否则 0。
    ci: int = idx_in_list(nm, f.cell_names)
    if ci >= 0:
        cell_write(m, f, ci, v, vty)
        return 1
    ci = idx_in_list(nm, f.caps)
    if ci >= 0:
        env_write(m, f, ci, v, vty)
        return 1
    return 0


def closure_setup(m: IrMod, f: IrFn, n: Node, nested: int, fi: int,
                  caps: list[str], captys: list[str]) -> None:
    # 嵌套 def 的自引用（stage0 st_->self_def 口径）+ 捕获 env 登记 +
    # 有捕获自递归闭包（stage0 把 self 放进 env[0]）fail-closed。
    nm: str = m.fn_names[fi - 1]
    if nested == 1:
        f.self_name = nm
        f.self_idx = m.fn_expected[fi - 1]
        f.self_fty = fn_fty(m, fi)
    f.caps = caps
    f.cap_tys = captys
    if len(f.caps) > 0:
        refs0: list[str] = []
        cap_stmt_names_list(grp(n, "body:"), refs0)
        if idx_in_list(nm, refs0) >= 0:
            unsup("self-recursive closure with captures")


def try_indirect_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                      cnm: str, fi: int) -> int:
    # 需要按函数值间接调用的三种情形：同名多 def（没有单一已知目标）、被捕获的
    # 函数值（cell/env 里的闭包）、有捕获的嵌套 def（调用点必须传闭包环境 r10）。
    ind: int = 0
    if fn_name_count(m, cnm) > 1:
        ind = 1
    if idx_in_list(cnm, f.cell_names) >= 0 or idx_in_list(cnm, f.caps) >= 0:
        ind = 1
    if ind == 0:
        i: int = 0
        while i < len(f.child_names):
            if f.child_names[i] == cnm and len(f.child_cap_names[i]) > 0:
                ind = 1
            i += 1
    if ind == 0:
        return -2
    amb: list[Node] = maybe_grp(n, "args:")
    wamb: list[str] = m.fn_params[fi - 1]
    if len(amb) != len(wamb):
        unsup("call argument count mismatch: " + cnm)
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
    rtya: str = m.fn_rets[fi - 1]
    resa: int = pymod_call_value(m, f, cale, avamb, rtya)
    if is_heap(rtya):
        rc_temp_push(m, f, resa)
    return resa


def hoist_add_name(nm: str, out: list[str]) -> None:
    i: int = 0
    while i < len(out):
        if out[i] == nm:
            return
        i += 1
    out.append(nm)
