# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
def insert_fn_mark(f: IrFn, line: int) -> None:
    r0: Rec = rec_mark(f.fn_mark, line)
    f.blocks[0].insts.insert(0, r0)

def compile_method(m: IrMod, ci: Cls, j: int, fi: int) -> None:
    # Method body: self is the first param (type = class name, borrowed); rest matches top-level functions.
    n: Node = ci.method_defs[j]
    label: str = ci.name + "_" + ci.methods[j] + "_" + str(fi)
    f: IrFn = IrFn(fi, label, ci.body_plans[j].return_type)
    f.is_method = 1
    state: list[int] = []
    if m.transport.workers > 0:
        # Method entry marks inherit the preceding method's final line.
        # Keep a class together; the enclosing class statement resets it.
        if cls_find(m.imports, ci.name) % m.transport.workers != m.transport.rank:
            lower_skip_fn(m, f)
            return
        state = lower_start_packet(m)
    elif len(m.transport.packets) > fi and m.transport.packets[fi] != "":
        lower_restore_body(m, f)
        return
    m.funcs.append(f)
    # Same as compile_fn: adopt leaked release sites from the ctor.
    consume_leaks(m, f)
    fn_new_block(f, "entry")
    fn_switch(f, 0)
    entry_line: int = m.cur_line
    pn: list[str] = ci.method_pnames[j]
    pt: list[str] = ci.method_ptys[j]
    f.pnames = pn
    i: int = 0
    while i < len(pn):
        s: int = fn_slot_new(f, pt[i])
        f.slot_names[s] = pn[i]
        f.params.append(s)
        f.param_ty.append(pt[i])
        if i < len(n.args_info) and n.args_info[i].kind == "vararg":
            f.vararg_slots.append(s)
        i += 1
    body: list[Node] = grp(n, "body:")
    env: Env = bind_body_plan(m, f, ci.body_plans[j])
    f.fn_mark = fn_alloc(f)
    f.ownership.written_params = param_stored_list(m.imports, pn, pt, body)
    emit_param_prolog(m, f)
    emit_dyn_list_param_guards(m, f, pt, method_default_flags(n, ci.method_meta[j], ci.method_kinds[j]))
    emit_cells(m, f)
    gen_stmts(m, f, env, body)
    if not fn_term(f):
        if f.rc_pushes > 0 and f.fn_mark >= 0:
            rc_cleanup(m, f, f.fn_mark)
            f.fn_mark_used = 1
        record_early_site(m, f)
        release_heap_slots(m, f)
        implicit_return(m, f)
    # Criterion: keep the entry mark when rc_pushes>0 at function end (erase_mark
    # only drops it when rc_pushes==0); early-raise methods have no fall-through
    # cleanup, but pushed temporaries still need the entry watermark mark.
    if f.fn_mark_used == 1 or (fn_term(f) == 1 and f.rc_pushes > 0):
        insert_fn_mark(f, entry_line)
    guard_locals(m, f)
    if len(state) > 0:
        lower_end_packet(m, state)
    py_scope_leave(m.imports)

# Field defaults / implicit fields shadowing class attrs / class body evaluation.
def e_field_default_lit(m: IrMod, f: IrFn, node: Node) -> int:
    # Emit literal defaults directly (literal constants leave cur_line unchanged;
    # the construction/ctor line comment keeps the current statement line).
    inner: str = const_inner(node.head)
    if inner == "None":
        return e_const_none(m, f)
    if inner == "True":
        return e_const_bool(m, f, 1)
    if inner == "False":
        return e_const_bool(m, f, 0)
    if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
        return e_const_str(m, f, intern_str(m, decode_str_inner(inner[1:len(inner) - 1])))
    if node_has_label(node, "float"):
        return e_const_float(m, f, float(node.ftext))
    if inner.startswith("big "):
        return e_const_big(m, f, big_norm_dec(inner[4:len(inner)]))
    if len(inner) > 3 and inner.endswith("u64"):
        return e_const_int_ty(m, f, parse_u64_text(inner[0:len(inner) - 3]), "u64")
    return e_const_int(m, f, int(inner))

