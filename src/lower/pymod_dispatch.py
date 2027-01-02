# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


def pymod_extract(imports_ctx: PyImportContext, mod: str, stmts: list[Node], srcpath: str) -> None:
    pymodcls_load_bases(imports_ctx, mod, stmts, srcpath)
    pymod_ann_scope_push(imports_ctx, srcpath, stmts)
    # Register module struct layouts into the current compilation unit.
    struct_prescan(imports_ctx.semantic.c_imports, imports_ctx.struct_defaults, stmts)
    # Register class names and literal defaults before extracting functions/constants.
    if pymod_const_idx(imports_ctx, mod, "__name__") < 0:
        pymod_add_const(imports_ctx, mod, "__name__", IR_STR)
    if pymod_const_idx(imports_ctx, mod, "__file__") < 0:
        pymod_add_const(imports_ctx, mod, "__file__", IR_STR)
    if pymod_const_idx(imports_ctx, mod, "__package__") < 0:
        pymod_add_const(imports_ctx, mod, "__package__", IR_STR)
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "CLASSDEF":
            pymod_add_cls(imports_ctx, mod, head_args(st.head))
        else:
            pymod_scan_defvals(imports_ctx, mod, st)
        i += 1
    pymodcls_scan(imports_ctx, mod, stmts)
    pymod_reexport_scan(imports_ctx, mod, stmts, srcpath)
    i = 0
    while i < len(stmts):
        st = stmts[i]
        if st.kind == "FUNCDEF":
            ret: str = ""
            if pymod_is_cm_decorated(imports_ctx, stmts, st) == 1:
                pymod_add_fn(imports_ctx, mod, head_args(st.head), ["*unknown"], [""],
                             ["args"], "_GeneratorContextManager")
                i += 1
                continue
            rg: list[Node] = maybe_grp(st, "returns:")
            if rg:
                ret = pymod_ann_ty(imports_ctx, rg[0], mod)
            body_f: list[Node] = grp(st, "body:")
            has_y: int = cov_has_yield_block(body_f)
            is_async_f: bool = st.head.find(" async") >= 0
            if has_y == 1:
                yty: str = pymod_gen_elem_ty(imports_ctx, st, mod)
                if is_async_f:
                    if not ret.startswith("asyncgen["):
                        ret = "asyncgen[" + yty + "]"
                else:
                    if not ret.startswith("generator[") and ret != "generator":
                        ret = "generator[" + yty + "]"
            elif is_async_f:
                if ret == "":
                    ret = IR_NONE
                if not ret.startswith("coroutine["):
                    ret = "coroutine[" + ret + "]"
            # Register contextlib.contextmanager as (*args: unknown) -> _GeneratorContextManager
            # so decorator applications and calls match the *args wrapper ABI.
            if ret == "" and mod == "contextlib" and head_args(st.head) == "contextmanager":
                ret = "func(*unknown) -> _GeneratorContextManager"
            pymod_scan_fn(imports_ctx, mod, st, ret)
        elif st.kind == "LABELED":
            pymod_scan_const(imports_ctx, mod, st, stmts)
        i += 1
    # Re-infer unannotated class/static methods after top-level functions of
    # the same module are indexed, so `return calc()` resolves its ABI type.
    for mrow in imports_ctx.methods:
        if mrow.owner < 0 or mrow.owner >= len(imports_ctx.layouts):
            continue
        lay: PyClassLayout = imports_ctx.layouts[mrow.owner]
        if lay.mod != mod or mrow.annotation != "" or mrow.signature.ret != "unknown":
            continue
        if mrow.name == "__init__" or mrow.kind == 9:
            continue
        for b in grp(lay.node, "body:"):
            if b.kind == "FUNCDEF" and head_args(b.head) == mrow.name:
                nr: str = pymodcls_infer_ret(imports_ctx, mrow.owner, b,
                                             mrow.signature.names, mrow.signature.params)
                if nr != "" and nr != "unknown":
                    mrow.signature.ret = nr
                break
    pymod_ann_scope_pop(imports_ctx)


def pymod_ensure(imports_ctx: PyImportContext, srcpath: str, mod: str) -> bool:
    if mod == "typing": typing_seed(imports_ctx)
    if mod in imports_ctx.loaded:
        return True
    sp: str = pymod_find_source(imports_ctx, srcpath, mod)
    if sp == "":
        return False
    src: str = pymod_read_input(imports_ctx, srcpath, mod, sp)
    tree: Node = parse_source(src)
    if tree.kind != "SEQ" or tree.head != "Module":
        return False
    # Expand @dataclass before extracting module interfaces so synthesized methods exist.
    expand_dc_list(tree.kids, "")
    imports_ctx.loaded.add(mod)
    caller: PyModuleSource = imports_ctx.source
    imports_ctx.source = PyModuleSource(mod, sp)
    pymod_extract(imports_ctx, mod, tree.kids, sp)
    imports_ctx.source = caller
    return True


def pymod_fn_row(imports_ctx: PyImportContext, mod: str, member: str) -> int:
    return imports_ctx.fn_index.get(mod + "." + member, -1)


