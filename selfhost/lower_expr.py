# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_expr.py —— selfhost/lower_expr.py 第 1/2 段（按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_expr.py → lower_expr2.py → lower_op.py → lower_call.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# ── R41 G21：@dataclass 编译期展开（canonical 输入是裸 AST，无 desugar 遍）──────
# stage0 在 typecheck 阶段（src/typecheck/dataclass.cpp expand_dataclass）按字段注解
# 合成 __init__/__repr__/__eq__ 注入类体。本 lowering 只合成 __init__（构造语义）：
#   * __repr__/__eq__ 依赖 repr(int)/isinstance（本子集未建模，不合成；编译器段的两个
#     @dataclass 从不 repr/== 比较 → 语义不受影响；负结论：不是完整 dataclass 语义）；
#   * 字段默认值 / field(...) / frozen 等选项 / 继承 / 多装饰器 / 带参装饰器
#     → fail-closed（prescan 的既有报错路径）。
def dc_dec_head(d: Node) -> str:
    # 装饰器表达式 -> 被装饰对象名（仅裸名与点号形态；其它返回 ""）。
    h: str = d.head
    if d.kind == "LEAF" and h[0:5] == "Name(":
        return head_args(h)
    if d.kind == "BIN" and h[0:11] == "Attribute(.":
        b: Node = d.kids[0]
        if b.kind == "LEAF" and b.head[0:5] == "Name(":
            return head_args(b.head) + "." + h[11:len(h) - 1]
    return ""


def dc_is_dataclass_dec(d: Node) -> int:
    n: str = dc_dec_head(d)
    if n == "dataclass" or n == "dataclasses.dataclass":
        return 1
    return 0


def dc_is_dc_import(n: Node) -> int:
    # `from dataclasses import dataclass`（仅裸名）：编译期展开后无运行期含义。
    if n.kind != "LEAF" or n.head != "ImportFrom(dataclasses)":
        return 0
    if len(n.labels) != 1:
        return 0
    if n.labels[0] != "dataclass":
        return 0
    return 1


def dc_module_has_dataclass(body: list[Node]) -> int:
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if st.kind == "CLASSDEF":
            j: int = 0
            while j < len(st.dec_exprs):
                if dc_is_dataclass_dec(st.dec_exprs[j]) == 1:
                    return 1
                j += 1
        i += 1
    return 0


def dc_init_node(st: Node, bs: list[Node]) -> Node:
    # 合成 __init__(self, f1: T1, ...) 体 = self.f1 = f1 ...（字段声明序）。
    fn: Node = new_node("FUNCDEF", "FunctionDef(__init__)")
    fn.line = st.line
    fn.args_info.append(make_arg("self", "arg"))
    fn.pannot.append(Node())
    fnames: list[str] = []
    anns: list[Node] = []
    j: int = 0
    while j < len(bs):
        b: Node = bs[j]
        if b.kind == "LABELED" and b.head == "AnnAssign":
            tg: Node = grp(b, "target:")[0]
            if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
                unsup("dataclass field target")
            fnames.append(head_args(tg.head))
            anns.append(grp(b, "annotation:")[0])
        j += 1
    k: int = 0
    while k < len(fnames):
        a: ArgRec = make_arg(fnames[k], "arg")
        a.ann = anns[k]
        fn.args_info.append(a)
        fn.pannot.append(anns[k])
        k += 1
    fn.params = format_params(fn.args_info)
    one_group(fn, "returns:", new_node("LEAF", "Constant(None)"))
    body2: list[Node] = []
    k = 0
    while k < len(fnames):
        an: Node = new_node("LABELED", "Assign")
        an.line = st.line
        tg2: Node = new_node("BIN", "Attribute(." + fnames[k] + ")")
        tg2.kids.append(new_node("LEAF", "Name(self)"))
        one_group(an, "target:", tg2)
        one_group(an, "value:", new_node("LEAF", "Name(" + fnames[k] + ")"))
        body2.append(an)
        k += 1
    if len(body2) == 0:
        ps: Node = new_node("LEAF", "Pass")
        ps.line = st.line
        body2.append(ps)
    add_group(fn, "body:", body2)
    return fn


def dc_expand_class(st: Node) -> None:
    if len(st.kids) > 0:
        unsup("dataclass inheritance")
    bs: list[Node] = grp(st, "body:")
    has_init: int = 0
    j: int = 0
    while j < len(bs):
        b: Node = bs[j]
        if b.kind == "FUNCDEF" and head_args(b.head) == "__init__":
            has_init = 1
        j += 1
    if has_init == 0:
        bs.append(dc_init_node(st, bs))
    # 装饰器已消解：prescan 的「class decorator」fail-closed 只保留给其它装饰器。
    st.dec_exprs = []
    st.decorators = []


