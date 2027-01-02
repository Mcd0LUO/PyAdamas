# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

def struct_find(table: CDeclarations, nm: str) -> int:
    return table.layout_ids.get(nm, -1)

def c_kind_size(k: str) -> int:
    # Storage size in bytes for C scalar kinds (pointers/i64/f64 are 8).
    if k in ("i", "W", "f", "b"):
        return 8
    if k in ("d", "u", "F"):
        return 4
    if k in ("h", "H"):
        return 2
    if k in ("x", "X", "B"):
        return 1
    return -1

def c_kind_meta(table: CDeclarations, k: str) -> list[int]:
    # Return [size, natural_align], or [-1, -1] for unknown/incomplete nested structs.
    if k.startswith("T"):
        si: int = struct_find(table, k[1:])
        if si < 0:
            return [-1, -1]
        return [table.layouts[si].size, table.layouts[si].align]
    if k.startswith("A"):
        pf: int = k.find("_")
        if pf <= 1 or pf + 1 >= len(k):
            return [-1, -1]
        cnt: int = int(k[1:pf])
        em: list[int] = c_kind_meta(table, k[pf + 1:])
        if em[0] < 0 or cnt < 0:
            return [-1, -1]
        return [em[0] * cnt, em[1]]
    sz: int = c_kind_size(k)
    if sz < 0:
        return [-1, -1]
    return [sz, sz]

def struct_define_flags(table: CDeclarations, nm: str, fnames: list[str], ftys: list[str],
                        fkinds: list[str], unionf: int, packedf: int) -> int:
    # Publish only complete layouts; unresolved nested value types retry during prescan.
    existing: int = struct_find(table, nm)
    if existing >= 0:
        return existing
    layout: CLayout = CLayout(nm, unionf, packedf)
    for i, name in enumerate(fnames):
        meta: list[int] = c_kind_meta(table, fkinds[i])
        if meta[0] < 0 or meta[1] <= 0:
            return -1
        layout.append_field(name, ftys[i], fkinds[i], meta[0], meta[1])
    layout.finish()
    index: int = len(table.layouts)
    table.layout_ids[nm] = index
    table.layouts.append(layout)
    return index


def struct_define(table: CDeclarations, nm: str, fnames: list[str], ftys: list[str],
                  fkinds: list[str]) -> int:
    return struct_define_flags(table, nm, fnames, ftys, fkinds, 0, 0)


def struct_size(table: CDeclarations, nm: str) -> int:
    si: int = struct_find(table, nm)
    if si < 0:
        return -1
    return table.layouts[si].size


def struct_field_idx(table: CDeclarations, nm: str, attr: str) -> int:
    si: int = struct_find(table, nm)
    if si >= 0:
        for i, field in enumerate(table.layouts[si].fields):
            if field.name == attr:
                return i
    return -1


def struct_field(table: CDeclarations, nm: str, attr: str) -> CField:
    pos: int = struct_field_idx(table, nm, attr)
    if pos < 0:
        unsup("struct '" + nm + "' has no field '" + attr + "'")
    return table.layouts[table.layout_ids[nm]].fields[pos]


def struct_field_ty(table: CDeclarations, nm: str, attr: str) -> str:
    return struct_field(table, nm, attr).ty


def struct_field_kind(table: CDeclarations, nm: str, attr: str) -> str:
    pos: int = struct_field_idx(table, nm, attr)
    if pos < 0:
        return ""
    return table.layouts[table.layout_ids[nm]].fields[pos].kind


def struct_base_ty(table: CDeclarations, t: str) -> str:
    # Value structs and ptr[struct] share the same payload field access layout.
    if t == "":
        return ""
    p: int = t.find(" | None")
    if p > 0:
        t = t[:p]
    if struct_find(table, t) >= 0:
        return t
    if t[0:4] == "ptr[" and t[len(t) - 1:len(t)] == "]":
        inner: str = t[4:len(t) - 1]
        if struct_find(table, inner) >= 0:
            return inner
    return ""

def struct_prescan_stmts(table: CDeclarations, defaults: dict[str, Node], stmts: list[Node],
                         known: list[str], nested: int = 0) -> int:
    added: int = 0
    for st in stmts:
        if st.kind == "STRUCTDEF":
            nm: str = head_args(st.head)
            if nested != 0:
                unsup("struct definition must be at module scope: " + nm)
            if nm in table.structs:
                unsup("duplicate struct definition " + nm)
            if struct_find(table, nm) >= 0:
                continue
            flags: list[int] = struct_decorators_flags(st)
            fnames: list[str] = []
            ftys: list[str] = []
            fkinds: list[str] = []
            ok: bool = True
            for g_n in st.groups:
                lab: str = g_n.label
                if lab.startswith("field ") and lab[len(lab) - 1:len(lab)] == ":":
                    fnm: str = lab[6:len(lab) - 1]
                    if fnm in fnames:
                        unsup("duplicate field '" + fnm + "' in struct '" + nm + "'")
                    if len(g_n.kids) != 1:
                        ok = False
                    else:
                        meta: list[str] = struct_field_meta(table, g_n.kids[0], known)
                        if meta[0] == "" or meta[1] == "":
                            ok = False
                        else:
                            fnames.append(fnm)
                            ftys.append(meta[0])
                            fkinds.append(meta[1])
            if ok:
                local_defs: dict[str, Node] = {}
                struct_collect_defaults(st, nm, fnames, fkinds, flags[0], local_defs)
                if struct_define_flags(table, nm, fnames, ftys, fkinds, flags[0], flags[1]) >= 0:
                    for dk in local_defs:
                        defaults[dk] = local_defs[dk]
                    added += 1
        else:
            sub_nested: int = nested
            if st.kind == "FUNCDEF" or st.kind == "ASYNCFUNCDEF" or st.kind == "CLASSDEF":
                sub_nested = 1
            for g2 in st.groups:
                added += struct_prescan_stmts(table, defaults, g2.kids, known, sub_nested)
            added += struct_prescan_stmts(table, defaults, st.kids, known, sub_nested)
            added += struct_prescan_stmts(table, defaults, st.elsebody, known, sub_nested)
    return added

