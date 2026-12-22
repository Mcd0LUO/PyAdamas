# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 模块类成员分派与类型判断。
# 顺序契约：lower_pymodcls.py → lower_pymod_methods.py（由 tools/selfhost_manifest.py 拼接）。
# ── R43-SPLIT-HEADER 结束 ──


def pymodcls_expr_class(imports_ctx: PyImportContext, n: Node) -> int:
    # 表达式是否是「类接收者」并返回模块类索引：mod.Cls / from-import 名。
    if is_name_expr(n):
        r: PySymbolBinding = pymod_from_row(imports_ctx, head_args(n.head))
        if r.kind == 3:
            return pymodcls_of_attr(imports_ctx, r.mod, r.member)
        return -1
    if is_attribute_expr(n):
        if is_name_expr(n.kids[0]):
            mod0: str = pymod_node_module(imports_ctx, n.kids[0])
            if mod0 != "":
                mem0: str = n.head[11:len(n.head) - 1]
                return pymodcls_of_attr(imports_ctx, mod0, mem0)
    return -1


def pymodcls_dyn_method_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                             ci: int, attr: str) -> int:
    # 静态方法表缺失时按属性协议取可调用值再调用：
    # __getattribute__ → __getattr__（动态 dict）返回的绑定方法值。
    callee: int = -1
    if pymodcls_hook_row(m.imports, ci, "__getattribute__") >= 0:
        callee = pymodcls_hook_get(m, f, env, fn0, ci, "__getattribute__")
    elif pymodcls_hook_row(m.imports, ci, "__getattr__") >= 0:
        callee = pymodcls_hook_get(m, f, env, fn0, ci, "__getattr__")
    elif m.imports.layouts[ci].dynamic == 1:
        callee = pymodcls_dyn_get(m, f, env, fn0, attr)
    else:
        unsup("module class " + m.imports.layouts[ci].name + " has no method " + attr)
    kw: list[Node] = maybe_grp(n, "keywords:")
    if len(kw) > 0:
        unsup("dynamic module method call keywords not modeled")
    args: list[Node] = maybe_grp(n, "args:")
    argv: list[int] = []
    i: int = 0
    while i < len(args):
        argv.append(gen_expr(m, f, env, args[i]))
        i += 1
    rty: str = pymodcls_method_ret(m.imports, ci, attr)
    res: int = pymod_call_value(m, f, callee, argv, rty)
    if is_heap(m.imports, rty) == True:
        rc_temp_push(m, f, res)
    return res


def pymodcls_method_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node,
                        ci: int, attr: str) -> int:
    row: int = pymodcls_method_row(m.imports, ci, attr)
    if row < 0:
        if pymodcls_hook_row(m.imports, ci, "__getattribute__") >= 0 or \
                pymodcls_hook_row(m.imports, ci, "__getattr__") >= 0 or m.imports.layouts[ci].dynamic == 1:
            return pymodcls_dyn_method_call(m, f, env, n, fn0, ci, attr)
        unsup("module class " + m.imports.layouts[ci].name + " has no method " + attr)
    kind: int = m.imports.methods[row].kind
    if kind == 1 or kind == 2:
        return pymodcls_static_call(m, f, env, n, fn0, ci, attr)
    if kind != 0:
        unsup("module class " + m.imports.layouts[ci].name + "." + attr + " is not a method")
    ret: str = m.imports.methods[row].signature.ret
    if ret == "":
        unsup("module class " + m.imports.layouts[ci].name + "." + attr +
              " return type not annotated (inference not modeled)")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    diag: str = "module class " + m.imports.layouts[ci].name + "." + attr
    more: list[int] = pymodcls_bind_args(m, f, env, n, m.imports.methods[row].signature, diag)
    argv: list[int] = [recv]
    i: int = 0
    while i < len(more):
        argv.append(more[i])
        i += 1
    res: int = e_vcall(m, f, m.imports.methods[row].slot, ret, argv)
    rc_method_result(m, f, res, ret)
    return res


