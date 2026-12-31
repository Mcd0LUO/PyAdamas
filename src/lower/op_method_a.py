# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


# Flat exception class value as constructor (E = ValueError; E("x")).
# Evaluate the class object, then convert positional args to str (multi-arg uses
# list[str] + *_args); result is a flat exception value (static type = class
# name, recognized by is_exc_value_ty) pushed on the temp stack.
def gen_exc_class_value_ctor(m: IrMod, f: IrFn, env: Env, n: Node, en: str) -> int:
    fk: list[Node] = maybe_grp(n, "func:")
    cv: int = gen_expr(m, f, env, fk[0])
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 1:
        avail: int = e_call_rt(m, f, "pa_list_new", "list[str]",
                              [e_const_int(m, f, len(args)),
                               e_const_int(m, f, 1)])
        rc_temp_push(m, f, avail)
        i: int = 0
        while i < len(args):
            aty: str = expr_type(m, env, args[i])
            av: int = gen_expr(m, f, env, args[i])
            sm: int = convert_to_str(m, f, av, aty)
            rc_inc(m, f, sm)
            e_call_rt_void(m, f, "pa_list_append",
                           [avail, sm, e_const_int(m, f, 1)])
            i += 1
        r: int = e_call_rt(m, f, "pa_exc_class_value_new_args", en, [cv, avail])
        rc_temp_push(m, f, r)
        return r
    msg: int = e_const_int(m, f, 0)
    if len(args) == 1:
        aty2: str = expr_type(m, env, args[0])
        av2: int = gen_expr(m, f, env, args[0])
        msg = convert_to_str(m, f, av2, aty2)
    r2: int = e_call_rt(m, f, "pa_exc_class_value_new", en, [cv, msg])
    rc_temp_push(m, f, r2)
    return r2


def refine_expr(m: IrMod, env: Env, n: Node) -> None:
    # Expression-side evidence for an empty list global:
    #   * g.append(x) / g.insert(i, x) / g.extend(list[T])
    #   * passing g to a user function whose param type is list[T].
    k: str = n.kind
    if k == "CALL":
        fk: list[Node] = grp(n, "func:")
        args: list[Node] = maybe_grp(n, "args:")
        if len(fk) == 1:
            fn0: Node = fk[0]
            if is_attribute_expr(fn0):
                recv: Node = fn0.kids[0]
                if is_name_expr(recv):
                    gn: str = head_args(recv.head)
                    gi: int = gfind(m, gn)
                    if (gi >= 0 and m.globals_t[gi][0:5] == "list[" and
                            m.globals_n[gi] in m.empty_literals):
                        # Chain append evidence for an empty list hole: after the
                        # first evidence fills it, later conflicting evidence must
                        # still degrade it to list[unknown].
                        attr: str = method_attr_name(fn0)
                        et: str = ""
                        if attr == "append" and len(args) >= 1:
                            et = expr_type(m, env, args[0])
                        elif attr == "insert" and len(args) >= 2:
                            et = expr_type(m, env, args[1])
                        elif attr == "extend" and len(args) >= 1:
                            at: str = expr_type(m, env, args[0])
                            if at.startswith("list["):
                                et = at[5:len(at) - 1]
                        refine_gelem(m, env, gi, et)
                    elif (gi >= 0 and m.globals_t[gi][0:5] == "dict[" and
                          method_attr_name(fn0) == "update" and len(args) >= 1):
                        # Empty dict global refined by g.update({...}) key/value
                        # types (hole filled from the update literal argument).
                        au: str = dict_literal_ty(m, env, args[0])
                        if au.startswith("dict["):
                            refine_gdict(m, env, gi, m.semantic.types.dict_key(au), m.semantic.types.dict_value(au))
            elif is_name_expr(fn0):
                cnf: str = head_args(fn0.head)
                fi: int = fn_find(m, cnf)
                if fi > 0:
                    pt: list[str] = m.fn_info[fi - 1].params
                    ai: int = 0
                    while ai < len(pt) and ai < len(args):
                        ag: Node = args[ai]
                        if is_name_expr(ag) and pt[ai][0:5] == "list[":
                            gia: int = gfind(m, head_args(ag.head))
                            if gia >= 0:
                                refine_gelem(m, env, gia, pt[ai][5:len(pt[ai]) - 1])
                        ai += 1
    i: int = 0
    while i < len(n.kids):
        refine_expr(m, env, n.kids[i])
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            refine_expr(m, env, gk[ii])
            ii += 1
        j += 1