def struct_prescan(table: CDeclarations, defaults: dict[str, Node], body: list[Node]) -> None:
    known: list[str] = []
    struct_collect_names(body, known)
    while struct_prescan_stmts(table, defaults, body, known, 0) > 0:
        pass

def c_type_size(options: LowerOptions, nm: str) -> int:
    if nm == "int" or nm == "int64" or nm == "i64" or nm == "uint64" or nm == "u64" or nm == "float" or nm == "f64" or nm == "float64" or nm == "double" or nm == "ptr" or ((nm in ("long", "ulong")) and options.target.long_bits == 64):
        return 8
    if nm in ("int32", "i32", "uint32", "u32", "float32", "f32", "long", "ulong"):
        return 4
    if nm in ("int16", "i16", "short", "uint16", "u16", "ushort"):
        return 2
    if nm in ("int8", "i8", "uint8", "u8", "uchar", "bool", "char"):
        return 1
    return -1

def c_struct_attr_name(m: IrMod, n: Node) -> str:
    if not is_attribute_expr(n) or len(n.kids) != 1:
        return ""
    if not is_name_expr(n.kids[0]):
        return ""
    alias: str = head_args(n.kids[0].head)
    if not cabi_is_alias(m, alias):
        return ""
    return n.head[11:len(n.head) - 1]

def sizeof_node_size(m: IrMod, env: Env, n: Node) -> int:
    if is_name_expr(n):
        nm: str = head_args(n.head)
        cs: int = c_type_size(m.options, nm)
        if cs >= 0:
            return cs
        ss: int = struct_size(m.semantic.c_imports, nm)
        if ss >= 0:
            return ss
    if n.kind == "BIN" and n.head == "Subscript" and len(n.kids) == 2:
        if n.kids[0].kind == "LEAF" and n.kids[0].head == "Name(ptr)":
            return 8
    sa: str = c_struct_attr_name(m, n)
    if sa != "":
        ss2: int = struct_size(m.semantic.c_imports, sa)
        if ss2 >= 0:
            return ss2
    t: str = ""
    t = expr_type(m, env, n)
    sb: str = struct_base_ty(m.semantic.c_imports, t)
    if sb != "":
        return struct_size(m.semantic.c_imports, sb)
    return -1

def struct_builtin_free(m: IrMod, env: Env, cnm: str) -> bool:
    # User definitions shadowing the same name take precedence as normal calls.
    if fn_find(m, cnm) > 0 or cls_find(m.imports, cnm) >= 0 or struct_find(m.semantic.c_imports, cnm) >= 0:
        return False
    if gfind(m, cnm) >= 0 or env.find(cnm) >= 0:
        return False
    return True

def sizeof_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1 or call_has_keywords(n) == 1:
        unsup("sizeof() takes exactly one positional argument")
    sz: int = sizeof_node_size(m, env, args[0])
    if sz < 0:
        unsup("sizeof() expects a struct type or value")
    return e_const_int(m, f, sz)

def addr_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1 or call_has_keywords(n) == 1:
        unsup("addr() takes exactly one positional argument")
    apty: str = struct_field_addr_target(m, env, args[0])
    if apty != "":
        rbt: str = expr_type(m, env, args[0].kids[0])
        afld: CField = struct_field(m.semantic.c_imports, struct_base_ty(m.semantic.c_imports, rbt),
                                    args[0].head[11:len(args[0].head) - 1])
        abase: int = gen_expr(m, f, env, args[0].kids[0])
        if ty_opt_inner(rbt) != "":
            abase = ptr_none_guard(m, f, abase)
        return builder_def(m, f, apty, rec_field("field.addr", abase, afld.offset, -1))
    t: str = expr_type(m, env, args[0])
    coff: int = ptr_addr_container_off(t)
    if coff >= 0:
        bv: int = gen_expr(m, f, env, args[0])
        raw: int = builder_def(m, f, IR_INT, rec_field("field.get", bv, coff, -1))
        return e_mov(m, f, raw, ptr_addr_container_ty(t))
    sb: str = struct_base_ty(m.semantic.c_imports, t)
    if sb == "" or t.startswith("ptr["):
        if t.startswith("ptr[") or t == "ptr":
            return gen_expr(m, f, env, args[0])
        if ptr_scalar_addr_ty(t) and is_name_expr(args[0]):
            snm: str = head_args(args[0].head)
            sl: int = fn_slot_find(f, snm)
            if sl >= 0:
                return e_mov(m, f, e_slot_addr(m, f, sl), "ptr[" + t + "]")
            unsup("addr() on module-global scalar not supported")
        unsup("addr() expects a struct value, local scalar, or contiguous container")
    v: int = gen_expr(m, f, env, args[0])
    return e_mov(m, f, v, "ptr[" + sb + "]")

def struct_node_name(m: IrMod, env: Env, n: Node) -> str:
    if is_name_expr(n):
        nm: str = head_args(n.head)
        if struct_find(m.semantic.c_imports, nm) >= 0:
            return nm
    sa: str = c_struct_attr_name(m, n)
    if sa != "" and struct_find(m.semantic.c_imports, sa) >= 0:
        return sa
    t: str = expr_type(m, env, n)
    return struct_base_ty(m.semantic.c_imports, t)

