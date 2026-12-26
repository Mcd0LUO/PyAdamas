# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_pymodcls.py ——新增段（纯 Python stdlib 模块类：布局/方法表/降级）。
# 顺序契约：lower_pymod.py → lower_pymodcls.py → lower_natcls.py → lower_expr.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──


def pymodcls_import_mod_of(imports_ctx: PyImportContext, stmts: list[Node], bind: str) -> str:
    # 当前模块源码里 import ... [as bind] 绑定的模块名（含相对模块规范化）。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "LEAF" and st.head[0:7] == "Import ":
            toks: list[str] = mod_split(st.head[7:].replace(",", " "), " ")
            items: list[str] = []
            j0: int = 0
            while j0 < len(toks):
                if toks[j0] != "":
                    items.append(toks[j0])
                j0 += 1
            j0 = 0
            while j0 < len(items):
                mname: str = items[j0]
                bname: str = mname
                if j0 + 2 < len(items):
                    if items[j0 + 1] == "as":
                        bname = items[j0 + 2]
                        j0 += 2
                if bname == bind:
                    return pymod_canon_name(imports_ctx, imports_ctx.source.path, mname)
                j0 += 1
        elif st.kind == "LEAF" and st.head[0:11] == "ImportFrom(":
            raw: str = st.head[11:len(st.head) - 1]
            tgt: str = pymod_canon_name(imports_ctx, imports_ctx.source.path, raw)
            j0 = 0
            while j0 < len(st.labels):
                mem: str = st.labels[j0]
                bname = mem
                if j0 < len(st.imp_names):
                    bname = st.imp_names[j0]
                if bname == bind:
                    sub: str = tgt
                    if mem != "" and mem != "*":
                        sub = tgt + "." + mem
                    if pymod_is_module(imports_ctx, sub):
                        return sub
                    return tgt
                j0 += 1
        i += 1
    return ""


def pymodcls_base_key_of(imports_ctx: PyImportContext, mod: str, stmts: list[Node], b: Node) -> str:
    # 类基类表达式 → 全局类键 mod.Cls；支持同模块类、模块别名类、from-import 类。
    if is_name_expr(b):
        bn: str = head_args(b.head)
        if pymodcls_find(imports_ctx, pymodcls_key(mod, bn)) >= 0:
            return pymodcls_key(mod, bn)
        i: int = 0
        while i < len(stmts):
            st: Node = stmts[i]
            if st.kind == "LEAF" and st.head[0:11] == "ImportFrom(":
                raw: str = st.head[11:len(st.head) - 1]
                tgt: str = pymod_canon_name(imports_ctx, imports_ctx.source.path, raw)
                j: int = 0
                while j < len(st.labels):
                    mem: str = st.labels[j]
                    bd: str = mem
                    if j < len(st.imp_names):
                        bd = st.imp_names[j]
                    if bd == bn and mem != "*" and pymodcls_of_attr(imports_ctx, tgt, mem) >= 0:
                        return pymodcls_key(tgt, mem)
                    j += 1
            i += 1
        return ""
    if is_attribute_expr(b):
        recv: Node = b.kids[0]
        mem2: str = b.head[11:len(b.head) - 1]
        if is_name_expr(recv):
            tgt2: str = pymodcls_import_mod_of(imports_ctx, stmts, head_args(recv.head))
            if tgt2 == "":
                tgt2 = pymod_alias_find(imports_ctx, head_args(recv.head))
            if tgt2 != "" and pymodcls_of_attr(imports_ctx, tgt2, mem2) >= 0:
                return pymodcls_key(tgt2, mem2)
        return ""
    return ""


def pymodcls_enum_base_of(imports_ctx: PyImportContext, stmts: list[Node], b: Node) -> bool:
    # 基类表达式是否是 enum 模块的 Enum（from enum import Enum [as E] 或
    # import enum 后的 enum.Enum）。枚举类走专门的编译期类语义。
    if is_name_expr(b):
        bn: str = head_args(b.head)
        i: int = 0
        while i < len(stmts):
            st: Node = stmts[i]
            if st.kind == "LEAF" and st.head[0:11] == "ImportFrom(":
                raw: str = st.head[11:len(st.head) - 1]
                if raw == "enum" or raw.endswith(".enum"):
                    j: int = 0
                    while j < len(st.labels):
                        mem: str = st.labels[j]
                        bd: str = mem
                        if j < len(st.imp_names):
                            bd = st.imp_names[j]
                        if bd == bn and mem == "Enum":
                            return True
                        j += 1
            i += 1
        return False
    if is_attribute_expr(b):
        recv: Node = b.kids[0]
        mem2: str = b.head[11:len(b.head) - 1]
        if is_name_expr(recv) and mem2 == "Enum":
            if pymodcls_import_mod_of(imports_ctx, stmts, head_args(recv.head)) == "enum":
                return True
        return False
    return False


