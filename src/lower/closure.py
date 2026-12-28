# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# Declaration pass records free names of nested functions; cells are allocated
# after outer local types converge. Closures store cell refs in sorted name order;
# the env slot is received at function entry, matching the caller layout.


def sort_uniq(names: list[str]) -> list[str]:
    # Produce a deterministic environment order independent of hash iteration order.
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
    # Statement order: recurse into labeled groups; nested def bodies are skipped (owned by the nested function).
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
    # Directly nested defs (including inside if/while/for/try/with; not into def/class bodies).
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
    # Nested def locals include the full ABI parameter surface (*args/**kwargs names are locals;
    # contextlib helper(*args) must participate in capture analysis by name).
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


def child_free_names(m: IrMod, child: Node) -> list[str]:
    fi: int = inf_fn_find_node(m, child)
    if fi > 0 and m.fn_nodes[fi - 1] is child:
        return m.fn_info[fi - 1].free_names
    # A synthetic function can be created after the declaration pass.
    refs: list[str] = []
    nested_free_names(child, refs)
    return refs


def compute_child_caps(m: IrMod, env: Env, pnames: list[str], body: list[Node], f: BodyPlan) -> None:
    # Per direct nested def: env (names captured from this function, sorted) plus this function's cell set.
    kids: list[Node] = []
    child_defs(body, kids)
    cells: list[str] = []
    i: int = 0
    while i < len(kids):
        g: Node = kids[i]
        refs: list[str] = child_free_names(m, g)
        caps: list[str] = []
        j: int = 0
        gname: str = head_args(g.head)
        while j < len(refs):
            nm: str = refs[j]
            # Self-reference binds to the closure itself; no parent cell is created for it.
            if idx_in_list(nm, pnames) >= 0 and nm != gname:
                caps.append(nm)
            elif closure_index(nm, f.captures) >= 0:
                caps.append(nm)
            j += 1
        caps = sort_uniq(caps)
        entries: list[ClosureEntry] = []
        for name in caps:
            outer: int = closure_index(name, f.captures)
            ann: int = 1 if env_ann_has(env, name) else 0
            if outer >= 0 and ann == 0:
                ann = f.captures[outer].annotated
            entries.append(ClosureEntry(name, env.get(name), ann))
            if outer < 0 and name not in cells:
                cells.append(name)
        f.child_caps.append(ChildCaps(gname, entries))
        i += 1
    f.cells.clear()
    for local in sort_uniq(cells):
        annotated: int = 1 if env_ann_has(env, local) else 0
        f.cells.append(ClosureEntry(local, env.get(local), annotated))
        if cell_needs_check(body, f, local):
            f.checked_cells.append(local)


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


def cell_needs_check(body: list[Node], f: BodyPlan, name: str) -> bool:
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


def checked_captures(f: IrFn, caps: list[ClosureEntry]) -> list[str]:
    out: list[str] = []
    for entry in caps:
        if entry.name in f.checked_cells:
            out.append(entry.name)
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
    kind: int = heap_arg_of(m.imports, ty)
    if ty_union_domain(ty) == 1:
        kind = 2
    e_call_rt_void(m, f, "pa_list_append", [cell, word, e_const_int(m, f, kind)])
    e_jump(m, f, done)
    fn_switch(f, replace)
    e_index_set(m, f, cell, e_const_int(m, f, 0), v)
    e_jump(m, f, done)
    fn_switch(f, done)


def delete_cell(m: IrMod, f: IrFn, name: str) -> bool:
    pos: int = closure_index(name, f.cells)
    cell: int = -1
    free: int = 0
    if pos >= 0:
        cell = e_load_slot(m, f, f.cells[pos].slot, "list[" + f.cells[pos].ty + "]")
    else:
        pos = closure_index(name, f.captures)
        if pos < 0:
            return False
        cell = env_cell(m, f, pos, f.captures[pos].ty)
        free = 1
    check_cell(m, f, cell, name, free)
    e_call_rt_void(m, f, "pa_list_del_index", [cell, e_const_int(m, f, 0)])
    return True


def zero_value(m: IrMod, f: IrFn, ty: str) -> int:
    # Unbound slots are zeroed by storage kind.
    if ty == IR_FLOAT:
        return e_const_float(m, f, 0.0)
    if ty == IR_INT or ty == IR_BOOL or ty == "u64":
        return e_const_int(m, f, 0)
    return e_const_none(m, f)


