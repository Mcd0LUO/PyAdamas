# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_expr.py —— selfhost/lower_expr.py 第 1/2 段（按原行序纯文本切片，无逻辑改动）。
# R68：@dataclass 展开段切到 lower_inherit.py（行限），多继承预扫描逻辑在本段。
# 顺序契约：lower_methodargs.py → lower_inherit.py → lower_expr.py → lower_expr2.py → lower_op.py → lower_call.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

def prescan_classes(m: IrMod, body: list[Node]) -> None:
    dc_expand_module(body)
    mi_flatten_class_bodies(body)
    body = class_layout_nodes(body)
    # R86：abc 抽象方法登记表按 cid 索引，每个模块重新开始。
    abs_reset()
    # 第一遍：类名（字段/返回注解可能引用另一个类，先有全表）。
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "CLASSDEF":
            nm: str = head_args(st.head)
            j: int = 0
            while j < len(CLASS_TYS):
                if CLASS_TYS[j] == nm:
                    unsup("duplicate class " + nm)
                j += 1
            CLASS_TYS.append(nm)
        i += 1
    # 第二遍：类体（字段/方法签名/方法槽）。
    i = 0
    while i < len(body):
        st = body[i]
        if st.kind != "CLASSDEF":
            i += 1
            continue
        ci: Cls = Cls(len(CLASSES), head_args(st.head))
        ci.qual = m.identity.runtime_name + "." + ci.name
        if len(st.kids) > 0:
            # R55 cover2：单继承 + 自定义异常类；R68 T-COV B05：多继承基类表
            #（布局基类/MRO/vtable 合并见 lower_inherit.py；super() 仍未建模）。
            kb0: int = 0
            while kb0 < len(st.kids):
                bn0: Node = st.kids[kb0]
                if bn0.kind != "LEAF" or bn0.head[0:5] != "Name(":
                    # R89：属性形式的模块类基类（`class X(configparser.ConfigParser)`）
                    # 按空基类处理（口径同 enum_modcls_base：native 侧继承导入类的
                    # 方法槽，selfhost 侧不建模导入类的字段/方法继承）。
                    if enum_modcls_attr_base(bn0) >= 0:
                        pymodcls_base_attach(ci, enum_modcls_attr_base(bn0))
                        kb0 += 1
                        continue
                    unsup("class base expression")
                bnm: str = head_args(bn0.head)
                bidx: int = cls_find(bnm)
                if bidx >= 0:
                    bci: Cls = CLASSES[bidx]
                    if bci.is_exc == 1:
                        if bci.rich == 1:
                            ci.bases.append(bidx)
                            ci.rich = 1
                        ci.is_exc = 1
                        ci.exc_parent = bci.name
                    else:
                        ci.bases.append(bidx)
                elif is_exc_name(bnm) == 1:
                    ci.is_exc = 1
                    ci.exc_parent = bnm
                else:
                    # R86：abc.ABC 空基类（详见 lower_inherit.abs_try_base）。
                    if abs_try_base(body, ci, bnm) == 0:
                        # R88：enum.Enum / 内建标量基类 / 模块类基类（详见 lower_enum.enum_base_resolve）。
                        if enum_base_resolve(body, ci, bnm) == 0:
                            unsup("class base " + bnm + " is not a supported class")
                kb0 += 1
            if len(ci.bases) > 0:
                # base_cid 保持「首个普通基类」的旧口径（初始化链/默认值链用）。
                ci.base_cid = ci.bases[0]
                ci.base_name = CLASSES[ci.base_cid].name
            if ci.modcls_base_ci >= 0 and len(ci.bases) > 0:
                unsup("mixed local/imported base not modeled: " + ci.name)
        if len(st.dec_exprs) > 0:
            # R71 B06：类装饰器（运行期类对象当值传给装饰器；应用点 =
            # gen_class_decos，类对象构造之后）。dataclass 装饰器已由
            # dc_expand_module 消解（dec_exprs 清空）。
            ci.dec_nodes = st.dec_exprs
        bs: list[Node] = grp(st, "body:")
        # R89：类体顺序求值表（名字 → 本类方法下标；类体方法别名用）。
        bms: dict[str, int] = {}
        j = 0
        while j < len(bs):
            b: Node = bs[j]
            if b.kind == "LABELED" and b.head == "AnnAssign":
                tg: Node = grp(b, "target:")[0]
                if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
                    unsup("field target")
                fname: str = head_args(tg.head)
                fty: str = cls_ann_ty(grp(b, "annotation:")[0],
                                      "field " + ci.name + "." + fname)
                # R60 cov-class：带标注的类体赋值 = 字段（可带默认值）。
                # 默认值在类体求值点算一次存隐藏全局（__pyadamas$cbv$C$x）；
                # 构造点/ctor 用字面量重算或读那份值（stage0 0.579 口径）。
                vals_d: list[Node] = maybe_grp(b, "value:")
                if len(vals_d) > 0:
                    if vals_d[0].kind == "BIN" and vals_d[0].head[0:8] == "Lambda(":
                        unsup("field default lambda")
                    # 非字面量也由 gen_class_body 定型并只求值一次，构造时读共享全局。
                    ci.own_defaults.append(1)
                    ci.own_default_nodes.append(vals_d[0])
                else:
                    ci.own_defaults.append(0)
                    ci.own_default_nodes.append(Node())
                if ci.is_enum == 1:
                    # stage0 finalize_enum：枚举类不能声明字段。
                    unsup("enum class '" + ci.name + "' cannot declare fields")
                ci.fields.append(fname)
                ci.field_tys.append(fty)
            elif b.kind == "LABELED" and b.head == "Assign":
                # R60 cov-class：类属性（无标注的类体赋值）。窄子集：单 Name
                # 目标 + 常量字面量值（类型在方法体编译前必须已知）。
                atgt: list[Node] = grp(b, "target:")
                avals: list[Node] = grp(b, "value:")
                if len(atgt) != 1 or len(avals) != 1:
                    unsup("class body assignment target")
                if atgt[0].kind != "LEAF" or atgt[0].head[0:5] != "Name(":
                    unsup("class body assignment target")
                anm: str = head_args(atgt[0].head)
                # R89：类体方法别名（`__str__ = short` / `create = make`）：值是
                # 本类已登记的方法名 → 登记共享实现的第二个方法槽；类体求值点
                # 不再发射 IR（绑定语义由 vtable/方法查找表表达）。
                if avals[0].kind == "LEAF" and avals[0].head[0:5] == "Name(":
                    vnm: str = head_args(avals[0].head)
                    aj: int = bms.get(vnm, -1)
                    if aj >= 0:
                        cls_body_alias(ci, anm, aj)
                        bms[anm] = len(ci.methods) - 1
                        j += 1
                        continue
                # R60 cov-class：双下划线类变量（__slots__ 之类；stage0
                # typecheck/classdef.cpp 同判据）不是类属性，按**模块级语句**
                # 在类定义点求值（无布局语义，接受标记、不建模）。
                if (anm[0:2] == "__" and len(anm) > 3 and
                        anm[len(anm) - 2:len(anm)] == "__" and anm != "__match_args__"):
                    j += 1
                    continue
                if anm == "__match_args__":
                    # R86：位置类模式要的字段名表（只采集字符串常量元组字面量；
                    # 其它形态留空 → lower_match 处 fail-closed）。
                    ci.match_args = match_args_lit(avals[0])
                if ci.is_enum == 1:
                    # R88：枚举类的类体赋值 = 枚举成员（不是普通类属性）。
                    # 成员登记在 enum_scan_members（值必须是 int 字面量）；
                    # 类属性表仍要登记同名项（值是成员对象，类型 = 本类实例）。
                    if enum_member_lit(avals[0]) == 0:
                        unsup("enum member '" + anm + "' must have an int literal value " +
                              "(auto()/expressions are not supported yet)")
                    enum_member_add(ci, anm, enum_member_val(avals[0]))
                    ci.class_attrs.append(anm)
                    ci.class_attr_tys.append(ci.name)
                    ci.class_attr_gis.append(-1)
                    j += 1
                    continue
                aty: str = cls_lit_ty(avals[0])
                # R60 cov-class：非字面量类属性值延迟到类体求值点定型（方法体
                # 先于类体求值编译，若被方法引用则 cls_cattr_load 处 fail-closed）。
                ci.class_attrs.append(anm)
                ci.class_attr_tys.append(aty)
                ci.class_attr_gis.append(-1)
            elif b.kind == "FUNCDEF":
                mn: str = head_args(b.head)
                # R86：@abstractmethod 标记（实例化点由 prescan 尾部统一检查）。
                if abs_decs_abstract(b) == 1:
                    abs_own_mark(ci, mn)
                # R63 T-COV B12：方法形参面扩到完整 ABI（默认值/仅关键字/*args/
                # **kwargs；stage0 method.cpp 的 call_sig 不含 self，绑定在调用点
                # 由 lower_methodargs.meth_bind_args 完成）。
                asy_m: int = b.head.find(" async")
                # R87：方法装饰器种类（staticmethod/classmethod/property/
                # x.setter/x.deleter 走专门路径；自定义装饰器链仍 fail-closed）。
                mdecs: list[Node] = grp_all(b, "decorator:")
                mkind: int = meth_kind_of_dec(mdecs)
                if mkind == 9 and len(mdecs) == 1 and abs_decs_abstract(b) == 1:
                    mkind = 0
                # R89：自定义方法装饰器链（mkind=9）不再拒绝：类定义点按
                # 从下到上的顺序真实应用装饰器，结果存 __pa_cattr_<C>_<m>，
                # vtable 槽改指向转发 trampoline（见 lower_mod_a）。
                pn: list[str] = abi_param_names(b)
                # R87：staticmethod 没有隐式 self；classmethod 的首参是 cls。
                if mkind != 1 and len(pn) < 1:
                    unsup("method without self")
                pt: list[str] = meth_ptlist(ci.name, mn, b, pn, b.dc_synth, mkind)
                # R57 T-COV covinf：未注解方法返回留 ""（推断期回填）。
                rtgm: list[str] = gen_method_rt(m, ci.name + "." + mn, b,
                                                inf_ret_or_empty(b), asy_m)
                rt: str = rtgm[0]
                gm: str = rtgm[1]
                ci.methods.append(mn)
                ci.method_defs.append(b)
                ci.method_pnames.append(pn)
                ci.method_ptys.append(pt)
                ci.method_rets.append(rt)
                ci.method_gen.append(1 if gm != "" else 0)
                # R87：property getter/setter 用**带前缀的槽名**（@get:/@set:），
                # 与同名普通方法槽不冲突（口径 = stage0 intern_method_slot）。
                if mkind == 3:
                    ci.method_slots.append(slot_for("@get:" + mn))
                elif mkind == 4:
                    ci.method_slots.append(slot_for("@set:" + mn))
                elif mkind == 5:
                    ci.method_slots.append(slot_for("@del:" + mn))
                else:
                    ci.method_slots.append(slot_for(mn))
                ci.method_fidx.append(-1)
                ci.method_meta.append(meth_meta(b, mkind))
                ci.method_kinds.append(mkind)
                ci.method_deco_tys.append("")
                ci.method_alias.append(0)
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
            # R57 R-COV：富异常（有自有字段/方法）→ 真实例类（stage0
            # is_rich_exception）：走普通类布局 + RaiseInstance/接受实例。
            ci.rich = 1
        # 非入口仍须导出构造器；仅实际用作值、基类或被装饰时才注册类对象。
        # 带方法装饰器的定义在上面已拒绝，不会漏掉 classmethod 接收者。
        if m.identity.entry == 0 and len(ci.dec_nodes) == 0:
            ci.need_class_obj = (cls_used_as_base(body, ci.name) == 1 or
                                 cls_val_used_list(body, ci.name) == 1)
        if CLASS_MAP.get(ci.name, -1) < 0:
            CLASS_MAP[ci.name] = len(CLASSES)
        CLASSES.append(ci)
        i += 1
    # R68 T-COV B05：MRO（基类在定义序，mro 已就绪）+ 布局基类定稿用的顺序。
    i = 0
    while i < len(CLASSES):
        cls_mro_build(CLASSES[i])
        i += 1
    # R38 G21：隐式字段补齐（显式字段/方法签名已就绪，按 stage0 定型序布局）。
    # R55 cover2：单继承先把基类显式字段前缀拼进来（隐式字段扫描要看得到继承
    # 字段，否则子类方法里写 self.<基类字段> 会被当成新隐式字段）。
    ext: list[str] = []
    imp_collect_ext(body, ext)
    i = 0
    while i < len(CLASSES):
        ci = CLASSES[i]
        if ci.is_enum == 1:
            # 枚举类的 value/name 是编译器合成的字段（不是声明字段，无默认值）：
            # own_field_n 只数**声明字段**（stage0 finalize_enum 的字段是
            # finalize 期追加的，不进 defaults 表）。
            ci.own_field_n = len(ci.fields) - 2
        else:
            ci.own_field_n = len(ci.fields)
        if ci.modcls_base_ci >= 0:
            own0: int = len(ci.fields)
            bf: tuple[list[str], list[str]] = pymodcls_all_fields(ci.modcls_base_ci)
            ci.fields = bf[0] + ci.fields
            ci.field_tys = bf[1] + ci.field_tys
            ci.pre_field_n = len(bf[0])
            ci.own_field_n = own0
        if len(ci.mro) > 1:
            # R68：MRO 全部基类的显式+隐式字段名先拼进子类（隐式字段扫描要看
            # 得到继承字段；布局定稿时整体换成基类定稿布局）。
            mi_scan_prefix(ci)
        imp_scan_class(ci, ext)
        i += 1
    # R39 G21：空 list 隐式字段的类型洞使用点回填（单态；多态/无证据 fail-closed），
    # 回填完成后再按 stage0 定型序定稿布局。
    imp_infer_holes(m, body, ext)
    # R89：显式裸容器注解字段（`items: list`）的元素洞按同类方法使用点回填
    # （stage0 typecheck fresh hole；R16 字段读隔离）。必须在 imp_layout_class
    # 之前写回 field_tys（布局按该类型发射堆/析构位）。
    imp_fill_field_holes(m, body)
    i = 0
    while i < len(CLASSES):
        ci = CLASSES[i]
        imp_layout_class(ci)
        if len(ci.mro) > 1:
            # R68：基类已定稿（定稿序 = 类定义序）：布局基类整块前缀 + 其它
            # 非前缀基类自有字段块 + 本类「显式+隐式」；非布局基类字段移位
            #（需要 adjustor thunk）由调用点 delta / vtable thunk 修正。
            mi_finalize_layout(ci)
            mi_check_layout(ci)
        ci.own_fields = []
        ci.own_field_tys = []
        k = ci.pre_field_n
        while k < len(ci.fields):
            ci.own_fields.append(ci.fields[k])
            ci.own_field_tys.append(ci.field_tys[k])
            k += 1
        i += 1
    # R55 cover2：继承方法查找表（基类已展开）、继承 __init__ 的形参签名、
    # sealed 类集合（本模块没有任何子类的类）。
    # R89：类属性 COW 写点预扫描（方法体降级前定稿 cowed_attrs）。
    cattr_mark_module(body)
    i = 0
    while i < len(CLASSES):
        cls_build_lk(CLASSES[i])
        i += 1
    # R86：抽象类的直接构造点拒绝（stage0 typecheck/enum.cpp 口径）。
    abs_check_ctors(body)
    i = 0
    while i < len(CLASSES):
        ci = CLASSES[i]
        mi0: int = cls_lk_find(ci, "__init__")
        if mi0 >= 0:
            ci.init_slot = ci.lk_slots[mi0]
            ci.init_pnames = []
            ci.init_ptys = []
            pn0: list[str] = ci.lk_pnames[mi0]
            pt0: list[str] = ci.lk_ptys[mi0]
            k = 1
            if ci.lk_owner[mi0] <= -2:
                # R89：导入基类的 __init__（PM 形参表不含 self）。
                ci.init_pm_row = ci.lk_own[mi0]
                k = 0
            else:
                # R63 T-COV B12：构造绑定用的 ABI 元信息（声明类自有方法的 meta）。
                ci.init_meta = CLASSES[ci.lk_owner[mi0]].method_meta[ci.lk_own[mi0]]
            while k < len(pt0):
                if pt0[k] != "*":
                    ci.init_pnames.append(pn0[k])
                    ci.init_ptys.append(pt0[k])
                k += 1
        i += 1
    i = 0
    while i < len(CLASSES):
        if CLASSES[i].is_exc == 0:
            SEALED_CIDS.append(CLASSES[i].cid)
        i += 1
    i = 0
    while i < len(CLASSES):
        mi_sealed_remove(CLASSES[i])
        i += 1
    # 第三遍：vtable 尺寸 = 模块内方法名（首现）总数；空槽 -1。
    i = 0
    while i < len(CLASSES):
        nslots: int = len(SLOT_NAMES)
        j = 0
        while j < nslots:
            CLASSES[i].vtable.append(-1)
            CLASSES[i].vtable_ext.append("")
            j += 1
        i += 1

