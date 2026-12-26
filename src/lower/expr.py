# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_expr.py —— 表达式类型与降级前置。
# 顺序契约：lower_expr.py → lower_expr_type.py → lower_expr_a.py → lower_expr_gen.py → lower_expr2.py → lower_sequence_ops.py
# ── R43-SPLIT-HEADER 结束 ──

def prescan_classes(m: IrMod, body: list[Node]) -> None:
    dc_expand_module(m, body)
    mi_flatten_class_bodies(body)
    body = class_layout_nodes(m, body)
    # 第一遍：类名（字段/返回注解可能引用另一个类，先有全表）。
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
    # 第二遍：类体（字段/方法签名/方法槽）。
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
            # cover2：单继承 + 自定义异常类； T-COV B05：多继承基类表
            # （布局基类/MRO/vtable 合并见 lower_inherit.py；super() 仍未建模）。
            kb0: int = 0
            while kb0 < len(st.kids):
                bn0: Node = st.kids[kb0]
                if not is_name_expr(bn0):
                    # 属性形式的模块类基类（`class X(configparser.ConfigParser)`）
                    # 按空基类处理（口径同 enum_modcls_base：native 侧继承导入类的
                    # 方法槽，selfhost 侧不建模导入类的字段/方法继承）。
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
                    # abc.ABC 空基类（详见 lower_inherit.abs_try_base）。
                    if not abs_try_base(m.imports, body, ci, bnm):
                        # enum.Enum / 内建标量基类 / 模块类基类（详见 lower_enum.enum_base_resolve）。
                        if not enum_base_resolve(m.imports, body, ci, bnm):
                            unsup("class base " + bnm + " is not a supported class")
                kb0 += 1
            if len(ci.bases) > 0:
                # base_cid 保持「首个普通基类」的旧口径（初始化链/默认值链用）。
                ci.base_cid = ci.bases[0]
                ci.base_name = m.imports.registry.items[ci.base_cid].name
            if ci.modcls_base_ci >= 0 and len(ci.bases) > 0:
                unsup("mixed local/imported base not modeled: " + ci.name)
        if len(st.dec_exprs) > 0:
            # B06：类装饰器（运行期类对象当值传给装饰器；应用点 =
            # gen_class_decos，类对象构造之后）。dataclass 装饰器已由
            # dc_expand_module 消解（dec_exprs 清空）。
            ci.dec_nodes = st.dec_exprs
        bs: list[Node] = grp(st, "body:")
        # 类体顺序求值表（名字 → 本类方法下标；类体方法别名用）。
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
                # cov-class：带标注的类体赋值 = 字段（可带默认值）。
                # 默认值在类体求值点算一次存隐藏全局（__pyadamas$cbv$C$x）；
                # 构造点/ctor 用字面量重算或读那份值。
                vals_d: list[Node] = maybe_grp(b, "value:")
                if vals_d:
                    if vals_d[0].kind == "BIN" and vals_d[0].head[0:8] == "Lambda(":
                        unsup("field default lambda")
                    # 非字面量也由 gen_class_body 定型并只求值一次，构造时读共享全局。
                    ci.own_defaults.append(1)
                    ci.own_default_nodes.append(vals_d[0])
                else:
                    ci.own_defaults.append(0)
                    ci.own_default_nodes.append(Node())
                if ci.is_enum == 1:
                    # finalize_enum：枚举类不能声明字段。
                    unsup("enum class '" + ci.name + "' cannot declare fields")
                ci.fields.append(fname)
                ci.field_tys.append(fty)
            elif b.kind == "LABELED" and b.head == "Assign":
                # cov-class：类属性（无标注的类体赋值）。窄子集：单 Name
                # 目标 + 常量字面量值（类型在方法体编译前必须已知）。
                atgt: list[Node] = grp(b, "target:")
                avals: list[Node] = grp(b, "value:")
                if len(atgt) != 1 or len(avals) != 1:
                    unsup("class body assignment target")
                if not is_name_expr(atgt[0]):
                    unsup("class body assignment target")
                anm: str = head_args(atgt[0].head)
                # 类体方法别名（`__str__ = short` / `create = make`）：值是
                # 本类已登记的方法名 → 登记共享实现的第二个方法槽；类体求值点
                # 不再发射 IR（绑定语义由 vtable/方法查找表表达）。
                if is_name_expr(avals[0]):
                    vnm: str = head_args(avals[0].head)
                    aj: int = bms.get(vnm, -1)
                    if aj >= 0:
                        cls_body_alias(m.imports, ci, anm, aj)
                        bms[anm] = len(ci.methods) - 1
                        j += 1
                        continue
                # cov-class：双下划线类变量（__slots__ 之类；
                # 同判据）不是类属性，按**模块级语句**
                # 在类定义点求值（无布局语义，接受标记、不建模）。
                if (anm.startswith("__") and len(anm) > 3 and
                        anm[len(anm) - 2:len(anm)] == "__" and anm != "__match_args__"):
                    j += 1
                    continue
                if anm == "__match_args__":
                    # 位置类模式要的字段名表（只采集字符串常量元组字面量；
                    # 其它形态留空 → lower_match 处 fail-closed）。
                    ci.match_args = match_args_lit(avals[0])
                if ci.is_enum == 1:
                    # 枚举类的类体赋值 = 枚举成员（不是普通类属性）。
                    # 成员登记在 enum_scan_members（值必须是 int 字面量）；
                    # 类属性表仍要登记同名项（值是成员对象，类型 = 本类实例）。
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
                # cov-class：非字面量类属性值延迟到类体求值点定型（方法体
                # 先于类体求值编译，若被方法引用则 cls_cattr_load 处 fail-closed）。
                ci.class_attrs.append(anm)
                ci.class_attr_tys.append(aty)
                ci.class_attr_gis.append(-1)
            elif b.kind == "FUNCDEF":
                mn: str = head_args(b.head)
                # @abstractmethod 标记（实例化点由 prescan 尾部统一检查）。
                if abs_decs_abstract(b):
                    abs_own_mark(ci, mn)
                # T-COV B12：方法形参面扩到完整 ABI（默认值/仅关键字/*args/
                # **kwargs；call_sig 不含 self，绑定在调用点
                # 由 lower_methodargs.meth_bind_args 完成）。
                asy_m: int = b.head.find(" async")
                # 方法装饰器种类（staticmethod/classmethod/property/
                # x.setter/x.deleter 走专门路径；自定义装饰器链仍 fail-closed）。
                mdecs: list[Node] = grp_all(b, "decorator:")
                mkind: int = meth_kind_of_dec(mdecs)
                if mkind == METHOD_DECORATED and len(mdecs) == 1 and abs_decs_abstract(b):
                    mkind = 0
                # 自定义方法装饰器链（mkind=9）不再拒绝：类定义点按
                # 从下到上的顺序真实应用装饰器，结果存 __pa_cattr_<C>_<m>，
                # vtable 槽改指向转发 trampoline（见 lower_mod_a）。
                pn: list[str] = abi_param_names(b)
                # staticmethod 没有隐式 self；classmethod 的首参是 cls。
                if mkind != 1 and len(pn) < 1:
                    unsup("method without self")
                pt: list[str] = meth_ptlist(m.imports, ci.name, mn, b, pn, b.dc_synth, mkind)
                # T-COV covinf：未注解方法返回留 ""（推断期回填）。
                rtgm: list[str] = gen_method_rt(m, ci.name + "." + mn, b,
                                                inf_ret_or_empty(m.imports, b), asy_m)
                rt: str = rtgm[0]
                gm: str = rtgm[1]
                ci.methods.append(mn)
                ci.method_defs.append(b)
                ci.method_pnames.append(pn)
                ci.method_ptys.append(pt)
                ci.method_rets.append(rt)
                # property getter/setter 用**带前缀的槽名**（@get:/@set:），
                # 与同名普通方法槽不冲突（口径 = intern_method_slot）。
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
            # 带字段或方法的异常使用真实实例布局。
            ci.rich = 1
        # 非入口仍须导出构造器；仅实际用作值、基类或被装饰时才注册类对象。
        # 带方法装饰器的定义在上面已拒绝，不会漏掉 classmethod 接收者。
        if m.identity.entry == 0 and len(ci.dec_nodes) == 0:
            ci.need_class_obj = (cls_used_as_base(body, ci.name) or
                                 cls_val_used_list(body, ci.name) == 1)
        if m.imports.registry.by_name.get(ci.name, -1) < 0:
            m.imports.registry.by_name[ci.name] = len(m.imports.registry.items)
        m.imports.registry.items.append(ci)
        i += 1
    # T-COV B05：MRO（基类在定义序，mro 已就绪）+ 布局基类定稿用的顺序。
    i = 0
    while i < len(m.imports.registry.items):
        cls_mro_build(m.imports, m.imports.registry.items[i])
        i += 1
    # 隐式字段补齐（显式字段/方法签名已就绪，定型序布局）。
    # cover2：单继承先把基类显式字段前缀拼进来（隐式字段扫描要看得到继承
    # 字段，否则子类方法里写 self.<基类字段> 会被当成新隐式字段）。
    ext: list[str] = []
    imp_collect_ext(body, ext)
    i = 0
    while i < len(m.imports.registry.items):
        ci = m.imports.registry.items[i]
        if ci.is_enum == 1:
            # 枚举类的 value/name 是编译器合成的字段（不是声明字段，无默认值）：
            # own_field_n 只数**声明字段**（finalize_enum 的字段是
            # finalize 期追加的，不进 defaults 表）。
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
            # MRO 全部基类的显式+隐式字段名先拼进子类（隐式字段扫描要看
            # 得到继承字段；布局定稿时整体换成基类定稿布局）。
            mi_scan_prefix(m.imports, ci)
        imp_scan_class(m.imports, ci, ext)
        i += 1
    # G21：空 list 隐式字段的类型洞使用点回填（单态；多态/无证据 fail-closed），
    # 回填完成后再定型序定稿布局。
    imp_infer_holes(m, body, ext)
    # 显式裸容器注解字段（`items：list`）的元素洞按同类方法使用点回填
    # （typecheck fresh hole；字段读隔离）。必须在 imp_layout_class
    # 之前写回 field_tys（布局按该类型发射堆/析构位）。
    imp_fill_field_holes(m, body)
    i = 0
    while i < len(m.imports.registry.items):
        ci = m.imports.registry.items[i]
        imp_layout_class(ci)
        if len(ci.mro) > 1:
            # 基类已定稿（定稿序 = 类定义序）：布局基类整块前缀 + 其它
            # 非前缀基类自有字段块 + 本类「显式+隐式」；非布局基类字段移位
            # （需要 adjustor thunk）由调用点 delta / vtable thunk 修正。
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
    # cover2：继承方法查找表（基类已展开）、继承 __init__ 的形参签名、
    # sealed 类集合（本模块没有任何子类的类）。
    # 类属性 COW 写点预扫描（方法体降级前定稿 cowed_attrs）。
    cattr_mark_module(m.imports, body)
    i = 0
    while i < len(m.imports.registry.items):
        cls_build_lk(m.imports, m.imports.registry.items[i])
        i += 1
    # 抽象类的直接构造点拒绝（口径）。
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
                # 导入基类的 __init__（PM 形参表不含 self）。
                ci.init_pm_row = ci.lk_own[mi0]
                k = 0
            else:
                # T-COV B12：构造绑定用的 ABI 元信息（声明类自有方法的 meta）。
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
    # 第三遍：vtable 尺寸 = 模块内方法名（首现）总数；空槽 -1。
    i = 0
    while i < len(m.imports.registry.items):
        nslots: int = len(m.imports.registry.slots)
        j = 0
        while j < nslots:
            m.imports.registry.items[i].vtable.append(-1)
            m.imports.registry.items[i].vtable_ext.append("")
            j += 1
        i += 1