def offsetof_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 2 or call_has_keywords(n) == 1:
        unsup("offsetof() takes exactly two positional arguments")
    sb: str = struct_node_name(m, env, args[0])
    if sb == "":
        unsup("offsetof() expects a struct type or value")
    fn_node: Node = args[1]
    if fn_node.kind != "LEAF" or not fn_node.head.startswith("Constant("):
        unsup("offsetof() expects a constant string field name")
    raw: str = const_inner(fn_node.head)
    if len(raw) < 2 or raw[0] not in ("'", '"') or raw[len(raw) - 1] != raw[0]:
        unsup("offsetof() expects a constant string field name")
    fname: str = raw[1:len(raw) - 1]
    return e_const_int(m, f, struct_field(m.semantic.c_imports, sb, fname).offset)

def ptr_cast_target_ty(m: IrMod, n: Node) -> str:
    if is_name_expr(n) and head_args(n.head) == "ptr":
        return "ptr"
    if n.kind == "BIN" and n.head == "Subscript" and len(n.kids) == 2:
        if is_name_expr(n.kids[0]) and head_args(n.kids[0].head) == "ptr":
            e: Node = n.kids[1]
            if is_name_expr(e):
                nm: str = head_args(e.head)
                if struct_find(m.semantic.c_imports, nm) >= 0:
                    return "ptr[" + nm + "]"
                norm: str = ptr_elem_norm(nm)
                if norm != "":
                    return "ptr[" + norm + "]"
            sa: str = c_struct_attr_name(m, e)
            if sa != "" and struct_find(m.semantic.c_imports, sa) >= 0:
                return "ptr[" + sa + "]"
    return ""

def cast_ptr_result_ty(m: IrMod, env: Env, n: Node) -> str:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 2 or call_has_keywords(n) == 1:
        return ""
    pt: str = ptr_cast_target_ty(m, args[0])
    if pt != "":
        return pt
    if is_name_expr(args[0]):
        tn: str = head_args(args[0].head)
        if tn in ("int", "int64", "i64", "u64", "uint64"):
            st: str = expr_type(m, env, args[1])
            if ty_ptr_inner(st) != "":
                return "u64" if tn in ("u64", "uint64") else IR_INT
    return ""

def cast_ptr_call(m: IrMod, f: IrFn, env: Env, n: Node, dst_ty: str) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    st: str = expr_type(m, env, args[1])
    if not ptr_cast_src_ok(st):
        unsup("cast() expects ptr or integer, got " + st)
    v: int = gen_expr(m, f, env, args[1])
    v = ptr_unwrap_none(m, f, v, st)
    return e_mov(m, f, v, dst_ty)

def e_struct_field_get(m: IrMod, f: IrFn, base: int, off: int, sz: int,
                       ty: str, kind: str) -> int:
    # Aggregate fields return a field-address view so chained field/index accesses
    # operate directly on the inline C payload.
    if kind.startswith("T") or kind.startswith("A"):
        return builder_def(m, f, ty, rec_field("field.addr", base, off, -1))
    op: str = "field.get"
    if kind == "F":
        op = "field.get4f"
    elif kind == "u":
        op = "field.get4u"
    elif kind == "x":
        op = "field.get1s"
    elif kind == "h":
        op = "field.get2s"
    elif sz == 1:
        op = "field.get1"
    elif sz == 2:
        op = "field.get2"
    elif sz == 4:
        op = "field.get4"
    return builder_def(m, f, ty, rec_field(op, base, off, -1))

def e_struct_field_set(m: IrMod, f: IrFn, base: int, off: int, sz: int,
                       v: int, kind: str) -> None:
    if kind.startswith("T") or kind.startswith("A"):
        unsup("assignment to aggregate struct field")
    op: str = "field.set"
    if kind == "F":
        op = "field.set4f"
    elif sz == 1:
        op = "field.set1"
    elif sz == 2:
        op = "field.set2"
    elif sz == 4:
        op = "field.set4"
    builder_emit(m, f, rec_field(op, base, off, v))

def struct_construct(m: IrMod, f: IrFn, env: Env, n: Node, nm: str) -> int:
    si: int = struct_find(m.semantic.c_imports, nm)
    if si < 0:
        unsup("unknown struct " + nm)
    args: list[Node] = maybe_grp(n, "args:")
    layout: CLayout = m.semantic.c_imports.layouts[si]
    nf: int = len(layout.fields)
    struct_kw_map(m.semantic.c_imports, nm, n, len(args), nf)
    obj: int = builder_def(m, f, nm, rec_number("struct.new", str(layout.size)))
    rc_temp_push(m, f, obj)
    ev_v: dict[int, int] = {}
    ev_t: dict[int, str] = {}
    pi: int = 0
    while pi < len(args):
        pf: CField = layout.fields[pi]
        if pf.kind.startswith("A"):
            unsup("cannot assign directly to fixed-size array field '" + pf.name + "'")
        ev_t[pi] = expr_type(m, env, args[pi])
        ev_v[pi] = gen_expr(m, f, env, args[pi])
        pi += 1
    for grp_n in n.groups:
        lab: str = grp_n.label
        if not lab.startswith("keyword "):
            continue
        kfi: int = struct_field_idx(m.semantic.c_imports, nm, lab[8:len(lab) - 1])
        kf: CField = layout.fields[kfi]
        if kf.kind.startswith("A"):
            unsup("cannot assign directly to fixed-size array field '" + kf.name + "'")
        ev_t[kfi] = expr_type(m, env, grp_n.kids[0])
        ev_v[kfi] = gen_expr(m, f, env, grp_n.kids[0])
    i: int = 0
    while i < nf:
        field: CField = layout.fields[i]
        dkey: str = nm + "." + field.name
        has_val: bool = False
        at: str = ""
        av: int = -1
        if i in ev_v:
            at = ev_t[i]
            av = ev_v[i]
            has_val = True
        elif dkey in m.imports.struct_defaults:
            src_n: Node = m.imports.struct_defaults[dkey]
            at = expr_type(m, env, src_n)
            av = gen_expr(m, f, env, src_n)
            has_val = True
        if has_val:
            if field.kind.startswith("T"):
                ssi: int = struct_find(m.semantic.c_imports, field.kind[1:])
                if ssi < 0 or struct_base_ty(m.semantic.c_imports, at) != field.kind[1:]:
                    unsup("struct field '" + field.name + "' expects " + field.ty)
                df0: int = builder_def(m, f, field.ty, rec_field("field.addr", obj, field.offset, -1))
                struct_copy_into(m, f, df0, av, m.semantic.c_imports.layouts[ssi])
            else:
                if field.kind == "b":
                    av = ptr_unwrap_none(m, f, av, at)
                else:
                    av = coerce(m, f, av, at, field.ty)
                e_struct_field_set(m, f, obj, field.offset, field.size, av, field.kind)
        i += 1
    return obj


