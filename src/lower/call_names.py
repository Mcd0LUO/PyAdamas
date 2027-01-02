# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


def gen_call_bound_name(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, cnm: str,
                        fi: int, local_slot: int) -> int:
    # User-binding tail of name calls: contextmanager / user function / function value / dynamic call / builtin misc.
    if cm_name_has(m, cnm):
        # Call to a @contextmanager-rebound name (static type = wrapper signature; when
        # shadowed by a local binding, use the original path and do not silently apply the *args wrapper ABI).
        if value_func_ty(m, env, cnm) == cm_wrap_ty():
            return gen_cm_call(m, f, env, n, fn0)
    origin: int = f.value_defs.get(cnm, -1)
    if fi > 0 and origin <= 0 and local_slot >= 0:
        # Local slot/param shadows a same-name module function: call through the local value (function value/dynamic).
        fi = 0
    if m.policy.call_binding and origin > 0:
        return gen_call_bind(m, f, env, n, fn0, origin, cnm, 0, 1)
    # A returned closure can be unpacked under its original nested name.
    # Its code symbol alone is not callable: load the bound environment too.
    if m.policy.call_binding and fi > 0 and fn_name_count(m, cnm) == 1:
        target_idx: int = m.fn_expected[fi - 1] + m.fn_async[fi - 1]
        if (target_idx >= 0 and target_idx < len(m.funcs) and m.funcs[target_idx].env_slot >= 0 and
                not has_child_def(f, cnm) and value_func_ty(m, env, cnm) == fn_fty(m, fi)):
            return gen_call_bind(m, f, env, n, fn0, fi, cnm, 0, 1)
    if fi <= 0:
        # Indirect function-value call (a local/global variable holds func(...) -> R;
        # IR form is %r = call %callee(args)). Direct-by-name takes priority (fn_find).
        vfty2: str = value_func_ty(m, env, cnm)
        if vfty2 != "":
            wrapper: int = ft_bind_fi(m.imports, cnm)
            if wrapper > 0:
                return gen_call_bind(m, f, env, n, fn0, wrapper, cnm, 0, 1)
            dyn: int = bind_dynamic_value(m, f, env, n, fn0, vfty2)
            if dyn != -2:
                return dyn
            fparts2: list[str] = m.semantic.types.signature(vfty2)
            if len(fparts2) < 1:
                unsup("call of non-function value " + cnm)
            wantf: list[str] = fparts2[0:len(fparts2) - 1]
            retf: str = fparts2[len(fparts2) - 1]
            return gen_indirect_value_call(m, f, env, n, fn0, cnm, wantf, retf)
        # Function value with unknown signature (callback/decorator chains whose params degrade
        # to unknown) -> dynamic call (generic !info path).
        if name_val_ty(m, env, cnm) == "unknown":
            return gen_dyn_unknown_call(m, f, env, n, fn0)
        return gen_builtin_misc(m, f, env, n, cnm)
    ind_res: int = try_indirect_call(m, f, env, n, fn0, cnm, fi)
    if ind_res != -2:
        return ind_res
    # Full argument binding (keyword/default/*args/**kwargs packing;
    # see gen_call_bind in call2).
    return gen_call_bind(m, f, env, n, fn0, fi, cnm, 0)

# Local name collection (mirrors typecheck hoist_scope_bindings traversal order).
def hoist_add_target(tg: Node, out: list[str]) -> None:
    hoist_add_target2(tg, out)