def pymodcls_reserve_chain_slots(imports_ctx: PyImportContext, mod: str, pci: int) -> None:
    # 提取模块接口时同步本地编译器的导入基类槽预留（含精确槽号/空槽位）。
    for c in pymodcls_mro_list(imports_ctx, pci):
        layout: PyClassLayout = imports_ctx.layouts[c]
        for k in range(layout.method_start, layout.method_start + layout.method_count):
            method: PyModuleMethod = imports_ctx.methods[k]
            if method.slot >= 0:
                pymodcls_slot_reserve(imports_ctx, mod, method.slot_key, method.slot)


def pymodcls_load_bases(imports_ctx: PyImportContext, mod: str, stmts: list[Node], srcpath: str) -> None:
    # Load dependencies before opening any rows in the layout table.
    for st in stmts:
        if st.kind == "CLASSDEF":
            for base in st.kids:
                root: Node = base
                if is_attribute_expr(base):
                    root = base.kids[0]
                if is_name_expr(root):
                    dep: str = pymodcls_import_mod_of(imports_ctx, stmts, head_args(root.head))
                    if dep != "" and dep != mod and pymod_is_module(imports_ctx, dep):
                        pymod_ensure(imports_ctx, srcpath, dep)


def pymodcls_scan(imports_ctx: PyImportContext, mod: str, stmts: list[Node]) -> None:
    # 入口（pymod_extract 在登记类名后调用）：先建类表，再逐类抽方法/字段。
    i: int = 0
    while i < len(stmts):
        st: Node = stmts[i]
        if st.kind == "CLASSDEF":
            nm: str = head_args(st.head)
            parent: int = -1
            bad: int = 0
            exc: int = 0
            is_enum: int = 0
            nk: int = len(st.kids)
            k: int = 0
            while k < nk:
                b: Node = st.kids[k]
                if pymodcls_enum_base_of(imports_ctx, stmts, b):
                    is_enum = 1
                elif is_name_expr(b) and is_exc_name(head_args(b.head)):
                    exc = 1
                else:
                    bk0: str = pymodcls_base_key_of(imports_ctx, mod, stmts, b)
                    if bk0 == "":
                        bad = 1
                    else:
                        if parent >= 0:
                            bad = 1
                        parent = pymodcls_find(imports_ctx, bk0)
                        if parent < 0:
                            bad = 1
                k += 1
            # 先解析基类再发布类身份，允许 class Parent(Parent)。
            layout: PyClassLayout = PyClassLayout(mod, nm, st, parent)
            layout.unsupported = bad
            layout.is_exc = exc
            layout.is_enum = is_enum
            if is_enum == 1:
                layout.fields.append(PyClassField("value", IR_INT))
                layout.fields.append(PyClassField("name", IR_STR))
            ci: int = len(imports_ctx.layouts)
            if layout.key not in imports_ctx.layout_index:
                imports_ctx.layout_index[layout.key] = ci
            imports_ctx.layouts.append(layout)
        i += 1
    # 第二遍：类体（方法槽按类定义序 + 方法书写序分配，与 stage0 typecheck 一致）
    i = 0
    while i < len(stmts):
        st = stmts[i]
        if st.kind == "CLASSDEF":
            ci2: int = pymodcls_find(imports_ctx, pymodcls_key(mod, head_args(st.head)))
            if ci2 >= 0:
                bci0: int = pymodcls_base_ci(imports_ctx, ci2)
                if bci0 >= 0:
                    pymodcls_reserve_chain_slots(imports_ctx, mod, bci0)
                pymodcls_scan_body(imports_ctx, ci2, st)
        i += 1
    pymodcls_finalize(imports_ctx)


def pymodcls_base_ci(imports_ctx: PyImportContext, ci: int) -> int:
    if ci < 0 or ci >= len(imports_ctx.layouts):
        return -1
    parent: int = imports_ctx.layouts[ci].parent
    if parent >= ci:
        unsup("cyclic module class hierarchy: " + imports_ctx.layouts[ci].key)
    return parent