def ret_ty(imports_ctx: PyImportContext, n: Node) -> str:
    rg: list[Node] = maybe_grp(n, "returns:")
    if not rg:
        return IR_NONE
    return ann_ty(imports_ctx, rg[0])


def arg_pos_params(n: Node) -> list[str]:
    names: list[str] = []
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            names.append(a.name)
        elif a.kind == "kwonly":
            unsup("keyword-only parameter" + a.name)
        else:
            unsup("*args/**kwargs parameter" + a.name)
        i += 1
    return names
def arg_pos_types(imports_ctx: PyImportContext, n: Node) -> list[str]:
    # Unannotated params record "" for inference; annotated shapes use ann_ty.
    tys: list[str] = []
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            tys.append(inf_ann_safe(imports_ctx, a.ann))
        i += 1
    return tys


def abi_param_names(n: Node) -> list[str]:
    # Function slots order: positional, kwonly, *args, **kwargs.
    names: list[str] = []
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if (a.kind == "posonly" or a.kind == "arg" or a.kind == "kwonly" or
                a.kind == "vararg" or a.kind == "kwarg"):
            names.append(a.name)
        i += 1
    return names


def abi_param_types(imports_ctx: PyImportContext, n: Node, nm: str) -> list[str]:
    # *args uses list[T], **kwargs uses dict[str, T]; unannotated types defer to inference.
    tys: list[str] = []
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg" or a.kind == "kwonly":
            tys.append(inf_ann_safe(imports_ctx, a.ann))
        elif a.kind == "vararg":
            t: str = inf_ann_safe(imports_ctx, a.ann)
            if t == "":
                t = "unknown"
            tys.append("list[" + t + "]")
        elif a.kind == "kwarg":
            t = inf_ann_safe(imports_ctx, a.ann)
            if t == "":
                t = "unknown"
            tys.append("dict[str, " + t + "]")
        i += 1
    return tys


def abi_param_meta(n: Node) -> list[int]:
    # Shape: [npos, nkwonly, has_vararg, has_kwarg, default_flags...] matching fn_pnames.
    npos: int = 0
    nkw: int = 0
    hv: int = 0
    hk: int = 0
    i: int = 0
    while i < len(n.args_info):
        a: ArgRec = n.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            npos += 1
        elif a.kind == "kwonly":
            nkw += 1
        elif a.kind == "vararg":
            hv = 1
        elif a.kind == "kwarg":
            hk = 1
        i += 1
    out: list[int] = [npos, nkw, hv, hk]
    i = 0
    while i < len(n.args_info):
        a = n.args_info[i]
        kind: str = ""
        if i < len(n.labels):
            kind = n.labels[i]
        if a.kind == "posonly" or a.kind == "arg":
            out.append(1 if kind == "posd" else 0)
        elif a.kind == "kwonly":
            out.append(1 if kind == "kwd" else 0)
        i += 1
    return out


def fn_meta(m: IrMod, fi: int) -> list[int]:
    # Legacy serialization and executable builds disagree on synthesized lambda defaults.
    key: int = fi if m.policy.call_binding else -fi
    if key not in m.semantic.param_meta:
        if m.policy.call_binding and m.fn_names[fi - 1].startswith("__pyadamas$lambda_"):
            m.semantic.param_meta[key] = meth_meta(m.fn_nodes[fi - 1], 1)
        else:
            m.semantic.param_meta[key] = abi_param_meta(m.fn_nodes[fi - 1])
    return m.semantic.param_meta[key][:]


def fn_pnames_of(m: IrMod, fi: int) -> list[str]:
    if fi not in m.semantic.param_names:
        m.semantic.param_names[fi] = abi_param_names(m.fn_nodes[fi - 1])
    return m.semantic.param_names[fi][:]


def fn_find(m: IrMod, name: str) -> int:
    return m.semantic.function_id(name)


def fn_name_count(m: IrMod, name: str) -> int:
    return m.semantic.functions.counts.get(name, 0)


def fn_find_at(m: IrMod, name: str, idx: int) -> int:
    i: int = fn_find(m, name) - 1
    if i < 0:
        return -1
    while i < len(m.fn_names):
        if m.fn_names[i] == name and m.fn_expected[i] == idx:
            return i + 1
        i += 1
    return -1


def precompute_funcs(m: IrMod, body: list[Node]) -> None:
    # Register nested functions depth-first so slot order matches body emission.
    m.fn_scan_count = 1  # f0 = __pa_main
    m.scanning_parent = 0
    # Reset decorator-rebound names (f = d(f)) per module.
    decor_rebound_reset(m)
    fnval_def_reset(m)
    decor_value_ty_reset(m)
    precompute_stmts(m, body, 1)
    # Register after function indices exist (requires fn_find).
    decor_rebound_scan_list(m, body)