# ── 表达式类型推断（最小：int/bool/None/函数）──────────────────────────
def const_inner(h: str) -> str:
    return h[9:len(h) - 1]

def node_has_label(n: Node, lab: str) -> int:
    # parser.py 用 labels 给 float 字面量打标记（dump 不读 labels，ast 不变）。
    i: int = 0
    while i < len(n.labels):
        if n.labels[i] == lab:
            return 1
        i += 1
    return 0

def list_elem_ty(m: IrMod, env: Env, n: Node) -> str:
    # R59 T-COV cov-unk：实现在 lower_expr2.list_elem_ty2（保持顶层名字序契约）。
    if n.params == "mixed_args":
        return "unknown"
    return list_elem_ty2(m, env, n)

def dict_val_ty(ty: str) -> str:
    # "dict[str, int]" -> "int"（value 类型）；非 dict 返回空串。
    if ty[0:5] != "dict[":
        return ""
    cpos: int = ty.find(",")
    if cpos < 0:
        return ""
    return ty[cpos + 2:len(ty) - 1]

def key_kind_of(t: str) -> int:
    # 哈希/比较类别：0 int/bool，1 str，2 float，3 其他（按机器字）。
    if t == IR_INT or t == IR_BOOL or t == IR_NONE or is_fixed_wide_ty(t) == 1:
        return 0
    if t == IR_STR:
        return 1
    if t == IR_FLOAT:
        return 2
    return 3