# ── 表达式类型推断（最小：int/bool/None/函数）──────────────────────────
def const_inner(h: str) -> str:
    return h[9:len(h) - 1]

def node_has_label(n: Node, lab: str) -> bool:
    # parser.py 用 labels 给 float 字面量打标记（dump 不读 labels，ast 不变）。
    i: int = 0
    while i < len(n.labels):
        if n.labels[i] == lab:
            return True
        i += 1
    return False

def list_elem_ty(m: IrMod, env: Env, n: Node) -> str:
    # T-COV cov-unk：实现在 lower_expr2.list_elem_ty2（保持顶层名字序契约）。
    if n.params == "mixed_args":
        return "unknown"
    return list_elem_ty2(m, env, n)

def key_kind_of(t: str) -> int:
    # 哈希/比较类别：0 int/bool，1 str，2 float，3 其他（按机器字）。
    if t == IR_INT or t == IR_BOOL or t == IR_NONE or is_fixed_wide_ty(t):
        return 0
    if t == IR_STR:
        return 1
    if t == IR_FLOAT:
        return 2
    return 3

def own_kind_of(imports_ctx: PyImportContext, t: str) -> int:
    if is_heap(imports_ctx, t) == 1:
        return 1
    # own_kind：unknown 是 2（保守 retain、注册表释放），
    # 不是 0；空 dict[unknown, unknown] 字面量的 pa_dict_new(key_own,val_own)
    # 实参逐字节依赖这一条。
    # B02：显式联合类型与 unknown 同 kind。
    if t == "unknown" or ty_union_domain(t) == 1:
        return 2
    return 0