def emit_cells(m: IrMod, f: IrFn) -> None:
    # Parameters start bound. A possibly empty local starts with no element;
    # only proven bindings can use the original one-element placeholder.
    i: int = 0
    while i < len(f.cells):
        nm: str = f.cells[i].name
        ty: str = f.cells[i].ty
        cell_ty: str = "list[" + ty + "]"
        init: int = 0
        from_param: bool = False
        ps: int = fn_slot_find(f, nm)
        if idx_in_list(nm, f.pnames) >= 0 and ps >= 0:
            init = e_load_slot(m, f, ps, ty)
            from_param = True
        elif idx_in_list(nm, f.checked_cells) < 0:
            init = zero_value(m, f, ty)
        # Unknown-domain initial values (object/Any params) also get a registry retain;
        # list.new takes element ownership, bare scalars need none.
        if from_param:
            if is_heap(m.imports, ty) == 1:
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
        old: int = e_load_slot(m, f, f.cells[i].slot, cell_ty)
        e_store_slot(m, f, f.cells[i].slot, cell)
        rc_dec(m, f, old)
        i += 1


def cell_read(m: IrMod, f: IrFn, i: int) -> int:
    ty: str = f.cells[i].ty
    cell_ty: str = "list[" + ty + "]"
    base: int = e_load_slot(m, f, f.cells[i].slot, cell_ty)
    check_cell(m, f, base, f.cells[i].name, 0)
    idx: int = e_const_int(m, f, 0)
    return e_index_get(m, f, base, idx, ty)


def cell_write(m: IrMod, f: IrFn, i: int, v: int, vty: str) -> None:
    # Coerce and retain the new value before rewriting cell element 0.
    ty: str = f.cells[i].ty
    cell_ty: str = "list[" + ty + "]"
    decl: int = 0
    if i >= 0 and i < len(f.cells):
        decl = f.cells[i].annotated
    v = coerce_declared(m, f, v, vty, ty, decl)
    base: int = e_load_slot(m, f, f.cells[i].slot, cell_ty)
    # retain_elem only does rc_inc (no move_fresh/take): the temp-stack reference
    # is left for statement-level cleanup. Unknown domain uses conservative registry
    # retain (value may be an unboxed int); otherwise a boxed float in the cell is freed (UAF).
    if is_heap(m.imports, ty) == 1:
        rc_inc(m, f, v)
    elif ty == "unknown" or ty_union_domain(ty) == 1:
        rc_inc_unknown(m, f, v)
    store_cell(m, f, base, f.cells[i].name, ty, v)


def env_cell(m: IrMod, f: IrFn, i: int, ty: str) -> int:
    env: int = e_load_slot(m, f, f.env_slot, "unknown")
    return e_field_get(m, f, env, 16 + 8 * i, "list[" + ty + "]")


def env_read(m: IrMod, f: IrFn, i: int) -> int:
    ty: str = f.captures[i].ty
    c: int = env_cell(m, f, i, ty)
    if i < len(f.captures):
        check_cell(m, f, c, f.captures[i].name, 1)
    idx: int = e_const_int(m, f, 0)
    return e_index_get(m, f, c, idx, ty)


def env_write(m: IrMod, f: IrFn, i: int, v: int, vty: str) -> None:
    ty: str = f.captures[i].ty
    decl: int = 0
    if i >= 0 and i < len(f.captures):
        decl = f.captures[i].annotated
    v = coerce_declared(m, f, v, vty, ty, decl)
    c: int = env_cell(m, f, i, ty)
    if is_heap(m.imports, ty) == 1:
        rc_inc(m, f, v)
    elif ty == "unknown" or ty_union_domain(ty) == 1:
        rc_inc_unknown(m, f, v)
    store_cell(m, f, c, f.captures[i].name, ty, v)


def emit_nested_bind(m: IrMod, f: IrFn, env: Env, n: Node, fidx: int, fty: str) -> None:
    # Nested def: compile the nested function first (at the def statement, append to
    # mod_.funcs), then bind a static closure (func.addr) or heap closure
    # (func.code + pa_closure_new + env cell fill) in the outer local slot.
    nm: str = head_args(n.head)
    child: ChildCaps = next_child_caps(f)
    caps: list[ClosureEntry] = child.entries
    fi: int = fn_find_at(m, nm, fidx)
    defaults: list[int] = nested_default_cells(m, f, env, fi, len(caps))
    compile_fn(m, n, fi, 1, caps, checked_captures(f, caps))
    f.value_defs[nm] = fi
    bind_nested_func(m, f, nm, fidx, fty, caps, defaults)