def own_kind_of(t: str) -> int:
    if is_heap(t) == 1:
        return 1
    # stage0 impl_rc.h own_kind：unknown 是 2（保守 retain、注册表释放），
    # 不是 0；空 dict[unknown, unknown] 字面量的 pa_dict_new(key_own,val_own)
    # 实参逐字节依赖这一条。
    # R69 B02：显式联合类型与 unknown 同 kind。
    if t == "unknown" or ty_union_domain(t) == 1:
        return 2
    return 0
def dict_literal_ty(m: IrMod, env: Env, n: Node) -> str:
    # R60 cov-set：dict 字面量静态类型（实现见 lower_set.dict_literal_ty_full）。
    return dict_literal_ty_full(m, env, n)

def is_sys_mod(n: Node) -> int:
    # `import sys` 只是名字声明；`sys.xxx` 在 AST 里是 Attribute(.xxx) + Name(sys)。
    if n.kind == "LEAF" and n.head == "Name(sys)":
        return 1
    return 0
def is_time_mod(n: Node) -> int:
    # `import time` 同 sys：只是名字声明；`time.xxx` 是 Attribute(.xxx) + Name(time)。
    # R41 L5 缺口：pa_compiler.py 的计时统计用 time.perf_counter（8 处）。
    if n.kind == "LEAF" and n.head == "Name(time)":
        return 1
    return 0