def gen_field_defaults(m: IrMod, f: IrFn, ci: Cls, obj: int, env: Env) -> None:
    # Ctor lowering / ctor wrapper: base chain root->derived, emit defaults in each
    # declaring class's own field order. Literal defaults are recomputed at the
    # construction point/ctor (emit const); non-literals read the declaring class
    # body-evaluation global (__pyadamas$cbv$<Decl>$<field>).
    chain: list[int] = []
    k: int = ci.cid
    while k >= 0:
        chain.append(k)
        k = m.imports.registry.items[k].base_cid
    i: int = len(chain) - 1
    while i >= 0:
        kc: Cls = m.imports.registry.items[chain[i]]
        j: int = 0
        while j < kc.own_field_n:
            if kc.own_defaults[j] == 1:
                fname: str = kc.fields[kc.pre_field_n + j]
                fty: str = kc.field_tys[kc.pre_field_n + j]
                fi: int = cls_field_find(ci, fname)
                if fi < 0:
                    unsup("field default layout mismatch: " + fname)
                node: Node = kc.own_default_nodes[j]
                v: int = -1
                lty: str = cls_lit_ty(node)
                if lty != "":
                    vt: str = lty
                    v = e_field_default_lit(m, f, node)
                    v = coerce(m, f, v, vt, fty)
                else:
                    gi: int = gfind(m, "__pyadamas$cbv$" + kc.name + "$" + fname)
                    if gi < 0:
                        unsup("field default global missing: " + kc.name + "." + fname)
                    v = e_load_global(m, f, gi, fty)
                store_field(m, f, fty, obj, 8 * (1 + fi), v, fty)
            j += 1
        i -= 1

def gen_shadow_fields(m: IrMod, f: IrFn, ci: Cls, obj: int) -> None:
    # An implicit field shadows a same-named class attribute (self.x = ... where x
    # is a class attr): at construction copy the current class attr value into the
    # field (same as ctor lowering; only at this module's construction points).
    chain: list[int] = []
    k: int = ci.cid
    while k >= 0:
        chain.append(k)
        k = m.imports.registry.items[k].base_cid
    i: int = len(chain) - 1
    while i >= 0:
        kc: Cls = m.imports.registry.items[chain[i]]
        q: int = kc.pre_field_n + kc.own_field_n
        while q < len(kc.fields):
            fname: str = kc.fields[q]
            oi: int = cls_cattr_owner(m.imports, ci, fname)
            if oi >= 0:
                fi: int = cls_field_find(ci, fname)
                fty: str = ci.field_tys[fi]
                cty: str = cls_cattr_ty(m.imports, ci, fname)
                cv: int = cls_cattr_load(m, f, ci, fname)
                cv = coerce(m, f, cv, cty, fty)
                store_field(m, f, fty, obj, 8 * (1 + fi), cv, cty)
            q += 1
        i -= 1


# Custom method decorators (mkind=9) applied at class definition time: class body
# evaluation calls the decorator chain bottom-up and stores the result in
# __pa_cattr_<C>_<m> (type computed in fill_class_deco_tys from the decorator
# return-type chain); the vtable slot points to a forwarding trampoline that takes
# the original signature and calls the wrapper in the class attribute, so plain
# calls / bound methods / dunder dispatch / ctors keep decorator side effects and
# wrapper semantics (this is not inlining the method body).
def deco_cattr_name(ci: Cls, j: int) -> str:
    return "__pa_cattr_" + ci.name + "_" + ci.methods[j]


def deco_cattr_g(m: IrMod, ci: Cls, j: int) -> int:
    ty: str = ci.method_deco_tys[j]
    if ty == "":
        unsup("method decorator type not inferred: " + ci.name + "." + ci.methods[j])
    return gadd(m, deco_cattr_name(ci, j), ty)


def deco_ret_ty(m: IrMod, env: Env, dec: Node) -> str:
    # Decorator expression value type = func(params...) -> wrapped function type;
    # the applied result type is that function type's return part (same as
    # typecheck). unknown stays unknown.
    dty: str = expr_type(m, env, dec)
    if dty == "unknown":
        return "unknown"
    parts: list[str] = m.semantic.types.signature(dty)
    if len(parts) < 1:
        unsup("method decorator is not callable")
    return parts[len(parts) - 1]