def pymodcls_finalize(imports_ctx: PyImportContext) -> None:
    # 基类链收尾：异常传播、字段数前缀、富异常判定、类型名索引。
    for i in range(len(imports_ctx.layouts)):
        pymodcls_implicit_layout(imports_ctx, i)
    for ci, layout in enumerate(imports_ctx.layouts):
        bi: int = pymodcls_base_ci(imports_ctx, ci)
        if bi >= 0:
            base: PyClassLayout = imports_ctx.layouts[bi]
            if base.is_exc == 1:
                layout.is_exc = 1
            if base.unsupported == 1:
                layout.unsupported = 1
            layout.field_base = base.field_base + len(base.fields)
        if layout.is_exc == 1 and (layout.fields or layout.method_count > 0):
            layout.rich = 1
        # -1 未登记，-2 同名歧义；多次扫描不清除歧义。
        old: int = imports_ctx.short_names.get(layout.name, -1)
        if old == -1:
            imports_ctx.short_names[layout.name] = ci
        elif old != ci:
            imports_ctx.short_names[layout.name] = -2
    for index, item in enumerate(imports_ctx.layouts):
        if item.unsupported == 0:
            item.dynamic = pymodcls_dyn_scan_class(imports_ctx, index)


# ── 查询 ───────────────────────────────────────────────────────────
def pymodcls_type(mod: str, name: str) -> str:
    # 标准库接口使用既有的公开短类型名；用户类以定义模块区分身份。
    if mod in PY_MODULE_PATHS:
        return name
    return pymodcls_key(mod, name)


def pymodcls_by_ty(imports_ctx: PyImportContext, ty: str) -> int:
    if ty in imports_ctx.layout_index:
        return imports_ctx.layout_index[ty]
    return imports_ctx.short_names.get(ty, -1)


def pymodcls_is_ty(imports_ctx: PyImportContext, ty: str) -> bool:
    return pymodcls_by_ty(imports_ctx, ty) >= 0


def pymodcls_is_exc_ty(imports_ctx: PyImportContext, ty: str) -> bool:
    ci: int = pymodcls_by_ty(imports_ctx, ty)
    if ci >= 0 and imports_ctx.layouts[ci].is_exc == 1:
        return True
    return False


def pymodcls_method_row(imports_ctx: PyImportContext, ci: int, name: str) -> int:
    # 沿单继承链找方法（子类覆盖优先）；kind 过滤由调用方做。
    cur: int = ci
    while cur >= 0:
        layout: PyClassLayout = imports_ctx.layouts[cur]
        for k in range(layout.method_start, layout.method_start + layout.method_count):
            if imports_ctx.methods[k].name == name:
                return k
        cur = pymodcls_base_ci(imports_ctx, cur)
    return -1


def pymodcls_ctor_row(imports_ctx: PyImportContext, ci: int) -> int:
    r: int = pymodcls_method_row(imports_ctx, ci, "__init__")
    if r < 0:
        return -1
    if imports_ctx.methods[r].kind != 0:
        return -2
    return r


def pymodcls_field_off(imports_ctx: PyImportContext, ci: int, name: str) -> int:
    # 字段偏移：基类字段在前；返回字节偏移（stage0 布局 = 8*(1+字段下标)）。
    cur: int = ci
    while cur >= 0:
        layout: PyClassLayout = imports_ctx.layouts[cur]
        for i, field in enumerate(layout.fields):
            if field.name == name:
                return 8 * (1 + layout.field_base + i)
        cur = pymodcls_base_ci(imports_ctx, cur)
    return -1


def pymodcls_field_ty(imports_ctx: PyImportContext, ci: int, name: str) -> str:
    cur: int = ci
    while cur >= 0:
        for field in imports_ctx.layouts[cur].fields:
            if field.name == name:
                return field.ty
        cur = pymodcls_base_ci(imports_ctx, cur)
    return ""


def pymodcls_cattr_decl(imports_ctx: PyImportContext, ci: int, name: str) -> int:
    for i, attr in enumerate(imports_ctx.layouts[ci].attributes):
        if attr.name == name:
            return i
    return -1


