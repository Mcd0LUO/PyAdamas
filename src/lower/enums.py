# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# Enum classes: body assignments become singleton members with value/name fields.
# Only int literal member values are supported (no aliases, auto(), or custom __init__/__new__).


def enum_base_bind(body: list[Node], bind: str) -> bool:
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "LEAF" and st.head == "ImportFrom(enum)":
            j: int = 0
            while j < len(st.labels):
                nm: str = st.labels[j]
                bd: str = nm
                if j < len(st.imp_names):
                    bd = st.imp_names[j]
                if nm == "Enum" and bd == bind:
                    return True
                j += 1
        i += 1
    return False


BUILTIN_SCALAR_BASES: list[str] = ["int", "str", "float", "bytes", "bool"]


def builtin_scalar_base(bnm: str) -> bool:
    # Builtin scalar bases (int/str/...) act as marker bases without adding a CLASSES entry
    # or layout base; value-position uses fail closed.
    i: int = 0
    while i < len(BUILTIN_SCALAR_BASES):
        if BUILTIN_SCALAR_BASES[i] == bnm:
            return True
        i += 1
    return False


def enum_modcls_base(imports_ctx: PyImportContext, bnm: str) -> int:
    # Imported module classes used as bases act as empty bases (no inherited layout/methods).
    r: PySymbolBinding = pymod_from_row(imports_ctx, bnm)
    if r.kind != 3:
        return -1
    return pymodcls_of_attr(imports_ctx, r.mod, r.member)


def enum_modcls_attr_base(imports_ctx: PyImportContext, n: Node) -> int:
    # Attribute-form imported class bases likewise act as empty bases.
    if not is_attribute_expr(n):
        return -1
    modr: str = pymod_node_module(imports_ctx, n.kids[0])
    if modr == "":
        return -1
    memr: str = n.head[11:len(n.head) - 1]
    return pymodcls_of_attr(imports_ctx, modr, memr)


def enum_try_base(scope_ctx: PyImportContext, body: list[Node], ci: Cls, bnm: str) -> bool:
    # Recognize enum.Enum base; Enum in value position fails closed.
    if not enum_base_bind(body, bnm):
        return False
    if cls_name_in(scope_ctx.registry.names, bnm) or cls_find(scope_ctx, bnm) >= 0:
        return False
    if cls_val_used_list(body, bnm) == 1:
        unsup("enum base used as value: " + bnm)
    ci.is_enum = 1
    return True

def pymodcls_base_attach(imports_ctx: PyImportContext, ci: Cls, pci: int) -> None:
    # Wire imported class base layout prefix, method slots, vtable_ext, and runtime mirror.
    if ci.modcls_base_ci >= 0:
        unsup("multiple imported bases not modeled: " + ci.name)
    if imports_ctx.layouts[pci].unsupported == 1:
        unsup("module class " + imports_ctx.layouts[pci].name + " base shape not modeled")
    if imports_ctx.layouts[pci].is_exc == 1:
        if imports_ctx.layouts[pci].rich == 1:
            unsup("module rich exception class " + imports_ctx.layouts[pci].name + " base not modeled")
        # Local subclasses of imported flat exceptions only register runtime name hierarchy.
        ci.is_exc = 1
        ci.exc_parent = imports_ctx.layouts[pci].key
        return
    ci.modcls_base = 1
    ci.modcls_base_ci = pci
    ci.base_name = imports_ctx.layouts[pci].name
    ci.ext_bases = pymodcls_ext_bases(imports_ctx, pci)
    pymodcls_reserve_slots(imports_ctx, pci)

def pymodcls_try_base(imports_ctx: PyImportContext, ci: Cls, bnm: str) -> int:
    pci: int = enum_modcls_base(imports_ctx, bnm)
    if pci < 0:
        return 0
    pymodcls_base_attach(imports_ctx, ci, pci)
    return 1


def enum_member_lit(n: Node) -> bool:
    # Only int literal enum member values are supported; return 1 if valid.
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        return False
    inner: str = const_inner(n.head)
    if inner in ("True", "False"):
        return True
    if inner == "None":
        return False
    if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
        return False
    if len(inner) > 1 and inner[0] == "b" and (inner[1] == chr(34) or inner[1] == chr(39)):
        return False
    if node_has_label(n, "float") or node_has_label(n, "complex"):
        return False
    if inner.startswith("big "):
        return False
    if len(inner) > 3 and inner.endswith("u64"):
        return True
    if inner.find(".") >= 0 or inner.find("e") >= 0:
        return False
    return True


def enum_member_val(n: Node) -> int:
    # Reject out-of-range big/u64 literals (fail closed).
    inner: str = const_inner(n.head)
    if inner == "True":
        return 1
    if inner == "False":
        return 0
    if len(inner) > 3 and inner.endswith("u64"):
        return int(inner[0:len(inner) - 3])
    return int(inner)