def bind_nested_func(m: IrMod, f: IrFn, nm: str, fidx: int, fty: str,
                     caps: list[ClosureEntry], defaults: list[int]) -> None:
    # Binding of a nested def into the caller local / outer cell (second half of emit_nested_bind;
    # nested generators use the same path after compiling resume+wrapper).
    cellpos: int = closure_index(nm, f.cells)
    static: int = 1 if len(caps) == 0 and m.funcs[fidx].env_slot < 0 else 0
    if cellpos >= 0 and static == 1:
        # A captured nested function name is itself an outer cell: bind by writing the cell, not the locals slot.
        fv0: int = e_func_addr(m, f, fidx, fty)
        cell_write(m, f, cellpos, fv0, fty)
        return
    s: int = fn_slot_find(f, nm)
    if s < 0:
        unsup("nested function slot missing: " + nm)
    ty2: str = f.slot_ty[s]
    if static == 1:
        fv: int = e_func_addr(m, f, fidx, fty)
        if is_heap(m.imports, ty2):
            rc_inc(m, f, fv)
            old: int = e_load_slot(m, f, s, ty2)
            e_store_slot(m, f, s, fv)
            rc_dec(m, f, old)
        else:
            e_store_slot(m, f, s, fv)
        return
    code: int = builder_def(m, f, IR_INT, rec_reference("func.code", fidx))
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
        ci: int = closure_index(caps[i].name, f.cells)
        cv: int = -1
        if ci >= 0:
            cv = e_load_slot(m, f, f.cells[ci].slot, "list[" + f.cells[ci].ty + "]")
        else:
            outer: int = closure_index(caps[i].name, f.captures)
            if outer < 0 or f.env_slot < 0:
                unsup("closure capture of non-cell: " + caps[i].name)
            cv = env_cell(m, f, outer, f.captures[outer].ty)
        rc_inc(m, f, cv)
        e_field_set(m, f, cl, 16 + 8 * i, cv)
        i += 1
    for cell in defaults:
        rc_inc(m, f, cell)
        e_field_set(m, f, cl, 16 + 8 * i, cell)
        i += 1


def emit_lambda_value(m: IrMod, f: IrFn, env: Env, nm: str) -> int:
    # Create the closure at the lambda expression site: evaluate defaults and capture
    # the current cell/env values now, instead of at the hoisted declaration statement.
    fi: int = f.lambda_fis.get(nm, 0)
    if fi <= 0:
        unsup("lambda declaration missing: " + nm)
    fty: str = fn_fty(m, fi)
    fidx: int = m.fn_expected[fi - 1]
    if f.idx == 0:
        init_defaults(m, f, env, fi, m.fn_nodes[fi - 1])
        fv: int = e_func_addr(m, f, fidx, fty)
        gi: int = gfind(m, nm)
        if gi < 0:
            unsup("function global not found: " + nm)
        store_global(m, f, gi, fv)
        return e_load_global(m, f, gi, fty)
    caps: list[ClosureEntry] = f.lambda_caps.get(fi, [])
    defaults: list[int] = nested_default_cells(m, f, env, fi, len(caps))
    bind_nested_func(m, f, nm, fidx, fty, caps, defaults)
    cellpos: int = closure_index(nm, f.cells)
    if cellpos >= 0:
        cv: int = cell_read(m, f, cellpos)
        return optional_read(m, f, env, nm, cv, fn_vty(f, cv))
    s: int = fn_slot_find(f, nm)
    if s < 0:
        unsup("nested function slot missing: " + nm)
    st_ld: str = f.slot_ty[s]
    lv: int = local_read(m, f, s, st_ld)
    return optional_read(m, f, env, nm, lv, st_ld)

def names_all_of(pn: list[str], hn: list[str]) -> list[str]:
    # Params plus hoisted names (local name set used for capture analysis).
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
    # Captured params: the cell slot follows the parameter slots.
    for entry in f.cells:
        if entry.name in pn:
            entry.slot = fn_slot_new(f, "list[" + entry.ty + "]")


def alloc_local_slot(env: Env, f: IrFn, nm: str) -> None:
    # Local slot allocation: cell names use a list[original type] slot (and backfill cell_slots).
    ty: str = env.get(nm)
    ci2: int = closure_index(nm, f.cells)
    if ci2 >= 0:
        ty = "list[" + f.cells[ci2].ty + "]"
    s2: int = fn_slot_new(f, ty)
    f.slot_names[s2] = nm
    if ci2 >= 0:
        f.cells[ci2].slot = s2