def dc_expand_module(body: list[Node]) -> None:
    # 只在模块确有 @dataclass 时消解 dataclasses from-import（避免把普通
    # from-import 的 fail-closed 放宽）；随后按声明序展开每个 @dataclass 类。
    if dc_module_has_dataclass(body) == 0:
        return
    i: int = 0
    while i < len(body):
        st: Node = body[i]
        if dc_is_dc_import(st) == 1:
            body.pop(i)
            continue
        if st.kind == "CLASSDEF" and len(st.dec_exprs) == 1 and dc_is_dataclass_dec(st.dec_exprs[0]) == 1:
            dc_expand_class(st)
        i += 1


def prescan_classes(body: list[Node]) -> None:
    dc_expand_module(body)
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
            # R55 cover2：单继承 + 自定义异常类（多继承仍未建模，fail-closed）。
            if len(st.kids) > 1:
                unsup("multiple inheritance")
            bn0: Node = st.kids[0]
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
                    ci.base_cid = bidx
                    ci.base_name = bnm
            elif is_exc_name(bnm) == 1:
                ci.is_exc = 1
                ci.exc_parent = bnm
            else:
                unsup("class base " + bnm + " is not a supported class")
        if len(st.dec_exprs) > 0:
            unsup("class decorator")
        bs: list[Node] = grp(st, "body:")
        j = 0
        while j < len(bs):
            b: Node = bs[j]
            if b.kind == "LABELED" and b.head == "AnnAssign":
                if len(maybe_grp(b, "value:")) > 0:
                    unsup("field default value")
                tg: Node = grp(b, "target:")[0]
                if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
                    unsup("field target")
                fname: str = head_args(tg.head)
                fty: str = cls_ann_ty(grp(b, "annotation:")[0],
                                      "field " + ci.name + "." + fname)
                ci.fields.append(fname)
                ci.field_tys.append(fty)
            elif b.kind == "FUNCDEF":
                mn: str = head_args(b.head)
                if len(b.defaults) > 0 or len(b.kw_defaults) > 0:
                    unsup("method default parameter value")
                if b.head.find(" async") >= 0:
                    unsup("async method")
                if len(b.dec_exprs) > 0:
                    unsup("method decorator")
                pn: list[str] = arg_pos_params(b)
                if len(pn) < 1:
                    unsup("method without self")
                pt: list[str] = []
                k: int = 0
                while k < len(b.args_info):
                    a: ArgRec = b.args_info[k]
                    if k == 0:
                        pt.append(ci.name)
                    else:
                        pt.append(cls_ann_ty(a.ann, "param " + ci.name + "." +
                                             mn + "." + pn[k]))
                    k += 1
                rt: str = ret_ty(b)
                if rt != IR_NONE and sup_ty(rt) == 0:
                    unsup("method return type " + rt + " (" + ci.name + "." + mn + ")")
                ci.methods.append(mn)
                ci.method_defs.append(b)
                ci.method_pnames.append(pn)
                ci.method_ptys.append(pt)
                ci.method_rets.append(rt)
                ci.method_slots.append(slot_for(mn))
                ci.method_fidx.append(-1)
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
            unsup("rich exception class " + ci.name)
        if (cls_node_used_list(body, ci.name) == 0 and
                cls_used_as_base(body, ci.name) == 0):
            unsup("class " + ci.name + " is never constructed (need_class_obj 未建模)")
        CLASSES.append(ci)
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
        if ci.base_cid >= 0:
            bcl: Cls = CLASSES[ci.base_cid]
            ci.pre_field_n = len(bcl.fields) + len(bcl.imp_names)
            nf: list[str] = []
            nft: list[str] = []
            k: int = 0
            while k < len(bcl.fields):
                nf.append(bcl.fields[k])
                nft.append(bcl.field_tys[k])
                k += 1
            # 基类的隐式字段在这一轮还没发到 fields 里（imp_layout 在 infer_holes
            # 之后）；先把名字拼进子类，让子类方法里写 self.<继承隐式字段> 不被
            # 误判成新字段。布局定稿时会整体换成基类定稿布局。
            k = 0
            while k < len(bcl.imp_names):
                nf.append(bcl.imp_names[k])
                nft.append(bcl.imp_tys[k])
                k += 1
            k = 0
            while k < len(ci.fields):
                nf.append(ci.fields[k])
                nft.append(ci.field_tys[k])
                k += 1
            ci.fields = nf
            ci.field_tys = nft
        imp_scan_class(ci, ext)
        i += 1
    # R39 G21：空 list 隐式字段的类型洞使用点回填（单态；多态/无证据 fail-closed），
    # 回填完成后再按 stage0 定型序定稿布局。
    imp_infer_holes(body, ext)
    i = 0
    while i < len(CLASSES):
        ci = CLASSES[i]
        imp_layout_class(ci)
        if ci.base_cid >= 0:
            # 基类已定稿（定稿序 = 类定义序）：完整基类布局（显式+隐式）作前缀，
            # 接本类「显式字段 + 隐式字段」（剥掉扫描期拼的显式前缀）。
            bcl2: Cls = CLASSES[ci.base_cid]
            nf: list[str] = []
            nft: list[str] = []
            k: int = 0
            while k < len(bcl2.fields):
                nf.append(bcl2.fields[k])
                nft.append(bcl2.field_tys[k])
                k += 1
            k = ci.pre_field_n
            while k < len(ci.fields):
                nf.append(ci.fields[k])
                nft.append(ci.field_tys[k])
                k += 1
            ci.fields = nf
            ci.field_tys = nft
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
        k = CLASSES[i].base_cid
        while k >= 0:
            j = 0
            while j < len(SEALED_CIDS):
                if SEALED_CIDS[j] == k:
                    SEALED_CIDS.pop(j)
                    break
                j += 1
            k = CLASSES[k].base_cid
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
    # list 字面量的元素类型：int/bool 归一为 int，出现 float 则整体 float
    # （stage0 的 usual arithmetic conversions）；str 与数值混用 typecheck 已拒。
    et: str = IR_INT
    if len(n.kids) > 0:
        et = expr_type(m, env, n.kids[0])
        if et != IR_INT and et != IR_STR and et != IR_BOOL and et != IR_FLOAT:
            # R37：list[类] / list[dict[...]] 字面量（前端 [kid] / [d]）。
            if ty_is_cls(et) != 1 and ty_is_list_ty(et) != 1 and ty_is_dict_ty(et) != 1 and ty_is_tuple_ty(et) != 1:
                unsup("list literal element type " + et)
    i: int = 0
    while i < len(n.kids):
        ti: str = expr_type(m, env, n.kids[i])
        if ti != et:
            if et == IR_FLOAT or ti == IR_FLOAT:
                if et == IR_BOOL or ti == IR_BOOL:
                    unsup("list literal bool/float mix")
                et = IR_FLOAT
            elif (et == IR_INT and ti == IR_BOOL) or (et == IR_BOOL and ti == IR_INT):
                et = IR_INT
            else:
                unsup("list literal element type mismatch")
        i += 1
    return et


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
    if t == IR_INT or t == IR_BOOL:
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
    if t == "unknown":
        return 2
    return 0