def is_os_mod(n: Node) -> int:
    # `import os` 只是名字声明；`os.xxx` 是 Attribute(.xxx) + Name(os)。
    if n.kind == "LEAF" and n.head == "Name(os)":
        return 1
    return 0
def is_slice_node(n: Node) -> int:
    # parser.parse_subscript_slice 产出的切片节点：LABELED/Slice + lower:/upper:/step: 组。
    if n.kind == "LABELED" and n.head == "Slice":
        return 1
    return 0
def slice_bound(m: IrMod, f: IrFn, env: Env, sl: Node, lab: str) -> int:
    # stage0 lower_subscript 的 bound()：缺省端点发 const.int INT64_MIN 哨兵，
    # 显式端点先求值再 coerce 到 int。
    ns: list[Node] = maybe_grp(sl, lab)
    if len(ns) == 0:
        return e_const_int(m, f, INT64_MIN_V)
    v: int = gen_expr(m, f, env, ns[0])
    return coerce(m, f, v, expr_type(m, env, ns[0]), IR_INT)
def expr_type(m: IrMod, env: Env, n: Node) -> str:
    k: str = n.kind
    if k == "AUG_VALUE":
        return n.head
    if k == "LABELED" and n.head == "Call" and desugar_call_ok(n) == 1:
        k = "CALL"  # R66 B10：仅生成器表达式合成调用与 parser 的 CALL 同形
    if k == "LEAF":
        h: str = n.head
        if h[0:5] == "Name(":
            nm: str = head_args(h)
            if nm == "True" or nm == "False":
                return IR_BOOL
            # R60 cov-class：类体求值命名空间（stage0 class_body_vals，先于
            # 局部槽/全局；类属性在局部槽之后，见下）。
            cbi: int = cb_val_find(m, nm)
            if cbi >= 0:
                return m.cb_tys[cbi]
            cst: str = comp_slot_ty_find(nm)
            if cst != "":
                return cst
            # R71 B06：类名在值位置 = 运行期类对象单例（静态类型 type[C]）。
            # 类名全局槽在 setup_globals 里的类型文本就是 C；env 里该名字的类型
            # 也是 C 时按类值口径返回（同名局部变量类型不同则按普通名字）。
            if cls_find(nm) >= 0:
                vi0: int = env.find(nm)
                if vi0 < 0 or env.tys[vi0] == nm:
                    return "type[" + nm + "]"
            vi: int = env.find(nm)
            if vi >= 0:
                return env.tys[vi]
            cai: int = cb_attr_find(m, nm)
            if cai >= 0:
                return m.cb_attr_tys[cai]
            gi: int = gfind(m, nm)
            if gi >= 0:
                return m.globals_t[gi]
            if cabi_is_alias(nm):
                # R88：cimport 的别名是模块名（只作为 c.member 的接收者；
                # 单独取值无意义）。类型记成 cmod，值位置拒编。
                return "cmod"
            return unresolved_name_ty(m, env, nm)
        if h[0:9] == "Constant(":
            inner: str = const_inner(h)
            if inner == "True" or inner == "False":
                return IR_BOOL
            if inner == "None":
                return IR_NONE
            if node_has_label(n, "float") == 1:
                return IR_FLOAT
            if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
                return IR_STR
            if len(inner) > 1 and inner[0] == "b" and (inner[1] == chr(34) or inner[1] == chr(39)):
                return "bytes"
            if inner[0:4] == "big ":
                return "big"
            if len(inner) > 3 and inner[len(inner) - 3:] == "u64":
                return "u64"
            if len(inner) > 1 and inner[len(inner) - 1] == "j":
                return "complex"
            if inner.find(".") >= 0 or inner.find("e") >= 0:
                unsup("float constant")
            return IR_INT
        unsup("expr leaf " + h)
    if k == "BIN":
        h = n.head
        # R69 B02：walrus 表达式的静态类型 = 被赋值 value 的类型。
        if h == "Go":
            return "vthread"
        if h == "NamedExpr":
            return expr_type(m, env, n.kids[1])
        if h == "Await":
            return await_result_ty(expr_type(m, env, n.kids[0]))
        # R60：yield 表达式的静态类型 = send 值类型（本子集恒 unknown）。
        if h == "Yield" or h == "YieldFrom":
            return "unknown"
        if h[0:6] == "BinOp(":
            op: str = head_args(h)
            lt: str = expr_type(m, env, n.kids[0])
            rt: str = expr_type(m, env, n.kids[1])
            if op == "+" and lt == IR_STR and is_exc_value_ty(rt) == 1:
                return IR_STR
            if op == "+" and ((lt == IR_STR and rt == IR_STR) or (lt == "bytes" and rt == "bytes")):
                return lt
            # R60 cov-eq：str/bytes 的 % 格式化（stage0 lower_percent_format）
            # 结果类型 = 左侧字符串类型。
            # 但右侧是 unknown/None/Optional 时 stage0 typecheck 在更早的
            # 「未知域」分支就返回 t_unknown（operators.cpp 早退），此处同口径。
            if op == "%" and (lt == IR_STR or lt == "bytes"):
                if rt == "unknown" or rt == IR_NONE or rt == "":
                    return "unknown"
                if len(rt) > 7 and rt[len(rt) - 7:len(rt)] == " | None":
                    return "unknown"
                return lt
            nbp: str = natcls_binop_ret(op, lt, rt)
            if nbp != "":
                return nbp
            lts: str = ty_opt_strip(lt)  # R63 B02：Optional 按内层类型分派
            rts: str = ty_opt_strip(rt)
            sq: str = binop_seq_ty(op, lts, rts)
            if sq != "":
                return sq
            if ty_is_set_ty(lts) == 1 and ty_is_set_ty(rts) == 1:
                # R60 cov-set：集合运算 | & - ^ 的结果类型 = 左操作数。
                if op == "|" or op == "&" or op == "-" or op == "^":
                    return lts
            if complex_pair(lts, rts) == 1 and (op == "+" or op == "-" or op == "*" or op == "/"):
                return "complex"
            if lts == "big" or rts == "big":
                if op == "&" or op == "|" or op == "^" or op == "<<" or op == ">>":
                    if is_fp_ty_l(lts) == 1 or is_fp_ty_l(rts) == 1:
                        unsup("bitwise op on float")
                    return "big"
                return arith_ty(lts, rts, op)
            if is_num_ty(lts) == 0 or is_num_ty(rts) == 0:
                if lts == "unknown" or rts == "unknown":
                    # 数值域不明；大整数位运算的实际可用性由 gen_binop 校验。
                    if (op == "+" or op == "-" or op == "*" or op == "/" or
                            op == "//" or op == "%" or any_big_binary_code(op) >= 0):
                        return "unknown"
                    unsup("binary op " + op + " on unknown")
                dr: str = dunder_binop_ret(op, lts, rts)
                if dr != "":
                    return dr
                # R88：datetime/timedelta 算术结果类型（stage0 operators.cpp）。
                dar: str = natcls_dt_arith_ret(op, lts, rts)
                if dar != "":
                    return dar
                unsup("binary op " + op + " on non-int")
            if op == "&" or op == "|" or op == "^" or op == "<<" or op == ">>":
                if is_fp_ty_l(lts) == 1 or is_fp_ty_l(rts) == 1:
                    unsup("bitwise op on float")
                # R63 B02：位运算走整数提升（stage0 int_promote/int_shift_result）：
                # & | ^ 取提升后的宽度类型；<< >> 结果跟随左操作数类型（C 口径）。
                return arith_ty(lt, rt, op)
            # bool 是 int 的子类型：stage0 的 bin.add 直接吃 bool vreg。
            return arith_ty(lts, rts, op)
        if h == "Subscript":
            if (len(n.kids) >= 1 and n.kids[0].kind == "SEQ" and
                    n.kids[0].head == "List" and len(n.kids[0].kids) == 0 and
                    is_slice_node(n.kids[1]) == 0):
                # R57 R-COV：stage0 的空 list 字面量是元素洞 list[unknown]，
                # 下标取值类型 unknown（index.get 的 unknown 值面已建模）。
                return "unknown"
            bt: str = ty_opt_strip(expr_type(m, env, n.kids[0]))  # R63 B02
            if bt == "unknown": return "unknown"
            if is_slice_node(n.kids[1]) == 1:
                # str 切片返回 str；list 切片返回同类型 list（stage0 对
                # List 类型发 pa_list_slice，返回类型就是容器基因类型）。
                if bt == IR_STR:
                    return IR_STR
                if ty_is_list_ty(bt) == 1:
                    return bt
                # R87：time.struct_time 切片 = 9 元 int 元组（stage0
                # lower/expr_container.cpp 的 StructTime 分支：ListSlice，
                # 返回 tuple[int, ...]）。
                if bt == IR_STRUCT_TIME:
                    return "tuple[int, ...]"
                return nonlist_slice_ty(bt)
            # R87：time.struct_time 下标 = int（9 个 int 的 list 形态）。
            if bt == IR_STRUCT_TIME:
                return IR_INT
            if bt == "buffer[float]":
                return IR_FLOAT
            if bt == "buffer[int]":
                return IR_INT
            pe0: str = ty_ptr_inner(bt)
            if pe0 != "":
                # C 指针解引用 p[i] 的静态类型 = 元素类型（f32 归一为 float）。
                if struct_find(pe0) >= 0:
                    unsup("ptr[struct] scalar load " + pe0)
                if pe0 == "f32" or pe0 == "float32":
                    return IR_FLOAT
                return pe0
            if ty_is_range_ty(bt) == 1 or bt == "bytes":
                return IR_INT
            # R60 T-COV B04：deque 下标（stage0 expr_container.cpp 的 Deque 分支：
            # 元素类型未知 → tc 类型仍是 unknown，print 等消费点走 unknown 面）。
            if bt == "collections.deque":
                return "unknown"
            if bt == IR_STR:
                # str 下标返回单字符 str（新的堆串）。
                it0: str = expr_type(m, env, n.kids[1])
                if it0 != IR_INT and it0 != IR_BOOL:
                    unsup("str index type " + it0)
                return IR_STR
            if ty_is_tuple_ty(bt) == 1:
                # tuple 下标：元素类型取注解序号（stage0 index.get.unchecked）。
                idxn: Node = n.kids[1]
                if idxn.kind != "LEAF" or idxn.head[0:9] != "Constant(":
                    # R57 R-COV 动态下标 tuple → index.get（unknown）；B15：变长 tuple[E, ...] 是 E。
                    ets_v: list[str] = tuple_elem_tys(bt)
                    if len(ets_v) > 0 and ets_v[len(ets_v) - 1] == "...":
                        return ets_v[0]
                    return "unknown"
                iv: int = int(const_inner(idxn.head))
                ets0: list[str] = tuple_elem_tys(bt)
                # R60 T-COV B04：变长 tuple[E, ...] 的下标元素类型统一是 E。
                if len(ets0) > 0 and ets0[len(ets0) - 1] == "...":
                    return ets0[0]
                if iv < 0 or iv >= len(ets0):
                    # R57 R-COV：静态 tuple 类型越界下标（e.args[N]）→ stage0
                    # 走通用 index.get，结果 unknown；e.args 的静态类型是
                    # tuple[str]（单元素，与运行期实参个数无关）。
                    return "unknown"
                return ets0[iv]
            # R52 cover1：类实例下标的结果类型 = __getitem__ 返回注解。
            # R89：继承来的 __getitem__ 按 lk_* 展开表取返回类型。
            if ty_is_cls(bt) == 1 or pymodcls_is_ty(bt) == 1:
                if iter_m_total(bt, "__getitem__", 1) == 1:
                    rt0: str = iter_m_ret(bt, "__getitem__")
                    if rt0 == "":
                        unsup("subscript base type " + bt)
                    return rt0
                lci0: int = cls_find(bt)
                if lci0 >= 0 and lk_dunder_total(CLASSES[lci0], "__getitem__", 1) == 1:
                    rt0 = lk_ret_of(CLASSES[lci0], "__getitem__")
                    if rt0 == "":
                        unsup("subscript base type " + bt)
                    return rt0
                unsup("subscript base type " + bt)
            # R37 G11：dict 下标读的值类型来自 dict[K, V] 注解。
            if dict_key_ty(bt) != "":
                return dict_val_ty(bt)
            it: str = expr_type(m, env, n.kids[1])
            # R62 T-COV B18：bool 下标是 int 子类型（stage0 index.get 的 coerce
            # bool→int 无指令），与 stage0 同口径放行。
            if it != IR_INT and it != IR_BOOL and is_fixed_wide_ty(it) == 0:
                unsup("subscript index type " + it)
            et: str = container_elem_ty_unk(bt)
            if et == "":
                unsup("subscript base type " + bt)
            return et
        if h[0:11] == "Attribute(.":
            attr: str = h[11:len(h) - 1]
            ci_c: int = cabi_member(n, env, 0)
            if ci_c >= 0:
                return cabi_member_ty(ci_c)
            # R71 B06：类对象值（type[C]）的 __name__ → 运行期类名。
            if attr == "__name__" and class_val_ty(m, env, n.kids[0]) != "":
                return IR_STR
            # R45 网关：native 模块常量（math.pi/os.sep/sys.maxsize/...）。
            mv: int = mod_resolve_attr(n)
            if mv == 1:
                if mod_const_row(MOD_RES_M[0], MOD_RES_N[0]) == "":
                    unsup("import " + MOD_RES_M[0] + " member " +
                          MOD_RES_N[0] + " must be called (函数值未建模)")
                return mod_const_ty(MOD_RES_M[0], MOD_RES_N[0])
            if mv == 2:
                unsup("import " + MOD_RES_M[0] + " member " + MOD_RES_N[0] +
                      " (模块成员表未建模)")
            # R46：纯 Python stdlib 源模块成员（模块编译管线，pymod_attr_resolve）。
            pv: int = pymod_attr_resolve(n)
            if pv == 1:
                return pymod_member_ty_text(PY_RES_M[0], PY_RES_N[0])
            if pv == 2:
                return pymod_member_ty_text(PY_RES_M[0], PY_RES_N[0])
            if pv == 3:
                unsup("import " + PY_RES_M[0] + " member " + PY_RES_N[0] +
                      " (模块成员表未建模)")
            if pv == 4:
                # R48：模块类作为值（`C = queue.Queue` / isinstance 等）未建模；
                # 构造/方法调用/属性另有专门降级路径。
                unsup("import " + PY_RES_M[0] + " class " + PY_RES_N[0] +
                      " as value (模块类值未建模)")
            if is_sys_mod(n.kids[0]) == 1:
                if attr == "argv":
                    return "list[str]"
                if attr == "executable":
                    return IR_STR
                if attr == "flags" or attr == "float_info":
                    return "sys." + attr
                if attr == "version_info":
                    # R87：sys.version_info = (3, 14, 4, "final", 0)（编译期快照）。
                    return "tuple[int, int, int, str, int]"
                if attr == "stdout" or attr == "stderr" or attr == "stdin":
                    return IR_FILE
                unsup("sys." + attr)
            # R87：os.environ（运行期 dict[str,str] 只读快照；stage0
            # lower/module/import.cpp 的 builtin_value 分支同口径）。
            if is_os_mod(n.kids[0]) == 1 and attr == "environ":
                return "dict[str, str]"
            if is_time_mod(n.kids[0]) == 1:
                unsup("time." + attr)
            # R60 cov-class：类名接收者（`C.x`）在降级期分流，类名不是可求值
            # 的值（stage0 is_class_receiver 同口径）。
            rc0: Node = n.kids[0]
            if rc0.kind == "LEAF" and rc0.head[0:5] == "Name(":
                cn0: str = head_args(rc0.head)
                cci0: int = cls_find(cn0)
                if cci0 >= 0:
                    # R89：@staticmethod 在类接收者上的值 = 普通函数值。
                    mi0x: int = cls_lk_find(CLASSES[cci0], attr)
                    if mi0x >= 0 and CLASSES[cci0].lk_kinds[mi0x] == 1:
                        own0: Cls = CLASSES[CLASSES[cci0].lk_owner[mi0x]]
                        j0x: int = CLASSES[cci0].lk_own[mi0x]
                        return ty_func(method_bound_ptys(own0, j0x,
                                       CLASSES[cci0].lk_ptys[mi0x], 0),
                                       CLASSES[cci0].lk_rets[mi0x])
                    # R89：类接收者读 @classmethod = 绑定静态类对象的函数值。
                    if mi0x >= 0 and CLASSES[cci0].lk_kinds[mi0x] == 2:
                        return classmethod_value_ty(CLASSES[cci0], mi0x)
                    if cls_cattr_owner(CLASSES[cci0], attr) < 0:
                        unsup("attribute ." + attr + " is not a field")
                    return cls_cattr_ty(CLASSES[cci0], attr)
            bt2: str = ty_opt_strip(expr_type(m, env, n.kids[0]))  # R63 B02
            # R89：值类型 struct / ptr[struct] 的字段类型（C 布局表）。
            sb2: str = struct_base_ty(bt2)
            if sb2 != "":
                return struct_field_ty(sb2, attr)
            if bt2 == "tstring.template" or bt2 == "tstring.interpolation":
                return template_member(bt2, attr)[1]
            if bt2 == "complex" and (attr == "real" or attr == "imag"):
                return IR_FLOAT
            # R47 B04：os.uname() 结果对象属性（posix.uname_result；5 个 str 字段）。
            if bt2 == "posix.uname_result":
                if uname_field_idx(attr) < 0:
                    unsup("posix.uname_result has no attribute " + attr)
                return IR_STR
            # R87：time.struct_time 的 tm_* 字段（9 个 int；stage0
            # lower/expr_assign.cpp 的 StructTime 分支同口径）。
            if bt2 == "sys.flags" or bt2 == "sys.float_info":
                return sys_record_ty(bt2, attr)
            if bt2 == IR_STRUCT_TIME:
                if struct_time_field_idx(attr) < 0:
                    unsup("'time.struct_time' object has no attribute '" + attr + "'")
                return IR_INT
            # R87：os.stat_result 的 st_* 字段（10 个 int；stage0
            # lower/expr_assign.cpp 的 StatResult 分支同口径）。
            if bt2 == IR_STAT_RESULT:
                if stat_result_field_idx(attr) < 0:
                    unsup("'os.stat_result' object has no attribute '" + attr + "'")
                return IR_INT
            if ty_is_range_ty(bt2) == 1:
                return range_attr_ty(attr)
            nat_attr: str = natcls_attr_ty(bt2, attr)
            if nat_attr != "":
                return nat_attr
            # R57 R-COV：异常值的内置属性（stage0 lower/expr_assign.cpp）：
            # args → tuple[str, ...]，cause/context → Exception | None。
            if is_exc_value_ty(bt2) == 1:
                if attr == "args":
                    return "tuple[str, ...]"
                if attr == "__cause__" or attr == "__context__":
                    return IR_EXC_OPT
                if attr == "__suppress_context__":
                    return IR_BOOL
                unsup("exception attribute ." + attr)
            # R57 R-COV：type(e) 结果的 __name__（stage0 retype(tv, t_str())）。
            if bt2 == "type":
                if attr == "__name__":
                    return IR_STR
                unsup("type attribute ." + attr)
            # R74 模块链：file 对象属性（stage0 expr_assign 的 TyKind::File 分支；
            # configparser.read_file 的 `src = f.name`）。
            if bt2 == IR_FILE:
                if attr == "closed":
                    return IR_BOOL
                if (attr == "name" or attr == "mode" or attr == "encoding" or
                        attr == "errors"):
                    return IR_STR
                unsup("file attribute ." + attr)
            # R69 B02：unknown 值域（含显式联合）接收者的运行期属性读
            # （stage0 的 pa_dyn_get_attr 路径，结果静态类型 unknown）。
            if ty_union_domain(bt2) == 1:
                return "unknown"
            # R89：内建容器/str 方法的绑定值（xs.append / s.upper 作函数值）。
            bb1: str = builtin_bound_fty(bt2, attr)
            if bb1 != "":
                return bb1
            ci2: int = cls_find(bt2)
            if ci2 < 0:
                # R87：类对象值（type[C]）的属性类型 —— 类属性按声明类解析。
                if bt2[0:5] == "type[":
                    cci2: int = cls_find(bt2[5:len(bt2) - 1])
                    if cci2 >= 0 and cls_cattr_owner(CLASSES[cci2], attr) >= 0:
                        return cls_cattr_ty(CLASSES[cci2], attr)
                # R48：模块类实例属性（property getter 走 vcall；注解字段走布局）。
                pci2: int = pymodcls_by_ty(bt2)
                if pci2 >= 0:
                    return pymodcls_attr_ty(pci2, attr)
                unsup("attribute on " + bt2)
            if cls_lk_find(CLASSES[ci2], "__getattribute__") >= 0:
                override: str = cls_lk_ret(CLASSES[ci2], "__getattribute__")
                return override if override != "" else "unknown"
            fi2: int = cls_field_find(CLASSES[ci2], attr)
            if fi2 < 0:
                # R87：property getter 的返回类型。
                pg2: int = prop_getter_idx(CLASSES[ci2], attr)
                if pg2 >= 0:
                    po2: int = CLASSES[ci2].prop_getter_owners.get(attr, ci2)
                    return CLASSES[po2].method_rets[pg2]
                # R60 cov-class：实例读类属性（窄子集：无派生覆盖/无 COW）。
                if cls_cattr_owner(CLASSES[ci2], attr) >= 0:
                    return cls_cattr_ty(CLASSES[ci2], attr)
                if cls_lk_find(CLASSES[ci2], attr) >= 0:
                    return bound_value_type(CLASSES[ci2], attr)
                hook: str = cls_lk_ret(CLASSES[ci2], "__getattr__")
                return hook if hook != "" else "unknown"
            return CLASSES[ci2].field_tys[fi2]
        if h[0:8] == "UnaryOp(":
            op = head_args(h)
            ot: str = expr_type(m, env, n.kids[0])
            if is_num_ty(ot) == 0:
                ur: str = dunder_unary_ret(dunder_unary_name(op), ot)
                if ur != "":
                    return ur
            if op == "+":
                # stage0 typecheck：一元 + 的结果类型 = 操作数类型（bool→int）。
                if ot == IR_BOOL:
                    return IR_INT
                return ot
            if op == "-":
                # R88：timedelta 的一元负号（stage0 typecheck：结果类型 = timedelta）。
                if natcls_td_ty(ot) == 1:
                    return "timedelta"
                if ot == "complex":
                    return ot
                if ot == "big":
                    return "big"
                if ot == IR_FLOAT:
                    return IR_FLOAT
                if is_fixed_wide_ty(ot) == 1:
                    return ot
                # R67 B02：unknown 的一元负（stage0 expr_ops：结果 unknown，
                # 运行期按标签分派 int / boxed float）。
                if ot == "unknown":
                    return "unknown"
                if ot != IR_INT and ot != IR_BOOL:
                    unsup("unary - on non-int")
                return IR_INT
            if op == "not":
                return IR_BOOL
            if op == "~":
                if ot == "big":
                    return "big"
                if is_fixed_wide_ty(ot) == 1:
                    return ot
                if ot == "unknown":
                    return ot
                if ot != IR_INT and ot != IR_BOOL:
                    unsup("unary ~ on non-int")
                return IR_INT
            unsup("unary op " + op)
        if h[0:7] == "BoolOp(":
            # 值语义 BoolOp：结果类型 = 各操作数的 join（stage0 typecheck
            # expr.cpp 的 BoolOp 分支）：
            #   * 任一侧 big + 其它域 → unknown；float 与 int/bool 混 → unknown
            #     （运行期按选中的值动态分派）；
            #   * 其余逐对 join（int/bool→int、容器同壳逐元素 join、不同域→unknown）。
            t0: str = expr_type(m, env, n.kids[0])
            joined: str = t0
            has_big: int = 0
            has_other: int = 0
            has_float: int = 0
            has_int: int = 0
            if t0 == "big":
                has_big = 1
            else:
                has_other = 1
            if t0 == IR_FLOAT:
                has_float = 1
            if t0 == IR_INT or t0 == IR_BOOL:
                has_int = 1
            i: int = 1
            while i < len(n.kids):
                ti: str = expr_type(m, env, n.kids[i])
                if ti == "big":
                    has_big = 1
                else:
                    has_other = 1
                if ti == IR_FLOAT:
                    has_float = 1
                if ti == IR_INT or ti == IR_BOOL:
                    has_int = 1
                joined = boolop_join_ty(joined, ti)
                i += 1
            if has_big == 1 and has_other == 1:
                return "unknown"
            if has_float == 1 and has_int == 1:
                return "unknown"
            return joined
        unsup("expr bin " + h)
    if k == "CMP":
        if len(n.labels) < 1 or len(n.kids) != len(n.labels) + 1:
            unsup("malformed comparison")
        return IR_BOOL