def alloc_env_slot(f: IrFn, nested: int, bind_defaults: bool) -> None:
    # Nested function with captures: env slot is allocated last (unknown; %r10 written at entry, borrowed and not released).
    if len(f.captures) > 0 or (nested == 1 and bind_defaults):
        f.env_slot = fn_slot_new(f, "unknown")
        f.ownership.borrow(f.env_slot)


def capture_read(m: IrMod, f: IrFn, nm: str) -> int:
    # Name read: cell (captured local of this function) / env (captured from outer) -> vreg; else -1.
    ci: int = closure_index(nm, f.cells)
    if ci >= 0:
        return cell_read(m, f, ci)
    ci = closure_index(nm, f.captures)
    if ci >= 0:
        return env_read(m, f, ci)
    return -1


def capture_assign(m: IrMod, f: IrFn, nm: str, v: int, vty: str) -> bool:
    # Name write: returns 1 if cell/env hit (emitted); else 0.
    ci: int = closure_index(nm, f.cells)
    if ci >= 0:
        cell_write(m, f, ci, v, vty)
        return True
    ci = closure_index(nm, f.captures)
    if ci >= 0:
        env_write(m, f, ci, v, vty)
        return True
    return False


def closure_setup(m: IrMod, f: IrFn, n: Node, nested: int, fi: int,
                  caps: list[ClosureEntry]) -> None:
    # Nested def self-reference plus capture env registration;
    # self-recursive closures with captures are rejected (fail-closed).
    nm: str = m.fn_names[fi - 1]
    if nested == 1:
        f.self_name = nm
        f.self_idx = m.fn_expected[fi - 1]
        f.self_fty = fn_fty(m, fi)
        f.value_defs[nm] = fi
    f.captures = caps


def try_indirect_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                      cnm: str, fi: int) -> int:
    # Three cases need an indirect function-value call: multiple same-name defs (no single
    # known target), captured function values (closures in cell/env), and nested defs with
    # captures (call site must pass closure env r10). Fourth: decorator-rebound names
    # (`f = d(f)`) whose slot/global holds the wrapper; a direct call would hit the
    # undecorated function (silent wrong value). Fall back on signature mismatch.
    if decor_rebound_has(m, cnm):
        dty0: str = decor_value_ty_get(m, cnm)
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
    if closure_index(cnm, f.cells) >= 0 or closure_index(cnm, f.captures) >= 0:
        ind = 1
    if ind == 0:
        i: int = 0
        while i < len(f.child_caps):
            if f.child_caps[i].name == cnm and len(f.child_caps[i].entries) > 0:
                ind = 1
            i += 1
    if ind == 0:
        return -2
    amb: list[Node] = maybe_grp(n, "args:")
    # Multiple same-name defs: fn_find returns only the last def, and arity may belong to
    # another same-name nested def. Retarget by argument count among same-name defs; adopt
    # only when the candidate is unique and its type surface matches; otherwise fail-closed.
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
        avamb[i] = bind_value_arg(m, f, env, amb[i], avamb[i], atamb[i], wamb[i])
        i += 1
    rtya: str = m.fn_info[fir - 1].abi_return
    resa: int = pymod_call_value(m, f, cale, avamb, rtya)
    if is_heap(m.imports, rtya):
        rc_temp_push(m, f, resa)
    return resa


def same_name_arity(m: IrMod, nm: str, nargs: int) -> int:
    # The same-name def matching arity; with multiple candidates, param/return types must
    # match exactly (equivalent to a unique target), otherwise return -1 (caller fail-closed).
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
    # Decorator-rebound call: callee is loaded from the name's slot/global (wrapper value
    # after rebinding); positional args coerce to the original def's param types, result
    # uses the original def's return type (wrapper shares the ABI). On arity/shape
    # mismatch return -2 to the original direct-call path (no new rejection surface).
    bfi: int = ft_bind_fi(m.imports, cnm)
    if bfi > 0:
        return gen_call_bind(m, f, env, n, fn0, bfi, cnm, 0, 1)
    amb: list[Node] = maybe_grp(n, "args:")
    wamb: list[str] = m.fn_info[fi - 1].params
    kws: list[Node] = maybe_grp(n, "keywords:")
    if kws:
        return -2
    # Arity must match the ABI params (wrapper calls with defaults such as `add(a, b=1)`
    # are also rejected); different shapes return to the original direct-call path.
    if len(amb) != len(wamb):
        return -2
    # The name must actually load a variable (local slot/capture/module global); otherwise
    # fall back to the original path and do not add new rejection cases.
    if (fn_slot_find(f, cnm) < 0 and gfind(m, cnm) < 0 and
            closure_index(cnm, f.cells) < 0 and closure_index(cnm, f.captures) < 0):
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
        avamb[i] = bind_value_arg(m, f, env, amb[i], avamb[i], atamb[i], wamb[i])
        i += 1
    rtyb: str = m.fn_info[fi - 1].abi_return
    resb: int = pymod_call_value(m, f, cale, avamb, rtyb)
    if is_heap(m.imports, rtyb):
        rc_temp_push(m, f, resb)
    return resb