def refine_stmts(m: IrMod, env: Env, stmts: list[Node]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign" or h.startswith("AugAssign("):
                vals: list[Node] = maybe_grp(st, "value:")
                vt: str = ""
                if len(vals) == 1:
                    vt = expr_type(m, env, vals[0])
                    # `b = []` alone is not evidence (expr_type's default int only
                    # means the hole is unfilled); rebinding to a concrete list
                    # literal is.
                    if is_empty_list_lit(vals[0]):
                        vt = ""
                j: int = 0
                while j < len(st.groups):
                    lab: str = st.groups[j].label
                    if lab == "target:" and len(vt) > 0:
                        tg: Node = st.groups[j].kids[0]
                        if is_name_expr(tg):
                            gi2: int = gfind(m, head_args(tg.head))
                            if gi2 >= 0 and vt[0:5] == "list[":
                                refine_gelem(m, env, gi2, vt[5:len(vt) - 1])
                        elif tg.kind == "BIN" and tg.head == "Subscript" and len(tg.kids) == 2:
                            base: Node = tg.kids[0]
                            if is_name_expr(base):
                                gid: int = gfind(m, head_args(base.head))
                                refine_gelem(m, env, gid, vt)
                                if gid >= 0 and len(vt) > 0 and m.globals_t[gid][0:5] == "dict[":
                                    ktd: str = expr_type(m, env, tg.kids[1])
                                    # d[key] = d is not new value evidence; only
                                    # collect the key type.
                                    if vals[0].kind == "LEAF" and vals[0].head == base.head:
                                        refine_gdict(m, env, gid, ktd, "")
                                    else:
                                        refine_gdict(m, env, gid, ktd, vt)
                    refine_expr(m, env, st.groups[j].kids[0])
                    j += 1
            else:
                j = 0
                while j < len(st.groups):
                    refine_expr(m, env, st.groups[j].kids[0])
                    j += 1
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                lab2: str = st.groups[j].label
                if lab2 in ("body:", "orelse:"):
                    refine_stmts(m, env, st.groups[j].kids)
                else:
                    refine_expr(m, env, st.groups[j].kids[0])
                j += 1
        elif k == "WHILE":
            refine_expr(m, env, grp(st, "cond:")[0])
            refine_stmts(m, env, grp(st, "body:"))
            og3: list[Node] = maybe_grp(st, "orelse:")
            if og3:
                refine_stmts(m, env, og3)
        elif k == "FOR":
            refine_expr(m, env, grp(st, "target:")[0])
            refine_expr(m, env, grp(st, "iter:")[0])
            # Module-level for loop variable globals were recorded as unknown
            # during infer from an unrefined list[unknown]; after hole refinement
            # backfill from the iterable element type.
            tgf0: Node = grp(st, "target:")[0]
            if is_name_expr(tgf0):
                gif0: int = gfind(m, head_args(tgf0.head))
                if (gif0 >= 0 and m.globals_t[gif0] == "unknown" and
                        head_args(tgf0.head) in m.loop_holes):
                    ityf0: str = expr_type(m, env, grp(st, "iter:")[0])
                    etyf0: str = ""
                    if ty_is_list_ty(ityf0) == 1:
                        if m.semantic.types.list_element(ityf0) != "unknown":
                            etyf0 = m.semantic.types.list_element(ityf0)
                    elif ityf0 == IR_STR:
                        etyf0 = IR_STR
                    elif ityf0 == "bytes":
                        etyf0 = IR_INT
                    if etyf0 != "":
                        m.globals_t[gif0] = etyf0
                        env.set(head_args(tgf0.head), etyf0)
            refine_stmts(m, env, grp(st, "body:"))
            og4: list[Node] = maybe_grp(st, "orelse:")
            if og4:
                refine_stmts(m, env, og4)
        elif k == "TRY":
            refine_stmts(m, env, grp(st, "body:"))
            j = 0
            while j < len(st.groups):
                lab3: str = st.groups[j].label
                if lab3.startswith("except ") or lab3 == "finally:":
                    refine_stmts(m, env, st.groups[j].kids)
                j += 1
            refine_stmts(m, env, st.elsebody)
        elif k == "WITH" or k == "MATCH":
            j = 0
            while j < len(st.kids):
                refine_expr(m, env, st.kids[j])
                j += 1
            j = 0
            while j < len(st.groups):
                refine_stmts(m, env, st.groups[j].kids)
                j += 1
        elif k in ("FUNCDEF", "CLASSDEF"):
            pass
        else:
            j = 0
            while j < len(st.groups):
                refine_expr(m, env, st.groups[j].kids[0])
                j += 1
            # Expressions of ExprStmt / Return / Raise live in kids (parser BIN
            # statement nodes); scan them for refinement evidence too.
            j = 0
            while j < len(st.kids):
                refine_expr(m, env, st.kids[j])
                j += 1
        i += 1


# A mixed, unannotated list can still have a closed receiver family. Count
# every reference, not just writes recognized by the ordinary hole pass.
class ReceiverFamily:
    def __init__(self, name: str) -> None:
        self.name: str = name
        self.classes: list[int] = []
        self.item: str = ""
        self.method: str = ""
        self.references: int = 0
        self.allowed: int = 0
        self.container: str = ""
        self.inside: int = 0
        self.valid: int = 1


def family_scan(scope_ctx: PyImportContext, info: ReceiverFamily, n: Node, receiver: int) -> None:
    if info.valid == 0:
        return
    if n.kind == "LEAF":
        if n.head == "Name(" + info.name + ")":
            info.references += 1
        if n.head in ["Name(setattr)", "Name(delattr)", "Name(globals)", "Name(exec)", "Name(eval)"]:
            info.valid = 0
        return
    if len(n.patterns) != 0 or len(n.imp_names) != 0:
        info.valid = 0
        return
    if n.kind == "CLASSDEF" and head_args(n.head) == info.name:
        info.valid = 0
        return
    if n.kind == "FUNCDEF":
        # Function bodies may capture a global. Parameters shadow it, but
        # defaults and decorators do not. Do not infer from calls in a closure.
        if head_args(n.head) == info.name:
            info.valid = 0
            return
        for arg in n.defaults:
            family_scan(scope_ctx, info, arg, receiver)
        for kwarg in n.kw_defaults:
            family_scan(scope_ctx, info, kwarg, receiver)
        for decorator in n.dec_exprs:
            family_scan(scope_ctx, info, decorator, receiver)
        for param in n.args_info:
            if param.name == info.name:
                return
        for section in n.groups:
            for nested in section.kids:
                family_scan(scope_ctx, info, nested, 2)
        return
    if n.kind == "LABELED" and n.head == "Assign":
        for side in n.groups:
            if side.label == "target:":
                for place in side.kids:
                    if place.head[0:11] == "Attribute(." and place.kids[0].kind == "LEAF" and cls_find(scope_ctx, head_args(place.kids[0].head)) >= 0:
                        info.valid = 0
                        return
    if n.kind == "FOR" and receiver == 1:
        if grp(n, "iter:")[0].head == "Name(" + info.container + ")":
            info.inside = 1
            for loop_stmt in grp(n, "body:"):
                family_scan(scope_ctx, info, loop_stmt, receiver)
            info.inside = 0
            for tail in maybe_grp(n, "orelse:"):
                family_scan(scope_ctx, info, tail, receiver)
            return
    if n.kind == "FOR" and receiver == 0:
        it: Node = grp(n, "iter:")[0]
        if it.head == "Name(" + info.name + ")":
            tgt: Node = grp(n, "target:")[0]
            if info.item != "" or not is_name_expr(tgt):
                info.valid = 0
                return
            info.item = head_args(tgt.head)
            info.allowed += 1
    if receiver != 2 and n.kind == "CALL":
        attr: Node = grp(n, "func:")[0]
        if is_attribute_expr(attr) and len(attr.kids) == 1:
            if attr.kids[0].head == "Name(" + info.name + ")":
                args: list[Node] = maybe_grp(n, "args:")
                method: str = method_attr_name(attr)
                if call_has_keywords(n) == 1:
                    info.valid = 0
                    return
                if receiver == 1:
                    if info.inside == 0 or len(args) != 0 or (info.method != "" and info.method != method):
                        info.valid = 0
                        return
                    info.method = method
                else:
                    if method != "append" or len(args) != 1 or args[0].kind != "CALL":
                        info.valid = 0
                        return
                    ctor: Node = grp(args[0], "func:")[0]
                    if not is_name_expr(ctor):
                        info.valid = 0
                        return
                    ci: int = cls_find(scope_ctx, head_args(ctor.head))
                    if ci < 0:
                        info.valid = 0
                        return
                    if ci not in info.classes:
                        info.classes.append(ci)
                info.allowed += 1
    for kid in n.kids:
        family_scan(scope_ctx, info, kid, receiver)
    for group in n.groups:
        for child in group.kids:
            family_scan(scope_ctx, info, child, receiver)
    for extra in n.elsebody:
        family_scan(scope_ctx, info, extra, receiver)
    for dec in n.dec_exprs:
        family_scan(scope_ctx, info, dec, receiver)
    for exc in n.exc_types:
        family_scan(scope_ctx, info, exc, receiver)


def family_common_base(scope_ctx: PyImportContext, ids: list[int], method: str) -> int:
    # Only local single-inheritance layouts with identical virtual ABI.
    base: int = ids[0]
    for cid in ids:
        while base >= 0 and not cls_sub_of(scope_ctx, cid, base):
            base = scope_ctx.registry.items[base].base_cid
        if base < 0:
            return -1
    slot: int = cls_lk_slot(scope_ctx.registry.items[base], method)
    if slot < 0 or cls_lk_ret(scope_ctx.registry.items[base], method) != "int":
        return -1
    for child_id in ids:
        for parent in scope_ctx.registry.items[child_id].mro:
            if parent < 0:
                return -1
            cl: Cls = scope_ctx.registry.items[parent]
            if (len(cl.bases) > 1 or len(cl.ext_bases) > 0 or cl.modcls_base != 0 or
                    cl.needs_dict == 1 or cl.is_enum == 1 or cl.is_exc == 1 or len(cl.dec_nodes) != 0):
                return -1
            if (method in cl.fields or method in cl.class_attrs or "__getattribute__" in cl.methods or
                    "__getattr__" in cl.methods or "__new__" in cl.methods or "__setattr__" in cl.methods):
                return -1
            if parent != base and not cls_sub_of(scope_ctx, parent, base):
                continue
            mi: int = cls_lk_find(cl, method)
            if mi < 0 or cl.lk_slots[mi] != slot or cl.lk_kinds[mi] != 0 or cl.lk_rets[mi] != "int":
                return -1
            if len(cl.lk_ptys[mi]) != 1 or cl.lk_owner[mi] < 0 or cl.lk_own[mi] < 0:
                return -1
            owner: Cls = scope_ctx.registry.items[cl.lk_owner[mi]]
            idx: int = cl.lk_own[mi]
            if owner.method_flags[idx].is_generator or len(owner.method_defs[idx].dec_exprs) > 0:
                return -1
            if not meth_simple(owner.method_meta[idx]) or is_class_factory_method(owner.method_defs[idx]) == 1:
                return -1
    return base


def receiver_list_layout(m: IrMod, env: Env, body: list[Node]) -> dict[int, str]:
    # Evidence is local to the entry body. Never publish a specialization
    # into the environment used for signatures, decorators or body analysis.
    layout: dict[int, str] = {}
    if m.identity.entry == 0 or len(m.imports.registry.items) < 2 or not m.conflicting_lists:
        return layout
    for st in body:
        if st.kind != "LABELED" or st.head != "Assign" or len(st.groups) != 2:
            continue
        left: Node = grp(st, "target:")[0]
        if not is_name_expr(left) or not is_empty_list_lit(grp(st, "value:")[0]):
            continue
        name: str = head_args(left.head)
        if name not in m.conflicting_lists or env_ann_has(env, name):
            continue
        gi: int = gfind(m, name)
        if gi < 0 or m.globals_t[gi] != "list[unknown]":
            continue
        info: ReceiverFamily = ReceiverFamily(name)
        for stmt in body:
            family_scan(m.imports, info, stmt, 0)
        if info.valid == 0 or info.references != info.allowed + 1 or len(info.classes) < 2 or info.item == "":
            continue
        ti: int = gfind(m, info.item)
        if ti < 0 or m.globals_t[ti] != "unknown" or info.item not in m.loop_holes or env_ann_has(env, info.item):
            continue
        use: ReceiverFamily = ReceiverFamily(info.item)
        use.container = name
        for line in body:
            family_scan(m.imports, use, line, 1)
        if use.valid == 0 or use.method == "" or use.references != use.allowed:
            continue
        base: int = family_common_base(m.imports, info.classes, use.method)
        if base < 0:
            continue
        ty: str = m.imports.registry.items[base].name
        layout[gi] = "list[" + ty + "]"
        layout[ti] = ty
    return layout


def receiver_emission_env(m: IrMod, env: Env, body: list[Node]) -> Env:
    layout: dict[int, str] = receiver_list_layout(m, env, body)
    if not layout:
        return env
    # Only the lowering view and the physical global table get the proven
    # receiver types. Preserve annotations and lookup order in the copy.
    view: Env = Env()
    view.names = env.names[:]
    view.tys = env.tys[:]
    view.idx = env.idx.copy()
    view.prefix = env.prefix
    view.ann = env.ann[:]
    view.class_receiver = env.class_receiver
    view.receiver_type = env.receiver_type
    view.declared_globals = env.declared_globals[:]
    physical: list[str] = m.globals_t[:]
    for slot in layout:
        physical[slot] = layout[slot]
        view.set(m.globals_n[slot], physical[slot])
    m.globals_t = physical
    return view


# Runtime resolves dynamic methods by MRO. Site ids belong to the emitting module
# and must not drift with compile order.
def dyn_site_next(m: IrMod) -> int:
    index: int = m.dynamic_sites
    m.dynamic_sites += 1
    return index


def dyn_adapter_fn(m: IrMod, argc: int) -> int:
    # Static forwarding function __pa$dynbound_<argc>(self, a0..a_{argc-1}):
    # takes unknown machine words, drops self, reads the target callable from
    # closure cell[0], forwards a0.. unchanged, returns unknown. Appended to the
    # function table (same queue as go wrappers); FuncCode emits by that index.
    nm: str = "__pa$dynbound_" + str(argc)
    i: int = 0
    while i < len(m.vt_wrappers):
        if m.vt_wrappers[i].label == nm:
            return m.vt_wrappers[i].idx
        i += 1
    idx: int = ft_wrap_fidx(m)
    wf: IrFn = IrFn(idx, nm, "unknown")
    m.vt_wrappers.append(wf)
    fn_new_block(wf, "entry")
    fn_switch(wf, 0)
    wf.fn_mark = fn_alloc(wf)
    k: int = 0
    while k <= argc:
        s: int = fn_slot_new(wf, "unknown")
        if k == 0:
            wf.slot_names[s] = "self"
        else:
            wf.slot_names[s] = "a" + str(k - 1)
        wf.params.append(s)
        wf.param_ty.append("unknown")
        k += 1
    # Closure env slot (written from %r10 at entry): the only capture is a
    # runtime-built [target closure] cell.
    wf.env_slot = fn_slot_new(wf, "unknown")
    wf.ownership.borrow(wf.env_slot)
    wf.captures.append(ClosureEntry("", "unknown", 0))
    emit_param_prolog(m, wf)
    target: int = env_read(m, wf, 0)
    # Float args are boxed in the unknown domain at the call site; the target
    # shim needs pa_dyn_argbox=1 to unbox. The backend sets it around indirect
    # calls based on the __pa$dynbound_ prefix (saving and restoring inherited
    # TLS), so no explicit flag instruction is emitted here.
    argv: list[int] = []
    k = 1
    while k <= argc:
        argv.append(e_load_slot(m, wf, wf.params[k], "unknown"))
        k += 1
    res: int = e_call_ind(m, wf, target, "unknown", argv)
    rc_temp_push_unknown(m, wf, res)
    # Return convention matches a normal return: retain the unknown result, then
    # clean the temp stack / release param slots, then return.
    rc_inc_unknown(m, wf, res)
    if wf.rc_pushes > 0 and wf.fn_mark >= 0:
        rc_cleanup(m, wf, wf.fn_mark)
        wf.fn_mark_used = 1
    release_heap_slots(m, wf)
    e_return(m, wf, res)
    if wf.fn_mark_used == 1:
        insert_fn_mark(wf, m.cur_line)
    return idx


def bound_value_type(scope_ctx: PyImportContext, cl: Cls, attr: str) -> str:
    # Bound closure stores self; the caller signature has only the remaining
    # positional params. Defaults are encoded as literals in the param type text
    # (see method_bound_ptys) and filled at indirect call sites; @staticmethod
    # values do not bind a receiver, @classmethod values bind the static class.
    mi: int = cls_lk_find(cl, attr)
    if mi < 0:
        unsup("missing instance method: " + attr)
    pt: list[str] = cl.lk_ptys[mi]
    kind: int = cl.lk_kinds[mi]
    own: Cls = scope_ctx.registry.items[cl.lk_owner[mi]]
    j: int = cl.lk_own[mi]
    if cl.lk_rets[mi] == "":
        unsup("unknown bound method result: " + attr)
    if kind == 1:
        return ty_func(method_bound_ptys(own, j, pt, 0), cl.lk_rets[mi])
    if len(pt) < 1 or len(pt) > 6 or not dunder_lk_sig_ok(scope_ctx, cl, mi, len(pt) - 1):
        unsup("unsupported bound method signature: " + attr)
    return ty_func(method_bound_ptys(own, j, pt, 1), cl.lk_rets[mi])


def bound_wrapper(m: IrMod, cl: Cls, mi: int, attr: str) -> int:
    # Wrapper is appended after preallocated functions. Env holds one receiver
    # cell; calls dispatch virtually by slot, never by instance dict lookup.
    idx: int = ft_wrap_fidx(m)
    ret: str = cl.lk_rets[mi]
    wf: IrFn = IrFn(idx, "__pa_bound_" + attr + "_" + str(idx), ret)
    m.vt_wrappers.append(wf)
    fn_new_block(wf, "entry")
    fn_switch(wf, 0)
    wf.fn_mark = fn_alloc(wf)
    pt: list[str] = cl.lk_ptys[mi]
    i: int = 1
    while i < len(pt):
        s: int = fn_slot_new(wf, pt[i])
        wf.params.append(s)
        wf.param_ty.append(pt[i])
        i += 1
    wf.env_slot = fn_slot_new(wf, "unknown")
    wf.ownership.borrow(wf.env_slot)
    wf.captures.append(ClosureEntry("", cl.name, 0))
    # Wrapper only forwards and does not transfer arg ownership; the method
    # result goes back to the closure caller as-is.
    argv: list[int] = [env_read(m, wf, 0)]
    i = 0
    while i < len(wf.params):
        argv.append(e_load_slot(m, wf, wf.params[i], wf.param_ty[i]))
        i += 1
    res: int = e_vcall(m, wf, cl.lk_slots[mi], ret, argv)
    e_return(m, wf, res)
    insert_fn_mark(wf, m.cur_line)
    return idx


def bound_method_value(m: IrMod, f: IrFn, env: Env, base: Node, ci: int, attr: str) -> int:
    # Bound value kinds: staticmethod yields a function address (no receiver),
    # classmethod binds the static class object, normal/custom-decorator methods
    # use a single-capture closure (virtual dispatch by vtable slot).
    cl: Cls = m.imports.registry.items[ci]
    mi: int = cls_lk_find(cl, attr)
    if mi < 0:
        unsup("missing instance method: " + attr)
    kind: int = cl.lk_kinds[mi]
    if kind == 1:
        own: Cls = m.imports.registry.items[cl.lk_owner[mi]]
        j: int = cl.lk_own[mi]
        ty0: str = bound_value_type(m.imports, cl, attr)
        gen_expr(m, f, env, base)
        return e_func_addr(m, f, own.method_fidx[j], ty0)
    if kind == 2:
        return classmethod_value(m, f, env, base, cl, attr, 1)
    ty: str = bound_value_type(m.imports, cl, attr)
    obj: int = gen_expr(m, f, env, base)
    idx: int = bound_wrapper(m, cl, mi, attr)
    code: int = builder_def(m, f, IR_INT, rec_reference("func.code", idx))
    v: int = e_call_rt(m, f, "pa_closure_new", ty, [code, e_const_int(m, f, 1)])
    rc_temp_push(m, f, v)
    rc_inc(m, f, obj)
    cell: int = e_list_new(m, f, [obj], "list[" + cl.name + "]")
    rc_temp_push(m, f, cell)
    rc_inc(m, f, cell)
    e_field_set(m, f, v, 16, cell)
    return v


# Bound method default encoding / @classmethod values / builtin container bound values.
# Default tokens in type text (right after the param type; anything outside the
# safe charset space/comma/paren is percent + 4 hex digits):
#   =i123 int literal; =b1/=b0 bool; =n None; =s... string; =? default present but unknown
# Indirect call sites (gen_indirect_value_call) fill defaults from the tokens.
BM_SAFE: str = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_./-+"
BM_HEX: str = "0123456789abcdef"


def bm_hex4(v: int) -> str:
    return (BM_HEX[(v >> 12) & 15] + BM_HEX[(v >> 8) & 15] +
            BM_HEX[(v >> 4) & 15] + BM_HEX[v & 15])


def bm_hexval(c: str) -> int:
    return BM_HEX.find(c)


def bm_str_encode(s: str) -> str:
    # String literal default -> safe token in type text (avoid space/comma/quote/paren).
    out: str = "s"
    i: int = 0
    while i < len(s):
        c: str = s[i]
        if BM_SAFE.find(c) >= 0:
            out = out + c
        else:
            out = out + "%" + bm_hex4(ord(c))
        i += 1
    return out


def bm_str_decode(body: str) -> str:
    out: str = ""
    i: int = 0
    while i < len(body):
        c: str = body[i]
        if c == "%" and i + 4 < len(body):
            hv: int = ((bm_hexval(body[i + 1]) << 12) + (bm_hexval(body[i + 2]) << 8) +
                       (bm_hexval(body[i + 3]) << 4) + bm_hexval(body[i + 4]))
            out = out + chr(hv)
            i += 5
        else:
            out = out + c
            i += 1
    return out


def default_lit_token(n: Node) -> str:
    # Default arg must be a literal (int/bool/None/str); otherwise fail-closed.
    if n.kind == "LEAF" and n.head[0:9] == "Constant(":
        if node_has_label(n, "float") or node_has_label(n, "complex"):
            unsup("bound method default must be a literal")
        inner: str = const_inner(n.head)
        if inner == "None":
            return "n"
        if inner == "True":
            return "b1"
        if inner == "False":
            return "b0"
        if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
            return bm_str_encode(decode_str_inner(inner[1:len(inner) - 1]))
        if (inner.find(".") < 0 and inner.find("e") < 0 and inner.find("big") < 0
                and inner.find("u64") < 0):
            return "i" + inner
    if n.kind == "BIN" and n.head == "UnaryOp(-)":
        sub: str = default_lit_token(n.kids[0])
        if len(sub) > 0 and sub[0] == "i":
            return "i-" + sub[1:len(sub)]
    unsup("bound method default must be a literal")
    return ""


def method_bound_ptys(own: Cls, j: int, pt: list[str], skip0: int) -> list[str]:
    # Bound param type list: skip the receiver (skip0 = 1) and encode literal
    # defaults into trailing param type text. Keyword-only/*args/**kwargs are
    # outside the bound value subset.
    meta: list[int] = own.method_meta[j]
    if meta[1] != 0 or meta[2] != 0 or meta[3] != 0:
        unsup("bound method with keyword-only/varargs: " + own.name)
    dn: Node = own.method_defs[j]
    nd: int = len(dn.defaults)
    total: int = len(pt) - skip0
    if total < 0:
        total = 0
    if nd > total:
        nd = total
    out: list[str] = []
    i: int = skip0
    while i < len(pt):
        rel: int = i - skip0
        t: str = pt[i]
        if rel >= total - nd:
            di: int = rel - (total - nd)
            if di < 0 or di >= len(dn.defaults):
                unsup("bound method default mismatch: " + own.name + "." + own.methods[j])
            out.append(t + "=" + default_lit_token(dn.defaults[di]))
        else:
            out.append(t)
        i += 1
    return out


def ty_param_default(t: str) -> list[str]:
    # Param type text -> [base type, default token] (no default token = "").
    p: int = -1
    q: int = len(t) - 1
    while q >= 0:
        if t[q] == "=":
            p = q
            break
        q -= 1
    if p < 0:
        return [t, ""]
    base: str = t[0:p]
    tok: str = t[p + 1:len(t)]
    if not tok:
        return [t, ""]
    c0: str = tok[0]
    if c0 == "?" or c0 == "i" or c0 == "b" or c0 == "s" or tok == "n":
        return [base, tok]
    return [t, ""]


def emit_default_token(m: IrMod, f: IrFn, tok: str, want: str) -> int:
    # Fill a default at an indirect call site: emit the literal from the token
    # and coerce to the param type.
    if tok == "n":
        return coerce(m, f, e_const_none(m, f), IR_NONE, want)
    if tok in ("b1", "b0"):
        bv: int = 1
        if tok == "b0":
            bv = 0
        return coerce(m, f, e_const_bool(m, f, bv), IR_BOOL, want)
    c0: str = tok[0]
    if c0 == "i":
        return coerce(m, f, e_const_int(m, f, int(tok[1:len(tok)])), IR_INT, want)
    if c0 == "s":
        return e_const_str(m, f, intern_str(m, bm_str_decode(tok[1:len(tok)])))
    unsup("unsupported default token " + tok)
    return e_const_int(m, f, 0)


def classmethod_value_ty(scope_ctx: PyImportContext, cl: Cls, mi: int) -> str:
    # Function type of a @classmethod bound value (drops the cls param; defaults encoded as literals).
    own: Cls = scope_ctx.registry.items[cl.lk_owner[mi]]
    j: int = cl.lk_own[mi]
    if cl.lk_rets[mi] == "":
        unsup("unknown classmethod result: " + cl.lk_names[mi])
    return ty_func(method_bound_ptys(own, j, cl.lk_ptys[mi], 1), cl.lk_rets[mi])


def classmethod_wrapper(m: IrMod, own: Cls, fi: int, attr: str, ptys: list[str],
                        ret: str, cls_name: str) -> int:
    # Capture-free forwarding function: takes bound args, calls the declaring
    # class implementation with the static class object as arg 0, returns the
    # result (same shape as bound_wrapper, but without an env cell).
    idx: int = ft_wrap_fidx(m)
    wf: IrFn = IrFn(idx, "__pa_cmbound_" + attr + "_" + str(idx), ret)
    m.vt_wrappers.append(wf)
    fn_new_block(wf, "entry")
    fn_switch(wf, 0)
    wf.fn_mark = fn_alloc(wf)
    i: int = 1
    while i < len(ptys):
        s: int = fn_slot_new(wf, ptys[i])
        wf.slot_names[s] = "a" + str(i - 1)
        wf.params.append(s)
        wf.param_ty.append(ptys[i])
        i += 1
    cg: int = gfind(m, "__pyadamas$class$" + cls_name)
    if cg < 0:
        unsup("class object global missing: " + cls_name)
    argv: list[int] = [e_load_global(m, wf, cg, "type[" + cls_name + "]")]
    i = 0
    while i < len(wf.params):
        argv.append(e_load_slot(m, wf, wf.params[i], wf.param_ty[i]))
        i += 1
    res: int = e_call_direct(m, wf, fi, ret, argv)
    e_return(m, wf, res)
    insert_fn_mark(wf, m.cur_line)
    return idx


def classmethod_value(m: IrMod, f: IrFn, env: Env, base: Node, cl: Cls, attr: str,
                      do_recv: int) -> int:
    # Forward the receiver's static class object when binding a classmethod.
    mi: int = cls_lk_find(cl, attr)
    if mi < 0:
        unsup("class " + cl.name + " has no method " + attr)
    if cl.lk_kinds[mi] != 2:
        unsup("classmethod value kind mismatch: " + attr)
    own: Cls = m.imports.registry.items[cl.lk_owner[mi]]
    j: int = cl.lk_own[mi]
    fi: int = own.method_fidx[j]
    if fi < 0:
        unsup("classmethod called before definition: " + attr)
    ty: str = classmethod_value_ty(m.imports, cl, mi)
    if do_recv == 1:
        gen_expr(m, f, env, base)
    idx: int = classmethod_wrapper(m, own, fi, attr, cl.lk_ptys[mi],
                                   cl.lk_rets[mi], cl.name)
    return e_func_addr(m, f, idx, ty)


def bbm_sig(scope_ctx: PyImportContext, ty: str, attr: str) -> list[str]:
    # Bound value signature of a builtin container/str method: [param types..., ret]; empty = unmodeled.
    if ty_is_list_ty(ty) == 1:
        et: str = scope_ctx.semantic.types.list_element(ty)
        if et == "":
            et = "unknown"
        if attr == "append":
            return [et, IR_NONE]
        if attr == "extend":
            return ["list[" + et + "]", IR_NONE]
        if attr == "insert":
            return [IR_INT, et, IR_NONE]
        if attr == "pop":
            return [IR_INT, et]
        if attr == "remove":
            return [et, IR_NONE]
        if attr in ("clear", "reverse", "sort"):
            return [IR_NONE]
        if attr == "copy":
            return ["list[" + et + "]"]
        if attr in ("count", "index"):
            return [et, IR_INT]
        return []
    if ty == IR_STR:
        if (attr == "upper" or attr == "lower" or attr == "strip" or
                attr == "lstrip" or attr == "rstrip" or attr == "title" or
                attr == "capitalize" or attr == "casefold"):
            return [IR_STR]
        if attr in ("split", "rsplit"):
            return [IR_STR, "list[str]"]
        if attr == "replace":
            return [IR_STR, IR_STR, IR_STR]
        if attr in ("startswith", "endswith"):
            return [IR_STR, IR_BOOL]
        if attr in ("find", "rfind", "count"):
            return [IR_STR, IR_INT]
        if attr == "join":
            return ["list[str]", IR_STR]
        return []
    return []


def builtin_bound_fty(scope_ctx: PyImportContext, ty: str, attr: str) -> str:
    # Static type of a builtin container/str method as a function value (shallow surface; unsupported returns "").
    sig: list[str] = bbm_sig(scope_ctx, ty, attr)
    if not sig:
        return ""
    return ty_func(sig[0:len(sig) - 1], sig[len(sig) - 1])


class WrapperRequest:
    def __init__(self, recv_ty: str, attr: str, ptys: list[str], rty: str, line: int) -> None:
        self.receiver: str = recv_ty
        self.attr: str = attr
        self.params: list[str] = ptys[:]
        self.result: str = rty
        self.line: int = line


def bbm_wrapper(m: IrMod, recv_ty: str, attr: str, ptys: list[str], rty: str) -> int:
    request: WrapperRequest = WrapperRequest(recv_ty, attr, ptys, rty, m.cur_line)
    # Reserve before emission. Recursive requests keep their first-use order.
    idx: int = ft_wrap_fidx(m)
    wf: IrFn = IrFn(idx, "__pa_bbound_" + request.attr + "_" + str(idx), request.result)
    m.vt_wrappers.append(wf)
    emit_bbm_wrapper(m, wf, request)
    return idx


def emit_bbm_wrapper(m: IrMod, wf: IrFn, request: WrapperRequest) -> None:
    # The synthetic self and aN names must not resolve to caller vregs,
    # comprehension slots or imports. Pools and wrapper numbering stay shared.
    line: int = m.cur_line
    expr_line: int = m.expr_line
    expect: str = m.expect
    scopes: list[PyImportScope] = m.imports.scopes
    annotations: list[PyAnnotationScope] = m.imports.annotations
    comps: list[BindingScope] = m.semantic.scopes
    names: list[str] = m.cb_names
    vals: list[int] = m.cb_vals
    tys: list[str] = m.cb_tys
    attrs: list[str] = m.cb_attr_names
    globals0: list[int] = m.cb_attr_gis
    attr_tys: list[str] = m.cb_attr_tys
    try:
        m.cur_line = request.line
        m.expr_line = 0
        m.expect = ""
        m.imports.scopes = [PyImportScope()]
        m.imports.annotations = []
        m.semantic.scopes = []
        m.cb_names = []
        m.cb_vals = []
        m.cb_tys = []
        m.cb_attr_names = []
        m.cb_attr_gis = []
        m.cb_attr_tys = []
        emit_bbm_body(m, wf, request.receiver, request.attr, request.params)
    finally:
        m.cur_line = line
        m.expr_line = expr_line
        m.expect = expect
        m.imports.scopes = scopes
        m.imports.annotations = annotations
        m.semantic.scopes = comps
        m.cb_names = names
        m.cb_vals = vals
        m.cb_tys = tys
        m.cb_attr_names = attrs
        m.cb_attr_gis = globals0
        m.cb_attr_tys = attr_tys


def emit_bbm_body(m: IrMod, wf: IrFn, recv_ty: str, attr: str, ptys: list[str]) -> None:
    # Forward env cell[0] through the regular list/str method implementation.
    fn_new_block(wf, "entry")
    fn_switch(wf, 0)
    wf.fn_mark = fn_alloc(wf)
    wf.pnames = ["self"]
    i: int = 0
    while i < len(ptys):
        s: int = fn_slot_new(wf, ptys[i])
        wf.slot_names[s] = "a" + str(i)
        wf.params.append(s)
        wf.param_ty.append(ptys[i])
        wf.pnames.append("a" + str(i))
        i += 1
    wf.env_slot = fn_slot_new(wf, "unknown")
    wf.ownership.borrow(wf.env_slot)
    wf.captures.append(ClosureEntry("", recv_ty, 0))
    rs: int = fn_slot_new(wf, recv_ty)
    wf.slot_names[rs] = "self"
    recv_v: int = env_read(m, wf, 0)
    # Frame records treat non-param heap slots with a store as owned (released at
    # each exit): this slot holds its own ref, balancing the exit release.
    rc_inc(m, wf, recv_v)
    e_store_slot(m, wf, rs, recv_v)
    wenv: Env = Env()
    wenv.set("self", recv_ty)
    i = 0
    while i < len(ptys):
        wenv.set("a" + str(i), ptys[i])
        i += 1
    at_n: Node = mk_bin("Attribute(." + attr + ")", [mk_name("self")])
    args_n: list[Node] = []
    i = 0
    while i < len(ptys):
        args_n.append(mk_name("a" + str(i)))
        i += 1
    call_n: Node = mk_call(at_n, args_n)
    call_n.kind = "CALL"  # synthetic call uses parser CALL shape (not desugar)
    ret_n: Node = mk_bin("Return", [call_n])
    gen_stmt(m, wf, wenv, ret_n)
    if not fn_term(wf):
        e_return(m, wf, -1)
    if wf.fn_mark_used == 1 or (fn_term(wf) == 1 and wf.rc_pushes > 0):
        insert_fn_mark(wf, m.cur_line)


def bbm_value(m: IrMod, f: IrFn, env: Env, base: Node, recv_ty: str, attr: str) -> int:
    # Same bound value representation as bound_method_value: single-capture heap
    # closure + env cell[0] = receiver.
    sig: list[str] = bbm_sig(m.imports, recv_ty, attr)
    if not sig:
        unsup("bound builtin method ." + attr + " on " + recv_ty)
    ptys: list[str] = sig[0:len(sig) - 1]
    rty: str = sig[len(sig) - 1]
    ty: str = ty_func(ptys, rty)
    obj: int = gen_expr(m, f, env, base)
    idx: int = bbm_wrapper(m, recv_ty, attr, ptys, rty)
    code: int = builder_def(m, f, IR_INT, rec_reference("func.code", idx))
    v: int = e_call_rt(m, f, "pa_closure_new", ty, [code, e_const_int(m, f, 1)])
    rc_temp_push(m, f, v)
    rc_inc(m, f, obj)
    cell: int = e_list_new(m, f, [obj], "list[" + recv_ty + "]")
    rc_temp_push(m, f, cell)
    rc_inc(m, f, cell)
    e_field_set(m, f, v, 16, cell)
    return v
def callable_member_sig(cl: Cls, attr: str) -> str:
    field: int = cls_field_find(cl, attr)
    if field >= 0 and cls_lk_find(cl, "__getattribute__") < 0:
        ft: str = cl.field_tys[field]
        if ft.startswith("func("):
            return ft
        if ft == "unknown" or ft == "Any":
            # Any-typed callable field: dispatch through the dynamic call path.
            return "unknown"
        return ""
    return dyn_hook_sig(cl)


def dyn_hook_sig(cl: Cls) -> str:
    hook: str = cls_lk_ret(cl, "__getattribute__")
    if hook == "":
        hook = cls_lk_ret(cl, "__getattr__")
    if hook == "unknown" or hook[0:5] == "func(":
        return hook
    return ""


def call_hook_value(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, ty: str) -> int:
    # Read via attribute rules, then call the result; it may also be a global
    # function not in the instance heap index.
    if ty == "unknown":
        return gen_dyn_unknown_call(m, f, env, n, fn0)
    dynamic: int = bind_dynamic_value(m, f, env, n, fn0, ty)
    if dynamic != -2:
        return dynamic
    sig: list[str] = m.semantic.types.signature(ty)
    if len(sig) == 0 or call_has_keywords(n) == 1:
        unsup("unsupported indirect hook signature")
    result: int = gen_indirect_value_call(m, f, env, n, fn0, "attribute", sig[0:len(sig) - 1], sig[len(sig) - 1])
    if not m.policy.owned_temporaries:
        rc_method_result(m, f, result, sig[len(sig) - 1])
    return result


def chained_call_type(m: IrMod, env: Env, fn0: Node) -> str:
    if fn0.kind == "BIN" and fn0.head == "Subscript":
        elem: str = expr_type(m, env, fn0)
        return elem if elem.startswith("func(") else ""
    if fn0.kind != "CALL":
        return ""
    ty: str = expr_type(m, env, fn0)
    if ty.startswith("func("):
        return ty
    target: Node = grp(fn0, "func:")[0]
    if ty == "unknown" and target.kind == "LEAF" and target.head == "Name(getattr)":
        return ty
    return ""


def indirect_ret_type(ty: str) -> str:
    if ty == "unknown":
        return ty
    sig: list[str] = ty_func_parts(ty)
    if not sig:
        unsup("not a callable attribute")
    return sig[len(sig) - 1]


def dyn_method_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    # Metadata registration: method ABI (runtime rejection bits for defaults /
    # varargs / kwonly / kwargs) and float param/return wrappers; the method call
    # path needs no instance dict slot (need_dict=0).
    dyn_meta_enable(m.imports, -1, 0)
    args: list[Node] = maybe_grp(n, "args:")
    kw_name: list[str] = []
    kw_node: list[Node] = []
    ig: int = 0
    while ig < len(n.groups):
        lab: str = n.groups[ig].label
        if lab.startswith("keyword ") and lab != "args:":
            if lab == "keyword **:" or len(n.groups[ig].kids) != 1:
                unsup("dynamic method call '" + attr + "' with **kwargs")
            kw_name.append(lab[8:len(lab) - 1])
            kw_node.append(n.groups[ig].kids[0])
        ig += 1
    if kw_name:
        # Keyword branch: evaluate the receiver first, then positional args and
        # keyword values left to right into one list[unknown] (float boxed);
        # keyword names are 0x1f-separated; runtime pa_dyn_call_kw binds by
        # native method param name table.
        recv0: Node = fn0.kids[0]
        self_v0: int = gen_expr(m, f, env, recv0)
        self_v0 = coerce(m, f, self_v0, expr_type(m, env, recv0), "unknown")
        all_nodes: list[Node] = []
        i0: int = 0
        while i0 < len(args):
            all_nodes.append(args[i0])
            i0 += 1
        i0 = 0
        while i0 < len(kw_node):
            all_nodes.append(kw_node[i0])
            i0 += 1
        vals: list[int] = []
        vfresh: list[int] = []
        i0 = 0
        while i0 < len(all_nodes):
            a: Node = all_nodes[i0]
            aty: str = expr_type(m, env, a)
            av: int = gen_expr(m, f, env, a)
            if aty == IR_FLOAT:
                av = e_call_rt(m, f, "pa_any_from_f64", "unknown", [av])
                rc_temp_push_unknown(m, f, av)
                fresh_add(f, av)
            else:
                av = coerce(m, f, av, aty, "unknown")
            if fresh_take(f, av) == 1:
                vfresh.append(av)
            elif is_heap(m.imports, aty) == 1:
                rc_inc(m, f, av)
            elif aty == "unknown" or ty_union_domain(aty) == 1:
                rc_inc_unknown(m, f, av)
            vals.append(av)
            i0 += 1
        lst: int = e_list_new(m, f, vals, "list[unknown]")
        rc_temp_push(m, f, lst)
        i0 = 0
        while i0 < len(vfresh):
            rc_temp_take(m, f, vfresh[i0])
            i0 += 1
        kjoin: str = ""
        i0 = 0
        while i0 < len(kw_name):
            if i0 > 0:
                kjoin += chr(31)
            kjoin += kw_name[i0]
            i0 += 1
        npos: int = e_const_int(m, f, len(args))
        nkw: int = e_const_int(m, f, len(kw_name))
        namev0: int = e_const_str(m, f, intern_str(m, attr))
        knv: int = e_const_str(m, f, intern_str(m, kjoin))
        r0: int = e_call_rt(m, f, "pa_dyn_call_kw", "unknown",
                            [self_v0, namev0, npos, nkw, lst, knv])
        rc_temp_push_unknown(m, f, r0)
        return r0
    # Python evaluation order: evaluate the receiver first.
    recv: Node = fn0.kids[0]
    self_v: int = gen_expr(m, f, env, recv)
    self_v = coerce(m, f, self_v, expr_type(m, env, recv), "unknown")
    argvs: list[int] = []
    i: int = 0
    while i < len(args):
        a: Node = args[i]
        if a.kind == "BIN" and a.head == "Starred":
            unsup("dynamic method call '" + attr + "' with *args expansion")
        aty: str = expr_type(m, env, a)
        if aty == "unknown" or ty_union_domain(aty) == 1:
            # Callee signature unknown: static arg types must be known (float
            # needs boxing), else runtime cannot dispatch by value kind;
            # fail-closed.
            unsup("dynamic method call '" + attr + "' needs a statically-known argument type")
        av: int = gen_expr(m, f, env, a)
        av = coerce(m, f, av, aty, "unknown")
        argvs.append(av)
        i += 1
    sitev: int = e_const_int(m, f, dyn_site_next(m))
    namev: int = e_const_str(m, f, intern_str(m, attr))
    argc: int = e_const_int(m, f, len(args))
    # Fallback adapter (bound callable from instance dict / __getattr__): args
    # <= 5 (the unified convention has only 6 integer registers including self);
    # above that pass 0 so the runtime raises a clear TypeError instead of
    # silently using misaligned registers.
    adap: int = e_const_int(m, f, 0)
    if len(args) <= 5:
        adap = builder_def(m, f, IR_INT, rec_reference("func.code", dyn_adapter_fn(m, len(args))))
    clos: int = e_call_rt(m, f, "pa_dyn_resolve_site", "unknown",
                          [sitev, self_v, namev, argc, adap])
    # Unified site convention: self is arg 0 (the unbound method body needs it).
    call_args: list[int] = [self_v]
    i = 0
    while i < len(argvs):
        call_args.append(argvs[i])
        i += 1
    res: int = e_call_ind(m, f, clos, "unknown", call_args)
    rc_temp_push_unknown(m, f, res)
    return res


def str_affix_tuple(m: IrMod, f: IrFn, env: Env, fn0: Node, args: list[Node],
                    ret: str, op: int, attr: str) -> int:
    # str.startswith/endswith(tuple): emit the single-str str method (op 14/15)
    # per element of a static fixed-length tuple, then bool-or; empty tuple is
    # False. Elements must all be str; a variadic tuple's length is runtime-only,
    # fail-closed here.
    aty: str = ty_opt_strip(expr_type(m, env, args[0]))
    if aty == "tuple":
        # Bare tuple annotation has unknown element domain (empty tuple literal
        # is tuple[]), not treated as empty.
        unsup("method ." + attr + " untyped tuple argument")
    etys: list[str] = m.semantic.types.tuple_elements(aty)
    i: int = 0
    while i < len(etys):
        if etys[i] == "...":
            unsup("method ." + attr + " variadic tuple argument")
        if etys[i] != IR_STR:
            unsup("method ." + attr + " tuple element type " + etys[i])
        i += 1
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    tv: int = gen_expr(m, f, env, args[0])
    res: int = e_const_bool(m, f, 0)
    i = 0
    while i < len(etys):
        ev: int = e_index_get(m, f, tv, e_const_int(m, f, i), IR_STR)
        bv: int = emit_str_method(m, f, recv, op, ret, ev, -1, -1)
        res = e_bin_ty(m, f, "or", IR_BOOL, res, bv)
        i += 1
    return res