def pymodcls_instance_call(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, ci: int) -> int:
    # 模块类实例当函数调用：r() → vcall __call__（stage0 对 TyKind::Class 的
    # 调用走方法槽；ret 由的返回类型推断给出，未建模则 fail-closed）。
    row: int = pymodcls_method_row(m.imports, ci, "__call__")
    if row < 0:
        unsup("module class " + m.imports.layouts[ci].name + " has no __call__")
    if m.imports.methods[row].kind != 0:
        unsup("module class " + m.imports.layouts[ci].name + ".__call__ kind not modeled")
    ret: str = m.imports.methods[row].signature.ret
    if ret == "":
        unsup("module class " + m.imports.layouts[ci].name + ".__call__ return type not annotated")
    recv: int = gen_expr(m, f, env, fn0)
    diag: str = "module class " + m.imports.layouts[ci].name + ".__call__"
    more: list[int] = pymodcls_bind_args(m, f, env, n, m.imports.methods[row].signature, diag)
    argv: list[int] = [recv]
    i: int = 0
    while i < len(more):
        argv.append(more[i])
        i += 1
    res: int = e_vcall(m, f, m.imports.methods[row].slot, ret, argv)
    rc_method_result(m, f, res, ret)
    return res


def pymodcls_prop_get(m: IrMod, f: IrFn, env: Env, n: Node, ci: int, attr: str) -> int:
    row: int = pymodcls_method_row(m.imports, ci, attr)
    if row < 0:
        unsup("module class " + m.imports.layouts[ci].name + " has no attribute " + attr)
    if m.imports.methods[row].kind != 3:
        unsup("module class " + m.imports.layouts[ci].name + "." + attr +
              " is not a readable property")
    ret: str = m.imports.methods[row].signature.ret
    if ret == "":
        unsup("module class property " + m.imports.layouts[ci].name + "." + attr +
              " return type not annotated (inference not modeled)")
    recv: int = gen_expr(m, f, env, n.kids[0])
    res: int = e_vcall(m, f, m.imports.methods[row].slot, ret, [recv])
    rc_method_result(m, f, res, ret)
    return res


def pymodcls_field_get(m: IrMod, f: IrFn, env: Env, n: Node, ci: int, attr: str) -> int:
    fty: str = pymodcls_field_ty(m.imports, ci, attr)
    if fty == "":
        unsup("module class " + m.imports.layouts[ci].name + " has no field " + attr)
    off: int = pymodcls_field_off(m.imports, ci, attr)
    if off < 0:
        unsup("module class " + m.imports.layouts[ci].name + " field " + attr + " layout not modeled")
    base: int = gen_expr(m, f, env, n.kids[0])
    return e_field_get(m, f, base, off, fty)


def pymodcls_field_set(m: IrMod, f: IrFn, env: Env, tg: Node, v: int, vty: str,
                       ci: int, attr: str) -> None:
    fty: str = pymodcls_field_ty(m.imports, ci, attr)
    if fty == "":
        unsup("module class " + m.imports.layouts[ci].name + " has no field " + attr)
    off: int = pymodcls_field_off(m.imports, ci, attr)
    if off < 0:
        unsup("module class " + m.imports.layouts[ci].name + " field " + attr + " layout not modeled")
    base: int = gen_expr(m, f, env, tg.kids[0])
    v2: int = coerce(m, f, v, vty, fty)
    store_field(m, f, fty, base, off, v2, fty)


def pymodcls_dyn_get(m: IrMod, f: IrFn, env: Env, n: Node, attr: str) -> int:
    # 动态属性类实例读运行期 dict（stage0 expr_assign.cpp：静态字段查不到且
    # 类 needs_dict 时落 AttrGet）。借用返回、静态类型 unknown，不登记临时栈。
    base: int = gen_expr(m, f, env, n.kids[0])
    return e_call_rt(m, f, "pa_attr_get", "unknown",
                     [base, reflect_name_const(m, f, attr), e_const_int(m, f, 0)])