def fill_class_deco_tys(m: IrMod, env: Env) -> None:
    # Called after all function signatures/global types are final and before any
    # method body is lowered: compute the final class attribute type of each
    # custom-decorated method (method bodies referencing it need the type known).
    ci: int = 0
    while ci < len(m.imports.registry.items):
        cl: Cls = m.imports.registry.items[ci]
        while len(cl.method_deco_tys) > 0:
            cl.method_deco_tys.pop()
        j: int = 0
        while j < len(cl.methods):
            cl.method_deco_tys.append("")
            j += 1
        j = 0
        while j < len(cl.methods):
            if j < len(cl.method_kinds) and cl.method_kinds[j] == METHOD_DECORATED:
                ty: str = ty_func(cl.method_ptys[j], cl.method_rets[j])
                decs: list[Node] = grp_all(cl.method_defs[j], "decorator:")
                if not decs:
                    unsup("custom method decorator chain empty")
                k: int = len(decs) - 1
                while k >= 0:
                    ty = deco_ret_ty(m, env, decs[k])
                    k -= 1
                cl.method_deco_tys[j] = ty
            j += 1
        ci += 1


def compile_deco_method_trampoline(m: IrMod, ci: Cls, j: int) -> int:
    # Forwarding function: signature/param types match the declared method; calls
    # the wrapper function in __pa_cattr_<C>_<m> (first param is still self).
    # When the cattr type is known, coerce args to that signature; unknown falls
    # back to dynamic-call forwarding (float params unmodeled -> fail-closed).
    idx: int = len(m.funcs)
    mn: str = ci.methods[j]
    dty: str = ci.method_deco_tys[j]
    pt: list[str] = ci.method_ptys[j]
    ret: str = ci.method_rets[j]
    parts: list[str] = []
    if dty != "unknown":
        parts = m.semantic.types.signature(dty)
        if len(parts) != len(pt) + 1:
            unsup("decorated method signature mismatch: " + ci.name + "." + mn)
        ret = parts[len(parts) - 1]
    else:
        k0: int = 0
        while k0 < len(pt):
            if pt[k0] == IR_FLOAT:
                unsup("decorated method with float arg under unknown decorator: " + mn)
            k0 += 1
    # The name must keep the "Cls_method_<num>" shape of asm_data.ir_method_name_opt,
    # or class metadata counts the trampoline slot as an unnamed method
    # (vtable/method count mismatch).
    f: IrFn = IrFn(idx, ci.name + "_" + mn + "_" + str(idx), ret)
    m.funcs.append(f)
    fn_new_block(f, "entry")
    fn_switch(f, 0)
    i: int = 0
    while i < len(pt):
        s: int = fn_slot_new(f, pt[i])
        f.params.append(s)
        f.param_ty.append(pt[i])
        f.slot_names[s] = ci.method_pnames[j][i]
        i += 1
    cg: int = deco_cattr_g(m, ci, j)
    callee: int = e_load_global(m, f, cg, dty)
    argv: list[int] = []
    i = 0
    while i < len(pt):
        av: int = e_load_slot(m, f, f.params[i], pt[i])
        if dty != "unknown":
            av = coerce(m, f, av, pt[i], parts[i])
        argv.append(av)
        i += 1
    if dty == "unknown":
        res: int = e_call_ind(m, f, callee, "unknown", argv)
    else:
        res = e_call_ind(m, f, callee, ret, argv)
    e_return(m, f, res)
    return idx


def gen_method_deco(m: IrMod, f: IrFn, env: Env, ci: Cls, j: int) -> None:
    # Class body evaluation point: original method function value -> apply the
    # decorator chain bottom-up -> store the cattr global.
    mn: str = ci.methods[j]
    base: str = ty_func(ci.method_ptys[j], ci.method_rets[j])
    cur: str = "__pyadamas$deco$" + ci.name + "$" + mn
    g: int = gadd(m, cur, base)
    fv: int = e_func_addr(m, f, ci.method_fidx[j], base)
    store_global(m, f, g, fv)
    decs: list[Node] = grp_all(ci.method_defs[j], "decorator:")
    k: int = len(decs) - 1
    step: int = 0
    v: int = -1
    while k >= 0:
        arg: Node = mk_name(cur)
        call: Node = mk_call(decs[k], [arg])
        dty: str = expr_type(m, env, call)
        nxt: str = cur + "$" + str(step + 1)
        ng: int = gadd(m, nxt, dty)
        v = gen_expr(m, f, env, call)
        store_global(m, f, ng, v)
        cur = nxt
        k -= 1
        step += 1
    if v < 0:
        unsup("method decorator chain empty: " + ci.name + "." + mn)
    cty: str = ci.method_deco_tys[j]
    v = coerce(m, f, v, expr_type(m, env, mk_name(cur)), cty)
    cg: int = deco_cattr_g(m, ci, j)
    store_global(m, f, cg, v)