def pymodcls_cattr_owner(imports_ctx: PyImportContext, ci: int, name: str) -> int:
    cur: int = ci
    while cur >= 0:
        if pymodcls_cattr_decl(imports_ctx, cur, name) >= 0:
            return cur
        if imports_ctx.layouts[cur].parent < 0:
            return -1
        cur = pymodcls_base_ci(imports_ctx, cur)
    return -1


def pymodcls_cattr_ty(imports_ctx: PyImportContext, ci: int, name: str) -> str:
    oc: int = pymodcls_cattr_owner(imports_ctx, ci, name)
    if oc < 0:
        return ""
    return imports_ctx.layouts[oc].attributes[pymodcls_cattr_decl(imports_ctx, oc, name)].ty


def pymodcls_cattr_global(m: IrMod, ci: int, name: str) -> int:
    oc: int = pymodcls_cattr_owner(m.imports, ci, name)
    if oc < 0:
        unsup("module class " + m.imports.layouts[ci].name + " has no class attribute " + name)
    return pymod_extern_global(m, m.imports.layouts[oc].mod, "__pa_cattr_" + m.imports.layouts[oc].name + "_" + name,
                               m.imports.layouts[oc].attributes[pymodcls_cattr_decl(m.imports, oc, name)].ty)


def pymodcls_cattr_load(m: IrMod, f: IrFn, ci: int, name: str) -> int:
    ty: str = pymodcls_cattr_ty(m.imports, ci, name)
    gi: int = pymodcls_cattr_global(m, ci, name)
    return e_load_global(m, f, gi, ty)


def pymodcls_method_ret(imports_ctx: PyImportContext, ci: int, name: str) -> str:
    r: int = pymodcls_method_row(imports_ctx, ci, name)
    if r >= 0:
        return imports_ctx.methods[r].signature.ret
    # 方法静态表缺失：__getattribute__/__getattr__ 返回可调用值（动态方法）。
    dt: str = ""
    if pymodcls_hook_row(imports_ctx, ci, "__getattribute__") >= 0:
        dt = pymodcls_hook_ret(imports_ctx, ci, "__getattribute__")
    elif pymodcls_hook_row(imports_ctx, ci, "__getattr__") >= 0:
        dt = pymodcls_hook_ret(imports_ctx, ci, "__getattr__")
    elif imports_ctx.layouts[ci].dynamic == 1:
        return "unknown"
    if dt != "":
        return pymodcls_func_ret_ty(dt)
    return ""


def pymodcls_func_ret_ty(ft: str) -> str:
    if ft[0:5] == "func(":
        p: int = ft.find("-> ")
        if p >= 0:
            return ft[p + 3:len(ft)]
        return "unknown"
    return "unknown"


def pymodcls_exc_lookup(imports_ctx: PyImportContext, mod: str, member: str) -> int:
    ci: int = pymodcls_of_attr(imports_ctx, mod, member)
    if ci < 0:
        return -1
    if imports_ctx.layouts[ci].is_exc != 1 or imports_ctx.layouts[ci].rich == 1 or imports_ctx.layouts[ci].unsupported == 1:
        return -1
    return ci


def pymodcls_exc_name_of_binding(imports_ctx: PyImportContext, nm: str) -> str:
    # Match the defining module, not the local import alias.
    r: PySymbolBinding = pymod_from_row(imports_ctx, nm)
    if r.kind != 3:
        return ""
    ci: int = pymodcls_of_attr(imports_ctx, r.mod, r.member)
    if ci < 0:
        return ""
    if imports_ctx.layouts[ci].is_exc != 1 or imports_ctx.layouts[ci].unsupported == 1:
        return ""
    return imports_ctx.layouts[ci].key