def dict_literal_ty(m: IrMod, env: Env, n: Node) -> str:
    # dict 字面量的静态类型：空 dict 取期望类型（注解），非空按首元素推断。
    ks: list[Node] = grp_all(n, "key:")
    vs: list[Node] = grp_all(n, "value:")
    if len(ks) == 0:
        if m.expect[0:5] == "dict[":
            return m.expect
        # R47：无上下文的空 dict 字面量，stage0 推导类型是
        # dict[unknown, unknown]（pa_dict_new(3, 2, 2, -1, -1) 同形）。
        return "dict[unknown, unknown]"
    kt: str = expr_type(m, env, ks[0])
    vt: str = expr_type(m, env, vs[0])
    if kt == IR_BOOL:
        kt = IR_INT
    if vt == IR_BOOL:
        vt = IR_INT
    if kt != IR_STR and kt != IR_INT:
        unsup("dict key type " + kt)
    # R38 heapval：值面放宽到堆类型（dict[str, 类] / list[...] / dict[...]）。
    # 元素表达式本身仍由 gen_expr fail-closed。
    if vt != IR_INT and vt != IR_STR and vt != IR_FLOAT and is_heap(vt) == 0:
        unsup("dict value type " + vt)
    return "dict[" + kt + ", " + vt + "]"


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
    if k == "LEAF":
        h: str = n.head
        if h[0:5] == "Name(":
            nm: str = head_args(h)
            if nm == "True" or nm == "False":
                return IR_BOOL
            vi: int = env.find(nm)
            if vi >= 0:
                return env.tys[vi]
            gi: int = gfind(m, nm)
            if gi >= 0:
                return m.globals_t[gi]
            unsup("unknown name " + nm)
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
        if h[0:6] == "BinOp(":
            op: str = head_args(h)
            lt: str = expr_type(m, env, n.kids[0])
            rt: str = expr_type(m, env, n.kids[1])
            if op == "+" and lt == IR_STR and rt == IR_STR:
                return IR_STR
            sq: str = binop_seq_ty(op, lt, rt)
            if sq != "":
                return sq
            if lt == "big" or rt == "big":
                if op == "&" or op == "|" or op == "^" or op == "<<" or op == ">>":
                    if is_fp_ty_l(lt) == 1 or is_fp_ty_l(rt) == 1:
                        unsup("bitwise op on float")
                    return "big"
                return arith_ty(lt, rt, op)
            if is_num_ty(lt) == 0 or is_num_ty(rt) == 0:
                if lt == "unknown" or rt == "unknown":
                    # R50：unknown 域的动态算术（stage0 expr_ops：结果类型 unknown
                    # 且任一侧 unknown → pa_any_arith），只建模 + - * / // %。
                    if (op == "+" or op == "-" or op == "*" or op == "/" or
                            op == "//" or op == "%"):
                        return "unknown"
                    unsup("binary op " + op + " on unknown")
                unsup("binary op " + op + " on non-int")
            if op == "&" or op == "|" or op == "^" or op == "<<" or op == ">>":
                if is_fp_ty_l(lt) == 1 or is_fp_ty_l(rt) == 1:
                    unsup("bitwise op on float")
                # G9：位运算的 u64 语义（stage0 int_fixed）：& | ^ 任一侧 u64 则
                # 结果 u64（int 侧隐式 convert）；<< >> 结果跟随左操作数类型。
                if op == "&" or op == "|" or op == "^":
                    if lt == "u64" or rt == "u64":
                        return "u64"
                elif lt == "u64":
                    return "u64"
                return IR_INT
            # bool 是 int 的子类型：stage0 的 bin.add 直接吃 bool vreg。
            return arith_ty(lt, rt, op)
        if h == "Subscript":
            if (len(n.kids) >= 1 and n.kids[0].kind == "SEQ" and
                    n.kids[0].head == "List" and len(n.kids[0].kids) == 0):
                # R55 cover2：stage0 的空 list 字面量是元素洞 list[unknown]
                # （无绑定/无预期类型时没有使用点可回填）；unknown 元素下标
                # 值面未建模 → fail-closed，不发猜类型的 IR。
                unsup("subscript of empty list literal (element hole)")
            bt: str = expr_type(m, env, n.kids[0])
            if is_slice_node(n.kids[1]) == 1:
                # str 切片返回 str；list 切片返回同类型 list（stage0 对
                # List 类型发 pa_list_slice，返回类型就是容器基因类型）。
                if bt == IR_STR:
                    return IR_STR
                if ty_is_list_ty(bt) == 1:
                    return bt
                unsup("slice of " + bt)
            if ty_is_range_ty(bt) == 1:
                return IR_INT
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
                    unsup("tuple index must be constant")
                iv: int = int(const_inner(idxn.head))
                ets0: list[str] = tuple_elem_tys(bt)
                if iv < 0 or iv >= len(ets0):
                    unsup("tuple index out of range")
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
            if it != IR_INT:
                unsup("subscript index type " + it)
            et: str = container_elem_ty(bt)
            if et == "":
                unsup("subscript base type " + bt)
            return et
        if h[0:11] == "Attribute(.":
            attr: str = h[11:len(h) - 1]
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
                unsup("import " + PY_RES_M[0] + " member " + PY_RES_N[0] +
                      " must be called (函数值未建模)")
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
                if attr == "stdout" or attr == "stderr" or attr == "stdin":
                    return IR_FILE
                unsup("sys." + attr)
            if is_time_mod(n.kids[0]) == 1:
                unsup("time." + attr)
            bt2: str = expr_type(m, env, n.kids[0])
            # R47 B04：os.uname() 结果对象属性（posix.uname_result；5 个 str 字段）。
            if bt2 == "posix.uname_result":
                if uname_field_idx(attr) < 0:
                    unsup("posix.uname_result has no attribute " + attr)
                return IR_STR
            if ty_is_range_ty(bt2) == 1:
                return range_attr_ty(attr)
            ci2: int = cls_find(bt2)
            if ci2 < 0:
                # R48：模块类实例属性（property getter 走 vcall；注解字段走布局）。
                pci2: int = pymodcls_by_ty(bt2)
                if pci2 >= 0:
                    return pymodcls_attr_ty(pci2, attr)
                unsup("attribute on " + bt2)
            fi2: int = cls_field_find(CLASSES[ci2], attr)
            if fi2 < 0:
                unsup("attribute ." + attr + " is not a field")
            return CLASSES[ci2].field_tys[fi2]
        if h[0:8] == "UnaryOp(":
            op = head_args(h)
            ot: str = expr_type(m, env, n.kids[0])
            if op == "-":
                if ot == "big":
                    return "big"
                if ot == IR_FLOAT:
                    return IR_FLOAT
                if ot != IR_INT and ot != IR_BOOL:
                    unsup("unary - on non-int")
                return IR_INT
            if op == "not":
                return IR_BOOL
            if op == "~":
                if ot == "big":
                    return "big"
                if ot != IR_INT and ot != IR_BOOL:
                    unsup("unary ~ on non-int")
                return IR_INT
            unsup("unary op " + op)
        if h[0:7] == "BoolOp(":
            t0: str = expr_type(m, env, n.kids[0])
            # 值语义 BoolOp：结果类型是各操作数的 join。int/bool 混用 → int；
            # 同类型 str/float 原样；其它混用（int|float 的 unknown 槽 + 浮点
            # 装箱、str|int 等）不在本子集 —— fail-closed。
            if t0 != IR_INT and t0 != IR_BOOL and t0 != IR_STR and t0 != IR_FLOAT:
                unsup("boolop on " + t0)
            joined: str = t0
            i: int = 1
            while i < len(n.kids):
                ti: str = expr_type(m, env, n.kids[i])
                if ti != IR_INT and ti != IR_BOOL and ti != IR_STR and ti != IR_FLOAT:
                    unsup("boolop on " + ti)
                if ti == t0:
                    i += 1
                    continue
                if (ti == IR_INT or ti == IR_BOOL) and (t0 == IR_INT or t0 == IR_BOOL):
                    joined = IR_INT
                else:
                    unsup("boolop operand types differ")
                i += 1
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
            # R45 网关：native 模块成员调用（math.sqrt/os.path.exists/...）。
            mv: int = mod_resolve_attr(fn0)
            if mv == 1:
                rty: str = mod_fn_ret_ty(MOD_RES_M[0], MOD_RES_N[0])
                if rty == "":
                    if MOD_RES_M[0] == "os.path" and MOD_RES_N[0] == "join":
                        return IR_STR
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
            attr0: str = method_attr_name(fn0)
            if is_sys_mod(fn0.kids[0]) == 1:
                if attr0 == "exit":
                    return IR_NONE
                unsup("sys." + attr0 + "()")
            if is_time_mod(fn0.kids[0]) == 1:
                if attr0 == "perf_counter":
                    return IR_FLOAT
                unsup("time." + attr0 + "()")
            bty0: str = expr_type(m, env, fn0.kids[0])
            if bty0 == IR_FILE:
                if attr0 == "write":
                    return IR_INT
                # R38 G8：read/readline 返回新串；close/flush 返回 None。
                if attr0 == "read" or attr0 == "readline":
                    return IR_STR
                if attr0 == "close" or attr0 == "flush":
                    return IR_NONE
                unsup("file method ." + attr0)
            if bty0 == "bytes" and attr0 == "decode":
                return IR_STR
            if bty0 == "bytes":
                unsup("bytes method ." + attr0)
            if bty0 == IR_STR and attr0 == "encode":
                return "bytes"
            if dict_key_ty(bty0) != "" and attr0 == "get":
                return dict_get_ty(m, env, n, bty0)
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
            return method_ret_ty(m, env, attr0, expr_type(m, env, fn0.kids[0]))
        if fn0.kind == "LEAF" and fn0.head[0:5] == "Name(":
            cnm: str = head_args(fn0.head)
            if cls_find(cnm) >= 0:
                return cnm
            # R45 网关：from <native> import <fn> 之后的名字调用。
            if mod_resolve_call_name(cnm) == 1:
                nrt: str = mod_fn_ret_ty(MOD_RES_M[0], MOD_RES_N[0])
                if nrt == "":
                    if MOD_RES_M[0] == "os.path" and MOD_RES_N[0] == "join":
                        return IR_STR
                    unsup("import " + MOD_RES_M[0] + " member " +
                          MOD_RES_N[0] + " 不可调用")
                return nrt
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
            if cnm == "range":
                return range_call_ty(m, env, n)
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
            if cnm == "cast_u64":
                return "u64"
            # R39 G1：cast_i64 是 cast_u64 的符号版（同宽重解释/截断），结果 IR 类型恒 int。
            if cnm == "cast_i64":
                return IR_INT
            if cnm == "bytes":
                return "bytes"
            if cnm == "abs":
                ab0: list[Node] = maybe_grp(n, "args:")
                if len(ab0) != 1:
                    unsup("abs argument count")
                if expr_type(m, env, ab0[0]) == IR_FLOAT:
                    return IR_FLOAT
                return IR_INT
            if cnm == "round":
                rb0: list[Node] = maybe_grp(n, "args:")
                if len(rb0) == 0 or len(rb0) > 2:
                    unsup("round argument count")
                if expr_type(m, env, rb0[0]) != IR_FLOAT:
                    unsup("round on non-float")
                if len(rb0) == 1:
                    return IR_INT
                return IR_FLOAT
            if cnm == "str":
                return IR_STR
            if cnm == "sum":
                return IR_INT
            if cnm == "sorted":
                return "list[int]"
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
            # R39：list(x)：stage0 builtin list 的静态结果类型。
            # 空实参 list() 的 stage0 类型是 list[unknown]（typecheck 不给它
            # pending 标注类型，kind=3），本子集没有 unknown 类型 → fail-closed。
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
                # R52 cover1：list(类实例) 且 __iter__ 返回生成器 → list[元素]。
                uct0: str = user_iter_list_ty(lt0)
                if uct0 != "":
                    return uct0
                unsup("list(" + lt0 + ")")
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
                if ty_is_cls(it1) == 1 or pymodcls_is_ty(it1) == 1:
                    if iter_m_total(it1, "__next__", 0) == 0:
                        unsup("next() on " + it1)
                    # next() 的**表达式**静态类型是 unknown（stage0 typecheck 口径；
                    # 实测 print(next(c)) 走 pa_print_any，而 vcall 本身按 __next__
                    # 返回类型 int 发射）。
                    return "unknown"
                unsup("next() on " + it1)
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
                return m.fn_rets[fi - 1]
            unsup("call to unknown function " + cnm)
        unsup("indirect call")
    if k == "SEQ" and n.head == "List":
        # R37 G17：空 list 字面量的元素类型取注解（期望类型），否则默认 int。
        if len(n.kids) == 0 and m.expect[0:5] == "list[":
            return m.expect
        return "list[" + list_elem_ty(m, env, n) + "]"
    if k == "SEQ" and n.head == "Tuple":
        # R37：tuple 字面量的推导类型（前端 ("文本", 下标) 返回）。
        if len(n.kids) == 0:
            unsup("empty tuple literal")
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
    if k == "LABELED" and n.head == "IfExp":
        return ifexp_join(expr_type(m, env, grp(n, "body:")[0]),
                          expr_type(m, env, grp(n, "orelse:")[0]))
    if k == "LABELED" and n.head == "Dict":
        return dict_literal_ty(m, env, n)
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
    # 这与「调用实参/字段赋值/return」的 typed literal 不同（那边一元节点定型
    # 后操作数仍是 int，要 const.int + pa_big_from_i64），所以单独一份。
    if is_int_const_leaf(n) == 1:
        return e_const_big(m, f, big_norm_dec(const_inner(n.head)))
    if is_u64_const_leaf(n) == 1:
        # u64 大字面量在 big 标注下按无符号值改写为 CK::Big。
        return e_const_big(m, f, big_norm_dec(const_inner(n.head)))
    if n.kind == 'BIN' and n.head[0:8] == 'UnaryOp(' and len(n.kids) == 1 and is_int_const_leaf(n.kids[0]) == 1:
        op: str = head_args(n.head)
        lit: str = const_inner(n.kids[0].head)
        if op == '-':
            vb: int = e_const_big(m, f, big_norm_dec(lit))
            rb: int = e_call_rt(m, f, 'pa_big_neg', 'big', [vb])
            rc_temp_push(m, f, rb)
            return rb
        if op == '+':
            return e_const_big(m, f, big_norm_dec(lit))
    return gen_expr(m, f, env, n)