def precompute_stmts(m: IrMod, stmts: list[Node], top: int) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "CLASSDEF":
            ci: int = cls_find(m.imports, head_args(st.head))
            if ci < 0:
                unsup("class not prescanned: " + head_args(st.head))
            m.body_roots.append(-ci - 1)
            # Flat exceptions without instance layout omit constructor wrappers.
            if m.imports.registry.items[ci].is_exc == 0:
                # Nested functions follow their enclosing method; suspendable methods take 2 slots.
                mi_c: int = 0
                while mi_c < len(m.imports.registry.items[ci].methods):
                    if (method_is_async(m.imports.registry.items[ci], mi_c) or
                            m.imports.registry.items[ci].method_flags[mi_c].is_generator):
                        m.fn_scan_count += 2
                    else:
                        m.fn_scan_count += 1
                        precompute_stmts(
                            m, grp(m.imports.registry.items[ci].method_defs[mi_c], "body:"), 0)
                    # Custom-decorated methods occupy one extra forwarding trampoline slot.
                    if m.imports.registry.items[ci].method_kinds[mi_c] == METHOD_DECORATED:
                        m.fn_scan_count += 1
                    mi_c += 1
                m.fn_scan_count += 1
            elif m.imports.registry.items[ci].rich == 1:
                # Rich exceptions compile methods without a ctor wrapper.
                # Imported rich exceptions export the same constructor ABI as module classes.
                if m.identity.entry == 0:
                    m.fn_scan_count += 1
                m.fn_scan_count += ci_fn_slots(m.imports.registry.items[ci])
        elif k == "FUNCDEF":
            nm: str = head_args(st.head)
            names: list[str] = abi_param_names(st)
            ptypes: list[str] = abi_param_types(m.imports, st, nm)
            if len(names) != len(ptypes):
                unsup("parameter annotation count mismatch: " + nm)
            pmeta: list[int] = abi_param_meta(st)
            _check_func_stream(m, st)
            # Coroutines take 2 slots (resume + wrapper) before pre-allocating synthetic gens.
            asy0: int = 0
            if st.head.find(" async") >= 0:
                asy0 = 1
            rtx0: str = inf_ret_or_empty(m.imports, st)
            if asy0 == 1:
                body0: list[Node] = grp(st, "body:")
                if rtx0 == "" and cov_has_yield_block(body0) == 0:
                    if async_ret_missing_none(body0):
                        # Unannotated functions without value returns infer None.
                        rtx0 = IR_NONE
                    else:
                        # Unannotated or bare-container returns infer by joining value returns.
                        rtx0 = async_infer_ret(m, st, body0)
                        if rtx0 == "":
                            # Nested async defs cannot see outer free names during inference;
                            # transfer their coroutine result as an unknown word.
                            if top == 0:
                                rtx0 = "unknown"
                            else:
                                async_unsup()
                rtx0 = async_ret_fill(rtx0)
                # Bodies containing yield become asyncgen[Y] (frame_kind=2); otherwise coroutine[T].
                agd0: list[str] = agen_detect(m, st, top, rtx0)
                if agd0:
                    rtx0 = agd0[0]
                else:
                    if rtx0 == "":
                        async_unsup()
                    rtx0 = "coroutine[" + rtx0 + "]"
            # Generators occupy 2 slots (resume + wrapper); fn_rets stores generator[Y].
            # Unsupported generator shapes stay on the normal path and fail closed at yield.
            gen0: int = 0
            genp0: int = 0
            if asy0 == 0:
                gd0: list[str] = gen_detect(m, st, top, rtx0)
                if gd0:
                    gen0 = 1
                    rtx0 = gd0[0]
                    genp0 = int(gd0[1])
            if cm_dec_ok(m.imports, st) == 1:
                # @contextmanager requires a generator function.
                if asy0 == 1 or gen0 == 0:
                    unsup("@contextmanager requires a generator function: " + nm)
                # Index space is 1-based fn_names (excludes fn_scan_count resume-slot offsets).
                cm_func_add(m, len(m.fn_names) + 1, nm)
            m.semantic.declare(nm, st.line, m.scanning_parent, genp0 == 1, ptypes, rtx0, False)
            m.fn_expected.append(m.fn_scan_count)
            # fn_async marks dual-slot offset (coroutine/gen); fn_gen marks kind.
            m.fn_async.append(asy0 + gen0)
            m.fn_gen.append(gen0)
            m.fn_nodes.append(st)
            if top == 1:
                m.body_roots.append(len(m.fn_nodes))
            if top == 0:
                # Include transitive references and defaults evaluated in the parent.
                nested_free_names(st, m.fn_info[len(m.fn_nodes) - 1].free_names)
            if asy0 == 1 or gen0 == 1:
                m.fn_scan_count += 2
            else:
                m.fn_scan_count += 1
            # Descend into generator and coroutine bodies so nested defs, lambdas,
            # and comprehension helpers are registered in emission order.
            cur_save: int = m.scanning_parent
            m.scanning_parent = len(m.fn_names)
            precompute_stmts(m, grp(st, "body:"), 0)
            m.scanning_parent = cur_save
        elif k == "IF":
            j: int = 0
            while j < len(st.groups):
                if st.groups[j].label == "body:" or st.groups[j].label == "orelse:":
                    precompute_stmts(m, st.groups[j].kids, top)
                j += 1
        elif k == "WHILE":
            precompute_stmts(m, grp(st, "body:"), top)
            og: list[Node] = maybe_grp(st, "orelse:")
            if og:
                precompute_stmts(m, og, top)
        elif k == "FOR":
            precompute_stmts(m, grp(st, "body:"), top)
            og2: list[Node] = maybe_grp(st, "orelse:")
            if og2:
                precompute_stmts(m, og2, top)
        elif k == "TRY":
            precompute_stmts(m, grp(st, "body:"), top)
            j = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if lab.startswith("except ") or lab == "finally:":
                    precompute_stmts(m, st.groups[j].kids, top)
                j += 1
            precompute_stmts(m, st.elsebody, top)
        elif k in ("WITH", "MATCH"):
            j = 0
            while j < len(st.groups):
                precompute_stmts(m, st.groups[j].kids, top)
                j += 1
        i += 1