# ── 降级：实参绑定（stage0 bind_args 同口径）──────────────────────
def pymodcls_bind_args(m: IrMod, f: IrFn, env: Env, n: Node,
                       signature: PyFunctionSignature, diag: str) -> list[int]:
    params: list[str] = signature.params
    defs: list[str] = signature.defaults
    pnames: list[str] = signature.names
    # 变长模块类方法（*args/**kwargs）走标准 meth_bind_args（stage0
    # bind_args 同口径：位置/仅关键字在前，*args 打包表、**kwargs 字典在后）。
    # 无变长的旧路径保持原样（IR 逐字节不变）。
    has_va: int = 0
    has_kw: int = 0
    npos_fixed: int = 0
    seen_star: bool = False
    i0: int = 0
    while i0 < len(params):
        p0: str = params[i0]
        # 注意：单独的 "*" 是**仅关键字分隔标记**（不是 *args）。
        if p0 == "*":
            seen_star = True
            i0 += 1
            continue
        if p0.startswith("*") and p0[1:2] != "*":
            has_va = 1
            seen_star = True
        elif p0.startswith("**"):
            has_kw = 1
            seen_star = True
        elif not seen_star:
            npos_fixed += 1
        i0 += 1
    if has_va == 1 or has_kw == 1:
        return pymodcls_bind_args_var(m, f, env, n, signature,
                                       diag, has_va, has_kw, npos_fixed)
    args: list[Node] = maybe_grp(n, "args:")
    kw_name: list[str] = []
    kw_node: list[Node] = []
    i: int = 0
    while i < len(n.groups):
        lab: str = n.groups[i].label
        if lab.startswith("keyword ") and lab != "args:":
            kw_name.append(lab[8:len(lab) - 1])
            kw_node.append(n.groups[i].kids[0])
        i += 1
    npos: int = 0
    while npos < len(params):
        if params[npos] == "*":
            break
        npos += 1
    if len(args) > npos:
        unsup(diag + ": positional argument count mismatch")
    vals: list[int] = []
    hasv: list[int] = []
    i = 0
    while i < len(params):
        vals.append(-1)
        hasv.append(0)
        i += 1
    # Pass A1：位置实参按书写顺序求值（coerce 到形参类型）。
    pos: int = 0
    while pos < len(args):
        pty: str = params[pos]
        exp_pd: str = m.expect
        m.expect = pty
        aty: str = expr_type(m, env, args[pos])
        av: int = gen_expr(m, f, env, args[pos])
        m.expect = exp_pd
        # 535：unknown 形参也必须 coerce（float 实参要 pa_any_from_f64
        # 装箱，否则 double 位模式会当整数传进 unknown 域）；非 float 直通。
        if aty != pty:
            av = bind_value_arg(m, f, env, args[pos], av, aty, pty, pnames[pos] in signature.dynamic_lists)
        vals[pos] = av
        hasv[pos] = 1
        pos += 1
    # Pass A2：关键字实参按书写顺序求值。
    j: int = 0
    while j < len(kw_name):
        pi: int = -1
        for k2, item in enumerate(params):
            if item != "*":
                if k2 < len(pnames) and pnames[k2] == kw_name[j]:
                    pi = k2
        if pi < 0:
            unsup(diag + ": unknown keyword argument " + kw_name[j])
        if hasv[pi] == 1:
            unsup(diag + ": duplicate argument " + kw_name[j])
        pty2: str = params[pi]
        exp_pd2: str = m.expect
        m.expect = pty2
        aty2: str = expr_type(m, env, kw_node[j])
        av2: int = gen_expr(m, f, env, kw_node[j])
        m.expect = exp_pd2
        if aty2 != pty2:
            av2 = bind_value_arg(m, f, env, kw_node[j], av2, aty2, pty2, kw_name[j] in signature.dynamic_lists)
        vals[pi] = av2
        hasv[pi] = 1
        j += 1
    # Pass B：缺省按形参序补 const（stage0 bind_args 第二遍）。
    argv: list[int] = []
    i = 0
    while i < len(params):
        pty3: str = params[i]
        if pty3 == "*":
            i += 1
            continue
        if hasv[i] == 0:
            if i < len(defs) and defs[i] != "":
                if defs[i] == "x":
                    unsup(diag + ": default value not literalizable")
                vals[i] = pymod_default_emit(m, f, pty3, defs[i])
            else:
                unsup(diag + ": argument count mismatch (missing " + pnames[i] + ")")
        argv.append(vals[i])
        i += 1
    return argv