def pymodcls_dyn_set(m: IrMod, f: IrFn, env: Env, tg: Node, v: int, vty: str,
                     attr: str) -> None:
    # 动态属性类实例写运行期 dict（stage0 expr_assign_target.cpp 的 AttrSet）：
    # float 先装箱进 unknown，dict 自己 retain 新值。
    base: int = gen_expr(m, f, env, tg.kids[0])
    bv: int = coerce(m, f, v, vty, "unknown")
    e_call_rt_void(m, f, "pa_attr_set",
                   [base, reflect_name_const(m, f, attr), bv])


def pymodcls_hook_row(imports_ctx: PyImportContext, ci: int, name: str) -> int:
    row: int = pymodcls_method_row(imports_ctx, ci, name)
    if row >= 0 and imports_ctx.methods[row].kind == 0:
        return row
    return -1


def pymodcls_hook_ret(imports_ctx: PyImportContext, ci: int, name: str) -> str:
    row: int = pymodcls_hook_row(imports_ctx, ci, name)
    if row < 0:
        return ""
    r: str = imports_ctx.methods[row].signature.ret
    if r == "":
        return "unknown"
    return r


def pymodcls_attr_ty(imports_ctx: PyImportContext, ci: int, attr: str) -> str:
    # 属性/字段的静态类型（expr_type 用）：__getattribute__ 拦截一切读；
    # 其它按 property → 字段 → 类属性 → __getattr__/动态表。
    if pymodcls_hook_row(imports_ctx, ci, "__getattribute__") >= 0:
        return pymodcls_hook_ret(imports_ctx, ci, "__getattribute__")
    row: int = pymodcls_method_row(imports_ctx, ci, attr)
    if row >= 0 and imports_ctx.methods[row].kind == 3:
        if imports_ctx.methods[row].signature.ret == "":
            unsup("module class property " + imports_ctx.layouts[ci].name + "." + attr +
                  " return type not annotated (inference not modeled)")
        return imports_ctx.methods[row].signature.ret
    ft: str = pymodcls_field_ty(imports_ctx, ci, attr)
    if ft != "":
        return ft
    ca: str = pymodcls_cattr_ty(imports_ctx, ci, attr)
    if ca != "":
        return ca
    if pymodcls_hook_row(imports_ctx, ci, "__getattr__") >= 0:
        return pymodcls_hook_ret(imports_ctx, ci, "__getattr__")
    if imports_ctx.layouts[ci].dynamic == 1:
        # 动态属性类：静态表查不到的名字在运行期 dict 里，静态类型 unknown。
        return "unknown"
    unsup("module class " + imports_ctx.layouts[ci].name + " has no attribute " + attr)
    return ""


def pymodcls_hook_get(m: IrMod, f: IrFn, env: Env, n: Node, ci: int,
                      dunder: str) -> int:
    # 模块类实例的 __getattribute__/__getattr__ 读派发（读 n.kids[0] 接收者）。
    row: int = pymodcls_hook_row(m.imports, ci, dunder)
    if row < 0:
        unsup("module class " + m.imports.layouts[ci].name + " has no " + dunder)
    attr: str = n.head[11:len(n.head) - 1]
    ret: str = pymodcls_hook_ret(m.imports, ci, dunder)
    if dunder == "__getattr__" and m.imports.layouts[ci].dynamic == 1:
        objd: int = gen_expr(m, f, env, n.kids[0])
        nmd: int = reflect_name_const(m, f, attr)
        slotd: int = e_const_int(m, f, m.imports.methods[row].slot)
        if ret == IR_FLOAT:
            vd: int = e_call_rt(m, f, "pa_dyn_attr_get_f", IR_FLOAT,
                                [objd, nmd, slotd])
            return vd
        vd2: int = e_call_rt(m, f, "pa_dyn_attr_get", ret, [objd, nmd, slotd])
        if ret == "unknown":
            rc_temp_push_unknown(m, f, vd2)
        return vd2
    obj: int = gen_expr(m, f, env, n.kids[0])
    nm: int = reflect_name_const(m, f, attr)
    v: int = e_vcall(m, f, m.imports.methods[row].slot, ret, [obj, nm])
    rc_method_result(m, f, v, ret)
    return v