def enum_member_add(ci: Cls, nm: str, v: int) -> None:
    # Duplicate member names or values fail closed.
    j: int = 0
    while j < len(ci.enum_members):
        if ci.enum_members[j] == nm:
            unsup("duplicate enum member '" + nm + "'")
        if ci.enum_member_vals[j] == v:
            unsup("enum member '" + nm + "' reuses an existing value " +
                  "(aliases are not supported yet)")
        j += 1
    ci.enum_members.append(nm)
    ci.enum_member_vals.append(v)


def enum_member_obj(m: IrMod, f: IrFn, ci: Cls, midx: int) -> int:
    # Enum member field layout places value before name.
    obj: int = e_obj_new(m, f, ci)
    store_field(m, f, IR_INT, obj, 8 * (1 + 0), e_const_int(m, f, ci.enum_member_vals[midx]), IR_INT)
    store_field(m, f, IR_STR, obj, 8 * (1 + 1),
                e_const_str(m, f, intern_str(m, ci.enum_members[midx])), IR_STR)
    return obj


def enum_member_count(ci: Cls) -> int:
    return len(ci.enum_members)


def pymod_deco_call(m: IrMod, f: IrFn, fr: PySymbolBinding, dgi: int) -> int:
    # Class decorators from from-imports (e.g. @unique) invoke bottom-up on the class object.
    mod: str = fr.mod
    mem: str = fr.member
    fi: int = pymod_fn_row(m.imports, mod, mem)
    if fi < 0:
        unsup("class decorator module member not modeled: " + mod + "." + mem)
    params: list[str] = m.imports.functions[fi].params
    ret: str = m.imports.functions[fi].ret
    fty: str = pymod_ftype(params, m.imports.functions[fi].defaults, ret)
    gi: int = pymod_extern_global(m, mod, mem, fty)
    callee: int = e_load_global(m, f, gi, fty)
    arg0: int = e_load_global(m, f, dgi, "unknown")
    res: int = e_call_ind(m, f, callee, "unknown", [arg0])
    rc_temp_push_unknown(m, f, res)
    store_global_src(m, f, dgi, res, "unknown")
    return res


def enum_layout_fields(ci: Cls) -> None:
    # Enum implicit fields are value (int) followed by name (str).
    ci.fields.append("value")
    ci.field_tys.append(IR_INT)
    ci.fields.append("name")
    ci.field_tys.append(IR_STR)


def enum_base_resolve(imports_ctx: PyImportContext, body: list[Node], ci: Cls, bnm: str) -> bool:
    # Base resolution order: enum.Enum, builtin scalar marker, then imported module class.
    if enum_try_base(imports_ctx, body, ci, bnm):
        return True
    if builtin_scalar_base(bnm):
        ci.base_name = bnm
        return True
    if enum_modcls_base(imports_ctx, bnm) >= 0:
        imported_base: int = enum_modcls_base(imports_ctx, bnm)
        if imports_ctx.layouts[imported_base].mod == "enum" and imports_ctx.layouts[imported_base].name in ["IntEnum", "Flag", "IntFlag"]:
            ci.base_name = bnm
        else:
            pymodcls_base_attach(imports_ctx, ci, imported_base)
        return True
    return False


def enum_cls_of_ty(scope_ctx: PyImportContext, ty: str) -> int:
    # Enum class object static type is "type[<Cls>]".
    if not ty.startswith("type[") or len(ty) < 7 or ty[len(ty) - 1] != "]":
        return -1
    cn: str = ty[5:len(ty) - 1]
    ci: int = cls_find(scope_ctx, cn)
    if ci < 0 or scope_ctx.registry.items[ci].is_enum != 1:
        return -1
    return ci


def enum_cls_inst_of_ty(scope_ctx: PyImportContext, ty: str) -> int:
    ci: int = cls_find(scope_ctx, ty)
    if ci < 0 or scope_ctx.registry.items[ci].is_enum != 1:
        return -1
    return ci


def enum_member_build(m: IrMod, f: IrFn, ci: Cls, nm: str) -> int:
    midx: int = -1
    i: int = 0
    while i < len(ci.enum_members):
        if ci.enum_members[i] == nm:
            midx = i
        i += 1
    if midx < 0:
        unsup("enum member not registered: " + ci.name + "." + nm)
    obj: int = e_obj_new(m, f, ci)
    store_field(m, f, IR_INT, obj, 8 * (1 + 0),
                e_const_int(m, f, ci.enum_member_vals[midx]), IR_INT)
    store_field(m, f, IR_STR, obj, 8 * (1 + 1),
                e_const_str(m, f, intern_str(m, nm)), IR_STR)
    return obj


def gen_for_enum(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node, ci: Cls) -> None:
    # Enum iteration materializes member objects into a list.
    m.cur_line = n.line
    xs: int = enum_member_list(m, f, ci)
    lty: str = "list[" + ci.name + "]"
    gen_for_seq_iter(m, f, env, n, tg, xs, lty, 0, ci.name)