def gen_big_value(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 typed literal（accept_literal_into 目标 Big）的直接值：
    #   * 普通整型字面量 → const.big #十进制（lower_constant 的 ct->Big 分支）；
    #   * 一元 +/- 的整型字面量：accept_literal_into 只给一元节点定型，操作数
    #     仍是 int → const.int 后按 pa_big_from_i64 加宽，取负走 pa_big_neg；
    #   * 其余表达式 → 正常 gen_expr（调用方按需 coerce）。
    if is_int_const_leaf(n) == 1:
        return e_const_big(m, f, big_norm_dec(const_inner(n.head)))
    if is_u64_const_leaf(n) == 1:
        return e_const_big(m, f, big_norm_dec(const_inner(n.head)))
    if n.kind == 'BIN' and n.head[0:8] == 'UnaryOp(':
        op: str = head_args(n.head)
        if (op == '-' or op == '+') and len(n.kids) == 1 and is_int_const_leaf(n.kids[0]) == 1:
            v: int = e_const_int(m, f, int(const_inner(n.kids[0].head)))
            bv: int = big_from_i64(m, f, v)
            if op == '-':
                r: int = e_call_rt(m, f, 'pa_big_neg', 'big', [bv])
                rc_temp_push(m, f, r)
                return r
            return bv
    return gen_expr(m, f, env, n)


def gen_expr(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 Lowerer::expr 入口：`if (e.line > 0) cur_line_ = e.line;`。
    # 单行语句里各节点行 == 语句行（无变化）；多行表达式（跨行 list 字面量等）
    # 每个元素按自己 token 所在行标注。行号为 0 的合成节点回退语句行口径。
    if n.line > 0:
        m.cur_line = n.line
    elif m.expr_line > 0:
        m.cur_line = m.expr_line
    k: str = n.kind
    if k == "LEAF":
        h: str = n.head
        if h[0:5] == "Name(":
            nm: str = head_args(h)
            if nm == "True":
                return e_const_bool(m, f, 1)
            if nm == "False":
                return e_const_bool(m, f, 0)
            s: int = fn_slot_find(f, nm)
            if s >= 0:
                return e_load_slot(m, f, s, f.slot_ty[s])
            gi: int = gfind(m, nm)
            if gi >= 0:
                return e_load_global(m, f, gi, m.globals_t[gi])
            unsup("unknown name " + nm)
        if h[0:9] == "Constant(":
            inner: str = const_inner(h)
            if inner == "True":
                return e_const_bool(m, f, 1)
            if inner == "False":
                return e_const_bool(m, f, 0)
            if inner == "None":
                return e_const_none(m, f)
            if node_has_label(n, "float") == 1:
                return e_const_float(m, f, float(n.ftext))
            if len(inner) > 0 and (inner[0] == chr(34) or inner[0] == chr(39)):
                txt: str = decode_str_inner(inner[1:len(inner) - 1])
                return e_const_str(m, f, intern_str(m, txt))
            if len(inner) > 1 and inner[0] == "b" and (inner[1] == chr(34) or inner[1] == chr(39)):
                return e_const_str_ty(m, f, intern_bytes(m, decode_bytes_inner(inner[2:len(inner) - 1])), "bytes")
            if inner[0:4] == "big ":
                # R39 G10（P3）：parser/desugar 产出的超 u64 字面量。
                return e_const_big(m, f, big_norm_dec(inner[4:len(inner)]))
            if len(inner) > 3 and inner[len(inner) - 3:] == "u64":
                return e_const_int_ty(m, f, parse_u64_text(inner[0:len(inner) - 3]), "u64")
            if inner.find(".") >= 0 or inner.find("e") >= 0:
                unsup("float constant")
            return e_const_int(m, f, int(inner))
        unsup("expr leaf " + h)
    if k == "BIN":
        h = n.head
        if h[0:6] == "BinOp(":
            return gen_binop(m, f, env, n)
        if h == "Subscript":
            bt: str = expr_type(m, env, n.kids[0])
            if is_slice_node(n.kids[1]) == 1:
                base0: int = gen_expr(m, f, env, n.kids[0])
                sl0: Node = n.kids[1]
                start0: int = slice_bound(m, f, env, sl0, "lower:")
                stop0: int = slice_bound(m, f, env, sl0, "upper:")
                step0: int = slice_bound(m, f, env, sl0, "step:")
                if bt != IR_STR and ty_is_list_ty(bt) == 1:
                    # R38 G1 值面：list 切片 → pa_list_slice，返回同基因 list；
                    # 与 stage0 同口径只 push_temp（不登记 fresh）。
                    lv0: int = e_call_rt(m, f, "pa_list_slice", bt,
                                         [base0, start0, stop0, step0])
                    rc_temp_push_borrowed(m, f, lv0)
                    return lv0
                if bt != IR_STR:
                    unsup("slice of " + bt)
                v0: int = e_call_rt(m, f, "pa_str_slice", IR_STR,
                                    [base0, start0, stop0, step0])
                # stage0 对 StrSlice 只 push_temp（不登记 fresh）：写槽走 retain。
                rc_temp_push_borrowed(m, f, v0)
                return v0
            if ty_is_range_ty(bt) == 1:
                rbase: int = gen_expr(m, f, env, n.kids[0])
                rity: str = expr_type(m, env, n.kids[1])
                ridx: int = gen_expr(m, f, env, n.kids[1])
                ridx = coerce(m, f, ridx, rity, IR_INT)
                return e_call_rt(m, f, "pa_range_get", IR_INT, [rbase, ridx])
            if ty_is_cls(bt) == 1 or pymodcls_is_ty(bt) == 1:
                # R52 cover1：类实例下标 → __getitem__ vcall（stage0
                # expr_container.cpp 的 TyKind::Class 分支；实参 coerce 到形参）。
                return gen_class_getitem(m, f, env, n, bt)
            if dict_key_ty(bt) != "":
                # R37 G11：dict 下标读 → pa_dict_get(base, key)，返回值是容器
                # 内借用（stage0 call_runtime DictGet 不 push_temp）；写槽/返回
                # 时按所有权补 rc_inc。
                ktyd: str = dict_key_ty(bt)
                base_d: int = gen_expr(m, f, env, n.kids[0])
                itd: str = expr_type(m, env, n.kids[1])
                idx_d: int = gen_expr(m, f, env, n.kids[1])
                idx_d = coerce(m, f, idx_d, itd, ktyd)
                return e_call_rt(m, f, "pa_dict_get", dict_val_ty(bt), [base_d, idx_d])
            base: int = gen_expr(m, f, env, n.kids[0])
            it5: str = expr_type(m, env, n.kids[1])
            idx: int = gen_expr(m, f, env, n.kids[1])
            idx = coerce(m, f, idx, it5, IR_INT)
            if bt == IR_STR:
                # 字符串下标产生新串：stage0 def_heap → push_temp + fresh。
                v1: int = e_index_get(m, f, base, idx, IR_STR)
                rc_temp_push(m, f, v1)
                return v1
            if ty_is_tuple_ty(bt) == 1:
                # R37：tuple 下标（stage0 index.get.unchecked，元素借自元组）。
                idxn2: Node = n.kids[1]
                if idxn2.kind != "LEAF" or idxn2.head[0:9] != "Constant(":
                    unsup("tuple index must be constant")
                iv2: int = int(const_inner(idxn2.head))
                ets2: list[str] = tuple_elem_tys(bt)
                if iv2 < 0 or iv2 >= len(ets2):
                    unsup("tuple index out of range")
                return e_index_get_unchecked(m, f, base, idx, ets2[iv2])
            et: str = container_elem_ty(bt)
            if et == "":
                unsup("subscript base type " + bt)
            return e_index_get(m, f, base, idx, et)
        if h[0:11] == "Attribute(.":
            attr: str = h[11:len(h) - 1]
            # R45 网关：native 模块常量折叠（math.pi/os.sep/sys.maxsize/...）。
            mv: int = mod_resolve_attr(n)
            if mv == 1:
                if mod_const_row(MOD_RES_M[0], MOD_RES_N[0]) == "":
                    unsup("import " + MOD_RES_M[0] + " member " +
                          MOD_RES_N[0] + " must be called (函数值未建模)")
                return mod_const_emit(m, f, MOD_RES_M[0], MOD_RES_N[0])
            if mv == 2:
                unsup("import " + MOD_RES_M[0] + " member " + MOD_RES_N[0] +
                      " (模块成员表未建模)")
            # R46：纯 Python stdlib 源模块常量（extern 全局 load.global）。
            pv3: int = pymod_attr_resolve(n)
            if pv3 == 1:
                unsup("import " + PY_RES_M[0] + " member " + PY_RES_N[0] +
                      " must be called (函数值未建模)")
            if pv3 == 2:
                return pymod_gen_const(m, f, PY_RES_M[0], PY_RES_N[0])
            if pv3 == 3:
                unsup("import " + PY_RES_M[0] + " member " + PY_RES_N[0] +
                      " (模块成员表未建模)")
            if pv3 == 4:
                unsup("import " + PY_RES_M[0] + " class " + PY_RES_N[0] +
                      " as value (模块类值未建模)")
            if is_sys_mod(n.kids[0]) == 1:
                if attr == "argv":
                    # 借用全局 argv 列表（不进临时栈）。
                    return e_call_rt(m, f, "pa_sys_argv", "list[str]", [])
                if attr == "stdout" or attr == "stderr" or attr == "stdin":
                    which: int = 1
                    if attr == "stderr":
                        which = 2
                    if attr == "stdin":
                        which = 0
                    wv: int = e_const_int(m, f, which)
                    return e_call_rt(m, f, "pa_sys_stream", IR_FILE, [wv])
                unsup("sys." + attr)
            if is_time_mod(n.kids[0]) == 1:
                unsup("time." + attr)
            bt3: str = expr_type(m, env, n.kids[0])
            # R47 B04：os.uname() 结果对象属性 —— stage0 lower/expr_assign.cpp：
            # 先求值接收者（值本身不进调用，属性由全局 uname 表读），再
            # pa_os_uname_field(which) 取 str（新堆串 → 进临时栈）。
            if bt3 == "posix.uname_result":
                ufi: int = uname_field_idx(attr)
                if ufi < 0:
                    unsup("posix.uname_result has no attribute " + attr)
                gen_expr(m, f, env, n.kids[0])
                uidx: int = e_const_int(m, f, ufi)
                uv2: int = e_call_rt(m, f, "pa_os_uname_field", IR_STR, [uidx])
                rc_temp_push(m, f, uv2)
                return uv2
            if ty_is_range_ty(bt3) == 1:
                rv3: int = gen_expr(m, f, env, n.kids[0])
                rfn3: str = "pa_range_first"
                if attr == "stop":
                    rfn3 = "pa_range_stop"
                elif attr == "step":
                    rfn3 = "pa_range_step"
                return e_call_rt(m, f, rfn3, IR_INT, [rv3])
            ci3: int = cls_find(bt3)
            if ci3 < 0:
                # R48：模块类实例属性读（property→vcall；注解字段→field.get）。
                pci3: int = pymodcls_by_ty(bt3)
                if pci3 >= 0:
                    prow: int = pymodcls_method_row(pci3, attr)
                    if prow >= 0 and PM_M_KIND[prow] == 3:
                        return pymodcls_prop_get(m, f, env, n, pci3, attr)
                    return pymodcls_field_get(m, f, env, n, pci3, attr)
                unsup("attribute on " + bt3)
            fi3: int = cls_field_find(CLASSES[ci3], attr)
            if fi3 < 0:
                unsup("attribute ." + attr + " is not a field")
            base3: int = gen_expr(m, f, env, n.kids[0])
            return e_field_get(m, f, base3, 8 * (1 + fi3), CLASSES[ci3].field_tys[fi3])
        if h[0:8] == "UnaryOp(":
            op: str = head_args(h)
            if op == "-":