# Narrow hole-filling for bare "list" annotations; ambiguous cases stay list[unknown].
def hole_ann_safe(imports_ctx: PyImportContext, n: Node) -> str:
    # Safe annotation decode returning "" for unmodeled shapes instead of raising.
    try:
        return ann_ty(imports_ctx, n)
    except ValueError:
        return ""


def hole_is_bare_list(n: Node) -> bool:
    if n.kind == "LEAF" and (n.head == "Name(list)" or n.head == "Name(List)"):
        return True
    return False


def hole_expr_ty(m: IrMod, env: Env, e: Node) -> str:
    # Narrow typing for hole filling: env Name, homogeneous list literal, or sorted(list).
    if is_name_expr(e):
        nm: str = head_args(e.head)
        if env.find(nm) >= 0:
            return env.get(nm)
        return ""
    if e.kind == "SEQ" and e.head == "List":
        if len(e.kids) == 0:
            return ""
        et0: str = hole_expr_ty(m, env, e.kids[0])
        if et0 == "" or ty_is_list_ty(et0) == 1:
            return ""
        i: int = 1
        while i < len(e.kids):
            if hole_expr_ty(m, env, e.kids[i]) != et0:
                return ""
            i += 1
        return "list[" + et0 + "]"
    if e.kind == "CALL":
        fk: list[Node] = maybe_grp(e, "func:")
        args: list[Node] = maybe_grp(e, "args:")
        if len(fk) == 1 and is_name_expr(fk[0]):
            cn: str = head_args(fk[0].head)
            if cn == "sorted" and len(args) == 1:
                at: str = hole_expr_ty(m, env, args[0])
                if ty_is_list_ty(at) == 1:
                    return at
            # Return hole fills from a uniquely named annotated callee with a concrete list return.
            if fn_name_count(m, cn) == 1:
                fi: int = fn_find(m, cn)
                if fi > 0 and len(args) == len(m.fn_info[fi - 1].params):
                    rt: str = m.fn_info[fi - 1].abi_return
                    if ty_is_list_ty(rt) == 1 and rt.find("unknown") < 0:
                        return rt
    return ""