def hoist_collect(stmts: list[Node], out: list[str]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign":
                j: int = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        hoist_add_target(st.groups[j].kids[0], out)
                    j += 1
            elif h == "AnnAssign" or h.startswith("AugAssign("):
                hoist_add_target(grp(st, "target:")[0], out)
            else:
                unsup("statement " + h)
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:":
                    hoist_collect(st.groups[j].kids, out)
                elif st.groups[j].label == "orelse:":
                    # Hoisting visits both if and else bodies: a local name first bound in else
                    # must enter the slot set too (otherwise the assignment lands in the global table).
                    hoist_collect(st.groups[j].kids, out)
                j += 1
        elif k == "WHILE":
            hoist_collect(grp(st, "body:"), out)
            og: list[Node] = maybe_grp(st, "orelse:")
            if og:
                hoist_collect(og, out)
        elif k == "FOR":
            hoist_add_target(grp(st, "target:")[0], out)
            hoist_collect(grp(st, "body:"), out)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if og2:
                hoist_collect(og2, out)
        elif k == "FUNCDEF":
            # A nested def is a local name binding in the outer function (func-typed
            # slot); its body belongs to the nested function and is not hoisted in the outer scope.
            hoist_add_name(head_args(st.head), out)
        elif k == "TRY":
            hoist_collect(grp(st, "body:"), out)
            j = 0
            while j < len(st.groups):
                if st.groups[j].label[0:7] == "except ":
                    hoist_collect(st.groups[j].kids, out)
                elif st.groups[j].label == "finally:":
                    hoist_collect(st.groups[j].kids, out)
                j += 1
            hoist_collect(st.elsebody, out)
        elif k == "LEAF" and st.head[0:11] == "ImportFrom(":
            # A from-import of a collections constructor member inside a function body is a local
            # func binding slot (no IR); the name participates in um_order slot ordering.
            md1: str = st.head[11:len(st.head) - 1]
            j1: int = 0
            while j1 < len(st.labels):
                if coll_is_member(md1, st.labels[j1]):
                    nm1: str = st.labels[j1]
                    if j1 < len(st.imp_names):
                        nm1 = st.imp_names[j1]
                    hoist_add_name(nm1, out)
                j1 += 1
        elif k == "WITH":
            # With hoisting: as-target names first, then with.body.
            j = 0
            while j < len(st.labels):
                hoist_add_target(with_name_node(st.labels[j]), out)
                j += 1
            j = 0
            while j < len(st.groups):
                hoist_collect(st.groups[j].kids, out)
                j += 1
        elif k == "MATCH":
            j = 0
            while j < len(st.groups):
                hoist_collect(st.groups[j].kids, out)
                j += 1
        i += 1


def written_names_add(tg: Node, out: list[str]) -> None:
    # StoreSlot target names in a function body (attribute/subscript targets are not slot writes).
    if tg.kind == "BIN":
        return
    if not is_name_expr(tg):
        return
    nm: str = head_args(tg.head)
    for item in out:
        if item == nm:
            return
    out.append(nm)


def written_names(stmts: list[Node], out: list[str], mode: int) -> None:
    # Names this subset may write: Assign/AnnAssign/AugAssign targets, for targets, and
    # all if/while/for branch bodies. mode: 0=all, 1=rebinding writes only (excluding
    # AugAssign), 2=AugAssign writes only. list +=/*= is in-place (not a heap param
    # rebinding); str/bytes augmented assignment is still a rebinding.
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign":
                if mode != 2:
                    j: int = 0
                    while j < len(st.groups):
                        if st.groups[j].label == "target:":
                            written_names_add(st.groups[j].kids[0], out)
                        j += 1
            elif h == "AnnAssign":
                if mode != 2:
                    written_names_add(grp(st, "target:")[0], out)
            elif h.startswith("AugAssign("):
                if mode != 1:
                    written_names_add(grp(st, "target:")[0], out)
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                gl: str = st.groups[j].label
                if gl in ("body:", "orelse:"):
                    written_names(st.groups[j].kids, out, mode)
                j += 1
        elif k == "WHILE":
            written_names(grp(st, "body:"), out, mode)
            og: list[Node] = maybe_grp(st, "orelse:")
            if og:
                written_names(og, out, mode)
        elif k == "FOR":
            if mode != 2:
                written_names_add(grp(st, "target:")[0], out)
            written_names(grp(st, "body:"), out, mode)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if og2:
                written_names(og2, out, mode)
        elif k == "BIN" and st.head == "Delete" and mode != 2:
            for target in st.kids:
                written_names_add(target, out)
        elif k == "TRY":
            for group in st.groups:
                if group.label[0:7] == "except " and mode != 2:
                    name: str = strip_sp_l(group.label[7:len(group.label) - 1])
                    if name != "":
                        hoist_add_name(name, out)
                written_names(group.kids, out, mode)
            written_names(st.elsebody, out, mode)
        elif k == "WITH":
            # with ... as x writes x (same order as hoist: as names -> body).
            if mode != 2:
                j = 0
                while j < len(st.labels):
                    written_names_add(with_name_node(st.labels[j]), out)
                    j += 1
            j = 0
            while j < len(st.groups):
                written_names(st.groups[j].kids, out, mode)
                j += 1
        elif k == "MATCH":
            j = 0
            while j < len(st.groups):
                written_names(st.groups[j].kids, out, mode)
                j += 1
        i += 1


def name_in_list(xs: list[str], nm: str) -> int:
    for item in xs:
        if item == nm:
            return 1
    return 0


def param_stored_list(imports_ctx: PyImportContext, pn: list[str], pt: list[str], body: list[Node]) -> list[int]:
    # Heap params written by the body (param indices) -> f.param_stored.
    w: list[str] = []
    written_names(body, w, 0)
    wn: list[str] = []
    written_names(body, wn, 1)
    wa: list[str] = []
    written_names(body, wa, 2)
    out: list[int] = []
    i: int = 0
    while i < len(pn):
        if is_heap(imports_ctx, pt[i]) == 1:
            stored: int = name_in_list(w, pn[i])
            # A list param written only by in-place +=/*= is not a rebinding (no retain).
            if (ty_is_list_ty(pt[i]) == 1 and name_in_list(wn, pn[i]) == 0 and
                    name_in_list(wa, pn[i]) == 1):
                stored = 0
            if stored == 1:
                out.append(i)
        i += 1
    return out
