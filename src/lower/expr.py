# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

def prescan_classes(m: IrMod, body: list[Node]) -> None:
    dc_expand_module(m, body)
    mi_flatten_class_bodies(body)
    body = class_layout_nodes(m, body)
    # Pass 1: register class names before parsing annotations.
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "CLASSDEF":
            nm: str = head_args(st.head)
            if nm in m.imports.registry.declared:
                unsup("duplicate class " + nm)
            m.imports.registry.declared.add(nm)
            m.imports.registry.names.append(nm)
        i += 1
    # Pass 2: scan class bodies (fields, method signatures, slots).
    i = 0
    while i < len(body):
        st = body[i]
        if st.kind != "CLASSDEF":
            i += 1
            continue
        ci: Cls = Cls(len(m.imports.registry.items), head_args(st.head))
        ci.qual = m.identity.runtime_name + "." + ci.name
        plain_ok: bool = True
        if len(st.kids) != 0:
            plain_ok = False
        if len(st.kw_defaults) != 0:
            plain_ok = False
        if len(st.dec_exprs) != 0 or len(st.decorators) != 0:
            plain_ok = False
        if st.line <= 0:
            plain_ok = False
        nm0: str = head_args(st.head)
        if nm0 in m.semantic.dataclasses:
            plain_ok = False
        if nm0.startswith("__pyadamas$"):
            plain_ok = False
        ci.plain_base_free = plain_ok
        if len(st.kids) > 0:
            # Single/multiple inheritance and custom exception bases; super() is unmodeled.
            kb0: int = 0
            while kb0 < len(st.kids):
                bn0: Node = st.kids[kb0]
                if not is_name_expr(bn0):
                    # Attribute-form imported class bases treat as empty base (no inherited layout).
                    if enum_modcls_attr_base(m.imports, bn0) >= 0:
                        pymodcls_base_attach(m.imports, ci, enum_modcls_attr_base(m.imports, bn0))
                        kb0 += 1
                        continue
                    unsup("class base expression")
                bnm: str = head_args(bn0.head)
                bidx: int = cls_find(m.imports, bnm)
                if bidx >= 0:
                    bci: Cls = m.imports.registry.items[bidx]
                    if bci.is_exc == 1:
                        if bci.rich == 1:
                            ci.bases.append(bidx)
                            ci.rich = 1
                        ci.is_exc = 1
                        ci.exc_parent = exc_local_key(m, bci.name)
                    else:
                        ci.bases.append(bidx)
                elif is_exc_name(bnm):
                    ci.is_exc = 1
                    ci.exc_parent = bnm
                else:
                    if not abs_try_base(m.imports, body, ci, bnm):
                        if not enum_base_resolve(m.imports, body, ci, bnm):
                            unsup("class base " + bnm + " is not a supported class")
                kb0 += 1
            if len(ci.bases) > 0:
                # base_cid tracks the first regular base (init/default chains).
                ci.base_cid = ci.bases[0]
                ci.base_name = m.imports.registry.items[ci.base_cid].name
            if ci.modcls_base_ci >= 0 and len(ci.bases) > 0:
                unsup("mixed local/imported base not modeled: " + ci.name)
        if len(st.dec_exprs) > 0:
            # Class decorators apply after class object creation; @dataclass is already expanded.
            ci.dec_nodes = st.dec_exprs
        bs: list[Node] = grp(st, "body:")
        # Declaration-order method index map for class-body method aliases.
        bms: dict[str, int] = {}
        j = 0
        while j < len(bs):
            b: Node = bs[j]
            if b.kind == "LABELED" and b.head == "AnnAssign":
                tg: Node = grp(b, "target:")[0]
                if not is_name_expr(tg):
                    unsup("field target")
                fname: str = head_args(tg.head)
                fty: str = cls_ann_ty(m.imports, grp(b, "annotation:")[0],
                                      "field " + ci.name + "." + fname)
                # Annotated class body assignments declare fields; defaults evaluate once into
                # __pyadamas$cbv$C$x at class creation.
                vals_d: list[Node] = maybe_grp(b, "value:")
                if vals_d:
                    if vals_d[0].kind == "BIN" and vals_d[0].head[0:8] == "Lambda(":
                        unsup("field default lambda")
                    # Non-literal defaults also evaluate once in gen_class_body into the shared global.
                    ci.own_defaults.append(1)
                    ci.own_default_nodes.append(vals_d[0])
                else:
                    ci.own_defaults.append(0)
                    ci.own_default_nodes.append(Node())
                if ci.is_enum == 1:
                    # Enum classes cannot declare fields.
                    unsup("enum class '" + ci.name + "' cannot declare fields")
                ci.fields.append(fname)
                ci.field_tys.append(fty)
            elif b.kind == "LABELED" and b.head == "Assign":
                # Unannotated class attributes: narrow subset of single Name = literal constant.
                atgt: list[Node] = grp(b, "target:")
                avals: list[Node] = grp(b, "value:")
                if len(atgt) != 1 or len(avals) != 1:
                    unsup("class body assignment target")
                if not is_name_expr(atgt[0]):
                    unsup("class body assignment target")
                anm: str = head_args(atgt[0].head)
                # Method aliases in class body share the target slot without emitting IR.
                if is_name_expr(avals[0]):
                    vnm: str = head_args(avals[0].head)
                    aj: int = bms.get(vnm, -1)
                    if aj >= 0:
                        cls_body_alias(m.imports, ci, anm, aj)
                        bms[anm] = len(ci.methods) - 1
                        j += 1
                        continue
                # Dunder class vars (e.g. __slots__) evaluate as module-level statements with no layout effect.
                if (anm.startswith("__") and len(anm) > 3 and
                        anm[len(anm) - 2:len(anm)] == "__" and anm != "__match_args__"):
                    j += 1
                    continue
                if anm == "__match_args__":
                    # Collect __match_args__ only for literal string-constant tuples; else fail closed.
                    ci.match_args = match_args_lit(avals[0])
                if ci.is_enum == 1:
                    # Enum body assignments register int-literal members and corresponding class attrs.
                    if not enum_member_lit(avals[0]):
                        unsup("enum member '" + anm + "' must have an int literal value " +
                              "(auto()/expressions are not supported yet)")
                    enum_member_add(ci, anm, enum_member_val(avals[0]))
                    ci.class_attrs.append(anm)
                    ci.class_attr_tys.append(ci.name)
                    ci.class_attr_gis.append(-1)
                    j += 1
                    continue
                aty: str = cls_lit_ty(avals[0])
                # Non-literal class attrs defer typing to class body; earlier method refs fail closed.
                ci.class_attrs.append(anm)
                ci.class_attr_tys.append(aty)
                ci.class_attr_gis.append(-1)
            elif b.kind == "FUNCDEF":
                mn: str = head_args(b.head)
                if abs_decs_abstract(b):
                    abs_own_mark(ci, mn)
                # Method call_sig excludes self; call sites bind via lower_methodargs.meth_bind_args.
                asy_m: int = b.head.find(" async")
                mdecs: list[Node] = grp_all(b, "decorator:")
                mkind: int = meth_kind_of_dec(mdecs)
                if mkind == METHOD_DECORATED and len(mdecs) == 1 and abs_decs_abstract(b):
                    mkind = 0
                # Custom method decorator chains (mkind=9) apply bottom-up into __pa_cattr_<C>_<m>
                # and route the vtable slot through a forwarding trampoline.
                pn: list[str] = abi_param_names(b)
                # staticmethod omits self; classmethod takes cls as first param.
                if mkind != 1 and len(pn) < 1:
                    unsup("method without self")
                pt: list[str] = meth_ptlist(m.imports, ci.name, mn, b, pn, b.dc_synth, mkind)
                # Unannotated method return stays "" for inference.
                rtgm: list[str] = gen_method_rt(m, ci.name + "." + mn, b,
                                                inf_ret_or_empty(m.imports, b), asy_m)
                rt: str = rtgm[0]
                gm: str = rtgm[1]
                ci.methods.append(mn)
                ci.method_defs.append(b)
                ci.method_pnames.append(pn)
                ci.method_ptys.append(pt)
                ci.method_rets.append(rt)
                # Property slots use @get:/@set: prefixes to avoid colliding with method names.
                if mkind == 3:
                    ci.method_slots.append(slot_for(m.imports, "@get:" + mn))
                elif mkind == 4:
                    ci.method_slots.append(slot_for(m.imports, "@set:" + mn))
                elif mkind == 5:
                    ci.method_slots.append(slot_for(m.imports, "@del:" + mn))
                else:
                    ci.method_slots.append(slot_for(m.imports, mn))
                ci.method_fidx.append(-1)
                ci.method_meta.append(meth_meta(b, mkind))
                ci.method_kinds.append(mkind)
                ci.method_deco_tys.append("")
                ci.method_flags.append(MethodFlags(gm != "", False))
                bms[mn] = len(ci.methods) - 1
                if mn == "__init__":
                    ci.init_slot = ci.method_slots[len(ci.method_slots) - 1]
                    ci.init_pnames = []
                    ci.init_ptys = []
                    k = 1
                    while k < len(pn):
                        ci.init_pnames.append(pn[k])
                        ci.init_ptys.append(pt[k])
                        k += 1
            elif b.kind == "LEAF" and b.head == "Pass":
                pass
            else:
                unsup("class body statement")
            j += 1
        if ci.is_enum == 1:
            enum_layout_fields(ci)
        ci.own_n = len(ci.methods)
        if ci.is_exc == 1 and (len(ci.fields) > 0 or len(ci.methods) > 0):
            # Exceptions with fields or methods use real instance layout.
            ci.rich = 1
        # Non-entry modules still export ctors; register class object only when used as value/base/decorated.
        if m.identity.entry == 0 and len(ci.dec_nodes) == 0:
            ci.need_class_obj = (cls_used_as_base(body, ci.name) or
                                 cls_val_used_list(body, ci.name) == 1)
        if m.imports.registry.by_name.get(ci.name, -1) < 0:
            m.imports.registry.by_name[ci.name] = len(m.imports.registry.items)
        m.imports.registry.items.append(ci)
        i += 1
    i = 0
    while i < len(m.imports.registry.items):
        cls_mro_build(m.imports, m.imports.registry.items[i])
        i += 1
    # Prepend base explicit fields before implicit-field scanning so writes to
    # self.<base_field> are not mistaken for new implicit fields.
    ext: list[str] = []
    imp_collect_ext(body, ext)
    i = 0
    while i < len(m.imports.registry.items):
        ci = m.imports.registry.items[i]
        if ci.is_enum == 1:
            # own_field_n counts declared fields only (enum value/name are appended at finalize).
            ci.own_field_n = len(ci.fields) - 2
        else:
            ci.own_field_n = len(ci.fields)
        if ci.modcls_base_ci >= 0:
            own0: int = len(ci.fields)
            bf: tuple[list[str], list[str]] = pymodcls_all_fields(m.imports, ci.modcls_base_ci)
            ci.fields = bf[0] + ci.fields
            ci.field_index = BindingIndex(0)
            ci.field_tys = bf[1] + ci.field_tys
            ci.pre_field_n = len(bf[0])
            ci.own_field_n = own0
        if len(ci.mro) > 1:
            # Prepend all MRO base fields during implicit-field scanning before final layout.
            mi_scan_prefix(m.imports, ci)
        imp_scan_class(m.imports, ci, ext)
        i += 1
    # Backfill monomorphic empty-list implicit field holes before finalizing layout.
    imp_infer_holes(m, body, ext)
    # Backfill bare-container field holes before imp_layout_class emits GC layout bits.
    imp_fill_field_holes(m, body)
    i = 0
    while i < len(m.imports.registry.items):
        ci = m.imports.registry.items[i]
        imp_layout_class(ci)
        if len(ci.mro) > 1:
            # Final layout: layout-base prefix, other non-prefix bases' own fields, then own fields;
            # non-layout base field shifts are fixed by call-site delta or vtable thunk.
            mi_finalize_layout(m.imports, ci)
            mi_check_layout(ci)
        ci.own_fields = []
        ci.own_field_tys = []
        k = ci.pre_field_n
        while k < len(ci.fields):
            ci.own_fields.append(ci.fields[k])
            ci.own_field_tys.append(ci.field_tys[k])
            k += 1
        i += 1
    # Build inherited method lookup, inherited __init__ sig, sealed set, and cowed_attrs.
    cattr_mark_module(m.imports, body)
    i = 0
    while i < len(m.imports.registry.items):
        cls_build_lk(m.imports, m.imports.registry.items[i])
        i += 1
    # Reject direct instantiation of abstract classes.
    abs_check_ctors(m.imports, body)
    i = 0
    while i < len(m.imports.registry.items):
        ci = m.imports.registry.items[i]
        mi0: int = cls_lk_find(ci, "__init__")
        if mi0 >= 0:
            ci.init_slot = ci.lk_slots[mi0]
            ci.init_pnames = []
            ci.init_ptys = []
            pn0: list[str] = ci.lk_pnames[mi0]
            pt0: list[str] = ci.lk_ptys[mi0]
            k = 1
            if ci.lk_owner[mi0] <= -2:
                # Imported base __init__ parameter list omits self.
                ci.init_pm_row = ci.lk_own[mi0]
                k = 0
            else:
                ci.init_meta = m.imports.registry.items[ci.lk_owner[mi0]].method_meta[ci.lk_own[mi0]]
            while k < len(pt0):
                if pt0[k] != "*":
                    ci.init_pnames.append(pn0[k])
                    ci.init_ptys.append(pt0[k])
                k += 1
        i += 1
    for declaration in m.imports.registry.items:
        declaration.sealed = declaration.is_exc == 0
    for subclass in m.imports.registry.items:
        mi_sealed_remove(m.imports, subclass)
    # Pass 3: vtable size equals total unique interned method names; empty slots are -1.
    i = 0
    while i < len(m.imports.registry.items):
        nslots: int = len(m.imports.registry.slots)
        j = 0
        while j < nslots:
            m.imports.registry.items[i].vtable.append(-1)
            m.imports.registry.items[i].vtable_ext.append("")
            j += 1
        i += 1