def cls_body_alias(scope_ctx: PyImportContext, ci: Cls, anm: str, aj: int) -> None:
    # Second method slot for a class-body method alias (CPython class bodies
    # evaluate sequentially: def binds the name immediately, the alias is just a
    # second name for the same function object). The alias shares def/signature/
    # kind/ABI metadata with the source method; own slot number, same vtable target
    # (body copied at compile time). Custom decorator chain results are runtime
    # values in the class body, so aliases of those are unmodeled -> fail-closed.
    kd: int = ci.method_kinds[aj]
    if kd == 9:
        unsup("alias of custom-decorated method")
    ci.methods.append(anm)
    ci.method_defs.append(ci.method_defs[aj])
    ci.method_pnames.append(ci.method_pnames[aj])
    ci.method_ptys.append(ci.method_ptys[aj])
    ci.method_rets.append(ci.method_rets[aj])
    if kd == 3:
        ci.method_slots.append(slot_for(scope_ctx, "@get:" + anm))
    elif kd == 4:
        ci.method_slots.append(slot_for(scope_ctx, "@set:" + anm))
    elif kd == 5:
        ci.method_slots.append(slot_for(scope_ctx, "@del:" + anm))
    else:
        ci.method_slots.append(slot_for(scope_ctx, anm))
    ci.method_fidx.append(-1)
    ci.method_meta.append(ci.method_meta[aj])
    ci.method_kinds.append(kd)
    ci.method_deco_tys.append("")
    ci.method_flags.append(MethodFlags(ci.method_flags[aj].is_generator, True))


def cls_alias_slot(ci: Cls, nm: str) -> bool:
    # Whether a class body assignment target is a prescan method alias slot
    # (the class body evaluation point skips that IR).
    j0: int = cls_method_find(ci, nm)
    if j0 >= 0 and j0 < len(ci.method_flags) and ci.method_flags[j0].is_alias:
        return True
    return False

def gen_class_body(m: IrMod, f: IrFn, env: Env, ci: Cls, n: Node) -> None:
    # Class body statements evaluate at the class definition point: annotated
    # assignment = field default (stored in a cbv global); plain assignment =
    # class attribute (stored in a cattr global).
    bs: list[Node] = grp(n, "body:")
    cb_reset(m)
    j: int = 0
    while j < len(bs):
        b: Node = bs[j]
        if b.kind == "FUNCDEF":
            # Custom-decorated method: apply the decorator chain at the class body evaluation point.
            mnf: str = head_args(b.head)
            jf: int = cls_method_find(ci, mnf)
            if jf >= 0 and b.line > 0:
                init_defaults(m, f, env, -b.line, b)
            if jf >= 0 and jf < len(ci.method_kinds) and ci.method_kinds[jf] == METHOD_DECORATED:
                gen_method_deco(m, f, env, ci, jf)
            j += 1
            continue
        if b.kind == "LEAF" and b.head == "Pass":
            j += 1
            continue
        if b.kind == "LABELED" and b.head == "ExprStmt" and len(b.kids) == 1:
            e0: Node = b.kids[0]
            if e0.kind == "LEAF" and cls_lit_ty(e0) == IR_STR:
                j += 1
                continue
            unsup("class body expression statement")
            j += 1
            continue
        if b.kind == "LABELED" and b.head == "AnnAssign":
            tgs: list[Node] = grp(b, "target:")
            vals: list[Node] = maybe_grp(b, "value:")
            if not vals:
                j += 1
                continue
            nm: str = head_args(tgs[0].head)
            vt: str = expr_type(m, env, vals[0])
            v: int = gen_expr(m, f, env, vals[0])
            ai: int = cls_cattr_decl(ci, nm)
            if ai >= 0:
                cls_cattr_store(m, f, ci, nm, v, vt)
                cb_note_attr(m, nm, cls_cattr_global(m, ci, nm), ci.class_attr_tys[ai])
            else:
                gi2: int = gfind(m, "__pyadamas$cbv$" + ci.name + "$" + nm)
                if gi2 < 0:
                    unsup("field default global missing: " + ci.name + "." + nm)
                fty2: str = m.globals_t[gi2]
                cb_note_val(m, nm, v, vt)
                v = coerce(m, f, v, vt, fty2)
                store_global(m, f, gi2, v)
            j += 1
            continue
        if b.kind == "LABELED" and b.head == "Assign":
            tgs2: list[Node] = grp(b, "target:")
            vals2: list[Node] = grp(b, "value:")
            nm2: str = head_args(tgs2[0].head)
            # Class body method alias (prescan already created the second method slot) -> the evaluation point emits no IR.
            if cls_alias_slot(ci, nm2):
                j += 1
                continue
            # Double-underscore class variables (__slots__ etc.) lower as module-level
            # statements (not a class attribute -> lower the statement directly, no stmt mark).
            if (nm2.startswith("__") and len(nm2) > 3 and
                    nm2[len(nm2) - 2:len(nm2)] == "__" and nm2 != "__match_args__"):
                if gfind(m, nm2) < 0:
                    # Module-level assignment in a class body creates a module global by value type when lowered.
                    gadd(m, nm2, expr_type(m, env, vals2[0]))
                gen_stmt(m, f, env, b)
                j += 1
                continue
            vt2: str = expr_type(m, env, vals2[0])
            v2: int = gen_expr(m, f, env, vals2[0])
            if ci.is_enum == 1:
                # Enum member class body evaluation = build the member object (name/value
                # fields) and store it in the class attribute global (is_enum branch:
                # obj.new + write value/name field slots + class_attr_store).
                v2 = enum_member_build(m, f, ci, nm2)
                vt2 = ci.name
            cls_cattr_store(m, f, ci, nm2, v2, vt2)
            cb_note_attr(m, nm2, cls_cattr_global(m, ci, nm2),
                         ci.class_attr_tys[cls_cattr_decl(ci, nm2)])
            j += 1
            continue
        unsup("class body statement")
        j += 1
    cb_reset(m)