def hoist_add_name(nm: str, out: list[str]) -> None:
    for item in out:
        if item == nm:
            return
    out.append(nm)

# Function-value binding name -> defining function index (`g = <lambda/def ref>`).
# Defaults/kw defaults of a function-value call come only from the defining body;
# registered by name (conservative: only when ABI params match static types).
def fnval_def_reset(m: IrMod) -> None:
    m.fn_defaults.clear()


def fnval_def_add(m: IrMod, nm: str, fi: int) -> None:
    if nm != "" and fi > 0 and nm not in m.fn_defaults:
        m.fn_defaults[nm] = fi


def fnval_def_find(m: IrMod, nm: str) -> int:
    return m.fn_defaults.get(nm, -1)


def decorator_apply_name(n: Node) -> str:
    # Decorator application: desugar_class.unknown_decorators rewrites
    #   @d1 @d2 def f(...) ...  into  f = d1(d2(f))
    # where each call is mk_call(d, [mk_name(fname)]) -- synthetic LABELED/Call with
    # func: Name(d) and one positional arg Name(fname). User calls are always parser
    # CALL nodes, so this shape can only come from decorator desugaring; returns the
    # rebound function name ('' = not a decorator shape).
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


# Value type after decorator rebinding (static type of the RHS in `f = d(f)`). A
# normal wrapper shares the decorated function's signature and keeps its ABI; a
# variadic wrapper `def wrap(*args)` has signature func(*T) -> R, so call sites
# pack args into list[T] and pass one argument. Registered per module lifetime;
# call sites look it up.
def decor_value_ty_reset(m: IrMod) -> None:
    m.decor_types.clear()


def decor_value_ty_set(m: IrMod, nm: str, ty: str) -> None:
    m.decor_types[nm] = ty


def decor_value_ty_get(m: IrMod, nm: str) -> str:
    return m.decor_types.get(nm, "")


def decor_apply_shape(n: Node) -> bool:
    # Desugar-synthesized decorator application (LABELED/Call, single positional Name arg).
    if n.kind != "LABELED" or n.head != "Call":
        return False
    ags: list[Node] = maybe_grp(n, "args:")
    if len(ags) != 1:
        return False
    if not is_name_expr(ags[0]):
        return False
    return True


def decor_rebound_ty_scan(m: IrMod, env: Env, stmts: list[Node]) -> None:
    # After setup_globals and before lowering any function body, record the value type
    # of each `f = <decorator call>` (later writes win = outermost decorator result).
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
                if decor_rebound_has(m, nm):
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
                        decor_value_ty_set(m, nm, ty)
        elif k in ("IF", "WHILE", "FOR", "TRY", "WITH", "MATCH"):
            j: int = 0
            while j < len(st.groups):
                decor_rebound_ty_scan(m, env, st.groups[j].kids)
                j += 1
            decor_rebound_ty_scan(m, env, st.elsebody)
        i += 1


def reb_call_typed(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                   dty: str, fi: int) -> int:
    # Bind call args to the actual signature of the decorator result (only two provable
    # shapes allowed: matching positional arity and pure *args wrappers; else fall back).
    parts: list[str] = m.semantic.types.signature(dty)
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
            if is_heap(m.imports, et) == 1:
                rc_inc(m, f, vals[i])
            elif et == "unknown":
                if is_heap(m.imports, tys[i]) == 1:
                    rc_inc(m, f, vals[i])
                elif tys[i] == "unknown":
                    rc_inc_unknown(m, f, vals[i])
            i += 1
        lst: int = e_list_new(m, f, vals, "list[" + et + "]")
        rc_temp_push(m, f, lst)
        callee: int = gen_expr(m, f, env, fn0)
        res: int = pymod_call_value(m, f, callee, [lst], ret)
        if is_heap(m.imports, ret) == 1:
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
        av2 = bind_value_arg(m, f, env, args[i], av2, at2, want[i])
        avs.append(av2)
        i += 1
    res2: int = pymod_call_value(m, f, callee2, avs, ret)
    if is_heap(m.imports, ret) == 1:
        rc_temp_push(m, f, res2)
    elif ret == "unknown":
        rc_temp_push_unknown(m, f, res2)
    return res2