def const_inner(h: str) -> str:
    return h[9:len(h) - 1]

def node_has_label(n: Node, lab: str) -> bool:
    # parser.py tags float literals via labels (omitted from ast dump).
    i: int = 0
    while i < len(n.labels):
        if n.labels[i] == lab:
            return True
        i += 1
    return False

def list_elem_ty(m: IrMod, env: Env, n: Node) -> str:
    if n.params == "mixed_args":
        return "unknown"
    return list_elem_ty2(m, env, n)

def key_kind_of(t: str) -> int:
    # Hash/compare kind: 0 int/bool, 1 str, 2 float, 3 other (machine word).
    if t == IR_INT or t == IR_BOOL or t == IR_NONE or is_fixed_wide_ty(t):
        return 0
    if t == IR_STR or t == "bytes":
        return 1
    if t == IR_FLOAT:
        return 2
    return 3

def own_kind_of(imports_ctx: PyImportContext, t: str) -> int:
    if is_heap(imports_ctx, t) == 1:
        return 1
    # own_kind for unknown and explicit unions is 2 (conservative retain/registry release).
    if t == "unknown" or ty_union_domain(t) == 1:
        return 2
    return 0
def dict_literal_ty(m: IrMod, env: Env, n: Node) -> str:
    return dict_literal_ty_full(m, env, n)