# Track optional params only for imported interfaces; Callable erases default flags,
# so default lookups verify runtime function identity.
def register_callback(imports_ctx: PyImportContext, row: int) -> None:
    sig: PyFunctionSignature = imports_ctx.functions[row]
    if sig.key.startswith("typing."):
        return
    for i, default in enumerate(sig.defaults):
        if default != "" and default != "x":
            key: str = ty_func(sig.params, sig.ret)
            rows: list[int] = imports_ctx.callback_rows.get(key, [])
            if row not in rows:
                rows.append(row)
                imports_ctx.callback_rows[key] = rows
            return


def register_callback_module(imports_ctx: PyImportContext, mod: str) -> None:
    if mod in imports_ctx.callback_modules:
        return
    imports_ctx.callback_modules.add(mod)
    for row, sig in enumerate(imports_ctx.functions):
        if sig.key.startswith(mod + ".") and sig.key[len(mod) + 1:].find(".") < 0:
            register_callback(imports_ctx, row)


def pymod_record_choice(m: IrMod, f: IrFn, name: str, row: int) -> None:
    choices: dict[str, list[int]] = f.import_choices
    if fn_slot_find(f, name) < 0:
        choices = m.import_choices
    rows: list[int] = choices.get(name, [])
    if row not in rows:
        rows.append(row)
        choices[name] = rows


def pymod_value_rows(m: IrMod, f: IrFn, value: Node) -> list[int]:
    rows: list[int] = []
    if is_name_expr(value):
        name: str = head_args(value.head)
        if fn_slot_find(f, name) >= 0:
            return f.import_choices.get(name, [])
        return m.import_choices.get(name, [])
    if is_attribute_expr(value):
        receiver: Node = value.kids[0]
        mod: str = pymod_node_module(m.imports, receiver)
        if mod != "":
            member: str = value.head[11:len(value.head) - 1]
            targets: list[str] = pymod_targets(m.imports, receiver)
            if not targets:
                targets = [mod]
            for target in targets:
                row: int = pymod_fn_row(m.imports, target, member)
                if row >= 0:
                    rows.append(row)
    return rows


def pymod_copy_choices(m: IrMod, f: IrFn, target: Node, value: Node) -> None:
    if is_name_expr(target):
        name: str = head_args(target.head)
        for row in pymod_value_rows(m, f, value):
            pymod_record_choice(m, f, name, row)


def pymod_call_default(m: IrMod, f: IrFn, fn: Node, callee: int, pos: int, ty: str, enc: str) -> int:
    rows: list[int] = pymod_value_rows(m, f, fn)
    if len(rows) > 1:
        return pymod_alias_default(m, f, fn, callee, pos, ty)
    return pymod_default_emit(m, f, ty, enc)


def pymod_alias_default(m: IrMod, f: IrFn, fn: Node, callee: int, pos: int, ty: str) -> int:
    # Compare actual function identity, not the order of assignments in the AST.
    name: str = fn.head
    rows: list[int] = pymod_value_rows(m, f, fn)
    if not rows:
        unsup("unknown imported default: " + name)
    slot: int = fn_slot_new(f, ty)
    done: int = fn_new_block(f, "import.default.join")
    for row in rows:
        if pos >= len(m.imports.functions[row].defaults) or m.imports.functions[row].defaults[pos] in ("", "x"):
            unsup("missing imported default: " + name)
        ft: str = pymod_ftype(m.imports.functions[row].params, m.imports.functions[row].defaults, m.imports.functions[row].ret)
        expected: int = e_load_global(m, f, gadd(m, m.imports.functions[row].key, ft), ft)
        here: int = fn_new_block(f, "import.default.hit")
        other: int = fn_new_block(f, "import.default.next")
        e_branch(m, f, e_cmp(m, f, "eq", callee, expected), here, other)
        fn_switch(f, here)
        value: int = pymod_default_emit(m, f, ty, m.imports.functions[row].defaults[pos])
        e_store_slot(m, f, slot, value)
        e_jump(m, f, done)
        fn_switch(f, other)
    mod_raise_type_msg(m, f, "TypeError", "unresolved imported function default")
    fn_switch(f, done)
    result: int = e_load_slot(m, f, slot, ty)
    e_store_slot(m, f, slot, zero_value(m, f, ty))
    return result


def pymod_const_idx(imports_ctx: PyImportContext, mod: str, member: str) -> int:
    return imports_ctx.const_index.get(mod + "." + member, -1)


def pymod_is_cls(imports_ctx: PyImportContext, mod: str, member: str) -> int:
    key: str = mod + "." + member
    i: int = 0
    while i < len(imports_ctx.classes):
        if imports_ctx.classes[i] == key:
            return 1
        i += 1
    return 0


# Symbol numbers in emitted instructions are local to this module.
def lower_symbol_index(table: list[str], key: str) -> int:
    for i, item in enumerate(table):
        if item == key:
            return i
    table.append(key)
    return len(table) - 1