def compile_ctor(m: IrMod, fmain: IrFn, ci: Cls) -> None:
    # __pa_new_<C>: obj.new -> field defaults -> vcall __init__ -> return the instance.
    fidx: int = len(m.funcs)
    fty: str = ""
    if len(ci.init_meta) > 0:
        # __init__ with defaults / keyword-only / *args / **kwargs -> the global type
        # text carries =?/*/** markers (call signature type-name convention).
        fty = meth_fty(m.imports, ci.init_ptys, ci.init_meta, IR_NONE)
    else:
        fty = ty_func(ci.init_ptys, IR_NONE)
    f: IrFn = IrFn(fidx, "__pa_new_" + ci.name + "_" + str(fidx), ci.name)
    m.funcs.append(f)
    fn_new_block(f, "entry")
    fn_switch(f, 0)
    entry_line: int = m.cur_line
    i: int = 0
    while i < len(ci.init_pnames):
        s: int = fn_slot_new(f, ci.init_ptys[i])
        f.slot_names[s] = ci.init_pnames[i]
        f.params.append(s)
        f.param_ty.append(ci.init_ptys[i])
        i += 1
    f.fn_mark = fn_alloc(f)
    # Ctor params are only used for obj.new/vcall, never stored to slots -> treat all as read-only params (holes).
    emit_param_prolog(m, f)
    obj: int = e_obj_new(m, f, ci)
    # Field defaults (base chain root->derived order; same as ctor wrapper).
    # Literals recomputed, non-literals read the class body evaluation global.
    gen_field_defaults(m, f, ci, obj, Env())
    args: list[int] = [obj]
    i = 0
    while i < len(f.params):
        args.append(e_load_slot(m, f, f.params[i], f.param_ty[i]))
        i += 1
    mi: int = cls_lk_find(ci, "__init__")
    if mi >= 0 and ci.init_slot >= 0:
        e_vcall(m, f, ci.init_slot, ci.lk_rets[mi], args)
    rc_temp_take(m, f, obj)
    if f.rc_pushes > 0 and f.fn_mark >= 0:
        rc_cleanup(m, f, f.fn_mark)
        f.fn_mark_used = 1
    # The ctor wrapper does not fixup -> the site leaks to the next function.
    leak_early_site(m, f)
    release_heap_slots(m, f)
    e_return(m, f, obj)
    if f.fn_mark_used == 1:
        insert_fn_mark(f, entry_line)
    ci.ctor_fidx = fidx
    # Hidden globals: __new wrapper function value + class object slot (order: __new before __class).
    ngi: int = gadd(m, "__pyadamas$new$" + ci.name, fty)
    fv: int = e_func_addr(m, fmain, fidx, fty)
    store_global(m, fmain, ngi, fv)
    # The class object global is not created here (only after class body evaluation;
    # hidden global order affects IR byte-for-byte: class attribute globals must
    # come before __pyadamas$class$).


