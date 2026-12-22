# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_enum.py ——新增段：enum/IntEnum 枚举语义（成员对象 + 按值反查 +
# len/迭代 + str/repr）。
# 顺序契约：lower_methodargs.py → lower_inherit.py → lower_enum.py → lower_expr.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# （enum）：复刻 stage0 的编译期类语义（cpp-final:src/typecheck/enum.cpp +
# cpp-final:src/lower/class_lower.cpp 的 enum 分支）：
#   * `class Color(Enum)`（Enum 来自 `from enum import Enum`）→ 类体赋值变成
#     **枚举成员**（不是普通类属性）；成员对象带 `name` / `value` 两个字段。
#   * `Color.RED` 读类属性（成员对象单例）；`Color(2)` 按值反查；
#     `len(Color)` = 成员个数；`for c in Color` / `list(Color)` = 成员表。
#   * 成员的 str = `ClassName.member`；repr = `<ClassName.member: value>`。
# 只支持 int 字面量成员值（stage0 enum.cpp：str 值枚举在降级层拒绝）。
# 不支持：别名（重复值）、auto()、混合类型成员值、自定义 __init__/__new__。


def enum_base_bind(body: list[Node], bind: str) -> bool:
    # `from enum import Enum [as <bind>]`：返回 1 并绑定到 <bind>。
    # 口径 = lower_inherit.abs_import_bind（同一判定，模块名 enum）。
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
    # 内建标量基类（`class IntEnum(int)` / `class S(str)`）：native 口径是
    # 「open 类」——不提供布局基类、不引入字段/方法槽（stage0
    # cpp-final:src/typecheck/classdef.cpp：is_type_name(base) -> open = true）。
    # selfhost 侧按**标记基类**处理（同 abc.ABC 口径）：不新增 CLASSES 实体
    # （canonical 的「源码类数 == lower 类数」闸门），基类身份不可观察处
    # （值位置/实例化）已在 prescan fail-closed。
    i: int = 0
    while i < len(BUILTIN_SCALAR_BASES):
        if BUILTIN_SCALAR_BASES[i] == bnm:
            return True
        i += 1
    return False


def enum_modcls_base(imports_ctx: PyImportContext, bnm: str) -> int:
    # from-import 绑定的**模块类**作基类（`class Code(IntEnum)`；IntEnum 来自
    # `from enum import IntEnum`）：返回模块类在 PM_C 表里的下标，-1 = 不是。
    # native 口径：导入类作基类时继承其方法槽与布局（stage0
    # cpp-final:src/typecheck/classdef.cpp：base->imported() -> reserve_imported_method_slots）。
    # selfhost 侧不建模导入类的字段/方法继承（模块类表只建模方法槽与属性名），
    # 因此按**空基类**处理：子类不继承布局，但保留自身成员语义。
    r: PySymbolBinding = pymod_from_row(imports_ctx, bnm)
    if r.kind != 3:
        return -1
    return pymodcls_of_attr(imports_ctx, r.mod, r.member)


def enum_modcls_attr_base(imports_ctx: PyImportContext, n: Node) -> int:
    # **属性形式**的模块类基类（`class KeepCase(configparser.ConfigParser)`）：
    # 基类表达式是 Attribute(mod.Cls) 时返回该模块类在 PM_C 表里的下标，-1 = 不是。
    # native 口径（stage0 cpp-final:src/typecheck/classdef.cpp：base->imported() ->
    # reserve_imported_method_slots）与 from-import 形式同源：selfhost 侧不建模
    # 导入类的字段/方法继承，按**空基类**处理（子类不继承布局，但保留自身成员语义）。
    if not is_attribute_expr(n):
        return -1
    modr: str = pymod_node_module(imports_ctx, n.kids[0])
    if modr == "":
        return -1
    memr: str = n.head[11:len(n.head) - 1]
    return pymodcls_of_attr(imports_ctx, modr, memr)


def enum_try_base(scope_ctx: PyImportContext, body: list[Node], ci: Cls, bnm: str) -> bool:
    # prescan 基类解析钩子：`class X(Enum)`（from enum import Enum）返回 1 并
    # 标记枚举类；其它名字返回 0（调用方保持原 fail-closed 报错）。
    # Enum 出现在值位置时身份不可用本地 cid 表达 → 直接 unsup（不静默给错答案）。
    if not enum_base_bind(body, bnm):
        return False
    if cls_name_in(scope_ctx.registry.names, bnm) or cls_find(scope_ctx, bnm) >= 0:
        return False
    if cls_val_used_list(body, bnm) == 1:
        unsup("enum base used as value: " + bnm)
    ci.is_enum = 1
    return True