def pymod_emit_import(m: IrMod, f: IrFn, mod: str) -> None:
    idx: int = lower_symbol_index(m.facts.imports, mod)
    builder_emit(m, f, rec_reference("import.module", idx))


def pymod_parse_import_head(h: str) -> list[PyImportItem]:
    # Return locally so recursive module loads do not clobber pending imports.
    result: list[PyImportItem] = []
    toks: list[str] = mod_split(h[7:].replace(",", " "), " ")
    items: list[str] = []
    i0: int = 0
    while i0 < len(toks):
        if toks[i0] != "":
            items.append(toks[i0])
        i0 += 1
    i: int = 0
    while i < len(items):
        mname: str = items[i]
        bind: str = mname
        if i + 2 < len(items):
            if items[i + 1] == "as":
                bind = items[i + 2]
                i += 2
        result.append(PyImportItem(mname, bind))
        i += 1
    return result


def pymod_tag_slot(f: IrFn, binding: PySymbolBinding, name: str) -> int:
    if binding.slot < 0:
        binding.slot = fn_slot_new(f, IR_INT)
        f.slot_names[binding.slot] = name
    return binding.slot


def pymod_emit_alias(m: IrMod, f: IrFn, bind: str, mod: str) -> None:
    pymod_alias_add(m.imports, bind, mod)
    pymod_emit_import(m, f, mod)
    if len(m.imports.scopes) == 1:
        return
    binding: PySymbolBinding = py_lookup(m.imports, bind)
    # Track even one target: an import may not execute on every path.
    if len(binding.modules) > 1 or m.policy.scoped_imports:
        slot: int = pymod_tag_slot(f, binding, bind)
        tag: int = idx_in_list(mod, binding.modules) + 1
        e_store_slot(m, f, slot, e_const_int(m, f, tag))


def pymod_targets(imports_ctx: PyImportContext, receiver: Node) -> list[str]:
    if is_name_expr(receiver) and len(imports_ctx.scopes) > 1:
        scope: PyImportScope = py_scope_current(imports_ctx)
        binding: PySymbolBinding = scope.symbols.get(head_args(receiver.head), PY_UNBOUND)
        if binding.kind == PY_MODULE:
            return binding.modules
    return []


def pymod_access(m: IrMod, f: IrFn, receiver: Node, mod: str, member: str, ty: str, store: int) -> int:
    # Resolve at the use site, not by the last branch visited during lowering.
    targets: list[str] = pymod_targets(m.imports, receiver)
    tag: int = -1
    name: str = head_args(receiver.head)
    if targets and (len(targets) > 1 or m.policy.scoped_imports):
        binding: PySymbolBinding = py_lookup(m.imports, name)
        tag = local_read(m, f, pymod_tag_slot(f, binding, name), IR_INT)
    if len(targets) <= 1:
        gi: int = pymod_extern_global(m, mod, member, ty)
        if store >= 0:
            store_global_known(m, f, gi, store)
            return -1
        return e_load_global(m, f, gi, ty)
    if store >= 0 and is_heap(m.imports, ty):
        # All outgoing edges borrow the same temporary; none may consume it alone.
        fresh_take(f, store)
    done: int = fn_new_block(f, "module.join")
    slot: int = -1
    if store < 0:
        slot = fn_slot_new(f, ty)
    for i, target in enumerate(targets):
        if pymod_member_ty_text(m.imports, target, member) != ty:
            unsup("incompatible imported member: " + target + "." + member)
        hit: int = fn_new_block(f, "module.hit")
        other: int = fn_new_block(f, "module.next")
        e_branch(m, f, e_cmp(m, f, "eq", tag, e_const_int(m, f, i + 1)), hit, other)
        fn_switch(f, hit)
        gi = pymod_extern_global(m, target, member, ty)
        if store >= 0:
            store_global_known(m, f, gi, store)
        else:
            e_store_slot(m, f, slot, e_load_global(m, f, gi, ty))
        e_jump(m, f, done)
        fn_switch(f, other)
    mod_raise_type_msg(m, f, "UnboundLocalError", "unbound module: " + name)
    fn_switch(f, done)
    if store >= 0:
        return -1
    # A borrowed global was joined, not retained. Do not leave an owned slot.
    result: int = e_load_slot(m, f, slot, ty)
    e_store_slot(m, f, slot, zero_value(m, f, ty))
    return result


def pymod_gen_import(m: IrMod, f: IrFn, n: Node) -> bool:
    # Emit import.module for pure-Python modules; return 0 for native modules.
    imports: list[PyImportItem] = pymod_parse_import_head(n.head)
    cnt: int = len(imports)
    if cnt == 0:
        return False
    i: int = 0
    while i < cnt:
        imports[i].mod = pymod_canon_name(m.imports, m.srcpath, imports[i].mod)
        i += 1
    any_py: bool = False
    i = 0
    while i < cnt:
        if pymod_is_module(m.imports, imports[i].mod):
            any_py = True
        i += 1
    if not any_py:
        return False
    i = 0
    while i < cnt:
        if not pymod_is_module(m.imports, imports[i].mod):
            unsup("import " + imports[i].mod + "  (mixed native/pure-Python module import not modeled)")
        i += 1
    i = 0
    while i < cnt:
        mname: str = imports[i].mod
        bind: str = imports[i].bind
        if mname.find(".") >= 0 and bind == mname:
            unsup("import " + mname + "  (use an as alias)")
        if not pymod_ensure(m.imports, m.srcpath, mname):
            unsup("import " + mname + "  (module source not found or interface extraction failed)")
        pymod_emit_alias(m, f, bind, mname)
        i += 1
    return True