def gen_classdef(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    nm: str = head_args(n.head)
    ci0: int = cls_find(m.imports, nm)
    if ci0 < 0:
        unsup("class not prescanned: " + nm)
    ci: Cls = m.imports.registry.items[ci0]
    if ci.ctor_fidx >= 0:
        unsup("duplicate class definition: " + nm)
    if ci.is_exc == 1:
        # Plain custom exception class = only register parent/child names
        # (early-return branch: no vtable instance layout, no class object, no ctor wrapper).
        ns: int = e_const_str(m, f, intern_str(m, exc_local_key(m, ci.name)))
        ps: int = e_const_str(m, f, intern_str(m, ci.exc_parent))
        e_call_rt_void(m, f, "pa_exc_register", [ns, ps])
        if ci.rich == 0:
            return
        # Rich exceptions continue with normal class layout (methods/vtable/class
        # metadata); no ctor wrapper or class object singleton (shape for the entry
        # module when the class value is unused).
    # Single inheritance: the vtable first inherits the base class (base classdef
    # lowered earlier); inherited __init__ direct-call target = declaring class impl.
    # Multiple inheritance merges base vtables in MRO order (slots allocated globally
    # by method name, earlier MRO wins; no adjustor thunks -- prescan rejects shapes
    # needing slot shifts).
    if len(ci.mro) > 1:
        mi_merge_vtable(m.imports, ci)
    elif ci.base_cid >= 0:
        b: Cls = m.imports.registry.items[ci.base_cid]
        jb: int = 0
        while jb < len(b.vtable):
            ci.vtable[jb] = b.vtable[jb]
            jb += 1
    if ci.modcls_base_ci >= 0:
        # Imported base method implementation symbols fill ext slots first; own overrides clear them later.
        pymodcls_fill_vtable(m.imports, ci)
    mi0: int = cls_lk_find(ci, "__init__")
    if mi0 >= 0:
        oi0: int = ci.lk_owner[mi0]
        if oi0 >= 0 and oi0 != ci.cid:
            # Inherited custom-decorated __init__ must go through the vtable slot
            # (forwarding trampoline); the construction point cannot call the original impl.
            if m.imports.registry.items[oi0].method_kinds[ci.lk_own[mi0]] == METHOD_DECORATED:
                ci.init_fidx = -1
            else:
                ci.init_fidx = m.imports.registry.items[oi0].method_fidx[ci.lk_own[mi0]]
    # 1) method bodies (compiled in declaration order; vtable slots filled at compile time -> decides later devirt shape).
    j: int = 0
    while j < ci.own_n:
        fi: int = len(m.funcs)
        if ci.method_flags[j].is_generator:
            # Generator method = resume (fi) + creation wrapper (fi+1); the vtable slot points to the wrapper.
            wfi2: int = compile_gen_method(m, ci, j, fi)
            ci.method_fidx[j] = wfi2
            if ci.method_kinds[j] == METHOD_DECORATED:
                ci.vtable[ci.method_slots[j]] = compile_deco_method_trampoline(m, ci, j)
            else:
                ci.vtable[ci.method_slots[j]] = wfi2
        elif method_is_async(ci, j):
            # Async method = resume (fi) + creation wrapper (fi+1); the vtable slot
            # points to the wrapper (function body compile returns cidx = wrapper index).
            wfi: int = compile_async_method(m, ci, j, fi)
            ci.method_fidx[j] = wfi
            if ci.method_kinds[j] == METHOD_DECORATED:
                ci.vtable[ci.method_slots[j]] = compile_deco_method_trampoline(m, ci, j)
            else:
                ci.vtable[ci.method_slots[j]] = wfi
        else:
            compile_method(m, ci, j, fi)
            ci.method_fidx[j] = fi
            if ci.method_kinds[j] == METHOD_DECORATED:
                ci.vtable[ci.method_slots[j]] = compile_deco_method_trampoline(m, ci, j)
            else:
                ci.vtable[ci.method_slots[j]] = fi
            if ci.methods[j] == "__init__":
                # Decorated __init__ must also go through the vtable slot (trampoline);
                # a direct call to the original impl silently skips the decorator
                # (both side effects and wrapper semantics lost).
                if ci.method_kinds[j] == METHOD_DECORATED:
                    ci.init_fidx = -1
                else:
                    ci.init_fidx = fi
                ci.init_slot = ci.method_slots[j]
        j += 1
    j = 0
    while j < ci.own_n:
        s0: int = ci.method_slots[j]
        if s0 >= 0 and s0 < len(ci.vtable_ext):
            ci.vtable_ext[s0] = ""
        j += 1
    # Runtime registration of class methods: write this class's declared plain
    # methods into the runtime dynamic dispatch table as "qualified.method -> slot";
    # FileLike classes (both read and write methods) register unconditionally, other
    # classes only when the lang_gaps gate is on (asm is byte-identical when off).
    # Position: after method body compilation, before the ctor wrapper.
    has_read: bool = False
    has_write: bool = False
    jr: int = 0
    while jr < ci.own_n:
        if ci.methods[jr] == "read":
            has_read = True
        elif ci.methods[jr] == "write":
            has_write = True
        jr += 1
    reg_lg: int = m.facts.language_gaps
    if reg_lg == 0 and has_read and has_write:
        reg_lg = 1
    if reg_lg == 1:
        jr = 0
        while jr < ci.own_n:
            ms: int = ci.method_slots[jr]
            if ms >= 0:
                qv: int = e_const_str(m, f, intern_str(m, ci.qual))
                mv: int = e_const_str(m, f, intern_str(m, ci.methods[jr]))
                sv: int = e_const_int(m, f, ms)
                e_call_rt_void(m, f, "pa_method_register", [qv, mv, sv])
            jr += 1
    if ci.rich == 1 and m.identity.entry == 1:
        # Rich exception classes have no __pa_new wrapper / class object global (raise construction points use obj.new directly).
        return
    # Register hidden globals for class body evaluation of field defaults first
    # (the ctor wrapper reads them; pre-registration loop of class lowering).
    jd0: int = 0
    while jd0 < ci.own_field_n:
        if ci.own_defaults[jd0] == 1:
            gd: str = ("__pyadamas$cbv$" + ci.name + "$" +
                       ci.fields[ci.pre_field_n + jd0])
            gadd(m, gd, ci.field_tys[ci.pre_field_n + jd0])
        jd0 += 1
    # 2) ctor wrapper (also writes the __new function value into the main function's current frame).
    compile_ctor(m, f, ci)
    # 2.5) class body statement evaluation (after ctor, before class object creation).
    gen_class_body(m, f, env, ci, n)
    if not ci.need_class_obj:
        return
    # 3) class object registration (tail of class definition lowering).
    fty: str = ""
    if len(ci.init_meta) > 0:
        fty = meth_fty(m.imports, ci.init_ptys, ci.init_meta, IR_NONE)
    else:
        fty = ty_func(ci.init_ptys, IR_NONE)
    ngi: int = gfind(m, "__pyadamas$new$" + ci.name)
    if ngi < 0:
        unsup("ctor global missing: " + ci.name)
    ctor: int = e_load_global(m, f, ngi, fty)
    vtable: int = builder_def(m, f, IR_INT, rec_reference("class.addr", ci.cid))
    cidv: int = e_const_int(m, f, ci.cid)
    namev: int = e_const_str(m, f, intern_str(m, ci.qual))
    cty: str = "type[" + ci.name + "]"
    obj: int = e_call_rt(m, f, "pa_class_new", cty, [cidv, ctor, vtable, namev])
    rc_temp_push_borrowed(m, f, obj)
    # Create the class object global after class body evaluation to keep hidden global order.
    # With class decorators the class object first binds the hidden global
    # __pyadamas$classdeco$C (bind_name_value(hidden) convention; classdeco global
    # registered before class global); gen_class_decos stores the decorator chain
    # result into __pyadamas$class$C at the end.
    gci: int = -1
    if len(ci.dec_nodes) > 0:
        gdi: int = gadd(m, "__pyadamas$classdeco$" + ci.name, "unknown")
        store_global_src(m, f, gdi, obj, cty)
    else:
        gadd(m, "__pyadamas$class$" + ci.name, cty)
        gci = gfind(m, "__pyadamas$class$" + ci.name)
        if gci < 0:
            unsup("class global missing: " + ci.name)
        store_global(m, f, gci, obj)

# Module-level global scan (global promotion / scan_globals).
def scan_add_name(tg: Node, out: list[str]) -> None:
    scan_add_target(tg, out)

def scan_add_str(out: list[str], nm: str) -> None:
    # from-import binding names occupy a module-level global slot (same as global promotion).
    for item in out:
        if item == nm:
            return
    out.append(nm)

def scan_globals(m: IrMod, stmts: list[Node], out: list[str], hout: list[str]) -> None:
    imports_ctx: PyImportContext = m.imports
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
                        scan_add_name(st.groups[j].kids[0], out)
                    j += 1
            elif h == "AnnAssign" or h.startswith("AugAssign("):
                scan_add_name(grp(st, "target:")[0], out)
        elif k == "IF":
            j = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:":
                    scan_globals(m, st.groups[j].kids, out, hout)
                elif st.groups[j].label == "orelse:":
                    scan_globals(m, st.groups[j].kids, out, hout)
                j += 1
        elif k == "WHILE":
            scan_globals(m, grp(st, "body:"), out, hout)
            og: list[Node] = maybe_grp(st, "orelse:")
            if og:
                scan_globals(m, og, out, hout)
        elif k == "FOR":
            scan_add_name(grp(st, "target:")[0], out)
            scan_globals(m, grp(st, "body:"), out, hout)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if og2:
                scan_globals(m, og2, out, hout)
        elif k == "TRY":
            # Global promotion: module-level try except-as binding names also occupy
            # a module-level global slot (IR type unknown), ordered after try.body
            # names and before orelse/finalbody. Handler bodies are scanned too.
            scan_globals(m, grp(st, "body:"), out, hout)
            j = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if lab.startswith("except "):
                    hn: str = strip_sp_l(lab[7:len(lab) - 1])
                    if hn != "":
                        scan_add_str(out, hn)
                        scan_add_str(hout, hn)
                    scan_globals(m, st.groups[j].kids, out, hout)
                j += 1
            scan_globals(m, st.elsebody, out, hout)
            fin: list[Node] = maybe_grp(st, "finally:")
            if fin:
                scan_globals(m, fin, out, hout)
        elif k == "WITH":
            # with ... as x target names occupy module-level global slots, then scan with.body.
            j = 0
            while j < len(st.labels):
                scan_add_str(out, st.labels[j])
                j += 1
            j = 0
            while j < len(st.groups):
                scan_globals(m, st.groups[j].kids, out, hout)
                j += 1
        elif k == "MATCH":
            pj: int = 0
            while pj < len(st.patterns):
                pnames: list[str] = []
                mt_scan_pat_names(st.patterns[pj], pnames)
                pk: int = 0
                while pk < len(pnames):
                    scan_add_str(out, pnames[pk])
                    scan_add_str(hout, pnames[pk])
                    pk += 1
                pj += 1
            j = 0
            while j < len(st.groups):
                scan_globals(m, st.groups[j].kids, out, hout)
                j += 1
        elif k == "FUNCDEF":
            nm: str = head_args(st.head)
            j2: int = 0
            while j2 < len(out):
                if out[j2] == nm:
                    break
                j2 += 1
            if j2 >= len(out):
                out.append(nm)
        elif k == "CLASSDEF":
            nmc: str = head_args(st.head)
            jc: int = 0
            foundc: bool = False
            while jc < len(out):
                if out[jc] == nmc:
                    foundc = True
                jc += 1
            if not foundc:
                out.append(nmc)
        elif k == "LEAF" and st.head[0:7] == "Import ":
            # native module import is only a name declaration and produces no global
            # name (the IR globals table only has __name__/__file__/user globals).
            # Non-native modules fail closed in mod_scan_imports.
            pass
        elif k == "LEAF" and st.head[0:11] == "ImportFrom(":
            # Modeled from-import binding names occupy module-level global slots
            # (same as global promotion); unmodeled members do not enter globals and
            # are left to gen_stmt to fail closed in statement order (first-error order).
            labs: list[str] = st.imp_names if len(st.imp_names) == len(st.labels) else st.labels
            j: int = 0
            while j < len(labs):
                if labs[j] == "*":
                    k2: int = 0
                    while k2 < len(imports_ctx.star_names):
                        scan_add_str(out, imports_ctx.star_names[k2])
                        k2 += 1
                    j += 1
                    continue
                # native member table first; pure Python module from-import bindings
                # occupy the global slot with the module interface type (same as global promotion).
                gty_f: str = mod_glob_ty(imports_ctx, labs[j])
                if gty_f == "":
                    gty_f = pymod_from_ty(imports_ctx, labs[j])
                if gty_f != "":
                    scan_add_str(out, labs[j])
                j += 1
        i += 1