def pymodcls_base_attach(imports_ctx: PyImportContext, ci: Cls, pci: int) -> None:
    # 导入类基类的完整挂接（布局前缀/方法槽/vtable_ext/运行期镜像）。
    if ci.modcls_base_ci >= 0:
        unsup("multiple imported bases not modeled: " + ci.name)
    if imports_ctx.layouts[pci].unsupported == 1:
        unsup("module class " + imports_ctx.layouts[pci].name + " base shape not modeled")
    if imports_ctx.layouts[pci].is_exc == 1:
        if imports_ctx.layouts[pci].rich == 1:
            unsup("module rich exception class " + imports_ctx.layouts[pci].name + " base not modeled")
        # 本地类继承导入的扁平异常类：运行期类名层级登记即可（不走模块类
        # vtable/对象布局继承；构造/raise/except 走本地扁平异常路径）。
        ci.is_exc = 1
        ci.exc_parent = imports_ctx.layouts[pci].key
        return
    ci.modcls_base = 1
    ci.modcls_base_ci = pci
    ci.base_name = imports_ctx.layouts[pci].name
    ci.ext_bases = pymodcls_ext_bases(imports_ctx, pci)
    pymodcls_reserve_slots(imports_ctx, pci)

def pymodcls_try_base(imports_ctx: PyImportContext, ci: Cls, bnm: str) -> int:
    # from-import 绑定的模块类作基类；0 = 不是（调用方保持 fail-closed）。
    pci: int = enum_modcls_base(imports_ctx, bnm)
    if pci < 0:
        return 0
    pymodcls_base_attach(imports_ctx, ci, pci)
    return 1


def enum_member_lit(n: Node) -> bool:
    # 成员值必须是 int 字面量（stage0 cpp-final:src/typecheck/enum.cpp：int 或 str 字面量；
    # str 值枚举在降级层明确拒绝，这里只支持 int 子集）。
    # 返回 1 = 合法 int 字面量；0 = 不是 int 字面量（调用方 fail-closed）。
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
    if node_has_label(n, "float"):
        return False
    if inner.startswith("big "):
        return False
    if len(inner) > 3 and inner.endswith("u64"):
        return True
    if inner.find(".") >= 0 or inner.find("e") >= 0:
        return False
    return True


def enum_member_val(n: Node) -> int:
    # int 字面量 -> 整数值（不支持 big/u64 的超范围值；调用方 fail-closed）。
    inner: str = const_inner(n.head)
    if inner == "True":
        return 1
    if inner == "False":
        return 0
    if len(inner) > 3 and inner.endswith("u64"):
        return int(inner[0:len(inner) - 3])
    return int(inner)


def enum_member_add(ci: Cls, nm: str, v: int) -> None:
    # 登记一个枚举成员（重名/重复值 -> fail-closed，stage0 enum.cpp 同口径）。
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
    # 构造一个枚举成员对象（obj.new + 写 name/value 两个字段槽）。
    # 字段布局：value 在前、name 在后（stage0 finalize_enum 的字段追加序）。
    obj: int = e_obj_new(m, f, ci)
    store_field(m, f, IR_INT, obj, 8 * (1 + 0), e_const_int(m, f, ci.enum_member_vals[midx]), IR_INT)
    store_field(m, f, IR_STR, obj, 8 * (1 + 1),
                e_const_str(m, f, intern_str(m, ci.enum_members[midx])), IR_STR)
    return obj


def enum_member_count(ci: Cls) -> int:
    return len(ci.enum_members)


def pymod_deco_call(m: IrMod, f: IrFn, fr: PySymbolBinding, dgi: int) -> int:
    # from-import 的模块函数作类装饰器（`@unique`）：按「一个实参 = 类对象」
    # 调用模块函数，结果写回类装饰器隐藏全局（stage0 class_lower 的
    # need_class_obj 装饰器分支：逐个从下到上调用，结果回写类值）。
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
    # 枚举类的字段布局 = value + name 两个隐式字段（stage0 finalize_enum：
    # 追加 value（int）与 name（str）字段）。
    ci.fields.append("value")
    ci.field_tys.append(IR_INT)
    ci.fields.append("name")
    ci.field_tys.append(IR_STR)