def pymodcls_bind_args_var(m: IrMod, f: IrFn, env: Env, n: Node,
                           signature: PyFunctionSignature,
                           diag: str, has_va: int, has_kw: int,
                           npos_fixed: int) -> list[int]:
    params: list[str] = signature.params
    defs: list[str] = signature.defaults
    pnames: list[str] = signature.names
    # 变长模块类方法的实参绑定（stage0 bind_args 同口径）：
    #   * 位置/仅关键字形参按源码序绑定（缺省按形参序补 const）；
    #   * 多余的位置实参打包进 *args 的 list[T]（未收到实参也要传空表）；
    #   * 未知关键字实参进 **kwargs 的 dict[str,T]（未收到也要传空字典）；
    #   * 出参数序 = **源码序**（pos -> *args -> kwonly -> **kwargs）：模块类
    #     方法体由本编译器按源码序编译（lower_decl.abi_param_names），调用点
    #     必须与之一致；stage0 的 pos->kwonly->*args->kwargs 只用于 canonical。
    args: list[Node] = maybe_grp(n, "args:")
    kw_name: list[str] = []
    kw_node: list[Node] = []
    i: int = 0
    while i < len(n.groups):
        lab: str = n.groups[i].label
        if lab.startswith("keyword ") and lab != "args:" and lab != "keyword **:":
            kw_name.append(lab[8:len(lab) - 1])
            kw_node.append(n.groups[i].kids[0])
        i += 1
    # 形参表分段：位置/仅关键字（源码序）、*args、**kwargs。
    pos_params: list[str] = []
    pos_defs: list[str] = []
    pos_names: list[str] = []
    vty: str = "unknown"
    kty: str = "unknown"
    i = 0
    while i < len(params):
        p: str = params[i]
        if p == "*":
            i += 1
            continue
        if p.startswith("*") and p[1:2] == "*":
            kty = p[2:]
            if kty == "":
                kty = "unknown"
        elif p.startswith("*"):
            vty = p[1:]
            if vty == "":
                vty = "unknown"
        else:
            pos_params.append(p)
            if i < len(defs):
                pos_defs.append(defs[i])
            else:
                pos_defs.append("")
            if i < len(pnames):
                pos_names.append(pnames[i])
            else:
                pos_names.append("")
        i += 1
    npos: int = npos_fixed
    vals: list[int] = []
    hasv: list[int] = []
    i = 0
    while i < len(pos_params):
        vals.append(-1)
        hasv.append(0)
        i += 1
    # 位置实参：先填满固定位置形参，其余进 *args 打包表。
    pos: int = 0
    vlist: int = -1
    lty: str = "list[" + vty + "]"
    while pos < len(args):
        a: Node = args[pos]
        if pos < npos:
            pty: str = pos_params[pos]
            exp_d: str = m.expect
            m.expect = pty
            aty: str = expr_type(m, env, a)
            av: int = gen_expr(m, f, env, a)
            m.expect = exp_d
            if aty != pty:
                av = bind_value_arg(m, f, env, a, av, aty, pty, pos_names[pos] in signature.dynamic_lists)
            vals[pos] = av
            hasv[pos] = 1
            pos += 1
            continue
        if has_va == 1:
            exp_v: str = m.expect
            m.expect = vty
            aty_v: str = expr_type(m, env, a)
            av_v: int = gen_expr(m, f, env, a)
            m.expect = exp_v
            vlist = pymod_va_arg(m, f, vlist, av_v, aty_v, vty)
            pos += 1
            continue
        unsup(diag + ": too many positional arguments")
    # 关键字实参：按名字绑到形参；未绑定的进 **kwargs。
    kwd: int = -1
    kdty: str = "dict[str, " + kty + "]"
    j: int = 0
    while j < len(kw_name):
        pi: int = -1
        for k2 in range(len(pos_params)):
            if k2 < len(pos_names) and pos_names[k2] == kw_name[j]:
                pi = k2
                break
        if pi >= 0:
            if hasv[pi] == 1:
                unsup(diag + ": duplicate argument " + kw_name[j])
            pty2: str = pos_params[pi]
            exp_d2: str = m.expect
            m.expect = pty2
            aty2: str = expr_type(m, env, kw_node[j])
            av2: int = gen_expr(m, f, env, kw_node[j])
            m.expect = exp_d2
            if aty2 != pty2:
                av2 = bind_value_arg(m, f, env, kw_node[j], av2, aty2, pty2, kw_name[j] in signature.dynamic_lists)
            vals[pi] = av2
            hasv[pi] = 1
            j += 1
            continue
        if has_kw == 1:
            if kwd < 0:
                kwd = pymod_kw_empty(m, f, kdty, kty)
            kty_a: str = expr_type(m, env, kw_node[j])
            kv: int = gen_expr(m, f, env, kw_node[j])
            kv = coerce(m, f, kv, kty_a, kty)
            kstr: int = e_const_str(m, f, intern_str(m, kw_name[j]))
            e_call_rt_void(m, f, "pa_dict_set", [kwd, kstr, kv])
            j += 1
            continue
        unsup(diag + ": unknown keyword argument " + kw_name[j])
    # 缺省按形参序补 const（stage0 bind_args 第二遍），再按源码序输出：
    # pos -> *args -> kwonly -> **kwargs。
    argv: list[int] = []
    i = 0
    while i < npos:
        if hasv[i] == 0:
            if i < len(pos_defs) and pos_defs[i] != "":
                if pos_defs[i] == "x":
                    unsup(diag + ": default value not literalizable")
                vals[i] = pymod_default_emit(m, f, pos_params[i], pos_defs[i])
            else:
                unsup(diag + ": argument count mismatch (missing " + pos_names[i] + ")")
        argv.append(vals[i])
        i += 1
    if has_va == 1:
        if vlist < 0:
            vlist = pymod_va_empty(m, f, vty)
        argv.append(vlist)
    while i < len(pos_params):
        if hasv[i] == 0:
            if i < len(pos_defs) and pos_defs[i] != "":
                if pos_defs[i] == "x":
                    unsup(diag + ": default value not literalizable")
                vals[i] = pymod_default_emit(m, f, pos_params[i], pos_defs[i])
            else:
                unsup(diag + ": argument count mismatch (missing " + pos_names[i] + ")")
        argv.append(vals[i])
        i += 1
    if has_kw == 1:
        if kwd < 0:
            kwd = pymod_kw_empty(m, f, kdty, kty)
        argv.append(kwd)
    return argv