def pymod_has_member(imports_ctx: PyImportContext, mod: str, nm: str) -> bool:
    # Synthetic annotation and intrinsic bindings have no Python definition row.
    if mod == "typing" and typing_alias_heap(nm) == 1:
        return True
    if mod == "itertools" and it_native_member(nm):
        return True
    if mod == "functools" and ft_native_member(nm):
        return True
    if pymod_fn_row(imports_ctx, mod, nm) >= 0:
        return True
    if pymod_const_idx(imports_ctx, mod, nm) >= 0:
        return True
    if pymodcls_of_attr(imports_ctx, mod, nm) >= 0:
        return True
    return False


def pymod_star_register(imports_ctx: PyImportContext, mod: str) -> None:
    pubs: list[str] = pymod_public_members(imports_ctx, mod)
    i: int = 0
    while i < len(pubs):
        nm: str = pubs[i]
        pymod_from_register_bind(imports_ctx, mod, nm, nm)
        if pymod_not_in(imports_ctx.star_names, nm):
            imports_ctx.star_names.append(nm)
        i += 1


def pymod_scan_imports(imports_ctx: PyImportContext, stmts: list[Node], srcpath: str) -> None:
    # Preload pure-Python module interfaces before global inference requires member lookups.
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        k: str = st.kind
        if k == "LEAF" and st.head[0:7] == "Import ":
            imports: list[PyImportItem] = pymod_parse_import_head(st.head)
            j: int = 0
            while j < len(imports):
                mn: str = pymod_canon_name(imports_ctx, srcpath, imports[j].mod)
                if pymod_is_module(imports_ctx, mn):
                    if pymod_ensure(imports_ctx, srcpath, mn):
                        pymod_alias_add(imports_ctx, imports[j].bind, mn)
                j += 1
        elif k == "LEAF" and st.head[0:11] == "ImportFrom(":
            modf: str = st.head[11:len(st.head) - 1]
            modf = pymod_canon_name(imports_ctx, srcpath, modf)
            if pymod_is_module(imports_ctx, modf):
                if pymod_ensure(imports_ctx, srcpath, modf):
                    jf: int = 0
                    while jf < len(st.labels):
                        mem: str = st.labels[jf]
                        bd: str = mem
                        if jf < len(st.imp_names):
                            bd = st.imp_names[jf]
                        if mem == "*":
                            pymod_star_register(imports_ctx, modf)
                        elif pymod_has_member(imports_ctx, modf, mem):
                            pymod_from_register_bind(imports_ctx, modf, bd, mem)
                        else:
                            sub: str = modf + "." + mem
                            if pymod_is_module(imports_ctx, sub):
                                if pymod_ensure(imports_ctx, srcpath, sub):
                                    pymod_alias_add(imports_ctx, bd, sub)
                            else:
                                pymod_from_register_bind(imports_ctx, modf, bd, mem)
                        jf += 1
        elif k in ("IF", "WHILE", "FOR"):
            j2: int = 0
            while j2 < len(st.groups):
                lab: str = st.groups[j2].label
                if lab in ("body:", "orelse:"):
                    pymod_scan_imports(imports_ctx, st.groups[j2].kids, srcpath)
                j2 += 1
        i += 1


def pymod_node_module(imports_ctx: PyImportContext, n: Node) -> str:
    if is_name_expr(n):
        return pymod_alias_find(imports_ctx, head_args(n.head))
    return ""


def pymod_attr_resolve(imports_ctx: PyImportContext, n: Node) -> PyMemberRef:
    if not is_attribute_expr(n):
        return PY_NO_MEMBER
    mod: str = pymod_node_module(imports_ctx, n.kids[0])
    if mod == "":
        return PY_NO_MEMBER
    member: str = n.head[11:len(n.head) - 1]
    kind: int = 3  # Recognized module, unmodeled member.
    if (mod == "itertools" and it_native_member(member)) or (mod == "functools" and ft_native_member(member)):
        kind = 5
    elif pymod_fn_row(imports_ctx, mod, member) >= 0:
        kind = 1
    elif pymod_const_idx(imports_ctx, mod, member) >= 0:
        kind = 2
    elif pymodcls_of_attr(imports_ctx, mod, member) >= 0:
        kind = 4
    return PyMemberRef(mod, member, kind)