def decor_rebound_reset(m: IrMod) -> None:
    m.rebound.clear()


def decor_rebound_add(m: IrMod, nm: str) -> None:
    if nm != "":
        m.rebound.add(nm)


def decor_rebound_has(m: IrMod, nm: str) -> bool:
    return nm in m.rebound


def decor_rebound_target(m: IrMod, tg: Node) -> None:
    # Assignment to NAME where NAME is also a scanned function name: at runtime the name
    # is a function-value variable (a written name is no longer a direct-call target;
    # decorator `f = d(f)` is just one source).
    if not is_name_expr(tg):
        return
    tn: str = head_args(tg.head)
    if tn == "":
        return
    if fn_find(m, tn) > 0:
        decor_rebound_add(m, tn)


def first_value_kid(st: Node) -> Node:
    vs: list[Node] = maybe_grp(st, "value:")
    if not vs:
        return Node()
    return vs[0]


def decor_fnval_bind(m: IrMod, tg: Node, val: Node) -> None:
    # `name = <function name>` (the desugared form of lambda/nested def) -> record the
    # defining body index for function-value call defaults (arity checked at call site).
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
    fnval_def_add(m, tn, fi)


def decor_rebound_scan_stmt(m: IrMod, st: Node) -> None:
    # Scan the statement tree and record assigned function names (including decorator
    # desugaring `f = d(f)`). Nested def bodies belong to the nested function, but
    # rebindings inside them still register, so FUNCDEF skips itself and scans its body.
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
    # Function-value call defaults follow the defining body's defaults/kw_defaults tail
    # rule (desugar-synthesized lambda FUNCDEFs lack parser posd/kwd tags, so fn_meta
    # default flags are unavailable; the defaults themselves are still on the body).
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

# @contextmanager binds the generator first, then rebinds the name to the wrapper; positional args pack as *args.
def cm_func_add(m: IrMod, fi: int, nm: str) -> None:
    m.semantic.context_functions.add(fi)
    m.semantic.context_names.add(nm)


def cm_func_has(m: IrMod, fi: int) -> int:
    return 1 if fi in m.semantic.context_functions else 0


def cm_name_has(m: IrMod, nm: str) -> bool:
    return nm in m.semantic.context_names


def cm_wrap_ty() -> str:
    return "func(*unknown) -> _GeneratorContextManager"


def cm_dec_expr(imports_ctx: PyImportContext, d: Node) -> int:
    # contextlib.contextmanager: bare name from `from contextlib import contextmanager`
    # or the module attribute after `import contextlib`; other same-name functions do not count.
    if is_name_expr(d):
        nm: str = head_args(d.head)
        fr: PySymbolBinding = pymod_from_row(imports_ctx, nm)
        if fr.kind == 0:
            return 0
        if fr.mod == "contextlib" and fr.member == "contextmanager":
            return 1
        return 0
    if is_attribute_expr(d):
        if d.head[11:len(d.head) - 1] != "contextmanager":
            return 0
        if pymod_node_module(imports_ctx, d.kids[0]) == "contextlib":
            return 1
    return 0


def cm_dec_ok(imports_ctx: PyImportContext, fn: Node) -> int:
    ds: list[Node] = grp_all(fn, "decorator:")
    if len(ds) != 1:
        return 0
    return cm_dec_expr(imports_ctx, ds[0])


def cm_dec_node(fn: Node) -> Node:
    ds: list[Node] = grp_all(fn, "decorator:")
    if len(ds) == 1:
        return ds[0]
    return Node()


def cm_apply(m: IrMod, f: IrFn, env: Env, n: Node, nm: str, gi: int, si: int) -> None:
    # Decorator application at the def site: callee evaluates first (contextmanager
    # function value), arg = the just-bound generator; the result wrapper rebinds to the name.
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
    # Call to a name rebound by @contextmanager: positional args pack into
    # list[unknown] as *args, returning the wrapper class instance.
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
    if is_heap(m.imports, rty) == 1:
        rc_temp_push(m, f, res)
    return res