def enum_member_list(m: IrMod, f: IrFn, ci: Cls) -> int:
    lty: str = "list[" + ci.name + "]"
    l: int = e_call_rt(m, f, "pa_list_new", lty,
                      [e_const_int(m, f, len(ci.enum_members)),
                       e_const_int(m, f, 1)])
    rc_temp_push_borrowed(m, f, l)
    i: int = 0
    while i < len(ci.enum_members):
        mobj: int = enum_member_load(m, f, ci, i)
        rc_inc(m, f, mobj)
        e_call_rt_void(m, f, "pa_list_append", [l, mobj, e_const_int(m, f, 1)])
        i += 1
    return l


def enum_member_load(m: IrMod, f: IrFn, ci: Cls, midx: int) -> int:
    nm: str = ci.enum_members[midx]
    di: int = cls_cattr_decl(ci, nm)
    if di < 0:
        unsup("enum member attribute missing: " + ci.name + "." + nm)
    gi: int = cls_cattr_global(m, ci, nm)
    return e_load_global(m, f, gi, ci.name)


def enum_construct(m: IrMod, f: IrFn, env: Env, ci: Cls, n: Node) -> int:
    # Enum value lookup requires exactly one positional argument.
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1 or len(maybe_grp(n, "keywords:")) > 0:
        unsup("enum '" + ci.name + "' takes exactly one value argument")
    aty: str = expr_type(m, env, args[0])
    if aty != "unknown" and aty != IR_INT and aty != IR_BOOL:
        unsup("enum '" + ci.name + "' expects an int value, got '" + aty + "'")
    av: int = gen_expr(m, f, env, args[0])
    av = coerce(m, f, av, aty, IR_INT)
    return enum_construct_by_value(m, f, ci, av)


def enum_construct_by_value(m: IrMod, f: IrFn, ci: Cls, arg: int) -> int:
    # Linear scan member value fields; raise ValueError if unmatched.
    end: int = fn_new_block(f, "enum.end")
    tmp: int = fn_slot_new(f, ci.name)
    i: int = 0
    while i < len(ci.enum_members):
        mobj: int = enum_member_load(m, f, ci, i)
        mv: int = e_field_get(m, f, mobj, 8 * (1 + 0), IR_INT)
        eq: int = e_cmp(m, f, "eq", arg, mv)
        hit: int = fn_new_block(f, "enum.hit")
        nxt: int = fn_new_block(f, "enum.next")
        e_branch(m, f, eq, hit, nxt)
        fn_switch(f, hit)
        store_tmp_slot(m, f, tmp, mobj, ci.name)
        e_jump(m, f, end)
        fn_switch(f, nxt)
        i += 1
    e_call_rt_void(m, f, "pa_raise",
                   [e_const_str(m, f, intern_str(m, "ValueError")),
                    e_const_str(m, f, intern_str(m, "enum value is not a valid member"))])
    # Raise is noreturn; omit jump to end to avoid merging uninitialized tmp.
    e_end_unreachable(m, f)
    fn_switch(f, end)
    return e_load_slot(m, f, tmp, ci.name)


def enum_str_of(m: IrMod, f: IrFn, ci: Cls, obj: int) -> int:
    # Enum str formats as "ClassName.member".
    nm: int = e_field_get(m, f, obj, 8 * (1 + 1), IR_STR)
    head: int = e_call_rt(m, f, "pa_str_concat", IR_STR,
                         [e_const_str(m, f, intern_str(m, ci.name)),
                          e_const_str(m, f, intern_str(m, "."))])
    rc_temp_push(m, f, head)
    out: int = e_call_rt(m, f, "pa_str_concat", IR_STR, [head, nm])
    rc_temp_push(m, f, out)
    return out


def enum_repr_of(m: IrMod, f: IrFn, ci: Cls, obj: int) -> int:
    # Enum repr formats as "<ClassName.member: value>" (int values only).
    nm: int = e_field_get(m, f, obj, 8 * (1 + 1), IR_STR)
    vv: int = e_field_get(m, f, obj, 8 * (1 + 0), IR_INT)
    vs: int = e_call_rt(m, f, "pa_str_from_i64", IR_STR, [vv])
    rc_temp_push(m, f, vs)
    head: int = e_call_rt(m, f, "pa_str_concat", IR_STR,
                         [e_const_str(m, f, intern_str(m, "<")),
                          e_const_str(m, f, intern_str(m, ci.name))])
    rc_temp_push(m, f, head)
    h2: int = e_call_rt(m, f, "pa_str_concat", IR_STR,
                       [head, e_const_str(m, f, intern_str(m, "."))])
    rc_temp_push(m, f, h2)
    h3: int = e_call_rt(m, f, "pa_str_concat", IR_STR, [h2, nm])
    rc_temp_push(m, f, h3)
    h4: int = e_call_rt(m, f, "pa_str_concat", IR_STR,
                       [h3, e_const_str(m, f, intern_str(m, ": "))])
    rc_temp_push(m, f, h4)
    h5: int = e_call_rt(m, f, "pa_str_concat", IR_STR, [h4, vs])
    rc_temp_push(m, f, h5)
    out: int = e_call_rt(m, f, "pa_str_concat", IR_STR,
                        [h5, e_const_str(m, f, intern_str(m, ">"))])
    rc_temp_push(m, f, out)
    return out