def pymod_member_ty_text(imports_ctx: PyImportContext, mod: str, member: str) -> str:
    fi: int = pymod_fn_row(imports_ctx, mod, member)
    if fi >= 0:
        return pymod_ftype(imports_ctx.functions[fi].params, imports_ctx.functions[fi].defaults, imports_ctx.functions[fi].ret)
    ci: int = pymod_const_idx(imports_ctx, mod, member)
    if ci >= 0:
        return imports_ctx.constants[ci].ty
    return ""


def pymod_special_result(m: IrMod, env: Env, n: Node, mod: str, member: str, ret: str) -> str:
    # Standard library copy hooks preserve the outer type, not the alias.
    if mod == "copy" and (member in ("copy", "deepcopy")) and ret == "unknown":
        args: list[Node] = maybe_grp(n, "args:")
        if len(args) == 1 and call_has_keywords(n) == 0:
            ty: str = expr_type(m, env, args[0])
            if ty == IR_STR or ty == IR_INT or ty_is_list_ty(ty) == 1:
                return ty
            if ty_is_dict_ty(ty) or ty_is_set_ty(ty):
                return ty
    return ret


def pymod_ret_ty_text(imports_ctx: PyImportContext, mod: str, member: str) -> str:
    fi: int = pymod_fn_row(imports_ctx, mod, member)
    if fi >= 0:
        return imports_ctx.functions[fi].ret
    return ""
# Functions/constants load extern globals into slots (funcs RC-update, constants do not);
# classes are compile-time aliases emitting extern ctor calls at use sites.
def pymod_from_row(imports_ctx: PyImportContext, nm: str) -> PySymbolBinding:
    binding: PySymbolBinding = py_lookup(imports_ctx, nm)
    if binding.kind > 0:
        return binding
    return PY_UNBOUND


def pymod_from_ty(imports_ctx: PyImportContext, nm: str) -> str:
    return pymod_from_row(imports_ctx, nm).ty


class MemberCallTarget:
    def __init__(self, ref: PyMemberRef, native: bool, error: str) -> None:
        self.ref: PyMemberRef = ref
        self.native: bool = native
        self.error: str = error


def resolve_call_member(imports: PyImportContext, fn: Node) -> MemberCallTarget:
    # Native tables take precedence. A recognized but unsupported name
    # must not fall through to a Python module or a receiver method.
    ref: PyMemberRef = mod_resolve_attr(imports, fn)
    native: bool = ref.kind != 0
    if not native:
        ref = pymod_attr_resolve(imports, fn)
    error: str = ""
    if (native and ref.kind == 2) or ref.kind == 3:
        error = "import " + ref.mod + " member " + ref.member + " (module member table not modeled)"
    elif ref.kind == 2:
        error = "import " + ref.mod + " member " + ref.member + " is not callable (a constant)"
    return MemberCallTarget(ref, native, error)


def pymod_from_ret(imports_ctx: PyImportContext, binding: PySymbolBinding) -> str:
    if binding.kind == 1:
        fi: int = pymod_fn_row(imports_ctx, binding.mod, binding.member)
        if fi < 0:
            return ""
        return imports_ctx.functions[fi].ret
    if binding.kind == 3:
        cci_r: int = pymodcls_of_attr(imports_ctx, binding.mod, binding.member)
        if cci_r >= 0:
            return imports_ctx.layouts[cci_r].ty
        return pymodcls_type(binding.mod, binding.member)
    return binding.ty


def pymod_from_add(imports_ctx: PyImportContext, nm: str, mod: str, member: str, kind: int, ty: str) -> None:
    scope: PyImportScope = py_scope_current(imports_ctx)
    scope.symbols[nm] = PySymbolBinding(nm, mod, member, kind, ty)


def pymod_from_register_bind(imports_ctx: PyImportContext, mod: str, bind: str, nm: str) -> None:
    # Unmodeled members remain unregistered so gen_stmt fails closed in source order.
    if mod == "typing" and typing_alias_heap(nm) == 1:
        pymod_from_add(imports_ctx, bind, mod, nm, 3, nm)
        return
    # Re-exported class layout types come from the defining module.
    # kind 4 emits no import-statement IR (native itertools/functools members).
    if mod == "itertools" and it_native_member(nm):
        it_imp_add(imports_ctx, bind, nm)
        return
    if mod == "functools" and ft_native_member(nm):
        ft_imp_add(imports_ctx, bind, nm)
        return
    fi: int = pymod_fn_row(imports_ctx, mod, nm)
    if fi >= 0:
        register_callback(imports_ctx, fi)
        pymod_from_add(imports_ctx, bind, mod, nm, 1,
                       pymod_ftype(imports_ctx.functions[fi].params, imports_ctx.functions[fi].defaults, imports_ctx.functions[fi].ret))
        return
    ci: int = pymod_const_idx(imports_ctx, mod, nm)
    if ci >= 0:
        pymod_from_add(imports_ctx, bind, mod, nm, 2, imports_ctx.constants[ci].ty)
        return
    cci_b: int = pymodcls_of_attr(imports_ctx, mod, nm)
    if cci_b >= 0:
        pymod_from_add(imports_ctx, bind, mod, nm, 3, "type[" + imports_ctx.layouts[cci_b].ty + "]")