def pymodcls_dunder_str_v(m: IrMod, f: IrFn, recv: int, ty: str,
                          dunder: str) -> int:
    # stage0 convert_to(Class→Str)/print_value(Class)：vcall __str__/__repr__
    # （槽来自模块方法表），返回新堆串 → rc_temp（fresh 口径，写槽 take）。
    # covunk：接收已求值的 recv（print 参数先求值再按类型分派）。
    ci: int = pymodcls_by_ty(m.imports, ty)
    row: int = pymodcls_method_row(m.imports, ci, dunder)
    if row < 0:
        unsup("module class " + ty + " has no " + dunder)
    if m.imports.methods[row].kind != 0:
        unsup("module class " + ty + "." + dunder + " kind not modeled")
    if m.imports.methods[row].signature.ret != IR_STR:
        unsup("module class " + ty + "." + dunder + " return type not str")
    res: int = e_vcall(m, f, m.imports.methods[row].slot, IR_STR, [recv])
    rc_temp_push(m, f, res)
    return res


def pymodcls_dunder_str(m: IrMod, f: IrFn, env: Env, arg: Node, ty: str,
                        dunder: str) -> int:
    recv: int = gen_expr(m, f, env, arg)
    return pymodcls_dunder_str_v(m, f, recv, ty, dunder)


def pymodcls_one_dunder(m: IrMod, f: IrFn, recv: int, ty: str,
                        dunder: str) -> int:
    # 模块类的单个 dunder（__str__ / __repr__）：已求值的接收者 + vcall 槽；
    # 返回新堆串（rc_temp 口径）。-1 = 该类没有这个 dunder（调用方回退）。
    ci: int = pymodcls_by_ty(m.imports, ty)
    if ci < 0:
        return -1
    row: int = pymodcls_method_row(m.imports, ci, dunder)
    if row < 0 or m.imports.methods[row].kind != 0 or m.imports.methods[row].signature.ret != IR_STR:
        return -1
    res: int = e_vcall(m, f, m.imports.methods[row].slot, IR_STR, [recv])
    rc_temp_push(m, f, res)
    return res


def pymodcls_exc_of_node(m: IrMod, e: Node) -> str:
    # Only the legacy serializer uses unqualified module exceptions.
    if not is_attribute_expr(e):
        return ""
    mod: str = pymod_node_module(m.imports, e.kids[0])
    if mod == "":
        return ""
    member: str = e.head[11:len(e.head) - 1]
    # Attribute syntax uses the same identity as from-import.
    ci: int = pymodcls_of_attr(m.imports, mod, member)
    if ci < 0:
        return ""
    if m.imports.layouts[ci].is_exc != 1 or m.imports.layouts[ci].unsupported == 1:
        return ""
    if not m.policy.scoped_imports:
        return m.imports.layouts[ci].name
    return m.imports.layouts[ci].key


# ── issubclass：模块类在 typecheck 期按继承链常量折叠（无运行期调用）──
def pymodcls_ref_key(imports_ctx: PyImportContext, n: Node) -> str:
    # 类引用节点 → 模块类键 "mod.Cls"；非模块类引用返回 ""。
    if is_attribute_expr(n):
        modr: str = pymod_node_module(imports_ctx, n.kids[0])
        if modr == "":
            return ""
        memr: str = n.head[11:len(n.head) - 1]
        if pymodcls_of_attr(imports_ctx, modr, memr) >= 0:
            return pymodcls_key(modr, memr)
        return ""
    if is_name_expr(n):
        nmr: str = head_args(n.head)
        fr: PySymbolBinding = pymod_from_row(imports_ctx, nmr)
        if fr.kind == 3:
            return pymodcls_key(fr.mod, fr.member)
    return ""