def is_sys_mod(n: Node) -> bool:
    if n.kind == "LEAF" and n.head == "Name(sys)":
        return True
    return False
def is_time_mod(n: Node) -> bool:
    if n.kind == "LEAF" and n.head == "Name(time)":
        return True
    return False
def is_os_mod(n: Node) -> bool:
    if n.kind == "LEAF" and n.head == "Name(os)":
        return True
    return False
def is_slice_node(n: Node) -> bool:
    # Slice node carries lower:/upper:/step: groups.
    if n.kind == "LABELED" and n.head == "Slice":
        return True
    return False
def slice_bound(m: IrMod, f: IrFn, env: Env, sl: Node, lab: str) -> int:
    # Omitted slice bounds emit INT64_MIN sentinel; int | None bounds convert None
    # back to INT64_MIN via pa_slice_bound_opt.
    ns: list[Node] = maybe_grp(sl, lab)
    if not ns:
        return e_const_int(m, f, INT64_MIN_V)
    v: int = gen_expr(m, f, env, ns[0])
    bty: str = expr_type(m, env, ns[0])
    if m.policy.dynamic_values:
        if bty == IR_NONE:
            return e_const_int(m, f, INT64_MIN_V)
        if ty_opt_inner(bty) == IR_INT:
            return e_call_rt(m, f, "pa_slice_bound_opt", IR_INT, [v])
    return coerce(m, f, v, bty, IR_INT)