def pymod_kw_empty(m: IrMod, f: IrFn, kdty: str, kty: str) -> int:
    # **kwargs 打包字典（无实参也要传空字典；stage0 bind_args 的 kwargs 口径）。
    d1: int = e_const_int(m, f, 1)
    d2: int = e_const_int(m, f, 1)
    d3: int = e_const_int(m, f, own_kind_of(m.imports, kty))
    dm1: int = e_const_int(m, f, -1)
    dm2: int = e_const_int(m, f, -1)
    d: int = e_call_rt(m, f, "pa_dict_new", kdty, [d1, d2, d3, dm1, dm2])
    rc_temp_push(m, f, d)
    return d


def rc_method_result(m: IrMod, f: IrFn, v: int, ret: str) -> None:
    # stage0 def_heap：用户调用返回的确定堆值进临时栈并登记 fresh；unknown 走
    # 保守 RcTempUnknown（不进 fresh）。
    if ret == "unknown":
        rc_temp_push_unknown(m, f, v)
        return
    if is_heap(m.imports, ret):
        rc_temp_push(m, f, v)


# ── 降级：构造 / 方法 / 属性 ───────────────────────────────────────
def pymodcls_ctor_ty(imports_ctx: PyImportContext, ci: int) -> str:
    row: int = pymodcls_ctor_row(imports_ctx, ci)
    if row < 0:
        if row == -2:
            unsup("module class " + imports_ctx.layouts[ci].name + ": __init__ kind not modeled")
        return pymod_ftype([], [], IR_NONE)
    return pymod_ftype(imports_ctx.methods[row].signature.params, imports_ctx.methods[row].signature.defaults, IR_NONE)


def pymodcls_enum_of_class_ty(imports_ctx: PyImportContext, ty: str) -> int:
    # 静态类型文本 type[C] → 模块枚举类下标；-1 = 不是模块枚举类对象。
    if not ty.startswith("type[") or len(ty) < 7 or ty[len(ty) - 1] != "]":
        return -1
    cn: str = ty[5:len(ty) - 1]
    ci: int = pymodcls_by_ty(imports_ctx, cn)
    if ci < 0 or imports_ctx.layouts[ci].is_enum != 1:
        return -1
    return ci


def pymodcls_enum_member_load(m: IrMod, f: IrFn, ci: int, midx: int) -> int:
    return pymodcls_cattr_load(m, f, ci, m.imports.layouts[ci].members[midx].name)


def pymodcls_enum_member_list(m: IrMod, f: IrFn, ci: int) -> int:
    lty: str = "list[" + m.imports.layouts[ci].ty + "]"
    l: int = e_call_rt(m, f, "pa_list_new", lty,
                      [e_const_int(m, f, len(m.imports.layouts[ci].members)),
                       e_const_int(m, f, 1)])
    rc_temp_push_borrowed(m, f, l)
    i: int = 0
    while i < len(m.imports.layouts[ci].members):
        mobj: int = pymodcls_enum_member_load(m, f, ci, i)
        rc_inc(m, f, mobj)
        e_call_rt_void(m, f, "pa_list_append",
                       [l, mobj, e_const_int(m, f, 1)])
        i += 1
    return l


