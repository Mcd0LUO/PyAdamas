# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 模块接口装载、绑定和调用。
# 顺序契约：lower_pymod.py → lower_pymod_dispatch.py（由 tools/selfhost_manifest.py 拼接）。
# ── R43-SPLIT-HEADER 结束 ──


def pymod_extract(imports_ctx: PyImportContext, mod: str, stmts: list[Node], srcpath: str) -> None:
    pymodcls_load_bases(imports_ctx, mod, stmts, srcpath)
    pymod_ann_scope_push(imports_ctx, srcpath, stmts)
    # 模块 struct 布局登记到当前编译单元布局表（字段类型/偏移跨模块可见）。
    struct_prescan_stmts(imports_ctx.semantic.c_imports, stmts)
    # 先登记类名（注解解析用）与常量字面量默认值表，再提取函数/常量。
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
    # 模块类布局/方法表（构造签名 + vcall 槽号 + 属性/异常类）。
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
            # contextlib.contextmanager 无返回注解，但 stage0 的
            # contextmanager_func_type 把装饰后的名字定型为
            # (*args: unknown) -> _GeneratorContextManager；接口表登记同一类型，
            # 装饰器应用点与调用点才能按 *args 包装 ABI 降级。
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
    if mod == "typing": typing_seed(imports_ctx)  # B02：typing 合成接口表
    if mod in imports_ctx.loaded:
        return True
    sp: str = pymod_find_source(imports_ctx, srcpath, mod)
    if sp == "":
        return False
    src: str = read_source(sp)
    tree: Node = parse_source(src)
    if tree.kind != "SEQ" or tree.head != "Module":
        return False
    # 模块接口提取需与本地编译同口径：@dataclass 在提取前展开合成
    # __init__/__repr__/__eq__，否则跨模块构造/方法签名缺失。
    expand_dc_list(tree.kids, "")
    imports_ctx.loaded.add(mod)
    caller: PyModuleSource = imports_ctx.source
    imports_ctx.source = PyModuleSource(mod, sp)
    pymod_extract(imports_ctx, mod, tree.kids, sp)
    imports_ctx.source = caller
    return True


# ── 成员查询 ───────────────────────────────────────────────────────
def pymod_fn_row(imports_ctx: PyImportContext, mod: str, member: str) -> int:
    return imports_ctx.fn_index.get(mod + "." + member, -1)


# 仅为实际导入的接口登记可选形参。Callable 注解会擦除默认值标记，
# 因此以参数及返回 ABI 分组，读取默认值时仍须核对运行时函数身份。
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


# ── 导入语句 / 成员解析 / 降级 ─────────────────────────────────────
def pymod_parse_import_head(h: str) -> list[PyImportItem]:
    # 局部返回值：递归加载另一个模块时不会覆盖尚未处理的导入项。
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
    # 纯 Python 模块 import：登记别名 + 发 import.module；全 native 时返回 0
    # 交回的 mod_import_items 路径。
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
            unsup("import " + imports[i].mod + " (混合 native/纯 Python 模块导入未建模)")
        i += 1
    i = 0
    while i < cnt:
        mname: str = imports[i].mod
        bind: str = imports[i].bind
        if mname.find(".") >= 0 and bind == mname:
            unsup("import " + mname + " (请使用 as 别名)")
        if not pymod_ensure(m.imports, m.srcpath, mname):
            unsup("import " + mname + " (模块源未找到/接口提取失败)")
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
    # 模块级 import 预处理：只登记纯 Python 模块别名（与 mod_scan_imports 同
    # 口径，错误留给 gen_stmt 按语句顺序出）。接口必须在这里**预加载**：全局
    # 类型推断（infer_module_globals）早于语句降级，那时成员查询已经需要接口表。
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
            # from-import 纯 Python 模块成员登记（全局槽类型 = 成员类型；
            # 函数/常量绑定初始化与类别名见 pymod_fromimport）。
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
    kind: int = 3  # 已识别的模块、未建模的成员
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
# ── from-import 纯 Python 模块成员──────────────────────────────
# stage0 口径（from csv import reader, writer）：
#   * 绑定名占模块级全局槽（hoist_globals）：函数 = func(...) 文本、常量 =
#     常量类型、类 = 类名；
#   * 函数/常量绑定在 import 语句处初始化：extern 全局 load → 绑定槽 store
#     （函数：新值 rc_inc + 旧值 rc_dec；常量：纯 load+store，无 RC）；
#   * 类绑定是编译期别名（import 语句处无 IR；构造调用点发射 extern ctor
#     符号 + 间接 call，与 mod.Cls(...) 同形）。
def pymod_from_row(imports_ctx: PyImportContext, nm: str) -> PySymbolBinding:
    binding: PySymbolBinding = py_lookup(imports_ctx, nm)
    if binding.kind > 0:
        return binding
    return PY_UNBOUND


def pymod_from_ty(imports_ctx: PyImportContext, nm: str) -> str:
    return pymod_from_row(imports_ctx, nm).ty


