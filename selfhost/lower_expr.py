# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_expr.py —— selfhost/lower_expr.py 第 1/2 段（按原行序纯文本切片，无逻辑改动）。
# R68：@dataclass 展开段切到 lower_inherit.py（行限），多继承预扫描逻辑在本段。
# 顺序契约：lower_methodargs.py → lower_inherit.py → lower_expr.py → lower_expr2.py → lower_op.py → lower_call.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

def prescan_classes(m: IrMod, body: list[Node]) -> None:
    dc_expand_module(body)
    # R68 T-COV B05：类体非标准语句按 stage0 口径落到类定义点之后的模块级。
    mi_flatten_class_bodies(body)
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
        if len(st.kids) > 0:
            # R55 cover2：单继承 + 自定义异常类；R68 T-COV B05：多继承基类表
            #（布局基类/MRO/vtable 合并见 lower_inherit.py；super() 仍未建模）。
            kb0: int = 0
            while kb0 < len(st.kids):
                bn0: Node = st.kids[kb0]
                if bn0.kind != "LEAF" or bn0.head[0:5] != "Name(":
                    unsup("class base expression")
                bnm: str = head_args(bn0.head)
                bidx: int = cls_find(bnm)
                if bidx >= 0:
                    bci: Cls = CLASSES[bidx]
                    if bci.is_exc == 1:
                        if bci.rich == 1:
                            unsup("rich exception base " + bnm)
                        ci.is_exc = 1
                        ci.exc_parent = bci.name
                    else:
                        ci.bases.append(bidx)
                elif is_exc_name(bnm) == 1:
                    ci.is_exc = 1
                    ci.exc_parent = bnm
                else:
                    unsup("class base " + bnm + " is not a supported class")
                kb0 += 1
            if len(ci.bases) > 0:
                # base_cid 保持「首个普通基类」的旧口径（初始化链/默认值链用）。
                ci.base_cid = ci.bases[0]
                ci.base_name = CLASSES[ci.base_cid].name
        if len(st.dec_exprs) > 0:
            # R71 B06：类装饰器（运行期类对象当值传给装饰器；应用点 =
            # gen_class_decos，类对象构造之后）。dataclass 装饰器已由
            # dc_expand_module 消解（dec_exprs 清空）。
            ci.dec_nodes = st.dec_exprs
        bs: list[Node] = grp(st, "body:")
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
                    if cls_lit_ty(vals_d[0]) == "":
                        # 非字面量默认值：stage0 ctor 包装体会在**新函数帧**里
                        # 重算表达式（类体求值只服务构造点），那需要 class
                        # 作用域名解析到 unknown 全局 + unknown 运算建模，
                        # 本轮 fail-closed（构造点/类体路径已逐字节）。
                        unsup("field default non-literal value " + ci.name + "." +
                              head_args(tg.head))
                    ci.own_defaults.append(1)
                    ci.own_default_nodes.append(vals_d[0])
                else:
                    ci.own_defaults.append(0)
                    ci.own_default_nodes.append(Node())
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
                # R60 cov-class：双下划线类变量（__slots__ 之类；stage0
                # typecheck/classdef.cpp 同判据）不是类属性，按**模块级语句**
                # 在类定义点求值（无布局语义，接受标记、不建模）。
                if (anm[0:2] == "__" and len(anm) > 3 and
                        anm[len(anm) - 2:len(anm)] == "__" and anm != "__match_args__"):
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
                # R63 T-COV B12：方法形参面扩到完整 ABI（默认值/仅关键字/*args/
                # **kwargs；stage0 method.cpp 的 call_sig 不含 self，绑定在调用点
                # 由 lower_methodargs.meth_bind_args 完成）。
                asy_m: int = b.head.find(" async")
                if len(b.dec_exprs) > 0:
                    unsup("method decorator")
                pn: list[str] = abi_param_names(b)
                if len(pn) < 1:
                    unsup("method without self")
                pt: list[str] = meth_ptlist(ci.name, mn, b, pn, b.dc_synth)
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
                ci.method_slots.append(slot_for(mn))
                ci.method_fidx.append(-1)
                ci.method_meta.append(meth_meta(b))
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
        ci.own_n = len(ci.methods)
        if ci.is_exc == 1 and (len(ci.fields) > 0 or len(ci.methods) > 0):
            # R57 R-COV：富异常（有自有字段/方法）→ 真实例类（stage0
            # is_rich_exception）：走普通类布局 + RaiseInstance/接受实例。
            ci.rich = 1
        if (cls_node_used_list(body, ci.name) == 0 and
                cls_used_as_base(body, ci.name) == 0 and
                cls_val_used_list(body, ci.name) == 0 and
                len(ci.dec_nodes) == 0):
            # R74 模块链：不可达类在 stage0 仍有类定义（ctor 包装 + 类对象 +
            # 类元数据，见实测 IR）——stdlib 里大量「只定义、本模块不构造」的
            # 类（pprint.PrettyPrinter/io.StringIO/queue.LifoQueue/...) 此前
            # 被此 fail-closed 拒绝。发射路径与可达类完全相同（module 导出
            # 符号也照常），因此这里直接接受、继续按普通类降级。
            pass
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
        ci.own_field_n = len(ci.fields)
        if len(ci.mro) > 1:
            # R68：MRO 全部基类的显式+隐式字段名先拼进子类（隐式字段扫描要看
            # 得到继承字段；布局定稿时整体换成基类定稿布局）。
            mi_scan_prefix(ci)
        imp_scan_class(ci, ext)
        i += 1
    # R39 G21：空 list 隐式字段的类型洞使用点回填（单态；多态/无证据 fail-closed），
    # 回填完成后再按 stage0 定型序定稿布局。
    imp_infer_holes(m, body, ext)
    i = 0
    while i < len(CLASSES):
        ci = CLASSES[i]
        imp_layout_class(ci)
        if len(ci.mro) > 1:
            # R68：基类已定稿（定稿序 = 类定义序）：布局基类整块前缀 + 其它
            # 非前缀基类自有字段块 + 本类「显式+隐式」；非布局基类字段移位
            #（需要 adjustor thunk）→ fail-closed。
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
    i = 0
    while i < len(CLASSES):
        cls_build_lk(CLASSES[i])
        i += 1
    i = 0
    while i < len(CLASSES):
        ci = CLASSES[i]
        mi0: int = cls_lk_find(ci, "__init__")
        if mi0 >= 0:
            ci.init_slot = ci.lk_slots[mi0]
            ci.init_pnames = []
            ci.init_ptys = []
            # R63 T-COV B12：构造绑定用的 ABI 元信息（声明类自有方法的 meta）。
            ci.init_meta = CLASSES[ci.lk_owner[mi0]].method_meta[ci.lk_own[mi0]]
            pn0: list[str] = ci.lk_pnames[mi0]
            pt0: list[str] = ci.lk_ptys[mi0]
            k = 1
            while k < len(pt0):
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
    if t == IR_INT or t == IR_BOOL or t == IR_NONE:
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
                return nonlist_slice_ty(bt)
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
            if ty_is_cls(bt) == 1 or pymodcls_is_ty(bt) == 1:
                if iter_m_total(bt, "__getitem__", 1) == 0:
                    unsup("subscript base type " + bt)
                rt0: str = iter_m_ret(bt, "__getitem__")
                if rt0 == "":
                    unsup("subscript base type " + bt)
                return rt0
            # R37 G11：dict 下标读的值类型来自 dict[K, V] 注解。
            if dict_key_ty(bt) != "":
                return dict_val_ty(bt)
            it: str = expr_type(m, env, n.kids[1])
            # R62 T-COV B18：bool 下标是 int 子类型（stage0 index.get 的 coerce
            # bool→int 无指令），与 stage0 同口径放行。
            if it != IR_INT and it != IR_BOOL:
                unsup("subscript index type " + it)
            et: str = container_elem_ty_unk(bt)
            if et == "":
                unsup("subscript base type " + bt)
            return et
        if h[0:11] == "Attribute(.":
            attr: str = h[11:len(h) - 1]
            ci_c: int = cabi_member(n, env, 0)
            if ci_c >= 0:
                return IR_INT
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
                if attr == "stdout" or attr == "stderr" or attr == "stdin":
                    return IR_FILE
                unsup("sys." + attr)
            if is_time_mod(n.kids[0]) == 1:
                unsup("time." + attr)
            # R60 cov-class：类名接收者（`C.x`）在降级期分流，类名不是可求值
            # 的值（stage0 is_class_receiver 同口径）。
            rc0: Node = n.kids[0]
            if rc0.kind == "LEAF" and rc0.head[0:5] == "Name(":
                cn0: str = head_args(rc0.head)
                cci0: int = cls_find(cn0)
                if cci0 >= 0:
                    if cls_cattr_owner(CLASSES[cci0], attr) < 0:
                        unsup("attribute ." + attr + " is not a field")
                    return cls_cattr_ty(CLASSES[cci0], attr)
            bt2: str = ty_opt_strip(expr_type(m, env, n.kids[0]))  # R63 B02
            # R47 B04：os.uname() 结果对象属性（posix.uname_result；5 个 str 字段）。
            if bt2 == "posix.uname_result":
                if uname_field_idx(attr) < 0:
                    unsup("posix.uname_result has no attribute " + attr)
                return IR_STR
            if ty_is_range_ty(bt2) == 1:
                return range_attr_ty(attr)
            nat_attr: str = natcls_attr_ty(bt2, attr)
            if nat_attr != "":
                return nat_attr
            # R57 R-COV：异常值的内置属性（stage0 lower/expr_assign.cpp）：
            # args → tuple[str, ...]（变长），__cause__ → Exception | None。
            if is_exc_value_ty(bt2) == 1:
                if attr == "args":
                    return "tuple[str, ...]"
                if attr == "__cause__":
                    return IR_EXC_OPT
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
            ci2: int = cls_find(bt2)
            if ci2 < 0:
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
                # R60 cov-class：实例读类属性（窄子集：无派生覆盖/无 COW）。
                if cls_cattr_owner(CLASSES[ci2], attr) >= 0:
                    return cls_cattr_ty(CLASSES[ci2], attr)
                if cls_lk_find(CLASSES[ci2], attr) >= 0:
                    unsup("instance method as value: " + attr)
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
        if len(n.labels) != 1 or len(n.kids) != 2:
            unsup("chained comparison")
        return IR_BOOL
    if k == "CALL":
        fk: list[Node] = grp(n, "func:")
        if len(fk) != 1:
            unsup("call func shape")
        fn0: Node = fk[0]
        if fn0.kind == "BIN" and fn0.head[0:11] == "Attribute(.":
            cf_c: int = cabi_member(fn0, env, 1)
            if cf_c >= 0:
                return cabi_type(CABI_SIGS[cf_c][0])
            # R60 T-COV B04：itertools.chain.from_iterable（语法形态特判；先于
            # asyncio/natcls 的成员解析，避免对中间 Attribute 求类型）。
            if it_is_fromiter(fn0) == 1:
                return it_fromiter_ret(m, env, n)
            # R74 模块链：super().<m>(...) 的结果类型 = 基类实现的返回类型。
            if is_super_receiver(fn0.kids[0]) == 1:
                # expr_type 无当前函数上下文（基类查找要 f.param_ty）——语句位置
                # 的结果类型不影响发射，按 unknown 放行（降级在 gen 侧按基类直调）。
                return "unknown"
            asyrt: str = asyncio_attr_ret(m, env, n)
            if asyrt != "":
                return asyrt
            nck2: str = natcls_callee_ret(m, env, n, fn0)
            if nck2 != "":
                return nck2
            # R45 网关：native 模块成员调用（math.sqrt/os.path.exists/...）。

            tcall: str = type_attr_call_ty(m, env, fn0, n)
            if tcall != "":
                return tcall
            mv: int = mod_resolve_attr(fn0)
            if mv == 1:
                if MOD_RES_M[0] == "json":
                    return json_ret(m, env, n, MOD_RES_N[0])
                rty: str = mod_fn_ret_ty(MOD_RES_M[0], MOD_RES_N[0])
                if rty == "":
                    if MOD_RES_M[0] == "os.path" and MOD_RES_N[0] == "join":
                        return IR_STR
                    srty: str = mod_special_ret_ty(m, env, n, MOD_RES_M[0], MOD_RES_N[0])
                    if srty != "": return srty
                    unsup("import " + MOD_RES_M[0] + " member " +
                          MOD_RES_N[0] + " 不可调用")
                return rty
            if mv == 2:
                unsup("import " + MOD_RES_M[0] + " member " + MOD_RES_N[0] +
                      " (模块成员表未建模)")
            # R46：纯 Python stdlib 源模块成员调用。
            pv2: int = pymod_attr_resolve(fn0)
            if pv2 == 1:
                return pymod_ret_ty_text(PY_RES_M[0], PY_RES_N[0])
            if pv2 == 2:
                unsup("import " + PY_RES_M[0] + " member " + PY_RES_N[0] +
                      " 不可调用 (常量)")
            if pv2 == 3:
                unsup("import " + PY_RES_M[0] + " member " + PY_RES_N[0] +
                      " (模块成员表未建模)")
            if pv2 == 4:
                # R48：模块类构造表达式静态类型 = 类名（stage0 mk_class）。
                return PY_RES_N[0]
            if pv2 == 5:
                # R60 T-COV B04：itertools 原生成员（结果类型按实参特化）。
                return it_call_ret(m, env, n, PY_RES_N[0])
            attr0: str = method_attr_name(fn0)
            if is_sys_mod(fn0.kids[0]) == 1:
                if attr0 == "exit":
                    return IR_NONE
                unsup("sys." + attr0 + "()")
            if is_time_mod(fn0.kids[0]) == 1:
                if attr0 == "perf_counter":
                    return IR_FLOAT
                unsup("time." + attr0 + "()")
            bty0: str = ty_opt_strip(expr_type(m, env, fn0.kids[0]))  # R63 B02
            if bty0[0:5] == "chan[":
                if attr0 == "send":
                    return IR_NONE
                if attr0 == "recv":
                    return bty0[5:len(bty0) - 1]
                unsup("channel method " + attr0)
            # R71 B06：类对象值接收者（type[C]）按类接收者取方法返回类型。
            if bty0[0:5] == "type[" and len(bty0) > 6 and bty0[len(bty0) - 1] == "]":
                bty0 = bty0[5:len(bty0) - 1]
            if bty0 == IR_FILE:
                if attr0 == "write":
                    return IR_INT
                # R38 G8：read/readline 返回新串；close/flush 返回 None。
                if attr0 == "read" or attr0 == "readline":
                    return IR_STR
                # R62 T-COV B05：file.readlines(hint) → list[str]。
                if attr0 == "readlines":
                    return "list[str]"
                if attr0 == "close" or attr0 == "flush":
                    return IR_NONE
                # R77 文件方法余项（返回类型与 lower_call.gen_file_misc 对齐）：
                # tell/fileno/seek/truncate -> int；isatty/readable/writable/
                # seekable -> bool；writelines -> None。
                if (attr0 == "tell" or attr0 == "fileno" or attr0 == "seek" or
                        attr0 == "truncate"):
                    return IR_INT
                if (attr0 == "isatty" or attr0 == "readable" or attr0 == "writable" or
                        attr0 == "seekable"):
                    return IR_BOOL
                if attr0 == "writelines":
                    return IR_NONE
                unsup("file method ." + attr0)
            if bty0 == "bytes" and attr0 == "decode":
                return IR_STR
            if bty0 == "bytes":
                return bytes_method_ret_ty(attr0)
            if bty0 == IR_STR and attr0 == "encode":
                return "bytes"
            if dict_key_ty(bty0) != "" and attr0 == "get":
                return dict_get_ty(m, env, n, bty0)
            if ty_is_set_ty(bty0) == 1 and (attr0 == "union" or attr0 == "intersection" or
                    attr0 == "difference" or attr0 == "symmetric_difference"):
                sd1: list[Node] = maybe_grp(n, "args:")
                if len(sd1) != 1:
                    unsup("set method " + attr0 + " argument count")
                return set_expr_join_ty(bty0, expr_type(m, env, sd1[0]))
            ci0: int = cls_find(bty0)
            if ci0 >= 0:
                mi0: int = cls_lk_find(CLASSES[ci0], attr0)
                if mi0 < 0:
                    unsup("class method ." + attr0)
                return CLASSES[ci0].lk_rets[mi0]
            pci0: int = pymodcls_by_ty(bty0)
            if pci0 >= 0:
                prt: str = pymodcls_method_ret(pci0, attr0)
                if prt == "":
                    unsup("module class " + bty0 + "." + attr0 +
                          " return type not annotated (inference not modeled)")
                return prt
            nret_m: str = natcls_meth_ret_ty(bty0, attr0)
            if nret_m != "":
                return nret_m
            if generator_elem_ty(bty0) != "":
                return gen_method_ret_ty2(attr0, bty0)
            return method_ret_ty(m, env, attr0, bty0)
        # R60 cov-class：类泛型下标构造 `C[int](...)` 的静态类型 = C（擦除）。
        if fn0.kind == "BIN" and fn0.head == "Subscript" and len(fn0.kids) == 2:
            if fn0.kids[0].kind == "LEAF" and fn0.kids[0].head[0:5] == "Name(":
                gcn0: str = head_args(fn0.kids[0].head)
                if cls_find(gcn0) >= 0:
                    return gcn0
        if fn0.kind == "LEAF" and fn0.head[0:5] == "Name(":
            cnm: str = head_args(fn0.head)
            if cls_find(cnm) >= 0:
                return cnm
            # R71 B06：类对象值当构造器（静态类型 type[C]）的构造结果类型 = C。
            cvt0: str = class_val_ty(m, env, fn0)
            if cvt0 != "":
                return cvt0[5:len(cvt0) - 1]
            # R45 网关：from <native> import <fn> 之后的名字调用。
            if mod_resolve_call_name(cnm) == 1:
                # R59 B07：from-import 绑定名调用的结果类型（asyncio 成员走
                # asyncio_call 规则，其余走 native 成员表）。
                nrt: str = mod_res_call_ret(m, env, n, MOD_RES_M[0], MOD_RES_N[0])
                if nrt == "":
                    if MOD_RES_M[0] == "os.path" and MOD_RES_N[0] == "join":
                        return IR_STR
                    unsup("import " + MOD_RES_M[0] + " member " +
                          MOD_RES_N[0] + " 不可调用")
                return nrt
            nimp: str = natcls_imp_call_ty(m, env, n, cnm)
            if nimp != "":
                return nimp
            # R60 T-COV B04：from itertools import <原生成员> 之后的名字调用。
            itr0: str = it_imp_call_ret(m, env, n, cnm)
            if itr0 != "":
                return itr0
            # R49：from <纯 Python 模块> import 成员之后的名字调用。
            frt_i: int = pymod_from_row(cnm)
            if frt_i >= 0:
                frt: str = pymod_from_ret(cnm)
                if frt == "":
                    unsup("from-import " + cnm + " 不可调用")
                return frt
            # R49：issubclass 常量折叠 → bool。
            if cnm == "issubclass":
                return IR_BOOL
            if cnm == "range" and value_func_ty(m, env, cnm) == "":
                return range_call_ty(m, env, n)
            if cnm == "type":
                # R57 R-COV / R73 B13：type(x) → type（TyKind::TypeObj，IR 文本 "type"）。
                # 值面（异常值运行期类名 / 非异常值 const 类型名）由 lower_call 分派。
                tb0: list[Node] = maybe_grp(n, "args:")
                if len(tb0) != 1:
                    unsup("type argument count")
                return "type"
            if cnm == "make_chan" or cnm == "join" or cnm == "sleep":
                if env.find(cnm) < 0 and gfind(m, cnm) < 0 and fn_find(m, cnm) <= 0:
                    if cnm == "make_chan":
                        return vt_chan_ty(n)
                    return IR_NONE
            if cnm == "print":
                return IR_NONE
            if cnm == "len" or cnm == "len_bytes":
                return IR_INT
            if cnm == "int":
                ib0: list[Node] = maybe_grp(n, "args:")
                if len(ib0) == 1 and expr_type(m, env, ib0[0]) == "big":
                    return "big"
                return IR_INT
            if cnm == "float":
                return IR_FLOAT
            if cnm == "bool":
                # R60 cov-set：bool(x) 的静态结果类型（实现见 lower_builtin2）。
                return IR_BOOL
            if cnm == "cast_u64":
                return "u64"
            # R39 G1：cast_i64 是 cast_u64 的符号版（同宽重解释/截断），结果 IR 类型恒 int。
            if cnm == "cast_i64":
                return IR_INT
            if cnm == "bytes":
                return "bytes"
            if cnm == "pow":
                # R56 covunk：内建 pow 的静态结果类型（实现见 lower_for_cls）。
                return builtin_pow_ret_ty(m, env, n)
            if cnm == "abs":
                ab0: list[Node] = maybe_grp(n, "args:")
                if len(ab0) != 1:
                    unsup("abs argument count")
                abs_ty: str = expr_type(m, env, ab0[0])
                abs_ret: str = dunder_unary_ret("__abs__", abs_ty)
                if abs_ret != "":
                    return abs_ret
                if abs_ty == IR_FLOAT or abs_ty == "big":
                    return abs_ty
                return IR_INT
            if cnm == "round":
                rb0: list[Node] = maybe_grp(n, "args:")
                if len(rb0) == 0 or len(rb0) > 2:
                    unsup("round argument count")
                rt0: str = expr_type(m, env, rb0[0])
                if rt0 == "big":
                    # R56 covunk：round(big, n) → big（pa_big_round）。
                    return "big"
                if rt0 == IR_INT or rt0 == IR_BOOL:
                    # R56 covunk：round(int[, n]) → int（pa_round_i64 / 1 参恒等）。
                    return IR_INT
                if rt0 != IR_FLOAT:
                    unsup("round on non-float")
                if len(rb0) == 1:
                    return IR_INT
                return IR_FLOAT
            if cnm == "str":
                return IR_STR
            if cnm == "sum":
                # R73 B13：sum(iterable[, start]) 的静态结果类型
                # （stage0 typecheck builtin.cpp；实现见 lower_builtin3）。
                return sum_builtin_ret_ty(m, env, n)
            if cnm == "sorted":
                sd0: list[Node] = maybe_grp(n, "args:")
                if len(sd0) != 1:
                    unsup("sorted argument count")
                std0: str = sorted_input_ty(m, env, sd0[0])
                # R73 B13：sorted(str) → list[str]、sorted(unknown) → list[unknown]
                #（stage0 seq_as_list 的物化口径；元素洞在运行时按 unknown 比较）。
                if std0 == "unknown":
                    return "list[unknown]"
                if std0 == IR_STR:
                    return "list[str]"
                # R56 covunk：sorted 的结果类型 = 实参列表类型（元素 kind 按
                # sorted_kind_ty 补第 2 实参）。
                # R62 T-COV B17：tuple 入参（运行期同表示）结果类型 list[元素]。
                if ty_is_list_ty(std0) == 0:
                    return sk_sort_seq_ret(std0)
                if sorted_kind_ty(std0) < 0:
                    unsup("sorted on " + std0)
                return std0
            if cnm == "repr":
                return IR_STR
            if cnm == "format":
                return IR_STR
            if cnm == "ord":
                return IR_INT
            if cnm == "chr":
                return IR_STR
            # R38 G8：open() 返回 file 堆对象（stage0 t_file()）。
            if cnm == "open":
                return IR_FILE
            # R39：list(x) 静态结果类型（空表 = list[unknown] → fail-closed）。
            if cnm == "list":
                lb0: list[Node] = maybe_grp(n, "args:")
                if len(lb0) == 0:
                    unsup("list() 空表（stage0 结果类型 list[unknown]）未建模")
                if len(lb0) != 1:
                    unsup("list argument count")
                lt0: str = expr_type(m, env, lb0[0])
                if lt0 == IR_STR:
                    return "list[str]"
                if ty_is_list_ty(lt0) == 1:
                    return lt0
                if ty_is_range_ty(lt0) == 1:
                    return "list[int]"
                # R62 T-COV B05：list(bytes) → list[int]（pa_bytes_to_list）。
                if lt0 == "bytes":
                    return "list[int]"
                if ty_is_set_ty(lt0) == 1: return set_to_list_ty(lt0)
                # R74 模块链：list(unknown) 静态类型 = list[unknown]（stage0 tc 同）。
                if lt0 == "unknown":
                    return "list[unknown]"
                if lt0 == "collections.deque":
                # R60 B04：list(deque) 的 tc 类型是 list[unknown]（IR 侧 vreg 文本 list[int]）。
                    return "list[unknown]"
                # R52 cover1：list(类实例) 且 __iter__ 返回生成器 → list[元素]。
                uct0: str = user_iter_list_ty(lt0)
                if uct0 != "":
                    return uct0
                if generator_elem_ty(lt0) != "": return "list[" + generator_elem_ty(lt0) + "]"
                unsup("list(" + lt0 + ")")
            # R57 T-COV：dict()/dict(d) 与 divmod 的静态结果类型（实现见 lower_op）。
            if cnm == "dict":
                return builtin_dict_ty(m, env, n)
            if cnm == "isinstance":
                return IR_BOOL
            if cnm == "divmod":
                return builtin_divmod_ty(m, env, n)
            # R50：iter(x)/next(x) 的静态结果类型（类实例走 __iter__/__next__）。
            if cnm == "iter":
                ai: list[Node] = maybe_grp(n, "args:")
                if len(ai) != 1:
                    unsup("iter argument count")
                it0: str = expr_type(m, env, ai[0])
                if ty_is_cls(it0) == 1 or pymodcls_is_ty(it0) == 1:
                    if iter_m_total(it0, "__iter__", 0) == 0:
                        unsup("iter() of " + it0)
                    return iter_m_ret(it0, "__iter__")
                if (it0 == IR_STR or ty_is_list_ty(it0) == 1 or
                        ty_is_tuple_ty(it0) == 1 or ty_is_dict_ty(it0) == 1 or
                        it0 == "bytes" or it0 == "unknown"):
                    return it0
                unsup("iter() of " + it0)
            if cnm == "next":
                ai2: list[Node] = maybe_grp(n, "args:")
                if len(ai2) != 1:
                    unsup("next argument count")
                it1: str = expr_type(m, env, ai2[0])
                if generator_elem_ty(it1) != "": return generator_elem_ty(it1)
                if ty_is_cls(it1) == 1 or pymodcls_is_ty(it1) == 1:
                    if iter_m_total(it1, "__next__", 0) == 0:
                        unsup("next() on " + it1)
                    # next() 的**表达式**静态类型是 unknown（stage0 typecheck 口径；
                    # 实测 print(next(c)) 走 pa_print_any，而 vcall 本身按 __next__
                    # 返回类型 int 发射）。
                    return "unknown"
                unsup("next() on " + it1)
            # R57 R-COV：函数值间接调用的结果类型。R60：生成器函数名直接调用
            # 用第一阶段返回类型快照（stage0 typecheck 两阶段口径）。
            fi_g: int = fn_find(m, cnm)
            if fi_g > 0 and m.fn_gen[fi_g - 1] == 1 and env.find(cnm) < 0:
                return m.fn_call_rets[fi_g - 1]
            vfty: str = value_func_ty(m, env, cnm)
            if vfty != "":
                fparts: list[str] = ty_func_parts(vfty)
                if len(fparts) < 1:
                    unsup("call of non-function value " + cnm)
                return fparts[len(fparts) - 1]
            fi: int = fn_find(m, cnm)
            # R49：模块类实例调用 r()（__call__）的静态结果类型 = 推断出的
            # __call__ 返回类型（与 lower_call 的实例调用降级同口径）。
            if env.find(cnm) >= 0 or gfind(m, cnm) >= 0:
                pci_c: int = pymodcls_by_ty(expr_type(m, env, fn0))
                if pci_c >= 0:
                    row_c: int = pymodcls_method_row(pci_c, "__call__")
                    if row_c >= 0:
                        if PM_M_RET[row_c] != "":
                            return PM_M_RET[row_c]
            if fi > 0:
                # R60：调用点类型用第一阶段快照（stage0 typecheck 口径）。
                return m.fn_call_rets[fi - 1]
            # R59 T-COV cov-unk：静态类型 unknown 的函数值（回调/装饰器形参）
            # 动态调用，结果类型 unknown（stage0 lower_call 的 !info 通用路径）。
            if name_val_ty(m, env, cnm) == "unknown":
                return "unknown"
            # R60 cov-exc2：内建异常值构造表达式的静态类型 = 异常名
            #（stage0 typecheck 的 mk_exception(name)）。
            if is_exc_name(cnm) == 1:
                return cnm
            return builtin_misc_ty(m, env, n, cnm)
        return indirect_call_ty(m, env, n, fn0)
    if k == "SEQ" and n.head == "List":
        # 与 gen_expr 保持一致；无上下文的 [] 不能给外层容器提供 int 证据。
        if len(n.kids) == 0:
            if m.expect[0:5] == "list[":
                return m.expect
            return "list[unknown]"
        return "list[" + list_elem_ty(m, env, n) + "]"
    if k == "SEQ" and n.head == "Tuple":
        # R37：tuple 字面量的推导类型（前端 ("文本", 下标) 返回）。
        if len(n.kids) == 0:
            # R60 cov-set：空 tuple 字面量的 typecheck 类型恒为 tuple[]（注解
            # want 由 AnnAssign 的 typed-literal 路径按目标类型构造，见 lower_mod）。
            return "tuple[]"
        txt: str = "tuple["
        i5: int = 0
        while i5 < len(n.kids):
            if i5 > 0:
                txt += ", "
            txt += expr_type(m, env, n.kids[i5])
            i5 += 1
        return txt + "]"
    if k == "SEQ" and n.head == "JoinedStr":
        return IR_STR
    if k == "SEQ" and n.head == "Set":
        # R60 cov-set：set 字面量静态类型（元素 join；实现见 lower_set.py）。
        return set_literal_ty(m, env, n)
    if k == "LABELED" and n.head == "IfExp":
        return ifexp_join(expr_type(m, env, grp(n, "body:")[0]),
                          expr_type(m, env, grp(n, "orelse:")[0]))
    if k == "LABELED" and n.head == "Dict":
        return dict_literal_ty(m, env, n)
    if k == "LC" or k == "SCGE" or k == "DCMP":
        return comp_expr_ty(m, env, n)
    unsup("expression kind " + k)
    return ""