def pymod_from_register(imports_ctx: PyImportContext, mod: str, nm: str) -> None:
    pymod_from_register_bind(imports_ctx, mod, nm, nm)


def pymod_gen_const(m: IrMod, f: IrFn, receiver: Node, mod: str, member: str) -> int:
    ci: int = pymod_const_idx(m.imports, mod, member)
    if ci < 0:
        unsup("unknown module constant: " + mod + "." + member)
    return pymod_access(m, f, receiver, mod, member, m.imports.constants[ci].ty, -1)


def pymod_extern_global(m: IrMod, mod: str, member: str, ty: str) -> int:
    # Cross-module extern global debug name "mod.member" encodes symbol prefix for asm.
    return gadd(m, mod + "." + member, ty)


def pymod_emit_big_dec(m: IrMod, f: IrFn, txt: str) -> int:
    if txt[0:1] == "-":
        vb: int = e_const_big(m, f, big_norm_dec(txt[1:len(txt)]))
        rb: int = e_call_rt(m, f, "pa_big_neg", "big", [vb])
        rc_temp_push(m, f, rb)
        return rb
    return e_const_big(m, f, big_norm_dec(txt))


def pymod_default_emit(m: IrMod, f: IrFn, want: str, enc: str) -> int:
    ty: str = pymod_default_ty(enc)
    if enc == "n":
        v: int = e_const_none(m, f)
    elif enc[0:1] == "B":
        return pymod_emit_big_dec(m, f, enc[1:len(enc)])
    elif enc[0:1] == "u":
        txt_u: str = enc[1:len(enc)]
        if len(txt_u) > 3 and txt_u.endswith("u64"):
            txt_u = txt_u[0:len(txt_u) - 3]
        if want == "big":
            return pymod_emit_big_dec(m, f, txt_u)
        v = e_const_int_ty(m, f, parse_u64_text(txt_u), "u64")
    elif enc[0:1] == "i":
        if want == "big":
            return pymod_emit_big_dec(m, f, enc[1:len(enc)])
        v = e_const_int_ty(m, f, int(enc[1:len(enc)]), ty)
    elif enc[0:1] == "f":
        v = e_const_float(m, f, float(enc[1:len(enc)]))
    elif enc[0:1] == "b":
        bv: int = 0
        if enc == "b1":
            bv = 1
        v = e_const_bool(m, f, bv)
    elif enc[0:1] == "s":
        v = e_const_str(m, f, intern_str(m, enc[1:len(enc)]))
    elif enc[0:1] == "y":
        v = e_const_str_ty(m, f, intern_bytes(m, enc[1:len(enc)]), "bytes")
    else:
        unsup("module function default values not modeled")
        return -1
    if want == "big" and (ty == IR_INT or ty == "u64"):
        if ty == "u64":
            txt: str = enc[1:len(enc)]
            if len(txt) > 3 and txt.endswith("u64"):
                txt = txt[0:len(txt) - 3]
            return e_const_big(m, f, big_norm_dec(txt))
        if ty == IR_INT:
            return e_const_big(m, f, big_norm_dec(enc[1:len(enc)]))
    if ty == "":
        return v
    return coerce(m, f, v, ty, want)


def pymod_param_name(imports_ctx: PyImportContext, fi: int, i: int) -> str:
    ns: list[str] = imports_ctx.functions[fi].names
    if i < len(ns):
        return ns[i]
    return ""


def pymod_actual_type(m: IrMod, f: IrFn, env: Env, fi: int, pos: int, arg: Node) -> str:
    src: str = expr_type(m, env, arg)
    sig: PyFunctionSignature = m.imports.functions[fi]
    if sig.dynamic_lists and pymod_param_name(m.imports, fi, pos) in sig.dynamic_lists:
        check_list_actual(m, f, env, arg, src, sig.params[pos])
    return src


def pymod_call_value(m: IrMod, f: IrFn, callee: int, argv: list[int], ty: str) -> int:
    v: int = e_call_ind(m, f, callee, ty, argv)
    # Indirect calls returning unknown push to temp stack for release.
    if ty == "unknown":
        rc_temp_push_unknown(m, f, v)
    return v