def slice_bound_opt(m: IrMod, f: IrFn, env: Env, sl: Node, lab: str) -> int:
    # slice object fields store pa_dyn_none() for omitted bounds.
    ns: list[Node] = maybe_grp(sl, lab)
    if not ns:
        return e_call_rt(m, f, "pa_dyn_none", "int | None", [])
    v: int = gen_expr(m, f, env, ns[0])
    return coerce(m, f, v, expr_type(m, env, ns[0]), "int | None")
def type_alias_text(n: Node) -> str:
    if is_name_expr(n):
        return head_args(n.head)
    if n.kind == "LEAF" and n.head[0:9] == "Constant(":
        inner: str = const_inner(n.head)
        if inner == "None":
            return "None"
        return inner
    if n.kind == "SEQ" and n.head == "Tuple":
        s: str = ""
        i: int = 0
        while i < len(n.kids):
            if i > 0:
                s += ", "
            s += type_alias_text(n.kids[i])
            i += 1
        return s
    if n.kind == "BIN" and n.head == "Subscript" and len(n.kids) == 2:
        return type_alias_text(n.kids[0]) + "[" + type_alias_text(n.kids[1]) + "]"
    unsup("type alias expression")
    return ""
def gen_slice_value(m: IrMod, f: IrFn, env: Env, sl: Node) -> int:
    # First-class slice values store None singleton for omitted fields dynamically,
    # or INT64_MIN sentinel in canonical mode.
    start: int = 0
    stop: int = 0
    step: int = 0
    if m.policy.dynamic_values:
        start = slice_bound_opt(m, f, env, sl, "lower:")
        stop = slice_bound_opt(m, f, env, sl, "upper:")
        step = slice_bound_opt(m, f, env, sl, "step:")
    else:
        start = slice_bound(m, f, env, sl, "lower:")
        stop = slice_bound(m, f, env, sl, "upper:")
        step = slice_bound(m, f, env, sl, "step:")
    v: int = e_call_rt(m, f, "pa_slice_new", "slice", [start, stop, step])
    rc_temp_push_borrowed(m, f, v)
    return v