def pymod_from_ret(imports_ctx: PyImportContext, nm: str) -> str:
    binding: PySymbolBinding = pymod_from_row(imports_ctx, nm)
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
    # 成员类型：函数（已建模签名/返回）> 常量 > 类（含异常类）。未建模成员
    # 不登记，由 gen_stmt 在语句顺序处 fail-closed（保持首错口径）。
    if mod == "typing" and typing_alias_heap(nm) == 1:
        pymod_from_add(imports_ctx, bind, mod, nm, 3, nm)
        return
    # 类成员（含包 __init__ 重导出）：布局类型取定义模块的规范类型文本。
    # T-COV B04：itertools 原生成员从-导入（kind 4 = 无 import 语句 IR）。
    if mod == "itertools" and it_native_member(nm):
        it_imp_add(imports_ctx, bind, nm)
        return
    # functools 原生成员从-导入（kind 4，同 itertools 口径）。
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
    # 跨模块 extern 全局：debug 名 `mod.member`（asm 侧按点号拆出模块符号前缀）。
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
        unsup("模块函数默认值未建模")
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
    # setjmp1：用户间接调用 unknown 返回 → push_temp_unknown（临时栈释放；551_secrets 的 secrets.choice）。
    if ty == "unknown":
        rc_temp_push_unknown(m, f, v)
    return v


def pymod_call(m: IrMod, f: IrFn, env: Env, n: Node, mod: str, member: str,
               gi_bind: int) -> int:
    fi: int = pymod_fn_row(m.imports, mod, member)
    if fi < 0:
        unsup("import " + mod + " member " + member + " (模块成员表未建模)")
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
    args: list[Node] = maybe_grp(n, "args:")
    # 关键字实参（stage0 bind_args 同口径：IR 实参按**形参序**，但实参求值顺序
    # 是「先全部给定实参（位置序 + 关键字书写序），再按形参序补默认值」）。
    kw_name: list[str] = []
    kw_node: list[Node] = []
    i: int = 0
    while i < len(n.groups):
        lab: str = n.groups[i].label
        if lab.startswith("keyword "):
            kw_name.append(lab[8:len(lab) - 1])
            kw_node.append(n.groups[i].kids[0])
        i += 1
    # 位置形参个数（kwonly 前有 "*" 标记）。
    npos: int = 0
    while npos < len(params):
        if params[npos][0:1] == "*":
            break
        npos += 1
    vals: list[int] = []
    hasv: list[int] = []
    atys: list[str] = []
    i = 0
    while i < len(params):
        vals.append(-1)
        hasv.append(0)
        atys.append("")
        i += 1
    # Pass A1：位置实参按顺序求值（covunk：coerce 延迟到全部实参求值之后，
    # 与 stage0 bind_args 的「先求值、再按形参序转换」两遍序一致——此前逐参
    # 求值后立即 coerce 会让后续常量实参的 const 行序提前）。
    pos: int = 0
    vlist: int = -1
    vty: str = ""
    if npos < len(params):
        if params[npos][0:1] == "*":
            vty = params[npos][1:]
    while pos < len(args):
        if args[pos].kind == "BIN" and args[pos].head == "Starred" and len(args[pos].kids) == 1:
            # *dims 转发进模块函数的 *args 形参：展开序列并入打包列表。
            if pos < npos:
                unsup("import " + mod + " member " + member + " (*args 展开不支持固定位置形参)")
            if vty == "":
                unsup("import " + mod + " member " + member + " (位置实参过多)")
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
            # B03：*args 实参打包（stage0 bind_args 的 vararg_list；见 lower_pymodimp）。
            if vty == "":
                unsup("import " + mod + " member " + member + " (位置实参过多)")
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
    # Pass A2：关键字实参按书写顺序求值。
    j: int = 0
    while j < len(kw_name):
        pi: int = -1
        k2: int = 0
        while k2 < len(params):
            if params[k2] != "*":
                if pymod_param_name(m.imports, fi, k2) == kw_name[j]:
                    pi = k2
            k2 += 1
        if pi < 0:
            unsup("import " + mod + " member " + member + " (未知关键字实参 " + kw_name[j] + ")")
        if hasv[pi] == 1:
            unsup("import " + mod + " member " + member + " (重复实参 " + kw_name[j] + ")")
        pty1: str = params[pi]
        exp_p1: str = m.expect
        m.expect = pty1
        aty1: str = pymod_actual_type(m, f, env, fi, pi, kw_node[j])
        if boxed_list_literal(kw_node[j], aty1, pty1):
            av1: int = gen_list_typed_literal(m, f, env, kw_node[j], pty1, 1)
            aty1 = pty1
        else:
            av1 = gen_expr(m, f, env, kw_node[j])
        m.expect = exp_p1
        vals[pi] = av1
        hasv[pi] = 1
        atys[pi] = aty1
        j += 1
    # Pass A3：全部实参求值后，按形参序统一 coerce（stage0 bind_args 两遍序）。
    i = 0
    while i < len(params):
        if hasv[i] == 1 and atys[i] != params[i]:
            # 模块链：容器元素域不同（list[int] → list[float]）走
            # stage0 bind_args 的 promote_container 重建（statistics.quantiles）。
            vals[i] = bind_coerce_ty(m, f, vals[i], atys[i], params[i])
            atys[i] = params[i]
        i += 1
    # Pass B：缺省的按形参序补 const（stage0 bind_args 的第二遍）。
    argv: list[int] = []
    i = 0
    while i < len(params):
        pty: str = params[i]
        if pty == "*":
            i += 1
            continue
        if pty.startswith("*"):
            # *args 形参：没收到实参也要传空容器（callee 形参槽必须有值）。
            if vlist < 0:
                vlist = pymod_va_empty(m, f, pty[1:])
            argv.append(vlist)
            i += 1
            continue
        if hasv[i] == 0:
            if i < len(defs) and defs[i] != "":
                if defs[i] == "x":
                    unsup("import " + mod + " member " + member + " 默认值不可字面化")
                vals[i] = pymod_call_default(m, f, fn, callee, i, pty, defs[i])
            else:
                unsup("import " + mod + " member " + member + " (实参不足)")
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