def pymod_heapq_fast(m: IrMod, f: IrFn, env: Env, n: Node, member: str) -> int:
    if len(maybe_grp(n, "keywords:")) != 0:
        return -1
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) == 0:
        return -1
    ai: int = 0
    while ai < len(args):
        if args[ai].kind == "BIN" and args[ai].head == "Starred":
            return -1
        ai += 1
    t0: str = expr_type(m, env, args[0])
    if t0 != "list[int]":
        return -1
    if (member == "heappush" or member == "heappush_max") and len(args) == 2:
        t1: str = expr_type(m, env, args[1])
        if t1 != IR_INT and t1 != IR_BOOL:
            return -1
        h0: int = gen_expr(m, f, env, args[0])
        v1: int = coerce(m, f, gen_expr(m, f, env, args[1]), t1, IR_INT)
        rt_nm: str = "pa_heapq_push" if member == "heappush" else "pa_heapq_push_max"
        e_call_rt_void(m, f, rt_nm, [h0, v1])
        return e_const_none(m, f)
    if (member == "heappushpop" or member == "heapreplace" or
            member == "heappushpop_max" or member == "heapreplace_max") and len(args) == 2:
        t1r: str = expr_type(m, env, args[1])
        if t1r != IR_INT and t1r != IR_BOOL:
            return -1
        h0r: int = gen_expr(m, f, env, args[0])
        v1r: int = coerce(m, f, gen_expr(m, f, env, args[1]), t1r, IR_INT)
        rt_r: str = "pa_heapq_pushpop"
        if member == "heapreplace":
            rt_r = "pa_heapq_replace"
        elif member == "heappushpop_max":
            rt_r = "pa_heapq_pushpop_max"
        elif member == "heapreplace_max":
            rt_r = "pa_heapq_replace_max"
        return e_call_rt(m, f, rt_r, IR_INT, [h0r, v1r])
    if (member == "heappop" or member == "heappop_max") and len(args) == 1:
        h1: int = gen_expr(m, f, env, args[0])
        rt_p: str = "pa_heapq_pop" if member == "heappop" else "pa_heapq_pop_max"
        return e_call_rt(m, f, rt_p, IR_INT, [h1])
    if (member == "heapify" or member == "heapify_max") and len(args) == 1:
        h2: int = gen_expr(m, f, env, args[0])
        rt_h: str = "pa_heapq_heapify" if member == "heapify" else "pa_heapq_heapify_max"
        e_call_rt_void(m, f, rt_h, [h2])
        return e_const_none(m, f)
    return -1


def pymod_bisect_fast(m: IrMod, f: IrFn, env: Env, n: Node, member: str) -> int:
    if member != "bisect_left" and member != "bisect_right" and member != "bisect":
        return -1
    if len(maybe_grp(n, "keywords:")) != 0:
        return -1
    args: list[Node] = maybe_grp(n, "args:")
    na: int = len(args)
    if na < 2 or na > 4:
        return -1
    ai: int = 0
    while ai < na:
        if args[ai].kind == "BIN" and args[ai].head == "Starred":
            return -1
        ai += 1
    if expr_type(m, env, args[0]) != "list[int]":
        return -1
    t1: str = expr_type(m, env, args[1])
    if t1 != IR_INT and t1 != IR_BOOL:
        return -1
    t2: str = expr_type(m, env, args[2]) if na >= 3 else IR_INT
    t3: str = expr_type(m, env, args[3]) if na >= 4 else IR_INT
    if (t2 != IR_INT and t2 != IR_BOOL) or (t3 != IR_INT and t3 != IR_BOOL):
        return -1
    a0: int = gen_expr(m, f, env, args[0])
    a1: int = coerce(m, f, gen_expr(m, f, env, args[1]), t1, IR_INT)
    a2: int = coerce(m, f, gen_expr(m, f, env, args[2]), t2, IR_INT) if na >= 3 else e_const_int(m, f, 0)
    a3: int = coerce(m, f, gen_expr(m, f, env, args[3]), t3, IR_INT) if na >= 4 else e_const_int(m, f, -1)
    rt_b: str = "pa_bisect_left" if member == "bisect_left" else "pa_bisect_right"
    return e_call_rt(m, f, rt_b, IR_INT, [a0, a1, a2, a3])