# ── 表达式降级（返回 vreg）────────────────────────────────────────────
def is_u64_const_leaf(n: Node) -> int:
    # stage0 typecheck 把「big 上下文里的 u64 大字面量」改写成 CK::Big
    # （十进制按无符号值；位模式当 i64 会带负号）。
    if n.kind != "LEAF" or n.head[0:9] != "Constant(":
        return 0
    inner: str = const_inner(n.head)
    if len(inner) > 3 and inner[len(inner) - 3:] == "u64":
        return 1
    return 0
def gen_big_ann_value(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # AnnAssign 的 big 标注走 stage0 语法层脱糖（desugar fold_big_ann）：
    #   * 整型字面量 → Constant(big <正十进制>)；
    #   * 负字面量 → UnaryOp(- Constant(big <绝对值>))（再走 pa_big_neg）；
    #   * 正号字面量 → Constant(big <正十进制>)（折叠后无 UnaryOp）。
    if is_int_const_leaf(n) == 1:
        return e_const_big(m, f, big_norm_dec(const_inner(n.head)))
    if is_u64_const_leaf(n) == 1:
        # u64 大字面量在 big 标注下按无符号值改写为 CK::Big。
        return e_const_big(m, f, big_norm_dec(const_inner(n.head)))
    if n.kind == 'BIN' and n.head[0:8] == 'UnaryOp(' and len(n.kids) == 1 and is_int_const_leaf(n.kids[0]) == 1:
        op: str = head_args(n.head)