def enum_base_resolve(imports_ctx: PyImportContext, body: list[Node], ci: Cls, bnm: str) -> bool:
    # prescan 基类解析：按「enum.Enum -> 内建标量基类 -> 模块类基类」
    # 顺序尝试；返回 1 = 已接受（调用方不再报「不支持的基类」），0 = 不支持。
    # enum.Enum -> 枚举类（真枚举语义）。
    # 内建标量基类（int/str/float/bytes/bool）-> 标记基类（native 口径 = open 类，
    #   无布局基类）。
    # 模块类基类（from enum import IntEnum 后的 class C(IntEnum)）-> 空基类
    #   （selfhost 不建模导入类的字段/方法继承）。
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
    # 静态类型文本 -> 枚举类在 CLASSES 里的下标；-1 = 不是枚举类对象。
    # 枚举类对象类型 = "type[<Cls>]"（类名在值位置的静态类型）。
    if not ty.startswith("type[") or len(ty) < 7 or ty[len(ty) - 1] != "]":
        return -1
    cn: str = ty[5:len(ty) - 1]
    ci: int = cls_find(scope_ctx, cn)
    if ci < 0 or scope_ctx.registry.items[ci].is_enum != 1:
        return -1
    return ci


def enum_cls_inst_of_ty(scope_ctx: PyImportContext, ty: str) -> int:
    # 静态类型文本（实例类型 = 类名）-> 枚举类在 CLASSES 里的下标；
    # -1 = 不是枚举类实例。
    ci: int = cls_find(scope_ctx, ty)
    if ci < 0 or scope_ctx.registry.items[ci].is_enum != 1:
        return -1
    return ci


def enum_member_build(m: IrMod, f: IrFn, ci: Cls, nm: str) -> int:
    # 构造枚举成员对象并返回（类体求值点）。值取成员表里登记的字面量值。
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
    # 枚举类对象迭代（stage0 stmt_for.cpp 的 enum 分支）：物化成员表后按
    # list 迭代（元素 = 成员对象）。
    m.cur_line = n.line
    xs: int = enum_member_list(m, f, ci)
    lty: str = "list[" + ci.name + "]"
    gen_for_seq_iter(m, f, env, n, tg, xs, lty, 0, ci.name)


def enum_member_list(m: IrMod, f: IrFn, ci: Cls) -> int:
    # 枚举成员表（`list(Color)` / `for c in Color` / `[m.value for m in Color]`）：
    # 类创建时每个成员对象已作为类属性存在，这里物化成 list（stage0
    # class_lower.cpp 的 enum_member_list 口径：ListNew + 每个成员 ListAppend）。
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
    # 读第 midx 个成员对象（类属性全局 __pa_cattr_<Cls>_<NAME>）。
    nm: str = ci.enum_members[midx]
    di: int = cls_cattr_decl(ci, nm)
    if di < 0:
        unsup("enum member attribute missing: " + ci.name + "." + nm)
    gi: int = cls_cattr_global(m, ci, nm)
    return e_load_global(m, f, gi, ci.name)


def enum_construct(m: IrMod, f: IrFn, env: Env, ci: Cls, n: Node) -> int:
    # `Color(2)`：恰好一个位置实参（stage0 cpp-final:src/typecheck/enum.cpp 的 check_enum_call：
    # 形状与值类型都在编译期判）。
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
    # `Color(2)` 按值反查（stage0 class_lower.cpp 的 lower_enum_by_value）：
    # 逐个成员比 value 字段，命中返回该成员对象；全不命中 → raise ValueError。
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
    # Raise 是 noreturn：不能发 Jump 到 end（那条假边会让 tmp 在未初始化
    # 的路径上汇入 load_slot）。
    e_end_unreachable(m, f)
    fn_switch(f, end)
    return e_load_slot(m, f, tmp, ci.name)


def enum_str_of(m: IrMod, f: IrFn, ci: Cls, obj: int) -> int:
    # 枚举成员的 str = `ClassName.member`（stage0 expr_dunder.cpp 的
    # class_default_str：运行期读 name 字段，与类名 StrConcat 拼接）。
    nm: int = e_field_get(m, f, obj, 8 * (1 + 1), IR_STR)
    head: int = e_call_rt(m, f, "pa_str_concat", IR_STR,
                         [e_const_str(m, f, intern_str(m, ci.name)),
                          e_const_str(m, f, intern_str(m, "."))])
    rc_temp_push(m, f, head)
    out: int = e_call_rt(m, f, "pa_str_concat", IR_STR, [head, nm])
    rc_temp_push(m, f, out)
    return out


def enum_repr_of(m: IrMod, f: IrFn, ci: Cls, obj: int) -> int:
    # 枚举成员的 repr = `<ClassName.member: value>`（stage0 expr_dunder.cpp 的
    # class_default_repr）。value 只处理 int（枚举值绝大多数是 int）。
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