def pymod_call(m: IrMod, f: IrFn, env: Env, n: Node, mod: str, member: str,
               gi_bind: int) -> int:
    if mod == "heapq" and gi_bind == -1:
        hq_r: int = pymod_heapq_fast(m, f, env, n, member)
        if hq_r >= 0:
            return hq_r
    if mod == "bisect" and gi_bind == -1:
        bs_r: int = pymod_bisect_fast(m, f, env, n, member)
        if bs_r >= 0:
            return bs_r
    fi: int = pymod_fn_row(m.imports, mod, member)
    if fi < 0:
        unsup("import " + mod + " member " + member + " (module member table not modeled)")
    params: list[str] = m.imports.functions[fi].params
    defs: list[str] = m.imports.functions[fi].defaults
    ret: str = m.imports.functions[fi].ret
    fty: str = pymod_ftype(params, defs, ret)
    fn: Node = grp(n, "func:")[0]
    callee: int = -1
    if gi_bind <= -2:
        callee = local_read(m, f, -gi_bind - 2, fty)
    elif gi_bind >= 0:
        callee = e_load_global(m, f, gi_bind, fty)
    else:
        callee = pymod_access(m, f, fn.kids[0], mod, member, fty, -1)
    binding: BindingPlan = imported_binding_plan(n, params, m.imports.functions[fi].names)
    args: list[Node] = binding.positional
    npos: int = binding.npos
    vals: list[int] = []
    hasv: list[int] = []
    atys: list[str] = []
    i: int = 0
    while i < len(params):
        vals.append(-1)
        hasv.append(0)
        atys.append("")
        i += 1
    # Pass A1: evaluate positional args first; defer coercion until all args are evaluated.
    pos: int = 0
    vlist: int = -1
    vty: str = ""
    if npos < len(params):
        if params[npos][0:1] == "*":
            vty = params[npos][1:]
    while pos < len(args):
        if args[pos].kind == "BIN" and args[pos].head == "Starred" and len(args[pos].kids) == 1:
            # Splice *dims into the packed *args list.
            if pos < npos:
                unsup("import " + mod + " member " + member + "  (*args expansion does not support fixed positional parameters)")
            if vty == "":
                unsup("import " + mod + " member " + member + "  (too many positional arguments)")
            inner_s: Node = args[pos].kids[0]
            stt_s: str = expr_type(m, env, inner_s)
            sv: int = gen_expr(m, f, env, inner_s)
            if stt_s == IR_STR:
                sl_s: int = e_call_rt(m, f, "pa_str_to_list", "list[str]", [sv])
                rc_temp_push_borrowed(m, f, sl_s)
                sv = sl_s
                stt_s = "list[str]"
            elif not (ty_is_list_ty(stt_s) == 1 or ty_is_tuple_ty(stt_s) == 1 or stt_s == "unknown"):
                unsup("cannot expand " + stt_s + " into *args")
            if vlist < 0:
                vlist = pymod_va_empty(m, f, vty)
            e_call_rt_void(m, f, "pa_list_extend", [vlist, sv])
            pos += 1
            continue
        if pos >= npos:
            if vty == "":
                unsup("import " + mod + " member " + member + "  (too many positional arguments)")
            exp_v: str = m.expect
            m.expect = vty
            aty_v: str = expr_type(m, env, args[pos])
            av_v: int = gen_expr(m, f, env, args[pos])
            m.expect = exp_v
            vlist = pymod_va_arg(m, f, vlist, av_v, aty_v, vty)
            pos += 1
            continue
        pty0: str = params[pos]
        exp_p0: str = m.expect
        m.expect = pty0
        aty0: str = pymod_actual_type(m, f, env, fi, pos, args[pos])
        if boxed_list_literal(args[pos], aty0, pty0):
            av0: int = gen_list_typed_literal(m, f, env, args[pos], pty0, 1)
            aty0 = pty0
        else:
            av0 = gen_expr(m, f, env, args[pos])
        m.expect = exp_p0
        vals[pos] = av0
        hasv[pos] = 1
        atys[pos] = aty0
        pos += 1
    # Pass A2: evaluate keyword args in source order.
    for segment in binding.keywords:
        pi: int = segment.slot
        if pi < 0:
            unsup("import " + mod + " member " + member + "  (unknown keyword argument " + segment.name + ")")
        if hasv[pi] == 1:
            unsup("import " + mod + " member " + member + "  (duplicate argument " + segment.name + ")")
        pty1: str = params[pi]
        exp_p1: str = m.expect
        m.expect = pty1
        aty1: str = pymod_actual_type(m, f, env, fi, pi, segment.value)
        if boxed_list_literal(segment.value, aty1, pty1):
            av1: int = gen_list_typed_literal(m, f, env, segment.value, pty1, 1)
            aty1 = pty1
        else:
            av1 = gen_expr(m, f, env, segment.value)
        m.expect = exp_p1
        vals[pi] = av1
        hasv[pi] = 1
        atys[pi] = aty1
    # Pass A3: coerce all evaluated args in parameter order.
    i = 0
    while i < len(params):
        if hasv[i] == 1 and atys[i] != params[i]:
            # Differing container element domains use promote_container.
            vals[i] = bind_coerce_ty(m, f, vals[i], atys[i], params[i])
            atys[i] = params[i]
        i += 1
    # Pass B: emit default constants in parameter order.
    argv: list[int] = []
    i = 0
    while i < len(params):
        pty: str = params[i]
        if pty == "*":
            i += 1
            continue
        if pty.startswith("*"):
            # Pass an empty container when no *args are supplied.
            if vlist < 0:
                vlist = pymod_va_empty(m, f, pty[1:])
            argv.append(vlist)
            i += 1
            continue
        if hasv[i] == 0:
            if i < len(defs) and defs[i] != "":
                if defs[i] == "x":
                    unsup("import " + mod + " member " + member + " default value is not literalizable")
                vals[i] = pymod_call_default(m, f, fn, callee, i, pty, defs[i])
            else:
                unsup("import " + mod + " member " + member + "  (too few arguments)")
        argv.append(vals[i])
        i += 1
    pymod_box_unknown_float_args(m, f, params, hasv, atys, argv)
    v: int = pymod_call_value(m, f, callee, argv, ret)
    if ret != IR_NONE and is_heap(m.imports, ret) == 1:
        rc_temp_push(m, f, v)
    specific: str = pymod_special_result(m, env, n, mod, member, ret)
    if specific != ret:
        return coerce(m, f, v, ret, specific)
    return v