def pymodcls_gen_for_enum(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node,
                          ci: int) -> None:
    m.cur_line = n.line
    xs: int = pymodcls_enum_member_list(m, f, ci)
    lty: str = "list[" + m.imports.layouts[ci].ty + "]"
    gen_for_seq_iter(m, f, env, n, tg, xs, lty, 0, m.imports.layouts[ci].ty)


def pymodcls_enum_by_value(m: IrMod, f: IrFn, ci: int, arg: int) -> int:
    # 跨模块枚举按值反查：逐成员读定义模块 __pa_cattr_<C>_<M> 全局并比较
    # value 字段（本地枚举 lower_enum_by_value 的同口径）。
    end: int = fn_new_block(f, "enum.end")
    tmp: int = fn_slot_new(f, m.imports.layouts[ci].ty)
    i: int = 0
    while i < len(m.imports.layouts[ci].members):
        mobj: int = pymodcls_enum_member_load(m, f, ci, i)
        mv: int = e_field_get(m, f, mobj, 8 * (1 + 0), IR_INT)
        eq: int = e_cmp(m, f, "eq", arg, mv)
        hit: int = fn_new_block(f, "enum.hit")
        nxt: int = fn_new_block(f, "enum.next")
        e_branch(m, f, eq, hit, nxt)
        fn_switch(f, hit)
        store_tmp_slot(m, f, tmp, mobj, m.imports.layouts[ci].ty)
        e_jump(m, f, end)
        fn_switch(f, nxt)
        i += 1
    e_call_rt_void(m, f, "pa_raise",
                   [e_const_str(m, f, intern_str(m, "ValueError")),
                    e_const_str(m, f, intern_str(m, "enum value is not a valid member"))])
    e_end_unreachable(m, f)
    fn_switch(f, end)
    return e_load_slot(m, f, tmp, m.imports.layouts[ci].ty)


def pymodcls_enum_construct(m: IrMod, f: IrFn, env: Env, n: Node, ci: int) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1 or len(maybe_grp(n, "keywords:")) > 0:
        unsup("enum '" + m.imports.layouts[ci].name + "' takes exactly one value argument")
    aty: str = expr_type(m, env, args[0])
    if aty != "unknown" and aty != IR_INT and aty != IR_BOOL:
        unsup("enum '" + m.imports.layouts[ci].name + "' expects an int value, got '" + aty + "'")
    av: int = gen_expr(m, f, env, args[0])
    av = coerce(m, f, av, aty, IR_INT)
    return pymodcls_enum_by_value(m, f, ci, av)


def pymodcls_construct(m: IrMod, f: IrFn, env: Env, n: Node, mod: str, member: str) -> int:
    ci: int = pymodcls_of_attr(m.imports, mod, member)
    if ci < 0:
        unsup("import " + mod + " member " + member + " (模块成员表未建模)")
    if m.imports.layouts[ci].is_enum == 1:
        return pymodcls_enum_construct(m, f, env, n, ci)
    if m.imports.layouts[ci].unsupported == 1:
        unsup("module class " + mod + "." + member + " (类形态未建模)")
    if m.imports.layouts[ci].is_exc == 1 and m.imports.layouts[ci].rich == 0:
        unsup("module exception class " + mod + "." + member +
              " as value (异常值构造未建模)")
    fty: str = pymodcls_ctor_ty(m.imports, ci)
    sym: str = pymodcls_symbol(m.imports.layouts[ci].mod, m.imports.layouts[ci].name)
    gi: int = gadd(m, sym, fty)
    callee: int = e_load_global(m, f, gi, fty)
    row: int = pymodcls_ctor_row(m.imports, ci)
    if row >= 0:
        signature: PyFunctionSignature = m.imports.methods[row].signature
    else:
        signature = PyFunctionSignature(sym, [], [], [], IR_NONE)
    diag: str = "module class " + mod + "." + member
    argv: list[int] = pymodcls_bind_args(m, f, env, n, signature, diag)
    v: int = pymod_call_value(m, f, callee, argv, m.imports.layouts[ci].ty)
    rc_temp_push(m, f, v)
    return v