def pymodcls_issubclass(imports_ctx: PyImportContext, k1: str, k2: str) -> int:
    # 沿单继承链（parent）上溯；同键即 True。
    cur: str = k1
    while 1:
        if cur == k2:
            return 1
        ci: int = pymodcls_find(imports_ctx, cur)
        if ci < 0:
            unsup("issubclass 类未建模: " + cur)
        bi: int = pymodcls_base_ci(imports_ctx, ci)
        if bi < 0:
            return 0
        if imports_ctx.layouts[ci].unsupported == 1:
            unsup("issubclass 基类形态未建模: cur")
        cur = imports_ctx.layouts[bi].key
    return 0


def gen_issubclass(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 typecheck 对两个类对象的 issubclass 常量折叠成 const bool；
    # 只建模纯 Python 模块类（用户类继承本子集未建模）。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 2:
        unsup("issubclass argument count")
    left_type: str = type_name_of_expr(m, env, args[0])
    right_type: str = type_name_of_expr(m, env, args[1])
    if args[1].head == "Name(object)":
        right_type = "object"
    if left_type != "" and right_type != "":
        gen_expr(m, f, env, args[0])
        if args[1].head != "Name(object)":
            gen_expr(m, f, env, args[1])
        if left_type == right_type or right_type == "object" or (left_type == "bool" and right_type == "int"):
            return e_const_bool(m, f, 1)
        return e_const_bool(m, f, 0)
    k1: str = pymodcls_ref_key(m.imports, args[0])
    k2: str = pymodcls_ref_key(m.imports, args[1])
    # B06：用户类对象目标（静态 class / 类对象值）按 MRO 常量折叠。
    u1: str = class_ref_name(m, env, args[0])
    u2: str = class_ref_name(m, env, args[1])
    if u1 != "" and u2 != "":
        if u1 == u2:
            return e_const_bool(m, f, 1)
        c1i: int = cls_find(m.imports, u1)
        c2i: int = cls_find(m.imports, u2)
        if c1i >= 0 and c2i >= 0:
            return e_const_bool(m, f, mi_mro_has(m.imports.registry.items[c1i].mro, c2i))
    # 两边都是异常类值（内建异常名 / 自定义异常类 / 持有类值的变量）→
    # 运行期按名字判父子（stage0 builtin_reflect.cpp 的 ExcSubclass 分支；
    # 名字面含 __main__.MyErr 这类限定名，运行期取末段走 pa_exc_register 链）。
    t1x: str = class_val_ty(m, env, args[0])
    t2x: str = class_val_ty(m, env, args[1])
    if t1x.startswith("type[") and t2x.startswith("type["):
        n1x: str = t1x[5:len(t1x) - 1]
        n2x: str = t2x[5:len(t2x) - 1]
        e1x: bool = False
        if is_exc_name(n1x):
            e1x = True
        elif cls_find(m.imports, n1x) >= 0 and m.imports.registry.items[cls_find(m.imports, n1x)].is_exc == 1:
            e1x = True
        e2x: bool = False
        if is_exc_name(n2x):
            e2x = True
        elif cls_find(m.imports, n2x) >= 0 and m.imports.registry.items[cls_find(m.imports, n2x)].is_exc == 1:
            e2x = True
        if e1x and e2x:
            a1x: int = gen_expr(m, f, env, args[0])
            a2x: int = gen_expr(m, f, env, args[1])
            return e_call_rt(m, f, "pa_exc_subclass", IR_BOOL, [a1x, a2x])
    if k1 == "" or k2 == "":
        unsup("issubclass 参数未建模（非模块类）")
    return e_const_bool(m, f, pymodcls_issubclass(m.imports, k1, k2))