def hole_infer_locals(m: IrMod, env: Env, stmts: list[Node]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED" and st.head == "AnnAssign":
            tg: list[Node] = maybe_grp(st, "target:")
            if len(tg) == 1 and is_name_expr(tg[0]):
                at: str = hole_ann_safe(m.imports, grp(st, "annotation:")[0])
                if at != "":
                    env.set(head_args(tg[0].head), at)
        elif k in ("IF", "WHILE", "FOR", "TRY", "WITH", "MATCH"):
            j: int = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if lab == "" or lab == "body:" or lab == "orelse:" or lab.startswith("except ") or lab == "finally:":
                    hole_infer_locals(m, env, st.groups[j].kids)
                j += 1
            if k == "TRY":
                hole_infer_locals(m, env, st.elsebody)
        i += 1


def hole_scan_returns(m: IrMod, env: Env, stmts: list[Node], out: list[str], deep: int) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k in ("FUNCDEF", "CLASSDEF"):
            i += 1
            continue
        if k == "BIN" and st.head == "Return":
            if len(st.kids) == 1:
                out.append(hole_expr_ty_deep(m, env, st.kids[0]) if deep == 1 else hole_expr_ty(m, env, st.kids[0]))
            else:
                out.append("")
        elif k in ("IF", "WHILE", "FOR", "TRY", "WITH", "MATCH"):
            j: int = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if lab == "" or lab == "body:" or lab == "orelse:" or lab.startswith("except ") or lab == "finally:":
                    hole_scan_returns(m, env, st.groups[j].kids, out, deep)
                j += 1
            if k == "TRY":
                hole_scan_returns(m, env, st.elsebody, out, deep)
        i += 1


def hole_walk_calls_coll(m: IrMod, env: Env, n: Node, fidx: list[int],
                         hpos: list[int], hty: list[str]) -> None:
    if n.kind == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        args: list[Node] = maybe_grp(n, "args:")
        if len(fk) == 1 and is_name_expr(fk[0]):
            fi: int = fn_find(m, head_args(fk[0].head))
            if fi > 0:
                ai: int = 0
                while ai < len(args):
                    fidx.append(fi - 1)
                    hpos.append(ai)
                    hty.append(hole_expr_ty(m, env, args[ai]))
                    ai += 1
    i: int = 0
    while i < len(n.kids):
        hole_walk_calls_coll(m, env, n.kids[i], fidx, hpos, hty)
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            hole_walk_calls_coll(m, env, gk[ii], fidx, hpos, hty)
            ii += 1
        j += 1


def hole_list_replace(xs: list[str], pos: int, val: str) -> list[str]:
    out: list[str] = []
    i: int = 0
    while i < len(xs):
        if i == pos:
            out.append(val)
        else:
            out.append(xs[i])
        i += 1
    return out


# Backfill local empty-list holes when all bindings are [] and evidence agrees;
# missing, conflicting, or unknown evidence leaves the default intact.
def loc_hole_is_empty_list(lit: Node) -> bool:
    if lit.kind == "SEQ" and lit.head == "List" and len(lit.kids) == 0:
        return True
    return False


def loc_hole_mark_targets(tg: Node, dirty: list[str], dirty_s: set[str]) -> None:
    # Name/unpack targets mark dirty; subscript/attr targets do not rebind the base name.
    if is_name_expr(tg):
        nm: str = head_args(tg.head)
        if nm not in dirty_s:
            dirty.append(nm)
            dirty_s.add(nm)
        return
    if tg.kind == "SEQ" and (tg.head == "Tuple" or tg.head == "List"):
        i: int = 0
        while i < len(tg.kids):
            loc_hole_mark_targets(tg.kids[i], dirty, dirty_s)
            i += 1


def loc_hole_sub_evidence(m: IrMod, env: Env, st: Node, cand: list[str],
                          evs: list[str]) -> None:
    vals: list[Node] = maybe_grp(st, "value:")
    if len(vals) != 1:
        return
    vt: str = inf_ty_safe(m, env, vals[0])
    if vt in ("", "unknown"):
        return
    j: int = 0
    while j < len(st.groups):
        if st.groups[j].label == "target:":
            tg: Node = st.groups[j].kids[0]
            if tg.kind == "BIN" and tg.head == "Subscript" and len(tg.kids) == 2:
                base: Node = tg.kids[0]
                if is_name_expr(base):
                    ci: int = idx_in_list(head_args(base.head), cand)
                    if ci >= 0:
                        # Slice assignment a[l:r] = <list> contributes the RHS element type as evidence.
                        ix: Node = tg.kids[1]
                        et: str = vt
                        if ix.kind == "LABELED" and ix.head == "Slice":
                            et = ""
                            if vt.startswith("list[") and vt[5:len(vt) - 1] != "unknown":
                                et = vt[5:len(vt) - 1]
                        loc_hole_join_ev(evs, ci, et)
        j += 1


def loc_hole_mark(stmts: list[Node], cand: list[str], dirty: list[str],
                  cand_s: set[str], dirty_s: set[str]) -> None:
    # Collect locals bound only to empty list literals; all other bindings mark dirty.
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LABELED":
            h: str = st.head
            if h == "Assign" or h.startswith("AugAssign("):
                vals: list[Node] = maybe_grp(st, "value:")
                ntg: int = 0
                j: int = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        ntg += 1
                    j += 1
                j = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        tg: Node = st.groups[j].kids[0]
                        if (h == "Assign" and len(vals) == 1 and ntg == 1 and
                                is_name_expr(tg) and
                                loc_hole_is_empty_list(vals[0])):
                            nm: str = head_args(tg.head)
                            if nm not in dirty_s and nm not in cand_s:
                                cand.append(nm)
                                cand_s.add(nm)
                        else:
                            if (is_name_expr(tg) and
                                    head_args(tg.head) in cand_s):
                                j += 1
                                continue
                            loc_hole_mark_targets(tg, dirty, dirty_s)
                    j += 1
            else:
                j = 0
                while j < len(st.groups):
                    if st.groups[j].label == "target:":
                        loc_hole_mark_targets(st.groups[j].kids[0], dirty, dirty_s)
                    j += 1
        elif k == "FOR":
            loc_hole_mark_targets(grp(st, "target:")[0], dirty, dirty_s)
            loc_hole_mark(grp(st, "body:"), cand, dirty, cand_s, dirty_s)
            og: list[Node] = maybe_grp(st, "orelse:")
            if og:
                loc_hole_mark(og, cand, dirty, cand_s, dirty_s)
        elif k in ("IF", "WHILE", "TRY", "WITH", "MATCH"):
            j2: int = 0
            while j2 < len(st.groups):
                lab: str = st.groups[j2].label
                if (lab == "" or lab == "body:" or lab == "orelse:" or lab.startswith("except ") or
                        lab == "finally:"):
                    loc_hole_mark(st.groups[j2].kids, cand, dirty, cand_s, dirty_s)
                j2 += 1
            if k == "TRY":
                loc_hole_mark(st.elsebody, cand, dirty, cand_s, dirty_s)
        i += 1


def loc_hole_assign_ty(m: IrMod, env: Env, st: Node) -> None:
    vals: list[Node] = maybe_grp(st, "value:")
    if len(vals) != 1:
        return
    j: int = 0
    while j < len(st.groups):
        if st.groups[j].label == "target:":
            tg: Node = st.groups[j].kids[0]
            if is_name_expr(tg):
                nm: str = head_args(tg.head)
                if env.find(nm) < 0:
                    if loc_hole_is_empty_list(vals[0]):
                        env.set(nm, "list[unknown]")
                    else:
                        vt: str = inf_ty_safe(m, env, vals[0])
                        if vt != "":
                            env.set(nm, vt)
        j += 1


def loc_hole_join_ev(evs: list[str], ci: int, et: str) -> None:
    # Conflicting evidence widens the container hole to unknown; unknown evidence is ignored.
    if et in ("", "unknown"):
        return
    if evs[ci] == "unknown":
        return
    jt: str = inf_join(evs[ci], et)
    if jt == "":
        evs[ci] = "unknown"
        return
    evs[ci] = jt


def loc_hole_apply(env: Env, cand: list[str], evs: list[str]) -> None:
    # Write converged evidence back sequentially so later statements see filled element types.
    i: int = 0
    while i < len(cand):
        et: str = evs[i]
        if et != "":
            env.set(cand[i], "list[" + et + "]")
        i += 1


def loc_hole_evidence(m: IrMod, env: Env, n: Node, cand: list[str],
                      evs: list[str]) -> None:
    if n.kind == "FUNCDEF" or n.kind == "CLASSDEF":
        return
    if n.kind == "CALL":
        fk: list[Node] = maybe_grp(n, "func:")
        args: list[Node] = maybe_grp(n, "args:")
        if len(fk) == 1 and is_attribute_expr(fk[0]):
            recv: Node = fk[0].kids[0]
            if is_name_expr(recv):
                ci: int = idx_in_list(head_args(recv.head), cand)
                if ci >= 0:
                    attr: str = method_attr_name(fk[0])
                    et: str = ""
                    if attr == "append" and len(args) == 1:
                        et = inf_ty_safe(m, env, args[0])
                    elif attr == "insert" and len(args) == 2:
                        et = inf_ty_safe(m, env, args[1])
                    elif attr == "extend" and len(args) == 1:
                        at: str = inf_ty_safe(m, env, args[0])
                        if at.startswith("list[") and at[5:len(at) - 1] != "unknown":
                            et = at[5:len(at) - 1]
                    loc_hole_join_ev(evs, ci, et)
    i: int = 0
    while i < len(n.kids):
        loc_hole_evidence(m, env, n.kids[i], cand, evs)
        i += 1
    j: int = 0
    while j < len(n.groups):
        gk: list[Node] = n.groups[j].kids
        ii: int = 0
        while ii < len(gk):
            loc_hole_evidence(m, env, gk[ii], cand, evs)
            ii += 1
        j += 1


def loc_hole_for_bind(m: IrMod, env: Env, st: Node) -> None:
    tg: list[Node] = maybe_grp(st, "target:")
    ig: list[Node] = maybe_grp(st, "iter:")
    if len(tg) != 1 or len(ig) != 1:
        return
    if not is_name_expr(tg[0]):
        return
    nm: str = head_args(tg[0].head)
    # A new async loop may reuse an earlier, differently typed target.
    if st.head == "For async" and not env_ann_has(env, nm):
        src_async: str = inf_ty_safe(m, env, ig[0])
        if ty_is_asyncgen(src_async):
            env.set(nm, asyncgen_inner(src_async))
            return
    if env.find(nm) >= 0:
        return
    isr: bool = False
    if ig[0].kind == "CALL":
        rf: list[Node] = maybe_grp(ig[0], "func:")
        if len(rf) == 1 and rf[0].kind == "LEAF" and rf[0].head == "Name(range)":
            isr = True
    if isr:
        env.set(nm, IR_INT)
        return
    ety: str = inf_iter_elem_ty(m.imports, inf_ty_safe(m, env, ig[0]))
    if ety not in ("", "unknown"):
        env.set(nm, ety)


def loc_hole_rebind(m: IrMod, env: Env, st: Node, cand: list[str],
                    evs: list[str], bad: list[int]) -> None:
    # Non-empty list literal rebinding contributes T; other list rebindings mark bad.
    vals: list[Node] = maybe_grp(st, "value:")
    if len(vals) != 1:
        return
    tg: list[Node] = maybe_grp(st, "target:")
    if len(tg) != 1:
        return
    t0: Node = tg[0]
    if not is_name_expr(t0):
        return
    ci: int = idx_in_list(head_args(t0.head), cand)
    if ci < 0:
        return
    if loc_hole_is_empty_list(vals[0]):
        return
    vt: str = inf_ty_safe(m, env, vals[0])
    if not vt.startswith("list[") or vt[5:len(vt) - 1] == "unknown" or vt == "":
        # Non-list rebindings preserve the first local slot type and do not invalidate the hole.
        return
    loc_hole_join_ev(evs, ci, vt[5:len(vt) - 1])
    if evs[ci] == "unknown":
        bad[ci] = 1


def loc_hole_ev_stmts(m: IrMod, env: Env, stmts: list[Node], cand: list[str],
                      evs: list[str], bad: list[int]) -> None:
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k in ("FUNCDEF", "CLASSDEF"):
            i += 1
            continue
        if k == "LABELED":
            if st.head == "Assign":
                loc_hole_rebind(m, env, st, cand, evs, bad)
                loc_hole_assign_ty(m, env, st)
                loc_hole_sub_evidence(m, env, st, cand, evs)
            loc_hole_evidence(m, env, st, cand, evs)
        elif k == "FOR":
            loc_hole_for_bind(m, env, st)
            loc_hole_evidence(m, env, grp(st, "target:")[0], cand, evs)
            loc_hole_evidence(m, env, grp(st, "iter:")[0], cand, evs)
            loc_hole_ev_stmts(m, env, grp(st, "body:"), cand, evs, bad)
            og: list[Node] = maybe_grp(st, "orelse:")
            if og:
                loc_hole_ev_stmts(m, env, og, cand, evs, bad)
        elif k in ("IF", "WHILE", "TRY", "WITH", "MATCH"):
            j: int = 0
            while j < len(st.groups):
                lab: str = st.groups[j].label
                if (lab == "" or lab == "body:" or lab == "orelse:" or lab.startswith("except ") or
                        lab == "finally:"):
                    loc_hole_ev_stmts(m, env, st.groups[j].kids, cand, evs, bad)
                else:
                    loc_hole_evidence(m, env, st.groups[j].kids[0], cand, evs)
                j += 1
            if k == "TRY":
                loc_hole_ev_stmts(m, env, st.elsebody, cand, evs, bad)
        else:
            loc_hole_evidence(m, env, st, cand, evs)
        loc_hole_apply(env, cand, evs)
        i += 1


def refine_empty_locals(m: IrMod, env: Env, stmts: list[Node], skip: list[str]) -> None:
    # Pre-scan explicit local annotations so for-target rebindings keep declared type.
    ann_scan_locals(stmts, env)
    cand: list[str] = []
    dirty: list[str] = []
    cand_s: set[str] = set()
    dirty_s: set[str] = set()
    loc_hole_mark(stmts, cand, dirty, cand_s, dirty_s)
    if not cand:
        return
    keep: list[str] = []
    i: int = 0
    while i < len(cand):
        nm: str = cand[i]
        ok: bool = True
        if nm in dirty_s or idx_in_list(nm, skip) >= 0:
            ok = False
        vi: int = env.find(nm)
        if vi >= 0 and env.get(nm) != "list[unknown]":
            ok = False
        if ok:
            keep.append(nm)
        i += 1
    if not keep:
        return
    evs: list[str] = []
    bad: list[int] = []
    i = 0
    while i < len(keep):
        evs.append("")
        bad.append(0)
        i += 1
    ev_env: Env = inf_env_copy(env)
    loc_hole_ev_stmts(m, ev_env, stmts, keep, evs, bad)
    i = 0
    while i < len(keep):
        et: str = evs[i]
        if bad[i] == 0 and et != "":
            env.set(keep[i], "list[" + et + "]")
        i += 1