def dict_literal_ty(m: IrMod, env: Env, n: Node) -> str:
    # cov-set：dict 字面量静态类型（实现见 lower_set.dict_literal_ty_full）。
    return dict_literal_ty_full(m, env, n)

def is_sys_mod(n: Node) -> bool:
    # `import sys` 只是名字声明；`sys.xxx` 在 AST 里是 Attribute(.xxx) + Name(sys)。
    if n.kind == "LEAF" and n.head == "Name(sys)":
        return True
    return False
def is_time_mod(n: Node) -> bool:
    # `import time` 同 sys：只是名字声明；`time.xxx` 是 Attribute(.xxx) + Name(time)。
    # L5 缺口：pa_compiler.py 的计时统计用 time.perf_counter（8 处）。
    if n.kind == "LEAF" and n.head == "Name(time)":
        return True
    return False
def is_os_mod(n: Node) -> bool:
    # `import os` 只是名字声明；`os.xxx` 是 Attribute(.xxx) + Name(os)。
    if n.kind == "LEAF" and n.head == "Name(os)":
        return True
    return False
def is_slice_node(n: Node) -> bool:
    # parser.parse_subscript_slice 产出的切片节点：LABELED/Slice + lower:/upper:/step: 组。
    if n.kind == "LABELED" and n.head == "Slice":
        return True
    return False
def slice_bound(m: IrMod, f: IrFn, env: Env, sl: Node, lab: str) -> int:
    # lower_subscript 的 bound()：缺省端点发 const.int INT64_MIN 哨兵，
    # 显式端点先求值再 coerce 到 int。int | None 端点（#16）经
    # pa_slice_bound_opt 把 None 映射回 INT64_MIN 哨兵。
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
    # slice 对象字段（#16）：缺省端点存 pa_dyn_none()，显式端点保留 int|None。
    ns: list[Node] = maybe_grp(sl, lab)
    if not ns:
        return e_call_rt(m, f, "pa_dyn_none", "int | None", [])
    v: int = gen_expr(m, f, env, ns[0])
    return coerce(m, f, v, expr_type(m, env, ns[0]), "int | None")
def type_alias_text(n: Node) -> str:
    # 值位置类型别名文本：list[int] / dict[str, float] / 嵌套别名。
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
    # 切片表达式作为第一类值（类实例 __getitem__ 实参）：打包
    # [start, stop, step]，静态类型 slice。动态构建缺省字段存 None
    # 单例盒（#16）；canonical 保留旧版的 INT64_MIN 哨兵形状。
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
